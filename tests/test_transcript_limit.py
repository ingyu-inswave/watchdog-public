"""계정 한도로 멈춘 세션 찾기(이슈 #1163 Task 7) — 세션 기록의 한도 글 → `transcript.limit_hit`·`block`·맥박 세션 칸.

한도에 닿으면 CLI 가 `isApiErrorMessage` 가 선 assistant 행으로 글 하나를 남긴다. 아래 두 글은 실측(2026-10-03,
CLI 세션 기록)을 그대로 옮긴 것이다. 사람이나 모델이 쓴 글에 같은 낱말이 있어도 한도가 아니다."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import executor_beat  # noqa: E402
import flow  # noqa: E402
import sessionchat  # noqa: E402
import sessguard  # noqa: E402
import sessionlist as sl  # noqa: E402
import tracker  # noqa: E402
import transcript  # noqa: E402
import transcript_data as td  # noqa: E402
# 맥박 시험은 test_executor_beat 의 자리 도구(임시 등록부·잡·세션 기록)를 그대로 쓴다
from helpers import write_session  # noqa: E402
from test_executor_beat import (  # noqa: E402,F401
    NOW, SID_A, _gone, _job, _owned, _paths, _register, _transcript)

SESSION_TEXT = "You've hit your session limit · resets 7:20pm (Asia/Seoul)"
WEEKLY_TEXT = "You've hit your weekly limit · resets Oct 5, 2pm (Asia/Seoul)"


def limit_row(text=SESSION_TEXT, ts="2026-10-20T02:58:00.000Z"):
    r = td.answer(text, ts=ts)
    r["isApiErrorMessage"] = True
    r["error"] = "rate_limit"
    return r


def test_session_limit_detected():
    rows = [td.user("시작"), td.answer("하는 중"), limit_row()]
    assert transcript.limit_hit(rows) == {"window": "session", "resets": "7:20pm (Asia/Seoul)"}


def test_weekly_limit_detected():
    assert transcript.limit_hit([td.user("시작"), limit_row(WEEKLY_TEXT)]) == {
        "window": "weekly", "resets": "Oct 5, 2pm (Asia/Seoul)"}


def test_plain_text_mentioning_limit_ignored():
    """`isApiErrorMessage` 가 없으면 같은 글이어도 한도가 아니다 — 모델이 인용했거나 사람이 붙여 넣은 것."""
    assert transcript.limit_hit([td.user("시작"), td.answer("Under the limit. Commit.")]) is None
    assert transcript.limit_hit([td.user("시작"), td.answer(SESSION_TEXT)]) is None
    assert transcript.limit_hit([limit_row("Under the limit. Commit.")]) is None


def test_limit_not_last_row_ignored():
    """한도 글 뒤에 사람이 다시 말을 걸어 assistant 답이 이어졌으면 풀린 것이다."""
    rows = [td.user("시작"), limit_row(), td.user("계속"), td.answer("이어서 합니다")]
    assert transcript.limit_hit(rows) is None


def test_sidechain_limit_ignored():
    sub = limit_row()
    sub["isSidechain"] = True
    assert transcript.limit_hit([td.user("시작"), td.answer("본 세션 답"), sub]) is None


def test_block_limit_comes_after_held_and_before_card():
    kw = dict(live=True, status="idle", state="blocked", asked=True)
    assert transcript.block([td.user("a"), limit_row()], **kw) == "limit"
    assert transcript.block([td.info(td.HELD), limit_row()], **kw) == "held"
    ask = td.tool_use("AskUserQuestion", tid="t9", inp={"questions": [{"question": "q"}]})
    assert transcript.block([limit_row(), ask], **kw) == "card"          # 카드가 뒤에 열렸으면 한도는 지난 일
    # 파일 근거만 보는 호출(asked 거짓)에서도 한도는 보인다
    assert transcript.block([limit_row()], live=True, status="", state="", asked=False) == "limit"


def test_block_gone_wins_over_limit():
    """끝난 세션은 `gone` 이 먼저다 — 그래서 한도 판정은 `limit_hit` 으로 따로 읽는다."""
    rows = [td.user("a"), limit_row()]
    assert transcript.block(rows, live=False, status="", state="", asked=True) == "gone"
    assert transcript.limit_hit(rows)["window"] == "session"


def test_block_label_exists_for_limit():
    assert "계정 한도" in sessionchat.NOW_TEXT["limit"] and sessionchat.NOW_KIND["limit"][2] == "계정 한도"


def test_limit_resets_in_beat_session_cell(_paths):
    _register(_paths, SID_A, 11)
    _job(SID_A)
    _transcript(SID_A, td.lines([td.user("시작"), limit_row()]))
    s = executor_beat.collect(_owned(SID_A), {}, [], now=NOW)["beat"]["sessions"][0]
    assert s["limit_resets"] == "7:20pm (Asia/Seoul)" and s["block"] == "limit"


def test_limit_resets_set_even_when_gone(_paths):
    """세션이 끝나 `block` 이 비었어도(살아 있지 않아 안 봄) `limit_resets` 는 있다 — 화면이 「계정 한도로 멈춤」을 보인다."""
    _job(SID_A)
    _transcript(SID_A, td.lines([td.user("시작"), limit_row(WEEKLY_TEXT)]))
    out = executor_beat.collect(_owned(SID_A), {}, [], now=NOW, misses=_gone(SID_A))
    s = out["beat"]["sessions"][0]
    assert s["live"] is False and s["block"] == ""
    assert s["limit_resets"] == "Oct 5, 2pm (Asia/Seoul)"


def test_limit_resets_empty_without_limit(_paths):
    _register(_paths, SID_A, 11)
    _job(SID_A)
    _transcript(SID_A, td.lines([td.user("시작"), td.answer("끝")]))
    s = executor_beat.collect(_owned(SID_A), {}, [], now=NOW)["beat"]["sessions"][0]
    assert s["limit_resets"] == ""


def test_block_resumed_busy_session_is_not_limit():
    """한도 뒤에 사람이 다시 말을 걸어 도는 중(busy)이면 첫 assistant 줄이 쓰이기 전에도 한도로 멈춘 것이 아니다."""
    rows = [td.user("시작"), limit_row(), td.user("계속")]
    assert transcript.block(rows, live=True, status="busy", state="", asked=True) == "busy"
    # 같은 기록이라도 멈춰 있으면(busy 아님) 한도 글이 마지막 assistant 줄이라 한도다
    assert transcript.block(rows, live=True, status="idle", state="", asked=True) == "limit"


# ── 세션 목록 한 줄: 「계정 한도로 멈춤 · 재설정 <글>」 ──

LINE = "계정 한도로 멈춤 · 재설정 7:20pm (Asia/Seoul)"


def _sig(**kw):
    base = dict(live=True, open_decisions=(), block="", block_min=None, tempo="", detail="",
                relaunch=False, sub_wait=False, quiet_min=None, machine_wait="")
    base.update(kw)
    return sl.Signals(**base)


def test_limit_is_a_waiting_kind_like_held_and_ask():
    """묶음: held·ask 와 같은 나를 기다림. 한도로 멈춘 세션이 「막힘」이나 「작업 중」으로 보이면 안 된다."""
    assert "limit" in sl.BLOCK_WAIT
    for tempo in ("", "blocked", "active"):
        assert sl.verdict(_sig(block="limit", tempo=tempo)) == sl.Verdict("wait", "limit")


def test_status_line_live_limit_session():
    s = _sig(block="limit", block_min=12, limit_resets="7:20pm (Asia/Seoul)")
    assert sl.status_line(sl.Verdict("wait", "limit"), s, {}) == LINE
    assert sl._wait_min(sl.Verdict("wait", "limit"), s, {}) == 12
    assert flow._WAIT_TEXT["limit"] == "계정 한도로 멈춤"


def test_status_line_limit_without_resets_text():
    assert sl.status_line(sl.Verdict("wait", "limit"), _sig(block="limit"), {}) == "계정 한도로 멈춤"


def test_status_line_ended_session_with_limit_resets():
    s = _sig(live=False, ended="done", limit_resets="7:20pm (Asia/Seoul)")
    row = {"last_phase": "리뷰", "stop_min": 5}
    assert sl.status_line(sl.Verdict("ended", "done"), s, row) == LINE
    assert sl.status_line(sl.Verdict("ended", "next"), s, row) == LINE
    assert sl.status_line(sl.Verdict("wait", "relaunch"), s._replace(relaunch=True), row) == LINE


def test_status_line_ordinary_sessions_unchanged():
    row = {"last_phase": "리뷰", "stop_min": 5}
    assert sl.status_line(sl.Verdict("ended", "done"), _sig(live=False, ended="done"), row) == "끝남 · 리뷰"
    assert sl.status_line(sl.Verdict("wait", "relaunch"), _sig(live=False, relaunch=True), row) == \
        "끊김 5분째 — 다음 회차 띄워야 함"
    assert sl.status_line(sl.Verdict("wait", "held"), _sig(block="held", block_min=3), row) == \
        "대화 글 승인 기다림 3분"
    # 살아 있는 일반 세션은 재설정 글이 비어 있다 — 한도 줄이 끼지 않는다
    assert sl.status_line(sl.Verdict("work", "working"), _sig(detail="Task 5"), {}) == "Task 5"


def _list_setup(conn, monkeypatch, rows, *, live):
    iid = tracker.create(conn, "한도 이슈", size="M")
    conn.execute(
        "INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin, attached_at)"
        " VALUES (?,?,?,?,?,?,?)", (iid, "i1", td.SID, "2026-10-20T11:00:00", td.SID[:8], "launch", ""))
    conn.commit()
    if live:
        write_session(os.environ["WATCHDOG_CLAUDE_SESSIONS"], td.SID, pid=4242, status="idle", proc_start="100")
        monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)
    d = os.path.join(os.environ["WATCHDOG_CLAUDE_PROJECTS"], "-x")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{td.SID}.jsonl"), "w", encoding="utf-8") as f:
        f.write(td.lines(rows))
    return iid


def test_list_live_limit_session_shows_the_line(monkeypatch):
    conn = tracker.connect()
    try:
        _list_setup(conn, monkeypatch, [td.user("시작", ts="2026-10-20T02:40:00.000Z"),
                                        limit_row(ts="2026-10-20T02:48:00.000Z")], live=True)
        out, _notes = sl.list_rows(conn, now=dt.datetime(2026, 10, 20, 12, 0, 0))
    finally:
        conn.close()
    (r,) = out
    assert (r["group"], r["kind"], r["status"]) == ("wait", "limit", LINE)


def test_list_ordinary_live_session_unchanged(monkeypatch):
    conn = tracker.connect()
    try:
        _list_setup(conn, monkeypatch, [td.user("시작", ts="2026-10-20T02:40:00.000Z"),
                                        td.answer("하는 중", ts="2026-10-20T02:48:00.000Z")], live=True)
        out, _notes = sl.list_rows(conn, now=dt.datetime(2026, 10, 20, 12, 0, 0))
    finally:
        conn.close()
    (r,) = out
    assert r["kind"] != "limit" and "계정 한도" not in r["status"]


def test_collect_team_reads_limit_resets_even_when_ended(monkeypatch):
    """팀 모드: 맥박 세션 칸의 `limit_resets` 가 Signals 로 간다 — 끝난 세션(live False)도."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "한도 팀", size="M")
        conn.execute(
            "INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin, attached_at)"
            " VALUES (?,?,?,?,?,?,?)", (iid, "i1", td.SID, "2026-10-20T11:00:00", td.SID[:8], "launch", ""))
        conn.commit()
        rnd = sl.rounds_of(conn, iid)[0]
        data = {"sid": td.SID, "live": False, "limit_resets": "7:20pm (Asia/Seoul)"}
        monkeypatch.setattr(sl, "sessview", lambda *a, **k: {"source": "beat", "state": "online", "data": data,
                                                              "received": "", "last_report": ""})
        sig = sl._collect_team(conn, rnd, now=dt.datetime(2026, 10, 20, 12, 0, 0), issue=None,
                               issue_live=False, latest=False)
        assert sig.live is False and sig.limit_resets == "7:20pm (Asia/Seoul)"
        data["limit_resets"] = ""
        sig = sl._collect_team(conn, rnd, now=dt.datetime(2026, 10, 20, 12, 0, 0), issue=None,
                               issue_live=False, latest=False)
        assert sig.limit_resets == ""
    finally:
        conn.close()
