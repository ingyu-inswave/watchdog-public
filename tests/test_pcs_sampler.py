import json
import threading

import config
import helpers
import pcagent
import pcs

ROWS = [{"name": "here", "ssh": "local", "slots": 4, "jobs": "run", "session_slots": 0, "on_mode": "always", "rank": 1,
         "only_on_power": 0, "only_on_net": "", "wd_dir": "", "off_until": 0, "off_by": "", "off_at": "", "created": "x", "updated": "x"},
        {"name": "pc-a", "ssh": "user@pc-a.example", "slots": 1, "jobs": "run", "session_slots": 0, "on_mode": "always", "rank": 2,
         "only_on_power": 0, "only_on_net": "", "wd_dir": "", "off_until": 0, "off_by": "", "off_at": "", "created": "x", "updated": "x"}]
AGENT = {"ok": True, "version": pcagent.AGENT_VERSION, "at": 1.0, "nproc": 8, "load": [0.1, 0.2, 0.3],
         "mem": {"total": 100, "avail": 50}, "psi": {"cpu": None, "memory": None}, "home": None, "mains": None,
         "addrs": [], "accepting": True, "python": "3.14.4"}
VIEW = {"at": None}
OK = (0, (json.dumps(AGENT) + "\n").encode(), "")


class Runner:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, argv, timeout):
        self.calls.append(argv)
        return self.answer


def _sampler(tmp_path, runner, rows=ROWS):
    key = tmp_path / "k"
    key.write_text("k")
    t = [1000.0]
    s = pcs.Sampler(rows_fn=lambda: list(rows), runner=runner, key=str(key), box_view=lambda: VIEW,
                    local_stat=lambda: dict(AGENT), clock=lambda: t[0], wall=lambda: 5e6 + t[0],
                    state_path=str(tmp_path / "pcs.json"))
    return s, t


def test_tick_samples_local_without_ssh_and_remote_once(tmp_path):
    r = Runner(OK)
    s, t = _sampler(tmp_path, r)
    s.tick(t[0])
    v = s.view()
    assert len(r.calls) == 1 and r.calls[0][-1] == "stat" and r.calls[0][-2] == "user@pc-a.example"
    assert v["here"]["kind"] == "ok" and v["pc-a"]["kind"] == "ok" and len(v["pc-a"]["hist"]) == 1
    data = json.loads((tmp_path / "pcs.json").read_text())
    assert data["ts"] == int(5e6 + 1000.0) and [p["name"] for p in data["pcs"]] == ["here", "pc-a"]
    assert all(p["takes"] for p in data["pcs"])


def test_auth_failure_backs_off_ten_minutes(tmp_path):
    r = Runner((255, b"", "user@pc-a.example: Permission denied (publickey)."))
    s, t = _sampler(tmp_path, r)
    s.tick(t[0])
    t[0] += 300
    s.tick(t[0])
    assert len(r.calls) == 1 and s.view()["pc-a"]["kind"] == "auth"
    t[0] += pcs.BACKOFF_S
    s.tick(t[0])
    assert len(r.calls) == 2
    s.kick("pc-a")                                   # 깨우기만 — 쉬기는 그대로
    s.tick(t[0] + 1)
    assert len(r.calls) == 2
    s.retarget("pc-a")                               # ssh 대상을 고쳤을 때만 쉬기를 푼다
    s.tick(t[0] + 2)
    assert len(r.calls) == 3


def test_conn_failure_keeps_last_ok_and_history_bounded(tmp_path):
    s, t = _sampler(tmp_path, Runner(OK))
    for _ in range(pcs.KEEP + 5):
        t[0] += 30
        s.tick(t[0])
    last = s.view()["pc-a"]["last_ok_at"]
    s._runner = Runner((255, b"", "ssh: connect to host pc-a.example port 22: No route to host"))
    t[0] += 30
    s.tick(t[0])
    v = s.view()["pc-a"]
    assert v["kind"] == "conn" and v["last_ok_at"] == last and len(v["hist"]) == pcs.KEEP
    assert v["sample"] is None                      # 못 쟀으면 표본은 비운다(과부하로 안 센다)
    data = json.loads((tmp_path / "pcs.json").read_text())
    assert [p["sample"] for p in data["pcs"] if p["name"] == "pc-a"] == [None]


def test_removed_row_drops_its_state(tmp_path):
    rows = list(ROWS)
    s, t = _sampler(tmp_path, Runner(OK), rows)
    s.tick(t[0])
    rows.pop()
    s.tick(t[0] + 30)
    assert set(s.view()) == {"here"}


def test_local_failure_is_confined_to_its_pc(tmp_path):
    s, t = _sampler(tmp_path, Runner(OK))

    def boom():
        raise RuntimeError("x")
    s._local_stat = boom
    s.tick(t[0])
    v = s.view()
    assert v["here"]["kind"] == "agent" and v["here"]["err"] == "RuntimeError" and v["here"]["sample"] is None
    assert v["pc-a"]["kind"] == "ok"


def test_read_state_never_raises(tmp_path):
    p = tmp_path / "pcs.json"
    assert pcs.read_state(str(p)) is None
    p.write_text("[1")
    assert pcs.read_state(str(p)) is None
    p.write_text("[1]")
    assert pcs.read_state(str(p)) is None
    pcs.write_state(str(p), [], 12.7)
    assert pcs.read_state(str(p)) == {"ts": 12, "pcs": []}


def test_default_state_path_is_read_at_call_time(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PCS_STATE_PATH", str(tmp_path / "late.json"))
    s, t = _sampler(tmp_path, Runner(OK))
    s._state_path = None
    s.tick(t[0])
    assert pcs.read_state()["ts"] == int(5e6 + 1000.0)


def test_current_board_joins_registry_and_view(tmp_path, monkeypatch):
    s, t = _sampler(tmp_path, Runner(OK))
    s.tick(t[0])
    monkeypatch.setattr(pcs, "rows_from_db", lambda: list(ROWS))
    monkeypatch.setattr(pcs, "SAMPLER", s)
    b = pcs.current_board(5e6 + 1000.0)
    assert [p["name"] for p in b] == ["here", "pc-a"] and all(p["takes"] for p in b)


def test_start_thread_is_a_named_daemon_on_the_singleton(monkeypatch):
    got, ran = [], threading.Event()
    monkeypatch.setattr(pcs, "_THREAD", None)
    monkeypatch.setattr(pcs, "_loop", lambda s: (got.append(s), ran.set()))
    th = pcs.start_thread()
    th.join(5)
    assert th.name == "pc-stat" and th.daemon and ran.is_set() and got == [pcs.SAMPLER]


def test_start_thread_twice_is_one_thread(monkeypatch):
    stop = threading.Event()
    monkeypatch.setattr(pcs, "_THREAD", None)
    monkeypatch.setattr(pcs, "_loop", lambda s: stop.wait(5))
    a, b = pcs.start_thread(), pcs.start_thread()
    stop.set()
    a.join(5)
    assert a is b


def test_loop_survives_a_failing_tick_and_runs_again_on_kick(tmp_path, monkeypatch):
    s, _ = _sampler(tmp_path, Runner(OK))
    calls = []
    done = threading.Event()

    def tick(now):
        calls.append(now)
        if len(calls) == 1:
            raise RuntimeError("x")                 # 한 회차가 터져도 고리는 산다
        done.set()
    s.tick = tick
    monkeypatch.setattr(pcs, "TICK_S", 3600.0)
    th = threading.Thread(target=pcs._loop, args=(s,), daemon=True)
    th.start()
    for _ in range(100):                            # 첫 회차(터짐)가 끝나 기다림에 들 때까지
        if calls:
            break
        threading.Event().wait(0.05)
    for _ in range(100):
        s.kick()                                    # 기다림에 들기 전 kick 이 지워지는 틈을 되풀이로 메운다
        if done.wait(0.1):
            break
    assert len(calls) >= 2


def test_console_main_starts_the_sampler(monkeypatch, _no_console_threads):
    from test_indexer import _run_main
    _run_main(monkeypatch)
    assert "pc-sampler" in _no_console_threads
    monkeypatch.setattr(pcs, "start_thread", lambda: "th")
    assert helpers._REAL_PC_SAMPLER() == "th"


def test_rows_from_db_reads_the_registry():
    import tracker
    conn = tracker.connect()
    try:
        pcs.add(conn, pcs.validate({"name": "pc-a", "ssh": "user@pc-a.example", "slots": "1", "jobs": "run",
                                    "session_slots": "0", "on_mode": "always", "rank": "2", "only_on_net": "",
                                    "wd_dir": ""}), 1_765_335_600.0)
    finally:
        conn.close()
    assert [r["name"] for r in pcs.rows_from_db()] == ["pc-a"]
