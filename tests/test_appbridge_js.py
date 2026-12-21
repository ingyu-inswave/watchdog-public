"""web/appbridge.js(이슈 #20594 판 1 Task 6) — 화면과 앱 사이의 다리. 가짜 브라우저로 node 에서 돌린다. 맨 위 문서 셋이 다리를 싣는지도 본다.

`wdNative` 가 없으면 아무것도 안 하고, 있으면 「앱 설정」 칸이 서고 `wdAppLink()` 가 코드를 받아 앱에 넘긴다."""
import json
import re
import shutil
import subprocess

import pytest

import desk
import stageshell
import ui

_HEAD = r"""
function El(){ this.hidden = true; this.listeners = {}; this.attrs = {}; }
El.prototype.addEventListener = function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); };
El.prototype.click = function(){ var e = {prevented: false, preventDefault: function(){ this.prevented = true; }};
  (this.listeners.click || []).forEach(function(f){ f(e); }); return e; };
El.prototype.getAttribute = function(k){ return this.attrs[k] === undefined ? null : this.attrs[k]; };
function boot(opts){
  opts = opts || {};
  var W = {posted: [], calls: [], loads: [], cell: new El(), tok: new El()};
  W.tok.attrs['data-token'] = opts.token === undefined ? 'tk-1' : opts.token;
  var doc = {readyState: opts.ready || 'complete', listeners: {},
    querySelector: function(s){
      if (s === '[data-token]') return opts.noToken ? null : W.tok;
      if (s === '[data-app-settings]') return opts.noCell ? null : W.cell;
      return null; },
    addEventListener: function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); }};
  var win = {}, top = win;
  /* 앱은 맨 위 창에만 심는다 — `framed` 면 이 문서는 칸(iframe)이고 `wdNative`·다리는 위층 창의 것이다. `foreign` 은 다른 출처의 위층(읽으면 던진다) */
  if (opts.framed) top = {};
  win.top = top;
  if (opts.native) top.wdNative = opts.native;
  if (opts.base) win.WD_BASE = opts.base;
  if (!opts.noRN) top.ReactNativeWebView = {postMessage: function(m){ if (this !== top.ReactNativeWebView) throw new Error('this'); W.posted.push(JSON.parse(m)); }};
  if (opts.foreign) win.top = new Proxy({}, {get: function(){ throw new Error('SecurityError'); }, has: function(){ throw new Error('SecurityError'); }});
  W.top = top;
  win.addEventListener = function(t, f){ W.loads.push([t, f]); };
  W.fetch = function(url, o){
    W.calls.push({url: url, o: o});
    if (opts.netfail) return Promise.reject(new TypeError('Failed to fetch'));
    var st = opts.status || 200;
    return Promise.resolve({ok: st >= 200 && st < 300, status: st,
      json: function(){ return opts.badjson ? Promise.reject(new Error('x')) : Promise.resolve(opts.body || {code: 'ABCD2345', ttl: 60}); }});
  };
  W.win = win; W.doc = doc;
  W.before = Object.keys(win).slice();
  new Function('window', 'document', 'fetch', SRC)(win, doc, W.fetch);
  return W;
}
function flush(){ return new Promise(function(r){ setImmediate(r); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }); }
"""


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — appbridge.js 동작 검사를 건너뛴다")
    js = "var SRC = " + json.dumps(ui.APPBRIDGE_JS) + ";\n" + _HEAD + "(async function(){\n" + body + "\n})().catch(function(e){ console.error(e); process.exit(1); });"
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_script_parses():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    p = subprocess.run([node, "--check", "web/appbridge.js"], capture_output=True, text=True,
                       cwd=__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
    assert p.returncode == 0, p.stderr


def test_without_wdnative_nothing_is_made():
    out = _run("var W = boot({}); console.log(JSON.stringify({keys: Object.keys(W.win).filter(function(k){ return W.before.indexOf(k) < 0; }), "
               "hidden: W.cell.hidden, clicks: (W.cell.listeners.click || []).length}));")
    assert out == {"keys": [], "hidden": True, "clicks": 0}


def test_with_wdnative_the_cell_stands_and_press_posts_settings():
    out = _run("var W = boot({native: {v: 1}}); var e = W.cell.click();"
               "console.log(JSON.stringify({hidden: W.cell.hidden, posted: W.posted, prevented: e.prevented}));")
    assert out == {"hidden": False, "posted": [{"wd": 1, "name": "settings"}], "prevented": True}


def test_wrong_version_is_not_an_app_we_know():
    out = _run("var W = boot({native: {v: 2}}); console.log(JSON.stringify({hidden: W.cell.hidden, fn: typeof W.win.wdAppLink}));")
    assert out == {"hidden": True, "fn": "undefined"}


def test_native_that_arrives_after_load_is_seen_on_load():
    out = _run("var W = boot({ready: 'loading'}); W.win.wdNative = {v: 1}; var l = W.doc.listeners.DOMContentLoaded || [];"
               "l.forEach(function(f){ f(); });"
               "console.log(JSON.stringify({hidden: W.cell.hidden, fn: typeof W.win.wdAppLink}));")
    assert out == {"hidden": False, "fn": "function"}


def test_no_cell_does_not_throw_but_the_link_still_works():
    out = _run("var W = boot({native: {v: 1}, noCell: true}); await W.win.wdAppLink();"
               "console.log(JSON.stringify({posted: W.posted}));")
    assert out["posted"] == [{"wd": 1, "name": "code", "code": "ABCD2345"}]


def test_link_posts_with_the_page_token_and_sends_the_code():
    out = _run("var W = boot({native: {v: 1}, base: '/c/kim'}); await W.win.wdAppLink();"
               "console.log(JSON.stringify({calls: W.calls, posted: W.posted}));")
    assert out["posted"] == [{"wd": 1, "name": "code", "code": "ABCD2345"}]
    (call,) = out["calls"]
    assert call["url"] == "/c/kim/api/app/code" and call["o"]["method"] == "POST"
    assert call["o"]["headers"] == {"X-Watchdog-Token": "tk-1"}
    assert set(call["o"]) == {"method", "headers"}                  # referrer·credentials 를 건드리지 않는다(중계가 같은 출처 Referer 를 잰다)


def test_link_without_a_base_uses_a_plain_path():
    out = _run("var W = boot({native: {v: 1}}); await W.win.wdAppLink(); console.log(JSON.stringify(W.calls[0].url));")
    assert out == "/api/app/code"


def test_link_403_is_a_token_error():
    out = _run("var W = boot({native: {v: 1}, status: 403}); await W.win.wdAppLink(); console.log(JSON.stringify(W.posted));")
    assert out == [{"wd": 1, "name": "code", "error": "token"}]


def test_link_without_a_token_is_a_token_error_and_makes_no_request():
    out = _run("var W = boot({native: {v: 1}, noToken: true}); await W.win.wdAppLink(); console.log(JSON.stringify({p: W.posted, c: W.calls.length}));")
    assert out == {"p": [{"wd": 1, "name": "code", "error": "token"}], "c": 0}


def test_link_connection_failure_is_net():
    out = _run("var W = boot({native: {v: 1}, netfail: true}); await W.win.wdAppLink(); console.log(JSON.stringify(W.posted));")
    assert out == [{"wd": 1, "name": "code", "error": "net"}]


@pytest.mark.parametrize("opts", ["status: 500", "badjson: true", "body: {}", "body: {code: 5}"])
def test_link_other_failures_are_server(opts):
    out = _run("var W = boot({native: {v: 1}, %s}); await W.win.wdAppLink(); console.log(JSON.stringify(W.posted));" % opts)
    assert out == [{"wd": 1, "name": "code", "error": "server"}]


def test_exactly_one_message_per_call():
    out = _run("var W = boot({native: {v: 1}}); await W.win.wdAppLink(); await W.win.wdAppLink(); console.log(JSON.stringify(W.posted.length));")
    assert out == 2


def test_link_without_a_bridge_does_not_throw():
    out = _run("var W = boot({native: {v: 1}, noRN: true}); await W.win.wdAppLink(); console.log(JSON.stringify({p: W.posted, c: W.calls.length}));")
    assert out == {"p": [], "c": 0}


# 칸(iframe) 문서 — 폰 단계 껍데기의 화면은 칸이고, 앱은 맨 위 창에만 심는다

def test_framed_cell_reads_the_top_window_and_posts_through_it():
    out = _run("var W = boot({native: {v: 1}, framed: true}); W.cell.click();"
               "console.log(JSON.stringify({hidden: W.cell.hidden, posted: W.posted, own: typeof W.win.wdAppLink, top: typeof W.top.wdAppLink}));")
    assert out == {"hidden": False, "posted": [{"wd": 1, "name": "settings"}], "own": "undefined", "top": "undefined"}


def test_framed_without_native_makes_nothing():
    out = _run("var W = boot({framed: true}); console.log(JSON.stringify({hidden: W.cell.hidden, own: typeof W.win.wdAppLink, clicks: (W.cell.listeners.click || []).length}));")
    assert out == {"hidden": True, "own": "undefined", "clicks": 0}


def test_framed_under_another_origin_does_not_throw_and_makes_nothing():
    out = _run("var W = boot({framed: true, foreign: true, native: {v: 1}}); console.log(JSON.stringify({hidden: W.cell.hidden, own: typeof W.win.wdAppLink}));")
    assert out == {"hidden": True, "own": "undefined"}


def test_cell_drawn_after_the_script_still_stands_once():
    """스크립트가 칸보다 먼저 실린 문서 — 다 읽힌 뒤 칸이 서고 누름은 한 건이다."""
    out = _run("var o = {native: {v: 1}, ready: 'loading', noCell: true}, W = boot(o); var fn = typeof W.win.wdAppLink; o.noCell = false;"
               "(W.doc.listeners.DOMContentLoaded || []).forEach(function(f){ f(); f(); }); W.cell.click();"
               "console.log(JSON.stringify({fn: fn, hidden: W.cell.hidden, n: W.posted.length}));")
    assert out == {"fn": "function", "hidden": False, "n": 1}


# 맨 위 문서 셋(보통 화면·폰 단계 껍데기·데스크톱 셸 두 꼴)이 다리와 토큰 자리를 싣는다

SHELLS = {"stage": lambda: stageshell.render_shell("/issues", stamp=("b", 1)),
          "desk-single": lambda: desk.render_shell("/issues", stamp=("b", 1), solo=True),
          "desk-tabs": lambda: desk.render_shell("/issues", stamp=("b", 1), solo=False)}


@pytest.mark.parametrize("kind", sorted(SHELLS))
def test_each_shell_carries_the_bridge_once_and_not_the_bundle(kind, monkeypatch):
    monkeypatch.setattr(ui, "_page_token", lambda: "tk-9")
    out = SHELLS[kind]()
    assert out.count(f'<script src="{ui.addr(ui.APPBRIDGE_JS_URL)}"></script>') == 1
    assert ui.SHELL_JS_URL not in out
    tag = re.search(r'<[^>]* data-token="([^"]*)"', out)                      # 스크립트가 읽는 첫 토큰 자리
    assert tag and tag.group(1) == "tk-9"


@pytest.mark.parametrize("kind", sorted(SHELLS))
def test_shells_tell_the_bridge_their_base(kind, monkeypatch):
    monkeypatch.setattr(ui.config, "base_path", lambda: "/c/kim")
    out = SHELLS[kind]()
    assert 'window.WD_BASE="/c/kim"' in out
    assert out.index("window.WD_BASE") < out.index(ui.addr(ui.APPBRIDGE_JS_URL))


def test_plain_page_gets_the_bridge_from_the_bundle_only():
    assert ui.APPBRIDGE_JS in ui.SHELL_JS_PARTS
    out = ui.page("x", "본문", active="/issues")
    out = out.decode() if isinstance(out, bytes) else out
    assert ui.SHELL_JS_URL in out and "/assets/appbridge" not in out
