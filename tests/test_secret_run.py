"""`bin/secret-run` 과 값을 꺼내는 길 `POST /api/secret/take`(이슈 #20726). 값은 모두 `FAKE-` 로 시작하는 가짜다.

명령 시험은 받아 오기를 작은 대역 서버로 바꾸고 `bin/secret-run` 을 자식 프로세스로 돌린다."""
import hashlib
import http.server
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.parse

import pytest

import batch
import console
import secretask
import secretstore
import tlsserve
import tracker
from helpers import LiveConsole

RUN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "secret-run")
VALUE = "FAKE-pw-9f8e7d6c"


class Takes:
    """`/api/secret/take` 대역. `values[이름]` 이 글이면 그 값, `(코드, 본문 바이트)` 면 그 응답. `asked` 는 받은 요청들."""

    def __init__(self, values, delay=0.0):
        asked = self.asked = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                form = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
                asked.append((self.path, dict(self.headers), form))
                time.sleep(delay)
                got = values.get(form.get("name"), (404, b'{"error": "FAKE none"}'))
                code, body = got if isinstance(got, tuple) else (200, json.dumps({"value": got}).encode())
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)

    def __enter__(self):
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.env = dict(os.environ, WATCHDOG_TOKEN="tok", no_proxy="127.0.0.1",
                        WATCHDOG_OPS="http://127.0.0.1:%d" % self.srv.server_address[1])
        return self

    def __exit__(self, *exc):
        self.srv.shutdown()
        self.srv.server_close()

    def run(self, *args, **kw):
        return subprocess.run([sys.executable, RUN, *args], capture_output=True, env=self.env, timeout=30, **kw)

    def start(self, *args, **kw):
        return subprocess.Popen([sys.executable, RUN, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env,
                                **kw)


def _left():
    """남은 작업 폴더들."""
    folder = os.environ["WATCHDOG_SECRET_DIR"]
    return [n for n in (os.listdir(folder) if os.path.isdir(folder) else []) if n.startswith("run-")]


# ---- 넘기는 길 넷 ------------------------------------------------------------------

def test_env_and_mask():
    with Takes({"X": VALUE}) as s:
        r = s.run("7", "X", "--", "printenv", "X")
    assert (r.returncode, r.stdout, r.stderr) == (0, "[가림: X]\n".encode(), b"")
    (path, head, form), = s.asked
    assert path == "/api/secret/take" and form == {"issue": "7", "name": "X", "cmd": "printenv"}
    assert head["X-Watchdog-Src"] == "cli:secret-run" and head["X-Watchdog-Token"] == "tok"


def test_env_variable_name_holds_the_real_value():
    with Takes({"DB_PW": VALUE}) as s:
        r = s.run("#7", "DB_PW", "--env", "PGPASSWORD", "--", "sh", "-c",
                  'printf %s "$PGPASSWORD" | sha256sum; echo "$PGPASSWORD" >&2; echo "${DB_PW-없음}"')
    out = r.stdout.decode().splitlines()
    assert out == [f"{hashlib.sha256(VALUE.encode()).hexdigest()}  -", "없음"], r.stderr
    assert r.stderr == "[가림: DB_PW]\n".encode()


def test_several_names_set_one_variable_each():
    with Takes({"A": "FAKE-aaaa-1111", "B": "FAKE-bbbb-2222"}) as s:
        r = s.run("7", "A", "B", "--env", "--", "sh", "-c", 'echo "$A $B"; echo "$B$A" >&2')
    assert r.stdout == "[가림: A] [가림: B]\n".encode() and r.stderr == "[가림: B][가림: A]\n".encode()


def test_only_the_first_word_of_the_command_is_sent():
    with Takes({"X": VALUE}) as s:
        s.run("7", "X", "--", "/bin/sh", "-c", "exit 0", "FAKE-arg")
        s.run("7", "X", "--", "true", "FAKE-arg")
    assert [form["cmd"] for _p, _h, form in s.asked] == ["sh", "true"]


def test_parent_stdin_is_inherited():
    with Takes({"X": VALUE}) as s:
        r = s.run("7", "X", "--", "cat", input=b"from-parent\n")
    assert r.stdout == b"from-parent\n"


def test_stdin_exact_bytes():
    with Takes({"X": VALUE}) as s:
        r = s.run("7", "X", "--stdin", "--", "sha256sum", input=b"ignored")
    assert r.stdout.decode().split()[0] == hashlib.sha256(VALUE.encode()).hexdigest() and r.returncode == 0


@pytest.mark.parametrize("cmd", [["true"], ["sh", "-c", "exec 0<&-; sleep 0.3"]])
def test_stdin_child_closes_early(cmd):
    with Takes({"X": "FAKE-" + "y" * 8000}) as s:
        r = s.run("7", "X", "--stdin", "--", *cmd)
    assert (r.returncode, r.stderr) == (0, b"")


def test_file_mode_and_removed():
    with Takes({"X": VALUE}) as s:
        r = s.run("7", "X", "--file", "KEYFILE", "--", "sh", "-c",
                  'stat -c %a "$KEYFILE"; sha256sum < "$KEYFILE"; cat "$KEYFILE"; echo; echo "$KEYFILE"')
    mode, digest, shown, path = r.stdout.decode().splitlines()
    assert (mode, digest.split()[0], shown) == ("600", hashlib.sha256(VALUE.encode()).hexdigest(), "[가림: X]"), r.stderr
    assert path.startswith(os.environ["WATCHDOG_SECRET_DIR"]) and not os.path.exists(path) and _left() == []


@pytest.mark.skipif(not shutil.which("ssh-keygen"), reason="ssh-keygen 이 없다")
def test_openssh_key_file_loads(tmp_path):
    key = tmp_path / "k"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "FAKE", "-f", str(key)], check=True)
    typed = key.read_text().rstrip("\n").replace("\n", "\r\n")      # 화면 칸에 붙인 꼴 — CRLF, 끝 줄바꿈 없음
    with Takes({"SSH_KEY": secretstore.clean(typed)}) as s:
        r = s.run("7", "SSH_KEY", "--file", "K", "--", "sh", "-c", 'ssh-keygen -y -f "$K"')
    assert r.returncode == 0, r.stderr
    assert r.stdout.decode().split()[:2] == (tmp_path / "k.pub").read_text().split()[:2]


ASK_ONE = ["--askpass", "--", "sh", "-c", '"$SSH_ASKPASS" "$1"', "sh"]


@pytest.mark.parametrize("prompt", [
    "Password for 'https://x': ", "Enter passphrase for key '/k': ", "user@h's password: ", "[sudo] u 의 암호: ",
    "비밀번호: ", "PASSWORD:", "Password for 'https://username1@h': ",
    "Enter passphrase for key '/srv/username/.ssh/id_ed25519': ", "username@h's password: ", "username1@h's password: "])
def test_askpass_answers_password_prompts(prompt):
    with Takes({"X": VALUE}) as s:
        r = s.run("7", "X", *ASK_ONE, prompt)
    assert (r.returncode, r.stdout) == (0, "[가림: X]".encode()), r.stderr
    assert _left() == []


@pytest.mark.parametrize("prompt", [
    "Username for 'https://x': ", "USERNAME (password login): ", "username: ", "Username for 'https://password.h': ",
    "The authenticity of host 'h' can't be established.\nAre you sure you want to continue connecting "
    "(yes/no/[fingerprint])? ",
    "The authenticity of host 'password.example' can't be established.\nAre you sure (yes/no/[fingerprint])? ", ""])
def test_askpass_refuses_other_prompts(prompt):
    with Takes({"X": VALUE}) as s:
        r = s.run("7", "X", *ASK_ONE, prompt)
    assert r.returncode == 1 and r.stdout == b""
    assert len(r.stderr.decode().splitlines()) == 1 and "FAKE" not in r.stderr.decode() and "가림" not in r.stderr.decode()


def test_askpass_wiring_and_odd_folder_name(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_SECRET_DIR", str(tmp_path / "a b'c $(x)"))
    with Takes({"X": VALUE}) as s:
        r = s.run("7", "X", "--askpass", "--", "sh", "-c",
                  'echo "$SSH_ASKPASS_REQUIRE"; test "$SSH_ASKPASS" = "$GIT_ASKPASS" && test "$SSH_ASKPASS" = "$SUDO_ASKPASS"'
                  ' && echo same; grep -c FAKE "$SSH_ASKPASS"; "$GIT_ASKPASS" "Password:" | sha256sum')
    lines = r.stdout.decode().splitlines()
    assert lines == ["force", "same", "0", f"{hashlib.sha256(VALUE.encode()).hexdigest()}  -"], r.stderr
    assert _left() == []


# ---- 바뀌어 찍히는 꼴(진짜 도구) ---------------------------------------------------

ODD = "FAKE-p@ss!w$rd'(1)*<&>/+ z"


@pytest.mark.skipif(not shutil.which("bash"), reason="bash 가 없다")
def test_bash_trace_is_masked():
    with Takes({"X": ODD}) as s:
        r = s.run("7", "X", "--", "bash", "-x", "-c", ': "$X"')
    assert (r.returncode, r.stderr) == (0, "+ : '[가림: X]'\n".encode())


@pytest.mark.skipif(not shutil.which("node"), reason="node 가 없다")
def test_node_encodings_are_masked():
    js = ('const v = process.env.X; console.log(encodeURIComponent(v)); console.log(encodeURI(v) === v);'
          'console.log(new URLSearchParams({p: v}).toString());'
          'fetch("http://u:" + encodeURIComponent(v) + "@127.0.0.1:1/").catch(e => console.log(e.message))')
    with Takes({"X": ODD}) as s:
        r = s.run("7", "X", "--", "node", "-e", js)
    lines = r.stdout.decode().splitlines()
    assert lines[:3] == ["[가림: X]", "false", "p=[가림: X]"] and "u:[가림: X]@127.0.0.1" in lines[3], r.stdout


def test_python_html_escape_is_masked():
    code = 'import html, os; v = os.environ["X"]; print(html.escape(v)); print(html.escape(v, quote=False))'
    with Takes({"X": ODD}) as s:
        r = s.run("7", "X", "--", sys.executable, "-c", code)
    assert r.stdout.decode().splitlines() == ["[가림: X]"] * 2, r.stdout


# ---- 적지 못한 출력 ----------------------------------------------------------------

full = pytest.mark.skipif(not os.path.exists("/dev/full"), reason="/dev/full 이 없다")


def _into(s, *args, **kw):
    kw.setdefault("stderr", subprocess.PIPE)
    kw.setdefault("stdout", subprocess.PIPE)
    return subprocess.run([sys.executable, RUN, *args], env=s.env, timeout=30, **kw)


@full
@pytest.mark.parametrize("script", ["seq 3", "printf FAKE-pw"])      # 뒤의 것은 마지막에 비울 때 적는 글
def test_failed_write_is_not_success(script):
    with Takes({"X": VALUE}) as s, open("/dev/full", "wb") as sink:
        r = _into(s, "7", "X", "--file", "K", "--", "sh", "-c", script, stdout=sink)
    err = r.stderr.decode()
    assert r.returncode == 125 and len(err.splitlines()) == 1 and "ENOSPC" in err and "FAKE" not in err, err
    assert _left() == []


@full
def test_failed_write_keeps_the_commands_own_failure():
    with Takes({"X": VALUE}) as s, open("/dev/full", "wb") as sink:
        r = _into(s, "7", "X", "--", "sh", "-c", "echo a; exit 3", stdout=sink)
    assert r.returncode == 3


@full
def test_failed_stderr_is_not_success():
    with Takes({"X": VALUE}) as s, open("/dev/full", "wb") as sink:
        ran = _into(s, "7", "X", "--", "sh", "-c", "echo a >&2", stderr=sink)
        refused = _into(s, "7", "NONE", "--", "true", stderr=sink)
        usage = _into(s, "7", stderr=sink)
    assert (ran.returncode, refused.returncode, usage.returncode) == (125, 125, 125)


def test_reader_already_gone_is_not_an_error():
    r_end, w_end = os.pipe()
    os.close(r_end)
    try:
        with Takes({"X": VALUE}) as s:
            r = _into(s, "7", "X", "--", "sh", "-c", "echo a", stdout=w_end)
    finally:
        os.close(w_end)
    assert (r.returncode, r.stderr) == (0, b"")


# ---- 값을 쓰기 전에 ----------------------------------------------------------------

@pytest.mark.parametrize("mode", [["--file", "K"], ["--askpass"]])
def test_workdir_failure_takes_nothing(tmp_path, monkeypatch, mode):
    (tmp_path / "file").write_text("")
    monkeypatch.setenv("WATCHDOG_SECRET_DIR", str(tmp_path / "file" / "sub"))
    with Takes({"X": VALUE}) as s:
        r = s.run("7", "X", *mode, "--", "true")
    assert r.returncode == 125 and s.asked == [], r.stderr


def test_refused_take_leaves_no_workdir():
    with Takes({}) as s:
        r = s.run("7", "NONE", "--file", "K", "--", "true")
    assert r.returncode == 125 and len(s.asked) == 1 and _left() == []


# ---- 종료·신호 ---------------------------------------------------------------------

def test_exit_codes():
    with Takes({"X": VALUE}) as s:
        assert s.run("7", "X", "--", "sh", "-c", "exit 3").returncode == 3
        assert s.run("7", "X", "--", "sh", "-c", "kill -TERM $$").returncode == 128 + signal.SIGTERM
        del s.asked[:]
        missing = s.run("7", "X", "--", "FAKE-no-such-command")
        assert missing.returncode == 127 and b"FAKE" not in missing.stderr
        assert s.asked == []                     # 못 띄울 명령에 한 번짜리 값을 쓰지 않는다
        refused = s.run("7", "NONE", "--", "true")
        assert refused.returncode == 125 and b"FAKE none" in refused.stderr and b"NONE" in refused.stderr


@pytest.mark.parametrize("args", [
    [], ["7", "X", "true"], ["7", "X", "--"], ["7", "--", "true"], ["x", "X", "--", "true"],
    ["7", "x", "--", "true"], ["7", "X", "--file", "--", "true"], ["7", "X", "--file", "a-b", "--", "true"],
    ["7", "X", "--env", "1A", "--", "true"], ["7", "X", "--stdin", "--askpass", "--", "true"],
    ["7", "A", "B", "--stdin", "--", "true"], ["7", "A", "B", "--askpass", "--", "true"],
    ["7", "A", "B", "--file", "F", "--", "true"], ["7", "A", "B", "--env", "V", "--", "true"],
    ["7", "X", "--FAKE-opt", "--", "true"], ["7", "FAKE-pasted-value", "--", "true"]])
def test_usage_errors_take_nothing(args):
    with Takes({"X": VALUE, "A": VALUE, "B": VALUE}) as s:
        r = s.run(*args)
    assert r.returncode == 125 and s.asked == [], r.stderr
    assert "usage: secret-run" in r.stderr.decode() and b"FAKE" not in r.stderr + r.stdout


def test_background_child_does_not_hang():
    with Takes({"X": VALUE}) as s:
        p = s.start("7", "X", "--", "sh", "-c", "sleep 20 & echo $!; echo done")
        pid = int(p.stdout.readline())
        try:
            assert p.stdout.readline() == b"done\n"
            start = time.monotonic()
            assert p.wait(timeout=15) == 0
            assert time.monotonic() - start < 3
        finally:
            os.kill(pid, signal.SIGKILL)
            p.communicate()


def test_forced_cut_drops_a_possible_part_of_the_value():
    """관을 붙든 자손 때문에 끝을 못 보고 끊을 때, 붙들고 있던 꼬리(값의 앞부분)는 내지 않는다. 그 앞의 글은 다 나간다."""
    with Takes({"X": VALUE}) as s:
        r = s.run("7", "X", "--", "sh", "-c", "head -c 200000 /dev/zero; printf FAKE-pw; sleep 20 & echo $! >&2")
    os.kill(int(r.stderr), signal.SIGKILL)
    assert r.returncode == 0 and r.stdout == b"\0" * 200000, (len(r.stdout), r.stdout[-16:])


def test_closed_reader_reaches_the_command():
    with Takes({"X": VALUE}) as s:
        p = s.start("7", "X", "--", "yes")
        try:
            assert p.stdout.readline() == b"y\n"
            p.stdout.close()
            assert p.wait(timeout=15) == 128 + signal.SIGPIPE
        finally:
            p.kill()
            p.stderr.close()


def _quit_default():
    signal.signal(signal.SIGQUIT, signal.SIG_DFL)      # 뒤에서 띄운 pytest 는 QUIT 을 무시한 채 물려준다


@pytest.mark.parametrize("name", ["TERM", "QUIT"])
def test_signal_is_forwarded_and_cleaned(name):
    signum = getattr(signal, "SIG" + name)
    with Takes({"X": VALUE}) as s:
        p = s.start("7", "X", "--file", "K", "--", "sh", "-c",
                    f'trap "echo got; exit 7" {name}; echo "$K"; while :; do sleep 0.05; done',
                    preexec_fn=_quit_default)
        try:
            path = p.stdout.readline().decode().strip()
            assert os.path.exists(path)
            p.send_signal(signum)
            out, err = p.communicate(timeout=15)
        finally:
            p.kill()
    assert (p.returncode, out, err) == (7, b"got\n", b"")
    assert not os.path.exists(path) and _left() == []


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGQUIT])
def test_signal_while_taking_leaves_without_traceback(signum):
    with Takes({"X": VALUE}, delay=2) as s:
        p = s.start("7", "X", "--file", "K", "--", "true", preexec_fn=_quit_default)
        end = time.monotonic() + 15
        while not s.asked and time.monotonic() < end:
            time.sleep(0.02)
        p.send_signal(signum)
        out, err = p.communicate(timeout=15)
    assert p.returncode == 128 + signum and b"Traceback" not in err and _left() == []


@pytest.mark.parametrize("body", [
    b'{"value": "FAKE-cut-off', b'{"value": "FAKE-lone-\\ud800"}', b'["FAKE-list"]', b'{"value": 5}',
    b'FAKE-not-json'])
def test_error_text_has_no_value(body):
    with Takes({"X": (200, body)}) as s:
        r = s.run("7", "X", "--file", "K", "--", "true")
    err = r.stderr.decode()
    assert r.returncode == 125 and r.stdout == b"" and _left() == []
    assert "FAKE" not in err and "Traceback" not in err and len(err.splitlines()) == 1, err


def test_console_unreachable():
    with Takes({}) as s:
        env = dict(s.env, WATCHDOG_OPS="http://127.0.0.1:1")
    r = subprocess.run([sys.executable, RUN, "7", "X", "--", "true"], capture_output=True, env=env, timeout=30)
    assert r.returncode == 125 and "닿지 못했다" in r.stderr.decode() and b"Traceback" not in r.stderr


def test_help():
    r = subprocess.run([sys.executable, RUN, "--help"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0
    for piece in ("--env", "--stdin", "--file", "--askpass", "MYSQL_PWD", "mysql -p$PW", "ps", "일부러 꺼내면 막지 못한다",
                  "/dev/tty", "(once)"):
        assert piece in r.stdout, piece


# ---- 꺼내는 라우트 ------------------------------------------------------------------

@pytest.fixture
def filled(monkeypatch):
    """값이 든 이슈 하나 → 이슈 번호."""
    monkeypatch.setattr(batch, "push_new_decision", lambda *a, **kw: None)
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **kw: ("", ""))
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = tracker.connect()
    tracker.set_src("web", "POST /secret")
    try:
        iid = tracker.create(conn, "비밀값 시험", size="S")
        assert secretask.fill(conn, secretask.ask(conn, iid, "DB_PW", "시험"), VALUE)[0] == 200
    finally:
        tracker.clear_src()
        conn.close()
    return iid


def _take(c, iid, *, token="tok", src="cli:secret-run", name="DB_PW"):
    head = {"Content-Type": "application/x-www-form-urlencoded"}
    if token:
        head["X-Watchdog-Token"] = token
    if src:
        head["X-Watchdog-Src"] = src
    body = urllib.parse.urlencode({"issue": iid, "name": name, "cmd": "psql"}).encode()
    return c.request("POST", "/api/secret/take", head, body)


def test_take_route_needs_cli_header_token_and_direct_path(filled, monkeypatch):
    with LiveConsole() as c:
        for kw in ({"token": ""}, {"token": "wrong"}, {"src": ""}, {"src": "cli:issue-log"}):
            code, head, body = _take(c, filled, **kw)
            assert code == 403 and VALUE not in body, kw
        with monkeypatch.context() as m:
            m.setattr(tlsserve, "relay_prefix", lambda h: "/c/x")
            code, head, body = _take(c, filled)
            assert code == 404 and VALUE not in body
        code, head, body = _take(c, filled)
        assert (code, json.loads(body)) == (200, {"value": VALUE})
        assert head["cache-control"] == "no-store" and head["content-type"].startswith("application/json")
        code, _h, body = _take(c, filled, name="NOPE")
        assert code == 404 and "issue-secret" in json.loads(body)["error"]
        for bad in ("x", "", "9" * 40):
            assert _take(c, bad)[0] == 400, bad


def test_take_value_not_in_ops_log(filled):
    with LiveConsole() as c:
        assert _take(c, filled)[0] == 200
        deadline = time.monotonic() + 5
        while not os.path.exists(console.OPS_LOG) and time.monotonic() < deadline:
            time.sleep(0.02)
        with open(console.OPS_LOG) as f:
            log = f.read()
    assert " POST /api/secret/take hdr_token=Y -> 200\n" in log and VALUE not in log and "DB_PW" not in log


def test_end_to_end_with_the_real_console(filled):
    with LiveConsole() as c:
        env = dict(os.environ, WATCHDOG_TOKEN="tok", WATCHDOG_OPS=c.base, no_proxy="127.0.0.1")
        r = subprocess.run([sys.executable, RUN, str(filled), "DB_PW", "--", "printenv", "DB_PW"],
                           capture_output=True, env=env, timeout=30)
    assert (r.returncode, r.stdout) == (0, "[가림: DB_PW]\n".encode()), r.stderr
