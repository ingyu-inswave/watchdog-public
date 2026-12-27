"""이슈 #20676 판 4 — 배치와 이슈 쪽의 부르는 자리. 못 전한 답과 못 띄운 회차가 다른 PC 가 돌아온 다음 배치에 한 번 간다.
도우미는 `test_far_launch`·`test_far_acts` 다."""
import json

import pytest

import batch
import console
import dispatch
import errand
import issues
import notify
import pcs
import peersock
import sessguard
import tracker
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import GONE, WAIT, auto, bound, conn, cut, hand, local, logs, new, old, road, settle, there, told  # noqa: F401 — 픽스처
from test_mirror_read import A, B, C, Pc, far_row, here, signed  # noqa: F401 — 픽스처

# ── 사람의 요청 안에서 저절로 뜨는 것 ─────────────────────────────────────────


def gone(conn, iid):
    """`iid` 의 마지막 회차가 등록에서 지운 w1 에서 돌았다."""
    old(conn, iid)
    signed(conn, "w1")
    there(age=700)
    pcs.delete(conn, "w1")
    return iid


def test_사람이_선행을_닫아도_풀린_대기자는_저절로_뜬_것이다(conn, road, local):  # noqa: F811
    first, seen = new(conn), []
    waiter = gone(conn, new(conn))
    tracker.add_issue_tag(conn, waiter, "wait:merge")
    tracker.add_dep(conn, waiter, first)
    road.tell(up=False)
    look = dispatch.launch_place

    def place(*a, **k):
        seen.append((tracker.in_manual(), tracker.pressed()))
        return look(*a, **k)
    with hand(), pytest.MonkeyPatch.context() as m:
        m.setattr(dispatch, "launch_place", place)
        code, *_ = issues.handle_set(first, {"set": ["state"], "state": ["done"]})
        assert tracker.in_manual()                      # 요청의 표지는 돌아왔다
    assert tracker.get(conn, first)["state"] == "done" and local == [] and not any(x for s in seen for x in s)
    assert any(GONE in x for x in logs(conn, waiter)), logs(conn, waiter)


def test_코드_코멘트로_띄우는_것은_사람이_누른_것이다(conn, road, local):  # noqa: F811
    iid = gone(conn, new(conn))
    road.tell(up=False)
    assert not console._launch_for_comment(conn, iid)[0] and local == []            # 세션이나 배치가 부른 것
    tracker.set_src("web")
    try:
        ok, line = console._launch_for_comment(conn, iid)
    finally:
        tracker.clear_src()
    assert ok and len(local) == 1, line
    assert not tracker.pressed()


# ── 기다려도 안 풀리는 까닭 ──────────────────────────────────────────────────

import limitwake  # noqa: E402
import secretary  # noqa: E402
from test_far_callers import clean, far, fire, sched  # noqa: F401,E402 — 픽스처
from test_far_callers2 import limited, sec, tick  # noqa: F401,E402 — 픽스처


def test_등록에서_지운_PC_의_까닭은_예약을_세워_두지_않는다(conn, road):  # noqa: F811
    cid, p = sched(conn, far(conn, far_row(A)))
    notes = []
    _key, how, got = fire(p, notes, guard=lambda *a: GONE)
    assert how == "done" and got["reason"] == GONE              # 기다리면 `held` 다
    assert not sessguard.waits(GONE) and sessguard.waits(WAIT) and not sessguard.waits(sessguard.FAR_HEAD + "w1 에 있어 — 이어서") \
        and not sessguard.waits("일하는 세션이 있다")


def test_등록에서_지운_PC_의_까닭은_한도_깨우기를_세워_두지_않는다(conn, road, limited, monkeypatch):  # noqa: F811
    far(conn)
    run = limitwake.run
    monkeypatch.setattr(limitwake, "run", lambda c, **kw: run(c, **{**kw, "check_wake": lambda *a: GONE}))
    n, logs, cards = tick(conn, limited)
    assert n == 0 and cards[0]["failed"] == 1 and logs == [f"[한도 깨우기] 실패: {GONE} — 세션 {A[:8]}, w1 로그인 나"]


def test_등록에서_지운_PC_의_조수_교체는_바로_끝난다(conn, road, sec, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sessguard, "check_start", lambda *a, **k: sessguard.Verdict(False, GONE))
    how, line, bg = secretary.renew(conn, iid=sec)
    assert (how, bg) == ("ok", "") and GONE in line


@pytest.mark.parametrize("code", dispatch.NOT_NOW + dispatch.NOT_HERE)
def test_이어_띄우는_순간_닫힌_길은_한도_깨우기의_시도로_안_센다(conn, road, limited, code):  # noqa: F811
    """다리의 상태 파일은 아직 열렸다고 말한다. 하루 세 번 가운데 하나를 쓰지 않는다."""
    far(conn)
    good, road.say = road.say, lambda name, args: ("refused", {"code": code, "reason": "코드를 맞추는 중이다"})
    for _n in range(limitwake.DAILY_WAKE_CAP + 1):
        n, said, cards = tick(conn, limited)
        assert n == 0 and not said and not any(c["failed"] for c in cards)
    road.say = good
    assert tick(conn, limited)[0] == 1
    got = dispatch.Shut((False, "까닭"))
    assert got == (False, "까닭") and not got[0]


# ── 끄기와 이름 ─────────────────────────────────────────────────────────────

import sessionctl  # noqa: E402


def test_다른_PC_의_세션을_끄면_표식도_그_PC_에서_치운다(conn, road, monkeypatch):  # noqa: F811
    iid = far(conn, far_row(A))
    monkeypatch.setattr(sessionctl, "drop_marker", lambda sid: pytest.fail("이 PC 의 표식을 만졌다"))
    monkeypatch.setattr(sessionctl, "_drop_far", lambda pc, sid: road.did.append(("표식", pc, sid)))
    ok, _out = issues._stop_and_withdraw(iid, A[:8])
    assert ok and [d[0] for d in road.did] == ["stop", "표식"] and road.did[1][1:] == ("w1", A)


def test_다른_PC_의_세션_이름을_못_고치면_까닭을_말한다(conn, road, monkeypatch):  # noqa: F811
    iid = far(conn, far_row(A))
    tracker.add_session(conn, iid, "t", claude_sid=C, bg_id=C[:8])
    monkeypatch.setattr(issues.claude_run, "strip_issue_tag", lambda bg: False)
    monkeypatch.setattr(issues.claude_run, "rename_session", lambda bg, no: False)
    assert issues._far_name_why(A[:8]) == ". 세션이 w1 에 있다" and issues._far_name_why(C[:8]) == ""
    road.tell(up=False)
    assert issues._far_name_why(A[:8]).startswith(". w1 에 지금 일을 시킬 수 없다")


# ── 맡겨 두었다 잇기 — 답과 회차 ─────────────────────────────────────────────

import datetime  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

import farwait  # noqa: E402
import work  # noqa: E402
from test_far_launch import OUT, ago, ask, late, rows  # noqa: E402

BACK = "/tmp/far.sock"


@pytest.fixture(autouse=True)
def quiet(monkeypatch, request):
    """승인 창은 안 기다린다. 계정 여유는 늘 있다."""
    monkeypatch.setattr(batch.transcript, "watch_delivery", lambda *a, **k: "")


def decide(conn, iid, title="무엇", answer="가"):
    did = tracker.add_decision(conn, iid, title=title, body="", options=["가", "나"])
    if answer:
        tracker.answer_decision(conn, did, answer=answer, answer_opt=1, by="user")
    return did


def reply(conn, iid, *dids):
    return batch.resume_on_decision(conn, iid, by="user", source="answer", dids=dids)


def turn():
    return batch.resume_on_acct()


def tags(conn, iid):
    return tracker.get(conn, iid)["tags"].split(",")


def texts(road):
    return [a["text"] for n, a in road.did if n == "chat"]


def shut(road):
    road.tell(up=False)


def opened(road, *alive):
    road.tell()
    there(*alive)


def before(conn, iid, sec=700):
    """맡긴 일을 `sec` 초 전의 것으로 민다 — 시각이 초 단위라 뜬 회차와 같은 초에 서지 않게."""
    r = conn.execute("SELECT id, detail FROM session_event WHERE issue_id=? AND kind='pc_wait' ORDER BY id DESC LIMIT 1", (iid,)).fetchone()
    at = (datetime.datetime.now() - datetime.timedelta(seconds=sec)).isoformat(timespec="seconds")
    d = json.loads(r["detail"])
    for k in ("dids", "asks"):
        d[k] = {x: at for x in d.get(k) or {}}
    if d.get("round"):
        d["round"]["at"] = at
    if d.get("taken"):
        d["taken"]["at"] = at
    conn.execute("UPDATE session_event SET detail=? WHERE id=?", (json.dumps(d), r["id"]))
    conn.commit()


@pytest.fixture
def talking(conn, road):  # noqa: F811
    """w1 에서 도는 세션이 표식 없이 결정을 올리고 일을 잇는 이슈."""
    signed(conn, "w1")
    iid = new(conn, A, "w1")
    there(far_row(A))
    return iid


@pytest.fixture
def ended(conn, road):  # noqa: F811
    """w1 에서 끝난 회차가 결정을 기다리는 이슈."""
    signed(conn, "w1")
    iid = new(conn, C, "w1", model="opus", effort="high")
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    there()
    return iid


def test_닿는_PC_의_산_세션은_답을_바로_받는다(conn, road, talking):  # noqa: F811
    did = decide(conn, talking)
    assert reply(conn, talking, did)[0] == "delivered" and len(texts(road)) == 1
    assert tracker.WAIT_PC_TAG not in tags(conn, talking) and farwait.read(conn, talking) is None


def test_닿지_않는_PC_의_산_세션에_온_답은_사라지지_않고_돌아온_배치에_한_번_간다(conn, road, talking, told):  # noqa: F811
    did = decide(conn, talking)
    shut(road)
    st, line = reply(conn, talking, did)
    assert st == "parked" and line == f"[다른 PC 대기] {WAIT} — {farwait.TAIL}" and line in logs(conn, talking)
    assert tracker.WAIT_PC_TAG in tags(conn, talking) and road.did == []
    seen = logs(conn, talking)
    turn()
    turn()
    assert logs(conn, talking) == seen and road.did == []
    opened(road, far_row(A))
    turn()
    turn()
    assert len(texts(road)) == 1 and f"{talking}.1 " in texts(road)[0]
    assert tracker.WAIT_PC_TAG not in tags(conn, talking)


def test_기록_번호가_빈_세션도_닿지_않으면_맡긴다(conn, road, told):  # noqa: F811
    iid = tracker.create(conn, "일", size="M", tags="repo:aa")
    tracker.add_session(conn, iid, "t", claude_sid="", bg_id=A[:8], pc="w1")
    signed(conn, "w1")
    there(far_row(A))
    shut(road)
    assert reply(conn, iid, decide(conn, iid))[0] == "parked"
    opened(road, far_row(A))
    turn()
    assert len(texts(road)) == 1


def test_보내는_순간에_닫힌_길도_맡긴다(conn, road, talking):  # noqa: F811
    did, good = decide(conn, talking), road.say
    road.say = lambda *a: ("refused", {"code": "away", "reason": "코드를 맞추는 중이다"})
    assert reply(conn, talking, did)[0] == "parked"
    road.say = good
    turn()
    assert len(texts(road)) == 2 and tracker.WAIT_PC_TAG not in tags(conn, talking)      # 거절된 것 하나, 간 것 하나


def test_들어갔는지_모르는_답은_다시_안_가고_사람이_본다(conn, road, talking, told):  # noqa: F811
    road.say = lambda *a: None
    assert reply(conn, talking, decide(conn, talking))[0] == "held"
    turn()
    assert len(texts(road)) == 1 and len(told) == 1 and "들어갔는지 모름" in told[0][0]
    assert tracker.WAIT_PC_TAG not in tags(conn, talking)


def test_끝난_회차의_답은_PC_가_돌아온_배치가_다음_회차를_띄운다(conn, road, ended, told):  # noqa: F811
    did = decide(conn, ended)
    shut(road)
    assert reply(conn, ended, did)[0] == "parked" and tracker.WAIT_DECISION_TAG in tags(conn, ended)
    opened(road)
    before(conn, ended)
    assert turn()[0] == 1 and road.names() == ["launch"] and bound(conn, ended)[0] == (A[:8], "w1", "launch")
    assert not {tracker.WAIT_PC_TAG, tracker.WAIT_DECISION_TAG} & set(tags(conn, ended))
    there(far_row(A))
    assert turn() == (0, "") and road.names() == ["launch"]


def test_두_답이_따로_와도_한_통이나_한_회차다(conn, road, talking):  # noqa: F811
    a, b = decide(conn, talking, "하나"), decide(conn, talking, "둘")
    shut(road)
    reply(conn, talking, a)
    assert reply(conn, talking, b) == ("parked", "")
    opened(road, far_row(A))
    turn()
    assert len(texts(road)) == 1 and "하나" in texts(road)[0] and "둘" in texts(road)[0]


def test_맡긴_동안_고친_답은_고친_글로_가고_거둔_답은_안_간다(conn, road, talking):  # noqa: F811
    a, b = decide(conn, talking, "하나"), decide(conn, talking, "둘")
    shut(road)
    reply(conn, talking, a, b)
    tracker.reopen_decision(conn, a)
    tracker.reopen_decision(conn, b)
    tracker.answer_decision(conn, a, answer="바꾼 답", by="user")
    opened(road, far_row(A))
    turn()
    assert len(texts(road)) == 1 and "바꾼 답" in texts(road)[0] and "둘" not in texts(road)[0]


def test_거둔_답뿐이면_아무것도_안_한다(conn, road, ended):  # noqa: F811
    did = decide(conn, ended)
    shut(road)
    reply(conn, ended, did)
    tracker.reopen_decision(conn, did)
    opened(road)
    turn()
    assert road.did == [] and tracker.WAIT_PC_TAG not in tags(conn, ended) and tracker.WAIT_DECISION_TAG in tags(conn, ended)


def test_맡긴_답이_고쳐져_먼저_갔으면_다시_안_간다(conn, road, talking):  # noqa: F811
    did = decide(conn, talking)
    shut(road)
    reply(conn, talking, did)
    opened(road, far_row(A))
    assert reply(conn, talking, did)[0] == "delivered"
    turn()
    assert len(texts(road)) == 1


def test_받을_세션이_그_사이_끝났으면_그렇게_적는다(conn, road, talking):  # noqa: F811
    did = decide(conn, talking)
    shut(road)
    reply(conn, talking, did)
    opened(road)
    turn()
    assert road.did == [] and tracker.WAIT_PC_TAG not in tags(conn, talking) and "답을 받을 세션이 그 사이 끝났다" in logs(conn, talking)[-1]


# 한 번만

def test_두_배치가_함께_집어도_한쪽만_잇는다(conn, road, talking):  # noqa: F811
    did = decide(conn, talking)
    shut(road)
    reply(conn, talking, did)
    opened(road, far_row(A))
    two, real, inner = tracker.connect(), batch._pc_resume_one, []

    def mid(c, iid, held, **k):                 # 집은 뒤 다른 배치가 처음부터 돈다
        if not inner:
            inner.append(1)
            assert farwait.take(two, iid) is None
            turn()
        return real(c, iid, held, **k)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(batch, "_pc_resume_one", mid)
        turn()
    two.close()
    assert inner and len(texts(road)) == 1


def test_집은_뒤_하기_전에_죽으면_다음_배치가_잇는다(conn, road, ended):  # noqa: F811
    did = decide(conn, ended)
    shut(road)
    reply(conn, ended, did)
    opened(road)
    assert farwait.take(conn, ended).dids
    tracker.claim_issue_tag(conn, ended, tracker.WAIT_DECISION_TAG)         # 띄우려고 표식까지 뗀 뒤
    turn()
    assert road.did == []                       # 방금 집혔다
    before(conn, ended)
    assert turn()[0] == 1 and road.names() == ["launch"]


def test_글을_넣은_뒤_적기_전에_죽었으면_다시_안_넣는다(conn, road, talking):  # noqa: F811
    did = decide(conn, talking)
    shut(road)
    reply(conn, talking, did)
    opened(road, far_row(A))
    farwait.take(conn, talking)
    before(conn, talking)
    with pytest.MonkeyPatch.context() as m:         # 걷는 줄 앞에서 죽었다
        m.setattr(farwait, "done", lambda *a, **k: None)
        batch._push_answer_to_live(conn, talking, lambda x: x, tail="", dids=[did])
    turn()
    assert len(texts(road)) == 1 and tracker.WAIT_PC_TAG not in tags(conn, talking)


def test_띄운_뒤_적기_전에_죽었으면_다시_안_띄우고_사람에게_말한다(conn, road, ended, told):  # noqa: F811
    did = decide(conn, ended)
    shut(road)
    reply(conn, ended, did)
    opened(road)
    farwait.take(conn, ended)
    before(conn, ended)
    conn.execute("INSERT INTO work(executor_id,kind,payload,state,issue_id,created,updated) VALUES('local','launch','{}','done',?,?,?)",
                 (ended, tracker._now(), "2026-01-01T00:00:00"))
    conn.commit()
    turn()
    assert road.did == [] and tracker.WAIT_PC_TAG not in tags(conn, ended) and any("떠 있을 수 있어" in x for x in logs(conn, ended)) and len(told) == 1


def test_그_사이_사람이_띄웠으면_맡긴_것이_없어진다(conn, road, ended):  # noqa: F811
    did = decide(conn, ended)
    shut(road)
    reply(conn, ended, did)
    before(conn, ended)
    opened(road)
    with hand():
        assert press_ok(conn, ended)
    assert tracker.WAIT_PC_TAG not in tags(conn, ended)
    there(far_row(A))
    turn()
    assert road.names() == ["launch"]


def press_ok(conn, iid):
    from test_far_launch import press
    return press(conn, iid).kind == "ok"


def test_띄우는_동안_온_답은_새_세션에_한_번_간다(conn, road, ended):  # noqa: F811
    """회차가 뜬 뒤에 온 답은 뜨며 걷히지 않는다."""
    first, second = decide(conn, ended, "하나"), decide(conn, ended, "둘", answer="")
    shut(road)
    farwait.put(conn, ended, pc="w1", why=WAIT, at="2020-12-01T00:00:00", dids=[first])
    opened(road)
    good = road.say

    def say(name, args):
        if name == "launch":
            c = tracker.connect()
            tracker.answer_decision(c, second, answer="나중", by="user")
            late_at = (datetime.datetime.now() + datetime.timedelta(seconds=2)).isoformat(timespec="seconds")
            assert batch.resume_on_decision(c, ended, by="user", source="answer", dids=[second], at=late_at)[0] in ("parked", "waiting")
            farwait.put(c, ended, pc="w1", why=WAIT, at=late_at, dids=[second])
            c.close()
        return good(name, args)
    road.say = say
    issues._auto_launch(conn, ended, {}, by="answer")
    assert road.names() == ["launch"] and tracker.WAIT_PC_TAG in tags(conn, ended) and list(farwait.read(conn, ended).dids) == [str(second)]
    there(far_row(A))
    turn()
    assert len(texts(road)) == 1 and "둘" in texts(road)[0] and "하나" not in texts(road)[0]


# 모르게 된 띄우기

def lost_launch(conn, road, iid):  # noqa: F811
    did = decide(conn, iid)
    road.say = lambda name, args: None
    assert reply(conn, iid, did)[0] == "parked" and road.names() == ["launch"]
    turn()
    assert road.names() == ["launch"]
    return ask(rows(conn)[-1])


def test_모르던_띄우기가_뜬_것이면_맡긴_것이_또_안_띄운다(conn, road, ended, told):  # noqa: F811
    road.book[lost_launch(conn, road, ended)] = ("done", OUT)
    settle(conn)
    assert bound(conn, ended)[0][0] == A[:8] and tracker.WAIT_PC_TAG not in tags(conn, ended)
    there()
    turn()
    assert road.names() == ["launch"]


def test_안_뜬_것으로_밝혀지면_다음_배치가_한_번_띄운다(conn, road, ended, told):  # noqa: F811
    lost_launch(conn, road, ended)
    settle(conn)
    road.say = lambda name, args: ("done", OUT)
    turn()
    assert road.names() == ["launch"] * 2 and bound(conn, ended)[0][0] == A[:8]


def test_끝내_모르면_사람에게_넘기고_저절로_안_띄운다(conn, road, ended, told):  # noqa: F811
    road.book[lost_launch(conn, road, ended)] = ("started", {})
    ago(conn, rows(conn)[-1]["id"], 3600)
    ago(conn, rows(conn)[-1]["id"], 3600, "created")
    settle(conn)
    assert rows(conn)[-1]["state"] == "failed" and tracker.WAIT_PC_TAG not in tags(conn, ended)
    road.say = lambda name, args: ("done", OUT)
    turn()
    assert road.names() == ["launch"]


# 그 사이 이슈가 바뀐 것

def parked(conn, road, iid):  # noqa: F811
    shut(road)
    assert reply(conn, iid, decide(conn, iid))[0] == "parked"


def test_닫힌_이슈의_맡긴_것은_없어지고_다시_열어도_안_돌아온다(conn, road, ended):  # noqa: F811
    parked(conn, road, ended)
    tracker.update(conn, ended, state="done")
    assert tracker.WAIT_PC_TAG not in tags(conn, ended)
    opened(road)
    turn()
    tracker.update(conn, ended, state="open")
    turn()
    assert road.did == []


def test_보류한_이슈의_맡긴_회차는_PC_가_닿기_전에도_걷힌다(conn, road, ended):  # noqa: F811
    parked(conn, road, ended)
    tracker.update(conn, ended, state="hold")
    turn()
    assert tracker.WAIT_PC_TAG not in tags(conn, ended) and "보류한 이슈라" in logs(conn, ended)[-1]
    tracker.update(conn, ended, state="open")
    opened(road)
    turn()
    assert road.did == []


def test_보류해도_산_세션에_넣을_답은_간다(conn, road, talking):  # noqa: F811
    parked(conn, road, talking)
    tracker.update(conn, talking, state="hold")
    opened(road, far_row(A))
    turn()
    assert len(texts(road)) == 1


def test_담당이_옮겨_가면_띄우지_않고_걷었다고_적는다(conn, road, ended, monkeypatch):  # noqa: F811
    parked(conn, road, ended)
    monkeypatch.setattr(tracker, "is_mine", lambda c, i: False)
    opened(road)
    turn()
    assert tracker.WAIT_PC_TAG not in tags(conn, ended) and "담당이 옮겨 가 맡겨 둔 것을 걷었다(결정 답 1건)" in logs(conn, ended)[-1] and road.did == []


def test_다른_관제소가_맡긴_것은_안_건드린다(conn, road, ended):  # noqa: F811
    tracker.add_issue_tag(conn, ended, tracker.WAIT_PC_TAG)
    opened(road)
    turn()
    assert tracker.WAIT_PC_TAG in tags(conn, ended) and road.did == []


def test_등록에서_지운_PC_면_안_맡기고_까닭이_남는다(conn, road, told):  # noqa: F811
    iid = gone(conn, new(conn, C, "w1"))
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    st, line = reply(conn, iid, decide(conn, iid))
    assert st == "skipped" and GONE in line and tracker.WAIT_PC_TAG not in tags(conn, iid) and tracker.WAIT_DECISION_TAG in tags(conn, iid)
    live = gone(conn, new(conn, A, "w1"))
    there(far_row(A), age=700)
    st, line = reply(conn, live, decide(conn, live))
    assert st == "undelivered" and "등록돼 있지 않다" in line and tracker.WAIT_PC_TAG not in tags(conn, live)


def test_맡긴_동안_PC_를_지우면_까닭과_함께_사람에게_넘긴다(conn, road, ended, told):  # noqa: F811
    parked(conn, road, ended)
    there(age=700)
    pcs.delete(conn, "w1")
    turn()
    turn()
    assert tracker.WAIT_PC_TAG not in tags(conn, ended) and GONE in logs(conn, ended)[-1] and len(told) == 1 and told[0][1] == GONE


# ── 회차 ────────────────────────────────────────────────────────────────────

def test_이어달리기가_막히면_맡기고_부른_세션을_빼고_띄운다(conn, road):  # noqa: F811
    signed(conn, "w1")
    iid = new(conn, A, "w1", model="opus", effort="high")
    there(far_row(A))
    shut(road)
    line = issues._continue_round(conn, iid, A[:8])
    assert line.startswith("미발사 — ") and line.endswith(issues.PC_PARK_TAIL) and farwait.read(conn, iid).round["caller"] == A[:8]
    road.say = lambda name, args: ("done", {**OUT, "id8": B[:8], "out": f"backgrounded · {B[:8]} · 이름"})
    opened(road, far_row(A))
    assert turn()[0] == 1 and road.names() == ["launch"] and bound(conn, iid)[0][0] == B[:8]
    assert [x["old_bg"] for x in tracker.leases_open(conn, iid)] == [A[:8]] and tracker.WAIT_PC_TAG not in tags(conn, iid)


def test_후속의_바로_발사와_다음_판이_막히면_맡긴다(conn, road):  # noqa: F811
    """둘 다 새 이슈라 앞서 다리로 보내고 끝을 모르는 띄우기가 막는다."""
    iid = new(conn)
    there()
    signed(conn, "w1")
    assert cut_to(conn, road, iid)
    tail = issues._park_pc(conn, iid, launchgate.held_why(auto(conn, iid)), {"model": "opus"}, why="다음 판 이어발사", kind=issues.ROUND_NEXT)
    got = farwait.read(conn, iid)
    assert tail == issues.PC_PARK_TAIL and got.pc == "w1" and got.round["kind"] == issues.ROUND_NEXT and got.round["last"] == {"model": "opus"}


def cut_to(conn, road, iid):  # noqa: F811
    from test_far_launch import press
    road.say = lambda name, args: None
    return press(conn, iid, pc="w1").maybe


import launchgate  # noqa: E402


def test_선행이_풀린_대기자는_PC_가_돌아오면_한_번_뜬다(conn, road, local):  # noqa: F811
    signed(conn, "w1")
    first, waiter = new(conn), new(conn, C, "w1", model="opus")
    tracker.add_issue_tag(conn, waiter, "wait:merge")
    tracker.add_dep(conn, waiter, first)
    there()
    shut(road)
    issues.handle_set(first, {"set": ["state"], "state": ["done"]})
    assert {tracker.WAIT_PC_TAG, "wait:merge"} <= set(tags(conn, waiter)) and WAIT in "".join(logs(conn, waiter))
    opened(road)
    assert turn()[0] == 1 and road.names() == ["launch"] and local == []
    assert not {tracker.WAIT_PC_TAG, "wait:merge"} & set(tags(conn, waiter))


def test_회차와_답을_함께_맡겼으면_회차_하나다(conn, road, ended):  # noqa: F811
    parked(conn, road, ended)
    issues._continue_round(conn, ended, C[:8])
    before(conn, ended)
    opened(road)
    assert turn()[0] == 1 and road.names() == ["launch"]
    there(far_row(A))
    turn()
    assert road.names() == ["launch"]


def test_예약을_취소하면_맡긴_회차가_걷히고_넣을_답은_남는다(conn, road, talking):  # noqa: F811
    import resvact
    parked(conn, road, talking)
    issues._continue_round(conn, talking, A[:8])
    code, said = resvact.cancel(conn, talking, was="")
    assert code == 200, said
    got = farwait.read(conn, talking)
    assert got.round is None and got.dids and tracker.WAIT_PC_TAG in tags(conn, talking)


# ── 알림 ────────────────────────────────────────────────────────────────────

def test_끊긴_동안_알림은_PC_마다_하나이고_돌아왔다_다시_끊기면_새로_온다(conn, road, talking, ended, told):  # noqa: F811
    there(far_row(A))
    parked(conn, road, talking)
    parked(conn, road, ended)
    assert told == []                                       # 배포 뒤 몇 초의 끊김에는 안 울린다
    for _n in range(3):
        turn()
    assert len(told) == 1 and told[0][0] == f"{WAIT} — 이슈 2건" and f"#{talking}" in told[0][1] and f"#{ended}" in told[0][1]
    more = new(conn, B, "w1")
    there(far_row(A), far_row(B))
    parked(conn, road, more)
    turn()
    assert len(told) == 1
    for iid in (talking, ended, more):                      # 돌아온 것을 볼 맡긴 이슈가 없어도 잊는다
        tracker.update(conn, iid, state="done")
    opened(road)
    turn()
    again = new(conn, A, "w1")
    there(far_row(A))
    parked(conn, road, again)
    turn()
    turn()
    assert len(told) == 2 and f"#{again}" in told[1][1]


def test_두_배치가_함께_알려도_하나다(conn, road, talking, told):  # noqa: F811
    parked(conn, road, talking)
    row = dict(tracker.get(conn, talking))
    batch._pc_tell(conn, {"w1": [row]}, "")
    batch._pc_tell(conn, {"w1": [row]}, "")
    assert len(told) == 1


# ── 다른 PC 가 없을 때 ───────────────────────────────────────────────────────

def test_다른_PC_가_없으면_배치_차례의_SQL_이_하나다(conn, monkeypatch):  # noqa: F811
    iid = new(conn, C)
    did = decide(conn, iid)
    assert reply(conn, iid, did) == ("", "")
    said, real = [], tracker.connect

    def connect(*a, **k):
        c = real(*a, **k)
        c.set_trace_callback(said.append)
        return c
    monkeypatch.setattr(tracker, "connect", connect)
    monkeypatch.setattr(sessguard, "has_far", lambda: pytest.fail("거울을 봤다"))
    monkeypatch.setattr(sessguard, "registry_rows", lambda: pytest.fail("등록부를 읽었다"))
    assert turn() == (0, "")
    asked = [q for q in said if "issue_live" in q and "wait:" in q]
    base = []
    c = real()
    c.set_trace_callback(base.append)
    tracker.mine_clause(c, "issue_live.id")
    c.close()
    assert len(asked) == 1 and len([q for q in said if "FROM issue_live" in q or "JOIN issue_live" in q]) == 1
    assert not [q for q in said if "session_event" in q or "FROM setting" in q and "issue_live" not in q and q not in base], said


def test_맡긴_것이_없으면_한_건_답의_번호를_따로_안_묻는다(conn):  # noqa: F811
    """번호는 맡겨 둔 같은 답을 걷는 데만 쓴다 — `wait:pc` 표식이 없으면 걷을 것이 없다."""
    iid = new(conn, C)
    decide(conn, iid)

    def asked():
        said = []
        conn.set_trace_callback(said.append)
        batch.resume_on_decision(conn, iid, by="user", source="answer")
        conn.set_trace_callback(None)
        return sum(q.startswith("SELECT id FROM issue_decision") and "answered_at DESC" in q for q in said)
    assert asked() == 0
    tracker.add_issue_tag(conn, iid, tracker.WAIT_PC_TAG)
    assert asked() == 1


# ── 산 세션에 넣기 ───────────────────────────────────────────────────────────

def doing(conn, iid):
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (iid,))
    conn.commit()


def test_날짜와_착지_깨우기는_닿는_PC_의_산_세션에_글을_넣는다(conn, road, talking):  # noqa: F811
    doing(conn, talking)
    out, line = batch._wake_same_issue(conn, talking, "이어라", why="x", by="own")
    assert out == "delivered" and A[:8] in line and texts(road) == ["이어라"]


def test_보내는_순간_닫힌_깨우기는_미루고_5분_뒤_한_번_간다(conn, road, talking, told):  # noqa: F811
    doing(conn, talking)
    tracker.add_issue_tag(conn, talking, "wait:merge")
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=talking, detail="")
    good, road.say = road.say, lambda *a: ("refused", {"code": "away", "reason": "x"})
    assert batch._resume_self(conn, talking, "a" * 40, "b", 0, "")[0] == batch.SELF_RESUME_HELD and "wait:merge" in tags(conn, talking)
    assert batch.retry_missed_wakes(conn)["waiting"] == 1
    road.say = good
    assert batch.retry_missed_wakes(conn)["delivered"] == 1
    n = len(texts(road))
    assert sum(batch.retry_missed_wakes(conn).values()) == 0 and len(texts(road)) == n and told == []


def test_머지_대기자의_산_세션도_닿으면_받고_모르면_다시_안_넣는다(conn, road, talking, told):  # noqa: F811
    assert batch._wake_waiter_live(conn, talking, "깨라")[0] == "delivered"
    shut(road)
    how, why, _c = batch._wake_waiter_live(conn, talking, "깨라")
    assert how == "far" and WAIT in why
    road.tell()
    road.say = lambda *a: None
    assert batch._wake_waiter_live(conn, talking, "깨라")[0] == "held" and len(texts(road)) == 2


# ── 화면의 말 ────────────────────────────────────────────────────────────────

def test_기다리는_말은_한_가지다(conn, road, ended):  # noqa: F811
    import chain_state
    import flow
    import next_view
    import sessionlist
    parked(conn, road, ended)
    tag = tracker.WAIT_PC_TAG
    assert chain_state.WAIT_WORD[tag] == sessionlist._WAIT_WORD[tag] == flow._TAG_WORD[tag] == "다른 PC 대기"
    assert tag in next_view.RESUME_WAITS and tag in issues.WAIT_TAGS and tag in tracker.WAIT_TAGS_DROPPED_ON_DONE
    k = chain_state.kind_of(conn, dict(tracker.get(conn, ended)), live=set())
    assert k["kind"] == "wait" and k["word"] == "다른 PC 대기"


# ── 빼 둔 PC 의 산 세션(이슈 #20676) ──────────────────────────────────────────

def aside(conn):  # noqa: F811
    """w1 을 다시 켤 때까지 빼 둔다. 빼 두기는 저장소를 고르는 이슈에만 듣는다."""
    conn.execute("UPDATE issue SET tags=CASE WHEN tags='' THEN 'repo:aa' ELSE tags || ',repo:aa' END")
    conn.commit()
    pcs.set_off(conn, "w1", pcs.OFF_UNTIL_ON, "나", 1_800_000_000.0)


@pytest.mark.parametrize("round_", [False, True])
def test_맡긴_답은_빼_둔_PC_의_산_세션에도_넣고_회차는_기다린다(conn, road, talking, round_):  # noqa: F811
    did = decide(conn, talking)
    shut(road)
    assert reply(conn, talking, did)[0] == "parked"
    if round_:
        farwait.put(conn, talking, pc="w1", why=WAIT, at=tracker._now(), round={"why": "이어발사", "by": "event"})
    aside(conn)
    opened(road, far_row(A))
    turn()
    assert len(texts(road)) == 1 and "launch" not in road.names()
    held = farwait.read(conn, talking)
    if round_:
        assert held.round and not held.dids and tracker.WAIT_PC_TAG in tags(conn, talking)
    else:
        assert held is None and tracker.WAIT_PC_TAG not in tags(conn, talking)
    turn()
    assert len(texts(road)) == 1 and "launch" not in road.names()


def test_빼_둔_PC_의_끝난_대화에_온_맡긴_답은_풀_때까지_기다린다(conn, road, ended):  # noqa: F811
    parked(conn, road, ended)
    aside(conn)
    opened(road)
    turn()
    assert road.names() == [] and farwait.read(conn, ended).dids
    pcs.set_off(conn, "w1", 0, "나", 1_800_000_000.0)
    turn()
    assert road.names() == ["launch"] and farwait.read(conn, ended) is None


@pytest.mark.parametrize("alive", [True, False])
def test_빼_둔_PC_로_미룬_제_착지_깨우기는_산_세션이_있으면_넣는다(conn, road, talking, alive):  # noqa: F811
    doing(conn, talking)
    tracker.add_issue_tag(conn, talking, "wait:merge")
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=talking, detail="")
    shut(road)
    batch._resume_self(conn, talking, "a" * 40, "b", 0, "")
    aside(conn)
    opened(road, *([far_row(A)] if alive else []))
    got = batch.retry_missed_wakes(conn)
    if alive:
        assert got["delivered"] == 1 and len(texts(road)) == 1
    else:
        assert got["waiting"] == 1 and road.names() == []


@pytest.mark.parametrize("held", [False, True])
def test_빼_둔_PC_의_세션을_일부러_안_깨운다고_안_적는다(conn, road, talking, held):  # noqa: F811
    aside(conn)
    if held:
        conn.execute("UPDATE issue SET state='hold' WHERE id=?", (talking,))
        conn.commit()
    assert limitcase.marked_of(conn, bg=A[:8], iid=talking) is held


@pytest.mark.parametrize("held", [False, True])
def test_빼_둔_PC_여도_기계를_기다리는_표시는_남는다(conn, road, talking, held):  # noqa: F811
    doing(conn, talking)
    tracker.add_issue_tag(conn, talking, "wait:push")
    aside(conn)
    if held:
        conn.execute("UPDATE issue SET state='hold' WHERE id=?", (talking,))
        conn.commit()
    assert machinewait.of(conn, tracker.get(conn, talking)) == (None if held else machinewait.Wait("push", ()))


import limitcase  # noqa: E402
import machinewait  # noqa: E402


@pytest.fixture
def waiting(conn, road):  # noqa: F811
    """w1 에서 도는 세션이 결정을 기다리고, 끝났으면 다음 회차가 뜰 이슈."""
    signed(conn, "w1")
    iid = new(conn, A, "w1", model="opus", effort="high")
    there(far_row(A))
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    return iid


def balks(road):
    """w1 은 닿는데 그 세션이 글을 안 받는다."""
    good = road.say
    road.say = lambda name, args: ("refused", {"code": "busy", "reason": "받지 않는다"}) if name == "chat" else good(name, args)
    return good


def test_빼_둔_PC_의_산_세션이_거절한_답은_차례마다_다시_안_보낸다(conn, road, waiting):  # noqa: F811
    did = decide(conn, waiting)
    shut(road)
    assert reply(conn, waiting, did)[0] == "parked"
    aside(conn)
    opened(road, far_row(A))
    good = balks(road)
    turn()
    seen = logs(conn, waiting)
    assert len(texts(road)) == 1 and farwait.read(conn, waiting).dids and tracker.WAIT_DECISION_TAG in tags(conn, waiting)
    turn()
    turn()
    assert len(texts(road)) == 1 and logs(conn, waiting) == seen and "launch" not in road.names()
    more = decide(conn, waiting, "또 무엇")             # 새로 온 답은 한 번 보낸다
    assert reply(conn, waiting, more)[0] == "parked" and len(texts(road)) == 2
    turn()
    assert len(texts(road)) == 2 and set(farwait.read(conn, waiting).dids) == {str(did), str(more)}
    road.say = good
    pcs.set_off(conn, "w1", 0, "나", 1_800_000_000.0)      # 다시 쓰면 간다
    turn()
    assert len(texts(road)) == 3 and f"{waiting}.1 " in texts(road)[2] and farwait.read(conn, waiting) is None


def test_거절_뒤에_PC_가_끊겼다_돌아와도_한_번만_보냈다(conn, road, waiting):  # noqa: F811
    """끊겨서 못 보낸 것은 거절이 아니다 — 돌아오면 보낸다."""
    did = decide(conn, waiting)
    shut(road)
    assert reply(conn, waiting, did)[0] == "parked"
    aside(conn)
    turn()
    assert texts(road) == []
    opened(road, far_row(A))
    turn()
    assert len(texts(road)) == 1 and farwait.read(conn, waiting) is None
