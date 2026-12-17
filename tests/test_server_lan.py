"""사내 주소(이슈 #20219 판 2) 서버 쪽 — 사내 출처, 중계 머리, 일회용 로그인 코드, 사내 로그인 화면."""
import html
import threading
import time
import urllib.parse

import pytest

import relayproto
import sitecfg

from relay_fixture import Client, RelayRun
from server import app, conf, conntoken, portal, relay, schema, webauth
from server_api_fixture import Api

LAN_IP = "192.0.2.143"
LAN_SITE = ('[console]\nurl = "https://dom.example/watchdog"\n'
            '[server]\nlan_url = "https://192.0.2.143/watchdog"\n')
DOMAIN_ONLY = '[console]\nurl = "https://dom.example/watchdog"\n'


def _site(tmp_path, monkeypatch, text):
    p = tmp_path / "server-site.toml"
    p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    return p


def test_lan_url_and_origin_for(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, LAN_SITE)
    assert conf.lan_url() == "https://192.0.2.143/watchdog"
    assert conf.lan_origin() == "https://192.0.2.143"
    for host in (LAN_IP, LAN_IP + ":443"):
        assert conf.is_lan_host(host) and conf.origin_for(host) == "https://192.0.2.143"
    for host in ("dom.example", "evil.example", LAN_IP + ":8443", "192.0.2.1430", "", None):
        assert not conf.is_lan_host(host) and conf.origin_for(host) == "https://dom.example"


def test_no_lan_url_means_public_only(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, DOMAIN_ONLY)
    assert conf.lan_url() == "" and conf.lan_origin() == ""
    assert not conf.is_lan_host(LAN_IP) and conf.origin_for(LAN_IP) == "https://dom.example"


@pytest.mark.parametrize("bad", ['"ftp://192.0.2.143"', '"https://user@192.0.2.143"',
                                 '"https://192.0.2.143/x?y=1"', "7"])
def test_bad_lan_url_refuses_to_start(tmp_path, monkeypatch, bad):
    _site(tmp_path, monkeypatch, f"[server]\nlan_url = {bad}\n")
    with pytest.raises(sitecfg.SiteError):
        app.start_problem()


# ── 중계 머리(작업 2) ─────────────────────────────────────────

@pytest.fixture
def lan_run(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, LAN_SITE)
    r = RelayRun(tmp_path)
    yield r
    r.close()


def _get(r, path, host, cookie=""):
    """사내·도메인 `Host` 를 실은 브라우저 요청 하나(주소창에서 연 꼴) → (상태, 응답, 본문)."""
    h = {"Host": host, "Sec-Fetch-Site": "none"}
    if cookie:
        h["Cookie"] = cookie
    return Client(r.port).get(path, headers=h)


def _seen_headers(r):
    """alice 의 허용·연결 콘솔을 세우고, 받은 요청 머리를 모은다."""
    seen = []

    def fn(c, sid, req):
        seen.append(req["headers"])
        c.respond(sid, 204)
    r.grant(r.alice, r.tid_a)
    r.console(r.tok_a).serve(fn)
    return seen


def test_101_carries_lan_url_only_when_set(lan_run, tmp_path, monkeypatch):
    r = lan_run
    r.grant(r.alice, r.tid_a)
    c = r.console(r.tok_a)
    assert c.status == 101 and c.headers[relayproto.H_LAN] == "https://192.0.2.143/watchdog"
    _site(tmp_path, monkeypatch, DOMAIN_ONLY)
    c2 = r.console(r.tok_a)
    assert c2.status == 101 and relayproto.H_LAN not in c2.headers


def test_health_does_not_name_the_lan(lan_run):
    st, _resp, body = _get(lan_run, "/api/v1/health", LAN_IP)
    assert st == 200 and LAN_IP not in body


def test_direct_header_is_kept_in_memory_only(lan_run):
    r = lan_run
    r.grant(r.alice, r.tid_a)
    r.console(r.tok_a, headers={relayproto.H_DIRECT: "https://198.51.100.8:8097"})
    assert relay.direct_url("alice") == "https://198.51.100.8:8097"
    assert "198.51.100.8" not in "\n".join(r.conn.iterdump())
    r.console(r.tok_a, headers={relayproto.H_DIRECT: "javascript:alert(1)"})   # 같은 토큰이 바꿨다 — 꼴이 틀리면 빈 값
    assert relay.direct_url("alice") == ""
    assert relay.direct_url("bob") is None                                      # 산 연결이 없다


@pytest.mark.parametrize("host,want", [(LAN_IP, "https://192.0.2.143"),
                                       ("dom.example", "https://dom.example"),
                                       ("evil.example", "https://dom.example")])
def test_each_request_carries_its_origin(lan_run, host, want):
    r = lan_run
    seen = _seen_headers(r)
    st, _resp, _b = Client(r.port, r.login(r.alice).cookie).get(
        "/c/alice/x", headers={"Host": host, "Sec-Fetch-Site": "none", relayproto.H_ORIGIN: "https://evil.example"})
    assert st == 204
    got = [[k, v] for k, v in seen[0] if k.lower().startswith("x-watchdog-relay-")]
    assert got == [[relayproto.H_ORIGIN, want]]          # 브라우저가 실은 값은 떼어지고 서버 값 하나


# ── 로그인 코드(작업 3) ───────────────────────────────────────

STATE = "s" * 43


def _api(r):
    return Api(r.port, {"alice": r.tok_a, "bob": r.tok_b})


def test_login_code_table_is_a_server_table():
    assert "login_code" in schema.TABLES


def test_login_code_needs_switch_grant_and_lan(lan_run):
    r, api = lan_run, _api(lan_run)
    code, _h, body = api.call("POST", "/login-code", {"state": STATE})
    assert (code, body["error"]) == (403, "relay_not_allowed")            # 허용 없는 토큰
    r.grant(r.alice, r.tid_a)
    _tid2, tok2 = conntoken.issue(r.conn, r.alice, "노트북")
    code, _h, body = api.call("POST", "/login-code", {"state": STATE}, token=tok2)
    assert (code, body["error"]) == (403, "relay_not_allowed")            # 허용은 다른 토큰에 있다
    assert api.call("POST", "/login-code", {"state": STATE}, token="")[0] == 401
    r.set_enabled(False)
    code, _h, body = api.call("POST", "/login-code", {"state": STATE})
    assert (code, body["error"]) == (403, "relay_off")
    r.set_enabled(True)
    code, h, body = api.call("POST", "/login-code", {"state": STATE})
    assert code == 200 and body["code"].startswith("wdl_") and body["expires_in"] == 60
    assert h.get("Cache-Control") == "no-store"
    dump = "\n".join(r.conn.iterdump())
    assert body["code"] not in dump and STATE not in dump                 # 해시만 둔다


@pytest.mark.parametrize("bad", [{"state": "short"}, {"state": "a b" * 20}, {"state": 7}, {},
                                 {"state": STATE, "op_id": "x"}])
def test_login_code_rejects_bad_body(lan_run, bad):
    lan_run.grant(lan_run.alice, lan_run.tid_a)
    assert _api(lan_run).call("POST", "/login-code", bad)[0] == 400


def test_login_code_refused_without_lan_url(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, DOMAIN_ONLY)
    r = RelayRun(tmp_path)
    try:
        r.grant(r.alice, r.tid_a)
        code, _h, body = _api(r).call("POST", "/login-code", {"state": STATE})
        assert (code, body["error"]) == (404, "lan_off")
    finally:
        r.close()


# ── 사내 로그인 화면과 /auth/code(작업 4) ─────────────────────

DIRECT = "https://198.51.100.8:8097"


def _cookie(resp, name):
    for k, v in resp.getheaders():
        if k.lower() == "set-cookie" and v.startswith(name + "="):
            return v.split(";", 1)[0]
    return ""


_BUTTON_TAIL = portal.LAN_BUTTON.format(login="")      # 아이디를 뺀 단추 글 — 단추가 섰는지만 본다


def _lan_page(r, nxt="/c/alice/issues"):
    st, resp, body = _get(r, "/login?next=" + urllib.parse.quote(nxt, safe=""), LAN_IP)
    return st, _cookie(resp, webauth.LAN_COOKIE).partition("=")[2], body, resp


def _issue(r, state=STATE):
    return _api(r).call("POST", "/login-code", {"state": state})[2]["code"]


def _redeem(r, code, state_cookie, host=LAN_IP, nxt="/c/alice/issues"):
    q = urllib.parse.urlencode({"code": code, "next": nxt})
    return _get(r, "/auth/code?" + q, host, cookie=f"{webauth.LAN_COOKIE}={state_cookie}" if state_cookie else "")


def test_lan_login_page_points_to_owner_console(lan_run):
    r = lan_run
    r.grant(r.alice, r.tid_a)
    r.console(r.tok_a, headers={relayproto.H_DIRECT: DIRECT})
    st, state, body, resp = _lan_page(r)
    assert st == 200 and webauth.STATE_RE.fullmatch(state)
    assert html.escape(portal.LAN_BUTTON.format(login="alice")) in body and "GitHub 로 로그인" not in body
    assert html.escape(portal.LAN_HOW.format(login="alice")) in body     # 누구 콘솔이고 누구로 로그인되는지 말한다
    assert "alice" in portal.LAN_BUTTON.format(login="alice") and "alice" in portal.LAN_HOW.format(login="alice")
    want = DIRECT + "/lan-login?" + urllib.parse.urlencode({"state": state, "next": "/c/alice/issues"})
    assert f'href="{html.escape(want)}"' in body
    raw = next(v for k, v in resp.getheaders() if k.lower() == "set-cookie" and v.startswith(webauth.LAN_COOKIE))
    assert "HttpOnly" in raw and "SameSite=Lax" in raw and "Max-Age=600" in raw
    assert _lan_page(r)[1] != state                                      # 열 때마다 새 state


def test_lan_login_page_points_asks_to_the_domain(lan_run, monkeypatch):
    """팀원 요청(이슈 #20494)은 관제소가 없는 사람도 연다 — 사내 주소로 열면 도메인 로그인으로 가는 링크를 준다."""
    monkeypatch.setenv("WATCHDOG_OPS", "https://team.example/wd")
    for nxt in ("/ask/2520", "/asks", "/ask/draft/3", "/ask/2520/file/7", "/asks?x=//evil.example"):
        st, state, body, _resp = _lan_page(lan_run, nxt)
        want = "https://team.example/wd/login?next=" + urllib.parse.quote(nxt, safe="")
        assert st == 200 and f'href="{html.escape(want)}"' in body and state == "", nxt
    for nxt in ("/token", "/askew", "//evil.example/ask/1", "https://evil.example/ask/1", "/ask/../c/alice/", "/\\evil/ask/1"):
        assert "team.example/wd/login" not in _lan_page(lan_run, nxt)[2], nxt
    monkeypatch.delenv("WATCHDOG_OPS")
    monkeypatch.setattr(portal.conf, "public_url_set", lambda: False)     # 적어 둔 공개 주소가 없으면 못 건넨다
    assert "/login?next=%2Fask" not in _lan_page(lan_run, "/ask/2520")[2].split("<main", 1)[1]


def test_lan_login_page_other_cases(lan_run):
    r = lan_run
    _st, state, body, _resp = _lan_page(r, "/token")
    assert html.escape(portal.LAN_UNKNOWN) in body and state == ""     # 단추가 없으면 state 쿠키도 없다
    assert html.escape(portal.LAN_UNKNOWN) in _lan_page(r, "/c/Alice/issues")[2]   # 아이디는 소문자 꼴만
    _st, state, body, _resp = _lan_page(r)
    assert portal.LAN_NO_LINK in body and state == ""                  # 이어진 콘솔이 없다
    r.grant(r.alice, r.tid_a)
    r.console(r.tok_a)                                                  # 옛 콘솔 — 직접 주소 머리 없음
    _st, state, body, _resp = _lan_page(r)
    assert portal.LAN_OLD in body and _BUTTON_TAIL not in body and state == ""


def test_lan_login_page_shared_path_has_no_owner_button(lan_run):
    """공유받은 화면(`/c/<주인>/show/…`)은 주인 콘솔로 가는 단추를 내지 않는다 — 받은 사람이 주인 이름으로 들어가지 않게
    (최종 리뷰 I3). 한 줄 안내만 내고 state 쿠키도 심지 않는다."""
    r = lan_run
    r.grant(r.alice, r.tid_a)
    r.console(r.tok_a, headers={relayproto.H_DIRECT: DIRECT})
    for nxt in ("/c/alice/show/k1/index.html", "/c/alice/show"):
        st, state, body, _resp = _lan_page(r, nxt)
        assert st == 200 and html.escape(portal.LAN_SHARED) in body
        assert _BUTTON_TAIL not in body and DIRECT not in body and state == ""
    assert _BUTTON_TAIL in _lan_page(r, "/c/alice/showcase")[2]        # 이름만 닮은 경로는 공유가 아니다


def test_domain_login_page_is_unchanged(lan_run):
    st, resp, body = _get(lan_run, "/login?next=%2Fpeople", "dom.example")
    assert st == 200 and 'href="/auth/github/start?next=%2Fpeople"' in body and _BUTTON_TAIL not in body
    assert not _cookie(resp, webauth.LAN_COOKIE)


def test_code_logs_in_once_and_opens_the_console_with_lan_origin(lan_run):
    r = lan_run
    seen = _seen_headers(r)
    code = _issue(r)
    st, resp, _b = _redeem(r, code, STATE)
    assert st == 302 and resp.getheader("Location") == "/c/alice/issues"
    sess = _cookie(resp, webauth.COOKIE)
    assert webauth.session_user({"Cookie": sess}) == (r.alice, "alice")
    assert _cookie(resp, webauth.LAN_COOKIE) == webauth.LAN_COOKIE + "="
    assert _redeem(r, code, STATE)[0] == 403                           # 두 번째는 거절
    assert _get(r, "/c/alice/x", LAN_IP, cookie=sess)[0] == 204
    assert [v for k, v in seen[-1] if k == relayproto.H_ORIGIN] == ["https://192.0.2.143"]


def test_code_refusals(lan_run, monkeypatch, capsys):
    r = lan_run
    r.grant(r.alice, r.tid_a)
    assert _redeem(r, _issue(r), "t" * 43)[0] == 403                   # state 쿠키가 다르다(로그인 CSRF)
    assert _redeem(r, _issue(r), "")[0] == 403                         # state 쿠키가 없다
    assert _redeem(r, _issue(r), STATE, host="dom.example")[0] == 404  # 도메인 출처는 받지 않는다
    st, resp, body = _redeem(r, "wdl_nope", STATE)
    assert st == 403 and html.escape(portal.LAN_CODE_FAIL) in body
    assert _cookie(resp, webauth.LAN_COOKIE) == webauth.LAN_COOKIE + "="
    assert _redeem(r, "nope", STATE)[0] == 403                         # 접두가 틀렸다
    code = _issue(r)
    assert _redeem(r, code, "t" * 43)[0] == 403
    assert _redeem(r, code, STATE)[0] == 403                           # 틀린 시도 한 번이 코드를 태운다
    st, resp, _b = _redeem(r, _issue(r), STATE, nxt="//evil.example")
    assert st == 302 and resp.getheader("Location") == "/"             # 돌아갈 곳은 safe_next
    code = _issue(r)
    t0 = time.time()                                                   # 발급 뒤에 잰다 — 초 경계를 넘어도 61초 이상
    monkeypatch.setattr(webauth, "_now", lambda: t0 + webauth.CODE_SECONDS + 1)
    assert _redeem(r, code, STATE)[0] == 403                           # 60초가 지났다
    monkeypatch.setattr(webauth, "_now", time.time)
    code = _issue(r)
    r.conn.execute("UPDATE user SET disabled=1 WHERE id=?", (r.alice,))
    r.conn.commit()
    assert _redeem(r, code, STATE)[0] == 403                           # 발급 뒤 주인이 꺼졌다
    r.conn.execute("UPDATE user SET disabled=0 WHERE id=?", (r.alice,))
    r.conn.commit()
    code = _issue(r)
    conntoken.revoke(r.conn, r.alice, r.tid_a)
    assert _redeem(r, code, STATE)[0] == 403                           # 발급 뒤 토큰이 폐기됐다
    err = capsys.readouterr().err
    assert "[portal] lan-code-rejected" in err and "wdl_" not in err and STATE not in err


def test_code_refused_when_relay_grant_changes(lan_run):
    r = lan_run
    r.grant(r.alice, r.tid_a)
    code = _issue(r)
    r.relay.revoke_grant(r.conn, r.alice)
    assert _redeem(r, code, STATE)[0] == 403                           # 발급 뒤 허용을 거뒀다
    r.grant(r.alice, r.tid_a)
    code = _issue(r)
    tid2, _tok2 = conntoken.issue(r.conn, r.alice, "노트북")
    r.grant(r.alice, tid2)
    assert _redeem(r, code, STATE)[0] == 403                           # 허용이 다른 토큰으로 옮겨 갔다
    r.grant(r.alice, r.tid_a)
    code = _issue(r)
    r.set_enabled(False)
    assert _redeem(r, code, STATE)[0] == 403                           # 서버 스위치가 꺼졌다
    r.set_enabled(True)
    assert _redeem(r, _issue(r), STATE)[0] == 302                      # 되돌리면 다시 된다


def test_code_single_use_under_race(lan_run):
    r = lan_run
    r.grant(r.alice, r.tid_a)
    code, out = _issue(r), []
    ts = [threading.Thread(target=lambda: out.append(_redeem(r, code, STATE)[0])) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    assert out.count(302) == 1 and all(c == 403 for c in out if c != 302), out
