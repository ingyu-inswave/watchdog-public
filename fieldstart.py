"""fieldstart — 기술지원 세션 한 번에 띄우기(이슈 #2022).

외근 아침에 사람이 하던 다섯 손(이슈 만들기, 지침 붙이기, 발사 폼 고르기, 살려 둠 켜기, 담당 지정)을 한 번으로
접는다. 길은 셋이다 — 화면 `/field`(폼 토큰), API `POST /api/field/start`(헤더 토큰), CLI `bin/field-start`(API 를
부른다). 셋 다 `start` 하나를 지난다.

- 이슈 제목은 `[기술지원] <날짜> <사이트>` 이고 태그 `기술지원`(+ 사이트 설정 `[field] tags`)이 붙는다. 같은 제목의
  열린 기술지원 이슈가 있으면 새로 만들지 않는다 — 산 세션까지 있으면 띄우지도 않고 그 세션을 알려 준다.
- 본문은 `prompts/field-support.md` 를 채운 것이다(정본은 이슈 #1896 본문).
- 발사는 사람 발사의 알맹이(`issues._launch_core`)를 그대로 쓴다 — 조사만·opus·high·상한 90·알림·권한 생략.
  산 세션 가드(`sessguard.check_start`)를 지난 뒤다. 프리플라이트 확인 화면은
  건너뛴다 — 사람이 누른 단추·명령 자체가 확인이다.
- 뜨면 관제소가 살려 둠을 켠다(`issues._keep_session`) — 세션이 첫 턴에 스스로 켜던 단계를 걷었다.

산 세션에 기록·첨부를 넘기는 길(`sessionchat.forward`)은 이 태그(`FIELD_TAG`)를 본다.
"""
import datetime
import os
import re
import sqlite3
import threading
import urllib.parse

import config
import issues
import sessguard
import sitecfg
import tracker
import ui

FIELD_TAG = "기술지원"
TITLE_HEAD = f"[{FIELD_TAG}]"
PATH = "/field"
START_PATH = "/field/start"
API_PATH = "/api/field/start"
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts", "field-support.md")
SITE_MAX = 40
LOG_HEAD = "[기술지원 시작]"
# 발사 칸 — 화면 발사 폼에서 고르던 값(이슈 #1896 「발사 방법」). `issues.handle_session_launch` 가 검증한 꼴 그대로다.
LAUNCH_OPTS = {"model": "opus", "effort": "high", "ctx_max": 90, "notify": 1,
               "skip_perms": 1, "perm_mode": "", "mode": "probe"}
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_TITLE_RE = re.compile(r"\[" + FIELD_TAG + r"\] \d{4}-\d{2}-\d{2} (.+)")
RECENT_SITES = 10
# 「찾기 → 만들기 → 가드 → 발사 → 살려 둠」을 한 줄로 세운다(머지 전 리뷰 Important). 산 세션 가드는 세션 행이 있어야
# 서는데 그 행은 발사(최대 수십 초)가 돌아온 뒤에 기록된다 — 그 사이 두 번째 누름·두 번째 터미널이 가드를 지나
# 같은 이슈에 살려 둠 켠 세션이 둘 뜬다. 콘솔은 한 프로세스라 모듈 잠금이면 닫힌다.
_START_LOCK = threading.Lock()
# 빠른 명령(이슈 #2395) — 기술지원 이슈의 대화 입력칸에 뜨는 목록의 정본이다. (명령 낱말, 목록에 보일 설명, 입력칸에 넣을 글).
# 지침 본문의 「빠른 명령」 절(`{{quick}}`)도 이 표로 채운다 — 화면이 넣는 글과 세션이 알아듣는 글이 한 자리에서 나온다.
# 「마무리」 글은 지침 「마무리」 절의 트리거와 같아야 한다(그물 `tests/test_fieldstart.py`).
QUICK = (
    ("마무리", "현장 마무리 이슈 띄우기", "마무리"),
    ("고쳐", "고쳐 줘 — 코드 수정·패치", "고쳐 줘"),
    ("패치", "패치 만들어 줘", "패치 만들어 줘"),
    ("답장", "고객에게 보낼 답변 초안", "고객에게 보낼 답변 초안을 만들어 줘"),
    ("메모", "현장 메모로 남기기", "이걸 [현장 메모]로 남겨 줘: "),
)


class Refused(Exception):
    """입력이 틀렸다 — 아무것도 만들지 않았다. 글은 사람에게 그대로 보인다."""


def title_for(site, date):
    return f"{TITLE_HEAD} {date} {site}"


def clean_site(raw):
    """사이트 이름 — 앞뒤 공백을 걷고 1~40자, 제어 문자·줄바꿈·중괄호 없음. 틀리면 `Refused`.

    중괄호를 막는 까닭: 사이트는 지침 본문에 그대로 실리고 발사문 채우기(`prompt_pieces.fill_machine`)가 `{wd_…}`
    꼴을 자리표시로 읽는다 — 채우지 못한 자리표시가 남으면 실행기가 발사를 거절한다."""
    site = (raw or "").strip()
    if any(ord(c) < 0x20 or ord(c) == 0x7f for c in site):
        raise Refused("사이트 이름에 줄바꿈·제어 문자가 있다")
    site = " ".join(site.split())   # 안쪽 공백도 하나로 — 「한빛  은행」과 「한빛 은행」은 같은 제목이다
    if not site:
        raise Refused("사이트 이름이 비었다")
    if len(site) > SITE_MAX:
        raise Refused(f"사이트 이름이 {SITE_MAX}자를 넘는다({len(site)}자)")
    if "{" in site or "}" in site:
        raise Refused("사이트 이름에 중괄호를 쓸 수 없다")
    return site


def clean_date(raw, today=None):
    """`YYYY-MM-DD` 이고 실제 날짜. 비면 오늘(로컬). 틀리면 `Refused`."""
    raw = (raw or "").strip()
    if not raw:
        return (today or datetime.date.today()).isoformat()
    if not _DATE_RE.fullmatch(raw):
        raise Refused(f"날짜는 YYYY-MM-DD 꼴이다: {raw}")
    try:
        datetime.date.fromisoformat(raw)
    except ValueError:
        raise Refused(f"없는 날짜다: {raw}") from None
    return raw


def extra_tags():
    """사이트 설정 `[field] tags` — 기술지원 이슈에 더 붙일 태그(예 `repo:…` 로 발사 자리를 고른다)."""
    v = sitecfg.get("field.tags", "")
    return v if isinstance(v, str) else ""


def is_field(row):
    """기술지원 이슈인가 — 태그 목록에 `FIELD_TAG` 가 있다(`find_open`·`sessionchat.forward` 와 같은 잣대)."""
    try:
        tags = row["tags"] if row is not None else ""
    except (KeyError, IndexError, TypeError):
        tags = ""
    return FIELD_TAG in (tags or "").split(",")


def quick_commands(issue_row):
    """기술지원 이슈의 빠른 명령 → `[{"cmd", "desc", "text"}]`(`QUICK` 차례), 기술지원 이슈가 아니면 `[]`. 대화 면이 입력칸
    목록으로 그린다 — 읽기만 한다."""
    if not is_field(issue_row):
        return []
    return [{"cmd": cmd, "desc": desc, "text": text} for cmd, desc, text in QUICK]


def quick_block():
    """지침 「빠른 명령」 절의 목록 줄 — `QUICK` 에서 짓는다(입력칸에 들어오는 글 그대로)."""
    return "\n".join(f"- 「{text.strip()}」 — {desc}" for _cmd, desc, text in QUICK)


def render_body(site, date, iid, template=None):
    """지침 템플릿의 `{{issue}}`·`{{date}}`·`{{quick}}`·`{{site}}` 를 채운다. 사이트(사람 글)는 맨 뒤에 채운다 — 사이트 글
    속의 자리표시가 다시 채워지지 않게."""
    if template is None:
        with open(TEMPLATE, encoding="utf-8") as f:
            template = f.read()
    return (template.replace("{{issue}}", str(int(iid))).replace("{{date}}", date)
            .replace("{{quick}}", quick_block()).replace("{{site}}", site))


def find_open(conn, title):
    """같은 제목이고 `done` 이 아닌 기술지원 이슈 — 가장 새것 한 행, 없으면 None."""
    for r in conn.execute("SELECT id, tags FROM issue_task WHERE title=? AND state<>'done' ORDER BY id DESC",
                          (title,)):
        if FIELD_TAG in (r["tags"] or "").split(","):
            return tracker.get(conn, r["id"])
    return None


def recent_sites(conn, limit=RECENT_SITES):
    """최근 기술지원 이슈 제목에서 뽑은 사이트 이름(새것부터, 겹침 없이) — 화면 입력칸의 보기 목록."""
    out = []
    for (title,) in conn.execute("SELECT title FROM issue_task WHERE title LIKE ? ORDER BY id DESC LIMIT 200",
                                 (TITLE_HEAD + " %",)):
        m = _TITLE_RE.fullmatch(title or "")
        if m and m.group(1) not in out:
            out.append(m.group(1))
            if len(out) >= limit:
                break
    return out


def _guard(conn, iid):
    """(띄워도 되나, 산 세션 bg, 사유) — `sessguard.check_start`."""
    v = sessguard.check_start(conn, iid)
    if v.ok:
        return True, "", ""
    return False, (v.live[0]["bg"] if v.live else ""), v.reason


def _create(conn, site, date, title):
    """이슈를 만들고 번호로 본문을 채운다 → 행. 담당은 `me`(담당이 비면 이슈 정리자가 「처리」로 띄운다)."""
    tags = ",".join(t for t in (FIELD_TAG, extra_tags()) if t)
    iid = tracker.create(conn, title, tags=tags, owner="me", size="S", inherit_req=False)
    if iid is None:
        raise Refused("이슈를 만들지 못했다")
    tracker.update(conn, iid, body=render_body(site, date, iid))
    tracker.set_launch_preset(conn, iid, model=LAUNCH_OPTS["model"], effort=LAUNCH_OPTS["effort"])
    return tracker.get(conn, iid)


def start(conn, site, date="", *, launch=None, guard=None, today=None):
    """기술지원 시작 한 번 → 결과 사전. 입력이 틀리면 `Refused` 를 올린다(아무것도 안 만들었다).

    칸: `issue`·`created`(이번에 만들었나)·`launched`·`existing`(산 세션이 있어 안 띄웠다)·`bg`·`kept`(살려 둠을
    켰나)·`note`. 띄우지 못했으면 `refused`(가드·자리 거절 — 아무것도 안 떴다) 또는 `failed`(시도했는데 실패)가 서고
    `reason`·`maybe`(떠 있을 수도 있다)가 실린다 — 이슈는 남는다(다시 부르면 같은 이슈에 띄운다).

    `launch`·`guard` 는 시험이 갈아 끼우는 자리다(기본 `issues._launch_core`·`_guard`). `sqlite3.Error` 는 올린다."""
    site = clean_site(site)
    date = clean_date(date, today)
    launch = launch or issues._launch_core
    guard = guard or _guard
    with _START_LOCK:
        return _start_locked(conn, site, date, launch, guard)


def _keep(conn, iid, bg, out):
    """살려 둠을 켜고(멱등) 결과를 `out` 에 싣는다 → 켰나."""
    try:
        kept, _cancelled = issues._keep_session(conn, iid, bg)
    except sqlite3.Error as e:
        kept, out["note"] = False, f"살려 둠을 켜지 못했다 — {e}"
    out["kept"] = kept
    if not kept:
        out["note"] = out["note"] or f"살려 둠을 켜지 못했다 — 세션 {bg} 행이 없다"
    return kept


def _start_locked(conn, site, date, launch, guard):
    title = title_for(site, date)
    row = find_open(conn, title)
    created = row is None
    out = {"issue": None, "created": created, "launched": False, "existing": False, "bg": "",
           "kept": False, "note": ""}
    if row is not None:
        ok, live_bg, why = guard(conn, row["id"])
        out["issue"] = row["id"]
        if not ok:
            if live_bg:
                # 산 세션이 있다 — 띄우지 않되 살려 둠은 다시 켠다(멱등). 첫 발사 때 못 켰거나 손으로 띄운 세션이면
                # 「살아 있다」고 답한 뒤 배치 정리가 멈춘다(머지 전 리뷰 Minor).
                out.update(existing=True, bg=live_bg)
                _keep(conn, row["id"], live_bg, out)
                return out
            return {**out, "refused": True, "reason": why}
    else:
        row = _create(conn, site, date, title)
        out["issue"] = row["id"]
        ok, live_bg, why = guard(conn, row["id"])
        if not ok:
            return {**out, "refused": True, "reason": why}
    iid = row["id"]
    res = launch(conn, iid, row, dict(LAUNCH_OPTS), issues.session_prompt(row, LAUNCH_OPTS["mode"]))
    if res.kind != "ok":
        issues._log_launch_fail(conn, iid, res.reason, res.maybe)
        key = "refused" if res.kind == "refuse" else "failed"
        # 떠 있을 수도 있으면 세션 id 를 싣는다 — 기록이 없어 가드가 못 보니, 다시 누르면 중복이다.
        return {**out, key: True, "reason": res.reason, "maybe": res.maybe, "bg": res.bg or ""}
    out.update(launched=True, bg=res.bg)
    if _keep(conn, iid, res.bg, out):
        tracker.add_log(conn, iid, f"{LOG_HEAD} 세션 {res.bg} — 살려 둠 켬")
    else:
        tracker.add_log(conn, iid, f"{LOG_HEAD} 세션 {res.bg} — {out['note']}")
    return out


def issue_url(iid):
    return f"{config.OPS_SVC_BASE.rstrip('/')}/issues/{int(iid)}"


# ── API·화면 손잡이 ───────────────────────────────────────────────────────


def _run(site, date):
    """(코드, 결과 사전) — 입력 오류 400, 발사 거절 409, 발사 실패 502(떠 있을 수도 있으면 500), DB 오류 500."""
    try:
        conn = tracker.connect()
        try:
            got = start(conn, site, date)
        finally:
            conn.close()
    except Refused as e:
        return 400, {"ok": False, "error": str(e)}
    except sqlite3.Error as e:
        return 500, {"ok": False, "error": f"저장소 오류 — {e}"}
    obj = {"ok": True, "issue": got["issue"], "url": issue_url(got["issue"]), "launched": got["launched"],
           "existing": got["existing"], "bg": got["bg"], "kept": got["kept"], "note": got["note"]}
    if got.get("refused"):
        return 409, {**obj, "ok": False, "error": got["reason"]}
    if got.get("failed"):
        return (500 if got.get("maybe") else 502), {**obj, "ok": False, "error": got["reason"],
                                                    "maybe": bool(got.get("maybe"))}
    return 200, obj


def parse_body(raw, content_type=""):
    """API 본문 → (site, date). JSON(`application/json`) 또는 폼 인코딩. JSON 이 깨졌으면 `Refused`."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else (raw or "")
    if "json" in (content_type or "").lower():
        import json
        try:
            obj = json.loads(text or "{}")
        except ValueError:
            raise Refused("JSON 본문을 못 읽었다") from None
        if not isinstance(obj, dict):
            raise Refused("JSON 본문은 객체여야 한다")
        return str(obj.get("site") or ""), str(obj.get("date") or "")
    form = urllib.parse.parse_qs(text, keep_blank_values=True)
    return (form.get("site") or [""])[0], (form.get("date") or [""])[0]


def handle_api(raw, content_type=""):
    """POST /api/field/start → (코드, 응답 사전). 응답 칸 `{ok, issue, url, launched, existing, bg, kept, note}`,
    실패면 `error`(이슈를 만들었으면 `issue` 도)."""
    try:
        site, date = parse_body(raw, content_type)
    except Refused as e:
        return 400, {"ok": False, "error": str(e)}
    return _run(site, date)


def handle_form(form):
    """POST /field/start(화면 폼, 토큰은 라우트가 쟀다) → (코드, 본문, 302 목적지). 띄웠거나 산 세션이 있으면 그 이슈
    상세로, 그 밖은 알림 화면이다."""
    site = (form.get("site") or [""])[0]
    date = (form.get("date") or [""])[0]
    code, obj = _run(site, date)
    if obj.get("ok"):
        return 302, "", f"/issues/{int(obj['issue'])}"
    back = (f'<p class="meta"><a href="{ui.addr(f"/issues/{int(obj["issue"])}")}">이슈 #{int(obj["issue"])} 열기</a>'
            " — 이슈는 남아 있다.</p>" if obj.get("issue") else "")
    if obj.get("maybe"):
        why = (f"세션 {obj.get('bg') or '(id 모름)'} 이 떠 있을 수도 있다 — /sessions?view=rounds 에서 확인해라. "
               "기록이 없어 다시 누르면 중복 세션이 뜬다")
    elif code == 409:
        why = "거절 사유를 풀고 다시 눌러라 — 같은 이슈에 띄운다"
    else:
        why = "고친 뒤 다시 눌러라 — 같은 이슈에 띄운다"
    body = (ui.alert("기술지원 세션을 띄우지 못했다", obj.get("error") or f"HTTP {code}", why) + back
            + f'<p class="meta"><a href="{ui.addr(PATH)}">기술지원 시작으로 돌아가기</a></p>')
    return code, ui.page("기술지원 시작", body, active="/issues"), ""


def render_page(token, *, today=None):
    """GET /field — 사이트(최근 기술지원 사이트 보기 목록)·날짜(기본 오늘)·「기술지원 시작」 단추."""
    try:
        conn = tracker.connect()
        try:
            sites = recent_sites(conn)
        finally:
            conn.close()
    except sqlite3.Error:
        sites = []
    day = (today or datetime.date.today()).isoformat()
    opts = "".join(f'<option value="{ui.esc(s)}"></option>' for s in sites)
    body = ('<div class="card"><div class="card-head"><span class="card-title">'
            f'{ui.icon("support_agent")} 기술지원 시작</span></div>'
            '<p class="meta">오늘 나가는 고객사 이름을 적고 누르면 기술지원 이슈를 만들고(있으면 그 이슈) 조사만 세션을 '
            '띄운 뒤 살려 둠을 켠다. 그 이슈의 세션 대화로 사진·파일을 보내면 된다. 이미 산 세션이 있으면 새로 띄우지 '
            '않고 그 이슈로 간다.</p>'
            f'<form action="{ui.base()}{START_PATH}" method="post"'
            # 두 번 누름 막기 — 발사가 수십 초 걸린다(정본은 서버 잠금 `_START_LOCK`, 이건 손맛)
            ' onsubmit="var b=this.querySelector(\'button\');if(b){b.disabled=true}">'
            + ui.hidden("token", token)
            + '<div class="formrow">'
            + '<div class="field"><span class="flabel">사이트</span>'
            f'<input type="text" name="site" required maxlength="{SITE_MAX}" list="field-sites" '
            'autocomplete="off" placeholder="고객사 이름" aria-label="사이트"></div>'
            + '<div class="field"><span class="flabel">날짜</span>'
            f'<input type="date" name="date" value="{ui.esc(day)}" aria-label="날짜"></div></div>'
            + f'<datalist id="field-sites">{opts}</datalist>'
            + '<div class="btns end"><button type="submit" class="btn sm"'
            + ui.tip("기술지원 이슈를 만들고 조사만 세션을 띄운 뒤 살려 둠을 켠다")
            + f'>{ui.icon("support_agent")} 기술지원 시작</button></div></form></div>')
    return ui.page("기술지원 시작", body, active="/issues")
