"""`/o/<슬러그>` 열기 링크 — 슬러그 해석과 URL 조립.

지키는 것 둘. ① **경로는 입력에서 오지 않는다**: 슬러그가 규약을 벗어나면
워크트리 목록을 아예 안 본다(그 목록이 유일한 경로 출처다). ② **모호하면
안 연다**: 이름이 겹칠 때 아무거나 열면 사람이 엉뚱한 워크트리를 자기 것으로
믿는다 — 그 오해는 커밋이 딴 데 떨어질 때까지 안 드러난다.
"""
import os
import shutil
import subprocess
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from helpers import LiveConsole  # noqa: E402

import codeopen  # noqa: E402
import config  # noqa: E402

# code-server 링크를 재는 파일 — 사이트 설정 없는 스위트(이슈 #1050)에서 주소를 세운다.
pytestmark = pytest.mark.usefixtures("code_server_base")

BAD_SLUGS = [
    "", "..", "../..", "a/b", "/etc", "x" * 65, "a b", "a\tb", "a\nb",
    "javascript:alert(1)", "http://evil.example", "//evil.example",
    "%2e%2e", "a?b", "a#b", "a&b=1", "슬러그",
]


@pytest.mark.parametrize("slug", BAD_SLUGS)
def test_bad_slug_never_reads_worktree_list(slug, monkeypatch):
    """규약 밖 슬러그는 목록을 보기도 전에 떨어진다."""
    def _boom(*a, **k):
        raise AssertionError(f"규약 밖 슬러그가 목록까지 갔다: {slug!r}")
    monkeypatch.setattr(codeopen, "worktree_map", _boom)
    assert codeopen.resolve(slug) == (None, [])
    assert codeopen.open_url(slug) == (None, [])


def _map(monkeypatch, mapping):
    monkeypatch.setattr(codeopen, "worktree_map", lambda repos=None: mapping)


def test_exact_hit(monkeypatch):
    _map(monkeypatch, {"w06": ["/srv/u/git/E/.worktrees/w06"]})
    assert codeopen.resolve("w06") == ("/srv/u/git/E/.worktrees/w06", [])


def test_unique_prefix_resolves(monkeypatch):
    """`bin/wt` 와 같은 규약 — 접두가 유일하면 푼다."""
    _map(monkeypatch, {"i151-msgif-studio-gui": ["/wt/i151"], "latest-develop": ["/wt/ld"]})
    assert codeopen.resolve("i151") == ("/wt/i151", [])


def test_ambiguous_prefix_refuses_and_lists(monkeypatch):
    _map(monkeypatch, {"i151-a": ["/wt/a"], "i151-b": ["/wt/b"], "other": ["/wt/o"]})
    path, cands = codeopen.resolve("i151")
    assert path is None
    assert cands == ["i151-a", "i151-b"]


def test_same_name_in_two_repos_refuses(monkeypatch):
    """저장소가 둘인데 워크트리 이름이 같으면 이름만으론 못 가른다."""
    _map(monkeypatch, {"develop": ["/a/develop", "/b/develop"]})
    assert codeopen.resolve("develop") == (None, ["develop"])


def test_prefix_hitting_ambiguous_key_refuses(monkeypatch):
    """접두가 유일해도 그 키 자체가 여러 경로면 안 연다."""
    _map(monkeypatch, {"develop": ["/a/develop", "/b/develop"]})
    assert codeopen.resolve("dev") == (None, ["develop"])


def test_unknown_slug(monkeypatch):
    _map(monkeypatch, {"w06": ["/wt/w06"]})
    assert codeopen.resolve("zzz") == (None, [])


def test_url_is_https_and_quotes_path(monkeypatch):
    monkeypatch.setattr(config, "CODE_SERVER_BASE", "https://192.0.2.1:8443")
    url = codeopen.url_for("/srv/u/my repo/a&b")
    assert url.startswith("https://192.0.2.1:8443/?folder=")
    # 경로는 쿼리 값이라 통째로 인코딩된다 — 안 하면 `&` 가 파라미터 경계가 된다.
    assert "my+repo" in url or "my%20repo" in url
    assert "a%26b" in url
    assert url.count("?") == 1


def test_open_url_composes(monkeypatch):
    monkeypatch.setattr(config, "CODE_SERVER_BASE", "https://h:8443")
    _map(monkeypatch, {"w06": ["/wt/w06"]})
    url, cands = codeopen.open_url("w06")
    assert url == "https://h:8443/?folder=%2Fwt%2Fw06"
    assert cands == []


def test_worktree_map_reads_git(tmp_path, monkeypatch):
    """진짜 `git worktree list` 를 파싱한다 — 형식이 바뀌면 여기서 깨져야 한다."""
    repo = tmp_path / "myrepo"
    repo.mkdir()
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    def git(*args, cwd=repo):
        subprocess.run(["git", *args], cwd=str(cwd), env=env, check=True,
                       capture_output=True)
    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "init")
    git("worktree", "add", "-q", "-b", "wt-a", str(repo / ".worktrees" / "wt-a"))
    m = codeopen.worktree_map([str(repo)])
    assert m["myrepo"] == [str(repo)]
    assert m["wt-a"] == [str(repo / ".worktrees" / "wt-a")]


def test_missing_repo_is_skipped(tmp_path):
    """없는 저장소는 조용히 빠진다 — 목록 하나가 죽어도 나머지는 열린다."""
    assert codeopen.worktree_map([str(tmp_path / "nope")]) == {}


def test_repo_allowlist_comes_from_config():
    """허용목록이 config 에 있고 확장된 절대경로다(입력이 아니라는 뜻). 사이트 설정이 없으면 빈
    목록이다(이슈 #1050) — env·site.toml 에서 값을 받는 규칙은 `test_site.py` 가 잰다."""
    assert isinstance(config.CODE_OPEN_REPOS, tuple)
    assert all(p.startswith("/") for p in config.CODE_OPEN_REPOS)


def _make_repo(root, name, worktrees=()):
    """커밋 1개 + 워크트리 N개를 가진 진짜 저장소를 만든다."""
    repo = root / name
    repo.mkdir(parents=True)
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    def git(*args):
        subprocess.run(["git", *args], cwd=str(repo), env=env, check=True,
                       capture_output=True)
    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "init")
    for w in worktrees:
        git("worktree", "add", "-q", "-b", w, str(repo / ".worktrees" / w))
    return repo


def test_stale_worktree_is_not_offered(tmp_path):
    """`git worktree remove` 없이 지운 워크트리는 열리지 않는다.

    `git worktree list` 는 그 항목을 `prunable` 로 계속 내므로, 존재 확인이
    없으면 302 가 나가고 사람은 '열렸다'고 믿는다(리뷰 Important)."""
    repo = _make_repo(tmp_path, "r", ["gone", "alive"])
    shutil.rmtree(repo / ".worktrees" / "gone")
    m = codeopen.worktree_map([str(repo)])
    assert "alive" in m
    assert "gone" not in m
    assert codeopen.resolve("gone", [str(repo)]) == (None, [])
    # 접두로도 새지 않는다 — 유일 접두였다면 그대로 열렸을 자리다.
    assert codeopen.resolve("go", [str(repo)]) == (None, [])


def test_default_repos_come_from_config(tmp_path, monkeypatch):
    """`repos` 를 안 주는 프로덕션 경로(`console` → `open_url(slug)`)를 지난다.

    이 그물이 없으면 `_repos()` 를 `return tuple()` 로 바꿔도(= 모든
    `/o/<슬러그>` 가 404 가 되는 기능 정지) 나머지 전부가 초록이다(리뷰 Important)."""
    repo = _make_repo(tmp_path, "wired", ["wt-x"])
    monkeypatch.setattr(config, "CODE_OPEN_REPOS",
                        (str(repo), str(tmp_path / "없는저장소")))
    monkeypatch.setattr(config, "CODE_SERVER_BASE", "https://h:8443")
    # 인자 없이 — 허용목록은 config 에서 와야 한다
    assert codeopen.resolve("wt-x")[0] == str(repo / ".worktrees" / "wt-x")
    url, _ = codeopen.open_url("wired")
    assert url == "https://h:8443/?folder=" + urllib.parse.quote(str(repo), safe="")


def test_missing_repo_in_config_is_skipped(tmp_path, monkeypatch):
    """허용목록의 저장소 하나가 없어도 나머지는 열린다(`_repos` 의 isdir 필터)."""
    repo = _make_repo(tmp_path, "ok", ["wt-y"])
    monkeypatch.setattr(config, "CODE_OPEN_REPOS",
                        (str(tmp_path / "nope"), str(repo)))
    assert codeopen.resolve("wt-y")[0] == str(repo / ".worktrees" / "wt-y")


def test_git_failure_discards_partial_output(tmp_path, monkeypatch):
    """0 아닌 종료코드는 **stdout 이 있어도** 버린다.

    실패한 git 은 보통 stdout 이 비어서, 이 가드를 지워도 다른 테스트는 전부
    초록이다(리뷰 후 실측) — 그래서 실패코드와 내용을 함께 주입해 가드를 직접
    겨눈다. 실제 `git worktree list` 파싱은 `test_worktree_map_reads_git` 이 잰다."""
    real = tmp_path / "real"
    real.mkdir()

    class _R:
        returncode = 1
        stdout = f"worktree {real}\n"
        stderr = ""

    monkeypatch.setattr(codeopen.subprocess, "run", lambda *a, **k: _R())
    assert codeopen.worktree_map(["/anything"]) == {}


# ---- 라우트를 지나가며 재는 그물 (`do_GET` 분기·unquote·302 헤더) ----

def test_route_redirects(monkeypatch):
    import console
    monkeypatch.setattr(config, "CODE_SERVER_BASE", "https://h:8443")
    monkeypatch.setattr(codeopen, "worktree_map", lambda repos=None: {"w06": ["/wt/w06"]})
    with LiveConsole() as c:
        code, loc, _ = c.get_raw("/o/w06")
    assert code == 302
    assert loc == "https://h:8443/?folder=%2Fwt%2Fw06"


def test_route_percent_encoded_traversal_is_404(monkeypatch):
    """`%2e%2e%2f` 는 unquote 뒤 `../` 이 된다 — 슬러그 규약이 그걸 떨어뜨린다.

    라우트를 지나가야 재진다: unquote 를 슬러그 검사 **뒤**로 옮기면 모듈
    단위 그물은 전부 초록인 채로 여기만 깨진다."""
    import console
    monkeypatch.setattr(codeopen, "worktree_map",
                        lambda repos=None: {"w06": ["/wt/w06"]})
    with LiveConsole() as c:
        code, loc, body = c.get_raw("/o/%2e%2e%2fetc")
    assert code == 404
    assert not loc
    assert "그런 워크트리가 없다" in body


def test_route_unknown_is_404(monkeypatch):
    import console
    monkeypatch.setattr(codeopen, "worktree_map", lambda repos=None: {"w06": ["/wt/w06"]})
    with LiveConsole() as c:
        code, loc, body = c.get_raw("/o/zzz")
    assert code == 404 and not loc


def test_route_ambiguous_lists_candidates(monkeypatch):
    import console
    monkeypatch.setattr(codeopen, "worktree_map",
                        lambda repos=None: {"i1-a": ["/a"], "i1-b": ["/b"]})
    with LiveConsole() as c:
        code, loc, body = c.get_raw("/o/i1")
    assert code == 404 and not loc
    assert "i1-a" in body and "i1-b" in body


def test_branch_map_pairs_branch_with_worktree(tmp_path):
    repo = _make_repo(tmp_path, "r1", worktrees=("wt-a",))
    m = codeopen.branch_map([str(repo)])
    assert m["main"] == [str(repo)]
    assert m["wt-a"] == [str(repo / ".worktrees" / "wt-a")]


def test_branch_map_skips_detached_and_missing_dir(tmp_path):
    repo = _make_repo(tmp_path, "r2", worktrees=("wt-b",))
    subprocess.run(["git", "worktree", "add", "-q", "--detach", str(repo / ".worktrees" / "det")],
                   cwd=str(repo), check=True, capture_output=True)
    shutil.rmtree(repo / ".worktrees" / "wt-b")
    m = codeopen.branch_map([str(repo)])
    assert "wt-b" not in m and not any(str(repo / ".worktrees" / "det") in v for v in m.values())
    assert m["main"] == [str(repo)]
