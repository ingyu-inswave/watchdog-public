"""권한 요청의 수명(이슈 #20020, `permask`) — 훅이 기다리는 동안 열려 있고, 훅이 없거나 호출이 끝나면 닫힌 것으로 말한다.

지키는 것: 맥박은 10초 넘게 낡았을 때만 적는다 · 60초 넘게 끊기면 읽기도 답하기도 닫힘이고 맥박이 돌아오면 다시 열린다 · 정말 닫힌
행은 맥박으로 되살아나지 않는다 · 질문 카드에는 맥박 판정이 없다 · 읽는 조건과 UPDATE 조건이 같다 · 닫힌 까닭마다 화면이 참말을
한다(자동 거절, 터미널 답, 늦은 승인·거절) · 화면 일꾼이 쓰는 `perm_path`·`open_by_sid`.
시각은 지금 기준 상대값이다(절대 날짜 금지).
"""
import datetime
import json
import sqlite3

import pytest

import console  # noqa: F401 — 공유 토큰 원천을 묶는다
import notify
import permask
import sessionchat_data as sd
import tracker
from helpers import capture_notes

T0 = datetime.datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
FIELDS = {"session_id": sd.SID, "session_name": "probe", "tool_name": "Bash", "tool_input": {"command": "rm -rf \"$X\"/"},
          "watch": 1}
CARD = dict(FIELDS, tool_name="AskUserQuestion", can_answer=True, tool_input={"questions": [{"question": "A?"}]})


def _sec(n):
    return T0 + datetime.timedelta(seconds=n)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def clock(monkeypatch):
    """콘솔 시계와 알림 시계를 한 번에 옮긴다."""
    def at(when):
        monkeypatch.setattr(permask, "_now", lambda: when)
        monkeypatch.setattr(notify, "_now", lambda: when.isoformat())
    at(T0)
    return at


@pytest.fixture(autouse=True)
def sent(monkeypatch, clock):
    return capture_notes(monkeypatch)


def _make(conn, fields=FIELDS):
    _code, obj = permask.api_create(conn, json.dumps(fields).encode())
    return obj


def _seen(conn, rid):
    return conn.execute("SELECT seen_at FROM perm_ask WHERE id=?", (rid,)).fetchone()[0]


# ── 맥박 ──────────────────────────────────────────────────────────────────

def test_poll_writes_the_heartbeat_only_when_it_is_old(conn, clock):
    rid = _make(conn)["id"]
    for sec, want in ((3, None), (10, None), (11, 11), (20, 11), (21, 11), (22, 22)):
        clock(_sec(sec))
        assert permask.api_state(conn, rid)[1]["state"] == "pending"
        assert _seen(conn, rid) == (None if want is None else permask._stamp(_sec(want))), sec


def test_request_without_a_listening_hook_is_closed(conn, clock):
    obj = _make(conn)
    edge, gone = _sec(permask.SEEN_STALE_SEC), _sec(permask.SEEN_STALE_SEC + 1)
    assert permask.get(conn, obj["id"], now=edge)["state"] == "pending"
    row = permask.get(conn, obj["id"], now=gone)
    assert (row["state"], row["reason"]) == ("expired", permask.GONE_REASON)
    assert permask.answer(conn, obj["key"], "allow", now=gone) == (False, "expired")
    assert conn.execute("SELECT state, reason FROM perm_ask").fetchone()[:] == ("pending", "")      # 읽기는 쓰지 않는다
    assert permask.open_rows(conn, now=gone) == [] and permask.open_by_sid(conn, now=gone) == {}
    code, page = permask.answer_page(conn, obj["key"], "allow", "", "UA", now=gone)
    assert code == 409 and permask.GONE_REASON in page and "답을 받지 않는다" in page


def test_resumed_heartbeat_reopens_the_request(conn, clock):
    """콘솔이 배포로 5분 쉬었다 — 돌아온 훅의 첫 물음이 「닫혔다」가 아니라 `pending` 이고, 화면과 답하기도 되살아난다."""
    obj = _make(conn)
    back = _sec(300)
    assert permask.get(conn, obj["id"], now=back)["state"] == "expired"
    clock(back)
    assert permask.api_state(conn, obj["id"])[1] == {"state": "pending", "reason": "", "answers": {}}
    assert permask.get(conn, obj["id"])["state"] == "pending"
    assert permask.answer(conn, obj["key"], "allow") == (True, "")
    assert permask.api_state(conn, obj["id"])[1]["state"] == "allow"


def test_heartbeat_never_revives_a_closed_row(conn, clock):
    closed, denied, late = _make(conn)["id"], _make(conn)["id"], _make(conn)["id"]
    permask.expire(conn, closed)
    permask.close_terminal(conn, denied, "denied")
    end = _sec(permask.MAX_TTL_SEC)
    clock(end)
    assert permask.api_state(conn, closed)[1]["state"] == "expired"
    assert permask.api_state(conn, denied)[1] == {"state": "expired", "reason": permask.DENIED_REASON, "answers": {}}
    assert permask.api_state(conn, late)[1]["state"] == "expired"           # 마감이 지났다
    assert [_seen(conn, r) for r in (closed, denied, late)] == [None] * 3


def test_locked_db_does_not_block_reading_the_answer(conn, clock):
    """맥박을 못 적어도(다른 쓰기가 DB 를 잡고 있다) 훅은 상태를 듣는다."""
    rid = _make(conn)["id"]
    clock(_sec(120))
    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    other = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=50")
    other.execute("BEGIN IMMEDIATE")
    try:
        assert permask.api_state(conn, rid)[1]["state"] == "pending"
    finally:
        other.execute("ROLLBACK")
        other.close()
    assert _seen(conn, rid) is None


def test_card_has_no_heartbeat_rule(conn, clock):
    """질문 카드는 30분 마감뿐이다 — 맥박이 없어도 열려 있고, 물어도 맥박을 안 적는다."""
    sd.issue_with_session(conn)
    obj = _make(conn, CARD)
    assert obj["ttl_sec"] == permask.TTL_SEC
    clock(_sec(permask.TTL_SEC - 1))
    assert permask.api_state(conn, obj["id"])[1]["state"] == "pending" and _seen(conn, obj["id"]) is None
    assert permask.answer_card(conn, obj["id"], {"A?": "a"}) == (True, "")
    late = _make(conn, CARD)
    row = permask.get(conn, late["id"], now=_sec(3 * permask.TTL_SEC))
    assert (row["state"], row["reason"]) == ("expired", "")


def test_read_path_and_update_share_one_condition(conn):
    """`OPEN_SQL` 과 `_is_open` 이 같은 답을 낸다 — 상태·마감·맥박·카드를 경계값으로 다 엮는다."""
    n = 0
    edge = permask.SEEN_STALE_SEC
    for state in permask.STATES:
        for exp in (0, 1):
            for made in (edge, edge + 1):
                for seen in (None, 0, edge, edge + 1):
                    for card in (0, 1):
                        n += 1
                        conn.execute("INSERT INTO perm_ask(key_hash, created_at, expires_at, state, seen_at, can_answer)"
                                     " VALUES (?,?,?,?,?,?)",
                                     (f"h{n}", permask._stamp(_sec(-made)), permask._stamp(_sec(exp)), state,
                                      None if seen is None else permask._stamp(_sec(-seen)), card))
    conn.commit()
    args = permask._open_args(T0)
    rows = [dict(r) for r in conn.execute(f"SELECT *, ({permask.OPEN_SQL}) AS sql_open FROM perm_ask", args)]
    assert len(rows) == n and all(bool(r["sql_open"]) == permask._is_open(r, args) for r in rows)
    assert 0 < sum(r["sql_open"] for r in rows) < n


def test_phone_notification_is_gone_later_than_the_request(conn, clock):
    """알림을 거두는 문턱은 5분이다 — 콘솔이 잠깐 쉬어도 산 요청의 알림을 안 내린다."""
    rid = _make(conn)["id"]
    assert permask.is_gone(conn, rid, _sec(permask.SEEN_STALE_SEC + 1)) is False
    assert permask.is_gone(conn, rid, _sec(permask.SEEN_GONE_SEC)) is False
    assert permask.is_gone(conn, rid, _sec(permask.SEEN_GONE_SEC + 1)) is True
    permask.close_terminal(conn, rid)
    assert permask.is_gone(conn, rid, T0) is True and permask.is_gone(conn, -1, T0) is True


# ── 닫힌 까닭과 늦은 승인 ──────────────────────────────────────────────────

def test_auto_denied_request_says_so_and_refuses_approval(conn, clock):
    """본 세션은 2분 무응답이면 Claude Code 가 스스로 거절한다 — 훅이 그것을 보고 닫으면, 나중에 연 화면이 거절됐다고 말한다."""
    obj = _make(conn)
    clock(_sec(123))
    assert permask.api_terminal(conn, obj["id"], b'{"why": "denied"}') == (
        200, {"state": "expired", "reason": permask.DENIED_REASON})
    code, page = permask.view_page(conn, obj["key"], now=_sec(720))
    assert code == 200 and permask.DENIED_REASON in page and "승인을 받지 않는다" in page
    assert "<form" not in page and "만료됨" not in page and "rm -rf" not in page
    code, page = permask.answer_page(conn, obj["key"], "allow", "", "UA", now=_sec(720))
    assert code == 409 and permask.DENIED_REASON in page and "승인했다" not in page
    assert permask.get(conn, obj["id"])["state"] == "expired"


@pytest.mark.parametrize("decision,name", [("allow", "승인"), ("deny", "거절")])
@pytest.mark.parametrize("why,word", [("denied", "Claude Code 가 이미 거절했다"), ("answered", "터미널에서 이미 답했다"),
                                      ("gone", "그만 기다렸다")])
def test_answer_that_came_too_late_is_not_claimed(conn, why, word, decision, name):
    """답이 먼저 들어간 행에 훅이 「이미 끝났다」를 알리면 답과 거절 사유는 두고 까닭만 적는다 — 화면은 그 답이 늦었다고 말한다."""
    obj = _make(conn)
    _code, page = permask.answer_page(conn, obj["key"], decision, "위험", "UA")
    assert f"{name}했다" in page and "쓰이지 않는다" in page
    assert permask.api_terminal(conn, obj["id"], json.dumps({"why": why}).encode())[1]["state"] == decision
    permask.close_terminal(conn, obj["id"], "gone")                         # 처음 알린 까닭이 남는다
    row = permask.get(conn, obj["id"])
    assert (row["state"], row["answered_ua"], row["reason"]) == (decision, "UA", "위험" if decision == "deny" else "")
    assert row["late_why"] == permask.CLOSE_REASONS[why]
    _code, page = permask.view_page(conn, obj["key"])
    assert f"{name}이 늦었다" in page and word in page and f"{name}함" not in page


def test_answer_in_time_is_not_late(conn):
    """훅이 낸 답은 늦은 것이 아니다 — 거절 사유가 닫힌 까닭의 글과 같아도 그렇다."""
    obj = _make(conn)
    permask.answer(conn, obj["key"], "deny", permask.TERMINAL_REASON)
    assert permask.closed_text(permask.get(conn, obj["id"])) == ("거절함", "")


def test_hook_that_was_stopped_closes_the_row_for_good(conn, clock):
    """훅이 멈춤 신호를 받고 닫은 행 — 60초를 안 기다리고 답을 거절하며, 맥박으로 되살아나지 않는다."""
    obj = _make(conn)
    assert permask.api_terminal(conn, obj["id"], b'{"why": "gone"}') == (
        200, {"state": "expired", "reason": permask.GONE_REASON})
    code, page = permask.answer_page(conn, obj["key"], "allow", "", "UA")
    assert code == 409 and permask.GONE_REASON in page and "승인했다" not in page
    clock(_sec(20))
    assert permask.api_state(conn, obj["id"])[1]["state"] == "expired"


def test_late_note_leaves_cards_alone(conn):
    sd.issue_with_session(conn)
    card = _make(conn, CARD)
    permask.answer_card(conn, card["id"], {"A?": "a"})
    assert permask.close_terminal(conn, card["id"]) == ("allow", "")
    assert permask.get(conn, card["id"])["late_why"] == ""


def test_empty_terminal_body_is_a_terminal_answer(conn):
    """질문 카드와 옛 훅은 빈 본문이다 — 사유가 `TERMINAL_REASON` 이라 카드 쪽 비교(`answer_card`·`claim_late`)가 그대로다."""
    sd.issue_with_session(conn)
    card = _make(conn, CARD)
    assert permask.api_terminal(conn, card["id"], b"")[1]["reason"] == permask.TERMINAL_REASON
    assert permask.answer_card(conn, card["id"], {"A?": "a"}) == (False, "terminal")
    assert permask.claim_late(conn, card["id"], {"A?": "a"}) is False


def test_deadline_and_card_words(conn):
    sd.issue_with_session(conn)
    perm, card = _make(conn), _make(conn, CARD)
    permask.expire(conn, perm["id"])
    permask.expire(conn, card["id"])
    assert permask.closed_text(permask.get(conn, perm["id"])) == ("마감 지남", "이제 터미널에서만 답한다.")
    assert permask.closed_text(permask.get(conn, card["id"])) == ("만료됨", "")


def test_closed_page_links_back_to_the_session(conn):
    obj = _make(conn)
    _code, page = permask.answer_page(conn, obj["key"], "deny", "", "UA")
    assert f'href="/sessions?s={sd.SID[:8]}"' in page                        # 이슈에 안 붙은 세션
    iid = sd.issue_with_session(conn)
    _code, page = permask.view_page(conn, obj["key"])
    assert f'href="/issues/{iid}/talk#s-{sd.BG}"' in page and f"이슈 #{iid} 대화로" in page


@pytest.mark.parametrize("sec,word", [(59, "0분"), (60, "1분"), (3600, "1시간"), (3900, "1시간 5분"), (86400, "1일"),
                                      (2 * 86400 + 3 * 3600, "2일 3시간")])
def test_waited_words(sec, word):
    assert permask._waited({"created_at": permask._stamp(T0)}, _sec(sec)) == word


# ── 화면이 쓰는 공용 함수 ──────────────────────────────────────────────────

def test_perm_path_comes_from_the_first_notification(conn):
    obj = _make(conn)
    assert permask.perm_path(conn, obj["id"]) == f"/perm/{obj['key']}"
    sd.issue_with_session(conn)
    card = _make(conn, CARD)
    assert permask.perm_path(conn, card["id"]) == ""                         # 이슈 카드 알림은 대화 면을 연다
    assert permask.perm_path(conn, 99999) == ""


@pytest.mark.parametrize("url,want", [
    ("https://h:8097/watchdog/perm/" + "K" * 20, "/perm/" + "K" * 20), ("/perm/" + "K" * 20, "/perm/" + "K" * 20),
    ("//evil/perm/" + "K" * 20, ""), ("javascript:/perm/" + "K" * 20, ""), ("https://h/perm/" + "K" * 20 + "/answer", ""),
    ("https://h/perm/short", ""), ("", "")])
def test_perm_path_shapes(conn, url, want):
    conn.execute("INSERT INTO notification(at, kind, title, url, dedup) VALUES (?,'perm_ask','t',?,'perm_ask:7')",
                 (T0.isoformat(), url))
    conn.commit()
    assert permask.perm_path(conn, 7) == want


def test_open_by_sid_gives_the_longest_waiting_request(conn, clock):
    first = _make(conn)
    clock(_sec(20))
    second = _make(conn)
    other = _make(conn, dict(FIELDS, session_id=sd.SID2))
    _make(conn, dict(FIELDS, session_id=""))
    sd.issue_with_session(conn)
    _make(conn, CARD)
    got = permask.open_by_sid(conn)
    assert {k: v["id"] for k, v in got.items()} == {sd.SID: first["id"], sd.SID2: other["id"]}
    permask.answer(conn, first["key"], "deny")
    assert permask.open_by_sid(conn)[sd.SID]["id"] == second["id"]
