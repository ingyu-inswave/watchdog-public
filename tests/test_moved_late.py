"""옮겨 간 대화의 새 회차가 서는 틈과, 늦은 이어달리기로 붙은 세션에 옮긴 이슈를 알리기(이슈 #20676 판 7, 7b-B 재확인)."""
import json
import os
import sqlite3
import threading
import time
import urllib.parse

import pytest

import batch
import chatsched
import dispatch
import farwait
import issues
import mirror
import movedrow
import pcmove
import peersock
import quarantine
import sessguard
import sessionchat
import tracker
import work
from test_moved_chat import idle_chat, jobs, now, press, texts  # noqa: F401 — 픽스처
from test_moved_fixed import D
from test_moved_writes import web  # noqa: F401 — 픽스처
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, told, two, wd  # noqa: F401 — 픽스처
from test_pcmove_facts import worker_known  # noqa: F401 — 픽스처(autouse)
from test_pcmove_fixed import die, scene  # noqa: F401 — 픽스처
from test_pcmove_go import lab, leaving  # noqa: F401 — 픽스처
from test_pcmove_mark import NOW, cut, lost  # noqa: F401 — 픽스처


def move_chat(conn, iid, monkeypatch, to=""):  # noqa: F811
    """진짜 띄우기 앞까지 — w1 에서 쉬던 대화가 `to`(빈 글이면 관제소 PC)로 옮겨 갔다."""
    conn.execute("UPDATE issue SET kind=? WHERE id=?", (tracker.CHAT_KIND, iid))
    conn.commit()
    leaving(conn, "")
    die(monkeypatch, "w1", far_row(A, status="idle"))
    pcmove.mark(conn, iid, "w1", to, tracker._now())


def raised():
    for _ in range(2):
        for t in [t for t in threading.enumerate() if t.name.startswith("raise-")]:
            t.join(20)


def poll(conn, iid, **more):  # noqa: F811
    return [sessionchat.run_after({**p, **more}, post=None)[1] for p in jobs(conn, iid)]


def states(conn, iid):  # noqa: F811
    return [t[1] for t in texts(conn, iid)]


# ── N1. 뜬 뒤 회차 행이 서기 앞 ───────────────────────────────────────────────


@pytest.fixture
def hub(monkeypatch):
    """관제소 PC 의 진짜 발사 길. 뜬 세션은 등록부에 산 채로 선다(대화의 이름에는 번호가 없다)."""
    class Hub:
        runs, inside, slow = [], threading.Event(), 0.6
    h, real = Hub(), sessguard.registry_rows
    h.runs = []

    def rows(*a, **k):
        return real(*a, **k) + [{"sid": b + A[8:], "bg": b, "pid": 1, "proc_start": "x", "status": "busy", "status_at": 0, "started_at": 0, "waiting_for": "",
                                 "sock": "", "cwd": "/x", "name": "대화 이름", "kind": "bg", "spare": False} for b in h.runs]

    def run(prompt, *a, **k):
        h.prompt = prompt
        h.runs.append(chr(99 + len(h.runs)) * 8)
        return "n", 0, f"backgrounded · {h.runs[-1]} · 이름"

    def sid(bg):
        h.inside.set()
        time.sleep(h.slow)
        return ""
    monkeypatch.setattr(sessguard, "registry_rows", rows)
    monkeypatch.setattr(dispatch, "run_claude", run)
    monkeypatch.setattr(issues, "_resolve_sid", sid)
    return h


@pytest.mark.parametrize("n", [1, 2])
def test_행이_서기_앞에_글을_다시_봐도_하나만_뜬다(scene, conn, lost, two, hub, monkeypatch, n):  # noqa: F811
    move_chat(conn, lost, monkeypatch)
    for i in range(n):
        press(conn, lost, f"글 {i}")
    sessionchat.run_after(jobs(conn, lost)[0], post=None)
    assert hub.inside.wait(10) and movedrow.waits(tracker.sessions_for(conn, lost)), "떴는데 행이 아직이다"
    assert poll(conn, lost) == ["held"] * n
    raised()
    assert len(hub.runs) == 1 and states(conn, lost) == ["after"] * n
    assert farwait.read(conn, lost) is None and tracker.WAIT_PC_TAG not in tracker.get(conn, lost)["tags"], "행이 서면 맡긴 것은 걷힌다"


def test_행을_못_적어도_맡긴_회차가_또_뜨지_않는다(scene, conn, lost, two, hub, now, monkeypatch):  # noqa: F811
    move_chat(conn, lost, monkeypatch)
    hub.slow = 0
    press(conn, lost)
    monkeypatch.setattr(tracker, "add_session", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    poll(conn, lost)
    assert len(hub.runs) == 1 and farwait.read(conn, lost) is None
    batch.resume_on_pc_first()
    assert len(hub.runs) == 1


def test_떴는지_모르던_것을_정산하는_틈에도_또_안_맡긴다(scene, conn, lost, two, monkeypatch):  # noqa: F811
    move_chat(conn, lost, monkeypatch, "w2")
    raises = []
    monkeypatch.setattr(sessionchat, "_raise_now", raises.append)
    press(conn, lost)
    press(conn, lost, "둘째")
    assert poll(conn, lost) == ["held", "held"] and raises == [lost]
    said = []
    monkeypatch.setattr(issues, "_resolve_sid", lambda bg: (said.append(poll(conn, lost)), "")[1])
    r = {"id": 1, "issue_id": lost, "kind": "launch", "created": tracker._now(), "payload": {"tie": {"by": "event"}, "display": "이름"}}
    issues.bind_settled(conn, r, {"id8": B[:8], "rc": 0, "pc": "w2", "via": "x", "out": ""})
    assert said == [["held", "held"]] and raises == [lost] and states(conn, lost) == ["after"] * 2
    assert farwait.read(conn, lost) is None and tracker.sessions_for(conn, lost)[0]["bg_id"] == B[:8]


def test_계정_여유를_기다리던_회차가_뜨는_동안에도_또_안_맡긴다(scene, conn, lost, two, monkeypatch):  # noqa: F811
    move_chat(conn, lost, monkeypatch)
    raises = []
    monkeypatch.setattr(sessionchat, "_raise_now", raises.append)
    press(conn, lost)
    tracker.add_issue_tag(conn, lost, tracker.WAIT_ACCT_TAG)
    assert poll(conn, lost) == ["held"] and batch._acct_claim(conn, lost), "표식을 떼고 띄우는 중이다"
    assert poll(conn, lost) == ["held"] and raises == [] and farwait.read(conn, lost) is None
    batch._acct_unclaim(conn, [lost])
    assert poll(conn, lost) == ["held"] and raises == [lost], "그 차례가 끝나고도 회차가 없으면 글이 맡긴다"


@pytest.mark.parametrize("state, ago, waits", [("started", 0, True), ("done", 0, True), ("done", 600, False), ("failed", 0, False), ("started", 600, False)])
def test_사람이_띄우는_중이면_글은_기다리기만_한다(scene, conn, lost, two, monkeypatch, state, ago, waits):  # noqa: F811
    move_chat(conn, lost, monkeypatch)
    raises = []
    monkeypatch.setattr(sessionchat, "_raise_now", raises.append)
    press(conn, lost)
    wid = work.enqueue(conn, "launch", {}, executor_id=work.LOCAL_EXECUTOR, issue_id=lost)
    conn.execute("UPDATE work SET state=?, updated=?, lease_until=? WHERE id=?", (state, work._now(-ago), work._now(60 - ago), wid))
    conn.commit()
    assert poll(conn, lost) == ["held"] and raises == ([] if waits else [lost])


# ── N2. 글을 기다리며 뜬 회차의 발사문, 기다리는 글이 없어진 회차 ──────────────


WAITING = "사람이 새로 보낸 글은 이 턴이 끝나면 따로 온다"


def deliver(conn, iid, text="예약 글"):  # noqa: F811
    cid = tracker.add_session_chat(conn, iid, A, "m1", "socket", text, "", state="sched", due=tracker._now())
    row = tracker.session_chat_row(conn, iid, cid)
    d = chatsched.Deps({}, "", lambda: [], [], None, lambda s: None, None, lambda s: False, None, None, None)
    return chatsched.deliver(conn, iid, row, A, d, now=time.time())


def test_예약한_글로_뜬_회차도_그_글을_기다린다(scene, conn, lost, two, hub, now, monkeypatch):  # noqa: F811
    move_chat(conn, lost, monkeypatch)
    hub.slow = 0
    assert deliver(conn, lost)[1].get("wait")
    assert len(hub.runs) == 1 and WAITING in hub.prompt and "하던 일을 이어서" not in hub.prompt


def test_턴이_돌던_대화는_글이_와_있어도_하던_일을_잇는다(scene, conn, lost, two, hub, monkeypatch):  # noqa: F811
    conn.execute("UPDATE issue SET kind=? WHERE id=?", (tracker.CHAT_KIND, lost))
    conn.commit()
    leaving(conn, "")
    die(monkeypatch, "w1", far_row(A, status="busy"))
    pcmove.mark(conn, lost, "w1", "", tracker._now())
    farwait.moved(conn, lost, "w1", "", "옮겼다", tracker._now(), pcmove._round_of(conn, lost, "w1 에서 옮겨 온 이슈의 다음 회차"))
    conn.commit()
    hub.slow = 0
    press(conn, lost)
    batch.resume_on_pc_first()
    assert len(hub.runs) == 1 and "하던 일을 이어서" in hub.prompt and WAITING not in hub.prompt


@pytest.mark.parametrize("how", ["canceled", "failed"])
def test_기다리던_글이_없어지면_맡긴_회차도_걷힌다(lab, conn, lost, now, how):  # noqa: F811
    idle_chat(lab, conn, lost)
    lab.full = {"w2"}
    press(conn, lost)
    poll(conn, lost)
    conn.execute("UPDATE issue_session_chat SET state=?", (how,))
    conn.commit()
    lab.full = set()
    batch.resume_on_pc_first()
    assert lab.launched == [] and farwait.read(conn, lost) is None and tracker.WAIT_PC_TAG not in tracker.get(conn, lost)["tags"]
    press(conn, lost, "다시")
    poll(conn, lost)
    assert lab.launched == [(lost, "w2")], "새 글은 다시 띄운다"


def test_계정_여유를_기다리던_회차도_글이_없어지면_안_뜬다(lab, conn, lost, now, monkeypatch):  # noqa: F811
    idle_chat(lab, conn, lost)
    plan = pcmove._round_of(conn, lost, movedrow.CAME_WHY)
    issues._park_acct(conn, lost, "계정 여유가 없다", plan)
    monkeypatch.setattr(batch.launchgate, "room_state", lambda *a, **k: type("S", (), {"state": "free"}))
    batch.resume_on_acct(pc=False)
    assert lab.launched == [] and not batch._acct_parked(tracker.get(conn, lost))
    issues._park_acct(conn, lost, "계정 여유가 없다", plan)
    press(conn, lost)
    batch.resume_on_acct(pc=False)
    assert lab.launched == [(lost, "w2")]


# ── N3·N4 ────────────────────────────────────────────────────────────────────


def test_새_회차가_아직_산_목록에_없어도_뒤의_글을_들고_있는다(lab, conn, lost, now):  # noqa: F811
    idle_chat(lab, conn, lost)
    press(conn, lost)
    poll(conn, lost)
    assert lab.launched == [(lost, "w2")] and movedrow.heir(tracker.sessions_for(conn, lost))
    code, said = press(conn, lost, "더")
    assert (code, said.get("state")) == (200, "after") and poll(conn, lost) == ["held"] * 2
    assert states(conn, lost) == ["after"] * 2 and lab.launched == [(lost, "w2")]


def test_닫은_대화는_닫혔다고_말한다(lab, conn, lost, now):  # noqa: F811
    idle_chat(lab, conn, lost)
    tracker.update(conn, lost, state="done")
    press(conn, lost)
    assert poll(conn, lost) == ["done"]
    r = conn.execute("SELECT state, reason FROM issue_session_chat").fetchone()
    assert tuple(r) == ("failed", sessionchat.RAISE_CLOSED) and lab.launched == [] and farwait.read(conn, lost) is None
    tracker.update(conn, lost, state="open")
    press(conn, lost, "다시")
    poll(conn, lost)
    assert lab.launched == [(lost, "w2")], "다시 열고 보내면 뜬다"


# ── 옮긴 이슈의 일을 아는 새 세대에 알린다(Ruling 30) ─────────────────────────


E = "e" * 8 + A[8:]


@pytest.fixture
def two_issues(conn, lost, web, monkeypatch):  # noqa: F811
    """A 가 두 이슈를 맡았고 끊긴 사이 이어달렸다. `lost` 만 w2 로 옮겼고 w1 이 돌아왔다."""
    class S:
        kept, posted, answer = new(conn, A, pc="w1"), [], None

        def relay(self, old=A, to=D, iid=None):
            form = urllib.parse.urlencode({"old_id8": old[:8], "old_sid": old, "new_id8": to[:8]}).encode()
            return web(f"/api/issues/{iid or self.kept}/relay", old[:8], body=form)

        def says(self):
            return [x["text"] for x in tracker.logs(conn, self.kept) if movedrow.TOLD_HEAD in x["text"]]
    s = S()
    s.posted = []
    conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
    conn.execute("UPDATE issue_session SET attached_at='2026-12-01T10:00:00', origin='attach' WHERE issue_id=?", (lost,))
    conn.commit()
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    os.unlink(quarantine.path("w1"))
    monkeypatch.setattr(sessguard, "_away_why", sessguard.lost_why)      # 다리가 다시 이어졌다

    def post(live, text):
        s.posted.append((live["bg"], text))
        if isinstance(s.answer, Exception):
            raise s.answer
        return s.answer
    monkeypatch.setattr(batch, "_post_live", post)
    monkeypatch.setattr(batch, "_held_notify", lambda c, iid, line: s.posted.append(("사람", line)))
    return s


def test_붙은_새_세대에_한_번만_알린다(two_issues, conn, lost):  # noqa: F811
    alive("w1", far_row(D))
    assert two_issues.relay()[0] == 200
    batch.tell_heirs(conn)
    ((bg, text),) = two_issues.posted
    assert bg == D[:8] and f"#{lost}" in text and "w2" in text and f"#{two_issues.kept}" in text
    assert two_issues.relay()[0] == 200, "같은 기록이 또 왔다"
    batch.tell_heirs(conn)
    alive("w1", far_row(E))
    assert two_issues.relay(D, E)[0] == 200, "그 세대가 또 이어달렸다"
    batch.tell_heirs(conn)
    assert len(two_issues.posted) == 1 and len(two_issues.says()) == 1 and D[:8] in two_issues.says()[0]


def test_아직_안_보이면_기다렸다_알린다(two_issues, conn, lost):  # noqa: F811
    cut("w1")
    two_issues.relay()
    batch.tell_heirs(conn)
    alive("w1")
    batch.tell_heirs(conn)
    assert two_issues.posted == [], "산 목록에 아직 없다"
    alive("w1", far_row(D))
    batch.resume_on_pc_first()
    batch.resume_on_pc_first()
    assert [b for b, _t in two_issues.posted] == [D[:8]]


def test_알리기_앞에_또_이어달렸으면_새것에_알린다(two_issues, conn, lost):  # noqa: F811
    cut("w1")
    two_issues.relay()
    two_issues.relay(D, E)
    alive("w1", far_row(E))
    batch.tell_heirs(conn)
    assert [b for b, _t in two_issues.posted] == [E[:8]]


def test_못_들어갔으면_다시_모르면_사람에게(two_issues, conn, lost):  # noqa: F811
    alive("w1", far_row(D))
    two_issues.answer = peersock.PeerError("refused: 막혔다")
    two_issues.relay()
    batch.tell_heirs(conn)
    two_issues.posted.clear()
    two_issues.answer = batch.UNSURE
    batch.tell_heirs(conn)
    batch.tell_heirs(conn)
    assert [b for b, _t in two_issues.posted] == [D[:8], "사람"] and batch.UNSURE_NOTE in two_issues.says()[0]


def test_넣다가_끊겼으면_다시_안_넣고_사람에게(two_issues, conn, lost, monkeypatch):  # noqa: F811
    cut("w1")
    two_issues.relay()
    alive("w1", far_row(D))
    monkeypatch.setattr(batch, "_post_live", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        batch.tell_heirs(conn)
    monkeypatch.setattr(batch, "_post_live", lambda live, text: two_issues.posted.append(("또", text)))
    batch.tell_heirs(conn)
    assert two_issues.posted == [], "방금 집은 것은 도는 중일 수 있다"
    monkeypatch.setattr(movedrow, "TELL_SEC", -1)
    batch.tell_heirs(conn)
    assert [b for b, _t in two_issues.posted] == ["사람"] and batch.UNSURE_NOTE in two_issues.says()[0]


def test_끝난_이슈와_꺼진_세션에는_안_알린다(two_issues, conn, lost, monkeypatch):  # noqa: F811
    alive("w1", far_row(D))
    tracker.update(conn, lost, state="done")
    two_issues.relay()
    batch.tell_heirs(conn)
    assert two_issues.posted == [] and not tracker.setting_get(conn, movedrow.TELL_KEY)
    tracker.update(conn, lost, state="open")
    alive("w1")
    two_issues.relay(A, E)
    monkeypatch.setattr(movedrow, "GONE_SEC", -1)
    batch.tell_heirs(conn)
    assert two_issues.posted == [] and not tracker.setting_get(conn, movedrow.TELL_KEY), "PC 는 닿는데 세션이 없다"


def test_안_옮긴_이어달리기는_아무것도_안_적는다(conn, lost, web, monkeypatch):  # noqa: F811
    form = urllib.parse.urlencode({"old_id8": A[:8], "old_sid": A, "new_id8": D[:8]}).encode()
    monkeypatch.setattr(batch, "tell_heirs", lambda c: pytest.fail("옮긴 것이 없다"))
    assert web(f"/api/issues/{lost}/relay", A[:8], body=form)[0] == 200 and not movedrow.owed(conn)


# ── M3 ───────────────────────────────────────────────────────────────────────


def test_옮긴_뒤_다시_켠_세션이_막으면_끄라고_말한다(conn, lost, monkeypatch):  # noqa: F811
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    os.unlink(quarantine.path("w1"))
    monkeypatch.setattr(sessguard, "_away_why", sessguard.lost_why)
    alive("w1", far_row(A))
    v = sessguard.check_start(conn, lost, there=None)
    assert not v.ok and A[:8] in v.reason and "옮긴 뒤 다시 켠 세션" in v.reason and "w1 에서 꺼라" in v.reason and "에서 이어라" not in v.reason
    alive("w1")
    assert "다시 켠" not in sessguard.check_start(conn, lost, there=None).reason


def test_시킬_수_없는_PC_에서_다시_켠_세션은_꺼질_때까지_기다린다(conn, lost, monkeypatch):  # noqa: F811
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    os.unlink(quarantine.path("w1"))
    monkeypatch.setattr(sessguard, "_away_why", lambda pc: "w1" + sessguard._CLOSED if pc == "w1" else "")
    alive("w1", far_row(A))
    why = sessguard.check_start(conn, lost, there=None).reason
    assert "w1 에서 꺼라" in why and sessguard.is_far_why(why) and sessguard.waits(why)
