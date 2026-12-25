"""보낸 글의 지금 상태(이슈 #20705, `specs/2026-12-24-unsend-20705-mockups/decisions.md` 2절의 상태 표) — 순수 판정이다."""
import pytest

import chathold
import screensend
import sentact
import sessionacts
import sessionchat
import sessionctl
import transcript
import transcript_data as td
from transcript_data import T

MID, OTHER, DROP = "c000000a1", "c000000b2", "c000000d3"
CREATED = "2026-12-24T10:00:00"
DUE = "2026-12-24T10:00:05"
NOW = chathold.due_ms({"due": DUE}) - 4000          # 남은 4초
BASE = "2026-09-30T02:20:00.000Z"
DEST = "조수 · 관제소"


# ── 재료 ──────────────────────────────────────────────────────────────────────

def _mark(mid, body="다음은 뭐하지?"):
    return f"[관제소 이슈 #7 대화 {mid} · 사용자가 보냄 · 2026-09-30 11:30]\n{body}"


def _opens(mid=MID, ts=T(0), pid="p1"):
    return td.peer_turn(_mark(mid), pid, ts=ts)


def _absorbed(mid, ts=T(3)):
    return td.queued(_mark(mid), ts=ts)


def _turns(*rows):
    return transcript.turns(list(rows))


def _row(mid=MID, id=1, **kw):
    return {"id": id, "mid": mid, "sid": td.SID, "state": "sent", "via": "", "text": "다음은 뭐하지?", "created": CREATED,
            "updated": CREATED, "due": "", "fate": "", **kw}


def _lad(st="read", **kw):
    return {"st": st, "branch": "", "why": "", "ctx": "", "read": None, "ans": None, "base": BASE, "resent": False, **kw}


def _did(files=0, cmds=0, read_only=False, other=0):
    return {"files": files, "cmds": cmds, "read_only": read_only, "other": other}


def _look(chat=None, lad=None, **kw):
    args = dict(solo=True, did=None, stopping=False, can_stop=True, can_kill=True, busy=False, asks=False, moved=None)
    args.update(kw)
    return sentact.look(chat or _row(), _lad() if lad is None else lad, **args)


# ── 상태 표 ───────────────────────────────────────────────────────────────────

BASE_MENU = ["again", "move"]
HOLD = _row(state="hold", due=DUE)
WAKING = _row(state="waking")
MOVED = _row(fate="move")
AFTER = _row(state="after")
ANSWERED = _lad("ans", read="2026-09-30T02:20:00.100Z", ans="2026-09-30T02:20:57.000Z")

TABLE = [
    pytest.param(dict(chat={"state": "up", "pct": 40}, lad={}), "올리는 중 40%", "undo", [], id="올리는 중"),
    pytest.param(dict(chat=HOLD, lad=_lad("sent"), now_ms=NOW), "4초 뒤 보냄", "undo", BASE_MENU, id="보내기 전 5초"),
    pytest.param(dict(chat=_row(state="temp", due=DUE), lad=_lad("sent", ctx="temp"), now_ms=NOW),
                 "4초 뒤 임시 조수에게", "undo", BASE_MENU, id="임시 조수, 보내기 전"),
    pytest.param(dict(chat=AFTER, lad=_lad("sent", ctx="after"), busy=True),
                 "하던 일이 끝나면 보냄", "undo", BASE_MENU + ["all"], id="하던 일이 끝나면"),
    pytest.param(dict(chat=_row(state="held", via="relay", sid=""), lad={}, relay_n=8),
                 "8회차가 뜨면 보냄", "undo", BASE_MENU, id="인계 중"),
    pytest.param(dict(chat=WAKING, lad=_lad("sent", ctx="waking")), "깨우는 중", "stop", BASE_MENU, id="깨우는 중"),
    pytest.param(dict(lad=_lad("recv"), busy=True, solo=False), "받음", "stop", BASE_MENU + ["all"], id="안 읽음"),
    pytest.param(dict(busy=True), "읽음", "stop", BASE_MENU + ["all"], id="읽음, 이 글의 일"),
    pytest.param(dict(busy=True, solo=False), "읽음", "stop", BASE_MENU + ["all"], id="읽음, 다른 일과 함께"),
    pytest.param(dict(lad=_lad(branch="card")), "읽음 · 아래 카드에 답한다", "stop", BASE_MENU, id="질문 카드"),
    pytest.param(dict(busy=True, can_stop=False), "읽음", "more", BASE_MENU + ["kill"], id="못 멈추는 세션"),
    pytest.param(dict(busy=True, can_stop=False, can_kill=False), "읽음", "more", BASE_MENU, id="못 멈추고 못 끈다"),
    pytest.param(dict(chat=_row(fate="drop"), busy=True), "이 글은 빼라고 보냈다", "more", BASE_MENU + ["all"], id="뺐다"),
    pytest.param(dict(chat=_row(fate="stop"), stopping=True, busy=True), "멈추는 중", "more", BASE_MENU + ["unstop"],
                 id="멈추는 중"),
    pytest.param(dict(chat=_row(fate="stop"), lad=_lad("ans", stopped=True), did=_did(files=2, cmds=3)),
                 "멈췄다 · 파일 2개 고침, 명령 3번", "more", BASE_MENU, id="멈췄다"),
    pytest.param(dict(lad=ANSWERED), "답함 57초", "more", BASE_MENU, id="답함"),
    pytest.param(dict(lad=_lad(branch="cut")), "끊겼다 · 답이 없다", "more", BASE_MENU, id="턴이 끊김"),
    pytest.param(dict(chat=_row(fate="swap")), "아래 글로 바꿨다", "more", BASE_MENU, id="아래 글로"),
    pytest.param(dict(chat=MOVED, moved={"name": DEST, "st": "hold", "due": chathold.due_ms({"due": DUE})},
                      now_ms=NOW + 1000), f"3초 뒤 「{DEST}」로", "undo", BASE_MENU, id="옮기기 전 5초"),
    pytest.param(dict(chat=MOVED, moved={"name": DEST, "st": "sent", "due": None}),
                 f"「{DEST}」로 옮겼다", "more", BASE_MENU + ["open"], id="옮겼다"),
    pytest.param(dict(chat=MOVED, moved={"name": DEST, "st": "lost", "due": None}),
                 f"「{DEST}」에 전달 안 됨", "more", BASE_MENU + ["open"], id="그쪽에 못 보냄"),
    pytest.param(dict(chat=_row(state="failed"), lad=_lad("lost", why="세션이 꺼졌다")),
                 "전달 안 됨 · 세션이 꺼졌다", "more", BASE_MENU + ["resend"], id="못 보냄"),
    pytest.param(dict(lad=_lad("read"), late="unreached"), "취소가 안 닿았다 · 다시 누른다", "stop", BASE_MENU,
                 id="안 닿음"),
]


@pytest.mark.parametrize("args,line,icon,menu", TABLE)
def test_state_table(args, line, icon, menu):
    args = dict(args)
    got = _look(args.pop("chat", None), args.pop("lad", None), **args)
    assert (got["line"], got["icon"], got["menu"]) == (line, icon, menu)


@pytest.mark.parametrize("args,cls", [
    (dict(lad=ANSWERED), "ok"),
    (dict(chat=_row(state="failed"), lad=_lad("lost", why="x")), "bad"),
    (dict(chat=MOVED, moved={"name": DEST, "st": "lost", "due": None}), "bad"),
    (dict(late="unreached"), "bad"),
    (dict(), ""),
], ids=["답함", "못 보냄", "그쪽에 못 보냄", "안 닿음", "읽음"])
def test_cls(args, cls):
    args = dict(args)
    assert _look(args.pop("chat", None), args.pop("lad", None), **args)["cls"] == cls


@pytest.mark.parametrize("args,line,icon", [
    pytest.param(dict(chat=_row(fate="stop"), stopping=True, late="read"), "취소는 늦었다 · 멈추는 중", "more",
                 id="취소, 그새 읽음"),
    pytest.param(dict(chat=_row(fate="drop"), solo=False, late="read"), "취소는 늦었다 · 이 글은 빼라고 보냈다", "more",
                 id="취소, 다른 일과 함께"),
    pytest.param(dict(lad=_lad("ans", ans="2026-09-30T02:20:09.200Z"), late="answered"), "답함 9.2초 · 멈춤은 늦었다", "more",      # 10초 미만은 지금 사다리처럼 소수 한 자리
                 id="멈춤, 그새 답함"),
    pytest.param(dict(chat=MOVED, moved={"name": DEST, "st": "sent", "due": None}, late="answered"),
                 f"「{DEST}」로 옮겼다", "more", id="옮기기의 취소, 그새 옮김"),
])
def test_late_press(args, line, icon):
    args = dict(args)
    got = _look(args.pop("chat", None), args.pop("lad", None), **args)
    assert (got["line"], got["icon"]) == (line, icon)


def test_seconds_left_is_a_placeholder_without_now():
    """지문이 초마다 갈리지 않게, 지금 시각을 안 주면 초 자리는 `sentact.LEFT` 다."""
    got = _look(HOLD, _lad("sent"))
    assert got["line"] == f"{sentact.LEFT}초 뒤 보냄"
    assert got["ring"] == chathold.due_ms(HOLD)
    moved = _look(MOVED, moved={"name": DEST, "st": "hold", "due": 123})
    assert (moved["line"], moved["ring"]) == (f"{sentact.LEFT}초 뒤 「{DEST}」로", 123)


def test_seconds_left_never_below_one():
    assert _look(HOLD, _lad("sent"), now_ms=NOW + 9000)["line"] == "1초 뒤 보냄"


def test_temp_past_due_is_launching():
    got = _look(_row(state="temp", due=DUE), _lad("sent", ctx="temp"), now_ms=NOW + 9000)
    assert (got["line"], got["icon"], got["ring"]) == ("임시 조수를 띄우는 중", "more", None)
    assert _look(_row(state="temp"), _lad("sent", ctx="temp"))["line"] == "임시 조수를 띄우는 중"


def test_after_offers_temp_secretary_only_when_there_is_room():
    assert _look(AFTER, _lad("sent", ctx="after", sec=True))["menu"] == BASE_MENU + ["give"]
    assert _look(AFTER, _lad("sent", ctx="after", sec=True, full=True))["menu"] == BASE_MENU
    assert _look(_row(state="after", reason="temp_fail"), _lad("sent", ctx="after", sec=True, why="temp_fail"))["menu"] \
        == BASE_MENU


def test_held_behind_a_waking_session_can_still_be_undone():
    got = _look(_row(state="held"), _lad("sent", ctx="held"))
    assert (got["line"], got["icon"]) == ("깨우는 중", "undo")


def test_relay_without_round_number():
    assert _look(_row(state="held", via="relay", sid=""), {})["line"] == "다음 회차가 뜨면 보냄"


def test_wake_stop_is_pending_before_the_message_is_read():
    for lad in (_lad("sent", ctx="waking"), _lad("read")):
        got = _look(_row(state="waking", fate="stop"), lad)
        assert (got["line"], got["menu"]) == ("멈추는 중", BASE_MENU + ["unstop"])


def test_cancelled_stop_goes_back_to_read():
    got = _look(_row(fate="stop"), _lad("read"), busy=True)
    assert (got["line"], got["icon"], got["menu"]) == ("읽음", "stop", BASE_MENU + ["all"])


def test_stop_all_covers_queued_messages():
    assert _look(lad=_lad("recv"), stopping=True)["line"] == "멈추는 중"


def test_answered_before_the_stop_took_effect():
    got = _look(_row(fate="stop"), ANSWERED)
    assert got["line"] == "답함 57초 · 멈춤은 늦었다"


def test_answered_row_shows_unstop_while_the_session_stops():
    assert _look(lad=ANSWERED, stopping=True, busy=True)["menu"] == BASE_MENU + ["unstop"]


def test_stopped_beats_swap():
    got = _look(_row(fate="swap"), _lad("ans", stopped=True), did=_did())
    assert got["line"] == "멈췄다"


def test_stopped_with_background_work():
    got = _look(_row(fate="stop"), _lad("ans", stopped=True), did=_did(read_only=True, other=2), bg=1)
    assert got["line"] == "멈췄다 · 읽기만 했다 · 뒤에서 1개 도는 중"


def test_interrupted_by_our_stop_is_stopped():
    assert _look(_row(fate="stop"), _lad(branch="cut"), did=None)["line"] == "멈췄다 · 한 일은 못 읽었다"


def test_resent_message_has_no_resend():
    got = _look(_row(state="failed"), _lad("lost", why="x", resent=True))
    assert got["menu"] == BASE_MENU


def test_unsure_failure_is_not_called_undelivered():
    got = _look(_row(state="failed"), _lad("lost", why="들어갔는지 모른다 — 답이 없다"))
    assert got["line"].startswith("들어갔는지 모름 · ")


def test_far_unsure_reason_says_the_word_once():
    """다른 PC 의 모름 까닭은 말풍선 줄에서 「들어갔는지」를 한 번만 말한다(이슈 #20676)."""
    got = _look(_row(state="failed"), _lad("lost", why=f"{sessionchat.UNSURE_FAR}w1: 보낸 뒤에 끊겼다. 다시 닿으면 관제소가 확인해 이 줄을 고친다"))
    assert got["line"] == "들어갔는지 모름 · w1: 보낸 뒤에 끊겼다. 다시 닿으면 관제소가 확인해 이 줄을 고친다"


def test_given_to_temp_secretary():
    got = _look(_row(state="given"), _lad("given"))
    assert (got["line"], got["menu"]) == ("임시 조수에게 줌", BASE_MENU + ["open"])


def test_screen_send_has_move_only():
    got = _look(_row(text=f"{screensend.HEAD} 이 화면"), _lad("read"), busy=True)
    assert got["menu"] == ["move"]


def test_old_answered_row_has_more_only():
    for lad in (_lad("old"), {}):
        got = _look(lad=lad)
        assert (got["line"], got["icon"], got["menu"]) == ("", "more", BASE_MENU)


def test_long_destination_name_is_cut():
    got = _look(MOVED, moved={"name": "가" * 20, "st": "sent", "due": None})
    assert got["line"] == f"「{'가' * 16}…」로 옮겼다"


@pytest.mark.parametrize("args,foot", [
    (dict(chat=HOLD, lad=_lad("sent")), "세션은 아직 이 글을 모른다"),
    (dict(chat=_row(state="failed"), lad=_lad("lost", why="x")), "세션은 아직 이 글을 모른다"),
    (dict(chat=_row(fate="stop"), lad=_lad("ans", stopped=True)), "세션은 이 글을 기억한다"),
    (dict(chat=_row(fate="drop")), "세션은 이 글을 기억한다"),
    (dict(lad=ANSWERED), "읽음 +0.1초 · 답함 +57초"),
    (dict(lad=_lad("recv")), "아직 안 읽었다. 다른 일은 계속한다"),
    (dict(lad=_lad(read="2026-09-30T02:20:00.100Z")), "읽음 +0.1초 · 고르면 여기 일은 멈춘다"),
    (dict(lad=_lad(read="2026-09-30T02:20:00.100Z"), solo=False), "읽음 +0.1초 · 다른 일은 계속한다"),
    (dict(lad=_lad(read="2026-09-30T02:20:00.100Z"), can_stop=False), "읽음 +0.1초 · 여기 일은 못 멈춘다"),
    (dict(chat=MOVED, moved={"name": DEST, "st": "sent", "due": None}), "여기 세션은 이 글을 기억한다"),
    (dict(chat=_row(fate="move", state="withdrawn"), moved={"name": DEST, "st": "sent", "due": None}),
     "여기 세션은 이 글을 모른다"),
])
def test_foot(args, foot):
    args = dict(args)
    assert _look(args.pop("chat", None), args.pop("lad", None), **args)["foot"] == foot


# ── 이 글만의 일인가 ──────────────────────────────────────────────────────────

def test_solo_alone():
    assert sentact.solo(_turns(_opens(), td.tool_use("Bash")), [_row()], MID) is True


def test_solo_false_when_absorbed_into_a_running_turn():
    turns = _turns(td.turn_user("터미널에서 친 일", "p0"), _absorbed(MID))
    assert sentact.solo(turns, [_row()], MID) is False


def test_solo_false_with_another_message_in_the_turn():
    turns = _turns(_opens(), _absorbed(OTHER))
    assert sentact.solo(turns, [_row(), _row(OTHER, 2)], MID) is False


def test_solo_false_with_a_terminal_line_in_the_turn():
    turns = _turns(_opens(), td.queued("터미널에서 친 글", ts=T(4), kind="human"))
    assert sentact.solo(turns, [_row()], MID) is False


def test_solo_false_with_another_sessions_message_in_the_turn():
    """조정자 같은 다른 세션이 시킨 일이 끼어 있으면 멈춤이 그 일까지 세운다 — 다른 일로 친다."""
    turns = _turns(_opens(), td.queued("다른 세션이 보낸 글", ts=T(4)))
    assert sentact.solo(turns, [_row()], MID) is False


@pytest.mark.parametrize("state", ["sent", "waking"])
def test_solo_false_with_an_unread_message_handed_over(state):
    other = _row(OTHER, 2, state=state, created="2026-12-24T10:00:30", updated="2026-12-24T10:00:30")
    assert sentact.solo(_turns(_opens()), [_row(), other], MID) is False


def test_solo_false_when_an_earlier_waiting_message_was_handed_over_later():
    other = _row(OTHER, 2, created="2026-12-24T09:59:00", updated="2026-12-24T10:00:30")
    assert sentact.solo(_turns(_opens()), [_row(), other], MID) is False


@pytest.mark.parametrize("other", [
    _row(OTHER, 2, state="after"), _row(OTHER, 2, state="held"), _row(OTHER, 2, state="hold"),
    _row(OTHER, 2, state="failed"), _row(OTHER, 2, state="withdrawn"),
    _row(OTHER, 2, created="2026-12-24T09:00:00", updated="2026-12-24T09:00:00"),       # 앞서 보내고 못 읽힌 채 남은 옛 글
    _row(OTHER, 2, sid="다른 세션", updated="2026-12-24T10:00:30"),
], ids=["after", "held", "hold", "failed", "withdrawn", "옛 글", "다른 세션"])
def test_solo_ignores_messages_not_in_the_queue(other):
    assert sentact.solo(_turns(_opens()), [_row(), other], MID) is True


def test_solo_ignores_drop_lines():
    drop = _row(DROP, 2, via="drop", created="2026-12-24T10:00:30", updated="2026-12-24T10:00:30")
    assert sentact.solo(_turns(_opens()), [_row(), drop], MID) is True
    assert sentact.solo(_turns(_opens(), _absorbed(DROP)), [_row(), drop], MID) is True


def test_solo_ignores_card_answers():
    text = sessionacts.card_text([{"header": "방향", "question": "어느 쪽?"}], {"어느 쪽?": "왼쪽"})
    card = _row(OTHER, 2, text=text, created="2026-12-24T10:00:30", updated="2026-12-24T10:00:30")
    assert sentact.solo(_turns(_opens(), _absorbed(OTHER)), [_row(), card], MID) is True
    assert sentact.solo(_turns(_opens()), [_row(), card], MID) is True


def test_card_answer_head_matches_card_text():
    assert sentact.is_card_answer(sessionacts.card_text([{"header": "방향", "question": "q"}], {"q": "a"}))
    assert sentact.is_card_answer(sessionacts.card_text([{"question": "q"}], {"q": "a"}))
    assert not sentact.is_card_answer("질문 카드가 안 눌린다")


def test_solo_false_when_the_rows_do_not_reach_the_message():
    assert sentact.solo(_turns(td.tool_use("Bash")), [_row()], MID) is False
    assert sentact.solo(_turns(td.answer("이어서"), _absorbed(MID)), [_row()], MID) is False    # 창이 턴 중간에서 시작했다
    assert sentact.solo(_turns(_opens()), [], MID) is False                                     # 그 글의 행을 모른다


def test_solo_false_in_a_turn_a_notification_opened():
    note = td.note_turn("p0")
    user = td.peer(_mark(MID), ts=T(1))
    assert sentact.solo(_turns(note, user), [_row()], MID) is False


# ── 읽은 뒤 한 일 ─────────────────────────────────────────────────────────────

def _call(name, tid, inp, *, result="ok", error=False):
    return [td.tool_use(name, tid, inp), td.tool_result(tid, result, error=error)]


def test_did_counts_after_the_read_position():
    rows = [td.turn_user("앞 일", "p0"), *_call("Bash", "t0", {"command": "ls"}), _absorbed(MID),
            *_call("Edit", "t1", {"file_path": "/a.py"}), *_call("Write", "t2", {"file_path": "/a.py"}),
            *_call("NotebookEdit", "t3", {"notebook_path": "/b.ipynb"}), *_call("Bash", "t4", {"command": "pytest"}),
            *_call("Read", "t5", {"file_path": "/c.py"})]
    assert sentact.did(_turns(*rows), MID) == {"files": 2, "cmds": 1, "read_only": False, "other": 1}


def test_did_skips_blocked_tools_and_failed_edits():
    rows = [_opens(),
            *_call("Edit", "t1", {"file_path": "/a.py"}, result="String to replace not found", error=True),
            *_call("Bash", "t2", {"command": "rm x"}, result="The user pressed Stop in the console. This tool did not run.",
                   error=True),
            *_call("Bash", "t3", {"command": "false"}, result="Exit code 1", error=True),        # 돌고 실패한 명령은 돌린 것이다
            *_call("Bash", "t4", {"command": "false"}, result="(출력)\nExit code: 1", error=True)]     # 다른 구동기의 꼴
    assert sentact.did(_turns(*rows), MID) == {"files": 0, "cmds": 2, "read_only": False, "other": 0}


def test_did_read_only_needs_nothing_but_reading():
    reads = [_opens(), *_call("Read", "t1", {"file_path": "/a"}), *_call("Grep", "t2", {"pattern": "x"})]
    assert sentact.did(_turns(*reads), MID) == {"files": 0, "cmds": 0, "read_only": True, "other": 2}
    sub = [_opens(), *_call("Read", "t1", {"file_path": "/a"}), *_call("Agent", "t2", {"prompt": "고쳐"})]
    assert sentact.did(_turns(*sub), MID)["read_only"] is False
    assert sentact.did(_turns(_opens()), MID) == {"files": 0, "cmds": 0, "read_only": False, "other": 0}


def test_did_counts_a_command_still_running():
    assert sentact.did(_turns(_opens(), td.tool_use("Bash")), MID)["cmds"] == 1


def test_did_none_when_the_rows_do_not_reach_the_message():
    assert sentact.did(_turns(td.tool_use("Bash")), MID) is None


@pytest.mark.parametrize("d,bg,text", [
    (_did(files=2, cmds=3), 0, "멈췄다 · 파일 2개 고침, 명령 3번"),
    (_did(files=1), 0, "멈췄다 · 파일 1개 고침"),
    (_did(cmds=1), 0, "멈췄다 · 명령 1번"),
    (_did(read_only=True, other=2), 0, "멈췄다 · 읽기만 했다"),
    (_did(), 0, "멈췄다"),
    (None, 0, "멈췄다 · 한 일은 못 읽었다"),
    (_did(cmds=3), 1, "멈췄다 · 명령 3번 · 뒤에서 1개 도는 중"),
], ids=["파일과 명령", "파일", "명령", "읽기만", "없음", "못 읽음", "뒤에서"])
def test_did_text(d, bg, text):
    assert sentact.did_text(d, bg) == text


def test_halted_reads_the_stop_gate_of_the_turn():
    def stop_row(msg):
        return {"type": "attachment", "timestamp": T(5), "attachment": {"type": "hook_stopped_continuation", "message": msg}}

    gate = f"{sessionctl.STOP_HEAD}3] 사용자가 관제소에서 멈춤을 눌렀다"
    assert sentact.halted(_turns(_opens(), stop_row(gate), td.turn_end()), MID) is True
    assert sentact.halted(_turns(_opens(), stop_row("다른 훅"), td.turn_end()), MID) is False
    assert sentact.halted(_turns(_opens(), td.turn_end()), MID) is False
    assert sentact.halted([], MID) is False


# ── 리뷰 고침 1 ───────────────────────────────────────────────────────────────

UNSENT, KEPT = "세션은 아직 이 글을 모른다", "세션은 이 글을 기억한다"
MOVE_SENT = {"name": DEST, "st": "sent", "due": None}


@pytest.mark.parametrize("name", ["Agent", "mcp__mail__send"])
def test_work_that_cannot_be_read_is_not_called_nothing(name):
    d = sentact.did(_turns(_opens(), *_call(name, "t1", {"prompt": "고쳐"})), MID)
    assert sentact.did_text(d) == "멈췄다 · 한 일은 못 읽었다"


def test_an_interrupted_subagent_did_work_and_a_blocked_one_did_not():
    cut = [_opens(), *_call("Agent", "t1", {}, result="[Request interrupted by user for tool use]", error=True)]
    assert sentact.did_text(sentact.did(_turns(*cut), MID)) == "멈췄다 · 한 일은 못 읽었다"
    blocked = [_opens(), *_call("Agent", "t1", {}, result="The user pressed Stop in the console. This tool did not run.",
                                error=True)]
    assert sentact.did_text(sentact.did(_turns(*blocked), MID)) == "멈췄다"


def test_counts_win_over_work_that_cannot_be_read():
    assert sentact.did_text(_did(files=1, other=1)) == "멈췄다 · 파일 1개 고침"
    assert sentact.did_text(_did(cmds=2, other=1)) == "멈췄다 · 명령 2번"
    assert sentact.did_text(_did(read_only=True, other=1)) == "멈췄다 · 읽기만 했다"


@pytest.mark.parametrize("args,foot", [
    (dict(chat=_row(fate="stop"), lad=_lad("recv"), stopping=True), UNSENT),
    (dict(chat=WAKING, lad=_lad("sent", ctx="waking"), stopping=True), UNSENT),
    (dict(chat=_row(fate="stop"), stopping=True), KEPT),                                  # 읽은 글의 「멈추는 중」
    (dict(chat=_row(fate="move", state="failed"), lad=_lad("lost"), moved=MOVE_SENT), "여기 세션은 이 글을 모른다"),
    (dict(chat=_row(fate="move", state="failed"), moved=MOVE_SENT), "여기 세션은 이 글을 기억한다"),   # 읽힌 failed
    (dict(chat=_row(fate="drop"), lad=_lad("lost")), UNSENT),
    (dict(chat=_row(fate="drop"), lad=_lad("recv")), KEPT),                               # 빼라는 줄과 함께 곧 읽힌다
], ids=["안 읽은 글", "깨우는 글", "읽은 글", "못 보내고 옮김", "읽고 옮김", "빼라고 했는데 못 감", "받음에서 뺌"])
def test_foot_follows_whether_the_session_read_it(args, foot):
    args = dict(args)
    assert _look(args.pop("chat", None), args.pop("lad", None), **args)["foot"] == foot


def test_solo_false_with_a_message_that_may_be_in_the_queue():
    later = "2026-12-24T10:00:30"
    unsure = _row(OTHER, 2, state="failed", reason=f"{sessionchat.UNSURE_FAIL} — 답이 없다", created=later, updated=later)
    assert sentact.solo(_turns(_opens()), [_row(), unsure], MID) is False
    assert sentact.solo(_turns(_opens()), [_row(), {**unsure, "reason": "세션이 꺼졌다"}], MID) is True
    assert sentact.solo(_turns(_opens(), _absorbed(OTHER)), [_row(), {**unsure, "via": "drop"}], MID) is True


@pytest.mark.parametrize("moved", [
    {"name": DEST, "st": "hold", "due": None}, {"name": DEST, "st": "after", "due": None},
    {"name": DEST, "st": "", "due": None},
], ids=["때를 모르는 hold", "모르는 값", "빈 값"])
def test_only_a_sent_destination_is_called_moved(moved):
    got = _look(MOVED, moved=moved)
    assert (got["line"], got["icon"], got["cls"]) == (f"「{DEST}」로 옮기는 중", "more", "")


def test_stop_mark_alone_means_stopping_only_while_waking():
    for lad in (_lad("recv"), _lad("sent")):
        assert _look(_row(fate="stop"), lad)["line"] == "받음"
    # 등록부에 선 뒤 첫 글을 읽기 전 — 행은 `sent` 이고 사다리가 깨우는 중이다
    assert _look(_row(fate="stop"), _lad("recv", ctx="waking"))["line"] == "멈추는 중"


def test_parked_relay_message_is_not_lost():
    row = _row(state="held", via="relay", sid="", mode="socket", resend_of=None, reason="first")
    lads = transcript.ladders([td.user("앞 일", ts=T(0))], [row], alive=True, forwarding=False)
    assert lads[MID]["st"] == "lost"                         # 사다리는 받아 둔 글을 모른다
    got = _look(row, lads[MID], relay_n=8)
    assert (got["line"], got["icon"], got["cls"]) == ("8회차가 뜨면 보냄", "undo", "")
    held = {**row, "via": "", "sid": td.SID}                  # 깨우는 줄의 글을 못 넘긴 것은 못 보낸 것이다
    lads = transcript.ladders([td.user("앞 일", ts=T(0))], [held], alive=True, forwarding=False)
    assert _look(held, lads[MID])["line"].startswith("전달 안 됨 · ")


@pytest.mark.parametrize("name", ["Edit", "Write"])
def test_an_edit_without_a_result_counts_only_while_the_turn_runs(name):
    edit = td.tool_use(name, "t1", {"file_path": "/a.py"})
    assert sentact.did(_turns(_opens(), edit), MID)["files"] == 1
    assert sentact.did(_turns(_opens(), edit, td.turn_end()), MID)["files"] == 0
    assert sentact.did(_turns(_opens(), edit, td.user("[Request interrupted by user]", ts=T(5))), MID)["files"] == 0
    assert sentact.did(_turns(_opens(), edit, td.cost_state()), MID)["files"] == 0       # 세션 프로세스가 끝났다
    assert sentact.did(_turns(_opens(), edit, td.turn_user("다음 일", "p2", ts=T(6))), MID)["files"] == 0


MAYBE = "세션이 받았을 수도 있다"
_UNSURE = f"{sessionchat.UNSURE_FAIL} — 답이 없다"


@pytest.mark.parametrize("args", [
    dict(chat=_row(state="failed", reason=_UNSURE), lad=_lad("lost", why=_UNSURE)),
    dict(chat=_row(state="failed", reason=_UNSURE, fate="move"), lad=_lad("lost", why=_UNSURE), moved={"name": DEST, "st": "sent", "due": None}),
    dict(chat=_row(state="withdrawn", reason=_UNSURE, fate="move"), lad=_lad("drop"), moved={"name": DEST, "st": "sent", "due": None}),
    dict(chat=_row(state="failed", reason=_UNSURE, fate="move"), lad=_lad("lost", why=_UNSURE)),
    dict(chat=_row(state="failed", reason=_UNSURE, fate="drop"), lad=_lad("lost", why=_UNSURE)),
], ids=["못 감", "옮긴 못 간 글", "옮기며 거둔 글", "옮긴 행이 지워짐", "뺀 글"])
def test_unsure_message_may_have_arrived(args):
    assert _look(**args)["foot"] == MAYBE


def test_unsure_message_that_was_read_is_known():
    got = _look(_row(state="failed", reason=_UNSURE, fate="drop"), _lad("read", read=BASE))
    assert got["foot"] == "세션은 이 글을 기억한다"


def test_hold_without_a_due_time():
    got = _look(_row(state="hold"), _lad("sent"))
    assert (got["line"], got["ring"], got["icon"]) == ("곧 보냄", None, "undo")


def test_cut_turn_in_which_the_session_spoke():
    assert _look(lad=_lad(branch="cut", first=BASE))["line"] == "끊겼다"
    assert _look(lad=_lad(branch="cut", first=None))["line"] == "끊겼다 · 답이 없다"


@pytest.mark.parametrize("stopping,can_stop,busy,tail", [
    (False, True, True, "all"), (False, False, True, ""), (False, True, False, ""), (True, True, True, "unstop"),
    (True, False, False, "unstop")])
def test_tail_of_a_session(stopping, can_stop, busy, tail):
    assert sentact.tail(stopping, can_stop, busy) == tail
