"""머지 워커가 무거운 시험 줄에 선다(이슈 #20701 판 2) — 전체 시험이 드는 요청은 자리(`lineseat`)를 두고 `approved` 로 남고, 불리면 돈다.

그물의 축: ① 기다리는 요청은 워커를 붙잡지 않고 뒤의 짧은 점검을 막지 않는다 ② 불린 요청은 원장의 자리와 `heavy.lock` 을 쥐고 돈다
③ 못 돌면 온 때를 지닌 채 줄로 돌아가고 보류로 세지 않는다 ④ 돌 필요가 없으면 줄에 안 선다.

저장소와 게이트 명령은 진짜다. 게이트는 `gate.sh` 이고 받은 인자를 적어 무엇이 돌았나 안다. 차례는 펌프 대신 `pcs.run_turn` 을
시험이 부른다."""
import datetime
import json
import os
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import config  # noqa: E402
import linepump  # noqa: E402
import lineseat  # noqa: E402
import defaults  # noqa: E402
import merge_queue  # noqa: E402
import merge_worker  # noqa: E402
import pcrun  # noqa: E402
import pcs  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import _sh, conn, repo  # noqa: E402,F401 — fixture·헬퍼 재사용
from test_merge_worker_ledger import (  # noqa: E402,F401
    RUN, SKIP, WAIT, _commit_cli, _finishes, _plans, led,
)

TOWER = {"name": "tower", "ssh": "local", "takes": True, "reasons": [], "sample": {"version": pcs.LINE_AGENT_MIN}}
LG = {**TOWER, "name": "lg", "ssh": "u@lg"}
CAME = "2026-12-01T09:00:00"

GATE = """#!/bin/sh
d="$LINE_DIR"
echo "$1" >> "$d/gate"
echo "시험 : 실행됨"
exit "$(cat "$d/gate-rc" 2>/dev/null || echo 0)"
"""
CLIENT = """#!/bin/sh
d="$LINE_DIR"
echo "$WATCHDOG_LINE_TICKET" >> "$d/ticket"
cat "$d/out" 2>/dev/null
exit "$(cat "$d/rc" 2>/dev/null || echo 0)"
"""


class Line:
    def __init__(self, conn, repo, d, monkeypatch):               # noqa: F811
        self.conn, self.repo, self.d, self.mp, self.notes = conn, repo, d, monkeypatch, []

    def request(self, branch="feature", files=None):
        """요청 하나 — `files` 를 주면 그 커밋을 담은 새 브랜치다."""
        if files:
            _sh(self.repo, "checkout", "-b", branch, "develop")
            for name in files:
                (self.repo / name).write_text(branch + "\n")
            _sh(self.repo, "add", ".")
            _sh(self.repo, "commit", "-m", branch)
            _sh(self.repo, "checkout", "develop")
        iid = tracker.create(self.conn, branch, size="M")
        rid = tracker.merge_req_create(self.conn, iid, branch, "초록")
        tracker.merge_req_mark(self.conn, rid, "approved", "")
        self.conn.execute("UPDATE merge_request SET created=? WHERE id=?", (CAME, rid))
        self.conn.commit()
        return rid

    def drain(self):
        out = merge_worker.drain(repo="edge")
        assert "error" not in out, out
        return out

    def req(self, rid):
        return tracker.merge_req(self.conn, rid)

    def seat(self, rid):
        """그 요청의 마지막 자리(끝난 것도)."""
        r = self.conn.execute("SELECT * FROM pc_run WHERE waiter=? ORDER BY id DESC LIMIT 1", (f"merge:{rid}",)).fetchone()
        return dict(r) if r else None

    def call(self, rid, pc=TOWER):
        """펌프 대신 한 번 묻는다 — `pc` 만 비어 있는 때다."""
        return call(self.conn, rid, pc)

    def gates(self, name="gate"):
        p = self.d / name
        return p.read_text().split() if p.exists() else []

    def local(self):
        self.mp.delitem(config.MERGE_REPOS["edge"], "remote", raising=False)

    def client(self, rc=0, out=""):
        (self.d / "rc").write_text(str(rc))
        (self.d / "out").write_text(out)


def call(conn, rid, pc):                                          # noqa: F811
    seat = lineseat.seats(conn, now=time.time())[f"merge:{rid}"]
    got = pcs.run_turn(conn, seat["id"], now=time.time(), board=[pc], tower=True, remote=True, skip=())
    assert got["pc"] == pc["name"], got
    return seat["id"]


@pytest.fixture
def line(repo, conn, tmp_path, monkeypatch):                      # noqa: F811
    """줄에 서는 저장소 — develop 에 게이트와 가짜 `bin/pc-run`. 등록 PC 는 이 머신(tower)과 lg 다."""
    d = tmp_path / "line"
    d.mkdir()
    monkeypatch.setenv("LINE_DIR", str(d))
    (repo / "bin").mkdir()
    for path, text in (("gate.sh", GATE), ("bin/pc-run", CLIENT)):
        (repo / path).write_text(text)
        (repo / path).chmod(0o755)
    _sh(repo, "add", ".")
    _sh(repo, "commit", "-m", "게이트")
    for k, v in {"gate": ["./gate.sh", "full"], "gate_marks": ("시험 : 실행됨",), "gate_timeout": 60}.items():
        monkeypatch.setitem(config.MERGE_REPOS["edge"], k, v)
    for i, p in enumerate((TOWER, LG)):
        conn.execute("INSERT INTO pc(name,ssh,rank,created,updated) VALUES(?,?,?,'','')", (p["name"], p["ssh"], i))
    conn.commit()
    monkeypatch.setattr(pcrun, "LINE_LOCK_S", 0)
    w = Line(conn, repo, d, monkeypatch)
    monkeypatch.setattr(merge_worker, "_notify", lambda row, title, msg, **kw: w.notes.append((title, msg)))
    monkeypatch.setattr(merge_worker, "launch_repair", lambda *a, **kw: None)
    return w


@pytest.fixture
def quick(line, monkeypatch):
    """요청마다 짧은 점검만 받고, `core.txt` 를 고친 것만 전체 시험을 먼저 받는 저장소."""
    line.local()
    for k, v in {"gate_all": ["./gate.sh", "all"], "gate_rerun": ["./gate.sh", "rerun"],
                 "quick": {"cmd": ["./gate.sh", "light"], "marks": ("시험 : 실행됨",), "timeout": 30,
                           "full_paths": ("core.txt",), "full_grep": ""}}.items():
        monkeypatch.setitem(config.MERGE_REPOS["edge"], k, v)
    return line


def _epoch(text):
    return int(datetime.datetime.fromisoformat(text).timestamp())


def _outside():
    """줄 밖에서 시작한 시험이 쥔 잠금."""
    return pcrun.heavy_slot(wait_s=0)


# ── 줄에 선다 ─────────────────────────────────────────────

def test_heavy_request_takes_a_seat_and_stays_approved(line):
    rid = line.request()
    assert line.drain()["held"] == 1
    seat = line.seat(rid)
    assert (line.req(rid)["state"], line.req(rid)["detail"]) == ("approved", merge_worker.LINE_WAIT)
    assert (seat["state"], seat["came"], seat["caller"], seat["kind"], seat["label"], seat["issue_id"]) == (
        "queued", _epoch(CAME), "merge", "esq-test", f"merge #{rid} feature", line.req(rid)["issue_id"])
    assert '"tower": false, "remote": true' in seat["line"]
    line.drain()                                    # 다음 패스는 집지도 않는다
    assert line.seat(rid)["id"] == seat["id"] and not line.gates() and not line.gates("ticket") and not line.notes


def test_without_remote_the_seat_is_for_this_machine(line):
    line.local()
    rid = line.request()
    line.drain()
    assert line.seat(rid)["kind"] == "gate" and '"tower": true, "remote": false' in line.seat(rid)["line"]


def test_light_request_passes_the_waiting_one(quick):
    heavy, light = quick.request("one", ["core.txt"]), quick.request("two", ["x.txt"])
    out = quick.drain()
    assert (out["merged"], out["held"], quick.gates()) == (1, 1, ["light"])
    assert quick.req(heavy)["detail"] == merge_worker.LINE_WAIT and quick.req(light)["state"] == "merged"
    assert quick.seat(light) is None
    later = quick.request("three", ["y.txt"])
    assert quick.drain()["held"] == 0 and quick.req(later)["state"] == "merged"


def test_called_while_the_worker_was_busy_runs_in_the_same_pass(quick, monkeypatch):
    heavy, light = quick.request("one", ["core.txt"]), quick.request("two", ["x.txt"])
    real = merge_worker._run_gate_cmd

    def busy(cmd, *a, **kw):
        if cmd[-1] == "light":
            quick.call(heavy)
        return real(cmd, *a, **kw)
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", busy)
    assert quick.drain()["merged"] == 2
    assert quick.gates() == ["light", "full"] and quick.req(heavy)["state"] == quick.req(light)["state"] == "merged"
    assert (quick.seat(heavy)["state"], quick.seat(heavy)["rc"]) == ("done", 0)


# ── 불려서 돈다 ─────────────────────────────────────────────

def test_called_request_runs_with_the_heavy_lock_and_merges(line, monkeypatch):
    line.local()
    rid = line.request()
    line.drain()
    sid, seen = line.call(rid), []
    real = merge_worker._run_gate_cmd

    def during(*a, **kw):
        seen.append((pcrun.heavy_slot(wait_s=0), line.seat(rid)["state"], line.req(rid)["state"]))
        return real(*a, **kw)
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", during)
    assert line.drain()["merged"] == 1
    assert seen == [(None, "running", "running")]
    seat = line.seat(rid)
    assert (seat["id"], seat["state"], seat["rc"], seat["pc"]) == (sid, "done", 0, "tower")
    free = pcrun.heavy_slot(wait_s=0)
    assert free is not None and merge_worker._SEAT.get() is None
    free.close()


def test_red_gate_closes_the_seat(line):
    defaults.put(line.conn, "gate.red_again", "off")      # 떨어지는 빨강의 자리를 잰다. 다시 서는 첫 빨강은 test_merge_red_again 이 잰다(#20837)
    line.local()
    rid = line.request()
    line.drain()
    line.call(rid)
    (line.d / "gate-rc").write_text("1")
    line.drain()
    assert line.req(rid)["state"] == "failed" and (line.seat(rid)["state"], line.seat(rid)["rc"]) == ("done", 1)


def test_worker_error_still_frees_the_seat(line, monkeypatch):
    line.local()
    rid = line.request()
    line.drain()
    line.call(rid)

    def boom(*a, **kw):
        raise RuntimeError("터졌다")
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", boom)
    line.drain()
    assert line.req(rid)["state"] == "failed" and line.seat(rid)["state"] == "failed"
    pcrun.heavy_slot(wait_s=0).close()


def test_outside_run_sends_it_back_to_the_line(line):
    line.local()
    rid = line.request()
    line.drain()
    sid = line.call(rid)
    old = _outside()
    try:
        assert line.drain()["merged"] == 0
    finally:
        old.close()
    seat = line.seat(rid)
    assert (line.req(rid)["state"], line.req(rid)["detail"], line.gates()) == ("approved", merge_worker.LINE_WAIT, [])
    assert (seat["id"], seat["state"], seat["came"], seat["pc"]) == (sid, "queued", _epoch(CAME), "")
    assert "줄 밖에서 시작한 시험이 돌고 있다" in seat["note"] and '"refused": {"tower"' in seat["line"] and not line.notes


def test_the_quick_check_holds_no_lock(quick):
    """짧은 점검은 이 머신에서 무거운 시험이 도는 동안에도 돌고, 제가 도는 동안 잠금을 쥐지 않는다."""
    rid, held, real = quick.request("two", ["x.txt"]), [], merge_worker._run_gate_cmd

    def look(*a, **kw):
        held.append(_outside())
        held[-1].close()
        return real(*a, **kw)
    quick.mp.setattr(merge_worker, "_run_gate_cmd", look)
    quick.drain()
    assert quick.req(rid)["state"] == "merged" and quick.gates() == ["light"] and len(held) == 1
    rid, other = quick.request("three", ["y.txt"]), _outside()
    quick.mp.setattr(merge_worker, "_run_gate_cmd", real)
    quick.drain()
    other.close()
    assert quick.req(rid)["state"] == "merged"


def test_second_full_run_and_base_rerun_share_one_seat(quick, monkeypatch):
    """앞 판이 짧은 점검에서 멈추고 그 빨강이 base 탓이면 끝까지 한 번 더 돈다 — 셋 다 한 잠금 안이다."""
    rid = quick.request("one", ["core.txt"])
    quick.drain()
    quick.call(rid)
    held = []

    def base(*a):
        held.append(pcrun.heavy_slot(wait_s=0))
        return merge_worker.gatefail.Sorted({}, [("시험", "t")], [], [], ""), True, ""
    monkeypatch.setattr(merge_worker, "_sort_red", base)
    monkeypatch.setattr(merge_worker.gatefail, "ran_all", lambda *a: len(quick.gates()) == 2)
    (quick.d / "gate-rc").write_text("1")
    assert quick.drain()["merged"] == 1
    assert quick.gates() == ["full", "all"] and held == [None, None]
    assert quick.conn.execute("SELECT count(*) FROM pc_run").fetchone()[0] == 1


def test_second_try_of_an_unsure_red_ends_though_the_line_rewrites_its_text(quick):
    """누구 탓인지 못 가린 전체 시험은 한 번만 다시 선다(이슈 #20837). 줄에 서면서 행의 글이 덮여도 두 번째 판에서 끝난다."""
    rid = quick.request("one", ["core.txt"])
    (quick.d / "gate-rc").write_text("1")
    quick.drain()
    quick.call(rid)
    quick.drain()
    assert quick.req(rid)["state"] == "approved" and quick.req(rid)["detail"].startswith(merge_worker.AGAIN_WAIT)
    quick.drain()
    assert quick.req(rid)["detail"] == merge_worker.LINE_WAIT and quick.gates() == ["full"]
    quick.call(rid)
    quick.drain()
    row = quick.req(rid)
    assert row["state"] == "failed" and merge_worker.UNSURE_HEAD in row["detail"] and quick.gates() == ["full", "full"]
    assert [t for t, _m in quick.notes] == []


# ── 다른 PC ─────────────────────────────────────────────

def test_called_elsewhere_passes_the_ticket(line):
    rid = line.request()
    line.drain()
    sid = line.call(rid, LG)
    line.client(0, "시험 : 실행됨\n")
    assert line.drain()["merged"] == 1
    assert line.gates("ticket") == [f"{sid}:lg"] and not line.gates()
    pcrun.heavy_slot(wait_s=0).close()


@pytest.mark.parametrize("told", [True, False])
def test_back_to_the_line_is_not_a_hold(line, monkeypatch, told):
    """75 는 줄로 돌아간 것이다. 보통은 `pc-run` 이 행을 되돌려 놓았고(`told`), 그 알림이 콘솔에 못 닿았으면 워커가 되돌린다."""
    rid = line.request()
    line.drain()
    sid = line.call(rid, LG)
    line.client(75, "PC-RUN 줄로 돌아간다 — lg 메모리가 모자란다\n")
    real = merge_worker._run_remote_client

    def client(*a, **kw):
        got = real(*a, **kw)
        if told:
            pcs.run_update(line.conn, sid, now=time.time(), state="queued", pc="")
        return got
    monkeypatch.setattr(merge_worker, "_run_remote_client", client)
    line.drain()
    assert line.req(rid)["state"] == "approved"
    assert line.req(rid)["detail"] == "대기: 줄로 돌아갔다 — lg 메모리가 모자란다"
    seat = line.seat(rid)
    assert (seat["id"], seat["state"], seat["pc"], seat["ended"], seat["came"]) == (sid, "queued", "", "", _epoch(CAME))
    assert '"refused": {"lg"' in seat["line"] and not line.gates() and not line.notes


def test_a_call_that_came_right_after_going_back_is_kept(line, monkeypatch):
    """`pc-run` 이 줄로 되돌린 행을 워커가 정리하는 사이 다시 불렀으면 그 부름으로 같은 패스에서 돈다."""
    rid = line.request()
    line.drain()
    sid = line.call(rid, LG)
    line.client(75, "PC-RUN 줄로 돌아간다 — lg 가 안 닿는다\n")
    real = merge_worker._run_remote_client

    def client(*a, **kw):
        got = real(*a, **kw)
        pcs.run_update(line.conn, sid, now=time.time(), state="queued", pc="")
        line.call(rid, TOWER)
        return got
    monkeypatch.setattr(merge_worker, "_run_remote_client", client)
    assert line.drain()["merged"] == 1 and line.gates() == ["full"]


def test_infra_with_a_seat_does_not_run_here(line):
    rid = line.request()
    line.drain()
    line.call(rid, LG)
    line.client(69, pcrun.infra_line("lg 가 꺼졌다") + "\n")
    line.drain()
    assert line.req(rid)["detail"].startswith("보류(1/3): 원격 게이트 인프라 실패 — lg 가 꺼졌다")
    assert line.seat(rid)["state"] == "failed" and not line.gates()
    line.drain()                                    # 다음 패스는 새로 줄을 서고 보류 수를 지닌다
    assert line.req(rid)["detail"] == merge_worker.LINE_WAIT + " · 보류 1/3 유지" and line.seat(rid)["state"] == "queued"


def test_remote_turned_off_after_the_call(line):
    rid = line.request()
    line.drain()
    line.call(rid, LG)
    open(config.PCRUN_OFF, "w").close()
    line.drain()
    assert line.req(rid)["state"] == "approved" and line.req(rid)["detail"].startswith(merge_worker.WAIT_PREFIX)
    assert line.seat(rid)["state"] == "cancelled" and not line.gates() and not line.gates("ticket")


# ── 기록 ─────────────────────────────────────────────

def test_ledger_green_skips_the_line(line, led):                  # noqa: F811
    _commit_cli(line.repo)
    _plans(led, default=SKIP)
    config.MERGE_REPOS["edge"]["gate_marks"] = ("  test task : 실행됨",)
    line.request()
    assert line.drain()["merged"] == 1
    assert not line.gates() and line.conn.execute("SELECT count(*) FROM pc_run").fetchone()[0] == 0


def test_ledger_claim_is_closed_before_waiting(line, led):        # noqa: F811
    _commit_cli(line.repo)
    _plans(led, default=RUN)
    rid = line.request()
    line.drain()
    assert line.req(rid)["detail"] == merge_worker.LINE_WAIT and line.seat(rid)["state"] == "queued"
    assert ["--state infra" in f for f in _finishes(led)] == [True]


def test_ledger_wait_does_not_hold_a_pc(line, led, monkeypatch):  # noqa: F811
    _commit_cli(line.repo)
    _plans(led, RUN, default=WAIT)
    slept = []
    monkeypatch.setattr(merge_worker, "_sleep", slept.append)
    rid = line.request()
    line.drain()                                    # 줄에 선다
    line.call(rid, LG)
    line.drain()                                    # 불렸는데 그새 남이 같은 트리를 돈다
    assert line.req(rid)["detail"].startswith("대기: 같은 트리를") and line.seat(rid)["state"] == "cancelled"
    line.drain()
    assert not slept and not line.gates("ticket") and line.conn.execute("SELECT count(*) FROM pc_run").fetchone()[0] == 1


# ── 줄이 안 돌 때 ─────────────────────────────────────────────

def test_blind_seat_runs_here_only_when_nothing_else_does(line):
    rid = line.request()
    line.drain()
    line.conn.execute("UPDATE pc_run SET beat=beat-?", (int(pcrun.LINE_BLIND_S) + 5,))
    line.conn.commit()
    old = _outside()
    line.drain()
    assert line.req(rid)["state"] == "approved" and line.seat(rid)["state"] == "queued" and not line.gates()
    old.close()
    assert line.drain()["merged"] == 1
    assert line.gates() == ["full"] and not line.gates("ticket")          # 원격을 선언했어도 이 머신이다
    assert (line.seat(rid)["state"], line.seat(rid)["pc"]) == ("done", "tower")


@pytest.mark.parametrize("name", ["", "tower"])
def test_a_request_without_any_pc_runs_here_out_of_turn(line, monkeypatch, name):
    """이 머신이 등록부에 없거나 빼 뒀고 받는 다른 PC 도 없다 — 2분 뒤 펌프가 워커를 띄우고, 워커는 잠금을 바로 쥘 수 있을 때만 돈다."""
    if not name:
        line.conn.execute("DELETE FROM pc WHERE ssh='local'")
        line.conn.commit()
    rid = line.request()
    line.drain()
    woke, now = [], time.time()

    def tick(at, board):
        return linepump.tick(line.conn, at, board=board, spawn_merge=lambda repo: woke.append(repo) or True, launch_job=None, emit=None)
    off = [{**p, "takes": False, "reasons": [{"code": "off"}]} for p in (TOWER, LG) if name or p is LG]
    for ago in (125, 60, 0):
        assert not line.gates()
        line.drain()
        tick(now - ago, off)
    assert woke == ["edge"]
    old = _outside()
    line.drain()
    assert (line.req(rid)["state"], line.seat(rid)["state"], line.gates()) == ("approved", "queued", [])
    old.close()
    tick(now + 1, [{**TOWER, "reasons": [{"code": "busy"}], "takes": False}])                 # 돌아왔다(과부하는 돌아온 것이다)
    line.conn.execute("UPDATE pc_run SET called=0, pc=''")
    line.conn.commit()
    line.drain()
    assert line.seat(rid)["state"] == "queued" and not line.gates()
    for at in (now + 2, now + 60, now + 123):                                             # 다시 빠졌다 — 처음부터 센다
        tick(at, off)
    monkeypatch.setattr(merge_worker.time, "time", lambda: now + 124)
    assert line.drain()["merged"] == 1 and line.gates() == ["full"] and not line.gates("ticket")
    assert (line.seat(rid)["state"], line.seat(rid)["pc"]) == ("done", name) and not line.notes


def test_a_repo_that_stopped_unmeasured_stands_again_when_released(line, monkeypatch):
    rid = line.request()
    line.drain()
    first = line.seat(rid)["id"]
    wid = line.conn.execute("INSERT INTO work(kind,payload,state,executor_id,created,updated) VALUES('merge_local',?,'uncertain',?,'','')",
                            (json.dumps({"repo": "edge", "request": 999}), linepump.work.LOCAL_EXECUTOR)).lastrowid
    line.conn.commit()
    monkeypatch.setattr(merge_worker, "_measure", lambda conn, row: "unknown:못 쟀다")
    got = linepump.tick(line.conn, time.time(), board=[TOWER, LG], spawn_merge=lambda repo: True, launch_job=None, emit=None)
    assert got == {"called": [], "dropped": [first]}
    line.drain()
    assert line.seat(rid)["state"] == "cancelled" and line.req(rid)["state"] == "approved"
    line.conn.execute("UPDATE work SET state='cancelled' WHERE id=?", (wid,))
    line.conn.commit()
    line.drain()
    seat = line.seat(rid)
    assert seat["id"] != first and (seat["state"], seat["came"]) == ("queued", _epoch(CAME))


def test_seat_no_longer_needed_is_closed(quick):
    rid = quick.request("one", ["core.txt"])
    quick.drain()
    quick.call(rid)
    config.MERGE_REPOS["edge"]["quick"]["full_paths"] = ("other.txt",)
    assert quick.drain()["merged"] == 1 and quick.gates() == ["light"] and quick.seat(rid)["state"] == "cancelled"


def test_a_called_request_of_a_halted_repo_waits(line):
    line.local()
    rid = line.request()
    line.drain()
    line.call(rid)
    tracker.setting_set(line.conn, merge_worker.halt_key("edge"), "게이트 red")
    assert line.drain()["stopped"] is True
    assert line.req(rid)["state"] == "approved" and line.seat(rid)["state"] == "queued" and not line.gates()


def test_the_single_run_button_stands_in_line_too(line):
    rid = line.request()
    assert merge_queue.run(rid) == (False, merge_worker.LINE_WAIT)
    assert line.seat(rid)["state"] == "queued"
    code, page, _loc = merge_queue.handle_run(rid, {})
    assert code == 200 and merge_worker.LINE_WAIT in page and "머지하지 못했다" not in page


# ── 진입점 ─────────────────────────────────────────────

MANIFEST = """schema = 1
[repo]
base = "develop"
[gate]
cmd = ["./gate.sh", "full"]
marks = ["시험 : 실행됨"]
"""


def test_the_real_worker_process_sees_its_seat(line, tmp_path):
    """`python merge_worker.py` 로 띄운 워커가 불린 요청을 머지한다 — 이 파일이 두 벌로 실리면 `drain` 이 건 자리를 게이트가 못 본다."""
    rid = line.request()
    line.local()
    line.drain()
    sid = line.call(rid)
    home, fake, origin = tmp_path / "home", tmp_path / "fakebin", tmp_path / "origin.git"
    (home / ".watchdog").mkdir(parents=True)
    fake.mkdir()
    for name in ("systemd-run", "systemctl", "claude", "ssh"):             # 자식이 이 머신의 진짜 것에 닿지 않게
        (fake / name).write_text("#!/bin/sh\nexit 1\n")
        (fake / name).chmod(0o755)
    (line.repo / ".watchdog").mkdir()
    (line.repo / ".watchdog" / "repo.toml").write_text(MANIFEST, encoding="utf-8")
    _sh(line.repo, "add", ".watchdog/repo.toml")
    _sh(line.repo, "commit", "-m", "선언")
    subprocess.run(["git", "clone", "-q", "--bare", str(line.repo), str(origin)], check=True)
    _sh(line.repo, "remote", "add", "origin", str(origin))
    _sh(line.repo, "fetch", "-q", "origin")
    (home / ".claude.json").write_text(json.dumps({"projects": {str(line.repo): {"hasTrustDialogAccepted": True}}}))
    repos.add(line.conn, "edge", github="", base="develop")
    repos.bind(line.conn, "edge", "local", str(line.repo), trusted=True)
    line.conn.commit()
    env = {**os.environ, "HOME": str(home), "WATCHDOG_HOME": str(home / ".watchdog"), "WATCHDOG_TRACKER_DB": tracker.DB_PATH,
           "WATCHDOG_PCRUN_SLOTS": str(tmp_path / "slots"), "PATH": f"{fake}:{os.environ['PATH']}",
           "XDG_RUNTIME_DIR": str(home), "CLAUDE_CONFIG_DIR": str(home)}
    worker = os.path.join(os.path.dirname(os.path.abspath(merge_worker.__file__)), "merge_worker.py")
    p = subprocess.run([sys.executable, worker, "--drain", "--repo", "edge"], env=env, capture_output=True, text=True, timeout=100)
    assert p.returncode == 0 and line.req(rid)["state"] == "merged", (line.req(rid)["detail"], p.stdout[-800:], p.stderr[-1500:])
    assert line.gates() == ["full"] and (line.seat(rid)["id"], line.seat(rid)["state"]) == (sid, "done")


# ── 놓치지 않는다 ─────────────────────────────────────────────

@pytest.fixture
def spawned(monkeypatch):
    """다시 띄운 저장소들 — 띄울 때 저장소 락이 풀려 있어야 한다."""
    out = []

    def spawn(repo):                                              # noqa: F811
        lock = merge_worker.acquire_lock(repo)
        assert lock is not None
        lock.close()
        out.append(repo)
        return True
    monkeypatch.setattr(merge_queue, "spawn_worker", spawn)
    return out


@pytest.mark.parametrize("stop,want", [("", ["edge"]), ("halt", []), ("mine", ["edge"])])
def test_a_call_during_the_deploy_starts_a_new_worker(line, monkeypatch, spawned, stop, want):
    line.local()
    rid = line.request()
    line.drain()

    def deploy(*a):
        line.call(rid)
        if stop in ("halt", "mine"):
            tracker.setting_set(line.conn, merge_worker.halt_key("edge"), "게이트 red")
    monkeypatch.setattr(merge_worker, "_deploy_after_drain", deploy)
    if stop == "mine":
        monkeypatch.setattr(merge_worker, "_halt_issue", lambda conn, repo: line.req(rid)["issue_id"])
    line.drain()
    assert spawned == want and not line.gates()


def test_a_tried_call_does_not_start_another_worker(line, spawned):
    """집어 봤는데 못 돈 부름으로 또 띄우면 새 워커도 똑같이 끝나 끝없이 돈다."""
    line.local()
    rid = line.request()
    line.drain()
    line.call(rid)
    tracker.setting_set(line.conn, merge_worker.halt_key("edge"), "게이트 red")
    line.drain()
    assert line.seat(rid)["called"] and not spawned


def test_a_called_request_left_by_the_wall_limit_goes_to_a_new_worker(quick, monkeypatch, spawned):
    heavy, _light = quick.request("one", ["core.txt"]), quick.request("two", ["x.txt"])
    real = merge_worker._run_gate_cmd

    def busy(*a, **kw):
        quick.call(heavy)
        monkeypatch.setattr(merge_worker, "DRAIN_WALL_SEC", 0)
        return real(*a, **kw)
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", busy)
    assert quick.drain()["deferred"] == heavy and spawned == ["edge"]


# ── 자리를 집다 어긋난 때 ─────────────────────────────────────────────

def test_an_error_after_taking_the_seat_puts_it_back(line, monkeypatch):
    line.local()
    rid = line.request()
    line.drain()
    sid = line.call(rid)

    def broken(**kw):
        raise OSError("잠금 파일을 못 연다")
    monkeypatch.setattr(pcrun, "heavy_slot", broken)
    line.drain()
    seat = line.seat(rid)
    assert (seat["id"], seat["state"], seat["pc"], seat["came"]) == (sid, "queued", "", _epoch(CAME))
    assert "잠금 파일을 못 연다" in seat["note"]
    assert (line.req(rid)["state"], line.req(rid)["detail"]) == ("approved", merge_worker.LINE_WAIT)


def test_a_call_that_expires_before_it_is_taken(line, monkeypatch):
    line.local()
    rid = line.request()
    line.drain()
    sid = line.call(rid)
    real = tracker.merge_req_claim

    def late(conn, n, *a):                                        # noqa: F811
        conn.execute("UPDATE pc_run SET called=called-1000 WHERE id=?", (sid,))
        conn.commit()
        return real(conn, n, *a)
    monkeypatch.setattr(tracker, "merge_req_claim", late)
    line.drain()
    assert (line.req(rid)["state"], line.req(rid)["detail"]) == ("approved", merge_worker.LINE_WAIT)
    assert (line.seat(rid)["id"], line.seat(rid)["state"]) == (sid, "queued") and not line.gates()


def test_giving_the_request_back_is_tried_twice(line, monkeypatch):
    line.local()
    rid = line.request()
    line.drain()
    line.call(rid)
    monkeypatch.setattr(lineseat, "take", lambda *a, **kw: "")
    real, tries, slept = tracker.merge_req_mark_if, [], []

    def locked_once(*a, **kw):
        tries.append(1)
        if len(tries) == 1:
            raise sqlite3.OperationalError("database is locked")
        return real(*a, **kw)
    monkeypatch.setattr(tracker, "merge_req_mark_if", locked_once)
    monkeypatch.setattr(merge_worker, "_sleep", slept.append)
    line.drain()
    assert line.req(rid)["state"] == "approved" and len(tries) == 2 and len(slept) == 1


def test_remote_without_args_still_stands(line, monkeypatch):
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "remote", {"client": "bin/pc-run", "args": []})
    rid = line.request()
    line.drain()
    assert line.req(rid)["detail"] == merge_worker.LINE_WAIT and line.seat(rid)["kind"] == "gate"
