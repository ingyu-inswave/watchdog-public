"""브리핑 리포트가 눕는 자리 — 경로 규약만 담는 좁은 모듈(이슈 #559 Task 3).

`briefing.py`(집계·발행)는 이 task 와 동시에 다른 task 가 고치는 중이라 같이
쓰면 충돌한다. 여기 있는 상수·헬퍼가 브리핑 라우트(판 G 부터 `gscreens.py`, 옛 console.py)와
비서의 「브리핑」 줄(`assist.py`) 양쪽이 브리핑을 **읽을** 때 보는 유일한 공유 지점이다 — 집계·발행
로직은 없고 자리 규약(task-3-brief.md 인용, briefing.py 의 BRIEFING_DIR·
day_dir·slot_dir 과 같은 값)뿐이다:

    ~/.watchdog/briefing/<YYYY-MM-DD>/<slot>/report.html   # slot ∈ {open, close}

읽는 쪽이 라우트 모듈을 안 보고 이 모듈을 보는 이유: 라우트가 있던 console.py 가 읽는 쪽(옛 `today.py`)을 import 해서,
읽는 쪽이 console.py 를 되돌려 보면 순환 임포트가 됐다. 판 G 뒤로는 둘 다 google 플러그인이라
console 을 볼 수도 없다(플러그인은 console 을 import 하지 않는다)."""
import datetime
import os
import re

def _dir_from_env(env):
    """`WATCHDOG_BRIEFING_DIR` 가 있으면 그 경로 — 시안 재생성이 라이브
    디렉터리를 안 건드리게 하는 문(이슈 #602). `tracker.DB_PATH` 의
    `WATCHDOG_TRACKER_DB` 관례와 같게 import 시점에 한 번 읽는다."""
    return env.get("WATCHDOG_BRIEFING_DIR") or os.path.expanduser(
        "~/.watchdog/briefing")


BRIEFING_DIR = _dir_from_env(os.environ)

# 화이트리스트 — 정규식 `\w+` 로 늘리지 마라(task-3-brief.md 전역 제약, `\w+`
# 는 `etc` 도 통과시킨다). 표시 순서(개시→마감)도 이 튜플이 SOT다 — 비서의
# 브리핑 줄(`assist.briefing_row`)과 목록 페이지 안쪽 순서가 여기서 갈리지 않는다.
SLOTS = ("open", "close")

SLOT_LABEL = {"open": "개시", "close": "마감"}

_DATE_FMT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def valid_day(day):
    """형식(`\\d{4}-\\d{2}-\\d{2}`) + 달력 실존을 **둘 다** 확인한다.

    `2026-13-99` 는 형식 정규식만 통과하고 여기서 걸린다 — 그래서
    `datetime.date.fromisoformat` 를 더한다(형식 검증 하나만으론 못 잡는다)."""
    if not day or not _DATE_FMT_RE.match(day):
        return False
    try:
        datetime.date.fromisoformat(day)
    except ValueError:
        return False
    return True


def slot_dir(day, slot):
    """`day`·`slot` 은 **호출부가 이미 검증한** 값이어야 한다 — 여기서는
    다시 안 본다. 그래도 조립은 상수(BRIEFING_DIR)에서 시작해 이 한 곳으로만
    모은다(조립하는 자리가 하나면 규약이 갈라지지 않는다) — 검증을 통과했다면 day 는 숫자·
    대시뿐이고 slot 은 고정 화이트리스트 문자열뿐이라 `..`·`/` 가 섞일 수
    없다."""
    return os.path.join(BRIEFING_DIR, day, slot)


def report_path(day, slot):
    return os.path.join(slot_dir(day, slot), "report.html")
