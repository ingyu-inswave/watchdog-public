"""`bin/claude-test` — 관제소 작업 레포 머지 게이트 래퍼(이슈 #170, 독립 리뷰 I4 · 레인은 이슈 #2294 판 A 작업 4).

여기서 재는 건 하나다: **안 돈 레인이 초록으로 안 읽히나.** 종료코드만 보는
래퍼면 이 파일의 절반이 통과한다 — `bin/esq-test` 가 gradle 에서 겪은 것과
같은 함정이라(`test SKIPPED` + `BUILD SUCCESSFUL`) 같은 모양으로 막는다.
"""
import importlib.machinery
import importlib.util
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
WD = os.path.dirname(HERE)
GATE = os.path.join(WD, "bin", "claude-test")


@pytest.fixture
def gate():
    loader = importlib.machinery.SourceFileLoader("claude_test_gate", GATE)
    spec = importlib.util.spec_from_loader("claude_test_gate", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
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
    assert names == ["pubgate", "짧은점검", "pytest", "plugin-" + "-".join(gate.PROJECT_PLUGINS), "plugin-personal",
                     "plugin-hooks", "diff-report", "판정"]
    assert gate_stages.gate_plan("claude") == tuple(names[1:7])
    assert gate_stages.DEFAULT_LANES["claude"] == ("pubgate",)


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

_REAL_LANE_TESTS = {"test_precheck_lane_runs_the_listed_files_like_the_console_lane",     # #20121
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
    monkeypatch.setattr(g, "run_plugin_project", lambda: (True, "512 passed", [], []))
    monkeypatch.setattr(g, "run_plugin_personal", lambda: (True, "140 passed", [], []))
    monkeypatch.setattr(g, "run_plugin_hooks", lambda: (True, "3/3 파일 rc=0", [], []))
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
# 작업 체크아웃 밖에서만 건너뛴다.

# 아직 레인이 없는 선언 마크 — 레인을 새로 선언에 올릴 때만 잠시 채운다(레인이 생기면 아래 시험이 빨갛게 비우라고 한다).
PENDING_LANE_MARKS = set()


def _work_repo_decl(gate):
    from helpers import in_work_checkout
    p = os.path.join(gate.WD, ".watchdog", "repo.toml")
    if not os.path.isfile(p):
        if in_work_checkout():
            pytest.fail(f"작업 레포 선언이 없다: {p}", pytrace=False)
        pytest.skip("작업 레포 선언이 없는 사본(발행본)")
    with open(p, encoding="utf-8") as f:
        return f.read()


def test_work_repo_declaration_validates(gate):
    """큐가 base 커밋본에서 읽는 그 검증(`repos.validate_manifest`)을 오류 없이 지난다 — 전환 날 큐가 잠기지 않는다."""
    import repos
    m, err = repos.validate_manifest(_work_repo_decl(gate), base="main")
    assert err == "" and m is not None, err
    assert m["gate"]["cmd"] == ["bin/claude-test"] and m["gate"]["cwd"] == ""
    assert m["gate"]["skip_check"]["cmd"] == ["bin/claude-test", "--only", "precheck"]
    # 부하로 시한을 넘긴 생략 점검은 워커가 끊어야 보류다 — 안쪽 시한이 먼저 터지면 빨강으로 읽혀 큐가 선다
    assert m["gate"]["skip_check"]["timeout"] < gate.PRECHECK_ONLY_TIMEOUT_SEC
    # 발행은 머지마다가 아니라 3시간마다다(이슈 #20121) — 전체 시험을 또 도는 일이라 머지마다 돌면 이 컴퓨터가 밀린다
    import repo_jobs
    assert [t.key for t in repo_jobs.tasks_of(m) if t.trigger == "merge"] == []
    pub = repo_jobs.find(m, "schedule", "public-publish")
    assert pub.run == ["bin/publish", "--push", "--if-changed"] and pub.lock is False     # 머지 줄 락을 쥐지 않는다
    assert {d for d, _ in pub.when} == {"*"}
    mins = sorted(int(at[:2]) * 60 + int(at[3:]) for _, at in pub.when)
    assert {(b - a) % 1440 for a, b in zip(mins, mins[1:] + mins[:1])} == {180}
    assert "remote" not in m["gate"]


def test_work_repo_green_output_carries_every_declared_mark(gate, monkeypatch, capsys):
    """선언의 [gate] 마크가 claude-test 초록 출력에 다 있어야 한다 — 갈리면 전환 뒤 게이트가 영영 빨갛다.
    레인은 다 대역이다(진짜 스위트를 시험 안에서 돌리지 않는다). 생략 점검 마크도 그 명령(`--only precheck`)의 출력과 잰다."""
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
    assert gate.main(decl["gate"]["skip_check"]["cmd"][1:]) == 0
    out = capsys.readouterr().out
    for mark in decl["gate"]["skip_check"]["marks"]:
        assert mark in out, f"생략 점검 마크가 그 명령의 출력에 없다: {mark}"


# ── 짧은 점검(이슈 #20121) ───────────────────────────────────────────
# 전체 시험 앞에 선 문이다. 지면 나머지 레인을 돌지 않는다 — 빨강의 대부분이 시험 몇 개가 잡는 것인데 그때마다 전체
# 시험 8~9분을 다 돌았다.

_FULL_LANES = ("run_pytest", "run_plugin_project", "run_plugin_personal", "run_plugin_hooks", "run_diff_report")


def _no_full_lanes(gate, monkeypatch):
    for lane in _FULL_LANES:
        monkeypatch.setattr(gate, lane, lambda _n=lane: pytest.fail(f"짧은 점검 뒤에 {_n} 를 돌렸다"))
    monkeypatch.setattr(gate, "wrong_tree_warning", lambda cwd=None: None)


def test_red_precheck_stops_before_the_full_lanes(gate, monkeypatch, capsys):
    _no_full_lanes(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_precheck",
                        lambda *a: (False, "rc=1 · 1 failed", ["FAILED tests/test_keys.py::t - x"], []))
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "[claude-test] 짧은점검 진 테스트 · FAILED tests/test_keys.py::t - x" in out
    assert "짧은점검 : 실행됨" not in out and "pubgate : 실행됨" in out, "발행 게이트 결과도 같이 낸다 — 한 번에 고치게"
    assert "[claude-test] 멈춤 · " in out and out.splitlines()[-1] == "[claude-test] 판정 : RED"


def test_red_pubgate_stops_before_the_full_lanes(gate, monkeypatch, capsys):
    _no_full_lanes(gate, monkeypatch)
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
    assert names == ["pubgate", "짧은점검", "판정"] and "멈춤" not in out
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
    assert [a for a in seen["argv"] if a.startswith("tests/")] == list(gate.PRECHECK)
    assert seen["cwd"] == gate.WD and seen["timeout"] == gate.PRECHECK_TIMEOUT_SEC < gate.PYTEST_TIMEOUT_SEC
    core = gate._core_env(gate._lane1("core").env)
    assert {k: seen["env"].get(k) for k in ("WATCHDOG_TEST_PLUGINS", "WATCHDOG_TEST_PLUGIN_PATH", "WATCHDOG_PERSONAL_SRC")} \
        == {k: core.get(k) for k in ("WATCHDOG_TEST_PLUGINS", "WATCHDOG_TEST_PLUGIN_PATH", "WATCHDOG_PERSONAL_SRC")}
    assert seen["env"]["WATCHDOG_GATE_RUN"] == "1"


def test_precheck_timeout_is_short_in_the_gate_and_long_alone(gate, monkeypatch):
    seen = []
    _all_lanes_green(gate, monkeypatch)
    monkeypatch.setattr(gate, "run_precheck", lambda t: (seen.append(t), (True, "307 passed", [], []))[1])
    assert gate.main() == 0 and gate.main(["--only", "precheck"]) == 0
    assert seen == [gate.PRECHECK_TIMEOUT_SEC, gate.PRECHECK_ONLY_TIMEOUT_SEC]


def test_precheck_list_names_real_files_with_a_reason(gate):
    """지우거나 옮긴 시험이 목록에 남으면 큐가 통째로 서고(rc=4), 이유 없는 줄은 왜 드는지 아무도 모른다."""
    assert gate.PRECHECK
    for path, why in gate.PRECHECK.items():
        assert os.path.isfile(os.path.join(gate.WD, path)), f"짧은 점검 목록의 파일이 없다: {path}"
        assert len(why) >= 10, f"이유가 없다: {path}"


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
    assert names == ["pubgate", "짧은점검", "pytest", "plugin-edgesquare", "plugin-hooks", "diff-report", "판정"]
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
    """xdist 가 있으면 `-n auto`, 없으면 직렬로 돌고 요약이 그렇다고 말한다 — 없는 기계에서 게이트가
    서면 안 되고, 직렬로 돈 것이 조용하면 '왜 느리냐' 를 다시 재야 한다."""
    seen = {}

    def spy(argv, *a, **k):
        seen["argv"] = argv
        return _cp(0, "1 passed in 1.0s\n")
    monkeypatch.setattr(gate.subprocess, "run", spy)
    monkeypatch.setattr(gate.importlib.util, "find_spec",
                        lambda name: object() if has_xdist and name == "xdist" else None)
    ok, summary, _f, _flaky = gate.run_pytest()
    assert ok
    assert ("-n" in seen["argv"] and "auto" in seen["argv"]) is has_xdist
    assert ("직렬(xdist 없음)" in summary) is (not has_xdist)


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
    assert names[:3] == ["pubgate", "짧은점검", "pytest"]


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
    env = {"X": "1"}
    ok, summary, failed, flaky = gate._pytest_lane(gate.WD, "tests/", "-n", "auto", env=env)
    assert ok and flaky == [("tests/t.py::a", "boom")] and failed == [], "실패 절이 없으면 단문 요약 이유로 물러난다"
    (_a1, c1, e1), (a2, c2, e2) = calls
    assert c1 == c2 == gate.WD and e1 == e2 == {**env, "WATCHDOG_GATE_RUN": "1"}  # 게이트 표지(fullslots 면제)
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
