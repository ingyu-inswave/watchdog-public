"""질문 카드 답 서버(이슈 #2112 판 2, 설계 5.6) — `perm_ask` 칸 둘·패널 답 한 문장·터미널 닫기·이슈 카드 알림.

지키는 것: 옛 표에 칸 둘이 붙는다 · 이슈에 붙은 세션의 카드는 폰이 조용해도 기다린다(안 붙은 카드는 지금처럼 닫힌다) ·
패널 답은 한 번만 이기고 진 쪽에 이긴 쪽을 알린다 · 터미널 닫기는 알림이 없고 늦은 패널 답을 이긴다 · 카드는 질문 글로
찾는다 · 이슈 카드 알림·마감 알림은 이슈 대화 면의 그 회차 자리를 연다 · 승인 화면과 권한 답 길로는 카드에 승인을 붙이지 못한다.
시각은 모두 지금 기준 상대값이다(절대 날짜 금지).
"""
import datetime
import json
import sqlite3

import pytest

import config
import console  # noqa: F401 — 토큰 원천을 묶는다
import notify
import permask
import sessionchat_data as sd
import tracker
from helpers import capture_notes

ASK = {"questions": [{"header": "A/B", "question": "A와 B 중?", "multiSelect": False,
                      "options": [{"label": "A (Recommended)", "description": "a"}, {"label": "B", "description": "b"}]}]}
CARD = {"session_id": sd.SID, "session_name": "s", "tool_name": "AskUserQuestion", "tool_input": ASK, "can_answer": True}

# 옛 `perm_ask`(이슈 #1992) — 칸 넷(answers·can_answer·seen_at·late_why)이 없던 꼴.
OLD_PERM_ASK = """CREATE TABLE perm_ask (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  key_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
  session_id TEXT NOT NULL DEFAULT '', session_name TEXT NOT NULL DEFAULT '',
  agent_type TEXT NOT NULL DEFAULT '', cwd TEXT NOT NULL DEFAULT '',
  tool_name TEXT NOT NULL DEFAULT '', tool_input TEXT NOT NULL DEFAULT '',
  command TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'pending', reason TEXT NOT NULL DEFAULT '',
  answered_at TEXT, answered_ua TEXT NOT NULL DEFAULT '')"""


def _now():
    return datetime.datetime.now().replace(microsecond=0)


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(permask, "_notify_ask", lambda conn, rid, key: (False, "mute"))     # 음소거 — 폰에 안 갔다


@pytest.fixture
def phone(monkeypatch):
    """조용시간 밖(오늘 정오)으로 알림 시계를 두고 보낸 note 를 모은다."""
    monkeypatch.setattr(notify, "_now", lambda: _now().replace(hour=12, minute=0, second=0).isoformat())
    return capture_notes(monkeypatch)


def test_migrate_adds_the_card_columns(tmp_path):
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    old.execute(OLD_PERM_ASK)
    at = _now()
    old.execute("INSERT INTO perm_ask(key_hash, created_at, expires_at, tool_name) VALUES ('h', ?, ?, 'Bash')",
                (permask._stamp(at), permask._stamp(at + datetime.timedelta(minutes=30))))
    old.commit()
    assert {"answers", "can_answer", "seen_at", "late_why"}.isdisjoint({r[1] for r in old.execute("PRAGMA table_info(perm_ask)")})
    old.close()
    conn = tracker.connect(path)
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(perm_ask)")]
        assert cols[-4:] == ["answers", "can_answer", "seen_at", "late_why"]
        row = conn.execute("SELECT answers, can_answer, seen_at, late_why FROM perm_ask").fetchone()
        assert (row["answers"], row["can_answer"], row["seen_at"], row["late_why"]) == ("", 0, None, "")
        assert permask.get(conn, 1, now=at)["state"] == "pending"              # 맥박 없는 옛 행은 만든 시각으로 읽는다
    finally:
        conn.close()
    assert [c for c, _ in tracker._MIGRATE_COLS["perm_ask"]] == ["answers", "can_answer", "seen_at", "late_why"]


def test_fresh_table_has_the_columns_in_the_same_order(conn):
    cols = [r[1] for r in conn.execute("PRAGMA table_info(perm_ask)")]
    assert cols[-4:] == ["answers", "can_answer", "seen_at", "late_why"]


def test_issue_of_sid_reads_claude_sid_or_bg_prefix(conn):
    assert tracker.issue_of_sid(conn, sd.SID) is None
    assert tracker.issue_of_sid(conn, "") is None
    iid = sd.issue_with_session(conn)
    assert tracker.issue_of_sid(conn, sd.SID) == iid
    iid2 = sd.issue_with_session(conn, claude_sid="", bg=sd.SID2[:8])
    assert tracker.issue_of_sid(conn, sd.SID2) == iid2
    iid3 = sd.issue_with_session(conn)              # 같은 세션이 새 이슈에 붙으면 가장 새 행
    assert tracker.issue_of_sid(conn, sd.SID) == iid3


def test_issue_card_waits_even_when_the_phone_was_quiet(conn, quiet):
    sd.issue_with_session(conn)
    code, obj = permask.api_create(conn, json.dumps(CARD).encode())
    assert code == 200 and obj["notified"] is False and obj["wait"] is True
    row = permask.get(conn, obj["id"])
    assert (row["state"], row["can_answer"]) == ("pending", 1)


def test_unattached_card_closes_like_before(conn, quiet):
    code, obj = permask.api_create(conn, json.dumps(CARD).encode())
    assert obj["wait"] is False and permask.get(conn, obj["id"])["state"] == "expired"


def test_can_answer_needs_true_and_the_card_tool(conn, quiet):
    """질문 카드가 아니면 권한 요청이다 — 폰에 안 갔어도 열려 있고 마감이 다르다."""
    sd.issue_with_session(conn)
    for fields in (dict(CARD, can_answer="true"), dict(CARD, can_answer=1),
                   dict(CARD, tool_name="Bash", tool_input={"command": "ls"})):
        code, obj = permask.api_create(conn, json.dumps(dict(fields, watch=1)).encode())
        assert obj["wait"] is True and obj["ttl_sec"] == permask.MAX_TTL_SEC
        row = permask.get(conn, obj["id"])
        assert (row["can_answer"], row["state"]) == (0, "pending")


def test_answer_card_wins_once_and_reports_who_won(conn, quiet):
    sd.issue_with_session(conn)
    rid = permask.api_create(conn, json.dumps(CARD).encode())[1]["id"]
    assert permask.answer_card(conn, rid, {"A와 B 중?": "A (Recommended)"}) == (True, "")
    assert permask.answer_card(conn, rid, {"A와 B 중?": "B"}) == (False, "answered")
    assert permask.api_state(conn, rid)[1] == {"state": "allow", "reason": "", "answers": {"A와 B 중?": "A (Recommended)"}}
    row = permask.get(conn, rid)
    assert row["answered_ua"] == "panel"


def test_answer_card_after_deadline_and_missing(conn, quiet):
    sd.issue_with_session(conn)
    rid = permask.api_create(conn, json.dumps(CARD).encode())[1]["id"]
    late = _now() + datetime.timedelta(seconds=permask.TTL_SEC + 1)
    assert permask.answer_card(conn, rid, {"A와 B 중?": "B"}, now=late) == (False, "expired")
    assert permask.get(conn, rid, now=_now())["state"] == "pending"     # 실패한 답은 행을 건드리지 않는다
    assert permask.answer_card(conn, 987654, {"q": "a"}) == (False, "missing")


def test_answer_card_does_not_touch_a_permission_row(conn, phone):
    rid = permask.api_create(conn, json.dumps({"session_id": sd.SID, "tool_name": "Bash",
                                                "tool_input": {"command": "ls"}}).encode())[1]["id"]
    assert permask.answer_card(conn, rid, {"q": "a"}) == (False, "missing")
    assert permask.get(conn, rid)["state"] == "pending"


def test_api_state_without_answers_is_an_empty_dict(conn, quiet):
    sd.issue_with_session(conn)
    rid = permask.api_create(conn, json.dumps(CARD).encode())[1]["id"]
    assert permask.api_state(conn, rid) == (200, {"state": "pending", "reason": "", "answers": {}})


def test_terminal_close_is_silent_and_beats_a_late_panel_answer(conn, quiet, monkeypatch):
    sd.issue_with_session(conn)
    rid = permask.api_create(conn, json.dumps(CARD).encode())[1]["id"]
    sent = capture_notes(monkeypatch)
    assert permask.close_terminal(conn, rid) == ("expired", permask.TERMINAL_REASON) and sent == []
    assert permask.answer_card(conn, rid, {"A와 B 중?": "B"})[1] == "terminal"
    assert permask.close_terminal(conn, 987654) is None


def test_claim_late_never_takes_a_card_closed_by_the_terminal(conn, quiet):
    """최종 리뷰 변이 C4 생존 — `claim_late` 의 터미널 닫힘 사유 제외는 `act` 경로에선 `answer_card` 가 먼저 `terminal` 로 돌려보내
    닿지 않는다. 겹 방어를 직접 잰다: 터미널에서 답해 닫힌 행(`expired` + `TERMINAL_REASON`)은 잡지 않고, 마감으로 닫힌 행은 잡는다."""
    sd.issue_with_session(conn)
    term = permask.api_create(conn, json.dumps(CARD).encode())[1]["id"]
    assert permask.close_terminal(conn, term) == ("expired", permask.TERMINAL_REASON)
    assert permask.claim_late(conn, term, {"A와 B 중?": "B"}) is False
    assert permask.get(conn, term)["answers"] == "" and permask.get(conn, term)["answered_ua"] == ""
    late = permask.api_create(conn, json.dumps({**CARD, "session_name": "s2"}).encode())[1]["id"]
    conn.execute("UPDATE perm_ask SET state='expired' WHERE id=?", (late,))
    assert permask.claim_late(conn, late, {"A와 B 중?": "B"}) is True


def test_terminal_close_does_not_overwrite_a_panel_answer(conn, quiet):
    sd.issue_with_session(conn)
    rid = permask.api_create(conn, json.dumps(CARD).encode())[1]["id"]
    assert permask.answer_card(conn, rid, {"A와 B 중?": "B"})[0] is True
    assert permask.close_terminal(conn, rid) == ("allow", "")


def test_open_card_matches_by_questions(conn, quiet):
    sd.issue_with_session(conn)
    rid = permask.api_create(conn, json.dumps(CARD).encode())[1]["id"]
    assert permask.open_card(conn, sd.SID, ASK["questions"])["id"] == rid
    assert permask.open_card(conn, sd.SID, [{"question": "다른 물음"}]) is None
    assert permask.open_card(conn, sd.SID2, ASK["questions"]) is None


def test_open_card_takes_the_newest_and_reports_effective_state(conn, quiet):
    sd.issue_with_session(conn)
    old = permask.api_create(conn, json.dumps(CARD).encode())[1]["id"]
    new = permask.api_create(conn, json.dumps(CARD).encode())[1]["id"]
    assert new > old and permask.open_card(conn, sd.SID, ASK["questions"])["id"] == new
    late = _now() + datetime.timedelta(seconds=permask.TTL_SEC + 1)
    assert permask.open_card(conn, sd.SID, ASK["questions"], now=late)["state"] == "expired"


def test_open_card_skips_rows_it_cannot_parse(conn, quiet):
    sd.issue_with_session(conn)
    rid = permask.api_create(conn, json.dumps(CARD).encode())[1]["id"]
    conn.execute("UPDATE perm_ask SET tool_input='{not json' WHERE id=?", (rid,))
    conn.commit()
    assert permask.open_card(conn, sd.SID, ASK["questions"]) is None


def test_issue_card_notification_opens_the_talk_face_at_the_round(conn, phone):
    iid = sd.issue_with_session(conn)
    code, obj = permask.api_create(conn, json.dumps(CARD).encode())
    assert obj["notified"] is True and obj["wait"] is True
    url = config.console_url(config.OPS_SVC_BASE, f"/issues/{iid}/talk#s-{sd.BG}")
    n = phone[-1]
    # 꼴 손질(판 3) — 이슈 번호·제목이 머리, 질문 카드 글은 요지
    assert (n["title"], n["url"]) == ("답 필요 · #1 대화 이슈", url)
    assert n["body"] == "질문 카드: s — AskUserQuestion\n→ 대화"
    assert n["actions"] == [{"action": "view", "label": "열기", "url": url}]
    assert obj["key"] not in json.dumps(n, ensure_ascii=False)
    led = conn.execute("SELECT issue_id, dedup, url FROM notification WHERE kind='perm_ask'").fetchone()
    assert (led["issue_id"], led["dedup"], led["url"]) == (iid, f"perm_ask:{obj['id']}", url)


def test_unattached_card_notification_keeps_the_perm_page(conn, phone):
    code, obj = permask.api_create(conn, json.dumps(CARD).encode())
    n = phone[-1]
    assert n["url"] == permask.page_url(obj["key"]) and n["title"] == "답 필요 · 권한 요청: s"


def test_issue_card_expiry_says_answer_in_the_issue(conn, phone):
    iid = sd.issue_with_session(conn)
    rid = permask.api_create(conn, json.dumps(CARD).encode())[1]["id"]
    assert permask.expire(conn, rid) == ("expired", "")
    n = phone[-1]
    assert "질문 카드 30분" in n["body"] and "터미널로 넘김" not in n["title"] + n["body"]
    assert n["title"] == "답 필요 · #1 대화 이슈"            # 꼴 손질(판 3) — 옛 제목 글은 요지로 갔다
    assert n["body"] == "질문 카드 30분 — 세션이 답을 기다리며 턴을 끝냈다\n→ 대화"
    assert n["url"] == config.console_url(config.OPS_SVC_BASE, f"/issues/{iid}/talk#s-{sd.BG}")
    led = conn.execute("SELECT dedup FROM notification ORDER BY id DESC").fetchone()
    assert led["dedup"] == f"perm_ask_expired:{rid}"


def test_permission_expiry_still_hands_to_the_terminal(conn, phone):
    rid = permask.api_create(conn, json.dumps({"session_id": sd.SID, "session_name": "s", "tool_name": "Bash",
                                                "tool_input": {"command": "ls"}}).encode())[1]["id"]
    permask.expire(conn, rid)
    assert phone[-1]["title"] == "답 필요 · 권한 요청 마감 지남: s"


def test_permission_expiry_opens_the_issue_talk_face(conn, phone):
    """마감 뒤에는 터미널에서만 답한다 — 알림은 승인 화면이 아니라 그 이슈 대화 면의 그 회차를 연다."""
    iid = sd.issue_with_session(conn)
    obj = permask.api_create(conn, json.dumps({"session_id": sd.SID, "session_name": "s", "tool_name": "Bash",
                                               "tool_input": {"command": "ls"}}).encode())[1]
    assert phone[-1]["url"] == permask.page_url(obj["key"])
    permask.expire(conn, obj["id"])
    n = phone[-1]
    assert n["url"] == config.console_url(config.OPS_SVC_BASE, f"/issues/{iid}/talk#s-{sd.BG}")
    assert "터미널에서만" in n["body"] and "30분" not in n["title"] + n["body"] and "3일" not in n["title"] + n["body"]


def test_card_page_has_no_approve_button(conn, phone):
    iid = sd.issue_with_session(conn)
    key = permask.api_create(conn, json.dumps(CARD).encode())[1]["key"]
    code, page = permask.view_page(conn, key)
    assert code == 200 and 'value="allow"' not in page and "<form" not in page
    assert "이 카드는 관제소 이슈 화면에서 보기를 골라 답한다" in page
    assert f'/issues/{iid}/talk#s-{sd.BG}"' in page


def test_card_link_without_bg_uses_the_claude_sid_head(conn, phone):
    """bg 가 빈 세션 행이면 대화 면 실의 열쇠는 claude sid 앞 8자다(`talkflow.threads`) — 알림도 그 자리로 간다."""
    iid = sd.issue_with_session(conn, bg="")
    permask.api_create(conn, json.dumps(CARD).encode())
    assert phone[-1]["url"] == config.console_url(config.OPS_SVC_BASE, f"/issues/{iid}/talk#s-{sd.SID[:8]}")


def test_unattached_card_page_says_answer_in_the_terminal(conn, phone):
    key = permask.api_create(conn, json.dumps(CARD).encode())[1]["key"]
    code, page = permask.view_page(conn, key)
    assert code == 200 and 'value="allow"' not in page
    assert "이슈에 안 붙은 세션이다 — 터미널에서 답한다" in page and "/issues/" not in page


def test_permission_answer_cannot_allow_a_card_row(conn, phone):
    sd.issue_with_session(conn)
    key = permask.api_create(conn, json.dumps(CARD).encode())[1]["key"]
    ok, _why = permask.answer(conn, key, "allow")
    assert ok is False
    row = permask.by_key(conn, key)
    assert (row["state"], row["answers"]) == ("pending", "")
