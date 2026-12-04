"""팀 콘솔 P4 Task 10 — 팀 모드 발사·대화·우편·diff·살려 둠·멈춤을 일로(이슈 #1159, 하위 설계 2 의 3.4·3.7·4.3·4.4·6절).

팀 모드 콘솔은 처리기를 부르지 않고 실행기에 일을 넣는다(`queued #<id>`). 결과는 보고가 닿을 때 기록 몫이 적는다.
개인 모드는 지금 줄 그대로다 — 단 열린 결정 4(살려 둠과 늦춘 멈춤)는 두 모드 모두 콘솔 칸과 `stop` 일로 바뀐다.

격리: 진짜 세션 발사 없음(`dispatch.subprocess.run` 은 부르면 터진다), 라이브 DB·`~/.watchdog`·`~/.claude` 없음(뿌리
conftest 의 임시 자리), `bin/issue-close` 는 가짜 콘솔(루프백 HTTP)과 임시 HOME 으로만 돈다.
"""
import http.server
import json
import os
import subprocess
import sys
import threading
import types
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import batch
import claude_run
import config
import dispatch
import executor
import executor_api
import issues
import livediff
import people
import peersock
import sessionchat
import sessionlist
import sessowner
import sesstoken
import tracker
import transcript
import work
from helpers import _REAL_RUN_CLAUDE, _REAL_RESUME_CLAUDE, _REAL_STOP_SESSION

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SID = "11111111-2222-4333-8444-555555555555"
ID8 = SID[:8]


@pytest.fixture(autouse=True)
def _real_dispatch(monkeypatch):
    """conftest 의 발사 스텁을 진짜로 되돌린다 — 팀 모드 갈래는 일만 넣고 subprocess 를 안 부른다. 혹시 부르면 터진다."""
    monkeypatch.setattr(dispatch, "run_claude", _REAL_RUN_CLAUDE)
    monkeypatch.setattr(dispatch, "resume_claude", _REAL_RESUME_CLAUDE)
    monkeypatch.setattr(dispatch, "stop_session", _REAL_STOP_SESSION)

    def _no_proc(*a, **kw):
        raise AssertionError(f"subprocess 금지: {a[:1]}")
    # 모듈 전역(`subprocess.run`)이 아니라 dispatch 의 이름만 갈아 낀다 — 아래 CLI 시험은 진짜 자식 프로세스를 쓴다.
    monkeypatch.setattr(dispatch, "subprocess",
                        types.SimpleNamespace(run=_no_proc, TimeoutExpired=subprocess.TimeoutExpired))
    yield
    auth.clear()


@pytest.fixture
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture
def team(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    tracker.connect().close()


def _executor(conn, login="alice", name="laptop", *, max_sessions=4, wd_bin="/opt/wd-alice/bin", beat=True):
    uid = people.add(conn, login, role="member")
    eid, _tok = people.executor_new(conn, uid, name)
    conn.execute("UPDATE executor SET hello=?, last_beat=? WHERE id=?",
                 (json.dumps({"max_sessions": max_sessions, "wd_bin": wd_bin}),
                  tracker._now() if beat else "", eid))
    conn.execute("UPDATE user SET default_executor=? WHERE id=?", (eid, uid))
    conn.commit()
    return uid, eid


def _as(uid, via="cookie", **kw):
    auth.bind(auth.Principal(uid, "member", via, **kw))


def _status(conn, eid, *, sid=SID, id8=ID8, issue=None, live=True, **data):
    d = {"sid": sid, "id8": id8, "issue": issue, "live": live, "cwd": "/w/repo", **data}
    conn.execute("INSERT OR REPLACE INTO session_status(sid,id8,executor_id,issue_id,work_id,data,received)"
                 " VALUES(?,?,?,?,?,?,?)", (sid, id8, eid, issue, None, json.dumps(d), tracker._now()))
    conn.commit()
    if id8:
        sessowner.claim(conn, id8, eid)     # 확인된 맥박 행은 귀속된 실행기의 것이다(R2-C1)


def _work_rows(conn, kind=None):
    q = "SELECT * FROM work" + (" WHERE kind=?" if kind else "") + " ORDER BY id"
    rows = [dict(r) for r in conn.execute(q, (kind,) if kind else ())]
    for r in rows:
        r["payload"] = json.loads(r["payload"])
    return rows


# ── 발사(3.7) ────────────────────────────────────────────────────────────────

def test_team_launch_returns_queued(team, conn):
    uid, eid = _executor(conn)
    iid = tracker.create(conn, "팀 발사", size="M")
    _as(uid)
    label, rc, out = dispatch.run_claude("하자 {wd_bin}/x", f"i{iid}x1", cwd="/w/repo",
                                         session_row={"auto_next": 0, "ctx_max": 70})
    assert rc == 0 and out.startswith("queued #") and label == claude_run.session_name(f"i{iid}x1", "하자 {wd_bin}/x")
    [w] = _work_rows(conn, "launch")
    assert out == f"queued #{w['id']}"
    assert (w["executor_id"], w["state"], w["issue_id"], w["requested_by"]) == (eid, "queued", iid, str(uid))
    assert w["payload"]["prompt"] == "하자 {wd_bin}/x"          # 채우기는 실행기 몫(7절)
    assert w["payload"]["bound_sids"] == [] and w["payload"]["session_row"]["ctx_max"] == 70
    # 내줄 때 콘솔 몫 칸은 빠지고 토큰이 실린다
    [r] = work.lease(conn, eid, free=1)
    sent = executor_api._out(conn, eid, r)["payload"]
    assert "session_row" not in sent and sent["token"].startswith("wdt_") and sent["bound_sids"] == []


def test_personal_launch_line_unchanged(conn, monkeypatch):
    """개인 모드 — 처리기를 그 자리에서 부르고 발사 출력 줄을 그대로 돌려준다. 페이로드에 팀 칸이 없다."""
    seen = []
    monkeypatch.setattr(dispatch, "_launch_now",
                        lambda **kw: (seen.append(kw), ("n", 0, "backgrounded · abcd1234 · x"))[1])
    iid = tracker.create(conn, "개인 발사", size="M")
    assert dispatch.run_claude("p", f"i{iid}x1") == ("n", 0, "backgrounded · abcd1234 · x")
    [w] = _work_rows(conn, "launch")
    assert w["executor_id"] == "local" and w["state"] == "done"
    assert set(w["payload"]) == {"prompt", "seq", "cwd", "model", "once", "display", "effort", "skip_perms",
                                 "perm_mode"}
    assert "session_row" not in seen[0]


def test_duplicate_launch_blocked_by_uncertain(team, conn):
    uid, eid = _executor(conn)
    iid = tracker.create(conn, "중복", size="M")
    wid = work.enqueue(conn, "launch", {"prompt": "p"}, executor_id=eid, issue_id=iid)
    work.lease(conn, eid, free=1)
    work._to_uncertain(conn, "id=?", (wid,))
    why = issues.launch_blocked(conn, iid)
    assert why and f"#{wid}" in why and "확인 불가" in why
    _as(uid)
    label, rc, out = dispatch.run_claude("p", f"i{iid}x2", cwd="/w/repo")
    assert rc == 2 and out.startswith("refused: ") and f"#{wid}" in out
    assert len(_work_rows(conn, "launch")) == 1                  # 둘째 발사를 넣지 않았다
    # 「확인 불가 풀기」(cancelled) 뒤에는 받는다
    assert work.cancel(conn, wid, by=str(uid))
    assert issues.launch_blocked(conn, iid) is None


def test_launch_blocked_by_live_session_but_not_offline_or_revoked(team, conn):
    uid, eid = _executor(conn)
    iid = tracker.create(conn, "산 세션", size="M")
    tracker.add_session(conn, iid, "t", SID, ID8, executor_id=eid)
    sessowner.claim(conn, ID8, eid)   # 기록 몫이 하는 귀속(R2-C1)
    _status(conn, eid, issue=None, live=True)                   # 이슈 칸이 비어도 bg 로 잇는다
    assert ID8 in issues.launch_blocked(conn, iid)
    _status(conn, eid, issue=iid, live=None)                    # 상태 모름도 막는다(닫히는 쪽)
    assert issues.launch_blocked(conn, iid)
    _status(conn, eid, issue=iid, live=False)                   # 끝남 확정은 안 막는다
    assert issues.launch_blocked(conn, iid) is None
    _status(conn, eid, issue=iid, live=True)
    assert issues.launch_blocked(conn, iid, caller=ID8) is None  # 인계를 부른 세션은 빼고 센다
    conn.execute("UPDATE executor SET last_beat=? WHERE id=?", ("2020-01-01T00:00:00", eid))
    conn.commit()
    assert issues.launch_blocked(conn, iid) is None             # 꺼진 실행기의 낡은 행은 안 센다
    conn.execute("UPDATE executor SET last_beat=?, revoked_at=? WHERE id=?",
                 (tracker._now(), tracker._now(), eid))
    conn.commit()
    assert issues.launch_blocked(conn, iid) is None             # 폐기된 실행기도


def test_launch_payload_carries_bound_sids_and_executor_refuses_live(team, conn, monkeypatch, tmp_path):
    uid, eid = _executor(conn)
    iid = tracker.create(conn, "2겹", size="M")
    tracker.add_session(conn, iid, "t", SID, ID8, executor_id=eid)
    sessowner.claim(conn, ID8, eid)   # 기록 몫이 하는 귀속(R2-C1)
    _as(uid)
    _l, rc, _o = dispatch.run_claude("p", f"i{iid}x2", cwd="/w/repo")
    assert rc == 0
    [w] = _work_rows(conn, "launch")
    assert w["payload"]["bound_sids"] == [SID, ID8]
    import sessguard
    monkeypatch.setattr(sessguard, "registry_rows",
                        lambda **kw: [{"sid": SID, "bg": ID8, "pid": 1, "status": "idle", "sock": ""}])
    why = executor.check({"kind": "launch", "payload": w["payload"]}, {"repos": {}})
    assert why == f"live-session:{ID8}"


def test_team_launch_report_creates_session_row_with_executor(team, conn, monkeypatch):
    """carry T7 — 보고 뒤 세션 행을 실제 실행기 id 로 짓는다, 이슈는 「진행」, 첫 맥박이 sessionId 를 채운다."""
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: None)
    uid, eid = _executor(conn)
    iid = tracker.create(conn, "보고", size="M")
    _as(uid)
    row = issues._team_session_row(auto_next=1, ctx_max=55, model="opus", effort="high", skip_perms=0,
                                   perm_mode="", notify_flag=1, auto=False, user=uid)
    _l, _rc, out = dispatch.run_claude("p", f"i{iid}x1", cwd="/w/repo", session_row=row)
    wid = int(out.split("#")[1])
    [r] = work.lease(conn, eid, free=1)
    executor_api._out(conn, eid, r)
    executor_api.report(eid, wid, {"state": "done", "result": {"rc": 0, "id8": ID8, "via": "subexec-i1x1-p"}})
    executor_api.report(eid, wid, {"state": "done", "result": {"rc": 0, "id8": ID8, "via": "subexec-i1x1-p"}})
    [s] = tracker.sessions_for(conn, iid)
    assert (s["bg_id"], s["executor_id"], s["ctx_max"], s["auto_next"], s["notify"], s["user_id"]) == \
        (ID8, eid, 55, 1, 1, uid)
    assert tracker.get(conn, iid)["state"] == "doing"
    tok = conn.execute("SELECT id8 FROM session_token WHERE work_id=?", (wid,)).fetchone()
    assert tok["id8"] == ID8
    executor_api.beat(eid, {"proto": 1, "sessions": [{"sid": SID, "id8": ID8, "issue": iid, "work": wid,
                                                      "live": True}]})
    assert tracker.sessions_for(conn, iid)[0]["claude_sid"] == SID
    # 기록 몫이 두 번 불려도(정산이 겹쳐도) 세션 행은 하나다
    issues.record_team_launch(conn, work._get(conn, wid), ID8, "again")
    assert len(tracker.sessions_for(conn, iid)) == 1


def test_relay_launch_leaves_caller_out_of_bound_sids(team, conn):
    """인계(합격선 안 이어가기)는 부른 세션만 살아 있을 때 허용한다 — 그 세션을 묶인 목록에 실으면 실행기가
    `live-session` 으로 거절해 인계가 늘 막힌다. 다른 세션은 그대로 싣는다."""
    uid, eid = _executor(conn)
    iid = tracker.create(conn, "인계", size="M")
    tracker.add_session(conn, iid, "t", SID, ID8, executor_id=eid)
    sessowner.claim(conn, ID8, eid)   # 기록 몫이 하는 귀속(R2-C1)
    tracker.add_session(conn, iid, "t2", "", "0b0b0b0b", executor_id=eid)
    sessowner.claim(conn, "0b0b0b0b", eid)   # 기록 몫이 하는 귀속(R2-C1)
    _as(uid)
    _l, rc, _o = dispatch.run_claude("p", f"i{iid}x3", cwd="/w/repo", session_row={"caller": ID8})
    assert rc == 0
    [w] = _work_rows(conn, "launch")
    assert w["payload"]["bound_sids"] == ["0b0b0b0b"]


def test_auto_launch_team_returns_queued_line(team, conn, monkeypatch):
    uid, eid = _executor(conn)
    iid = tracker.create(conn, "자동", size="M")
    monkeypatch.setattr(issues.repos, "launch_cwd", lambda c, i, *, executor_id="local": "/w/repo")
    monkeypatch.setattr(issues.preflight, "check_body", lambda body: ([], ""))
    _as(uid)
    line = issues._auto_launch(conn, iid, {"model": "opus", "ctx_max": 60}, why="시험")
    assert line.startswith("launched · queued #") and line.endswith("(시험)")
    assert tracker.sessions_for(conn, iid) == []                 # 세션 행은 보고 뒤
    [w] = _work_rows(conn, "launch")
    assert w["payload"]["session_row"]["auto"] is True and w["payload"]["session_row"]["ctx_max"] == 60


# ── 동시 상한(3.7) ───────────────────────────────────────────────────────────

def test_slot_counts_leased_and_live(team, conn):
    _uid, eid = _executor(conn, max_sessions=2)
    a = work.enqueue(conn, "launch", {"prompt": "a"}, executor_id=eid)
    work.enqueue(conn, "launch", {"prompt": "b"}, executor_id=eid)          # queued 는 자리를 안 쓴다
    work.lease(conn, eid, free=1)                                            # a 만 leased
    assert work.executor_load(conn, eid) == (1, 2) and not work.executor_full(conn, eid)
    _status(conn, eid, live=True)
    assert work.executor_load(conn, eid) == (2, 2) and work.executor_full(conn, eid)
    _status(conn, eid, live=False)                                           # 끝난 세션은 자리를 안 쓴다
    assert work.executor_load(conn, eid) == (1, 2)
    work.report(conn, eid, a, "done", {"rc": 0})                             # 끝난 발사 일도
    assert work.executor_load(conn, eid) == (0, 2)
    _status(conn, eid, live=None)                                            # 상태 모름은 쓴다
    assert work.executor_load(conn, eid) == (1, 2)


def test_spawn_waits_for_slot_on_full_executor(team, conn):
    uid, eid = _executor(conn, max_sessions=1)
    iid = tracker.create(conn, "판 밖", size="S")
    _as(uid)
    assert not issues.team_slot_full(conn, iid)
    _status(conn, eid, live=True)
    assert issues.team_slot_full(conn, iid)


# ── 세션 기록·상태 읽기(열린 결정 3) ─────────────────────────────────────────

def test_transcript_rows_from_mirror_in_team(team, conn, tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    _uid, eid = _executor(conn)
    _status(conn, eid)
    rows = [{"type": "user", "message": {"role": "user", "content": "안녕"}},
            {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "네"}]}}]
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    executor_api.mirror(conn, eid, SID, 0, text)
    assert transcript.rows_for(SID) == rows
    assert [i["kind"] for i in transcript.items(transcript.rows_for(SID))] == ["prompt", "answer"]


def test_transcript_rows_local_in_personal(conn, tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    d = tmp_path / "projects" / "-w"
    d.mkdir(parents=True)
    (d / f"{SID}.jsonl").write_text(json.dumps({"type": "user", "message": {"content": "로컬"}}) + "\n")
    conn.execute("INSERT INTO transcript_mirror(sid,executor_id,end_offset,data,gap,updated)"
                 " VALUES(?,?,?,?,?,?)", (SID, "x", 5, '{"type":"user","message":{"content":"거울"}}\n', 0, ""))
    conn.commit()
    assert transcript.rows_for(SID) == [{"type": "user", "message": {"content": "로컬"}}]
    (d / f"{SID}.jsonl").unlink()
    transcript._PATH_MEMO.clear()
    assert transcript.rows_for(SID) == []                        # 개인 모드는 거울을 안 본다


def test_sessview_personal_bytes_unchanged(conn, monkeypatch, tmp_path):
    """개인 모드 세션 목록은 `session_status` 를 보지 않는다 — 그 표에 엉뚱한 행이 있어도 렌더가 같은 바이트다."""
    import sessguard
    from helpers import write_session
    iid = tracker.create(conn, "목록", size="M")
    tracker.add_session(conn, iid, "t", SID, ID8)
    # 산 세션 하나 — 로컬 판정 재료(등록부·잡 타임라인)로만 「조용함」이 나오는 꼴이다
    write_session(os.environ["WATCHDOG_CLAUDE_SESSIONS"], SID, pid=4242, status="busy", proc_start="100")
    monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)
    jd = os.path.join(claude_run.JOBS_DIR, ID8)
    os.makedirs(jd)
    with open(os.path.join(jd, "state.json"), "w") as f:
        json.dump({"state": "working", "tempo": "working"}, f)
    with open(os.path.join(jd, "timeline.jsonl"), "w") as f:
        f.write(json.dumps({"at": "2020-01-01T00:00:00Z", "state": "working"}) + "\n")
    td = os.path.join(os.environ["WATCHDOG_CLAUDE_PROJECTS"], "-w")
    os.makedirs(td)
    with open(os.path.join(td, f"{SID}.jsonl"), "w") as f:
        f.write(json.dumps({"type": "assistant", "timestamp": "2020-01-01T00:00:00Z",
                            "message": {"role": "assistant", "content": [{"type": "text", "text": "일한다"}]}})
                + "\n")
    now = sessionlist.dt.datetime.now()

    def render():
        sessionlist.forget_verdicts()
        rows, _note, hidden = sessionlist.list_rows_with_hidden(conn, now=now)
        return sessionlist.render_list(rows, more_hidden=hidden)
    before = render()
    uid = people.add(conn, "bob", role="member")
    eid, _ = people.executor_new(conn, uid, "x")
    conn.execute("UPDATE executor SET last_beat=? WHERE id=?", (tracker._now(), eid))
    conn.commit()
    _status(conn, eid, issue=iid, live=True, tempo="blocked", block="card", detail="거짓")
    assert render() == before
    # 개인 모드 판정은 지금 로컬 길 그대로다(잡 타임라인의 조용함까지) — 팀 갈래(맥박 칸)로 새지 않는다
    rnd = sessionlist.rounds_of(conn, iid)[-1]
    sig = sessionlist.collect(conn, rnd, registry=sessguard.registry_rows(), now=now,
                              issue=tracker.get(conn, iid), issue_live=False, latest=True)
    assert tuple(sessionlist.verdict(sig)) == ("work", "quiet")
    v = sessionlist.sessview(conn, SID, bg=ID8)
    assert v["source"] == "local" and v["data"]["live"] is True and v["data"]["tempo"] == "working"


def test_sessview_team_unknown_when_executor_offline(team, conn):
    _uid, eid = _executor(conn)
    _status(conn, eid, live=True, tempo="working")
    v = sessionlist.sessview(conn, SID)
    assert v["state"] == "online" and v["data"]["live"] is True and v["received"]
    conn.execute("UPDATE executor SET last_beat=? WHERE id=?", ("2020-01-01T00:00:00", eid))
    conn.commit()
    v = sessionlist.sessview(conn, SID)
    assert v["state"] == "unknown" and v["last_report"] == v["received"]
    rnd = sessionlist.Round(None, 0, 0, ID8, SID, "", "", "")
    sig = sessionlist.collect(conn, rnd, registry=None, now=sessionlist.dt.datetime.now(), issue=None,
                              issue_live=False, latest=False)
    assert sig.live is None and sessionlist.verdict(sig).group == "unknown"   # 꺼짐은 「끝남」이 아니다
    assert sessionlist.sessview(conn, "22222222-2222-4333-8444-555555555555")["state"] == "gone"


# ── 대화(4.3) ────────────────────────────────────────────────────────────────

def test_chat_becomes_work_in_team(team, conn, monkeypatch):
    _uid, eid = _executor(conn)
    iid = tracker.create(conn, "대화", size="M")
    tracker.add_session(conn, iid, "t", "", ID8, executor_id=eid)   # sessionId 는 맥박이 아직 안 채웠다
    sessowner.claim(conn, ID8, eid)   # 기록 몫이 하는 귀속(R2-C1)
    _status(conn, eid, issue=iid, cwd="/w/repo-wt")

    def boom(*a, **kw):
        raise AssertionError("팀 모드 대화가 콘솔 머신 소켓·등록부를 봤다")
    code, body = sessionchat.send(conn, iid, {"sid": [SID], "text": ["안녕 {wd_bin}"]}, [],
                                  agents=None, agents_err="", agents_all=boom, resume=boom,
                                  lookup=boom, post=boom, sock_exists=boom)
    assert code == 200 and body["mode"] == "queued"
    [w] = _work_rows(conn, "chat")
    assert (w["executor_id"], w["issue_id"], w["id"]) == (eid, iid, body["work"])
    assert set(w["payload"]) == {"sid", "text", "resume_cwd", "revive"}
    assert w["payload"]["sid"] == SID and w["payload"]["resume_cwd"] == "/w/repo-wt"
    assert "안녕 {wd_bin}" in prompt_unprotect(w["payload"]["text"])
    [c] = tracker.session_chats(conn, iid, SID)
    assert c["mode"] == "queued" and c["mid"] == body["mid"]
    # 남의 세션 sid 는 거절
    code, _b = sessionchat.send(conn, iid, {"sid": ["22222222-2222-4333-8444-555555555555"], "text": ["x"]}, [],
                                agents=None, agents_err="", agents_all=boom, resume=boom)
    assert code == 400


def prompt_unprotect(text):
    import prompt_pieces
    return prompt_pieces.fill_machine(text, {"wd_bin": "{wd_bin}", "wd_dir": "", "wd_ctx": ""})


def test_executor_chat_handler_socket_then_resume(monkeypatch):
    """F7 — 실행기 쪽 `chat` 은 sid 로 제 머신 등록부의 소켓을 찾고, 없으면 시작 폴더에서 되살려 id8 을 싣는다."""
    posted = []
    monkeypatch.setattr(peersock, "lookup", lambda sid: {"sock": "/s.sock", "pid": 1})
    monkeypatch.setattr(peersock, "post", lambda sock, text, **kw: posted.append((sock, text)))
    v, state, res = dispatch._h_chat({"sid": SID, "text": "hi {wd_bin}", "resume_cwd": "/w"})
    assert state == "done" and res == {"mode": "socket"} and posted[0][0] == "/s.sock"
    assert "{wd_bin}" not in posted[0][1]
    monkeypatch.setattr(peersock, "lookup", lambda sid: None)
    seen = []
    monkeypatch.setattr(dispatch, "_resume_now",
                        lambda sid, prompt, cwd: (seen.append((sid, cwd)), (True, "woke", ID8, ""))[1])
    v, state, res = dispatch._h_chat({"sid": SID, "text": "hi", "resume_cwd": "/w", "revive": True})
    assert state == "done" and res["id8"] == ID8 and res["mode"] == "resume" and seen == [(SID, "/w")]
    with pytest.raises(work.Refused):
        dispatch._h_chat({"sid": SID, "text": "hi", "resume_cwd": "", "revive": True})
    # 개인 꼴 페이로드는 그대로 받는다
    monkeypatch.setattr(peersock, "post", lambda sock, text, **kw: posted.append((sock, text)))
    assert dispatch._h_chat({"sock": "/p.sock", "text": "x", "timeout": peersock.TIMEOUT_S})[1] == "done"
    assert posted[-1] == ("/p.sock", "x")


def test_chat_revival_report_binds_token_and_ledger(team, conn, monkeypatch):
    recorded = []
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: recorded.append((bg, via)))
    _uid, eid = _executor(conn)
    iid = tracker.create(conn, "되살림", size="M")
    tracker.add_session(conn, iid, "t", SID, ID8, executor_id=eid)
    sessowner.claim(conn, ID8, eid)   # 기록 몫이 하는 귀속(R2-C1)
    _status(conn, eid, issue=iid)
    wid = dispatch.chat_work(conn, SID, "hi", issue_id=iid, resume_cwd="/w")
    [r] = work.lease(conn, eid, free=0)
    assert executor_api._out(conn, eid, r)["payload"]["token"].startswith("wdt_")   # 되살린 세션의 토큰
    executor_api.report(eid, wid, {"state": "done", "result": {"mode": "resume", "id8": ID8}})
    assert recorded == [(ID8, "resume")]
    assert conn.execute("SELECT id8 FROM session_token WHERE work_id=?", (wid,)).fetchone()["id8"] == ID8


def test_decision_answer_goes_as_chat_work_in_team(team, conn, monkeypatch):
    _uid, eid = _executor(conn)
    iid = tracker.create(conn, "결정", size="M")
    tracker.add_session(conn, iid, "t", SID, ID8, executor_id=eid)
    sessowner.claim(conn, ID8, eid)   # 기록 몫이 하는 귀속(R2-C1)
    _status(conn, eid, issue=iid, live=True, status="idle")
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    monkeypatch.setattr(batch, "_decision_resume_notify", lambda *a: None)
    monkeypatch.setattr(peersock, "lookup", lambda sid: pytest.fail("콘솔 등록부를 봤다"))
    logs = []
    status, line = batch._decision_resume_no_opts(conn, iid, "결정", lambda t: (logs.append(t), t)[1])
    assert status == "delivered" and "일 #" in line
    [w] = _work_rows(conn, "chat")
    assert w["executor_id"] == eid and w["payload"]["sid"] == SID


def test_code_mail_becomes_work_in_team(team, conn):
    _uid, eid = _executor(conn)
    _status(conn, eid)
    out = dispatch.post_code_mail(SID, "전문", "짧게", {"items": 1, "repo": "r", "ref": "x"})
    [w] = _work_rows(conn, "code_mail")
    assert out == f"queued #{w['id']}" and w["executor_id"] == eid
    assert w["payload"] == {"sid": SID, "full": "전문", "short": "짧게", "meta": {"items": 1, "repo": "r", "ref": "x"}}
    with pytest.raises(LookupError):
        dispatch.post_code_mail("33333333-2222-4333-8444-555555555555", "f", "s", {})


def test_codesend_team_session_and_resume_become_work(team, conn):
    """/code 보내기 — 팀 모드는 콘솔 머신의 `claude agents` 를 안 보고 우편·이어 띄우기를 그 실행기의 일로 넣는다."""
    import codesend
    _uid, eid = _executor(conn)
    iid = tracker.create(conn, "코드", size="M")
    _status(conn, eid, issue=iid, cwd="/w/repo")

    def boom(*a, **kw):
        raise AssertionError("콘솔 머신 쪽 길을 탔다")
    item = {"repo": "r", "ref": "main", "path": "a.py", "start": 1, "end": 1, "snippet": "x", "note": "n",
            "wt": False, "sha": "0123456789ab", "seen": ""}
    base = {"items": [item], "note": "봐라"}
    for mode in ("session", "resume"):
        p = dict(base, target={"mode": mode, "sid": SID, "bg": ID8, "issue": iid})
        code, obj = codesend.send(p, agents=None, where={}, conn=conn, launch=boom, resume=boom,
                                  agents_all=None, agents_all_err="x")
        assert code == 200 and obj["mode"] == mode and obj["mid"].startswith("queued #"), obj
    kinds = [(w["kind"], w["executor_id"]) for w in _work_rows(conn)]
    assert kinds == [("code_mail", eid), ("code_mail", eid), ("resume", eid)]
    assert _work_rows(conn, "resume")[0]["payload"]["cwd"] == "/w/repo"
    p = dict(base, target={"mode": "session", "sid": "22222222-2222-4333-8444-555555555555", "bg": "", "issue": iid})
    assert codesend.send(p, agents=None, where={}, conn=conn, launch=boom, resume=boom)[0] == 409


def test_stop_and_resume_go_to_session_executor_in_team(team, conn):
    _uid, eid = _executor(conn)
    iid = tracker.create(conn, "멈춤", size="M")
    tracker.add_session(conn, iid, "t", SID, ID8, executor_id=eid)
    sessowner.claim(conn, ID8, eid)   # 기록 몫이 하는 귀속(R2-C1)
    ok, out = dispatch.stop_session(ID8)
    assert ok and out.startswith("queued #")
    ok, out = dispatch.resume_claude(SID, "p", "/w")
    assert ok and out.startswith("queued #")
    kinds = [(w["kind"], w["executor_id"], w["issue_id"]) for w in _work_rows(conn)]
    assert kinds == [("stop", eid, iid), ("resume", eid, iid)]
    assert dispatch.stop_session("abcdef01") == (False, "refused: 그 세션의 실행기를 모른다: abcdef01")


# ── diff(4.4) ────────────────────────────────────────────────────────────────

def test_team_live_diff_enqueues_every_30s_and_shows_result(team, conn):
    _uid, eid = _executor(conn)
    _status(conn, eid, inbox={"where": {"cwd": "/w/wt"}})
    resp = livediff.handle(f"/live/{ID8}", {})
    assert resp.code == 200 and "실행기에 맡겼다" in resp.body
    [w] = _work_rows(conn, "diff")
    assert w["executor_id"] == eid and w["payload"] == {"cwd": "/w/wt", "id8": ID8}
    conn.execute("UPDATE work SET created=? WHERE kind='diff'", ("2020-01-01T00:00:00",))
    conn.commit()
    livediff.handle(f"/live/{ID8}", {})
    assert len(_work_rows(conn, "diff")) == 1                     # 30초가 지나도 도는 일이 있으면 안 넣는다
    [r] = work.lease(conn, eid, free=0)
    executor_api.report(eid, r["id"], {"state": "done", "result": {"diff": "+<b>새 줄</b>", "stat_only": False}})
    conn.execute("UPDATE work SET created=? WHERE kind='diff'", (tracker._now(),))
    conn.commit()
    resp = livediff.handle(f"/live/{ID8}", {})
    assert "+&lt;b&gt;새 줄&lt;/b&gt;" in resp.body and livediff.TEAM_BASIS in resp.body
    assert len(_work_rows(conn, "diff")) == 1                     # 30초 안
    conn.execute("UPDATE work SET created=? WHERE kind='diff'", ("2020-01-01T00:00:00",))
    conn.commit()
    livediff.handle(f"/live/{ID8}", {})
    assert len(_work_rows(conn, "diff")) == 2                     # 30초 지나 화면이 열려 있으면 새로
    assert livediff.handle("/live/deadbeef", {}).code == 200    # 맥박에 없는 세션은 안내 화면


def test_work_result_endpoint_takes_1mib():
    assert executor_api.max_bytes("/api/executor/work/12") == executor_api.BEAT_MAX_BYTES
    assert executor_api.max_bytes("/api/executor/beat") == executor_api.BEAT_MAX_BYTES
    assert executor_api.max_bytes("/api/executor/hello") == executor_api.MAX_BYTES
    assert executor_api.max_bytes("/api/executor/work") == executor_api.MAX_BYTES


# ── 살려 둠·늦춘 멈춤(열린 결정 4, 6절) ──────────────────────────────────────

def _sweep_env(monkeypatch, tmp_path, rows):
    monkeypatch.setattr(batch, "SWEEP_STATE_PATH", str(tmp_path / "sweep-state.json"))
    monkeypatch.setattr(batch, "SWEEP_KEEP_DIR", str(tmp_path / "sweep-keep"))
    monkeypatch.setattr(dispatch, "agents", lambda: rows)
    monkeypatch.setattr(dispatch, "tmux_sessions", lambda: [])
    monkeypatch.setattr(tracker, "owned_bg_ids", lambda conn, days=7: {r["id"] for r in rows})
    stopped = []
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: (stopped.append(bg), (True, "ok"))[1])
    return stopped


def test_keep_column_and_legacy_file_both_respected(conn, monkeypatch, tmp_path):
    rows = [{"id": b, "sid": b + "-x", "kind": claude_run.BG_KIND, "state": claude_run.DONE_STATE, "name": b}
            for b in ("aaaaaaaa", "bbbbbbbb", "cccccccc")]
    stopped = _sweep_env(monkeypatch, tmp_path, rows)
    iid = tracker.create(conn, "살려 둠", size="M")
    tracker.add_session(conn, iid, "t", "", "aaaaaaaa")
    code, obj = issues.handle_keep_session_api(iid, "aaaaaaaa")              # 칸
    assert code == 200 and obj["kept"] == "aaaaaaaa"
    os.makedirs(batch.SWEEP_KEEP_DIR)
    open(os.path.join(batch.SWEEP_KEEP_DIR, "bbbbbbbb"), "w").close()          # 옛 표식 파일
    batch.sweep_finished("2026-10-20T10:00:00")
    batch.sweep_finished("2026-10-20T11:00:00")
    assert stopped == ["cccccccc"]


def test_keep_session_api_cancels_queued_stop_and_rejects_foreign(conn):
    iid = tracker.create(conn, "살려 둠 취소", size="M")
    tracker.add_session(conn, iid, "t", "", "aaaaaaaa")
    code, text = issues.handle_close_api(iid, "끝", no_report="T1", end="완료", stop="aaaaaaaa")
    assert code == 200
    [w] = _work_rows(conn, "stop")
    assert w["state"] == "queued" and w["executor_id"] == "local"
    code, obj = issues.handle_keep_session_api(iid, "aaaaaaaa")
    assert code == 200 and obj["cancelled"] == [w["id"]]
    assert _work_rows(conn, "stop")[0]["state"] == "cancelled"
    assert issues.handle_keep_session_api(iid, "bbbbbbbb")[0] == 409
    assert issues.handle_keep_session_api(iid, "nope")[0] == 400


def test_close_schedules_stop_work_and_clears_keep(conn):
    iid = tracker.create(conn, "닫기", size="M")
    tracker.add_session(conn, iid, "t", "", "aaaaaaaa")
    conn.execute("UPDATE issue_session SET keep=1 WHERE issue_id=?", (iid,))
    conn.commit()
    code, text = issues.handle_close_api(iid, "끝", no_report="T1", end="완료", stop="aaaaaaaa")
    [w] = _work_rows(conn, "stop")
    assert code == 200 and f"\nstop-work: #{w['id']} aaaaaaaa" in text and text.endswith("bg: aaaaaaaa")
    assert w["payload"] == {"bg_id": "aaaaaaaa"} and w["not_before"] > tracker._now()
    assert tracker.sessions_for(conn, iid)[0]["keep"] == 0
    # 기록에 없는 세션·꼴 밖·안 준 것은 일을 안 넣는다(#494 B6)
    for stop in ("bbbbbbbb", "x; rm", ""):
        code, text = issues.handle_close_api(iid, "", stop=stop)
        assert "stop-work" not in text
    assert len(_work_rows(conn, "stop")) == 1


def test_personal_local_queue_runs_due_stop(conn, monkeypatch):
    calls = []
    monkeypatch.setattr(dispatch, "_stop_now", lambda bg: (calls.append(bg), (True, "stopped"))[1])
    wid = dispatch.schedule_stop(conn, "aaaaaaaa")
    assert work.run_queued(conn) == [] and calls == []            # 아직 때가 아니다
    assert work.run_queued(conn, now=work._now(121)) == [wid]
    assert calls == ["aaaaaaaa"] and _work_rows(conn, "stop")[0]["state"] == "done"
    assert work.run_queued(conn, now=work._now(300)) == []         # 한 번만
    # `run` 의 장부가 막 넣은(아직 `queued` 인) 행은 집지 않는다 — 같은 일을 두 번 돌면 안 된다
    work.enqueue(conn, "stop", {"bg_id": "bbbbbbbb"}, executor_id="local")
    assert work.run_queued(conn, now=work._now(300)) == [] and calls == ["aaaaaaaa"]


def test_close_calls_sesstoken_closing_in_team(team, conn):
    _uid, eid = _executor(conn)
    iid = tracker.create(conn, "토큰", size="M")
    sesstoken.issue(conn, work_id=1, issue_id=iid, user_id=_uid, executor_id=eid)
    issues.handle_close_api(iid, "끝", no_report="T1", end="완료")
    row = conn.execute("SELECT dies_at FROM session_token WHERE issue_id=?", (iid,)).fetchone()
    assert row["dies_at"]


def test_close_response_uses_executor_wd_bin(team, conn):
    uid, eid = _executor(conn, wd_bin="/opt/alice-executor/bin")
    iid = tracker.create(conn, "경로", size="M")
    auth.bind(auth.Principal(uid, "member", "session", executor_id=eid))
    code, text = issues.handle_close_api(iid, "끝")
    assert code == 409 and "/opt/alice-executor/bin/issue-report" in text
    assert config.CLI_BIN not in text
    auth.bind(auth.Principal(uid, "member", "cookie"))
    code, text = issues.handle_close_api(iid, "끝")
    assert f"{config.CLI_BIN}/issue-report" in text


def test_close_response_personal_unchanged(conn):
    iid = tracker.create(conn, "개인 경로", size="M")
    code, text = issues.handle_close_api(iid, "끝")
    assert code == 409 and f"{config.CLI_BIN}/issue-report {iid}" in text
    assert issues.cli_bin_for(auth.current()) == config.CLI_BIN


# ── bin/issue-close 를 가짜 콘솔로 ───────────────────────────────────────────

class _FakeConsole(http.server.BaseHTTPRequestHandler):
    seen = []
    reply = {}

    def do_POST(self):
        _FakeConsole.seen.append(self.path)
        path = urllib.parse.urlparse(self.path).path
        code, body, ctype = _FakeConsole.reply.get(path.rsplit("/", 1)[-1], (404, "{}", "application/json"))
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


@pytest.fixture
def fake_console():
    _FakeConsole.seen = []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FakeConsole)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _run_cli(tmp_path, base, *args):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    fakebin = tmp_path / "fakebin"
    fakebin.mkdir(exist_ok=True)
    marker = tmp_path / "setsid-called"
    for name in ("setsid", "claude"):
        f = fakebin / name
        f.write_text(f"#!/bin/sh\ntouch {marker}\n")
        f.chmod(0o755)
    env = {"PATH": f"{fakebin}:/usr/bin:/bin", "HOME": str(home), "WATCHDOG_OPS": base,
           "WATCHDOG_TOKEN": "T", "CLAUDE_CODE_SESSION_ID": SID, "SUBEXEC_CLAUDE": str(fakebin / "claude")}
    p = subprocess.run([sys.executable, os.path.join(WD, "bin", "issue-close"), *args],
                       capture_output=True, text=True, env=env, timeout=30)
    return p, marker


def test_issue_close_schedules_stop_work_not_setsid(tmp_path, fake_console):
    _FakeConsole.reply = {"close": (200, f"closed #7 — u\nstop-work: #42 {ID8}\nbg: {ID8}", "text/plain")}
    p, marker = _run_cli(tmp_path, fake_console, "7", "끝", "--end", "완료")
    assert p.returncode == 0, p.stderr
    assert not marker.exists()                                    # setsid·claude 를 부르지 않았다
    [path] = _FakeConsole.seen
    q = urllib.parse.parse_qs(urllib.parse.urlparse(path).query)
    assert q["stop"] == [ID8] and q["end"] == ["완료"]
    assert "정리 예약(일 #42)" in p.stdout and "stop-work" not in p.stdout and "bg:" not in p.stdout


def test_issue_close_does_not_claim_schedule_when_console_did_not(tmp_path, fake_console):
    _FakeConsole.reply = {"close": (200, f"closed #7 — u\nstop-failed: {ID8} 실행기를 모른다\nbg: {ID8}",
                                    "text/plain")}
    p, marker = _run_cli(tmp_path, fake_console, "7", "끝", "--end", "완료")
    assert "정리 예약을 콘솔이 받지 않았다" in p.stdout and "실행기를 모른다" in p.stdout
    assert "정리 예약(일" not in p.stdout and not marker.exists()


def test_issue_close_keep_session_calls_keep_api(tmp_path, fake_console):
    _FakeConsole.reply = {"close": (200, f"closed #7 — u\nbg: {ID8}", "text/plain"),
                          "keep-session": (200, json.dumps({"ok": True, "kept": ID8, "cancelled": [5]}),
                                           "application/json")}
    p, marker = _run_cli(tmp_path, fake_console, "7", "끝", "--end", "완료", "--keep-session")
    close_path, keep_path = _FakeConsole.seen
    assert "stop" not in urllib.parse.parse_qs(urllib.parse.urlparse(close_path).query)
    assert keep_path == f"/api/issues/7/keep-session?bg={ID8}"
    assert "세션은 그대로 둔다(--keep-session)" in p.stdout and "1건" in p.stdout
    assert not marker.exists() and not (tmp_path / "home" / ".watchdog" / "sweep-keep").exists()


def test_issue_close_keep_session_does_not_lie_on_failure(tmp_path, fake_console):
    _FakeConsole.reply = {"close": (200, f"closed #7 — u\nbg: {ID8}", "text/plain"),
                          "keep-session": (409, json.dumps({"error": "기록돼 있지 않다"}), "application/json")}
    p, _m = _run_cli(tmp_path, fake_console, "7", "끝", "--end", "완료", "--keep-session")
    assert "세션은 그대로 둔다" not in p.stdout and "못 켰다" in p.stdout and "기록돼 있지 않다" in p.stdout


# ── 고침 회차 1(Task 10 리뷰 I1~I5, M1·M3·M10) ──────────────────────────────

SID_B = "bbbbbbbb-2222-4333-8444-555555555555"
MID = "20261020120000-abcdef01"


def _boom(*a, **kw):
    raise AssertionError("팀 모드가 콘솔 머신 쪽 길을 탔다")


def _guard(seen, why=""):
    def g(c, bg, resume):
        seen.append((bg, resume))
        return why
    return g


def _chat(conn, iid, sid=SID, text="x", guard=None):
    return sessionchat.send(conn, iid, {"sid": [sid], "text": [text]}, [], agents=None, agents_err="",
                            agents_all=_boom, resume=_boom, lookup=_boom, post=_boom, sock_exists=_boom,
                            guard=guard)


def _team_session(conn, **status):
    uid, eid = _executor(conn)
    iid = tracker.create(conn, "고침", size="M")
    tracker.add_session(conn, iid, "t", SID, ID8, executor_id=eid)
    sessowner.claim(conn, ID8, eid)   # 기록 몫이 하는 귀속(R2-C1)
    _status(conn, eid, issue=iid, **status)
    return uid, eid, iid


def test_team_chat_goes_through_wake_guard_with_wake_flag(team, conn):
    """I1 — 팀 대화도 #841 가드를 지난다. 맥박이 산 세션이라 하면 글 넣기(깨우기 아님), 상태 모름·끝남이면 깨우기다
    (실행기가 등록부에 없으면 되살린다). 가드가 사유를 돌려주면 409, 일을 넣지 않는다."""
    _uid, eid, iid = _team_session(conn, live=True)
    seen = []
    assert _chat(conn, iid, guard=_guard(seen))[0] == 200 and seen == [(ID8, False)]
    conn.execute("UPDATE work SET state='done' WHERE kind='chat'")   # 앞 대화가 아직 돌면 깨우기 자리를 쥔다(아래 시험)
    conn.commit()
    _status(conn, eid, issue=iid, live=None)
    assert _chat(conn, iid, guard=_guard(seen))[0] == 200 and seen[-1] == (ID8, True)
    code, body = _chat(conn, iid, guard=_guard(seen, "#9 는 조정 이슈다 — 현재 이슈 조정 세션은 2세대 cccccccc 다"))
    assert code == 409 and "조정 이슈" in body["error"]
    assert len(_work_rows(conn, "chat")) == 2


def test_team_chat_wake_holds_one_slot_per_sid(team, conn):
    """I1(#769 깨우기 자리) — 끝난 세션에 대화 일이 아직 안 끝났으면 둘째 깨우기는 409. 산 세션에는 여럿 넣는다."""
    _uid, eid, iid = _team_session(conn, live=False)
    assert _chat(conn, iid)[0] == 200
    code, body = _chat(conn, iid)
    assert code == 409 and body["error"] == sessionchat.WAKING_BUSY
    [w] = _work_rows(conn, "chat")
    assert tracker.session_chats(conn, iid, SID)[-1]["mid"] != body.get("mid")
    for state in ("leased", "started"):
        conn.execute("UPDATE work SET state=? WHERE id=?", (state, w["id"]))
        conn.commit()
        assert _chat(conn, iid)[0] == 409
    conn.execute("UPDATE work SET state='done' WHERE id=?", (w["id"],))
    conn.commit()
    assert _chat(conn, iid)[0] == 200                 # 앞 깨우기가 끝났다 — 실행기가 제 등록부로 다시 가른다
    _status(conn, eid, issue=iid, live=True)
    assert _chat(conn, iid)[0] == 200 and _chat(conn, iid)[0] == 200      # 산 세션에는 소켓으로 여럿
    assert len(_work_rows(conn, "chat")) == 4
    # 산 세션에 넣은 대화도 실행기에서 세션이 사라졌으면 되살림이 된다 — 그 일이 도는 동안 깨우기는 막는다
    _status(conn, eid, issue=iid, live=None)
    assert _chat(conn, iid)[0] == 409


def test_team_wake_check_uses_launch_blocked_not_console_registry(team, conn, monkeypatch):
    """I1 — 팀 모드 깨우기 판정은 콘솔 DB 의 `launch_blocked(caller=bg)` 다(콘솔 머신 등록부를 안 본다)."""
    import sessguard
    _uid, eid, iid = _team_session(conn, live=False)
    monkeypatch.setattr(sessguard, "registry_rows", _boom)
    assert sessguard.check_wake(conn, ID8, resume=True) == ""             # 자기는 세지 않는다
    _status(conn, eid, sid=SID_B, id8=SID_B[:8], issue=iid, live=True)
    why = sessguard.check_wake(conn, ID8, resume=True)
    assert why.startswith(f"#{iid}:") and SID_B[:8] in why
    assert sessguard.check_wake(conn, ID8, resume=False) == ""            # 글 넣기는 새 세션을 만들지 않는다
    conn.execute("DELETE FROM session_status WHERE sid=?", (SID_B,))
    work.enqueue(conn, "launch", {"prompt": "p"}, executor_id=eid, issue_id=iid)
    assert "발사 일" in sessguard.check_wake(conn, ID8, resume=True)
    seen = []
    code, body = _chat(conn, iid, guard=lambda c, bg, resume: (seen.append(resume),
                                                               sessguard.check_wake(c, bg, resume=resume))[1])
    assert code == 409 and "발사 일" in body["error"] and seen == [True] and _work_rows(conn, "chat") == []


def _code(mode, iid, sid=SID):
    item = {"repo": "r", "ref": "main", "path": "a.py", "start": 1, "end": 1, "snippet": "x", "note": "n",
            "wt": False, "sha": "0123456789ab", "seen": ""}
    return {"items": [item], "note": "봐라", "target": {"mode": mode, "sid": sid, "bg": sid[:8], "issue": iid}}


def _codesend(conn, p, guard=None):
    import codesend
    return codesend.send(p, agents=None, where={}, conn=conn, launch=_boom, resume=_boom,
                         agents_all=None, agents_all_err="x", guard=guard)


def test_team_codesend_goes_through_wake_guard_and_wake_slot(team, conn):
    """I1 — /code 팀 갈래도 가드(세션 갈래는 글 넣기, 이어 띄우기는 깨우기)와 깨우기 자리를 지난다. 막히면 우편도 없다."""
    _uid, eid, iid = _team_session(conn, live=False)
    seen = []
    assert _codesend(conn, _code("session", iid), _guard(seen))[0] == 200
    assert _codesend(conn, _code("resume", iid), _guard(seen))[0] == 200
    assert seen == [(ID8, False), (ID8, True)]
    assert [w["kind"] for w in _work_rows(conn)] == ["code_mail", "code_mail", "resume"]
    code, body = _codesend(conn, _code("resume", iid), _guard(seen))       # 앞 이어 띄우기가 아직 queued
    assert code == 409 and body["error"] == sessionchat.WAKING_BUSY
    code, body = _codesend(conn, _code("session", iid), _guard(seen, "조정 이슈다"))
    assert code == 409 and body["error"] == "조정 이슈다"
    assert [w["kind"] for w in _work_rows(conn)] == ["code_mail", "code_mail", "resume"]
    # 대화 깨우기가 도는 동안의 이어 띄우기도 막는다(같은 sid 의 깨우기 자리 하나)
    conn.execute("UPDATE work SET state='done' WHERE kind='resume'")
    conn.commit()
    assert _chat(conn, iid)[0] == 200
    assert _codesend(conn, _code("resume", iid))[0] == 409
    ok, out = dispatch.resume_claude(SID, "p", "/w/repo")                  # 넣는 자리도 같은 판정(원자적)
    assert not ok and out.startswith("refused: ") and sessionchat.WAKING_BUSY in out


def test_team_resume_needs_executor_usable_by_person(team, conn):
    """I2(Ruling I2) — 사람이 시킨 resume 은 그 사람이 쓸 수 있는 실행기로만. stop·chat·code_mail 은 그대로다."""
    alice, eid, iid = _team_session(conn, live=False)
    bob, _bob_eid = _executor(conn, "bob", "desk")
    _as(bob)
    ok, out = dispatch.resume_claude(SID, "p", "/w")
    assert not ok and out.startswith("refused: 남의 실행기") and _work_rows(conn, "resume") == []
    code, body = _codesend(conn, _code("resume", iid))
    assert code == 409 and "남의 실행기" in body["error"] and _work_rows(conn, "code_mail") == []
    assert dispatch.stop_session(ID8)[0] is True
    assert _chat(conn, iid)[0] == 200
    assert _codesend(conn, _code("session", iid))[0] == 200
    conn.execute("UPDATE work SET state='done'")
    conn.commit()
    _as(alice)
    ok, out = dispatch.resume_claude(SID, "p", "/w")
    assert ok and out.startswith("queued #")
    auth.clear()                                                            # 사람이 없는 일(자동 재개)은 보지 않는다
    conn.execute("UPDATE work SET state='done'")
    conn.commit()
    assert dispatch.resume_claude(SID, "p", "/w")[0] is True


def test_team_code_mail_status_from_beat_inbox(team, conn):
    """I5 — 팀 /code 우편의 전달 확인은 일 상태와 맥박의 `inbox.delivered` 로 답한다(콘솔 머신 우편함이 아니다)."""
    import codesend
    _uid, eid = _executor(conn)
    _status(conn, eid)
    out = dispatch.post_code_mail(SID, "전문", "짧게", {"items": 1, "repo": "r", "ref": "x"})
    wid = int(out.split("#")[1])
    key = f"{SID}:{out}"
    assert codesend.status_of([key])[key]["state"] == "pending"
    [r] = work.lease(conn, eid, free=0)
    assert dispatch._h_code_mail.__name__ and r["id"] == wid
    work.report(conn, eid, wid, "done", {"mid": MID})
    assert codesend.status_of([key])[key]["state"] == "pending"           # 우편함에 들어갔다 — 아직 안 집혔다
    _status(conn, eid, inbox={"delivered": [MID], "where": {}})
    got = codesend.status_of([key])[key]
    assert got["state"] == "delivered" and got["at"]
    other = f"{SID_B}:{out}"
    assert codesend.status_of([other])[other]["state"] == "missing"       # 남의 sid 로는 못 본다
    out2 = dispatch.post_code_mail(SID, "f", "s", {})
    wid2 = int(out2.split("#")[1])
    work.lease(conn, eid, free=0)
    work.report(conn, eid, wid2, "failed", {"error": "x"})
    k2 = f"{SID}:{out2}"
    assert codesend.status_of([k2])[k2]["state"] == "missing"
    k3 = f"{SID}:queued #999999"
    assert codesend.status_of([k3])[k3]["state"] == "missing"


def test_code_mail_handler_result_carries_mid(monkeypatch):
    import codeinbox
    monkeypatch.setattr(codeinbox, "post", lambda sid, full, short, meta: MID)
    v, state, res = dispatch._h_code_mail({"sid": SID, "full": "f", "short": "s", "meta": {}})
    assert (v, state, res) == (MID, "done", {"mid": MID})


def _team_sweep_env(monkeypatch, tmp_path):
    monkeypatch.setattr(batch, "SWEEP_STATE_PATH", str(tmp_path / "sweep-state.json"))
    monkeypatch.setattr(batch, "SWEEP_KEEP_DIR", str(tmp_path / "sweep-keep"))
    monkeypatch.setattr(dispatch, "agents", _boom)              # 팀 모드는 콘솔 머신의 세션 목록을 안 본다
    monkeypatch.setattr(dispatch, "tmux_sessions", _boom)


def test_team_sweep_targets_come_from_beat_and_stop_only_when_detached(team, conn, monkeypatch, tmp_path):
    """I4 + Ruling — 팀 자동 정리 대상은 `session_status`(잡 상태 done, 산 세션, 실행기 online)다. `attached` 가
    명시적으로 false 일 때만 멈춘다 — true·없음·null 이면 그대로 둔다(사람이 붙어 보는 세션을 끊지 않는 쪽)."""
    _team_sweep_env(monkeypatch, tmp_path)
    _uid, eid = _executor(conn)
    _uid2, off = _executor(conn, "carol", "old")
    conn.execute("UPDATE executor SET last_beat='2020-01-01T00:00:00' WHERE id=?", (off,))
    iid = tracker.create(conn, "정리", size="M")
    cases = {"a1": dict(attached=False, state="done"), "a2": dict(attached=True, state="done"),
             "a3": dict(state="done"), "a4": dict(attached=None, state="done"),
             "a5": dict(attached=False, state="working"), "a6": dict(attached=False, state="done", live=None),
             "a7": dict(attached=False, state="done", ex=off)}
    for n, (k, d) in enumerate(cases.items()):
        id8 = f"{k}00000a"[:8]
        sid = f"{id8}-2222-4333-8444-55555555555{n}"
        d = dict(d)
        ex = d.pop("ex", eid)
        d.setdefault("live", True)
        tracker.add_session(conn, iid, "t", sid, id8, executor_id=ex)
        sessowner.claim(conn, id8, ex)   # 기록 몫이 하는 귀속(R2-C1)
        _status(conn, ex, sid=sid, id8=id8, issue=iid, **d)
    batch.sweep_finished("2026-10-20T10:00:00")
    n, line = batch.sweep_finished("2026-10-20T11:00:00")
    stops = _work_rows(conn, "stop")
    assert n == 1 and [(w["payload"]["bg_id"], w["executor_id"]) for w in stops] == [("a100000a", eid)], line


def test_team_sweep_folds_on_db_failure(team, monkeypatch, tmp_path):
    _team_sweep_env(monkeypatch, tmp_path)

    def broken():
        raise tracker.sqlite3.OperationalError("잠김")
    monkeypatch.setattr(tracker, "connect", broken)
    n, line = batch.sweep_finished("2026-10-20T10:00:00")
    assert n == 0 and line.startswith("맥박 세션·발사 이력 조회 실패 — 정리 건너뜀")


def test_young_session_before_first_beat_is_unknown(team, conn):
    """M1 — 보고 뒤 첫 맥박 전(세션 행이 갓 지어졌고 `session_status` 에 아직 없음)은 「끝남」이 아니라 「상태 모름」이다.
    대화의 세션 확인도 그 창 안에서는 bg id 로 받는다."""
    _uid, eid = _executor(conn)
    iid = tracker.create(conn, "막 뜸", size="M")
    tracker.add_session(conn, iid, "t", "", ID8, executor_id=eid)          # sessionId 는 첫 맥박이 채운다
    sessowner.claim(conn, ID8, eid)   # 기록 몫이 하는 귀속(R2-C1)
    assert sessionlist.sessview(conn, SID)["state"] == "unknown"
    assert sessionlist.sessview(conn, "", bg=ID8)["state"] == "unknown"
    rnd = sessionlist.Round(iid, 0, 0, ID8, SID, "", "", "")
    issue = {"state": "doing", "tags": ""}
    sig = sessionlist.collect(conn, rnd, registry=None, now=sessionlist.dt.datetime.now(), issue=issue,
                              issue_live=False, latest=True)
    assert sig.live is None and not sig.relaunch and sessionlist.verdict(sig).group == "unknown"
    mine, err = sessionchat._check_sid_team(conn, iid, SID)
    assert err is None and mine[SID]["bg_id"] == ID8
    # 첫 맥박이 그 bg 의 진짜 sessionId 를 올렸으면 창은 닫힌다 — 앞 8자만 같은 다른 sid 는 못 들어온다
    real = ID8 + "-9999-4333-8444-555555555555"
    _status(conn, eid, sid=real, id8=ID8, issue=iid)
    assert sessionchat._check_sid_team(conn, iid, SID)[1][0] == 400
    assert sessionlist.young_row(conn, bg=ID8) is None
    conn.execute("DELETE FROM session_status")
    conn.commit()
    conn.execute("UPDATE issue_session SET created='2020-01-01T00:00:00' WHERE issue_id=?", (iid,))
    conn.commit()
    assert sessionlist.sessview(conn, SID)["state"] == "gone"
    assert sessionchat._check_sid_team(conn, iid, SID)[1][0] == 400
    sig = sessionlist.collect(conn, rnd, registry=None, now=sessionlist.dt.datetime.now(), issue=issue,
                              issue_live=False, latest=True)
    assert sig.live is False and sig.relaunch


def test_team_agents_count_unknown_sessions(team, conn):
    """M3 — 승인 대기열 상한의 산 세션 셈은 모르면 센다(fail-closed): `live: null` 과 꺼진 실행기의 세션도 든다.
    `live: false`(실행기가 끝남을 확인했다)와 폐기된 실행기의 세션은 안 센다."""
    _uid, eid = _executor(conn)
    _uid2, off = _executor(conn, "carol", "old")
    _uid3, gone = _executor(conn, "dave", "revoked")
    conn.execute("UPDATE executor SET last_beat='2020-01-01T00:00:00' WHERE id=?", (off,))
    conn.execute("UPDATE executor SET revoked_at=? WHERE id=?", (tracker._now(), gone))
    rows = (("c1000000", eid, True), ("c2000000", eid, None), ("c3000000", eid, False),
            ("c4000000", off, True), ("c5000000", gone, True))
    for n, (id8, ex, live) in enumerate(rows):
        _status(conn, ex, sid=f"{id8}-2222-4333-8444-55555555555{n}", id8=id8, live=live)
    assert set(issues._team_agents()) == {"c1000000", "c2000000", "c4000000"}


def test_close_stop_with_session_token_must_be_its_own_id8(team, conn):
    """M10 — 세션 토큰으로 닫으면 `stop=` 은 그 토큰의 세션(id8)만 — 같은 이슈 형제 세션을 멈추지 못한다."""
    uid, eid = _executor(conn)
    iid = tracker.create(conn, "형제", size="M")
    for b in ("aaaaaaaa", "bbbbbbbb"):
        tracker.add_session(conn, iid, "t", "", b, executor_id=eid)
        sessowner.claim(conn, b, eid)   # 기록 몫이 하는 귀속(R2-C1)
    auth.bind(auth.Principal(uid, "member", "session", executor_id=eid, issue_id=iid, id8="aaaaaaaa"))
    code, text = issues.handle_close_api(iid, "끝", no_report="T1", end="완료", stop="bbbbbbbb")
    assert code == 200 and "stop-work" not in text and _work_rows(conn, "stop") == []
    code, text = issues.handle_close_api(iid, "", stop="aaaaaaaa")
    [w] = _work_rows(conn, "stop")
    assert f"stop-work: #{w['id']} aaaaaaaa" in text
    auth.bind(auth.Principal(uid, "member", "cookie"))                      # 사람은 지금처럼 이슈 소속만
    code, text = issues.handle_close_api(iid, "", stop="bbbbbbbb")
    assert "stop-work" in text


def test_test_process_does_not_start_console_threads():
    """I3 — 시험은 콘솔의 대기 일 고리·실행기 1분 검사 스레드를 띄우지 않는다(뒤 시험의 DB 를 만진다)."""
    import console
    before = {t.ident for t in threading.enumerate()}
    console._local_queue()
    executor_api.start_sweeper()
    new = [t.name for t in threading.enumerate() if t.ident not in before]
    assert "local-queue" not in new and "executor-sweep" not in new


def test_local_queue_starts_daemon_thread_in_personal_only(monkeypatch):
    import console
    from helpers import _REAL_LOCAL_QUEUE, _REAL_START_SWEEPER
    ran = threading.Event()
    monkeypatch.setattr(console, "_local_queue_loop", ran.set)
    monkeypatch.setattr(console, "_local_queue", _REAL_LOCAL_QUEUE)
    th = console._local_queue()
    th.join(5)
    assert th.name == "local-queue" and th.daemon and ran.is_set()
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert console._local_queue() is None
    swept = threading.Event()
    monkeypatch.setattr(executor_api, "_sweep_loop", swept.set)
    th = _REAL_START_SWEEPER()
    th.join(5)
    assert th.name == "executor-sweep" and swept.is_set()
