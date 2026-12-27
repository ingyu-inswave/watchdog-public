"""끊긴 PC 의 사실 모으기, 돌아온 뒤의 장부, 알림(이슈 #20676 판 7)."""
import json
import os
import time

import pytest

import config
import defaults
import mirror
import owner
import pclink
import pcmove
import quarantine
import selfcheck
import tracker
from helpers import capture_notes, notices_to_phone
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, two, wd  # noqa: F401 — 픽스처
from test_pcmove_mark import cut, link, lost  # noqa: F401


@pytest.fixture(autouse=True)
def worker_known(request, monkeypatch):
    """다리를 놓을 목록이 적혀 있다(`pclink.follow`). 관제소의 망은 되고, 옮기는 일은 아무것도 안 한다."""
    monkeypatch.setattr(pcmove, "_github", lambda: True)
    if "conn" in request.fixturenames:
        c = request.getfixturevalue("conn")
        request.getfixturevalue("lost")
        os.makedirs(pclink.run_path(), exist_ok=True)
        pclink._put_want(pclink.wanted(c))


def hold(monkeypatch, pc="w1"):
    """그 PC 의 다리 프로세스가 산 것으로 보인다."""
    held = pclink._held
    monkeypatch.setattr(pclink, "_held", lambda p: p.endswith(f"link-{pc}.lock") or held(p))


def cap(sid, v, pc="w1"):
    at = os.path.join(mirror.root(), pc, "session-ctl", sid)
    os.makedirs(at, exist_ok=True)
    with open(os.path.join(at, "cap"), "w") as f:
        f.write(f"{v}\n")


def says(conn, iid, now=None):  # noqa: F811
    return pcmove.found(pcmove.facts(conn, now or time.time()))["w1"][iid]


def test_a_lost_pc_and_its_issue(conn, lost):  # noqa: F811
    got = pcmove.facts(conn, time.time())
    f = got["w1"]
    assert f["lost"] is True and 2990 < f["age"] < 3010 and f["running"] == 1 and got["w2"]["lost"] is False and got["w2"]["issues"] == {}
    x = f["issues"][lost]
    assert (x["old"], x["terminal"], x["to"], x["hub"], x["hand"], x["live"]) == (None, False, True, False, False, 1)
    assert says(conn, lost) == (pcmove.ASKING, "old")                   # 훅의 판을 모르면 스스로 멈추는지 모른다
    cap(A, 1)
    assert says(conn, lost) == (pcmove.ASKING, "old")
    cap(A, 2)
    assert says(conn, lost) == (pcmove.MOVING, "")
    link(ago=600)
    assert says(conn, lost) == (pcmove.NOTHING, "early")
    link(ago=None)
    assert says(conn, lost) == (pcmove.ASKING, "never")
    defaults.put(conn, "link.move", "hand")
    assert says(conn, lost) == (pcmove.ASKING, "hand")


def test_what_could_not_be_read_stays_unknown(conn, lost, monkeypatch):  # noqa: F811
    cap(A, 2)
    link(permit="어제쯤")
    assert says(conn, lost) == (pcmove.WAITING, "unknown")
    with open(pclink.run_path("link-w1.json"), "w") as f:
        f.write("{")
    assert pcmove.facts(conn, time.time())["w1"]["lost"] is None
    link()
    import pcpick
    monkeypatch.setattr(pcpick.Facts, "takes", lambda *a: 1 / 0)
    assert says(conn, lost) == (pcmove.WAITING, "unknown")
    monkeypatch.setattr(pcpick.Facts, "takes", lambda self, pc, key: None if pc else "기다린다")
    assert says(conn, lost) == (pcmove.WAITING, "nowhere")
    with open(os.path.join(mirror.root(), "w1", "live.json"), "w") as f:
        f.write("{")
    mirror._live.clear()
    f = pcmove.facts(conn, time.time())["w1"]
    assert f["running"] is None and f["issues"][lost]["terminal"] is None


def test_a_pc_held_apart_is_not_lost(conn, lost, monkeypatch):  # noqa: F811
    link(state=pclink.HELD)
    held = pclink._held
    monkeypatch.setattr(pclink, "_held", lambda p: p.endswith("link-w1.lock") or held(p))
    assert pcmove.facts(conn, time.time())["w1"]["lost"] is False


def test_when_every_worker_is_gone_the_console_asks_github_and_writes_it_down(conn, lost, monkeypatch):  # noqa: F811
    cap(A, 2)
    now = time.time()
    monkeypatch.setattr(pcmove, "_github", lambda: pytest.fail("이어진 PC 가 있으면 묻지 않는다"))
    pcmove.look(conn, now)
    assert pcmove._look() == {"at": now, "hub": False} and pcmove.last_check(1) == now
    cut("w2")
    link("w2")
    monkeypatch.setattr(pclink, "_held", lambda p: False)
    monkeypatch.setattr(pcmove, "_github", lambda: False)
    os.unlink(pclink.run_path(pcmove.LOOK))
    assert says(conn, lost) == (pcmove.WAITING, "unknown")              # 화면은 망에 안 묻는다. 점검 앞에는 모른다
    pcmove.look(conn, now)
    assert says(conn, lost) == (pcmove.WAITING, "hub")
    monkeypatch.setattr(pcmove, "_github", lambda: True)
    pcmove.look(conn, now)
    assert says(conn, lost)[1] == "nowhere" or says(conn, lost)[0] == pcmove.MOVING


def test_what_was_chosen_does_not_reach_the_next_loss(conn, lost, monkeypatch):  # noqa: F811
    cap(A, 2)

    def at(ago):
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - ago))
    assert pcmove.choose(conn, "w1", lost, "wait", by="나", now=at(100)) == ""
    assert says(conn, lost) == (pcmove.WAITING, "chosen")
    tracker.pc_move_set(conn, "w1", 999, to_pc="w2", done_at=at(100))
    conn.commit()
    pcmove.tend(lambda: tracker.connect(), time.time())
    assert len(tracker.pc_moves(conn)) == 2 and pcmove.facts(conn, time.time())["w1"]["moved"] == [999]
    link(ago=50, met="m1", back="m1")                   # 점검 사이에 돌아왔다가 다시 끊겼다
    assert says(conn, lost) == (pcmove.NOTHING, "early") and pcmove.facts(conn, time.time())["w1"]["moved"] == []
    pcmove.tend(lambda: tracker.connect(), time.time())
    assert tracker.pc_moves(conn) == [] and tracker.moves_done(conn, 999)       # 옮긴 적이 있다는 것은 남는다
    assert pcmove.choose(conn, "w1", 0, "seen", by="나", now=at(0)) == "" == pcmove.choose(conn, "w1", lost, "wait", by="나", now=at(0))
    tracker.pc_move_set(conn, "w1", 998, to_pc="w2", done_at=at(0), lost_at="m1 m1")
    conn.commit()
    hold(monkeypatch)
    link(state=pclink.HELD, ago=50, met="m2", back="m1")
    pcmove.tend(lambda: tracker.connect(), time.time())
    assert [m["issue_id"] for m in tracker.pc_moves(conn)] == [lost, 998]       # 격리가 끝나야 돌아온 것이다. 「꺼진 것을 봤다」만 틀린 말이 됐다
    link(state=pclink.LINKED, ago=50, met="m3", back="m3")
    pcmove.tend(lambda: tracker.connect(), time.time())
    assert tracker.pc_moves(conn) == []


def test_a_choice_made_in_an_earlier_loss_is_not_used_where_no_permit_is_given(conn, lost):  # noqa: F811
    """허가가 없는 PC 에는 돌아왔다는 것을 말해 줄 허가의 때도 없다."""
    cap(A, 2)
    defaults.put(conn, "link.move", "hand")
    link(ago=None, hand=True, met="m1", back="m1")
    assert pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") == ""
    assert says(conn, lost) == (pcmove.MOVING, "asked")
    link(ago=None, hand=True, met="m2", back="m2")
    assert says(conn, lost) == (pcmove.ASKING, "hand")
    assert pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") == "" and says(conn, lost) == (pcmove.MOVING, "asked")


def test_only_a_lost_pc_takes_the_word_that_it_is_off(conn, lost, monkeypatch):  # noqa: F811
    hold(monkeypatch)
    link(state=pclink.LINKED)
    assert "이어져 있다" in pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") and pcmove.choose(conn, "w1", 0, "wait", by="나", now="t") == ""
    with open(pclink.run_path("link-w1.json"), "w") as f:
        f.write("{")
    assert pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") and pcmove.choose(conn, "w1", 0, "wait", by="나", now="t")


def test_a_clock_that_went_back_does_not_undo_a_choice(conn, lost):  # noqa: F811
    cap(A, 2)
    boot, up = pclink._clock()
    link(ago=-2100, permit_boot=boot, permit_up=up - 1500, met="m1", back="m1")     # 한 시간 빨랐던 시계로 적은 25분 전의 허가
    assert pcmove.choose(conn, "w1", lost, "wait", by="나", now=time.strftime("%Y-%m-%dT%H:%M:%S")) == ""
    assert says(conn, lost) == (pcmove.WAITING, "chosen")
    pcmove.tend(lambda: tracker.connect(), time.time())
    assert says(conn, lost) == (pcmove.WAITING, "chosen")


def test_a_worker_that_could_not_be_read_does_not_prove_the_net(conn, lost, monkeypatch):  # noqa: F811
    cap(A, 2)
    monkeypatch.setattr(pcmove, "_github", lambda: False)
    cut("w2")
    with open(pclink.run_path("link-w2.json"), "w") as f:
        f.write("{")
    got = pcmove.look(conn, time.time())
    assert got["w2"]["lost"] is None and pcmove.found(got)["w1"][lost] == (pcmove.WAITING, "hub")


def test_a_running_bridge_of_old_code_keeps_everything_where_it_is(conn, lost, monkeypatch):  # noqa: F811
    cap(A, 2)
    hold(monkeypatch)
    link(holds=None)
    assert says(conn, lost) == (pcmove.WAITING, "unknown")
    link()
    assert says(conn, lost) == (pcmove.MOVING, "")


def test_a_permit_that_could_not_be_collected_is_not_a_pc_never_linked(conn, lost):  # noqa: F811
    cap(A, 2)
    link(ago=None, lent=True)
    assert says(conn, lost) == (pcmove.ASKING, "old")


def test_a_pc_set_aside_moves_like_any_other(conn, lost):  # noqa: F811
    cap(A, 2)
    conn.execute("UPDATE pc SET off_until=-1 WHERE name='w1'")
    conn.commit()
    assert says(conn, lost) == (pcmove.MOVING, "")


def test_finished_rows_do_not_pile_up(conn, lost):  # noqa: F811
    for i, back in ((1, "2020-01-01T00:00:00"), (2, time.strftime("%Y-%m-%dT%H:%M:%S"))):
        tracker.pc_move_set(conn, "w1", i, done_at=back)
        conn.execute("UPDATE pc_move SET back_at=? WHERE issue_id=?", (back, i))
    tracker.pc_move_set(conn, "빠진", 3, choice="wait")
    conn.commit()
    pcmove.tend(lambda: tracker.connect(), time.time())
    assert [r[0] for r in conn.execute("SELECT issue_id FROM pc_move ORDER BY id")] == [2, 3]


# ── 알림 ──────────────────────────────────────────────────────────────────

@pytest.fixture
def bell(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    return sent


def beat(now, conn, st=None):  # noqa: F811
    """점검 하나. 상태는 파일로 오가므로 콘솔이나 점검이 다시 떠도 같다."""
    st = json.loads(json.dumps(st or {}))
    moves, mins = selfcheck._moves(now)
    selfcheck.lost_round(st, now, moves, mins)
    return st


def test_one_card_per_loss_and_one_when_it_is_back(conn, lost, bell, monkeypatch):  # noqa: F811
    now = time.time()
    link(ago=200)
    st = beat(now, conn)
    assert bell == []
    link(ago=400)
    st = beat(now, conn, st)
    st = beat(now + 300, conn, st)
    [n] = bell
    assert "w1 닿지 않음" in n["title"] and "도는 세션 1개" in n["body"] and n["url"].endswith("/issues?pc=w1") and n["slot"] == "wd.pc.w1"
    assert "옮긴" not in n["title"] + n["body"]
    link(state=pclink.LINKED, ago=0)
    held = pclink._held
    monkeypatch.setattr(pclink, "_held", lambda p: p.endswith("link-w1.lock") or held(p))
    st = beat(now + 600, conn, beat(now + 600, conn, st))
    assert len(bell) == 2 and "w1 다시 닿음" in bell[1]["title"] and "이어 간다" in bell[1]["body"]
    monkeypatch.setattr(pclink, "_held", held)
    link(ago=400)
    beat(now + 900, conn, st)
    assert len(bell) == 3


def test_when_it_stays_silent(conn, lost, bell, monkeypatch):  # noqa: F811
    now = time.time()
    link(ago=400)
    defaults.put(conn, "link.alert_min", "0")
    beat(now, conn)
    defaults.put(conn, "link.alert_min", "15")
    beat(now, conn)
    defaults.put(conn, "link.alert_min", "5")
    cut("w1", far_row(B, kind="interactive"))
    for cells in ("off_until=-1", "off_until=0, on_mode='sometimes'"):          # 빼 둔 PC, 「가끔 켬」 — 도는 배경 세션이 없다
        conn.execute(f"UPDATE pc SET {cells} WHERE name='w1'")
        conn.commit()
        beat(now, conn)
    monkeypatch.setattr(pcmove, "_github", lambda: False)
    cut("w1", far_row(A))
    real = pcmove.look
    monkeypatch.setattr(pcmove, "look", lambda c, n: {k: {**f, "hub": True} for k, f in real(c, n).items()})
    beat(now, conn)
    assert bell == []
    monkeypatch.setattr(pcmove, "look", real)
    beat(now, conn)
    assert len(bell) == 1                               # 「가끔 켬」도 도는 세션이 있으면 울린다


def test_a_pc_set_aside_rings_while_sessions_run_there(conn, lost, bell, monkeypatch):  # noqa: F811
    now = time.time()
    link(ago=400)
    conn.execute("UPDATE pc SET off_until=-1 WHERE name='w1'")
    conn.commit()
    st = beat(now, conn)
    assert len(bell) == 1 and "w1 닿지 않음" in bell[0]["title"]
    hold(monkeypatch)
    link(state=pclink.LINKED, ago=0)
    beat(now + 300, conn, st)
    assert len(bell) == 2 and "다시 닿음" in bell[1]["title"]


def test_without_a_permit_a_console_that_just_woke_does_not_ring_at_once(conn, lost, bell):  # noqa: F811
    now = time.time()
    link(ago=None)
    st = beat(now, conn)
    assert bell == []
    beat(now + 300, conn, st)
    assert len(bell) == 1


def test_a_quarantine_that_does_not_clear_rings_once(conn, lost, bell, monkeypatch):  # noqa: F811
    held = pclink._held
    monkeypatch.setattr(pclink, "_held", lambda p: p.endswith("link-w1.lock") or held(p))
    link(state=pclink.HELD, why="옮긴 세션이 안 멈춘다: aaaaaaaa")
    now, st = time.time(), {}
    for i in range(3):
        st = beat(now + 300 * i, conn, st)
        assert len(bell) == (i > 0)
    assert "안 멈춘다" in bell[0]["title"] and "안 멈춘다. 멈출 때까지" in bell[0]["body"]
    link(state=pclink.LINKED, ago=0)
    beat(now + 1200, conn, beat(now + 900, conn, st))
    assert len(bell) == 2 and "멈췄다" in bell[1]["title"]


def test_the_card_promises_a_move_only_when_there_is_one(conn, lost):  # noqa: F811
    cap(A, 2)
    link(ago=400)
    now = time.time()
    f = pcmove.facts(conn, now)["w1"]
    title, body = pcmove.lost_text("w1", f, now)
    assert title.endswith(f"{time.strftime('%H:%M', time.localtime(pcmove.due(f['age'], now, now)))} 에 이슈 1개를 옮긴다") and "하던 그대로" in body
    x = f["issues"][lost]
    for cells, head in (({"on": "sometimes"}, "옮길지 골라야 한다"), ({"to": False}, "켜질 때까지 기다린다"), ({"choice": "wait"}, "닿지 않음")):
        assert pcmove.lost_text("w1", {**f, "issues": {lost: {**x, **cells}}}, now)[0].endswith(head)


def test_a_console_without_another_pc_does_nothing(tmp_path, monkeypatch, wd):  # noqa: F811
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 연다"))
    before = sorted(os.listdir(pclink.run_path())) if os.path.isdir(pclink.run_path()) else None
    st = {}
    moves, mins = selfcheck._moves(1)
    selfcheck.lost_round(st, 1, moves, mins)
    pcmove.tend(tracker.connect, 1)
    assert moves == {} and st == {} and (sorted(os.listdir(pclink.run_path())) if os.path.isdir(pclink.run_path()) else None) == before


def test_the_seam_is_called_with_the_verdicts(conn, lost, monkeypatch):  # noqa: F811
    cap(A, 2)
    got = []
    monkeypatch.setattr(pcmove, "go", lambda c, found, now: got.append(found))
    pcmove.run(tracker.connect)
    assert got == [{"w1": {lost: (pcmove.MOVING, "")}}]


# ── 켜져 있다고 답한 PC ─────────────────────────────────────────────────────

def dials(monkeypatch, *scripts, name="w1", via=""):
    """진짜 다리가 차례로 두드린다. 하나하나가 ssh 대신 도는 셸 글이다 → 다리."""
    class Enough(BaseException):
        pass
    ln, left, once = pclink.Link(name, "box", errand=True), list(scripts), pclink.Link.once
    ln._granted()

    def turn(bare=False):
        if not left:
            raise Enough
        ln.via = via
        once(ln, bare)
    monkeypatch.setattr(ln, "ssh_argv", lambda *a, **k: ["sh", "-c", left.pop(0)])
    monkeypatch.setattr(ln, "once", turn)
    monkeypatch.setattr(ln, "_ahead", lambda: True)         # 이름은 이미 들었다 — 잇기 앞의 물음도 ssh 를 하나 쓴다(`test_last_fix_owner.py`)
    monkeypatch.setattr(pclink.time, "sleep", lambda s: None)
    monkeypatch.setattr(pclink.owner, "state", lambda: type("O", (), {"here": True, "gen": 0})())
    with pytest.raises(Enough):
        ln._keep()
    return ln


def word(**row):
    return f"echo '{json.dumps(row)}'; sleep 0.05"


SILENT = "echo 'ssh: connect to host box port 22: Connection timed out' >&2; exit 255"
ANSWERS = {"거절": word(ok=False, code="no-owner", reason="x"), "코드 없는 거절": word(ok=False, reason="x"), "소켓 없음": word(ok=False, code="no-socket", reason="x"),
           "오류": word(ok=False, code="error", reason="x"), "모르는 말": "echo '{\"'; echo hello; sleep 0.05", "짝이 없다": "echo 'pcagent: not found' >&2; exit 127",
           "로그인 거절": "echo 'me@box: Permission denied (publickey).' >&2; exit 255",
           "열쇠가 너무 많다": "echo 'Received disconnect from box port 22:2: Too many authentication failures' >&2; echo 'Disconnected from box port 22' >&2; exit 255"}
HOP = "echo 'me@hop: Permission denied (publickey).' >&2; echo 'Connection closed by UNKNOWN port 65535' >&2; exit 255"        # 진짜 ssh 가 중간 기계에서 막힌 때의 두 줄


def by_hand(conn):  # noqa: F811
    cap(A, 2)
    defaults.put(conn, "link.move", "hand")
    link(ago=None, hand=True, met="m1", back="m1")


@pytest.mark.parametrize("answer", ANSWERS)
def test_any_answer_ends_the_word_that_it_is_off(conn, lost, monkeypatch, answer):  # noqa: F811
    """이어지지 않아도 답했으면 켜져 있다. 다시 끊긴 뒤에 앞의 「옮긴다」를 쓰면 일하는 세션을 두고 옮긴다."""
    by_hand(conn)
    assert pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") == ""
    dials(monkeypatch, ANSWERS[answer], SILENT)
    assert pcmove._link("w1")["state"] == pclink.CUT and says(conn, lost) == (pcmove.ASKING, "hand")
    with pytest.raises(pcmove.CameBack):
        pcmove.mark(conn, lost, "w1", "w2", "t", sure=True)
    assert pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") == ""
    pcmove.mark(conn, lost, "w1", "w2", "t", sure=True)


@pytest.mark.parametrize("answer", ANSWERS)
def test_a_pc_that_answers_does_not_take_the_word_that_it_is_off(conn, lost, monkeypatch, answer):  # noqa: F811
    """받아 놓고 점검마다 물러서면 「다음 점검에 옮긴다」는 화면의 말이 거짓이다. 꺼진 뒤에는 받는다."""
    by_hand(conn)
    dials(monkeypatch, ANSWERS[answer])
    hold(monkeypatch)
    assert "켜져 있다" in pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") and pcmove.choose(conn, "w1", 0, "wait", by="나", now="t") == ""
    dials(monkeypatch, SILENT)
    assert pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") == ""


@pytest.mark.parametrize("silence,via", [(SILENT, ""), ("echo 'Host key verification failed.' >&2; exit 255", ""),
                                         (HOP, "w2"), (HOP, "")])
def test_what_does_not_come_from_that_pc_leaves_the_word_alone(conn, lost, monkeypatch, silence, via):  # noqa: F811
    """그 주소를 받은 다른 기계와 거쳐 가는 PC 의 거절은 그 PC 의 답이 아니다. 이것으로 거두면 꺼진 PC 의 이슈를 사람이 못 옮긴다."""
    by_hand(conn)
    assert pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") == ""
    dials(monkeypatch, silence, silence, via=via)
    hold(monkeypatch)
    assert says(conn, lost) == (pcmove.MOVING, "asked") and pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") == ""


def test_the_pc_itself_that_refuses_behind_a_hop_has_answered(conn, lost, monkeypatch):  # noqa: F811
    by_hand(conn)
    assert pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") == ""
    dials(monkeypatch, ANSWERS["로그인 거절"], via="w2")
    dials(monkeypatch, SILENT)
    assert says(conn, lost) == (pcmove.ASKING, "hand")


def test_an_answer_the_full_disk_could_not_take_is_written_when_there_is_room(conn, lost, monkeypatch):  # noqa: F811
    by_hand(conn)
    assert pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") == ""
    write, once, turns = pclink._write_json, pclink.Link.once, []

    def turn(self, bare=False):
        turns.append(1)
        monkeypatch.setattr(pclink, "_write_json", full if len(turns) < 3 else write)
        return once(self, bare)

    def full(*a, **k):
        raise OSError(28, "찼다")
    monkeypatch.setattr(pclink.Link, "once", turn)
    dials(monkeypatch, ANSWERS["거절"], SILENT, SILENT)
    assert says(conn, lost) == (pcmove.ASKING, "hand")


def test_a_link_that_fell_is_not_an_answer(conn, lost, monkeypatch):  # noqa: F811
    by_hand(conn)
    dials(monkeypatch, word(ok=True, link=1, version=1) + "; exit 255")
    hold(monkeypatch)
    assert pcmove._link("w1")["met"] != "m1" and pcmove._link("w1")["state"] == pclink.CUT
    assert pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") == ""


@pytest.mark.parametrize("bad", ["", "{"])
def test_a_broken_state_file_keeps_wait_and_drops_move(conn, lost, monkeypatch, bad):  # noqa: F811
    """전원이 나가면 빈 파일이 남는다. 새 다리는 앞의 표지를 모른다. 「기다린다」는 이어진 것을 봐야 끝나고, 「옮긴다」는 그사이 답했는지 모르니 끝난다."""
    cap(A, 2)
    for tie in ({"met": "m1", "back": "m1"}, {}):       # 뒤의 것은 이어진 적이 없는 PC
        link(**tie)
        assert pcmove.choose(conn, "w1", lost, "wait", by="나", now="t") == "" and pcmove.choose(conn, "w1", 0, "seen", by="나", now="t") == ""
        with open(pclink.run_path("link-w1.json"), "w") as f:
            f.write(bad)
        dials(monkeypatch, SILENT)
        assert pcmove._said(conn, lost, "w1", pcmove._link("w1")) == "wait" and pcmove._said(conn, 0, "w1", pcmove._link("w1")) == ""
    dials(monkeypatch, word(ok=True, link=1, version=1) + "; exit 255")
    assert pcmove._said(conn, lost, "w1", pcmove._link("w1")) == ""


def test_the_card_of_a_pc_that_is_back_tells_what_was_moved_meanwhile(conn, lost, bell):  # noqa: F811
    """끊긴 사이 옮긴 것은 멈춘다. 격리가 30초면 끝나 점검은 그 상태를 거의 못 본다(F3). 앞의 끊김에서 옮긴 것은 안 센다."""
    now = time.time()
    link(ago=400)
    st = beat(now, conn)
    old = pcmove._stamp(now - 3600)
    for iid, done, back in ((lost, pcmove._stamp(now + 60), pcmove._stamp(now + 200)), (lost + 1, old, old), (0, pcmove._stamp(now + 60), "")):
        tracker.pc_move_set(conn, "w1", iid, done_at=done)
        conn.execute("UPDATE pc_move SET back_at=? WHERE issue_id=?", (back, iid))
    conn.commit()
    link(state=pclink.LINKED, ago=0)
    beat(now + 300, conn, st)
    assert len(bell) == 2 and "다시 닿음" in bell[1]["title"] and "옮긴 1개는 멈췄다" in bell[1]["body"] and "하던 그대로" in bell[1]["body"]
