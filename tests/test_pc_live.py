"""PC 쪽 하네스 실행기(`tests/live/pc_live.py`, 이슈 #20228 판 4) — 인자·자리표시자·env 와 사본 콘솔 한 번."""
import ast
import importlib.util
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time

import pytest

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PATH = os.path.join(WD, "tests", "live", "pc_live.py")
if not os.path.exists(_PATH):  # 발행 트리는 tests/live 를 싣지 않는다
    pytest.skip("tests/live/pc_live.py 없음(발행 트리)", allow_module_level=True)


def _mod():
    spec = importlib.util.spec_from_file_location("pc_live_t", _PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("argv", [
    ["--harness", "tests/live/../x.mjs"], ["--harness", "/opt/x.mjs"], ["--harness", "tests/live/x.sh"],
    ["--harness", "plugins/google/live/calendar-drag.mjs"],
    ["--harness", "tests/live/a.mjs", "--seed", "tests/live/f.py {dir}", "--copy", "tests/live/c.py {dir} {port}"],
    ["--harness", "tests/live/a.mjs", "--seed", "bin/claude-test"], ["--harness", "tests/live/a.mjs", "--env", "lower=x"],
])
def test_parse_refuses(argv):
    with pytest.raises(SystemExit):
        _mod().parse(argv)


def test_fill_leaves_other_braces_alone():
    vals = {"dir": "/s", "port": "1", "base": "https://127.0.0.1:1", "out": "/o", "ca": "/s/pki/ca.crt", "token": "t"}
    assert _mod().fill("{base}/x {out}/shots {a:1}", vals) == "https://127.0.0.1:1/x /o/shots {a:1}"


def test_harness_argv_and_env(tmp_path):
    m = _mod()
    assert m.harness_argv("tests/live/a.mjs", ["--x"]) == ["node", os.path.join(WD, "tests/live/a.mjs"), "--x"]
    vals = {"dir": "/s", "port": "1", "base": "https://127.0.0.1:1", "out": "/o", "ca": "/c", "token": "t"}
    env = m.harness_env({"HOME": "/h", "PATH": "/usr/bin"}, vals, ["ONE_BASE={base}", "CLAUDE_JOB_DIR=/mine"])
    assert env["HOME"] == "/h" and env["ONE_BASE"] == "https://127.0.0.1:1" and env["NODE_EXTRA_CA_CERTS"] == "/c"
    assert env["CLAUDE_JOB_DIR"] == "/mine"                                    # 부른 쪽이 이긴다


def test_console_env_stays_in_the_seat(tmp_path):
    seat = tmp_path / "seat"
    env = _mod().console_env(seat, 8301, 8302, ["X={dir}"])
    for key in ("HOME", "WATCHDOG_TRACKER_DB", "WATCHDOG_TOKEN_FILE", "WATCHDOG_TLS_CERT", "WATCHDOG_TLS_KEY",
                "WATCHDOG_CLAUDE_SESSIONS", "WATCHDOG_HOME", "COPY_RUN_ROOT"):
        assert env[key].startswith(str(seat)), key
    assert env["WATCHDOG_PLUGIN_PATH"] == "" and env["COPY_PREVIEW_PORT"] == "8302" and env["X"] == str(seat)


@pytest.mark.skipif(not shutil.which("openssl"), reason="임시 PKI 에 openssl 이 필요하다")
def test_probe_harness_runs_against_a_copy_console(tmp_path):
    out = tmp_path / "out"
    env = {**os.environ, "WATCHDOG_PCRUN_OUT": str(out), "TMPDIR": str(tmp_path)}
    p = subprocess.run([sys.executable, _PATH, "--harness", "tests/live/pc_live_probe.py"], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stdout + p.stderr
    got = json.loads((out / "probe.json").read_text())
    assert (got["relay_up"], got["issues"]) == (200, 200)
    assert (out / "console.log").exists() and "2/2 passed" in p.stdout
    assert not [x for x in tmp_path.iterdir() if x.name.startswith("pc-live-")]   # 씨앗 자리는 치운다


@pytest.mark.skipif(not shutil.which("openssl"), reason="임시 PKI 에 openssl 이 필요하다")
def test_sigterm_stops_console_and_keeps_its_log(tmp_path):
    out = tmp_path / "out"
    env = {**os.environ, "WATCHDOG_PCRUN_OUT": str(out), "TMPDIR": str(tmp_path), "PC_LIVE_PROBE_HOLD": "60"}
    p = subprocess.Popen([sys.executable, _PATH, "--harness", "tests/live/pc_live_probe.py"], cwd=WD, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    deadline = time.monotonic() + 150
    while not (out / "probe.json").exists() and time.monotonic() < deadline:
        time.sleep(0.5)
    p.send_signal(signal.SIGTERM)
    p.wait(timeout=30)
    assert (out / "console.log").exists()
    port = json.loads((out / "probe.json").read_text())["port"]
    with pytest.raises(OSError):                                               # 사본 콘솔도 내려갔다
        socket.create_connection(("127.0.0.1", port), timeout=2).close()


def test_stop_fits_inside_pc_run_grace():
    """띄운 것들은 제 세션이라 `bin/pc-run` 의 묶음 SIGKILL 이 닿지 않는다 — 실행기 정리는 그 유예 안에 끝나야 한다."""
    tree = ast.parse(open(os.path.join(WD, "bin", "pc-run"), encoding="utf-8").read())
    grace = [n.value.value for n in tree.body if isinstance(n, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id == "STOP_GRACE_S" for t in n.targets)]
    assert grace and _mod().STOP_S < grace[0]


@pytest.mark.skipif(not shutil.which("openssl"), reason="임시 PKI 에 openssl 이 필요하다")
def test_pc_run_style_group_kill_still_cleans_up(tmp_path):
    """`bin/pc-run local` 처럼 제 세션으로 띄우고 묶음에 SIGTERM, 10초 뒤 SIGKILL — 사본 콘솔·자리가 남지 않는다."""
    out = tmp_path / "out"
    env = {**os.environ, "WATCHDOG_PCRUN_OUT": str(out), "TMPDIR": str(tmp_path), "PC_LIVE_PROBE_HOLD": "60"}
    p = subprocess.Popen([sys.executable, _PATH, "--harness", "tests/live/pc_live_probe.py"], cwd=WD, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        deadline = time.monotonic() + 150
        while not (out / "probe.json").exists() and time.monotonic() < deadline:
            time.sleep(0.5)
        port = json.loads((out / "probe.json").read_text())["port"]
        os.killpg(p.pid, signal.SIGTERM)
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=2).close()
    assert (out / "console.log").exists()
    assert not [x for x in tmp_path.iterdir() if x.name.startswith("pc-live-")]
