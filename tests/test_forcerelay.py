"""새 세션으로 넘어가기(이슈 #20300) — 넘기기 일: 가드·끄기·끝내기·띄우기·잠금·넘기기(설계 3.1 의 3~8)."""
import inspect
import json
import signal

import pytest

import forcerelay
import issue_file
import issues
import secretary
import secretary_ledger
import sessguard
import sessionchat
import tracker
import work

SID_A = "aaaaaaaa-1111-4222-8333-944455556666"
SID_B = "bbbbbbbb-1111-4222-8333-944455556666"
SID_C = "cccccccc-1111-4222-8333-944455556666"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


class Env:
    """바깥 대역 — 등록부 행·가짜 시계·끄기·신호·띄우기·소켓을 한 곳에 둔다."""

    def __init__(self):
        self.rows, self.starts, self.t = [], {}, 0.0
        self.stops, self.kills, self.posts, self.launches, self.secs = [], [], [], [], []
        self.stop_removes, self.kill_removes = True, ()
        self.result = issues.LaunchResult("ok", bg="bbbbbbbb")
        self.registers = True
        self.tail_rows = []
        self.launch_exc = None
        self.sock_files, self.sock_late = set(), {}     # 소켓 파일 — 있는 것, {경로: 생기는 때}
        self.new_sock = True                             # 새 세션이 소켓 파일을 곧바로 만드나
        self.sec_pick = None                             # 조수 시작이 고를 이슈(기본은 열쇠로 `find_open`)

    def add(self, sid, *, pid, start="100", status="idle", sock="", sock_file=True):
        path = sock or f"/s/{sid[:8]}"
        self.rows.append({"sid": sid, "bg": sid[:8], "pid": pid, "proc_start": start, "status": status,
                          "sock": path, "cwd": ""})
        self.starts[pid] = start
        if sock_file:
            self.sock_files.add(path)

    def sock_exists(self, path):
        return path in self.sock_files or (path in self.sock_late and self.t >= self.sock_late[path])

    def drop(self, bg):
        for r in [r for r in self.rows if r["bg"] == bg]:
            self.rows.remove(r)
            self.starts.pop(r["pid"], None)

    def registry(self):
        return [dict(r) for r in self.rows]

    def stop(self, bg):
        self.stops.append(bg)
        if self.stop_removes is True or (self.stop_removes and bg in self.stop_removes):
            self.drop(bg)
        return True, "stopped"

    def kill(self, pid, sig):
        self.kills.append((pid, sig))
        if sig in self.kill_removes:
            self.drop(next(r["bg"] for r in self.rows if r["pid"] == pid))

    def read_start(self, pid):
        return self.starts.get(pid)

    def sleep(self, s):
        self.t += s

    def clock(self):
        return self.t

    def launch(self, conn, iid, row, opts, prompt):
        self.launches.append((iid, opts, prompt))
        if self.launch_exc:
            raise self.launch_exc
        if self.result.kind == "ok":
            tracker.add_session(conn, iid, "lbl", SID_B, "bbbbbbbb")
            if self.registers:
                self.add(SID_B, pid=22, start="200", sock_file=self.new_sock)
        return self.result

    def sec_start(self, conn, *, repo, guard, before):
        """`secretary.start` 처럼 열쇠로 이슈를 고른다 — 그 이슈에 세션을 세운다."""
        row = secretary.find_open(conn, repo)
        target = self.sec_pick or (row["id"] if row else None)
        self.secs.append({"repo": repo, "before": before, "issue": target, "verdict": guard(conn, target, repo)})
        tracker.add_session(conn, target, "lbl", SID_B, "bbbbbbbb")
        self.add(SID_B, pid=22, start="200")
        return {"issue": target, "launched": True, "bg": "bbbbbbbb"}

    def post(self, sock, body):
        self.posts.append((sock, body))

    def lookup(self, sid):
        r = next((r for r in self.rows if r["sid"] == sid), None)
        return {"sock": r["sock"]} if r else None

    def deps(self):
        return forcerelay.Deps(registry=self.registry, stop=self.stop, kill=self.kill, read_start=self.read_start,
                               sleep=self.sleep, clock=self.clock, launch=self.launch, sec_start=self.sec_start,
                               post=self.post, lookup=self.lookup, tail=lambda path: list(self.tail_rows),
                               path_for=lambda sid: f"/p/{sid}.jsonl", git=lambda cwd, args: "",
                               sock_exists=self.sock_exists)


@pytest.fixture
def env():
    return Env()


def _issue(conn, env, *, status="idle", tags=""):
    iid = tracker.create(conn, "판", size="M", tags=tags)
    tracker.add_session(conn, iid, "lbl", SID_A, "aaaaaaaa")
    env.add(SID_A, pid=11, status=status)
    return iid


def _post(iid, env, *, text="", files=(), confirm="idle", spawned=None, fids=None):
    fields = {"text": [text], "confirm_state": [confirm]}
    if fids is not None:
        fields["fids"] = [",".join(map(str, fids))]
    return forcerelay.handle_post(iid, fields, list(files), registry=env.registry,
                                  spawn=(spawned.append if spawned is not None else lambda rid: None))


def _chat(conn, cid):
    return dict(conn.execute("SELECT * FROM issue_session_chat WHERE id=?", (cid,)).fetchone())


def _logs(conn, iid):
    return [e["text"] for e in tracker.logs(conn, iid)]


def _row(conn, iid):
    return tracker.relay_row(conn, iid)


@pytest.fixture
def stages(monkeypatch):
    """relay_set 이 받은 상태의 차례(이어진 같은 값은 하나로)."""
    seen, real = [], tracker.relay_set

    def rec(conn, rid, state, **upd):
        if not seen or seen[-1] != state:
            seen.append(state)
        return real(conn, rid, state, **upd)
    monkeypatch.setattr(tracker, "relay_set", rec)
    return seen


def _run(rid, env, conn):
    return forcerelay.run(rid, deps=env.deps(), conn=conn)


# ── 가드 ──────────────────────────────────────────────────────────────────

def test_refusal_order(conn, env):
    owned_live = [{"bg": "aaaaaaaa", "sid": SID_A, "status": "idle"}]

    def ref(iid, issue=None, live=owned_live, owned=frozenset({"aaaaaaaa"}), waking=lambda s: False, registry=None):
        return forcerelay.refusal(conn, iid, issue or tracker.get(conn, iid), live, owned=owned, waking=waking,
                                  registry=registry or (lambda: [{"bg": "aaaaaaaa"}]))

    coord_iid = tracker.create(conn, "조정", size="M", tags=tracker.COORD_TAG)
    assert ref(coord_iid) == (409, {"error": "조정 이슈는 coord-handover 로 넘긴다", "code": "coord"})
    iid = tracker.create(conn, "판", size="M")
    assert ref(iid, live=[]) == (409, {"error": "이 이슈에 산 세션이 없다 — 다시 띄우기를 쓴다", "code": "none"})
    assert ref(iid, owned=frozenset()) == (409, {"error": "사람이 띄운 세션은 끄지 않는다", "code": "human"})
    tracker.lease_add(conn, iid, "relay", "xxxxxxxx", "yyyyyyyy")
    alive = lambda: [{"bg": "xxxxxxxx"}, {"bg": "yyyyyyyy"}]      # 옛 세대가 살아 있는 인계 — 정리가 잠금을 닫지 않는다
    assert ref(iid, registry=alive)[1]["code"] == "lease"
    assert ref(iid, registry=alive)[1]["error"] == "인계 중이다 — 끝나면 다시 한다"
    iid2 = tracker.create(conn, "판 2", size="M")
    assert ref(iid2, waking=lambda s: s == SID_A) == (
        409, {"error": "세션을 깨우는 중이다 — 끝나면 다시 한다", "code": "waking"})
    tracker.relay_begin(conn, iid2, {})
    assert ref(iid2) == (409, {"error": "이미 넘기는 중", "code": "busy_relay"})
    iid3 = tracker.create(conn, "판 3", size="M")
    assert ref(iid3) is None


def test_post_refuses_human_and_none(conn, env):
    iid = tracker.create(conn, "판", size="M")
    assert _post(iid, env)[1]["code"] == "none"
    tracker.attach_session(conn, iid, "cccccccc", {"sid": SID_C}, origin="attach")
    env.add(SID_C, pid=33)
    assert _post(iid, env)[1]["code"] == "human"
    assert _post(99999, env)[0] == 404


def test_moved_compares_busy_only():
    assert forcerelay.moved("busy", [{"status": "idle"}]) is True
    assert forcerelay.moved("idle", [{"status": "waiting"}]) is False
    assert forcerelay.moved("wait", [{"status": "busy"}]) is True
    assert forcerelay.server_state([{"status": "idle"}, {"status": "waiting"}]) == "wait"
    assert forcerelay.server_state([{"status": "idle"}]) == "idle"
    assert forcerelay.server_state([{"status": "waiting"}, {"status": "running"}]) == "busy"


def test_post_moved_is_409_with_state(conn, env):
    iid = _issue(conn, env, status="running")
    code, obj = _post(iid, env, confirm="idle")
    assert code == 409 and obj == {"error": "그새 세션 상태가 바뀌었다", "code": "moved", "state": "busy"}
    assert tracker.relay_row(conn, iid) is None


# ── 누름 ──────────────────────────────────────────────────────────────────

def test_post_parks_first_and_returns_202(conn, env):
    iid = _issue(conn, env)
    spawned = []
    code, obj = _post(iid, env, text="다음 일", files=[{"filename": "a.txt", "data": b"hello"}], spawned=spawned)
    assert code == 202 and obj["ok"] == 1 and obj["n_new"] == 2
    parked = tracker.parked_chats(conn, iid)
    assert len(parked) == 1 and parked[0]["reason"] == "first" and parked[0]["fids"]
    assert parked[0]["text"] == "다음 일"
    act = tracker.relay_active(conn, iid)
    assert act["id"] == obj["id"] and spawned == [obj["id"]]
    d = act["d"]
    assert (d["first"], d["old_bg"], d["old_sid"], d["n_old"], d["n_new"], d["busy"], d["sec"]) == (
        parked[0]["id"], "aaaaaaaa", SID_A, 1, 2, False, False)


def test_post_checks_text_like_send(conn, env):
    iid = _issue(conn, env)
    code, obj = _post(iid, env, text="가" * (sessionchat.TEXT_MAX + 1))
    assert code == 400 and "자를 넘는다" in obj["error"]
    code, obj = _post(iid, env, files=[{"filename": "e.txt", "data": b""}])
    assert code == 400 and obj["files"][0]["reason"] == sessionchat.EMPTY_FILE
    assert tracker.relay_row(conn, iid) is None and tracker.parked_chats(conn, iid) == []


def test_second_press_is_409(conn, env):
    iid = _issue(conn, env)
    assert _post(iid, env, text="다음 일")[0] == 202
    code, obj = _post(iid, env, text="또")
    assert code == 409 and obj["code"] == "busy_relay"
    assert len(tracker.parked_chats(conn, iid)) == 1


def test_spawn_failure_drops_the_mark(conn, env):
    iid = _issue(conn, env)

    def boom(rid):
        raise RuntimeError("스레드 없음")
    with pytest.raises(RuntimeError):
        forcerelay.handle_post(iid, {"confirm_state": ["idle"]}, [], registry=env.registry, spawn=boom)
    r = _row(conn, iid)
    assert r["state"] == "failed" and r["d"]["fail"] == "begin" and tracker.relay_active(conn, iid) is None


def test_spawn_failure_returns_the_first_message(conn, env):
    """스레드를 못 띄우면 끄기는 해 보지 않았다 — `begin` 으로 내리고 쓴 글을 `keep` 으로 돌려준다(첫 행은 거둔다)."""
    iid = _issue(conn, env)

    def boom(rid):
        raise RuntimeError("스레드 없음")
    with pytest.raises(RuntimeError):
        forcerelay.handle_post(iid, {"text": ["다음 일"], "confirm_state": ["idle"]},
                               [{"filename": "a.txt", "data": b"hello"}], registry=env.registry, spawn=boom)
    d = _row(conn, iid)["d"]
    assert d["fail"] == "begin" and d["keep"]["text"] == "다음 일" and len(d["keep"]["files"]) == 1
    assert d["why"].startswith("넘기기 일을 못 띄웠다 — 스레드 없음")
    assert tracker.parked_chats(conn, iid) == []
    assert "[강제 이어달리기 실패] 시작 — 넘기기 일을 못 띄웠다 — 스레드 없음" in _logs(conn, iid)
    assert env.stops == []


def test_save_failure_is_begin_with_text_kept(conn, env, monkeypatch):
    iid = _issue(conn, env)

    def no_save(*a, **kw):
        raise OSError("디스크 가득")
    monkeypatch.setattr(sessionchat, "_attach", no_save)
    code, _obj = _post(iid, env, text="다음 일", files=[{"filename": "a.txt", "data": b"hello"}])
    assert code == 500
    d = _row(conn, iid)["d"]
    assert d["fail"] == "begin" and d["keep"] == {"text": "다음 일", "files": []}
    assert "첨부를 저장하지 못했다" in d["why"] and tracker.relay_active(conn, iid) is None


def test_post_with_only_refetched_fids_parks_them(conn, env):
    """고쳐 다시 고른 첨부(`fids`)만 실어도 첫 글이 그 첨부를 싣는다(최종 리뷰 Important 1)."""
    iid = _issue(conn, env)
    fid = issue_file.save(conn, iid, "a.txt", b"hello")
    code, obj = _post(iid, env, fids=[fid])
    assert code == 202
    parked = tracker.parked_chats(conn, iid)
    assert [(c["reason"], c["fids"], c["text"]) for c in parked] == [("first", str(fid), "")]
    assert _row(conn, iid)["d"]["first"] == parked[0]["id"]
    assert len(tracker.files_for(conn, iid)) == 1                 # 저장 없이 다시 쓴다


def test_save_failure_keeps_the_refetched_fids(conn, env, monkeypatch):
    iid = _issue(conn, env)
    fid = issue_file.save(conn, iid, "a.txt", b"hello")

    def no_save(*a, **kw):
        raise OSError("디스크 가득")
    monkeypatch.setattr(sessionchat, "_attach", no_save)
    assert _post(iid, env, text="다음 일", fids=[fid], files=[{"filename": "b.txt", "data": b"x"}])[0] == 500
    d = _row(conn, iid)["d"]
    assert d["fail"] == "begin" and [f["id"] for f in d["keep"]["files"]] == [fid]


def test_post_bad_fids_is_400_before_the_mark(conn, env):
    iid = _issue(conn, env)
    other = tracker.create(conn, "남의 이슈", size="S")
    fid = issue_file.save(conn, other, "x.txt", b"x")
    code, obj = _post(iid, env, text="글", fids=[fid])
    assert code == 400 and "이 이슈의 첨부가 아닌" in obj["error"]
    assert tracker.relay_row(conn, iid) is None and tracker.parked_chats(conn, iid) == []


def test_stop_failure_keeps_refetched_fids_for_the_next_press(conn, env):
    """끄기 실패 → 글 칸에 돌려놓은 첨부(`keep.files`)를 다시 실어 누르면 다음 넘기기도 그 첨부를 싣는다."""
    iid = _issue(conn, env)
    fid = issue_file.save(conn, iid, "a.txt", b"hello")
    env.stop_removes = False
    rid = _post(iid, env, text="다음 일", fids=[fid])[1]["id"]
    assert _run(rid, env, conn) == "failed"
    keep = _row(conn, iid)["d"]["keep"]
    assert keep["text"] == "다음 일" and [f["id"] for f in keep["files"]] == [fid]
    env.stop_removes = True
    code, obj = _post(iid, env, text=keep["text"], fids=[f["id"] for f in keep["files"]])
    assert code == 202
    first = next(c for c in tracker.parked_chats(conn, iid) if c["reason"] == "first")
    assert first["fids"] == str(fid)


def test_finished_force_lease_does_not_refuse_the_next_press(conn, env):
    """강제 넘기기가 연 `force` 잠금은 옛 세대가 꺼졌으면 다음 누름 앞에서 닫힌다 — 5분 동안 「인계 중」으로 막지 않는다
    (최종 리뷰 Important 2)."""
    iid = _issue(conn, env)
    rid = _post(iid, env, text="다음 일")[1]["id"]
    assert _run(rid, env, conn) == "done"
    assert [ls["kind"] for ls in tracker.leases_open(conn, iid)] == ["force"]
    code, obj = _post(iid, env, text="또 넘긴다")
    assert code == 202, obj
    assert tracker.leases_open(conn, iid) == []


def test_handoff_lease_with_old_alive_still_refuses(conn, env):
    """두 상태 — 옛 세대가 아직 산 이어달리기 잠금은 정리해도 남아 여전히 409 「인계 중」이다."""
    iid = _issue(conn, env)
    env.add(SID_C, pid=33)
    tracker.add_session(conn, iid, "lbl", SID_C, "cccccccc")
    tracker.lease_add(conn, iid, "relay", "aaaaaaaa", "cccccccc")
    code, obj = _post(iid, env, text="다음 일")
    assert code == 409 and obj["code"] == "lease"
    assert len(tracker.leases_open(conn, iid)) == 1 and tracker.relay_row(conn, iid) is None


# ── 일 ────────────────────────────────────────────────────────────────────

def test_happy_path_idle(conn, env, stages):
    iid = _issue(conn, env)
    rid = _post(iid, env, text="다음 일")[1]["id"]
    first = tracker.parked_chats(conn, iid)[0]
    assert _run(rid, env, conn) == "done"
    assert stages == ["asked", "stopping", "launching", "done"]
    assert env.kills == [] and env.stops == ["aaaaaaaa"] and len(env.launches) == 1
    d = _row(conn, iid)["d"]
    assert d["new_bg"] == "bbbbbbbb" and d["new_sid"] == SID_B and d["brief_len"] == len(d["brief"])
    logs = _logs(conn, iid)
    assert f"{issues.CONTINUE_BODY_TAG} {d['brief'].strip()}" in logs
    assert issues._current_handoff(iid)["body"] == d["brief"].strip()
    assert [ls["kind"] for ls in tracker.leases_of(conn, iid)] == ["force"]
    assert env.posts[0][0] == "/s/bbbbbbbb" and first["mid"] in env.posts[0][1]
    c = _chat(conn, first["id"])
    assert (c["state"], c["sid"], c["via"]) == ("sent", SID_B, "relay")
    audit = next(t for t in logs if t.startswith(forcerelay.AUDIT_TAG))
    assert audit == f"[강제 이어달리기] 옛 aaaaaaaa → 새 bbbbbbbb · 인계문 {len(d['brief'])}자"
    assert any(t.startswith(sessionchat.LOG_TAG) and f"{first['mid']}, socket" in t for t in logs)
    assert tracker.relay_active(conn, iid) is None
    assert forcerelay.FIRST_SOON in d["brief"]


def test_busy_session_is_cut_after_15s(conn, env, stages):
    iid = _issue(conn, env, status="running")
    env.stop_removes, env.kill_removes = False, (signal.SIGKILL,)
    rid = _post(iid, env, confirm="busy")[1]["id"]
    assert _run(rid, env, conn) == "done"
    assert stages == ["asked", "stopping", "killing", "launching", "done"]
    assert env.kills == [(11, signal.SIGTERM), (11, signal.SIGKILL)]
    assert env.t >= sessguard.STOP_WAIT_S + forcerelay.KILL_GRACE_S
    assert env.stops == ["aaaaaaaa", "aaaaaaaa"]          # 끝낸 뒤 작업 기록 지우기
    audit = next(t for t in _logs(conn, iid) if t.startswith(forcerelay.AUDIT_TAG))
    assert audit.endswith(" · 일하는 중에 끊음")
    assert forcerelay.FIRST_SOON not in _row(conn, iid)["d"]["brief"]


def test_sigterm_is_enough(conn, env, stages):
    iid = _issue(conn, env, status="running")
    env.stop_removes, env.kill_removes = False, (signal.SIGTERM,)
    rid = _post(iid, env, confirm="busy")[1]["id"]
    assert _run(rid, env, conn) == "done"
    assert env.kills == [(11, signal.SIGTERM)]


def test_pid_reuse_is_not_killed(conn, env):
    iid = _issue(conn, env)
    env.stop_removes = False
    env.starts[11] = "999"                     # 같은 pid, 다른 시작 시각 — 남의 프로세스
    rid = _post(iid, env)[1]["id"]
    assert _run(rid, env, conn) == "failed"
    assert env.kills == [] and env.launches == []
    assert _row(conn, iid)["d"]["fail"] == "stop"


def test_terminate_direct():
    starts = {5: "x"}
    sent = []
    t = [0.0]

    def sleep(s):
        t[0] += s
    kw = {"read_start": starts.get, "sleep": sleep, "clock": lambda: t[0]}
    assert forcerelay.terminate(5, "x", kill=lambda p, s: sent.append(s), **kw) is False
    assert sent == [signal.SIGTERM, signal.SIGKILL]
    assert forcerelay.terminate(5, "y", kill=lambda p, s: sent.append("no"), **kw) is True
    assert forcerelay.terminate(5, "", kill=lambda p, s: sent.append("no"), **kw) is True
    assert "no" not in sent


def test_stop_failure_returns_text_and_keeps_old(conn, env, stages):
    iid = _issue(conn, env, status="running")
    env.stop_removes = False
    after = tracker.add_session_chat(conn, iid, SID_A, "c00000aaa", "socket", "끝나면 볼 글", "", state="after")
    rid = _post(iid, env, text="다음 일", files=[{"filename": "a.txt", "data": b"hello"}], confirm="busy")[1]["id"]
    gap = tracker.park_chat(conn, iid, "c00000bbb", "틈 글", "", kind="gap")
    assert _run(rid, env, conn) == "failed"
    assert stages[-1] == "failed" and "launching" not in stages
    r = _row(conn, iid)
    assert r["d"]["fail"] == "stop" and r["d"]["keep"]["text"] == "다음 일"
    assert [f["name"] for f in r["d"]["keep"]["files"]] and r["d"]["keep"]["files"][0]["img"] is False
    assert not any(c["reason"] == "first" for c in tracker.parked_chats(conn, iid))
    assert tracker.leases_of(conn, iid) == [] and env.launches == []
    c = _chat(conn, after)
    assert (c["state"], c["sid"]) == ("after", SID_A)
    jobs = [json.loads(w["payload"]) for w in conn.execute("SELECT payload FROM work WHERE kind='chat_after'")]
    assert any(p["chat_id"] == after and p["sid"] == SID_A for p in jobs)
    g = _chat(conn, gap)                        # 틈 글은 살아 있는 옛 세션 소켓으로 간다
    assert (g["state"], g["sid"]) == ("sent", SID_A) and env.posts[-1][0] == "/s/aaaaaaaa"
    assert any(t.startswith("[강제 이어달리기 실패] 끄기 — ") for t in _logs(conn, iid))
    assert tracker.relay_active(conn, iid) is None


def test_gap_row_goes_after_first(conn, env):
    iid = _issue(conn, env)
    gap = tracker.park_chat(conn, iid, "c00000bbb", "틈 글", "", kind="gap")
    rid = _post(iid, env, text="다음 일")[1]["id"]
    first = next(c for c in tracker.parked_chats(conn, iid) if c["reason"] == "first")
    assert gap < first["id"]
    assert _run(rid, env, conn) == "done"
    assert [b for _s, b in env.posts][0].count(first["mid"]) and "c00000bbb" in env.posts[1][1]
    g = _chat(conn, gap)
    assert (g["state"], g["sid"]) == ("sent", SID_B)


def test_after_rows_move_after_first(conn, env):
    iid = _issue(conn, env)
    after = tracker.add_session_chat(conn, iid, SID_A, "c00000aaa", "socket", "끝나면 볼 글", "", state="after")
    queued = tracker.add_session_chat(conn, iid, SID_A, "c00000ccc", "socket", "큐 글", "")
    read = tracker.add_session_chat(conn, iid, SID_A, "c00000ddd", "socket", "읽힌 글", "")
    env.tail_rows = [
        {"type": "queue-operation", "operation": "enqueue", "content": sessionchat.chat_body(iid, "c00000ddd", "읽힌 글", [])},
        {"type": "queue-operation", "operation": "dequeue"},
        {"type": "queue-operation", "operation": "enqueue", "content": sessionchat.chat_body(iid, "c00000ccc", "큐 글", [])},
    ]
    rid = _post(iid, env, text="다음 일")[1]["id"]
    first = next(c for c in tracker.parked_chats(conn, iid) if c["reason"] == "first")
    assert _run(rid, env, conn) == "done"
    d = _row(conn, iid)["d"]
    assert sorted(d["moved"]) == sorted([[after, "after", SID_A], [queued, "sent", SID_A]])
    assert first["mid"] in env.posts[0][1] and "c00000ccc" in env.posts[1][1] and len(env.posts) == 2
    q = _chat(conn, queued)
    assert (q["state"], q["sid"]) == ("sent", SID_B)
    a = _chat(conn, after)
    assert (a["state"], a["sid"]) == ("after", SID_B)
    jobs = [json.loads(w["payload"]) for w in conn.execute("SELECT payload FROM work WHERE kind='chat_after'")]
    assert any(p["chat_id"] == after and p["sid"] == SID_B for p in jobs)
    assert _chat(conn, read)["sid"] == SID_A and _chat(conn, read)["state"] == "sent"


def test_launch_failure_keeps_parked(conn, env, stages):
    iid = _issue(conn, env)
    env.result = issues.LaunchResult("fail", code=502, reason="띄우지 못했다(rc=1) — boom\n둘째 줄")
    rid = _post(iid, env, text="다음 일")[1]["id"]
    assert _run(rid, env, conn) == "failed"
    r = _row(conn, iid)
    assert r["d"]["fail"] == "launch" and r["d"]["why"] == "띄우지 못했다(rc=1) — boom"
    assert [c["reason"] for c in tracker.parked_chats(conn, iid)] == ["first"]
    assert tracker.leases_of(conn, iid) == []
    assert "[강제 이어달리기 실패] 띄우기 — 띄우지 못했다(rc=1) — boom" in _logs(conn, iid)
    assert issues._current_handoff(iid)["body"] == r["d"]["brief"].strip()     # 다시 띄우기가 같은 인계문을 쓴다
    assert stages[-2:] == ["launching", "failed"]


def test_not_registered_in_60s(conn, env):
    iid = _issue(conn, env)
    env.registers = False
    rid = _post(iid, env)[1]["id"]
    t0 = env.t
    assert _run(rid, env, conn) == "failed"
    r = _row(conn, iid)
    assert r["d"]["fail"] == "launch" and r["d"]["why"] == forcerelay.NOT_REGISTERED
    assert env.t - t0 >= forcerelay.REGISTER_WAIT_S
    assert tracker.leases_of(conn, iid) == []


SEC_TAGS = f"{secretary_ledger.TAG},repo:wd"


def test_secretary_issue_takes_the_ledger_path(conn, env):
    iid = _issue(conn, env, tags=SEC_TAGS)
    rid = _post(iid, env, text="다음 일")[1]["id"]
    assert _row(conn, iid)["d"]["sec"] is True
    assert _run(rid, env, conn) == "done"
    assert env.launches == [] and len(env.secs) == 1
    call = env.secs[0]
    assert call["repo"] == "wd" and call["issue"] == iid
    assert call["before"] is secretary._fold_day and call["verdict"].ok   # 표식이 선 동안에도 넘기는 일의 가드는 지난다
    assert not any(t.startswith(issues.CONTINUE_BODY_TAG) for t in _logs(conn, iid))
    d = _row(conn, iid)["d"]
    assert d["brief"].startswith(f"관제소 이슈 #{iid} ") and "조수 2세대" in d["brief"]
    assert d["brief_len"] == len(d["brief"])
    assert [ls["kind"] for ls in tracker.leases_of(conn, iid)] == ["force"]


def test_keyless_secretary_launches_this_issue(conn, env):
    """열쇠 없는 옛 조수는 `secretary.start` 를 타지 않는다 — 그 길의 기본 열쇠는 남의 조수를 고르거나 새로 만든다."""
    other = tracker.create(conn, "REPO 조수", size="M", tags=f"{secretary_ledger.TAG},repo:{secretary.REPO}")
    iid = _issue(conn, env, tags=secretary_ledger.TAG)
    rid = _post(iid, env, text="다음 일")[1]["id"]
    assert _run(rid, env, conn) == "done"
    assert env.secs == [] and len(env.launches) == 1
    got_iid, opts, prompt = env.launches[0]
    assert got_iid == iid and opts == secretary.LAUNCH_OPTS
    assert prompt.startswith(f"관제소 이슈 #{iid} ") and "조수 2세대" in prompt
    assert _row(conn, iid)["d"]["brief"] == prompt
    assert tracker.sessions_for(conn, other) == []
    assert not any(t.startswith(issues.CONTINUE_BODY_TAG) for t in _logs(conn, iid))


def test_newer_secretary_with_same_key_is_not_launched(conn, env):
    iid = _issue(conn, env, tags=SEC_TAGS)
    newer = tracker.create(conn, "새 조수", size="M", tags=SEC_TAGS)
    rid = _post(iid, env, text="다음 일")[1]["id"]
    assert _run(rid, env, conn) == "failed"
    d = _row(conn, iid)["d"]
    assert d["fail"] == "launch" and f"#{newer}" in d["why"] and "띄우지 않았다" in d["why"]
    assert env.secs == [] and env.launches == [] and tracker.leases_of(conn, iid) == []
    assert [c["reason"] for c in tracker.parked_chats(conn, iid)] == ["first"] and env.posts == []


def test_secretary_start_on_other_issue_is_not_this_generation(conn, env):
    iid = _issue(conn, env, tags=SEC_TAGS)
    elsewhere = tracker.create(conn, "남의 이슈", size="M")
    env.sec_pick = elsewhere
    rid = _post(iid, env, text="다음 일")[1]["id"]
    assert _run(rid, env, conn) == "failed"
    d = _row(conn, iid)["d"]
    assert d["fail"] == "launch" and f"다른 이슈 #{elsewhere}" in d["why"]
    assert tracker.leases_of(conn, iid) == [] and env.posts == []
    assert [c["reason"] for c in tracker.parked_chats(conn, iid)] == ["first"]


def test_two_live_sessions_are_both_stopped(conn, env):
    iid = _issue(conn, env)
    tracker.add_session(conn, iid, "lbl", SID_C, "cccccccc")
    env.add(SID_C, pid=33)
    rid = _post(iid, env, text="다음 일")[1]["id"]
    assert sorted(b for b, _s in _row(conn, iid)["d"]["olds"]) == ["aaaaaaaa", "cccccccc"]
    assert _run(rid, env, conn) == "done"
    assert sorted(env.stops) == ["aaaaaaaa", "cccccccc"]


def test_second_session_refusing_is_stop_failure_that_names_the_stopped(conn, env):
    iid = _issue(conn, env)
    tracker.add_session(conn, iid, "lbl", SID_C, "cccccccc")      # 더 새 세션 — 먼저 끈다
    env.add(SID_C, pid=33)
    env.stop_removes = {"cccccccc"}
    rid = _post(iid, env, text="다음 일")[1]["id"]
    gap = tracker.park_chat(conn, iid, "c00000bbb", "틈 글", "", kind="gap")
    assert _run(rid, env, conn) == "failed"
    d = _row(conn, iid)["d"]
    assert d["fail"] == "stop" and d["why"].startswith("aaaaaaaa — ") and "이미 끈 세션 cccccccc" in d["why"]
    assert env.kills == [(11, signal.SIGTERM), (11, signal.SIGKILL)] and env.launches == []
    g = _chat(conn, gap)                        # 틈 글은 아직 산 세션(aaaaaaaa)으로 — 끈 세션 소켓이 아니라
    assert (g["state"], g["sid"]) == ("sent", SID_A) and env.posts[-1][0] == "/s/aaaaaaaa"
    assert d["keep"]["text"] == "다음 일"


def test_restore_step_failure_keeps_the_text_and_lowers_the_mark(conn, env, monkeypatch):
    """끄기 실패 되돌리기의 한 걸음이 던져도 표식은 내려가고 쓴 글은 `keep` 에 남는다(리뷰 Important 1)."""
    iid = _issue(conn, env)
    env.stop_removes = False
    env.starts[11] = "999"
    rid = _post(iid, env, text="다음 일", files=[{"filename": "a.txt", "data": b"hello"}])[1]["id"]

    def boom(*a, **kw):
        raise RuntimeError("지우기 터짐")
    monkeypatch.setattr(tracker, "drop_parked_chat", boom)
    monkeypatch.setattr(sessionchat, "chat_files", boom)
    assert _run(rid, env, conn) == "failed"
    r = _row(conn, iid)
    assert r["state"] == "failed" and r["d"]["fail"] == "stop" and tracker.relay_active(conn, iid) is None
    assert r["d"]["keep"]["text"] == "다음 일" and len(r["d"]["keep"]["files"]) == 1


def test_unexpected_error_while_stopping_restores_like_stop_failure(conn, env, monkeypatch):
    iid = _issue(conn, env)
    after = tracker.add_session_chat(conn, iid, SID_A, "c00000aaa", "socket", "끝나면 볼 글", "", state="after")
    rid = _post(iid, env, text="다음 일")[1]["id"]

    def boom(*a, **kw):
        raise RuntimeError("정지 확인 터짐")
    monkeypatch.setattr(sessguard, "stop_confirm", boom)
    with pytest.raises(RuntimeError):
        _run(rid, env, conn)
    r = _row(conn, iid)
    assert r["state"] == "failed" and r["d"]["fail"] == "stop" and r["d"]["why"] == "정지 확인 터짐"
    assert r["d"]["keep"]["text"] == "다음 일" and tracker.parked_chats(conn, iid) == []
    a = _chat(conn, after)
    assert (a["state"], a["sid"]) == ("after", SID_A)
    jobs = [json.loads(w["payload"]) for w in conn.execute("SELECT payload FROM work WHERE kind='chat_after'")]
    assert any(p["chat_id"] == after and p["sid"] == SID_A for p in jobs)


def test_unexpected_error_while_building_is_begin_not_stop(conn, env, monkeypatch):
    """끄기 앞(`asked` — 인계문 짓기·글 옮기기)의 예상 밖 예외는 끄기를 해 보지 않았다 — `begin`·「시작」으로 적는다
    (최종 리뷰 Minor A). 쓴 글은 `keep` 으로 돌려주고 옛 세션은 그대로다."""
    iid = _issue(conn, env)
    rid = _post(iid, env, text="다음 일")[1]["id"]

    def boom(*a, **kw):
        raise RuntimeError("짓기 터짐")
    monkeypatch.setattr(forcerelay, "build_brief", boom)
    with pytest.raises(RuntimeError):
        _run(rid, env, conn)
    r = _row(conn, iid)
    assert r["state"] == "failed" and r["d"]["fail"] == "begin" and r["d"]["why"] == "짓기 터짐"
    assert r["d"]["keep"]["text"] == "다음 일" and env.stops == []
    logs = _logs(conn, iid)
    assert "[강제 이어달리기 실패] 시작 — 짓기 터짐" in logs
    assert not any(t.startswith("[강제 이어달리기 실패] 끄기") for t in logs)


def test_lower_names_begin_for_the_asked_stage(conn, env, monkeypatch):
    """되돌리기마저 표식을 못 내렸을 때 마지막 그물(`_lower`)도 `asked` 면 `begin` 으로 내린다."""
    iid = _issue(conn, env)
    rid = _post(iid, env)[1]["id"]
    forcerelay._lower(conn, iid, rid, "asked", RuntimeError("터짐"))
    r = _row(conn, iid)
    assert r["d"]["fail"] == "begin" and "[강제 이어달리기 실패] 시작 — 터짐" in _logs(conn, iid)


def test_failure_inside_launch_failure_still_lowers_the_mark(conn, env, monkeypatch):
    iid = _issue(conn, env)
    env.result = issues.LaunchResult("fail", code=502, reason="띄우지 못했다(rc=1) — boom")
    rid = _post(iid, env)[1]["id"]
    real, hit = tracker.relay_set, []

    def flaky(c, r, state, **upd):
        if state == "failed" and not hit:
            hit.append(1)
            raise RuntimeError("쓰기 터짐")
        return real(c, r, state, **upd)
    monkeypatch.setattr(tracker, "relay_set", flaky)
    with pytest.raises(RuntimeError):
        _run(rid, env, conn)
    r = _row(conn, iid)
    assert r["state"] == "failed" and r["d"]["fail"] == "launch" and tracker.relay_active(conn, iid) is None


def test_missing_socket_leaves_rows_parked(conn, env):
    """새 세션 소켓 파일이 60초 안에 안 생기면 받아 둔 글을 실패로 쓰지 않고 둔다 — 다음 넘기기가 넘긴다."""
    iid = _issue(conn, env)
    env.new_sock = False
    rid = _post(iid, env, text="다음 일")[1]["id"]
    t0 = env.t
    assert _run(rid, env, conn) == "done"
    assert env.t - t0 >= forcerelay.REGISTER_WAIT_S and env.posts == []
    parked = tracker.parked_chats(conn, iid)
    assert [(c["reason"], c["state"]) for c in parked] == [("first", "held")]
    assert [ls["kind"] for ls in tracker.leases_of(conn, iid)] == ["force"]
    audit = next(t for t in _logs(conn, iid) if t.startswith(forcerelay.AUDIT_TAG))
    assert audit.endswith(forcerelay.HELD_LEFT.format(n=1))


def test_late_socket_is_waited_for(conn, env):
    iid = _issue(conn, env)
    env.new_sock = False
    rid = _post(iid, env, text="다음 일")[1]["id"]
    env.sock_late["/s/bbbbbbbb"] = env.t + 25        # 끄기 쪽 시계가 흐른 뒤 몇 초 안에 생긴다
    assert _run(rid, env, conn) == "done"
    assert env.t >= 25 and env.posts and env.posts[0][0] == "/s/bbbbbbbb" and tracker.parked_chats(conn, iid) == []


def test_exception_drops_the_mark(conn, env):
    iid = _issue(conn, env)
    env.launch_exc = RuntimeError("발사기 터짐")
    rid = _post(iid, env)[1]["id"]
    with pytest.raises(RuntimeError):
        _run(rid, env, conn)
    assert tracker.relay_active(conn, iid) is None
    r = _row(conn, iid)
    assert r["state"] == "failed" and r["d"]["fail"] == "launch" and r["d"]["why"] == "발사기 터짐"


def test_rows_written_after_done_are_delivered(conn, env, monkeypatch):
    iid = _issue(conn, env)
    rid = _post(iid, env, text="다음 일")[1]["id"]
    real, late = tracker.relay_set, []

    def wrap(c, r, state, **upd):
        n = real(c, r, state, **upd)
        if state == "done":
            late.append(tracker.park_chat(c, iid, "c00000eee", "늦은 틈 글", "", kind="gap"))
        return n
    monkeypatch.setattr(tracker, "relay_set", wrap)
    assert _run(rid, env, conn) == "done"
    assert late and "c00000eee" in env.posts[-1][1]
    assert _chat(conn, late[0])["state"] == "sent" and tracker.parked_chats(conn, iid) == []


def test_runs_with_requester(conn, env):
    iid = _issue(conn, env)
    with tracker.src_user_scope(7):
        rid = _post(iid, env)[1]["id"]
    assert tracker.src_user_now() is None
    assert _row(conn, iid)["d"]["user"] == 7
    assert _run(rid, env, conn) == "done"
    row = conn.execute("SELECT user_id FROM issue_session WHERE issue_id=? AND bg_id='bbbbbbbb'", (iid,)).fetchone()
    assert row["user_id"] == 7


def test_finished_row_is_not_run_again(conn, env):
    iid = _issue(conn, env)
    rid = _post(iid, env)[1]["id"]
    assert _run(rid, env, conn) == "done"
    assert _run(rid, env, conn) == "done" and len(env.launches) == 1


def test_work_kind_registered():
    assert "force_relay" in work.KINDS and work.PRIORITY["force_relay"] == 0
    assert "force_relay" not in inspect.getsource(work._requeue_stale_stops)
    assert work._HANDLERS[forcerelay.KIND] is forcerelay.run_job


def test_conftest_blocks_thread_and_kill(_no_force_relay_thread):
    forcerelay._spawn(5)
    assert _no_force_relay_thread == [5]
    with pytest.raises(AssertionError):
        forcerelay.Deps().kill(1, signal.SIGTERM)
