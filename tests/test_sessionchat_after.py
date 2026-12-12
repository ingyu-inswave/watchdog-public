"""세션 대화의 끝난 뒤 보내기·멈추고 보내기(이슈 #2395) — `sessionchat.send` 의 `when` 갈래와 `chat_after` 일(`run_after`).

지키는 것: 일하는 세션에 `after`·`stop` 으로 보낸 글은 행 `after` + 일 하나이고 지금은 아무것도 안 넘긴다 · 일은 턴이 끝났을 때만
넘기고(`after → sent` 한 문장) 아직 일하면 다시 보고 · 거둔 글은 안 넘긴다 · 세션이 사라지면 `failed` · 쉬는 세션은 지금 끼워
넣기와 같다 · `stop` 은 멈춤 단추의 멈춤을 부른다 · 모르는 `when` 은 400.
"""
import json

import pytest

import dispatch
import sessguard
import sessionacts
import sessionchat
import sessionchat_data as sd
import tracker
import work


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


@pytest.fixture(autouse=True)
def _fresh_after_memory(monkeypatch):
    """`run_after` 의 「방금 넘긴 세션」 기억은 프로세스 전역이다 — 시험마다 비운다(같은 sid 를 쓴다)."""
    monkeypatch.setattr(sessionchat, "_AFTER_LAST", {}, raising=False)


class _Env:
    def __init__(self, tmp_path, status="busy"):
        self.status = status
        self.sock = tmp_path / "s.sock"
        self.sock.write_text("")
        self.posts, self.stops = [], []

    def lookup(self, sid):
        return {"pid": 4242, "sock": str(self.sock), "status": self.status, "cwd": "/tmp", "name": "t"}

    def post(self, sock, text, **kw):
        self.posts.append((sock, text))

    def resume(self, sid, prompt, cwd):
        raise AssertionError("산 세션은 깨우지 않는다")

    def stop(self, conn, iid, sid, up):
        self.stops.append((iid, sid, up["status"]))
        return 200, {"ok": True, "id": 7}

    def registry(self, broken=None):
        return [{**sd.reg(status=self.status), "sock": str(self.sock)}]


def _send(env, conn, iid, when, text="끝나면 이것도", **kw):
    form = {"sid": [sd.SID], "text": [text]}
    if when is not None:
        form["when"] = [when]
    return sessionchat.send(conn, iid, form, [], agents=sd.live(), agents_err="", agents_all=lambda: ([], ""),
                            resume=env.resume, lookup=env.lookup, post=env.post, sock_exists=lambda p: True,
                            now=sd.NOW, stop=env.stop, **kw)


def _chat(conn, cid):
    return dict(conn.execute("SELECT * FROM issue_session_chat WHERE id=?", (cid,)).fetchone())


def _jobs(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM work WHERE kind='chat_after' ORDER BY id")]


def _last_log(conn, iid):
    return conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id DESC LIMIT 1", (iid,)).fetchone()[0]


def _run(env, payload, **kw):
    return sessionchat.run_after(payload, registry=env.registry, post=env.post, **kw)


def test_after_on_busy_session_holds_the_row_and_queues_one_job(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    code, obj = _send(env, conn, iid, "after")
    assert (code, obj["ok"], obj["state"], obj["mode"]) == (200, True, "after", "socket")
    assert obj["mid"].startswith("c") and obj["chat_id"] and "stop_note" not in obj and "unstopped" not in obj
    assert env.posts == [] and env.stops == []
    row = _chat(conn, obj["chat_id"])
    assert (row["state"], row["mode"], row["reason"], row["text"]) == ("after", "socket", "", "끝나면 이것도")
    (job,) = _jobs(conn)
    p = json.loads(job["payload"])
    assert (job["state"], job["issue_id"], job["executor_id"]) == ("queued", iid, work.LOCAL_EXECUTOR)
    assert job["not_before"]                                    # 대기 일 고리(`run_queued`)는 not_before 가 있는 일만 집는다
    assert (p["iid"], p["sid"], p["chat_id"], p["mid"]) == (iid, sd.SID, obj["chat_id"], obj["mid"])
    assert p["body"].startswith(f"[관제소 이슈 #{iid} 대화 {obj['mid']} ") and "끝나면 이것도" in p["body"]
    assert _last_log(conn, iid) == f"[대화] 세션 {sd.BG} ← 글 7자, 이미지 0장 ({obj['mid']}, 끝난 뒤 보내기)"


def test_job_posts_when_the_turn_ended(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "after")
    p = json.loads(_jobs(conn)[0]["payload"])
    env.status = "idle"
    released = []
    val, state, result = _run(env, p, release=lambda db, sid: released.append(sid))
    assert (state, result) == ("done", {"sent": True}) and val[0] is True
    assert env.posts == [(str(env.sock), p["body"])] and released == [sd.SID]
    assert _chat(conn, obj["chat_id"])["state"] == "sent"
    # 다시 돌아도(콘솔 재기동 뒤 다시 넣은 일) 한 번만 넘긴다
    assert _run(env, p)[1] == "done" and len(env.posts) == 1


def test_job_waits_while_busy_and_gives_up_after_the_deadline(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "after")
    p = json.loads(_jobs(conn)[0]["payload"])
    _val, state, result = _run(env, p)
    assert state == "held" and result["retry_sec"] == dispatch.IDLE_POLL_SEC
    assert env.posts == [] and _chat(conn, obj["chat_id"])["state"] == "after"
    _val, state, _r = _run(env, {**p, "give_up": "2000-01-01T00:00:00"})
    row = _chat(conn, obj["chat_id"])
    assert state == "done" and (row["state"], row["reason"]) == ("failed", sessionchat.AFTER_TIMEOUT)
    assert env.posts == []


def test_withdrawn_row_is_never_posted(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "after")
    p = json.loads(_jobs(conn)[0]["payload"])
    fields = {"sid": [sd.SID], "mid": [obj["mid"]]}
    got = sessionacts.act(conn, iid, "withdraw", fields, agents=sd.live(), agents_err="", agents_all=lambda: ([], ""),
                          registry=env.registry(), resume=env.resume, lookup=env.lookup, post=env.post,
                          tail=lambda path: [], now=sd.NOW)
    assert got == (200, {"ok": True, "state": "withdrawn"})
    env.status = "idle"
    assert _run(env, p)[1] == "done"
    assert env.posts == [] and _chat(conn, obj["chat_id"])["state"] == "withdrawn"


def test_withdraw_after_delivery_is_late(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "after")
    env.status = "idle"
    _run(env, json.loads(_jobs(conn)[0]["payload"]), release=lambda db, sid: False)
    fields = {"sid": [sd.SID], "mid": [obj["mid"]]}
    code, got = sessionacts.act(conn, iid, "withdraw", fields, agents=sd.live(), agents_err="",
                                agents_all=lambda: ([], ""), registry=env.registry(), resume=env.resume,
                                lookup=env.lookup, post=env.post, tail=lambda path: [], now=sd.NOW)
    assert code == 200 and got["late"] == "delivered"


def test_vanished_session_fails_the_row(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "after")
    p = json.loads(_jobs(conn)[0]["payload"])
    _val, state, _r = sessionchat.run_after(p, registry=lambda broken=None: [], post=env.post)
    row = _chat(conn, obj["chat_id"])
    assert state == "done" and (row["state"], row["reason"]) == ("failed", sessionchat.AFTER_GONE)
    assert env.posts == []


def test_socket_failure_marks_the_row_failed(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "after")
    env.status = "idle"

    def boom(sock, text, **kw):
        raise sessionchat.peersock.PeerError("ECONNREFUSED")
    _val, state, _r = sessionchat.run_after(json.loads(_jobs(conn)[0]["payload"]), registry=env.registry, post=boom,
                                            release=lambda db, sid: False)
    row = _chat(conn, obj["chat_id"])
    assert state == "failed" and row["state"] == "failed" and row["reason"].startswith(sessionchat.SOCKET_FAIL)


def test_stop_calls_the_stop_function_before_queueing(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    code, obj = _send(env, conn, iid, "stop", text="멈추고 이거")
    assert (code, obj["state"]) == (200, "after") and "stop_note" not in obj
    assert env.stops == [(iid, sd.SID, "busy")] and env.posts == []
    assert _chat(conn, obj["chat_id"])["reason"] == sessionchat.AFTER_STOPPED
    assert len(_jobs(conn)) == 1
    assert _last_log(conn, iid).endswith(f"({obj['mid']}, 멈추고 보내기)")


def test_stop_failure_keeps_the_row_and_says_why(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    env.stop = lambda conn, iid, sid, up: (200, {"ok": False, "nogate": True})
    code, obj = _send(env, conn, iid, "stop")
    assert (code, obj["state"], obj["stop_note"]) == (200, "after", sessionchat.STOP_NOTE["nogate"])
    assert _chat(conn, obj["chat_id"])["reason"] == "" and len(_jobs(conn)) == 1


def test_default_stop_is_the_stop_button(conn, tmp_path, monkeypatch):
    """주입하지 않으면 멈춤 단추와 같은 `sessionctl.stop` 이다 — 문이 없는 세션은 표식 없이 nogate."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    seen = []
    real = sessionchat.sessionctl.stop
    monkeypatch.setattr(sessionchat.sessionctl, "stop", lambda *a, **k: seen.append(k["reg_row"]["status"]) or real(*a, **k))
    form = {"sid": [sd.SID], "text": ["멈춰"], "when": ["stop"]}
    code, obj = sessionchat.send(conn, iid, form, [], agents=sd.live(), agents_err="", agents_all=lambda: ([], ""),
                                 resume=env.resume, lookup=env.lookup, post=env.post, sock_exists=lambda p: True,
                                 now=sd.NOW)
    assert seen == ["busy"] and (code, obj["state"]) == (200, "after")
    assert obj["stop_note"] == sessionchat.STOP_NOTE["nogate"]


@pytest.mark.parametrize("when", ["after", "stop"])
def test_idle_session_is_sent_now(conn, tmp_path, when):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path, status="idle")
    code, obj = _send(env, conn, iid, when)
    assert (code, obj["state"], obj["mode"]) == (200, "sent", "socket")
    assert len(env.posts) == 1 and env.stops == [] and _jobs(conn) == []
    assert _chat(conn, obj["chat_id"])["state"] == "sent"


def test_now_and_blank_keep_todays_path(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    for when in (None, "", "now"):
        code, obj = _send(env, conn, iid, when)
        assert (code, obj["state"]) == (200, "sent")
    assert len(env.posts) == 3 and _jobs(conn) == []


def test_unknown_when_is_400_and_writes_nothing(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    code, obj = _send(env, conn, iid, "later")
    assert code == 400 and "보내는 때" in obj["error"]
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0] == 0 and _jobs(conn) == []


def test_queue_loop_runs_the_job(conn, tmp_path, monkeypatch):
    """콘솔 대기 일 고리(`work.run_queued`)가 `chat_after` 처리기를 부른다 — 아직 일하면 같은 일을 다시 넣고, 끝나면 넘긴다."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "after")
    monkeypatch.setattr(sessguard, "registry_rows", env.registry)
    monkeypatch.setattr(dispatch, "post_chat", env.post)
    later = work._now(60)
    assert len(work.run_queued(conn, now=later)) == 1
    (job,) = _jobs(conn)
    assert job["state"] == "queued" and env.posts == []
    env.status = "idle"
    assert len(work.run_queued(conn, now=work._now(120))) == 1
    assert _jobs(conn)[0]["state"] == "done" and len(env.posts) == 1
    assert _chat(conn, obj["chat_id"])["state"] == "sent"


def test_after_row_draws_held_gloss_with_withdraw():
    lad = sessionchat.transcript.ladders([], [{"id": 1, "mid": "c00000001", "mode": "socket", "created": "2026-09-25T20:30:05",
                                               "state": "after", "reason": sessionchat.AFTER_STOPPED}],
                                         alive=True)["c00000001"]
    assert (lad["st"], lad["ctx"], lad["why"]) == ("sent", "after", sessionchat.AFTER_STOPPED)
    html = sessionchat._gloss(lad, None, "", False, mid="c00000001")
    assert "관제소가 들고 있다 — 이 턴이 끝나면 넘긴다 · 멈춤을 걸었다" in html
    assert 'data-act="withdraw" data-mid="c00000001"' in html
    plain = sessionchat._gloss({**lad, "why": ""}, None, "", False, mid="c00000001")
    assert "이 턴이 끝나면 넘긴다<button" in plain


# ── 머지 전 리뷰 반영(I4·I5·m1·m2) ──────────────────────────────────────────────

def _act(env, conn, iid, op, fields, **kw):
    return sessionacts.act(conn, iid, op, {"sid": [sd.SID], **fields}, agents=sd.live(), agents_err="",
                           agents_all=lambda: ([], ""), registry=env.registry(), resume=env.resume, lookup=env.lookup,
                           post=env.post, tail=lambda path: [], now=sd.NOW, **kw)


def test_kill_withdraws_after_rows_and_the_job_posts_nothing(conn, tmp_path):
    """리뷰 I4 — 끄기 확인 창이 「사라진다」고 센 끝난 뒤 보내기 글(`kill_data`)은 끄기가 실제로 거둔다(`withdrawn`, CAS)."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "after")
    p = json.loads(_jobs(conn)[0]["payload"])
    stopped = []
    code, got = _act(env, conn, iid, "kill", {}, stop_session=lambda bg: stopped.append(bg) or (True, "stopped"))
    assert code == 200 and got["ok"] and stopped
    ctl = tracker.session_ctls(conn, sd.SID)[-1]
    assert json.loads(ctl["detail"])["unread"] == [obj["mid"]]
    assert _chat(conn, obj["chat_id"])["state"] == "withdrawn"
    env.status = "idle"
    assert _run(env, p)[1] == "done" and env.posts == []


def test_kill_leaves_an_after_row_that_moved_on(conn, tmp_path):
    """거둠은 그 행이 아직 끄기가 읽은 상태일 때만이다 — 그 사이 넘어간(`sent`) 행은 그대로 둔다."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "after")
    held = tracker.session_chats(conn, iid, sd.SID)
    tracker.set_session_chat_state(conn, obj["chat_id"], "sent", only_from="after")     # 일이 먼저 넘겼다
    code, _got = sessionchat.sessionctl.kill(conn, iid, sd.SID, sd.BG, reg_row=sd.reg(status="busy"), rows=[],
                                             held=held, stop_session=lambda bg: (True, "stopped"))
    assert code == 200 and _chat(conn, obj["chat_id"])["state"] == "sent"


def test_unexpected_error_before_the_claim_keeps_holding(conn, tmp_path):
    """리뷰 I5 — `after → sent` 전의 뜻밖 예외는 행을 `after` 로 둔 채 `held`(다시 본다), 기한이 지났으면 행 `failed`."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "after")
    p = json.loads(_jobs(conn)[0]["payload"])

    def boom(broken=None):
        raise KeyError("sock")
    _val, state, result = sessionchat.run_after(p, registry=boom, post=env.post)
    assert state == "held" and result["retry_sec"] == dispatch.IDLE_POLL_SEC and "KeyError" in result["reason"]
    assert _chat(conn, obj["chat_id"])["state"] == "after" and env.posts == []
    _val, state, _r = sessionchat.run_after({**p, "give_up": "2000-01-01T00:00:00"}, registry=boom, post=env.post)
    row = _chat(conn, obj["chat_id"])
    assert state == "failed" and (row["state"], row["reason"]) == ("failed", sessionchat.AFTER_TIMEOUT)


def test_db_open_failure_is_held():
    def nodb():
        raise sessionchat.sqlite3.OperationalError("database is locked")
    _val, state, result = sessionchat.run_after({"sid": sd.SID, "chat_id": 1, "body": "x", "give_up": "9999"},
                                                connect=nodb)
    assert state == "held" and "database is locked" in result["reason"]


def test_unexpected_error_after_the_claim_fails_the_row_so_resend_works(conn, tmp_path):
    """리뷰 I5 — `after → sent` 뒤 넘기기의 뜻밖 예외(소켓 오류가 아닌 것)도 행 `failed` + 까닭 — 「넘기는 중」에 갇히지 않는다."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "after")
    env.status = "idle"

    def boom(sock, text, **kw):
        raise ValueError("이상한 응답")
    _val, state, result = sessionchat.run_after(json.loads(_jobs(conn)[0]["payload"]), registry=env.registry,
                                                post=boom, release=lambda db, sid: False)
    row = _chat(conn, obj["chat_id"])
    assert state == "failed" and row["state"] == "failed" and "ValueError: 이상한 응답" in row["reason"]
    assert result["error"] == row["reason"]
    code, got = _act(env, conn, iid, "resend", {"mid": [obj["mid"]]})
    assert code == 200 and got["state"] == "sent" and len(env.posts) == 1


def test_release_failure_does_not_block_delivery(conn, tmp_path, capsys):
    """리뷰 I5 — 멈춤 풀림(`sessionctl.release`)이 터져도 글은 넘긴다."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "stop")
    env.status = "idle"

    def boom(db, sid):
        raise OSError("표식 폴더를 못 지웠다")
    _val, state, _r = _run(env, json.loads(_jobs(conn)[0]["payload"]), release=boom)
    assert state == "done" and len(env.posts) == 1 and _chat(conn, obj["chat_id"])["state"] == "sent"
    assert "멈춤 풀림 실패" in capsys.readouterr().err


def test_broken_registry_file_is_unknown_not_gone(conn, tmp_path):
    """리뷰 m1 — 등록부에 그 sid 가 안 보여도 깨진 파일(쓰는 중)이 있으면 「꺼졌다」가 아니라 모름 → `held`(이슈 #1159)."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "after")
    p = json.loads(_jobs(conn)[0]["payload"])

    def half(broken=None):
        broken.append("abcd1234.json")
        return []
    _val, state, result = sessionchat.run_after(p, registry=half, post=env.post)
    assert state == "held" and result["retry_sec"] == dispatch.IDLE_POLL_SEC
    assert _chat(conn, obj["chat_id"])["state"] == "after"
    _val, state, _r = sessionchat.run_after(p, registry=lambda broken=None: [], post=env.post)
    assert state == "done" and _chat(conn, obj["chat_id"])["reason"] == sessionchat.AFTER_GONE


def test_default_registry_reports_broken_files(conn, tmp_path, monkeypatch):
    """기본 등록부(`sessguard.registry_rows`)가 실제로 `broken` 을 받는다 — 주입 없는 길도 m1 갈래를 탄다."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _code, obj = _send(env, conn, iid, "after")
    reg = tmp_path / "reg"
    reg.mkdir()
    (reg / "half.json").write_text('{"sessionId": ')
    monkeypatch.setattr(sessguard, "root", lambda: str(reg))
    _val, state, _r = sessionchat.run_after(json.loads(_jobs(conn)[0]["payload"]), post=env.post)
    assert state == "held" and _chat(conn, obj["chat_id"])["state"] == "after"


def test_two_after_rows_of_one_session_are_not_posted_back_to_back(conn, tmp_path):
    """리뷰 m2 — 같은 세션의 끝난 뒤 보내기 둘째 글은 첫 글 바로 뒤에 넘기지 않는다(첫 글의 턴에 끼어든다) —
    `IDLE_POLL_SEC` 안이면 `held`, 그 뒤엔 등록부 `status` 로 다시 잰다."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _send(env, conn, iid, "after", text="첫 글")
    _send(env, conn, iid, "after", text="둘째 글")
    p1, p2 = (json.loads(j["payload"]) for j in _jobs(conn))
    env.status = "idle"
    t = [1000.0]

    def clock():
        return t[0]
    assert _run(env, p1, clock=clock, release=lambda db, sid: False)[1] == "done"
    _val, state, result = _run(env, p2, clock=clock, release=lambda db, sid: False)
    assert state == "held" and result["retry_sec"] == dispatch.IDLE_POLL_SEC and len(env.posts) == 1
    assert _chat(conn, p2["chat_id"])["state"] == "after"
    t[0] += dispatch.IDLE_POLL_SEC
    assert _run(env, p2, clock=clock, release=lambda db, sid: False)[1] == "done" and len(env.posts) == 2


def test_queue_pass_with_two_rows_of_one_session_posts_one(conn, tmp_path, monkeypatch):
    """m2 를 대기 일 고리(`work.run_queued`) 한 번으로 — 둘 다 집혀도 넘어가는 것은 하나다."""
    iid = sd.issue_with_session(conn)
    env = _Env(tmp_path)
    _send(env, conn, iid, "after", text="첫 글")
    _send(env, conn, iid, "after", text="둘째 글")
    env.status = "idle"
    monkeypatch.setattr(sessguard, "registry_rows", env.registry)
    monkeypatch.setattr(dispatch, "post_chat", env.post)
    monkeypatch.setattr(sessionchat.sessionctl, "release", lambda db, sid: False)
    assert len(work.run_queued(conn, now=work._now(60))) == 2
    assert len(env.posts) == 1 and [j["state"] for j in _jobs(conn)] == ["done", "queued"]


def test_enqueue_after_rebuilds_body_from_the_row(conn):
    """`enqueue_after`(이슈 #20111 판 3) — 본문을 안 주면 글 행으로 다시 짓는다. 임시 조수 폴백이 이 한 길로 조수 차례에 넣는다."""
    iid = sd.issue_with_session(conn)
    cid = tracker.add_session_chat(conn, iid, sd.SID, "c0000000a", "socket", "들고 있는 글", [], state="after")
    sessionchat.enqueue_after(conn, _chat(conn, cid))
    (job,) = _jobs(conn)
    p = json.loads(job["payload"])
    assert (p["iid"], p["sid"], p["chat_id"], p["mid"]) == (iid, sd.SID, cid, "c0000000a")
    assert p["body"].startswith(f"[관제소 이슈 #{iid} 대화 c0000000a ") and "들고 있는 글" in p["body"] and p["give_up"]
