"""사본 콘솔 비우기 스위치 막이(이슈 #20485 판 3, Task 8 리뷰) — `COPY_ALLOW_OPS`·`COPY_LOCAL_SPAWN` 은 표식 든 사본 자리 안에서만
켜진다. 그 밖이면 비우기 자식이 진짜 /tmp·세션 폴더·상태 자리로 떨어진다. 서버는 띄우지 않고 막이 함수만 잰다."""
import importlib.util
import os
import subprocess
import sys

import pytest

import mirror

HERE = os.path.dirname(os.path.abspath(__file__))
_PATH = os.path.join(HERE, "live", "flow_copy_console.py")
if not os.path.exists(_PATH):  # 발행 트리는 tests/live 를 싣지 않는다(이슈 #2379)
    pytest.skip("tests/live/flow_copy_console.py 없음(발행 트리)", allow_module_level=True)
_spec = importlib.util.spec_from_file_location("flow_copy_console_guard", _PATH)
fcc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fcc)


def _seat(tmp_path, marked=True):
    root = tmp_path / "seat"
    for d in ("fake-tmp", "home/.claude/jobs", "home/.claude/jobs-archive", "home/.watchdog/retention", "run"):
        (root / d).mkdir(parents=True)
    if marked:
        (root / fcc.COPY_MARK).write_text("")
    env = {"COPY_ALLOW_OPS": "retention-plan,retention-clean", "COPY_LOCAL_SPAWN": "1", "COPY_RUN_ROOT": str(root / "run"),
           "WATCHDOG_TMP_SWEEP_ROOT": str(root / "fake-tmp"), "WATCHDOG_CLAUDE_JOBS": str(root / "home/.claude/jobs"),
           "WATCHDOG_CLAUDE_JOBS_ARCHIVE": str(root / "home/.claude/jobs-archive")}
    return root, env, str(root / "home/.watchdog/retention")


def test_copy_holds_no_message_unless_asked():
    """사본 콘솔은 보내기 취소 시간을 0 으로 적는다(이슈 #20705) — `db` 면 사본 값을, 숫자면 그 값을 쓴다."""
    assert fcc.hold_setting({}) == "0" and fcc.hold_setting({"COPY_HOLD_S": "5"}) == "5"
    assert fcc.hold_setting({"COPY_HOLD_S": "db"}) is None
    with pytest.raises(SystemExit):
        fcc.hold_setting({"COPY_HOLD_S": "five"})


def test_split_registry_leaves_live_mirror(tmp_path):
    """세션 등록부를 따로 준 사본은 운영 거울을 안 본다(이슈 #20721). 라이브 등록부를 읽는 사본과 뿌리를 가른 사본은 그대로다."""
    live, run, reg = fcc.live_root(), str(tmp_path / "run"), str(tmp_path / "sess")

    def got(env, home=live):
        fcc.split_mirror(env, run, home)
        return env.get(mirror.ROOT_ENV)
    assert got({"WATCHDOG_CLAUDE_SESSIONS": reg}) == os.path.join(run, "no-mirror")
    assert got({}) is None
    assert got({"WATCHDOG_CLAUDE_SESSIONS": os.path.join(os.path.dirname(live), ".claude", "sessions")}) is None
    assert got({"WATCHDOG_CLAUDE_SESSIONS": reg}, str(tmp_path / "wd")) is None
    assert got({"WATCHDOG_CLAUDE_SESSIONS": reg, mirror.ROOT_ENV: "/m"}) == "/m"


def test_switches_off_need_nothing():
    assert fcc.switch_why({}, "") == ""


def test_marked_seat_passes(tmp_path):
    _root, env, ret = _seat(tmp_path)
    assert fcc.switch_why(env, ret) == ""


def test_other_op_name_is_refused(tmp_path):
    _root, env, ret = _seat(tmp_path)
    why = fcc.switch_why(dict(env, COPY_ALLOW_OPS="retention-plan,slot-down"), ret)
    assert "slot-down" in why and "만 받는다" in why


def test_unmarked_seat_is_refused(tmp_path):
    _root, env, ret = _seat(tmp_path, marked=False)
    assert "표식" in fcc.switch_why(env, ret)


def test_missing_root_falls_to_live_and_is_refused(tmp_path):
    """env 없이 바로 띄우면 실행기 기본값(진짜 /tmp·~/.claude/jobs)이라 거절한다 — 스위치 하나만 줘도 같다."""
    _root, env, ret = _seat(tmp_path)
    for key in ("WATCHDOG_TMP_SWEEP_ROOT", "WATCHDOG_CLAUDE_JOBS", "WATCHDOG_CLAUDE_JOBS_ARCHIVE"):
        assert key in fcc.switch_why({k: v for k, v in env.items() if k != key}, ret)
    assert "config.RETENTION_DIR" in fcc.switch_why(env, "")
    only_spawn = {"COPY_LOCAL_SPAWN": "1"}
    assert fcc.switch_why(only_spawn, ret)


def test_path_outside_marked_seat_is_refused(tmp_path):
    _root, env, ret = _seat(tmp_path)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    why = fcc.switch_why(dict(env, WATCHDOG_CLAUDE_JOBS=str(outside)), ret)
    assert "밖을 가리킨다" in why and "WATCHDOG_CLAUDE_JOBS=" in why
    assert "config.RETENTION_DIR" in fcc.switch_why(env, str(outside))


def test_symlink_out_of_seat_is_refused(tmp_path):
    root, env, ret = _seat(tmp_path)
    outside = tmp_path / "real-jobs"
    outside.mkdir()
    link = root / "home/.claude/link-jobs"
    link.symlink_to(outside)
    assert "밖을 가리킨다" in fcc.switch_why(dict(env, WATCHDOG_CLAUDE_JOBS=str(link)), ret)


def test_line_pump_needs_a_home_of_its_own(tmp_path):
    assert fcc.pump_why({}, fcc.live_root()) == ""
    assert fcc.pump_why({"COPY_LINE_PUMP": "1"}, str(tmp_path)) == ""
    assert "WATCHDOG_HOME" in fcc.pump_why({"COPY_LINE_PUMP": "1"}, fcc.live_root())


@pytest.mark.parametrize("opened", ["", "1"])
def test_copy_console_does_not_pump_the_line(tmp_path, opened):
    """사본 콘솔을 `import console` 바로 앞까지 세워 본다(이슈 #20701) — 펌프는 닫혀 있고, 열어도 저장소 작업의 유닛은 안 뜬다."""
    patch = tmp_path / "patch.py"
    patch.write_text("import batch, linepump\n"
                     "linepump._loop = lambda: None\n"
                     "print('열림' if linepump.start_thread() else '닫힘', batch._spawn_repo_job({'id': 1}, '', None))\n"
                     "raise SystemExit(0)\n")
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "WATCHDOG_HOME": str(home), "COPY_RUN_ROOT": str(tmp_path / "run"), "COPY_PATCH": str(patch), "COPY_LINE_PUMP": opened}
    p = subprocess.run([sys.executable, _PATH, "8399", str(home / "tracker.db")], env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    assert p.stdout.splitlines()[-1] == ("열림 False" if opened else "닫힘 False")
