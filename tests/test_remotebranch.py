"""ref 전체 목록·팀원 판정·목록 소속 대조(이슈 #1374 Task 1 — spec 5.6, 결정 28·29·38·40).

지키는 것. ① 찾기 목록은 `gitlog.REV_RE` 거르기 앞의 ref 전부다 — 괄호 든 원격 이름이 빠지지 않는다.
② `REV_RE` 는 넓히지 않는다. 괄호 든 이름은 그 저장소 목록에 정확히 있을 때만 열리고, 목록에 없는
괄호·공백·`;`·`$(`·`..`·`-` 시작 이름은 모든 ref 화면에서 404 다. ③ base·diff `a`·`b` 자리는 지금
그대로 `_single_ref` 가 지킨다(`--output=<경로>` 사고 자리).
"""
import datetime
import os
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codecache  # noqa: E402
import codeview  # noqa: E402
import commits  # noqa: E402
import config  # noqa: E402
import gitlog  # noqa: E402
import helpers  # noqa: E402
import remotebranch  # noqa: E402

pytestmark = pytest.mark.usefixtures("code_server_base")

PAREN = "origin/for-kabangcard(SpringBoot3)"


def _names(rows):
    return [r.name for r in rows]


def _get(u):
    """`codeview.url` 이 지은 주소 하나를 `handle` 로 — 질의는 `parse_qs` 꼴로."""
    path, _sep, query = u.partition("?")
    return codeview.handle(path, urllib.parse.parse_qs(query))


@pytest.fixture
def paren_repo(tmp_path, monkeypatch):
    """팀원이 괄호 든 브랜치를 올리고 내가 받은 저장소. 반환: (pair, 그 브랜치 sha, develop sha)."""
    pair = helpers.remote_pair(tmp_path)
    sha = helpers.mate_push(pair, "for-kabangcard(SpringBoot3)", {"a.txt": "one\ntwo\n"}, "괄호 브랜치")
    helpers.git(pair.mine, "fetch", "-q", "origin")
    helpers.use_repo(monkeypatch, "edge", str(pair.mine))
    return pair, sha, helpers.git(pair.mine, "rev-parse", "origin/develop")


def test_all_refs_keeps_names_rev_re_rejects(tmp_path, monkeypatch):
    pair = helpers.remote_pair(tmp_path)
    helpers.mate_push(pair, "for-kabangcard(SpringBoot3)", {"a.txt": "1"}, "m")
    helpers.git(pair.mine, "fetch", "-q", "origin")
    helpers.use_repo(monkeypatch, "edge", str(pair.mine))
    rows = remotebranch.all_refs(config.merge_repo("edge"))
    names = _names(rows)
    assert "origin/for-kabangcard(SpringBoot3)" in names
    assert not gitlog.REV_RE.match("origin/for-kabangcard(SpringBoot3)")   # 넓히지 않았다
    assert "origin/HEAD" not in names and "origin" not in names           # symref 줄은 뺀다
    row = next(r for r in rows if r.name == PAREN)
    assert row.remote and row.short == "for-kabangcard(SpringBoot3)" and row.author == "팀원"
    assert row.subject == "m" and len(row.sha) == 40 and row.at
    local = next(r for r in rows if r.name == "develop")
    assert not local.remote and local.short == "develop"


def test_all_refs_is_memoised_until_invalidate(paren_repo, monkeypatch):
    pair, _sha, _dev = paren_repo
    spec = config.merge_repo("edge")
    first = remotebranch.all_refs(spec)
    helpers.mate_push(pair, "late", {"b.txt": "b"}, "늦게")
    helpers.git(pair.mine, "fetch", "-q", "origin")
    assert remotebranch.all_refs(spec) == first                 # 30초 메모
    remotebranch.invalidate(str(pair.mine))
    assert "origin/late" in _names(remotebranch.all_refs(spec))


def test_all_refs_failure_is_git_error(tmp_path):
    with pytest.raises(gitlog.GitError):
        remotebranch.all_refs({"path": str(tmp_path / "nope")})


def test_teammates_rule_28(tmp_path, monkeypatch):
    """작성자≠나, 같은 이름 로컬 없음, trunk 빠짐(결정 28)."""
    pair = helpers.remote_pair(tmp_path)
    helpers.mate_push(pair, "feat-a", {"a.txt": "a"}, "팀원 것")
    helpers.mate_push(pair, "feat-c", {"c.txt": "c"}, "로컬도 있는 것")
    helpers.mate_push(pair, "main", {"m.txt": "m"}, "trunk")
    helpers.git(pair.mine, "checkout", "-q", "-b", "mine-b", "origin/develop")
    (pair.mine / "b.txt").write_text("b")
    helpers.git(pair.mine, "add", "b.txt")
    helpers.git(pair.mine, "commit", "-q", "-m", "내 것")
    helpers.git(pair.mine, "push", "-q", "origin", "mine-b")
    helpers.git(pair.mine, "checkout", "-q", "develop")
    helpers.git(pair.mine, "branch", "-q", "-D", "mine-b")
    helpers.git(pair.mine, "fetch", "-q", "origin")
    helpers.git(pair.mine, "branch", "-q", "feat-c", "origin/feat-c")
    helpers.use_repo(monkeypatch, "edge", str(pair.mine))
    spec = config.merge_repo("edge")
    assert remotebranch.me(spec) == "나"
    assert _names(remotebranch.teammates(spec)) == ["origin/feat-a"]
    assert _names(remotebranch.mine_remote(spec)) == ["origin/mine-b"]
    rows = remotebranch.all_refs(spec)
    assert _names(remotebranch.teammates(spec, rows)) == ["origin/feat-a"]   # rows 를 넘겨도 같다
    # 결정 73: 같은 이름 로컬이 없는 origin/* — trunk 도 든다(기준 자신은 호출부가 거른다)
    assert remotebranch.is_remote_only(spec, "origin/feat-a")
    assert remotebranch.is_remote_only(spec, "origin/main")
    assert not remotebranch.is_remote_only(spec, "origin/feat-c")
    assert not remotebranch.is_remote_only(spec, "origin/develop")
    assert not remotebranch.is_remote_only(spec, "feat-c")
    assert not remotebranch.is_remote_only(spec, "origin/nope")


def test_me_empty_puts_every_remote_in_mine(tmp_path, monkeypatch):
    """`user.name` 을 못 읽으면 팀원으로 단정하지 않는다 — 모두 내 원격 쪽."""
    pair = helpers.remote_pair(tmp_path)
    helpers.mate_push(pair, "feat-a", {"a.txt": "a"}, "팀원 것")
    helpers.git(pair.mine, "fetch", "-q", "origin")
    helpers.use_repo(monkeypatch, "edge", str(pair.mine))
    monkeypatch.setattr(remotebranch, "me", lambda spec: "")
    spec = config.merge_repo("edge")
    assert remotebranch.teammates(spec) == []
    assert _names(remotebranch.mine_remote(spec)) == ["origin/feat-a"]


def test_me_failure_is_empty(tmp_path):
    assert remotebranch.me({"path": str(tmp_path / "nope")}) == ""


def test_me_and_common_dir_are_remembered(tmp_path, monkeypatch):
    """`user.name` 은 60초, git common dir 은 프로세스 동안 기억한다 — 같은 경로에 두 번째는 git 을 안 부른다
    (이슈 #20060 판 4). `reset_memos` 가 비운다."""
    pair = helpers.remote_pair(tmp_path)
    spec = {"path": str(pair.mine)}
    real, calls = gitlog._run, []
    monkeypatch.setattr(gitlog, "_run", lambda p, *a, **k: calls.append(a[:2]) or real(p, *a, **k))
    remotebranch.reset_memos()
    assert remotebranch.me(spec) == "나" and remotebranch.me(spec) == "나"
    gd = remotebranch._git_common_dir(spec["path"])
    assert gd and remotebranch._git_common_dir(spec["path"]) == gd
    assert calls == [("config", "user.name"), ("rev-parse", "--git-common-dir")]
    helpers.git(pair.mine, "config", "user.name", "다른 나")
    assert remotebranch.me(spec) == "나"                                        # 60초 안은 기억한 값
    t = remotebranch.time.monotonic() + remotebranch._ME_TTL_SEC + 1
    monkeypatch.setattr(remotebranch.time, "monotonic", lambda: t)
    assert remotebranch.me(spec) == "다른 나"
    remotebranch.reset_memos()
    assert remotebranch._git_common_dir(spec["path"]) == gd and calls[-1] == ("rev-parse", "--git-common-dir")


def test_me_does_not_remember_a_failed_read(tmp_path, monkeypatch):
    """`user.name` 을 못 읽으면(git rc≠0) 기억하지 않는다 — 다음 부름이 다시 묻고, 그 사이 정한 값을 바로 본다."""
    pair = helpers.remote_pair(tmp_path)
    spec = {"path": str(pair.mine)}
    helpers.git(pair.mine, "config", "--unset", "user.name")
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert remotebranch.me(spec) == ""
    helpers.git(pair.mine, "config", "user.name", "새 이름")
    assert remotebranch.me(spec) == "새 이름"


def _row(name, at):
    return remotebranch.RefRow(name=name, sha="0" * 40, at=at, subject="", author="팀원",
                               remote=True, short=name.split("/", 1)[1])


def test_sort_teammates_fresh_then_ahead_then_fetched():
    a = _row("origin/a", "2026-10-30T09:00:00")
    b = _row("origin/b", "2026-10-30T11:00:00")
    c = _row("origin/c", "2026-10-29T08:00:00")
    d = _row("origin/d", "2026-10-30T10:00:00")
    e = _row("origin/e", "2026-10-28T10:00:00")
    got = remotebranch.sort_teammates(
        [a, b, c, d, e], fresh={"origin/c"}, ahead={"origin/a", "origin/e"},
        fetched={"origin/e": "2026-10-30T12:00:00", "origin/d": "2026-10-30T08:00:00"})
    # c(방금 받음) → e·a(본 뒤 올라옴, 받은 시각 e 12:00 > a 커밋 09:00) → b(11:00) · d(받음 08:00)
    assert _names(got) == ["origin/c", "origin/e", "origin/a", "origin/b", "origin/d"]


def test_fetched_at_reads_fetch_reflog_else_empty(paren_repo):
    pair, _sha, _dev = paren_repo
    spec = config.merge_repo("edge")
    got = remotebranch.fetched_at(spec, PAREN)
    assert got and datetime.datetime.fromisoformat(got)                 # 로컬 iso 초
    assert len(got) == len("2026-10-30T09:13:00")
    assert remotebranch.fetched_at(spec, "origin/develop") == ""        # push 로 생긴 ref — fetch 항목 없음
    assert remotebranch.fetched_at(spec, "origin/nope(1)") == ""        # 목록 밖은 파일을 열지 않는다
    log = pair.mine / ".git" / "logs" / "refs" / "remotes" / "origin" / "for-kabangcard(SpringBoot3)"
    assert log.is_file()
    log.unlink()
    assert remotebranch.fetched_at(spec, PAREN) == ""


def test_when_today_yesterday_and_date():
    now = datetime.datetime(2026, 10, 30, 12, 0)
    assert remotebranch.when("2026-10-30T09:13:00", now=now) == "오늘 09:13"
    assert remotebranch.when("2026-10-29T23:59:00", now=now) == "어제 23:59"
    assert remotebranch.when("2026-10-21T08:00:00", now=now) == "10-21 08:00"
    assert remotebranch.when("2025-12-30T11:10:00", now=now) == "2025-12-30 11:10"
    assert remotebranch.when("모름", now=now) == "모름"


def test_hand_values_live_in_one_place():
    """spec 5.8 손맛 값 — 이름과 시작값."""
    want = {"FIND_DELAY_MS": 0, "FILE_FIND_DELAY_MS": 150, "FILE_FIND_MIN": 2, "FILE_FIND_ROWS": 8,
            "OPEN_ROWS": 5, "FIND_OPEN_ROWS": 8, "COMMIT_ROWS": 5, "FIND_OTHER_MAX": 60,
            "LIST_FILTER_MIN": 20, "DONE_HOLD_MS": 1000, "STALE_SEC": 600, "SEEN_HISTORY": 20,
            "COUNTS_MAX": 500, "LSREMOTE_TTL": 60, "FILES_MAX": 300, "POLL_MS": 1000, "FOLD_OTHER": 15}
    assert {k: getattr(remotebranch, k) for k in want} == want
    assert remotebranch.TRUNKS == ("main", "master", "develop", "HEAD")
    assert codeview.LANDING_OPEN_ROWS == remotebranch.OPEN_ROWS


BAD = ["origin/x(y) z", "a;b", "$(id)", "a..b", "-x", "--output=/tmp/p", "origin/nope(1)"]


@pytest.mark.parametrize("bad", BAD)
def test_unlisted_specials_are_404_on_every_ref_screen(bad, paren_repo, tmp_path):
    _pair, _sha, dev = paren_repo
    for action, sub, params in (("changes", "", {}), ("tree", "", {}), ("blob", "a.txt", {}),
                                ("diff", "a.txt", {"a": dev})):
        r = _get(codeview.url("edge", bad, action, sub, **params))
        assert r.code == 404, (bad, action)
        assert "허용되지 않는 ref" in r.body or "해석 안 됨" in r.body, (bad, action)
    assert codeview.handle("/code", {"repo": ["edge"], "ref": [bad]}).code == 404
    code, _body = gitlog.render_page("edge", bad)
    assert code == 404


@pytest.mark.parametrize("bad", ["origin/x(y) z", "a;b", "$(id)", "a..b", "-x", "--output=/tmp/p", "브랜치"])
def test_names_outside_paren_shape_never_list_refs(bad, paren_repo, monkeypatch):
    """괄호 말고 다른 글자가 든 이름은 목록을 읽지도 않는다 — 「규약 밖이면 git 0회」 그물
    (`test_gitlog.test_bad_rev_never_calls_git`·`test_codeview.test_bad_ref_is_404_without_any_process`)이
    그대로 선다."""
    def boom(spec):
        raise AssertionError("목록을 읽었다: " + bad)
    monkeypatch.setattr(remotebranch, "all_refs", boom)
    assert remotebranch.listed(config.merge_repo("edge"), bad) is False


def test_listed_requires_exact_name(paren_repo):
    spec = config.merge_repo("edge")
    assert remotebranch.listed(spec, PAREN)
    assert not remotebranch.listed(spec, PAREN.upper())
    assert not remotebranch.listed(spec, "for-kabangcard(SpringBoot3)")    # 짧은 이름은 목록의 값이 아니다
    assert not remotebranch.listed(spec, PAREN + " ")
    assert not remotebranch.listed({"path": "/nonexistent/x"}, PAREN)       # 목록 실패는 닫힌다


def test_listed_paren_name_opens_changes_tree_blob_diff_and_git(paren_repo):
    _pair, sha, dev = paren_repo
    r = _get(codeview.url("edge", PAREN, "changes"))
    assert r.code == 200 and "a.txt" in r.body
    r = _get(codeview.url("edge", PAREN, "tree"))
    assert r.code == 200 and "a.txt" in r.body
    r = _get(codeview.url("edge", PAREN, "blob", "a.txt"))
    assert r.code == 200 and "two" in r.body
    r = _get(codeview.url("edge", PAREN, "diff", "a.txt", a=dev))
    assert r.code == 200 and "two" in r.body
    code, body = gitlog.render_page("edge", PAREN)
    assert code == 200 and "괄호 브랜치" in body
    code, body = gitlog.render_page("edge", sha)
    assert code == 200 and "괄호 브랜치" in body
    # 랜딩 Enter — 목록에 있는 괄호 이름이면 변경 화면으로 302
    r = codeview.handle("/code", {"repo": ["edge"], "ref": [PAREN]})
    assert r.code == 302
    assert dict(r.headers)["Location"] == codeview.url("edge", PAREN, "changes")


def test_listed_name_with_slash_and_parens_roundtrips_url(tmp_path, monkeypatch):
    """Review Focus 1 — `/` 와 괄호가 함께 든 이름이 주소를 지나 같은 이름으로 돌아온다."""
    url = codeview.url("edge", "origin/feature/x(y)", "changes")
    assert codeview.parse(url)[1] == "origin/feature/x(y)" and "%28" in url
    pair = helpers.remote_pair(tmp_path)
    helpers.mate_push(pair, "feature/x(y)", {"f.txt": "f"}, "슬래시와 괄호")
    helpers.git(pair.mine, "fetch", "-q", "origin")
    helpers.use_repo(monkeypatch, "edge", str(pair.mine))
    r = _get(url)
    assert r.code == 200 and "f.txt" in r.body


def test_base_param_still_rev_re_guarded(paren_repo, tmp_path):
    """괄호 이름 ref 화면이어도 `base` 는 `_single_ref` 가 지킨다 — git 0회 경고(지금 그대로). 괄호 이름은 원격에만 있는
    브랜치라 Task 8 부터 원격 브랜치 변경 화면이 받고, 그 화면의 경고 글은 결정 39 낱말(「기준」)이다."""
    probe = tmp_path / "injected"
    for bad in (f"--output={probe}", "a..b", "-rf", "HEAD;ls", "origin/for-kabangcard(SpringBoot3)"):
        r = _get(codeview.url("edge", PAREN, "changes", base=bad))
        assert r.code == 200, bad
        assert "견줄 기준을 받지 않았다" in r.body, bad
    assert not probe.exists()
    _pair, _sha, dev = paren_repo
    # diff 의 a 도 그대로 단일형만 — 괄호 이름은 sha 로 싣는다
    assert _get(codeview.url("edge", "develop", "diff", "a.txt", a=PAREN)).code == 404


def test_changed_scope_ref_accepts_listed_paren_name(paren_repo, monkeypatch):
    """검색 화면 `ch=` 변경분 스코프 — ref 가 괄호 이름이어도 스코프가 선다."""
    seen = {}
    monkeypatch.setattr(codecache, "grep",
                        lambda s, q, **kw: seen.update(kw) or codecache.GrepResult([], False))
    r = _get(codeview.url("edge", PAREN, "hits", q="two", ch="develop"))
    assert r.code == 200
    assert seen.get("files") == ["a.txt"]


def test_changed_scope_base_still_guarded_for_paren_ref(paren_repo, monkeypatch, tmp_path):
    probe = tmp_path / "injected"
    seen = {}
    monkeypatch.setattr(codecache, "grep",
                        lambda s, q, **kw: seen.update(kw) or codecache.GrepResult([], False))
    r = _get(codeview.url("edge", PAREN, "hits", q="two", ch=f"--output={probe}"))
    assert r.code == 200 and "변경분 스코프를 적용하지 못했다" in r.body
    assert seen.get("files") is None and not probe.exists()


def test_commit_card_links_listed_paren_branch(paren_repo):
    """이슈 커밋 카드의 브랜치 칸 — 목록에 있는 괄호 이름이면 코드 탐색으로 건다(`commits.py`)."""
    _pair, sha, _dev = paren_repo
    gh = config.MERGE_REPOS["edge"]["github"]
    got = commits.row_parts({"sha": sha, "gh_repo": gh, "branch": PAREN})
    assert codeview.url("edge", PAREN) in got["branch"]
    got = commits.row_parts({"sha": sha, "gh_repo": gh, "branch": "origin/nope(1)"})
    assert "<a " not in got["branch"]
