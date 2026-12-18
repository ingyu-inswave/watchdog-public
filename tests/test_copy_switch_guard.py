"""사본 콘솔 비우기 스위치 막이(이슈 #20485 판 3, Task 8 리뷰) — `COPY_ALLOW_OPS`·`COPY_LOCAL_SPAWN` 은 표식 든 사본 자리 안에서만
켜진다. 그 밖이면 비우기 자식이 진짜 /tmp·세션 폴더·상태 자리로 떨어진다. 서버는 띄우지 않고 막이 함수만 잰다."""
import importlib.util
import os

import pytest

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
