"""TLS 바인드 규칙(이슈 #1050, 3단계 판 A — 계획 「TLS 규칙」).

| 바인드 | 인증서 | 결과 |
| 루프백 | 없음 | 평문으로 뜬다 |
| 루프백 | 있음 | 지금처럼 https 와 같은 포트 308 |
| 그 밖 | 있음 | 지금처럼 |
| 그 밖 | 없음 | 기동 거부(#732 의도 유지) |

루프백이어도 인증서가 **있는데** 못 실으면 거부한다 — 조용한 평문 폴백은 두지 않는다.
테스트 IP 는 루프백과 문서용 대역 192.0.2.0/24 만 쓴다.
"""
import http.server
import socket
import ssl
import threading
import urllib.request

import pytest

import tlsserve


class _Ok(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def _serve(ctx):
    srv = tlsserve.Server(("127.0.0.1", 0), _Ok, ssl_ctx=ctx)
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    return srv, t


def _stop(srv, t):
    srv.shutdown()
    srv.server_close()
    t.join(timeout=5)


def test_loopback_bind_without_cert_serves_plain(tmp_path):
    cert, key = str(tmp_path / "none.crt"), str(tmp_path / "none.key")
    for host in ("127.0.0.1", "localhost", "::1"):
        assert tlsserve.context_for_bind(host, cert, key, "console") is None, host
    srv, t = _serve(tlsserve.context_for_bind("127.0.0.1", cert, key, "console"))
    try:
        port = srv.server_address[1]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/issues", timeout=10) as r:
            assert r.status == 200 and r.read() == b"ok"
    finally:
        _stop(srv, t)


def test_public_bind_without_cert_refuses(tmp_path):
    cert, key = str(tmp_path / "none.crt"), str(tmp_path / "none.key")
    for host in ("192.0.2.1", "0.0.0.0", ""):
        with pytest.raises(SystemExit) as ei:
            tlsserve.context_for_bind(host, cert, key, "console")
        assert "TLS 인증서를 못 읽었다" in str(ei.value), host


def test_loopback_bind_with_broken_cert_refuses(tmp_path, tls_pki):
    broken = tmp_path / "broken.crt"
    broken.write_text("not a certificate\n", encoding="utf-8")
    with pytest.raises(SystemExit) as ei:
        tlsserve.context_for_bind("127.0.0.1", str(broken), tls_pki["key"], "console")
    assert "TLS 인증서를 못 읽었다" in str(ei.value)
    # 짝 안 맞는 키도 거부다.
    with pytest.raises(SystemExit):
        tlsserve.context_for_bind("127.0.0.1", tls_pki["cert"], tls_pki["other_key"], "console")


def test_loopback_bind_with_cert_keeps_tls(tls_pki):
    ctx = tlsserve.context_for_bind("127.0.0.1", tls_pki["cert"], tls_pki["key"], "console")
    assert isinstance(ctx, ssl.SSLContext)
    srv, t = _serve(ctx)
    try:
        port = srv.server_address[1]
        client = ssl.create_default_context(cafile=tls_pki["ca"])
        with urllib.request.urlopen(f"https://127.0.0.1:{port}/", timeout=10,
                                    context=client) as r:
            assert r.status == 200
        # 평문은 같은 포트에서 308 — 지금 그대로다.
        with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
            s.sendall(b"GET /issues HTTP/1.1\r\nHost: x\r\n\r\n")
            assert s.recv(64).startswith(b"HTTP/1.1 308")
    finally:
        _stop(srv, t)


def test_console_main_serves_plain_on_loopback_without_cert(monkeypatch, tmp_path, capsys):
    """`console.main` 이 바인드 규칙을 쓴다 — 루프백, 인증서 없음이면 미리보기와 콘솔 모두 ctx=None,
    기동 줄은 http."""
    import cache
    import config
    import console
    import hotkeys
    import plugin_registry
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "HOST", "127.0.0.1")
    monkeypatch.setattr(console, "PORT", 0)
    monkeypatch.setattr(config, "TLS_CERT", str(tmp_path / "none.crt"))
    monkeypatch.setattr(config, "TLS_KEY", str(tmp_path / "none.key"))
    for mod, name in ((cache, "sweep_tmp"), (cache, "sweep_old"), (hotkeys, "warm")):
        monkeypatch.setattr(mod, name, lambda *a, **k: None)
    monkeypatch.setattr(plugin_registry, "report", lambda *a, **k: None)
    seen = {}
    monkeypatch.setattr(console, "start_preview", lambda ctx=None: seen.__setitem__("preview", ctx))

    class _Srv:
        def __init__(self, addr, handler, ssl_ctx=None, log=None, redirect=""):
            seen["ctx"] = ssl_ctx

        def serve_forever(self):
            return None
    monkeypatch.setattr(console.tlsserve, "Server", _Srv)
    console.main()
    assert seen == {"preview": None, "ctx": None}
    assert "console on http://127.0.0.1:" in capsys.readouterr().out


def test_loopback_behind_a_front_door_never_starts_plain(tmp_path, monkeypatch):
    """직접 주소를 앞문이 가졌으면(`[console] redirect`) 루프백에 묶여도 밖에서 온다 — 인증서가 없으면 평문이 아니라 거부다(이슈 #20676)."""
    import sitecfg
    site = tmp_path / "site.toml"
    site.write_text('[console]\nredirect = "https://192.0.2.1:8097"\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    sitecfg.reset_for_tests()
    none = str(tmp_path / "none.crt")
    assert tlsserve.plain_bind("127.0.0.1", none) is False
    with pytest.raises(SystemExit, match="TLS 인증서"):
        tlsserve.context_for_bind("127.0.0.1", none, none, "console")
    monkeypatch.setenv("OPS_SVC_PORT", "8197")                          # 여분 포트의 사본 콘솔은 앞문이 없다
    assert tlsserve.plain_bind("127.0.0.1", none) is True
