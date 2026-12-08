"""「저장소」 화면 `/repos` — 등록된 저장소에 일을 맡길 수 있나, 안 되면 왜이고 무엇을 하면 되나(이슈 #20028 판 1).

판정은 `repo_state` 하나가 낸다. 이 모듈은 그 사전을 HTML 로 옮기기만 하고 무엇이 되는지를 다시 정하지 않는다. 여는 길은
git 을 부르지 않고 DB 에 쓰지 않는다(결정 62) — 연결을 `query_only` 로 잠근다.

행은 `rowpanel.row` 다. 누르면 폰은 아래 시트, 그 밖은 오른쪽 판(`web/rowpanel.js`)이 열리고 내용은 숨은 `.rp-info` 의 복제다.
복제본이라 안에 `id` 를 두지 않는다. 폰 둘째 줄(`.rs-mt`)과 표 칸 다섯(`.rs-cell`)을 함께 싣고 `web/repos.css` 가 폭에 따라 하나를
보인다. 점검하는 동안의 글과 아이콘도 행과 판에 이미 들어 있어, 스크립트는 `rs-busy` 를 달기만 한다(결정 43). 점검은
`handle_check` 하나가 받는다.

손잡이: 목록 뿌리 `data-repos`, 행 `data-key="repo-<키>"`(안 고른 이슈 행은 `unpicked`, 주소 조각도 같은 이름이다), 점검 폼 `data-repo-check="<키>"`, 「모두 점검」 `data-repo-check-all`.
더하기, 폴더 고르기, 끄고 켜기, 프로젝트 기본은 여는 단추만 여기 있다(`go_form`). 그 뒤의 걸음은 `repos_steps` 가 그린다.
새 이슈로 맡기거나 담는 단추는 주소 `?new=<키>&for=<이름>#new` 로 가는 링크다(`new_link`). 그 쿼리일 때만 글이 채워진 새 이슈 판과 그
스크립트가 실린다(`newissue.preset`) — 쿼리가 없으면 이 화면의 `n`·빠른 액션 단추·끌어 놓기는 다른 화면과 같다.
결정 번호는 `specs/2026-12-07-repos-screen-mockups/decisions.md`, 글과 꼴은 같은 폴더의 `work/app.js`·`app.css` 가 정본이다.
"""
import datetime as _dt
import sys
import time
import urllib.parse

import fetchstate
import merge_rows
import repo_state
import repos
import rowpanel
import tracker
import ui

PATH = "/repos"
CHECK_PATH = "/repos/check"
FIND_PATH, PREVIEW_PATH, OFF_PATH = "/repos/find", "/repos/preview", "/repos/off"      # 걸음을 여는 길 — 받는 쪽은 `repos_steps`
PROJECT_PATH = "/repos/project"
UNPICKED = "unpicked"                                # 「저장소를 안 고른 이슈」 행의 `data-key` 이자 주소 조각
FAIL_TEXT = "저장소를 읽지 못했다"

# 상태 여섯 갈래(결정 7) → 아이콘·색. 빨강은 「세션을 못 띄운다」, 노랑은 「세션은 뜨지만 그 뒤가 막혔다」, 회색 시계는 「기다리면 된다」.
STATE = {"ok": ("check_circle", "rs-c-ok"), "wait": ("schedule", "rs-c-off"), "fix": ("priority_high", "rs-c-warn"),
         "nolaunch": ("warning", "rs-c-bad"), "off": ("pause_circle", "rs-c-off"), "run": ("progress_activity", "rs-c-run")}
# 되는 일 한 칸 → 아이콘·색. 막힌 것은 무거움으로 `warn`·`bad` 를 가른다(`_fact`).
FACT = {"ok": ("check", "rs-c-ok"), "wait": ("schedule", "rs-c-off"), "warn": ("priority_high", "rs-c-warn"),
        "bad": ("warning", "rs-c-bad"), "none": ("remove", "rs-c-off"), "off": ("pause_circle", "rs-c-off")}
_FIX = {"bad": "nolaunch", "fix": "fix", "wait": "wait"}             # 손볼 것의 무거움 → `STATE`
CAPS = (("session", "세션"), ("merge", "머지"), ("push", "push"), ("deploy", "배포"), ("code", "코드"))
_SUMMARY = (("nolaunch", "세션 못 띄우는 곳"), ("fix", "손볼 곳"), ("wait", "기다리면 되는 곳"), ("off", "꺼짐"))


# ── 조각 ─────────────────────────────────────────────────────────────

def _ic(pair):
    return f'<span class="{pair[1]}">{ui.icon(pair[0])}</span>'


def _fact(j, name):
    """되는 일 한 칸의 아이콘·색. 판정의 `bad` 는 노랑과 빨강을 함께 든다 — 세션이거나 폴더가 없으면 빨강, 아니면 노랑이다."""
    c = j["caps"][name]
    if c["s"] == "bad":
        return FACT["bad" if name == "session" or not j["folder"] else "warn"]
    if c["s"] == "none" and c["cell"] == "꺼짐":
        return FACT["off"]
    return FACT[c["s"]]


def _link(href, label_html, cls):
    return f'<a class="{cls}" href="{ui.addr(ui.esc(href))}">{label_html}</a>'


PC_LABEL = "PC 에서 할 일로 담기"


def new_link(key, want, label, cls="rs-btn"):
    """글이 채워진 새 이슈 판을 여는 링크 — 주소에는 이름만 싣는다. `label` 이 HTML 이면 부른 쪽이 이스케이프한다."""
    q = urllib.parse.urlencode({k: v for k, v in (("new", key), ("for", want)) if v})
    return _link(f"{PATH}?{q}#new", label, cls)


def _fold(title, body_html):
    return (f'<details class="rs-fold"><summary><span>{ui.esc(title)}</span>{ui.icon("expand_more")}</summary>'
            f'{body_html}</details>')


def _note(text):
    return f'<p class="rs-note">{ui.esc(text)}</p>'


def outside():
    """사외 길로 연 화면인가 — 더하기·묶기·켜기를 잠근 채 보인다(결정 32). 정작 막는 것은 길이다(`repos_steps.handle`)."""
    return bool(repos.outside_refusal("add"))


def go_form(path, token, fields, inner_html, attrs=""):
    """걸음으로 가는 폼 — 스크립트는 `data-repo-go` 를 잡아 같은 판에서 바꾸고, 없으면 답이 온전한 쪽이다. `attrs` 는 폼에 더 달 속성."""
    hidden = "".join(f'<input type="hidden" name="{k}" value="{ui.esc(v)}">' for k, v in {"token": token, **fields}.items())
    return f'<form method="post" action="{ui.url(path)}" data-repo-go{attrs}>{hidden}{inner_html}</form>'


def waiting(html, text):
    """평소 글과, 보낸 동안 대신 서는 글(폼의 `rs-send` 가 켠다)."""
    return (f'<span class="rs-id">{html}</span><span class="rs-wt" role="status">{ui.icon(STATE["run"][0])}'
            f'{ui.esc(text)}</span>')


def go_row(path, token, fields, name, tail_html, text):
    """누르면 다음 걸음으로 가는 두 줄 행(`ul.rs-rows` 의 한 칸) — `text` 는 보낸 동안의 글."""
    return go_form(path, token, fields, (
        f'<button type="submit" class="rs-fr"><span><b>{ui.esc(name)}</b><span class="rs-tail">{waiting(tail_html, text)}</span></span>'
        f'{ui.icon("chevron_right")}</button>'))


SAY = '<p class="rs-say" role="alert" data-repo-say></p>'               # 보내다 생긴 오류가 서는 자리(스크립트가 채운다)
FETCHING = "GitHub 에서 받는 중 · 길면 20초"


def _pick_form(j, token):
    return go_form(FIND_PATH, token, {"bind": j["key"]}, '<button type="submit" class="rs-btn">'
                   f'{waiting("폴더 고르기", "찾는 중")}</button>')


def _on_lock(j):
    """「다시 켜기」를 잠그는 까닭, 없으면 빈 글 — 무엇이 돌지 보일 수 없으면 확인을 못 받는다(결정 57)."""
    if outside():
        return "다시 켜기는 사내 화면에서만 된다."
    blind = "무엇이 돌지 보일 수 없다"
    if not j["folder"]:
        return f"{'폴더가 없어' if j['path'] else '이 PC 에 묶은 폴더가 없어'} {blind}. 폴더를 고른 뒤에 켤 수 있다."
    if not j["probed_at"]:
        return f"아직 점검하지 않아 {blind}. 점검한 뒤에 켤 수 있다."
    return "" if j["manifest_ok"] or j.get("absent") else f"선언 파일이 깨져 {blind}. 고치고 점검한 뒤에 켤 수 있다."


def _power(j, token):
    """판 맨 끝 — 켜진 저장소는 「끄기」, 꺼진 저장소는 「다시 켜기」. 폴더가 없어 잠겼으면 그 옆에서 폴더를 고른다."""
    if j["enabled"]:
        act, why = go_form(OFF_PATH, token, {"key": j["key"]}, '<button type="submit" class="rs-btn rs-dan">'
                           f'{waiting("이 저장소 끄기", "여는 중")}</button>'), ""
    elif why := _on_lock(j):
        act = ('<button type="button" class="rs-btn" disabled>다시 켜기</button>'
               + (_pick_form(j, token) if not j["folder"] and not outside() else ""))
    else:
        act = go_form(PREVIEW_PATH, token, {"kind": "enable", "key": j["key"]}, '<button type="submit" class="rs-btn">'
                      f'{waiting("다시 켜기", FETCHING)}</button>')
    return f'<div class="rs-end"><div class="rs-btns">{act}</div>{_note(why) if why else ""}{SAY}</div>'


def _busy_text(after=""):
    """「점검 중 · 앞 점검 」과 「점검하지 못했다 · 앞 점검 」 — 평소에는 감춘다. 앞은 `rs-busy`, 뒤는 `rs-undone` 이 켠다."""
    return (f'<span class="rs-run"><b class="{STATE["run"][1]}">점검 중</b> · {after}</span>'
            f'<span class="rs-und"><b class="{STATE["fix"][1]}">점검하지 못했다</b> · {after}</span>')


def _held(j):
    """원격에 못 닿아 받아 둔 선언으로 본 결과인가 — `(그런가, 그것을 받은 시각)`. 못 받은 뒤에 점검했을 때만이다(점검 뒤에 다른
    화면의 받기가 실패한 것은 이 결과와 상관없다). 메모리 기록이라 콘솔이 다시 켜지면 사라진다(`fetchstate`)."""
    miss_at, held_at = fetchstate.miss(j["key"])
    return (True, held_at) if miss_at and j["sha"] and miss_at <= j["probed_at"] else (False, "")


def _held_text(at, now):
    when = merge_rows._when(at, now)
    return f"GitHub 에 못 닿았다. {when} 에 받아 둔 선언으로 본 결과다." if when else (
        "GitHub 에 못 닿았다. 받아 둔 선언으로 본 결과다.")


def _check_form(j, token, now):
    """판 맨 위(결정 44) — 왼쪽에 언제 잰 값인가, 오른쪽에 「점검 다시」. 원격에 못 닿은 결과면 그 아래에 그렇게 적는다(결정 52)."""
    at = merge_rows._when(j["probed_at"], now)
    held, held_at = _held(j)
    return (f'<div class="rs-chk"><span class="rs-at">{_busy_text()}'
            f'{ui.esc(f"{at} 점검한 결과" if at else "아직 점검하지 않았다")}</span>'
            f'<form method="post" action="{ui.url(CHECK_PATH)}" data-repo-check="{ui.esc(j["key"])}">'
            f'<input type="hidden" name="token" value="{ui.esc(token)}">'
            f'<input type="hidden" name="key" value="{ui.esc(j["key"])}">'
            f'<button type="submit" class="rs-txt">{ui.icon("refresh")}점검 다시</button></form></div>'
            + (_note(_held_text(held_at, now)) if held else ""))


def _fix_box(f, j=None, token=""):
    btns = ""
    if f["pick"]:
        btns += '<span class="rs-tail">폴더 고르기는 사내 화면에서만 된다</span>' if outside() else _pick_form(j, token)
    if f["cmd"]:
        btns += f'<button type="button" class="rs-btn rs-copy" data-copy="{ui.esc(f["cmd"])}">명령 복사</button>'
    if f.get("code"):
        btns += f'<button type="button" class="rs-btn rs-copy" data-copy="{ui.esc(f["code"])}">선언 복사</button>'
    if f["todo"]:
        btns += new_link(j["key"], f["todo"]["id"], PC_LABEL if f["todo"]["pc"] else "세션에 맡기기")
    if f["go"]:
        btns += _link(f["go"][1], ui.esc(f["go"][0]), "rs-btn")
    raw = (f'<details class="rs-raw"><summary>검사 결과 원문</summary><code class="rs-cmd">{ui.esc(f["raw"])}</code></details>'
           if f["raw"] else "")
    return (f'<div class="rs-fix rs-f-{f["kind"]}"><h3>{_ic(STATE[_FIX[f["kind"]]])}{ui.esc(f["title"])}</h3>'
            + "".join(f"<p>{ui.esc(x)}</p>" for x in f["lines"])
            + (f'<code class="rs-cmd">{ui.esc(f["cmd"])}</code>' if f["cmd"] else "")
            + (f'<code class="rs-cmd">{ui.esc(f["code"])}</code>' if f.get("code") else "") + raw
            + (f'<div class="rs-btns">{btns}</div>' if btns else "") + (SAY if f["pick"] else "") + "</div>")


def _status(j, token):
    """손볼 것이 없을 때의 상태 줄 — 있으면 손볼 것 칸이 같은 말을 하므로 두지 않는다(3절)."""
    if j["fixes"]:
        return "".join(_fix_box(f, j, token) for f in j["fixes"])
    say = "세션을 띄워 일을 맡길 수 있다" if j["enabled"] else "새 세션과 머지를 받지 않는다. 기록은 남아 있다"
    return (f'<div class="rs-st">{_ic(STATE[j["state"]])}<p><b class="{STATE[j["state"]][1]}">{ui.esc(j["word"])}</b>'
            f'<span class="rs-tail">{say}</span></p></div>')


def _facts(j):
    out = ""
    for name, label in CAPS:
        c = j["caps"][name]
        cells = (f'{_ic(_fact(j, name))}<b>{label}</b><span class="rs-tail">{ui.esc(c["text"])}</span>'
                 + (ui.icon("chevron_right") if c["href"] else ""))
        out += "<li>" + (_link(c["href"], cells, "rs-fact") if c["href"] else f'<span class="rs-fact">{cells}</span>') + "</li>"
    return f'<h3 class="rs-sub">되는 일</h3><ul class="rs-facts">{out}</ul>'


def auto_list(auto):
    """사람 없이 도는 일의 목록 — 판과 확인 화면이 같은 글을 보인다."""
    return '<ul class="rs-cmds">' + "".join(
        f'<li><b>{ui.esc(a["what"])}</b><span class="rs-tail">{ui.esc(a["when"])}</span>'
        + (f'<code class="rs-cmd">{ui.esc(a["cmd"])}</code>' if a["cmd"] else "") + "</li>" for a in auto) + "</ul>"


def _auto(j):
    """사람 없이 도는 일(결정 42·56). 꺼졌거나 선언이 깨졌으면 판정이 빈 목록을 내고, 배치 push 만 따로 돈다(8.4절). 폴더가 없으면
    선언 사본에 적힌 일도 돌지 않으므로 목록을 안 보인다."""
    if not j["auto"] or not j["folder"]:
        return _note("지금 사람 없이 도는 것은 배치 push 하나다." if j["caps"]["push"]["s"] == "ok"
                     else "지금은 사람 없이 도는 일이 없다.")
    return _fold(f"사람 없이 도는 일 {len(j['auto'])}", auto_list(j["auto"]))


def _unpicked_text(j):
    """등록 정보의 「안 고른 이슈」 — 전체 기본이면 몇 건이, 프로젝트 기본이면 몇 프로젝트가 여기로 오나."""
    n = len(j["projects"])
    if j["default"]:
        return f"{j['unpicked']}건이 여기" + ("서 뜬다" if j["can_launch"] else " 걸려 있다")
    return f"프로젝트 {n}곳의 이슈가 여기로 온다" if n else "여기로 오지 않는다"


def kv(rows):
    return '<dl class="rs-kv">' + "".join(f"<dt>{k}</dt><dd>{ui.esc(v)}</dd>" for k, v in rows) + "</dl>"


def _registry(j):
    decl = ("아직 못 읽었다" if not j["path"] or not j["probed_at"]
            else f"정상 · 커밋 {j['sha'][:7]}" if j["manifest_ok"] else "없음 · 게이트 없음" if j.get("absent") else "깨짐")
    rows = ((repos.origin_word(j["github"]), j["github"] or "없음"), ("기본 브랜치", j["base"]), ("이 PC 의 폴더", j["path"] or "없음"),
            ("폴더 신뢰", "아직 모른다" if not j["path"] else "있음" if j["trusted"] else "없음"), ("선언 파일", decl),
            ("소속", "팀 저장소" if j["team"] else "개인 저장소"), ("안 고른 이슈", _unpicked_text(j)))
    return _fold("등록 정보", kv(rows))


def _info(j, token, now):
    """판과 시트의 내용(결정 11) — 점검 → 손볼 것 → 열린 이슈와 새 이슈(결정 36) → 되는 일 → 사람 없이 도는 일 → 등록 정보 → 끄기·켜기."""
    n = j["open_issues"]
    go = (_link(f"/issues?view=list&tag=repo:{j['key']}", f"<b>열린 이슈 {n}건 보기</b>{ui.icon('chevron_right')}", "rs-go")
          if n else "")
    if j["can_launch"]:
        go += new_link(j["key"], "", f"<b>이 저장소에 새 이슈 맡기기</b>{ui.icon('chevron_right')}", "rs-go")
    return (f'<div class="rs-k">{_check_form(j, token, now)}{_status(j, token)}{go}{_facts(j)}'
            f'<div class="rs-folds">{_auto(j)}{_registry(j)}</div>{_power(j, token)}</div>')


# ── 목록 ─────────────────────────────────────────────────────────────

def row_html(j, token, *, now=None, busy=False):
    """저장소 하나의 행(뿌리 `data-key="repo-<키>"`). `busy` 면 점검 중 꼴로 선다."""
    now = now or _dt.datetime.now()
    icon, cls = STATE[j["state"]]
    tail = j["tail"] + (f" 외 {j['more']}" if j["more"] else "")
    title = (f'<span class="rs-nm" title="{ui.esc(j["word"])} · {ui.esc(tail)}"><b>{ui.esc(j["name"])}</b>'
             f'<span class="rs-key">{ui.esc(j["key"])}</span></span>')
    cells = "".join(
        f'<span class="rs-tl rs-cell" title="{ui.esc(j["caps"][k]["text"])}"><span class="rs-vh">{label} </span>'
        f'<span class="rs-cap {_fact(j, k)[1]}">{ui.icon(_fact(j, k)[0])}<span>{ui.esc(j["caps"][k]["cell"])}</span></span></span>'
        for k, label in CAPS)
    line = (f'<span class="rs-tl rs-mt">{_busy_text("앞 점검 ")}<b class="{cls}">{ui.esc(j["word"])}</b> · {ui.esc(tail)}</span>')
    return rowpanel.row(
        key=f"repo-{j['key']}", icon=icon, title_html=title, tail_html=line + cells, info_html=_info(j, token, now),
        icon_html=f'<span class="rs-run">{_ic(STATE["run"])}</span><span class="rs-idle">{_ic((icon, cls))}</span>',
        cls="rs-r" + (" rs-busy" if busy else ""), attrs=rowpanel.FULL)


def _summary(judged):
    by = {s: sum(1 for j in judged if j["state"] == s) for s, _t in _SUMMARY}
    bits = [f"{text} {by[s]}" for s, text in _SUMMARY if by[s]]
    return f"{len(judged)}곳 · " + (" · ".join(bits) or "모두 일할 수 있다")


def _checked(judged, now):
    """절 머리의 점검 시각 — 켜진 저장소 가운데 가장 오래된 것(8.7절). 꺼진 저장소는 주기 점검이 안 재므로 뺀다."""
    on = [j["probed_at"] for j in judged if j["enabled"]]
    never = sum(1 for at in on if not at)
    if never:
        return f"점검하지 않은 곳 {never}"
    return f"{merge_rows._when(min(on), now)} 점검" if on else ""


def _net(judged, now):
    """절 머리 아래 한 줄 — 원격에 못 닿아 받아 둔 선언으로 본 저장소. 모두 그렇지 않으면 어느 것인지 앞에 적는다."""
    held = [(j["name"], _held(j)[1]) for j in judged if _held(j)[0]]
    if not held:
        return ""
    who = "" if len(held) == len(judged) else (
        " · ".join(n for n, _at in held[:3]) + (f" 외 {len(held) - 3}" if len(held) > 3 else "") + ": ")
    return who + _held_text(min(at for _n, at in held), now)


def _add_form(token, label, cls):
    """더하기 단추 — 사외면 잠긴 채 서고 까닭은 띠(`_band`)가 말한다(결정 32)."""
    face = ui.icon("add") + label
    if outside():
        return f'<button type="button" class="{cls}" disabled>{face}</button>'
    return go_form(FIND_PATH, token, {}, f'<button type="submit" class="{cls}" data-repo-add>{waiting(face, "찾는 중")}</button>')


def _band():
    return (f'<p class="rs-band">{ui.icon("info")}<span>사외에서 연 화면이다. 더하기, 폴더 고르기, 다시 켜기는 사내 화면에서만 된다.'
            "</span></p>" if outside() else "")


def _empty(token):
    """등록이 하나도 없다 — 다음 걸음 하나만 보인다."""
    return (f'<div data-repos><div class="rs-hd"><p class="rs-sum">등록된 저장소가 없다</p></div>{_band()}'
            '<div class="rs-empty"><h2>아직 일할 저장소가 없다</h2>'
            '<p>저장소를 하나 더해야 세션을 띄우고 머지를 받을 수 있다.</p>'
            f'{_add_form(token, "저장소 더하기", "rs-btn rs-pri")}</div></div>')


def render_list(judged, token, *, now=None):
    """「등록된 저장소」 절(뿌리 `data-repos`) — 화면과 점검 답이 같이 쓴다. `judged` 는 `repo_state.judge_all` 의 값(등록 순)."""
    now = now or _dt.datetime.now()
    if not judged:
        return _empty(token)
    heads = "".join(f"<span>{label}</span>" for _k, label in CAPS)
    return (f'<div data-repos><div class="rs-hd"><p class="rs-sum">{ui.esc(_summary(judged))}</p>'
            f'{_add_form(token, "더하기", "rs-btn")}</div>{_band()}'
            f'<section class="rs-sec"><div class="rs-sh"><h2>등록된 저장소</h2>'
            f'<span class="rs-aside">{ui.esc(_checked(judged, now))}</span>'
            f'<button type="button" class="rs-txt" data-repo-check-all data-ptr-press>{ui.icon("refresh")}모두 점검</button></div>'
            f'<p class="rs-note rs-net">{ui.esc(_net(judged, now))}</p>'
            f'<div class="rs-thead" aria-hidden="true"><span class="rs-th0">저장소</span>{heads}</div>'
            f'<div class="rs-list">{"".join(row_html(j, token, now=now) for j in judged)}</div></section></div>')


# ── 저장소를 안 고른 이슈 ────────────────────────────────────────────

def _default_head(d, key, n):
    """`(행 제목, 행 꼬리 HTML, 판 머리 HTML)` — 전체 기본이 서는 것, 못 뜨는 것, 등록에 없는 것, 없는 것."""
    count = f"열린 이슈 {n}건" if n else "열린 이슈 없음"
    rest = " · 프로젝트마다 다르게 정할 수 있다"
    if d is None:
        title = f"전체 기본 저장소 {key}: 등록돼 있지 않다" if key else "전체 기본 저장소가 없다"
        say = f"안 고른 열린 이슈 {n}건이 뜰 곳이 없다" if n else "안 고른 이슈가 뜰 곳이 없다"
        return title, f'<b class="rs-c-bad">뜰 곳 없음</b> · {count}', (
            f'<div class="rs-st">{_ic(STATE["nolaunch"])}<p><b>{ui.esc(title)}</b><span class="rs-tail">{say}</span></p></div>')
    cls = STATE[d["state"]][1]
    word = f'<b class="{cls}">{ui.esc(d["word"])}</b> · ' if d["state"] != "ok" else ""
    if d["can_launch"]:
        title, tail = f"{d['name']} 에서 뜬다", count + rest
        say = f"안 고른 열린 이슈 {n}건이 여기서 뜬다" if n else "안 고른 이슈가 여기서 뜬다"
    else:
        title, tail = d["name"], word + count + rest
        say = f"안 고른 열린 이슈 {n}건이 여기 걸려 있다" if n else "안 고른 이슈가 뜨지 못한다"
    return title, tail, (f'<div class="rs-st">{_ic(STATE[d["state"]])}<p><b>{ui.esc(d["name"])}</b> '
                         f'<span class="rs-key">{ui.esc(d["key"])}</span><span class="rs-tail">{word}전체 기본. {say}</span></p></div>')


def follow(name):
    """「전체 기본 <이름> 을 따른다」 — `name` 이 빈 글이면(기본이 없다) 「전체 기본을 따른다」."""
    return f"전체 기본 {repo_state.josa(name, '을', '를')} 따른다" if name else "전체 기본을 따른다"


def default_html(judged, facts, token):
    """「저장소를 안 고른 이슈」 절(결정 23) — 프로젝트 줄을 누르면 그 기본을 고르는 걸음이다. 전체 기본은 보이기만 한다. `facts` 는
    `repo_state.collect` 의 값(`default`·`unpicked`·`projects`)."""
    by = {j["key"]: j for j in judged}
    title, tail, head = _default_head(by.get(facts["default"]), facts["default"], facts["unpicked"])
    base = by[facts["default"]]["name"] if facts["default"] in by else facts["default"]

    def rows(picked):
        return '<ul class="rs-rows">' + "".join(
            "<li>" + go_row(PROJECT_PATH, token, {"project": p}, name, (
                f'<b class="rs-c-off">{ui.esc(by[k]["name"] if k in by else k)}</b> · 이 프로젝트의 기본' if k
                else ui.esc(f"{base} · 전체 기본을 따름" if base else "전체 기본을 따름")), "여는 중") + "</li>"
            for p, name, k in facts["projects"] if bool(k) is picked) + "</ul>"
    own = sum(1 for _p, _name, k in facts["projects"] if k)
    rest = len(facts["projects"]) - own
    info = '<div class="rs-k" data-repo-unpicked>' + head + _note("프로젝트에 기본을 정하면 그 프로젝트의 이슈는 그쪽이 먼저다. 이슈에서 직접 고른 것이 가장 먼저다.")
    if own:
        info += f'<h3 class="rs-sub">기본을 정한 프로젝트 {own}</h3>{rows(True)}'
    info += SAY + '<div class="rs-folds">'
    if rest:
        info += _fold((repo_state.josa(base, "을", "를") if base else "전체 기본을") + f" 따르는 프로젝트 {rest}", rows(False))
    info += (_note("전체 기본은 PC 의 설정 파일에서 정한다. 여기서 바꾸면 멈춘 머지 큐가 풀린 것처럼 보일 수 있어 보이기만 한다.")
             + "</div></div>")
    row = rowpanel.row(key=UNPICKED, icon="", icon_html="", info_html=info, cls="rs-r rs-def", attrs=rowpanel.FULL,
                       title_html=f'<span class="rs-nm"><b>{ui.esc(title)}</b></span><span class="rs-pt">저장소를 안 고른 이슈</span>',
                       tail_html=f'<span class="rs-tl rs-mt">{tail}</span>')
    return (f'<section class="rs-sec"><div class="rs-sh"><h2>저장소를 안 고른 이슈</h2></div>'
            f'<div class="rs-list">{row}</div></section>')


# ── 화면 ─────────────────────────────────────────────────────────────

def _failed(e):
    """판정이 던졌다 — 「저장소가 없다」와 헷갈리지 않게 말한다."""
    return (f'<div class="rs-fix rs-f-bad rs-fail"><h3>{_ic(STATE["nolaunch"])}{FAIL_TEXT}</h3>'
            '<p>저장소가 없어진 것은 아니다. 조금 뒤 다시 읽는다.</p>'
            f'<details class="rs-raw"><summary>오류 원문</summary><code class="rs-cmd">{ui.esc(f"{type(e).__name__}: {e}")}</code>'
            f'</details><div class="rs-btns"><a class="rs-btn" href="{ui.url(PATH)}">{ui.icon("refresh")}다시 읽기</a></div></div>')


def content(token):
    """`(판정 목록, 본문)` — 화면, 점검 답, 쓰기를 마친 답(`repos_steps`)이 같이 쓴다."""
    conn = tracker.connect()
    try:
        conn.execute("PRAGMA query_only=1")            # 여는 길은 쓰지 않는다(결정 62)
        facts = repo_state.collect(conn)
    finally:
        conn.close()
    judged = [repo_state.judge(key, facts) for key in facts["repos"]]
    return judged, render_list(judged, token, now=facts["now"]) + (default_html(judged, facts, token) if judged else "")


def handle_check(form, token):
    """`POST /repos/check` 의 몸통 — 받고 잰 뒤(`repos.check_now`) 다시 그린 본문을 `(HTTP 코드, 사전)` 으로 낸다.

    `list` 는 화면 본문 그대로이고 스크립트가 거기서 그 저장소의 행과 절 머리만 골라 바꾼다. `at` 은 판정을 읽기 시작한 때다 — 여러
    점검이 함께 돌 때 먼저 그린 답이 늦게 와도 절 머리를 되돌리지 않게 한다. `ok` 가 거짓이면 이번에 잰 값이 적히지 않은 것이라
    화면은 앞 결과를 둔다. `net` 이 거짓이면 원격에 못 닿아 받아 둔 선언으로 쟀다."""
    key = repos._form(form, "key")
    code, got = repos.check_now(key)
    if code != 200:
        return code, {"ok": False, "key": key, "error": got["error"], "toast": f"점검하지 못했다. {got['error']}"}
    at = time.time_ns() // 1000
    judged, body = content(token)
    name = next((j["name"] for j in judged if j["key"] == key), key)
    ok, net = got["recorded"], got["fetched"] is not False
    toast = (f"{name} 점검하지 못했다" if not ok else f"{name} 점검했다" if net
             else f"{name} 점검했다. GitHub 에 못 닿아 받아 둔 선언으로 봤다")
    return 200, {"ok": ok, "key": key, "net": net, "at": at, "list": body, "toast": toast}


# 스크립트가 없으면 판이 열리지 않는다 — 판의 내용을 행 아래에 펴서 점검, 끄기, 켜기에 닿게 한다
_NOSCRIPT = ('<noscript><style>.rs .rs-r{flex-wrap:wrap}.rs .rs-r .rp-info{display:block!important;flex:0 0 100%;min-width:0;'
             'grid-column:1/-1;box-sizing:border-box;padding:0 16px 16px}.rs .rs-r .rp-cue{display:none}</style></noscript>')


def shell(body, tail=""):
    """이 화면의 틀 — 걸음의 온전한 쪽(`repos_steps.render_page`)은 스크립트(`tail`) 없이 쓴다. 저장소 고르기의 스타일은 프로젝트 기본을
    고르는 걸음과 새 이슈 판이 쓴다."""
    return ui.page("저장소", f'<style>{ui.REPOS_CSS}{ui.REPOPICK_CSS}</style><div class="rs"><div class="rs-wrap">{body}</div></div>{tail}', active=PATH)


def _new_sheet(judged, token, q):
    """주소가 청한 새 이슈 판 — 청하지 않았거나, 모르는 키나 이름이거나, 그새 풀린 손볼 것이면 빈 글이다."""
    key, want = ((q.get(k) or [""])[0] for k in ("new", "for"))
    if not (key or want):
        return ""
    import newissue              # 늦은 import — newissue 가 issues 를 싣는다
    p = newissue.preset(judged, key, want)
    return newissue.block(token, PATH, p) if p else ""


def _added(q):
    """방금 담은 이슈의 알림 — 숫자만 받는다. 쿼리는 셸(`web/toast_url.js`)이 주소에서 지운다."""
    n = (q.get("added") or [""])[0]
    return ui.toast(f"#{int(n)} 담김 — 보기", f"/issues/{int(n)}?back={PATH}") if n.isdecimal() and len(n) < 10 else ""


def render_page(token="", q=None):
    """`GET /repos` — 화면 한 장. `q` 는 주소의 쿼리(`parse_qs` 꼴)로 `new`·`for`·`added` 를 읽는다."""
    q, new = q or {}, ""
    try:
        judged, body = content(token)
        new = _new_sheet(judged, token, q)
    except Exception as e:  # noqa: BLE001 — 못 읽은 것은 화면이 말한다
        print(f"[repos] 저장소 판정 실패: {type(e).__name__}: {e}", file=sys.stderr)
        body = _failed(e)
    # 행 → 판: 밀기 엔진(폰 상세 시트)이 먼저, 그다음 판 스크립트(`todos.render_page` 관용)
    return shell(body, f"{_NOSCRIPT}{_added(q)}<script>{ui.SWIPE_JS}</script><script>{ui.ROWPANEL_JS}</script>"
                       f"<script>{ui.REPOS_JS}</script>{new}")
