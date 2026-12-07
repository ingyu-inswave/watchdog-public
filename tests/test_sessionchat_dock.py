# tests/test_sessionchat_dock.py
"""세션 대화 붙박이(이슈 #2112 Task 7) — 지금 줄·질문 카드·권한 요청 보기·다른 세션 기다림."""
import html as H
import json

import pytest

import sessionchat
import sessionchat_data as sd
import tracker
import transcript
import transcript_data as td
from transcript_data import T

ASK = {"questions": [{"header": "A/B 선택", "question": "A와 B 중?", "multiSelect": False,
                      "options": [{"label": "A (Recommended)", "description": "a"}, {"label": "\U0001F534 B", "description": "b"}]}]}


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


def _frag(conn, iid, rows, tmp_path, monkeypatch, status="busy", reg=None):
    sd.rows_file(tmp_path, monkeypatch, rows)
    return sessionchat.render_fragment(conn, iid, sd.SID, token="tok", agents=sd.live(status=status),
                                       registry=reg or [sd.reg(status=status)], now=sd.NOW)[1]


def _mid(html):
    return html[html.index('class="sc-mid"'):]


def _perm(conn, *, sid=sd.SID, tool="Bash", inp=None, command="rm -rf /tmp/x", state="pending",
          created="2026-09-30T11:20:04", expires="2026-09-30T11:50:04", key="h", can_answer=0, reason="",
          answers="", answered_ua="", answered_at=None):
    conn.execute("INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, tool_name, tool_input, command, state,"
                 " can_answer, reason, answers, answered_ua, answered_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (key, created, expires, sid, tool, json.dumps(inp or {}), command, state, can_answer, reason, answers,
                  answered_ua, answered_at))
    return conn.execute("SELECT MAX(id) FROM perm_ask").fetchone()[0]


def test_hook_card_is_answerable(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    _perm(conn, tool="AskUserQuestion", inp=ASK, command="", can_answer=1)
    html = _frag(conn, iid, [td.tool_use("AskUserQuestion", "q1", ASK, ts=T(3))], tmp_path, monkeypatch, status="waiting")
    assert 'value="A (Recommended)" disabled' not in html and 'value="__other"' in html
    assert 'data-act="answer"' in html and "답 보내기" in html and "<b>A</b>" in html
    assert "질문 카드 · A/B 선택" in html and ">추천<" in html and ">비추천<" in html and "<b>B</b>" in html
    mid = _mid(html)
    assert '<button class="btn pri" type="button" data-act="answer" disabled>' in mid      # 고르기 전엔 닫혀 있다
    assert "보기를 고르면 「답 보내기」가 열린다" in mid and "답하기</a>" not in mid           # 터미널 길은 팀 모드만
    assert '<input class="other" type="text" maxlength="500" aria-label="다른 답" data-q="0" hidden>' in mid
    assert "하나도 안 고름" not in mid                                                      # 하나 고름 물음엔 없다
    assert sessionchat.CARD_NOTE_NOHOOK not in mid and sessionchat.CARD_NOTE_LATE not in mid
    assert 'class="cq" data-tid="c:q1"' in mid and 'class="now' not in mid                # 카드가 지금 줄 자리를 차지한다


def test_nohook_card_offers_kill_answer_and_late_card_stays(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    open_card = [td.tool_use("AskUserQuestion", "q1", ASK, ts=T(3))]
    html = _frag(conn, iid, open_card, tmp_path, monkeypatch, status="waiting")
    assert sessionchat.CARD_NOTE_NOHOOK in html and 'data-act="answer-kill"' in html
    _perm(conn, tool="AskUserQuestion", inp=ASK, command="", can_answer=1, state="expired")
    denied = open_card + [td.tool_result("q1", "The user has not answered…", ts=T(5), error=True), td.answer("답을 기다린다", ts=T(6)),
                          td.turn_end(ts=T(6))]
    html = _frag(conn, iid, denied, tmp_path, monkeypatch, status="idle")
    assert sessionchat.CARD_NOTE_LATE in html and "답을 새 글로 보내기" in html


def test_nohook_card_button_is_risk_and_closed(conn, tmp_path, monkeypatch):
    """훅 행이 없는 카드(F8 — `permask.card_of` 행 없음)는 붉은 테두리 [끄고 답 보내기] 하나다. 답을 받는 표지가 없는
    질문 행(can_answer=0)도 그 카드의 행이 아니다 — 끄고 답 보내기 라우트와 같은 규칙이다."""
    iid = sd.issue_with_session(conn)
    _perm(conn, tool="AskUserQuestion", inp=ASK, command="")                           # can_answer=0
    mid = _mid(_frag(conn, iid, [td.tool_use("AskUserQuestion", "q1", ASK, ts=T(3))], tmp_path, monkeypatch,
                     status="waiting"))
    assert '<button class="btn risk danger" type="button" data-act="answer-kill" disabled' in mid and "끄고 답 보내기" in mid
    assert 'data-act="answer"' not in mid and 'class="due' not in mid
    assert 'value="A (Recommended)" disabled' not in mid and 'value="__other"' in mid


def test_open_card_past_its_deadline_answers_as_a_new_message(conn, tmp_path, monkeypatch):
    """마감이 지났는데 훅이 아직 `/expire` 를 안 친 행(pending, expires 지남)도 「지금 본 상태」는 expired 다 — 늦은 카드다.
    터미널에서 답해 닫힌 행(사유 `TERMINAL_REASON`)은 늦은 카드가 아니다."""
    import permask
    iid = sd.issue_with_session(conn)
    _perm(conn, tool="AskUserQuestion", inp=ASK, command="", can_answer=1, created="2026-09-25T20:20:04",
          expires="2026-09-25T20:30:00")
    rows = [td.tool_use("AskUserQuestion", "q1", ASK, ts="2026-09-25T11:20:03.000Z")]
    mid = _mid(_frag(conn, iid, rows, tmp_path, monkeypatch, status="waiting"))
    assert 'class="cq late"' in mid and sessionchat.CARD_NOTE_LATE in mid and "답을 새 글로 보내기" in mid
    assert 'data-act="answer"' in mid and "<b>마감 지남</b>" in mid
    conn.execute("UPDATE perm_ask SET state='expired', reason=?", (permask.TERMINAL_REASON,))
    mid = _mid(_frag(conn, iid, rows, tmp_path, monkeypatch, status="waiting"))
    assert sessionchat.CARD_NOTE_LATE not in mid and "답을 새 글로 보내기" not in mid


def test_terminal_answer_at_the_deadline_is_answered_not_late(conn, tmp_path, monkeypatch):
    """합격 측정 D2 — 마감 순간 터미널 답: 훅은 행을 사유 없는 마감(`expired`)으로 닫았는데 세션은 터미널 답을 썼다(도구 결과가
    마감 deny 가 아니라 답이다). 늦은 카드를 세우면 「답을 새 글로 보내기」가 같은 답을 또 보낸다 — 답한 카드다. 마감 deny
    (`is_error`)로 닫힌 카드만 늦은 카드다(R8 그대로)."""
    iid = sd.issue_with_session(conn)
    _perm(conn, tool="AskUserQuestion", inp=ASK, command="", can_answer=1, state="expired")
    answered = [td.tool_use("AskUserQuestion", "q1", ASK, ts=T(3)),
                td.tool_result("q1", 'Your questions have been answered: "A와 B 중?"="B".', ts=T(5)),
                td.answer("B 로 간다", ts=T(6)), td.turn_end(ts=T(6))]
    mid = _mid(_frag(conn, iid, answered, tmp_path, monkeypatch, status="idle"))
    assert 'class="cq' not in mid and "답을 새 글로 보내기" not in mid and 'data-kind="idle"' in mid
    denied = answered[:1] + [td.tool_result("q1", "deadline", ts=T(5), error=True)] + answered[2:]
    assert 'class="cq late"' in _mid(_frag(conn, iid, denied, tmp_path, monkeypatch, status="idle"))


def test_late_card_comes_down_on_answer_new_turn_or_gone(conn, tmp_path, monkeypatch):
    """결정 19 — 시간이 지났다는 것만으로는 내리지 않는다. 내리는 때는 셋: 답했을 때(늦은 답이 행을 잡았다 —
    `answered_ua='panel-msg'`), 세션이 새 턴을 열었을 때, 세션이 꺼졌을 때. 터미널에서 답해 닫힌 행은 늦은 카드가 아니다."""
    import permask
    iid = sd.issue_with_session(conn)
    rid = _perm(conn, tool="AskUserQuestion", inp=ASK, command="", can_answer=1, state="expired")
    denied = [td.tool_use("AskUserQuestion", "q1", ASK, ts=T(3)), td.tool_result("q1", "deadline", ts=T(5), error=True),
              td.answer("답을 기다린다", ts=T(6)), td.turn_end(ts=T(6))]
    late = _mid(_frag(conn, iid, denied, tmp_path, monkeypatch, status="idle"))
    assert 'class="cq late" data-tid="c:q1"' in late and "<b>마감 지남</b>" in late and 'class="now' not in late
    later = _mid(sessionchat.render_fragment(conn, iid, sd.SID, token="tok", agents=sd.live(status="idle"),
                                             registry=[sd.reg(status="idle")], now=sd.NOW + 30 * 86400)[1])
    assert 'class="cq late"' in later                                                   # 시간만으로는 안 내린다
    gone = _mid(sessionchat.render_fragment(conn, iid, sd.SID, token="tok", agents=sd.live(status="idle"),
                                            registry=[], now=sd.NOW)[1])                  # 등록부에 산 행 없음
    assert 'class="cq' not in gone and 'data-kind="gone"' in gone
    turn = denied + [td.turn_user("다른 일", "p2", ts=T(8)), td.answer("네", ts=T(9))]
    assert 'class="cq' not in _mid(_frag(conn, iid, turn, tmp_path, monkeypatch, status="idle"))
    # 늦은 답이 행을 잡았다(Task 7 R6 — 행은 expired 그대로, answers 가 섰다) — 답한 카드라 내린다
    conn.execute("UPDATE perm_ask SET answers=?, answered_ua='panel-msg' WHERE id=?",
                 (json.dumps({"A와 B 중?": "B"}, ensure_ascii=False), rid))
    assert 'class="cq' not in _mid(_frag(conn, iid, denied, tmp_path, monkeypatch, status="idle"))
    conn.execute("UPDATE perm_ask SET answers='', answered_ua='', reason=? WHERE id=?", (permask.TERMINAL_REASON, rid))
    assert 'class="cq' not in _mid(_frag(conn, iid, denied, tmp_path, monkeypatch, status="idle"))


def _denied_late(conn):
    _perm(conn, tool="AskUserQuestion", inp=ASK, command="", can_answer=1, state="expired")
    return [td.tool_use("AskUserQuestion", "q1", ASK, ts=T(3)), td.tool_result("q1", "deadline", ts=T(5), error=True),
            td.answer("답을 기다린다", ts=T(6)), td.turn_end(ts=T(6))]


def test_late_card_yields_to_waking(conn, tmp_path, monkeypatch):
    """R8 (리뷰 I1) — 늦은 카드는 꺼진 세션(gone·new)과 「깨우는 중」에 서지 않는다. 끈 뒤 내려간 카드가 작성칸 글로 깨우는
    동안 되살아나 지금 줄을 가리면, 뜬 세션이 새 턴을 열 때까지 「답을 새 글로 보내기」가 산 단추로 선다."""
    import sessionwake
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, _denied_late(conn))
    tracker.add_session_chat(conn, iid, sd.SID, "c00000004", "resume", "깨우는 글", [], state="waking")
    monkeypatch.setattr(sessionwake, "running", lambda sid: True)
    monkeypatch.setitem(sessionchat._waking, sd.SID, float("inf"))
    html = sessionchat.render_fragment(conn, iid, sd.SID, token="tok", agents=sd.live(status="idle"),
                                       registry=[], now=sd.NOW)[1]
    mid = _mid(html)
    assert 'data-block="waking"' in html and 'data-kind="waking"' in mid and 'class="cq' not in mid


def test_late_card_yields_to_killing(conn, tmp_path, monkeypatch):
    """R8 (리뷰 I1) — 「끄는 중」(끄기 요청 뒤 산 행이 아직 있다)에도 늦은 카드는 지금 줄을 가리지 않는다."""
    iid = sd.issue_with_session(conn)
    rows = _denied_late(conn)
    assert 'class="cq late"' in _mid(_frag(conn, iid, rows, tmp_path, monkeypatch, status="idle"))
    tracker.add_session_ctl(conn, iid, sd.SID, "kill", "", detail='{"pid": 4242, "unread": []}')
    mid = _mid(_frag(conn, iid, rows, tmp_path, monkeypatch, status="idle"))
    assert "끄는 중" in mid and 'class="cq' not in mid


@pytest.mark.parametrize("nl", [{"kind": "gone", "at": 0}, {"kind": "new"}, {"kind": "waking", "at": 0},
                                {"kind": "busy", "sub": "kill", "tool": None, "turn_t0": None}])
def test_render_mid_keeps_the_now_line_over_a_late_card(conn, nl):
    """R8 — `render_mid` 계약: 꺼진 세션·새 세션·깨우는 중·끄는 중에는 늦은 카드를 받아도 지금 줄을 그린다(새 세션은 기록이 없어
    조각에서는 늦은 카드가 생기지 않는다 — 계약을 직접 잰다)."""
    tool = {"id": "q1", "input": ASK, "ts": T(3), "end_ts": T(5)}
    row = {"tool_name": "AskUserQuestion", "state": "expired", "expires_at": "2026-09-30T11:50:04"}
    mid = sessionchat.render_mid(conn, nl, prow=None, now=sd.NOW, keys=sessionchat._Keys(), late=(tool, row))
    assert 'class="cq' not in mid and f'data-kind="{nl["kind"]}"' in mid
    assert 'class="cq late"' in sessionchat.render_mid(conn, {"kind": "idle"}, prow=None, now=sd.NOW,
                                                         keys=sessionchat._Keys(), late=(tool, row))


def test_esc_closed_card_is_not_a_late_card(conn, tmp_path, monkeypatch):
    """늦은 카드는 결과 있는 카드(마감 deny 로 닫혔다)뿐이다 — 터미널 Esc 로 끊긴 카드는 행이 마감으로 expired 여도 사람이
    터미널에서 그 카드를 넘겼다. `card_of` 는 끊긴 카드도 닫힌 카드로 내지만 붙박이는 남기지 않는다."""
    iid = sd.issue_with_session(conn)
    _perm(conn, tool="AskUserQuestion", inp=ASK, command="", can_answer=1, state="expired")
    esc = [td.tool_use("AskUserQuestion", "q1", ASK, ts=T(3)),
           td.tool_result("q1", "[Request interrupted by user for tool use]", ts=T(5)),
           td.user("[Request interrupted by user for tool use]", ts=T(5))]
    mid = _mid(_frag(conn, iid, esc, tmp_path, monkeypatch, status="idle"))
    assert 'class="cq' not in mid and 'data-kind="idle"' in mid


def test_open_card_with_unknown_state_is_not_pinned_late(conn, tmp_path, monkeypatch):
    """등록부를 못 읽은 회차(지금 줄 「상태 모름」)에 열린 카드는 늦은 카드로 서지 않는다 — 늦은 카드는 결과 있는 카드뿐이다."""
    iid = sd.issue_with_session(conn)
    _perm(conn, tool="AskUserQuestion", inp=ASK, command="", can_answer=1, state="expired")
    sd.rows_file(tmp_path, monkeypatch, [td.tool_use("AskUserQuestion", "q1", ASK, ts=T(3))])
    mid = _mid(sessionchat.render_fragment(conn, iid, sd.SID, token="tok", agents=sd.live(status="waiting"),
                                           registry=None, now=sd.NOW)[1])
    assert 'data-kind="unknown"' in mid and 'class="cq' not in mid


def test_claimed_open_card_reads_as_answered(conn, tmp_path, monkeypatch):
    """Task 7 넘김 — 늦은 답이 마감 지난 pending 행을 잡으면(행은 아직 pending 꼴, answers 섬) 카드는 답한 카드다:
    「답을 새 글로 보내기」를 다시 내지 않고 보낸 시각을 적는다. answers 만 보고 「답함」이라 하지 않는다 — 판정은
    지금 본 상태(expired) + `answered_ua='panel-msg'` 이다."""
    iid = sd.issue_with_session(conn)
    rows = [td.tool_use("AskUserQuestion", "q1", ASK, ts="2026-09-25T11:20:03.000Z")]
    _perm(conn, tool="AskUserQuestion", inp=ASK, command="", can_answer=1, created="2026-09-25T20:20:04",
          expires="2026-09-25T20:30:00", answers=json.dumps({"A와 B 중?": "B"}, ensure_ascii=False),
          answered_ua="panel-msg", answered_at="2026-09-25T20:30:02")
    mid = _mid(_frag(conn, iid, rows, tmp_path, monkeypatch, status="waiting"))
    assert "답을 새 글로 보내기" not in mid and 'data-act="answer' not in mid
    assert "20:30:02 에 답을 새 글로 보냈다" in mid and 'value="__other" disabled' in mid


def test_multi_select_card_has_none_option(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    ask = {"questions": [
        {"header": "고칠 곳", "question": "어디를 고칠까?", "multiSelect": True,
         "options": [{"label": "화면", "description": "a"}, {"label": "서버", "description": "b"}]},
        {"header": "", "question": "언제?", "multiSelect": False,
         "options": [{"label": "지금", "description": ""}, {"label": "나중", "description": ""}]}]}
    _perm(conn, tool="AskUserQuestion", inp=ask, command="", can_answer=1)
    mid = _mid(_frag(conn, iid, [td.tool_use("AskUserQuestion", "q1", ask, ts=T(3))], tmp_path, monkeypatch,
                     status="waiting"))
    assert mid.count('value="__none"') == 1 and "하나도 안 고름" in mid
    none = mid.index('value="__none"')
    assert mid.index('value="서버"') < none < mid.index('value="__other"')           # 여러 개 고름의 끝, 「다른 답」 앞
    assert '<input type="checkbox" name="cq-q1-0" data-q="0" value="__none">' in mid
    assert mid.count('value="__other"') == 2 and 'name="cq-q1-1" data-q="1" value="__other"' in mid
    assert '<div class="qtabs" role="tablist"' in mid and 'data-qi="1" hidden' in mid
    assert "보기에 없는 답을 쓴다 — 고른 보기와 함께 간다" in mid


def test_card_head_drops_the_separator_without_a_header():
    tool = {"id": "q9", "input": {"questions": [{"header": "", "question": "", "options": []}]}}
    html = sessionchat._card_html(tool, None, now=sd.NOW, mode="nohook")
    assert '<span class="h2">질문 카드</span>' in html and "질문 카드 · " not in html


def test_panel_has_note_confirm_and_unfold_slots(conn, monkeypatch):
    """붙박이 자리(결정 59·21·17) — 알림 줄·끄기 확인 칸은 지금 줄 자리 앞, 접힌 작성칸 단추는 폼 앞. 처음엔 비었다.
    붙박이는 대화 면 바닥 칸이다(이슈 #2245 — 옛 정보 면 패널에서 옮겼다)."""
    import commits
    import talkview
    iid = sd.issue_with_session(conn)
    conn.commit()
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    _code, html = talkview.render_page("tok", iid, agents=sd.live(), registry=None)
    dock = html[html.index('<div class="sc-dockwrap">'):]
    assert (dock.index('<div class="sc-noteslot"></div>') < dock.index('<div class="sc-confirmslot"></div>')
            < dock.index('<div class="sc-midslot">'))
    unfold = '<button type="button" class="sc-unfold" data-act="unfold" hidden></button>'
    assert dock.index('<div class="sc-subslot">') < dock.index(unfold) < dock.index("<form ")


def test_card_due_comes_from_this_sessions_question_row(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    _perm(conn, tool="AskUserQuestion", inp=ASK, command="", can_answer=1)
    html = _frag(conn, iid, [td.tool_use("AskUserQuestion", "q1", ASK, ts=T(3))], tmp_path, monkeypatch, status="waiting")
    assert 'class="due" data-t0="1790736604000" data-tk="due"' in html     # 로컬 11:50:04 = 02:50:04Z
    assert 'class="cq" data-tid="c:q1"' in html                            # 카드 정체 — 보는 물음은 같은 카드에만 옮긴다


def test_perm_view_shows_full_command_and_the_ledger_link(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    conn.execute("INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, tool_name, tool_input, command, state)"
                 " VALUES('h','2026-09-30T11:20:04','2026-09-30T11:50:04',?,'Bash',?,'rm -rf /tmp/x','pending')",
                 (sd.SID, json.dumps({"command": "rm -rf /tmp/x", "description": "임시 지우기"})))
    rid = conn.execute("SELECT MAX(id) FROM perm_ask").fetchone()[0]
    conn.execute("INSERT INTO notification(at, kind, title, url, dedup) VALUES('2026-09-30T11:20:04','perm_ask','t',"
                 "'https://c/perm/KEYKEYKEYKEYKEYKEY', ?)", (f"perm_ask:{rid}",))
    html = _frag(conn, iid, [td.tool_use("Bash", "b", {"command": "rm -rf /tmp/x"}, ts=T(3))], tmp_path, monkeypatch,
                 status="waiting")
    assert "권한 요청 · Bash" in html and '<pre class="cmdbox">rm -rf /tmp/x</pre>' in html and "임시 지우기" in html
    assert 'href="/perm/KEYKEYKEYKEYKEYKEY"' in html and "승인 화면</a>" in html
    assert f'class="cq perm" data-tid="p:{rid}"' in html          # 같은 보기일 때만 JS 가 스크롤을 옮긴다(리뷰 Important 1)


def test_perm_view_past_its_deadline_is_a_late_block(conn, tmp_path, monkeypatch):
    """마감이 지나 닫힌 행(expired)도 이 기다림의 행이다 — 「권한 요청(터미널)」로 떨어지지 않고 「더 받지 않는다」 판이다.
    웹 터미널 [터미널] 단추는 걷었다(이슈 #2395) — 마감 지난 판엔 단추가 없다."""
    iid = sd.issue_with_session(conn)
    _perm(conn, state="expired", expires="2026-09-30T11:21:00")
    html = _frag(conn, iid, [td.tool_use("Bash", "b", {"command": "rm -rf /tmp/x"}, ts=T(3))], tmp_path, monkeypatch,
                 status="waiting")
    assert 'data-block="perm"' in html and 'class="cq perm late"' in html
    assert "승인 화면이 더 받지 않는다." in html and "승인 화면</a>" not in html
    assert "터미널</a>" not in html and ":8098" not in html


def test_other_waiting_session_heads_the_panel_and_select_states(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    tracker.add_session(conn, iid, f"i{iid}x2", claude_sid=sd.SID2, bg_id="feedbeef")
    html = _frag(conn, iid, [td.answer("x")], tmp_path, monkeypatch, status="idle",
                 reg=[sd.reg(status="idle"), sd.reg(sid=sd.SID2, bg="feedbeef", status="waiting", pid=4343)])
    assert "다른 세션 「" in html and f'data-sid="{sd.SID2}"' in html and "그 세션 보기" in html
    assert json.loads(H.unescape(html.split('data-sessions="')[1].split('"')[0])) == {sd.SID: "쉬는 중", sd.SID2: "나를 기다림"}
    assert "무엇을 묻는지는 그 세션을 열어 본다" in html                     # 그 세션 기록은 읽지 않는다


def test_other_waiting_sessions_name_what_and_count(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    tracker.add_session(conn, iid, f"i{iid}x2", claude_sid=sd.SID2, bg_id="feedbeef")
    _perm(conn, sid=sd.SID2, tool="AskUserQuestion", inp=ASK, command="", created="2026-09-25T20:20:00",
          expires="2026-09-25T20:58:05", can_answer=1)
    reg = [sd.reg(status="idle"), sd.reg(sid=sd.SID2, bg="feedbeef", status="waiting", pid=4343)]
    html = _frag(conn, iid, [td.answer("x")], tmp_path, monkeypatch, status="idle", reg=reg)
    assert (f'다른 세션 「i{iid}x2」 — 질문 카드 · 물음 1개 · <span class="due" data-t0="1790337485000" data-tk="due" '
            'aria-live="off" title="20:58:05 에 마감"></span>') in html                    # 남은 분은 JS 가 센다(R20b)
    sid3 = "77777777-8888-4999-aaaa-bbbbbbbbbbbb"
    tracker.add_session(conn, iid, f"i{iid}x3", claude_sid=sid3, bg_id="beadfeed")
    html = _frag(conn, iid, [td.answer("x")], tmp_path, monkeypatch, status="idle",
                 reg=reg + [sd.reg(sid=sid3, bg="beadfeed", status="waiting", pid=4444)])
    assert "다른 세션 2개가 나를 기다린다" in html and f'data-sid="{sd.SID2}"' in html     # 마감이 이른 쪽


def test_busy_now_line_names_the_tool_and_hands_start_times(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    rows = [td.turn_user("일", "p1", ts=T(1)), td.tool_use("Bash", "b", {"command": "sleep 8"}, ts=T(3))]
    mid = _mid(_frag(conn, iid, rows, tmp_path, monkeypatch, status="busy"))
    assert 'data-kind="busy"' in mid and "작업 중" in mid and "sleep 8" in mid
    assert 'data-t0="1790734803000"' in mid and 'data-t0="1790734801000"' in mid
    assert 'data-act="stop"' in mid and "멈추는 중" not in mid       # 판 2 — 표식 없는 작업 중은 [멈춤] 하나(Task 9a)


def test_background_subagent_line_sits_under_the_now_line_even_when_idle(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    path = sd.rows_file(tmp_path, monkeypatch, [td.answer("x")])
    td.subagent(path.parent, sd.SID, "a1", [td.tool_use("Bash", "s1", {"command": "pytest -q"}, ts=T(4))], desc="리뷰")
    td.subagent(path.parent, sd.SID, "a2", [td.answer("생각")], desc="조사")
    html = _frag(conn, iid, [td.answer("x")], tmp_path, monkeypatch, status="idle")
    mid = _mid(html)
    assert mid.index("쉬는 중") < mid.index("배경 서브에이전트 2개 · ")
    assert ("리뷰 › Bash pytest -q" in H.unescape(mid)) or ("조사 › 생각하는 중" in H.unescape(mid))
    assert "리뷰" in mid and "조사" in mid                                   # 툴팁에 모든 설명


def test_mid_fingerprint_does_not_move_with_the_clock(conn, tmp_path, monkeypatch):
    """R20 — 1초마다 바뀌는 숫자는 JS 가 센다. 서버는 초 칸(`data-tk`)을 빈 채로 보내므로 `now` 만 다른 두 그리기의
    `.sc-mid` 지문이 같다 — 지문이 시각을 따라 움직이면 패널이 그릴 때마다 붙박이를 갈아 카드 안 스크롤 등을 잃는다."""
    iid = sd.issue_with_session(conn)
    _perm(conn, tool="AskUserQuestion", inp=ASK, command="", can_answer=1)

    def mid_h(rows, status, now):
        sd.rows_file(tmp_path, monkeypatch, rows)
        html = sessionchat.render_fragment(conn, iid, sd.SID, token="tok", agents=sd.live(status=status),
                                           registry=[sd.reg(status=status)], now=now)[1]
        mid = _mid(html)
        return mid[mid.index('data-h="') + 8:].split('"', 1)[0], mid

    busy = [td.turn_user("일", "p1", ts=T(1)), td.tool_use("Bash", "b", {"command": "sleep 8"}, ts=T(3))]
    card = [td.tool_use("AskUserQuestion", "q1", ASK, ts=T(3))]
    t3 = transcript._epoch(T(3))                      # 도구가 뜬 시각 — 그 5초 뒤와 70초 뒤(마감 02:50:04Z 전)에 그린다
    mids = {}
    for rows, status in ((busy, "busy"), (card, "waiting")):
        (h1, mids[status]), (h2, _m) = mid_h(rows, status, t3 + 5), mid_h(rows, status, t3 + 70)
        assert h1 == h2, status
    assert '<b data-t0="1790734803000" data-tk="up" aria-live="off"></b>' in mids["busy"]
    assert 'class="due" data-t0="1790736604000" data-tk="due"' in mids["waiting"] and "마감까지 <b></b>" in mids["waiting"]


def test_head_fingerprint_does_not_move_with_the_clock(conn, tmp_path, monkeypatch):
    """R20b — 다른 세션 줄의 질문 카드 마감도 `data-t0` 만 싣고 글을 비운다. `now` 만 다른 두 그리기의 `.sc-headx` 지문이
    같다 — 시각 글을 서버가 채우면 머리 칸 지문이 분마다 바뀌고, 다시 그리지 않는 동안 분이 멈춘다."""
    iid = sd.issue_with_session(conn)
    tracker.add_session(conn, iid, f"i{iid}x2", claude_sid=sd.SID2, bg_id="feedbeef")
    _perm(conn, sid=sd.SID2, tool="AskUserQuestion", inp=ASK, command="", created="2026-09-25T20:20:00",
          expires="2026-09-25T20:58:05", can_answer=1)
    reg = [sd.reg(status="idle"), sd.reg(sid=sd.SID2, bg="feedbeef", status="waiting", pid=4343)]
    sd.rows_file(tmp_path, monkeypatch, [td.answer("x")])

    def head(now):
        html = sessionchat.render_fragment(conn, iid, sd.SID, token="tok", agents=sd.live(status="idle"),
                                           registry=reg, now=now)[1]
        h = html[html.index('class="sc-headx"'):]
        return h[h.index('data-h="') + 8:].split('"', 1)[0], h[:h.index('class="sc-log"')]

    (h1, x1), (h2, _x2) = head(sd.NOW), head(sd.NOW + 70)
    assert 'data-tk="due"' in x1 and h1 == h2


def test_tick_cells_are_not_live_inside_live_regions(conn, tmp_path, monkeypatch):
    """리뷰 Important 3 — 다른 세션 줄(`.owait`, `role="status"`)은 알림 영역이다. 그 안에서 JS 가 1초·1분마다 고치는 초·마감
    칸이 알림이 되지 않게 칸마다 `aria-live="off"` 를 단다(가장 가까운 `aria-live` 가 이긴다). 지금 줄은 알림 영역이 아니고 상태가
    바뀐 것은 패널 JS 의 `.sc-live` 가 읽는다(이슈 #20026)."""
    import re
    iid = sd.issue_with_session(conn)
    tracker.add_session(conn, iid, f"i{iid}x2", claude_sid=sd.SID2, bg_id="feedbeef")
    _perm(conn, tool="AskUserQuestion", inp=ASK, command="", can_answer=1)
    _perm(conn, sid=sd.SID2, tool="AskUserQuestion", inp=ASK, command="", created="2026-09-25T20:20:00",
          expires="2026-09-25T20:58:05", key="h2", can_answer=1)
    reg = [sd.reg(status="busy"), sd.reg(sid=sd.SID2, bg="feedbeef", status="waiting", pid=4343)]
    busy = _frag(conn, iid, [td.turn_user("일", "p1", ts=T(1)), td.tool_use("Bash", "b", {"command": "x"}, ts=T(3))],
                 tmp_path, monkeypatch, status="busy", reg=reg)
    card = _frag(conn, iid, [td.tool_use("AskUserQuestion", "q1", ASK, ts=T(3))], tmp_path, monkeypatch,
                 status="waiting", reg=[sd.reg(status="waiting")] + reg[1:])
    ticks = re.findall(r"<[^>]*data-tk=[^>]*>", busy + card)
    kinds = sorted({re.search(r'data-tk="(\w+)"', t).group(1) for t in ticks})
    assert kinds == ["due", "up"] and len(ticks) >= 4                     # 도구 초·턴 초·카드 마감·머리 마감
    assert all('aria-live="off"' in t for t in ticks), ticks


def test_perm_url_refuses_protocol_relative(conn, tmp_path, monkeypatch):
    """T7 — 원장 url 이 `//evil/…` 이면 프로토콜 상대 주소라 다른 호스트로 나간다 — [승인 화면] 링크를 안 낸다."""
    iid = sd.issue_with_session(conn)
    conn.execute("INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, tool_name, tool_input, command, state)"
                 " VALUES('h','2026-09-30T11:20:04','2026-09-30T11:50:04',?,'Bash',?,'rm -rf /tmp/x','pending')",
                 (sd.SID, json.dumps({"command": "rm -rf /tmp/x"})))
    rid = conn.execute("SELECT MAX(id) FROM perm_ask").fetchone()[0]
    conn.execute("INSERT INTO notification(at, kind, title, url, dedup) VALUES('2026-09-30T11:20:04','perm_ask','t',"
                 "'//evil/perm/KEYKEYKEYKEYKEYKEY', ?)", (f"perm_ask:{rid}",))
    html = _frag(conn, iid, [td.tool_use("Bash", "b", {"command": "rm -rf /tmp/x"}, ts=T(3))], tmp_path, monkeypatch,
                 status="waiting")
    assert "권한 요청 · Bash" in html and "evil" not in html and "승인 화면</a>" not in html


def test_sub_line_is_keyed_apart_from_the_mid(conn, tmp_path, monkeypatch):
    """서브에이전트 줄은 `.sc-mid` 지문 밖이다 — 열쇠 `sub` 로 따로 서고, `.sc-mid` 안에는 그 글이 없다. 서브에이전트가 없어도
    빈 열쇠 줄이 서서 JS 가 자리를 비운다."""
    iid = sd.issue_with_session(conn)
    path = sd.rows_file(tmp_path, monkeypatch, [td.answer("x")])
    empty = _frag(conn, iid, [td.answer("x")], tmp_path, monkeypatch, status="idle")
    assert 'class="sc-subx" data-k="sub"' in empty and "배경 서브에이전트" not in empty
    td.subagent(path.parent, sd.SID, "a1", [td.tool_use("Bash", "s1", {"command": "pytest -q"}, ts=T(4))], desc="리뷰")
    html = _frag(conn, iid, [td.answer("x")], tmp_path, monkeypatch, status="idle")
    at = html.index('class="sc-subx"')
    mid, sub = html[html.index('class="sc-mid"'):at], html[at:]
    assert 'class="sc-subx" data-k="sub"' in html and html.index('data-k="mid"') < at
    assert "배경 서브에이전트" not in mid and "배경 서브에이전트 1개" in sub
    assert sub.endswith("</div></div>")                                   # 조각의 맨 끝, `{mid}{sub}` 차례


def test_stamp_moves_when_a_late_answer_claims_the_row_in_the_same_second(conn, tmp_path, monkeypatch):
    """늦은 답의 잡기(`permask.claim_late`)가 마감과 같은 초면 `answered_at` 이 안 바뀐다 — 도장이 `answered_ua` 를 보아야
    붙박이의 늦은 카드가 내려간다."""
    iid = sd.issue_with_session(conn)
    rid = _perm(conn, tool="AskUserQuestion", inp=ASK, command="", can_answer=1, state="expired",
                answered_at="2026-09-30T11:50:04")
    sd.rows_file(tmp_path, monkeypatch, [td.answer("x")])
    reg = [sd.reg(status="idle")]

    def stamp():
        return sessionchat.issue_stamp(conn, iid, sd.SID, registry=reg, agents=sd.live(status="idle"), now=sd.NOW)
    before = stamp()
    conn.execute("UPDATE perm_ask SET answers='{}', answered_ua='panel-msg' WHERE id=?", (rid,))
    assert stamp() != before


# ── 권한 요청(이슈 #20020) ──

PERM_AT = "2026-09-25T20:27:05"           # `sd.NOW`(20:30:05) 3분 전


def _live_perm(conn, *, seen="2026-09-25T20:30:00", **kw):
    """훅이 지금 듣는 권한 요청과 그 알림 원장 행 → id."""
    rid = _perm(conn, created=PERM_AT, expires="2026-09-28T20:27:05", inp={"command": "grep -rn x ."}, command="grep -rn x .", **kw)
    conn.execute("UPDATE perm_ask SET seen_at=?, agent_type='general-purpose' WHERE id=?", (seen, rid))
    conn.execute("INSERT INTO notification(at, kind, title, url, dedup) VALUES(?,'perm_ask','t','https://c/perm/KEYKEYKEYKEYKEYKEY', ?)",
                 (PERM_AT, f"perm_ask:{rid}"))
    return rid


def test_subagent_request_takes_the_now_line_while_the_registry_is_busy(conn, tmp_path, monkeypatch):
    """subagent 의 요청 — 등록부는 `busy`, 부모 기록에 열린 도구가 없다. 지금 줄 자리에 명령 전문과 [승인 화면]이 선다."""
    iid = sd.issue_with_session(conn)
    _live_perm(conn)
    html = _frag(conn, iid, [td.answer("맡겼다")], tmp_path, monkeypatch, status="busy")
    mid = _mid(html)
    assert 'data-block="perm"' in html and "권한 요청 · Bash</span>" in mid and "서브에이전트(general-purpose)가 묻는다" in mid
    assert '<pre class="cmdbox">grep -rn x .</pre>' in mid and 'href="/perm/KEYKEYKEYKEYKEYKEY"' in mid
    assert "기다린 지 <b" in mid and 'data-tk="due"' not in mid


def test_request_without_a_listening_hook_falls_off_the_now_line(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    _live_perm(conn, seen="2026-09-25T20:29:04")                       # 61초 전 — 듣는 훅이 없다
    busy = _frag(conn, iid, [td.answer("맡겼다")], tmp_path, monkeypatch, status="busy")
    assert 'data-block="busy"' in busy and "/perm/" not in busy
    reg = [dict(sd.reg(status="waiting"), waiting_for="permission prompt")]
    wait = _frag(conn, iid, [td.answer("맡겼다")], tmp_path, monkeypatch, status="waiting", reg=reg)
    assert 'data-block="perm_term"' in wait and "권한 요청을 기다린다" in wait and "/perm/" not in wait


def test_answered_request_is_not_called_unreachable_while_the_registry_is_late(conn, tmp_path, monkeypatch):
    """승인한 뒤 훅이 답을 읽기까지 몇 초 — 등록부는 아직 `waiting` 이지만 「승인 화면이 없다」고 하지 않는다."""
    iid = sd.issue_with_session(conn)
    _live_perm(conn, state="allow", answered_at="2026-09-25T20:30:02")
    rows = [td.tool_use("Bash", "b", {"command": "grep -rn x ."}, ts="2026-09-25T11:27:04.000Z")]
    html = _frag(conn, iid, rows, tmp_path, monkeypatch, status="waiting")
    assert 'data-block="busy"' in html and "승인 화면이 없다" not in html
    conn.execute("UPDATE perm_ask SET answered_at='2026-09-25T20:29:00'")
    assert 'data-block="perm_term"' in _frag(conn, iid, rows, tmp_path, monkeypatch, status="waiting")


def test_other_session_with_a_subagent_request_heads_the_panel(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    tracker.add_session(conn, iid, f"i{iid}x2", claude_sid=sd.SID2, bg_id="feedbeef")
    reg = [sd.reg(status="idle"), sd.reg(sid=sd.SID2, bg="feedbeef", status="busy", pid=4343)]
    assert "다른 세션" not in _frag(conn, iid, [td.answer("x")], tmp_path, monkeypatch, status="idle", reg=reg)
    _live_perm(conn, sid=sd.SID2)
    html = _frag(conn, iid, [td.answer("x")], tmp_path, monkeypatch, status="idle", reg=reg)
    assert f"다른 세션 「i{iid}x2」 — 권한 요청 · Bash" in html and f'data-sid="{sd.SID2}"' in html
