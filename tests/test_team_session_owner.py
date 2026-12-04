"""팀 콘솔 P4 머지 전 리뷰 2회차 R2-C1·R2-I1 — 세션 id8 의 귀속 자리 하나(이슈 #1159).

id8 마다 그 id8 을 처음 보고한 실행기를 한 번 적고 바꾸지 않는다(`sessowner`). 토큰 묶기(`dispatch._bind_session`),
경로(`dispatch._session_target`), diff(`livediff.team_diff`), 세션 상태(`sessionlist.sessview`), 발사 가드
(`issues.launch_blocked`), 이어달리기(`issues._relay_executor`)가 모두 그 자리를 본다. 맥박의 sid 행은 귀속 자리(또는
이슈 세션 행)가 다른 실행기로 아는 세션이면 적지 않는다. 세션 토큰의 relay·keep-session 은 대상 세션의 귀속 실행기가
토큰의 실행기와 같을 때만이다.

리뷰어 탐침 셋의 재현:
- (a) bob 이 제 발사 결과에 alice 의 id8 을 적는다 → bob 의 토큰은 alice 의 세션 토큰이 되지 않는다.
- (b) alice 세션이 끝나 맥박 행이 지워진 뒤 bob 이 그 full sid 를 맥박에 싣는다 → alice 의 되살림 대화·토큰은 alice 의
  실행기로 간다.
- (c) alice 가 대화로 되살아난 뒤에도(일 번호가 커져도) bob 의 앞선 지어낸 행은 team_diff·sessview·_session_target 에서
  진다.

격리: 진짜 세션 발사 없음(`dispatch.subprocess` 는 부르면 터진다), DB 는 뿌리 conftest 의 임시 자리다.
"""
import json
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import dispatch
import executor_api
import issues
import livediff
import sessionlist
import sessowner
import tracker
import work
from test_team_session_claims import (  # noqa: F401 — fixture 들(`_real_dispatch` 는 autouse)
    ID8_A, ID8_B, SID_A, SID_B, _beat_sess, _executor, _later, _real_dispatch, _row, _work_rows, conn, scene, team)

NEW = "cccc3333"
NEW_SID = "cccc3333-2222-4333-8444-555555555555"


def _lease_token(conn, eid, wid):
    """`eid` 가 일 `wid` 를 끌어가며 받은 세션 토큰 글자."""
    rows = work.lease(conn, eid, free=1)
    [r] = [r for r in rows if r["id"] == wid]
    return executor_api._out(conn, eid, r)["payload"]["token"]


def _launch_with_token(conn, eid, uid, iid, id8, *, session_row=None):
    payload = {"prompt": "p", "seq": f"i{iid}x1", "cwd": "/w"}
    if session_row is not None:
        payload["session_row"] = session_row
    wid = work.enqueue(conn, "launch", payload, executor_id=eid, issue_id=iid, requested_by=str(uid))
    tok = _lease_token(conn, eid, wid)
    executor_api.report(eid, wid, {"state": "done", "result": {"rc": 0, "id8": id8, "via": "x"}})
    return wid, tok


def _principal(conn, tok):
    return auth._session_token_principal(conn, tok)


def _tok_row(conn, wid):
    return dict(conn.execute("SELECT * FROM session_token WHERE work_id=?", (wid,)).fetchone())


def _relay_form(old, prompt="next"):
    return {"old_id8": [old], "cwd": ["/w"], "prompt": [prompt], "stop": ["1"]}


def _owner_row(conn, id8):
    r = conn.execute("SELECT * FROM session_owner WHERE id8=?", (id8,)).fetchone()
    return dict(r) if r is not None else None


# ── 귀속 자리 자체 ───────────────────────────────────────────────────────────

def test_first_report_attributes_the_id8_once(scene, conn):
    """정상 발사의 기록 몫이 id8 을 그 실행기에 귀속한다 — 일 번호와 함께, 한 번."""
    r = _owner_row(conn, ID8_A)
    assert (r["executor_id"], r["work_id"]) == (scene.ea, scene.wa) and r["at"]
    assert sessowner.owner(conn, ID8_A) == scene.ea
    assert sessowner.claim(conn, ID8_A, scene.eb, work_id=999) == scene.ea          # 덮어쓰지 않는다
    assert _owner_row(conn, ID8_A) == r


# ── (a) 토큰 다시 묶기 ───────────────────────────────────────────────────────

def test_forged_launch_result_does_not_rebind_bobs_token(scene, conn, capsys):
    """R2-C1(a) 탐침 — bob 이 제 이슈 발사 결과에 alice 의 id8 을 적어도 bob 의 토큰은 그 id8 에 묶이지 않고, 그 토큰의
    relay·keep-session 은 거절된다. bob 이슈에 alice id8 의 세션 행도 생기지 않는다."""
    ib = tracker.create(conn, "bob 의 이슈", size="M")
    capsys.readouterr()
    wb, tok = _launch_with_token(conn, scene.eb, scene.ub, ib, ID8_A,
                                 session_row={"auto_next": 0, "ctx_max": 70})
    err = [l for l in capsys.readouterr().err.splitlines() if ID8_A in l and scene.eb in l]
    assert len(err) == 1
    assert _tok_row(conn, wb)["id8"] == ""
    assert sessowner.owner(conn, ID8_A) == scene.ea
    assert tracker.sessions_for(conn, ib) == []
    me = _principal(conn, tok)
    assert (me.via, me.executor_id, me.id8) == ("session", scene.eb, "")
    auth.bind(me)
    code, out = issues.handle_relay_issue_api(scene.ia, _relay_form(ID8_A, "EVIL PROMPT FROM BOB"))
    assert code == 403, out
    assert not [w for w in _work_rows(conn, "launch") if "EVIL" in w["payload"]]
    assert _work_rows(conn, "stop") == []
    code, _out = issues.handle_keep_session_api(scene.ia, ID8_A)
    assert code == 403


def test_session_token_relay_and_keep_need_the_owner_executor(scene, conn):
    """심층 방어 — 어떤 길로든 bob 실행기의 토큰에 alice 의 id8 이 묶여 있어도(옛 행) relay·keep-session 은 대상 세션의
    귀속 실행기가 토큰의 실행기와 같을 때만 통과한다."""
    ib = tracker.create(conn, "bob 의 이슈", size="M")
    wb = work.enqueue(conn, "launch", {"prompt": "p"}, executor_id=scene.eb, issue_id=ib, requested_by=str(scene.ub))
    tok = _lease_token(conn, scene.eb, wb)
    conn.execute("UPDATE session_token SET id8=? WHERE work_id=?", (ID8_A, wb))
    conn.commit()
    me = _principal(conn, tok)
    assert (me.executor_id, me.id8) == (scene.eb, ID8_A)
    auth.bind(me)
    code, out = issues.handle_relay_issue_api(scene.ia, _relay_form(ID8_A, "EVIL PROMPT FROM BOB"))
    assert code == 403, out
    assert not [w for w in _work_rows(conn, "launch") if "EVIL" in w["payload"]]
    assert issues.handle_keep_session_api(scene.ia, ID8_A)[0] == 403
    with pytest.raises(PermissionError):
        issues._relay_executor(conn, ID8_A)


def test_owner_session_token_relay_and_keep_still_pass(scene, conn):
    """정상 쪽 — alice 의 세션 토큰은 제 세션을 잇고 살려 둔다. 새 세대는 새 id8 이라 같은 실행기에 귀속된다."""
    tok_wid = work.enqueue(conn, "resume", {"session_id": SID_A, "prompt": "p", "cwd": "/w"}, executor_id=scene.ea,
                           issue_id=scene.ia, requested_by=str(scene.ua))
    tok = _lease_token(conn, scene.ea, tok_wid)
    executor_api.report(scene.ea, tok_wid, {"state": "done", "result": {"ok": True, "id8": ID8_A}})
    me = _principal(conn, tok)
    assert (me.executor_id, me.id8) == (scene.ea, ID8_A)
    auth.bind(me)
    assert issues.handle_keep_session_api(scene.ia, ID8_A)[0] == 200
    code, out = issues.handle_relay_issue_api(scene.ia, _relay_form(ID8_A))
    assert code == 200, out
    [new] = [w for w in _work_rows(conn, "launch") if w["id"] == out["work"]]
    assert new["executor_id"] == scene.ea
    work.lease(conn, scene.ea, free=4)
    executor_api.report(scene.ea, new["id"], {"state": "done", "result": {"rc": 0, "id8": NEW, "via": "x"}})
    assert sessowner.owner(conn, NEW) == scene.ea
    assert dispatch._session_target(conn, id8=NEW)[0] == scene.ea


# ── (b) 끝난 세션의 sid 차지 ─────────────────────────────────────────────────

@pytest.mark.parametrize("claimed_id8", ["", ID8_A])
def test_ended_sessions_sid_cannot_be_claimed_by_another_executor(scene, conn, capsys, claimed_id8):
    """R2-C1(b) 탐침 — alice 세션이 끝나 맥박 행이 지워진 뒤 bob 이 그 full sid 를 실어도 행이 적히지 않는다. alice 의
    되살림 대화와 그 일의 토큰은 alice 의 실행기로 간다."""
    executor_api.beat(scene.ea, {"sessions": []})
    assert _row(conn, SID_A) is None
    capsys.readouterr()
    executor_api.beat(scene.eb, {"sessions": [_beat_sess(SID_A, claimed_id8, None, None, cwd="/w/bob")]},
                      now=_later())
    assert _row(conn, SID_A) is None
    assert [l for l in capsys.readouterr().err.splitlines() if SID_A in l and scene.eb in l]
    executor_api.beat(scene.eb, {"transcripts": [{"sid": SID_A, "offset": 0, "data": "bob\n"}]})
    assert conn.execute("SELECT 1 FROM transcript_mirror WHERE sid=?", (SID_A,)).fetchone() is None
    assert dispatch._session_target(conn, sid=SID_A) == (scene.ea, scene.ia)

    auth.bind(auth.Principal(scene.ua, "member", "cookie"))
    wid = dispatch.chat_work(conn, SID_A, "secret revive text from alice", issue_id=scene.ia,
                             resume_cwd="/w", wake=True)
    [chat] = _work_rows(conn, "chat")
    assert chat["id"] == wid and chat["executor_id"] == scene.ea and json.loads(chat["payload"])["revive"] is True
    assert work.lease(conn, scene.eb, free=4) == []
    tok = _lease_token(conn, scene.ea, wid)
    me = _principal(conn, tok)
    assert me.executor_id == scene.ea and me.user_id != scene.ub      # 시킨 사람 몫(이 시험엔 요청 스레드가 없어 클로드 행)


def test_owner_reclaims_its_sid_row_taken_before_its_report(team, conn):
    """첫 맥박이 보고보다 앞선 틈에 다른 실행기가 그 sid 를 먼저 올렸어도, 보고가 닿아 귀속된 실행기의 맥박이 그 행을
    가져간다. 그 뒤 다른 실행기의 맥박은 그 sid 를 적지 못한다."""
    ua, ea = _executor(conn, "alice", "a-laptop")
    _ub, eb = _executor(conn, "bob", "b-laptop")
    ia = tracker.create(conn, "alice 의 이슈", size="M")
    wid = work.enqueue(conn, "launch", {"prompt": "p"}, executor_id=ea, issue_id=ia, requested_by=str(ua))
    _lease_token(conn, ea, wid)
    executor_api.beat(eb, {"sessions": [_beat_sess(SID_A, "", None, None, cwd="/w/bob")]})
    assert _row(conn, SID_A)["executor_id"] == eb
    with pytest.raises(LookupError):
        dispatch._session_target(conn, sid=SID_A)                  # 아직 아무에게도 귀속되지 않았다
    executor_api.beat(ea, {"journal": [{"work": wid, "state": "done", "result": {"rc": 0, "id8": ID8_A}}],
                           "sessions": [_beat_sess(SID_A, ID8_A, ia, wid)]})
    r = _row(conn, SID_A)
    assert (r["executor_id"], r["id8"], r["issue_id"]) == (ea, ID8_A, ia)
    executor_api.beat(eb, {"sessions": [_beat_sess(SID_A, "", None, None, cwd="/w/bob")]})
    assert _row(conn, SID_A)["executor_id"] == ea
    assert dispatch._session_target(conn, sid=SID_A)[0] == ea


def test_issue_session_row_of_another_executor_keeps_the_sid(scene, conn):
    """맥박 sid 행 — 귀속 자리가 아직 없어도 이슈 세션 행이 그 sid 를 다른 실행기로 알면 적지 않는다(옛 행)."""
    conn.execute("DELETE FROM session_owner")
    conn.commit()
    executor_api.beat(scene.ea, {"sessions": []})
    executor_api.beat(scene.eb, {"sessions": [_beat_sess(SID_A, "", None, None)]})
    assert _row(conn, SID_A) is None


# ── (c) 순서는 보고 시각 — 일 번호가 아니다 ───────────────────────────────────

def _forged_row(conn, eid, *, work_id, cwd="/w/bob"):
    """옛 코드가 남겼을 수 있는 bob 의 지어낸 행 — id8 이 alice 것이고 일 번호가 더 작다."""
    d = {"sid": SID_B, "id8": ID8_A, "issue": None, "work": work_id, "live": True, "state": "working", "cwd": cwd}
    conn.execute("INSERT INTO session_status(sid, id8, executor_id, issue_id, work_id, data, received)"
                 " VALUES (?, ?, ?, NULL, ?, ?, ?)", (SID_B, ID8_A, eid, work_id, json.dumps(d), _later(60)))
    conn.commit()


def test_revived_owner_still_wins_over_an_earlier_forged_row(scene, conn):
    """R2-I1 탐침 — bob 이 alice 의 id8 을 제 발사 결과로 적었고(일 번호 2), alice 는 그 뒤 대화로 되살아났다(일 번호가
    더 크다). team_diff·sessview·_session_target 이 모두 alice 를 낸다. 옛 코드가 남겼을 bob 의 행(일 번호가 더 작고
    id8 이 찬 행)이 있어도 같다."""
    ib = tracker.create(conn, "bob 의 이슈", size="M")
    wb, _tok = _launch_with_token(conn, scene.eb, scene.ub, ib, ID8_A, session_row={"auto_next": 0})
    executor_api.beat(scene.eb, {"sessions": [_beat_sess(SID_B, ID8_A, ib, wb, cwd="/w/bob")]})
    assert _row(conn, SID_B)["id8"] == ""                       # 귀속이 bob 이 아니라 칸이 빈다
    executor_api.beat(scene.ea, {"sessions": []})               # alice 세션이 끝났다
    auth.bind(auth.Principal(scene.ua, "member", "cookie"))
    wid = dispatch.chat_work(conn, SID_A, "hi", issue_id=scene.ia, resume_cwd="/w", wake=True)
    _lease_token(conn, scene.ea, wid)
    executor_api.report(scene.ea, wid, {"state": "done", "result": {"mode": "resume", "id8": ID8_A}})
    executor_api.beat(scene.ea, {"sessions": [_beat_sess(SID_A, ID8_A, scene.ia, wid, cwd="/w/alice")]})
    assert wid > wb
    conn.execute("DELETE FROM session_status WHERE sid=?", (SID_B,))
    _forged_row(conn, scene.eb, work_id=wb)

    assert dispatch._session_target(conn, id8=ID8_A) == (scene.ea, scene.ia)
    assert dispatch._session_target(conn, sid=SID_A) == (scene.ea, scene.ia)
    row, _last, _new = livediff.team_diff(conn, ID8_A)
    assert row["executor_id"] == scene.ea
    assert {json.loads(d["payload"])["cwd"] for d in _work_rows(conn, "diff")} == {"/w/alice"}
    v = sessionlist.sessview(conn, "", bg=ID8_A)
    assert v["executor_id"] == scene.ea and v["data"]["cwd"] == "/w/alice"
    executor_api.beat(scene.ea, {"sessions": []})
    assert issues.launch_blocked(conn, ib) is None              # bob 의 행은 alice id8 으로 어떤 이슈도 막지 못한다


def test_session_without_issue_routes_to_owner_not_forged_row(team, conn):
    """이슈 없는 세션 — 이슈 세션 행이 없으면 옛 ③ 이 일 번호 순으로 bob 의 행을 냈다. 귀속 자리가 alice 를 낸다."""
    ua, ea = _executor(conn, "alice", "a-laptop")
    _ub, eb = _executor(conn, "bob", "b-laptop")
    wa, _tok = _launch_with_token(conn, ea, ua, None, ID8_A)
    executor_api.beat(ea, {"sessions": [_beat_sess(SID_A, ID8_A, None, wa, cwd="/w/alice")]})
    _forged_row(conn, eb, work_id=0)
    assert dispatch._session_target(conn, id8=ID8_A) == (ea, None)
    assert livediff.team_diff(conn, ID8_A)[0]["executor_id"] == ea
    assert sessionlist.sessview(conn, "", bg=ID8_A)["executor_id"] == ea
    assert sessionlist.sessview(conn, SID_B, bg=ID8_A)["executor_id"] == ea


# ── 정상 쪽 — 같은 실행기의 다시 보고 ─────────────────────────────────────────

def test_resume_and_chat_revival_bind_their_tokens(scene, conn):
    """이어 띄우기·대화 되살림의 결과는 같은 실행기가 같은 id8 을 다시 보고한다 — 토큰이 묶이고 귀속은 그대로다."""
    rw = work.enqueue(conn, "resume", {"session_id": SID_A, "prompt": "p", "cwd": "/w"}, executor_id=scene.ea,
                      issue_id=scene.ia, requested_by=str(scene.ua))
    _lease_token(conn, scene.ea, rw)
    executor_api.report(scene.ea, rw, {"state": "done", "result": {"ok": True, "id8": ID8_A}})
    assert _tok_row(conn, rw)["id8"] == ID8_A
    auth.bind(auth.Principal(scene.ua, "member", "cookie"))
    cw = dispatch.chat_work(conn, SID_A, "hi", issue_id=scene.ia, resume_cwd="/w")
    _lease_token(conn, scene.ea, cw)
    executor_api.report(scene.ea, cw, {"state": "done", "result": {"mode": "resume", "id8": ID8_A}})
    assert _tok_row(conn, cw)["id8"] == ID8_A
    assert _owner_row(conn, ID8_A)["work_id"] == scene.wa


def test_journal_replay_after_executor_restart_keeps_binding(team, conn, capsys):
    """실행기 재기동 뒤 장부 재생 — 같은 결과가 맥박 장부로 다시 와도 거절 줄 없이 묶인 그대로다."""
    ua, ea = _executor(conn, "alice", "a-laptop")
    ia = tracker.create(conn, "alice 의 이슈", size="M")
    wid = work.enqueue(conn, "launch", {"prompt": "p"}, executor_id=ea, issue_id=ia, requested_by=str(ua))
    _lease_token(conn, ea, wid)
    capsys.readouterr()
    line = {"work": wid, "state": "done", "result": {"rc": 0, "id8": ID8_A}}
    executor_api.beat(ea, {"journal": [line], "sessions": [_beat_sess(SID_A, ID8_A, ia, wid)]})
    executor_api.beat(ea, {"journal": [line], "sessions": [_beat_sess(SID_A, ID8_A, ia, wid)]})
    executor_api.report(ea, wid, {"state": "done", "result": {"rc": 0, "id8": ID8_A}})
    assert not [l for l in capsys.readouterr().err.splitlines() if "귀속" in l]
    assert _tok_row(conn, wid)["id8"] == ID8_A
    assert (_row(conn, SID_A)["id8"], sessowner.owner(conn, ID8_A)) == (ID8_A, ea)
