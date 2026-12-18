"""시험 도우미의 「어디서 도나」 판정(이슈 #2294 판 A 작업 4, spec 3.4) — `tests/helpers.py` 의 `repo_root_of`·
`is_work_checkout`·`needs_claude_home`·`needs_personal`.

관제소가 claude-home 안(1단계 꼴, `<뿌리>/tools/watchdog`)에서 돌든 제 레포의 뿌리(전환 뒤)에서 돌든 같은 판정을 내야
한다. 작업 체크아웃(관제소가 든 저장소의 뿌리가 git 뿌리이고 `config.py` 가 추적되며 관제소의 `.watchdog/repo.toml`
이 있다)에서는 claude-home·개인 묶음 자리가 없으면 **실패**하고, 그 밖(공개 레포 클론 — 선언이 발행에서 빠진다)에서는
건너뛴다. 가짜 저장소는 `tmp_path` 에 진짜 git 으로 짓는다.
"""
import pathlib
import subprocess

import pytest

import helpers


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def _repo(root, tree_rel, declare=True, track=True):
    """`root` 에 저장소를 짓고 `tree_rel` 자리에 관제소 꼴(config.py, 선언)을 둔다 → 관제소 디렉터리."""
    root.mkdir(parents=True)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@t")
    _git(root, "config", "user.name", "t")
    wd = root / tree_rel if tree_rel else root
    wd.mkdir(parents=True, exist_ok=True)
    (wd / "config.py").write_text("", encoding="utf-8")
    if declare:
        (wd / ".watchdog").mkdir()
        (wd / ".watchdog" / "repo.toml").write_text("schema = 1\n", encoding="utf-8")
    if track:
        _git(root, "add", "-A")
        _git(root, "commit", "-qm", "init")
    return wd


def test_tree_at_the_git_root_is_its_own_repo_root_and_a_work_checkout(tmp_path):
    """전환 뒤 꼴 — 관제소 디렉터리가 곧 저장소 뿌리다."""
    wd = _repo(tmp_path / "watchdog", "")
    assert helpers.repo_root_of(wd) == wd
    assert helpers.is_work_checkout(wd) is True


def test_tree_inside_claude_home_is_measured_from_two_levels_up(tmp_path):
    """1단계 꼴 — 관제소가 저장소 뿌리 아래 `tools/watchdog` 다. 뿌리는 두 단 위이고, 그 자리가 git 뿌리이며 관제소의
    선언이 있으면 작업 체크아웃이다(지금 자리에서 결과가 같다 — 그 자리가 없으면 실패)."""
    wd = _repo(tmp_path / "home", "tools/watchdog")
    assert helpers.repo_root_of(wd) == tmp_path / "home"
    assert helpers.is_work_checkout(wd) is True


def test_public_clone_without_the_declaration_is_not_a_work_checkout(tmp_path):
    """공개 레포 클론 — 발행이 `.watchdog/` 를 빼므로(`pubgate.PUBLISH_EXCLUDE`) 선언이 없다. 거기서는 건너뛴다."""
    wd = _repo(tmp_path / "public", "", declare=False)
    assert helpers.is_work_checkout(wd) is False


def test_untracked_or_unpacked_copies_are_not_work_checkouts(tmp_path):
    """추적 안 된 채 놓인 사본, git 밖에 푼 사본, 다른 저장소의 엉뚱한 깊이에 푼 사본은 작업 체크아웃이 아니다."""
    assert helpers.is_work_checkout(_repo(tmp_path / "a", "", track=False)) is False
    plain = tmp_path / "plain" / "tools" / "watchdog"
    plain.mkdir(parents=True)
    (plain / "config.py").write_text("", encoding="utf-8")
    (plain / ".watchdog").mkdir()
    (plain / ".watchdog" / "repo.toml").write_text("", encoding="utf-8")
    assert helpers.is_work_checkout(plain) is False
    deep = _repo(tmp_path / "other", "x/y/watchdog")          # 뿌리가 두 단 위가 아니다
    assert helpers.is_work_checkout(deep) is False


def test_this_checkout_is_a_work_checkout():
    """지금 자리(claude-home 워크트리 안 관제소)는 작업 체크아웃이다 — 아니면 claude-home·개인 묶음 자리가 사라져도 그
    그물들이 조용히 건너뛴다. 선언이 없는 사본(발행본)에서는 잴 것이 없다."""
    wd = pathlib.Path(helpers.__file__).resolve().parents[1]
    if not (wd / ".watchdog" / "repo.toml").is_file():
        pytest.skip("관제소 선언이 없는 사본(발행본)")
    assert helpers.in_work_checkout() is True
    assert helpers.REPO_ROOT == helpers.repo_root_of(wd)


# ── 자리 표지 ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("strict,outcome", [(True, pytest.fail.Exception), (False, pytest.skip.Exception)])
def test_missing_place_fails_in_a_work_checkout_and_skips_outside(tmp_path, monkeypatch, strict, outcome):
    """두 결과를 함께 잡고 종류를 잰다 — `pytest.raises(fail)` 만 두면 `_require` 가 잘못 건너뛸 때 그 skip 이 빠져나가
    이 시험도 건너뜀으로 끝나 게이트가 초록이다(최종 리뷰 M4)."""
    monkeypatch.setattr(helpers, "in_work_checkout", lambda: strict)
    with pytest.raises((pytest.fail.Exception, pytest.skip.Exception)) as ei:
        helpers._require(tmp_path, ("없는", "자리"), "claude-home")
    assert ei.type is outcome
    with pytest.raises((pytest.fail.Exception, pytest.skip.Exception)) as ei:
        helpers._require(None, ("x",), "개인 묶음")           # 자리 자체가 빈 값(공개 레포 — PERSONAL_SRC 없음)
    assert ei.type is outcome
    (tmp_path / "있는").write_text("", encoding="utf-8")
    assert helpers._require(tmp_path, ("있는",), "claude-home") == tmp_path / "있는"


def test_personal_root_follows_config_personal_src(monkeypatch, tmp_path):
    import config
    monkeypatch.setattr(config, "PERSONAL_SRC", str(tmp_path))
    assert helpers.personal_root() == tmp_path
    monkeypatch.setattr(config, "PERSONAL_SRC", "")
    assert helpers.personal_root() is None


def test_claude_home_root_is_the_enclosing_repo_while_the_tree_is_inside(monkeypatch, tmp_path):
    """1단계(관제소가 저장소 뿌리가 아니다)에는 그 저장소가 claude-home 이다 — 워크트리 게이트가 브랜치의 파일을 잰다
    (`config.CLAUDE_HOME_PATH` 는 메인 체크아웃이라 브랜치가 아니다). 관제소가 제 레포면 `config.CLAUDE_HOME_PATH` 다."""
    import config
    monkeypatch.setattr(helpers, "WD_DIR", tmp_path / "home" / "tools" / "watchdog")
    monkeypatch.setattr(helpers, "REPO_ROOT", tmp_path / "home")
    assert helpers.claude_home_root() == tmp_path / "home"
    monkeypatch.setattr(helpers, "WD_DIR", tmp_path / "watchdog")
    monkeypatch.setattr(helpers, "REPO_ROOT", tmp_path / "watchdog")
    monkeypatch.setattr(config, "CLAUDE_HOME_PATH", str(tmp_path / "ch"))
    assert helpers.claude_home_root() == tmp_path / "ch"


def test_markers_carry_their_parts():
    assert helpers.needs_claude_home("a", "b").mark.name == "needs_claude_home"
    assert helpers.needs_claude_home("a", "b").mark.args == ("a", "b")
    assert helpers.needs_personal("m").mark.name == "needs_personal"
    assert helpers.needs_personal("m").mark.args == ("m",)


# ── claude-home 이 이 머신에 있나(이슈 #20228 판 4) ─────────────────────────────

@pytest.mark.parametrize("make,want", [
    (lambda ch: (ch.mkdir(), (ch / ".git").mkdir()), True),                  # 타워 — claude-home 이 git 체크아웃
    (lambda ch: (ch.mkdir(), (ch / ".git").write_text("gitdir: x\n")), True),  # 그 워크트리(.git 이 파일)
    (lambda ch: ch.mkdir(), False),                                           # PC 하나 — ~/.claude 가 git 이 아니다
    (lambda ch: None, False),                                                 # PC 하나 — 그 자리가 없다
])
def test_claude_home_here_needs_the_claude_home_repo(tmp_path, monkeypatch, make, want):
    ch = tmp_path / "ch"
    make(ch)
    monkeypatch.setattr(helpers, "in_work_checkout", lambda: True)
    monkeypatch.setattr(helpers, "claude_home_root", lambda: ch)
    assert helpers.claude_home_here() is want
    monkeypatch.setattr(helpers, "in_work_checkout", lambda: False)
    assert helpers.claude_home_here() is False                                # 작업 체크아웃 밖은 늘 거짓


@pytest.mark.parametrize("repo_here,outcome,word", [(True, pytest.fail.Exception, "작업 체크아웃인데"),
                                                     (False, pytest.skip.Exception, "이 머신에 claude-home 이 없다")])
def test_claude_home_place_fails_only_where_claude_home_lives(tmp_path, monkeypatch, repo_here, outcome, word):
    """작업 체크아웃이어도 claude-home 이 없는 머신(등록 PC)에서는 건너뛴다 — 있는 머신에서는 여전히 실패다."""
    ch = tmp_path / "ch"
    ch.mkdir()
    if repo_here:
        (ch / ".git").mkdir()
    monkeypatch.setattr(helpers, "in_work_checkout", lambda: True)
    monkeypatch.setattr(helpers, "claude_home_root", lambda: ch)
    with pytest.raises((pytest.fail.Exception, pytest.skip.Exception)) as ei:
        helpers.skip_without_claude_home("notes", "없는.md")
    assert ei.type is outcome and word in str(ei.value)


def test_a_same_named_file_outside_claude_home_is_not_judged(tmp_path, monkeypatch):
    """claude-home 이 아닌 `~/.claude` 에도 `settings.json` 은 있다(노트북, 이슈 #20547) — 그 파일을 재지 않고 건너뛴다."""
    (tmp_path / "settings.json").write_text("{}")
    monkeypatch.setattr(helpers, "in_work_checkout", lambda: True)
    monkeypatch.setattr(helpers, "claude_home_root", lambda: tmp_path)
    with pytest.raises(pytest.skip.Exception):
        helpers.skip_without_claude_home("settings.json")
    (tmp_path / ".git").mkdir()
    assert helpers.skip_without_claude_home("settings.json") == tmp_path / "settings.json"
