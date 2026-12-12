"""claudedirs — 계정 문맥(이슈 #1163 Task 1). 세션을 읽고 다루는 루트와 발사 env 가 계정
디렉터리를 따라가고, 문맥이 없으면 오늘과 한 글자도 다르지 않다."""
import os
import threading

import pytest

import claude_run
import claudedirs
import peersock
import sessguard
import transcript


def test_no_context_is_today(monkeypatch):
    monkeypatch.delenv("WATCHDOG_CLAUDE_SESSIONS", raising=False)
    monkeypatch.delenv("WATCHDOG_CLAUDE_PROJECTS", raising=False)
    assert sessguard.root() == os.path.expanduser("~/.claude/sessions")
    assert peersock.root() == os.path.expanduser("~/.claude/sessions")
    assert transcript.projects_root() == os.path.expanduser("~/.claude/projects")
    argv, _ = claude_run.build_argv("p", 1, "/tmp")
    assert not any(a.startswith("CLAUDE_CONFIG_DIR=") for a in argv)      # 개인 모드 argv 그대로
    assert not any(a.startswith("CLAUDE_CONFIG_DIR=") for a in claude_run.stop_argv("8a384d01"))
    assert not any(a.startswith("CLAUDE_CONFIG_DIR=") for a in claude_run.agents_argv())
    assert claudedirs.current() is None
    assert claudedirs.sub("jobs") is None
    assert claudedirs.env_prefix() == []


def test_jobs_dir_honors_fixture(tmp_path):
    """conftest 의 autouse 픽스처가 `claude_run.JOBS_DIR` 을 바꿔치기한다 — 문맥이 없으면 그 값을 따른다."""
    assert claude_run.jobs_dir() == claude_run.JOBS_DIR == str(tmp_path / "jobs")


def test_account_context_redirects_roots(tmp_path, monkeypatch):
    for k in ("WATCHDOG_CLAUDE_SESSIONS", "WATCHDOG_CLAUDE_PROJECTS", "WATCHDOG_CLAUDE_JOBS"):
        monkeypatch.delenv(k, raising=False)
    d = str(tmp_path / "acc" / "config")
    with claudedirs.account(d):
        assert claudedirs.current() == d
        assert claudedirs.sub("sessions") == f"{d}/sessions"
        assert claudedirs.env_prefix() == [f"CLAUDE_CONFIG_DIR={d}"]
        assert sessguard.root() == f"{d}/sessions"
        assert peersock.root() == f"{d}/sessions"
        assert transcript.projects_root() == f"{d}/projects"
        assert claude_run.jobs_dir() == f"{d}/jobs"
        argv, _ = claude_run.build_argv("p", 1, "/tmp")
        assert argv[argv.index(claude_run.WRAPPER) - 1] == f"CLAUDE_CONFIG_DIR={d}"
        assert claude_run.stop_argv("8a384d01")[-4] == f"CLAUDE_CONFIG_DIR={d}"
        assert claude_run.agents_argv()[-4] == f"CLAUDE_CONFIG_DIR={d}"
        assert claude_run.agents_argv(include_ended=True)[-5] == f"CLAUDE_CONFIG_DIR={d}"
    assert claudedirs.current() is None


def test_env_override_beats_context(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(tmp_path / "fixed"))
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "fixedp"))
    monkeypatch.setenv("WATCHDOG_CLAUDE_JOBS", str(tmp_path / "fixedj"))
    with claudedirs.account(str(tmp_path / "c")):
        assert sessguard.root() == str(tmp_path / "fixed")
        assert peersock.root() == str(tmp_path / "fixed")
        assert transcript.projects_root() == str(tmp_path / "fixedp")
        assert claude_run.jobs_dir() == claude_run.JOBS_DIR


def test_none_context_changes_nothing(tmp_path):
    with claudedirs.account(str(tmp_path / "outer")):
        with claudedirs.account(None):
            assert claudedirs.current() == str(tmp_path / "outer")
    with claudedirs.account(None):
        assert claudedirs.current() is None


def test_nested_context_restores(tmp_path):
    a, b = str(tmp_path / "a"), str(tmp_path / "b")
    with claudedirs.account(a):
        with claudedirs.account(b):
            assert claudedirs.current() == b
        assert claudedirs.current() == a
    assert claudedirs.current() is None


def test_context_restored_on_exception(tmp_path):
    with pytest.raises(RuntimeError):
        with claudedirs.account(str(tmp_path / "x")):
            raise RuntimeError("boom")
    assert claudedirs.current() is None


@pytest.mark.parametrize("bad", ["/tmp/a b;rm", "rel/path", "", "/tmp/$(x)", "/tmp/a\n"])
def test_unsafe_dir_refused(bad):
    with pytest.raises(ValueError):
        with claudedirs.account(bad):
            pass
    assert claudedirs.current() is None


def test_context_is_thread_local(tmp_path):
    seen = []
    with claudedirs.account(str(tmp_path / "x")):
        t = threading.Thread(target=lambda: seen.append(claudedirs.current()))
        t.start()
        t.join()
    assert seen == [None]


def test_project_slug_is_claude_code_rule():
    """Claude Code 프로젝트 폴더 이름 — 영숫자 밖 글자를 모두 `-` 로(`~` 는 홈으로 편다)."""
    assert claudedirs.project_slug("/srv/u/git/EdgeSquare") == "-srv-u-git-EdgeSquare"
    assert claudedirs.project_slug("/srv/u/.claude") == "-srv-u--claude"
    assert claudedirs.project_slug("/a/b_c.d e") == "-a-b-c-d-e"
    assert claudedirs.project_slug("~/x") == claudedirs.project_slug(os.path.expanduser("~/x"))
