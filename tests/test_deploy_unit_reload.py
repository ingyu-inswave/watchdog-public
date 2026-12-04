"""bin/deploy-console 의 daemon-reload 누락 게이트(판 B 머지 전 리뷰) — 유닛 파일은 같은데 systemd 가
옛 정의를 쥐고 있으면 재시작 전에 멈추는가.

유닛 드리프트 검사(`bin/units check`)는 파일만 잰다. 복사하고 `daemon-reload` 를 빠뜨리면 restart 가 옛 정의로
떠 콘솔이 `WATCHDOG_PLUGIN_PATH` 없이 돌고, 개인 플러그인이 「플러그인 꺼짐」도 없이 빠진다.
스크립트 전체는 돌리지 않는다(배포 사본을 건드리고 상주 서비스를 재시작한다) — `unit-reload`
블록을 떼어 PATH 맨 앞의 가짜 `systemctl` 로 돌린다(진짜 systemctl 에는 닿지 않는다).
"""
import os
import subprocess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(HERE, "bin", "deploy-console"), encoding="utf-8") as _f:
    SRC_TEXT = _f.read()

FAKE_SYSTEMCTL = """#!/bin/sh
# 가짜 systemctl — 받은 인자를 적고, 마지막 인자(유닛)의 NeedDaemonReload 를 FAKE_DIR 에서 읽는다.
echo "$@" >> "$FAKE_DIR/calls"
[ -f "$FAKE_DIR/fail" ] && exit 1
for last; do :; done
if [ -f "$FAKE_DIR/need-$last" ]; then cat "$FAKE_DIR/need-$last"; else echo no; fi
"""


def _block():
    lines = SRC_TEXT.splitlines()
    begin = [i for i, s in enumerate(lines) if s.startswith("# >>> unit-reload")]
    end = [i for i, s in enumerate(lines) if s.startswith("# <<< unit-reload")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], \
        "unit-reload 블록의 표식이 한 쌍이어야 테스트가 그 블록을 뗀다"
    return "\n".join(lines[begin[0] + 1:end[0]])


def _run(tmp_path, run_ssh="localhost", need=None, fail=False):
    """블록을 임시 SRC 에서 가짜 systemctl 로 돌린다 → (CompletedProcess, 호출 목록). 켠 소유자의 유닛 이름
    (`unit_names`, 앞의 `unit-names` 블록이 `bin/units render` 로 짓는다)은 둘로 세운다."""
    fake = tmp_path / "fake"
    (fake / "bin").mkdir(parents=True)
    sc = fake / "bin" / "systemctl"
    sc.write_text(FAKE_SYSTEMCTL)
    sc.chmod(0o755)
    for unit, value in (need or {}).items():
        (fake / f"need-{unit}").write_text(value + "\n")
    if fail:
        (fake / "fail").write_text("")
    src = tmp_path / "src"
    src.mkdir(parents=True)
    script = ("set -euo pipefail\nSERVICES=(console.service subexec.service)\n"
              "unit_names=(console.service mangru-pull.service)\n"
              f"run_ssh={run_ssh}\n" + _block() + "\necho PASSED")
    env = dict(os.environ, FAKE_DIR=str(fake), PATH=f"{fake / 'bin'}:{os.environ['PATH']}")
    p = subprocess.run(["bash", "-c", script], cwd=src, env=env, capture_output=True, text=True)
    calls = (fake / "calls").read_text().splitlines() if (fake / "calls").exists() else []
    return p, calls


def test_all_units_loaded_passes_and_asks_every_unit(tmp_path):
    p, calls = _run(tmp_path)
    assert p.returncode == 0 and "PASSED" in p.stdout, p.stderr
    asked = {c.split()[-1] for c in calls}
    assert asked == {"console.service", "subexec.service", "mangru-pull.service"}, calls
    assert all(c.startswith("--user show -p NeedDaemonReload --value ") for c in calls), calls


def test_stale_unit_definition_stops_before_restart(tmp_path):
    p, _ = _run(tmp_path, need={"console.service": "yes"})
    assert p.returncode == 1 and "PASSED" not in p.stdout, p
    assert "console.service" in p.stderr and "systemctl --user daemon-reload" in p.stderr, p.stderr


def test_stale_repo_only_unit_stops_too(tmp_path):
    """재시작 대상이 아닌 켠 소유자의 유닛(타이머가 부르는 서비스 등)도 옛 정의면 멈춘다."""
    p, _ = _run(tmp_path, need={"mangru-pull.service": "yes"})
    assert p.returncode == 1 and "mangru-pull.service" in p.stderr, p.stderr


def test_unreadable_systemctl_is_a_failure_not_a_pass(tmp_path):
    p, _ = _run(tmp_path, fail=True)
    assert p.returncode == 1 and "PASSED" not in p.stdout, p
    assert "NeedDaemonReload 를 못 읽었다" in p.stderr, p.stderr


def test_remote_launch_target_still_checks_the_restarted_services(tmp_path):
    """발사 타깃이 원격이어도 재시작은 이 머신이다 — SERVICES 는 늘 잰다(켠 소유자의 유닛은 안 잰다)."""
    p, calls = _run(tmp_path, run_ssh="remote-host", need={"subexec.service": "yes"})
    assert p.returncode == 1 and "subexec.service" in p.stderr, p.stderr
    p, calls = _run(tmp_path / "ok", run_ssh="remote-host")
    assert p.returncode == 0, p.stderr
    assert {c.split()[-1] for c in calls} == {"console.service", "subexec.service"}, calls


def test_gate_sits_before_any_copy_or_restart_at_top_level():
    begin = SRC_TEXT.index("# >>> unit-reload")
    assert SRC_TEXT.index('WATCHDOG_PLUGIN_PATH="$PERSONAL_SRC" python3 bin/units check') < begin
    assert begin < SRC_TEXT.index('if [ "$changed" -eq 0 ]')
    assert begin < SRC_TEXT.index('cp -- "${files[@]}"')
    assert begin < SRC_TEXT.index('systemctl --user restart "${SERVICES[@]}"')
    loop = [l for l in _block().splitlines() if l.startswith("for n in")]
    assert loop == ['for n in "${reload_units[@]}"; do'], loop   # run_ssh 분기 밖(최상위)


def test_units_that_load_personal_slots_read_plugin_path_from_site(tmp_path):
    """개인 자리를 headless 로 싣는 유닛 — 감시 timer(`tick.py`, home 의 tick), 배치 timer(`batch.py`, home 의
    알림 조각), 폰 명령 채널(`subexec.py`, home 의 동작 목록) — 은 개인 플러그인 경로를 사이트 설정
    `[plugins] path` 에서 받는다(결정 1049.f3, 이슈 #1053). 유닛 env 에 박지 않는다.

    빠뜨려도 오류 줄이 없다. tick 은 핵심 다섯만 돌고 성공으로 끝나 인프라 감시가 멈추고, 배치는
    알림 줄을 기본 `bin/notify` 로 채워 폰 대신 기본 발송처로 보낸다(판 C 머지 전 리뷰 실측). 그래서
    env 가 없는 프로세스에서 `config.plugin_path()` 가 사이트 값을 돌려주는지까지 잰다.

    유닛은 소유자의 템플릿이다 — `units.templates` 로 모든 소유자의 것을 읽는다. 개인 템플릿(subexec)은
    저장소의 개인 디렉터리를 바깥 플러그인 경로로 줘야 보이고, 그 디렉터리가 없는 트리면 개인 몫
    단언만 건너뛴다."""
    import json
    import sys

    import units
    personal = os.path.join(os.path.dirname(HERE), "watchdog-personal")
    has_personal = os.path.isdir(personal)
    env = {"WATCHDOG_PLUGIN_PATH": personal if has_personal else ""}
    loaders = []
    for _owner, n, path in units.templates(env=env):
        if not n.endswith(".service"):
            continue
        with open(path, encoding="utf-8") as f:
            lines = [l.strip() for l in f]
        if any(l.startswith("ExecStart=") and l.endswith(("/tick.py", "/batch.py", "/subexec.py"))
               for l in lines):
            loaders.append(n)
            assert not [l for l in lines if l.startswith("Environment=WATCHDOG_PLUGIN_PATH")], n
    want = ["batch.service", "subexec.service", "watchdog.service"]
    assert sorted(loaders) == (want if has_personal else [n for n in want if n != "subexec.service"]), loaders
    site = tmp_path / "site.toml"
    site.write_text(f'[plugins]\npath = ["{tmp_path / "p"}"]\n', encoding="utf-8")
    child_env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    child_env.update(WATCHDOG_SITE=str(site), HOME=str(tmp_path))
    p = subprocess.run([sys.executable, "-c", "import json, config; print(json.dumps(config.plugin_path()))"],
                       cwd=HERE, env=child_env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [str(tmp_path / "p")]
