"""팀 콘솔 P4 머지 전 리뷰 C1 — 맥박의 `id8`·`issue` 는 그 실행기가 보고한 일과 맞을 때만 믿는다(이슈 #1159).

리뷰어 탐침의 재현: 멤버 bob 의 실행기가 맥박에 새 sid 와 alice 세션의 id8(그리고 alice 의 이슈)을 싣는다. 고치기 전에는
그 행이 `session_status` 에 그대로 들어가 alice 세션에 가는 대화·코드 우편·멈춤·diff·이어달리기가 bob 의 실행기로 갔고,
그 이슈 번호로 alice 이슈의 새 발사를 막았다. 고친 뒤에는 그 행이 남되(맥박은 실패하지 않는다) id8·이슈 칸이 비고,
세션 경로를 고르는 자리는 모두 alice 의 실행기를 낸다.

격리: 진짜 세션 발사 없음(`dispatch.subprocess` 는 부르면 터진다), DB 는 뿌리 conftest 의 임시 자리다.
"""
import json
import os
import subprocess
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import dispatch
import executor_api
import issues
import livediff
import people
import sesstoken
import tracker
import work
from helpers import _REAL_RUN_CLAUDE, _REAL_RESUME_CLAUDE, _REAL_STOP_SESSION

SID_A = "11111111-2222-4333-8444-555555555555"     # alice 세션
ID8_A = SID_A[:8]
SID_B = "99999999-2222-4333-8444-555555555555"     # bob 이 지어낸 새 sid
ID8_B = "bbbb2222"                                   # bob 의 제 세션


@pytest.fixture(autouse=True)
def _real_dispatch(monkeypatch):
    monkeypatch.setattr(dispatch, "run_claude", _REAL_RUN_CLAUDE)
    monkeypatch.setattr(dispatch, "resume_claude", _REAL_RESUME_CLAUDE)
    monkeypatch.setattr(dispatch, "stop_session", _REAL_STOP_SESSION)
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: None)

    def _no_proc(*a, **kw):
        raise AssertionError(f"subprocess 금지: {a[:1]}")
    monkeypatch.setattr(dispatch, "subprocess",
                        types.SimpleNamespace(run=_no_proc, TimeoutExpired=subprocess.TimeoutExpired))
    yield
    auth.clear()


@pytest.fixture
def team(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    tracker.connect().close()


@pytest.fixture
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _executor(conn, login, name):
    uid = people.add(conn, login, role="member")
    eid, _tok = people.executor_new(conn, uid, name)
    conn.execute("UPDATE executor SET hello=?, last_beat=? WHERE id=?",
                 (json.dumps({"max_sessions": 4}), tracker._now(), eid))
    conn.execute("UPDATE user SET default_executor=? WHERE id=?", (eid, uid))
    conn.commit()
    return uid, eid


def _launched(conn, eid, uid, iid, id8, *, session_row=None):
    """`eid` 실행기에 발사 일을 넣고 내준 뒤 `done`(결과 id8)으로 보고한다 — 실행기가 그 세션을 띄웠다는 콘솔 장부."""
    payload = {"prompt": "p", "seq": f"i{iid}x1", "cwd": "/w"}
    if session_row is not None:
        payload["session_row"] = session_row
    wid = work.enqueue(conn, "launch", payload, executor_id=eid, issue_id=iid, requested_by=str(uid))
    assert [r["id"] for r in work.lease(conn, eid, free=1)] == [wid]
    executor_api.report(eid, wid, {"state": "done", "result": {"rc": 0, "id8": id8, "via": "x"}})
    return wid


def _beat_sess(sid, id8, issue, wid, *, live=True, cwd="/w/alice"):
    return {"sid": sid, "id8": id8, "issue": issue, "work": wid, "live": live, "state": "working", "cwd": cwd}


def _later(sec=30):
    """맥박을 받은 시각을 뒤로 — 탐침에서 bob 의 행이 alice 의 행보다 최근이어야 옛 `received DESC` 고르기가 드러난다."""
    return work._now(sec)


def _row(conn, sid):
    r = conn.execute("SELECT * FROM session_status WHERE sid=?", (sid,)).fetchone()
    return dict(r) if r is not None else None


def _work_rows(conn, kind):
    return [dict(r) for r in conn.execute("SELECT * FROM work WHERE kind=? ORDER BY id", (kind,))]


@pytest.fixture
def scene(team, conn):
    """alice 의 실행기가 이슈 #a 의 세션(SID_A·ID8_A)을 띄웠고 맥박이 그 세션을 올렸다. bob 도 실행기가 있다."""
    ua, ea = _executor(conn, "alice", "a-laptop")
    ub, eb = _executor(conn, "bob", "b-laptop")
    ia = tracker.create(conn, "alice 의 이슈", size="M")
    tracker.add_session(conn, ia, "t", "", ID8_A, executor_id=ea)
    wa = _launched(conn, ea, ua, ia, ID8_A)
    executor_api.beat(ea, {"sessions": [_beat_sess(SID_A, ID8_A, ia, wa)]})
    return types.SimpleNamespace(ua=ua, ea=ea, ub=ub, eb=eb, ia=ia, wa=wa)


def test_verified_beat_row_keeps_id8_and_issue(scene, conn):
    """양 상태의 정상 쪽 — 제 실행기가 보고한 발사 일의 id8·이슈와 맞는 맥박 행은 지금처럼 그 칸을 적는다."""
    r = _row(conn, SID_A)
    assert (r["id8"], r["issue_id"], r["work_id"], r["executor_id"]) == (ID8_A, scene.ia, scene.wa, scene.ea)
    data = json.loads(r["data"])
    assert data["id8"] == ID8_A and data["issue"] == scene.ia
    assert tracker.sessions_for(conn, scene.ia)[0]["claude_sid"] == SID_A        # sessionId 도 채웠다


@pytest.mark.parametrize("which", ["no-work", "alice-work", "own-work-other-id8"])
def test_forged_id8_and_issue_are_blanked_not_dropped(scene, conn, which):
    """리뷰 C1 탐침 — bob 의 맥박이 alice 의 id8·이슈를 실어도 그 행은 칸이 빈 채로 남는다(맥박은 실패하지 않는다).
    실어 보낸 일 번호가 없든, alice 의 일이든, 제 일이지만 그 결과 id8 이 다르든 같다."""
    own = _launched(conn, scene.eb, scene.ub, None, ID8_B)
    wid = {"no-work": None, "alice-work": scene.wa, "own-work-other-id8": own}[which]
    out = executor_api.beat(scene.eb, {"sessions": [_beat_sess(SID_B, ID8_A, scene.ia, wid)]})
    assert {k: out[k] for k in ("ok", "cancel")} == {"ok": True, "cancel": []}       # `pool` 칸은 #1163
    r = _row(conn, SID_B)
    assert r is not None and r["executor_id"] == scene.eb
    assert (r["id8"], r["issue_id"], r["work_id"]) == ("", None, None)
    data = json.loads(r["data"])
    assert data["id8"] == "" and data["issue"] is None and data["live"] is True
    # alice 의 행·세션 행은 그대로
    assert _row(conn, SID_A)["executor_id"] == scene.ea
    assert [s["executor_id"] for s in tracker.sessions_for(conn, scene.ia)] == [scene.ea]


def test_forged_claim_logs_one_stderr_line(scene, conn, capsys):
    capsys.readouterr()
    executor_api.beat(scene.eb, {"sessions": [_beat_sess(SID_B, ID8_A, scene.ia, None)]})
    lines = [l for l in capsys.readouterr().err.splitlines() if SID_B in l]
    assert len(lines) == 1 and scene.eb in lines[0]


def test_forged_beat_cannot_steal_session_routing(scene, conn):
    """대화·코드 우편·멈춤·늦춘 멈춤·diff·이어달리기가 bob 의 맥박 뒤에도 alice 의 실행기로 간다."""
    executor_api.beat(scene.eb, {"sessions": [_beat_sess(SID_B, ID8_A, scene.ia, scene.wa, cwd="/w/bob")]},
                      now=_later())
    assert dispatch._session_target(conn, sid=SID_A) == (scene.ea, scene.ia)
    assert dispatch._session_target(conn, id8=ID8_A) == (scene.ea, scene.ia)

    auth.bind(auth.Principal(scene.ua, "member", "cookie"))
    dispatch.chat_work(conn, SID_A, "secret text from alice", issue_id=scene.ia)
    assert [w["executor_id"] for w in _work_rows(conn, "chat")] == [scene.ea]
    dispatch.post_code_mail(SID_A, "전문", "짧게", {"items": 1})
    assert [w["executor_id"] for w in _work_rows(conn, "code_mail")] == [scene.ea]
    assert dispatch.stop_session(ID8_A)[0] is True
    dispatch.schedule_stop(conn, ID8_A)
    assert [w["executor_id"] for w in _work_rows(conn, "stop")] == [scene.ea, scene.ea]

    row, _last, new_id = livediff.team_diff(conn, ID8_A)
    assert row["executor_id"] == scene.ea
    [d] = _work_rows(conn, "diff")
    assert d["id"] == new_id and d["executor_id"] == scene.ea and json.loads(d["payload"])["cwd"] == "/w/alice"

    assert issues._relay_executor(conn, ID8_A) == scene.ea
    auth.bind(auth.Principal(scene.ua, "member", "session", executor_id=scene.ea, issue_id=scene.ia, id8=ID8_A))
    assert issues._relay_executor(conn, ID8_A) == scene.ea


def test_forged_issue_cannot_block_another_issues_launch(scene, conn):
    """bob 의 맥박이 alice 이슈 번호로 산 세션을 올려도 alice 이슈의 새 발사를 막지 못한다(alice 세션은 끝났다)."""
    executor_api.beat(scene.ea, {"sessions": []})                       # alice 세션은 끝나 맥박에서 빠졌다
    assert issues.launch_blocked(conn, scene.ia) is None
    executor_api.beat(scene.eb, {"sessions": [_beat_sess(SID_B, ID8_A, scene.ia, None)]})
    assert issues.launch_blocked(conn, scene.ia) is None
    # 제 실행기가 보고한 세션이면 지금처럼 막는다(양 상태의 정상 쪽)
    executor_api.beat(scene.ea, {"sessions": [_beat_sess(SID_A, ID8_A, scene.ia, scene.wa)]})
    assert "산 세션" in (issues.launch_blocked(conn, scene.ia) or "")


def test_forged_launch_result_does_not_outrank_the_first_claim(scene, conn):
    """bob 이 제 이슈의 발사 결과에 alice 의 id8 을 적어 보내도(콘솔 장부상 「그 실행기가 보고한 일」), 그 id8 의 경로는
    먼저 그 id8 을 보고한 alice 의 실행기다. 그 id8 은 alice 에 귀속돼 있어 bob 이슈에 세션 행이 지어지지 않고 맥박 행의
    칸도 빈다(2회차 R2-C1 — `test_team_session_owner`). alice 이슈의 발사도 막히지 않는다."""
    ib = tracker.create(conn, "bob 의 이슈", size="M")
    wb = _launched(conn, scene.eb, scene.ub, ib, ID8_A, session_row={"auto_next": 0, "ctx_max": 70})
    assert tracker.sessions_for(conn, ib) == []                                       # bob 이슈에 세션 행 없음
    executor_api.beat(scene.eb, {"sessions": [_beat_sess(SID_B, ID8_A, ib, wb)]}, now=_later())
    assert _row(conn, SID_B)["id8"] == ""                                             # 귀속이 bob 이 아니다
    assert dispatch._session_target(conn, id8=ID8_A)[0] == scene.ea
    assert dispatch._session_target(conn, sid=SID_A)[0] == scene.ea
    assert livediff.team_diff(conn, ID8_A)[0]["executor_id"] == scene.ea
    executor_api.beat(scene.ea, {"sessions": []})
    assert issues.launch_blocked(conn, scene.ia) is None


def test_unreported_launch_leaves_id8_blank_for_one_beat_then_fills(team, conn):
    """장부 줄이 다음 맥박으로 밀린 발사(콘솔 일이 아직 `leased`)는 한 맥박 동안 id8 없는 행이고, 토큰은 그 맥박의
    걸러진 목록으로 정산된다. 결과가 닿은 다음 맥박에 칸이 찬다."""
    ua, ea = _executor(conn, "alice", "a-laptop")
    ia = tracker.create(conn, "밀린 장부", size="M")
    wid = work.enqueue(conn, "launch", {"prompt": "p"}, executor_id=ea, issue_id=ia, requested_by=str(ua))
    [r] = work.lease(conn, ea, free=1)
    executor_api._out(conn, ea, r)                                       # 토큰 발급
    executor_api.beat(ea, {"sessions": [_beat_sess(SID_A, ID8_A, ia, wid)]})
    assert (_row(conn, SID_A)["id8"], _row(conn, SID_A)["issue_id"]) == ("", None)
    executor_api.beat(ea, {"journal": [{"work": wid, "state": "done", "result": {"rc": 0, "id8": ID8_A}}],
                           "sessions": [_beat_sess(SID_A, ID8_A, ia, wid)]})
    assert (_row(conn, SID_A)["id8"], _row(conn, SID_A)["issue_id"]) == (ID8_A, ia)
    tok = conn.execute("SELECT id8, dies_at FROM session_token WHERE work_id=?", (wid,)).fetchone()
    assert tok["id8"] == ID8_A and tok["dies_at"] == ""


def test_chat_revival_id8_is_verified_by_the_chat_work(scene, conn):
    """대화가 되살린 세션 — 맥박이 싣는 일 번호가 `chat` 일이고 그 결과 id8 이 맞으면 믿는다."""
    wid = dispatch.chat_work(conn, SID_A, "hi", issue_id=scene.ia, resume_cwd="/w")
    work.lease(conn, scene.ea, free=0)
    executor_api.report(scene.ea, wid, {"state": "done", "result": {"mode": "resume", "id8": ID8_A}})
    executor_api.beat(scene.ea, {"sessions": [_beat_sess(SID_A, ID8_A, scene.ia, wid)]})
    r = _row(conn, SID_A)
    assert (r["id8"], r["issue_id"], r["work_id"]) == (ID8_A, scene.ia, wid)
