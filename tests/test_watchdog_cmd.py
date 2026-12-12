"""`watchdog` 명령(이슈 #1105, 5단계 판 A, 결정 1103.15) — `bin/watchdog` 디스패처와 배포의 심링크 단계.

디스패치·거절·심링크는 원본 `bin/watchdog` 를 임시 트리(가짜 `bin/issue-log`, 가짜 `diff-report/` 넷)에
복사해 돌린다 — 진짜 하위 명령은 관제소에 POST 를 친다. 주소(`url`)만 원본 트리에서 돌리고, 사이트
설정은 `WATCHDOG_SITE` 로 임시 파일을 준다. 배포 단계는 `deploy-console` 의 `watchdog-link` 블록을 떼어
임시 HOME 에서 돌린다(`test_deploy_site.py` 와 같은 꼴). 값은 문서용 대역 192.0.2.0/24 만 쓴다.
"""
import os
import shutil
import subprocess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WATCHDOG = os.path.join(HERE, "bin", "watchdog")
DEPLOY = os.path.join(HERE, "bin", "deploy-console")


def _env(**extra):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("WATCHDOG_", "OPS_SVC_"))}
    env.update(extra)
    return env


def _exe(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def _tree(tmp_path):
    """임시 관제소 트리 — 원본 `bin/watchdog` 와 인자를 되울리는 가짜 도구들."""
    tree = tmp_path / "tree"
    (tree / "bin").mkdir(parents=True)
    shutil.copy2(WATCHDOG, tree / "bin" / "watchdog")
    _exe(tree / "bin" / "issue-log", '#!/usr/bin/env bash\necho "issue-log:$*"\n')
    (tree / "bin" / "not-exec").write_text("#!/bin/sh\necho no\n", encoding="utf-8")
    for n in ("proof", "capture", "serve"):
        _exe(tree / "diff-report" / n, f'#!/usr/bin/env bash\necho "{n}:$*"\n')
    (tree / "diff-report" / "diff_report.py").write_text(
        'import sys\nprint("diff-report:" + " ".join(sys.argv[1:]))\n', encoding="utf-8")
    # bin/ 밖에 둔 실행 파일 — 거절 테스트가 이것이 안 돌았는지 본다.
    _exe(tree / "outside", f'#!/usr/bin/env bash\ntouch "{tmp_path}/ran-outside"\n')
    return tree


def _run(cmd, *args, **env):
    return subprocess.run([str(cmd), *args], env=_env(**env),
                          capture_output=True, text=True, timeout=60)


def test_watchdog_dispatches_to_bin(tmp_path):
    wd = _tree(tmp_path) / "bin" / "watchdog"
    r = _run(wd, "issue-log", "12", "한 줄 로그")
    assert (r.returncode, r.stdout) == (0, "issue-log:12 한 줄 로그\n"), r.stderr
    for n in ("proof", "capture", "serve", "diff-report"):
        r = _run(wd, n, "--help", "x")
        assert (r.returncode, r.stdout) == (0, f"{n}:--help x\n"), (n, r.stderr)
    r = _run(wd, "help")
    assert r.returncode == 0
    listed = [s.strip() for s in r.stdout.splitlines()[2:]]
    assert {"issue-log", "proof", "capture", "serve", "diff-report", "url", "tree", "help"} <= set(listed)
    assert "watchdog" not in listed and "not-exec" not in listed  # 자기 자신과 실행 못 하는 파일은 빠진다
    # 실제 트리의 목록에는 발사문이 부르는 명령이 다 있다.
    real = _run(WATCHDOG, "help").stdout
    for n in ("issue-log", "issue-close", "issue-wait-decision", "merge-request", "issue-new", "issue-report"):
        assert f"  {n}\n" in real, n


def test_watchdog_rejects_path_names(tmp_path):
    tree = _tree(tmp_path)
    wd = tree / "bin" / "watchdog"
    for bad in ("../outside", "outside", "..", ".", "a/b", "/bin/true", ".hidden", "-x", "", "없는-명령",
                "no-such-cmd", "not-exec", "watchdog"):
        r = _run(wd, bad)
        assert r.returncode == 2, (bad, r.stdout, r.stderr)
        assert "하위 명령:" in r.stderr and "issue-log" in r.stderr, bad
        assert r.stdout == "", bad
    r = _run(wd)
    assert r.returncode == 2 and "하위 명령:" in r.stderr
    assert not (tmp_path / "ran-outside").exists()


def test_watchdog_follows_symlink(tmp_path):
    tree = _tree(tmp_path)
    link = tmp_path / "home" / ".local" / "bin" / "watchdog"
    link.parent.mkdir(parents=True)
    link.symlink_to(tree / "bin" / "watchdog")
    # 심링크의 심링크도 원본 트리로 간다.
    link2 = tmp_path / "w2"
    link2.symlink_to(link)
    for cmd in (link, link2):
        r = _run(cmd, "issue-log", "7")
        assert (r.returncode, r.stdout) == (0, "issue-log:7\n"), r.stderr
        r = _run(cmd, "proof", "dir")
        assert (r.returncode, r.stdout) == (0, "proof:dir\n"), r.stderr


def test_watchdog_tree_prints_tree_root(tmp_path):
    """`watchdog tree` 는 관제소 트리 뿌리 한 줄이다 — 심링크로 불려도 원본 트리. session-report 스킬이 플러그인
    도구를 이 값 아래 `plugins/` 로 부른다(최종 리뷰 I-3)."""
    tree = _tree(tmp_path)
    link = tmp_path / "w"
    link.symlink_to(tree / "bin" / "watchdog")
    for cmd in (tree / "bin" / "watchdog", link):
        r = _run(cmd, "tree")
        assert (r.returncode, r.stdout, r.stderr) == (0, f"{os.path.realpath(tree)}\n", ""), r.stderr
    real = _run(WATCHDOG, "tree")
    assert real.returncode == 0 and real.stdout == HERE + "\n"
    assert os.path.isdir(os.path.join(HERE, "plugins"))     # 플러그인 도구가 사는 트리다


def _config_base(env):
    r = subprocess.run(["python3", "-c", "import config; print(config.OPS_SVC_BASE.rstrip('/'))"],
                       cwd=HERE, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_watchdog_url_matches_sitecfg(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    cases = [
        ('[console]\nbind = "127.0.0.1"\nport = 8123\n', "http://127.0.0.1:8123"),     # 루프백, 인증서 없음
        ('[console]\nbind = "192.0.2.8"\nport = 8097\n', "https://192.0.2.8:8097"),    # 바깥 주소는 TLS
        ('[console]\nurl = "https://192.0.2.9:9443"\n', "https://192.0.2.9:9443"),      # 적힌 주소가 이긴다
    ]
    for i, (text, want) in enumerate(cases):
        site = tmp_path / f"site{i}.toml"
        site.write_text(text, encoding="utf-8")
        env = _env(HOME=str(home), WATCHDOG_SITE=str(site))
        r = subprocess.run([WATCHDOG, "url"], env=env, cwd=str(tmp_path),
                           capture_output=True, text=True, timeout=60)
        assert (r.returncode, r.stdout) == (0, want + "\n"), (text, r.stderr)
        assert r.stdout.strip() == _config_base(env), text


# --- 배포 단계 ---------------------------------------------------------------

def _lines():
    with open(DEPLOY, encoding="utf-8") as f:
        return f.read().splitlines()


def _block():
    lines = _lines()
    begin = [i for i, s in enumerate(lines) if s.startswith("# >>> watchdog-link")]
    end = [i for i, s in enumerate(lines) if s.startswith("# <<< watchdog-link")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], \
        "watchdog-link 블록의 표식이 한 쌍이어야 테스트가 그 블록을 뗀다"
    return "\n".join(lines[begin[0] + 1:end[0]])


def _deploy_block(home, cli_bin):
    script = "set -euo pipefail\n" + _block() + "\n"
    return subprocess.run(["bash", "-c", script], env=_env(HOME=str(home), cli_bin=str(cli_bin)),
                          capture_output=True, text=True, timeout=60)


def test_deploy_installs_watchdog_link(tmp_path):
    lines = _lines()
    first = lambda pred: next(i for i, s in enumerate(lines) if pred(s))  # noqa: E731
    begin = first(lambda s: s.startswith("# >>> watchdog-link"))
    # cli_bin 이 정해진 뒤, 「변경 없음」 종료보다 앞이라 코드가 안 바뀐 배포에서도 깔린다.
    assert first(lambda s: s.startswith("# <<< deploy-dst")) < begin < first(lambda s: s == "changed=0")
    assert begin < first(lambda s: s == 'if [ "$changed" -eq 0 ]; then')

    tree = _tree(tmp_path)
    cli_bin = tree / "bin"
    home = tmp_path / "home"
    link = home / ".local" / "bin" / "watchdog"

    r = _deploy_block(home, cli_bin)                      # 없음 → 깐다(~/.local/bin 도 만든다)
    assert r.returncode == 0, r.stderr
    assert link.is_symlink() and os.readlink(link) == str(cli_bin / "watchdog")
    assert "깔았다" in r.stdout
    assert _run(link, "issue-log", "1").stdout == "issue-log:1\n"

    r = _deploy_block(home, cli_bin)                      # 같으면 말없이 지난다
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")

    link.unlink()
    link.symlink_to(tmp_path / "gone" / "watchdog")       # 끊긴 남의 심링크 → 바꾼다
    r = _deploy_block(home, cli_bin)
    assert r.returncode == 0 and os.readlink(link) == str(cli_bin / "watchdog"), r.stderr

    link.unlink()
    link.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")   # 사람이 둔 파일 → 덮지 않는다
    r = _deploy_block(home, cli_bin)
    assert r.returncode == 0 and not link.is_symlink()
    assert link.read_text(encoding="utf-8") == "#!/bin/sh\necho mine\n"
    assert "덮지 않았다" in r.stderr

    blocked = tmp_path / "home3"                            # ~/.local 이 파일이라 못 깔아도 배포는 산다
    blocked.mkdir()
    (blocked / ".local").write_text("", encoding="utf-8")
    r = _deploy_block(blocked, cli_bin)
    assert r.returncode == 0 and "못 깔았다" in r.stderr, r.stderr

    other_home = tmp_path / "home2"                         # cli_bin 에 watchdog 가 없으면 주의만
    r = _deploy_block(other_home, tmp_path / "nowhere")
    assert r.returncode == 0 and "watchdog 명령을 깔지 않았다" in r.stderr
    assert not (other_home / ".local" / "bin" / "watchdog").exists()


# --- 이름 있는 벌의 명령 파일(이슈 #20204 판 2 작업 3) -----------------------------

def _named_block(home, cli_bin, root, name="pub"):
    script = "set -euo pipefail\n" + _block() + "\n"
    env = _env(HOME=str(home), cli_bin=str(cli_bin), WD_INST=name, WD_SFX=f"-{name}", WD_HOME=str(root), SRC=HERE)
    return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=60)


def _echo_tree(tmp_path, tag):
    """받은 `WATCHDOG_HOME` 과 인자를 되울리는 가짜 `bin/watchdog` 하나만 든 트리."""
    tree = tmp_path / f"tree-{tag}"
    _exe(tree / "bin" / "watchdog", f'#!/usr/bin/env bash\necho "{tag} home=$WATCHDOG_HOME args=$*"\n')
    return tree / "bin"


def test_deploy_named_instance_writes_command_file(tmp_path):
    cli_bin = _echo_tree(tmp_path, "a")
    home = tmp_path / "home"
    root = tmp_path / "home" / ".watchdog-pub"
    cmd = home / ".local" / "bin" / "watchdog-pub"

    r = _named_block(home, cli_bin, root)                 # 없음 → 일반 파일로 깐다
    assert r.returncode == 0, r.stderr
    assert cmd.is_file() and not cmd.is_symlink() and os.access(cmd, os.X_OK)
    assert "깔았다" in r.stdout and str(cmd) in r.stdout
    assert not (home / ".local" / "bin" / "watchdog").exists() and not os.path.lexists(home / ".local" / "bin" / "watchdog")
    got = subprocess.run([str(cmd), "issue-log", "1"], env=_env(HOME=str(home)), capture_output=True, text=True,
                         timeout=60)
    assert (got.returncode, got.stdout) == (0, f"a home={root} args=issue-log 1\n"), got.stderr
    assert not [f for f in os.listdir(cmd.parent) if ".new." in f], "옆 이름 잔재가 남았다"

    r = _named_block(home, cli_bin, root)                 # 같으면 말없이 지난다
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")

    moved = _echo_tree(tmp_path, "b")                     # 트리가 옮겨졌다 → 이 벌 명령 파일이라 바꾼다
    r = _named_block(home, moved, root)
    assert r.returncode == 0 and "깔았다" in r.stdout, r.stderr
    got = subprocess.run([str(cmd)], env=_env(HOME=str(home)), capture_output=True, text=True, timeout=60)
    assert got.stdout == f"b home={root} args=\n"

    cmd.write_text("#!/bin/sh\necho mine\n", encoding="utf-8")   # 남의 일반 파일 → 덮지 않는다
    r = _named_block(home, cli_bin, root)
    assert r.returncode == 0 and "덮지 않았다" in r.stderr, r.stderr
    assert cmd.read_text(encoding="utf-8") == "#!/bin/sh\necho mine\n"

    cmd.unlink()
    cmd.symlink_to(cli_bin / "watchdog")                  # 심링크 → 덮지 않는다(WATCHDOG_HOME 을 못 싣는다)
    r = _named_block(home, cli_bin, root)
    assert r.returncode == 0 and "덮지 않았다" in r.stderr, r.stderr
    assert cmd.is_symlink()
    assert not [f for f in os.listdir(cmd.parent) if ".new." in f]

    blocked = tmp_path / "home3"                           # ~/.local 이 파일이라 못 깔아도 배포는 산다
    blocked.mkdir()
    (blocked / ".local").write_text("", encoding="utf-8")
    r = _named_block(blocked, cli_bin, root)
    assert r.returncode == 0 and "못 깔았다" in r.stderr, r.stderr


def test_deploy_named_instance_leaves_other_instance_file(tmp_path):
    """다른 벌(`watchdog-pub2`)의 명령 파일 글은 이 벌 머리 주석을 품지 않는다 — 이 벌 이름 자리에 있으면 덮지 않는다."""
    cli_bin = _echo_tree(tmp_path, "a")
    home = tmp_path / "home"
    r = _named_block(home, cli_bin, home / ".watchdog-pub2", name="pub2")
    assert r.returncode == 0, r.stderr
    other = (home / ".local" / "bin" / "watchdog-pub2").read_text(encoding="utf-8")
    (home / ".local" / "bin" / "watchdog-pub").write_text(other, encoding="utf-8")
    r = _named_block(home, cli_bin, home / ".watchdog-pub")
    assert r.returncode == 0 and "덮지 않았다" in r.stderr, r.stderr
    assert (home / ".local" / "bin" / "watchdog-pub").read_text(encoding="utf-8") == other
