"""플러그인 약속(API 1) 골든(이슈 #20434 판 3) — 약속 표(`plugin_api`)를 리터럴로 박는다.

이 표는 플러그인 만드는 법 문서의 정본이다. 표와 코드가 어긋나 지면: **더한** 것이면 표만 고친다. 빼거나 뜻을 바꾼 것이면
`plugin_api.API` 를 올린다(설계 5.4) — 팀원이 만든 플러그인이 소리 없이 깨지기 때문이다."""
import inspect
import types

import pytest

import console
import plugin_api
import plugin_registry
import sitecfg
from test_dashboard_page import NOW, SLOT, _acct_section, _iso, _plug  # noqa: F401 — _iso 는 autouse 대역(조각 자리 비움·스키마)

MSG = "플러그인 약속(API 1)이 바뀌었다 — 더하기는 표만 고치고, 빼거나 뜻을 바꾸면 API 를 올려라(설계 5.4)"
REG_SIGS = {
    "get": "(path, fn)",
    "post": "(path, fn, resp='html', *, max_bytes=None)",
    "prefix": "(path_prefix, fn)",
    "menu": "(group, path, label, icon, *, after, hotkey, tab='', instead='')",
    "link": "(link_id, label, url, *, hotkey='')",
    "tick": "(name, fn, period_sec=300)",
    "sink": "(name, send)",
    "setting": "(spec, *, group=None)",
}
API_SIGS = {"setting": "(spec)", "page": "(title, body, *, active='')", "section": "(name)", "data_dir": "(name)"}
SPEC_FIELDS = ("key", "group", "label", "help", "kind", "options", "default", "validate", "scope", "team_ask", "pick")


def test_version():
    assert (plugin_api.API, plugin_api.ACCEPTED) == (1, (1,)), MSG


def test_promised_lists():
    assert plugin_api.PROMISED_REG == ("get", "post", "prefix", "menu", "link", "tick", "sink", "setting"), MSG
    assert plugin_api.PROMISED_FRAGMENTS == ("dashboard.section",), MSG
    assert plugin_api.PROMISED_MODULES == ("plugin_api", "sitecfg"), MSG


def test_reg_signatures():
    assert tuple(REG_SIGS) == plugin_api.PROMISED_REG, MSG
    for name, want in REG_SIGS.items():
        got = str(inspect.signature(getattr(plugin_registry.Reg, name)))
        assert got.replace("(self, ", "(", 1) == want, f"{name}: {MSG}"


def test_api_signatures():
    for name, want in API_SIGS.items():
        assert str(inspect.signature(getattr(plugin_api, name))) == want, f"{name}: {MSG}"


def test_spec_fields():
    assert plugin_api.Spec._fields == SPEC_FIELDS, MSG


def test_dashboard_slot_contract():
    assert "dashboard.section" in plugin_registry.FRAGMENT_SLOTS, MSG
    assert SLOT in plugin_api.PROMISED_FRAGMENTS, MSG
    import dashboard_page
    seen = []

    def fn(now, acct_fresh):
        seen.append((now, acct_fresh))
        return _acct_section(now, acct_fresh)

    _plug(fn)
    html = dashboard_page.render_body({}, now=NOW)
    assert seen == [(NOW, False)], MSG
    assert 'data-sec="acct"' in html, MSG


def test_page_fn_contract():
    """`console._plugin_get(fn)` 가 `fn(path, q, token=...)` 로 부르고 셋 칸 답을 받는다."""
    calls = []

    def fn(path, q, token=""):
        calls.append((path, q, token))
        return 200, "<p>x</p>", None

    handler = types.SimpleNamespace()
    u = types.SimpleNamespace(path="/demo")
    assert console._plugin_get(fn)(handler, u, {"k": ["v"]}) == (200, "<p>x</p>"), MSG
    assert calls[0][:2] == ("/demo", {"k": ["v"]}) and isinstance(calls[0][2], str), MSG


def test_sitecfg_section_signature():
    assert str(inspect.signature(sitecfg.section)) == "(name)", MSG
