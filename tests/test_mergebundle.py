"""한 게이트로 묶을 머지 요청 고르기(이슈 #20701 판 3) — 순수 판정과 `merge_request` 의 두 칸."""
import sqlite3

import pytest

import config
import merge_worker
import mergebundle as mb
import tracker


def _row(rid, *, repo="demo", base="develop", branch=None, state="approved", pack="", detail="자동 처리 대기", bump=0):
    return {"id": rid, "repo": repo, "base": base, "branch": branch or f"b{rid}", "state": state, "pack": pack,
            "detail": detail, "bump": bump}


def _ids(rows):
    return [r["id"] for r in rows]


def _riders(leader, rows, details=None, limit=4):
    return _ids(mb.riders(leader, rows, details or {}, limit))


# ── alone ────────────────────────────────────────────────────────────────────

def test_plain_request_is_not_alone():
    assert mb.alone(_row(1), [_row(1)], "자동 처리 대기") == ""


def test_pack_of_only_itself_is_alone():
    row = _row(5, pack="5")
    assert mb.alone(row, [row], row["detail"])


def test_pack_with_others_is_not_alone():
    row = _row(5, pack="5,6")
    assert mb.alone(row, [row], row["detail"]) == ""


@pytest.mark.parametrize("detail,solo", [
    ("보류(1/3): 게이트 시간 초과", False),
    ("보류(2/3): 게이트 시간 초과", True),
    ("보류(1/3): 게이트 도중 브랜치가 움직였다", True),
    ("보류(1/3): fast-forward 직전 base 가 움직였다", False),
    ("대기: 같은 트리를 남이 돌린다", False),
    ("대기: 같은 트리를 남이 돌린다 · 보류 1/3 유지", False),
    ("대기: 같은 트리를 남이 돌린다 · 보류 2/3 유지", True),   # 다음 보류가 세 번째다
    ("", False),
])
def test_holds_that_send_a_request_alone(detail, solo):
    row = _row(1)
    assert bool(mb.alone(row, [row], detail)) is solo


def test_hold_pattern_follows_what_the_worker_writes(monkeypatch):
    """보류 글은 워커가 만든다 — 그 꼴이 바뀌면 여기서 진다(mergebundle 은 merge_worker 를 안 읽는다)."""
    written = []
    monkeypatch.setattr(merge_worker, "_mark", lambda conn, rid, state, detail="", **k: written.append(detail))
    monkeypatch.setattr(merge_worker, "_notify", lambda *a, **k: None)
    row = _row(1)
    for _ in range(2):
        merge_worker._hold_next(None, 1, row, written[-1] if written else "", "보류: 원격 인프라 실패")
    merge_worker._wait_held(None, 1, row, "대기: 같은 트리", written[-1])
    first, second, waiting = written
    assert [bool(mb.alone(row, [row], d)) for d in (first, second, waiting)] == [False, True, True]


def test_request_again_after_a_solo_failure_is_alone():
    old = _row(3, branch="fix", state="failed", pack="3")
    new = _row(9, branch="fix")
    assert mb.alone(new, [old, new], new["detail"])


@pytest.mark.parametrize("old", [
    _row(3, branch="fix", state="failed", pack=""),            # 혼자 돌라는 표시 없이 졌다
    _row(3, branch="fix", state="failed", pack="3,4"),         # 반쪽 묶음에서 졌다
    _row(3, branch="fix", state="merged", pack="3"),
    _row(3, branch="other", state="failed", pack="3"),
    _row(3, repo="else", branch="fix", state="failed", pack="3"),
    _row(12, branch="fix", state="failed", pack="12"),         # 뒤 요청은 「앞 요청」이 아니다
])
def test_other_earlier_rows_do_not_send_it_alone(old):
    new = _row(9, branch="fix")
    assert mb.alone(new, [old, new], new["detail"]) == ""


def test_empty_repo_is_the_default_repo():
    old = _row(3, repo="", branch="fix", state="failed", pack="3")
    new = _row(9, repo=config.MERGE_REPO_DEFAULT, branch="fix")
    assert mb.alone(new, [old, new], new["detail"])


# ── riders ───────────────────────────────────────────────────────────────────

def test_riders_follow_lane_order_up_to_the_limit():
    lead = _row(1, state="running")
    rows = [lead, _row(2), _row(3), _row(4, bump=1), _row(5)]
    assert _riders(lead, rows, limit=4) == [4, 2, 3]
    assert _riders(lead, rows, limit=2) == [4]
    assert _riders(lead, rows, limit=1) == []


def test_riders_share_repo_base_and_are_approved():
    lead = _row(1, state="running")
    rows = [lead, _row(2, repo="else"), _row(3, base="main"), _row(4, state="waiting"), _row(5, state="failed"),
            _row(6)]
    assert _riders(lead, rows) == [6]


def test_riders_of_a_plain_leader_skip_packed_rows():
    lead = _row(1, state="running")
    assert _riders(lead, [lead, _row(2, pack="2,3"), _row(4)]) == [4]


def test_two_halves_of_a_red_bundle_do_not_mix():
    ids = [1, 2, 3, 4]
    front, back = mb.split(ids)
    assert (front, back) == ([1, 2], [3, 4])
    rows = [_row(i, pack=mb.pack_text(front if i in front else back)) for i in ids] + [_row(7)]
    assert _riders(rows[0], rows) == [2]
    assert _riders(rows[2], rows) == [4]


def test_alone_leader_takes_nobody():
    lead = _row(1, state="running", detail="처리 중")
    rows = [lead, _row(2)]
    assert _riders(lead, rows, {1: "보류(2/3): 게이트 시간 초과"}) == []


def test_alone_rider_is_left_behind():
    lead = _row(1, state="running")
    rows = [lead, _row(2, pack="2"), _row(3, detail="보류(2/3): 게이트 시간 초과"), _row(4)]
    assert _riders(lead, rows) == [4]


def test_details_given_win_over_the_row():
    """집기 전 글이 따로 오면 그 글로 잰다."""
    lead = _row(1, state="running")
    rows = [lead, _row(2, detail="처리 중")]
    assert _riders(lead, rows, {2: "보류(2/3): 게이트 시간 초과"}) == []


def test_the_same_branch_rides_once():
    lead = _row(1, state="running", branch="a")
    rows = [lead, _row(2, branch="a"), _row(3, branch="b"), _row(4, branch="b"), _row(5, branch="c")]
    assert _riders(lead, rows) == [3, 5]


# ── split · pack_text ────────────────────────────────────────────────────────

@pytest.mark.parametrize("ids,halves", [([1, 2], [[1], [2]]), ([1, 2, 3], [[1, 2], [3]]),
                                        ([4, 2, 3, 1], [[4, 2], [3, 1]])])
def test_split_front_is_the_bigger_half(ids, halves):
    assert mb.split(ids) == halves


def test_pack_text_is_ascending():
    assert mb.pack_text([3302, 3301]) == "3301,3302"


# ── 칸 ───────────────────────────────────────────────────────────────────────

def test_old_db_gets_the_bundle_columns(tmp_path):
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE merge_request (id INTEGER PRIMARY KEY AUTOINCREMENT, issue_id INTEGER NOT NULL, "
                "repo TEXT NOT NULL DEFAULT 'edge', branch TEXT NOT NULL, base TEXT NOT NULL DEFAULT 'develop', "
                "green TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'waiting', "
                "detail TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, updated TEXT NOT NULL)")
    old.execute("INSERT INTO merge_request(issue_id, branch, created, updated) VALUES (1, 'b', 'x', 'x')")
    old.commit()
    old.close()
    c = tracker.connect(path)
    try:
        row = dict(c.execute("SELECT * FROM merge_request").fetchone())
    finally:
        c.close()
    assert (row["pack"], row["bundle"]) == ("", 0)
