"""마감으로 닫힌 질문 카드가 남는 자리(이슈 #2391).

지키는 것: 마감 deny 로 닫힌 카드도 흐름·이슈 목록 판정(`transcript.block`)에서 질문 카드이고 물음 첫 줄을
그대로 낸다 · 사람 글(대화 답·관제소 글)이나 다음 도구가 오면 내려간다 · 다른 거절(마감 글 아닌 is_error)은 카드가 아니다 ·
훅의 마감 글은 한국어 첫 줄 + 흐름이 알아보는 표지로 시작하고 세션에게 물음을 다시 적으라고 한다 ·
`/decisions` 머리 줄은 답을 기다리는 카드만(답한 것·터미널 닫힘·꺼진 세션·사람 글이 온 것은 뺀다) 그 이슈 대화로 잇는다.
시각은 모두 지금 기준 상대값이다(절대 날짜 금지).
"""
import datetime
import importlib.util
import json
import os

import pytest

import console  # noqa: F401 — 토큰 원천을 묶는다
import decisions
import permask
import sessionchat_data as sd
import transcript
import transcript_data as td

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(WD, "claude-plugin", "hooks", "perm-ask.py")

ASK = {"questions": [{"header": "합격선", "question": "이번 판 합격선을 이렇게 잡을까요?\n둘째 줄",
                      "multiSelect": False,
                      "options": [{"label": "승인 (Recommended)", "description": "a"}, {"label": "고친다", "description": "b"}]}]}
OLD_MSG = ("The user has not answered this question card in the console yet. Do not wait for it: end this turn "
           "now and say you are waiting for their answer. Their answer will arrive as the next message from the console.")


def _hook():
    spec = importlib.util.spec_from_file_location("perm_ask_hook_2391", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _late_rows(msg=None, tid="toolu_q"):
    """#2389 실측 꼴 — 카드 → 마감 deny(is_error) → 세션이 턴을 끝내며 남긴 글."""
    return [td.user("시작"), td.tool_use("AskUserQuestion", tid=tid, inp=ASK),
            td.tool_result(tid, text=msg or _hook().CARD_DEADLINE_MSG, error=True),
            td.answer("합격선 승인을 기다리고 있습니다.", ts="2026-09-30T02:27:00.000Z")]


def _block(rows):
    return transcript.block(rows, live=True, status="idle", state="", asked=True)


# ── 판정(지금·흐름·이슈 목록) ────────────────────────────────────────────────

@pytest.mark.parametrize("msg", [None, OLD_MSG], ids=["new", "old"])
def test_deadline_closed_card_still_waits(msg):
    rows = _late_rows(msg)
    assert _block(rows) == "card"
    assert transcript.card_question(rows) == "이번 판 합격선을 이렇게 잡을까요?"
    assert transcript.card_tool(rows) == ("AskUserQuestion", ASK)


@pytest.mark.parametrize("after", [
    td.user("승인", ts="2026-09-30T03:00:00.000Z"),
    td.peer("승인", ts="2026-09-30T03:00:00.000Z"),
], ids=["chat", "console-relay"])
def test_late_card_goes_down_when_a_person_writes(after):
    rows = _late_rows() + [after]
    assert _block(rows) != "card"
    assert transcript.card_question(rows) == ""


def test_late_card_goes_down_when_a_console_message_is_queued():
    """세션이 마감 글을 쓰는 동안 온 관제소 대화 글은 큐 첨부로 붙는다 — 표지가 있으면 사람 글이다. 표지 없는 큐 글은 아니다."""
    assert transcript.late_card(_late_rows() + [td.queued(td.HEAD + "\n승인")]) is None
    assert transcript.late_card(_late_rows() + [td.queued("<task-notification>x", kind="task")]) is not None


def test_late_card_stays_when_a_stop_hook_sends_the_turn_back():
    """멈춤 훅이 되돌린 글은 user 행이지만 사람 답이 아니다(이슈 #20153, 12-03 기록의 행 꼴)."""
    back = dict(td.user("Stop hook feedback:\n다시 적어라", ts="2026-09-30T02:28:00.000Z"), isMeta=True, rowSource="hook", hookText=True)
    rows = _late_rows() + [back, td.answer("카드가 이미 서 있습니다.", ts="2026-09-30T02:29:00.000Z")]
    assert transcript.late_card(rows) is not None and _block(rows) == "card"


def test_late_card_goes_down_when_the_session_moves_on():
    rows = _late_rows() + [td.tool_use("Bash", tid="toolu_b", ts="2026-09-30T03:00:00.000Z")]
    assert transcript.late_card(rows) is None and transcript.card_question(rows) == ""


@pytest.mark.parametrize("res", [
    td.tool_result("toolu_q", text="The user doesn't want to proceed with this tool use.", error=True),
    td.tool_result("toolu_q", text='User has answered your questions: "합격선"="승인"'),
    td.tool_result("toolu_q", text=OLD_MSG),                         # is_error 가 아니면 마감 deny 가 아니다
], ids=["other-deny", "answered", "no-error"])
def test_other_results_are_not_a_late_card(res):
    rows = [td.tool_use("AskUserQuestion", tid="toolu_q", inp=ASK), res]
    assert transcript.late_card(rows) is None and _block(rows) != "card"


def test_open_card_still_reads_as_before():
    rows = [td.tool_use("AskUserQuestion", tid="toolu_q", inp=ASK)]
    assert _block(rows) == "card" and transcript.card_question(rows) == "이번 판 합격선을 이렇게 잡을까요?"


# ── 훅의 마감 글 ───────────────────────────────────────────────────────────

def test_deadline_message_speaks_to_the_person_first_and_asks_to_restate():
    msg = _hook().CARD_DEADLINE_MSG
    first = msg.splitlines()[0]
    assert first.startswith(transcript.CARD_DEADLINE_MARKS[0])        # 흐름이 알아보는 표지
    assert "대화" in first and "답하면" in first                        # 사람 몫 — 어디서 답하나
    assert "restate the question" in msg and "next message" in msg     # 세션 몫 — 물음을 다시 적고 기다린다


# ── /decisions 머리 줄 ─────────────────────────────────────────────────────

def _card_row(conn, *, state="expired", reason="", ua="", age_min=40, sid=sd.SID):
    at = datetime.datetime.now().replace(microsecond=0) - datetime.timedelta(minutes=age_min)
    conn.execute(
        "INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, tool_name, tool_input, state, reason,"
        " answered_ua, can_answer) VALUES (?,?,?,?,?,?,?,?,?,1)",
        (f"h{age_min}{state}{sid}", permask._stamp(at), permask._stamp(at + datetime.timedelta(minutes=30)), sid,
         "AskUserQuestion", json.dumps(ASK, ensure_ascii=False), state, reason, ua))
    conn.commit()


@pytest.fixture
def tx(tmp_path, monkeypatch):
    """세션 기록 자리 — `rows` 를 써 두면 `transcript.path_for` 가 그 파일을 낸다."""
    path = tmp_path / "t.jsonl"

    def put(rows):
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    monkeypatch.setattr(transcript, "path_for", lambda sid: str(path) if path.exists() else None)
    return put


def test_card_waits_lists_the_late_card_with_its_talk_path(conn, tx):
    iid = sd.issue_with_session(conn)
    _card_row(conn)
    tx(_late_rows())
    got = permask.card_waits(conn, live={sd.SID})
    assert [(c["iid"], c["question"], c["late"]) for c in got] == [(iid, "이번 판 합격선을 이렇게 잡을까요?", True)]
    assert got[0]["path"].startswith(f"/issues/{iid}/talk")


def test_card_waits_lists_an_open_card_too(conn, tx):
    sd.issue_with_session(conn)
    _card_row(conn, state="pending", age_min=5)
    tx([td.tool_use("AskUserQuestion", tid="toolu_q", inp=ASK)])
    assert [c["late"] for c in permask.card_waits(conn)] == [False]


@pytest.mark.parametrize("kw", [dict(state="allow"), dict(reason=permask.TERMINAL_REASON),
                                dict(ua="panel-msg"), dict(age_min=60 * 24 * 4)],
                         ids=["answered", "terminal", "late-answer-sent", "too-old"])
def test_card_waits_skips_answered_or_stale_rows(conn, tx, kw):
    sd.issue_with_session(conn)
    _card_row(conn, **kw)
    tx(_late_rows())
    assert permask.card_waits(conn) == []


def test_card_waits_skips_dead_sessions_and_chat_answers(conn, tx):
    sd.issue_with_session(conn)
    _card_row(conn)
    tx(_late_rows())
    assert permask.card_waits(conn, live=set()) == []                  # 꺼진 세션
    tx(_late_rows() + [td.user("승인", ts="2026-09-30T03:00:00.000Z")])
    assert permask.card_waits(conn) == []                              # 대화로 이미 답했다


def test_card_waits_skips_cards_not_on_an_issue(conn, tx):
    _card_row(conn)
    tx(_late_rows())
    assert permask.card_waits(conn) == []


def test_decisions_page_shows_the_card_line_above_the_empty_note(monkeypatch):
    cards = [{"iid": 2389, "rid": 1, "sid": sd.SID, "question": "이번 판 합격선을 이렇게 잡을까요?", "late": True,
              "path": "/issues/2389/talk#s-abcd1234", "title": "결정 페이지 바로 가기"}]
    monkeypatch.setattr(decisions, "question_cards", lambda conn: cards)
    h = decisions.render_page("tok", {})
    assert decisions.QCARD_TITLE.format(n=1) in h and "이번 판 합격선을 이렇게 잡을까요?" in h
    assert decisions.QCARD_LATE in h and "/issues/2389/talk#s-abcd1234" in h and "대화에서 답하기" in h
    assert h.index(decisions.QCARD_TITLE.format(n=1)) < h.index("대기 중인 결정 없음")


def test_decisions_page_without_cards_is_unchanged(monkeypatch):
    monkeypatch.setattr(decisions, "question_cards", lambda conn: [])
    h = decisions.render_page("tok", {})
    assert "qcards" not in h and "대기 중인 결정 없음" in h


def test_question_cards_never_breaks_the_page(conn, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(permask, "card_waits", boom)
    assert decisions.question_cards(conn) == []
