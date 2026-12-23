"""멈춤·끄기 서버(이슈 #2112 판 2, 설계 5.7) — `session_ctl` 표·표식 파일·안 읽은 글 FIFO·끄면 거둠·정리 쓸기."""
import json
import os
import shutil

import console
import dispatch
import driver
import sessguard
import sessionchat
import sessionchat_data as sd
import sessionctl
import tracker
import transcript
import transcript_data as td
from transcript_data import T

MK = "[관제소 이슈 #7 대화 {mid} · 사용자가 보냄 · 2026-09-30 11:30]\n{text}"


def _cap(sid=sd.SID, body="1"):
    os.makedirs(f"{sessionctl.root()}/{sid}", exist_ok=True)
    open(f"{sessionctl.root()}/{sid}/cap", "w").write(body)


def test_unread_queue_is_fifo_and_popall_clears():
    rows = [td.queue_op("enqueue", MK.format(mid="c00000001", text="첫 글"), ts=T(1)),
            td.queue_op("enqueue", "Another Claude session sent a message:\n옆 세션 글", ts=T(2)),
            td.queue_op("enqueue", MK.format(mid="c00000003", text="셋째"), ts=T(3)), td.queue_op("dequeue", ts=T(4))]
    assert [(q["mid"], q["text"]) for q in transcript.unread_queue(rows)] == [("", "옆 세션 글"), ("c00000003", "셋째")]
    assert transcript.unread_queue(rows + [td.queue_op("popAll", "x", ts=T(5))]) == []


def test_unread_queue_remove_takes_its_own_mark_first_then_the_front():
    rows = [td.queue_op("enqueue", MK.format(mid="c00000001", text="a"), ts=T(1)),
            td.queue_op("enqueue", MK.format(mid="c00000002", text="b"), ts=T(2)),
            td.queue_op("enqueue", MK.format(mid="c00000003", text="c"), ts=T(3)),
            td.queue_op("remove", MK.format(mid="c00000002", text="b"), ts=T(4), reason="absorbed_mid_turn")]
    assert [q["mid"] for q in transcript.unread_queue(rows)] == ["c00000001", "c00000003"]
    rows.append(td.queue_op("remove", "표지 없는 글", ts=T(5), reason="delivered_to_agent"))
    assert [q["mid"] for q in transcript.unread_queue(rows)] == ["c00000003"]
    assert transcript.unread_queue([td.queue_op("dequeue", ts=T(1))]) == []          # 빈 큐에서 빼도 터지지 않는다


def _cycles():
    """끄기 + 이어 띄우기 두 번(합격 측정 D4 꼴) — 회차마다 하나 읽고(dequeue), 하나는 못 읽은 채 꺼진다(cost-state 둘). 기록은
    이어 띄워도 한 파일이다. 마지막 회차의 못 읽은 글 「여섯」만 지금 안 읽은 글이다."""
    rows, n = [], 0
    for i, (read, left) in enumerate([("c00000001", "c00000002"), ("c00000003", "c00000004"), ("c00000005", "c00000006")]):
        if i:
            rows += [td.cost_state(), td.cost_state(), td.turn_user("이어 가", f"r{i}", ts=T(n))]
        n += 1
        rows += [td.queue_op("enqueue", MK.format(mid=read, text=f"읽은 {i}"), ts=T(n)), td.queue_op("dequeue", ts=T(n)),
                 td.peer(MK.format(mid=read, text=f"읽은 {i}"), ts=T(n)),
                 td.queue_op("enqueue", MK.format(mid=left, text=f"못 읽은 {i}"), ts=T(n + 1))]
        n += 2
    return rows


def test_unread_queue_starts_over_when_the_session_process_ends():
    """합격 측정 D4 — 끈 세션 큐의 짝 없는 enqueue 가 FIFO 에 남아 이어 띄운 세션의 dequeue 를 먹었다(끄기마다 1→2→3, 읽은 글까지
    셈). 프로세스 끝 행(`cost-state`)에서 큐를 비운다 — 그 프로세스의 큐는 메모리에서 함께 사라졌다."""
    assert [q["mid"] for q in transcript.unread_queue(_cycles())] == ["c00000006"]
    assert [q["mid"] for q in transcript.unread_queue(_cycles()[:4])] == ["c00000002"]        # 첫 끄기 앞 — 그때는 안 읽은 글
    assert transcript.unread_queue(_cycles()[:6]) == []                                       # 끈 뒤 — 그 큐는 없다


def test_unread_queue_text_skips_the_note_and_names_the_peer():
    """실데이터 꼴 — 패널 글은 머리·NOTE 뒤 첫 줄, 소켓 글은 `<cross-session-message from-name=…>` 를 벗기고 이름을 단다."""
    panel = sessionchat.chat_body(7, "c0000000a", f"패널에서 친 글 {'가' * 60}\n둘째 줄", [], now=sd.NOW)
    sock = ('<cross-session-message from="uds:/run/user/1000/cc-socks/1.sock" from-name="#2090 6회 모니터링" '
            'from-mode="bypass">\n옆 세션이 보낸 지시\n</cross-session-message>')
    got = transcript.unread_queue([td.queue_op("enqueue", panel, ts=T(1)), td.queue_op("enqueue", sock, ts=T(2)),
                                   td.queue_op("enqueue", "터미널 글", ts=T(3))])
    assert [(q["mid"], q["who"], q["text"], q["ts"]) for q in got] == [
        ("c0000000a", "", ("패널에서 친 글 " + "가" * 60)[:40], T(1)),
        ("", "#2090 6회 모니터링", "옆 세션이 보낸 지시", T(2)),
        ("", "", "터미널 글", T(3))]
    assert sessionchat.NOTE.startswith(transcript.MARK_NOTE_HEAD)          # 두 모듈의 NOTE 머리가 갈라지면 그물이 운다


def test_hook_stops_reads_the_attachment_in_file_order():
    rows = [{"type": "attachment", "timestamp": T(1), "attachment": {"type": "hook_stopped_continuation",
                                                                     "message": "[관제소 멈춤 3] a"}},
            {"type": "attachment", "timestamp": T(2), "isSidechain": True,
             "attachment": {"type": "hook_stopped_continuation", "message": "옆길"}},
            {"type": "attachment", "timestamp": T(3), "attachment": {"type": "queued_command", "prompt": "x"}},
            {"type": "attachment", "timestamp": T(4), "attachment": {"type": "hook_stopped_continuation",
                                                                     "message": "b"}}]
    assert transcript.hook_stops(rows) == [{"msg": "[관제소 멈춤 3] a", "ts": T(1)}, {"msg": "b", "ts": T(4)}]


def test_stop_writes_row_and_marker_and_cancel_late_says_when(conn, tmp_path):
    iid = sd.issue_with_session(conn)
    _cap()
    path = tmp_path / "t.jsonl"
    rows = [td.turn_user("일", "p1", ts=T(0)), td.tool_use("Bash", "b", ts=T(1))]
    path.write_text(td.lines(rows))
    code, obj = sessionctl.stop(conn, iid, sd.SID, reg_row=sd.reg(status="busy"), rows=rows, path=str(path))
    m = sessionctl.marker(sd.SID)
    assert code == 200 and obj["ok"] and (m["id"], m["turn"], m["offset"]) == (obj["id"], "p1", path.stat().st_size)
    ctl = tracker.session_ctls(conn, sd.SID)[-1]
    assert (ctl["kind"], ctl["turn_prompt_id"], ctl["state"], ctl["issue_id"]) == ("stop", "p1", "asked", iid)
    hit = {"type": "attachment", "timestamp": T(3), "attachment": {"type": "hook_stopped_continuation",
                                                                   "message": f"[관제소 멈춤 {obj['id']}] x"}}
    with sd.pinned_tz("Asia/Seoul"):                                     # F5 — at 은 로컬 HH:MM:SS
        code, got = sessionctl.cancel(conn, iid, sd.SID, rows=rows + [hit])
    assert got == {"ok": True, "late": "stopped", "at": "11:20:03"} and sessionctl.marker(sd.SID) is None
    assert tracker.session_ctls(conn, sd.SID)[-1]["state"] == "cancelled"
    assert sessionctl.cancel(conn, iid, sd.SID, rows=rows + [hit]) == (200, {"late": "none"})


def test_cancel_before_the_gate_fired_is_plain_ok(conn):
    iid = sd.issue_with_session(conn)
    _cap()
    code, obj = sessionctl.stop(conn, iid, sd.SID, reg_row=sd.reg(status="busy"), rows=[], path="")
    other = {"type": "attachment", "timestamp": T(3),                        # 다른 요청 id 의 멈춤 행은 「늦음」이 아니다
             "attachment": {"type": "hook_stopped_continuation", "message": f"[관제소 멈춤 {obj['id'] + 10}] x"}}
    assert sessionctl.cancel(conn, iid, sd.SID, rows=[other]) == (200, {"ok": True})
    assert tracker.session_ctls(conn, sd.SID)[-1]["state"] == "cancelled"


def test_stop_late_and_nogate(conn):
    iid = sd.issue_with_session(conn)
    assert sessionctl.stop(conn, iid, sd.SID, reg_row={}, rows=[], path="")[1] == {"late": "gone"}
    assert sessionctl.stop(conn, iid, sd.SID, reg_row=sd.reg(status="idle", status_at=1790734800000), rows=[],
                           path="")[1] == {"late": "idle", "at": 1790734800000}
    assert sessionctl.stop(conn, iid, sd.SID, reg_row=sd.reg(status="waiting"), rows=[], path="")[1] == {"late": "waiting"}
    assert sessionctl.stop(conn, iid, sd.SID, reg_row=sd.reg(status="busy"), rows=[], path="")[1] == {"ok": False, "nogate": True}
    assert tracker.session_ctls(conn, sd.SID) == [] and sessionctl.marker(sd.SID) is None


def test_stop_twice_keeps_one_row_and_closed_turn_writes_dash(conn):
    iid = sd.issue_with_session(conn)
    _cap(body="1\n")                                                     # Task 4 의 SessionStart 훅이 쓰는 꼴
    rows = [td.turn_user("일", "p1", ts=T(0)), td.turn_end(ts=T(1))]   # 닫힌 턴 — 턴 칸은 비고 표식은 「-」
    code, a = sessionctl.stop(conn, iid, sd.SID, reg_row=sd.reg(status="busy"), rows=rows, path="")
    code, b = sessionctl.stop(conn, iid, sd.SID, reg_row=sd.reg(status="busy"), rows=rows, path="")
    assert a == b == {"ok": True, "id": a["id"]} and len(tracker.session_ctls(conn, sd.SID)) == 1
    assert tracker.session_ctls(conn, sd.SID)[0]["turn_prompt_id"] == ""
    assert (sessionctl.marker(sd.SID)["turn"], sessionctl.marker(sd.SID)["offset"]) == ("-", 0)
    tail = [td.answer("꼬리", ts=T(0))]                                  # 꼬리 턴도 빈 칸
    assert sessionctl._turn_now(tail) == ""


def test_claude_interrupt_is_the_stop_button(conn, monkeypatch):
    """Claude 구동기의 `interrupt` 는 멈춤 단추와 같은 표식과 요청 행을 남긴다. 표식을 못 거는 때는 거짓과 까닭이다."""
    iid = sd.issue_with_session(conn)
    reg = {}
    monkeypatch.setattr(sessguard, "_claude_rows", lambda: [reg] if reg else [])
    stop = driver.get("claude").interrupt
    assert stop(sd.BG) == (False, f"산 세션이 아니다: {sd.BG}")
    reg.update(sd.reg(status="busy"), bg=sd.BG)
    assert stop(sd.BG) == (False, "이 세션은 멈춤 문이 없다")
    _cap()
    for status, want in (("idle", (True, "이미 쉬고 있다")), ("waiting", (False, "세션이 답을 기다린다"))):
        reg["status"] = status
        assert stop(sd.BG) == want and sessionctl.marker(sd.SID) is None
    reg["status"] = "busy"
    assert stop(sd.BG) == (True, "멈춤을 걸었다 — 다음 도구 앞에서 선다")
    ctl, = tracker.session_ctls(conn, sd.SID)
    assert (ctl["issue_id"], ctl["kind"], ctl["state"]) == (iid, "stop", "asked") and sessionctl.marker(sd.SID)["id"] == ctl["id"]


def test_gated_session_is_stopped_without_asking_drivers(conn, monkeypatch):
    """문이 있는 세션은 Claude 의 것이다 — 깨진 구동기가 그 멈춤을 막지 않는다."""
    iid = sd.issue_with_session(conn)
    _cap()
    monkeypatch.setattr(driver, "owner", lambda x: (_ for _ in ()).throw(driver.DriverError("깨졌다")))
    assert sessionctl.stop(conn, iid, sd.SID, reg_row=sd.reg(status="busy"), rows=[], path="")[1]["ok"] is True
    assert sessionctl.stoppable(conn, sd.SID)


def test_marker_file_is_the_gate_format_and_reads_are_pure(conn):
    sessionctl.put_marker(sd.SID, 12, "p9", 345)
    path = os.path.join(sessionctl.root(), sd.SID, "stop")
    assert open(path).read() == "12 p9 345\n"
    assert os.listdir(os.path.dirname(path)) == ["stop"]                  # 임시 파일이 남지 않는다
    m = sessionctl.marker(sd.SID)
    assert (m["id"], m["turn"], m["offset"]) == (12, "p9", 345) and m["mtime_ns"] == os.stat(path).st_mtime_ns
    assert sessionctl.stamp(sd.SID) == (m["mtime_ns"], False)
    open(path, "w").write("garbage")
    assert sessionctl.marker(sd.SID)["id"] is None
    assert sessionctl.drop_marker(sd.SID) is True and sessionctl.drop_marker(sd.SID) is False
    assert sessionctl.marker(sd.SID) is None and sessionctl.stamp(sd.SID) == (0, False)
    _cap(body="1\n")
    assert sessionctl.has_gate(sd.SID) and sessionctl.stamp(sd.SID) == (0, True)
    out = os.path.join(os.path.dirname(sessionctl.root()), "x")            # 뿌리 밖 자리에 표식·cap 을 심어도
    os.makedirs(out)
    open(os.path.join(out, "stop"), "w").write("1 p 0\n")
    open(os.path.join(out, "cap"), "w").write("1\n")
    assert sessionctl.marker("../x") is None and not sessionctl.has_gate("../x")   # sid 꼴이 아니면 경로를 만들지 않는다
    assert sessionctl.drop_marker("../x") is False and os.path.exists(os.path.join(out, "stop"))


def test_root_reads_the_env_each_call(monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_SESSION_CTL", str(tmp_path / "a"))
    assert sessionctl.root() == str(tmp_path / "a")
    monkeypatch.delenv("WATCHDOG_SESSION_CTL")
    assert sessionctl.root() == os.path.expanduser("~/.watchdog/session-ctl")


def test_kill_drops_the_marker(conn):
    iid = sd.issue_with_session(conn)
    _cap()
    sessionctl.put_marker(sd.SID, 3, "p1", 0)
    tracker.add_session_chat(conn, iid, sd.SID, "c00000009", "resume", "들고 있던 글", [], state="held")
    tracker.add_session_chat(conn, iid, sd.SID, "c0000000b", "socket", "보낸 글", [])
    rows = [td.queue_op("enqueue", MK.format(mid="c00000001", text="안 읽은 글"), ts=T(1)),
            td.queue_op("enqueue", "표지 없는 글", ts=T(2))]
    code, obj = sessionctl.kill(conn, iid, sd.SID, sd.BG, reg_row=sd.reg(status="busy"), rows=rows,
                                held=tracker.session_chats(conn, iid, sd.SID), stop_session=lambda bg: (True, "stopped"))
    ctl = tracker.session_ctls(conn, sd.SID)[-1]
    detail = json.loads(ctl["detail"])
    assert code == 200 and obj == {"ok": True, "id": ctl["id"]} and ctl["kind"] == "kill" and ctl["state"] == "asked"
    assert sessionctl.marker(sd.SID) is None and detail == {"pid": 4242, "unread": ["c00000001", "c00000009"]}
    chats = tracker.session_chats(conn, iid, sd.SID)
    assert [c["state"] for c in chats] == ["withdrawn", "sent"] and chats[0]["updated"]
    code, obj = sessionctl.kill(conn, iid, sd.SID, sd.BG, reg_row=sd.reg(status="busy"), rows=[], held=[],
                                stop_session=lambda bg: (False, "No job matching"))
    last = tracker.session_ctls(conn, sd.SID)[-1]
    assert code == 502 and last["state"] == "failed" and json.loads(last["detail"])["out"] == "No job matching"
    assert obj == {"error": "끄기 요청이 닿지 못했다 — 세션은 하던 대로 일한다", "out": "No job matching"}


def test_kill_failure_keeps_marker_and_held_rows_and_exception_is_failure(conn):
    iid = sd.issue_with_session(conn)
    sessionctl.put_marker(sd.SID, 3, "p1", 0)
    tracker.add_session_chat(conn, iid, sd.SID, "c00000009", "resume", "들고 있던 글", [], state="held")

    def boom(bg):
        raise RuntimeError("ssh 끊김")
    code, obj = sessionctl.kill(conn, iid, sd.SID, sd.BG, reg_row=sd.reg(status="busy"), rows=[],
                                held=tracker.session_chats(conn, iid, sd.SID), stop_session=boom)
    assert code == 502 and obj["out"] == "ssh 끊김" and tracker.session_ctls(conn, sd.SID)[-1]["state"] == "failed"
    assert sessionctl.marker(sd.SID) is not None and tracker.session_chats(conn, iid, sd.SID)[0]["state"] == "held"
    called = []
    assert sessionctl.kill(conn, iid, sd.SID, sd.BG, reg_row={}, rows=[], held=[],
                           stop_session=called.append) == (200, {"late": "gone"}) and called == []


def test_kill_default_finds_dispatch_stop_session_at_call_time(conn, monkeypatch):
    """기본 끄기 수단은 부를 때의 `dispatch.stop_session` — 정의 때 묶으면 conftest 의 가짜를 비켜 진짜 `claude stop` 이 돈다."""
    iid = sd.issue_with_session(conn)
    seen = []
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: (seen.append(bg), (True, "stopped"))[1])
    assert sessionctl.kill(conn, iid, sd.SID, sd.BG, reg_row=sd.reg(status="busy"), rows=[], held=[])[0] == 200
    assert seen == [sd.BG]


def test_killing_matches_the_pid_not_the_time(conn):
    iid = sd.issue_with_session(conn)
    rid = tracker.add_session_ctl(conn, iid, sd.SID, "kill", "p1", json.dumps({"pid": 4242, "unread": []}))
    ctls = tracker.session_ctls(conn, sd.SID)
    assert sessionctl.killing(ctls, sd.reg(pid=4242)) is True
    assert sessionctl.killing(ctls, sd.reg(pid="4242")) is True
    assert sessionctl.killing(ctls, sd.reg(pid=5555)) is False             # 이어 띄운 새 프로세스
    assert sessionctl.killing(ctls, {}) is False and sessionctl.killing([], sd.reg()) is False
    tracker.set_session_ctl(conn, rid, "failed")
    assert sessionctl.killing(tracker.session_ctls(conn, sd.SID), sd.reg(pid=4242)) is False
    tracker.add_session_ctl(conn, iid, sd.SID, "stop")                     # 뒤의 stop 행은 kill 판정을 가리지 않는다
    tracker.add_session_ctl(conn, iid, sd.SID, "kill", "", json.dumps({"pid": 4242, "unread": []}))
    tracker.add_session_ctl(conn, iid, sd.SID, "stop")
    assert sessionctl.killing(tracker.session_ctls(conn, sd.SID), sd.reg(pid=4242)) is True


def test_set_session_ctl_only_from_and_detail(conn):
    iid = sd.issue_with_session(conn)
    rid = tracker.add_session_ctl(conn, iid, sd.SID, "stop", "p1")
    assert tracker.set_session_ctl(conn, rid, "cleared", only_from="cancelled") == 0
    assert tracker.set_session_ctl(conn, rid, "cleared", detail="x", only_from="asked") == 1
    r = tracker.session_ctls(conn, sd.SID)[0]
    assert (r["state"], r["detail"], r["created"] <= r["updated"]) == ("cleared", "x", True)
    assert tracker.session_ctls(conn, sd.SID2) == []


def test_release_and_sweep(conn):
    iid = sd.issue_with_session(conn)
    _cap()
    assert sessionctl.release(conn, sd.SID) is False
    code, obj = sessionctl.stop(conn, iid, sd.SID, reg_row=sd.reg(status="busy"), rows=[], path="")
    assert sessionctl.release(conn, sd.SID) is True and sessionctl.marker(sd.SID) is None
    assert tracker.session_ctls(conn, sd.SID)[-1]["state"] == "cleared"
    for s in ("keep-sid", sd.SID2):
        _cap(s)
    open(os.path.join(sessionctl.root(), "loose-file"), "w").write("x")
    assert sessionctl.sweep({"keep-sid"}) == 2
    assert sorted(os.listdir(sessionctl.root())) == ["keep-sid", "loose-file"]
    shutil.rmtree(sessionctl.root())
    assert sessionctl.sweep(set()) == 0                                   # 뿌리가 없어도 터지지 않는다


def test_wait_gone_polls_the_registry_and_skips_unread_rounds():
    t = {"now": 0.0}
    seen = iter([[sd.reg()], sessguard.RegistryError("x"), [sd.reg()], []])

    def registry():
        v = next(seen)
        if isinstance(v, Exception):
            raise v
        return v

    def sleep(s):
        t["now"] += s
    assert sessionctl.wait_gone(sd.SID, registry=registry, sleep=sleep, clock=lambda: t["now"]) is True
    assert t["now"] == 1.5
    t["now"] = 0.0
    assert sessionctl.wait_gone(sd.SID, registry=lambda: [sd.reg()], sleep=sleep, clock=lambda: t["now"]) is False
    assert t["now"] == 10.0


def test_sessions_cleanup_sweeps_only_when_both_lists_read(monkeypatch):
    for s in (sd.SID, sd.SID2, "dead-sid"):
        _cap(s)
    monkeypatch.setattr(console, "live_agents", lambda force=False: {})
    monkeypatch.setattr(console, "_registry_or_none", lambda: (None, "못 읽음"))
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: ([{"sid": sd.SID2}], ""))
    console.handle_sessions_cleanup({})
    assert len(os.listdir(sessionctl.root())) == 3                       # 레지스트리를 못 읽으면 쓸지 않는다
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([sd.reg()], ""))
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: (None, "ssh"))
    console.handle_sessions_cleanup({})
    assert len(os.listdir(sessionctl.root())) == 3                       # agents --all 을 못 읽어도
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: ([{"sid": sd.SID2}], ""))
    console.handle_sessions_cleanup({})
    assert sorted(os.listdir(sessionctl.root())) == sorted([sd.SID, sd.SID2])
