"""이슈 낮추기·되돌리기(`issuelow.py`, 이슈 #20268 Task 4) — 대상 고르기, pid 재사용 막이, 옮기기·되돌리기(가짜 systemd·cgroup),
상태 파일, 지키는 스레드 한 회차, 동작 표 경로, 판·시트 줄. 진짜 cgroup 옮기기는 시험 프로세스 하나로 따로 쟀다(리포트 `lower-real.txt`)."""
import json
import os

import pytest
from test_flow_lines import _keys, _line, _run_row

import flow
import flow_view as fv
import issuelow as lo
import issues
import links
import tracker
from helpers import new_issue

BASE = "/user.slice/user-1000.slice/mgr.service"     # 사용자 매니저 자리(가짜)
TMUX = BASE + "/tmux-spawn-1.scope"
APP = BASE + "/app.slice/run-a.scope"


def _stat(root, pid, start, ppid=1, cg=TMUX):
    d = root / str(pid)
    d.mkdir(parents=True, exist_ok=True)
    (d / "stat").write_bytes(f"{pid} (x y) S {ppid}".encode() + b" 0" * 17 + f" {start} 0 5 0".encode())
    (d / "cgroup").write_text(f"0::{cg}\n")


class Attr:
    """가짜 매기는 이 — pid → (열쇠, 본체인가). `hook` 은 매길 때 부르는 곁일(pid 재사용 흉내)."""

    def __init__(self, table, hook=None):
        self.table, self.hook = table, hook

    def key(self, pid, start):
        if self.hook:
            self.hook(pid)
        return self.table.get(pid, (("other", None), False))


class World:
    """가짜 사용자 systemd 와 cgroup 나무 — 프로세스의 cgroup 은 가짜 /proc 의 `cgroup` 파일이 정본이다."""

    def __init__(self, tmp_path):
        self.proc, self.cg = tmp_path / "proc", tmp_path / "cg"
        self.proc.mkdir()
        for p in (BASE, TMUX, APP):
            (self.cg / p.lstrip("/")).mkdir(parents=True, exist_ok=True)
        self.calls = []
        self.io = {}            # pid → `ionice -p` 가 낼 글(없으면 못 읽음)
        self.stuck = set()      # 이 pid 는 cgroup.procs 쓰기가 거절된다

    def where(self, pid):
        return lo.cgroup_of(str(self.proc), pid)

    def put(self, pid, path):
        (self.cg / path.lstrip("/")).mkdir(parents=True, exist_ok=True)
        (self.proc / str(pid) / "cgroup").write_text(f"0::{path}\n")

    def run(self, argv):
        self.calls.append(argv)
        if argv[:2] == ["ionice", "-p"] and len(argv) == 3:
            got = self.io.get(int(argv[2]))
            return (0, got + "\n") if got else (1, "ionice: ioprio_get failed: No such process\n")
        if argv[:5] == ["systemctl", "--user", "show", "-P", "ControlGroup"]:
            if len(argv) == 5:
                return 0, BASE + "\n"
            unit = argv[5]
            path = next((p for p in self._dirs() if p.endswith("/" + unit)), "")
            live = path and any(self.where(int(d)) == path for d in os.listdir(self.proc))
            return 0, (path if live else "") + "\n"
        if argv[0] == "busctl":
            unit, i = argv[8], argv.index("au")
            pids = [int(x) for x in argv[i + 2:i + 2 + int(argv[i + 1])]]
            slice_ = argv[argv.index("Slice") + 2]
            for p in pids:
                self.put(p, f"{BASE}/{slice_}/{unit}")
            return 0, "o \"/org/freedesktop/systemd1/job/1\"\n"
        return 0, ""

    def _dirs(self):
        out = []
        for d, _sub, _f in os.walk(self.cg):
            out.append("/" + os.path.relpath(d, self.cg))
        return out

    def backend(self, avail=True):
        world = self

        class Cg(lo.CgroupBackend):
            def _write(self, path, pids):
                done = []
                for p in pids:
                    if p not in world.stuck and os.path.isdir(world.cg / path.lstrip("/")):
                        world.put(p, path)
                        done.append(p)
                return done, [p for p in pids if p not in done]

            def _procs(self, path):
                return sorted(int(d) for d in os.listdir(world.proc) if world.where(int(d)) == path)

        return Cg(run=self.run, cg_root=str(self.cg), proc_root=str(self.proc), avail=lambda: avail)

    def ionice(self):
        """ionice 를 바꾼 부름만(`-p` 하나로 읽은 것은 뺀다)."""
        return [c for c in self.calls if c[0] == "ionice" and "-c" in c]

    def busctl(self):
        return [c for c in self.calls if c[0] == "busctl"]


SCOPE7 = f"{BASE}/wdlow.slice/wdlow-i7.scope"
ISSUE7 = (("issue", 7), False)


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


# ── 대상 고르기 ─────────────────────────────────────────────────────────────

def test_targets_keep_only_this_issue_and_drop_bodies_own_line_and_pid1(w):
    for pid in (1, 10, 11, 12, 13, 14, 15):
        _stat(w.proc, pid, start=100 + pid)
    attr = Attr({1: ISSUE7, 10: ISSUE7, 11: (("issue", 7), True), 12: ISSUE7, 13: (("issue", 8), False),
                 14: (("gate", 7), False), 15: (("shared", "gradle"), False)})
    got = lo.targets(7, attr, str(w.proc), own={12})
    assert got == [(10, 110)]           # 11 본체, 12 콘솔 줄, 1, 다른 이슈·게이트·공유는 빠진다


def test_own_line_walks_parents_up_to_init(w):
    _stat(w.proc, 50, 1, ppid=40)
    _stat(w.proc, 40, 1, ppid=30)
    _stat(w.proc, 30, 1, ppid=1)
    assert lo.own_line(str(w.proc), 50) == {50, 40, 30, 1}


# ── 낮추기 ──────────────────────────────────────────────────────────────────

def test_lower_moves_targets_records_orig_and_sets_weight_and_idle_io(w):
    _stat(w.proc, 10, 110)
    _stat(w.proc, 11, 111, cg=APP)
    w.io[10] = "none: prio 0"
    be = w.backend()
    got = lo.lower(7, backend=be, attr=Attr({10: ISSUE7, 11: ISSUE7}), proc_root=str(w.proc))
    assert got == {"ok": True, "moved": 2, "skipped": 0, "msg": "프로세스 2개를 낮은 CPU 칸으로 옮겼다"}
    assert w.where(10) == w.where(11) == SCOPE7
    st = json.load(open(lo.STATE_PATH, encoding="utf-8"))
    assert st["7"]["by"] == "user" and st["7"]["orig"] == {"10:110": {"cg": TMUX, "io": [0, 0]}, "11:111": {"cg": APP, "io": None}}
    assert lo.lowered() == {7}
    assert ["systemctl", "--user", "set-property", "--runtime", "wdlow.slice", "CPUWeight=1"] in w.calls
    assert w.ionice() == [["ionice", "-c", "3", "-p", "10", "11"]]


def test_lower_into_existing_scope_writes_procs_instead_of_new_unit(w):
    _stat(w.proc, 10, 110, cg=SCOPE7)
    _stat(w.proc, 20, 120)
    w.put(10, SCOPE7)
    be = w.backend()
    got = lo.lower(7, backend=be, attr=Attr({10: ISSUE7, 20: ISSUE7}), proc_root=str(w.proc))
    assert got["moved"] == 1 and w.where(20) == SCOPE7
    assert not any(c[0] == "busctl" for c in w.calls)


def test_lower_skips_reused_pid_and_outside_manager(w):
    _stat(w.proc, 10, 110)
    _stat(w.proc, 11, 111, cg="/user.slice/user-1000.slice/session-3.scope")     # ssh 로그인 — 사용자 권한으로 못 옮긴다

    def reuse(pid):                       # 매긴 뒤 옮기기 전에 10 번을 다른 프로세스가 받았다
        if pid == 10:
            _stat(w.proc, 10, 999)

    got = lo.lower(7, backend=w.backend(), attr=Attr({10: ISSUE7, 11: ISSUE7}, hook=reuse), proc_root=str(w.proc))
    assert (got["moved"], got["skipped"]) == (0, 2) and "못 옮긴 2개" in got["msg"]
    assert w.where(10) == TMUX and lo.lowered() == {7}      # 낮춤은 적힌다 — 새로 뜨는 것은 지키는 스레드가 옮긴다
    assert w.ionice() == [] and not any(c[0] == "ionice" for c in w.calls)


def test_lower_refuses_without_user_systemd_and_writes_nothing(w):
    got = lo.lower(7, backend=w.backend(avail=False), attr=Attr({}), proc_root=str(w.proc))
    assert got == {"ok": False, "moved": 0, "skipped": 0, "msg": lo.NO_SYSTEMD}
    assert not os.path.exists(lo.STATE_PATH) and w.calls == []


# ── 되돌리기 ────────────────────────────────────────────────────────────────

def _lowered(w):
    for pid, start, cg in ((10, 110, TMUX), (11, 111, APP), (12, 112, TMUX)):
        _stat(w.proc, pid, start, cg=cg)
    be = w.backend()
    lo.lower(7, backend=be, attr=Attr({10: ISSUE7, 11: ISSUE7, 12: ISSUE7}), proc_root=str(w.proc))
    w.calls.clear()
    return be


def test_restore_sends_each_pid_home_and_unknown_to_the_most_common(w):
    be = _lowered(w)
    _stat(w.proc, 13, 113, cg=SCOPE7)                       # 칸 안에서 태어난 자식 — 적어 둔 자리가 없다
    _stat(w.proc, 12, 555, cg=SCOPE7)                       # 12 번은 다른 프로세스가 받았다 — 적어 둔 자리를 쓰지 않는다
    os.rmdir(w.cg / APP.lstrip("/"))                        # 11 의 원래 자리는 사라졌다
    got = lo.restore(7, backend=be, attr=Attr({}), proc_root=str(w.proc))
    assert got == {"ok": True, "moved": 4, "skipped": 0, "msg": "프로세스 4개를 원래 자리로 되돌렸다"}
    assert [w.where(p) for p in (10, 11, 12, 13)] == [TMUX] * 4
    assert lo.lowered() == set()
    assert w.ionice() == [["ionice", "-c", "2", "-n", "4", "-p", "10", "11", "12", "13"]]


def test_restore_without_any_known_home_goes_to_a_new_app_scope(w):
    be = _lowered(w)
    for p in (TMUX, APP):
        os.rmdir(w.cg / p.lstrip("/"))
    got = lo.restore(7, backend=be, attr=Attr({}), proc_root=str(w.proc))
    assert got["moved"] == 3
    homes = {w.where(p) for p in (10, 11, 12)}
    assert len(homes) == 1 and homes.pop().startswith(f"{BASE}/app.slice/wdback-i7-")      # 둘 다 부모 slice 를 모른다(TMUX 는 매니저 바로 밑)


def test_restore_fallback_scope_starts_in_the_parent_slice_of_the_original(w):
    dev = BASE + "/app.slice/app-dev.slice/run-b.scope"
    for pid in (10, 11):
        _stat(w.proc, pid, 100 + pid, cg=dev)
    (w.cg / dev.lstrip("/")).mkdir(parents=True)
    be = w.backend()
    lo.lower(7, backend=be, attr=Attr({10: ISSUE7, 11: ISSUE7}), proc_root=str(w.proc))
    os.rmdir(w.cg / dev.lstrip("/"))                        # 원래 scope 는 비어 사라졌다
    w.calls.clear()
    got = lo.restore(7, backend=be, attr=Attr({}), proc_root=str(w.proc))
    assert got["moved"] == 2 and lo.lowered() == set()
    (call,) = w.busctl()
    assert call[call.index("Slice") + 2] == "app-dev.slice" and call[8].startswith("wdback-i7-")


def test_home_slice_reads_the_nearest_slice_under_the_manager(w):
    be = w.backend()
    assert be.home_slice(BASE + "/app.slice/app-dev.slice/run-b.scope") == "app-dev.slice"
    assert be.home_slice(BASE + "/app.slice/run-a.scope") == "app.slice"
    assert be.home_slice(TMUX) == lo.HOME_SLICE                                     # 매니저 바로 밑 — slice 가 없다
    assert be.home_slice("/user.slice/user-1000.slice/session-3.scope") == lo.HOME_SLICE   # 매니저 밖의 slice 는 쓰지 않는다


def test_restore_puts_back_the_recorded_ionice(w):
    for pid, start, io in ((10, 110, "idle"), (11, 111, "best-effort: prio 7"), (12, 112, "none: prio 0"), (13, 113, None)):
        _stat(w.proc, pid, start)
        if io:
            w.io[pid] = io
    be = w.backend()
    lo.lower(7, backend=be, attr=Attr({p: ISSUE7 for p in (10, 11, 12, 13)}), proc_root=str(w.proc))
    assert lo.load()["7"]["orig"]["10:110"]["io"] == [3, 0] and lo.load()["7"]["orig"]["11:111"]["io"] == [2, 7]
    w.calls.clear()
    lo.restore(7, backend=be, attr=Attr({}), proc_root=str(w.proc))
    assert sorted(w.ionice()) == sorted([["ionice", "-c", "3", "-p", "10"], ["ionice", "-c", "2", "-n", "7", "-p", "11"],
                                         ["ionice", "-c", "0", "-p", "12"], ["ionice", "-c", "2", "-n", "4", "-p", "13"]])


@pytest.mark.parametrize("out, want", [("none: prio 0", [0, 0]), ("best-effort: prio 4", [2, 4]), ("idle", [3, 0]),
                                       ("realtime: prio 1", [1, 1]), ("what", None), ("", None)])
def test_io_of_parses_ionice(out, want):
    assert lo.io_of(lambda argv: (0, out + "\n"), 5) == want
    assert lo.io_of(lambda argv: (1, out), 5) is None


def test_restore_partial_failure_keeps_the_entry_restoring_and_the_keeper_retries(w):
    be = _lowered(w)
    w.stuck.add(11)                                         # 11 은 지금 원래 자리로 못 돌아간다
    got = lo.restore(7, backend=be, attr=Attr({}), proc_root=str(w.proc))
    assert (got["moved"], got["skipped"]) == (2, 1) and "지키는 스레드가 다시 되돌린다" in got["msg"]
    assert w.where(11) == SCOPE7 and lo.lowered() == {7} and lo.load()["7"]["restoring"] is True     # 화면은 계속 「되돌리기」
    _stat(w.proc, 20, 120)                                  # 되돌리는 중에 새로 뜬 이 이슈 프로세스 — 넣지 않는다
    attr = Attr({10: ISSUE7, 11: ISSUE7, 12: ISSUE7, 20: ISSUE7})
    logs = []
    got = lo.keep_once(backend=be, attr=attr, proc_root=str(w.proc), issue_state=lambda n: "doing", log=lambda n, t: logs.append(t))
    assert got["moved"] == {} and got["restored"] == [] and w.where(20) == TMUX and lo.lowered() == {7} and logs == []
    w.stuck.clear()
    got = lo.keep_once(backend=be, attr=attr, proc_root=str(w.proc), issue_state=lambda n: "doing", log=lambda n, t: logs.append(t))
    assert got["restored"] == [7] and w.where(11) == APP and w.where(20) == TMUX and lo.lowered() == set()
    assert len(logs) == 1 and logs[0].startswith("[되돌리기] 칸에 남았던 프로세스를 마저 되돌렸다")


def test_closed_issue_auto_restore_also_waits_until_the_scope_is_empty(w):
    be = _lowered(w)
    w.stuck.add(11)
    logs = []
    got = lo.keep_once(backend=be, attr=Attr({}), proc_root=str(w.proc), issue_state=lambda n: "done", log=lambda n, t: logs.append(t))
    assert got["restored"] == [] and lo.load()["7"]["restoring"] is True and logs == []
    w.stuck.clear()
    got = lo.keep_once(backend=be, attr=Attr({}), proc_root=str(w.proc), issue_state=lambda n: "done", log=lambda n, t: logs.append(t))
    assert got["restored"] == [7] and lo.lowered() == set() and logs[0].startswith("[되돌리기] 이슈가 닫혀")


def test_lowering_again_stops_restoring(w):
    be = _lowered(w)
    w.stuck.add(11)
    lo.restore(7, backend=be, attr=Attr({}), proc_root=str(w.proc))
    lo.lower(7, backend=be, attr=Attr({}), proc_root=str(w.proc))
    assert "restoring" not in lo.load()["7"]


def test_restore_refuses_without_user_systemd(w):
    _lowered(w)
    got = lo.restore(7, backend=w.backend(avail=False), attr=Attr({}), proc_root=str(w.proc))
    assert got["ok"] is False and got["msg"] == lo.NO_SYSTEMD and lo.lowered() == {7}


def test_state_round_trip_and_broken_file_is_empty(w):
    lo.save({"7": {"at": "x", "by": "user", "orig": {"1:2": "/a"}}, "junk": {}})
    assert lo.load() == {"7": {"at": "x", "by": "user", "orig": {"1:2": "/a"}}}
    open(lo.STATE_PATH, "w").write("{not json")
    assert lo.load() == {} and lo.lowered() == set()


def test_state_path_from_env_reaches_other_processes(monkeypatch, tmp_path):
    """사본 콘솔은 상태 자리를 환경으로 준다 — 미리 짓기 프로세스(목록·폰 시트)는 콘솔 안 대입을 못 보고 환경만 물려받는다.
    대입만 하던 때는 낮춘 뒤에도 목록이 「낮추기」를 그렸다(독립 확인 12-15). 시험 대입(`STATE_PATH`)이 환경보다 먼저다."""
    p = tmp_path / "copy-run" / "issueload-low.json"
    p.parent.mkdir()
    p.write_text(json.dumps({"7": {"at": "x", "by": "user", "orig": {}}}), encoding="utf-8")
    monkeypatch.setenv(lo.STATE_ENV, str(p))
    monkeypatch.setattr(lo, "STATE_PATH", "")
    assert lo._state_path() == str(p) and lo.lowered() == {7}
    monkeypatch.setattr(lo, "STATE_PATH", str(tmp_path / "test.json"))
    assert lo._state_path() == str(tmp_path / "test.json") and lo.lowered() == set()


# ── nice 길 ─────────────────────────────────────────────────────────────────

def test_nice_backend_lowers_cpu_but_restores_only_io(w):
    seen = []
    be = lo.NiceBackend(run=w.run, proc_root=str(w.proc), setprio=lambda pid, v: seen.append((pid, v)))
    _stat(w.proc, 10, 110)
    got = lo.lower(7, backend=be, attr=Attr({10: ISSUE7}), proc_root=str(w.proc))
    assert seen == [(10, 19)] and got["moved"] == 1 and "되돌리지 못한다" in got["msg"]
    got = lo.restore(7, backend=be, attr=Attr({10: ISSUE7}), proc_root=str(w.proc))
    assert got["moved"] == 1 and "되돌리지 못한다" in got["msg"] and seen == [(10, 19)]
    assert w.ionice()[-1] == ["ionice", "-c", "2", "-n", "4", "-p", "10"]


def test_default_backend_is_cgroup():
    assert lo.BACKEND_KIND == "cgroup" and isinstance(lo.make_backend(), lo.CgroupBackend)
    assert isinstance(lo.make_backend("nice"), lo.NiceBackend)


# ── 지키는 스레드 한 회차 ───────────────────────────────────────────────────

def test_keep_once_does_nothing_when_nothing_is_lowered(w):
    got = lo.keep_once(backend=w.backend(), attr=Attr({10: ISSUE7}), proc_root=str(w.proc), issue_state=lambda n: "doing")
    assert got == {"moved": {}, "evicted": {}, "restored": []} and w.calls == []


def test_keep_once_moves_new_processes_of_lowered_issues_only(w):
    be = _lowered(w)
    _stat(w.proc, 20, 120)                                  # 낮춘 뒤 새로 뜬 이 이슈 프로세스
    _stat(w.proc, 21, 121)                                  # 낮추지 않은 이슈의 프로세스
    attr = Attr({10: ISSUE7, 11: ISSUE7, 12: ISSUE7, 20: ISSUE7, 21: (("issue", 8), False)})
    got = lo.keep_once(backend=be, attr=attr, proc_root=str(w.proc), issue_state=lambda n: "doing")
    assert got == {"moved": {7: 1}, "evicted": {}, "restored": []}
    assert w.where(20) == SCOPE7 and w.where(21) == TMUX
    assert lo.load()["7"]["orig"]["20:120"] == {"cg": TMUX, "io": None}


ESQ = BASE + "/esqgate.slice/run-r1.scope"


def test_lower_and_keeper_leave_already_low_gate_runs_alone(w):
    """머지 게이트 꼴 낮은 실행(`esqgate.slice`)은 이미 낮다 — 옮기면 되돌리기가 그것을 올린다."""
    _stat(w.proc, 10, 110)
    _stat(w.proc, 11, 111, cg=ESQ)
    (w.cg / ESQ.lstrip("/")).mkdir(parents=True)
    be = w.backend()
    attr = Attr({10: ISSUE7, 11: ISSUE7})
    got = lo.lower(7, backend=be, attr=attr, proc_root=str(w.proc))
    assert (got["moved"], got["skipped"]) == (1, 0) and w.where(11) == ESQ and "11:111" not in lo.load()["7"]["orig"]
    got = lo.keep_once(backend=be, attr=attr, proc_root=str(w.proc), issue_state=lambda n: "doing")
    assert got["moved"] == {} and w.where(11) == ESQ
    lo.restore(7, backend=be, attr=Attr({}), proc_root=str(w.proc))
    assert w.where(11) == ESQ and not any(c[-1] == "11" for c in w.ionice())


def test_keep_once_evicts_what_is_not_this_issue_from_the_scope(w):
    """칸 안에서 태어난 공유 데몬·다른 이슈·세션 본체는 이슈의 가장 흔한 원래 자리로, ionice best-effort 4 로 내보낸다."""
    be = _lowered(w)
    for pid in (30, 31, 32, 33, 34):
        _stat(w.proc, pid, 100 + pid, cg=SCOPE7)
    attr = Attr({10: ISSUE7, 11: ISSUE7, 12: ISSUE7, 30: (("shared", "gradle"), False), 31: (("shared", "kotlin"), False),
                 32: (("issue", 8), False), 33: (("issue", 7), True), 34: ISSUE7})
    got = lo.keep_once(backend=be, attr=attr, proc_root=str(w.proc), issue_state=lambda n: "doing")
    assert got["evicted"] == {7: 4} and got["moved"] == {}
    assert [w.where(p) for p in (30, 31, 32, 33)] == [TMUX] * 4 and w.where(34) == SCOPE7    # TMUX 가 둘(10·12)로 가장 흔하다
    assert w.ionice() == [["ionice", "-c", "2", "-n", "4", "-p", "30", "31", "32", "33"]]
    assert lo.lowered() == {7}


def test_keep_once_evicts_into_a_parent_slice_scope_when_no_home_is_left(w):
    be = _lowered(w)
    for p in (TMUX, APP):
        os.rmdir(w.cg / p.lstrip("/"))
    _stat(w.proc, 30, 130, cg=SCOPE7)
    lo.keep_once(backend=be, attr=Attr({10: ISSUE7, 11: ISSUE7, 12: ISSUE7, 30: (("shared", "gradle"), False)}),
                 proc_root=str(w.proc), issue_state=lambda n: "doing")
    assert w.where(30).startswith(f"{BASE}/app.slice/wdback-i7-") and w.where(10) == SCOPE7


def test_dead_pids_are_pruned_from_orig_but_the_common_home_is_kept(w):
    be = _lowered(w)
    for pid in (10, 12):                                    # TMUX 에서 온 둘이 끝났다
        os.remove(w.proc / str(pid) / "stat")
    _stat(w.proc, 11, 999, cg=SCOPE7)                       # 11 번은 다른 프로세스가 받았다
    _stat(w.proc, 20, 120)
    lo.keep_once(backend=be, attr=Attr({20: ISSUE7}), proc_root=str(w.proc), issue_state=lambda n: "doing")
    ent = lo.load()["7"]
    assert set(ent["orig"]) == {"20:120"} and ent["home"] == TMUX


def test_manager_cgroup_is_not_cached_while_empty(w):
    answers = iter([(1, ""), (0, BASE + "\n")])
    be = lo.CgroupBackend(run=lambda argv: next(answers), cg_root=str(w.cg), proc_root=str(w.proc), avail=lambda: True)
    assert be.movable(TMUX) is False                        # 아직 못 읽었다 — 빈 값을 들고 있지 않는다
    assert be.movable(TMUX) is True and be.movable(TMUX) is True      # 다시 물어 읽었고, 읽은 값은 들고 있는다


@pytest.mark.parametrize("state, logged", [("done", True), (None, False)])
def test_keep_once_restores_closed_or_deleted_issue(w, state, logged):
    be = _lowered(w)
    logs = []
    got = lo.keep_once(backend=be, attr=Attr({}), proc_root=str(w.proc), issue_state=lambda n: state,
                       log=lambda n, t: logs.append((n, t)))
    assert got["restored"] == [7] and lo.lowered() == set() and w.where(10) == TMUX
    assert bool(logs) == logged and (not logs or logs[0][1].startswith("[되돌리기] 이슈가 닫혀"))


def test_keep_once_does_not_restore_when_state_is_unknown(w):
    be = _lowered(w)
    got = lo.keep_once(backend=be, attr=Attr({}), proc_root=str(w.proc), issue_state=lambda n: "?")
    assert got["restored"] == [] and lo.lowered() == {7}


# ── 동작 표 경로 ────────────────────────────────────────────────────────────

def _routes(monkeypatch, w, avail=True):
    monkeypatch.setattr(lo, "BACKEND", w.backend(avail=avail))
    monkeypatch.setattr(lo, "all_procs", lambda root="/proc": [(10, 110)])
    monkeypatch.setattr(lo, "own_line", lambda root="/proc", pid=None: {1})
    monkeypatch.setattr(lo, "_start", lambda root, pid: 110)
    _stat(w.proc, 10, 110)
    monkeypatch.setattr(lo.BACKEND, "proc_root", str(w.proc))


def test_routes_lower_and_restore_log_and_go_back(monkeypatch, w):
    import console
    conn = tracker.connect()
    iid = new_issue(conn, "무거운 이슈")
    conn.close()
    _routes(monkeypatch, w)
    monkeypatch.setattr(lo.issueload, "ATTR", Attr({10: (("issue", iid), False)}))
    assert console.ISSUE_FORM_ACTIONS["lower"] == "handle_lower" and console.parse_issue_path(f"/issues/{iid}/lower") == (iid, "lower")
    assert console.issue_form_action(iid, "lower", {"back": ["flow"]}) == (200, "", "/issues")
    assert lo.lowered() == {iid} and w.where(10) == f"{BASE}/wdlow.slice/wdlow-i{iid}.scope"
    code, _b, loc = console.issue_form_action(iid, "restore", {})
    assert code == 200 and loc.startswith(f"/issues/{iid}") and w.where(10) == TMUX and lo.lowered() == set()
    conn = tracker.connect()
    logs = [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]
    conn.close()
    assert logs[-2:] == ["[낮추기] 프로세스 1개를 낮은 CPU 칸으로 옮겼다", "[되돌리기] 프로세스 1개를 원래 자리로 되돌렸다"]


def test_route_refuses_without_user_systemd(monkeypatch, w):
    conn = tracker.connect()
    iid = new_issue(conn, "무거운 이슈")
    conn.close()
    _routes(monkeypatch, w, avail=False)
    code, body, loc = issues.handle_lower(iid, {"back": ["flow"]})
    assert code == 400 and lo.NO_SYSTEMD in body and loc == "" and lo.lowered() == set()


def test_route_unknown_issue_is_404(monkeypatch, w):
    _routes(monkeypatch, w)
    assert issues.handle_restore(987654, {})[0] == 404


# ── 판·시트 줄 ──────────────────────────────────────────────────────────────

def test_panel_offers_lower_with_a_warning_for_a_running_issue():
    r = _run_row()
    assert "lower" in _keys(r) and "restore" not in _keys(r)
    html = _line(r, "lower")
    assert 'action="/issues/5/lower"' in html and "낮추기" in html and "trending_down" in html
    assert "시간 초과로 질 수 있다" in html and "onsubmit=" in html


def test_panel_offers_restore_for_a_lowered_issue_on_phone_and_desktop():
    r = dict(_run_row(), low=True)
    for phone in (False, True):
        keys = _keys(r, phone=phone)
        assert "restore" in keys and "lower" not in keys
    html = _line(r, "restore")
    assert 'action="/issues/5/restore"' in html and "되돌리기" in html and "onsubmit=" not in html


def test_panel_has_no_lower_for_a_done_issue():
    r = _run_row()
    r["issue"] = dict(r["issue"], state="done")
    assert "lower" not in _keys(r)


def test_rows_carry_the_low_flag_from_the_state_file():
    lo.save({"5": {"at": "x", "by": "user", "orig": {}}})
    out = flow.attach_shortcuts([{"iid": 5, "free": False}, {"iid": 6, "free": False}, {"iid": None, "free": True}], links.Probe())
    assert [r["low"] for r in out] == [True, False, False]


def test_load_reply_lists_lowered_issues():
    class S:
        def view(self):
            return {"procs": {"state": "off"}}

    lo.save({"5": {"at": "x", "by": "user", "orig": {}}})
    assert lo.issueload.load_reply(S(), Attr({}), lo.lowered())["low"] == [5]


def test_line_groups_know_the_new_keys():
    assert fv.LINE_GROUP["lower"] == fv.LINE_GROUP["restore"] == 3
