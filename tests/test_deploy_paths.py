"""배포의 원본과 대상 자리(이슈 #1052, 3단계 판 C Task 5) — `bin/deploy-console` 앞부분.

원본(`SRC`)은 스크립트 자기 자리(`bin/` 의 부모)이고, 대상(`DST`)은 site.toml `[paths] deploy_dir`,
개인 사본은 그 옆 `<DST>-personal` 이다. 원본을 자기 자리에서 계산하므로 워크트리에서 부른 배포는
머지 전 코드를 내보낸다 — 그래서 워크트리에서는 거절한다. `deploy_dir` 이 비면 배포 자리가 없다고
거절한다(배포 사본 없이 제자리에서 도는 설치).

스크립트 전체는 돌리지 않는다(끝의 재시작이 임시 HOME 이어도 진짜 사용자 systemd 로 간다). 첫 줄부터
`# <<< deploy-dst` 까지만 떼어 임시 저장소 사본(`<tmp>/repo/tools/watchdog/bin/deploy-console`)에 두고
돌린다. 임시 사본에는 파이썬 모듈이 없으므로 `config`·`sitecfg` 는 `PYTHONPATH` 로 이 관제소의 것을 싣는다.
경로 값은 모두 `tmp_path` 아래다.
"""
import os
import shutil
import subprocess

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(HERE, "bin", "deploy-console")
END = "# <<< deploy-dst"


def _prefix():
    with open(SCRIPT, encoding="utf-8") as f:
        lines = f.read().splitlines()
    ends = [i for i, s in enumerate(lines) if s.startswith(END)]
    assert len(ends) == 1, "deploy-dst 블록의 끝 표식이 하나여야 테스트가 앞부분을 뗀다"
    return "\n".join(lines[:ends[0] + 1])


def _tree(tmp_path, site_text=None, *, sibling=True):
    """임시 저장소 사본 — 앞부분만 담은 스크립트와 개인 쪽 site.toml(`sibling=False` 면 형제 개인 쪽이 없다)."""
    wd = tmp_path / "repo" / "tools" / "watchdog"
    (wd / "bin").mkdir(parents=True)
    script = wd / "bin" / "deploy-console"
    script.write_text(_prefix() + '\necho "SRC=$SRC"\necho "DST=$DST"\necho "PERSONAL_DST=$PERSONAL_DST"\n'
                      '\necho "PERSONAL_SRC=$PERSONAL_SRC"\n', encoding="utf-8")
    script.chmod(0o755)
    # 벌 가드(이슈 #20204 판 2)는 `python3 "$SRC/instances.py"` 로 경로를 불러 PYTHONPATH 로는 안 닿는다 — 그 파일만 옆에 둔다.
    shutil.copy2(os.path.join(HERE, "instances.py"), wd / "instances.py")
    if not sibling:
        return script
    personal = tmp_path / "repo" / "tools" / "watchdog-personal"
    personal.mkdir()
    if site_text is not None:
        (personal / "site.toml").write_text(site_text, encoding="utf-8")
    return script


def _run(tmp_path, argv0, **extra):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "GIT_", "PYTEST_"))}
    env.update(HOME=str(home), PYTHONPATH=HERE, GIT_CEILING_DIRECTORIES=str(tmp_path), **extra)
    return subprocess.run([str(argv0)], cwd=str(tmp_path), env=env,
                          capture_output=True, text=True, timeout=60)


def _vals(out):
    return dict(ln.split("=", 1) for ln in out.splitlines()
                if ln.split("=", 1)[0] in ("SRC", "DST", "PERSONAL_DST", "PERSONAL_SRC"))


def test_deploy_dst_from_site(tmp_path):
    """원본은 스크립트 자기 자리(심링크로 불려도 실제 자리), 대상은 `[paths] deploy_dir` 을 편 자리다."""
    d = tmp_path / "deployed"
    cli = tmp_path / "cli"
    cli.mkdir()
    (cli / "issue-new").write_text("#!/bin/sh\n", encoding="utf-8")
    (cli / "issue-new").chmod(0o755)
    script = _tree(tmp_path, f'[paths]\ncli_bin = "{cli}"\ndeploy_dir = "{d}/"\n')
    link = tmp_path / "link"
    link.symlink_to(script)
    for argv0 in (script, link):
        r = _run(tmp_path, argv0)
        assert r.returncode == 0, r.stderr
        v = _vals(r.stdout)
        assert v["SRC"] == str((tmp_path / "repo" / "tools" / "watchdog").resolve())
        assert v["DST"] == str(d)
        assert v["PERSONAL_DST"] == f"{d}-personal"
        assert v["PERSONAL_SRC"] == str(tmp_path / "repo" / "tools" / "watchdog-personal")   # 원본의 형제
        assert "issue-new" not in r.stderr
    assert not d.exists()          # 앞부분은 대상에 아무것도 만들지 않는다


def _cli(tmp_path):
    """`issue-new` 가 있는 CLI 자리 — 배포 앞부분이 `cli_bin` 을 요구하므로 대부분의 사이트가 이것을 적는다."""
    cli = tmp_path / "cli"
    cli.mkdir(exist_ok=True)
    (cli / "issue-new").write_text("#!/bin/sh\n", encoding="utf-8")
    (cli / "issue-new").chmod(0o755)
    return cli


def test_deploy_dst_expands_home(tmp_path):
    script = _tree(tmp_path, f'[paths]\ncli_bin = "{_cli(tmp_path)}"\ndeploy_dir = "~/dep"\n')
    r = _run(tmp_path, script)
    assert r.returncode == 0, r.stderr
    assert _vals(r.stdout)["DST"] == str(tmp_path / "home" / "dep")


@pytest.mark.parametrize("site_text", [None, "[paths]\n", '[paths]\ndeploy_dir = ""\n'])
def test_deploy_refuses_without_deploy_dir(tmp_path, site_text):
    script = _tree(tmp_path, site_text)
    r = _run(tmp_path, script)
    assert r.returncode == 1
    assert "배포 자리가 없다 — site.toml [paths] deploy_dir" in r.stderr
    assert "DST=" not in r.stdout


_GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main"]


def _git_init(repo):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "c"]):
        subprocess.run(_GIT + args, cwd=repo, env=env, check=True, capture_output=True)


# 배포 자리가 위험한 경우(머지 전 리뷰 I1) — 뒤의 `rm -rf "$DST/docs"`·`rm -rf "$DST/prompts"`·
# `swap_dir … "$PERSONAL_DST"` 가 저장소의 docs/·개인 쪽 tests 나 홈을 지운다. 값 안의 `{t}` 는 tmp_path.
@pytest.mark.parametrize("deploy_dir,git", [
    ("{t}/repo/tools/watchdog", False),            # 원본 자신
    ("{t}/repo/tools/watchdog/", False),           # 원본 자신(끝 / )
    ("{t}/repo/tools/watchdog/../watchdog", False),  # 원본 자신(.. 를 거쳐)
    ("{t}/repo/tools", False),                     # 원본의 부모
    ("{t}/repo/tools/watchdog/deployed", False),   # 원본 안
    ("{t}/repo", True),                            # 저장소 꼭대기
    ("{t}/repo/elsewhere", True),                  # 저장소 안
    ("~", False),                                  # 홈
    ("/", False),                                  # 뿌리
    ("dep", False),                                # 상대 경로
    ("./dep", False),                              # 상대 경로
    ("{t}/repo/tools/watchdog", True),             # 원본 자신(저장소 안)
], ids=["src", "src-slash", "src-dotdot", "src-parent", "inside-src", "repo-top", "inside-repo",
        "home", "root", "relative", "relative-dot", "src-git"])
def test_deploy_refuses_dangerous_deploy_dir(tmp_path, deploy_dir, git):
    script = _tree(tmp_path, f'[paths]\ncli_bin = "{_cli(tmp_path)}"\n'
                             f'deploy_dir = "{deploy_dir.format(t=tmp_path)}"\n')
    if git:
        _git_init(tmp_path / "repo")
    r = _run(tmp_path, script)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert "실패: 배포 자리" in r.stderr
    assert "DST=" not in r.stdout


def test_deploy_refuses_when_personal_dst_collides(tmp_path):
    """대상은 괜찮아도 개인 사본 자리(`<대상>-personal`)가 원본 개인 쪽과 겹치면 거절한다 —
    `swap_dir` 가 개인 쪽 원본(tests 포함)을 옆자리로 비킨 뒤 지운다."""
    # 개인 자리만 겹치는 길 — 저장소 밖 `<tmp>/alias/watchdog-personal` 이 원본 개인 쪽을 가리키는 심링크다.
    tools = tmp_path / "repo" / "tools"
    script = _tree(tmp_path, None)
    alias = tmp_path / "alias"
    alias.mkdir()
    (alias / "watchdog-personal").symlink_to(tools / "watchdog-personal")
    (tmp_path / "repo" / "tools" / "watchdog-personal" / "site.toml").write_text(
        f'[paths]\ncli_bin = "{_cli(tmp_path)}"\ndeploy_dir = "{alias}/watchdog"\n', encoding="utf-8")
    r = _run(tmp_path, script)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert "실패: 개인 사본 자리" in r.stderr
    assert "DST=" not in r.stdout


def test_deploy_refuses_without_cli_bin(tmp_path):
    """배포 사본에는 `bin/` 이 없다(배포 집합 밖) — `cli_bin` 을 빠뜨리면 배포 사본의 콘솔이 `<대상>/bin` 을
    발사문에 적어 모든 세션이 없는 CLI 를 부른다. 저장소 자리에서 재면 `<원본>/bin` 이 있어 놓치므로
    site 값을 직접 읽고, 비었으면 거절한다(머지 전 리뷰 I2)."""
    script = _tree(tmp_path, f'[paths]\ndeploy_dir = "{tmp_path}/d"\n')
    (script.parent / "issue-new").write_text("#!/bin/sh\n", encoding="utf-8")   # 원본 bin 에는 있다
    (script.parent / "issue-new").chmod(0o755)
    r = _run(tmp_path, script)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert "실패:" in r.stderr and "cli_bin" in r.stderr
    assert "DST=" not in r.stdout


def test_deploy_warns_when_cli_bin_has_no_issue_new(tmp_path):
    """배포 사본에는 `bin/` 이 없다 — `cli_bin` 을 빠뜨리면 발사문이 없는 경로를 가리킨다(경고, 실패 아님)."""
    script = _tree(tmp_path, f'[paths]\ncli_bin = "{tmp_path}/nobin"\ndeploy_dir = "{tmp_path}/d"\n')
    r = _run(tmp_path, script)
    assert r.returncode == 0, r.stderr
    assert "issue-new" in r.stderr and f"{tmp_path}/nobin" in r.stderr


def test_deploy_refuses_from_worktree(tmp_path):
    """메인 체크아웃의 사본은 지나가고, 같은 저장소의 워크트리에 있는 사본은 거절한다."""
    script = _tree(tmp_path, f'[paths]\ncli_bin = "{_cli(tmp_path)}"\ndeploy_dir = "{tmp_path}/d"\n')
    repo = tmp_path / "repo"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "c"],
                 ["worktree", "add", "-q", str(tmp_path / "wt"), "-b", "wt"]):
        subprocess.run(git + args, cwd=repo, env=env, check=True, capture_output=True)
    r = _run(tmp_path, script)
    assert r.returncode == 0, r.stderr
    r = _run(tmp_path, tmp_path / "wt" / "tools" / "watchdog" / "bin" / "deploy-console")
    assert r.returncode == 1
    assert "워크트리에서는 배포하지 않는다" in r.stderr
    assert "SRC=" not in r.stdout


def test_dst_is_set_before_first_use():
    """`DST`·`PERSONAL_DST` 는 deploy-dst 블록에서만 정하고, 그 앞 줄은 두 이름을 쓰지 않는다."""
    lines = _prefix().splitlines()
    begin = next(i for i, s in enumerate(lines) if s.startswith("# >>> deploy-dst"))
    head = "\n".join(s for s in lines[:begin] if not s.lstrip().startswith("#"))
    assert "DST" not in head.replace("PERSONAL_SRC", "")


# ── 개인 묶음 자리(이슈 #2294 판 A) — `config.personal_src` 를 원본(`$SRC`)에 대어 잰다 ─────────────

def _personal_site(tmp_path, personal):
    """개인 묶음 `personal` 에 site.toml 을 두고, 같은 글을 깔린 사이트 설정(임시 HOME)에도 둔다 — 개인 자리는
    깔기 **전에** 깔린 설정에서 읽는다."""
    text = (f'[paths]\npersonal_src = "{personal}"\ncli_bin = "{_cli(tmp_path)}"\n'
            f'deploy_dir = "{tmp_path}/d"\n')
    personal.mkdir(parents=True, exist_ok=True)
    (personal / "site.toml").write_text(text, encoding="utf-8")
    installed = tmp_path / "home" / ".watchdog" / "site.toml"
    installed.parent.mkdir(parents=True, exist_ok=True)
    installed.write_text(text, encoding="utf-8")


def test_personal_src_from_site_without_sibling(tmp_path):
    """형제가 없고 사이트 설정 `[paths] personal_src` 가 있으면 그 자리가 개인 쪽 원본이다(사이트 설정도 거기서 깐다)."""
    script = _tree(tmp_path, sibling=False)
    elsewhere = tmp_path / "elsewhere" / "watchdog-personal"
    _personal_site(tmp_path, elsewhere)
    r = _run(tmp_path, script)
    assert r.returncode == 0, r.stderr
    v = _vals(r.stdout)
    assert v["PERSONAL_SRC"] == str(elsewhere)
    assert v["DST"] == f"{tmp_path}/d"
    assert "건너뜀: 개인 묶음" not in r.stdout


def test_personal_src_env_first(tmp_path):
    """env `WATCHDOG_PERSONAL_SRC` 가 사이트 설정과 형제보다 먼저다 — 배포 자리도 그쪽 site.toml 에서 온다."""
    script = _tree(tmp_path, f'[paths]\ncli_bin = "{_cli(tmp_path)}"\ndeploy_dir = "{tmp_path}/sib"\n')
    envp = tmp_path / "envp"
    envp.mkdir()
    (envp / "site.toml").write_text(f'[paths]\ncli_bin = "{_cli(tmp_path)}"\ndeploy_dir = "{tmp_path}/env"\n',
                                    encoding="utf-8")
    r = _run(tmp_path, script, WATCHDOG_PERSONAL_SRC=str(envp))
    assert r.returncode == 0, r.stderr
    v = _vals(r.stdout)
    assert v["PERSONAL_SRC"] == str(envp) and v["DST"] == f"{tmp_path}/env"


def test_personal_src_empty_prints_skip(tmp_path):
    """형제도 설정도 없으면 빈 값 — 「건너뜀」 줄을 찍고, 개인 쪽 site.toml 이 없으니 배포 자리가 없다고 거절한다
    (깔린 사이트 설정이 있으면 그것으로 간다)."""
    script = _tree(tmp_path, sibling=False)
    r = _run(tmp_path, script)
    assert r.returncode == 1 and "배포 자리가 없다" in r.stderr
    assert sum(1 for ln in r.stdout.splitlines() if ln.startswith("건너뜀: 개인 묶음")) == 1, r.stdout
    installed = tmp_path / "home" / ".watchdog" / "site.toml"
    installed.parent.mkdir(parents=True, exist_ok=True)
    installed.write_text(f'[paths]\ncli_bin = "{_cli(tmp_path)}"\ndeploy_dir = "{tmp_path}/d"\n', encoding="utf-8")
    r = _run(tmp_path, script)
    assert r.returncode == 0, r.stderr
    assert _vals(r.stdout)["PERSONAL_SRC"] == "" and _vals(r.stdout)["DST"] == f"{tmp_path}/d"


@pytest.mark.parametrize("bad", ['[paths]\nctx_cmd = 3\n', '[paths\nbroken'], ids=["value-type", "toml"])
def test_bad_installed_site_is_overwritten_by_valid_personal(tmp_path, bad):
    """깔린 `~/.watchdog/site.toml` 이 깨졌어도(값 꼴 오류·TOML 오류) 개인 쪽의 성한 site.toml 로 덮고 간다 — 개인 자리를
    찾느라 깔린 설정 전체를 검사하면 배포의 자기 수리 길이 막힌다(리뷰 Important 1). 깨진 TOML 이면 깔린 설정의
    `personal_src` 를 못 읽으니 env·형제로 찾았다고 알린다."""
    script = _tree(tmp_path, f'[paths]\ncli_bin = "{_cli(tmp_path)}"\ndeploy_dir = "{tmp_path}/d"\n')
    installed = tmp_path / "home" / ".watchdog" / "site.toml"
    installed.parent.mkdir(parents=True)
    installed.write_text(bad, encoding="utf-8")
    r = _run(tmp_path, script)
    assert r.returncode == 0, r.stderr
    assert "Traceback" not in r.stderr
    v = _vals(r.stdout)
    assert v["DST"] == f"{tmp_path}/d"
    assert v["PERSONAL_SRC"] == str(tmp_path / "repo" / "tools" / "watchdog-personal")
    assert f"갱신: {installed}" in r.stdout
    assert installed.read_text(encoding="utf-8").startswith("[paths]\ncli_bin")
