"""세션 행을 세거나 보이는 자리는 다른 PC 로 옮겨 간 회차를 끊긴 것으로도 도는 것으로도 안 읽는다(이슈 #20676 판 7)."""
import datetime
import types

import pytest

import autorepair
import batch
import chain_state
import codesend
import coord
import limitcase
import limitwake
import movedrow
import pcmove
import plainchat
import plainlist
import resvact
import secretary
import sessguard
import sessionchat
import sessionlist
import tempsec
import tracker
import workledger
from test_moved_readers import heir
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, two, wd  # noqa: F401 — 픽스처
from test_pcmove_mark import NOW, cut, link, lost  # noqa: F401 — 픽스처

AT = datetime.datetime(2026, 12, 2, 12)


@pytest.fixture
def jobs(monkeypatch):
    """끝난 세션의 잡은 일하던 채 사라진 꼴이다."""
    monkeypatch.setattr(sessionlist, "job_state", lambda bg: {"state": "working"})
    monkeypatch.setattr(sessionlist, "timeline_last", lambda bg: ("", ""))


def moved(conn, iid, to="w2"):
    pcmove.mark(conn, iid, "w1", to, NOW)


def test_끊김으로_알리는_것은_닿는_PC_의_안_옮긴_회차뿐이다(conn, lost, jobs):  # noqa: F811
    b3 = lambda: chain_state._b3(conn, tracker.get(conn, lost), set(), AT)  # noqa: E731
    assert b3() is None, "닿지 않는 PC 의 회차는 도는지 모른다"
    alive("w1")
    assert b3()["code"] == "B3"
    moved(conn, lost)
    assert b3() is None
    heir(conn, lost)
    conn.execute("UPDATE issue_session SET created='2026-12-02T09:00:00' WHERE bg_id=?", (B[:8],))
    assert b3()["bg"] == B[:8], "새 회차가 끊긴 것은 끊긴 것이다"


def test_떠난_PC_의_인계문은_안_읽고_옮겨_간_PC_의_것을_읽는다(conn, lost, monkeypatch):  # noqa: F811
    trees = {f"{pc}:/w/i{lost}": types.SimpleNamespace(pc=pc, path=f"/w/i{lost}", key=f"{pc}:/w/i{lost}", slug=pc) for pc in ("w1", "w2")}
    down = {"w2": "w2 가 닿지 않는다"}
    monkeypatch.setattr(workledger, "far_trees", lambda: types.SimpleNamespace(trees=trees, lost=down))
    monkeypatch.setattr(workledger, "ledger_of", lambda wt, wait: ({"handoff": f"{wt.pc} 의 글", "bad": ()}, "", ""))
    text = lambda **kw: chain_state.far_handoff(lost, **kw)[1]  # noqa: E731
    assert text() == "w1 의 글"
    moved(conn, lost)
    assert text() == "w2 의 글" and text(pc="w1") == "w1 의 글"
    del trees[f"w2:/w/i{lost}"]
    assert chain_state.far_handoff(lost) == ("", "", down["w2"]), "옮겨 간 PC 의 목록을 모르면 「없다」가 아니다"
    heir(conn, lost)
    cut("w2")
    link("w2")
    pcmove.mark(conn, lost, "w2", "w1", "2026-12-27T12:00:00")
    assert text() == "w1 의 글", "다시 돌아간 PC 의 것은 옛 것이 아니다"


def test_칸의_조정자를_옮겼으면_없는_것이고_끊기기만_했으면_기다린다(conn, lost, monkeypatch):  # noqa: F811
    tracker.coord_slot_set(conn, A, A[:8], 1)
    cut("w1")
    with pytest.raises(coord.Elsewhere):
        coord.slot_state(tracker.coord_slot(conn))
    assert coord.slot_pc(conn) == "w1"
    moved(conn, lost)
    monkeypatch.setattr(coord.claude_run, "unarchive", lambda bg: pytest.fail("보관 자리를 뒤질 까닭이 없다"))
    assert coord.slot_state(tracker.coord_slot(conn))[0] == "gone" and coord.slot_pc(conn) == ""


def test_한도_깨우기는_옮긴_세션을_안_모은다(conn, lost, monkeypatch, tmp_path):  # noqa: F811
    (tmp_path / "a.jsonl").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(limitwake.transcript, "path_sure", lambda sid: str(tmp_path / "a.jsonl"))
    monkeypatch.setattr(limitwake.transcript, "limit_case", lambda rows: {"uuid": "u1", "at": ""})
    monkeypatch.setattr(limitwake.launchgate, "block", lambda *a, **k: None)
    monkeypatch.setattr(sessguard, "where", lambda sid="", bg="": ("w1", ""))
    monkeypatch.setattr(sessionchat, "far_job", lambda pc, sid="", bg="": {"sid": A, "cwd": "/w"})
    monkeypatch.setattr(limitwake, "KEEP_S", 10 ** 9)
    alive("w1")
    got = lambda: [r["bg"] for r in limitwake.collect_live(conn, registry=sessguard.registry_rows, agents_all=lambda: [], catalog={},  # noqa: E731
                                                           live_of=lambda *a: None)]
    assert got() == [A[:8]]
    moved(conn, lost)
    conn.execute("INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,origin,pc) VALUES(?,'t',?,'2026-12-02T09:00:00',?,'commit','w1')", (lost, A, A[:8]))
    conn.commit()
    assert got() == [], "커밋으로 붙은 뒤의 행도 같은 세션이다"


@pytest.mark.parametrize("why", ["", "못 읽음"])
def test_옮긴_세션은_곧_깨운다고_말하지_않는다(conn, lost, monkeypatch, why):  # noqa: F811
    monkeypatch.setattr(limitcase.defaults, "get", lambda c, key: "1")
    marked = lambda: limitcase.marked_of(conn, bg=A[:8], sid=A)  # noqa: E731
    assert not marked()
    moved(conn, lost)
    if why:
        def boom(bg):
            raise sessguard.RegistryError(why)
        monkeypatch.setattr(movedrow, "is_gone", boom)
    assert marked() is (not why)


def test_옮긴_대화는_떠_있는_것이_아니고_옮겨_간_PC_를_기다린다(conn, lost, monkeypatch):  # noqa: F811
    import issues
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    monkeypatch.setattr(plainchat.transcript, "sid_names", lambda ttl=0: {A: "x"})
    row = dict(tracker.get(conn, lost))
    assert plainchat._running(conn, row) == ("on", "")
    monkeypatch.setattr(plainchat, "room", lambda c: {"wake_off": False, "at": "", "state": "room"})
    conn.execute("INSERT INTO plain_chat(issue_id,created) VALUES(?,?)", (lost, NOW))
    word = lambda: plainchat.wait_word(conn, ss=plainlist._sessions(conn)[lost])  # noqa: E731
    assert word().startswith("w1")
    moved(conn, lost)
    assert plainchat._running(conn, row) == ("", "") and "w1" not in word()
    cut("w2")
    assert word().startswith("w2")


def test_옮긴_조수는_새_조수를_안_막는다(conn, lost, monkeypatch):  # noqa: F811
    monkeypatch.setattr(secretary, "title_for", lambda c, key: "일")
    monkeypatch.setattr(secretary, "key_of", lambda r: "aa")
    monkeypatch.setattr(secretary, "_generations", lambda c, iid, live: [])
    monkeypatch.setattr(secretary, "_ours", lambda c, iid: {A[:8], B[:8]})
    cut("w1")
    why = lambda: secretary._hidden(conn, sessguard.registry_rows(), "aa")  # noqa: E731
    assert "도는지 모른다" in why()
    moved(conn, lost)
    assert why() == ""


def signals(conn, iid):
    sessionlist._BLOCKS = {}
    rnd = sessionlist.rounds_of(conn, iid)[0]
    return rnd, sessionlist.collect(conn, rnd, registry=sessguard.registry_rows(), now=AT, issue=tracker.get(conn, iid), issue_live=False, latest=True)


def test_세션_목록에서_옮긴_회차는_끊김이_아니라_옮겨_감이다(conn, lost, jobs):  # noqa: F811
    alive("w1")
    rnd, s = signals(conn, lost)
    assert (rnd.moved, s.ended) == ("", sessionlist.ENDED_CUT)
    moved(conn, lost)
    rnd, s = signals(conn, lost)
    v = sessionlist.verdict(s)
    assert (rnd.moved, s.ended, v.group) == ("w2", sessionlist.ENDED_STOPPED, "ended")
    assert sessionlist.status_line(v, s, {}) == "옮겨 감 · w2 에서 이어 간다"
    heir(conn, lost)
    assert [r.moved for r in sessionlist.rounds_of(conn, lost)] == ["w2", ""]


def test_관제소_PC_로_옮긴_회차도_어디로_갔는지_말한다(conn, lost):  # noqa: F811
    moved(conn, lost, "")
    assert sessionlist.rounds_of(conn, lost)[0].moved == "관제소 PC"


def test_옮긴_수리_이슈는_막힌_것이_아니라_수리를_기다린다(conn, lost, monkeypatch):  # noqa: F811
    monkeypatch.setattr(autorepair, "_repair_jobs", lambda c: [])
    tracker.add_issue_tag(conn, lost, tracker.REPAIR_TAG)
    conn.execute("UPDATE issue SET created='2026-11-30T09:00:00' WHERE id=?", (lost,))
    state = lambda: autorepair.lines(conn, live=[], now=AT)[0]["state"]  # noqa: E731
    assert state() == "over"
    moved(conn, lost)
    assert state() == "wait"
    heir(conn, lost)
    assert state() == "over"


def test_옮긴_임시_조수는_결과_없이_끝난_것이_아니다(conn, lost, monkeypatch):  # noqa: F811
    notes = []
    monkeypatch.setattr(tempsec, "_MISSING", {})
    monkeypatch.setattr(tempsec, "_said", lambda *a: False)
    monkeypatch.setattr(tempsec, "_note", lambda c, row, head, text: notes.append(text))

    def look():
        for _ in range(tempsec.LOST_MISSES):
            tempsec._check_lost(conn, tracker.get(conn, lost), sessguard.registry_rows(), set())
        return len(notes)
    cut("w1")
    assert look() == 0, "닿지 않는 PC 의 것은 모른다"
    moved(conn, lost)
    alive("w1")
    assert look() == 0
    heir(conn, lost)
    alive("w2")
    assert look() == 1 and B[:8] in notes[0]


def test_코드_코멘트는_옮긴_세션을_이어_띄우자고_안_한다(conn, lost, monkeypatch):  # noqa: F811
    monkeypatch.setattr(codesend, "issue_of", lambda ref, wt: lost)
    monkeypatch.setattr(sessguard, "away_why", lambda pc: "")
    bgs = lambda: {r["bg"] for r in codesend.targets_response("r", "/w", [], {}, conn)["rows"]}  # noqa: E731
    assert bgs() == {A[:8]}
    moved(conn, lost)
    assert bgs() == set()


# ── 옮긴 이슈가 새 이슈보다 먼저 ─────────────────────────────────────────────


def test_다른_PC_를_기다리던_것은_급한_것부터_한_차례에_한_번_본다(conn, lost, monkeypatch):  # noqa: F811
    calls = []
    monkeypatch.setattr(batch, "resume_on_pc", lambda c, rows, told="": (calls.append([r["id"] for r in rows]), (0, []))[1])
    late, soon = tracker.create(conn, "나중", size="M"), tracker.create(conn, "급한 일", size="M", prio="high")
    for i in (late, soon):
        tracker.add_issue_tag(conn, i, tracker.WAIT_PC_TAG)
    seen, _said = batch.resume_on_pc_first()
    batch.resume_on_acct(pc=not seen)
    assert seen and calls == [[soon, late]]
    batch.resume_on_acct()
    assert len(calls) == 2, "앞에서 못 봤으면 제 차례에 본다"


def test_다른_PC_가_없으면_앞차례는_아무것도_안_읽는다(conn, wd, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sessguard, "has_far", lambda: False)
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("SQL 이 없어야 한다"))
    assert batch.resume_on_pc_first() == (False, "")


# ── 관제소가 모르는 계정의 예약 ──────────────────────────────────────────────


@pytest.mark.parametrize("strange", [False, True])
def test_모르는_계정의_PC_로_갈_이슈도_여유_예약을_받는다(conn, lost, monkeypatch, strange):  # noqa: F811
    asked = []
    monkeypatch.setattr(resvact.launchgate, "acct_pc", lambda c, iid: "w1")
    monkeypatch.setattr(resvact.launchgate, "room_state", lambda c, pc="", **kw: resvact.launchgate.Room("unknown", None, "", 90, None))
    monkeypatch.setattr(resvact.launchgate.acctroom, "strange", lambda pc: asked.append(pc) or strange)
    monkeypatch.setattr(resvact.driver, "pick", lambda *a, **kw: "claude")
    code, said = resvact._write_room(conn, dict(tracker.get(conn, lost)), None, None, "", "2026-12-26T12:00:00")
    assert asked == ["w1"] and code == (200 if strange else 409)
    assert ("기다리지 않고 다음 차례" in said) is strange


def test_tick_은_다른_PC_를_기다리던_것을_새_이슈보다_먼저_본다():
    with open(batch.__file__, encoding="utf-8") as f:
        src = f.read().split('if __name__ == "__main__":')[-1]
    first = src.index("resume_on_pc_first()")
    assert all(first < src.index(call) for call in ("resume_on_slot(_now_arg)", "wake_tick(_now_arg)", "resume_on_acct(_now_arg, pc=not _pc_seen)", "fill_launch_queue("))


@pytest.mark.parametrize("gone", [False, True])
def test_옮긴_이슈가_새_PC_를_기다리는_것은_또_안_알린다(conn, lost, monkeypatch, gone):  # noqa: F811
    told = []
    monkeypatch.setattr(batch.notify, "emit", lambda kind, title, **kw: told.append(title) or True)
    monkeypatch.setattr(batch, "_pc_still", lambda c, iid, held, room=True: ("w2", sessguard.wait_why("w2")))
    if gone:
        moved(conn, lost)
    batch.farwait.moved(conn, lost, "w1", "w2", "기다린다", NOW, {"by": "own"})
    conn.commit()
    cut("w2")
    batch.resume_on_pc(conn, [dict(tracker.get(conn, lost))])
    assert len(told) == (0 if gone else 1)
