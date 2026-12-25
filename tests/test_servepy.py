"""콘솔을 다른 파이썬으로 갈아 태우기(이슈 #20670, `servepy`)."""
import http.server
import json
import os
import signal
import subprocess
import sys
import textwrap
import threading
import time

import pytest

import selfcheck
import servepy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "wd"
    h.mkdir()
    monkeypatch.setenv("WATCHDOG_HOME", str(h))
    for k in (servepy.ENV_SERVE, servepy.ENV_BASE, servepy.ENV_PID):
        monkeypatch.delenv(k, raising=False)
    return h


# ── 판정 ──────────────────────────────────────────────────────────────────

W = "/opt/py/bin/python3"
TRY = {"phase": "trying", "python": W, "code": "c1"}


@pytest.mark.parametrize("state,hold,code,want", [
    ({}, None, "c1", "go"),
    ({"phase": "up", "python": W, "code": "c1"}, None, "c1", "go"),                 # 떴던 콘솔은 그 뒤 죽어도 다시 갈아탄다
    (TRY, None, "c1", "died"),
    (TRY, None, "c2", "go"),                                                        # 코드가 바뀌었다(배포 되돌리기)
    (dict(TRY, python="/other"), None, "c1", "go"),                                 # 판을 바꿨다
    ({}, {}, "c1", "held"),                                                         # 사람이 touch 한 빈 표식
    ({}, {"confirmed": True, "code": "c1"}, "c2", "held"),                          # 굳은 표식은 코드가 바뀌어도 남는다
    ({}, {"confirmed": False, "code": "c1"}, "c1", "held"),
    ({}, {"confirmed": False, "code": "c1"}, "c2", "go"),                           # 지금 파이썬도 못 뜬 코드였다
])
def test_decide(state, hold, code, want):
    assert servepy.decide(W, state, hold, code) == want


def test_code_mark_follows_files(tmp_path):
    (tmp_path / "a.py").write_text("1")
    one = servepy.code_mark(str(tmp_path))
    assert one == servepy.code_mark(str(tmp_path))
    (tmp_path / "a.py").write_text("22")
    assert servepy.code_mark(str(tmp_path)) != one


def _script(path, text):
    path.write_text(text)
    path.chmod(0o755)
    return str(path)


def test_probe_reasons(tmp_path):
    assert servepy.probe(sys.executable, soft=()) == ""
    assert "절대경로" in servepy.probe("python3")
    assert "없다" in servepy.probe(str(tmp_path / "nope"))
    broken = tmp_path / "plain"
    broken.write_text("x")
    assert "실행되지 않는다" in servepy.probe(str(broken))
    assert "띄울 수 없다" in servepy.probe(_script(tmp_path / "bad", "#!/bin/sh\necho 깨졌다 >&2\nexit 3\n"))
    assert "no_such_mod" in servepy.probe(sys.executable, soft=("no_such_mod",))


# ── 진짜로 갈아타기 — 작은 콘솔을 자식으로 띄운다 ─────────────────────────

FAKE = """
import os, sys
sys.path.insert(0, {root!r})
import servepy
servepy.switch({want!r})
mode = os.environ.get("FAKE_MODE", "")
moved = servepy.running() != sys.executable
if mode == "die" and moved: os._exit(9)
if mode == "die-all": os._exit(9)
if mode == "wait" and moved:
    print("wait", flush=True)
    import time
    for _ in range(1200): time.sleep(0.05)      # 길게 한 번 자지 않는다 — 까닭은 test_restart_while_booting_is_not_a_death
import http.server, json, subprocess, time
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
import threading; threading.Thread(target=srv.serve_forever, daemon=True).start()
t = servepy.listening(srv.server_address, False)
end = time.time() + 20
def done():
    if moved: return servepy.read_state().get("phase") == "up"
    return not t or not t.is_alive()
while time.time() < end and not done(): time.sleep(0.02)
child = subprocess.run([sys.executable, "-c", "import sys; print(sys.executable)"], capture_output=True, text=True).stdout.strip()
print(json.dumps({{"running": servepy.running(), "child": child, "argv": sys.argv, "state": servepy.read_state(), "hold": servepy.read_hold()}}))
"""


@pytest.fixture
def fake(home, tmp_path):
    """`fake(mode)` → 작은 콘솔 한 번(출력 dict, 죽었으면 종료 코드). 갈아탈 파이썬은 지금 파이썬을 가리키는 다른 이름이다."""
    other = tmp_path / "other"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", "--system-site-packages", str(other)], check=True)
    want = str(other / "bin" / "python3")
    code = tmp_path / "fake_console.py"
    code.write_text(textwrap.dedent(FAKE.format(root=ROOT, want=want)))
    env = dict(os.environ, WATCHDOG_HOME=str(home))     # 이 작은 콘솔이 다 하고 끝나는 것은 「떴다가 죽음」으로 센다

    def go(mode="", want_popen=False):
        argv = [sys.executable, str(code), "--flag"]
        e = dict(env, FAKE_MODE=mode)
        if want_popen:
            return subprocess.Popen(argv, env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        p = subprocess.run(argv, env=e, capture_output=True, text=True, timeout=60)
        if p.returncode:
            return p.returncode
        return json.loads(p.stdout.strip().splitlines()[-1])
    go.want = want
    return go


def test_switch_moves_console_but_not_children(fake):
    got = fake()
    assert got["running"] == fake.want
    assert os.path.realpath(got["child"]) == os.path.realpath(sys.executable) and got["child"] != fake.want
    assert got["argv"][1:] == ["--flag"]
    assert got["state"]["phase"] == "up" and got["state"]["python"] == fake.want
    assert got["hold"] is None


def test_death_before_first_page_falls_back_and_stays(fake, home):
    assert fake("die") == 9
    got = fake("die")                           # 다시 뜬다 — 지금 파이썬으로, 첫 화면까지
    assert got["running"] == sys.executable
    assert "첫 화면" in got["hold"]["why"] and got["hold"]["confirmed"] is True
    assert fake()["running"] == sys.executable  # 표식이 남아 있는 동안은 갈아타지 않는다
    (home / "serve-python.hold").unlink()
    assert fake()["running"] == fake.want


def test_broken_code_is_not_blamed_on_the_python(fake, monkeypatch):
    """배포한 코드가 깨져 두 파이썬에서 모두 못 뜬 뒤 배포가 되돌아가면(코드가 바뀐다) 다시 갈아탄다."""
    assert fake("die-all") == 9 and fake("die-all") == 9 and fake("die-all") == 9
    hold = servepy.read_hold()
    assert hold["confirmed"] is False
    servepy._write(servepy.hold_path(), dict(hold, code="deployed-then-rolled-back"))
    assert fake()["running"] == fake.want


def test_restart_while_booting_is_not_a_death(fake):
    """뜨는 중에 받은 SIGTERM 은 죽음이 아니다.

    작은 콘솔이 짧은 잠을 되풀이하는 까닭(이슈 #20709): 파이썬 신호 처리기는 바이트코드 사이에서만 돈다. 신호가 잠의 시스템 콜에
    들어가기 바로 앞에 오면 표시만 남고 그 잠은 깨지 않아, 60초를 한 번에 자던 때는 20초 시한에 졌다. 머지 게이트는
    `PYTHONUNBUFFERED=1` 이라 `print` 가 글과 줄바꿈을 따로 써서 이 시험이 먼저 깨어 있고, 신호가 그 틈에 자주 닿았다. 진짜 콘솔은
    `serve_forever` 가 0.5초마다 깨어나 처리기를 돌린다."""
    p = fake("wait", want_popen=True)
    try:
        assert p.stdout.readline().strip() == "wait"
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=20) == -signal.SIGTERM
    finally:
        p.kill()
        p.communicate()
    assert servepy.read_state()["phase"] == "left"
    assert fake()["running"] == fake.want


@pytest.mark.parametrize("delay", [0.0, 0.03, 0.06, 0.1, 0.15])
def test_term_between_exec_and_handler_is_not_a_death(fake, delay):
    """exec 부터 처리기를 달 때까지 받은 신호는 막아 두었다가 받는다 — 그 틈에 죽으면 멀쩡한 파이썬이 막힌다."""
    p = fake("wait", want_popen=True)
    try:
        end = time.time() + 20
        while servepy.read_state().get("phase") != "trying" and time.time() < end:
            time.sleep(0.001)
        time.sleep(delay)
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=20) == -signal.SIGTERM
    finally:
        p.kill()
        p.communicate()
    assert servepy.read_state()["phase"] == "left"
    assert fake()["running"] == fake.want


def test_signals_are_unblocked_when_the_switch_fails(home, monkeypatch):
    """마스크를 안 풀면 지금 파이썬으로 뜬 콘솔이 SIGTERM 을 모른 척해 다시 띄우기가 90초씩 걸린다."""
    monkeypatch.setattr(servepy, "probe", lambda *_a: "")
    monkeypatch.setattr(os, "execve", lambda *a: (_ for _ in ()).throw(OSError("못 띄운다")))
    servepy.switch(str(home / "py"))
    assert not signal.pthread_sigmask(signal.SIG_BLOCK, ()) & set(servepy._SIGS)
    assert "갈아타지 못했다" in servepy.read_hold()["why"]
    (home / "serve-python.hold").unlink()
    monkeypatch.setattr(servepy, "_write", lambda *_a: (_ for _ in ()).throw(OSError("가득 찼다")))
    servepy.switch(str(home / "py"))
    assert not signal.pthread_sigmask(signal.SIG_BLOCK, ()) & set(servepy._SIGS)


def test_place_trouble_is_not_blamed_on_the_python(fake):
    """주소가 늦게 서서 두 파이썬이 다 못 뜬 뒤 — 지금 파이썬이 뜨면 표식을 지우고 다음에 다시 갈아탄다."""
    assert [fake("die-all"), fake("die-all"), fake("die-all")] == [9, 9, 9]
    got = fake()
    assert got["running"] == sys.executable and got["hold"] is None
    assert fake()["running"] == fake.want


def test_repeated_crashes_after_the_first_page_fall_back(fake):
    """작은 콘솔은 떴다고 적고 신호 없이 끝난다 — 세 번이면 되돌아간다. 옛 죽음은 세지 않는다."""
    for _ in range(servepy.CRASH_MAX):
        assert fake()["running"] == fake.want
    got = fake()
    assert got["running"] == sys.executable
    assert "3번 죽었다" in got["hold"]["why"] and got["hold"]["confirmed"] is True


def test_crashes_of():
    up = {"phase": "up", "python": W, "crashes": [10, 5000]}
    assert servepy.crashes_of(up, W, 5100) == [5000, 5100]
    assert servepy.crashes_of(dict(up, phase="left"), W, 5100) == [5000]
    assert servepy.crashes_of(up, "/other", 5100) == []


def test_hand_mark_holds(fake, home):
    (home / "serve-python.hold").touch()
    assert fake()["running"] == sys.executable


def test_missing_python_holds_with_reason(home, monkeypatch):
    monkeypatch.setattr(os, "execve", lambda *a: pytest.fail("없는 파이썬으로 갈아타려 했다"))
    servepy.switch("/no/such/python3")
    assert "없다" in servepy.read_hold()["why"] and servepy.read_state() == {}


def test_empty_key_touches_nothing(home, monkeypatch):
    monkeypatch.setattr(os, "execve", lambda *a: pytest.fail("키가 비었는데 갈아타려 했다"))
    servepy.switch("")
    assert list(home.iterdir()) == []
    assert servepy.listening(("127.0.0.1", 1), False) is None


def test_no_switch_when_the_mark_cannot_be_written(home, monkeypatch):
    monkeypatch.setattr(os, "execve", lambda *a: pytest.fail("되돌아갈 길 없이 갈아타려 했다"))
    monkeypatch.setattr(servepy, "probe", lambda *_a: "")
    monkeypatch.setattr(servepy, "_write", lambda *_a: (_ for _ in ()).throw(OSError("가득 찼다")))
    servepy.switch(str(home / "py"))


def test_inherited_env_does_not_skip_the_switch(home, monkeypatch):
    """콘솔이 띄운 세션에서 콘솔을 또 띄우면 물려받은 표지가 남의 번호다 — 제 것으로 읽지 않는다."""
    monkeypatch.setenv(servepy.ENV_PID, str(os.getpid() + 1))
    went = []
    monkeypatch.setattr(servepy, "probe", lambda *_a: "")
    monkeypatch.setattr(os, "execve", lambda *a: went.append(a))
    servepy.switch(str(home / "py"))
    assert len(went) == 1


@pytest.mark.parametrize("given,want", [(None, "0"), ("5", "5")])
def test_switch_makes_freed_memory_go_back(home, monkeypatch, given, want):
    """갈아탄 콘솔은 비운 메모리를 바로 돌려준다. 사람이 환경변수로 준 값은 그대로 둔다."""
    monkeypatch.delenv("MIMALLOC_PURGE_DELAY", raising=False)
    if given:
        monkeypatch.setenv("MIMALLOC_PURGE_DELAY", given)
    went = []
    monkeypatch.setattr(servepy, "probe", lambda *_a: "")
    monkeypatch.setattr(os, "execve", lambda *a: went.append(a[2]))
    servepy.switch(str(home / "py"))
    assert went[0]["MIMALLOC_PURGE_DELAY"] == want


def test_adopt_only_in_the_moved_process(monkeypatch):
    monkeypatch.setenv(servepy.ENV_SERVE, "/opt/py")
    monkeypatch.setenv(servepy.ENV_BASE, "/usr/bin/base")
    before = sys.executable
    assert servepy.adopt() is False and sys.executable == before
    monkeypatch.setattr(servepy, "_RUNNING", "/opt/py")
    monkeypatch.setattr(sys, "executable", "/opt/py")
    assert servepy.adopt() is True and sys.executable == "/usr/bin/base"


def test_first_page_waits_out_errors():
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(500 if len(seen) < 3 else 401)
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert servepy._first_page(f"http://127.0.0.1:{srv.server_address[1]}/infra/check", wait=0.01, tries=20)
    finally:
        srv.shutdown()
        srv.server_close()
    assert len(seen) == 3


def test_console_switches_before_loading_itself():
    with open(os.path.join(ROOT, "console.py"), encoding="utf-8") as f:
        src = f.read()
    assert src.index("servepy.switch()") < src.index("import auth ")
    assert "servepy.listening(" in src and "spawner([servepy.running(), PREBUILD_WORKER]" in src


# ── 자체 점검 ─────────────────────────────────────────────────────────────

def test_selfcheck_line():
    now = int(time.time())
    up = {"phase": "up", "python": W, "version": "3.14.11", "gil": False}

    def chk(want=W, hold=None, st=up):
        return selfcheck.check_serve_python(want, hold, st, now)
    assert chk(want="") is None                                       # 키를 비운 설치에는 줄이 없다
    assert chk(st={}) is None and chk(st=dict(up, python="/old")) is None
    assert chk()["ok"] is True and "GIL 없음" in chk()["detail"]
    assert chk(st=dict(up, gil=True))["ok"] is False
    assert chk(st=dict(up, gil=None))["ok"] is True
    assert chk(hold={})["ok"] is False                                # 사람이 둔 표식
    assert chk(hold={"why": "죽었다", "confirmed": True})["ok"] is False
    assert chk(hold={"confirmed": False, "at": now}) is None          # 아직 누구 탓인지 모른다
    assert chk(hold={"confirmed": False, "at": now - 3600})["ok"] is False
    assert chk(st={"phase": "trying", "at": now}) is None
    assert chk(st={"phase": "trying", "at": now - 3600})["ok"] is False
