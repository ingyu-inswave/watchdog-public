"""projects — 프로젝트 맥락관리 화면·핸들러 (이슈 #26).

프로젝트 **브리프**가 프로젝트 맥락의 정본(SOT)이다 — 「현재 상태 / 최근 결정 /
다음 할 일」만 담는 짧은 본문. 세션은 발사 프롬프트로 브리프를 받고, 마무리 때
`bin/project-brief` 로 **바로 반영**한다. 사람은 이 화면에서 판본 diff 를 보고
1탭 되돌린다(되돌리기도 새 판 — 이력은 append-only, tracker.brief_set 주석).

목록 `/projects` 는 「고객과 프로젝트」다(이슈 #20796) — 고객 줄의 수는 `customer_log`, 프로젝트의 고객은 `customer` 가 정한다.

HTML 은 여기, 저장은 tracker 만(다른 화면 모듈과 같은 분리). DB 예외는
호출자 화면으로 낸다 — WAL 은 writer-writer 경합을 못 없앤다(tracker 모듈 주석)."""
import re
import datetime as _dt
import difflib
import itertools
import json
import sqlite3
import sys
import urllib.parse

import customer
import customer_doors
import customer_log
import customer_page  # 고객 이름 링크와 날짜 글(customer_page 는 projects 를 안 쓴다)
import project_file   # 첨부 카드·파일 정리(순환 없음 — project_file 은 projects 를 안 쓴다)
import reserve
import textlinks
import tracker
import ui
import workspan
from mdrender import md_html
from config import OPS_SVC_BASE
import wdhome


def norm_brief(text):
    """브리프 본문 정규화(순수) — 개행을 LF 로 통일하고 앞뒤 공백을 턴다.

    **길이를 재기 전에 반드시 통과시켜라.** 브라우저는 textarea 의 개행을
    CRLF 로 바꿔 제출한다(HTML 폼 규격) — 저장본(LF)과 한 글자도 다르지 않은
    브리프를 되보내도 **줄 수만큼** 길어져, 상한 검사가 거짓 양성을 낸다.
    실사례(이슈 #106 2항): 저장본 3998자 + 75줄 → 제출본 4073자 > 4000 상한.
    그 프로젝트는 브리프를 안 고치는 편집(이름 변경)까지 통째로 막혔다.

    저장 직전에도 같은 함수를 태운다 — 걸러내지 않으면 CR 이 섞인 채로 저장돼
    다음 판본 diff 가 모든 줄을 '바뀐 줄'로 낸다."""
    return (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def _f(form, key, default=""):
    return (form.get(key) or [default])[0]


def _db_fail(e):
    return 200, ui.page(
        "프로젝트",
        ui.alert("저장하지 못했다", f"DB 오류: {e}",
                 "다른 세션이 쓰는 중일 수 있다 — 잠시 후 다시"),
        active="/projects"), ""


def _first_line(text):
    """브리프에서 "무슨 프로젝트인가" 한 줄. **머리글(`#`)은 건너뛴다.**

    맥락 쌓기(이슈 #68 2항)가 브리프 맨 위에 `## 2026-08-18 14:30` 을 얹으므로,
    안 건너뛰면 한 번이라도 맥락을 쌓은 프로젝트는 발사 프롬프트에서 **날짜 한 줄**로
    보인다 — 같은 판의 두 기능이 서로를 깼다(독립 리뷰 C1 실측). 이 함수의 값은
    `issues._one_project_block` 의 '브리프 첫 줄'(발사 프롬프트의 한 줄 손잡이)에서 쓰인다."""
    for line in (text or "").splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            return _plain(s)
    return ""


# 한 줄 요약은 **글자**로 낸다(이슈 #695 E) — 브리프 첫 줄이 `- **ESQ** \`mcp\``
# 처럼 마크다운이면 별표·백틱이 원문 그대로 보였다. 걷는 것은 굵게·
# 코드·링크·선두 글머리 넷뿐이다 — 렌더가 아니라 요약이라 그 이상은 안 한다.
_PLAIN = (
    (re.compile(r"^[-*]\s+"), ""),
    (re.compile(r"\*\*(.+?)\*\*"), r"\1"),
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),
)


def _plain(s):
    for rx, sub in _PLAIN:
        s = rx.sub(sub, s)
    return s.strip()


_STATE_PILL = {"active": "ok", "paused": "warn", "done": "idle", "moved": "idle"}


def _state_pill(state):
    return ui.pill(_STATE_PILL.get(state, "idle"),
                   tracker.PROJECT_STATE_LABEL.get(state, state))


# ---------------------------------------------------------------- 목록 화면

def render_projects_page(token, again=None):
    """목록 화면 「고객과 프로젝트」 — 고객, 고객을 안 정한 납품 사이트(접힘), 고객이 없는 프로젝트, 종결의 차례(이슈 #20796 판단 2).
    고객 이름표가 비면 프로젝트 목록 그대로이고 위에 한 문장과 「고객 더하기」만 선다. 고객 기록을 못 읽으면 프로젝트 목록만 세우고
    그렇게 말한다. 메일은 받아 둔 것만 본다. again 은 방금 못 만든 「새 프로젝트」 폼의 칸 {"key","name"} — 그 글이 든 폼을 펴고
    까닭을 위에 세운다."""
    try:
        conn = tracker.connect()
        try:
            rows = tracker.project_overview(conn)
            next_ms = {r["id"]: _next_milestone(conn, r["id"])
                       for r in rows if r["state"] not in tracker.PROJECT_CLOSED}
            part = _customer_part(conn, rows)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return ui.page("고객과 프로젝트", ui.alert("조회 실패", str(e), ""),
                       active="/projects")
    custs, theirs, free, now = part or ([], set(), {}, "")
    act = [r for r in rows if r["state"] not in tracker.PROJECT_CLOSED]
    done = [r for r in rows if r["state"] in tracker.PROJECT_CLOSED]
    body = (ui.alert("만들지 못했다", "key 형식(영문 대소문자·숫자·하이픈 2~32자)·이름·중복을 확인해라.")
            if again else "")
    if part is None:
        body += ui.alert("고객 기록을 못 읽었다", "프로젝트 목록은 그대로다.")
    if custs:
        act = [r for r in act if r["id"] not in theirs]
        title = "고객이 없는 프로젝트"
    else:
        title = f"프로젝트 {len(act)} · 마지막 활동 순" if act else "프로젝트"
    # 고객이 있는 프로젝트는 그 고객 화면에 서므로, 남은 것이 없는 것은 「프로젝트가 없다」가 아니다
    none = "" if custs and len(act) < len(rows) - len(done) else ui.empty("아직 프로젝트가 없다")
    projects_card = (f'<div class="card pj-list"><div class="card-head"><span class="card-title">{title}</span></div>'
                     + _new_form(token, again) + (_project_rows(act, next_ms) if act else none) + '</div>')
    closed = (f'<details class="card pj-list" data-keep-tab="closed"><summary>종결 {len(done)}건</summary>'
              f'{_project_rows(done, {})}</details>') if done else ""
    if custs:
        body += ('<div class="pj-two">' + _customers_card(token, custs, now)
                 + _sites_card(free, custs, now) + projects_card + closed + '</div>')
    else:
        body += (_customers_card(token, [], now) if part is not None else "") + projects_card + closed
    if part is not None:
        body = (f"<style>{ui.NAMEFORM_CSS}</style>{body}<script>{ui.NAMEFORM_JS}</script>" + customer_doors.assets(token))
    acts = [("add:cust", "고객 더하기", "add", "pj-cust")] if part is not None else []
    return ui.page("고객과 프로젝트", body, active="/projects", acts=(*acts, ("add:project", "새 프로젝트", "add", "pj-new")),
                   subtitle="" if custs else "브리프가 프로젝트 맥락의 정본이다")


# ── 목록의 고객 몫 ─────────────────────────────────────────────────────

def _customer_part(conn, rows):
    """`(고객 줄, 고객이 있는 프로젝트 id 들, 고객 없는 납품 사이트 {사이트: [때]}, 지금)`. 못 읽으면 None. 바깥 망에 가지 않는다."""
    try:
        now, free = tracker._now(), {}
        custs = customer_log.overview(conn, now, free=free)
        book = customer.book(conn)
        theirs = {r["id"] for r in rows if customer.project_of(book, r).customer_id}
    except Exception as e:  # noqa: BLE001 — 고객을 못 읽어도 프로젝트 목록은 선다. 글에 고객 이름이 들 수 있어 종류만 적는다
        print(f"[projects] customers: {type(e).__name__}", file=sys.stderr)
        return None
    return custs, theirs, free, now


_LAST = {"meeting": "회의록", "issue": "닫은 이슈", "site": "납품"}
_FAILED = {**customer_log.FAILS, "mail": "메일을 확인하지 못했다"}    # 못 받은 것과 받아 둔 것을 못 읽은 것이 함께 온다


def customer_sum(row, now):
    """고객 한 줄의 수 `[(꼴, 글)]` — 목록과 검색이 함께 쓴다(판단 4). `row` 는 `customer_log.overview` 의 한 줄. 꼴은 `need`(안 끝난 것),
    `unknown`(끝났는지 모름), ``(마지막 기록), `bad`(못 읽은 종류)다. 0 인 수는 싣지 않고, 못 읽은 것은 「없다」가 아니라 그렇다고 적는다."""
    out = []
    if row["open"]:
        out.append(("need", f"안 끝났다 {row['open']}"))
    if row["unknown"]:
        out.append(("unknown", f"끝났는지 모름 {row['unknown']}"))
    last = row["last"]
    if last:
        word = _LAST.get(last["kind"]) or ("보낸 메일" if last["mine"] else "메일" if last["own"] else "받은 메일")
        out.append(("", f"{customer_page._day(last['at'], now)} {word}".strip()))
    out += [("bad", _FAILED[k]) for k in row["fails"]]
    return out


def _customer_row(c, now):
    said = " · ".join(f'<span class="pj-{kind}">{ui.esc(text)}</span>' if kind else ui.esc(text) for kind, text in customer_sum(c, now))
    return (f'<a class="row" href="{ui.url(customer_page.PREFIX + str(c["id"]))}"><div class="row-main">'
            f'<div class="row-name"><span>{ui.esc(c["name"])}</span></div>'
            + (f'<div class="row-detail">{said}</div>' if said else "") + '</div></a>')


def _customers_card(token, custs, now):
    """고객 줄, 또는 이름표가 빈 때의 한 문장. 끝에 「고객 더하기」."""
    if custs:
        body = f'<div class="rows">{"".join(_customer_row(c, now) for c in custs)}</div>'
    else:
        body = '<p class="pj-say">고객 이름을 적으면 그 이름이 든 회의록, 이슈, 메일이 한 화면에 모인다.</p>'
    return ('<div class="card pj-list pj-cust"><div class="card-head"><span class="card-title">고객</span></div>'
            f'{body}{_add_customer(token)}</div>')


def _sites_card(free, custs, now):
    """고객을 안 정한 납품 사이트 — 접힌 카드. 「고르기」로 고르면 그 줄이 누구의 것인지 말하고 떠날 때까지 선다(`web/cupick.js`). 납품을 못 읽었으면
    「안 정한 사이트가 없다」가 아니라 못 읽었다고 한다."""
    if any("site" in c["fails"] for c in custs):
        return f'<div class="card pj-list pj-sites"><p class="pj-say pj-bad">{ui.icon("warning")}{customer_log.FAILS["site"]}</p></div>'
    if not free:
        return ""
    rows = ""
    for site, at in sorted(free.items(), key=lambda kv: (max(map(customer_log.readable, kv[1])), kv[0]), reverse=True):
        day = customer_page._day(max(map(customer_log.readable, at)), now)
        said = " · ".join(x for x in (f"납품 {len(at)}건", day and f"마지막 {day}") if x)
        rows += (f'<div class="row" data-cu-site="{ui.esc(site)}"><div class="row-main"><div class="row-name"><span>{ui.esc(site)}</span></div>'
                 f'<div class="row-detail"><span data-cu-was>{ui.esc(said)}</span>{customer_doors.head("site", site, (), "pj-whose")}</div></div>'
                 f'<button type="button" class="pj-pick" data-cu-pick data-kind="site" data-key="{ui.esc(site)}"'
                 f' aria-label="{ui.esc(site)} 고객 고르기">고르기</button></div>')
    return (f'<details class="card pj-list pj-sites" data-keep-tab="sites"><summary>고객을 안 정한 납품 사이트 <span data-cu-left>{len(free)}</span></summary>'
            f'<div class="rows">{rows}</div></details>')


def _add_customer(token):
    """「고객 더하기」 — 누르면 이름 폼(`customer_page.name_form`)이 판으로 선다. 폼은 `web/cupick.js` 가 연다."""
    form = customer_page.name_form({"id": 0, "name": "", "aliases": []}, token, customer_page.PREFIX + "save")
    return (f'<div data-cu-add><button type="button" class="pj-add" data-cu-new-name data-pact="pj-cust">{ui.icon("add")}고객 더하기</button>'
            f'<template><div class="cu-pan pm-pan">{form}</div></template></div>')


# ── 프로젝트의 고객 ────────────────────────────────────────────────────

def _picked(verdict):
    """편집 폼 「고객」 칸의 값 — 빈 글(이름으로 정함), "0"(고객이 없다), 고객 번호."""
    return "0" if verdict.why == "not" else str(verdict.customer_id) if verdict.why == "hand" else ""


def _customer_of(conn, row, picked=None, was=None):
    """`(머리의 고객 링크, 편집 폼의 「고객」 칸)` — 이름표가 비었거나 못 읽으면 둘 다 빈 글. 고객이 없거나 둘이면 링크는 없다.
    `picked` 는 거절한 폼에 친 값이고 `was` 는 그 폼을 처음 그릴 때의 값(`customer_was`)이다."""
    try:
        book = customer.book(conn)
        everyone = book.all()
        if not everyone:
            return "", ""
        v = customer.project_of(book, row)
    except Exception as e:  # noqa: BLE001 — 고객을 못 읽어도 프로젝트 화면은 선다. 글에 고객 이름이 들 수 있어 종류만 적는다
        print(f"[projects] customers: {type(e).__name__}", file=sys.stderr)
        return "", ""
    link = (f'<p class="meta">고객 {customer_page.link(v.customer_id, book.name(v.customer_id))}</p>'
            if v.customer_id else "")
    picked = _picked(v) if picked is None else picked
    auto = book.judge(row["name"]).customer_id
    said = [("", f"이름으로 정함({book.name(auto)})" if auto else "이름으로 정함"), ("0", "고객이 없다"),
            *((str(c["id"]), c["name"]) for c in everyone)]
    opts = "".join(f'<option value="{value}"{" selected" if value == picked else ""}>{ui.esc(text)}</option>'
                   for value, text in said)
    return link, (ui.hidden("customer_was", _picked(v) if was is None else was)
                  + f'<label class="pj-lb">고객 <select name="customer">{opts}</select></label>')


def _save_customer(conn, key, before, picked, name):
    """「고객」 칸을 **바꾼 때만** 적는다 — 같은 값을 다시 적으면 「고객이 없다」로 빠진 고객(`was`)이 지워진다. `before` 는 저장 전의
    판정이다. 모르는 번호는 버린다."""
    if picked == _picked(before):
        return
    if picked == "":
        customer.unfix(conn, "project", key)
    elif picked == "0":
        customer.fix(conn, "project", key, 0, name, was=before.customer_id)
    elif picked in {str(c["id"]) for c in customer.book(conn).all()}:
        customer.pin(conn, "project", key, int(picked), name, name)


def _project_rows(rows, next_ms):
    return f'<div class="rows">{"".join(_project_row(r, next_ms.get(r["id"])) for r in rows)}</div>'


def _project_row(r, next_ms=None):
    """두 줄 행 — 이름, 꼬리 「키 · 이슈 N · 열린 M · 활동 MM-DD · 다음 일정 · 브리프 없음」. 모두 같은 값(진행, 열린 0)은 쓰지 않는다.
    일정 이름은 길이가 제각각이라 활동 뒤다 — 앞이면 폰에서 목록의 차례인 활동 날짜가 잘린다.
    두 줄 다 넘치면 말줄임이라 전문은 `title` 이 든다."""
    tail = [r["key"], f'이슈 {r["issue_count"]}']
    if r["open_count"]:
        tail.append(f'열린 {r["open_count"]}')
    tail.append(f'활동 {r["active_at"][5:10]}')
    if next_ms:
        tail.append(" ".join(x for x in (next_ms["label"], next_ms["due"][5:], _dday(next_ms["due"])[1]) if x))
    if not r["brief"].strip():
        tail.append("브리프 없음")
    tail = ui.esc(" · ".join(tail))
    name = ui.esc(r["name"])
    # 유지보수 표기(이슈 #189 5항) — 기술지원시스템 등록 대상 프로젝트 식별.
    pills = ((_state_pill(r["state"]) if r["state"] != "active" else "")
             + (ui.pill("warn", "유지보수", ic="engineering") if r.get("maint") else ""))
    return (f'<a class="row" href="{ui.base()}/projects/{ui.esc(r["key"])}">{ui.icon("folder_open")}'
            f'<div class="row-main"><div class="row-name"><span title="{name}">{name}</span>{pills}</div>'
            f'<div class="row-detail" title="{tail}">{tail}</div></div></a>')


def _dday(due):
    """due(ISO) 기준 (알약 색, 글) — 지났으면 '지남 n일', 오늘 'D-day', 미래 'D-n'. 날짜가 아니면 글이 빈다(행 단위 격리)."""
    try:
        n = (_dt.date.fromisoformat(due) - _dt.date.fromisoformat(tracker.today_str())).days
    except ValueError:
        return "idle", ""
    if n < 0:
        return "warn", f"지남 {-n}일"
    return ("idle", f"D-{n}") if n else ("warn", "D-day")


def _dday_pill(due):
    kind, text = _dday(due)
    return ui.pill(kind, text) if text else ""


def next_milestone_of(ms, today=None):
    """이미 읽어 둔 마일스톤 목록(due 오름차순)에서 임박 일정 1건 — 순수 함수.
    이미 목록을 들고 있는 호출자가 같은 조회를 한 번 더 하지
    않게 분리했다(이슈 #36 소소 — 그때 호출자는 옛 로드맵 레인)."""
    t0 = today or tracker.today_str()
    for m in ms:
        if m["due"] >= t0:
            return m
    return None


def _next_milestone(conn, pid, today=None):
    """목록 행에 얹을 임박 일정 1건 — 오늘 이후(오늘 포함) 중 가장 가까운 것,
    없으면 None(지난 일정만 남은 프로젝트는 표시 안 함 — 목록은 앞을 본다)."""
    return next_milestone_of(tracker.milestones(conn, pid), today)


def _new_form(token, again=None):
    """카드 머리 오른쪽 「새 프로젝트」 단추와 그 아래 펴지는 폼. 단추가 곧 `summary` 라 스크립트 없이 펴지고, 펴면 첫 칸으로 포커스를 옮긴다
    (화면 안 찾기처럼 다른 자리에 포커스를 둔 스크립트가 편 것이면 안 옮긴다).
    `data-fresh-ok` — 친 글은 신선도가 따로 본다. 펴기만 한 폼이 다시 받기를 막지 않게."""
    again = again or {}
    return (f'<details class="pj-new" data-fresh-ok{" open" if again else ""}'
            ' ontoggle="var a=document.activeElement;if(this.open&&(a===document.body||this.contains(a)))this.querySelector(\'[name=key]\').focus()">'
            f'<summary class="btn sm ghost" data-pact="pj-new">{ui.icon("add")} 새 프로젝트</summary>'
            f'<form action="{ui.base()}/projects/new" method="post" data-draft="project-new"{" data-draft-redrawn" if again else ""}>'
            + ui.hidden("token", token)
            # pattern 은 서버 검증(PROJECT_KEY_RE)에서 파생 — 따로 적으면
            # 서버만 넓히고 폼이 제출을 막는 "초록인데 안 되는" 형태가 된다
            # (2차 리뷰 C1: 대문자 key 가 정확히 그랬다).
            + '<input type="text" name="key" placeholder="key (영문·숫자·- 2~32자)"'
              f' autocomplete="off" value="{ui.esc(again.get("key", ""))}" '
              f'pattern="{tracker.PROJECT_KEY_RE.pattern.strip("^$")}">'
            + '<input type="text" name="name" placeholder="프로젝트 이름"'
              f' autocomplete="off" value="{ui.esc(again.get("name", ""))}">'
            + '<div class="btns"><button type="submit" class="btn wide">'
              '만들기</button></div></form></details>')


# ---------------------------------------------------------------- 상세 화면

def render_project_detail(token, key, rev=None):
    """없는 key 면 None(호출자가 404). rev 는 project_rev.id — 주면 그 판의
    직전 판과의 diff·전문·되돌리기 버튼을 이력 카드에 펼친다."""
    try:
        conn = tracker.connect()
        try:
            row = tracker.project_get(conn, key)
            if row is None:
                return None
            revs = tracker.project_revs(conn, row["id"])
            issues_rows = tracker.issues_of_project(conn, row["id"])
            ms = tracker.milestones(conn, row["id"])
            ms_counts = tracker.milestone_open_counts(conn, row["id"])
            ppl = tracker.persons(conn, row["id"])
            name_pool = _person_names(conn)
            files = tracker.project_files_for(conn, row["id"])
            cust_link, cust_field = _customer_of(conn, row)
            promised = tracker.promised_issues_of_project(conn, row["id"])
            activity = _activity(conn, [i["id"] for i in issues_rows])
            # 닫힌 처음 이슈의 일이 안 끝났나(이슈 #20134 판단 50) — 일 색인 한 번, 닫힌 이슈가 있을 때만
            works = workspan.safe_index(conn) if any(i["state"] == "done" for i in issues_rows) else {}
            pending = {i["id"]: w for i in issues_rows if i["state"] == "done" and works.get(i["id"])
                       and (w := workspan.pill_word(works[i["id"]], i["id"]))}
            # 브리프·판본 메모의 `#N` 을 이슈로 잇는다(이슈 #715). 확인은
            # **화면 한 장에 한 번** — 판본이 수십이어도 쿼리는 하나다.
            known = tracker.known_refs(
                conn, row["brief"], *[r["note"] or "" for r in revs])
        finally:
            conn.close()
    except sqlite3.Error as e:
        return ui.page("프로젝트", ui.alert("조회 실패", str(e), ""),
                       active="/projects")
    # 머리 「모든 프로젝트」 줄(이슈 #2348 판 2 판단 22) — 개인 메뉴에서 프로젝트 칸이 빠져 목록으로 돌아가는 길이 여기다.
    body = (f'<p class="meta"><a href="{ui.base()}/projects">{ui.icon("format_list_bulleted")} 모든 프로젝트</a></p>'
            + cust_link + _brief_card(token, row, known, cust_field))
    body += _with_empty_lines([
        (ms, _milestones_card(token, row, ms, ms_counts)),
        (ppl, _persons_card(token, row, ppl, name_pool)),
        (files, project_file.render_card(token, row["key"], files))])   # 이슈 #240 1항
    body += _promised_card(promised)
    body += _revs_card(token, row, revs, rev, known)
    body += _issues_card(row, issues_rows, pending)
    body += _activity_card(activity)
    body += _delete_card(token, row, len(issues_rows))
    # 브랜치는 부제에 병기(이슈 #124 1항) — 이슈 처리 때 "어느 브랜치인지"를
    # 상세 첫눈에 본다. 빈 값은 조각 자체 생략(esc 는 ui.page 가 한다).
    br = f' · ⎇ {row["branch"]}' if row.get("branch") else ""
    return ui.page(row["name"], body, active="/projects",
                   subtitle=f'{row["key"]} · '
                            f'{tracker.PROJECT_STATE_LABEL.get(row["state"], "")}'
                            f'{br}')


def _with_empty_lines(parts):
    """절 [(그 절의 행, HTML)] 을 차례대로 — 찬 절은 제 카드이고, 이웃한 빈 절의 한 줄 접이(`ui.empty_fold`)는 카드 하나에 모은다."""
    out = ""
    for filled, group in itertools.groupby(parts, key=lambda p: bool(p[0])):
        html = "".join(h for _rows, h in group)
        out += html if filled else f'<div class="card nolist">{html}</div>'
    return out


def _edit_fields(values, state, customer_field=""):
    """프로젝트 편집 폼의 입력칸 한 벌(순수) — **편집 카드와 초과 되싣기 폼이
    같은 함수를 쓴다.**

    두 벌로 두면 한쪽에만 필드가 늘고 다른 쪽은 조용히 그 값을 떨군다. 실제로
    그렇게 됐다: #106 이 되싣기 폼을 만든 뒤 #124 가 편집 카드에만 `branch` 를
    더해, 상한 초과 화면에서 재제출하면 브랜치가 지워지는 상태로 머지될 뻔했다
    (판 1·2 의 머지 순서가 뒤집히면서 자동 병합이 조용히 통과시켰다).
    **필드를 늘릴 곳은 여기 한 곳이다.**"""
    opts = "".join(
        f'<option value="{s}"{" selected" if s == state else ""}>'
        f'{tracker.PROJECT_STATE_LABEL[s]}</option>'
        for s in tracker.PROJECT_STATES if s != "moved" or state == "moved")
    # 유지보수 표기(이슈 #189 5항) — 값 도메인 0/1 select(체크박스는 미체크
    # 미전송이라 폼 재제출 경로마다 해석이 갈린다). URL 은 tracker 저장
    # 게이트(https?:// 만)를 탄다.
    m = str(values.get("maint") or 0)
    mopts = (f'<option value="0"{" selected" if m != "1" else ""}>일반</option>'
             f'<option value="1"{" selected" if m == "1" else ""}>'
             '유지보수</option>')
    return (f'<input type="text" name="name" value="{ui.esc(values["name"])}">'
            + f'<input type="text" name="app_id" '
              f'value="{ui.esc(values["app_id"])}" '
              'placeholder="appId (예: inswave, site-a)" autocomplete="off">'
            + f'<input type="text" name="branch" '
              f'value="{ui.esc(values["branch"])}" '
              'placeholder="작업 브랜치 (예: develop)" autocomplete="off">'
            + f'<select name="maint">{mopts}</select>'
            + f'<input type="url" name="support_url" '
              f'value="{ui.esc(values.get("support_url") or "")}" '
              'placeholder="기술지원 등록 건 URL (https://…)" '
              'autocomplete="off">'
            + f'<select name="state">{opts}</select>' + customer_field)


def _brief_html(text):
    """브리프 글 — 판마다 다른 세션이 고쳐 쓴 것이라 경로가 어느 PC 의 것인지 모른다."""
    with textlinks.by(None):
        return md_html(text)


def _brief_card(token, row, known=frozenset(), customer_field=""):
    # 맥락 쌓기는 카드 **머리**에 둔다(이슈 #68 2항) — 브리프에 한 줄 얹는
    # 것이 이 화면에서 가장 잦은 동작인데, 전문 textarea 를 열어 맨 위에
    # 손으로 끼워 넣는 길밖에 없었다. 저장 경로는 편집 폼과 같아(brief_set)
    # 판본·되돌리기가 그대로 통한다.
    add = (f'<form action="{ui.base()}/projects/{ui.esc(row["key"])}/context" '
           f'method="post" data-draft="project-note:{ui.esc(row["key"])}">'
           + ui.hidden("token", token)
           + '<textarea name="text" rows="2" placeholder="맥락 한 덩이 — '
             '오늘 정해진 것·바뀐 것"></textarea>'
           + '<div class="btns"><button type="submit" class="btn wide"'
           + ui.tip("브리프 맨 위에 오늘 시각과 함께 얹는다 — 최신이 위")
           + f'>{ui.icon("stacks")} 맥락 쌓기</button></div></form>')
    # 읽기·편집은 이슈 상세와 같은 pane 토글이다(이슈 #68 4항) — 전에는 브리프
    # 전문이 늘 textarea 안에 있어, 읽으러 온 사람에게도 입력칸이 먼저 왔다.
    view = ('<div class="pane view">'
            # 읽기 칸만 링크를 건다(이슈 #715) — 아래 편집 textarea 는
            # 원문 그대로여야 한다. 앵커가 거기 들어가면 다음 저장이
            # 마크업째 브리프에 굳는다.
            + (ui.link_refs(_brief_html(row["brief"]), known)
               if row["brief"].strip()
               else ui.empty("브리프가 비었다 — 맥락을 쌓거나 전문을 써라"))
            + '<div class="btns end"><label class="btn sm ghost" for="edittog-brief"'
            + ui.tip("브리프 전문·이름·appId·브랜치·상태를 고친다")
            + f'>{ui.icon("edit")} 전문 편집</label></div></div>')
    # 유지보수 표기(이슈 #189 5항) — 알약 + 등록 건 바로가기(저장 게이트가
    # https?:// 만 통과시키므로 href 로 안전).
    maint_pill = (ui.pill("warn", "유지보수", ic="engineering")
                  if row.get("maint") else "")
    support = ""
    if row.get("support_url"):
        support = (f'<p class="meta">기술지원 등록 건 '
                   f'<a href="{ui.addr(ui.esc(row["support_url"]))}" target="_blank" '
                   f'rel="noopener">{ui.esc(row["support_url"])}</a></p>')
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">브리프</span>{maint_pill}'
            f'{_state_pill(row["state"])}'
            '</div>' + support + add
            + '<input type="checkbox" class="edittog" id="edittog-brief">'
            + view + '<div class="pane edit">'
            f'<form action="{ui.base()}/projects/{ui.esc(row["key"])}/edit" method="post" data-draft="project-brief:{ui.esc(row["key"])}">'
            + ui.hidden("token", token)
            + _edit_fields({"name": row["name"],
                            "app_id": row.get("app_id") or "",
                            "branch": row.get("branch") or "",
                            "maint": row.get("maint") or 0,
                            "support_url": row.get("support_url") or ""},
                           row["state"], customer_field)
            + '<textarea name="brief" rows="10" placeholder="현재 상태 / 최근 결정'
              ' / 다음 할 일">'
            + f'{ui.esc(row["brief"])}</textarea>'
            + '<input type="text" name="note" placeholder="무엇을 바꿨나 한 줄"'
              ' autocomplete="off">'
            + '<div class="btns"><button type="submit" class="btn wide"'
            + ui.tip("브리프를 이 내용으로 바꾼다 — 이전 판은 변경 이력에 남는다")
            + '>저장</button></div></form>'
            + '<div class="btns end"><label class="btn sm ghost" '
              'for="edittog-brief"'
            + ui.tip("고치기를 멈추고 렌더된 브리프로 돌아간다")
            + f'>{ui.icon("visibility")} 읽기로</label></div></div></div>')


def _row_delete(action, token, field, value, confirm):
    """행 옆 작은 삭제(#760 G3-7) — 일정·담당자 행 공용. 종전엔 accent 주 버튼
    (`.btn`)이 이름 **아래** 한 줄을 통째로 쓰고 확인 없이 지웠다 — 같은 화면
    끝 「프로젝트 삭제」(confirm)와 무게가 정반대였다. 이름 옆 한 줄의 작은
    지우기 단추(`btn sm danger`, #1180 단추 꼴 규칙 4)로 낮추고 되묻는다. 확인 문구는 `merge_queue._btn_form`
    관용구대로 JS 리터럴(`json.dumps`)을 속성으로 escape 한다 — 이름에 `'` 가
    들어도 확인 창이 조용히 사라지지 않는다. 높이는 건드리지 않는다(터치 44px
    하한은 `ui.CSS` 의 coarse 블록이 `.btn` 에 준다)."""
    js = "return confirm(" + json.dumps(confirm, ensure_ascii=False) + ")"
    return (f'<form action="{ui.addr(ui.esc(action))}" method="post"'
            f' style="flex:none;margin:0" onsubmit="{ui.esc(js)}">'
            + ui.hidden("token", token) + ui.hidden(field, value)
            + '<button type="submit" class="btn sm danger"'
            + ui.tip("지운다 — 누르면 한 번 더 묻는다") + '>삭제</button></form>')


def _ms_date_form(token, key, m):
    """마일스톤 날짜 입력칸(이슈 #780 spec 3e) — 달력 보기 ◆ 끌기의 키보드 대체이자,
    달력 플러그인을 끈 설치의 날짜 길."""
    return ('<details class="msdate"><summary>날짜</summary>'
            f'<form method="post" action="{ui.base()}/projects/{ui.esc(key)}/milestone/date">'
            f'{ui.hidden("token", token)}{ui.hidden("mid", m["id"])}'
            f'{ui.hidden("back", f"/projects/{key}")}'
            f'<label>시작 <input type="date" name="start" value="{ui.esc(m["start"] or "")}"></label>'
            f'<label>마감 <input type="date" name="due" required value="{ui.esc(m["due"])}"></label>'
            '<button type="submit" class="btn sm">저장</button></form></details>')


def _milestones_card(token, row, ms, counts=None):
    """일정 카드 — 마일스톤(프로젝트 수준 약속 포함, 별도 개체 없음이 결정).
    counts 는 {마일스톤 id: 미완료 연결 이슈 수}(이슈 #36) — **연결이 하나도
    없는 마일스톤에만** 알약을 안 붙인다. 다 끝낸 마일스톤은 "잔여 0건"으로
    보여야 한다(spec 결정 5): 0건과 '아직 안 엮음'은 다른 상태고, 둘을 같은
    빈 자리로 그리면 3건 엮어 다 끝낸 일정을 "아직 아무것도 안 엮었네"로
    읽는다(독립 리뷰 I1). 일정이 없으면 카드 대신 접이 한 줄이다(`ui.empty_fold`)."""
    counts = counts or {}
    items = ""
    for m in ms:
        span = f'{m["start"]}~{m["due"]}' if m["start"] else f'~{m["due"]}'
        left = counts.get(m["id"])
        left_pill = (f' {ui.pill("idle", f"잔여 {left}건")}'
                     if left is not None else "")
        items += (
            '<div class="row" tabindex="-1"><div class="row-main">'
            f'<div class="row-name">{ui.esc(m["label"])} {_dday_pill(m["due"])}'
            f'{left_pill}</div>'
            f'<div class="row-detail">{ui.esc(span)}</div></div>'
            + _ms_date_form(token, row["key"], m)
            + _row_delete(f'/projects/{row["key"]}/milestone/delete',
                          token, "mid", m["id"],
                          f'「{m["label"]}」 — 이 일정을 지울까요?')
            + '</div>')
    form = (f'<form action="{ui.base()}/projects/{ui.esc(row["key"])}/milestone"'
            f' method="post" data-draft="project-ms:{ui.esc(row["key"])}">'
            + ui.hidden("token", token)
            + '<input type="text" name="label" placeholder="무엇 (개발·테스트·오픈·납품 약속…)"'
              ' autocomplete="off" required>'
            # 날짜 두 칸에 라벨을 단다(#760 G3-25) — 「위는…아래는…」 도움말로
            # 위치를 설명하던 탓에 폰에서 선택기를 열면 지금 어느 칸인지 안
            # 보여 시작일·마감일을 바꿔 넣기 쉬웠다. web/shell.css 의 `.formrow`·
            # `.field`·`.flabel` 관용구로 두 칸을 나란히 세운다.
            + '<div class="formrow"><div class="field">'
              '<label class="flabel" for="ms-start">시작일(선택)</label>'
              '<input type="date" id="ms-start" name="start"></div>'
              '<div class="field">'
              '<label class="flabel" for="ms-due">마감·기준일</label>'
              '<input type="date" id="ms-due" name="due" required></div></div>'
            + '<div class="btns"><button type="submit" class="btn wide">'
              '일정 추가</button></div></form>')
    if not ms:
        return ui.empty_fold("event", "일정 없음", "추가", "ms-none", form, " data-fresh-ok")
    # 일정 행은 링크가 없어 행 자체가 j/k 의 포커스 대상이다(이슈 #780 3k) — 카드 머리·
    # 추가 접이는 링크도 tabindex 도 없어 모집단에서 빠진다.
    return ('<div class="card" data-rows><div class="card-head">'
            f'<span class="card-title">일정</span>'
            f'{ui.pill("idle", str(len(ms)))}</div>'
            f'{items}{_add_fold("일정 추가", "ms-add", form)}</div>')


def _add_fold(label, keep, form):
    """찬 절의 추가 폼 접이. `data-fresh-ok` — 펼침을 기억하고 친 글은 신선도가 따로 보니, 펴 둔 접이가 다시 받기를 막지 않는다."""
    return (f'<details class="fold-inline" data-keep-tab="{keep}" data-fresh-ok>'
            f'<summary>{ui.icon("add")} {label}</summary>{form}</details>')


def _person_names(conn=None):
    """people.json ∪ 이미 쓰인 담당자 이름(spec §담당자). people.json 읽기는
    issues._people_names 와 같은 4줄 중복(모듈 결합 회피가 중복보다 싸다는
    같은 논거). 파손·conn 없음은 그 몫만 빈 목록."""
    import json
    import os
    names = set()
    try:
        with open(wdhome.path("people.json"),
                  encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            names.update(d)
    except (OSError, ValueError):
        pass
    if conn is not None:
        try:
            names.update(r["name"] for r in conn.execute(
                "SELECT DISTINCT name FROM project_person"))
        except sqlite3.Error:
            pass
    return sorted(names)


def _persons_card(token, row, ppl, name_pool=()):
    """담당·이해관계자 카드. 없으면 카드 대신 접이 한 줄이다(`ui.empty_fold`)."""
    items = ""
    for p in ppl:
        role = f' · {ui.esc(p["role"])}' if p["role"] else ""
        items += (
            '<div class="row"><div class="row-main">'
            f'<div class="row-name">{ui.esc(p["name"])}{role}</div></div>'
            + _row_delete(f'/projects/{row["key"]}/person/delete',
                          token, "pid", p["id"],
                          f'「{p["name"]}」 — 담당·이해관계자에서 뺄까요?')
            + '</div>')
    names = "".join(f'<option value="{ui.esc(n)}">' for n in name_pool)
    form = (f'<form action="{ui.base()}/projects/{ui.esc(row["key"])}/person" method="post" data-draft="project-person:{ui.esc(row["key"])}">'
            + ui.hidden("token", token)
            + '<input type="text" name="name" placeholder="이름" '
              'list="pp-names" autocomplete="off">'
            + f'<datalist id="pp-names">{names}</datalist>'
            + '<input type="text" name="role" placeholder="역할 (PO·담당·검수…)"'
              ' autocomplete="off">'
            + '<div class="btns"><button type="submit" class="btn wide">'
              '추가</button></div></form>')
    if not ppl:
        return ui.empty_fold("people", "담당·이해관계자 없음", "추가", "pp-none", form, " data-fresh-ok")
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">담당·이해관계자</span>'
            f'{ui.pill("idle", str(len(ppl)))}</div>'
            f'{items}{_add_fold("담당 추가", "pp-add", form)}</div>')


def _promised_card(rows):
    """약속 롤업 — 연결 이슈의 promised 를 날짜순으로. 새 개체 없음(결정)."""
    if not rows:
        return ""
    items = "".join(
        f'<a class="row" href="{ui.base()}/issues/{r["id"]}">'
        '<div class="row-main">'
        f'<div class="row-name">#{r["id"]} {ui.esc(r["title"])} '
        f'{_dday_pill(r["promised"])}</div>'
        f'<div class="row-detail">약속 {ui.esc(r["promised"])}'
        + (f' · {ui.esc(r["requester"])}' if r.get("requester") else "")
        + '</div></div></a>'
        for r in rows)
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">약속</span>'
            f'{ui.pill("idle", str(len(rows)))}</div>'
            f'{items}</div>')


def _revs_card(token, row, revs, sel, known=frozenset()):
    if not revs:
        return ""
    items = ""
    for i, r in enumerate(revs):
        cur = " · 현재" if i == 0 else ""
        note = (" · " + ui.link_refs(ui.esc(r["note"]), known)
                if r["note"] else "")
        items += (f'<div class="row"><div class="row-main">'
                  f'<div class="row-name">'
                  f'<a href="{ui.base()}/projects/{ui.esc(row["key"])}?rev={r["id"]}">'
                  f'{ui.ts(r["at"])}</a>{cur}</div>'
                  f'<div class="row-detail">{ui.esc(r["author"])}{note}</div>'
                  '</div></div>')
        if sel is not None and r["id"] == sel:
            items += _rev_detail(token, row, revs, i)
    return (f'<details class="card"{" open" if sel is not None else ""}>'
            f'<summary>변경 이력 {len(revs)}판</summary>{items}</details>')


def _rev_detail(token, row, revs, i):
    """revs[i] 판의 펼침 — 직전 판과의 diff + 전문 + (옛 판이면) 되돌리기."""
    cur = revs[i]
    prev_brief = revs[i + 1]["brief"] if i + 1 < len(revs) else ""
    diff_lines = list(difflib.unified_diff(
        prev_brief.splitlines(), cur["brief"].splitlines(),
        fromfile="이전 판", tofile="이 판", lineterm=""))
    diff_html = (f'<pre>{ui.esc(chr(10).join(diff_lines))}</pre>'
                 if diff_lines else ui.empty("직전 판과 같다"))
    out = (f'<div class="row-detail">직전 판과의 차이</div>{diff_html}'
           f'<div class="row-detail">이 판 전문</div>'
           f'<pre>{ui.esc(cur["brief"])}</pre>')
    if i > 0:
        out += (f'<form action="{ui.base()}/projects/{ui.esc(row["key"])}/revert"'
                ' method="post" onsubmit="return confirm('
                "'이 판으로 되돌릴까요? 현재 판은 이력에 남습니다')\">"
                + ui.hidden("token", token) + ui.hidden("rev", cur["id"])
                + '<div class="btns end"><button type="submit" class="btn sm"'
                + ui.tip("브리프를 이 판의 내용으로 되돌린다 — 지금 판도 이력에 남는다")
                + '>이 판으로 되돌리기</button></div></form>')
    return out


def _issues_card(row, rows, pending=None):
    # 이슈 목록의 조작 행(⋯·완료 토글)을 재사용하지 않는 이유: 여기는 프로젝트에서 이슈로 건너가는 **읽기 목록**이다.
    # pending: {이슈 id: 「닫힘 · 일 아직」} — 닫혔는데 일이 안 끝난 처음 이슈는 「완료」가 아니다(이슈 #20134 판단 44·50)
    pending = pending or {}

    def line(r):
        due = f' · 마감 {ui.esc(r["due"])}' if r["due"] else ""
        return (f'<a class="row" href="{ui.base()}/issues/{r["id"]}">'
                '<div class="row-main">'
                f'<div class="row-name">#{r["id"]} {ui.esc(r["title"])} '
                f'{ui.pill("idle", pending.get(r["id"]) or reserve.state_word(r))}'
                f'</div><div class="row-detail">'
                f'갱신 {ui.ts(r["updated"])}{due}</div>'
                '</div></a>')

    if not rows:
        items = ui.empty("연결된 이슈가 없다 — 이슈 상세에서 프로젝트를 고른다")
    else:
        # 열린 것이 먼저, 완료는 접이 안에 최근 완료순(#760 G3-15) — 완료 46건이
        # 옛 rank 순으로 전부 펼쳐져(`tracker._ORDER` 는 완료를 뒤로만 보낸다)
        # 상세에서 가장 긴 절이 끝난 일 목록이었다. /plan 「끝난 것」과 같은 문법.
        done = sorted((r for r in rows if r["state"] == "done"),
                      key=lambda r: r.get("done_at") or r.get("updated") or "",
                      reverse=True)
        items = "".join(line(r) for r in rows if r["state"] != "done")
        if done:
            items += ('<details class="fold-inline">'
                      f'<summary>완료 {len(done)}건</summary>'
                      + "".join(line(r) for r in done) + '</details>')
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">이슈</span>'
            f'{ui.pill("idle", str(len(rows)))}</div>'
            f'{items}</div>')


def _activity(conn, issue_ids, limit=10):
    """연결 이슈들의 결정 로그·리포트·세션 발사를 시각 역순으로 병합.

    세 조회를 **각각** try 로 감싼다 — 활동은 곁들이 정보라, 한 조회의 실패가
    상세 페이지 전체(브리프·이력까지)를 오류 페이지로 바꾸면 안 된다(spec
    '조회 실패는 그 절만 생략'). connect 자체의 실패는 상위가 잡는다 — 그때는
    어차피 아무것도 못 그린다(리뷰 I2)."""
    if not issue_ids:
        return []
    marks = ",".join("?" * len(issue_ids))
    queries = (
        (f"SELECT issue_id, at AS ts, text AS body FROM issue_log"
         f" WHERE issue_id IN ({marks}) ORDER BY id DESC LIMIT ?", "결정"),
        (f"SELECT issue_id, created AS ts, title AS body FROM issue_report"
         f" WHERE issue_id IN ({marks}) ORDER BY id DESC LIMIT ?", "리포트"),
        (f"SELECT issue_id, created AS ts, tmux AS body FROM issue_session"
         f" WHERE issue_id IN ({marks}) ORDER BY id DESC LIMIT ?", "세션 발사"),
    )
    out = []
    for sql, label in queries:
        try:
            for r in conn.execute(sql, [*issue_ids, limit]):
                out.append((r["ts"], r["issue_id"], f'{label} · {r["body"]}'))
        except sqlite3.Error:
            continue
    out.sort(key=lambda t: t[0], reverse=True)
    return out[:limit]


def _activity_card(items):
    if not items:
        return ""
    rows = "".join(
        f'<div class="row"><div class="row-main">'
        f'<div class="row-name">{ui.esc(text)}</div>'
        f'<div class="row-detail">'
        f'<a href="{ui.base()}/issues/{int(iid)}">#{int(iid)}</a> · {ui.ts(at)}</div>'
        '</div></div>'
        for at, iid, text in items)
    return ('<div class="card"><div class="card-head">'
            '<span class="card-title">최근 활동</span></div>'
            f'{rows}</div>')


# ---------------------------------------------------------------- 폼 핸들러

def handle_create(form):
    key = _f(form, "key").strip()
    name = _f(form, "name").strip()
    try:
        conn = tracker.connect()
        try:
            pid = tracker.project_create(conn, key, name)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    if pid is None:
        return 200, render_projects_page(_f(form, "token"), again={"key": key, "name": name}), ""
    return 200, "", f"/projects/{key}"


def handle_edit(key, form):
    """이름·상태·브리프 한 폼. 브리프가 달라졌으면 새 판(author='web')."""
    try:
        conn = tracker.connect()
        try:
            row = tracker.project_get(conn, key)
            if row is None:
                return 404, ui.page("프로젝트", ui.empty("없는 프로젝트다"),
                                    active="/projects"), ""
            brief = norm_brief(_f(form, "brief"))
            picked = _f(form, "customer").strip() if "customer" in form else None
            was = _f(form, "customer_was").strip() if "customer_was" in form else None
            if picked == was:       # 안 바꿨다 — 폼을 그린 뒤 다른 화면에서 고친 연결을 되돌리지 않는다
                picked = was = None
            # 상한은 **늘리는 편집**에만 건다. 저장본과 같은 브리프는 그대로
            # 통과시킨다(기득 인정) — 이미 상한을 넘은 옛 브리프 때문에 이름·
            # 상태만 고치는 편집이 막히면, 고칠 길이 그 화면밖에 없어 사람이
            # 갇힌다(이슈 #106 2항).
            if (brief != row["brief"]
                    and len(brief) > tracker.MAX_BRIEF_CHARS):
                return 200, _edit_over_limit_page(row, form, brief, _customer_of(conn, row, picked, was)[1]), ""
            before = customer.project_of(customer.book(conn), row) if picked is not None else None
            if not tracker.project_update(conn, row["id"], name=_f(form, "name"),
                                          state=_f(form, "state", row["state"]),
                                          app_id=_f(form, "app_id"),
                                          branch=_f(form, "branch"),
                                          maint=_f(form, "maint", "0"),
                                          support_url=_f(form, "support_url")):
                # 돌려보내면 받아진 것으로 읽혀 쓰던 브리프까지 사라진다(이슈 #20683)
                return 200, _edit_refused_page(row, form, brief, "저장하지 못했다", _why_not_saved(row, form),
                                               "아래에서 고쳐 그대로 저장한다(친 글은 남아 있다)",
                                               _customer_of(conn, row, picked, was)[1]), ""
            tracker.brief_set(conn, row["id"], brief,
                              note=_f(form, "note"), author="web")
            if picked is not None:
                _save_customer(conn, key, before, picked, _f(form, "name").strip() or row["name"])
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    return 200, "", f"/projects/{key}"


def _why_not_saved(row, form):
    """`tracker.project_update` 가 거절한 까닭 — 같은 문을 차례로 다시 본다."""
    url = _f(form, "support_url").strip()
    if url and not tracker.SUPPORT_URL_RE.match(url):
        return "기술지원 URL 은 http:// 나 https:// 로 시작하고 빈칸이 없어야 한다"
    if _f(form, "state", row["state"]) not in tracker.PROJECT_STATES:
        return "모르는 상태다"
    return "그 사이 프로젝트가 없어졌다"


def _edit_over_limit_page(row, form, brief, customer_field=""):
    """상한 초과 안내 — **입력을 되싣는 편집 폼**으로 돌려준다(이슈 #106 2항).

    종전엔 alert 한 장뿐인 막다른 페이지라, 방금 고쳐 쓴 브리프가 뒤로가기
    말고는 되찾을 길 없이 사라졌다(맥락 쌓기 경로는 이미 친 글을 되냈다 —
    같은 배려를 편집에도 준다). 여기서 줄여 다시 저장하면 바로 지나간다."""
    return _edit_refused_page(row, form, brief, "브리프가 너무 길다",
                              f"{len(brief)}자 > {tracker.MAX_BRIEF_CHARS}자 상한",
                              "브리프는 현재 상태·다음 할 일만 — 이력은 판본이 맡는다. "
                              "아래에서 줄여 그대로 저장해라(친 글은 안 사라졌다)", customer_field)


def _edit_refused_page(row, form, brief, title, detail, why, customer_field=""):
    """거절 화면 — 까닭과 친 글을 그대로 실은 편집 폼."""
    key = ui.esc(row["key"])
    return ui.page(
        "프로젝트",
        ui.alert(title, detail, why)
        + '<div class="card">'
        # 거절된 글을 그대로 그린 폼이다 — 고쳐 저장하면 편집 폼의 초안과 함께 지워진다(이슈 #20683)
        + f'<form action="{ui.base()}/projects/{key}/edit" method="post" data-draft="project-brief:{key}" data-draft-redrawn>'
        + ui.hidden("token", _f(form, "token"))
        + _edit_fields({"name": _f(form, "name"),
                        "app_id": _f(form, "app_id"),
                        "branch": _f(form, "branch"),
                        "maint": _f(form, "maint", "0"),
                        "support_url": _f(form, "support_url")},
                       _f(form, "state", row["state"]), customer_field)
        + f'<textarea name="brief" rows="14">{ui.esc(brief)}</textarea>'
        + f'<input type="text" name="note" value="{ui.esc(_f(form, "note"))}" '
          'placeholder="무엇을 바꿨나 한 줄" autocomplete="off">'
        + '<div class="btns"><button type="submit" class="btn wide">저장'
          '</button></div></form>'
        + f'<p class="meta"><a href="{ui.base()}/projects/{key}">'
          '← 취소하고 돌아가기</a></p></div>',
        active="/projects")


def prepend_context(brief, text, at):
    """맥락 한 덩이를 브리프 **맨 위**에 시각 머리글과 함께 얹는다(순수).

    아래로 쌓으면 최신을 보려고 매번 끝까지 내려가야 한다 — 브리프를 읽는
    자리는 화면만이 아니라 **발사 프롬프트**라, 위에 있는 몇 줄이 가장 자주
    읽힌다. 머리글에 연·월·일과 시각을 다 적는 것도 같은 이유다: 브리프는
    프롬프트로 화면 밖에 나가 그 순간 글자가 동결되므로, 상대 시각("2시간
    전")이나 연도 없는 날짜는 이튿날 거짓이 된다(이슈 #64 결정).

    빈 입력이면 브리프를 그대로 돌려준다 — 머리글만 쌓이면 브리프가 무덤이 된다."""
    text = (text or "").strip()
    if not text:
        return brief
    stamp = str(at or "")[:16].replace("T", " ")
    body = (brief or "").strip()
    head = f"## {stamp}\n{text}\n"
    return f"{head}\n{body}\n" if body else head


def handle_context_add(key, form):
    """POST /projects/<key>/context — 맥락 쌓기(이슈 #68 2항).

    브리프 전문을 다시 쓰는 편집 폼과 **같은 저장 경로**를 탄다(brief_set) —
    판본이 남아 diff·되돌리기가 그대로 통하고, 상한도 한 곳에서 걸린다."""
    def go(conn, row):
        brief = norm_brief(prepend_context(
            row["brief"], norm_brief(_f(form, "text")), tracker._now()))
        if brief == row["brief"]:
            return 200, "", f"/projects/{key}"      # 빈 제출 — 판본을 안 남긴다
        if len(brief) > tracker.MAX_BRIEF_CHARS:
            return 200, ui.page(
                "프로젝트",
                ui.alert("브리프가 상한을 넘는다",
                         f"{len(brief)}자 > "
                         f"{tracker.MAX_BRIEF_CHARS}자 상한",
                         "맥락을 계속 쌓으면 언젠가 여기 닿는다 — 브리프 편집에서 "
                         "지난 맥락을 간추린 뒤 다시 올려라(옛 판은 이력에 남는다)")
                # 방금 친 맥락을 함께 낸다 — 안 그러면 사용자가 쓴 글이 사라진다.
                + f'<div class="card"><p class="meta">방금 친 맥락 — 복사해 두라'
                  f'</p><pre>{ui.esc(_f(form, "text"))}</pre>'
                  f'<p class="meta"><a '
                  f'href="{ui.base()}/projects/{ui.esc(key)}">← 프로젝트로 돌아가기</a></p>'
                  '</div>',
                active="/projects"), ""
        tracker.brief_set(conn, row["id"], brief, note="맥락 추가", author="web")
        return 200, "", f"/projects/{key}"
    return _with_project(key, go)


def handle_revert(key, form):
    """옛 판으로 되돌리기 — 그 판의 brief 를 **새 판**으로 저장(이력 보존)."""
    rev_raw = _f(form, "rev")
    if not rev_raw.isdecimal():
        return 400, ui.page("프로젝트", ui.empty("판 번호가 아니다"),
                            active="/projects"), ""
    try:
        conn = tracker.connect()
        try:
            row = tracker.project_get(conn, key)
            if row is None:
                return 404, ui.page("프로젝트", ui.empty("없는 프로젝트다"),
                                    active="/projects"), ""
            target = next((r for r in tracker.project_revs(conn, row["id"])
                           if r["id"] == int(rev_raw)), None)
            if target is None:
                return 404, ui.page("프로젝트", ui.empty("없는 판이다"),
                                    active="/projects"), ""
            # 옛 판에 CR 이 섞여 있으면 되돌리는 순간 되살아난다 — 쓰기
            # 경로는 예외 없이 같은 자를 탄다(이슈 #106 리뷰 Minor).
            tracker.brief_set(conn, row["id"], norm_brief(target["brief"]),
                              # 메모는 DB 에 글자로 남는다 — 여기서 ISO 를
                              # 박으면 어떤 렌더 부품도 못 고친다(이슈 #64 2항).
                              note=f'{ui.fmt_dt(target["at"])} 판으로 되돌림',
                              author="revert")
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    return 200, "", f"/projects/{key}"


def _with_project(key, fn):
    """key 해석 + DB 예외 화면 접기 공통 골격. fn(conn, row) -> (code,body,loc)."""
    try:
        conn = tracker.connect()
        try:
            row = tracker.project_get(conn, key)
            if row is None:
                return 404, ui.page("프로젝트", ui.empty("없는 프로젝트다"),
                                    active="/projects"), ""
            return fn(conn, row)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)


def handle_milestone_add(key, form):
    def go(conn, row):
        # 공용 날짜 검증(이슈 #780 spec 3e·D18, controller 판정 T8-b) — 마감
        # 없음·마감 형식·시작 형식·순서, milestone_dates_error 가 내는 이유 전부에
        # 400. 라벨이 빈 경우는 이 검증 밖이라 아래 milestone_add 의 None 갈래가
        # 지금처럼 200 알림으로 접는다.
        why = tracker.milestone_dates_error(_f(form, "start"), _f(form, "due"))
        if why:
            return 400, ui.page(
                "프로젝트",
                ui.alert("일정을 추가하지 못했다", why, ""),
                active="/projects"), ""
        mid = tracker.milestone_add(conn, row["id"], _f(form, "label"),
                                    _f(form, "due"), _f(form, "start"))
        if mid is None:
            return 200, ui.page(
                "프로젝트",
                ui.alert("일정을 추가하지 못했다",
                         "무엇(라벨)과 마감일(날짜)이 필요하다.",
                         "시작일은 선택이지만 날짜 형식이어야 한다."),
                active="/projects"), ""
        return 200, "", f"/projects/{key}"
    return _with_project(key, go)


def handle_milestone_delete(key, form):
    def go(conn, row):
        mid = _f(form, "mid")
        if mid.isdecimal():
            tracker.milestone_delete(conn, row["id"], int(mid))
        return 200, "", f"/projects/{key}"
    return _with_project(key, go)


def _txn(key, fn):
    """연결 + `project_get` + 없는 프로젝트 404 + 닫기 + `sqlite3.Error` 500 골격
    — **평문** 계약 전용(이슈 #780 리뷰 Important 1, controller 판정 T8-c).

    `_with_project` 와 짝(같은 순서: connect → project_get → 404 → fn → close →
    500)이지만 실패를 HTML 페이지로 접지 않는다 — `handle_milestone_date` 는 fetch
    전용이거나 짧은 사유로 접는 평문 계약이라 `_with_project` 를 못 쓴다(그 함수
    docstring). `fn(conn, row) -> (code, body, loc)`."""
    try:
        conn = tracker.connect()
        try:
            row = tracker.project_get(conn, key)
            if row is None:
                return 404, "없는 프로젝트다", ""
            return fn(conn, row)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, str(e) or e.__class__.__name__, ""


def handle_milestone_date(key, form):
    """끌기로 옮긴 마일스톤 날짜 저장(이슈 #37) + 「날짜」 접기 입력칸(이슈
    #780 spec 3e) — 마우스 없이 시작·마감을 한 번에 놓는 키보드 대체.

    `_with_project` 를 안 타는 이유: 그 골격은 실패를 **HTML 페이지**로 접는데
    이 경로는(입력칸 폼도 포함) fetch 전용이거나 짧은 사유로 접는다
    (`issues.handle_reorder` 와 같은 평문 계약 — 성공 본문은 정확히 'ok').
    없는 프로젝트·어긋난 짝은 짧은 사유를 낸다.

    갈래가 둘이다 — `due`(입력칸 폼)와 `date`(달력 끌기).
    상대 이동량(delta) 갈래는 로드맵과 함께 걷혔다(#2348 판 3) — `delta` 키는 읽지 않는다.

    - `due`(입력칸 폼, spec 3e) — 시작·마감을 **한 번에** 절대 날짜로. 시작이
      비면 NULL. 성공 뒤 `back` 이 오면(값은 안 믿는다 — 이 프로젝트 화면 하나로
      302) 302, 없으면 fetch 계약대로 평문 'ok'.
    - `date`(달력 드래그) — 드롭한 **칸의 절대 날짜**. 달력은 칸이 곧 날짜라
      좌표에서 뺄 것이 없다. `due` 만 받는다(`tracker.milestone_set_date`).

    `due` 와 `date` 를 함께 보내면 거절한다(어느 쪽 의도인지 서버가 고를
    일이 아니다)."""
    mid = _f(form, "mid")
    if not mid.isdecimal():
        return 400, "일정 번호가 잘못됐다", ""
    due_raw = _f(form, "due", None)
    if due_raw is not None:
        # 입력칸 폼(이슈 #780 spec 3e) — 시작·마감을 한 번에. 빈 시작은 parse_qs 가 키째
        # 지우므로 None 으로 온다 = 시작일 없음. 끌기 꼴(field·date)과 섞이면 거절.
        if _f(form, "date", None) is not None:
            return 400, "due 와 date 를 함께 보낼 수 없다", ""
        start_raw = _f(form, "start", None) or ""
        why = tracker.milestone_dates_error(start_raw, due_raw)
        if why:
            return 400, why, ""

        def go_dates(conn, row):
            ok = tracker.milestone_set_dates(conn, row["id"], int(mid),
                                             start_raw, due_raw)
            if not ok:
                return 400, "저장되지 않았다 — 대상이 없다", ""
            # back 값은 믿지 않는다 — 돌아갈 곳은 이 프로젝트 화면 하나뿐이다.
            return ((200, "", f"/projects/{key}") if _f(form, "back", "")
                    else (200, "ok", ""))
        return _txn(key, go_dates)
    date_raw = _f(form, "date", None)
    if date_raw is None:
        return 400, "date 가 필요하다", ""

    def go_drag(conn, row):
        ok = tracker.milestone_set_date(conn, row["id"], int(mid),
                                        _f(form, "field"), date_raw)
        return (200, "ok", "") if ok else (
            400, "저장되지 않았다 — 시작일보다 앞당길 수 없거나, 날짜 형식이 아니거나"
                 "(달력은 마감만 옮긴다), 대상이 없다", "")
    return _txn(key, go_drag)


def handle_person_add(key, form):
    def go(conn, row):
        rid = tracker.person_add(conn, row["id"], _f(form, "name"),
                                 _f(form, "role"))
        if rid is None:
            return 200, ui.page(
                "프로젝트", ui.alert("추가하지 못했다", "이름이 비어 있다.", ""),
                active="/projects"), ""
        return 200, "", f"/projects/{key}"
    return _with_project(key, go)


def handle_person_delete(key, form):
    def go(conn, row):
        rid = _f(form, "pid")
        if rid.isdecimal():
            tracker.person_delete(conn, row["id"], int(rid))
        return 200, "", f"/projects/{key}"
    return _with_project(key, go)


def handle_file_delete(key, fid, form):
    """첨부 한 건 삭제(행 + 파일, 이슈 #240 1항) — issues.handle_file_delete
    와 같은 계약. 없는 fid 는 조용히 상세로 돌아간다(이미 지워진 것을 두 번
    누른 폰 탭)."""
    def go(conn, row):
        project_file.delete(conn, row["id"], fid)
        return 200, "", f"/projects/{key}"
    return _with_project(key, go)


def _delete_card(token, row, issue_count):
    """삭제 — 판본·일정·담당자·연결까지 전부, 이슈 행만 남는다. 보관 목적이면
    상태를 '종결'로 바꾸는 게 맞다는 안내를 confirm 에 싣는다(복구 없음)."""
    msg = (f"프로젝트를 지울까요? 판본 이력·일정·담당자와 이슈 {issue_count}건의 "
           "연결이 함께 사라집니다(이슈 자체는 남음). 되돌릴 수 없습니다. "
           "보관만 하려면 상태를 종결로 바꾸세요.")
    return ('<div class="card">'
            f'<form action="{ui.base()}/projects/{ui.esc(row["key"])}/delete" method="post"'
            f' onsubmit="return confirm(\'{ui.esc(msg)}\')">'
            + ui.hidden("token", token)
            + '<div class="btns end"><button type="submit" class="btn sm danger"'
            + ui.tip("프로젝트와 그 브리프 이력·일정·담당을 지운다 — 연결된 이슈는 남는다") + '>'
              f'{ui.icon("delete")} 프로젝트 삭제</button></div></form></div>')


def handle_delete(key, form):
    def go(conn, row):
        tracker.project_delete(conn, row["id"])
        # 첨부 파일(이슈 #240 1항) — 행은 project_delete 가, 파일은 여기서
        # (issues.handle_delete → issue_file.delete_all_files 와 같은 분업).
        project_file.delete_all_files(row["id"])
        return 200, "", "/projects"
    return _with_project(key, go)


# ------------------------------------------------- CLI(raw)·평문 엔드포인트

def handle_brief_raw(key, data, note=""):
    """POST /projects/<key>/brief — CLI(`bin/project-brief set`) 전용 raw 본문.
    (code, 평문). 성공은 프로젝트 URL 한 줄 — 세션이 그대로 보고에 싣는다.

    no-op(같은 본문)도 200 이다 — 세션 재실행이 실패로 보이면 부르는 쪽이
    브리프를 억지로 바꾸는 쪽으로 흐른다."""
    brief = norm_brief(data.decode("utf-8", "replace"))
    if not brief:
        # 빈 raw 본문은 거부 — CLI 도 로컬에서 막지만, curl 직접 호출·본문
        # 유실이 기존 브리프를 소리 없이 지우면 안 된다. 비우기는 화면에서만.
        return 400, "빈 본문이다 — 브리프를 비우려면 관제소 화면에서 해라"
    if len(brief) > tracker.MAX_BRIEF_CHARS:
        return 413, (f"브리프가 상한을 넘는다: {len(brief)}자 > "
                     f"{tracker.MAX_BRIEF_CHARS}자 — 현재 상태·다음 할 일만 남겨라")
    try:
        conn = tracker.connect()
        try:
            row = tracker.project_get(conn, key)
            if row is None:
                return 404, f"없는 프로젝트다: {key} — /projects 에서 먼저 만들라"
            changed = tracker.brief_set(conn, row["id"], brief,
                                        note=(note or "").strip(), author="cli")
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 503, f"DB 오류(다른 쓰기와 경합): {e}"
    verb = "갱신" if changed else "변경 없음"
    return 200, f"{verb} — {OPS_SVC_BASE}/projects/{key}"


def brief_text(key):
    """GET /projects/<key>/brief — 브리프 전문 평문. (code, text)."""
    try:
        conn = tracker.connect()
        try:
            row = tracker.project_get(conn, key)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 503, f"DB 오류: {e}"
    if row is None:
        return 404, f"없는 프로젝트다: {key}"
    return 200, row["brief"]


def index_text():
    """GET /projects/index.txt — `key\\tname\\tstate` 목록(CLI list 용)."""
    try:
        conn = tracker.connect()
        try:
            rows = tracker.project_list(conn)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 503, f"DB 오류: {e}"
    return 200, "\n".join(f'{r["key"]}\t{r["name"]}\t{r["state"]}'
                          for r in rows)


def parse_project_path(path):
    """/projects/<key>[/<action>] → (key, action). 형식 밖은 (None, '')."""
    parts = urllib.parse.unquote(path).strip("/").split("/")
    if len(parts) < 2 or parts[0] != "projects":
        return None, ""
    key = parts[1]
    if not tracker.PROJECT_KEY_RE.fullmatch(key):
        return None, ""
    return key, "/".join(parts[2:])
