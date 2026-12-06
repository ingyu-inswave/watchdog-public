"""내 메뉴 고치기 화면의 30일 연 날 셈(이슈 #1647 설계 6.7).

세는 요청의 정의: `ops.log` 한 줄 `YYYY-MM-DD HH:MM:SS GET <경로> hdr_token=N -> 200` 꼴이고
`ua=headless` 가 없는 것만 센다(상태 뒤에 붙은 headless 도 거른다). 경로는 질의(`?…`)를 떼고
`config.base_path()` 접두를 뗀 값이다. 같은 날 여러 번 열어도 하루다 — 값은 「연 날 수」.

창은 어제까지 30일(`window`) — 오늘은 아직 끝나지 않았으니 세지 않는다. 날 경계는 줄의 지역 시각
날짜 글자 그대로다(ISO 글자 비교).

캐시: `cache.cached_nowait` · `ttl=inf`. 열쇠에 날(`hi`)과 세는 경로 해시가 든다 — 날이 바뀌거나
세는 경로가 바뀌면 열쇠가 바뀌어 옛 값을 다시 안 쓴다. 옛 열쇠는 기동 `cache.sweep_old()` 가 치운다.
요청 길에서 직접 돌리지 않는 까닭: 로그 한 번 훑기가 0.5초·75MB 실측이라 화면을 막는다
(판 3 계획 「설계와 코드 어긋남」 7·8). 첫 방문은 「세는 중」으로 나가고 다음 조회가 값을 받는다.
"""
import datetime
import hashlib
import time

import cache
import config
import hotkeys
import ui

WINDOW_DAYS = 30


def window(today):
    """`(lo, hi)` ISO 날짜 — hi 는 어제, lo 는 hi 에서 29일 앞(모두 포함해 30일)."""
    hi = today - datetime.timedelta(days=1)
    lo = hi - datetime.timedelta(days=WINDOW_DAYS - 1)
    return lo.isoformat(), hi.isoformat()


def open_days(lines, lo, hi, paths, base=""):
    """경로별로 창 안에서 연 날 수. `paths` 의 모든 경로가 키다(0 포함). 순수 함수."""
    wanted = set(paths)
    seen = set()
    for line in lines:
        if "ua=headless" in line:
            continue
        parts = line.split()
        if len(parts) < 7:
            continue
        if parts[2] != "GET" or parts[4] != "hdr_token=N" or parts[6] != "200":
            continue
        if not (lo <= parts[0] <= hi):
            continue
        path = parts[3].split("?", 1)[0]
        if base and (path == base or path.startswith(base + "/")):
            path = path[len(base):] or "/"
        if path in wanted:
            seen.add((path, parts[0]))
    counts = {p: 0 for p in sorted(wanted)}      # 키 차례를 고정 — 셈 JSON 이 요청마다 같은 글자로 나간다
    for p, _d in seen:
        counts[p] += 1
    return counts


def read_days(log_path, lo, hi, paths, base=""):
    """로그 파일을 읽어 `open_days`. 파일이 없으면 모두 0, 그 밖의 OSError 는 던진다."""
    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            return open_days(f, lo, hi, paths, base)
    except FileNotFoundError:
        return {p: 0 for p in sorted(set(paths))}


def count_paths():
    """세는 경로 — 화면 모집단과 저장값(꺼진 경로 포함). 팀 모드는 부르지 않는다."""
    return sorted({p for p, _l, _g in hotkeys.screens()} | set(ui.first_tier()))


def cache_key(hi, paths, base=""):
    """열쇠 — 날·세는 경로·접두. 접두가 다르면(사외 길 요청은 접두가 사내와 다르다) 셈이 다르니 열쇠도 달라야 한다.
    접두가 비면 종전 열쇠 그대로다."""
    h = hashlib.sha1("\n".join(sorted(paths)).encode("utf-8")).hexdigest()[:8]
    b = "-" + hashlib.sha1(base.encode("utf-8")).hexdigest()[:8] if base else ""
    return f"menu-days-{hi}-{h}{b}"


def state(log_path, today=None):
    """`{state: ok|counting|failed, days, lo, hi, at, err}` — 요청 길을 막지 않는다."""
    today = today or datetime.date.today()
    lo, hi = window(today)
    paths = count_paths()
    base = config.base_path()
    key = cache_key(hi, paths, base)

    def fetch():
        return read_days(log_path, lo, hi, paths, base)

    got = cache.cached_nowait(key, fetch, ttl=float("inf"))
    if got is not None:
        rows, age, _err, _refreshing = got
        at = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - (age or 0)))
        return {"state": "ok", "days": rows, "lo": lo, "hi": hi, "at": at, "err": None}
    fail = cache.fail_info(key)
    if fail:
        return {"state": "failed", "days": {}, "lo": lo, "hi": hi, "at": None, "err": fail[1]}
    return {"state": "counting", "days": {}, "lo": lo, "hi": hi, "at": None, "err": None}
