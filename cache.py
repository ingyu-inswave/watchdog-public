"""fragment 캐시 — 일정·메일 수집 결과(파싱된 rows)를 파일로 잠깐 들고 있는다.

왜 있나: /·/assist 는 열 때마다 gcal(구글 API)·gmail(IMAP)을 동기 subprocess 로
불러 실측 6.8~10.3초였다(2026-08-14). 골격은 즉시 그리고 카드는 fragment 로
비동기 로딩하되, 몇 분 안의 재방문은 이 캐시로 왕복 없이 즉시 채운다.

- 값은 **파싱된 rows(list[dict])** 만 담는다 — 렌더된 HTML 을 담으면 토큰·이슈
  등록 상태까지 캐시 시점에 얼어붙는다. 렌더는 항상 현재 시점에 한다.
- 저장은 tmp+os.replace 원자(메모 저장과 같은 패턴).
- 일정 생성·삭제처럼 원본을 바꾼 쪽이 invalidate 로 지운다 — 안 지우면 방금
  만든 일정이 TTL 동안 안 보여 '안 들어갔다'로 읽힌다.
"""
import atexit
import collections
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import wdhome

LIVE_CACHE_DIR = wdhome.path("cache")
_LIVE_DB = wdhome.path("tracker.db")


def resolve_dir(env=None):
    """캐시 폴더 — `WATCHDOG_CACHE_DIR` 이 있으면 그 자리다.

    없을 때 `WATCHDOG_TRACKER_DB` 가 라이브 DB 가 아니면 **DB 옆 `<DB>.cache`**
    를 쓴다(이슈 #1033). 사본 DB 로 띄운 콘솔이 캐시만 라이브 `~/.watchdog/cache`
    를 쓰면, 사본의 갱신이 라이브 화면 캐시(`sl-list-*` 등)를 시드 행으로 덮고
    기동 청소(`sweep_old`)가 라이브 파일을 지운다 — 그 조합을 아예 못 만들게 한다.
    """
    env = os.environ if env is None else env
    explicit = env.get("WATCHDOG_CACHE_DIR")
    if explicit:
        return os.path.abspath(os.path.expanduser(explicit))
    db = env.get("WATCHDOG_TRACKER_DB")
    if db and os.path.realpath(os.path.expanduser(db)) != os.path.realpath(_LIVE_DB):
        return os.path.abspath(os.path.expanduser(db)) + ".cache"
    return LIVE_CACHE_DIR


def _under_pytest():
    """pytest 아래에서 도는가 — 수집 중엔 `PYTEST_CURRENT_TEST` 가 아직 없어 모듈 적재로도 본다."""
    return "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ


def _is_live(d):
    return os.path.realpath(d) == os.path.realpath(LIVE_CACHE_DIR)


CACHE_DIR = resolve_dir()
# 시험이 라이브 캐시를 덮지 않게 한다(이슈 #1714). 임시 자리로 돌리는 것은 루트 conftest 의 autouse 뿐이라,
# 그 conftest 가 안 닿는 하위 폴더에서 pytest 를 부르면 `save` 가 라이브 화면 캐시를 픽스처 행으로 덮었다.
# 그 임시 자리는 만든 프로세스가 끝날 때 지운다(이슈 #20354) — 시험이 띄운 하위 프로세스마다 하나씩 남아 /tmp 에 240개가 쌓였다.
# fork 한 자식은 지우지 않는다(부모가 아직 쓴다).
if _under_pytest() and _is_live(CACHE_DIR):
    CACHE_DIR = tempfile.mkdtemp(prefix="watchdog-cache-pytest-")
    atexit.register(lambda d=CACHE_DIR, owner=os.getpid(): os.getpid() == owner and shutil.rmtree(d, ignore_errors=True))
TTL_SEC = 180


def _guard_write():
    """pytest 아래에서 라이브 캐시 폴더에 쓰려 하면 거절한다 — 위 적재 시점 전환 뒤에도 누가
    `CACHE_DIR` 을 라이브로 되돌려 놓은 경우의 둘째 그물이다."""
    if _under_pytest() and _is_live(CACHE_DIR):
        raise RuntimeError(f"pytest 아래에서 라이브 캐시({LIVE_CACHE_DIR})에 쓰지 않는다 — 이슈 #1714")


def sweep_tmp():
    """save 도중 죽은 프로세스가 남긴 고아 .tmp 청소 — load 는 <name>.json 만
    읽어 무해하지만 쌓이기만 한다. 콘솔 기동 시(console.main) 한 번 부른다."""
    _guard_write()
    try:
        for f in os.listdir(CACHE_DIR):
            if f.endswith(".tmp"):
                try:
                    os.remove(os.path.join(CACHE_DIR, f))
                except FileNotFoundError:
                    pass
    except FileNotFoundError:
        pass


def _path(name):
    return os.path.join(CACHE_DIR, f"{name}.json")


# 푼 큰 JSON 파일(이슈 #20673) — 경로 → ((시각 ns, 크기, inode), 푼 값), 오래 안 읽은 것부터 버린다. 이슈 상세 한 장이 2~3MB 짜리
# 넷을 두 번씩, 세션 목록을 열세 번 풀었다. 작은 파일은 푸는 값이 여는 값과 비슷해 담지 않는다 — 수만 개라 큰 것을 밀어낸다.
# 메모리는 파일 크기의 약 2.7배다(2026-12-28 파일 넷 10.3MB → 26.6MB).
KEEP_MIN = 64 << 10
KEEP_MAX = 16
_PARSED = collections.OrderedDict()
_PARSED_LOCK = threading.Lock()


def _stamp(st):
    return st.st_mtime_ns, st.st_size, st.st_ino


def read_json(path):
    """JSON 파일의 값 — `KEEP_MIN` 이 넘는 파일은 안 바뀌었으면 앞서 푼 값을 그대로 준다. 못 읽으면 `OSError`, 못 풀면 `ValueError`.

    **받은 값을 고치지 않는다** — 같은 객체를 다음 화면도 받는다. 고칠 것이면 부른 쪽이 베낀다(그물은 `tests/frozenjson.py`)."""
    try:
        now = _stamp(os.stat(path))
    except FileNotFoundError:
        with _PARSED_LOCK:
            _PARSED.pop(path, None)
        raise
    with _PARSED_LOCK:
        hit = _PARSED.get(path)
        if hit is not None and hit[0] == now:
            _PARSED.move_to_end(path)
            return hit[1]
    with open(path, encoding="utf-8") as f:
        now = _stamp(os.fstat(f.fileno()))        # 읽기 전에 연 파일에서 잰다 — 그새 바뀌면 도장이 옛것이라 다음에 다시 푼다
        data = json.load(f)
    with _PARSED_LOCK:
        _PARSED.pop(path, None)
        if now[1] >= KEEP_MIN:
            _PARSED[path] = now, data
            while len(_PARSED) > KEEP_MAX:
                _PARSED.popitem(last=False)
    return data


def load(name, ttl=TTL_SEC):
    """(rows, age_sec) 또는 None. 없음·깨짐·TTL 초과를 전부 None 으로 접는다 —
    호출자는 '캐시 없음' 하나만 다루면 된다. 미래 ts(시계 역행)도 낡은 것으로
    친다: 신선하다고 믿으면 시계가 돌아올 때까지 영원히 낡은 rows 를 낸다.
    rows 는 다음 화면과 나눠 쓴다 — 고칠 것이면 베낀다(`read_json`)."""
    try:
        data = read_json(_path(name))
        ts, rows = data["ts"], data["rows"]
        age = time.time() - float(ts)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if age < 0 or age >= ttl:
        return None
    return rows, int(age)


def save(name, rows):
    _guard_write()
    os.makedirs(CACHE_DIR, exist_ok=True)
    # tmp 이름은 호출마다 분리한다 — ThreadingHTTPServer 라 같은 키를 두 요청이
    # 동시에 save 하면 공유 tmp 는 교차 쓰기·replace 경합이 된다(리뷰 Minor).
    fd, tmp = tempfile.mkstemp(dir=CACHE_DIR, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "rows": rows}, f, ensure_ascii=False)
        os.replace(tmp, _path(name))
    except BaseException:
        try:
            os.remove(tmp)
        except FileNotFoundError:
            pass
        raise


# 백그라운드 갱신 중인 키 — 같은 키의 만료 조회가 연달아 와도 갱신 스레드는
# 하나만 뜬다(폰 새로고침 연타·JS 재조회가 겹치는 게 일상 경로다).
# _GEN 은 키별 세대 번호 — invalidate 가 올린다. fetch 를 시작할 때의 세대와
# 저장할 때의 세대가 다르면 그 rows 는 변이 이전 것이라 버린다. 이 가드가
# 없으면 '만료 방문이 갱신을 kick → 그 왕복(2.5~20초) 안에 일정 삭제·본문
# 읽음이 invalidate → 스레드가 변이 이전 rows 를 신선(age 0)으로 저장'이라는
# 부활 경합이 난다(2026-08-14 리뷰 재현).
_INFLIGHT = set()
_GEN = {}
_INFLIGHT_LOCK = threading.Lock()
# 백그라운드 갱신이 잇달아 실패한 수와 마지막 오류 글(이슈 #1082) — 키 → (수, 글). 성공하면 지운다. 캐시가 아예 없는
# 자리(`cached_nowait`)는 낡은 값도 나이도 없어, 이것이 없으면 「모으는 중」이 영영 돈다.
_FAILS = {}
# 콘솔 무효화 회차(이슈 #20060 판 3) — `invalidate` 마다 +1. 미리 지어 둔 화면은 지을 때의 이 값과 지금 값이 다르면 내지 않는다:
# DB 를 안 쓰고 캐시만 지우는 쓰기(세션 끄기 뒤 `drop_list_cache` 등)도 옛 본문을 무효로 만든다.
_EPOCH = 0
# 이름 → (fetch, lag, ttl) — 이 프로세스가 마지막으로 그 이름을 읽은 수집 함수(`cached`·`_refresh_async` 가 적는다). 미리 짓기가
# 낸 본문의 낡은 캐시 갱신을 콘솔이 그 화면을 그리지 않고 걸 때 쓴다(`kick`). fetch 는 이미 요청 밖 스레드에서 다시 부르는
# 함수다(`_refresh_async`) — 늦게 불러도 된다.
_FETCH = {}
# 이름 → 지금 파일에 든 값을 **모으기 시작한** 때(epoch, 이슈 #20115) — 파일 시각은 모으기가 끝난 때라, 그 앞에 바뀐 것을 담았는지
# 못 가른다. 이 프로세스가 저장한 것만 안다(`started`).
_START = {}


def fail_info(name):
    """(잇단 실패 수, 마지막 오류 글) 또는 None — 마지막 백그라운드 갱신이 성공했거나 아직 안 돌았으면 None."""
    with _INFLIGHT_LOCK:
        return _FAILS.get(name)


def invalidate(*names):
    _guard_write()
    global _EPOCH
    for n in names:
        with _INFLIGHT_LOCK:
            _GEN[n] = _GEN.get(n, 0) + 1
            _EPOCH += 1
        try:
            os.remove(_path(n))
        except FileNotFoundError:
            pass


def invalidate_prefix(prefix):
    """이름이 prefix 로 시작하는 캐시를 전부 무효화 — **키가 파라미터를 담는**
    계열용(옛 로드맵의 `roadmap-cal-<창 시작일>` 이 그랬다 — #2348 판 3 로 걷혔다).
    그런 계열은 이름을 열거할 수 없으므로 `invalidate(*names)` 로는 못 지운다. 원본을
    바꾼 쪽이 이걸 부르지 않으면 방금 지운 값이 TTL 동안 화면에 남는다.

    파일이 없어도(아직 한 번도 안 채워진 창) 세대는 올린다 — 그 창을 지금
    수집 중인 스레드의 결과를 버리기 위해서다. 세대 사전은 파일이 아니라
    **방문한 키** 기준이라, 열거 대상은 디스크와 _GEN 의 합집합이다."""
    names = set(_GEN)
    try:
        names |= {f[:-5] for f in os.listdir(CACHE_DIR) if f.endswith(".json")}
    except FileNotFoundError:
        pass
    invalidate(*[n for n in names if n.startswith(prefix)])


def sweep_old(max_age=7 * 86400):
    """오래된 캐시 파일 청소 — 키가 파라미터를 담는 계열이 생기면서
    (옛 로드맵의 `roadmap-cal-<날짜>` 는 창 clamp 상 최대 ~2000개였다) 이름 공간이 유한하지만
    크다. TTL 이 3분인 값들이라 하루 넘은 파일은 스테일 fallback 으로서의
    가치도 없다. 콘솔 기동 시 sweep_tmp 와 함께 한 번 부른다."""
    _guard_write()
    now = time.time()
    try:
        for f in os.listdir(CACHE_DIR):
            if not f.endswith(".json"):
                continue
            p = os.path.join(CACHE_DIR, f)
            try:
                if now - os.path.getmtime(p) > max_age:
                    os.remove(p)
            except FileNotFoundError:
                pass
    except FileNotFoundError:
        pass


def _gen(name):
    with _INFLIGHT_LOCK:
        return _GEN.get(name, 0)


def _save_if_current(name, gen0, rows, start):
    """fetch 시작 시점 세대(gen0)가 그대로일 때만 저장 — invalidate 가 그 사이
    지나갔으면 rows 는 변이 이전 것이다(위 _GEN 주석의 부활 경합). 저장을 락
    안에서 하는 이유: 세대 확인과 저장 사이에 invalidate 가 끼면 창이 그대로
    남는다(파일 하나 json 이라 락 점유는 ms 단위)."""
    with _INFLIGHT_LOCK:
        if _GEN.get(name, 0) != gen0:
            return False
        save(name, rows)
        _START[name] = start
        return True


def _refresh_async(name, fetch, lag=0.0):
    """fetch→save 를 데몬 스레드로. 실패는 조용히 버린다 — 화면엔 이미 스테일이
    나가 있고, '언제 수집됐는지' 나이 표시가 실패의 정직한 신호다(다음 방문이
    다시 kick 한다). 키가 이미 갱신 중이면 아무것도 안 한다.
    `lag` 초를 쉬고 시작한다 — 파이썬 일이 무거운 수집은 이 갱신을 부른 요청과 GIL 을 다퉈 그 화면을 늦춘다(이슈 #20027).
    세대는 쉰 뒤에 읽는다. 쉬는 사이 온 invalidate 는 수집 전이라 버릴 까닭이 없다."""
    with _INFLIGHT_LOCK:
        _FETCH[name] = (fetch, lag, _FETCH.get(name, (None, 0.0, None))[2])
        if name in _INFLIGHT:
            return
        _INFLIGHT.add(name)
        gen0 = _GEN.get(name, 0)

    def run():
        nonlocal gen0
        try:
            if lag:
                time.sleep(lag)
                gen0 = _gen(name)
            start = time.time()
            rows = fetch()
            _save_if_current(name, gen0, rows, start)
            with _INFLIGHT_LOCK:
                _FAILS.pop(name, None)
        except Exception as e:  # noqa: BLE001 — 위 docstring 의 이유로 삼킨다(수와 글만 `fail_info` 로 남긴다)
            with _INFLIGHT_LOCK:
                _FAILS[name] = (_FAILS.get(name, (0, ""))[0] + 1, str(e) or e.__class__.__name__)
        finally:
            with _INFLIGHT_LOCK:
                _INFLIGHT.discard(name)

    try:
        threading.Thread(target=run, daemon=True,
                         name=f"cache-swr-{name}").start()
    except RuntimeError:
        # 스레드 고갈 등으로 못 띄우면 키를 되돌린다 — 안 되돌리면 그 키는
        # 재기동까지 영구 '갱신 중'이 된다. 화면엔 이미 스테일이 나갔으니
        # 다음 방문이 다시 kick 하면 된다(삼킴).
        with _INFLIGHT_LOCK:
            _INFLIGHT.discard(name)


def cached_nowait(name, fetch, ttl=TTL_SEC, lag=0.0):
    """`cached` 와 같되 **캐시가 아예 없을 때** 동기 fetch 대신 백그라운드 수집을 걸고 None 을 준다(이슈 #1082).
    첫 방문이 수집 시간(세션 목록 조립 4~5초)을 통째로 기다리지 않게 하는 자리다 — 부르는 쪽은 None 이면 빈 값과
    「모으는 중」 알림으로 그리고, 다음 조회가 채워진 값을 받는다. 낡은 값이라도 있으면 `cached` 그대로다(SWR)."""
    if load(name, ttl=float("inf")) is None:
        _refresh_async(name, fetch)
        return None
    return cached(name, fetch, ttl=ttl, lag=lag)


def cached(name, fetch, fresh=False, ttl=TTL_SEC, lag=0.0):
    """(rows, age_sec|None, err|None, refreshing). age None = 방금 라이브.
    `ttl` 은 신선 판정 초(기본 TTL_SEC) — 짧은 값이 필요한 키(머지 큐의 대기
    커밋 수, 60초)가 자기 값을 준다. 스테일 fallback 은 ttl 과 무관하다. `lag` 은 낡은 값을 낼 때 백그라운드 갱신을
    몇 초 늦출지다(`_refresh_async`) — 캐시가 없어 기다리는 수집은 늦추지 않는다.

    상태 지도:
    - TTL 내 캐시 → (rows, age, None, False). 그대로 낸다.
    - **TTL 만료 캐시 → (낡은 rows, age, None, True) 즉시 + 백그라운드 갱신**
      (stale-while-revalidate, 2026-08-14 사용자 승인 판). 동기 재수집은 IMAP
      꼬리 지연(평시 2.5초·꼬리 20초+)을 카드 대기로 그대로 노출했다 —
      만료 방문도 즉시 뜨고, 새 값은 fragment 재조회(ui.FRAG_JS)가 실어 온다.
    - 캐시 없음(첫 수집·invalidate 직후) → 동기 fetch. 실패는 전파(실패 카드가
      맞다). invalidate 된 키에 스테일을 내면 그건 오답이다(일정 변이 자리).
    - fresh=True(새로고침 링크) → 동기 fetch. 사람이 '지금 값'을 요구한 자리라
      스레드로 미루지 않는다. 실패 시 스테일 있으면 (rows, age, err, False) —
      갱신 실패로 화면을 비우는 건 더 나쁘다. 스테일도 없으면 전파.

    실패는 캐시에 남기지 않는다(다음 시도가 바로 재수집하게)."""
    with _INFLIGHT_LOCK:
        _FETCH[name] = (fetch, lag, ttl)
    if not fresh:
        got = load(name, ttl=ttl)
        if got is not None:
            return got[0], got[1], None, False
        got = load(name, ttl=float("inf"))
        if got is not None:
            _refresh_async(name, fetch, lag)
            return got[0], got[1], None, True
    gen0, start = _gen(name), time.time()
    try:
        rows = fetch()
    except Exception as e:
        got = load(name, ttl=float("inf"))
        if got is not None:
            return got[0], got[1], str(e) or e.__class__.__name__, False
        raise
    # 동기 경로도 세대 가드를 탄다 — 이 fetch 왕복 중 다른 요청이 invalidate
    # 했으면(일정 삭제 등) 이 rows 는 변이 이전 것이다. 화면엔 이번 응답으로
    # 나가지만 캐시엔 남기지 않는다(다음 조회가 재수집).
    _save_if_current(name, gen0, rows, start)
    return rows, None, None, False


# ── 미리 짓기가 쓰는 손잡이(이슈 #20060 판 3) ─────────────────────────────────────────────────────

def failing():
    """마지막 백그라운드 갱신이 실패한 캐시 이름들(정렬) — `fail_info` 가 None 이 아닌 것."""
    with _INFLIGHT_LOCK:
        return sorted(_FAILS)


def epoch():
    """콘솔 무효화 회차 — `invalidate` 가 한 번 돌 때마다 오른다."""
    with _INFLIGHT_LOCK:
        return _EPOCH


def kick(name):
    """그 이름의 낡은 캐시 갱신을 건다(`_refresh_async`) — 이 프로세스가 그 이름의 수집 함수를 알면 True(이미 신선하거나
    갱신 중이어도 True), 모르면 False. 신선한지는 파일 시각으로 잰다(본문 JSON 을 읽지 않는다 — 세션 목록 캐시는 크다).
    미리 짓기 프로세스가 낸 본문(`stale`·지난 신선 기한)을 콘솔이 낼 때 지금 라우트가 그리며 걸던 갱신을 대신 건다."""
    with _INFLIGHT_LOCK:
        got = _FETCH.get(name)
        if got is None:
            return False
        if name in _INFLIGHT:
            return True
    fetch, lag, ttl = got
    if ttl is not None:
        try:
            age = time.time() - os.path.getmtime(_path(name))
        except OSError:
            age = None
        if age is not None and 0 <= age < ttl:
            return True
    _refresh_async(name, fetch, lag)
    return True


def started(name):
    """그 캐시에 든 값을 모으기 시작한 때(epoch) — 파일이 없으면 None, 이 프로세스가 모은 것이 아니면 0.0(아주 옛것으로 친다)."""
    with _INFLIGHT_LOCK:
        return _START.get(name, 0.0) if os.path.exists(_path(name)) else None


def refresh(name, fetch, ttl, lag):
    """신선해도 지금 다시 모은다(요청 밖 스레드, 갱신 중이면 그대로). `ttl`·`lag` 는 쓰지 않고 `kick` 몫으로 적어 둔다."""
    _refresh_async(name, fetch)
    with _INFLIGHT_LOCK:
        _FETCH[name] = (fetch, lag, ttl)


def refreshing(names):
    """이름들 가운데 하나라도 지금 갱신 중이면 True — 미리 짓기가 갱신이 끝난 뒤에 다시 짓게 기다리는 자리."""
    with _INFLIGHT_LOCK:
        return any(n in _INFLIGHT for n in names)
