"""팀으로 올려 번호가 바뀐 이슈의 판 끝남(이슈 #20733).

올리기는 머지 요청 행을 옛 개인 번호에 그대로 둔다. 판 끝남의 근거를 새 번호의 행에서만 찾으면 옛 번호로 착지한 판을
끝남으로 적을 길이 없다(#20701 → #2669 판 2). 여기서 재는 것: 옛 번호 착지와 그 머지에 실린 커밋을 받는다, 남의 이슈 sha 와
다른 판이 쓴 sha 는 그대로 거절한다, 나눈 이슈(`split_carrier`)도 번호가 바뀐 앞뒤를 한 이슈로 본다."""
import pytest

import migrate
import pan_ledger as pl
import team_fixture
import tracker
from test_pan_apply import _answer, _ask, _landed
from test_pan_carried import LEDGER as LEDGER2
from test_pan_carried import repo  # noqa: F401 — 픽스처
from test_pan_ledger import LEDGER
from test_pan_split import SHA, SPLIT3

NEW = 150


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    yield c
    c.close()


def _promote(conn, old, new=NEW, body=LEDGER):
    """올리기가 남기는 모습 — 새 팀 행과 봉한 옛 행. 머지 요청은 옛 번호에 남는다."""
    team_fixture.team_issue(conn, new, size="L", body=body, created=tracker._now())
    migrate.seal_one(conn, old, new, f"/issues/{new}")
    return new


def test_merge_landed_under_the_old_number_ends_the_pan(conn):
    old = tracker.create(conn, "트랙", size="L", body=LEDGER)
    _landed(conn, old, sha="712e1265c0")
    new = _promote(conn, old)
    code, text = pl.apply(conn, new, 3, "끝남 712e1265c")
    assert code == 200, text


def test_landed_shas_joins_both_numbers_newest_first(conn):
    old = tracker.create(conn, "트랙", size="L", body=LEDGER)
    _landed(conn, old, sha="1111111111", branch="a")
    late = tracker.merge_req_create(conn, old, "b", "green")      # 올릴 때 큐에 서 있었다
    new = _promote(conn, old)
    _landed(conn, new, sha="3333333333", branch="c")
    tracker.merge_req_mark(conn, late, "merged", "2222222222")
    assert pl.landed_shas(conn, new) == ["3333333333", "2222222222", "1111111111"]
    assert "이 이슈의 착지 머지: 3333333333, 2222222222, 1111111111" in pl.close_gate(conn, new, "/x/bin")


def test_commit_carried_by_an_old_number_merge_is_accepted(conn, repo):  # noqa: F811
    old = tracker.create(conn, "트랙", size="L", body=LEDGER2)
    _landed(conn, old, sha=repo["merge"][:10])
    new = _promote(conn, old, body=LEDGER2)
    assert pl.carried_by(conn, new, repo["design"][:10]) == repo["merge"][:10]
    assert pl.apply(conn, new, 1, f"끝남 {repo['design'][:10]}")[0] == 200
    assert pl.apply(conn, new, 2, f"끝남 {repo['old'][:10]}")[0] == 409      # 머지 전부터 있던 커밋


def test_unrelated_sha_and_a_reused_sha_are_still_refused(conn):
    old = tracker.create(conn, "트랙", size="L", body=LEDGER)
    other = tracker.create(conn, "남의 트랙", size="L", body=LEDGER)
    _landed(conn, old, sha="52811040e8")                          # 판 1 이 이미 쓴 sha
    _landed(conn, other, sha="aaaaaaaaaa")
    new = _promote(conn, old)
    code, text = pl.apply(conn, new, 3, "끝남 aaaaaaaaaa")
    assert code == 409 and "착지한 머지 가운데" in text
    code, text = pl.apply(conn, new, 3, "끝남 52811040e8")
    assert code == 409 and "판 1 의 끝남에 이미 있다" in text
    plain = team_fixture.team_issue(conn, NEW + 1, size="L", body=LEDGER) or NEW + 1      # 올린 적 없는 팀 이슈
    assert pl.apply(conn, plain, 3, "끝남 52811040e8")[0] == 409


def _split(conn, *, before=False):
    """판 장부 이슈 a 와 판 3 을 나눠 받은 이슈 b. `before` 면 b 가 결정보다 먼저 있었다."""
    a = tracker.create(conn, "트랙", size="L", body=LEDGER)
    d, addr = _ask(conn, a, SPLIT3)
    _answer(conn, d, 1)
    b = tracker.create(conn, "판 3 몫", size="S", body="판 3")
    if before:
        conn.execute("UPDATE issue SET created='2000-01-01T00:00:00' WHERE id=?", (b,))
        conn.commit()
    return a, b, addr


@pytest.mark.parametrize("named", ["old", "new"])
@pytest.mark.parametrize("landed", ["old", "new"])
def test_split_issue_promoted_later_still_carries(conn, named, landed):
    """처리 줄이 어느 번호를 적었든, 어느 번호로 착지했든 나눈 이슈 하나다."""
    a, b, addr = _split(conn)
    if landed == "old":
        _landed(conn, b, sha=SHA)
    new = _promote(conn, b, body="판 3")
    if landed == "new":
        _landed(conn, new, sha=SHA)
    tracker.add_log(conn, a, f"{pl.SPLIT_DONE_TAG} {addr} → #{b if named == 'old' else new}")
    code, text = pl.apply(conn, a, 3, f"끝남 {SHA}")
    assert code == 200, text


@pytest.mark.parametrize("named", ["old", "new"])
def test_issue_older_than_the_decision_is_not_taken_by_promoting_it(conn, named):
    """새 번호의 만든 때는 올린 때다 — 결정보다 먼저 있던 이슈가 올리기로 새것이 되지 않는다."""
    a, b, addr = _split(conn, before=True)
    _landed(conn, b, sha=SHA)
    new = _promote(conn, b, body="판 3")
    tracker.add_log(conn, a, f"{pl.SPLIT_DONE_TAG} {addr} → #{b if named == 'old' else new}")
    assert pl.apply(conn, a, 3, f"끝남 {SHA}")[0] == 409


def test_track_promoted_after_the_split_keeps_its_split_pan(conn):
    """트랙 자신이 올라가면 처리 줄의 결정 주소는 옛 번호다."""
    a, b, addr = _split(conn)
    _landed(conn, b, sha=SHA)
    new = _promote(conn, a)
    tracker.add_log(conn, new, f"{pl.SPLIT_DONE_TAG} {addr} → #{b}")
    code, text = pl.apply(conn, new, 3, f"끝남 {SHA}")
    assert code == 200, text
