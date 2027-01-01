"""자주 여는 화면 미리 짓기 — 콘솔 쪽 `prebuild.py` 와 콘솔 연결(이슈 #20060 판 3 작업 5).

- 판정 표(`decide`), 저장소 상한(건수·바이트, 오래 안 낸 것부터), 겹침 한 번 짓기, 짓기 프로세스 시간 초과·죽음·RSS·지문.
- 다시 짓기 — 「DB 바뀜」 1초 묶음, 사람이 최근 연 때만, 낡은 캐시는 갱신을 건 뒤 끝나면 다시 짓기.
- 라우트 — 지어 둔 본문도 판 2 머리 규칙(쪽 이동 GET 만 저장 허용, 그 밖 `no-store`)이 같다, DB 가 바뀌면 옛 본문을 안 낸다,
  POST 는 저장소에 닿지 않는다, 끈 스위치.
- 진짜 짓기 프로세스 하나(`test_prebuild_worker._BOOT`)로 콘솔 본문과 같은 바이트.

가짜 짓기 프로세스는 두 꼴이다 — 관리 판정을 재는 메모리 가짜(`FakeProc`)와, 틀·시간 초과·죽음을 재는 작은 파이썬 프로세스(`FAKE`).
"""
import http.client
import json
import os
import subprocess
import sys
import threading
import time
import types

import pytest

import cache
import changes
import config
import console
import gatelog
import prebuild
import prebuild_worker
import tracker
from helpers import LiveConsole

ROW = {"id": "deadbeef", "kind": "background", "state": "working", "name": "#1 일"}
# 루트 conftest `_no_console_threads`(autouse)가 시험마다 덮기 전의 진짜 — 수집 때 붙잡는다
_REAL_PREBUILD_START = console._prebuild_start


# ── 가짜 ──────────────────────────────────────────────────────────────────────────────────────────

class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeProc:
    """메모리 가짜 — `reply(obj)` 가 답을 짓는다(기본은 부른 차례가 든 본문)."""

    def __init__(self, reply=None, *, ready=True, delay=0.0):
        self.calls = []
        self.disabled = None
        self.timeout = 0.5
        self._ready = ready
        self.delay = delay
        self.stats = {}
        self._lock = threading.Lock()
        self.reply = reply or (lambda obj, n: {"ok": True, "code": 200, "body": f"built-{n}", "fp": "f",
                                               "stale": [], "fresh": {}})

    def ready(self):
        return self._ready and self.disabled is None

    def due(self, mono=None):
        return False

    def start(self):
        return True

    def cpu_s(self):
        return 0.0

    def call(self, obj):
        with self._lock:
            self.calls.append(obj)
            n = len(self.calls)
        if self.delay:
            time.sleep(self.delay)
        return self.reply(obj, n)


def _mgr(proc, clock=None, *, state="S1", gen="-", **kw):
    """상태 값을 바꿔 가며 쓰는 관리자 — `m.st` 가 snapshot 이 내는 (state, gen)."""
    box = types.SimpleNamespace(st=(state, gen))
    kw.setdefault("direct", lambda key, ctx: (200, "direct"))
    kw.setdefault("ready", lambda key, ctx: True)
    m = prebuild.Manager(proc, snapshot=lambda key: ({"ctx": 1}, *box.st), clock=clock or Clock(), log=lambda m: None,
                         **kw)
    m.box = box
    return m


def _get(m, key=("/issues", None, True), human=True):
    return m.get(key, {"ctx": 1}, *m.box.st, human=human)


# 틀을 말하는 작은 가짜 짓기 프로세스 — argv: 갈래 지문. ok: 답한다, hang: 요청에 답하지 않는다, die: 요청에 죽는다.
FAKE = r"""
import json, struct, sys, time
mode, fp = sys.argv[1], sys.argv[2]
out, inp = sys.stdout.buffer, sys.stdin.buffer
def send(o):
    d = json.dumps(o).encode()
    out.write(struct.pack(">I", len(d)) + d)
    out.flush()
send({"fp": fp})
n = 0
while True:
    h = inp.read(4)
    if len(h) < 4:
        sys.exit(0)
    req = json.loads(inp.read(struct.unpack(">I", h)[0]))
    n += 1
    if mode == "hang":
        time.sleep(3600)
    if mode == "die":
        sys.exit(3)
    send({"ok": True, "code": 200, "body": "built:%s:%d" % (req["key"][0], n), "fp": fp, "stale": [], "fresh": {}})
"""


def _proc(mode, fp="fp-1", expect="fp-1", **kw):
    return prebuild.Proc(prebuild.spawner([sys.executable, "-c", FAKE, mode, fp]), expect, log=lambda m: None, **kw)


# ── 판정 ──────────────────────────────────────────────────────────────────────────────────────────

def _entry(state="S", agents="-", built_at=1000.0, **kw):
    return prebuild.Entry(200, "본문", state, agents, built_at, **kw)


@pytest.mark.parametrize("entry, dv, gen, now, want", [
    (None, "S", "-", 1000.0, "build"),                                     # 없다
    (_entry(), None, "-", 1000.0, "build"),                                # DB 번호를 모른다
    (_entry(), "S2", "-", 1000.0, "build"),                                # DB 가 바뀌었다
    (_entry(agents=(1, 5.0)), "S", None, 1000.0, "build"),                 # 세션 목록을 비웠다(띄우기·끄기 직후)
    (_entry(), "S", "-", 1059.9, "serve"),                                 # 셋 다 맞다
    (_entry(agents=(1, 5.0)), "S", (1, 5.0), 1010.0, "serve"),
    (_entry(agents=(1, 5.0)), "S", (1, 9.0), 1010.0, "serve_rebuild"),     # 세션 목록 세대만 다르다
    (_entry(agents=None), "S", (1, 9.0), 1010.0, "serve_rebuild"),         # 비었던 목록이 찼다
    (_entry(), "S", "-", 1060.0, "serve_rebuild"),                         # 60초
    (_entry(), "S", "-", 999.0, "serve_rebuild"),                          # 시계 역행
    (_entry(), "S", "-", 1599.9, "serve_rebuild"),
    (_entry(), "S", "-", 1600.0, "build"),                                 # 10분 — 묵은 것은 내지 않는다
    (_entry(due={"sl-list-0": 1010.0}), "S", "-", 1010.0, "serve_rebuild"),  # 읽은 캐시 신선 기한 지남
    (_entry(due={"sl-list-0": 1010.0}), "S", "-", 1009.0, "serve"),
    (_entry(stale=("sl-list-0",)), "S", "-", 1000.0, "serve_rebuild"),     # 지을 때 이미 낡은 캐시
])
def test_decide_table(entry, dv, gen, now, want):
    assert prebuild.decide(entry, dv, gen, now) == want


# ── 저장소 ────────────────────────────────────────────────────────────────────────────────────────

def test_store_count_cap_evicts_least_recently_served():
    st = prebuild.Store(max_items=3, max_bytes=1 << 20)
    for k in "abc":
        st.put(k, _entry())
    st.touch("a")                           # a 를 냈다 → b 가 가장 오래 안 낸 것
    st.put("c", _entry())                   # 있는 열쇠를 다시 지어도 자리는 그대로
    st.put("d", _entry())
    assert st.keys() == ["c", "a", "d"]
    assert len(st) == 3


def test_store_byte_cap():
    body = "가" * 100                        # 300 바이트
    st = prebuild.Store(max_items=24, max_bytes=1000)
    for k in "abcd":
        st.put(k, prebuild.Entry(200, body, "S", "-", 0.0))
    assert st.keys() == ["b", "c", "d"] and st.nbytes == 900
    st.put("b", prebuild.Entry(200, "x", "S", "-", 0.0))
    assert st.nbytes == 601
    assert not st.put("c", prebuild.Entry(200, "y" * 1001, "S", "-", 0.0))   # 상한보다 큰 본문 — 두지 않고 옛 것도 지운다
    assert st.keys() == ["b", "d"] and st.nbytes == 301


# ── 겹침 ──────────────────────────────────────────────────────────────────────────────────────────

def test_flights_single_build_for_same_state():
    fl = prebuild.Flights()
    calls = []
    gate = threading.Event()

    def fn():
        calls.append(1)
        gate.wait(2)
        return "본문"
    out = []
    ths = [threading.Thread(target=lambda: out.append(fl.run("k", "S", fn, timeout=5))) for _ in range(8)]
    for t in ths:
        t.start()
    time.sleep(0.2)
    gate.set()
    for t in ths:
        t.join(5)
    assert calls == [1] and out == ["본문"] * 8


def test_flights_other_state_builds_separately():
    fl = prebuild.Flights()
    started, release = threading.Event(), threading.Event()
    got = []

    def slow():
        started.set()
        release.wait(2)
        return "옛"
    t = threading.Thread(target=lambda: got.append(fl.run("k", "S1", slow)))
    t.start()
    started.wait(2)
    assert fl.run("k", "S2", lambda: "새") == "새"            # 옛 번호 짓기를 기다리지 않는다
    release.set()
    t.join(5)
    assert got == ["옛"]


def test_manager_concurrent_requests_build_once():
    proc = FakeProc(delay=0.3)
    m = _mgr(proc)
    out = []
    ths = [threading.Thread(target=lambda: out.append(_get(m))) for _ in range(6)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(5)
    assert len(proc.calls) == 1
    assert out == [(200, "built-1")] * 6


def test_request_build_jumps_ahead_of_background():
    g = prebuild.Gate()
    assert g.acquire(False)
    order = []
    lo = threading.Thread(target=lambda: (g.acquire(False, 5), order.append("lo"), g.release()))
    lo.start()
    time.sleep(0.1)
    hi = threading.Thread(target=lambda: (g.acquire(True, 5), order.append("hi"), time.sleep(0.05), g.release()))
    hi.start()
    time.sleep(0.1)
    g.release()
    lo.join(5)
    hi.join(5)
    assert order == ["hi", "lo"]


# ── 판정이 낸 것 ──────────────────────────────────────────────────────────────────────────────────

def test_serve_then_dv_change_builds_again():
    proc = FakeProc()
    clock = Clock()
    m = _mgr(proc, clock)
    assert _get(m) == (200, "built-1")
    assert _get(m) == (200, "built-1") and len(proc.calls) == 1
    m.box.st = ("S2", "-")                                         # 답하기·상태 바꾸기 → DB 커밋 → dv 바뀜
    assert _get(m) == (200, "built-2")
    proc._ready = False                                            # 짓기 프로세스가 없어도 옛 본문은 안 낸다
    m.box.st = ("S3", "-")
    assert _get(m) == (200, "direct")
    assert m.stats()["serve"] == 1 and m.stats()["direct"] == 1


def test_serve_rebuild_serves_and_queues():
    proc = FakeProc()
    clock = Clock()
    m = _mgr(proc, clock, gen=(1, 5.0))
    m.kind = lambda key: "merge"
    _get(m, ("/merge", None, True))
    m.box.st = ("S1", (1, 9.0))                                    # 세션 목록만 새로 받았다
    assert _get(m, ("/merge", None, True)) == (200, "built-1")
    assert list(m._q) == [("/merge", None, True)]
    m.tick(wait=False)
    assert len(proc.calls) == 2 and m.store.get(("/merge", None, True)).body == "built-2"


def test_emptied_agents_render_direct_not_old_body():
    proc = FakeProc()
    m = _mgr(proc, gen=(1, 5.0), ready=lambda key, ctx: ctx.get("agents") is not None)
    key = ("/issues/7", None, True)
    m.get(key, {"agents": {}}, "S1", (1, 5.0))
    out = m.get(key, {"agents": None}, "S1", None)                # invalidate_agents 뒤 — 세션 목록을 기다려 새로 그린다
    assert out == (200, "direct")


def test_non_200_and_failed_builds_are_not_stored():
    proc = FakeProc(reply=lambda obj, n: {"ok": True, "code": 404, "body": "없음", "fp": "f", "stale": [], "fresh": {}})
    m = _mgr(proc)
    assert _get(m) == (404, "없음") and len(m.store) == 0
    proc.reply = lambda obj, n: {"ok": False, "error": "캐시 없음: x", "miss": "x", "fp": "f"}
    assert _get(m) == (200, "direct") and len(m.store) == 0
    assert m.stats()["miss"] == 1


# ── 낡은 캐시 ─────────────────────────────────────────────────────────────────────────────────────

def test_stale_names_kick_refresh_and_rebuild_after():
    proc = FakeProc(reply=lambda obj, n: {"ok": True, "code": 200, "body": f"b{n}", "fp": "f",
                                          "stale": ["sl-list-0"] if n == 1 else [], "fresh": {"sl-list-0": 10}})
    kicked, busy = [], {"v": True}
    clock = Clock()
    m = _mgr(proc, clock, kick=lambda names: kicked.append(list(names)) or [], busy=lambda names: busy["v"])
    assert _get(m) == (200, "b1")
    assert kicked == [["sl-list-0"]]                                # 지금 라우트처럼 갱신을 건다
    m.tick(wait=False)
    assert len(proc.calls) == 1                                     # 갱신 중 — 기다린다
    busy["v"] = False
    clock.t += 1
    m.tick(wait=False)
    assert len(proc.calls) == 2 and m.store.get(("/issues", None, True)).body == "b2"
    assert _get(m) == (200, "b2") and kicked == [["sl-list-0"]]    # 새 것은 신선 — 다시 걸지 않는다
    clock.t += 10                                                   # 읽은 캐시 신선 기한(10초)이 지났다
    assert _get(m) == (200, "b2") and kicked[-1] == ["sl-list-0"] and len(kicked) == 2


@pytest.mark.parametrize("nav, late", [(True, True), (False, False)])
def test_a_slow_refresh_holds_the_old_page_only_for_a_visit(nav, late):
    """읽은 캐시의 갱신이 느린 동안 쪽 이동은 앞서 지은 판을 받고, 화면이 스스로 다시 받는 것은 바로 새 판이다."""
    proc = FakeProc(reply=lambda obj, n: {"ok": True, "code": 200, "body": f"b{n}", "fp": "f", "stale": [], "fresh": {"slow": 10}})
    clock = Clock()
    m = _mgr(proc, clock, state=_st(), first=lambda: 60.0, kick=lambda names: [], busy=lambda names: True)

    def ask():
        return m.get(("/merge", None, True), {"ctx": 1}, *m.box.st, nav=nav)[1]
    assert ask() == "b1"
    clock.t += 11
    m.box.st = (_st(dv=(1, 2)), "-")                                # DB 만 바뀌었다 — 신선도 번호는 그대로다
    for _ in range(15):
        got = ask()
        m.tick(wait=False)
        clock.t += 1
    assert (got == "b1") is late


def test_background_build_does_not_kick():
    proc = FakeProc(reply=lambda obj, n: {"ok": True, "code": 200, "body": "b", "fp": "f", "stale": ["x"], "fresh": {}})
    kicked = []
    m = _mgr(proc, kick=lambda names: kicked.append(names) or [])
    _get(m, human=False)
    assert kicked == []


def test_unknown_fetcher_warms_once():
    proc = FakeProc(reply=lambda obj, n: {"ok": True, "code": 200, "body": "b", "fp": "f", "stale": ["x"], "fresh": {}})
    warmed = []
    clock = Clock()
    m = _mgr(proc, clock, kick=lambda names: list(names), warm=lambda key, done: (warmed.append(key), done()))
    _get(m)
    _get(m)
    assert warmed == [("/issues", None, True)]                      # 60초에 한 번
    assert ("/issues", None, True) in m._q
    clock.t += 61
    m._q.clear()
    _get(m)
    assert len(warmed) == 2


def test_cache_kick_uses_remembered_fetcher(tmp_path):
    calls = []

    def fetch():
        calls.append(1)
        return [len(calls)]
    name = f"pb-kick-{time.monotonic_ns()}"
    assert cache.kick(name) is False                                # 모르는 이름
    cache.cached(name, fetch, ttl=5)
    assert calls == [1]
    assert cache.kick(name) is True and calls == [1]                # 신선하면 걸지 않는다
    old = time.time() - 60
    os.utime(os.path.join(cache.CACHE_DIR, f"{name}.json"), (old, old))
    assert cache.kick(name) is True
    for _ in range(100):
        if len(calls) == 2 and not cache.refreshing([name]):
            break
        time.sleep(0.02)
    assert calls == [1, 1] and cache.load(name, ttl=5)[0] == [2]


def test_cache_epoch_moves_on_invalidate():
    e0 = cache.epoch()
    cache.invalidate("pb-epoch-a", "pb-epoch-b")
    assert cache.epoch() == e0 + 2


# ── 다시 짓기 ─────────────────────────────────────────────────────────────────────────────────────

def test_change_coalesces_and_rebuilds_recent_keys_only_when_human():
    proc = FakeProc()
    clock = Clock()
    m = _mgr(proc, clock)
    m.on_change((1, 2))
    clock.t += 1
    m.tick(wait=False)
    assert proc.calls == [] and m.stats()["waves_idle"] == 1        # 사람이 연 적 없다 — 짓지 않는다
    m.get(("/now/cards", None, True), {"ctx": 1}, *m.box.st, nav=False)
    m.on_change((1, 2))
    clock.t += 1
    m.tick(wait=False)
    assert proc.calls[1:] == [] and m.stats()["waves_idle"] == 2    # 열어 둔 탭의 조각 받기만 — 사람이 연 것이 아니다
    _get(m, ("/issues", None, True))
    _get(m, ("/merge", None, True), human=False)                    # 토큰 머리 요청은 「사람」이 아니다
    m.box.st = ("S2", "-")
    m.on_change((1, 3))
    m.on_change((1, 4))
    clock.t += 0.5
    m.tick(wait=False)
    assert len(proc.calls) == 3                                     # 1초 묶음 전
    clock.t += 0.6
    for _ in range(3):
        m.tick(wait=False)
    assert sorted(c["key"][0] for c in proc.calls[3:]) == ["/issues", "/now/cards"]   # 조각도 요청된 열쇠라 짓는다
    clock.t += prebuild.RECENT_S
    m.on_change((1, 5))
    clock.t += 1
    m.tick(wait=False)
    assert len(proc.calls) == 5                                     # 10분이 지났다


def test_targets_detail_selection():
    """덧붙이기를 켠 꼴(`detail_cap` > 0) — 기본은 끈다(`test_default_targets_only_recently_requested_keys`)."""
    clock = Clock()
    m = _mgr(FakeProc(), clock, detail_cap=12, kind=lambda k: "detail" if k[0].startswith("/issues/") else "x",
             extra=lambda: [7, 8, 1], detail_key=lambda iid, like: (f"/issues/{iid}", like[1] if like else None, True))
    for i in range(1, 8):                                           # 상세 1..7 을 차례로 열었다(아주 오래전)
        _get(m, (f"/issues/{i}", None, True))
        clock.t += 1
    clock.t += prebuild.RECENT_S
    _get(m, ("/issues/20", None, True))
    _get(m, ("/", None, True))
    got = m.targets(clock())
    assert got[0] == ("/", None, True)
    details = [k[0] for k in got[1:]]
    # 최근 연 것 → 최근 본 다섯(20 포함, 나이 무관) → 손댈 이슈(7·1 은 이미 있거나 넣는다)
    assert details == ["/issues/20", "/issues/7", "/issues/6", "/issues/5", "/issues/4", "/issues/8", "/issues/1"]
    m.detail_cap = 3
    assert [k[0] for k in m.targets(clock())[1:]] == ["/issues/20", "/issues/7", "/issues/6"]
    m.detail_cap = 0
    assert [k[0] for k in m.targets(clock())[1:]] == ["/issues/20"]


# ── 짓기 프로세스 ─────────────────────────────────────────────────────────────────────────────────

def test_proc_round_trip_and_stats():
    p = _proc("ok")
    try:
        assert p.start() and p.ready()
        r = p.call({"key": ["/issues", None, True], "ctx": {}})
        assert r["body"] == "built:/issues:1" and p.stats["spawns"] == 1
        assert p.stats["rss"] and p.cpu_s() >= 0.0
    finally:
        p.close()


def test_timeout_kills_and_request_renders_direct():
    p = _proc("hang", timeout=0.3)
    try:
        assert p.start()
        m = _mgr(p, gate_wait=0.1)
        t0 = time.monotonic()
        assert _get(m) == (200, "direct")
        assert time.monotonic() - t0 < 3
        assert p.stats["timeouts"] == 1 and not p.ready() and p.p is None
        assert not p.due() and p.due(time.monotonic() + 1.01)       # 쉬었다 다시 띄운다
        p._next_at = 0.0
        assert p.start() and p.stats["spawns"] == 2
    finally:
        p.close()


def test_death_backs_off_then_respawns():
    p = _proc("die")
    try:
        assert p.start()
        assert p.call({"key": ["/", None, True], "ctx": {}}) is None
        assert p.stats["deaths"] == 1 and not p.ready() and not p.due()
        p._next_at = 0.0
        assert p.start() and p.ready()
    finally:
        p.close()


def test_rss_over_limit_respawns_without_backoff():
    p = _proc("ok", rss=lambda pid: 300 << 20)
    try:
        assert p.start()
        assert p.call({"key": ["/", None, True], "ctx": {}})["ok"]
        assert p.stats["rss_restarts"] == 1 and not p.ready() and p.due()
    finally:
        p.close()


def test_fingerprint_mismatch_disables():
    p = _proc("ok", fp="다른 판", expect="이 판")
    m = _mgr(p)
    try:
        m.store.put(("/issues", None, True), _entry(state="S1"))
        m.tick(wait=False)
        assert p.disabled and m.off and len(m.store) == 0 and p.p is None
        assert _get(m) == (200, "direct")
        assert not p.due()                                          # 끈 뒤로는 다시 띄우지 않는다
    finally:
        p.close()


def test_console_fingerprint_matches_worker_module():
    assert console.prebuild_manager(spawn=lambda: None).proc.fp == prebuild_worker.fingerprint()


# ── 끄는 스위치 ───────────────────────────────────────────────────────────────────────────────────

def test_switch(monkeypatch):
    assert config.prebuild_on({}) is True
    assert config.prebuild_on({"WATCHDOG_PREBUILD": "0"}) is False
    monkeypatch.setattr(config.sitecfg, "get", lambda dotted, default=None: False if dotted == "console.prebuild" else None)
    assert config.prebuild_on({}) is False
    monkeypatch.setattr(config.sitecfg, "get", lambda dotted, default=None: "no" if dotted == "console.prebuild" else None)
    with pytest.raises(config.sitecfg.SiteError):
        config.prebuild_on({})


def test_start_off_spawns_nothing(monkeypatch):
    monkeypatch.setenv("WATCHDOG_PREBUILD", "0")
    monkeypatch.setattr(console, "_PREBUILD", None)
    monkeypatch.setattr(console, "prebuild_manager", lambda *a, **k: pytest.fail("끈 스위치인데 관리자를 지었다"))
    assert _REAL_PREBUILD_START() is None and console._PREBUILD is None


def test_start_on_hooks_watcher_and_starts_thread(monkeypatch):
    monkeypatch.delenv("WATCHDOG_PREBUILD", raising=False)
    monkeypatch.setattr(console, "_PREBUILD", None)
    monkeypatch.setattr(changes, "_ON", [])
    started = []
    m = _mgr(FakeProc())
    m.start = lambda: started.append(1)
    monkeypatch.setattr(console, "prebuild_manager", lambda *a, **k: m)
    assert _REAL_PREBUILD_START() is m and console._PREBUILD is m and started == [1]
    assert changes._ON == [m.on_change]


def test_console_main_starts_prebuild(monkeypatch, _no_console_threads):
    from test_indexer import _run_main
    _run_main(monkeypatch)
    assert "prebuild" in _no_console_threads
    assert _no_console_threads.index("prebuild") > _no_console_threads.index("fresh-watcher")


def test_changes_snap_gives_no_dv_when_poll_fails(tmp_path, monkeypatch):
    w = changes.Watcher(tracker.DB_PATH)
    tracker.connect().close()
    _st, key = w.snap()
    assert key is not None
    monkeypatch.setattr(w, "_poll", lambda: (_ for _ in ()).throw(OSError("잠김")))
    assert w.snap()[1] is None                                      # 앞 회차 값을 「같은 DB」로 내지 않는다


# ── 라우트 ────────────────────────────────────────────────────────────────────────────────────────

class InProcWorker(FakeProc):
    """라우트 시험용 — 짓기 프로세스 대신 같은 프로세스의 `render_target` 으로 짓는다(ctx 는 JSON 을 한 번 오간다)."""

    def __init__(self):
        super().__init__(reply=self._render)

    @staticmethod
    def _render(obj, n):
        key = tuple(obj["key"])
        code, body = console.render_target(key, json.loads(json.dumps(obj["ctx"])))
        return {"ok": True, "code": code, "body": body, "fp": "f", "stale": [], "fresh": {}}


@pytest.fixture
def live(monkeypatch):
    """이슈 하나, 데운 세션 캐시, 진짜 감시기(DB 번호), 짓기 = 같은 프로세스 그리기."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "미리 짓기 이슈", body="본문", state="doing", prio="high", size="M")
    finally:
        conn.close()
    w = changes.Watcher(tracker.DB_PATH)
    w.poll()
    monkeypatch.setattr(changes, "_W", w)
    saved = dict(console._agents_cache)
    console._agents_cache.update(rows={ROW["id"]: ROW}, at=time.time(), err=None)
    proc = InProcWorker()
    mgr = console.prebuild_manager(proc=proc)
    mgr.kick = lambda names: []
    monkeypatch.setattr(console, "_PREBUILD", mgr)
    try:
        with LiveConsole() as lc:
            yield lc, iid, mgr, proc
    finally:
        console._agents_cache.clear()
        console._agents_cache.update(saved)


def _fetch(lc, path, headers=None, method="GET"):
    host, port = lc.base.split("//")[1].split(":")
    c = http.client.HTTPConnection(host, int(port), timeout=60)
    try:
        c.request(method, path, headers=dict(headers or {}))
        r = c.getresponse()
        body = r.read()
        keep = ("Cache-Control", "Vary", "Content-Type", "Content-Encoding")
        return r.status, {k: r.getheader(k) for k in keep}, body
    finally:
        c.close()


NAV = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}


def test_stored_body_keeps_header_rule(live):
    lc, iid, mgr, proc = live
    nav = {**NAV, "Cookie": "wd_stage=0"}                          # 단계 부트(기본 켬, 이슈 #20200 판 3) 한 줄은 빼고 견준다
    for path in ("/issues", f"/issues/{iid}", "/merge"):
        n0 = len(proc.calls)
        a = _fetch(lc, path, nav)
        assert len(proc.calls) == n0 + 1, path                     # 처음은 짓는다
        # 상세의 첫 사람 열람은 열람 기록을 쓴다(작업 1, 앞 기록 없음) — 그 커밋으로 DB 번호가 바뀐다. 쪽 이동은 지어 둔 판을 먼저 받고(이슈
        # #20669), 화면이 스스로 받는 것(cors)은 한 번 더 짓는다
        a2 = _fetch(lc, path, nav)
        k = _fetch(lc, path, {"Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"})
        n1 = len(proc.calls)
        b = _fetch(lc, path, nav)
        assert len(proc.calls) == n1, path                         # 지어 둔 것을 냈다
        # 글은 같은 판끼리만 견준다 — 따로 지은 두 판은 「N분 전」 같은 글이 그사이 넘어갈 수 있다
        assert a == a2 and a[:2] == b[:2] and k[2] == b[2], path
        assert a[1]["Cache-Control"] == console.relayproto.NAV_CACHE and a[1]["Vary"] == console.relayproto.NAV_VARY
        c = _fetch(lc, path, {"Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty"})
        assert c[1]["Cache-Control"] == "no-store" and c[2] == b[2], path
        assert len(proc.calls) == n1, path
    # 상세의 열람 기록 커밋은 그 이슈의 것이 아니라 지어 둔 판이 그대로 나간다(먼저 내기, 이슈 #20669)
    assert mgr.stats()["serve"] + mgr.stats()["serve_rebuild"] >= 8 and mgr.stats()["first"] >= 1


def test_slot_has_its_own_stored_body(live):
    """칸과 보통 화면은 저장소에 따로 선다 — 서로의 본문을 내지 않고, 사람이 누른 뒤에는 둘 다 새로 짓는다(이슈 #20088·#20669)."""
    lc, _iid, mgr, proc = live
    slot_nav = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "iframe"}
    plain, slot = _fetch(lc, "/issues", NAV), _fetch(lc, "/issues?wdslot=1", slot_nav)
    n = len(proc.calls)
    assert b'<body class="slot"' in slot[2] and b'<body class="slot"' not in plain[2]
    assert _fetch(lc, "/issues?wdslot=1", slot_nav) == slot and _fetch(lc, "/issues", NAV) == plain and len(proc.calls) == n
    assert set(mgr.store.keys()) == {("/issues", None, True, None), ("/issues", None, "slot", None)}
    conn = tracker.connect()
    try:
        tracker.create(conn, "새로 선 이슈", state="doing", prio="high", size="M")
    finally:
        conn.close()
    mgr.press_begin()
    mgr.press_end()
    assert "새로 선 이슈" in _fetch(lc, "/issues?wdslot=1", slot_nav)[2].decode()
    assert "새로 선 이슈" in _fetch(lc, "/issues", NAV)[2].decode()


def test_own_commit_is_never_served_old_on_detail(live):
    """그 이슈의 것이 바뀐 커밋 → 다음 상세 GET 은 지어 둔 옛 본문을 안 낸다(누가 썼든). 목록은 옛 판을 한 번 먼저 내고 고친다."""
    lc, iid, mgr, proc = live
    path = f"/issues/{iid}"
    _fetch(lc, path, NAV)                                           # 첫 열람은 열람 기록을 쓴다 — 그 뒤 본문이 지어 둔 것
    first = _fetch(lc, path, NAV)[2].decode()
    n = len(proc.calls)
    assert "미리 짓기 이슈" in first and _fetch(lc, path, NAV)[2].decode() == first and len(proc.calls) == n
    conn = tracker.connect()
    try:
        conn.execute("UPDATE issue SET title='바뀐 제목' WHERE id=?", (iid,))
        conn.commit()
    finally:
        conn.close()
    after = _fetch(lc, path, NAV)[2].decode()
    assert "바뀐 제목" in after and "미리 짓기 이슈" not in after


def test_cache_invalidate_alone_drops_stored(live):
    lc, iid, mgr, proc = live
    _fetch(lc, "/issues", NAV)
    n = len(proc.calls)
    cache.invalidate("sl-list-0")                                   # DB 를 안 쓰는 쓰기(세션 끄기 뒤 목록 캐시 지우기)
    _fetch(lc, "/issues", NAV)
    assert len(proc.calls) == n + 1


def test_query_and_post_bypass_store(live):
    lc, iid, mgr, proc = live
    _fetch(lc, "/issues?q=x", NAV)
    _fetch(lc, f"/issues/{iid}?edit=1", NAV)
    assert proc.calls == [] and len(mgr.store) == 0
    got = []
    mgr.get = lambda *a, **k: got.append(a) or (200, "")
    fake = types.SimpleNamespace(command="POST", headers={}, _target_key=lambda p: (p, None, True, None))
    code, body = console.Handler._target_body(fake, console.urllib.parse.urlparse("/issues"), {})
    assert got == [] and code == 200 and "미리 짓기 이슈" in body


def test_disabled_route_is_direct_render(live, monkeypatch):
    lc, iid, mgr, proc = live
    monkeypatch.setattr(console, "_PREBUILD", None)
    _fetch(lc, "/issues", NAV)
    assert proc.calls == []


# ── 진짜 짓기 프로세스 ─────────────────────────────────────────────────────────────────────────────

def test_real_worker_through_manager(tmp_path, monkeypatch):
    """`_BOOT`(시험 격리를 덮은 진짜 고리)로 띄운 짓기 프로세스를 관리자로 불러, 지은 본문이 콘솔 직접 그리기와 같은 바이트다.
    `/issues` 는 세션 목록 캐시를 읽으니 `fresh` 에 그 이름이 실린다."""
    import test_prebuild_worker as tw
    monkeypatch.setattr(changes, "_W", None)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    for name in ("_MINE", "_HOME", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(console.ui, name, getattr(console.ui, name))
    console.ui.set_mine(console.ui._MINE)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "진짜 짓기", body="본문", state="doing", prio="high", size="M")
    finally:
        conn.close()
    tw._warm_routes(iid)
    env = dict(os.environ, WATCHDOG_TRACKER_DB=tracker.DB_PATH, WATCHDOG_CACHE_DIR=cache.CACHE_DIR, PB_REPO=tw.REPO,
               PB_PATCH=json.dumps(tw._patch_values()),
               PB_MERGE_REPOS=json.dumps(dict(config.MERGE_REPOS)))
    err = open(tmp_path / "worker.err", "wb")

    def spawn():
        return subprocess.Popen([sys.executable, "-c", tw._BOOT], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=err, cwd=str(tmp_path), env=env)
    proc = prebuild.Proc(spawn, prebuild_worker.fingerprint(), log=lambda m: None)
    try:
        assert proc.start(), (tmp_path / "worker.err").read_text()
        key = ("/issues", None, True, None)
        for _ in range(3):
            ctx = console.target_ctx(key)
            a = console.render_target(key, ctx)
            reply = proc.call({"key": list(key), "ctx": ctx})
            if console.render_target(key, ctx) == a:
                break
        assert reply["ok"], reply.get("error")
        assert (reply["code"], reply["body"]) == a
        assert "sl-list-0" in reply["fresh"]
        assert proc.stats["rss"] < prebuild.RSS_LIMIT
    finally:
        proc.close()
        err.close()


# ── 리뷰 반영(판 3 머지 전 리뷰) ───────────────────────────────────────────────────────────────────

def _detail_served(lc, iid, proc):
    """상세를 지어 둔 것이 나오는 데까지 — 첫 열람은 열람 기록을 써 한 번 더 짓는다. 돌려주는 값은 그때 짓기 수."""
    path = f"/issues/{iid}"
    _fetch(lc, path, NAV)
    _fetch(lc, path, NAV)
    n = len(proc.calls)
    _fetch(lc, path, NAV)
    assert len(proc.calls) == n                                     # 지어 둔 것을 냈다
    return n


def test_agents_invalidate_rebuilds_detail_not_old_body(live, monkeypatch):
    """세션 깨우기·끄기 뒤(`invalidate_agents`, DB 는 그대로) 상세 라우트는 `_agents_shown` 이 비운 캐시를 다시 채운 뒤 열쇠를
    본다 — 세대가 바뀐 세션 목록이면 옛 본문을 내지 않고 짓는다. 캐시 시각만 바뀐(10초 갱신) 것은 그대로 낸다."""
    lc, iid, mgr, proc = live
    monkeypatch.setattr(console.dispatch, "agents", lambda *a, **k: [dict(ROW, state="idle")])
    path = f"/issues/{iid}"
    n = _detail_served(lc, iid, proc)
    mgr._q.clear()                                                  # 열람 기록 커밋 뒤 먼저 낸 판의 다시 짓기는 빼고 본다
    console.invalidate_agents()
    _fetch(lc, path, NAV)
    assert len(proc.calls) == n + 1                                 # 세대가 바뀌었다 — 짓는다(옛 본문을 내고 뒤에서 짓지 않는다)
    assert path not in [k[0] for k in mgr._q]
    # 반대쪽 — 세대는 같고 캐시 시각만 새로 받았다: 지어 둔 것을 내고 뒤에서 다시 짓는다
    with console._agents_lock:
        console._agents_cache["at"] = time.time() + 0.5
    _fetch(lc, path, NAV)
    assert len(proc.calls) == n + 1
    assert path in [k[0] for k in mgr._q]


def test_unread_agents_page_is_not_kept(live, monkeypatch):
    """세션 목록을 못 읽고 그린 상세는 저장소에 두지 않는다(이슈 #20506) — 두면 목록이 살아난 뒤 그 화면의 「다시 읽기」 첫 누름이
    옛 실패 화면을 한 번 더 받는다(「내고 다시 짓기」). 살아난 뒤에는 지금처럼 짓고 둔다."""
    lc, iid, mgr, proc = live
    path, said = f"/issues/{iid}", "세션 상태를 못 물어봤다"
    err = ["세션 목록이 답하지 않는다"]
    monkeypatch.setattr(console, "_agents_shown", lambda: (None, err[0]) if err else ({ROW["id"]: ROW}, ""))
    for _ in range(3):                                              # 첫 열람은 열람 기록을 써 한 번 더 바뀐다
        body = _fetch(lc, path, NAV)[2].decode()
        assert said in body and 'data-keep-label="next"' in body
    err.clear()
    assert said not in _fetch(lc, path, NAV)[2].decode()            # 첫 누름에 풀린다
    n = len(proc.calls)
    _fetch(lc, path, NAV)
    assert len(proc.calls) == n                                     # 읽은 화면은 그대로 둔다


def test_flights_do_not_join_other_agents_gen():
    """세션 목록 세대는 저장소 번호(state)에 든다 — 겹침도 세대가 다른 짓기에 붙지 않는다."""
    ctx = {"dv": [1, 2], "token": "t", "shell": {}, "stamp": [1, 0], "agents": {"rows": {}, "gen": 1, "at": 5.0}}
    a = console._pb_state(ctx, 0, ("/issues/7", None, True))
    b = console._pb_state(dict(ctx, agents=dict(ctx["agents"], gen=2)), 0, ("/issues/7", None, True))
    c = console._pb_state(dict(ctx, agents=dict(ctx["agents"], at=9.0)), 0, ("/issues/7", None, True))
    assert a != b and a == c
    # 세션 목록을 안 읽는 화면은 세대가 번호에 들지 않는다
    assert (console._pb_state(ctx, 0, ("/issues", None, True))
            == console._pb_state(dict(ctx, agents=dict(ctx["agents"], gen=2)), 0, ("/issues", None, True)))


def test_stamp_bump_without_db_write_serves_once_then_builds(live):
    """권한 요청 만료처럼 DB 를 안 쓰고 번호(seq)만 오르면 지어 둔 본문의 `data-fresh-seq` 가 뒤진다. 한 번은 먼저 내고, 같은 번호에서 다시 온
    요청에는 짓는다 — 그대로 또 내면 긴 대기가 곧바로 돌아와 새로고침이 같은 옛 본문을 받는 고리가 된다(이슈 #20669 규칙 5)."""
    lc, iid, mgr, proc = live
    old = _fetch(lc, "/issues", NAV)[2]
    n = len(proc.calls)
    changes._W._push({"perms"}, set())
    seq = changes._W.seq
    assert _fetch(lc, "/issues", NAV)[2] == old and len(proc.calls) == n
    body = _fetch(lc, "/issues", NAV)[2].decode()
    assert len(proc.calls) == n + 1
    assert f'data-fresh-seq="{seq}"' in body


def test_tick_does_not_spin_while_worker_not_ready():
    """짓기 프로세스가 아직 안 떴으면 줄의 기한을 기다리지 않는다(못 꺼내는 줄 때문에 0.01초마다 깨지 않게)."""
    clock = Clock()
    m = _mgr(FakeProc(ready=False), clock)
    m.enqueue(("/issues", None, True))
    waits = []

    def wait(timeout=None):
        waits.append(timeout)
        clock.t += timeout
        return False
    m._cv.wait = wait
    while clock.t < 1001.0:
        m.tick()
    assert len(waits) < 10 and min(waits) >= 0.5
    # 다시 띄울 때(`_next_at`)가 멀면 그때까지 잔다
    p = _proc("ok")
    p._next_at = time.monotonic() + 3.0
    m2 = _mgr(p, clock)
    m2.enqueue(("/issues", None, True))
    waits.clear()
    m2._cv.wait = wait
    m2.tick()
    assert waits and waits[0] > 2.0
    # 반대쪽 — 짓기 프로세스가 떴으면 줄 기한대로 깨어 꺼낸다
    proc = FakeProc()
    m3 = _mgr(proc, clock)
    m3.enqueue(("/issues", None, True))
    m3._q[("/issues", None, True)][0] = clock.t + 0.2
    waits.clear()
    m3._cv.wait = wait
    m3.tick()
    assert waits and waits[0] == pytest.approx(0.2)
    m3.tick()
    assert len(proc.calls) == 1


def test_default_targets_only_recently_requested_keys():
    """기본은 최근 10분 안에 요청된 열쇠만 다시 짓는다 — 오래전 본 상세·손댈 이슈를 덧붙이지 않는다(계획의 CPU 예산)."""
    assert prebuild.DETAIL_CAP == 0
    clock = Clock()
    extra = []
    m = prebuild.Manager(FakeProc(), snapshot=lambda key: ({}, "S", "-"), direct=lambda key, ctx: (200, "d"),
                         ready=lambda key, ctx: True, clock=clock, log=lambda m: None,
                         kind=lambda k: "detail" if k[0].startswith("/issues/") else "x",
                         extra=lambda: extra.append(1) or [9],
                         detail_key=lambda iid, like: (f"/issues/{iid}", None, True))
    m.get(("/issues/1", None, True), {}, "S", "-")
    clock.t += prebuild.RECENT_S
    m.get(("/issues/2", None, True), {}, "S", "-")
    assert [k[0] for k in m.targets(clock())] == ["/issues/2"] and extra == []


def test_rss_restarts_back_off_then_disable():
    """짓기마다 RSS 를 넘는 프로세스 — 첫 번은 바로 다시 띄우고, 잇달아 넘으면 쉬었다 띄우고, `RSS_RESTART_MAX` 번째에 끈다."""
    p = _proc("ok", rss=lambda pid: 300 << 20)
    try:
        assert p.start()
        assert p.call({"key": ["/", None, True], "ctx": {}})["ok"]
        assert p.due()                                              # 첫 번은 바로
        for i in range(2, prebuild.RSS_RESTART_MAX + 1):
            assert p.start(), i
            p.call({"key": ["/", None, True], "ctx": {}})
            if p.disabled:
                break
            assert not p.due() and p.due(time.monotonic() + 2.0 ** (i - 2) + 0.01), i
            p._next_at = 0.0
        assert p.disabled and "RSS" in p.disabled and not p.due()
        m = _mgr(p)
        m.store.put(("/issues", None, True), _entry(state="S1"))
        m.tick(wait=False)
        assert m.off and len(m.store) == 0                          # 관리 스레드도 꺼짐을 받아 저장소를 비운다
    finally:
        p.close()
    # 반대쪽 — 상한 안의 짓기가 끼면 잇단 수가 풀린다
    big = {"v": True}
    p = _proc("ok", rss=lambda pid: (300 << 20) if big["v"] else (10 << 20))
    try:
        for _ in range(prebuild.RSS_RESTART_MAX + 2):
            assert p.start()
            big["v"] = True
            p.call({"key": ["/", None, True], "ctx": {}})
            assert p.due()
            assert p.start()
            big["v"] = False
            p.call({"key": ["/", None, True], "ctx": {}})
        assert not p.disabled
    finally:
        p.close()


def test_failed_key_skips_worker_for_a_while():
    """`ok: false`(miss 아님)로 늘 실패하는 열쇠는 한동안 짓기 프로세스에 보내지 않고 바로 직접 그린다."""
    proc = FakeProc(reply=lambda obj, n: {"ok": False, "error": "넘어짐", "fp": "f"})
    clock = Clock()
    m = _mgr(proc, clock)
    assert _get(m) == (200, "direct") and len(proc.calls) == 1
    assert _get(m) == (200, "direct") and len(proc.calls) == 1      # 기억 — 다시 보내지 않는다
    m.enqueue(("/issues", None, True))
    m.tick(wait=False)
    assert len(proc.calls) == 1                                     # 뒤에서도 안 짓는다
    clock.t += prebuild.FAIL_SKIP_S
    proc.reply = lambda obj, n: {"ok": True, "code": 200, "body": "다시", "fp": "f", "stale": [], "fresh": {}}
    assert _get(m) == (200, "다시") and len(proc.calls) == 2
    # 반대쪽 — miss(캐시 없음)는 기억하지 않는다(콘솔이 직접 그리며 모으면 다음엔 짓는다)
    proc.reply = lambda obj, n: {"ok": False, "error": "캐시 없음", "miss": "x", "fp": "f"}
    m.box.st = ("S2", "-")
    _get(m)
    proc.reply = lambda obj, n: {"ok": True, "code": 200, "body": "셋", "fp": "f", "stale": [], "fresh": {}}
    assert _get(m) == (200, "셋")


def test_request_joining_background_flight_waits_only_gate_wait():
    """뒤에서 다시 짓기(낮은 차례)가 차례를 기다리는 중에 요청이 같은 번호로 붙으면 그 짓기를 끝없이 기다리지 않는다 —
    자기 차례 한도(`gate_wait`)만 기다리고 직접 그린다."""
    proc = FakeProc()
    proc.timeout = 5.0                                              # 붙은 짓기를 「짓기 기한 + 차례 한도」까지 기다리면 5초가 넘는다
    m = _mgr(proc, gate_wait=0.2)
    key = ("/issues", None, True)
    assert m.gate.acquire(False)                                  # 다른 짓기가 차례를 쥐고 있다
    bg = threading.Thread(target=lambda: m._rebuild(key, set(), m.clock()), daemon=True)
    bg.start()
    time.sleep(0.1)
    try:
        t0 = time.monotonic()
        assert _get(m, key) == (200, "direct")
        assert time.monotonic() - t0 < 1.0
    finally:
        m.gate.release()
        bg.join(5)
    # 반대쪽 — 같은 번호의 요청 짓기(높은 차례)에 붙으면 끝까지 기다려 받는다
    proc2 = FakeProc(delay=0.5)
    m2 = _mgr(proc2, gate_wait=0.2)
    out = []
    ths = [threading.Thread(target=lambda: out.append(_get(m2, key))) for _ in range(3)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(5)
    assert out == [(200, "built-1")] * 3 and len(proc2.calls) == 1


def test_worker_gets_console_paths_in_env(monkeypatch):
    """짓기 프로세스는 콘솔이 프로세스 안에서 바꾼 캐시 자리·DB 자리·게이트 로그 자리를 환경으로 받는다(시험·사본 콘솔이
    `cache.CACHE_DIR`·`gatelog.DIR` 을 import 뒤에 바꾼다 — 안 넘기면 없는 캐시 자리를 읽어 늘 miss 이고, 게이트 로그는
    라이브 자리를 봐 링크가 빠진다, 이슈 #20120)."""
    got = {}

    def fake_spawner(argv, *, cwd=None, env=None):
        got.update(env=env)
        return lambda: None
    monkeypatch.setattr(prebuild, "spawner", fake_spawner)
    monkeypatch.setattr(cache, "CACHE_DIR", "/tmp/pb-cache-x")
    monkeypatch.setattr(tracker, "DB_PATH", "/tmp/pb-db-x.db")
    monkeypatch.setattr(gatelog, "DIR", "/tmp/pb-gate-x")
    console.prebuild_manager()
    assert got["env"]["WATCHDOG_CACHE_DIR"] == "/tmp/pb-cache-x"
    assert got["env"]["WATCHDOG_TRACKER_DB"] == "/tmp/pb-db-x.db"
    assert got["env"]["WATCHDOG_GATE_LOG_DIR"] == "/tmp/pb-gate-x"
    assert got["env"].get("PATH") == os.environ.get("PATH")


# ── 보는 저장소(이슈 #20179 판 4 작업 4) ───────────────────────────────────────────────────────────────

def _add_repo(key):
    import repos
    conn = tracker.connect()
    try:
        repos.add(conn, key, github=f"own/{key}", base="main")
    finally:
        conn.close()


def test_scope_has_its_own_stored_body(live, monkeypatch):
    """열쇠의 넷째 칸은 기기가 기억한 범위다 — 범위가 다른 두 요청은 저장소에 따로 서고 서로의 본문을 내지 않는다.
    그리는 동안 `ui.scope()` 가 그 열쇠의 범위라, 짓기 프로세스도 범위에 맞춘 화면을 그린다."""
    import scope
    import ui
    lc, _iid, mgr, proc = live
    _add_repo("aa")
    seen = []
    draw = console._draw_target

    def probe(kind, path, ctx, q):
        seen.append(ui.scope())
        return draw(kind, path, ctx, q)
    monkeypatch.setattr(console, "_draw_target", probe)
    aa = {**NAV, "Cookie": f"{scope.cookie_name()}=aa"}
    plain, mine = _fetch(lc, "/issues", NAV), _fetch(lc, "/issues", aa)
    n = len(proc.calls)
    assert _fetch(lc, "/issues", aa) == mine and _fetch(lc, "/issues", NAV) == plain and len(proc.calls) == n
    assert set(mgr.store.keys()) == {("/issues", None, True, None), ("/issues", None, True, "aa")}
    assert set(seen) == {None, "aa"}


def test_repo_query_bypasses_store_and_stays_on_turn_view(live):
    """`?repo=` 는 그 화면만의 잠시 보기라 질의 붙은 주소처럼 직접 그린다 — 저장소를 안 거치고, 상태별로 빠지지 않고 차례별이다."""
    lc, _iid, mgr, proc = live
    _add_repo("aa")
    code, _h, body = _fetch(lc, "/issues?repo=aa", NAV)
    assert code == 200 and proc.calls == [] and len(mgr.store) == 0
    page = body.decode()
    assert 'data-pane="list"' in page and 'data-pane="ilist"' not in page


def test_detail_key_borrows_scope():
    """덧붙여 짓는 상세는 최근 상세 열쇠의 접두·꼴·범위를 빌린다 — 범위 밖 머리(판단 49)와 레일 고르개가 범위에 따라 다르다."""
    assert console._pb_detail_key(7, ("/issues/3", "/p", "slot", "aa")) == ("/issues/7", "/p", "slot", "aa")
    assert console._pb_detail_key(7, None) == ("/issues/7", None, True, None)


# ── 먼저 내기(이슈 #20669) ─────────────────────────────────────────────────────────────────────────

def _st(**kw):
    base = dict(dv=(1, 1), epoch=0, sig="s", stamp=("b", 1), gen=None, fails=(), own=None, first=True)
    return prebuild.State(**{**base, **kw})


@pytest.mark.parametrize("now, kw, first, press, want", [
    (1059.9, dict(dv=(1, 2)), 60.0, 0, "serve_rebuild"),                   # DB 번호만 다르다
    (1059.9, dict(dv=(1, 2), stamp=("b", 2)), 60.0, 0, "serve_rebuild"),   # 신선도 번호도
    (1060.0, dict(dv=(1, 2)), 60.0, 0, "build"),                           # 60초가 지났다
    (1010.0, dict(dv=(1, 2)), 10.0, 0, "build"),
    (999.0, dict(dv=(1, 2)), 60.0, 0, "build"),                            # 시계 역행
    (1001.0, dict(dv=(1, 2)), 0.0, 0, "build"),                            # 끔
    (1001.0, dict(dv=(1, 2)), 60.0, 1, "build"),                           # 그새 사람이 눌렀다
    (1001.0, dict(dv=(1, 2)), 60.0, None, "build"),                        # 누른 것을 처리하는 중
    (1001.0, dict(dv=(1, 2), epoch=1), 60.0, 0, "build"),                  # 캐시를 지웠다
    (1001.0, dict(dv=(1, 2), sig="t"), 60.0, 0, "build"),                  # 토큰·메뉴
    (1001.0, dict(dv=(1, 2), gen=2), 60.0, 0, "build"),                    # 세션을 띄우거나 껐다
    (1001.0, dict(dv=(1, 2), fails=("x",)), 60.0, 0, "build"),
    (1001.0, dict(dv=(1, 2), own="i"), 60.0, 0, "build"),                  # 그 이슈의 것이 바뀌었다
    (1001.0, dict(), 60.0, None, "serve"),                                 # 번호가 그대로면 누르는 중에도 낸다
])
def test_decide_first(now, kw, first, press, want):
    assert prebuild.decide(_entry(state=_st()), _st(**kw), "-", now, first=first, press=press) == want


def test_decide_first_needs_a_screen_that_allows_it():
    assert prebuild.decide(_entry(state=_st(first=False)), _st(first=False, dv=(1, 2)), "-", 1001.0, first=60.0, press=0) == "build"
    assert prebuild.decide(_entry(state="S"), "S2", "-", 1001.0, first=60.0, press=0) == "build"      # 번호 묶음이 아니다


def test_build_that_began_before_the_press_ended_is_not_served_first():
    """처리하는 사이에 짓기 시작한 판은 저장 전의 DB 를 읽었을 수 있다 — 처리가 끝난 뒤에 먼저 내지 않는다."""
    proc = FakeProc()
    m = _mgr(proc, state=_st(), first=lambda: 60.0)
    m.press_begin()
    assert _get(m) == (200, "built-1")
    m.press_end()
    m.box.st = (_st(dv=(1, 2)), "-")
    assert _get(m) == (200, "built-2")
    m.box.st = (_st(dv=(1, 3)), "-")
    assert _get(m) == (200, "built-2") and m.stats()["first"] == 1      # 누름이 끝난 뒤에 지은 판이다


def test_press_during_a_build_marks_that_build_old():
    """짓는 사이에 누름이 오고 끝났다 — 그 판은 누름의 쓰기를 못 봤을 수 있다."""
    proc = FakeProc()
    m = _mgr(proc, state=_st(), first=lambda: 60.0)
    plain = proc.reply

    def reply(obj, n):
        if n == 1:
            m.press_begin()
            m.press_end()
        return plain(obj, n)
    proc.reply = reply
    _get(m)
    m.box.st = (_st(dv=(1, 2)), "-")
    assert _get(m) == (200, "built-2")


def test_behind_stamp_is_served_once_per_number_across_threads():
    m = _mgr(FakeProc(), state=_st(), first=lambda: 60.0)
    _get(m)
    entry = m.store.get(("/issues", None, True))
    st2 = _st(dv=(1, 2), stamp=("b", 2))
    out, go = [], threading.Barrier(8)

    def one():
        go.wait(5)
        out.append(m._claim(entry, st2))
    ths = [threading.Thread(target=one) for _ in range(8)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(5)
    assert sorted(out) == [False] * 7 + [True]
    assert m._claim(entry, _st(dv=(1, 3), stamp=("b", 3)))              # 다음 번호에는 또 한 번


def test_only_page_moves_are_served_first():
    """머지 화면의 30초 갱신은 같은 주소를 fetch 로 받는다 — 먼저 내면 갱신마다 앞 갱신 때 지은 판을 받아 늘 한 박자 늦는다."""
    m = _mgr(FakeProc(), state=_st(), first=lambda: 60.0)
    _get(m)
    for n in (2, 3, 4):
        m.box.st = (_st(dv=(1, n)), "-")
        assert m.get(("/issues", None, True), {"ctx": 1}, *m.box.st, nav=False) == (200, f"built-{n}")
    m.box.st = (_st(dv=(1, 5)), "-")
    assert _get(m) == (200, "built-4") and m.stats()["first"] == 1      # 쪽 이동은 먼저 받는다


def test_long_press_keeps_the_old_wave_gap():
    """누름 하나가 오래 걸리는 동안(큰 파일 올리기)은 아무 판도 먼저 못 나간다 — 20초로 벌리지 않고 1초마다 짓는다. 끝나면 그 사이 지은
    판을 DB 가 그대로여도 다시 짓는다(다음 쓰기 뒤에 먼저 나갈 수 있게)."""
    clock, proc = Clock(), FakeProc()
    m = _mgr(proc, clock, state=_st(), first=lambda: 60.0)
    _get(m)
    m.press_begin()
    m.on_change()
    m.box.st = (_st(dv=(1, 2)), "-")
    m.tick(wait=False)
    clock.t += 1.1
    m.tick(wait=False)
    assert len(proc.calls) == 2
    m.press_end()
    clock.t += 1.1
    m.tick(wait=False)
    assert len(proc.calls) == 3
    m.box.st = (_st(dv=(1, 3)), "-")
    assert _get(m) == (200, "built-3") and m.stats()["first"] == 1


def test_wave_gap_follows_first_and_hurries_after_a_press():
    """먼저 내기 60초면 20초마다 다시 짓고, 끄면 1초다. 사람이 누르면 지어 둔 것이 모두 못 나가니 1초 뒤에 짓는다."""
    first, clock, proc = [60.0], Clock(), FakeProc()
    m = _mgr(proc, clock, state=_st(), first=lambda: first[0])
    _get(m)

    def wave(after, n):
        m.box.st = (_st(dv=(1, n)), "-")
        clock.t += after
        m.tick(wait=False)
        return len(proc.calls)
    m.on_change()
    assert wave(19.0, 2) == 1 and wave(1.0, 3) == 2
    m.on_change()
    m.press_begin()
    m.press_end()
    assert wave(0.9, 4) == 2 and wave(0.2, 5) == 3
    first[0] = 0.0
    m.on_change()
    assert wave(0.9, 6) == 3 and wave(0.2, 7) == 4


@pytest.mark.parametrize("path, headers, want", [
    ("/issues/7/state", {}, True),
    ("/issues/7/state", {"X-Watchdog-Token": "t"}, False),                                       # 명령행
    ("/issues/7/state", {"X-Watchdog-Token": "t", "Sec-Fetch-Site": "same-origin"}, True),       # 화면 스크립트가 토큰 머리로 보낸 것
    ("/api/pcs/run-update", {"X-Watchdog-Token": "t"}, False),                                   # 다른 PC 의 심박
    ("/webpush/seen", {}, False), ("/webpush/resolved", {}, False), ("/talk/7/seen", {}, False),
    ("/api/app/seen", {}, False), ("/api/app/push", {}, False),                                  # 모바일 앱의 기록
    ("/api/app/files/beat", {}, False), ("/api/app/files/list", {}, False), ("/api/app/files/done", {}, False),     # 미리 짓는 화면에 안 선다
    ("/here/ask", {"X-Watchdog-Token": "t", "Sec-Fetch-Site": "same-origin"}, False),            # 답을 몇 분 흘린다
    ("/secretary/7/seen", {}, False), ("/issues/7/talk/seen", {}, False), ("/issues/7/talk/pair-seen", {}, False), ("/search/open?x=1", {}, False), ("/keys/used", {}, False),
    ("/thoughts/seen", {}, False), ("/decisions/seen", {}, False), ("/secret/check?for=/issues/7/log", {}, False), ("/thoughts/tidy", {}, True),
    ("/issues/7/seen", {}, True),                                                                # 목록의 「봤음」 단추 — 행이 바뀐다
    ("/secretary/7/pass", {}, True),
    ("/app/share/photo/" + "a" * 32 + "/3", {}, False), ("/api/app/photo/part", {}, False), ("/api/app/photo/new", {}, False),      # 사진 한 장, 조각
    ("/app/share/photo/" + "a" * 32, {}, True), ("/api/app/photo/state", {}, True), ("/photos/" + "a" * 32 + "/move", {}, True),
])
def test_human_press(path, headers, want):
    assert console._human_press(path, headers) is want


def _commit(sql, *a):
    conn = tracker.connect()
    try:
        conn.execute(sql, a)
        conn.commit()
    finally:
        conn.close()


def _post(lc, path, body=b"token=tok", headers=None):
    host, port = lc.base.split("//")[1].split(":")
    c = http.client.HTTPConnection(host, int(port), timeout=10)
    try:
        c.request("POST", path, body=body, headers={"Content-Type": "application/x-www-form-urlencoded", **(headers or {})})
        r = c.getresponse()
        r.read()
        return r.status
    finally:
        c.close()


def test_list_serves_first_and_builds_after_a_browser_post(live):
    """목록은 남의 커밋에 옛 판을 먼저 낸다. 브라우저 POST 뒤에는 새로 짓고, 심박과 「봤다」 표지 뒤에는 그대로 먼저 낸다."""
    lc, iid, mgr, proc = live
    _fetch(lc, "/issues", NAV)
    n = len(proc.calls)

    def tick(i):                                                    # 심박 — 신선도 번호는 안 오른다
        _commit("INSERT OR REPLACE INTO setting(key,value,updated) VALUES('t.beat',?,'2026-12-23T00:00:00')", str(i))
    tick(1)
    _fetch(lc, "/issues", NAV)
    assert len(proc.calls) == n and mgr.stats()["first"] == 1
    _post(lc, "/api/pcs/run-update", headers={"X-Watchdog-Token": "tok"})
    _post(lc, "/keys/used")
    tick(2)
    _fetch(lc, "/issues", NAV)
    assert len(proc.calls) == n
    _post(lc, f"/issues/{iid}/state", b"token=tok&state=done")
    tick(3)
    deadline = time.time() + 5
    while mgr._pressing and time.time() < deadline:                 # 응답은 처리 스레드의 끝보다 먼저 닿는다
        time.sleep(0.01)
    assert mgr._pressing == 0
    _fetch(lc, "/issues", NAV)
    assert len(proc.calls) == n + 1


def test_failed_post_still_ends_the_press(live, monkeypatch):
    lc, _iid, mgr, _proc = live
    monkeypatch.setattr(console.Handler, "_do_post", lambda self: 1 / 0)
    with pytest.raises((http.client.HTTPException, OSError)):
        _post(lc, "/issues/new")
    deadline = time.time() + 5
    while mgr._pressing and time.time() < deadline:
        time.sleep(0.01)
    assert mgr._pressing == 0 and mgr._press == 2


@pytest.mark.parametrize("what", ["issue", "log", "decision", "report", "file", "commit", "merge", "session"])
def test_own_marks_move_with_each_part_of_the_issue(live, what):
    lc, iid, mgr, proc = live
    now = "2026-12-23T00:00:00"
    sql = {"issue": "UPDATE issue SET pinned=1 WHERE id=?",
           "log": f"INSERT INTO issue_log(issue_id,at,text) VALUES(?,'{now}','줄')",
           "decision": f"INSERT INTO issue_decision(issue_id,seq,title,created) VALUES(?,1,'정할 것','{now}')",
           "report": f"INSERT INTO issue_report(issue_id,title,created) VALUES(?,'리포트','{now}')",
           "file": f"INSERT INTO issue_file(issue_id,name,created) VALUES(?,'a.png','{now}')",
           "commit": f"INSERT INTO issue_commit(issue_id,sha,recorded) VALUES(?,'abc','{now}')",
           "merge": f"INSERT INTO merge_request(issue_id,branch,created,updated) VALUES(?,'b','{now}','{now}')",
           "session": f"INSERT INTO issue_session(issue_id,tmux,created) VALUES(?,'t','{now}')"}[what]
    other = console._pb_own(iid + 1000)
    before = console._pb_own(iid)
    assert before and before == console._pb_own(iid)
    _commit(sql, iid)
    assert console._pb_own(iid) != before and console._pb_own(iid + 1000) == other


def _issue(title, **kw):
    conn = tracker.connect()
    try:
        return tracker.create(conn, title, size="M", **kw)
    finally:
        conn.close()


@pytest.mark.parametrize("how", ["dep", "after", "child", "from", "req"])
def test_own_marks_move_when_a_neighbor_changes(live, how):
    """상세의 관계 칸이 이름과 상태로 말하는 이웃이 닫히면 새로 짓는다 — 그 변경 사건의 번호는 이웃 것뿐이라 이 상세를 안 깨운다."""
    lc, iid, mgr, proc = live
    n = _issue("이웃", state="doing")
    now = "2026-12-23T00:00:00"
    if how in ("dep", "after"):
        _commit(f"INSERT INTO issue_dep(issue_id,dep_id,created) VALUES(?,?,'{now}')", *((iid, n) if how == "dep" else (n, iid)))
    else:
        _commit(f"UPDATE issue SET {dict(child='parent_id', req='req_id')[how] if how != 'from' else 'from_id'}=? WHERE id=?", iid, n)
    before = console._pb_own(iid)
    assert before
    _commit("UPDATE issue SET state='done' WHERE id=?", n)
    assert console._pb_own(iid) != before


def test_own_marks_move_with_a_permission_ask(live):
    lc, iid, mgr, proc = live
    far, now = "2099-01-01T00:00:00", "2098-12-31T00:00:00"
    _commit(f"INSERT INTO issue_session(issue_id,tmux,claude_sid,created) VALUES(?,'t','sid-1','{now}')", iid)
    ask = "INSERT INTO perm_ask(key_hash,created_at,expires_at,session_id) VALUES(?,?,?,?)"
    a = console._pb_own(iid)
    _commit(ask, "k0", now, far, "sid-other")
    assert console._pb_own(iid) == a                        # 다른 이슈 세션의 것은 아니다
    _commit(ask, "k1", now, far, "sid-1")
    b = console._pb_own(iid)
    _commit("UPDATE perm_ask SET state='allow' WHERE key_hash='k1'")
    assert b != a and console._pb_own(iid) == a


def test_own_marks_do_not_move_with_other_issues_or_heartbeats(live):
    """지문이 넓어져도 남의 이슈와 심박에는 그대로다 — 움직이면 쓰기마다 새로 짓던 때로 돌아간다."""
    lc, iid, mgr, proc = live
    other = _issue("남", state="doing")
    before = console._pb_own(iid)
    _commit("INSERT INTO issue_log(issue_id,at,text) VALUES(?,'2026-12-23T00:00:00','줄')", other)
    _commit("UPDATE issue SET state='done', updated='2026-12-23T00:00:00' WHERE id=?", other)
    assert before and console._pb_own(iid) == before


def test_own_marks_live_without_a_table_not_made_yet(live, monkeypatch):
    lc, iid, mgr, proc = live
    monkeypatch.setattr(console, "_PB_OWN_SQL", console._PB_OWN_SQL + ("SELECT * FROM no_such WHERE issue_id=?",))
    assert console._pb_own(iid)
    monkeypatch.setattr(console, "_PB_OWN_SQL", ("SELECT no_col FROM issue WHERE id=?",))
    assert console._pb_own(iid) is None


def test_own_marks_move_when_a_row_changes_in_place(live):
    lc, iid, mgr, proc = live
    now = "2026-12-23T00:00:00"
    _commit(f"INSERT INTO issue_decision(issue_id,seq,title,created) VALUES(?,1,'정할 것','{now}')", iid)
    _commit(f"INSERT INTO merge_request(issue_id,branch,created,updated) VALUES(?,'b','{now}','{now}')", iid)
    a = console._pb_own(iid)
    _commit("UPDATE issue_decision SET state='answered', answered_at='2026-12-23T00:01:00' WHERE issue_id=?", iid)
    b = console._pb_own(iid)
    _commit("UPDATE merge_request SET state='merged' WHERE issue_id=?", iid)
    assert len({a, b, console._pb_own(iid)}) == 3


def test_detail_serves_first_when_only_another_issue_changed(live):
    lc, iid, mgr, proc = live
    path = f"/issues/{iid}"
    conn = tracker.connect()
    try:
        other = tracker.create(conn, "다른 이슈", state="doing", prio="high", size="M")
    finally:
        conn.close()
    n = _detail_served(lc, iid, proc)
    _commit("UPDATE issue SET title='딴 제목' WHERE id=?", other)
    _fetch(lc, path, NAV)
    assert len(proc.calls) == n
    _commit("INSERT INTO issue_report(issue_id,title,created) VALUES(?,'새 리포트','2026-12-23T00:00:00')", iid)
    assert "새 리포트" in _fetch(lc, path, NAV)[2].decode() and len(proc.calls) == n + 1


def test_unread_own_marks_and_field_are_never_served_first(live, monkeypatch):
    lc, iid, mgr, proc = live
    ctx = console.target_ctx(("/issues", None, True, None))
    st = lambda p: console._pb_state(ctx, 0, (p, None, True, None))          # noqa: E731
    assert st("/issues").first and st("/merge").first and st(f"/issues/{iid}").first
    assert not st(console.fieldstart.PATH).first
    monkeypatch.setattr(console.auth, "light_connect", lambda: 1 / 0)
    assert not st(f"/issues/{iid}").first and st(f"/issues/{iid}").own is None


def test_first_setting_is_read_again_only_when_the_db_moves(live, monkeypatch):
    lc, iid, mgr, proc = live
    monkeypatch.setattr(console, "_PB_FIRST", [(None, 0.0, 0.0)])
    changes._W.poll()
    opened, real = [], console.auth.light_connect
    monkeypatch.setattr(console.auth, "light_connect", lambda: opened.append(1) or real())
    assert mgr.first() == mgr.first() == 60.0 and len(opened) == 1
    conn = tracker.connect()
    try:
        console.defaults.put(conn, "prebuild.first_s", "0")
    finally:
        conn.close()
    changes._W.poll()
    assert mgr.first() == 0.0 and len(opened) == 2
    _fetch(lc, "/issues", NAV)
    n = len(proc.calls)
    _commit("INSERT OR REPLACE INTO setting(key,value,updated) VALUES('t.beat','1','2026-12-23T00:00:00')")
    _fetch(lc, "/issues", NAV)
    assert len(proc.calls) == n + 1                                 # 끄면 앞의 판정 그대로다
    monkeypatch.setattr(changes, "_W", None)
    assert mgr.first() == 0.0


@pytest.mark.parametrize("flag, mb", [(None, 290), (0, 290), (1, 448)])
def test_rss_limit_follows_the_python(monkeypatch, flag, mb):
    """GIL 을 뺀 파이썬은 메모리를 더 쓴다 — 지금 파이썬의 한도를 그대로 쓰면 하루에 189번 다시 떴다(이슈 #20670)."""
    monkeypatch.setattr(prebuild.sysconfig, "get_config_var", lambda name: flag if name == "Py_GIL_DISABLED" else None)
    assert prebuild.rss_limit() == mb << 20


# ── 오래 안 연 목록(이슈 #20853) ─────────────────────────────────────────────────────────────────────

LIST, PHONE = ("/issues", None, True, None), ("/issues", None, "stage", None)
_KIND = lambda key: "issues" if key[0] == "/issues" else "detail"          # noqa: E731


def _keeper(proc=None, clock=None, **kw):
    kw = {"state": _st(), "first": lambda: 60.0, "keep": lambda: 600.0, "kind": _KIND, **kw}
    return _mgr(proc or FakeProc(), clock or Clock(), **kw)


def _idle(m, clock, seconds, step=10.0, dv=None):
    """사람이 안 여는 동안 — 관리 스레드를 `step` 초마다 한 바퀴씩 돌린다. `dv` 를 주면 바퀴마다 DB 가 움직인다."""
    for n in range(int(seconds / step)):
        clock.t += step
        if dv is not None:
            m.box.st = (_st(dv=(1, dv + n), stamp=("b", dv + n)), "-")
            m.on_change()
        m.tick(wait=False)


def test_a_list_not_opened_for_long_still_stands_first():
    """40분 만에 연 목록 — DB 가 내내 움직였어도 지어 둔 것이 바로 나가고, 짓기는 5분에 한 번꼴이다."""
    clock, proc = Clock(), FakeProc()
    m = _keeper(proc, clock)
    _get(m, LIST)
    _idle(m, clock, 660, dv=10)                 # 10분 동안은 앞의 다시 짓기가 돈다
    n = len(proc.calls)
    _idle(m, clock, 1800, dv=1000)
    assert 5 <= len(proc.calls) - n <= 7
    n = len(proc.calls)
    m.box.st = (_st(dv=(1, 9999), stamp=("b", 9999)), "-")
    assert _get(m, LIST) == (200, f"built-{n}") and len(proc.calls) == n and m.stats()["first"] == 1
    assert _get(m, LIST) == (200, f"built-{n + 1}")          # 같은 신선도 번호에 두 번은 안 낸다


def test_details_are_not_kept_and_old_ones_are_built():
    clock, proc = Clock(), FakeProc()
    m = _keeper(proc, clock)
    key = ("/issues/7", None, True, None)
    _get(m, key)
    _idle(m, clock, 1800)
    assert len(proc.calls) == 1
    clock.t += 1
    m.box.st = (_st(dv=(1, 2)), "-")
    assert _get(m, key) == (200, "built-2")


@pytest.mark.parametrize("first, keep", [(60.0, 0.0), (0.0, 600.0)])
def test_keep_off_waits_as_before(first, keep):
    clock, proc = Clock(), FakeProc()
    m = _keeper(proc, clock, first=lambda: first, keep=lambda: keep)
    _get(m, LIST)
    _idle(m, clock, 1800)
    assert len(proc.calls) == 1 and "build_keep" not in m.stats()


def test_a_list_older_than_the_setting_is_not_shown():
    clock, proc = Clock(), FakeProc()
    m = _keeper(proc, clock, keep=lambda: 180.0)
    _get(m, LIST)
    clock.t += 179
    m.box.st = (_st(dv=(1, 2)), "-")
    assert _get(m, LIST) == (200, "built-1")
    clock.t += 2
    m.box.st = (_st(dv=(1, 3)), "-")
    assert _get(m, LIST) == (200, "built-2")


@pytest.mark.parametrize("what", ["press", "epoch"])
def test_a_kept_list_that_cannot_go_out_is_built_again_soon(what):
    """딴 화면에서 누르거나 캐시를 지우면 지어 둔 목록은 못 나간다 — 5분을 기다리지 않고 다시 짓는다."""
    clock, proc = Clock(), FakeProc()
    m = _keeper(proc, clock)
    _get(m, LIST)
    _idle(m, clock, 700)
    n = len(proc.calls)
    if what == "press":
        m.press_begin()
        m.press_end()
        m._hurry = None                         # 앞의 다시 짓기는 최근 연 것이 없어 어차피 쉰다
    else:
        m.box.st = (_st(epoch=5), "-")
    _idle(m, clock, 40)
    assert len(proc.calls) == n + 1
    m.box.st = (m.box.st[0]._replace(dv=(1, 9)), "-")
    assert _get(m, LIST) == (200, f"built-{n + 1}")


def test_kept_keys_come_back_after_a_restart():
    """배포로 콘솔이 다시 떴다 — 아무도 안 열었어도 앞 콘솔이 남긴 목록을 지어 둔다. 사흘 안 연 것은 버린다."""
    saved, clock = [], Clock(1e6)
    m = _keeper(clock=clock, keep_save=saved.append)
    _get(m, LIST)
    _get(m, PHONE)
    _get(m, PHONE)
    assert [k for k, _t in saved[-1]] == [LIST, PHONE] and len(saved) == 2      # 같은 열쇠는 한 시간에 한 번만 적는다
    clock.t += 3601
    _get(m, LIST)
    assert len(saved) == 3
    proc = FakeProc()
    old = ("/issues", "/wd", "slot", None)
    m2 = _keeper(proc, clock, kept=[*saved[-1], (old, clock.t - prebuild.KEEP_FOR_S)])
    _idle(m2, clock, 30)
    assert [tuple(c["key"]) for c in proc.calls] == [LIST, PHONE]
    assert _get(m2, PHONE) == (200, "built-2")


def test_only_the_latest_lists_are_kept():
    clock = Clock()
    m = _keeper(clock=clock)
    keys = [("/issues", None, True, f"r{i}") for i in range(prebuild.KEEP_MAX + 2)]
    for k in keys:
        clock.t += 1
        _get(m, k)
    assert list(m._kept) == keys[-prebuild.KEEP_MAX:]
    m.get(LIST, {"ctx": 1}, *m.box.st, nav=False)                   # 스스로 다시 받는 것은 「열었다」가 아니다
    m.get(LIST, {"ctx": 1}, *m.box.st, human=False)
    assert LIST not in m._kept


def test_a_new_worker_is_warmed_with_the_latest_list_once():
    clock, proc = Clock(), FakeProc()
    m = _keeper(proc, clock)
    _get(m, LIST)
    m.tick(wait=False)
    assert len(proc.calls) == 1
    due = [True]
    proc.due = lambda mono=None: bool(due and due.pop())
    _idle(m, clock, 60)
    assert len(proc.calls) == 2


def test_a_list_missing_a_cache_is_drawn_once_by_the_console():
    warmed, clock = [], Clock()
    proc = FakeProc(lambda obj, n: {"ok": False, "miss": "x", "error": "캐시 없음", "fp": "f"})
    m = _keeper(proc, clock, kept=[(LIST, 1000.0)], warm=lambda key, done: warmed.append(key))
    _idle(m, clock, 300)
    assert warmed == [LIST] and len(proc.calls) <= 300 / prebuild.KEEP_LOOK_S + 1


def test_console_keeps_the_keys_in_a_file(live):
    lc, iid, mgr, proc = live
    assert console._pb_kept() == []
    _fetch(lc, "/issues", NAV)
    (key, at), = console._pb_kept()
    assert key[0] == "/issues" and at > 0 and mgr.keep() == 600.0
    console.cache.save(console._PB_KEPT, [[["/merge", None, True, None], 1], [["/issues", None, True], 1], [["/issues", 3, True, None], 1]])
    assert console._pb_kept() == []
