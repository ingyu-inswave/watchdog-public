"""대화 ⋮ 메뉴의 서버 몸통(이슈 #20061, `talkacts`) — 고정·다음 회차 모델·되돌리기·흐름 글과 JSON 라우트."""
import json

import pytest

import console
import sessionchat_data as sd
import talkacts
import tracker
from helpers import LiveConsole
from test_sessionchat_routes import _post_form


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith(talkacts.TAG)]


def test_label_and_particle():
    assert talkacts.label("sonnet", "high") == "Sonnet high"
    assert talkacts.label("fable", "") == "Fable"
    assert talkacts.label("", "") == "정하지 않음"
    assert talkacts.label("haiku", "") == "Haiku" and talkacts.label("p/big", "low") == "p/big low"   # 이름표는 구동기 목록의 것
    assert not hasattr(talkacts, "NAMES")
    assert talkacts.ro("Sonnet high") == "Sonnet high로"
    assert talkacts.ro("Opus medium") == "Opus medium으로"
    assert talkacts.ro("Sonnet") == "Sonnet으로"


def test_flow_text_reads_the_model_log_lines():
    assert talkacts.flow_text("[모델] Opus 5.5 high → Sonnet high (지금 세션)") == \
        "모델 바꿈 · Opus 5.5 high → Sonnet high (지금 세션)"
    assert talkacts.flow_text("[모델] 다음 회차 Sonnet high") == "모델 바꿈 · 다음 회차 Sonnet high"
    assert talkacts.flow_text("[모델] 되돌림 · Opus high") == "모델 되돌림 · Opus high"
    assert talkacts.flow_text("[대화] 보냄") is None


def test_pin_on_and_off_report_what_changed(conn):
    iid = tracker.create(conn, "고정", size="S")
    assert talkacts.pin(conn, iid, "1") == (200, {"ok": True, "pinned": True, "ids": [iid], "ranks": {}})
    rank = tracker.get(conn, iid)["pin_rank"]
    code, obj = talkacts.pin(conn, iid, "0")
    assert code == 200 and obj["pinned"] is False and obj["ids"] == [iid] and obj["ranks"] == {str(iid): rank}
    assert not tracker.get(conn, iid)["pinned"]


def test_unpin_clears_every_pin_folded_in_the_row(conn):
    first = tracker.create(conn, "사슬 머리", size="S")      # 일이 안 끝난 처음 이슈는 제 행이라(이슈 #20657) 접힌 것은 가운데 이슈다
    a = tracker.create(conn, "사슬 가운데", size="S")
    b = tracker.create(conn, "사슬 꼬리", size="S")
    tracker.set_parent(conn, a, first)
    tracker.set_parent(conn, b, a)
    for i in (first, a):
        tracker.update(conn, i, state="done")
    tracker.set_pinned(conn, a, 1)
    tracker.set_pinned(conn, b, 1)
    code, obj = talkacts.pin(conn, b, "0")
    assert code == 200 and sorted(obj["ids"]) == sorted([a, b])
    assert not tracker.get(conn, a)["pinned"] and not tracker.get(conn, b)["pinned"]


def test_list_sheet_and_talk_menu_unpin_through_one_rule(conn):
    """목록 시트(`handle_pin` on=0)와 대화 ⋮(`talkacts.pin`)가 같은 `tracker.unpin_chain` 을 부른다 — 한쪽만 고쳐 갈리지 않게."""
    import issues
    calls = []
    real = tracker.unpin_chain
    a = tracker.create(conn, "목록 쪽", size="S")
    tracker.set_pinned(conn, a, 1)
    b = tracker.create(conn, "대화 쪽", size="S")
    tracker.set_pinned(conn, b, 1)
    tracker.unpin_chain = lambda c, i: calls.append(i) or real(c, i)
    try:
        issues.handle_pin(a, {"on": ["0"]})
        talkacts.pin(conn, b, "0")
    finally:
        tracker.unpin_chain = real
    assert calls == [a, b]


def test_repin_with_rank_restores_the_dragged_order(conn):
    """설계 10절 「끌어 정한 고정 차례가 되돌리기 뒤에 남는지 잰다」 — 해제는 `pin_rank` 를 지우므로(`set_pinned`) 되돌리기가
    전 차례를 실어 보낸다."""
    x = tracker.create(conn, "x", size="S")
    y = tracker.create(conn, "y", size="S")
    tracker.set_pinned(conn, x, 1)
    tracker.set_pinned(conn, y, 1)
    before = tracker.get(conn, x)["pin_rank"]
    talkacts.pin(conn, x, "0")
    assert talkacts.pin(conn, x, "1", rank=str(before))[0] == 200
    assert tracker.get(conn, x)["pin_rank"] == before


def test_pin_refuses_unknown_issue_and_bad_value(conn):
    assert talkacts.pin(conn, 999999, "1")[0] == 404
    iid = tracker.create(conn, "값", size="S")
    assert talkacts.pin(conn, iid, "2")[0] == 400


def test_set_next_writes_only_the_two_fields_and_logs(conn):
    iid = tracker.create(conn, "다음 회차", size="S", body="본문 그대로")
    code, obj = talkacts.set_next(conn, iid, "sonnet", "high")
    assert (code, obj) == (200, {"ok": True, "label": "Sonnet high", "prev": {"model": "", "effort": ""}})
    row = tracker.get(conn, iid)
    assert (row["launch_model"], row["launch_effort"], row["body"]) == ("sonnet", "high", "본문 그대로")
    assert _logs(conn, iid) == ["[모델] 다음 회차 Sonnet high"]
    code, obj = talkacts.set_next(conn, iid, "", "")                  # 예약 풀기(빈칸 11)
    assert code == 200 and obj["prev"] == {"model": "sonnet", "effort": "high"}
    assert tracker.get(conn, iid)["launch_model"] == ""
    assert _logs(conn, iid)[0] == "[모델] 다음 회차 정하지 않음"


@pytest.mark.parametrize("m,e", [("gpt", "high"), ("opus", "ultra"), ("opus", ""), ("", "high")])
def test_set_next_refuses_values_outside_the_lists(conn, m, e):
    iid = tracker.create(conn, "값", size="S")
    assert talkacts.set_next(conn, iid, m, e) == (400, {"error": talkacts.BAD_MODEL})
    assert _logs(conn, iid) == []


def test_coordinator_issue_has_no_model_change(conn):
    iid = tracker.create(conn, "조정", size="S")
    conn.execute("UPDATE issue SET tags=? WHERE id=?", (tracker.COORD_TAG, iid))
    conn.commit()
    assert talkacts.set_next(conn, iid, "sonnet", "high") == (409, {"error": talkacts.COORD_NO})


def test_write_now_logs_from_to(conn):
    iid = tracker.create(conn, "지금", size="S")
    tracker.set_launch_preset(conn, iid, model="opus", effort="max")
    assert talkacts.write_now(conn, iid, "sonnet", "high", "Opus 5.5 high") == {"model": "opus", "effort": "max"}
    assert _logs(conn, iid) == ["[모델] Opus 5.5 high → Sonnet high (지금 세션)"]


def test_undo_leaves_a_live_sessions_options_alone(conn):
    iid = sd.issue_with_session(conn)
    p = sd.respawn_state(["--bg", "--model", "sonnet", "--effort", "high"])
    fields = {"model": ["opus"], "effort": ["high"], "sid": [sd.SID], "fm": ["opus"], "fe": ["high"]}
    code, obj = talkacts.undo(conn, iid, fields, registry=[sd.reg(status="busy")])
    assert (code, obj) == (200, {"ok": True, "session": "live"})
    with open(p, encoding="utf-8") as f:
        assert json.load(f)["respawnFlags"] == ["--bg", "--model", "sonnet", "--effort", "high"]
    assert tracker.get(conn, iid)["launch_model"] == "opus"


def test_undo_without_a_session_touches_only_the_issue(conn):
    iid = tracker.create(conn, "세션 없음", size="S")
    assert talkacts.undo(conn, iid, {"model": ["fable"], "effort": ["max"]}, registry=None) == \
        (200, {"ok": True, "session": "none"})
    assert tracker.get(conn, iid)["launch_effort"] == "max"


def test_undo_refuses_a_session_of_another_issue(conn):
    iid = tracker.create(conn, "남의 세션", size="S")
    assert talkacts.undo(conn, iid, {"model": [""], "effort": [""], "sid": [sd.SID]}, registry=[])[0] == 400


def test_undo_restores_issue_values_and_a_stopped_sessions_options(conn):
    iid = sd.issue_with_session(conn)
    tracker.set_launch_preset(conn, iid, model="sonnet", effort="high")
    p = sd.respawn_state(["--bg", "--model", "sonnet", "--effort", "high"])
    fields = {"model": [""], "effort": [""], "sid": [sd.SID], "fm": ["opus"], "fe": [""]}
    assert talkacts.undo(conn, iid, fields, registry=[]) == (200, {"ok": True, "session": "restored"})
    row = tracker.get(conn, iid)
    assert (row["launch_model"], row["launch_effort"]) == ("", "")
    with open(p, encoding="utf-8") as f:
        assert json.load(f)["respawnFlags"] == ["--bg", "--model", "opus"]
    assert _logs(conn, iid)[0] == "[모델] 되돌림 · 정하지 않음"


def test_undo_reports_failed_when_the_sessions_options_cannot_be_read(conn):
    iid = sd.issue_with_session(conn)
    fields = {"model": [""], "effort": [""], "sid": [sd.SID], "fm": ["opus"], "fe": ["high"]}
    assert talkacts.undo(conn, iid, fields, registry=[]) == (200, {"ok": True, "session": "failed"})


def test_undo_restores_the_issue_even_when_the_saved_session_value_is_off_the_list(conn):
    """세션 저장 옵션의 전 값이 목록 밖(CLI 가 쓴 `opus[1m]`)이면 세션 옵션만 못 되돌리고 이슈 값은 되돌린다."""
    iid = sd.issue_with_session(conn)
    tracker.set_launch_preset(conn, iid, model="sonnet", effort="high")
    p = sd.respawn_state(["--bg", "--model", "sonnet", "--effort", "high"])
    fields = {"model": ["opus"], "effort": ["high"], "sid": [sd.SID], "fm": ["opus[1m]"], "fe": [""]}
    assert talkacts.undo(conn, iid, fields, registry=[]) == (200, {"ok": True, "session": "failed"})
    row = tracker.get(conn, iid)
    assert (row["launch_model"], row["launch_effort"]) == ("opus", "high")
    with open(p, encoding="utf-8") as f:
        assert json.load(f)["respawnFlags"] == ["--bg", "--model", "sonnet", "--effort", "high"]


def test_act_reports_a_db_error_as_such(conn, monkeypatch):
    import sqlite3
    iid = tracker.create(conn, "잠김", size="S")
    monkeypatch.setattr(tracker, "set_pinned", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    code, obj = talkacts.act(conn, iid, "pin", {"on": ["1"]}, registry=[])
    assert code == 500 and obj["error"] == "관제소 DB 오류 — database is locked"


def test_act_dispatches_and_refuses_unknown_ops(conn):
    iid = tracker.create(conn, "조작", size="S")
    assert talkacts.act(conn, iid, "pin", {"on": ["1"]}, registry=[])[0] == 200
    assert talkacts.act(conn, iid, "model", {"model": ["opus"], "effort": ["low"]}, registry=[])[0] == 200
    assert talkacts.act(conn, iid, "nope", {}, registry=[])[0] == 404


def test_talk_route_paths():
    assert console.talk_op("/issues/5/talk/pin") == (5, "pin")
    assert console.talk_op("/issues/5/talk/model-undo") == (5, "model-undo")
    assert console.talk_op("/issues/5/talk/flow") is None
    assert not console.is_talk_op("/issues/5/sessionchat/model")


def test_talk_route_keeps_blank_values_for_undo(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    c0 = tracker.connect()
    iid = tracker.create(c0, "라우트", size="S")
    tracker.set_launch_preset(c0, iid, model="opus", effort="high")
    c0.close()
    with LiveConsole() as c:
        st, _h, body = _post_form(c.base, f"/issues/{iid}/talk/model-undo", {"token": "bad", "model": "", "effort": ""})
        assert st == 403
        st, h, body = _post_form(c.base, f"/issues/{iid}/talk/model-undo", {"token": "tok", "model": "", "effort": ""})
        assert st == 200 and h["Content-Type"].startswith("application/json") and json.loads(body)["ok"] is True
    c1 = tracker.connect()
    row = tracker.get(c1, iid)
    c1.close()
    assert (row["launch_model"], row["launch_effort"]) == ("", "")


def test_relaunch_kind(conn, monkeypatch):
    import datetime as dt

    import preflight
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    now = dt.datetime(2026, 10, 12, 15, 0, 0)
    iid = tracker.create(conn, "띄울 갈래", size="M")
    assert talkacts.relaunch_kind(conn, iid, tracker.get(conn, iid), registry=[], now=now) == "launch"
    assert talkacts.relaunch_kind(conn, iid, tracker.get(conn, iid), registry=None, now=now) == ""
    sd.ended_round(conn, iid)
    assert talkacts.relaunch_kind(conn, iid, tracker.get(conn, iid), registry=[], now=now) == "next"
    done = tracker.create(conn, "닫힌 처음", size="M")
    tracker.update(conn, done, state="done")
    assert talkacts.relaunch_kind(conn, done, tracker.get(conn, done), registry=[], now=now) == ""
    idea = tracker.create(conn, "조각", kind="idea")    # 조각은 이슈가 아니다 — 대화에서 띄우지 않는다(`handle_session_launch` 와 같은 자)
    assert talkacts.relaunch_kind(conn, idea, tracker.get(conn, idea), registry=[], now=now) == ""
