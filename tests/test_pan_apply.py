"""판 장부 conn 층(이슈 #1779 판 1, Task 2) — 끝남·안 함의 근거 대조와 상태 바꾸기(`pan_ledger.apply`).

끝남은 이 이슈의 착지 머지 sha 가 있어야 하고(한 sha 가 두 판을 못 덮는다), 안 함은 사람이 「안 한다」로 답한
이 이슈의 「판 안 함」 결정이 있어야 한다. 근거 없는 상태 바꾸기는 409 평문이다."""
import json

import pytest

import config
import issues
import pan_ledger as pl
import tracker
from test_pan_ledger import LEDGER


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def _answer(conn, d, opt, by="user"):
    opts = json.loads(d["options"])
    tracker.answer_decision(conn, d["id"], answer=f"{opt}) {opts[opt - 1]}", answer_opt=opt, by=by)


def _ledgered(conn):
    return tracker.create(conn, "트랙", size="L", body=LEDGER)


def _landed(conn, iid, sha="52811040e8", branch="i1-a"):
    rid = tracker.merge_req_create(conn, iid, branch, "green")
    tracker.merge_req_mark(conn, rid, "merged", sha)
    return rid


SKIP3 = ("[결정 필요] [판 안 함] 판 3 매일 점검 — 고객이 원치 않는다고 했다 — "
         "1) 안 한다 — 판 3 을 장부에서 닫는다 2) 이어 간다 — 판 3 이 남는다 (권장, 계획대로) "
         "· 기본값(답 없으면): 없음 — 기다린다")


def _ask(conn, iid, text=SKIP3):
    issues.handle_log(iid, _form(text=text, back=""))
    d = conn.execute("SELECT * FROM issue_decision WHERE issue_id=? ORDER BY seq DESC", (iid,)).fetchone()
    return d, f"{iid}.{d['seq']}"


def _pans(conn, iid):
    return {p.k: p for p in pl.parse_ledger(tracker.get(conn, iid)["body"])}


# ── 끝남 ──────────────────────────────────────────────────────────────

def test_done_needs_a_landed_merge_of_this_issue(conn):
    iid, other = _ledgered(conn), _ledgered(conn)
    _landed(conn, other, sha="aaaaaaaaaa")
    assert pl.apply(conn, iid, 3, "끝남 aaaaaaaaaa")[0] == 409
    _landed(conn, iid, sha="bbbbbbbbbb")
    assert pl.apply(conn, iid, 3, "끝남 bbbbbbb")[0] == 200       # 7자 앞자리
    assert "[판 장부] 판 3: 손대지 않음 → 끝남 bbbbbbb" in tracker.logs(conn, iid)[0]["text"]
    assert _pans(conn, iid)[3].sha == "bbbbbbb"


def test_one_sha_cannot_cover_two_pans(conn):
    iid = _ledgered(conn)
    _landed(conn, iid, sha="52811040e8ff")                       # 판 1 이 이미 끝남 52811040e8
    code, text = pl.apply(conn, iid, 3, "끝남 52811040e8ff")
    assert code == 409 and "판 1" in text
    assert _pans(conn, iid)[3].state == ""


def test_landed_shas_newest_first_and_skip_unmerged(conn):
    iid = _ledgered(conn)
    _landed(conn, iid, sha="1111111111", branch="i1-a")
    _landed(conn, iid, sha="2222222222 다음 글", branch="i1-b")
    tracker.merge_req_create(conn, iid, "i1-c", "green")       # 아직 waiting
    assert pl.landed_shas(conn, iid) == ["2222222222", "1111111111"]


def test_sha_matches():
    assert pl.sha_matches("abcdef1", "abcdef1234")
    assert pl.sha_matches("abcdef1234", "abcdef1")
    assert not pl.sha_matches("abcdef", "abcdef1234")            # 7자 미만
    assert not pl.sha_matches("abcdef2", "abcdef1234")
    assert not pl.sha_matches("bbbbbbb", "abbbbbbbbb")            # 앞자리만 — 가운데 포함은 아니다
    assert not pl.sha_matches("abbbbbbbbb", "bbbbbbb")


# ── 안 함 ─────────────────────────────────────────────────────────────

def test_skip_needs_a_human_answer_on_a_skip_decision(conn):
    iid = _ledgered(conn)
    issues.handle_log(iid, _form(text=f"[결정 필요] [판 안 함] 판 3 매일 점검 — 고객이 원치 않는다고 했다 — "
                                    "1) 안 한다 — 판 3 을 장부에서 닫는다 2) 이어 간다 — 판 3 이 남는다 (권장, 계획대로) "
                                    "· 기본값(답 없으면): 없음 — 기다린다", back=""))
    d = conn.execute("SELECT * FROM issue_decision WHERE issue_id=? ORDER BY seq DESC", (iid,)).fetchone()
    addr = f"{iid}.{d['seq']}"
    assert pl.apply(conn, iid, 3, f"안 함 {addr}")[0] == 409                    # 아직 답 없음
    _answer(conn, d, 1, by="session-decided")
    assert pl.apply(conn, iid, 3, f"안 함 {addr}")[0] == 409                    # 세션이 스스로 답함
    tracker.answer_decision(conn, d["id"], answer="1) 안 한다", answer_opt=1, by="user")
    assert pl.apply(conn, iid, 3, f"안 함 {addr}")[0] == 200
    assert _pans(conn, iid)[3].addr == addr


def test_skip_answer_keep_going_is_refused(conn):
    iid = _ledgered(conn)
    d, addr = _ask(conn, iid)
    _answer(conn, d, 2)                                           # 「이어 간다」
    assert pl.apply(conn, iid, 3, f"안 함 {addr}")[0] == 409


def test_skip_decision_for_other_pan_is_refused(conn):
    iid = _ledgered(conn)
    d, addr = _ask(conn, iid, SKIP3.replace("판 3", "판 2"))
    _answer(conn, d, 1)
    assert pl.apply(conn, iid, 3, f"안 함 {addr}")[0] == 409
    assert pl.apply(conn, iid, 2, f"안 함 {addr}")[0] == 200


def test_skip_decision_of_other_issue_is_refused(conn):
    iid, other = _ledgered(conn), _ledgered(conn)
    d, addr = _ask(conn, other)
    _answer(conn, d, 1)
    code, text = pl.apply(conn, iid, 3, f"안 함 {addr}")
    assert code == 409 and f"#{iid}" in text
    assert pl.apply(conn, other, 3, f"안 함 {addr}")[0] == 200


def test_skip_decision_without_tag_is_refused(conn):
    iid = _ledgered(conn)
    d, addr = _ask(conn, iid, SKIP3.replace(pl.SKIP_TAG + " ", ""))
    _answer(conn, d, 1)
    assert pl.apply(conn, iid, 3, f"안 함 {addr}")[0] == 409


def test_user_via_session_answer_counts(conn):
    iid = _ledgered(conn)
    d, addr = _ask(conn, iid)
    _answer(conn, d, 1, by="user-via-session")
    assert pl.apply(conn, iid, 3, f"안 함 {addr}")[0] == 200


def test_skip_pans_reads_numbers_after_tag():
    assert pl.skip_pans("[판 안 함] 판 2, 3 매일 점검") == {2, 3}
    assert pl.skip_pans("[판 안 함] 판 2·3 — 이유") == {2, 3}
    assert pl.skip_pans("[판 안 함] 판 4 — 판 3 이 남는다") == {4}
    assert pl.skip_pans("판 3 을 안 한다") == set()


def test_skip_pans_number_glued_to_word_does_not_count():
    assert pl.skip_pans("[판 안 함] 판 3, 12월 점검 — 고객 요청") == {3}
    assert pl.skip_pans("[판 안 함] 판 12월 점검") == set()
    assert pl.skip_pans("[판 안 함] 판 2, 3") == {2, 3}                 # 끝에서 끝나도 된다


# ── 진행·기다림·없음·문법 ──────────────────────────────────────────────

def test_second_progress_refused(conn):
    iid = _ledgered(conn)                                         # 판 2 가 진행
    code, text = pl.apply(conn, iid, 3, "진행")
    assert code == 409 and "판 2 가 진행이다" in text
    assert pl.apply(conn, iid, 2, "진행")[0] == 200               # 제 판은 다시 적어도 된다


def test_wait_past_date_refused(conn):
    iid = _ledgered(conn)
    assert pl.apply(conn, iid, 3, "기다림 2020-01-01 — 지난 날짜")[0] == 409
    code, text = pl.apply(conn, iid, 3, "기다림 2999-12-09 — 한 달 오탐 집계")
    assert code == 200
    assert text.splitlines()[0] == f"pan #{iid} 판 3: 기다림 2999-12-09 — 한 달 오탐 집계"
    p = _pans(conn, iid)[3]
    assert (p.state, p.date, p.cond) == ("기다림", "2999-12-09", "한 달 오탐 집계")


@pytest.fixture
def morning(monkeypatch):
    """오늘 07:00 으로 굳힌다 — 시각 없는 기다림은 그날 08:00 이라(#20485 판 2) 08:00 뒤에 돌면 「지났다」로 진다."""
    monkeypatch.setattr(tracker, "_now", lambda: f"{tracker.today_str()}T07:00:00")


def test_wait_today_is_allowed(conn, morning):
    iid = _ledgered(conn)
    assert pl.apply(conn, iid, 3, f"기다림 {tracker.today_str()} — 오늘")[0] == 200


def test_none_removes_status_line(conn):
    iid = _ledgered(conn)
    code, text = pl.apply(conn, iid, 2, "없음")
    assert code == 200
    assert _pans(conn, iid)[2].state == ""
    assert "[판 장부] 판 2: 진행 → 손대지 않음" in tracker.logs(conn, iid)[0]["text"]
    body = tracker.get(conn, iid)["body"]
    assert body == LEDGER.replace("크기: M\n상태: 진행\n", "크기: M\n")


def test_unknown_grammar_is_400(conn):
    iid = _ledgered(conn)
    code, text = pl.apply(conn, iid, 3, "끝났음")
    assert code == 400
    assert "진행 | 기다림 YYYY-MM-DD[ HH:MM] — 조건 | 끝남 <sha> | 안 함 <이슈>.<순번> | 없음" in text
    assert tracker.get(conn, iid)["body"] == LEDGER


def test_control_char_in_value_is_400_not_a_crash(conn):
    iid = _ledgered(conn)
    for bad in ("기다림 2999-01-01 — a\rb", "기다림 2999-01-01 — a\x00b"):
        code, text = pl.apply(conn, iid, 3, bad)
        assert code == 400 and pl.GRAMMAR in text, bad
        assert pl.handle_api(iid, "3", bad)[0] == 400
    assert tracker.get(conn, iid)["body"] == LEDGER


def test_issue_without_ledger_is_409_and_names_issue_milestone(conn):
    iid = tracker.create(conn, "장부 없음", size="M", body="그냥 본문")
    code, text = pl.apply(conn, iid, 1, "진행")
    assert code == 409
    assert f"{config.CLI_BIN}/issue-milestone {iid} --file" in text


def test_missing_issue_404_and_missing_pan_409(conn):
    assert pl.apply(conn, 99999, 1, "진행")[0] == 404
    iid = _ledgered(conn)
    assert pl.apply(conn, iid, 9, "진행")[0] == 409


def test_response_lists_every_pan(conn):
    iid = _ledgered(conn)
    code, text = pl.apply(conn, iid, 2, "없음")
    lines = text.splitlines()
    assert lines[0] == f"pan #{iid} 판 2: 손대지 않음"
    assert lines[1:] == ["- 판 1/3 「판 장부와 닫기 문지기」 — 끝남 52811040e8",
                         "- 판 2/3 「같은 이슈 이어 가기」 — 손대지 않음",
                         "- 판 3/3 「매일 점검」 — 손대지 않음"]


def test_handle_api_rejects_bad_pan_number(conn):
    iid = _ledgered(conn)
    assert pl.handle_api(iid, "x", "진행")[0] == 400
    assert pl.handle_api(iid, "3", "기다림 2999-01-01 — 조건")[0] == 200
    assert _pans(conn, iid)[3].state == "기다림"


# ── 이미 깨운 날짜(이슈 #20018) ────────────────────────────────────────

def test_wait_on_an_already_woken_date_is_refused(conn, morning):
    """깨운 (판, 날짜)는 다시 깨우지 않는다 — `issue-followup --wait-until` 만 거절하고 `issue-pan` 은 받던 구멍."""
    iid = _ledgered(conn)
    today = tracker.today_str()
    assert pl.apply(conn, iid, 3, f"기다림 {today} — 조건")[0] == 200
    tracker.add_log(conn, iid, f"{pl.WAKE_TAG} 판 3 {today} — launched")
    before = tracker.get(conn, iid)["body"], len(tracker.logs(conn, iid))
    code, text = pl.apply(conn, iid, 3, f"기다림 {today} — 다른 조건")
    assert code == 400 and "그 날짜는 이미 깨웠다" in text
    assert pl.apply(conn, iid, 3, f"기다림 {today} — 조건")[0] == 200            # 글자까지 같은 값은 무동작
    assert (tracker.get(conn, iid)["body"], len(tracker.logs(conn, iid))) == before
    assert pl.apply(conn, iid, 2, f"기다림 {today} — 조건")[0] == 200            # 다른 판은 깨운 적이 없다
