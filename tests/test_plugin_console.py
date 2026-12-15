"""플러그인 배선(이슈 #929) — 콘솔이 플러그인 라우트를 옛 사슬과 같은 꼴로 내는지, 꺼진 플러그인이
콘솔을 막지 않는지 잰다. 가짜 플러그인은 콘솔 표의 사본에 싣는다(진짜 표를 더럽히지 않는다).
켜고 끄는 경우는 콘솔 import 자체가 갈리므로 자식 프로세스에서 잰다."""
import inspect
import json
import os
import subprocess
import sys

import pytest

import console
import plugin_registry
import routes
from helpers import LiveConsole

TOKEN = "plugin-console-token"
WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORM = {"Content-Type": "application/x-www-form-urlencoded"}

FAKE = '''
def page(path, q, token=""):
    if q.get("csv"):
        return 200, "a,b", "text/csv; charset=utf-8"
    return 200, "<p>x929 " + ("tok" if token else "none") + "</p>", None

def query(path, form, token=""):
    return 200, "<p>q929 " + (form.get("sql") or [""])[0] + "</p>", None

CLOSED = []
LIVE = []      # 쥐고 있어야 GC 가 대신 닫아 주지 않는다 — 닫힘은 어댑터의 close() 몫이다

def sub(path, q, token=""):
    return 200, "<p>sub " + path + " " + (q.get("k") or [""])[0] + "</p>", None

def stream(path, q, token=""):
    def chunks():
        try:
            yield b"data: 1\\n\\n"
            yield b"data: 2\\n\\n"
            if path.endswith("/boom"):
                raise RuntimeError("mid-stream")
            yield b"data: 3\\n\\n"
        finally:
            CLOSED.append(path)
    LIVE.append(chunks())
    return 200, LIVE[-1], "text/event-stream; charset=utf-8"

def register(reg):
    reg.get("/x929", page)
    reg.post("/x929/q", query, resp="plain")
    reg.prefix("/x929/p/", sub)
    reg.prefix("/x929/s/", stream)
'''


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(console, "GET_ROUTES", routes.Registry(console.GET_ROUTES.routes()))
    monkeypatch.setattr(console, "POST_ROUTES", routes.Registry(console.POST_ROUTES.routes()))
    d = tmp_path / "plugins" / "fake929"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(FAKE, encoding="utf-8")
    path = list(sys.path)
    res = plugin_registry.load_all(plugin_registry.Host(
        route=console._plugin_route,
        tables={"GET": console.GET_ROUTES, "POST": console.POST_ROUTES},
        check_menu=lambda items: None, add_menu=lambda items: None),
        plugins_dir=str(tmp_path / "plugins"), env={}, configured=None)
    assert [(r.name, r.state) for r in res] == [("fake929", "loaded")]
    with LiveConsole() as lc:
        yield lc
    sys.path[:] = path
    sys.modules.pop("wdplugin_fake929", None)


def _ctype(h):
    return (h.get("content-type") or "").split(";")[0]


HIJACK = ("def page(path, q, token=''):\n    return 200, '<p>hijack</p>', None\n"
          "def register(reg):\n    reg.{call}\n")


@pytest.mark.parametrize("call, taken", [("get('/issues', page)", "/issues"), ("post('/settings', page)", "/settings"),
                                         ("get('/infra', page)", "/infra"), ("get('/field', page)", "/field")])
def test_plugin_cannot_hijack_a_core_screen_address(tmp_path, monkeypatch, call, taken):
    """라우트 표는 손으로 가르는 핵심 화면보다 먼저 맞는다 — 핵심 메뉴 주소를 등록한 플러그인은 그것만 꺼지고
    표에는 아무 행도 안 남는다. 다른 플러그인은 그대로 실린다."""
    monkeypatch.setattr(console, "GET_ROUTES", routes.Registry(console.GET_ROUTES.routes()))
    monkeypatch.setattr(console, "POST_ROUTES", routes.Registry(console.POST_ROUTES.routes()))
    before = (len(console.GET_ROUTES.routes()), len(console.POST_ROUTES.routes()))
    for name, src in (("grab929", HIJACK.format(call=call)), ("fine929", FAKE)):
        d = tmp_path / "plugins" / name
        d.mkdir(parents=True)
        (d / "plugin.py").write_text(src, encoding="utf-8")
    path = list(sys.path)
    try:
        res = plugin_registry.load_all(plugin_registry.Host(
            route=console._plugin_route,
            tables={"GET": console.GET_ROUTES, "POST": console.POST_ROUTES},
            check_menu=lambda items: None, add_menu=lambda items: None),
            plugins_dir=str(tmp_path / "plugins"), env={}, configured=None)
    finally:
        sys.path[:] = path
    got = {r.name: r for r in res}
    assert got["grab929"].state == "failed" and f"핵심 화면 주소를 가로챈다: {taken}" in got["grab929"].reason
    assert got["fine929"].state == "loaded"
    assert console.GET_ROUTES.resolve("GET", taken) is None and console.POST_ROUTES.resolve("POST", taken) is None
    assert (len(console.GET_ROUTES.routes()), len(console.POST_ROUTES.routes())) == (before[0] + 3, before[1] + 1)
    for name in ("grab929", "fine929"):
        sys.modules.pop(f"wdplugin_{name}", None)


@pytest.mark.parametrize("call, taken", [("prefix('/issues/', page)", "/issues/"), ("get('/issues/5', page)", "/issues/"),
                                         ("post('/inbox/x', page)", "/inbox/"), ("prefix('/batch/', page)", "/batch/"),
                                         ("prefix('/decisions/', page)", "/decisions/"),
                                         ("post('/decisions/x', page)", "/decisions/"),
                                         ("get('/api/whatever', page)", "/api/"), ("get('/sw.js', page)", "/sw.js"),
                                         ("get('/favicon.ico', page)", "/favicon.ico"), ("post('/op', page)", "/op"),
                                         ("get('/mark/batch', page)", "/mark/"),
                                         ("get('/search', page)", "/search"), ("prefix('/search/', page)", "/search/"),
                                         ("prefix('/i', page)", None)])
def test_plugin_cannot_hijack_a_core_subtree(tmp_path, monkeypatch, call, taken):
    """핵심이 손으로 가르는 하위 주소 묶음(`CORE_SUBTREES`)은 접두로 덮어도, 그 아래 정확 주소로도 못 건다.
    (`/i` 같은 접두는 `/` 로 안 끝나 등록 자체가 거절 — 이유는 다르다.)"""
    monkeypatch.setattr(console, "GET_ROUTES", routes.Registry(console.GET_ROUTES.routes()))
    monkeypatch.setattr(console, "POST_ROUTES", routes.Registry(console.POST_ROUTES.routes()))
    d = tmp_path / "plugins" / "grab929"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(HIJACK.format(call=call), encoding="utf-8")
    path = list(sys.path)
    try:
        res = plugin_registry.load_all(plugin_registry.Host(
            route=console._plugin_route,
            tables={"GET": console.GET_ROUTES, "POST": console.POST_ROUTES},
            check_menu=lambda items: None, add_menu=lambda items: None),
            plugins_dir=str(tmp_path / "plugins"), env={}, configured=None)
    finally:
        sys.path[:] = path
        sys.modules.pop("wdplugin_grab929", None)
    assert res[0].state == "failed"
    if taken:
        assert f"핵심 화면 주소를 가로챈다: {taken}" in res[0].reason


def test_plugin_paths_under_group_keys_still_load(tmp_path, monkeypatch):
    """`/infra` 같은 그룹 키 아래 플러그인 주소(개인 `/infra/claude`)와 `/fragment/<이름>` 은 약속 안이다."""
    monkeypatch.setattr(console, "GET_ROUTES", routes.Registry(console.GET_ROUTES.routes()))
    monkeypatch.setattr(console, "POST_ROUTES", routes.Registry(console.POST_ROUTES.routes()))
    d = tmp_path / "plugins" / "ok929"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(
        "def page(path, q, token=''):\n    return 200, '<p>x</p>', None\n"
        "def register(reg):\n    reg.get('/infra/mine929', page)\n    reg.get('/fragment/mine929', page)\n"
        "    reg.prefix('/infra/mine929/', page)\n", encoding="utf-8")
    path = list(sys.path)
    try:
        res = plugin_registry.load_all(plugin_registry.Host(
            route=console._plugin_route,
            tables={"GET": console.GET_ROUTES, "POST": console.POST_ROUTES},
            check_menu=lambda items: None, add_menu=lambda items: None),
            plugins_dir=str(tmp_path / "plugins"), env={}, configured=None)
    finally:
        sys.path[:] = path
        sys.modules.pop("wdplugin_ok929", None)
    assert [(r.name, r.state) for r in res] == [("ok929", "loaded")]


def test_core_screens_are_taken_before_plugins_load():
    """실린 플러그인이 메뉴에 올린 화면(`/meetings` 등)은 핵심 주소에 안 든다."""
    assert {"/", "/issues", "/infra", "/settings", "/field", "/sessions", "/show"} <= console.CORE_SCREENS
    assert not {"/meetings", "/gitbench", "/assist", "/briefing"} & console.CORE_SCREENS


def test_plugin_get_page_goes_through_the_common_html_tail(fake):
    s, h, body = fake.request("GET", "/x929", {}, b"")
    assert (s, _ctype(h)) == (200, "text/html") and "x929 tok" in body


def test_plugin_get_with_ctype_sends_bytes_with_nosniff(fake):
    s, h, body = fake.request("GET", "/x929?csv=1", {}, b"")
    assert (s, _ctype(h), body) == (200, "text/csv", "a,b")
    assert h.get("x-content-type-options") == "nosniff"


def test_plugin_post_checks_the_form_token_and_answers_in_its_resp_family(fake):
    s, h, _ = fake.request("POST", "/x929/q", FORM, b"token=wrong&sql=1")
    assert (s, _ctype(h)) == (403, "text/plain")
    s, h, _ = fake.request("POST", "/x929/q", {**FORM, "Content-Length": str(10 ** 9)}, b"")
    assert (s, _ctype(h)) == (413, "text/plain")
    s, h, body = fake.request("POST", "/x929/q", FORM, f"token={TOKEN}&sql=select".encode())
    assert (s, _ctype(h)) == (200, "text/html") and "q929 select" in body


def test_prefix_route_registered_by_plugin_is_matched(fake):
    """`reg.prefix` 행은 GET 표의 접두 행이고, 페이지 함수 계약은 정확 경로와 같다(판 B Task 7).
    접두는 끝 `/` 까지라 맨 경로(`/x929/p`)는 안 받는다 — 핵심 `/ai` 흡수 리다이렉트(옛 사슬의
    정확 경로)가 Task 8 의 mangru 접두(`/ai/s/`) 옆에서 사는 것도 같은 까닭이다."""
    row = console.GET_ROUTES.resolve("GET", "/x929/p/a/b")
    assert (row.kind, row.pattern, row.name) == ("prefix", "/x929/p/", "fake929:/x929/p/")
    s, h, body = fake.request("GET", "/x929/p/a/b?k=v", {}, b"")
    assert (s, _ctype(h)) == (200, "text/html") and "sub /x929/p/a/b v" in body
    s, _h, _ = fake.request("GET", "/x929/p", {}, b"")
    assert s == 404
    s, h, _ = fake.request("GET", "/ai", {}, b"")
    assert (s, h.get("location")) == (302, console.ABSORBED["/ai"])


class _Wire:
    """소켓 쓰기 쪽(wfile) 기록기. `fail_on` 조각을 쓰면 클라이언트가 떠난 것처럼 던진다."""

    def __init__(self, fail_on=None):
        self.ops, self.fail_on = [], fail_on

    def write(self, data):
        if self.fail_on is not None and data == self.fail_on:
            raise BrokenPipeError("client gone")
        self.ops.append(("write", bytes(data)))

    def flush(self):
        self.ops.append(("flush",))

    def raw(self):
        return b"".join(op[1] for op in self.ops if op[0] == "write")


def _drive_get(path, wire):
    """진짜 `Handler.do_GET` 을 소켓 없이 돈다 — 응답이 전부 `wire` 에 쓰인다."""
    h = console.Handler.__new__(console.Handler)
    h.wfile, h.path, h.command = wire, path, "GET"
    h.request_version, h.requestline = "HTTP/1.1", f"GET {path} HTTP/1.1"
    h.headers, h.client_address = {}, ("127.0.0.1", 0)
    h.do_GET()


def test_stream_body_is_flushed_per_chunk_and_never_turns_into_500(fake):
    """페이지 함수가 바이트 조각 이터레이터를 내면 어댑터가 200 헤더 뒤 조각마다 write+flush 한다.
    헤더가 나간 뒤의 예외(이터레이터가 던짐, 클라이언트가 떠나 쓰기가 던짐)는 어느 것도 do_GET 의
    `_send(500)` 로 돌아가지 않고, 이터레이터는 어느 갈래로 끝나든 닫힌다(Task 8 의 SSE 프록시가
    업스트림을 거기서 닫는다)."""
    closed = sys.modules["wdplugin_fake929"].CLOSED
    # 끝까지 — 진짜 소켓으로 받으면 세 조각이 다 온다.
    s, h, body = fake.request("GET", "/x929/s/ok", {}, b"")
    assert (s, _ctype(h)) == (200, "text/event-stream")
    assert body == "data: 1\n\ndata: 2\n\ndata: 3\n\n"
    assert h.get("cache-control") == "no-cache" and h.get("x-content-type-options") == "nosniff"

    # 이터레이터가 중간에 던진다.
    wire = _Wire()
    _drive_get("/x929/s/boom", wire)
    head = wire.ops[0][1]
    assert head.startswith(b"HTTP/1.0 200 ") and b"text/event-stream" in head
    assert wire.ops[1:] == [("write", b"data: 1\n\n"), ("flush",),
                            ("write", b"data: 2\n\n"), ("flush",)]
    assert wire.raw().count(b"HTTP/1.0 ") == 1 and b" 500 " not in wire.raw()
    assert closed[-1] == "/x929/s/boom"

    # 클라이언트가 떠나 둘째 조각 쓰기가 던진다.
    wire = _Wire(fail_on=b"data: 2\n\n")
    _drive_get("/x929/s/gone", wire)
    assert wire.ops[1:] == [("write", b"data: 1\n\n"), ("flush",)]
    assert wire.raw().count(b"HTTP/1.0 ") == 1 and b" 500 " not in wire.raw()
    assert closed[-1] == "/x929/s/gone"



def test_stream_audit_log_failure_after_headers_is_not_a_500(fake, monkeypatch, capsys):
    """감사 로그(`_log`)도 헤더가 나간 **뒤**에 돈다 — 던져도 do_GET 의 `_send(500)` 로 가지 않고
    스트림은 계속 흐른다(판 B Task 7 리뷰). 「헤더 뒤 500 없음」이 구조로 서야 한다."""
    def broken_log(*a, **k):
        raise OSError("ops.log 쓰기 실패")
    monkeypatch.setattr(console, "_log", broken_log)
    wire = _Wire()
    _drive_get("/x929/s/ok", wire)
    assert wire.raw().count(b"HTTP/1.0 ") == 1 and b" 500 " not in wire.raw()
    assert wire.raw().endswith(b"data: 1\n\ndata: 2\n\ndata: 3\n\n")
    assert "ops.log 쓰기 실패" in capsys.readouterr().err
    assert sys.modules["wdplugin_fake929"].CLOSED[-1] == "/x929/s/ok"

def test_main_reports_plugin_failures_after_hotkeys_warm():
    src = inspect.getsource(console.main)
    assert src.index("hotkeys.warm()") < src.index("plugin_registry.report(PLUGINS)")


def _console_state(tmp_path, env, prelude=""):
    """자식 프로세스에서 console 을 import 한 뒤의 등록 상태(JSON)."""
    code = prelude + (
        "import json, console, ui, plugin_registry, sessionref\n"
        "print(json.dumps({'plugins': [[r.name, r.state, r.reason] for r in console.PLUGINS],"
        " 'ai': console.GET_ROUTES.resolve('GET', '/ai/s/a/b') is not None,"
        " 'sessions': sessionref.NAME in plugin_registry.PROVIDERS,"
        " 'core_posts': len(console.POST_ROUTES.routes())}))\n")
    # 켤 목록과 바깥 경로는 이 테스트가 준 것만 쓴다 — 셸에 남은 값을 물려받지 않게.
    full = {k: v for k, v in os.environ.items()
            if k not in ("WATCHDOG_PLUGINS", "WATCHDOG_PLUGIN_PATH")}
    full.update({"WATCHDOG_TRACKER_DB": str(tmp_path / "t.db"), **env})
    p = subprocess.run([sys.executable, "-c", code], cwd=WD, env=full,
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1]), p.stderr


def test_mangru_off_leaves_no_session_route_or_provider(tmp_path):
    """개인 플러그인 경로를 비우면(`WATCHDOG_PLUGIN_PATH=`) mangru 가 없다 — `/ai/s/…` 행도 세션 제공자도
    없고, 그것은 실패가 아니다(「플러그인 꺼짐」 0). 콘솔의 옛 임시 제공자 줄이 남아 있으면 여기서 선다."""
    st, err = _console_state(tmp_path, {"WATCHDOG_PLUGIN_PATH": ""})
    assert "mangru" not in [name for name, _s, _r in st["plugins"]]
    assert (st["ai"], st["sessions"]) == (False, False)
    assert "플러그인 꺼짐" not in err


# 프로젝트 플러그인의 배선 셋(옛 `/db` 라우트·메뉴가 없음, 끄기, import 실패)은 `plugins/edgesquare/tests/
# test_esq_plugin_console.py` 로, 개인 경로에서 mangru 를 켜는 그물은 개인 쪽 mangru tests 로 옮겼다
# (4단계 판 A — 관제소 레인은 두 플러그인 없이 돈다).
