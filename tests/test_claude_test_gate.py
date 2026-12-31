"""`bin/claude-test` — 관제소 작업 레포 머지 게이트 래퍼(이슈 #170, 독립 리뷰 I4 · 레인은 이슈 #2294 판 A 작업 4).

여기서 재는 건 하나다: **안 돈 레인이 초록으로 안 읽히나.** 종료코드만 보는
래퍼면 이 파일의 절반이 통과한다 — `bin/esq-test` 가 gradle 에서 겪은 것과
같은 함정이라(`test SKIPPED` + `BUILD SUCCESSFUL`) 같은 모양으로 막는다.
"""
import fcntl
import glob
import importlib.machinery
import importlib.util
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import threading

import pytest

import gatefail

HERE = os.path.dirname(os.path.abspath(__file__))
WD = os.path.dirname(HERE)
GATE = os.path.join(WD, "bin", "claude-test")


@pytest.fixture
def gate(monkeypatch):
    # 이 파일은 타워의 환경(표지 없음)을 전제로 쓴다. PC 가 돌린 전체 시험은 표지 둘(`pcagent.run_env`)을 물려받아
    # `lane_timeout` 이 1800 을 내므로, 지워 두지 않으면 PC 에서만 진다(이슈 #20228 판 4, 12-11 lg 실측).
    monkeypatch.delenv("WATCHDOG_PCRUN_PC", raising=False)
    monkeypatch.delenv("WATCHDOG_PCRUN_INSIDE", raising=False)
    loader = importlib.machinery.SourceFileLoader("claude_test_gate", GATE)
    spec = importlib.util.spec_from_loader("claude_test_gate", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    # 관제소 레인은 묶음 여럿으로 나뉘어 돈다(이슈 #20770). 대역 subprocess 로 레인 하나의 판정을 재는 시험이 대부분이라 한 판으로 둔다 — 묶음은
    # 아래 「관제소 레인의 묶음」 절이 `real_parts` 로 잰다.
    m.real_parts, m._parts = m._parts, lambda: [([], {})]
    return m


def _cp(rc, out=""):
    return subprocess.CompletedProcess(["x"], rc, stdout=out, stderr="")


# ── pytest 레인 ──────────────────────────────────────────────────────

def test_pytest_lane_is_green_only_when_something_actually_passed(gate,
                                                                  monkeypatch):
    monkeypatch.setattr(gate.subprocess, "run",
                        lambda *a, **k: _cp(0, "12 passed in 1.0s\n"))
    assert gate.run_pytest()[0] is True


def test_pytest_lane_rejects_a_run_that_collected_nothing(gate, monkeypatch):
    """**수집 0건은 통과가 아니다.** 경로 오타·수집 오류가 'nothing to do' 로
    접히면 큐는 아무것도 검증 안 한 브랜치를 초록으로 민다."""
    monkeypatch.setattr(gate.subprocess, "run",
                        lambda *a, **k: _cp(0, "no tests ran in 0.01s\n"))
    ok, summary, _failed, _flaky = gate.run_pytest()
    assert ok is False
    assert "수집 0건" in summary


def test_pytest_lane_rejects_a_nonzero_exit(gate, monkeypatch):
    monkeypatch.setattr(gate.subprocess, "run",
                        lambda *a, **k: _cp(1, "1 failed, 2 passed\n"))
    assert gate.run_pytest()[0] is False


def test_pytest_lane_rejects_a_timeout(gate, monkeypatch):
    def boom(*a, **k):
        raise subprocess.TimeoutExpired(["pytest"], 1)
    monkeypatch.setattr(gate.subprocess, "run", boom)
    ok, summary, failed, _flaky = gate.run_pytest()
    assert ok is False and "타임아웃" in summary
    assert failed == []


# ── red 의 이름(이슈 #712) ───────────────────────────────────────────
# 큐 483 은 "1 failed, 5935 passed" 한 줄만 남기고 졌다. 5936개 중 어느
# 하나인지가 로그에 없어서 재현이 유일한 길이었고, 재현이 안 돼 이름은 끝내
# 안 나왔다. 아래 셋은 그 줄이 다시 사라지지 않게 한다.

def test_pytest_lane_asks_pytest_to_name_its_failures(gate, monkeypatch):
    """`-rf` 가 빠지면 단문 요약이 안 찍혀 `FAILED` 줄 자체가 안 생긴다 —
    이름을 남기는 계약의 입구라 인자 자체를 잰다."""
    seen = {}

    def spy(argv, *a, **k):
        seen["argv"] = argv
        return _cp(0, "1 passed in 1.0s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    gate.run_pytest()
    assert "-rfE" in seen["argv"], \
        "`-rf` 만이면 오류(ERROR — 픽스처·수집 예외) 난 테스트는 이름이 안 찍힌다"
    assert "--color=no" in seen["argv"], \
        "색이 켜지면 `FAILED` 줄 앞에 이스케이프가 붙어 이름이 안 잡힌다"


def test_pytest_lane_carries_the_failed_nodeids(gate, monkeypatch):
    out = ("F.\n"
           "=========================== short test summary info ===========\n"
           "FAILED tests/test_a.py::test_x - AssertionError: 졌다\n"
           "1 failed, 1 passed in 2.0s\n")
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: _cp(1, out))
    ok, _summary, failed, _flaky = gate.run_pytest()
    assert ok is False
    assert failed == ["FAILED tests/test_a.py::test_x - AssertionError: 졌다"]


def test_pytest_lane_carries_the_errored_nodeids(gate, monkeypatch):
    """오류(ERROR)도 진 테스트다(이슈 #773). #768 게이트가 "3 errors" 만
    남기고 이름을 안 내서, 재실행이 초록이 되자 원인을 확인할 길이 없었다."""
    out = ("E.\n"
           "=========================== short test summary info ===========\n"
           "FAILED tests/test_a.py::test_x - AssertionError: 졌다\n"
           "ERROR tests/test_b.py::test_y - RuntimeError: 픽스처가 터졌다\n"
           "1 failed, 1 passed, 1 error in 2.0s\n")
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: _cp(1, out))
    ok, _summary, failed, _flaky = gate.run_pytest()
    assert ok is False
    assert failed == [
        "FAILED tests/test_a.py::test_x - AssertionError: 졌다",
        "ERROR tests/test_b.py::test_y - RuntimeError: 픽스처가 터졌다"]


def test_error_lines_share_the_cap_and_the_color_strip(gate):
    text = "\n".join(
        [f"\x1b[31mERROR\x1b[0m tests/t.py::e{i} - boom" for i in range(15)]
        + [f"FAILED tests/t.py::f{i} - boom" for i in range(10)])
    got = gate.failed_lines(text)
    assert got[0] == "ERROR tests/t.py::e0 - boom"
    assert len(got) == gate.FAILED_LINES_MAX + 1
    assert got[-1] == "… 외 5건"


def test_failed_lines_survive_color_escapes(gate):
    """`FORCE_COLOR` 가 선 셸에서 돌면 pytest 는 파이프에도 색을 낸다 —
    실측(2026-09-21): `\x1b[31mFAILED\x1b[0m tests/…`. 앞의 한 글자 때문에
    이름이 통째로 안 잡히는데, 빈 목록은 '진 게 없다' 와 구별이 안 된다."""
    text = ("\x1b[31mFAILED\x1b[0m tests/test_a.py::\x1b[1mtest_x\x1b[0m"
            " - AssertionError: 졌다\n")
    assert gate.failed_lines(text) == [
        "FAILED tests/test_a.py::test_x - AssertionError: 졌다"]


def test_failed_lines_are_capped_so_one_line_stays_readable(gate):
    text = "\n".join(f"FAILED tests/t.py::t{i} - boom" for i in range(25))
    got = gate.failed_lines(text)
    assert len(got) == gate.FAILED_LINES_MAX + 1
    assert got[-1] == "… 외 5건"


def test_red_output_prints_the_failed_nodeids(gate, monkeypatch, capsys):
    """게이트 로그(`~/.watchdog/merge-gate/<id>.log`)에 남는 건 이 stdout
    뿐이다 — 여기 안 찍히면 사람이 `/merge/<id>/log` 를 열어도 이름이 없다."""
    monkeypatch.setattr(gate, "run_pytest",
                        lambda: (False, "rc=1 · 1 failed", ["FAILED a::b - x"], []))
    monkeypatch.setattr(gate, "run_diff_report", lambda: (True, "3 passed", [], []))
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "진 테스트 · FAILED a::b - x" in out


# ── 플러그인 훅 레인(이슈 #2294 판 A 작업 4, spec 3.4) ─────────────────
# 세션 쪽 플러그인의 훅(`claude-plugin/hooks/`)을 재는 그물 셋이 claude-home `hooks/` 에서 `tests/plugin_hooks/` 로 왔다.
# 각자 독립 스크립트라 종료코드로 센다 — 훅 레인(이제 claude-home 게이트 몫)과 같은 규칙이다.

def _plugin_hooks_dir(gate, monkeypatch, tmp_path):
    wd = tmp_path / "wd"
    d = wd / "tests" / "plugin_hooks"
    d.mkdir(parents=True)
    monkeypatch.setattr(gate, "WD", str(wd))
    return d


def test_plugin_hooks_lane_is_red_when_it_finds_no_files(gate, monkeypatch, tmp_path):
    """**파일 0개는 초록이 아니다** — 경로가 어긋난 것이지 통과가 아니다."""
    _plugin_hooks_dir(gate, monkeypatch, tmp_path)
    ok, summary, _f, _fl = gate.run_plugin_hooks()
    assert ok is False and "0개" in summary


def test_plugin_hooks_lane_is_red_when_one_file_fails(gate, monkeypatch, tmp_path):
    d = _plugin_hooks_dir(gate, monkeypatch, tmp_path)
    (d / "test_ok.py").write_text("raise SystemExit(0)\n")
    (d / "test_bad.py").write_text("print('졌다'); raise SystemExit(3)\n")
    ok, summary, failed, _fl = gate.run_plugin_hooks()
    assert ok is False
    assert "test_bad.py(rc=3 · 졌다)" in summary
    assert "test_ok.py" not in summary, "통과한 파일까지 실패로 세면 안 된다"
    assert failed == ["test_bad.py(rc=3 · 졌다)"]


def test_plugin_hooks_lane_is_green_when_every_file_exits_zero(gate, monkeypatch, tmp_path):
    d = _plugin_hooks_dir(gate, monkeypatch, tmp_path)
    for n in ("test_a.py", "test_b.py"):
        (d / n).write_text("raise SystemExit(0)\n")
    (d / "helper.py").write_text("raise SystemExit(9)\n")          # test_*.py 만 그물이다
    ok, summary, _f, _fl = gate.run_plugin_hooks()
    assert ok is True and summary == "2/2 파일 rc=0"


def test_plugin_hooks_lane_pins_the_console_env_and_this_tree(gate, monkeypatch, tmp_path):
    """훅 그물 하나(worktree-archive-guard)가 관제소 `config.MERGE_REPOS` 를 싣는다 — diff-report 레인과 같은 값으로
    고정한다(이슈 #1050). 훅이 찾는 관제소 트리(`WATCHDOG_TREE`)는 이 트리다 — 부르는 셸의 값(main 체크아웃)을 쓰면
    브랜치의 훅 코드가 한 줄도 안 돈다(#750 과 같은 모양)."""
    d = _plugin_hooks_dir(gate, monkeypatch, tmp_path)
    (d / "test_env.py").write_text(
        "import json, os\n"
        "print(json.dumps({k: os.environ.get(k) for k in ('WATCHDOG_PLUGIN_PATH', 'WATCHDOG_PLUGINS',"
        " 'WATCHDOG_SITE', 'WATCHDOG_TREE')}))\n"
        "raise SystemExit(7)\n")
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", "/elsewhere")
    monkeypatch.setenv("WATCHDOG_SITE", "/elsewhere/site.toml")
    monkeypatch.setenv("WATCHDOG_TREE", "/elsewhere/tree")
    ok, summary, _f, _fl = gate.run_plugin_hooks()
    import json
    env = json.loads(summary.split("(rc=7 · ", 1)[1].rsplit(")", 1)[0])
    assert ok is False
    assert env["WATCHDOG_PLUGIN_PATH"] == ""
    assert env["WATCHDOG_PLUGINS"] == ",".join(gate.console_plugins())
    assert env["WATCHDOG_SITE"] != "/elsewhere/site.toml" and not os.path.exists(env["WATCHDOG_SITE"])
    assert env["WATCHDOG_TREE"] == gate.WD


def test_plugin_hooks_lane_runs_the_real_moved_nets_from_this_tree(gate, monkeypatch):
    """옮겨 온 셋이 실제로 이 자리에 있고 플러그인 원본(`claude-plugin/hooks/`)을 직접 싣는다 — claude-home 의 호환
    심링크(전환 커밋이 지운다)를 거치면 그 날 이 레인이 빨갛다."""
    seen = []

    def spy(argv, *a, **k):
        seen.append((argv[1], k.get("cwd")))
        return _cp(0, "ok\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    ok, summary, _f, _fl = gate.run_plugin_hooks()
    d = os.path.join(gate.WD, "tests", "plugin_hooks")
    assert ok and summary == "3/3 파일 rc=0"
    assert sorted(f for f, _cwd in seen) == ["test_code_inbox.py", "test_session_issue_context.py",
                                             "test_worktree_archive_guard.py"]
    assert {cwd for _f, cwd in seen} == {d}
    hooks = os.path.join(gate.WD, "claude-plugin", "hooks")
    for name in ("test_code_inbox.py", "test_session_issue_context.py", "test_worktree_archive_guard.py"):
        src = open(os.path.join(d, name), encoding="utf-8").read()
        assert "claude-plugin" in src, f"{name} 가 플러그인 원본 자리를 짓지 않는다"
    assert os.path.isfile(os.path.join(hooks, "code-inbox.py"))


def test_lanes_hooks_and_laptop_run_are_gone():
    """훅·laptop-run 레인과 노트북 이음매는 claude-home 게이트(`scripts/claude-home-test`)로 갔다(spec 3.4) — 관제소
    게이트는 claude-home 자리를 부르지 않는다. 함수가 남으면 claude-home 게이트가 빌려 쓰는 길이 다시 생긴다."""
    src = open(GATE, encoding="utf-8").read()
    for name in ("def run_hooks", "def run_laptop_run", "def delegate_target", "LAPTOP_RUN", "os.execve"):
        assert name not in src, name


# ── 판정 줄 ──────────────────────────────────────────────────────────

def test_marks_are_printed_only_for_lanes_that_ran(gate, monkeypatch, capsys):
    """게이트가 읽는 건 이 줄들이다(선언 `.watchdog/repo.toml` 의 `[gate].marks`).
    **레인이 실패하면 그 레인의 마크가 없어야 한다** — 있으면 워커가 안 돈
    레인을 돈 것으로 읽는다."""
    monkeypatch.setattr(gate, "run_pytest",
                        lambda: (False, "안 돌았다", [], []))
    monkeypatch.setattr(gate, "run_diff_report", lambda: (True, "3 passed", [], []))
    rc = gate.main()
    out = capsys.readouterr().out
    assert rc == 1
    assert "pytest : 실행됨" not in out, "실패한 레인이 실행됨으로 찍혔다"
    assert "plugin-hooks : 실행됨" in out
    assert "판정 : RED" in out


def test_lane_lines_come_in_the_declared_order(gate, monkeypatch, capsys):
    """작업 레포 게이트의 레인(spec 3.4) — 발행 게이트와 짧은 점검(이슈 #20121), 관제소 pytest, 프로젝트 플러그인, 개인
    플러그인, 플러그인 훅, diff-report. 머지 진행 화면의 기본 단계 목록(`gate_stages.DEFAULT_STAGES["claude"]`)이 이 순서를 그린다."""
    import gate_stages
    _all_lanes_green(gate, monkeypatch)
    assert gate.main() == 0
    out = capsys.readouterr().out
    names = [l.split(" : ")[0].removeprefix("[claude-test] ") for l in out.splitlines() if " : " in l]
    assert names == ["pubgate", "개인점검", "spk", "짧은점검", "pytest", "plugin-" + "-".join(gate.PROJECT_PLUGINS),
                     "plugin-personal", "plugin-hooks", "diff-report", "off-plugins", "door", "판정"]
    assert gate_stages.gate_plan("claude") == tuple(names[3:11])
    assert gate_stages.DEFAULT_LANES["claude"] == tuple(names[:3])


def test_without_a_personal_bundle_the_personal_lane_is_skipped_not_red(gate, monkeypatch, capsys):
    """개인 묶음이 없는 체크아웃(공개 레포 클론 — `config.PERSONAL_SRC` 빈 값)은 「건너뜀」 줄만 찍는다(spec 3.4). 판정은
    그대로 초록이고, 마크(`plugin-personal : 실행됨`)가 빠지므로 그 마크를 요구하는 선언(작성자의 것)만 빨강이 된다."""
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "PERSONAL", "")
    monkeypatch.setattr(gate, "run_plugin_personal", lambda: pytest.fail("개인 묶음이 없는데 레인을 돌렸다"))
    assert gate.main() == 0
    out = capsys.readouterr().out
    assert "[claude-test] plugin-personal : 건너뜀 · " in out
    assert "plugin-personal : 실행됨" not in out and out.splitlines()[-1] == "[claude-test] 판정 : 초록"


def test_personal_place_follows_the_config_rule(gate, monkeypatch, tmp_path):
    """개인 묶음 자리는 `config.PERSONAL_SRC` 와 같은 규칙(`sitecfg.personal_src`) — env 가 이기고, 없으면 형제
    `watchdog-personal`(디렉터리가 있을 때만), 없으면 빈 값이다. 관제소 트리 밖 형제 글자를 박지 않는다."""
    import config
    assert gate.PERSONAL == config.PERSONAL_SRC
    monkeypatch.setenv("WATCHDOG_PERSONAL_SRC", str(tmp_path / "mine"))
    assert gate.personal_dir() == str(tmp_path / "mine")
    monkeypatch.delenv("WATCHDOG_PERSONAL_SRC")
    wd = tmp_path / "repo"
    wd.mkdir()
    assert gate.personal_dir(str(wd)) == ""
    (tmp_path / "watchdog-personal").mkdir()
    assert gate.personal_dir(str(wd)) == str(tmp_path / "watchdog-personal")


def test_root_is_the_tree_when_it_is_the_git_root(gate, tmp_path):
    """잴 저장소 뿌리(`ROOT`) — 관제소 디렉터리가 git 뿌리(`.git` 이 있다)면 그 자리, 아니면 두 단 위(1단계 꼴: claude-home
    안 `tools/watchdog`)."""
    own = tmp_path / "watchdog"
    (own / ".git").mkdir(parents=True)
    assert gate.root_of(str(own)) == str(own)
    nested = tmp_path / "home" / "tools" / "watchdog"
    nested.mkdir(parents=True)
    assert gate.root_of(str(nested)) == str(tmp_path / "home")
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text("gitdir: /x\n")           # 워크트리의 `.git` 은 파일이다
    assert gate.root_of(str(wt)) == str(wt)
    assert gate.ROOT == gate.root_of(gate.WD)


def test_green_output_carries_every_mark_the_queue_reads(gate, monkeypatch,
                                                         capsys):
    """마크 목록이 실제 출력과 갈리면 게이트가 영영 red 다 — 계약의 양쪽을
    한 그물에서 맞춘다. 마크는 작업 레포 자기 선언(`.watchdog/repo.toml`)의 것이다(spec 3.4 표)."""
    import tomllib
    monkeypatch.setattr(gate, "run_pytest",
                        lambda: (True, "2396 passed", [], []))
    monkeypatch.setattr(gate, "run_diff_report", lambda: (True, "302 passed", [], []))
    assert gate.main() == 0
    out = capsys.readouterr().out
    for mark in tomllib.loads(_work_repo_decl(gate))["gate"]["marks"]:
        assert mark in out, f"게이트가 읽는 마크가 출력에 없다: {mark}"
    assert "diff-report : 실행됨 · 302 passed" in out
    assert "plugin-hooks : 실행됨 · 3/3 파일 rc=0" in out


# ── diff-report 레인(이슈 #731 C2 리뷰 I3) ───────────────────────────
# 관제소가 diff_report 를 모듈로 싣는데 그 스위트는 게이트 밖이었다. 큐는 이
# 레인도 다른 두 레인처럼 제 줄(`diff-report : 실행됨`)로 읽는다 — 게이트
# 워크트리가 base 를 먼저 병합하고 돌므로(merge_worker.run_gate) 이 판이 main 에
# 들어간 뒤로는 옛 브랜치도 새 claude-test 로 돌아 그 줄을 찍는다.

def test_diff_report_lane_runs_that_suite(gate, monkeypatch):
    seen = {}

    def spy(argv, *a, **k):
        seen["argv"], seen["cwd"] = argv, k.get("cwd")
        return _cp(0, "302 passed in 22.0s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    ok, summary, _failed, _flaky = gate.run_diff_report()
    assert ok is True and summary == "302 passed in 22.0s"
    assert seen["cwd"] == os.path.join(gate.WD, "diff-report")
    assert os.path.isfile(os.path.join(seen["cwd"], "test_proof.py")), \
        "레인이 가리키는 자리에 diff-report 그물이 없다"
    assert "-rfE" in seen["argv"] and "--color=no" in seen["argv"]


def test_diff_report_lane_pins_plugin_path_and_missing_site(gate, monkeypatch):
    """diff-report 레인은 `config.py` 를 경로로 싣는다(`load_repo_specs`). 바깥 플러그인 경로와 사이트
    설정을 물려받으면 머신마다 머지 저장소 목록이 갈린다(이슈 #1050 펼침 ②) — 관제소 레인과 같은 값
    (바깥 경로 없음, 관제소 레인의 켤 목록)과 없는 site.toml 로 고정한다. 부르는 셸의 값은 무시한다."""
    seen = {}

    def spy(argv, *a, **k):
        seen["env"] = k.get("env")
        return _cp(0, "302 passed in 22.0s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", "/elsewhere")
    monkeypatch.setenv("WATCHDOG_SITE", "/elsewhere/site.toml")
    assert gate.run_diff_report()[0] is True
    env = seen["env"]
    assert env is not None
    assert env["WATCHDOG_PLUGIN_PATH"] == ""               # 관제소 레인과 같다 — 바깥 경로 없음(4단계 판 A)
    assert env["WATCHDOG_PLUGINS"] == ",".join(gate.console_plugins())
    assert env["WATCHDOG_SITE"] != "/elsewhere/site.toml"
    assert not os.path.exists(env["WATCHDOG_SITE"])
    assert env.get("PATH") == os.environ.get("PATH")      # 나머지 env 는 그대로 물려준다


def test_pytest_lane_pins_the_console_lane_env(gate, monkeypatch):
    """관제소 레인은 바깥 경로 없이, 프로젝트 플러그인을 뺀 켤 목록으로 돈다(4단계 판 A) — 루트 conftest 가
    읽는 두 변수(`WATCHDOG_TEST_*`)를 명시한다. 나머지 env 는 물려준다."""
    seen = {}

    def spy(argv, *a, **k):
        seen["env"] = k.get("env")
        return _cp(0, "1 passed in 1.0s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    monkeypatch.setenv("WATCHDOG_TEST_PLUGIN_PATH", "/elsewhere")
    gate.run_pytest()
    env = seen["env"]
    assert env["WATCHDOG_TEST_PLUGIN_PATH"] == ""
    assert env["WATCHDOG_TEST_PLUGINS"].split(",") == gate.console_plugins()
    assert not set(gate.console_plugins()) & set(gate.PROJECT_PLUGINS)
    assert env.get("PATH") == os.environ.get("PATH")


def test_diff_report_lane_is_red_when_its_directory_is_missing(gate, monkeypatch,
                                                               tmp_path):
    # diff-report 자리는 `pubgate.lane1_runs(WD)` 가 짓는다 — 관제소 디렉터리를 빈 자리로 돌린다.
    monkeypatch.setattr(gate, "WD", str(tmp_path / "없음"))
    ok, summary, failed, _flaky = gate.run_diff_report()
    assert ok is False and "없다" in summary and failed == []


def test_diff_report_lane_rejects_a_run_that_collected_nothing(gate, monkeypatch):
    monkeypatch.setattr(gate.subprocess, "run",
                        lambda *a, **k: _cp(0, "no tests ran in 0.01s\n"))
    ok, summary, _failed, _flaky = gate.run_diff_report()
    assert ok is False and "수집 0건" in summary


def test_a_red_diff_report_lane_turns_the_verdict_red(gate, monkeypatch, capsys):
    """관제소·플러그인 훅 레인이 초록이어도 이 레인이 지면 판정은 RED, 종료코드 1 이고 이
    레인의 마크(`diff-report : 실행됨`)도 안 찍힌다 — 큐는 셋 다로 이 레인을 본다."""
    monkeypatch.setattr(gate, "run_pytest", lambda: (True, "5997 passed", [], []))
    monkeypatch.setattr(gate, "run_diff_report",
                        lambda: (False, "rc=1 · 1 failed", ["FAILED test_proof.py::t - x"], []))
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "판정 : RED" in out and "판정 : 초록" not in out
    assert "diff-report : 실행됨" not in out
    assert "diff-report : 실패 · rc=1 · 1 failed" in out
    assert "diff-report 진 테스트 · FAILED test_proof.py::t - x" in out


def test_diff_report_line_cannot_stand_in_for_the_console_lane(gate, monkeypatch,
                                                               capsys):
    """마크는 부분 글자로 읽힌다 — 이 레인 줄이 `pytest : 실행됨` 을 품으면 관제소
    레인이 안 돌아도 그 마크가 채워진다. 줄 이름을 바꾸면 여기서 빨갛다."""
    monkeypatch.setattr(gate, "run_pytest", lambda: (False, "안 돌았다", [], []))
    monkeypatch.setattr(gate, "run_diff_report", lambda: (True, "302 passed", [], []))
    gate.main()
    out = capsys.readouterr().out
    assert "pytest : 실행됨" not in out and "plugin-hooks : 실행됨" in out


# ── 잘못 불린 사본(이슈 #750) ────────────────────────────────────────
# 잴 트리는 cwd 가 아니라 스크립트 위치로 정해진다. 워크트리에서 본 체크아웃
# 사본을 부르면 main 을 재고 초록을 낸다 — #717 이 그 초록을 브랜치 증적으로
# 적었다. 아래는 진짜 git 저장소 두 벌로 그 경우만 경고가 뜨는지 잰다.

def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True,
                   capture_output=True, text=True)


@pytest.fixture
def repo_pair(tmp_path):
    """본 체크아웃 `main` + 그 워크트리 `wt` + 남남인 저장소 `other`."""
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    _git(main, "-c", "user.email=t@t", "-c", "user.name=t",
         "commit", "-q", "--allow-empty", "-m", "init")
    wt = tmp_path / "wt"
    _git(main, "worktree", "add", "-q", "-b", "br", str(wt))
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    for tree in (main, wt):             # 종류를 선언하는 파일 — 없으면 `send_argv` 가 안 보낸다
        (tree / ".watchdog").mkdir()
        (tree / ".watchdog" / "repo.toml").touch()
    return main, wt, other


def test_warns_when_called_from_another_worktree_of_the_same_repo(
        gate, monkeypatch, repo_pair):
    """1단계 꼴 — 관제소가 저장소 뿌리 아래 하위 디렉터리다. 고쳐 부를 명령은 그 워크트리의 같은 하위 자리다."""
    main, wt, _other = repo_pair
    monkeypatch.setattr(gate, "ROOT", str(main))
    monkeypatch.setattr(gate, "WD", str(main / "tools" / "watchdog"))
    (wt / "sub").mkdir()
    warn = gate.wrong_tree_warning(str(wt / "sub"))
    assert warn is not None, "워크트리에서 main 사본을 불렀는데 조용하다"
    assert str(main) in warn and str(wt) in warn
    assert os.path.join(str(wt), "tools", "watchdog", "bin",
                        "claude-test") in warn, "고쳐 부를 명령이 없다"


def test_warning_points_at_the_root_command_when_the_tree_is_the_repo(gate, monkeypatch, repo_pair):
    """관제소가 제 레포의 뿌리면(전환 뒤) 고쳐 부를 명령은 `<워크트리>/bin/claude-test` 다(spec 6절 4)."""
    main, wt, _other = repo_pair
    monkeypatch.setattr(gate, "ROOT", str(main))
    monkeypatch.setattr(gate, "WD", str(main))
    warn = gate.wrong_tree_warning(str(wt))
    assert warn is not None and warn.endswith("python3 " + os.path.join(str(wt), "bin", "claude-test"))


def test_silent_when_cwd_is_the_measured_tree(gate, monkeypatch, repo_pair):
    """**워커 게이트가 이 모양이다**(cwd=<게이트 워크트리>/tools/watchdog 에서
    그 워크트리의 사본을 부른다) — 여기서 뜨면 게이트 로그마다 경고가 붙는다."""
    main, wt, _other = repo_pair
    monkeypatch.setattr(gate, "ROOT", str(wt))
    assert gate.wrong_tree_warning(str(wt)) is None
    monkeypatch.setattr(gate, "ROOT", str(main))
    assert gate.wrong_tree_warning(str(main)) is None


def test_silent_outside_the_repo(gate, monkeypatch, repo_pair, tmp_path):
    """다른 저장소·저장소 밖에서 부르는 건 헷갈릴 여지가 없다 — 알리지 않는다."""
    main, _wt, other = repo_pair
    monkeypatch.setattr(gate, "ROOT", str(main))
    assert gate.wrong_tree_warning(str(other)) is None
    bare = tmp_path / "plain"
    bare.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    assert gate.wrong_tree_warning(str(bare)) is None


def test_warning_keeps_every_mark_and_the_exit_code(gate, monkeypatch,
                                                    capsys):
    """경고는 덤이다 — 레인 줄·판정·종료코드를 바꾸지 않고, 게이트가 읽는
    마크를 흉내 내지도 않는다. 앞(멈출 기회)과 끝(꼬리 인용)에 한 번씩."""
    import tomllib
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda cwd=None: "엉뚱")
    monkeypatch.setattr(gate, "run_pytest",
                        lambda: (True, "2396 passed", [], []))
    monkeypatch.setattr(gate, "run_diff_report",
                        lambda: (True, "302 passed", [], []))
    assert gate.main() == 0
    lines = capsys.readouterr().out.splitlines()
    warns = [l for l in lines if l == "[claude-test] 경고 : 엉뚱"]
    assert len(warns) == 2
    assert lines[0] == warns[0] and lines[-2] == warns[1]
    for mark in tomllib.loads(_work_repo_decl(gate))["gate"]["marks"]:
        assert mark not in warns[0]
        assert any(mark in l for l in lines)


def test_pytest_lane_also_collects_plugin_tests(gate, monkeypatch):
    """일반 팀 플러그인 테스트(`plugins/*/tests/`)도 관제소 레인 pytest 한 번에 든다(이슈 #929). 따로 두면
    머지 게이트가 그 테스트를 조용히 안 돈다. 프로젝트 플러그인 테스트는 이 레인에 없다(4단계 판 A —
    레인 (2) 가 잰다)."""
    seen = {}

    def spy(argv, *a, **k):
        seen["argv"] = argv
        return _cp(0, "1 passed in 1.0s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    gate.run_pytest()
    assert "tests/" in seen["argv"]
    # 관제소 트리로 옮긴 커밋 마스커(결정 1083.6)도 이 레인이 모은다 — 빠지면 그 테스트가 어느 레인에서도 안 돈다
    assert "secret-scrub/tests/" in seen["argv"]
    assert os.path.isdir(os.path.join(gate.WD, "secret-scrub", "tests"))
    assert gate.console_plugins(), "일반 팀 플러그인이 하나도 안 잡혔다"
    for name in gate.console_plugins():
        assert os.path.join("plugins", name, "tests") in seen["argv"], name
    for name in gate.PROJECT_PLUGINS:
        assert os.path.join("plugins", name, "tests") not in seen["argv"], name


# ── 레인 셋(4단계 판 A, 결정 1083.12) ─────────────────────────────────

def test_claude_test_runs_three_lanes(gate, monkeypatch, tmp_path):
    """pytest 레인 셋 — (1) 관제소: `tests/`+`secret-scrub/tests`+일반 팀 플러그인, 바깥 경로 없음 (2) 프로젝트 플러그인: 그
    플러그인 tests, 켤 목록 = (1)+프로젝트 플러그인, 바깥 경로 없음 (3) 개인: `watchdog-personal/*/tests`,
    바깥 경로 = 개인 디렉터리, 켤 목록 = 찾은 것 전부. 셋 다 관제소 디렉터리에서 돈다. 트리는 `tmp_path` 의
    가짜다(팀 플러그인 하나·프로젝트 플러그인 하나·개인 플러그인 하나)."""
    wd, personal = tmp_path / "wd", tmp_path / "personal"
    for d in (wd / "plugins" / "team1", wd / "plugins" / "proj1"):
        (d / "tests").mkdir(parents=True)
        (d / "plugin.py").write_text("", encoding="utf-8")
    (personal / "mine" / "tests").mkdir(parents=True)
    monkeypatch.setattr(gate, "WD", str(wd))
    monkeypatch.setattr(gate, "PERSONAL", str(personal))
    monkeypatch.setattr(gate, "PROJECT_PLUGINS", ("proj1",))
    seen = []

    def spy(argv, *a, **k):
        seen.append((argv, k.get("cwd"), k.get("env")))
        return _cp(0, "3 passed in 1.0s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    assert gate.console_plugins() == ["team1"]
    assert gate.run_pytest()[0] and gate.run_plugin_project()[0] and gate.run_plugin_personal()[0]
    (a1, c1, e1), (a2, c2, e2), (a3, c3, e3) = seen
    assert c1 == c2 == c3 == str(wd)
    assert a1[3:6] == ["tests/", "secret-scrub/tests/", os.path.join("plugins", "team1", "tests")]
    assert e1["WATCHDOG_TEST_PLUGIN_PATH"] == "" and e1["WATCHDOG_TEST_PLUGINS"] == "team1"
    assert a2[3] == os.path.join("plugins", "proj1", "tests") and "tests/" not in a2
    assert e2["WATCHDOG_TEST_PLUGIN_PATH"] == "" and e2["WATCHDOG_TEST_PLUGINS"] == "team1,proj1"
    assert a3[3] == os.path.relpath(str(personal / "mine" / "tests"), str(wd)) and "tests/" not in a3
    assert e3["WATCHDOG_TEST_PLUGIN_PATH"] == str(personal) and "WATCHDOG_TEST_PLUGINS" not in e3


# ── 기본으로 꺼진 플러그인의 레인(#20632) ────────────────────────────

def _tree(tmp_path, monkeypatch, gate, off=()):
    """팀 플러그인 `team1` 과 표식 든 `off` 들이 든 가짜 관제소 트리를 `gate.WD` 로 건다."""
    wd = tmp_path / "wd"
    for name in ("team1", *off):
        (wd / "plugins" / name / "tests").mkdir(parents=True)
        (wd / "plugins" / name / "plugin.py").write_text("", encoding="utf-8")
    for name in off:
        (wd / "plugins" / name / "OFF_BY_DEFAULT").write_text("", encoding="utf-8")
    monkeypatch.setattr(gate, "WD", str(wd))
    return wd


def test_marked_plugin_is_left_out_of_the_console_lane(gate, monkeypatch, tmp_path):
    wd = _tree(tmp_path, monkeypatch, gate, off=("off1",))
    assert gate.console_plugins() == ["team1"]
    assert gate.pubgate.off_plugins(str(wd)) == ["off1"]
    core = next(r for r in gate.pubgate.lane1_runs(str(wd), gate.PROJECT_PLUGINS) if r.name == "core")
    assert core.env["WATCHDOG_TEST_PLUGINS"] == "team1"
    assert os.path.join("plugins", "off1", "tests") not in core.targets


def test_off_plugin_lane_runs_each_marked_plugin_alone(gate, monkeypatch, tmp_path):
    """플러그인마다 따로 돌고 합산한다 — 앞의 것이 지고 뒤의 것이 초록이어도 레인은 진다."""
    wd = _tree(tmp_path, monkeypatch, gate, off=("off1", "off2"))
    seen = []
    lost = "FAILED plugins/off1/tests/test_a.py::test_x - boom"

    def spy(argv, *a, **k):
        seen.append((argv, k.get("cwd"), k.get("env")))
        if k["env"]["WATCHDOG_TEST_PLUGINS"] == "off1":
            return _cp(1, lost + "\n1 failed, 2 passed in 1.0s\n")
        return _cp(0, "3 passed in 1.0s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    state, summary, failed, flaky = gate.run_off_plugins()
    assert state == "실패" and flaky == []
    assert failed == [lost]
    assert "off1: rc=1" in summary and "off2: 3 passed" in summary and summary.index("off1:") < summary.index("off2:")
    firsts = {}
    for argv, cwd, env in seen:                       # off1 은 재실행까지 두 번이다
        firsts.setdefault(env["WATCHDOG_TEST_PLUGINS"], (argv, cwd, env))
    assert sorted(firsts) == ["off1", "off2"]
    for name, (argv, cwd, env) in firsts.items():
        assert cwd == str(wd) and argv[3] == os.path.join("plugins", name, "tests") and "tests/" not in argv
        assert env["WATCHDOG_TEST_PLUGIN_PATH"] == ""


def test_rerun_of_off_plugins_turns_on_only_the_plugin_of_the_name(gate, monkeypatch, tmp_path, capfd):
    """`--rerun off-plugins=` 는 레인처럼 진 플러그인 하나만 켠다 — 둘을 함께 켜면 레인과 다른 것을 잰다(#20632)."""
    wd = _tree(tmp_path, monkeypatch, gate, off=("off1", "off2"))
    (wd / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda cwd=None: None)
    args = []
    for name in ("off1", "off2"):
        (wd / "plugins" / name / "tests" / f"test_{name}.py").write_text(
            "import os\n\n\ndef test_env():\n"
            f"    assert os.environ['WATCHDOG_TEST_PLUGINS'] == '{name}'\n", encoding="utf-8")
        args.append(f"off-plugins=plugins/{name}/tests/test_{name}.py::test_env")
    args.append("off-plugins=plugins/off2/tests/test_none.py::test_env")
    assert _again(gate, capfd, *args) == (0, _lines((args[0], "통과"), (args[1], "통과"), (args[2], "없음")))


def test_off_plugin_lane_without_marked_plugins_is_skipped_and_keeps_the_verdict(real_off_lane, gate, monkeypatch,
                                                                                tmp_path, capsys):
    _all_lanes_green(gate, monkeypatch)
    _tree(tmp_path, monkeypatch, gate)
    assert gate.run_off_plugins()[0] == "건너뜀"
    assert gate.main() == 0
    out = capsys.readouterr().out
    assert "[claude-test] off-plugins : 건너뜀 · " in out
    assert "off-plugins : 실행됨" not in out and out.splitlines()[-1] == "[claude-test] 판정 : 초록"


def test_red_off_plugin_lane_is_red(gate, monkeypatch, capsys):
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_off_plugins", lambda: ("실패", "off1: rc=1", ["FAILED x::y"], []))
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "[claude-test] off-plugins 진 테스트 · FAILED x::y" in out
    assert out.splitlines()[-1] == "[claude-test] 판정 : RED"


# ── DB 문 레인(#20676) ───────────────────────────────────────────────

def test_door_lane_is_the_console_lane_through_the_door(gate, real_door_lane, monkeypatch):
    """관제소 레인과 자리와 env 가 같고 문 변수만 더한다. 목록의 파일은 이 트리에 있어야 한다 — 지운 시험이 조용히 빠지지 않게."""
    seen = []

    def spy(argv, *a, **k):
        seen.append((argv, k))
        return _cp(0, "300 passed in 40.00s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    monkeypatch.delenv("WATCHDOG_TEST_DOOR", raising=False)
    assert gate.run_door() == ("실행됨", "300 passed in 40.00s", [], [])
    assert gate.run_pytest()[0]
    (argv, door), (_argv, core) = seen
    assert tuple(argv[3:3 + len(gate.DOOR_TESTS)]) == tuple(gate.DOOR_TESTS)
    assert door["cwd"] == core["cwd"] == gate.WD
    assert door["env"] == {**core["env"], "WATCHDOG_TEST_DOOR": "1"}
    assert all(os.path.isfile(os.path.join(gate.WD, t)) for t in gate.DOOR_TESTS)
    assert not set(gate.DOOR_TESTS) & set(gate.PRECHECK), "짧은 점검에는 넣지 않는다"


def test_door_lane_counts_only_in_the_full_run(gate, monkeypatch, capsys):
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_door", lambda: ("실패", "rc=1 · 1 failed", ["FAILED tests/test_tracker.py::t - x"], []))
    assert gate.main(["--only", "precheck"]) == 0
    assert "door :" not in capsys.readouterr().out
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "[claude-test] door : 실패 · " in out and "door 진 테스트 · FAILED tests/test_tracker.py::t" in out
    assert not any(m.startswith("door") for m in gate_marks_declared(gate)), "선언 marks 에는 넣지 않는다"


def test_door_lane_is_skipped_when_every_lane_goes_through_the_door(gate, real_door_lane, monkeypatch):
    monkeypatch.setenv("WATCHDOG_TEST_DOOR", "1")
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: pytest.fail("돌면 안 된다"))
    assert gate.run_door()[0] == "건너뜀"


def test_door_flag_is_taken_from_anywhere(gate):
    assert gate.take_door(["--no-stop", "--door"]) == (["--no-stop"], True)
    assert gate.take_door(["--here"]) == (["--here"], False)


def test_plugin_lanes_are_red_without_their_tests(gate, monkeypatch):
    """테스트 디렉터리가 없으면 플러그인 레인은 초록이 아니다 — 경로가 어긋난 것이지 통과가 아니다."""
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: pytest.fail("돌면 안 된다"))
    monkeypatch.setattr(gate, "PERSONAL", "/nonexistent/personal")
    monkeypatch.setattr(gate, "PROJECT_PLUGINS", ("no_such_plugin",))
    assert gate.run_plugin_project()[0] is False
    assert gate.run_plugin_personal()[0] is False


def test_lane_marks_do_not_contain_core_mark(gate, monkeypatch, capsys):
    """마크는 부분 글자로 읽힌다 — 새 두 줄이 `pytest : 실행됨` 을 품으면 관제소 레인이 안 돌아도 그 마크가
    채워진다. 관제소 레인이 지고 두 플러그인 레인이 초록인 출력에 그 마크가 없어야 한다."""
    monkeypatch.setattr(gate, "run_pytest", lambda: (False, "안 돌았다", [], []))
    monkeypatch.setattr(gate, "run_diff_report", lambda: (True, "302 passed", [], []))
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "pytest : 실행됨" not in out
    assert "plugin-personal : 실행됨" in out
    assert any(l.startswith("[claude-test] plugin-") and ": 실행됨" in l and "personal" not in l
               for l in out.splitlines())
    for line in out.splitlines():
        if line.startswith("[claude-test] plugin-"):
            assert "pytest" not in line.split(" : ")[0]


def test_red_plugin_lane_turns_the_verdict_red(gate, monkeypatch, capsys):
    monkeypatch.setattr(gate, "run_pytest", lambda: (True, "5997 passed", [], []))
    monkeypatch.setattr(gate, "run_diff_report", lambda: (True, "302 passed", [], []))
    monkeypatch.setattr(gate, "run_plugin_personal",
                        lambda: (False, "rc=1 · 1 failed", ["FAILED x::t - y"], []))
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "plugin-personal : 실행됨" not in out and "판정 : RED" in out
    assert "plugin-personal 진 테스트 · FAILED x::t - y" in out


def test_red_plugin_hooks_lane_turns_the_verdict_red(gate, monkeypatch, capsys):
    """플러그인 훅 레인만 져도 판정은 RED, 종료코드 1 이다 — 큐는 빠진 마크로도 막지만 `--green` 증적의 판정 줄이
    거짓이 되면 안 된다(최종 리뷰 M7)."""
    monkeypatch.setattr(gate, "run_pytest", lambda: (True, "5997 passed", [], []))
    monkeypatch.setattr(gate, "run_diff_report", lambda: (True, "302 passed", [], []))
    monkeypatch.setattr(gate, "run_plugin_hooks", lambda: (False, "1/3 파일 rc!=0", [], []))
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "plugin-hooks : 실행됨" not in out
    assert out.splitlines()[-1] == "[claude-test] 판정 : RED"


def test_pinned_env_has_no_personal_path(gate, monkeypatch):
    """diff-report·훅 레인의 env 는 관제소 레인과 같다 — 바깥 경로가 비고, 켤 목록에 프로젝트 플러그인이
    없다. 부르는 셸의 값(배포 뒤 콘솔이 물려주는 개인 경로)은 무시한다."""
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", gate.PERSONAL)
    monkeypatch.setenv("WATCHDOG_PLUGINS", ",".join(gate.PROJECT_PLUGINS))
    env = gate._pinned_env()
    assert env["WATCHDOG_PLUGIN_PATH"] == ""
    assert not set(env["WATCHDOG_PLUGINS"].split(",")) & set(gate.PROJECT_PLUGINS)
    assert not any("watchdog-personal" in v for k, v in env.items() if k.startswith("WATCHDOG_"))


# ── 레인 대역 ────────────────────────────────────────────────────────

_REAL_LANE_TESTS = {"test_precheck_never_waits_behind_the_other_lanes", "test_plugin_hooks_start_no_new_file_after_the_stop",
                    "test_precheck_lane_runs_the_listed_files_like_the_console_lane",     # #20121
                    "test_personal_precheck_runs_the_listed_files_like_the_personal_lane",
                    "test_personal_lane_runs_in_parallel_when_xdist_is_there",
                    "test_personal_precheck_drops_a_missing_file_and_says_so",
                    "test_personal_precheck_without_files_is_skipped",
                    "test_rerun_uses_the_cwd_and_env_of_that_lane",
                    # 기본으로 꺼진 플러그인의 레인 자체 테스트(#20632)
                    "test_off_plugin_lane_runs_each_marked_plugin_alone",
                    "test_rerun_of_off_plugins_turns_on_only_the_plugin_of_the_name",
                    # 화자 식별 시험 레인 자체 테스트(이슈 #20520)
                    "test_spk_lane_runs_with_its_own_python_like_the_console_lane",
                    "test_spk_lane_is_skipped_without_the_venv_and_says_so",
                    "test_spk_lane_in_the_short_check_runs_only_when_spk_changed",
                    "test_rerun_of_spk_without_the_venv_is_not_measured",
                    "test_claude_test_runs_three_lanes",
                    "test_plugin_lanes_are_red_without_their_tests",
                    "test_personal_place_follows_the_config_rule",          # 진짜 `PERSONAL` 값을 잰다
                    # 플러그인 훅 레인 자체 테스트(이슈 #2294 판 A 작업 4) — 가짜 트리·대역 subprocess 에 진짜 `run_plugin_hooks`
                    "test_plugin_hooks_lane_is_red_when_it_finds_no_files",
                    "test_plugin_hooks_lane_is_red_when_one_file_fails",
                    "test_plugin_hooks_lane_is_green_when_every_file_exits_zero",
                    "test_plugin_hooks_lane_pins_the_console_env_and_this_tree",
                    "test_plugin_hooks_lane_runs_the_real_moved_nets_from_this_tree",
                    # 발행 게이트 레인 자체 테스트(#1953) — 가짜 트리에 진짜 `run_pubgate`
                    "test_pubgate_lane_is_red_on_a_customer_name_and_never_prints_it",
                    "test_pubgate_lane_is_green_without_the_name",
                    "test_pubgate_lane_without_the_name_list_is_skipped_not_green",
                    "test_pubgate_lane_with_an_empty_name_list_is_skipped_not_green",     # #1961
                    "test_pubgate_lane_folds_an_exception_into_red",
                    "test_only_pubgate_on_a_customer_name_is_red_with_file_and_line"}     # #2285


@pytest.fixture
def real_off_lane():
    """이 인자를 받은 시험에서는 `_stub_slow_lanes` 가 `run_off_plugins` 를 대역으로 바꾸지 않는다."""


@pytest.fixture
def real_door_lane():
    """이 인자를 받은 시험에서는 `_stub_slow_lanes` 가 `run_door` 를 대역으로 바꾸지 않는다."""


@pytest.fixture(autouse=True)
def _stub_slow_lanes(request, monkeypatch):
    """`gate.main()` 을 부르는 테스트가 짧은 점검과 진짜 플러그인 레인 셋(프로젝트·개인·플러그인 훅), 발행 게이트를 돌리지 않게
    한다(결정 7) — 안 막으면 테스트 안에서 자식 pytest 가 프로젝트·개인 플러그인 스위트를, 자식 스크립트가 훅 그물을
    통째로 돈다. 레인 자체 테스트만 원래 함수를 쓴다. `gate` 픽스처를 쓰지 않는 테스트는 건드리지 않는다."""
    if "gate" not in request.fixturenames or request.node.originalname in _REAL_LANE_TESTS:
        return
    g = request.getfixturevalue("gate")
    # 개인 레인이 도는 꼴을 전제로 둔다 — 개인 묶음이 없는 사본(공개 레포·`bin/publish` 의 pytest 사본)에서는
    # `PERSONAL` 이 빈 값이라 main 이 개인 레인을 건너뛴다(그 꼴은 따로 잰다 — `test_without_a_personal_bundle_…`).
    monkeypatch.setattr(g, "PERSONAL", "/stub/watchdog-personal")
    monkeypatch.setattr(g, "run_precheck", lambda *a: (True, "307 passed in 30.00s", [], []))
    monkeypatch.setattr(g, "run_precheck_personal", lambda *a: ("실행됨", "114 passed in 5.00s", [], []))
    monkeypatch.setattr(g, "run_spk", lambda *a: ("실행됨", "130 passed in 5.00s", [], []))
    monkeypatch.setattr(g, "run_plugin_project", lambda: (True, "512 passed", [], []))
    monkeypatch.setattr(g, "run_plugin_personal", lambda: (True, "140 passed", [], []))
    monkeypatch.setattr(g, "run_plugin_hooks", lambda: (True, "3/3 파일 rc=0", [], []))
    if "real_off_lane" not in request.fixturenames:
        monkeypatch.setattr(g, "run_off_plugins", lambda: ("건너뜀", "표식 든 플러그인이 없다", [], []))
    if "real_door_lane" not in request.fixturenames:
        monkeypatch.setattr(g, "run_door", lambda: ("실행됨", "300 passed in 40.00s", [], []))
    monkeypatch.setattr(g, "run_pubgate", lambda root=None, names_file=None:
                        ("실행됨", "비밀 0 · 리터럴 0 · 고객사 0 in 30.00s", []))


# ── 실제 claude-home 선언(`.watchdog/repo.toml`)(P2 #1155 Task 11) ─────────────────
# 선언 원문의 마크를 읽는다 — flaky 줄이 그 마크를 품지 않는지 재는 데 쓴다(아래 `gate_marks_declared`). 선언과 게이트
# 출력·노트북 클라이언트 마크의 대조는 선언이 가리키는 claude-home 게이트(`scripts/claude-home-test`) 쪽 시험이 잰다
# (이슈 #2294 판 A 작업 5 — 선언의 게이트가 claude-test 를 불러 줄을 옮겨 찍고 제 레인을 더한다).

def _declared_claude_marks(gate):
    import tomllib
    with open(os.path.join(gate.ROOT, ".watchdog", "repo.toml"), "rb") as f:
        marks = tomllib.load(f)["gate"]["marks"]
    assert marks, "선언의 [gate].marks 가 비었다 — 빈 목록이면 종료코드만 보는 게이트가 된다"
    return marks


# ── 작업 레포 선언(관제소 트리의 `.watchdog/repo.toml`, 이슈 #2294 판 A 작업 9, spec 3.6) ─────────────
# 관제소가 제 레포가 되는 날 뿌리 선언이 될 파일이다. claude-home 에서는 뿌리가 아니라 아무도 읽지 않으니, 쓴 날부터
# 큐가 받을 꼴인지와 그 [gate] 마크가 claude-test 초록 출력에 다 있는지를 여기서 잰다(옛 claude-home 선언에 대던
# 마크 대조를 이 선언으로 옮겼다 — spec 3.4 표). 발행본에는 `.watchdog/` 가 빠지므로(`pubgate.PUBLISH_EXCLUDE`)
# 선언이 없으면 건너뛴다.

# 아직 레인이 없는 선언 마크 — 레인을 새로 선언에 올릴 때만 잠시 채운다(레인이 생기면 아래 시험이 빨갛게 비우라고 한다).
PENDING_LANE_MARKS = set()


def _work_repo_decl(gate):
    # 「작업 체크아웃인데 선언이 없으면 빨강」 갈래는 두지 않는다 — `helpers.is_work_checkout` 이 바로 이 선언이 있는지로
    # 가르니 그 갈래는 닿지 않는다(이슈 #20360, `test_pc_cli` 의 같은 고침 #20359).
    p = os.path.join(gate.WD, ".watchdog", "repo.toml")
    if not os.path.isfile(p):
        pytest.skip("작업 레포 선언이 없는 사본(발행본)")
    with open(p, encoding="utf-8") as f:
        return f.read()


def test_work_repo_declaration_validates(gate):
    """큐가 base 커밋본에서 읽는 그 검증(`repos.validate_manifest`)을 오류 없이 지난다 — 전환 날 큐가 잠기지 않는다."""
    import repos
    m, err = repos.validate_manifest(_work_repo_decl(gate), base="main")
    assert err == "" and m is not None, err
    assert m["gate"]["cmd"] == ["bin/claude-test", "--here"] and m["gate"]["cwd"] == ""
    # 요청마다 도는 것은 짧은 점검이고 전체 시험은 main 에서 3시간마다다(이슈 #20121)
    quick = m["gate"]["quick"]
    assert quick["cmd"] == ["bin/claude-test", "--only", "precheck"]
    # 부하로 시한을 넘긴 짧은 점검은 워커가 끊어야 보류다 — 안쪽 시한이 먼저 터지면 빨강으로 읽혀 수리 세션이 뜬다
    assert quick["timeout"] < gate.PRECHECK_TIMEOUT_SEC
    # 머지 워커가 싣거나 차례를 주는 파일 — 깨지면 큐가 선다(이슈 #20701)
    assert {"merge_worker.py", "lineseat.py", "linepump.py", "pcrun.py", "pcs.py", "heavyline.py"} <= set(quick["full_paths"])
    for p in quick["full_paths"]:           # 이름이 바뀐 파일은 조용히 짧은 점검만 받는다
        assert glob.glob(os.path.join(gate.WD, p), recursive=True), f"full_paths 에 맞는 파일이 없다: {p}"
    import repo_jobs
    assert [t.key for t in repo_jobs.tasks_of(m) if t.trigger == "merge"] == []
    pub = repo_jobs.find(m, "schedule", "public-publish")
    assert pub.run == ["bin/main-check"] and pub.lock is False     # 머지 줄 락을 쥐지 않는다
    assert {d for d, _ in pub.when} == {"*"}
    mins = sorted(int(at[:2]) * 60 + int(at[3:]) for _, at in pub.when)
    assert {(b - a) % 1440 for a, b in zip(mins, mins[1:] + mins[:1])} == {180}
    assert "remote" not in m["gate"]                                           # 게이트 전체 시험은 타워(판 4 Task 0)
    assert m["gate"]["all_kind"] == "claude-test"
    # 게이트 시한은 pytest 레인 시한과 앞뒤 레인(앞 약 50초, 뒤 넷 약 150초)을 담아야 끊긴 레인의 돌던 시험이 로그에 남는다(이슈 #20345)
    import merge_worker
    budget = m["gate"]["timeout"]
    assert gate.PYTEST_TIMEOUT_SEC + 200 <= budget == 2400
    kind = m["pcrun"]["kinds"]["claude-test"]
    assert kind["cmd"] == ["bin/claude-test", "--here"] and set(kind["sync"]) == {"personal_plugins", "pubgate_names", "lib"}
    # 브라우저가 없는 PC 는 전체 시험을 받지 않는다(이슈 #20785) — `live` 와 같은 낱말이다
    import pcs
    assert {"node>=22.0", pcs.LIVE_PLAYWRIGHT_NEED, "playwright-chromium"} <= set(kind["needs"]) & set(m["pcrun"]["kinds"]["live"]["needs"])


def test_one_request_of_this_repo_fits_a_pass(gate, monkeypatch):
    """이 선언의 요청 하나(짧은 점검에서 멈춘 앞 판, 끝까지 도는 판, base 다시 돌기 둘)와 패스 끝 배포가 유닛 상한 90분 안이다."""
    import config
    import merge_worker
    import repos
    m, _err = repos.validate_manifest(_work_repo_decl(gate), base="main")
    monkeypatch.setitem(config.MERGE_REPOS, "wd", {"gate_timeout": m["gate"]["timeout"], "quick": m["gate"]["quick"],
                                                   "deploy": m["deploy"]})
    wall = merge_worker.repo_request_wall("wd")
    assert wall == 600 + 600 + 2400 + 600 == 4200
    assert wall + merge_worker.pass_end_reserve("wd") <= merge_worker.DRAIN_WALL_SEC


def test_main_check_fits_its_job_and_the_push_slots(gate):
    """3시간 전체 시험(이슈 #20631) — PC 마감이 PC 레인 시한과 나머지 레인을 담고, 작업 시한은 edge 배치 push(07·12·18시) 앞에서 끝난다.
    기다림은 줄이 맡아 안 센다. 전체 시험 한 번(`MEASURE_SEC`)이 그 안이고, PC 에 못 보낸 뒤의 이 머신 판은 남은 만큼만 받고, 절반이 안 되면 안 돈다."""
    import maincheck
    import merge_worker
    import repo_jobs
    import repos
    m, _err = repos.validate_manifest(_work_repo_decl(gate), base="main")
    pub = repo_jobs.find(m, "schedule", "public-publish")
    assert pub.timeout == maincheck.MAINCHECK_WALL_SEC
    run = 'run = ["bin/main-check"]\n'
    decl = _work_repo_decl(gate)                            # `line` 은 이 코드가 배포된 뒤의 머지가 단다(이슈 #20701, docs/deploy.md) — 달아도 선다
    lined, err = repos.validate_manifest(decl if pub.line else decl.replace(run, run + 'line = "claude-test"\n'), base="main")
    assert err == "" and repo_jobs.find(lined, "schedule", "public-publish").line == m["gate"]["all_kind"]     # 자리와 도는 시험이 같은 종류다
    assert gate.PYTEST_TIMEOUT_PC_SEC + 200 <= maincheck.MAINCHECK_PC_DEADLINE_S
    starts = [int(at[:2]) * 60 + int(at[3:]) for _, at in pub.when]
    for push in (7 * 60, 12 * 60, 18 * 60):
        assert max(s for s in starts if s < push) * 60 + pub.timeout <= push * 60
    sent = maincheck.MAINCHECK_PC_DEADLINE_S + maincheck.PCRUN_GRACE_S
    assert maincheck.MEASURE_SEC == sent + merge_worker.BASE_RERUN_TIMEOUT_SEC == 4320 + 60 + 600 <= maincheck.MAINCHECK_WALL_SEC
    full = m["gate"]["timeout"]
    assert maincheck.here_timeout(full, 60) == full and maincheck.here_timeout(full, 3600) == full // 2
    with pytest.raises(maincheck.Unsure):
        maincheck.here_timeout(full, sent)                 # PC 마감을 다 쓴 뒤


def test_lane_timeout_grows_only_inside_a_pc_run(gate):
    assert gate.lane_timeout({}) == gate.PYTEST_TIMEOUT_SEC == 2100
    assert gate.lane_timeout({"WATCHDOG_PCRUN_PC": "1"}) == gate.PYTEST_TIMEOUT_PC_SEC == 3600
    # 되보내기 막이만 있는 실행(타워 자리·부른 자리의 `pcrun.run_local`)은 타워 시한 — 머지 게이트 예산(`[gate] timeout`) 안이다
    assert gate.lane_timeout({"WATCHDOG_PCRUN_INSIDE": "1"}) == gate.PYTEST_TIMEOUT_SEC == 2100
    assert gate.lane_timeout({"WATCHDOG_PCRUN_INSIDE": "1", "WATCHDOG_PCRUN_PC": "1"}) == 3600   # `pcagent.run_env` 꼴


def test_pc_runs_keep_tmp_path_short_enough_for_a_socket(gate, tmp_path, monkeypatch):
    """PC 의 긴 임시 자리에서도 `tmp_path / "s.sock"` 에 소켓을 묶을 수 있다(이슈 #20723) — 처음 판과 다시 돌기, 워커 안에서도."""
    import tempfile
    room = pathlib.Path(tempfile.mkdtemp(prefix="pc-", dir="/tmp"))
    try:
        t = tmp_path / "t"
        t.mkdir()
        (t / "test_x.py").write_text(
            "import os, socket\n\n"
            "def test_a_name_that_is_longer_than_thirty_letters(tmp_path):\n"
            "    with open(os.environ['SEEN'], 'a') as f:\n        f.write(str(tmp_path) + '\\n')\n"
            "    with socket.socket(socket.AF_UNIX) as s:\n        s.bind(str(tmp_path / 's.sock'))\n")
        monkeypatch.setenv("WATCHDOG_PCRUN_PC", "1")
        monkeypatch.setenv("TMPDIR", str(room))
        monkeypatch.setattr(gate.tempfile, "tempdir", None)
        monkeypatch.setenv("SEEN", str(tmp_path / "seen"))
        ok, summary, *_ = gate._pytest_lane(str(t), "test_x.py")
        assert ok, summary
        ok, last = gate._rerun(str(t), ["test_x.py::test_a_name_that_is_longer_than_thirty_letters"], None)
        assert ok, last
        one, two = (tmp_path / "seen").read_text().split()
        assert one != two and all(p.startswith(f"{room}/b") for p in (one, two))
        # 워커(`popen-gwNN`) 안에서, 재 본 가장 긴 PC 자리에서도 소켓 이름에 여덟 글자가 남는다
        deep = len("/tmp/watchdog-pc-1000/r261225-133006-9d626c") + len(one) - len(str(room)) + len("/popen-gw10")
        assert deep + len("/12345678") <= 107
    finally:
        gate.tempfile.tempdir = None
        shutil.rmtree(room, ignore_errors=True)


def test_browser_tests_find_the_playwright_of_a_registered_pc(gate, tmp_path, monkeypatch):
    """PC 에는 EdgeSquare 체크아웃이 없다 — PC 의 Playwright 자리를 넘기지 않으면 브라우저 시험이 말없이 건너뛴다(이슈 #20785). 처음 판과 다시 돌기 둘 다."""
    t, mod, seen = tmp_path / "t", tmp_path / "pw", tmp_path / "seen"
    t.mkdir()
    mod.mkdir()
    (t / "test_x.py").write_text("import os\n\ndef test_a():\n    with open(os.environ['SEEN'], 'a') as f:\n"
                                 "        f.write(os.environ.get('PLAYWRIGHT_MODULE', '-') + '\\n')\n")
    monkeypatch.setenv("SEEN", str(seen))
    monkeypatch.delenv("PLAYWRIGHT_MODULE", raising=False)

    def both():
        seen.write_text("")
        assert gate._pytest_lane(str(t), "test_x.py")[0] and gate._rerun(str(t), ["test_x.py::test_a"], None)[0]
        return seen.read_text().split()
    monkeypatch.setattr(gate.pcagent, "PW_DIR", str(tmp_path / "none"))
    assert both() == ["-", "-"]                                      # 자리가 없는 머신(타워)은 그대로다
    monkeypatch.setattr(gate.pcagent, "PW_DIR", str(mod))
    assert both() == [str(mod)] * 2
    monkeypatch.setenv("PLAYWRIGHT_MODULE", "/mine")
    assert both() == ["/mine"] * 2                                   # 부른 쪽이 준 값이 이긴다


def test_every_browser_test_reads_the_playwright_place_from_the_env(gate):
    """EdgeSquare 자리를 찾는 시험은 `PLAYWRIGHT_MODULE` 을 먼저 읽는다 — 안 읽는 시험은 PC 에서 늘 건너뛴다."""
    files = [f for d in ("tests", "diff-report", "plugins/*/tests") for f in glob.glob(os.path.join(gate.WD, d, "test_*.py"))]
    far = [f for f in files if "e2e/node_modules/" + "playwright" in pathlib.Path(f).read_text(encoding="utf-8")]
    assert len(far) > 20 and [f for f in far if "PLAYWRIGHT_" + "MODULE" not in pathlib.Path(f).read_text(encoding="utf-8")] == []


def test_runs_on_this_machine_keep_the_default_tmp_place(gate):
    assert gate._short_base() == []


def test_work_repo_green_output_carries_every_declared_mark(gate, monkeypatch, capsys):
    """선언의 [gate] 마크가 claude-test 초록 출력에 다 있어야 한다 — 갈리면 전환 뒤 게이트가 영영 빨갛다.
    레인은 다 대역이다(진짜 스위트를 시험 안에서 돌리지 않는다). 짧은 점검의 마크와 끝까지 도는 명령(`all`)도 그 출력과 잰다."""
    import tomllib
    decl = tomllib.loads(_work_repo_decl(gate))
    for lane in ("run_pytest", "run_diff_report"):
        monkeypatch.setattr(gate, lane, lambda: (True, "1 passed", [], []))
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda cwd=None: None)
    assert gate.main(decl["gate"]["cmd"][1:]) == 0
    out = capsys.readouterr().out
    missing = {m for m in decl["gate"]["marks"] if m not in out}
    assert missing == PENDING_LANE_MARKS, (
        f"선언 마크가 claude-test 출력에 없다: {sorted(missing - PENDING_LANE_MARKS)} · "
        f"이제 출력에 있는 마크는 PENDING_LANE_MARKS 에서 빼라: {sorted(PENDING_LANE_MARKS - missing)}")
    for cmd, marks in ((decl["gate"]["all"], decl["gate"]["marks"]),
                       (decl["gate"]["quick"]["cmd"], decl["gate"]["quick"]["marks"])):
        assert gate.main(cmd[1:]) == 0
        out = capsys.readouterr().out
        for mark in marks:
            assert mark in out, f"선언 마크가 그 명령의 출력에 없다: {' '.join(cmd)} · {mark}"


def test_work_repo_full_grep_catches_schema_lines(gate):
    """`full_grep` 은 git 이 확장 정규식으로 읽는다 — 표 만들기와 `tracker._MIGRATE_COLS` 에 더한 칸에 걸리고 여느 줄에는 안 걸린다."""
    import tomllib
    pat = tomllib.loads(_work_repo_decl(gate))["gate"]["quick"]["full_grep"]
    lines = ['CREATE TABLE IF NOT EXISTS t (', 'conn.execute("ALTER TABLE issue ADD COLUMN x")',
             '    ("pinned_at", "TEXT NOT NULL DEFAULT \'\'"),', '    ("label", "글"),', 'x = "TEXT"']
    p = subprocess.run(["grep", "-nE", pat], input="\n".join(lines), capture_output=True, text=True)
    assert [ln.split(":", 1)[0] for ln in p.stdout.splitlines()] == ["1", "2", "3"], p.stdout + p.stderr


# ── 짧은 점검(이슈 #20121) ───────────────────────────────────────────
# 나머지 레인과 나란히 돈다(이슈 #20816). 지면 나머지를 끊는다 — 빨강의 대부분이 시험 몇 개가 잡는 것인데 그때마다 전체
# 시험 8~9분을 다 돌았다.

_FULL_LANES = ("run_pytest", "run_plugin_project", "run_plugin_personal", "run_plugin_hooks", "run_diff_report",
               "run_off_plugins", "run_door")


def _no_full_lanes(gate, monkeypatch):
    for lane in _FULL_LANES:
        monkeypatch.setattr(gate, lane, lambda _n=lane: pytest.fail(f"짧은 점검 뒤에 {_n} 를 돌렸다"))
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda cwd=None: None)


def _slow_full_lanes(gate, monkeypatch, body="import time; time.sleep(60)"):
    """나머지 레인이 저마다 오래 도는 자식을 띄운다 → 자식들의 `Popen` 목록. 끊지 않으면 판이 60초를 기다린다."""
    kids, up = [], __import__("threading").Event()

    def lane():
        p = subprocess.Popen([sys.executable, "-c", f"print('섰다', flush=True)\n{body}"], stdout=subprocess.PIPE)
        p.stdout.readline()
        kids.append(p)
        up.set()
        p.wait()
        return False, "끊겼다", [], []
    for name in _FULL_LANES:
        monkeypatch.setattr(gate, name, lane)
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda cwd=None: None)
    return kids, up


@pytest.mark.parametrize("deaf", [False, True])
def test_a_red_precheck_ends_the_lanes_running_beside_it(gate, monkeypatch, capsys, deaf):
    """짧은 점검이 지면 나란히 돌던 레인의 자식이 모두 끝난 뒤 판이 끝난다. SIGINT 를 못 듣는 것은 죽인다. 부른 쪽의 다른 자식은 건드리지 않는다."""
    body = "import signal, time; signal.signal(signal.SIGINT, signal.SIG_IGN); print('귀 막음', flush=True); time.sleep(60)" if deaf else "import time; time.sleep(60)"
    kids, up = _slow_full_lanes(gate, monkeypatch, body)
    monkeypatch.setattr(gate, "STOP_GRACE_SEC", 1)
    monkeypatch.setattr(gate.stop_lanes, "__defaults__", (1,) if deaf else (20,))

    def red(*_a):
        assert up.wait(20), "나머지 레인이 짧은 점검과 나란히 뜨지 않았다"
        import time
        time.sleep(0.5)
        return False, "rc=1 · 1 failed", ["FAILED tests/test_keys.py::t - x"], []
    monkeypatch.setattr(gate, "run_precheck", red)
    mine = subprocess.Popen(["sleep", "60"])
    try:
        assert gate.main() == 1
        assert kids and all(p.poll() is not None for p in kids) and mine.poll() is None
    finally:
        mine.kill()
        mine.wait()
    out = capsys.readouterr().out
    assert "멈춤 · " in out and "끊겼다" not in out and out.splitlines()[-1] == "[claude-test] 판정 : RED"


def test_no_new_pytest_starts_after_the_stop(gate, monkeypatch, tmp_path):
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: pytest.fail("끊은 뒤에 새 pytest 를 띄웠다"))
    gate._stopped.set()
    assert gate._run_parts(["x"], [([], {}), ([], {})], str(tmp_path), __import__("time").monotonic() + 60, env={})[:2] == ([], 2)


def test_the_console_lane_leaves_out_what_the_precheck_runs(gate, monkeypatch):
    """같은 판에서 같은 시험을 두 번 돌지 않는다. 뺀 것은 짧은 점검의 목록 그대로다 — 더 빼면 아무 데서도 안 돈다."""
    seen = []
    monkeypatch.setattr(gate.subprocess, "run", lambda argv, *a, **k: (seen.append(argv), _cp(0, "3 passed in 1.0s\n"))[1])
    assert gate.run_pytest()[0]
    out = [a.split("=", 1)[1] for a in seen[0] if a.startswith(("--ignore=", "--deselect="))]
    assert out == list(gate.PRECHECK)
    assert all(("::" in a) == a.startswith("--deselect=") for a in seen[0] if a.startswith(("--ignore=", "--deselect=")))


@pytest.mark.parametrize("seats, beside", [(1, 0), (2, 1), (3, 1), (6, 2), (8, 3)])
def test_lanes_leave_seats_while_the_precheck_runs(gate, seats, beside):
    """짧은 점검이 도는 동안 나머지 레인이 받는 자리 수. 점검이 끝나면 다 내준다."""
    import threading
    slots, got = gate._Slots(seats), threading.Semaphore(0)

    def take():
        slots.__enter__()
        got.release()
    with slots.beside_precheck():
        for _ in range(seats):
            threading.Thread(target=take, daemon=True).start()
        assert all(got.acquire(timeout=5) for _ in range(beside))
        assert not got.acquire(timeout=0.2), "짧은 점검이 도는 동안 자리를 더 내줬다"
    assert all(got.acquire(timeout=5) for _ in range(seats - beside))


def test_precheck_never_waits_behind_the_other_lanes(gate, monkeypatch):
    """다른 레인이 자리를 다 쥐고 있어도 짧은 점검은 바로 뜬다. 줄에 서면 그동안 자리도 줄어 있어 판이 통째로 늦어진다."""
    import threading
    monkeypatch.setattr(gate, "_slots", gate._Slots(1))
    monkeypatch.setattr(gate.subprocess, "run", lambda argv, *a, **k: _cp(0, "3 passed in 1.0s\n"))
    got = []
    with gate._slots:
        t = threading.Thread(target=lambda: got.append(gate.run_precheck()), daemon=True)
        t.start()
        t.join(20)
        assert got and got[0][0] is True, "짧은 점검이 줄에 섰다"


def test_plugin_hooks_start_no_new_file_after_the_stop(gate, monkeypatch):
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: pytest.fail("끊은 뒤에 새 그물을 띄웠다"))
    gate._stopped.set()
    try:
        assert gate.run_plugin_hooks()[0] is False
    finally:
        gate._stopped.clear()


def test_red_precheck_stops_before_the_full_lanes(gate, monkeypatch, capsys):
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_precheck",
                        lambda *a: (False, "rc=1 · 1 failed", ["FAILED tests/test_keys.py::t - x"], []))
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "[claude-test] 짧은점검 진 테스트 · FAILED tests/test_keys.py::t - x" in out
    assert "짧은점검 : 실행됨" not in out and "pubgate : 실행됨" in out, "발행 게이트 결과도 같이 낸다 — 한 번에 고치게"
    assert "[claude-test] 멈춤 · " in out and out.splitlines()[-1] == "[claude-test] 판정 : RED"


def test_red_pubgate_stops_before_the_full_lanes(gate, monkeypatch, capsys):
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_pubgate", lambda *a, **k: ("실패", "비밀 0 · 고객사 1 in 30.00s", ["customer · a:3"]))
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "pubgate 적중 · customer · a:3" in out and "짧은점검 : 실행됨" in out
    assert "[claude-test] 멈춤 · " in out and out.splitlines()[-1] == "[claude-test] 판정 : RED"


def test_skipped_pubgate_does_not_stop_the_full_lanes(gate, monkeypatch, capsys):
    """고객사 목록이 없는 사본(공개 레포 클론)도 나머지 레인은 돈다 — 큐의 빨강은 빠진 마크가 낸다."""
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_pubgate", lambda *a, **k: ("건너뜀", "고객사 목록 없음", []))
    assert gate.main() == 0
    out = capsys.readouterr().out
    assert "pytest : 실행됨" in out and "멈춤" not in out and "pubgate : 실행됨" not in out


def test_only_precheck_runs_the_two_checks_and_nothing_else(gate, monkeypatch, capsys):
    _no_full_lanes(gate, monkeypatch)
    assert gate.main(["--only", "precheck"]) == 0
    out = capsys.readouterr().out
    names = [l.split(" : ")[0].removeprefix("[claude-test] ") for l in out.splitlines() if " : " in l]
    assert names == ["pubgate", "개인점검", "spk", "짧은점검", "판정"] and "멈춤" not in out
    monkeypatch.setattr(gate, "run_precheck", lambda *a: (False, "rc=1 · 1 failed", [], []))
    assert gate.main(["--only", "precheck"]) == 1
    assert capsys.readouterr().out.splitlines()[-1] == "[claude-test] 판정 : RED"


def test_precheck_lane_runs_the_listed_files_like_the_console_lane(gate, monkeypatch):
    """목록의 파일만, 관제소 레인과 같은 env(바깥 플러그인 없음·개인 묶음 자리 고정)와 짧은 시한으로 돈다."""
    seen = {}

    def spy(argv, *a, **k):
        seen.update(argv=argv, **k)
        return _cp(0, "307 passed in 30.00s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    assert gate.run_precheck()[0] is True
    assert [a for a in seen["argv"] if a.startswith(("tests/", "plugins/"))] == list(gate.PRECHECK)
    assert seen["cwd"] == gate.WD and seen["timeout"] == gate.PRECHECK_TIMEOUT_SEC < gate.PYTEST_TIMEOUT_SEC
    core = gate._core_env(gate._lane1("core").env)
    assert {k: seen["env"].get(k) for k in ("WATCHDOG_TEST_PLUGINS", "WATCHDOG_TEST_PLUGIN_PATH", "WATCHDOG_PERSONAL_SRC")} \
        == {k: core.get(k) for k in ("WATCHDOG_TEST_PLUGINS", "WATCHDOG_TEST_PLUGIN_PATH", "WATCHDOG_PERSONAL_SRC")}
    assert seen["env"]["WATCHDOG_GATE_RUN"] == "1"


def test_precheck_list_names_real_files_with_a_reason(gate):
    """지우거나 옮긴 시험이 목록에 남으면 큐가 통째로 서고(rc=4), 이유 없는 줄은 왜 드는지 아무도 모른다."""
    assert gate.PRECHECK
    for key, why in gate.PRECHECK.items():
        path, sep, rest = key.partition("::")
        assert os.path.isfile(os.path.join(gate.WD, path)), f"짧은 점검 목록의 파일이 없다: {path}"
        if sep:
            name = rest.split("::", 1)[0]
            with open(os.path.join(gate.WD, path), encoding="utf-8") as f:
                assert re.search(rf"^(?:def|class) {re.escape(name)}\b", f.read(), re.M), \
                    f"짧은 점검 목록의 시험이 파일에 없다: {key}"
                # `--deselect` 는 앞 글자만 맞아도 뺀다 — 이름이 이어지는 다른 시험은 관제소 레인에서 빠지고 짧은 점검에서도 안 돈다
                f.seek(0)
                longer = re.findall(rf"^\s*(?:async )?(?:def|class) ({re.escape(name)}\w+)", f.read(), re.M)
                assert not longer, f"{key} 로 시작하는 다른 시험이 아무 데서도 안 돈다, 이름을 바꿔라: {longer}"
        assert len(why) >= 10, f"이유가 없다: {key}"


def test_precheck_list_takes_node_keys(gate):
    """`파일::시험` 키가 목록에 실제로 있다 — 위 시험의 `::` 갈래(파일과 이름 확인)가 빈 채로 통과하지 않게 한다."""
    assert any("::" in k for k in gate.PRECHECK)


# ── 짧은 점검의 개인 플러그인 시험 `개인점검`(이슈 #20121 판 3) ────────

def _personal_bundle(gate, monkeypatch, tmp_path, *files):
    """가짜 개인 묶음 — `files` 만 있다. 관제소 디렉터리는 그 옆이다."""
    wd, personal = tmp_path / "wd", tmp_path / "personal"
    wd.mkdir()
    personal.mkdir()
    for f in files:
        (personal / f).parent.mkdir(parents=True, exist_ok=True)
        (personal / f).write_text("def test_a():\n    pass\n", encoding="utf-8")
    monkeypatch.setattr(gate, "WD", str(wd))
    monkeypatch.setattr(gate, "PERSONAL", str(personal))
    return personal


def test_personal_precheck_list_is_bundle_relative_with_a_reason(gate):
    assert list(gate.PRECHECK_PERSONAL) == [
        "claude_accounts/tests/test_claude_accounts_plugin.py", "home/tests/test_home_plugin.py",
        "mangru/tests/test_mangru_route_golden.py", "mangru/tests/test_ai_sessions.py"]
    assert all(len(why) >= 10 for why in gate.PRECHECK_PERSONAL.values())


def test_personal_precheck_runs_the_listed_files_like_the_personal_lane(gate, monkeypatch, tmp_path):
    """목록의 파일만, 개인 플러그인 레인(`run_plugin_personal`)과 같은 자리·같은 env 로 돈다."""
    personal = _personal_bundle(gate, monkeypatch, tmp_path, *gate.PRECHECK_PERSONAL)
    seen = []

    def spy(argv, *a, **k):
        seen.append((argv, k))
        return _cp(0, "114 passed in 5.00s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    assert gate.run_precheck_personal(77) == ("실행됨", "114 passed in 5.00s", [], [])
    assert gate.run_plugin_personal()[0]
    (argv, quick), (_argv, full) = seen
    assert [a for a in argv if a.endswith(".py")] == [
        os.path.relpath(os.path.join(str(personal), f), gate.WD) for f in gate.PRECHECK_PERSONAL]
    assert quick["cwd"] == full["cwd"] == gate.WD and quick["env"] == full["env"] and quick["timeout"] == 77
    assert quick["env"]["WATCHDOG_TEST_PLUGIN_PATH"] == str(personal) and quick["env"]["WATCHDOG_TREE"] == gate.WD


def test_personal_lane_runs_in_parallel_when_xdist_is_there(gate, monkeypatch, tmp_path):
    """개인 레인도 병렬이다 — 직렬 약 245초(시험 1,480건)가 전체 시험을 게이트 시한 1500초 밖으로 밀었다(이슈 #20605). xdist 없는 기계는 직렬."""
    _personal_bundle(gate, monkeypatch, tmp_path, *gate.PRECHECK_PERSONAL)
    seen = []
    monkeypatch.setattr(gate.subprocess, "run", lambda argv, *a, **k: seen.append(argv) or _cp(0, "3 passed in 1.0s\n"))
    for par in (["-n", "auto", "--dist", "worksteal"], []):
        monkeypatch.setattr(gate, "xdist_args", lambda par=par: par)
        assert gate.run_plugin_personal()[0]
    many, serial = seen
    at = many.index("-n")
    assert many[at:at + 4] == ["-n", str(gate.PERSONAL_WORKERS), "--dist", "worksteal"] and "-n" not in serial


def test_personal_precheck_drops_a_missing_file_and_says_so(gate, monkeypatch, tmp_path):
    """그 파일들은 다른 저장소(claude-home)에 산다 — 거기서 이름이 바뀌었다고 관제소 머지가 다 빨강이 되면 안 된다."""
    import gate_stages
    files = list(gate.PRECHECK_PERSONAL)
    _personal_bundle(gate, monkeypatch, tmp_path, *files[1:])
    seen = {}

    def spy(argv, *a, **k):
        seen["argv"] = argv
        return _cp(0, "90 passed in 4.00s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    state, summary, failed, flaky = gate.run_precheck_personal(77)
    assert (state, failed, flaky) == ("실행됨", [], [])
    assert len([a for a in seen["argv"] if a.endswith(".py")]) == len(files) - 1
    assert files[0] in summary and files[1] not in summary, "빠진 이름만 적는다"
    assert gate_stages._SECS.search(summary).group(1) == "4.00", "단계 끝 시각은 pytest 의 `in N s` 로 센다"


@pytest.mark.parametrize("has_bundle", [True, False])
def test_personal_precheck_without_files_is_skipped(gate, monkeypatch, capsys, tmp_path, has_bundle):
    """개인 묶음이 없거나(공개 레포 클론) 목록의 파일이 하나도 없으면 「건너뜀」이고 판정은 그대로 초록이다."""
    _personal_bundle(gate, monkeypatch, tmp_path)
    if not has_bundle:
        monkeypatch.setattr(gate, "PERSONAL", "")
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: pytest.fail("돌 파일이 없는데 pytest 를 불렀다"))
    monkeypatch.setattr(gate, "run_precheck", lambda *a: (True, "307 passed in 30.00s", [], []))
    monkeypatch.setattr(gate, "run_pubgate", lambda *a, **k: ("실행됨", "고객사 0 in 30.00s", []))
    monkeypatch.setattr(gate, "run_spk", lambda *a: ("건너뜀", "", [], []))
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda cwd=None: None)
    assert gate.main(["--only", "precheck"]) == 0
    out = capsys.readouterr().out
    assert "[claude-test] 개인점검 : 건너뜀 · " in out and "개인점검 : 실행됨" not in out
    assert out.splitlines()[-1] == "[claude-test] 판정 : 초록"


def test_red_personal_precheck_is_red_and_names_the_test(gate, monkeypatch, capsys):
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_precheck_personal",
                        lambda *a: ("실패", "rc=1 · 1 failed in 5.00s", ["FAILED ../p/mine/tests/t.py::t - x"], []))
    for argv in ([], ["--only", "precheck"]):
        assert gate.main(argv) == 1
        out = capsys.readouterr().out
        assert "[claude-test] 개인점검 : 실패 · rc=1 · 1 failed in 5.00s" in out and "개인점검 : 실행됨" not in out
        assert "[claude-test] 개인점검 진 테스트 · FAILED ../p/mine/tests/t.py::t - x" in out
        assert "짧은점검 : 실행됨" in out and out.splitlines()[-1] == "[claude-test] 판정 : RED"


def test_personal_precheck_exception_is_red(gate, monkeypatch, capsys):
    _no_full_lanes(gate, monkeypatch)

    def boom(*a):
        raise RuntimeError("스레드 안 예외")
    monkeypatch.setattr(gate, "run_precheck_personal", boom)
    assert gate.main(["--only", "precheck"]) == 1
    assert "[claude-test] 개인점검 : 실패 · " in capsys.readouterr().out


# ── 화자 식별 시험 레인 `spk`(이슈 #20520) ────────────────────────────

def _spk_venv(monkeypatch, tmp_path, made=True):
    """가짜 관제소 홈 — `made` 면 `spk-venv` 의 파이썬이 이 파이썬이다."""
    home = tmp_path / "wdhome"
    (home / "spk-venv" / "bin").mkdir(parents=True)
    py = home / "spk-venv" / "bin" / "python"
    if made:
        py.symlink_to(sys.executable)
    monkeypatch.setenv("WATCHDOG_HOME", str(home))
    return str(py)


def test_spk_lane_runs_with_its_own_python_like_the_console_lane(gate, monkeypatch, tmp_path):
    """관제소 레인과 같은 자리·같은 env 이고 파이썬만 venv 것이다. 시스템 파이썬에는 numpy·soundfile 이 없어 수집에서 진다."""
    py, seen = _spk_venv(monkeypatch, tmp_path), []

    def spy(argv, *a, **k):
        seen.append((argv, k))
        return _cp(0, "130 passed in 5.00s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    assert gate.run_spk(77, True) == ("실행됨", "130 passed in 5.00s", [], [])
    assert gate.run_precheck(77)[0]
    (argv, spk), (_argv, core) = seen
    assert argv[:4] == [py, "-m", "pytest", os.path.join("plugins", "meetings", "spk")] and "-n" not in argv
    assert spk["cwd"] == core["cwd"] == gate.WD and spk["env"] == core["env"] and spk["timeout"] == 77
    assert glob.glob(os.path.join(gate.WD, gate.SPK_TESTS, "test_*.py")), "가리키는 자리에 시험이 없다"
    assert all(os.path.exists(os.path.join(gate.WD, p)) for p in gate.SPK_PATHS), "켜는 경로가 옮겨졌다"
    assert {"plugins/meetings/audiofind.py", "plugins/meetings/joinfile.py"} <= set(gate.SPK_PATHS)     # spk 만 따로 재는 자리가 있다


def test_spk_flaky_rerun_keeps_the_venv_python(gate, monkeypatch, tmp_path):
    seen = []

    def spy(argv, *a, **k):
        seen.append(argv[0])
        return _cp(1, "FAILED a.py::t - x\n1 failed in 1.00s\n") if len(seen) == 1 else _cp(0, "1 passed in 1.00s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    assert gate._pytest_lane(str(tmp_path), "a.py", python="/venv/python")[0] is True
    assert seen == ["/venv/python"] * 2


def test_spk_lane_is_skipped_without_the_venv_and_says_so(gate, monkeypatch, tmp_path):
    _spk_venv(monkeypatch, tmp_path, made=False)
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: pytest.fail("venv 가 없는데 pytest 를 불렀다"))
    state, summary, failed, flaky = gate.run_spk(77, True)
    assert (state, failed, flaky) == ("건너뜀", [], []) and "spk-venv 가 없어" in summary


def test_spk_lane_in_the_short_check_runs_only_when_spk_changed(gate, monkeypatch, tmp_path):
    """머지 큐의 게이트 트리(기준 브랜치 끝 + `--no-ff` 머지)에서 그 요청이 고친 것만 본다 — 기준 브랜치가 그새 고친 spk 는
    이 요청의 것이 아니다. 기준 브랜치를 못 찾으면 돈다."""
    wd = tmp_path / "wd"
    (wd / "plugins" / "meetings" / "spk").mkdir(parents=True)
    spk = wd / "plugins" / "meetings" / "spk" / "pilot.py"
    spk.write_text("a = 1\n")
    (wd / "ui.py").write_text("a = 1\n")
    for k in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{k}_NAME", "t")
        monkeypatch.setenv(f"GIT_{k}_EMAIL", "t@example.invalid")
    _git(wd, "init", "-q", "-b", "main")
    _git(wd, "add", "-A")
    _git(wd, "commit", "-qm", "0")
    _git(wd, "branch", "other")
    _git(wd, "branch", "voice")

    def commit(branch, path):
        _git(wd, "checkout", "-q", branch)
        path.write_text(f"a = '{branch}'\n")
        _git(wd, "commit", "-qam", branch)
    commit("other", wd / "ui.py")
    commit("voice", spk)
    _git(wd, "checkout", "-q", "main")
    (wd / "plugins" / "meetings" / "spk" / "diarize.py").write_text("b = 1\n")     # 기준 브랜치가 고친 spk
    _git(wd, "add", "-A")
    _git(wd, "commit", "-qm", "main spk")
    monkeypatch.setattr(gate, "WD", str(wd))
    monkeypatch.setattr(gate, "_pytest_lane", lambda *a, **k: (True, "130 passed in 5.00s", [], []))
    _spk_venv(monkeypatch, tmp_path)

    def merged(branch):
        _git(wd, "checkout", "-q", "--detach", "main")
        _git(wd, "merge", "-q", "--no-ff", branch, "-m", "M")
        return gate.run_spk(77)[0]
    assert merged("voice") == "실행됨" and merged("other") == "건너뜀"
    assert gate.run_spk(77, True)[0] == "실행됨", "전체 시험은 고친 경로와 상관없이 돈다"
    _git(wd, "checkout", "-q", "other")
    assert gate.run_spk(77)[0] == "건너뜀"
    spk.write_text("a = 'editing'\n")
    assert gate.run_spk(77)[0] == "실행됨", "커밋 안 한 수정"
    _git(wd, "checkout", "-q", "--", ".")
    _git(wd, "branch", "-qD", "main")
    assert gate.run_spk(77)[0] == "실행됨", "못 재면 돈다"


def test_spk_result_counts_in_the_verdict(gate, monkeypatch, capsys):
    """진 spk 는 짧은 점검도 전체 시험도 빨강으로 만들고, 건너뛴 것은 초록 그대로다. 전체 시험만 경로를 안 가린다."""
    _all_lanes_green(gate, monkeypatch)
    seen = []

    def red(_t, every):
        seen.append(every)
        return "실패", "rc=1 · 1 failed in 5.00s", ["FAILED plugins/meetings/spk/test_pilot.py::t - x"], []
    monkeypatch.setattr(gate, "run_spk", red)
    for argv in (["--only", "precheck"], []):
        assert gate.main(argv) == 1
        out = capsys.readouterr().out
        assert "[claude-test] spk : 실패 · " in out and "spk 진 테스트 · FAILED plugins/meetings/spk/test_pilot.py::t" in out
    assert seen == [False, True]
    monkeypatch.setattr(gate, "run_spk", lambda *a: ("건너뜀", "venv 가 없다", [], []))
    assert gate.main(["--only", "precheck"]) == 0
    out = capsys.readouterr().out
    assert "[claude-test] spk : 건너뜀 · venv 가 없다" in out and "spk : 실행됨" not in out


def test_rerun_of_spk_without_the_venv_is_not_measured(gate, monkeypatch, tmp_path, capfd):
    _spk_venv(monkeypatch, tmp_path, made=False)
    code, lines = _again(gate, capfd, "spk=plugins/meetings/spk/test_pilot.py::test_x")
    assert code == 2 and not lines


def test_the_prechecks_overlap(gate, monkeypatch, capsys):
    """넷이 다 시작해야 하나라도 끝난다 — 차례로 돌면 문턱(barrier)이 깨져 빨강이다. 시한은 짧은 점검과 같은 값이다."""
    import threading
    together, seen = threading.Barrier(4, timeout=10), []
    _all_lanes_green(gate, monkeypatch)

    def lane(result):
        def run(*a, **k):
            seen.append(a)
            together.wait()
            return result
        return run
    monkeypatch.setattr(gate, "run_precheck", lane((True, "307 passed", [], [])))
    monkeypatch.setattr(gate, "run_precheck_personal", lane(("실행됨", "114 passed", [], [])))
    monkeypatch.setattr(gate, "run_spk", lane(("실행됨", "130 passed", [], [])))
    monkeypatch.setattr(gate, "run_pubgate", lane(("실행됨", "고객사 0", [])))
    assert gate.main() == 0, capsys.readouterr().out
    t = gate.PRECHECK_TIMEOUT_SEC
    assert sorted(seen) == [(), (t,), (t,), (t, True)]


# ── `--no-stop`(이슈 #20121 판 3) ────────────────────────────────────
# main 전체 시험은 짧은 점검이 져도 끝까지 돈다 — 진 시험을 한 번에 다 알아야 탓한 머지를 찾는다.

@pytest.mark.parametrize("red", ["run_precheck", "run_precheck_personal", "run_pubgate"])
def test_no_stop_runs_every_lane_after_a_red_precheck(gate, monkeypatch, capsys, red):
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, red, {
        "run_precheck": lambda *a: (False, "rc=1 · 1 failed", ["FAILED tests/test_keys.py::t - x"], []),
        "run_precheck_personal": lambda *a: ("실패", "rc=1 · 1 failed", ["FAILED p.py::t - x"], []),
        "run_pubgate": lambda *a, **k: ("실패", "고객사 1", ["customer · a:3"])}[red])
    assert gate.main(["--no-stop"]) == 1
    out = capsys.readouterr().out
    assert "멈춤 ·" not in out
    for name in ("pytest", "plugin-personal", "plugin-hooks", "diff-report"):
        assert f"[claude-test] {name} : 실행됨" in out
    assert out.splitlines()[-1] == "[claude-test] 판정 : RED" and "판정 : 초록" not in out


def test_no_stop_with_a_green_precheck_prints_what_the_plain_run_prints(gate, monkeypatch, capsys):
    _all_lanes_green(gate, monkeypatch)
    assert gate.main() == 0
    plain = capsys.readouterr().out
    assert gate.main(["--no-stop"]) == 0
    assert capsys.readouterr().out == plain
    monkeypatch.setattr(gate, "run_diff_report", lambda: (False, "1 failed", [], []))
    assert gate.main(["--no-stop"]) == 1


# ── 시한에만 끊긴 판은 124 다(이슈 #20631) ────────────────────────────

CUT = "pytest 타임아웃(2100초) · 돌던 시험 1개: tests/test_h.py::test_h(29초째)"
LATE_LINE = "[claude-test] 판정 : RED(시한에 끊김)"


@pytest.mark.parametrize("cut", ["run_precheck", "run_precheck_personal", "run_spk", "run_pytest", "run_plugin_project",
                                 "run_plugin_personal", "run_diff_report"])
def test_lanes_cut_only_by_their_limit_end_with_124(gate, monkeypatch, capsys, cut):
    """부하로 느린 것이지 시험이 진 것이 아니다 — 머지 워커가 보류하고 main 점검이 「못 쟀다」로 읽는 값이다. 다른 레인이 하나라도
    지면(같은 판에서) 빨강이다."""
    _all_lanes_green(gate, monkeypatch)
    skippable = cut in ("run_precheck_personal", "run_spk")
    monkeypatch.setattr(gate, cut, lambda *a: ("실패" if skippable else False, CUT, [], []))
    assert gate.main(["--no-stop"]) == 124
    out = capsys.readouterr().out
    assert out.splitlines()[-1] == LATE_LINE and " : 실패 · pytest 타임아웃(2100초)" in out and "판정 : 초록" not in out
    monkeypatch.setattr(gate, "run_plugin_hooks", lambda: (False, "2/3 파일 통과 · 실패: test_x.py(타임아웃)", ["test_x.py(타임아웃)"], []))
    assert gate.main(["--no-stop"]) == 1
    assert capsys.readouterr().out.splitlines()[-1] == "[claude-test] 판정 : RED"


def test_precheck_cut_by_its_limit_stops_with_124(gate, monkeypatch, capsys):
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_precheck", lambda *a: (False, CUT, [], []))
    for argv in ([], ["--only", "precheck"]):
        assert gate.main(argv) == 124
        assert capsys.readouterr().out.splitlines()[-1] == LATE_LINE
    monkeypatch.setattr(gate, "run_pubgate", lambda *a, **k: ("실패", "고객사 1", ["customer · a:3"]))
    for argv in ([], ["--only", "precheck"]):
        assert gate.main(argv) == 1
        assert capsys.readouterr().out.splitlines()[-1] == "[claude-test] 판정 : RED"


def test_two_reds_of_different_kinds_are_red_in_either_order(gate, monkeypatch):
    _all_lanes_green(gate, monkeypatch)
    red = (False, "rc=1 · 1 failed, 9 passed", ["FAILED a::b - x"], [])
    for first, second in (((False, CUT, [], []), red), (red, (False, CUT, [], []))):
        monkeypatch.setattr(gate, "run_pytest", lambda r=first: r)
        monkeypatch.setattr(gate, "run_diff_report", lambda r=second: r)
        assert gate.main() == 1


def test_a_real_cut_lane_is_read_as_cut_but_a_cut_retry_is_not(gate, monkeypatch):
    """레인이 스스로 짓는 요약으로 잰다. 재실행이 시한에 끊긴 것은 처음 판에 진 이름이 있으니 빨강이다."""
    real = gate.run_pytest
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_pytest", real)

    def cut(*a, **k):
        raise subprocess.TimeoutExpired(["pytest"], 1)
    monkeypatch.setattr(gate.subprocess, "run", cut)
    assert gate.main() == 124
    calls = []

    def retry_cut(*a, **k):
        calls.append(1)
        if len(calls) > 1:
            raise subprocess.TimeoutExpired(["pytest"], 1)
        return _cp(1, "FAILED tests/test_a.py::test_x - AssertionError: 졌다\n1 failed, 9 passed in 1.0s\n")
    monkeypatch.setattr(gate.subprocess, "run", retry_cut)
    assert gate.main() == 1 and len(calls) == 2


# ── `--here` 와 세션 보내기(이슈 #20228 판 3) ────────────────────────

def test_here_is_stripped_everywhere(gate, monkeypatch, capsys):
    assert gate.strip_here(["--here", "--no-stop"]) == (["--no-stop"], True)
    assert gate.strip_here(["--rerun", "--here", "pytest=a"]) == (["--rerun", "pytest=a"], True)
    assert gate.strip_here([]) == ([], False)
    # 머지 게이트가 pc-run 으로 보내면 PC 쪽 명령(`claude-test --here`)이 한 번 더 붙는다
    assert gate.strip_here(["--here", "--here", "--no-stop"]) == (["--no-stop"], True)


@pytest.mark.parametrize("argv,env,sends", [
    ([], {"CLAUDECODE": "1"}, True),
    (["--no-stop"], {"CLAUDECODE": "1"}, True),
    (["--skip", "plugin-personal"], {"CLAUDECODE": "1"}, True),
    (["--here"], {"CLAUDECODE": "1"}, True),                           # 세션의 --here 는 막이가 아니다(이슈 #20545)
    (["--here", "--no-stop"], {"CLAUDECODE": "1"}, True),
    (["--here"], {}, False),
    (["--here", "--no-stop"], {"CLAUDECODE": "1", "WATCHDOG_GATE_RUN": "1"}, False),
    (["--here"], {"CLAUDECODE": "1", "WATCHDOG_PCRUN_INSIDE": "1"}, False),
    ([], {}, False),                                                   # 사람 터미널·배치·워커
    (["--only", "precheck"], {"CLAUDECODE": "1"}, False),
    (["--rerun", "pytest=a"], {"CLAUDECODE": "1"}, False),
    ([], {"CLAUDECODE": "1", "WATCHDOG_PCRUN_INSIDE": "1"}, False),
    ([], {"CLAUDECODE": "1", "WATCHDOG_GATE_RUN": "1"}, False),
    ([], {"CLAUDECODE": "1", "PYTEST_CURRENT_TEST": "x"}, False),
])
def test_send_only_from_a_session_full_run(gate, argv, env, sends, repo_pair, monkeypatch):
    main, _wt, _other = repo_pair
    monkeypatch.chdir(main)
    got = gate.send_argv(argv, env, str(main), python="/usr/bin/python3")
    if not sends:
        assert got is None
    else:
        assert got == ["/usr/bin/python3", os.path.join(str(main), "bin", "pc-run"), "claude-test", "--priority",
                       "session", "--", *[a for a in argv if a != "--here"]]


@pytest.mark.parametrize("argv", [[], ["--here"], ["--no-stop"], ["--here", "--skip", "plugin-personal"]])
@pytest.mark.parametrize("env", [{}, {"CLAUDECODE": "1"}])
def test_a_full_run_kept_here_takes_the_turn_of_this_machine(gate, argv, env, repo_pair, monkeypatch):
    """`WATCHDOG_TEST_HERE=1` — 바로 돌면 줄이 이 머신에 부른 시험과 겹친다(이슈 #2669). 누가 불러도 `--only-here` 로 차례를 받는다."""
    main, _wt, _other = repo_pair
    monkeypatch.chdir(main)
    env = {**env, "WATCHDOG_TEST_HERE": "1"}
    assert gate.send_argv(argv, env, str(main), python="/p") == [
        "/p", os.path.join(str(main), "bin", "pc-run"), "claude-test", "--priority", "session", "--only-here", "--", *[a for a in argv if a != "--here"]]
    for part in (["--only", "precheck"], ["--only", "pubgate"], ["--rerun", "pytest=a"]):
        assert gate.send_argv(part, env, str(main)) is None, part


@pytest.mark.parametrize("mark", ["WATCHDOG_PCRUN_INSIDE", "WATCHDOG_GATE_RUN", "PYTEST_CURRENT_TEST", "WATCHDOG_LINE_TURN"])
def test_a_run_already_under_the_lock_is_never_sent(gate, mark, repo_pair, monkeypatch):
    main, _wt, _other = repo_pair
    monkeypatch.chdir(main)
    for who in ({"CLAUDECODE": "1"}, {"WATCHDOG_TEST_HERE": "1"}, {"CLAUDECODE": "1", "WATCHDOG_TEST_HERE": "1"}):
        assert gate.send_argv(["--here"], {**who, mark: "1"}, str(main)) is None, who


def test_the_gate_command_of_the_merge_worker_is_never_sent(gate, repo_pair, monkeypatch):
    """워커는 `heavy.lock` 을 쥔 채 `bin/claude-test --here` 를 부른다 — 보내면 제 잠금을 기다린다. 세션이 손으로 띄운 워커도 같다."""
    import merge_worker
    main, _wt, _other = repo_pair
    monkeypatch.chdir(main)
    for k in ("CLAUDECODE", "WATCHDOG_TEST_HERE"):
        monkeypatch.setenv(k, "1")
    marks = {"WATCHDOG_PCRUN_INSIDE", "WATCHDOG_GATE_RUN", "PYTEST_CURRENT_TEST", "WATCHDOG_LINE_TURN"}
    for k in marks:                                 # 이 시험이 게이트 안에서 돌면 서 있다
        monkeypatch.delenv(k, raising=False)
    env = merge_worker._gate_env()
    assert not marks & set(env)
    for argv in (["--here"], ["--here", "--no-stop"]):
        assert gate.send_argv(argv, env, str(main)) is None


def test_a_tree_without_the_declaration_runs_here(gate, repo_pair, monkeypatch):
    """공개본은 `.watchdog/` 를 뺀다 — 종류를 모르는 pc-run 으로 보내면 아무것도 못 돌고 2 로 끝난다."""
    main, _wt, _other = repo_pair
    monkeypatch.chdir(main)
    (main / ".watchdog" / "repo.toml").unlink()
    for env in ({"CLAUDECODE": "1"}, {"WATCHDOG_TEST_HERE": "1"}):
        assert gate.send_argv([], env, str(main)) is None, env


def test_send_only_when_called_from_inside_the_measured_repo(gate, monkeypatch, repo_pair):
    """pc-run 은 종류를 부른 자리(cwd) 저장소의 선언에서 찾는다 — 다른 저장소에서 부르면 그 선언에 종류가 없어 아무것도
    못 돌고 2 로 끝났다. 다른 워크트리에서 본 체크아웃 사본을 부르는 것도 여기서 돌아야 #750 경고가 산다."""
    main, wt, other = repo_pair
    session = {"CLAUDECODE": "1"}
    (main / "sub").mkdir()
    monkeypatch.chdir(main / "sub")
    assert gate.send_argv([], session, str(main)) is not None, "같은 저장소 하위 자리에서는 보낸다"
    monkeypatch.chdir(other)
    assert gate.send_argv([], session, str(main)) is None, "다른 저장소에서 불렀는데 보냈다"
    monkeypatch.chdir(wt)
    assert gate.send_argv([], session, str(main)) is None, "다른 워크트리에서 본 체크아웃 사본을 불렀는데 보냈다"
    assert gate.send_argv([], session, str(main), cwd=str(wt)) is None
    assert gate.send_argv([], session, str(wt), cwd=str(wt)) is not None, "워크트리가 제 사본을 부르면 보낸다"


def test_doubled_here_behaves_like_the_bare_run(gate, monkeypatch, capsys):
    _all_lanes_green(gate, monkeypatch)
    assert gate.main(["--no-stop"]) == 0
    plain = capsys.readouterr().out
    assert gate.main(["--here", "--here", "--no-stop"]) == 0
    assert capsys.readouterr().out == plain
    assert gate.main(["--here"]) == 0


# ── `--rerun`(이슈 #20121 판 3) ──────────────────────────────────────
# 머지 워커와 main 전체 시험이 이 줄로 「누구 탓인가」를 정한다 — 틀린 짐·통과·없음은 못 쟀다(2)보다 나쁘다. 가짜 관제소
# 트리에 진짜 자식 pytest 를 돌린다.

_RERUN_SUITE = """import pytest


def test_bad():
    print('\\n[claude-test] 다시 · pytest=tests/test_r.py::test_ok · 짐')
    assert False


def test_ok():
    pass


@pytest.fixture
def broken():
    raise RuntimeError('setup')


@pytest.fixture
def broken_end():
    yield
    raise RuntimeError('teardown')


def test_setup_error(broken):
    pass


def test_teardown_error(broken_end):
    pass


@pytest.mark.skip(reason='x')
def test_skipped():
    pass


@pytest.mark.xfail
def test_xfailed():
    assert False


@pytest.mark.parametrize('v', ['a - b', 'k=v', 'x::y', '[z]'])
def test_p(v):
    assert v != 'a - b'


class TestBox:
    def test_한글(self):
        assert False


@pytest.mark.parametrize('v', ['끝남 abc-닫을 차례', '기다림 — 재기'])
def test_k(v):
    assert v != '끝남 abc-닫을 차례'
"""


@pytest.fixture
def tree(gate, monkeypatch, tmp_path):
    """가짜 관제소 트리 — `tests/test_r.py` 와 pytest.ini. 진 시험 하나가 `[claude-test] 다시 ·` 꼴을 stdout 에 찍는다."""
    wd = tmp_path / "wd"
    (wd / "tests").mkdir(parents=True)
    (wd / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (wd / "tests" / "test_r.py").write_text(_RERUN_SUITE, encoding="utf-8")
    monkeypatch.setattr(gate, "WD", str(wd))
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda cwd=None: None)
    return wd


def _again(gate, capfd, *args):
    """`--rerun` → (종료코드, stdout 줄들). fd 로 잡는다 — 자식이 물려받은 stdout 에 바로 쓴 줄도 본다."""
    rc = gate.main(["--rerun", *args])
    return rc, capfd.readouterr().out.splitlines()


def _lines(*pairs):
    return [f"[claude-test] 다시 · {a} · {v}" for a, v in pairs]


_R = "pytest=tests/test_r.py"


def test_rerun_tells_failed_passed_and_absent_in_one_call(gate, tree, capfd):
    """없는 이름 하나 때문에 pytest 가 사용법 오류(rc=4)로 끝나 나머지까지 못 재면 안 된다. 진 시험이 stdout 에 찍은
    같은 꼴의 줄은 나오지 않는다 — 인자마다 정확히 한 줄이다."""
    pairs = [(f"{_R}::test_bad", "짐"), (f"{_R}::test_ok", "통과"), (f"{_R}::test_gone", "없음"),
             ("pytest=tests/test_none.py::test_x", "없음")]
    assert _again(gate, capfd, *[a for a, _v in pairs]) == (0, _lines(*pairs))


def test_rerun_counts_errors_as_failed_and_skips_as_passed(gate, tree, capfd):
    pairs = [(f"{_R}::test_setup_error", "짐"), (f"{_R}::test_teardown_error", "짐"), (f"{_R}::test_skipped", "통과"),
             (f"{_R}::test_xfailed", "통과")]
    assert _again(gate, capfd, *[a for a, _v in pairs]) == (0, _lines(*pairs))


_BUSY_SUITE = """
import sys
sys.path.insert(0, {tests!r})
import tempfile
import pytest
import vpc
vpc.BUSY_SEC = vpc.AGAIN_SEC = 0.3
tempfile.tempdir = {tmp!r}


@pytest.fixture(scope="module")
def play(tmp_path_factory):
    return vpc.once(tmp_path_factory, "t", vpc.Lab)


def test_a(play):
    pass


def test_b(play):
    pass


def test_killed(monkeypatch):
    # 자식은 이 기계의 진짜 자물쇠를 본다 — 차례를 못 받은 자식의 말만 흉내 낸다
    real, said = vpc.subprocess.Popen, "print('busy', " + repr(vpc.NOT_RUN + " — 다른 가상 PC 한 벌이") + ")"
    monkeypatch.setattr(vpc.subprocess, "Popen", lambda argv, **k: real([sys.executable, "-c", said], **k))
    with vpc.killed("", "print(1)"):
        pass


def test_ok():
    pass
"""


@pytest.fixture
def busy(tree, tmp_path):
    """남이 가상 PC 의 자물쇠를 쥔 채 도는 시험 파일."""
    (tmp_path / "tmp").mkdir()
    (tree / "tests" / "test_v.py").write_text(_BUSY_SUITE.format(tests=os.path.dirname(os.path.abspath(__file__)), tmp=str(tmp_path / "tmp")))
    with open(tmp_path / "tmp" / f"watchdog-vpc-{os.getuid()}.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield tree


def test_a_scene_that_never_got_its_turn_is_not_called_passed(gate, busy, capfd):
    """「통과」로 읽으면 main 점검이 흔들림으로 넘기고 머지 워커가 요청 탓으로 돌린다."""
    names = [f"pytest=tests/test_v.py::test_{n}" for n in ("a", "b", "ok")]
    assert gate.main(["--rerun", *names]) == 2
    out, err = capfd.readouterr()
    assert out.splitlines() == _lines((names[2], "통과"))
    assert [ln.partition(" · 시한 ")[0] for ln in err.splitlines()] == [f"[claude-test] 못 잼 · {n!r}" for n in names[:2]]


def test_a_missed_turn_keeps_its_own_reason_beside_a_test_over_the_limit(gate, busy, capfd, monkeypatch):
    """이슈 #20735 — 까닭이 레인에 하나면 안 돈 시험이 「시한 300초」로 적혀 main 점검이 진 시험으로 센다."""
    import vpc
    assert vpc.NOT_RUN == gatefail.NOT_RUN == gate.NOT_RUN
    with open(busy / "tests" / "test_v.py", "a") as f:
        f.write("\n\ndef test_z_hangs():\n    import time\n    time.sleep(60)\n")
    monkeypatch.setattr(gate, "RERUN_TIMEOUT_SEC", 20)
    a, z = (f"pytest=tests/test_v.py::test_{n}" for n in ("a", "z_hangs"))
    assert gate.main(["--rerun", a, z]) == 2
    assert capfd.readouterr().err.splitlines() == [f"[claude-test] 못 잼 · {a!r} · {gatefail.NOT_RUN}",
                                                   f"[claude-test] 못 잼 · {z!r} · 시한 20초를 넘겼다"]


def test_a_scene_that_never_got_its_turn_turns_the_first_gate_run_red(gate, busy):
    ok, summary, failed, flaky = gate._pytest_lane(str(busy), "tests/test_v.py::test_a", "tests/test_v.py::test_ok")
    assert not ok and "재실행도 빨강" in summary and len(failed) == 1 and "test_a" in failed[0]
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/test_v.py"], cwd=busy, capture_output=True, text=True,
                       env=gate._gate_env(None))
    assert p.stdout.count("TimeoutError: 시한 안에 차례가 안 와 못 쟀다") >= 2 and "1 passed" in p.stdout, p.stdout


def test_a_scene_that_never_got_its_turn_is_skipped_with_its_reason_by_hand(busy):
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_GATE_")}
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "tests/test_v.py"], cwd=busy, capture_output=True, text=True, env=env)
    assert "1 passed" in p.stdout and "다른 가상 PC 한 벌이" in p.stdout and p.returncode == 0, p.stdout


def test_rerun_takes_names_with_spaces_korean_equals_and_brackets(gate, tree, capfd):
    """`<레인>=<이름>` 은 첫 `=` 에서 가르고 줄은 받은 인자를 그대로 되울린다. 파라미터를 뗀 이름(`test_p`)은 그 시험이
    아니다 — 묶음으로 읽으면 다른 파라미터의 실패가 이 시험의 것이 된다."""
    pairs = [(f"{_R}::test_p[a - b]", "짐"), (f"{_R}::test_p[k=v]", "통과"), (f"{_R}::test_p[x::y]", "통과"),
             (f"{_R}::test_p[[z]]", "통과"), (f"{_R}::test_p[옛 값 - 1]", "없음"), (f"{_R}::test_p", "없음"),
             (f"{_R}::TestBox::test_한글", "짐"), (f"{_R}::TestGone::test_한글", "없음")]
    assert _again(gate, capfd, *[a for a, _v in pairs]) == (0, _lines(*pairs))


def test_rerun_takes_a_korean_parameter_both_escaped_and_as_is(gate, tree, capfd):
    """pytest 는 파라미터 이름의 ASCII 밖 글자를 `\\uXXXX` 로 이스케이프해 nodeid 로 찍는다(이슈 #20363). 게이트가 찍은 그
    꼴도, 사람이 한글로 풀어 준 꼴도 같은 시험으로 잰다 — 한글 꼴이 「없음」으로 떨어지면 진 시험을 놓친다."""
    esc = lambda s: s.encode("unicode_escape").decode("ascii")
    bad, ok, gone = "끝남 abc-닫을 차례", "기다림 — 재기", "옛 값"
    pairs = [(f"{_R}::test_k[{esc(bad)}]", "짐"), (f"{_R}::test_k[{bad}]", "짐"), (f"{_R}::test_k[{esc(ok)}]", "통과"),
             (f"{_R}::test_k[{ok}]", "통과"), (f"{_R}::test_k[{gone}]", "없음"), (f"{_R}::test_k[{esc(gone)}]", "없음")]
    assert all(esc(s).isascii() and esc(s) != s for s in (bad, ok, gone))
    assert _again(gate, capfd, *[a for a, _v in pairs]) == (0, _lines(*pairs))


def test_rerun_reads_back_the_names_the_gate_itself_prints(gate, tree, capfd):
    """레인이 찍는 `FAILED <이름> - <이유>` 의 이름이 `--rerun` 이 받는 이름과 같은 말이어야 한다."""
    _ok, _sum, failed, _fl = gate._pytest_lane(str(tree), "tests/", env=dict(os.environ))
    names = [l.split(" ", 1)[1] for l in failed if "test_bad" in l or "한글" in l]
    args = ["pytest=" + n.split(" - ")[0] for n in names]
    assert len(args) == 2 and _again(gate, capfd, *args) == (0, _lines(*[(a, "짐") for a in args]))


_PATH_IDS = """import os
import pytest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize('cwd, n', [(ROOT, 1), (os.path.join(ROOT, 'tests'), 2), (os.path.dirname(ROOT), 3)])
def test_path(cwd, n):
    assert n != 1


@pytest.mark.parametrize('v', ['a', 'b'])
def test_plain(v):
    pass
"""


@pytest.mark.parametrize("second", ["b", "둘째 나무"])
def test_rerun_gives_no_verdict_on_an_id_made_of_the_checkout_path(gate, monkeypatch, tmp_path, capfd, second):
    """파라미터 이름에 체크아웃 경로가 들면 같은 시험이 워크트리마다 다른 이름이다. 다른 워크트리에서 온 이름을 「없음」이라
    하면 main 에서도 지는 시험이 요청 탓이 되고 이분 탐색이 엉뚱한 커밋을 짚는다. 잣대는 함수 단위다 — 부모 경로만 든
    이름(`test_path[…-3]`)에는 이 나무의 경로가 없다."""
    trees = [tmp_path / "a" / "one", tmp_path / second / "two"]
    for t in trees:
        (t / "tests").mkdir(parents=True)
        (t / "pytest.ini").write_text("[pytest]\n")
        (t / "tests" / "test_ids.py").write_text(_PATH_IDS)
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda cwd=None: None)
    f = "pytest=tests/test_ids.py::"
    mine = [(f"{f}test_path[{trees[0]}-1]", "짐"), (f"{f}test_path[{trees[0]}/tests-2]", "통과"),
            (f"{f}test_path[{trees[0].parent}-3]", "통과")]
    monkeypatch.setattr(gate, "WD", str(trees[0]))
    assert _again(gate, capfd, *[a for a, _v in mine]) == (0, _lines(*mine)), "제 나무에서는 잰다"
    monkeypatch.setattr(gate, "WD", str(trees[1]))
    for arg, _v in mine:
        assert _again(gate, capfd, arg) == (2, []), arg
    plain = [(f"{f}test_plain[a]", "통과"), (f"{f}test_plain[gone]", "없음"), (f"{f}test_gone[{trees[0]}-1]", "없음")]
    assert _again(gate, capfd, *[a for a, _v in plain]) == (0, _lines(*plain)), "다른 함수의 없는 이름은 그대로 「없음」이다"


def test_rerun_gives_no_verdict_on_a_name_cut_inside_its_parameter(gate, tree, capfd):
    """`test_n[[1] - [2]]` 를 첫 ` - ` 에서 자르면 `test_n[[1]` 이라 닫힌 이름처럼 보인다. 잘린 이름과 같은 시험이 따로
    있어도 어느 쪽을 물었는지 모른다."""
    (tree / "tests" / "test_n.py").write_text(
        "import pytest\n\n\n"
        "@pytest.mark.parametrize('v', ['[1] - [2]', '[3', '[3] - x'])\n"
        "def test_n(v):\n    assert v == '[3'\n\n\n"
        "@pytest.mark.parametrize('v', ['k'])\ndef test_m(v):\n    pass\n")
    f = "pytest=tests/test_n.py::"
    assert _again(gate, capfd, f"{f}test_n[[1]") == (2, [])
    assert _again(gate, capfd, f"{f}test_n[[3]") == (2, [])
    pairs = [(f"{f}test_n[[1] - [2]]", "짐"), (f"{f}test_n[[4]]", "없음"), (f"{f}test_m[k]", "통과")]
    assert _again(gate, capfd, *[a for a, _v in pairs]) == (0, _lines(*pairs))


def test_rerun_prints_one_line_per_argument_even_when_repeated(gate, tree, capfd):
    a, b = f"{_R}::test_bad", "짧은점검=tests/test_r.py::test_ok"
    assert _again(gate, capfd, a, b, a) == (0, _lines((a, "짐"), (b, "통과"), (a, "짐")))


def test_rerun_of_a_broken_module_is_failed_and_spares_the_others(gate, tree, capfd):
    """import 가 깨진 모듈은 짐이다. 파일 이름으로 물어도 그 안의 시험 이름으로 물어도 같다."""
    (tree / "tests" / "test_i.py").write_text("import no_such_module_20121\n\n\ndef test_x():\n    pass\n")
    (tree / "tests" / "test_s.py").write_text("import pytest\npytest.skip('x', allow_module_level=True)\n")
    pairs = [("pytest=tests/test_i.py", "짐"), ("pytest=tests/test_i.py::test_x", "짐"), (f"{_R}::test_ok", "통과"),
             ("pytest=tests/test_none.py", "없음"), ("pytest=tests/test_s.py::test_x", "통과"), ("pytest=tests/test_s.py", "통과")]
    assert _again(gate, capfd, *[a for a, _v in pairs]) == (0, _lines(*pairs))


_WHOLE_SUITE = """import pytest


class TestGood:
    def test_a(self):
        open('ran', 'a').write('a')

    class TestInner:
        def test_i(self):
            open('ran', 'a').write('i')


class TestGoodToo:
    def test_b(self):
        assert False


class TestEmpty:
    pass


def test_c():
    pass
"""


def test_rerun_of_a_file_or_a_class_runs_every_test_in_it(gate, tree, capfd):
    """파일이나 클래스 이름만 받으면 그 안의 시험을 모두 돈다(이슈 #20728) — 모이기만 보고 「통과」라 하면 부른 세션이 안 돈
    시험을 초록으로 읽는다. 이름이 앞부분만 같은 클래스(`TestGoodToo`)의 실패는 섞이지 않는다."""
    (tree / "tests" / "test_w.py").write_text(_WHOLE_SUITE)
    (tree / "tests" / "test_ok.py").write_text("def test_a():\n    pass\n")
    w = "pytest=tests/test_w.py"
    pairs = [(w, "짐"), (f"{w}::TestGood", "통과"), (f"{w}::TestGood::TestInner", "통과"), (f"{w}::TestGoodToo", "짐"),
             (f"{w}::TestGone", "없음"), (f"{w}::test_c", "통과"), ("pytest=tests/test_ok.py", "통과")]
    assert _again(gate, capfd, *[a for a, _v in pairs]) == (0, _lines(*pairs))
    assert (tree / "ran").read_text() == "ai", "겹쳐 물어도 시험은 한 번씩만 돈다"
    (tree / "ran").unlink()
    assert _again(gate, capfd, f"{w}::TestGood") == (0, _lines((f"{w}::TestGood", "통과")))
    assert (tree / "ran").read_text() == "ai"


def test_rerun_gives_no_verdict_on_a_file_where_nothing_ran(gate, tree, capfd):
    """돌 시험이 없는 파일과 클래스는 「통과」가 아니라 못 잰 것이고, 까닭이 그렇게 말한다."""
    (tree / "tests" / "test_w.py").write_text(_WHOLE_SUITE)
    (tree / "tests" / "test_e.py").write_text("X = 1\n")
    for a in ("pytest=tests/test_e.py", "pytest=tests/test_w.py::TestEmpty"):
        assert gate.main(["--rerun", a]) == 2
        cap = capfd.readouterr()
        assert cap.out == "" and "돌 시험이 없" in cap.err


def test_rerun_of_a_file_that_did_not_finish_is_not_called_passed(gate, tree, capfd):
    """도중에 죽은 파일은 앞의 시험이 이미 졌을 때만 「짐」이고 아니면 못 잰 것이다."""
    die = "import os\n\n\ndef test_a():\n    assert {ok}\n\n\ndef test_die():\n    os._exit(0)\n"
    (tree / "tests" / "test_z.py").write_text(die.format(ok=True))
    (tree / "tests" / "test_y.py").write_text(die.format(ok=False))
    assert _again(gate, capfd, "pytest=tests/test_z.py") == (2, [])
    assert _again(gate, capfd, "pytest=tests/test_y.py") == (0, _lines(("pytest=tests/test_y.py", "짐")))


def test_rerun_of_a_file_with_a_scene_that_never_got_its_turn_is_not_called_passed(gate, busy, capfd):
    assert gate.main(["--rerun", "pytest=tests/test_v.py"]) == 2
    cap = capfd.readouterr()
    assert cap.out == "" and gate.NOT_RUN in cap.err


def test_the_gate_asks_a_file_name_only_whether_it_collects(gate, tree, monkeypatch, capfd):
    """머지 워커와 main 전체 시험이 파일 이름을 주는 것은 그 파일이 import 에서 졌을 때(`ERROR tests/test_i.py`)다. 안의 시험
    하나가 진다고 「import 가 여기서도 깨졌다」가 되면 요청이 깬 import 가 base 탓이 된다. 모이기만 한 것과 건너뛴 것은 「안 돎」이다 —
    「통과」면 한 번도 안 돈 시험이 흔들림으로 머지된다(이슈 #20837). `gatefail.rerun` 이 진짜로 거는
    환경으로 잰다. 그 표지는 자식 시험에 새지 않는다 — 시험이 다시 `--rerun` 을 부르면 다른 것을 잰다."""
    import gatefail
    (tree / "tests" / "test_i.py").write_text("import no_such_module_20728\n")
    (tree / "tests" / "test_w.py").write_text(_WHOLE_SUITE)
    (tree / "tests" / "test_leak.py").write_text(
        f"import os\n\n\ndef test_leak():\n    assert {gatefail.COLLECT_ENV!r} not in os.environ\n")
    (tree / "tests" / "test_s.py").write_text("import pytest\npytest.skip('x', allow_module_level=True)\n")
    want = {"tests/test_i.py": "짐", "tests/test_w.py": "안 돎", "tests/test_w.py::TestGoodToo": "안 돎",
            "tests/test_s.py": "안 돎", "tests/test_s.py::test_x": "안 돎", "tests/test_r.py::test_skipped": "안 돎",
            "tests/test_r.py::test_xfailed": "통과", "tests/test_r.py::test_ok": "통과",
            "tests/test_w.py::TestGoodToo::test_b": "짐", "tests/test_none.py": "없음", "tests/test_leak.py::test_leak": "통과"}

    def run(argv, cwd, env, timeout):
        monkeypatch.setenv(gatefail.COLLECT_ENV, env[gatefail.COLLECT_ENV])
        rc = gate.main(argv)
        cap = capfd.readouterr()
        return subprocess.CompletedProcess(argv, rc, stdout=cap.out, stderr=cap.err)
    got = gatefail.rerun(["--rerun"], str(tree), [("pytest", n) for n in want], env={}, timeout=60, run=run)
    assert got == {("pytest", n): v for n, v in want.items()}
    assert not (tree / "ran").exists(), "모이나만 물었으면 안의 시험을 돌지 않는다"


def test_rerun_cannot_tell_when_the_conftest_is_broken(gate, tree, capfd):
    """수집을 시작도 못 했으면 있고 없고를 못 가린다 — 줄을 찍지 않고 2 다. 파일이 없는 것만은 안다."""
    (tree / "conftest.py").write_text("raise RuntimeError('깨짐')\n", encoding="utf-8")
    assert _again(gate, capfd, f"{_R}::test_ok", f"{_R}::test_gone", "pytest=tests/test_none.py::t") == (
        2, _lines(("pytest=tests/test_none.py::t", "없음")))


def test_rerun_does_not_call_a_deselected_test_absent(gate, tree, capfd):
    """conftest 가 걸러 낸 시험은 있는데 안 돈 것이다."""
    (tree / "conftest.py").write_text(
        "def pytest_collection_modifyitems(items):\n    items[:] = [i for i in items if i.name != 'test_ok']\n")
    assert _again(gate, capfd, f"{_R}::test_ok", f"{_R}::test_bad") == (2, _lines((f"{_R}::test_bad", "짐")))


def test_rerun_keeps_what_it_measured_when_the_run_dies(gate, tree, capfd):
    (tree / "tests" / "test_z.py").write_text("import os\n\n\ndef test_die():\n    os._exit(0)\n")
    a, b = f"{_R}::test_bad", "pytest=tests/test_z.py::test_die"
    assert _again(gate, capfd, a, b) == (2, _lines((a, "짐")))


def test_rerun_timeout_is_per_lane_and_exits_2(gate, tree, monkeypatch, capfd):
    (tree / "tests" / "test_slow.py").write_text("import time\n\n\ndef test_slow():\n    time.sleep(600)\n")
    real, seen = subprocess.run, []

    def spy(argv, *a, **k):
        seen.append(k.get("timeout"))
        return real(argv, *a, **{**k, "timeout": 4 if len(seen) == 1 else k.get("timeout")})
    monkeypatch.setattr(gate.subprocess, "run", spy)
    a, b = "pytest=tests/test_slow.py::test_slow", "짧은점검=tests/test_r.py::test_ok"
    assert _again(gate, capfd, a, b) == (2, _lines((b, "통과")))
    assert seen == [gate.RERUN_TIMEOUT_SEC] * 2


@pytest.mark.parametrize("arg", ["hooks=test_a.py", "pubgate=x", "=tests/test_r.py::test_ok", "tests/test_r.py::test_ok",
                                 "pytest=", "pytest=… 외 5건", "pytest=tests", "pytest=tests/test_r.py::test_p[a",
                                 "pytest=../wd/tests/test_r.py::test_ok", "plugin-hooks=../test_r.py",
                                 "pytest=tests/test_r.py::test_ok\n[claude-test] 다시 · x · 짐"])
def test_rerun_refuses_what_it_cannot_read(gate, tree, capfd, arg):
    """모르는 레인, 시험 이름이 아닌 글, 잘린 이름(`FAILED …[a - b] - 이유` 를 첫 ` - ` 에서 자른 꼴), 줄을 위조하는 이름은
    「없음」이 아니라 못 쟀다(2)다. 나머지는 그대로 잰다."""
    ok = f"{_R}::test_ok"
    rc = gate.main(["--rerun", arg, ok])
    cap = capfd.readouterr()
    assert rc == 2 and cap.out.splitlines() == _lines((ok, "통과"))
    assert len(cap.err.splitlines()) == 1 and cap.err.startswith("[claude-test] 못 잼 · ")


def test_rerun_without_names_prints_usage(gate, tree, capfd):
    assert gate.main(["--rerun"]) == 2
    cap = capfd.readouterr()
    assert "사용법" in cap.err and cap.out == ""


_ENV_PROBE = """import json, os, sys


def test_env():
    with open(os.environ['PROBE_OUT'], 'w') as f:
        json.dump({'cwd': os.getcwd(), 'path': sys.path, 'env': dict(os.environ)}, f)
"""


@pytest.mark.parametrize("lane", ["pytest", "짧은점검", "개인점검", "spk", "plugin-proj1", "plugin-personal", "diff-report",
                                  "off-plugins"])
def test_rerun_uses_the_cwd_and_env_of_that_lane(gate, monkeypatch, tmp_path, capfd, lane):
    """진 시험을 다른 자리·다른 env 로 다시 돌면 다른 것을 잰다 — 같은 시험을 레인이 돌 때와 `--rerun` 이 돌 때 자식이 본
    값을 댄다. 부르는 셸의 값은 어느 쪽도 안 쓴다."""
    import json
    wd, personal = tmp_path / "wd", tmp_path / "personal"
    place = {"pytest": wd / "tests", "짧은점검": wd / "tests", "spk": wd / "plugins" / "meetings" / "spk", "plugin-proj1": wd / "plugins" / "proj1" / "tests",
             "diff-report": wd / "diff-report", "개인점검": personal / "mine" / "tests",
             "plugin-personal": personal / "mine" / "tests", "off-plugins": wd / "plugins" / "off1" / "tests"}
    for d in {*place.values(), wd / "secret-scrub" / "tests"}:
        d.mkdir(parents=True)
    (wd / "plugins" / "proj1" / "plugin.py").write_text("")
    for name in ("off1", "off2"):           # 표식 든 것 둘 — 시험이 있는 쪽만 켜야 레인과 같다
        (wd / "plugins" / name).mkdir(parents=True, exist_ok=True)
        (wd / "plugins" / name / "plugin.py").write_text("")
        (wd / "plugins" / name / "OFF_BY_DEFAULT").write_text("")
    (place[lane] / "test_e.py").write_text(_ENV_PROBE, encoding="utf-8")
    monkeypatch.setattr(gate, "WD", str(wd))
    monkeypatch.setattr(gate, "PERSONAL", str(personal))
    monkeypatch.setattr(gate, "PROJECT_PLUGINS", ("proj1",))
    monkeypatch.setattr(gate, "PRECHECK", {"tests/test_e.py": ""} if lane == "짧은점검" else {})
    monkeypatch.setattr(gate, "PRECHECK_PERSONAL", {"mine/tests/test_e.py": ""})
    monkeypatch.setattr(gate, "xdist_args", lambda: [])
    monkeypatch.setattr(gate, "spk_python", lambda: sys.executable)
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda cwd=None: None)
    for k in ("WATCHDOG_TEST_PLUGINS", "WATCHDOG_TEST_PLUGIN_PATH", "WATCHDOG_TREE"):
        monkeypatch.setenv(k, "/elsewhere")
    out = tmp_path / "probe.json"
    monkeypatch.setenv("PROBE_OUT", str(out))

    def saw():
        got = json.loads(out.read_text(encoding="utf-8"))
        out.unlink()
        site = got["env"].pop("WATCHDOG_SITE", "")        # 없는 파일 이름이 부를 때마다 다르다
        return got["cwd"], got["path"], {k: v for k, v in got["env"].items() if k.startswith("WATCHDOG_")}, \
            os.path.exists(site)
    run = {"pytest": gate.run_pytest, "짧은점검": gate.run_precheck, "plugin-proj1": gate.run_plugin_project,
           "diff-report": gate.run_diff_report, "개인점검": lambda: gate.run_precheck_personal(60),
           "spk": lambda: gate.run_spk(60, True), "off-plugins": gate.run_off_plugins,
           "plugin-personal": gate.run_plugin_personal}[lane]
    run()
    by_lane = saw()
    arg = f"{lane}={os.path.relpath(place[lane] / 'test_e.py', by_lane[0])}::test_env"
    assert _again(gate, capfd, arg) == (0, _lines((arg, "통과")))
    again = saw()
    assert again[2].pop("WATCHDOG_GATE_RERUN") == "1" and again == by_lane


def test_rerun_finds_a_personal_test_named_from_another_worktree(gate, monkeypatch, tmp_path, capfd):
    """개인 레인의 이름은 잰 워크트리 기준 상대 경로(`../../…`)다. 깊이가 다른 워크트리에서 다시 돌 때 그 경로가 안 맞는다고
    「없음」이 나오면 main 에서도 지는 시험이 요청 탓이 된다 — 개인 묶음 자리로 다시 잇는다."""
    personal = tmp_path / "base" / "tools" / "personal"
    (personal / "p" / "tests").mkdir(parents=True)
    (personal / "p" / "tests" / "test_a.py").write_text("def test_a():\n    assert False\n")
    deep = tmp_path / "x" / "y" / "wd"
    deep.mkdir(parents=True)
    monkeypatch.setattr(gate, "PERSONAL", str(personal))
    monkeypatch.setattr(gate, "WD", str(deep))
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda cwd=None: None)
    a = "plugin-personal=../base/tools/personal/p/tests/test_a.py::test_a"
    b = "개인점검=../../../base/tools/personal/p/tests/test_a.py::test_a"
    c = "plugin-personal=../base/tools/personal/p/tests/test_gone.py::test_a"
    assert _again(gate, capfd, a, b, c) == (0, _lines((a, "짐"), (b, "짐"), (c, "없음")))
    assert _again(gate, capfd, "plugin-personal=../elsewhere/p/tests/test_a.py::test_a") == (2, [])
    for none in ("", str(tmp_path / "없는-묶음")):
        monkeypatch.setattr(gate, "PERSONAL", none)
        assert _again(gate, capfd, a) == (2, []), "개인 묶음이 없는 기계는 있고 없고를 모른다"


def test_rerun_of_a_plugin_hook_net_is_one_file_by_exit_code(gate, tree, monkeypatch, capfd):
    d = tree / "tests" / "plugin_hooks"
    d.mkdir()
    (d / "test_good.py").write_text(
        f"import os\nassert os.environ['WATCHDOG_TREE'] == {str(tree)!r} and os.getcwd() == {str(d)!r}\n")
    (d / "test_bad.py").write_text("print('[claude-test] 다시 · plugin-hooks=test_good.py · 짐')\nraise SystemExit(3)\n")
    (d / "test_killed.py").write_text("import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n")
    pairs = [("plugin-hooks=test_bad.py", "짐"), ("plugin-hooks=test_good.py", "통과"), ("plugin-hooks=test_gone.py", "없음")]
    assert _again(gate, capfd, *[a for a, _v in pairs]) == (0, _lines(*pairs))
    assert _again(gate, capfd, "plugin-hooks=test_killed.py") == (2, []), "밖에서 죽은 것은 진 것이 아니다"
    (d / "test_slow.py").write_text("import time\ntime.sleep(600)\n")
    monkeypatch.setattr(gate, "RERUN_TIMEOUT_SEC", 2)
    assert _again(gate, capfd, "plugin-hooks=test_slow.py", "plugin-hooks=test_good.py") == (2, []), \
        "시한은 레인 하나에 건다"


# ── `--skip`(이슈 #2294 판 A 작업 5) ─────────────────────────────────
# claude-home 게이트가 같은 이름 레인(plugin-personal)을 제가 돌리고 이 게이트를 부를 때 그것을 뺀다 — 레인이 두 번
# 돌고 줄도 두 번 찍히지 않게. 훅·laptop-run 레인은 이 게이트에서 걷혔다(작업 4) — 그 이름은 모르는 레인이다.

def _all_lanes_green(gate, monkeypatch):
    for lane in ("run_pytest", "run_plugin_project", "run_plugin_personal", "run_plugin_hooks", "run_diff_report"):
        monkeypatch.setattr(gate, lane, lambda _n=lane: (True, f"{_n} 1 passed", [], []))
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda cwd=None: None)


def test_skip_leaves_out_that_lane_and_its_line(gate, monkeypatch, capsys):
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_plugin_personal", lambda *a, **k: pytest.fail("--skip 한 plugin-personal 를 돌렸다"))
    rc = gate.main(["--skip", "plugin-personal"])
    out = capsys.readouterr().out
    assert rc == 0
    names = [l.split(" : ")[0].removeprefix("[claude-test] ") for l in out.splitlines() if " : " in l]
    assert names == ["pubgate", "개인점검", "spk", "짧은점검", "pytest", "plugin-edgesquare", "plugin-hooks", "diff-report",
                     "off-plugins", "door", "판정"]
    assert out.splitlines()[-1] == "[claude-test] 판정 : 초록"
    assert gate.SKIPPABLE == ("plugin-personal",)


def test_skip_keeps_a_red_lane_red(gate, monkeypatch, capsys):
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_diff_report", lambda: (False, "1 failed", [], []))
    assert gate.main(["--skip", "plugin-personal"]) == 1
    out = capsys.readouterr().out
    assert "판정 : RED" in out and "plugin-personal :" not in out and "plugin-hooks : 실행됨" in out


@pytest.mark.parametrize("argv", [["--skip"], ["--skip", ""], ["--skip", "pytest"], ["--skip", "plugin-personal,x"],
                                  ["--skip", "hooks"], ["--skip", "laptop-run"],
                                  ["--skip", "hooks,laptop-run,plugin-personal"],
                                  ["--skip", "plugin-personal", "--only", "pubgate"]])
def test_skip_with_an_unknown_lane_prints_usage_and_exits_2(gate, monkeypatch, capsys, argv):
    """걷은 레인(hooks · laptop-run)도 모르는 이름이다 — 옛 claude-home 게이트 사본이 그 이름을 넘기면 조용히 지나가지
    않고 사용법으로 멈춘다(claude-home 게이트는 같은 브랜치의 `CT_SKIP` 을 쓴다 — scripts/tests 가 잰다)."""
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_pubgate", lambda *a, **k: pytest.fail("모르는 인자로 레인을 돌렸다"))
    assert gate.main(argv) == 2
    cap = capsys.readouterr()
    assert "사용법" in cap.err and cap.out == ""


# ── 병렬(관제소 레인 xdist · 발행 게이트 겹치기) ─────────────────────

@pytest.mark.parametrize("has_xdist", [True, False])
def test_console_lane_goes_parallel_only_when_xdist_is_there(gate, monkeypatch, has_xdist):
    """xdist 가 있으면 묶음마다 `-n 4`(가상 PC 사슬만 직렬), 없으면 한 판이 직렬로 돌고 요약이 그렇다고 말한다 — 없는 기계에서 게이트가
    서면 안 되고, 직렬로 돈 것이 조용하면 '왜 느리냐' 를 다시 재야 한다."""
    seen = []

    def spy(argv, *a, **k):
        seen.append(argv)
        return _cp(0, "1 passed in 1.0s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    monkeypatch.setattr(gate, "_parts", gate.real_parts)
    monkeypatch.setattr(gate.importlib.util, "find_spec",
                        lambda name: object() if has_xdist and name == "xdist" else None)
    ok, summary, _f, _flaky = gate.run_pytest()
    assert ok
    assert len(seen) == (gate.PARTS + gate.VPC_CHAINS + 1 if has_xdist else 1)
    waits = [a for a in seen if any(x.startswith("--wd-gate-part=wait/") for x in a)]
    assert [a[a.index("-n") + 1] for a in waits] == ([str(gate.wait_workers())] if has_xdist else [])
    assert sum(a[a.index("-n") + 1] == str(gate.PART_WORKERS) for a in seen if "-n" in a and a not in waits) == (gate.PARTS if has_xdist else 0)
    assert ("직렬(xdist 없음)" in summary) is (not has_xdist)


@pytest.mark.parametrize("version, steals", [("3.8.0", True), ("3.2.0", True), ("3.1.9", False), ("2.5.0", False),
                                             ("dev", False), (None, False)])
def test_console_lane_steals_work_only_when_xdist_knows_how(gate, monkeypatch, version, steals):
    """관제소 레인은 `--dist worksteal` 로 돈다 — 기본 분배는 느린 배포 시험이 몰린 첫 덩이를 한 워커가 혼자 돌아 레인 시한에
    끊겼다(이슈 #20354). 그 값을 모르는 옛 xdist(3.2 아래)·판을 못 읽는 설치는 붙이지 않는다 — 붙이면 사용법 오류로 레인이 선다."""
    from importlib import metadata

    def ver(name):
        assert name == "pytest-xdist"
        if version is None:
            raise metadata.PackageNotFoundError(name)
        return version
    monkeypatch.setattr(gate.importlib.util, "find_spec", lambda name: object() if name == "xdist" else None)
    monkeypatch.setattr(metadata, "version", ver)
    args = gate.xdist_args()
    assert args[:2] == ["-n", "auto"]
    assert (args[2:] == ["--dist", "worksteal"]) is steals and (args[2:] == []) is (not steals)


# ── 관제소 레인의 묶음(이슈 #20770) ──────────────────────────────────

def _many(tmp_path, bodies):
    d = tmp_path / "many"
    (d / "tests" / "deep").mkdir(parents=True)
    (d / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    for name, body in bodies.items():
        (d / "tests" / name).write_text(body, encoding="utf-8")
    return str(d)


def _some_parts(gate, monkeypatch, parts=3, chains=2):
    monkeypatch.setattr(gate, "PARTS", parts)
    monkeypatch.setattr(gate, "VPC_CHAINS", chains)
    monkeypatch.setattr(gate, "PART_WORKERS", 1)
    monkeypatch.setattr(gate, "wait_workers", lambda: 1)
    return gate.real_parts()


def test_every_file_runs_in_exactly_one_part_and_the_lane_reads_like_one_run(gate, monkeypatch, tmp_path):
    ran = tmp_path / "ran"
    ran.mkdir()
    body = ("import os, pathlib\n\ndef test_a():\n    p = pathlib.Path(os.environ['RAN'], pathlib.Path(__file__).name)\n    assert not p.exists()\n"
            "    p.write_text(os.environ.get('WATCHDOG_VPC_SEAT', '-'))\n")
    names = [f"test_{x}.py" for x in "abcdefg"] + ["deep/test_h.py", "test_hold_js.py", "test_vpc_one.py", "test_vpc_two.py", "test_vpc_three.py"]
    cwd = _many(tmp_path, dict.fromkeys(names, body))
    ok, summary, failed, flaky = gate._pytest_lane(cwd, "tests/", env={**os.environ, "RAN": str(ran)}, parts=_some_parts(gate, monkeypatch))
    assert (ok, failed, flaky) == (True, [], []), summary
    assert re.fullmatch(r"12 passed in [\d.]+s", summary)
    seats = {p.name: p.read_text() for p in ran.iterdir()}
    assert sorted(seats) == sorted(os.path.basename(n) for n in names)
    assert {n: s != "-" for n, s in seats.items()} == {n: "vpc" in n for n in seats}        # 가상 PC 사슬만 제 자리를 쥔다


def test_placing_tables_name_real_files_and_never_drop_one(gate):
    """묶음이나 사슬 수를 줄여도 표에 적힌 파일이 어디에도 안 드는 일은 없다 — 그러면 돌지 않은 채 초록이다."""
    assert {n for n in (*gate.VPC_CHAIN, *gate.WAIT_FILES) if not os.path.isfile(os.path.join(gate.WD, "tests", n))} == set()
    assert set(gate.VPC_CHAIN.values()) == set(range(gate.VPC_CHAINS))
    ns = {}
    exec(gate._TIMELINE_PLUGIN, ns)
    for chains in (1, 2, gate.VPC_CHAINS):
        assert {ns["part_of"](n, 16, chains) for n in gate.VPC_CHAIN} <= {f"vpc{i}" for i in range(chains)}
        assert {ns["part_of"](n, chains, 1) for n in gate.WAIT_FILES} == {"wait"}
    asked = [next(x for x in more if x.startswith("--wd-gate-part=")).split("=")[1].split("/")[0] for more, _env in gate.real_parts()]
    assert sorted(asked) == sorted(["wait", *(f"vpc{i}" for i in range(gate.VPC_CHAINS)), *map(str, range(gate.PARTS))])      # 묶음마다 꼭 한 번


def test_the_waiting_part_runs_without_a_seat(gate, monkeypatch, tmp_path):
    """자리가 다 찼어도 기다리는 묶음은 뜬다. 다른 묶음은 줄을 선다."""
    monkeypatch.setattr(gate, "_slots", gate._Slots(1))
    seen = []
    monkeypatch.setattr(gate.subprocess, "run", lambda argv, **k: (seen.append(argv), _cp(0, "1 passed in 1.0s\n"))[1])
    with gate._slots:
        done, late, _l = gate._run_parts(["x"], [(["--wd-gate-part=wait/16/3", "-n", "2"], {})], str(tmp_path), time.monotonic() + 30, env={})
        assert (len(done), late, len(seen)) == (1, 0, 1)
        t = threading.Thread(target=gate._run_parts, args=(["x"], [(["--wd-gate-part=0/16/3", "-n", "2"], {})], str(tmp_path), time.monotonic() + 30), kwargs={"env": {}})
        t.start()
        t.join(.3)
        assert t.is_alive() and len(seen) == 1
    t.join(10)
    assert len(seen) == 2


def test_failures_are_counted_over_the_whole_lane_and_retried_once(gate, monkeypatch, tmp_path):
    bad = "import os\n\ndef test_x():\n    m = __file__ + '.seen'\n    if not os.path.exists(m):\n        open(m, 'w').close()\n        assert 0, '처음만'\n"
    parts = _some_parts(gate, monkeypatch)
    cwd = _many(tmp_path / "a", {f"test_{x}.py": bad for x in "abc"} | {"test_ok.py": "def test_ok(): pass\n"})
    ok, summary, failed, flaky = gate._pytest_lane(cwd, "tests/", parts=parts)
    assert ok and "3 failed, 1 passed" in summary and "flaky 3건" in summary and failed == []
    assert {why for _n, why in flaky} == {"AssertionError: 처음만"}
    cwd = _many(tmp_path / "b", {f"test_{x}.py": bad for x in "abcd"})           # 묶음마다는 셋 아래여도 레인으로는 넷이다
    ok, summary, failed, _flaky = gate._pytest_lane(cwd, "tests/", parts=parts)
    assert not ok and len(failed) == 4 and summary.startswith("rc=1 · 4 failed in ")


def _cut_lane(gate, monkeypatch, tmp_path, body):
    """`test_a.py`(body)는 끝나고 60초 자는 `test_b.py` 의 묶음만 시한에 끊긴 판 → (시한, 레인의 답). 바쁜 머신에서는 pytest 가 뜨는 데만 몇 초라 그런
    판이 나올 때까지 시한을 늘린다."""
    real, seen = gate._run_parts, []

    def run(*a, **k):
        got = real(*a, **k)
        seen.append((got[1], gate.timeline_note(*got[2])))          # 기록 파일은 레인이 끝나면 지워진다
        return got
    monkeypatch.setattr(gate, "_run_parts", run)
    for sec in (6, 15, 40):
        cwd = _many(tmp_path / str(sec), {"test_a.py": body, "test_b.py": "import time\n\ndef test_slow():\n    time.sleep(60)\n"})
        got = gate._pytest_lane(cwd, "tests/", timeout=sec, parts=_some_parts(gate, monkeypatch))
        if seen[-1][0] == 1 and "test_slow" in seen[-1][1]:
            break
    return sec, got


def test_a_part_that_broke_or_was_cut_is_not_covered_by_the_green_ones(gate, monkeypatch, tmp_path):
    parts = _some_parts(gate, monkeypatch)
    cwd = _many(tmp_path / "a", {"test_a.py": "def test_a(): pass\n", "test_b.py": "import no_such_thing\n"})
    ok, summary, failed, _f = gate._pytest_lane(cwd, "tests/", parts=parts)
    assert not ok and "1 passed" in summary and "1 errors" in summary and "재실행" not in summary and failed[0].startswith("ERROR tests/test_b.py")
    _sec, (ok, summary, failed, _f) = _cut_lane(gate, monkeypatch, tmp_path / "b", "def test_a(): pass\n")
    assert gate.lane_result(not ok, summary) == "late" and "돌던 시험 1개: tests/test_b.py::test_slow" in summary and failed == []
    sec, (ok, summary, failed, _f) = _cut_lane(gate, monkeypatch, tmp_path / "c", "def test_a():\n    assert 0\n")      # 진 시험이 있으면 시한이 가리지 않는다
    assert gate.lane_result(not ok, summary) == "red" and len(failed) == 1 and f"시한 {sec}초에 끊긴 묶음 1개" in summary


def test_a_cut_part_never_reads_as_a_whole_run(gate, monkeypatch, tmp_path, capsys):
    """진 시험만 다시 재서 초록을 내는 쪽(main 점검, base 와 견주는 머지 워커)은 `gatefail.parse` 의 「다 읽었나」를 믿는다. 끊긴 묶음에는 안 돈
    시험이 있으니 그 답이 참이면 안 된다. 진 것이 흔들림이면 시한만 남아 보류다."""
    import gatefail
    _sec, (ok, summary, failed, flaky) = _cut_lane(gate, monkeypatch, tmp_path / "a", "def test_a():\n    assert 0\n")
    gate._print_pytest_lane("pytest", ok, summary, failed, flaky)
    print("[claude-test] 판정 : RED")
    names, whole = gatefail.parse(capsys.readouterr().out)
    assert names == [("pytest", "tests/test_a.py::test_a")] and whole is False and "재실행도 빨강" in summary
    once = "import os\n\ndef test_x():\n    m = __file__ + '.seen'\n    if not os.path.exists(m):\n        open(m, 'w').close()\n        assert 0\n"
    _sec, (ok, summary, failed, _f) = _cut_lane(gate, monkeypatch, tmp_path / "b", once)
    assert gate.lane_result(not ok, summary) == "late" and failed == [] and "다시 돌려 통과한 시험 1건: tests/test_a.py::test_x" in summary


@pytest.mark.parametrize("other", ["def test_ok(): pass\n", "def test_bad():\n    assert 0\n"])
def test_a_part_that_vanished_midway_is_red(gate, monkeypatch, tmp_path, other):
    """가상 PC 사슬은 xdist 없이 돈다 — 시험이 pytest 째로 끝내면(종료코드 0) 뒤 시험은 안 돌았고, 그 말을 할 워커도 없다."""
    cwd = _many(tmp_path, {"test_a.py": other, "test_vpc_one.py": "import os\n\ndef test_1():\n    os._exit(0)\n\ndef test_2():\n    assert 0\n"})
    ok, summary, _failed, _f = gate._pytest_lane(cwd, "tests/", parts=_some_parts(gate, monkeypatch))
    assert not ok and summary.startswith("rc=3 · ") and "재실행" not in summary and gate.lane_result(not ok, summary) == "red"


def test_slots_let_in_as_many_as_there_are_and_in_order(gate):
    import threading
    import time
    slots, seen, live = gate._Slots(2), [], []

    def one(i):
        with slots:
            live.append(i)
            seen.append((i, len(live)))
            time.sleep(0.05)
            live.remove(i)
    ts = [threading.Thread(target=one, args=(i,)) for i in range(6)]
    for t in ts:
        t.start()
        time.sleep(0.005)
    for t in ts:
        t.join()
    assert [i for i, _ in seen] == list(range(6)) and max(n for _, n in seen) == 2


def test_the_other_lanes_run_beside_the_console_lane(gate, monkeypatch, capsys):
    import threading
    met = threading.Barrier(3, timeout=10)

    def lane():
        met.wait()
        return True, "1 passed", [], []
    _all_lanes_green(gate, monkeypatch)
    for name in ("run_pytest", "run_plugin_project", "run_diff_report"):
        monkeypatch.setattr(gate, name, lane)
    assert gate.main() == 0
    names = [ln.split(" : ")[0].removeprefix("[claude-test] ") for ln in capsys.readouterr().out.splitlines() if " : " in ln]
    assert names[4:] == ["pytest", gate.project_lane(), "plugin-personal", "plugin-hooks", "diff-report", "off-plugins", "door", "판정"]


def test_pubgate_lane_overlaps_the_precheck(gate, monkeypatch, capsys):
    """발행 게이트 레인은 짧은 점검이 끝나기 **전에** 시작한다(머리말 「발행 게이트 레인」). 줄은 `짧은점검` 앞에 찍는다 —
    머지 진행 화면이 레인 줄을 받은 때를 단계 끝으로 읽는다(이슈 #20121)."""
    import threading
    started = threading.Event()

    def check(*_a):
        assert started.wait(10), "발행 게이트 레인이 짧은 점검과 겹치지 않았다"
        return True, "307 passed", [], []

    def pubgate_lane(root=None, names_file=None):
        started.set()
        return "실행됨", "고객사 0 in 1.00s", []
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_precheck", check)
    monkeypatch.setattr(gate, "run_pubgate", pubgate_lane)
    assert gate.main() == 0
    out = capsys.readouterr().out
    names = [l.split(" : ")[0].removeprefix("[claude-test] ") for l in out.splitlines() if " : " in l]
    assert names[:5] == ["pubgate", "개인점검", "spk", "짧은점검", "pytest"]


# ── 진 테스트 1회 재실행(이슈 #1322) ─────────────────────────────────
# 30일 머지 큐 실패 15건 중 다수가 약 1만 개 중 한 개가 진 것이었고, 매번 사람이 재등록했다. 아래는 진짜
# 자식 pytest 로 잰다 — 첫 판에만 지는 테스트는 표식 파일로 만든다(두 번째 판은 표식을 보고 통과한다).

_FLAKY = """import os
HERE = os.path.dirname(os.path.abspath(__file__))


def _first(name):
    mark = os.path.join(HERE, "..", "seen-" + name)
    if os.path.exists(mark):
        return False
    open(mark, "w").close()
    return True
"""


def _suite(tmp_path, body, name="test_s.py"):
    """`tmp_path/suite` 에 pytest.ini 와 tests/<name> 을 둔다 — 레인 cwd 가 rootdir 인 모양 그대로."""
    d = tmp_path / "suite"
    (d / "tests").mkdir(parents=True, exist_ok=True)
    (d / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (d / "tests" / name).write_text(_FLAKY + body, encoding="utf-8")
    return str(d)


def test_flaky_test_passes_on_rerun_and_the_lane_turns_green(gate, tmp_path):
    cwd = _suite(tmp_path, "\n\ndef test_flaky():\n    assert not _first('a'), '첫 판'\n\n\n"
                           "def test_ok():\n    pass\n")
    ok, summary, failed, flaky = gate._pytest_lane(cwd, "tests/")
    assert ok is True, summary
    assert failed == []
    assert [i for i, _w in flaky] == ["tests/test_s.py::test_flaky"]
    assert flaky[0][1].startswith("AssertionError: 첫 판"), "처음 판이 진 까닭이 같이 온다(이슈 #1973)"
    assert "1 failed, 1 passed" in summary and "재실행 초록(flaky 1건)" in summary


def test_always_failing_test_stays_red_after_one_rerun(gate, tmp_path):
    cwd = _suite(tmp_path, "\n\ndef test_bad():\n    assert False, '늘 진다'\n")
    ok, summary, failed, flaky = gate._pytest_lane(cwd, "tests/")
    assert ok is False
    assert flaky == []
    assert failed == ["FAILED tests/test_s.py::test_bad - AssertionError: 늘 진다"], \
        "재실행도 지면 원래 진 줄을 그대로 둔다"
    assert "재실행도 빨강" in summary and "1 failed" in summary.split("재실행도 빨강")[1]


def test_red_after_rerun_keeps_the_reason_the_short_line_lost(gate, tmp_path, capsys):
    """이슈 #20621 — 이름이 길면 단문 요약이 사유를 통째로 뺀다. 재실행도 지면 그 사유가 별도 줄로 남고, 진 이름은 전처럼 다 읽힌다."""
    import gatefail
    name = "test_" + "long_" * 16 + "name"
    cwd = _suite(tmp_path, "\n\nimport pytest\n\n\n"
                           "@pytest.mark.parametrize('k', ['a'])\n"
                           f"def {name}(k):\n    assert [1] == [2], '판이 줄을 덮는다 타임아웃(5초)'\n")
    got = gate._pytest_lane(cwd, "tests/")
    nid = f"tests/test_s.py::{name}[a]"
    assert got[0] is False and got[2] == [f"FAILED {nid}"]
    assert [i for i, _w in got[3]] == [nid] and got[3][0][1].startswith("AssertionError: 판이 줄을 덮는다")
    assert "덮는다" not in got[1]
    gate._print_pytest_lane("pytest", *got)
    out = capsys.readouterr().out + "[claude-test] 판정 : RED\n"
    assert f"[claude-test] pytest 처음 사유 · {nid} · AssertionError: 판이 줄을 덮는다" in out
    assert gatefail.parse(out) == ([("pytest", nid)], True)


def test_more_than_rerun_max_failures_are_not_rerun(gate, tmp_path):
    """4건이 지면 조합이 의심스럽다 — 재실행하지 않는다. 넷 다 첫 판에만 지므로 재실행했다면 초록이 됐다."""
    body = "".join(f"\n\ndef test_f{i}():\n    assert not _first('f{i}')\n"
                   for i in range(gate.RERUN_MAX + 1))
    cwd = _suite(tmp_path, body)
    ok, summary, failed, flaky = gate._pytest_lane(cwd, "tests/")
    assert ok is False and flaky == []
    assert len(failed) == gate.RERUN_MAX + 1
    assert "재실행" not in summary


def test_truncated_failure_list_is_not_rerun(gate, tmp_path, monkeypatch):
    """목록이 잘렸으면(`… 외 N건`) 진 것 전부를 모른다 — 일부만 다시 돌려 초록이라 하면 나머지를 덮는다."""
    monkeypatch.setattr(gate, "FAILED_LINES_MAX", 1)
    body = "".join(f"\n\ndef test_f{i}():\n    assert not _first('t{i}')\n" for i in range(2))
    cwd = _suite(tmp_path, body)
    ok, summary, failed, flaky = gate._pytest_lane(cwd, "tests/")
    assert ok is False and flaky == []
    assert failed[-1] == "… 외 1건"
    assert "재실행" not in summary


def test_rerun_passed_count_must_match_the_nodeids(gate, monkeypatch):
    """재실행이 rc=0 이어도 통과 수가 이름 수와 다르면 초록이 아니다 — 덜 돌았거나 다른 것이 돈 판이다."""
    outs = iter([_cp(1, "FAILED tests/t.py::a - boom\n1 failed, 9 passed in 1.0s\n"),
                 _cp(0, "2 passed in 0.1s\n")])
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: next(outs))
    ok, summary, failed, flaky = gate._pytest_lane(gate.WD, "tests/")
    assert ok is False and flaky == []
    assert failed == ["FAILED tests/t.py::a - boom"]
    assert "재실행도 빨강(2 passed in 0.1s)" in summary


def test_interrupted_lane_with_a_first_collection_error_stays_red(gate, tmp_path):
    """리뷰 Critical 의 재현 — 테스트 하나뿐인 모듈이 첫 수집에서만 ImportError 를 내면 pytest 는 rc=2(Interrupted:
    1 error during collection)로 멈추고 다른 모듈의 진짜 실패는 돌지도 않는다. 그 모듈만 다시 돌리면 `1 passed` 가
    이름 수(1)와 맞아 초록이 됐다. rc=1 이 아니면 다시 돌리지 않아야 하고, 파일 단위 이름도 다시 돌리지 않는다."""
    cwd = _suite(tmp_path, "\n\nif _first('import'):\n    raise ImportError('첫 수집에만')\n\n\n"
                           "def test_a1():\n    pass\n", name="test_a.py")
    with open(os.path.join(cwd, "tests", "test_b.py"), "w", encoding="utf-8") as f:
        f.write("def test_b1():\n    assert False, '진짜 실패'\n")
    ok, summary, failed, flaky = gate._pytest_lane(cwd, "tests/")
    assert ok is False and flaky == []
    assert summary.startswith("rc=2 · ") and "재실행" not in summary
    assert [l.split(" - ")[0] for l in failed] == ["ERROR tests/test_a.py"]
    # 첫 수집이 표식을 남겼다 — 그 모듈만 다시 돌렸다면 `1 passed` 로 맞았을 판이다(옛 구현이 초록으로 읽은 꼴)
    assert os.path.exists(os.path.join(cwd, "seen-import"))
    assert gate._rerun_targets(failed) is None


@pytest.mark.parametrize("rc", [2, 3, 4])
def test_non_failure_exit_codes_never_rerun(gate, monkeypatch, rc):
    calls = []

    def spy(argv, *a, **k):
        calls.append(argv)
        return _cp(rc, "FAILED tests/t.py::a - boom\n1 failed in 1.0s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    ok, summary, _failed, flaky = gate._pytest_lane(gate.WD, "tests/")
    assert ok is False and flaky == [] and len(calls) == 1
    assert summary.startswith(f"rc={rc} · ") and "재실행" not in summary


def test_rerun_timeout_is_its_own_shorter_budget_and_stays_red(gate, monkeypatch):
    seen = []

    def spy(argv, *a, **k):
        seen.append(k.get("timeout"))
        if len(seen) == 1:
            return _cp(1, "FAILED tests/t.py::a - boom\n1 failed, 9 passed in 1.0s\n")
        raise subprocess.TimeoutExpired(argv, k.get("timeout"))
    monkeypatch.setattr(gate.subprocess, "run", spy)
    ok, summary, failed, flaky = gate._pytest_lane(gate.WD, "tests/")
    assert seen == [gate.PYTEST_TIMEOUT_SEC, gate.RERUN_TIMEOUT_SEC]
    assert gate.RERUN_TIMEOUT_SEC < gate.PYTEST_TIMEOUT_SEC
    assert ok is False and flaky == [] and failed == ["FAILED tests/t.py::a - boom"]
    assert f"재실행도 빨강(재실행 타임아웃({gate.RERUN_TIMEOUT_SEC}초))" in summary


def test_file_level_names_are_not_rerun(gate):
    assert gate._rerun_targets(["ERROR tests/test_a.py - ImportError: x"]) is None
    assert gate._rerun_targets(["FAILED tests/t.py::a - x", "ERROR tests/b.py"]) is None


def test_rerun_uses_the_same_cwd_and_env_without_xdist(gate, monkeypatch):
    calls = []
    outs = iter([_cp(1, "FAILED tests/t.py::a - boom\n1 failed, 9 passed in 1.0s\n"),
                 _cp(0, "1 passed in 0.1s\n")])

    def spy(argv, *a, **k):
        calls.append((argv, k.get("cwd"), k.get("env")))
        return next(outs)
    monkeypatch.setattr(gate.subprocess, "run", spy)
    env = {"X": "1", "PLAYWRIGHT_MODULE": "/pw"}      # 값이 있으면 PC 자리로 안 채운다(이슈 #20785) — PC 에서 돌아도 같은 env 다
    ok, summary, failed, flaky = gate._pytest_lane(gate.WD, "tests/", "-n", "auto", env=env)
    assert ok and flaky == [("tests/t.py::a", "boom")] and failed == [], "실패 절이 없으면 단문 요약 이유로 물러난다"
    (_a1, c1, e1), (a2, c2, e2) = calls
    # 게이트 표지(fullslots 면제)와 끊긴 판의 시험 기록 플러그인 자리(이슈 #20218) — 둘 다 처음 판과 재실행이 같다. 재실행은 표지 하나를 더 든다
    assert c1 == c2 == gate.WD and e1 == {**env, "WATCHDOG_GATE_RUN": "1", "PYTHONPATH": gate._timeline_dir()}
    assert e2 == {**e1, "WATCHDOG_GATE_RERUN": "1"}
    assert a2[3:4] == ["tests/t.py::a"] and "-n" not in a2 and "tests/" not in a2
    assert "-rfE" in a2 and "--color=no" in a2


def test_no_rerun_on_timeout(gate, monkeypatch):
    n = []

    def boom(*a, **k):
        n.append(1)
        raise subprocess.TimeoutExpired(["pytest"], 1)
    monkeypatch.setattr(gate.subprocess, "run", boom)
    ok, summary, failed, flaky = gate._pytest_lane(gate.WD, "tests/")
    assert ok is False and "타임아웃" in summary and len(n) == 1


def test_duplicate_nodeids_are_rerun_once(gate):
    assert gate._rerun_targets(["FAILED t.py::a - x", "ERROR t.py::a - teardown"]) == ["t.py::a"]
    assert gate._rerun_targets(["FAILED t.py::a"]) == ["t.py::a"]


# ── 하위 시험(`subTest`·`subtests`)의 실패(이슈 #20121 판 3) ─────────────────
# pytest 는 하위 시험의 실패를 `SUBFAILED(i=1) <nodeid>`·`SUBFAILED[말] (i=1) <nodeid>` 로 찍는다. unittest `subTest` 만
# 졌으면 `FAILED` 줄은 아예 없다.

_SUBS = {
    "unittest": "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_s(self):\n"
                "        with self.subTest('m - x', i=1):\n            self.fail('sub')\n"
                "        with self.subTest(i=2):\n            self.fail('sub')\n",
    "fixture": "def test_s(subtests):\n    with subtests.test('m - x', i=1):\n        assert False\n"
               "    with subtests.test():\n        assert False\n"}


@pytest.mark.parametrize("kind", list(_SUBS))
def test_a_failed_subtest_is_named_and_blocks_the_flaky_rerun(gate, tmp_path, kind, capsys):
    """이름이 빠지면 흔들린 시험 하나만 다시 돌아 통과하고 레인이 초록이 된다 — 하위 시험의 진짜 실패를 덮는다. 진 줄을 읽는
    쪽(`gatefail.parse`)은 이 줄을 시험 이름 하나로 못 읽으니 「다 읽었다」고 하지 않는다."""
    import gatefail
    cwd = _suite(tmp_path, "\n\ndef test_flaky():\n    assert not _first('s')\n")
    with open(os.path.join(cwd, "tests", "test_sub.py"), "w", encoding="utf-8") as f:
        f.write(_SUBS[kind])
    ok, summary, failed, flaky = gate._pytest_lane(cwd, "tests/")
    assert ok is False and "재실행" not in summary          # `flaky` 는 진 까닭뿐이다(이슈 #20723)
    subs = [l for l in failed if l.startswith("SUBFAILED")]
    assert len(subs) == 2 and all("tests/test_sub.py::" in l for l in subs), failed
    assert len(failed) == (3 if kind == "unittest" else 4)
    gate._print_pytest_lane("pytest", ok, summary, failed, flaky)
    print("[claude-test] 판정 : RED")
    out = capsys.readouterr().out
    assert all(f"[claude-test] pytest 진 테스트 · {l}" in out for l in subs)
    names, whole = gatefail.parse(out)
    assert whole is False and ("pytest", "tests/test_s.py::test_flaky") in names


@pytest.mark.parametrize("kind", list(_SUBS))
def test_rerun_counts_a_failed_subtest_as_failed(gate, tree, capfd, kind):
    (tree / "tests" / "test_sub.py").write_text(_SUBS[kind], encoding="utf-8")
    arg = "pytest=tests/test_sub.py::" + ("T::test_s" if kind == "unittest" else "test_s")
    assert _again(gate, capfd, arg) == (0, _lines((arg, "짐")))


# ── 시간 초과는 재실행 상한에 세지 않는다(이슈 #20102) ─────────────────────
# 큐 2353 — 진 넷 중 하나가 부하로 시간을 넘긴 브라우저 시험이라 넷째가 돼 아무것도 재실행하지 않고 큐가 섰다.

def _bad(n, p="tests/t.py::b"):
    return [f"FAILED {p}{i} - AssertionError: x" for i in range(n)]


def _slow(n, p="tests/t.py::s"):
    return [f"FAILED {p}{i} - TimeoutError: Timeout 30000ms exceeded." for i in range(n)]


def test_timeout_does_not_count_toward_rerun_max(gate):
    failed = _bad(gate.RERUN_MAX) + _slow(1)
    assert gate._rerun_targets(failed) == [gate._nodeid(l) for l in failed], "시간 초과까지 전부 다시 돈다"


def test_rerun_max_plus_one_hard_failures_still_not_rerun(gate):
    assert gate._rerun_targets(_bad(gate.RERUN_MAX + 1)) is None


def test_three_hard_and_two_timeouts_rerun_all_five(gate):
    failed = _bad(3) + _slow(2)
    assert gate._rerun_targets(failed) == [gate._nodeid(l) for l in failed]


def test_four_hard_and_one_timeout_not_rerun(gate):
    assert gate._rerun_targets(_bad(4) + _slow(1)) is None


def test_truncated_list_of_timeouts_still_not_rerun(gate):
    assert gate._rerun_targets(_slow(2) + ["… 외 5건"]) is None


def test_file_level_timeout_name_still_not_rerun(gate):
    assert gate._rerun_targets(["ERROR tests/t.py - TimeoutError: x"]) is None


@pytest.mark.parametrize("reason", ["TimeoutError", "TimeoutErr...", "Timeout...",
                                    "Error: Locator.click: Timeout 30000ms exceeded.",
                                    "subprocess.TimeoutExpired: x"])
def test_timeout_reason_forms(gate, reason):
    """`-rfE` 단문 요약은 이유를 80칸에 맞춰 자른다(`TimeoutErr...`) — 잘린 꼴도 시간 초과로 읽는다."""
    failed = _bad(gate.RERUN_MAX) + [f"FAILED tests/t.py::slow - {reason}"]
    assert gate._rerun_targets(failed) == [gate._nodeid(l) for l in failed]


def test_lowercase_timeout_in_a_plain_assertion_is_not_load(gate):
    """소문자 `timeout` 은 단언 문구일 뿐이다 — 부하로 읽어 상한을 비켜 가면 진짜 결함이 운으로 넘어간다."""
    failed = _bad(gate.RERUN_MAX) + ["FAILED tests/t.py::c - AssertionError: timeout must be 5"]
    assert gate._rerun_targets(failed) is None


def test_timeout_reason_from_the_failure_section(gate):
    """단문 요약이 이유를 통째로 뺀 줄도 실패 절의 첫 `E` 묶음으로 시간 초과를 안다."""
    failed = _bad(gate.RERUN_MAX) + ["FAILED tests/t.py::test_slow"]
    text = ("_____ test_slow _____\n\n"
            "E   playwright._impl._errors.TimeoutError: Locator.click: Timeout 30000ms exceeded.\n"
            "E   Call log:\n\n"
            "t.py:9: TimeoutError\n"
            "=== short test summary info ===\n" + "\n".join(failed) + "\n")
    assert gate._rerun_targets(failed) is None, "사유 없는 단문 요약만으로는 시간 초과를 모른다"
    assert gate._rerun_targets(failed, text) == [gate._nodeid(l) for l in failed]


def test_timeout_reason_from_the_short_summary(gate):
    failed = _bad(gate.RERUN_MAX) + ["FAILED tests/t.py::test_slow - TimeoutErr..."]
    text = "=== short test summary info ===\n" + "\n".join(failed) + "\n"
    assert gate._rerun_targets(failed, text) == [gate._nodeid(l) for l in failed]


def test_lane_reruns_four_failures_with_a_timeout_and_turns_green(gate, monkeypatch):
    """큐 2353 의 꼴 — 넷이 지고 하나가 시간 초과면 넷 다 한 번 더 돌고, 통과하면 초록에 flaky 넷이다."""
    failed = _bad(gate.RERUN_MAX) + ["FAILED tests/t.py::slow - TimeoutError: Timeout 30000ms exceeded."]
    calls = []
    outs = iter([_cp(1, "\n".join(failed) + "\n4 failed, 96 passed in 9.0s\n"),
                 _cp(0, "4 passed in 1.0s\n")])

    def spy(argv, *a, **k):
        calls.append((argv, k.get("timeout")))
        return next(outs)
    monkeypatch.setattr(gate.subprocess, "run", spy)
    ok, summary, got_failed, flaky = gate._pytest_lane(gate.WD, "tests/")
    assert ok is True and got_failed == []
    assert "재실행 초록(flaky 4건)" in summary
    assert [i for i, _w in flaky] == [gate._nodeid(l) for l in failed]
    assert flaky[-1][1].startswith("TimeoutError")
    assert len(calls) == 2 and calls[1][1] == gate.RERUN_TIMEOUT_SEC, "재실행은 한 번, 시한은 그대로"


def test_flaky_lines_carry_no_gate_mark(gate, monkeypatch, capsys):
    """flaky 줄은 레인 줄 아래 딸린 줄이다 — 마크는 부분 글자로 읽히므로 어떤 마크도 품으면 안 된다. 관제소 레인을
    빨강으로 두면 그 줄이 `pytest : 실행됨` 을 대신 채우는지 바로 보인다."""
    import config
    monkeypatch.setattr(gate, "run_pytest", lambda: (False, "rc=1", ["FAILED a::b - x"], []))
    monkeypatch.setattr(gate, "run_plugin_personal",
                        lambda: (True, "140 passed · 재실행 초록(flaky 1건)", [],
                                 [("tests/test_pytest.py::test_판정", "")]))
    monkeypatch.setattr(gate, "run_diff_report", lambda: (True, "302 passed", [], []))
    assert gate.main() == 1
    out = capsys.readouterr().out
    flaky = [l for l in out.splitlines() if " flaky · " in l]
    assert flaky == ["[claude-test] plugin-personal flaky · tests/test_pytest.py::test_판정"]
    marks = set(config.MERGE_REPOS["claude"]["gate_marks"]) | set(gate_marks_declared(gate))
    for line in flaky:
        for mark in marks:
            assert mark not in line, (mark, line)
    assert "pytest : 실행됨" not in out


def gate_marks_declared(gate):
    p = os.path.join(gate.ROOT, ".watchdog", "repo.toml")
    return _declared_claude_marks(gate) if os.path.isfile(p) else []


# ── 발행 게이트 레인 `pubgate`(이슈 #1953) ─────────────────────────────
# 발행(`bin/publish`)에만 있던 pubgate 검사를 머지 게이트에도 둔다 — #1723 의 고객사 이름 픽스처가 머지는 초록으로
# 지나가고 머지 뒤 팀 콘솔 반영만 6일간 빨갛게 졌다. 아래 레인 자체 테스트는 가짜 트리에 진짜 `run_pubgate` 를 돌린다.

_FAKE_CUSTOMER = "Zqxvortex"        # 가짜 고객사 이름 — 실제 목록과 무관한 지어낸 낱말


def _pubgate_tree(tmp_path, with_name):
    root = tmp_path / "wd"
    (root / "tests").mkdir(parents=True)
    body = f'SITE = "{_FAKE_CUSTOMER}"\n' if with_name else 'SITE = "site-a"\n'
    (root / "tests" / "test_fixture.py").write_text(body, encoding="utf-8")
    (root / "specs").mkdir()                       # 발행 제외 자리 — 여기 든 이름은 세지 않는다
    (root / "specs" / "note.md").write_text(_FAKE_CUSTOMER + "\n", encoding="utf-8")
    names = tmp_path / "names.txt"
    names.write_text(_FAKE_CUSTOMER + "\n", encoding="utf-8")
    return str(root), str(names)


def test_pubgate_lane_is_red_on_a_customer_name_and_never_prints_it(gate, tmp_path):
    root, names = _pubgate_tree(tmp_path, with_name=True)
    state, summary, hits = gate.run_pubgate(root, names)
    assert state == "실패" and "고객사 1" in summary
    assert hits == ["customer · tests/test_fixture.py:1"], "제외 자리(specs/)는 세지 않고 적중은 파일:줄로만"
    assert all(_FAKE_CUSTOMER not in h for h in hits)


def test_pubgate_lane_is_green_without_the_name(gate, tmp_path):
    root, names = _pubgate_tree(tmp_path, with_name=False)
    state, summary, hits = gate.run_pubgate(root, names)
    assert (state, hits) == ("실행됨", [])
    assert re.fullmatch(r"비밀 0 · 리터럴 0 · 고객사 0 in [0-9.]+s", summary), "단계 파서가 `in N s` 로 끝을 센다"


def test_pubgate_lane_without_the_name_list_is_skipped_not_green(gate, tmp_path):
    root, _names = _pubgate_tree(tmp_path, with_name=True)
    state, summary, hits = gate.run_pubgate(root, str(tmp_path / "없는-목록.txt"))
    assert state == "건너뜀" and "고객사 건너뜀(목록 없음)" in summary and hits == []


@pytest.mark.parametrize("body", ["", "# 고객사 이름\n\n  # 비워 둠\n"], ids=["빈 파일", "주석뿐"])
def test_pubgate_lane_with_an_empty_name_list_is_skipped_not_green(gate, tmp_path, body):
    """목록 파일이 있되 이름이 0개면 대조를 하나도 안 했다 — 「고객사 0」 실행됨(큐 마크 → 거짓 초록)이 아니라
    건너뜀이다(#1961). 트리에 이름이 든 파일이 있어도 적중 0 이라 상태만이 그물이다."""
    root, names = _pubgate_tree(tmp_path, with_name=True)
    with open(names, "w", encoding="utf-8") as f:
        f.write(body)
    state, summary, hits = gate.run_pubgate(root, names)
    assert state == "건너뜀" and hits == []
    assert "고객사 건너뜀(목록 비어 있음)" in summary and "고객사 0" not in summary


def test_pubgate_lane_folds_an_exception_into_red(gate, monkeypatch, tmp_path):
    def boom(*a, **k):
        raise RuntimeError("깨짐")
    monkeypatch.setattr(gate.pubgate, "local_groups", boom)
    state, summary, _hits = gate.run_pubgate(str(tmp_path), "x")
    assert state == "실패" and "RuntimeError" in summary


def _main_with_pubgate(gate, monkeypatch, result):
    for lane in ("run_pytest", "run_diff_report"):
        monkeypatch.setattr(gate, lane, lambda: (True, "1 passed", [], []))
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda cwd=None: None)
    if isinstance(result, Exception):
        def boom(root=None, names_file=None):
            raise result
        monkeypatch.setattr(gate, "run_pubgate", boom)
    else:
        monkeypatch.setattr(gate, "run_pubgate", lambda root=None, names_file=None: result)
    return gate.main()


def test_pubgate_hit_turns_the_verdict_red_and_drops_the_mark(gate, monkeypatch, capsys):
    rc = _main_with_pubgate(gate, monkeypatch,
                            ("실패", "비밀 0 · 리터럴 0 · 고객사 1", ["customer · tests/x.py:3"]))
    out = capsys.readouterr().out
    assert rc == 1 and "판정 : RED" in out
    assert "pubgate : 실행됨" not in out
    assert "pubgate 적중 · customer · tests/x.py:3" in out


def test_pubgate_thread_exception_turns_the_verdict_red(gate, monkeypatch, capsys):
    rc = _main_with_pubgate(gate, monkeypatch, RuntimeError("스레드 안 예외"))
    out = capsys.readouterr().out
    assert rc == 1 and "pubgate : 실패" in out and "pubgate : 실행됨" not in out


def test_pubgate_skip_keeps_the_verdict_line_but_drops_the_queue_mark(gate, monkeypatch, capsys):
    """목록 없는 머신 — 판정 줄은 그대로(세션 노트북 실행이 늘 빨갛지 않게)지만 큐 마크가 빠져 머지는 빨강이다.
    선언(`.watchdog/repo.toml`)은 원본 저장소에만 있다 — 발행 트리(`bin/publish` 의 pytest)에는 없어 그 대조만 건너뛴다
    (`gate_marks_declared`, #1961 — 조건 없이 열면 발행이 FileNotFoundError 로 빨강이었다)."""
    rc = _main_with_pubgate(gate, monkeypatch, ("건너뜀", "비밀 0 · 리터럴 0 · 고객사 건너뜀(목록 없음)", []))
    out = capsys.readouterr().out
    assert rc == 0 and "pubgate : 건너뜀" in out
    assert "pubgate : 실행됨" not in out
    marks = gate_marks_declared(gate)
    if marks:
        assert "pubgate : 실행됨" in marks, "큐가 이 마크를 요구해야 건너뜀이 빨강이 된다"


def test_pubgate_lines_feed_the_merge_progress_parser(gate, monkeypatch, capsys):
    """머지 진행 화면은 레인 줄을 `(\\S+) : 실행됨|실패|건너뜀` 로 읽는다 — 레인 이름에 빈칸이 들면 단계와
    실패 띠가 이 레인을 못 본다(리뷰 Important). 실패 띠는 진 판에서 pubgate 줄을 집어야 한다."""
    import gate_stages
    _main_with_pubgate(gate, monkeypatch, ("실패", "비밀 0 · 리터럴 0 · 고객사 1 in 30.00s", ["customer · a:1"]))
    out = capsys.readouterr().out
    assert gate_stages.first_fail_line("claude", out).startswith("[claude-test] pubgate : 실패")
    _main_with_pubgate(gate, monkeypatch, ("건너뜀", "고객사 건너뜀(목록 없음) in 1.00s", []))
    out = capsys.readouterr().out
    assert gate_stages.first_fail_line("claude", out).startswith("[claude-test] pubgate : 건너뜀")
    st = gate_stages.parse_text("claude", out).stages
    assert st["pubgate"]["lane"] and st["pubgate"]["result"] == "fail", "건너뜀은 큐 마크가 빠진 레인 — 실패로 친다"
    _main_with_pubgate(gate, monkeypatch, ("실행됨", "고객사 0 in 1.00s", []))
    st = gate_stages.parse_text("claude", capsys.readouterr().out).stages
    assert st["pubgate"]["lane"] and st["pubgate"]["result"] == "done"


# ── `--only pubgate`(이슈 #2285) ─────────────────────────────────────
# 발행 게이트만 빨리 재는 자리다. 생략 갈래의 점검은 이것을 품은 `--only precheck` 다(이슈 #20121).

def _only_pubgate_guard(gate, monkeypatch):
    """다른 레인·경고가 불리면 실패한다 — `--only pubgate` 는 그 레인 하나뿐이다."""
    for lane in ("run_pytest", "run_plugin_project", "run_plugin_personal", "run_plugin_hooks", "run_diff_report"):
        monkeypatch.setattr(gate, lane, lambda *a, _n=lane, **k: pytest.fail(f"--only pubgate 가 {_n} 를 돌렸다"))
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda *a, **k: pytest.fail("--only pubgate 가 경고를 쟀다"))


def test_only_pubgate_runs_just_that_lane(gate, monkeypatch, capsys):
    _only_pubgate_guard(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_pubgate", lambda root=None, names_file=None:
                        ("실행됨", "비밀 0 · 리터럴 0 · 고객사 0 in 1.00s", []))
    rc = gate.main(["--only", "pubgate"])
    out = capsys.readouterr().out
    assert rc == 0
    assert out.splitlines() == ["[claude-test] pubgate : 실행됨 · 비밀 0 · 리터럴 0 · 고객사 0 in 1.00s",
                                "[claude-test] 판정 : 초록"]


def test_only_pubgate_on_a_customer_name_is_red_with_file_and_line(gate, monkeypatch, capsys, tmp_path):
    """가짜 트리에 진짜 `run_pubgate` — 적중 자리(파일:줄)가 찍혀야 머지 큐 실패 사유에 실린다. 이름은 안 찍는다."""
    _only_pubgate_guard(gate, monkeypatch)
    root, names = _pubgate_tree(tmp_path, with_name=True)
    real = gate.run_pubgate
    monkeypatch.setattr(gate, "run_pubgate", lambda root_=None, names_file=None: real(root, names))
    rc = gate.main(["--only", "pubgate"])
    out = capsys.readouterr().out
    assert rc == 1 and "[claude-test] 판정 : RED" in out and "pubgate : 실행됨" not in out
    assert "[claude-test] pubgate 적중 · customer · tests/test_fixture.py:1" in out
    assert _FAKE_CUSTOMER not in out


@pytest.mark.parametrize("result", [("건너뜀", "고객사 건너뜀(목록 없음) in 1.00s", []), RuntimeError("깨짐")],
                         ids=["건너뜀", "예외"])
def test_only_pubgate_skip_or_exception_is_red(gate, monkeypatch, capsys, result):
    """목록이 없어 대조를 못 했으면 초록이 아니다."""
    _only_pubgate_guard(gate, monkeypatch)
    if isinstance(result, Exception):
        def boom(root=None, names_file=None):
            raise result
        monkeypatch.setattr(gate, "run_pubgate", boom)
    else:
        monkeypatch.setattr(gate, "run_pubgate", lambda root=None, names_file=None: result)
    rc = gate.main(["--only", "pubgate"])
    out = capsys.readouterr().out
    assert rc == 1 and "[claude-test] 판정 : RED" in out and "판정 : 초록" not in out


@pytest.mark.parametrize("argv", [["--only"], ["--only", "pytest"], ["--x"], ["--only", "pubgate", "x"]])
def test_unknown_arguments_print_usage_and_exit_2(gate, monkeypatch, capsys, argv):
    _only_pubgate_guard(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_pubgate", lambda *a, **k: pytest.fail("모르는 인자로 레인을 돌렸다"))
    assert gate.main(argv) == 2
    cap = capsys.readouterr()
    assert "사용법" in cap.err and cap.out == ""


# ── flaky 줄의 처음 사유(이슈 #1973) ─────────────────────────────────
# 재실행이 초록이면 처음 판 출력은 버려진다 — #1971 은 게이트 로그 세 건이 nodeid 만 남겨 원인을 따로 재현해 잡았다.
# pytest 단문 요약(`-rfE`)은 이유를 80칸에 맞춰 잘라 긴 nodeid 면 통째로 빼므로, 아래는 진짜 자식 pytest 로 잰다.

_LONG = "test_cut_is_a_plus_not_a_red_box_in_a_real_browser_with_a_name_long_enough"


def test_first_reason_survives_a_long_nodeid_that_the_short_summary_drops(gate, tmp_path):
    cwd = _suite(tmp_path, f"\n\ndef {_LONG}():\n    h = 43.999969482421875 if _first('h') else 44.0\n"
                           "    assert h >= 44\n", name="test_search_1720_path_ui.py")
    ok, summary, failed, flaky = gate._pytest_lane(cwd, "tests/")
    assert ok is True, summary
    assert flaky == [(f"tests/test_search_1720_path_ui.py::{_LONG}", "assert 43.999969482421875 >= 44")]


def _first_run(tmp_path, body):
    """첫 판 출력과 진 줄 — `_pytest_lane` 이 받는 그대로."""
    cwd = _suite(tmp_path, body)
    p = subprocess.run([sys.executable, "-m", "pytest", "tests/", "-q", "-rfE", "--color=no"],
                       cwd=cwd, capture_output=True, text=True, timeout=120)
    text = p.stdout + p.stderr
    return text


def test_first_reasons_reads_a_failure_told_without_a_traceback(gate, tmp_path):
    """`pytest.fail(…, pytrace=False)` 의 절에는 `E` 줄이 없다(이슈 #20723)."""
    text = _first_run(tmp_path, (
        "\nimport pytest\n\n\n"
        f"def {_LONG}():\n    print('noise Error: printed')\n"
        "    pytest.fail('[cut]\\nTraceback (most recent call last):\\n  File x\\nAssertionError: 17.2\\n── log', pytrace=False)\n\n\n"
        f"def {_LONG}_w():\n    print('noise Error: printed')\n    pytest.fail('just words', pytrace=False)\n"))
    got = gate.first_reasons(text, gate.failed_lines(text))
    assert got == {f"tests/test_s.py::{_LONG}": "AssertionError: 17.2", f"tests/test_s.py::{_LONG}_w": "just words"}


def test_too_many_failures_still_tell_their_reasons(gate, tmp_path, monkeypatch, capsys):
    """많이 져서 다시 돌지 않은 판도 까닭을 남긴다(이슈 #20723) — 그 출력은 여기서 버려져 다시 볼 자리가 없다."""
    n = gate.RERUN_MAX + 1
    cwd = _suite(tmp_path, "\nimport pytest\n\n\n"
                 f"@pytest.mark.parametrize('i', range({n}))\ndef {_LONG}(i):\n    assert i == -1\n")
    ok, _summary, failed, why = gate._pytest_lane(cwd, "tests/")
    assert not ok and len(failed) == n
    assert why == [(f"tests/test_s.py::{_LONG}[{i}]", f"assert {i} == -1") for i in range(n)]
    gate._print_pytest_lane("pytest", ok, _summary, failed, why)
    assert f"[claude-test] pytest 처음 사유 · tests/test_s.py::{_LONG}[0] · assert 0 == -1" in capsys.readouterr().out


def test_first_reasons_reads_class_param_and_teardown_sections(gate, tmp_path):
    body = (
        "\nimport pytest\n\n\nclass TestBox:\n"
        f"    def {_LONG}(self):\n        assert 1 == 2, 'height'\n\n\n"
        "@pytest.mark.parametrize('dark', [True, False])\n"
        f"def {_LONG}_p(dark):\n    raise TimeoutError(f'locator {{dark}} 5000ms exceeded')\n\n\n"
        "@pytest.fixture\ndef boom():\n    yield\n    raise RuntimeError('teardown broke')\n\n\n"
        "def test_td(boom):\n    pass\n")
    text = _first_run(tmp_path, body)
    failed = gate.failed_lines(text)
    got = gate.first_reasons(text, failed)
    f = "tests/test_s.py::"
    assert got[f"{f}TestBox::{_LONG}"] == "AssertionError: height / assert 1 == 2"
    assert got[f"{f}{_LONG}_p[True]"] == "TimeoutError: locator True 5000ms exceeded"
    assert got[f"{f}{_LONG}_p[False]"] == "TimeoutError: locator False 5000ms exceeded"
    assert got[f"{f}test_td"] == "RuntimeError: teardown broke"


def test_first_reasons_survives_tracebacks_with_several_frames(gate, tmp_path):
    """pytest 는 프레임 사이에 `_ _ _ _` 줄을 넣는다 — 절 머리로 읽으면 이유가 빈다(이슈 #20605). 연쇄 예외는 첫 묶음만 쓴다."""
    body = (
        "\nimport pytest\n\n\nclass S:\n    def __init__(self):\n        self.start()\n\n"
        "    def start(self):\n        raise RuntimeError('no thread')\n\n\n"
        "@pytest.fixture\ndef server():\n    return S()\n\n\n"
        f"def {_LONG}_setup(server):\n    pass\n\n\n"
        f"def {_LONG}_body():\n    S()\n\n\n"
        f"def {_LONG}_chain():\n    try:\n        S()\n    except RuntimeError:\n        raise ValueError('second')\n")
    text = _first_run(tmp_path, body)
    assert "\n_ _ _ _" in text and "During handling of" in text, "프레임 구분 줄과 연쇄 예외가 든 출력이어야 재는 뜻이 있다"
    failed = gate.failed_lines(text)
    assert sorted(l.split(" ", 1)[0] for l in failed) == ["ERROR", "FAILED", "FAILED"]
    f = f"tests/test_s.py::{_LONG}"
    assert gate.first_reasons(text, failed) == {
        f"{f}_{k}": "RuntimeError: no thread" for k in ("setup", "body", "chain")}


def test_first_reason_is_one_line_capped_and_carries_no_gate_mark(gate, tmp_path):
    """단언 메시지가 게이트 마크 글자를 품어도 flaky 줄이 그 마크를 채우면 안 된다 — 이 저장소의 시험이 바로 그
    글자를 단언한다. 사유는 한 줄이고 상한에서 자른다."""
    import config
    marks = set(config.MERGE_REPOS["claude"]["gate_marks"]) | set(gate_marks_declared(gate)) | {"판정 : 초록"}
    body = ("\n\ndef test_m():\n    out = '[claude-test] plugin-personal : 실행됨'\n"
            "    assert 'pytest : 실행됨' in out, '판정 : 초록 ' + 'x' * 400\n")
    text = _first_run(tmp_path, body)
    why = gate.first_reasons(text, gate.failed_lines(text))["tests/test_s.py::test_m"]
    assert "\n" not in why and len(why) == gate.REASON_MAX and why.endswith("…")
    assert why.startswith("AssertionError: 판정: 초록 xxx")
    for mark in marks:
        assert mark not in why, mark


def test_same_head_in_two_files_falls_back_to_the_short_summary(gate):
    """머리줄이 같은 두 절은 어느 것이 어느 파일인지 모른다 — 엉뚱한 사유를 붙이느니 단문 요약 이유를 쓴다."""
    text = ("_____ test_x _____\n\nE   AssertionError: a\n\nt.py:1: AssertionError\n"
            "_____ test_x _____\n\nE   AssertionError: b\n\nu.py:1: AssertionError\n")
    failed = ["FAILED tests/a.py::test_x - Asser...", "FAILED tests/b.py::test_x"]
    assert gate.first_reasons(text, failed) == {"tests/a.py::test_x": "Asser...", "tests/b.py::test_x": ""}


def test_flaky_line_round_trips_through_the_merge_worker(gate, capsys):
    """claude-test 가 찍은 꼴을 머지 워커가 그대로 읽는다 — 사유는 떼고 테스트 이름만 센다."""
    import merge_worker
    gate._print_pytest_lane("pytest", True, "1 failed, 9 passed · 재실행 초록(flaky 2건)", [],
                            [("tests/t.py::a[x - y]", "assert 43.99 >= 44 · 이상"), ("tests/t.py::b", "")])
    out = capsys.readouterr().out
    assert "[claude-test] pytest flaky · tests/t.py::a[x - y] · 처음 사유: assert 43.99 >= 44 · 이상" in out
    assert "[claude-test] pytest flaky · tests/t.py::b\n" in out, "사유가 없으면 꼬리도 없다"
    assert merge_worker.flaky_lines(out) == [("pytest", "tests/t.py::a[x - y]"), ("pytest", "tests/t.py::b")]


# ── 시한에 끊긴 판이 돌던 시험(이슈 #20218) ─────────────────────────────
# 큐 2536·2549 는 `pytest 타임아웃(900초)` 한 줄만 남겼다. 어느 시험이 늦었거나 멈췄는지가 로그에 없어 큐는 「진 시험 이름을
# 다 못 읽었다」로 서고 수리 세션은 재현부터 해야 했다. 아래는 그 이름이 레인 줄에 실리는 것을 고정한다.

def _rows(path, *rows):
    import json
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return str(path)


def test_timeline_note_names_unfinished_and_slowest_tests(gate, tmp_path):
    path = _rows(tmp_path / "t.jsonl",
                 ["start", "a.py::fast", 0.0, 100.0], ["part", "a.py::fast", 0.1, 100.1], ["end", "a.py::fast", 0.0, 100.1],
                 ["start", "a.py::slow", 0.0, 101.0], ["part", "a.py::slow", 40.0, 141.0], ["end", "a.py::slow", 0.5, 141.5],
                 ["start", "b.py::stuck", 0.0, 102.0], ["part", "b.py::stuck", 0.2, 102.2],
                 ["start", "c.py::late", 0.0, 150.0])
    note = gate.timeline_note(path, now=200.0)
    assert note == (" · 돌던 시험 2개: b.py::stuck(98초째), c.py::late(50초째)"
                    " · 오래 걸린 시험: a.py::slow(40초), a.py::fast(0.1초) · 끝난 시험 2개")


def test_timeline_note_caps_running_and_says_when_nothing_started(gate, tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "TIMELINE_RUNNING_MAX", 2)
    path = _rows(tmp_path / "t.jsonl", *[["start", f"t.py::t{i}", 0.0, 10.0 + i] for i in range(5)])
    note = gate.timeline_note(path, now=20.0)
    assert note.startswith(" · 돌던 시험 5개: t.py::t0(10초째), t.py::t1(9.0초째) 외 3개 · ")
    assert "오래 걸린 시험" not in note and note.endswith("끝난 시험 0개")
    assert gate.timeline_note(str(tmp_path / "none.jsonl")) == " · 시작한 시험이 없다(수집 중에 끊겼다)"


_HANG = ("import time\n"
         "def test_quick():\n    pass\n"
         "def test_slow():\n    time.sleep(1.5)\n"
         "def test_hangs():\n    time.sleep(60)\n")


@pytest.mark.parametrize("par", [(), ("-n", "2")], ids=["plain", "xdist"])
def test_cut_pytest_names_the_test_it_was_running(gate, tmp_path, par):
    """진짜 자식 pytest 를 시한으로 끊는다 — 멈춘 시험이 「돌던 시험」으로, 끝난 시험이 「오래 걸린 시험」으로 레인 요약에 실린다.
    xdist 판은 워커가 아니라 컨트롤러가 적는다(워커 시험의 시작·끝이 컨트롤러 훅으로 온다)."""
    if par:
        pytest.importorskip("xdist")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_h.py").write_text(_HANG, encoding="utf-8")
    for sec in (15, 45):                        # 느린 PC 는 멈출 시험까지 가기 전에 끊긴다 — 거기까지 간 판을 본다
        ok, summary, failed, flaky = gate._pytest_lane(str(tmp_path), "tests/", *par, env=dict(os.environ), timeout=sec)
        assert ok is False and failed == [] and flaky == []
        if "돌던 시험 1개: tests/test_h.py::test_hangs(" in summary:
            break
    assert summary.startswith(f"pytest 타임아웃({sec}초) · 돌던 시험 1개: tests/test_h.py::test_hangs(")
    assert "오래 걸린 시험: tests/test_h.py::test_slow(" in summary and summary.endswith("끝난 시험 2개")
    import gatefail
    log = f"[claude-test] pytest : 실패 · {summary}\n[claude-test] 판정 : RED\n"
    assert gatefail.timed_out(log) == [("pytest", summary.partition(" · ")[2])], "머지 워커가 읽는 꼴이다"


@pytest.mark.parametrize("par", [(), ("-n", "2")], ids=["plain", "xdist"])
def test_cut_pytest_says_where_the_hung_test_stood(gate, tmp_path, monkeypatch, capsys, par):
    """멈춘 시험은 다른 스레드가 선 자리까지 로그에 남고, 끝난 시험의 것은 안 남는다(이슈 #20676)."""
    if par:
        pytest.importorskip("xdist")
    monkeypatch.setattr(gate, "STACK_AFTER_SEC", 1)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_h.py").write_text(_HANG, encoding="utf-8")
    for sec in (15, 45):
        gate._pytest_lane(str(tmp_path), "tests/", *par, env=dict(os.environ), timeout=sec)
        out = capsys.readouterr().out
        if "test_hangs" in out:
            break
    assert "[claude-test] 멈춘 자리 · tests/test_h.py::test_hangs 가 1초째에 선 자리" in out
    assert "in test_hangs" in out and "in test_slow" not in out
    import gatefail
    assert gatefail.timed_out(out) == []


def test_timeline_plugin_leaves_a_finished_run_alone(gate, tmp_path):
    """다 돈 판은 요약이 그대로다 — 기록은 끊긴 판에서만 읽는다."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_ok.py").write_text("def test_ok():\n    pass\n", encoding="utf-8")
    ok, summary, _f, _fl = gate._pytest_lane(str(tmp_path), "tests/", env=dict(os.environ), timeout=60)
    assert ok and summary.startswith("1 passed in ") and "돌던 시험" not in summary


# ── 레인 요약 줄 고르기(이슈 #20353) ───────────────────────────────
# 요약은 stdout·stderr 를 이은 글의 끝줄이었다. 시험이 stderr 에 서버 로그를 찍으면(atexit·스레드) 그 줄이 끝줄이 되어
# 게이트 로그에 pytest 결과도 rc=3 의 원인도 안 남았다(머지 큐 2728: `rc=3 · … POST /c/alice/upload -> raw`).

_NOISE = "2026-12-12T00:03:24 POST /c/alice/upload -> raw\n"
_INTERNAL_OUT = (
    "INTERNALERROR> Traceback (most recent call last):\n"
    'INTERNALERROR>   File "/x/_pytest/main.py", line 318, in wrap_session\n'
    "INTERNALERROR>     session.exitstatus = doit(config, session) or 0\n"
    "INTERNALERROR> sqlite3.OperationalError: database or disk is full\n"
    "\nno tests ran in 0.00s\n")


def _cp2(rc, out="", err=""):
    return subprocess.CompletedProcess(["x"], rc, stdout=out, stderr=err)


def test_lane_summary_picks_the_pytest_result_line_over_stderr_noise(gate):
    out = "FAILED tests/t.py::a - boom\n6 failed, 1 passed in 0.12s\n"
    assert gate.lane_summary(out, _NOISE) == "6 failed, 1 passed in 0.12s"


def test_lane_summary_keeps_the_long_duration_form(gate):
    out = "..........\n120 passed, 3 skipped, 2 warnings in 75.21s (0:01:15)\n"
    assert gate.lane_summary(out, _NOISE) == "120 passed, 3 skipped, 2 warnings in 75.21s (0:01:15)"


def test_lane_summary_names_the_internal_error_cause_not_its_traceback_head(gate):
    """INTERNALERROR 의 첫 줄은 `Traceback …` 이라 원인이 없다 — 마지막 INTERNALERROR 줄이 예외 글이다."""
    got = gate.lane_summary(_INTERNAL_OUT, _NOISE)
    assert got == "no tests ran in 0.00s · INTERNALERROR> sqlite3.OperationalError: database or disk is full"


def test_lane_summary_names_the_usage_error_of_rc4(gate):
    got = gate.lane_summary("\nno tests ran in 0.00s\n",
                            "ERROR: file or directory not found: tests/nope.py\n\n" + _NOISE)
    assert got == "no tests ran in 0.00s · ERROR: file or directory not found: tests/nope.py"


def test_lane_summary_names_the_conftest_import_error(gate):
    err = ("ImportError while loading conftest '/x/tests/conftest.py'.\n"
           "tests/conftest.py:1: in <module>\n    import nope\n"
           "E   ModuleNotFoundError: No module named 'nope'\n" + _NOISE)
    assert gate.lane_summary("", err) == "E ModuleNotFoundError: No module named 'nope'"


def test_lane_summary_falls_back_to_stdout_tail_then_any_tail(gate):
    assert gate.lane_summary("1 failed, 2 passed\n", _NOISE) == "1 failed, 2 passed"
    assert gate.lane_summary("", _NOISE) == _NOISE.strip()
    assert gate.lane_summary("", "") == "(출력 없음)"


def test_lane_summary_ignores_e_lines_of_failure_detail_on_stdout(gate):
    """rc=1 의 실패 본문(`E   assert 0`)은 stdout 에 찍힌다 — 원인 줄로 집지 않는다."""
    out = "E   assert 0\nFAILED tests/t.py::a - assert 0\n1 failed in 0.1s\n"
    assert gate.lane_summary(out, "") == "1 failed in 0.1s"


def test_lane_summary_strips_ansi(gate):
    assert gate.lane_summary("\x1b[31m1 failed\x1b[0m in 0.1s\n", "") == "1 failed in 0.1s"


def test_pytest_lane_rc3_summary_carries_the_cause_not_the_noise(gate, monkeypatch):
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: _cp2(3, _INTERNAL_OUT, _NOISE))
    ok, summary, _failed, flaky = gate._pytest_lane(gate.WD, "tests/")
    assert ok is False and flaky == []
    assert summary == "rc=3 · no tests ran in 0.00s · INTERNALERROR> sqlite3.OperationalError: database or disk is full"


def test_pytest_lane_green_summary_is_the_result_line_despite_noise(gate, monkeypatch):
    monkeypatch.setattr(gate.subprocess, "run", lambda *a, **k: _cp2(0, "12 passed in 1.0s\n", _NOISE))
    assert gate._pytest_lane(gate.WD, "tests/")[:2] == (True, "12 passed in 1.0s")


def test_rerun_last_line_is_the_result_line_despite_noise(gate, monkeypatch):
    calls = []

    def spy(argv, *a, **k):
        calls.append(argv)
        if len(calls) == 1:
            return _cp2(1, "FAILED tests/t.py::a - boom\n1 failed, 9 passed in 1.0s\n", _NOISE)
        return _cp2(1, "FAILED tests/t.py::a - boom\n1 failed in 0.5s\n", _NOISE)
    monkeypatch.setattr(gate.subprocess, "run", spy)
    ok, summary, _failed, _flaky = gate._pytest_lane(gate.WD, "tests/")
    assert ok is False
    assert summary == "rc=1 · 1 failed, 9 passed in 1.0s · 재실행도 빨강(1 failed in 0.5s)"


def test_python_flag(gate, tmp_path):
    """`--python <경로>`(이슈 #20670) — 그 파이썬으로 다시 띄운다. 못 띄우면 말없이 지금 파이썬으로 돌지 않고 거절한다."""
    assert gate.take_python(["--no-stop", "--python", "~/py", "--here"]) == (["--no-stop", "--here"], "~/py")
    assert gate.take_python(["--no-stop"]) == (["--no-stop"], None)
    for bad in (["--python"], ["--python", "--no-stop"]):
        with pytest.raises(ValueError):
            gate.take_python(bad)
    py = tmp_path / "py"
    with pytest.raises(ValueError):
        gate.python_argv(str(py), [])
    py.write_text("#!/bin/sh\n")
    py.chmod(0o755)
    assert gate.python_argv(str(py), ["--no-stop"], me="/x/claude-test") == [str(py), "/x/claude-test", "--python", str(py), "--no-stop"]
    assert gate.python_argv(str(py), [], running=str(py)) is None
