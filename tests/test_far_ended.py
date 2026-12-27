"""다른 PC 의 브랜치를 기다리던 머지 요청의 끝(이슈 #20676 판 7) — 등록에서 뺀 PC 는 안 돌아온다. 옮겨 간 이슈의 요청은 따라간다."""
import datetime as dt
import json

import pytest

import merge_queue
import merge_worker
import sessguard
import teampromote
import tracker
from test_far_merge import q, work as branch  # noqa: F401 — 픽스처
from test_farside import git
from test_gather import PC, lab  # noqa: F401 — 픽스처
from test_merge_worker import conn, repo  # noqa: F401 — 픽스처


@pytest.mark.parametrize("gone", [False, True])
def test_a_request_of_an_unlisted_pc_ends_with_the_reason(q, lab, gone):  # noqa: F811
    branch(lab, "x", "x")
    rid = q.ask("x")
    q.cut()
    if gone:
        q.conn.execute("DELETE FROM pc WHERE name=?", (PC,))
    else:
        q.conn.execute("INSERT OR REPLACE INTO pc(name, ssh, jobs, rank, created, updated) VALUES (?,'me@w1','session',1,'','')", (PC,))
    q.conn.commit()
    q.drain()
    q.drain()
    assert q.req(rid)["state"] == ("failed" if gone else "approved"), q.req(rid)
    assert ("등록돼 있지 않아" in q.req(rid)["detail"]) == gone and len(q.notes) == 1


def test_the_old_pc_that_came_back_is_not_asked_for_a_moved_issue(q, lab):  # noqa: F811
    """옛 PC 의 브랜치는 옮긴 때에 멈춰 있고 새 PC 의 것이 더 갔다."""
    _at, old = branch(lab, "x", "x")
    rid = q.ask("x")
    q.conn.execute("INSERT INTO issue_session(issue_id, tmux, bg_id, pc, created, moved_at, moved_to) VALUES (?,'','aaaa1111',?,'2026-12-26T00:00:00','2026-12-26T01:00:00','')", (q.iid, PC))
    tracker.pc_move_set(q.conn, PC, q.iid, to_pc="", done_at="2026-12-26T01:00:00", more='{"branches": ["x"]}')
    q.conn.commit()
    git(lab.hub, "fetch", "-q", str(lab.far), "x")
    here = lab.root / "moved"
    if not lab.ref("refs/heads/x"):
        git(lab.hub, "branch", "x", old)
    git(lab.hub, "worktree", "add", "-q", str(here), "x")
    from test_farside import commit
    commit(here, "새 PC 에서 더", name="more")
    assert q.drain()["merged"] == 1 and "more" in q.files() and q.req(rid)["pc"] == ""
    assert any(t.startswith("[머지 이어 감]") for t in q.logs())


@pytest.mark.parametrize("what, to", [("moved", ""), ("later-round", PC), ("commit-row", ""), ("other-branch", PC), ("went-back", PC), ("not-done", PC), ("promoted", "")])
def test_the_request_follows_only_the_branch_that_moved(q, lab, monkeypatch, what, to):  # noqa: F811
    """`pcmove._mark` 와 같은 잣대다. 커밋 제목으로 붙은 행에는 옮긴 표시가 안 선다."""
    branch(lab, "x", "x")
    rid, iid = q.ask("x"), q.iid
    if what == "promoted":
        monkeypatch.setattr(teampromote, "promoted_to", lambda conn, i: 2000001 if i == q.iid else None)
        iid = 2000001
    rows = [("aaaa1111", "launch", "" if what == "not-done" else "2026-12-26T01:00:00")]
    rows += {"later-round": [("bbbb2222", "launch", "")], "commit-row": [("bbbb2222", "commit", "")]}.get(what, [])
    for bg, origin, at in rows:
        q.conn.execute("INSERT INTO issue_session(issue_id, tmux, bg_id, pc, created, origin, moved_at) VALUES (?,'',?,?,'2026-12-26T00:00:00',?,?)", (iid, bg, PC, origin, at))
    tracker.pc_move_set(q.conn, PC, iid, to_pc="", done_at="" if what == "not-done" else "2026-12-26T01:00:00",
                        more=json.dumps({"branches": ["y" if what == "other-branch" else "x"]}))
    if what == "went-back":
        tracker.pc_move_set(q.conn, "w2", iid, to_pc=PC, done_at="2026-12-26T02:00:00", more='{"branches": ["x"]}')
    q.conn.commit()
    assert merge_worker._follow_issue(q.conn, q.req(rid))["pc"] == to == q.req(rid)["pc"]


def test_a_held_repair_of_an_unlisted_pc_is_closed_once(q, lab, monkeypatch):  # noqa: F811
    branch(lab, "x", "x")
    rid = q.ask("x")
    q.conn.execute("UPDATE merge_request SET state='failed', updated=strftime('%Y-%m-%dT%H:%M:%S','now','localtime') WHERE id=?", (rid,))
    q.conn.execute("DELETE FROM pc WHERE name=?", (PC,))
    q.conn.commit()
    title = next(iter(merge_worker._REPAIR_TITLE.values()))
    merge_worker._hold_repair(q.conn, q.req(rid), title, "안 닿는다", merge_worker.HELD_AWAY_TAIL)
    assert merge_worker._held(q.conn, q.req(rid))
    for _ in range(2):
        assert merge_worker.sweep_held_repairs(q.conn)["relaunched"] == 0
    assert [t for t, _m in q.notes] == ["머지 수리를 못 한다"] and merge_worker._held(q.conn, q.req(rid)) is None


@pytest.mark.parametrize("moved", [False, True])
def test_a_moved_repair_session_is_not_a_finished_one(q, lab, monkeypatch, moved):  # noqa: F811
    """옮겨 간 수리 세션은 끝난 것도 산 것도 아니다. 옮긴 뒤의 회차가 일하면 그것이 고치는 중이다."""
    branch(lab, "x", "x")
    rid = q.ask("x")
    q.conn.execute("UPDATE merge_request SET state='failed' WHERE id=?", (rid,))
    q.conn.execute("INSERT INTO issue_session(issue_id, tmux, bg_id, pc, created, origin, moved_at) VALUES (?,?,'aaaa1111',?,'2026-12-26T00:00:00','repair',?)",
                   (q.iid, f"merge-{rid}-x", PC, "2026-12-26T01:00:00" if moved else ""))
    live = [{"bg": "aaaa1111", "sid": "", "status": "busy"}]
    monkeypatch.setattr(sessguard, "registry_rows", lambda: live)

    def key():
        rows = [q.req(rid)]
        sess, on, held, waits = merge_queue.repair_inputs(q.conn, rows)
        return merge_queue._settle(q.conn, rows[0], merge_queue.repair_state(rows[0], rows, sess, on, held, waits=waits), sess, on, lambda r: True, dt.datetime.now())["key"]
    assert key() == ("failed" if moved else "repairing")
    live.clear()
    assert key() == ("failed" if moved else "repair_over")
    q.conn.execute("INSERT INTO issue_session(issue_id, tmux, bg_id, pc, created, origin) VALUES (?,'','bbbb2222','','2026-12-26T02:00:00','launch')", (q.iid,))
    live.append({"bg": "bbbb2222", "sid": "", "status": "busy"})
    assert key() == "repairing"
