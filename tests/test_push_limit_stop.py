"""한도로 선 push 세션은 「진행 중」이 아니다(이슈 #20307).

12-10~11 실측: edge-push 세션 79e93f92 이 주간 한도 글로 선 뒤 회차 다섯이 「진행 중인 push 세션이 있다」로 접혔다.
한도 깨우기는 push 잡을 일부러 건너뛰므로(잡 표지 `limit_wake: False`) 아무도 그 세션을 풀지 않았다. 이 그물이 지키는 것:
한도 글로 선 세션 → 진행 중 아님·다음 회차가 그것을 끄고 띄운다, 한도 글이 아닌 산 세션 → 그대로 진행 중.
"""
import json

import pytest

import batch
import dispatch
import notify
import tracker
import transcript
import transcript_data as td
from helpers import mark_catalog_registered

LIMIT_TEXT = "You've hit your weekly limit · resets Dec 14, 2pm (Asia/Seoul)"


def _limit_row():
    r = td.answer(LIMIT_TEXT, ts="2026-12-10T09:43:00.000Z")
    r.update({"isApiErrorMessage": True, "error": "rate_limit", "uuid": "u-1"})
    return r


def _job(conn):
    jid = tracker.batch_job_create(conn, "cut-gate-effect", "cut-gate-effect", "절단 보류 게이트 효과 측정")
    mark_catalog_registered(conn)
    tracker.batch_mark_run(conn, jid, None, "", True, "세션 deadbeef 발사", consume=False)
    return jid


@pytest.fixture
def push(monkeypatch, tmp_path):
    """push 잡 한 행 + 산 세션 deadbeef(sid s-1) + 그 세션의 기록 파일. `write(rows)` 로 기록을 바꾼다."""
    conn = tracker.connect()
    jid = _job(conn)
    conn.close()
    path = tmp_path / "s-1.jsonl"

    def write(rows):
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    write([td.user("게이트 돌려라"), td.answer("REMOTE-RUN 끝")])
    rows = [{"id": "deadbeef", "sid": "s-1", "kind": "background", "state": "blocked"}]
    monkeypatch.setattr(dispatch, "agents", lambda: rows)
    monkeypatch.setattr(transcript, "path_for", lambda sid: str(path) if sid == "s-1" else None)
    stops, notes = [], []
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: stops.append(bg) or (True, f"Stopped {bg}"))
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: notes.append((kind, title, kw.get("body", ""))))
    return {"jid": jid, "write": write, "stops": stops, "notes": notes, "rows": rows}


def test_다른_PC_의_세션도_끝났으면_끝난_것이다(push):
    push["rows"][0].update(state="done", pc="w1", lost=False)
    assert batch.push_session_state(push["jid"]) == ("", "")
    push["rows"][0].update(state="working")
    assert batch.push_session_state(push["jid"]) == ("deadbeef", "running")


def test_live_session_without_limit_text_stays_running(push):
    """한도 글이 아닌 산 세션은 그대로 진행 중이다 — 끄지 않고 접는다."""
    assert batch.push_session_state(push["jid"]) == ("deadbeef", "running")
    assert batch.running_push_session(push["jid"]) == "deadbeef"
    ok, why = batch.push_session_idle(job={"id": push["jid"], "key": "edge-push"})
    assert ok is False and "진행 중인 push 세션 deadbeef" in why
    assert push["stops"] == [] and push["notes"] == []


def test_limit_stopped_session_is_not_running_and_gets_stopped(push):
    """한도 글로 선 세션 → 진행 중 아님. 게이트가 그 세션을 끄고 띄우며, 끈 일을 셋째 값과 알림으로 남긴다."""
    push["write"]([td.user("게이트 돌려라"), td.answer("REMOTE-RUN 끝"), _limit_row()])
    assert batch.push_session_state(push["jid"]) == ("deadbeef", "limit")
    assert batch.running_push_session(push["jid"]) == "", "머지 큐 카드도 「지금 push」 단추를 세운다"
    res = batch.push_session_idle(job={"id": push["jid"], "key": "edge-push"})
    assert res[0] is True and len(res) == 3 and "edge-push 세션 deadbeef 을 껐다" in res[2]
    assert push["stops"] == ["deadbeef"]
    assert [n[0] for n in push["notes"]] == ["push_resume"] and "deadbeef" in push["notes"][0][1]


def test_spoken_after_limit_counts_as_running(push):
    """한도 글 뒤에 사람 글이 이어졌으면 다시 도는 중일 수 있다 — 끄지 않는다."""
    push["write"]([td.answer("REMOTE-RUN 끝"), _limit_row(), td.user("이어서 해라")])
    assert batch.push_session_state(push["jid"]) == ("deadbeef", "running")


def test_unreadable_transcript_counts_as_running(push, monkeypatch):
    """기록을 못 찾으면 진행 중으로 둔다 — 산 세션 위에 둘째를 띄우는 쪽이 접는 쪽보다 비싸다."""
    monkeypatch.setattr(transcript, "path_for", lambda sid: None)
    assert batch.push_session_state(push["jid"]) == ("deadbeef", "running")


def test_stop_failure_folds_and_alerts(push, monkeypatch):
    """`claude stop` 이 못 껐으면(없는 id 에도 rc 0 — 출력 판정) 접고 요구 알림을 낸다. 둘째 세션을 띄우지 않는다."""
    push["write"]([td.answer("REMOTE-RUN 끝"), _limit_row()])
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: (False, "No job matching deadbeef"))
    ok, why = batch.push_session_idle(job={"id": push["jid"], "key": "edge-push"})
    assert ok is False and "못 껐다" in why and "No job matching" in why
    assert [n[0] for n in push["notes"]] == ["batch"]


def test_finished_session_is_none(push):
    push["write"]([td.answer("REMOTE-RUN 끝"), _limit_row()])
    push["rows"][0]["state"] = "done"
    assert batch.push_session_state(push["jid"]) == ("", "")
    assert batch.push_session_idle(job={"id": push["jid"]}) == (True, "진행 중인 push 세션 없음")


def test_launch_appends_gate_note_under_launch_line(monkeypatch):
    """게이트의 셋째 값은 발사 줄 **아래 줄**에 붙는다 — 발사 줄은 그대로라 다음 회차의 진행 중 판정이 새 세션을 읽는다."""
    from unittest import mock
    with mock.patch.dict(batch.CATALOG, {"t-ses": {"name": "t", "action": "session", "seed": [], "payload": "p",
                                                   "gate": "t_note"}}, clear=False), \
         mock.patch.dict(batch.GATES, {"t_note": lambda manual=False: (True, "끔", "옛 세션 deadbeef 을 껐다")},
                         clear=False), \
         mock.patch.object(batch.dispatch, "launch_place_open", return_value=("/tmp", None)), \
         mock.patch.object(batch.dispatch, "run_claude", return_value=("lbl", 0, "backgrounded · abcd1234")):
        ok, detail, consume = batch._launch({"id": 1, "key": "t-ses", "catalog_key": "t-ses"}, {"at": "06:00"})
    assert ok is True and consume is True
    assert detail.splitlines()[-1] == "옛 세션 deadbeef 을 껐다"
    assert tracker.launch_bg_id(detail) == "abcd1234"


@pytest.mark.parametrize("state", ["stopped", "failed"])
def test_stopped_session_is_none(push, state):
    """끈 세션(`stopped`, stop 뒤 `failed` 로 남은 것도)은 목록에 남아도 진행 중도 한도도 아니다 — 또 끄려 들면 헛경보가 난다."""
    push["write"]([td.answer("REMOTE-RUN 끝"), _limit_row()])
    push["rows"][0]["state"] = state
    assert batch.push_session_state(push["jid"]) == ("", "")
    assert batch.push_session_idle(job={"id": push["jid"]})[0] is True and push["stops"] == []


def test_working_session_with_limit_tail_stays_running(push):
    """목록이 일하는 중(`working`)이라면 기록 끝이 한도 글이어도 진행 중이다 — 끄지 않는다."""
    push["write"]([td.answer("REMOTE-RUN 끝"), _limit_row()])
    push["rows"][0]["state"] = "working"
    assert batch.push_session_state(push["jid"]) == ("deadbeef", "running")

