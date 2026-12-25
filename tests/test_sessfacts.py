"""기록에서 나오는 사실(이슈 #20676 판 3) — `transcript.TailState` 를 거친 `now_line`·`block` 이 옛 답과 같고, `sessfacts.compute` 는
이어 읽어도 한 번에 읽은 답과 같다."""
import contextlib
import datetime
import itertools
import json
import os
import socket
import subprocess
import sys
import threading
import time

import machinewait
import pytest
import sessfacts
import sessionchat
import sessionchat_data as sd
import sessionctl
import sessionwake
import sessguard
import stuck
import tracker
import transcript
import transcript_data as td
from test_acct_dialog_20450 import APPROVED, FIN, OWNER
from test_transcript_limit import limit_row, login_row
from transcript_data import T

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ── 옛 몸통 — `rows` 를 바로 읽던 판정(a0636bf7d). 견줄 답이라 고치지 않는다

def _old_acct_dialog(rows, status, waiting_for, login):
    if status != "waiting" or not str(waiting_for or "").startswith("dialog") or not login:
        return False
    own, oorg = transcript.owner_of(rows)
    if not (own and login.get("uuid")) or own == login["uuid"]:
        return False
    return f"login:{own}:{oorg}>login:{login['uuid']}:{login.get('org') or ''}" not in (login.get("moves") or ())


def _old_block(rows, *, live, status, state, asked, waiting_for="", login=None):
    if asked and not live:
        return "gone"
    if transcript._held(rows):
        return "held"
    if transcript.limit_case(rows) and not (status == "busy" and transcript._spoken_after_limit(rows)):
        return "limit"
    t = transcript._open_tool(rows)
    if (t and t[0] == transcript.ASK_TOOL) or (t is None and transcript.late_card(rows)):
        return "card"                   # 마감으로 닫힌 카드도 답을 기다린다(이슈 #2391)
    if not asked:
        return "idle"
    if status == "busy":
        return "busy"
    if _old_acct_dialog(rows, status, waiting_for, login):
        return "acct"
    if status == "waiting" and (t or transcript.perm_wait(status, waiting_for)):
        return "perm"
    last = next((r for r in reversed(rows) if transcript._wanted(r) and r.get("type") in ("user", "assistant")), None)
    if state == "blocked" and last is not None and last.get("type") == "assistant" and transcript._texts(last):
        return "ask"
    return "idle"


def _old_now_line(rows, *, reg, has_file=True, ask_state="", perm_pending=False, perm_open=False, perm_answered=False, pending=False,
                  waking_t0=None, stop=False, killing=False, machine=None, want=None):
    def K(kind, **kw):
        return {"kind": kind, "tool": None, "turn_t0": None, "at": None, "pending": False, "limit": None, "sub": "",
                **kw}

    def busy(sub):
        tn = (transcript.turns(rows) or [None])[-1]
        t0 = transcript._ms(tn["start"]) if tn and tn["end"] is None and tn["key"] != "tail" and not tn["proc_end"] else None
        return K("busy", tool=t, turn_t0=t0 if t0 is not None else (reg.get("status_at") or None), sub=sub)

    if reg is None:
        return K("unknown")
    if not reg:
        if waking_t0 is not None:
            return K("waking", at=waking_t0)
        return K("gone", at=transcript._ms(transcript._last_ts(rows))) if has_file else K("new")
    if waking_t0 is not None:
        return K("waking", at=waking_t0)
    t, st = transcript.open_tool_at(rows), reg.get("status") or ""
    if t and t["name"] == transcript.ASK_TOOL:
        return K("card", tool=t)
    if perm_open:
        return K("perm", tool=t if st == "waiting" else None)
    if st == "waiting" and perm_answered:
        return busy("")
    if st == "waiting":
        if t:
            return K("perm" if perm_pending else "perm_term", tool=t)
        return K("perm_term" if transcript.perm_wait(st, reg.get("waiting_for")) else "wait")
    if st == "idle" and ask_state == "blocked" and transcript._ends_with_say(rows):
        if (machine or want == "") and not (transcript._held(rows) or transcript.limit_case(rows) or transcript.late_card(rows)):
            return busy("kill") if killing else K(machine.kind, wait=machine) if machine else K("still")
        if not transcript.limit_case(rows):          # 한도·로그인 끊김 글로 선 세션은 물음이 아니라 아래 한도 갈래다(이슈 #20290, `block` 차례)
            return K("ask")
    if transcript._held(rows):
        return K("held")
    lim = transcript.limit_case(rows)          # 로그인 끊김도 같은 갈래(이슈 #20290)
    if lim and not (st == "busy" and transcript._spoken_after_limit(rows)):
        return K("limit", limit=lim)
    if st == "busy" and stop:
        return busy("stop")
    if killing:
        return busy("kill")
    if st == "busy":
        return busy("")
    if st == "idle":
        # 마지막 턴이 닫혔을 때만(turn_duration 또는 Esc 행) 그 끝 시각 — 끝 행이 아직 안 쓰였으면(등록부가 먼저 idle)
        # 앞 턴의 끝 시각이 아니라 시각 없음이다(R29·Task 11 (b)). 끝 행이 오면 기록 stat 이 도장을 움직여 다시 그린다.
        tn = (transcript.turns(rows) or [None])[-1]
        return K("idle", at=transcript._ms(tn["end"]["ts"]) if tn and tn["end"] else None, pending=pending,
                 sub="stopped" if stop else "")
    return K("shell" if st == "shell" else "unknown")


# ── 기록의 갈래

ASK = {"questions": [{"header": "범위", "question": "어디까지?\n둘째 줄 😀", "options": [{"label": "하나"}, {"label": "둘"}]}]}
CARD = td.tool_use("AskUserQuestion", "q", ASK, ts=T(3))
BASH = td.tool_use("Bash", "b", {"command": "sleep 8"}, ts=T(3))
LATE = [td.turn_user("일", "p1", ts=T(1)), CARD, td.tool_result("q", transcript.CARD_DEADLINE_MARKS[0] + " …", ts=T(4), error=True)]
SAID = td.answer("어느 쪽으로 할까요?", ts=T(5))
MARKED = td.queued(f"{td.HEAD}\n하나로", ts=T(6))
ESC = td.user(transcript.INTERRUPT_HEAD + " for tool use]", ts=T(5))
HOOK_BACK = dict(td.user("멈춤 훅이 되돌린 글", ts=T(6)), rowSource="hook")
BLANK = td.answer("  ", ts=T(5))
OPEN = td.turn_user("일", "p1", ts=T(1))
DONE = [OPEN, BASH, td.tool_result("b", ts=T(4)), SAID, td.turn_end(ts=T(6))]

CASES = {
    "빈 기록": [],
    "시각 없는 줄": [{"type": "user", "message": {"role": "user", "content": "x"}}],
    "글 아닌 시각": [dict(SAID, timestamp=7)],
    "딴 갈래의 시각이 마지막": [SAID, td.queue_op("enqueue", "x", ts=T(9))],
    "열린 카드": [OPEN, CARD],
    "꼬리에서 시작한 카드": [CARD],
    "답한 카드": [OPEN, CARD, td.tool_result("q", ts=T(4))],
    "늦은 카드": LATE,
    "늦은 카드 뒤 글": LATE + [SAID],
    "늦은 카드 뒤 훅 글": LATE + [SAID, HOOK_BACK],
    "늦은 카드 뒤 큐에 든 답": LATE + [SAID, MARKED],
    "늦은 카드 뒤 사람 글": LATE + [SAID, td.user("하나", ts=T(8))],
    "열린 도구": [OPEN, BASH],
    "도구 뒤 프로세스 끝": [OPEN, BASH, td.cost_state()],
    "카드 뒤 프로세스 끝": [OPEN, CARD, td.cost_state()],
    "프로세스 끝 뒤 이어 띄움": [OPEN, BASH, td.cost_state(), td.tool_result("b", "Tool call interrupted", ts=T(7), error=True),
                       td.answer("No response requested.", ts=T(8), model="<synthetic>")],
    "나중 도구만 끝남": [OPEN, BASH, td.tool_use("Read", "r", {"file_path": "/a"}, ts=T(4)), td.tool_result("r", ts=T(5))],
    "이름 없는 도구": [OPEN, td.tool_use("", "n", {"x": 1}, ts=T(3))],
    "일하는 턴": [OPEN, SAID],
    "닫힌 턴": DONE,
    "닫힌 뒤 새 턴": DONE + [td.turn_user("또", "p2", ts=T(8))],
    "닫힌 뒤 기록만 남긴 알림": DONE + td.recorded_note("p3", ts=T(9)),
    "닫힌 턴의 끝에 시각이 없다": [OPEN, SAID, td.turn_end(ts="")],
    "꼬리 턴": [SAID],
    "꼬리 턴 닫힘": [SAID, td.turn_end(ts=T(6))],
    "끊긴 턴": [OPEN, BASH, ESC],
    "빈 글로 끝남": [OPEN, BLANK],
    "빈 글로 끝나고 닫힘": [OPEN, BLANK, td.turn_end(ts=T(6))],
    "구동기의 말": [td.driver_note("이어 갈 수 없다", ts=T(2))],
    "구동기의 말로 끝": DONE + [td.driver_note("이어 갈 수 없다", ts=T(9))],
    "붙들림": [OPEN, SAID, td.info(td.HELD)],
    "붙들렸다 풀림": [OPEN, SAID, td.info(td.HELD), td.info(td.RELEASED)],
    "붙들린 카드": [OPEN, CARD, td.info(td.HELD)],
    "세션 한도": [td.user("시작"), limit_row()],
    "세션 한도 닫힘": [td.user("시작"), limit_row(), td.turn_end(ts="2026-10-20T02:58:01.000Z")],
    "한도 뒤 사람 글": [td.user("시작"), limit_row(), td.user("이어서", ts="2026-10-20T03:00:00.000Z")],
    "한도 뒤 답": [td.user("시작"), limit_row(), td.answer("이어 갑니다", ts="2026-10-20T03:01:00.000Z")],
    "한도와 열린 도구": [OPEN, BASH, limit_row()],
    "로그인 끊김": [td.user("시작"), login_row()],
    "로그인 뒤 사람 글": [td.user("시작"), login_row(), td.user("이어서", ts="2026-10-20T03:00:00.000Z")],
    "계정 확인 창": [OWNER, SAID],
    "계정 확인 창과 도구": [OWNER, OPEN, BASH],
    "부속 줄은 안 본다": [OPEN, SAID, dict(CARD, isSidechain=True)],
}
REGS = {"busy": {"status": "busy", "status_at": 11}, "idle": {"status": "idle", "status_at": 12},
        "waiting": {"status": "waiting", "status_at": 13, "waiting_for": "permission prompt"},
        "waiting-dialog": {"status": "waiting", "waiting_for": "dialog open"}, "shell": {"status": "shell"}, "없음": {}, "모름": None}
WAIT = machinewait.Wait("merge", (7,))
TURNS = [("has_file", False), ("ask_state", "blocked"), ("perm_pending", True), ("perm_open", True), ("perm_answered", True),
         ("pending", True), ("waking_t0", 5), ("stop", True), ("killing", True), ("machine", WAIT), ("want", ""), ("want", "무엇을?")]
KWS = [dict(c) for n in range(4) for c in itertools.combinations(TURNS, n)]


def _json(v):
    return json.loads(json.dumps(v))


def _through_json(rows):
    return transcript.TailState.from_json(_json(transcript.tail_state(rows).to_json()))


@pytest.mark.parametrize("name", CASES)
def test_now_line_and_block_equal_through_state(name):
    rows = CASES[name]
    state = _through_json(rows)
    for reg, kw in itertools.product(REGS.values(), KWS):
        want = _old_now_line(rows, reg=reg, **kw)
        assert transcript.now_line(rows, reg=reg, **kw) == want, (reg, kw)
        assert transcript.now_of(state, reg=reg, **kw) == want, (reg, kw)
    for reg, live, asked, st, login in itertools.product(
            REGS.values(), (True, False), (True, False), ("", "blocked", "working"), (None, FIN, APPROVED)):
        kw = dict(live=live, asked=asked, state=st, login=login, status=(reg or {}).get("status") or "",
                  waiting_for=(reg or {}).get("waiting_for") or "")
        want = _old_block(rows, **kw)
        assert transcript.block(rows, **kw) == want, kw
        assert transcript.block_of(state, **kw) == want, kw


def test_cases_reach_every_answer():
    """갈래 자료가 판정의 답을 빠짐없이 밟는다 — 빠지면 위 시험이 그 갈래를 안 잰 것이다."""
    kinds = {_old_now_line(r, reg=g, **k)["kind"] for r in CASES.values() for g in REGS.values() for k in KWS}
    assert kinds == {"unknown", "waking", "gone", "new", "card", "perm", "perm_term", "busy", "wait", "ask", "still", "merge", "held",
                     "limit", "idle", "shell"}
    blocks = {_old_block(r, live=l, asked=a, state=s, login=FIN, status=(g or {}).get("status") or "",
                         waiting_for=(g or {}).get("waiting_for") or "")
              for r in CASES.values() for g in REGS.values() for l in (True, False) for a in (True, False) for s in ("", "blocked")}
    assert blocks == {"gone", "held", "limit", "card", "idle", "busy", "acct", "perm", "ask"}


@pytest.mark.parametrize("name", CASES)
def test_state_survives_json(name):
    state = transcript.tail_state(CASES[name])
    assert _through_json(CASES[name]) == state
    assert _json(state.to_json()) == state.to_json()


# ── 파일에서 뽑기

def _tool_row(name, tid, inp, ts):
    return td.tool_use(name, tid, inp, ts=ts)


def _answered(tid, ts):
    return dict(td.tool_result(tid, ts=ts), toolUseResult={"answers": {"어디까지?": "하나"}})


# 카드 둘을 한 줄 시각에 열어 거꾸로 닫고, 하나는 열린 채 둔다. 도구 묶음이 여러 줄에 걸치고, 네 바이트 글자와 깨진 줄이 있다
LONG = [td.turn_user("가나다 😀", "p1", ts=T(1)), _tool_row("Skill", "s", {"skill": "x"}, T(2)), td.tool_result("s", ts=T(2)),
        _tool_row("AskUserQuestion", "q1", ASK, T(3)), _tool_row("AskUserQuestion", "q2", ASK, T(3)),
        _answered("q2", T(4)), _answered("q1", T(5)), td.answer("도구 끝 😀", ts=T(6)),
        _tool_row("Agent", "a", {"subagent_type": "opus", "run_in_background": True}, T(7)), _tool_row("Write", "w", {"file_path": "/가"}, T(8)),
        td.tool_result("w", ts=T(9)), _tool_row("AskUserQuestion", "q3", ASK, T(10)), td.tool_result("q3", "되물음", ts=T(11), error=True),
        td.answer("어느 쪽으로 할까요?", ts=T(12)), td.turn_end(ts=T(13)), td.turn_user("또", "p2", ts=T(14)),
        _tool_row("AskUserQuestion", "q4", ASK, T(15))]
RAW = (td.lines(LONG[:6]) + "{깨진 줄\n\n[1]\n" + td.lines(LONG[6:])).encode()


def _put(p, data):
    with open(p, "wb") as f:
        f.write(data)


def _add(p, data):
    with open(p, "ab") as f:
        f.write(data)


def _old_count(p):
    """줄 수의 옛 셈 — 온전한 줄 전부를 한 번에 센다."""
    with open(p, "rb") as f:
        return transcript.talk_lines(transcript._rows(f.read().split(b"\n")[:-1]), False)[0]


def _same(p, got):
    """이어 읽은 답이 한 번에 읽은 답과 같다 — 도장을 뺄 것 없이 통째로."""
    assert got == sessfacts.compute(p)


def _old_answers(p, got):
    rows = transcript.tail_rows(p)
    assert sessfacts.tail_of(got) == transcript.tail_state(rows)
    assert sessfacts.stuck_of(got) == stuck.read(rows)
    assert got["lines"] == _old_count(p)
    assert got["scan"] == transcript.scan(p)


def test_compute_matches_the_separate_reads_and_is_plain_json(tmp_path):
    p = str(tmp_path / "s.jsonl")
    _put(p, RAW)
    got = sessfacts.compute(p)
    st = os.stat(p)
    assert got["stamp"] == [st.st_mtime_ns, st.st_size] and got["v"] == sessfacts.VERSION
    assert got["scan_at"] == got["lines_at"] == len(RAW) and got["lines"] > 5
    assert _json(got) == got
    _old_answers(p, got)


def test_compute_grows_like_a_fresh_read(tmp_path):
    """아무 데서나 자른 앞부분에 이어 붙인다 — 줄 가운데와 여러 바이트 글자 가운데도 자른다. 앞 답은 JSON 을 거쳐 온다."""
    p = str(tmp_path / "s.jsonl")
    for cut in range(0, len(RAW) + 1, 5):          # 5 는 세 바이트와 네 바이트 글자의 모든 자리를 밟는다
        _put(p, RAW[:cut])
        got = _json(sessfacts.compute(p))
        if cut % 35 == 0:
            _old_answers(p, got)
        _add(p, RAW[cut:])
        _same(p, sessfacts.compute(p, got))
    for step in (1, 13, 97, 400):
        _put(p, b"")
        got = sessfacts.compute(p)
        for at in range(0, len(RAW), step):
            _add(p, RAW[at:at + step])
            if step > 1 or at % 5 == 0:
                got = _json(sessfacts.compute(p, got))
        _same(p, sessfacts.compute(p, got))


def test_compute_reads_only_what_was_added(tmp_path, monkeypatch):
    p = str(tmp_path / "s.jsonl")
    _put(p, RAW)
    prev = sessfacts.compute(p)
    keep = _json(prev)
    _add(p, td.lines([td.answer("하나 더", ts=T(20))]).encode())
    read = []
    real = sessfacts._lines
    monkeypatch.setattr(sessfacts, "_lines", lambda f, at, size: read.append(at) or real(f, at, size))
    sessfacts.compute(p, prev)
    assert read == [len(RAW), len(RAW)]
    assert prev == keep                              # 앞 답은 안 고친다 — 부른 쪽이 함께 쥐고 있다


def test_compute_restarts_when_the_file_shrinks(tmp_path):
    p = str(tmp_path / "s.jsonl")
    _put(p, RAW)
    prev = sessfacts.compute(p)
    _put(p, td.lines(LONG[:4]).encode())
    _same(p, sessfacts.compute(p, prev))
    _old_answers(p, sessfacts.compute(p, prev))


def test_compute_restarts_when_the_file_is_rewritten_longer(tmp_path):
    p = str(tmp_path / "s.jsonl")
    _put(p, td.lines(LONG[:6]).encode())
    prev = sessfacts.compute(p)
    _put(p, td.lines(LONG[7:] + LONG[7:]).encode())
    assert os.path.getsize(p) > prev["stamp"][1]
    _same(p, sessfacts.compute(p, prev))


def test_compute_drops_facts_of_other_code(tmp_path):
    p = str(tmp_path / "s.jsonl")
    _put(p, RAW)
    prev = dict(sessfacts.compute(p), v="딴 코드", lines=999)
    assert not sessfacts.ours(prev) and not sessfacts.ours(None)
    _same(p, sessfacts.compute(p, prev))


def test_compute_without_scan_keeps_the_previous_one(tmp_path):
    p = str(tmp_path / "s.jsonl")
    _put(p, RAW[:900])
    bare = sessfacts.compute(p, scan=False)
    assert bare["scan"] is None and bare["scan_at"] is None and bare["lines"] == sessfacts.compute(p)["lines"]
    full = sessfacts.compute(p, bare)
    _same(p, full)
    _add(p, RAW[900:])
    held = sessfacts.compute(p, full, scan=False)
    assert (held["scan"], held["scan_at"]) == (full["scan"], full["scan_at"])
    assert held["lines"] == sessfacts.compute(p)["lines"] and held["tail"] == sessfacts.compute(p)["tail"]
    _same(p, sessfacts.compute(p, held))


def test_compute_stops_at_the_size_it_stamped(tmp_path, monkeypatch):
    """크기를 잰 뒤에 붙은 줄은 안 읽는다 — 읽으면 도장은 옛것인데 답은 새것이다."""
    p = str(tmp_path / "s.jsonl")
    _put(p, RAW)
    want = sessfacts.compute(p)
    real = os.fstat

    def grow(fd):
        st = real(fd)
        _add(p, td.lines([td.answer("그새 붙은 글", ts=T(30))]).encode())
        return st
    monkeypatch.setattr(sessfacts.os, "fstat", grow)
    assert sessfacts.compute(p) == want


def test_compute_tail_is_the_last_512kb(tmp_path):
    p = str(tmp_path / "s.jsonl")
    _put(p, td.lines([CARD]).encode() + td.lines([td.answer("가" * 1000, ts=T(20))]).encode() * 300)
    got = sessfacts.compute(p)
    assert got["tail"]["tool"] is None and len(got["scan"]["cards"]) == 1
    _old_answers(p, got)


def test_compute_says_none_when_unreadable(tmp_path):
    assert sessfacts.compute(str(tmp_path / "없다.jsonl")) is None
    assert sessfacts.compute(str(tmp_path)) is None and sessfacts.compute(None) is None


# ── 깨진 줄 — 없는 셈 치고, 답이 나오던 물음에 던지지 않는다

def _msg(kind, content, **kw):
    return {"type": kind, "timestamp": T(40), "message": {"role": kind, "content": content}, **kw}


ODD = {
    "첨부가 글": {"type": "attachment", "attachment": "x", "timestamp": T(40)},
    "첨부가 목록": {"type": "attachment", "attachment": [1]},
    "반복이 수": {"type": "assistant", "message": {"content": [{"type": "text", "text": "글"}], "usage": {"input_tokens": 3, "iterations": 5}}},
    "사용량이 무한": {"type": "assistant", "message": {"content": [{"type": "text", "text": "글"}], "usage": {"input_tokens": 1e999}}},
    "메시지가 글": {"type": "user", "message": "hi", "timestamp": T(40)},
    "답 메시지가 글": {"type": "assistant", "message": "hi"},
    "메시지가 목록": {"type": "assistant", "message": [1], "timestamp": T(40)},
    "호출 id 가 객체": _msg("assistant", [{"type": "tool_use", "id": {"a": 1}, "name": "Bash", "input": {}}]),
    "카드 id 가 목록": _msg("assistant", [{"type": "tool_use", "id": ["q"], "name": "AskUserQuestion", "input": ASK}]),
    "호출 id 가 없다": _msg("assistant", [{"type": "tool_use", "name": "Bash"}]),
    "결과 id 가 목록": _msg("user", [{"type": "tool_result", "tool_use_id": [1], "content": "x"}]),
    "결과 id 가 없다": _msg("user", [{"type": "tool_result", "content": 7}], toolUseResult="x"),
    "스킬 입력이 글": _msg("assistant", [{"type": "tool_use", "id": "o1", "name": "Skill", "input": "x"}]),
    "글쓰기 입력이 목록": _msg("assistant", [{"type": "tool_use", "id": "o2", "name": "Write", "input": ["file_path"]}]),
    "보내기 입력이 수": _msg("assistant", [{"type": "tool_use", "id": "o3", "name": "SendMessage", "input": 5}]),
    "보낸 결과 id 가 객체": _msg("user", [{"type": "tool_result", "tool_use_id": {}, "content": "x"}], toolUseResult={"success": True, "msg_id": "m"}),
    "블록이 글": _msg("assistant", ["x", None, {"type": "text", "text": 5}, {"type": "tool_use"}]),
    "딴 줄의 호출": {"type": "system", "message": {"content": [{"type": "tool_use", "id": "o4", "name": "Bash", "input": {}}]}},
    "모르는 갈래의 호출": {"type": "딴것", "message": {"content": [{"type": "tool_use", "id": "o5", "name": "Bash", "input": {}}]}},
    "딴 줄의 결과": {"type": "attachment", "message": {"content": [{"type": "tool_result", "tool_use_id": "b"}]}},
    "시각이 객체": {"type": "user", "message": {"content": "글"}, "timestamp": {"a": 1}, "uuid": [1], "origin": "x", "turnPromptId": {"p": 1}},
    "시각이 첫해": _msg("user", '<cross-session-message from="uds:/a" from-name="#7 일">x') | {"timestamp": "0001-01-01T00:00:00"},
    "큐 글이 수": {"type": "queue-operation", "operation": ["remove"], "reason": 3, "content": 5},
}
Z = [td.tool_use("Bash", "z", ts=T(41)), td.tool_result("z", ts=T(42))]
WAITS = td.answer("#7 세션의 답을 기다립니다.", ts=T(50))       # 마지막 글이 이러면 `stuck` 이 줄을 끝까지 훑는다
BASES = {"빈 기록": [], "도는 도구": [OPEN, BASH], "닫힌 턴": DONE, "세션 답을 기다림": [OPEN, SAID, WAITS]}


@pytest.mark.parametrize("name", ODD)
def test_odd_rows_never_raise_and_continue_like_a_fresh_read(tmp_path, name):
    p = str(tmp_path / "s.jsonl")
    odd = ODD[name]
    for base in BASES.values():
        for rows in (base + [odd], [odd] + base, base + [odd, BLANK, WAITS], base + [odd, *Z]):
            state = _through_json(rows)
            for reg, kw in itertools.product(REGS.values(), ({}, {"ask_state": "blocked"}, {"ask_state": "blocked", "want": ""})):
                assert transcript.now_line(rows, reg=reg, **kw) == transcript.now_of(state, reg=reg, **kw)
                transcript.block(rows, live=True, status=(reg or {}).get("status") or "", state="blocked", asked=True)
            _put(p, b"")
            got = sessfacts.compute(p)
            for r in rows:
                _add(p, td.lines([r]).encode())
                got = _json(sessfacts.compute(p, got))
                assert got == sessfacts.compute(p), rows
            assert got["scan"] == transcript.scan(p) and sessfacts.tail_of(got) == state


def test_odd_rows_keep_the_answers_that_never_looked_at_them():
    odd = [{"type": "attachment", "attachment": "x"}]
    assert transcript.block(odd, live=True, status="idle", state="blocked", asked=True) == "idle"
    for reg, kind in ((None, "unknown"), ({}, "gone"), ({"status": "waiting"}, "wait"), ({"status": "shell"}, "shell")):
        assert transcript.now_line(odd, reg=reg)["kind"] == kind
    for name in ("반복이 수", "메시지가 글", "호출 id 가 객체"):
        assert transcript.block([ODD[name]], live=False, status="", state="", asked=True) == "gone"
        assert transcript.now_line([ODD[name]], reg=None)["kind"] == "unknown"
    # 반복을 못 읽어도 그 줄의 글은 글이다
    assert transcript.block([ODD["반복이 수"]], live=True, status="idle", state="blocked", asked=True) == "ask"
    # 짝을 못 맞추는 호출은 없는 셈이라 앞의 도구가 여전히 열려 있다
    assert transcript.now_line([OPEN, BASH, ODD["호출 id 가 객체"]], reg={"status": "busy"})["tool"]["id"] == "b"


def test_a_line_nested_too_deep_is_skipped(tmp_path):
    p = str(tmp_path / "s.jsonl")
    _put(p, td.lines([OPEN, SAID]).encode())
    want = sessfacts.compute(p)
    _add(p, b'{"a":' + b"[" * 200000 + b"\n")
    got = sessfacts.compute(p, want)
    assert got == sessfacts.compute(p) and (got["tail"], got["lines"], got["scan"]) == (want["tail"], want["lines"], want["scan"])


# ── 읽는 사이 바뀐 기록

STAGES = ["_edge", "_next", "_tail", "_count", "_scan", "_stuck"]
OTHER = td.lines([td.turn_user("딴 기록", "p9", ts=T(1)), *[td.answer("딴 글", ts=T(2)), td.turn_user("또", "p8", ts=T(3))] * 40]).encode()


def _meddle(monkeypatch, stage, when, do):
    """`compute` 의 그 걸음 앞이나 뒤에 한 번 끼어든다. 답 → 끼어들었나."""
    real, hit = getattr(sessfacts, stage), []

    def fn(*a, **k):
        if when == "앞" and not hit:
            hit.append(do())
        got = real(*a, **k)
        if when == "뒤" and not hit:
            hit.append(do())
        return got
    monkeypatch.setattr(sessfacts, stage, fn)
    return hit


@pytest.mark.parametrize("when", ["앞", "뒤"])
@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("grown", [False, True])
@pytest.mark.parametrize("to", [b"", RAW[:300], OTHER], ids=["비움", "줄임", "더 길게 다시 씀"])
def test_a_file_changed_while_reading_is_unread_or_right(tmp_path, monkeypatch, stage, when, grown, to):
    """읽는 사이 줄거나 다시 쓰인 기록은 못 읽은 것이다. 답을 냈으면 옛 내용이든 새 내용이든 한쪽의 답이고, 다음에 이어 읽으면 맞는다."""
    p = str(tmp_path / "s.jsonl")
    head = td.lines(LONG[:6]).encode()
    _put(p, head)
    prev = sessfacts.compute(p) if grown else None
    _put(p, head + td.lines(LONG[6:]).encode())
    size = os.path.getsize(p)
    assert len(OTHER) > size
    fair = [sessfacts.compute(p)]
    if len(to) >= size:
        _put(tmp_path / "t", to[:size])
        fair.append(sessfacts.compute(str(tmp_path / "t")))
    with monkeypatch.context() as m:
        hit = _meddle(m, stage, when, lambda: _put(p, to))
        got = sessfacts.compute(p, prev)
    if not hit:
        assert stage in ("_next", "_tail", "_count", "_stuck")          # 이어 읽을 때 안 거치는 걸음
        return
    assert got is None or {**got, "stamp": 0} in [{**f, "stamp": 0} for f in fair]
    _same(p, sessfacts.compute(p, got or prev))


@pytest.mark.parametrize("stage", ["_tail", "_count", "_scan"])
def test_a_file_emptied_before_a_read_is_not_an_empty_transcript(tmp_path, monkeypatch, stage):
    p = str(tmp_path / "s.jsonl")
    _put(p, RAW)
    _meddle(monkeypatch, stage, "앞", lambda: _put(p, b""))
    assert sessfacts.compute(p) is None


def test_more_text_on_a_line_already_counted(tmp_path):
    """줄바꿈 없이 끝난 온전한 줄은 `scan` 이 세지만, 그 줄에 글이 더 붙으면 다른 줄이다."""
    p = str(tmp_path / "s.jsonl")
    head, last = td.lines(LONG[:4]).encode(), td.lines(LONG[4:5]).encode().rstrip(b"\n")
    for more in (b"\n", b" \n", b"x\n", b" {", b" {}\n", last + b"\n", b"x\n" + last + b"\n", b"\n" + last):
        _put(p, head + last)
        got = sessfacts.compute(p)
        assert got["scan"] == transcript.scan(p) and len(got["scan"]["cards"]) == 2
        for at in range(len(more)):
            _add(p, more[at:at + 1])
            got = _json(sessfacts.compute(p, got, scan=at % 2 == 0))
            want = sessfacts.compute(p)
            assert at % 2 or got == want, (more, at)
        _same(p, sessfacts.compute(p, got))
        assert sessfacts.compute(p, got)["scan"] == transcript.scan(p)


@pytest.mark.parametrize("what", ["fifo", "symlink", "dir", "socket"])
def test_only_a_plain_file_is_read(tmp_path, monkeypatch, what):
    """재고 나서 여는 사이에 바뀐 자리일 수 있다. FIFO 를 그냥 열면 쓰는 쪽이 올 때까지 멈춘다."""
    p, real = tmp_path / "s.jsonl", tmp_path / "real.jsonl"
    real.write_bytes(RAW)
    if what == "fifo":
        os.mkfifo(p)
    elif what == "symlink":
        os.symlink(real, p)
    elif what == "dir":
        p.mkdir()
    else:
        with contextlib.closing(socket.socket(socket.AF_UNIX)) as s:
            monkeypatch.chdir(tmp_path)          # 소켓 경로는 107자까지다 — 긴 tmp_path 를 짧은 이름으로 묶는다
            s.bind(p.name)
    got = []
    t = threading.Thread(target=lambda: got.append(sessfacts.compute(str(p))), daemon=True)
    t.start()
    t.join(5)
    if t.is_alive():
        os.close(os.open(p, os.O_WRONLY | os.O_NONBLOCK))        # 막힌 스레드를 풀어 준다
        t.join(5)
        pytest.fail("여는 데서 멈췄다")
    assert got == [None]


def test_a_linked_project_folder_is_still_read(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "real" / "s.jsonl").write_bytes(RAW)
    os.symlink(tmp_path / "real", tmp_path / "linked")
    assert sessfacts.compute(str(tmp_path / "linked" / "s.jsonl")) == sessfacts.compute(str(tmp_path / "real" / "s.jsonl"))


def test_a_path_that_cannot_be_a_file_is_unread():
    for path in ("/tmp/a\0b", "\0", "/tmp/\ud800"):
        assert sessfacts.compute(path) is None and sessfacts.get(path) is None


# ── 붙은 줄만으로 꼬리의 답 잇기

@pytest.fixture
def tails(monkeypatch):
    """꼬리를 다시 읽은 횟수."""
    got, real = [], sessfacts._tail
    monkeypatch.setattr(sessfacts, "_tail", lambda f, size: got.append(size) or real(f, size))
    return got


def _bash(n):
    return td.tool_use("Bash", f"b{n}", {"command": "가" * 40}, ts=T(n % 60))


def _done(n):
    return td.tool_result(f"b{n}", "나" * 40, ts=T(n % 60))


def test_a_running_turn_never_rereads_the_tail(tmp_path, tails):
    """도구 호출과 결과와 글, 턴의 끝과 다음 글은 붙은 줄만으로 잇는다."""
    p = str(tmp_path / "s.jsonl")
    _put(p, td.lines([OPEN]).encode())
    got = sessfacts.compute(p)
    rows = [_bash(1), _done(1), td.answer("글", ts=T(2)), dict(OWNER, timestamp=T(2)), _bash(2), td.queued("큐", ts=T(3)), _done(2),
            td.queue_op("enqueue", "x", ts=T(4)), td.answer("다 됐다", ts=T(5)), td.turn_end(ts=T(6)), td.turn_user("또", "p2", ts=T(7)), _bash(3)]
    for r in rows:
        _add(p, td.lines([r]).encode())
        tails.clear()
        got = _json(sessfacts.compute(p, got, stuck=False))
        assert tails == []
        assert got["stuck"] is None or got["stuck"] == ["", None, None]
        want = sessfacts.compute(p)
        assert dict(got, stuck=None) == dict(want, stuck=None)
        tails.clear()
        assert sessfacts.compute(p, got) == want                 # `stuck` 을 물으면 늘 뽑힌 답이다


@pytest.mark.parametrize("name", CASES)
def test_every_case_continues_like_a_fresh_read(tmp_path, name):
    """어느 갈래에서 멈췄다 이어도, 어느 갈래의 줄이 붙어도 처음부터 읽은 답과 같다."""
    p = str(tmp_path / "s.jsonl")
    for then, more in CASES.items():
        _put(p, td.lines(CASES[name]).encode())
        got = sessfacts.compute(p)
        for r in more:
            line = td.lines([r]).replace("2026-09-30T", "2026-10-01T")
            for tid in "qbrn":                           # 도구 id 는 기록 안에서 되풀이되지 않는다
                line = line.replace(f'"{tid}"', f'"{tid}2"')
            _add(p, line.encode())
            got = sessfacts.compute(p, got)
            assert got == sessfacts.compute(p), then


def test_window_sliding_past_a_row_the_answer_leans_on(tmp_path, monkeypatch, tails):
    """읽는 창이 턴을 연 줄이나 열린 도구를 지나가면 다시 읽는다 — 붙은 줄만 보면 창 밖의 줄에 기댄 답이 남는다."""
    monkeypatch.setattr(transcript, "TAIL_BYTES", 2500)
    p = str(tmp_path / "s.jsonl")
    noise = {"type": "attachment", "attachment": {"type": "hook_success", "content": "다" * 150}, "timestamp": T(30)}
    bare = td.user("턴 표지가 없는 글", ts=T(9))
    turns = [OPEN, *(f(n) for n in range(1, 25) for f in (_bash, _done)), bare, *(f(n) for n in range(25, 40) for f in (_bash, _done)),
             _bash(40), *[noise] * 12, _done(40), td.turn_end(ts=T(50)), *[noise] * 12, td.turn_user("또", "p2", ts=T(51)), OWNER, *[noise] * 12]
    for step in (1, 2, 3, 5):
        _put(p, b"")
        got = sessfacts.compute(p)
        spliced = 0
        for i in range(0, len(turns), step):
            _add(p, td.lines(turns[i:i + step]).encode())
            tails.clear()
            got = sessfacts.compute(p, got, stuck=False)
            spliced += not tails
            assert dict(got, stuck=None) == dict(sessfacts.compute(p), stuck=None), (step, i)
        assert step > 1 or spliced > len(turns) / 2


@pytest.mark.parametrize("head", [[], [SAID, td.turn_end(ts=T(5))]], ids=["머리", "닫힌 턴 뒤"])
@pytest.mark.parametrize("opener", [td.queued("큐", ts=T(6)), td.queue_op("remove", td.HEAD, ts=T(6), reason="absorbed_mid_turn")], ids=["첨부", "흡수"])
def test_window_sliding_past_a_queued_row_that_opened_the_turn(tmp_path, monkeypatch, head, opener):
    """꼬리의 턴을 큐 글이 열었고 그 뒤에 사람 글이 왔으면, 큐 글이 창을 나간 뒤에는 사람 글이 턴을 여는 줄이다."""
    monkeypatch.setattr(transcript, "TAIL_BYTES", 2500)
    p = str(tmp_path / "s.jsonl")
    _put(p, td.lines([*head, opener, td.user("턴 표지가 없는 글", ts=T(9))]).encode())
    got = sessfacts.compute(p)
    kinds = [got["tail"]["turn_kind"]]
    for n in range(1, 14):
        _add(p, td.lines([_bash(n), _done(n)]).encode())
        got = sessfacts.compute(p, got)
        assert got == sessfacts.compute(p), n
        kinds.append(got["tail"]["turn_kind"])
    assert kinds[0] == "tail" and "" in kinds


# ── 산 세션의 기억

@pytest.fixture
def memo(monkeypatch):
    """빈 기억과 `compute` 를 부른 자리들."""
    monkeypatch.setattr(sessfacts, "_MEMO", {})
    got, real = [], sessfacts.compute
    monkeypatch.setattr(sessfacts, "compute", lambda path, prev=None, **kw: got.append(path) or real(path, prev, **kw))
    return got


def test_get_reads_an_unchanged_file_once(tmp_path, memo):
    p = str(tmp_path / "s.jsonl")
    _put(p, RAW)
    first = sessfacts.get(p)
    assert sessfacts.get(p) is first and memo == [p]
    _add(p, td.lines([td.answer("하나 더", ts=T(20))]).encode())
    assert sessfacts.get(p)["lines"] == first["lines"] + 1 and len(memo) == 2


def test_get_brings_scan_and_stuck_only_when_asked(tmp_path, memo):
    p = str(tmp_path / "s.jsonl")
    _put(p, td.lines(LONG[:14]).encode())
    assert sessfacts.get(p)["scan"] is None and sessfacts.get(p)["stuck"] is None
    assert sessfacts.get(p, scan=True)["scan"] == transcript.scan(p) and sessfacts.get(p)["stuck"] is None
    assert sessfacts.stuck_of(sessfacts.get(p, stuck=True)) == stuck.read(transcript.tail_rows(p)) and len(memo) == 3
    _add(p, td.lines(LONG[14:]).encode())
    sessfacts.get(p)
    got = sessfacts.get(p, scan=True)                    # 그새 꼬리만 앞서 갔어도 카드는 지금 것이다
    assert got["scan"] == transcript.scan(p) and len(got["scan"]["cards"]) == 4
    n = len(memo)
    sessfacts.get(p, scan=True)
    assert len(memo) == n


def test_get_takes_late_facts_within_the_lag(tmp_path, memo):
    p = str(tmp_path / "s.jsonl")
    _put(p, RAW)
    os.utime(p, ns=(0, 10 ** 18))
    first = sessfacts.get(p)
    _add(p, td.lines([td.answer("하나 더", ts=T(20))]).encode())
    os.utime(p, ns=(0, 10 ** 18 + 4 * 10 ** 9))
    assert sessfacts.get(p, lag_s=5) is first
    assert sessfacts.get(p) is not first
    os.utime(p, ns=(0, 10 ** 18))
    assert sessfacts.get(p, lag_s=5)["stamp"][0] == 10 ** 18        # 앞날의 사실은 늦은 것이 아니다


def test_get_says_none_when_unreadable_and_heals(tmp_path, memo):
    p = str(tmp_path / "s.jsonl")
    assert sessfacts.get(p) is None and sessfacts.get("") is None and sessfacts.get(None) is None
    _put(p, RAW)
    assert sessfacts.get(p)["lines"] > 5
    os.remove(p)
    assert sessfacts.get(p) is None


def test_get_forgets_what_nobody_asks_and_stays_bounded(tmp_path, memo, monkeypatch):
    ps = [str(tmp_path / f"{i}.jsonl") for i in range(5)]
    for p in ps:
        _put(p, RAW)
    sessfacts.get(ps[0])
    sessfacts._MEMO[ps[0]].used -= sessfacts.KEEP_S + 1
    monkeypatch.setattr(sessfacts, "_SWEPT", [float("-inf")])
    sessfacts.get(ps[1])
    assert list(sessfacts._MEMO) == [ps[1]]
    monkeypatch.setattr(sessfacts, "MAX", 3)
    for p in ps[2:]:
        sessfacts.get(p)
    assert list(sessfacts._MEMO) == ps[2:]


def test_threads_asking_together_read_once(tmp_path, memo, monkeypatch):
    p, q = str(tmp_path / "s.jsonl"), str(tmp_path / "t.jsonl")
    _put(p, RAW)
    _put(q, RAW)
    inside, go, real = threading.Event(), threading.Event(), sessfacts.compute

    def slow(path, prev=None, **kw):
        if path == p:
            inside.set()
            assert go.wait(20)
        return real(path, prev, **kw)
    monkeypatch.setattr(sessfacts, "compute", slow)
    out = []
    ts = [threading.Thread(target=lambda: out.append(sessfacts.get(p))) for _ in range(6)]
    for t in ts:
        t.start()
    assert inside.wait(20)
    assert sessfacts.get(q)["lines"] > 5                 # 한 기록을 읽는 동안 다른 기록은 안 막힌다
    go.set()
    for t in ts:
        t.join(20)
    assert memo.count(p) == 1 and len(out) == 6 and all(x is out[0] for x in out)


# ── 머리 상태

def _ask(conn, state, *, ago=60, answered=None, tool="Bash"):
    now = datetime.datetime.now().replace(microsecond=0)
    at = lambda s: (now + datetime.timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%S")      # noqa: E731
    conn.execute("INSERT INTO perm_ask(key_hash,created_at,expires_at,session_id,tool_name,state,seen_at,answered_at) VALUES(?,?,?,?,?,?,?,?)",
                 (f"k{time.monotonic_ns()}", at(-ago), at(600), sd.SID, tool, state, at(0), None if answered is None else at(-answered)))
    conn.commit()


def _extras(conn, iid, monkeypatch):
    """이름 → 그 갈래를 세우는 일. 앞 갈래는 `_clear` 가 걷는다."""
    def waking():
        monkeypatch.setattr(sessionwake, "running", lambda sid: True)
        conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,state,text,created,updated) VALUES(?,?,'m1','resume','waking','글',?,?)",
                     (iid, sd.SID, "2026-10-20T12:00:00", "2026-10-20T12:00:00"))

    def kill():
        rid = tracker.add_session_ctl(conn, iid, sd.SID, "kill", detail=json.dumps({"pid": 4242}))
        assert rid
    return {"맨": lambda: None, "권한 요청": lambda: _ask(conn, "pending"), "닫힌 권한 요청": lambda: _ask(conn, "expired", ago=0),
            "방금 답한 권한 요청": lambda: _ask(conn, "allow", answered=1), "멈춤 표식": lambda: sessionctl.put_marker(sd.SID, 1, "p1", 0),
            "끄는 중": kill, "기계 일 기다림": lambda: monkeypatch.setattr(machinewait, "peek", lambda c, i: WAIT), "깨우는 중": waking}


def _clear(conn, monkeypatch):
    for t in ("perm_ask", "session_ctl", "issue_session_chat"):
        conn.execute(f"DELETE FROM {t}")
    conn.commit()
    sessionctl.drop_marker(sd.SID)
    monkeypatch.setattr(machinewait, "peek", lambda c, i: None)
    monkeypatch.setattr(sessionwake, "running", lambda sid: False)


@pytest.mark.parametrize("state", ["working", "blocked"])
def test_head_kind_equals_session_view(tmp_path, monkeypatch, conn, state):
    """상태 표시줄의 머리 상태는 대화 면의 지금 줄과 같다 — 기록의 갈래 × 등록부 × 권한 요청·깨움·멈춤·끄기·기계 일."""
    iid, now, seen = sd.issue_with_session(conn), time.time(), set()
    agents = sd.live(state=state)
    path = sd.rows_file(tmp_path, monkeypatch, [])
    regs = [None, []] + [[dict(sd.reg(), **{"waiting_for": "", **r})] for r in REGS.values() if r]
    for extra, put in _extras(conn, iid, monkeypatch).items():
        _clear(conn, monkeypatch)
        put()
        for name, rows in CASES.items():
            path.write_text(td.lines(rows))
            for reg in regs:
                v = sessionchat.session_view(conn, iid, sd.SID, agents=agents, registry=reg, now=now)
                got = sessionchat.head_kind(conn, iid, sd.SID, agents=agents, registry=reg, now=now)
                assert got == (v["nl"]["kind"], v["path"]), (extra, name, reg)
                seen.add(got[0])
    want = {"unknown", "waking", "gone", "card", "perm", "perm_term", "busy", "wait", "held", "limit", "idle", "shell"}
    assert seen == want | ({"ask", "still", "merge"} if state == "blocked" else set())


def test_head_kind_without_a_file_or_a_seat(tmp_path, monkeypatch, conn):
    iid = sd.issue_with_session(conn)
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "빈"))
    for reg, kind in (([sd.reg(status="busy")], "busy"), ([], "new")):
        v = sessionchat.session_view(conn, iid, sd.SID, agents={}, registry=reg)
        assert sessionchat.head_kind(conn, iid, sd.SID, agents={}, registry=reg, now=time.time()) == (kind, None) == (v["nl"]["kind"], v["path"])
    assert sessionchat.head_kind(conn, iid, sd.SID2, agents={}, registry=[sd.reg()], now=time.time()) is None


def test_ended_session_is_not_read_whole(tmp_path, monkeypatch, conn, memo):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, DONE)
    assert sessionchat.head_kind(conn, iid, sd.SID, agents={}, registry=[], now=time.time())[0] == "gone" and memo == []


def test_sessfacts_loads_without_the_tracker():
    """작업자 PC 에는 트래커 DB 가 없다."""
    out = subprocess.run([sys.executable, "-c", "import sys, sessfacts; print([m for m in ('tracker', 'sessionlist', 'sessionchat', "
                          "'statusbar') if m in sys.modules])"], cwd=WD, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "[]", out.stderr
