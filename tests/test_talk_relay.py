"""인계 중 대화 면(이슈 #2245 설계 6.7, 계획 Task 9) — 「다음 회차 뜨는 중」 지금 줄과 멈춘 옛 세대로 보낸 글을 새 세대로.

판정은 기록 행 유무다(새 세대 기록에 첫 턴을 연 user 행이 있나) — 시간으로 가르지 않는다. 시각은 지금 기준 상대값
(`talk_data.loc`·`z`)."""
import json
import re
import time
from html import unescape

import sessionchat
import sessionchat_data as sd
import talk_data as tk
import talkflow
import talkview
import tracker
import transcript_data as td


def _two_gens(conn):
    iid = tracker.create(conn, "인계", size="S")
    old, ob = tk.session(conn, iid, 0, n=1)
    new, nb = tk.session(conn, iid, 60, n=2, origin="inherit")
    tracker.lease_add(conn, iid, "relay", ob, nb)
    return iid, old, new


def _send(conn, iid, sid, *, lookup, guard=None, sock_exists=lambda p: True, post=lambda sock, body: None):
    return sessionchat.send(conn, iid, {"sid": [sid], "text": ["인계 중 글"]}, [], agents={}, agents_err="",
                            agents_all=lambda: ([{"sid": sid, "cwd": "/tmp"}], ""), resume=lambda *a: (True, ""),
                            lookup=lookup, post=post, sock_exists=sock_exists, guard=guard)


def test_stopped_old_generation_retargets_to_the_new_one():
    conn = tracker.connect()
    iid, old, new = _two_gens(conn)
    sent = []
    code, obj = _send(conn, iid, old, lookup=lambda s: {"sock": "/tmp/s"} if s == new else None,
                      post=lambda sock, body: sent.append(sock))
    assert code == 200 and obj["retarget"]["sid"] == new and "2회차로 보낸다" in obj["retarget"]["note"]
    assert sent == ["/tmp/s"]
    row = conn.execute("SELECT sid, state FROM issue_session_chat WHERE mid=?", (obj["mid"],)).fetchone()
    assert tuple(row) == (new, "sent")
    # [대화] 로그도 새 세대 이름으로
    assert any(obj["mid"] in lg["text"] and new[:8] in lg["text"] for lg in tracker.logs(conn, iid))


def test_stopped_old_generation_without_new_socket_fails_softly():
    conn = tracker.connect()
    iid, old, _new = _two_gens(conn)
    woke = []
    code, obj = sessionchat.send(conn, iid, {"sid": [old], "text": ["인계 중 글"]}, [], agents={}, agents_err="",
                                 agents_all=lambda: (woke.append("all"), ([{"sid": old, "cwd": "/tmp"}], ""))[1],
                                 resume=lambda *a: (woke.append("resume"), (True, ""))[1],
                                 lookup=lambda s: None, post=lambda sock, body: None, sock_exists=lambda p: True)
    assert code == 502 and obj["state"] == "failed" and "다음 회차가 아직 안 떴다" in obj["error"]
    assert woke == []                                       # 깨우지 않는다 — agents --all 도 안 탄다
    row = conn.execute("SELECT sid, state, reason FROM issue_session_chat WHERE mid=?", (obj["mid"],)).fetchone()
    assert tuple(row) == (old, "failed", "다음 회차가 아직 안 떴다")


def test_new_generation_registered_without_socket_file_fails_softly():
    conn = tracker.connect()
    iid, old, new = _two_gens(conn)
    code, obj = _send(conn, iid, old, lookup=lambda s: {"sock": "/tmp/s"} if s == new else None,
                      sock_exists=lambda p: False)
    assert code == 502 and obj["state"] == "failed" and "다음 회차가 아직 안 떴다" in obj["error"]


def test_socket_post_failure_answers_with_the_failed_row_sid(tmp_path):
    """인계 중 소켓은 있는데 보내기가 실패하면 행은 새 세대 sid 로 `failed` 다 — 응답 `sid` 가 그 sid 라 대화 면 [다시 보내기]가
    그 행을 찾는다. 소켓 없음은 보낸 sid 로 쓰고 응답도 그 sid 다. 그 sid 로 `resend` 하면 409 가 아니다."""
    import peersock
    import sessionacts
    conn = tracker.connect()
    iid, old, new = _two_gens(conn)

    def boom(sock, body):
        raise peersock.PeerError("끊김")
    code, obj = _send(conn, iid, old, lookup=lambda s: {"sock": "/tmp/s"} if s == new else None, post=boom)
    row = conn.execute("SELECT sid, state FROM issue_session_chat WHERE mid=?", (obj["mid"],)).fetchone()
    assert code == 502 and obj["state"] == "failed" and tuple(row) == (new, "failed") and obj["sid"] == new
    code2, obj2 = _send(conn, iid, old, lookup=lambda s: None)
    assert code2 == 502 and obj2["sid"] == old
    sock, sent = tmp_path / "s.sock", []
    sock.write_text("")                                     # `resend` 의 보내기는 소켓 파일 있음을 실제로 본다
    code3, obj3 = sessionacts.act(conn, iid, "resend", {"sid": [obj["sid"]], "mid": [obj["mid"]]}, agents={}, agents_err="",
                                  agents_all=lambda: ([], ""), registry=[], resume=lambda *a: (True, ""),
                                  lookup=lambda s: {"sock": str(sock)} if s == new else None,
                                  post=lambda sock, body: sent.append(sock), path_for=lambda s: None)
    assert code3 == 200 and obj3["state"] == "sent" and sent == [str(sock)]


def _resender(conn, iid, obj, *, up, sock, sent):
    """`obj`(실패한 보내기의 답)의 글을 다시 보낸다 — `up` 은 지금 등록부에 선 세션들, `sent` 는 소켓으로 나간 수."""
    import sessionacts
    return lambda: sessionacts.act(conn, iid, "resend", {"sid": [obj["sid"]], "mid": [obj["mid"]]}, agents={}, agents_err="",
                                   agents_all=lambda: ([], ""), registry=[], resume=lambda *a: (True, ""),
                                   lookup=lambda s: {"sock": str(sock)} if s in up else None,
                                   post=lambda s, b: sent.append(s), path_for=lambda s: None)


def test_resend_during_a_handover_goes_out_once(tmp_path):
    """이슈 #20110 — 옛 세대로 보내 실패한 글을 새 세대가 뜬 뒤 두 번 다시 보낸다. 새 행은 새 세대 sid 로 서므로 누른 sid 의 행만
    보면 둘째도 나간다. 다시 보냈는지는 이슈 전체에서 본다."""
    conn = tracker.connect()
    iid, old, new = _two_gens(conn)
    obj = _send(conn, iid, old, lookup=lambda s: None)[1]
    sock, sent = tmp_path / "s.sock", []
    sock.write_text("")
    again = _resender(conn, iid, obj, up={new}, sock=sock, sent=sent)
    code, first = again()
    assert code == 200 and first["state"] == "sent" and first["retarget"]["sid"] == new
    assert again() == (200, {"late": "resent", "mid": first["mid"]}) and len(sent) == 1


def test_resend_that_failed_is_not_already_sent(tmp_path):
    """다시 보내기가 또 실패했거나 거둔 행은 「이미 다시 보냈다」가 아니다. 그 실패한 행을 대화 면에서 다시 보냈으면 간 것이다."""
    conn = tracker.connect()
    iid, old, new = _two_gens(conn)
    obj = _send(conn, iid, old, lookup=lambda s: None)[1]
    sock, sent, up = tmp_path / "s.sock", [], set()
    sock.write_text("")
    again = _resender(conn, iid, obj, up=up, sock=sock, sent=sent)
    code, bad = again()
    assert (code, bad["state"]) == (502, "failed")
    code, bad2 = again()                                    # 답이 끊겨 옛 mid 로 한 번 더 — 간 척하지 않는다
    assert (code, bad2["state"]) == (502, "failed") and bad2["mid"] != bad["mid"] and sent == []
    up.add(new)
    went = _resender(conn, iid, bad, up=up, sock=sock, sent=sent)()[1]
    assert went["state"] == "sent"
    assert again() == (200, {"late": "resent", "mid": went["mid"]}) and len(sent) == 1
    # 형제 사본(둘째 누름이 세운 행)으로 눌러도 같다
    assert _resender(conn, iid, bad2, up=up, sock=sock, sent=sent)() == (200, {"late": "resent", "mid": went["mid"]}) and len(sent) == 1
    # 거둔 사본만 있으면 다시 보낸다
    obj = _send(conn, iid, old, lookup=lambda s: None)[1]
    up.clear()
    again = _resender(conn, iid, obj, up=up, sock=sock, sent=sent)
    copy = again()[1]
    cid = conn.execute("SELECT id FROM issue_session_chat WHERE mid=?", (copy["mid"],)).fetchone()[0]
    tracker.set_session_chat_state(conn, cid, "withdrawn")
    up.add(new)
    assert again()[1]["state"] == "sent" and len(sent) == 2


def test_live_old_generation_still_gets_the_text():
    conn = tracker.connect()
    iid, old, _new = _two_gens(conn)
    sent = []
    code, obj = _send(conn, iid, old, lookup=lambda s: {"sock": f"/tmp/{s[:8]}"},
                      post=lambda sock, body: sent.append(sock))
    assert code == 200 and "retarget" not in obj and sent == [f"/tmp/{old[:8]}"]
    row = conn.execute("SELECT sid, state FROM issue_session_chat WHERE mid=?", (obj["mid"],)).fetchone()
    assert tuple(row) == (old, "sent")


def _wake_spies(monkeypatch, sid, *, listed):
    """깨우기 길의 부름을 적는다 — `claude_run.unarchive`·`agents --all`·이어 띄우기·깨우기 일."""
    import claude_run
    import sessionwake
    calls = []
    monkeypatch.setattr(claude_run, "unarchive", lambda id8: calls.append(("unarchive", id8)) or False)
    monkeypatch.setattr(sessionwake, "start", lambda job, spawn=None: calls.append(("wake", job["sid"])))
    agents_all = lambda: (calls.append(("all",)), ([{"sid": sid, "cwd": "/tmp"}] if listed else [], ""))[1]
    resume = lambda *a: (calls.append(("resume",)), (True, ""))[1]
    return calls, agents_all, resume


def test_new_generation_without_socket_fails_softly_without_waking(monkeypatch):
    """리뷰 I1 — 대화 면 기본 받는 세션(새 세대)으로 보낸 글. 소켓이 없으면 깨우지 않고 「다음 회차가 아직 안 떴다」.
    `agents --all` 이 그 세션을 보여 줘도(옛 길이면 200 waking), 안 보여 줘도(옛 길이면 409) 같다."""
    for listed in (True, False):
        conn = tracker.connect()
        iid, _old, new = _two_gens(conn)
        calls, agents_all, resume = _wake_spies(monkeypatch, new, listed=listed)
        seen = []
        code, obj = sessionchat.send(conn, iid, {"sid": [new], "text": ["새 세대에게"]}, [], agents={}, agents_err="",
                                     agents_all=agents_all, resume=resume, lookup=lambda s: None,
                                     post=lambda sock, body: None, sock_exists=lambda p: True,
                                     guard=lambda c, who, r: seen.append((who, r)) or "")
        assert (code, obj["state"], obj["error"]) == (502, "failed", "다음 회차가 아직 안 떴다") and "mid" in obj
        assert calls == [] and seen == [] and "retarget" not in obj
        row = conn.execute("SELECT sid, state, reason FROM issue_session_chat WHERE mid=?", (obj["mid"],)).fetchone()
        assert tuple(row) == (new, "failed", "다음 회차가 아직 안 떴다")


def test_new_generation_without_socket_keeps_attachments(monkeypatch):
    conn = tracker.connect()
    iid, _old, new = _two_gens(conn)
    calls, agents_all, resume = _wake_spies(monkeypatch, new, listed=True)
    code, obj = sessionchat.send(conn, iid, {"sid": [new], "text": ["로그 붙임"]},
                                 [{"filename": "a.log", "data": b"hello\n"}], agents={}, agents_err="",
                                 agents_all=agents_all, resume=resume, lookup=lambda s: None,
                                 post=lambda sock, body: None, sock_exists=lambda p: True)
    assert code == 502 and obj["state"] == "failed" and calls == []
    fids = conn.execute("SELECT fids FROM issue_session_chat WHERE mid=?", (obj["mid"],)).fetchone()[0]
    assert fids and len(tracker.files_for(conn, iid)) == 1                 # 다시 보내기용으로 둔다


def test_new_generation_with_socket_sends_as_before(monkeypatch):
    conn = tracker.connect()
    iid, _old, new = _two_gens(conn)
    calls, agents_all, resume = _wake_spies(monkeypatch, new, listed=True)
    sent = []
    code, obj = sessionchat.send(conn, iid, {"sid": [new], "text": ["뜬 새 세대에게"]}, [], agents={}, agents_err="",
                                 agents_all=agents_all, resume=resume, lookup=lambda s: {"sock": "/tmp/n"},
                                 post=lambda sock, body: sent.append(sock), sock_exists=lambda p: True)
    assert code == 200 and obj["state"] == "sent" and "retarget" not in obj and sent == ["/tmp/n"] and calls == []


def test_new_generation_after_lease_closes_wakes_as_before(monkeypatch):
    """잠금이 닫히면 새 세대도 보통 세션 — 멈췄으면 지금처럼 이어 띄운다."""
    conn = tracker.connect()
    iid, _old, new = _two_gens(conn)
    conn.execute("UPDATE session_lease SET closed_at=? WHERE issue_id=?", (tk.loc(200), iid))
    conn.commit()
    calls, agents_all, resume = _wake_spies(monkeypatch, new, listed=True)
    monkeypatch.setattr("os.path.isdir", lambda p: True)
    monkeypatch.setattr(sessionchat.transcript, "path_sure", lambda s: f"/rec/{s}.jsonl")     # 기록이 없으면 이어 띄울 수 없다(이슈 #20808)
    code, obj = sessionchat.send(conn, iid, {"sid": [new], "text": ["이어"]}, [], agents={}, agents_err="",
                                 agents_all=agents_all, resume=resume, lookup=lambda s: None,
                                 post=lambda sock, body: None, sock_exists=lambda p: True)
    assert code == 200 and obj["state"] == "waking" and ("wake", new) in calls


def test_retarget_passes_the_guard_as_a_socket_send():
    conn = tracker.connect()
    iid, old, new = _two_gens(conn)
    seen = []
    code, _obj = _send(conn, iid, old, lookup=lambda s: {"sock": "/tmp/s"} if s == new else None,
                       guard=lambda c, who, resume: seen.append((who, resume)) or "")
    assert code == 200 and seen == [(new[:8], False)]


def test_relay_target_rules():
    conn = tracker.connect()
    iid, old, new = _two_gens(conn)
    assert sessionchat._relay_target(conn, iid, new, agents={}, registry=lambda: []) is None   # 새 세대는 그대로
    sid, row = sessionchat._relay_target(conn, iid, old, agents={}, registry=lambda: [])
    assert sid == new and row["bg_id"] == new[:8]
    # 새 세대 행 sid 가 비면 agents → 등록부로 푼다, 못 풀면 ("", 행)
    conn.execute("UPDATE issue_session SET claude_sid='' WHERE bg_id=?", (new[:8],))
    conn.commit()
    assert sessionchat._relay_target(conn, iid, old, agents={}, registry=lambda: [])[0] == ""
    assert sessionchat._relay_target(conn, iid, old, agents={}, registry=lambda: [{"bg": new[:8], "sid": new}])[0] == new
    assert sessionchat._relay_target(conn, iid, old, agents={new[:8]: {"sid": new}}, registry=lambda: [])[0] == new
    plain = tracker.create(conn, "잠금 없음", size="S")
    s9, _ = tk.session(conn, plain, 0, n=9)
    assert sessionchat._relay_target(conn, plain, s9, agents={}, registry=lambda: []) is None


def test_relay_now_kind_until_the_new_generation_reads(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, _old, new = _two_gens(conn)
    assert talkview.relay_of(conn, iid, talkflow.threads(conn, iid), registry=[])["n"] == 2
    # 기록은 섰지만 첫 턴을 연 user 행이 없다 — 아직 뜨는 중
    tk.transcript(tmp_path, monkeypatch, new, [td.answer("말", ts=tk.z(65))])
    rel = talkview.relay_of(conn, iid, talkflow.threads(conn, iid), registry=[])
    assert rel["n"] == 2 and rel["new_sid"] == new
    tk.transcript(tmp_path, monkeypatch, new, [td.turn_user("발사 글", "p1", ts=tk.z(70))])
    assert talkview.relay_of(conn, iid, talkflow.threads(conn, iid), registry=[]) is None


def test_relay_now_line_in_flow_and_tab(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, old, new = _two_gens(conn)
    tk.transcript(tmp_path, monkeypatch, old, [td.turn_user("일", "p0", ts=tk.z(1)), td.answer("일 말", ts=tk.z(5))])
    reg = [sd.reg(sid=old, bg=old[:8])]
    started = int(time.mktime(time.strptime(tracker.leases_open(conn, iid)[-1]["started"], "%Y-%m-%dT%H:%M:%S"))) * 1000
    for recv in ("", old):                                  # 기본 받는 세션(새 세대, 기록 없음)도 옛 세대도
        code, h = talkview.render_flow(conn, iid, sid=recv, token="t", agents=None, registry=reg)
        assert code == 200 and 'data-block="relay"' in h and 'data-lock=""' in h
        assert 'data-kind="relay"' in h and "2회차가 뜨는 중 — 발사 글을 읽은 뒤 보낸 글을 읽는다" in h
        sig = json.loads(unescape(re.match(r'<div class="sc-frag"[^>]* data-sig="([^"]*)"', h)[1]))     # #20026
        assert (sig["kind"], sig["row"], sig["tools"], "subs" in sig) == ("relay", started, [], False)
    assert 'data-kind="relay"' in talkview.tab_state(conn, iid, registry=reg, agents=None)
    # 새 세대가 첫 글을 읽으면 풀린다
    tk.transcript(tmp_path, monkeypatch, new, [td.turn_user("발사 글", "p1", ts=tk.z(70))])
    code, h = talkview.render_flow(conn, iid, sid=old, token="t", agents=None, registry=reg)
    assert code == 200 and 'data-block="relay"' not in h and 'data-kind="relay"' not in h
    assert 'data-kind="relay"' not in talkview.tab_state(conn, iid, registry=reg, agents=None)


def test_relay_does_not_touch_other_sessions(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, old, _new = _two_gens(conn)
    s3, b3 = tk.session(conn, iid, 30, n=3, origin="attach")
    tk.transcript(tmp_path, monkeypatch, s3, [td.turn_user("붙임", "p3", ts=tk.z(31))])
    code, h = talkview.render_flow(conn, iid, sid=s3, token="t", agents=None, registry=[])
    assert code == 200 and 'data-block="relay"' not in h


def test_gloss_while_relaying():
    lad = {"st": "recv"}
    assert "받아 둠 — 3회차가 읽기 시작하면 넘긴다" in sessionchat._gloss(lad, None, "relay", False, relay_n=3)
    assert "받아 둠" not in sessionchat._gloss(lad, None, "", False)
    ctx = sessionchat.LogCtx(iid=1, chats=[], lads={}, files={}, alive=None, keys=sessionchat._Keys(),
                             now_kind="relay", relay_n=3)
    assert ctx.around == "relay" and ctx.relay_n == 3
    assert sessionchat._now_html({"kind": "relay", "n": 4}).count("4회차가 뜨는 중") == 1


def test_received_text_on_the_new_generation_says_received(tmp_path, monkeypatch):
    """새 세대 실의 받은 글 줄 — 세션에 이미 넘어갔으니 인계 중에도 「받음」이다(이슈 #20705 상태 표)."""
    conn = tracker.connect()
    iid, old, new = _two_gens(conn)
    tk.chat(conn, iid, 80, new, "c1a2b3c4d", "넘길 글")
    mark = f"[관제소 이슈 #{iid} 대화 c1a2b3c4d · 사용자가 보냄 · 지금]\n넘길 글"
    tk.transcript(tmp_path, monkeypatch, new, [td.answer("뜨는 중", ts=tk.z(75)),
                                              td.queue_op("enqueue", mark, ts=tk.z(81))])
    ths = talkflow.threads(conn, iid)
    rel = talkview.relay_of(conn, iid, ths, registry=[])
    f = talkflow.build(conn, iid, frm=tk.loc(0), recv=new, relay=rel, registry=[sd.reg(sid=new, bg=new[:8])])
    assert f["relay"] is rel
    h = "".join(talkview.render_items(iid, f, token="t"))
    assert '<div class="sa-line">받음</div>' in h
