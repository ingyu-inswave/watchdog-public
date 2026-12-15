"""배포 집합의 `plugins/`(이슈 #934) — `bin/deploy-console` 이 플러그인을 옮기는가.

콘솔은 기동 때 `plugins/<이름>/plugin.py` 를 읽어 화면을 등록한다. 배포가 이 디렉터리를
안 옮기면 배포 사본의 콘솔에서 플러그인 화면(예: `/dbbench`)이 404 이고, 옛 최상위 DB 모듈은 잔재 검사가 지운다.
스크립트 전체는 돌리지 않는다(배포 사본을 건드리고 상주 콘솔을 재시작한다) — 본문
글자로 순서를 재고, 복사 블록은 표식 사이를 떼어 임시 `SRC`·`DST` 에서 돌린다.
"""
import os
import shutil
import subprocess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(HERE, "bin", "deploy-console")


def _lines():
    with open(SCRIPT, encoding="utf-8") as f:
        return f.read().splitlines()


def _body():
    """주석 줄을 뺀 스크립트 본문."""
    return "\n".join(s for s in _lines() if not s.lstrip().startswith("#"))


def _block():
    """`# >>> plugins-copy` 와 `# <<< plugins-copy` 사이(표식 줄 제외)."""
    lines = _lines()
    begin = [i for i, s in enumerate(lines) if s.startswith("# >>> plugins-copy")]
    end = [i for i, s in enumerate(lines) if s.startswith("# <<< plugins-copy")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], \
        "plugins 복사 블록의 표식이 한 쌍이어야 테스트가 그 블록을 뗀다"
    return "\n".join(lines[begin[0] + 1:end[0]])


# ── 본문: 있는가, 순서가 맞는가 ─────────────────────────────────────────

def test_plugin_absence_fails_the_deploy():
    """`lib/`·`web/` 와 같은 급 — 플러그인이 하나도 없으면 배포를 멈춘다."""
    src = _body()
    assert "plugins/*/plugin.py" in src, "플러그인 존재 검사가 없다"
    i = src.index("plugins/*/plugin.py")
    tail = src[i:i + 400]
    assert "배포할 플러그인이 없다" in tail and "exit 1" in tail
    assert i < src.index("changed=0"), "없는 것은 드리프트 검사보다 먼저 실패해야 한다"


def test_drift_check_counts_plugin_only_merges():
    src = _body()
    drift = [s for s in src.splitlines() if s.lstrip().startswith("if ! diff -rq")
             and "plugins" in s]
    assert len(drift) == 1, "plugins/ 드리프트 검사가 한 곳이어야 한다"
    assert "__pycache__" in drift[0] and "tests" in drift[0], \
        "비교에서 tests 와 __pycache__ 를 빼야 한다(배포 사본에 안 가는 것이라 항상 다르다)"
    i = src.index(drift[0])
    block = src[i:src.index("\nfi", i)]
    assert 'echo "갱신: plugins/"' in block and "changed=1" in block
    assert src.index("changed=0") < i < src.index('if [ "$changed" -eq 0 ]')


def test_copy_replaces_plugins_before_the_new_modules():
    src = _body()
    block = "\n".join(s for s in _block().splitlines() if not s.lstrip().startswith("#"))
    assert 'mv -T -- "$newp" "$dst"' in block, "옆자리를 제자리로 바꿔 끼우는 줄이 없다"
    assert 'swap_dir plugins "$DST/plugins"' in block, "팀 플러그인 호출이 없다"
    assert 'swap_dir "$PERSONAL_SRC" "$PERSONAL_DST" conftest.py' in block, "개인 플러그인 호출이 없다"
    assert "tests" in block and "__pycache__" in block
    i = src.index(block.splitlines()[0])
    cp_py = 'cp -- "${files[@]}"'
    assert src.index('[ -n "$DST" ] ||') < i < src.index(cp_py) < src.index("systemctl --user restart"), \
        "새 console.py 가 올라올 때 플러그인이 이미 있어야 한다"


def test_residue_scan_is_untouched_by_plugins():
    """플러그인 자리는 잔재 검사의 자리(최상위 *.py·assets·diff-report, 옛 lib/)에 끼지 않는다."""
    lines = _lines()
    b = [i for i, s in enumerate(lines) if s.startswith("# >>> residue-scan")][0]
    e = [i for i, s in enumerate(lines) if s.startswith("# <<< residue-scan")][0]
    assert "plugins" not in "\n".join(lines[b:e])


# ── 블록을 돌려 본다 ────────────────────────────────────────────────────

def _run(src, dst, path_first=None):
    # 개인 쪽 원본·대상은 임시 자리다 — 진짜 개인 플러그인 배포 사본을 건드리지 않는다.
    env = {**os.environ, "DST": str(dst),
           "PERSONAL_SRC": str(src.parent / "watchdog-personal"),
           "PERSONAL_DST": str(dst.parent / "home" / "watchdog-personal")}
    (dst.parent / "home").mkdir(exist_ok=True)
    if path_first:
        env["PATH"] = str(path_first) + os.pathsep + env["PATH"]
    script = "set -euo pipefail\n" + _block() + "\n"
    return subprocess.run(["bash", "-c", script], cwd=src, env=env,
                          capture_output=True, text=True, timeout=30)


def _make(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    p = src / "plugins" / "demo"
    (p / "tests" / "fixtures").mkdir(parents=True)
    (p / "__pycache__").mkdir()
    (p / "sub").mkdir()
    (p / "plugin.py").write_text("new-plugin")
    (p / "helper.py").write_text("new-helper")
    (p / "sub" / "Q.java").write_text("new-java")
    (p / "tests" / "test_x.py").write_text("t")
    (p / "tests" / "fixtures" / "f.txt").write_text("f")
    (p / "__pycache__" / "plugin.cpython-311.pyc").write_text("c")
    dst.mkdir()
    # 개인 원본은 형제 디렉터리 — 플러그인이 아직 없어 conftest.py 뿐인 지금 저장소와 같은 모양이다
    (tmp_path / "watchdog-personal").mkdir()
    (tmp_path / "watchdog-personal" / "conftest.py").write_text("test-only")
    return src, dst


def _files(d):
    return sorted(os.path.relpath(os.path.join(r, n), d)
                  for r, _, fs in os.walk(d) for n in fs)


def test_block_copies_plugins_without_tests_and_pycache(tmp_path):
    src, dst = _make(tmp_path)
    r = _run(src, dst)
    assert r.returncode == 0, r.stderr
    assert _files(dst / "plugins") == ["demo/helper.py", "demo/plugin.py", "demo/sub/Q.java"]
    assert (dst / "plugins" / "demo" / "plugin.py").read_text() == "new-plugin"
    # 옆자리 잔재가 남지 않는다
    assert sorted(os.listdir(dst)) == ["plugins"]


def test_block_removes_what_the_repo_removed(tmp_path):
    src, dst = _make(tmp_path)
    old = dst / "plugins" / "demo"
    old.mkdir(parents=True)
    (old / "plugin.py").write_text("old-plugin")
    (old / "gone.py").write_text("old-gone")
    (old / "tests").mkdir()
    (old / "tests" / "stale.py").write_text("stale")
    (dst / "plugins" / "retired").mkdir()
    (dst / "plugins" / "retired" / "plugin.py").write_text("retired")
    r = _run(src, dst)
    assert r.returncode == 0, r.stderr
    assert _files(dst / "plugins") == ["demo/helper.py", "demo/plugin.py", "demo/sub/Q.java"]
    assert (old / "plugin.py").read_text() == "new-plugin"


# ── 실패 갈래 — 옛 plugins/ 가 그대로이고 옆자리가 안 남는다 ───────────────

def _shim(tmp_path, tool, pattern):
    """`pattern` 이 인자에 든 호출만 실패시키고 나머지는 진짜 도구로 넘기는 대역."""
    shim = tmp_path / "shim"
    shim.mkdir(exist_ok=True)
    (shim / tool).write_text(
        f'#!/bin/sh\ncase "$*" in {pattern}) echo "{tool}: 주입한 실패" >&2; exit 1;; esac\n'
        f'exec {shutil.which(tool)} "$@"\n')
    (shim / tool).chmod(0o755)
    return shim


def _leftovers(dst):
    return sorted(n for n in os.listdir(dst) if ".new." in n or ".old." in n)


def _old_tree(dst):
    old = dst / "plugins" / "demo"
    old.mkdir(parents=True)
    (old / "plugin.py").write_text("old-plugin")
    (old / "gone.py").write_text("old-gone")


def test_failed_placement_restores_the_old_plugins(tmp_path):
    """제자리 놓기(③)가 실패하면 비켜 둔 옛 plugins/ 를 되돌린다."""
    src, dst = _make(tmp_path)
    _old_tree(dst)
    before = _files(dst / "plugins")
    r = _run(src, dst, path_first=_shim(tmp_path, "mv", "*plugins.new.*"))
    assert r.returncode != 0
    assert "주입한 실패" in r.stderr, "대역이 불리지 않았다 — 다른 갈래를 잰 것이다"
    assert _files(dst / "plugins") == before
    assert (dst / "plugins" / "demo" / "plugin.py").read_text() == "old-plugin"
    assert _leftovers(dst) == []


def test_failed_placement_on_first_deploy_leaves_nothing(tmp_path):
    src, dst = _make(tmp_path)
    r = _run(src, dst, path_first=_shim(tmp_path, "mv", "*plugins.new.*"))
    assert r.returncode != 0 and "주입한 실패" in r.stderr
    assert not (dst / "plugins").exists()
    assert _leftovers(dst) == []


def test_failed_stripping_keeps_the_old_plugins_and_cleans_up(tmp_path):
    """tests·__pycache__ 를 못 걷어내면 멈춘다 — 옛 plugins/ 는 손대기 전이다."""
    src, dst = _make(tmp_path)
    _old_tree(dst)
    before = _files(dst / "plugins")
    r = _run(src, dst, path_first=_shim(tmp_path, "find", "*plugins.new.*"))
    assert r.returncode != 0 and "주입한 실패" in r.stderr
    assert "tests·__pycache__ 를 못 걷어냈다" in r.stderr
    assert _files(dst / "plugins") == before
    assert _leftovers(dst) == []


def test_failed_aside_keeps_the_old_plugins_and_cleans_up(tmp_path):
    """옛 plugins/ 를 못 비키면(②) 멈추고 옆자리를 지운다."""
    src, dst = _make(tmp_path)
    _old_tree(dst)
    before = _files(dst / "plugins")
    r = _run(src, dst, path_first=_shim(tmp_path, "mv", "*plugins.old.*"))
    assert r.returncode != 0 and "주입한 실패" in r.stderr
    assert _files(dst / "plugins") == before
    assert _leftovers(dst) == []


def test_old_tree_removal_failure_only_warns(tmp_path):
    """교체 뒤(④) 옛 트리를 못 지워도 배포를 잇는다 — 새 plugins/ 는 제자리다."""
    src, dst = _make(tmp_path)
    _old_tree(dst)
    r = _run(src, dst, path_first=_shim(tmp_path, "rm", "*plugins.old.*"))
    assert r.returncode == 0, r.stderr
    assert "주의: 옛 plugins/ 를 다 못 지웠다" in r.stderr
    assert (dst / "plugins" / "demo" / "plugin.py").read_text() == "new-plugin"



# ── 개인 플러그인 디렉터리(결정 947.8) ──────────────────────────────────

def _personal_dst(dst):
    return dst.parent / "home" / "watchdog-personal"


def _personal_plugin(tmp_path):
    p = tmp_path / "watchdog-personal" / "mine"
    (p / "tests").mkdir(parents=True)
    (p / "__pycache__").mkdir()
    (p / "sub").mkdir()
    (p / "plugin.py").write_text("new-mine")
    (p / "sub" / "conftest.py").write_text("deep-test-only")
    (p / "sub" / "keep.txt").write_text("k")
    (p / "tests" / "test_y.py").write_text("t")
    (p / "__pycache__" / "plugin.cpython-311.pyc").write_text("c")
    return p


def test_personal_plugin_dir_is_deployed_with_same_swap(tmp_path):
    """개인 디렉터리도 plugins/ 와 같은 방식으로 간다 — tests·__pycache__·conftest.py(어느 깊이든)는 안 간다."""
    src, dst = _make(tmp_path)
    _personal_plugin(tmp_path)
    r = _run(src, dst)
    assert r.returncode == 0, r.stderr
    assert _files(_personal_dst(dst)) == ["mine/plugin.py", "mine/sub/keep.txt"]
    assert (_personal_dst(dst) / "mine" / "plugin.py").read_text() == "new-mine"
    # 팀 쪽은 그대로 간다
    assert _files(dst / "plugins") == ["demo/helper.py", "demo/plugin.py", "demo/sub/Q.java"]
    # 옆자리 잔재가 어느 쪽에도 안 남는다
    assert _leftovers(dst) == [] and _leftovers(_personal_dst(dst).parent) == []
    assert sorted(os.listdir(_personal_dst(dst).parent)) == ["watchdog-personal"]


def test_personal_dir_with_only_conftest_deploys_an_empty_dir(tmp_path):
    """플러그인이 하나도 없고(conftest.py 뿐) 대상도 없을 때 — 실패 없이 빈 디렉터리가 선다."""
    src, dst = _make(tmp_path)
    assert not _personal_dst(dst).exists()
    r = _run(src, dst)
    assert r.returncode == 0, r.stderr
    assert _personal_dst(dst).is_dir() and os.listdir(_personal_dst(dst)) == []
    assert sorted(os.listdir(_personal_dst(dst).parent)) == ["watchdog-personal"]


def test_personal_swap_removes_what_the_repo_removed(tmp_path):
    src, dst = _make(tmp_path)
    _personal_plugin(tmp_path)
    old = _personal_dst(dst) / "retired"
    old.mkdir(parents=True)
    (old / "plugin.py").write_text("retired")
    (_personal_dst(dst) / "mine").mkdir()
    (_personal_dst(dst) / "mine" / "plugin.py").write_text("old-mine")
    r = _run(src, dst)
    assert r.returncode == 0, r.stderr
    assert _files(_personal_dst(dst)) == ["mine/plugin.py", "mine/sub/keep.txt"]
    assert (_personal_dst(dst) / "mine" / "plugin.py").read_text() == "new-mine"


def test_failed_personal_placement_restores_the_old_personal_dir(tmp_path):
    src, dst = _make(tmp_path)
    _personal_plugin(tmp_path)
    old = _personal_dst(dst) / "mine"
    old.mkdir(parents=True)
    (old / "plugin.py").write_text("old-mine")
    r = _run(src, dst, path_first=_shim(tmp_path, "mv", "*watchdog-personal.new.*"))
    assert r.returncode != 0 and "주입한 실패" in r.stderr
    assert "watchdog-personal/" in r.stderr
    assert (old / "plugin.py").read_text() == "old-mine"
    assert _leftovers(_personal_dst(dst).parent) == []


def test_drift_check_counts_personal_only_merges():
    src = _body()
    drift = [s for s in src.splitlines() if s.lstrip().startswith("if ! diff -rq")
             and "PERSONAL_SRC" in s]
    assert len(drift) == 1, "개인 디렉터리 드리프트 검사가 한 곳이어야 한다"
    for x in ("__pycache__", "tests", "conftest.py"):
        assert f"-x {x}" in drift[0], f"비교에서 {x} 를 빼야 한다(배포 사본에 안 가는 것)"
    i = src.index(drift[0])
    block = src[i:src.index("\nfi", i)]
    assert "changed=1" in block
    assert src.index("changed=0") < i < src.index('if [ "$changed" -eq 0 ]')


def test_missing_personal_source_fails_the_deploy_before_drift_check():
    src = _body()
    i = src.index('[ -d "$PERSONAL_SRC" ]')
    assert "exit 1" in src[i:i + 300]
    assert i < src.index("changed=0")


# ── 최상위 conftest.py 는 배포 집합이 아니다 ────────────────────────────

def test_top_level_file_list_excludes_conftest():
    src = _body()
    line = [s for s in src.splitlines() if s.startswith("mapfile -t files")]
    assert len(line) == 1 and "conftest.py" in line[0]


def test_deployed_conftest_is_cleaned_as_a_residue(tmp_path):
    """원본에 conftest.py 가 있어도 배포 사본에 있으면 잔재다(이력에 있는 파일이라 치운다)."""
    lines = _lines()
    b = [i for i, s in enumerate(lines) if s.startswith("# >>> residue-scan")][0]
    e = [i for i, s in enumerate(lines) if s.startswith("# <<< residue-scan")][0]
    scan = "\n".join(lines[b + 1:e])
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "keep.py").write_text("k")
    (repo / "conftest.py").write_text("c")
    git = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env=git)
    dst = tmp_path / "dst"
    (dst / "assets").mkdir(parents=True)
    (dst / "keep.py").write_text("k")
    (dst / "conftest.py").write_text("deployed-by-mistake")
    script = (f"set -euo pipefail\nSRC={str(repo)!r}; "
              f"DST={str(dst)!r}\nstatic_assets=()\nchanged=0\n{scan}\n"
              'echo "changed=$changed"; printf "R:%s\\n" "${residues[@]}"\n')
    r = subprocess.run(["bash", "-c", script], cwd=repo, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert "R:conftest.py" in r.stdout and "R:keep.py" not in r.stdout
    assert "changed=1" in r.stdout


# ── 멈춰서 건너뛰는 플러그인 한 줄(이슈 #20434) ─────────────────────────────

def _held_block():
    lines = _lines()
    begin = [i for i, s in enumerate(lines) if s.startswith("# >>> held-note")]
    end = [i for i, s in enumerate(lines) if s.startswith("# <<< held-note")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0]
    return "\n".join(lines[begin[0] + 1:end[0]])


def _run_held_block(tmp_path, dst):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "OPS_SVC_"))}
    env.update(HOME=str(tmp_path / "home"), WATCHDOG_HOME=str(tmp_path / "home" / ".watchdog"),
               WATCHDOG_PLUGIN_PATH=str(tmp_path / "plugins"), WATCHDOG_PLUGINS="bad,fixed")
    script = f'set -euo pipefail\nDST="{dst}"\n' + _held_block() + '\necho "rc-ok"\n'
    return subprocess.run(["bash", "-c", script], cwd=HERE, env=env, capture_output=True, text=True, timeout=60)


def test_held_note_follows_the_reach_gate_and_never_blocks(tmp_path):
    lines = _lines()
    first = lambda pred: next(i for i, s in enumerate(lines) if pred(s))  # noqa: E731
    assert first(lambda s: s.startswith("# <<< reach-gate")) < first(lambda s: s.startswith("# >>> held-note")) \
        < first(lambda s: s.startswith("# >>> root-gate"))
    (tmp_path / "home" / ".watchdog").mkdir(parents=True)
    # 기록도 플러그인도 없다 — 조용히 지난다
    r = _run_held_block(tmp_path, HERE)
    assert r.returncode == 0 and "rc-ok" in r.stdout and "주의" not in r.stderr
    # 읽을 수 없는 배포 자리여도 배포는 가던 길이다
    r = _run_held_block(tmp_path, tmp_path / "없는 자리")
    assert r.returncode == 0 and "rc-ok" in r.stdout and "주의" not in r.stderr


def test_held_note_names_the_plugin_the_deployed_copy_skips(tmp_path):
    import json

    import plugin_registry
    for name, body in (("bad", "import time\ndef register(reg):\n    time.sleep(99)\n"), ("fixed", "def register(reg):\n    pass\n")):
        d = tmp_path / "plugins" / name
        d.mkdir(parents=True)
        (d / "plugin.py").write_text(body, encoding="utf-8")
    state = tmp_path / "home" / ".watchdog"
    state.mkdir(parents=True)
    bad = tmp_path / "plugins" / "bad"
    (state / plugin_registry.HELD_FILE).write_text(json.dumps(
        {"bad": {"hash": plugin_registry.code_hash(str(bad)), "at": "2026-12-15T10:00:00", "dir": str(bad)},
         "fixed": {"hash": "0" * 64, "at": "2026-12-15T10:00:00", "dir": str(tmp_path / "plugins" / "fixed")}}), encoding="utf-8")
    r = _run_held_block(tmp_path, HERE)
    assert r.returncode == 0 and "rc-ok" in r.stdout
    [note] = [s for s in r.stderr.splitlines() if s.startswith("주의:")]
    assert "bad" in note and "fixed" not in note         # 코드가 바뀐 것은 다시 싣는다
