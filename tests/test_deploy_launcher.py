"""bin/deploy-console 의 launcher 설치(이슈 #1129) — 발사 타깃이 이 머신이면 다르거나 없는 `~/bin` wrapper 를
멈추지 않고 콘솔과 같은 배포에서 까는가.

옛 게이트는 다르면 `exit 1` 로 멈추기만 했다. #1110 이 wrapper 주석 두 줄을 바꾸고 `~/bin` 을 안 깔자 머지 큐의
자동 배포가 다섯 번 연속 rc=1 로 서서 머지된 판 넷이 상주 사본에 안 올라갔다.
스크립트 전체는 돌리지 않는다(배포 사본을 건드리고 상주 서비스를 재시작한다) — `launcher-scan`·`launcher-install`
블록을 떼어 임시 HOME 과 PATH 맨 앞의 가짜 `python3`(run_ssh 만 답한다)로 돌린다.
"""
import os
import subprocess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(HERE, "bin", "deploy-console"), encoding="utf-8") as _f:
    SRC_TEXT = _f.read()

WRAPPERS = ("subexec-claude-run", "hub-term")


def _repo_body(w):
    return f"#!/bin/sh\n# 저장소의 {w}\n"


def _block(name):
    lines = SRC_TEXT.splitlines()
    begin = [i for i, s in enumerate(lines) if s.startswith(f"# >>> {name}")]
    end = [i for i, s in enumerate(lines) if s.startswith(f"# <<< {name}")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], \
        f"{name} 블록의 표식이 한 쌍이어야 테스트가 그 블록을 뗀다"
    return "\n".join(lines[begin[0] + 1:end[0]])


def _home(tmp_path, installed=None):
    """임시 HOME. `installed` 는 {이름: 내용} — `~/bin` 에 미리 깔아 둘 wrapper. None 이면 `~/bin` 자체가 없다."""
    home = tmp_path / "home"
    home.mkdir()
    if installed is not None:
        (home / "bin").mkdir()
        for w, body in installed.items():
            (home / "bin" / w).write_text(body)
    return home


def _run(tmp_path, home, run_ssh="localhost", extra_env=None):
    """두 블록을 임시 SRC 와 주어진 HOME 에서 돌린다."""
    src = tmp_path / "src"
    (src / "bin").mkdir(parents=True)
    for w in WRAPPERS:
        (src / "bin" / w).write_text(_repo_body(w))
        (src / "bin" / w).chmod(0o755)
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "python3").write_text(f"#!/bin/sh\necho {run_ssh}\n")
    (fake / "python3").chmod(0o755)
    script = ("set -euo pipefail\nchanged=0\nSRC=\"$PWD\"\n" + _block("launcher-scan") + "\n"
              + _block("launcher-install") + '\necho "CHANGED=$changed"\necho "RUN_SSH=$run_ssh"\n'
              + 'echo "STALE=${stale_launchers[*]}"\necho PASSED')
    env = dict(os.environ, HOME=str(home), PATH=f"{fake}:{os.environ['PATH']}", **(extra_env or {}))
    return subprocess.run(["bash", "-c", script], cwd=src, env=env, capture_output=True, text=True)


def test_stale_and_missing_wrappers_are_installed_not_a_stop(tmp_path):
    """주석만 다른 wrapper(#1110 의 꼴)와 없는 wrapper 를 깔고 배포를 잇는다."""
    home = _home(tmp_path, {"subexec-claude-run": "#!/bin/sh\n# 옛 주석\n"})
    p = _run(tmp_path, home)
    assert p.returncode == 0 and "PASSED" in p.stdout, p.stderr
    assert "CHANGED=1" in p.stdout, p.stdout
    for w in WRAPPERS:
        assert (home / "bin" / w).read_text() == _repo_body(w), w
        assert os.access(home / "bin" / w, os.X_OK), w
        assert f"설치: ~/bin/{w}" in p.stdout, p.stdout
    assert not [f for f in os.listdir(home / "bin") if ".new." in f], "옆 이름 잔재가 남았다"


def test_missing_bin_dir_is_created(tmp_path):
    home = _home(tmp_path)            # ~/bin 없음
    p = _run(tmp_path, home)
    assert p.returncode == 0, p.stderr
    assert all((home / "bin" / w).read_text() == _repo_body(w) for w in WRAPPERS)


def test_install_swaps_inode_not_in_place_overwrite(tmp_path):
    """도는 중인 bash 는 파일을 조금씩 읽는다 — 제자리 덮기가 아니라 새 inode 로 바꿔 끼워야 한다."""
    home = _home(tmp_path, {"hub-term": "old\n"})
    before = os.stat(home / "bin" / "hub-term").st_ino
    with open(home / "bin" / "hub-term", encoding="utf-8") as holder:   # 도는 쪽이 쥔 옛 파일
        p = _run(tmp_path, home)
        assert p.returncode == 0, p.stderr
        assert os.stat(home / "bin" / "hub-term").st_ino != before
        assert holder.read() == "old\n", "도는 쪽이 쥔 옛 내용이 바뀌었다"


def test_up_to_date_wrappers_change_nothing(tmp_path):
    home = _home(tmp_path, {w: _repo_body(w) for w in WRAPPERS})
    p = _run(tmp_path, home)
    assert p.returncode == 0 and "CHANGED=0" in p.stdout, p
    assert "설치:" not in p.stdout and "갱신:" not in p.stdout, p.stdout


def test_local_run_path_only_owns_hub_term(tmp_path):
    """로컬 길(`run_ssh = "local"`)의 발사 wrapper 는 cli_bin 사본이라 ~/bin 엔 hub-term 만 깐다."""
    home = _home(tmp_path, {})
    p = _run(tmp_path, home, run_ssh="local")
    assert p.returncode == 0, p.stderr
    assert (home / "bin" / "hub-term").exists()
    assert not (home / "bin" / "subexec-claude-run").exists()


def test_remote_target_warns_and_installs_nothing(tmp_path):
    home = _home(tmp_path, {})
    p = _run(tmp_path, home, run_ssh="remote-host")
    assert p.returncode == 0 and "CHANGED=0" in p.stdout, p
    assert "원격(remote-host)" in p.stderr, p.stderr
    assert os.listdir(home / "bin") == []


def test_install_failure_stops_with_fix_hint(tmp_path):
    """~/bin 자리가 디렉터리가 아니면 못 깐다 — 멈추고 손 설치 명령을 안내한다."""
    home = _home(tmp_path)
    (home / "bin").write_text("디렉터리가 아니다\n")
    p = _run(tmp_path, home)
    assert p.returncode == 1 and "PASSED" not in p.stdout, p
    assert "못 깔았다" in p.stderr and "cp " in p.stderr, p.stderr


def test_install_runs_after_every_gate_and_before_console_copy():
    """설치는 게이트(유닛·인증서)와 「변경 없음」 판정을 다 지난 뒤, web/·*.py 복사 앞이어야 한다 — 앞이면
    게이트에 멈춘 배포가 새 wrapper+옛 콘솔을 남기고, 뒤면 「wrapper 를 먼저」 순서가 깨진다."""
    scan = SRC_TEXT.index("# >>> launcher-scan")
    install = SRC_TEXT.index("# >>> launcher-install")
    assert scan < SRC_TEXT.index("# >>> unit-reload") < install
    assert SRC_TEXT.index('if [ "$changed" -eq 0 ]; then') < install
    assert install < SRC_TEXT.index("# >>> web-swap") < SRC_TEXT.index("# >>> core-copy")
    assert "다르거나 없다 — 콘솔이 기대하는 계약이 어긋난다" not in SRC_TEXT, "옛 멈춤 게이트가 남았다"


def test_named_instance_skips_launchers(tmp_path):
    """이름 있는 벌(이슈 #20204 판 2)은 `~/bin` 발사 wrapper 를 깔지 않는다 — 계정에 하나라 기본 벌 배포 몫이다."""
    home = _home(tmp_path, {"subexec-claude-run": "#!/bin/sh\n# 옛 주석\n"})
    p = _run(tmp_path, home, extra_env={"WD_INST": "pub"})
    assert p.returncode == 0 and "PASSED" in p.stdout, p.stderr
    assert "STALE=\n" in p.stdout and "CHANGED=0" in p.stdout, p.stdout
    assert "RUN_SSH=localhost" in p.stdout
    assert "건너뜀: ~/bin 발사 wrapper" in p.stdout and "pub" in p.stdout
    assert (home / "bin" / "subexec-claude-run").read_text() == "#!/bin/sh\n# 옛 주석\n"
    assert not (home / "bin" / "hub-term").exists()
