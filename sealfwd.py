"""봉한 옛 번호로 친 CLI 쓰기 넘기기(이슈 #20080 작업 4, spec 「산 세션도 올린다」).

개인 번호를 팀으로 올리면(`teampromote.promote`) 옛 번호는 안내 행이 되고 대응표 `migrate_map(kind='seal')` 에 새
번호가 적힌다. 그 사이 세션이나 사람 터미널이 옛 번호로 `issue-log` 등을 치면 기록이 닫힌 안내 행에 쌓인다 — 콘솔이
CLI 출처(`X-Watchdog-Src: cli:<이름>`) POST 만 새 번호로 돌리고 응답 머리 `FORWARD_HEADER` 로 알린다(CLI 는
`config.cli_forward_note` 로 한 줄 찍는다). 화면 폼은 넘기지 않는다 — 안내 카드가 새 번호를 가리킨다.

읽기만 한다. 대응표가 없는 DB 는 넘기지 않는다."""
import re
import sqlite3

import migrate
import teamrange

FORWARD_HEADER = "X-Watchdog-Forwarded"

_PATH = re.compile(r"^/issues/(\d+)(/.*)$")      # 뒤 조각 필수 — `/issues/<n>` 자체의 POST 는 넘기지 않는다


def candidate(path):
    """넘길 수도 있는 경로 꼴(`/issues/<n>/<뒤>`)인가 — 순수. 콘솔이 DB 를 열기 전에 거른다."""
    return _PATH.match(path or "") is not None


def forward(conn, path):
    """`path` 가 봉한 옛 번호 아래의 쓰기 경로면 `(새 경로, 옛 번호, 새 번호)`, 아니면 None.

    팀으로 올린 안내 행(대응표 `url` 이 이 콘솔의 `/issues/<새 번호>`)만 넘긴다 — 팀 콘솔로 옮긴 옛 안내 행
    (`migrate.seal`, `url` 이 바깥 http(s) 주소이고 `new_id` 가 옛 번호 그대로)은 이 콘솔에 갈 곳이 없다."""
    m = _PATH.match(path or "")
    if m is None or not teamrange.joined(conn):
        return None
    old, rest = int(m.group(1)), m.group(2)
    try:
        row = conn.execute("SELECT new_id FROM migrate_map WHERE kind=? AND old_id=?",
                           (migrate.SEAL_KIND, old)).fetchone()
    except sqlite3.OperationalError:              # 대응표가 없는 DB — 올리기를 한 번도 하지 않았다
        return None
    if row is None or row[0] is None:
        return None
    new = int(row[0])
    link = migrate.sealed_link(conn, old) or ""
    if new == old or link != f"/issues/{new}":    # `sealed_link` 이 이미 `migrate._LOCAL_ISSUE` 꼴만 돌려준다
        return None
    return f"/issues/{new}{rest}", old, new
