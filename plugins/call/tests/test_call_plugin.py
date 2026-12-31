"""통화 플러그인(이슈 #20871) — 제공자 자리 `call`, 이슈 살피기, 그리고 통화 코드가 결정에 답하지 않는다는 그물."""
import ast
import glob
import importlib.util
import json
import os
import sys
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_engine  # noqa: E402
import calllog  # noqa: E402
import coord  # noqa: E402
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


class Brain:
    def __init__(self, model):
        self.model = model

    def ask(self, *_a):
        return 1

    def drop(self, n):
        pass

    def close(self):
        pass


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(tmp_path / "t.db"))
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"), raising=False)
    monkeypatch.setattr(call_engine, "installed", lambda: True)
    monkeypatch.setattr(plugin.call_trace, "trace_path", lambda: str(tmp_path / "trace.jsonl"))      # 안 바꾸면 운영의 기록에 시험 통화가 섞인다
    monkeypatch.setattr(plugin.call_trace, "keep_dir", lambda: str(tmp_path / "keep"))
    monkeypatch.setattr(plugin.sessguard, "shown_rows", lambda: [])
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def calls(conn):
    c = plugin.Calls(engine=Engine(), brain=Brain)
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
    assert len(cid) == 32 and int(cid, 16) >= 0 and calls._room.brain.model == "haiku"
    got = calls.start(iid, "", "데스크톱")
    assert got["error"] == "busy" and got["other"] == {"device": "폰", "iid": iid, "secs": 0}
    assert calls.now()["call"] == cid and calls.up(cid, 1, b"a") == ""
    until(lambda: b"a" in calls._engine.did)
    assert calls.act(cid, "end", {})["ok"] and calls.now() is None
    until(lambda: calls._past[0][1].over)
    assert calls.up(cid, 2, b"b") == "" and tail(calls, cid)[-1]["why"] == "user" and b"b" not in calls._engine.did
    calls.t = 61.0
    assert calls.up(cid, 3, b"c") == "gone" and calls.down(cid, 0) is None and calls.act(cid, "stop", {}) == {"ok": False, "why": "gone"}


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
    s.set(line, hand="sent", mid="m")
    s.close("user")
    s.shut()
    got = calllog.calls(conn, iid)[0]
    assert (got["why"], got["device"], got["lines"][0]["text"], got["lines"][0]["hand"]) == ("user", "폰", "시험 돌려 줘", "sent")


def test_watch_tells_only_what_is_new(conn, monkeypatch):
    iid = new_issue(conn, "가")
    tracker.add_session(conn, iid, "t", claude_sid="s1", bg_id="b1")
    tracker.add_decision(conn, iid, title="옛 결정", body="b", options=["가", "나"])
    rows = []
    monkeypatch.setattr(permask, "recent_of", lambda _c, sids: rows if "s1" in sids else [])
    w = plugin._Watch(iid)
    assert w.poll() == {"done": None, "cards": [], "typed": [], "closed": False}
    tracker.add_decision(conn, iid, title="**새 결정** `x.py`", body="b", options=["가", "나"])
    ask = json.dumps({"questions": [{"question": "어느 쪽?"}]})
    rows[:] = [{"id": 3, "state": "allowed", "can_answer": 0, "tool_input": ""}, {"id": 2, "state": "pending", "can_answer": 1, "tool_input": ask},
               {"id": 1, "state": "pending", "can_answer": 0, "tool_input": "rm -rf"}]
    for via, text in (("", "여기 봐"), ("call", "통화로 맡긴 말")):
        conn.execute("INSERT INTO issue_session_chat(issue_id, sid, mid, mode, text, via, state, created, updated)"
                     " VALUES(?, 's1', ?, 'live', ?, ?, 'sent', '2026', '2026')", (iid, text, text, via))
    conn.commit()
    got = w.poll()
    assert got["cards"] == ["새 결정 (파일)", "세션이 권한을 물었어요.", "어느 쪽?"] and got["typed"] == ["여기 봐"]
    assert w.poll()["cards"] == [] == w.poll()["typed"]
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    assert w.poll()["closed"]
    assert "가" in w.sheet([]) and w.shut() is None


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
