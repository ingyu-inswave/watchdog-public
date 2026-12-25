"""작업 허가의 훅 쪽(이슈 #20676 판 4) — `session-stop-gate.sh`·`work-permit.py`·`lib/permit.py`·`perm-ask.py`.

작업자 PC 의 배경 세션은 관제소와 9분 닿지 않으면 다음 도구 앞에서 기다리고, 허가가 새로워지면 이어 간다. 재는 것은 둘이다.
허가가 살아 있거나 허가 파일이 없는 PC 에서는 파이썬도 출력도 없이 지나간다. 묵었으면 지나가지 않는다.
"""
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import time

import pytest

import owner
import transcript_data as td
from test_perm_ask_hook import INPUT, Fake, _decision, _env, _start, job, reap_hooks  # noqa: F401

BASH = shutil.which("bash")
WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(WD, "claude-plugin", "hooks")
SID = td.SID
DATA = {"hook_event_name": "PreToolUse", "session_id": SID, "prompt_id": "p1", "tool_name": "Bash",
        "tool_input": {"command": "echo 비밀값"}}


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _up():
    with open("/proc/uptime") as f:
        return int(f.read().split(".")[0])


def _boot():
    with open("/proc/sys/kernel/random/boot_id") as f:
        return f.read().strip()


class Box:
    """임시 관제소 뿌리 하나 — 허가 파일, 멈춤 표식, 훅 부르기."""

    def __init__(self, tmp_path):
        self.tmp, self.home = tmp_path, tmp_path / "wd"
        (self.home / "run").mkdir(parents=True)
        self.own()
        self.permit = self.home / "run" / "work-permit"
        self.miss = self.home / "run" / "permit-miss.jsonl"
        self.stop = self.home / "session-ctl" / SID / "stop"
        self.env = {k: v for k, v in os.environ.items() if k not in ("WATCHDOG_SESSION_CTL", "BASH_ENV")}
        self.env.update(WATCHDOG_HOME=str(self.home), CLAUDE_CODE_SESSION_ID=SID, CLAUDE_JOB_DIR=str(tmp_path / "job"))

    def put(self, age=0, mode="", boot=None, text=None):
        if text is None:
            text = " ".join(x for x in (boot or _boot(), str(_up() - age), mode) if x) + "\n"
        new = self.home / "run" / "work-permit.new"
        new.write_text(text)
        os.replace(new, self.permit)

    def own(self, here=False, text=None):
        """이 PC 의 주인 파일 — 기본은 작업자 PC."""
        new = self.home / "owner.json.new"
        new.write_text(json.dumps({"gen": 3, "here": here, "owner": "tower"}) if text is None else text)
        os.replace(new, self.home / "owner.json")

    def halt(self, rid=7):
        self.stop.parent.mkdir(parents=True, exist_ok=True)
        self.stop.write_text(f"{rid} p1 0\n")

    def fake_python(self):
        """불린 인자와 표준 입력을 적기만 하는 python3 — 셸이 파이썬을 띄웠나를 본다."""
        pbin = self.tmp / "pbin"
        pbin.mkdir(exist_ok=True)
        log = self.tmp / "python-ran"
        (pbin / "python3").write_text(f'#!{BASH}\nprintf "%s\\n" "$@" > {log}\ncat > {log}.in\n')
        (pbin / "python3").chmod(0o755)
        self.env["PATH"] = f"{pbin}:{os.environ['PATH']}"
        return log

    def start(self, data=DATA, gate=None):
        p = subprocess.Popen([BASH, str(gate or os.path.join(HOOKS, "session-stop-gate.sh"))], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env)
        self.procs.append(p)
        try:
            p.stdin.write(json.dumps(data))
            p.stdin.close()
        except BrokenPipeError:        # 문은 지나갈 때 입력을 안 읽고 끝난다 — 쓰기보다 먼저 끝나면 여기로 온다(판정은 종료 코드와 출력이다)
            pass
        p.stdin = None
        return p

    procs = []

    def run(self, data=DATA, gate=None):
        p = self.start(data, gate)
        out, err = p.communicate(timeout=20)
        assert (p.returncode, err) == (0, ""), err
        return json.loads(out) if out.strip() else None


@pytest.fixture
def box(tmp_path):
    b = Box(tmp_path)
    b.procs = []
    yield b
    for p in b.procs:
        if p.poll() is None:
            p.kill()
        p.communicate()


# ── 셸의 앞 문 ────────────────────────────────────────────────────────────────

FRESH, LATE = False, True


@pytest.mark.parametrize("text, late", [
    (None, FRESH),
    (lambda: f"{_boot()} {_up()}\n", FRESH),
    (lambda: f"{_boot()} {_up() - 530}\n", FRESH),
    (lambda: f"{_boot()} {_up()}", FRESH),                       # 끝 줄바꿈이 없다
    (lambda: f"{_boot()} 000{_up()}\n", FRESH),                  # 앞의 0 — bash 셈은 8진수로 읽는다
    (lambda: f"{_boot()} {_up()} watch\n", FRESH),
    (lambda: f"{_boot()} {_up() - 541}\n", LATE),
    (lambda: f"{_boot()} 08\n", LATE),
    (lambda: f"{_boot()} {_up() - 541} watch\n", LATE),
    (lambda: f"11111111-2222-3333-4444-555555555555 {_up()}\n", LATE),
    (lambda: "", LATE),
    (lambda: "\n", LATE),
    (lambda: f"{_boot()}\n", LATE),
    (lambda: f"{_boot()} {_up() + 600}\n", LATE),
    (lambda: f"{_boot()} -5\n", LATE),
    (lambda: f"{_boot()} a[$(touch /tmp/x)]\n", LATE),           # 셈 자리에 명령을 끼워도 돌지 않는다
    (lambda: f"{_boot()} {'9' * 13}\n", LATE),
], ids=["none", "now", "530s", "no-newline", "leading-zero", "watch-fresh", "541s", "08", "watch-late", "other-boot", "empty",
        "blank-line", "no-number", "future", "negative", "injection", "too-long"])
def test_shell_gate_starts_python_only_when_late(box, text, late):
    ran = box.fake_python()
    if text is not None:
        box.put(text=text())
    assert box.run() is None
    assert ran.exists() is late
    if late:
        assert ran.read_text().splitlines() == [os.path.join(HOOKS, "work-permit.py"), str(box.stop)]
        assert json.loads((box.tmp / "python-ran.in").read_text()) == DATA


def test_shell_and_python_agree_on_the_limit():
    with open(os.path.join(HOOKS, "session-stop-gate.sh"), encoding="utf-8") as f:
        sh = f.read()
    with open(os.path.join(WD, "claude-plugin", "lib", "permit.py"), encoding="utf-8") as f:
        py = f.read()
    assert '[ "$age" -lt 540 ]' in sh and "\nFRESH_SEC = 540 " in py


@pytest.mark.parametrize("jobdir", [None, ""], ids=["unset", "empty"])
def test_terminal_session_is_never_held(box, jobdir):
    ran = box.fake_python()
    box.put(age=9000)
    del box.env["CLAUDE_JOB_DIR"]
    if jobdir is not None:
        box.env["CLAUDE_JOB_DIR"] = jobdir
    assert box.run() is None and not ran.exists()


def test_inherited_variables_do_not_decide(box):
    """세션 환경에 같은 이름의 변수가 있어도 판정에 안 섞인다."""
    ran = box.fake_python()
    box.env.update(late="1", mode="watch", boot="x", at="1", now="1", was="x", age="0", p="/x", f="/x", d="/x")
    assert box.run() is None and not ran.exists()
    box.put()
    assert box.run() is None and not ran.exists()
    box.env.update(late="", boot=_boot(), at=str(_up()), was=_boot(), now=str(_up()))
    box.put(text="")
    box.run()
    assert ran.exists()


def test_permit_that_vanishes_while_reading_passes(box):
    """있나를 본 뒤 읽기 전에 지워졌다 — 허가를 거둔 것이라 지나간다. 오류 글도 없다."""
    trap = box.tmp / "env.sh"
    trap.write_text('read() { rm -f -- "$WATCHDOG_HOME/run/work-permit"; builtin read "$@"; }\n')
    box.put(age=9000)
    box.env["BASH_ENV"] = str(trap)
    assert box.run() is None and not box.permit.exists()


def test_missing_files_pass_but_the_stop_is_still_heard(box, tmp_path):
    """배포로 폴더를 바꿔 끼우는 도중 — `work-permit.py` 나 `lib/permit.py` 가 없으면 허가는 안 보고, 멈춤은 듣는다."""
    hooks, lib = tmp_path / "pl" / "hooks", tmp_path / "pl" / "lib"
    hooks.mkdir(parents=True)
    for n in ("session-stop-gate.sh", "session-stop.py"):
        shutil.copy(os.path.join(HOOKS, n), hooks / n)
    gate = hooks / "session-stop-gate.sh"
    box.put(age=9000)
    assert box.run(gate=gate) is None
    box.halt()
    assert box.run(gate=gate)["continue"] is False
    shutil.copy(os.path.join(HOOKS, "work-permit.py"), hooks / "work-permit.py")          # 훅은 왔고 lib 는 아직
    assert not lib.exists()
    assert box.run(gate=gate)["continue"] is False
    box.stop.unlink()
    assert box.run(gate=gate) is None
    (hooks / "session-stop.py").unlink()
    box.halt()
    assert box.run(gate=gate) is None


# ── 기다림 ────────────────────────────────────────────────────────────────────

def _holds(p, sec=0.8):
    time.sleep(sec)
    return p.poll() is None


def _freed(p):
    """놓은 때부터 훅이 끝날 때까지의 초와 출력."""
    t = time.monotonic()
    out, err = p.communicate(timeout=20)
    assert (p.returncode, err) == (0, ""), err
    return time.monotonic() - t, (json.loads(out) if out.strip() else None)


@pytest.mark.parametrize("free", ["renew", "remove", "watch"])
def test_waiting_hook_is_freed_quickly(box, free):
    box.put(age=9000)
    p = box.start()
    assert _holds(p)
    if free == "remove":
        box.permit.unlink()
    else:
        box.put(age=0 if free == "renew" else 9000, mode="watch" if free == "watch" else "")
    sec, out = _freed(p)
    assert out is None and sec < 1.5


@pytest.mark.parametrize("text", [None, "", "x"], ids=["late", "empty", "garbage"])
@pytest.mark.parametrize("owned", ["here", "none"])
def test_stale_permit_left_on_the_console_pc_passes(box, owned, text):
    """관제소를 옮기다 죽어 남은 허가 — 이 PC 에는 새로 적을 이가 없으니 기다리면 저절로 풀리지 않는다."""
    if owned == "here":
        box.own(here=True)
    else:
        (box.home / "owner.json").unlink()
    box.put(age=9000, text=text)
    assert box.run() is None and not box.miss.exists()
    box.halt()
    assert box.run()["continue"] is False


BROKEN = ["", "{", "[]", "{}", '{"gen": 3, "here": true}', '{"gen": 3, "here": 1, "owner": "x"}', '{"gen": true, "here": true, "owner": "x"}',
          '{"gen": -1, "here": true, "owner": "x"}', '{"gen": 3, "here": true, "owner": null}', "[" * 100_000]


@pytest.mark.parametrize("why", ["worker", "cut", "no-owner-name", "dangling", "unreadable"])
def test_worker_or_unknown_owner_keeps_waiting(box, why):
    """주인 파일을 못 읽는 것은 「모른다」다 — 관제소 PC 로 읽어 풀어 주지 않는다."""
    p = box.home / "owner.json"
    if why == "cut":
        box.own(text='{"gen": 3, "here": tr')
    elif why == "no-owner-name":
        box.own(text='{"gen": 3, "here": true}')
    elif why == "dangling":
        p.unlink()
        p.symlink_to(box.home / "없는 파일")
    elif why == "unreadable":
        p.unlink()
        p.mkdir()
    box.put(age=9000)
    assert _holds(box.start(), 1.2)


def test_owner_file_reads_the_same_as_the_console(box, monkeypatch):
    """플러그인은 `owner.py` 를 못 싣고 따로 읽는다 — 두 답이 갈리면 안 된다."""
    monkeypatch.syspath_prepend(os.path.join(WD, "claude-plugin", "lib"))
    monkeypatch.setenv("WATCHDOG_HOME", str(box.home))
    permit = _load(os.path.join(WD, "claude-plugin", "lib", "permit.py"), "permit_under_test")
    good = ['{"gen": 3, "here": true, "owner": "x"}', '{"gen": 0, "here": false, "owner": ""}']
    for text in [*good, *BROKEN]:
        box.own(text=text)
        o = owner.state(str(box.home))
        assert permit.on_console() is o.here, text[:60]
        assert bool(o.error) is (text not in good), text[:60]
    (box.home / "owner.json").write_bytes(b"\xff\xfe")
    assert permit.on_console() is False
    (box.home / "owner.json").unlink()
    assert permit.on_console() is owner.state(str(box.home)).here is True


def test_waiting_hook_is_freed_when_the_pc_becomes_the_console(box):
    box.put(age=9000)
    p = box.start()
    assert _holds(p)
    box.own(here=True)
    sec, out = _freed(p)
    assert out is None and sec < 1.5 and box.permit.exists()


def test_stop_put_while_waiting_is_heard_after_the_release(box):
    box.put(age=9000)
    p = box.start()
    assert _holds(p)
    box.halt(31)
    assert _holds(p, 1.2)
    box.put()
    _, out = _freed(p)
    assert out["stopReason"].startswith("[관제소 멈춤 31]") and out["continue"] is False
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny" and box.stop.exists()


def test_stop_already_there_is_heard_without_waiting(box):
    """시한 5초로 뜬 옛 세션은 기다리다 죽고 도구가 돈다 — 그 앞에 멈춤부터 들어야 멈춤이 새지 않는다."""
    box.put(age=9000)
    box.halt()
    assert box.run()["stopReason"].startswith("[관제소 멈춤 7]")


def test_input_reaches_the_stop_hook_intact(box):
    """`session-stop.py` 는 훅 입력의 턴과 기록으로 푼다 — 사람 글로 풀린 멈춤이면 표식이 지워지고 허가만 기다린다."""
    tp = box.tmp / "t.jsonl"
    tp.write_text(td.lines([td.turn_user("터미널에서 친 글", "p1", ts=td.T(0))]))
    data = dict(DATA, transcript_path=str(tp), tool_input={"command": "가" * 300_000})
    box.halt()
    box.put(age=9000)
    p = box.start(data)
    assert _holds(p, 1.0) and not box.stop.exists()
    box.put()
    assert _freed(p)[1] is None
    box.halt()
    assert box.run(data) is None and not box.stop.exists()        # 허가가 살아 있을 때도 같다


def _gate_hook():
    """`hooks.json` 에 적힌 문의 등록 — 하네스가 부르는 그대로."""
    with open(os.path.join(HOOKS, "hooks.json"), encoding="utf-8") as f:
        hook, = [h for g in json.load(f)["hooks"]["PreToolUse"] for h in g["hooks"] if "session-stop-gate" in h["command"]]
    return hook


def _waiting(pgid):
    """그 프로세스 무리에서 기다리는 훅이 살아 있나."""
    return subprocess.run(["pgrep", "-g", str(pgid), "-f", "work-permit.py"], stdout=subprocess.DEVNULL).returncode == 0


def _until(cond, sec=5):
    end = time.monotonic() + sec
    while not cond():
        if time.monotonic() > end:
            return False
        time.sleep(0.05)
    return True


def test_orphaned_hook_leaves(box):
    """세션이 SIGKILL 로 죽으면 기다리던 훅도 끝난다. 하네스는 명령을 `/bin/sh -c` 로 부르므로 사이에 셸이 남으면 훅은 제 부모가
    그대로라 사흘을 산다."""
    box.put(age=9000)
    box.env["CLAUDE_PLUGIN_ROOT"] = os.path.dirname(HOOKS)
    claude = subprocess.Popen(
        [sys.executable, "-c", "import subprocess, sys\nsubprocess.run(['/bin/sh', '-c', sys.argv[1]], stdin=subprocess.DEVNULL)",
         _gate_hook()["command"]], env=box.env, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert _until(lambda: _waiting(claude.pid))
        claude.kill()
        claude.wait()
        assert _until(lambda: not _waiting(claude.pid))
    finally:
        try:
            os.killpg(claude.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        claude.wait()


def test_missing_gate_does_not_block_the_tool(box, tmp_path):
    """배포가 폴더를 바꿔 끼우는 틈 — 도구를 막는 것은 2 뿐이다."""
    box.env["CLAUDE_PLUGIN_ROOT"] = str(tmp_path / "none")
    p = subprocess.run(["/bin/sh", "-c", _gate_hook()["command"]], input="{}", env=box.env, capture_output=True, text=True, timeout=20)
    assert (p.returncode, p.stdout) == (127, "")


def test_broken_permit_module_leaves_a_trace(box, tmp_path):
    """허가를 보다 난 뜻밖의 예외는 세션을 막지 않되 종류 이름 한 줄을 남긴다. 멈춤은 그래도 듣는다."""
    pl = tmp_path / "pl"
    shutil.copytree(os.path.dirname(HOOKS), pl)
    (pl / "lib" / "permit.py").write_text("def wait(**_):\n    raise RuntimeError('비밀값')\n")
    box.put(age=9000)
    p = box.start(gate=pl / "hooks" / "session-stop-gate.sh")
    out, err = p.communicate(timeout=20)
    assert (p.returncode, out, err) == (0, "", "work-permit: RuntimeError\n")


class Clock:
    def __init__(self):
        self.t, self.slept = 1000.0, []

    def tick(self):
        return self.t

    def sleep(self, sec):
        self.slept.append(sec)
        self.t += 60                            # 1초 잠마다 1분 흐른 것으로 친다


def test_hook_denies_by_itself_before_the_timeout(box, monkeypatch, capsys):
    """사흘에서 10분을 뺀 때까지 안 풀리면 도구를 막고 턴을 끝낸다 — 시한에 죽으면 도구가 그냥 돈다."""
    timeout = _gate_hook()["timeout"]
    monkeypatch.setenv("WATCHDOG_HOME", str(box.home))
    box.put(age=9000)
    clock = Clock()
    hook = _load(os.path.join(HOOKS, "work-permit.py"), "work_permit_hook")
    hook.main([str(box.stop)], json.dumps(DATA).encode(), tick=clock.tick, sleep=clock.sleep)
    held = clock.t - 1000
    assert timeout == 259200 and 0 <= held - (timeout - 600) <= 60 and set(clock.slept) == {1.0}
    out = json.loads(capsys.readouterr().out)
    hs = out["hookSpecificOutput"]
    assert out["continue"] is False and hs["permissionDecision"] == "deny" and hs["hookEventName"] == "PreToolUse"
    assert not out["stopReason"].startswith("[관제소 멈춤 ")                      # 사람이 누른 멈춤으로 읽히면 안 된다


# ── 재기만 하는 허가 ──────────────────────────────────────────────────────────

def _misses(box):
    return [json.loads(x) for x in box.miss.read_text().splitlines()]


@pytest.mark.parametrize("owned", ["worker", "here", "none"])
def test_watch_mode_notes_and_passes(box, owned):
    """다리를 이 PC 안에서 켜면 관제소 PC 의 허가가 `watch` 다 — 관제소 PC 여도 적는다."""
    if owned == "none":
        (box.home / "owner.json").unlink()
    else:
        box.own(here=owned == "here")
    box.put(age=9000, mode="watch")
    assert box.run() is None
    assert box.run(dict(DATA, tool_name="Read")) is None          # 같은 끊김의 둘째 호출은 안 적는다
    row, = _misses(box)
    assert (row["sid"], row["tool"]) == (SID, "Bash") and 9000 <= row["age"] < 9100 and row["ts"]
    assert "비밀값" not in box.miss.read_text()
    assert box.miss.stat().st_mode & 0o777 == 0o600
    box.put(age=7000, mode="watch")                               # 이어졌다가 다시 끊겼다
    assert box.run() is None
    assert box.run(dict(DATA, session_id="other")) is None
    assert [r["sid"] for r in _misses(box)] == [SID, SID, "other"]


def test_watch_mode_still_hears_the_stop(box):
    box.put(age=9000, mode="watch")
    box.halt()
    assert box.run()["continue"] is False


def test_miss_log_is_bounded(box, monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(WD, "claude-plugin", "lib"))
    permit = _load(os.path.join(WD, "claude-plugin", "lib", "permit.py"), "permit_under_test")
    monkeypatch.setenv("WATCHDOG_HOME", str(box.home))
    monkeypatch.setattr(permit, "MISS_MAX", 4000)
    box.put(age=9000, mode="watch")
    for i in range(200):
        assert permit.wait(sid=f"s{i}", tool="Bash" * 500) == permit.PASS
    assert box.miss.stat().st_size <= 4000 + 400
    assert _misses(box)[-1]["sid"] == "s199"                      # 옛것부터 버리고 줄은 안 깨진다


def test_unwritable_miss_log_passes(box):
    box.put(age=9000, mode="watch")
    box.miss.mkdir()
    assert box.run() is None


# ── 승인 직전 ─────────────────────────────────────────────────────────────────

def _perm(box, job, base, **extra):  # noqa: F811
    return _env(box.tmp, base, job, WATCHDOG_HOME=str(box.home), **extra)


def test_allow_waits_for_a_fresh_permit(box, job):  # noqa: F811
    box.put(age=9000)
    f = Fake(states=("allow",))
    try:
        p = _start(_perm(box, job, f.base), INPUT)
        assert _holds(p, 1.5)
        box.put()
        sec, out = _freed(p)
    finally:
        f.close()
    assert sec < 1.5 + 0.5 and _decision(out) == {"behavior": "allow"}


def test_deny_does_not_look_at_the_permit(box, job):  # noqa: F811
    box.put(age=9000)
    f = Fake(states=("deny",), reason="안 된다")
    try:
        _, out = _freed(_start(_perm(box, job, f.base), INPUT))
    finally:
        f.close()
    assert _decision(out)["behavior"] == "deny"


def test_allow_that_never_gets_a_permit_is_not_emitted(box, job):  # noqa: F811
    """훅의 상한까지 안 풀리면 아무것도 내지 않는다 — 터미널 창이 남고 도구는 돌지 않는다."""
    box.put(age=9000)
    f = Fake(states=("allow",))
    try:
        _, out = _freed(_start(_perm(box, job, f.base, PERM_ASK_MAX_SEC="2"), INPUT))
    finally:
        f.close()
    assert out is None


def test_stop_signal_while_waiting_for_the_permit_closes_the_request(box, job):  # noqa: F811
    box.put(age=9000)
    f = Fake(states=("allow",))
    try:
        p = _start(_perm(box, job, f.base), INPUT)
        assert _holds(p, 1.5)
        p.terminate()
        _, out = _freed(p)
    finally:
        f.close()
    assert out is None and [x[1] for x in f.seen if x[0] == "POST"][-1] == "/api/perm/7/terminal"


def test_call_finished_while_waiting_for_the_permit_is_late(box, job):  # noqa: F811
    """허가를 기다리는 사이 그 호출이 터미널에서 끝났으면 승인을 내지 않는다."""
    tp = box.tmp / "t.jsonl"
    use = {"type": "assistant", "message": {"id": "m1", "content": [
        {"type": "tool_use", "id": "t1", "name": "Bash", "input": INPUT["tool_input"]}]}}
    tp.write_text(json.dumps(use) + "\n")
    box.put(age=9000)
    f = Fake(states=("allow",))
    try:
        p = _start(_perm(box, job, f.base), {k: v for k, v in dict(INPUT, transcript_path=str(tp)).items() if k != "agent_id"})
        assert _holds(p, 1.5)
        with open(tp, "a") as fh:
            fh.write(json.dumps({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}}) + "\n")
        _, out = _freed(p)
    finally:
        f.close()
    assert out is None and any(x[1] == "/api/perm/7/terminal" for x in f.seen)


def test_card_answer_waits_too(box, job):  # noqa: F811
    q = {"questions": [{"question": "어느 쪽?", "header": "h", "options": [], "multiSelect": False}]}
    box.put(age=9000)
    f = Fake(create={"id": 7, "key": "k" * 32, "ttl_sec": 1800, "wait": True}, states=("allow",), answers={"어느 쪽?": "가"})
    try:
        p = _start(_perm(box, job, f.base), dict(INPUT, tool_name="AskUserQuestion", tool_input=q))
        assert _holds(p, 1.5)
        box.put()
        _, out = _freed(p)
    finally:
        f.close()
    assert _decision(out)["updatedInput"]["answers"] == {"어느 쪽?": "가"}


def test_allow_passes_without_the_permit_module(box, job, tmp_path):  # noqa: F811
    """`lib/permit.py` 가 없는 옛 폴더에서도 승인은 나간다."""
    pl = tmp_path / "pl"
    shutil.copytree(os.path.join(WD, "claude-plugin"), pl)
    (pl / "lib" / "permit.py").unlink()
    box.put(age=9000)
    f = Fake(states=("allow",))
    try:
        p = _start(_perm(box, job, f.base), INPUT, cmd=(sys.executable, str(pl / "hooks" / "perm-ask.py")))
        _, out = _freed(p)
    finally:
        f.close()
    assert _decision(out) == {"behavior": "allow"}
