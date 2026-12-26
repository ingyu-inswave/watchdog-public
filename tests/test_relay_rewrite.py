"""사외 길 응답 바꾸기(이슈 #2294 판 F 사외 링크 설계 3.1·3.3) — 저장된 글 속 관제소 절대 주소가 사외 길 응답에서는 사외 절대
주소로, 사내 전용 주소(code-server·미리보기·터미널)는 `/offsite/<호스트:포트>` 안내로 바뀐다. 사내 요청은 바이트 하나 안 바뀐다.

위쪽은 `config.outside_rewrite` 순수 함수(경계·옛 주소·글 형식·사내 요청), 아래는 실제 `console.Handler` 를 `serve_inproc(RelayAddr)`
로 지나는 끝-끝(알림 열기 302·리포트 열람·이슈 로그 자동 링크·`/offsite` 화면)이다."""
import gzip
import html as _html
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402
import console  # noqa: E402
import issue_report  # noqa: E402
import notify  # noqa: E402
import tlsserve  # noqa: E402
import tracker  # noqa: E402
from helpers import LEGACY_TEST_BASE, LiveConsole, TEST_CODE_SERVER_BASE, TEST_OPS_BASE  # noqa: E402
import routes  # noqa: E402
from test_base_path import FORM_CT, RELAY_PREFIX, TOKEN, _plain_console, _relay  # noqa: E402

ORIGIN = "https://out.example"
OUT = ORIGIN + RELAY_PREFIX
PREVIEW = "https://192.0.2.8:8100"
TTYD = "https://192.0.2.8:8099"
HTML = "text/html; charset=utf-8"


@pytest.fixture
def bases(https_console_base, legacy_console_base, code_server_base, monkeypatch):
    monkeypatch.setattr(console, "ttyd_base", lambda: TTYD)
    return https_console_base


@pytest.fixture
def relay_req(bases):
    config.set_request_base(RELAY_PREFIX, ORIGIN)
    try:
        yield
    finally:
        config.set_request_base(None)


def rw(s, ctype=HTML):
    return config.outside_rewrite(s.encode(), ctype).decode()


# ── 순수 함수 ─────────────────────────────────────────────────────────────────────────────────

def test_ops_base_rewritten_at_boundaries(relay_req):
    assert rw(f'<a href="{TEST_OPS_BASE}/issues/3?a=1">x</a>') == f'<a href="{OUT}/issues/3?a=1">x</a>'
    assert rw(f"보기 {TEST_OPS_BASE}") == f"보기 {OUT}"                     # 끝
    assert rw(f"<{TEST_OPS_BASE}>") == f"<{OUT}>"
    assert rw(f"'{TEST_OPS_BASE}#x' {TEST_OPS_BASE} ") == f"'{OUT}#x' {OUT} "


@pytest.mark.parametrize("tail", ["1/x", "1", ".evil/x", "-x", ":1", "_y", "a"])
def test_boundary_does_not_eat_longer_host_or_port(relay_req, tail):
    """`:8097` 이 `:80971` 을 삼키지 않는다 — 바로 뒤가 호스트·포트에 이어질 수 있는 글자면 그대로다."""
    s = f'href="{TEST_OPS_BASE}{tail}"'
    assert rw(s) == s


def test_legacy_http_base_rewritten(relay_req):
    assert rw(f"옛 {LEGACY_TEST_BASE}/notifications 와 {LEGACY_TEST_BASE}2") == f"옛 {OUT}/notifications 와 {LEGACY_TEST_BASE}2"


def test_internal_only_origins_go_offsite(relay_req):
    """code-server·미리보기·터미널은 `/offsite/<호스트:포트>` 로 — 관제소 주소 규칙에 먹히지 않는다(같은 호스트 다른 포트)."""
    cs_hp = TEST_CODE_SERVER_BASE.split("://")[1]
    s = f'{TEST_CODE_SERVER_BASE}/?folder=/w {PREVIEW}/p/edge/abc {TTYD} {TEST_OPS_BASE}/x'
    assert rw(s) == (f"{OUT}/offsite/{cs_hp}/?folder=/w {OUT}/offsite/192.0.2.8:8100/p/edge/abc "
                     f"{OUT}/offsite/192.0.2.8:8099 {OUT}/x")


def test_text_types_only(relay_req):
    raw = f"{TEST_OPS_BASE}/x".encode()
    for ct in ("application/json", "application/javascript", "application/x-ndjson; charset=utf-8", "image/svg+xml",
               "application/manifest+json", "TEXT/CSS"):
        assert config.outside_rewrite(raw, ct) == f"{OUT}/x".encode(), ct
    png = b"\x89PNG\r\n\x1a\n" + raw + b"\x00\xff"
    for ct in ("image/png", "application/octet-stream", "video/mp4", "application/zip", None, ""):
        assert config.outside_rewrite(png, ct) is png, ct


def test_inside_request_untouched(bases):
    """사외 길 요청이 아니면 받은 바이트 그대로(같은 객체)다."""
    raw = f'<a href="{TEST_OPS_BASE}/x">{TEST_CODE_SERVER_BASE}</a>'.encode()
    assert not config.request_is_relay()
    assert config.outside_rewrite(raw, HTML) is raw
    assert config.outside_rewrite_url(f"{TEST_OPS_BASE}/x") == f"{TEST_OPS_BASE}/x"


def test_origin_unknown_falls_back_to_prefix(bases):
    config.set_request_base(RELAY_PREFIX)
    try:
        assert rw(f"{TEST_OPS_BASE}/issues") == f"{RELAY_PREFIX}/issues"
    finally:
        config.set_request_base(None)


def test_location_helper(relay_req):
    assert config.outside_rewrite_url(f"{TEST_OPS_BASE}/issues/3") == f"{OUT}/issues/3"
    assert config.outside_rewrite_url(f"{RELAY_PREFIX}/issues") == f"{RELAY_PREFIX}/issues"
    assert config.outside_rewrite_url("https://example.com/x") == "https://example.com/x"


def test_ops_base_with_path_is_replaced_whole(relay_req, monkeypatch):
    """관제소 주소가 경로를 품으면(`https://h/watchdog`) 그 경로까지 사외 주소로 — 요청 접두가 이미 사이트 접두를 품는다."""
    monkeypatch.setattr(config, "OPS_SVC_BASE", "https://h.example/watchdog")
    assert rw("https://h.example/watchdog/issues https://h.example/watchdogs") == f"{OUT}/issues https://h.example/watchdogs"


# ── 이 머신 포트(이슈 #20059 판 3, 설계 4.3) — 관제소 호스트의 다른 포트는 `/offsite/<스킴>/<호스트:포트>` 로 ─────────────

APP = "http://192.0.2.8:8104"     # 이 머신(관제소 호스트)의 다른 포트 — 세션이 띄운 미리보기 서버


def test_local_port_goes_offsite_with_scheme(relay_req):
    """관제소 호스트의 다른 포트는 `/offsite/<스킴>/<호스트:포트>` 로 — 스킴을 싣는다(설계 4.3)."""
    s = f'<a href="{APP}/_compare/index.html#x">{APP}</a> https://192.0.2.8:8473/p'
    assert rw(s) == (f'<a href="{OUT}/offsite/http/192.0.2.8:8104/_compare/index.html#x">{OUT}/offsite/http/192.0.2.8:8104</a>'
                     f' {OUT}/offsite/https/192.0.2.8:8473/p')


@pytest.mark.parametrize("raw", ["http://192.0.2.8:80971/x", "http://192.0.2.8:0/x", "http://192.0.2.8:8104a",
                                 "http://192.0.2.8:8104.x", "http://other.example:8104/x", "ftp://192.0.2.8:8104/x",
                                 "http://192.0.2.8/x"])
def test_local_port_boundary_and_outsiders_untouched(relay_req, raw):
    assert rw(raw) == raw


def test_local_port_does_not_eat_console_or_internal(relay_req):
    """관제소 포트(스킴이 달라도)와 사내 전용 origin 은 새 꼴로 가지 않는다 — 지금 규칙 그대로."""
    assert rw(f"{LEGACY_TEST_BASE}/x {TEST_OPS_BASE}/y {PREVIEW}/p") == f"{OUT}/x {OUT}/y {OUT}/offsite/192.0.2.8:8100/p"
    assert rw("https://192.0.2.8:8097x") == "https://192.0.2.8:8097x"
    assert rw("http://192.0.2.8:8097/z") == f"{OUT}/z"            # 옛 주소(LEGACY)


def test_local_port_inside_untouched(bases):
    raw = f"{APP}/x".encode()
    assert config.outside_rewrite(raw, HTML) is raw


def test_port_origin_rules(bases):
    assert config.port_origin("http", "192.0.2.8:8104") == APP
    assert config.port_origin("https", "192.0.2.8:8473") == "https://192.0.2.8:8473"
    for scheme, hp in (("http", "192.0.2.8:8097"), ("https", "192.0.2.8:8100"), ("http", "evil.example:8104"),
                       ("ftp", "192.0.2.8:8104"), ("http", "192.0.2.8:99999"), ("http", "192.0.2.8"),
                       ("http", "192.0.2.8:0"), ("http", "a@192.0.2.8:8104")):
        assert config.port_origin(scheme, hp) is None, (scheme, hp)


def test_port_offsite_url(bases):
    assert config.port_offsite_url(f"{APP}/a?b=1", OUT) == f"{OUT}/offsite/http/192.0.2.8:8104/a?b=1"
    assert config.port_offsite_url(APP, OUT) == f"{OUT}/offsite/http/192.0.2.8:8104"
    for keep in (f"{TEST_OPS_BASE}/x", "https://example.com/x", f"{APP}9/x", "", None):
        assert config.port_offsite_url(keep, OUT) == keep


def test_unrewrite_reverses_local_port(relay_req):
    original = f"비교 {APP}/_compare/index.html · 관제소 {TEST_OPS_BASE}/issues/3 · 미리보기 {PREVIEW}/p/a"
    shown = rw(original)
    assert f"{OUT}/offsite/http/192.0.2.8:8104/_compare/index.html" in shown
    assert config.outside_unrewrite(shown) == original
    # 판정 밖 호스트·포트의 새 꼴은 원래 주소를 지어내지 않는다 — 관제소 주소 아래 경로로만 돌아간다
    assert config.outside_unrewrite(f"{OUT}/offsite/http/evil.example:8104/x") == f"{TEST_OPS_BASE}/offsite/http/evil.example:8104/x"


def test_offsite_origin_only_lists_internal(bases):
    assert config.offsite_origin("192.0.2.8:8100") == PREVIEW
    assert config.offsite_origin(TEST_CODE_SERVER_BASE.split("://")[1]) == TEST_CODE_SERVER_BASE
    assert config.offsite_origin("192.0.2.8:8099") == TTYD
    for bad in ("192.0.2.8:8097", "evil.example", "evil.example:8100", ""):
        assert config.offsite_origin(bad) is None, bad


# ── 거꿀(보낸 글) — 사외 화면의 고치기 폼이 바뀐 글을 싣고 와도 저장된 글은 직접 주소 그대로 ─────────────────────

def test_unrewrite_reverses_outside_and_offsite(relay_req):
    cs_hp = TEST_CODE_SERVER_BASE.split("://")[1]
    original = (f"보기 {TEST_OPS_BASE}/issues/3 · 코드 {TEST_CODE_SERVER_BASE}/?folder=/w · 미리보기 {PREVIEW}/p/a "
                f"· 터미널 {TTYD} · 남 https://example.com/x")
    shown = rw(original)
    assert f"{OUT}/offsite/{cs_hp}/?folder=/w" in shown and TEST_OPS_BASE not in shown
    assert config.outside_unrewrite(shown) == original


@pytest.mark.parametrize("tail", ["2/x", "-x", ".y"])
def test_unrewrite_boundary(relay_req, tail):
    s = f"{OUT}{tail}"
    assert config.outside_unrewrite(s) == s


def test_unrewrite_unknown_offsite_host_keeps_path(relay_req):
    """목록 밖 호스트:포트의 `/offsite/` 는 관제소 주소 아래 경로로만 돌아간다(사내 전용 origin 을 지어내지 않는다)."""
    assert config.outside_unrewrite(f"{OUT}/offsite/evil.example/x") == f"{TEST_OPS_BASE}/offsite/evil.example/x"


def test_unrewrite_prefix_only_when_origin_unknown(bases):
    config.set_request_base(RELAY_PREFIX)
    try:
        assert config.outside_unrewrite(f'"{RELAY_PREFIX}/issues/3"') == f'"{TEST_OPS_BASE}/issues/3"'
        assert config.outside_unrewrite(f"https://other.example{RELAY_PREFIX}/x") == f"https://other.example{RELAY_PREFIX}/x"
    finally:
        config.set_request_base(None)


def test_unrewrite_noop_inside(bases):
    s = f"{OUT}/issues/3"
    assert config.outside_unrewrite(s) is s
    raw = urllib.parse.urlencode({"body": s}).encode()
    assert config.outside_unrewrite_body(raw, FORM_CT) is raw


def test_unrewrite_body_shapes(relay_req):
    v = f"{OUT}/issues/3"
    form = urllib.parse.urlencode({"token": "t", "body": v, "x": ""}).encode()
    got = urllib.parse.parse_qs(config.outside_unrewrite_body(form, FORM_CT).decode(), keep_blank_values=True)
    assert got == {"token": ["t"], "body": [f"{TEST_OPS_BASE}/issues/3"], "x": [""]}
    plain = urllib.parse.urlencode({"body": "그대로"}).encode()
    assert config.outside_unrewrite_body(plain, FORM_CT) is plain             # 바뀐 것이 없으면 바이트를 다시 짓지 않는다
    js = json.dumps({"text": v}).encode()
    assert json.loads(config.outside_unrewrite_body(js, "application/json"))["text"] == f"{TEST_OPS_BASE}/issues/3"
    # multipart — 글 칸만 되돌리고 파일 칸은 바이트 그대로
    b = "XyZb"
    filebytes = v.encode() + b"\x00\xff"
    mp = (f"--{b}\r\nContent-Disposition: form-data; name=\"text\"\r\n\r\n{v}\r\n"
          f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.bin\"\r\n"
          f"Content-Type: application/octet-stream\r\n\r\n").encode() + filebytes + f"\r\n--{b}--\r\n".encode()
    out = config.outside_unrewrite_body(mp, f"multipart/form-data; boundary={b}")
    assert f"\r\n\r\n{TEST_OPS_BASE}/issues/3\r\n".encode() in out and filebytes in out
    for ct in ("application/octet-stream", "image/png", ""):
        assert config.outside_unrewrite_body(v.encode(), ct) == v.encode()


# ── `/offsite` 화면 ────────────────────────────────────────────────────────────────────────────

def test_offsite_target_rebuilds_original(bases, monkeypatch):
    assert console.offsite_target("/offsite/192.0.2.8:8100/p/a/b", "x=1&y=2") == f"{PREVIEW}/p/a/b?x=1&y=2"
    assert console.offsite_target("/offsite/192.0.2.8:8099") == TTYD
    monkeypatch.setattr(config, "CODE_SERVER_BASE", "http://192.0.2.9:8080")
    assert console.offsite_target("/offsite/192.0.2.9:8080/?folder=/w") == "http://192.0.2.9:8080/?folder=/w"
    for bad in ("/offsite/evil.example/x", "/offsite/192.0.2.8:8097/x", "/offsite/192.0.2.8%3A8100/x",
                "/offsite/", "/offsite/192.0.2.8:8100/a\nb", "/offsite/a@192.0.2.8:8100/x"):
        assert console.offsite_target(bad) is None, bad


def test_offsite_page_shows_original_even_through_relay(relay_req):
    """안내 화면도 도메인 응답이라 바꾸기를 지난다 — 원래 주소가 다시 `/offsite/` 로 바뀌어 보이지 않아야 한다."""
    code, body = console.offsite_page("/offsite/192.0.2.8:8100/p/a", "q=1&r=2")
    assert code == 200 and "사내 망이나 VPN 에서 열립니다" in body
    sent = config.outside_rewrite(body.encode(), HTML).decode()
    assert f'value="{PREVIEW}/p/a?q=1&r=2"' in _html.unescape(sent)
    # 「원래 주소로 열기」(이슈 #20105) — 바꾸기를 지나도 href 가 원래 주소로 풀린다(새 창)
    assert f'id="offsite-open" href="{PREVIEW}/p/a?q=1&r=2" target="_blank"' in _html.unescape(sent)
    assert "/offsite/192.0.2.8:8100" not in sent
    code, body = console.offsite_page("/offsite/192.0.2.8:8100/p", 'x="><script>alert(1)</script>')
    assert code == 200 and "<script>alert(1)" not in body                      # 쿼리는 이스케이프돼 실린다
    assert console.offsite_page("/offsite/evil.example/x")[0] == 404


# ── `/offsite/<스킴>/<호스트:포트>` 화면(이슈 #20059 판 3, 설계 4.3) — 등록된 것은 `/show/` 로, 안 된 것은 「열기」 ──────────

def _fake_reg(monkeypatch, rows, refuse=None, live=""):
    """showreg 대역 — find_target 은 rows(대상 → 열쇠)를, register 는 refuse 가 있으면 Refused, 없으면 새 열쇠를, check_live 는
    `live`(빈 값이면 열린다)를 낸다."""
    import showreg
    monkeypatch.setattr(showreg, "check_live", lambda row: live)
    monkeypatch.setattr(showreg, "find_target",
                        lambda conn, t, pc="": {"key": rows[t], "kind": "port", "target": t} if t in rows else None)
    calls = []

    def reg(conn, target, *, issue, title, session, now, pc=""):
        calls.append(target)
        if refuse:
            raise showreg.Refused(refuse)
        return {"key": "b" * 32, "kind": "port", "target": target}, False
    monkeypatch.setattr(showreg, "register", reg)
    return calls


def test_offsite_port_get_registered_redirects_to_show(bases, monkeypatch):
    calls = _fake_reg(monkeypatch, {"http://192.0.2.8:8104": "a" * 32})
    code, _body, loc = console.offsite_route("GET", "/offsite/http/192.0.2.8:8104/_compare/index.html", "x=1", {})
    assert (code, loc) == (302, f"/show/{'a' * 32}/_compare/index.html?x=1") and calls == []


@pytest.mark.parametrize("live,said", [("moved", "포트 8104 를 다른 폴더의 프로그램이 쥐고 있다"),
                                       ("down", "미리보기 서버(포트 8104)가 꺼져 있다")])
def test_offsite_port_get_registered_but_not_live_shows_reason_and_button(bases, monkeypatch, live, said):
    """등록된 행이 있어도 지금 못 열면 302 하지 않는다 — 까닭과 「열기」를 보이고, 등록은 누른 POST 만 한다."""
    calls = _fake_reg(monkeypatch, {"http://192.0.2.8:8104": "a" * 32}, live=live)
    code, body, loc = console.offsite_route("GET", "/offsite/http/192.0.2.8:8104/a", "", {})
    assert (code, loc, calls) == (200, None, []) and said in body and 'id="offsite-register"' in body
    monkeypatch.setattr(console.auth, "form_ok", lambda t: True)
    code, _b, loc = console.offsite_route("POST", "/offsite/http/192.0.2.8:8104/a", "", {"token": ["ok"]})
    assert (code, loc) == (302, f"/show/{'b' * 32}/a") and len(calls) == 1


def test_offsite_port_get_unregistered_shows_open_button_without_registering(bases, monkeypatch):
    calls = _fake_reg(monkeypatch, {})
    code, body, loc = console.offsite_route("GET", "/offsite/http/192.0.2.8:8104/a", "", {})
    assert code == 200 and loc is None and calls == []            # GET 은 등록하지 않는다
    assert 'id="offsite-register"' in body and 'method="post"' in body and 'name="token"' in body
    assert "/offsite/http/192.0.2.8:8104/a" in body               # 폼이 같은 주소로 POST 한다
    assert "포트 8104" in body


def test_offsite_port_page_shows_original_through_relay(relay_req, monkeypatch):
    """새 꼴 안내 화면도 사외 길 응답이라 바꾸기를 지난다 — 원래 주소 줄은 원래 주소로 보이고, 폼 주소는 다시 바뀌지 않는다."""
    _fake_reg(monkeypatch, {})
    code, body, _loc = console.offsite_route("GET", "/offsite/http/192.0.2.8:8104/a", "q=1", {})
    sent = _html.unescape(config.outside_rewrite(body.encode(), HTML).decode())
    assert code == 200 and f'value="{APP}/a?q=1"' in sent
    assert f'action="{RELAY_PREFIX}/offsite/http/192.0.2.8:8104/a?q=1"' in sent


def test_offsite_port_post_registers_and_redirects(bases, monkeypatch):
    calls = _fake_reg(monkeypatch, {})
    monkeypatch.setattr(console.auth, "form_ok", lambda t: t == "ok")
    code, _body, loc = console.offsite_route("POST", "/offsite/http/192.0.2.8:8104/a/b", "q=2", {"token": ["ok"]})
    assert (code, loc) == (302, f"/show/{'b' * 32}/a/b?q=2") and calls == ["http://192.0.2.8:8104/a/b?q=2"]
    assert console.offsite_route("POST", "/offsite/http/192.0.2.8:8104/a", "", {"token": ["bad"]})[0] == 403
    assert calls == ["http://192.0.2.8:8104/a/b?q=2"]             # 토큰이 틀리면 등록하지 않는다


def test_offsite_port_post_refused_shows_reason(bases, monkeypatch):
    _fake_reg(monkeypatch, {}, refuse="8104 에서 듣는 서버가 없다")
    monkeypatch.setattr(console.auth, "form_ok", lambda t: True)
    code, body, loc = console.offsite_route("POST", "/offsite/http/192.0.2.8:8104/a", "", {"token": ["ok"]})
    assert code == 200 and loc is None and "8104 에서 듣는 서버가 없다" in body
    assert 'id="offsite-register"' in body                        # 서버를 띄운 뒤 다시 누를 수 있게 단추는 남는다


def test_offsite_port_outside_judgement_is_404(bases, monkeypatch):
    calls = _fake_reg(monkeypatch, {})
    monkeypatch.setattr(console.auth, "form_ok", lambda t: True)
    for p in ("/offsite/http/192.0.2.8:8097/x", "/offsite/http/evil.example:8104/x", "/offsite/ftp/192.0.2.8:8104/x",
              "/offsite/http/192.0.2.8:8104/a\nb"):
        assert console.offsite_route("GET", p, "", {})[0] == 404, p
        assert console.offsite_route("POST", p, "", {"token": ["ok"]})[0] == 404, p
    assert calls == []


def test_offsite_legacy_form_get_only(bases, monkeypatch):
    """지금 꼴(`/offsite/<호스트:포트>`)은 GET 만 — 안내 화면 그대로이고 POST 는 404 다(등록하지 않는다)."""
    calls = _fake_reg(monkeypatch, {})
    monkeypatch.setattr(console.auth, "form_ok", lambda t: True)
    code, body, loc = console.offsite_route("GET", "/offsite/192.0.2.8:8100/p", "", {})
    assert (code, loc) == (200, None) and "사내 망이나 VPN 에서 열립니다" in body
    assert console.offsite_route("POST", "/offsite/192.0.2.8:8100/p", "", {"token": ["ok"]})[0] == 404
    assert calls == []


# ── 끝-끝: 실제 Handler 를 사외 길로 ─────────────────────────────────────────────────────────────

@pytest.fixture
def relay_srv():
    srv = tlsserve.Server(("127.0.0.1", 0), console.Handler)
    try:
        yield srv
    finally:
        srv.server_close()


@pytest.fixture
def seeded(bases, monkeypatch):
    """콘솔 하나 + 저장된 글 셋(알림 절대 url, 로그 자동 링크, 절대 링크 품은 리포트)."""
    lc, iid, cookie = _plain_console(monkeypatch)
    conn = tracker.connect()
    try:
        nid = notify._store(conn, tracker._now(), "other", "알림", "", f"{TEST_OPS_BASE}/issues/{iid}", "default", iid,
                            "", "")
        tracker.add_log(conn, iid, f"보기 {TEST_OPS_BASE}/issues/{iid}/report/1 · 코드 {TEST_CODE_SERVER_BASE}/?folder=/w")
        rid = issue_report.save(conn, iid, "리포트", (
            f'<html><body><a href="{TEST_OPS_BASE}/issues/{iid}">이슈</a>'
            f'<a href="{LEGACY_TEST_BASE}/todos">할 일</a>{"채움 " * 400}</body></html>').encode())
    finally:
        conn.close()
    with lc:
        yield lc, iid, cookie, nid, rid


def test_notification_read_302_goes_outside(seeded, relay_srv):
    lc, iid, cookie, nid, _rid = seeded
    status, h, _b = _relay(relay_srv, "GET", f"/notifications/read?id={nid}", cookie, origin=ORIGIN)
    assert status == 302 and h["location"] == f"{OUT}/issues/{iid}", h
    status, h, _b = lc.request("GET", f"/notifications/read?id={nid}", cookie)
    assert status == 302 and h["location"] == f"{TEST_OPS_BASE}/issues/{iid}", h


def test_report_view_links_go_outside(seeded, relay_srv):
    lc, iid, cookie, _nid, rid = seeded
    path = f"/issues/{iid}/report/{rid}"
    status, h, body = _relay(relay_srv, "GET", path, cookie, origin=ORIGIN)
    assert status == 200
    assert f'href="{OUT}/issues/{iid}"'.encode() in body and f'href="{OUT}/todos"'.encode() in body
    assert TEST_OPS_BASE.encode() not in body and LEGACY_TEST_BASE.encode() not in body
    assert int(h["content-length"]) == len(body)
    # 압축 길 — 바꾼 뒤에 민다
    status, h, gz = _relay(relay_srv, "GET", path, {**cookie, "Accept-Encoding": "gzip"}, origin=ORIGIN)
    assert status == 200 and h.get("content-encoding") == "gzip"
    assert f'href="{OUT}/issues/{iid}"'.encode() in gzip.decompress(gz)
    # 내려받는 파일은 저장본 그대로다
    status, h, gz = _relay(relay_srv, "GET", path + "?dl=1", {**cookie, "Accept-Encoding": "gzip"}, origin=ORIGIN)
    assert status == 200 and h.get("content-encoding") == "gzip"
    saved = gzip.decompress(gz)
    assert f'href="{TEST_OPS_BASE}/issues/{iid}"'.encode() in saved and OUT.encode() not in saved
    # 사내 요청은 저장본 그대로
    status, _h, text = lc.request("GET", path, cookie)
    assert status == 200 and f'href="{TEST_OPS_BASE}/issues/{iid}"' in text and OUT not in text


def test_issue_log_autolink_goes_outside(seeded, relay_srv):
    lc, iid, cookie, _nid, _rid = seeded
    status, _h, body = _relay(relay_srv, "GET", f"/issues/{iid}", cookie, origin=ORIGIN)
    page = body.decode("utf-8", "replace")
    assert status == 200
    assert f"{OUT}/issues/{iid}/report/1" in page
    cs_hp = TEST_CODE_SERVER_BASE.split("://")[1]
    assert f"{OUT}/offsite/{cs_hp}/?folder=/w" in page
    seen = re.sub(r"<textarea.*?</textarea>", "", page, flags=re.S)                 # 고치는 칸은 저장된 글 그대로다(test_as_written)
    assert TEST_OPS_BASE not in seen and TEST_CODE_SERVER_BASE not in seen
    status, _h, text = lc.request("GET", f"/issues/{iid}", cookie)
    assert status == 200 and f"{TEST_OPS_BASE}/issues/{iid}/report/1" in text and OUT not in text


def test_offsite_route_through_relay(seeded, relay_srv):
    _lc, _iid, cookie, _nid, _rid = seeded
    cs_hp = TEST_CODE_SERVER_BASE.split("://")[1]
    status, _h, body = _relay(relay_srv, "GET", f"/offsite/{cs_hp}/?folder=/w", cookie, origin=ORIGIN)
    page = body.decode()
    assert status == 200 and "사내 망이나 VPN 에서 열립니다" in page
    assert f"{TEST_CODE_SERVER_BASE}/?folder=/w" in _html.unescape(page)
    assert f'href="{TEST_CODE_SERVER_BASE}/?folder=/w" target="_blank"' in _html.unescape(page)   # 이슈 #20105 열기 링크
    status, _h, _b = _relay(relay_srv, "GET", "/offsite/evil.example/x", cookie, origin=ORIGIN)
    assert status == 404


def test_offsite_port_route_through_relay(seeded, relay_srv, monkeypatch):
    """사외 길 GET `/offsite/http/<호스트:포트>/…` — 등록된 대상이면 사외 접두 아래 `/show/<열쇠>/…` 로 302."""
    _lc, _iid, cookie, _nid, _rid = seeded
    _fake_reg(monkeypatch, {"http://192.0.2.8:8104": "a" * 32})
    status, h, _b = _relay(relay_srv, "GET", "/offsite/http/192.0.2.8:8104/a", cookie, origin=ORIGIN)
    assert status == 302 and h["location"].endswith(f"{RELAY_PREFIX}/show/{'a' * 32}/a"), h


def test_offsite_port_post_through_relay(seeded, relay_srv, monkeypatch):
    """끝-끝 — 실제 Handler 의 POST 갈래: 토큰이 맞으면 등록하고 사외 접두 아래 `/show/` 로 302, 틀리면 403, 거절이면 까닭 화면."""
    _lc, _iid, cookie, _nid, _rid = seeded
    calls = _fake_reg(monkeypatch, {})
    path, hdrs = "/offsite/http/192.0.2.8:8104/a?q=2", {**cookie, "Content-Type": FORM_CT}
    status, _h, _b = _relay(relay_srv, "POST", path, hdrs, b"token=wrong", origin=ORIGIN)
    assert status == 403 and calls == []
    good = urllib.parse.urlencode({"token": TOKEN}).encode()
    status, h, _b = _relay(relay_srv, "POST", path, hdrs, good, origin=ORIGIN)
    assert status == 302 and h["location"].endswith(f"{RELAY_PREFIX}/show/{'b' * 32}/a?q=2"), h
    assert calls == ["http://192.0.2.8:8104/a?q=2"]
    _fake_reg(monkeypatch, {}, refuse="8104 에서 듣는 서버가 없다")
    status, h, body = _relay(relay_srv, "POST", path, hdrs, good, origin=ORIGIN)
    assert status == 200 and "location" not in h and "8104 에서 듣는 서버가 없다" in body.decode()


PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
_HASH_MJS = """
import { chromium } from '__PW__/index.mjs';
const [base, legacy] = process.argv.slice(2);
const b = await chromium.launch();
try {
  const p = await b.newPage(), out = {};
  const read = () => p.evaluate(() => ({ text: document.getElementById('offsite-text').textContent,
    copy: document.getElementById('offsite-url').value, open: document.getElementById('offsite-open').href }));
  await p.goto(base + '/offsite/http/192.0.2.8:8104/_compare/index.html?x=1#guide-a');
  out.port = await read();
  await p.evaluate(() => { location.hash = '#guide-b'; });
  await p.waitForFunction(() => document.getElementById('offsite-url').value.endsWith('#guide-b'));
  out.changed = await read();
  await Promise.all([p.waitForURL('**/show/**'), p.click('#offsite-register button')]);
  out.landed = p.url();
  await p.goto(base + legacy + '#L3');
  out.legacy = await read();
  console.log(JSON.stringify(out));
} finally { await b.close(); }
"""


@pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")
def test_offsite_pages_carry_the_fragment(bases, monkeypatch, tmp_path):
    """주소 조각(`#<안내서>`)은 서버에 안 온다 — 진짜 브라우저에서 원래 주소 셋에 붙고, 「열기」 POST 의 302 뒤 `/show/` 주소에 남는다."""
    _fake_reg(monkeypatch, {})
    monkeypatch.setattr(console.auth, "form_ok", lambda t: True)

    def shown(handler, method, u, length=0):        # 등록된 서버 대신 빈 문서 — 닿은 주소만 본다
        handler._send_bytes(200, b"<p>shown</p>", HTML, ())
        return 200
    monkeypatch.setattr(console.showroute, "handle", shown)
    js = tmp_path / "hash.mjs"
    js.write_text(_HASH_MJS.replace("__PW__", PW), encoding="utf-8")
    with LiveConsole() as lc:
        r = subprocess.run(["node", str(js), lc.base, "/offsite/192.0.2.8:8100/p/a"], capture_output=True, text=True,
                           timeout=90)
    assert r.returncode == 0, r.stderr[-2000:]
    got = json.loads(r.stdout)
    for k, tail in (("port", "guide-a"), ("changed", "guide-b")):
        assert set(got[k].values()) == {f"{APP}/_compare/index.html?x=1#{tail}"}, got
    assert got["landed"] == f"{lc.base}/show/{'b' * 32}/_compare/index.html?x=1#guide-b"
    assert set(got["legacy"].values()) == {f"{PREVIEW}/p/a#L3"}


def test_infra_host_is_console_host_through_relay(bases, monkeypatch):
    """`/infra` 슬롯 링크의 호스트 — 사외 길 요청이면 요청 `Host`(relay) 가 아니라 관제소 주소의 호스트다. 그래야 슬롯 링크
    `http://<호스트>:<포트>/esq/` 가 「이 머신 포트」로 판정돼 응답 바꾸기에서 `/offsite/http/…` 로 간다(이슈 #20059 판 3)."""
    assert console._infra_host({"Host": "tower.lan:8097"}) == "tower.lan:8097"        # 사내 — 요청 Host 그대로
    config.set_request_base(RELAY_PREFIX, ORIGIN)
    try:
        host = console._infra_host({"Host": "relay"})
        assert host == "192.0.2.8:8097"
        link = f"http://{host.split(':', 1)[0]}:8104/esq/"                        # 슬롯 링크 꼴(edgesquare 플러그인)
        assert rw(link) == f"{OUT}/offsite/http/192.0.2.8:8104/esq/"
    finally:
        config.set_request_base(None)


def test_infra_route_passes_console_host_through_relay(seeded, relay_srv, monkeypatch):
    """끝-끝 — 사외 길 `/infra` 가 `render_dashboard` 에 관제소 호스트를, 사내는 요청 Host 를 넘긴다."""
    lc, _iid, cookie, _nid, _rid = seeded
    seen = []
    monkeypatch.setattr(console, "fetch_relay_status", lambda: [])
    monkeypatch.setattr(console, "render_dashboard", lambda *a, host="", **k: seen.append(host) or "<p>infra</p>")
    status, _h, _b = _relay(relay_srv, "GET", "/infra/check", cookie, origin=ORIGIN)
    assert status == 200 and seen[-1] == "192.0.2.8:8097", seen
    status, _h, _t = lc.request("GET", "/infra/check", cookie)
    assert status == 200 and seen[-1] != "192.0.2.8:8097" and seen[-1], seen


def _edit_form_body(page):
    m = re.search(r'<textarea name="body" rows="8">(.*?)</textarea>', page, re.S)
    assert m, "편집 폼의 본문 칸이 없다"
    return _html.unescape(m.group(1))


def test_outside_edit_form_save_keeps_stored_text(seeded, relay_srv):
    """중계로 연 편집 폼의 본문 칸은 저장된 글 그대로다 — 그대로 저장하면 DB 본문이 같고, 사람이 붙여 넣은 도메인 주소는 되돌려 저장한다."""
    lc, iid, cookie, _nid, _rid = seeded
    original = f"본문 {TEST_OPS_BASE}/issues/{iid} 코드 {TEST_CODE_SERVER_BASE}/?folder=/w 옛 {LEGACY_TEST_BASE}/todos"
    conn = tracker.connect()
    try:
        tracker.update(conn, iid, body=original)
    finally:
        conn.close()
    status, _h, body = _relay(relay_srv, "GET", f"/issues/{iid}", cookie, origin=ORIGIN)
    shown = _edit_form_body(body.decode())
    assert status == 200 and shown == original
    form = urllib.parse.urlencode({"token": TOKEN, "title": "접두 이슈", "body": f"{shown} 붙임 {OUT}/todos", "state": "doing",
                                   "back": f"/issues/{iid}"}).encode()
    status, _h, _b = _relay(relay_srv, "POST", f"/issues/{iid}", {**cookie, "Content-Type": FORM_CT}, form,
                            origin=ORIGIN)
    assert status in (200, 302, 303), status
    conn = tracker.connect()
    try:
        stored = tracker.get(conn, iid)["body"]
    finally:
        conn.close()
    assert stored == f"{original} 붙임 {TEST_OPS_BASE}/todos", stored
    assert OUT not in stored and RELAY_PREFIX not in stored


def test_inside_post_unchanged(seeded):
    """사내 요청은 보낸 글을 되돌리지 않는다 — 사외 주소 글자를 그대로 적어도 그대로 저장된다."""
    lc, iid, cookie, _nid, _rid = seeded
    text = f"글자 그대로 {OUT}/issues/{iid}"
    form = urllib.parse.urlencode({"token": TOKEN, "title": "접두 이슈", "body": text, "state": "doing",
                                   "back": f"/issues/{iid}"}).encode()
    status, _h, _b = lc.request("POST", f"/issues/{iid}", {**cookie, "Content-Type": FORM_CT}, form)
    assert status in (200, 302, 303), status
    conn = tracker.connect()
    try:
        assert tracker.get(conn, iid)["body"] == text
    finally:
        conn.close()


def test_plugin_stream_rewritten_per_chunk(seeded, relay_srv, monkeypatch):
    """흘려 보내는 응답(`_plugin_stream`)도 사외면 쪽마다 바뀐다 — 사내 요청은 그대로."""
    lc, _iid, cookie, _nid, _rid = seeded

    def fn(path, q, token=""):
        lines = [json.dumps({"url": f"{TEST_OPS_BASE}/issues/{i}"}).encode() + b"\n" for i in range(3)]
        return 200, iter(lines + [json.dumps({"cs": TEST_CODE_SERVER_BASE}).encode() + b"\n"]), \
            "application/x-ndjson; charset=utf-8"
    reg = routes.Registry()
    for r in console.GET_ROUTES.routes():
        reg.add(r)
    reg.add(routes.Route("GET", "exact", "/t-relay-stream", console._plugin_get(fn), name="t:/t-relay-stream"))
    monkeypatch.setattr(console, "GET_ROUTES", reg)
    status, _h, body = _relay(relay_srv, "GET", "/t-relay-stream", cookie, origin=ORIGIN)
    rows = [json.loads(x) for x in body.decode().splitlines()]
    cs_hp = TEST_CODE_SERVER_BASE.split("://")[1]
    assert status == 200 and [r.get("url") for r in rows[:3]] == [f"{OUT}/issues/{i}" for i in range(3)]
    assert rows[3]["cs"] == f"{OUT}/offsite/{cs_hp}"
    status, _h, text = lc.request("GET", "/t-relay-stream", cookie)
    assert status == 200 and f"{TEST_OPS_BASE}/issues/0" in text and OUT not in text


# ── 설정 화면 「내 링크」(이슈 #20434) ────────────────────────────────────────────────────────────

def test_my_link_address_survives_remove_and_undo_through_domain(seeded, relay_srv):
    """도메인으로 연 화면에서 링크를 지우고 되돌려도 적은 주소가 그대로다 — 단추가 든 값(`data-f`)과 폼 칸, 보이는 글은 쓴 대로 나간다."""
    import mylinks
    _lc, _iid, cookie, _nid, _rid = seeded
    host = urllib.parse.urlsplit(TEST_OPS_BASE).hostname
    urls = [f"http://{host}:8181/a?x=1&y=2", f"{TEST_CODE_SERVER_BASE}/?folder=/w", f"{LEGACY_TEST_BASE}/todos"]
    conn = tracker.connect()
    try:
        ids = [mylinks.add(conn, f"도구 {i}", u, show=False)["id"] for i, u in enumerate(urls)]
    finally:
        conn.close()
    hdrs = {**cookie, "Content-Type": FORM_CT}

    def send(action, **form):
        data = urllib.parse.urlencode({"token": TOKEN, **form}).encode()
        status, _h, body = _relay(relay_srv, "POST", f"/settings/links/{action}", hdrs, data, origin=ORIGIN)
        assert status == 200, body
        return json.loads(body)
    _s, _h, page = _relay(relay_srv, "GET", "/settings", cookie, origin=ORIGIN)
    page = page.decode()
    card = page[page.index('id="sec-links"'):]
    for rid, u in zip(ids, urls):
        row = card[card.index(f'data-id="{rid}"'):]
        assert _html.unescape(re.search(r'name="url" value="([^"]*)"', row).group(1)) == u           # 고치는 칸
        assert u in _html.unescape(re.sub(r"<!--.*?-->", "", row[:row.index("</summary>")])), u       # 보이는 주소
        got = send("remove", id=rid)["card"]
        undo = json.loads(_html.unescape(re.search(r'data-a="undo"[^>]*data-f="([^"]*)"', got).group(1)))
        assert json.loads(undo["row"])["url"] == u
        send("restore", row=undo["row"], at=undo["at"])
    conn = tracker.connect()
    try:
        assert [r["url"] for r in mylinks.load(conn)] == urls
    finally:
        conn.close()
