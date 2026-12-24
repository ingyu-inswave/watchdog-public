"""미리 짓기 대상의 그리기 한 자리 `console.render_target`(이슈 #20060 판 3 작업 3).

라우트가 낸 본문과 `render_target(열쇠, target_ctx(열쇠))` 본문이 같은 바이트인지 대상마다 잰다. 그리는 사이 시각이 넘어가
(초·분 경계, 첫 라우트의 열람 기록·캐시 데우기) 갈릴 수 있어 A(직접) → B(라우트) → A′(직접)로 재고, A == A′ 일 때만 B 와 견준다(세 번까지).
그리고 — 심은 스레드 지역 값이 끝나면(예외여도) 심기 전으로 돌아가는지, ctx 가 JSON 을 오가도 같은 바이트인지."""
import json
import re
import time

import pytest

import auth
import changes
import config
import console
import flow_view
import tracker
import ui
from helpers import LiveConsole

ROW = {"id": "deadbeef", "kind": "background", "state": "working", "name": "#1 일"}


def _wipe_locals():
    for obj, names in console._TARGET_LOCALS:
        for n in names:
            if hasattr(obj, n):
                delattr(obj, n)


@pytest.fixture(autouse=True)
def _clean_thread_locals():
    """한 워커가 시험 여럿을 같은 스레드에서 돌린다 — 앞 시험(`test_chrome` 의 `ui.set_chrome(True)` 등)이 남긴 스레드
    지역 값을 「심기 전」으로 보면 정리 시험이 남의 값에 진다(발행 레인 실측, 이슈 #20084). 들머리·끝에서 비운다."""
    _wipe_locals()
    yield
    _wipe_locals()


@pytest.fixture
def env(monkeypatch):
    """이슈 하나, 데운 세션 캐시, 감시기 없음(번호 `(BOOT, 0)`), 갱신 걸기 막음."""
    monkeypatch.setattr(changes, "_W", None)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "미리 짓기 이슈", body="본문", state="doing", prio="high", size="M")
    finally:
        conn.close()
    saved = dict(console._agents_cache)
    console._agents_cache.update(rows={ROW["id"]: ROW}, at=time.time(), err=None)
    try:
        with LiveConsole() as lc:
            yield lc, iid
    finally:
        console._agents_cache.clear()
        console._agents_cache.update(saved)


def _direct(path):
    key = (path, None, True, None)
    return console.render_target(key, console.target_ctx(key))


def _still(got):
    """머지 띠의 지금 시각(`data-mpnow`, epoch 초)만 지운 (코드, 본문) — 바쁜 기계에서는 그리기 한 번이 1초를 넘어 세 번 다 흔들린다."""
    return got[0], re.sub(r'data-mpnow="\d+"', 'data-mpnow="0"', got[1])


def _same(lc, path):
    for _ in range(3):
        a = _still(_direct(path))
        code, body = _still(lc.get(path))
        a2 = _still(_direct(path))
        if a == a2:
            assert (code, body) == a, path
            return a
    pytest.fail(f"직접 그리기가 세 번 다 흔들렸다: {path}")


def _targets(iid):
    return ["/issues", "/merge", f"/issues/{iid}", "/field"]     # `/field` 는 기술지원 창(이슈 #20242)


def test_route_body_is_render_target_body(env):
    lc, iid = env
    for path in _targets(iid):
        code, body = _same(lc, path)
        assert code == 200 and body, path
    assert "미리 짓기 이슈" in _direct(f"/issues/{iid}")[1]


def test_slot_form_is_the_slot_route_body(env):
    """칸 꼴(이슈 #20088) — 열쇠의 `"slot"` 이 라우트의 `wdslot=1` 과 같은 본문을 내고, 그린 뒤 칸 표시가 남지 않는다."""
    lc, iid = env
    for path in ("/issues", "/merge", f"/issues/{iid}"):
        key = (path, None, "slot", None)
        for _ in range(3):
            a = _still(console.render_target(key, console.target_ctx(key)))
            got = _still(lc.get(path + "?wdslot=1"))
            if a == _still(console.render_target(key, console.target_ctx(key))):
                break
        assert got == a and '<body class="slot"' in a[1] and '<body class="slot"' not in _direct(path)[1], path
    assert not ui.slot_on()


def test_target_kind():
    assert [console.target_kind(p) for p in ("/issues", "/merge", "/issues/7", "/issues/7/", "/field")] == \
        ["issues", "merge", "detail", "detail", "field"]
    # `/` 는 이슈로 302 하고 옛 「지금」 조각은 빈 조각이다(#20145 판 2) — 미리 짓지 않는다
    for p in ("/", "/now/cards", "/now/next", "/delegate/card", "/field/start", "/field/x",
              "/issues/7/panel", "/issues/flow", "/delegate", "/todos/next", "/code", "/issues/x"):
        assert console.target_kind(p) is None, p
    with pytest.raises(ValueError):
        console.render_target(("/code", None, True, None), {"stamp": ["b", 0]})


def test_ctx_round_trips_through_json(env):
    _lc, iid = env
    for path in _targets(iid):
        key = (path, None, True, None)
        ctx = console.target_ctx(key)
        want = console.render_target(key, ctx)
        key2, ctx2 = json.loads(json.dumps([key, ctx]))
        assert isinstance(key2, list) and isinstance(ctx2["stamp"], list)
        got = console.render_target(key2, ctx2)
        if got != want:                                    # 시각이 넘어갔으면 한 번 더
            want = console.render_target(key, ctx)
            got = console.render_target(key2, ctx2)
        assert got == want, path


def test_ctx_schema(env):
    _lc, iid = env
    ctx = console.target_ctx((f"/issues/{iid}", None, True, None))
    assert set(ctx) == {"token", "stamp", "dv", "agents", "shell", "fails", "repos", "day"}
    assert ctx["repos"] == {"gen": config.REPOS_GEN, "default": config.MERGE_REPO_DEFAULT}       # 등록 판(이슈 #20089)
    assert ctx["token"] == "tok" and ctx["stamp"] == [changes.BOOT, 0] and ctx["dv"] is None
    assert ctx["agents"]["rows"] == {ROW["id"]: ROW} and ctx["agents"]["error"] == ""
    assert set(ctx["agents"]) == {"rows", "error", "at", "gen"}
    assert set(ctx["shell"]) == {"hk", "mine", "home", "domain", "domain_up", "tools", "names", "view", "popout", "deskwin", "slot", "retap", "links", "find", "phone", "fab"} and set(ctx["shell"]["hk"]) == {"map", "on", "promo"}
    assert console.target_ready((f"/issues/{iid}", None, True, None), ctx)


def test_empty_or_stale_cache_is_not_ready(env):
    """세션 목록 캐시가 비었거나 `PANEL_AGENTS_AGE` 를 넘었으면 ctx 의 agents 가 None — 상세·`/merge` 는 짓지 않는다."""
    _lc, iid = env
    console._agents_cache.update(at=time.time() - console.PANEL_AGENTS_AGE - 1)
    ctx = console.target_ctx(("/merge", None, True, None))
    assert ctx["agents"] is None
    assert not console.target_ready(("/merge", None, True, None), ctx)
    assert not console.target_ready((f"/issues/{iid}", None, True, None), ctx)
    assert console.target_ready(("/issues", None, True, None), ctx) and not console.target_ready(("/now/cards", None, True, None), ctx)
    console._agents_cache.update(rows=None)
    assert console.target_ctx(("/merge", None, True, None))["agents"] is None


def test_stamp_comes_from_ctx():
    """`<body>` 의 신선도 번호는 ctx 값이다 — 짓기 프로세스의 기동 id 가 아니라 콘솔이 실어 보낸 것."""
    key = ("/issues", None, True, None)
    ctx = {**console.target_ctx(key), "stamp": ["b9", 7], "dv": [2, 41]}
    _code, body = console.render_target(key, ctx)
    assert 'data-fresh-seq="7" data-fresh-boot="b9"' in body


def _locals():
    out = {}
    for obj, names in console._TARGET_LOCALS:
        for n in names:
            out[(id(obj), n)] = getattr(obj, n, None)
    return out


def _assert_clear():
    assert getattr(auth._REQ, "principal", None) is None and getattr(auth._REQ, "resolver", None) is None
    assert getattr(auth._REQ, "token", None) is None and not getattr(auth._REQ, "caller", "")
    assert not config.request_is_relay() and getattr(config._RB, "origin", "") == ""
    assert getattr(ui._REQ, "chrome", None) is None and ui.request_path() is None and getattr(ui._REQ, "hk", None) is None
    assert getattr(changes._REQ, "held", None) is None and getattr(changes._REQ, "dv", None) is None
    assert getattr(ui._REQ, "scope", None) is None and getattr(ui._REQ, "peek", None) is None


def test_locals_are_cleared_after_render(monkeypatch):
    monkeypatch.setattr(changes, "_W", None)
    _assert_clear()
    key = ("/issues", "/watchdog/c/alice", False, None)
    ctx = console.target_ctx(key)
    code, body = console.render_target(key, ctx)
    assert code == 200 and body
    _assert_clear()


def test_locals_are_cleared_on_exception(monkeypatch):
    monkeypatch.setattr(changes, "_W", None)
    seen = {}

    def boom(token, **_kw):
        seen.update(base=config.base_path(), chrome=ui.chrome_on(), stamp=changes.stamp(), dv=changes.dv_key(),
                    token=auth.page_token(), path=ui.request_path(), hk=ui.hotkeys())
        raise RuntimeError("그리기 실패")
    monkeypatch.setattr(flow_view, "render_page", boom)
    key = ("/issues", "/watchdog/c/alice", False, None)
    ctx = {**console.target_ctx(key), "token": "T2", "stamp": ["bb", 3], "dv": [1, 9],
           "shell": {"hk": {"map": {"/x": "q"}, "on": True, "promo": False}, "mine": [], "home": ""}}
    with pytest.raises(RuntimeError, match="그리기 실패"):
        console.render_target(key, ctx)
    assert seen == {"base": "/watchdog/c/alice", "chrome": False, "stamp": ("bb", 3), "dv": (1, 9), "token": "T2",
                    "path": "/issues", "hk": {"/x": "q"}}
    _assert_clear()


def test_request_locals_are_restored(monkeypatch):
    """라우트 안에서 부르면 그 요청의 값으로 돌아간다 — 보내기(`_send_bytes` 의 사외 바꿔 쓰기)와 로그가 요청 값을 그대로 본다."""
    monkeypatch.setattr(changes, "_W", None)
    hdrs = {"X-Watchdog-Token": "x"}
    auth.bind_request(hdrs)
    config.set_request_base("/watchdog/c/bob", "https://out.example")
    ui.set_chrome(True)
    ui.set_request_path("/issues")
    changes.begin()
    try:
        before = _locals()
        console.render_target(("/issues", "/watchdog/c/bob", True, None), console.target_ctx(("/issues", None, True, None)))
        assert _locals() == before
        assert config.request_outside_base() == "https://out.example/watchdog/c/bob"
    finally:
        config.set_request_base(None)
        auth.clear()
        changes.end()
        ui.set_request_path(None)
        del ui._REQ.chrome
        for n in ("token",):
            if hasattr(auth._REQ, n):
                delattr(auth._REQ, n)


def test_relay_prefix_is_planted():
    key = ("/issues", "/watchdog/c/alice", True, None)
    _code, body = console.render_target(key, console.target_ctx(key))
    assert "/watchdog/c/alice/issues" in body
    assert not config.request_is_relay()


def _relay_get(path, prefix):
    """사외 길 요청 하나를 실제 `console.Handler` 에 넣는다(`test_base_path._relay` 꼴) → (상태, 본문 str)."""
    import http.client
    import socket

    import tlsserve
    srv = tlsserve.Server(("127.0.0.1", 0), console.Handler)
    a, b = socket.socketpair()
    try:
        th = srv.serve_inproc(a, tlsserve.RelayAddr(3, prefix, ""))
        try:
            b.settimeout(10)
            b.sendall(f"GET {path} HTTP/1.1\r\nHost: relay\r\nConnection: close\r\n\r\n".encode())
            b.shutdown(socket.SHUT_WR)
            resp = http.client.HTTPResponse(b, method="GET")
            resp.begin()
            return resp.status, resp.read().decode()
        finally:
            th.join(10)
            b.close()
    finally:
        srv.server_close()


def _outside(body, prefix):
    """보낼 때의 사외 바꿔 쓰기(`config.outside_rewrite`, 라우트의 `_send_bytes` 몫 — 그리기 밖이다)."""
    config.set_request_base(prefix, "")
    try:
        return config.outside_rewrite(body.encode(), "text/html; charset=utf-8").decode()
    finally:
        config.set_request_base(None)


def test_relay_route_body_is_render_target_body(env):
    """사외 길 열쇠(접두)도 라우트 본문과 같다 — 접두가 열쇠의 몫인 까닭. 절대 주소 바꿔 쓰기는 보낼 때 몫이라 견주기 전에 같게 입힌다."""
    _lc, iid = env
    prefix = "/watchdog/c/alice"
    for path in ("/issues", "/merge", f"/issues/{iid}"):
        key = (path, prefix, True, None)
        for _ in range(3):
            a = console.render_target(key, console.target_ctx(key))
            got = _relay_get(path, prefix)
            if a == console.render_target(key, console.target_ctx(key)):
                break
        assert got == (a[0], _outside(a[1], prefix)), path
        assert f"{prefix}/" in a[1], path


def test_adopt_shell_only_in_worker(monkeypatch):
    """내 메뉴·첫 화면 프로세스 캐시는 `adopt_shell=True`(짓기 프로세스)일 때만 ctx 값으로 갈아 끼운다 — 콘솔은 주인이라 안 끼운다."""
    for name in ("_MINE", "_HOME", "_TOOLS", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    ui.set_mine(ui._MINE)     # 기동의 `mymenu.warm` 꼴 — import 때 manifest 는 플러그인을 싣기 전 모집단이라 바탕을 맞춘다
    key = ("/issues", None, True, None)
    ctx = console.target_ctx(key)
    want = console.render_target(key, ctx)
    ui.set_mine(("/issues", "/merge"))
    ui.set_home("/issues")
    ui.set_tools([("/infra", ["/batch"])], ["/dashboard"])            # 「도구 모두」 차례·숨김(이슈 #20252)
    other = console.render_target(key, ctx)
    assert other != want and ui._MINE == ("/issues", "/merge")      # 콘솔 몫: 캐시를 안 건드린다
    assert ui.tools_hidden() == {"/dashboard"}
    got = console.render_target(key, ctx, adopt_shell=True)
    assert ui._MINE == tuple(ctx["shell"]["mine"]) and ui._HOME == ctx["shell"]["home"]
    assert ui.tools_shell() == ctx["shell"]["tools"]
    # 분 경계를 넘으면 상대 시각 글자가 바뀐다 — 그때는 갈아 끼운 뒤(캐시 = ctx 값) 다시 그린 것과 견준다
    assert got == want or got == console.render_target(key, ctx)


def test_adopt_shell_takes_popout():
    """따로 열기 단추·창 크기(이슈 #20297)도 셸 값이다 — 짓기 프로세스는 ctx 값으로 갈아 끼우고, 콘솔은 안 끼운다."""
    key = ("/issues", None, True, None)
    try:
        ui.set_popout(True, "mid")
        ctx = console.target_ctx(key)
        assert ctx["shell"]["popout"] == {"btn": True, "size": "mid", "code": True, "link": True}
        ctx["shell"]["popout"] = {"btn": False, "size": "wide", "code": False, "link": False}
        console.render_target(key, ctx)
        assert ui.popout_shell() == {"btn": True, "size": "mid", "code": True, "link": True}          # 콘솔 몫: 캐시를 안 건드린다
        console.render_target(key, ctx, adopt_shell=True)
        assert ui.popout_shell() == {"btn": False, "size": "wide", "code": False, "link": False}
    finally:
        ui.set_popout(True, "mid")


def test_tools_reach_the_worker_and_change_the_prebuild_fingerprint(monkeypatch):
    """「도구 모두」 숨김이 미리 지은 화면에도 서고(짓기 프로세스가 셸 값을 끼운다), 그 값만 바뀌어도 지문이 바뀌어 다시 짓는다(이슈 #20252)."""
    for name in ("_MINE", "_HOME", "_TOOLS", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    ui.set_mine(("/issues", "/merge"))
    key = ("/issues", None, True, None)
    ui.set_tools((), ())
    before = console.target_ctx(key)
    ui.set_tools((), ["/dashboard"])
    after = console.target_ctx(key)
    assert after["shell"]["tools"] == {"order": [], "hide": ["/dashboard"]}
    before["dv"] = after["dv"] = [1, 1]                              # DB 번호는 같다 — 셸 값만 다르다
    assert None is not console._pb_state(before, 0, key) != console._pb_state(after, 0, key)
    ui.set_tools((), ())                                             # 짓기 프로세스는 옛 값을 들고 있다
    body = console.render_target(key, after, adopt_shell=True)[1]
    assert ui.tools_hidden() == {"/dashboard"}
    assert 'class="ditem sub tfold" href="/dashboard"' not in body


# ── 보는 저장소(이슈 #20179 판 4 작업 4) ───────────────────────────────────────────────────────────────

def test_scope_is_planted_from_key_and_restored(monkeypatch):
    """열쇠 넷째 칸(기억한 범위)이 그리는 동안 `ui.scope()` 다. 질의 없이 미리 짓는 화면이라 잠시 보기는 없다 — 부르는 스레드에
    잠시 보기가 있어도 지은 본문에 새지 않는다. 라우트의 질의 붙은 주소(`q`)면 그 요청의 잠시 보기를 둔다. 그린 뒤 요청 값으로 돌아간다."""
    import scope
    monkeypatch.setattr(changes, "_W", None)
    seen = {}

    def probe(token, **_kw):
        seen.update(scope=ui.scope(), peek=ui.peek(), shown=ui.shown_scope())
        return "x"
    monkeypatch.setattr(flow_view, "render_page", probe)
    key = ("/issues", None, True, "aa")
    ui.set_scope("bb", scope.PEEK_ALL)
    try:
        console.render_target(key, console.target_ctx(key))
        assert seen == {"scope": "aa", "peek": None, "shown": "aa"}
        assert (ui.scope(), ui.peek()) == ("bb", scope.PEEK_ALL)
        ui.set_scope("aa", "cc")
        console.render_target(key, console.target_ctx(key), {"repo": ["cc"]})
        assert seen == {"scope": "aa", "peek": "cc", "shown": "cc"}
    finally:
        ui.clear_scope()
        del ui._REQ.scope, ui._REQ.peek
    console.render_target(key, console.target_ctx(key))
    _assert_clear()


def test_target_locals_carry_scope():
    names = [n for o, n in console._TARGET_LOCALS if o is ui._REQ][0]
    assert {"scope", "peek"} <= set(names)


def test_field_state_follows_the_day():
    """`/field` 는 오늘 날짜가 폼 기본값에 박힌다 — 날만 바뀌어도 미리 짓기 번호가 달라 다시 짓고, 그 날짜로 그린다(이슈 #20242).
    다른 대상의 번호는 날짜를 싣지 않는다(자정에 맨 `/issues` 를 다시 짓게 하지 않는다)."""
    key = ("/field", None, True, None)
    ctx = console.target_ctx(key)
    assert ctx["day"] == __import__("datetime").date.today().isoformat()
    ctx["dv"] = [1, 1]
    other = dict(ctx, day="2001-02-03")
    assert None is not console._pb_state(ctx, 0, key) != console._pb_state(other, 0, key)
    plain = ("/issues", None, True, None)
    assert console._pb_state(ctx, 0, plain) == console._pb_state(other, 0, plain)
    body = console.render_target(key, other)[1]
    assert 'name="date" value="2001-02-03"' in body


def test_field_query_draws_directly(env):
    """질의 붙은 `/field` 는 지금처럼 직접 그린다 — 같은 폼이 선다."""
    lc, _iid = env
    code, body = lc.get("/field?x=1")
    assert code == 200 and 'action="/field/start"' in body
