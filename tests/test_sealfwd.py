"""봉한 옛 번호로 친 CLI 쓰기 넘기기(이슈 #20080 작업 4) — 진짜 서버(`ServerProc`)를 상대로 개인 이슈를 올린 뒤
옛 번호 `POST /issues/<옛>/<뒤>` 가 CLI 출처일 때만 새 팀 번호로 가고, 응답 머리 `X-Watchdog-Forwarded` 가 그것을
알리는지, 화면 폼(web)은 넘기지 않는지, CLI 가 그 머리를 안내 한 줄로 찍는지 잰다."""
import urllib.parse

import pytest

import config
import console
import migrate
import sealfwd
import team_fixture
import teampromote
import tracker
from helpers import LiveConsole
from team_server import ServerProc
from test_teampromote import TOKEN, _console, _piled


@pytest.fixture
def srv(tmp_path):
    s = ServerProc(tmp_path)
    yield s
    s.close()


def _promoted(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv)
    old, _ = _piled(conn)
    new = teampromote.promote(conn, old)
    assert migrate.sealed_link(conn, old) == f"/issues/{new}"
    return conn, old, new


def test_forward_pure(tmp_path, monkeypatch, srv):
    conn, old, new = _promoted(tmp_path, monkeypatch, srv)
    try:
        assert sealfwd.forward(conn, f"/issues/{old}/log") == (f"/issues/{new}/log", old, new)
        assert sealfwd.forward(conn, f"/issues/{old}/session/kill") == (f"/issues/{new}/session/kill", old, new)
        assert sealfwd.forward(conn, f"/issues/{old}") is None                 # 이슈 자체의 POST 는 넘기지 않는다
        other = tracker.create(conn, "다른 일", size="S")
        assert sealfwd.forward(conn, f"/issues/{other}/log") is None           # 봉하지 않은 번호
        assert sealfwd.forward(conn, "/api/issues") is None
    finally:
        conn.close()


def test_forward_none_without_map_table():
    """합류했어도 대응표가 없는 DB — 넘기지 않는다(예외도 없다). 합류 전이면 대응표를 보지도 않는다."""
    conn = tracker.connect()
    try:
        assert sealfwd.forward(conn, "/issues/20001/log") is None
        team_fixture.joined(conn)
        conn.execute("DROP TABLE IF EXISTS migrate_map")
        conn.commit()
        assert sealfwd.forward(conn, "/issues/20001/log") is None
    finally:
        conn.close()


def _post_log(c, iid, text, *, cli):
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if cli:
        headers.update({"X-Watchdog-Src": "cli:issue-log", "X-Watchdog-Token": TOKEN})
    body = urllib.parse.urlencode({"token": TOKEN, "text": text}).encode()
    return c.request("POST", f"/issues/{iid}/log", headers=headers, body=body)


def _texts(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def test_forward_only_cli_and_sealed(tmp_path, monkeypatch, srv):
    conn, old, new = _promoted(tmp_path, monkeypatch, srv)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    try:
        with LiveConsole() as c:
            code, hdrs, _ = _post_log(c, old, "옛 번호로 친 줄", cli=True)
            assert code == 302
            assert hdrs.get(sealfwd.FORWARD_HEADER.lower()) == f"{old}>{new}"
            loc = hdrs.get("location", "")
            assert loc.startswith(f"/issues/{new}") and f"fwd={old}-{new}" in loc   # 따라가는 CLI 몫의 표식
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query)
            assert q["fwd"] == [f"{old}-{new}"]
            code, hdrs, _ = _post_log(c, old, "화면에서 친 줄", cli=False)
            assert sealfwd.FORWARD_HEADER.lower() not in hdrs
            assert "fwd=" not in hdrs.get("location", "")                          # 화면 폼엔 표식이 없다
            code, hdrs, _ = _post_log(c, new, "새 번호로 친 줄", cli=True)       # 봉하지 않은 번호는 그대로
            assert code == 302 and sealfwd.FORWARD_HEADER.lower() not in hdrs
            assert "fwd=" not in hdrs.get("location", "")
            code, hdrs, _ = c.request("GET", f"/issues/{old}", headers={"X-Watchdog-Src": "cli:issue-log"})
            assert sealfwd.FORWARD_HEADER.lower() not in hdrs                     # GET 은 넘기지 않는다
        assert "옛 번호로 친 줄" in _texts(conn, new)
        assert "옛 번호로 친 줄" not in _texts(conn, old)
        assert "화면에서 친 줄" not in _texts(conn, new)
    finally:
        conn.close()


def test_cli_request_prints_forward_note(capsys):
    config.cli_forward_note({"X-Watchdog-Forwarded": "20054>140"})
    err = capsys.readouterr().err
    assert "옛 #20054 → 팀 #140 로 넘겼다 — 앞으로 140 를 써라" in err
    config.cli_forward_note({})
    config.cli_forward_note(None)
    config.cli_forward_note({"X-Watchdog-Forwarded": "엉터리"})
    assert capsys.readouterr().err == ""


def test_cli_request_calls_note_on_response_and_http_error(monkeypatch, capsys):
    """`cli_request` 는 받은 응답과 `HTTPError` 둘 다의 머리를 본다 — 응답은 그대로 돌려주고 오류는 다시 던진다."""
    import email.message
    import io
    import urllib.error

    class _Resp:
        headers = {"X-Watchdog-Forwarded": "20054>140"}

    resp = _Resp()
    monkeypatch.setattr(config.urllib.request, "urlopen", lambda req, timeout=None, **kw: resp)
    assert config.cli_request("issue-log", "/issues/20054/log", data=b"", method="POST",
                              resolved=("t", "http://127.0.0.1:1")) is resp
    assert "옛 #20054 → 팀 #140" in capsys.readouterr().err

    msg = email.message.Message()
    msg["X-Watchdog-Forwarded"] = "20055>141"
    err = urllib.error.HTTPError("http://x/issues/20055/log", 422, "bad", msg, io.BytesIO(b"no"))

    def _raise(req, timeout=None, **kw):
        raise err
    monkeypatch.setattr(config.urllib.request, "urlopen", _raise)
    with pytest.raises(urllib.error.HTTPError) as ei:
        config.cli_request("issue-log", "/issues/20055/log", data=b"", method="POST",
                           resolved=("t", "http://127.0.0.1:1"))
    assert ei.value is err
    assert "옛 #20055 → 팀 #141" in capsys.readouterr().err


def test_cli_request_following_redirect_prints_once(tmp_path, monkeypatch, srv, capsys):
    """302 를 따라가는 진짜 `cli_request`(`urlopen`) — 리다이렉트 응답의 머리는 잃어도 최종 주소의 `fwd` 로 안내를 한 번 찍는다."""
    conn, old, new = _promoted(tmp_path, monkeypatch, srv)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    try:
        with LiveConsole() as c:
            data = urllib.parse.urlencode({"token": TOKEN, "text": "따라가는 줄"}).encode()
            with config.cli_request("issue-log", f"/issues/{old}/log", data=data, method="POST",
                                    resolved=(TOKEN, c.base)) as r:
                assert r.status == 200
        err = capsys.readouterr().err
        assert err.count(f"옛 #{old} → 팀 #{new} 로 넘겼다") == 1
        assert "따라가는 줄" in _texts(conn, new)
    finally:
        conn.close()


def test_cli_request_url_mark_not_doubled_with_header(monkeypatch, capsys):
    """머리와 주소 표식이 둘 다 있어도 한 번, 주소만 있어도 한 번, 꼴이 틀리면 안 찍는다."""
    class _Resp:
        def __init__(self, headers, url):
            self.headers, self._url = headers, url

        def geturl(self):
            return self._url

    for headers, url, want in (({"X-Watchdog-Forwarded": "20054>140"}, "http://h/issues/140?fwd=20054-140", 1),
                               ({}, "http://h/issues/140?back=x&fwd=20054-140#log", 1),
                               ({}, "http://h/issues/140?fwd=abc-140", 0),
                               ({}, "http://h/issues/140", 0)):
        resp = _Resp(headers, url)
        monkeypatch.setattr(config.urllib.request, "urlopen", lambda req, timeout=None, **kw: resp)
        assert config.cli_request("issue-log", "/issues/20054/log", data=b"", method="POST",
                                  resolved=("t", "http://127.0.0.1:1")) is resp
        assert capsys.readouterr().err.count("옛 #20054 → 팀 #140 로 넘겼다") == want, url


def test_forward_header_absent_on_refused_request(tmp_path, monkeypatch, srv):
    """토큰이 틀린 CLI 쓰기(403)는 넘김 머리를 싣지 않는다 — 인증 없는 요청이 봉한 번호 대응을 알아내지 못한다."""
    conn, old, new = _promoted(tmp_path, monkeypatch, srv)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    try:
        with LiveConsole() as c:
            headers = {"Content-Type": "application/x-www-form-urlencoded",
                       "X-Watchdog-Src": "cli:issue-log", "X-Watchdog-Token": "bad"}
            body = urllib.parse.urlencode({"token": "bad", "text": "몰래 친 줄"}).encode()
            code, hdrs, _ = c.request("POST", f"/issues/{old}/log", headers=headers, body=body)
            assert code == 403
            assert sealfwd.FORWARD_HEADER.lower() not in hdrs
        assert "몰래 친 줄" not in _texts(conn, new)
    finally:
        conn.close()


def test_candidate_is_pure_path_shape():
    assert sealfwd.candidate("/issues/20001/log") and sealfwd.candidate("/issues/1/session/kill")
    assert not sealfwd.candidate("/issues/20001") and not sealfwd.candidate("/api/issues")
    assert not sealfwd.candidate("") and not sealfwd.candidate(None)
