"""머지 게이트가 도는 동안 세션의 무거운 실행을 뒤로 세우기(`gateroom`, 이슈 #20816)."""
import os
import threading

import pytest

import fullslots
import gateroom

LOGIN = "/user.slice/user-1000.slice/session-7.scope"
MANAGER = "/user.slice/user-1000.slice/user" + "@1000.service"      # 붙여 쓰면 리터럴 그물이 메일 주소로 읽는다
LOW = f"{MANAGER}/{fullslots.LOW_SLICE}/wdtest-room1.scope"


class Backend:
    def __init__(self, avail=True, rc=0):
        self.ran, self.scopes, self.avail, self.rc = [], [], avail, rc

    def available(self):
        return self.avail

    def run(self, argv):
        self.ran.append(argv)
        return self.rc, ""

    def _start_scope(self, unit, slice_, pids):
        self.scopes.append((slice_, sorted(pids)))
        return list(pids), []


def put(root, pid, up, name, cpu, cg=LOGIN, claude=True, start=5):
    d = root / str(pid)
    d.mkdir(exist_ok=True)
    (d / "cgroup").write_text(f"0::{cg}\n")
    ticks = int(cpu * os.sysconf("SC_CLK_TCK"))
    (d / "stat").write_text(f"{pid} ({name}) S {up} " + " ".join(["0"] * 9) + f" {ticks} 0 0 0 0 0 0 0 {start} 0 0\n")
    (d / "environ").write_bytes(b"A=1\0" + (b"CLAUDECODE=1\0" if claude else b""))


def world(root, sec):
    """사람의 셸 아래 Claude 가 있고, 그 도구가 브라우저를 띄웠다. `sec` 초 뒤의 모습이다."""
    put(root, 10, 1, "bash", 0, claude=False)
    put(root, 11, 10, "2.1.358", 9 * sec, claude=False)
    put(root, 20, 11, "bash", 0)
    put(root, 21, 20, "node (x) y", .1 * sec)
    put(root, 22, 21, "chrome-headless", .6 * sec, claude=False)
    put(root, 30, 11, "bash", .1 * sec)
    put(root, 40, 10, "make", 5 * sec, claude=False)
    put(root, 50, 1, "gradle", 3 * sec, cg=MANAGER + "/esqgate.slice/run-1.scope")


def room(tmp_path, **kw):
    be = Backend(**kw)
    r = gateroom._Room(be, str(tmp_path))
    t = [100.0]

    def sweep(sec=10):
        t[0] += sec
        return sorted(r.sweep(clock=lambda: t[0]))
    return r, be, sweep


def test_only_a_busy_bundle_a_claude_tool_started_steps_back(tmp_path):
    _r, be, sweep = room(tmp_path)
    world(tmp_path, 100)
    assert sweep() == []                                    # 첫 훑기는 재기만 한다
    world(tmp_path, 110)
    assert sweep() == [20, 21, 22]                          # 셸부터 브라우저까지 함께. Claude, 사람의 make, 게이트, 조용한 셸(30)은 그대로다
    assert be.scopes == [(fullslots.LOW_SLICE, [20, 21, 22])]
    assert be.ran == [["systemctl", "--user", "set-property", "--runtime", fullslots.LOW_SLICE, f"CPUWeight={fullslots.LOW_WEIGHT}"]]


def test_a_child_born_while_moving_follows_and_moved_ones_are_left(tmp_path):
    _r, _be, sweep = room(tmp_path)
    world(tmp_path, 100)
    sweep()
    for pid, up, name in ((20, 11, "bash"), (21, 20, "node"), (22, 21, "chrome-headless")):
        put(tmp_path, pid, up, name, 900, cg=LOW)
    put(tmp_path, 23, 22, "chrome-headless", 0, claude=False)
    assert sweep() == [23]


def test_an_orphan_moves_and_a_claude_inside_a_tool_does_not(tmp_path):
    _r, _be, sweep = room(tmp_path)
    put(tmp_path, 60, 1, "bash", 0)
    put(tmp_path, 61, 60, "claude", 0)
    put(tmp_path, 62, 61, "bash", 0)
    sweep()
    put(tmp_path, 60, 1, "bash", 8)
    put(tmp_path, 61, 60, "claude", 50)
    put(tmp_path, 62, 61, "bash", 1)
    assert sweep() == [60]


def test_a_reused_pid_counts_from_its_birth(tmp_path):
    _r, _be, sweep = room(tmp_path)
    put(tmp_path, 60, 1, "x", 500)
    sweep()
    put(tmp_path, 60, 1, "y", 6, start=9)
    assert sweep() == [60]


def test_a_machine_that_refuses_the_weight_moves_nothing(tmp_path):
    _r, be, sweep = room(tmp_path, rc=1)
    world(tmp_path, 100)
    sweep()
    world(tmp_path, 110)
    assert sweep() == [] and be.scopes == []


@pytest.mark.parametrize("on, avail, sweeps", [(True, True, True), (False, True, False), (True, False, False)])
def test_the_room_is_held_only_while_the_gate_runs(on, avail, sweeps, monkeypatch):
    monkeypatch.delenv(gateroom.OFF_ENV)                    # 루트 conftest 가 `0` 으로 걸었다
    seen = threading.Event()

    class R:
        be = Backend(avail=avail)

        def sweep(self):
            seen.set()
            raise OSError("훑다가 났다")                     # 게이트를 세우지 않는다
    before = threading.active_count()
    with gateroom.held(on, room=R(), tick=.01):
        assert seen.wait(5 if sweeps else .05) is sweeps
    assert threading.active_count() == before


def test_the_gate_reads_the_setting(monkeypatch, tmp_path):
    import contextlib
    import types

    import merge_worker
    asked = []
    monkeypatch.setattr(merge_worker, "_room_wanted", lambda: "설정 값")
    monkeypatch.setattr(merge_worker.gateroom, "held", lambda on: (asked.append(on), contextlib.nullcontext())[1])
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", lambda argv, **kw: types.SimpleNamespace(stdout="", stderr="", returncode=1))
    merge_worker._local_gate({"gate": ["x"], "key": "a", "gate_marks": []}, str(tmp_path), None)
    assert asked == ["설정 값"]
