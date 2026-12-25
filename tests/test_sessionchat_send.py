"""이슈 화면 세션 대화 — 보내기(이슈 #807 spec 6절). 소켓·resume 갈래와 원자성."""
import json
import os
import sqlite3
import subprocess

import pytest

import dispatch
import issue_file
import peersock
import sessionchat
import sessionchat_data as sd
import sessionwake
import tracker


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


def _form(sid=sd.SID, text="안녕"):
    return {"sid": [sid], "text": [text]}


def _img(name="a.png", data=sd.PNG):
    return {"name": "img", "filename": name, "data": data}


def _counts(conn):
    return tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                 for t in ("issue_session_chat", "issue_file", "issue_log"))


def _last_log(conn, iid):
    return conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id DESC LIMIT 1",
                        (iid,)).fetchone()[0]


def _row(pid=4242, sock="/tmp/s.sock", status="idle"):
    return {"pid": pid, "sock": sock, "status": status, "cwd": "/tmp", "name": "t"}


def _rec():
    """(호출 기록, post 가짜, resume 가짜)."""
    calls = {"post": [], "resume": []}

    def post(sock, text, **kw):
        calls["post"].append((sock, text))

    def resume(sid, prompt, cwd):
        calls["resume"].append((sid, prompt, cwd))
        return True, "woke"
    return calls, post, resume


def _send(conn, iid, form, files=(), *, lookup, post, resume, agents=None, agents_all=None,
          exists=lambda p: True, spawn=None, **kw):
    return sessionchat.send(conn, iid, form, list(files), agents=agents, agents_err="",
                            agents_all=agents_all or (lambda: ([], "")), resume=resume,
                            lookup=lookup, post=post, sock_exists=exists, now=sd.NOW, spawn=spawn, **kw)


class _Clock:
    t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _drive(monkeypatch, fn, *, registry, read_rows=lambda p: []):
    """잡아 둔 깨우기 일(`spawn` 이 받은 fn)을 이 스레드에서 끝까지 돈다 — 시계는 가짜(상한까지 곧바로), 레지스트리·기록은
    주어진 것으로. resume·lookup·post 는 send 가 일에 실은 그대로다."""
    real, c = sessionwake.run, _Clock()
    monkeypatch.setattr(sessionwake, "run", lambda job, **kw: real(
        job, **{**kw, "registry": registry, "read_rows": read_rows, "size_of": lambda p: 0, "sleep": c.sleep, "clock": c}))
    fn()


def _chat_row(conn):
    return dict(conn.execute("SELECT * FROM issue_session_chat ORDER BY id DESC LIMIT 1").fetchone())


def test_send_live_session_posts_to_the_socket_saves_image_and_logs(conn):
    iid = sd.issue_with_session(conn)
    calls, post, resume = _rec()
    code, obj = _send(conn, iid, _form(text="사진 봐"), [_img()], lookup=lambda s: _row(),
                      post=post, resume=resume, agents=sd.live())
    assert code == 200 and obj["ok"] and obj["mode"] == "socket"
    assert obj["mid"].startswith("c") and len(obj["mid"]) == 9
    (sock, body), = calls["post"]
    assert sock == "/tmp/s.sock" and body.startswith(f"[관제소 이슈 #{iid} 대화 {obj['mid']} ")
    assert "사진 봐" in body and issue_file.path_for(iid, 1) in body
    row = conn.execute("SELECT mode, mid, text, fids FROM issue_session_chat").fetchone()
    assert tuple(row) == ("socket", obj["mid"], "사진 봐", "1")
    assert _last_log(conn, iid) == f"[대화] 세션 {sd.BG} ← 글 4자, 이미지 1장 ({obj['mid']}, socket)"
    assert calls["resume"] == []


def test_send_stopped_session_answers_waking_and_resumes_in_the_job(conn, tmp_path, monkeypatch):
    """설계 5.8 — 깨우기 갈래는 행을 `waking` 으로 먼저 쓰고 곧바로 답한다. 이어 띄우기는 일(spawn)이 돈다."""
    iid = sd.issue_with_session(conn)
    calls, post, resume = _rec()
    fns, woke = [], []
    rows_all = [{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": str(tmp_path)}]
    code, obj = _send(conn, iid, _form(text="이어서"), lookup=lambda s: None, post=post,
                      resume=resume, agents={}, agents_all=lambda: (rows_all, ""), spawn=fns.append,
                      on_woke=lambda: woke.append(1))
    assert (code, obj["ok"], obj["state"], obj["mode"]) == (200, True, "waking", "resume")
    assert obj["mid"].startswith("c") and obj["chat_id"] and "unstopped" not in obj
    row = _chat_row(conn)
    assert (row["mode"], row["state"], row["mid"]) == ("resume", "waking", obj["mid"])
    assert calls["resume"] == [] and len(fns) == 1 and sessionwake.running(sd.SID)
    assert _last_log(conn, iid).endswith(", resume)")
    _drive(monkeypatch, fns[0], registry=lambda: [sd.reg()])
    (sid, prompt, cwd), = calls["resume"]
    assert sid == sd.SID and cwd == str(tmp_path) and prompt.startswith(f"[관제소 이슈 #{iid} 대화 {obj['mid']} ")
    assert "이어서" in prompt and calls["post"] == [] and woke == [1]
    assert _chat_row(conn)["state"] == "sent" and not sessionwake.running(sd.SID)


@pytest.mark.parametrize("runs", [False, True])
def test_sync_resume_that_is_not_a_failure(conn, tmp_path, runs):
    """떴는지 모르면 첨부를 두고 모른다고 하고, 이미 돌고 있으면 아무것도 안 들어갔으니 거두고 기다리라고 한다(이슈 #20676)."""
    iid = sd.issue_with_session(conn)

    def resume(*a):
        if runs:
            return dispatch.Awake((False, "이미 돈다"))
        raise subprocess.TimeoutExpired(["claude"], 20)
    rows_all = [{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": str(tmp_path)}]
    code, obj = _send(conn, iid, _form(text="이어서"), [_img()], lookup=lambda s: None, post=None, resume=resume, agents={},
                      agents_all=lambda: (rows_all, ""), wake_async=False)
    kept = os.path.exists(issue_file.path_for(iid, 1))
    if runs:
        assert (code, obj["error"], kept) == (409, sessionchat.WAKING_BUSY, False)
    else:
        assert code == 502 and obj["unsure"] and obj["error"].startswith(sessionchat.UNSURE_FAIL) and kept
    assert sessionchat.waking(sd.SID)


def test_send_socket_failure_keeps_a_failed_row_and_the_files(conn):
    """설계 5.8 — 소켓 실패는 행을 failed + 까닭으로 쓰고 첨부를 남긴다(다시 보내기가 같은 파일을 쓴다)."""
    iid = sd.issue_with_session(conn)

    def post(sock, text, **kw):
        raise peersock.PeerError("연결 실패(/tmp/s.sock): Connection refused")
    code, obj = _send(conn, iid, _form(), [_img()], lookup=lambda s: _row(), post=post,
                      resume=None, agents=sd.live())
    assert code == 502 and "세션 소켓에 못 붙었다" in obj["error"] and "refused" in obj["error"]
    assert obj["state"] == "failed" and obj["mid"].startswith("c") and "ok" not in obj
    row = _chat_row(conn)
    assert (row["state"], row["mid"], row["fids"]) == ("failed", obj["mid"], "1")
    assert row["reason"] == "세션 소켓에 못 붙었다: 연결 실패(/tmp/s.sock): Connection refused"
    assert len(tracker.files_for(conn, iid)) == 1


def test_send_socket_file_missing_is_502_not_resume(conn):
    iid = sd.issue_with_session(conn)
    calls, post, resume = _rec()
    code, obj = _send(conn, iid, _form(), lookup=lambda s: _row(), post=post, resume=resume,
                      agents=sd.live(), exists=lambda p: False)
    assert code == 502 and "세션 소켓에 못 붙었다" in obj["error"]
    assert calls == {"post": [], "resume": []} and _counts(conn) == (0, 0, 0)


def test_send_registry_error_is_502(conn):
    iid = sd.issue_with_session(conn)

    def lookup(s):
        raise peersock.RegistryError("Permission denied")
    code, obj = _send(conn, iid, _form(), lookup=lookup, post=None, resume=None, agents=sd.live())
    assert code == 502 and "세션 목록을 못 물어봤다" in obj["error"]


def test_send_resume_failure_is_a_failed_row_written_by_the_job(conn, tmp_path):
    """이어 띄우기 실패는 POST 가 아니라 일이 행에 남긴다 — 첨부는 다시 보내기를 위해 둔다(설계 5.8)."""
    iid = sd.issue_with_session(conn)
    rows_all = [{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": str(tmp_path)}]
    code, obj = _send(conn, iid, _form(), [_img()], lookup=lambda s: None, post=None,
                      resume=lambda sid, p, c: (False, "rc=1"), agents={},
                      agents_all=lambda: (rows_all, ""), spawn=lambda f: f())
    assert (code, obj["state"]) == (200, "waking")
    row = _chat_row(conn)
    assert (row["state"], row["reason"], row["fids"]) == ("failed", "이어 띄우기 실패 — rc=1", "1")
    assert len(tracker.files_for(conn, iid)) == 1
    assert not sessionchat.waking(sd.SID) and not sessionwake.running(sd.SID)


@pytest.mark.parametrize("rows_all, want", [
    ([], 409), ([{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": ""}], 409),
    ([{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": "/tmp/bad name"}], 409),
    ([{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": "/tmp/does-not-exist-807"}], 409)])
def test_send_resume_folder_checks_leave_nothing(conn, rows_all, want):
    iid = sd.issue_with_session(conn)
    code, _ = _send(conn, iid, _form(), [_img()], lookup=lambda s: None, post=None,
                    resume=None, agents={}, agents_all=lambda: (rows_all, ""))
    assert code == want and _counts(conn) == (0, 0, 0)


def test_send_while_another_path_wakes_is_409(conn, tmp_path):
    """다른 길(`codesend`·`coord`)이 깨우기 자리를 잡았으면 409 그대로 — 아무것도 쓰지 않는다."""
    iid = sd.issue_with_session(conn)
    assert sessionchat._claim_wake(sd.SID)
    rows_all = [{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": str(tmp_path)}]
    code, obj = _send(conn, iid, _form(), [_img()], lookup=lambda s: None, post=None, resume=None,
                      agents={}, agents_all=lambda: (rows_all, ""))
    assert code == 409 and obj["error"] == sessionchat.WAKING_BUSY
    assert _counts(conn) == (0, 0, 0)


def test_send_while_this_sessions_job_runs_is_held(conn, tmp_path):
    """이 세션의 깨우기 일이 돌면 둘째 글부터 받아 둔다(행 held, 일의 줄에 선다) — 소켓·깨우기는 부르지 않는다."""
    iid = sd.issue_with_session(conn)
    calls, post, resume = _rec()
    rows_all = [{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": str(tmp_path)}]
    kw = dict(lookup=lambda s: None, post=post, resume=resume, agents={}, agents_all=lambda: (rows_all, ""))
    fns = []
    first = _send(conn, iid, _form(text="첫 글"), spawn=fns.append, **kw)[1]
    code, obj = _send(conn, iid, _form(text="둘째"), [_img()], spawn=fns.append, **kw)
    assert (code, obj["ok"], obj["state"]) == (200, True, "held") and obj["mid"] != first["mid"]
    row = _chat_row(conn)
    assert (row["state"], row["mode"], row["text"], row["fids"]) == ("held", "socket", "둘째", "1")
    held = sessionwake._jobs[sd.SID]["held"]
    assert [h[0] for h in held] == [row["id"]] and held[0][1].startswith(f"[관제소 이슈 #{iid} 대화 {obj['mid']} ")
    assert len(fns) == 1 and calls == {"post": [], "resume": []}


def test_send_held_falls_back_to_the_normal_way_when_the_job_just_ended(conn, tmp_path, monkeypatch):
    """F13 — `hold()` 가 False(일이 막 끝났다)면 받아 둔 행을 보통 길로 보낸다: 산 세션이면 소켓으로 sent."""
    iid = sd.issue_with_session(conn)
    calls, post, resume = _rec()
    monkeypatch.setattr(sessionwake, "running", lambda sid: True)
    monkeypatch.setattr(sessionwake, "hold", lambda sid, cid, body: False)
    code, obj = _send(conn, iid, _form(text="둘째"), lookup=lambda s: _row(), post=post, resume=resume,
                      agents=sd.live())
    assert (code, obj["state"], obj["mode"]) == (200, "sent", "socket") and len(calls["post"]) == 1
    row = _chat_row(conn)
    assert (row["state"], row["mode"], row["mid"]) == ("sent", "socket", obj["mid"])
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0] == 1


def test_send_held_fallback_to_wake_rewrites_the_mode(conn, tmp_path, monkeypatch):
    """F13 양 상태 — 보통 길이 깨우기면 같은 행이 waking·resume 이 되고 일이 뜬다."""
    iid = sd.issue_with_session(conn)
    calls, post, resume = _rec()
    rows_all = [{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": str(tmp_path)}]
    monkeypatch.setattr(sessionwake, "running", lambda sid: True)
    monkeypatch.setattr(sessionwake, "hold", lambda sid, cid, body: False)
    fns = []
    code, obj = _send(conn, iid, _form(text="둘째"), lookup=lambda s: None, post=post, resume=resume,
                      agents={}, agents_all=lambda: (rows_all, ""), spawn=fns.append)
    assert (code, obj["state"], obj["mode"]) == (200, "waking", "resume") and len(fns) == 1
    row = _chat_row(conn)
    assert (row["state"], row["mode"]) == ("waking", "resume")


def test_send_held_fallback_error_fails_the_row(conn, monkeypatch):
    """F13 — 보통 길이 거절(409·502)이면 받아 둔 행을 일 없는 held 로 두지 않는다(「관제소가 다시 떴다」 거짓) — failed."""
    iid = sd.issue_with_session(conn)
    monkeypatch.setattr(sessionwake, "running", lambda sid: True)
    monkeypatch.setattr(sessionwake, "hold", lambda sid, cid, body: False)
    code, obj = _send(conn, iid, _form(), lookup=lambda s: None, post=None, resume=None, agents={},
                      agents_all=lambda: ([], ""))
    assert code == 409
    row = _chat_row(conn)
    assert row["state"] == "failed" and row["reason"] == obj["error"]


def test_send_success_holds_the_wake_slot_and_failure_releases_it(conn, tmp_path, monkeypatch):
    """깨우기 자리는 요청 스레드가 아니라 일이 끝날 때 놓는다 — 성공이면 유예로 잡고 실패면 곧바로 놓는다."""
    iid = sd.issue_with_session(conn)
    rows_all = [{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": str(tmp_path)}]
    _send(conn, iid, _form(), lookup=lambda s: None, post=None,
          resume=lambda *a: (False, "x"), agents={}, agents_all=lambda: (rows_all, ""), spawn=lambda f: f())
    assert not sessionchat.waking(sd.SID)
    fns = []
    _send(conn, iid, _form(), lookup=lambda s: None, post=None,
          resume=lambda *a: (True, "woke"), agents={}, agents_all=lambda: (rows_all, ""), spawn=fns.append)
    assert sessionchat.waking(sd.SID)                                      # 도는 동안 잡혀 있다
    _drive(monkeypatch, fns[0], registry=lambda: [sd.reg()])
    assert sessionchat.waking(sd.SID) and not sessionwake.running(sd.SID)  # 성공 뒤 유예
    assert sessionchat._waking[sd.SID] != float("inf")


def test_send_clears_the_stop_marker_and_says_so(conn):
    """풀림 1(설계 5.7) — 사람이 보내면 멈춤 표식을 지우고 응답에 `unstopped`. 표식이 없으면 그 키도 없다."""
    import sessionctl
    iid = sd.issue_with_session(conn)
    calls, post, resume = _rec()
    sessionctl.put_marker(sd.SID, 7, "p1", 10)
    code, obj = _send(conn, iid, _form(), lookup=lambda s: _row(), post=post, resume=resume, agents=sd.live())
    assert code == 200 and obj["unstopped"] is True and sessionctl.marker(sd.SID) is None
    code, obj = _send(conn, iid, _form(), lookup=lambda s: _row(), post=post, resume=resume, agents=sd.live())
    assert code == 200 and "unstopped" not in obj


def test_send_failure_keeps_the_stop_marker(conn):
    """실패한 보내기는 사람 행동이 닿지 않았다 — 표식을 그대로 둔다."""
    import sessionctl
    iid = sd.issue_with_session(conn)
    sessionctl.put_marker(sd.SID, 7, "p1", 10)

    def post(sock, text, **kw):
        raise peersock.PeerError("refused")
    code, obj = _send(conn, iid, _form(), lookup=lambda s: _row(), post=post, resume=None, agents=sd.live())
    assert code == 502 and "unstopped" not in obj and sessionctl.marker(sd.SID) is not None


def test_resend_reuses_the_old_files_and_names_the_old_row(conn):
    """다시 보내기(`fids=`·`resend_of=`) — 업로드를 건너뛰고 옛 첨부를 쓴다. 새 행의 fids 는 옛 행 그대로, 본문은 있는
    첨부만(지워진 파일은 렌더가 「지워진 파일」 칩으로)."""
    iid = sd.issue_with_session(conn)
    calls, post, resume = _rec()
    _send(conn, iid, _form(text="원글"), [_img(), _img("b.log", b"log\n")], lookup=lambda s: _row(),
          post=lambda *a, **k: (_ for _ in ()).throw(peersock.PeerError("x")), resume=None, agents=sd.live())
    old = _chat_row(conn)
    issue_file.delete(conn, iid, 2)
    code, obj = _send(conn, iid, _form(text="원글"), lookup=lambda s: _row(), post=post, resume=resume,
                      agents=sd.live(), fids=[1, 2], resend_of=old["id"])
    assert (code, obj["state"]) == (200, "sent")
    new = _chat_row(conn)
    assert (new["fids"], new["resend_of"], new["text"], new["state"]) == ("1,2", old["id"], "원글", "sent")
    (_s, body), = calls["post"]
    assert issue_file.path_for(iid, 1) in body and issue_file.path_for(iid, 2) not in body and "첨부 파일" not in body
    assert len(tracker.files_for(conn, iid)) == 1


def test_body_of_rebuilds_the_body_from_the_row(conn):
    iid = sd.issue_with_session(conn)
    calls, post, resume = _rec()
    _send(conn, iid, _form(text="사진과 로그"), [_img(), _img("b.log", b"log\n")], lookup=lambda s: _row(), post=post,
          resume=resume, agents=sd.live())
    (_s, sent), = calls["post"]
    assert sessionchat.body_of(conn, iid, _chat_row(conn), now=sd.NOW) == sent


def test_send_rejects_bad_input(conn):
    iid = sd.issue_with_session(conn)
    kw = dict(lookup=lambda s: _row(), post=None, resume=None, agents=sd.live())
    assert _send(conn, iid, _form(text=""), **kw)[0] == 400
    assert _send(conn, iid, _form(text="x" * 8001), **kw)[0] == 400
    assert _send(conn, iid, _form(sid="nope"), **kw)[0] == 400
    # 이미지가 아닌 파일은 받는다(이슈 #2022) — 0 바이트는 거절하고 아무것도 안 남긴다
    assert _send(conn, iid, _form(text="글"), [_img("h.log", b"")], **kw)[0] == 400
    assert _counts(conn) == (0, 0, 0)


def test_send_non_image_file_goes_as_a_file_list(conn):
    """이미지가 아닌 파일(이슈 #2022) — 원래 이름의 basename 으로 저장하고 본문에 별도 목록으로, 로그 줄에 파일 수."""
    iid = sd.issue_with_session(conn)
    calls, post, resume = _rec()
    code, obj = _send(conn, iid, _form(text="로그 봐"), [_img("C:\\logs\\server.log", b"ERROR boom\n"), _img()],
                      lookup=lambda s: _row(), post=post, resume=resume, agents=sd.live())
    assert code == 200 and obj["ok"], obj
    (_sock, body), = calls["post"]
    assert "첨부 이미지 1장 — Read 도구로 열어 봐라:\n- a.png → " + issue_file.path_for(iid, 1) in body
    assert ("첨부 파일 1개 — 형식을 확인하고 읽어라(압축이면 임시 폴더에 풀어라):\n- server.log → "
            + issue_file.path_for(iid, 2)) in body
    names = [r["name"] for r in tracker.files_for(conn, iid)]
    assert sorted(names) == ["a.png", "server.log"]
    assert _last_log(conn, iid) == (f"[대화] 세션 {sd.BG} ← 글 4자, 이미지 1장, 파일 1개 "
                                    f"({obj['mid']}, socket)")
    assert conn.execute("SELECT fids FROM issue_session_chat").fetchone()[0] == "1,2"


def test_send_normalizes_browser_crlf_before_counting(conn):
    iid = sd.issue_with_session(conn)
    calls, post, resume = _rec()
    _send(conn, iid, _form(text="a\r\nb\rc"), lookup=lambda s: _row(), post=post, resume=resume,
          agents=sd.live())
    assert conn.execute("SELECT text FROM issue_session_chat").fetchone()[0] == "a\nb\nc"
    assert "글 5자" in _last_log(conn, iid)


def test_send_record_failure_after_socket_post_is_500_with_mid(conn, monkeypatch):
    """글은 소켓으로 나갔는데 행 쓰기가 실패하면 500 이고 mid 를 돌려주며, 행·로그는 남지 않는다."""
    iid = sd.issue_with_session(conn)
    calls, post, resume = _rec()

    def boom(*a, **kw):
        raise sqlite3.OperationalError("locked")
    monkeypatch.setattr(tracker, "add_session_chat", boom)
    code, obj = _send(conn, iid, _form(), lookup=lambda s: _row(), post=post, resume=resume,
                      agents=sd.live())
    assert code == 500 and obj["mid"].startswith("c") and "기록을 못 남겼다" in obj["error"]
    assert len(calls["post"]) == 1
    assert _counts(conn) == (0, 0, 0)


def test_send_unexpected_error_on_resume_branch_releases_the_wake_slot(conn, tmp_path,
                                                                        monkeypatch):
    """이어 띄우기 갈래에서 일을 띄우기 전에 예상 밖 예외가 나도 예외는 그대로 올라가고 깨우기 자리는 놓인다."""
    iid = sd.issue_with_session(conn)
    rows_all = [{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": str(tmp_path)}]

    def boom(*a, **kw):
        raise RuntimeError("예상 밖")
    monkeypatch.setattr(issue_file, "save", boom)
    with pytest.raises(RuntimeError):
        _send(conn, iid, _form(), [_img()], lookup=lambda s: None, post=None, resume=None,
              agents={}, agents_all=lambda: (rows_all, ""))
    assert not sessionchat.waking(sd.SID) and not sessionwake.running(sd.SID)


def test_send_resume_exception_is_a_failed_row_and_releases_the_slot(conn, tmp_path):
    """이어 띄우기 자체가 예외를 내면 일이 (False, 사유)로 접어 행을 failed 로 쓰고 자리를 놓는다."""
    iid = sd.issue_with_session(conn)
    rows_all = [{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": str(tmp_path)}]

    def boom(*a):
        raise RuntimeError("예상 밖")
    code, obj = _send(conn, iid, _form(), lookup=lambda s: None, post=None, resume=boom, agents={},
                      agents_all=lambda: (rows_all, ""), spawn=lambda f: f())
    assert (code, obj["state"]) == (200, "waking")
    assert (_chat_row(conn)["state"], _chat_row(conn)["reason"]) == ("failed", "이어 띄우기 실패 — 예상 밖")
    assert not sessionchat.waking(sd.SID)


def test_send_spawn_failure_releases_the_slot_and_fails_the_row(conn, tmp_path):
    """일을 못 띄우면(스레드 생성 실패) 자리를 놓고 행을 waking 으로 두지 않는다."""
    iid = sd.issue_with_session(conn)
    rows_all = [{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": str(tmp_path)}]

    def spawn(fn):
        raise RuntimeError("can't start new thread")
    with pytest.raises(RuntimeError):
        _send(conn, iid, _form(), lookup=lambda s: None, post=None, resume=None, agents={},
              agents_all=lambda: (rows_all, ""), spawn=spawn)
    assert not sessionchat.waking(sd.SID) and not sessionwake.running(sd.SID)
    assert _chat_row(conn)["state"] == "failed"


def test_send_agents_all_failure_on_resume_branch_is_502(conn):
    """끝난 세션을 찾으려 물은 전체 목록이 실패하면 502 이고 아무것도 남지 않는다."""
    iid = sd.issue_with_session(conn)
    code, obj = _send(conn, iid, _form(), [_img()], lookup=lambda s: None, post=None,
                      resume=None, agents={}, agents_all=lambda: (None, "ssh 실패"))
    assert code == 502 and "ssh 실패" in obj["error"]
    assert _counts(conn) == (0, 0, 0)


def test_send_save_failure_rolls_back_saved_images(conn, monkeypatch):
    iid = sd.issue_with_session(conn)
    real = issue_file.save
    n = {"k": 0}

    def flaky(c, i, name, data):
        n["k"] += 1
        if n["k"] == 2:
            raise OSError("disk")
        return real(c, i, name, data)
    monkeypatch.setattr(issue_file, "save", flaky)
    code, _ = _send(conn, iid, _form(), [_img("a.png"), _img("b.png")], lookup=lambda s: _row(),
                    post=None, resume=None, agents=sd.live())
    assert code == 500 and _counts(conn) == (0, 0, 0)


def test_log_rows_stay_out_of_the_launch_prompt_window(conn):
    """옛 파일 269행의 검사 그대로 — `issues._logs_block` 이 [대화] 행을 뺀다."""
    import issues
    iid = sd.issue_with_session(conn)
    calls, post, resume = _rec()
    _send(conn, iid, _form(text="숨겨라"), lookup=lambda s: _row(), post=post, resume=resume,
          agents=sd.live())
    tracker.add_log(conn, iid, "[결정] 패널은 세션 목록 바로 아래에 둔다")
    block = issues._logs_block(iid)
    assert "[결정] 패널은" in block and "[대화]" not in block


def test_conftest_isolates_registry_and_projects(_isolate_session_chat, tmp_path):
    import os
    assert os.environ["WATCHDOG_CLAUDE_SESSIONS"] == str(tmp_path / "sessions")
    assert os.environ["WATCHDOG_CLAUDE_PROJECTS"] == str(tmp_path / "projects")
