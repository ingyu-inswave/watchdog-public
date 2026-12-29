"""무거운 실행 원장(`pc_run`, 이슈 #20228 판 3) — 시작·옮김·끝·낡음, 등록부 판정의 비었나, 콘솔 API."""
import json, time, urllib.error, urllib.parse, urllib.request
import pytest
import config, console, pcs, tracker
from helpers import LiveConsole

NOW = 1_765_335_600.0
TOKEN = "pc-run-token"
ROW = {"name": "pc-a", "ssh": "user@pc-a.example", "slots": 3, "jobs": "run", "session_slots": 0, "on_mode": "always",
       "rank": 2, "only_on_power": 0, "only_on_net": "", "wd_dir": "", "off_until": 0, "off_by": "", "off_at": "",
       "created": "x", "updated": "x"}

@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()

def _begin(conn, caller="session", now=NOW):
    return pcs.run_begin(conn, repo="demo", kind="claude-test", caller=caller, label="t", sha="a" * 40,
                         issue_id=None, now=now)

def test_begin_move_and_end(conn):
    rid = _begin(conn)
    assert pcs.run_update(conn, rid, now=NOW + 1, pc="pc-a", run_id="r261211-101010-abcdef", state="running")
    assert pcs.run_update(conn, rid, now=NOW + 2, pc="pc-b", note="pc-a 안 받는다(빼 둠)")
    assert pcs.run_update(conn, rid, now=NOW + 3, note="pc-b 닫힘")
    assert pcs.run_update(conn, rid, now=NOW + 9, state="done", rc=1)
    r = dict(conn.execute("SELECT * FROM pc_run WHERE id=?", (rid,)).fetchone())
    assert (r["pc"], r["state"], r["rc"], r["note"]) == ("pc-b", "done", 1, "pc-a 안 받는다(빼 둠) · pc-b 닫힘")
    assert r["started"] and r["ended"] and r["beat"] == int(NOW + 9)
    assert not pcs.run_update(conn, rid + 99, now=NOW, state="done")

def test_stale_rows_do_not_hold_slots(conn):
    a, b = _begin(conn), _begin(conn, caller="merge")
    pcs.run_update(conn, a, now=NOW, pc="pc-a", state="running")
    pcs.run_update(conn, b, now=NOW - pcs.RUN_STALE_S - 1, pc="pc-a", state="running")
    assert [r["id"] for r in pcs.live_runs(conn, NOW)] == [a]

def test_board_counts_running_rows_as_busy():
    runs = [{"id": 1, "pc": "pc-a", "state": "running", "caller": "merge"},
            {"id": 2, "pc": "pc-a", "state": "queued", "caller": "session"},
            {"id": 3, "pc": "pc-b", "state": "running", "caller": "batch"}]
    st = {"kind": "ok", "err": "", "at": NOW, "last_ok_at": NOW,
          "sample": {"version": pcs.pcagent.AGENT_VERSION, "accepting": True, "mains": None, "addrs": []}}
    b = pcs.board([ROW], {"pc-a": st}, NOW, runs=runs)[0]
    assert (b["busy"], b["free"], [r["id"] for r in b["runs"]]) == (1, 0, [1])
    assert pcs.board([ROW], {"pc-a": st}, NOW)[0]["runs"] == []

    def free(runs, **over):
        return pcs.board([{**ROW, **over}], {"pc-a": st}, NOW, runs=runs)[0]["free"]
    assert [free([], slots=n) for n in (0, 1, 2, 3, 4)] == [0, 1, 1, 1, 1]          # 저장한 수가 몇이든 하나를 받는다
    assert free([{**runs[1], "called": int(NOW) - 5}]) == 0                          # 줄이 방금 부른 것이 그 PC 를 쥐었다
    assert free([{**runs[1], "called": 0}]) == 1

def test_delete_is_refused_while_a_run_is_live(conn):
    pcs.add(conn, pcs.validate({**{k: str(v) for k, v in ROW.items()}, "only_on_power": ""}), NOW)
    rid = _begin(conn, now=time.time())                  # 진짜 지금이어야 `live_runs` 에 든다
    pcs.run_update(conn, rid, now=time.time(), pc="pc-a", state="running")
    code, why = pcs._dispatch("delete", {"name": "pc-a"}, "화면", time.time())
    assert code == 400 and "도는 실행이 있다" in why
    pcs.run_update(conn, rid, now=time.time(), pc="pc-a", state="queued")     # 자리를 기다리는 행은 안 막는다(이슈 #20631)
    assert pcs._dispatch("delete", {"name": "pc-a"}, "화면", time.time())[0] == 200

def _api(base, action, fields, session=""):
    h = {"X-Watchdog-Token": TOKEN, **({"X-Watchdog-Session": session} if session else {})}
    req = urllib.request.Request(base + "/api/pcs/" + action, method="POST",
                                 data=urllib.parse.urlencode(fields).encode(), headers=h)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")

def test_api_begin_update_list(monkeypatch, tmp_path):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setitem(config.MERGE_REPOS, "demo", {**config.MERGE_REPOS["edge"], "path": str(tmp_path)})
    with LiveConsole() as lc:
        code, got = _api(lc.base, "run-begin", {"root": str(tmp_path), "kind": "claude-test", "caller": "session",
                                                "label": "세션", "sha": "b" * 40})
        assert code == 200 and got["repo"] == "demo"
        assert _api(lc.base, "run-update", {"id": got["id"], "pc": "pc-a", "state": "running"})[0] == 200
        assert _api(lc.base, "run-update", {"id": got["id"], "sha": "c" * 40})[0] == 200      # 불린 때 정한 커밋(이슈 #20701)
        assert _api(lc.base, "run-update", {"id": got["id"], "sha": "C" * 40})[0] == 400
        conn = tracker.connect()
        assert tuple(conn.execute("SELECT sha, state, pc FROM pc_run WHERE id=?", (got["id"],)).fetchone()) == ("c" * 40, "running", "pc-a")
        conn.close()
        code, lst = _api(lc.base, "list", {"root": str(tmp_path)})
        assert code == 200 and lst["repo"] == "demo" and [r["id"] for r in lst["runs"]] == [got["id"]]
        assert _api(lc.base, "run-begin", {"root": "/nonexistent", "kind": "claude-test", "caller": "session"})[0] == 400
        assert _api(lc.base, "run-begin", {"repo": "demo", "kind": "Bad Kind", "caller": "session"})[0] == 400
        assert _api(lc.base, "run-update", {"id": got["id"], "state": "weird"})[0] == 400
        assert _api(lc.base, "run-update", {"id": "999999", "state": "done"})[0] == 404


def test_busy_load_setting_reaches_the_board(conn, monkeypatch):
    seen = []
    monkeypatch.setattr(pcs, "board", lambda *a, **k: seen.append(k["busy_load"]) or [])
    pcs.current_board(NOW)
    tracker.setting_set(conn, "pc.busy_load", "50")
    pcs.current_board(NOW)
    assert seen == [30, 50]


def test_list_keeps_the_mark_that_an_older_pc_run_reads(conn):
    """콘솔이 바뀌기 앞에 뜬 `pc-run` 은 `line` 이 참일 때만 줄에 선다. 남은 설정 값은 답을 바꾸지 않는다."""
    for left in ("0", "1"):
        tracker.setting_set(conn, "line.on", left)
        got = pcs.handle_api("list", {}, "", now=NOW)[1]
        assert got["line"] is True and not {"merge_soon", "batch_wait"} & set(got)

