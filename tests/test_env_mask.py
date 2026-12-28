"""환경변수 출력을 가리는 플러그인 훅 `env-mask`(이슈 #20765 설계 5절). 훅을 진짜 프로세스로 불러 입력·출력 JSON 을 본다."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time

import pytest

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(WD, "claude-plugin")
HOOKS = os.path.join(PLUGIN, "hooks")
sys.path.insert(0, os.path.join(PLUGIN, "lib"))
import secretshape  # noqa: E402

SID = "0f0e0d0c-1111-4222-8333-944455556666"
# 견본 비밀값은 조각을 이어 짓는다
NAME = "FAKE_DB_" + "PASSWORD"
VALUE = "demo-" + "value-" + "1234"
PC_VALUE = "pc-real-" + "value-" + "5678"
LINE = NAME + "=" + VALUE


def _env(tmp_path, *, tree="", **extra):
    """훅이 받을 환경 — 이 세션의 비밀 이름 변수는 빼고, HOME 은 빈 임시 자리, 관제소는 기본 「없음」."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("WATCHDOG_") and not secretshape.is_secret_name(k)}
    env.update(HOME=str(home), WATCHDOG_TREE=tree, **extra)
    return env


def _payload(tmp_path, ev, command, *, response=None, mode="bypassPermissions", **extra):
    data = {"hook_event_name": ev, "session_id": SID, "cwd": "/w", "tool_name": "Bash",
            "transcript_path": str(tmp_path / "proj" / (SID + ".jsonl")), "permission_mode": mode,
            "tool_input": {"command": command, "description": "견본", "timeout": 5000}}
    if response is not None:
        data["tool_response"] = response
    data.update(extra)
    return data


def _hook(tmp_path, data, env=None, errors=None):
    """셸 문을 거쳐 훅을 돌린다 → `hookSpecificOutput` 또는 None. `errors` 를 주면 stderr 를 담는다."""
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    p = subprocess.run(["bash", os.path.join(HOOKS, "env-mask.sh")], input=text, env=env or _env(tmp_path),
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    if errors is not None:
        errors.append(p.stderr)
    return json.loads(p.stdout)["hookSpecificOutput"] if p.stdout else None


def _resp(stdout, stderr="", **extra):
    return dict({"stdout": stdout, "stderr": stderr, "interrupted": False, "isImage": False}, **extra)


def _masked(tmp_path, command, response, env=None):
    out = _hook(tmp_path, _payload(tmp_path, "PostToolUse", command, response=response), env)
    if out is None:
        return None
    assert out["hookEventName"] == "PostToolUse"
    return out["updatedToolOutput"]


# ── 셸 문 ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("command,python_runs", [("ls -l && git status", False), ("env | grep A", True),
                                                 ("export", True), ("typeset -x", True),
                                                 ("podman inspect c", True)])
def test_gate_starts_python_only_for_candidates(tmp_path, command, python_runs):
    fake = tmp_path / "bin"
    fake.mkdir()
    mark = tmp_path / "ran"
    (fake / "python3").write_text("#!/bin/sh\n: > '%s'\n" % mark, encoding="utf-8")
    (fake / "python3").chmod(0o755)
    env = _env(tmp_path)
    env["PATH"] = str(fake) + os.pathsep + env["PATH"]
    data = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}
    assert _hook(tmp_path, data, env) is None
    assert mark.exists() is python_runs


# ── PreToolUse ────────────────────────────────────────────────────────

def test_pre_adds_trap_and_keeps_every_input_field(tmp_path):
    out = _hook(tmp_path, _payload(tmp_path, "PreToolUse", "env | sort"))
    assert set(out) == {"hookEventName", "updatedInput"}
    got = out["updatedInput"]
    assert (got["description"], got["timeout"]) == ("견본", 5000)
    head, rest = got["command"].split("\n", 1)
    assert head.startswith("trap '") and head.endswith(" EXIT") and rest == "env | sort"


@pytest.mark.parametrize("command,kw", [
    ("env", {"mode": "default"}),
    ("env", {"mode": "acceptEdits"}),
    ("trap 'rm -f x' EXIT; env", {}),
    ("exec > out.log; env; false", {}),
    ("ls; exit 3", {}),                              # 환경을 찍지 않는 명령
    ("source .env && make", {}),
    ("git commit -m 'mask `set` output'", {}),
    ("git commit -F - <<'EOF'\nmask `env` output\nEOF", {}),
    ("cat > a.py <<'EOF'\nx = 1\nset\nEOF\npytest -q", {}),
    ("git log --grep='env'", {}),
    ("python3 - <<'PY'\nimport os\nenv\nPY", {}),
    ("grep -n 'export -p' f", {}),
    ("exec 3>&1 1>log; env", {}),                    # exec 명령 어디서든 표준 출력이 파일로 가면 붙이지 않는다
    ("exec 2>&1 >log; env", {}),
    ("exec &>log; env", {}),
    ("exec &>>log; env", {}),
    ("exec >&log; env", {}),
    ("exec >&log 1>&2; env", {}),
    ("exec 2>err >>out; env", {}),
    ("exec 3>log 1>&3; env", {}),
    ("exec 2>'a;b' >log; env", {}),
    ("exec 2>&1 \\\n  >log; env", {}),
    ("exec file2>log; env", {}),
    ("if true; then exec >log; fi; env", {}),
    ("exec > >(tee log); env", {}),
    ("exec 3>log; exec 1>&3; env; false", {}),       # 앞 exec 가 연 fd 를 뒤 exec 가 받는다
    ("exec 3>log\nexec 4>&3\nexec >&4\nenv", {}),
])
def test_pre_leaves_command_alone(tmp_path, command, kw):
    assert _hook(tmp_path, _payload(tmp_path, "PreToolUse", command, **kw)) is None


def test_pre_leaves_background_command_alone(tmp_path):
    data = _payload(tmp_path, "PreToolUse", "env")
    data["tool_input"]["run_in_background"] = True
    assert _hook(tmp_path, data) is None


@pytest.mark.parametrize("command", [
    "env >/dev/null; docker exec c env", "docker exec c env", "exec env",
    "exec 2>err; env", "exec 2>&1; env", "exec 2>>err; env", "exec 3>&1; env", "exec 3>file; env", "exec 1>&2; env",
    "exec {log}>file; env", "exec 2> >(tee err); env", "exec 2>/dev/null; env >log", "exec 2>&1 && env >log",
    "exec 3>log; env; false", "exec 3>log; exec 3>&-; exec 1>&3; env", "exec 3>log; exec 3>&1; exec 1>&3; env",
])
def test_pre_adds_trap_for_exec_that_keeps_stdout(tmp_path, command):
    assert _hook(tmp_path, _payload(tmp_path, "PreToolUse", command)) is not None


def _as_bash_tool(tmp_path, command):
    """Bash 도구처럼 — `eval` 로 돌리고 성공하면 옮긴 폴더를 적는다."""
    cwd_file = tmp_path / "cwd"
    cwd_file.unlink(missing_ok=True)
    p = subprocess.run(["bash", "-c", 'eval "$1" && pwd -P > "$2"', "_", command, str(cwd_file)],
                       capture_output=True, text=True, timeout=30)
    return p, (cwd_file.read_text().strip() if cwd_file.exists() else None)


def _trapped(tmp_path, command):
    return _hook(tmp_path, _payload(tmp_path, "PreToolUse", command))["updatedInput"]["command"]


@pytest.mark.parametrize("command,last", [("env >/dev/null; echo end; exit 3", "[종료 코드 3]"),
                                          ("env >/dev/null; echo end; false", "[종료 코드 1]")])
def test_trapped_failure_ends_zero_with_code_line(tmp_path, command, last):
    p, _ = _as_bash_tool(tmp_path, _trapped(tmp_path, command))
    assert (p.returncode, p.stdout.splitlines()) == (0, ["end", "", last])


def test_exit_code_line_is_not_glued_to_unterminated_output(tmp_path):
    env = _env(tmp_path, **{NAME: VALUE})
    command = _trapped(tmp_path, 'env >/dev/null; printf "%s=%s" ' + '%s "$%s"; exit 3' % (NAME, NAME))
    p = subprocess.run(["bash", "-c", command], env=env, capture_output=True, text=True, timeout=30)
    assert p.stdout == "%s\n[종료 코드 3]\n" % LINE
    got = _masked(tmp_path, command, _resp(p.stdout), env)
    assert got["stdout"] == "%s=[가림: %s]\n[종료 코드 3]\n" % (NAME, NAME)


# 환경을 말로만 든 명령 — 실패 코드가 그대로여야 한다
MENTION_ONLY = [
    ("git commit -m 'mask `set` output'", 128),
    ("git commit -F - <<'EOF'\nmask `env` output\nEOF", 128),
    ("cat > a.py <<'EOF'\nx = 1\nset\nEOF\npython3 -c 'raise SystemExit(5)'", 5),
    ("git log --grep='env'", 128),
    ("python3 - <<'PY'\nimport os\nenv\nPY", 1),
    ("grep -n 'export -p' f", 2),
]


@pytest.mark.parametrize("command,code", MENTION_ONLY)
def test_mention_only_command_keeps_its_failing_code(tmp_path, command, code):
    out = _hook(tmp_path, _payload(tmp_path, "PreToolUse", command))
    final = out["updatedInput"]["command"] if out else command
    p = subprocess.run(["bash", "-c", 'eval "$1" && true', "_", final], cwd=tmp_path, capture_output=True,
                       env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(tmp_path.parent)), timeout=30)
    assert (out, p.returncode) == (None, code)


@pytest.mark.parametrize("command", [c for c, _ in MENTION_ONLY] + [
    "git commit -m 'cat /proc/1/environ'", "git commit -m \"read /proc/1/environ\"", "echo '$(env)'",
    "echo \"\\`env\\`\"", "ls # `env`", "grep -rn /proc/self/environ src",
    "git commit -m \"$(cat <<'EOF'\nbody `env` ) '\nset\nEOF\n)\"",
    "bash -c 'echo \"env\"'", "ssh host 'git log --grep=env'",
])
def test_pre_ignores_text_that_never_runs(tmp_path, command):
    assert not secretshape.runs_env_dump(command)


@pytest.mark.parametrize("command", [
    "env", "env | grep X; pytest -q", "export -p", "set", "set; false", "cat /proc/1/environ",
    "tr '\\0' '\\n' < /proc/1/environ", "for p in 1 2; do cat /proc/$p/environ; done",
    "sudo cat /proc/$(pidof x)/environ", "x=$(cat /proc/1/environ); exit 1", "docker inspect web",
    "bash -c 'env'", "bash -c 'echo $(env)'", "ssh host 'env'", "docker exec web sh -c 'env | sort'",
    "docker exec $(docker ps -q) env", "echo \"$(env)\"", "git commit -m \"x `set`\"",
    "cat <<EOF > f\nx\nEOF\nenv", "echo \"a << b\"\nenv", "echo $((1<<2))\nenv",
])
def test_pre_traps_command_that_really_dumps(tmp_path, command):
    assert secretshape.runs_env_dump(command)
    assert secretshape.is_env_dump(command)


@pytest.mark.parametrize("command", ["printenv %s > out && make", "printenv %s >> out; make",
                                     "printenv %s 1>out; make", "printenv %s &> out; make",
                                     "ssh host 'printenv %s' > out && make"])
def test_post_printenv_to_file_keeps_later_output(tmp_path, command):
    assert _masked(tmp_path, command % NAME, _resp("make: done\n")) is None


@pytest.mark.parametrize("command", ["printenv %s 2>/dev/null", "printenv %s >&2", "printenv %s 2>&1"])
def test_post_printenv_to_screen_is_hidden(tmp_path, command):
    assert _masked(tmp_path, command % NAME, _resp(VALUE + "\n"))["stdout"] == "[가림: %s]\n" % NAME


@pytest.mark.parametrize("event", ["PreToolUse", "PostToolUse"])
def test_very_long_command_is_judged_quickly(tmp_path, event):
    command = "env; echo '%s'" % ("a" * (1024 * 1024))
    data = _payload(tmp_path, event, command, response=_resp(LINE) if event == "PostToolUse" else None)
    began = time.monotonic()
    out = _hook(tmp_path, data)
    assert time.monotonic() - began < 10
    if event == "PreToolUse":
        assert out is None                                   # 긴 명령은 고치지 않는다
    else:
        assert VALUE not in out["updatedToolOutput"]["stdout"]


def test_deeply_nested_substitution_is_judged():
    assert secretshape.runs_env_dump("$(" * 3000 + "\nenv") in (True, False)     # 죽지 않는다


def test_very_long_printenv_command_is_still_hidden():
    command = "echo '%s'; printenv %s" % ("a" * (1024 * 1024), NAME)
    assert secretshape.printenv_secrets(command) == [NAME]


def test_trapped_success_adds_nothing_and_keeps_cd(tmp_path):
    there = tmp_path / "there"
    there.mkdir()
    p, cwd = _as_bash_tool(tmp_path, _trapped(tmp_path, "cd '%s' && env >/dev/null && echo end" % there))
    assert (p.returncode, p.stdout, cwd) == (0, "end\n", os.path.realpath(there))


def test_normal_command_keeps_its_exit_code(tmp_path):
    command = "ls /nonexistent-20765 2>/dev/null; exit 7"
    assert _hook(tmp_path, _payload(tmp_path, "PreToolUse", command)) is None
    assert _as_bash_tool(tmp_path, command)[0].returncode == 7


# ── PostToolUse ───────────────────────────────────────────────────────

def test_post_masks_every_text_and_keeps_shape(tmp_path):
    got = _masked(tmp_path, "env", _resp("A=1\n%s\n" % LINE, "err %s\n" % LINE, more=[{"t": LINE}]))
    mark = "%s=[가림: %s]" % (NAME, NAME)
    assert got == _resp("A=1\n%s\n" % mark, "err %s\n" % mark, more=[{"t": mark}])


def test_post_masks_trapped_command(tmp_path):
    command = _trapped(tmp_path, "env; exit 3")
    got = _masked(tmp_path, command, _resp(LINE + "\n[종료 코드 3]\n"))
    assert VALUE not in got["stdout"] and got["stdout"].endswith("[종료 코드 3]\n")


@pytest.mark.parametrize("command,text", [("env", "A=1\nB=2\n"), ("cat app.conf", LINE)])
def test_post_is_silent_when_nothing_to_change(tmp_path, command, text):
    assert _masked(tmp_path, command, _resp(text)) is None


def test_post_masks_bare_and_multiline_values_of_own_environment(tmp_path):
    multi = "first-" + "part-000\nsecond-" + "part-111"
    env = _env(tmp_path, **{NAME: VALUE, "FAKE_API_" + "TOKEN": multi})
    got = _masked(tmp_path, "env", _resp("again %s\nFAKE_API_TOKEN=%s\nsecond-part-111\n" % (VALUE, multi)), env)
    assert not [s for s in (VALUE, "first-part", "second-part") if s in got["stdout"]]
    assert "FAKE_API_TOKEN=[가림: FAKE_API_TOKEN]" in got["stdout"]


@pytest.mark.parametrize("command", ["printenv " + NAME, "printenv HOME " + NAME, "sudo printenv " + NAME,
                                     "docker exec -it web printenv " + NAME, "ssh host printenv " + NAME,
                                     "ssh host 'cd /x && printenv %s'" % NAME,
                                     "bash -c 'printenv %s'" % NAME, 'echo "$(printenv %s)"' % NAME])
def test_post_hides_whole_stdout_of_printenv_secret(tmp_path, command):
    # 훅 환경에 없는 값(컨테이너·원격의 것)이라 값만 봐서는 알 수 없다
    got = _masked(tmp_path, command, _resp("/x\n" + VALUE + "\n", "warn\n"))
    assert got == _resp("[가림: %s]\n" % NAME, "warn\n")


def test_post_printenv_keeps_exit_code_line(tmp_path):
    got = _masked(tmp_path, "printenv %s; exit 2" % NAME, _resp(VALUE + "\n[종료 코드 2]\n"))
    assert got["stdout"] == "[가림: %s]\n[종료 코드 2]\n" % NAME


@pytest.mark.parametrize("command", ["printenv HOME", "printenv FAKE_KEY_FILE", "env; echo 'printenv A_TOKEN'"])
def test_post_printenv_of_plain_name_is_not_hidden(tmp_path, command):
    assert _masked(tmp_path, command, _resp("/srv/x\n")) is None


def test_printenv_secrets_names_only_secret_ones():
    f = secretshape.printenv_secrets
    assert f("printenv -0 A_TOKEN HOME B_KEY") == ["A_TOKEN", "B_KEY"]
    assert f("printenv A_TOKEN; printenv A_TOKEN") == ["A_TOKEN"]
    assert f("echo printenv A_TOKEN") == [] and f("printenv") == [] and f("env") == []
    # 변수에 담은 것은 화면에 나오지 않는다 — 뒤 명령의 출력을 통째로 지우지 않는다
    assert f('PW=$(printenv DB_PW); make') == [] and f('export T="$(printenv A_TOKEN)" && make') == []


def test_post_masks_this_pc_values_only_with_console(tmp_path):
    env = _env(tmp_path, tree=WD)
    wd_home = tmp_path / "home" / ".watchdog"
    wd_home.mkdir()
    (wd_home / "token").write_text(PC_VALUE + "\n", encoding="utf-8")
    got = _masked(tmp_path, "env", _resp("X=%s\n" % PC_VALUE), env)
    assert got["stdout"] == "X=[가림: 비밀값]\n"
    assert _masked(tmp_path, "env", _resp("X=%s\n" % PC_VALUE)) is None      # 관제소를 못 찾으면 꼴로만


# ── 따로 저장된 긴 출력 ────────────────────────────────────────────────

def _persisted(tmp_path, folder, command="env", transcript=None, path=None):
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / "out.txt"
    if path is None:
        f.write_text("x\r\n%s\n" % LINE, encoding="utf-8", newline="")
        f.chmod(0o600)
    extra = {"transcript_path": transcript} if transcript else {}
    data = _payload(tmp_path, "PostToolUse", command,
                    response=_resp("x\n", persistedOutputPath=str(path or f), persistedOutputSize=40), **extra)
    errors = []
    out = _hook(tmp_path, data, errors=errors)
    if command == "env":
        assert out is None                                   # 미리보기에는 가릴 것이 없다
    refused = os.path.realpath(os.path.dirname(str(path or f))) != os.path.realpath(
        str(tmp_path / "proj" / SID / "tool-results")) or os.path.islink(str(path or f))
    said = errors[0]
    assert (said.count("\n"), "고치지 않았다" in said) == ((1, True) if refused else (0, False))
    assert VALUE not in said and str(tmp_path) not in said
    return f


@pytest.mark.parametrize("sub", [False, True], ids=["main", "subagent-transcript"])
def test_persisted_file_of_this_session_is_rewritten(tmp_path, sub):
    root = tmp_path / "proj" / SID
    transcript = str(root / "subagents" / "agent-1.jsonl") if sub else None
    f = _persisted(tmp_path, root / "tool-results", transcript=transcript)
    assert f.read_bytes() == ("x\r\n%s=[가림: %s]\n" % (NAME, NAME)).encode()
    assert (f.stat().st_mode & 0o777, os.listdir(f.parent)) == (0o600, ["out.txt"])


def test_persisted_file_of_printenv_is_hidden(tmp_path):
    f = _persisted(tmp_path, tmp_path / "proj" / SID / "tool-results", command="printenv " + NAME)
    assert f.read_text(encoding="utf-8") == "[가림: %s]\n" % NAME


@pytest.mark.parametrize("folder", ["elsewhere", "proj/other-session/tool-results",
                                    "proj/%s/tool-results/deeper" % SID])
def test_persisted_file_elsewhere_is_left_alone(tmp_path, folder):
    f = _persisted(tmp_path, tmp_path / folder)
    assert VALUE in f.read_text(encoding="utf-8")


def test_persisted_link_is_left_alone(tmp_path):
    target = tmp_path / "victim.txt"
    target.write_text(LINE, encoding="utf-8")
    results = tmp_path / "proj" / SID / "tool-results"
    results.mkdir(parents=True)
    link = results / "link.txt"
    link.symlink_to(target)
    _persisted(tmp_path, results, path=link)
    assert link.is_symlink() and target.read_text(encoding="utf-8") == LINE


# ── 깨져도 명령은 돈다 ─────────────────────────────────────────────────

@pytest.mark.parametrize("data", ["env {깨진", "[\"env\"]", "{\"tool_name\": \"Bash\", \"x\": \"env\"}",
                                  json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Bash",
                                              "tool_input": "env"})])
def test_broken_input_is_silent(tmp_path, data):
    assert _hook(tmp_path, data) is None


def test_error_line_carries_no_output(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("env_mask_hook", os.path.join(HOOKS, "env-mask.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def boom(text, values=()):
        raise ValueError(text)

    with monkeypatch.context() as m:
        m.setattr(mod.secretshape, "mask_env", boom)
        m.setenv("WATCHDOG_TREE", "")
        data = json.dumps(_payload(tmp_path, "PostToolUse", "env", response=_resp(LINE)))
        assert mod.run(data) == 0
    got = capsys.readouterr()
    assert got.out == "" and "ValueError" in got.err and VALUE not in got.err


@pytest.mark.parametrize("command", [
    "python3 -c 'import os; print(dict(os.environ))'; exit 3", "python3 -c 'import os\nfor k, v in os.environ.items(): print(k, v)'",
    "node -e 'console.log(process.env)'; exit 3", "jq -n env", "perl -e 'print \"$_ $ENV{$_}\\n\" for keys %ENV'",
    "awk 'BEGIN{for (k in ENVIRON) print k, ENVIRON[k]}'", "python3 - <<'X'\nimport os\nprint(os.environ)\nraise SystemExit(3)\nX",
    "bash <<'X'\nenv\nexit 3\nX",
])
def test_code_that_dumps_the_environment_leaves_no_value(tmp_path, command):
    if not shutil.which(command.split()[0]):
        pytest.skip(command.split()[0] + " 가 없다")
    env = _env(tmp_path, **{NAME: VALUE})
    trapped = _trapped(tmp_path, command)
    p = subprocess.run(["bash", "-c", trapped], env=env, capture_output=True, text=True, timeout=30)
    assert VALUE in p.stdout and p.returncode == 0
    assert VALUE not in _masked(tmp_path, trapped, _resp(p.stdout), env)["stdout"]


@pytest.mark.parametrize("command", ["python3 d.py", "./show.sh | sort", "echo hi"])
def test_own_secret_value_in_any_output_is_masked(tmp_path, command):
    env = _env(tmp_path, **{NAME: VALUE, "MY_TOKEN_FILE": "/srv/t0ken-file", "OTHER_KEY": "plainword"})
    text = "a " + VALUE + " b\nPASS" + "WORD=other-" + "1234\n/srv/t0ken-file plainword\n"
    assert _masked(tmp_path, command, _resp(text), env)["stdout"] == text.replace(VALUE, "[가림: %s]" % NAME)


def test_output_without_a_secret_value_does_not_start_python(tmp_path):
    env = _env(tmp_path, **{NAME: VALUE})
    assert _masked(tmp_path, "cat a.py", _resp("PASS" + "WORD=other-" + "1234\n"), env) is None


@pytest.mark.parametrize("name, value, text", [
    ("DB_" + "PASSWORD", "postgres1", "image: postgres15"), ("SSH_KEY", "id_ed25519", "id_ed25519.pub"), ("KEY_REGION", "us-east-1", "us-east-1a"),
    ("CACHE_KEY", "node-v20", "node-v20.11.0"), ("SSH_KEY_ALG", "aes-256-gcm-sha256", "cipher aes-256-gcm-sha256"),
])
def test_common_text_is_not_masked_by_value(tmp_path, name, value, text):
    assert _masked(tmp_path, "./run.sh", _resp(text), _env(tmp_path, **{name: value})) is None


def test_file_opened_by_the_command_is_shown_as_is(tmp_path):
    """가려진 글을 보고 파일을 고쳐 쓰면 진짜 값이 사라진다."""
    assert _masked(tmp_path, "cat app.conf", _resp("dbpass %s" % VALUE), _env(tmp_path, **{NAME: VALUE})) is None


@pytest.mark.parametrize("name, value, starts", [
    (NAME, VALUE, False), ("db_" + "password", "lower-case-0001", True), (NAME, 'quo"te-value-0001', True), (NAME, "short-1", False),
])
def test_plain_command_starts_python_only_when_a_value_may_be_there(tmp_path, name, value, starts):
    """훅은 모든 Bash 명령 뒤에 돈다 — `PWD` 와 `cwd` 는 늘 같아 그것에 걸리면 명령마다 파이썬이 뜬다."""
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "python3").write_text("#!/bin/sh\ntouch %s/started\n" % tmp_path)
    (fake / "python3").chmod(0o755)
    env = _env(tmp_path, **{name: value})
    env["PATH"] = "%s:%s" % (fake, env["PATH"])
    data = {"hook_event_name": "PostToolUse", "cwd": str(tmp_path), "tool_name": "Bash", "tool_input": {"command": "ls -la"},
            "tool_response": {"stdout": "lower-case-0001" if name != NAME else "hello"}}
    subprocess.run(["bash", os.path.join(HOOKS, "env-mask.sh")], input=json.dumps(data), env=env, cwd=tmp_path, text=True, timeout=30, check=True)
    assert (tmp_path / "started").exists() is starts
