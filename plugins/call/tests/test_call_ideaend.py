"""아이디어 통화를 걸고, 끝나면 옮기고, 꺼졌다 켜지면 이어 옮긴다(이슈 #20896 작업 7) — 진짜 방과 진짜 기록에 가짜 엔진, 통화 담당, 다시 듣기, 아이디어 저장소."""
import json
import os
import sqlite3
import sys
import threading
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_idea  # noqa: E402
import call_idearoom  # noqa: E402
import calllog  # noqa: E402
import coord  # noqa: E402
import defaults  # noqa: E402
import plugin_registry  # noqa: E402
import test_call_plugin as base  # noqa: E402
import tracker  # noqa: E402
from test_call_plugin import conn, plugin, until  # noqa: E402,F401
from test_call_room import ogg  # noqa: E402
from tests.helpers import new_issue  # noqa: E402

LONG = "하루에 결정 카드를 다섯 개만 보여 주고 나머지는 저녁에 한꺼번에 보면 좋겠어. 아침에는 머리가 안 돌아가거든."
HELLO = ("call", "네, 듣고 있어요.")


class Door:
    """`idea_call` 대역. 같은 열쇠면 같은 항목, 지운 것은 다시 안 만들고, 정리에 든 글은 안 고친다."""

    least = 50

    def __init__(self):
        self.items, self.gone, self.did, self.fail = {}, set(), [], set()

    def _try(self, name):
        self.did.append(name)
        if name in self.fail:
            raise OSError("못 적는다")

    def keep(self, call):
        self._try("keep")
        rid = "r:" + call["key"]
        if rid in self.gone or not any(ln["who"] == "me" for ln in call["lines"]):
            return ""
        self.items.setdefault(rid, {**call, "tidied": 0})
        return rid

    def amend(self, rid, lines, whole=False):
        self._try("amend")
        if rid not in self.items or self.items[rid]["tidied"] or (self.items[rid]["whole"] and not whole):
            return False
        self.items[rid]["whole"] = whole
        self.items[rid]["lines"] = lines
        return True

    def tidy(self, rid):
        self._try("tidy")
        if rid not in self.items:
            return {"why": "gone", "say": ""}
        self.items[rid]["tidied"] += 1
        return {"mid": "m1"}

    def delete(self, rid):
        del self.items[rid]
        self.gone.add(rid)

    def said(self):
        return [[(ln["who"], ln["text"]) for ln in i["lines"]] for i in self.items.values()]


class Engine(base.Engine):
    def open(self, opts, on):
        super().open(opts, on)
        self.on = on
        on({"t": "ready"}, b"")

    def say(self, id, i, _text):
        self.on({"t": "sound", "id": id, "i": i}, ogg(0.5))

    def cut(self, _since):
        pass

    def fetch(self, us):
        self.on({"t": "pcm", "u": list(us)}, b"pcm")

    def forget(self, us):
        pass


class Brain:
    """첫마디에는 인사를, 뒤에는 잠자코 있는다."""
    made = []

    def __init__(self, model, **kw):
        self.model, self.kw, self.n = model, kw, 0
        Brain.made.append(self)

    def ask(self, _sheet, _q, _on_s, on_done, _on_look=None):
        self.n += 1
        on_done(self.n, "네, 듣고 있어요." if self.n == 1 else call_idea.SILENT, "", None)
        return self.n

    def drop(self, n):
        pass

    def close(self):
        pass


class Again:
    def __init__(self):
        self.ears, self.did = [], []

    def warm(self):
        self.did.append("warm")

    def hear(self, key, _pcm, _hint, on_text):
        self.ears.append(lambda text: on_text(key, text))

    def close(self):
        self.did.append("close")


class Rig:
    def __init__(self, mp, door):
        self.ahead, self.door, self.engine, self.again = 0.0, door, Engine(), Again()
        self.issue_rooms = []
        mp.setattr(plugin.call_again, "installed", lambda: True)
        self.calls = self.console()

    def clock(self):
        return time.monotonic() + self.ahead

    def console(self):
        """콘솔 하나. 다시 부르면 다시 켜진 것이다."""
        def idea_room(*a, **kw):
            return call_idearoom.IdeaRoom(*a, clock=self.clock, **kw)

        def room(iid, who, device, **kw):
            kw["judge"] = None
            self.issue_rooms.append(plugin.call_room.Room(iid, who, device, clock=self.clock, **kw))
            return self.issue_rooms[-1]
        return plugin.Calls(engine=self.engine, brain=Brain, again=self.again, world=base.World, judge=lambda: None, room=room, idea_room=idea_room)

    def dial(self, **kw):
        got = self.calls.start(0, None, "폰", idea=True, **kw)
        if "call" in got:
            self.calls._room._post("link", got["call"], 1)          # 화면이 내려받기를 이었다. 안 이으면 첫마디가 안 나간다
            until(lambda: self.calls._room.s == "speak")
            until(self._heard)
        return got

    def _heard(self):
        """첫마디를 다 들었나. 문장이 하나씩 나가니 시계도 조금씩 민다."""
        self.ahead += 0.3
        time.sleep(0.02)
        return self.calls._room.s in ("listen", "quiet")

    def say(self, text, u=1):
        """말 하나가 표에 적힐 때까지."""
        n = len(self.lines())
        self.engine.on({"t": "voice", "on": True}, b"")
        self.engine.on({"t": "part", "text": text}, b"")
        self.engine.on({"t": "voice", "on": False}, b"")
        self.engine.on({"t": "end", "text": text, "u": u}, b"")
        until(lambda: len(self.lines()) > n and self.lines()[-1]["way"])

    @staticmethod
    def lines():
        c = tracker.connect()
        try:
            return [dict(r) for r in c.execute("SELECT * FROM issue_call_line ORDER BY id")]
        finally:
            c.close()

    @staticmethod
    def rows():
        c = tracker.connect()
        try:
            return [dict(r) for r in c.execute("SELECT * FROM issue_call ORDER BY id")]
        finally:
            c.close()

    def settled(self):
        until(lambda: not self.calls._ideas)


@pytest.fixture
def door(monkeypatch):
    d = Door()
    monkeypatch.setitem(plugin_registry.PROVIDERS, "idea_call", d)
    return d


@pytest.fixture
def rig(conn, door, monkeypatch):           # noqa: F811
    Brain.made.clear()
    base.World.made.clear()
    r = Rig(monkeypatch, door)
    yield r
    if r.calls._room is not None:
        r.calls._room.leave("user")
    for hear in r.again.ears:
        hear(None)
    r.settled()


def feed(rig, cid, after=0):
    return [json.loads(x) for x in rig.calls.down(cid, after)]


def put(conn, key, value):           # noqa: F811
    tracker.setting_set(conn, key, value)


class Finder:
    """`call_find.Finder` 대역 — 맡기면 바로 하나를 찾아 준다."""
    made, fail = [], False

    def __init__(self, level, ideas=None):
        if Finder.fail:
            raise OSError("저장소 표를 못 읽었다")
        self.level, self.ideas, self.names, self.closed = level, ideas, ["관제소"] if level == "code" else [], 0
        Finder.made.append(self)

    def warm(self):
        pass

    def clean(self, words):
        return words

    def ask(self, words, repo, asked, on_find):
        on_find({"id": 1, "s": "done", "q": words, "repo": repo, "asked": asked, "text": "", "miss": "",
                 "rows": [{"kind": "이슈", "title": "#12 막힌 이슈", "href": "/issues/12", "text": ""}]})
        return 1

    def close(self):
        self.closed += 1


@pytest.fixture
def finder(rig):
    Finder.made.clear()
    Finder.fail = False
    rig.calls._finder = Finder
    return Finder


# ── 찾기와 이어 가기(판 2) ──
SEEDED = {"ref": "r1", "kind": "rec", "line": "오늘 13:10 녹음", "head": "카드를 다섯 개만 본다."}


def seedable(door, **other):
    door.seed = lambda ref: {**{"ref": ref, "kind": "rec", "line": "오늘 13:10 녹음", "text": "카드를 다섯 개만 본다."}, **other}


@pytest.mark.parametrize("level", ["code", "issues"])
def test_looking_follows_the_setting(conn, rig, door, finder, level):           # noqa: F811
    put(conn, "idea.find", level)
    door.search = lambda words: []
    rig.dial()
    (made,), (brain,) = finder.made, Brain.made
    assert made.level == level and made.ideas is door.search and rig.calls._room.finder is made
    assert brain.kw["system"] == call_idea.system("아르고", "normal", level, made.names) and brain.kw["tail"] == call_idea.FIND_TAIL


def test_a_finder_that_cannot_be_made_leaves_a_call_that_does_not_look(rig, finder):
    finder.fail = True
    assert "call" in rig.dial()
    assert rig.calls._room.finder is None and Brain.made[0].kw["tail"] == call_idea.TAIL


def test_a_door_without_search_or_seed(rig, door, finder):
    assert rig.dial(seed="r1") == {"error": "seed", "why": plugin.WHY_NOSEED}
    rig.dial()
    assert finder.made[0].ideas is None


def test_a_call_from_a_text_carries_it_everywhere(conn, rig, door, finder, monkeypatch):           # noqa: F811
    seedable(door)
    door.search = lambda words: [{"title": "이것", "href": "/thoughts#r1", "text": ""}, {"title": "통화", "href": "/thoughts/call/r1", "text": ""}, {"title": "딴것", "href": "/thoughts#r12", "text": ""}]
    got = rig.dial(seed="r1")
    assert got == {"call": rig.calls._room.cid, "idea": True, "seed": SEEDED, "mute_tone": "8"} and rig.calls.now()["seed"] == SEEDED
    assert [r["title"] for r in finder.made[0].ideas("말")] == ["딴것"]           # 이어 가는 그 글은 찾은 것이 아니다
    assert rig.rows()[0]["seed"] == "r1"
    monkeypatch.setattr(Brain, "ask", lambda self, _s, _q, _o, done, _l=None: done(1, "[듣기]\n[찾기] 막힌 이슈", "", None) or 1)
    rig.say(LONG)
    until(lambda: rig.calls._room.finds)
    hang_up(rig)
    rig.settled()
    (item,) = door.items.values()
    assert item["seed"] == "r1" and item["finds"] == [{"title": "#12 막힌 이슈", "href": "/issues/12"}] and finder.made[0].closed == 1


def test_a_call_from_nothing_has_an_empty_seed(rig, door, finder):
    rig.dial()
    rig.say(LONG)
    hang_up(rig)
    rig.settled()
    (item,) = door.items.values()
    assert item["seed"] == "" and item["finds"] == []


def test_a_restart_keeps_the_seed(conn, rig, door, monkeypatch):           # noqa: F811
    cid = calllog.open_call(conn, calllog.IDEA, None, "폰", seed="r1")
    calllog.add_line(conn, cid, "me", LONG)
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    rig.console().now()
    assert [i["seed"] for i in door.items.values()] == ["r1"]


def _broken(ref):
    raise OSError(ref)


@pytest.mark.parametrize("solve, why", [(lambda ref: {"why": "이미 이슈가 됐다"}, "이미 이슈가 됐다"), (_broken, plugin.WHY_UNREAD),
                                        (lambda ref: {"ref": ref, "kind": "rec", "line": "", "text": "ghp_" + "a1B2c3D4e5F6" * 3}, plugin.WHY_UNREAD)])
def test_a_text_that_cannot_be_gone_on_from_leaves_the_running_call_alone(rig, door, finder, solve, why, capsys):
    rig.dial()
    room = rig.calls._room
    door.seed = solve
    assert rig.calls.start(0, None, "폰", take=True, idea=True, seed="r1") == {"error": "seed", "why": why}
    assert rig.calls._room is room and not room.ended and "r1" not in capsys.readouterr().err


def test_only_the_same_text_is_the_same_call(rig, door, finder):
    seedable(door)
    first = rig.dial(seed="r1")
    assert rig.calls.start(0, None, "노트북", idea=True, seed="r1")["other"]["seed"] == SEEDED
    door.seed = _broken                                                     # 하던 통화를 옮겨 받는 데는 글이 없어도 된다
    moved = rig.calls.start(0, None, "노트북", take=True, idea=True, seed="r1")
    assert moved["seed"] == SEEDED and moved["call"] != first["call"] and not rig.calls._room.ended
    seedable(door)
    room = rig.calls._room
    other = rig.calls.start(0, None, "노트북", take=True, idea=True, seed="r2")
    assert room.ended == "moved" and other["seed"]["ref"] == "r2" and rig.calls._room is not room
    room = rig.calls._room
    plain = rig.calls.start(0, None, "노트북", take=True, idea=True)
    assert room.ended == "moved" and "seed" not in plain and "seed" not in rig.calls.now()


# ── 걸기 ──
def test_an_idea_call_starts_without_an_issue(conn, rig, monkeypatch):           # noqa: F811
    for name in ("callhand", "call_look", "call_brain"):
        monkeypatch.setattr(plugin, name, None)             # 부르면 진다
    monkeypatch.setattr(plugin, "_closed", None)
    monkeypatch.setattr(plugin, "_Watch", None)
    put(conn, "idea.model", "sonnet")
    put(conn, "idea.talk", "less")
    put(conn, "idea.find", "off")
    got = rig.dial()
    assert got == {"call": rig.calls._room.cid, "idea": True, "mute_tone": "8"}
    (brain,) = Brain.made
    assert brain.model == "sonnet" and brain.kw == {"system": call_idea.system("아르고", "less"), "tail": call_idea.TAIL, "plain": True}
    assert rig.calls._room.finder is None
    now = rig.calls.now()
    assert (now["iid"], now["idea"], now["device"]) == (0, True, "폰") and "left" not in now
    assert base.World.made == [] and rig.rows()[0]["issue_id"] == calllog.IDEA
    assert rig.calls._room.least == 50 and rig.calls._room.again is rig.again


def test_an_idea_call_is_refused_without_the_engine_or_the_place(rig, monkeypatch):
    monkeypatch.delitem(plugin_registry.PROVIDERS, "idea_call")
    assert rig.calls.start(0, None, "폰", idea=True) == {"error": "noidea", "why": plugin.WHY_NOIDEA}
    monkeypatch.setattr(plugin.call_engine, "installed", lambda: False)
    assert rig.calls.start(0, None, "폰", idea=True)["error"] == "off"
    assert rig.calls._room is None and rig.rows() == [] and rig.engine.did == []


@pytest.mark.parametrize("setting,installed", [("off", True), ("on", False)])
def test_hearing_again_needs_the_setting_and_the_model(conn, rig, monkeypatch, setting, installed):           # noqa: F811
    put(conn, "call.again", setting)
    monkeypatch.setattr(plugin.call_again, "installed", lambda: installed)
    rig.dial()
    assert rig.calls._room.again is None


def test_a_room_that_could_not_be_made_leaves_nothing_behind(rig, monkeypatch):
    monkeypatch.setattr(rig.calls, "_make_idea", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        rig.calls.start(0, None, "폰", idea=True)
    assert rig.calls._ideas == [] and rig.calls._room is None


# ── 자리 ──
def test_busy_says_it_is_an_idea_call(conn, rig):           # noqa: F811
    rig.dial()
    iid = new_issue(conn, "가")
    for got in (rig.calls.start(0, None, "데스크톱", idea=True), rig.calls.start(iid, None, "데스크톱")):
        secs = got["other"].pop("secs")
        assert got["error"] == "busy" and got["other"] == {"device": "폰", "iid": 0, "idea": True} and secs >= 1


def test_take_moves_the_idea_call_to_this_device(rig):
    old = rig.dial()["call"]
    rig.say("첫 말이에요")
    got = rig.calls.start(0, None, "데스크톱", take=True, idea=True)
    assert got["idea"] and got["call"] != old and len(Brain.made) == 1 and rig.calls.now()["device"] == "데스크톱"
    end = feed(rig, old)[-1]
    assert (end["t"], end["why"]) == ("end", "moved") and "idea" not in end           # 앞 기기는 아이디어의 번호를 모른다. 통화가 안 끝났다
    assert rig.calls.act(old, "end", {"why": "net"}) == {"ok": True, "why": ""} and rig.calls.now() is not None


@pytest.mark.parametrize("first_idea", [True, False])
def test_take_between_an_issue_and_an_idea_call_ends_the_old_one(conn, rig, door, first_idea):           # noqa: F811
    iid = new_issue(conn, "가")
    if first_idea:
        old = rig.dial()["call"]
        rig.say(LONG)
        new = rig.calls.start(iid, None, "데스크톱", take=True)
    else:
        old = rig.calls.start(iid, None, "폰")["call"]
        new = rig.dial(take=True)
    assert new["call"] != old and new.get("idea") is (None if first_idea else True)
    end = feed(rig, old)[-1]
    assert (end["why"], end["text"]) == ("moved", plugin.WHY_NEW)
    assert rig.calls.now()["iid"] == (iid if first_idea else 0)
    if first_idea:                  # 사람이 눌러 끝낸 것이다. 바로 정리한다
        for hear in rig.again.ears:
            hear(None)
        rig.settled()
        assert door.said() == [[HELLO, ("me", LONG)]] and door.did.count("tidy") == 1 and end["idea"] in door.items


@pytest.mark.parametrize("idea", [True, False])
@pytest.mark.parametrize("take", [True, False])
def test_a_new_call_finishes_the_one_standing_in_its_ten_seconds(conn, rig, door, idea, take):           # noqa: F811
    put(conn, "call.again", "off")
    iid = new_issue(conn, "가")
    old = rig.dial()["call"]
    rig.say(LONG)
    assert rig.calls.act(old, "end", {})["ok"] and rig.calls.now()["left"] == 10
    new = rig.dial(take=take) if idea else rig.calls.start(iid, None, "폰", take=take)
    assert new["call"] != old and rig.calls.now()["call"] == new["call"] and "left" not in rig.calls.now()
    until(lambda: door.said() == [[HELLO, ("me", LONG)]])
    until(lambda: len(rig.calls._ideas) == int(idea))
    assert door.did == ["keep", "tidy"] and feed(rig, old)[-1]["why"] == "user"           # 사람이 끝낸 통화다. 정리도 한다
    until(lambda: len(rig.rows()) == 1)         # 새 통화의 줄은 그 방의 갈래가 적는다
    assert rig.engine.did.count("close") == 1 and rig.engine.did[-1] == "open"


def test_a_call_placed_just_after_the_end_waits_for_the_seat(rig, door):
    """끝난 통화는 청한 소리가 올 때까지 자리를 쥔다. 그사이에 건 통화가 「다른 통화가 이어진다」를 받으면 안 된다."""
    rig.engine.fetch = lambda us: None
    old = rig.dial()["call"]
    rig.say(LONG)
    rig.calls.act(old, "end", {"why": "hidden"})
    assert rig.calls._room is not None and rig.calls._room.ended
    assert rig.dial()["call"] != old
    until(lambda: len(rig.calls._ideas) == 1)
    assert door.said() == [[HELLO, ("me", LONG)]]


def test_a_new_call_while_the_old_one_is_still_listening_again(conn, rig, door):           # noqa: F811
    """다시 듣기와 엔진은 둘이 함께 쓴다. 앞 통화의 마무리가 새 통화의 것을 닫으면 안 되고, 뒤늦은 글은 앞 통화로 간다."""
    first = rig.dial()["call"]
    rig.say(LONG)
    rig.calls.act(first, "end", {})
    rig.ahead += 11
    until(lambda: rig.calls._room is None and door.items)
    (rid,) = door.items
    assert rig.calls.hearing(rid) == "hear" and "tidy" not in door.did
    second = rig.dial()["call"]
    rig.say("둘째 통화의 첫 말이고 이것도 쉰 글자는 넘어야 정리가 되니까 조금 더 길게 말해 둔다. 이만하면 됐다.")
    at = len(rig.engine.did), len(rig.again.did)
    rig.again.ears[0]("다시 들은 " + LONG)
    until(lambda: len(rig.calls._ideas) == 1)
    assert door.items[rid]["tidied"] == 1 and door.said()[0] == [HELLO, ("me", "다시 들은 " + LONG)] and rig.calls.hearing(rid) == ""
    assert (len(rig.engine.did), len(rig.again.did)) == at and rig.calls.now()["call"] == second      # 새 통화의 엔진과 다시 듣기는 그대로다
    assert [r["id"] for r in rig.rows()] == [2]
    rig.calls.act(second, "end", {})
    rig.ahead += 11
    until(lambda: rig.calls._room is None)
    rig.again.ears[1](None)
    rig.settled()
    assert [i["tidied"] for i in door.items.values()] == [1, 1] and rig.rows() == [] and rig.lines() == []


# ── 끝난 뒤 ──
def test_the_end_keeps_waits_amends_tidies_and_then_drops(rig, door):
    cid = rig.dial()["call"]
    rig.say(LONG)
    rig.say("그리고 급한 것은 바로", u=2)
    rig.calls.act(cid, "end", {})
    assert door.items == {}                     # 10초 동안은 아무 데도 안 생긴다
    rig.ahead += 11
    end = feed(rig, cid)[-1]
    (rid,) = door.items
    assert (end["why"], end["idea"]) == ("user", rid) and door.did == ["keep"] and rig.calls.hearing(rid) == "hear"
    item = door.items[rid]
    assert (item["device"], item["name"], item["why"]) == ("폰", "아르고", "user") and abs(item["at"] - time.time()) < 60 and item["secs"] < 60
    rig.again.ears[1]("그리고 급한 건 바로")
    time.sleep(0.15)
    assert door.did == ["keep"]                 # 하나가 아직이다
    rig.again.ears[0](None)
    rig.settled()
    assert door.did == ["keep", "amend", "tidy"] and rig.rows() == [] and rig.lines() == []
    assert door.said() == [[HELLO, ("me", LONG), ("me", "그리고 급한 건 바로")]]
    assert rig.calls.act(cid, "end", {"why": "net"}) == {"ok": True, "why": ""}           # 그친 화면이 돌아와도 410 이 아니다
    assert feed(rig, cid)[-1]["idea"] == rid


@pytest.mark.parametrize("why,wish,tidied", [("idle", "tidy", 1), ("long", "tidy", 1), ("moved", "tidy", 1), ("moved", "keep", 0), ("user", "keep", 0), ("net", "tidy", 0), ("gone", "tidy", 0),
                                             ("hidden", "tidy", 0), ("engine", "tidy", 0), ("off", "tidy", 0)])
def test_only_the_ends_the_person_knows_are_tidied(conn, rig, door, why, wish, tidied):           # noqa: F811
    put(conn, "idea.end", wish)
    put(conn, "call.again", "off")
    rig.dial()
    rig.say(LONG)
    rig.calls._room.leave(why)
    rig.settled()
    (item,) = door.items.values()
    assert (item["why"], item["tidied"]) == (why, tidied) and rig.rows() == [] and "amend" not in door.did


def test_a_call_without_my_words_leaves_nothing(rig, door):
    cid = rig.dial()["call"]
    until(lambda: rig.lines())
    rig.calls.act(cid, "end", {})
    rig.settled()
    assert feed(rig, cid)[-1]["idea"] == "" and door.items == {} and rig.rows() == [] and rig.lines() == []


def test_an_item_deleted_while_listening_again_does_not_come_back(rig, door):
    cid = rig.dial()["call"]
    rig.say(LONG)
    rig.calls.act(cid, "end", {"why": "hidden"})
    until(lambda: door.items and rig.calls._room is None)
    door.delete(next(iter(door.items)))
    rig.again.ears[0]("다시 들은 말")
    rig.settled()
    assert door.items == {} and rig.rows() == []
    assert rig.calls.now() is None and door.items == {}


def test_a_failed_tidy_leaves_the_item(rig, door):
    door.fail = {"tidy"}
    cid = rig.dial()["call"]
    rig.say(LONG)
    rig.calls.act(cid, "end", {})
    rig.ahead += 11
    until(lambda: rig.again.ears and door.items)
    rig.again.ears[0](None)
    rig.settled()
    assert door.said() == [[HELLO, ("me", LONG)]] and rig.rows() == []


def test_a_failed_amend_is_mended_at_the_next_start(rig, door, monkeypatch, capsys):
    """다시 들은 글은 표에만 있다. 항목을 못 고쳤는데 표를 지우면 그 글이 없어진다."""
    door.fail = {"amend"}
    cid = rig.dial()["call"]
    rig.say(LONG)
    rig.calls.act(cid, "end", {"why": "hidden"})
    until(lambda: rig.again.ears and door.items)
    rig.again.ears[0]("다시 들은 " + LONG)
    rig.settled()
    assert door.said() == [[HELLO, ("me", LONG)]] and len(rig.rows()) == 1
    door.fail = set()
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    rig.calls = rig.console()
    rig.calls.available()
    assert door.said() == [[HELLO, ("me", "다시 들은 " + LONG)]] and rig.rows() == []
    assert LONG not in capsys.readouterr().err


@pytest.mark.parametrize("broken", ["keep", "close"])
def test_words_stay_when_they_could_not_be_moved(rig, door, monkeypatch, capsys, broken):
    """옮기는 것이나 통화를 닫는 것이 졌다. 줄이 남아 다시 켜진 콘솔이 옮긴다."""
    rig.dial()
    rig.say(LONG)
    if broken == "keep":
        door.fail = {"keep"}
    else:
        real = calllog.close_call
        monkeypatch.setattr(calllog, "close_call", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    cid = rig.calls._room.cid
    rig.calls._room.leave("user")
    for hear in rig.again.ears:
        hear(None)
    rig.settled()
    assert feed(rig, cid)[-1]["idea"] == "" and door.items == {} and len(rig.lines()) == 2
    if broken == "close":
        monkeypatch.setattr(calllog, "close_call", real)
    door.fail = set()
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    rig.calls = rig.console()
    assert rig.calls.now() is None
    assert door.said() == [[HELLO, ("me", LONG)]] and rig.rows() == [] and door.did[-1] != "tidy"
    assert LONG not in capsys.readouterr().err


def test_the_place_switched_off_during_the_call_gets_the_words_when_it_is_back(rig, door, monkeypatch):
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    rig.calls.available()
    rig.dial()
    rig.say(LONG)
    monkeypatch.delitem(plugin_registry.PROVIDERS, "idea_call")
    cid = rig.calls._room.cid
    rig.calls._room.leave("user")
    for hear in rig.again.ears:
        hear(None)
    rig.settled()
    assert feed(rig, cid)[-1]["idea"] == "" and rig.calls.now() is None and len(rig.lines()) == 2
    monkeypatch.setitem(plugin_registry.PROVIDERS, "idea_call", door)
    assert rig.calls.now() is None
    assert door.said() == [[HELLO, ("me", LONG)]] and rig.rows() == []


# ── 적다가 질 때 ──
LOCKED = sqlite3.OperationalError("database is locked")
SECOND = "아침에는 급한 것 둘이면 된다."


def fails(monkeypatch, name, when):
    """`calllog.<name>` 이 `when(몇 번째 부름)` 이면 진다."""
    real, n = getattr(calllog, name), [0]

    def job(*a, **kw):
        n[0] += 1
        if when(n[0]):
            raise LOCKED
        return real(*a, **kw)
    monkeypatch.setattr(calllog, name, job)
    return n


def hang_up(rig, *exact):
    """10초를 지나 끝나고 다시 듣기까지 끝난다 → `end` 줄."""
    cid = rig.calls._room.cid
    rig.calls.act(cid, "end", {})
    rig.ahead += 11
    until(lambda: rig.calls._room is None)
    for i, hear in enumerate(rig.again.ears):
        hear(exact[i] if i < len(exact) else None)
    rig.settled()
    return feed(rig, cid)[-1]


def speak(rig, *said):
    """표에 적히기를 기다리지 않고 말한다."""
    for u, text in enumerate(said, 1):
        rig.engine.on({"t": "voice", "on": True}, b"")
        rig.engine.on({"t": "part", "text": text}, b"")
        rig.engine.on({"t": "voice", "on": False}, b"")
        rig.engine.on({"t": "end", "text": text, "u": u}, b"")
        until(lambda u=u: sum(ln.who == "me" for ln in rig.calls._room.talk) == u)
        time.sleep(0.05)


@pytest.mark.parametrize("name, when", [("open_call", lambda n: n == 1), ("open_call", lambda n: n < 4), ("add_line", lambda n: n == 2), ("add_line", lambda n: n in (3, 4)),
                                        ("add_line", lambda n: n < 99), ("set_line", lambda n: n < 99), ("close_call", lambda n: n == 1)])
def test_a_write_that_failed_loses_no_words(rig, door, monkeypatch, name, when):
    """걸 때, 한 줄, 모든 줄, 상태 — 어느 쓰기가 져도 말은 차례대로 한 번만 남는다."""
    fails(monkeypatch, name, when)
    rig.dial()
    speak(rig, LONG, SECOND)
    end = hang_up(rig)
    (rid,) = door.items
    assert door.said() == [[HELLO, ("me", LONG), ("me", SECOND)]] and (end["idea"], end["kept"]) == (rid, "item")
    assert door.items[rid]["tidied"] == 1 and rig.rows() == [] and rig.lines() == []


def test_words_reach_the_item_even_if_the_table_never_opens(rig, door, monkeypatch):
    """표가 끝내 안 열리면 방의 기억에서 바로 옮긴다. 다시 들은 글도 그렇다."""
    for name in ("open_call", "rewrite", "close_call", "drop_idea"):
        fails(monkeypatch, name, lambda _n: True)
    rig.dial()
    speak(rig, LONG, SECOND)
    assert hang_up(rig, "다시 들은 " + LONG)["kept"] == "item"
    assert door.said() == [[HELLO, ("me", "다시 들은 " + LONG), ("me", SECOND)]] and door.did == ["keep", "amend", "tidy"]


@pytest.mark.parametrize("late", [False, True])
def test_a_restart_never_puts_the_torn_rows_over_the_whole_words(rig, door, monkeypatch, late):
    """표에 덜 적힌 통화를 기억에서 옮기고 표의 줄을 못 지운 채 다시 켜진다. 정리 안 한 항목이라 고칠 수는 있지만, 남은 줄이 더 모자라다.
    `late` 는 옮긴 뒤 다시 들은 글을 표에 못 적은 통화다."""
    fails(monkeypatch, "set_line" if late else "add_line", lambda n: n > (1 if late else 2))
    for name in ("rewrite", "drop_idea"):
        fails(monkeypatch, name, lambda n: n < 3)
    door.tidy = lambda _rid: {"why": "launch", "say": ""}
    rig.dial()
    speak(rig, LONG, SECOND)
    hang_up(rig, "다시 들은 " + LONG)
    whole = [[HELLO, ("me", "다시 들은 " + LONG), ("me", SECOND)]]
    assert door.said() == whole and len(rig.rows()) == 1
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    rig.calls = rig.console()
    rig.calls.available()
    assert door.said() == whole and rig.rows() == []


def test_the_key_stays_the_same_however_late_the_call_is_opened(rig, door, monkeypatch):
    """열쇠가 시작한 때에서 나온다. 늦게 연 때를 적으면, 옮기고 줄을 못 지운 통화가 다시 켜질 때 둘이 된다."""
    now = ["2027-01-01T09:00:00"]
    monkeypatch.setattr(tracker, "_now", lambda: now[0])
    fails(monkeypatch, "open_call", lambda n: n < 3)
    fails(monkeypatch, "drop_idea", lambda n: n < 3)
    rig.dial()
    now[0] = "2027-01-01T09:00:40"
    speak(rig, LONG)
    hang_up(rig)
    assert [r["started"] for r in rig.rows()] == ["2027-01-01T09:00:00"]
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    rig.calls = rig.console()
    rig.calls.available()
    (item,) = door.items.values()
    assert item["secs"] == 40 and rig.rows() == [] and door.said() == [[HELLO, ("me", LONG)]]


def test_a_real_lock_while_dialing(rig, door, monkeypatch):
    """진짜 잠금. 진 쓰기를 되돌리지 않으면 그 연결은 잠금이 풀린 뒤에도 계속 진다."""
    monkeypatch.setattr(tracker, "BUSY_TIMEOUT_SEC", 0.1)
    other = sqlite3.connect(tracker.DB_PATH, isolation_level=None, check_same_thread=False)
    other.execute("BEGIN IMMEDIATE")
    other.execute("INSERT INTO issue_call(issue_id, started, updated) VALUES(99, '', '')")
    threading.Timer(1.2, lambda: other.execute("COMMIT")).start()
    rig.dial()
    speak(rig, LONG)
    time.sleep(1.3)
    assert hang_up(rig)["kept"] == "item"
    other.execute("DELETE FROM issue_call WHERE issue_id=99")
    other.close()
    assert door.said() == [[HELLO, ("me", LONG)]] and rig.rows() == []


@pytest.mark.parametrize("broken, kept", [(("keep",), "held"), (("keep", "lines"), "lost"), (("off",), "off"), (("off", "lines"), "lost"), (("silent",), "none")])
def test_the_end_line_says_what_became_of_the_words(rig, door, monkeypatch, broken, kept):
    """남았다는 말은 표에 다 적혔을 때만 한다."""
    if "lines" in broken:
        fails(monkeypatch, "add_line", lambda n: n > 1)
        fails(monkeypatch, "rewrite", lambda _n: True)
    rig.dial()
    if "silent" not in broken:
        speak(rig, LONG)
    door.fail = {"keep"} if "keep" in broken else set()
    if "off" in broken:
        monkeypatch.delitem(plugin_registry.PROVIDERS, "idea_call")
    end = hang_up(rig)
    assert (end["idea"], end["kept"]) == ("", kept) and door.items == {}


def test_a_keep_that_failed_is_tried_once_more_without_a_restart(rig, door, monkeypatch):
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    rig.calls.available()
    rig.dial()
    speak(rig, LONG)
    door.fail = {"keep"}
    assert hang_up(rig)["kept"] == "held"
    door.fail = set()
    rig.calls.now()
    assert door.said() == [[HELLO, ("me", LONG)]] and rig.rows() == []


def test_the_waiting_sound_settings_reach_an_idea_call_too(conn, rig):         # noqa: F811
    put(conn, "call.wait", "quiet")
    put(conn, "call.hold_tone", "off")
    rig.dial()
    assert (rig.calls._room.ring_late, rig.calls._room.tone) == (False, "")


# ── 읽을 계정을 모른다 ──
@pytest.mark.parametrize("reads, tidied", [(lambda: True, 1), (lambda: False, 0), (lambda: 1 / 0, 0)])
def test_nobody_to_read_means_keeping_only(rig, door, reads, tidied):
    """화면이 「끝나면 남기기만 한다 · 읽을 계정을 모른다」라고 했다. 끝내는 말도 끝난 뒤의 일도 그 판단 하나를 따른다."""
    door.reads = reads
    cid = rig.dial()["call"]
    speak(rig, LONG)
    hang_up(rig)
    (item,) = door.items.values()
    assert [x["how"] for x in feed(rig, cid) if x["t"] == "park"] == ["tidy" if tidied else "keep"]
    assert (item["tidied"], item["unread"]) == (tidied, not tidied) and rig.rows() == []


def test_the_setting_to_keep_is_not_told_as_an_unknown_reader(conn, rig, door):           # noqa: F811
    put(conn, "idea.end", "keep")
    door.reads = lambda: False
    rig.dial()
    speak(rig, LONG)
    hang_up(rig)
    assert [(i["tidied"], i["unread"]) for i in door.items.values()] == [(0, False)]


# ── 꺼졌다 켜짐 ──
def spoken(conn, *, ended=True):           # noqa: F811
    """말 둘이 적힌 아이디어 통화 → 번호."""
    cid = calllog.open_call(conn, calllog.IDEA, None, "폰")
    calllog.add_line(conn, cid, "call", HELLO[1])
    line = calllog.add_line(conn, cid, "me", LONG)
    calllog.set_line(conn, line, way="quiet", exact="다시 들은 말")
    if ended:
        calllog.close_call(conn, cid, "user")
    return cid


@pytest.mark.parametrize("at", ["talking", "closed", "kept", "amended", "tidied", "deleted"])
def test_dying_anywhere_leaves_the_words_exactly_once(conn, rig, door, monkeypatch, at):           # noqa: F811
    """통화 중부터 줄을 지우기 바로 앞까지, 어디서 꺼져도 말은 한 번만 남는다. 정리는 다시 안 한다."""
    spoken(conn, ended=at != "talking")
    if at not in ("talking", "closed"):
        (row,) = calllog.idea_rows(conn)
        fast = dict(row, lines=[{"who": "me", "text": LONG}])
        rid = plugin._keep(door, fast if at in ("kept", "tidied") else row, "아르고")
        if at == "tidied":
            door.tidy(rid)
        if at == "deleted":
            door.delete(rid)
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    for _ in range(2):
        rig.calls = rig.console()
        rig.calls.available()
        rig.calls.now()
    want = {"deleted": [], "tidied": [[("me", LONG)]]}.get(at, [[HELLO, ("me", "다시 들은 말")]])
    assert door.said() == want and rig.rows() == [] and rig.lines() == []
    assert [i["tidied"] for i in door.items.values()] == {"deleted": [], "tidied": [1]}.get(at, [0])
    if at == "talking":
        assert [i["why"] for i in door.items.values()] == ["restart"]


def test_carrying_waits_for_the_place_and_one_failure_does_not_stop_the_rest(conn, rig, door, monkeypatch):           # noqa: F811
    spoken(conn)
    spoken(conn)
    iid = new_issue(conn, "가")
    talk = calllog.open_call(conn, iid, None, "폰")
    calllog.add_line(conn, talk, "me", "이슈의 말")
    calllog.close_call(conn, talk, "user")
    monkeypatch.delitem(plugin_registry.PROVIDERS, "idea_call")
    assert rig.calls.now() is None and len(rig.rows()) == 3
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    rig.calls.now()
    assert len(rig.rows()) == 3                 # 받을 곳이 아직 없다
    monkeypatch.setitem(plugin_registry.PROVIDERS, "idea_call", door)
    real = door.keep
    door.keep = lambda call: 1 / 0 if call["key"].endswith("/1") else real(call)
    rig.calls.now()
    assert len(door.items) == 1 and [r["id"] for r in rig.rows()] == [1, talk]
    door.keep = real
    rig.calls.now()
    assert len(door.items) == 1                 # 상태 칸이 몇 초마다 부른다. 진 것을 그때마다 되풀이하지 않는다
    rig.calls = rig.console()
    rig.calls.now()
    assert len(door.items) == 2 and [r["id"] for r in rig.rows()] == [talk]


def test_the_sweep_never_touches_a_live_or_finishing_call(conn, rig, door, monkeypatch):           # noqa: F811
    """콘솔의 첫 부름이 통화를 건 뒤에 와도, 걸려 있거나 마무리하는 통화는 제 스레드가 옮긴다."""
    cid = rig.dial()["call"]
    rig.say(LONG)
    spoken(conn)
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    assert rig.calls.now()["call"] == cid and rig.rows()[0]["ended"] == "" and [r["id"] for r in rig.rows()] == [1]
    rig.calls.act(cid, "end", {"why": "hidden"})
    until(lambda: rig.calls._room is None and len(door.items) == 2)
    rig.calls._owed = True
    rig.calls.now()
    assert [r["id"] for r in rig.rows()] == [1]
    rig.again.ears[0]("다시 들은 " + LONG)
    rig.settled()
    assert door.said()[1] == [HELLO, ("me", "다시 들은 " + LONG)] and rig.rows() == []


def test_outside_the_console_nothing_is_moved(conn, rig, door):           # noqa: F811
    spoken(conn)
    spoken(conn, ended=False)
    assert rig.calls.available() and rig.calls.now() is None and rig.calls.hearing("r") == ""
    assert door.did == [] and [bool(r["ended"]) for r in rig.rows()] == [True, False]


def test_two_consoles_calls_at_once_move_a_row_once(conn, rig, door, monkeypatch):           # noqa: F811
    spoken(conn)
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    many = [threading.Thread(target=rig.calls.now) for _ in range(8)]
    for t in many:
        t.start()
    for t in many:
        t.join()
    assert door.did.count("keep") == 1 and len(door.items) == 1 and rig.rows() == []


def test_factory_values_reach_the_room(conn):           # noqa: F811
    assert defaults.get(conn, "idea.end") == "tidy" and plugin.TIDIES == ("user", "idle", "long", "moved")


def test_hearing_lasts_until_the_heard_words_are_in_the_item(conn):           # noqa: F811
    """다 들었어도 글을 바꾸기 전이면 아직 「다시 듣는 중」이다 — 넘어간 쪽이 빠른 글을 보인 채로 선다."""
    idea = plugin._Idea(None, "폰", calllog.idea_settings(conn, None))
    assert idea.phase("r") == ""
    idea.room = type("Room", (), {"idea": "r", "hearing": True, "exacts": 1})()
    seen = [idea.phase("r")]
    idea.room.hearing = False
    seen.append(idea.phase("r"))
    idea.amended = True
    assert [*seen, idea.phase("r"), idea.phase("다른"), idea.phase("")] == ["hear", "hear", "end", "", ""]
