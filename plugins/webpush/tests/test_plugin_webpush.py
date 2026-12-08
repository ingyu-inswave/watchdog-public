"""웹 푸시 플러그인 등록(이슈 #2406) — 라우트·전 화면 스크립트·바로가기·발송처·거두기 자리."""
import importlib.util
import os
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import plugin_registry  # noqa: E402


def _registered():
    spec = importlib.util.spec_from_file_location("wdplugin_webpush_t", os.path.join(_PLUGIN, "plugin.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    reg = plugin_registry.Reg("webpush")
    mod.register(reg)
    return reg


def test_plugin_registers_routes_script_and_link():
    reg = _registered()
    got = {(p.method, p.path) for p in reg.pages}
    assert {("GET", "/webpush"), ("GET", "/webpush/key"), ("POST", "/webpush/subscribe"),
            ("POST", "/webpush/unsubscribe")} <= got
    assert all(p.resp == "json" for p in reg.pages if p.method == "POST")
    assert ("POST", "/webpush/test") in got and ("GET", "/webpush/event") in got
    assert ("POST", "/webpush/resolved") in got and ("POST", "/webpush/seen") in got
    assert [n for n, _f in reg.sinks] == ["webpush"] and [n for n, _f in reg.sink_clears] == ["webpush"]
    assert reg.page_scripts == ["webpush.js"]
    assert os.path.isfile(os.path.join(_PLUGIN, "web", "webpush.js"))
    assert [li.url for li in reg.links] == ["/webpush"]
