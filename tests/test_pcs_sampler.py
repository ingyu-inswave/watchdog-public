import base64
import json
import threading
import zlib

import config
import helpers
import pcagent
import pcnet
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
    monkeypatch.setattr(pcs, "rows", lambda conn: list(ROWS))
    monkeypatch.setattr(pcs, "SAMPLER", s)
    b = pcs.current_board(5e6 + 1000.0)
    assert [p["name"] for p in b] == ["here", "pc-a"] and all(p["takes"] for p in b)


def test_start_thread_is_a_named_daemon_on_the_singleton(monkeypatch):
    got, ran = [], threading.Event()
    monkeypatch.setattr(pcs, "_THREAD", None)
    monkeypatch.setattr(pcs, "_FAST", None)
    monkeypatch.setattr(pcs, "_fast_loop", lambda s: None)
    monkeypatch.setattr(pcs, "_loop", lambda s: (got.append(s), ran.set()))
    th = pcs.start_thread()
    th.join(5)
    assert th.name == "pc-stat" and th.daemon and ran.is_set() and got == [pcs.SAMPLER]


def test_start_thread_twice_is_one_thread(monkeypatch):
    stop = threading.Event()
    monkeypatch.setattr(pcs, "_THREAD", None)
    monkeypatch.setattr(pcs, "_FAST", None)
    monkeypatch.setattr(pcs, "_fast_loop", lambda s: stop.wait(5))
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
    import pccheck
    checks = []
    monkeypatch.setattr(pccheck, "start_thread", lambda: checks.append(1))      # 진짜를 부르면 고리가 뒤 시험의 DB 를 연다
    assert helpers._REAL_PC_SAMPLER() == "th" and checks == [1]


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


# ── 성능 탭의 빠른 회차(이슈 #20559) ──────────────────────────────────────────────

SECRET = "sk-ant-api03-" + "Z" * 30
PC_B = {**ROWS[1], "name": "pc-b", "ssh": "user@pc-b.example", "rank": 3}
FAR = [ROWS[0], ROWS[1], PC_B]


class Far:
    """가짜 PC 들 — 이름마다 판과 실패를 고른다. `perf` 답의 누적 틱은 부를 때의 시각(`t`)을 따라 는다."""

    def __init__(self, t, version=5):
        self.t, self.version, self.fail, self.calls, self.hook = t, {}, {}, [], None
        self.default, self.gpu = version, None

    def words(self, host="pc-a"):
        return [w for h, w, _t in self.calls if h == host]

    def __call__(self, argv, timeout):
        host, words = argv[-2].split("@")[1].split(".")[0], argv[-1]
        self.calls.append((host, words, timeout))
        if self.hook:
            self.hook(host, words)
        got = self.fail.get(host) or self.fail.get((host, words.split()[0]))
        if got:
            return got
        v = self.version.get(host, self.default)
        data = {**AGENT, "version": v, "load": [self.t[0] / 1000, 0.2, 0.3]}
        if words.startswith("perf"):
            if v < 5:
                return 2, b'{"ok": false, "kind": "bad-request"}', ""
            n = int(self.t[0] * 100)
            snap = {"files": {"/proc/stat": f"cpu {n} 0 0 {n} 0 0 0 0\ncpu0 {n} 0 0 {n} 0 0 0 0\n"}}
            if words.startswith("perf procs"):
                snap["procs"] = [[7, 1, "java", n, 10, "java --token " + SECRET, ""]]
            if " gpu" in words:
                snap["gpu"] = self.gpu
            data.update(mono=self.t[0], hz=100, page=4096, z=base64.b64encode(zlib.compress(json.dumps(snap).encode())).decode())
        return 0, (json.dumps(data) + "\n").encode(), ""


def _far(tmp_path, rows=FAR, version=5):
    s, t = _sampler(tmp_path, None, rows)
    s._runner = far = Far(t, version)
    s._spawn = lambda fn, *a: fn(*a)            # 시험은 부르기를 그 자리에서 끝낸다
    return s, t, far


def _run_fast(s, t, secs, step=0.5, each=lambda: None):
    for _ in range(int(secs / step)):
        t[0] += step
        each()
        s.fast(t[0])


def test_verb_follows_the_version_of_the_sample_before(tmp_path):
    s, t, far = _far(tmp_path)
    far.version["pc-b"] = 4
    for _ in range(3):
        s.tick(t[0])
        t[0] += 30
    assert far.words("pc-a") == ["stat", "perf", "perf"] and far.words("pc-b") == ["stat"] * 3
    assert s.remote("pc-a").view()["cpu"] == 50.0 and s.remote("pc-b").view()["at"] is None
    assert s.remote("here") is None and s.remote("nope") is None


def test_refused_perf_falls_back_to_stat_in_the_same_round(tmp_path):
    """PC 쪽 프로그램을 옛것으로 되돌렸다 — 판정이 그 회차에 「손볼 것」으로 튀지 않는다."""
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    far.version["pc-a"] = 4
    s.tick(t[0] + 30)
    assert far.words() == ["stat", "perf", "stat"] and s.view()["pc-a"]["kind"] == "ok"
    s.tick(t[0] + 60)
    assert far.words()[3:] == ["stat"]


def test_perf_timeout_does_not_take_the_pc_out_of_work(tmp_path):
    """죽은 마운트 하나에 `perf` 만 매달린 PC — `stat` 으로 되물어 일은 그대로 받고, 5분 동안은 `perf` 를 다시 안 부른다."""
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    far.fail["pc-a", "perf"] = (124, b"", "")
    start = t[0] = t[0] + 30
    s.tick(start)
    assert [(w, sec) for h, w, sec in far.calls if h == "pc-a"][1:] == [("perf", pcs.FAST_SSH_S), ("stat", 20)]
    assert s.view()["pc-a"]["kind"] == "ok" and s.view()["pc-a"]["sample"] and not s.dry("pc-a")
    far.calls.clear()
    while t[0] < start + pcs.SLOW_S - 30:
        t[0] += 30
        s.tick(t[0])
        s.watch("pc-a", True)
        s.fast(t[0])
    assert set(far.words()) == {"stat"} and s.dry("pc-a") and not s.dry("pc-b") and not s.dry("nope")
    far.fail.clear()
    t[0] = start + pcs.SLOW_S
    s.tick(t[0])
    assert far.words()[-1].startswith("perf") and not s.dry("pc-a")


def test_fast_round_runs_only_while_watched(tmp_path):
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    assert s.fast(t[0]) is None and len(far.calls) == 2         # 아무도 안 본다
    far.calls.clear()
    _run_fast(s, t, 40, each=lambda: s.watch("pc-a", True))
    assert set(far.words("pc-a")) == {"perf procs"} and set(far.words("pc-b")) == {"perf"}
    assert 8 <= len(far.words("pc-a")) <= 10 and 4 <= len(far.words("pc-b")) <= 5      # 5초와 10초(앞의 1.5초 하나)
    assert all(w == pcs.FAST_SSH_S for _h, _w, w in far.calls)
    far.calls.clear()
    _run_fast(s, t, pcs.WATCH_S - 1)                            # 마지막 물음 뒤 15초 동안은 산다
    assert far.calls
    _run_fast(s, t, 2)
    far.calls.clear()
    _run_fast(s, t, 60)
    assert not far.calls and s.fast(t[0]) is None


def test_watching_this_machine_gives_every_pc_ten_seconds(tmp_path):
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    far.calls.clear()
    _run_fast(s, t, 30, each=lambda: s.watch(None, False))
    assert far.words("pc-a") == far.words("pc-b") == ["perf"] * 3


def test_fast_round_leaves_ring_file_and_kind_alone(tmp_path):
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    before, text = s.view()["pc-a"], (tmp_path / "pcs.json").read_text()
    s.watch("pc-a", True)
    t[0] += 5
    s.fast(t[0])
    after = s.view()["pc-a"]
    assert after["sample"]["load"][0] == 1.005 and before["sample"]["load"][0] == 1.0
    assert {k: v for k, v in after.items() if k != "sample"} == {k: v for k, v in before.items() if k != "sample"}
    assert (tmp_path / "pcs.json").read_text() == text


def test_fast_failure_rests_until_the_next_full_round(tmp_path):
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    far.calls.clear()
    far.fail["pc-a"] = (124, b"", "")
    _run_fast(s, t, 20, each=lambda: s.watch("pc-a", True))
    assert len(far.words("pc-a")) == 1 and len(far.words("pc-b")) == 2
    assert s.view()["pc-a"]["kind"] == "ok"                     # 판정은 온 회차 몫이다
    far.fail.clear()
    s.tick(t[0])
    far.calls.clear()
    _run_fast(s, t, 6, each=lambda: s.watch("pc-a", True))
    assert far.words("pc-a")


def test_unreached_pc_is_left_to_the_full_round(tmp_path):
    s, t, far = _far(tmp_path)
    far.fail["pc-a"] = (255, b"", "No route to host")
    s.tick(t[0])
    far.calls.clear()
    _run_fast(s, t, 20, each=lambda: s.watch("pc-a", True))
    assert not far.words("pc-a") and far.words("pc-b")


def test_watch_wakes_once_per_new_name(tmp_path):
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    s.fast_wake.clear()

    def woke(name, procs=False):
        s.watch(name, procs)
        got = s.fast_wake.is_set()
        s.fast_wake.clear()
        return got
    assert woke(None) and not woke(None) and woke("pc-a", True) and not woke("pc-a", True) and woke("pc-b", True)
    assert woke("pc-b", False)                                  # 설정을 바꿨다
    far.calls.clear()
    s.fast(t[0])
    assert len(far.calls) == 2
    t[0] += 1
    s.fast(t[0])
    assert len(far.calls) == 2
    t[0] += pcs.WATCH_S
    assert woke("pc-a", True)                                   # 끊겼다 다시 보면 처음과 같다
    s.fast(t[0])
    assert far.words("pc-a")[1:] == ["perf procs"]


def test_picking_a_pc_asks_it_at_once(tmp_path):
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    s.watch(None, False)
    s.fast(t[0])
    far.calls.clear()
    t[0] += 0.2
    s.watch("pc-b", True)
    s.fast(t[0])
    assert far.calls == [("pc-b", "perf procs", pcs.FAST_SSH_S)]


def test_two_viewers_keep_both_tables(tmp_path):
    """폰과 데스크톱이 다른 PC 를 본다 — 한쪽의 물음이 다른 쪽의 프로세스 표를 지우지 않는다."""
    s, t, far = _far(tmp_path)
    s.tick(t[0])

    def both():
        s.watch("pc-a", True)
        s.watch("pc-b", True)
    _run_fast(s, t, 20, each=both)
    assert {s.remote(n).view()["procs"]["state"] for n in ("pc-a", "pc-b")} == {"ready"}
    assert len(far.calls) < 14


def test_baseline_only_table_is_followed_up_once(tmp_path):
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    s.watch("pc-a", True)
    far.calls.clear()
    assert s.fast(t[0]) <= pcs.FAST_BASE_S and s.remote("pc-a").view()["procs"]["state"] == "measuring"
    assert 0 < s.fast(t[0] + 1) <= 0.5 and far.words("pc-a") == ["perf procs"]
    t[0] += 1.5
    s.fast(t[0])
    assert far.words("pc-a") == ["perf procs"] * 2 and s.remote("pc-a").view()["procs"]["state"] == "ready"
    s.fast(t[0] + 1.5)
    assert len(far.words("pc-a")) == 2


def test_full_round_keeps_the_watched_table(tmp_path):
    """온 회차의 표본에 `procs` 가 없으면 수집기가 표를 버린다 — 보고 있는 PC 의 표가 30초마다 비면 안 된다."""
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    s.watch("pc-a", True)
    for _ in range(3):
        s.fast(t[0])
        t[0] += 1.5
    far.calls.clear()
    s.tick(t[0])
    assert far.words("pc-a") == ["perf procs"] and far.words("pc-b") == ["perf"]
    assert s.remote("pc-a").view()["procs"]["state"] == "ready"


def test_procs_off_never_asks_for_processes(tmp_path):
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    _run_fast(s, t, 20, each=lambda: s.watch("pc-a", False))
    s.tick(t[0])
    assert len(far.words("pc-a")) > 3 and not any("procs" in w for w in far.words("pc-a"))


GPU = {"cards": [{"addr": "0000:03:00.0", "vendor": "amd", "driver": "amdgpu", "files": {"gpu_busy_percent": "40"}}]}


def test_only_the_watched_pc_is_asked_for_its_gpu(tmp_path):
    """옛 판(12)에는 안 묻는다. 새 판은 보고 있는 PC 만 묻고, 온 회차도 같은 말로 묻는다."""
    s, t, far = _far(tmp_path, version=pcs.GPU_MIN)
    far.version["pc-b"], far.gpu = pcs.GPU_MIN - 1, GPU
    s.tick(t[0])
    s.tick(t[0])
    assert far.words("pc-a") == ["stat", "perf"]
    s.watch("pc-a", True)
    s.watch("pc-b", False)
    s.fast(t[0])
    t[0] += 30
    s.watch("pc-a", True)
    s.watch("pc-b", False)
    s.tick(t[0])
    assert far.words("pc-a")[2:] == ["perf procs gpu"] * 2 and set(far.words("pc-b")[1:]) == {"perf"}
    assert s.remote("pc-a").view()["gpu"]["cards"][0]["util"] == 40.0 and s.remote("pc-b").view()["gpu"] is None


def test_a_pc_without_a_gpu_is_asked_once(tmp_path):
    s, t, far = _far(tmp_path, version=pcs.GPU_MIN)
    s.tick(t[0])
    _run_fast(s, t, 20, each=lambda: s.watch("pc-a", True))
    assert sum("gpu" in w for w in far.words("pc-a")) == 1 and len(far.words("pc-a")) > 3


def test_removed_or_retargeted_pc_drops_its_sampler(tmp_path):
    rows = list(FAR)
    s, t, far = _far(tmp_path, rows)
    s.tick(t[0])
    old = s.remote("pc-a")
    rows[1] = {**ROWS[1], "ssh": "user@pc-c.example"}
    rows.pop()
    s.watch(None, False)
    s.fast(t[0] + 1)                                            # 온 회차를 기다리지 않는다
    assert s.remote("pc-b") is None and s.remote("pc-a") is not old and "pc-b" not in s.view()
    far.calls.clear()
    s.tick(t[0] + 60)
    assert far.words("pc-c")[0] == "stat"                       # 다른 기계다 — 옛 기계의 판을 안 믿는다


def test_answer_of_a_pc_removed_midway_goes_nowhere(tmp_path):
    rows = list(FAR)
    s, t, far = _far(tmp_path, rows)
    s.tick(t[0])
    s.watch("pc-b", True)

    def gone(host, words):
        if host == "pc-b" and len(rows) == 3:
            rows.pop()
            s._sync(rows)
    far.hook = gone
    s.fast(t[0])
    assert s.remote("pc-b") is None and set(s.view()) == {"here", "pc-a"}


def test_full_round_discards_a_fast_answer_still_in_flight(tmp_path):
    """느린 빠른 부르기가 온 회차를 늦추지도, 온 회차보다 나중에 와서 새 값을 덮지도 않는다."""
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    t[0] += 10
    s.watch("pc-a", True)
    held = []
    s._spawn = lambda fn, *a: held.append((fn, a))
    s.fast(t[0])
    assert len(held) == 2
    t[0] += 30
    s.tick(t[0])
    at, load = s.remote("pc-a").view()["at"], s.view()["pc-a"]["sample"]["load"]
    far.fail["pc-a"] = (124, b"", "")
    t[0] += 1
    for fn, a in held:
        fn(*a)
    assert s.remote("pc-a").view()["at"] == at and s.view()["pc-a"]["sample"]["load"] == load
    far.fail.clear()
    s._spawn = lambda fn, *a: fn(*a)
    t[0] += 5
    far.calls.clear()
    s.watch("pc-a", True)
    s.fast(t[0])
    assert far.words("pc-a")                                    # 버린 답의 실패로 쉬지 않는다


def test_slow_pc_does_not_hold_the_others(tmp_path):
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    s.watch("pc-a", True)
    held = []
    s._spawn = lambda fn, name, *a: held.append(name) if name == "pc-b" else fn(name, *a)
    far.calls.clear()
    _run_fast(s, t, 30, each=lambda: s.watch("pc-a", True))
    assert held == ["pc-b"] and len(far.words("pc-a")) >= 6     # 답이 안 온 PC 를 겹쳐 부르지 않는다


def test_real_threads_feed_while_a_pc_hangs_in_the_full_round(tmp_path):
    """한 PC 의 ssh 가 매달려 온 회차가 안 끝나도 고른 PC 의 값은 이미 들어와 있고 빠른 회차가 돈다."""
    s, t, far = _far(tmp_path)
    s._spawn = pcs._spawn
    s.tick(t[0])
    go, stuck = threading.Event(), threading.Event()

    def hook(host, words):
        if host == "pc-b":
            stuck.set()
            go.wait(10)
    far.hook = hook
    t[0] += 30
    th = threading.Thread(target=s.tick, args=(t[0],), daemon=True)
    th.start()
    assert stuck.wait(5)
    for _ in range(200):
        if s.remote("pc-a").view()["at"] is not None:
            break
        threading.Event().wait(0.02)
    s.watch("pc-a", True)
    s.fast(t[0])
    for _ in range(200):
        if "perf procs" in far.words("pc-a"):
            break
        threading.Event().wait(0.02)
    assert th.is_alive() and "perf procs" in far.words("pc-a")
    go.set()
    th.join(5)
    assert not th.is_alive()


def test_raw_command_lines_are_kept_nowhere(tmp_path, capsys):
    """`z` 에는 명령줄 원문이 있다 — 상태·표본·파일·로그에 안 남고, 깨진 답의 꼬리도 오류 글로 안 남는다."""
    s, t, far = _far(tmp_path)
    s.tick(t[0])
    s.watch("pc-a", True)
    for _ in range(3):
        t[0] += 2
        s.fast(t[0])
    shown = s.remote("pc-a").cmdline(7, 1)
    assert "java" in shown and SECRET not in shown
    s.tick(t[0] + 30)
    far.fail["pc-a", "perf"] = (0, b'{"ok": true, "z": "' + SECRET.encode(), "")
    s.tick(t[0] + 60)
    assert s.view()["pc-a"]["kind"] == "ok" and far.words()[-2:] == ["perf", "stat"]
    seen = capsys.readouterr()
    for text in (repr(s.view()), (tmp_path / "pcs.json").read_text(), seen.out, seen.err):
        assert SECRET not in text and '"z"' not in text and "'z'" not in text


def test_unreadable_perf_answer_still_judges_the_pc(tmp_path, monkeypatch, capsys):
    s, t, far = _far(tmp_path)
    s.tick(t[0])

    def bad(self, reply, wall):
        raise ValueError(SECRET)
    monkeypatch.setattr(pcs.pcperf.RemoteSampler, "feed", bad)
    for i in (1, 2):
        s.tick(t[0] + 30 * i)
    v = s.view()["pc-a"]
    assert v["kind"] == "ok" and v["sample"]["version"] == 5 and len(v["hist"]) == 3
    err = capsys.readouterr().err
    assert err.count("pc-a") == 1 and "ValueError" in err and SECRET not in err      # 5초마다 같은 줄을 쌓지 않는다


def test_fast_loop_survives_a_failing_round(tmp_path, monkeypatch):
    s, t, _far_ = _far(tmp_path)
    done, n = threading.Event(), []

    def fast(now):
        n.append(now)
        if len(n) == 1:
            raise RuntimeError("x")
        done.set()
    s.fast = fast
    threading.Thread(target=pcs._fast_loop, args=(s,), daemon=True).start()
    for _ in range(100):
        s.fast_wake.set()
        if done.wait(0.05):
            break
    assert len(n) >= 2


# ── 트래픽 세기(이슈 #20768) ───────────────────────────────────────────────────

GB = 1 << 30


def _dev(rx, tx=0):
    """`wg0` 은 실물 장치가 아니라 안 센다."""
    row = lambda d, r, t: f"  {d}: {r} 0 0 0 0 0 0 0 {t} 0 0 0 0 0 0 0\n"
    return "머리\n머리\n" + row("eth0", rx, tx) + row("wg0", rx * 7, tx)


class Traffic(Far):
    """`perf` 답에 호스트 이름과 `/proc/net/dev` 를 싣는 가짜 PC. `rx` 가 None 이면 그 글을 못 읽은 것이다."""

    def __init__(self, t, version=5):
        super().__init__(t, version)
        self.rx = 100 * GB

    def __call__(self, argv, timeout):
        rc, out, err = super().__call__(argv, timeout)
        if rc or not argv[-1].startswith("perf"):
            return rc, out, err
        data = json.loads(out)
        snap = json.loads(zlib.decompress(base64.b64decode(data["z"])))
        if self.rx is not None:
            snap["files"]["/proc/net/dev"] = _dev(self.rx)
        snap["exists"] = ["/sys/class/net/eth0/device"]
        data.update(host="box", z=base64.b64encode(zlib.compress(json.dumps(snap).encode())).decode())
        return 0, (json.dumps(data) + "\n").encode(), ""


def _traffic(tmp_path, rows=(ROWS[0], ROWS[1]), version=5):
    s, t = _sampler(tmp_path, None, rows)
    s._runner = far = Traffic(t, version)
    s._spawn = lambda fn, *a: fn(*a)
    s._local_stat = lambda: {**AGENT, "host": "tower"}
    here = {"eno1": (50 * GB, 0)}
    s._local_counts = lambda: dict(here)
    s.tick(t[0])                    # 첫 회차는 판을 몰라 `stat` 만 부른다 — 다음 회차부터 `perf` 다
    t[0] += pcs.TICK_S
    return s, t, far, here


def _round(s, t):
    s.tick(t[0])
    t[0] += pcs.TICK_S
    return {name: st.get("traffic") for name, st in s.view().items()}


def test_full_round_counts_the_traffic_of_both_kinds_of_pc(tmp_path):
    s, t, far, here = _traffic(tmp_path)
    assert _round(s, t)["pc-a"]["day"] == 0
    far.rx += 3 * GB
    here["eno1"] = (50 * GB, 2 * GB)
    got = _round(s, t)
    assert (got["pc-a"]["day"], got["pc-a"]["hour"]) == (3 * GB, 3 * GB) and got["here"]["day"] == 2 * GB
    board = {p["name"]: p for p in json.loads((tmp_path / "pcs.json").read_text())["pcs"]}
    assert board["pc-a"]["traffic"]["day"] == 3 * GB
    saved = json.loads((tmp_path / pcnet.FILE).read_text())["pcs"]
    assert sorted(saved) == ["here", "pc-a"] and (saved["pc-a"]["host"], saved["here"]["host"]) == ("user@pc-a.example box", "local tower")


def test_another_machine_with_the_same_host_name_is_a_new_base(tmp_path):
    """ssh 대상을 바꾸면 호스트 이름이 같아도 다른 기계다 — 새 기계의 켜진 뒤 누적이 쏟아지지 않는다."""
    rows = [dict(r) for r in ROWS[:2]]
    s, t, far, _here = _traffic(tmp_path, rows)
    s._rows_fn = lambda: [dict(r) for r in rows]
    _round(s, t)
    far.rx += GB
    assert _round(s, t)["pc-a"]["day"] == GB
    rows[1]["ssh"] = rows[1]["ssh"].replace("@", "2@")
    far.rx += 700 * GB
    _round(s, t)                    # 새 대상의 첫 회차는 판을 몰라 `stat` 만 부른다
    assert _round(s, t)["pc-a"]["day"] == GB
    far.rx += 2 * GB
    assert _round(s, t)["pc-a"]["day"] == 3 * GB


def test_fast_round_leaves_the_traffic_alone(tmp_path):
    s, t, far, _here = _traffic(tmp_path)
    _round(s, t)
    far.rx += GB
    before = _round(s, t)["pc-a"]
    s.watch("pc-a", False)
    far.rx += 5 * GB
    asked = len(far.calls)
    _run_fast(s, t, 12)
    assert len(far.calls) > asked and s.view()["pc-a"]["traffic"] == before


def test_unread_net_dev_is_not_counted_as_the_previous_sample(tmp_path):
    """못 읽은 회차는 바탕을 안 옮긴다 — 다음에 읽히면 그 사이의 양이 다 든다."""
    s, t, far, _here = _traffic(tmp_path)
    at = _round(s, t)["pc-a"]["at"]
    far.rx = None
    assert _round(s, t)["pc-a"]["at"] == at
    far.rx = 104 * GB
    assert _round(s, t)["pc-a"]["day"] == 4 * GB


def test_traffic_stays_when_the_pc_goes_away_and_is_dropped_with_the_row(tmp_path):
    rows = [ROWS[0], ROWS[1]]
    s, t, far, _here = _traffic(tmp_path, rows)
    s._rows_fn = lambda: list(rows)
    _round(s, t)
    far.rx += GB
    _round(s, t)
    far.fail["pc-a"] = (255, b"", "ssh: connect to host pc-a.example port 22: Connection refused")
    got = _round(s, t)
    assert s.view()["pc-a"]["kind"] != "ok" and got["pc-a"]["day"] == GB
    rows.pop()
    _round(s, t)
    assert sorted(json.loads((tmp_path / pcnet.FILE).read_text())["pcs"]) == ["here"]


def test_a_pc_that_only_answers_stat_is_not_measured(tmp_path):
    s, t, _far_, _here = _traffic(tmp_path, version=4)
    _round(s, t)
    assert _round(s, t)["pc-a"] is None


def test_the_traffic_file_follows_the_default_state_path(tmp_path, monkeypatch):
    s = pcs.Sampler(rows_fn=lambda: [ROWS[0]], box_view=lambda: VIEW, local_stat=lambda: {**AGENT, "host": "tower"},
                    local_counts=lambda: {"eno1": (GB, 0)})
    monkeypatch.setattr(config, "PCS_STATE_PATH", str(tmp_path / "other" / "pcs.json"))
    s.tick(1000.0)
    assert (tmp_path / "other" / pcnet.FILE).exists()


# ── 최대 속도 값 보내기(이슈 #20768) ──────────────────────────────────────────

def _net_stat(set_=0, by="", version=12, **kw):
    return {**AGENT, "version": version, "host": "box",
            "net_max": {"set": set_, "by": by, "unit": True, "ver": 1, "on": set_, "why": "", "what": "", **kw}}


class _NetRunner:
    """`stat`·`perf` 에는 PC 의 답을, `net-max` 에는 `put` 을 돌려준다."""

    def __init__(self, stat, put=(0, b'{"ok": true}\n', "")):
        self.stat, self.put, self.puts = stat, put, []

    def __call__(self, argv, timeout):
        words = argv[-1].split()
        if words[0] == "net-max":
            self.puts.append(words)
            return self.put
        return 0, (json.dumps(self.stat) + "\n").encode(), ""


def _net_sampler(tmp_path, monkeypatch, *, far, here, want_far=0, want_here=0):
    monkeypatch.delenv("WATCHDOG_NET_MAX", raising=False)
    monkeypatch.setattr(pcs.owner, "mine", lambda: (0, "tower"))
    rows = [{**ROWS[0], "net_max_mbps": want_here}, {**ROWS[1], "net_max_mbps": want_far}]
    puts = []
    key = tmp_path / "k"
    key.write_text("k")
    r = _NetRunner(far)

    def put(mbps, by):
        puts.append((mbps, by))
        return {"ok": True, "set": mbps, "by": by}
    s = pcs.Sampler(rows_fn=lambda: rows, runner=r, key=str(key), box_view=lambda: VIEW, local_stat=lambda: dict(here),
                    local_counts=lambda: {}, clock=lambda: 1000.0, wall=lambda: 5e6, state_path=str(tmp_path / "pcs.json"), net_put=put)
    s._spawn = lambda fn, *a: fn(*a)
    return s, r, puts, rows


def test_tick_sends_a_max_speed_that_differs(tmp_path, monkeypatch):
    s, r, puts, _rows = _net_sampler(tmp_path, monkeypatch, far=_net_stat(), here=_net_stat(50, "tower"), want_far=20, want_here=30)
    s.tick(1000.0)
    assert r.puts == [["net-max", "20", "tower"]] and puts == [(30, "tower")]
    assert s.view()["pc-a"]["kind"] == "ok" and s.view()["pc-a"]["sample"]["net_max"]["set"] == 0     # 보낸 것은 다음 회차가 확인한다


def test_tick_sends_nothing_when_the_pc_already_has_the_value(tmp_path, monkeypatch):
    s, r, puts, _rows = _net_sampler(tmp_path, monkeypatch, far=_net_stat(20, "tower"), here=_net_stat(), want_far=20)
    s.tick(1000.0)
    assert not r.puts and not puts


def test_tick_clears_only_what_this_console_set(tmp_path, monkeypatch):
    s, r, puts, _rows = _net_sampler(tmp_path, monkeypatch, far=_net_stat(20, "other"), here=_net_stat(40, "tower"))
    s.tick(1000.0)
    assert not r.puts and puts == [(0, "tower")]


def test_tick_sends_nothing_to_an_old_or_unreachable_pc(tmp_path, monkeypatch):
    s, r, puts, _rows = _net_sampler(tmp_path, monkeypatch, far=_net_stat(version=11), here={**AGENT, "version": 12}, want_far=20, want_here=20)
    s.tick(1000.0)
    assert not r.puts and not puts
    r.stat = None
    s._runner = lambda argv, timeout: (255, b"", "ssh: connect to host pc-a.example port 22: Connection refused")
    s.tick(1030.0)
    assert not puts and s.view()["pc-a"]["kind"] != "ok"


def test_a_deleted_or_retargeted_pc_is_released_once(tmp_path, monkeypatch):
    s, r, puts, rows = _net_sampler(tmp_path, monkeypatch, far=_net_stat(20, "tower"), here=_net_stat(30, "tower"), want_far=20, want_here=30)
    s.tick(1000.0)
    assert not r.puts and not puts
    asked = []
    s._runner = lambda argv, timeout: asked.append(argv) or r(argv, timeout)
    rows[1] = {**rows[1], "ssh": "me@pc-b.example"}                 # 대상이 바뀌면 옛 PC 를 푼다
    s.tick(1030.0)
    assert r.puts == [["net-max", "0", "tower"]] and any(ROWS[1]["ssh"] in a for a in asked[-1:][0] if isinstance(a, str))
    del rows[0]                                                     # 등록을 지우면 이 머신도 푼다
    s.tick(1060.0)
    s.tick(1090.0)
    assert puts == [(0, "tower")] and len(r.puts) == 1


def test_the_off_switch_stops_sending(tmp_path, monkeypatch):
    s, r, puts, _rows = _net_sampler(tmp_path, monkeypatch, far=_net_stat(), here=_net_stat(), want_far=20, want_here=20)
    monkeypatch.setenv("WATCHDOG_NET_MAX", "off")
    s.tick(1000.0)
    assert not r.puts and not puts


def test_a_failed_send_stays_with_that_pc_and_is_logged_once(tmp_path, monkeypatch, capsys):
    s, r, puts, _rows = _net_sampler(tmp_path, monkeypatch, far=_net_stat(), here=_net_stat(), want_far=20, want_here=20)
    r.put = (1, b'{"ok": false, "why": "x"}\n', "")

    def boom(mbps, by):
        raise OSError("읽기 전용")
    s._net_put = boom
    s.tick(1000.0)
    s.tick(1030.0)
    assert len(r.puts) == 2 and s.view()["pc-a"]["kind"] == "ok" and s.view()["here"]["kind"] == "ok"
    err = capsys.readouterr().err
    assert err.count("pc-net-max pc-a:") == 1 and err.count("pc-net-max here: 값을 못 보냈다 — OSError") == 1


def test_a_send_still_on_its_way_is_not_sent_again_and_holds_no_lock(tmp_path, monkeypatch):
    s, r, puts, _rows = _net_sampler(tmp_path, monkeypatch, far=_net_stat(), here=_net_stat(), want_far=20)
    held = []
    s._spawn = lambda fn, *a: held.append((fn, a))
    s.tick(1000.0)
    s.tick(1030.0)
    assert len(held) == 1
    seen = []

    def runner(argv, timeout):
        seen.append(s._lock.locked())
        return 0, b'{"ok": true}\n', ""
    s._runner = runner
    fn, args = held[0]
    fn(*args)
    assert seen == [False]
    s._spawn = lambda fn, *a: held.append((fn, a))
    s._runner = r
    s.tick(1060.0)
    assert len(held) == 2


def test_the_fast_round_does_not_send(tmp_path, monkeypatch):
    s, r, puts, _rows = _net_sampler(tmp_path, monkeypatch, far=_net_stat(), here=_net_stat(), want_far=20, want_here=20)
    s._sync(_rows)
    s.watch("pc-a", False)
    s.fast(1000.0)
    assert not r.puts and not puts
