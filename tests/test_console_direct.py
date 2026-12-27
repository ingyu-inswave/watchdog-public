"""직접 주소를 앞문(다른 PC)이 가진 관제소 PC(이슈 #20676 판 8) — 콘솔은 루프백에 묶이고, 이 PC 의 명령·훅·curl 은 묶인 자리로 잇는다.

직접 주소 `198.51.100.7` 은 문서용 대역이라 어디에도 없다. 답이 오면 묶인 자리에서 온 것이다."""
import contextlib
import http.server
import os
import shutil
import socket
import ssl
import subprocess
import threading
import urllib.error
import urllib.request

import pytest

import config
import coord
import owner
import preview
import tlsserve
from test_console_sock import BASE, TOKEN, _NoRedirect, bin_console, home, needs_openssl, pki  # noqa: F401 — 고정구

HOST = "198.51.100.7:8097"


@contextlib.contextmanager
def console_on_loopback(monkeypatch, pki, cert="console"):  # noqa: F811
    """진짜 `tlsserve.Server` 를 루프백에 띄우고 `config` 를 옮긴 관제소 PC 처럼 둔다 → 받은 요청의 목록."""
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def _answer(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append((self.command, self.path, self.headers.get("Host")))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")
        do_GET = do_POST = _answer

        def log_message(self, *a):
            pass
    monkeypatch.setattr(config, "CONSOLE_REDIRECT", BASE)
    srv = tlsserve.Server(("127.0.0.1", 0), H, ssl_ctx=tlsserve.make_context(pki[cert], pki["key"]), redirect=config.redirect_origin())
    monkeypatch.setattr(config, "CONSOLE_BIND", "127.0.0.1")
    monkeypatch.setattr(config, "CONSOLE_PORT", srv.server_address[1])
    monkeypatch.setattr(config, "OPS_SVC_BASE", BASE)
    monkeypatch.setattr(config, "LEGACY_OPS_BASES", ("http://" + HOST,))
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    t.start()
    try:
        yield seen
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(5)


@pytest.fixture
def hub(home, monkeypatch):  # noqa: F811
    owner.write(True, 3, "tower")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:9")          # 프록시로 새면 진다
    return home


@needs_openssl
def test_commands_reach_the_bound_place_with_the_original_name(hub, pki, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SSL_CERT_FILE", pki["ca"])
    with console_on_loopback(monkeypatch, pki) as seen:
        assert config.console_dial() == ("tcp", "127.0.0.1", config.CONSOLE_PORT)
        with config.cli_request("issue-log", "/x", data={"a": 1}) as r:
            assert r.read() == b"ok"
        url, headers, body = bin_console().build_request(BASE, "/run", [("a", "1")], TOKEN)
        assert bin_console().send(url, headers, body)[0] == 200
        with coord._console_open(urllib.request.Request(BASE + "/api/coord/deliver", data=b"", method="POST"), 5) as r:
            assert r.status == 200
        with config.console_opener(BASE).open("http://" + HOST + "/old", timeout=5) as r:       # 옛 http 링크 — 308 을 지나 같은 길로
            assert r.geturl() == BASE + "/old" and r.read() == b"ok"
        with pytest.raises(urllib.error.HTTPError) as e:
            config.console_opener(BASE, _NoRedirect).open("http://" + HOST + "/old", timeout=5)
        assert e.value.code == 308 and e.value.headers["Location"] == BASE + "/old"
        assert {h for _m, _p, h in seen} == {HOST} and [p for _m, p, _h in seen] == ["/x", "/run", "/api/coord/deliver", "/old"]


@needs_openssl
def test_the_certificate_is_checked_against_the_original_host(hub, pki, monkeypatch):  # noqa: F811
    """루프백의 이름이 든 인증서로는 안 된다 — 확인하는 이름은 직접 주소다."""
    monkeypatch.setenv("SSL_CERT_FILE", pki["ca"])
    with console_on_loopback(monkeypatch, pki, cert="cert") as seen:
        with pytest.raises(urllib.error.URLError, match="CERTIFICATE_VERIFY_FAILED"):
            config.cli_request("issue-log", "/x")
        with pytest.raises(ssl.SSLCertVerificationError):
            bin_console().send(BASE + "/x", {}, b"")
        assert seen == []


@needs_openssl
@pytest.mark.skipif(not shutil.which("curl"), reason="curl 이 없다")
def test_curl_line_works_in_a_shell(hub, pki, monkeypatch):  # noqa: F811
    with console_on_loopback(monkeypatch, pki) as seen:
        line = config.curl_cmd()
        assert line == f"curl --noproxy '*' --connect-to {HOST}:127.0.0.1:{config.CONSOLE_PORT}"
        ok = subprocess.run(["bash", "-c", f"{line} -s --cacert '{pki['ca']}' {BASE}/c"], capture_output=True, text=True, timeout=20)
        assert ok.stdout == "ok", ok.stderr
        bad = subprocess.run(["bash", "-c", f"{line} -s {BASE}/c"], capture_output=True, text=True, timeout=20)
        assert bad.returncode == 60 and len(seen) == 1                                          # 모르는 CA 는 그대로 거절이다


@needs_openssl
def test_what_is_not_this_console_goes_its_own_way(hub, pki, monkeypatch):  # noqa: F811
    with console_on_loopback(monkeypatch, pki):
        for url in ("https://127.0.0.1:8097", "https://198.51.100.7:8197", "https://198.51.100.7", "https://203.0.113.9:8097", "https://h:x", ""):
            assert config.console_dial(url) is None, url
        assert config.console_dial("http://" + HOST) is not None
        monkeypatch.setattr(config, "CONSOLE_BIND", "198.51.100.7")                              # 직접 주소에 묶였으면 주소 그대로다
        assert config.console_dial() is None


def test_a_worker_never_uses_the_bound_place(home, monkeypatch):  # noqa: F811
    """작업자에 이 값이 남아 있어도 제 루프백을 콘솔로 읽지 않는다."""
    owner.write(False, 3, "tower")
    monkeypatch.setattr(config, "CONSOLE_REDIRECT", BASE)
    monkeypatch.setattr(config, "OPS_SVC_BASE", BASE)
    assert config.console_dial() is None
    os.symlink("console.gone.sock", home / "run" / "console.sock")
    monkeypatch.setattr(config, "_site", lambda k, d=None: {"console.url": BASE}.get(k, d))
    assert config.console_dial() == ("unix", str(home / "run" / "console.sock"))


def test_a_console_that_is_down_says_so(hub, monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    for k, v in (("CONSOLE_REDIRECT", BASE), ("CONSOLE_BIND", "127.0.0.1"), ("CONSOLE_PORT", port), ("OPS_SVC_BASE", BASE)):
        monkeypatch.setattr(config, k, v)
    with pytest.raises(urllib.error.URLError, match=f"이 PC 의 콘솔이 안 받는다.*127.0.0.1:{port}"):
        config.cli_request("issue-log", "/x")


@needs_openssl
def test_the_preview_sends_plain_requests_to_its_own_port(hub, pki, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "CONSOLE_REDIRECT", BASE)
    srv = preview.serve_in_thread(port=0, host="127.0.0.1", ssl_ctx=tlsserve.make_context(pki["cert"], pki["key"]), redirect=config.redirect_origin(8100))
    try:
        with socket.create_connection(srv.server_address, 5) as s:
            s.sendall(b"GET /p/a HTTP/1.1\r\nHost: evil\r\n\r\n")
            assert b"Location: https://198.51.100.7:8100/p/a\r\n" in s.recv(4096)
    finally:
        srv.shutdown()
        srv.server_close()
