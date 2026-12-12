"""bin/deploy-console 의 유닛 대조(이슈 #1053, 3단계 판 D) — 켠 소유자 몫만 요구하고, 재시작 대상은
렌더에 무엇이 있든 console.service 하나다(#20219 — 다른 유닛은 손으로 다룬다).

스크립트 전체는 돌리지 않는다(배포 사본을 건드리고 상주 서비스를 재시작한다). `unit-names` 블록과
`unit-check` 블록을 떼어 임시 SRC 에서 돌린다 — 임시 SRC 의 `bin/units` 는 가짜다: `render` 는
`FAKE_DIR/render-out` 을 그대로 내고, `check` 는 `FAKE_DIR/check-rc` 의 코드로 끝나며, 받은 동사와
`WATCHDOG_PLUGIN_PATH` 를 `FAKE_DIR/calls` 에 적는다. 경로 값은 모두 `tmp_path` 아래다."""
import os
import subprocess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(HERE, "bin", "deploy-console"), encoding="utf-8") as _f:
    SRC_TEXT = _f.read()

FAKE_UNITS = r'''import os, sys
d = os.environ["FAKE_DIR"]
with open(os.path.join(d, "calls"), "a") as f:
    f.write(sys.argv[1] + "\t" + os.environ.get("WATCHDOG_PLUGIN_PATH", "<없음>") + "\n")
if sys.argv[1] == "render":
    sys.stdout.write(open(os.path.join(d, "render-out")).read())
    sys.exit(int(open(os.path.join(d, "render-rc")).read()) if os.path.exists(os.path.join(d, "render-rc")) else 0)
if sys.argv[1] == "check":
    rc = int(open(os.path.join(d, "check-rc")).read())
    if rc:
        print("실패: 가짜 대조 실패", file=sys.stderr)
    sys.exit(rc)
sys.exit(9)
'''

RENDER_ALL = "core\tconsole.service\ncore\twatchdog.timer\nhome\tsubexec.service\nhome\tttyd-term.service\n"
RENDER_NO_HOME = "core\tconsole.service\ncore\twatchdog.timer\n"


def _block(name):
    lines = SRC_TEXT.splitlines()
    begin = [i for i, s in enumerate(lines) if s.startswith(f"# >>> {name}")]
    end = [i for i, s in enumerate(lines) if s.startswith(f"# <<< {name}")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], \
        f"{name} 블록의 표식이 한 쌍이어야 테스트가 그 블록을 뗀다"
    return "\n".join(lines[begin[0] + 1:end[0]])


def _run(tmp_path, render_out=RENDER_ALL, check_rc=0, render_rc=0, run_ssh="localhost", sfx=""):
    fake = tmp_path / "fake"
    fake.mkdir(parents=True)
    (fake / "render-out").write_text(render_out, encoding="utf-8")
    (fake / "check-rc").write_text(str(check_rc))
    if render_rc:
        (fake / "render-rc").write_text(str(render_rc))
    src = tmp_path / "src"
    (src / "bin").mkdir(parents=True)
    (src / "bin" / "units").write_text(FAKE_UNITS, encoding="utf-8")
    personal = tmp_path / "personal"
    script = (f"set -euo pipefail\nSERVICES=(console{sfx}.service)\n"
              + (f"WD_SFX={sfx}\n" if sfx else "")
              +
              f'SRC="{src}"\nPERSONAL_SRC="{personal}"\nrun_ssh={run_ssh}\n'
              + _block("unit-names") + "\n" + _block("unit-check") + "\n"
              + 'echo "SERVICES=${SERVICES[*]}"\necho "UNITS=${unit_names[*]}"\necho PASSED')
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env["FAKE_DIR"] = str(fake)
    p = subprocess.run(["bash", "-c", script], cwd=src, env=env, capture_output=True, text=True, timeout=60)
    calls = (fake / "calls").read_text(encoding="utf-8").splitlines() if (fake / "calls").exists() else []
    return p, calls, str(personal)


def _val(out, key):
    return next(l.split("=", 1)[1] for l in out.splitlines() if l.startswith(key + "="))


def test_deploy_restarts_console_only_whatever_is_rendered(tmp_path):
    """렌더에 다른 유닛(개인 묶음의 것 포함)이 있어도 재시작 대상은 늘지도 줄지도 않는다."""
    for sub, render in (("all", RENDER_ALL), ("nohome", RENDER_NO_HOME)):
        p, _calls, _ = _run(tmp_path / sub, render_out=render)
        assert p.returncode == 0 and "PASSED" in p.stdout, p.stderr
        assert _val(p.stdout, "SERVICES") == "console.service"
    p, _calls, _ = _run(tmp_path / "units")
    assert _val(p.stdout, "UNITS") == "console.service watchdog.timer subexec.service ttyd-term.service"


def test_deploy_stops_when_units_check_fails(tmp_path):
    p, calls, personal = _run(tmp_path, check_rc=1)
    assert p.returncode == 1 and "PASSED" not in p.stdout, p
    assert "가짜 대조 실패" in p.stderr
    assert "고치기:" in p.stderr and "bin/units install" in p.stderr and personal in p.stderr, p.stderr
    # 발사 타깃이 원격이면 이 머신의 설치본을 잴 수 없다 — 대조를 건너뛴다(렌더는 한다).
    p, calls, _ = _run(tmp_path / "remote", check_rc=1, run_ssh="remote-host")
    assert p.returncode == 0 and "PASSED" in p.stdout, p.stderr
    assert [c.split("\t")[0] for c in calls] == ["render"]


def test_deploy_stops_when_render_fails(tmp_path):
    p, _calls, _ = _run(tmp_path, render_rc=2)
    assert p.returncode == 1 and "PASSED" not in p.stdout, p
    assert "유닛 렌더 실패" in p.stderr, p.stderr


def test_deploy_passes_personal_src_as_plugin_path(tmp_path):
    p, calls, personal = _run(tmp_path)
    assert p.returncode == 0, p.stderr
    assert calls == [f"render\t{personal}", f"check\t{personal}"], calls


def test_unit_blocks_sit_before_reload_gate_and_restart():
    names = SRC_TEXT.index("# >>> unit-names")
    check = SRC_TEXT.index("# >>> unit-check")
    reload_ = SRC_TEXT.index("# >>> unit-reload")
    assert SRC_TEXT.index('run_ssh="$(python3 -c') < names < check < reload_
    assert reload_ < SRC_TEXT.index('systemctl --user restart "${SERVICES[@]}"')
    assert "for u in systemd/" not in SRC_TEXT                       # 옛 저장소 유닛 고리가 없다


def test_deploy_named_instance_services(tmp_path):
    """이름 있는 벌(이슈 #20204 판 2) — 접미 이름으로 거르고 재시작한다."""
    p, _calls, _ = _run(tmp_path, render_out="core\tconsole-pub.service\n", sfx="-pub")
    assert p.returncode == 0 and "PASSED" in p.stdout, p.stderr
    assert _val(p.stdout, "SERVICES") == "console-pub.service"
