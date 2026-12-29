"""cache — fragment 캐시의 계약: 없음/깨짐/만료를 전부 None 하나로, 저장은
원자, cached() 는 fresh 로만 우회. conftest 의 _isolate_cache_dir 가 라이브
~/.watchdog/cache 를 지킨다."""
import collections
import copy
import json
import os
import sys
import threading
import time
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cache
import frozenjson


def test_roundtrip_returns_rows_and_age():
    cache.save("x", [{"a": 1}])
    rows, age = cache.load("x")
    assert rows == [{"a": 1}]
    assert age == 0


def test_missing_and_corrupt_are_none():
    assert cache.load("없음") is None
    os.makedirs(cache.CACHE_DIR, exist_ok=True)
    with open(os.path.join(cache.CACHE_DIR, "깨짐.json"), "w") as f:
        f.write("{잘린 json")
    assert cache.load("깨짐") is None
    # ts 없는 형식(다른 버전이 쓴 파일)도 None — KeyError 를 밖으로 안 낸다
    with open(os.path.join(cache.CACHE_DIR, "형식.json"), "w") as f:
        f.write('{"rows": []}')
    assert cache.load("형식") is None


def test_ttl_expiry(monkeypatch):
    cache.save("x", [1])
    real = cache.time.time
    monkeypatch.setattr(cache.time, "time", lambda: real() + cache.TTL_SEC + 1)
    assert cache.load("x") is None


def test_future_ts_treated_stale():
    """시계 역행: 미래 ts 를 신선으로 치면 시계가 돌아올 때까지 낡은 rows 가
    영원히 신선하다 — 낡음으로 접어 재수집시킨다.

    monkeypatch.undo() 로 시간을 되돌리면 안 된다 — 같은 인스턴스를 쓰는
    conftest 의 캐시 격리까지 풀려 라이브 캐시를 만진다. 파일을 직접 고친다."""
    import json
    cache.save("x", [1])
    p = os.path.join(cache.CACHE_DIR, "x.json")
    with open(p) as f:
        d = json.load(f)
    d["ts"] = cache.time.time() + 100
    with open(p, "w") as f:
        json.dump(d, f)
    assert cache.load("x") is None


def test_save_atomic_no_tmp_residue(tmp_path):
    cache.save("x", list(range(100)))
    assert not [f for f in os.listdir(cache.CACHE_DIR) if f.endswith(".tmp")]


def test_invalidate_removes_and_tolerates_missing():
    cache.save("x", [1])
    cache.invalidate("x", "없던 것")
    assert cache.load("x") is None


def _drain(timeout=2.0):
    """백그라운드 갱신 스레드 완료 대기 — 스레드가 테스트 격리(monkeypatch 된
    CACHE_DIR) 밖으로 살아남아 라이브 캐시에 쓰면 안 된다."""
    t0 = cache.time.time()
    while cache._INFLIGHT and cache.time.time() - t0 < timeout:
        time.sleep(0.01)
    assert not cache._INFLIGHT, "백그라운드 갱신이 제한 시간 안에 안 끝났다"


def test_cached_serves_cache_then_fresh_bypasses():
    calls = []

    def fetch():
        calls.append(1)
        return ["r"]

    rows, age, err, refreshing = cache.cached("k", fetch)
    assert (rows, age, err, refreshing) == (["r"], None, None, False)  # 라이브
    rows, age, err, refreshing = cache.cached("k", fetch)
    assert rows == ["r"] and age == 0 and not refreshing   # 두 번째는 캐시
    assert len(calls) == 1
    cache.cached("k", fetch, fresh=True)     # fresh 는 우회+재저장(동기)
    assert len(calls) == 2


def test_cached_failure_not_cached():
    """fetch 실패는 캐시에 남지 않는다 — 다음 시도가 바로 재수집해야 한다.
    스테일도 없으면 예외가 전파된다(첫 수집 실패는 실패 카드가 맞다)."""
    def boom():
        raise RuntimeError("죽음")
    try:
        cache.cached("k2", boom)
    except RuntimeError:
        pass
    else:
        raise AssertionError("스테일 없는 실패가 전파되지 않았다")
    assert cache.load("k2") is None


def _expire(name):
    """캐시 파일 ts 를 TTL 밖으로 민다(시간 monkeypatch 는 conftest 격리와
    같은 인스턴스를 공유해 위험 — 파일을 직접 고친다)."""
    import json
    p = os.path.join(cache.CACHE_DIR, f"{name}.json")
    with open(p) as f:
        d = json.load(f)
    d["ts"] = cache.time.time() - cache.TTL_SEC - 100
    with open(p, "w") as f:
        json.dump(d, f)


def test_cached_expired_serves_stale_and_refreshes_in_background():
    """SWR 본체 — 만료 캐시는 (낡은 rows, 나이, None, True)로 **즉시** 오고,
    백그라운드 스레드가 새 값을 저장한다. 동기 재수집이었다면 IMAP 꼬리
    지연(20초+)이 그대로 카드 대기였다(2026-08-14 사용자 승인 판)."""
    cache.save("k3", ["옛값"])
    _expire("k3")
    rows, age, err, refreshing = cache.cached("k3", lambda: ["새값"])
    assert rows == ["옛값"]                 # 즉시 스테일
    assert age > cache.TTL_SEC              # 낡음이 숫자로 드러난다
    assert err is None and refreshing is True
    _drain()
    got = cache.load("k3")
    assert got is not None and got[0] == ["새값"]   # 백그라운드가 저장했다


def test_cached_background_failure_keeps_stale_and_reticks():
    """백그라운드 갱신 실패는 조용히 — 스테일은 그대로 남고 다음 방문이 다시
    kick 한다(나이 표시가 정직한 실패 신호)."""
    cache.save("k3f", ["옛값"])
    _expire("k3f")

    def boom():
        raise RuntimeError("bg 죽음")
    rows, age, err, refreshing = cache.cached("k3f", boom)
    assert rows == ["옛값"] and refreshing is True
    _drain()
    rows2, _, _, refreshing2 = cache.cached("k3f", boom)   # 다시 kick
    assert rows2 == ["옛값"] and refreshing2 is True
    _drain()


def test_cached_inflight_dedup_single_fetch():
    """같은 키의 만료 조회가 겹쳐도 갱신 스레드는 하나 — fetch 가 느린 동안
    두 번째 조회가 또 스레드를 띄우면 IMAP 접속이 배가된다."""
    cache.save("k6", ["옛값"])
    _expire("k6")
    calls = []
    gate = threading.Event()

    def slow_fetch():
        calls.append(1)
        gate.wait(2)
        return ["새값"]

    r1 = cache.cached("k6", slow_fetch)
    r2 = cache.cached("k6", slow_fetch)     # in-flight 중 재조회
    assert r1[3] is True and r2[3] is True
    gate.set()
    _drain()
    assert len(calls) == 1


def test_invalidate_during_inflight_refresh_discards_stale_save():
    """부활 경합(리뷰 I-1, 재현 확증 케이스) — 만료 방문이 kick 한 갱신 왕복
    (2.5~20초) 중에 invalidate(일정 삭제·본문 읽음)가 지나가면, 스레드가 들고
    있던 변이 이전 rows 는 버려져야 한다. 저장되면 지운 일정이 신선(age 0)
    행세로 부활해 TTL 동안 남는다 — 세대 카운터(_GEN)가 막는 자리."""
    cache.save("kg", ["변이 전"])
    _expire("kg")
    gate = threading.Event()

    def slow_fetch():
        gate.wait(2)
        return ["변이 전"]

    _, _, _, refreshing = cache.cached("kg", slow_fetch)
    assert refreshing is True
    cache.invalidate("kg")          # fetch 왕복 중 변이
    gate.set()
    _drain()
    assert cache.load("kg", ttl=float("inf")) is None   # 부활 없음


def test_invalidate_during_sync_fetch_discards_save():
    """동기 경로(cold·fresh)도 같은 세대 가드 — fetch 중 invalidate 가 지나가면
    응답은 이번 것으로 나가되 캐시엔 남지 않는다(다음 조회가 재수집)."""
    def fetch_and_mutate():
        cache.invalidate("ks")      # fetch 왕복 중 다른 요청의 변이 시뮬레이션
        return ["변이 전"]

    rows, _age, _err, refreshing = cache.cached("ks", fetch_and_mutate)
    assert rows == ["변이 전"] and refreshing is False
    assert cache.load("ks", ttl=float("inf")) is None


def test_cached_fresh_failure_also_falls_back():
    """새로고침(fresh)은 동기 경로 — 실패해도 스테일 fallback(err 동반).
    갱신 실패로 화면을 비우는 건 더 나쁘다."""
    cache.save("k4", ["옛값"])

    def boom():
        raise RuntimeError("죽음")
    rows, age, err, refreshing = cache.cached("k4", boom, fresh=True)
    assert rows == ["옛값"] and err is not None and refreshing is False


def test_cached_invalidated_key_has_no_fallback():
    """invalidate 된 키는 fallback 도 SWR 도 없어야 한다 — 원본이 변한 자리의
    낡은 값은 스테일이 아니라 오답이다(일정 삭제 직후가 그 자리)."""
    cache.save("k5", ["옛값"])
    cache.invalidate("k5")

    def boom():
        raise RuntimeError("죽음")
    try:
        cache.cached("k5", boom)
    except RuntimeError:
        pass
    else:
        raise AssertionError("무효화된 키가 낡은 값을 냈다")


# ── 캐시 폴더 고르기(이슈 #1033) — 사본 DB 콘솔이 라이브 캐시를 덮던 조합 ──

def test_resolve_dir_env_wins(tmp_path):
    """WATCHDOG_CACHE_DIR 이 있으면 DB 와 무관하게 그 자리다."""
    d = str(tmp_path / "c")
    assert cache.resolve_dir({"WATCHDOG_CACHE_DIR": d}) == d
    assert cache.resolve_dir({"WATCHDOG_CACHE_DIR": d,
                              "WATCHDOG_TRACKER_DB": str(tmp_path / "x.db")}) == d


def test_resolve_dir_copy_db_never_uses_live_cache(tmp_path):
    """사본 DB + 캐시 미지정 → DB 옆 폴더. 라이브 캐시로 떨어지면 안 된다."""
    db = str(tmp_path / "copy.db")
    got = cache.resolve_dir({"WATCHDOG_TRACKER_DB": db})
    assert got == db + ".cache"
    assert got != cache.LIVE_CACHE_DIR


def test_resolve_dir_live_default_unchanged():
    """라이브(env 없음, 또는 DB 가 기본 경로)는 지금 경로 그대로."""
    assert cache.resolve_dir({}) == cache.LIVE_CACHE_DIR
    assert cache.resolve_dir({"WATCHDOG_TRACKER_DB": "~/.watchdog/tracker.db"}) \
        == cache.LIVE_CACHE_DIR


def test_import_reads_env(tmp_path):
    """모듈 전역 CACHE_DIR 이 import 시점 env 로 정해진다 — 콘솔이 실제로 타는 길."""
    import subprocess
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = "import cache; print(cache.CACHE_DIR)"
    def run(**extra):
        env = {k: v for k, v in os.environ.items()
               if k not in ("WATCHDOG_CACHE_DIR", "WATCHDOG_TRACKER_DB")}
        env.update(extra)
        return subprocess.run([sys.executable, "-c", code], cwd=here, env=env,
                              capture_output=True, text=True, check=True).stdout.strip()
    db = str(tmp_path / "copy.db")
    assert run(WATCHDOG_TRACKER_DB=db) == db + ".cache"
    assert run(WATCHDOG_TRACKER_DB=db, WATCHDOG_CACHE_DIR=str(tmp_path / "k")) \
        == str(tmp_path / "k")


def test_cached_nowait_kicks_background_fetch_when_nothing_cached(monkeypatch):
    """캐시가 아예 없으면 동기 fetch 대신 백그라운드 수집을 걸고 None(이슈 #1082 — 맨 /issues 첫 방문이 세션 목록 조립
    4~5초를 기다리던 자리). 낡은 값이라도 있으면 `cached` 그대로다."""
    kicked = []
    monkeypatch.setattr(cache, "_refresh_async", lambda name, fetch: kicked.append(name))
    calls = []
    assert cache.cached_nowait("nw", lambda: calls.append(1) or [1]) is None
    assert kicked == ["nw"] and calls == []          # 동기로 부르지 않았다
    cache.save("nw", [7])
    rows, age, err, _refreshing = cache.cached_nowait("nw", lambda: [8])
    assert rows == [7] and err is None and kicked == ["nw"]


# ── pytest 아래 라이브 캐시 보호(이슈 #1714) — 루트 conftest 가 안 닿는 하위 폴더 실행이 라이브 캐시를 덮던 자리 ──

_HERE_WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _env_without_pytest(home):
    env = {k: v for k, v in os.environ.items()
           if k not in ("WATCHDOG_CACHE_DIR", "WATCHDOG_TRACKER_DB", "PYTEST_CURRENT_TEST", "PYTHONPATH")}
    env["HOME"] = str(home)
    return env


def test_pytest_outside_root_conftest_never_writes_live_cache(tmp_path):
    """루트 conftest 가 없는 자리에서 pytest 를 부르고 `save`·`invalidate`·청소를 불러도 라이브 자리는 그대로다.
    HOME 을 가짜로 돌려 「라이브」 자리를 tmp 안에 두고 잰다 — 진짜 라이브 파일은 건드리지 않는다."""
    import subprocess
    home = tmp_path / "home"
    live = home / ".watchdog" / "cache"
    live.mkdir(parents=True)
    (live / "keep.json").write_text('{"ts": 0, "rows": ["라이브"]}', encoding="utf-8")
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "test_w.py").write_text(
        "import sys\n"
        f"sys.path.insert(0, {_HERE_WD!r})\n"
        "import cache\n"
        "def test_w():\n"
        "    cache.save('claude-usage', [{'name': 'm'}])\n"
        "    assert cache.load('claude-usage')[0] == [{'name': 'm'}]\n"
        "    cache.invalidate('keep')\n"
        "    cache.sweep_old(max_age=-1)\n"
        "    cache.sweep_tmp()\n",
        encoding="utf-8")
    before = os.stat(live / "keep.json").st_mtime_ns
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_w.py"],
                       cwd=proj, env=_env_without_pytest(home), capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(os.listdir(live)) == ["keep.json"]
    assert os.stat(live / "keep.json").st_mtime_ns == before


def test_live_cache_dir_unchanged_outside_pytest(tmp_path):
    """pytest 밖(콘솔이 타는 길)은 라이브 자리 그대로다."""
    import subprocess
    out = subprocess.run([sys.executable, "-c", "import cache; print(cache.CACHE_DIR)"], cwd=_HERE_WD,
                         env=_env_without_pytest(tmp_path), capture_output=True, text=True, check=True).stdout.strip()
    assert out == os.path.join(str(tmp_path), ".watchdog", "cache")


def test_write_to_live_dir_refused_under_pytest(tmp_path, monkeypatch):
    """누가 `CACHE_DIR` 을 라이브로 되돌려 놓아도 pytest 아래 쓰기는 거절된다(둘째 그물).
    「라이브」 자리를 tmp 로 바꿔 재므로 진짜 라이브 파일은 건드리지 않는다."""
    fake_live = tmp_path / "live"
    fake_live.mkdir()
    (fake_live / "k.json").write_text('{"ts": 0, "rows": []}', encoding="utf-8")
    monkeypatch.setattr(cache, "LIVE_CACHE_DIR", str(fake_live))
    monkeypatch.setattr(cache, "CACHE_DIR", str(fake_live))
    for call in (lambda: cache.save("x", [1]), lambda: cache.invalidate("k"),
                 lambda: cache.invalidate_prefix("k"), lambda: cache.sweep_old(max_age=-1), cache.sweep_tmp):
        try:
            call()
        except RuntimeError:
            pass
        else:
            raise AssertionError("라이브 자리 쓰기가 거절되지 않았다")
    assert sorted(os.listdir(fake_live)) == ["k.json"]


_LEAK_PAIR = '''import time
import cache


def _slow():
    time.sleep(0.5)
    return ["앞 테스트가 모은 값"]


def _boom():
    raise RuntimeError("앞 테스트의 실패")


def test_a_leaves_refresh_running():
    cache._refresh_async("leak-probe", _slow)
    cache._refresh_async("leak-boom", _boom)


def test_b_sees_only_its_own_cache():
    time.sleep(1.0)
    assert cache.load("leak-probe", ttl=float("inf")) is None
    assert not cache._INFLIGHT and not cache._FAILS
'''


def test_background_refresh_does_not_leak_into_next_test(tmp_path):
    """앞 테스트가 건 백그라운드 갱신이 그 테스트가 끝난 뒤 끝나면, 저장은 **그때의** `CACHE_DIR` — 다음 테스트의 격리
    폴더 — 에 떨어진다(이슈 #2135). 그러면 다음 테스트의 `cached_nowait` 가 「모으는 중」 대신 앞 테스트의 값을 읽는다:
    `test_detail_badge_omitted_when_agents_none` 의 머리 줄이 세션 목록을 「안다」로 읽고 「1회차 … 종료됨」을 그려
    30일에 세 번 졌다. 루트 conftest 의 격리 픽스처가 테스트 끝에 갱신 스레드를 기다리고 프로세스 기억(`_INFLIGHT`·
    `_FAILS`·`_GEN`)을 테스트마다 새로 두는지, 두 테스트 짝을 루트 conftest 를 실은 채 따로 돌려 잰다(짝이 병렬 작업자에
    갈라지지 않게 xdist 는 끈다)."""
    import subprocess
    (tmp_path / "test_pair.py").write_text(_LEAK_PAIR, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    env["PYTHONPATH"] = _HERE_WD
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist",
                        "-p", "conftest", "--rootdir", str(tmp_path), "test_pair.py"],
                       cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]
    assert "2 passed" in r.stdout


def test_lag_starts_the_refresh_after_the_caller_is_done():
    """낡은 값을 낸 뒤의 갱신을 `lag` 초 늦춘다(이슈 #20027) — 무거운 조립이 부른 화면과 GIL 을 다투지 않게. 늦추는
    동안 온 조회는 새 스레드를 띄우지 않고, 쉬는 사이의 invalidate 는 수집 전이라 새 값을 버리지 않는다."""
    cache.save("klag", ["옛값"])
    _expire("klag")
    calls = []

    def fetch():
        calls.append(cache.time.monotonic())
        return ["새값"]

    t0 = cache.time.monotonic()
    assert cache.cached("klag", fetch, lag=0.3)[0] == ["옛값"]
    assert cache.cached_nowait("klag", fetch, lag=0.3)[0] == ["옛값"]
    assert calls == []
    cache.invalidate("klag")
    _drain()
    assert len(calls) == 1 and calls[0] - t0 >= 0.3
    assert cache.load("klag")[0] == ["새값"]


def test_session_list_refresh_waits_for_the_page(monkeypatch):
    """세션 목록의 뒤 갱신은 두 길(기다림·안 기다림) 모두 `LIST_LAG_S` 만큼 늦게 시작한다(이슈 #20027)."""
    import sessionlist
    lags = []
    monkeypatch.setattr(cache, "_refresh_async", lambda name, fetch, lag=0.0: lags.append((name, lag)))
    cache.save("sl-list-0", [[], [], 0])
    _expire("sl-list-0")
    sessionlist._assembled_base(False, None, wait=False)
    sessionlist._assembled_base(False, None, wait=True)
    assert sessionlist.LIST_LAG_S > 0 and lags == [("sl-list-0", sessionlist.LIST_LAG_S)] * 2


def test_pytest_temp_cache_dir_is_removed_when_process_ends(tmp_path):
    """pytest 아래에서 라이브 자리를 피해 만든 임시 캐시 자리는 그 프로세스가 끝날 때 지워진다(이슈 #20354) — 시험이 띄운
    하위 프로세스마다 `watchdog-cache-pytest-*` 가 하나씩 남아 /tmp 에 240개가 쌓였다. fork 한 자식이 끝날 때는 지우지 않는다."""
    import subprocess
    tmp = tmp_path / "t"
    tmp.mkdir()
    env = _env_without_pytest(tmp_path / "home")
    env.update(TMPDIR=str(tmp), PYTEST_CURRENT_TEST="x")
    code = ("import os, cache; d = cache.CACHE_DIR; print(d)\n"
            "import sys; sys.stdout.flush(); pid = os.fork()\n"
            "if pid == 0: raise SystemExit(0)\n"
            "os.waitpid(pid, 0); print(os.path.isdir(d))")
    out = subprocess.run([sys.executable, "-c", code], cwd=_HERE_WD, env=env,
                         capture_output=True, text=True, check=True).stdout.split()
    assert os.path.basename(out[0]).startswith("watchdog-cache-pytest-") and out[0].startswith(str(tmp))
    assert out[1] == "True"                          # 자식이 끝나도 부모의 자리는 남는다
    assert os.listdir(tmp) == []                     # 부모가 끝나면 지워진다


# ── 안 바뀐 큰 파일은 다시 풀지 않는다(이슈 #20673) ──

@pytest.fixture
def parses(monkeypatch):
    """`cache` 가 JSON 을 푼 수 — 시험 그물(`frozenjson`)을 걷고 빈 기억에서 센다."""
    monkeypatch.setattr(cache, "read_json", frozenjson._real)
    monkeypatch.setattr(cache, "_PARSED", collections.OrderedDict())
    real, n = json.load, []
    monkeypatch.setattr(cache, "json", types.SimpleNamespace(load=lambda f: n.append(f.name) or real(f), dump=json.dump))
    return n


BIG = [{"n": i, "pad": "가" * 40} for i in range(1000)]


def test_unchanged_big_file_is_parsed_once(parses):
    cache.save("big", BIG)
    assert os.path.getsize(cache._path("big")) >= cache.KEEP_MIN
    got = [cache.load("big")[0] for _ in range(3)]
    assert got == [BIG] * 3 and len(parses) == 1
    cache.cached("big", lambda: 1 / 0, ttl=60)
    assert len(parses) == 1


def test_expired_file_is_parsed_once_too(parses, monkeypatch):
    """만료된 캐시는 신선 판정과 낡은 값 읽기로 두 번 불렸다."""
    cache.save("big", BIG)
    monkeypatch.setattr(cache, "_refresh_async", lambda *_a, **_k: None)
    real = time.time
    monkeypatch.setattr(cache.time, "time", lambda: real() + 500)
    rows, age, _err, refreshing = cache.cached("big", lambda: 1 / 0, ttl=60)
    assert rows == BIG and age >= 500 and refreshing and len(parses) == 1


def test_changed_file_is_parsed_again(parses):
    """같은 크기로 바뀌어도, 시각까지 같아도(inode 가 다르다) 새 값을 준다."""
    cache.save("big", BIG)
    cache.load("big")
    st = os.stat(cache._path("big"))
    new = [dict(BIG[0], pad="나" * 40)] + BIG[1:]
    cache.save("big", new)
    os.utime(cache._path("big"), ns=(st.st_atime_ns, st.st_mtime_ns))
    assert cache.load("big")[0] == new and len(parses) == 2


def test_age_still_grows_on_a_kept_file(parses, monkeypatch):
    cache.save("big", BIG)
    cache.load("big")
    real = time.time
    monkeypatch.setattr(cache.time, "time", lambda: real() + 100)
    assert cache.load("big")[1] in (100, 101)
    assert cache.load("big", ttl=50) is None


def test_removed_file_is_forgotten(parses):
    cache.save("big", BIG)
    cache.load("big")
    cache.invalidate("big")
    assert cache.load("big") is None and not cache._PARSED


def test_small_files_are_not_kept_and_big_ones_are_capped(parses, monkeypatch):
    cache.save("small", [1])
    cache.load("small")
    assert not cache._PARSED
    monkeypatch.setattr(cache, "KEEP_MAX", 2)
    for n in ("a", "b", "c"):
        cache.save(n, BIG)
    for n in ("a", "b", "a", "c"):          # 오래 안 읽은 b 가 밀린다
        cache.load(n)
    assert [os.path.basename(p) for p in cache._PARSED] == ["a.json", "c.json"]


def test_rows_read_from_cache_refuse_a_change():
    """시험의 그물 — 받은 값을 고치면 그 자리를 적고 진다. 베낀 것은 고쳐도 된다."""
    cache.save("x", {"rows": [{"a": 1}]})
    got = cache.load("x")[0]
    dict(got["rows"][0])["a"] = 2
    copy.deepcopy(got)["rows"].append(1)
    list(got["rows"]).clear()
    assert json.loads(json.dumps(got)) == {"rows": [{"a": 1}]} == got
    for change in (lambda: got["rows"][0].update(a=2), lambda: got["rows"].append(1), lambda: got.pop("rows"), lambda: got["rows"].sort()):
        with pytest.raises(frozenjson.SharedJsonChanged):
            change()
    said = frozenjson.take()
    assert len(said) == 4 and all("test_cache.py" in r for r in said)
