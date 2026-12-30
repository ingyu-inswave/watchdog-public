"""구동기 자리와 계약(이슈 #20632) — `driver`, 등록 종류 `drivers`, 가짜 구동기."""
import json
import os
import re
import runpy
import sqlite3
import subprocess
import sys
import threading
import time
import types

import pytest

import claude_run
import defaults
import dispatch
import driver
import driver_contract
import helpers
import peersock
import permask
import plugin_registry
import sessguard
import tracker
import transcript
import usageprice

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(autouse=True)
def _fresh_said(monkeypatch):
    monkeypatch.setattr(driver, "_SAID", set(), raising=False)          # 「한 번만」 남기는 줄을 시험마다 새로


@pytest.fixture
def fake(monkeypatch, tmp_path):
    return helpers.fake_driver(monkeypatch, tmp_path)


@pytest.fixture
def lazy(monkeypatch):
    """콘솔 밖 프로세스처럼 — 등록부와 구동기 표가 아직 아무것도 싣지 않은 상태."""
    monkeypatch.setattr(plugin_registry, "_HEADLESS", {})
    monkeypatch.setattr(plugin_registry, "_APPLIED", set())
    monkeypatch.setattr(plugin_registry, "HEADLESS_FAILED", {})
    monkeypatch.setattr(plugin_registry, "LAST_RESULTS", [])
    monkeypatch.setattr(plugin_registry, "_ALL_RAN", False)
    monkeypatch.setattr(driver, "_ready", False)
    monkeypatch.setattr(driver, "_failed", None)
    path, mods = list(sys.path), set(sys.modules)
    yield
    sys.path[:] = path
    for m in set(sys.modules) - mods:
        if m.startswith("wdplugin_"):
            del sys.modules[m]


def _start(d, text="안녕", **kw):
    kw = {"cwd": "/tmp", "model": None, "once": False, "display": "", "effort": None, "skip_perms": False,
          "perm_mode": None, **kw}
    got = d.start(text, "i1x1", **kw)
    assert got.rc == 0, got.out
    return got, next(r for r in d.live() if r["bg"] == got.id8)


class Stub:
    """계약의 메서드를 다 가진 빈 구동기."""
    NAME = driver.API
    FEATURES = frozenset()

    def __init__(self, rows=()):
        self._rows = rows

    def live(self, ended=False):
        return self._rows


for _m in driver.METHODS:
    if _m != "live":
        setattr(Stub, _m, lambda self, *a, **k: None)


def _plugin(root, name, body, *marks):
    d = root / name
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(body, encoding="utf-8")
    for m in marks:
        (d / m).write_text("")
    return d


# 몸통 없는 구동기 하나를 넣는 plugin.py
STUB_PLUGIN = (
    "import driver\n"
    "class D:\n"
    "    NAME = 'api'\n"
    "    FEATURES = frozenset()\n"
    "for m in driver.METHODS:\n"
    "    setattr(D, m, lambda self, *a, **k: None)\n"
    "def register(reg):\n"
    "    reg.driver(D())\n")


def _env(monkeypatch, tmp_path, names):
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", str(tmp_path / "ext"))
    monkeypatch.setenv("WATCHDOG_PLUGINS", names)


# ------------------------------------------------- 표와 계약

def test_only_claude_without_plugins():
    assert driver.loaded() == ("claude",)
    assert driver.others() == ()
    assert driver.owner("a" * 8) is None and driver.owner("") is None
    assert driver.live_rows() == []
    assert driver.get("claude").NAME == "claude"


@pytest.mark.parametrize("name", driver.NAMES)
def test_contract_shape(name, fake):
    d = driver.get(name)
    assert d.NAME == name and isinstance(d.FEATURES, frozenset)
    lacks = [m for m in driver.METHODS if not callable(getattr(d, m, None))]
    assert lacks == (list(driver.NOT_CLAUDE) if name == "claude" else [])
    m = d.models()
    assert m.default in m.names and m.efforts
    assert driver.loaded() == ("claude", "api") and driver.others() == (fake,)


def test_check_rejects():
    class Other(Stub):
        NAME = "opencode"

    class Claude(Stub):
        NAME = "claude"

    class Short(Stub):
        owns = None
    for entries, why in (([("p", Other())], "opencode"), ([("p", Claude())], "claude"), ([("p", Short())], "owns"),
                         ([("p", Stub()), ("q", Stub())], "q:"), ([("p", object())], "이름")):
        with pytest.raises(ValueError, match=why):
            driver.add(entries)
        assert driver.others() == ()                    # 하나라도 틀리면 아무것도 안 든다
    driver.add([("p", Stub())])
    with pytest.raises(ValueError, match="이미"):
        driver.check([("q", Stub())])


def test_live_rows_guards(monkeypatch):
    def rows(pid, state="working", ended=False):
        monkeypatch.setattr(driver, "_TABLE", {"api": Stub([{"bg": "a" * 8, "pid": pid, "state": state}])})
        return driver.live_rows(ended=ended)
    assert len(rows(os.getppid())) == 1
    for pid in (0, -1, None, "12", os.getpid()):
        with pytest.raises(driver.DriverError, match="pid"):
            rows(pid)
    for state in ("done", "stopped", "working"):        # 끝난 세션의 pid 는 0 이다 — working 은 일하다 사라진 것
        assert len(rows(0, state, ended=True)) == 1
    for pid, state in ((0, "blocked"), (0, ""), (-1, "done"), (os.getpid(), "done")):
        with pytest.raises(driver.DriverError):
            rows(pid, state, ended=True)


def test_unanswered_is_not_empty(monkeypatch):
    """구동기가 던지면 「없다」가 아니라 `DriverError` 다."""
    class Broken(Stub):
        def live(self, ended=False):
            raise OSError("디스크")

        def owns(self, x):
            raise OSError("디스크")
    monkeypatch.setattr(driver, "_TABLE", {"api": Broken()})
    with pytest.raises(driver.DriverError, match="API.*디스크"):
        driver.live_rows()
    with pytest.raises(driver.DriverError, match="API.*디스크"):
        driver.owner("a" * 8)


# ── 시한 ──

class Slow(Stub):
    """`stuck` 에 든 메서드는 `go` 가 설 때까지 안 돌아온다."""
    def __init__(self, *stuck):
        super().__init__()
        self.stuck, self.go, self.calls = set(stuck), threading.Event(), []

    def _do(self, name, value):
        self.calls.append((name, threading.get_ident()))
        if name in self.stuck:
            assert self.go.wait(10)
        return value

    def owns(self, x):
        return self._do("owns", True)

    def rows(self, sid):
        return self._do("rows", "/x")

    def live(self, ended=False):
        yield from self._do("live", ())             # 생성기 — 읽는 동안 막히는 것도 시한 안이어야 한다

    def send(self, sock, text, *, timeout=None):
        return self._do("send", None)

    def stop(self, id8):
        return self._do("stop", (True, ""))


@pytest.fixture
def slow(monkeypatch):
    monkeypatch.setattr(driver, "READ_SEC", 0.05)
    monkeypatch.setattr(driver, "ACT_SEC", 0.1)
    made = []

    def make(*stuck):
        made.append(Slow(*stuck))
        driver.add([("p", made[-1])])
        return made[-1], driver.get("api")
    yield make
    for d in made:
        d.go.set()


def _until(ok):
    end = time.monotonic() + 5
    while not ok() and time.monotonic() < end:
        time.sleep(0.005)
    assert ok()


def test_short_is_required_of_a_plugin_driver():
    class NoShort(Stub):
        short = None
    with pytest.raises(ValueError, match="메서드가 없다.*short"):
        driver.check([("p", NoShort())])


def _drive_with(on, default="claude"):
    conn = tracker.connect()
    try:
        defaults.put(conn, "driver.on", on)
        defaults.put(conn, "driver.default", default)
    finally:
        conn.close()


@pytest.mark.parametrize("on, default, want", [
    ("claude", "claude", ("claude", "haiku", "-")), ("both", "claude", ("claude", "haiku", "-")),
    ("both", "api", ("api", "fake-small", None)), ("api", "claude", ("api", "fake-small", None))])
def test_short_route_follows_the_session_rule(fake, on, default, want):
    """Claude 로 가면 받은 값에 손대지 않는다 — argv 가 한 글자도 바뀌면 안 된다."""
    _drive_with(on, default)
    assert driver.short_route("haiku", "-") == want


def test_short_route_leaves_claude_values_even_if_another_driver_has_that_name(fake, monkeypatch):
    """haiku 는 Claude 의 세션 목록에 없다 — 세션처럼 `fit` 을 거치면 다른 구동기의 모델로 보고 갈아 끼운다."""
    monkeypatch.setattr(fake, "models", lambda: driver.Models(("haiku",), ("low",), "haiku"), raising=False)
    _drive_with("both")
    assert driver.fit("claude", "haiku", None)[0] != "haiku"
    assert driver.short_route("haiku", "-") == ("claude", "haiku", "-")


def test_short_route_steps_the_effort_down_to_what_the_model_takes(fake):
    _drive_with("api")
    assert driver.short_route("fake-big", "max") == ("api", "fake-big", "high")
    assert driver.short_route("sonnet", "max") == ("api", "fake-small", "low")


def test_short_route_refuses_when_the_driver_has_no_model(fake, monkeypatch):
    """켠 곳이 하나도 없는 구동기는 빈 목록과 빈 기본값을 낸다."""
    monkeypatch.setattr(fake, "models", lambda: driver.Models((), (), ""), raising=False)
    _drive_with("api")
    with pytest.raises(driver.Refused, match="모델이 없다"):
        driver.short_route("sonnet", "-")


def test_short_route_refuses_instead_of_falling_back():
    _drive_with("api")
    with pytest.raises(driver.Refused, match="API"):
        driver.short_route("sonnet", "-")


def test_limits_cover_the_contract():
    """새 메서드는 시한을 두거나(`READS`·`ACTS`) 시한이 없는 넷(`start`·`resume`·`short`·`work`)이어야 한다."""
    assert (driver.READ_SEC, driver.ACT_SEC) == (2, 30)
    assert sorted([*driver.READS, *driver.ACTS, "start", "resume", "short", "work"]) == sorted([*driver.METHODS, *driver.MAY])


@pytest.mark.parametrize("ask, name", [(lambda: driver.owner("a" * 8), "owns"), (lambda: driver.live_rows(), "live")])
def test_stuck_read_is_told_once_and_not_waited_again(slow, ask, name):
    d, _t = slow(name)
    with pytest.raises(driver.DriverError, match=f"API.*「{name}」 이 0.05초 안에 안 끝났다"):
        ask()
    threads = threading.active_count()
    for again in (ask, lambda: driver.others()[0].rows("s")):        # 다른 읽기도 기다리지 않는다
        with pytest.raises(driver.DriverError, match="아직 안 끝나"):
            again()
    assert [n for n, _ in d.calls] == [name] and threading.active_count() == threads
    d.stuck.clear()
    d.go.set()
    _until(lambda: threading.active_count() < threads)
    ask()                                                             # 끝나면 다시 묻는다


def test_stuck_act_fails_every_act_but_no_read(slow):
    """막힌 `send` 가 `owns`·`live` 를 세우면 그 길을 거치는 Claude 세션까지 멈춘다. 쓰기는 쌓이지 않게 모두 바로 진다."""
    d, t = slow("send")
    with pytest.raises(driver.DriverError, match="「send」 이 0.1초 안에 안 끝났다. 됐는지 모른다"):
        t.send("/s", "글")
    threads = threading.active_count()
    for call in (lambda: t.send("/s", "또"), lambda: t.stop("a" * 8), lambda: t.interrupt("a" * 8),
                 lambda: t.answer("s", 1, "allow", "", None)):
        with pytest.raises(driver.DriverError, match="앞서 부른 「send」"):
            call()
    assert [n for n, _ in d.calls] == ["send"] and threading.active_count() == threads
    t.owns("a"), t.live()
    assert [n for n, _ in d.calls] == ["send", "owns", "live"]


def test_stuck_read_does_not_block_a_stop(slow):
    d, t = slow("live")
    with pytest.raises(driver.DriverError):
        t.live()
    assert t.stop("a" * 8) == (True, "")


def test_stuck_driver_is_an_unreadable_registry_not_an_empty_one(slow):
    slow("live")
    with pytest.raises(sessguard.RegistryError):
        sessguard.registry_rows()


def test_start_runs_on_the_callers_thread_and_nested_calls_on_one(slow, monkeypatch):
    """`start`·`resume` 은 시한이 없다. 시한 안에서 구동기가 `driver` 에 다시 물어도 스레드를 더 쓰지 않는다."""
    d, t = slow()
    seen = []
    monkeypatch.setattr(d, "start", lambda *a, **k: seen.append(threading.get_ident()), raising=False)
    t.start("글", "i1x1")
    assert seen == [threading.get_ident()]
    monkeypatch.setattr(d, "stop", lambda b: d._do("stop", (driver.owner(b) == d, "")))
    assert t.stop("a" * 8) == (True, "")
    (_s, a), (_o, b) = d.calls
    assert a == b != threading.get_ident()


def test_errors_of_the_driver_come_back_as_they_are(slow, monkeypatch):
    d, t = slow()
    monkeypatch.setattr(d, "rows", lambda sid: (_ for _ in ()).throw(KeyError("칸")))
    with pytest.raises(KeyError, match="칸"):
        t.rows("s")


def test_no_thread_without_a_plugin(monkeypatch):
    monkeypatch.setattr(driver.threading, "Thread", lambda *a, **k: pytest.fail("스레드를 띄웠다"))
    assert driver.owner("a" * 8) is None and driver.live_rows() == [] and driver.model_ok("opus")
    assert transcript.path_for(driver.new_sid()) is None and driver.can("a" * 8, "attach")
    assert type(driver.get("claude")) is driver.ClaudeDriver


def test_claude_driver_reaches_bodies(monkeypatch):
    """Claude 구동기는 몸통을 부를 때 이름으로 찾고 공개 함수로 돌아가지 않는다."""
    def no(*a, **k):
        raise AssertionError("공개 함수로 돌아갔다")
    for mod, names in ((dispatch, ("run_claude", "resume_claude", "stop_session")),
                       (sessguard, ("registry_rows",)), (transcript, ("path_for", "sid_names"))):
        for n in names:
            monkeypatch.setattr(mod, n, no)
    seen = []
    monkeypatch.setattr(dispatch, "_launch_now", lambda **k: seen.append(k) or (
        "이름", 0, "backgrounded · 0123abcd · 이름"))
    monkeypatch.setattr(dispatch, "_resume_now", lambda *a: (True, "woke", "0123abcd", ""))
    monkeypatch.setattr(dispatch, "_stop_now", lambda b: (True, b))
    monkeypatch.setattr(sessguard, "_claude_rows", lambda: [{"bg": "0123abcd", "status": s} for s in ("waiting", "idle")])
    monkeypatch.setattr(transcript, "_claude_path", lambda sid: "/x/" + sid)
    monkeypatch.setattr(transcript, "_claude_names", lambda: frozenset({"s"}))
    c = driver.get("claude")
    kw = {"cwd": "/w", "model": "opus", "once": False, "display": "d", "effort": "high", "skip_perms": True, "perm_mode": None}
    assert c.start("글", "i1x1", **kw) == ("이름", 0, "backgrounded · 0123abcd · 이름", "0123abcd")
    assert seen == [{"prompt": "글", "seq": "i1x1", **kw}]     # 지금처럼 모두 이름 인자로
    assert c.resume("s", "p", "/w") == driver.Resumed(True, "woke", "0123abcd", "")
    assert c.stop("0123abcd") == (True, "0123abcd")
    assert [r["state"] for r in c.live()] == ["blocked", "working"]
    assert c.rows("s") == "/x/s" and c.row_names() == {"s"}
    assert c.answer("s", 1, "allow", "", None) is False and c.owns("s") is False

    def post(sock, text, **k):
        raise peersock.PeerError("연결 실패")
    monkeypatch.setattr(peersock, "post", post)
    with pytest.raises(driver.DriverError, match="연결 실패"):
        c.send("/s", "글", timeout=1)


# ------------------------------------------------- 가짜 구동기 — 계약의 성질은 `driver_contract` 가 재고 여기는 가짜만의 것이다

class TestFakeContract(driver_contract.Contract):
    ASK, BUSY = "권한 좀", "바쁘게"

    @pytest.fixture
    def d(self, fake):
        return fake

    @pytest.fixture
    def no_boot(self, fake, monkeypatch):
        monkeypatch.setattr(sys.modules["fakedrv_core"], "_spawn", lambda: (_ for _ in ()).throw(OSError("못 띄움")))
        return "못 띄움"

    def child_env(self):
        return {"WATCHDOG_PLUGIN_PATH": str(helpers.FAKE_DRIVER_ROOT), "WATCHDOG_PLUGINS": "fakedrv"}


def test_fake_does_not_take_the_recommended_side_for_a_permission(fake):
    """발사문의 「권한 쪽으로 이어 가라」는 권한 요청이 아니다(이슈 #20794) — 읽으면 쉬는 세션이 일하는 중으로 선다."""
    _got, row = _start(fake, "「정했다」 답이면 권한 쪽으로 이어 가라. 권한 대로 둔다")
    assert (row["state"], row["status"]) == ("working", "idle")


def test_fake_permission(fake, monkeypatch):
    _got, row = _start(fake, "권한 좀")
    sid = row["sid"]
    assert (row["state"], row["status"], row["waiting_for"]) == ("blocked", "waiting", "permission prompt")
    with tracker.connect() as conn:
        asks = [r for r in permask.open_rows(conn) if r["session_id"] == sid]
        assert len(asks) == 1
        rid = asks[0]["id"]
        later = permask._now() + permask.datetime.timedelta(hours=1)
        assert permask.get(conn, rid, now=later)["state"] == "pending"      # 묻는 훅이 없어도 맥박이 끊긴 것으로 안 읽힌다
    monkeypatch.setenv("FAKEDRV_FAIL", "answer")
    with pytest.raises(driver.DriverError):
        fake.answer(sid, rid, "allow", "", None)
    monkeypatch.setenv("FAKEDRV_FAIL", "live")
    with pytest.raises(driver.DriverError):
        driver.live_rows()
    monkeypatch.delenv("FAKEDRV_FAIL")
    assert fake.answer(sid, rid, "allow", "", None) is True
    assert sys.modules["fakedrv_core"].session(sid)["answers"] == [
        {"rid": rid, "decision": "allow", "reason": "", "answers": None}]
    assert fake.live()[0]["state"] == "working"
    fake.send(row["sock"], "권한 또")
    assert fake.live()[0]["state"] == "blocked"
    fake.stop(sid[:8])
    with tracker.connect() as conn:                     # 끝낸 세션의 요청은 닫힌다
        assert permask.get(conn, max(r[0] for r in conn.execute("SELECT id FROM perm_ask")))["state"] == "expired"


def test_fake_refuses_live_root(fake, monkeypatch):
    monkeypatch.delenv("WATCHDOG_HOME")
    monkeypatch.setattr(sys.modules["fakedrv_core"].wdhome, "root", lambda: os.path.join(
        sys.modules["fakedrv_core"].pwd.getpwuid(os.getuid()).pw_dir, ".watchdog"))
    assert fake.start("안녕", "i1x1").rc != 0
    with pytest.raises(driver.DriverError, match="운영"):
        fake.live()


CHILD = """
import sys, driver
d = driver.get("api")
row = driver.live_rows()[0]
base = int(sys.argv[1])
print(row["sid"], flush=True)
sys.stdin.readline()                    # 둘이 함께 출발한다
for i in range(base, base + 100):
    d.send(row["sock"], str(i), timeout=1)
    d.answer(row["sid"], i, "allow", "", None)
"""


def test_fake_across_processes(fake):
    """다른 프로세스(콘솔 밖 싣기)가 같은 세션을 보고 함께 써도 줄이 안 사라지고, 거기서 꺼도 산 것으로 안 남는다."""
    got, row = _start(fake)
    env = {**os.environ, "WATCHDOG_PLUGIN_PATH": str(helpers.FAKE_DRIVER_ROOT), "WATCHDOG_PLUGINS": "fakedrv",
           "PYTHONPATH": ROOT}

    def run(code, *args):
        return subprocess.Popen([sys.executable, "-c", code, *args], env=env, cwd=ROOT, text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    ps = [run(CHILD, "0"), run(CHILD, "100")]
    assert [p.stdout.readline().strip() for p in ps] == [row["sid"]] * 2
    for p in ps:
        p.stdin.write("\n")
        p.stdin.flush()
    outs = [p.communicate(timeout=60) for p in ps]
    assert [p.returncode for p in ps] == [0, 0], outs
    said = [r["message"]["content"] for r in transcript.tail_rows(fake.rows(row["sid"])) if r["type"] == "user"]
    assert sorted(said) == sorted(["안녕"] + [str(i) for i in range(200)])
    answers = sys.modules["fakedrv_core"].session(row["sid"])["answers"]
    assert sorted(a["rid"] for a in answers) == list(range(200))
    p = run("import sys, driver; print(driver.owner(sys.argv[1]).stop(sys.argv[1])[0])", got.id8)
    out = p.communicate(timeout=60)
    assert out[0].strip() == "True", out
    assert fake.live() == [] and sessguard.proc_start(row["pid"]) is None


# ------------------------------------------------- 등록과 싣기

def test_reg_driver_needs_marker(lazy, monkeypatch, tmp_path):
    _plugin(tmp_path / "ext", "p_drv", STUB_PLUGIN)
    env = {"WATCHDOG_PLUGIN_PATH": str(tmp_path / "ext"), "WATCHDOG_PLUGINS": "p_drv"}
    none = str(tmp_path / "none")
    assert plugin_registry.load_headless(("drivers",), env=env, plugins_dir=none) == []
    assert "DRIVER" in plugin_registry.HEADLESS_FAILED[("p_drv", "drivers")]
    monkeypatch.setattr(plugin_registry, "HEADLESS_FAILED", {})
    host = plugin_registry.Host(route=None, tables={}, check_menu=lambda m: None, add_menu=lambda m: None)
    res = [r for r in plugin_registry.load_all(host, env=env, plugins_dir=none) if r.name == "p_drv"][0]
    assert res.state == "failed" and "DRIVER" in res.reason
    assert driver.others() == ()


def test_load_all_adds_driver(lazy, monkeypatch, tmp_path):
    """콘솔 길 — `load_all` 이 넣고, 자리가 찼으면 뒤 플러그인만 끈다. 그 뒤 `others()` 는 다시 싣지 않는다."""
    for n in ("p_one", "p_two"):
        _plugin(tmp_path / "ext", n, STUB_PLUGIN, "DRIVER")
    _env(monkeypatch, tmp_path, "p_one,p_two")
    host = plugin_registry.Host(route=None, tables={}, check_menu=lambda m: None, add_menu=lambda m: None)
    res = {r.name: r for r in plugin_registry.load_all(host, plugins_dir=str(tmp_path / "none"))}
    assert res["p_one"].state == "loaded"
    assert res["p_two"].state == "failed" and "이미" in res["p_two"].reason
    monkeypatch.setattr(plugin_registry, "load_headless", lambda *a, **k: pytest.fail("다시 실었다"))
    assert driver.loaded() == ("claude", "api")


def test_load_drivers_only_runs_marked_plugins(lazy, monkeypatch, tmp_path):
    ran = tmp_path / "ran"
    _plugin(tmp_path / "ext", "p_plain", f"open({str(ran)!r}, 'w').close()\ndef register(reg):\n    pass\n")
    _plugin(tmp_path / "ext", "p_drv", STUB_PLUGIN, "DRIVER")
    _env(monkeypatch, tmp_path, "p_plain,p_drv")
    assert [d.NAME for d in driver.others()] == ["api"]
    assert not ran.exists()


def test_load_happens_once(lazy, monkeypatch, tmp_path):
    """표식 든 플러그인이 없으면 폴더 목록 읽기 한 번으로 끝난다."""
    _plugin(tmp_path / "ext", "p_plain", "def register(reg):\n    pass\n")
    _env(monkeypatch, tmp_path, "p_plain")
    calls, real = [], plugin_registry.config.enabled_plugin_dirs
    monkeypatch.setattr(plugin_registry.config, "enabled_plugin_dirs", lambda *a, **k: calls.append(1) or real(*a, **k))
    monkeypatch.setattr(plugin_registry, "load_headless", lambda *a, **k: pytest.fail("플러그인을 실었다"))
    for _ in range(50):
        assert driver.others() == ()
    assert calls == [1]


def test_concurrent_first_asks_wait(lazy, monkeypatch, tmp_path):
    """싣는 동안 물은 다른 스레드는 빈 표를 보지 않고 기다린다."""
    _plugin(tmp_path / "ext", "p_drv", "import time\ntime.sleep(0.2)\n" + STUB_PLUGIN, "DRIVER")
    _env(monkeypatch, tmp_path, "p_drv")
    got = []
    ts = [threading.Thread(target=lambda: got.append(driver.loaded())) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert got == [("claude", "api")] * 4


def test_get_says_why(lazy, monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path, "")
    (tmp_path / "ext").mkdir()
    with pytest.raises(driver.Refused, match="^구동기 「API」.*켜져 있지 않다"):
        driver.get("api")
    monkeypatch.setattr(driver, "_ready", False)
    _plugin(tmp_path / "ext", "p_drv", "raise RuntimeError('부서짐')\n", "DRIVER")
    _env(monkeypatch, tmp_path, "p_drv")
    with pytest.raises(driver.Refused, match="^구동기 「API」.*p_drv.*부서짐"):
        driver.get("api")
    with pytest.raises(driver.Refused, match="opencode"):
        driver.get("opencode")


def test_driver_is_not_promised():
    import plugin_api
    assert "driver" not in plugin_api.PROMISED_REG and plugin_registry.HEADLESS_KINDS[-1] == "drivers"


# 등록 도중 구동기를 묻는 plugin.py — 답과 거절 글을 모듈에 남긴다
ASKING_PLUGIN = STUB_PLUGIN.replace("    reg.driver(D())\n", (
    "    global seen, why\n"
    "    seen = driver.loaded()\n"
    "    try:\n"
    "        driver.get('api')\n"
    "    except driver.Refused as e:\n"
    "        why = str(e)\n"
    "    reg.driver(D())\n"))


def test_asking_while_registering_does_not_lose_the_driver(lazy, monkeypatch, tmp_path):
    """다른 종류를 싣는 중에 그 플러그인이 구동기를 물어도, 싣기가 끝난 뒤에는 실려 있다."""
    _plugin(tmp_path / "ext", "p_drv", ASKING_PLUGIN, "DRIVER")
    _env(monkeypatch, tmp_path, "p_drv")
    plugin_registry.load_headless(("batch", "pieces"), plugins_dir=str(tmp_path / "none"))
    mod = sys.modules["wdplugin_p_drv"]
    assert mod.seen == ("claude",) and "싣는 중" in mod.why
    assert driver.loaded() == ("claude", "api")
    assert driver.get("api").NAME == "api"


def test_asking_during_another_threads_load_waits(lazy, monkeypatch, tmp_path):
    """다른 스레드가 그 플러그인을 싣는 중이면 끝날 때까지 기다린다. 싣는 쪽도 등록 중에 구동기를 물으므로, 잠금이 둘이고
    차례가 엇갈리면 여기서 서로 기다린다."""
    gate = types.ModuleType("drv_gate")
    gate.started, gate.go = threading.Event(), threading.Event()
    monkeypatch.setitem(sys.modules, "drv_gate", gate)
    _plugin(tmp_path / "ext", "p_drv", "import drv_gate\ndrv_gate.started.set()\ndrv_gate.go.wait(10)\n" + ASKING_PLUGIN,
            "DRIVER")
    _env(monkeypatch, tmp_path, "p_drv")
    got = []
    loader = threading.Thread(target=plugin_registry.load_headless, args=(("batch",),), daemon=True,
                              kwargs={"plugins_dir": str(tmp_path / "none")})
    asker = threading.Thread(target=lambda: got.append(driver.loaded()), daemon=True)
    loader.start()
    assert gate.started.wait(10)
    asker.start()
    asker.join(0.3)             # 기다리지 않는 코드면 이 안에 빈 답을 들고 끝난다
    gate.go.set()
    for t in (loader, asker):
        t.join(10)
        assert not t.is_alive(), "서로 기다린다"
    assert got == [("claude", "api")] and driver.loaded() == ("claude", "api")


def test_load_all_replaces_its_own_headless_driver(lazy, monkeypatch, tmp_path):
    """콘솔에서 `load_all` 보다 먼저 구동기를 물었어도 그 플러그인이 꺼지지 않는다. 다른 플러그인은 여전히 못 넣는다."""
    _plugin(tmp_path / "ext", "p_one", STUB_PLUGIN, "DRIVER")
    _env(monkeypatch, tmp_path, "p_one")
    old = driver.get("api")
    _plugin(tmp_path / "ext", "p_two", STUB_PLUGIN, "DRIVER")
    _env(monkeypatch, tmp_path, "p_one,p_two")
    host = plugin_registry.Host(route=None, tables={}, check_menu=lambda m: None, add_menu=lambda m: None)
    res = {r.name: r for r in plugin_registry.load_all(host, plugins_dir=str(tmp_path / "none"))}
    assert res["p_one"].state == "loaded", res["p_one"].reason
    assert res["p_two"].state == "failed" and "이미" in res["p_two"].reason
    assert driver.get("api") is not old
    with pytest.raises(ValueError, match="이미"):
        driver.check([("p_one", Stub()), ("p_one", Stub())])


@pytest.mark.parametrize("console", [False, True])
def test_get_names_missing_marker(console, lazy, monkeypatch, tmp_path):
    """켰는데 표식이 없는 플러그인은 「켜져 있지 않다」가 아니라 표식을 말한다. 상관없는 플러그인은 까닭에 안 낀다."""
    _plugin(tmp_path / "ext", "p_drv", STUB_PLUGIN)
    _plugin(tmp_path / "ext", "p_other", "raise RuntimeError('상관없음')\n")
    _env(monkeypatch, tmp_path, "p_drv,p_other")
    if console:
        host = plugin_registry.Host(route=None, tables={}, check_menu=lambda m: None, add_menu=lambda m: None)
        plugin_registry.load_all(host, plugins_dir=str(tmp_path / "none"))
    with pytest.raises(driver.Refused, match="p_drv.*DRIVER") as e:
        driver.get("api")
    assert "켜져 있지 않다" not in str(e.value) and "p_other" not in str(e.value)


def test_get_names_enabled_but_not_found(lazy, monkeypatch, tmp_path):
    (tmp_path / "ext").mkdir()
    _env(monkeypatch, tmp_path, "p_gone")
    with pytest.raises(driver.Refused, match="p_gone.*못 찾았다"):
        driver.get("api")


def test_broken_loading_is_told_and_not_repeated(lazy, monkeypatch):
    """싣기가 던지면 `DriverError`(고르는 쪽에는 `Refused`)로 말하고, 잠시 동안은 다시 싣지 않고 같은 사유를 낸다."""
    calls = []

    def boom():
        calls.append(1)
        raise PermissionError("폴더를 못 읽는다")
    monkeypatch.setattr(plugin_registry, "load_drivers", boom)
    for ask in (driver.live_rows, lambda: driver.owner("abcd1234"), driver.others):
        with pytest.raises(driver.DriverError, match="폴더를 못 읽는다"):
            ask()
    with pytest.raises(driver.Refused, match="폴더를 못 읽는다"):
        driver.get("api")
    assert calls == [1]
    monkeypatch.setattr(driver, "RETRY_SEC", 0)
    with pytest.raises(driver.DriverError):
        driver.live_rows()
    assert calls == [1, 1]
    monkeypatch.setattr(plugin_registry, "load_drivers", lambda: [])
    assert driver.live_rows() == []


# ── 고르는 규칙(작업 3) ─────────────────────────────────────────────────

def _put(**values):
    conn = tracker.connect()
    try:
        for key, value in values.items():
            defaults.put(conn, f"driver.{key}", value)
    finally:
        conn.close()


@pytest.mark.parametrize("api, on, default, want", [
    (False, None, None, "claude"),
    (True, "claude", "api", "claude"),
    (True, "api", "claude", "api"),
    (True, "both", "claude", "claude"),
    (True, "both", "api", "api"),
    (False, "api", "claude", None),             # None 은 거절
    (False, "both", "api", None),
])
def test_pick(api, on, default, want, monkeypatch, tmp_path):
    if api:
        helpers.fake_driver(monkeypatch, tmp_path)
    if on:
        _put(on=on, default=default)
    if want is None:
        with pytest.raises(driver.Refused) as e:
            driver.pick()
        assert str(e.value) == "구동기 「API」 가 실리지 않아 띄우지 않았다. 플러그인을 켜거나 설정 「구동기」 를 바꾼다"
    else:
        assert driver.pick() == want


@pytest.mark.parametrize("on, want", [(None, ("claude",)), ("claude", ("claude",)), ("api", ("api",)),
                                      ("both", ("claude", "api"))])
def test_enabled_follows_setting_not_loading(on, want):
    if on:
        _put(on=on)
    assert driver.enabled() == want
    conn = tracker.connect()
    try:
        assert driver.enabled(conn) == want
    finally:
        conn.close()


def _no_db(monkeypatch):
    def boom(*a, **k):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(tracker, "connect", boom)


def test_pick_without_db(monkeypatch):
    _no_db(monkeypatch)
    assert driver.pick() == "claude"
    assert driver.enabled() == ("claude",)


def test_pick_without_db_refuses_when_two_are_loaded(fake, monkeypatch):
    _no_db(monkeypatch)
    with pytest.raises(driver.Refused, match="disk I/O error"):
        driver.pick()
    assert driver.enabled() == ("claude", "api")      # 읽는 쪽은 실린 것을 모두 본다


def test_pick_claude_never_loads(lazy, monkeypatch):
    """`driver.on` 이 Claude 면 무엇이 실렸는지 묻지 않는다 — 깨진 구동기 플러그인이 Claude 발사를 막지 않는다."""
    monkeypatch.setattr(plugin_registry, "load_drivers", lambda: (_ for _ in ()).throw(RuntimeError("깨졌다")))
    assert driver.pick() == "claude"
    _put(on="claude", default="api")
    assert driver.pick() == "claude"
    _put(on="both")
    with pytest.raises(driver.Refused, match="깨졌다"):
        driver.pick()


def test_pick_without_db_refuses_when_a_driver_failed(monkeypatch):
    _no_db(monkeypatch)
    monkeypatch.setattr(plugin_registry, "driver_failures", lambda: "apirun: 깨졌다")
    with pytest.raises(driver.Refused, match="disk I/O error"):
        driver.pick()


# ── 모델과 노력 목록 ──────────────

def test_lists_without_plugins_are_claudes():
    """플러그인이 없으면 목록도 받는 값도 지금과 차례까지 같다."""
    assert driver.model_names() == claude_run.MODELS
    assert driver.effort_names() == claude_run.EFFORT_LEVELS
    assert all(driver.model_ok(m) for m in claude_run.MODELS) and all(driver.effort_ok(e) for e in claude_run.EFFORT_LEVELS)
    assert not any(driver.model_ok(v) for v in ("fake-big", "", "-", None))
    assert not any(driver.effort_ok(v) for v in ("turbo", "", "-", None))


def test_lists_follow_enabled_drivers(fake):
    _put(on="claude")
    assert driver.model_names() == claude_run.MODELS
    _put(on="api")
    assert driver.model_names() == ("fake-small", "fake-big")
    assert driver.effort_names() == ("low", "high")
    assert driver.model_ok("opus") and driver.effort_ok("max")       # 옛 이슈의 저장값은 다시 저장할 수 있다
    _put(on="both")
    assert driver.model_names() == claude_run.MODELS + ("fake-small", "fake-big")
    assert driver.effort_names() == claude_run.EFFORT_LEVELS          # 겹치는 것은 한 번만
    assert driver.model_ok("fake-big")
    _put(on="claude")
    assert driver.model_ok("fake-big")                                # 받는 값은 켠 것이 아니라 실린 것이다


def test_step_down():
    assert driver.step_down("max", ("low", "high")) == "high"
    assert driver.step_down("medium", ("low", "high")) == "low"
    assert driver.step_down("low", ("high",)) is None
    assert driver.step_down("high", ()) is None
    assert driver.step_down("이상한", ("low",)) is None
    assert driver.step_down("minimal", ("minimal",)) == "minimal"     # 곳이 적은 값은 그대로 지난다


def test_short_limit_doubles_for_slow_efforts():
    assert [claude_run.short_limit(180, e) for e in ("", "-", *claude_run.EFFORT_LEVELS)] == [180, 180, 180, 180, 360, 360, 360]


def test_short_budget_follows_price():
    assert [claude_run.short_budget("1", m) for m in claude_run.SHORT_MODELS] == ["1", "1", "2", "4"]
    assert claude_run.short_budget("0.50", "sonnet") == "0.50" and claude_run.short_budget("0.50", "fable") == "2"
    out = {m: usageprice.rate(full, "2026-12-23").out for m, full in
           (("sonnet", "claude-sonnet-5-6"), ("opus", "claude-opus-5-6"), ("fable", "claude-fable-5-2"))}
    assert out["opus"] / out["sonnet"] == 2 and out["fable"] / out["sonnet"] == 4
    assert set(claude_run.COST) == set(claude_run.SHORT_MODELS) == set(claude_run.MODELS) | {"haiku"}


def _by_model(monkeypatch, fake, table):
    models = driver.Models(("fake-small", "fake-big"), ("low", "high"), "fake-small", table)
    monkeypatch.setattr(fake, "models", lambda: models)
    return models


def test_models_without_by_model_accept_everything():
    models = driver.Models(("a",), ("low", "high"), "a")
    assert models.by_model is None and driver.accepts(models, "a") == ("low", "high")


def test_fit_lowers_effort_to_what_the_model_accepts(fake, monkeypatch):
    models = _by_model(monkeypatch, fake, {"fake-small": ("low",)})
    assert driver.accepts(models, "fake-small") == ("low",)
    assert driver.accepts(models, "fake-big") == driver.accepts(models, "") == ("low", "high")
    assert driver.fit("api", "fake-small", "max") == ("fake-small", "low")
    assert driver.fit("api", "fake-big", "max") == ("fake-big", "high")
    assert driver.fit("api", "sonnet", "high") == ("fake-small", "low")       # 바뀐 모델에 맞춰 낮춘다
    assert driver.fit("api", "fake-big", None) == ("fake-big", None)
    _by_model(monkeypatch, fake, {"fake-small": ()})
    assert driver.fit("api", "fake-small", "max") == ("fake-small", None)


def test_claude_fit_keeps_every_level(fake):
    for effort in claude_run.EFFORT_LEVELS:
        assert driver.fit("claude", "opus", effort) == ("opus", effort)
    assert driver.fit("claude", "opus", "turbo") == ("opus", "turbo")        # 아무도 모르는 값은 build_argv 가 거절한다


def _names(use):
    return tuple(r.name for r in driver.catalog(use))


def test_catalog_session_follows_enabled_drivers(fake, monkeypatch):
    _by_model(monkeypatch, fake, {"fake-small": ("low",)})
    _put(on="claude")
    assert _names("session") == claude_run.MODELS
    _put(on="both")
    assert _names("session") == claude_run.MODELS + ("fake-small", "fake-big")
    _put(on="api")
    assert _names("session") == ("fake-small", "fake-big")
    assert driver.catalog() == (driver.Row("fake-small", "fake-small", "api", ("low",)),
                                driver.Row("fake-big", "fake-big", "api", ("low", "high")))
    for on in ("claude", "api", "both"):
        _put(on=on)
        for use in ("short", "subagent"):
            assert _names(use) == claude_run.SHORT_MODELS, (on, use)
    assert driver.catalog("short")[0] == driver.Row("haiku", "Haiku", "claude", claude_run.EFFORT_LEVELS)
    assert (driver.label("opus"), driver.label("haiku"), driver.label("fake-big"), driver.label("")) == \
        ("Opus", "Haiku", "fake-big", "")
    with pytest.raises(ValueError):
        driver.catalog("batch")


def test_short_catalog_loads_no_plugin(lazy, monkeypatch):
    monkeypatch.setattr(plugin_registry, "load_drivers", lambda: pytest.fail("플러그인을 실었다"))
    assert _names("short") == _names("subagent") == claude_run.SHORT_MODELS


def test_pick_data(fake, monkeypatch):
    _by_model(monkeypatch, fake, {"fake-small": ()})
    _put(on="both", default="api")
    data = driver.pick_data()
    assert json.loads(json.dumps(data)) == data
    assert data["levels"] == list(claude_run.EFFORT_LEVELS) and data["labels"] == driver.LABELS
    assert data["rows"][0] == ["opus", "Opus", "claude", list(claude_run.EFFORT_LEVELS)]
    assert data["rows"][-2:] == [["fake-small", "fake-small", "api", []], ["fake-big", "fake-big", "api", ["low", "high"]]]
    assert (data["pick"], data["instead"]) == ("api", "fake-small")
    _put(on="both", default="claude")
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "launch.model", "sonnet")
        data = driver.pick_data(conn)
    finally:
        conn.close()
    assert (data["pick"], data["instead"]) == ("claude", "sonnet")
    assert data["off"] == []


@pytest.mark.parametrize("on,want", [("claude", ("fake-small", "fake-big")), ("api", claude_run.MODELS), ("both", ())])
def test_pick_data_names_models_of_drivers_that_are_off(fake, on, want):
    """켜지 않은 구동기의 모델 이름 — 화면이 「목록 밖 이름」과 가른다."""
    _put(on=on, default="claude")
    assert driver.pick_data()["off"] == list(want)


def test_pick_data_of_a_plain_console_has_nothing_off():
    assert driver.pick_data()["off"] == []


def test_pick_data_without_a_driver(monkeypatch):
    _put(on="api")
    data = driver.pick_data()
    assert (data["pick"], data["instead"]) == ("", "")
    assert [r[0] for r in data["rows"]] == list(claude_run.MODELS)


def test_broken_models_keeps_claude_lists(fake, monkeypatch):
    """목록을 못 내는 구동기는 화면을 세우지 않는다 — 그 값만 안 받는다."""
    _put(on="api")
    monkeypatch.setattr(fake, "models", lambda: (_ for _ in ()).throw(RuntimeError("곳이 안 답한다")))
    assert driver.model_names() == claude_run.MODELS
    assert driver.model_ok("opus") and not driver.model_ok("fake-big")


def test_broken_plugin_keeps_claude_lists(lazy, monkeypatch):
    monkeypatch.setattr(plugin_registry, "load_drivers", lambda: (_ for _ in ()).throw(RuntimeError("깨졌다")))
    assert driver.model_ok("opus") and driver.effort_ok("high")
    assert driver.model_names() == claude_run.MODELS and not driver.model_ok("fake-big")
    assert driver.fit("claude", "opus", "high") == ("opus", "high")


def test_claude_fit_replaces_only_other_drivers_values(fake):
    """API 로 정해 둔 모델을 Claude 로 띄우면 Claude 의 기본 모델이다. 아무 구동기의 것도 아닌 값은 그대로 두어
    `build_argv` 가 거절한다."""
    assert driver.fit("claude", "fake-big", "high") == ("opus", "high")
    for model in ("sonnet", None, "", "-", "haiku-없는것"):
        assert driver.fit("claude", model, None) == (model, None), model


def test_claude_launch_of_an_api_model_uses_claude_default(fake, monkeypatch):
    _put(on="claude")
    seen = {}
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: seen.update(kw) or ("l", 0, ""))
    assert helpers._REAL_RUN_CLAUDE("안녕", "i1x1", cwd="/tmp", model="fake-big", effort="low")[1] == 0
    assert (seen["model"], seen["effort"]) == ("opus", "low")


def _issue(conn):
    return tracker.create(conn, "모델 목록 시험", size="M")


def test_tracker_accepts_loaded_drivers_models(monkeypatch, tmp_path):
    conn = tracker.connect()
    try:
        iid = _issue(conn)
        assert not tracker.update(conn, iid, launch_model="fake-big")
        helpers.fake_driver(monkeypatch, tmp_path)
        assert tracker.update(conn, iid, launch_model="fake-big", launch_effort="low")
        assert tracker.set_launch_preset(conn, iid, model="opus")
        assert not tracker.update(conn, iid, launch_model="없는것")
    finally:
        conn.close()


def test_ledger_and_preset_fields_take_fake_model(monkeypatch, tmp_path):
    import issues
    import ledger
    text = ("| " + " | ".join(ledger.COLUMNS) + " |\n|---|---|---|---|---|---|\n"
            "| #1 | 합격선 | — | watchdog:a.py | fake-big·low | 대기 |")
    assert [why for _n, why in ledger.validate(text)[1] if "모델 칸은" in why]
    assert issues.launch_preset_fields("fake-big", "")[1].startswith("발사 옵션 model 는 opus·sonnet·fable 중")
    helpers.fake_driver(monkeypatch, tmp_path)
    _put(on="both")
    assert ledger.validate(text)[1] == []
    assert issues.launch_preset_fields("fake-big", "low") == ({"launch_model": "fake-big", "launch_effort": "low"}, "")
    assert "fake-big" in issues.launch_preset_fields("없는것", "")[1]


def test_edit_form_keeps_stored_claude_model_when_api_only(fake):
    """API 만 고른 관제소에서 옛 이슈를 저장해도 저장값이 「정하지 않음」으로 지워지지 않는다."""
    import issues
    conn = tracker.connect()
    try:
        iid = _issue(conn)
        assert tracker.set_launch_preset(conn, iid, model="opus", effort="max")
    finally:
        conn.close()
    _put(on="api")
    code, html = issues.render_issue_detail("t", iid, agents=[])
    assert code == 200
    model, effort = (re.split(f'<select name="{n}"[^>]*>', html)[1].split("</select>")[0] for n in ("launch_model", "launch_effort"))
    assert '<option value="opus" selected>' in model and '<option value="fake-big">' in model and "sonnet" not in model
    assert '<option value="max" selected>' in effort and '<option value="low">' in effort and "medium" not in effort


def test_plain_page_lists_other_drivers_models(fake):
    import plainpage
    conn = tracker.connect()
    try:
        _put(on="claude")
        alone, first, _src = plainpage._models(conn)
        assert [(r.name, r.label, r.driver) for r in alone] == [("opus", "Opus", "claude"), ("sonnet", "Sonnet", "claude"), ("fable", "Fable", "claude")]
        assert first[0] in [r.name for r in alone]
        api = list(driver.catalog("session", conn))
        assert api == alone                                                # 켜지 않은 구동기의 모델은 안 선다
        _put(on="both")
        rows = plainpage._models(conn)[0]
        assert rows[:3] == alone and [(r.name, r.label) for r in rows[3:]] == [("fake-small", "fake-small"), ("fake-big", "fake-big")]
        html = plainpage.render_page("t", q={})
        assert '"fake-big","fake-big","api",["low","high"]' in html and re.search(r'data-model="fake-big"[^>]*>.*?<span class="pc-l">fake-big <span class="c-mut">API<', html, re.S)
        _put(on="api")
        rows, first, _src = plainpage._models(conn)
        assert [r.name for r in rows] == ["fake-small", "fake-big"] and first[0] == "fake-small"
    finally:
        conn.close()


def test_coord_handover_cli_checks_loaded_drivers(monkeypatch, tmp_path):
    cli = runpy.run_path(os.path.join(ROOT, "bin", "coord-handover"), run_name="coord_handover_cli")
    assert cli["parse_args"](["x", "--model", "fake-big"]) is None
    assert cli["parse_args"](["x", "--model", "opus"]) == {"model": "opus", "effort": ""}
    helpers.fake_driver(monkeypatch, tmp_path)
    assert cli["parse_args"](["x", "--model", "fake-big", "--effort", "low"]) == {"model": "fake-big", "effort": "low"}


def test_broken_models_leaves_a_line(fake, monkeypatch, capsys):
    monkeypatch.setattr(fake, "models", lambda: (_ for _ in ()).throw(RuntimeError("곳이 안 답한다")))
    capsys.readouterr()
    assert not driver.model_ok("fake-big")
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "API" in err and "곳이 안 답한다" in err


def test_broken_plugin_leaves_a_line(lazy, monkeypatch, capsys):
    monkeypatch.setattr(plugin_registry, "load_drivers", lambda: (_ for _ in ()).throw(RuntimeError("깨졌다")))
    assert not driver.model_ok("fake-big")
    assert "[driver]" in capsys.readouterr().err
