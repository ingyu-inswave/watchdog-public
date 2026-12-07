"""bin/deploy-console 의 잔재 치우기(이슈 #765) — 저장소가 지운 파일이 배포 사본에
남지 않는가. 셸 블록 둘(`residue-scan`·`residue-rm`)을 떼어 임시 SRC·DST
위에서 돌린다(test_web_assets 의 web-swap 과 같은 방식). 원본 자리는 둘이다 —
최상위 *.py 는 $SRC, assets/ 는 static_assets 배열. 옛 배포 사본의 `lib/` 는 배포 집합에서 뺐으므로
(이슈 #2294 판 A — 형제 tools/lib 를 걷었다) 디렉터리째 잔재로 한 번 지운다.
"""
import os
import subprocess

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(HERE, "bin", "deploy-console"), encoding="utf-8") as _f:
    SRC_TEXT = _f.read()


def _block(name):
    lines = SRC_TEXT.splitlines()
    begin = [i for i, s in enumerate(lines) if s.startswith(f"# >>> {name}")]
    end = [i for i, s in enumerate(lines) if s.startswith(f"# <<< {name}")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], \
        f"{name} 블록의 표식이 한 쌍이어야 테스트가 그 블록을 뗀다"
    return "\n".join(lines[begin[0] + 1:end[0]])


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture
def world(tmp_path):
    """저장소의 watchdog(SRC) 커밋 이력에서 gone.py·assets/old.png 를 지웠다. DST 는 옛 배포 사본 —
    배포 집합에서 뺀 옛 `lib/` 도 남아 있다."""
    repo = tmp_path / "repo"
    src = repo / "watchdog"
    (src / "assets").mkdir(parents=True)
    for p in ("keep.py", "gone.py", "assets/icon.svg", "assets/old.png"):
        (src / p).write_text(p)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    for p in (src / "gone.py", src / "assets/old.png"):
        p.unlink()
    _git(repo, "commit", "-qam", "delete")

    dst = tmp_path / "dst"
    (dst / "assets").mkdir(parents=True)
    (dst / "lib").mkdir()
    for p in ("keep.py", "gone.py", "handmade.py", "batch.py.bak-1",
              "assets/icon.svg", "assets/old.png", "assets/handmade.txt",
              "lib/html2text.py", "lib/oldlib.py", "lib/handmade.py"):
        (dst / p).write_text("old " + p)
    return src, dst


def _run(src, dst, blocks):
    script = ("set -euo pipefail\n"
              f'SRC={str(src)!r}; DST={str(dst)!r}\n'
              "static_assets=(assets/icon.svg)\npath_files=(secret-scrub/scrub.py)\nchanged=0\n"
              + "\n".join(_block(b) for b in blocks)
              + '\necho "changed=$changed"; printf "R:%s\\n" "${residues[@]}"\n')
    return subprocess.run(["bash", "-c", script], cwd=src, capture_output=True,
                          text=True, timeout=30)


def _residues(out):
    return sorted(l[2:] for l in out.splitlines() if l.startswith("R:") and l[2:])


def test_scan_picks_only_files_the_repo_deleted(world):
    r = _run(*world, ["residue-scan"])
    assert r.returncode == 0, r.stderr
    assert _residues(r.stdout) == ["assets/old.png", "gone.py"]
    assert "치울 잔재: lib/" in r.stdout
    assert "changed=1" in r.stdout, "잔재만 있는 배포가 '변경 없음'으로 끝나면 영영 안 치워진다"


def test_old_lib_dir_alone_counts_as_change_and_is_removed_whole(world):
    """옛 `lib/` 하나만 남은 배포 사본 — 「변경 없음」으로 빠지지 않고, 손으로 넣은 파일까지 디렉터리째 한 번 지운다."""
    src, dst = world
    for p in ("gone.py", "handmade.py", "assets/old.png", "assets/handmade.txt"):
        (dst / p).unlink()
    r = _run(src, dst, ["residue-scan"])
    assert _residues(r.stdout) == [] and "changed=1" in r.stdout
    r = _run(src, dst, ["residue-scan", "residue-rm"])
    assert r.returncode == 0, r.stderr
    assert not (dst / "lib").exists() and "치움: lib/" in r.stdout
    # 지운 뒤 다시 재면 잔재가 없다 — 「한 번」 지운다
    r = _run(src, dst, ["residue-scan"])
    assert "lib/" not in r.stdout and "changed=0" in r.stdout


def test_secret_scrub_keeps_only_the_deployed_file(world):
    """`secret-scrub/` 은 배포가 관리하는 자리다 — 목록에 없는 파일은 저장소가 지웠거나 뺀 것이면 치운다(이슈 #20019)."""
    src, dst = world
    for d in (src, dst):
        (d / "secret-scrub").mkdir()
        for n in ("scrub.py", "old_rules.py"):
            (d / "secret-scrub" / n).write_text(n)
    _git(src, "add", "-A")
    _git(src, "commit", "-qm", "scrub")
    r = _run(src, dst, ["residue-scan", "residue-rm"])
    assert r.returncode == 0, r.stderr
    assert "secret-scrub/old_rules.py" in _residues(r.stdout) and "secret-scrub/scrub.py" not in _residues(r.stdout)
    assert os.listdir(dst / "secret-scrub") == ["scrub.py"]


def test_scan_warns_but_keeps_hand_placed_files(world):
    r = _run(*world, ["residue-scan"])
    for p in ("handmade.py", "assets/handmade.txt"):
        assert p not in _residues(r.stdout)
        assert f"— {p}, 지우지 않는다" in r.stderr, p


def test_scan_ignores_files_outside_the_managed_places(world):
    r = _run(*world, ["residue-scan"])
    assert "batch.py.bak-1" not in r.stdout + r.stderr


def test_clean_copy_reports_nothing_and_leaves_changed_alone(world):
    src, dst = world
    for p in ("gone.py", "handmade.py", "assets/old.png", "assets/handmade.txt"):
        (dst / p).unlink()
    for f in (dst / "lib").iterdir():
        f.unlink()
    (dst / "lib").rmdir()
    r = _run(src, dst, ["residue-scan"])
    assert r.returncode == 0, r.stderr
    assert _residues(r.stdout) == [] and "changed=0" in r.stdout
    assert r.stderr == ""


def test_empty_managed_dirs_do_not_trip_nounset(world):
    src, dst = world
    for d in ("assets", "lib"):
        for f in (dst / d).iterdir():
            f.unlink()
    r = _run(src, dst, ["residue-scan", "residue-rm"])
    assert r.returncode == 0, r.stderr


def test_rm_removes_residues_and_nothing_else(world):
    src, dst = world
    r = _run(src, dst, ["residue-scan", "residue-rm"])
    assert r.returncode == 0, r.stderr
    left = sorted(os.path.relpath(os.path.join(a, f), dst)
                  for a, _, fs in os.walk(dst) for f in fs)
    assert left == ["assets/handmade.txt", "assets/icon.svg", "batch.py.bak-1",
                    "handmade.py", "keep.py"]
    for p in ("gone.py", "assets/old.png", "lib/"):
        assert f"치움: {p}" in r.stdout


def test_rm_failure_warns_and_does_not_stop_the_deploy(world, tmp_path):
    """잔재 삭제는 새 *.py 를 놓은 뒤·재시작 전이라, 여기서 멈추면 반쯤 된 배포가 남는다."""
    src, dst = world
    script = ("set -euo pipefail\n"
              f"DST={str(dst)!r}\nresidues=(gone.py)\n"
              "rm() { return 1; }\n" + _block("residue-rm") + "\necho after\n")
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and "after" in r.stdout, r.stderr
    assert "잔재를 못 지웠다" in r.stderr


def test_order_scan_before_change_gate_and_rm_after_new_modules_before_restart():
    s = SRC_TEXT
    assert s.index("# >>> residue-scan") < s.index('if [ "$changed" -eq 0 ]')
    assert s.index("# >>> residue-scan") > s.index("static_assets=(")
    rm = s.index("# >>> residue-rm")
    assert s.index('cp -- "${files[@]}"') < rm
    assert "libfiles" not in s and "LIB_SRC" not in s
    assert rm < s.index('systemctl --user restart "${SERVICES[@]}"')
