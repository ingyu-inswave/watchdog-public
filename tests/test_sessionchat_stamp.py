import time

import sessionchat
import sessionchat_data as sd
import tracker
import transcript
import transcript_data as td


def test_new_rows_are_sent_and_every_row_comes_back(conn):
    iid = sd.issue_with_session(conn)
    for i in range(10):
        tracker.add_session_chat(conn, iid, sd.SID, f"c0000000{i}", "socket", str(i), [])
    rows = tracker.session_chats(conn, iid, sd.SID)
    assert len(rows) == 10 and rows[0]["state"] == "sent" and rows[0]["updated"] == rows[0]["created"]
    assert [c for c, _ in tracker._MIGRATE_COLS["issue_session_chat"]] == ["state", "reason", "resend_of", "updated",
                                                                              "child_id", "once", "due", "via",
                                                                              "voice_dur", "stt_then", "stt_ratio", "fate", "fate_row"]


def test_stamp_moves_on_each_source_and_keeps_still_otherwise(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    path = tmp_path / f"{sd.SID}.jsonl"
    path.write_text(td.lines([td.answer("x")]))

    def st(reg="busy", **kw):
        regs = None if reg is None else ([] if reg == "-" else [sd.reg(status=reg)])
        return sessionchat.fragment_stamp(conn, iid, sd.SID, path=str(path), sids=[sd.SID], reg=regs, **kw)
    a = st()
    assert a.startswith("busy|") and a == st() and st("-").startswith("-|") and st(None).startswith("?|")
    tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "글", [])
    b = st()
    conn.execute("INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, tool_name, state)"
                 " VALUES('h','2026-09-25T20:00:00','2026-09-25T20:30:00',?,'Bash','pending')", (sd.SID,))
    c = st()
    with open(path, "a") as f:
        f.write(td.lines([td.answer("y")]))
    d, e = st(), st(agents=sd.live(state="blocked"))
    assert len({a, b, c, d, e}) == 5


def test_stamp_reads_only_and_follows_the_file(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    path = sd.rows_file(tmp_path, monkeypatch, [td.answer("x")])
    before = conn.total_changes

    def st():
        return sessionchat.fragment_stamp(conn, iid, sd.SID, path=str(path), sids=[sd.SID], reg=[sd.reg()])
    m1 = st()
    assert st() == m1
    with open(path, "a") as f:
        f.write(td.lines([td.answer("y")]))
    assert st() != m1
    assert conn.total_changes == before


def test_perm_deadline_moves_the_stamp_once_without_any_write(conn, tmp_path):
    """R12·R13 — 기한이 지난 pending 물음은 쓰기 없이 도장만 한 번 옮긴다(`late` → 효과 상태 expired)."""
    with sd.pinned_tz("Asia/Seoul"):
        iid = sd.issue_with_session(conn)
        path = tmp_path / f"{sd.SID}.jsonl"
        path.write_text(td.lines([td.answer("x")]))
        conn.execute("INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, tool_name, state, can_answer)"
                     " VALUES('h','2099-01-01T09:00:00','2099-01-01T09:30:00',?,'AskUserQuestion','pending',1)", (sd.SID,))
        deadline = time.mktime(time.strptime("2099-01-01T09:30:00", "%Y-%m-%dT%H:%M:%S"))
        early, early2, at, after = deadline - 60, deadline - 1, deadline, deadline + 60
        before = conn.total_changes

        def st(now):
            return sessionchat.fragment_stamp(conn, iid, sd.SID, path=str(path), sids=[sd.SID],
                                              reg=[sd.reg()], now=now)
        assert sessionchat._perm_rows(conn, [sd.SID], early)[0]["late"] is False
        assert sessionchat._perm_rows(conn, [sd.SID], at)[0]["late"] is True
        assert sessionchat._perm_rows(conn, [sd.SID], after)[0]["late"] is True
        assert st(early) == st(early2) != st(at) == st(after)
        assert conn.execute("SELECT state FROM perm_ask").fetchone()[0] == "pending"
        assert conn.total_changes == before


def test_stamp_moves_when_only_a_background_subagent_writes(conn, tmp_path):
    """I4 S4 — 부모 기록이 그대로여도 하위 에이전트 기록이 바뀌면 도장이 움직인다. 안 움직이면 기다림이 안 깨 뿌리 신호의 하위 작업
    값(`subs`·`bg`)이 20초 304 뒤에 굳는다."""
    iid = sd.issue_with_session(conn)
    path = tmp_path / f"{sd.SID}.jsonl"
    path.write_text(td.lines([td.answer("x")]))
    sub = td.subagent(tmp_path, sd.SID, "a1", [td.tool_use("Bash", "s1", {"command": "pytest"})], desc="리뷰")

    def st():
        return sessionchat.fragment_stamp(conn, iid, sd.SID, path=str(path), sids=[sd.SID], reg=[sd.reg(status="idle")])
    a, main_stat = st(), path.stat()
    with open(sub, "a") as f:
        f.write(td.lines([td.tool_result("s1")]))
    assert (path.stat().st_mtime_ns, path.stat().st_size) == (main_stat.st_mtime_ns, main_stat.st_size)
    assert st() != a


def test_stamp_moves_with_waiting_agent(conn, tmp_path, monkeypatch):
    """자기 명령을 기다리며 선 하위 에이전트는 meta 가 `finished` 라 `transcript.subagent_stamp` 에 없다 — 깨어나 쓰기 시작하면 대화 화면의
    도장(`talkview.flow_stamp`)이 그 기록을 따로 봐서 움직인다(이슈 #20124)."""
    import talk_data as tk
    import talkview
    iid = tracker.create(conn, "기다림", size="S")
    s1, b1 = tk.session(conn, iid, 0, n=1)
    main = tk.transcript(tmp_path, monkeypatch, s1, [
        td.turn_user("일", "p1", ts=tk.z(1)), td.tool_use("Agent", "toolu_a1", {"prompt": "해라"}, ts=tk.z(2)),
        td.task_note("a1", tk.z(5), summary='Agent "리뷰" is waiting on its own background work')])
    say = td.answer("기다린다", ts=tk.z(4))
    say["message"]["stop_reason"] = "end_turn"
    sub = td.subagent(main.parent, s1, "a1", [td.turn_user("해라", "p2", ts=tk.z(2)), *td.shell("b1", tk.z(3)), say],
                      desc="리뷰", finished=True)
    reg = [sd.reg(sid=s1, bg=b1, status="shell", started_at=tk.ms(0))]

    def flow(stamp_in=""):
        return talkview.render_flow(conn, iid, sid=s1, token="t", agents={}, registry=reg, stamp_in=stamp_in)

    def stamp():
        return talkview.flow_stamp(conn, iid, sid=s1, frm="", before="", session="", registry=reg, agents={}, memo={})
    assert transcript.subagent_stamp(str(main)) == ()
    flow()
    a = stamp()
    assert stamp() == a and flow(a) == (304, "")
    with open(sub, "a") as f:
        f.write(td.lines([dict(td.tool_use("Bash", "s2", ts=tk.z(9)), isSidechain=True)]))
    assert stamp() != a


def test_issue_stamp_moves_when_only_another_session_of_the_issue_starts_waiting(conn, tmp_path):
    """I4 S7 — 같은 이슈의 다른 세션이 `waiting` 이 되면 고른 세션 도장이 움직인다(머리 「다른 세션 … 나를 기다림」
    줄, 설계 5.12). 고른 세션의 기록·등록부는 그대로라 앞부분(제 status)도 그대로다."""
    iid = sd.issue_with_session(conn)
    tracker.add_session(conn, iid, f"i{iid}x2", claude_sid=sd.SID2, bg_id="ef567890")
    path = tmp_path / f"{sd.SID}.jsonl"
    path.write_text(td.lines([td.answer("x")]))

    def st(other):
        reg = [sd.reg(status="idle"), sd.reg(sid=sd.SID2, bg="ef567890", status=other, status_at=1790734800000)]
        return sessionchat.issue_stamp(conn, iid, sd.SID, registry=reg, agents=None, path_for=lambda _s: str(path))
    a, b = st("busy"), st("waiting")
    assert a.split("|")[0] == b.split("|")[0] == "idle" and a != b


def test_same_second_transitions_still_move_the_stamp(conn, tmp_path, monkeypatch):
    """F11 — 상태 전이는 `tracker.set_session_chat_state` 하나로 늘 updated 를 쓰고, 같은 초의 전이(MAX(updated)·행 수·
    MAX(id) 가 그대로)도 도장의 상태 요약이 옮긴다."""
    monkeypatch.setattr(tracker, "_now", lambda: "2026-09-25T20:30:05")
    iid = sd.issue_with_session(conn)
    path = tmp_path / f"{sd.SID}.jsonl"
    path.write_text(td.lines([td.answer("x")]))
    a = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "resume", "가", [], state="held")
    b = tracker.add_session_chat(conn, iid, sd.SID, "c00000002", "resume", "나", [])

    def st():
        return sessionchat.fragment_stamp(conn, iid, sd.SID, path=str(path), sids=[sd.SID], reg=[sd.reg()])
    s0 = st()
    assert tracker.set_session_chat_state(conn, a, "withdrawn", only_from="held") == 1
    s1 = st()
    assert tracker.set_session_chat_state(conn, b, "held") == 1           # 같은 초 둘째 전이
    s2 = st()
    assert len({s0, s1, s2}) == 3
    assert tracker.set_session_chat_state(conn, a, "sent", only_from="held") == 0
    assert st() == s2


def test_stamp_moves_on_ctl_marker_and_wake_board(conn, tmp_path, monkeypatch):
    """설계 5.1 — 멈춤 표식(쓰기·cap), `session_ctl` 행(새 행·같은 초 상태 전이), 깨우기 일 판 번호가 각각 도장을 옮긴다.
    도장은 그대로 `issue_stamp` 하나가 부른다(R22)."""
    import sessionctl
    import sessionwake
    monkeypatch.setattr(tracker, "_now", lambda: "2026-09-25T20:30:05")
    iid = sd.issue_with_session(conn)
    path = tmp_path / f"{sd.SID}.jsonl"
    path.write_text(td.lines([td.answer("x")]))

    def st():
        return sessionchat.issue_stamp(conn, iid, sd.SID, registry=[sd.reg(status="busy")], agents=None,
                                       path_for=lambda _s: str(path))
    seen = [st()]
    sessionctl.put_marker(sd.SID, 5, "p1", 0)
    seen.append(st())
    (tmp_path / "session-ctl" / sd.SID / "cap").write_text("1\n")
    seen.append(st())
    rid = tracker.add_session_ctl(conn, iid, sd.SID, "kill", "p1", detail='{"pid": 4242, "unread": []}')
    seen.append(st())
    tracker.set_session_ctl(conn, rid, "failed")                  # 같은 초 전이 — MAX(updated) 는 그대로
    seen.append(st())
    monkeypatch.setattr(sessionwake, "_version", sessionwake.version() + 1)
    seen.append(st())
    assert len(set(seen)) == len(seen) and st() == seen[-1]


def test_stamp_moves_when_a_permission_request_opens_dies_comes_back_and_closes(conn, tmp_path):
    """이슈 #20020 — 맥박 끊김은 쓰기가 없어도 도장을 옮기고, 맥박을 다시 적기만 한 것(같은 상태)은 안 옮긴다."""
    import permask
    with sd.pinned_tz("Asia/Seoul"):
        iid = sd.issue_with_session(conn)
        path = tmp_path / f"{sd.SID}.jsonl"
        path.write_text(td.lines([td.answer("x")]))
        t0 = time.mktime(time.strptime("2099-01-01T09:00:00", "%Y-%m-%dT%H:%M:%S"))

        def st(sec):
            return sessionchat.fragment_stamp(conn, iid, sd.SID, path=str(path), sids=[sd.SID], reg=[sd.reg()], now=t0 + sec)
        none = st(0)
        conn.execute("INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, tool_name, state)"
                     " VALUES('h','2099-01-01T09:00:00','2099-01-04T09:00:00',?,'Bash','pending')", (sd.SID,))
        up = st(1)
        conn.execute("UPDATE perm_ask SET seen_at='2099-01-01T09:00:30'")
        assert none != up == st(90) != (dead := st(91))
        conn.execute("UPDATE perm_ask SET seen_at='2099-01-01T09:02:00'")
        assert st(121) == up != dead
        conn.execute("UPDATE perm_ask SET state='allow', answered_at='2099-01-01T09:02:10'")
        just = st(131)
        later = st(131 + sessionchat.PERM_FRESH_S)
        assert len({up, dead, just, later}) == 4            # 답을 읽는 몇 초가 지나면 등록부 말을 다시 따른다
        assert permask.SEEN_STALE_SEC == 60
