"""팀 콘솔 P4(이슈 #1159) Task 13 — 실행기 설치(`bin/executor install`), 유닛, 주소·TLS 확인, 도커 도달.

설치는 진짜 홈을 건드리지 않는다. `bin/executor install` 은 하위 프로세스로 돌리고 `HOME` 을 임시 자리로, `PATH` 맨
앞에 가짜 `systemctl`·`loginctl`·`docker` 를 둔다(가짜 `systemctl` 은 받은 인자를 적고, `restart` 를 받으면 맥박
파일을 써서 데몬이 맥박 하나를 보낸 꼴을 만든다). 코드 트리는 작은 임시 git 저장소(`--src`)에서 푼다 — 발행
체크아웃의 `git archive HEAD` 와 같은 길을 작은 트리로 잰다. 콘솔은 루프백 가짜 콘솔이다."""
import http.server
import json
import os
import shutil
import ssl
import stat
import subprocess
import sys
import threading
import tomllib
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402
import executor  # noqa: E402
import units  # noqa: E402
from helpers import make_test_pki  # noqa: E402

WD = Path(__file__).resolve().parents[1]
BIN = WD / "bin" / "executor"
TEMPLATE = WD / "systemd" / "executor" / "watchdog-executor.service.in"
UNIT = "watchdog-executor.service"
CS_TEMPLATE = WD / "systemd" / "executor" / "watchdog-code-server.service.in"
CS_UNIT = "watchdog-code-server.service"


# ── 도우미 ────────────────────────────────────────────────────────────────

def _console_server(replies, seen, tls=None):
    class H(http.server.BaseHTTPRequestHandler):
        def _go(self):
            n = int(self.headers.get("Content-Length") or 0)
            seen.append((self.command, self.path, self.headers.get("X-Watchdog-Token"),
                         self.rfile.read(n).decode() if n else ""))
            code, body = replies.get(self.path.split("?")[0], (404, b"<html>not found</html>"))
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        do_GET = do_POST = _go

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    if tls:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(tls["cert"], tls["key"])
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def console():
    seen, replies = [], {}
    srv = _console_server(replies, seen)
    replies["/watchdog/api/executor/hello"] = (200, b'{"ok": true, "executor": "ex-a", "proto": 1}')
    yield {"base": f"http://127.0.0.1:{srv.server_address[1]}/watchdog", "seen": seen, "replies": replies}
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def healthz():
    """code-server `/healthz` 대역 — 200 을 낸다. `_install(..., env_extra=healthz)` 로 7단계 확인이 닿게 한다."""
    seen, replies = [], {"/healthz": (200, b'{"status":"alive"}')}
    srv = _console_server(replies, seen)
    yield {"WATCHDOG_TEST_CODE_SERVER_PROBE_URL": f"http://127.0.0.1:{srv.server_address[1]}/healthz",
           "WATCHDOG_TEST_CODE_SERVER_PROBE_SEC": "2"}
    srv.shutdown()
    srv.server_close()


def _git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                    *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def src(tmp_path):
    """작은 발행 체크아웃 — 저장소 뿌리 아래 `tools/wd` 가 관제소 트리다(경로 접두가 있는 체크아웃도 잰다)."""
    top = tmp_path / "pub"
    wd = top / "tools" / "wd"
    (wd / "bin").mkdir(parents=True)
    (wd / "systemd" / "executor").mkdir(parents=True)
    for name in ("watchdog", "executor", "subexec-claude-run"):
        p = wd / "bin" / name
        p.write_text("#!/bin/sh\nexit 0\n")
        p.chmod(0o755)
    shutil.copy(TEMPLATE, wd / "systemd" / "executor" / TEMPLATE.name)
    shutil.copy(CS_TEMPLATE, wd / "systemd" / "executor" / CS_TEMPLATE.name)
    (top / "README").write_text("뿌리 파일 — 설치 트리에 들어가면 안 된다\n")
    (wd / "uncommitted.txt").write_text("x")       # 커밋 안 한 파일은 설치 트리에 없다
    _git("init", "-q", cwd=top)
    _git("add", "README", "tools/wd/bin", "tools/wd/systemd", cwd=top)
    _git("commit", "-q", "-m", "init", cwd=top)
    return wd


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    (h / "fakebin").mkdir(parents=True)
    log = h / "calls.log"
    fakes = {
        # restart 를 받으면 새 데몬이 첫 맥박을 보낸 꼴로 마지막 맥박 파일을 1초 뒤에 쓴다(데몬은 hello 뒤에 첫
        # 맥박을 보낸다). `oldbeat` 표식이 있으면 그 전에 멈추는 옛 데몬의 맥박 하나를 곧바로 쓴다. `systemctl`
        # 표식(내용은 rc)이 있으면 그 rc 로 끝난다. `nosys` 표식이 있으면 systemd 가 없는 꼴(127).
        "systemctl": (f'echo "systemctl $*" >> "{log}"\n'
                      'beat() { mkdir -p "$HOME/.watchdog/executor"; '
                      'echo "$1" > "$HOME/.watchdog/executor/last-beat"; }\n'
                      'case " $* " in *" restart "*) if [ -e "$HOME/oldbeat" ]; then '
                      'beat 2026-10-20T11:59:59+09:00; fi; '
                      '(sleep 1; beat 2026-10-20T12:00:00+09:00) >/dev/null 2>&1 & ;; esac\n'),
        "loginctl": f'echo "loginctl $*" >> "{log}"\necho Linger=no\n',
        "docker": f'echo "docker $*" >> "{log}"\nexit 1\n',
        # code-server 설치 스크립트 받기(7단계). 기본은 폐쇄망 꼴(이름 못 풂, rc 6) — 시험이 밖으로 나가지 않는다.
        # `curl-ok` 표식이 있으면 `-o` 자리에 가짜 설치 스크립트(`fake-install.sh`)를 놓는다.
        "curl": (f'echo "curl $*" >> "{log}"\n'
                 'out=""; while [ $# -gt 0 ]; do [ "$1" = "-o" ] && out="$2"; shift; done\n'
                 'if [ -e "$HOME/curl-ok" ]; then cp "$HOME/fake-install.sh" "$out"; exit 0; fi\n'
                 'echo "curl: (6) Could not resolve host: code-server.dev" >&2\nexit 6\n'),
    }
    for name, body in fakes.items():
        p = h / "fakebin" / name
        p.write_text("#!/bin/sh\n" + body)
        p.chmod(0o755)
    # standalone 설치가 하는 일의 꼴 — 받은 인자를 적고 `~/.local/bin/code-server` 를 만든다.
    (h / "fake-install.sh").write_text(
        f'echo "install.sh $*" >> "{log}"\nmkdir -p "$HOME/.local/bin"\n'
        'printf \'#!/bin/sh\\nexit 0\\n\' > "$HOME/.local/bin/code-server"\n'
        'chmod +x "$HOME/.local/bin/code-server"\n')
    return h


def _install(home, *args, stdin="wde_tok\n", env_extra=None):
    env = {k: v for k, v in os.environ.items()
           if k not in ("WATCHDOG_SITE", "WATCHDOG_TOKEN", "WATCHDOG_OPS", "XDG_CONFIG_HOME")}
    # code-server 는 가짜 bin 자리에서만 찾는다 — 이 머신에 깔린 code-server(/usr/bin 등)를 시험이 쓰지 않게. 살아 있나
    # 묻기(/healthz)는 기본이 닫힌 포트·기다림 0 이다(이 머신에서 도는 진짜 code-server 에 닿지 않게). 닿는 경우는
    # `healthz` 가짜 서버를 `env_extra` 로 준다.
    env.update(HOME=str(home), PATH=f"{home / 'fakebin'}:{os.environ.get('PATH', '/usr/bin:/bin')}",
               PYTHONDONTWRITEBYTECODE="1", WATCHDOG_TEST_CODE_SERVER_PATH=str(home / "fakebin"),
               WATCHDOG_TEST_CODE_SERVER_PROBE_URL="http://127.0.0.1:9/healthz",
               WATCHDOG_TEST_CODE_SERVER_PROBE_SEC="0")
    env.update(env_extra or {})
    return subprocess.run([sys.executable, str(BIN), "install", *args], input=stdin, env=env,
                          capture_output=True, text=True, timeout=60)


def _calls(home):
    p = home / "calls.log"
    return p.read_text().splitlines() if p.exists() else []


def _files(root):
    return sorted(str(p.relative_to(root)) for p in Path(root).rglob("*"))


def _conf_path(home):
    return home / ".watchdog" / "executor.toml"


def _steps(out):
    """출력에서 단계 머리 줄(`<숫자> …`)의 숫자를 순서대로."""
    return [int(line.split()[0]) for line in out.splitlines() if line[:1].isdigit() and line[1:2] == " "]


# ── 설치 ──────────────────────────────────────────────────────────────────

def test_install_dry_run_plan(home, src, console):
    before = _files(home)
    p = _install(home, "--dry-run", "--console", console["base"], "--src", str(src), stdin="")
    assert p.returncode == 0, p.stderr
    assert _steps(p.stdout) == [1, 2, 3, 4, 5, 6, 7]
    assert str(home / ".local" / "share" / "watchdog-executor") in p.stdout
    assert "127.0.0.1:8443" in p.stdout and "server_url = http://127.0.0.1:8443" in p.stdout
    assert _files(home) == before                        # 아무것도 만들지 않는다
    assert console["seen"] == [] and _calls(home) == []  # hello 도 systemctl 도 없다


def test_install_writes_conf_0600(home, src, console):
    p = _install(home, "--yes", "--console", console["base"] + "/", "--src", str(src))
    assert p.returncode == 0, p.stdout + p.stderr
    assert _steps(p.stdout) == [1, 2, 3, 4, 5, 6, 7]
    assert "wde_tok" not in p.stdout + p.stderr          # 토큰을 화면에 찍지 않는다
    conf = _conf_path(home)
    assert stat.S_IMODE(conf.stat().st_mode) == 0o600
    got = config.executor_conf(str(conf))
    assert got["console"] == console["base"] and got["token"] == "wde_tok" and got["ca"] == ""
    assert got["max_sessions"] == 2 and got["allow_skip_perms"] is False and got["repos"] == {}
    # 1 코드 트리 — 체크아웃의 관제소 트리(커밋본)만
    tree = home / ".local" / "share" / "watchdog-executor"
    assert (tree / "bin" / "executor").is_file() and os.access(tree / "bin" / "executor", os.X_OK)
    assert not (tree / "README").exists() and not (tree / "uncommitted.txt").exists()
    # 2 watchdog 명령
    link = home / ".local" / "bin" / "watchdog"
    assert link.is_symlink() and os.readlink(link) == str(tree / "bin" / "watchdog")
    # 4 hello — 경로를 품은 주소 뒤에 잇고, 도커 칸을 싣는다
    hello = [s for s in console["seen"] if s[1] == "/watchdog/api/executor/hello"]
    assert hello and hello[0][2] == "wde_tok" and json.loads(hello[0][3])["docker"] is False
    # 5 유닛 — 렌더한 글 그대로, daemon-reload·enable·restart, 린저 안내
    unit = home / ".config" / "systemd" / "user" / UNIT
    text = unit.read_text()
    assert text == units.render_text(TEMPLATE.read_text(), {"EXEC_DIR": "%h/.local/share/watchdog-executor",
                                                            "PATH_ENV": ""})
    assert "ExecStart=%h/.local/share/watchdog-executor/bin/executor run\n" in text
    calls = [c for c in _calls(home) if c.startswith("systemctl")]
    assert calls == ["systemctl --user daemon-reload", f"systemctl --user enable {UNIT}",
                     f"systemctl --user restart {UNIT}"]
    assert any(c.startswith("loginctl show-user") and c.endswith("-p Linger") for c in _calls(home))
    # 7 code-server — 이 홈엔 없고 받기도 실패(폐쇄망 꼴) → 경고 한 줄, rc 0, 주소는 안 적는다
    assert "경고: code-server 를 못 갖췄다" in p.stdout and "Could not resolve host" in p.stdout
    assert "code" not in got
    assert "loginctl enable-linger" in p.stdout
    # 6 맥박
    assert "마지막 맥박 2026-10-20T12:00:00+09:00" in p.stdout
    assert "cc-<id8>" in p.stdout                        # 사람이 붙는 길 안내


def test_install_waits_for_first_beat(home, src, console):
    """6단계는 유닛을 띄운 뒤 맥박 파일이 새로 찍힐 때까지 기다린다(데몬은 hello 뒤 첫 맥박을 보낸다)."""
    p = _install(home, "--yes", "--console", console["base"], "--src", str(src))
    assert p.returncode == 0, p.stdout + p.stderr
    assert "마지막 맥박 2026-10-20T12:00:00+09:00" in p.stdout


def test_install_beat_check_ignores_old_daemon_beat(home, src, console):
    """갱신 설치에서 restart 로 멈추는 옛 데몬이 맥박 하나를 더 써도, 6단계는 그것을 새 데몬의 맥박으로 보지 않는다
    — 견주는 기준을 restart 뒤에 잰다."""
    (home / "oldbeat").write_text("")
    p = _install(home, "--yes", "--console", console["base"], "--src", str(src))
    assert p.returncode == 0, p.stdout + p.stderr
    assert "마지막 맥박 2026-10-20T12:00:00+09:00" in p.stdout
    assert "11:59:59" not in p.stdout


def test_install_keeps_other_keys(home, src, console):
    conf = _conf_path(home)
    conf.parent.mkdir(parents=True)
    conf.write_text('# 내 메모\nconsole = "https://old.example/watchdog"\ntoken = "wde_old"\nca = "~/ca.pem"\n'
                    'max_sessions = 5\nallow_skip_perms = true\nplugins = "~/plug"\n\n[repos]\nr1 = "~/git/r1"\n')
    conf.chmod(0o644)
    # ca 가 지정돼 있으면 TLS 는 그 파일 몫이다 — 여기 가짜 콘솔은 평문이라 hello 와 무관하다.
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src),
                 stdin="wde_new\n")
    assert p.returncode == 0, p.stdout + p.stderr
    text = conf.read_text()
    assert text.startswith("# 내 메모\n")
    got = tomllib.loads(text)
    assert got == {"console": console["base"], "token": "wde_new", "ca": "~/ca.pem", "max_sessions": 5,
                   "allow_skip_perms": True, "plugins": "~/plug", "repos": {"r1": "~/git/r1"}}
    assert stat.S_IMODE(conf.stat().st_mode) == 0o600
    assert _calls(home) == [c for c in _calls(home) if not c.startswith("systemctl")]   # --no-systemd


def test_reinstall_keeps_one_prev_and_token(home, src, console):
    assert _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src)).returncode == 0
    (home / ".local" / "share" / "watchdog-executor" / "marker").write_text("1")
    # 빈 입력이면 지금 토큰을 그대로 둔다(토큰은 발급 때 한 번만 보인다 — 갱신 설치가 다시 묻지 않게)
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src), stdin="\n")
    assert p.returncode == 0, p.stdout + p.stderr
    assert config.executor_conf(str(_conf_path(home)))["token"] == "wde_tok"
    share = home / ".local" / "share"
    assert (share / "watchdog-executor.prev" / "marker").exists()
    assert not (share / "watchdog-executor" / "marker").exists()
    assert _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src),
                    stdin="\n").returncode == 0
    assert sorted(p.name for p in share.iterdir()) == ["watchdog-executor", "watchdog-executor.prev"]


def test_install_without_token_refuses(home, src, console):
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src), stdin="\n")
    assert p.returncode != 0 and "토큰" in p.stderr
    assert not _conf_path(home).exists()


def test_install_keeps_personal_link(home, src, console, tmp_path):
    other = tmp_path / "personal" / "bin" / "watchdog"
    other.parent.mkdir(parents=True)
    other.write_text("#!/bin/sh\n")
    link = home / ".local" / "bin" / "watchdog"
    link.parent.mkdir(parents=True)
    link.symlink_to(other)
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src))
    assert p.returncode == 0, p.stdout + p.stderr
    assert os.readlink(link) == str(other)
    assert ("이미 개인 설치가 있다. 실행기 명령은 `~/.local/share/watchdog-executor/bin/executor` 로 친다"
            in p.stdout)


@pytest.mark.parametrize("case", ["tls", "401", "404", "html200", "json200"])
def test_hello_diagnosis(case, tmp_path, monkeypatch):
    """hello 한 번의 결과로 판정한다 — TLS 검증 실패·401·404·JSON 아님은 세 문구, JSON 200 은 통과."""
    monkeypatch.setattr(config, "EXECUTOR_CONF_PATH", str(tmp_path / "none.toml"))
    seen, replies = [], {}
    if case == "tls":
        (tmp_path / "pki").mkdir()
    tls = make_test_pki(tmp_path / "pki") if case == "tls" else None
    srv = _console_server(replies, seen, tls=tls)
    try:
        scheme = "https" if tls else "http"
        base = f"{scheme}://127.0.0.1:{srv.server_address[1]}/watchdog"
        hello = "/watchdog/api/executor/hello"
        replies[hello] = {"tls": (200, b"{}"), "401": (401, b'{"error":"x"}'), "404": (404, b"nope"),
                          "html200": (200, b"<html>login</html>"),
                          "json200": (200, b'{"ok": true, "executor": "ex-a"}')}[case]
        client = executor.Client({"console": base, "token": "wde_t", "ca": ""})
        rc, line = executor.hello_check(client, {"proto": 1})
    finally:
        srv.shutdown()
        srv.server_close()
    want = {"tls": executor.HELLO_TLS, "401": executor.HELLO_TOKEN, "404": executor.HELLO_PATH,
            "html200": executor.HELLO_PATH}
    if case == "json200":
        assert rc == 0 and json.loads(line)["executor"] == "ex-a"
    else:
        assert rc == (3 if case == "401" else 1) and line.startswith(want[case])
    assert executor.HELLO_TLS == "시스템 CA 가 이 주소의 인증서를 믿지 않는다 — `ca` 를 지정하거나 주소를 확인"
    assert executor.HELLO_TOKEN == "토큰이 틀렸거나 폐기됨"
    assert executor.HELLO_PATH == "콘솔 주소가 경로를 품는지 확인(예: …/watchdog)"


@pytest.mark.parametrize("case", ["missing", "notpem", "untrusted", "trusted"])
def test_hello_diagnosis_with_ca(case, tmp_path, monkeypatch):
    """`ca` 를 지정한 실행기 — 파일이 없거나 PEM 이 아니면 그 경로를 짚는 한 줄, 그 CA 가 인증서를 믿지 않으면
    「시스템 CA」가 아니라 그 `ca` 파일을 짚는 문구, 믿으면 통과."""
    monkeypatch.setattr(config, "EXECUTOR_CONF_PATH", str(tmp_path / "none.toml"))
    monkeypatch.setattr(executor, "docker_ok", lambda timeout=5: False)
    (tmp_path / "pki").mkdir()
    tls = make_test_pki(tmp_path / "pki")
    ca = {"missing": str(tmp_path / "nope.pem"), "notpem": str(tmp_path / "bad.pem"), "trusted": tls["ca"]}
    if case == "notpem":
        (tmp_path / "bad.pem").write_text("not a certificate\n")
    if case == "untrusted":
        (tmp_path / "pki2").mkdir()
        ca["untrusted"] = make_test_pki(tmp_path / "pki2")["ca"]
    seen, replies = [], {"/watchdog/api/executor/hello": (200, b'{"ok": true, "executor": "ex-a"}')}
    srv = _console_server(replies, seen, tls=tls)
    try:
        base = f"https://127.0.0.1:{srv.server_address[1]}/watchdog"
        rc, line = executor.hello_once({"console": base, "token": "wde_t", "ca": ca[case], "max_sessions": 1})
    finally:
        srv.shutdown()
        srv.server_close()
    if case == "trusted":
        assert rc == 0 and json.loads(line)["executor"] == "ex-a"
        return
    assert rc == 1 and ca[case] in line and "\n" not in line
    assert "시스템 CA" not in line
    if case == "untrusted":
        assert line.startswith(executor.HELLO_TLS_CA.format(ca=ca[case]))
    else:
        assert "못 읽는다" in line and seen == []


def test_conf_draft_defaults_match_config():
    """설치 초안의 기본값과 `config` 의 실행기 기본값은 한 벌이다 — 한쪽만 바뀌면 갈라진다."""
    draft = tomllib.loads(_cli().CONF_DRAFT)
    assert {k: v for k, v in draft.items() if k not in ("console", "token")} == config._EXECUTOR_DEFAULTS


@pytest.mark.parametrize("exc", [FileNotFoundError(2, "No such file or directory", "systemctl"),
                                 subprocess.TimeoutExpired(["systemctl"], 60)])
def test_systemctl_missing_or_hung_says_no_systemd(exc, monkeypatch):
    cli = _cli()

    def boom(*a, **kw):
        raise exc
    monkeypatch.setattr(cli.subprocess, "run", boom)
    with pytest.raises(cli._Stop) as e:
        cli._systemctl(["daemon-reload"])
    assert e.value.rc == 1 and "--no-systemd" in str(e.value) and "systemctl" in str(e.value)


def test_install_stops_on_hello_failure(home, src, console):
    console["replies"]["/watchdog/api/executor/hello"] = (404, b"<html>nope</html>")
    p = _install(home, "--yes", "--console", console["base"].rsplit("/watchdog", 1)[0], "--src", str(src))
    assert p.returncode == 1
    assert executor.HELLO_PATH in p.stdout + p.stderr
    assert not (home / ".config" / "systemd" / "user" / UNIT).exists()
    assert not [c for c in _calls(home) if c.startswith("systemctl")]
    # 판정이 쓰기보다 앞선다 — 첫 설치가 판정에서 멈추면 트리도 설정도 없다.
    assert not (home / ".local" / "share" / "watchdog-executor").exists()
    assert not _conf_path(home).exists()


def test_install_hello_401_exits_3(home, src, console):
    console["replies"]["/watchdog/api/executor/hello"] = (401, b'{"error":"x"}')
    p = _install(home, "--yes", "--console", console["base"], "--src", str(src))
    assert p.returncode == 3 and executor.HELLO_TOKEN in p.stdout + p.stderr


def _installed(home, src, console, token):
    """한 번 깐 홈 — 트리에 표식을 두고 (설정 바이트, 트리 표식 자리)를 준다."""
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src),
                 stdin=token + "\n")
    assert p.returncode == 0, p.stdout + p.stderr
    marker = home / ".local" / "share" / "watchdog-executor" / "marker"
    marker.write_text("old tree")
    return _conf_path(home).read_bytes(), marker


@pytest.mark.parametrize("case", ["wrong_token", "wrong_console"])
def test_update_install_failed_check_keeps_old(case, home, src, console):
    """갱신 설치의 판정(hello)은 새 토큰·주소로 쓰기 전에 친다. 실패하면 있던 설정(한 번만 보이는 옛 토큰)과
    트리는 바이트 그대로이고, 그렇다고 말한다."""
    conf_before, marker = _installed(home, src, console, "wde_good")
    if case == "wrong_token":
        console["replies"]["/watchdog/api/executor/hello"] = (401, b'{"error":"x"}')
        args, stdin, rc = ("--console", console["base"]), "wde_bad\n", 3
    else:
        args, stdin, rc = ("--console", console["base"].rsplit("/watchdog", 1)[0]), "\n", 1
    p = _install(home, "--yes", "--no-systemd", *args, "--src", str(src), stdin=stdin)
    assert p.returncode == rc, p.stdout + p.stderr
    assert _conf_path(home).read_bytes() == conf_before
    assert marker.read_text() == "old tree"
    assert not (home / ".local" / "share" / "watchdog-executor.prev").exists()
    assert "있던 설정" in p.stderr and "그대로" in p.stderr
    assert sorted(x.name for x in _conf_path(home).parent.iterdir() if x.name.startswith(".executor")) == []
    hello = [s for s in console["seen"] if s[1] == "/watchdog/api/executor/hello"]
    if case == "wrong_token":
        assert hello[-1][2] == "wde_bad"                 # 판정은 새 값으로 쳤다


@pytest.mark.parametrize("given", ["wdt_sessiontoken", "https://team.example/watchdog", "tok"])
def test_install_rejects_non_executor_token(given, home, src, console):
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src),
                 stdin=given + "\n")
    assert p.returncode != 0
    assert "wde_" in p.stderr and given not in p.stdout + p.stderr     # 입력을 되찍지 않는다
    assert not _conf_path(home).exists()
    assert not (home / ".local" / "share" / "watchdog-executor").exists()
    assert console["seen"] == []


def _ca_conf(home, ca, console_url):
    conf = _conf_path(home)
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(f'console = "{console_url}"\ntoken = "wde_good"\nca = "{ca}"\n')
    conf.chmod(0o600)
    return conf.read_bytes()


@pytest.mark.parametrize("case", ["missing", "notpem"])
def test_install_bad_ca_one_line(case, home, src):
    """`ca` 파일이 없거나 PEM 이 아니면 그 경로를 짚는 한 줄로 멈춘다 — traceback 없이, 아무것도 쓰지 않고."""
    if case == "notpem":
        (home / "ca.pem").write_text("not a certificate\n")
    url = "https://127.0.0.1:9/watchdog"
    before = _ca_conf(home, "~/ca.pem", url)
    p = _install(home, "--yes", "--no-systemd", "--console", url, "--src", str(src), stdin="\n")
    assert p.returncode == 1, p.stdout + p.stderr
    assert "Traceback" not in p.stderr
    assert str(home / "ca.pem") in p.stderr and "`ca`" in p.stderr
    assert _conf_path(home).read_bytes() == before
    assert not (home / ".local" / "share" / "watchdog-executor").exists()


# ── code-server(7단계, 이슈 #1246) ────────────────────────────────────────

def _cs_conf(home):
    return home / ".config" / "code-server" / "watchdog.yaml"


def _yaml(home):
    """watchdog.yaml 을 {키: 값} 으로(설치가 쓰는 꼴 — 한 줄에 `키: 값`, 글은 큰따옴표)."""
    out = {}
    for line in _cs_conf(home).read_text().splitlines():
        if line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        v = v.strip()
        out[k.strip()] = json.loads(v) if v.startswith('"') else v
    return out


def _fake_code_server(home):
    b = home / ".local" / "bin" / "code-server"
    b.parent.mkdir(parents=True, exist_ok=True)
    b.write_text("#!/bin/sh\nexit 0\n")
    b.chmod(0o755)
    return b


def test_code_server_reuses_existing_binary(home, src, console, healthz):
    """있던 바이너리(`~/.local/bin/code-server`)를 다시 쓴다 — 받지 않는다. 루프백 http, 비밀번호 인증, 0600 설정,
    유닛, restart 뒤 /healthz 확인, 실행기 설정 `[code] server_url`."""
    _fake_code_server(home)
    p = _install(home, "--yes", "--console", console["base"], "--src", str(src), env_extra=healthz)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "있던 것을 쓴다" in p.stdout and "경고" not in p.stdout and "살아 있다" in p.stdout
    assert not [c for c in _calls(home) if c.startswith(("curl", "install.sh"))]
    y = _yaml(home)
    assert y["bind-addr"] == "127.0.0.1:8443" and y["auth"] == "password" and y["cert"] == "false"
    assert len(y["password"]) >= 20
    assert stat.S_IMODE(_cs_conf(home).stat().st_mode) == 0o600
    assert not (home / ".config" / "code-server" / "config.yaml").exists()     # 사람이 쓰던 설정 자리는 안 건드린다
    unit = (home / ".config" / "systemd" / "user" / CS_UNIT).read_text()
    assert ("ExecStart=%h/.local/bin/code-server --config %h/.config/code-server/watchdog.yaml"
            in unit.splitlines())
    calls = [c for c in _calls(home) if c.startswith("systemctl")]
    assert calls[-3:] == ["systemctl --user daemon-reload", f"systemctl --user enable {CS_UNIT}",
                          f"systemctl --user restart {CS_UNIT}"]
    got = config.executor_conf(str(_conf_path(home)))
    assert got["code"] == {"server_url": "http://127.0.0.1:8443"}
    assert y["password"] not in p.stdout + p.stderr                         # 비밀번호를 화면에 찍지 않는다


def test_code_server_installs_standalone_when_missing(home, src, console):
    """없으면 공식 설치 스크립트를 받아 standalone 으로 `~/.local` 에 깐다(sudo 없이)."""
    (home / "curl-ok").write_text("")
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src))
    assert p.returncode == 0, p.stdout + p.stderr
    calls = _calls(home)
    assert any(c.startswith("curl ") and "https://code-server.dev/install.sh" in c for c in calls)
    assert f"install.sh --method=standalone --prefix={home / '.local'}" in calls
    assert (home / ".local" / "bin" / "code-server").exists() and "깔았다(standalone" in p.stdout
    assert f"{home / '.local' / 'bin' / 'code-server'} --config" in p.stdout     # --no-systemd 는 띄우는 명령만 안내
    assert not (home / ".config" / "systemd" / "user" / CS_UNIT).exists()
    assert config.executor_conf(str(_conf_path(home)))["code"]["server_url"] == "http://127.0.0.1:8443"


def test_code_server_failure_only_warns(home, src, console):
    """받기가 실패하면(폐쇄망) 경고 한 줄 — 실행기 설치는 rc 0 그대로이고, 주소·설정·유닛은 남기지 않는다."""
    p = _install(home, "--yes", "--console", console["base"], "--src", str(src))
    assert p.returncode == 0, p.stdout + p.stderr
    assert "경고: code-server 를 못 갖췄다" in p.stdout and "rc=6" in p.stdout
    assert "code" not in config.executor_conf(str(_conf_path(home)))
    assert not _cs_conf(home).exists()
    assert not (home / ".config" / "systemd" / "user" / CS_UNIT).exists()
    assert (home / ".config" / "systemd" / "user" / UNIT).exists()          # 실행기는 깔렸다


def test_code_server_systemctl_failure_only_warns(home, src, console):
    """유닛 켜기가 실패해도 경고 — 주소는 적지 않는다(안 뜬 code-server 주소를 콘솔에 올리지 않게)."""
    _fake_code_server(home)
    fake = home / "fakebin" / "systemctl"
    fake.write_text(fake.read_text().replace("#!/bin/sh\n", "#!/bin/sh\ncase \" $* \" in *code-server*) exit 5;; esac\n", 1))
    p = _install(home, "--yes", "--console", console["base"], "--src", str(src))
    assert p.returncode == 0, p.stdout + p.stderr
    assert "경고: code-server 를 못 갖췄다" in p.stdout and "rc=5" in p.stdout
    assert "code" not in config.executor_conf(str(_conf_path(home)))


def test_code_bind_is_https(home, src, console):
    """루프백 밖 바인드(`--code-bind`, VPN 주소)는 https(`cert: true`) — 평문 http 로는 webview 가 죽는다."""
    _fake_code_server(home)
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src),
                 "--code-bind", "192.0.2.5:9443")
    assert p.returncode == 0, p.stdout + p.stderr
    y = _yaml(home)
    assert y["bind-addr"] == "192.0.2.5:9443" and y["cert"] == "true"
    # 자체 서명은 바인드 주소로 — `localhost` 용이면 VPN 주소로 열 때 이름이 안 맞는다
    assert y["cert-host"] == "192.0.2.5"
    assert config.executor_conf(str(_conf_path(home)))["code"]["server_url"] == "https://192.0.2.5:9443"
    assert "자체 서명" in p.stdout and "--code-cert" in p.stdout


def test_code_url_overrides(home, src, console):
    _fake_code_server(home)
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src),
                 "--code-bind=192.0.2.5:9443", "--code-url=https://cs.example.test/me/")
    assert p.returncode == 0, p.stdout + p.stderr
    assert config.executor_conf(str(_conf_path(home)))["code"]["server_url"] == "https://cs.example.test/me/"


def test_code_port_and_password_kept_on_reinstall(home, src, console):
    """다시 설치하면 바인드는 새로 적고 비밀번호는 그대로 둔다(그 사람이 이미 브라우저에 저장했다)."""
    _fake_code_server(home)
    assert _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src)).returncode == 0
    first = _yaml(home)["password"]
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src), "--code-port", "9001",
                 stdin="\n")
    assert p.returncode == 0, p.stdout + p.stderr
    y = _yaml(home)
    assert y["password"] == first and y["bind-addr"] == "127.0.0.1:9001" and "비밀번호는 그대로" in p.stdout
    assert config.executor_conf(str(_conf_path(home)))["code"]["server_url"] == "http://127.0.0.1:9001"


def test_no_code_server_skips(home, src, console):
    _fake_code_server(home)
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src), "--no-code-server")
    assert p.returncode == 0, p.stdout + p.stderr
    assert _steps(p.stdout) == [1, 2, 3, 4, 5, 6, 7] and "건너뜀(--no-code-server)" in p.stdout
    assert not _cs_conf(home).exists() and "code" not in config.executor_conf(str(_conf_path(home)))
    assert not [c for c in _calls(home) if c.startswith("curl")]


@pytest.mark.parametrize("args", [
    ("--code-bind", "192.0.2.5"),                  # 포트 없음
    ("--code-bind", "https://192.0.2.5:9443"),     # 스킴은 안 받는다
    ("--code-bind", "192.0.2.5:70000"),
    ("--code-port", "x"),
    ("--code-port", "0"),
    ("--code-url", "javascript:alert(1)"),
    ("--code-url", "http://h/a b"),
    ("--code-port", "9001", "--code-bind", "192.0.2.5:9443"),
    ("--no-code-server", "--code-port", "9001"),
    ("--code-bind", "192.0.2.5:9443", "--code-cert", "/nonexistent/cs.crt", "--code-cert-key", "/nonexistent/cs.key"),
    ("--code-cert", "/nonexistent/cs.crt"),                       # 키 없이
    ("--code-bind", "0.0.0.0:8443"),                              # 모든 주소 — --code-url 없이
])
def test_bad_code_options_refused_before_any_write(home, src, console, args):
    before = _files(home)
    p = _install(home, "--yes", "--console", console["base"], "--src", str(src), *args)
    assert p.returncode == 2, p.stdout + p.stderr
    assert _files(home) == before and console["seen"] == [] and _calls(home) == []


def test_code_cert_uses_given_files(home, src, console, tmp_path):
    crt, key = tmp_path / "cs.crt", tmp_path / "cs.key"
    crt.write_text("c")
    key.write_text("k")
    _fake_code_server(home)
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src),
                 "--code-bind", "192.0.2.5:9443", "--code-cert", str(crt), "--code-cert-key", str(key))
    assert p.returncode == 0, p.stdout + p.stderr
    y = _yaml(home)
    assert y["cert"] == str(crt) and y["cert-key"] == str(key) and "cert-host" not in y
    assert config.executor_conf(str(_conf_path(home)))["code"]["server_url"] == "https://192.0.2.5:9443"
    assert "자체 서명" not in p.stdout


def test_wildcard_bind_needs_code_url(home, src, console):
    """모든 주소 바인드는 열 주소를 지을 수 없다 — `--code-url` 이 있어야 하고, 있으면 그 주소를 적는다."""
    _fake_code_server(home)
    for bind in ("0.0.0.0:8443", "[::]:8443"):
        p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src),
                     "--code-bind", bind)
        assert p.returncode == 2 and "--code-url" in p.stderr, p.stdout + p.stderr
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src),
                 "--code-bind", "0.0.0.0:8443", "--code-url", "https://cs.example.test")
    assert p.returncode == 0, p.stdout + p.stderr
    assert _yaml(home)["bind-addr"] == "0.0.0.0:8443"
    assert config.executor_conf(str(_conf_path(home)))["code"]["server_url"] == "https://cs.example.test"


def test_probe_failure_only_warns(home, src, console):
    """restart 뒤 /healthz 가 안 답하면 경고 — rc 0, 주소는 적는다(뜨는 데 느린 것일 수 있다)."""
    _fake_code_server(home)
    p = _install(home, "--yes", "--console", console["base"], "--src", str(src))
    assert p.returncode == 0, p.stdout + p.stderr
    assert "경고: http://127.0.0.1:9/healthz 가 답하지 않았다" in p.stdout
    assert config.executor_conf(str(_conf_path(home)))["code"]["server_url"] == "http://127.0.0.1:8443"


def test_probe_url_uses_bind(monkeypatch):
    cli = _cli()
    monkeypatch.delenv(cli.CS_TEST_PROBE_URL_ENV, raising=False)
    o = {"no_code": False, "code_port": "", "code_bind": "0.0.0.0:9443", "code_url": "https://cs.example.test",
         "code_cert": "", "code_cert_key": ""}
    assert cli._probe_url(cli._code_plan(o)) == "https://127.0.0.1:9443/healthz"
    o.update(code_bind="", code_url="", code_port="9001")
    assert cli._probe_url(cli._code_plan(o)) == "http://127.0.0.1:9001/healthz"


def test_unreadable_yaml_only_warns(home, src, console):
    """깨진(UTF-8 아닌) watchdog.yaml 은 경고 — traceback·rc 1 이 아니고, 비밀번호를 조용히 새로 만들지도 않는다."""
    _fake_code_server(home)
    _cs_conf(home).parent.mkdir(parents=True)
    _cs_conf(home).write_bytes(b"password: \xff\xfe\n")
    p = _install(home, "--yes", "--no-systemd", "--console", console["base"], "--src", str(src))
    assert p.returncode == 0, p.stdout + p.stderr
    assert "Traceback" not in p.stderr and "경고: code-server 를 못 갖췄다" in p.stdout and "UTF-8" in p.stdout
    assert _cs_conf(home).read_bytes() == b"password: \xff\xfe\n"
    assert "code" not in config.executor_conf(str(_conf_path(home)))


def test_code_step_folds_unexpected_errors(monkeypatch, tmp_path, capsys):
    """7단계의 예상 밖 예외(임시 폴더를 못 만듦 등)도 경고 한 줄로 접는다 — 실행기는 이미 깔렸다."""
    cli = _cli()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(cli, "_code_bin", lambda: "")

    def _no_tmp(*a, **kw):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(cli.tempfile, "TemporaryDirectory", _no_tmp)
    o = {"no_code": False, "code_port": "", "code_bind": "", "code_url": "", "code_cert": "", "code_cert_key": "",
         "no_systemd": True}
    cli._code_step(o, cli._code_plan(o), str(tmp_path), str(tmp_path / "executor.toml"))
    out = capsys.readouterr().out
    assert "경고: code-server 를 못 갖췄다" in out and "임시 폴더" in out
    # `_Soft` 로 다듬지 않은 예외도 접는다
    monkeypatch.setattr(cli, "_code_server", lambda *a: (_ for _ in ()).throw(PermissionError(13, "denied")))
    cli._code_step(o, cli._code_plan(o), str(tmp_path), str(tmp_path / "executor.toml"))
    assert "PermissionError" in capsys.readouterr().out


def test_code_server_unit_template_contract():
    text = units.render_text(CS_TEMPLATE.read_text(), {"CODE_SERVER_BIN": "%h/.local/bin/code-server"})
    lines = text.splitlines()
    assert "ExecStart=%h/.local/bin/code-server --config %h/.config/code-server/watchdog.yaml" in lines
    assert "Restart=on-failure" in lines and "WantedBy=default.target" in lines
    rsec = [ln for ln in lines if ln.startswith("RestartSec=")]
    assert rsec and int(rsec[0].split("=")[1]) >= 3


def test_conf_text_writes_code_section(tmp_path):
    """`[code] server_url` 은 다른 줄을 건드리지 않고 표 하나를 더하거나 고친다(`[repos]` 와 같은 줄 고치기)."""
    cli = _cli()
    conf = tmp_path / "executor.toml"
    conf.write_text('console = "https://h/watchdog"\ntoken = "wde_x"\n\n[repos]\nr = "/src/r"\n')
    cli.update_conf(str(conf), sect=("code", "server_url", "http://127.0.0.1:8443"))
    cli.update_conf(str(conf), sect=("code", "server_url", "https://192.0.2.5:9443"))
    cli.set_conf_repo(str(conf), "r2", "/src/r2")
    got = config.executor_conf(str(conf))
    assert got["code"] == {"server_url": "https://192.0.2.5:9443"}
    assert got["repos"] == {"r": "/src/r", "r2": "/src/r2"} and got["token"] == "wde_x"


# ── 유닛 ──────────────────────────────────────────────────────────────────

def test_unit_not_in_core_units():
    """실행기 유닛은 `units.py` 의 코어 목록(개인 콘솔 설치·배포가 까는 것)에 없다 — 실행기 설치만 깐다."""
    names = [name for _owner, name, _path in units.templates(plugins_dir=str(WD / "no-such-plugins"))]
    assert names and UNIT not in names and not any("executor" in n for n in names)


def test_executor_unit_path_prefers_local_bin():
    """실행기 유닛은 파이썬을 직접 부르지 않는다(`bin/*` 을 바로 부른다). 실행기 설정의 python 이 기본이면 PATH 줄이
    없고(개인 PATH 를 안 좁힌다), 기본이 아니면 `~/.local/bin` 을 앞세운 PATH 줄 하나가 든다(이슈 #1165, P7 A1)."""
    tpl = TEMPLATE.read_text()
    assert "/usr/bin/python3" not in tpl
    exec_dir = "%h/.local/share/watchdog-executor"
    base = units.render_text(tpl, {"EXEC_DIR": exec_dir, "PATH_ENV": units.path_env(config.DEFAULT_PYTHON)})
    assert "PATH=" not in base and "\n\n\n" not in base
    text = units.render_text(tpl, {"EXEC_DIR": exec_dir, "PATH_ENV": units.path_env("/usr/bin/python3.11")})
    lines = text.splitlines()
    assert lines.count("Environment=PATH=%h/.local/bin:/usr/bin:/bin") == 1
    assert lines[lines.index("[Service]") + 3] == "Environment=PATH=%h/.local/bin:/usr/bin:/bin"
    assert "ExecStart=%h/.local/share/watchdog-executor/bin/executor run" in lines
    assert text.replace(units.PATH_ENV_TEXT + "\n", "") == base


def test_unit_template_contract():
    text = units.render_text(TEMPLATE.read_text(), {"EXEC_DIR": "%h/.local/share/watchdog-executor",
                                                    "PATH_ENV": ""})
    lines = text.splitlines()
    for want in ("ExecStart=%h/.local/share/watchdog-executor/bin/executor run", "Restart=on-failure",
                 "RestartPreventExitStatus=3", "KillSignal=SIGTERM", "TimeoutStopSec=20",
                 "Environment=WATCHDOG_CLAUDE_WRAPPER=%h/.local/share/watchdog-executor/bin/subexec-claude-run",
                 "Environment=WATCHDOG_CLAUDE_RUN_SSH=local",
                 "Environment=WATCHDOG_SITE=%h/.watchdog/executor-site.toml"):
        assert want in lines, want
    # 재시작 간격이 기본(100ms)이면 시작 한도(10초에 5번)에 걸려 유닛이 아예 멈춘다.
    rsec = [ln for ln in lines if ln.startswith("RestartSec=")]
    assert rsec and int(rsec[0].split("=")[1]) >= 3


# ── 도커 도달 ─────────────────────────────────────────────────────────────

def _fake_docker(tmp_path, monkeypatch, body):
    d = tmp_path / "dbin"
    d.mkdir()
    p = d / "docker"
    p.write_text("#!/bin/sh\n" + body)
    p.chmod(0o755)
    monkeypatch.setenv("PATH", f"{d}:{os.environ.get('PATH', '')}")


def test_docker_ok_false_on_timeout(tmp_path, monkeypatch):
    _fake_docker(tmp_path, monkeypatch, "exec sleep 5\n")
    assert executor.docker_ok(timeout=0.3) is False


@pytest.mark.parametrize("body,want", [("exit 0\n", True), ("exit 1\n", False)])
def test_docker_ok_by_exit_code(tmp_path, monkeypatch, body, want):
    _fake_docker(tmp_path, monkeypatch, body)
    assert executor.docker_ok() is want


def test_docker_ok_false_when_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert executor.docker_ok() is False


def test_hello_body_carries_docker(monkeypatch):
    monkeypatch.setattr(executor, "docker_ok", lambda timeout=5: True)
    body = executor.Daemon({"max_sessions": 1}, client=object(), journal=object()).hello_body()
    assert body["docker"] is True


# ── executor repo 가 실행기 [repos] 에도 적는다 ─────────────────────────────

def test_set_repo_writes_executor_repos(tmp_path):
    cli = _cli()
    conf = tmp_path / "executor.toml"
    conf.write_text('console = "https://h/watchdog"\ntoken = "wde_x"\n# 끝 메모\n')
    cli.set_conf_repo(str(conf), "proj", "/src/name")
    cli.set_conf_repo(str(conf), "other-1", "/src/o")
    cli.set_conf_repo(str(conf), "proj", "/src/moved")
    got = config.executor_conf(str(conf))
    assert got["repos"] == {"proj": "/src/moved", "other-1": "/src/o"}
    assert (got["console"], got["token"]) == ("https://h/watchdog", "wde_x")
    assert "# 끝 메모" in conf.read_text() and stat.S_IMODE(conf.stat().st_mode) == 0o600


def _cli():
    import importlib.machinery
    import importlib.util
    spec = importlib.util.spec_from_loader("executor_cli", importlib.machinery.SourceFileLoader("executor_cli", str(BIN)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ── 무인 실행 승인(이슈 #1267 T7) ────────────────────────────────────────────

def _settings(d, data):
    d.mkdir(parents=True, exist_ok=True)
    (d / "settings.json").write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def test_skip_perm_prompt_ok_reads_claude_settings(monkeypatch, tmp_path):
    """그 머신 `~/.claude/settings.json` 의 `skipDangerousModePermissionPrompt` 가 참인가 — 못 읽으면 거짓."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    assert executor.skip_perm_prompt_ok() is False                      # 파일 없음
    for bad in ("{", "[1]", {"skipDangerousModePermissionPrompt": False}, {"skipDangerousModePermissionPrompt": "true"},
                {}):
        _settings(tmp_path / ".claude", bad)
        assert executor.skip_perm_prompt_ok() is False, bad
    _settings(tmp_path / ".claude", {"skipDangerousModePermissionPrompt": True, "x": 1})
    assert executor.skip_perm_prompt_ok() is True
    (tmp_path / ".claude" / "settings.json").chmod(0)
    if not os.access(tmp_path / ".claude" / "settings.json", os.R_OK):    # root 면 권한으로 못 막는다
        assert executor.skip_perm_prompt_ok() is False


def test_skip_perm_prompt_ok_follows_claude_config_dir(monkeypatch, tmp_path):
    """데몬 env 에 `CLAUDE_CONFIG_DIR` 가 있으면 띄우는 claude 가 그 자리를 읽는다 — 점검도 그 자리를 본다."""
    monkeypatch.setenv("HOME", str(tmp_path))
    _settings(tmp_path / ".claude", {"skipDangerousModePermissionPrompt": True})
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "other"))
    assert executor.skip_perm_prompt_ok() is False
    _settings(tmp_path / "other", {"skipDangerousModePermissionPrompt": True})
    assert executor.skip_perm_prompt_ok() is True


def test_hello_body_carries_skip_perm_prompt_ok(monkeypatch):
    monkeypatch.setattr(executor, "docker_ok", lambda timeout=5: False)
    for want in (True, False):
        monkeypatch.setattr(executor, "skip_perm_prompt_ok", lambda want=want: want)
        body = executor.Daemon({"max_sessions": 1}, client=object(), journal=object()).hello_body()
        assert body["skip_perm_prompt_ok"] is want


# ── 설치 한 명령: --repo·--default(이슈 #1267 T8) ───────────────────────────

REPO_REPLY = json.dumps({"repo_key": "proj", "base": "develop", "manifest_path": ".watchdog/repo.toml",
                         "verdict": "proj: 선언 깨짐 · 신뢰 아니오 — 시험"}).encode()


@pytest.fixture
def checkout(tmp_path):
    """묶을 저장소 체크아웃 — origin 이 등록 저장소(`owner/name`)를 가리킨다."""
    top = tmp_path / "work" / "name"
    top.mkdir(parents=True)
    _git("init", "-q", cwd=top)
    _git("remote", "add", "origin", "git@github.com:owner/name.git", cwd=top)
    return top


def _mark_restart_sees_repos(home):
    """가짜 systemctl 이 실행기 유닛 restart 때 설정에 `[repos]` 가 이미 적혔는지 남긴다(묶기가 데몬 시작보다 먼저인가)."""
    p = home / "fakebin" / "systemctl"
    body = p.read_text().replace("#!/bin/sh\n", "", 1)
    p.write_text("#!/bin/sh\n" f'case " $* " in *" restart {UNIT} "*) grep -q "^proj = " '
                 f'"$HOME/.watchdog/executor.toml" && echo "repos-before-restart" >> "{home / "calls.log"}";; esac\n'
                 + body)


def _posts(console, path):
    return [s for s in console["seen"] if s[0] == "POST" and s[1] == "/watchdog" + path]


def test_install_dry_run_lists_repo_and_default(home, src, console, checkout):
    before = _files(home)
    p = _install(home, "--dry-run", "--console", console["base"], "--src", str(src), "--repo", str(checkout),
                 "--default", "--no-code-server", stdin="")
    assert p.returncode == 0, p.stderr
    assert _steps(p.stdout) == [1, 2, 3, 4, 5, 6, 7]
    assert "4a 저장소 묶기" in p.stdout and str(checkout) in p.stdout and "/api/executor/repo" in p.stdout
    assert "4b 기본 실행기" in p.stdout and "/api/executor/default" in p.stdout
    assert p.stdout.index("4a ") < p.stdout.index("4b ") < p.stdout.index("\n5 ")
    assert _files(home) == before and console["seen"] == [] and _calls(home) == []


def test_install_without_repo_default_prints_no_extra_steps(home, src, console):
    p = _install(home, "--dry-run", "--console", console["base"], "--src", str(src), stdin="")
    assert p.returncode == 0 and "4a " not in p.stdout and "4b " not in p.stdout


def test_install_one_command_binds_repo_and_default(home, src, console, checkout):
    """`printf '%s' <토큰> | executor install … --repo <체크아웃> --default --yes` 한 줄 — 토큰 끝 줄바꿈 없이도 받고,
    묶기는 데몬이 뜨기 전에 `[repos]` 를 적어 다시 띄울 일이 없다."""
    console["replies"]["/watchdog/api/executor/repo"] = (200, REPO_REPLY)
    console["replies"]["/watchdog/api/executor/default"] = (200, b'{"ok": true, "executor": "ex-a"}')
    _mark_restart_sees_repos(home)
    p = _install(home, "--yes", "--console", console["base"], "--src", str(src), "--repo", str(checkout),
                 "--default", "--no-code-server", stdin="wde_tok")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "wde_tok" not in p.stdout + p.stderr
    assert config.executor_conf(str(_conf_path(home)))["repos"] == {"proj": str(checkout)}
    repo_posts = _posts(console, "/api/executor/repo")
    assert len(repo_posts) == 2 and all(s[2] == "wde_tok" for s in repo_posts)
    assert json.loads(repo_posts[0][3])["origin"] == "git@github.com:owner/name.git"
    assert [s[2] for s in _posts(console, "/api/executor/default")] == ["wde_tok"]
    assert "repos-before-restart" in _calls(home)
    assert "묶었다: proj" in p.stdout and "기본 실행기: ex-a" in p.stdout
    assert "다시 띄워야" not in p.stdout + p.stderr and "경고" not in p.stdout


def test_install_repo_not_checkout_stops_before_writing(home, src, console, tmp_path):
    before = _files(home)
    for args in (("--repo", str(tmp_path / "nope")),):
        p = _install(home, "--yes", "--console", console["base"], "--src", str(src), *args, "--no-code-server")
        assert p.returncode == 1 and "아무것도 쓰지 않았다" in p.stderr, p.stdout + p.stderr
    no_origin = tmp_path / "bare-ish"
    no_origin.mkdir()
    _git("init", "-q", cwd=no_origin)
    p = _install(home, "--yes", "--console", console["base"], "--src", str(src), "--repo", str(no_origin),
                 "--no-code-server")
    assert p.returncode == 1 and "origin" in p.stderr
    assert _files(home) == before and console["seen"] == []


def test_install_repo_default_failures_warn_and_keep_install(home, src, console, checkout):
    """묶기·기본 지정이 실패해도 설치는 남고 종료 코드는 0 — 그 걸음만 사유와 다시 칠 길을 경고로 찍는다."""
    console["replies"]["/watchdog/api/executor/repo"] = (404, b'{"error": "\\ub4f1\\ub85d\\ub418\\uc9c0 \\uc54a\\uc740 '
                                                               b'\\uc800\\uc7a5\\uc18c: owner/name"}')
    p = _install(home, "--yes", "--console", console["base"], "--src", str(src), "--repo", str(checkout),
                 "--default", "--no-code-server")
    assert p.returncode == 0, p.stdout + p.stderr
    assert _steps(p.stdout) == [1, 2, 3, 4, 5, 6, 7]
    assert "등록되지 않은 저장소" in p.stdout + p.stderr
    conf = config.executor_conf(str(_conf_path(home)))
    assert conf["token"] == "wde_tok" and conf["repos"] == {}
    assert any("restart" in c for c in _calls(home))                   # 유닛은 그대로 깔고 켰다
    tail = p.stdout[p.stdout.index("\n안내"):]
    assert "경고: 저장소 묶기" in tail and f"repo {checkout}" in tail
    assert "경고: 기본 실행기" in tail and "/setup" in tail


def test_install_repo_needs_value(home, src, console):
    p = _install(home, "--dry-run", "--console", console["base"], "--repo")
    assert p.returncode == 2


def test_install_default_409_warns_with_console_reason(home, src, console):
    """닿은 다른 기본이 있으면 콘솔이 409 로 거절한다 — 그 글을 그대로 경고에 싣고, 설치를 다시 치라고는 안 한다."""
    import executor_api
    reason = executor_api.DEFAULT_TAKEN.format(id="alice-desk")
    console["replies"]["/watchdog/api/executor/default"] = (409, json.dumps({"error": reason},
                                                                           ensure_ascii=False).encode())
    p = _install(home, "--yes", "--console", console["base"], "--src", str(src), "--default", "--no-code-server")
    assert p.returncode == 0, p.stdout + p.stderr
    tail = p.stdout[p.stdout.index("\n안내"):]
    line = next(x for x in tail.splitlines() if "경고: 기본 실행기" in x)
    assert reason in line
    assert "다시 친다" not in line and line.count("/setup") == 1


def test_install_yes_still_asks_token_on_terminal(home, src, console):
    """`--yes` 는 확인만 건너뛴다 — 표준입력이 터미널이면 토큰은 그 터미널에서 안 보이게(getpass) 묻는다. `/setup` 이
    보여 주는 설치 명령이 토큰을 싣지 않는(셸 기록에 안 남는) 까닭이다."""
    import fcntl
    import pty
    import termios
    import time
    master, slave = pty.openpty()
    env = {k: v for k, v in os.environ.items()
           if k not in ("WATCHDOG_SITE", "WATCHDOG_TOKEN", "WATCHDOG_OPS", "XDG_CONFIG_HOME")}
    env.update(HOME=str(home), PATH=f"{home / 'fakebin'}:{os.environ.get('PATH', '/usr/bin:/bin')}",
               PYTHONDONTWRITEBYTECODE="1", WATCHDOG_TEST_CODE_SERVER_PATH=str(home / "fakebin"))

    def _ctty():
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    proc = subprocess.Popen([sys.executable, str(BIN), "install", "--yes", "--no-systemd", "--no-code-server",
                             "--console", console["base"], "--src", str(src)],
                            stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, text=True,
                            start_new_session=True, preexec_fn=_ctty)
    os.close(slave)
    seen, deadline = b"", time.monotonic() + 20
    try:
        while "실행기 토큰".encode() not in seen and time.monotonic() < deadline:
            try:
                seen += os.read(master, 4096)
            except OSError:
                break
        assert "실행기 토큰".encode() in seen, seen
        assert b"[y/N]" not in seen                                  # 확인은 묻지 않았다
        os.write(master, b"wde_tty\n")
        out, err = proc.communicate(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()
        os.close(master)
    assert proc.returncode == 0, out + err
    assert config.executor_conf(str(_conf_path(home)))["token"] == "wde_tty"
    assert "wde_tty" not in out + err
