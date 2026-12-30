"""관제소 키 사용 날 기록(이슈 #2346).

키보드 층 설계(#2343 `specs/2026-12-04-keyboard-layer-design.md`)는 키 누름 기록이 없어 화면 연 날과 지난 이슈로만
키 사용을 추정했다(같은 폴더 `decisions.md` 「알려진 한계」). 이 모듈이 그 기록이다.

**세는 것.** `g`+글자(어느 화면으로 갔나 — 글자가 아니라 간 곳을 적는다. 글자는 사람이 바꿀 수 있다), `;` 표지,
`r` 글 칸, `?` 겹침, 결정 숫자 답, 조수 고르기 `Alt+0`(`sec:pick`, 이슈 #20799 — `web/secwin.js`), 한 창 여러 칸의 묶음 키 다섯(`desk:group`·`desk:pane`·`desk:move`·`desk:count`·
`desk:menu` — 셸이 칸 문서의 키 층으로 보낸다, 이슈 #20156), 테마를 사람이 고른 날(`theme:<값>` — 이슈 #20279
판단 11·42·75: 테마를 머리 단추에서 보기 설정으로 옮긴 것이 맞았나를 30일 뒤 보려는 기록이라 날짜가 핵심이다. 불러올 때·되살릴 때의
테마 걸기는 적지 않는다). 키 이름은 아래 `KEYS` 와 `g:<간 곳>`·`theme:<값>` 꼴뿐이다.

**지표는 쓴 날 수다.** 원시 누름 횟수가 아닌 까닭은 ux 프로필 2절과 같다 — 하루 2만 건 날이 섞이면 횟수는 한 날에
끌려간다. 그래서 저장부터 사람·날·키마다 한 행(`tracker.key_use`, `INSERT OR IGNORE`)이고, 횟수는 처음부터 없다.

쓰는 길은 `POST /keys/used`(`web/keys.js` 가 sendBeacon 으로, 테마 고름은 `web/view.js` 의 `wdView.usedTheme` 이 fetch 로 —
둘 다 같은 날 같은 키는 브라우저가 한 번만 보낸다, 저장소 표 `wd.keyuse` 를 같이 쓴다) 하나,
읽는 길은 `bin/key-days`(라이브 DB 에 읽기 전용 연결) 하나다.
"""
import datetime
import re
import sqlite3

import tracker
import view

# 고정 키 — 이름 → 사람이 읽는 이름. `bin/key-days` 는 이 열을 0 날이어도 늘 보인다(0 은 「숨겨져서 안 쓰였나」부터
# 본다 — ux 프로필 2절). `desk:` 다섯은 한 창 여러 칸의 묶음 키다(이슈 #20156, 설계 6.6 — 셸이 칸 문서의 키 층으로 보낸다).
KEYS = {
    ";": "; 표지",
    "r": "r 글 칸",
    "?": "? 이 화면 키",
    "num": "숫자 답",
    "desk:group": "묶음 오가기",
    "desk:pane": "칸 고르기",
    "desk:move": "칸 옮기기",
    "desk:count": "칸 수",
    "desk:menu": "탭 메뉴",
    "sec:pick": "조수 고르기",
}
GO_PREFIX = "g:"
GO_MAX = 300
THEME_PREFIX = "theme:"
_GO_RE = re.compile(r"^g:\S{1,%d}$" % GO_MAX)
WINDOW_DAYS = 30


def norm_key(key):
    """받을 수 있는 키 이름이면 그대로, 아니면 `ValueError` — 아무 글이나 표에 쌓이지 않게 한다."""
    k = str(key or "").strip()
    if k in KEYS or _GO_RE.match(k):
        return k
    if k.startswith(THEME_PREFIX) and k[len(THEME_PREFIX):] in view._THEME_SET:   # 보기 값 표(`view.THEMES`)에 있는 값만
        return k
    raise ValueError(f"키: {k[:40]!r}")


def label(key):
    """사람이 읽는 이름 — `g:/issues` 는 `g → /issues`."""
    if key.startswith(GO_PREFIX):
        return "g → " + key[len(GO_PREFIX):]
    if key.startswith(THEME_PREFIX):
        return "테마 고름 → " + dict(view.THEMES).get(key[len(THEME_PREFIX):], key[len(THEME_PREFIX):])
    return KEYS.get(key, key)


def record(user_id, key, day=None, *, conn=None):
    """오늘(`day`) 이 사람이 이 키를 썼다고 적는다. 같은 날 두 번째부터는 아무 일도 없다. 새로 적었으면 True."""
    k = norm_key(key)
    d = day or datetime.date.today().isoformat()
    own = conn is None
    c = conn or tracker.connect()
    try:
        with c:
            n = c.execute("INSERT OR IGNORE INTO key_use(user_id, day, key) VALUES(?,?,?)",
                          (int(user_id or 0), d, k)).rowcount
    finally:
        if own:
            c.close()
    return n == 1


def window(today, days=WINDOW_DAYS):
    """`(lo, hi)` — 오늘을 넣어 `days` 날."""
    return (today - datetime.timedelta(days=days - 1)).isoformat(), today.isoformat()


def day_counts(conn, lo, hi, user_id=None):
    """키 → 창 안에서 쓴 날 수. `user_id` 가 None 이면 사람을 가리지 않고 날만 센다. 고정 키는 0 이어도 든다.
    표가 아직 없으면(콘솔이 이 판 뒤로 한 번도 안 떴다) 고정 키 0 들이다."""
    out = {k: 0 for k in KEYS}
    q = "SELECT key, COUNT(DISTINCT day) FROM key_use WHERE day BETWEEN ? AND ?"
    args = [lo, hi]
    if user_id is not None:
        q += " AND user_id=?"
        args.append(int(user_id))
    try:
        rows = conn.execute(q + " GROUP BY key", args).fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return out
        raise
    for k, n in rows:
        out[k] = n
    return out


def connect_ro(path=None):
    """라이브 DB 읽기 전용 연결 — 읽는 길이 스키마를 만들거나 쓰지 않는다(ux 프로필 2절)."""
    p = path or tracker.DB_PATH
    conn = tracker.connect_ro(p)        # 작업자 PC 의 `bin/key-days` 는 DB 문을 지난다(이슈 #20676)
    conn.row_factory = None             # 부르는 쪽은 튜플로 읽는다
    return conn


def rows_sorted(counts):
    """`(날 수, 키)` 를 날 수 내림차순, 같으면 고정 키 먼저·이름순으로."""
    return sorted(((n, k) for k, n in counts.items()),
                  key=lambda t: (-t[0], 0 if t[1] in KEYS else 1, t[1]))
