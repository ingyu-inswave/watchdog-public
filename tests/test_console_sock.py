"""작업자 PC 에서 관제소에 닿는 길(이슈 #20676 판 4) — `run/console.sock` 을 거친 요청, 제 이름, 붙이는 라우트의 `X-Watchdog-Pc`.

콘솔 주소 `198.51.100.7` 은 문서용 대역이라 어디에도 없다. 답이 오면 소켓으로 온 것이다."""
import builtins
import contextlib
import http.server
import importlib.machinery
import importlib.util
import json
import os
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request

import pytest

import claude_run
import config
import coord
import dispatch
import helpers
import mirror
import owner
import pcs
import sessguard
import tracker
import transcript
import wdhome
from helpers import LiveConsole, write_session
from test_mirror_read import Pc, far_row, issue

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "https://198.51.100.7:8097"
TOKEN = "s3cret-t0ken"
A = "aaaaaaaa-1111-4222-8333-944455556666"
B = "bbbbbbbb-1111-4222-8333-944455556666"
needs_openssl = pytest.mark.skipif(not shutil.which("openssl"), reason="임시 인증서에 openssl 이 필요하다")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    """`helpers.make_test_pki` 에 콘솔 주소를 담은 잎 하나를 더한 것. `cert` 는 127.0.0.1 의 것이라 이름이 다르다."""
    d = tmp_path_factory.mktemp("pki")
    got = helpers.make_test_pki(d)
    (d / "c.ext").write_text("subjectAltName=IP:198.51.100.7,DNS:console.test\nbasicConstraints=CA:FALSE\n"
                             "keyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\nauthorityKeyIdentifier=keyid\n")
    subprocess.run(["openssl", "x509", "-req", "-in", "leaf.csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-set_serial", "7", "-out", "c.crt",
                    "-days", "2", "-extfile", "c.ext"], cwd=d, check=True, capture_output=True)
    return {**got, "console": str(d / "c.crt")}


@pytest.fixture
def home(short_dir, monkeypatch):
    """상태 뿌리."""
    d = short_dir
    (d / "run").mkdir()
    monkeypatch.setenv("WATCHDOG_HOME", str(d))
    monkeypatch.setenv("WATCHDOG_OPS", BASE)
    monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setattr(coord, "OPS_SVC_BASE", BASE)
    for memo in (mirror._live, mirror._index, sessguard._JOBS, sessguard._TOLD, tracker.PC_WRITTEN):
        memo.clear()
    return d


@pytest.fixture
def worker(home):
    owner.write(False, 1, "tower")
    (home / "run" / "pc-name").write_text("w1\n")
    return home


@pytest.fixture
def dialed(monkeypatch):
    """직접 주소를 두드린 것들. 두드리면 「거절」이다."""
    got = []

    def dial(addr, *a, **kw):
        got.append(addr)
        raise ConnectionRefusedError(111, "Connection refused")
    monkeypatch.setattr(socket, "create_connection", dial)
    return got


class _Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    ctx = None

    def finish_request(self, request, client_address):
        if self.ctx is None:
            return super().finish_request(request, client_address)
        try:
            request = self.ctx.wrap_socket(request, server_side=True)
        except OSError:
            return None                             # 받는 쪽이 인증서를 물리쳤다
        with contextlib.closing(request):
            return super().finish_request(request, client_address)


@contextlib.contextmanager
def console_at(home, pki=None, cert="console"):
    """`run/console.sock` 뒤의 콘솔 — 다리처럼 이음마다 다른 이름의 소켓이고 `console.sock` 은 링크다. 받은 요청의 목록을 낸다."""
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def _answer(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append((self.command, self.path, dict(self.headers)))
            if self.path.startswith("/go"):
                self.send_response(302)
                self.send_header("Location", BASE + "/landed")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = json.dumps({"ok": True, "msg": "launched · x"}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        do_GET = do_POST = _answer

        def log_message(self, *a):
            pass
    real = home / "run" / "console.0123456789abcdef.sock"
    srv = _Server(str(real), H)
    if pki:
        srv.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        srv.ctx.load_cert_chain(pki[cert], pki["key"])
    os.symlink(real.name, home / "run" / "console.sock")
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    t.start()
    try:
        yield seen
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(5)
        os.unlink(home / "run" / "console.sock")
        os.unlink(real)


def bin_console():
    path = os.path.join(ROOT, "bin", "console")
    loader = importlib.machinery.SourceFileLoader("bin_console_sock", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("bin_console_sock", loader))
    loader.exec_module(mod)
    return mod


# ── 소켓을 거친 요청 ───────────────────────────────────────────────────────

@needs_openssl
def test_작업자는_소켓으로_가고_인증서는_원래_주소로_확인한다(worker, pki, dialed, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", pki["ca"])
    with console_at(worker, pki) as seen:
        with config.cli_request("issue-log", "/issues/7/log", data={"text": "가"}) as r:
            assert r.status == 200
        with config.console_opener("https://console.test:8097").open("https://console.test:8097/x", timeout=5) as r:      # 이름으로 적힌 주소
            assert r.status == 200
    (cmd, path, head), _ = seen
    assert (cmd, path, head["Host"], head["X-Watchdog-Token"], head["X-Watchdog-Pc"]) == (
        "POST", "/issues/7/log", "198.51.100.7:8097", TOKEN, "w1")
    assert dialed == []


@needs_openssl
def test_다른_이름의_인증서면_진다(worker, pki, dialed, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", pki["ca"])
    with console_at(worker, pki, cert="cert") as seen, pytest.raises(urllib.error.URLError) as e:
        config.cli_request("issue-log", "/x", data=b"")
    assert isinstance(e.value.reason, ssl.SSLCertVerificationError)
    assert seen == [] and dialed == []


@needs_openssl
def test_모르는_인증_기관이면_진다(worker, pki, dialed):
    with console_at(worker, pki) as seen, pytest.raises(urllib.error.URLError) as e:
        config.cli_request("issue-log", "/x", data=b"")
    assert isinstance(e.value.reason, ssl.SSLCertVerificationError)
    assert seen == [] and dialed == []


@needs_openssl
def test_302_는_처리기가_정한다(worker, pki, dialed, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", pki["ca"])
    with console_at(worker, pki) as seen:
        with config.cli_request("issue-log", "/go", data=b"") as r:         # 따라간다 — 간 곳도 소켓으로
            assert r.geturl() == BASE + "/landed"
        assert [s[:2] for s in seen] == [("POST", "/go"), ("GET", "/landed")]
        seen.clear()
        with pytest.raises(urllib.error.HTTPError) as e:
            config.cli_request("issue-new", "/go", data=b"", opener=_NoRedirect)
        assert (e.value.code, e.value.headers["Location"]) == (302, BASE + "/landed")
        assert len(seen) == 1
        status, loc, _body, _ctype = bin_console().send(BASE + "/go?a=1", {"X-Watchdog-Token": TOKEN}, b"token=x")
        assert (status, loc, seen[-1][:2]) == (302, BASE + "/landed", ("POST", "/go?a=1"))
    assert dialed == []


@needs_openssl
def test_환경의_프록시가_이_길을_못_가로챈다(worker, pki, dialed, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", pki["ca"])
    for k in ("https_proxy", "http_proxy", "all_proxy"):
        monkeypatch.setenv(k, "http://192.0.2.1:3128")
    with console_at(worker, pki) as seen:
        config.cli_request("notify", "/x").close()
    assert [s[1] for s in seen] == ["/x"] and dialed == []


def test_평문_콘솔도_소켓으로_간다(worker, dialed, monkeypatch):
    monkeypatch.setenv("WATCHDOG_OPS", "http://198.51.100.7:8097")
    with console_at(worker) as seen:
        config.cli_request("notify", "/x").close()
        assert bin_console().send("http://198.51.100.7:8097/y", {}, b"")[0] == 200
    assert [s[1] for s in seen] == ["/x", "/y"] and dialed == []


@needs_openssl
def test_조정자_부탁_둘도_소켓으로_간다(worker, pki, dialed, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", pki["ca"])
    monkeypatch.setattr(coord, "_console_token", lambda: TOKEN)
    monkeypatch.setattr(coord, "IN_CONSOLE", False)
    with console_at(worker, pki) as seen:
        assert helpers._REAL_COORD_POKE() is True
        assert helpers._REAL_COORD_CALL_VIA_CONSOLE(None, 7, who="배치", model="", effort="") == (True, "launched · x")
    assert [s[1].split("?")[0] for s in seen] == ["/api/coord/deliver", "/api/coord/call"] and dialed == []


@needs_openssl
def test_권한_훅도_소켓으로_간다(worker, pki, monkeypatch, tmp_path):
    monkeypatch.setenv("SSL_CERT_FILE", pki["ca"])
    monkeypatch.setenv("CLAUDE_JOB_DIR", str(tmp_path / "aaaaaaaa"))
    monkeypatch.setenv("WATCHDOG_TREE", ROOT)
    with console_at(worker, pki) as seen:
        subprocess.run([sys.executable, os.path.join(ROOT, "claude-plugin", "hooks", "perm-ask.py")], timeout=60, check=True,
                       input=json.dumps({"session_id": A, "tool_name": "Bash", "tool_input": {"command": "ls"}}).encode())
    assert [(s[0], s[1], s[2]["X-Watchdog-Pc"]) for s in seen] == [("POST", "/api/perm", "w1")]


# ── 소켓이 죽었거나 없을 때 ────────────────────────────────────────────────

def _dead(home, how):
    sock = home / "run" / "console.sock"
    if how == "끊긴 링크":
        os.symlink("console.0123456789abcdef.sock", sock)
        return
    with contextlib.closing(socket.socket(socket.AF_UNIX)) as s:
        s.bind(str(sock))                           # 듣는 프로세스가 없는 소켓 파일 — ssh 가 끊기면 이것이 남는다


@pytest.mark.parametrize("how", ["끊긴 링크", "남은 소켓"])
def test_소켓이_죽었으면_오류를_내고_직접_주소를_안_두드린다(worker, dialed, monkeypatch, how):
    _dead(worker, how)
    with pytest.raises(urllib.error.URLError) as e:
        config.cli_request("issue-log", "/x", data=b"")
    assert "console.sock" in str(e.value) and TOKEN not in "".join(traceback.format_exception(e.value))
    with pytest.raises(OSError, match="console.sock"):
        bin_console().send(BASE + "/x", {}, b"")
    monkeypatch.setattr(coord, "_console_token", lambda: TOKEN)
    ok, line = helpers._REAL_COORD_CALL_VIA_CONSOLE(None, 7, who="", model="", effort="")
    assert not ok and "console.sock" in line and TOKEN not in line
    assert dialed == []


def test_너머에서_끊으면_그렇게_말한다(worker, dialed):
    with contextlib.closing(socket.socket(socket.AF_UNIX)) as s:        # ssh 는 살았는데 관제소의 콘솔이 안 떠 있다
        s.bind(str(worker / "run" / "console.sock"))
        s.listen(1)
        t = threading.Thread(target=lambda: s.accept()[0].close(), daemon=True)
        t.start()
        with pytest.raises(urllib.error.URLError, match="너머의 관제소"):
            config.cli_request("issue-log", "/x", data=b"")
        t.join(5)
    assert dialed == []


def test_아직_다리가_없는_작업자는_지금_길로_가고_지면_까닭을_말한다(worker, dialed, monkeypatch, capsys):
    assert config.console_opener(BASE) is None
    with pytest.raises(urllib.error.URLError, match="관제소 PC 가 아니다.*console.sock"):
        config.cli_request("issue-log", "/x", data=b"")
    assert dialed == [("198.51.100.7", 8097)]
    mod = bin_console()
    with pytest.raises(SystemExit, match="관제소 PC 가 아니다.*console.sock"):
        mod.main(["console", "post", "/x"])
    monkeypatch.setattr(coord, "_console_token", lambda: TOKEN)
    assert "console.sock" in helpers._REAL_COORD_CALL_VIA_CONSOLE(None, 7, who="", model="", effort="")[1]


def test_시험용_사본_콘솔은_소켓으로_안_보낸다(worker, monkeypatch):
    """작업자에서 사본 콘솔을 띄워 `WATCHDOG_OPS` 로 부르는 시험이 운영 콘솔에 쓰면 안 된다. 루프백이 관제소의 주소면 보낸다."""
    _dead(worker, "끊긴 링크")
    monkeypatch.setattr(config, "_site", lambda k, d: BASE if k == "console.url" else d)
    assert config.console_opener("http://127.0.0.1:9123") is None
    assert config.console_opener("https://localhost:9123/watchdog") is None
    assert config.console_opener(BASE) is not None
    monkeypatch.setattr(config, "_site", lambda k, d: "http://127.0.0.1:8097" if k == "console.url" else d)
    assert config.console_opener("http://127.0.0.1:8097/watchdog") is not None
    assert config.console_opener("http://localhost:8097") is not None             # 루프백끼리는 적은 이름이 달라도 포트다
    assert config.console_opener("http://[::1]:8097") is not None
    assert config.console_opener("http://localhost:9123") is None


def test_관제소_이름에_다른_포트로_띄운_사본도_소켓으로_안_보낸다(worker, monkeypatch):
    """포트는 인증서에 안 들어가, 소켓을 거치면 운영 콘솔이 받는다."""
    _dead(worker, "끊긴 링크")
    monkeypatch.setattr(config, "_site", lambda k, d: BASE if k == "console.url" else d)
    assert config.console_opener("https://198.51.100.7:9123") is None
    assert config.console_opener("https://198.51.100.7") is None                  # 기본 포트 443 도 다른 포트다
    monkeypatch.setattr(config, "_site", lambda k, d: "https://console.test/watchdog" if k == "console.url" else d)
    assert config.console_opener("https://console.test:443") is not None
    assert config.console_opener("https://console.test/watchdog") is not None
    assert config.console_opener("https://console.test:8097") is None


# ── 관제소 PC ──────────────────────────────────────────────────────────────

def test_관제소_PC_는_남은_소켓과_이름을_안_본다(home, dialed, monkeypatch):
    _dead(home, "끊긴 링크")
    (home / "run" / "pc-name").write_text("w1\n")
    for back in (False, True):
        if back:                                    # 작업자였다가 관제소가 된 PC
            owner.write(True, 2, "w1")
        assert owner.pc_name() == ""
        assert config.console_opener(BASE) is None and config.console_conn(BASE, 3) is None
        assert config.cli_src_headers("issue-log") == {"X-Watchdog-Src": "cli:issue-log", "X-Watchdog-Session": ""}
        with pytest.raises(urllib.error.URLError) as e:
            config.cli_request("issue-log", "/x", data=b"")
        assert str(e.value) == "<urlopen error [Errno 111] Connection refused>"
    assert len(dialed) == 2


def test_관제소_PC_에서_느는_것은_stat_뿐이다(home, monkeypatch):
    touched = []
    with monkeypatch.context() as m:
        for mod, name in ((os, "stat"), (os, "lstat"), (os, "scandir"), (os, "listdir"), (builtins, "open")):
            def spy(p, *a, _real=getattr(mod, name), _n=name, **kw):
                touched.append((_n, str(p)))
                return _real(p, *a, **kw)
            m.setattr(mod, name, spy)
        config.console_opener(BASE)
        opened, touched[:] = list(touched), []
        config.cli_src_headers("issue-log")
    look = [("stat", str(home / "owner.json")), ("lstat", str(home / "owner.json"))]     # 없는 것과 끊긴 링크를 가른다
    assert opened == look and touched == look


def test_작업자_PC_에서_돌린_시험은_그_PC_의_다리와_이름을_안_쓴다(worker, monkeypatch):
    _dead(worker, "끊긴 링크")
    assert owner.pc_name() == "w1" and config.console_opener(BASE) is not None
    monkeypatch.setattr(wdhome, "default_root", lambda: str(worker))            # 그 뿌리가 운영의 뿌리다
    assert owner.pc_name() == "" and config.console_opener(BASE) is None and config.console_unlinked(BASE) == ""


# ── 제 이름 ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,want", [("w1\n", "w1"), ("lg", "lg"), ("", ""), ("W1", ""), ("w1\nw2", ""), ("../x", ""), ("a" * 25, ""),
                                       ("w1\r\nX-Evil: 1", ""), ("\udcff", "")])
def test_작업자의_이름은_등록된_PC_이름의_꼴만_받는다(home, text, want):
    owner.write(False, 1, "tower")
    assert owner.pc_name() == ""                    # 아직 안 적혔다
    (home / "run" / "pc-name").write_bytes(text.encode("utf-8", "surrogateescape"))
    assert owner.pc_name() == want
    assert config.cli_src_headers("issue-log").get("X-Watchdog-Pc", "") == want


def test_주인_파일을_못_읽으면_이름을_모른다(worker):
    (worker / "owner.json").write_text("{")
    assert owner.pc_name() == ""


@pytest.fixture
def mine(tmp_path, monkeypatch):
    """이 PC 의 산 세션과 기록을 더하는 함수."""
    monkeypatch.setattr(sessguard, "proc_start", {11: "100"}.get)

    def add(sid, live=True):
        p = tmp_path / "projects" / "-home-x" / f"{sid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{}\n")
        transcript._NAMES_MEMO.clear()
        if live:
            write_session(sessguard.root(), sid, pid=11)
    return add


@pytest.mark.parametrize("live", [True, False])
def test_작업자는_제_세션을_여기_것으로_읽는다(worker, conn, mine, live):
    iid = issue(conn, A, pc="w1")
    mine(A, live)
    assert not sessguard.has_far()
    issue(conn, B, pc="w2")                         # 다른 PC 의 세션이 뒤에 생겨도 알아본다
    assert sessguard.has_far()
    assert sessguard.elsewhere(A) == sessguard.elsewhere(bg=A[:8]) == sessguard.home_pc(A) == sessguard.lost_why("w1") == ""
    assert sessguard.elsewhere(B) == sessguard.home_pc(B) == "w2"
    assert sessguard.elsewhere_answer(A) is None
    assert sessguard.far_home(conn, iid) == ""
    assert sessguard.lost_hold(conn, iid, sessguard.registry_rows()) == ""
    assert sessguard.row_pc(A) == "w1" and sessguard.row_pc(B) == "w2"       # DB 의 칸에는 이름으로 적는다


def test_작업자에_남은_제_이름의_거울은_다른_PC_가_아니다(worker, conn, mine):
    Pc("w1").live(far_row(A), age=99)
    mine(A)
    assert not sessguard.has_far() and [r["bg"] for r in sessguard.registry_rows()] == [A[:8]]
    assert "pc" not in sessguard.registry_rows()[0]


def test_관제소_PC_는_이름이_남아도_다른_PC_로_읽는다(home, conn):
    (home / "run" / "pc-name").write_text("w1\n")
    issue(conn, A, pc="w1")
    assert sessguard.has_far() and sessguard.elsewhere(A) == sessguard.home_pc(A) == "w1"
    assert "w1" in sessguard.lost_why("w1") and sessguard.row_pc(A) == "w1"


# ── 붙이는 라우트 ──────────────────────────────────────────────────────────

@pytest.fixture
def attach(home, conn, monkeypatch):
    """`POST /issues/<번호>/attach` 를 진짜 라우트로 치고 `(코드, 그 세션 행의 pc 또는 None)` 을 낸다. w1·w2 와 이 PC(tower)가 등록돼 있다."""
    import auth
    import console
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(auth, "_read_token", lambda: TOKEN, raising=False)
    monkeypatch.setattr(dispatch, "agents", helpers._REAL_AGENTS)
    monkeypatch.setattr(dispatch, "_claude_agents", lambda: [])
    for name, ssh in (("w1", "w1"), ("w2", "w2"), ("tower", "local")):
        pcs.add(conn, pcs.validate({"name": name, "ssh": ssh, "slots": "1", "jobs": "session", "session_slots": "1", "on_mode": "always",
                                    "rank": "1"}), time.time())
    conn.commit()
    with LiveConsole() as lc:
        def post(sid, pc=None, caller=None):
            iid = tracker.create(conn, "일", size="M")
            conn.commit()
            head = {"X-Watchdog-Token": TOKEN, "X-Watchdog-Src": "cli:issue-attach", "X-Watchdog-Session": (caller or sid)[:8]}
            if pc is not None:
                head["X-Watchdog-Pc"] = pc
            code = lc.request("POST", f"/issues/{iid}/attach?bg={sid[:8]}", headers=head)[0]
            r = conn.execute("SELECT pc FROM issue_session WHERE issue_id=?", (iid,)).fetchone()
            return code, r and r["pc"]
        yield post


def test_거울에_아직_없는_세션은_머리의_PC_로_붙는다(attach):
    assert attach(A, "w1") == (200, "w1")


@pytest.mark.parametrize("pc", [None, "", "w9", "W1", "w1/x", "' OR 1=1", "tower"])
def test_등록되지_않은_이름은_없는_것과_같다(attach, pc):
    assert attach(A, pc) == (404, None)


def test_남의_세션을_붙일_때는_머리의_PC_를_안_쓴다(attach):
    assert attach(B, "w1", caller=A) == (404, None)


def test_세션_번호의_꼴이_아니면_스스로_댄_것이라도_안_붙인다(attach):
    assert attach("zzzzzzzz", "w1") == attach("abc", "w1") == (404, None)


def test_거울이_아는_세션은_거울의_PC_다(attach):
    Pc("w2").live(far_row(A))
    assert attach(A, "w1") == (200, "w2")


def test_관제소_PC_의_세션은_머리가_무엇이든_그대로다(attach, mine, monkeypatch):
    mine(A)
    monkeypatch.setattr(dispatch, "_claude_agents", lambda: [
        {"id": A[:8], "sid": A, "name": "", "kind": claude_run.BG_KIND, "cwd": "", "state": "working", "status": "", "pid": "11", "startedAt": ""}])
    assert attach(A, "w1") == (200, "")


def _console_row(conn, sid):
    """관제소 PC 의 것(빈 글)으로 적힌 끝난 세션의 행."""
    iid = tracker.create(conn, "옛 일", size="M")
    tracker.attach_session(conn, iid, sid[:8], {"sid": sid, "name": "", "started": ""}, origin="launch", pc="")
    conn.commit()


@pytest.mark.parametrize("trace", ["산 등록", "잡 폴더", "기록"])
def test_관제소_PC_에_흔적이_있는_끝난_세션은_머리의_PC_로_안_붙는다(attach, conn, mine, trace):
    _console_row(conn, A)
    if trace == "산 등록":                          # `claude agents` 는 못 봐도 등록부에는 있다
        write_session(sessguard.root(), A, pid=11)
    elif trace == "기록":
        mine(A, live=False)
    else:
        os.makedirs(os.path.join(claude_run.jobs_dir(), A[:8]))
    assert attach(A, "w1") == (404, None)
    assert tracker.pc_of_session(conn, bg=A[:8]) == ""


def test_빈_글의_행만_있고_흔적이_없으면_머리의_PC_로_붙는다(attach, conn):
    """거울이 늦으면 작업자의 세션도 빈 글로 적힌다 — DB 의 빈 글만으로는 안 물리친다."""
    _console_row(conn, A)
    assert attach(A, "w1") == (200, "w1")


def test_거울을_못_읽으면_머리로_채우지_않는다(attach, monkeypatch):
    def broken():
        raise mirror.Unreadable(5, "Input/output error", "mirror")
    monkeypatch.setattr(mirror, "pcs", broken)
    assert attach(A, "w1")[1] is None
