"""이 일 지켜보기(이슈 #20791)의 이슈 화면 — 머리 단추, 더 보기의 줄, 켜짐 줄, 켜고 끄는 `POST·GET /issues/<번호>/watch`.
상태와 글은 `livewatch` 가 정하고, 누른 뒤의 화면은 `web/livewatch.js` 가 바꾼다. 판단은 specs/2026-12-31-live-watch-20791-mockups/decisions.md."""
import datetime
import json
import sqlite3
import sys

import livewatch
import tracker
import ui

ICON = "mobile_lock_portrait"
NAME, NAME_ON = "이 일 지켜보기", "그만 지켜보기"
TIP = NAME + " — 단계를 폰 잠금 화면에 세운다"
TIP_ON = NAME_ON + " — 폰에 세운 알림을 내린다"
# 못 켜는 까닭의 창 — 제목, 글, 갈 곳의 이름
WHY = {"none": ("이은 폰이 없다", "단계를 세울 폰이 아직 없다. 폰에 관제소 앱을 받아 이으면 여기서 바로 누를 수 있다.", "폰 잇기"),
       "off": ("알림을 폰으로 보내지 않는다", "이은 폰은 있지만 알림이 폰으로 가지 않는다. 설정의 「폰 앱」에서 까닭을 볼 수 있다.", "폰 앱 설정")}
NEXT_SOON, NEXT_CALM = 3, 60        # 줄을 다시 묻는 간격(초) — 폰에 세우는 중(1분까지)과 그 밖. 안 서는 폰을 하루 내내 3초마다 묻지 않는다
NOT_HAND = "지켜보기는 사람이 화면에서 누를 때만 켠다 — 아무것도 바꾸지 않았다"


def _form(iid, token, on, back, button, attrs=""):
    return (f'<form action="{ui.base()}/issues/{int(iid)}/watch" method="post" data-lw{attrs}>{ui.hidden("token", token)}{ui.hidden("back", back)}'
            f'{ui.hidden("act", "off" if on else "on")}{button}</form>')


def head_button(iid, token, *, on, back):
    """머리의 켬끔 단추 — 폰에서는 걷히고 「이 화면」 칸이 대신 누른다. 이름은 늘 같고 켜짐은 `aria-pressed` 와 채운 아이콘이 말한다."""
    return _form(iid, token, on, back,
                 f'<button type="submit" class="btn sm icon{"" if on else " ghost"}" data-pc data-pact="id-watch" data-on="{int(on)}"'
                 f' aria-label="{NAME}" aria-pressed="{"true" if on else "false"}"{ui.tip(TIP_ON if on else TIP)}>{ui.icon(ICON, fill=on)}</button>')


def more_row(iid, token, *, on, seated, back):
    """더 보기의 줄 — 폰의 칸이 여덟을 넘어 지켜보기 칸이 물러났을 때(`seated` 거짓)만 선다. 마우스 화면은 머리 단추가 늘 있어 안 보인다."""
    return _form(iid, token, on, back,
                 f'<button type="submit" class="btn ghost sm">{ui.icon(ICON, fill=on)} <span data-lw-name>{NAME_ON if on else NAME}</span></button>',
                 ' class="id-mnext id-mwatch"' + (" hidden" if seated else ""))


def line_html(got):
    """켜짐 줄의 글 — `livewatch.page_line` 의 값. 안 켜졌으면 빈 글."""
    if got is None:
        return ""
    tone, text, go, _ = got
    head, sep, rest = text.partition(" · ")
    link = f' <a href="{ui.esc(ui.addr(go[1]))}">{ui.esc(go[0])}</a>' if go else ""
    return (f'<div class="lw-line{" warn" if tone == "warn" else ""}">{ui.icon(ICON, fill=tone != "warn")}'
            f'<p><b>{ui.esc(head)}</b>{ui.esc(sep + rest)}{link}</p></div>')


def _next(got):
    return 0 if got is None else NEXT_SOON if got.state == "rising" else NEXT_CALM


def slot(iid, got):
    """꼬리 줄 아래의 자리 — 안 켜졌을 때도 빈 채로 서서 누른 뒤의 줄을 받는다. `data-next` 는 다시 물을 때까지의 초(0 이면 안 묻는다)."""
    return (f'<div data-rk-part="watch" role="status" data-lw-at="{ui.addr(f"/issues/{int(iid)}/watch")}" data-next="{_next(got)}">'
            f'{line_html(got)}</div>')


def parts(conn, iid, probe=None):
    """이슈 화면이 그릴 재료 (켜졌나, 켜짐 줄) — 지켜볼 수 없는 이슈이거나 못 쟀으면 None. 이것 때문에 이슈 화면이 지면 안 된다."""
    try:
        if not livewatch.offered(conn, iid, probe):
            return None
        got = livewatch.page_line(conn, iid, datetime.datetime.now())
        return got is not None, got
    except Exception as e:  # noqa: BLE001 — 잠긴 DB, 못 읽은 작업 폴더
        print(f"[live-watch] #{iid} 의 단추를 못 쟀다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return None


def _state(conn, iid, now):
    got = livewatch.page_line(conn, iid, now)
    return {"on": got is not None, "line": line_html(got), "next": _next(got)}


def fragment(iid):
    """`GET /issues/<번호>/watch` — 지금 켜졌나와 켜짐 줄. 화면이 폰에 섰는지, 폰에서 그만뒀는지를 이것으로 안다."""
    conn = tracker.connect()
    try:
        if tracker.get(conn, iid) is None:
            return 404, json.dumps({"ok": False})
        return 200, json.dumps({"ok": True, **_state(conn, iid, datetime.datetime.now())}, ensure_ascii=False)
    finally:
        conn.close()


def _press(conn, iid, act, now):
    """누름 하나 → (코드, 답). 거두기와 보내기는 `livewatch` 의 스레드가 한다. 켜기와 되돌리기는 사람 손(`tracker.by_hand_now`)만이다 — 저절로
    시작하는 길을 두지 않고, 세션이 사람의 지켜보기를 밀어내지 못한다. 끄기는 누구나 된다."""
    if tracker.get(conn, iid) is None:
        return 404, {"said": "없는 이슈다"}
    if act in ("on", "undo") and not tracker.by_hand_now():
        return 403, {"said": NOT_HAND}
    if act == "on":
        if livewatch.of_issue(conn, iid):
            return 200, {"said": "이미 지켜보는 중이다", "undo": False, "swapped": 0}
        if why := livewatch.no_phone(conn):
            head, text, go = WHY[why]
            return 409, {"said": head, "why": {"head": head, "text": text, "go": go, "href": ui.addr(livewatch.APP_CARD)}}
        if not livewatch.offered(conn, iid):
            return 409, {"said": "지켜볼 것이 없다 — 아직 안 띄웠거나 끝난 이슈다"}
        old = livewatch.start(conn, iid, now)["swapped"]
        return 200, {"said": f"#{old} 대신 이 일을 지켜본다" if old else "이 일을 지켜본다", "undo": True, "swapped": old}
    if act == "off":
        did = livewatch.stop(conn, iid=iid, why="page", now=now)
        return 200, {"said": "그만 지켜본다" if did else "지켜보고 있지 않았다", "undo": did, "swapped": 0}
    if act == "undo":
        got = livewatch.undo(conn, iid, now)
        if got is None:
            return 409, {"said": "되돌리지 못했다 — 1분이 지났거나 그새 바뀌었다"}
        other = got["on"] if got["on"] != iid else 0
        return 200, {"said": f"되돌렸다 · #{other} 지켜보는 중" if other else "되돌렸다", "undo": False, "swapped": 0}
    return 400, {"said": "모르는 동작이다"}


def handle_post(iid, form):
    """`POST /issues/<번호>/watch` — `act` 는 `on`·`off`·`undo`. `fmt=json` 이면 `{"ok", "said", "on", "line", "next", "undo", "swapped"}`(폰이 없어
    못 켜면 409 에 `why` 가 들고, 사람 손이 아니면 403 이다), 아니면 성공은 이슈 화면으로 302 이고 거절은 까닭 화면이다."""
    import issues       # 함수 안 — issues 가 이 모듈을 싣는다
    def f(name):
        return (form.get(name) or [""])[0]
    as_json, now = f("fmt") == "json", datetime.datetime.now().replace(microsecond=0)
    try:
        conn = tracker.connect()
        try:
            code, out = _press(conn, iid, f("act"), now)
            if as_json:
                out.update(_state(conn, iid, now))
        finally:
            conn.close()
    except sqlite3.Error as e:
        return issues._state_db_fail(e, as_json)
    if as_json:
        return issues._state_json(code, code == 200, out.pop("said"), **out)
    if code == 200:
        return 200, "", issues.detail_loc(iid, issues.safe_back(f("back")))
    why = out.get("why")
    body = ui.alert(why["head"], why["text"]) if why else ui.alert("지켜보기를 바꾸지 않았다", out["said"])
    link = f'<p class="meta"><a href="{ui.addr(livewatch.APP_CARD)}">{ui.esc(why["go"])}</a></p>' if why else ""
    return code, ui.page("이슈", body + link + ("" if code == 404 else issues._back_card(iid)), active="/issues"), ""
