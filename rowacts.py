"""목록 행의 ⋯ 메뉴 정의 하나(이슈 #20619, specs/2026-12-22-issue-list-layout-20619-mockups/rowacts-decisions.md 5절).

작업 · 내가 할 일 · 끝남 · 만든 순 · 맡길 거리가 모두 이 정의를 부른다. 행은 보일 줄의 열쇠와 값만 싣고(`cell`), 줄의 HTML 은 쪽에 한 벌
(`template`)이라 `web/rowacts.js` 가 연 행으로 옮겨 채운다 — 만든 순은 한 쪽이 100행이다. 차례는 고정이고 안 맞는 줄은 숨는다(회색으로
두지 않는다). 읽고 정할 일(결정 답하기, 다시 띄우기)은 넣지 않는다 — 판과 이슈 화면의 몫이다.

이 모듈은 어느 목록이 부르는지 모른다. 행의 사실은 부르는 쪽이 준다."""
import driver
import ui

NAME = "동작"
TIP = "동작 — 이 목록에서 바로 한다 (.)"
GIVE = "맡기기"
GIVE_TIP = "세션 하나를 띄워 클로드에게 맡긴다 — 10초 안에 되돌릴 수 있다"
GIVE_TIP_SESSION = "세션 하나를 띄워 맡긴다 — 10초 안에 되돌릴 수 있다"

# (열쇠, 아이콘, 글, 오른쪽 덧글) — 이 차례가 화면의 차례다. 글과 덧글이 행마다 갈리는 줄(고정, 맡기기, 다시 챙길 날, 나중에)은 스크립트가
# 행의 값(`data-pin`·`data-size`·`data-day`·`data-until`)으로 바꾼다
LINES = (
    ("done", "check", "완료로", ""),
    ("wend", "check", "이번 차례 끝", ""),
    ("reopen", "undo", "다시 열기", ""),
    ("give", "outbox", GIVE, "10초 뒤 세션이 뜬다"),
    ("rep", "description", "리포트 열기", ""),
    ("pin", "push_pin", "고정", ""),
    ("resv", "flag", "다시 챙길 날", "날짜 고르기"),
    ("later", "snooze", "나중에", ""),
    ("all", "format_list_bulleted", "모두 보기", "길게 누르기와 같다"),
)
KEYS = tuple(x[0] for x in LINES)
PLACES = ("work", "mine", "made", "delegate")


def keys(place, *, closed=False, weekly=False, give=False, report="", pinned=False, dated=False):
    """이 행에 설 줄의 열쇠 — 5절 표의 「보이는 조건」.

    place: 어느 목록인가(`PLACES`). closed: 닫힌 이슈. weekly: 매주 하는 일. give: 맡길 수 있고 행에 「맡기기」가 안 보인다. report: 최신
    리포트 주소. pinned: 고정됨. dated: 다시 챙길 날이나 보관 날이 걸렸다. 「모두 보기」는 폰 몫이라 데스크톱에서는 스크립트가 뺀다."""
    if place not in PLACES:
        raise ValueError(f"모르는 목록: {place}")
    on = {
        "done": not closed and not weekly,
        "wend": not closed and weekly,
        "reopen": closed,
        "give": give and not closed and place != "mine",
        "rep": bool(report),
        "pin": not closed or pinned,
        "resv": not closed,
        "later": place == "delegate" and not closed and not dated,
        "all": place != "made",
    }
    return tuple(k for k in KEYS if on[k])


def cell(iid, place, *, was="open", closed=False, give=False, report="", pinned=False, dated=False, day="", size="",
         until="", wwas="", drag=False):
    """행 끝 ⋯ — 본문 링크의 **형제**로 둔다(링크 안에 두면 누름이 이슈 열기가 된다). 껍데기는 `details.rowmenu` 라 자리 잡기 · 초점 · Esc ·
    Tab · 바깥 누름은 `web/rowmenu.js` 가 그대로 맡고, 속은 열 때 채운다.

    was: 지금 상태(낙관적 확인 칸). day: 걸린 날 글(「12-29(화)」). size: 맡길 거리의 크기. until: 「나중에」의 보관 기한. wwas: 매주 하는 일의
    확인 칸(`mineweekact.was_map`) — 있으면 「완료로」 대신 「이번 차례 끝」이 선다. drag: 폰에서 끌면 차례가 바뀌는 고정 행(`web/pinsort.js`) — 읽어 주는 이름에 끌기를 더한다."""
    ks = keys(place, closed=closed, weekly=bool(wwas), give=give, report=report, pinned=pinned, dated=dated)
    vals = (("was", was), ("rep", ui.addr(report) if report else ""), ("pin", "1" if pinned else ""), ("day", day), ("size", size),
            ("until", until if "later" in ks else ""), ("wwas", wwas))
    n = int(iid)
    more = '<span class="ra-dg">, 끌면 차례 바꾸기</span>' if drag else ""
    return (f'<details class="rowmenu ra{" ra-d" if drag else ""}" data-ra="{" ".join(ks)}" data-iid="{n}"'
            + "".join(f' data-{k}="{ui.esc(v)}"' for k, v in vals if v)
            + f'><summary aria-haspopup="menu" aria-expanded="false"{ui.tip(TIP)}>{ui.icon("more_horiz")}'
              f'<span class="ra-n">#{n} {NAME}{more}</span></summary></details>')


def give_button(iid):
    """행에 보이는 「맡기기」 — 「바로 맡길 수 있음」 행만 단다(결정 20619.7: 파란 글자, 테두리와 면 없음). 누르면 행의 숨은 `.dlg-give` 폼이
    나가 지금의 10초 유예를 그대로 탄다(`web/rowacts.js`)."""
    tip = GIVE_TIP if driver.uses_claude() else GIVE_TIP_SESSION
    return f'<button type="button" class="ra-g" data-ra-give aria-label="#{int(iid)} {GIVE}"{ui.tip(tip)}>{GIVE}</button>'


def side_lines(iid, token, back, *, was="open", pinned=False, wwas=""):
    """⋯ 가 없는 행의 판과 시트에 앞서 서는 줄 셋 — 완료로(매주 하는 일은 이번 차례 끝) · 고정 · 다시 챙길 날. 폼의 표식(`data-ra-f`)은 `web/rowacts.js` 가 지어 내는
    것과 같아 받는 길과 되돌리기가 하나다."""
    import recheck_view          # 늦은 import — recheck_view 가 화면 모듈을 싣는다
    n, name = int(iid), dict((k, (ic, t)) for k, ic, t, _s in LINES)

    def form(k, pl, path, fields, text, fill=False):
        return (f'<form method="post" action="{ui.esc(ui.addr(f"/issues/{n}/{path}"))}" data-pl="{pl}" data-ra-f="{k}" data-wf-was="{ui.esc(was)}">'
                + ui.hidden("token", token) + ui.hidden("back", back) + "".join(ui.hidden(a, b) for a, b in fields)
                + f'<button type="submit" class="mi">{ui.icon(name[k][0], fill=fill)}{text}</button></form>')
    return ((form("wend", "wend", "week", (("do", "end"), ("was", wwas)), name["wend"][1]) if wwas
             else form("done", "done", "state", (("state", "done"),), name["done"][1]))
            + form("pin", "pin", "talk/pin", (("on", "0" if pinned else "1"),), "고정 해제" if pinned else name["pin"][1], fill=pinned)
            + f'<a class="mi" data-resv href="{ui.esc(ui.addr(recheck_view.href(n, back)))}">{ui.icon(name["resv"][0])}{name["resv"][1]}</a>')


def template(token, back):
    """쪽에 하나 — 메뉴 줄 전부와 쓰기 토큰. 토큰은 속의 숨은 칸이다 — `data-token` 으로 두면 쪽의 토큰 자리를 찾는 다른 스크립트(본 때 알리기
    등)가 이것을 먼저 집는다. `back`: 스크립트가 못 받는 길(경고 화면)에서 돌아올 목록 주소."""
    tags = {"rep": ("a", "a"), "resv": ("a data-resv", "a")}      # 링크 둘 — 다시 챙길 날은 `web/resv.js` 가 `data-resv` 를 보고 창을 연다
    lines = ""
    for k, ic, name, note in LINES:
        start, end = tags.get(k, ('button type="button"', "button"))
        lines += (f'<{start} class="mi" role="menuitem" data-ra-k="{k}">{ui.icon(ic)}<span class="g">{ui.esc(name)}</span>'
                  f'<small>{ui.esc(note)}</small></{end}>')
    return (f'<template data-ra-menu data-back="{ui.esc(back)}">'
            f'<div class="rmenu" role="menu">{lines}</div>{ui.hidden("token", token)}</template>')
