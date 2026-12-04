"""커밋 기록(이슈 #139) — 스키마·파서·수집점 2개·화면 절.

그물의 축:
① 파서가 한 벌인가(워커·CLI 가 같은 형식·같은 파서를 지나는가)
② 멱등한가(같은 커밋을 두 경로가 각각 박아도 목록이 두 줄이 되지 않는가)
③ **머지 전에** 걷는가(머지 뒤에 걷으면 `base..branch` 가 비어 0건이 된다 —
   이 판의 유일한 순서 함정이라 실제 머지로 잰다)
④ 조용한 실패가 없는가(못 걷음·상한 초과·파싱 0건이 200 으로 안 넘어가는가)
"""
import http.server
import importlib.util
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import commits
import console
import config
import merge_worker
import tracker
from commits import SEP


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                       text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """develop + feature(커밋 2건) 임시 저장소 — test_merge_worker 와 같은 꼴."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "checkout", "-b", "feature")
    (r / "b.txt").write_text("feature\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "첫 작업")
    (r / "c.txt").write_text("more\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "둘째 작업")
    _sh(r, "checkout", "develop")
    # 워커는 행의 `repo` 키로 `config.MERGE_REPOS` 에서 경로를 얻는다
    # (이슈 #170 전엔 `merge_worker.REPO` 상수였다).
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(r))
    return r


def _line(sha, at="2026-08-21T10:00:00+09:00", subject="제목"):
    return SEP.join([sha, at, subject])


# ── 파서(순수) ──────────────────────────────────────────────────────────

def test_parse_log_reads_three_fields():
    rows = commits.parse_log(_line("abc1234", subject="첫 작업") + "\n"
                             + _line("def5678", subject="둘째"))
    assert [r["sha"] for r in rows] == ["abc1234", "def5678"]
    assert rows[0]["subject"] == "첫 작업"
    assert rows[0]["at"] == "2026-08-21T10:00:00+09:00"


def test_parse_log_survives_crlf_and_blank_lines():
    text = "\r\n" + _line("aaa1111") + "\r\n\r\n" + _line("bbb2222") + "\r\n"
    assert len(commits.parse_log(text)) == 2


def test_parse_log_skips_malformed_line_but_keeps_rest():
    """한 줄이 이상하다고 나머지를 버리면 같은 범위를 다시 보내도 계속 0건이다."""
    text = "\n".join(["쓰레기 한 줄", _line("aaa1111"), "", _line("bbb2222")])
    assert [r["sha"] for r in commits.parse_log(text)] == \
        ["aaa1111", "bbb2222"]


def test_parse_log_keeps_separator_inside_subject():
    rows = commits.parse_log(SEP.join(["aaa1111", "2026-08-21T10:00:00+09:00",
                                       "앞" + SEP + "뒤"]))
    assert rows[0]["subject"] == "앞" + SEP + "뒤", "제목 뒤가 잘리면 안 된다"


def test_parse_log_empty_is_empty():
    assert commits.parse_log("") == []
    assert commits.parse_log(None) == []


def test_log_argv_pins_format_and_disables_color():
    argv = commits.log_argv(["develop..feature"])
    assert argv[0] == "log"
    assert "--no-color" in argv, "color.ui=always 면 sha 에 ANSI 가 섞인다"
    assert f"--format={commits.LOG_FORMAT}" in argv
    assert argv[-1] == "develop..feature"


# ── 저장(멱등·게이트) ───────────────────────────────────────────────────

def test_commit_add_and_idempotent(conn):
    iid = tracker.create(conn, "이슈", size="M")
    assert tracker.commit_add(conn, iid, "abc1234", subject="첫") is not None
    assert tracker.commit_add(conn, iid, "abc1234", subject="첫") is None, \
        "같은 (이슈, sha) 재등록은 오류가 아니라 무시다"
    assert len(tracker.commits_for(conn, iid)) == 1


def test_commit_add_folds_case(conn):
    iid = tracker.create(conn, "이슈", size="M")
    tracker.commit_add(conn, iid, "ABC1234")
    assert tracker.commits_for(conn, iid)[0]["sha"] == "abc1234"
    assert tracker.commit_add(conn, iid, "abc1234") is None, \
        "대문자로 붙여 넣어도 같은 커밋이다"


@pytest.mark.parametrize("bad", ["", "abc", "zzzzzzz", "abc 1234",
                                 "abc1234!", "g" * 8,
                                 # 경계 두 개 — 하한 바로 아래(6)와 상한 바로
                                 # 위(65). 이 둘이 없으면 `{7,64}` 를
                                 # `{6,64}` 로 바꿔도 스위트가 초록이다
                                 # (2026-08-21 실측: 변이 스크립트가 중간에
                                 # 죽어 남긴 변이가 그대로 통과했다).
                                 "a" * 6, "a" * 65])
def test_commit_add_rejects_non_sha(conn, bad):
    """정본(git)으로 되짚을 수 없는 행을 만들지 않는다."""
    iid = tracker.create(conn, "이슈", size="M")
    assert tracker.commit_add(conn, iid, bad) is None
    assert tracker.commits_for(conn, iid) == []


@pytest.mark.parametrize("ok_sha", ["a" * 7, "a" * 40, "a" * 64,
                                    "0123456789abcdef"])
def test_commit_add_accepts_sha_length_bounds(conn, ok_sha):
    """하한 7(짧은 sha)·상한 64(sha256 저장소) — 경계를 그물이 안 잡으면
    `{7,64}` 를 `{6,64}` 로 바꿔도 초록이다(독립 리뷰 Minor 실측)."""
    iid = tracker.create(conn, "이슈", size="M")
    assert tracker.commit_add(conn, iid, ok_sha) is not None


def test_commit_add_many_accepts_exactly_cap(conn):
    """상한 **정확히** 그 수는 통과한다 — `>` 를 `>=` 로 바꾸면 빨개진다."""
    iid = tracker.create(conn, "이슈", size="M")
    many = [{"sha": f"{i:07x}"} for i in range(tracker.COMMIT_MAX)]
    assert tracker.commit_add_many(conn, iid, many) == \
        (tracker.COMMIT_MAX, 0, 0)


def test_separator_is_pinned_to_unit_separator():
    """`SEP` 을 테스트가 import 로 따라가면 어떤 값으로 바꿔도 초록이다 —
    설계 근거(사람이 타이핑할 수 없는 글자)를 그물이 직접 고정한다."""
    assert commits.SEP == "\x1f"
    assert commits.LOG_FORMAT == "%H\x1f%aI\x1f%s"


def test_commit_add_rejects_unknown_issue(conn):
    assert tracker.commit_add(conn, 999999, "abc1234") is None


def test_same_sha_can_belong_to_two_issues(conn):
    """한 커밋이 두 이슈를 고칠 수 있다 — 유니크는 (issue_id, sha) 쌍이다."""
    a, b = tracker.create(conn, "A", size="M"), tracker.create(conn, "B", size="M")
    assert tracker.commit_add(conn, a, "abc1234") is not None
    assert tracker.commit_add(conn, b, "abc1234") is not None


def test_commit_add_many_partial(conn):
    iid = tracker.create(conn, "이슈", size="M")
    assert tracker.commit_add_many(conn, iid, [
        {"sha": "aaa1111"}, {"sha": "쓰레기"}, {"sha": "aaa1111"},
        {"sha": "bbb2222"}]) == (2, 2, 0)


def test_commit_add_many_rejects_over_cap(conn):
    """조용한 절단은 '전부 박았다'로 읽힌다 — 자르지 말고 거절한다."""
    iid = tracker.create(conn, "이슈", size="M")
    many = [{"sha": f"{i:07x}"} for i in range(tracker.COMMIT_MAX + 1)]
    assert tracker.commit_add_many(conn, iid, many) is None
    assert tracker.commits_for(conn, iid) == [], "거절이면 한 건도 안 남는다"


def test_commits_for_ties_keep_batch_order(conn):
    """같은 초에 찍힌 커밋들(스크립트가 만드는 커밋의 기본값) — 한 배치는
    `git log` 순서(최신이 위) 그대로 들어가므로 먼저 들어간 행이 더 최신이다.
    id 를 내림차순으로 두면 그 배치만 거꾸로 뒤집힌다."""
    iid = tracker.create(conn, "이슈", size="M")
    same = "2026-08-21T10:00:00+09:00"
    tracker.commit_add_many(conn, iid, [
        {"sha": "bbb2222", "at": same, "subject": "둘째"},
        {"sha": "aaa1111", "at": same, "subject": "첫"}])
    assert [r["subject"] for r in tracker.commits_for(conn, iid)] == \
        ["둘째", "첫"]


def test_commits_for_orders_newest_first_and_undated_last(conn):
    iid = tracker.create(conn, "이슈", size="M")
    tracker.commit_add(conn, iid, "aaa1111", at="2026-08-01T10:00:00+09:00")
    tracker.commit_add(conn, iid, "bbb2222", at="2026-08-20T10:00:00+09:00")
    tracker.commit_add(conn, iid, "ccc3333", at="")
    assert [r["sha"] for r in tracker.commits_for(conn, iid)] == \
        ["bbb2222", "aaa1111", "ccc3333"]


# ── 수집점 ①: 머지 워커 ─────────────────────────────────────────────────

def test_branch_commits_reads_range(repo):
    rows, err = merge_worker.branch_commits(str(repo), "develop", "feature")
    assert err is None
    assert [r["subject"] for r in rows] == ["둘째 작업", "첫 작업"]


def test_branch_commits_reports_failure_not_empty(repo):
    """실패와 '0건'은 뜻이 다르다 — 사유가 있어야 로그가 갈라 말한다."""
    rows, err = merge_worker.branch_commits(str(repo), "develop",
                                            "no-such-branch")
    assert rows == [] and err and "실패" in err


def test_process_records_branch_commits(conn, repo, monkeypatch):
    """**순서 함정**: 머지 뒤에 걷으면 `develop..feature` 가 비어 0건이다.
    실제 머지를 돌려 그 순서를 잰다."""
    monkeypatch.setattr(merge_worker, "run_gate", lambda spec, b, base, _rid=None, _msg=None: (True, "초록"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, _v = merge_worker.process(rid)
    assert ok, summary
    rows = tracker.commits_for(conn, iid)
    assert [r["subject"] for r in rows] == ["둘째 작업", "첫 작업"]
    assert {r["source"] for r in rows} == {"merge"}
    assert {r["branch"] for r in rows} == {"feature"}
    assert any("[커밋 기록] 2건" in e["text"] for e in tracker.logs(conn, iid))


def test_process_logs_when_collection_fails(conn, repo, monkeypatch):
    """못 걷은 것을 조용히 넘기면 '커밋이 없는 머지'로 읽힌다."""
    monkeypatch.setattr(merge_worker, "run_gate", lambda spec, b, base, _rid=None, _msg=None: (True, "초록"))
    monkeypatch.setattr(merge_worker, "branch_commits",
                        lambda path, base, br: ([], "git log 실패(rc=128)"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    assert merge_worker.process(rid)[0]
    assert any("못 걷었다" in e["text"] for e in tracker.logs(conn, iid))


def test_process_logs_when_over_cap(conn, repo, monkeypatch):
    monkeypatch.setattr(merge_worker, "run_gate", lambda spec, b, base, _rid=None, _msg=None: (True, "초록"))
    many = [{"sha": f"{i:07x}"} for i in range(tracker.COMMIT_MAX + 1)]
    monkeypatch.setattr(merge_worker, "branch_commits",
                        lambda path, base, br: (many, None))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    assert merge_worker.process(rid)[0]
    assert any("상한" in e["text"] for e in tracker.logs(conn, iid))
    assert tracker.commits_for(conn, iid) == []


def test_failed_merge_records_nothing(conn, repo, monkeypatch):
    """이 표의 불변식은 "커밋이 박혀 있다 = 그 브랜치가 실제로 들어갔다" 다.
    충돌로 버려진 브랜치의 커밋이 남으면 나중에 사람이 '들어갔다'로 읽는다 —
    되돌릴 수 없는 오독이다."""
    monkeypatch.setattr(merge_worker, "run_gate", lambda spec, b, base, _rid=None, _msg=None: (True, "초록"))
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda *a, **kw: None)
    # develop 과 feature 가 같은 파일을 서로 다르게 고쳐 충돌을 만든다.
    _sh(repo, "checkout", "feature")
    (repo / "conflict.txt").write_text("feature\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "충돌 유발")
    _sh(repo, "checkout", "develop")
    (repo / "conflict.txt").write_text("develop\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "반대편")
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, _summary, verdict = merge_worker.process(rid)
    assert not ok and verdict == "conflict"
    assert tracker.commits_for(conn, iid) == []


def test_record_commits_never_breaks_a_landed_merge(conn, repo, monkeypatch):
    """`_record_commits` 가 예상 못 한 예외를 흘리면 `drain` 의 크래시 갈래가
    받아 **이미 성사된 머지**를 failed 로 뒤집는다 — 이슈엔 완료와 실패가
    나란히 박히고 워크트리 백업까지 건너뛴다(독립 리뷰 I1 재현)."""
    monkeypatch.setattr(merge_worker, "run_gate", lambda spec, b, base, _rid=None, _msg=None: (True, "초록"))

    def _boom(*a, **kw):
        raise AttributeError("boom")

    monkeypatch.setattr(tracker, "commit_add_many", _boom)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert ok and verdict == "ok", summary
    assert tracker.merge_req(conn, rid)["state"] == "merged"


# ── 수집점 ②: CLI 평문 API ──────────────────────────────────────────────

def test_handle_api_records_and_is_idempotent(conn):
    iid = tracker.create(conn, "이슈", size="M")
    body = _line("aaa1111", subject="첫") + "\n" + _line("bbb2222")
    code, text = commits.handle_api(iid, body, branch="i139")
    assert code == 200 and "2건" in text
    code2, text2 = commits.handle_api(iid, body, branch="i139")
    assert code2 == 200 and "0건" in text2 and "건너뜀" in text2
    assert len(tracker.commits_for(conn, iid)) == 2


def test_handle_api_rejects_unparsable_body(conn):
    iid = tracker.create(conn, "이슈", size="M")
    code, text = commits.handle_api(iid, "그냥 아무 글")
    assert code == 400 and "못 읽었다" in text


def test_handle_api_folds_unknown_source(conn):
    """토큰 보유자가 `?source=merge` 로 출처를 위조하면 카드가 '머지 큐'로
    표시한다 — 사람이 '큐가 실제로 밀었다'로 읽는 값이라 접는다."""
    iid = tracker.create(conn, "이슈", size="M")
    commits.handle_api(iid, _line("aaa1111"), source="merge아님")
    assert tracker.commits_for(conn, iid)[0]["source"] == "cli"


def test_handle_api_rejects_unknown_issue():
    code, _t = commits.handle_api(999999, _line("aaa1111"))
    assert code == 404


def test_handle_api_rejects_over_cap(conn):
    iid = tracker.create(conn, "이슈", size="M")
    body = "\n".join(_line(f"{i:07x}") for i in range(tracker.COMMIT_MAX + 1))
    code, text = commits.handle_api(iid, body)
    assert code == 400 and "상한" in text


# ── 라우팅 ─────────────────────────────────────────────────────────────

def test_route_allowlist_and_call_detection():
    assert console.parse_issue_path("/issues/7/commits") == (7, "commits")
    assert console.is_commit_call("/issues/7/commits")
    assert not console.is_commit_call("/issues/7/log")
    assert console.parse_issue_path("/issues/7/commits/extra") == (None, "")


def test_post_cap_never_fires_before_count_cap():
    """전송 상한이 먼저 걸리면 사유가 '본문이 크다'로 뭉개져, 진짜 계약(건수
    상한)도 얼마나 좁혀야 하는지도 안 알려 준다. 한글 제목 최악치로 잰다."""
    line = SEP.join(["a" * 40, "2026-08-21T10:00:00+09:00", "가" * 100])
    body = "\n".join([line] * tracker.COMMIT_MAX)
    assert len(body.encode("utf-8")) <= \
        console.post_max_bytes("/issues/7/commits")


def test_handle_api_survives_log_write_failure(conn, monkeypatch):
    """커밋은 박혔는데 로그 한 줄이 실패했다고 500 을 내면 사실과 다른 보고다."""
    iid = tracker.create(conn, "이슈", size="M")

    def _boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(tracker, "add_log", _boom)
    code, text = commits.handle_api(iid, _line("aaa1111"))
    assert code == 200 and "1건" in text
    assert len(tracker.commits_for(conn, iid)) == 1


# ── 화면 ───────────────────────────────────────────────────────────────

def test_render_card_empty_draws_nothing():
    assert commits.render_card([]) == ""


def test_render_card_shows_short_sha_and_escapes_subject():
    html = commits.render_card([{"sha": "abcdef1234567890",
                                    "subject": "<script>x</script>",
                                    "at": "2026-08-21T10:00:00+09:00",
                                    "branch": "i139", "source": "merge"}])
    assert "abcdef12" in html and "abcdef1234567890" in html, \
        "짧은 sha 를 보이고 전체는 title 로 남긴다"
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "머지 큐" in html


def test_detail_page_renders_commit_section(conn):
    import issues
    iid = tracker.create(conn, "이슈", size="M")
    tracker.commit_add(conn, iid, "abcdef1", subject="커밋 제목", source="cli")
    code, html = issues.render_issue_detail("tok", iid, agents={})
    assert code == 200
    assert "커밋 제목" in html and "abcdef1" in html


def test_backfill_touches_only_that_sha(conn):
    """한 이슈에 두 저장소의 커밋이 섞이는 것이 이 조합의 기본이다 — sha
    조건이 빠지면 CLI 한 번에 그 이슈의 빈 칸 전부가 남의 저장소로 물든다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.commit_add(conn, iid, "aaa1111")          # EdgeSquare 쪽(빈 칸)
    tracker.commit_add(conn, iid, "bbb2222")          # claude-home 쪽(빈 칸)
    tracker.commit_add(conn, iid, "bbb2222", gh_repo="user/claude-home")
    got = {r["sha"]: r["gh_repo"] for r in tracker.commits_for(conn, iid)}
    assert got == {"aaa1111": "", "bbb2222": "user/claude-home"}


def test_handle_api_reports_backfill(conn):
    """보강 성공과 무동작이 같은 문장이면, "한 번 더 돌려라" 라는 CLI 안내가
    검증 불가능한 지시가 된다."""
    iid = tracker.create(conn, "이슈", size="M")
    commits.handle_api(iid, _line("aaa1111"))
    code, text = commits.handle_api(
        iid, _line("aaa1111"), gh_repo="https://github.com/a/b.git")
    assert code == 200 and "보강" in text and "1건" in text
    assert tracker.commits_for(conn, iid)[0]["gh_repo"] == "a/b"
    # 채울 게 없으면 보강을 말하지 않는다.
    code2, text2 = commits.handle_api(
        iid, _line("aaa1111"), gh_repo="https://github.com/a/b.git")
    assert "보강" not in text2


def test_commit_add_rejects_malformed_slug(conn):
    """저장 게이트가 한 곳이라는 계약을 이 컬럼도 지킨다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.commit_add(conn, iid, "aaa1111", gh_repo="javascript:alert(1)")
    assert tracker.commits_for(conn, iid)[0]["gh_repo"] == ""


def test_card_tail_matches_whether_links_exist():
    """탭 문구는 세 갈래(관제소 뷰 있음 / GitHub 만 있음 / 링크 없음)로
    갈린다. `gh_repo` 가 `GH_TO_KEY` 밖(예: "a/b")이면 GitHub 링크는 있어도
    관제소 뷰는 없다 — 그때 "관제소 커밋 뷰로 간다" 고 말하면 화면이 자기를
    반박한다(독립 리뷰 Minor)."""
    row = {"sha": "abcdef1234567890", "subject": "제목", "at": "",
           "branch": "b", "source": "cli"}
    with_view = commits.render_card([dict(row, gh_repo="inswave/EdgeSquare")])
    gh_only = commits.render_card([dict(row, gh_repo="a/b")])
    without = commits.render_card([dict(row, gh_repo="")])
    assert "누르면 관제소 커밋 뷰" in with_view
    assert "누르면 관제소 커밋 뷰" not in gh_only
    assert "GitHub 커밋으로 간다" in gh_only
    assert "누르면 관제소 커밋 뷰" not in without
    assert "링크가 없다" in without


def test_card_branch_links_to_code_view():
    """브랜치는 `/code/<repo>/<브랜치>` 링크다(이슈 #690).

    그전엔 평문이라 이슈를 열어도 **그 브랜치의 코드로 가는 길이 이 화면에
    없었다**(sha 링크는 커밋 하나만 보여 준다). 저장소를 알고 `REV_RE` 를
    통과할 때만 건다 — 밖이면 뷰가 404 를 내는 죽은 링크다."""
    row = {"sha": "abcdef1234567890", "subject": "제목", "at": "", "source": "cli"}

    known = commits.render_card([dict(row, branch="i690-x",
                                      gh_repo="inswave/EdgeSquare")])
    assert 'href="/code/edge/i690-x"' in known

    # 저장소를 모르면(`GH_TO_KEY` 밖) 평문으로 남는다
    unknown = commits.render_card([dict(row, branch="i690-x", gh_repo="a/b")])
    assert "/code/" not in unknown and "i690-x" in unknown

    # ref 규약(`gitlog.REV_RE`) 밖은 평문 — 뷰가 안 받는 문자다
    bad = commits.render_card([dict(row, branch="plus+x",
                                    gh_repo="inswave/EdgeSquare")])
    assert "/code/" not in bad and "plus+x" in bad

    # 슬래시 인코딩은 `codeview.url` 규약을 그대로 탄다
    slashed = commits.render_card([dict(row, branch="feat/x",
                                        gh_repo="inswave/EdgeSquare")])
    assert 'href="/code/edge/feat%2Fx"' in slashed


# ── 라이브 라우팅(do_POST 실제 통과) ────────────────────────────────────
#
# 핸들러 단위 테스트는 `parse_issue_path`·`is_commit_call` 순수 함수까지만
# 닿는다 — 토큰 검사·짧은 읽기·413 갈래는 do_POST 안에 있어 **삭제해도
# 초록**이었다(2026-08-21 독립 리뷰 I2·I3 변이 실측). 브리프 업로드가
# 똑같은 지적을 받고 얻은 raw 소켓 그물을 그대로 복제한다.

@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    srv = console.ThreadingHTTPServer(("127.0.0.1", 0), console.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _post_commits(base, iid, body, token=None):
    headers = {"Content-Type": "text/plain; charset=utf-8"}
    if token:
        headers["X-Watchdog-Token"] = token
    req = urllib.request.Request(f"{base}/issues/{iid}/commits?source=cli",
                                 data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def test_live_no_token_403_and_nothing_recorded(live, conn):
    """무토큰이면 누구나 임의 이슈에 커밋 행을 밀어 넣는다 — append-only 라
    지울 길도 없다."""
    iid = tracker.create(conn, "이슈", size="M")
    code, text = _post_commits(live, iid, _line("aaa1111").encode())
    assert code == 403 and "<html" not in text.lower()
    assert tracker.commits_for(conn, iid) == []


def test_live_roundtrip_records(live, conn):
    iid = tracker.create(conn, "이슈", size="M")
    body = (_line("aaa1111", subject="첫") + "\n"
            + _line("bbb2222", subject="둘")).encode()
    code, text = _post_commits(live, iid, body, token="tok")
    assert code == 200 and "2건" in text
    assert len(tracker.commits_for(conn, iid)) == 2


def test_live_short_read_400_and_nothing_recorded(live, conn):
    """끊긴 본문이 '등록됨'으로 받아들여지면 목록이 조용히 반만 찬다."""
    iid = tracker.create(conn, "이슈", size="M")
    host, port = live.replace("http://", "").split(":")
    s = socket.create_connection((host, int(port)), timeout=5)
    body = _line("aaa1111").encode()
    s.sendall(f"POST /issues/{iid}/commits HTTP/1.1\r\n".encode()
              + b"Host: x\r\nX-Watchdog-Token: tok\r\n"
              + b"Content-Length: " + str(len(body) + 100).encode()
              + b"\r\n\r\n" + body)
    s.shutdown(socket.SHUT_WR)
    chunks = []
    while True:
        b = s.recv(65536)
        if not b:
            break
        chunks.append(b)
    resp = b"".join(chunks).decode("utf-8", "replace")
    s.close()
    assert " 400 " in resp.splitlines()[0]
    assert "저장되지 않았다" in resp
    assert tracker.commits_for(conn, iid) == []


def test_live_over_cap_413_is_plaintext(live, conn):
    """413 이 HTML 이면 CLI 가 찍는 앞 400자가 통째로 CSS 라 사유가 안 보인다
    (독립 리뷰 I5 실측: '64KB' 가 15632번째 글자였다)."""
    iid = tracker.create(conn, "이슈", size="M")
    over = console.post_max_bytes(f"/issues/{iid}/commits") + 1
    code, text = _post_commits(live, iid, b"x" * over, token="tok")
    assert code == 413
    assert "<!doctype" not in text.lower() and "<style" not in text.lower()
    assert "상한" in text[:400], "사유가 앞머리에서 읽혀야 한다"


# ── GitHub 링크(이슈 #139 후속) ─────────────────────────────────────────

@pytest.mark.parametrize("raw,slug", [
    ("https://github.com/inswave/EdgeSquare.git", "inswave/EdgeSquare"),
    ("https://github.com/inswave/EdgeSquare", "inswave/EdgeSquare"),
    ("https://github.com/a/b/", "a/b"),
    ("git@github.com:example-org/claude-home.git",
     "example-org/claude-home"),
    ("ssh://git@github.com/o/r", "o/r"),
    # URL 의 userinfo 다(메일이 아니다) — 개인 리터럴 그물의 메일 규칙이 메일로 읽어 두 조각으로 적는다.
    ("https://token" "@github.com/a/b.git", "a/b"),
    ("  https://github.com/a/b.git  ", "a/b"),
])
def test_gh_slug_reads_real_remote_shapes(raw, slug):
    assert commits.gh_slug(raw) == slug


@pytest.mark.parametrize("raw", [
    "", None, "https://gitlab.com/a/b.git", "https://github.example.com/a/b",
    "https://evil.com/github.com/a/b", "/srv/u/git/EdgeSquare",
    "javascript:alert(1)", "https://github.com/a", "https://github.com/a/b/c",
    "https://github.com/../../x", "https://github.com/a/..",
])
def test_gh_slug_is_fail_closed(raw):
    """모르면 링크를 안 건다 — 슬러그가 비면 카드는 종전대로 글자만 낸다."""
    assert commits.gh_slug(raw) == ""


def test_commit_url_rechecks_both_parts():
    assert commits.commit_url("inswave/EdgeSquare", "abcdef1234") == \
        "https://github.com/inswave/EdgeSquare/commit/abcdef1234"
    # 손으로 넣은 행·옛 행이 href 로 새지 않게 렌더가 다시 본다(이중 방어).
    assert commits.commit_url("javascript:alert(1)", "abcdef1234") == ""
    assert commits.commit_url("a/b", "not-a-sha") == ""
    assert commits.commit_url("", "abcdef1234") == ""


def test_card_links_sha_when_slug_known():
    html = commits.render_card([{"sha": "abcdef1234567890", "subject": "제목",
                                 "at": "", "branch": "b", "source": "merge",
                                 "gh_repo": "inswave/EdgeSquare"}])
    assert ('href="https://github.com/inswave/EdgeSquare/commit/'
            'abcdef1234567890"') in html
    assert 'rel="noopener"' in html
    assert ">abcdef12<" in html, "표시는 짧은 sha 그대로다"


def test_card_sha_trailing_newline_gets_no_view_link():
    """`SHA_RE.match` 는 `$` 가 끝의 개행 앞에서도 매칭돼 `"sha\\n"` 을 통과시킨다
    — `fullmatch` 로 막는다(독립 리뷰 Minor)."""
    html = commits.render_card([{"sha": "abcdef1234567890\n", "subject": "제목",
                                 "at": "", "branch": "b", "source": "cli",
                                 "gh_repo": "inswave/EdgeSquare"}])
    assert "/git/" not in html


def test_card_stays_text_only_without_slug():
    """origin 이 GitHub 이 아니거나 옛 행이면 링크가 없어야 한다 — 없는 곳으로
    보내는 링크는 없느니만 못하다는 원래 판단 그대로."""
    html = commits.render_card([{"sha": "abcdef1234567890", "subject": "제목",
                                 "at": "", "branch": "b", "source": "cli",
                                 "gh_repo": ""}])
    assert "href=" not in html
    assert "abcdef12" in html


def test_card_never_emits_unsafe_href():
    """DB 에 형식 밖 값이 들어와도 href 로 안 샌다."""
    html = commits.render_card([{"sha": "abcdef1234567890", "subject": "제목",
                                 "at": "", "branch": "b", "source": "cli",
                                 "gh_repo": "javascript:alert(1)"}])
    assert "href=" not in html and "javascript:" not in html


def test_handle_api_folds_remote_url_to_slug(conn):
    iid = tracker.create(conn, "이슈", size="M")
    commits.handle_api(iid, _line("aaa1111"),
                       gh_repo="git@github.com:inswave/EdgeSquare.git")
    assert tracker.commits_for(conn, iid)[0]["gh_repo"] == "inswave/EdgeSquare"


def test_handle_api_drops_non_github_remote(conn):
    iid = tracker.create(conn, "이슈", size="M")
    commits.handle_api(iid, _line("aaa1111"),
                       gh_repo="https://gitlab.com/a/b.git")
    assert tracker.commits_for(conn, iid)[0]["gh_repo"] == ""


def test_backfills_empty_slug_on_reregister(conn):
    """컬럼이 생기기 전에 박힌 행은 유니크에 걸려 영영 못 고친다 — 빈 칸일
    때만 채운다(append-only 의 뜻은 '빈 칸을 못 채운다'가 아니다)."""
    iid = tracker.create(conn, "이슈", size="M")
    assert tracker.commit_add(conn, iid, "aaa1111") is not None
    assert tracker.commits_for(conn, iid)[0]["gh_repo"] == ""
    assert tracker.commit_add(conn, iid, "aaa1111", gh_repo="a/b") is \
        tracker.FILLED, "새 행이 생긴 게 아니지만 아무 일도 안 한 것도 아니다"
    assert tracker.commits_for(conn, iid)[0]["gh_repo"] == "a/b"


def test_backfill_never_overwrites_known_slug(conn):
    iid = tracker.create(conn, "이슈", size="M")
    tracker.commit_add(conn, iid, "aaa1111", gh_repo="first/one")
    tracker.commit_add(conn, iid, "aaa1111", gh_repo="second/two")
    assert tracker.commits_for(conn, iid)[0]["gh_repo"] == "first/one"


def test_backfill_never_touches_other_fields(conn):
    iid = tracker.create(conn, "이슈", size="M")
    tracker.commit_add(conn, iid, "aaa1111", subject="원래 제목",
                       at="2026-08-01T10:00:00+09:00", branch="b1",
                       source="cli")
    before = tracker.commits_for(conn, iid)[0]
    tracker.commit_add(conn, iid, "aaa1111", subject="바뀐 제목",
                       at="2026-08-20T10:00:00+09:00", branch="b2",
                       source="merge", gh_repo="a/b")
    row = tracker.commits_for(conn, iid)[0]
    # **행 전체를 본다** — 몇 칸만 단언하면 UPDATE 가 `source`·`recorded` 를
    # 같이 건드리게 바꿔도 통과한다(2026-08-21 독립 리뷰 Minor 실측).
    assert {k: v for k, v in row.items() if k != "gh_repo"} == \
        {k: v for k, v in before.items() if k != "gh_repo"}
    assert row["gh_repo"] == "a/b"


def test_merge_worker_records_slug(conn, repo, monkeypatch):
    _sh(repo, "remote", "add", "origin",
        "https://github.com/t-org/t-repo.git")
    monkeypatch.setattr(merge_worker, "run_gate", lambda spec, b, base, _rid=None, _msg=None: (True, "초록"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    assert merge_worker.process(rid)[0]
    rows = tracker.commits_for(conn, iid)
    assert rows and {r["gh_repo"] for r in rows} == {"t-org/t-repo"}


def test_merge_worker_slug_empty_without_remote(conn, repo, monkeypatch):
    """원격이 없는 저장소에서도 머지는 되고, 링크만 안 걸린다."""
    monkeypatch.setattr(merge_worker, "run_gate", lambda spec, b, base, _rid=None, _msg=None: (True, "초록"))
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    assert merge_worker.process(rid)[0]
    assert {r["gh_repo"] for r in tracker.commits_for(conn, iid)} == {""}


# ── CLI(bin/issue-commit) ───────────────────────────────────────────────

CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "bin", "issue-commit")


def _cli_module():
    spec = importlib.util.spec_from_loader(
        "issue_commit_cli",
        importlib.machinery.SourceFileLoader("issue_commit_cli", CLI))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cli_parse_args_defaults_to_last_commit():
    mod = _cli_module()
    assert mod.parse_args(["139"]) == (139, ["-1", "HEAD"], ".", "")


def test_cli_parse_args_passes_rev_args_through():
    """`-3`·`--since=…` 처럼 플래그 모양인 리비전 인자를 우리가 해석하지 않는다."""
    mod = _cli_module()
    iid, revs, repo, branch = mod.parse_args(
        ["139", "-3", "main..x", "--repo", "/tmp/r", "--branch", "b"])
    assert (iid, revs, repo, branch) == (139, ["-3", "main..x"], "/tmp/r", "b")


def test_cli_parse_args_rejects_bad_input():
    mod = _cli_module()
    assert mod.parse_args([]) is None
    assert mod.parse_args(["abc"]) is None
    assert mod.parse_args(["139", "--repo"]) is None


def test_cli_posts_git_log_body(repo, tmp_path):
    """CLI 왕복 — 본문이 `git log` 출력 그대로이고 브랜치가 실려 가는가."""
    seen = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            seen["path"] = self.path
            seen["token"] = self.headers.get("X-Watchdog-Token")
            seen["body"] = self.rfile.read(n).decode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("커밋 2건 등록".encode("utf-8"))

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    # **운영값을 쓰지 않는다** — `inswave/EdgeSquare` 로 두면 CLI 가
    # `git config` 를 안 읽고 그 값을 하드코딩해도 통과한다(변이 실측).
    _sh(repo, "remote", "add", "origin",
        "https://github.com/t-org/t-repo.git")
    _sh(repo, "checkout", "feature")
    env = dict(os.environ, WATCHDOG_TOKEN="tok",
               WATCHDOG_OPS=f"http://127.0.0.1:{srv.server_port}")
    p = subprocess.run([sys.executable, CLI, "139", "develop..feature",
                        "--repo", str(repo)], env=env, capture_output=True,
                       text=True, timeout=30)
    srv.server_close()
    assert p.returncode == 0, p.stderr
    assert seen["token"] == "tok"
    assert "/issues/139/commits" in seen["path"]
    assert "branch=feature" in seen["path"] and "source=cli" in seen["path"]
    # **값까지 잰다** — `gh=` 만 보면 빈 값(`gh=`)도 통과해, CLI 가 원격을
    # 안 싣게 바꿔도 그물이 초록이었다(2026-08-21 변이 실측).
    sent = urllib.parse.parse_qs(seen["path"].split("?", 1)[1])
    assert commits.gh_slug((sent.get("gh") or [""])[0]) == "t-org/t-repo"
    rows = commits.parse_log(seen["body"])
    assert [r["subject"] for r in rows] == ["둘째 작업", "첫 작업"]


def test_cli_refuses_empty_range(repo):
    """빈 범위를 서버까지 보내면 400 사유가 '형식이 틀렸다'로 뭉개진다."""
    env = dict(os.environ, WATCHDOG_TOKEN="tok",
               WATCHDOG_OPS="http://127.0.0.1:1")
    p = subprocess.run([sys.executable, CLI, "139", "feature..develop",
                        "--repo", str(repo)], env=env, capture_output=True,
                       text=True, timeout=30)
    assert p.returncode != 0 and "0건" in p.stderr
