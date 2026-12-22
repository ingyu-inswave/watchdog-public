"""화면 입구 빌더 — 브랜치 하나가 어떤 화면으로 이어지나(이슈 #715).

여기서 지키는 것은 하나다: **없는 곳으로 보내는 링크는 만들지 않는다.**
저장소 키가 등록 목록 밖이거나, 브랜치가 `/code` 가 받는 ref 형식 밖이거나,
관전할 워크트리가 0개·2개 이상이거나, 슬러그가 겹쳐 `/live` 허용목록에서
빠졌으면 그 항목은 아예 안 나온다. 접힌 화면(`console.ABSORBED`)으로 가는
href 도 없다.
"""
import os
import sys

import pytest
from helpers import OTHER_REPO_KEY, _REAL_BRANCH_MAP_FOR, _REAL_WORKTREE_INDEX, known_other_repo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import console  # noqa: E402
import links  # noqa: E402
import livediff  # noqa: E402
import tracker  # noqa: E402


@pytest.fixture
def edge(tmp_path, monkeypatch):
    """`edge` 저장소 루트를 임시 디렉터리로 — realpath 비교가 머신 상태에
    안 매이게. 값은 `merge_repo()` 가 deepcopy 로 떠 가므로 setitem 이면 된다."""
    root = tmp_path / "edge"
    root.mkdir()
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(root))
    return root


def _wt(slug, path, repo, trunk="develop"):
    return livediff.WT(slug, str(path), str(repo), trunk)


def _known(monkeypatch, *wts):
    """허용목록(슬러그 → WT)을 갈아 끼운다. conftest 의 `_no_live_worktree_probe`
    가 `links.worktree_index` 를 빈 맵으로 쥐고 있으므로 **그 자리**를 덮는다 —
    `livediff.worktrees` 만 덮으면 소비자가 거기까지 안 내려간다."""
    monkeypatch.setattr(links, "worktree_index",
                        lambda: {w.slug: w for w in wts})


# ── branch_entries: 코드 ────────────────────────────────────────────

def test_changes_entry_without_base(edge, monkeypatch):
    _known(monkeypatch)
    assert links.branch_entries("edge", "feature", branch_map={}) == [
        ("코드", "/code/edge/feature/changes", "difference")]


def test_changes_entry_carries_base(edge, monkeypatch):
    _known(monkeypatch)
    entries = links.branch_entries("edge", "feature", "develop", branch_map={})
    assert entries == [("코드", "/code/edge/feature/changes?base=develop", "difference")]


def test_unknown_repo_gives_nothing(edge, monkeypatch):
    _known(monkeypatch)
    assert links.branch_entries("없는저장소", "feature", branch_map={}) == []


@pytest.mark.parametrize("branch", ["", "   ", "a b", "-rf", "develop..feature",
                                    "develop...feature"])
def test_branch_outside_ref_form_gives_nothing(edge, monkeypatch, branch):
    """`/code` 가 받는 ref 형식 밖이면 항상 404 인 죽은 링크다 — 안 만든다."""
    _known(monkeypatch)
    assert links.branch_entries("edge", branch, branch_map={}) == []


def test_bad_base_drops_only_the_base(edge, monkeypatch):
    """base 만 형식 밖이면 「코드」는 산다 — 화면이 저장소 기본 base 로 연다."""
    _known(monkeypatch)
    entries = links.branch_entries("edge", "feature", "a..b", branch_map={})
    assert entries == [("코드", "/code/edge/feature/changes", "difference")]


# ── branch_entries: 관전 ─────────────────────────────────────────────────

def test_no_worktree_means_no_watch_entry(edge, monkeypatch):
    _known(monkeypatch)
    labels = [e[0] for e in links.branch_entries("edge", "feature", branch_map={})]
    assert labels == ["코드"]


def test_single_worktree_gives_watch_entry(edge, monkeypatch):
    wt = edge / ".worktrees" / "i715-work"
    _known(monkeypatch, _wt("i715-work", wt, edge))
    entries = links.branch_entries("edge", "feature",
                                   branch_map={"feature": [str(wt)]})
    assert entries == [("코드", "/code/edge/feature/changes", "difference"),
                       ("관전", "/live/i715-work", "remove_red_eye")]


def test_two_worktrees_give_no_watch_entry(edge, monkeypatch):
    """둘이 같은 브랜치를 잡고 있으면 관전 대상이 하나로 안 정해진다."""
    a, b = edge / ".worktrees" / "wa", edge / ".worktrees" / "wb"
    _known(monkeypatch, _wt("wa", a, edge), _wt("wb", b, edge))
    entries = links.branch_entries("edge", "feature",
                                   branch_map={"feature": [str(a), str(b)]})
    assert [e[0] for e in entries] == ["코드"]


def test_worktree_outside_the_allowlist_gives_no_watch_entry(edge, monkeypatch):
    """슬러그가 저장소 간 겹쳐 `livediff.worktrees()` 에서 빠진 워크트리 —
    basename 으로 슬러그를 지어 내면 여기서 404 링크가 난다."""
    wt = edge / ".worktrees" / "i715-work"
    _known(monkeypatch)                       # 허용목록이 비었다
    entries = links.branch_entries("edge", "feature",
                                   branch_map={"feature": [str(wt)]})
    assert [e[0] for e in entries] == ["코드"]


def test_other_repo_worktree_is_not_this_repos(edge, tmp_path, monkeypatch):
    """호출부가 저장소 횡단 branch_map 을 한 번만 만들어 넘긴다 — 같은 이름
    브랜치를 남의 저장소 워크트리가 잡고 있어도 이 저장소 것이 아니다."""
    other = tmp_path / "claude"
    other.mkdir()
    wt = other / "worktrees" / "i715-work"
    _known(monkeypatch, _wt("i715-work", wt, other))
    entries = links.branch_entries("edge", "feature",
                                   branch_map={"feature": [str(wt)]})
    assert [e[0] for e in entries] == ["코드"]


def test_second_holder_outside_allowlist_still_counts(edge, monkeypatch):
    """허용목록 밖 워크트리도 「하나인가」 판정엔 센다 — 링크는 못 걸어도
    그 브랜치를 둘이 잡고 있다는 사실은 같다."""
    a, b = edge / ".worktrees" / "wa", edge / ".worktrees" / "wb"
    _known(monkeypatch, _wt("wa", a, edge))       # b 는 목록 밖
    entries = links.branch_entries("edge", "feature",
                                   branch_map={"feature": [str(a), str(b)]})
    assert [e[0] for e in entries] == ["코드"]


def test_branch_map_is_fetched_per_repo_when_not_injected(edge, monkeypatch):
    """인자를 안 받으면 그 저장소만 묻는다 — 남의 저장소 워크트리가 이 저장소
    브랜치로 섞여 들지 않게."""
    seen = []

    def fake(repos=None):
        seen.append(repos)
        return {}

    monkeypatch.setattr(links.codeopen, "branch_map", fake)
    _known(monkeypatch)
    links.branch_entries("edge", "feature")
    assert seen == [[str(edge)]]


def test_hrefs_never_point_at_absorbed_screens(edge, monkeypatch):
    """접힌 화면으로 보내면 302 가 한 번 더 튄다 — 처음부터 최종 목적지로."""
    wt = edge / ".worktrees" / "i715-work"
    _known(monkeypatch, _wt("i715-work", wt, edge))
    entries = links.branch_entries("edge", "feature", "develop",
                                   branch_map={"feature": [str(wt)]})
    assert len(entries) == 2
    for _label, href, _ic in entries:
        assert href.startswith("/")
        for folded in console.ABSORBED:
            assert not href.startswith(folded)


# ── branch_of_issue ──────────────────────────────────────────────────────

def test_merge_request_wins_and_latest_one_is_used(conn):
    iid = tracker.create(conn, "이슈", size="M")
    old = tracker.merge_req_create(conn, iid, "i715-old", "초록")
    tracker.merge_req_mark(conn, old, "merged", "")
    tracker.merge_req_create(conn, iid, "i715-new", "초록")
    tracker.commit_add(conn, iid, "a" * 12, branch="i715-commit",
                       gh_repo="inswave/EdgeSquare")
    assert links.branch_of_issue(conn, iid) == ("edge", "i715-new", "develop",
                                                "waiting", "", "")


def test_merge_request_carries_its_state(conn):
    """상태가 함께 와야 호출부가 머지된 요청의 「코드」를 머지 커밋으로 돌릴 수 있다
    (이슈 #715 최종 리뷰) — 커밋 폴백은 요청이 없어 빈 문자열이다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i715-done", "초록")
    assert tracker.merge_req_mark(conn, rid, "merged", "")
    assert links.branch_of_issue(conn, iid).state == "merged"


def test_merge_request_carries_its_repo(conn):
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "i715-home", "초록", repo="claude")
    assert links.branch_of_issue(conn, iid) == ("claude", "i715-home", "main",
                                                "waiting", "", "")


def test_single_commit_branch_is_the_fallback(conn):
    iid = tracker.create(conn, "이슈", size="M")
    for sha in ("a" * 12, "b" * 12):
        tracker.commit_add(conn, iid, sha, branch="i715-work",
                           gh_repo="inswave/EdgeSquare")
    assert links.branch_of_issue(conn, iid) == ("edge", "i715-work", None, "", "", "")


def test_two_commit_branches_give_none(conn):
    iid = tracker.create(conn, "이슈", size="M")
    tracker.commit_add(conn, iid, "a" * 12, branch="i715-one",
                       gh_repo="inswave/EdgeSquare")
    tracker.commit_add(conn, iid, "b" * 12, branch="i715-two",
                       gh_repo="inswave/EdgeSquare")
    assert links.branch_of_issue(conn, iid) is None


def test_commits_in_two_repos_give_none(conn, monkeypatch):
    """한 이슈에 두 저장소의 커밋이 섞이는 것이 이 표의 기본이다 — 이름이
    같아도 저장소가 다르면 한 곳으로 못 보낸다. 두 번째 저장소는 중립 슬러그를
    **아는** 저장소로 세운다 — 혼자면 그 저장소로 가는 것을 먼저 보여, 아래 None 이
    「모르는 저장소」가 아니라 섞임 때문임을 잰다."""
    other = known_other_repo(monkeypatch)
    alone = tracker.create(conn, "혼자", size="M")
    tracker.commit_add(conn, alone, "c" * 12, branch="i715-work", gh_repo=other)
    assert links.branch_of_issue(conn, alone) == (OTHER_REPO_KEY, "i715-work", None, "", "", "")
    iid = tracker.create(conn, "이슈", size="M")
    tracker.commit_add(conn, iid, "a" * 12, branch="i715-work",
                       gh_repo="inswave/EdgeSquare")
    tracker.commit_add(conn, iid, "b" * 12, branch="i715-work", gh_repo=other)
    assert links.branch_of_issue(conn, iid) is None


def test_commit_without_known_repo_gives_none(conn):
    """저장소를 모르면(`GH_TO_KEY` 밖) 기본값으로 눕히지 않는다 — 남의
    저장소에서 브랜치를 찾게 하느니 링크가 없는 편이 낫다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.commit_add(conn, iid, "a" * 12, branch="i715-work")
    assert links.branch_of_issue(conn, iid) is None


def test_commit_without_branch_gives_none(conn):
    iid = tracker.create(conn, "이슈", size="M")
    tracker.commit_add(conn, iid, "a" * 12, gh_repo="inswave/EdgeSquare")
    assert links.branch_of_issue(conn, iid) is None


def test_issue_without_branch_gives_none(conn):
    iid = tracker.create(conn, "이슈", size="M")
    assert links.branch_of_issue(conn, iid) is None


# ── branch_entries: 기준선 브랜치 ───────────────────────────────────────

def test_other_branch_still_gets_the_watch_entry(edge, monkeypatch):
    """양 상태 — 기본 브랜치가 아니면 종전대로 관전이 붙는다."""
    wt = edge / ".worktrees" / "i715-work"
    _known(monkeypatch, _wt("i715-work", wt, edge))
    entries = links.branch_entries("edge", "i715-work", "develop",
                                   branch_map={"i715-work": [str(wt)]})
    assert [e[0] for e in entries] == ["코드", "관전"]


# ── branch_map_for ───────────────────────────────────────────────────────

def test_branch_map_for_reuses_the_shared_cache(edge, monkeypatch):
    """화면이 페이지당 한 번 부르는 자리 — `/code` 가 이미 쓰는 30초 캐시를
    그대로 쓴다(캐시를 새로 만들면 두 벌이 서로 다른 시점을 본다)."""
    seen = []

    def fake(path):
        seen.append(path)
        return {"i715-work": ["/tmp/x"]}

    monkeypatch.setattr(links.codeview, "_branch_map", fake)
    assert _REAL_BRANCH_MAP_FOR("edge") == {"i715-work": ["/tmp/x"]}
    assert seen == [str(edge)]


def test_branch_map_for_unknown_repo_is_empty(monkeypatch):
    """등록 목록 밖 키엔 물어볼 저장소가 없다 — git 도 안 친다."""
    def boom(path):
        raise AssertionError("등록 밖 키인데 git 을 쳤다")

    monkeypatch.setattr(links.codeview, "_branch_map", boom)
    assert _REAL_BRANCH_MAP_FOR("없는저장소") == {}


# ── 기준선 브랜치엔 입구가 없다(리뷰 1차 Minor 2) ───────────────────────

def test_base_branch_gets_no_entries_at_all(edge, monkeypatch):
    """`develop..develop` 은 빈 diff 다 — 「코드」도 없는 곳으로 보내는
    링크다(머지된 행에서 같은 이유로 뺀 것과 한 규칙)."""
    _known(monkeypatch, _wt("edge", edge, edge))
    assert links.branch_entries("edge", "develop",
                                branch_map={"develop": [str(edge)]}) == []


def test_branch_equal_to_given_base_gets_no_entries(edge, monkeypatch):
    """`issue_commit.branch` 폴백은 base 를 안 주지만, 머지 요청은 준다 —
    둘 중 어느 쪽으로 같아져도 입구가 없다."""
    _known(monkeypatch)
    assert links.branch_entries("edge", "feature", "feature",
                                branch_map={}) == []


# ── 허용목록도 페이지당 한 번(리뷰 1차 Important) ───────────────────────

def test_worktree_index_can_be_injected(edge, monkeypatch):
    """호출부가 허용목록을 넘기면 빌더는 git 을 아예 안 친다."""
    def boom():
        raise AssertionError("허용목록을 받고도 git 을 쳤다")

    monkeypatch.setattr(links, "worktree_index", boom)
    monkeypatch.setattr(links.livediff, "worktrees", boom)
    wt = _wt("i715-work", edge / ".worktrees" / "i715-work", edge)
    entries = links.branch_entries("edge", "i715-work", "develop",
                                   branch_map={"i715-work": [str(wt.path)]},
                                   worktrees={wt.slug: wt})
    assert entries == [("코드", "/code/edge/i715-work/changes?base=develop", "difference"),
                       ("관전", "/live/i715-work", "remove_red_eye")]


def test_worktree_index_falls_back_to_one_listing(edge, monkeypatch):
    """안 넘기면 종전대로 스스로 묻는다 — 한 번만."""
    calls = []
    wt = _wt("i715-work", edge / ".worktrees" / "i715-work", edge)
    # conftest 스텁을 걷어 진짜 조회 자리까지 내려가게 한 뒤 계수기를 건다.
    monkeypatch.setattr(links, "worktree_index", _REAL_WORKTREE_INDEX)
    monkeypatch.setattr(links.livediff, "worktrees",
                        lambda: (calls.append(1), {wt.slug: wt})[1])
    links.branch_entries("edge", "i715-work", "develop",
                         branch_map={"i715-work": [str(wt.path)]})
    assert calls == [1]


# ── 바로가기 묶음 셋(이슈 #1119, spec 1113 §4.7) ─────────────────────────

SHA = "0123abcd" * 5


def _folders(monkeypatch, by_repo, branches=None):
    """폴더 맵(저장소 키 → 슬러그 → 경로)과 브랜치 맵을 함께 돌린다 — conftest 가 둘 다 빈 맵으로 쥐고 있다."""
    monkeypatch.setattr(links, "folder_map_for", lambda repo: by_repo.get(repo, {}))
    monkeypatch.setattr(links, "branch_map_for", lambda repo: (branches or {}).get(repo, {}))


def test_bundle_carries_label_href_and_icon_before_merge(edge, monkeypatch, code_server_base):
    """머지 전 — 코드(범위 diff) · code-server · 관전, 순서도 이렇다. 아이콘은 묶음이 함께 낸다."""
    wt = edge / ".worktrees" / "i715-work"
    _known(monkeypatch, _wt("i715-work", wt, edge))
    entries = links.branch_entries("edge", "i715-work", "develop",
                                   branch_map={"i715-work": [str(wt)]})
    assert entries == [("코드", "/code/edge/i715-work/changes?base=develop", "difference"),
                       ("code-server", "/o/i715-work", "open_in_new"),
                       ("관전", "/live/i715-work", "remove_red_eye")]
    assert {lab: ic for lab, _h, ic in entries} == links.ICON


def test_code_server_entry_needs_the_code_server_address(edge, monkeypatch):
    """code-server 주소가 비면 `/o/` 가 404 다(이슈 #1050) — 죽은 링크라 안 낸다. 관전은 그대로."""
    wt = edge / ".worktrees" / "i715-work"
    _known(monkeypatch, _wt("i715-work", wt, edge))
    monkeypatch.setattr(config, "CODE_SERVER_BASE", "")
    labels = [e[0] for e in links.branch_entries("edge", "i715-work", "develop",
                                                 branch_map={"i715-work": [str(wt)]})]
    assert labels == ["코드", "관전"]


def test_code_server_and_watch_need_a_single_worktree(edge, monkeypatch, code_server_base):
    """워크트리가 없거나 둘이면 code-server 도 관전도 없다 — 코드만 남는다."""
    a, b = edge / ".worktrees" / "wa", edge / ".worktrees" / "wb"
    _known(monkeypatch, _wt("wa", a, edge), _wt("wb", b, edge))
    for held in ([], [str(a), str(b)]):
        labels = [e[0] for e in links.branch_entries("edge", "feature", "develop",
                                                     branch_map={"feature": held})]
        assert labels == ["코드"]


def test_merged_code_entry_goes_to_the_merge_commit(edge, monkeypatch):
    """머지 뒤 — 범위 diff 는 비어 빈 화면이라 「코드」가 머지 커밋(브랜치 전체 diff)으로 간다."""
    _known(monkeypatch)
    entries = links.branch_entries("edge", "i715-work", "develop", state="merged", merge_sha=SHA,
                                   branch_map={})
    assert entries == [("코드", f"/git/edge/{SHA}", "difference")]


def test_merged_without_sha_has_no_code_entry(edge, monkeypatch):
    """머지됐는데 sha 를 모르면(옛 행) 「코드」가 없다 — 빈 범위 diff 로 보내지 않는다."""
    _known(monkeypatch)
    assert links.branch_entries("edge", "i715-work", "develop", state="merged",
                                branch_map={}) == []


def test_merged_branch_keeps_worktree_entries_while_the_worktree_lives(edge, monkeypatch, code_server_base):
    """양 상태 — 머지 뒤에도 워크트리가 살아 있으면(슬롯이 떠 못 지움, 이슈 #280) 두 항목이 열린다.
    머지 큐가 지우면 맵에서 빠져 저절로 없어진다(위 「하나일 때만」 판정)."""
    wt = edge / ".worktrees" / "i715-work"
    _known(monkeypatch, _wt("i715-work", wt, edge))
    entries = links.branch_entries("edge", "i715-work", "develop", state="merged", merge_sha=SHA,
                                   branch_map={"i715-work": [str(wt)]})
    assert [e[0] for e in entries] == ["코드", "code-server", "관전"]
    assert entries[0][1] == f"/git/edge/{SHA}"
    gone = links.branch_entries("edge", "i715-work", "develop", state="merged", merge_sha=SHA,
                                branch_map={})
    assert [e[0] for e in gone] == ["코드"]


@pytest.mark.parametrize("detail,want", [
    (SHA + " 머지 완료", SHA), ("timeout 뒤 " + SHA, ""), ("", "")])
def test_merge_sha_of_reads_the_first_token_of_a_merged_row(detail, want):
    assert links.merge_sha_of({"state": "merged", "detail": detail}) == want
    assert links.merge_sha_of({"state": "running", "detail": SHA}) == ""


def test_merged_request_carries_its_merge_sha(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i715-done", "초록")
    tracker.merge_req_mark(conn, rid, "merged", SHA + " 머지 완료")
    b = links.branch_of_issue(conn, iid)
    assert (b.state, b.merge_sha) == ("merged", SHA)


def test_new_tab_only_for_code_server():
    assert "_blank" in links.new_tab(links.EDIT_LABEL)
    assert links.new_tab(links.CHANGES_LABEL) == links.new_tab(links.WATCH_LABEL) == ""


# ── branch_of_issue: 워크트리 폴더 근거(이슈 #1119) ─────────────────────

def test_single_issue_folder_is_the_last_source(conn, edge, monkeypatch):
    """머지 요청도 커밋도 없는 진행 중 이슈 — 폴더가 하나면 그 워크트리의 브랜치이고 워크트리 칸이 그 경로다."""
    iid = tracker.create(conn, "이슈", size="M")
    path = str(edge / ".worktrees" / f"i{iid}-work")
    _folders(monkeypatch, {"edge": {f"i{iid}-work": [path]}}, {"edge": {f"i{iid}-work": [path]}})
    assert links.branch_of_issue(conn, iid) == ("edge", f"i{iid}-work", None, "", path, "")


def test_two_issue_folders_drop_the_folder_source(conn, edge, monkeypatch):
    """폴더가 둘이면 근거를 버린다(#893 꼴) — 둘째가 detached 라 브랜치 맵에 없어도 센다."""
    iid = tracker.create(conn, "이슈", size="M")
    work = str(edge / ".worktrees" / f"i{iid}-admin")
    before = str(edge / ".worktrees" / f"i{iid}-before")
    _folders(monkeypatch, {"edge": {f"i{iid}-admin": [work], f"i{iid}-before": [before]}},
             {"edge": {f"i{iid}-admin": [work]}})
    assert links.branch_of_issue(conn, iid) is None


def test_issue_folders_across_repos_count_together(conn, edge, monkeypatch):
    iid = tracker.create(conn, "이슈", size="M")
    a, b = str(edge / f"i{iid}-a"), f"/elsewhere/i{iid}-b"
    _folders(monkeypatch, {"edge": {f"i{iid}-a": [a]}, "claude": {f"i{iid}-b": [b]}},
             {"edge": {"x": [a]}, "claude": {"y": [b]}})
    assert links.branch_of_issue(conn, iid) is None


def test_folder_of_another_issue_number_is_not_this_issue(conn, edge, monkeypatch):
    """`i<N>0-…` 은 N 이 아니다 — 규칙은 `workledger.issue_of_folder` 한 벌이다."""
    iid = tracker.create(conn, "이슈", size="M")
    path = str(edge / f"i{iid}0-work")
    _folders(monkeypatch, {"edge": {f"i{iid}0-work": [path]}}, {"edge": {"x": [path]}})
    assert links.branch_of_issue(conn, iid) is None


def test_detached_single_folder_gives_no_branch(conn, edge, monkeypatch):
    iid = tracker.create(conn, "이슈", size="M")
    path = str(edge / f"i{iid}-before")
    _folders(monkeypatch, {"edge": {f"i{iid}-before": [path]}}, {})
    assert links.branch_of_issue(conn, iid) is None


def test_request_and_commit_sources_still_win_over_folders(conn, edge, monkeypatch):
    """폴더는 마지막 근거다 — 요청이 있으면 그 브랜치이고, 워크트리 칸은 그 브랜치를 잡은 워크트리다."""
    iid = tracker.create(conn, "이슈", size="M")
    tracker.merge_req_create(conn, iid, "i715-req", "초록")
    path = str(edge / f"i{iid}-other")
    held = str(edge / "held")
    _folders(monkeypatch, {"edge": {f"i{iid}-other": [path]}},
             {"edge": {f"i{iid}-other": [path], "i715-req": [held]}})
    b = links.branch_of_issue(conn, iid)
    assert (b.branch, b.worktree) == ("i715-req", held)


def test_probe_asks_each_listing_once_per_page(conn, edge, monkeypatch):
    """찾기(폴더 근거)와 묶음이 한 `Probe` 를 쓰면 맵·폴더·허용목록 조회가 한 번씩이다."""
    calls = []
    iid = tracker.create(conn, "이슈", size="M")
    path = str(edge / ".worktrees" / f"i{iid}-work")
    monkeypatch.setattr(links, "folder_map_for",
                        lambda repo: (calls.append(("f", repo)), {f"i{iid}-work": [path]} if repo == "edge" else {})[1])
    monkeypatch.setattr(links, "branch_map_for",
                        lambda repo: (calls.append(("b", repo)), {f"i{iid}-work": [path]})[1])
    monkeypatch.setattr(links, "worktree_index",
                        lambda: (calls.append(("w",)), {f"i{iid}-work": _wt(f"i{iid}-work", path, edge)})[1])
    probe = links.Probe()
    for _ in range(2):
        b = links.branch_of_issue(conn, iid, probe=probe)
        entries = links.shortcuts(b, probe)
    assert [e[0] for e in entries] == ["코드", "관전"]
    assert calls.count(("b", "edge")) == 1 and calls.count(("w",)) == 1
    assert len([c for c in calls if c[0] == "f"]) == len(config.MERGE_REPOS)


def test_shortcuts_of_nothing_is_empty():
    assert links.shortcuts(None, links.Probe()) == []
