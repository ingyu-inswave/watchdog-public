"""이슈 관련 커밋 자동 수집(이슈 #477 2항) — `commits.discover` 계열.

`test_issue_commits.py` 가 **박는 쪽**(표·파서·수집점 2개)의 그물이라면,
여기는 **읽을 때마다 다시 세는 쪽**의 그물이다. 축은 넷:

① 접두 판정이 규칙 정본(`EdgeSquare .claude/commit-rule.md`)과 같은가 —
   세 형식은 잡고, `[#4771]`·`[ESQ-477]`·제목 가운데의 언급은 안 잡는가
② 미머지 판정이 저장소 base 기준인가, 그리고 그 브랜치 이름이 **살아 있는
   로컬 브랜치**인가(태그·원격 ref 가 아니라)
③ 합본이 중복을 접는가 — 특히 **짧은 sha 로 박힌 등록분**과 40자 발견분
④ 못 읽는 저장소에서 fail-open 인가(등록분은 그대로, 사유는 화면에 한 줄)
"""
import collections
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import cache
import commits
import config
import gitlog
import tracker


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                       text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _commit(repo, subject, n):
    (repo / f"f{n}.txt").write_text(subject + "\n", encoding="utf-8")
    _sh(repo, "add", "-A")
    _sh(repo, "commit", "-q", "-m", subject)
    return _sh(repo, "rev-parse", "HEAD")


# 실제 저장소 하나를 세운다 — 이 판의 판정(`[#N]` 접두·미머지)은 git 의 실제
# 동작에 붙어 있어서 문자열 스텁으로는 못 잰다(모형 프로세스 테스트는 그물이
# 아니라 그물 그림이다).
FORMS = [
    ("[#477] 첫 작업", True),
    ("[#476,#477] 두 이슈", True),
    ("[#477][Matrix] 2단 분류", True),
    ("[#4771] 다른 이슈다", False),
    ("[ESQ-477] 옛 Jira 키", False),
    ("평범한 제목", False),
]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """develop(머지분 6건) + i477-live(미머지 1건). `claude` 는 없는 경로
    그대로 둔다 — conftest 의 fail-closed 기본값이 곧 fail-open 갈래의 입력이다."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-q", "-b", "develop")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    shas = {}
    for i, (subj, _hit) in enumerate(FORMS):
        shas[subj] = _commit(r, subj, i)
    _sh(r, "checkout", "-q", "-b", "i477-live")
    shas["unmerged"] = _commit(r, "[#477] 안 머지된 워크트리 커밋", 90)
    _sh(r, "checkout", "-q", "develop")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(r))
    return r, shas


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


# ── ① 접두 판정(순수) ───────────────────────────────────────────────────

@pytest.mark.parametrize("subject,nums", [
    ("[#97] 제목", {97}),
    ("[#90,#92] 제목", {90, 92}),
    ("[#90,92] 제목", {90, 92}),
    ("[#97][Matrix] 제목", {97}),
    ("[#97] 머지: 브랜치 — 관제소 머지 큐", {97}),
])
def test_prefix_reads_the_three_documented_forms(subject, nums):
    assert commits.subject_issues(subject) == nums


def test_prefix_matches_the_whole_number():
    """`[#4771]` 은 4771 이다 — 477 로 읽으면 남의 이슈 커밋이 섞인다."""
    assert commits.subject_issues("[#4771] 제목") == {4771}
    assert 477 not in commits.subject_issues("[#4771] 제목")


@pytest.mark.parametrize("subject", [
    "[ESQ-477] 옛 Jira 키", "[ESQD-49] 샌드박스 키", "[N/A] 폐지된 토큰",
    "평범한 제목", "", None,
])
def test_prefix_ignores_everything_that_is_not_this_scheme(subject):
    assert commits.subject_issues(subject) == set()


def test_prefix_is_a_prefix_not_a_mention():
    """제목 **가운데**의 `[#477]` 은 근거가 아니다 — 규칙이 면제한 `Revert …`
    가 되살아나고, '언급'과 '근거'가 같은 값이 된다."""
    assert commits.subject_issues('Revert "[#477] 첫 작업"') == set()
    assert commits.subject_issues("수리 [#477] 후속") == set()


# ── ② 저장소 스캔·미머지 판정 ───────────────────────────────────────────

def test_discover_picks_exactly_the_documented_forms(repo):
    _r, shas = repo
    rows, note = commits.discover(477)
    got = {r["sha"] for r in rows}
    for subj, hit in FORMS:
        assert (shas[subj] in got) is hit, f"{subj!r} 판정이 어긋났다"
    assert shas["unmerged"] in got, "미머지 브랜치 커밋도 대상이다"
    assert len(rows) == 4
    assert "claude-home" in note, "못 읽은 저장소는 사유를 남긴다"


def test_discover_flags_unmerged_with_its_live_branch(repo):
    _r, shas = repo
    rows = {r["sha"]: r for r in commits.discover(477)[0]}
    live = rows[shas["unmerged"]]
    assert live["unmerged"] is True
    assert live["branch"] == "i477-live", "살아 있는 로컬 브랜치 이름이어야 한다"
    merged = rows[shas["[#477] 첫 작업"]]
    assert merged["unmerged"] is False, "base 에 든 커밋은 미머지가 아니다"


def test_unmerged_branch_name_prefers_heads_over_tags(repo):
    """태그가 같은 커밋을 가리켜도 「브랜치」 칸엔 브랜치가 앉아야 한다.

    **재현 조건이 좁다**: 태그가 그 커밋을 **직접** 가리키고 브랜치는 부모
    사슬로만 닿아야 `--all --source` 의 `%S` 가 태그를 집는다(둘 다 직접
    가리키면 ref 열거 순서상 heads 가 이겨 변이가 안 잡힌다 — 2026-09-12
    변이 주입에서 실제로 안 잡혀 이 픽스처를 고쳤다). 그래서 대상 커밋 **위에
    한 건 더** 얹고 태그는 아래 것에 건다 — EdgeSquare 실측
    (`44f51bb8` 이 `refs/tags/v2026.08.21-SITEA` 으로 잡히던 모양) 그대로다."""
    r, shas = repo
    _sh(r, "checkout", "-q", "i477-live")
    _commit(r, "[#477] 그 위의 커밋", 91)
    _sh(r, "checkout", "-q", "develop")
    _sh(r, "tag", "v9.9.9-delivery", shas["unmerged"])
    cache.invalidate("issue-commits-edge")
    rows = {x["sha"]: x for x in commits.discover(477)[0]}
    assert rows[shas["unmerged"]]["branch"] == "i477-live"


def _box(r, name="api/0a1b2c3d/feat/one"):
    """API 구동기 상자에서 가져온 브랜치 하나 — 제목은 상자 안의 모델이 지은 것이다."""
    _sh(r, "checkout", "-q", "-b", name)
    sha = _commit(r, "[#477] 상자가 지은 제목", 70)
    _sh(r, "checkout", "-q", "develop")
    return sha


def test_commits_only_on_a_box_branch_are_not_listed(repo):
    r, shas = repo
    sha = _box(r)
    rows = {x["sha"]: x for x in commits.discover(477)[0]}
    assert sha not in rows
    assert shas["unmerged"] in rows, "사람의 브랜치는 그대로 나온다"


@pytest.mark.parametrize("ref", ["refs/wip/pc1/i477-live", "refs/pc/pc1/heads/a/b"])
def test_commits_only_on_a_copy_ref_are_not_listed(repo, ref):
    """떠 둔 변경과 다른 PC 의 브랜치 사본(#20676)은 후보에도 미머지 집합에도 안 든다."""
    r, shas = repo
    sha = _sh(r, "commit-tree", "develop^{tree}", "-p", "develop", "-m", "[#477] 사본에만 있다")
    _sh(r, "update-ref", ref, sha)
    rows = {x["sha"]: x for x in commits.discover(477)[0]}
    assert sha not in rows and shas["unmerged"] in rows


@pytest.mark.parametrize("into, unmerged, branch", [
    ("develop", False, ""), ("i477-live", True, "i477-live")])
def test_box_branch_merged_into_a_normal_branch_is_listed(repo, into, unmerged, branch):
    r, _shas = repo
    sha = _box(r)
    _sh(r, "checkout", "-q", into)
    _sh(r, "merge", "-q", "--ff-only" if into == "develop" else "--no-ff", "--no-edit", "api/0a1b2c3d/feat/one")
    _sh(r, "checkout", "-q", "develop")
    row = {x["sha"]: x for x in commits.discover(477)[0]}[sha]
    assert (row["unmerged"], row["branch"]) == (unmerged, branch)


def test_a_persons_api_branch_is_not_a_box_branch(repo):
    r, _shas = repo
    sha = _box(r, "api/login")
    assert {x["sha"]: x for x in commits.discover(477)[0]}[sha]["branch"] == "api/login"


def test_discovered_row_links_back_to_the_console_commit_view(repo):
    """`gh_repo` 는 `gitlog.GH_TO_KEY` 로 되접혀야 `/git/<repo>/<sha>` 가 산다."""
    rows, _n = commits.discover(477)
    assert rows and all(r["gh_repo"] == "inswave/EdgeSquare" for r in rows)
    assert all(gitlog.GH_TO_KEY.get(r["gh_repo"]) == "edge" for r in rows)


def test_discover_is_scoped_to_the_asked_issue(repo):
    _r, shas = repo
    assert {r["sha"] for r in commits.discover(476)[0]} == \
        {shas["[#476,#477] 두 이슈"]}
    assert commits.discover(4771)[0], "4771 은 제 커밋을 갖는다"
    assert commits.discover(999999)[0] == []


# ── ③ 합본·중복 ─────────────────────────────────────────────────────────

def _found(sha, at="2026-09-01T10:00:00+09:00", subject="발견분"):
    return {"sha": sha, "at": at, "subject": subject, "source": "git",
            "branch": "b", "gh_repo": "inswave/EdgeSquare", "unmerged": True,
            "issues": [477]}


def _rec(sha, at="2026-09-01T10:00:00+09:00", subject="등록분"):
    return {"sha": sha, "at": at, "subject": subject, "source": "merge",
            "branch": "b", "gh_repo": "inswave/EdgeSquare"}


def test_merge_rows_recorded_wins_on_the_same_sha():
    full = "a" * 40
    out = commits.merge_rows([_rec(full)], [_found(full)])
    assert len(out) == 1
    assert out[0]["source"] == "merge", "출처가 정본인 쪽이 이긴다"


def test_merge_rows_dedups_short_recorded_sha_against_full_discovered():
    """등록분 sha 는 7~64 자다(`tracker._SHA_RE`) — 길이가 다르다고 다른 커밋
    으로 세면 같은 커밋이 두 줄로 선다."""
    full = "abcdef1234567890" + "0" * 24
    out = commits.merge_rows([_rec(full[:7])], [_found(full)])
    assert len(out) == 1 and out[0]["source"] == "merge"


def test_merge_rows_keeps_a_different_commit():
    out = commits.merge_rows([_rec("a" * 40)], [_found("b" * 40)])
    assert len(out) == 2


def test_merge_rows_sorts_newest_first_and_keeps_recorded_on_ties():
    same = "2026-09-01T10:00:00+09:00"
    out = commits.merge_rows(
        [_rec("a" * 40, at=same)],
        [_found("b" * 40, at="2026-09-02T10:00:00+09:00"),
         _found("c" * 40, at=same)])
    assert [r["sha"][0] for r in out] == ["b", "a", "c"]


# ── ④ fail-open ─────────────────────────────────────────────────────────

def test_missing_repo_is_a_note_not_an_exception():
    """conftest 가 모든 저장소를 없는 경로로 돌려 둔 상태 그대로."""
    rows, note = commits.discover(477)
    assert rows == []
    assert "EdgeSquare" in note and "claude-home" in note


def test_git_failure_is_a_note_not_an_exception(tmp_path, monkeypatch):
    """경로는 있는데 git 저장소가 아니다 — git 이 비0으로 떨어지는 갈래."""
    d = tmp_path / "not-a-repo"
    d.mkdir()
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(d))
    rows, note = commits.discover(477)
    assert rows == []
    assert "EdgeSquare" in note


def test_recorded_rows_still_render_when_discovery_is_broken(conn):
    """fail-open 의 뜻 — 등록분은 그대로 그리고 사유를 한 줄로 말한다."""
    iid = tracker.create(conn, "이슈", size="M")
    both, _only = commits.issue_cards(
        iid, [_rec("a" * 40, subject="등록된 커밋")])
    assert "등록된 커밋" in both
    assert "자동 수집이 불완전하다" in both


def test_scan_timeout_is_shorter_than_the_commit_view(repo, monkeypatch):
    """이슈 상세를 그리는 길목이라 `gitlog.GIT_TIMEOUT_SEC`(60초)를 그대로
    쓰면 화면이 통째로 멈춘다."""
    seen = []
    real = gitlog._run
    monkeypatch.setattr(gitlog, "_run",
                        lambda p, *a, **k: (seen.append(k.get("timeout")),
                                            real(p, *a, **k))[1])
    cache.invalidate("issue-commits-edge")
    commits.discover(477)
    assert seen and all(t == commits.SCAN_TIMEOUT_SEC for t in seen)
    assert commits.SCAN_TIMEOUT_SEC < gitlog.GIT_TIMEOUT_SEC


# ── 캐시(저장소당 한 벌) ────────────────────────────────────────────────

def test_scan_is_cached_per_repo_not_per_issue(repo, monkeypatch):
    """키가 이슈면 목록에서 이슈를 연달아 열 때마다 git 이 돈다."""
    calls = []
    real = gitlog._run
    monkeypatch.setattr(gitlog, "_run",
                        lambda p, *a, **k: (calls.append(a[0]), real(p, *a, **k))[1])
    cache.invalidate("issue-commits-edge", "issue-commits-claude")
    commits.discover(477)
    first = len(calls)
    assert first >= 2, "후보 스캔과 미머지 판정은 따로 돈다"
    commits.discover(476)
    commits.discover(4771)
    assert len(calls) == first, "같은 저장소를 다시 훑지 않는다"


# ── 카드 ────────────────────────────────────────────────────────────────

def test_card_shows_the_unmerged_pill_and_says_what_it_means():
    html = commits.render_card([_found("a" * 40)])
    assert "미머지" in html
    assert "저장소 base 에 아직" in html, "알약만 있고 뜻이 없으면 못 읽는다"


def test_card_without_unmerged_rows_says_nothing_about_it():
    html = commits.render_card([_rec("a" * 40)])
    assert "미머지" not in html


def test_zero_commits_draws_no_card_even_when_discovery_failed(conn):
    """사용자가 빈 카드를 원하지 않았다 — 사유가 있어도 카드는 안 그린다."""
    iid = tracker.create(conn, "이슈", size="M")
    assert commits.issue_cards(iid, []) == ("", "")


def test_detail_page_shows_nothing_for_an_issue_without_commits(conn, repo):
    """앵커는 `href="/git/…"` 처럼 **한 번만 나오는 것**으로 잡는다 — 화면
    껍데기에 「커밋」 같은 글자가 이미 있어 제목 문자열은 위치를 못 잰다."""
    import issues
    iid = tracker.create(conn, "이슈", size="M")        # 저장소엔 이 번호의 커밋이 없다
    assert commits.discover(iid)[0] == []
    code, html = issues.render_issue_detail("tok", iid, agents={})
    assert code == 200
    assert "/git/edge/" not in html


def test_detail_page_renders_discovered_commits_for_its_own_issue(conn, repo,
                                                                  monkeypatch):
    import issues
    _r, shas = repo
    iid = tracker.create(conn, "이슈", size="M")
    # 이슈 번호는 임시 DB 가 정하므로, 저장소 쪽이 그 번호를 가리키게 만든다.
    monkeypatch.setattr(commits, "discover",
                        lambda i: ([_found(shas["[#477] 첫 작업"],
                                           subject="[#477] 첫 작업")], ""))
    code, html = issues.render_issue_detail("tok", iid, agents={})
    assert code == 200
    assert f'/git/edge/{shas["[#477] 첫 작업"]}' in html
    assert "git 스캔" in html


def test_found_card_survives_next_to_round_cards(conn, repo, monkeypatch):
    """회차가 있는 이슈에서도 **발견분**이 보여야 한다(회차는 `issue_commit` 표만 가른다). 이슈 #1081 부터
    발견분은 따로 「자동 수집한 커밋」 카드가 아니라 타임라인의 커밋 줄이고, 출처 라벨 「git 스캔」이
    그 줄이 발견분임을 말한다."""
    import issues
    _r, shas = repo
    iid = tracker.create(conn, "이슈", size="M")
    tracker.add_session(conn, iid, "deadbeef", "세션")
    monkeypatch.setattr(commits, "discover",
                        lambda i: ([_found(shas["[#477] 첫 작업"],
                                           subject="[#477] 첫 작업")], ""))
    code, html = issues.render_issue_detail("tok", iid, agents={})
    assert code == 200
    assert "1회차 시작" in html, "이 이슈는 회차 상자를 그린다"
    assert f'/git/edge/{shas["[#477] 첫 작업"]}' in html
    line = html[html.index(f'/git/edge/{shas["[#477] 첫 작업"]}'):]
    assert "git 스캔" in line[:line.index('</div>')]


# ── 저장 어휘 계약(위조 방지) ───────────────────────────────────────────

def test_git_is_a_display_label_not_a_storable_source(conn):
    """`?source=git` 이 표에 박히면 "이건 방금 git 에서 본 것" 이라는 라벨의
    뜻이 사라진다 — 저장 어휘는 그대로 둔 채 표기만 늘렸는지 잰다."""
    assert "git" in commits._SOURCE_LABEL
    assert "git" not in commits.SOURCES
    iid = tracker.create(conn, "이슈", size="M")
    code, _msg = commits.handle_api(
        iid, commits.SEP.join(["a" * 40, "2026-09-01T10:00:00+09:00", "제목"]),
        source="git")
    assert code == 200
    assert tracker.commits_for(conn, iid)[0]["source"] == "cli"


# ── 스캔 실패 사유가 화면에 도달하나 (독립 리뷰 I1) ─────────────────────

def test_scan_failure_reason_survives_next_to_round_cards(conn, monkeypatch):
    """**이 판이 만든 기능의 실패 모드를 그 기능 자신이 숨기던 자리다.**

    회차 카드가 있으면 호출부가 사유를 든 합본 카드를 버리고 발견분 카드만
    쓰는데, 스캔이 실패하면 발견분이 0 건이라 그 카드도 "" 였다 — 경고가
    어디에도 안 떴다. 사람은 등록분만 보고 "이 이슈엔 이게 전부" 로 읽는다."""
    import issues
    iid = tracker.create(conn, "이슈", size="M")
    tracker.add_session(conn, iid, "deadbeef", "세션")          # 회차 카드가 선다
    tracker.commit_add(conn, iid, sha="a" * 40, at="2026-09-12T10:00:00",
                       subject="[#1] 등록된 커밋", branch="b", source="merge")
    monkeypatch.setattr(commits, "discover",
                        lambda i: ([], "자동 수집이 불완전하다 — 못 읽은 "
                                       "저장소: EdgeSquare(열 수 없다)"))
    code, html = issues.render_issue_detail("tok", iid, agents={})
    assert code == 200
    assert "회차" in html, "이 이슈는 회차 카드를 그린다(전제가 깨지면 이 그물은 무효다)"
    assert "자동 수집이 불완전하다" in html, "스캔 실패 사유가 화면에서 증발했다"


def test_scan_failure_is_silent_on_an_issue_with_no_commits(conn, monkeypatch):
    """반대 방향 — 볼 것이 없는 이슈엔 경고를 안 띄운다.

    저장소 하나가 안 읽히는 날 **모든 이슈**에 같은 줄이 붙으면 그건 경고가
    아니라 소음이고, 소음은 읽히지 않는다."""
    iid = tracker.create(conn, "이슈", size="M")
    monkeypatch.setattr(commits, "discover",
                        lambda i: ([], "자동 수집이 불완전하다 — 못 읽은 저장소"))
    assert commits.issue_cards(iid, []) == ("", "")


def test_scan_failure_reason_shows_when_only_recorded_rows_exist(conn, monkeypatch):
    """회차가 없는 이슈에서도(합본 카드 갈래) 사유는 붙는다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.commit_add(conn, iid, sha="b" * 40, at="2026-09-12T10:00:00",
                       subject="[#1] 등록된 커밋", branch="b", source="merge")
    monkeypatch.setattr(commits, "discover",
                        lambda i: ([], "자동 수집이 불완전하다 — 못 읽은 저장소"))
    both, _only = commits.issue_cards(iid, list(tracker.commits_for(conn, iid)))
    assert "자동 수집이 불완전하다" in both


# ── 대화가 커밋하면 다시 훑는다(이슈 #20544) ─────────────────────────────

def test_rescan_fills_the_memo_past_the_cache(repo, monkeypatch):
    r, _shas = repo
    monkeypatch.setattr(commits, "_remembered", collections.OrderedDict())
    assert commits.discover(29004)[0] == []
    _sh(r, "checkout", "-q", "i477-live")
    sha = _commit(r, "[#29004] 대화에서 고친 것", 91)
    assert commits.discover(29004)[0] == [], "캐시가 살아 있는 동안은 쪽을 다시 열어도 못 찾는다"
    commits.rescan(29004, "edge").join(20)
    assert [x["sha"] for x in commits.remembered(29004)] == [sha]


def test_rescan_ignores_a_chat_without_a_repo():
    assert commits.rescan(1, "none") is None and commits.rescan(1, "") is None
