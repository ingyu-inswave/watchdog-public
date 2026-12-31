"""이슈 #20708 — 같은 이슈가 24시간 안에 다시 부르는 전체 시험에 까닭을 묻는 Bash 훅(`lib/fullgate.py`, `worktree-archive-guard.py` 가 부른다).

여기의 명령 글은 `full_run` 이 가를 글일 뿐이고 실행하지 않는다. 관제소는 대역이다 — 진짜 콘솔에 닿지 않는다."""
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import types

import pytest

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(WD, "claude-plugin")
GUARD = os.path.join(PLUGIN, "hooks", "worktree-archive-guard.py")
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import fullgate as fg  # noqa: E402
import wdtree  # noqa: E402


def _load_guard():
    loader = importlib.machinery.SourceFileLoader("archive_guard_20708", GUARD)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("cmd", [
    "bin/pc-run claude-test",
    "python3 bin/claude-test > /tmp/x.log 2>&1; echo rc=$?",
    "~/git/watchdog/bin/pc-run claude-test --pc lg --label 'i1 전체 시험'",
    "cd /w && WATCHDOG_PERSONAL_SRC=/p timeout 3000 python3 bin/claude-test --pc lg; echo rc=$?",
    "until bin/pc list | grep -q 'lg'; do sleep 5; done; setsid bin/pc-run --label i1 --ref $(git rev-parse HEAD) claude-test > $L 2>&1 &",
    "bin/pc-run claude-test --pc lg -- --no-stop",
    "WATCHDOG_FULL_WHY='main 을 합친 뒤 셸을 고쳤다' bin/pc-run claude-test",
    '"$HOME/git/watchdog/bin/pc-run" claude-test',
    "# 다시 돈다 (it's needed)\nbin/claude-test",
    "if true; then\n  nohup python3 bin/claude-test &\nfi",
    "timeout -k 10 50m python3 -u bin/claude-test --skip plugin-personal",
    "python3 bin/claude-test --label 'x --only y'",
    "env X=1 bin/pc-run claude-test",
    "nice -n 10 bin/claude-test",
    "if bin/claude-test; then echo ok; fi",
    "if ! bin/claude-test; then echo ng; fi",
    "while ! true; do :; done; until bin/claude-test; do :; done",
    "bash -c 'cd /w && bin/pc-run claude-test --pc lg'",
    "sh -c 'cd /w && bin/pc-run claude-test --pc lg'",
    'bash -c "cd /w && bin/pc-run claude-test --pc lg"',
    "systemd-run --user --unit x bash -c 'bin/pc-run claude-test > /tmp/l 2>&1'",
    'systemd-run --user --collect -- bash -lc "python3 bin/pc-run claude-test --ref $H --label \\"i1 full\\""',
    # 변수는 pc-run 몫의 인자와 방향 바꾸기에만 있다 — 시험 도구에 넘기는 인자는 다 읽힌다
    'bin/pc-run claude-test --pc lg --ref $(git rev-parse HEAD) --label "$LBL" -- --no-stop > $L 2>&1; echo rc=$?',
    "WATCHDOG_PERSONAL_SRC=$HOME/p python3 bin/claude-test > $CLAUDE_JOB_DIR/tmp/full.txt 2>&1",
    "(date +%s; bin/pc-run claude-test --pc lg --label base; echo rc=$?; date +%s) > $L 2>&1",
    # 12-28~30 에 묻지 않고 지나간 두 꼴 — `{ …; }` 묶음과 셸 없이 바로 부른 systemd-run
    "mkdir -p ~/c; date +%T; { time bin/pc-run --pc lg --label i1-full --ref $(git rev-parse HEAD) claude-test ; } > ~/c/lg.log 2>&1; echo rc=$?",
    "cd /w; { bin/claude-test; }",
    'cd /w; L=~/c; systemd-run --user --unit=i1-full --setenv=PATH="$PATH" --setenv=S=$S -p WorkingDirectory=$PWD '
    "-p StandardOutput=file:$L/full.log -p StandardError=append:$L/full.log bin/pc-run claude-test\nbash ~/c/open.sh | tail -1",
    "systemd-run --user --scope -p CPUQuota=25% -- python3 bin/claude-test",
])
def test_full_run_commands(cmd):
    assert fg.full_run(cmd)


@pytest.mark.parametrize("cmd", [
    "python3 bin/claude-test --only precheck",
    "bin/pc-run claude-test --pc lg -- --rerun pytest=tests/test_a.py::test_b",
    "python3 bin/claude-test --help | head -40",
    "grep -n 'PRECHECK' bin/claude-test | head",
    "ps -eo args | grep 'claude-test' | head",
    "bin/pc-run live --out /tmp/o -- --harness tests/live/a.mjs",
    "cat > /tmp/n.md <<'EOF'\nbin/pc-run claude-test\nEOF",
    "git log --oneline -- bin/claude-test",
    "python3 -m pytest tests/test_claude_test_gate.py -q",
    "",
    "grep -E 'pytest|claude-test|rc=' /tmp/x.log",
    'echo "다음: bin/claude-test; 그다음 보고"',
    "bin/pc-run claude-test --pc lg \\\n  -- --rerun pytest=tests/test_a.py",
    "python3 bin/claude-test 2>&1 --only precheck",
    "tail -5 /tmp/claude-test.log; ls bin/pc-run",
    "bin/pc-run live --out /tmp/o --label 'claude-test 캡처' -- --harness tests/live/a.mjs",
    "# 예: x; bin/claude-test\ngit status",
    "bash -c 'bin/claude-test --only precheck'",
    'bash -c "grep -n claude-test bin/pc-run"',
    "echo 'bin/pc-run claude-test'",
    "env | grep claude-test",
    "echo \"bash -c 'bin/claude-test'\"",
    "bash -c 'true' bin/claude-test",
    # 시험 도구 인자를 변수·명령 치환으로 지었다 — `--rerun` 인지 알 수 없어 막지 않는다(2026-12-24 밤 실제 세션에서 막힌 두 꼴)
    'A=(); while read -r n; do A+=(--rerun "pytest=$n"); done < f; for i in 1 2 3; do timeout 110 ~/w/bin/pc-run claude-test '
    '--pc lg --ref $(git rev-parse HEAD) --label "#1 다시" -- "${A[@]}" > $L 2>&1; rc=$?; break; done',
    'bin/pc-run claude-test --ref $(git rev-parse HEAD) --label "i1 rerun" -- $(for t in "tests/test_a.py::test_b" '
    '"tests/test_c.py::test_d[x-y]"; do echo "--rerun pytest=$t"; done) > $T/rerun.log 2>&1; cat $T/rerun.log',
    'python3 bin/claude-test "$@"',
    "bin/pc-run claude-test --pc lg -- $ARGS",
    "bin/pc-run claude-test -- `cat args.txt`",
    # 묶음과 systemd-run 을 읽어도 부분 실행과 인자 자리의 이름은 전체 시험이 아니다
    "{ time bin/claude-test --only precheck ; } 2>&1 | tail -3",
    "systemd-run --user --unit=i1 -p WorkingDirectory=$PWD bin/pc-run claude-test -- --rerun pytest=tests/test_a.py::test_b",
    "systemd-run --user --unit=i1 grep -c rc= /tmp/claude-test.log",
    "echo ${A} bin/claude-test; ls {a,b}/claude-test; find . -name claude-test -exec ls {} +",
    "awk '{ print $1 }' bin/claude-test",
    "systemctl --user status i1-full; journalctl --user -u systemd-run bin/claude-test",
])
def test_not_full_run_commands(cmd):
    assert not fg.full_run(cmd)


def test_why_of_reads_quoted_and_bare_values():
    assert fg.why_of("WATCHDOG_FULL_WHY='main 을 합친 뒤 셸을 고쳤다' bin/pc-run claude-test") == "main 을 합친 뒤 셸을 고쳤다"
    assert fg.why_of('WATCHDOG_FULL_WHY="a b" bin/pc-run claude-test') == "a b"
    assert fg.why_of("WATCHDOG_FULL_WHY=셸수정 bin/pc-run claude-test") == "셸수정"
    assert fg.why_of("bin/pc-run claude-test") == ""


SID = "0f0e0d0c-1111-4222-8333-944455556666"
RUNS = [{"id": 2, "pc": "lg", "rc": 0, "ended": "2026-12-24T09:00:00", "mins": 20},
        {"id": 3, "pc": "lg", "rc": 1, "ended": "2026-12-24T10:31:00", "mins": 32}]
ASK = {"verdict": "ask", "issue": 7, "runs": RUNS, "noted": False}
NO_TREE = {"WATCHDOG_TREE": ""}


def _data(cmd="bin/pc-run claude-test", **more):
    return {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "/w/tree", "session_id": SID, **more}


def _answer(value):
    return lambda root, why, sid8: value


def test_decide_does_not_ask_for_other_commands():
    def ask(root, why, sid8):
        raise AssertionError("물으면 안 된다")

    assert fg.decide(_data("git status"), NO_TREE, ask) is None
    assert fg.decide({**_data(), "tool_name": "Read"}, NO_TREE, ask) is None
    assert fg.decide({"tool_name": "Bash", "tool_input": None}, NO_TREE, ask) is None


@pytest.mark.parametrize("answer", [
    {"verdict": "pass", "issue": 7, "runs": RUNS}, {}, None, [], "ask",
    {"verdict": "ask", "issue": 7, "runs": []},
    {"verdict": "ask", "issue": None, "runs": RUNS},
    {"verdict": "ask", "issue": 7, "runs": [{}]},
    {"verdict": "off", "issue": 7, "runs": RUNS},
])
def test_decide_passes_on_pass_and_on_broken_answers(answer):
    assert fg.decide(_data(), NO_TREE, _answer(answer)) is None


def test_decide_passes_when_asking_fails():
    def ask(root, why, sid8):
        raise OSError("관제소에 못 닿음")

    assert fg.decide(_data(), NO_TREE, ask) is None


def test_decide_denies_on_ask_with_the_three_ways_out():
    out = fg.decide(_data(), NO_TREE, _answer(ASK))["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse" and out["permissionDecision"] == "deny"
    text = out["permissionDecisionReason"]
    assert text.startswith("Blocked: issue #7 already finished a full test run in the last 24 hours (12-24 10:31, 32 min, rc=1).")
    for part in ("--rerun", "--only precheck", "WATCHDOG_FULL_WHY='<one sentence saying why, at least 10 characters>'"):
        assert part in text


def test_decide_sends_a_run_the_gate_will_repeat_to_the_queue():
    out = fg.decide(_data(), NO_TREE, _answer({**ASK, "runs": [], "gate": "바꾼 파일 merge_worker.py"}))["hookSpecificOutput"]
    text = out["permissionDecisionReason"]
    assert out["permissionDecision"] == "deny" and text.startswith("Blocked: the merge gate runs this same full suite")
    for part in ("바꾼 파일 merge_worker.py", "bin/merge-request", "--only precheck", "WATCHDOG_FULL_WHY='"):
        assert part in text


def test_decide_says_main_runs_the_suite_after_the_merge():
    """설정 `gate.full_when` 이 `after` 면 게이트는 짧은 점검만 돈다 — 같은 시험은 머지 뒤 main 에서 돌고 초록일 때까지 배포가 선다(#20816)."""
    answer = {**ASK, "runs": [], "gate": "바꾼 파일 merge_worker.py", "after": True}
    text = fg.decide(_data(), NO_TREE, _answer(answer))["hookSpecificOutput"]["permissionDecisionReason"]
    assert text.startswith("Blocked: this same full suite runs on main right after this branch is merged")
    for part in ("바꾼 파일 merge_worker.py", "deploy waits for its result", "blamed on another merge", "bin/merge-request", "--only precheck", "WATCHDOG_FULL_WHY='"):
        assert part in text
    assert "merge gate runs this same" not in text


def test_decide_names_the_console_bin(tmp_path):
    tree = _fake_tree(tmp_path, "")
    out = fg.decide(_data(), {"WATCHDOG_TREE": tree}, _answer(ASK))["hookSpecificOutput"]
    assert f"{os.path.realpath(tree)}/bin/pc-run claude-test -- --rerun" in out["permissionDecisionReason"]


def test_decide_tells_without_blocking():
    out = fg.decide(_data(), NO_TREE, _answer({**ASK, "verdict": "tell"}))["hookSpecificOutput"]
    assert "permissionDecision" not in out
    assert out["additionalContext"].startswith("Note (not blocked): issue #7 ")


def test_decide_sends_cwd_why_and_session():
    got = []

    def ask(root, why, sid8):
        got.append((root, why, sid8))

    fg.decide(_data("WATCHDOG_FULL_WHY='까닭 글' bin/pc-run claude-test"), NO_TREE, ask)
    assert got == [("/w/tree", "까닭 글", SID[:8])]


def test_subagent_call_uses_the_parent_session():
    got = []

    def ask(root, why, sid8):
        got.append(sid8)
        return ASK

    out = fg.decide(_data(agent_id="a1b2c3"), NO_TREE, ask)
    assert got == [SID[:8]] and out == fg.decide(_data(), NO_TREE, ask)


# ── 진짜 `ask`(`run`) — 관제소 config 는 대역 ─────────────────────────────────

def _fake_tree(tmp_path, config_src):
    tree = tmp_path / "tree"
    (tree / "bin").mkdir(parents=True)
    (tree / "config.py").write_text(config_src, encoding="utf-8")
    exe = tree / "bin" / "watchdog"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    return str(tree)


def test_run_posts_root_why_and_session_to_the_console(tmp_path, monkeypatch):
    seen = {}

    def cli_request(name, path, **kw):
        seen.update(name=name, path=path, **kw)
        return io.BytesIO(json.dumps(ASK).encode("utf-8"))

    fake = types.SimpleNamespace(cli_token=lambda: ("tok", "https://console.test"), cli_request=cli_request)
    monkeypatch.setitem(sys.modules, "config", fake)
    monkeypatch.setattr(wdtree, "tree", lambda env=None: str(tmp_path))
    monkeypatch.setattr(sys, "path", list(sys.path))
    out = fg.run(_data("WATCHDOG_FULL_WHY='왜' bin/pc-run claude-test"), {})
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert seen == {"name": "fullgate", "path": "/api/pcs/full-ask", "data": {"root": "/w/tree", "why": "왜"},
                    "headers": {"X-Watchdog-Session": SID[:8]}, "timeout": 8,
                    "resolved": ("tok", "https://console.test")}


@pytest.mark.parametrize("fake", [
    types.SimpleNamespace(cli_token=lambda: ("", "https://console.test")),      # 토큰 없음
    types.SimpleNamespace(),                                                   # 깨진 config
    types.SimpleNamespace(cli_token=lambda: sys.exit("상태 뿌리가 틀렸다")),
])
def test_run_passes_when_the_console_is_unusable(tmp_path, monkeypatch, fake):
    monkeypatch.setitem(sys.modules, "config", fake)
    monkeypatch.setattr(wdtree, "tree", lambda env=None: str(tmp_path))
    monkeypatch.setattr(sys, "path", list(sys.path))
    assert fg.run(_data(), {}) is None


def test_run_without_a_console_is_silent():
    assert fg.run(_data(), NO_TREE) is None
    assert fg.run("깨진 입력", NO_TREE) is None


# ── 훅 스크립트에 건 자리 ──────────────────────────────────────────────────

def _feed(monkeypatch, data):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(data)))


def test_archive_guard_main_calls_fullgate_first_and_survives_its_failure(monkeypatch, capsys):
    guard = _load_guard()
    scanned = []
    monkeypatch.setattr(guard, "scan", lambda cmd, cwd: scanned.append(cmd) or [])
    note = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": "막음"}}
    for out in (note, {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "Note"}}):
        monkeypatch.setattr(fg, "run", lambda data, env=None: out)
        _feed(monkeypatch, _data())
        guard.main()
        assert json.loads(capsys.readouterr().out) == out and scanned == []

    def boom(data, env=None):
        raise RuntimeError("깨짐")

    monkeypatch.setattr(fg, "run", boom)
    _feed(monkeypatch, _data())
    guard.main()
    assert capsys.readouterr().out == "" and scanned == ["bin/pc-run claude-test"]


def test_archive_guard_does_not_call_fullgate_for_a_worktree_removal(monkeypatch, capsys):
    """관제소가 답하지 않으면 막이의 시한(8초)과 지우기 검사의 시간(10초)이 훅 시한(15초)을 넘어, 훅이 죽고 검사 없이
    지워진다. 지우기가 든 명령은 막이를 아예 부르지 않는다."""
    guard = _load_guard()
    scanned, called = [], []
    monkeypatch.setattr(guard, "scan", lambda cmd, cwd: scanned.append(cmd) or [])
    monkeypatch.setattr(fg, "run", lambda data, env=None: called.append(data))
    cmd = "bin/claude-test; git worktree remove /x --force"
    _feed(monkeypatch, _data(cmd))
    guard.main()
    assert called == [] and scanned == [cmd] and capsys.readouterr().out == ""


def test_hook_script_denies_end_to_end_with_a_fake_console(tmp_path):
    tree = _fake_tree(tmp_path, (
        "import io\n"
        "def cli_token():\n    return ('tok', 'https://console.test')\n"
        f"def cli_request(name, path, **kw):\n    return io.BytesIO({json.dumps(ASK).encode()!r})\n"))
    env = {**os.environ, "WATCHDOG_TREE": tree}
    p = subprocess.run([sys.executable, GUARD], input=json.dumps(_data()), env=env, capture_output=True,
                       text=True, timeout=60, cwd=str(tmp_path))
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
