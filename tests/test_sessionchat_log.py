"""세션 대화 조각의 기록 줄(이슈 #2112 Task 6) — 턴 접기·사다리·도구 줄·열쇠와 지문."""
import re
import time

import pytest

import defaults
import sessionchat
import sessionchat_data as sd
import sessionctl
import sessionwake
import tracker
import transcript_data as td
from transcript_data import T


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


def _frag(conn, iid, status="idle"):
    reg = [] if status is None else [sd.reg(status=status)]
    return sessionchat.render_fragment(conn, iid, sd.SID, token="tok", agents=sd.live(status=status or "idle"),
                                       registry=reg, now=sd.NOW)[1]


def _mk(iid):
    return f"[관제소 이슈 #{iid} 대화 c1a2b3c4d · 사용자가 보냄 · 2026-09-30 11:30]\n글"


def test_log_rows_carry_keys_and_hashes_and_ladder_reaches_answered(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "글", [])
    sd.rows_file(tmp_path, monkeypatch, [
        td.queue_op("enqueue", _mk(iid), ts=T(2)), td.peer_turn(_mk(iid), "p1", 1, T(2)),
        td.tool_use("Bash", "t1", {"command": "sleep 8"}, ts=T(3)), td.tool_result("t1", ts=T(11)),
        td.answer("단계 1", ts=T(12)), td.turn_end(ts=T(20), ms=18000)])
    html = _frag(conn, iid)
    assert re.search(r'data-k="t:t1" data-h="[0-9a-f]{10}"', html) and 'data-k="m:c1a2b3c4d"' in html
    assert "턴 끝 · 18초 · 도구 1회" in html and "sleep 8" in html
    cls, line, icon = _look_of(html, "m:c1a2b3c4d")
    assert (cls, icon) == ("sa-line ok", "more") and line.startswith("답함")
    assert html == _frag(conn, iid)


def _look_of(html, key):
    """그 내 글 줄의 겉 → (상태 줄 class, 상태 줄 글, 그림). 상태 줄도 그림도 하나뿐이어야 한다(이슈 #20705)."""
    row = _bubble(html, key)
    line = re.findall(r'<div class="(sa-line[^"]*)">([^<]*)</div>', row)
    one = re.findall(r'class="sa-one" data-sa="([a-z]+)"', row)
    assert (len(line), len(one)) == (1, 1), (line, one)
    return (*line[0], one[0])


def _bubble(html, key):
    row = html[html.index(f'data-k="{key}"'):]
    return row[:row.index("data-k=", 10)] if "data-k=" in row[10:] else row


def test_ladder_stops_at_received_while_the_text_waits_in_the_queue(conn, tmp_path, monkeypatch):
    """세션 큐에 들어갔지만(enqueue) 아직 안 읽힌 글 — 산 세션이면 「받음」이다."""
    iid = sd.issue_with_session(conn)
    tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "글", [])
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=T(0)), td.tool_use("Bash", "t1", ts=T(1)),
                                         td.queue_op("enqueue", _mk(iid), ts=T(2))])
    html = _frag(conn, iid, "busy")
    assert _look_of(html, "m:c1a2b3c4d")[:2] == ("sa-line", "받음")
    assert "아직 안 읽었다. 다른 일은 계속한다" in html


def test_log_folds_nineteen_turns_and_counts_the_older(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [r for i in range(25) for r in (
        td.turn_user(f"일 {i}", f"p{i}", pi=i + 1, ts=T(i)), td.answer(f"답 {i}", ts=T(i)), td.turn_end(ts=T(i)))])
    html = _frag(conn, iid)
    assert html.count('<details class="turn"') == 19 and "앞 턴 5개는 전체 기록에서" in html and "답 24" in html


def test_gone_session_shows_lost_message_with_resend(conn, tmp_path, monkeypatch):
    """판 1 은 「다시 보내기」가 없었다 — 판 2 는 전달 안 됨 글에 [다시 보내기]를 단다(설계 5.8, 결정 23). 점 셋 메뉴에 있다."""
    iid = sd.issue_with_session(conn)
    tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "못 간 글", [])
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=T(0)), td.turn_end(ts=T(2)),
                                         td.queue_op("enqueue", _mk(iid), ts=T(3))])
    html = _frag(conn, iid, None)
    assert "전달 안 됨" in html and "세션이 이 글을 읽기 전에 멈췄다(" in html
    assert 'data-sa="resend"' in _bubble(html, "m:c1a2b3c4d")


def _hash_of(html, key):
    m = re.search(rf'data-k="{re.escape(key)}" data-h="([0-9a-f]{{10}})"', html)
    assert m, key
    return m.group(1)


def test_running_tool_hash_changes_when_it_ends(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    rows = [td.turn_user("일", "p1", ts=T(1)), td.tool_use("Bash", "t1", {"command": "sleep 8"}, ts=T(3))]
    sd.rows_file(tmp_path, monkeypatch, rows)
    running = _frag(conn, iid, "busy")
    tool = running[running.index('data-k="t:t1"'):]
    assert "도는 중" in tool[:tool.index('class="dur"') + 40]
    sd.rows_file(tmp_path, monkeypatch, rows + [td.tool_result("t1", ts=T(11))])
    done = _frag(conn, iid, "busy")
    assert _hash_of(running, "t:t1") != _hash_of(done, "t:t1")
    assert "도는 중" not in done


def test_open_tool_in_a_cut_turn_is_stopped_not_running(conn, tmp_path, monkeypatch):
    """R15 — 레지스트리와 기록이 어긋나면 레지스트리를 따른다. 산 행 없는 세션의 끝 행 없는 턴에 남은 열린 도구는
    도는 중이 아니라 「끊김」이다. 산 세션은 그대로 「도는 중」이다."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=T(1)),
                                         td.tool_use("Bash", "t1", {"command": "sleep 8"}, ts=T(3))])
    gone = _frag(conn, iid, None)
    assert "끊김" in gone and "턴이 끊겼다" in gone and "도는 중" not in gone
    assert '<span class="dur">끊김</span>' in gone and "ln tool run" not in gone
    busy = _frag(conn, iid, "busy")
    assert '<span class="dur">도는 중</span>' in busy and "끊김" not in busy
    assert _hash_of(gone, "t:t1") != _hash_of(busy, "t:t1")


def test_others_show_with_their_names(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [
        td.turn_user("A", "p1", pi=2, ti=2, ts=T(1)),
        td.peer_turn("옆에서 온 글", "p2", 1, T(2), origin={"from": "uds:/s/9.sock", "name": "옆 세션"})])
    html = _frag(conn, iid)
    assert "터미널에서 친 글" in html and "다른 세션이 보낸 글 · 옆 세션" in html and "옆에서 온 글" in html
    assert "Another Claude" not in html


def test_every_log_row_key_is_unique_even_when_turn_keys_repeat(conn, tmp_path, monkeypatch):
    """끝난 턴 뒤 고아 행마다 `tail` 턴이 서고, 같은 uuid 없는 글이 같은 시각에 여럿 온다(R10)."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [
        td.answer("a", ts=T(1)), td.turn_end(ts=T(2)), td.answer("b", ts=T(3)), td.turn_end(ts=T(4)),
        td.answer("c", ts=T(5)), td.answer("c2", ts=T(5))])
    html = _frag(conn, iid)
    keys = re.findall(r'data-k="([^"]+)"', html)
    assert len(keys) == len(set(keys))
    assert 'data-k="u:tail"' in html and 'data-k="u:tail~2"' in html


def _ladder_row(rows, created="2026-09-30T11:20:01", mode="socket"):
    """기록 행과 글 행 하나로 내 글 줄 HTML 을 그린다(로컬 11:20:01 = T(1)) — 사다리 「+초」 기준을 잰다(R28)."""
    import transcript
    c = {"id": 1, "mid": "c1a2b3c4d", "mode": mode, "created": created, "updated": created, "state": "sent",
         "text": "글", "fids": ""}
    lad = transcript.ladders(rows, [c], alive=True)["c1a2b3c4d"]
    return sessionchat._mine_html(7, c, lad, {}, key="m:c1a2b3c4d")


def _step_vals(html):
    """사다리 단계마다 (이름, 값) — 값이 없으면 ''."""
    lad = html[html.index('class="lad"'):html.index("</div>", html.index('class="lad"'))]
    return [(n, v.strip()) for n, v in re.findall(r'>(보냄|받음|읽음|답함)([^<]*)</span>', lad)]


def test_ladder_seconds_count_from_the_receive_not_the_truncated_created():
    """R28(I1) — 받음(enqueue, ms)이 있는 글은 「+초」를 받은 뒤로 센다. created 는 초 단위로 잘려 최대 1초 부푼다."""
    m = _mk(7)
    rows = [td.turn_user("발사", "p0", ts=T(0)), td.turn_end(ts=T(0)),
            td.queue_op("enqueue", m, ts="2026-09-30T02:20:01.600Z"),
            td.peer_turn(m, "p1", 1, "2026-09-30T02:20:01.700Z"), td.turn_end(ts="2026-09-30T02:20:04.600Z")]
    html = _ladder_row(rows)
    assert _step_vals(html) == [("보냄", ""), ("받음", ""), ("읽음", "+0.1초"), ("답함", "+3.0초")]
    assert "받은 뒤" in html and "보낸 뒤" not in html


def test_ladder_numbers_survive_a_send_that_crosses_a_second_boundary():
    """R28(I1) — enqueue 가 .9 초에 일어나고 행이 다음 초에 쓰이면 floor(created) 가 enqueue 보다 뒤다. 숫자가 비면 안 된다."""
    m = _mk(7)
    rows = [td.turn_user("발사", "p0", ts=T(0)), td.turn_end(ts=T(0)),
            td.queue_op("enqueue", m, ts="2026-09-30T02:20:01.900Z"),
            td.peer_turn(m, "p1", 1, "2026-09-30T02:20:01.990Z"), td.turn_end(ts="2026-09-30T02:20:04.900Z")]
    html = _ladder_row(rows, created="2026-09-30T11:20:02")
    assert _step_vals(html) == [("보냄", ""), ("받음", ""), ("읽음", "+0.1초"), ("답함", "+3.0초")]


def test_ladder_without_a_receive_counts_from_created_and_says_so():
    """R28(I1) — 받음이 없는 글(깨우기·꼬리 밖 enqueue)은 created 기준이고 뜻 글도 「보낸 뒤」다."""
    m = _mk(7)
    rows = [td.peer_turn(m, "p1", 1, T(3)), td.answer("첫 답", ts=T(5))]
    html = _ladder_row(rows)
    assert _step_vals(html) == [("보냄", ""), ("받음", ""), ("읽음", "+2.0초"), ("답함", "")]
    assert "보낸 뒤" in html and "받은 뒤" not in html
    assert "첫 답 보낸 뒤 <b>+4.0초</b>" in html


def test_live_session_turn_cut_by_terminal_escape_reads_as_cut(conn, tmp_path, monkeypatch):
    """R29(I2) — 산 세션(idle): Esc 행으로 선 턴의 내 글 상태는 「끊겼다」, 결과 없는 도구는 「끊김」, Esc 행은
    「발사 프롬프트」 줄이 아니고 턴 끝 줄은 「턴이 끊겼다」다."""
    iid = sd.issue_with_session(conn)
    tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "글", [])
    esc = {"type": "user", "timestamp": T(5), "uuid": "esc-1",
           "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}}
    head = [td.turn_user("발사", "p0", ts=T(0)), td.turn_end(ts=T(0)),
            td.queue_op("enqueue", _mk(iid), ts=T(2)), td.peer_turn(_mk(iid), "p1", 1, T(2)),
            td.tool_use("Bash", "t1", {"command": "sleep 8"}, ts=T(3))]
    sd.rows_file(tmp_path, monkeypatch, head + [esc])
    html = _frag(conn, iid)
    assert _look_of(html, "m:c1a2b3c4d") == ("sa-line", "끊겼다 · 답이 없다", "more")
    tool = html[html.index('data-k="t:t1"'):]
    assert '<span class="dur">끊김</span>' in tool[:tool.index("</div>") + 200] and "도는 중" not in html
    assert "Request interrupted" not in html and "턴이 끊겼다 · 도구 1회" in html
    assert "11:20:05 턴 끝 — 보내면 5초 뒤 읽는다" in html
    defaults.put(conn, "talk.hold_s", "0", "")
    assert "11:20:05 턴 끝 — 보내면 바로 읽는다" in _frag(conn, iid)               # 들고 있지 않으면 옛말 그대로다(이슈 #20705)


def test_live_session_turn_superseded_by_another_prompt_reads_as_cut(conn, tmp_path, monkeypatch):
    """R31 — 산 세션(idle): 끝 행 없이 다른 프롬프트가 다음 턴을 연 앞 턴의 내 글 상태는 「끊겼다」, 결과 없는
    도구는 「끊김」, 끝 줄은 「턴이 끊겼다 · 도구 1회」다."""
    iid = sd.issue_with_session(conn)
    tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "글", [])
    sd.rows_file(tmp_path, monkeypatch, [
        td.turn_user("발사", "p0", ts=T(0)), td.turn_end(ts=T(0)),
        td.queue_op("enqueue", _mk(iid), ts=T(2)), td.peer_turn(_mk(iid), "p1", 1, T(2)),
        td.tool_use("Bash", "t1", {"command": "sleep 8"}, ts=T(3)), td.turn_user("다음", "p2", pi=2, ts=T(6))])
    html = _frag(conn, iid)
    assert _look_of(html, "m:c1a2b3c4d") == ("sa-line", "끊겼다 · 답이 없다", "more")
    tool = html[html.index('data-k="t:t1"'):]
    assert '<span class="dur">끊김</span>' in tool[:tool.index("</div>") + 200] and "도는 중" not in html
    assert "턴이 끊겼다 · 도구 1회" in html


def test_bang_command_split_into_two_turns_gets_no_cut_end_line(conn, tmp_path, monkeypatch):
    """R31 — `!` 명령의 `<bash-input>` 행과 같은 `promptId` 의 `<bash-stdout>` 행이 턴을 둘로 갈라도 앞 턴은 끊긴 턴이
    아니다 — 「턴이 끊겼다」 끝 줄이 없다."""
    iid = sd.issue_with_session(conn)
    split = [{"type": "user", "timestamp": T(5), "uuid": "bi-1", "promptId": "pb",
              "message": {"role": "user", "content": "<bash-input>git push</bash-input>"}},
             {"type": "user", "timestamp": T(6), "uuid": "bo-1", "promptId": "pb", "turnPromptId": "pb",
              "message": {"role": "user", "content": "<bash-stdout>ok</bash-stdout>"}}]
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("발사", "p0", ts=T(0)), td.turn_end(ts=T(1))] + split
                 + [td.answer("밀었다", ts=T(7))])
    html = _frag(conn, iid)
    assert "턴이 끊겼다" not in html and "밀었다" in html


@pytest.mark.parametrize("said,line", [(True, "끊겼다"), (False, "끊겼다 · 답이 없다")], ids=["말한 뒤", "말 없이"])
def test_cut_turn_says_no_answer_only_when_the_session_said_nothing(conn, tmp_path, monkeypatch, said, line):
    """끊긴 턴의 글은 세션이 말한 뒤면 「끊겼다」, 말이 없었으면 「끊겼다 · 답이 없다」다(이슈 #20705)."""
    iid = sd.issue_with_session(conn)
    tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "글", [])
    esc = {"type": "user", "timestamp": T(5), "uuid": "esc-1",
           "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}}
    head = [td.turn_user("발사", "p0", ts=T(0)), td.turn_end(ts=T(0)),
            td.queue_op("enqueue", _mk(iid), ts=T(2)), td.peer_turn(_mk(iid), "p1", 1, T(2))]
    sd.rows_file(tmp_path, monkeypatch, head + ([td.answer("말", ts=T(4))] if said else []) + [esc])
    html = _frag(conn, iid)
    assert _look_of(html, "m:c1a2b3c4d") == ("sa-line", line, "more")


# ── 판 2 그리기(Task 9a) — 지금 줄 갈래·사다리 손잡이·턴 끝 이름·끄기 자료 ─────────────────────────────

def test_stop_buttons_follow_the_marker(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    rows = [td.turn_user("일", "p1", ts=T(1)), td.tool_use("Bash", "b", {"command": "sleep 8"}, ts=T(3))]
    sd.rows_file(tmp_path, monkeypatch, rows)
    assert 'data-act="stop"' in _frag(conn, iid, "busy")
    sessionctl.put_marker(sd.SID, 5, "p1", 0)
    html = _frag(conn, iid, "busy")
    assert "멈추는 중" in html and "Bash 가 끝나면 선다 — 세션은 산다" in html
    assert 'data-act="unstop"' in html and 'data-act="kill"' in html and 'data-act="stop"' not in html


def test_turn_end_names_console_stop_and_kill(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    rid = tracker.add_session_ctl(conn, iid, sd.SID, "stop", "p1")
    hit = {"type": "attachment", "timestamp": T(4), "attachment": {"type": "hook_stopped_continuation",
                                                                   "message": f"[관제소 멈춤 {rid}] x"}}
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=T(1)), td.answer("a", ts=T(2)), hit,
                                         td.turn_end(ts=T(4), ms=3000),
                                         td.turn_user("둘", "p2", pi=2, ts=T(5)), td.answer("b", ts=T(6))])
    tracker.add_session_ctl(conn, iid, sd.SID, "kill", "p2", detail='{"pid": 1, "unread": []}')
    html = _frag(conn, iid, None)
    assert "턴 멈춤 · 3.0초 · 도구 0회" in html and "세션 끔 · 도구 0회" in html


def test_ctl_by_turn_drops_failed_kills_and_blank_turns():
    """닿지 못한 끄기(`failed`)는 「세션 끔」이 아니고, 턴을 못 읽고 낸 요청(빈 promptId)은 어느 턴에도 안 붙는다."""
    rows = [{"kind": "kill", "turn_prompt_id": "p1", "state": "failed"},
            {"kind": "kill", "turn_prompt_id": "p2", "state": "asked"},
            {"kind": "stop", "turn_prompt_id": "", "state": "asked"},
            {"kind": "stop", "turn_prompt_id": "p3", "state": "cancelled", "updated": "2026-09-30T11:20:07"}]
    assert sessionchat._ctl_by_turn(rows) == {"stops": {"p3": [("cancelled", "2026-09-30T11:20:07")]}, "kills": {"p2"}}


def test_held_row_offers_withdraw_and_lost_offers_resend(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=T(0)), td.turn_end(ts=T(1))])
    tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "실패한 글", [], state="failed")
    tracker.add_session_chat(conn, iid, sd.SID, "c00000002", "resume", "들고 있는 글", [], state="held")
    monkeypatch.setattr(sessionwake, "running", lambda sid: True)
    html = _frag(conn, iid, "idle")
    assert _look_of(html, "m:c00000001") == ("sa-line bad", "전달 안 됨", "more") and 'data-sa="resend"' in _bubble(html, "m:c00000001")
    assert _look_of(html, "m:c00000002") == ("sa-line", "깨우는 중", "undo") and 'data-sa="resend"' not in _bubble(html, "m:c00000002")
    assert 'data-wait="1"' in _frag(conn, iid, None)                 # 산 행이 없어도 받아 둔 글이 있으면 기다린다


def test_a_gone_session_panel_waits_too(conn, tmp_path, monkeypatch):
    """합격 측정 D3 — 꺼진 세션의 패널도 기다리는 요청을 건다. 다른 패널·기기가 그 세션을 깨우면(행 waking·held·sent·failed)
    지켜보던 패널이 1초 안에 본다 — 5초 폴링(2.2~2.4초 늦음)이나 120초 뒤 멈춘 폴링(영영 안 봄)이 아니다. 상한(WAIT_MAX)과
    넘친 요청의 `data-wait="0"`, 팀 모드의 폴링은 그대로다."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=T(0)), td.turn_end(ts=T(1))])
    html = _frag(conn, iid, None)
    assert 'data-block="gone"' in html and 'data-live="0"' in html and 'data-wait="1"' in html
    assert 'data-wait="0"' in sessionchat.render_fragment(conn, iid, sd.SID, token="tok", agents=sd.live(), registry=[],
                                                          now=sd.NOW, can_wait=False)[1]


def test_resent_lost_row_says_so_instead_of_a_button(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=T(0)), td.turn_end(ts=T(1))])
    old = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "실패한 글", [], state="failed")
    tracker.add_session_chat(conn, iid, sd.SID, "c00000002", "socket", "실패한 글", [], resend_of=old)
    html = _frag(conn, iid, "idle")
    assert '<p class="sa-foot">아래에 다시 보냈다</p>' in html and 'data-sa="resend"' not in html


def test_stopped_turn_without_a_hook_row_says_the_press_came_before_a_quiet_end(conn, tmp_path, monkeypatch):
    """멈춤 요청 행이 있는 턴이 훅 멈춤 행 없이 끝나면 「멈춤을 누른 뒤 도구 없이 끝났다」 — 취소한 요청은 아니다."""
    iid = sd.issue_with_session(conn)
    tracker.add_session_ctl(conn, iid, sd.SID, "stop", "p1")
    rid = tracker.add_session_ctl(conn, iid, sd.SID, "stop", "p2")
    tracker.set_session_ctl(conn, rid, "cancelled")
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=T(1)), td.answer("a", ts=T(2)),
                                         td.turn_end(ts=T(3), ms=2000),
                                         td.turn_user("둘", "p2", pi=2, ts=T(4)), td.answer("b", ts=T(5)),
                                         td.turn_end(ts=T(6), ms=2000)])
    html = _frag(conn, iid, "idle")
    assert "턴 끝 · 2.0초 · 도구 0회 · 멈춤을 누른 뒤 도구 없이 끝났다" in html
    assert html.count("멈춤을 누른 뒤") == 1


def test_background_task_end_opens_a_turn_with_one_line(conn, tmp_path, monkeypatch):
    """백그라운드 작업이 끝나 저절로 연 턴은 한 줄로 시작한다. 낱말은 작업 줄과 같다(이슈 #20124 판단 17)."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("<task-notification>x", "p1", kind="task-notification", ts=T(1)),
                                         td.answer("a", ts=T(2)), td.turn_end(ts=T(3), ms=2000)])
    html = _frag(conn, iid)
    assert '<span class="meta">백그라운드 작업 끝 알림</span>' in html and "배경 작업" not in html and "task-notification" not in html


@pytest.mark.parametrize("state, updated, note", [
    ("asked", "2026-09-30T11:20:02", True),        # 표식이 아직 서 있다 — 누른 뒤 도구 없이 끝났다
    ("cleared", "2026-09-30T11:20:07", True),      # 턴이 끝난 뒤에 풀렸다(다음 글을 보냈다) — 그 턴 안엔 표식이 있었다
    ("cleared", "2026-09-30T11:20:03", False),     # 턴 중에 풀렸다(풀림 1 — 고침 글이 흡수돼 도구가 돌았다)
    ("failed", "2026-09-30T11:20:02", False),      # 표식을 못 썼다 — 멈춤이 걸린 적이 없다
    ("cancelled", "2026-09-30T11:20:07", False)])
def test_stop_note_counts_asked_and_late_cleared_rows_only(conn, tmp_path, monkeypatch, state, updated, note):
    """R7(9a 리뷰 Important 1) — 「멈춤을 누른 뒤 도구 없이 끝났다」는 `asked` 행, 그 턴 끝 시각 뒤에 `updated` 가 선
    `cleared` 행만 센다. `failed` 는 세지 않는다. 턴 끝은 T(5)(로컬 11:20:05)이고 도구 하나가 돌았다."""
    iid = sd.issue_with_session(conn)
    rid = tracker.add_session_ctl(conn, iid, sd.SID, "stop", "p1")
    conn.execute("UPDATE session_ctl SET state=?, updated=? WHERE id=?", (state, updated, rid))
    conn.commit()
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=T(1)),
                                         td.tool_use("Bash", "b", {"command": "ls"}, ts=T(2)),
                                         td.tool_result("b", ts=T(3)), td.turn_end(ts=T(5), ms=4000)])
    html = _frag(conn, iid, "idle")
    assert "턴 끝 · 4.0초 · 도구 1회" in html
    assert ("멈춤을 누른 뒤 도구 없이 끝났다" in html) is note


def _at(html, key):
    i = html.find(f'data-k="{key}"')
    assert i >= 0, key
    return i


def test_resent_lost_row_sits_right_before_its_copy(conn, tmp_path, monkeypatch):
    """9a 리뷰 Important 2 — 다시 보낸 옛 행(「아래에 다시 보냈다」)은 끝 턴 뒤가 아니라 제 사본 바로 앞이다. 사본이
    다음 턴에 읽혔으면 그 턴 안, 사본 앞이다. 다시 안 보낸 전달 안 됨 글만 끝 턴 뒤에 남는다(손잡이 그대로)."""
    iid = sd.issue_with_session(conn)
    old = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "실패한 글", [], state="failed")
    tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "실패한 글", [], resend_of=old)
    tracker.add_session_chat(conn, iid, sd.SID, "c00000009", "socket", "또 실패", [], state="failed")
    sd.rows_file(tmp_path, monkeypatch, [
        td.turn_user("일", "p0", ts=T(0)), td.answer("a", ts=T(0)), td.turn_end(ts=T(1)),
        td.queue_op("enqueue", _mk(iid), ts=T(2)), td.peer_turn(_mk(iid), "p1", 1, T(2)),
        td.answer("받았다", ts=T(3)), td.turn_end(ts=T(4))])
    html = _frag(conn, iid, "idle")
    o, c, e, other = _at(html, "m:c00000001"), _at(html, "m:c1a2b3c4d"), _at(html, "e:p1"), _at(html, "m:c00000009")
    assert c < e and o < c and html[o:c].count('class="ln ') == 1      # 옛 행과 사본 사이에 다른 줄이 없다
    assert e < other and 'data-sa="resend"' in _bubble(html, "m:c00000009")
    assert html.count('data-k="m:c00000001"') == 1


def test_resent_rows_do_not_keep_a_gone_sessions_last_turn_open(conn, tmp_path, monkeypatch):
    """다시 보낸 옛 행은 「답을 못 받은 내 글」이 아니다 — 종료된 세션의 끝 턴을 펴 두지 않는다."""
    iid = sd.issue_with_session(conn)
    old = tracker.add_session_chat(conn, iid, sd.SID, "c00000001", "socket", "실패한 글", [], state="failed")
    tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "실패한 글", [], resend_of=old)
    sd.rows_file(tmp_path, monkeypatch, [
        td.turn_user("일", "p0", ts=T(0)), td.answer("a", ts=T(0)), td.turn_end(ts=T(1)),
        td.queue_op("enqueue", _mk(iid), ts=T(2)), td.peer_turn(_mk(iid), "p1", 1, T(2)),
        td.answer("받았다", ts=T(3)), td.turn_end(ts=T(4))])
    html = _frag(conn, iid, None)
    assert 'data-k="u:p1"' in html and _at(html, "m:c00000001") < _at(html, "m:c1a2b3c4d")


def test_cancelled_row_is_not_drawn_and_does_not_open_the_last_turn(conn, tmp_path, monkeypatch):
    """취소한 글(`withdrawn`)은 안 그리고, 읽기 전 글로도 안 쳐서 종료된 세션의 끝 턴을 펴지 않는다(이슈 #20705)."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=T(0)), td.answer("a", ts=T(0)),
                                         td.turn_end(ts=T(1))])
    cid = tracker.add_session_chat(conn, iid, sd.SID, "c00000003", "resume", "거둔 글", [], state="held")
    tracker.set_session_chat_state(conn, cid, "withdrawn", only_from="held")
    html = _frag(conn, iid, None)
    assert "거둔 글" not in html and 'data-k="u:' in html


def test_waking_row_and_now_line_count_up_from_the_row_created(conn, tmp_path, monkeypatch):
    """깨우는 중 — 지금 줄이 행 `created` 를 `data-t0` 로 싣고 글은 비운다(R20). 말풍선은 「깨우는 중」 한 줄이다."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=T(0)), td.turn_end(ts=T(1))])
    tracker.add_session_chat(conn, iid, sd.SID, "c00000004", "resume", "깨우는 글", [], state="waking")
    created = tracker.session_chats(conn, iid, sd.SID)[0]["created"]
    t0 = int(time.mktime(time.strptime(created, "%Y-%m-%dT%H:%M:%S")) * 1000)
    tick = f'<b data-t0="{t0}" data-tk="up" aria-live="off"></b> 지남'
    monkeypatch.setattr(sessionwake, "running", lambda sid: True)
    monkeypatch.setitem(sessionchat._waking, sd.SID, float("inf"))      # 보내기가 잡은 깨우기 자리(일이 끝날 때 놓는다)
    html = _frag(conn, iid, None)
    assert 'data-block="waking"' in html and "깨우는 중" in html and "뜬 뒤 30초쯤 지나야 글을 읽는다" in html
    assert html.count(tick) == 1 and _look_of(html, "m:c00000004") == ("sa-line", "깨우는 중", "stop")
    assert 'data-wait="1"' in html
    monkeypatch.setattr(sessionwake, "running", lambda sid: False)
    assert 'data-block="gone"' in _frag(conn, iid, None)


def test_woken_session_keeps_waking_and_the_killed_tool_stays_cut_until_it_reads(conn, tmp_path, monkeypatch):
    """D7(확인 1회차 4번) — 도는 Bash 를 끈 세션을 글로 깨우면, 등록부에 다시 서서(busy) 행이 `sent` 가 된 뒤에도 그 글을
    읽기 전까지 지금 줄은 「깨우는 중」이고, 끈 Bash 는 「끊김」이며, 글 상태도 「깨우는 중」이다."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=T(0)),
                                         td.tool_use("Bash", "b", {"command": "timeout 45 tail -f /dev/null"}, ts=T(1)),
                                         td.cost_state(), td.cost_state()])
    cid = tracker.add_session_chat(conn, iid, sd.SID, "c00000005", "resume", "깨우는 글", [], state="waking")
    tracker.set_session_chat_state(conn, cid, "sent", only_from="waking")
    created = tracker.session_chats(conn, iid, sd.SID)[0]["created"]
    t0 = int(time.mktime(time.strptime(created, "%Y-%m-%dT%H:%M:%S")) * 1000)
    tick = f'<b data-t0="{t0}" data-tk="up" aria-live="off"></b> 지남'
    monkeypatch.setattr(sessionwake, "running", lambda sid: True)     # 넘기기 일이 첫 글 읽힘을 기다린다
    html = _frag(conn, iid, "busy")
    assert 'data-block="waking"' in html and "도는 중" not in html and "끊김" in html
    assert tick in html and _look_of(html, "m:c00000005") == ("sa-line", "깨우는 중", "stop")
    monkeypatch.setattr(sessionwake, "running", lambda sid: False)    # 일이 없으면 판 1 판정(받음)으로 떨어진다
    html = _frag(conn, iid, "busy")
    assert 'data-block="busy"' in html and "도는 중" not in html and "끊김" in html


def test_kill_and_stopped_now_lines(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.turn_user("일", "p1", ts=T(1)), td.answer("a", ts=T(2)),
                                         td.turn_end(ts=T(3))])
    sessionctl.put_marker(sd.SID, 5, "p1", 0)
    idle = _frag(conn, iid, "idle")
    mid = idle[idle.index('class="sc-mid"'):]
    assert "11:20:03 멈춤으로 섰다 — 보내면 이어 간다" in mid and "data-act=" not in mid
    sessionctl.drop_marker(sd.SID)
    tracker.add_session_ctl(conn, iid, sd.SID, "kill", "p1", detail='{"pid": 4242, "unread": []}')
    kill = _frag(conn, iid, "busy")
    mid = kill[kill.index('class="sc-mid"'):]
    assert "끄는 중" in mid and "세션을 끄는 중 — 2초쯤 걸린다" in mid and "data-act=" not in mid


def _killdata(html):
    import html as h
    import json
    m = re.search(r'<span class="sc-killdata" hidden data-unread="([^"]*)" data-tool="([^"]*)" data-gate="([01])">',
                  html)
    assert m, "sc-killdata"
    return json.loads(h.unescape(m.group(1))), h.unescape(m.group(2)), m.group(3)


def test_kill_data_lists_unread_queue_and_held_rows_inside_the_mid_fingerprint(conn, tmp_path, monkeypatch):
    """끄기 확인 칸 자료 — 큐에 남은 글(표지 글은 본문 앞 40자, 다른 세션 글은 보낸 쪽 이름 `who`, F16)과 관제소가
    들고 있는 글. 백그라운드 작업 끝 알림(`<task-notification>`)은 사람 글이 아니라 세지 않는다(Task 5 넘김)."""
    iid = sd.issue_with_session(conn)
    peer = '<cross-session-message from="uds:/x.sock" from-name="옆 세션">옆에서 온 글</cross-session-message>'
    sd.rows_file(tmp_path, monkeypatch, [
        td.turn_user("일", "p1", ts=T(1)), td.tool_use("Bash", "b", {"command": "sleep 8"}, ts=T(2)),
        td.queue_op("enqueue", _mk(iid), ts=T(3)), td.queue_op("enqueue", peer, ts=T(4)),
        td.queue_op("enqueue", "<task-notification>\n<task-id>x</task-id>", ts=T(5))])
    tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "글", [])
    tracker.add_session_chat(conn, iid, sd.SID, "c00000005", "resume", "들고 있는 " + "긴" * 50, [], state="held")
    html = _frag(conn, iid, "busy")
    unread, tool, gate = _killdata(html)
    assert [(u["mid"], u["who"], u["text"]) for u in unread] == [
        ("c1a2b3c4d", "", "글"), ("", "옆 세션", "옆에서 온 글"), ("c00000005", "", ("들고 있는 " + "긴" * 50)[:40])]
    assert (tool, gate) == ("Bash", "0")
    mid = html[html.index('class="sc-mid"'):]
    assert "sc-killdata" in mid[:mid.index('class="sc-subx"')]
    sessionctl.put_marker(sd.SID, 5, "p1", 0)
    (tmp_path / "session-ctl" / sd.SID / "cap").write_text("1\n")
    again = _frag(conn, iid, "busy")
    assert _killdata(again)[2] == "1" and _hash_of(again, "mid") != _hash_of(html, "mid")




@pytest.mark.parametrize("status", ["idle", None])
def test_driver_note_stands_alone_after_the_turn_end(conn, tmp_path, monkeypatch, status):
    """끝난 턴 뒤 구동기의 말(이슈 #20637)은 제 줄만 선다. 끝 줄을 더 내지 않고, 내려간 세션에서도 끊긴 턴이 아니다."""
    iid = sd.issue_with_session(conn)
    turn = [td.turn_user("발사", "p1", ts=T(0)), td.answer("답이다", ts=T(1)), td.turn_end(ts=T(2), ms=2000)]
    sd.rows_file(tmp_path, monkeypatch, [*turn, td.driver_note("돌던 명령을 끝냈다", T(5))])
    html = _frag(conn, iid, status)
    assert html.count("턴 끝 · ") == 1 and "턴이 끊겼다" not in html
    assert html.index("답이다") < html.index("턴 끝 · ") < html.index("돌던 명령을 끝냈다")
    sd.rows_file(tmp_path, monkeypatch, [td.driver_note("돌던 명령을 끝냈다", T(5))])
    html = _frag(conn, iid, status)
    assert "돌던 명령을 끝냈다" in html and "턴 끝 · " not in html and "턴이 끊겼다" not in html
