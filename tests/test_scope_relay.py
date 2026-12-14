"""사외 길은 탭이 들고 다닌다(이슈 #20179 판 6 작업 2 — r1 판단 52, 결정 20179.19 갈림길 1).

중계가 쿠키를 떼므로(`relayproto.REQ_DROP`) 사외 길 요청의 기억 값은 늘 비어 있다. 그래서 사외 길에서는 주소의 `repo=` 가 그 탭의 기억이다 —
`scope.entry` 가 그것을 기억 값으로 읽고 잠시 보기는 세우지 않는다(띠가 서지 않고 메뉴 숫자·표시줄도 그 값으로 센다). 서버는
`<html data-relay-scope="<낱말>">` 로 알리고, 머리에서 보는 저장소 스크립트를 먼저 실어 드로어 앞 스크립트(메뉴 숫자)의 첫 묻기에도 `repo=` 가
붙게 한다. 고르개 판 바닥은 「사외 길에서는 이 탭만 기억한다」다. 브라우저 쪽은 `test_scope_relay_js.py`."""
import re

import pytest

import config
import repos
import scope
import scope_picker
import tracker
import ui

RELAY = "/r/abc"


@pytest.fixture
def conn():
    c = tracker.connect()
    for key in ("aa", "bb-vapid"):
        repos.add(c, key, github=f"own/{key}", base="main")
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)
    monkeypatch.setattr(scope, "_PLUGIN_OTHER", [])        # 플러그인이 더한 SKIP 경로(`reg.scope_skip`) — 콘솔을 싣는 순서와 상관없이 같게
    monkeypatch.setattr(scope, "_PLUGIN_FOLLOW", [])       # 플러그인이 더한 따라가는 화면(`reg.scope_follow`) — 같은 까닭
    ui.clear_scope()
    ui.set_request_path(None)
    yield
    config.set_request_base(None)
    ui.clear_scope()
    ui.set_request_path(None)


@pytest.fixture
def relay():
    config.set_request_base(RELAY, None)
    yield
    config.set_request_base(None)


# ---------------------------------------------------------------- 들머리 — 중계 갈래

def test_relay_reads_the_query_as_the_tabs_memory(relay, conn):
    assert scope.entry({}, "repo=aa") == ("aa", None)
    assert scope.entry({}, "view=made&repo=bb-vapid") == ("bb-vapid", None)
    assert scope.entry({}, "repo=undecided") == ("", None)
    assert scope.entry({}, "repo=none") == (repos.NO_REPO, None)


def test_relay_never_peeks(relay, conn):
    """사외 길에는 기억과 다른 잠시 보기가 없다 — `repo=all`·모르는 값·빈 값은 모두 「전체」 기억이고 띠가 서지 않는다."""
    for q in ("repo=all", "repo=zz", "repo=", "repo=-", "x=1"):
        assert scope.entry({}, q) == (None, None), q


def test_relay_ignores_a_cookie_header(relay, conn):
    """중계가 쿠키를 떼므로 오지 않지만, 오더라도 사외 길의 기억은 주소다 — 쿠키가 탭의 값을 이기지 않는다."""
    assert scope.entry({"Cookie": "wd_repo_8097=aa"}, "repo=bb-vapid") == ("bb-vapid", None)
    assert scope.entry({"Cookie": "wd_repo_8097=aa"}, "") == (None, None)


def test_relay_without_query_opens_no_db(relay):
    def boom():
        raise AssertionError("질의가 없으면 DB 를 열지 않는다")
    assert scope.entry({"Cookie": "wd_repo_8097=aa"}, "", connect=boom) == (None, None)


def test_cookie_path_is_unchanged(conn):
    """쿠키가 있는 길은 종전대로 — 질의는 잠시 보기다."""
    assert scope.entry({"Cookie": "wd_repo_8097=aa"}, "repo=bb-vapid") == ("aa", "bb-vapid")
    assert scope.entry({}, "repo=aa") == (None, "aa")


# ---------------------------------------------------------------- 문서 표지 · 머리 스크립트

def test_relay_doc_attrs(relay):
    ui.set_scope("aa", None)
    assert ui.relay_doc_attrs() == ' data-relay-scope="aa"'
    ui.set_scope(None, None)
    assert ui.relay_doc_attrs() == ' data-relay-scope="all"'
    ui.set_scope(repos.NO_REPO, None)
    assert ui.relay_doc_attrs() == ' data-relay-scope="none"'


def test_cookie_path_has_no_relay_mark():
    ui.set_scope("aa", None)
    assert ui.relay_doc_attrs() == ""
    assert "data-relay-scope" not in ui.page("이슈", "<p>x</p>", active="/issues")
    assert ui.SCOPE_JS_URL not in ui.base_head()


def _page(path, query):
    ui.set_request_path(path)
    ui.set_request_query(query)
    return ui.page("이슈", "<p>본문</p>", active="/issues")


def test_relay_page_marks_the_html_and_draws_no_band(relay, conn):
    ui.set_scope(*scope.entry({}, "view=made&repo=aa"))
    html = _page("/issues", "view=made&repo=aa")
    assert re.search(r'<html lang="ko"[^>]* data-relay-scope="aa"[^>]*>', html)
    # 머리 「따로 열기」 툴팁(이슈 #20297 설계 3.1 「이 화면만 따로 창으로 연다」)은 잠시 보기 표지가 아니다 — 떼고 잰다
    assert "data-peek" not in html and "data-peek-band" not in html and "이 화면만" not in html.replace("이 화면만 따로 창으로 연다", "")
    assert 'data-scope-word="aa"' in html                     # 레일 고르개는 탭의 기억


def test_relay_head_loads_the_scope_script_before_the_drawer(relay, conn):
    """메뉴 숫자 스크립트는 드로어 끝에서 실리자마자 묻는다 — 그 묻기에 `repo=` 가 붙으려면 `fetch` 를 감싸는 스크립트가 먼저 서야 한다."""
    ui.set_scope("aa", None)
    html = _page("/issues", "repo=aa")
    head_js = f'<script src="{ui.addr(ui.SCOPE_JS_URL)}"></script>'
    assert head_js in ui.base_head()
    assert html.index(head_js) < html.index(ui.addr(ui.MENUCNT_JS_URL))


def test_relay_marks_both_shells(relay):
    import desk
    import stageshell
    ui.set_scope("aa", None)
    assert re.search(r'<html lang="ko"[^>]* data-relay-scope="aa"', desk.render_shell("/issues?repo=aa"))
    assert re.search(r'<html lang="ko"[^>]* data-relay-scope="aa"', stageshell.render_shell("/issues?repo=aa"))


# ---------------------------------------------------------------- 고르개 판 바닥

def test_picker_foot_on_relay_says_this_tab(relay, conn):
    html = scope_picker.render(conn, "aa", view={})
    assert "사외 길에서는 이 탭만 기억한다" in html and "이 기기에만 기억한다" not in html
    assert scope_picker.RELAY in html and scope_picker.FOLLOWS in html


def test_picker_foot_on_cookie_path_says_this_device(conn):
    html = scope_picker.render(conn, "aa", view={})
    assert scope_picker.DEVICE in html and "사외 길에서는" not in html


# ---------------------------------------------------------------- 고침 1 — `repo=` 가 다른 뜻인 경로 · Referer · 되돌려 보내기

def test_other_repo_routes_match_the_js_list():
    """`repo=` 를 다른 뜻으로 읽는 경로 목록은 서버(`scope.OTHER_REPO`)와 브라우저(`web/scope.js` `SKIP`) 둘이 같아야 한다."""
    m = re.search(r"var SKIP=/\^\\/\(([^)]*)\)\(\\/\|\$\)/;", str(ui.SCOPE_JS))
    assert m, "web/scope.js 의 SKIP 꼴이 바뀌었다"
    assert sorted("/" + x for x in m.group(1).split("|")) == sorted(scope.OTHER_REPO)
    for p in ("/code", "/code/files", "/code-inbox/targets", "/secretary", "/secretary/start", "/api/merge"):
        assert scope.other_repo(p), p
    for p in ("/codex", "/issues", "/merge", "/", "/merge/resume", "/apis"):
        assert not scope.other_repo(p), p


def test_carry_url():
    assert scope.carry_url("/decisions", "aa") == "/decisions?repo=aa"
    assert scope.carry_url("/issues/5?x=1#log", "none") == "/issues/5?x=1&repo=none#log"
    assert scope.carry_url("/merge?repo=bb", "aa") == "/merge?repo=bb"          # 이미 범위가 있는 주소는 그대로
    # `repo=` 가 다른 뜻인 경로는 따로 이름 `wdscope=` 로 잇는다(고침 2 — 코드·조수 화면 안에서 한 번 더 옮겨도 탭 범위가 남는다)
    assert scope.carry_url("/code", "aa") == "/code?wdscope=aa"
    assert scope.carry_url("/secretary/7", "aa") == "/secretary/7?wdscope=aa"
    assert scope.carry_url("/code?repo=bb", "aa") == "/code?repo=bb&wdscope=aa"   # 그 경로의 `repo=` 는 그대로 둔다
    assert scope.carry_url("/code?wdscope=bb", "aa") == "/code?wdscope=bb"
    assert scope.carry_url("/code", "all") == "/code"
    for word in ("all", "", None):
        assert scope.carry_url("/decisions", word) == "/decisions"
    for v in ("https://x/decisions", "//x/decisions", "decisions", None):
        assert scope.carry_url(v, "aa") == v


@pytest.fixture
def relay_o():
    config.set_request_base(RELAY, "https://o.test")
    yield
    config.set_request_base(None)


def _ref(q, path="/issues"):
    return {"Referer": f"https://o.test{RELAY}{path}" + (f"?{q}" if q else "")}


def test_relay_without_query_reads_the_same_origin_referer(relay_o, conn):
    """POST 폼(주소에 `repo=` 가 없다)은 탭이 보던 화면 — 같은 출처 `Referer` — 의 `repo=` 가 기억이다."""
    assert scope.entry(_ref("repo=aa"), "") == ("aa", None)
    assert scope.entry(_ref("view=made&repo=none"), "x=1") == (repos.NO_REPO, None)
    assert scope.entry(_ref("repo=aa"), "repo=bb-vapid") == ("bb-vapid", None)          # 주소가 이긴다
    assert scope.entry(_ref("repo=aa"), "repo=") == (None, None)                        # 빈 값도 주소 — 「전체」
    assert scope.entry(_ref(""), "") == (None, None)


def test_relay_referer_must_be_same_origin_under_the_prefix(relay_o, conn):
    assert scope.entry({"Referer": "https://evil.test/r/abc/issues?repo=aa"}, "") == (None, None)
    assert scope.entry({"Referer": "https://o.test/r/other/issues?repo=aa"}, "") == (None, None)
    assert scope.entry({"Referer": "not a url ::"}, "") == (None, None)
    assert scope.entry(_ref("repo=aa", "/code"), "") == (None, None)                   # 코드 화면의 `repo=` 는 저장소 키다


def test_relay_other_repo_route_reads_the_referer_not_its_query(relay_o, conn):
    """`/code?repo=<키>`·`/secretary?repo=<키>` 의 `repo=` 는 탭 범위가 아니다 — 탭 범위는 보던 화면의 것."""
    assert scope.entry(_ref("repo=bb-vapid"), "repo=aa", path="/code") == ("bb-vapid", None)
    assert scope.entry({}, "repo=aa", path="/secretary") == (None, None)
    assert scope.entry({}, "repo=aa", path="/issues") == ("aa", None)


def test_cookie_path_ignores_the_referer(conn):
    assert scope.entry({"Referer": "https://o.test/issues?repo=aa"}, "") == (None, None)
    assert scope.entry({"Cookie": "wd_repo_8097=aa", "Referer": "https://o.test/issues?repo=bb-vapid"}, "",
                       path="/code") == ("aa", None)


class _Loc:
    _REDIRECTS = (301, 302, 303, 307, 308)

    def __init__(self, code):
        self._resp_code = code


def test_relay_location_carries_the_tab_scope(relay):
    import console
    ui.set_scope("aa", None)
    loc = console.Handler._relay_location
    assert loc(_Loc(302), "/decisions") == "/decisions?repo=aa"
    assert loc(_Loc(303), "/issues/5#log") == "/issues/5?repo=aa#log"
    assert loc(_Loc(302), "/code") == "/code?wdscope=aa"                        # 다른 뜻인 경로는 따로 이름
    assert loc(_Loc(302), "/merge?repo=bb") == "/merge?repo=bb"                 # 이미 범위가 있는 주소
    assert loc(_Loc(200), "/decisions") == "/decisions"                         # 리다이렉트가 아니다
    ui.set_scope(None, None)
    assert loc(_Loc(302), "/decisions") == "/decisions"                         # 「전체」 탭


def test_cookie_path_location_is_unchanged():
    import console
    ui.set_scope("aa", None)
    assert console.Handler._relay_location(_Loc(302), "/decisions") == "/decisions"


# ── 진짜 소켓 — POST·GET 302 의 Location ──

TOKEN = "relay-scope-token"


@pytest.fixture
def live(monkeypatch, conn):
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as c:
        yield c


def _post_auto(live, headers):
    import urllib.parse
    h = {"Content-Type": "application/x-www-form-urlencoded", **headers}
    code, hdr, _ = live.request("POST", "/merge/auto", h, urllib.parse.urlencode({"to": "1", "token": TOKEN}).encode())
    return code, hdr.get("location")


def test_relay_post_redirect_carries_the_referer_scope(live, monkeypatch):
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    code, loc = _post_auto(live, {"Referer": "https://o.test/merge?repo=aa"})
    assert code in (302, 303) and loc.endswith("/merge?repo=aa")
    code, loc = _post_auto(live, {})                                            # 탭 범위를 모르면(손님 — Referer 없음) 잇지 않는다
    assert code in (302, 303) and loc.endswith("/merge")


def test_cookie_path_post_redirect_is_unchanged(live):
    code, loc = _post_auto(live, {"Referer": "https://o.test/merge?repo=aa", "Cookie": "wd_repo_8097=aa"})
    assert code in (302, 303) and loc.endswith("/merge")


def test_relay_get_redirect_carries_the_query_scope(live, monkeypatch):
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    code, loc, _ = live.get_raw("/issues?t=old&repo=aa")
    assert code == 302 and loc.endswith("/issues?repo=aa")                      # 옛 탭 주소 302 는 `repo=` 를 이미 잇는다(그대로)
    code, loc, _ = live.get_raw("/issues?t=old", {"Referer": "https://o.test/decisions?repo=aa"})
    assert code == 302 and loc.endswith("/issues?repo=aa")


# ---------------------------------------------------------------- 고침 2 — 「전체」는 `repo=all` · `wdscope=` · Referer 로 연 화면은 주소에 적는다 · POST 동작의 `repo=`

def test_relay_all_in_the_address_beats_a_stale_referer(relay_o, conn):
    """N-1 — 뒤로 가기는 그 항목을 처음 연 때의 Referer 를 싣는다. 「전체」로 바꾼 화면은 주소가 `repo=all` 이라 낡은 Referer 를 보지 않는다."""
    assert scope.entry(_ref("repo=aa"), "repo=all") == (None, None)
    assert scope.relay_tab(_ref("repo=aa"), "repo=all", "/issues") == ("all", False)


def test_relay_other_repo_route_reads_its_own_wdscope_first(relay_o, conn):
    """N-2 — `repo=` 가 다른 뜻인 경로는 제 질의의 `wdscope=` 가 탭 범위다. 없으면 Referer — 그 Referer 가 같은 갈래(코드 화면)면 그것의 `wdscope=` 다."""
    assert scope.entry({}, "wdscope=aa", path="/code") == ("aa", None)
    assert scope.entry(_ref("repo=bb-vapid"), "repo=bb-vapid&wdscope=aa", path="/code") == ("aa", None)
    assert scope.entry({}, "wdscope=all", path="/secretary/7") == (None, None)
    # 코드 화면 안에서 한 번 더 옮긴다 — 앞 화면(`/code?wdscope=aa`)이 Referer
    assert scope.entry(_ref("wdscope=aa", "/code"), "", path="/code/aa/blob/main/x.py") == ("aa", None)
    assert scope.entry(_ref("repo=bb-vapid&wdscope=aa", "/code"), "", path="/issues") == ("aa", None)    # 코드 화면에서 이슈로 돌아가도
    assert scope.entry(_ref("repo=aa", "/code"), "", path="/code/x") == (None, None)                   # 코드 화면의 `repo=` 는 저장소 키다


def test_relay_wdscope_is_ignored_off_the_other_repo_routes(relay_o, conn):
    assert scope.entry({}, "wdscope=aa", path="/issues") == (None, None)
    assert scope.entry(_ref("wdscope=aa"), "", path="/issues") == (None, None)       # 이슈 화면의 Referer 는 `repo=` 만


def test_relay_tab_says_when_the_referer_supplied_the_scope(relay_o, conn):
    """N-2 — 질의에 범위 이름이 없어 Referer 로 정했으면 문서가 그것을 주소에 적는다(`data-relay-fill`) — 그 화면의 POST·다음 이동이 들고 간다."""
    assert scope.relay_tab(_ref("repo=aa"), "", "/issues") == ("aa", True)
    assert scope.relay_tab(_ref("repo=aa"), "repo=bb-vapid", "/issues") == ("bb-vapid", False)
    assert scope.relay_tab({}, "", "/issues") == ("", False)                          # Referer 가 없으면(손님) 적을 것이 없다
    assert scope.relay_tab(_ref("repo=aa"), "repo=aa", "/code") == ("aa", True)       # 코드 화면은 `wdscope=` 가 없으면 Referer
    assert scope.relay_tab(_ref("x=1"), "wdscope=aa", "/code") == ("aa", False)


def test_relay_post_action_repo_is_not_the_tab_scope(relay_o, conn):
    """N-3 — `POST /merge/resume?repo=<키>` 의 `repo=` 는 풀 정지의 저장소다. 탭 범위는 보던 화면(Referer)의 것이다."""
    assert scope.entry(_ref("repo=bb-vapid", "/merge"), "repo=aa", path="/merge/resume") == ("bb-vapid", None)
    assert scope.entry(_ref("repo=all", "/merge"), "repo=aa", path="/merge/resume") == (None, None)
    assert scope.entry({}, "repo=aa", path="/merge/resume") == (None, None)
    assert scope.entry(_ref("repo=bb-vapid"), "repo=aa&branch=b", path="/issues/5/merge-request") == ("bb-vapid", None)
    for p in ("/merge/resume", "/issues/5/merge-request"):
        assert scope.action_repo(p), p
    for p in ("/merge", "/merge/auto", "/issues/5", "/issues/5/merge-requests"):
        assert not scope.action_repo(p), p


def test_cookie_path_reads_no_wdscope_and_no_action_rule(conn):
    """쿠키 길은 그대로 — `wdscope=` 를 읽지 않고, POST 동작의 `repo=` 도 종전대로 잠시 보기 자리로 읽는다(쿠키 길 Location 은 고치지 않는다)."""
    assert scope.entry({}, "wdscope=aa", path="/code") == (None, None)
    assert scope.entry({"Cookie": "wd_repo_8097=aa", "Referer": "https://o.test/code?wdscope=bb-vapid"}, "",
                       path="/code/x") == ("aa", None)
    assert scope.entry({}, "repo=aa", path="/merge/resume") == (None, "aa")


def test_relay_doc_fill_mark(relay):
    ui.set_scope("aa", None)
    assert ui.relay_doc_attrs() == ' data-relay-scope="aa"'
    ui.set_relay_fill(True)
    assert ui.relay_doc_attrs() == ' data-relay-scope="aa" data-relay-fill'
    ui.clear_scope()
    assert ui.relay_doc_attrs() == ' data-relay-scope="all"'


def test_cookie_path_has_no_fill_mark():
    ui.set_scope("aa", None)
    ui.set_relay_fill(True)
    assert ui.relay_doc_attrs() == ""


def _get_page(live, path, headers):
    code, hdr, body = live.request("GET", path, headers, None)
    return code, body.decode("utf-8", "replace") if isinstance(body, bytes) else body


def test_relay_page_opened_by_referer_asks_to_fill(live, monkeypatch):
    """진짜 소켓 — 질의 없이 Referer 로 범위를 정한 화면만 `data-relay-fill` 을 단다. 질의가 있으면·Referer 가 없으면·쿠키 길이면 안 단다."""
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    code, html = _get_page(live, "/infra", {"Referer": "https://o.test/issues?repo=aa"})
    assert code == 200 and re.search(r'<html[^>]* data-relay-scope="aa" data-relay-fill', html)
    code, html = _get_page(live, "/infra?repo=aa", {"Referer": "https://o.test/issues?repo=bb-vapid"})
    assert code == 200 and 'data-relay-scope="aa"' in html and "data-relay-fill" not in html
    code, html = _get_page(live, "/infra", {})
    assert code == 200 and 'data-relay-scope="all"' in html and "data-relay-fill" not in html


def test_cookie_path_page_never_fills(live):
    code, html = _get_page(live, "/infra", {"Referer": "https://o.test/issues?repo=aa", "Cookie": "wd_repo_8097=aa"})
    assert code == 200 and "data-relay-fill" not in html and "data-relay-scope" not in html


class _Prebuilt:
    """미리 지은 판 대역(`prebuild.Manager.get` 자리) — 짓기 프로세스처럼 `relay_fill` 을 모르는 채 그린 본문을 돌려준다. 사외 길이면
    `<html data-relay-scope="<열쇠 범위 낱말>">` 만 서고 fill 은 없다(`prebuild_worker` 가 요청 지역 값을 안 받는 것과 같다)."""
    def __init__(self):
        self.keys = []

    def get(self, key, *a, **kw):
        self.keys.append(key)
        mark = f' data-relay-scope="{scope.word_of(key[3]) or scope.ALL}"' if key[1] is not None else ""
        return 200, f'<!doctype html><html lang="ko"{mark}><body><p>PREBUILT</p></body></html>'


def test_prebuilt_relay_page_opened_by_referer_asks_to_fill(live, monkeypatch):
    """최종 리뷰 I-1 — 미리 짓기가 켜진 콘솔(배포 기본값)에서도 Referer 로 범위를 정한 사외 길 GET 은 `data-relay-fill` 을 단다. 미리 지은 본문에
    부트처럼 끼운다(`ui.add_relay_fill`). 질의로 범위가 온 요청·Referer 없는 요청에는 안 단다."""
    import console
    store = _Prebuilt()
    monkeypatch.setattr(console, "_PREBUILD", store)
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    for path in ("/issues", "/merge"):
        code, html = _get_page(live, path, {"Referer": "https://o.test/decisions?repo=aa"})
        assert code == 200 and "PREBUILT" in html, path
        assert '<html lang="ko" data-relay-scope="aa" data-relay-fill>' in html, path
    code, html = _get_page(live, "/issues", {"Referer": "https://o.test/decisions?repo=all"})   # 「전체」 열쇠도 Referer 몫이면 단다(N-1 그물)
    assert "PREBUILT" in html and '<html lang="ko" data-relay-scope="all" data-relay-fill>' in html
    code, html = _get_page(live, "/issues", {})
    assert "PREBUILT" in html and "data-relay-fill" not in html
    code, html = _get_page(live, "/issues?repo=aa", {"Referer": "https://o.test/decisions?repo=bb-vapid"})
    assert code == 200 and "PREBUILT" in html and "data-relay-fill" not in html     # 질의로 범위가 왔다 — 주소에 이미 있으니 fill 없음(#20331)
    assert '<html lang="ko" data-relay-scope="aa">' in html


def test_relay_tab_scope_query_takes_prebuilt_body(live, monkeypatch):
    """#20331 — 사외 길 탭은 고른 저장소를 이동마다 `?repo=<낱말>` 로 들고 온다. 그 `repo=` 는 미리 짓기 열쇠의 범위 칸이라 질의 판정에서 빼고
    지은 본문을 받는다(열쇠 범위가 그 낱말이다). 다른 질의가 같이 오면 그대로 직접 그린다."""
    import console
    store = _Prebuilt()
    monkeypatch.setattr(console, "_PREBUILD", store)
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    for path in ("/issues?repo=aa", "/merge?repo=aa", "/issues?repo=all"):
        code, html = _get_page(live, path, {})
        assert code == 200 and "PREBUILT" in html, path
        assert store.keys[-1][0] == path.partition("?")[0] and store.keys[-1][1] is not None, path
        assert store.keys[-1][3] == (None if path.endswith("=all") else "aa"), path
    n = len(store.keys)
    code, html = _get_page(live, "/issues?repo=aa&q=x", {})
    assert code == 200 and "PREBUILT" not in html and len(store.keys) == n     # 다른 질의 — 직접 그리기


def test_cookie_path_peek_query_still_draws_directly(live, monkeypatch):
    """두 상태(#20331) — 쿠키 길의 `?repo=` 는 잠시 보기(띠가 선다)라 열쇠에 없다. 여전히 미리 짓기를 건너뛰고 직접 그린다."""
    import console
    store = _Prebuilt()
    monkeypatch.setattr(console, "_PREBUILD", store)
    code, html = _get_page(live, "/issues?repo=aa", {"Cookie": "wd_repo_8097=bb-vapid"})
    assert code == 200 and "PREBUILT" not in html and store.keys == []


def test_prebuilt_cookie_path_body_is_unchanged(live, monkeypatch):
    """두 상태 — 쿠키 길의 미리 지은 본문은 바이트 그대로다(사외 길 표지·fill 없음)."""
    import console
    store = _Prebuilt()
    monkeypatch.setattr(console, "_PREBUILD", store)
    code, html = _get_page(live, "/issues", {"Referer": "https://o.test/decisions?repo=aa", "Cookie": "wd_repo_8097=aa"})
    assert code == 200 and html == store.get(store.keys[-1])[1]


def test_added_relay_fill_is_byte_identical(relay):
    """끼운 fill 과 켜고 그린 fill 이 같은 바이트다 — `relay_doc_attrs` 가 표지 차례를 바꾸면 여기서 걸린다. 사외 길 표지가 없는 문서는 그대로다."""
    ui.set_scope("aa", None)
    plain = ui.page("제목", "<p>본문</p>")
    ui.set_relay_fill(True)
    drawn = ui.page("제목", "<p>본문</p>")
    assert "data-relay-fill" in drawn and ui.add_relay_fill(plain) == drawn
    assert ui.add_relay_fill(drawn) == drawn
    config.set_request_base(None)
    ui.set_relay_fill(False)
    cookie = ui.page("제목", "<p>본문</p>")
    assert ui.add_relay_fill(cookie) == cookie


def _post_resume(live, monkeypatch, headers):
    import urllib.parse
    import merge_queue
    seen = []
    monkeypatch.setattr(merge_queue, "handle_resume", lambda form, repo="": (seen.append(repo), (302, "", "/merge"))[1])
    h = {"Content-Type": "application/x-www-form-urlencoded", **headers}
    code, hdr, _ = live.request("POST", "/merge/resume?repo=aa", h, urllib.parse.urlencode({"token": TOKEN}).encode())
    return code, hdr.get("location"), seen


def test_relay_resume_redirect_keeps_the_tabs_scope(live, monkeypatch):
    """N-3 진짜 소켓 — 「전체」 탭(`/merge?repo=all`)에서 aa 정지를 풀어도 착지는 「전체」, bb 탭이면 bb 다. 풀 저장소는 그대로 aa 다."""
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    code, loc, seen = _post_resume(live, monkeypatch, {"Referer": "https://o.test/merge?repo=all"})
    assert code == 302 and loc.endswith("/merge") and seen == ["aa"]
    code, loc, seen = _post_resume(live, monkeypatch, {"Referer": "https://o.test/merge?repo=bb-vapid"})
    assert code == 302 and loc.endswith("/merge?repo=bb-vapid") and seen == ["aa"]


def test_cookie_path_resume_redirect_is_unchanged(live, monkeypatch):
    code, loc, seen = _post_resume(live, monkeypatch, {"Referer": "https://o.test/merge?repo=bb-vapid", "Cookie": "wd_repo_8097=bb-vapid"})
    assert code == 302 and loc.endswith("/merge") and seen == ["aa"]


def test_relay_redirect_into_the_code_screens_carries_wdscope(live, monkeypatch):
    """N-2 진짜 소켓 — `/code?repo=<키>` 옛 주소는 코드 화면으로 302 한다. 그 Location 에 탭 범위가 `wdscope=` 로 실리고, 그 경로의 `repo=` 는
    탭 범위로 읽지 않는다. 쿠키 길은 그대로다."""
    import codeview
    monkeypatch.setattr(codeview, "handle", lambda path, q, token="": codeview.Resp(302, "", headers=(("Location", "/code/aa/tree/main"),)))
    code, loc, _ = live.get_raw("/code?repo=aa", {"Cookie": "wd_repo_8097=bb-vapid"})
    assert code == 302 and loc.endswith("/code/aa/tree/main")
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    code, loc, _ = live.get_raw("/code?repo=aa&wdscope=bb-vapid")
    assert code == 302 and loc.endswith("/code/aa/tree/main?wdscope=bb-vapid")
    code, loc, _ = live.get_raw("/code?repo=aa")                                       # 탭 범위가 없으면(전체) 잇지 않는다
    assert code == 302 and loc.endswith("/code/aa/tree/main")


# ---------------------------------------------------------------- 고침 3 — 플러그인 경로의 다른 뜻 `repo=`(`reg.scope_skip`)

def _skip_plugin(tmp_path, body):
    import sys
    import plugin_registry
    import routes
    d = tmp_path / "plugins" / "fakebench"
    d.mkdir(parents=True)
    (d / "plugin.py").write_text(body, encoding="utf-8")
    path = list(sys.path)
    host = plugin_registry.Host(route=lambda page, plugin: routes.Route(page.method, page.kind, page.path, lambda *a: None,
                                                                        resp=page.resp, name=f"{plugin}:{page.path}"),
                                tables={"GET": routes.Registry(), "POST": routes.Registry()},
                                check_menu=lambda items: None, add_menu=lambda items: None, providers={})
    try:
        return {r.name: r for r in plugin_registry.load_all(host, plugins_dir=str(tmp_path / "plugins"), env={}, configured=None)}
    finally:
        sys.path[:] = path
        sys.modules.pop("wdplugin_fakebench", None)


def test_plugin_scope_skip_reaches_entry_carry_and_the_doc_mark(tmp_path, relay, conn):
    """플러그인이 `reg.scope_skip('/fakebench')` 로 둔 경로는 핵심 `OTHER_REPO` 처럼 다룬다 — 사외 길 들머리가 그 경로의 `repo=` 를 탭 범위로 읽지
    않고 `wdscope=` 를 읽으며, 되돌려 보내기도 `wdscope=` 를 잇는다. 사외 길 문서는 `<html data-relay-skip="/fakebench">` 로 브라우저 SKIP 에
    더한다. 핵심 목록(`OTHER_REPO`)은 그대로다."""
    res = _skip_plugin(tmp_path, "def register(reg):\n    reg.scope_skip('/fakebench')\n")
    assert res["fakebench"].state == "loaded"
    assert scope.other_repo("/fakebench") and scope.other_repo("/fakebench/api/x") and not scope.other_repo("/fakebenchx")
    assert "/fakebench" not in scope.OTHER_REPO
    assert scope.entry({}, "repo=aa", path="/fakebench") == (None, None)
    assert scope.entry({}, "wdscope=aa", path="/fakebench") == ("aa", None)
    assert scope.carry_url("/fakebench?repo=x", "aa") == "/fakebench?repo=x&wdscope=aa"
    ui.set_scope("aa", None)
    assert ui.relay_doc_attrs() == ' data-relay-scope="aa" data-relay-skip="/fakebench"'
    ui.set_relay_fill(True)
    assert ui.relay_doc_attrs() == ' data-relay-scope="aa" data-relay-fill data-relay-skip="/fakebench"'


def test_plugin_scope_skip_leaves_the_cookie_path_alone(tmp_path, conn):
    """쿠키 길은 플러그인 경로를 더해도 글자 그대로 — 문서 표지가 없고, `repo=` 는 종전대로 잠시 보기다."""
    _skip_plugin(tmp_path, "def register(reg):\n    reg.scope_skip('/fakebench')\n")
    ui.set_scope("aa", None)
    assert ui.relay_doc_attrs() == ""
    assert "data-relay-skip" not in ui.page("Git", "<p>x</p>", active="/issues")
    assert scope.entry({"Cookie": "wd_repo_8097=aa"}, "repo=bb-vapid", path="/fakebench") == ("aa", "bb-vapid")


def test_plugin_scope_skip_rejects_a_bad_prefix(tmp_path):
    """접두는 `/` 로 시작하고 `/` 로 끝나지 않는 앱 경로다 — 틀리면 그 플러그인만 꺼지고 목록에 아무것도 들지 않는다."""
    res = _skip_plugin(tmp_path, "def register(reg):\n    reg.scope_skip('fakebench/')\n")
    assert res["fakebench"].state == "failed" and scope._PLUGIN_OTHER == []


def test_plugin_scope_skip_refuses_the_following_routes(tmp_path):
    """fix23 M-2 — 따라가는 세 화면(`/issues`·`/decisions`·`/merge`)과 그 아래는 `repo=` 가 탭 범위라 플러그인이 SKIP 으로 못 가져간다. 그 플러그인만
    꺼진다. 형식 검사와 이 거절은 `scope.check_prefix` 하나가 등록부·`add_other_repo` 둘에 같이 선다(fix23 M-3)."""
    for i, bad in enumerate(("/issues", "/merge/x", "/decisions")):
        res = _skip_plugin(tmp_path / str(i), f"def register(reg):\n    reg.scope_skip({bad!r})\n")
        assert res["fakebench"].state == "failed" and scope._PLUGIN_OTHER == [], bad
    for bad in ("/issues", "/merge/x", "x/", "/a/"):
        with pytest.raises(ValueError):
            scope.check_prefix(bad)
        with pytest.raises(ValueError):
            scope.add_other_repo(bad)
    scope.check_prefix("/issuesx")
    assert scope.FOLLOW == ui.SCOPE_FOLLOW


# ---------------------------------------------------------------- 따라가는 플러그인 화면(`reg.scope_follow`, 이슈 #20183 판 3)

def test_plugin_scope_follow_drops_the_scope_line_and_joins_the_picker_text(tmp_path):
    """플러그인이 `reg.scope_follow('/fakebench', '가짜 작업대')` 로 둔 화면은 「이 화면은 저장소를 가리지 않는다」 줄이 서지 않고(그 아래 경로도),
    고르개 판 「따라가는 화면」 줄의 머지 큐 뒤에 이름이 든다. 핵심 `FOLLOW` 셋과 사외 길의 `repo=` 뜻(탭 범위)은 그대로다."""
    res = _skip_plugin(tmp_path, "def register(reg):\n    reg.scope_follow('/fakebench', '가짜 <작업대>')\n")
    assert res["fakebench"].state == "loaded"
    assert scope.plugin_follow() == (("/fakebench", "가짜 <작업대>"),)
    assert scope.follow_screen("/fakebench") and scope.follow_screen("/fakebench/x") and not scope.follow_screen("/fakebenchx")
    assert "/fakebench" not in scope.FOLLOW and not scope.other_repo("/fakebench")
    for path, line in (("/fakebench", False), ("/fakebench/x", False), ("/infra", True)):
        ui.set_request_path(path)
        assert bool(ui.scope_line()) is line, path
    assert scope_picker.follows_text() == scope_picker.FOLLOWS.replace("머지 큐 ·", "머지 큐 · 가짜 &lt;작업대&gt; ·", 1)


def test_plugin_scope_follow_refuses_bad_shapes(tmp_path):
    """따라가는 세 화면·형식 밖 경로·빈 이름·같은 플러그인의 `scope_skip` 아래 경로·핵심 `OTHER_REPO` 경로는 거절된다 — 플러그인이 꺼진다."""
    for body in ("reg.scope_follow('/issues/x', 'a')", "reg.scope_follow('fakebench', 'a')", "reg.scope_follow('/fakebench', '  ')",
                 "reg.scope_skip('/fakebench')\n    reg.scope_follow('/fakebench/x', 'a')",
                 "reg.scope_follow('/fakebench', 'a')\n    reg.scope_follow('/fakebench', 'b')"):
        base = tmp_path / str(len(list(tmp_path.iterdir())))
        res = _skip_plugin(base, "def register(reg):\n    " + body + "\n")
        assert res["fakebench"].state != "loaded", body
    assert scope.plugin_follow() == ()
    with pytest.raises(ValueError):
        scope.add_follow_screen("/code", "a")


def test_plugin_scope_follow_clash_disables_only_that_plugin(tmp_path):
    """핵심 `OTHER_REPO` 경로를 따라가겠다거나, 따라가는 화면 아래를 뒤에 skip 하거나, 이미 다른 플러그인이 따라가는 경로면 그 플러그인만
    꺼지고 `load_all` 밖으로 예외가 새지 않는다(판 3 리뷰 Important — 넣는 자리는 try 밖이다)."""
    for body in ("reg.scope_follow('/code', 'a')",
                 "reg.scope_follow('/fakebench/x', 'a')\n    reg.scope_skip('/fakebench')"):
        base = tmp_path / str(len(list(tmp_path.iterdir())))
        res = _skip_plugin(base, "def register(reg):\n    " + body + "\n")
        assert res["fakebench"].state != "loaded", body
    assert scope.plugin_follow() == () and scope.plugin_other_repo() == ()
    scope.add_follow_screen("/fakebench", "남의 작업대")             # 다른 플러그인이 먼저 따라간다
    res = _skip_plugin(tmp_path / "late", "def register(reg):\n    reg.scope_follow('/fakebench', 'b')\n")
    assert res["fakebench"].state != "loaded"
    assert scope.plugin_follow() == (("/fakebench", "남의 작업대"),)


# ---------------------------------------------------------------- 대화 화면에는 저장소 줄이 없다(이슈 #20420 ⑤)

def test_talk_screens_have_no_scope_line():
    """조수 창 「크게 보기」가 가는 조수 대화(`/secretary/<번호>`)에 「저장소를 가리지 않는다」 줄이 서면 높이 100% 대화 뿌리가 그만큼 밀려
    입력창이 하단 탭줄 아래로 숨는다(폰 390 실측 64px). 대화 면 둘은 줄이 없고, 고르는 입구 `/secretary`·`/secretary/start` 는 그대로다."""
    for path, line in (("/secretary/20195", False), ("/issues/20420/talk", False),
                       ("/secretary", True), ("/secretary/start", True), ("/secretary/20195x", True)):
        ui.set_request_path(path)
        assert bool(ui.scope_line()) is line, path
    ui.set_request_path(None)
