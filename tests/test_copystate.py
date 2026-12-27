"""사본 상태 파일(`copystate.py`, 이슈 #20676) — 보내는 쪽이 쓰고 화면·점검이 읽는다."""
import json
import os
import subprocess
import sys

import pytest

import copystate

NOW = 1_800_000_000.0
MIN, HOUR = 60.0, 3600.0


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))


def _done(pc="lg", at=NOW, ok=True, error=""):
    copystate.begin(pc, at - 10)
    copystate.finish(at, ok, error)


def test_off_when_no_pc():
    s = copystate.status("", NOW)
    assert (s["pc"], s["on"], s["running"], s["late"], s["error"]) == ("", False, False, False, "")
    assert set(s) == {"pc", "on", "ok_at", "started", "running", "first", "late", "error", "steps", "secrets", "secrets_lost", "watch"}


def test_no_history_is_first_and_not_late():
    s = copystate.status("lg", NOW)
    assert (s["on"], s["first"], s["ok_at"], s["started"], s["late"], s["error"]) == (True, True, None, None, False, "")
    assert s["steps"] == [] and s["secrets"] is None


def test_path_under_wdhome(tmp_path):
    copystate.begin("lg", NOW)
    assert copystate.path() == str(tmp_path / "console-copy" / "state.json")
    assert os.path.isfile(copystate.path())
    assert os.stat(copystate.path()).st_mode & 0o777 == 0o600
    assert not [n for n in os.listdir(tmp_path / "console-copy") if n.endswith(".tmp")]


def test_running_then_ok():
    copystate.begin("lg", NOW)
    copystate.step("db", True, NOW + 1, secs=1.5, bytes_=10)
    s = copystate.status("lg", NOW + 2)
    assert (s["running"], s["first"], s["started"]) == (True, True, NOW)
    assert s["steps"] == [{"name": "db", "ok": True, "at": NOW + 1, "secs": 1.5, "err": "", "bytes": 10}]
    copystate.finish(NOW + 3, True)
    s = copystate.status("lg", NOW + 4)
    assert (s["running"], s["first"], s["ok_at"], s["late"], s["error"]) == (False, False, NOW + 3, False, "")


def test_same_step_name_is_replaced():
    copystate.begin("lg", NOW)
    copystate.step("db", False, NOW + 1, err="x")
    copystate.step("db", True, NOW + 2)
    assert [(x["name"], x["ok"]) for x in copystate.status("lg", NOW + 3)["steps"]] == [("db", True)]


def test_error_names_failed_steps_in_one_line():
    copystate.begin("lg", NOW)
    copystate.step("DB", False, NOW + 1, err="디스크가\n모자란다")
    copystate.step("증거", True, NOW + 2)
    copystate.step("저장소", False, NOW + 3)
    copystate.finish(NOW + 4, False)
    assert copystate.status("lg", NOW + 5)["error"] == "DB: 디스크가 모자란다 · 저장소: 까닭 모름"


def test_run_level_error_without_steps():
    _done(ok=False, error="lg 에 닿지 않는다")
    assert copystate.status("lg", NOW)["error"] == "lg 에 닿지 않는다"


def test_failure_keeps_ok_at_and_next_run_keeps_the_error():
    _done(at=NOW)
    _done(at=NOW + 10 * MIN, ok=False, error="끊겼다")
    s = copystate.status("lg", NOW + 11 * MIN)
    assert (s["ok_at"], s["late"], s["error"]) == (NOW, False, "끊겼다")
    copystate.begin("lg", NOW + 20 * MIN)          # 도는 동안에도 앞 회차의 까닭이 남는다
    s = copystate.status("lg", NOW + 21 * MIN)
    assert (s["running"], s["error"]) == (True, "끊겼다")
    copystate.finish(NOW + 22 * MIN, True)
    assert copystate.status("lg", NOW + 23 * MIN)["error"] == ""


def test_late_after_forty_minutes():
    _done(at=NOW)
    assert copystate.status("lg", NOW + 40 * MIN)["late"] is False
    assert copystate.status("lg", NOW + 40 * MIN + 1)["late"] is True


def test_first_copy_is_given_six_hours():
    copystate.begin("lg", NOW)
    assert copystate.status("lg", NOW + 6 * HOUR)["late"] is False
    assert copystate.status("lg", NOW + 6 * HOUR + 1)["late"] is True
    copystate.begin("lg", NOW + 5 * HOUR)          # 6시간은 첫 begin 부터다
    assert copystate.status("lg", NOW + 6 * HOUR + 1)["late"] is True


def test_first_copy_failure_is_late_at_once():
    _done(ok=False, error="x")
    assert copystate.status("lg", NOW + 1)["late"] is True
    copystate.begin("lg", NOW + 10 * MIN)
    assert copystate.status("lg", NOW + 11 * MIN)["late"] is True


def test_dead_run_is_not_running():
    """죽은 프로세스가 남긴 회차는 「도는 중」이 아니다."""
    code = ("import copystate\n"
            f"copystate.begin('lg', {NOW})\n"
            f"copystate.step('DB', False, {NOW + 1}, err='시한')\n")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run([sys.executable, "-c", code], cwd=root, check=True)
    s = copystate.status("lg", NOW + 5)
    assert (s["running"], s["started"]) == (False, NOW)
    assert s["error"] == "DB: 시한 · 지난 회차가 끝나지 않고 끊겼다"


def test_reused_pid_is_not_running():
    copystate.begin("lg", NOW)
    with open(copystate.path(), encoding="utf-8") as f:
        d = json.load(f)
    d["run"]["start"] = "1"                        # 같은 pid, 다른 시작 때
    with open(copystate.path(), "w", encoding="utf-8") as f:
        json.dump(d, f)
    assert copystate.status("lg", NOW)["running"] is False


def test_changing_pc_starts_over():
    _done()
    assert copystate.status("x1", NOW)["first"] is True
    assert copystate.status("x1", NOW)["ok_at"] is None
    copystate.begin("x1", NOW + 1)
    assert copystate.status("x1", NOW + 2)["first"] is True
    assert copystate.status("lg", NOW + 2)["ok_at"] is None


def test_secrets_are_per_pc_and_do_not_reset_history():
    _done()
    copystate.secrets("x1", {"a.env": "3:1"}, NOW + 1)
    assert copystate.status("lg", NOW + 2)["ok_at"] == NOW
    assert copystate.status("lg", NOW + 2)["secrets"] is None
    assert copystate.status("x1", NOW + 2)["secrets"] == {"a.env": "3:1"}
    copystate.begin("x1", NOW + 3)
    assert copystate.status("x1", NOW + 4)["secrets"] == {"a.env": "3:1"}
    copystate.secrets("x1", {}, NOW + 5)           # 「놓았는데 파일이 없다」는 「안 놓았다」와 다르다
    assert copystate.status("x1", NOW + 6)["secrets"] == {}


def test_step_and_finish_without_begin_do_nothing():
    copystate.step("DB", True, NOW)
    copystate.finish(NOW, True)
    assert copystate.status("lg", NOW)["ok_at"] is None


@pytest.mark.parametrize("body", ["{", "[]", '{"pc": "lg", "run": 3}', '{"pc": "lg", "ok_at": "어제"}', ""])
def test_broken_file_is_not_green(body):
    os.makedirs(os.path.dirname(copystate.path()), exist_ok=True)
    with open(copystate.path(), "w", encoding="utf-8") as f:
        f.write(body)
    s = copystate.status("lg", NOW)
    assert (s["late"], s["first"], s["running"]) == (True, True, False)
    assert "상태 파일을 못 읽었다" in s["error"]
    assert copystate.status("", NOW)["late"] is False
    copystate.begin("lg", NOW)                     # 다음 회차가 새로 쓰지만 다 된 사본이 나올 때까지 늦음이다
    s = copystate.status("lg", NOW)
    assert (s["error"], s["late"], s["secrets_lost"]) == ("", True, True)
    copystate.finish(NOW + 1, True)
    s = copystate.status("lg", NOW + 2)
    assert (s["late"], s["secrets_lost"]) == (False, True)
    copystate.secrets("lg", {"token": "1-2"}, NOW + 3)
    assert copystate.status("lg", NOW + 4)["secrets_lost"] is False


def test_a_chosen_pc_without_any_round_becomes_late():
    """배치 잡이 꺼져 회차가 한 번도 안 열린 관제소 — 「첫 사본을 기다리는 중」이 끝없이 가면 안 된다."""
    copystate.chosen("lg", NOW)
    copystate.chosen("lg", NOW + HOUR)
    assert copystate.status("lg", NOW + 6 * HOUR)["late"] is False
    assert copystate.status("lg", NOW + 6 * HOUR + 1)["late"] is True
    _done(at=NOW + 7 * HOUR)
    copystate.chosen("lg", NOW + 7 * HOUR + 1)
    assert copystate.status("lg", NOW + 7 * HOUR + 2)["ok_at"] == NOW + 7 * HOUR
    copystate.chosen("x1", NOW + 8 * HOUR)         # PC 를 바꾸면 그때부터 센다
    s = copystate.status("x1", NOW + 13 * HOUR)
    assert (s["ok_at"], s["late"]) == (None, False)


def test_light_imports():
    """화면과 5분 tick 이 읽는 모듈이라 무거운 모듈을 싣지 않는다."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = "import sys, copystate; print(sorted(m for m in ('config','tracker','defaults','pcs','batch') if m in sys.modules))"
    r = subprocess.run([sys.executable, "-c", code], cwd=root, check=True, capture_output=True, text=True)
    assert r.stdout.strip() == "[]"
