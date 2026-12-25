"""대화 목록의 자료(`plainlist`, 이슈 #20544) — 상태, 묶음, 찾기, 메뉴 수, 기록 꼬리 다시 읽기.

세션은 `issue_session` 행과 산 목록 대역(`_agent`)이고 기록은 `WATCHDOG_CLAUDE_PROJECTS` 임시 폴더의 파일이다."""
import datetime as dt
import os
import re
import sqlite3
import threading

import pytest

import console
import dispatch
import issues
import menucount
import permask
import plainchat
import plainlist
import repos
import sessionctl
import talk
import textindex
import tracker
import transcript
import transcript_data as td
from helpers import sync_index

NOW = dt.datetime(2026, 12, 18, 18, 0, 0)
_N = iter(range(1, 10_000))


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    import teampromote
    monkeypatch.setattr(plainchat, "_rules", lambda: teampromote._secret_rules(values=[]))
    monkeypatch.setattr(transcript, "_NAMES_MEMO", {})


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _at(**ago):
    return NOW - dt.timedelta(**ago)


def _utc(d):
    return dt.datetime.fromtimestamp(d.timestamp(), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _loc(d):
    return d.strftime(plainchat._FMT)


def _sid(n=None):
    return f"{n or next(_N):08x}-1111-4222-8333-944455556666"


def _file(sid):
    return os.path.join(transcript.projects_root(), "-home-x", f"{sid}.jsonl")


def _write(sid, rows, at):
    os.makedirs(os.path.dirname(_file(sid)), exist_ok=True)
    with open(_file(sid), "w", encoding="utf-8") as f:
        f.write(td.lines(rows))
    os.utime(_file(sid), (at.timestamp(), at.timestamp()))
    transcript._NAMES_MEMO.clear()


def _write_keep_cache(sid, rows):
    """기록을 짓되 이름 기억은 비우지 않는다 — 기억이 데워진 뒤에 세션이 기록을 짓는 때를 흉내 낸다."""
    keep = dict(transcript._NAMES_MEMO)
    _write(sid, rows, _at(seconds=3))
    transcript._NAMES_MEMO.clear(); transcript._NAMES_MEMO.update(keep)


def _attach(conn, iid, sid, at, origin="launch"):
    tracker.add_session(conn, iid, "이름", sid, sid[:8])
    conn.execute("UPDATE issue_session SET created=?, origin=? WHERE issue_id=? AND claude_sid=?", (_loc(at), origin, iid, sid))
    conn.commit()


def _turn(text, at, *, say="답이다.", end=True, pid=None):
    """한 턴 — 사람 글, 답, 턴 끝."""
    pid = pid or f"p{next(_N)}"
    out = [td.turn_user(text, pid, ts=_utc(at))]
    if say:
        out.append(td.answer(say, ts=_utc(at)))
    return out + ([td.turn_end(ts=_utc(at), uuid=f"e-{pid}")] if end else [])


def _chat(conn, text="물음이다 여기에", *, at=None, repo="none", rows=None, say="답이다.", **cols):
    """대화 하나 → (번호, sid). `rows` 를 주면(기본은 답을 마친 한 턴) 세션과 기록도 만든다. `rows=()` 면 행만.
    막힌 세션은 `say` 가 물음일 때만 답을 기다린다(이슈 #20698)."""
    at = at or _at(hours=1)
    iid, _new = plainchat.create(conn, text, repo=repo, nonce="", now=at)
    sid = ""
    if rows != ():
        sid = _sid()
        _attach(conn, iid, sid, at)
        _write(sid, _turn(text, at, say=say) if rows is None else rows, at)
    if cols:
        plainchat._set(conn, iid, **cols)
    return iid, sid


def _agent(*pairs):
    """산 목록 — `(sid, state)` 들."""
    return {s[:8]: {"id": s[:8], "sid": s, "state": st, "status": "", "pid": "1", "kind": "background"} for s, st in pairs}


def _build(conn, scope=None, agents=None, **kw):
    return plainlist.build(conn, scope=scope, agents=agents if agents is not None else {}, now=NOW, **kw)


def _ids(page):
    return [(name, [r.id for r in rows]) for name, rows in page.groups]


def _row(conn, iid, **kw):
    return next(r for _n, rows in _build(conn, **kw).groups for r in rows if r.id == iid)


def _ask(conn, iid, text="지울까 — 1) 예 2) 아니오"):
    line = f"{tracker.DECISION_PREFIX} {text}"
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, line), line)
    conn.commit()


# ── 묶음과 차례 ─────────────────────────────────────────────────────────────

def test_groups_and_their_order(conn):
    old, _ = _chat(conn, at=_at(days=3))
    yest, _ = _chat(conn, at=_at(days=1))
    today, _ = _chat(conn, at=_at(hours=2))
    later, _ = _chat(conn, at=_at(hours=1))
    pin, _ = _chat(conn, at=_at(days=5), pinned_at=_loc(NOW))
    waits, sid = _chat(conn, at=_at(days=4), say="지울까?")
    failed, _ = _chat(conn, at=_at(days=6), rows=(), fail_kind="trust", fail_text="왜")
    held, _ = _chat(conn, at=_at(days=1, hours=1), rows=(), hold_at=_loc(_at(days=1, hours=1)))
    page = _build(conn, agents=_agent((sid, "blocked")))
    assert _ids(page) == [("나를 기다림", [waits, failed]), ("고정", [pin]), ("오늘", [later, today]),
                          ("어제", [yest, held]), ("12-15", [old])]
    assert page.more == "" and page.zero is None and page.elsewhere == 0


def test_pinned_chat_that_waits_stands_only_in_waiting(conn):
    iid, sid = _chat(conn, say="지울까?", pinned_at=_loc(NOW))
    page = _build(conn, agents=_agent((sid, "blocked")))
    assert _ids(page) == [("나를 기다림", [iid])] and page.groups[0][1][0].pinned


def test_last_year_is_not_mixed_with_this_year(conn):
    a, _ = _chat(conn, at=_at(days=3))
    b, _ = _chat(conn, at=_at(days=3 + 365))
    assert _ids(_build(conn)) == [("12-15", [a]), ("2025-12-15", [b])]


def test_five_state_words(conn):
    at = _at(minutes=2)
    want = {}
    iid, sid = _chat(conn, at=at, say="지울까?")
    want[iid] = ("나를 기다림", "wait")
    iid, sid2 = _chat(conn, at=at, rows=_turn("일", at, end=False))
    want[iid] = ("작업 중", "work")
    iid, _ = _chat(conn, at=at)
    want[iid] = ("새 답", "new")
    iid, _ = _chat(conn, at=at, read_at=_loc(NOW))
    want[iid] = ("", "")
    iid, _ = _chat(conn, at=at, rows=(), fail_kind="glitch")
    want[iid] = ("못 띄움", "fail")
    iid, _ = _chat(conn, at=at, rows=(), hold_at=_loc(at))
    want[iid] = ("계정 여유 기다림", "hold")
    got = {r.id: (r.state_word, r.state) for _n, rs in _build(conn, agents=_agent((sid, "blocked"), (sid2, "working"))).groups for r in rs}
    assert got == want
    assert {w for w, _i in plainlist.STATES.values()} == {"", "나를 기다림", "작업 중", "새 답", "못 띄움", "계정 여유 기다림"}


# ── 행의 글 ─────────────────────────────────────────────────────────────────

def test_second_line_is_the_first_sentence_of_the_last_answer(conn):
    at = _at(hours=1)
    say = "```\ncode 줄\n```\n## 결과\n\n- **디스크**가 82% 찼다. 로그를 지우면 된다."
    iid, _ = _chat(conn, at=at, rows=[*_turn("일", at, say="옛 답."), *_turn("둘", at, say=say)])
    assert _row(conn, iid).sub == "디스크가 82% 찼다."
    iid, _ = _chat(conn, at=at, rows=_turn("일", at, say="## 결과"))
    assert _row(conn, iid).sub == "결과"


def test_second_line_is_my_text_until_an_answer_comes(conn):
    at = _at(minutes=1)
    iid, sid = _chat(conn, "디스크 왜 찼어? 봐 줘", at=at, rows=_turn("일", at, say="", end=False))
    live = _agent((sid, "working"))
    assert _row(conn, iid, agents=live).sub == "나: 디스크 왜 찼어? 봐 줘"
    tracker.add_session_chat(conn, iid, sid, "c00000001", "socket", "그리고 메모리도", [])
    assert _row(conn, iid, agents=live).sub == "나: 그리고 메모리도"


def test_repo_name_only_when_everything_is_shown(conn):
    iid, _ = _chat(conn)
    assert _row(conn, iid).repo == repos.NO_REPO_NAME
    assert _row(conn, iid, scope="none").repo == ""


def test_open_card_question_is_the_second_line(conn):
    at = _at(minutes=1)
    rows = [*_turn("일", at, say="살펴봤다.", end=False),
            td.tool_use("AskUserQuestion", inp={"questions": [{"question": "어느 쪽으로 할까?"}]}, ts=_utc(at))]
    iid, sid = _chat(conn, at=at, rows=rows)
    r = _row(conn, iid, agents=_agent((sid, "working")))          # 카드가 열린 동안 세션은 도는 중으로 보인다
    assert (r.state, r.sub) == ("wait", "어느 쪽으로 할까?")


def _card(at, *, late=False):
    """질문 카드가 뜬 턴 — `late` 면 마감으로 닫히고 세션이 턴을 마쳤다(답은 아직 기다린다)."""
    tu = td.tool_use("AskUserQuestion", inp={"questions": [{"question": "어느 쪽?"}]}, ts=_utc(at))
    rows = [*_turn("일", at, say="살펴봤다.", end=False), tu]
    if not late:
        return rows
    res = {"type": "tool_result", "tool_use_id": tu["message"]["content"][0]["id"], "is_error": True, "content": transcript.CARD_DEADLINE_MARKS[0]}
    return [*rows, {"type": "user", "timestamp": _utc(at), "uuid": f"r{next(_N)}", "message": {"role": "user", "content": [res]}},
            td.answer("답을 기다린다.", ts=_utc(at)), td.turn_end(ts=_utc(at))]


def _seen(conn, iid, steps):
    """세션 목록이 차례로 바뀌는 동안의 (상태, 둘째 줄) 모음 — 기록은 그대로다."""
    return {(r.state, r.sub) for r in (_row(conn, iid, agents=a) for a in steps)}


def test_open_card_does_not_depend_on_the_agent_list(conn):
    """목록은 카드가 열린 동안 앞 턴의 `done` 이나 `working` 을 말하고, 못 읽거나 세션이 빠져 있기도 한다."""
    for ago in ({"seconds": 5}, {"minutes": 10}):
        at = _at(**ago)
        iid, sid = _chat(conn, at=at, rows=[*_turn("앞", _at(minutes=20)), *_card(at)])
        steps = [_agent((sid, "done")), _agent((sid, "working")), _agent((sid, "done")), {}, _agent((sid, "blocked"))]
        assert _seen(conn, iid, steps) == {("wait", "어느 쪽?")}, ago
        assert plainlist.waiting_count(conn, None) == 1
        iid2, sid2 = _chat(conn, at=at, rows=_card(at))
        assert _row(conn, iid2, agents={}).state == "wait"          # 세션이 빠진 뒤 처음 읽어도 같다
        for i in (iid, iid2):
            conn.execute("DELETE FROM plain_chat WHERE issue_id=?", (i,))
        conn.commit()


def test_card_closed_by_the_deadline_still_waits(conn):
    at = _at(minutes=10)
    rows = _card(at, late=True)
    for first in ("blocked", "done", None):
        iid, sid = _chat(conn, at=at, rows=rows)
        steps = [_agent((sid, first)) if first else {}, _agent((sid, "done")), {}]
        assert _seen(conn, iid, steps) == {("wait", "어느 쪽?")}, first
    _write(sid, [*rows, td.cost_state()], _at(minutes=5))            # 정리자가 세션을 껐다
    assert _row(conn, iid, agents={}).state == "wait"
    _write(sid, [*rows, *_turn("왼쪽", _at(minutes=4), say="했다.")], _at(minutes=4))
    assert _row(conn, iid, agents={}).state == "new"


def test_card_left_by_an_ended_process_is_not_a_question(conn):
    at = _at(minutes=10)
    iid, _ = _chat(conn, at=at, rows=[*_card(at), td.cost_state()])
    assert _row(conn, iid, agents=None).state == ""


@pytest.mark.parametrize("tool, can_answer", [("AskUserQuestion", True), ("Bash", False)])
def test_pending_request_waits_whatever_the_record_says(conn, monkeypatch, tool, can_answer):
    """카드와 요청이 열렸는지는 `perm_ask` 행이 말한다 — 기록 파일에 아직 안 실렸고 맥박이 끊겨도 마감 전이면 기다린다."""
    iid, sid = _chat(conn, at=_at(minutes=10))
    assert _row(conn, iid, agents=_agent((sid, "done"))).state == "new"
    conn.execute("INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, tool_name, tool_input, state, can_answer, seen_at)"
                 " VALUES ('h', '2026-01-01 00:00:00', '2999-01-01 00:00:00', ?, ?, '{}', 'pending', ?, '2026-01-01 00:00:00')",
                 (sid, tool, int(can_answer)))
    conn.commit()
    assert permask.open_by_sid(conn) == {} and permask.pending_sids(conn) == {sid}
    for agents in (_agent((sid, "done")), _agent((sid, "working")), {}, None):
        r = _row(conn, iid, agents=agents)
        assert (r.state, r.can_archive) == ("wait", False) and plainlist.waiting_count(conn, None) == 1
    conn.execute("UPDATE issue_session SET claude_sid=''")
    conn.commit()
    assert _row(conn, iid).state == "wait"                          # bg id 로도 짝짓는다
    conn.execute("UPDATE perm_ask SET state='answered'")
    conn.commit()
    assert _row(conn, iid).state == "new"


# ── 메뉴 수와 새 답 ─────────────────────────────────────────────────────────

def test_waiting_count_is_the_waiting_group(conn):
    _repo, sid = _chat(conn, repo="aa", say="지울까?")
    other, sid2 = _chat(conn, say="지울까?")
    _chat(conn, rows=(), fail_kind="trust")
    _chat(conn)
    moved, sid3 = _chat(conn, say="지울까?")
    plainchat.promote(conn, moved, "이슈가 됨")
    _chat(conn, rows=(), fail_kind="trust", archived_at=_loc(NOW))
    agents = _agent(*((s, "blocked") for s in (sid, sid2, sid3)))
    for scope, n in ((None, 3), ("aa", 1), ("none", 2), ("bb", 0)):
        page = _build(conn, scope=scope, agents=agents)
        assert sum(len(rs) for name, rs in page.groups if name == "나를 기다림") == n, scope
        assert plainlist.waiting_count(conn, scope) == n, scope


def test_menu_tally_carries_scopes_and_fresh(conn):
    _iid, sid = _chat(conn, repo="aa", say="지울까?")
    _chat(conn, rows=(), fail_kind="trust")
    _chat(conn, repo="aa")
    _build(conn, agents=_agent((sid, "blocked")))
    t = menucount.talk_count(conn)
    assert (t.n, dict(t.by), list(t.fresh)) == (2, {"aa": 1, "none": 1}, ["aa"])
    c = menucount.Counter({menucount.TALK: lambda: t}, clock=lambda: 5.0)
    assert "fresh" not in c.reply()
    c.tick()
    assert c.reply()["n"] == {"/talk": 2} and c.reply()["fresh"] == {"/talk": ["aa"]}


def test_fresh_needs_a_finished_turn_after_the_last_read(conn):
    at = _at(minutes=1)
    iid, _ = _chat(conn, at=at)
    assert _row(conn, iid).fresh and plainlist.has_fresh(conn, None) and not plainlist.has_fresh(conn, "aa")
    plainchat.seen(conn, iid, now=NOW)
    assert not _row(conn, iid).fresh and not plainlist.has_fresh(conn, None)
    busy, sid = _chat(conn, at=at, rows=_turn("일", at, end=False))
    assert not _row(conn, busy, agents=_agent((sid, "working"))).fresh


def test_chat_that_became_an_issue(conn):
    """제 날짜에 남고, 새 답도 나를 기다림도 아니다. 닫히면 닫혔다고 말한다(판단 42)."""
    iid, sid = _chat(conn)
    plainchat.promote(conn, iid, "이슈가 됨")
    page = _build(conn, agents=_agent((sid, "blocked")))
    r = page.groups[0][1][0]
    assert page.groups[0][0] == "오늘" and (r.issue_no, r.issue_closed, r.fresh, r.state) == (iid, False, False, "")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    assert _row(conn, iid).issue_closed


# ── 사람 답을 기다리는 것 — 권한 요청과 결정 ────────────────────────────────

def test_open_decision_and_permission_wait_for_me(conn):
    iid, _ = _chat(conn)
    _ask(conn, iid)
    r = _row(conn, iid)
    assert r.state == "wait" and "지울까" in r.sub and not r.can_archive
    with pytest.raises(plainchat.Refused):
        plainchat.archive(conn, iid)
    d = tracker.decisions(conn, iid, state="open")[0]
    tracker.defer_decision(conn, d["id"], True)
    assert _row(conn, iid).state == "new" and _row(conn, iid).can_archive
    at = _at(minutes=1)
    busy, sid = _chat(conn, at=at, rows=[*_turn("일", at, end=False), td.tool_use("Bash", ts=_utc(at))])
    permask.open_request(conn, {"tool_name": "Bash", "tool_input": {"command": "rm -rf build"}, "session_id": sid, "watch": True})
    r = _row(conn, busy, agents=_agent((sid, "working")))
    assert r.state == "wait" and "rm -rf build" in r.sub and plainlist.waiting_count(conn, None) == 1


def test_finished_chat_with_an_open_permission_cannot_be_archived(conn):
    iid, sid = _chat(conn)
    permask.open_request(conn, {"tool_name": "Bash", "tool_input": {"command": "rm x"}, "session_id": sid, "watch": True})
    r = _row(conn, iid)
    assert (r.state, r.can_archive) == ("wait", False)


def test_issue_row_says_only_working(conn):
    """이슈가 된 대화 — 일하는 중이면 말하고, 권한 요청을 기다리면 말하지 않는다(이슈 목록이 센다)."""
    at = _at(minutes=1)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, end=False))
    plainchat.promote(conn, iid, "이슈가 됨")
    live = _agent((sid, "working"))
    assert _row(conn, iid, agents=live).state == "work"
    permask.open_request(conn, {"tool_name": "Bash", "tool_input": {"command": "rm x"}, "session_id": sid, "watch": True})
    assert _row(conn, iid, agents=live).state == "" and plainlist.waiting_count(conn, None) == 0


def test_can_archive_agrees_with_the_refusal(conn):
    at = _at(minutes=2)
    done, _ = _chat(conn, at=at)
    busy, sid = _chat(conn, at=at, rows=_turn("일", at, end=False))
    asks, sid2 = _chat(conn, at=at)
    held, _ = _chat(conn, at=at, rows=(), hold_at=_loc(at))
    failed, _ = _chat(conn, at=at, rows=(), fail_kind="trust")
    agents = _agent((sid, "working"), (sid2, "blocked"))
    got = {r.id: r.can_archive for _n, rs in _build(conn, agents=agents).groups for r in rs}
    assert got == {done: True, busy: False, asks: True, held: False, failed: True}
    for iid, ok in got.items():
        if ok:
            plainchat.archive(conn, iid)
        else:
            with pytest.raises(plainchat.Refused):
                plainchat.archive(conn, iid)


# ── 범위, 쪽, 보관 ──────────────────────────────────────────────────────────

def test_scope_and_elsewhere(conn):
    a, _ = _chat(conn, "타워 디스크 봐 줘", repo="aa")
    b, _ = _chat(conn, "노트북 화면 봐 줘")
    assert _ids(_build(conn, scope="aa")) == [("오늘", [a])]
    assert _ids(_build(conn, scope="none")) == [("오늘", [b])]
    page = _build(conn, scope="none", q="타워")
    assert (page.groups, page.elsewhere, page.zero["q"]) == ([], 1, "타워")
    assert _build(conn, scope="bb").elsewhere == 2
    page = _build(conn, q="없는말")
    assert page.elsewhere == 0 and page.zero == {"q": "없는말", "arch": False, "archived": 0}


def test_pages_of_thirty(conn):
    made = [_chat(conn, at=_at(days=1, minutes=k), read_at=_loc(NOW))[0] for k in range(65)]
    pin, _ = _chat(conn, at=_at(days=9), pinned_at=_loc(NOW))
    seen, before, sizes = [], "", []
    while True:
        page = _build(conn, before=before)
        rest = [r.id for name, rs in page.groups if name != "고정" for r in rs]
        assert ([n for n, _r in page.groups][0] == "고정") == (before == "")
        seen += rest
        sizes.append(len(rest))
        before = page.more
        if not before:
            break
        assert re.fullmatch(r"[0-9T:.-]+", before)
    assert sizes == [30, 30, 5] and seen == made and pin not in seen


def test_waiting_and_pinned_are_not_paged(conn):
    for k in range(35):
        _chat(conn, rows=(), fail_kind="trust")
        _chat(conn, at=_at(days=2, minutes=k), pinned_at=_loc(NOW))
    assert [(n, len(r)) for n, r in _build(conn).groups] == [("나를 기다림", 35), ("고정", 35)]


def test_archived_view(conn):
    a, _ = _chat(conn, archived_at=_loc(NOW), pinned_at=_loc(NOW))
    page = _build(conn)
    assert page.groups == [] and page.zero == {"q": "", "arch": False, "archived": 1}
    page = _build(conn, arch=True)
    assert _ids(page) == [("오늘", [a])]
    assert page.groups[0][1][0].archived and not page.groups[0][1][0].can_archive


def _archived(conn, **kw):
    """답을 마치고 보관한 대화 → (번호, sid)."""
    iid, sid = _chat(conn, **kw)
    _build(conn)
    plainchat.archive(conn, iid)
    plainchat._set(conn, iid, archived_at=_loc(_at(minutes=30)))       # 시험의 때(`NOW`)로 — 아래 물음들은 보관한 뒤에 온다
    return iid, sid


def test_archived_chat_that_asks_comes_back(conn):
    """보관한 대화가 깨어나 물으면 목록과 메뉴 수에 선다. 깨어나 일만 하면 보관 그대로다."""
    at = _at(minutes=10)
    (blocked, s1), (card, s2), (quiet, s3), (perm, s4) = (_archived(conn) for _ in range(4))
    _write(s1, _turn("이어서", at, say="지울까?"), at)
    _write(s2, _card(at), at)
    _write(s3, _turn("이어서", at, say="했다."), at)
    _write(s4, _turn("이어서", at, end=False), at)
    live = _agent((s1, "working"), (s2, "working"), (s3, "done"), (s4, "working"))
    page = _build(conn, agents=live)
    assert _ids(page) == [("나를 기다림", [card])] and plainlist.waiting_count(conn, None) == 1
    live = _agent((s1, "blocked"), (s2, "working"), (s3, "done"), (s4, "working"))
    permask.open_request(conn, {"tool_name": "Bash", "tool_input": {"command": "rm x"}, "session_id": s4, "watch": True})
    page = _build(conn, agents=live)                                # 기록은 그대로고 목록과 요청만 바뀌었다
    assert _ids(page) == [("나를 기다림", [perm, card, blocked])] and plainlist.waiting_count(conn, None) == 3
    assert [bool(plainchat.get(conn, i)["archived_at"]) for i in (blocked, card, quiet, perm)] == [False, False, True, False]


def test_chat_archived_while_asking_stays_put_until_a_new_question(conn):
    """글로 묻고 쉬는 채로 보관하면 그 물음 그대로는 돌아오지 않고, 보관한 뒤의 새 물음에만 돌아온다(이슈 #20618)."""
    at = _at(minutes=10)
    iid, sid = _chat(conn, at=at, say="지울까?")
    live = _agent((sid, "blocked"))
    r = _row(conn, iid, agents=live)
    assert (r.state, r.can_archive) == ("wait", True)
    conn.execute("UPDATE plain_chat SET archived_at=? WHERE issue_id=?", (_loc(_at(minutes=5)), iid))
    conn.commit()
    _write(sid, _turn("일", at, say="지울까?"), _at(minutes=4))                    # 기록 파일만 다시 쓰였다 — 물음은 그대로다
    _build(conn, agents=live)
    assert plainchat.get(conn, iid)["archived_at"] and plainlist.waiting_count(conn, None) == 0
    _write(sid, [*_turn("일", at), *_turn("이어서", _at(minutes=2), say="이것도 할까?")], _at(minutes=2))
    _build(conn, agents=live)
    assert plainchat.get(conn, iid)["archived_at"] == "" and plainlist.waiting_count(conn, None) == 1


def test_archived_chat_comes_back_for_a_decision(conn):
    iid, _ = _archived(conn)
    _ask(conn, iid)
    assert _ids(_build(conn)) == [("나를 기다림", [iid])] and plainlist.waiting_count(conn, None) == 1
    issue, _ = _archived(conn)
    plainchat.promote(conn, issue, "이슈가 됨")
    conn.execute("UPDATE plain_chat SET archived_at=? WHERE issue_id=?", (_loc(NOW), issue))
    conn.commit()
    _ask(conn, issue)
    _build(conn)
    assert plainchat.get(conn, issue)["archived_at"]                 # 이슈가 된 대화의 물음은 이슈 목록이 보인다


def test_archiving_while_the_question_is_read_does_not_hide_it(conn, monkeypatch):
    iid, _ = _chat(conn, rows=_card(_at(minutes=5)), at=_at(minutes=5))
    _meanwhile(monkeypatch, lambda other: plainchat._set(other, iid, archived_at=_loc(_at(minutes=6))))
    assert _row(conn, iid).state == "wait"


def test_archiving_right_after_the_question_does_not_bounce_back(conn):
    """턴이 끝난 지 75초(`AGENT_LAG_S`) 안에는 물음이 아직 「마침」으로 읽힌다 — 그때 보관해도 나중에 같은 물음으로 되돌아오지 않는다."""
    at = _at(seconds=30)
    iid, sid = _chat(conn, at=at, say="지울까?")
    live = _agent((sid, "blocked"))
    plainlist.refresh(conn, agents=live, now=NOW)
    assert plainchat.get(conn, iid)["turn"] == "done"
    plainchat._set(conn, iid, archived_at=_loc(_at(seconds=10)))
    plainlist.refresh(conn, agents=live, now=NOW + dt.timedelta(minutes=2))
    got = plainchat.get(conn, iid)
    assert got["turn"] == "wait" and got["archived_at"]


# ── 찾기 ────────────────────────────────────────────────────────────────────

@pytest.fixture
def index(tmp_path, monkeypatch):
    """대화 색인을 짓는 손잡이 — `index({sid: [(역할, 글[, 때])]})`."""
    monkeypatch.setattr(talk, "PROJECTS_DIR", transcript.projects_root())
    root = tmp_path / "talkcache"
    monkeypatch.setattr(talk, "TALK_DIR", str(root))

    def go(says):
        for sid, lines in says.items():
            p = root / "-home-x" / f"{sid}.txt"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("".join(f"{_utc(at[0] if at else NOW)}\t{role}\t{' '.join(text.split())}\n" for role, text, *at in lines), encoding="utf-8")
        sync_index(["talk"])
    return go


def test_find_by_title_folder_mine_and_last_answer(conn):
    at = _at(hours=1)
    a, sid = _chat(conn, "타워 디스크 봐 줘. 본문에만 있는 사과", at=at, rows=_turn("일", at, say="로그 폴더가 크다. 바나나 때문이다."))
    b, _ = _chat(conn, "노트북 화면 봐 줘", at=at)
    tracker.add_session_chat(conn, a, sid, "c00000002", "socket", "포도도 봐 줘", [])
    for q, want, sub in (("타워", a, "로그 폴더가 크다."), ("사과", a, "나: 본문에만 있는 사과"), ("포도", a, "나: 포도도 봐 줘"),
                         ("바나나", a, "답: 바나나 때문이다."), ("타워 바나나", a, "답: 바나나 때문이다."), ("노트북", b, "답이다.")):
        page = _build(conn, q=q)
        assert _ids(page) == [("맞는 대화 1", [want])], q
        assert page.groups[0][1][0].sub == sub, q
    assert [n for n, _r in _ids(_build(conn, q=repos.NO_REPO_NAME))] == ["맞는 대화 2"]
    assert _build(conn, q="타워 노트북").groups == []


def test_find_counts_archived_ones(conn):
    a, _ = _chat(conn, "타워 하나 봐 줘", at=_at(hours=1))
    b, _ = _chat(conn, "타워 둘을 봐 줘", at=_at(days=2), archived_at=_loc(NOW))
    page = _build(conn, q="타워")
    assert _ids(page) == [("맞는 대화 2 · 보관 1 포함", [a, b])] and page.groups[0][1][1].archived


def test_find_reads_older_answers_from_the_index(conn, index):
    a, sid = _chat(conn, "타워 디스크 봐 줘")
    b, sid2 = _chat(conn, "노트북 화면 봐 줘")
    index({sid: [("user", "타워"), ("assistant", "재부팅하면 풀린다. 그다음은 로그다."), ("assistant", "마지막")],
           _sid(): [("assistant", "재부팅 이야기를 한 남의 세션")]})
    page = _build(conn, q="재부팅")
    assert _ids(page) == [("맞는 대화 1", [a])] and page.groups[0][1][0].sub == "답: 재부팅하면 풀린다."


def test_find_is_not_caught_by_text_the_console_added(conn, index):
    """발사문 꼬리와 보낸 글의 머리에 든 낱말로는 걸리지 않는다 — 걸리면 「이슈」 하나로 모든 대화가 맞는다."""
    _iid, sid = _chat(conn, "타워 디스크 봐 줘")
    index({sid: [("user", f"타워\n\n{plainchat.TAIL_HEAD}\n1. 합격선이 없다"), ("user", "[관제소 이슈 #7 대화 c1 · 사용자가 보냄]\n합격선")]})
    assert _build(conn, q="합격선").groups == []


def test_find_takes_wildcards_as_letters(conn, index):
    a, sid = _chat(conn, "타워 디스크 봐 줘")
    index({sid: [("assistant", "100 퍼센트 찼다. axb 파일이다."), ("assistant", "마지막")]})
    assert _ids(_build(conn, q="퍼센트")) == [("맞는 대화 1", [a])]
    assert _build(conn, q="100%찼다").groups == [] and _build(conn, q="a_b").groups == []
    index({sid: [("assistant", "100%찼다. a_b 파일이다."), ("assistant", "마지막")]})
    for q in ("100%찼다", "a_b"):
        assert _ids(_build(conn, q=q)) == [("맞는 대화 1", [a])], q


def test_find_skips_injected_text(conn, index):
    """세션에 밀어 넣은 긴 글(색인의 주입 표식)에는 걸리지 않는다."""
    _iid, sid = _chat(conn, "타워 디스크 봐 줘")
    index({sid: [("user", "지침서 " + "가나다 " * 800), ("assistant", "마지막")]})
    assert _build(conn, q="지침서").groups == []


def test_find_shows_the_latest_match(conn, index):
    _iid, sid = _chat(conn, "타워 디스크 봐 줘")
    for old, new in ((0, 1), (1, 0)):                               # 파일에 적힌 차례와 상관없다
        says = [("assistant", "재부팅은 옛 답이다.", _at(days=2)), ("assistant", "재부팅은 새 답이다.", _at(days=1))]
        index({sid: [says[old], says[new]]})
        assert _build(conn, q="재부팅").groups[0][1][0].sub == "답: 재부팅은 새 답이다."


def test_find_skips_a_withdrawn_message(conn):
    a, sid = _chat(conn, "타워 디스크 봐 줘")
    row = tracker.add_session_chat(conn, a, sid, "c00000003", "socket", "포도도 봐 줘", [])
    assert row and _ids(_build(conn, q="포도")) == [("맞는 대화 1", [a])]
    conn.execute("UPDATE issue_session_chat SET state='withdrawn' WHERE issue_id=?", (a,))
    conn.commit()
    assert _build(conn, q="포도").groups == []


def test_find_never_writes_the_index(conn, index, monkeypatch):
    _chat(conn, "타워 디스크 봐 줘")
    index({})
    import indexer
    monkeypatch.setattr(indexer, "sync_once", lambda *a, **k: pytest.fail("찾기가 색인을 짓는다"))
    monkeypatch.setattr(talk, "sync", lambda *a, **k: pytest.fail("찾기가 캐시를 짓는다"), raising=False)
    _build(conn, q="없는말")


# ── 기록 다시 읽기 ──────────────────────────────────────────────────────────

def _turn_of(conn, iid):
    r = plainchat.get(conn, iid)
    return r["turn"], r["turn_at"]


def test_refresh_reads_only_changed_records(conn):
    at = _at(hours=1)
    iid, sid = _chat(conn, at=at)
    _chat(conn, at=at)
    assert plainlist.refresh(conn, agents={}, now=NOW) == 2
    assert plainlist.refresh(conn, agents={}, now=NOW) == 0
    r = plainchat.get(conn, iid)
    assert (r["turn"], r["turn_at"], r["last_at"], r["last_who"], r["last_text"]) == ("done", _loc(at), _loc(at), "ai", "답이다.")
    _write(sid, [*_turn("일", at), *_turn("둘", NOW, say="새 답이다.")], NOW)
    assert plainlist.refresh(conn, agents={}, now=NOW) == 1
    assert plainchat.get(conn, iid)["last_text"] == "새 답이다."


def test_big_record_is_read_from_its_tail(conn, monkeypatch):
    at = _at(hours=1)
    iid, sid = _chat(conn, at=at, rows=[*(_turn("가" * 1000, at)[0] for _ in range(1700)), *_turn("끝", at, say="끝 답이다.")])
    assert os.path.getsize(_file(sid)) > 5 * 1024 * 1024
    got = []

    class Counted:
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.f.close()

        def seek(self, *a):
            return self.f.seek(*a)

        def read(self, *a):
            data = self.f.read(*a)
            got.append(len(data))
            return data
    monkeypatch.setattr(transcript, "open", lambda *a, **k: Counted(open(*a, **k)), raising=False)
    assert plainlist.refresh(conn, agents={}, now=NOW) == 1
    assert 0 < sum(got) <= 256 * 1024 and plainchat.get(conn, iid)["last_text"] == "끝 답이다."


def test_deleted_record_is_gone_not_an_error(conn):
    iid, sid = _chat(conn, at=_at(days=40), read_at=_loc(NOW))
    assert not _row(conn, iid).gone
    os.remove(_file(sid))
    transcript._NAMES_MEMO.clear()
    r = _row(conn, iid)
    assert r.gone and r.state == "" and r.sub == plainlist.GONE
    fresh, _ = _chat(conn, rows=(), turn="work", turn_at=_loc(_at(seconds=5)))
    assert not _row(conn, fresh).gone


def _ago(**ago):
    """진짜 지금 기준 — 「갓 뜬 세션」은 실제 시계로 잰다(`plainchat._young`)."""
    return dt.datetime.now() - dt.timedelta(**ago)


def _late_chat(conn, at):
    """세션은 붙었는데 기록 파일은 아직 없는 대화 — 이름 기억(60초)을 데운 뒤에 기록을 지을 수 있게 한다."""
    iid, _ = plainchat.create(conn, "막 시작한 글이다", repo="none", nonce="", now=at)
    sid = _sid()
    _attach(conn, iid, sid, at)
    plainchat._set(conn, iid, turn="done", turn_at=_loc(at))
    return iid, sid


@pytest.mark.parametrize("age", [dict(seconds=200), dict(days=40)])
def test_a_record_made_after_the_name_cache_was_warmed_is_not_called_gone(conn, age):
    """이슈 #20544 Task 15 — `sid_names`(60초 기억)가 데워진 뒤에 세션이 기록을 지으면 그 대화는 면(`start_card`)과 목록 행(`gone`) 둘 다에서
    지워졌다고 안 한다. 기억에 없을 때만 그 세션 하나를 디스크에서 새로 본다. 오래된 세션도 마찬가지다(첫 한 번은 새로 본다)."""
    iid, sid = _late_chat(conn, _ago(**age))
    transcript.sid_names()                                             # 기억을 데운다 — 기록 파일은 아직 없다
    _write_keep_cache(sid, _turn("막 시작한 글이다", _at(seconds=3)))   # 그 뒤에 세션이 기록을 짓는다(이름 기억은 그대로)
    assert sid not in transcript.sid_names()                           # 기억은 여전히 낡았다
    assert plainchat.start_card(conn, iid) is None
    transcript._NAMES_MEMO.clear(); transcript.sid_names()
    os.remove(_file(sid)); _write_keep_cache(sid, _turn("막 시작한 글이다", _at(seconds=3)))
    assert not _row(conn, iid).gone


def test_a_truly_missing_record_is_still_gone_and_looked_for_once_a_minute(conn, monkeypatch):
    """지워진 기록은 여전히 「지워졌다」다 — 새로 본 결과(없음)는 `MISS_S` 동안 기억해 요청마다 디스크를 훑지 않는다. 갓 뜬 세션은 기억하지 않는다."""
    import glob as _glob
    iid, sid = _late_chat(conn, _ago(days=40))
    seen = []
    real = _glob.glob
    monkeypatch.setattr(transcript.glob, "glob", lambda p, *a, **k: (seen.append(p), real(p, *a, **k))[1])
    assert plainchat.start_card(conn, iid)["kind"] == "gone" and sum(sid in p for p in seen) == 1
    for _ in range(3):
        assert plainchat.start_card(conn, iid)["kind"] == "gone"
    assert sum(sid in p for p in seen) == 1                            # 기억한 없음 — 다시 안 훑는다
    young, ysid = _late_chat(conn, _ago(seconds=200))
    seen.clear()
    assert plainchat.start_card(conn, young)["kind"] == "gone"        # 아직 기록이 없다
    assert plainchat.start_card(conn, young)["kind"] == "gone"
    assert sum(ysid in p for p in seen) == 2                           # 갓 뜬 세션은 늘 새로 본다 — 곧 생길 수 있다
    _write_keep_cache(ysid, _turn("막 시작한 글이다", _at(seconds=2)))
    assert plainchat.start_card(conn, young) is None                   # 생기자마자 면이 스스로 바뀐다


def test_restart_is_refused_when_the_record_is_there_after_all(conn):
    """낡은 면이 「지워졌다」를 보이고 있어도(`restart` 를 누른 때) 기록이 디스크에 있으면 새로 시작하지 않는다 — 앞 대화가 남아 있다."""
    iid, sid = _late_chat(conn, _ago(seconds=200))
    transcript.sid_names()
    _write_keep_cache(sid, _turn("막 시작한 글이다", _at(seconds=3)))
    with pytest.raises(plainchat.Refused) as e:
        plainchat.restart(conn, iid, "새로")
    assert "앞 대화가 남아 있다" in str(e.value)


def test_flow_thread_of_a_bg_only_session_finds_the_record_made_after_the_cache(conn):
    """세션 목록이 아직 sid 를 못 풀었어도(`claude_sid` 비고 `agents` 비어 있다) 기록 파일 `<bg>-…` 가 이름 기억 뒤에 지어졌으면 그 실은 기록을 잡는다."""
    import talkflow
    at = _ago(seconds=100)
    iid, _ = plainchat.create(conn, "막 시작한 글이다", repo="none", nonce="", now=at)
    bg, sid = "ab12cd34", "ab12cd34-1111-4222-8333-944455556666"
    tracker.add_session(conn, iid, "이름", "", bg)
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (_loc(at), iid))
    conn.commit()
    transcript.sid_names()
    before = talkflow.threads(conn, iid, agents={}, registry=[])
    assert [(t["seam"], t["path"]) for t in before] == [("launch", None)]          # 아직 기록이 없다 — 갓 뜬 세션이라 「종료됨」은 아니다
    _write_keep_cache(sid, _turn("막 시작한 글이다", _ago(seconds=3)))
    ths = talkflow.threads(conn, iid, agents={}, registry=[])
    assert [t["seam"] for t in ths] == ["launch"] and ths[0]["sid"] == sid and ths[0]["path"]


def test_stopped_turn(conn):
    """사람이 멈춘 턴은 새 답이 아니다 — 관제소 멈춤과 터미널 Esc."""
    at = _at(hours=1)
    hook = {"type": "attachment", "timestamp": _utc(at),
            "attachment": {"type": "hook_stopped_continuation", "message": sessionctl.STOP_HEAD + "c1]"}}
    a, _ = _chat(conn, at=at, rows=[*_turn("일", at, end=False), hook, td.turn_end(ts=_utc(at))])
    b, _ = _chat(conn, at=at, rows=[*_turn("일", at, end=False), td.user(transcript.INTERRUPT_HEAD + "]", ts=_utc(at))])
    for iid in (a, b):
        assert _row(conn, iid).state == "" and _turn_of(conn, iid)[0] == "stopped"


def test_question_survives_the_sweeper(conn):
    """물음으로 마친 세션을 정리자가 멈추면 기록 끝에 행이 붙고 산 목록에서 빠진다 — 그래도 나를 기다린다. 답하면 풀린다."""
    at = _at(hours=1)
    turn = _turn("일", at, say="지울까?")
    iid, sid = _chat(conn, at=at, rows=turn)
    assert _row(conn, iid).state == "new"                            # 세션 상태가 기록보다 늦게 온다
    assert plainlist.refresh(conn, agents=_agent((sid, "blocked")), now=NOW) == 0
    assert _turn_of(conn, iid) == ("wait", _loc(at))
    _write(sid, [*turn, td.cost_state()], _at(minutes=30))
    assert plainlist.refresh(conn, agents={}, now=NOW) == 1 and _turn_of(conn, iid) == ("wait", _loc(at))
    _write(sid, [*turn, td.cost_state(), *_turn("그래", NOW, end=False)], NOW)
    assert _row(conn, iid, agents=_agent((sid, "blocked"))).state == "work"      # 낡은 목록에 속지 않는다


def test_stale_blocked_is_not_believed(conn):
    """앞 턴이 물음이었고 방금 답이 끝났다 — 화면은 60초 지난 목록도 준다. 목록이 기록을 따라잡은 뒤에야 믿는다."""
    assert plainlist.AGENT_LAG_S > console.PANEL_AGENTS_AGE
    at = _at(seconds=60)
    for end in (True, False):
        iid, sid = _chat(conn, at=at, rows=[*_turn("앞", _at(minutes=9), say="지울까?"), *_turn("그래", at, say="지웠다. 나머지도 지울까?", end=end)])
        stale, want = _agent((sid, "blocked")), "done" if end else "work"
        for _again in range(2):                                     # 처음 읽을 때와 기록이 그대로일 때
            plainlist.refresh(conn, agents=stale, now=NOW)
            assert _turn_of(conn, iid)[0] == want
        plainlist.refresh(conn, agents=stale, now=NOW + dt.timedelta(seconds=20))
        assert _turn_of(conn, iid)[0] == "wait", end


def test_wait_ends_when_the_session_says_done(conn):
    """막혔다고 본 세션이 기록을 더 쓰지 않고 마쳤다 — 물음이 아니었다."""
    at = _at(hours=1)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?"))
    assert _row(conn, iid, agents=_agent((sid, "blocked"))).state == "wait"
    assert _row(conn, iid, agents=_agent((sid, "done"))).state == "new"


def test_blocked_without_a_question_is_a_finished_answer(conn):
    """세션 목록이 막혔다고 해도 마지막 글이 묻지 않았으면 답을 마친 것이다(이슈 #20698) — 기록이 그대로일 때 다시 봐도 같다."""
    iid, sid = _chat(conn)
    for _again in range(2):
        assert _row(conn, iid, agents=_agent((sid, "blocked"))).state == "new"


def test_question_without_a_turn_end_row(conn):
    at = _at(minutes=5)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, say="지울까?", end=False))
    assert _row(conn, iid, agents=_agent((sid, "blocked"))).state == "wait"


def test_process_end_row_closes_the_turn(conn):
    """끝 행이 있으면 목록을 못 읽었어도 끝난 턴이다."""
    at = _at(seconds=5)
    iid, _ = _chat(conn, at=at, rows=[*_turn("일", at, end=False), td.cost_state()])
    plainlist.refresh(conn, agents=None, now=NOW)
    assert _turn_of(conn, iid)[0] == "done"


def test_blocked_on_a_merge_is_not_a_question(conn, monkeypatch):
    iid, sid = _chat(conn)
    monkeypatch.setattr(plainlist.machinewait, "peek", lambda c, i: object())
    assert _row(conn, iid, agents=_agent((sid, "blocked"))).state == "new"


def test_turn_cut_off_by_a_dead_session(conn):
    """일하다 사라진 세션 — 조용한 지 오래고 산 목록에 없을 때만이다. 목록을 못 읽었으면 그대로 둔다."""
    at = _at(minutes=10)
    iid, sid = _chat(conn, at=at, rows=[*_turn("일", at, end=False), td.tool_use("Bash", ts=_utc(at))])
    for agents in (None, _agent((sid, "working"))):
        plainlist.refresh(conn, agents=agents, now=NOW)
        assert _turn_of(conn, iid)[0] == "work"
    plainlist.refresh(conn, agents={}, now=at + dt.timedelta(seconds=30))
    assert _turn_of(conn, iid)[0] == "work"
    plainlist.refresh(conn, agents={}, now=NOW)
    assert _turn_of(conn, iid)[0] == "stopped"
    assert plainlist.refresh(conn, agents={}, now=NOW) == 0


def test_a_note_that_only_goes_on_record_does_not_open_a_turn(conn, monkeypatch):
    """subagent 를 쓴 턴 뒤 — CLI 는 이미 받은 보고의 끝 알림을 턴 끝 줄 **뒤에** 적기만 하고 답하지 않는다. 그 행이 「작업 중」이나 「멈춤」을
    만들지 않고 답을 마친 때도 안 옮긴다(옮기면 같은 답의 알림이 한 번 더 간다). 답하는 알림은 앞처럼 일하는 중이고, 그러다 죽으면 멈춤이다."""
    at, later = _at(minutes=10), _at(minutes=9)
    iid, sid = _chat(conn, at=at, say="지울까?")
    plainlist.refresh(conn, agents=_agent((sid, "done")), now=at + dt.timedelta(seconds=5))
    assert _turn_of(conn, iid) == ("done", _loc(at))
    _write(sid, [*_turn("일", at, say="지울까?"), *td.recorded_note("n1", _utc(later))], later)
    for agents, now in ((_agent((sid, "done")), later + dt.timedelta(seconds=1)), (_agent((sid, "done")), NOW), (_agent((sid, "working")), NOW), ({}, NOW), (None, NOW)):
        plainchat._set(conn, iid, src_mtime=0)
        plainlist.refresh(conn, agents=agents, now=now)
        assert _turn_of(conn, iid) == ("done", _loc(at)), (agents, now)
    plainchat._set(conn, iid, src_mtime=0)
    plainlist.refresh(conn, agents=_agent((sid, "blocked")), now=NOW)
    assert _turn_of(conn, iid) == ("wait", _loc(at))                  # 물음으로 마친 턴이면 물음이 남는다
    iid, sid = _chat(conn, at=at, rows=[*_turn("일", at), td.note_turn("n2", _utc(later))])
    plainlist.refresh(conn, agents=_agent((sid, "working")), now=NOW)
    assert _turn_of(conn, iid) == ("work", _loc(later))
    plainlist.refresh(conn, agents={}, now=NOW)
    assert _turn_of(conn, iid)[0] == "stopped"


def test_turn_without_an_end_row(conn):
    at = _at(seconds=100)
    iid, sid = _chat(conn, at=at, rows=_turn("일", at, end=False))
    plainlist.refresh(conn, agents=_agent((sid, "done")), now=at + dt.timedelta(seconds=60))
    assert _turn_of(conn, iid)[0] == "work"                          # 목록이 앞 턴의 값일 수 있다
    plainlist.refresh(conn, agents=_agent((sid, "done")), now=NOW)
    assert _turn_of(conn, iid)[0] == "done"


def test_commit_session_is_not_the_chat(conn):
    iid, _ = _chat(conn)
    other = _sid()
    _attach(conn, iid, other, NOW, origin="commit")
    _write(other, _turn("남", NOW, say="남의 답이다."), NOW)
    assert _row(conn, iid).sub == "답이다."


def _meanwhile(monkeypatch, act):
    """`refresh` 가 읽고 나서 적기 전에 다른 연결로 `act(conn)` 를 한다."""
    real = plainlist._write

    def late(c, writes):
        other = tracker.connect()
        try:
            act(other)
        finally:
            other.close()
        real(c, writes)
    monkeypatch.setattr(plainlist, "_write", late)


# ── 띄우다 만 행 ────────────────────────────────────────────────────────────

def test_stuck_launch_becomes_a_glitch(conn):
    old, new = _loc(_at(minutes=10)), _loc(_at(seconds=30))
    stuck, _ = _chat(conn, rows=(), turn="work", turn_at=old)
    never, _ = _chat(conn, rows=())                                   # 행만 서고 콘솔이 죽었다
    young, _ = _chat(conn, rows=(), turn="work", turn_at=new)
    held, _ = _chat(conn, rows=(), hold_at=old)
    dead, sid = _chat(conn, rows=(), turn="work", turn_at=old)
    _attach(conn, dead, _sid(), _at(minutes=10))
    live, sid = _chat(conn, rows=(), turn="work", turn_at=old)
    sid = _sid()
    _attach(conn, live, sid, _at(minutes=10))

    def kinds():
        return [plainchat.get(conn, i)["fail_kind"] for i in (stuck, never, young, held, dead, live)]
    plainlist.refresh(conn, agents=None, now=NOW)
    assert kinds() == ["glitch", "glitch", "", "", "", ""]             # 산 목록을 못 읽으면 붙은 세션은 죽었다고 하지 않는다
    assert plainlist.refresh(conn, agents=_agent((sid, "working")), now=NOW) == 0
    assert kinds() == ["glitch", "glitch", "", "", "glitch", ""]
    assert _row(conn, stuck).state == "fail" and _turn_of(conn, stuck) == ("", "")


def _launcher(ran):
    def launch(c, i, row, opts, prompt):
        ran.append(i)
        tracker.add_session(c, i, "x", _sid(), "deadbeef")
        return issues.LaunchResult("ok", bg="deadbeef")
    return launch


def test_stuck_chat_with_a_dead_session_can_be_started_again(conn, monkeypatch):
    iid, _ = _chat(conn, rows=(), turn="work", turn_at=_loc(_at(minutes=10)))
    _attach(conn, iid, _sid(), _at(minutes=10))
    plainlist.refresh(conn, agents={}, now=NOW)
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    ran = []
    launch = _launcher(ran)
    assert plainchat.start(conn, iid, launch=launch)["ok"] and plainchat.start(conn, iid, launch=launch)["ok"]
    assert ran == [iid]


@pytest.mark.parametrize("known", [True, False])
def test_session_that_woke_up_late_is_not_started_twice(conn, known):
    """못 띄움으로 적은 세션이 늦게 기록을 쓰기 시작했고, 다음 다시 적기 전에 사람이 「다시 띄우기」를 눌렀다. 산 목록은 못 읽는다."""
    iid, _ = _chat(conn, rows=(), turn="work", turn_at=_loc(_at(minutes=10)))
    sid = _sid()
    _attach(conn, iid, sid, _at(minutes=10))
    if not known:
        conn.execute("UPDATE issue_session SET claude_sid=''")
        conn.commit()
    plainlist.refresh(conn, agents={}, now=NOW)
    assert plainchat.get(conn, iid)["fail_kind"] == "glitch"
    transcript.sid_names()                                          # 60초 기억에는 아직 없다
    names = dict(transcript._NAMES_MEMO)
    _write(sid, _turn("일", NOW, end=False), NOW)
    transcript._NAMES_MEMO.update(names)
    ran = []
    assert plainchat.start(conn, iid, launch=_launcher(ran))["ok"] and ran == []
    assert _turn_of(conn, iid)[0] == "work" and plainchat.get(conn, iid)["fail_kind"] == ""


def test_refresh_does_not_undo_a_launch_that_just_began(conn, monkeypatch):
    """읽고 나서 적기 전에 사람이 「다시 띄우기」를 눌렀다 — 방금 적힌 「작업 중」이 남는다."""
    iid, _ = _chat(conn, rows=(), turn="work", turn_at=_loc(_at(minutes=10)))
    _meanwhile(monkeypatch, lambda other: plainchat._set(other, iid, turn="work", turn_at=_loc(NOW)))
    plainlist.refresh(conn, agents={}, now=NOW)
    r = plainchat.get(conn, iid)
    assert (r["turn"], r["turn_at"], r["fail_kind"]) == ("work", _loc(NOW), "")


def test_slower_refresh_does_not_put_back_an_older_answer(conn, monkeypatch):
    """같은 턴의 기록을 두 스레드가 읽었다 — 늦게 읽은 쪽이 먼저 적은 새 글을 앞서 읽은 쪽이 덮지 않는다."""
    iid, _ = _chat(conn)
    plainlist.refresh(conn, agents={}, now=NOW)
    r = plainchat.get(conn, iid)
    _write(tracker.sessions_for(conn, iid)[0]["claude_sid"], _turn("일", _at(hours=1), say="먼저 읽은 글."), _at(minutes=50))
    _meanwhile(monkeypatch, lambda other: plainchat._set(other, iid, last_text="나중 글.", src_mtime=r["src_mtime"] + 9999))
    assert plainlist.refresh(conn, agents={}, now=NOW) == 1
    got = plainchat.get(conn, iid)
    assert (got["turn"], got["turn_at"]) == (r["turn"], r["turn_at"])          # 턴은 같아 이 둘로는 못 가른다
    assert (got["last_text"], got["src_mtime"]) == ("나중 글.", r["src_mtime"] + 9999)


def test_launch_that_returned_late_is_not_a_glitch(conn, monkeypatch):
    """세션이 없다고 읽은 뒤 적기 전에 발사가 돌아와 세션을 붙였다."""
    iid, _ = _chat(conn, rows=(), turn="work", turn_at=_loc(_at(minutes=10)))
    _meanwhile(monkeypatch, lambda other: tracker.add_session(other, iid, "이름", _sid(), "deadbeef"))
    plainlist.refresh(conn, agents={}, now=NOW)
    assert plainchat.get(conn, iid)["fail_kind"] == "" and _turn_of(conn, iid)[0] == "work"


def test_late_record_clears_the_glitch(conn):
    iid, sid = _chat(conn, fail_kind="glitch", fail_text="왜")
    assert _row(conn, iid).state == "new" and plainchat.get(conn, iid)["fail_text"] == ""


def test_many_threads_refresh_together(conn):
    made = [_chat(conn)[0] for _ in range(8)]
    errs = []

    def go():
        c = tracker.connect()
        try:
            plainlist.refresh(c, agents={}, now=NOW)
        except Exception as e:  # noqa: BLE001
            errs.append(e)
        finally:
            c.close()
    ts = [threading.Thread(target=go) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errs == [] and {_turn_of(conn, i)[0] for i in made} == {"done"}


def test_list_stands_when_it_cannot_write(conn, monkeypatch, capsys):
    iid, _ = _chat(conn)

    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(plainlist, "refresh", locked)
    assert _ids(_build(conn)) == [("오늘", [iid])] and "locked" in capsys.readouterr().err


def test_talk_lookup_without_an_index(tmp_path, monkeypatch):
    monkeypatch.setattr(textindex, "db_path", lambda: str(tmp_path / "none.db"))
    assert textindex.talk_in(["a/b.txt"], "말") == {}


# ── 머지 실패 ───────────────────────────────────────────────────────────────

def _merge(conn, iid, state="failed", detail="게이트 빨강 — tests/test_x.py::test_y\n나머지 줄", branch="wt-a"):
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    assert rid
    tracker.merge_req_mark(conn, rid, state, detail)
    return rid


@pytest.fixture
def not_in_base(monkeypatch):
    import merge_queue
    got = {"in": False}
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: got["in"])
    return got


def test_failed_merge_stands_in_waiting_with_its_reason(conn, not_in_base):
    """실패한 머지는 「나를 기다림」에 서고 둘째 줄이 까닭이다 — 메뉴 수도 같은 행을 센다. 이미 답을 마친 대화여도 마찬가지다."""
    iid, _ = _chat(conn)
    other, _ = _chat(conn)
    assert _row(conn, iid).state == "new"
    _merge(conn, iid)
    r = _row(conn, iid)
    assert (r.state, r.state_word, r.sub, r.fresh, r.can_archive) == (
        "wait", "나를 기다림", "머지 실패 — 게이트 빨강 — tests/test_x.py::test_y", False, True)
    assert _ids(_build(conn))[0] == ("나를 기다림", [iid]) and _row(conn, other).state == "new"
    assert plainlist.waiting_count(conn, None) == 1


def test_failed_merge_goes_away_when_resolved(conn, not_in_base):
    iid, _ = _chat(conn)
    _merge(conn, iid)
    assert plainlist.waiting_count(conn, None) == 1
    not_in_base["in"] = True                                       # 브랜치가 이미 base 에 들었다
    assert plainlist.waiting_count(conn, None) == 0 and _row(conn, iid).state == "new"
    not_in_base["in"] = False
    assert plainlist.waiting_count(conn, None) == 1
    _merge(conn, iid, state="waiting")                             # 같은 브랜치를 다시 올렸다 — 뒤 요청이 있으면 풀린 것이다
    assert plainlist.waiting_count(conn, None) == 0


def test_failed_merge_of_a_chat_that_became_an_issue_is_the_issue_lists(conn, not_in_base):
    iid, _ = _chat(conn)
    _merge(conn, iid)
    conn.execute("UPDATE issue SET kind='normal' WHERE id=?", (iid,))
    conn.commit()
    assert plainlist.waiting_count(conn, None) == 0 and _row(conn, iid).state == ""


def test_failed_merge_reads_the_queue_once_for_the_whole_list(conn, not_in_base):
    ids = [_chat(conn)[0] for _ in range(3)]
    for n, iid in enumerate(ids):
        _merge(conn, iid, branch=f"wt-{n}")
    seen = []
    conn.set_trace_callback(lambda sql: seen.append(sql) if "FROM merge_request" in sql else None)
    page = _build(conn)
    conn.set_trace_callback(None)
    assert sorted(_ids(page)[0][1]) == sorted(ids) and len(seen) == 1
    assert plainlist.waiting_count(conn, None) == 3


def test_failed_merge_without_a_reason_still_says_it_failed(conn, not_in_base):
    iid, _ = _chat(conn)
    _merge(conn, iid, detail="")
    assert _row(conn, iid).sub == "머지 실패"


def test_failed_merge_is_resolved_by_a_later_request_of_another_issue(conn, not_in_base):
    """같은 브랜치를 다른 이슈 번호로 다시 올려 머지된 것도 풀린 것이다 — 머지 요청은 전체 행으로 읽는다(`open_failures` 계약)."""
    iid, _ = _chat(conn)
    _merge(conn, iid, branch="wt-x")
    assert plainlist.waiting_count(conn, None) == 1
    other = tracker.create(conn, "다른 이슈", size="S")
    _merge(conn, other, state="merged", detail="", branch="wt-x")
    assert plainlist.waiting_count(conn, None) == 0 and _row(conn, iid).state == "new"
    third, _ = _chat(conn)
    _merge(conn, third, branch="wt-y")                             # 다른 브랜치의 실패는 그대로
    assert plainlist.waiting_count(conn, None) == 1


def test_failed_merge_alone_does_not_block_archiving(conn, not_in_base):
    """머지 실패만으로는 보관할 수 있다(질문·권한 요청과 달리) — 목록 단추와 서버가 같고, 보관하면 메뉴 수에서 빠지며
    보관한 뒤의 새 실패만 보관을 푼다."""
    iid, _ = _chat(conn)
    rid = _merge(conn, iid)
    assert _row(conn, iid).can_archive and plainchat.archive_refusal(conn, plainchat.get(conn, iid)) == ""
    plainchat.archive(conn, iid)
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", ("2020-01-01T00:00:00", rid))
    conn.commit()
    plainlist.refresh(conn, agents={}, now=NOW)
    assert plainchat.get(conn, iid)["archived_at"] and plainlist.waiting_count(conn, None) == 0
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", ("2999-01-01T00:00:00", rid))   # 보관한 뒤의 실패
    conn.commit()
    plainlist.refresh(conn, agents={}, now=NOW)
    assert not plainchat.get(conn, iid)["archived_at"] and plainlist.waiting_count(conn, None) == 1


def test_failed_merge_with_a_question_still_blocks_archiving(conn, not_in_base):
    iid, _ = _chat(conn)
    _merge(conn, iid)
    _ask(conn, iid)
    r = _row(conn, iid)
    assert not r.can_archive
    with pytest.raises(plainchat.Refused):
        plainchat.archive(conn, iid)


# ── 커밋을 보면 다시 훑는다 ───────────────────────────────────────────────────

def _commit_rows(at, tid, cmd, *, ok=True):
    return [td.turn_user("고쳐 줘", f"p{next(_N)}", ts=_utc(at)), td.tool_use("Bash", tid, {"command": cmd}, ts=_utc(at)),
            *([td.tool_result(tid, "끝", ts=_utc(at))] if ok else [])]


@pytest.mark.parametrize("cmd, want", [('git commit -qm "[#1] 고침"', 1), ('cd /w && git add a && git -C /w commit -m x', 1),
                                       ("git status", 0), ("git log --oneline; echo commit", 0)])
def test_refresh_rescans_the_repo_when_a_commit_shows_up(conn, monkeypatch, cmd, want):
    got = []
    monkeypatch.setattr(plainlist.commits, "rescan", lambda iid, key: got.append((iid, key)))
    monkeypatch.setattr(plainlist, "_committed", {})
    iid, sid = _chat(conn, rows=_commit_rows(_at(minutes=5), "t1", cmd), at=_at(minutes=5))
    conn.execute("UPDATE issue SET tags='repo:watchdog' WHERE id=?", (iid,))
    conn.commit()
    plainlist.refresh(conn, agents=_agent((sid, "working")), now=NOW)
    assert got == [(iid, "watchdog")] * want
    _write(sid, [*_commit_rows(_at(minutes=5), "t1", cmd), td.answer("더 본다", ts=_utc(NOW))], NOW)       # 같은 커밋을 다시 읽어도 한 번
    plainlist.refresh(conn, agents=_agent((sid, "working")), now=NOW)
    assert len(got) == want
    _write(sid, [*_commit_rows(_at(minutes=5), "t1", cmd), *_commit_rows(NOW, "t2", cmd)], NOW + dt.timedelta(seconds=1))
    plainlist.refresh(conn, agents=_agent((sid, "working")), now=NOW)
    assert len(got) == want * 2


def test_refresh_waits_until_the_commit_command_ends(conn, monkeypatch):
    monkeypatch.setattr(plainlist.commits, "rescan", lambda *a: pytest.fail("끝나지 않은 명령에 훑는다"))
    monkeypatch.setattr(plainlist, "_committed", {})
    iid, sid = _chat(conn, rows=_commit_rows(_at(minutes=5), "t1", "git commit -m x", ok=False), at=_at(minutes=5))
    plainlist.refresh(conn, agents=_agent((sid, "working")), now=NOW)


# ── 관제소 밖에서 연 세션(판 2) ─────────────────────────────────────────────

import plainoutside as po          # noqa: E402
import scope as scopes             # noqa: E402

OUT_REPO = "/srv/x/git/edge"


@pytest.fixture(autouse=True)
def _out_memory(monkeypatch):
    for name in ("_HEADS", "_LAST"):
        monkeypatch.setattr(po, name, {})


def _outside(text="터미널에서 친 첫 글이다", *, at=None, cwd=OUT_REPO, say=None, bg=False, started=None):
    """밖에서 연 세션의 기록 하나 → sid. `at` 은 기록이 마지막으로 바뀐 때, `say` 가 있으면 세션의 마지막 답."""
    at = at or _at(hours=2)
    sid = _sid()
    first = {**td.user(text, _utc(started or at)), "origin": {"kind": "human"}, "cwd": cwd, "entrypoint": "cli"}
    if bg:
        first["sessionKind"] = "bg"
    rows = [first] + ([td.answer(say, ts=_utc(at))] if say else [])
    d = os.path.join(transcript.projects_root(), re.sub(r"[^A-Za-z0-9]", "-", cwd))
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{sid}.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        f.write(td.lines(rows))
    os.utime(path, (at.timestamp(), at.timestamp()))
    return sid


def _registry(*rows):
    """등록부 대역 — `(sid, 낱말, 상태)`."""
    out = [{"sid": s, "bg": s[:8], "kind": k, "status": st, "spare": False} for s, k, st in rows]
    return lambda: out


def _flat(page):
    return [r for _n, rows in page.groups for r in rows]


def test_outside_row_is_mixed_into_the_day_group_by_time(conn):
    new, _ = _chat(conn, at=_at(hours=1))
    old, _ = _chat(conn, at=_at(hours=3))
    sid = _outside(at=_at(hours=2), say="찾았다. 두 번째 줄은 따로다.")
    page = _build(conn, registry=_registry())
    assert [(r.id, r.sid) for r in _flat(page)] == [(new, ""), (0, sid), (old, "")]
    r = _flat(page)[1]
    assert (r.title, r.icon, r.state, r.state_word, r.outside, r.sub) == ("터미널에서 친 첫 글이다", "terminal", "", "", "out", "찾았다.")
    assert (r.at, r.pinned, r.archived, r.can_archive, r.issue_no, r.gone, r.fresh) == (_loc(_at(hours=2)), False, False, False, 0, False, False)


def test_outside_row_without_an_answer_says_what_the_person_wrote(conn):
    _outside("배포 로그 좀 봐 줘")
    assert _flat(_build(conn, registry=_registry()))[0].sub == "나: 배포 로그 좀 봐 줘"


def test_outside_row_that_is_working_has_the_dot_and_the_word(conn):
    sid = _outside()
    r = _flat(_build(conn, registry=_registry((sid, "interactive", "busy"))))[0]
    assert (r.state, r.state_word, r.icon, r.outside) == ("work", "작업 중", "", "live")


def test_outside_live_word_only_for_a_terminal_that_is_open(conn):
    a, b = _outside(at=_at(hours=1)), _outside(at=_at(hours=2), bg=True)
    rows = {r.sid: r.outside for r in _flat(_build(conn, registry=_registry((a, "interactive", "idle"), (b, "bg", "idle"))))}
    assert rows == {a: "live", b: "out"}


def test_outside_rows_follow_the_scope_and_count_as_elsewhere_and_zero(conn, monkeypatch):
    monkeypatch.setattr(repos, "dir_scope_fn", lambda c: lambda cwd: "edge" if cwd == OUT_REPO else repos.NO_REPO)
    sid = _outside()
    assert [r.sid for r in _flat(_build(conn, scope="edge", registry=_registry()))] == [sid]
    other = _build(conn, scope="wd", registry=_registry())
    assert other.groups == [] and other.elsewhere == 1 and other.zero == {"q": "", "arch": False, "archived": 0}
    assert _build(conn, scope="wd", q="없는낱말", registry=_registry()).elsewhere == 0


def test_no_conversation_at_all_means_no_outside_session_either(conn):
    page = _build(conn, registry=_registry())
    assert page.zero is not None and page.elsewhere == 0
    _outside()
    assert _build(conn, registry=_registry()).zero is None


def test_outside_row_shows_the_folder_only_when_the_scope_is_all(conn, monkeypatch):
    monkeypatch.setattr(repos, "dir_scope_fn", lambda c: lambda cwd: "edge")
    _outside()
    assert _flat(_build(conn, scope=None, registry=_registry()))[0].repo == scopes.name("edge")
    assert _flat(_build(conn, scope="edge", registry=_registry()))[0].repo == ""


def test_archive_view_has_no_outside_row(conn):
    _outside()
    gone, _ = _chat(conn, at=_at(hours=5), archived_at=_loc(NOW))
    assert [r.id for r in _flat(_build(conn, arch=True, registry=_registry()))] == [gone]


def test_outside_setting_off_or_terminal_only(conn):
    a, b = _outside(at=_at(hours=1)), _outside(at=_at(hours=2), bg=True)
    tracker.setting_set(conn, "chat.outside", "term")
    assert [r.sid for r in _flat(_build(conn, registry=_registry()))] == [a]
    tracker.setting_set(conn, "chat.outside", "off")
    assert _build(conn, registry=_registry()).zero is not None


def test_filter_finds_outside_rows_by_title_folder_last_answer_and_first_text(conn, monkeypatch):
    monkeypatch.setattr(repos, "dir_scope_fn", lambda c: lambda cwd: "edge")
    a = _outside("머지큐가 왜 안 도나", at=_at(hours=1), say="락이 걸렸다")
    b = _outside("다른 일을 한다", at=_at(hours=2), say="끝났다")
    found = lambda q: {r.sid: r.sub for r in _flat(_build(conn, q=q, registry=_registry()))}      # noqa: E731
    assert set(found("머지큐")) == {a}
    assert set(found("락이")) == {a}
    assert set(found("다른")) == {b}
    assert set(found("edge")) == {a, b}
    assert found("락이")[a].startswith("답: ")
    assert found("없는낱말") == {}


def test_filter_group_counts_outside_rows(conn):
    _chat(conn, text="맞는 대화 하나", at=_at(hours=1))
    _outside("맞는 터미널 글", at=_at(hours=2))
    page = _build(conn, q="맞는", registry=_registry())
    assert page.groups[0][0] == "맞는 대화 2" and len(page.groups[0][1]) == 2


def test_pages_cut_across_both_kinds_without_a_gap_or_a_repeat(conn, monkeypatch):
    monkeypatch.setattr(plainlist, "PAGE", 3)
    want = []
    for i in range(8):
        if i % 2:
            want.append(("o", _outside(f"밖의 글 {i}", at=_at(hours=i + 1))))
        else:
            want.append(("n", _chat(conn, f"안의 글 {i}", at=_at(hours=i + 1))[0]))
    got, before = [], ""
    for _ in range(6):
        page = _build(conn, before=before, registry=_registry())
        got += [r.sid or r.id for r in _flat(page)]
        before = page.more
        if not before:
            break
    assert got == [k for _t, k in want]
    assert plainlist.PAGE == 3


def test_cursor_of_an_outside_row_carries_the_session_id_and_the_old_form_still_reads(conn, monkeypatch):
    monkeypatch.setattr(plainlist, "PAGE", 1)
    sid = _outside(at=_at(hours=1))
    n1, _ = _chat(conn, at=_at(hours=2))
    n2, _ = _chat(conn, at=_at(hours=3))
    page = _build(conn, registry=_registry())
    assert page.more == f"{_loc(_at(hours=1))}.{sid}"
    # 옛 꼴 커서(시각.번호)는 번호 자리로 읽는다 — 그 번호 행 뒤부터다
    assert [r.id for r in _flat(_build(conn, before=f"{_loc(_at(hours=2))}.{n1}", registry=_registry()))][:1] == [n2]
    assert [r.sid for r in _flat(_build(conn, before="깨진", registry=_registry()))][:1] == [sid]


def test_numbered_outside_row_is_a_normal_row_with_the_mark(conn):
    sid = _outside(at=_at(hours=2), say="답이다")
    iid = po.adopt(conn, sid, _registry(), NOW)
    r = _row(conn, iid, registry=_registry())
    assert (r.id, r.sid, r.outside, r.icon) == (iid, "", "out", "terminal")
    assert _row(conn, iid, registry=_registry((sid, "interactive", "idle"))).outside == "live"
    assert [x.outside for x in _flat(_build(conn, registry=_registry()))] == ["out"]


def test_numbered_outside_row_that_is_new_keeps_the_new_icon(conn):
    sid = _outside(at=_at(hours=2), say="답이다")
    iid = po.adopt(conn, sid, _registry(), NOW)
    plainchat._set(conn, iid, turn="done", turn_at=_loc(_at(minutes=5)), read_at=_loc(_at(hours=1)))
    r = _row(conn, iid, registry=_registry())
    assert (r.state, r.icon, r.outside) == ("new", "chat_bubble", "out")


def test_outside_rows_cost_little_on_top_of_the_list(conn):
    import time
    for i in range(40):
        _outside(f"글 {i}", at=_at(hours=i + 1), say="답")
    _build(conn, registry=_registry())                  # 기억이 서는 첫 부름
    t = time.perf_counter()
    for _ in range(5):
        plainoutside_found = po.found(conn, _registry(), NOW)
    assert (time.perf_counter() - t) / 5 < 0.05 and len(plainoutside_found) == 40


# ── 터미널에 켜진 세션은 세션 목록에 없다 ──────────────────────────────────

def _quiet_work(conn, *, mtime_age, say=False):
    """번호를 준 밖의 세션 — 턴이 열린 채(도구 부름, `say` 면 답) 기록이 `mtime_age` 초 조용하다."""
    at = NOW - dt.timedelta(seconds=mtime_age)
    sid = _outside(at=at)
    iid = po.adopt(conn, sid, _registry(), NOW)
    path = transcript.path_for(sid)
    with open(path, "a", encoding="utf-8") as f:
        f.write(td.lines([td.turn_user("일", "p1", ts=_utc(at)), td.answer("답이다", ts=_utc(at)) if say else td.tool_use("Bash", ts=_utc(at))]))
    os.utime(path, (at.timestamp(), at.timestamp()))
    plainchat._set(conn, iid, turn="work", turn_at=_loc(at), src_mtime=0)
    return iid, sid


def test_a_live_terminal_session_is_not_dead_while_a_tool_runs_long(conn):
    iid, sid = _quiet_work(conn, mtime_age=600)
    plainlist.refresh(conn, agents={}, now=NOW, registry=_registry((sid, "interactive", "busy")))
    assert _turn_of(conn, iid)[0] == "work"


def test_the_same_session_without_the_registry_row_is_cut_off(conn):
    iid, _sid_ = _quiet_work(conn, mtime_age=600)
    plainlist.refresh(conn, agents={}, now=NOW, registry=_registry())
    assert _turn_of(conn, iid)[0] == "stopped"


def test_registry_idle_means_done_for_a_numbered_outside_row(conn):
    iid, sid = _quiet_work(conn, mtime_age=600, say=True)
    plainlist.refresh(conn, agents={}, now=NOW, registry=_registry((sid, "interactive", "idle")))
    assert _turn_of(conn, iid)[0] == "done"


def test_refresh_does_not_read_the_registry_without_a_numbered_outside_row(conn):
    _chat(conn)

    def boom():
        raise AssertionError("등록부를 읽었다")
    plainlist.refresh(conn, agents={}, now=NOW, registry=boom)


def test_driver_note_is_not_a_new_answer(conn):
    """구동기가 턴 밖에서 한 말(이슈 #20637)로 대화가 다시 「방금 끝남」이 되면 읽은 답의 알림이 또 간다."""
    at = _at(hours=1)
    iid, _sid_ = _chat(conn, at=at, rows=[*_turn("물음", at), td.driver_note("명령을 끝냈다", _utc(_at(minutes=5)))])
    r = _row(conn, iid)
    row = conn.execute("SELECT turn, turn_at, last_text FROM plain_chat WHERE issue_id=?", (iid,)).fetchone()
    assert tuple(row) == ("done", _loc(at), "답이다.") and r.state == "new"


def test_start_that_may_have_launched_is_logged_as_unsure_and_not_retried(conn, monkeypatch):
    import issues
    iid, _ = _chat(conn, rows=(), turn="work", turn_at=_loc(_at(minutes=10)))
    monkeypatch.setattr(dispatch, "agents", lambda: [])

    def lost(*a):
        return issues.LaunchResult("fail", code=500, maybe=True, unsure=True, reason=f"{issues.LAUNCH_UNSURE_VERB} — w1: 끊겼다")
    assert not plainchat.start(conn, iid, launch=lost)["ok"]
    texts = [r["text"] for r in tracker.logs(conn, iid)]
    assert f"{issues.LAUNCH_UNSURE_HEAD} w1: 끊겼다" in texts and not any(t.startswith(issues.LAUNCH_FAIL_HEAD) for t in texts)
    assert plainchat.start_held(conn) == 0
