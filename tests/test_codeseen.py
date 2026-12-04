"""본 기록과 본 뒤 범위(이슈 #1374 Task 3 — spec 5.4, 결정 30·31·48~54·56·81·89, C40).

지키는 것. ① 본 기록은 트래커 표 둘(`code_seen` 이력 20줄·`code_seen_hold` 보류)이고 저장소에는 아무것도 안
쓴다. ② 같은 sha 를 다시 적으면 줄이 안 늘고, 20줄을 넘으면 같은 거래에서 오래된 줄이 지워진다. ③ 보류는 어느
연결(다른 탭 흉내)에서도 그 끝까지 적지 않게 막고 끝이 움직이면 풀린다. ④ 범위·강제·까닭 넷·「이 브랜치에만」
판정이 임시 저장소의 갈래마다 맞고, 칸 수는 두 목록의 합이다.
"""
import json
import os
import re
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import auth  # noqa: E402
import codeseen  # noqa: E402
import config  # noqa: E402
import console  # noqa: E402
import helpers  # noqa: E402
import people  # noqa: E402
import remotebranch  # noqa: E402
import sesstoken  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402

git = helpers.git
B = "origin/for-x"


def _sha(n):
    return f"{n:040x}"


@pytest.fixture
def pair(tmp_path, monkeypatch):
    p = helpers.remote_pair(tmp_path)
    helpers.use_repo(monkeypatch, "edge", str(p.mine))
    return p


def _spec():
    return dict(config.merge_repo("edge"), key="edge")


def _fetch(pair):
    git(pair.mine, "fetch", "-q", "origin")
    remotebranch.invalidate()


def _rev(pair, rev):
    return git(pair.mine, "rev-parse", rev)


def _commit(repo, files, msg, who="팀원"):
    for name, text in files.items():
        p = repo / name
        if text is None:
            git(repo, "rm", "-q", "--", name, author=who)
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        git(repo, "add", "--", name, author=who)
    git(repo, "commit", "-q", "-m", msg, author=who)
    return git(repo, "rev-parse", "HEAD")


def _dev_push(pair, files, msg):
    """팀원이 develop 에 바로 커밋을 올린다(첫 부모 줄 위)."""
    m = pair.mate
    git(m, "fetch", "-q", "origin", author="팀원")
    git(m, "checkout", "-q", "-B", "develop", "origin/develop", author="팀원")
    sha = _commit(m, files, msg)
    git(m, "push", "-q", "origin", "develop:develop", author="팀원")
    return sha


def _q(**kw):
    return {k: [v] for k, v in kw.items()}


# ── 표 ──────────────────────────────────────────────────────────────────────

def test_record_skips_same_sha_and_trims_to_20_in_one_transaction(conn):
    first = codeseen.record(conn, "edge", B, _sha(1))
    assert codeseen.record(conn, "edge", B, _sha(1)) == first              # 같은 sha — 줄을 안 더한다
    assert len(codeseen.history(conn, "edge", B)) == 1
    for n in range(2, 26):
        codeseen.record(conn, "edge", B, _sha(n))
    codeseen.record(conn, "edge", "origin/other", _sha(99))               # 다른 브랜치는 따로 센다
    hist = codeseen.history(conn, "edge", B)
    assert len(hist) == remotebranch.SEEN_HISTORY == 20
    assert [h.sha for h in hist] == [_sha(n) for n in range(6, 26)]       # 오래된 것 → 새것
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", hist[-1].at)   # tracker._now() 꼴
    assert len(codeseen.history(conn, "edge", "origin/other")) == 1
    seen = []
    conn.set_trace_callback(seen.append)
    try:
        codeseen.record(conn, "edge", B, _sha(26))
    finally:
        conn.set_trace_callback(None)
    kinds = [s.split()[0].upper() for s in seen if s.split()[0].upper() in ("BEGIN", "INSERT", "DELETE", "COMMIT")]
    assert kinds == ["BEGIN", "INSERT", "DELETE", "COMMIT"]               # 더하기와 자르기가 한 거래
    assert len(codeseen.history(conn, "edge", B)) == 20
    with pytest.raises(ValueError):
        codeseen.record(conn, "edge", B, "abc")                            # 40자 전부만 받는다


def test_hold_blocks_same_tip_from_any_request_and_lifts_when_tip_moves(conn):
    p = codeseen.record(conn, "edge", B, _sha(1))
    s = codeseen.record(conn, "edge", B, _sha(2))
    assert codeseen.undo(conn, "edge", B, s, _sha(2)) is True
    other = tracker.connect()                                             # 다른 탭·기기 흉내 — 새 연결
    try:
        assert codeseen.held(other, "edge", B) == _sha(2)
        assert codeseen.record(other, "edge", B, _sha(2)) is None         # 그 끝까지는 적지 않는다
        assert [h.id for h in codeseen.history(other, "edge", B)] == [p]
        t = codeseen.record(other, "edge", B, _sha(3))                    # 끝이 움직였다 — 보류를 풀고 적는다
        assert t and codeseen.held(other, "edge", B) == ""
        assert [h.sha for h in codeseen.history(other, "edge", B)] == [_sha(1), _sha(3)]
    finally:
        other.close()


def test_undo_only_last_row_with_matching_to_then_mark_lifts_hold(conn):
    p = codeseen.record(conn, "edge", B, _sha(1))
    s = codeseen.record(conn, "edge", B, _sha(2))
    assert codeseen.undo(conn, "edge", B, p, _sha(1)) is False            # 맨 끝 줄이 아니다
    assert codeseen.undo(conn, "edge", B, s, _sha(1)) is False            # sha 가 to 와 다르다
    assert codeseen.undo(conn, "edge", "origin/other", s, _sha(2)) is False
    assert len(codeseen.history(conn, "edge", B)) == 2 and codeseen.held(conn, "edge", B) == ""
    assert codeseen.undo(conn, "edge", B, s, _sha(2)) is True
    assert [h.sha for h in codeseen.history(conn, "edge", B)] == [_sha(1)]
    assert codeseen.held(conn, "edge", B) == _sha(2)
    m = codeseen.mark(conn, "edge", B, _sha(2))
    assert m and codeseen.held(conn, "edge", B) == ""
    assert [h.sha for h in codeseen.history(conn, "edge", B)] == [_sha(1), _sha(2)]
    assert codeseen.record(conn, "edge", B, _sha(2)) == m


def test_record_never_goes_back_to_an_ancestor_of_the_last_seen(pair, conn):
    """머지 전 리뷰 — 옛 탭·되살린 탭·「변경」 칩이 옛 `to` 로 다시 GET 해도 본 기록이 뒤로 가지 않는다. 양 상태:
    자손(새 커밋)은 적고, 강제로 덮어쓴 끝(조상 아님)도 적고, 조상만 안 적는다. 보류·되돌리기 길은 그대로다."""
    path = _spec()["path"]
    x1 = helpers.mate_push(pair, "for-x", {"a.txt": "a\n"}, "하나")
    x2 = helpers.mate_push(pair, "for-x", {"b.txt": "b\n"}, "둘")
    x3 = helpers.mate_push(pair, "for-x", {"c.txt": "c\n"}, "셋")
    _fetch(pair)
    for s in (x1, x2, x3):
        codeseen.record(conn, "edge", B, s, path=path)
    last = codeseen.history(conn, "edge", B)[-1]
    assert codeseen.record(conn, "edge", B, x2, path=path) == last.id     # 조상 — 안 적고 맨 끝 줄 id
    assert codeseen.record(conn, "edge", B, x1, path=path) == last.id
    assert [h.sha for h in codeseen.history(conn, "edge", B)] == [x1, x2, x3]
    x4 = helpers.mate_push(pair, "for-x", {"d.txt": "d\n"}, "넷")         # 자손 — 적는다
    _fetch(pair)
    r4 = codeseen.record(conn, "edge", B, x4, path=path)
    assert r4 != last.id and [h.sha for h in codeseen.history(conn, "edge", B)] == [x1, x2, x3, x4]
    git(pair.mate, "reset", "-q", "--hard", x2, author="팀원")             # 강제 — 조상이 아니다, 적는다
    f = _commit(pair.mate, {"e.txt": "e\n"}, "다섯 — 강제")
    git(pair.mate, "push", "-q", "--force", "origin", "for-x:for-x", author="팀원")
    _fetch(pair)
    rf = codeseen.record(conn, "edge", B, f, path=path)
    assert [h.sha for h in codeseen.history(conn, "edge", B)] == [x1, x2, x3, x4, f]
    assert codeseen.record(conn, "edge", B, x2, path=path) == rf          # 강제 뒤 끝의 조상 — 안 적는다
    assert codeseen.undo(conn, "edge", B, rf, f) is True                  # 되돌리기 — 맨 끝이 x4, 보류 f
    assert codeseen.record(conn, "edge", B, f, path=path) is None         # 보류 길 그대로
    r = codeseen.record(conn, "edge", B, x1, path=path)                   # x4 의 조상 — 안 적고 보류도 안 푼다
    assert r == r4 and codeseen.held(conn, "edge", B) == f
    assert [h.sha for h in codeseen.history(conn, "edge", B)] == [x1, x2, x3, x4]


def test_schema_is_idempotent_on_reconnect(tmp_path):
    db = str(tmp_path / "t.db")
    c = tracker.connect(db)
    try:
        codeseen.record(c, "edge", B, _sha(1))
        codeseen.undo(c, "edge", B, codeseen.record(c, "edge", B, _sha(2)), _sha(2))
    finally:
        c.close()
    c = tracker.connect(db)
    try:
        assert [h.sha for h in codeseen.history(c, "edge", B)] == [_sha(1)]
        assert codeseen.held(c, "edge", B) == _sha(2)
        idx = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert "idx_code_seen_rb" in idx
        pk = [r[1] for r in c.execute("PRAGMA table_info(code_seen_hold)") if r[5]]
        assert pk == ["repo", "branch"]
    finally:
        c.close()


# ── 범위 ────────────────────────────────────────────────────────────────────

def test_range_first_visit_base_when_1_to_300_files_else_last(pair, monkeypatch):
    dev = _dev_push(pair, {"d.txt": "d\n"}, "develop 하나 더")
    helpers.mate_push(pair, "for-x", {"a.txt": "a\n", "b.txt": "b\n"}, "둘")
    tip = helpers.mate_push(pair, "for-x", {"c.txt": "c\n"}, "셋")
    git(pair.mate, "push", "-q", "origin", f"{dev}:refs/heads/at-dev", author="팀원")
    _fetch(pair)
    spec = _spec()
    r = codeseen.resolve_range(spec, B, tip, {}, [])
    assert (r.mode, r.frm, r.to, r.note) == ("base", dev, tip, "")
    monkeypatch.setattr(remotebranch, "FILES_MAX", 2)                     # 갈라진 뒤 3파일 > 상한
    r = codeseen.resolve_range(spec, B, tip, {}, [])
    assert (r.mode, r.frm, r.to) == ("last", _rev(pair, f"{tip}^"), tip)
    r = codeseen.resolve_range(spec, "origin/at-dev", dev, {}, [])         # 갈라진 뒤 0파일
    assert (r.mode, r.frm, r.to) == ("last", _rev(pair, f"{dev}^"), dev)


def test_range_since_then_again_when_tip_unchanged(pair, conn):
    s1 = helpers.mate_push(pair, "for-x", {"a.txt": "a\n"}, "하나")
    _fetch(pair)
    spec = _spec()
    codeseen.record(conn, "edge", B, s1)
    hist = codeseen.history(conn, "edge", B)
    r = codeseen.resolve_range(spec, B, s1, {}, hist)                     # 한 줄이고 끝과 같다 — 처음 규칙
    assert r.mode in ("base", "last") and r.to == s1
    t = helpers.mate_push(pair, "for-x", {"b.txt": "b\n"}, "둘")
    _fetch(pair)
    r = codeseen.resolve_range(spec, B, t, {}, hist)
    assert (r.mode, r.frm, r.to, r.note) == ("since", s1, t, "")
    codeseen.record(conn, "edge", B, t)
    r = codeseen.resolve_range(spec, B, t, {}, codeseen.history(conn, "edge", B))
    assert (r.mode, r.frm, r.to) == ("again", s1, t)
    # 주소가 이긴다 — 받기로 끝이 움직여도 그린 `to` 까지
    t2 = helpers.mate_push(pair, "for-x", {"c.txt": "c\n"}, "셋")
    _fetch(pair)
    r = codeseen.resolve_range(spec, B, t2, _q(**{"from": s1, "to": t, "mode": "since"}), [])
    assert (r.mode, r.frm, r.to) == ("since", s1, t)
    r = codeseen.resolve_range(spec, B, t2, _q(to=t, mode="last"), [])
    assert (r.mode, r.frm, r.to) == ("last", s1, t)
    r = codeseen.resolve_range(spec, B, t2, _q(**{"from": s1}), [])       # 「다시 그리기」 — to 를 뺐다
    assert (r.mode, r.frm, r.to) == ("since", s1, t2)


def test_range_unknown_from_and_to_get_the_two_sentences(pair):
    tip = helpers.mate_push(pair, "for-x", {"a.txt": "a\n"}, "하나")
    _fetch(pair)
    spec = _spec()
    ghost = "ab" * 20
    r = codeseen.resolve_range(spec, B, tip, _q(**{"from": ghost, "mode": "since"}), [])
    assert r.note == "본 커밋 ababababab 를 이 저장소에서 찾지 못했다 — 처음 보는 브랜치처럼 보인다"
    assert r.mode == "base" and r.to == tip
    r = codeseen.resolve_range(spec, B, tip, _q(to=ghost), [])
    assert r.note == "그린 끝 커밋 ababababab 를 찾지 못했다" and r.to == tip
    r = codeseen.resolve_range(spec, B, tip, _q(**{"from": "--output=/tmp/x"}), [])   # 모양이 아니면 git 0회
    assert r.note.startswith("본 커밋 --output=/ 를") and r.mode == "base"
    gone = codeseen.Seen(1, ghost, "2026-10-30T00:00:00")
    r = codeseen.resolve_range(spec, B, tip, {}, [gone])                   # 기록 sha 가 gc 로 사라졌다
    assert r.note.startswith("본 커밋 ababababab") and r.mode == "base"


# ── 나누기 · 까닭 ────────────────────────────────────────────────────────────

def test_split_forced_reports_missing_commits_and_files_seen_vs_tip(pair):
    x1 = helpers.mate_push(pair, "for-x", {"a.txt": "a\n"}, "하나")
    x2 = helpers.mate_push(pair, "for-x", {"b.txt": "b\n"}, "둘")
    _fetch(pair)                                                          # 본 커밋은 받은 커밋이다
    git(pair.mate, "reset", "-q", "--hard", x1, author="팀원")
    x3 = _commit(pair.mate, {"c.txt": "c\n"}, "셋 — 강제")
    git(pair.mate, "push", "-q", "--force", "origin", "for-x:for-x", author="팀원")
    _fetch(pair)
    s = codeseen.split(_spec(), x2, x3, "develop")
    assert s.forced and s.missing == [x2] and s.missing_total == 1
    assert s.only == ["c.txt"] and s.dev == ["b.txt"]                     # 파일은 본 커밋 대 지금 끝
    assert s.commits == [x3] and s.total == 1 and s.reason == ""
    c = codeseen.compute_counts(_spec(), x2, x3)
    assert (c.k, c.missing, c.commits, c.files, c.own_files) == ("forced", 1, 1, 2, 1)
    assert codeseen.counts_text(c) == "강제로 바뀜 · 빠진 커밋 1개 · 본 뒤 1커밋"


def _case(pair, case):
    """까닭 넷의 갈래 — (본 sha, 끝 sha)."""
    m = pair.mate
    if case == "moved":                     # 강제이고 끝이 develop 안
        seen = helpers.mate_push(pair, "for-x", {"a.txt": "a\n"}, "내 것")
        _fetch(pair)                        # 본 커밋은 받은 커밋이다
        d2 = _dev_push(pair, {"d.txt": "d\n"}, "develop")
        git(m, "push", "-q", "--force", "origin", f"{d2}:refs/heads/for-x", author="팀원")
        return seen, d2
    if case == "caught_up":                 # 강제 아니고 끝이 develop 첫 부모 줄 위
        d1 = _rev(pair, "origin/develop")
        git(m, "push", "-q", "origin", f"{d1}:refs/heads/for-x", author="팀원")
        d2 = _dev_push(pair, {"d.txt": "d\n"}, "develop")
        git(m, "push", "-q", "origin", f"{d2}:refs/heads/for-x", author="팀원")
        return d1, d2
    if case == "merged":                    # develop 안이지만 첫 부모 줄 위가 아니다
        seen = helpers.mate_push(pair, "for-x", {"a.txt": "a\n"}, "하나")
        x2 = helpers.mate_push(pair, "for-x", {"b.txt": "b\n"}, "둘")
        _dev_push(pair, {"d.txt": "d\n"}, "develop")
        git(m, "merge", "-q", "--no-ff", "-m", "for-x 합치기", "for-x", author="팀원")
        git(m, "push", "-q", "origin", "develop:develop", author="팀원")
        return seen, x2
    # dev_merged_in — develop 을 이 브랜치로 머지했다(끝이 develop 밖)
    seen = helpers.mate_push(pair, "for-x", {"a.txt": "a\n"}, "하나")
    _dev_push(pair, {"d.txt": "d\n"}, "develop")
    git(m, "checkout", "-q", "for-x", author="팀원")
    git(m, "merge", "-q", "--no-ff", "-m", "develop 들이기", "origin/develop", author="팀원")
    git(m, "push", "-q", "origin", "for-x:for-x", author="팀원")
    return seen, git(m, "rev-parse", "HEAD")


@pytest.mark.parametrize("case,reason", [("moved", "옮겼다"), ("caught_up", "따라잡았다"),
                                         ("merged", "합쳐졌다"),
                                         ("dev_merged_in", "develop 을 이 브랜치로 머지했다")])
def test_split_reasons_four(case, reason, pair):
    seen, tip = _case(pair, case)
    _fetch(pair)
    s = codeseen.split(_spec(), seen, tip, "develop")
    assert s.only == [] and s.reason.endswith(reason), (case, s)
    assert s.forced is (case == "moved")


def test_reason_without_first_parent_hit_says_merged(pair, monkeypatch):
    """첫 부모 줄을 `FIRST_PARENT_MAX` 안에서 못 찾으면 「합쳐졌다」다."""
    seen, tip = _case(pair, "caught_up")
    _fetch(pair)
    monkeypatch.setattr(codeseen, "FIRST_PARENT_MAX", 0)
    assert codeseen.split(_spec(), seen, tip, "develop").reason.endswith("합쳐졌다")


def test_merge_commits_never_count_as_own(pair):
    seen, tip = _case(pair, "dev_merged_in")
    _fetch(pair)
    s = codeseen.split(_spec(), seen, tip, "develop")
    assert s.commits == [] and s.only == [] and s.dev == ["d.txt"] and s.total == 2
    c = codeseen.compute_counts(_spec(), seen, tip)
    assert c.k == "dev" and codeseen.counts_text(c) == "본 뒤 develop 커밋만 들어옴(2개)"


def test_counts_sum_equals_two_lists_and_commit_total(pair):
    x1 = helpers.mate_push(pair, "for-x", {"a.txt": "a\n"}, "하나")
    helpers.mate_push(pair, "for-x", {"b.txt": "b\n", "dir/c.txt": "c\n"}, "둘")
    _dev_push(pair, {"d.txt": "d\n"}, "develop")
    m = pair.mate
    git(m, "checkout", "-q", "for-x", author="팀원")
    git(m, "merge", "-q", "--no-ff", "-m", "develop 들이기", "origin/develop", author="팀원")
    git(m, "push", "-q", "origin", "for-x:for-x", author="팀원")
    tip = git(m, "rev-parse", "HEAD")
    _fetch(pair)
    s = codeseen.split(_spec(), x1, tip, "develop")
    assert sorted(s.only) == ["b.txt", "dir/c.txt"] and s.dev == ["d.txt"]
    assert s.total == int(git(pair.mine, "rev-list", "--count", f"{x1}..{tip}")) == 3
    c = codeseen.compute_counts(_spec(), x1, tip)
    assert c.files == len(s.only) + len(s.dev) == 3 and c.own_files == 2 and c.commits == 3 and c.k == "new"
    assert codeseen.counts_text(c) == "본 뒤 3커밋 · 3파일(이 브랜치 2)"
    same = codeseen.compute_counts(_spec(), tip, tip)
    assert (same.k, codeseen.counts_text(same)) == ("none", "본 뒤 새 커밋 없음")


def test_split_caps_lists_at_files_max_and_keeps_totals(pair, monkeypatch):
    x0 = helpers.mate_push(pair, "for-x", {"a.txt": "a\n"}, "하나")
    tip = helpers.mate_push(pair, "for-x", {f"f{i}.txt": "x\n" for i in range(5)}, "다섯")
    _fetch(pair)
    monkeypatch.setattr(remotebranch, "FILES_MAX", 3)
    s = codeseen.split(_spec(), x0, tip, "develop")
    assert len(s.only) == 3 and s.only_total == 5


# ── 셈 캐시 ──────────────────────────────────────────────────────────────────

def test_counts_cache_lru_500(pair, monkeypatch):
    assert remotebranch.COUNTS_MAX == 500
    monkeypatch.setattr(remotebranch, "COUNTS_MAX", 3)
    shas = [helpers.mate_push(pair, "for-x", {f"{i}.txt": "x\n"}, f"{i}") for i in range(5)]
    _fetch(pair)
    spec = _spec()
    calls = []
    real = codeseen.split
    monkeypatch.setattr(codeseen, "split", lambda *a: calls.append(a) or real(*a))
    pairs = [(shas[0], shas[i]) for i in range(1, 5)]
    for frm, to in pairs[:3]:
        codeseen.compute_counts(spec, frm, to)
    assert codeseen.cached_counts(spec, *pairs[0]) is not None             # 앞당긴다 — 이제 [1] 이 가장 오래
    codeseen.compute_counts(spec, *pairs[3])
    assert codeseen.cached_counts(spec, *pairs[1]) is None
    assert all(codeseen.cached_counts(spec, *p) is not None for p in (pairs[0], pairs[2], pairs[3]))
    n = len(calls)
    codeseen.compute_counts(spec, *pairs[0])                               # 캐시에 있으면 git 0회
    assert len(calls) == n == 4


def _seen_pair(pair, conn, branch):
    """팀원 브랜치 하나를 세우고 본 기록을 남긴 뒤 한 커밋 더 올린다."""
    s = helpers.mate_push(pair, branch, {f"{branch}-a.txt": "a\n"}, "하나")
    helpers.mate_push(pair, branch, {f"{branch}-b.txt": "b\n"}, "둘")
    codeseen.record(conn, "edge", f"origin/{branch}", s)
    return s


def test_seen_counts_json_omits_slow_branch(pair, conn, monkeypatch):
    fast = _seen_pair(pair, conn, "fast")
    _seen_pair(pair, conn, "slow")
    _seen_pair(pair, conn, "later")
    helpers.mate_push(pair, "unseen", {"u.txt": "u\n"}, "안 봄")
    _fetch(pair)
    codeseen.compute_counts(_spec(), fast, _rev(pair, "origin/fast"))       # 캐시에 있는 줄은 예산과 무관하게 실린다
    monkeypatch.setattr(codeseen, "COUNTS_BUDGET_SEC", 0.3)
    real = codeseen.compute_counts
    counted = []

    def slow(spec, frm, to):
        counted.append(to)
        if to == _rev(pair, "origin/slow"):
            time.sleep(0.4)
        return real(spec, frm, to)
    monkeypatch.setattr(codeseen, "compute_counts", slow)
    q = {"repo": ["edge"], "b": ["origin/fast", "origin/slow", "origin/later", "origin/unseen", "origin/nope",
                                 "develop"]}
    code, obj = codeseen.counts_json(q)
    assert code == 200 and set(obj) == {"origin/fast"}                     # 예산을 넘긴 것은 빼고 낸다
    assert counted == [_rev(pair, "origin/slow")]                          # 넘긴 뒤 남은 것은 세지 않는다
    assert obj["origin/fast"] == {"html": '<span class="seenc">본 뒤 1커밋 · 1파일</span>', "k": "new",
                                  "commits": 1, "files": 1, "own_files": 1}
    code, obj = codeseen.counts_json(q)                                    # 쪽이 2초 뒤 빠진 것만 다시 묻는다
    assert {"origin/fast", "origin/slow"} <= set(obj) and "origin/unseen" not in obj
    assert codeseen.counts_json({"repo": ["nope"], "b": ["origin/fast"]})[0] == 404


def test_seen_counts_route_json_and_team_mode_404(pair, conn, monkeypatch, tmp_path):
    _seen_pair(pair, conn, "fast")
    _fetch(pair)
    with LiveConsole() as c:
        code, h, body = c.request("GET", "/code/seen-counts?repo=edge&b=origin/fast")
        assert code == 200 and h["content-type"].startswith("application/json")
        assert h.get("cache-control") == "no-store"
        assert json.loads(body)["origin/fast"]["k"] == "new"
        assert c.request("GET", "/code/seen-counts?repo=nope&b=origin/fast")[0] == 404
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: "t")
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    uid = people.add(conn, "mia", role="admin")
    cookie, _csrf = auth.login_start(conn, uid, ip="127.0.0.1", ua="t")
    try:
        with LiveConsole() as c:
            code, _h, _b = c.request("GET", "/code/seen-counts?repo=edge&b=origin/fast",
                                     {"Cookie": f"{auth.COOKIE}={cookie}"})
            assert code == 404
    finally:
        auth.clear()


def test_db_writes_nothing_to_repo_refs(pair, conn):
    s = helpers.mate_push(pair, "for-x", {"a.txt": "a\n"}, "하나")
    t = helpers.mate_push(pair, "for-x", {"b.txt": "b\n"}, "둘")
    _fetch(pair)
    before = git(pair.mine, "for-each-ref")
    spec = _spec()
    codeseen.record(conn, "edge", B, s)
    row = codeseen.record(conn, "edge", B, t)
    codeseen.undo(conn, "edge", B, row, t)
    codeseen.mark(conn, "edge", B, t)
    codeseen.resolve_range(spec, B, t, {}, codeseen.history(conn, "edge", B))
    codeseen.split(spec, s, t, "develop")
    codeseen.compute_counts(spec, s, t)
    codeseen.counts_json({"repo": ["edge"], "b": [B]})
    assert git(pair.mine, "for-each-ref") == before
    assert not os.path.exists(os.path.join(pair.mine, ".git", "refs", "seen"))


def test_record_ancestor_check_runs_outside_the_write_transaction(pair, conn, monkeypatch):
    """머지 전 재리뷰 — 조상 판정 git(`merge-base --is-ancestor`, 최대 60초)이 `BEGIN IMMEDIATE` 안에서 돌면 그동안
    트래커 쓰기 잠금을 쥔다. git 은 거래 밖에서 돌고, 결과(조상이면 안 적음·아니면 적음)는 그대로다."""
    path = _spec()["path"]
    x1 = helpers.mate_push(pair, "for-x", {"a.txt": "a\n"}, "하나")
    x2 = helpers.mate_push(pair, "for-x", {"b.txt": "b\n"}, "둘")
    _fetch(pair)
    real = codeseen.gitlog._run
    seen = []

    def spy(p, *args, **kw):
        if args[:2] == ("merge-base", "--is-ancestor"):
            seen.append(conn.in_transaction)
        return real(p, *args, **kw)
    monkeypatch.setattr(codeseen.gitlog, "_run", spy)
    codeseen.record(conn, "edge", B, x1, path=path)
    r2 = codeseen.record(conn, "edge", B, x2, path=path)                  # 자손 — 적는다
    assert codeseen.record(conn, "edge", B, x1, path=path) == r2          # 조상 — 안 적는다
    assert [h.sha for h in codeseen.history(conn, "edge", B)] == [x1, x2]
    assert seen and not any(seen), seen


def test_record_rechecks_last_row_when_it_moved_during_the_git_call(pair, conn, monkeypatch):
    """거래 밖 판정 사이에 다른 탭이 맨 끝 줄을 바꾸면 바뀐 맨 끝으로 다시 판정한다 — 지워진 옛 맨 끝 기준의
    「조상」 으로 안 적고 끝내지 않는다."""
    path = _spec()["path"]
    x1 = helpers.mate_push(pair, "for-x", {"a.txt": "a\n"}, "하나")
    x2 = helpers.mate_push(pair, "for-x", {"b.txt": "b\n"}, "둘")
    _fetch(pair)
    codeseen.record(conn, "edge", B, x2, path=path)
    real = codeseen.gitlog._run
    once = {}

    def spy(p, *args, **kw):
        if args[:2] == ("merge-base", "--is-ancestor") and not once:
            once["y"] = 1                                                 # 그사이 다른 탭이 되돌리기를 눌렀다
            last = codeseen.history(conn, "edge", B)[-1]
            assert codeseen.undo(conn, "edge", B, last.id, x2) is True
        return real(p, *args, **kw)
    monkeypatch.setattr(codeseen.gitlog, "_run", spy)
    r = codeseen.record(conn, "edge", B, x1, path=path)                   # 맨 끝이 비었다 — 적는다
    assert r is not None and [h.sha for h in codeseen.history(conn, "edge", B)] == [x1]
