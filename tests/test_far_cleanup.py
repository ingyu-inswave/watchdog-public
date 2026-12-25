"""이슈 #20676 판 4 — 끝난 세션의 정리, 머지를 기다리는 후속, 빈 세션 번호, 머지 수리 세션이 다른 PC 를 다루는 법."""
import datetime
import json

import pytest

import batch
import dispatch
import instowner
import issues
import sessguard
import tracker
import work
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import conn, local, logs, new, old, road, rows, there, told  # noqa: F401 — 픽스처
from test_mirror_read import A, B, C, agents, bound_agent, far_row, here, issue, signed  # noqa: F401 — 픽스처

# ── 끝난 세션의 정리 ─────────────────────────────────────────────────────────


def at(minutes=0):
    return (datetime.datetime.now() + datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")


@pytest.fixture
def sweep(wd, conn, road, agents, monkeypatch):  # noqa: F811
    """몇 분 뒤의 정리 한 번 → `(멈춘 수, 요약)`. 이 PC 의 `claude` 는 안 부른다."""
    monkeypatch.setattr(batch, "SWEEP_STATE_PATH", str(wd / "sweep.json"))
    monkeypatch.setattr(batch, "SWEEP_KEEP_DIR", str(wd / "keep"))
    monkeypatch.setattr(dispatch, "tmux_sessions", lambda: [])
    monkeypatch.setattr(instowner, "foreign_owned", lambda *a, **k: set())
    monkeypatch.setattr(dispatch.subprocess, "run", lambda *a, **k: pytest.fail("이 PC 에서 명령을 냈다"))
    return lambda minutes=0: batch.sweep_finished(at(minutes))


def stops(road):  # noqa: F811
    return [a["bg_id"] for n, a in road.did if n == "stop"]


def done(sid=A, **more):
    return far_row(sid, job_state="done", **more)


def test_닿는_PC_의_끝난_세션은_유예가_지나면_거기에_시켜_끈다(conn, road, sweep):  # noqa: F811
    new(conn, A, "w1")
    there(done())
    assert sweep() == (0, "") and not stops(road)
    n, line = sweep(16)
    assert n == 1 and A[:8] in line and stops(road) == [A[:8]]


@pytest.mark.parametrize("blind", ["묵은 거울", "닫힌 길", "못 읽은 상태", "일하는 중"])
def test_끝났는지_모르거나_시킬_수_없으면_그대로_둔다(conn, road, sweep, blind):  # noqa: F811
    new(conn, A, "w1")
    there(done())
    sweep()
    if blind == "닫힌 길":
        road.tell(up=False)
    else:
        there(*{"묵은 거울": [done()], "못 읽은 상태": [far_row(A, job_state="")], "일하는 중": [far_row(A)]}[blind],
              age=700 if blind == "묵은 거울" else 0)
    assert sweep(16) == (0, "") and road.did == []


def test_고른_뒤_다시_일하기_시작한_세션은_안_끈다(conn, road, sweep):  # noqa: F811
    """앞의 것을 끄는 사이 거기 세션이 글을 받았다."""
    for sid in (A, B):
        new(conn, sid, "w1")
    there(done(A), done(B))
    sweep()
    say = road.say

    def stop(name, args):
        there(far_row(A), far_row(B))
        return say(name, args)
    road.say = stop
    assert sweep(16)[0] == 1 and len(stops(road)) == 1


def test_닿지_않아_거절된_늦춘_정지는_정리가_집는다(conn, road, sweep):  # noqa: F811
    new(conn, A, "w1")
    there(done())
    road.tell(up=False)
    work.enqueue(conn, "stop", {"bg_id": A[:8]}, executor_id=work.LOCAL_EXECUTOR, not_before=work._now())
    work.run_queued(conn)
    assert rows(conn, "stop")[-1]["state"] == "refused" and not stops(road)
    assert sweep() == (0, "")
    road.tell()
    assert sweep() == (0, "") and sweep(16)[0] == 1 and stops(road) == [A[:8]]


def test_다른_PC_의_사람_터미널_세션은_안_고른다(conn, road, sweep):  # noqa: F811
    new(conn, A, "w1")
    there(done(kind="interactive"))
    sweep()
    assert sweep(16) == (0, "") and road.did == []


def test_닫힌_이슈가_거기_남긴_막힌_기록도_끈다(conn, road, sweep):  # noqa: F811
    iid = new(conn, A, "w1")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    p = there()
    p.put(f"jobs/{A[:8]}/state.json", '{"state": "blocked", "sessionId": "%s", "name": "n", "cwd": "/w", "createdAt": "", "updatedAt": "2026-12-25T00:00:00Z"}' % A)
    road.tell(up=False)
    assert sweep() == (0, "") and not stops(road)
    road.tell()
    assert sweep()[0] == 1 and stops(road) == [A[:8]]


def resume_row(conn, state, ago=0):
    conn.execute("INSERT INTO work (executor_id, kind, state, payload, created, updated) VALUES ('local','resume',?,?,?,?)",
                 (state, json.dumps({"session_id": A, "pc": "w1", "ask": "a1"}), at(-ago), at(-ago)))
    conn.commit()


@pytest.mark.parametrize("state, ago, off", [("started", 0, False), ("uncertain", 30, False), ("done", 0, False), ("done", 30, True),
                                             ("failed", 0, True)])
def test_깨우는_중인_꺼진_기록은_안_끈다(conn, road, sweep, state, ago, off):  # noqa: F811
    iid = new(conn, A, "w1")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    there().put(f"jobs/{A[:8]}/state.json",
                '{"state": "blocked", "sessionId": "%s", "name": "n", "cwd": "/w", "createdAt": "", "updatedAt": "2026-12-25T00:00:00Z"}' % A)
    resume_row(conn, state, ago)
    sweep()
    assert stops(road) == ([A[:8]] if off else [])


def test_거기서_막힌_대화도_유예_뒤에_끈다(conn, road, sweep):  # noqa: F811
    iid = new(conn, A, "w1")
    conn.execute("UPDATE issue SET kind=? WHERE id=?", (tracker.CHAT_KIND, iid))
    conn.commit()
    there(far_row(A, job_state="blocked"))
    sweep()
    assert sweep(16)[0] == 1 and stops(road) == [A[:8]]


def as_chat(conn, iid):  # noqa: F811
    conn.execute("UPDATE issue SET kind=? WHERE id=?", (tracker.CHAT_KIND, iid))
    conn.commit()


@pytest.mark.parametrize("state, status", [("done", "busy"), ("blocked", "busy"), ("done", ""), ("done", "모르는 값")])
def test_거기_등록부가_쉰다고_안_한_세션은_안_끈다(conn, road, sweep, state, status):  # noqa: F811
    """잡 상태는 글을 받고도 몇 초 늦게 바뀐다. 등록부의 `status` 가 먼저 안다."""
    iid = new(conn, A, "w1")
    if state == "blocked":
        as_chat(conn, iid)
    there(far_row(A, job_state=state))
    sweep()
    there(far_row(A, job_state=state, status=status))
    assert sweep(16) == (0, "") and road.did == []


@pytest.mark.parametrize("state", ["done", "blocked"])
def test_고른_뒤_글을_받은_세션은_잡_상태가_그대로여도_안_끈다(conn, road, sweep, state):  # noqa: F811
    for sid in (A, B):
        iid = new(conn, sid, "w1")
        if state == "blocked":
            as_chat(conn, iid)
    there(*[far_row(sid, job_state=state) for sid in (A, B)])
    sweep()
    say = road.say

    def stop(name, args):
        there(*[far_row(sid, job_state=state, status="busy") for sid in (A, B)])
        return say(name, args)
    road.say = stop
    assert sweep(16)[0] == 1 and len(stops(road)) == 1


@pytest.mark.parametrize("status", ["idle", "waiting", "shell"])
def test_거기_쉬는_세션은_끝났으면_끈다(conn, road, sweep, status):  # noqa: F811
    new(conn, A, "w1")
    there(done(status=status))
    sweep()
    assert sweep(16)[0] == 1


def test_닿지_않는_정리가_한_번_끼어도_하루를_다시_안_센다(conn, road, sweep):  # noqa: F811
    signed(conn, "w1")
    since = quiet_at(-30)
    there(done(status_at=since))
    sweep()
    there(done(status_at=since), age=700)
    assert sweep(12 * 60) == (0, "")
    there(done(status_at=since))
    assert sweep(25 * 60)[0] == 1


def test_닿지_않는_동안_다시_일한_것이_보였으면_처음부터_센다(conn, road, sweep):  # noqa: F811
    signed(conn, "w1")
    there(done(status_at=quiet_at(-72)))
    sweep()
    road.tell(up=False)
    there(done(status_at=quiet_at(-50)))
    sweep(12 * 60)
    road.tell()
    assert sweep(25 * 60)[0] == 0 and sweep(50 * 60)[0] == 1


def quiet_at(hours):
    return int((datetime.datetime.now() + datetime.timedelta(hours=hours)).timestamp() * 1000)


def test_거기서_직접_띄운_세션은_하루_조용하면_끄고_PC_를_적는다(conn, road, sweep):  # noqa: F811
    signed(conn, "w1")
    there(done(status_at=quiet_at(-30)))
    assert sweep()[0] == 0 and sweep(23 * 60)[0] == 0
    assert sweep(25 * 60)[0] == 1 and stops(road) == [A[:8]]
    assert "「멀리」(w1)" in conn.execute("SELECT detail FROM session_event WHERE kind='cleanup' ORDER BY id DESC").fetchone()[0]


def test_그_PC_의_시계가_늦어도_다시_일한_세션은_처음부터_센다(conn, road, sweep):  # noqa: F811
    signed(conn, "w1")
    there(done(status_at=quiet_at(-72)))
    sweep()
    there(done(status_at=quiet_at(-50)))            # 정리 두 번 사이에 일하고 다시 끝났다. 그 시계로는 이틀 전이다
    sweep(20 * 60)
    assert sweep(25 * 60)[0] == 0 and sweep(45 * 60)[0] == 1


# ── 자기 머지를 기다리는 후속 ─────────────────────────────────────────────────

import merge_queue  # noqa: E402
from test_mirror_read import Pc  # noqa: E402

FAR_MERGE = "w1 의 브랜치는 아직 여기서 머지하지 못한다"


@pytest.fixture
def follow(conn):  # noqa: F811
    """`issue-followup` 한 번 → `(코드, 글, 무엇이든 남았나)`. `body` 에 합격선이 있으면 같은 이슈에 잇는 갈래다."""
    signed(conn, "w1")

    def go(sid, told_pc="", wait_merge="1", body="", **kw):
        iid = tracker.create(conn, "일", size="M", body=body)
        n = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
        tracker.set_src("cli", "issue-followup", session=sid[:8])
        try:
            code, text = issues.handle_handoff_api(iid, "남은 일", "본문", wait_merge=wait_merge, bg=sid[:8], told_pc=told_pc, launch="0", **kw)
        finally:
            tracker.clear_src()
        wrote = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] != n or tracker.logs(conn, iid) or tracker.get(conn, iid)["tags"]
        return code, text, bool(wrote)
    return go


@pytest.mark.parametrize("body", ["", "## 합격선\n- 된다\n"])
def test_다른_PC_의_머지를_기다리는_후속은_적기_전에_거절한다(follow, body):  # noqa: F811
    Pc("w1").live(far_row(A))
    assert follow(A, body=body) == (409, FAR_MERGE, False)
    assert follow(B, "w1", body=body) == (409, FAR_MERGE, False)            # 갓 떠 거울이 아직 모르는 세션
    assert follow(C, body=body) == (409, merge_queue.UNKNOWN_PC, False)


def test_머지를_안_기다리는_후속과_이_PC_의_후속은_그대로다(follow, here):  # noqa: F811
    Pc("w1").live(far_row(A))
    here(C)
    assert follow(A, wait_merge="")[0] == 200 and follow(C)[0] == 200 and follow("", "-")[0] == 200


def test_다른_PC_가_없으면_후속은_어디서_불렀는지_안_묻는다(follow, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sessguard, "elsewhere", lambda *a, **k: pytest.fail("물었다"))
    assert follow(A)[0] == 200 and follow("")[0] == 200


@pytest.mark.parametrize("flags, want", [(["--wait-merge"], "-"), ([], None)])
def test_머지를_기다리는_후속_명령만_이_PC_라고_댄다(monkeypatch, flags, want):
    import importlib.machinery
    import importlib.util
    import os

    import config
    import owner
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "issue-followup")
    loader = importlib.machinery.SourceFileLoader("issue_followup_cli", path)
    cli, got = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader)), []
    loader.exec_module(cli)
    monkeypatch.setattr(owner, "worker", lambda: False)
    monkeypatch.setattr(owner, "pc_name", lambda: "")
    monkeypatch.setattr(cli, "cli_token", lambda: ("t", "http://127.0.0.1:1"))
    monkeypatch.setattr(cli, "cli_request", lambda *a, **k: got.append(k["headers"]) or (_ for _ in ()).throw(SystemExit(0)))
    with pytest.raises(SystemExit):
        cli.main(["issue-followup", "7", "남은 일", *flags])
    assert (got[0] or {}).get(config.PC_HEADER) == want


def test_콘솔이_후속의_머리를_넘긴다(monkeypatch):
    import io
    import types
    import urllib.parse

    import config
    import console
    got, said = {}, []
    monkeypatch.setattr(issues, "handle_handoff_api", lambda *a, **k: got.update(k) or (409, "거절"))
    me = types.SimpleNamespace(headers={config.PC_HEADER: "w1"}, path="/issues/7/handoff", rfile=io.BytesIO(b""), _send_plain=lambda *a: said.append(a))
    console.Handler._post_handoff(me, urllib.parse.urlparse(me.path + "?title=x&wait_merge=1"), 0)
    assert got["told_pc"] == "w1" and said == [(409, "거절")]


# ── 다른 PC 에서 뜬 회차의 빈 세션 번호 ───────────────────────────────────────


def sids(conn, iid):  # noqa: F811
    return [r["claude_sid"] for r in conn.execute("SELECT claude_sid FROM issue_session WHERE issue_id=? ORDER BY id", (iid,))]


def test_빈_세션_번호는_그_PC_의_산_목록에_보일_때_채운다(conn):  # noqa: F811
    signed(conn, "w1", "w2")
    iid = new(conn)
    for bg, pc in ((A[:8], "w1"), (A[:8], "w2"), (B[:8], "w1"), (C[:8], "")):
        tracker.add_session(conn, iid, "t", bg_id=bg, pc=pc)
    tracker.add_session(conn, iid, "t", claude_sid="옛것", bg_id=B[:8], pc="w1")
    Pc("w1").live(far_row(A), far_row(C))
    assert batch.fill_far_sids(conn) == 1 and sids(conn, iid) == [A, "", "", "", "옛것"]
    Pc("w1").live(far_row(A), far_row(B))
    assert batch.fill_far_sids(conn) == 1 and sids(conn, iid) == [A, "", B, "", "옛것"] and batch.fill_far_sids(conn) == 0


def test_다른_PC_가_없으면_채우기는_질의도_등록부도_안_본다(conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: pytest.fail("등록부를 읽었다"))
    said = []
    conn.set_trace_callback(said.append)
    assert batch.fill_far_sids(conn) == 0
    Pc("loopback").live(far_row(A))
    assert batch.fill_far_sids(conn) == 0 and not said


def test_5분_점검이_빈_번호를_채운다():
    import inspect

    import tick
    assert "batch.fill_far_sids(conn)" in inspect.getsource(tick)


# ── 머지 수리 세션 ─────────────────────────────────────────────────────────

import merge_worker  # noqa: E402
import pcs  # noqa: E402


@pytest.fixture
def failed(conn, local, told, monkeypatch, tmp_path):  # noqa: F811
    """브랜치가 이 PC 에 있는 머지 요청이 졌고, 그 이슈의 마지막 회차는 w1 에서 돌았다 → 수리를 한 번 부르는 함수."""
    signed(conn, "w1")
    monkeypatch.setattr(merge_worker, "_spec", lambda row: {"path": str(tmp_path)})
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a, **k: str(tmp_path))
    iid = old(conn, new(conn))
    rid = tracker.merge_req_create(conn, iid, "b", "초록", repo="claude")
    tracker.merge_req_mark(conn, rid, "failed", "충돌")

    def go():
        merge_worker.launch_repair(tracker.merge_req(conn, rid), "conflict", "충돌")
        return [x for x in logs(conn, iid) if x.startswith("[머지 수리 보류]")]
    go.iid = iid
    return go


def test_거기서_끝난_이슈의_수리_세션은_브랜치가_있는_이_PC_에서_뜬다(conn, road, failed, local):  # noqa: F811
    there()
    assert failed() == [] and len(local) == 1 and road.did == []
    row = tracker.sessions_for(conn, failed.iid)[0]
    assert (row["origin"], row["pc"], row["bg_id"]) == ("repair", "", B[:8])


@pytest.mark.parametrize("status", ["busy", "idle"])
def test_거기서_도는_이슈의_수리는_끄지_않고_기다렸다_끝나면_뜬다(conn, road, failed, local, status):  # noqa: F811
    there(far_row(C, status=status))
    held, = failed()
    assert "w1" in held and held.endswith("산 세션이 끝나면 tick 이 다시 띄운다") and local == [] and road.did == []
    assert merge_worker.sweep_held_repairs(conn)["waiting"] == 1 and local == []
    there()
    assert merge_worker.sweep_held_repairs(conn)["relaunched"] == 1 and len(local) == 1 and road.did == []


def test_거기_세션이_도는지_모르면_수리는_기다린다(conn, road, failed, local):  # noqa: F811
    there(age=700)
    held, = failed()
    assert held.endswith(merge_worker.HELD_FAR_TAIL) and local == []
    assert merge_worker.sweep_held_repairs(conn)["waiting"] == 1
    there()
    assert merge_worker.sweep_held_repairs(conn)["relaunched"] == 1 and len(local) == 1


def test_등록에서_지운_PC_의_이슈는_수리가_저절로_안_뜬다(conn, road, failed, local):  # noqa: F811
    there(age=700)
    pcs.delete(conn, "w1")
    held, = failed()
    assert local == [] and "tick 이 다시 띄운다" not in held and held.endswith(merge_worker.HELD_GONE_TAIL)


def test_등록에서_지운_PC_의_이슈도_사람이_머지_큐에서_누르면_수리가_뜬다(conn, road, failed, local, monkeypatch):  # noqa: F811
    there(age=700)
    pcs.delete(conn, "w1")
    monkeypatch.setattr(merge_queue, "can_launch", lambda state: True)
    rid = conn.execute("SELECT id FROM merge_request").fetchone()[0]
    failed()
    assert local == []
    tracker.set_src("web")
    try:
        code, _page, to = merge_queue._handle_repair(rid)
    finally:
        tracker.clear_src()
    assert (code, len(local)) == (200, 1) and to.startswith("/merge")


def test_저절로_안_뜨는_보류의_화면은_띄워_준다고_안_한다(conn, road, failed, local, monkeypatch):  # noqa: F811
    there(age=700)
    pcs.delete(conn, "w1")
    monkeypatch.setattr(merge_queue, "can_launch", lambda state: True)
    rid = conn.execute("SELECT id FROM merge_request").fetchone()[0]
    code, page, _to = merge_queue._handle_repair(rid)          # 누른 출처가 없다 — 보류로 남는다
    assert code == 200 and local == [] and "관제소가 띄운다" not in page and merge_worker.HELD_GONE_TAIL in page


# ── 맡겨 두었다 잇기 — 실제 처리기로 ─────────────────────────────────────────

import coord  # noqa: E402
import farwait  # noqa: E402
from test_far_rounds import decide, opened, reply, shut, tags, texts, turn  # noqa: E402


@pytest.fixture
def steered(conn, road, monkeypatch):  # noqa: F811
    """조정자가 w1 에서 도는 조정 이슈가 결정을 기다린다. 콘솔 안이다."""
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    signed(conn, "w1")
    iid = new(conn)
    tracker.add_issue_tag(conn, iid, tracker.COORD_TAG)
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    tracker.coord_slot_set(conn, A, A[:8], 1)
    there(far_row(A))
    return iid


def test_조정_이슈의_답도_맡겼다_조정자의_PC_가_돌아오면_한_번_간다(conn, road, steered, told):  # noqa: F811
    tracker.add_session(conn, steered, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    did = decide(conn, steered)
    shut(road)
    assert reply(conn, steered, did)[0] == "parked" and turn()[0] == 0 and texts(road) == []
    assert list(farwait.read(conn, steered).dids) == [str(did)] and tracker.WAIT_DECISION_TAG in tags(conn, steered)
    opened(road, far_row(A))
    assert turn()[0] == 1 and len(texts(road)) == 1 and "결정 답 재개" in texts(road)[0]
    assert turn()[0] == 0 and len(texts(road)) == 1
    assert not {tracker.WAIT_PC_TAG, tracker.WAIT_DECISION_TAG} & set(tags(conn, steered))
