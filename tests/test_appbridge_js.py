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
function El(){ this.hidden = true; this.listeners = {}; this.attrs = {}; this.style = {}; }
El.prototype.setAttribute = function(k, v){ this.attrs[k] = String(v); };
El.prototype.removeAttribute = function(k){ delete this.attrs[k]; };
El.prototype.addEventListener = function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); };
El.prototype.click = function(){ var e = {prevented: false, preventDefault: function(){ this.prevented = true; }};
  (this.listeners.click || []).forEach(function(f){ f(e); }); return e; };
El.prototype.getAttribute = function(k){ return this.attrs[k] === undefined ? null : this.attrs[k]; };
function NameEl(){ El.call(this); this.textContent = ''; this.clientWidth = 85; this.attrs['data-app-host'] = 'PC-HOST';
  Object.defineProperty(this, 'innerHTML', {set: function(){ throw new Error('innerHTML 로 넣었다'); }}); }
NameEl.prototype = Object.create(El.prototype);
function boot(opts){
  opts = opts || {};
  var W = {posted: [], calls: [], loads: [], cell: new El(), cons: new El(), rec: new El(), shot: new El(), news: new El(), nm: new NameEl(), tok: new El(), ro: [], mo: []};
  W.tok.attrs['data-token'] = opts.token === undefined ? 'tk-1' : opts.token;
  var doc = {readyState: opts.ready || 'complete', listeners: {},
    querySelector: function(s){
      if (s === '[data-token]') return opts.noToken ? null : W.tok;
      if (s === '[data-app-settings]') return opts.noCell ? null : W.cell;
      if (s === '[data-app-news]') return opts.noNews ? null : W.news;
      if (s === '[data-app-consoles]') return opts.noCons ? null : W.cons;
      if (s === '[data-app-rec]') return opts.noRec ? null : W.rec;
      if (s === '[data-app-photo]') return W.shot;
      if (s === '[data-app-name]') return opts.noName ? null : W.nm;
      if (opts.lay && opts.lay.stage) { var g = lay.stage;
        if (s === 'nav.sg-faces') return g.faces || null;
        if (s === '#sg-head') return g.head; if (s === '#sg-sum') return g.sum; }
      if (opts.lay && opts.lay.top && s === '.top') return opts.lay.top;
      return null; },
    querySelectorAll: function(s){ return s === '[data-app-name-room]' && opts.lay && opts.lay.row ? [].concat(opts.lay.row) : []; },
    getElementById: function(i){ if (i === 'mtog' && opts.drawer) return W.mtog; var g = opts.lay && opts.lay.stage; if (!g) return null; return i === 'sg-head' ? g.head : i === 'sg-sum' ? g.sum : null; },
    documentElement: {clientWidth: opts.vw || 390, classList: {s: {}, contains: function(c){ return !!this.s[c]; }, toggle: function(c, v){ this.s[c] = v; }}},
    body: {classList: {s: {}, contains: function(c){ return !!this.s[c]; }, toggle: function(c, v){ this.s[c] = v; }}},
    createRange: function(){ return {selectNodeContents: function(e){ this.e = e; }, setEndBefore: function(x){ this.x = x; },
      getClientRects: function(){ var x = this.x; return (this.e.lines || []).filter(function(l){ return !x || l.right <= x.r[0]; }); }}; },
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
  var lay = opts.lay; W.lay = lay;
  if (opts.cell) W.nm.attrs['data-app-cell'] = '';
  if (opts.shell || opts.cell) { var sh = opts.shell || {}; top.document = {getElementById: function(){ return sh.head || null; }, querySelector: function(){ return sh.label || null; }}; }
  if (opts.room !== undefined) W.nm.clientWidth = opts.room;
  if (opts.unrendered) W.nm.getClientRects = function(){ return []; };
  win.addEventListener = function(t, f, c){ W.loads.push([t, f, c === true]); };
  W.fetch = function(url, o){
    W.calls.push({url: url, o: o});
    if (opts.netfail) return Promise.reject(new TypeError('Failed to fetch'));
    var st = opts.status || 200;
    return Promise.resolve({ok: st >= 200 && st < 300, status: st,
      json: function(){ return opts.badjson ? Promise.reject(new Error('x')) : Promise.resolve(opts.body || {code: 'ABCD2345', ttl: 60}); }});
  };
  W.mtog = {checked: true}; W.win = win; W.doc = doc;
  W.before = Object.keys(win).slice();
  new Function('window', 'document', 'fetch', SRC)(win, doc, W.fetch);
  return W;
}
globalThis.getComputedStyle = function(){ return {paddingRight: '0px', position: 'static'}; };
globalThis.ResizeObserver = function(cb){ this.cb = cb; (globalThis.__ro = globalThis.__ro || []).push(this); this.observe = function(){}; };
globalThis.MutationObserver = function(cb){ this.cb = cb; (globalThis.__mo = globalThis.__mo || []).push(this); this.observe = function(){}; };
/* 상자 가짜 — r = [left, top, right, bottom], 안 그려진 것은 getClientRects 가 빈다 */
function Box(r, o){ El.call(this); o = o || {}; this.hidden = false; this.r = r; this.gone = !!o.gone; this.lines = o.line ? [box(o.line)] : []; this.cls = o.cls || ''; this.children = []; this.lastElementChild = null;
  var me = this; this.classList = {contains: function(c){ return me.cls.split(' ').indexOf(c) >= 0; }}; }
Box.prototype = Object.create(El.prototype);
/* end = 줄 끝의 단추 — 이슈 목록의 묶음 머리에만 있다 */
Box.prototype.matches = function(s){ return s === '[data-pane=list] section > *' && !!this.end; };
Box.prototype.querySelector = function(){ return this.end || null; };
function box(r){ return {left: r[0], top: r[1], right: r[2], bottom: r[3], width: r[2] - r[0], height: r[3] - r[1]}; }
Box.prototype.getBoundingClientRect = function(){ return box(this.r); };
Box.prototype.getClientRects = function(){ return this.gone ? [] : [box(this.r)]; };
function faces(r, last){ var f = new Box(r); var l = new Box(last); f.lastElementChild = l; return f; }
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


@pytest.mark.parametrize("native,hidden", [
    ("{v: 1}", True), ("{v: 1, news: false}", True), ("{v: 1, news: true}", False), ("{v: 1, news: 'true'}", True), ("{v: 1, news: 1}", True),
    ("{v: 2, news: true}", True), ("null", True), ("{v: 1, news: true, many: true, name: '집'}", False)])
def test_new_version_word_needs_the_app_to_say_so(native, hidden):
    """「앱 설정」 칸의 「새 버전」(판 5) — `news` 가 참일 때만 선다. 옛 앱은 이 값을 안 심는다."""
    out = _run(f"var W = boot({{native: {native}}}); console.log(JSON.stringify({{hidden: W.news.hidden}}));")
    assert out == {"hidden": hidden}


def test_new_version_word_follows_the_app_and_an_old_page_is_fine():
    """앱이 값을 갈아 끼우면 다시 읽는다 — 목록에서 치우면 사라지고, 다음 버전이 나오면 선다. 칸 단추의 듣개는 늘지 않는다."""
    out = _run("var W = boot({native: {v: 1}}), seen = [W.news.hidden];"
               "[true, false, true, undefined].forEach(function(n){ W.top.wdNative = {v: 1, news: n};"
               "  W.loads.forEach(function(l){ if (l[0] === 'wdnative') l[1](); }); seen.push(W.news.hidden); });"
               "W.top.wdNative = {v: 1, news: true}; W.loads.forEach(function(l){ if (l[0] === 'wdnative') l[1](); });"
               "delete W.top.wdNative; W.loads.forEach(function(l){ if (l[0] === 'pageshow') l[1](); }); seen.push(W.news.hidden);"
               "var O = boot({native: {v: 1, news: true}, noNews: true});"
               "console.log(JSON.stringify({seen: seen, clicks: W.cell.listeners.click.length, old: O.cell.hidden}));")
    assert out == {"seen": [True, False, True, False, True, True], "clicks": 1, "old": False}


def test_new_version_word_in_a_framed_cell_reads_the_top_window():
    out = _run("var W = boot({native: {v: 1, news: true}, framed: true}); console.log(JSON.stringify({hidden: W.news.hidden}));")
    assert out == {"hidden": False}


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


# ── 어느 관제소인가(이슈 #20594 판 2 Task 5) — `many` 일 때만 이름이 서고 「관제소 바꾸기」가 선다 ───────────────

_NM = "console.log(JSON.stringify({hidden: W.nm.hidden, text: W.nm.textContent, clicks: (W.nm.listeners.click || []).length}));"


def test_many_puts_the_name_in_the_head_as_a_label_nobody_presses():
    out = _run("var W = boot({native: {v: 1, many: true, name: '사무실 타워'}});" + _NM)
    assert out == {"hidden": False, "text": "사무실 타워", "clicks": 0}


def test_a_long_name_is_cut_after_twenty_letters():
    out = _run("var W = boot({native: {v: 1, many: true, name: '가나다라마바사아자차카타파하거너더러머버서'}});" + _NM)
    assert out["text"] == "가나다라마바사아자차카타파하거너더러머버…"
    out = _run("var W = boot({native: {v: 1, many: true, name: '가나다라마바사아자차카타파하거너더러머버'}});" + _NM)
    assert out["text"] == "가나다라마바사아자차카타파하거너더러머버"     # 딱 스물이면 안 자른다(앱이 받는 이름의 끝, 이슈 #20750)


@pytest.mark.parametrize("name", ["''", "'   '", "undefined", "5", "null"])
def test_an_empty_or_odd_name_is_the_pc_name(name):
    out = _run("var W = boot({native: {v: 1, many: true, name: %s}});" % name + _NM)
    assert out == {"hidden": False, "text": "PC-HOST", "clicks": 0}


def test_the_name_goes_in_as_text_never_markup():
    out = _run("var W = boot({native: {v: 1, many: true, name: '<img src=x onerror=1>'}});" + _NM)      # innerHTML 로 넣으면 가짜 칸이 던진다
    assert out["text"] == "<img src=x onerror=1>"[:20] + "…"


@pytest.mark.parametrize("native", ["{v: 1}", "{v: 1, many: false, name: 'A'}", "{v: 1, many: 'true', name: 'A'}", "{v: 1, many: 1, name: 'A'}"])
def test_without_many_nothing_new_shows(native):
    """관제소가 하나인 사람(과 판 1 앱)에게는 이름도 「관제소 바꾸기」도 없다 — `many` 가 참(true)일 때만이다."""
    out = _run("var W = boot({native: %s});" % native + "console.log(JSON.stringify({name: W.nm.hidden, text: W.nm.textContent, cons: W.cons.hidden, clicks: (W.cons.listeners.click || []).length}));")
    assert out == {"name": True, "text": "", "cons": True, "clicks": 0}


def test_many_stands_the_switch_cell_and_press_posts_consoles():
    out = _run("var W = boot({native: {v: 1, many: true, name: 'A'}}); var e = W.cons.click();"
               "console.log(JSON.stringify({hidden: W.cons.hidden, posted: W.posted, prevented: e.prevented, settings: W.cell.hidden}));")
    assert out == {"hidden": False, "posted": [{"wd": 1, "name": "consoles"}], "prevented": True, "settings": False}


def test_a_page_without_the_label_or_the_cell_does_not_throw():
    out = _run("var W = boot({native: {v: 1, many: true, name: 'A'}, noName: true, noCons: true}); console.log(JSON.stringify(W.posted));")
    assert out == []


def test_the_label_and_cell_wait_for_a_late_wdnative():
    out = _run("var W = boot({ready: 'loading'}); W.win.wdNative = {v: 1, many: true, name: 'B'}; var l = W.doc.listeners.DOMContentLoaded || [];"
               "l.forEach(function(f){ f(); });" + _NM.replace("clicks:", "cons: W.cons.hidden, clicks:"))
    assert out == {"hidden": False, "text": "B", "cons": False, "clicks": 0}


def test_the_label_is_filled_once_even_if_start_runs_twice():
    out = _run("var W = boot({native: {v: 1, many: true, name: 'A'}, ready: 'loading'}); var l = W.doc.listeners.DOMContentLoaded || [];"
               "l.forEach(function(f){ f(); });" "console.log(JSON.stringify({clicks: (W.cons.listeners.click || []).length}));")
    assert out == {"clicks": 1}


# ── 맨 위 문서의 자리: 이름표는 보통 화면 머리와 폰 단계 껍데기 머리에만 있다(처음엔 감춘다) ────────────────

def _plain(**kw):
    out = ui.page("x", "본문", active="/issues", **kw)
    return out.decode() if isinstance(out, bytes) else out


def test_the_plain_page_head_carries_a_hidden_name_label_and_the_switch_cell(monkeypatch):
    monkeypatch.setattr(ui.socket, "gethostname", lambda: "pc-<1>")
    out = _plain()
    label = re.findall(r'<span class="appname"[^>]*></span>', out)
    assert len(label) == 1 and " hidden>" in label[0] and 'data-app-host="pc-&lt;1&gt;"' in label[0]
    assert out.index('<div class="top"') < out.index("data-app-name") < out.index("</h1>") + 500          # 머리 줄 안, 제목 뒤다
    assert re.search(r'<button type="button" class="fabact fabapp" data-app-consoles hidden aria-label="관제소 바꾸기">[^<]*<[^>]*>dns</[^>]*><span class="fabn">관제소<span class="fabpc"> 바꾸기</span></span></button>', out)
    assert re.search(r'data-app-settings hidden>[^<]*<[^>]*>settings</[^>]*><span class="fabn">앱 설정</span><span class="fabnew" data-app-news hidden>새 버전</span></button>', out)


def test_the_stage_shell_carries_the_label_outside_the_head_as_a_direct_child_of_the_body():
    """첫 단계는 `#sg-head` 가 `display:none` 이라 머리 안에 두면 안 보인다 — 머리 밖 `</header>` 바로 뒤에 선다."""
    out = stageshell.render_shell("/issues", stamp=("b", 1))
    head = re.search(r'<header id="sg-head">.*?</header>', out, re.S).group(0)
    assert "data-app-name" not in head
    assert re.search(r'</header><span class="appname" data-app-name data-app-host="[^"]*" hidden></span>', out)
    assert out.count("data-app-name") == 1


def test_golden_normalisation_does_not_swallow_an_empty_host():
    """골든이 PC 이름을 `HOST` 로 바꿔 견주되, 이름이 빈 글이면 차이로 남게 `+`(한 글자 이상)로 읽는다."""
    for f in ("tests/test_my_menu_golden.py", "tests/test_personal_menu_golden.py"):
        src = open(f, encoding="utf-8").read()
        assert "data-app-host=\"[^\"]+\"" in src and "data-app-host=\"[^\"]*\"" not in src, f


def test_a_stage_cell_draws_its_own_cell_label_and_a_desk_slot_none(monkeypatch):
    """폰 단계 칸 문서는 머리를 감추므로 이름표를 `data-app-cell` 꼴로 몸 끝에 따로 싣는다(머리 안에는 안 싣는다). 데스크톱 칸·보통 화면은 그 꼴이 아니다."""
    with monkeypatch.context() as mp:
        mp.setattr(ui, "stage_slot_on", lambda: True)
        out = _plain()
    assert len(re.findall(r'<span class="appname"[^>]*data-app-cell[^>]*hidden></span>', out)) == 1 and out.count("data-app-name") == 1
    assert "data-app-name" not in re.search(r'<div class="top".*?</h1>', out, re.S).group(0)
    assert "data-app-cell" not in _plain() and "data-app-name" in _plain()
    ui.set_slot(True)
    try:
        assert "data-app-name" not in _plain()
    finally:
        ui.set_slot(False)


def test_the_label_is_not_a_button_or_a_link_and_the_css_holds_its_height():
    assert "<button" not in re.search(r'<span class="appname".*?</span>', _plain()).group(0) and "<a " not in re.search(r'<span class="appname".*?</span>', _plain()).group(0)
    css = ui.shell_css() if callable(getattr(ui, "shell_css", None)) else open("web/shell.css", encoding="utf-8").read()
    rule = re.search(r"\.appname\{[^}]*\}", css).group(0)
    assert "pointer-events:none" in rule and "white-space:nowrap" in rule
    assert "max-width:240px" in rule and "flex:1 1 0" in rule                              # 폭 0 으로 셈해 줄바꿈을 안 만든다 — 남은 자리만큼만 선다


def test_a_head_without_room_for_three_letters_shows_no_label():
    """남은 자리가 모자란 머리(이슈 화면 탭 줄)에서는 글자 한두 개만 비치므로 감춘다."""
    out = _run("var W = boot({native: {v: 1, many: true, name: 'A'}, room: 8});" + _NM)
    assert out["hidden"] is True
    out = _run("var W = boot({native: {v: 1, many: true, name: 'A'}, room: 40});" + _NM)
    assert out["hidden"] is False and out["text"] == "A"


def test_the_label_is_measured_again_when_the_window_changes():
    out = _run("var W = boot({native: {v: 1, many: true, name: 'A'}, room: 8}); var a = W.nm.hidden; W.nm.clientWidth = 90;"
               "W.loads.filter(function(l){ return l[0] === 'resize'; }).forEach(function(l){ l[1](); });"
               "console.log(JSON.stringify({before: a, after: W.nm.hidden}));")
    assert out == {"before": True, "after": False}


def test_a_label_in_a_head_not_drawn_yet_is_left_standing():
    """폰 단계 껍데기 머리는 첫 단계에서 `display:none` 이다 — 그때 재면 폭이 0 이라 감추면 둘째 단계에서도 못 본다."""
    out = _run("var W = boot({native: {v: 1, many: true, name: 'A'}, room: 0, unrendered: true});" + _NM)
    assert out["hidden"] is False


# ── 자리 잰다: 폰 단계 껍데기 첫 단계(머리 없음)와 보통 화면 이슈 탭 머리(이슈 #20594 판 2 고침 1회차) ──────────────

_ST = ("var W = boot({native: {v: 1, many: true, name: %s}, vw: %d, lay: {stage: {head: new Box([0, 0, %d, 56], {gone: %s}), "
       "faces: faces([0, 0, %d, 40], %s), sum: %s}}});")
_OUT = ("console.log(JSON.stringify({hidden: W.nm.hidden, nm: W.nm.attrs['data-nm'] || '', top: W.nm.style.top, right: W.nm.style.right, "
        "max: W.nm.style.maxWidth, lh: W.nm.style.lineHeight, mark: !!W.doc.body.classList.s['sg-nm']}));")


def _stage(vw, last_right, name="'사무실 타워 관제소'", head_gone="true", sum_="null"):
    return _run(_ST % (name, vw, vw, head_gone, vw, f"[0, 0, {last_right}, 40]", sum_) + _OUT)


def test_first_stage_step_puts_the_name_at_the_right_end_of_the_tab_row():
    """첫 단계는 머리 줄이 없다 — 면 줄(탭 줄)의 마지막 탭 오른쪽 남는 자리에 선다(390 에서 남는 80px 남짓)."""
    out = _stage(390, 300)
    assert out["hidden"] is False and out["nm"] == "ab"
    assert out["top"] == "0px" and out["lh"] == "40px"                       # 탭 줄과 같은 높이·세로 가운데
    assert out["right"] == "8px" and out["max"] == "74px"                    # 390 − 8 − 300 − 8
    assert out["mark"] is False                                              # 머리 몫의 비킴을 안 단다


def test_first_stage_step_at_360_still_shows_when_two_letters_fit():
    out = _stage(360, 322)                                                   # 남는 자리 22px — 두 글자 폭(26) 못 미침 → 감춘다
    assert out["hidden"] is True
    out = _stage(360, 315)                                                   # 29px — 두 글자와 말줄임이 든다
    assert out["hidden"] is False and out["max"] == "29px"


def test_a_full_tab_row_falls_back_to_the_right_end_of_the_summary_line():
    s = "(function(){var e = new Box([0, 40, 390, 64]); e.lines = [box([16, 44, 270, 60])]; return e; })()"
    out = _stage(390, 380, sum_=s)                                           # 탭 줄은 찼다(남는 2px)
    assert out["hidden"] is False and out["nm"] == "ab"
    assert out["top"] == "44px" and out["lh"] == "16px"                      # 요약 글줄과 같은 높이
    assert out["right"] == "16px" and out["max"] == "96px"                   # 390 − 16 − 270 − 8


def test_no_tab_row_and_no_summary_means_no_label():
    """결정·머지 큐·현황 처럼 첫 단계에 줄이 하나도 없는 화면에는 이름표를 놓을 자리가 없다 — 새 줄을 만들지 않는다."""
    out = _run("var W = boot({native: {v: 1, many: true, name: 'A'}, vw: 390, lay: {stage: {head: new Box([0, 0, 390, 56], {gone: true}), faces: null, sum: null}}});" + _OUT)
    assert out["hidden"] is True


def test_with_the_head_standing_the_label_is_the_heads_and_the_title_gives_way():
    out = _stage(390, 300, head_gone="false")
    assert out["hidden"] is False and out["nm"] == "head" and out["top"] == "" and out["max"] == "" and out["mark"] is True


def _head_room(title, sub="null", cls=(), cut=False):
    """머리(폭 390)에 제목·부제 글줄이 끝난 자리를 주고 이름표 폭을 잰다."""
    marks = "".join(f"W.doc.body.classList.s['{c}'] = true; " for c in cls)
    return _run("var t = new Box([48, 8, 258, 28]), s = %s; t.lines = [box(%s)]; t.clientWidth = 210; t.scrollWidth = %d; var h = new Box([0, 0, 390, 56]); "
                "h.querySelector = function(q){ return q === '.sg-t' ? t : q === '.sg-s' ? s : null; };"
                "var W = boot({native: {v: 1, many: true, name: '사무실 타워 관제소 서울 본점 하나'}, vw: 390, lay: {stage: {head: h, faces: null, sum: null}}}); " % (sub, title, 700 if cut else 210)
                + marks + "W.loads.filter(function(l){ return l[0] === 'resize'; }).forEach(function(l){ l[1](); });" + _OUT)


def test_a_short_title_leaves_its_empty_room_to_a_long_name():
    """머리는 이름 몫 108px 을 늘 비워 두고, 제목과 부제가 일찍 끝나면 남는 만큼 이름표를 넓힌다(이슈 #20750). 긴 제목은 한 글자도 더 안 줄인다."""
    out = _head_room("[48, 8, 120, 28]")
    assert out["nm"] == "head" and out["max"] == "246px"                                  # 390 − 16 − 120 − 8
    assert _head_room("[48, 8, 120, 28]", "(function(){var e = new Box([48, 28, 258, 44]); e.lines = [box([48, 28, 200, 44])]; return e; })()")["max"] == "166px"     # 부제가 더 길다
    assert _head_room("[48, 8, 120, 28]", cls=("sg-m",))["max"] == "210px"                # ⋮ 자리(52)를 뺀다
    assert _head_room("[48, 8, 241, 28]", cut=True)["max"] == ""                          # 말줄임된 긴 제목 — 글줄은 「…」 앞에서 끝나지만 칸 끝(258)으로 잰다
    assert _head_room("[48, 8, 120, 28]", cls=("sg-sc",))["max"] == ""                    # 칩 무리가 선 머리


@pytest.mark.parametrize("name,width", [("'집'", 360), ("'회사'", 360), ("'집'", 390), ("'회사'", 390)])
def test_a_short_name_is_whole_where_the_room_is_given(name, width):
    out = _stage(width, 315 if width == 360 else 300, name=name)
    assert out["hidden"] is False and int(out["max"][:-2]) >= 26


# 보통 화면 이슈 탭 머리 — 탭 줄(.wf-tabs)·같은 줄의 칩(.topscope)·요약 줄(.sub)
def _top(vw, tabs, chip, sub_line, extra=""):
    kids = [f"new Box({tabs}, {{cls: 'wf-tabs'}})"]
    if chip:
        kids.append(f"new Box({chip}, {{cls: 'topscope'}})")
    kids.append(f"new Box([0, 100, {vw - 12}, 120], {{cls: 'sub', line: {sub_line}}})")
    return _run("var T = new Box([12, 0, %d, 120]); T.children = [%s]; var W = boot({native: {v: 1, many: true, name: '사무실 타워 관제소'}, vw: %d, lay: {top: T}});" % (vw - 12, ", ".join(kids), vw) + _OUT.replace("mark: !!W.doc.body.classList.s['sg-nm']", "mark: 0"))


def test_plain_issue_head_at_360_puts_the_name_at_the_right_end_of_the_tab_row():
    out = _top(360, "[16, 9, 269, 59]", None, "[12, 102, 280, 118]")           # 칩은 다음 줄로 내려가 탭 줄 오른쪽이 비었다
    assert out["hidden"] is False and out["nm"] == "ab" and out["top"] == "9px" and out["lh"] == "50px"
    assert out["right"] == "0px" and out["max"] == "71px"                          # 348 − 269 − 8


def test_plain_issue_head_at_390_goes_to_the_summary_line_when_the_chip_shares_the_tab_row():
    out = _top(390, "[16, 9, 269, 59]", "[277, 12, 362, 50]", "[12, 102, 270, 118]")      # 칩이 같은 줄을 차지해 탭 줄 오른쪽엔 8px 만 남는다
    assert out["hidden"] is False and out["nm"] == "ab" and out["top"] == "102px" and out["lh"] == "16px"
    assert out["max"] == "100px"                                                    # 378 − 270 − 8


def test_plain_issue_head_with_no_room_anywhere_shows_nothing():
    out = _top(390, "[16, 9, 269, 59]", "[277, 12, 362, 50]", "[12, 102, 372, 118]")
    assert out["hidden"] is True


# 값이 바뀌거나 머리 안이 늦게 바뀔 때

def test_pageshow_from_the_bfcache_reads_wdnative_again():
    out = _run("var W = boot({native: {v: 1, many: true, name: '처음'}}); var first = W.nm.textContent;"
               "W.top.wdNative = {v: 1, many: true, name: '바뀜'}; W.loads.filter(function(l){ return l[0] === 'pageshow'; }).forEach(function(l){ l[1]({persisted: true}); });"
               "var second = W.nm.textContent;"
               "W.top.wdNative = {v: 1, many: false, name: '바뀜'}; W.loads.filter(function(l){ return l[0] === 'pageshow'; }).forEach(function(l){ l[1]({persisted: true}); });"
               "console.log(JSON.stringify({first: first, second: second, nameHidden: W.nm.hidden, consHidden: W.cons.hidden, listeners: (W.cons.listeners.click || []).length}));")
    assert out == {"first": "처음", "second": "바뀜", "nameHidden": True, "consHidden": True, "listeners": 1}


def test_pageshow_brings_them_back_when_many_turns_true_again_without_a_second_click_listener():
    out = _run("var W = boot({native: {v: 1, many: false}}); var a = [W.nm.hidden, W.cons.hidden]; W.top.wdNative = {v: 1, many: true, name: 'B'};"
               "W.loads.filter(function(l){ return l[0] === 'pageshow'; }).forEach(function(l){ l[1]({persisted: true}); });"
               "W.loads.filter(function(l){ return l[0] === 'pageshow'; }).forEach(function(l){ l[1]({persisted: true}); });"
               "console.log(JSON.stringify({a: a, name: W.nm.hidden, cons: W.cons.hidden, text: W.nm.textContent, n: (W.cons.listeners.click || []).length}));")
    assert out == {"a": [True, True], "name": False, "cons": False, "text": "B", "n": 1}


_CHANGED = "W.loads.filter(function(l){ return l[0] === 'wdnative'; }).forEach(function(l){ l[1]({}); });"


def test_the_app_own_event_reads_wdnative_again_without_a_fake_pageshow():
    """앱은 뜬 문서의 값을 갈아 끼우고 `wdnative` 를 쏜다 — `pageshow` 를 흉내 내면 다른 화면의 듣개(열린 예약 창 닫기)까지 깨운다."""
    out = _run("var W = boot({native: {v: 1, many: true, name: '처음'}}); var first = W.nm.textContent;"
               "W.top.wdNative = {v: 1, many: true, name: '바뀜'};" + _CHANGED + "var second = W.nm.textContent;"
               "W.top.wdNative = {v: 1, many: false, name: '바뀜'};" + _CHANGED +
               "console.log(JSON.stringify({first: first, second: second, nameHidden: W.nm.hidden, consHidden: W.cons.hidden, listeners: (W.cons.listeners.click || []).length}));")
    assert out == {"first": "처음", "second": "바뀜", "nameHidden": True, "consHidden": True, "listeners": 1}


def test_a_value_that_arrives_after_the_first_document_still_brings_the_cells_up():
    out = _run("var W = boot({}); var a = [W.cell.hidden, W.cons.hidden]; W.top.wdNative = {v: 1, many: true, name: 'B'};" + _CHANGED +
               "console.log(JSON.stringify({a: a, cell: W.cell.hidden, cons: W.cons.hidden, text: W.nm.textContent, link: typeof W.win.wdAppLink}));")
    assert out == {"a": [True, True], "cell": False, "cons": False, "text": "B", "link": "function"}


def test_the_event_is_handed_down_to_frames_and_a_foreign_frame_does_not_stop_it():
    out = _run("var W = boot({native: {v: 1, many: true, name: 'A'}}), got = []; function Ev(t){ this.type = t; }"
               "W.win[0] = new Proxy({}, {get: function(){ throw new Error('SecurityError'); }});"
               "W.win[1] = {Event: Ev, dispatchEvent: function(e){ got.push(e.type); }}; W.win.length = 2;" + _CHANGED +
               "console.log(JSON.stringify(got));")
    assert out == ["wdnative"]


def test_a_late_chip_in_the_head_is_measured_again_by_the_observers():
    """늦게 서는 칩이 탭 줄 옆 자리를 먹으면(ResizeObserver·MutationObserver 가 알린다) 도로 감추고, 치워지면 다시 낸다."""
    out = _run("var T = new Box([12, 0, 378, 120]); var tabs = new Box([16, 9, 269, 59], {cls: 'wf-tabs'}), chip = new Box([277, 12, 300, 50], {cls: 'topscope'}),"
               "sub = new Box([0, 100, 378, 120], {cls: 'sub', line: [12, 102, 372, 118]}); T.children = [tabs, chip, sub];"
               "var W = boot({native: {v: 1, many: true, name: 'A'}, vw: 390, lay: {top: T}}); var a = W.nm.hidden; chip.r = [277, 12, 372, 50];"
               "(globalThis.__ro || []).forEach(function(o){ o.cb(); }); await new Promise(function(r){ setTimeout(r, 80); }); var b = W.nm.hidden;"
               "chip.r = [277, 12, 280, 50]; (globalThis.__mo || []).forEach(function(o){ o.cb(); }); await new Promise(function(r){ setTimeout(r, 80); });"
               "console.log(JSON.stringify({a: a, b: b, c: W.nm.hidden, ro: (globalThis.__ro || []).length > 0, mo: (globalThis.__mo || []).length > 0}));")
    assert out == {"a": False, "b": True, "c": False, "ro": True, "mo": True}


# ── 폰 단계 칸 문서: 첫 단계에 줄이 없는 화면(결정·머지 큐)은 제 쪽의 표지 줄(data-app-name-room)에 놓는다 ───────────────

def _cell(vw, last_right, name="'사무실 타워 관제소'", many="true", shell="", row_lines=None):
    lines = row_lines or f"[box([20, 10, {vw - 20}, 60]), box([20, 70, 60, 110]), box([70, 70, 200, 110]), box([210, 70, {last_right}, 110])]"
    return _run("var row = new Box([0, 0, %d, 140]); row.lines = %s;"
                "var W = boot({native: {v: 1, many: %s, name: %s}, framed: true, cell: true, vw: %d, lay: {row: row}%s});" % (vw, lines, many, name, vw, shell)
                + _OUT.replace("mark: !!W.doc.body.classList.s['sg-nm']", "mark: 0"))


def test_a_cell_page_puts_the_name_at_the_right_end_of_its_marked_chip_row():
    out = _cell(390, 295)
    assert out["hidden"] is False and out["nm"] == "ab"
    assert out["top"] == "70px" and out["lh"] == "40px"                  # 위쪽 입력 줄이 아니라 마지막 줄(칩 줄)에 겹쳐 선다
    assert out["right"] == "0px" and out["max"] == "87px"                # 390 − 295 − 8


def test_a_cell_page_at_360_with_short_and_long_names():
    out = _cell(360, 295, name="'집'")
    assert out["hidden"] is False and out["max"] == "57px"
    assert _cell(360, 295)["hidden"] is False


def test_a_cell_page_with_less_than_two_letters_of_room_shows_nothing():
    assert _cell(390, 366)["hidden"] is True                              # 남는 16px


def test_a_cell_page_shows_no_name_unless_many_is_true():
    assert _cell(390, 295, many="false")["hidden"] is True
    assert _cell(390, 295, many="'true'")["hidden"] is True


def test_a_cell_page_leaves_the_name_to_the_shell_head_or_the_shell_label():
    """껍데기 머리가 서 있거나(둘째 단계) 껍데기가 이미 이름을 보이면 칸 문서는 안 놓는다 — 이름은 하나만 보인다."""
    assert _cell(390, 295, shell=", shell: {head: new Box([0, 0, 390, 56])}")["hidden"] is True
    assert _cell(390, 295, shell=", shell: {label: new Box([300, 0, 380, 40])}")["hidden"] is True
    assert _cell(390, 295, shell=", shell: {head: new Box([0, 0, 390, 56], {gone: true})}")["hidden"] is False


def test_a_cell_page_without_a_marked_row_or_with_a_hidden_one_shows_nothing():
    out = _run("var W = boot({native: {v: 1, many: true, name: 'A'}, framed: true, cell: true, vw: 390, lay: {}});" + _OUT.replace("mark: !!W.doc.body.classList.s['sg-nm']", "mark: 0"))
    assert out["hidden"] is True
    out = _run("var row = new Box([0, 0, 390, 40], {gone: true}); var W = boot({native: {v: 1, many: true, name: 'A'}, framed: true, cell: true, vw: 390, lay: {row: row}});"
               + _OUT.replace("mark: !!W.doc.body.classList.s['sg-nm']", "mark: 0"))
    assert out["hidden"] is True


def test_the_issue_list_uses_the_first_visible_marked_row_and_stops_before_its_end_button():
    """「세 열」은 열마다 표지 줄이 있다 — 안 선 열의 것은 건너뛴다. 줄 끝에 단추가 있으면 글과 단추 사이가 남는 자리다."""
    out = _run("var a = new Box([0, 0, 390, 40], {gone: true}), row = new Box([0, 50, 390, 90]); row.end = new Box([330, 50, 378, 90]);"
               "row.lines = [box([12, 60, 150, 80]), box([330, 60, 378, 80])];"
               "var W = boot({native: {v: 1, many: true, name: '집'}, framed: true, cell: true, vw: 390, lay: {row: [a, row]}});"
               + _OUT.replace("mark: !!W.doc.body.classList.s['sg-nm']", "mark: 0"))
    assert out["hidden"] is False and out["top"] == "60px"
    assert out["right"] == "68px" and out["max"] == "164px"              # 끝은 330 − 8, 폭은 322 − 150 − 8


def test_a_cell_page_name_is_hidden_again_on_pageshow_when_many_goes_false():
    out = _run("var row = new Box([0, 0, 390, 140]); row.lines = [box([20, 70, 60, 110])]; var W = boot({native: {v: 1, many: true, name: 'A'}, framed: true, cell: true, vw: 390, lay: {row: row}});"
               "var a = W.nm.hidden; W.top.wdNative = {v: 1, many: false}; W.loads.filter(function(l){ return l[0] === 'pageshow'; }).forEach(function(l){ l[1]({persisted: true}); });"
               "console.log(JSON.stringify({a: a, b: W.nm.hidden}));")
    assert out == {"a": False, "b": True}


# ── 폰 녹음으로 가는 길(이슈 #20594 판 4 Task 5) — `rec` 가 참(true)일 때만 칸이 서고, 앱 안에서 참이 아니면 메뉴의 길도 빠진다 ──────

_REC = "console.log(JSON.stringify({hidden: W.rec.hidden, off: !!W.doc.documentElement.classList.s['wd-norec'], clicks: (W.rec.listeners.click || []).length}));"


def test_rec_true_stands_the_cell_and_keeps_the_menu_links():
    assert _run("var W = boot({native: {v: 1, rec: true}});" + _REC) == {"hidden": False, "off": False, "clicks": 1}


@pytest.mark.parametrize("native", ["{v: 1}", "{v: 1, rec: false}", "{v: 1, rec: 'true'}", "{v: 1, rec: 1}"])
def test_in_an_app_without_rec_the_cell_stays_hidden_and_the_menu_links_drop(native):
    assert _run("var W = boot({native: %s});" % native + _REC) == {"hidden": True, "off": True, "clicks": 0}


def test_a_browser_keeps_the_menu_link_and_never_stands_the_cell():
    assert _run("var W = boot({});" + _REC) == {"hidden": True, "off": False, "clicks": 0}


def test_press_on_the_rec_cell_posts_rec_and_nothing_else():
    out = _run("var W = boot({native: {v: 1, rec: true}}); var e = W.rec.click(); console.log(JSON.stringify({posted: W.posted, prevented: e.prevented}));")
    assert out == {"posted": [{"wd": 1, "name": "rec"}], "prevented": True}
    out = _run("var W = boot({native: {v: 1, rec: true}}); W.rec.click(); console.log(JSON.stringify({raw: Object.keys(W.posted[0]).sort()}));")
    assert out == {"raw": ["name", "wd"]}                                   # 인자 없는 말이다


def test_the_rec_cell_follows_a_value_the_app_swaps_in():
    out = _run("var W = boot({native: {v: 1, rec: true}}), log = [];"
               "function snap(){ log.push([W.rec.hidden, !!W.doc.documentElement.classList.s['wd-norec']]); }"
               "function fire(){ W.loads.filter(function(x){ return x[0] === 'wdnative'; }).forEach(function(x){ x[1](); }); snap(); }"
               "snap(); W.top.wdNative = {v: 1, rec: false}; fire(); W.top.wdNative = {v: 1, rec: true}; fire(); W.top.wdNative = undefined; fire();"
               "console.log(JSON.stringify({log: log, clicks: W.rec.listeners.click.length}));")
    assert out == {"log": [[False, False], [True, True], [False, False], [True, False]], "clicks": 1}


# 메뉴·검색·하단 탭의 `/app/rec` 링크 — 폰 단계 껍데기는 링크를 칸(iframe)에 싣는데 앱이 그 이동을 늘 가로채는 것은 아니라, 다리가 누름을 먼저 받는다.
# window capture 에서 이동을 막고 표를 달고, window bubble 까지 온 누름만 녹음 화면을 연다(그 사이의 손짓이 삼키면 안 온다)
_PRESS = (r"""
var NOW = 1000; Date.now = function(){ return NOW; };
function link(href){ return {getAttribute: function(){ return href; }}; }
function ev(a, o){ return Object.assign({defaultPrevented: false, stopped: false, button: 0, detail: 1,
  preventDefault: function(){ this.defaultPrevented = true; }, stopPropagation: function(){ this.stopped = true; },
  target: {closest: function(s){ return s === 'a[href]' ? a : null; }}}, o || {}); }
function fire(W, type, capture, e){ W.loads.filter(function(x){ return x[0] === type && x[2] === capture; }).forEach(function(x){ x[1](e); }); }
function down(W, a){ fire(W, 'pointerdown', true, ev(a)); }
/* `swallow` 는 window capture 와 bubble 사이(문서의 손짓)가 누름을 삼킨 것 */
function press(W, href, o){
  o = o || {};
  var a = o.a || (href === null ? null : link(href)), e = ev(a, o.e);
  fire(W, 'click', true, e);
  if (o.swallow) { e.preventDefault(); e.stopPropagation(); }
  if (!e.stopped) fire(W, 'click', false, e);
  return [e.defaultPrevented, e.stopped, e.wdRec || ''];
}
""")


def test_a_menu_link_to_rec_posts_rec_and_does_not_navigate():
    out = _run(_PRESS + "var W = boot({native: {v: 1, rec: true}}); var r = press(W, '/app/rec'); console.log(JSON.stringify({r: r, posted: W.posted}));")
    assert out == {"r": [True, False, "tap"], "posted": [{"wd": 1, "name": "rec"}]}          # 전파는 안 끊는다 — 화면의 뒤 손잡이가 돈다
    out = _run(_PRESS + "var W = boot({native: {v: 1, rec: true}, base: '/c/kim'}); var a = press(W, '/app/rec'), b = press(W, '/c/kim/app/rec');"
               "console.log(JSON.stringify({a: a, b: b, n: W.posted.length}));")
    assert out == {"a": [False, False, ""], "b": [True, False, "tap"], "n": 1}


@pytest.mark.parametrize("native,href", [("{v: 1, rec: true}", "'/issues'"), ("{v: 1, rec: true}", "'/app/rec2'"), ("{v: 1, rec: true}", "null"),
                                         ("{v: 1, rec: false}", "'/app/rec'"), ("{v: 1}", "'/app/rec'")])
def test_other_links_and_apps_without_rec_are_left_alone(native, href):
    out = _run(_PRESS + "var W = boot({native: %s}); var r = press(W, %s); console.log(JSON.stringify({r: r, posted: W.posted}));" % (native, href))
    assert out == {"r": [False, False, ""], "posted": []}


@pytest.mark.parametrize("e", ["{defaultPrevented: true}", "{button: 1}", "{ctrlKey: true}", "{metaKey: true}", "{shiftKey: true}", "{altKey: true}"])
def test_a_swallowed_or_modified_press_is_left_alone(e):
    out = _run(_PRESS + "var W = boot({native: {v: 1, rec: true}}); var r = press(W, '/app/rec', {e: %s});" % e +
               "console.log(JSON.stringify({mark: r[2], posted: W.posted}));")
    assert out == {"mark": "", "posted": []}


def test_a_press_the_page_swallows_on_the_way_opens_nothing():
    """길게 누르기 고르개·시트의 뒤따르는 click 먹기·가장자리 끌기는 전파를 끊는다 — bubble 까지 안 온다."""
    out = _run(_PRESS + "var W = boot({native: {v: 1, rec: true}, drawer: true}); W.win.esqSheet = {isOpen: function(){ return true; }, close: function(){ throw new Error('닫았다'); }};"
               "press(W, '/app/rec', {swallow: true}); console.log(JSON.stringify({posted: W.posted, mtog: W.mtog.checked}));")
    assert out == {"posted": [], "mtog": True}


def test_long_press_then_release_opens_nothing_and_a_short_press_opens():
    out = _run(_PRESS + "var W = boot({native: {v: 1, rec: true}}), log = [], a = link('/app/rec');"
               "function go(ms, e){ down(W, a); NOW += ms; var r = press(W, '/app/rec', {a: a, e: e}); log.push([r[0], r[2], W.posted.length]); }"
               "go(500); go(2000); go(499); go(2000, {detail: 0});"
               "W.win.esqFeel = {K: {hold: 100}}; go(120); console.log(JSON.stringify(log));")
    # 길게 누른 것도 이동은 막고 표를 단다(껍데기가 탭을 안 옮긴다). 자판 누름(detail 0)은 누른 시간과 무관하다
    assert out == [[True, "held", 0], [True, "held", 0], [True, "tap", 1], [True, "tap", 2], [True, "held", 2]]


def test_opening_the_recorder_closes_the_menu_sheet_and_the_drawer():
    out = _run(_PRESS + "var W = boot({native: {v: 1, rec: true}, drawer: true}), closed = 0; W.win.esqSheet = {isOpen: function(){ return true; }, close: function(){ closed++; }};"
               "press(W, '/app/rec'); console.log(JSON.stringify({closed: closed, mtog: W.mtog.checked, n: W.posted.length}));")
    assert out == {"closed": 1, "mtog": False, "n": 1}


def test_the_stage_tab_bar_steps_aside_for_a_press_the_bridge_claimed():
    """껍데기의 하단 탭은 문서 capture 에서 누름을 먹고 칸을 옮긴다 — 다리가 표를 단 누름은 건드리지 않는다."""
    body = ui.STAGE_JS[ui.STAGE_JS.index("function onNavClick(ev){"):]
    assert body.index("if(ev.wdRec)return;") < body.index("ev.preventDefault();")


def test_the_hiding_rule_is_in_the_shell_css_and_the_cell_stands_before_app_settings():
    assert re.search(r'html\.wd-norec a\[href\$="/app/rec"\]\{display:none !important\}', ui.CSS)
    out = _plain()
    assert re.search(r'<button type="button" class="fabact fabapp" data-app-rec hidden>[^<]*<[^>]*>graphic_eq</[^>]*><span class="fabn">폰 녹음</span></button>', out)
    assert out.index("data-app-rec") < out.index("data-app-consoles") < out.index("data-app-settings")      # 앱 설정이 절 머리 줄의 오른쪽 끝이다(이슈 #20679)


# ── 빠른 액션의 「사진 찍기」(이슈 #20792 판 2) ──────────────────────────────────

@pytest.mark.parametrize("native", ["null", "{v: 1}", "{v: 1, rec: true}", "{v: 1, photo: false}", "{v: 1, photo: 'true'}", "{v: 2, photo: true}"])
def test_without_a_camera_in_the_app_the_photo_cell_stays_hidden(native):
    out = _run(f"var W = boot({{native: {native}}}); console.log(JSON.stringify({{hidden: W.shot.hidden, clicks: (W.shot.listeners.click || []).length}}));")
    assert out == {"hidden": True, "clicks": 0}


def test_the_photo_cell_stands_and_a_press_says_photo_once_then_closes_the_sheet():
    out = _run("var W = boot({native: {v: 1, photo: true}, drawer: true}), log = [];"
               "W.win.esqSheet = {isOpen: function(){ return true; }, close: function(){ log.push(W.posted.length); }};"
               "var e = W.shot.click(); console.log(JSON.stringify({hidden: W.shot.hidden, posted: W.posted, prevented: e.prevented, closed: log, mtog: W.mtog.checked}));")
    assert out == {"hidden": False, "posted": [{"wd": 1, "name": "photo"}], "prevented": True, "closed": [1], "mtog": False}      # 말한 뒤에 닫는다


def test_the_photo_cell_follows_the_app_value_without_a_second_listener():
    out = _run("var W = boot({native: {v: 1}}), seen = [W.shot.hidden];"
               "[true, false, true, undefined, true].forEach(function(p){ W.top.wdNative = {v: 1, photo: p};"
               "  W.loads.forEach(function(l){ if (l[0] === 'wdnative') l[1](); }); seen.push(W.shot.hidden); });"
               "W.shot.click(); console.log(JSON.stringify({seen: seen, posted: W.posted}));")
    assert out == {"seen": [True, False, True, False, True, False], "posted": [{"wd": 1, "name": "photo"}]}


def test_the_photo_cell_stands_after_the_recorder_cell():
    out = _plain()
    assert re.search(r'<button type="button" class="fabact fabapp" data-app-photo hidden>[^<]*<[^>]*>photo_camera</[^>]*><span class="fabn">사진 찍기</span></button>', out)
    assert out.index("data-app-rec") < out.index("data-app-photo") < out.index("data-app-consoles")


# 검색 결과의 「폰 녹음」(작업 7c) — 검색 창은 고른 결과를 누름이 아니라 스크립트(`go`)로 옮긴다. 앱이 녹음 화면을 띄운 뒤 뒤로 가도
# 보던 화면이 남게, 그 주소는 옮기지 않고 메뉴 누름과 같은 말(`rec`)을 보낸다. 창과 `/search` 페이지가 같은 `go` 를 지난다
def _cut(start, end="\n  };\n"):
    src = ui.SEARCHWIN_JS
    a = src.index(start)
    return src[a:src.index(end, a) + len(end)]


def _pick(native, act, base="", href="/app/rec"):
    """다리를 띄운 창에서 검색 창의 `key`·`activate`·`leave`·`going`·`move`·`go` 원문을 그대로 돌린다. `act` 는 고르는 길."""
    fns = (_cut("  function app(h){", "\n  }\n") + _cut("  function go(h){", "\n") +
           _cut("  P.leave = function") + _cut("  P.move = function") + _cut("  P.going = function", "\n") + _cut("  P.activate = function") + _cut("  P.key = function"))
    return _run(
        "var S0 = {}; (new Function('window', %s))(S0);\n" % json.dumps(ui.SEARCH_JS)
        + "var W = boot({native: %s, base: %s});\n" % (native or "undefined", json.dumps(base))
        + "var loc = {href: 'HERE', origin: 'o'}, opened = [], closed = 0, row = {kind: 'jump', key: 'jump:x', title: '폰 녹음', href: %s};\n" % json.dumps(href)
        + "W.win.open = function(u){ opened.push(u); };\n"
        + "var P = (new Function('window', 'location', 'WDB', 'S', 'navigator', 'isPf', 'beacon', 'var recentQ = [];\\n' + %s"
          " + '\\nreturn P;'))(W.win, loc, %s, S0._srch, {}, function(){ return false; }, function(){});\n" % (json.dumps("var P = {};\n" + fns), json.dumps(base))
        + "var me = Object.assign(Object.create(P), {flat: [row], st: {sel: 0, q: ''}, toast: function(){}, close: function(r, then){ closed++; if (then) then(); }});\n"
        + act + "\nconsole.log(JSON.stringify({posted: W.posted, href: loc.href, opened: opened, closed: closed}));")


_OPEN = "me.activate('open');"
_ENTER = "me.key({key: 'Enter', preventDefault: function(){}});"
_LEAVE = "me.leave(row.href, false);"
_REC_SAID = [{"wd": 1, "name": "rec"}]


@pytest.mark.parametrize("act", [_OPEN, _ENTER, _LEAVE])
def test_picking_the_recorder_in_search_tells_the_app_and_stays_on_the_screen(act):
    assert _pick("{v: 1, rec: true}", act) == {"posted": _REC_SAID, "href": "HERE", "opened": [], "closed": 1}


def test_picking_the_recorder_under_a_base_path():
    assert _pick("{v: 1, rec: true}", _OPEN, base="/c/kim") == {"posted": _REC_SAID, "href": "HERE", "opened": [], "closed": 1}


@pytest.mark.parametrize("native", [None, "{v: 1}", "{v: 1, rec: false}", "{v: 2, rec: true}"])
@pytest.mark.parametrize("act", [_OPEN, _ENTER])
def test_outside_an_app_that_records_search_navigates_as_before(native, act):
    assert _pick(native, act) == {"posted": [], "href": "/app/rec", "opened": [], "closed": 1}


@pytest.mark.parametrize("href", ["/issues", "/app/rec2"])
def test_other_search_results_navigate_in_the_app_too(href):
    assert _pick("{v: 1, rec: true}", _OPEN, href=href) == {"posted": [], "href": href, "opened": [], "closed": 1}


def test_opening_the_recorder_result_in_a_new_tab_is_unchanged():
    assert _pick("{v: 1, rec: true}", "me.activate('newtab');") == {"posted": [], "href": "HERE", "opened": ["/app/rec"], "closed": 0}


def test_the_app_value_is_read_when_the_result_is_picked():
    """앱이 떠 있는 문서의 값을 갈아 끼울 수 있다 — 다리를 실을 때가 아니라 고를 때의 값을 본다."""
    out = _pick("{v: 1, rec: true}", "W.top.wdNative = {v: 1, rec: false}; " + _OPEN)
    assert out == {"posted": [], "href": "/app/rec", "opened": [], "closed": 1}


def test_a_stage_cell_document_tells_the_app_too():
    out = _run("var W = boot({native: {v: 1, rec: true}, framed: true}); console.log(JSON.stringify({took: W.win.wdAppRec('/app/rec'), posted: W.posted}));")
    assert out == {"took": True, "posted": _REC_SAID}


def test_a_browser_makes_no_recorder_global():
    assert _run("var W = boot({}); console.log(JSON.stringify(Object.keys(W.win).filter(function(k){ return W.before.indexOf(k) < 0; })));") == []


# ── 들려주기(이슈 #20349, 결정 20349.1) ── 앱의 웹뷰에는 `speechSynthesis` 가 없어 앱이 말한다
_CLOCK = ("var T0 = [], realST = setTimeout; globalThis.setTimeout = function(f, ms){ if (ms < 500) return realST(f, ms); T0.push({f: f, ms: ms, on: true}); return T0.length; };"
          "globalThis.clearTimeout = function(n){ if (T0[n - 1]) T0[n - 1].on = false; }; function due(){ T0.forEach(function(x){ if (x.on) { x.on = false; x.f(); } }); }")
_SAY = _CLOCK + "var log = [], W = boot({native: {v: 1, say: true}}), S = W.win.wdSay, B = function(o){ W.win.wdSayBack(o); }, last = function(){ return W.posted[W.posted.length - 1]; };" \
       "function on(n){ return {start: function(){ log.push(n + ' start'); }, end: function(){ log.push(n + ' end'); }, error: function(w){ log.push(n + ' error ' + w); }}; }"


@pytest.mark.parametrize("opts", ["{}", "{native: {v: 1}}", "{native: {v: 1, say: 1}}", "{framed: true, native: {v: 1, say: true}}", "{foreign: true}"])
def test_only_the_top_page_of_an_app_that_speaks_gets_the_voice(opts):
    assert _run(f"var W = boot({opts}); console.log(JSON.stringify([typeof W.win.wdSay, typeof W.win.wdSayBack]));") == ["undefined", "undefined"]


def test_a_voice_that_arrives_late_stands_and_one_taken_back_goes():
    out = _run("var W = boot({}), a = typeof W.win.wdSay; W.top.wdNative = {v: 1, say: true};" + _CHANGED + "var s = W.win.wdSay;" + _CHANGED + "var same = s === W.win.wdSay;"
               "W.top.wdNative = {v: 1};" + _CHANGED + "console.log(JSON.stringify([a, typeof s, same, typeof W.win.wdSay]));")
    assert out == ["undefined", "object", True, "undefined"]


def test_probe_answers_once_and_silence_is_no_voice():
    out = _run(_SAY + "S.can(function(v){ log.push(v); }); var p = last(); B({id: p.id, ev: 'ready'}); B({id: p.id, ev: 'none'}); S.can(function(v){ log.push(v); }); B({id: last().id, ev: 'none'});"
               "S.can(function(v){ log.push(v); }); var q = last(), ms = T0[2].ms; due(); B({id: q.id, ev: 'ready'});"
               "console.log(JSON.stringify([p.wd, p.name, p.act, /^[A-Za-z0-9]{1,32}$/.test(p.id), p.id !== q.id, ms, log]));")
    assert out == [1, "say", "probe", True, True, 3000, [True, False, False]]


def test_say_passes_the_events_of_the_current_id_only():
    out = _run(_SAY + "S.say('가', 1.25, on('a')); var a = last(); B({id: a.id, ev: 'start'}); S.say('나', 1, on('b')); var b = last(); B({id: a.id, ev: 'end'}); B({id: a.id, ev: 'error', why: 'x'});"
               "B({id: b.id, ev: 'start'}); B({id: b.id, ev: 'end'}); B({id: b.id, ev: 'end'}); S.stop(); var n = W.posted.length; S.say('다', 1, on('c')); var c = last(); B({id: c.id, ev: 'error', why: 'lang'});"
               "S.say('라', 1, on('d')); var d = last(); S.stop(); var e = last(); B({id: d.id, ev: 'end'}); B(null); B({}); B({id: 'constructor', ev: 'ready'});"
               "console.log(JSON.stringify([[a.act, a.text, a.rate], log, n, e, a.id !== b.id]));")
    assert out == [["say", "가", 1.25], ["a start", "b start", "b end", "c error lang"], 2, {"act": "stop", "name": "say", "wd": 1}, True]


def test_being_covered_is_told_to_the_page_as_an_event():
    out = _run(_SAY + "var n = []; W.win.dispatchEvent = function(e){ n.push(e.type); }; B({id: '', ev: 'away'}); console.log(JSON.stringify(n));")
    assert out == ["wdaway"]


def test_say_without_a_bridge_is_an_error_not_a_silence():
    assert _run("var W = boot({native: {v: 1, say: true}, noRN: true}), l = []; W.win.wdSay.say('가', 1, {error: function(w){ l.push(w); }}); W.win.wdSay.can(function(v){ l.push(v); });"
                "console.log(JSON.stringify(l));") == ["bridge", False]
