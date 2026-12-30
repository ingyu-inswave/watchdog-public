"""이슈 #20676 판 4 — 맡겨 둔 답과 회차가 빠지거나 두 번 가던 자리. 도우미는 `test_far_rounds` 다."""
import sqlite3

import pytest

import askcopy
import batch
import driver
import farwait
import issues
import pcs
import tracker
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import C, GONE, WAIT, conn, local, logs, new, road, there, told  # noqa: F401 — 픽스처
from test_far_rounds import A, B, aside, balks, before, decide, ended, opened, parked, quiet, reply, shut, tags, talking, texts, turn, waiting  # noqa: F401 — 픽스처
from test_mirror_read import far_row, signed

ASK = 5001


def ask(conn, monkeypatch, iid, at="2026-12-25T09:00:00"):
    """`iid` 가 기다리던 팀원 요청의 답이 맡겨져 있다."""
    row = {"issue_id": ASK, "state": "answered", "to_login": "bob", "visible": "all"}
    monkeypatch.setattr(askcopy, "row", lambda c, i: row if int(i) == ASK else None)
    monkeypatch.setattr(askcopy, "answer_text", lambda c, i: "물음 1. 무엇\n답: 가")
    farwait.put(conn, iid, pc="w1", why=WAIT, at=at, asks=[ASK])


# ── 요건 이슈 ────────────────────────────────────────────────────────────────

def req(conn, iid):
    conn.execute("UPDATE issue SET is_req=1 WHERE id=?", (iid,))
    conn.commit()


@pytest.mark.parametrize("when", ["앞", "뒤"])
def test_요건의_산_세션에_온_답도_돌아온_배치에_한_번_간다(conn, road, talking, when):  # noqa: F811
    if when == "앞":
        req(conn, talking)
    parked(conn, road, talking)
    if when == "뒤":
        req(conn, talking)
    opened(road, far_row(A))
    turn()
    turn()
    assert len(texts(road)) == 1 and tracker.WAIT_PC_TAG not in tags(conn, talking)


def test_요건의_끝난_회차에_온_답은_다음_회차를_한_번_띄운다(conn, road, ended):  # noqa: F811
    req(conn, ended)
    parked(conn, road, ended)
    before(conn, ended)
    opened(road)
    assert turn()[0] == 1 and road.names() == ["launch"]
    there(far_row(A))
    assert turn() == (0, "") and road.names() == ["launch"]


def test_계정_여유_쪽은_요건을_안_집는다(conn):  # noqa: F811
    iid = new(conn)
    req(conn, iid)
    tracker.add_issue_tag(conn, iid, tracker.WAIT_ACCT_TAG)
    assert batch.acct_waiters(conn) == [] and batch._held_rows(conn)[:2] == ([], [])
    tracker.add_issue_tag(conn, iid, tracker.WAIT_PC_TAG)
    acct, pc, *_ = batch._held_rows(conn)
    assert acct == [] and [r["id"] for r in pc] == [iid]


# ── 겹쳐 온 답 ───────────────────────────────────────────────────────────────

def test_배치가_표식을_놓친_답은_남아_다음_배치에_한_번_간다(conn, road, ended):  # noqa: F811
    """배치가 답 하나를 잇는 순간 콘솔이 다른 답으로 `wait:decision` 을 먼저 뗀다."""
    a, b = decide(conn, ended, "하나"), decide(conn, ended, "둘")
    tracker.add_session(conn, ended, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    there(far_row(A))
    shut(road)
    assert reply(conn, ended, a)[0] == "parked"
    opened(road, far_row(A))
    real, other = tracker.claim_issue_tag, []

    def claim(c, iid, tag, **kw):
        if tag == tracker.WAIT_DECISION_TAG and not other:
            other.append(1)
            two = tracker.connect()
            assert reply(two, iid, b)[0] == "delivered"
            two.close()
        return real(c, iid, tag, **kw)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(tracker, "claim_issue_tag", claim)
        turn()
    assert len(texts(road)) == 1 and "둘" in texts(road)[0]
    turn()
    turn()
    assert len(texts(road)) == 2 and "하나" in texts(road)[1] and "둘" not in texts(road)[1]


def test_발사분이_없는_이슈에_고친_답이_먼저_갔으면_다시_안_간다(conn, road, monkeypatch):  # noqa: F811
    """표식을 놓친 배치가 답을 남겨도, 먼저 넣은 쪽이 제가 넣은 답을 걷는다."""
    signed(conn, "w1")
    iid = new(conn, A, "w1")
    there(far_row(A))
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    monkeypatch.setattr(batch, "_decision_resume_opts", lambda c, i: ({}, ""))
    did = decide(conn, iid)
    shut(road)
    assert reply(conn, iid, did)[0] == "parked"
    opened(road, far_row(A))
    real, other = tracker.claim_issue_tag, []

    def claim(c, i, tag, **kw):
        if tag == tracker.WAIT_DECISION_TAG and not other:
            other.append(1)
            two = tracker.connect()
            assert reply(two, i, did)[0] == "delivered"
            two.close()
        return real(c, i, tag, **kw)
    with monkeypatch.context() as m:
        m.setattr(tracker, "claim_issue_tag", claim)
        turn()
    turn()
    turn()
    assert len(texts(road)) == 1 and tracker.WAIT_PC_TAG not in tags(conn, iid)


def test_맡긴_답을_배치_전에_고쳐_답하면_한_번만_간다(conn, road):  # noqa: F811
    """화면의 한 건 답은 결정 번호를 안 준다."""
    signed(conn, "w1")
    iid = new(conn, A, "w1")
    there(far_row(A))
    did = decide(conn, iid)
    shut(road)
    assert reply(conn, iid, did)[0] == "parked"
    opened(road, far_row(A))
    assert batch.resume_on_decision(conn, iid, by="user", source="answer")[0] == "delivered"
    turn()
    turn()
    assert len(texts(road)) == 1 and tracker.WAIT_PC_TAG not in tags(conn, iid), texts(road)


# ── 걷은 것은 말한다 ─────────────────────────────────────────────────────────

def test_예약을_취소하면_걷은_답과_까닭을_적는다(conn, road, talking, monkeypatch):  # noqa: F811
    import resvact
    parked(conn, road, talking)
    ask(conn, monkeypatch, talking)
    assert resvact.cancel(conn, talking, was="")[0] == 200
    said = [x for x in logs(conn, talking) if "걷었다" in x]
    assert len(said) == 1 and f"팀원 요청 #{ASK} 의 답" in said[0] and "예약을 취소해" in said[0] and "결정" not in said[0]
    opened(road, far_row(A))
    turn()
    assert len(texts(road)) == 1 and "결정" in texts(road)[0]


def test_띄울_결정_답을_걷어도_적는다(conn, road, ended):  # noqa: F811
    import resvact
    parked(conn, road, ended)
    assert resvact.cancel(conn, ended, was="")[0] == 200
    said = [x for x in logs(conn, ended) if "걷었다" in x]
    assert len(said) == 1 and "결정 답 1건" in said[0]
    opened(road)
    turn()
    assert road.did == []


def test_걷을_것이_없으면_배치마다_사건도_줄도_안_쌓인다(conn, road, talking):  # noqa: F811
    parked(conn, road, talking)
    tracker.update(conn, talking, state="hold")
    was = logs(conn, talking), conn.execute("SELECT COUNT(*) FROM session_event").fetchone()[0]
    turn()
    turn()
    assert (logs(conn, talking), conn.execute("SELECT COUNT(*) FROM session_event").fetchone()[0]) == was


# ── 담당이 옮겨 갔다 ─────────────────────────────────────────────────────────

def given(monkeypatch):
    monkeypatch.setattr(tracker, "is_mine", lambda c, i: False)


def test_담당이_옮겨_가도_산_세션은_답을_받고_회차만_걷힌다(conn, road, talking, monkeypatch):  # noqa: F811
    parked(conn, road, talking)
    issues._continue_round(conn, talking, A[:8])
    assert farwait.read(conn, talking).round
    given(monkeypatch)
    opened(road, far_row(A))
    turn()
    turn()
    assert road.names() == ["chat"] and tracker.WAIT_PC_TAG not in tags(conn, talking)
    assert len([x for x in logs(conn, talking) if "담당이 옮겨 가" in x]) == 1


def test_담당이_옮겨_간_뒤에도_안_닿으면_붙들지_않고_적는다(conn, road, talking, monkeypatch):  # noqa: F811
    """`wait:pc` 는 팀으로 간다 — 새 담당은 뗄 수 없는 표식을 물려받는다."""
    parked(conn, road, talking)
    given(monkeypatch)
    turn()
    assert tracker.WAIT_PC_TAG not in tags(conn, talking) and "결정 답 1건" in logs(conn, talking)[-1] and road.did == []


# ── 한 이슈의 고장 ───────────────────────────────────────────────────────────

def test_한_이슈의_예외가_뒤와_계정_여유를_세우지_않는다(conn, road, talking, monkeypatch):  # noqa: F811
    more = new(conn, B, "w1")
    there(far_row(A), far_row(B))
    parked(conn, road, talking)
    parked(conn, road, more)
    opened(road, far_row(A), far_row(B))
    real = batch._pc_resume_one

    def one(c, iid, *a, **k):
        if iid == talking:
            raise OSError("디스크")
        return real(c, iid, *a, **k)
    seen = []
    with monkeypatch.context() as m:
        m.setattr(batch, "_pc_resume_one", one)
        m.setattr(batch, "_acct_waiters", lambda *a: seen.append(1) or [])
        m.setattr(batch, "_held_rows", lambda c, real=batch._held_rows: ([{}], *real(c)[1:]))
        _n, said = turn()
    assert seen and "디스크" in said and len(texts(road)) == 1 and f"#{more} " in texts(road)[0]
    before(conn, talking)                       # 집은 채 남았다 — 때가 지나면 다시 집는다
    turn()
    turn()
    assert len(texts(road)) == 2 and f"#{talking} " in texts(road)[1]


# ── 띄우기 시작한 때 ─────────────────────────────────────────────────────────

def test_발사문을_짓는_동안_온_답은_새_세션에_간다(conn, road, ended, monkeypatch):  # noqa: F811
    did, clock = decide(conn, ended), ["2026-12-25T10:00:00"]
    there()
    opened(road)
    build = issues.session_prompt

    def prompt(*a, **k):
        got = build(*a, **k)
        farwait.put(conn, ended, pc="w1", why=WAIT, at="2026-12-25T10:00:05", dids=[did])
        clock[0] = "2026-12-25T10:00:09"
        return got
    monkeypatch.setattr(tracker, "_now", lambda: clock[0])
    monkeypatch.setattr(issues, "session_prompt", prompt)
    assert issues._auto_launch(conn, ended, {}, by="answer").startswith("launched")
    assert list(farwait.read(conn, ended).dids) == [str(did)]


# ── 등록에서 지운 PC ─────────────────────────────────────────────────────────

def test_지운_PC_를_기다리던_이슈_여럿은_알림_하나다(conn, road, told):  # noqa: F811
    signed(conn, "w1")
    iids = [new(conn, C, "w1") for _n in range(3)]
    for iid in iids:
        tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    there()
    for iid in iids:
        parked(conn, road, iid)
    there(age=700)
    pcs.delete(conn, "w1")
    turn()
    turn()
    assert len(told) == 1 and "3건" in told[0][0] and all(f"#{i} " in told[0][1] for i in iids) and GONE in told[0][1]
    assert all(GONE in logs(conn, i)[-1] and tracker.WAIT_PC_TAG not in tags(conn, i) for i in iids)


# ── 발사 몫 ──────────────────────────────────────────────────────────────────

def test_산_세션에_넣을_답은_발사_몫을_안_기다린다(conn, road, talking, monkeypatch):  # noqa: F811
    monkeypatch.setattr(batch, "ACCT_RESUME_MAX", 0)
    end = new(conn, C, "w1", model="opus", effort="high")
    tracker.add_issue_tag(conn, end, tracker.WAIT_DECISION_TAG)
    parked(conn, road, end)
    parked(conn, road, talking)
    before(conn, end)
    opened(road, far_row(A))
    turn()
    assert road.names() == ["chat"] and tracker.WAIT_PC_TAG in tags(conn, end) and farwait.read(conn, end).taken is None


def test_구동기가_거절해도_산_세션은_답을_받고_회차는_기다린다(conn, road, talking, monkeypatch):  # noqa: F811
    parked(conn, road, talking)
    issues._continue_round(conn, talking, A[:8])
    opened(road, far_row(A))
    with monkeypatch.context() as m:
        m.setattr(driver, "refusal", lambda *a, **kw: "구동기가 쉰다")
        turn()
        turn()
        got = farwait.read(conn, talking)
        assert road.names() == ["chat"] and got.round and not got.dids and got.taken is None
    turn()
    assert road.names() == ["chat", "launch"] and len(texts(road)) == 1


# ── 올린 이슈로 옮기기 ───────────────────────────────────────────────────────

def test_옮긴_것은_합쳐지고_짝이_없는_결정은_옛_번호에_남는다(conn, road, talking):  # noqa: F811
    old, to = talking, new(conn)
    a, b = decide(conn, old, "하나"), decide(conn, old, "둘")
    farwait.put(conn, old, pc="w1", why=WAIT, at="2026-12-25T09:00:00", dids=[a, b], asks=[ASK])
    farwait.move(conn, old, to, {a: 901}, {})
    assert farwait.read(conn, to).dids == {"901": "2026-12-25T09:00:00"} and list(farwait.read(conn, to).asks) == [str(ASK)]
    assert list(farwait.read(conn, old).dids) == [str(b)] and tracker.WAIT_PC_TAG in tags(conn, to)
    farwait.move(conn, old, to, {a: 901, b: 902}, {})
    farwait.move(conn, old, to, {a: 901, b: 902}, {})
    assert set(farwait.read(conn, to).dids) == {"901", "902"} and farwait.read(conn, old) is None
    assert isinstance(conn, sqlite3.Connection) and not conn.in_transaction


def test_빼_둔_PC_의_산_세션이_거절한_요청_답도_차례마다_다시_안_보낸다(conn, road, waiting, monkeypatch):  # noqa: F811
    tracker.claim_issue_tag(conn, waiting, tracker.WAIT_DECISION_TAG)
    ask(conn, monkeypatch, waiting)
    aside(conn)
    balks(road)
    turn()
    seen = logs(conn, waiting)
    turn()
    turn()
    assert len(texts(road)) == 1 and logs(conn, waiting) == seen and farwait.read(conn, waiting).asks
