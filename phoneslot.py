"""phoneslot — 폰 하단 오른쪽 끝 단추에 둘 것(이슈 #20544 판 1). 조수·대화·지원 가운데 하나다(지원은 이슈 #20564).

정본은 specs/2026-12-18-plain-chat-20544-mockups/phone-slot/decisions.md 이고 화면에 서는 이름은 「대화」다(결정 20544.3). 값은 사람
설정 `chat.phone_slot`(`defaults.SPECS`) 한 행이다. 바꾸는 길은 둘이다 — 그 단추를 길게 누르기(`web/phoneslot.js` → `POST /talk/slot`)와
설정 화면의 「화면·동작」 카드. 읽는 길도 둘이다 — 첫 그림(`ui.sec_html`, 프로세스 캐시 `ui.phone_slot`)과 폰 화면이 되묻는 `/secretary/state` 의
`slot`(다른 폰 화면이 다음 물음에 따라온다, 판단 15). 데스크톱은 이 값을 보지 않는다.

같은 카드의 `nav.retap`(켜진 하단 탭을 다시 누르면, 이슈 #20564)과 `nav.find`(「검색」 칸을 누르면, 이슈 #20619)도 폰 하단 줄의 값이라
`warm` 이 함께 데운다(`ui.set_nav_retap`·`ui.set_nav_find`). 폰의 부하 넷(`fab.load`·`fab.breath`·`fab.users`·`fab.pcs`, 이슈 #20679·#20769·#20848)도 여기서
데운다(`ui.set_fab`)."""
import sqlite3
import time

import defaults
import tracker
import ui

KEY = "chat.phone_slot"
RETAP_KEY = "nav.retap"
FIND_KEY = "nav.find"
FAB_KEYS = ("fab.load", "fab.breath", "fab.users", "fab.pcs")   # `ui.set_fab` 의 인자 차례
PATH = "/talk/slot"


def warm(conn=None):
    """DB 값(끝 단추 자리·다시 누르기·「검색」 칸·폰의 부하) → `ui` 캐시(`desk.warm_window` 와 같은 약속) — 콘솔 기동과 설정 저장 뒤에 부른다. DB 실패면 캐시를 종전대로 두고 False."""
    try:
        own = conn is None
        c = tracker.connect() if own else conn
        try:
            v = defaults.get(c, KEY)
            retap = defaults.get(c, RETAP_KEY)
            find = defaults.get(c, FIND_KEY)
            fab = [defaults.get(c, k) for k in FAB_KEYS]
        finally:
            if own:
                c.close()
    except (sqlite3.Error, OSError):
        return False
    ui.set_phone_slot(v)
    ui.set_nav_retap(retap)
    ui.set_nav_find(find)
    ui.set_fab(*fab)
    return True


def handle(form, user=None):
    """`POST /talk/slot` 의 몸통(토큰은 콘솔이 쟀다) → (code, 답). 됐으면 200 `{"ok": true, "value", "at"}` — `at` 은 저장한 서버 시각이고,
    화면은 그보다 앞서 센 `/secretary/state` 답의 자리 값을 버린다. 모르는 값은 400, 팀이 잠근 칸은 409 `{"ok": false, "error": "팀이 잠갔다"}` 이고 아무것도 안 쓴다."""
    v = (form.get("value") or [""])[0]
    if not defaults.accepts(KEY, v):
        return 400, {"ok": False, "error": "모르는 값이다"}
    try:
        conn = tracker.connect()
        try:
            defaults.put(conn, KEY, v, user)
        finally:
            conn.close()
    except defaults.Locked:
        return 409, {"ok": False, "error": "팀이 잠갔다"}
    except (sqlite3.Error, OSError) as e:
        return 500, {"ok": False, "error": f"저장소 오류 — {str(e) or e.__class__.__name__}"}
    ui.set_phone_slot(v)
    return 200, {"ok": True, "value": v, "at": time.time()}
