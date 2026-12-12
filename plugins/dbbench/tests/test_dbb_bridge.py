"""다리와 줄 주고받기(이슈 #20183 설계 4.4·4.5) — 대역(`dbb_fake.FakeProc`)만 쓴다. JVM 을 띄우지 않는다."""
import json
import os
import re
import subprocess
import sys
import threading
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dbb_bridge  # noqa: E402
from dbb_fake import FakeProc, default_handler, fail, ok  # noqa: E402

ALL = frozenset(("oracle", "mariadb", "mysql", "postgresql", "mssql", "db2"))
SECRET = "s3" + "cret-zz"
SQL = "SELECT 'marker-sql-9'"
PG = {"url": "jdbc:postgresql://h:5432/db", "user": "u", "secret": SECRET, "props": {}, "engine": "postgresql"}


@pytest.fixture(autouse=True)
def _dir(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_DBBENCH_DIR", str(tmp_path / "dbb"))


class Spawner:
    """spawn 대역 — 부를 때마다 새 FakeProc(handler 는 그 대역을 받는다)."""

    def __init__(self, handler=None, **fake_kw):
        self.handler = handler
        self.fake_kw = fake_kw
        self.fakes = []

    def __call__(self):
        h = self.handler
        fake = FakeProc((lambda req: h(fake, req)) if h else None, **self.fake_kw)
        self.fakes.append(fake)
        return fake


def _bridge(spawn, **kw):
    kw.setdefault("problem", lambda engines: None)
    kw.setdefault("engines_ready", lambda: ALL)
    kw.setdefault("idle_every", 0)
    return dbb_bridge.Bridge(spawn, **kw)


def _until(pred, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return pred()


def _ops(fake, op):
    return [r for r in fake.requests if r.get("op") == op]


def _run(fn):
    box = {}

    def go():
        try:
            box["value"] = fn()
        except Exception as e:      # noqa: BLE001 — 시험이 꺼내 본다
            box["error"] = e

    t = threading.Thread(target=go, daemon=True)
    t.start()
    return t, box


def test_fake_ping_speaks_current_version():
    [(delay, resp)] = default_handler({"id": 3, "op": "ping"})
    assert delay == 0 and resp["ok"] is True and resp["tx_pending"] is False
    assert resp["result"]["version"] == dbb_bridge.BRIDGE_VERSION


def test_ready_needs_ping_and_ids_pair_out_of_order():
    held = []

    def handler(fake, req):
        if req["op"] != "query":
            return [(0, ok(req))]
        if not held:
            held.append(req)
            return []
        return [(0, ok(req, n=req["n"])), (0.2, ok(held[0], n=held[0]["n"]))]

    sp = Spawner(handler)
    b = _bridge(sp)
    t1, box1 = _run(lambda: b.call("query", conn_id="c1", conn=PG, n=1))
    assert _until(lambda: sp.fakes and _ops(sp.fakes[0], "query"))
    t2, box2 = _run(lambda: b.call("query", conn_id="c2", conn=PG, n=2))
    t1.join(3)
    t2.join(3)
    assert sp.fakes[0].requests[0]["op"] == "ping"
    assert box1["value"]["result"] == {"n": 1}
    assert box2["value"]["result"] == {"n": 2}
    first, second = _ops(sp.fakes[0], "query")
    assert first["id"] < second["id"]
    b.stop()


def test_same_connection_lines_go_out_in_id_order():
    sp = Spawner()
    b = _bridge(sp, wall_ms=lambda: 1_000_000)
    for exec_ms in (1000, 2000, 3000):
        assert b.call("schemas", conn_id="c1", conn=PG, exec_ms=exec_ms)["ok"] is True
    reqs = _ops(sp.fakes[0], "schemas")
    assert [r["id"] for r in reqs] == sorted(r["id"] for r in reqs)
    assert [r["deadline"] for r in reqs] == [1_001_000, 1_002_000, 1_003_000]
    assert all(r["conn_id"] == "c1" and r["conn"]["engine"] == "postgresql" for r in reqs)
    b.stop()


def test_late_answer_lands_in_late_table():
    def handler(fake, req):
        if req["op"] == "cancel":
            return [(0, ok(req, state="running"))]
        return [(0.5, ok(req, rows=[]))]

    sp = Spawner(handler)
    b = _bridge(sp, grace_ms=50)
    with pytest.raises(dbb_bridge.BridgeTimeout) as ei:
        b.call("query", conn_id="c1", conn=PG, exec_ms=50, sql="SELECT 1")
    rid = ei.value.req_id
    assert _until(lambda: _ops(sp.fakes[0], "cancel"), 1.0)
    cancels = _ops(sp.fakes[0], "cancel")
    assert [c["req_id"] for c in cancels] == [rid]
    assert _until(lambda: rid in b.late(), 1.0)
    assert b.late()[rid]["result"] == {"rows": []}
    assert cancels[0]["id"] not in b.late()          # 떠난 cancel 의 답은 버린다
    b.stop()


def test_cancel_targets_one_id_and_queue_keeps_order():
    held = []

    def handler(fake, req):
        if req["op"] == "cancel":
            out = [(0, ok(req, state="running")), (0, fail(held[0], "취소됐다", sql_state="57014"))]
            out += [(0, ok(r, n=r["n"])) for r in held[1:]]
            return out
        held.append(req)                   # 같은 연결 큐 — A 가 끝날 때까지 B·C 는 줄 선다
        return []

    sp = Spawner(handler)
    b = _bridge(sp)
    ids = {}
    runs = {}
    for name in "ABC":
        runs[name] = _run(lambda name=name: b.call("query", conn_id="c1", conn=PG, n=name,
                                                    on_id=lambda i, name=name: ids.__setitem__(name, i)))
        assert _until(lambda name=name: name in ids and len(held) == "ABC".index(name) + 1)
    res = b.cancel(ids["A"])
    assert res["result"]["state"] == "running"
    for t, _ in runs.values():
        t.join(3)
    assert [c["req_id"] for c in _ops(sp.fakes[0], "cancel")] == [ids["A"]]
    assert runs["A"][1]["value"]["ok"] is False
    assert runs["B"][1]["value"]["result"] == {"n": "B"}
    assert runs["C"][1]["value"]["result"] == {"n": "C"}
    assert ids["A"] < ids["B"] < ids["C"]
    b.stop()


def test_cancel_without_bridge_is_none_and_does_not_spawn():
    sp = Spawner()
    b = _bridge(sp)
    assert b.cancel(7)["result"]["state"] == "none"
    assert sp.fakes == []


def test_line_over_cap_kills_bridge_and_fails_waiters():
    def handler(fake, req):
        return [(0, b'{"id":%d,"ok":true,"result":{"x":"' % req["id"] + b"a" * 4096 + b'"}}\n')]

    sp = Spawner(handler)
    b = _bridge(sp, line_cap=1024)
    with pytest.raises(dbb_bridge.BridgeDead, match="상한"):
        b.call("query", conn_id="c1", conn=PG, sql="SELECT 1")
    assert _until(lambda: sp.fakes[0].poll() is not None)
    assert not b.alive()


def test_non_json_line_is_bridge_failure():
    sp = Spawner(lambda fake, req: [(0, b"not json\n")])
    b = _bridge(sp)
    with pytest.raises(dbb_bridge.BridgeDead, match="JSON"):
        b.call("schemas", conn_id="c1", conn=PG)
    assert _until(lambda: sp.fakes[0].poll() is not None)


def test_dead_bridge_fails_waiters_and_next_call_respawns():
    def handler(fake, req):
        if len(sp.fakes) == 1:
            fake.stderr_lines(["java.lang.OutOfMemoryError: Java heap space"])
            time.sleep(0.05)
            fake.die()
            return []
        return default_handler(req)

    sp = Spawner(handler)
    b = _bridge(sp)
    with pytest.raises(dbb_bridge.BridgeDead, match="다리가 끝났다"):
        b.call("query", conn_id="c1", conn=PG, sql="SELECT 1")
    res = b.call("query", conn_id="c1", conn=PG, sql="SELECT 1")
    assert res["ok"] is True
    assert len(sp.fakes) == 2
    assert _ops(sp.fakes[1], "query")
    b.stop()


def test_ready_timeout_kills_and_raises():
    sp = Spawner(answer_ping=False)
    b = _bridge(sp, ready_ms=200)
    with pytest.raises(dbb_bridge.BridgeDead, match="준비되지 않았다"):
        b.call("schemas", conn_id="c1", conn=PG)
    assert sp.fakes[0].poll() is not None
    assert _ops(sp.fakes[0], "schemas") == []


def test_stderr_is_drained_and_tail_kept():
    lines = [f"line {i:04d} " + "x" * 40 for i in range(2000)]

    def handler(fake, req):
        fake.stderr_lines(lines)           # 100KiB 남짓 — 파이프(64KiB)를 안 비우면 여기서 막힌다
        return [(0, ok(req))]

    sp = Spawner(handler)
    b = _bridge(sp)
    assert b.call("schemas", conn_id="c1", conn=PG, exec_ms=3000)["ok"] is True
    assert _until(lambda: b.stderr_tail()[-1:] == lines[-1:])
    assert b.stderr_tail() == lines[-20:]
    b.stop()


def test_idle_check_stops_after_idle():
    now = [0.0]
    sp = Spawner()
    b = _bridge(sp, idle_sec=1, clock=lambda: now[0])
    b.call("schemas", conn_id="c1", conn=PG)
    now[0] = 0.5
    assert b.idle_check() is False
    now[0] = 2.5
    assert b.idle_check() is True
    assert _until(lambda: sp.fakes[0].stdin_closed)
    assert not b.alive()

    held = []
    sp.handler = lambda fake, req: held.append(req) or []
    t, box = _run(lambda: b.call("schemas", conn_id="c1", conn=PG))
    assert _until(lambda: held)
    now[0] = 100.0
    assert b.idle_check() is False          # 진행 중이면 안 내린다
    b.stop()
    t.join(3)
    assert isinstance(box["error"], dbb_bridge.BridgeDead)
    assert len(sp.fakes) == 2


def test_secret_and_sql_never_reach_stderr_tail():
    def handler(fake, req):
        fake.stderr_lines(["[dbbench] 다리 시작", "op 실패: java.sql.SQLException"])
        if len(sp.fakes) == 2:
            fake.die()
            return []
        return [(0, ok(req, rows=[[1]]))]

    sp = Spawner(handler)
    b = _bridge(sp)
    assert b.call("query", conn_id="c1", conn=PG, sql=SQL)["ok"] is True
    b.stop()
    with pytest.raises(dbb_bridge.BridgeDead) as ei:
        b.call("query", conn_id="c1", conn=PG, sql=SQL)
    assert _until(lambda: len(b.stderr_tail()) >= 4)
    text = "\n".join(b.stderr_tail()) + "\n" + str(ei.value)
    assert SECRET not in text and "marker-sql-9" not in text
    assert any(SECRET in str(r.get("conn")) for r in sp.fakes[0].requests)   # 비밀은 stdin 으로만 갔다


def test_install_problem_refuses_spawn_for_that_engine():
    seen = []

    def problem(engines):
        seen.append(tuple(engines))
        return "다리 판이 맞지 않는다(설치본 '0', 필요 '1'). 설치 명령을 돌린다"

    sp = Spawner()
    b = _bridge(sp, problem=problem)
    my = {**PG, "engine": "mysql"}
    with pytest.raises(dbb_bridge.BridgeUnavailable, match="다리 판이 맞지 않는다"):
        b.call("schemas", conn_id="c1", conn=my)
    assert seen == [("mysql",)]
    assert sp.fakes == []


def test_engine_installed_later_respawns_bridge():
    ready = {"postgresql"}
    checks = []

    def problem(engines):
        checks.append(tuple(engines))
        return None if set(engines) <= ready else "드라이버 jar 가 없다: mysql-connector-j-8.4.0.jar"

    sp = Spawner()
    b = _bridge(sp, problem=problem, engines_ready=lambda: frozenset(ready))
    my = {**PG, "engine": "mysql"}
    assert b.call("schemas", conn_id="p1", conn=PG)["ok"] is True
    with pytest.raises(dbb_bridge.BridgeUnavailable, match="jar 가 없다"):
        b.call("schemas", conn_id="m1", conn=my)
    assert b.alive() and len(sp.fakes) == 1           # 막힌 엔진 때문에 산 다리를 내리지 않는다

    ready.add("mysql")                                # 설치 명령이 mysql jar 를 깔았다
    assert b.call("schemas", conn_id="m1", conn=my)["ok"] is True
    assert len(sp.fakes) == 2
    assert sp.fakes[0].stdin_closed                   # 옛 다리는 EOF 로 내렸다(다리가 롤백한다)
    assert _ops(sp.fakes[1], "schemas")[0]["conn"]["engine"] == "mysql"
    assert all(r["conn"]["engine"] == "postgresql" for r in _ops(sp.fakes[0], "schemas"))

    assert b.call("schemas", conn_id="p1", conn=PG)["ok"] is True
    assert len(sp.fakes) == 2                         # 실린 엔진은 다시 띄우지 않는다
    assert checks == [("postgresql",), ("mysql",), ("mysql",)]
    b.stop()


class _Trickle:
    """한 번에 7바이트만 쓰는 stdin 감싸개 — raw 파이프의 짧은 쓰기 흉내."""

    def __init__(self, inner):
        self.inner = inner

    def write(self, data):
        return self.inner.write(bytes(data[:7]))

    def flush(self):
        self.inner.flush()

    def close(self):
        self.inner.close()


class _Broken:
    """쓰기마다 BrokenPipeError 인 stdin — 다리가 끝났는데 읽는 스레드가 아직 EOF 를 못 본 틈."""

    def write(self, data):
        raise BrokenPipeError(32, "Broken pipe")

    def flush(self):
        pass

    def close(self):
        pass


def test_partial_stdin_write_is_completed():
    fakes = []

    def spawn():
        fake = FakeProc()
        fake.stdin = _Trickle(fake.stdin)
        fakes.append(fake)
        return fake

    b = _bridge(spawn, ready_ms=1000)
    res = b.call("schemas", conn_id="c1", conn=PG, exec_ms=2000, note="가" * 300)
    assert res["ok"] is True
    assert _ops(fakes[0], "schemas")[0]["note"] == "가" * 300
    b.stop()


def test_write_all_refuses_zero_or_none_write():
    class Stuck:
        def __init__(self, n):
            self.n = n

        def write(self, data):
            return self.n

    for n in (0, None):
        with pytest.raises(BrokenPipeError):
            dbb_bridge._write_all(Stuck(n), b"abc")


def test_stop_wait_outlasts_bridge_drain_and_cleanup():
    with open(os.path.join(_PLUGIN, "jdbc", "DbBridge.java"), encoding="utf-8") as f:
        src = f.read()
    drain = int(re.search(r"EOF_DRAIN_MS = (\d+)", src).group(1))
    shutdown = int(re.search(r"SHUTDOWN_MS = (\d+)", src).group(1))
    assert dbb_bridge.STOP_WAIT_SEC * 1000 >= drain + shutdown + 5000


def test_respawn_for_new_engine_refused_while_tx_held():
    ready = {"postgresql"}
    held = [True]
    parked = []

    def problem(engines):
        return None if set(engines) <= ready else "드라이버 jar 가 없다: mysql-connector-j-8.4.0.jar"

    def handler(fake, req):
        if req.get("note") == "park":            # 답을 미룬다 — 다음 release 요청이 함께 낸다
            parked.append(req)
            return []
        if req.get("note") == "release":
            return [(0, ok(parked[0])), (0, ok(req))]
        return default_handler(req)

    sp = Spawner(handler)
    b = _bridge(sp, problem=problem, engines_ready=lambda: frozenset(ready), hold=lambda: held[0])
    my = {**PG, "engine": "mysql"}
    assert b.call("schemas", conn_id="p1", conn=PG)["ok"] is True

    ready.add("mysql")
    with pytest.raises(dbb_bridge.BridgeUnavailable) as ei:
        b.call("schemas", conn_id="m1", conn=my)
    assert str(ei.value) == dbb_bridge.RESPAWN_HELD_MSG
    assert len(sp.fakes) == 1 and b.alive()
    assert not sp.fakes[0].stdin_closed                # 반영 대기를 쥔 다리를 내리지 않았다

    held[0] = False
    t, box = _run(lambda: b.call("schemas", conn_id="p2", conn=PG, note="park"))
    assert _until(lambda: parked)
    with pytest.raises(dbb_bridge.BridgeUnavailable) as ei:   # 다른 요청이 도는 중(_inflight == 2)
        b.call("schemas", conn_id="m1", conn=my)
    assert str(ei.value) == dbb_bridge.RESPAWN_HELD_MSG
    assert len(sp.fakes) == 1 and not sp.fakes[0].stdin_closed
    assert b.call("schemas", conn_id="p1", conn=PG, note="release")["ok"] is True
    t.join(3)
    assert box["value"]["ok"] is True

    assert b.call("schemas", conn_id="m1", conn=my)["ok"] is True
    assert len(sp.fakes) == 2
    assert sp.fakes[0].stdin_closed
    b.stop()


def test_idle_check_waits_while_tx_held():
    now = [0.0]
    held = [True]
    sp = Spawner()
    b = _bridge(sp, idle_sec=1, clock=lambda: now[0], hold=lambda: held[0])
    b.call("schemas", conn_id="c1", conn=PG)
    now[0] = 100.0
    assert b.idle_check() is False
    assert b.alive() and not sp.fakes[0].stdin_closed
    held[0] = False
    assert b.idle_check() is True
    assert _until(lambda: sp.fakes[0].stdin_closed)


def test_late_answer_calls_on_late():
    def handler(fake, req):
        if req["op"] == "cancel":
            return [(0, ok(req, state="running"))]
        return [(0.5, ok(req, rows=[]))]

    seen = []
    sp = Spawner(handler)
    b = _bridge(sp, grace_ms=50, on_late=seen.append)
    with pytest.raises(dbb_bridge.BridgeTimeout) as ei:
        b.call("query", conn_id="c1", conn=PG, exec_ms=50, sql="SELECT 1")
    rid = ei.value.req_id
    assert _until(lambda: seen, 1.0)
    assert seen[0]["id"] == rid
    assert rid in b.late()                             # 늦은 표에 든 뒤 알린다
    assert [r["id"] for r in seen] == [rid]            # 떠난 cancel 의 답은 알리지 않는다
    b.stop()


def test_on_late_error_does_not_stop_reader():
    def boom(resp):
        raise RuntimeError("tx 쪽 결함")

    def handler(fake, req):
        if req["op"] == "cancel":
            return [(0, ok(req, state="running"))]
        if req.get("sql") == "SLOW":
            return [(0.3, ok(req, rows=[]))]
        return default_handler(req)

    sp = Spawner(handler)
    b = _bridge(sp, grace_ms=50, on_late=boom)
    with pytest.raises(dbb_bridge.BridgeTimeout) as ei:
        b.call("query", conn_id="c1", conn=PG, exec_ms=50, sql="SLOW")
    assert _until(lambda: ei.value.req_id in b.late(), 1.0)
    assert b.call("schemas", conn_id="c1", conn=PG)["ok"] is True
    assert len(sp.fakes) == 1
    b.stop()


def test_unexpected_death_calls_on_dead_but_stop_does_not():
    dead = []
    now = [0.0]

    def handler(fake, req):
        if req["op"] == "die":
            fake.die()
            return []
        if req["op"] == "big":
            return [(0, b'{"id":%d,"ok":true,"result":{"x":"' % req["id"] + b"a" * 4096 + b'"}}\n')]
        return default_handler(req)

    sp = Spawner(handler)
    b = _bridge(sp, line_cap=1024, idle_sec=1, clock=lambda: now[0], on_dead=lambda: dead.append(1))
    with pytest.raises(dbb_bridge.BridgeDead):
        b.call("die", conn_id="c1", conn=PG)
    assert _until(lambda: len(dead) == 1)

    assert b.call("schemas", conn_id="c1", conn=PG)["ok"] is True
    assert len(sp.fakes) == 2
    b.stop()
    assert not _until(lambda: len(dead) > 1, 0.6)      # 일부러 내린 다리는 알리지 않는다

    assert b.call("schemas", conn_id="c1", conn=PG)["ok"] is True
    now[0] = 100.0
    assert b.idle_check() is True
    assert not _until(lambda: len(dead) > 1, 0.6)      # 쉼 내리기도 알리지 않는다

    with pytest.raises(dbb_bridge.BridgeDead, match="상한"):
        b.call("big", conn_id="c1", conn=PG)
    assert _until(lambda: len(dead) == 2)
    assert len(sp.fakes) == 4
    b.stop()


def test_on_dead_runs_before_waiters_wake():
    """깨어난 쓰기 요청이 제 수를 줄이기 전에 on_dead 가 그 연결을 봐야 한다 — on_dead 안에서 걸린 요청은 아직 안 끝났다."""
    def handler(fake, req):
        if req["op"] == "die":
            time.sleep(0.05)
            fake.die()
        return [] if req["op"] in ("die", "schemas") else default_handler(req)   # schemas 는 답 없이 걸어 둔다

    sp = Spawner(handler)
    snap = []

    def on_dead():
        snap.append(_until(lambda: "error" in box, 0.3))     # 틀린 차례면 여기서 이미 깨어나 있다

    b = _bridge(sp, on_dead=on_dead)
    t, box = _run(lambda: b.call("schemas", conn_id="c2", conn=PG))
    assert _until(lambda: sp.fakes and _ops(sp.fakes[0], "schemas"))
    with pytest.raises(dbb_bridge.BridgeDead):
        b.call("die", conn_id="c1", conn=PG)
    t.join(3)
    assert snap == [False]
    assert isinstance(box["error"], dbb_bridge.BridgeDead)


def test_death_seen_first_by_next_call_still_calls_on_dead_once():
    dead = []
    sp = Spawner()
    b = _bridge(sp, on_dead=lambda: dead.append(1))
    assert b.call("schemas", conn_id="c1", conn=PG)["ok"] is True
    first = sp.fakes[0]
    first.returncode = 1                               # 끝났는데 읽는 스레드는 아직 EOF 를 못 봤다
    first._exited.set()
    assert b.call("schemas", conn_id="c1", conn=PG)["ok"] is True
    assert len(sp.fakes) == 2
    first._finish(1)                                   # 이제 EOF 가 읽는 스레드에 닿는다
    assert _until(lambda: len(dead) == 1)

    real_stdin = sp.fakes[1].stdin                     # 쥐고 있어야 한다 — 버리면 GC 가 닫아 대역이 EOF 로 먼저 끝난다
    sp.fakes[1].stdin = _Broken()                      # 줄 쓰기에서 처음 안다
    with pytest.raises(dbb_bridge.BridgeDead, match="쓰지 못했다"):
        b.call("schemas", conn_id="c1", conn=PG)
    assert _until(lambda: len(dead) == 2)
    assert not _until(lambda: len(dead) > 2, 0.6)      # 한 번만
    b.stop()
    real_stdin.close()


def test_startup_failure_does_not_call_on_dead():
    dead = []
    b = _bridge(Spawner(answer_ping=False), ready_ms=200, on_dead=lambda: dead.append(1))
    with pytest.raises(dbb_bridge.BridgeDead, match="준비되지 않았다"):
        b.call("schemas", conn_id="c1", conn=PG)

    def spawn_dying():
        fake = FakeProc()
        fake.die()
        return fake

    b2 = _bridge(spawn_dying, ready_ms=1000, on_dead=lambda: dead.append(2))
    with pytest.raises(dbb_bridge.BridgeDead, match="준비되지 않았다"):
        b2.call("schemas", conn_id="c1", conn=PG)
    assert not _until(lambda: dead, 0.6)


def test_pid_is_the_current_process_pid():
    fakes = []

    def spawn():
        fake = FakeProc()
        fake.pid = 4321 + len(fakes)
        fakes.append(fake)
        return fake

    b = _bridge(spawn)
    assert b.pid() is None
    b.call("schemas", conn_id="c1", conn=PG)
    assert b.pid() == 4321
    b.stop()
    assert b.pid() is None
    assert _bridge(Spawner()).pid() is None


def test_spawn_jvm_argv_has_no_secret(monkeypatch):
    seen = {}

    def popen(argv, **kw):
        seen["argv"], seen["kw"] = argv, kw
        return "proc"

    monkeypatch.setattr(subprocess, "Popen", popen)
    assert dbb_bridge.spawn_jvm("/j/bin/java", "/c:/l/a.jar") == "proc"
    assert seen["argv"] == ["/j/bin/java", "-Xmx512m", "-XX:+UseSerialGC", "-Dfile.encoding=UTF-8",
                            "-cp", "/c:/l/a.jar", "DbBridge"]
    assert seen["kw"]["stdin"] is subprocess.PIPE and seen["kw"]["stdout"] is subprocess.PIPE
    assert seen["kw"]["stderr"] is subprocess.PIPE and seen["kw"]["bufsize"] == 0


def test_audit_log_and_error_response_carry_no_secret_or_sql(monkeypatch):
    """콘솔 라우트 표를 지나 `query` 와 실패하는 `test` 를 보낸다 — 감사 로그·응답 본문·stderr 끝 줄 어디에도 비밀과 SQL 이 없다."""
    import console
    import dbb_api
    import dbb_drivers
    import dbb_sql
    import helpers

    token = "tok-dbbench-audit"
    monkeypatch.setattr(console, "_read_token", lambda: token)

    def handler(fake, req):
        fake.stderr_lines([f"op {req['op']}"])
        if req["op"] == "test":
            return [(0, fail(req, "denied " + SECRET))]
        if req["op"] == "query":                   # 결과 행은 SQL 을 되울리지 않는다
            return [(0, ok(req, columns=[{"name": "c", "type": "text", "numeric": False}], rows=[["v"]],
                           truncated=False, truncated_reason=None, warnings=[]))]
        return [(0, ok(req))]

    sp = Spawner(handler)
    b = _bridge(sp)
    dbb_api.reset_bridge()
    monkeypatch.setattr(dbb_api, "get_bridge", lambda: b)
    monkeypatch.setattr(dbb_drivers, "engine_status",
                        lambda env=None: {e: {"ready": True, "version": "", "source": "", "hint": ""} for e in dbb_sql.ENGINES})
    code, body, _ct = dbb_api.conn_save("/dbbench/api/conn-save", {
        "name": ["pg"], "engine": ["postgresql"], "host": ["db.example"], "user": ["u"], "secret": [SECRET]})
    assert code == 200
    cid = json.loads(body)["conn"]["id"]
    with helpers.LiveConsole() as c:
        st1, _l, body1 = c.post("/dbbench/api/query", {"id": cid, "sql": SQL}, token=token)
        st2, _l, body2 = c.post("/dbbench/api/test", {"id": cid}, token=token)
    assert st1 == 200 and json.loads(body1)["rows"] == [["v"]]
    assert st2 == 400 and "***" in json.loads(body2)["error"]
    assert _until(lambda: open(console.OPS_LOG, encoding="utf-8").read().count("/dbbench/api/") >= 2)
    log = open(console.OPS_LOG, encoding="utf-8").read()
    tail = "\n".join(b.stderr_tail())
    for where in (log, body1, body2, tail):
        assert SECRET not in where and "marker-sql-9" not in where
    b.stop()
    dbb_api.reset_bridge()


# ---------------------------------------------------------------- 「내려감」 고리(이슈 #20190 — 터널을 다리 수명에 묶는다)

def test_on_down_on_idle_stop_and_death():
    down, now = [], [0.0]

    def handler(fake, req):
        if req["op"] == "die":
            fake.die()
            return []
        return default_handler(req)

    sp = Spawner(handler)
    b = _bridge(sp, idle_sec=1, clock=lambda: now[0], on_down=lambda: down.append(1))
    b.call("schemas", conn_id="c1", conn=PG)
    now[0] = 2.5
    assert b.idle_check() is True and down == [1]
    b.call("schemas", conn_id="c1", conn=PG)
    b.stop()
    assert down == [1, 1]
    b.stop()                                   # 쥔 프로세스가 없으면 부르지 않는다
    assert down == [1, 1]
    with pytest.raises(dbb_bridge.BridgeDead):
        b.call("die", conn_id="c1", conn=PG)
    assert _until(lambda: down == [1, 1, 1])
    b.stop()


def test_respawn_for_new_engine_does_not_call_on_down():
    ready, down = {"postgresql"}, []
    b = _bridge(Spawner(), problem=lambda e: None if set(e) <= ready else "jar 없음",
                engines_ready=lambda: frozenset(ready), on_down=lambda: down.append(1))
    b.call("schemas", conn_id="p1", conn=PG)
    ready.add("mysql")
    b.call("schemas", conn_id="m1", conn={**PG, "engine": "mysql"})
    assert down == []                          # 다시 띄우기는 이 요청의 터널을 내리지 않는다
    b.stop()
    assert down == [1]


def test_startup_failure_does_not_call_on_down():
    down = []
    b = _bridge(Spawner(answer_ping=False), ready_ms=200, on_down=lambda: down.append(1))
    with pytest.raises(dbb_bridge.BridgeDead):
        b.call("schemas", conn_id="c1", conn=PG)
    assert not _until(lambda: down, 0.6)


def test_on_down_error_is_swallowed():
    now = [0.0]
    b = _bridge(Spawner(), idle_sec=1, clock=lambda: now[0], on_down=lambda: 1 / 0)
    b.call("schemas", conn_id="c1", conn=PG)
    now[0] = 5
    assert b.idle_check() is True              # 예외가 쉼 점검을 깨지 않는다


def test_late_death_after_successor_spawned_does_not_call_on_down():
    dead, down = [], []
    sp = Spawner()
    b = _bridge(sp, on_dead=lambda: dead.append(1), on_down=lambda: down.append(1))
    b.call("schemas", conn_id="c1", conn=PG)
    first = sp.fakes[0]
    first.returncode = 1                               # 끝났는데 읽는 스레드는 아직 EOF 를 못 봤다
    first._exited.set()
    b.call("schemas", conn_id="c1", conn=PG)           # 다음 요청이 먼저 알고 새 다리를 띄웠다
    first._finish(1)                                   # 옛 읽는 스레드의 EOF 가 늦게 온다
    assert _until(lambda: dead == [1])                 # on_dead 는 그대로 한 번
    assert not _until(lambda: down, 0.6)               # 새 다리가 자리에 있으니 터널을 내리지 않는다
    b.stop()
    assert down == [1]
