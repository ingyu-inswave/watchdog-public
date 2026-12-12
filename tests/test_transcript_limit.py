"""계정 한도로 멈춘 세션 찾기(이슈 #1163 Task 7) — 세션 기록의 한도 글 → `transcript.limit_hit`·`block`·맥박 세션 칸.

한도에 닿으면 CLI 가 `isApiErrorMessage` 가 선 assistant 행으로 글 하나를 남긴다. 아래 두 글은 실측(2026-10-03,
CLI 세션 기록)을 그대로 옮긴 것이다. 사람이나 모델이 쓴 글에 같은 낱말이 있어도 한도가 아니다."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import acctroom  # noqa: E402
import flow  # noqa: E402
import limitcase  # noqa: E402
import sessionchat  # noqa: E402
import sessguard  # noqa: E402
import sessionlist as sl  # noqa: E402
import tracker  # noqa: E402
import transcript  # noqa: E402
import transcript_data as td  # noqa: E402
# 맥박 시험은 test_executor_beat 의 자리 도구(임시 등록부·잡·세션 기록)를 그대로 쓴다
from helpers import write_session  # noqa: E402

SESSION_TEXT = "You've hit your session limit · resets 7:20pm (Asia/Seoul)"
WEEKLY_TEXT = "You've hit your weekly limit · resets Oct 5, 2pm (Asia/Seoul)"


LOGIN_TEXT = "Please run /login · API Error: 401 {\"type\":\"error\",\"error\":{\"type\":\"authentication_error\",\"message\":\"OAuth token has expired\"}}"


def login_row(text=LOGIN_TEXT, ts="2026-10-20T02:58:00.000Z"):
    r = td.answer(text, ts=ts)
    r["isApiErrorMessage"] = True
    r["error"] = "authentication_failed"
    return r


def limit_row(text=SESSION_TEXT, ts="2026-10-20T02:58:00.000Z"):
    r = td.answer(text, ts=ts)
    r["isApiErrorMessage"] = True
    r["error"] = "rate_limit"
    return r


def test_session_limit_detected():
    rows = [td.user("시작"), td.answer("하는 중"), limit_row()]
    hit = transcript.limit_hit(rows)
    assert (hit["window"], hit["resets"]) == ("session", "7:20pm (Asia/Seoul)")


def test_weekly_limit_detected():
    hit = transcript.limit_hit([td.user("시작"), limit_row(WEEKLY_TEXT)])
    assert (hit["window"], hit["resets"]) == ("weekly", "Oct 5, 2pm (Asia/Seoul)")


def test_limit_hit_carries_uuid_and_timestamp():
    """한도 줄의 uuid 와 시각이 결과에 실린다(이슈 #20275 — 한도 깨우기가 줄 단위로 한 번만 깨운다). 없으면 빈 글."""
    r = limit_row(ts="2026-12-09T14:07:00.000Z")
    r["uuid"] = "u-1"
    hit = transcript.limit_hit([td.user("시작"), r])
    assert hit["uuid"] == "u-1" and hit["at"] == "2026-12-09T14:07:00.000Z"
    assert (hit["window"], hit["resets"]) == ("session", "7:20pm (Asia/Seoul)")
    bare = limit_row()
    bare.pop("uuid", None)
    bare.pop("timestamp", None)
    hit = transcript.limit_hit([td.user("시작"), bare])
    assert hit["uuid"] == "" and hit["at"] == ""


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


def test_block_label_exists_for_limit():
    # 지금 줄 글은 판정(`limitcase`)이 쓴다 — 거짓 약속 글(NOW_TEXT["limit"])은 걷었다(이슈 #20290 Task 6)
    assert "limit" not in sessionchat.NOW_TEXT and sessionchat.NOW_KIND["limit"][2] == "계정 한도"
    assert sessionchat.LIMIT_NOW_LABEL["limit"] == "계정 한도" and "계정 한도" in sessionchat.LIMIT_NOW_BARE["limit"]


def test_block_resumed_busy_session_is_not_limit():
    """한도 뒤에 사람이 다시 말을 걸어 도는 중(busy)이면 첫 assistant 줄이 쓰이기 전에도 한도로 멈춘 것이 아니다."""
    rows = [td.user("시작"), limit_row(), td.user("계속")]
    assert transcript.block(rows, live=True, status="busy", state="", asked=True) == "busy"
    # 같은 기록이라도 멈춰 있으면(busy 아님) 한도 글이 마지막 assistant 줄이라 한도다
    assert transcript.block(rows, live=True, status="idle", state="", asked=True) == "limit"


# ── 세션 목록 한 줄: 「계정 한도 · <때>」(이슈 #20290 Task 5, 시안 3절 빈칸 18) ──

# 계정 스냅숏이 없는 시험 자리 — 판정(`limitcase`)은 사람 몫 「풀릴 때 모름」이다
LINE = "계정 한도 · 풀릴 때 모름"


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
    """상태 줄은 판정 글(`limit_line`) — 흐른 분·재설정 원문을 싣지 않는다."""
    s = _sig(block="limit", block_min=12, limit_resets="7:20pm (Asia/Seoul)", limit_why="limit")
    assert sl.LIMIT_LINE == "계정 한도"
    assert sl.status_line(sl.Verdict("wait", "limit"), s, {"limit_line": "계정 한도 · 00:00 깨움"}) == "계정 한도 · 00:00 깨움"
    assert sl._wait_min(sl.Verdict("wait", "limit"), s, {}) == 12


def test_status_line_limit_without_judgement():
    assert sl.status_line(sl.Verdict("wait", "limit"), _sig(block="limit"), {}) == "계정 한도"


def test_limit_line_composes_the_tail():
    assert sl.limit_line({"why": "limit", "tail": "00:00 깨움"}) == "계정 한도 · 00:00 깨움"
    assert sl.limit_line({"why": "limit", "tail": "곧 깨움"}) == "계정 한도 · 곧 깨움"
    assert sl.limit_line({"why": "limit", "tail": "계정 한도 · 00:00 풀림"}) == "계정 한도 · 00:00 풀림"
    assert sl.limit_line({"why": "login", "tail": "계정 바뀌면 깨움"}) == "로그인 끊김 · 계정 바뀌면 깨움"
    assert sl.limit_line({"why": "login", "tail": "로그인 끊김 · 자동으로 안 깨움"}) == "로그인 끊김 · 자동으로 안 깨움"


def test_status_line_ended_session_with_limit():
    s = _sig(live=False, ended="done", limit_resets="7:20pm (Asia/Seoul)", limit_why="limit")
    row = {"last_phase": "리뷰", "stop_min": 5, "limit_line": "계정 한도 · 곧 깨움"}
    assert sl.status_line(sl.Verdict("ended", "done"), s, row) == "계정 한도 · 곧 깨움"
    assert sl.status_line(sl.Verdict("ended", "next"), s, row) == "계정 한도 · 곧 깨움"
    assert sl.status_line(sl.Verdict("wait", "relaunch"), s._replace(relaunch=True), row) == "계정 한도 · 곧 깨움"
    login = _sig(live=False, ended="cut", limit_why="login")       # 로그인 끊김은 재설정 글이 없다
    assert sl.status_line(sl.Verdict("ended", "done"), login, dict(row, limit_line="로그인 끊김 · 계정 바뀌면 깨움")) == \
        "로그인 끊김 · 계정 바뀌면 깨움"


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
    limitcase.clear_cache()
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
    assert (r["limit"]["owner"], r["limit"]["tail"], r["limit_resets"]) == ("human", LINE, "7:20pm (Asia/Seoul)")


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


# ── 로그인 끊김(이슈 #20290, 설계서 4.3) — 한도와 같은 갈래 `limit`, 까닭 `login` ──

def test_login_hit_last_row():
    r = login_row()
    r["uuid"] = "u-9"
    hit = transcript.login_hit([td.user("시작"), td.answer("하는 중"), r])
    assert hit == {"at": "2026-10-20T02:58:00.000Z", "uuid": "u-9", "why": "login"}
    assert transcript.limit_hit([td.user("시작"), r]) is None          # 한도 판정은 로그인 줄을 한도로 읽지 않는다


def test_login_hit_answered_after():
    rows = [td.user("시작"), login_row(), td.user("계속"), td.answer("이어서 합니다")]
    assert transcript.login_hit(rows) is None


def test_login_hit_needs_api_error_flag_and_prefix():
    assert transcript.login_hit([td.user("시작"), td.answer(LOGIN_TEXT)]) is None          # 표지 없는 글
    assert transcript.login_hit([td.user("시작"), login_row("Other API error")]) is None   # 머리가 다른 오류
    assert transcript.login_hit([td.user("시작"), limit_row()]) is None


def test_block_login_is_limit():
    kw = dict(live=True, status="idle", state="blocked", asked=True)
    rows = [td.user("a"), login_row()]
    assert transcript.block(rows, **kw) == "limit"                      # 전에는 ask 로 읽혔다
    assert transcript.block(rows, live=True, status="", state="", asked=False) == "limit"
    # 한도와 같은 규칙 — 사람이 다시 말을 걸어 도는 중(busy)이면 아니다
    assert transcript.block(rows + [td.user("계속")], live=True, status="busy", state="", asked=True) == "busy"


def test_limit_hit_has_why():
    assert transcript.limit_hit([td.user("시작"), limit_row()])["why"] == "limit"


def _list_one(monkeypatch, last, *, live):
    conn = tracker.connect()
    try:
        _list_setup(conn, monkeypatch, [td.user("시작", ts="2026-10-20T02:40:00.000Z"), last], live=live)
        out, _notes = sl.list_rows(conn, now=dt.datetime(2026, 10, 20, 12, 0, 0))
    finally:
        conn.close()
    (r,) = out
    return r


def test_list_row_carries_limit_why_and_at(monkeypatch):
    """산 세션의 행이 `limit_why`·`limit_at` 을 싣는다(한도=limit, 로그인 끊김=login, 일반 세션=빈 글)."""
    r = _list_one(monkeypatch, limit_row(ts="2026-10-20T02:48:00.000Z"), live=True)
    assert (r["kind"], r["limit_why"], r["limit_at"]) == ("limit", "limit", "2026-10-20T02:48:00.000Z")
    r = _list_one(monkeypatch, login_row(ts="2026-10-20T02:49:00.000Z"), live=True)
    assert (r["kind"], r["limit_why"], r["limit_at"]) == ("limit", "login", "2026-10-20T02:49:00.000Z")
    r = _list_one(monkeypatch, td.answer("하는 중", ts="2026-10-20T02:50:00.000Z"), live=True)
    assert (r["limit_why"], r["limit_at"]) == ("", "")


def test_list_row_ended_session_carries_limit_info(monkeypatch):
    """끝난 세션(죽어서 `block` 이 비는 세션)도 마지막 줄이 한도·로그인이면 까닭·시각을 싣는다 — 한도 글이면 재설정 줄도 선다."""
    r = _list_one(monkeypatch, limit_row(ts="2026-10-20T02:48:00.000Z"), live=False)
    assert r["live"] is False
    assert (r["limit_why"], r["limit_at"]) == ("limit", "2026-10-20T02:48:00.000Z") and r["status"] == LINE
    r = _list_one(monkeypatch, login_row(ts="2026-10-20T02:49:00.000Z"), live=False)
    assert (r["limit_why"], r["limit_at"]) == ("login", "2026-10-20T02:49:00.000Z")
    r = _list_one(monkeypatch, td.answer("하는 중", ts="2026-10-20T02:50:00.000Z"), live=False)
    assert (r["limit_why"], r["limit_at"]) == ("", "")


def test_list_row_reads_the_judgement_with_a_snapshot(monkeypatch):
    """계정 스냅숏에 여유가 있으면 관제소 몫 「곧 깨움」 — 상태 줄과 행의 판정, 동작 판 재료(계정·깨우기 설정·오늘 깨운 수)가 같은 값이다."""
    now = dt.datetime(2026, 10, 20, 12, 0, 0)
    acctroom.publish([{"name": "edge04", "weekly_pct": 40, "resets_at": None, "session_pct": 10, "session_resets_at": None,
                       "active": True}], now=int(now.timestamp()))
    r = _list_one(monkeypatch, limit_row(ts="2026-10-20T02:48:00.000Z"), live=True)
    assert r["status"] == "계정 한도 · 곧 깨움"
    lim = r["limit"]
    assert (lim["owner"], lim["tail"], lim["mode"], lim["tries"]) == ("console", "곧 깨움", "any", 0)
    assert lim["acct"] == "edge04 · 이번 주 40%" and lim["at"] == dt.datetime(2026, 10, 20, 2, 48, tzinfo=dt.timezone.utc).timestamp()
    r = _list_one(monkeypatch, login_row(ts="2026-10-20T02:49:00.000Z"), live=False)
    assert r["status"] == "로그인 끊김 · 계정 바뀌면 깨움" and r["limit"]["why"] == "login"


def test_list_row_carries_the_limit_window(monkeypatch):
    """세션 목록 행이 한도 글의 창을 싣는다 — 재설정 글에 날짜가 없는 주간 한도도 대화 지금 줄과 같은 「이번 주 한도」 판정이 된다."""
    r = _list_one(monkeypatch, limit_row(ts="2026-10-20T02:48:00.000Z"), live=False)
    assert r["limit_window"] == "session"
    r = _list_one(monkeypatch, limit_row("You've hit your weekly limit · resets 12am (Asia/Seoul)", ts="2026-10-20T02:48:00.000Z"),
                  live=False)
    assert r["limit_window"] == "weekly"
    r = _list_one(monkeypatch, login_row(ts="2026-10-20T02:49:00.000Z"), live=False)
    assert r["limit_window"] == ""
