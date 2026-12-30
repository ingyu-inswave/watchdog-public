"""다음 할 일 그림(이슈 #1327, 시안 `specs/2026-10-27-next-action-mockups/`) — 이슈 상세 머리 한 줄, 알림함 묶음 머리
행(`row_html`), 진단 조각. 판정은 `next_action.decide` 가 했다. 여기는 그리기만 한다.

- 「지금」 손댈 것 조각 입구(`render_fragment`, `/now/next`)는 「지금」 화면과 함께 걷었고(#20145 판 2), 그 절을 그리던
  `now_list` 도 걷었다(#20192). 옛 다음 할 일 카드(`render_card`)는 지웠다.
- 아이콘 하나는 뜻 하나(아이콘 표). 이름은 `ui.icon("이름")` 글자 그대로 써야 `icon_scan` 이 줍는다."""
import datetime as dt
import html as html_mod
import json
import re
import sqlite3
import sys
import time
import urllib.parse

import askcard
import codestage_view
import defaults
import diagnose
import driver
import flow
import gatelog
import issue_face
import issues
import next_action as na
import now_view
import repo_pick
import repos
import reserve
import resvtime
import rowpanel
import sessionlist as sl
import tracker
import ui
import workspan

PATH = "/now/next"                 # 옛 「지금」 손댈 것 조각 주소 — 콘솔이 빈 조각으로 답한다(#20145 판 2, `console.OLD_NOW_FRAGS`)
LINE_ACTION = "todoline"            # 이슈 상세 머리 한 줄 조각 `/issues/<id>/todoline`(B12)
SEEN_ACTION = "seen"                # 「봤음」 POST `/issues/<id>/seen`(결정 28)
LAST_TTL_S = 15 * 60                # 읽기 실패 때 다시 내는 마지막 값의 수명 — 그보다 낡은 값은 「못 읽었다」만(할 일 조각이 읽는다)


def _hm(at):
    d = _parse(at)
    if d is None:
        return ""
    return d.strftime("%H:%M") if d.date() == dt.date.today() else d.strftime("%m-%d %H:%M")


def _parse(at):
    try:
        return dt.datetime.fromisoformat(str(at)) if at else None
    except ValueError:
        return None


def _josa(word):
    """받침 있으면 「이」, 없으면 「가」 — 한글 아닌 끝 글자는 「가」."""
    c = ord(word[-1]) - 0xAC00 if word else -1
    return "이" if 0 <= c <= 11171 and c % 28 else "가"


def _ic(kind, lit=True):
    """갈래 아이콘 — 색은 갈래 표시색(`k-<갈래>`)이 아이콘에만 붙는다(토큰 계획). 멈춤은 채우지 않는다(결정 24).
    lit=False 면 색 없이(수 줄의 0 갈래, 결정 10)."""
    if kind == "ask":
        ic = ui.icon("contact_support")
    elif kind == "fail":
        ic = ui.icon("report_problem")
    elif kind == "stall":
        ic = ui.icon("pause_circle")
    elif kind == "acct":
        ic = ui.icon("perm_identity")
    elif kind in ("launch", "due"):
        ic = ui.icon("play_arrow")      # 「띄울 차례」 갈래 표식(이슈 #1487 아이콘 표), `due` 는 끊긴 것이라 내 차례 색이다
    elif kind in ("resv", "past"):
        ic = ui.icon("event")           # 예약과 지난 예약 — 색으로 가른다(이슈 #20018 시안 9절)
    elif kind == "evt":
        ic = ui.icon("account_tree")    # 머지를 기다리는 예약
    elif kind in ("close", "done", "left"):
        ic = ui.icon("check_circle")    # `left` 는 남은 일이 있거나 못 읽은 닫힌 이슈 — 같은 아이콘에 색만 회색이다(이슈 #20621)
    elif kind == "pend":
        ic = ui.icon("schedule")        # 닫혔는데 일이 안 끝난 처음 이슈(이슈 #20134) — 끝남의 체크 대신 기다림 시계
    elif kind == "run":
        ic = ui.icon("progress_activity")
    elif kind == "held":
        ic = ui.icon("snooze")          # 내가 미룸 — 「밀어 둔 결정」과 같은 뜻
    elif kind == "archived":
        ic = ui.icon("inventory_2")
    elif kind == "dep":
        ic = ui.icon("hourglass_top")
    elif kind == "unknown":
        ic = ui.icon("cloud_off")       # 세션 상태에 닿지 못했다(이슈 #20621)
    elif kind == "coord":
        ic = ui.icon("subdirectory_arrow_right")
    else:
        ic = ui.icon("description")
    return f'<span class="nx-ic{" k-" + kind if lit else ""}">{ic}</span>'


# ── 단추 ───────────────────────────────────────────────────────────────────

def _cls(filled, sec=False):
    if filled:
        return "btn sm"
    return "btn sm ghost nx-b" + (" sec" if sec else "")


def _link(href, label, ic_html, tip, *, filled=False, sec=False, blank=False, main=False, attrs=""):
    tgt = ' target="_blank" rel="noopener"' if blank else ""
    nav = " data-nav-main" if main else ""
    return (f'<a class="{_cls(filled, sec)}"{nav} href="{ui.addr(ui.esc(href))}"{tgt}{ui.tip(tip)}{attrs}>'
            f'{ic_html} {ui.esc(label)}</a>')


def _post(action, token, label, ic_html, tip, *, fields=(), confirm="", filled=False, sec=False, main=False,
          attrs="", form_attrs=""):
    onsubmit = (' onsubmit="return confirm(' + ui.esc(json.dumps(confirm, ensure_ascii=False)) + ')"'
                if confirm else "")
    nav = " data-nav-main" if main else ""
    return (f'<form class="nw-f" action="{ui.addr(ui.esc(action))}" method="post"{onsubmit}{form_attrs}>'
            + ui.hidden("token", token) + "".join(ui.hidden(k, v) for k, v in fields)
            + f'<button type="submit" class="{_cls(filled, sec)}"{nav}{ui.tip(tip)}{attrs}>{ic_html} {ui.esc(label)}'
              '</button></form>')


def _menu(items_html):
    if not items_html:
        return ""
    return ('<details class="rowmenu"><summary aria-label="이 행의 다른 동작"' + ui.tip("이 행의 다른 동작")
            + f'>{ui.icon("more_horiz")}</summary><div class="rmenu">{items_html}</div></details>')


def _open_item(iid, *, go=False):
    """⋯ 메뉴 「이슈 열기」. go: 폰 행 누름의 도착지 표식(`rowpanel.GO`, 이슈 #20169)을 단다 — 주 동작이 바꾸는 폼인 행에서."""
    mark = rowpanel.GO if go else ""
    return f'<a class="mi" href="{ui.addr(f"/issues/{int(iid)}")}"{mark}>{ui.icon("open_in_new")} 이슈 열기</a>'


def retry_confirm(h):
    """재시도 확인 창 글(결정 33) — 이 행은 「뒤 요청이 없고 base 에 아직 안 든」 실패만이라 그 사실을 말한다. base
    포함을 못 쟀으면(git 오류 등) 그렇다고 말한다."""
    base = h.get("base") or "base"
    if h.get("in_base") is None:
        tail = f"같은 브랜치의 뒤 요청은 없다. {base} 에 이미 들었는지는 확인하지 못했다 — 들었다면 빈 머지 커밋이 생긴다."
    else:
        tail = f"같은 브랜치의 뒤 요청은 없고 {base} 에는 아직 들지 않았다."
    return f"{h.get('branch') or '이 브랜치'} 를 머지 큐에 다시 올린다. {tail} 재시도할까?"


def _main_action(d, *, token, filled=False, back=flow.NOW_BACK):
    """앞선 갈래의 주 동작 단추 하나(+ 보조 단추 html) — 알림함 묶음 머리 행과 상세 머리 한 줄이 같이 쓴다."""
    h, act = d["hit"], d["action"]["kind"]
    if d["kind"] == "ask":
        if act == "answer" and h.get("ask_card"):          # 팀원 요청 — 일반 결정 길(`#idec`)은 한 줄 안내라 요청 카드로 바로(I-2)
            return _link(askcard.card_loc(h.get("dec_iid") or h["iid"]), askcard.GOTO_TEXT, ui.icon("forum"),
                         "요청 카드에서 답한다", filled=filled, main=True), ""
        if act == "answer":
            return _link(f'/issues/{h.get("dec_iid") or h["iid"]}#idec', "답하기", ui.icon("call_split"),
                         "이슈 상세의 결정 카드에서 답한다", filled=filled, main=True), ""
        if act == "perm":
            return _link(h["href"], d["action"]["label"], ui.icon(sl.PERM_ICON), sl.PERM_TIP, filled=filled, main=True), ""
        # 「reply」(세션 물음)는 웹 터미널 붙기 단추였다 — 걷었다(이슈 #2395). 세션을 보는 화면으로 연다
        href = f'/issues/{h["iid"]}' if h.get("iid") is not None else f'/sessions?s={h.get("bg8") or ""}'
        return _link(href, "열기", ui.icon("open_in_new"), "세션을 보는 화면을 연다", filled=filled, main=True), ""
    if d["kind"] == "fail":
        main = _post(f'/merge/{h["rid"]}/retry', token, "재시도", ui.icon("replay"),
                     "실패한 머지 요청을 큐에 다시 올린다",
                     fields=(("back", flow.NOW_RETRY_BACK if back == flow.NOW_BACK else back),),
                     confirm=retry_confirm(h), filled=filled, main=True)
        sec = ""
        if gatelog.linked({"id": h["rid"], "gate_log": h.get("gate_log")}):
            sec = _link(f'/merge/{h["rid"]}/log', "로그", ui.icon("history"), "머지 게이트 로그 — 실패한 테스트가 여기 있다",
                        sec=not filled)
        return main, sec
    if d["kind"] == "acct":
        return _link(h.get("href") or "/infra/claude", "계정 화면", ui.icon("perm_identity"),
                     "Claude 계정 화면을 연다 — 다시 로그인하는 명령이 거기 있다", filled=filled, main=True), ""
    if d["kind"] == "rep":
        main = _link(f'/issues/{h["iid"]}/report/{h["rid"]}', "리포트 열기", ui.icon("description"),
                     "이 판의 결과 리포트를 연다", filled=filled, main=True)
        sec = _post(f'/issues/{h["iid"]}/{SEEN_ACTION}', token, "봤음", ui.icon("visibility"),
                    "열지 않고 봤음으로 둔다 — 다음 할 일에서 빠진다", fields=(("back", back),), sec=not filled,
                    form_attrs=f' data-seen="{int(h["iid"])}"' + ('' if filled else ' data-sw="seen"'))
        return main, sec
    return "", ""


def _stall_resumes(r):
    """멈춤 행의 「다시 띄우기」가 `/sessions/launch` 폼인가(아니면 상세 링크 — 밀기 동작이 아니다). 닫을 차례 행과 못 띄우는 이슈
    (`launch_shut`, 이슈 #20676)는 아니다."""
    return (r.get("stall") or "none") in ("cut", "next", "stopped") and not now_view.stall_closing(r) and not r.get("launch_shut")


def _stall_main(r, token, *, filled=False, back=flow.NOW_BACK, sw=False):
    """멈춤 주 동작 「다시 띄우기」(돈 회차가 없으면 「띄우기」) — 지금 멈춤 카드 행과 같은 갈래. sw: 폼에 밀기 동작 `data-sw="resume"` 을 단다.
    닫을(닫을지 정할) 차례 행은 이슈를 여는 링크다 — 띄우기를 주 동작으로 두지 않는다(이슈 #20018)."""
    iid = r["iid"]
    if now_view.stall_closing(r):
        return _link(f"/issues/{iid}", "열기", ui.icon("open_in_new"), "이슈를 열어 결과를 보고 닫는다", filled=filled, main=True)
    pc, word = r.get("launch_pc") or "", na.launch_word(r)
    if r.get("launch_shut"):
        return (f'<a class="nw-shut" data-nav-main href="{ui.addr(f"/issues/{int(iid)}#launch")}"{ui.tip("이슈를 열어 못 띄우는 까닭을 본다")}>'
                f'{ui.icon("lock")} {ui.esc(word)}</a>')
    if _stall_resumes(r):
        return _post("/sessions/launch", token, word, ui.icon("play_arrow"), "멈춘 회차의 다음 회차를 띄운다",
                     fields=(("iid", str(iid)), ("s", r.get("bg8") or ""), ("back", back), *((("pc", pc),) if pc else ())),
                     filled=filled, main=True, form_attrs=' data-sw="resume"' if sw else "")
    return _link(f"/issues/{iid}#launch", word, ui.icon("play_arrow"),
                 "세션을 띄워 이 이슈를 맡긴다 — 상세의 발사 폼", filled=filled, main=True)


# ── 다음 할 일 행(알림함 묶음 머리) ───────────────────────────────────────────────────

def _meta(d):
    h, k = d["hit"], d["kind"]
    if k == "ask":
        age = na.age_text(h.get("wait_min"))
        return f'<span class="why">{ui.esc(h["word"])}</span>' + (f" · {ui.esc(age)}" if age else "")
    if k == "fail":
        parts = [x for x in (_hm(h.get("at")), h.get("detail")) if x]
        return '<span class="why">머지 게이트 실패</span>' + "".join(f" · {ui.esc(p)}" for p in parts)
    if k == "stall":
        return now_view._stall_meta(h["row"])
    if k == "acct":
        return '<span class="why">재로그인 필요</span> · 다시 로그인하는 명령은 계정 화면에 있다'
    return f'<span class="why">리포트 {ui.esc(_hm(h.get("at")))}</span> · {ui.esc(h.get("rtitle") or "")}'


def _fail_line(h):
    closed = " · 이슈는 닫혔지만 머지는 안 됐다" if h.get("closed") else ""
    return (f'<p class="nx-v">{ui.esc(h.get("repo_label") or "")} · {ui.esc(h.get("base") or "")} ← '
            f'{ui.esc(h.get("branch") or "")} · 큐 {int(h["rid"])}{ui.esc(closed)}</p>')


def _extra(d):
    h, k = d["hit"], d["kind"]
    out = ""
    if k == "ask" and h.get("q"):
        out = f'<p class="nx-q">「{ui.esc(h["q"])}」</p>'
    elif k == "fail":
        out = _fail_line(h)
    elif k == "rep" and h.get("verdict"):
        out = f'<p class="nx-v">{ui.esc(h["verdict"])}</p>'
    if d.get("also"):
        out += f'<p class="nx-also">그 밖에 {ui.esc(" · ".join(d["also"]))}</p>'
    return out


def _title(d):
    h = d["hit"]
    if d["kind"] == "acct":
        return h["name"], h.get("href") or "/infra/claude"
    if h.get("iid") is not None:
        return f'#{h["iid"]} {h.get("title") or ""}', f'/issues/{h["iid"]}'
    return h.get("title") or h.get("bg8") or "", f'/sessions?s={h.get("bg8") or ""}'


def row_html(d, *, token, hidden=False, back=flow.NOW_BACK):
    """다음 할 일 행 하나(알림함 묶음 머리) — 갈래 아이콘 · 제목 · 상태 줄 · 물은 말/요약 · 「그 밖에」, 오른쪽(폰은 아래) 동작 줄.
    back: 동작 뒤 돌아올 곳(`flow.back_loc` 값). 알림함 묶음 머리(2라운드)는 `flow.NOTIF_BACK` 을 주고, 그때 멈춤의
    보조 동작(대기로·닫기 등 — 이슈 목록으로 돌아가는 이슈 상태 바꾸기)은 싣지 않는다."""
    k, h = d["kind"], d["hit"]
    sec, menu = "", ""
    swipe = ""          # 밀기 방향 표식(이슈 #1229) — 갈래마다 정한 것만, 없으면 그 방향 밀기 없음
    if k == "stall":
        r = h["row"]
        main = _stall_main(r, token, back=back, sw=True)
        secs = now_view._stall_secondary(r, token) if back == flow.NOW_BACK else []
        sec = "".join(f'<span class="nw-sec">'
                      + now_view._form(href, token, fields, label, ic, cls="btn sm ghost nx-b sec", attrs=ui.tip(tip))
                      + '</span>' for label, ic, href, fields, tip in secs)
        # 왼쪽 밀기는 보조 동작 첫 줄(끊긴 회차는 보관, 그 밖은 대기로) — 폰 문서에 있는 ⋯ 메뉴 쪽 폼에만 단다(`.nw-sec` 은
        # 데스크톱 판이라 같은 폼이 한 행에 둘 생기지 않게 비운다). 「닫기」는 밀기에 두지 않는다
        left = now_view.stall_left(r, secs)
        menu = _menu("".join(now_view._form(href, token, fields, label, ic, cls="mi", sw=left if i == 0 else "")
                             for i, (label, ic, href, fields, _tip) in enumerate(secs)) + _open_item(r["iid"]))
        if left:
            swipe += f' data-swipe-l="{left}"'
        if _stall_resumes(r):
            swipe += ' data-swipe-r="resume"'
    else:
        main, sec = _main_action(d, token=token, back=back)
        items = ""
        if k == "fail":
            dismiss_back = flow.NOW_DISMISS_BACK if back == flow.NOW_BACK else back
            items += now_view._form(f'/merge/{h["rid"]}/dismiss', token, (("back", dismiss_back),),
                                    "내리기", ui.icon("delete_outline"), cls="mi")
        if h.get("iid") is not None:
            items += _open_item(h["iid"])
        menu = _menu(items)
        if k == "rep":
            swipe = ' data-swipe-l="seen"'          # 봤음 폼(`sec`)은 데스크톱에서도 보이는 단추 하나뿐이라 겹치지 않는다
    text, href = _title(d)
    key = f'nx-{k}-{h["iid"]}' if h.get("iid") is not None else f'nx-{k}-{h.get("bg8") or h.get("name") or ""}'
    attrs = f' data-kind="{k}"'
    if h.get("iid") is not None:
        attrs += f' data-iid="{int(h["iid"])}"'
    attrs += swipe
    if hidden:
        attrs += " hidden"
    return (f'<div class="nx-row" data-nav-item data-key="{ui.esc(key)}"{attrs}>{_ic(k)}'
            f'<div class="nx-main"><a class="nx-t" href="{ui.addr(ui.esc(href))}" title="{ui.esc(text)}">'
            f'{ui.esc(text)}</a><p class="nx-m">{_meta(d)}</p>{_extra(d)}</div>'
            f'<div class="nx-a">{main}{sec}{menu}</div></div>')


def flow_viewer():
    import flow_view
    return flow_view._viewer()


# ── 이슈 상세 머리 한 줄 ─────────────────────────────────────────────────────
#
# 이슈 #1487(spec `specs/2026-11-04-launch-path-design.md`) — 「없음」 갈래와 멈춤 갈래가 「띄울 차례」·산 세션 상태를
# 그리고, 띄우기 단추는 `POST /issues/N/session` 한 번 누름(`quick=1`)이다. 판정 재료는 `launch_ctx` 가 한 번에 모으고
# (`got["launch"]`), `render_line` 은 그리기만 한다. 줄 바로 아래 「옵션 바꿔 띄우기」 접이(`render_fold`)는 줄 **밖**에
# 선다 — 줄은 조각 다시 받기로 통째 바뀐다.

UNREACH_TTL_S = 120                 # 닿지 않는 자원 검사 캐시 수명(결정 28) — 디스크에 쓰지 않는다(계획 빈칸 5)
_UNREACH = {}                       # (이슈 id, sha1(본문)) → (monotonic, preflight.probe 결과)
# 회차가 있는 이슈의 까닭 줄(결정 22, 표식 없음)이 읽는 「자동 길이 띄우지 못하고 남긴 로그」 머리 — 2026-11-05 `add_log`
# 호출 grep 으로 다시 모았다(spec 은 사본에서 센 목록이라 구현 때 다시 모으라고 했다). 「띄우기 실패」는 실패 줄 몫이라 뺀다.
AUTO_MISS_HEADS = (
    "[프리플라이트 차단]", "[재발사 차단]", "[발사 자리 거절]", "[구동기 거절]", "[발사 실패]", "[발사 차단]", "[판 밖 발사 실패]", "[요청 발사 실패]",
    "[결정 재개 안 함]", "[결정 재개 보류]", "[결정 재개 실패]", "[결정 재개 대기]",
    "[push 재개 보류]", "[push 재개 실패]", "[push 재개 끔]", "[push 재개 대기]",
    "[머지 재개 보류]", "[머지 재개 실패]", "[머지 수리 보류]", "[머지 수리 미발사]", issues.BACKSTOP_TAG,
    "[계정 여유 재개 실패]", "[API 자리 재개 실패]")
# 진행 + 이 꼬리표면 기다리는 자동 재개가 이어 띄운다 — 띄우기는 접이에서만(builder check 2). 사슬 판정이 끊김이면 띄우기 갈래다(#1969)
RESUME_WAITS = ("wait:merge", "wait:push", "wait:slot", "wait:acct", "wait:api", "wait:pc")
LAUNCH_BRANCHES = ("first", "ended", "stall", "broken", "past", "idle", "design")     # 경고 줄을 늘 그리는 갈래
WEEKDAYS = "월화수목금토일"
# 한 번 누름이 띄우지 않고 돌려보낸 까닭(`?look=`) — 그 응답 한 번만 선다(결정 19 첫째, 계획 빈칸 1)
LOOK_TEXT = {
    "live": "이 이슈에 산 세션이 있어 띄우지 않았다",
    "busy": "멈추고 다시 띄우기를 하지 못했다 — 누르는 사이 일을 다시 시작해 멈추지 않았고, 아무것도 띄우지 않았다",
    "pf": "아래 경고를 먼저 보이려고 띄우지 않았다 — 보고 다시 누른다",
    "notnext": "다른 화면에서 누른 띄우기는 이 판이 그 자리에서 띄울 판이 아니라 띄우지 않았다 — 아래 단추로 띄운다",
    "lease": "앞 세대에서 다음 세대로 넘기는 중이라 띄우지 않았다 — 넘김이 끝나면 다시 누른다",
    "regerr": "세션이 살았는지 못 물어봐 띄우지 않았다",
    "stopfail": "쉬는 세션을 멈추지 못해 띄우지 않았다",
    "far": "다른 PC 때문에 띄우지 않았다",          # 까닭은 `_look_row` 가 PC 이름부터 댄다
    "queued": f"API 자리가 없어 아직 안 떴다 — {issues.QUEUED_TEXT}",
    "taken": "같은 이슈를 띄우는 일이 먼저 돌고 있어 이번 누름은 띄우지 않았다 — 잠시 뒤 다시 열어 확인한다",
}


def _line_what(d, *, to_band=False):
    h, k = d["hit"], d["kind"]
    if k == "ask":
        word = h["word"].split(" · ")[0]
        age = na.age_text(h.get("wait_min"))
        what = f"{word}{_josa(word)} 답을 기다린다" + (f" · {age}" if age else "")
        sub = f'<p class="nx-q">「{ui.esc(h["q"])}」</p>' if h.get("q") else ""
        return ui.esc(what), sub
    if k == "fail":
        if to_band:     # 단계·첫 실패 줄은 띠가 말한다 — 여기는 실패와 갈 자리만
            hm = _hm(h.get("at"))
            return ui.esc(f"머지 실패{' · ' + hm if hm else ''} — 아래 머지 띠에서 게이트 로그·재시도"), _fail_line(h)
        parts = [x for x in ("머지 게이트 실패", _hm(h.get("at")), h.get("detail")) if x]
        return ui.esc(" · ".join(parts)), _fail_line(h)
    if k == "stall":
        return ("" if h["row"].get("ran") else "멈춤 · ") + now_view._stall_meta(h["row"]), ""
    sub = f'<p class="nx-v">{ui.esc(h["verdict"])}</p>' if h.get("verdict") else ""
    return ui.esc(f'안 본 리포트 · {_hm(h.get("at"))} 「{h.get("rtitle") or ""}」'), sub


# ── 재료 모으기 ─────────────────────────────────────────────────────────────

def _key(iid, body):
    import hashlib
    return int(iid), hashlib.sha1((body or "").encode("utf-8")).hexdigest()


def unreach_get(iid, body):
    """캐시된 닿지 않는 자원 검사 결과(`preflight.probe` 꼴) — 없거나 120초가 지났으면 None."""
    got = _UNREACH.get(_key(iid, body))
    if got is None or time.monotonic() - got[0] > UNREACH_TTL_S:
        return None
    return got[1]


def unreach_measure(iid, body, resources=None):
    """본문 자원을 지금 두드리고(네트워크) 캐시에 넣는다. 검사가 터지면 빈 결과(통과, `preflight_kinds` 와 같은 fail-open)."""
    import preflight
    try:
        res = preflight.probe(resources if resources is not None else preflight.extract_resources(body))
    except Exception:                                       # noqa: BLE001 — 검사 실패로 띄우기를 막지 않는다
        res = []
    _UNREACH[_key(iid, body)] = (time.monotonic(), res)
    return res


def unreach_put(iid, body, results):
    """한 번 누름(`issues._quick_launch`)이 방금 잰 닿지 않는 자원 결과를 캐시에 넣는다 — 머리 줄이 서버와 같은 값을
    그린다(캐시가 「닿음」인 채 자원이 끊겨 경고 없는 `look=pf` 가 되풀이되던 틈, 이슈 #1487 리뷰 Important 2)."""
    _UNREACH[_key(iid, body)] = (time.monotonic(), list(results or ()))


def _resources(body):
    import preflight
    try:
        return preflight.extract_resources(body or "")
    except Exception:                                       # noqa: BLE001
        return []


def _hex_josa(word, pair=("이", "가")):
    """받침 조사 — 끝이 괄호면 괄호 앞 낱말로(「3회차 세션(0d544bc7)이」), 끝이 숫자·영문이면 읽는 소리로 가른다
    (0 영·1 일·3 삼·6 육·7 칠·8 팔은 받침이 있다)."""
    w = (word or "").rstrip()
    if w.endswith(")") and "(" in w:
        w = w[:w.rindex("(")].rstrip()
    if not w:
        return pair[1]
    c = w[-1]
    if "가" <= c <= "힣":
        return pair[0] if (ord(c) - 0xAC00) % 28 else pair[1]
    return pair[0] if c in "013678" else pair[1]


def _ro(word):
    """「으로/로」 — 받침 없거나 ㄹ 받침이면 「로」."""
    c = (word or " ")[-1]
    if "가" <= c <= "힣":
        b = (ord(c) - 0xAC00) % 28
        return "으로" if b and b != 8 else "로"
    return "로"


def _round_of(rounds, bg="", sid=""):
    """세션 bg(또는 sid) → 이 이슈의 회차 번호(오래된 것부터 1). 같은 bg 가 여러 행이면 마지막 행. 모르면 None."""
    bg8, sid8 = (bg or "")[:8], (sid or "")[:8]
    n = None
    for r in rounds:
        if (bg8 and r["bg"] == bg8) or (sid8 and (r["sid"] or "")[:8] == sid8):
            n = r["n"]
    return n


def sess_name(n, bg8):
    """「3회차 세션(0d544bc7)」 — 머리 줄·확인 창·실패 줄이 같은 이름을 쓴다(결정 21)."""
    head = f"{int(n)}회차 세션" if n else "세션"
    return f"{head}({bg8})" if bg8 else head


def _origin_reason(conn, row):
    """한 번도 안 띄운 이슈의 까닭 — 이슈 출처 칸(`src_kind`·`src_detail`·`src_session`)과 부모. 모르면 빈 글."""
    kind = row.get("src_kind") or ""
    detail = row.get("src_detail") or ""
    sid8 = row.get("src_session") or ""
    at = _hm(row.get("created"))
    if not kind:
        return ""
    if kind == "child" and row.get("parent_id"):
        pid = int(row["parent_id"])
        word = detail.split(" ", 1)[1] if detail.startswith("#") and " " in detail else (detail or "후속")
        if sid8:
            prs = [{"n": i + 1, "bg": (s.get("bg_id") or "")[:8], "sid": s.get("claude_sid") or ""}
                   for i, s in enumerate(reversed(tracker.sessions_for(conn, pid)))]
            n = _round_of(prs, sid8, sid8)
            who = sess_name(n, (next((r["bg"] for r in prs if r["n"] == n), "") if n else "") or sid8)
            return f"#{pid} 의 {who}{_hex_josa(who)} {at} 에 {word}{_ro(word)} 등록했다"
        return f"#{pid} 에서 {at} 에 {word}{_ro(word)} 등록했다"
    if sid8:
        return f"대화 세션 {sid8} {_hex_josa(sid8)} {at} 에 등록했다"
    if kind == "web":
        return f"웹에서 {at} 에 등록했다"
    label = tracker.SRC_LABEL.get(kind, kind)
    return f"{label} 경로로 {at} 에 등록했다"


def coord_hold_reason(conn, row, logs):
    """스스로 승인한 조각의 까닭 줄(이슈 #20306) — 누가 언제 승인했고, 저녁 알림에 실렸는지와 언제 풀리는지. 보고 줄(`[위임 보고]`,
    요약 잡 출처만)이 있으면 다음 날 아침 작업이 푼다(`disposition.run_release`), 없으면 다음 저녁 알림이 먼저 싣는다."""
    import disposition
    pid = row.get("parent_id")
    who = f"#{int(pid)} 의 이슈 조정자" if pid else "이슈 조정자"
    at = _hm(row.get("created"))
    rep = next((e for e in logs if (e.get("text") or "").startswith(disposition.REPORT_HEAD)
                and e.get("src_kind") == disposition.BATCH_SRC), None)
    when = (f"{str(rep.get('at') or '')[5:10]} 저녁 알림에 실렸고 다음 날 아침 보류가 풀린다" if rep is not None
            else "다음 저녁 알림에 실리고 그다음 날 아침 보류가 풀린다")
    return f"{who}{_hex_josa(who)} {at} 에 스스로 승인했다. {when} — 풀리면 이슈 조정자가 띄운다"


def _mark_reason(conn, row, rounds, logs):
    """「사람이 띄울 판」 표식 줄(결정 22, 가장 앞 갈래). 승인 대기열이 띄우다 실패해 단 표식이면 그 실패를 말한다(이슈 #20018).
    이어붙이기 판은 가장 새 `[잔여]` 로그와 그 출처 세션, 새 번호 후속은 이슈 출처 칸과 부모를 쓴다. 사람이 예약을
    취소했거나 저장소 카드에 저장소를 고르지 않고 답해 단 것이면 그렇게 말한다. 로그가 있으면 나중에 남은 쪽이 표식을 단 쪽이다(`diagnose.mark_by`)."""
    if tracker.coord_held(row):             # 스스로 승인한 조각 — 사람이 띄울 판이 아니다(이슈 #20306)
        return f"{tracker.COORD_HOLD_WORD} — {coord_hold_reason(conn, row, logs)}"
    off = "띄우면 이 표시는 떨어진다"
    tail = f"자동으로 띄우지 말라고 했다. {off}"
    head, end = issues.LAUNCH_READY_FAIL_HEAD, issues.LAUNCH_READY_FAIL_TAIL
    by, rem = diagnose.mark_by(logs)
    if by == "cancel":
        what = rem["text"][len(reserve.CANCEL_HEAD):].strip()
        return f"사람이 띄울 판 — {_hm(rem.get('at'))} 에 예약({what})을 취소했다. {off}"
    if by == "repo":
        return f"사람이 띄울 판 — {_hm(rem.get('at'))} 에 멈췄다: {rem['text'][len(repos.STOP_HEAD):].strip()}"
    if by == "fail":
        what = " ".join(rem["text"][len(head):-len(end)].split())[:160].rstrip()
        return f"사람이 띄울 판 — {_hm(rem.get('at'))} 에 관제소가 띄우다 실패했다: {what}. {off}"
    if rem is not None:
        n = _round_of(rounds, rem.get("src_session") or "", rem.get("src_session") or "")
        who = f"{n}회차 세션" if n else (f"세션 {rem['src_session']}" if rem.get("src_session") else "세션")
        what = " ".join((rem["text"][len("[잔여]"):]).split())
        what = what[:60].rstrip()                           # 자르기만 한다 — 말줄임 글자도 글리프다
        return (f"사람이 띄울 판 — {who}{_hex_josa(who)} {_hm(rem.get('at'))} 에 남은 일 「{what}」을 넘기며 {tail}")
    sid8 = row.get("src_session") or ""
    pid = row.get("parent_id")
    detail = row.get("src_detail") or ""
    word = detail.split(" ", 1)[1] if detail.startswith("#") and " " in detail else "후속"
    if pid:
        who = "세션"
        if sid8:
            prs = [{"n": i + 1, "bg": (s.get("bg_id") or "")[:8], "sid": s.get("claude_sid") or ""}
                   for i, s in enumerate(reversed(tracker.sessions_for(conn, int(pid))))]
            n = _round_of(prs, sid8, sid8)
            bg8 = next((r["bg"] for r in prs if r["n"] == n), "") if n else ""
            who = sess_name(n, bg8 or sid8)
        return (f"사람이 띄울 판 — #{int(pid)} 의 {who}{_hex_josa(who)} {_hm(row.get('created'))} 에 "
                f"{word}{_ro(word)} 등록하며 {tail}")
    return f"사람이 띄울 판 — 넘긴 세션이 {tail}"


def _miss_reason(logs, since, heads=AUTO_MISS_HEADS):
    """회차가 있는 이슈 — 마지막 세션 행 뒤에 자동 길이 띄우지 못하고 남긴 로그 가운데 가장 새것. 없으면 빈 글.
    heads: 셀 로그 머리 — 쉬는 세션 갈래는 회차 백스톱 하나만 넘긴다(이슈 #20073)."""
    for e in logs:                                          # 새것부터
        if (e.get("at") or "") <= since:
            break
        text = e.get("text") or ""
        if text.startswith(heads):
            body = " ".join(text.split())
            body = body[:160].rstrip()
            return f"{_hm(e.get('at'))} 자동 길이 띄우지 못했다 — {body}"
    return ""


def _fail_entry(logs, since):
    """실패 줄(결정 19 둘째) — 가장 새 `[띄우기 실패]`·`[띄웠는지 모름]` 로그가 마지막 세션 행보다 새것이면 {text, maybe, unsure, at}. 모름은
    정산이 뒤에 확인한 줄을 적었으면 더 말하지 않는다."""
    heads, tail = (issues.LAUNCH_FAIL_HEAD, issues.LAUNCH_UNSURE_HEAD), issues.LAUNCH_MAYBE_TAIL
    e = next((x for x in logs if (x.get("text") or "").startswith(heads)), None)
    if e is None or (e.get("at") or "") <= since:
        return None
    head = next(h for h in heads if e["text"].startswith(h))
    if head == issues.LAUNCH_UNSURE_HEAD:                   # 새것부터라 먼저 나오는 쪽이 뒤에 적힌 것이다
        known = (issues.LAUNCH_LATE_HEAD, issues.LAUNCH_NOT_HEAD)
        if next(x for x in logs if x is e or (x.get("text") or "").startswith(known)) is not e:
            return None
    text = e["text"][len(head):].strip()
    maybe = head == issues.LAUNCH_UNSURE_HEAD or text.endswith(tail.strip()) or e["text"].endswith(tail)
    if maybe and text.endswith(tail.strip()):
        text = text[:-len(tail.strip())].rstrip(" ·")
    return {"text": text, "maybe": maybe, "unsure": head == issues.LAUNCH_UNSURE_HEAD, "at": e.get("at") or ""}


def _branch(ctx, got):
    """머리 줄 갈래 하나 — #1327 갈래 순서(답 기다림 → 머지 실패 → 멈춤 → 계정 → 안 본 리포트 → 없음) 안에서 「없음」을
    넓히고(builder check 2) 산 세션은 등록부로 가른다(결정 7)."""
    d, sess = got.get("next"), got.get("sess")
    k = d["kind"] if d else ""
    live, state = ctx["live"], ctx["state"]
    if ctx["coord"]:
        return "coord"
    if sess != "ok":
        return "sess"
    # 계획 승인 뒤 턴을 끝낸 설계 회차(이슈 #1537) — 턴 끝 보고가 세션 물음으로 서도 그 물음은 이 판의 완료다. 열린
    # 결정(「결정 N건」)·권한 요청과 머지 실패·계정은 그대로 앞선다
    if live is not None and live.get("design") and (
            k in ("", "stall", "rep") or (k == "ask" and (d["hit"].get("act") or "reply") != "answer"
                                          and (d["hit"].get("row") or {}).get("kind") != "perm")):
        return "design"
    if k and k != "stall":
        return "other"
    if live is not None:
        return "idle" if live["idle"] else "busy"
    if ctx["reg_err"]:
        return "regerr"
    # 사슬 판정(이슈 #20018) — 목록과 같은 갈래를 이 이슈 자신으로 잰 것. 종전 멈춤·보류·대기보다 먼저다
    tk = (ctx.get("turn") or {}).get("kind")
    if tk in ("broken", "past", "resv", "close", "wait"):
        return tk
    if k == "stall":
        return "stall"
    if state == "done":
        return "closed"
    if state == "hold":
        return "hold"
    if state == "doing" and any(t in RESUME_WAITS for t in ctx["tags"]):
        return "wait"                   # 사슬 판정이 없는 재료(`_blank_ctx`)
    if not ctx["rounds"]:
        return "first"
    if state == "open":
        return "ended"
    return "none"


def _blank_ctx(got, *, look=""):
    row = got["issue"]
    tags = [t for t in (row.get("tags") or "").split(",") if t]
    return {"iid": int(row["id"]), "coord": False, "look": look if look in issues.LOOKS else "",
            "issue": row, "diag": None, "diag_err": "", "state": row.get("state") or "", "tags": tags, "mark": tracker.NO_LAUNCH_TAG in tags, "rounds": [],
            "fresh": False, "live": None, "reg_err": "", "opts": None, "pf": None, "show_pf": False, "pf_seen": "",
            "fail": None, "reason": "", "look_tail": "", "branch": "", "fold": True, "fold_stop": False,
            "ended_at": "", "dflt": None, "row": got.get("row"), "turn": None, "repo": None, "pick": None, "launch_form": "",
            "ask": None}


def launch_ctx(conn, iid, got, *, look="", fresh=False, measure=False, registry=None, now_ms=None, force_pf=False,
               repo=None):
    """머리 줄과 접이가 그릴 재료를 한 번에 모은다 — `got`(`next_action.for_issue`)에 붙일 dict.

    registry: `(산 세션 행들, 못 읽은 사유)` — 이슈 상세가 세션 칸과 같이 쓰려고 한 번 읽은 것(`issues._registry_once`).
    None 이면 여기서 읽는다. measure: 닿지 않는 자원을 지금 잰다(조각 요청) — 아니면 캐시만 보고, 없으면 「확인 중」으로
    두고 조각이 늦게 잰다(결정 28). fresh: 캐시를 건너뛴다(「다시 재기」). force_pf: 갈래와 상관없이 경고(프리플라이트)를
    잰다 — 계보 카드 띄우기 자리(`render_chainact`, 이슈 #1964 판단 3)가 wait·hold 갈래에서도 자기 몫을 잰다.
    repo: 부르는 쪽이 이미 잰 이 이슈의 저장소(`issues.repo_facts`) — None 이면 여기서 잰다(조각)."""
    import coord
    import sessguard
    row = got["issue"]
    ctx = _blank_ctx(got, look=look)
    ctx["fresh"] = bool(fresh)
    srows = list(reversed(tracker.sessions_for(conn, iid)))    # 오래된 것부터 — 회차 순
    ctx["rounds"] = [{"n": i + 1, "bg": (s.get("bg_id") or "")[:8], "sid": s.get("claude_sid") or "",
                      "created": s.get("created") or ""} for i, s in enumerate(srows)]
    ctx["coord"] = coord.is_coord(row)
    reg_rows = None                   # 산 세션 등록부 행 — 못 읽음은 None(사슬 끊김을 판정하지 않는다)
    if ctx["coord"]:
        ctx["branch"] = "coord"
        ctx["dflt"] = driver.launch_settings(conn)
        return ctx
    if row.get("state") != "done":
        ctx["ask"] = askcard.head(conn, iid)       # 팀원 요청 — 머리는 요청 상태 한 줄이다(`_ask_head`, 이슈 #20494 판 3 정한 것 10)
    rows, err = registry if registry is not None else issues._registry_once()
    reg_rows = rows
    ctx["repo"] = repo or issues.repo_facts(conn, row, rows)[0]
    ctx["pick"] = repo_pick.launch_pick(conn, row, ctx["repo"])      # 「안 정함」 이슈면 띄우기 판의 라디오 재료(이슈 #20179 판 5 작업 4)
    if rows is None:
        ctx["reg_err"] = err or "등록부를 못 읽었다"
    else:
        lb = sessguard.live_bound(conn, iid, rows)
        if lb:
            s0 = lb[0]
            reg = issues.reg_status(rows, s0["bg"], s0["sid"]) or {}
            at = int(reg.get("status_at") or 0)
            now_ms = int(time.time() * 1000) if now_ms is None else now_ms
            ctx["live"] = {"bg8": (s0["bg"] or "")[:8],
                           "n": _round_of(ctx["rounds"], s0["bg"], s0["sid"]),
                           "idle": s0["status"] == "idle", "status": s0["status"],
                           "min": max(0, (now_ms - at) // 60000) if at else None,
                           "design": issues.design_round_done(conn, iid, s0),
                           **({"lost": s0["pc"]} if s0.get("lost") else {})}
    if reg_rows is not None and row.get("state") != "done":
        # 목록·계보 카드와 같은 사슬 판정 — 대기 꼬리표가 남았어도 끊김(발사 실패 뒤 아무도 안 띄움)이면 저절로 이어 뜨지
        # 않으니 띄우기 갈래로 간다(이슈 #1969). 까닭 줄은 그 갈래의 `_miss_reason`(자동 길이 띄우지 못한 로그)이다
        ctx["turn"] = _chain_turn(conn, row, reg_rows)
    br = _branch(ctx, got)
    ctx["branch"] = br
    # 접이 — 산 세션이 일하는 중이면 없다: 띄우면 거절된다. 쉬는 중이면 「멈추고 이
    # 옵션으로 띄우기」다(#1327 갈래 아래에서도 같다, spec 「상태별 머리 줄」)
    lv = ctx["live"]
    rest = lv is not None and (lv["idle"] or lv.get("design"))     # 쉬는 중, 또는 승인 뒤 멈춘 설계 회차(#1537)
    # 스스로 승인한 조각은 보류가 풀린 뒤 이슈 조정자만 띄운다 — 띄우기 접이를 두지 않는다(이슈 #20306 결정 3)
    ctx["fold"] = (not (lv is not None and not rest) and ctx["look"] != "busy" and not tracker.coord_held(row)
                   and not ctx["ask"])     # 팀원 요청은 이슈 세션을 띄울 자리가 아니다 — 「옵션 바꿔 띄우기」도 없다
    ctx["fold_stop"] = bool(rest)
    ctx["opts"] = issues.manual_launch_opts(conn, iid, row)
    if places := issues.launch_pcs(conn, iid, rows):
        ctx["opts"]["pcs"] = places     # 어느 PC 에 뜨나(이슈 #20676) — 단추 이름, 「PC」 칸, 못 띄우는 까닭
    since = ctx["rounds"][-1]["created"] if ctx["rounds"] else ""
    flow_row = got.get("row") or {}
    ctx["ended_at"] = flow_row.get("last_at") or since
    logs = tracker.logs(conn, iid) if br in LAUNCH_BRANCHES else []
    if br in ("first", "ended", "stall", "broken", "past"):
        if ctx["mark"]:
            ctx["reason"] = _mark_reason(conn, row, ctx["rounds"], logs)
        elif ctx["rounds"]:
            ctx["reason"] = _miss_reason(logs, since)
        else:
            ctx["reason"] = _origin_reason(conn, row)
        ctx["fail"] = _fail_entry(logs, since)
    elif br == "idle" and ctx["mark"]:
        ctx["reason"] = _mark_reason(conn, row, ctx["rounds"], logs)
    elif br == "idle" and ctx["rounds"]:
        # 쉬는 세션이 이어가기를 회차 백스톱에 걸렸다(이슈 #20073) — #2438 은 이 갈래라 까닭 줄이 없어 세 시간 아무도 몰랐다.
        # 다른 「자동 길이 못 띄움」 줄(재발사 차단 등)은 산 세션이 있으면 당연한 것이라 백스톱만 세운다
        ctx["reason"] = _miss_reason(logs, since, heads=(issues.BACKSTOP_TAG,))
    # 경고 줄(결정 6·28) — 띄우기 갈래는 늘, 접이만 있는 갈래는 `look=pf` 로 돌아왔을 때만 그린다
    ctx["show_pf"] = force_pf or br in LAUNCH_BRANCHES or (ctx["fold"] and ctx["look"] == "pf" and br != "coord")
    # 예약 갈래는 경고 줄을 안 그려도 잰다 — 근거의 예약 줄이 「떠도 막힌다」를 말하려면 본문 자원의 답이 있어야 한다(이슈 #20018 판 3).
    # `pf_seen` 은 그린 경고의 종류라 그때는 비워 둔다
    if ctx["show_pf"] or (ctx["turn"] or {}).get("kind") in ("resv", "wait"):
        pf = issues.preflight_kinds(row, conn, probe=False)
        blocked = []
        for b in pf["blocked"]:
            brow = tracker.get(conn, b)
            blocked.append((int(b), reserve.state_word(brow) if brow else ""))
        res = _resources(row.get("body"))
        unreach = []
        if res:
            got_res = None if fresh else unreach_get(iid, row.get("body"))
            if got_res is None and measure:
                got_res = unreach_measure(iid, row.get("body"), res)
            import preflight
            unreach = None if got_res is None else preflight.failures(got_res)
        ctx["pf"] = {"blocked": blocked, "unreach": unreach, "n_res": len(res)}
        seen = []
        if unreach:
            seen.append("unreach")
        if blocked:
            seen.append("blocked")
        ctx["pf_seen"] = ",".join(seen) if ctx["show_pf"] else ""
    # 한 줄 설명의 사유 — 쿼리에는 값 이름만 실려 와서 그릴 때 다시 잰다(계획 빈칸 1)
    if ctx["look"] == "regerr" and ctx["reg_err"]:
        ctx["look_tail"] = ctx["reg_err"]
    elif ctx["look"] == "stopfail" and ctx["live"] is not None:
        lv = ctx["live"]
        ctx["look_tail"] = f'{sess_name(lv["n"], lv["bg8"])}이 아직 {issues.reg_word(lv["status"])}'
    return ctx


# ── 그리기 ─────────────────────────────────────────────────────────────────

def opt_words(o, *, html=True):
    """옵션 줄 낱말 — 「opus · high · 컨텍스트 30% · 폰 알림 · 권한 확인 생략」. 「권한 확인 생략」만 `--danger` 굵은 글이다
    (결정 23). html=False 면 확인 창 글처럼 맨 글. 모델과 effort 는 지금 띄우면 실제로 쓸 값이다(`driver.launch_values` — 다른
    구동기가 없으면 `o` 의 값 그대로)."""
    model, effort = driver.launch_values(o["model"], o["effort"])
    places = o.get("pcs")
    parts = [*([ui.esc(f"{places.named} 에서")] if places and places.named else []),
             (ui.driver_mark(driver.model_driver(model)) if html else "") + ui.esc("기본 모델" if model in ("-", "") else model),
             ui.esc("effort 기본" if effort in ("-", "") else effort),
             f'컨텍스트 {int(o["ctx_max"])}%']
    if o.get("perm_mode"):
        parts.append(ui.esc(f'권한 모드 {o["perm_mode"]}'))
    if o.get("takes_mode", True) and o.get("mode") in defaults.SESSION_MODE_WORD:     # 방향이 없는 이슈는 안 적는다
        parts.append(defaults.SESSION_MODE_WORD[o["mode"]])
    if o.get("notify"):
        parts.append("폰 알림")
    if o.get("skip_perms"):
        parts.append('<b class="danger">권한 확인 생략</b>' if html else "권한 확인 생략")
    out = " · ".join(parts)
    return out if html else out.replace("&amp;", "&")


def _opt_line(o, lead=""):
    """옵션 줄 — 접이를 펴면 「아래 칸의 값으로 띄운다」로 바뀐다. 둘 다 그려 두고 CSS 가 `.lfold[open]` 으로 가른다
    (`.when-open` 은 처음에 숨는다)."""
    return (f'<p class="opt"><span class="when-closed">{ui.esc(lead)}{opt_words(o)} — {ui.esc(o["src_text"])}</span>'
            '<span class="when-open" hidden>아래 칸의 값으로 띄운다</span></p>')


def _warn_row(html, *, icon=True):
    ic = ui.icon("warning") if icon else ""
    return (f'<p class="warnrow">{ic}<span><b>경고</b> <span class="t">{html}</span></span></p>')


def _err_row(word, html):
    return (f'<p class="errrow">{ui.icon("report_problem")}<span><b>{ui.esc(word)}</b> '
            f'<span class="t">{html}</span></span></p>')


def _warn_rows(ctx, *, icon=True):
    """경고 줄(spec 「경고 줄」) — 닿지 않는 자원(재는 중이면 회색 「확인 중」) · 선행 미완 차례. 분할안 미실행 경고는
    거뒀다 — 판 장부는 같은 이슈에서 판마다 머지로 잇는다(이슈 #1779). icon=False — 계보 카드는 `warning` 이 「끊김」 뜻이라
    아이콘 없이 「경고」 라벨만 둔다(이슈 #1964 판단 30)."""
    pf = ctx.get("pf")
    if not pf:
        return ""
    out = ""
    if pf["unreach"] is None:
        out += f'<p class="pend">본문 자원 {int(pf["n_res"])}건 확인 중</p>'
    elif pf["unreach"]:
        first = pf["unreach"][0]
        out += _warn_row(ui.esc(f'본문 자원 {len(pf["unreach"])}건에 지금 닿지 않는다 — {first.get("label") or ""}: '
                                f'{first.get("detail") or "닿지 않음"}. 이대로 띄우면 세션이 같은 벽에서 멈출 수 있다'),
                         icon=icon)
    if pf["blocked"]:
        links = " · ".join(f'<a href="{ui.addr(f"/issues/{b}")}">#{b}</a>' for b, _st in pf["blocked"])
        states = " · ".join(st for _b, st in pf["blocked"] if st)
        out += _warn_row(f'선행 {links} 이 아직 안 끝났다{ui.esc(f"({states})" if states else "")} — 띄우면 세션이 걸린 '
                         '부분을 건너뛰고 보고한다', icon=icon)
    return out


def _has_warn(ctx):
    return bool(ctx.get("pf_seen"))


def _remeasure(ctx):
    """「다시 재기」 — 캐시를 건너뛰고 조각을 다시 받는다(`fresh=1`). 스크립트가 없으면 상세를 `fresh=1` 로 다시 연다
    (그 화면의 머리 줄이 조각으로 다시 잰다). `data-remeasure` 는 조각 주소다."""
    iid = ctx["iid"]
    return (f'<a class="btn sm ghost nx-b sec" href="{ui.addr(f"/issues/{iid}?fresh=1#launch")}"'
            f' data-remeasure="{ui.addr(ui.esc(line_frag_path(iid, None, fresh=True)))}"'
            + ui.tip("본문 자원에 닿는지 지금 다시 잰다") + '>다시 재기</a>')


def _talk(iid):
    """「대화 열기」 — 폰에서는 바로 위의 「대화」 탭이 같은 곳이라 감춘다(`.nx-talk`, web/idinfo.css)."""
    return (f'<a class="btn sm ghost nx-b sec nx-talk" href="{ui.addr(f"/issues/{int(iid)}/talk")}"'
            + ui.tip("세션과 주고받은 대화를 본다") + f'>{ui.icon("chat")} 대화 열기</a>')


def _places(ctx):
    """이 이슈가 뜰 PC 의 사실(`issues.LaunchPcs`), 다른 PC 가 없으면 None."""
    return (ctx.get("opts") or {}).get("pcs")


def _pc_shut(ctx):
    """PC 때문에 한 번 누름이 못 띄우는 까닭 — 닿지 않거나, 앞의 띄우기가 됐는지 모른다. 없으면 빈 글."""
    p = _places(ctx)
    return p.blocked if p else ""


def _with_wall(d, places):
    """어느 PC 에도 못 띄우는 동안은 「N회차를 띄울 차례」 대신 그 까닭이 결론의 둘째 문장이다(이슈 #20676) — 앞의 띄우기가 됐는지 모르는데 띄우라고
    하지 않는다."""
    if places and places.wall and any(f.kind == "launch" and f.changes for f in d.fixes):
        return d._replace(second=places.wall)
    return d


def stop_bits(ctx, rnd, line):
    """「멈추고 …」 폼의 확인 재료 — (폼 속성, 네이티브 확인 `onsubmit`). 확인 창 스크립트(`web/launch.js`)가 속성
    (`data-stop-first`·`data-bg8`·`data-cur-round`·`data-next-opts`·`data-nolaunch`)을 읽어 창을 그리고, 스크립트가 돌면
    네이티브 확인은 건너뛴다. 스크립트가 안 돌면 네이티브 확인이 그물이다(제품 관례 `_post`). 머리 줄 단추와 접이
    「멈추고 이 옵션으로 띄우기」가 같이 쓴다 — line: 확인 창이 말할 옵션 줄 글(결정 7)."""
    lv = ctx["live"]
    name = sess_name(lv["n"], lv["bg8"])
    first = ("설계를 마치고 계획 승인을 받은 채 멈춰 있다." if (lv or {}).get("design")
             else "이 세션은 남은 일을 넘기고 쉬는 중이다." if ctx["mark"] else "지금 쉬는 중이고 남긴 물음이 없다.")
    ask = (f"{name}을 멈추고 {rnd}회차를 띄울까?\n{first} 멈춰도 대화 기록은 남는다. 누르는 사이 일을 다시 시작하면 "
           f"멈추지 않고 아무것도 띄우지 않는다.\n{line}")
    attrs = (f' data-stop-first="1" data-bg8="{ui.esc(lv["bg8"])}" data-cur-round="{int(lv["n"] or 0)}"'
             f' data-next-opts="{ui.esc(line)}" data-nolaunch="{1 if ctx["mark"] else 0}" data-first="{ui.esc(first)}"')
    return attrs, ' onsubmit="return confirm(' + ui.esc(json.dumps(ask, ensure_ascii=False)) + ')"'


def _launch_btn(ctx, token, label, *, filled=True, stop=False, back="", picks=True):
    """한 번 누름 단추(결정 18) — `POST /issues/N/session` 폼, 숨은 칸은 `manual_launch_opts` 값 + `prompt`(빈 값)·
    `prompt_base`·`quick=1`·`pf_seen`(그린 경고 종류)·`back`. 「멈추고 다시 띄우기」는 `stop_first=1` 이고, 확인 창(덩이 3)이
    읽는 값을 `data-*` 로 싣는다 — 스크립트가 안 돌면 네이티브 확인이 그물이다(제품 관례 `_post`). 세션을 못 띄우는 저장소면
    단추가 잠긴다(이슈 #20028 결정 64) — 까닭은 아래 칸(`_where`)이고 바꾸는 자리는 꼬리 줄의 「저장소」다.
    앞 회차가 다른 PC 에서 돌았으면 이름이 그 PC 를 말한다(「w1 에 다시 띄우기」). 저절로 고른 PC 는 아래 칸의 「뜰 PC」(`issues.pc_radios`)가 말하고, 고르는 것도
    거기다. 그 칸이 없는 자리(`picks=False`)는 앞 회차의 PC 를 `pc` 로 보낸다. 거기에 못 띄우면 잠기고 까닭이 곁에 선다(이슈 #20676)."""
    iid, o = ctx["iid"], ctx.get("opts") or {}
    places, shut = _places(ctx), _pc_shut(ctx)
    bare = label
    label = issues.at_pc(label, places.named if places else "")
    rnd = int(o.get("round") or len(ctx["rounds"]) + 1)
    fields = []
    if o:
        fields += [("model", o["model"]), ("effort", o["effort"]), ("ctx_max", str(int(o["ctx_max"]))),
                   ("skip_perms", "1" if o["skip_perms"] else "0"), ("notify", "1" if o["notify"] else "0"),
                   ("perm_mode", o["perm_mode"] or "-"),
                   ("mode", o.get("record_mode") or o["mode"])]     # 권한 모드로 내리기 전 방향 — 내리는 것은 서버다
    fields += [("prompt", ""), ("prompt_base", ""), ("quick", "1"), ("pf_seen", ctx.get("pf_seen") or ""),
               ("back", back)]
    if places and places.named and not picks:
        fields.append(("pc", places.named))
    attrs = f' data-launch data-round="{rnd}" data-pf-seen="{ui.esc(ctx.get("pf_seen") or "")}"'
    pk = ctx.get("pick")
    pcs_here = picks and bool(places and places.opts)
    if pk is not None or pcs_here:          # 아래 칸(`_where`)의 저장소와 PC 라디오가 이 폼에 딸린다
        fid = f"nxl-{int(iid)}"
        attrs += f' id="{fid}"'
        ctx["launch_form"] = ctx["launch_form"] or fid
        ctx["launch_label"] = bare
    onsubmit = ""
    if stop:
        fields.append(("stop_first", "1"))
        line = f'{rnd}회차: {opt_words(o, html=False)} — {o.get("src_text") or ""}' if o else ""
        stop_attrs, onsubmit = stop_bits(ctx, rnd, line)
        attrs += stop_attrs + f' data-skip-perms="{1 if o.get("skip_perms") else 0}"'
        cls, ic = "btn sm ghost nx-b risk", ui.icon("restart_alt")
        tip = ("설계 세션을 멈추고 구현 회차를 띄운다 — 확인을 한 번 거친다" if (ctx.get("live") or {}).get("design")
               else "쉬는 세션을 멈추고 다음 회차를 띄운다 — 확인을 한 번 거친다")
    else:
        cls, ic = ("btn sm" if filled else "btn sm ghost nx-b"), ui.icon("play_arrow")
        tip = f"{rnd}회차 세션을 이 옵션으로 띄운다"
    word = '<span class="rk-lt">{}</span>' if pk is not None or pcs_here else "{}"      # 글을 스크립트가 바꾼다(`web/repopick.js`·`web/launch.js`)
    if shut:
        btn = f'<button type="submit" class="btn sm rk-lock" disabled{"" if places.wall else " data-pc-shut"}>{ic} ' + word.format(ui.esc(label)) + "</button>"
    elif pk is not None and not pk["pre"]:        # 저장소를 고르면 풀린다 — 라디오를 고르면 스크립트가 글을 `data-label` 로, 단추를 열린 꼴로 돌린다
        btn = (f'<button type="submit" class="{cls} rk-lock" disabled data-pick-lock data-label="{ui.esc(label)}">'
               f'{ic} ' + word.format(ui.esc(repo_pick.LAUNCH_LOCKED)) + "</button>")
    elif _lock(ctx):
        btn = f'<button type="submit" class="btn sm rk-lock" disabled{ui.tip(_lock(ctx))}>{ic} ' + word.format(ui.esc(label)) + "</button>"
    else:
        btn = f'<button type="submit" class="{cls}" data-nav-main{ui.tip(tip)}>{ic} ' + word.format(ui.esc(label)) + "</button>"
    return (f'<form class="nw-f" action="{ui.addr(f"/issues/{iid}/session")}" method="post"{onsubmit}{attrs}>'
            + ui.hidden("token", token) + "".join(ui.hidden(k, v) for k, v in fields) + btn + "</form>"
            + (f'<span class="dg-hint">{ui.esc(shut)}</span>' if shut and shut != getattr(ctx.get("diag"), "second", "") else ""))


def _look_row(ctx):
    lk = ctx.get("look") or ""
    if not lk:
        return ""
    text = LOOK_TEXT.get(lk, "")
    if lk == "far" and (p := _places(ctx)):
        whys = [w for _v, _n, w in p.opts[1:]]
        why = p.blocked or (whys[0] if len(whys) == 1 else "")      # 폼에서 고른 PC 의 까닭일 수 있다. 둘 이상이면 어느 것이었는지 모른다
        text = (f"{why}. 그래서 띄우지 않았다" if why else f"{text}. PC 마다의 까닭은 아래 「PC」 칸에 있다" if any(whys)
                else f"{text}. 지금은 닿으니 다시 누른다")
    if ctx.get("look_tail"):
        text += f' — {ctx["look_tail"]}'
    if lk == "busy":
        return _err_row("못 함", ui.esc(text))
    return f'<p class="why look">{ui.esc(text)}</p>'


def _fail_row(ctx):
    f = ctx.get("fail")
    if not f:
        return ""
    html = ui.esc(f'{_hm(f["at"])} {issues.launch_fail_said(f["text"], f["maybe"])}')
    if f["maybe"]:
        html += (f'. 세션이 떠 있을 수도 있으니 <a href="{ui.addr("/sessions?view=rounds")}">세션 목록</a>에서 먼저 본다')
    elif f["text"].startswith(issues.NO_PLACE_REASON):
        # 발사 자리 거절 — 옛 거절 화면(`issues._no_place_alert`)을 잇는다. 무엇을 할지는 까닭 글에 있다
        html += ". 까닭을 고친 뒤 다시 띄운다"
    return _err_row("모름" if f.get("unsure") else "실패", html)      # 다른 PC 에 시킨 뒤 모르는 것은 실패가 아니다


def _lock(ctx):
    """이 이슈의 세션을 못 띄우는 까닭 — 띄울 수 있거나 저장소를 못 쟀으면 빈 글. PC 의 까닭(`_pc_shut`)이 먼저다. 「안 정함」 이슈는 까닭이 아니라 고를 일이다: 띄우기 판의
    라디오(`ctx["pick"]`)를 고르면 풀리므로 미리 고른 것이 없을 때만 잠금 글(`LAUNCH_LOCKED`)이다."""
    if shut := _pc_shut(ctx):
        return shut
    pk = ctx.get("pick")
    if pk is not None:
        return "" if pk["pre"] else repo_pick.LAUNCH_LOCKED
    return repo_pick.blocked(ctx["repo"]) if ctx.get("repo") else ""


def _where(ctx):
    """머리 줄의 아래 칸 — 이 이슈의 세션이 어느 저장소 폴더에서 뜨나(이슈 #20028 결정 25·27). 산 세션이 있으면 그 세션의 폴더와 다음
    세션이 갈리는지를 말한다. 끝난 이슈에는 안 선다(접이가 잠기면 까닭은 접이에 선다). 저장소를 바꾸는 단추는 없다 — 바로 위 꼬리 줄의
    「저장소」가 같은 목록을 연다(이슈 #20621 결정 33)."""
    st = ctx.get("repo")
    if not st or ctx["state"] == "done":
        return ""
    pk, fid = ctx.get("pick"), ctx.get("launch_form")
    pcline = issues.pc_radios(_places(ctx), fid, ctx.get("launch_label") or "띄우기") if fid else ""
    if pk is not None and fid:      # 「안 정함」 이슈 — 이 줄에 띄우기 폼이 섰으면 저장소 라디오를 싣는다(이슈 #20179 판 5 작업 4). 폼이 없으면 옛 줄이다
        radios = repo_pick.launch_radios(st, pk, form_id=fid)
        return pcline + '<div class="rk-where">' + (repo_pick.live_lines(st, rest=bool(ctx.get("fold"))) if st["live"] else "") + radios + "</div>"
    return (pcline + '<div class="rk-where">'
            + (repo_pick.live_lines(st, rest=bool(ctx.get("fold"))) if st["live"] else repo_pick.launch_line(st)) + "</div>")


def _root(ctx, kind, sm, body, what, go, fr, *, role="status", cls="", lab=False, opened=False, where=True):
    """머리 줄 뿌리 — 결론 `<summary>` · 편 근거 `<details>` · 줄 글 `.what` · 단추 `.go`. 스크립트가 쥐는 손잡이는 `web/diag.js` 머리말이다.
    where=False 면 저장소 아래 칸(`_where`)을 두지 않는다(팀원 요청 — 세션을 띄울 자리가 아니다)."""
    d = ctx["diag"]
    mark = f'<span class="dg-m">진단 {ui.icon("expand_more")}</span>'
    head = (f'<details class="dg-d" data-fresh-ok{" open" if opened else ""}><summary class="dg-t">{sm}{mark}</summary>{body}</details>')
    return (f'<div class="nx-line{" " + cls if cls else ""}" id="launch" tabindex="-1" role="{role}" data-kind="{kind}"'
            f' data-dg="{int(ctx["iid"])}" data-dgk="{ui.esc(d.kind + d.code)}"{fr}>'
            + ('<span class="lab">지금 할 일</span>' if lab else "")
            + f'{_ic(kind)}{head}<div class="what">{what}</div><div class="go">{go}</div>{_where(ctx) if where else ""}'
            + codestage_view.now_line(ctx.get("code")) + "</div>")


def _round_no(ctx):
    """다음에 뜰 회차 번호."""
    return int((ctx.get("opts") or {}).get("round") or len(ctx["rounds"]) + 1)


def _ended_text(ctx):
    """「N회차 세션(bg) 시각 종료됨 — N+1회차를 띄울 차례」 — 회차가 없으면 「아직 띄운 세션이 없다 — 1회차를 …」."""
    rnd = _round_no(ctx)
    if not ctx["rounds"]:
        return f"아직 띄운 세션이 없다 — {rnd}회차를 띄울 차례"
    last, at = ctx["rounds"][-1], _hm(ctx.get("ended_at"))
    return f'{sess_name(last["n"], last["bg"])}{" " + at if at else ""} 종료됨 — {rnd}회차를 띄울 차례'


def _resv_day(at, hm, today):
    """예약 때 → 첫 문장의 때 — 「12-13」·「12-13 18:30」, 오늘·내일은 「오늘 08:00」·「내일 18:30」."""
    if at == today:
        return f"오늘 {hm}"
    if at == (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat():
        return f"내일 {hm}"
    return at[5:] + ("" if hm == resvtime.LEGACY_AT else f" {hm}")


def turn_text(ctx, today=None):
    """사슬 판정 갈래의 두 문장(이슈 #20018 시안 5절) — (언제 또는 누구 차례 — 남은 것, 까닭과 내가 할 일). 목록의 낱말(「띄울 차례」·
    「닫을 차례」)은 머리 알약이 같이 말한다."""
    t, n = ctx["turn"], _round_no(ctx)
    k, r, ran = t["kind"], t.get("resv"), bool(ctx["rounds"])
    again = "다시 돈다" if ran else "돈다"
    if k == "resv":
        day = WEEKDAYS[dt.date.fromisoformat(r.at).weekday()] + "요일"
        left, pan = (f" — {r.n}판 중 {r.left}판 남음", f"판 {r.pan} · ") if r.pan else ("", "")     # 장부 없는 예약은 판을 말하지 않는다
        return (f"{_resv_day(r.at, r.hm, today or tracker.today_str())} 에 {again}{left}",
                f"{pan}{day} {r.hm} 에 {n}회차가 뜬다. 지금 할 일은 없다")
    if k == "wait":
        tag, ids = t["wait"]["tag"], t["wait"]["ids"]
        if t.get("unassigned"):              # 팀 이슈는 담당 PC 만 깨운다 — 「지금 할 일은 없다」가 거짓이다(이슈 #20113)
            return t["short"], f"{t['word'].removeprefix('예약 · ')} 뜨게 하려면 담당을 넣어야 한다"
        if tag == "wait:push":
            return "다음 push 뒤에 돈다", f"push 가 끝나는 대로 {n}회차가 뜬다. 지금 할 일은 없다"
        if tag == "wait:acct":
            return "계정 여유가 돌아오면 돈다", f"여유가 돌아오는 대로 {n}회차가 뜬다. 지금 할 일은 없다"
        if tag == "wait:api":
            return "API 자리가 나면 돈다", f"도는 API 세션이 끝나 자리가 나는 대로 {n}회차가 뜬다. 지금 할 일은 없다"
        if tag == "wait:pc":
            return "다른 PC 대기", "그 PC 가 돌아오거나 자리가 나면 못 전한 답이나 못 띄운 회차를 관제소가 잇는다. 지금 할 일은 없다"
        if tag == "wait:slot":
            return "자리가 나면 돈다", f"자리가 나는 대로 {n}회차가 뜬다. 지금 할 일은 없다"
        who = ", ".join(f"#{i}" for i in ids)
        return (f"{who} {_hex_josa(who)} 머지되면 돈다" if who else "이 이슈의 머지가 들어가면 돈다",
                f"머지가 들어가는 대로 {n}회차가 뜬다. 지금 할 일은 없다")
    if k == "past":
        if r.why == reserve.WHY_STALE:
            return f"지난 예약 — {r.at[5:]} 에 떴는데 날짜가 그대로다", f"판 {r.pan} 이 안 끝난 채 남았다. {n}회차를 띄울 차례다"
        why = f"그때 깨운 기록이 없다 · {reserve.NEXT} 에 뜬다" if r.why == reserve.WHY_MISSED else r.why
        return f"지난 예약 — {r.at[5:]} {r.hm} 에 못 떴다", f"까닭: {why}. {n}회차를 띄울 차례다"
    if k == "close":
        return f"다 끝났는데 안 닫혔다 — {t['short']}", "남은 판도 예약도 없어 저절로 돌지 않는다. 결과를 보고 닫는다"
    code = t["broken"]["code"]
    if code == "B2":
        return f"{t['word']} — 머지는 들어갔다", f"{_hm(t['broken']['at'])} 에 머지된 뒤 열려 있다. 저절로 다시 돌지 않는다"
    if code == "B1":
        return f"{t['word']} — 자동 발사가 " + ("막혔다" if ran else "막혀 한 번도 안 돌았다"), _ended_text(ctx) if ran else ""
    if code == "B3":
        return f"{t['word']} — {len(ctx['rounds'])}회차가 일하다 끊겼다", _ended_text(ctx)
    return f"{t['word']} — {t['short']}", _ended_text(ctx)


# ── 진단 그리기(이슈 #20018 판 3) — 판정과 글은 `diagnose` 가 했다 ──────────────────────────────────────────────

END_WHY = {"완료": "합격선을 다 채웠다", "절단": "남았지만 여기서 그만둔다", "인계": "남은 일을 다른 이슈가 잇는다"}
_LAUNCHY = ("first", "ended", "stall", "broken", "past")
_INLINE = ("run", "done")          # 멀쩡한 갈래는 둘째 문장을 첫 문장 줄에 잇는다 — 접힌 머리 줄이 한 줄(데스크톱 48px)이다


def _no_diag(ctx, err):
    """진단을 못 만들었다 — 근거는 없지만 띄우기 단추는 종전 갈래대로 남긴다(진단 하나가 터졌다고 일을 못 띄우면 안 된다)."""
    base = "다시 띄우기" if ctx["rounds"] else "띄우기"
    warned = _has_warn(ctx) or bool((ctx.get("fail") or {}).get("maybe"))
    fixes = ((diagnose.Fix("launch", ("그래도 " if warned else "") + base, (("세션", "없음", f"{_round_no(ctx)}회차"),), "", ""),)
             if ctx["branch"] in _LAUNCHY else ())
    return diagnose.Diag(f"진단을 읽지 못했다{' — ' + err if err else ''}", _ended_text(ctx) if fixes else "", False, (), None, fixes, "",
                         "idle" if fixes else "unknown")


def _dg_first(d):
    """진단 결론 글 — 기다리던 머지가 안 온 끊김이면 기다린 이슈 번호를 그 이슈로 가는 링크로 바꾼다(#20094). 다른 번호는 글자로 둔다."""
    return ui.link_refs(ui.esc(d.first), d.refs)


def _dg_kind(ctx):
    """결론의 갈래 → 머리 아이콘 이름(`_ic`). 색은 시안 4절 — 내 차례 `--warn`, 지난 예약 `--danger`, 예약 `--accent`, 나머지 회색."""
    k, ran = ctx["diag"].kind, bool(ctx["rounds"])
    if k == "run" and (ctx["live"] or {}).get("lost"):
        return "unknown"   # 닿지 않는 PC 의 세션 — 도는지 모른다(이슈 #20676)
    if k == diagnose.ASK_KIND:          # 팀원 요청 — 내 차례면 답 기다림 색, 남의 차례면 기다림
        return "ask" if (ctx.get("ask") or {}).get("mine") else "dep"
    if k == "done" and (ctx["diag"].left or ctx["diag"].unread):
        return "left"      # 남은 일이 있거나 못 읽었다 — 초록은 다 끝난 것을 알 때만이다(이슈 #20621)
    if k == "done" and ctx["diag"].pending:
        return "pend"
    if k == "wait":
        return "evt" if ctx["turn"]["wait"]["tag"] == "wait:merge" else "resv"
    if k == "broken":
        return "close" if flow.closing(k, ctx["diag"].code) else "due"
    if k == "idle":
        return "due" if ran else "launch"
    return {"manual": "launch", "merge": "evt", "coordwait": "held"}.get(k, k)


def _dg_second(text):
    return f'<span class="dg-s">{ui.esc(text)}</span>' if text else ""


def _span_row(span):
    """「일」 줄 — 이 이슈가 든 일이 언제 끝났나, 아직이면 막는 것 수, 그리고 끝났다가 다시 열린 까닭(이슈 #20621). 글은 `workspan.span_lines` 다.
    이슈 하나뿐인 일이면 빈 글."""
    if not span:
        return ""
    strong, rest = span["end"]
    return (f'<dt>일</dt><dd><span>{"끝남 " if span["ended"] else ""}{ui.esc(strong + rest)}</span>'
            + "".join(f'<span class="s">{ui.esc(t)}</span>' for t in span["subs"]) + "</dd>")


def _dg_ev(d, code=None, span=None):
    """편 근거 — 「이상 없음」 한 줄과 여섯 줄. 어긋난 줄은 갈래를 정한 하나뿐이고 낱말이 함께 선다(색만으로 말하지 않는다).
    span: 상세 머리 줄만 — 「일」 줄(`_span_row`). code: `issue_face.code_state` — 쓸 수 있는 코드는 끝에 「코드」 줄로 선다(이슈 #20621 결정 13)."""
    more = _span_row(span) + codestage_view.diag_rows(code)
    if not d.ev:
        return f'<div class="dg-ev"><p class="dg-none">근거를 읽지 못했다</p>{f"<dl>{more}</dl>" if more else ""}</div>'
    ok = f'<p class="dg-ok">{ui.icon("check")}<span><b>이상 없음</b> {ui.esc(d.ok)}</span></p>' if d.ok else ""
    rows = ""
    for e in d.ev:
        v = (f'<span class="off">{ui.icon("priority_high")} {ui.esc(e.value)} · 어긋남</span>' if e.off
             else f"<span>{ui.esc(e.value)}</span>")
        rows += (f'<dt>{e.name}</dt><dd>{v}' + (f'<span class="s">{ui.link_refs(ui.esc(e.note), d.refs)}</span>'
                                               if e.note else "") + "</dd>")
    return f'<div class="dg-ev">{ok}<dl>{rows}{more}</dl></div>'


def dg_changes(ctx, fix, many, *, tails=None):
    """「누르면 바뀌는 것」 — 동작마다 한 묶음. 동작이 둘이면 어느 단추의 것인지 머리가 말한다. 띄우기의 옵션 줄은 접이를 펴면 「아래 칸의 값」이다.
    예약 창(`resv_view`)도 이 표를 쓴다 — 고른 때와 글을 따라 바뀌는 줄은 `data-rs-to`·`data-rs-early`·`data-rs-cond`(web/resv.js)다.
    `tails` 는 {줄 이름: HTML} — 그 줄 값 뒤에 붙인다(예약 창의 「언제 뜨나」 문장과 「권한 확인 생략」 줄, 이슈 #20485 3-2)."""
    if not fix.changes:
        return ""
    rows = ""
    for name, was, to in fix.changes:
        if fix.kind == "launch" and name == "옵션" and ctx.get("opts"):
            o = ctx["opts"]
            rows += (f'<dt>{name}</dt><dd class="opt"><span class="when-closed">{opt_words(o)} — {ui.esc(o["src_text"])}</span>'
                     '<span class="when-open" hidden>아래 칸의 값으로 띄운다</span></dd>')
            continue
        end = " data-dg-to" if fix.kind == "close" and name == "이슈 상태" else ""
        dd = ({"예약": " data-rs-to", "더 일찍": " data-rs-early", "먼저 잴 것": " data-rs-cond"}.get(name, "")
              if fix.kind in ("book", "edit") else "")
        rows += f"<dt>{ui.esc(name)}</dt><dd{dd}>" + (
            f'{ui.esc(was)} {ui.icon("arrow_right_alt")}<span class="sr">에서</span><b{end}>{ui.esc(to)}</b>' if was
            else f"<span>{ui.esc(to)}</span>") + (tails or {}).get(name, "") + "</dd>"
    head = f'「{fix.label}」 단추를 누르면 바뀌는 것' if many else "누르면 바뀌는 것"
    return f'<div class="dg-chg"><h3>{ui.esc(head)}</h3><dl>{rows}</dl></div>'


def _fix_icon(kind):
    if kind == "book":
        return ui.icon("event")
    if kind == "edit":
        return ui.icon("edit")
    if kind == "cancel":
        return ui.icon("event_busy")
    return ui.icon("play_arrow")


def _dg_dead(fix):
    """눌러도 안 되는 동작 — 잠긴 단추와 그 까닭."""
    return (f'<button type="button" class="btn sm ghost nx-b" data-dg-dead="{fix.kind}" disabled>{_fix_icon(fix.kind)} {ui.esc(fix.label)}</button>'
            f'<span class="dg-hint">{ui.esc(fix.hint)}</span>')


WINDOW_TIP = {"book": "날짜를 정해 두면 그날 아침에 관제소가 띄운다", "edit": "예약한 날짜와 뜨면 먼저 잴 것을 바꾸거나 예약을 취소한다",
              "now": "예약한 때를 기다리지 않고 띄운다 — 바뀌는 것을 먼저 보여 준다", "cancel": "예약을 취소한다 — 내가 띄울 때까지 안 뜬다"}


def window_href(iid, do, back=""):
    """예약 창의 주소(이슈 #20018 판 4, `resv_view`) — 스크립트가 없거나 새 탭이면 그 주소가 화면 한 장이다. `back` 은 끝나고 돌아갈 화면이고
    비면 그 이슈다."""
    return f"/issues/{int(iid)}/{RESV_ACTION}?do={do}" + ("&back=" + urllib.parse.quote(back, safe="/") if back else "")


def window_link(iid, do, label="", *, back="", cls="btn sm ghost nx-b"):
    """예약 창을 여는 링크 — `data-resv` 를 web/resv.js 가 받아 그 자리에 창을 띄운다."""
    return (f'<a class="{cls}" data-resv href="{ui.esc(ui.addr(window_href(iid, do, back)))}"{ui.tip(WINDOW_TIP[do])}>'
            f'{_fix_icon(do)} {ui.esc(label or diagnose.WINDOW[do])}</a>')


def resv_links(iid, kind, *, back, cls, now=True):
    """목록의 행 메뉴와 폰 시트가 예약 행에 다는 두 줄 — 날짜 예약은 변경, 사건 예약은 취소이고 둘 다 「지금 띄우기」가 선다. 예약이 아니면 "".
    `now=False`(못 띄우는 PC 를 기다리는 행)면 「지금 띄우기」를 빼고 부른 쪽이 잠긴 줄을 세운다."""
    first = {"resv": "edit", "wait": "cancel"}.get(kind)
    return "".join(window_link(iid, do, back=back, cls=cls) for do in ((first, "now") if now else (first,))) if first else ""


def _dg_close(ctx, fix, token, *, many, back, filled=True, foot=False):
    """닫기 — 끝난 방식 고르기와 「완료로 닫기」가 한 폼이다(스크립트가 없어도 고른 값이 함께 간다, 안 고르면 `required` 가 막는다).
    foot: 단추를 떼어 따로 준다(`form=` 로 이어진다 — 시트 바닥으로 옮겨도 된다). (폼, 단추)."""
    iid = ctx["iid"]
    opts = "".join(f'<label><input type="radio" name="end" value="{n}" required{" checked" if n == fix.pre else ""}>'
                   f'<span><span class="n">{n}</span> <span class="d">{END_WHY[n]}</span></span></label>' for n in tracker.END_KINDS)
    leg = "끝난 방식" + (f" — {ui.esc(fix.hint)}" if fix.pre and fix.hint else "")
    btn = (f'<button type="submit" form="dgc-{iid}" class="{_cls(filled)}" data-nav-main data-dg-go="{iid}"'
           + ui.tip("고른 방식으로 이슈를 닫는다 — 닫은 자리에서 취소할 수 있다")
           + f'>{ui.icon("check_circle")} <span data-dg-lab>{ui.esc(fix.label)}</span></button>'
           + (f'<span class="dg-hint" data-dg-hint="{iid}">{ui.esc(fix.hint)}</span>' if not fix.pre and fix.hint else ""))
    form = (f'<form class="dg-close" id="dgc-{iid}" action="{ui.addr(f"/issues/{iid}/state")}" method="post" data-dg-do="close">'
            + ui.hidden("token", token) + ui.hidden("state", "done") + ui.hidden("was", ctx["state"]) + ui.hidden("back", back)
            + f'<fieldset class="dg-end"><legend>{leg}</legend><div class="opts">{opts}</div></fieldset>'
            + dg_changes(ctx, fix, many) + ("" if foot else f'<div class="dg-go">{btn}</div>') + "</form>")
    return form, btn if foot else ""


def _dg_unhold(ctx, fix, token, *, back):
    return _post(f'/issues/{ctx["iid"]}/state', token, fix.label, ui.icon("undo"), "보류를 푼다 — 회차가 있으면 진행, 없으면 열림으로 간다",
                 fields=(("state", "open"), ("was", ctx["state"]), ("back", back)), main=True, form_attrs=' data-dg-do="unhold"')


def _in_place(d):
    """그 자리에서 누르는 고치는 동작 — 창을 여는 것은 아니다. 예약처럼 창만 있는 갈래는 멀쩡한 줄 그대로 접혀 있고 넓어지지 않는다."""
    return [f for f in d.fixes if f.kind not in diagnose.WINDOW]


def _dg_record(d):
    """마지막 기록 — 남은 일을 읽고 고르라고 단추 앞에 둔다. 장부가 다 끝난 이슈는 기록에서 찾을 남은 일이 없고, 고를 것이 없으면 안 보인다."""
    if d.record is None or d.kind == "close" or not (_in_place(d) or d.kind == "unknown"):
        return ""
    return f'<div class="dg-rec"><b>{ui.esc(d.record[0])}</b><p>{ui.esc(d.record[1])}</p></div>'


def _dg_reason(ctx, d):
    """까닭 줄(#1487 결정 22) — 결론 둘째 문장이나 마지막 기록이 이미 말한 것은 다시 말하지 않는다."""
    text = ctx.get("reason") or ""
    said = re.split("띄우지 못했다 — |띄우다 실패했다: ", text, maxsplit=1)[-1].split(". 띄우면 이 표시는", 1)[0][:40]
    if not text or d.second and d.second in text or _in_place(d) and d.record and said in " ".join(d.record[1].split()):
        return ""
    return f'<p class="why">{ui.esc(text)}</p>'


def _dg_fixes(ctx, d, token, *, filled=True, back=("/issues", ""), foot=False):
    """고치는 자리 — (줄 글 자리에 설 HTML, 단추 자리에 설 HTML). back: (상태 폼, 띄우기 폼)의 돌아올 곳."""
    body = go = ""
    many = len(_in_place(d)) > 1
    # 「안 정함」 이슈 — 판·시트의 진단 바닥엔 저장소 라디오가 없어 띄우기를 못 푼다. 잠긴 단추와 까닭으로 줄에 두고(채운 단추가 되지 않게,
    # `web/flow.js` `prim`), 띄울 수 있을 때만 붙는 예약 창(`diagnose._fixes` 의 `book`)도 뺀다. 라디오는 머리 줄(`_where`)과 옵션 접이가
    # 든다(이슈 #20179 판 5 작업 4)
    unpicked = foot and ctx.get("pick") is not None
    for i, f in enumerate(d.fixes):
        if unpicked and f.kind == "launch" and f.changes:
            f = f._replace(changes=(), hint=repo_pick.blocked(ctx["repo"]))
        elif unpicked and f.kind == "book":
            continue
        if f.kind in diagnose.WINDOW:
            if f.kind == "now" and (shut := _pc_shut(ctx)):       # 창 안의 띄우기처럼 여기서도 까닭과 함께 잠근다(이슈 #20676)
                go += _dg_dead(f._replace(hint=shut))
            else:
                go += window_link(ctx["iid"], f.kind, f.label, back=back[0] if back[1] else "") if f.changes else _dg_dead(f)
            continue
        if f.kind == "close":
            form, btn = _dg_close(ctx, f, token, many=many, back=back[0], filled=filled, foot=foot)
            body, go = body + form, go + btn
            continue
        if f.kind != "launch" or not _pc_shut(ctx):         # 못 띄우는 동안은 띄우면 바뀔 것을 말하지 않는다
            body += dg_changes(ctx, f, many)
        if f.kind == "unhold":
            go += _dg_unhold(ctx, f, token, back=back[0])
        elif not f.changes:
            go += _dg_dead(f)
        else:
            maybe = bool((ctx.get("fail") or {}).get("maybe"))
            go += (_remeasure(ctx) if (ctx.get("pf") or {}).get("unreach") and not foot else "") + _launch_btn(
                ctx, token, f.label, filled=filled and not maybe and i == 0, back=back[1])
    return body, go


def _left_row(ctx):
    """닫힌 이슈의 「남은 일 #번호 제목 · 상태」 줄(이슈 #20621 결정 4) — 막는 것의 첫 줄만 적고 나머지는 수로 센다. 없으면 빈 글."""
    left = ctx["diag"].left
    if not left:
        return ""
    o = left[0]
    iid = int(o["id"])
    more = f" · 외 {len(left) - 1}건" if len(left) > 1 else ""
    return (f'<p class="nx-left">{ui.icon("subdirectory_arrow_right")}<span>남은 일 '
            f'<a href="{ui.addr(f"/issues/{iid}")}">#{iid}</a> {ui.esc(o["title"])} · {ui.esc(o["word"])}{more}</span></p>')


def _res_row(ctx):
    """닫힌 이슈의 결과 한 문장(이슈 #20621 결정 16) — 결론 바로 아래, 「남은 일」 줄 위. 글은 `issue_face.result_line` 이 낸다."""
    text = ctx.get("result")
    return f'<p class="nx-res">{ui.esc(text)}</p>' if text else ""


def _own_head(ctx, *, token, fr):
    """결론이 머리인 줄 — 사슬 판정·산 세션·닫힘·모름. 결론 글은 `diagnose`, 단추는 고치는 동작과 산 세션이 정한다."""
    d, br, o = ctx["diag"], ctx["branch"], ctx.get("opts") or {}
    k = d.kind
    body, go = _dg_fixes(ctx, d, token)
    what = _res_row(ctx) + _left_row(ctx) + _dg_reason(ctx, d)
    if br == "sess" and k not in _INLINE:
        what += '<p class="also">세션 물음은 확인 중</p>'
    if br == "design":
        what += ('<p class="why">이 판은 설계까지라 승인이 곧 완료다. 설계 세션이 살아 있는 동안은 새 회차를 못 띄우니, 아래 '
                 '단추가 설계 세션을 멈추고 구현 회차를 띄운다</p>')
    if br in ("idle", "design") and o:
        what += _opt_line(o, lead=f'{"구현 회차로" if br == "design" else "다시 띄우면"} {_round_no(ctx)}회차: ')
    elif o and any(f.kind == "launch" and f.changes for f in d.fixes):
        what += _opt_line(o)
    what += (_warn_rows(ctx) if ctx.get("show_pf") else "") + _fail_row(ctx) + _look_row(ctx)
    if br in ("idle", "busy", "design"):
        go = _talk(ctx["iid"])
        if br != "busy":
            go += (_remeasure(ctx) if (ctx.get("pf") or {}).get("unreach") else "") + _launch_btn(
                ctx, token, "구현 회차 띄우기" if br == "design" else "멈추고 다시 띄우기", stop=True)
    elif k == "unknown":
        go = _again(ctx)
    rec = _dg_record(d)
    inline = " dg-inl" if k in _INLINE else ""
    sm = f'<span class="dg-c{inline}"><span class="dg-f">{_dg_first(d)}</span> {_dg_second(d.second)}</span>'
    alert = ctx.get("fail") or (br == "busy" and ctx.get("look") == "busy")
    return _root(ctx, _dg_kind(ctx), sm, _dg_ev(d, ctx.get("code"), ctx.get("span")), what + (f'<div class="dg-b">{rec}{body}</div>' if rec or body else ""), go, fr,
                 cls="dg-own" + (" dg-fx" if _in_place(d) else "") + ("" if d.open else " dg-q"), opened=d.open, role="alert" if alert else "status")


def _ask_head(ctx, *, fr):
    """팀원 요청 이슈의 머리 줄(이슈 #20494 판 3, 정한 것 10) — 이슈 세션을 띄울 자리가 아니다. 결론은 요청 상태 한 줄(`diagnose.ASK_KIND`)이고
    단추는 요청 카드(`#ask-card`)로 가는 링크 하나다. 띄우기·「세션 못 띄움」 아래 칸·「결정 N건이 답을 기다린다」를 두지 않는다."""
    d, a = ctx["diag"], ctx["ask"]
    tip = "요청 카드에서 물음에 답한다 — 보내기는 내가 누른다" if a["go"] == askcard.GOTO_TEXT else "요청 카드로 간다 — 물음과 답이 거기 있다"
    go = _link(askcard.card_loc(ctx["iid"]), a["go"], ui.icon("forum"), tip, filled=a["mine"], main=True)
    sm = f'<span class="dg-c dg-inl"><span class="dg-f">{_dg_first(d)}</span> {_dg_second(d.second)}</span>'
    return _root(ctx, _dg_kind(ctx), sm, _dg_ev(d, ctx.get("code"), ctx.get("span")), "", go, fr, cls="dg-own dg-q", where=False)


def _again(ctx):
    """「다시 확인」 — 세션 상태를 다시 묻는다. 스크립트가 없으면 쪽을 다시 연다."""
    path = f'/issues/{ctx["iid"]}?fresh=1#launch'
    return (f'<a class="btn sm ghost nx-b" data-dg-again href="{ui.addr(path)}"'
            + ui.tip("세션이 살았는지 다시 읽는다") + f'>{ui.icon("refresh")} 다시 확인</a>')


def _taken_head(got, ctx, kind, what, sub, go, *, token, fr, fixable=True):
    """머리를 다른 할 일(답 기다림·머지 실패·계정·안 본 리포트)이나 조정 이슈가 차지한 줄 — 그 글과 단추가 그대로 앞서고, 결론은 편 근거의
    첫 줄이다(설계 5절). 고치는 단추는 어긋난 이슈와 예약에만 낸다(예약은 접힌 안에 선다) — 멀쩡하면 앞선 할 일이 먼저다. 세션 상태를
    모르면(`sess`) 안 낸다."""
    d = ctx["diag"]
    fix = ""
    if (d.open or d.kind in flow.TURN_RESV) and fixable and got["sess"] == "ok":
        body, btn = _dg_fixes(ctx, d, token, filled=False)
        fix = _dg_record(d) + body + (f'<div class="dg-go">{btn}</div>' if btn else "")
    inner = (f'<div class="dg-in"><p class="dg-c"><span class="dg-f">{_dg_first(d)}</span>{_dg_second(d.second)}</p>'
             + (f'<div class="dg-b">{fix}</div>' if fix else "") + _dg_ev(d, ctx.get("code"), ctx.get("span")) + "</div>")
    # 닫힌 이슈는 언제 어떻게 끝났는지가 결론 글에만 있다 — 접힌 근거 밖에 한 줄 적는다(이슈 #20621)
    end = f'<p class="also">{_dg_first(d)}</p>' if d.kind == "done" else ""
    iss = got["issue"]
    if d.kind == "coord" and kind != "coord" and iss.get("state") == "done":      # 조정 이슈의 결론 글은 끝난 때를 말하지 않는다
        end = f'<p class="also">{ui.esc(iss.get("end_kind") or "닫힘")} · {_hm(iss.get("done_at") or iss.get("updated"))}</p>'
    return _root(ctx, kind, f'<span class="dg-c">{what}</span>', inner, end + _res_row(ctx) + _left_row(ctx) + sub, go, fr, cls="dg-tk", lab=True,
                 opened=d.open and fixable and got["sess"] == "ok")


def _bare_line(ctx, text, fr):
    """아직 아무것도 모르는 줄 — 세션 목록을 모으는 중. 조각이 곧 바꾼다."""
    return (f'<div class="nx-line none" id="launch" tabindex="-1" role="status" data-kind="none" data-dg="{int(ctx["iid"])}"{fr}>'
            f'<span class="lab">지금 할 일</span><div class="what"><p>{ui.esc(text)}</p>'
            + (_warn_rows(ctx) if ctx.get("show_pf") else "") + _look_row(ctx) + f'</div><div class="go"></div>{_where(ctx)}'
            + codestage_view.now_line(ctx.get("code")) + "</div>")


def _coord_head(got, ctx, *, token, fr):
    """조정 이슈 — #1327 그대로이고 「띄우기」는 없다(결정 11). 멈춤 갈래도 단추 없이 글만 둔다."""
    d, sess, issue = got["next"], got["sess"], got["issue"]
    if d is None:
        go = ""
        if sess != "ok":
            what = "지금 할 일 확인 중 — 세션 상태를 모으는 중" if sess == "pending" else \
                "지금 할 일 모름 — 세션 상태를 못 읽었다"
        elif got.get("run") is not None:
            r = got["run"]
            own = got.get("own")
            sid = (r.get("session") or {}).get("iid")
            if own is not None:                 # 이슈 조정 세션 자신의 회차 — 사슬 대표 행은 조각 세션일 수 있다(이슈 #20306)
                r = own
            n = f'{r["n"]}회차 ' if r.get("n") else ""
            if own is None and sid is not None and sid != issue["id"]:
                n = f"하위 이슈 #{sid} {n}"          # 조정 세션 없이 조각 세션만 돈다 — 누구 세션인지 적는다
            what = f"지금 할 일 없음 — {n}세션이 돌고 있다" + (f' · {r["run"]}' if r.get("run") else "")
            go = _talk(issue["id"])
        elif issue.get("state") == "done":
            what = f"지금 할 일 없음 — {issue.get('end_kind') or '닫힘'} · {_hm(issue.get('done_at') or issue.get('updated'))}"
        else:
            what = "지금 할 일 없음"
        return _taken_head(got, ctx, "coord", ui.esc(what), "", go, token=token, fr=fr, fixable=False)
    if d["kind"] == "stall" or (d["kind"] == "fail" and d["hit"].get("rid") in (got.get("band_fail") or ())):
        main = ""
    else:
        main, sec = _main_action(d, token=token, filled=True, back="")
        main += sec
    what, sub = _line_what(d, to_band=d["kind"] == "fail" and not main)
    return _taken_head(got, ctx, d["kind"], what, sub, main, token=token, fr=fr, fixable=False)


def render_line(got, *, token, frag=""):
    """머리 한 줄 — `_render_line` 에 떠 있는 메뉴 「지금 할 일」 칸의 대상 표식(`mark_go`)을 단다. 상세 쪽과 조각이 같은 표식을 낸다.
    나를 기다리는 받은 요청이면(`got["rq"]`) 「띄우기」 옆에 「안 하고 닫기」가 선다(이슈 #20442 판단 26·27) — 표식은 `mark_go` 뒤에 달아 주 동작이 되지 않는다."""
    return close_slot(mark_go(_render_line(got, token=token, frag=frag)), got, token)


# ── 안 하고 닫기(이슈 #20442 판단 26·27·30) ─────────────────────────────────────
# 나를 기다리는 받은 요청(`issues.recv_waiting` — 화면 보내기·마킹 요청·팀 포털 마킹 요청)의 머리 줄 단추 칸에 「띄우기」 옆에 서는 접이다. 누르면 그 자리에
# 까닭 칸과 「안 하고 닫기」·「취소」가 서고(`.go:has(>details.rq-close[open])` 가 그동안 「띄우기」를 가린다, web/idhead.css) 닫으면 「절단」으로 닫고 그
# 이슈에 머문다. 접이 안에 `<div>` 를 두지 않는다 — `mark_go` 가 단추 칸을 첫 `</div>` 까지로 읽는다. 폰의 「이 화면」 칸이 같은 손잡이를 누른다(`CLOSE_PACT`).
CLOSE_PACT = 'data-pact="id-close"'
CLOSE_LABEL = "안 하고 닫기"
CLOSE_ICON = "do_not_disturb_alt"


def recv_facts(conn, iid):
    """`_prep` 이 머리 줄 재료에 싣는 값 — 나를 기다리는 받은 요청이면 `{"portal": 닫으면 「처리함」이 될 팀 포털 마크 수}`, 아니면 None.
    읽다 터지면 None — 「안 하고 닫기」 하나가 머리 줄을 죽이지 않는다."""
    try:
        row = tracker.get(conn, iid)
        if row is None or not issues.recv_waiting(conn, iid):
            return None
        import teammarks      # 늦은 import — 합류하지 않은 콘솔은 쓰지 않는다
        return {"portal": len(teammarks.marks_of_issue(row)) if tracker.sent_src(row) == "portal" else 0}
    except Exception as e:                              # noqa: BLE001
        print(f"[next_view] 받은 요청 읽기 실패(#{iid}): {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return None


def close_box(iid, token, *, was, tip, note, said="", cls="", btn="btn sm ghost", fid="rq-why", fields=(), summary=""):
    """「안 하고 닫기」 접이 하나 — 까닭 칸과 「안 하고 닫기」·「취소」(`web/idhead.js`). 받은 요청의 머리 줄(`close_slot`)과 이슈 상세의 「안 함」 제안
    카드(`issues._propose_card`, 이슈 #20619)가 같은 꼴을 쓴다. 폼은 상태 폼이고 「절단」으로 닫은 뒤 그 이슈에 머문다. `fields` 는 더 실을 칸이다."""
    return (f'<details class="rq-close{" " + cls if cls else ""}"><summary class="{btn}"{summary}' + ui.tip(tip)
            + f'>{ui.icon(CLOSE_ICON)} {CLOSE_LABEL}</summary>'
            f'<form class="rq-form" action="{ui.addr(f"/issues/{iid}/state")}" method="post" data-draft="close-why:{fid}:{iid}">'
            + ui.hidden("token", token) + ui.hidden("state", "done") + ui.hidden("end", "절단") + ui.hidden("was", was)
            + ui.hidden("stay", "1") + ui.hidden("back", "/issues") + ui.hidden("draft", f"close-why:{fid}:{iid}") + "".join(ui.hidden(k, v) for k, v in fields)
            + f'<label for="{fid}-{iid}">안 하는 까닭 <span class="s">{ui.esc(note)}</span></label>'
            f'<input id="{fid}-{iid}" name="why" type="text" maxlength="{issues.WHY_MAX}" autocomplete="off">{said}'
            f'<span class="rq-g"><button type="submit" class="btn sm">{CLOSE_LABEL}</button>'
            '<button type="button" class="btn sm ghost" data-rq-cancel>취소</button></span></form></details>')


def close_slot(html, got, token):
    """머리 줄 `html` 의 단추 칸 끝에 「안 하고 닫기」 접이를 단다. 받은 요청이 아니거나 단추 칸이 없으면 글자 그대로."""
    rq = got.get("rq")
    i = html.find(_GO_START)
    if not rq or i < 0:
        return html
    j = html.find("</div>", i)
    iid = int(got["issue"]["id"])
    said = (f'<span class="s">닫으면 팀 포털의 마크 {int(rq["portal"])}개도 「처리함」이 된다</span>' if rq["portal"] else "")
    box = close_box(iid, token, was="open", tip="이 요청을 하지 않고 닫는다 — 절단으로 닫고 까닭은 이슈 기록에 남는다",
                    note="안 적어도 된다. 보낸 사람도 이 이슈에서 본다", said=said, btn="btn sm ghost nx-b",
                    summary=f' {CLOSE_PACT} data-pact-name="{CLOSE_LABEL}" data-pact-icon="{CLOSE_ICON}"')
    return html[:j] + box + html[j:]


# ── 「지금 할 일」 칸(이슈 #20111 판 4, 시안 결정 47) ─────────────────────────────
# 이슈 상세의 떠 있는 메뉴 「이 화면」에 머리 줄의 주 동작이 칸 하나로 선다. 서버가 줄의 단추에 대상 표식(`data-pact="id-go"`)과 칸
# 이름·아이콘(`data-pact-name`·`data-pact-icon`)을 달고, 상세 쪽은 그것으로 칸을 짓고(`go_act`), 줄이 조각으로 바뀌면 web/idacts.js 가
# 같은 표식을 다시 읽는다 — 이름을 짓는 규칙은 여기 하나다.
GO_PACT = "id-go"
GO_ICON = "flag"                  # 단추에 아이콘이 없거나 다른 칸과 겹칠 때
_GO_START = '<div class="go">'
_GO_TAG = re.compile(r"<(a|button)\b([^>]*)>(.*?)</\1>", re.S)


def _go_name(text):
    """칸 이름 — 여덟 자(`ui.ACT_NAME_MAX`)에 맞춰 앞 낱말부터 뗀다(「멈추고 다시 띄우기」 → 「다시 띄우기」). 한 낱말이 넘으면 자른다."""
    words = text.split()
    while len(words) > 1 and len(" ".join(words)) > ui.ACT_NAME_MAX:
        words.pop(0)
    return " ".join(words)[:ui.ACT_NAME_MAX]


def mark_go(html):
    """머리 줄의 단추 칸(`.go`)에서 칸이 대신 누를 단추 하나에 표식을 단다. 주 동작(`data-nav-main`)이 먼저고, 없으면 처음 서는 단추다.
    잠긴 단추와 대화 면으로 가는 링크(「대화 열기」 — 대화 칸과 같은 일)는 대상이 아니다. 대상이 없으면 글자 그대로."""
    i = html.find(_GO_START)
    if i < 0:
        return html
    j = html.find("</div>", i)
    seg = html[i + len(_GO_START):j]
    picks = []
    for m in _GO_TAG.finditer(seg):
        attrs = m.group(2)
        if re.search(r"\sdisabled\b", attrs) or re.search(r'\shref="[^"]*/talk"', attrs):
            continue
        picks.append(m)
    if not picks:
        return html
    m = next((x for x in picks if re.search(r"\sdata-nav-main\b", x.group(2))), picks[0])
    inner = m.group(3)
    ic = re.search(r'<span class="msr[^"]*"[^>]*>([a-z_0-9]+)</span>', inner)
    name = _go_name(_plain(inner))
    if not name:
        return html
    # `forum` 은 대화 칸이 `chat` 으로 바뀌기 전의 아이콘이다 — 팀원 요청 단추의 칸은 그대로 flag 다(이슈 #20621)
    taken = {a[2] for a in issues.DETAIL_ACTS if a[0] != "go"} | {"forum"}
    icon = ic.group(1) if ic and ic.group(1) not in taken else GO_ICON
    tag = (f'<{m.group(1)}{m.group(2)} data-pact="{GO_PACT}" data-pact-name="{ui.esc(name)}"'
           f' data-pact-icon="{ui.esc(icon)}">')
    at = i + len(_GO_START) + m.start()
    end = at + len(f"<{m.group(1)}{m.group(2)}>")
    return html[:at] + tag + html[end:]


def _plain(inner):
    """단추 안 글 — 아이콘 글자를 빼고 태그를 걷은 글."""
    t = re.sub(r'<span class="msr[^"]*"[^>]*>[^<]*</span>', "", inner)
    return " ".join(html_mod.unescape(re.sub(r"<[^>]+>", "", t)).split())


def go_act(html):
    """`mark_go` 가 단 표식 → (칸 이름, 아이콘). 표식이 없으면 None."""
    m = re.search(r'data-pact="%s" data-pact-name="([^"]*)" data-pact-icon="([^"]*)"' % GO_PACT, html)
    if not m:
        return None
    return html_mod.unescape(m.group(1)), m.group(2)


def _render_line(got, *, token, frag=""):
    """머리 한 줄(결정 14~17, B12 · 이슈 #1487 · 이슈 #20018 판 3) — 뿌리 `<div class="nx-line" id="launch" tabindex="-1">`. got:
    `next_action.for_issue` 결과에 `launch`(`launch_ctx`)를 붙인 것. `launch` 가 없으면 등록부·옵션·진단을 모르는 빈 재료로
    그린다. frag: 다시 받을 조각 주소(`data-frag`) — 세션 상태를 아직 모르거나 닿지 않는 자원을 아직 안 쟀을 때만 붙는다."""
    d, sess, issue = got["next"], got["sess"], got["issue"]
    ctx = got.get("launch")
    if ctx is None:
        ctx = _blank_ctx(got)
        ctx["branch"] = _branch(ctx, got)
    # 세션 목록을 모으는 중이어도 이 이슈의 결론은 등록부로 안다 — 아는 것부터 말하고 고치는 단추만 안 낸다(시안 판단 41)
    early = sess == "pending" and d is None and ctx["branch"] == "sess" and ctx.get("diag") is not None \
        and ctx["diag"].kind != "unknown"
    if ctx.get("diag") is None:
        ctx["diag"] = _no_diag(ctx, ctx.get("diag_err") or "")
    pending = sess == "pending" and not (early and ctx["diag"].kind == "done")      # 닫힌 이슈에는 더 모을 것이 없다
    pending_pf = bool(ctx.get("pf")) and ctx["pf"]["unreach"] is None
    fr = f' data-frag="{ui.addr(ui.esc(frag))}"' if (frag and (pending or pending_pf)) else ""
    if frag and pending:      # 저장소를 바꾼 뒤 다시 그린 줄이 아직 모르면 다 지을 때까지 물러서며 다시 받는다(`web/repopick.js`)
        fr += f' data-refetch="{ui.addr(ui.esc(frag))}"'
    src = ui.with_peek(f"/issues/{int(issue['id'])}/{LINE_ACTION}")      # 다시 받는 줄도 이 화면의 잠시 보기를 따른다 — 띄우기 판의 미리 고르기가 안 바뀐다
    fr += f' data-src="{ui.addr(src)}" data-rk-part="line"'
    br = ctx["branch"]
    if br == "coord":
        return _coord_head(got, ctx, token=token, fr=fr)
    if ctx["diag"].kind == diagnose.ASK_KIND:
        return _ask_head(ctx, fr=fr)
    if early:
        ctx["diag"] = ctx["diag"]._replace(fixes=())
        return _own_head(ctx, token=token, fr=fr)
    if br == "sess" and d is None:
        if sess == "pending":
            return _bare_line(ctx, "지금 할 일 확인 중 — 세션 상태를 모으는 중", fr)
        return _taken_head(got, ctx, "unknown", "지금 할 일 모름 — 세션 상태를 못 읽었다",
                           (_warn_rows(ctx) if ctx.get("show_pf") else "") + _look_row(ctx), _again(ctx), token=token, fr=fr)
    if br not in ("other", "sess") or d is None:
        return _own_head(ctx, token=token, fr=fr)
    # #1327 갈래(답 기다림·머지 실패·계정·안 본 리포트) — 주 동작 그대로, 접이는 줄 밖에 선다
    if d["kind"] == "fail" and d["hit"].get("rid") in (got.get("band_fail") or ()):
        # 아래 머지 띠(이슈 #1328)가 같은 실패에 게이트 로그·재시도를 단다 — 여기서도 달면 확인 글이 다른 재시도 폼이
        # 둘 선다(리뷰 결정). 띠가 그 실패를 안 그리면(같은 저장소의 다른 브랜치 요청이 뒤에 섰다 등) 단추를 그대로 둔다
        main, sec = "", ""
    else:
        main, sec = _main_action(d, token=token, filled=True, back="")
    what, sub = _line_what(d, to_band=d["kind"] == "fail" and not main)
    also = list(d.get("also") or ())
    tail = ""
    if also:
        tail += f'<p class="also">그 밖에 {ui.esc(" · ".join(also))}</p>'
    if sess != "ok":
        tail += '<p class="also">세션 물음은 확인 중</p>'
    tail += (_warn_rows(ctx) if ctx.get("show_pf") else "") + _look_row(ctx)
    return _taken_head(got, ctx, d["kind"], what, sub + tail, main + sec, token=token, fr=fr)


def render_fold(ctx, *, token, row):
    """「옵션 바꿔 띄우기」 접이(결정 5) — 머리 줄 밖. 줄 바로 다음이나 ⋯ 안에 선다(`fold_out`). 산 세션이 일하는 중이면 없다(띄우면 거절된다)."""
    if not ctx.get("fold"):
        return ""
    if ctx["branch"] == "coord":
        return issues.launch_fold(token, row, None, dflt=ctx.get("dflt"))
    if not ctx.get("opts"):
        return ""
    stop = ctx.get("fold_stop", False) and ctx.get("live") is not None
    rnd = int(ctx["opts"].get("round") or len(ctx["rounds"]) + 1)
    return issues.launch_fold(token, row, ctx["opts"], stop_first=stop,
                              pf_seen=ctx.get("pf_seen") or "", repo=ctx.get("repo"), pick=ctx.get("pick"),
                              stop_bits=stop_bits(ctx, rnd, f"{rnd}회차: 아래 칸에 고른 값") if stop else None)


def fold_out(ctx):
    """접이가 「지금 할 일」 바로 아래에 설지(이슈 #2309, 결정 2309.1) — 띄우기가 서는 이슈만 밖이고 나머지는 머리의 ⋯ 안이다. 쉬는 세션
    (「멈추고 다시 띄우기」)과 승인 뒤 설계 회차는 밖, 조정 이슈·다른 할 일이 머리인 이슈·일하는 세션·등록부를 못 읽은 때는 안, 그 밖은
    고치는 동작에 누를 수 있는 띄우기가 있나로 가른다. `render_line` 이 `fixes` 를 비우기 전에 부른다."""
    br = ctx["branch"]
    if ctx.get("ask"):
        return False
    if br in ("idle", "design"):
        return True
    if br in ("coord", "other", "busy", "regerr"):
        return False
    d = ctx.get("diag") or _no_diag(ctx, "")         # 진단이 터져도 남는 띄우기 단추를 따라간다
    return any(f.kind == "launch" and f.changes for f in d.fixes)


def line_frag_path(iid, seen, *, fresh=False, look=""):
    """머리 한 줄 조각 주소 — `seen` 은 이 쪽을 열기 **전** 열람 시각(빈 글 = 연 적 없음). 다시 받는 조각이 방금 적은
    열람 때문에 착지한 「리포트 열기」를 지우지 않게 그 값을 싣는다(B5). 연 적 없음은 `none` — 빈 값은 쿼리 파싱이
    버린다(`parse_qs` 기본값). fresh: 닿지 않는 자원 캐시를 건너뛴다(「다시 재기」, 이슈 #1487). look: 한 번 설명을 조각이
    다시 그릴 때도 잇는다(같은 응답의 늦은 반쪽이다)."""
    out = f"/issues/{int(iid)}/{LINE_ACTION}?seen={seen or 'none'}"
    if fresh:
        out += "&fresh=1"
    if look:
        out += f"&look={look}"
    return ui.with_peek(out)


def _prep(conn, iid, *, now=None, seen_override=None, look="", fresh=False, measure=False, registry=None,
          force_pf=False, probe=None, repo=None, diag=True, head=True):
    kw = flow_viewer()
    got = na.for_issue(conn, iid, now=now, seen_override=seen_override, probe=probe, **kw)
    if got is None:
        return None, ""
    seen = got.get("seen") if seen_override is None else seen_override
    bands = _bands(conn, iid, now)
    got["band_fail"] = {b["rid"] for b in bands if b.get("state") == "failed"}
    got["rq"] = recv_facts(conn, iid)
    look = look if look in issues.LOOKS else ""
    # `look=pf` — 서버가 누른 순간 잰 값이 그린 값과 달랐다. 캐시를 믿지 않고 다시 잰다: 첫 그림은 「확인 중」이고
    # 조각(`fresh&look`)이 늦게 잰다. 첫 그림은 여전히 재지 않는다(`measure` 는 부른 쪽 값, 상세는 False). 리뷰 Important 2
    fresh = fresh or look == "pf"
    got["launch"] = launch_ctx(conn, iid, got, look=look, fresh=fresh, measure=measure, registry=registry,
                               force_pf=force_pf, repo=repo)
    if head:      # 머리 줄을 그리는 쪽만 — 쪽과 조각이 여기를 함께 지난다
        got["launch"]["result"] = issue_face.result_line(conn, got["issue"])
        if diag:
            got["launch"]["code"] = issue_face.code_state(conn, iid, now or dt.datetime.now(), bands=bands)
            got["launch"]["span"] = _span(conn, iid)
    if diag:
        try:
            got["launch"]["diag"] = _with_wall(diagnose.of(conn, got["issue"], got["launch"], head=head), _places(got["launch"]))
        except Exception as e:                              # noqa: BLE001 — 진단 하나가 머리 줄과 띄우기를 죽이면 안 된다
            print(f"[next_view] 진단 실패(#{iid}): {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            got["launch"]["diag_err"] = type(e).__name__
    return got, line_frag_path(iid, seen, fresh=fresh, look=look)


def _span(conn, iid):
    """이 이슈가 든 일(이슈 둘 이상)의 `workspan.span_lines` 와 끝났나(`ended`) — 하나뿐이거나 못 읽으면 None(진단의 「일」 줄만 없다)."""
    try:
        work = workspan.work_of(conn, iid)
        if work and work["size"] >= 2:
            return dict(workspan.span_lines(work), ended=bool(work["end"]))
    except Exception:                                       # noqa: BLE001 — 일 층 하나가 머리 줄을 죽이면 안 된다
        pass
    return None


def said_ids(ctx):
    """머리 줄이 번호로 말하는 이슈 — 「남은 일」 줄의 첫째와 결론 글이 가리키는 번호. 관계 칸이 같은 이슈를 되풀이하지 않는 데 쓴다(이슈 #20621 답 15)."""
    d = ctx.get("diag")
    if d is None:
        return set()
    return {int(o["id"]) for o in d.left[:1]} | ({int(n) for n in d.refs} & {int(n) for n in re.findall(r"#(\d+)", f"{d.first} {d.second}")})


def render_line_for(conn, iid, *, token, now=None, seen_override=None, look="", fresh=False,
                    measure=False, registry=None):
    """머리 줄 하나 — 조각이 부른다. 없는 이슈면 빈 글. measure: 닿지 않는 자원을 지금 잰다(조각)."""
    got, frag = _prep(conn, iid, now=now, seen_override=seen_override, look=look, fresh=fresh, measure=measure,
                      registry=registry)
    if got is None:
        return ""
    return render_line(got, token=token, frag=frag)


def render_head_for(conn, iid, *, token, now=None, look="", fresh=False, registry=None, probe=None, repo=None, said=None):
    """상세 쪽이 부른다 — (머리 줄, 「옵션 바꿔 띄우기」 접이, 접이가 줄 바로 아래에 설지 `fold_out`). 열람을 적기 전에 계산한다(B5).
    없는 이슈면 빈 글 둘과 False.
    닿지 않는 자원은 캐시에 있을 때만 그리고, 없으면 「확인 중」으로 두어 조각이 늦게 잰다(결정 28).
    repo: 쪽이 설정 줄과 시트에 쓰려고 이미 잰 저장소(`issues.repo_facts`).
    said: 쪽이 준 빈 집합 — 이 줄이 말한 이슈 번호(`said_ids`)를 담아 준다."""
    got, frag = _prep(conn, iid, now=now, look=look, fresh=fresh, registry=registry, probe=probe, repo=repo)
    if got is None:
        return "", "", False
    out = fold_out(got["launch"])
    if said is not None:
        said |= said_ids(got["launch"])
    return (render_line(got, token=token, frag=frag),
            render_fold(got["launch"], token=token, row=got["issue"]), out)


def _bands(conn, iid, now=None):
    """상세 머리의 머지 띠(`merge_band.issue_slot`)가 그리는 자료 — 머리 줄은 띠가 말하는 실패에 단추와 코드 줄을 또 달지 않는다.
    못 읽으면 빈 목록(띠도 「못 읽었다」로 접히니 머리 줄이 그대로 단다)."""
    try:
        import merge_progress
        return merge_progress.issue_bands(conn, iid, now)
    except Exception:                                       # noqa: BLE001 — 띠 판정 하나가 머리 줄을 죽이면 안 된다
        return []


def render_line_fragment(token, iid, *, seen=None, fresh=False, look=""):
    """`GET /issues/<id>/todoline[?seen=&fresh=&look=]` — 머리 줄을 다시 그린다(세션 상태를 모르던 줄, 「봤음」 뒤, 닿지
    않는 자원을 늦게 잴 때). 읽기만 한다(열람을 적지 않는다). `seen` 이 있으면(빈 글 포함) 그 값을 이 이슈의 열람
    시각으로 쓰고, 없으면 DB 값을 쓴다. 닿지 않는 자원은 여기서 잰다(120초 캐시, `fresh` 면 건너뛴다)."""
    try:
        conn = tracker.connect()
        try:
            html = render_line_for(conn, iid, token=token,
                                   seen_override=None if seen is None else (na.valid_since(seen) or ""),
                                   look=look, fresh=fresh, measure=True)
        finally:
            conn.close()
    except Exception as e:                                  # noqa: BLE001
        return 200, ('<div class="nx-line none" id="launch" tabindex="-1" role="status" data-rk-part="line"><p class="what">'
                     + ui.esc(f"지금 할 일을 읽지 못했다 — {type(e).__name__}") + '</p><div class="go"></div></div>')
    if not html:
        return 404, ('<div class="nx-line none" id="launch" tabindex="-1" role="status" data-rk-part="line"><p class="what">없는 이슈다</p>'
                     '<div class="go"></div></div>')
    return 200, html


# ── 이슈 목록의 시트와 판(이슈 #20018 판 3, #20145) ───────────────

DIAG_ACTION = "diag"                 # 조각 `GET /issues/<id>/diag?on=flow`
# 조각을 연 화면 → (상태 폼, 띄우기 폼)의 돌아올 곳. 옛 「지금」 갈래 `now` 는 걷었다(이슈 #20235) — 열린 옛 쪽이 보내는 `on=now` 는
# 모르는 값으로 `flow` 에 떨어지고, 돌아올 곳은 둘 다 `/issues` 라 같다
DIAG_ON = {"flow": ("/issues", flow.BACK)}
RESV_ACTION = "resv"                 # 예약 창 `GET /issues/<id>/resv?do=` 과 보내기 `POST`(`resv_view`)


def render_diag_for(conn, iid, *, token, measure=False, registry=None, on="flow"):
    """시트와 오른쪽 판에 설 같은 진단 — 처음부터 편 채이고 단추는 바닥 `.dg-foot` 에 따로 선다(옮겨도 된다, 닫기 단추는 `form=` 로 제
    폼을 가리킨다). 머리를 차지한 다른 할 일은 안 본다 — 이 조각은 멈춘 행을 눌러 부른다. 없는 이슈면 빈 글.

    누른 자리에서 바로 서야 하므로 본문 자원을 안 재고 답한 뒤, 잴 것이 있으면 `data-frag`(`&measure=1`)로 이어 받게 한다.
    on: 조각을 연 화면(`DIAG_ON`) — 단추를 누른 뒤 그 화면으로 돌아온다. 모르는 값은 `flow`(이슈 목록)다."""
    on = on if on in DIAG_ON else "flow"
    got, _frag = _prep(conn, iid, measure=measure, registry=registry, head=False)
    if got is None:
        return ""
    ctx = got["launch"]
    d = ctx["diag"] or _no_diag(ctx, ctx["diag_err"])
    ctx["diag"] = d
    known = got["sess"] == "ok" and not ctx["coord"]
    body, foot = _dg_fixes(ctx, d, token, back=DIAG_ON[on], foot=True) if known else ("", "")
    what = _dg_reason(ctx, d) + (_warn_rows(ctx) if ctx.get("show_pf") else "") + _fail_row(ctx)
    path = f"/issues/{int(iid)}/{DIAG_ACTION}?on={on}"
    wait = got["sess"] == "pending" or bool(ctx.get("pf")) and ctx["pf"]["unreach"] is None
    kind = _dg_kind(ctx)
    return (f'<div class="dgn" role="status" data-kind="{kind}" data-dg="{int(iid)}" data-dgk="{ui.esc(d.kind + d.code)}"'
            f' data-src="{ui.esc(ui.addr(path + "&measure=1"))}"'
            + (f' data-frag="{ui.esc(ui.addr(path + "&measure=1"))}"' if wait else "")
            + f'>{_ic(kind)}<p class="dg-c"><span class="dg-f">{_dg_first(d)}</span>{_dg_second(d.second)}</p>'
            + (f'<div class="what">{what}</div>' if what else "")
            + (f'<div class="dg-b">{_dg_record(d)}{body}</div>' if body else "") + _dg_ev(d)
            + f'<div class="dg-foot" data-dg-foot="{int(iid)}">{foot}</div></div>')


def render_diag_fragment(token, iid, *, measure=False, on="flow"):
    """`GET /issues/<id>/diag?on=flow[&measure=1]` — 읽기만 한다. 없는 이슈는 404, 실패는 500 이고 둘 다 한 줄 글이다."""
    try:
        conn = tracker.connect()
        try:
            html = render_diag_for(conn, iid, token=token, measure=measure, on=on)
        finally:
            conn.close()
    except Exception as e:                                  # noqa: BLE001
        print(f"[next_view] 진단 조각 실패(#{iid}): {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return 500, f'<p class="dgn-fail">{ui.esc(f"진단을 읽지 못했다 — {type(e).__name__}")}</p>'
    return (200, html) if html else (404, '<p class="dgn-fail">없는 이슈다</p>')


# ── 계보 카드 띄우기 자리(이슈 #1964, 시안 `specs/2026-11-19-lineage-card-mockups/decisions.md` 판단 1·3·4·6·7·8·29) ──

CHAINACT_ACTION = "chainact"         # 조각 `GET /issues/<id>/chainact`
CHAINACT_HIDE = ("coord", "sess", "regerr")     # 머리 줄도 띄우기가 없는 갈래(판단 8)
HOLD_NOTE = "띄우면 보류가 풀린다"     # 손 발사는 보류를 진행으로 옮긴다(판단 29, 머리 줄 hold 갈래와 같은 글)


def _chain_turn(conn, row, rows):
    """이 이슈 하나의 사슬 판정 — `chain_state.build` 와 같은 `kind_of` 를, 등록부 행 `rows`(None 은 「못 읽었다」)로."""
    import chain_state
    import sessguard
    live = None if rows is None else ({row["id"]} if sessguard.live_bound(conn, row["id"], rows) else set())
    return chain_state.kind_of(conn, row, live=live)


def render_chainact(conn, iid, *, token, now=None, registry=None):
    """계보 카드 상태 블록의 띄우기 자리 — 경고 줄(머리 줄과 같은 글, 아이콘 없이) · 보류 안내 · 테두리 단추 하나.

    단추는 머리 줄 한 번 누름 폼(`_launch_btn`, `POST /issues/N/session`, `quick=1`, `pf_seen`) 그대로다 — 띄우는 길과 서버
    동작은 바뀌지 않고, 사람이 누를 때만 띄운다. 경고(닿지 않는 본문 자원·선행 미완)는 갈래와 상관없이 지금 잰다(`force_pf`,
    `measure`) — 그린 경고 종류가 `pf_seen` 에 실리고, 경고가 있으면 「그래도 N회차 띄우기」다(판단 3·4).

    이 이슈의 사슬 갈래가 끊김·띄울 차례·대기가 아니면, 그리고 머리 줄도 띄우기가 없는 때(접이 없음 — 산 세션·조정 이슈·세션을
    확인하지 못함, 판단 8)나 세션을 못 띄우는 저장소면 '' 다(`web/frag.js` 가 자리를 걷는다). 없는 이슈면 None. registry: `(산 세션 행들, 못 읽은 사유)`."""
    import sessguard
    row = tracker.get(conn, iid)
    if row is None:
        return None
    if registry is None:
        try:
            rows, err = sessguard.shown_rows(), ""
        except sessguard.RegistryError as e:
            rows, err = None, str(e) or "등록부를 못 읽었다"
    else:
        rows, err = registry
    if row.get("state") == "done" or _chain_turn(conn, row, rows)["kind"] not in issues.CHAIN_ACT_KINDS:
        return ""
    # 머리 줄과 같은 등록부 읽기(`issues._registry_once`)
    got, _frag = _prep(conn, iid, now=now, measure=True, registry=(rows, err), force_pf=True, diag=False)
    if got is None:
        return None
    ctx = got["launch"]
    if not ctx.get("fold") or ctx["branch"] in CHAINACT_HIDE or ctx.get("live") is not None or _lock(ctx) or ctx.get("pick") is not None:
        return ""
    o = ctx.get("opts") or {}
    rnd = int(o.get("round") or len(ctx["rounds"]) + 1)
    label = ("그래도 " if _has_warn(ctx) else "") + f"{rnd}회차 띄우기"
    note = f'<p class="cs-note">{HOLD_NOTE}</p>' if ctx["state"] == "hold" else ""
    return (f'<div class="cs-act">{_warn_rows(ctx, icon=False)}{note}'
            f'{_launch_btn(ctx, token, label, filled=False, picks=False)}</div>')


def render_chainact_fragment(token, iid):
    """`GET /issues/<id>/chainact` — 읽기만 한다(열람으로 세지 않는다). 숨김은 200 + 빈 글, 없는 이슈는 404, 실패는 500 —
    200 이 아니면 `web/frag.js` 가 자리의 `data-fail` 글(「확인하지 못했다 — 머리 줄에서 띄우기」)을 그린다."""
    try:
        conn = tracker.connect()
        try:
            html = render_chainact(conn, iid, token=token)
        finally:
            conn.close()
    except Exception as e:                                  # noqa: BLE001 — 조각 하나만 접는다
        print(f"[next_view] 계보 띄우기 자리 실패(#{iid}): {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return 500, ui.esc(f"띄우기 전 확인을 못 했다 — {type(e).__name__}")
    if html is None:
        return 404, "없는 이슈다"
    return 200, html


# ── 「봤음」(결정 28) ──────────────────────────────────────────────────────

# `fmt=json` 답의 알림 글(이슈 #20145 판의 「봤음」·「안 봄으로」 — web/flow.js 가 「#번호 」 뒤에 잇는다)
SEEN_SAID = {"seen": "봤음으로 적었다", "unseen": "안 본 것으로 되돌렸다", "nobody": "열람을 적을 사람을 모른다"}


def handle_seen(iid, form):
    """POST `/issues/<id>/seen` — 누르는 순간 적고 그 전 값을 돌려준다(`fmt=json`). `undo=1` 이면 `prev` 로 다시 적는다.
    JSON 답에는 알림 글 `said` 와, 봤음이면 되돌릴 칸 `undo`(`{"undo": "1", "prev": 그 전 값}` — 판의 10초 「되돌리기」가 그대로 보낸다)를 싣는다.
    폼 그대로 오면(JS 없음) `back`(`now` 면 이슈 목록, 아니면 이 이슈 상세)으로 돌아간다."""
    def f(name):
        return (form.get(name) or [""])[0]
    import auth
    user = auth.acting_user()
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                return 404, ui.page("이슈", ui.empty("없는 이슈다"), active="/issues"), ""
            if f("undo") == "1":
                ok = bool(na.undo_seen(conn, iid, f("prev"), user))
                out = {"ok": ok, "said": SEEN_SAID["unseen"] if ok else SEEN_SAID["nobody"]}
            else:
                got = na.mark_seen(conn, iid, user)
                prev = (got or {}).get("prev") or ""
                out = ({"ok": True, "prev": prev, "said": SEEN_SAID["seen"], "undo": {"undo": "1", "prev": prev}}
                       if got is not False else {"ok": False, "prev": "", "said": SEEN_SAID["nobody"]})
        finally:
            conn.close()
    except sqlite3.Error as e:
        if f("fmt") == "json":
            return 500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False), ""
        return 500, ui.page("이슈", ui.alert("봤음을 적지 못했다", str(e)), active="/issues"), ""
    if f("fmt") == "json":
        return 200, json.dumps(out, ensure_ascii=False), ""
    back = flow.back_loc(form) or issues.detail_loc(iid, issues.safe_back(f("back")))
    return 200, "", back
