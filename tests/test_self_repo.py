"""관제소 위치 독립화(이슈 #2294 판 A 작업 2, spec 3.3) — `config.SELF_REPO`·`config.PERSONAL_SRC`.

`SELF_REPO` 는 관제소 트리(`CLI_ROOT`)가 어느 등록 저장소의 어디에 있나다 — (저장소 키, 레포 뿌리에서 관제소
디렉터리까지의 접두). 등록 경로와 글자로 대지 않고 git 공통 디렉터리로 댄다: claude-home 워크트리
(`.claude/worktrees/<이름>/tools/watchdog`)에서 돌아도 같은 저장소다. 못 찾으면 `("", "")`.

`PERSONAL_SRC` 는 개인 묶음 자리다 — env `WATCHDOG_PERSONAL_SRC` → site `[paths] personal_src` → 형제
`watchdog-personal`(디렉터리가 있을 때만) → 빈 값.

가짜 저장소는 모두 `tmp_path` 아래다. 라이브 등록 DB 를 읽지 않는다(행은 인자로 준다)."""
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main"]


def _git_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args):
    subprocess.run(_GIT + list(args), cwd=str(cwd), env=_git_env(), check=True,
                   capture_output=True, text=True)


def _repo(root, sub):
    """`root` 에 저장소를 만들고 `sub`(빈 값이면 뿌리)에 관제소 흉내 파일 하나를 커밋한다."""
    wd = root / sub if sub else root
    wd.mkdir(parents=True, exist_ok=True)
    (wd / "config.py").write_text("# 가짜\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "c")
    return wd


@pytest.fixture
def home(tmp_path):
    """claude-home 흉내 — `tools/watchdog` 하위에 관제소, 그리고 `.claude/worktrees/w1` 워크트리 하나."""
    root = tmp_path / "chome"
    _repo(root, "tools/watchdog")
    _git(root, "worktree", "add", "-q", str(root / ".claude" / "worktrees" / "w1"), "-b", "w1")
    return root


def test_self_repo_subdir(home):
    rows = [{"key": "edge", "path": str(home.parent / "nope")}, {"key": "claude", "path": str(home)}]
    assert config.self_repo(str(home / "tools" / "watchdog"), rows) == ("claude", "tools/watchdog")


def test_self_repo_from_worktree(home):
    """워크트리의 관제소도 같은 저장소다 — 등록 경로(메인 체크아웃)와 글자가 달라도 공통 디렉터리가 같다."""
    rows = [{"key": "claude", "path": str(home)}]
    wt = home / ".claude" / "worktrees" / "w1" / "tools" / "watchdog"
    assert config.self_repo(str(wt), rows) == ("claude", "tools/watchdog")


def test_self_repo_accepts_merge_repos_mapping(home):
    """`MERGE_REPOS` 꼴(키 → 명세 사전, `path` 칸)도 받는다."""
    repos = {"edge": {"path": "/nonexistent/x"}, "claude": {"path": str(home)}}
    assert config.self_repo(str(home / "tools" / "watchdog"), repos) == ("claude", "tools/watchdog")


def test_self_repo_root(tmp_path):
    """관제소가 레포 뿌리인 저장소(전환 뒤 `~/git/watchdog`)면 접두는 빈 값이다."""
    wd = _repo(tmp_path / "watchdog", "")
    rows = [{"key": "claude", "path": str(tmp_path / "nope")}, {"key": "watchdog", "path": str(wd)}]
    assert config.self_repo(str(wd), rows) == ("watchdog", "")


def test_self_repo_unregistered(home, tmp_path):
    """git 저장소이긴 한데 등록에 없으면 `("", "")`."""
    other = _repo(tmp_path / "other", "")
    assert config.self_repo(str(home / "tools" / "watchdog"), [{"key": "x", "path": str(other)}]) == ("", "")
    assert config.self_repo(str(home / "tools" / "watchdog"), []) == ("", "")


def test_self_repo_not_git(tmp_path, monkeypatch):
    """git 밖(발행 트리를 푼 자리 등)이면 `("", "")` — 예외를 올리지 않는다."""
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    assert config.self_repo(str(plain), [{"key": "claude", "path": str(plain)}]) == ("", "")
    assert config.self_repo(str(tmp_path / "missing"), [{"key": "claude", "path": str(plain)}]) == ("", "")


def test_self_repo_expands_home(home, monkeypatch):
    """`CLI_ROOT` 는 site `cli_bin` 글자 그대로라 `~` 가 붙어 온다 — 펴서 잰다."""
    monkeypatch.setenv("HOME", str(home.parent))
    rows = [{"key": "claude", "path": "~/chome"}]
    assert config.self_repo("~/chome/tools/watchdog", rows) == ("claude", "tools/watchdog")


def test_self_repo_ignores_inherited_git_dir(home, tmp_path, monkeypatch):
    """git 훅 안에서 불리면 `GIT_DIR` 이 물려 온다 — 그 값이 `-C` 자리를 덮지 않게 한다."""
    other = _repo(tmp_path / "other", "")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    rows = [{"key": "other", "path": str(other)}, {"key": "claude", "path": str(home)}]
    assert config.self_repo(str(home / "tools" / "watchdog"), rows) == ("claude", "tools/watchdog")


def test_SELF_REPO_follows_cli_root_not_wd_dir(home, monkeypatch):
    """배포 사본에서 돌아도 `CLI_ROOT` 가 원본 트리를 가리키므로 값이 같다 — 계산은 `WD_DIR`
    가 아니라 `CLI_ROOT` 와 등록 행(`MERGE_REPOS`)을 쓴다. 이 시험의 `WD_DIR` 은 가짜 저장소 밖이다."""
    monkeypatch.setattr(config, "CLI_ROOT", str(home / "tools" / "watchdog"))
    monkeypatch.setattr(config, "MERGE_REPOS", {"claude": {"path": str(home)}})
    assert not str(config.WD_DIR).startswith(str(home))
    assert config._measure_self_repo() == ("claude", "tools/watchdog")
    monkeypatch.setattr(config, "MERGE_REPOS", {"edge": {"path": "/nonexistent/x"}})
    assert config._measure_self_repo() == ("", "")


def _unstub_self_repo(monkeypatch, home, repos):
    """conftest 가 세운 `SELF_REPO` 를 걷어 진짜 지연 접근(`__getattr__`)이 돌게 하고, 재는 횟수를 센다."""
    monkeypatch.delitem(config.__dict__, "SELF_REPO", raising=False)
    monkeypatch.setattr(config, "CLI_ROOT", str(home / "tools" / "watchdog"))
    monkeypatch.setattr(config, "MERGE_REPOS", repos)
    calls = []
    real = config._measure_self_repo
    monkeypatch.setattr(config, "_measure_self_repo", lambda: calls.append(1) or real())
    return calls


def test_SELF_REPO_module_value_is_measured_once(home, monkeypatch):
    """모듈 값 `config.SELF_REPO` 는 첫 읽기 때 `self_repo(CLI_ROOT, MERGE_REPOS)` 로 재고, 그 뒤로는 꽂힌 값이다."""
    calls = _unstub_self_repo(monkeypatch, home, {"claude": {"path": str(home)}})
    assert "SELF_REPO" not in config.__dict__
    assert config.SELF_REPO == ("claude", "tools/watchdog")
    assert config.__dict__["SELF_REPO"] == ("claude", "tools/watchdog")
    assert config.SELF_REPO == ("claude", "tools/watchdog")
    assert len(calls) == 1


def test_SELF_REPO_empty_result_is_not_pinned(home, monkeypatch):
    """등록 표는 읽혔는데 맞는 행이 없으면(또는 git 이 실패하면) `("", "")` 를 꽂지 않는다 — 꽂으면 재시작까지 포털 마크가
    `repo:` 태그를 잃고 `/docs` 원문 링크가 빠진다(전체 리뷰 Important). 행이 생기면 다음 읽기가 재어 꽂는다."""
    repos = {"edge": {"path": "/nonexistent/x"}}
    calls = _unstub_self_repo(monkeypatch, home, repos)
    assert config.SELF_REPO == ("", "")
    assert "SELF_REPO" not in config.__dict__
    assert config.SELF_REPO == ("", "") and len(calls) == 2
    repos["claude"] = {"path": str(home)}
    assert config.SELF_REPO == ("claude", "tools/watchdog")
    assert config.__dict__["SELF_REPO"] == ("claude", "tools/watchdog") and len(calls) == 3


def test_repos_reload_drops_pinned_SELF_REPO(home, monkeypatch):
    """등록이 바뀌면(`repos_reload()`) 꽂힌 `SELF_REPO` 도 버린다 — 다음 읽기가 새 등록으로 다시 잰다."""
    calls = _unstub_self_repo(monkeypatch, home, {"claude": {"path": str(home)}})
    assert config.SELF_REPO == ("claude", "tools/watchdog") and "SELF_REPO" in config.__dict__
    config.repos_reload()
    assert "SELF_REPO" not in config.__dict__
    assert config.SELF_REPO == ("claude", "tools/watchdog") and len(calls) == 2


def test_SELF_REPO_not_pinned_when_registry_unread(home, monkeypatch):
    """등록 표를 못 읽은 조립(지연 사전이 꽂지 않은 판)으로 잰 값은 꽂지 않는다 — 다음 읽기가 다시 잰다."""
    monkeypatch.setattr(config, "_assemble", lambda: ({}, True))
    calls = _unstub_self_repo(monkeypatch, home, config._ReposView())
    assert config.SELF_REPO == ("", "")
    assert "SELF_REPO" not in config.__dict__
    assert config.SELF_REPO == ("", "") and len(calls) == 2
    # 등록 표가 읽히면 그때 재어 꽂는다
    monkeypatch.setattr(config, "_assemble", lambda: ({"claude": {"path": str(home)}}, False))
    assert config.SELF_REPO == ("claude", "tools/watchdog")
    assert config.__dict__["SELF_REPO"] == ("claude", "tools/watchdog") and len(calls) == 3


# ── PERSONAL_SRC ────────────────────────────────────────────────────────────

def _clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env.update(extra)
    return env


def _personal(tmp_path, wd, **extra):
    """새 프로세스에서 `config.personal_src(wd)` 와 `config.PERSONAL_SRC` — site 값은 import 때 정해진다."""
    code = ("import json, sys, config\n"
            "print(json.dumps([config.personal_src(sys.argv[1]), config.PERSONAL_SRC]))\n")
    extra.setdefault("WATCHDOG_SITE", str(tmp_path / "none.toml"))
    p = subprocess.run([sys.executable, "-c", code, str(wd)], cwd=WD, env=_clean_env(HOME=str(tmp_path), **extra),
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


@pytest.fixture
def tree(tmp_path):
    """`<tmp>/tools/watchdog` 와 그 형제 `watchdog-personal`."""
    wd = tmp_path / "tools" / "watchdog"
    wd.mkdir(parents=True)
    (tmp_path / "tools" / "watchdog-personal").mkdir()
    return wd


def test_personal_src_env_first(tmp_path, tree):
    site = tmp_path / "site.toml"
    site.write_text(f'[paths]\npersonal_src = "{tmp_path}/from-site"\n', encoding="utf-8")
    got, const = _personal(tmp_path, tree, WATCHDOG_PERSONAL_SRC="~/from-env", WATCHDOG_SITE=str(site))
    assert got == str(tmp_path / "from-env")
    assert const == got                   # 모듈 상수도 env 를 먼저 본다


def test_personal_src_site(tmp_path, tree):
    site = tmp_path / "site.toml"
    site.write_text('[paths]\npersonal_src = "~/from-site"\n', encoding="utf-8")
    got, const = _personal(tmp_path, tree, WATCHDOG_SITE=str(site))
    assert got == str(tmp_path / "from-site")       # `~` 를 편다
    assert const == got


def test_personal_src_sibling(tmp_path, tree):
    got, const = _personal(tmp_path, tree)
    assert got == str(tmp_path / "tools" / "watchdog-personal")
    # 모듈 상수는 이 관제소(`WD_DIR`)의 형제다 — 지금 자리에는 형제가 있다.
    sib = os.path.join(os.path.dirname(WD), "watchdog-personal")
    assert const == (sib if os.path.isdir(sib) else "")


def test_personal_src_empty_without_sibling(tmp_path):
    wd = tmp_path / "solo"
    wd.mkdir()
    got, _const = _personal(tmp_path, wd)
    assert got == ""


def test_personal_src_site_must_be_string(tmp_path):
    site = tmp_path / "site.toml"
    site.write_text("[paths]\npersonal_src = 3\n", encoding="utf-8")
    p = subprocess.run([sys.executable, "-c", "import config"], cwd=WD,
                       env=_clean_env(HOME=str(tmp_path), WATCHDOG_SITE=str(site)),
                       capture_output=True, text=True, timeout=120)
    assert p.returncode != 0 and "SiteError" in p.stderr
