"""`watchdog door` 와 `watchdog fetch`(이슈 #20757) — 문을 세운 진짜 콘솔에 자식 프로세스로 붙는다. 토큰은 토큰 파일로만 준다.

값을 견주는 단언은 먼저 `ok` 로 참·거짓을 만든 뒤 한다 — 실패 글에 값이 찍히지 않게."""
import http.server
import json
import os
import re
import runpy
import socket
import stat
import subprocess
import sys
import threading

import pytest

import config
import devdoor
import pccode
import tracker
from test_console_sock import BASE, console_at, home, needs_openssl, pki, worker  # noqa: F401 — 픽스처
from test_door_gate import FILE_TOKEN, _db, door, stand  # noqa: F401 — 픽스처

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run(name, *args, d=None, port=None, text=True, **env):
    """`d` 의 콘솔에 붙인다. `port` 만 주면 그 포트의 (없는) 콘솔이 이 PC 의 관제소다."""
    e = {k: v for k, v in os.environ.items() if k not in ("WATCHDOG_TOKEN", "WATCHDOG_OPS")}
    e.update(no_proxy="127.0.0.1", WATCHDOG_TRACKER_DB=tracker.DB_PATH, WATCHDOG_TOKEN_FILE=config.TOKEN_PATH)
    if d is not None:
        e.update(WATCHDOG_TOKEN_FILE=str(d.token_path), WATCHDOG_OPS=d.live.base)
    if port is not None:
        e.update(OPS_SVC_HOST="127.0.0.1", OPS_SVC_PORT=str(port))
    e.update(env)
    return subprocess.run([os.path.join(ROOT, "bin", "watchdog"), name, *args], capture_output=True, text=text, env=e, timeout=60, cwd=ROOT)


UNTURNED = f"{devdoor.UNTURNED} 바꾸려면: {devdoor.TURN_CMD}"


def _on():
    return _db(lambda c: tracker.setting_get(c, devdoor.SETTING)) == "1"


# ── door ────────────────────────────────────────────────────────────────────

def test_code_registers_a_browser(door):
    r = run("door", "code", d=door)
    assert r.returncode == 0, r.stderr
    code = re.search(r"^코드: ([0-9A-Z]{4}-[0-9A-Z]{4})$", r.stdout, re.M)
    assert code and "남은 시간: 5분" in r.stdout and re.search(r"^등록 주소: https?://\S+/device$", r.stdout, re.M)
    assert "\x1b" not in r.stdout                                           # 터미널이 아니면 QR 이 없다
    got = door.post("/device", {"code": code.group(1), "label": "폰"})
    assert got.code == 303


def test_terminal_qr_keeps_its_quiet_zone():
    mod = runpy.run_path(os.path.join(ROOT, "bin", "door"))
    lines = [re.sub(r"\x1b\[[0-9;]*m", "", ln) for ln in mod["_qr"]("https://h.example:8097/device#ABCDEFGH").splitlines()]
    wide = {len(ln) for ln in lines}
    assert len(wide) == 1 and abs(len(lines) * 2 - wide.pop()) <= 1
    assert not "".join(lines[:2] + lines[-2:]).strip() and all(ln.startswith("    ") and ln.endswith("    ") for ln in lines)


def test_on_is_refused_with_the_reason_until_a_device_is_used(stand):
    r = run("door", "on", d=stand)
    assert r.returncode == 1 and "등록한 기기가 없습니다" in r.stderr and not r.stdout and not _on()
    cookie = stand.register("타워 Chrome")
    stand.get("/issues", cookie=cookie)
    r = run("door", "on", d=stand)
    assert r.returncode == 0 and "watchdog door close" in r.stdout and _on()
    assert stand.get("/issues").code == 401
    s = run("door", "status", d=stand)
    assert s.returncode == 0 and s.stdout.splitlines() == ["문: 켜짐", "등록한 기기: 1대", UNTURNED] and UNTURNED in r.stdout
    rows = run("door", "list", d=stand).stdout.split("\t")
    assert rows[1] == "타워 Chrome"
    assert run("door", "off", rows[0], d=stand).returncode == 0 and stand.get("/issues", cookie=cookie).code == 401
    again = run("door", "off", rows[0], d=stand)
    assert again.returncode == 1 and "등록된 기기가 없다" in again.stderr
    assert run("door", "close", d=stand).returncode == 0
    assert stand.get("/issues").code == 200                                 # 도는 콘솔은 곧바로 따른다


def test_rotate_without_yes_only_tells(door):
    r = run("door", "rotate", d=door)
    assert r.returncode == 3 and "새로고침" in r.stdout and "~/.watchdog-token" in r.stdout and "--yes" in r.stdout
    ok = door.token_path.read_text(encoding="utf-8") == FILE_TOKEN + "\n"
    assert ok


def test_rotate_tells_what_a_person_has_to_do_and_no_value(door):
    r = run("door", "rotate", "--yes", d=door)
    new = door.token_path.read_text(encoding="utf-8").strip()
    assert r.returncode == 0, r.stderr
    ok = new != FILE_TOKEN and not any(v in r.stdout + r.stderr for v in (new, FILE_TOKEN))
    assert ok
    assert "새로고침" in r.stdout and "~/.watchdog-token" in r.stdout and "WATCHDOG_TOKEN" not in r.stdout
    told = run("door", "status", d=door)                                    # 명령은 부를 때마다 파일을 읽는다
    assert told.returncode == 0 and "토큰을 아직" not in told.stdout          # 바꾼 뒤에는 알림이 없다
    kept = _db(lambda c: tracker.setting_get(c, devdoor.TURNED))
    ok = bool(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", kept))
    assert ok                                                               # 때만 적는다
    stale = run("door", "status", d=door, WATCHDOG_TOKEN=FILE_TOKEN)
    assert stale.returncode == 1 and stale.stderr.startswith("door: ")


def test_rotate_that_could_not_note_it_still_says_it_turned(door, monkeypatch):
    """값은 이미 바뀌었다. 실패로 답하면 명령이 「옛 토큰이 산다」 고 말한다."""
    def boom(_conn):
        raise OSError("x")
    monkeypatch.setattr(devdoor, "mark_turned", boom)
    r = run("door", "rotate", "--yes", d=door)
    assert r.returncode == 0 and "토큰을 바꿨다" in r.stdout
    assert UNTURNED in run("door", "status", d=door).stdout


def test_rotate_that_failed_says_the_old_one_lives(door):
    aside = door.token_path.with_name("aside")
    door.token_path.rename(aside)
    door.token_path.symlink_to(aside)
    r = run("door", "rotate", "--yes", d=door)
    assert r.returncode == 1 and "심링크" in r.stderr and "바꾸지 않았다" in r.stderr and not r.stdout
    assert UNTURNED in run("door", "status", d=door).stdout


def test_pass_makes_a_login_file_a_browser_can_use(door, tmp_path):
    out = tmp_path / "state.json"
    r = run("door", "pass", "--out", str(out), d=door)
    assert r.returncode == 0, r.stderr
    [c] = json.loads(out.read_text())["cookies"]
    ok = c["value"] not in r.stdout + r.stderr
    assert ok and stat.S_IMODE(out.stat().st_mode) == 0o600
    assert (c["domain"], c["path"], c["httpOnly"], c["secure"], c["sameSite"]) == ("127.0.0.1", "/", True, False, "Lax")
    assert door.get("/issues", cookie=f"{c['name']}={c['value']}").code == 200
    lost = run("door", "pass", "--out", str(tmp_path / "none" / "x"), d=door)
    assert lost.returncode == 1 and "못 썼다" in lost.stderr


def test_without_a_console_only_status_and_close_work(door, tmp_path):
    port = _free_port()
    s = run("door", "status", port=port)
    assert s.returncode == 0 and "문: 켜짐" in s.stdout and "DB 에서 읽었다" in s.stderr and UNTURNED in s.stdout
    for args in (("code",), ("list",), ("on",), ("off", "1"), ("rotate", "--yes"), ("pass", "--out", str(tmp_path / "p"))):
        r = run("door", *args, port=port)
        assert r.returncode == 1 and "콘솔이 안 떠 있" in r.stderr and not r.stdout, args
        assert ("바꾸지 않았다" in r.stderr) == (args[0] == "rotate")
    assert not (tmp_path / "p").exists() and _on()
    r = run("door", "close", port=port)
    assert r.returncode == 0 and "2초" in r.stdout and not _on()


def test_direct_close_reaches_the_running_console(door, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(devdoor, "_clock", lambda: clock[0])
    assert door.get("/issues").code == 401
    assert run("door", "close", port=_free_port()).returncode == 0
    clock[0] += devdoor.CACHE_SEC
    assert door.get("/issues").code == 200


def test_close_works_when_the_token_file_is_broken(door):
    """토큰 파일이 깨지면 문도 명령도 다 닫힌다 — 되살리는 길은 DB 뿐이다."""
    door.token_path.write_text("", encoding="utf-8")
    port = door.port
    r = run("door", "close", port=port, WATCHDOG_TOKEN_FILE=str(door.token_path))
    assert r.returncode == 0 and "DB 에 적었다" in r.stdout and not _on()


def test_close_never_touches_the_db_of_another_console(door):
    """사본 콘솔을 부르다 못 닿았다. 운영의 문을 끄지 않는다."""
    r = run("door", "close", port=_free_port(), WATCHDOG_OPS=f"http://127.0.0.1:{_free_port()}")
    assert r.returncode == 1 and "WATCHDOG_OPS" in r.stderr and _on()


def test_no_db_is_made(tmp_path):
    r = run("door", "close", port=_free_port(), WATCHDOG_TRACKER_DB=str(tmp_path / "none.db"))
    assert r.returncode == 1 and "DB 를 열거나" in r.stderr and not (tmp_path / "none.db").exists()


def test_a_console_that_cannot_stand_has_no_door(stand, monkeypatch):
    monkeypatch.delenv("WATCHDOG_DOOR")
    monkeypatch.setattr(config, "CONSOLE_REDIRECT", "")
    monkeypatch.setattr(config, "CONSOLE_BIND", "127.0.0.1")
    r = run("door", "status", d=stand)
    assert r.returncode == 1 and "문이 없다" in r.stderr


# ── fetch ───────────────────────────────────────────────────────────────────

BYTES = bytes(range(256)) * 3000            # 줄바꿈도 글자도 아닌 바이트가 다 들었다


@pytest.fixture
def site():
    """꼴이 갖가지인 답을 내는 서버와, 넘어온 요청을 적는 바깥 서버."""
    away = []

    class Away(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            away.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("X-Watchdog-Token")))
            to = {"/away": f"http://127.0.0.1:{out.server_address[1]}/x", "/near": "/bin"}.get(self.path)
            if to:
                self.send_response(302)
                self.send_header("Location", to)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response({"/part": 206, "/none": 204}.get(self.path, 200))
            self.send_header("Content-Length", str(len(BYTES) + (9 if self.path == "/cut" else 0) if self.path != "/none" else 0))
            self.end_headers()
            if self.path != "/none":
                self.wfile.write(BYTES)

        def log_message(self, *a):
            pass
    seen = []
    out, srv = (http.server.ThreadingHTTPServer(("127.0.0.1", 0), h) for h in (Away, Site))
    for s in (out, srv):
        threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    env = {"WATCHDOG_OPS": f"http://127.0.0.1:{srv.server_address[1]}", "WATCHDOG_TOKEN": "fetch-test-token"}
    yield env, seen, away
    for s in (out, srv):
        s.shutdown()
        s.server_close()


@pytest.fixture
def box(tmp_path):
    d = tmp_path / "box"
    d.mkdir()
    return d


def test_fetch_keeps_every_byte(site, box):
    env, seen, _ = site
    out = box / "shot.png"
    out.write_bytes(b"old")
    r = run("fetch", "/issues/20757/file/12/small", "--out", str(out), **env)
    assert r.returncode == 0, r.stderr
    assert out.read_bytes() == BYTES and seen == [("/issues/20757/file/12/small", "fetch-test-token")] and os.listdir(box) == ["shot.png"]
    r = run("fetch", "/near", text=False, **env)
    assert r.returncode == 0 and r.stdout == BYTES                          # 표준 출력에도 바이트 그대로, 관제소 안의 302 는 따라간다
    assert run("fetch", "/파일 하나?q=a..b", "--out", os.devnull, **env).returncode == 0 and seen[-1][0].startswith("/%ED%8C%8C")


@pytest.mark.parametrize("path,word", [("/away", "관제소 밖"), ("/part", "HTTP 206"), ("/none", "HTTP 204"), ("/cut", "바이트만 왔다")])
def test_fetch_makes_no_file_unless_it_got_all_of_it(site, box, path, word):
    env, _, away = site
    (box / "had").write_bytes(b"old")
    for name in ("new", "had"):
        r = run("fetch", path, "--out", str(box / name), **env)
        assert r.returncode == 1 and word in r.stderr and not r.stdout
    assert os.listdir(box) == ["had"] and (box / "had").read_bytes() == b"old" and not away     # 토큰이 바깥으로 안 갔다


@pytest.mark.parametrize("path", ["https://evil.example/x", "//evil.example/x", "issues/1", "/a/../b", "/a/%2e%2e/b", "/a/%2E./b", "/a/..%2fb",
                                  "/a\\b", "/a\nb", ""])
def test_fetch_refuses_addresses_that_are_not_a_console_path(site, path):
    env, seen, _ = site
    r = run("fetch", path, **env)
    assert r.returncode == 2 and r.stderr.startswith("fetch: ") and not seen


def test_fetch_does_not_leave_the_refusal_as_a_file(door, tmp_path):
    out = tmp_path / "x"
    r = run("fetch", "/issues", "--out", str(out), d=door, WATCHDOG_TOKEN="wrong")
    assert r.returncode == 1 and "HTTP 401" in r.stderr and "<" not in r.stderr and not out.exists()
    r = run("fetch", "/issues", "--out", str(out), d=door)
    assert r.returncode == 0 and out.stat().st_size > 1000
    r = run("fetch", "/issues/1/file/99", "--out", str(tmp_path / "y"), d=door)
    assert r.returncode == 1 and "HTTP 404" in r.stderr and not (tmp_path / "y").exists()


def test_fetch_says_when_nobody_answers(tmp_path):
    r = run("fetch", "/issues", "--out", str(tmp_path / "x"), port=_free_port())
    assert r.returncode == 1 and "닿지 못했다" in r.stderr and not (tmp_path / "x").exists()


@needs_openssl
def test_fetch_goes_through_the_socket_on_a_worker(worker, pki, tmp_path):  # noqa: F811
    with console_at(worker, pki) as seen:
        r = run("fetch", "/go", WATCHDOG_OPS=BASE, WATCHDOG_TOKEN="fetch-test-token", WATCHDOG_HOME=str(worker), SSL_CERT_FILE=pki["ca"])
        assert r.returncode == 0 and json.loads(r.stdout)["ok"], r.stderr
        d = run("door", "close", WATCHDOG_OPS=BASE, WATCHDOG_TOKEN="x", WATCHDOG_HOME=str(worker), SSL_CERT_FILE=pki["ca"])
        assert d.returncode == 0
    assert [p for _, p, _ in seen] == ["/go", "/landed", "/api/door/close"]
    r = run("door", "close", port=_free_port(), WATCHDOG_TOKEN="x", WATCHDOG_HOME=str(worker))
    assert r.returncode == 1 and "작업자" in r.stderr


def test_both_commands_reach_the_worker():
    rows, _left = pccode.files(ROOT, ROOT)
    got = {r.name: r.exe for r in rows}
    assert got.get("bin/fetch") is True and got.get("bin/door") is True and "putfile.py" in got


@pytest.mark.parametrize("raw", ["SECRETVALUE1\nSECRETVALUE2\n", "토큰SECRETVALUE1\n", "SECRET VALUE1\n"])
def test_broken_token_file_is_named_not_printed(stand, tmp_path, raw):
    """꼴이 깨진 토큰 파일 — 값이 든 역추적을 안 내고, 잠긴 문은 그래도 꺼진다."""
    bad = tmp_path / "broken-token"
    bad.write_text(raw, encoding="utf-8")
    _db(lambda c: tracker.setting_set(c, devdoor.SETTING, "1"))
    port = _free_port()
    for args in (("fetch", "/x"), ("door", "list"), ("door", "rotate", "--yes")):
        r = run(*args, port=port, WATCHDOG_TOKEN_FILE=str(bad))
        ok = "VALUE1" not in r.stdout + r.stderr and "Traceback" not in r.stderr
        assert ok and r.returncode == 1 and "토큰의 꼴이 깨졌다" in r.stderr, args
    assert "바꾸지 않았다" in r.stderr and _on()
    r = run("door", "close", port=port, WATCHDOG_TOKEN_FILE=str(bad))
    ok = "VALUE1" not in r.stdout + r.stderr
    assert ok and r.returncode == 0 and tracker.DB_PATH in r.stdout and not _on()


def test_cut_answer_is_unknown_not_a_traceback(stand):
    class Cut(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"{")

        def log_message(self, *_a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), Cut)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        _db(lambda c: tracker.setting_set(c, devdoor.SETTING, "1"))
        r = run("door", "rotate", "--yes", port=srv.server_port)
        assert r.returncode == 1 and "바뀌었는지 모른다" in r.stderr and "Traceback" not in r.stderr
        r = run("door", "close", port=srv.server_port)
        assert r.returncode == 0 and not _on()
    finally:
        srv.shutdown()
        srv.server_close()
