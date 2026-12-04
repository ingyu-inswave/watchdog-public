"""하위 프로세스 서버 도우미 자체를 잰다(이슈 #2294 판 C 작업 1) — 뜬다, 멈추면 포트가 닫힌다, 다시 띄워도 같은 DB 다."""
import socket
import urllib.error
import urllib.request

import pytest

import teamapi
from team_server import ServerProc, console_site


@pytest.fixture
def srv(tmp_path):
    s = ServerProc(tmp_path)
    yield s
    s.close()


def _port_open(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def test_server_proc_health_stop_start(srv):
    assert srv.epoch and set(srv.tokens) == {"alice", "bob"}
    code, me = srv._get("/me", srv.tokens["alice"])
    assert code == 200 and me["login"] == "alice" and me["ranges"]["issue"] == [101, 20_000]
    conn = srv.db()
    try:
        before = conn.execute("SELECT COUNT(*) FROM user").fetchone()[0]
        assert before >= 2
    finally:
        conn.close()
    epoch, port = srv.epoch, srv.port

    srv.stop()
    assert not _port_open(port)
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(srv.url + "/api/v1/health", timeout=2)

    srv.start()
    assert srv.port == port and srv.epoch == epoch                 # 같은 포트·같은 세대
    conn = srv.db()
    try:
        assert conn.execute("SELECT COUNT(*) FROM user").fetchone()[0] == before   # 같은 행
    finally:
        conn.close()


def test_server_proc_hang_and_resume(srv):
    srv.hang()
    with pytest.raises((urllib.error.URLError, TimeoutError, OSError)):
        urllib.request.urlopen(srv.url + "/api/v1/health", timeout=1)
    srv.resume()
    assert srv._get("/health")[0] == 200


def test_console_site_points_teamapi_at_the_server(srv, tmp_path, monkeypatch):
    token = console_site(tmp_path, monkeypatch, srv, who="bob")
    assert oct(token.stat().st_mode & 0o777) == "0o600"
    assert teamapi.url() == srv.url and teamapi.token_file() == str(token)
    code, body, _ = teamapi.call("GET", "/me")
    assert code == 200 and body["login"] == "bob" and body["epoch"] == srv.epoch
