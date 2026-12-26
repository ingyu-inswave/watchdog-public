"""작업대가 보는 저장소를 첫 저장소 기본값으로 따른다(이슈 #20182 판 4, 설계 `specs/2026-12-09-gitbench-20182-design.md` 5.5).

첫 저장소는 `?repo=` → 보는 저장소(등록 저장소면 `r:<키>`) → 작업대가 마지막으로 연 저장소(localStorage) → 목록 첫 줄 순이다.
서버는 보는 저장소를 `<div id="gb-root" data-scope-repo="r:<키>">` 로 싣고, 「전체」·「저장소 없음」·「안 정함」이면 싣지 않는다.
여기서는 콘솔 들머리와 같은 길(`scope.entry` → `ui.set_scope`, `console._bind_scope`)로 요청 머리를 읽혀 화면 머리를 본다."""
import os
import re
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLUGIN = os.path.dirname(_HERE)
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, _HERE)
sys.path.insert(0, _WD)

import config  # noqa: E402
import gbpage  # noqa: E402
import repos  # noqa: E402
import scope  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)

RELAY = "/r/abc"
JS = os.path.join(_PLUGIN, "web", "gitbench.js")


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)
    monkeypatch.setattr(scope, "_PLUGIN_OTHER", ["/gitbench"])    # 플러그인 등록(`reg.scope_skip("/gitbench")`)과 같게
    c = tracker.connect()
    try:
        for key in ("aa", "bb-vapid"):
            repos.add(c, key, github=f"own/{key}", base="main")
    finally:
        c.close()
    ui.clear_scope()
    yield
    config.set_request_base(None)
    ui.clear_scope()


def _page(headers, query=""):
    """콘솔 들머리처럼 요청 머리로 범위를 심고 작업대 화면을 그린다."""
    ui.set_scope(*scope.entry(headers, query, path="/gitbench"))
    q = {}
    for part in filter(None, query.split("&")):
        k, _, v = part.partition("=")
        q.setdefault(k, []).append(v)
    return gbpage.render_page(q, "TOK")


def _attr(html, name):
    m = re.search(rf'id="gb-root"[^>]*?\s{name}="([^"]*)"', html)
    return m.group(1) if m else None


def test_cookie_registered_repo_becomes_scope_repo():
    html = _page({"Cookie": f"{scope.cookie_name()}=aa"})
    assert _attr(html, "data-scope-repo") == "r:aa"
    assert _attr(html, "data-first-repo") is None


def test_cookie_follows_after_change():
    assert _attr(_page({"Cookie": f"{scope.cookie_name()}=aa"}), "data-scope-repo") == "r:aa"
    ui.clear_scope()
    assert _attr(_page({"Cookie": f"other=1; {scope.cookie_name()}=bb-vapid"}), "data-scope-repo") == "r:bb-vapid"


@pytest.mark.parametrize("cookie", ["", "all", "none", "undecided", "nope-gone", "r:aa", "NONE"])
def test_no_scope_repo_for_all_none_undecided_or_unknown(cookie):
    headers = {"Cookie": f"{scope.cookie_name()}={cookie}"} if cookie else {}
    assert _attr(_page(headers), "data-scope-repo") is None, cookie


def test_other_port_cookie_is_not_ours():
    assert _attr(_page({"Cookie": "wd_repo_9999=aa"}), "data-scope-repo") is None


def test_first_repo_query_kept_alongside_scope():
    """`?repo=` 는 이 화면의 첫 저장소라 잠시 보기가 아니다 — 보는 저장소와 함께 실리고 화면이 `?repo=` 를 먼저 쓴다."""
    html = _page({"Cookie": f"{scope.cookie_name()}=aa"}, "repo=w:seed")
    assert _attr(html, "data-first-repo") == "w:seed"
    assert _attr(html, "data-scope-repo") == "r:aa"
    assert ui.peek() is None


def test_relay_tab_scope_is_followed():
    """사외 길은 쿠키가 없고 탭 범위가 `wdscope=` 로 온다(`/gitbench` 는 `repo=` 를 다른 뜻으로 읽는 경로)."""
    config.set_request_base(RELAY, None)
    html = _page({"Cookie": f"{scope.cookie_name()}=bb-vapid"}, "repo=w:seed&wdscope=aa")
    assert _attr(html, "data-scope-repo") == "r:aa"
    assert _attr(html, "data-first-repo") == "w:seed"
    assert _attr(html, "data-relay")


def test_scope_repo_is_escaped(monkeypatch):
    monkeypatch.setattr(ui, "scope", lambda: 'aa"><b')
    monkeypatch.setattr(scope, "word_of", lambda key: key)
    assert 'data-scope-repo="r:aa&quot;&gt;&lt;b"' in gbpage.render_page({}, "TOK")


def test_js_order_query_then_scope_then_last_opened():
    src = open(JS, encoding="utf-8").read()
    assert "const SEEN = root.dataset.scopeRepo || '';" in src
    assert "want = [FIRST, SEEN, remembered()]" in src and "want.find(has)" in src
