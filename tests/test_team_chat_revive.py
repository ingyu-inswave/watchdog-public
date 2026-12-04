"""팀 콘솔 P4 머지 전 리뷰 I1 — 팀 대화의 되살림은 시킨 사람이 그 실행기를 쓸 수 있을 때만(이슈 #1159, Ruling I2).

콘솔이 `chat` 페이로드에 `revive` 를 싣는다(`dispatch.may_revive` — /code 이어 띄우기의 `resume_refusal` 과 같은
`work._usable_by` 판정). 실행기는 `revive` 가 참일 때만 끝난 세션을 `--resume` 으로 되살리고, 아니면 소켓 전달만 한다 —
산 소켓이 없으면 `refused`(`no-live-session`). 칸이 없는 옛 콘솔의 페이로드는 거짓으로 친다. 콘솔에서 409 로 막지는
않는다(맥박이 「상태 모름」으로 올린 산 세션에 대한 대화를 막지 않으려고).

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
import people
import peersock
import sessionchat
import sessowner
import sesstoken
import tracker
import work

SID = "11111111-2222-4333-8444-555555555555"
ID8 = SID[:8]


@pytest.fixture(autouse=True)
def _no_proc(monkeypatch):
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: None)

    def boom(*a, **kw):
        raise AssertionError(f"subprocess 금지: {a[:1]}")
    monkeypatch.setattr(dispatch, "subprocess",
                        types.SimpleNamespace(run=boom, TimeoutExpired=subprocess.TimeoutExpired))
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


@pytest.fixture
def scene(team, conn):
    """alice 의 실행기에서 이슈 #a 의 세션이 끝났다(맥박이 `live: false`). mallory 는 실행기 없는 멤버다."""
    ua = people.add(conn, "alice", role="member")
    ea, _t = people.executor_new(conn, ua, "a-laptop")
    conn.execute("UPDATE executor SET last_beat=? WHERE id=?", (tracker._now(), ea))
    conn.commit()
    um = people.add(conn, "mallory", role="member")
    ia = tracker.create(conn, "끝난 세션", size="M")
    tracker.add_session(conn, ia, "t", SID, ID8, executor_id=ea)
    sessowner.claim(conn, ID8, ea)   # 기록 몫이 하는 귀속(R2-C1)
    wid = work.enqueue(conn, "launch", {"prompt": "p"}, executor_id=ea, issue_id=ia, requested_by=str(ua))
    conn.execute("UPDATE work SET state='done', result=? WHERE id=?", (json.dumps({"id8": ID8}), wid))
    conn.commit()
    executor_api.beat(ea, {"sessions": [{"sid": SID, "id8": ID8, "issue": ia, "work": wid, "live": False,
                                         "cwd": "/w/a"}]})
    return types.SimpleNamespace(ua=ua, ea=ea, um=um, ia=ia)


def _chat_payloads(conn):
    return [json.loads(r["payload"]) for r in conn.execute("SELECT payload FROM work WHERE kind='chat' ORDER BY id")]


def _send(conn, iid, text):
    def boom(*a, **kw):
        raise AssertionError("팀 모드 대화가 콘솔 머신 길을 탔다")
    return sessionchat.send(conn, iid, {"sid": [SID], "text": [text]}, [], agents=None, agents_err="",
                            agents_all=boom, resume=boom, lookup=boom, post=boom, sock_exists=boom)


def test_owner_chat_to_ended_session_may_revive(scene, conn):
    auth.bind(auth.Principal(scene.ua, "member", "cookie"))
    assert dispatch.resume_refusal(conn, SID) == ""                       # /code 와 같은 판정
    code, body = _send(conn, scene.ia, "다시 해 줘")
    assert code == 200 and body["mode"] == "queued"
    [p] = _chat_payloads(conn)
    assert p["revive"] is True and p["resume_cwd"] == "/w/a"


def test_member_chat_to_others_ended_session_is_queued_without_revive(scene, conn):
    """mallory 의 말은 콘솔에서 막히지 않고(409 없음) 일로 들어가되 `revive` 가 거짓이다 — /code 이어 띄우기는 같은
    판정으로 거절된다."""
    auth.bind(auth.Principal(scene.um, "member", "cookie"))
    assert "남의 실행기로는 resume" in dispatch.resume_refusal(conn, SID)
    code, body = _send(conn, scene.ia, "남의 세션")
    assert code == 200 and body["mode"] == "queued"
    [p] = _chat_payloads(conn)
    assert p["revive"] is False


def test_system_sender_follows_ruling_i2_system_branch(scene, conn):
    """사람이 없는 보내기(자동 경로·서비스 토큰)는 앞 세션 실행기 그대로 — 되살림을 막지 않는다."""
    auth.clear()
    dispatch.chat_work(conn, SID, "결정 답", issue_id=scene.ia)
    claude = people.claude_user(conn)
    auth.bind(auth.Principal(claude["id"], "member", "service"))
    dispatch.chat_work(conn, SID, "조정자 호출", issue_id=scene.ia)
    assert [p["revive"] for p in _chat_payloads(conn)] == [True, True]


def test_session_token_of_the_owner_may_revive(scene, conn):
    auth.bind(auth.Principal(scene.ua, "member", "session", executor_id=scene.ea, issue_id=scene.ia, id8="cccc3333"))
    dispatch.chat_work(conn, SID, "형제 세션에", issue_id=scene.ia)
    assert _chat_payloads(conn)[0]["revive"] is True


def test_live_null_session_chat_is_not_refused_by_console(scene, conn):
    """맥박이 「상태 모름」인 세션(실행기 꺼짐)에도 멤버의 말은 콘솔에서 막히지 않는다 — 산 소켓이면 실행기가 전한다."""
    conn.execute("UPDATE executor SET last_beat='2020-01-01T00:00:00' WHERE id=?", (scene.ea,))
    conn.commit()
    auth.bind(auth.Principal(scene.um, "member", "cookie"))
    code, _body = _send(conn, scene.ia, "들리나")
    assert code == 200 and _chat_payloads(conn)[0]["revive"] is False


# ── 실행기 쪽(F7) ────────────────────────────────────────────────────────────

def _resume_spy(monkeypatch):
    seen = []
    monkeypatch.setattr(dispatch, "_resume_now",
                        lambda sid, prompt, cwd: (seen.append((sid, cwd)), (True, "woke", ID8, ""))[1])
    return seen


def test_executor_without_revive_delivers_to_live_socket_only(monkeypatch):
    posted = []
    seen = _resume_spy(monkeypatch)
    monkeypatch.setattr(peersock, "lookup", lambda sid: {"sock": "/s.sock", "pid": 1})
    monkeypatch.setattr(peersock, "post", lambda sock, text, **kw: posted.append(sock))
    _v, state, res = dispatch._h_chat({"sid": SID, "text": "hi", "resume_cwd": "/w", "revive": False})
    assert (state, res, posted, seen) == ("done", {"mode": "socket"}, ["/s.sock"], [])


@pytest.mark.parametrize("payload", [{"revive": False}, {}, {"revive": "yes"}],
                         ids=["revive-false", "old-console-no-key", "not-a-bool"])
def test_executor_refuses_revival_without_permission(monkeypatch, payload):
    seen = _resume_spy(monkeypatch)
    monkeypatch.setattr(peersock, "lookup", lambda sid: None)
    with pytest.raises(work.Refused) as e:
        dispatch._h_chat({"sid": SID, "text": "hi", "resume_cwd": "/w", **payload})
    assert str(e.value) == "no-live-session" and seen == []


def test_executor_revives_when_allowed(monkeypatch):
    seen = _resume_spy(monkeypatch)
    monkeypatch.setattr(peersock, "lookup", lambda sid: None)
    _v, state, res = dispatch._h_chat({"sid": SID, "text": "hi", "resume_cwd": "/w", "revive": True})
    assert state == "done" and res["mode"] == "resume" and res["id8"] == ID8 and seen == [(SID, "/w")]


def test_refused_revival_shows_on_the_issue_log(scene, conn):
    """실행기가 `no-live-session` 으로 돌려보내면 그 이슈 로그에 전하지 못했다는 한 줄이 남는다(화면의 글 행은
    「queued」 그대로라 사람에게 보이는 자리)."""
    auth.bind(auth.Principal(scene.um, "member", "cookie"))
    _send(conn, scene.ia, "남의 세션")
    [r] = work.lease(conn, scene.ea, free=0)
    executor_api.report(scene.ea, r["id"], {"state": "refused", "result": {"reason": "no-live-session"}})
    logs = [row[0] for row in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (scene.ia,))]
    assert any("전하지 못했다" in t and f"#{r['id']}" in t for t in logs)
