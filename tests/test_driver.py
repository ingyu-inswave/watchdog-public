"""구동기 자리와 계약(이슈 #20632) — `driver`, 등록 종류 `drivers`, 가짜 구동기."""
import json
import os
import runpy
import sqlite3
import subprocess
import sys
import threading
import types

import pytest

import claude_run
import defaults
import dispatch
import driver
import helpers
import peersock
import permask
import plugin_registry
import sessguard
import tracker
import transcript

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
    assert [m for m in driver.METHODS if not callable(getattr(d, m, None))] == []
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


def test_agent_row_matches_cli_shape(fake):
    got, row = _start(fake)
    a = driver.agent_row(row)
    cli = claude_run.parse_agents(json.dumps([{"id": got.id8, "sessionId": row["sid"], "name": row["name"],
                                               "kind": "background", "cwd": "/tmp", "state": "working", "status": "idle",
                                               "pid": row["pid"], "startedAt": row["started_at"]}]))[0]
    assert a == cli
    fake.stop(got.id8)
    done = driver.agent_row(driver.live_rows(ended=True)[0])
    assert done["pid"] == "" and claude_run.finished([done]) == [done]


# ------------------------------------------------- 가짜 구동기

def test_fake_round_trip(fake):
    got, row = _start(fake, model="fake-big", effort="high")
    sid = row["sid"]
    assert got.id8 == sid[:8] and row["kind"] == "bg" and os.path.isfile(row["sock"])
    assert sessguard.proc_start(row["pid"]) == row["proc_start"]
    assert claude_run.RESUME_SID_RE.match(sid)
    assert driver.live_rows() == [row]
    fake.send(row["sock"], "둘째", timeout=1)
    rows = transcript.tail_rows(fake.rows(sid))
    assert [r["type"] for r in rows[-3:]] == ["user", "assistant", "system"] and rows[-1]["subtype"] == "turn_duration"
    assert [t["last_say"] for t in transcript.turns(rows)] == ["받았다: 안녕", "받았다: 둘째"]
    assert fake.row_names() == {sid}
    for x in (sid, got.id8, row["sock"]):
        assert driver.owner(x) is fake
    assert not fake.owns(driver.new_sid()) and not fake.owns("../../etc") and not fake.owns("/x/%s.sock" % got.id8)
    assert fake.stop(got.id8)[0] is True
    assert fake.live() == [] and sessguard.proc_start(row["pid"]) is None and not os.path.exists(row["sock"])
    ended = driver.live_rows(ended=True)
    assert [(r["sid"], r["pid"], r["state"]) for r in ended] == [(sid, 0, "done")]
    assert fake.owns(sid) and fake.owns(got.id8) and fake.owns(row["sock"])
    with pytest.raises(driver.DriverError, match="끝났다"):
        fake.send(row["sock"], "셋째", timeout=1)
    assert fake.resume(sid, "다시", "/tmp") == (True, "가짜 구동기가 이어 띄웠다", got.id8, "")
    assert [r["sid"] for r in driver.live_rows()] == [sid]


def test_fake_row_has_registry_columns(fake, tmp_path, monkeypatch):
    """가짜 행은 Claude 등록부 행과 칸이 같고 `state` 만 더 있다."""
    reg = tmp_path / "claude-sessions"
    reg.mkdir()
    (reg / "1.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": driver.new_sid()}))
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(reg))
    _got, row = _start(fake)
    assert set(row) - {"state"} == set(sessguard.registry_rows()[0])
    assert set(driver.get("claude").live()[0]) == set(row)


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


def test_fake_closes_every_finished_turn(fake):
    """끝난 턴에는 끝 줄이 있고, 권한 답을 기다리거나 바쁜 턴은 열려 있다 — 화면이 끝 줄 없는 턴을 끊긴 것으로 읽는다."""
    got, row = _start(fake)
    path = fake.rows(row["sid"])

    def closed():
        return [t["end"] is not None and not t["superseded"] for t in transcript.turns(transcript.tail_rows(path))]
    assert closed() == [True]
    fake.send(row["sock"], "권한 하나")
    assert closed() == [True, False]
    rid = sys.modules["fakedrv_core"].session(row["sid"])["asks"][0]
    fake.answer(row["sid"], rid, "allow", "", None)
    assert closed() == [True, True]
    fake.send(row["sock"], "바쁘게")
    assert closed() == [True, True, False]
    fake.send(row["sock"], "다음")
    assert closed() == [True] * 4


def test_fake_killed_from_outside(fake):
    """밖에서 죽은 세션은 소켓을 남기지 않고, 이어 띄우면 옛 권한 요청에 막혀 있지 않다."""
    got, row = _start(fake, "권한 하나")
    assert row["state"] == "blocked"
    assert sys.modules["fakedrv_core"]._kill(row["pid"], row["proc_start"])
    assert fake.live() == []
    assert not os.path.exists(row["sock"])
    assert fake.resume(row["sid"], "이어서", "/tmp").ok
    back, = fake.live()
    assert back["state"] == "working" and os.path.exists(back["sock"])
    with tracker.connect() as conn:
        assert not [r for r in permask.open_rows(conn) if r["session_id"] == row["sid"]]


def test_fake_start_failure_is_told(fake, monkeypatch):
    monkeypatch.setattr(sys.modules["fakedrv_core"], "_spawn", lambda: (_ for _ in ()).throw(OSError("못 띄움")))
    got = fake.start("안녕", "i1x1")
    assert got.rc != 0 and "못 띄움" in got.out and got.id8 == ""
    assert fake.live(ended=True) == []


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
    _put(on="both", default="claude")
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
    model, effort = (html.split(f'<select name="{n}">')[1].split("</select>")[0] for n in ("launch_model", "launch_effort"))
    assert '<option value="opus" selected>' in model and '<option value="fake-big">' in model and "sonnet" not in model
    assert '<option value="max" selected>' in effort and '<option value="low">' in effort and "medium" not in effort


def test_plain_page_lists_other_drivers_models(fake):
    import plainpage
    conn = tracker.connect()
    try:
        _put(on="claude")
        alone, first, _src = plainpage._models(conn)
        assert alone == ([first] if first not in plainpage.MODELS else []) + list(plainpage.MODELS)
        _put(on="both")
        assert plainpage._models(conn)[0] == alone + [("fake-small", ""), ("fake-big", "")]
        _put(on="api")
        rows, first, _src = plainpage._models(conn)
        assert rows == [first, ("fake-small", ""), ("fake-big", "")]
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
