"""통화 플러그인(이슈 #20871) — 제공자 자리 `call`, 이슈 살피기, 그리고 통화 코드가 결정에 답하지 않는다는 그물."""
import ast
import base64
import glob
import importlib.util
import json
import os
import sys
import threading
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_engine  # noqa: E402
import calllog  # noqa: E402
import coord  # noqa: E402
import people  # noqa: E402
import permask  # noqa: E402
import tracker  # noqa: E402
from tests.helpers import new_issue  # noqa: E402

_spec = importlib.util.spec_from_file_location("call_plugin", os.path.join(_PLUGIN, "plugin.py"))
plugin = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plugin)


class Engine:
    def __init__(self):
        self.did = []

    def open(self, opts, on):
        self.did.append("open")

    def close(self):
        self.did.append("close")

    def audio(self, data):
        self.did.append(data)

    def hush(self):
        pass

    def say(self, *_a):
        pass

    def sound(self, text, voice, rate):
        self.did.append(("sound", text, voice, rate))
        return f"{voice}:{text}".encode()


class Brain:
    def __init__(self, model, system="", look=None):
        self.model, self.system, self.look = model, system, look

    def ask(self, *_a):
        return 1

    def drop(self, n):
        pass

    def close(self):
        pass


class World:
    """관제소 전체의 묶음. 진짜는 스레드를 띄워 목록을 모으고 임시 폴더를 쥔다."""
    made = []

    def __init__(self, live=None):
        self.live, self.folder, self.did = live, "/통화 폴더", []
        World.made.append(self)

    def start(self):
        self.did.append("start")

    def now(self):
        return {"at": time.time(), "groups": None, "live": None}

    def close(self):
        self.did.append("close")


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(tmp_path / "t.db"))
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"), raising=False)
    monkeypatch.setattr(call_engine, "installed", lambda: True)
    monkeypatch.setattr(plugin.call_again, "installed", lambda: False)       # 이 PC 에 깔렸어도 시험은 유닛을 안 띄운다
    monkeypatch.setattr(plugin.call_trace, "trace_path", lambda: str(tmp_path / "trace.jsonl"))      # 안 바꾸면 운영의 기록에 시험 통화가 섞인다
    monkeypatch.setattr(plugin.call_trace, "keep_dir", lambda: str(tmp_path / "keep"))
    monkeypatch.setattr(plugin.sessguard, "shown_rows", lambda: [])
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def calls(conn):
    World.made.clear()
    c = plugin.Calls(engine=Engine(), brain=Brain, world=World)
    c.t = 0.0
    c._clock = lambda: c.t
    yield c
    if c._room is not None:
        c._room.leave("user")


def until(fn):
    end = time.monotonic() + 5
    while not fn() and time.monotonic() < end:
        time.sleep(0.01)
    assert fn()


def tail(calls, cid):
    return [json.loads(x) for x in calls.down(cid, 0)]


def test_tests_never_see_the_engine_of_this_machine(tmp_path):
    """시험이 이 PC 에 깔린 엔진을 보면 화면 시험이 엔진을 깐 PC 에서만 진다(이슈 #20876). 자리를 재니 엔진이 없는 PC 에서도 이 막이가 빠지면 진다."""
    for name in ("VENV", "PYTHON", "MODELS", "READY"):
        assert getattr(call_engine, name).startswith(str(tmp_path)), name
    assert not call_engine.installed()


def test_start_refuses_when_off_closed_or_missing(conn, calls, monkeypatch):
    iid = new_issue(conn, "가")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    assert calls.start(iid, "", "폰")["error"] == "closed" and calls.start(99999, "", "폰")["error"] == "closed"
    monkeypatch.setattr(call_engine, "installed", lambda: False)
    assert calls.start(iid, "", "폰") == {"error": "off", "why": plugin.WHY_OFF} and calls.available() is False and calls.now() is None


def test_one_call_at_a_time_and_the_ended_one_is_not_unknown(conn, calls):
    iid = new_issue(conn, "가")
    cid = calls.start(iid, "", "폰")["call"]
    assert len(cid) == 32 and int(cid, 16) >= 0 and calls._room.brain.model == "opus"
    got = calls.start(iid, "", "데스크톱")
    assert got["error"] == "busy" and got["other"] == {"device": "폰", "iid": iid, "secs": 0}
    assert calls.now()["call"] == cid and calls.up(cid, 1, b"a") == ""
    until(lambda: b"a" in calls._engine.did)
    assert calls.act(cid, "end", {})["ok"] and calls.now() is None
    until(lambda: calls._past[0][1].over)
    assert calls.up(cid, 2, b"b") == "" and tail(calls, cid)[-1]["why"] == "user" and b"b" not in calls._engine.did
    calls.t = 61.0
    assert calls.up(cid, 3, b"c") == "gone" and calls.down(cid, 0) is None and calls.act(cid, "stop", {}) == {"ok": False, "why": "gone"}


def test_start_and_take_answers_tell_the_mute_tone(conn, calls):
    iid = new_issue(conn, "가")
    people.pref_set(conn, "call.mute_tone", None, "30")
    assert calls.start(iid, "", "폰")["mute_tone"] == "30"
    assert calls.start(iid, "", "데스크톱", take=True)["mute_tone"] == "30"      # 옮겨 받은 답에도
    people.pref_set(conn, "call.mute_tone", None, "off")
    assert calls.start(new_issue(conn, "나"), "", "폰", take=True)["mute_tone"] == "off"


def test_take_on_the_same_issue_keeps_the_call(conn, calls):
    iid = new_issue(conn, "가")
    old = calls.start(iid, "", "폰")["call"]
    room = calls._room
    new = calls.start(iid, "", "데스크톱", take=True)["call"]
    assert new != old and calls._room is room and calls.now()["device"] == "데스크톱" and calls._engine.did == ["open"]
    assert tail(calls, old)[-1]["why"] == "moved" and calls.up(old, 9, b"x") == ""


def test_take_on_another_issue_ends_the_old_call_and_starts_fresh(conn, calls):
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    old = calls.start(a, "", "폰")["call"]
    room = calls._room
    new = calls.start(b, "", "데스크톱", take=True)["call"]
    assert calls._room is not room and room.ended == "moved" and calls.now()["iid"] == b and calls.now()["call"] == new
    end = tail(calls, old)[-1]
    assert (end["t"], end["why"], end["text"]) == ("end", "moved", plugin.WHY_LEFT)
    assert calls._engine.did == ["open", "close", "open"]            # 옛 통화가 새 통화의 엔진을 닫지 않는다


def test_sweep_runs_once_and_only_in_the_console(conn, calls, monkeypatch):
    iid = new_issue(conn, "가")
    n = calllog.open_call(conn, iid, "", "폰")
    calllog.add_line(conn, n, "me", "말")
    why = lambda: calllog.calls(conn, iid)[0]["why"]     # noqa: E731
    calls.available()
    assert why() == ""
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    calls.available()
    assert why() == "restart"
    monkeypatch.setattr(calllog, "sweep", lambda _c: 1 / 0)
    calls.now()


def test_store_writes_the_call(conn):
    iid = new_issue(conn, "가")
    s = plugin._Store(iid, "", "폰")
    s.open()
    line = s.add("me", "시험 돌려 줘")
    s.set(line, hand="sent", mid="m", way="sent", mean=[{"t": "시험을 돌린다", "k": ""}], exact="시험 돌려 줘")
    s.close("user")
    s.shut()
    got = calllog.calls(conn, iid)[0]
    assert (got["why"], got["device"], got["lines"][0]["text"], got["lines"][0]["hand"]) == ("user", "폰", "시험 돌려 줘", "sent")
    assert (got["lines"][0]["mean"][0]["t"], got["lines"][0]["way"], got["lines"][0]["exact"]) == ("시험을 돌린다", "sent", "시험 돌려 줘")


def test_watch_tells_only_what_is_new(conn, monkeypatch):
    iid = new_issue(conn, "가")
    tracker.add_session(conn, iid, "t", claude_sid="s1", bg_id="b1")
    tracker.add_decision(conn, iid, title="옛 결정", body="b", options=["가", "나"])
    rows = []
    monkeypatch.setattr(permask, "recent_of", lambda _c, sids: rows if "s1" in sids else [])
    w = plugin._Watch(iid, World())
    assert w.poll() == {"done": None, "cards": [], "typed": [], "halted": [], "closed": False, "over": [], "wait": None}
    tracker.add_decision(conn, iid, title="**새 결정** `x.py`", body="b", options=["가", "나"])
    ask = json.dumps({"questions": [{"question": "어느 쪽?"}]})
    rows[:] = [{"id": 3, "state": "allowed", "can_answer": 0, "tool_input": ""}, {"id": 2, "state": "pending", "can_answer": 1, "tool_input": ask},
               {"id": 1, "state": "pending", "can_answer": 0, "tool_input": "rm -rf"}]
    for via, text in (("", "여기 봐"), ("call", "통화로 맡긴 말")):
        conn.execute("INSERT INTO issue_session_chat(issue_id, sid, mid, mode, text, via, state, created, updated)"
                     " VALUES(?, 's1', ?, 'live', ?, ?, 'sent', '2026', '2026')", (iid, text, text, via))
    conn.commit()
    got = w.poll()
    assert got["cards"] == ["새 결정 (파일)", "허락이 필요한 일이 있어요.", "어느 쪽?"] and got["typed"] == ["여기 봐"]
    assert w.poll()["cards"] == [] == w.poll()["typed"]
    conn.execute("UPDATE issue_session_chat SET fate='stop' WHERE via='call'")
    conn.commit()
    assert got["halted"] == [] and w.poll()["halted"] == ["통화로 맡긴 말"], "화면에서 멈춘 글을 방에 알린다"
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    assert w.poll()["closed"]
    assert "가" in w.sheet([]) and "아직 안 맡긴 뜻: 시험을 돌린다" in w.sheet([], pending=("시험을 돌린다",)) and w.shut() is None


@pytest.mark.parametrize("setting, installed", [("on", True), ("off", True), ("on", False)])
def test_hearing_again_needs_the_setting_and_the_model(conn, monkeypatch, setting, installed):
    """약속 5 — 끄거나 안 깔렸으면 둘 다 없이 빠른 글로 간다. 맡긴 말은 줄 번호와 대신할 글까지 `callhand` 에 간다."""
    monkeypatch.setattr(plugin.call_again, "installed", lambda: installed)
    monkeypatch.setattr(calllog, "settings", lambda *_a, real=calllog.settings: {**real(*_a), "call.again": setting})
    got, gave = {}, []
    monkeypatch.setattr(plugin.callhand, "send", lambda *a, **k: gave.append((a, k)) or {})

    def room(iid, *_a, **kw):
        got.update(kw)
        return type("R", (), {"ended": "", "cid": "c"})()
    again, judge = object(), object()
    World.made.clear()
    iid = new_issue(conn, "통화 화면")
    plugin.Calls(engine=Engine(), brain=Brain, world=World, room=room, again=again, judge=lambda: judge).start(iid, "", "폰")
    on = setting == "on" and installed
    assert (got["again"], got["judge"]) == ((again, judge) if on else (None, None)) and got["title"] == "통화 화면"
    got["hand"]("뜻", [3, 4], "m1")
    assert gave == [((iid, "뜻"), {"lines": [3, 4], "swap": "m1"})]


def test_the_brain_gets_the_person_s_settings_and_the_tools_of_this_call(conn, calls, monkeypatch):
    monkeypatch.setattr(calllog, "settings", lambda *_a, real=calllog.settings: {**real(*_a), "call.name": "준", "call.talk": "short", "call.result": "text"})
    seen = []
    monkeypatch.setattr(plugin.call_brief, "sheet", lambda *_a, **kw: seen.append(kw["world"]) or "")
    calls.start(new_issue(conn, "가"), "", "폰")
    brain, world = calls._room.brain, World.made[0]
    assert brain.system == plugin.call_brain.system("준", "short", "text") and brain.look == plugin.call_look.server(world.folder)
    until(lambda: seen)
    assert seen[0].keys() == {"at", "groups", "live"} and world.did == ["start"] and world.live() == []


def test_the_world_is_closed_when_the_call_ends_or_never_starts(conn, calls, monkeypatch):
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    calls.start(a, "", "폰")
    calls.start(a, "", "데스크톱", take=True)
    assert len(World.made) == 1 and "close" not in World.made[0].did, "기기를 옮겨도 같은 통화다"
    calls.start(b, "", "폰", take=True)
    until(lambda: "close" in World.made[0].did)
    calls.act(calls.now()["call"], "end", {})
    until(lambda: "close" in World.made[1].did)
    for name in ("_brain", "_make"):
        with monkeypatch.context() as m, pytest.raises(ZeroDivisionError):
            m.setattr(calls, name, lambda *_a, **_k: 1 / 0)
            calls.start(a, "", "폰")
        assert World.made[-1].did == ["start", "close"] and calls.now() is None
    assert len(World.made) == 4


def test_an_unreadable_registry_is_told_as_unknown(monkeypatch):
    def broken():
        raise plugin.sessguard.RegistryError("x")
    monkeypatch.setattr(plugin.sessguard, "shown_rows", broken)
    assert plugin._Watch._registry() is None


def test_register_has_no_side_effect(monkeypatch):
    monkeypatch.setattr(tracker, "connect", lambda *_a, **_k: 1 / 0)
    got = {}
    plugin.register(type("Reg", (), {"provider": lambda _s, name, obj: got.update({name: obj})})())
    assert set(got) == {"call"} and all(callable(getattr(got["call"], m)) for m in ("available", "start", "up", "down", "act", "now"))


def test_call_code_never_answers_a_decision():
    """통화는 결정에 답하지 않는다(설계 4.5). 답하는 이름을 부르거나 들여오면 진다 — 대답 종류를 적는 글자 `"answer"` 는 괜찮다."""
    root = os.path.dirname(os.path.dirname(_PLUGIN))
    files = [f for f in glob.glob(_PLUGIN + "/*.py") + glob.glob(_PLUGIN + "/bin/call-*")] + [f"{root}/{m}.py" for m in ("calldoor", "callhand", "calllog")]
    assert len(files) > 10
    bad = []
    for path in files:
        for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
            names = [node.func.id] if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) else [node.attr] if isinstance(node, ast.Attribute) else \
                [x.name for x in node.names] + [getattr(node, "module", None) or ""] if isinstance(node, (ast.Import, ast.ImportFrom)) else []
            bad += [(os.path.basename(path), n) for n in names
                    if n in ("decided", "answer", "phoneanswer") or n.startswith(("answer_", "decide_")) or n.endswith("_answer")]
    assert not bad


def test_an_idea_call_has_no_road_to_an_issue_or_a_session():
    """아이디어 통화는 이슈를 만들지도, 결정에 답하지도, 세션에 글을 보내지도 않는다(이슈 #20896). 그 길의 코드가 그런 이름을 쓰면 진다."""
    def names(tree):
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                yield node.id
            elif isinstance(node, ast.Attribute):
                yield node.attr
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                yield from (x.name for x in node.names)
                yield getattr(node, "module", None) or ""

    tree = ast.parse(open(_PLUGIN + "/plugin.py", encoding="utf-8").read())
    parts = {n.name: n for top in tree.body for n in (top, *getattr(top, "body", ())) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    mine = ["_door", "_keep", "_trouble", "_trace", "_Idea", "_carry", "_idea_ended", "_finish", "_vacate", "_seat", "_idea", "hearing", "_ideas", "_looker", "_got"]
    assert set(mine) <= set(parts)          # 이름이 바뀌면 여기도 고친다
    trees = {n: parts[n] for n in mine} | {f: ast.parse(open(f"{_PLUGIN}/{f}", encoding="utf-8").read()) for f in ("call_idearoom.py", "call_idea.py")}
    no = {"callhand", "codesend", "sessionchat", "issues", "newissue", "dispatch", "decided", "answer", "phoneanswer", "permask", "call_look", "call_world", "_Watch", "_issue"}
    assert not [(where, n) for where, t in trees.items() for n in names(t) if n in no or n.startswith(("answer_", "decide_", "create_"))]
    reads = {"_seed": parts["_seed"], "call_find.py": ast.parse(open(f"{_PLUGIN}/call_find.py", encoding="utf-8").read())}        # 글을 거르고 색인을 읽는 것까지만
    assert not [(where, n) for where, t in reads.items() for n in names(t) if n in no - {"call_look", "call_world"} or n.startswith(("answer_", "decide_", "create_"))]
    made = [n for n in names(parts["_idea"])]
    assert "_make" not in made and "_make_idea" in made


# ── 앱이 쥔 통화(이슈 #20871 판 2) ──
def test_app_reaches_the_room_and_follows_whoever_takes_the_call(conn, calls):
    iid = new_issue(conn, "가")
    calls.start(iid, "", "폰", app=True)
    room = calls._room
    assert (room.app, room.net) == (True, plugin.call_room.APP_NET)
    calls.start(iid, "", "데스크톱", take=True)
    assert calls._room is room and (room.app, room.net) == (False, plugin.call_room.NET)
    calls.start(iid, "", "폰", take=True, app=True)
    assert calls._room is room and room.net == plugin.call_room.APP_NET


def test_app_reaches_the_idea_room(conn, calls, monkeypatch):
    monkeypatch.setitem(plugin.plugin_registry.PROVIDERS, "idea_call", type("D", (), {"keep": staticmethod(lambda call: "")})())
    calls._brain = lambda model, **kw: Brain(model, kw["system"])
    got = calls.start(0, "", "폰", idea=True, app=True)
    assert got["call"] and got["mute_tone"] == "8"
    assert (calls._room.app, calls._room.net) == (True, plugin.call_room.APP_NET)


def sounds(calls):
    return [d for d in calls._engine.did if isinstance(d, tuple) and d[0] == "sound"]


def test_words_are_made_once_per_voice(conn, calls, monkeypatch):
    voice = ["F1"]
    monkeypatch.setattr(calllog, "settings", lambda *_a, real=calllog.settings: {**real(*_a), "call.voice": voice[0]})
    slow = calls._engine.sound
    calls._engine.sound = lambda text, v, r: (time.sleep(0.02), slow(text, v, r))[1]
    got = []
    pair = [threading.Thread(target=lambda: got.append(calls.words(""))) for _ in range(2)]      # 한꺼번에 둘이 와도 한 번 만든다
    for t in pair:
        t.start()
    for t in pair:
        t.join(10)
    texts = ["잠깐 끊겼어요. 기다려 주세요.", "다시 이어졌어요.", plugin.call_wait.TAP]
    assert sounds(calls) == [("sound", text, "F1", 1.0) for text in texts] and got[0] == got[1]
    assert {k: base64.b64decode(v).decode() for k, v in got[0].items()} == dict(zip(("cut", "back", "card"), (f"F1:{t}" for t in texts)))
    assert calls.words("") == got[0] and len(sounds(calls)) == 3
    voice[0] = "M3"
    assert base64.b64decode(calls.words("")["cut"]).decode() == "M3:잠깐 끊겼어요. 기다려 주세요." and len(sounds(calls)) == 6
    voice[0] = "F1"
    assert calls.words("") == got[0] and len(sounds(calls)) == 6


def test_words_follow_the_listening_speed(conn, calls, monkeypatch):
    rate = ["1.5"]
    monkeypatch.setattr(calllog, "settings", lambda *_a, real=calllog.settings: {**real(*_a), "talk.voice_rate": rate[0]})
    calls.words("")
    assert {d[3] for d in sounds(calls)} == {1.5} and len(sounds(calls)) == 3
    rate[0] = "0.8"
    calls.words("")
    assert {d[3] for d in sounds(calls)[3:]} == {0.8} and len(sounds(calls)) == 6       # 빠르기마다 따로 쥔다
    rate[0] = "1.5"
    calls.words("")
    assert len(sounds(calls)) == 6
    rate[0] = "빠르게"                  # 통화(`Room`)가 읽는 것과 같다
    calls.words("")
    assert {d[3] for d in sounds(calls)[6:]} == {1.0}


def test_ready_words_do_not_wait_for_another_voice(conn, calls, monkeypatch):
    voice = ["F1"]
    monkeypatch.setattr(calllog, "settings", lambda *_a, real=calllog.settings: {**real(*_a), "call.voice": voice[0]})
    ready = calls.words("")
    entered, free, real = threading.Event(), threading.Event(), calls._engine.sound
    calls._engine.sound = lambda *a: (entered.set(), free.wait(10), real(*a))[2]
    voice[0] = "M3"
    slow = threading.Thread(target=calls.words, args=("",))
    slow.start()
    assert entered.wait(5)
    voice[0] = "F1"
    got = []
    quick = threading.Thread(target=lambda: got.append(calls.words("")), daemon=True)
    quick.start()
    quick.join(2)
    waited = not got
    free.set()
    slow.join(10)
    assert not waited and got == [ready]


def test_one_failure_answers_everyone_in_the_line(conn, calls):
    entered, free, tried, got = threading.Event(), threading.Event(), [], []
    calls._engine.sound = lambda *a: (tried.append(a), entered.set(), free.wait(10), b"")[3]
    line = [threading.Thread(target=lambda: got.append(calls.words(""))) for _ in range(3)]
    line[0].start()
    assert entered.wait(5)
    for t in line[1:]:
        t.start()
    time.sleep(0.05)                    # 둘이 잠금 뒤에 선다
    free.set()
    for t in line:
        t.join(10)
    assert got == [{"error": "fail", "why": plugin.WHY_NOWORDS}] * 3 and len(tried) == 1


def test_a_failure_is_of_that_voice_only_and_a_success_clears_it(conn, calls, monkeypatch):
    voice, real = ["F1"], calls._engine.sound
    monkeypatch.setattr(calllog, "settings", lambda *_a, real=calllog.settings: {**real(*_a), "call.voice": voice[0]})
    calls._engine.sound = lambda text, v, r: b"" if v == "F1" else real(text, v, r)
    assert calls.words("")["error"] == "fail"
    voice[0] = "M3"
    assert "cut" in calls.words("")
    voice[0], calls._engine.sound = "F1", real
    calls.t += 30
    assert "cut" in calls.words("") and not calls._failed


def test_words_503_then_again(conn, calls, monkeypatch):
    real, broken = calls._engine.sound, [True]
    calls._engine.sound = lambda text, v, r: b"" if broken[0] and text == "다시 이어졌어요." else real(text, v, r)
    assert calls.words("") == {"error": "fail", "why": plugin.WHY_NOWORDS}
    broken[0] = False
    n = len(sounds(calls))
    calls.t += 29                       # 방금 못 한 엔진을 30초 안에 또 기다리게 하지 않는다
    assert calls.words("") == {"error": "fail", "why": plugin.WHY_NOWORDS} and len(sounds(calls)) == n
    calls.t += 1
    assert set(calls.words("")) == {"cut", "back", "card"} and len(sounds(calls)) == n + 3       # 반만 만든 것은 안 쥔다
    monkeypatch.setattr(call_engine, "installed", lambda: False)
    assert calls.words("") == {"error": "off", "why": plugin.WHY_OFF}
