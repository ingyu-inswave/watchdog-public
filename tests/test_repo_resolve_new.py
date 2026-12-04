"""#2005 — 세션이 등록하는 이슈의 `repo:` 태그(`repos.resolve_new_repo`).

새 이슈는 부모의 `repo:` 를 잇고, 세션이 `issue-new` 로 오면 그 세션이 묶인 이슈의 `repo:` 를 잇는다. 둘 다 없고
저장소가 둘 이상 등록돼 있으면 `--repo` 를 묻고 거절한다(배치 세션·웹 폼·사람 터미널은 그대로 통과)."""
import config
import repos
import tracker
from helpers import new_issue

SID = "abcd1234"


def _bind(conn, iid, sid=SID, origin="launch"):
    tracker.attach_session(conn, iid, sid, {"sid": sid + "-rest"}, origin=origin)


def _resolve(conn, tags="", sid=SID, cli=True, parent_id=None):
    return repos.resolve_new_repo(conn, sid=sid, cli=cli, parent_id=parent_id, tags=tags)


def test_tag_repo_reads_the_first_non_empty_key():
    assert repos.tag_repo("x, repo: ,repo:claude,repo:edge") == "claude"
    assert repos.tag_repo("x,y") == "" and repos.tag_repo("") == "" and repos.tag_repo(None) == ""


def test_explicit_repo_tag_is_kept(conn):
    p = new_issue(conn, "부모", tags="repo:edge")
    _bind(conn, p)
    assert _resolve(conn, tags="x,repo:claude", parent_id=p) == ("x,repo:claude", "")


def test_parent_tag_is_inherited_from_every_source(conn):
    p = new_issue(conn, "부모", tags="a,repo:claude")
    assert _resolve(conn, tags="x", parent_id=p) == ("x,repo:claude", "")
    assert _resolve(conn, tags="", sid="", cli=False, parent_id=p) == ("repo:claude", "")   # 웹 폼도 잇는다


def test_session_bound_issue_tag_is_inherited(conn):
    i = new_issue(conn, "묶인 이슈", tags="repo:claude")
    _bind(conn, i)
    assert _resolve(conn, tags="x") == ("x,repo:claude", "")


def test_relayed_generation_inherits_one_key_over_several_issues(conn):
    a = new_issue(conn, "가", tags="repo:edge")
    b = new_issue(conn, "나")
    _bind(conn, a, origin="inherit")
    _bind(conn, b, origin="inherit")
    assert _resolve(conn) == ("repo:edge", "")


def test_session_bound_issues_with_two_keys_are_refused(conn):
    a = new_issue(conn, "가", tags="repo:edge")
    b = new_issue(conn, "나", tags="repo:claude")
    _bind(conn, a, origin="inherit")
    _bind(conn, b, origin="inherit")
    tags, why = _resolve(conn)
    assert tags == "" and "--repo" in why and "edge" in why and "claude" in why


def test_parent_wins_over_the_session(conn):
    p = new_issue(conn, "부모", tags="repo:edge")
    i = new_issue(conn, "묶인 이슈", tags="repo:claude")
    _bind(conn, i)
    assert _resolve(conn, parent_id=p) == ("repo:edge", "")


def test_session_bound_to_an_untagged_issue_is_refused_with_the_keys(conn):
    i = new_issue(conn, "묶인 이슈")
    _bind(conn, i)
    tracker.bg_launch_add(conn, SID, via="launch")       # 발사 세션이 원장에 있어도 묶였으면 거절한다
    assert SID in tracker.owned_bg_ids(conn)
    tags, why = _resolve(conn, tags="x")
    assert tags == "x"
    assert "--repo" in why and "repo:" in why and f"#{i}" in why
    assert "저장소 키: " + " · ".join(config.MERGE_REPOS) in why
    assert "\n" not in why


def test_unbound_session_is_refused_but_a_batch_session_passes(conn):
    tags, why = _resolve(conn, tags="x")
    assert tags == "x" and "--repo" in why and "묶여 있지 않아" in why
    tracker.bg_launch_add(conn, SID, via="batch")
    assert _resolve(conn, tags="x") == ("x", "")


def test_web_form_and_human_terminal_are_unchanged(conn):
    i = new_issue(conn, "묶인 이슈", tags="repo:claude")
    _bind(conn, i)
    assert _resolve(conn, tags="x", cli=False) == ("x", "")       # 웹 폼 — 세션 승계도 거절도 없다
    assert _resolve(conn, tags="x", sid="") == ("x", "")          # 사람 터미널(세션 id 없음)


def test_single_registered_repo_passes_untagged(conn, monkeypatch):
    for key in list(config.MERGE_REPOS)[1:]:
        monkeypatch.delitem(config.MERGE_REPOS, key)
    i = new_issue(conn, "묶인 이슈")
    _bind(conn, i)
    assert _resolve(conn, tags="x") == ("x", "")


def test_bound_issues_public_name_keeps_the_old_one():
    import requirement
    assert requirement._bound_issues is requirement.bound_issues



def test_followup_of_a_tagged_issue_carries_the_repo(conn):
    """후속(`handle_handoff_api`)은 종전대로 `_strip_wait` 로 `repo:` 를 잇는다 — 바꾸지 않은 길의 회귀 그물."""
    import issues
    a = new_issue(conn, "원 이슈", tags="x,repo:claude")
    code, text = issues.handle_handoff_api(a, "잔여", "본문", launch="0")
    assert code == 200, text
    kid = int(text.splitlines()[0].split("#")[1].split(" ")[0])
    assert "repo:claude" in tracker.get(conn, kid)["tags"].split(",")
    assert repos.repo_key_for(conn, kid) == "claude"
