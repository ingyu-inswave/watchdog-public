"""예약 발송·임시저장(이슈 #20289 판 1) — `chatsched` 의 행 만들기·조작·때가 된 일·받는 세션 고르기·한도 판정."""
import json
import sqlite3
import time

import pytest

import acctroom
import chatsched
import issue_file
import peersock
import sessionacts
import sessionchat
import sessionchat_data as sd
import sessionwake
import tracker
import transcript_data as td
import work

DUE = "2026-09-25T21:30:00"          # sd.NOW(2026-09-25 20:30:05 KST)의 한 시간 뒤


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


def _form(**kv):
    return {k: [v] for k, v in kv.items()}


def _keep(conn, iid, files=(), **kv):
    return chatsched.keep(conn, iid, _form(**kv), list(files), agents=sd.live(), agents_err="", now=sd.NOW)


def _row(conn, cid):
    return dict(conn.execute("SELECT * FROM issue_session_chat WHERE id=?", (cid,)).fetchone())


def _jobs(conn):
    return [dict(r, payload=json.loads(r["payload"]))
            for r in conn.execute("SELECT * FROM work WHERE kind='chat_sched' ORDER BY id")]


def _logs(conn, iid):
    return [r[0] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]


# ── 행 만들기(Task 4) ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,want", [
    ("2026-09-25T21:30", ("2026-09-25T21:30:00", None)),
    ("2026-09-25T21:30:00", ("2026-09-25T21:30:00", None)),
    ("2026-09-25T20:34:30", ("2026-09-25T20:34:30", None)),          # 5분 뒤에서 60초 안쪽 — 오는 길에 늦은 프리셋
    ("2026-09-25T20:33:00", (None, chatsched.DUE_EARLY)),
    ("2026-10-02T20:31:00", (None, chatsched.DUE_LATE)),
    ("내일 아침", (None, chatsched.BAD_DUE)),
    ("", (None, chatsched.BAD_DUE)),
])
def test_due_of_range_is_five_minutes_to_seven_days(raw, want):
    assert chatsched.due_of(raw, sd.NOW) == want


def test_keep_is_an_issue_row_without_a_job_or_a_log(conn):
    iid = sd.issue_with_session(conn)
    code, obj = _keep(conn, iid, when="kept", text="언제 보낼지 모르는 글")
    assert (code, obj["state"], obj["due"], obj["reason"]) == (200, "kept", "", "")
    r = _row(conn, obj["chat_id"])
    assert (r["state"], r["sid"], r["mode"], r["due"], r["via"], r["text"]) == ("kept", "", "socket", "", "", "언제 보낼지 모르는 글")
    assert _jobs(conn) == [] and _logs(conn, iid) == []


def test_sched_row_queues_one_job_at_its_due(conn):
    iid = sd.issue_with_session(conn)
    code, obj = _keep(conn, iid, when="sched", text="09시에", due="2026-09-25T21:30", sid=sd.SID)
    assert (code, obj["state"], obj["due"]) == (200, "sched", DUE)
    assert (_row(conn, obj["chat_id"])["state"], _row(conn, obj["chat_id"])["sid"]) == ("sched", sd.SID)
    (job,) = _jobs(conn)
    assert (job["not_before"], job["issue_id"], job["executor_id"]) == (DUE, iid, work.LOCAL_EXECUTOR)
    assert job["payload"] == {"iid": iid, "chat_id": obj["chat_id"], "due": DUE, "try": 1}


def test_room_preset_is_sched_limit_due_now(conn):
    iid = sd.issue_with_session(conn)
    code, obj = _keep(conn, iid, when="sched", text="여유 생기면", due=chatsched.ROOM)
    now = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(sd.NOW))
    assert (code, obj["state"], obj["reason"], obj["due"]) == (200, "sched", chatsched.LIMIT, now)
    assert _jobs(conn)[0]["not_before"] == now


def test_keep_saves_uploads_and_form_fids(conn):
    iid = sd.issue_with_session(conn)
    fid = issue_file.save(conn, iid, "a.png", sd.PNG)
    code, obj = _keep(conn, iid, [{"name": "img", "filename": "b.png", "data": sd.PNG}], when="kept", text="둘",
                      fids=str(fid))
    assert code == 200
    new = max(f["id"] for f in tracker.files_for(conn, iid))
    assert _row(conn, obj["chat_id"])["fids"] == f"{fid},{new}"


@pytest.mark.parametrize("kv,frag", [
    ({"when": "kept"}, "보낼 글도 파일도 없다"),
    ({"when": "sched", "text": "x", "due": "2026-09-25T20:31"}, "5분 뒤"),
    ({"when": "kept", "text": "x", "sid": sd.SID2}, "이 이슈의 세션이 아니다"),
    ({"when": "kept", "text": "x", "fids": "9999"}, "이 이슈의 첨부가 아닌"),
])
def test_keep_refuses_bad_input_without_a_row(conn, kv, frag):
    iid = sd.issue_with_session(conn)
    code, obj = _keep(conn, iid, **kv)
    assert code == 400 and frag in obj["error"]
    assert tracker.pre_count(conn, iid) == 0


def test_fifty_pre_rows_per_issue(conn):
    iid = sd.issue_with_session(conn)
    for n in range(chatsched.CAP):
        tracker.add_session_chat(conn, iid, "", f"c{n:08x}", "socket", str(n), [], state="kept")
    code, obj = _keep(conn, iid, when="kept", text="쉰한째")
    assert (code, obj["error"]) == (400, chatsched.CAP_FULL)
    assert tracker.pre_count(conn, iid) == chatsched.CAP
    other = sd.issue_with_session(conn)
    assert _keep(conn, other, when="kept", text="다른 이슈는 따로 센다")[0] == 200


def test_send_route_hands_kept_and_sched_to_chatsched(conn):
    iid = sd.issue_with_session(conn)
    code, obj = sessionchat.send(conn, iid, _form(when="kept", text="둔다"), [], agents=sd.live(), agents_err="",
                                 agents_all=lambda: ([], ""), resume=None, now=sd.NOW)
    assert (code, obj["state"]) == (200, "kept")
    assert sessionchat.WHEN_TAG["sched"] == "예약 발송" and {"kept", "sched"} <= set(sessionchat.WHEN)


# ── 조작(Task 5) ─────────────────────────────────────────────────────────────

def _act(conn, iid, op, **kv):
    return chatsched.act(conn, iid, op, _form(**kv), agents=sd.live(), agents_err="", agents_all=lambda: ([], ""),
                         registry=[], resume=None, now=sd.NOW)


def test_when_moves_between_kept_and_sched(conn):
    iid = sd.issue_with_session(conn)
    cid = _keep(conn, iid, when="kept", text="둔 글")[1]["chat_id"]
    code, obj = _act(conn, iid, "keep/when", id=str(cid), due="2026-09-25T21:30")
    assert (code, obj["state"], obj["due"]) == (200, "sched", DUE)
    assert [j["payload"]["due"] for j in _jobs(conn)] == [DUE]
    code, obj = _act(conn, iid, "keep/when", id=str(cid), due="")
    assert (code, obj["state"], _row(conn, cid)["due"]) == (200, "kept", "")
    code, obj = _act(conn, iid, "keep/when", id=str(cid), due=chatsched.ROOM)
    assert (code, obj["state"], obj["reason"]) == (200, "sched", chatsched.LIMIT)


def test_when_refuses_sent_rows_and_bad_input(conn):
    iid = sd.issue_with_session(conn)
    sent = tracker.add_session_chat(conn, iid, sd.SID, "c000000f1", "socket", "간 글", [])
    assert _act(conn, iid, "keep/when", id=str(sent), due="")[0] == 409
    assert _act(conn, iid, "keep/when", id="999999", due="")[1].get("gone") is True
    assert _act(conn, iid, "keep/when", id="x", due="")[0] == 400
    cid = _keep(conn, iid, when="kept", text="둔 글")[1]["chat_id"]
    assert _act(conn, iid + 1, "keep/when", id=str(cid), due="")[1].get("gone") is True     # 남의 이슈 행 번호
    assert _act(conn, iid, "keep/when", id=str(cid), due="2026-09-25T20:31")[0] == 400


def test_delete_drops_files_no_other_row_uses(conn):
    iid = sd.issue_with_session(conn)
    shared = issue_file.save(conn, iid, "같이.png", sd.PNG)
    own = issue_file.save(conn, iid, "혼자.png", sd.PNG)
    tracker.add_session_chat(conn, iid, sd.SID, "c000000f2", "socket", "간 글", [shared])
    cid = _keep(conn, iid, when="kept", text="둔 글", fids=f"{shared},{own}")[1]["chat_id"]
    code, obj = _act(conn, iid, "keep/delete", id=str(cid))
    assert (code, obj["deleted"]) == (200, cid)
    assert tracker.session_chat_row(conn, iid, cid) is None
    assert {f["id"] for f in tracker.files_for(conn, iid)} == {shared}


def test_take_returns_text_and_files_and_keeps_the_files(conn):
    iid = sd.issue_with_session(conn)
    fid = issue_file.save(conn, iid, "a.png", sd.PNG)
    cid = _keep(conn, iid, when="sched", text="고칠 글", due="2026-09-25T21:30", sid=sd.SID, fids=str(fid))[1]["chat_id"]
    code, obj = _act(conn, iid, "keep/take", id=str(cid))
    assert (code, obj["text"], obj["sid"]) == (200, "고칠 글", sd.SID)
    assert obj["files"] == [{"id": fid, "name": "a.png", "img": True}]
    assert tracker.session_chat_row(conn, iid, cid) is None and len(tracker.files_for(conn, iid)) == 1


def test_failed_scheduled_row_can_be_deleted_or_taken(conn):
    iid = sd.issue_with_session(conn)
    cid = tracker.add_session_chat(conn, iid, "", "c000000f3", "socket", "못 간 예약", [], state="failed", via="sched")
    assert _act(conn, iid, "keep/take", id=str(cid))[1]["text"] == "못 간 예약"
    plain = tracker.add_session_chat(conn, iid, sd.SID, "c000000f4", "socket", "못 간 글", [], state="failed")
    assert _act(conn, iid, "keep/delete", id=str(plain))[0] == 409


def test_sessionacts_hands_keep_ops_over_without_a_session(conn):
    iid = sd.issue_with_session(conn)
    cid = _keep(conn, iid, when="kept", text="둔 글")[1]["chat_id"]
    code, obj = sessionacts.act(conn, iid, "keep/when", _form(id=str(cid), due=""), agents=sd.live(), agents_err="",
                                agents_all=lambda: ([], ""), registry=[], resume=None)
    assert (code, obj["state"]) == (200, "kept")


def test_console_route_reaches_keep_ops():
    import console                 # 늦은 import — 콘솔은 무겁다
    assert console.sessionchat_op("/issues/7/sessionchat/keep/when") == (7, "keep/when")


# ── 받는 세션 고르기·한도 판정(Task 6) ────────────────────────────────────────

def _two(conn):
    """세션 둘(SID 먼저, SID2 나중)이 붙은 이슈 → 이슈 번호."""
    iid = sd.issue_with_session(conn)
    tracker.add_session(conn, iid, f"i{iid}x2", claude_sid=sd.SID2, bg_id="bbbb2222")
    return iid


def test_pick_live_session_first(conn, tmp_path, monkeypatch):
    iid = _two(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.user("시작")], sid=sd.SID)
    assert chatsched.pick_sid(conn, iid, "", agents={}, registry=[sd.reg(sid=sd.SID)]) == (sd.SID, "")


def test_pick_dead_wish_falls_to_the_live_one(conn, tmp_path, monkeypatch):
    iid = _two(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.user("시작")], sid=sd.SID2)     # 기록이 없으면 그 실은 보관 지남(`expired`)이다
    reg2 = sd.reg(sid=sd.SID2, bg="bbbb2222")
    assert chatsched.pick_sid(conn, iid, sd.SID, agents={}, registry=[reg2]) == (sd.SID2, "")
    both = [sd.reg(sid=sd.SID), reg2]
    assert chatsched.pick_sid(conn, iid, sd.SID, agents={}, registry=both) == (sd.SID, "")     # 산 바람은 쓴다


def test_pick_with_nothing_alive_takes_the_latest_round(conn, tmp_path, monkeypatch):
    iid = _two(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.user("시작")], sid=sd.SID2)
    assert chatsched.pick_sid(conn, iid, "", agents={}, registry=[]) == (sd.SID2, "")


def test_pick_refuses_no_session_and_an_expired_round(conn, tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "empty"))
    bare = tracker.create(conn, "세션 없는 이슈", size="S")
    assert chatsched.pick_sid(conn, bare, "", agents={}, registry=[]) == ("", chatsched.NO_SESSION)
    iid = sd.issue_with_session(conn)
    conn.execute("UPDATE issue_session SET created='2026-01-01T00:00:00'")       # 갓 뜬 세션은 기록이 아직 없어도 보관 지난 것이 아니다(이슈 #20544)
    assert chatsched.pick_sid(conn, iid, "", agents={}, registry=[]) == ("", chatsched.GONE_SESSION)


def _limit_rows():
    r = td.answer("You've hit your weekly limit · resets Oct 5, 2pm (Asia/Seoul)")
    r["isApiErrorMessage"] = True
    return [td.user("시작"), r]


def _room(pct, now):
    acctroom.publish([{"name": "a1", "weekly_pct": pct, "resets_at": None, "active": True}], now=now)


def test_limit_held_needs_a_limit_line_known_usage_and_no_room(conn, tmp_path, monkeypatch):
    now = time.time()
    sd.rows_file(tmp_path, monkeypatch, _limit_rows())
    assert chatsched.limit_held(conn, sd.SID, now) is False          # 사용량 스냅숏이 없다 — 막지 않는다(사람을 가두지 않는다)
    _room(99, now)
    assert chatsched.limit_held(conn, sd.SID, now) is True
    _room(10, now)
    assert chatsched.limit_held(conn, sd.SID, now) is False
    _room(99, now)
    sd.rows_file(tmp_path, monkeypatch, [td.user("시작"), td.answer("했다")])
    assert chatsched.limit_held(conn, sd.SID, now) is False          # 마지막 줄이 한도 글이 아니다
    assert chatsched.limit_held(conn, "", now) is False


def test_limit_held_with_a_zero_threshold_does_not_hold(conn, tmp_path, monkeypatch):
    now = time.time()
    sd.rows_file(tmp_path, monkeypatch, _limit_rows())
    _room(99, now)
    tracker.setting_set(conn, "launch.acct_floor", "0")      # `tests/test_limitwake.py:34-36` 의 `setting` 도우미와 같은 길
    assert chatsched.limit_held(conn, sd.SID, now) is False


def test_closed_means_done_or_archived():
    assert chatsched.closed(None) and chatsched.closed({"state": "done", "archived_until": None})
    assert chatsched.closed({"state": "open", "archived_until": "2999-01-01"})
    assert not chatsched.closed({"state": "open", "archived_until": tracker.today_str()})     # 그날은 이미 돌아왔다


# ── 때가 된 일(Task 7) ───────────────────────────────────────────────────────

class _Env:
    """가짜 등록부·소켓·이어 띄우기 — `Deps` 하나로 넘긴다. `live` 면 SID 가 등록부에 산다."""

    def __init__(self, tmp_path, *, live=True, status="idle", fail=0):
        self.tmp, self.live, self.status, self.fail = tmp_path, live, status, fail
        self.posts, self.resumes, self.spawned = [], [], []
        self.sock = str(tmp_path / "s.sock")        # 진짜 파일 — `keep/send` 는 `os.path.exists` 로 소켓 파일을 본다
        (tmp_path / "s.sock").write_text("")

    def lookup(self, sid):
        return ({"pid": 4242, "sock": self.sock, "status": self.status, "cwd": "/tmp", "name": "t"}
                if self.live else None)

    def post(self, sock, text, **kw):
        if self.fail:
            self.fail -= 1
            raise peersock.PeerError("연결 실패")
        self.posts.append((sock, text))

    def resume(self, sid, prompt, cwd):
        self.resumes.append((sid, prompt, cwd))
        return True, "woke"

    def deps(self, **over):
        kw = dict(agents=sd.live() if self.live else {}, agents_err="",
                  agents_all=lambda: ([{"id": sd.BG, "sid": sd.SID, "pid": "", "cwd": str(self.tmp)}], ""),
                  registry=[sd.reg(status=self.status)] if self.live else [], resume=self.resume, lookup=self.lookup,
                  post=self.post, sock_exists=lambda p: True, guard=None, on_woke=None, spawn=self.spawned.append)
        kw.update(over)
        return chatsched.Deps(**kw)


def _ready(conn, tmp_path, monkeypatch):
    """세션 하나 붙은 이슈 + 그 세션 기록(받는 세션 고르기가 「보관 지남」으로 잠그지 않게) → 이슈 번호."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.user("시작"), td.answer("했다")])
    return iid


def _sched(conn, iid, text="09시에 보낼 글", due="2026-09-25T21:30"):
    code, obj = _keep(conn, iid, when="sched", text=text, due=due)
    assert code == 200, obj
    return obj["chat_id"], _jobs(conn)[-1]["payload"]


AT = sd.NOW + 3600 + 5             # 예약 시각(21:30:00) 5초 뒤


def _run(env, payload, *, now=AT, limit=lambda c, s, n: False, notes=None, **over):
    sink = notes if notes is not None else []
    return chatsched.run_sched(payload, deps=env.deps(**over), limit=limit, now=now,
                               notify_fail=lambda iid, row, why: sink.append((iid, why)))


def test_due_job_sends_the_same_row_over_the_socket(conn, tmp_path, monkeypatch):
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    monkeypatch.setattr(tracker, "_now", lambda: "2026-09-25T21:30:05")
    env = _Env(tmp_path)
    _val, state, result = _run(env, p)
    assert (state, result["state"], result["sid"]) == ("done", "sent", sd.SID)
    r = _row(conn, cid)
    assert (r["state"], r["mode"], r["sid"], r["via"], r["due"]) == ("sent", "socket", sd.SID, "sched", DUE)
    assert (r["created"], r["updated"]) == ("2026-09-25T21:30:05", "2026-09-25T21:30:05")
    (sock, body), = env.posts
    assert sock == env.sock and f"대화 {r['mid']}" in body and "09시에 보낼 글" in body
    assert _logs(conn, iid)[-1] == f"[대화] 세션 {sd.BG} ← 글 9자, 이미지 0장 ({r['mid']}, 예약 발송)"
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0] == 1


def test_busy_session_gets_it_now(conn, tmp_path, monkeypatch):
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    env = _Env(tmp_path, status="busy")
    assert _run(env, p)[1] == "done" and len(env.posts) == 1 and _row(conn, cid)["state"] == "sent"


def test_stopped_session_resumes_onto_the_same_row_and_its_failure_lands_there(conn, tmp_path, monkeypatch):
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    env, notes = _Env(tmp_path, live=False), []
    _val, state, result = _run(env, p, notes=notes)
    assert (state, result["state"]) == ("done", "waking")
    assert (_row(conn, cid)["state"], _row(conn, cid)["mode"]) == ("waking", "resume")
    job = sessionwake._jobs[sd.SID]["job"]
    assert job["chat_id"] == cid and len(env.spawned) == 1
    sessionwake.run(job, resume=lambda *a: (False, "boom"), registry=lambda: [], size_of=lambda p: 0,
                    job_state=lambda i: None, read_rows=lambda p: [], lookup=env.lookup, post=env.post,
                    connect=tracker.connect)
    r = _row(conn, cid)
    assert (r["state"], r["reason"]) == ("failed", "이어 띄우기 실패 — boom")
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0] == 1
    assert notes == [(iid, "이어 띄우기 실패 — boom")]           # I2 — 이어 띄우기 실패도 알림 한 통


@pytest.mark.parametrize("change", ["UPDATE issue SET state='done' WHERE id=?",
                                    "UPDATE issue SET archived_until='2999-01-01' WHERE id=?"])
def test_closed_or_archived_issue_fails_and_notifies(conn, tmp_path, monkeypatch, change):
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    conn.execute(change, (iid,))
    conn.commit()
    env, notes = _Env(tmp_path), []
    assert _run(env, p, notes=notes)[1] == "done"
    r = _row(conn, cid)
    assert (r["state"], r["reason"], r["via"]) == ("failed", chatsched.CLOSED, "sched")
    assert notes == [(iid, chatsched.CLOSED)] and env.posts == []


def test_limit_holds_every_ten_minutes_then_sends(conn, tmp_path, monkeypatch):
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    env = _Env(tmp_path)
    _val, state, result = _run(env, p, limit=lambda c, s, n: True)
    assert (state, result["retry_sec"]) == ("held", chatsched.LIMIT_RETRY_SEC)
    assert (_row(conn, cid)["state"], _row(conn, cid)["reason"]) == ("sched", chatsched.LIMIT) and env.posts == []
    assert _run(env, p, now=AT + 600)[1] == "done"
    assert (_row(conn, cid)["state"], _row(conn, cid)["reason"]) == ("sent", "") and len(env.posts) == 1


def test_socket_fails_twice_then_failed(conn, tmp_path, monkeypatch):
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    env, notes = _Env(tmp_path, fail=2), []
    _val, state, result = _run(env, p, notes=notes)
    assert (state, result.get("retry")) == ("done", True)
    assert _row(conn, cid)["state"] == "sched" and notes == []
    again = _jobs(conn)[-1]
    assert again["payload"] == {**p, "try": 2}
    assert again["not_before"] == time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(AT + chatsched.RETRY_SEC))
    assert _run(env, again["payload"], now=AT + 60, notes=notes)[1] == "done"
    r = _row(conn, cid)
    assert r["state"] == "failed" and r["reason"].startswith("세션 소켓에 못 붙었다")
    assert len(notes) == 1 and env.posts == []


def test_two_jobs_send_once(conn, tmp_path, monkeypatch):
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    chatsched.enqueue(conn, iid, cid, DUE, not_before=DUE)        # 같은 행의 일이 둘
    env = _Env(tmp_path)
    assert _run(env, p)[1] == "done"
    _val, state, result = _run(env, _jobs(conn)[-1]["payload"])
    assert state == "done" and "보낼 예약 글이 아니다" in result["reason"] and len(env.posts) == 1


def test_moved_due_leaves_the_old_job_idle(conn, tmp_path, monkeypatch):
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    assert _act(conn, iid, "keep/when", id=str(cid), due="2026-09-25T22:30")[0] == 200
    env = _Env(tmp_path)
    _val, state, result = _run(env, p)
    assert state == "done" and "예약 시각이 바뀌었다" in result["reason"]
    assert env.posts == [] and _row(conn, cid)["state"] == "sched"


def test_too_late_fails_unless_held_for_limit(conn, tmp_path, monkeypatch):
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    env = _Env(tmp_path)
    late = AT + chatsched.LATE_MAX_SEC
    assert _run(env, p, now=late)[1] == "done" and _row(conn, cid)["reason"] == chatsched.LATE
    cid2, p2 = _sched(conn, iid, text="한도로 미룬 글")
    tracker.set_session_chat_pre(conn, cid2, iid, state="sched", due=DUE, reason="limit", only_from="sched", only_due=DUE)
    assert _run(env, p2, now=late)[1] == "done" and _row(conn, cid2)["state"] == "sent"


def test_no_session_fails(conn, tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "empty"))
    iid = tracker.create(conn, "세션 없는 이슈", size="S")
    cid, p = _sched(conn, iid)
    notes = []
    assert _run(_Env(tmp_path), p, notes=notes)[1] == "done"
    assert _row(conn, cid)["reason"] == chatsched.NO_SESSION and notes == [(iid, chatsched.NO_SESSION)]


def test_handler_and_notify_kind_are_registered():
    import notifications
    import notify
    assert chatsched.KIND in work._HANDLERS
    assert "sched_fail" in notify.KINDS and "sched_fail" not in notify.NOTICE_KINDS
    assert notifications.KIND_LABEL["sched_fail"] == "글 보내기 실패"      # 들고 있던 글(이슈 #20705)도 이 종류다


# ── 지금 보내기·한도 중 짧게 누름(Task 8) ────────────────────────────────────

def _fire(conn, iid, env, cid, limit=lambda c, s, n: False):
    d = env.deps()
    return chatsched.act(conn, iid, "keep/send", _form(id=str(cid)), agents=d.agents, agents_err="",
                         agents_all=d.agents_all, registry=d.registry, resume=env.resume, lookup=env.lookup,
                         post=env.post, now=sd.NOW, limit=limit)


def test_send_now_from_a_kept_bubble_is_a_plain_send(conn, tmp_path, monkeypatch):
    iid = _ready(conn, tmp_path, monkeypatch)
    cid = _keep(conn, iid, when="kept", text="지금 보낼 글")[1]["chat_id"]
    env = _Env(tmp_path)
    code, obj = _fire(conn, iid, env, cid)
    assert (code, obj["state"], obj["chat_id"]) == (200, "sent", cid)
    r = _row(conn, cid)
    assert (r["state"], r["via"], r["sid"]) == ("sent", "", sd.SID)
    assert _logs(conn, iid)[-1].endswith(f"({r['mid']}, socket)") and len(env.posts) == 1


def test_send_now_during_limit_holds_the_row(conn, tmp_path, monkeypatch):
    iid = _ready(conn, tmp_path, monkeypatch)
    cid = _keep(conn, iid, when="kept", text="한도 중")[1]["chat_id"]
    env = _Env(tmp_path)
    code, obj = _fire(conn, iid, env, cid, limit=lambda c, s, n: True)
    assert (code, obj["state"], obj["reason"]) == (200, "sched", chatsched.LIMIT)
    assert env.posts == [] and _jobs(conn)[-1]["payload"]["chat_id"] == cid


def test_send_now_on_a_closed_issue_is_409_and_keeps_the_row(conn, tmp_path, monkeypatch):
    iid = _ready(conn, tmp_path, monkeypatch)
    cid = _keep(conn, iid, when="kept", text="닫힌 이슈")[1]["chat_id"]
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    assert _fire(conn, iid, _Env(tmp_path), cid)[0] == 409 and _row(conn, cid)["state"] == "kept"


def _press(conn, iid, env, *, hold, limit):
    return sessionchat.send(conn, iid, _form(sid=sd.SID, text="짧게 누름"), [], agents=sd.live(), agents_err="",
                            agents_all=lambda: ([], ""), resume=env.resume, lookup=env.lookup, post=env.post,
                            sock_exists=lambda p: True, now=sd.NOW, hold_on_limit=hold, limit=limit)


def test_short_press_during_limit_is_held_when_asked(conn, tmp_path, monkeypatch):
    iid = _ready(conn, tmp_path, monkeypatch)
    env = _Env(tmp_path)
    code, obj = _press(conn, iid, env, hold=True, limit=lambda c, s, n: True)
    now = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(sd.NOW))
    assert (code, obj["state"], obj["reason"], obj["due"]) == (200, "sched", chatsched.LIMIT, now)
    assert env.posts == [] and _row(conn, obj["chat_id"])["sid"] == sd.SID
    (job,) = _jobs(conn)
    assert job["not_before"] == time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(sd.NOW + chatsched.LIMIT_RETRY_SEC))


def test_short_press_without_the_switch_sends_as_before(conn, tmp_path, monkeypatch):
    iid = _ready(conn, tmp_path, monkeypatch)
    env = _Env(tmp_path)
    code, obj = _press(conn, iid, env, hold=False, limit=lambda c, s, n: True)
    assert (code, obj["state"]) == (200, "sent") and len(env.posts) == 1 and _jobs(conn) == []


# ── 리뷰 고침(I1~I3, M1~M3) ──────────────────────────────────────────────────

def test_second_due_row_to_a_waking_session_is_held_not_failed(conn, tmp_path, monkeypatch):
    """I1 — 같은 때 둘째 예약 글은 깨우는 중인 세션의 일 줄에 선다(`held`) — 실패도 시도 셈도 없다."""
    iid = _ready(conn, tmp_path, monkeypatch)
    cid1, p1 = _sched(conn, iid, text="첫째")
    cid2, p2 = _sched(conn, iid, text="둘째")
    env, notes = _Env(tmp_path, live=False), []
    assert _run(env, p1, notes=notes)[2]["state"] == "waking"
    _val, state, result = _run(env, p2, notes=notes)
    assert (state, result["state"]) == ("done", "held")
    r = _row(conn, cid2)
    assert (r["state"], r["via"], r["sid"]) == ("held", "sched", sd.SID)
    assert [c for c, _b in sessionwake._jobs[sd.SID]["held"]] == [cid2]
    assert notes == [] and len(_jobs(conn)) == 2 and env.resumes == []
    assert _logs(conn, iid)[-1].endswith(f"({r['mid']}, 예약 발송)")


def test_relay_wait_requeues_without_counting_or_failing(conn, tmp_path, monkeypatch):
    """I1 — 인계 중(다음 회차 소켓 없음)이면 기다린다 — 행은 `sched` 그대로, 알림 없음, 시도 셈 없음(같은 일 `held`)."""
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    monkeypatch.setattr(sessionchat, "_relay_target", lambda *a, **k: ("x", {}))
    env, notes = _Env(tmp_path, live=False), []
    for payload in (p, {**p, "try": 2}):
        _val, state, result = _run(env, payload, notes=notes)
        assert (state, result["retry_sec"]) == ("held", chatsched.RETRY_SEC)
    assert _row(conn, cid)["state"] == "sched" and notes == [] and len(_jobs(conn)) == 1


def test_resume_start_failure_fails_the_row_and_alerts_once(conn, tmp_path, monkeypatch):
    """I2 — 「예약 발송」 로그를 쓴 뒤 깨우기 일을 못 띄우면 행 `failed` + 알림 한 통."""
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    env, notes = _Env(tmp_path, live=False), []

    def boom(fn):
        raise RuntimeError("스레드 없음")
    with pytest.raises(RuntimeError):
        _run(env, p, notes=notes, spawn=boom)
    r = _row(conn, cid)
    assert (r["state"], r["reason"], r["via"]) == ("failed", sessionchat.WAKE_START_FAIL, "sched")
    assert notes == [(iid, sessionchat.WAKE_START_FAIL)]
    assert sd.SID not in sessionchat._waking


def test_scheduled_send_keeps_a_human_stop(conn, tmp_path, monkeypatch):
    """I3 — 예약대로 보낸 글은 사람이 건 멈춤을 풀지 않는다. 사람의 「지금 보내기」는 지금처럼 푼다."""
    import sessionctl
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    sessionctl.put_marker(sd.SID, 7, "p1", 10)
    env = _Env(tmp_path)
    _val, state, result = _run(env, p)
    assert (state, result["state"]) == ("done", "sent") and len(env.posts) == 1
    assert sessionctl.marker(sd.SID) is not None
    kept = _keep(conn, iid, when="kept", text="사람이 지금")[1]["chat_id"]
    code, obj = _fire(conn, iid, env, kept)
    assert (code, obj.get("unstopped")) == (200, True) and sessionctl.marker(sd.SID) is None


def test_retry_enqueue_failure_fails_the_row_with_an_alert(conn, tmp_path, monkeypatch):
    """M1 — 1분 뒤 다시 볼 일을 못 넣으면 행을 `sched` 로 버려 두지 않고 `failed` + 알림."""
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)

    def refuse(*a, **k):
        raise work.Refused("꽉 찼다")
    monkeypatch.setattr(chatsched, "enqueue", refuse)
    env, notes = _Env(tmp_path, fail=1), []
    _val, state, result = _run(env, p, notes=notes)
    assert state == "done" and result.get("failed") is True
    r = _row(conn, cid)
    assert r["state"] == "failed" and chatsched.ENQUEUE_FAIL in r["reason"] and len(notes) == 1


def test_send_now_limit_enqueue_failure_rolls_the_row_back(conn, tmp_path, monkeypatch):
    """M1 — 「지금 보내기」가 한도로 미루다 일을 못 넣으면 행을 처음 상태로 되돌리고 500."""
    iid = _ready(conn, tmp_path, monkeypatch)
    cid = _keep(conn, iid, when="kept", text="한도 중")[1]["chat_id"]

    def refuse(*a, **k):
        raise sqlite3.OperationalError("잠김")
    monkeypatch.setattr(chatsched, "enqueue", refuse)
    code, obj = _fire(conn, iid, _Env(tmp_path), cid, limit=lambda c, s, n: True)
    assert code == 500 and chatsched.ENQUEUE_FAIL in obj["error"]
    r = _row(conn, cid)
    assert (r["state"], r["due"], r["reason"]) == ("kept", "", "")


def test_socket_retry_rollback_restores_the_wish_and_fields(conn, tmp_path, monkeypatch):
    """M2 — 첫 소켓 실패의 되돌리기는 상태·사유뿐 아니라 sid(사람 바람, 빈 값)·mode·via·created 도 처음으로."""
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    before = _row(conn, cid)
    monkeypatch.setattr(tracker, "_now", lambda: "2026-09-25T21:30:05")
    _run(_Env(tmp_path, fail=1), p)
    r = _row(conn, cid)
    assert {k: r[k] for k in ("state", "reason", "sid", "mode", "via", "created", "due")} == \
        {k: before[k] for k in ("state", "reason", "sid", "mode", "via", "created", "due")}


def test_delete_never_drops_an_issue_attachment_the_row_only_reused(conn, tmp_path, monkeypatch):
    """M3 — 지운 행이 가리키던 첨부라도 그 행이 저장하지 않은 것(이슈 첨부 카드에 먼저 있던 것)은 거두지 않는다."""
    iid = sd.issue_with_session(conn)
    monkeypatch.setattr(tracker, "_now", lambda: "2026-09-25T20:00:00")
    page = issue_file.save(conn, iid, "카드.png", sd.PNG)            # 이슈 첨부 카드에 올린 파일
    monkeypatch.setattr(tracker, "_now", lambda: "2026-09-25T20:30:05")
    cid = _keep(conn, iid, [{"name": "img", "filename": "새.png", "data": sd.PNG}], when="kept", text="둔 글",
                fids=str(page))[1]["chat_id"]
    own = max(f["id"] for f in tracker.files_for(conn, iid))
    assert own != page
    assert _act(conn, iid, "keep/delete", id=str(cid))[0] == 200
    assert {f["id"] for f in tracker.files_for(conn, iid)} == {page}


def test_wake_job_gone_between_check_and_hold_falls_back_to_the_plain_path(conn, tmp_path, monkeypatch):
    """I1 — 깨우기 일이 확인과 줄 서기 사이에 내려가면 `held` 잡기를 되돌리고 보통 길(소켓)로 보낸다."""
    iid = _ready(conn, tmp_path, monkeypatch)
    cid, p = _sched(conn, iid)
    monkeypatch.setattr(sessionwake, "running", lambda sid: True)
    monkeypatch.setattr(sessionwake, "hold", lambda sid, cid, body, **kw: False)
    env = _Env(tmp_path)
    _val, state, result = _run(env, p)
    assert (state, result["state"]) == ("done", "sent") and len(env.posts) == 1
    assert (_row(conn, cid)["state"], _row(conn, cid)["via"]) == ("sent", "sched")
