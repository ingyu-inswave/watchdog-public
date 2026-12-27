"""이슈 #20676 — 다른 PC 의 거울이 없어지거나 잠깐 끊긴 때. 세션 행이 그 PC 를 말하면 여기서 끄지도, 잇지도, 또 띄우지도 않고, 끊긴 것이
이슈에 표식을 남기지 않는다."""
import os
import shutil

import pytest

import batch
import coord
import dispatch
import issues
import launchgate
import mirror
import notify
import plainchat
import reserve
import sessguard
import tracker
from test_elsewhere import FAR_START, _gate, quiet  # noqa: F401 — 픽스처
from test_mirror_read import A, B, C, Pc, far_row, here, issue, local_record, wd  # noqa: F401 — 픽스처

STOP, RESUME = dispatch.stop_session, dispatch.resume_claude
AUTO_LAUNCH = issues._auto_launch
WAIT = "w1 이 닿지 않아 기다린다"
NEVER = "w1 이 닿지 않는다(받은 값이 없다) — 그 PC 의 세션이 도는지 모른다"


@pytest.fixture(params=["빈 mirror", "mirror 없음", "loopback 만"])
def gone(request, wd, conn):  # noqa: F811
    """w1 의 세션이 붙은 이슈 하나, 그리고 w1 의 거울이 없는 새 프로세스."""
    iid = issue(conn, A, pc="w1")
    Pc("w1").live(far_row(A)).record(A)
    shutil.rmtree(os.path.join(mirror.root(), "w1"))
    if request.param == "mirror 없음":
        os.rmdir(mirror.root())
    elif request.param == "loopback 만":
        Pc("loopback").live()
    for memo in (mirror._live, mirror._index, sessguard._TOLD, tracker.PC_WRITTEN):
        memo.clear()
    return iid


# ── 거울 폴더가 없어진 때 ──────────────────────────────────────────────────

def test_거울이_없어져도_그_PC_의_세션이다(gone, conn, quiet, monkeypatch):  # noqa: F811
    assert sessguard.elsewhere(A) == sessguard.elsewhere(bg=A[:8]) == "w1" and sessguard.elsewhere(B) == ""
    v = sessguard.check_start(conn, gone)
    assert (v.ok, v.reason) == (False, NEVER) and _gate(conn, gone, "own") == WAIT
    assert STOP(A[:8]) == (False, NEVER) and RESUME(A, "/w", "go") == (False, NEVER)
    with pytest.raises(sessguard.RegistryError, match="닿지 않는다"):
        coord.slot_state({"sid": A, "bg_id": A[:8]}, agents_all=lambda: pytest.fail("목록을 물었다"))
    assert plainchat._elsewhere(conn, gone) == f"{NEVER}. {plainchat.FAR_WAY}"
    # 이 PC 의 이슈와 새 이슈는 그대로 뜬다
    assert sessguard.check_start(conn, issue(conn, B)).ok and sessguard.check_start(conn, issue(conn)).ok


def test_묻기는_프로세스에_한_번이고_거울이나_행이_바뀌면_다시_묻는다(wd, conn, monkeypatch):  # noqa: F811
    asked, real = [], tracker.any_far_session
    monkeypatch.setattr(tracker, "any_far_session", lambda: asked.append(1) or real())
    issue(conn, A)
    for _ in range(3):
        assert not sessguard.has_far()
    assert len(asked) == 1
    w1 = Pc("w1").live()                    # 다른 프로세스가 w1 의 행을 적는다
    assert sessguard.has_far() and len(asked) == 1
    conn.execute("UPDATE issue_session SET pc='w1'")
    conn.commit()
    shutil.rmtree(w1.path())
    assert [sessguard.has_far() for _ in range(3)] == [True] * 3 and len(asked) == 2
    os.rmdir(mirror.root())
    assert sessguard.has_far() and len(asked) == 3
    conn.execute("UPDATE issue_session SET pc=''")
    conn.commit()
    sessguard._TOLD.clear()
    assert not sessguard.has_far()
    issue(conn, B, pc="w1")                 # 이 프로세스가 적었다
    assert sessguard.has_far() and len(asked) == 4


def test_있는지_못_물으면_이_PC_것이라고_안_한다(wd, conn, monkeypatch):  # noqa: F811
    def broken():
        raise tracker.sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(tracker, "any_far_session", broken)
    with pytest.raises(sessguard.RegistryError, match="못 읽었다"):
        sessguard.elsewhere(A)
    v = sessguard.check_start(conn, issue(conn, A))
    assert not v.ok and v.error


# ── 승인 대기열 ────────────────────────────────────────────────────────────

def _approve(conn):
    conn.execute("UPDATE issue SET owner='claude', state='open'")
    conn.commit()


@pytest.mark.parametrize("alive,age", [((), 0), ((), 180), ((A, B), 0), ((A, B), 180)])
def test_다른_PC_의_이슈는_대기열의_자리를_안_먹는다(wd, conn, alive, age):  # noqa: F811
    iids = [issue(conn, A, pc="w1"), issue(conn, B, pc="w1"), issue(conn), issue(conn, C)]
    _approve(conn)
    w1 = Pc("w1").live(*map(far_row, alive), age=age)
    assert [r["id"] for r in tracker.launch_queue(conn, limit=2)] == iids[2:]
    row = tracker.get(conn, iids[0])
    assert issues._not_ready_reason(conn, row) == launchgate.block(conn, row, by="queue") != ""
    shutil.rmtree(w1.path())
    assert [r["id"] for r in tracker.launch_queue(conn, limit=2)] == iids[2:]


# ── 잠깐 끊긴 때 ───────────────────────────────────────────────────────────

@pytest.fixture
def launched(conn, monkeypatch):
    """진짜 자동 발사. 알림과 명령을 모은다."""
    out = []
    monkeypatch.setattr(issues, "_auto_launch", AUTO_LAUNCH)
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **k: pytest.fail("띄웠다"))
    monkeypatch.setattr(notify, "emit", lambda kind, title, **k: out.append((kind, title)))
    return out


def _older(conn, sid=A, pc="w1", age=0, alive=()):
    """옛 회차는 `pc` 에, 새 회차는 이 PC 에서 끝났다."""
    iid = issue(conn, sid, pc=pc)
    conn.execute("UPDATE issue_session SET created='2026-12-01 09:00:00' WHERE issue_id=?", (iid,))
    tracker.add_session(conn, iid, "t2", claude_sid=C, bg_id=C[:8])
    return iid


def _logs(conn, iid):
    return [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]


@pytest.mark.parametrize("alive,age", [((), 180), ((A,), 180), ((A,), 0)])
def test_옛_회차의_PC_가_막으면_문과_가드가_같은_말을_한다(wd, conn, launched, alive, age):  # noqa: F811
    iid = _older(conn)
    w1 = Pc("w1").live(*map(far_row, alive), age=age)
    want = ("w1 의 세션은 여기서 볼 수만 있다" if not age else f"옛 회차({A[:8]})의 PC w1 이 닿지 않는다(3분 전 값)")
    why = sessguard.check_start(conn, iid).reason
    assert want in why and launchgate.is_far(why)
    if age:                     # 닿지 않는 동안 문은 짧은 말로 기다린다
        why = WAIT
    assert _gate(conn, iid, "queue") == why
    before = _logs(conn, iid), tracker.get(conn, iid)["tags"]
    assert issues._auto_launch(conn, iid, None, by="queue") == f"launch-held: {why}"
    assert (_logs(conn, iid), tracker.get(conn, iid)["tags"]) == before and launched == []
    w1.live()
    assert sessguard.check_start(conn, iid).ok and _gate(conn, iid, "queue") is None


def test_문을_지난_뒤에_끊겨도_표식과_알림이_없다(wd, conn, launched, monkeypatch):  # noqa: F811
    iid = _older(conn)
    _approve(conn)
    w1, real = Pc("w1").live(), sessguard.clear_for_launch
    monkeypatch.setattr(sessguard, "clear_for_launch", lambda *a, **k: (w1.age(180), real(*a, **k))[1])
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda *a, **k: 0)
    line = issues.launch_ready_now(conn, iid, "승인 대기열 자동 발사", live=0)
    row = tracker.get(conn, iid)
    assert line.startswith("대기 — 옛 회차") and (row["state"], row["tags"] or "") == ("open", "") and launched == []
    assert not [t for t in _logs(conn, iid) if "차단" in t or "실패" in t]


def test_보이는_산_세션을_끊긴_PC_보다_먼저_말한다(wd, conn):  # noqa: F811
    iid = issue(conn, A, pc="w2")
    conn.execute("UPDATE issue_session SET created='2026-12-01 09:00:00'")
    tracker.add_session(conn, iid, "t2", claude_sid=B, bg_id=B[:8], pc="w1")
    Pc("w2").live(age=180)
    Pc("w1").live(far_row(B))
    v = sessguard.check_start(conn, iid)
    assert "이어서 하려면 w1 에서 이어라" in v.reason and _gate(conn, iid, "own") == v.reason
    assert not sessguard.clear_for_launch(conn, iid, stop=lambda bg: pytest.fail("정지를 보냈다"))[0]


# ── 때가 된 예약과 착지 깨우기 ─────────────────────────────────────────────

SHA, BRANCH = "abc1234def5678", "i1-a"
DUE = "2026-12-20"


@pytest.fixture
def woke(conn, monkeypatch, quiet):  # noqa: F811
    """띄운 이슈와 나간 알림."""
    out = {"launched": [], "notes": []}
    monkeypatch.setattr(issues, "_auto_launch", lambda conn, iid, last, **k: out["launched"].append(iid) or "launched · zzzz9999 (깨움)")
    monkeypatch.setattr(notify, "emit", lambda kind, title, **k: out["notes"].append((kind, title)))
    return out


SCENES = [((A,), 0), ((A,), 180), ((), 180)]


@pytest.mark.parametrize("alive,age", SCENES)
def test_때가_된_예약은_다른_PC_에_막혀도_안_버려진다(wd, conn, woke, alive, age):  # noqa: F811
    iid = _older(conn)
    w1 = Pc("w1").live(*map(far_row, alive), age=age)
    assert tracker.resv_set(conn, iid, DUE, "이어서 한다")
    before = _logs(conn, iid)
    for _ in range(3):
        assert batch._wake_pass(conn, "2026-12-25T10:00") == ["held"]
    row = tracker.get(conn, iid)
    assert (row["resv_at"], row["resv_woke"]) == (DUE, "") and _logs(conn, iid) == before and woke == {"launched": [], "notes": []}
    # 기다리는 까닭은 지난 예약의 진단이 말한다
    assert reserve.of(conn, row, "2026-12-25").why == reserve.WHY_MISSED
    assert "w1" in launchgate.block(conn, row, by="date")
    w1.live()
    assert batch._wake_pass(conn, "2026-12-25T10:10") == ["launched"] and woke["launched"] == [iid]


def _self_wait(conn, iid):
    rid = tracker.merge_req_create(conn, iid, BRANCH, "초록")
    assert tracker.merge_req_mark(conn, rid, "merged", "착지")
    tracker.add_issue_tag(conn, iid, "wait:merge")
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=iid, detail=str(rid))
    conn.execute("UPDATE merge_request SET created='2026-12-01 09:00:00'")
    conn.commit()
    return rid


def _waits(conn, iid):
    return "wait:merge" in (tracker.get(conn, iid)["tags"] or "").split(",")


@pytest.mark.parametrize("alive,age", SCENES)
def test_제_착지의_깨우기는_다른_PC_가_풀리면_한_번_뜬다(wd, conn, woke, alive, age):  # noqa: F811
    iid = _older(conn)
    w1, rid = Pc("w1").live(*map(far_row, alive), age=age), _self_wait(conn, iid)
    assert batch._resume_self(conn, iid, SHA, BRANCH, 0, "main", rid=rid)[0] == "held"
    logs = _logs(conn, iid)
    assert "w1" in logs[-1] and "5분마다 다시 본다" in logs[-1] and "전달 실패" not in logs[-1]
    assert _waits(conn, iid) and issues.self_merge_landed(conn, iid)        # 사람 앞에 서는 그 상태다
    for _ in range(3):
        assert batch.retry_missed_wakes(conn)["waiting"] == 1
    assert _logs(conn, iid) == logs and woke == {"launched": [], "notes": []}
    w1.live()
    assert batch.retry_missed_wakes(conn)["launched"] == 1 and woke["launched"] == [iid] and not _waits(conn, iid)
    assert not any(batch.retry_missed_wakes(conn).values()) and woke["launched"] == [iid]


def test_판_장부의_착지도_다시_보고_한_번만_뜬다(wd, conn, woke, monkeypatch):  # noqa: F811
    from test_pan_resume_self import LEDGER
    iid = _older(conn)
    conn.execute("UPDATE issue SET body=? WHERE id=?", (LEDGER, iid))
    conn.commit()
    w1 = Pc("w1").live(age=180)
    assert batch._resume_self(conn, iid, SHA, BRANCH, 2, "main")[0] == "held"
    assert batch.retry_missed_wakes(conn)["waiting"] == 1
    w1.live()
    assert batch.retry_missed_wakes(conn)["launched"] == 1
    assert not any(batch.retry_missed_wakes(conn).values()) and woke["launched"] == [iid]
    assert any("판 2 끝남" in t and "· launched" in t for t in _logs(conn, iid))


@pytest.mark.parametrize("alive,age", SCENES)
def test_머지_대기자도_표식_없이_기다렸다가_뜬다(wd, conn, woke, alive, age):  # noqa: F811
    iid, rival = _older(conn), issue(conn)
    tracker.add_issue_tag(conn, iid, "wait:merge")
    assert tracker.add_dep(conn, iid, rival, allow_done=True) is None
    w1 = Pc("w1").live(*map(far_row, alive), age=age)
    batch.resume_on_merge(rival, SHA, branch=BRANCH, conn=conn, wake_self=False)
    logs = _logs(conn, iid)
    assert logs[-1].startswith("[머지 재개 보류]") and "w1" in logs[-1] and "5분마다 다시 본다" in logs[-1]
    for _ in range(3):
        assert batch.retry_missed_wakes(conn)["waiting"] == 1
    row = tracker.get(conn, iid)
    assert _logs(conn, iid) == logs and tracker.NO_LAUNCH_TAG not in row["tags"] and _waits(conn, iid) and woke["launched"] == []
    assert not [n for n in woke["notes"] if n[0] != "merge_resume"] and "승인 창" not in str(woke["notes"])
    w1.live()
    assert batch.retry_missed_wakes(conn)["launched"] == 1 and woke["launched"] == [iid] and not _waits(conn, iid)
