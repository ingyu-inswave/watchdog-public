"""권한 요청 자동 승인(이슈 #20151) — 설정 `launch.perm_answer` 가 `auto` 일 때만, 사람 몫 도구는 빼고, 알림은 남긴다."""
import json

import pytest

import defaults
import notify
import permask
import tracker
from helpers import capture_notes, notices_to_phone

FIELDS = {"session_id": "abcdef12-3456", "session_name": "probe", "tool_name": "Bash", "tool_input": {"command": "rm -rf build"}, "watch": 1}


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def sent(monkeypatch):
    monkeypatch.setattr(notify, "_now", lambda: "2026-12-09T10:00:00")
    monkeypatch.setattr(permask, "_later", lambda fn, *a: fn(*a))
    notices_to_phone()      # 자동 승인 알림(`perm_auto`)은 기록 갈래 — 그 note 내용을 잰다(#20415 판 2)
    return capture_notes(monkeypatch)


def _create(conn, **kw):
    code, obj = permask.api_create(conn, json.dumps(dict(FIELDS, **kw)).encode())
    assert code == 200
    return obj


def test_factory_value_asks_the_person(conn, sent):
    assert defaults.get(conn, permask.MODE_KEY) == "ask"
    got = _create(conn)
    assert permask.get(conn, got["id"])["state"] == "pending" and [n["kind"] for n in sent] == ["perm_ask"]


def test_auto_approves_and_only_tells(conn, sent):
    tracker.setting_set(conn, permask.MODE_KEY, "auto")
    got = _create(conn)
    assert got["wait"] is True and permask.open_rows(conn) == []         # 훅은 읽으러 오고 배지에는 안 선다
    assert permask.api_state(conn, got["id"]) == (200, {"state": "allow", "reason": "", "answers": {}})
    row = permask.get(conn, got["id"])
    assert row["answered_ua"] == permask.AUTO_UA and row["answered_at"]
    assert [(n["kind"], n["title"], n["body"], n["prio"]) for n in sent] == [("perm_auto", "기록 · 권한 자동 승인: rm -rf build", "probe\n→ 관제소", 2)]
    assert "/perm/" not in sent[0]["url"]
    code, page = permask.view_page(conn, got["key"])
    assert code == 200 and "자동으로 승인함" in page
    assert permask.answer(conn, got["key"], "deny") == (False, "answered")


def test_auto_still_approves_when_the_notice_fails(conn, monkeypatch):
    tracker.setting_set(conn, permask.MODE_KEY, "auto")
    monkeypatch.setattr(permask, "_later", lambda fn, *a: fn(*a))
    monkeypatch.setattr(notify, "emit_detail", lambda *a, **k: 1 / 0)
    got = _create(conn)
    assert (got["notified"], got["wait"], permask.get(conn, got["id"])["state"]) == (False, True, "allow")


@pytest.mark.parametrize("kw", [{"tool_name": "ExitPlanMode"}, {"tool_name": permask.ASK_TOOL}, {"tool_name": ""},
                                {"tool_name": permask.ASK_TOOL, "can_answer": True}])
def test_auto_leaves_human_choices_to_the_person(conn, sent, kw):
    tracker.setting_set(conn, permask.MODE_KEY, "auto")
    assert permask.get(conn, _create(conn, **kw)["id"])["state"] == "pending"


def test_two_commands_stay_two_lines_and_a_slow_sink_does_not_hold_the_answer(conn, sent, monkeypatch):
    tracker.setting_set(conn, permask.MODE_KEY, "auto")
    queued = []
    monkeypatch.setattr(permask, "_later", lambda fn, *a: queued.append((fn, a)))
    for cmd in ("rm -rf alpha", "git push --force beta"):
        assert _create(conn, tool_input={"command": cmd})["wait"] is True
    assert sent == []                                          # 응답이 먼저다
    for fn, a in queued:
        fn(*a)
    assert [n["title"] for n in sent] == ["기록 · 권한 자동 승인: rm -rf alpha", "기록 · 권한 자동 승인: git push --force beta"]


def test_a_plan_mode_session_still_asks(conn, sent):
    tracker.setting_set(conn, permask.MODE_KEY, "auto")
    tracker.set_src("web", "t")
    iid = tracker.create(conn, "설계만", size="S")
    tracker.add_session(conn, iid, "i1", claude_sid=FIELDS["session_id"], bg_id="abcdef12", perm_mode="plan")
    assert permask.get(conn, _create(conn)["id"])["state"] == "pending"


def test_unreadable_or_unknown_setting_asks(conn, sent, monkeypatch):
    tracker.setting_set(conn, permask.MODE_KEY, "everything")
    assert permask.get(conn, _create(conn)["id"])["state"] == "pending"
    monkeypatch.setattr(defaults, "get", lambda *a, **k: 1 / 0)
    assert permask.get(conn, _create(conn)["id"])["state"] == "pending"
