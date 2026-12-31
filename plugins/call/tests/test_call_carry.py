"""통화에서 한 말이 세션에 가는 길(이슈 #20871) — 방, 기록(`calllog`), 보내기(`callhand`·`sessionchat`)를 진짜로 이어 가짜 시계로 잰다.

맡길 말인지 정해지기 전의 말은 어느 글에도 실리지 않고, 정해지면 꼭 한 번 간다: 맡긴 말은 제 글로, 나머지는 다음 글의 머리로, 거둔 말은 안 간다."""
import importlib.util
import os
import sqlite3
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import callhand  # noqa: E402
import calllog  # noqa: E402
import test_call_room  # noqa: E402
from tests import test_callhand  # noqa: E402

_spec = importlib.util.spec_from_file_location("call_plugin_carry", os.path.join(_PLUGIN, "plugin.py"))
plugin = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plugin)

A, B, Q = "시험 돌려 줘", "그리고 운영에 배포해 줘", "어디까지 됐어"
BACK = "운영에 배포해 달라고 할게요."


class Store(plugin._Store):
    """진짜 기록. 쓸 때마다 그 순간의 기록을 베껴 「지금 글이 나가면 실릴 말」과 「지금 콘솔이 죽으면 다시 뜬 뒤 실릴 말」을 잰다."""

    def __init__(self, conn, iid):
        super().__init__(iid, None, "폰")
        self.main, self.iid, self.now_, self.dead = conn, iid, [], []

    def _look(self):
        for swept, out in ((False, self.now_), (True, self.dead)):
            mem = sqlite3.connect(":memory:")
            mem.row_factory = sqlite3.Row
            self.main.backup(mem)
            if swept:
                calllog.sweep(mem)
            calllog.carry(mem, self.iid, "probe")
            out.append([(r["who"], r["text"], r["hand"], r["mid"]) for r in mem.execute("SELECT * FROM issue_call_line ORDER BY id")])
            mem.close()

    def add(self, *a, **k):
        no = super().add(*a, **k)
        self._look()
        return no

    def set(self, *a, **k):
        super().set(*a, **k)
        self._look()

    def ever(self, text):
        """그 글이 든 줄이 어느 순간에든 다음 글에 실릴 수 있었나."""
        return any(mid == "probe" and text in t for rows in self.now_ for _w, t, _h, mid in rows)


class Real(test_call_room.Call):
    def __init__(self, conn, monkeypatch, **settings):
        super().__init__(**settings)
        self.w = test_callhand.World(conn, monkeypatch)
        self.conn, self.store = conn, Store(conn, self.w.iid)
        self.store.open()
        self.r.store, self.r.hand = self.store, lambda text: callhand.send(self.w.iid, text)

    @property
    def posts(self):
        return self.w.posts

    def lines(self, who="me"):
        return [(ln["text"], ln["hand"]) for c in calllog.calls(self.conn, self.w.iid) for ln in c["lines"] if ln["who"] == who]

    def say_over(self, text, secs=4):
        """`secs` 초 동안 말한다."""
        self.ev("voice", on=True)
        self.ev("part", text=text)
        self.pass_(secs)
        self.ev("voice", on=False)
        self.ev("end", text=text)

    def write(self, text="다음 글"):
        """사람이 글로 쳐 보낸다(통화와 다른 길이지만 줄을 싣는 자리는 같다)."""
        callhand.send(self.w.iid, text)
        return self.posts[-1]


@pytest.fixture
def real(conn, monkeypatch):
    return lambda **settings: Real(conn, monkeypatch, **settings)


def first(c):
    """맡길 말 하나를 되짚고 취소 시간을 센다."""
    c.hear(A)
    c.talk("네, 전할게요.", "시험을 돌려 달라고 할게요.", hand=True)


# ── 거둔 말, 맡긴 말 ──
@pytest.mark.parametrize("how", ["말", "단추"])
@pytest.mark.parametrize("wait", [5.5, 2.5], ids=["말하는 동안 미뤄졌다", "되짚는 동안 때가 됐다"])
def test_cancelled_words_never_reach_the_session(real, how, wait):
    c = real()
    first(c)
    c.pass_(wait)
    c.say_over(B)
    c.pass_(1)
    c.talk("네, 전할게요.", BACK, hand=True)
    c.pass_(4)
    if how == "말":
        c.hear("취소해")
    else:
        assert c.act("drop", line=c.out("hand")[-1]["line"])["ok"]
    c.pass_(12)
    assert len(c.posts) == 1 and A in c.posts[0] and "배포해" not in c.posts[0]       # 되짚은 말도 취소보다 먼저 가면 시킨 것처럼 읽힌다
    assert (B, "dropped") in c.lines() and not c.store.ever(B)
    assert B not in c.write()


def test_words_that_are_not_cancelled_reach_it_exactly_once(real):
    c = real()
    first(c)
    c.pass_(5.5)
    c.say_over(B)
    c.pass_(1)
    c.talk("네, 전할게요.", BACK, hand=True)
    c.pass_(14)
    c.write()
    assert [p.count(B) for p in c.posts] == [0, 1, 0] and [p.count(BACK) for p in c.posts] == [0, 1, 0]
    assert c.posts[0].count("시험을 돌려 달라고 할게요.") == 1            # 되짚은 말은 제 글과 함께 간다
    assert not c.store.ever(B)


@pytest.mark.parametrize("cancel", [True, False])
def test_a_typed_text_does_not_take_words_still_being_decided(real, cancel):
    c = real()
    c.hear(B)
    assert B not in c.write("글로 친 글 하나")
    c.talk("네, 전할게요.", done=False)
    assert "전할게요" not in c.write("글로 친 글 둘")
    c.talk(hand=True)
    c.pass_(3)
    assert B not in c.write("글로 친 글 셋")
    if cancel:
        c.hear("취소해")
    c.pass_(12)
    assert sum(p.count(B) for p in c.posts) == (0 if cancel else 1)


def _going_on(c):
    """대답이 나기 전에 말을 잇는다. 앞말은 이어 한 말과 한 물음이 된다."""
    c.hear(B)
    c.ev("voice", on=True)
    c.ev("part", text="취소")


def _lost(c):
    """받아쓰던 말의 끝을 잃었다. 이어 말하면 앞에 붙는다."""
    c.ev("voice", on=True)
    c.ev("part", text=B)
    c.ev("voice", on=False)
    c.pass_(2)
    assert c.r.cur is None


def _cut(c):
    """되짚는 말을 끊었다. 넘기는 말이었는지는 표시가 와야 안다."""
    c.hear(B)
    c.talk("네, 전할게요.", done=False)
    c.ev("voice", on=True)
    c.ev("part", text="취소")
    assert c.r.tail is not None


@pytest.mark.parametrize("how", [_going_on, _lost, _cut], ids=lambda f: f.__name__.strip("_"))
def test_words_that_may_still_be_taken_back_are_not_carried_early(real, how):
    c = real()
    how(c)
    assert "배포해" not in c.write("글로 친 글")
    c.ev("voice", on=False)
    c.ev("end", text="취소해")
    c.pass_(12)
    c.act("end")
    assert (B, "dropped") in c.lines() and not c.store.ever(B) and B not in c.write()


def test_the_words_before_that_one_ride_in_the_head(real):
    c = real()
    c.hear(Q)
    c.talk("둘째 안까지 했어요.")
    c.pass_(5)
    c.hear("그걸로 해 줘")
    c.talk("네, 둘째 안으로 전할게요.", hand=True)
    c.pass_(12)
    (body,) = c.posts
    assert f"사람: {Q}\n통화 담당: 둘째 안까지 했어요.\n통화 담당: 네, 둘째 안으로 전할게요.\n\n그걸로 해 줘" in body


# ── 맡길 말이 아니었던 말은 길마다 풀려 다음 글에 한 번 실린다 ──
def _done(c):
    c.talk("시험 중이에요.")


def _mark_no(c):
    c.talk("시험 중이에요.", "다섯 개 남았어요.", done=False)
    c.hear("잠깐만")
    c.talk(n=-1 if len(c.f.asks) < 3 else 1)


def _mark_never(c):
    c.talk("시험 중이에요.", done=False)
    c.hear("잠깐만")
    c.pass_(3)


def _failed(c):
    c.talk(err="timeout")


def _failed_midway(c):
    c.talk("시험 중이에요.", err="timeout")


def _stop_silent(c):
    c.act("stop")


def _stop_speaking(c):
    c.talk("시험 중이에요.", done=False)
    c.act("stop")
    c.pass_(3)


def _engine_lost(c):
    c.act("stop")
    c.ev("voice", on=True)
    c.ev("part", text="끊긴 말")
    c.ev("gone", why="죽음")
    c.act("end")


def _hung_up(c):
    c.act("end")


def _hung_up_speaking(c):
    c.talk("시험 중이에요.", done=False)
    c.act("end")


def _hung_up_talking(c):
    c.talk("시험 중이에요.")
    c.ev("voice", on=True)
    c.ev("part", text="끊긴 말")
    c.act("end")


def _taken(c):
    c.r.take_ = test_call_room.queue.SimpleQueue()
    c.r._post("take", "PC", c.r.take_)
    c.r.pump()
    c.talk("시험 중이에요.")


def _left(c):
    c.r._post("leave", "moved", "", test_call_room.queue.SimpleQueue())
    c.r.pump()


def _vanished(c):
    c.alive = False
    c.pass_(200)


@pytest.mark.parametrize("way", [_done, _mark_no, _mark_never, _failed, _failed_midway, _stop_silent, _stop_speaking, _engine_lost, _hung_up,
                                 _hung_up_speaking, _hung_up_talking, _taken, _left, _vanished], ids=lambda f: f.__name__.strip("_"))
def test_words_that_were_not_a_request_are_carried_once_later(real, way):
    c = real()
    c.hear(Q)
    assert c.lines() == [(Q, "undecided")]
    way(c)
    if way is not _done:
        c.act("end")
    c.pass_(1)
    assert {h for _t, h in c.lines() + c.lines("call")} == {""}
    bodies = [c.write("하나"), c.write("둘")]
    for text, _h in c.lines() + c.lines("call"):
        assert [b.count(f": {text}\n") for b in bodies] == [1, 0], text


def test_words_waiting_behind_an_answer_are_carried_after_hanging_up(real):
    c = real(**{"call.barge": "tap"})
    c.hear(Q)
    c.talk("시험 중이에요.")
    c.hear("몇 개 남았어")
    assert c.lines() == [(Q, ""), ("몇 개 남았어", "undecided")]
    c.act("end")
    body = c.write()
    assert body.count(Q) == body.count("몇 개 남았어") == 1


def test_a_request_waiting_at_hangup_still_goes_with_its_words(real):
    """끊은 뒤에도 기다리는 맡기기는 제 때에 나가고, 그 전에 나간 글에는 안 실린다."""
    c = real()
    first(c)
    c.pass_(3)
    c.act("end")
    assert "시험" not in c.write()
    c.pass_(10)
    assert [p.count(A) for p in c.posts] == [0, 1] and c.posts[1].count("시험을 돌려 달라고 할게요.") == 1 and c.r.over


# ── 콘솔이 죽는다 ──
def test_a_crash_at_any_moment_neither_loses_nor_ships_words_wrongly(real):
    """어느 쓰기 뒤에 죽어도, 다시 뜬 뒤 모든 말은 이미 실렸거나, 다음 글에 실리거나, 거둔 것이다. 거둔 말은 거둔 뒤로 안 실린다."""
    c = real()
    c.hear(Q)
    c.talk("시험 중이에요.")
    c.pass_(5)
    first(c)
    c.pass_(5.5)
    c.say_over(B)
    c.talk("네, 전할게요.", BACK, hand=True)
    c.pass_(3)
    c.hear("취소해")
    c.pass_(12)
    c.act("end")
    c.pass_(1)
    assert len(c.store.dead) > 12
    for rows in c.store.dead:
        assert not [r for r in rows if r[2] in ("undecided", "hold")]
        assert not [r for r in rows if not r[3] and r[2] != "dropped"]
        assert not [r for r in rows if r[2] == "dropped" and r[3]]
    assert any(B in r[1] and r[2] == "dropped" for r in c.store.dead[-1])


@pytest.mark.parametrize("held", [True, False], ids=["기다리는 맡기기", "정하는 중인 말"])
def test_a_locked_record_does_not_bring_cancelled_words_back(real, held):
    """거둔 것을 적는 쓰기가 한 번 져도, 통화를 닫거나 콘솔이 다시 뜨며 그 말이 도로 풀리지 않는다."""
    c = real()
    c.hear(B)
    if held:
        c.talk("네, 전할게요.", hand=True)
        c.pass_(3)
    real_set, lost = c.store.set, []

    def locked(no, **cells):
        if cells.get("hand") == "dropped" and not lost:
            lost.append(1)
            raise sqlite3.OperationalError("database is locked")
        real_set(no, **cells)
    c.store.set = locked
    c.hear("취소해")
    c.act("end")
    calllog.sweep(c.conn)
    assert lost and (B, "dropped") in c.lines() and B not in c.write()


def test_a_locked_record_while_deciding_does_not_lose_the_words(real, monkeypatch):
    """푸는 쓰기가 한 번 지면 다시 하고, 끝내 못 풀었으면 통화를 닫을 때 풀린다."""
    c = real()
    c.hear(Q)
    real_set, n = c.store.set, []

    def locked(no, **cells):
        if cells.get("hand") == "":
            n.append(1)
            raise sqlite3.OperationalError("database is locked")
        real_set(no, **cells)
    c.store.set = locked
    c.talk("시험 중이에요.")
    c.pass_(5)
    assert len(n) == 2 and c.lines() == [(Q, "undecided")]
    c.act("end")
    assert c.lines() == [(Q, "")]
