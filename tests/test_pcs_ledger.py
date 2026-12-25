"""무거운 실행 원장(`pc_run`, 이슈 #20228 판 3) — 시작·옮김·끝·낡음, 등록부 판정의 빈 자리, 콘솔 API."""
import json, time, urllib.error, urllib.parse, urllib.request
import pytest
import config, console, merge_worker, pcs, tracker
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

def test_run_update_stamps_queued_when_wait_starts(conn):
    """`queued` 행의 `pc` 는 기다리는 PC 다(이슈 #20631) — 그 PC 를 기다리기 시작한 때를 `queued` 칸에 남긴다."""
    def queued(rid):
        return conn.execute("SELECT queued FROM pc_run WHERE id=?", (rid,)).fetchone()[0]
    rid = _begin(conn)
    steps = [(60, {"pc": "pc-a", "state": "queued"}, 60), (70, {"pc": "pc-a", "state": "queued"}, 60), (80, {}, 60),
             (90, {"pc": "pc-b"}, 90), (100, {"pc": ""}, 90), (110, {"pc": "pc-b"}, 110),
             (120, {"pc": "pc-c", "state": "running"}, 110), (130, {"pc": "", "state": "queued"}, 110)]
    for at, fields, want in steps:
        assert pcs.run_update(conn, rid, now=NOW + at, **fields) and queued(rid) == pcs._stamp(NOW + want), at


def test_list_carries_the_batch_wait_in_seconds(conn):
    def wait():
        return pcs.handle_api("list", {}, "", now=NOW)[1]["batch_wait"]
    assert wait() == 1800
    for raw, want in (("0", 0), ("45", 2700), ("46", 1800)):                 # 폭 밖은 공장값
        tracker.setting_set(conn, "pc.batch_wait", raw)
        assert wait() == want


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
    assert (b["busy"], b["free"], [r["id"] for r in b["runs"]]) == (1, 2, [1])
    assert pcs.board([ROW], {"pc-a": st}, NOW)[0]["runs"] == []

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


def test_list_says_when_a_merge_gate_is_about_to_need_a_pc(monkeypatch, tmp_path):
    """`merge_soon`(이슈 #20545) — 게이트를 PC 로 보내는 저장소의 열린 머지 요청만 센다. 설정을 끄면 늘 거짓이고,
    바쁨 문턱은 설정 값이 `current_board` 에 닿는다."""
    edge = config.MERGE_REPOS["edge"]
    monkeypatch.setitem(config.MERGE_REPOS, "far", {**edge, "path": str(tmp_path), "remote": {"client": config.PCRUN_CLIENT, "args": []}})
    monkeypatch.setitem(config.MERGE_REPOS, "near", {**edge, "path": str(tmp_path), "remote": None})
    conn = tracker.connect()
    try:
        def put(repo, state):
            conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,state,created,updated) VALUES(1,?,?,'main',?,'','')",
                         (repo, f"{repo}-{state}", state))
            conn.commit()

        def soon():
            return pcs.handle_api("list", {}, "", now=NOW)[1]["merge_soon"]
        put("near", "approved"), put("far", "merged")
        assert soon() is False
        put("far", "approved")
        assert soon() is True
        tracker.setting_set(conn, merge_worker.halt_key("far"), "빨강으로 멈췄다")
        assert soon() is False                                               # 멈춘 큐는 게이트가 안 돈다
        tracker.setting_set(conn, merge_worker.halt_meta_key("far"), json.dumps({"issue": 1, "row": 9, "branch": "b", "reds": 1}))
        assert soon() is True                                                # 정지를 건 이슈의 수리 요청은 돈다
        for key in (merge_worker.halt_key("far"), merge_worker.halt_meta_key("far")):
            tracker.setting_set(conn, key, "")

        def yields():
            return [r["yields"] for r in pcs.handle_api("list", {}, "", now=NOW)[1]["runs"]]
        config.MERGE_REPOS["near"]["pcrun"] = {"kinds": {"claude-test": {"tower": True}, "esq-test": {"tower": False}}}
        for kind, caller in (("claude-test", "session"), ("claude-test", "merge"), ("esq-test", "session"), ("gone", "batch")):
            pcs.run_begin(conn, repo="near", kind=kind, caller=caller, label="", sha="", issue_id=None, now=NOW)
        assert yields() == [True, False, False, False]
        tracker.setting_set(conn, "pc.keep_for_merge", "0")
        assert soon() is False and not any(yields())
        seen = []
        monkeypatch.setattr(pcs, "board", lambda *a, **k: seen.append(k["busy_load"]) or [])
        pcs.current_board(NOW)
        tracker.setting_set(conn, "pc.busy_load", "50")
        pcs.current_board(NOW)
        assert seen == [30, 50]
    finally:
        conn.close()
