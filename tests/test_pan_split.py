"""판 하나를 다른 이슈로 나눠 머지한 길(이슈 #20134).

판 장부의 끝남은 이 이슈 자신의 착지 머지만 근거로 받았다. 이 이슈로 머지할 수 없는 저장소(팀 레포) 때문에 판 하나를
다른 이슈로 나눠 머지하면 일이 착지해도 끝남을 적을 길이 없어 「[판 안 함]」으로 닫아야 했다(#20059 판 5 → #2456).
이제 이 이슈의 「[판 나눔] 판 k」 결정에 사람이 「나눈다」로 답하고, 세션이 그 뒤 만든 이슈를 처리 줄
「[판 나눔 처리] <이슈>.<순번> → #<나눈 이슈>」로 남기면 그 이슈의 착지 sha 가 판 k 의 끝남 근거다.
아무 이슈의 머지나 받지 않는다 — 결정과 처리 줄이 함께 서야 한다."""
import pytest

import issues
import pan_ledger as pl
import tracker
from test_issue1609 import _report
from test_pan_apply import _answer, _ask, _landed
from test_pan_ledger import LEDGER

SPLIT3 = ("[결정 필요] [판 나눔] 판 3 매일 점검 — 이 판은 팀 레포 변경이라 이 이슈로 머지할 수 없다 — "
          "1) 나눈다 — 판 3 만 담은 팀 이슈를 새로 만들어 머지하고 그 머지로 판을 끝낸다 (권장, 팀에 필요한 것만 보인다) "
          "2) 나누지 않는다 — 판 3 이 남는다 · 기본값(답 없으면): 없음 — 기다린다")
SHA = "d967e34a54"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _split(conn, *, by="user", opt=1, text=SPLIT3, link=True, land=True):
    """판 장부 이슈 A 와 판 3 을 나눠 받은 이슈 B. 결정은 B 보다 먼저 묻는다."""
    a = tracker.create(conn, "개인 트랙", size="L", body=LEDGER)
    d, addr = _ask(conn, a, text)
    if by:
        _answer(conn, d, opt, by=by)
    b = tracker.create(conn, "판 3 몫만 담은 이슈", size="S", body="판 3")
    if land:
        _landed(conn, b, sha=SHA, branch="i-split")
    if link:
        tracker.add_log(conn, a, f"{pl.SPLIT_DONE_TAG} {addr} → #{b}")
    return a, b, addr


def test_split_issue_landing_marks_the_pan_done(conn):
    a, b, _addr = _split(conn)
    code, text = pl.apply(conn, a, 3, f"끝남 {SHA}")
    assert code == 200, text
    assert pl.split_carrier(conn, a, 3, SHA) == b
    assert "[판 장부] 판 3: 손대지 않음 → 끝남 d967e34a54" in tracker.logs(conn, a)[0]["text"]


def test_without_the_link_line_it_is_refused(conn):
    a, _b, _addr = _split(conn, link=False)
    code, text = pl.apply(conn, a, 3, f"끝남 {SHA}")
    assert code == 409 and "착지한 머지 가운데" in text


@pytest.mark.parametrize("by", ["session-decided", None])
def test_decision_not_answered_by_a_person_is_refused(conn, by):
    a, _b, _addr = _split(conn, by=by)
    assert pl.apply(conn, a, 3, f"끝남 {SHA}")[0] == 409


def test_answer_no_split_is_refused(conn):
    a, _b, _addr = _split(conn, opt=2)
    assert pl.apply(conn, a, 3, f"끝남 {SHA}")[0] == 409


def test_decision_for_another_pan_does_not_cover_this_one(conn):
    a, _b, _addr = _split(conn, text=SPLIT3.replace("판 3", "판 2"))
    assert pl.apply(conn, a, 3, f"끝남 {SHA}")[0] == 409


def test_decision_without_split_tag_is_refused(conn):
    a, _b, _addr = _split(conn, text=SPLIT3.replace(pl.SPLIT_TAG + " ", ""))
    assert pl.apply(conn, a, 3, f"끝남 {SHA}")[0] == 409


def test_issue_made_before_the_decision_is_not_taken(conn):
    """결정보다 먼저 있던 이슈는 끌어오지 못한다 — 아무 이슈의 머지나 받지 않는다."""
    a, b, _addr = _split(conn)
    conn.execute("UPDATE issue SET created='2000-01-01T00:00:00' WHERE id=?", (b,))
    conn.commit()
    assert pl.apply(conn, a, 3, f"끝남 {SHA}")[0] == 409


def test_split_issue_not_landed_yet_is_refused(conn):
    a, b, _addr = _split(conn, land=False)
    tracker.merge_req_create(conn, b, "i-split", "green")          # 올렸지만 아직 착지 전
    assert pl.apply(conn, a, 3, f"끝남 {SHA}")[0] == 409


def test_link_to_another_issue_s_decision_is_refused(conn):
    """처리 줄의 결정 주소는 이 이슈의 결정이어야 한다."""
    a, b, _addr = _split(conn, link=False)
    other = tracker.create(conn, "남의 트랙", size="L", body=LEDGER)
    d, oaddr = _ask(conn, other, SPLIT3)
    _answer(conn, d, 1, by="user")
    tracker.add_log(conn, a, f"{pl.SPLIT_DONE_TAG} {oaddr} → #{b}")
    assert pl.apply(conn, a, 3, f"끝남 {SHA}")[0] == 409


def test_link_line_quoted_mid_text_is_not_read(conn):
    a, b, addr = _split(conn, link=False)
    tracker.add_log(conn, a, f"메모: 다음엔 {pl.SPLIT_DONE_TAG} {addr} → #{b} 를 남긴다")
    assert pl.split_links(conn, a) == []
    assert pl.apply(conn, a, 3, f"끝남 {SHA}")[0] == 409


def test_one_split_merge_does_not_end_two_pans(conn):
    a, _b, _addr = _split(conn, text=SPLIT3.replace("판 3", "판 2, 3"))
    assert pl.apply(conn, a, 3, f"끝남 {SHA}")[0] == 200
    code, text = pl.apply(conn, a, 2, f"끝남 {SHA}")
    assert code == 409 and "판 3 의 끝남에 이미 있다" in text


def test_close_gate_accepts_the_split_pan(conn):
    a, _b, _addr = _split(conn)
    _report(conn, a)
    for k, sha in ((1, "aaaaaaaaaa"), (2, "bbbbbbbbbb")):
        _landed(conn, a, sha=sha, branch=f"i1-p{k}")
        assert pl.apply(conn, a, k, f"끝남 {sha}")[0] == 200
    assert pl.apply(conn, a, 3, f"끝남 {SHA}")[0] == 200
    assert pl.close_gate(conn, a, "/x/bin") == ""
    assert issues.handle_close_api(a, "끝", end="완료")[0] == 200


def test_refusal_and_prompt_name_the_split_way(conn):
    a = tracker.create(conn, "개인 트랙", size="L", body=LEDGER)
    why = pl.close_gate(conn, a, "/x/bin")
    assert f"나눈 판은 {pl.SPLIT_TAG} 결정으로 나눈 이슈의 착지 sha 도 받는다" in why
    block = pl.prompt_block(tracker.get(conn, a)["body"], a)
    assert f"{pl.SPLIT_TAG} 판 <판>" in block and pl.SPLIT_DONE_TAG in block


def test_split_pans_reads_numbers_after_the_tag():
    assert pl.split_pans("[판 나눔] 판 2, 3 팀 레포 몫") == {2, 3}
    assert pl.split_pans("[판 나눔] 판 4 — 판 3 이 남는다") == {4}
    assert pl.split_pans("[판 안 함] 판 4") == set()
