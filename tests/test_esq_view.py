"""`bin/esq-view` — 관제소 `/code` 렌더 링크(이슈 #371).

여기서 재는 건 셋이다: **워크트리도 메인과 같은 저장소로 풀리나**(공용 .git 을
봐야 한다), **ref 부재와 파일 부재를 갈라 말하나**(합치면 남의 저장소 ref 를 준
실수가 "미커밋인가 보다"로 읽힌다), **stdout 이 URL 한 줄이라는 계약을 지키나**
(`U=$(esq-view f)` 가 그대로 쓰이는 근거).
"""
import importlib.machinery
import importlib.util
import os
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
WD = os.path.dirname(HERE)
VIEW = os.path.join(WD, "bin", "esq-view")


@pytest.fixture
def mod():
    loader = importlib.machinery.SourceFileLoader("esq_view", VIEW)
    spec = importlib.util.spec_from_loader("esq_view", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


def _git(cwd, *a):
    subprocess.run(("git", "-C", cwd) + a, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch, mod):
    """등록된 저장소인 척하는 임시 git — 실제 저장소 상태에 안 기댄다."""
    r = tmp_path / "myrepo"
    r.mkdir()
    _git(str(r), "init", "-q", "-b", "main")
    _git(str(r), "config", "user.email", "t@t")
    _git(str(r), "config", "user.name", "t")
    (r / "doc.md").write_text("| a |\n|---|\n| 1 |\n", encoding="utf-8")
    (r / "sub").mkdir()
    (r / "sub" / "deep.md").write_text("x\n", encoding="utf-8")
    _git(str(r), "add", "-A")
    _git(str(r), "commit", "-qm", "init")
    monkeypatch.setattr(mod.config, "MERGE_REPOS", {"mine": {"path": str(r)}})
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example:8097")
    return r


def test_url_shape(repo, mod):
    url, warn = mod.resolve(str(repo / "doc.md"))
    assert url == "http://ops.example:8097/code/mine/main/blob/doc.md"
    assert warn == ""


def test_nested_path_keeps_slashes(repo, mod):
    url, _ = mod.resolve(str(repo / "sub" / "deep.md"))
    assert url.endswith("/blob/sub/deep.md")


def test_line_anchor(repo, mod):
    url, _ = mod.resolve(str(repo / "doc.md") + ":42")
    assert url.endswith("/blob/doc.md#L42")


def test_colon_in_name_is_not_a_line(repo, mod):
    """`:` 뒤가 숫자가 아니면 행 지정이 아니다 — 파일명의 일부다."""
    (repo / "a:b.md").write_text("x\n", encoding="utf-8")
    url, _ = mod.resolve(str(repo / "a:b.md"))
    assert "#L" not in url and "a%3Ab.md" in url


def test_worktree_resolves_to_same_repo_key(repo, mod, tmp_path):
    """워크트리는 자기 .git 이 파일이라 common-dir 로 메인을 찾아야 한다."""
    wt = tmp_path / "wt"
    _git(str(repo), "worktree", "add", "-q", "-b", "feat", str(wt))
    (wt / "only-here.md").write_text("y\n", encoding="utf-8")
    _git(str(wt), "add", "-A")
    _git(str(wt), "commit", "-qm", "feat")
    url, warn = mod.resolve(str(wt / "only-here.md"))
    assert "/code/mine/feat/blob/only-here.md" in url, url
    assert warn == ""


def test_repo_behind_a_symlink_still_resolves(repo, mod, tmp_path, monkeypatch):
    """저장소가 심링크 뒤에 있어도 경로가 어긋나지 않는다.

    path 는 realpath 인데 git 의 toplevel 은 심링크를 남길 수 있어, 둘을 안
    맞추면 relpath 가 `../..` 로 튄다."""
    link = tmp_path / "link-to-repo"
    link.symlink_to(repo)
    url, warn = mod.resolve(str(link / "sub" / "deep.md"))
    assert url.endswith("/code/mine/main/blob/sub/deep.md"), url
    assert warn == ""


def test_missing_ref_and_missing_file_are_told_apart(repo, mod):
    _, warn_ref = mod.resolve(str(repo / "doc.md"), "nosuchref")
    assert "ref 가 없다" in warn_ref
    (repo / "new.md").write_text("z\n", encoding="utf-8")
    _, warn_file = mod.resolve(str(repo / "new.md"))
    assert "아직 없는 파일" in warn_file


def test_unregistered_repo_refuses(tmp_path, monkeypatch, mod):
    r = tmp_path / "other"
    r.mkdir()
    _git(str(r), "init", "-q", "-b", "main")
    (r / "f.md").write_text("x\n", encoding="utf-8")
    monkeypatch.setattr(mod.config, "MERGE_REPOS", {"mine": {"path": "/nowhere"}})
    with pytest.raises(SystemExit) as e:
        mod.resolve(str(r / "f.md"))
    assert "등록되지 않은 저장소" in str(e.value)


@pytest.fixture
def gh_repo(tmp_path, monkeypatch, mod):
    """관제소 미등록 + origin 이 GitHub 인 저장소(개인 저장소 모양, 이슈 #977)."""
    r = tmp_path / "dk"
    r.mkdir()
    _git(str(r), "init", "-q", "-b", "main")
    _git(str(r), "config", "user.email", "t@t")
    _git(str(r), "config", "user.name", "t")
    _git(str(r), "remote", "add", "origin", "git@github.com:example-org/sample-repo.git")
    (r / "docs").mkdir()
    (r / "docs" / "a.md").write_text("x\n", encoding="utf-8")
    _git(str(r), "add", "-A")
    _git(str(r), "commit", "-qm", "init")
    _git(str(r), "update-ref", "refs/remotes/origin/main", "HEAD")  # push 된 척
    monkeypatch.setattr(mod.config, "MERGE_REPOS", {"mine": {"path": "/nowhere"}})
    return r


def test_unregistered_github_repo_falls_back_to_blob(gh_repo, mod):
    url, warn = mod.resolve(str(gh_repo / "docs" / "a.md") + ":3")
    assert url == "https://github.com/example-org/sample-repo/blob/main/docs/a.md#L3"
    assert warn == ""


def test_github_fallback_warns_until_pushed(gh_repo, mod):
    (gh_repo / "docs" / "b.md").write_text("y\n", encoding="utf-8")
    _git(str(gh_repo), "add", "-A")
    _git(str(gh_repo), "commit", "-qm", "b")  # 로컬 커밋만 — origin/main 은 앞 커밋
    _, warn = mod.resolve(str(gh_repo / "docs" / "b.md"))
    assert "push 전" in warn
    _, warn_ref = mod.resolve(str(gh_repo / "docs" / "a.md"), "feature")
    assert "GitHub" in warn_ref and "push 전" in warn_ref


def test_github_slug_parses_origin_forms(tmp_path, mod):
    for origin, want in (("https://github.com/o/r.git", "o/r"),
                         ("https://github.com/o/r", "o/r"),
                         ("ssh://git@github.com/o/r.git", "o/r"),
                         ("https://gitlab.com/o/r.git", ""),
                         ("https://github.com.evil.example/o/r.git", "")):
        r = tmp_path / f"s{abs(hash(origin))}"
        r.mkdir()
        _git(str(r), "init", "-q")
        _git(str(r), "remote", "add", "origin", origin)
        assert mod.github_slug(str(r)) == want, origin


def test_stdout_is_exactly_the_url(repo, mod, capsys):
    """계약: 경고는 stderr, stdout 은 URL 한 줄(`U=$(esq-view f)` 의 근거)."""
    assert mod.main([str(repo / "doc.md"), "--ref", "nosuchref"]) == 0
    cap = capsys.readouterr()
    assert len(cap.out.strip().split("\n")) == 1 and cap.out.startswith("http")
    assert "ref 가 없다" in cap.err and "http" not in cap.err


# 실제 실행 그물(`test_real_invocation_smoke` — 등록된 claude-home 행으로 이 저장소 파일 한 번)은 4단계 판 A 가
# 개인 쪽 `home/tests/test_home_merge_row.py` 로 옮겼고, P2(#1155 Task 11)가 그 파일과 함께 걷었다(실제 행은
# 라이브 등록 표에만 있다).
