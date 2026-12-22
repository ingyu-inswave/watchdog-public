"""web/appqr.js(이슈 #20594 판 2 Task 4) — 설정 「폰 앱」 카드의 「폰 잇기」. 가짜 브라우저(가짜 시계·가짜 fetch)로 node 에서 돌린다.

펼칠 때 `POST /api/app/qr` 를 부르고, 남은 초를 세다가 `ttl` 이 다하면 새로 받는다. 다섯 번 바꾸면 멈춘다. 접거나 화면이 안 보이면 멈춘다.
코드가 산 동안 10초마다 이 화면을 다시 읽어 폰이 늘었으면 「<폰 이름> 를 이었다」로 바꾼다."""
import json
import os
import shutil
import subprocess

import pytest

import ui

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_HEAD = r"""
function El(name){ this.name = name; this.hidden = false; this.attrs = {}; this.textContent = ''; this.innerHTML = ''; this.listeners = {}; }
El.prototype.setAttribute = function(k, v){ this.attrs[k] = String(v); };
El.prototype.getAttribute = function(k){ return this.attrs[k] === undefined ? null : this.attrs[k]; };
El.prototype.addEventListener = function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); };
El.prototype.click = function(){ (this.listeners.click || []).forEach(function(f){ f({}); }); };
El.prototype.focus = function(){ W.doc.activeElement = this; };
El.prototype.contains = function(o){ return o === this || (this.kids || []).indexOf(o) >= 0; };

var W;
function boot(opts){
  opts = opts || {};
  W = {now: 1000000, timers: [], seq: 0, calls: [], qr: (opts.qr || []).slice(), page: (opts.page || []).slice(), listeners: {}};
  var names = ['open', 'panel', 'qr', 'clock', 'url', 'code', 'print', 'msg', 'fix', 'again', 'close'];
  var e = {};
  names.forEach(function(n){ e[n] = new El(n); });
  e.panel.hidden = true; e.msg.hidden = true; e.fix.hidden = true; e.again.hidden = true;
  e.panel.kids = [e.close, e.again, e.qr];
  var root = new El('root');
  root.attrs['data-token'] = 'tk-1';
  ['loopback', 'http', 'long', 'cert'].forEach(function(k){ root.attrs['data-why-' + k] = 'WHY-' + k + '. 할 일.'; });
  var sel = {'[data-app-open]': e.open, '[data-app-panel]': e.panel, '[data-app-qr]': e.qr, '[data-app-clock]': e.clock, '[data-app-url]': e.url,
    '[data-app-code]': e.code, '[data-app-print]': e.print, '[data-app-msg]': e.msg, '[data-app-fix]': e.fix, '[data-app-again]': e.again, '[data-app-close]': e.close};
  root.querySelector = function(s){ return sel[s] || null; };
  var done = new El('done'); done.hidden = true;
  var doneText = new El('doneText');
  var phones = new El('phones'); phones.ids = (opts.phones || []).slice(); phones.innerHTML = 'OLD-PHONES';
  phones.querySelectorAll = function(s){ return s === '[data-app-phone]' ? this.ids.map(function(i){ return {getAttribute: function(){ return i; }}; }) : []; };
  var push = new El('push'); push.innerHTML = 'OLD-PUSH';
  var doc = {hidden: !!opts.hidden, activeElement: null, listeners: {},
    querySelector: function(s){
      if (s === '[data-app-join]') return opts.noRoot ? null : root;
      return {'[data-app-done]': done, '[data-app-done-text]': doneText, '[data-app-phones]': phones, '[data-app-push]': push}[s] || null; },
    querySelectorAll: function(s){ return s === '[data-app-phone]' ? phones.querySelectorAll(s) : []; },
    addEventListener: function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); }};
  var win = {DOMParser: function(){ this.parseFromString = function(h){ return parseDoc(h); }; }};
  if (opts.base) win.WD_BASE = opts.base;
  W.doc = doc; W.e = e; W.root = root; W.done = done; W.doneText = doneText; W.phones = phones; W.push = push; W.win = win;
  var fakeDate = {now: function(){ return W.now; }};
  var loc = {href: 'https://c.example/settings?q=x'};
  W.fetch = function(url, o){
    W.calls.push({url: url, o: o});
    var isQr = /\/api\/app\/qr$/.test(url), r = (isQr ? W.qr : W.page).shift();
    if (r === undefined) r = isQr ? {status: 200, body: qrBody(W.calls.filter(function(c){ return /qr$/.test(c.url); }).length)} : {status: 200, text: pageOf(phones.ids, 'OLD')};
    if (r === 'net') return Promise.reject(new TypeError('Failed to fetch'));
    var st = r.status === undefined ? 200 : r.status;
    return Promise.resolve({ok: st >= 200 && st < 300, status: st,
      json: function(){ return r.badjson ? Promise.reject(new Error('x')) : Promise.resolve(r.body); },
      text: function(){ return Promise.resolve(r.text || ''); }});
  };
  W.setTimeout = function(fn, ms){ var t = {id: ++W.seq, at: W.now + ms, fn: fn}; W.timers.push(t); return t.id; };
  W.clearTimeout = function(id){ W.timers = W.timers.filter(function(t){ return t.id !== id; }); };
  var fn = new Function('window', 'document', 'fetch', 'setTimeout', 'clearTimeout', 'Date', 'location', SRC);
  fn(win, doc, W.fetch, W.setTimeout, W.clearTimeout, fakeDate, loc);
  return W;
}
function qrBody(n){ return {code: 'ABCD234' + n, ttl: 60, url: 'https://192.0.2.5:8097', print: 'A3F2 91C0', svg: '<svg data-n="' + n + '"></svg>'}; }
function pageOf(ids, name){ return JSON.stringify({phones: ids.map(function(i){ return {id: i, name: name + i}; }), push: 'NEW-PUSH'}); }
function parseDoc(h){
  var d = JSON.parse(h);
  var p = new El('p2'); p.innerHTML = 'NEW-PHONES';
  p.querySelectorAll = function(){ return d.phones.map(function(x){ return {getAttribute: function(){ return x.id; }}; }); };
  p.querySelector = function(s){
    var m = /data-app-phone="(\d+)"/.exec(s), row = m && d.phones.filter(function(x){ return x.id === m[1]; })[0];
    return row ? {querySelector: function(){ return {textContent: row.name}; }} : null; };
  var pu = new El('pu'); pu.innerHTML = d.push;
  return {querySelector: function(s){ return s === '[data-app-phones]' ? p : s === '[data-app-push]' ? pu : null; }};
}
function flush(){ return new Promise(function(r){ setImmediate(r); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }); }
/* 가짜 시계를 `ms` 만큼 나아가게 한다 — 때가 된 타이머를 때 순서대로 돌리고 그 사이마다 약속을 비운다 */
async function advance(ms){
  var end = W.now + ms;
  await flush();
  for (;;) {
    var due = W.timers.filter(function(t){ return t.at <= end; }).sort(function(a, b){ return a.at - b.at || a.id - b.id; })[0];
    if (!due) break;
    W.timers = W.timers.filter(function(t){ return t !== due; });
    W.now = Math.max(W.now, due.at);
    due.fn();
    await flush();
  }
  W.now = end;
  await flush();
}
function qrCalls(){ return W.calls.filter(function(c){ return /\/api\/app\/qr$/.test(c.url); }); }
function pageCalls(){ return W.calls.filter(function(c){ return !/\/api\/app\/qr$/.test(c.url); }); }
function out(o){ console.log(JSON.stringify(o)); }
"""


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — appqr.js 동작 검사를 건너뛴다")
    js = "var SRC = " + json.dumps(ui.APPQR_JS) + ";\n" + _HEAD + "(async function(){\n" + body + "\n})().catch(function(e){ console.error(e); process.exit(1); });"
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_script_parses():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    p = subprocess.run([node, "--check", "web/appqr.js"], capture_output=True, text=True, cwd=HERE)
    assert p.returncode == 0, p.stderr


def test_no_card_means_nothing_happens():
    assert _run("var W = boot({noRoot: true}); out({calls: W.calls.length, timers: W.timers.length});") == {"calls": 0, "timers": 0}


def test_nothing_is_called_until_opened():
    out_ = _run("var W = boot({}); await advance(300000); out({calls: W.calls.length, hidden: W.e.panel.hidden, expanded: W.e.open.getAttribute('aria-expanded')});")
    assert out_ == {"calls": 0, "hidden": True, "expanded": None}


def test_open_calls_the_qr_door_with_the_page_token_and_fills_the_panel():
    o = _run("var W = boot({base: '/c/kim'}); W.e.open.click(); await flush();"
             "out({calls: qrCalls(), hidden: W.e.panel.hidden, expanded: W.e.open.getAttribute('aria-expanded'), svg: W.e.qr.innerHTML, url: W.e.url.textContent,"
             "code: W.e.code.textContent, print: W.e.print.textContent, clock: W.e.clock.textContent, msg: W.e.msg.hidden});")
    (call,) = o["calls"]
    assert call["url"] == "/c/kim/api/app/qr" and call["o"]["method"] == "POST" and call["o"]["headers"] == {"X-Watchdog-Token": "tk-1"}
    assert set(call["o"]) == {"method", "headers"}                            # referrer·credentials 를 건드리지 않는다(중계가 같은 출처 Referer 를 잰다)
    assert o["hidden"] is False and o["expanded"] == "true"
    assert o["svg"] == '<svg data-n="1"></svg>' and o["url"] == "https://192.0.2.5:8097"
    assert o["code"] == "ABCD 2341" and o["print"] == "A3F2 91C0"             # 코드는 넷씩 띄워 적는다
    assert o["clock"] == "60초 뒤 새 그림으로 바뀐다" and o["msg"] is True


def test_the_clock_counts_down_and_a_new_picture_comes_when_ttl_is_over():
    o = _run("var W = boot({}); W.e.open.click(); await advance(1);"
             "await advance(9000); var a = W.e.clock.textContent, n1 = qrCalls().length;"
             "await advance(50000); var b = W.e.clock.textContent, n2 = qrCalls().length, svg1 = W.e.qr.innerHTML;"
             "await advance(1000); out({a: a, n1: n1, b: b, n2: n2, n3: qrCalls().length, svg1: svg1, svg2: W.e.qr.innerHTML, clock: W.e.clock.textContent});")
    assert o["a"] == "51초 뒤 새 그림으로 바뀐다" and o["n1"] == 1
    assert o["b"] == "1초 뒤 새 그림으로 바뀐다" and o["n2"] == 1 and o["svg1"] == '<svg data-n="1"></svg>'
    assert o["n3"] == 2 and o["svg2"] == '<svg data-n="2"></svg>' and o["clock"] == "60초 뒤 새 그림으로 바뀐다"


def test_it_stops_after_five_swaps_and_offers_a_new_picture():
    """다섯 번 바꾸고(첫 그림 뒤 다섯 번 더 받는다) 그 다섯째 그림이 다하면 멈춘다 — 그림·코드를 비우고 「새 그림 띄우기」를 준다. 멈춘 채로는 더 안 부른다."""
    o = _run("var W = boot({}); W.e.open.click(); await advance(1); await advance(60 * 5 * 1000 + 1000);"
             "var mid = {n: qrCalls().length, again: W.e.again.hidden};"
             "await advance(60000);"
             "var n = qrCalls().length; await advance(30 * 60000);"
             "out({mid: mid, n: n, later: qrCalls().length, again: W.e.again.hidden, msg: W.e.msg.textContent, svg: W.e.qr.innerHTML, code: W.e.code.textContent,"
             "url: W.e.url.textContent, print: W.e.print.textContent, clock: W.e.clock.textContent, timers: W.timers.length});")
    assert o["mid"] == {"n": 6, "again": True}                              # 여섯째 그림(다섯 번째로 바꾼 것)이 떠 있다
    assert o["n"] == 6 and o["later"] == 6 and o["again"] is False
    assert "다섯 번" in o["msg"]
    assert o["svg"] == "" and o["code"] == "" and o["url"] == "" and o["print"] == "" and o["clock"] == ""
    assert o["timers"] == 0


def test_new_picture_button_starts_over():
    o = _run("var W = boot({}); W.e.open.click(); await advance(1); await advance(60 * 6 * 1000 + 1000);"
             "var stopped = W.e.again.hidden; W.e.again.click(); await flush();"
             "out({stopped: stopped, n: qrCalls().length, again: W.e.again.hidden, msg: W.e.msg.hidden, svg: W.e.qr.innerHTML});"
             "await advance(60 * 5 * 1000 + 1000);")
    assert o == {"stopped": False, "n": 7, "again": True, "msg": True, "svg": '<svg data-n="7"></svg>'}


def test_closing_stops_everything_and_clears_the_panel():
    o = _run("var W = boot({}); W.e.open.click(); await advance(1);"
             "W.e.close.click(); var a = {hidden: W.e.panel.hidden, expanded: W.e.open.getAttribute('aria-expanded'), svg: W.e.qr.innerHTML, code: W.e.code.textContent,"
             "timers: W.timers.length, focus: W.doc.activeElement === W.e.open};"
             "await advance(10 * 60000); out({a: a, calls: W.calls.length});")
    assert o["a"] == {"hidden": True, "expanded": "false", "svg": "", "code": "", "timers": 0, "focus": True}
    assert o["calls"] == 1


def test_an_answer_that_arrives_after_closing_is_dropped():
    o = _run("var W = boot({}); W.e.open.click(); W.e.close.click(); await flush();"
             "out({svg: W.e.qr.innerHTML, code: W.e.code.textContent, timers: W.timers.length, hidden: W.e.panel.hidden});")
    assert o == {"svg": "", "code": "", "timers": 0, "hidden": True}


def test_toggle_button_closes_when_open():
    o = _run("var W = boot({}); W.e.open.click(); await advance(1); W.e.open.click(); out({hidden: W.e.panel.hidden, expanded: W.e.open.getAttribute('aria-expanded')});")
    assert o == {"hidden": True, "expanded": "false"}


def test_hidden_screen_stops_the_clock_and_coming_back_counts_as_one_swap():
    """카드를 열어 둔 채 자리를 비운다 — 화면이 안 보이면 시계도 다시 받기도 멈춘다. 돌아왔을 때 그림이 죽었으면 그것이 바뀐 한 번이다."""
    o = _run("var W = boot({}); W.e.open.click(); await advance(1);"
             "W.doc.hidden = true; W.doc.listeners.visibilitychange.forEach(function(f){ f(); });"
             "var t = W.timers.length; await advance(60 * 60000);"
             "var gone = {n: qrCalls().length, timers: t, pages: pageCalls().length};"
             "W.doc.hidden = false; W.doc.listeners.visibilitychange.forEach(function(f){ f(); }); await flush();"
             "out({gone: gone, n: qrCalls().length, svg: W.e.qr.innerHTML});")
    assert o["gone"] == {"n": 1, "timers": 0, "pages": 0}
    assert o["n"] == 2 and o["svg"] == '<svg data-n="2"></svg>'


def test_coming_back_before_the_code_dies_just_resumes():
    o = _run("var W = boot({}); W.e.open.click(); await advance(1);"
             "W.doc.hidden = true; W.doc.listeners.visibilitychange.forEach(function(f){ f(); }); await advance(1000);"
             "W.doc.hidden = false; W.doc.listeners.visibilitychange.forEach(function(f){ f(); }); await flush();"
             "out({n: qrCalls().length, clock: W.e.clock.textContent});")
    assert o["n"] == 1 and o["clock"] == "59초 뒤 새 그림으로 바뀐다"


def test_an_answer_that_arrives_while_hidden_waits_for_the_screen():
    o = _run("var W = boot({qr: []}); W.doc.hidden = true; W.e.open.click(); await advance(120000);"
             "var a = {svg: W.e.qr.innerHTML, n: qrCalls().length, timers: W.timers.length};"
             "W.doc.hidden = false; W.doc.listeners.visibilitychange.forEach(function(f){ f(); }); await advance(1);"
             "out({a: a, n: qrCalls().length});")
    assert o["a"] == {"svg": '<svg data-n="1"></svg>', "n": 1, "timers": 0}
    assert o["n"] == 2                                                          # 돌아와 보니 죽어 있어 한 번 바꿨다


def test_403_says_reload_the_screen():
    o = _run("var W = boot({qr: [{status: 403, body: {}}]}); W.e.open.click(); await flush();"
             "out({msg: W.e.msg.textContent, msg_hidden: W.e.msg.hidden, again: W.e.again.hidden, fix: W.e.fix.hidden, svg: W.e.qr.innerHTML, timers: W.timers.length});")
    assert o == {"msg": "화면을 새로 고친다", "msg_hidden": False, "again": True, "fix": True, "svg": "", "timers": 0}


def test_network_failure_says_the_console_is_unreachable_and_allows_retry():
    o = _run("var W = boot({qr: ['net']}); W.e.open.click(); await flush();"
             "out({msg: W.e.msg.textContent, again: W.e.again.hidden, fix: W.e.fix.hidden, timers: W.timers.length});")
    assert o == {"msg": "관제소에 안 닿는다", "again": False, "fix": True, "timers": 0}


@pytest.mark.parametrize("why", ["loopback", "http", "long", "cert"])
def test_409_shows_the_reason_and_the_fix_link(why):
    o = _run("var W = boot({qr: [{status: 409, body: {error: '%s', message: 'SERVER'}}]}); W.e.open.click(); await flush();"
             "out({msg: W.e.msg.textContent, fix: W.e.fix.hidden, again: W.e.again.hidden, svg: W.e.qr.innerHTML, timers: W.timers.length});" % why)
    assert o == {"msg": f"WHY-{why}. 할 일.", "fix": False, "again": True, "svg": "", "timers": 0}


def test_409_with_an_unknown_word_falls_back_to_the_server_message():
    o = _run("var W = boot({qr: [{status: 409, body: {error: 'zz', message: 'SERVER'}}]}); W.e.open.click(); await flush(); out({msg: W.e.msg.textContent});")
    assert o == {"msg": "SERVER"}


def test_a_broken_answer_is_not_painted():
    o = _run("var W = boot({qr: [{status: 200, body: {code: 'X'}}]}); W.e.open.click(); await flush(); out({svg: W.e.qr.innerHTML, msg: W.e.msg.hidden, timers: W.timers.length});")
    assert o == {"svg": "", "msg": False, "timers": 0}


def test_500_says_the_console_did_not_answer():
    o = _run("var W = boot({qr: [{status: 500, body: {}}]}); W.e.open.click(); await flush(); out({msg: W.e.msg.textContent, again: W.e.again.hidden});")
    assert "답하지 못했다" in o["msg"] and o["again"] is False


def test_the_page_is_reread_every_ten_seconds_while_the_code_lives():
    o = _run("var W = boot({phones: ['1']}); W.e.open.click(); await advance(1);"
             "await advance(9000); var a = pageCalls().length; await advance(1000); var b = pageCalls().length; await advance(10000); var c = pageCalls().length;"
             "out({a: a, b: b, c: c, url: pageCalls()[0].url, creds: pageCalls()[0].o.credentials, same: W.e.panel.hidden, done: W.done.hidden});")
    assert o == {"a": 0, "b": 1, "c": 2, "url": "https://c.example/settings?q=x", "creds": "same-origin", "same": False, "done": True}


def test_a_new_phone_turns_the_panel_into_the_linked_line():
    o = _run("var W = boot({phones: ['1'], page: [{text: pageOf(['1'], 'Pixel ')}, {text: pageOf(['1', '2'], 'Galaxy S25 #')}]}); W.e.open.click(); await advance(1);"
             "await advance(10000); var before = {done: W.done.hidden, panel: W.e.panel.hidden};"
             "await advance(10000);"
             "var n = W.calls.length; await advance(5 * 60000);"
             "out({before: before, done: W.done.hidden, text: W.doneText.textContent, panel: W.e.panel.hidden, svg: W.e.qr.innerHTML, code: W.e.code.textContent,"
             "phones: W.phones.innerHTML, push: W.push.innerHTML, expanded: W.e.open.getAttribute('aria-expanded'), timers: W.timers.length, more: W.calls.length - n});")
    assert o["before"] == {"done": True, "panel": False}
    assert o["done"] is False and o["text"] == "Galaxy S25 #2 를 이었다. 이제 폰에서 쓴다"
    assert o["panel"] is True and o["svg"] == "" and o["code"] == "" and o["expanded"] == "false"
    assert o["phones"] == "NEW-PHONES" and o["push"] == "NEW-PUSH"             # 폰 목록과 「폰 알림」 줄도 새 것이 된다
    assert o["timers"] == 0 and o["more"] == 0                                 # 이은 뒤에는 더 안 부르고 안 읽는다


def test_the_phone_name_is_put_in_as_text_not_markup():
    o = _run("var W = boot({phones: [], page: [{text: pageOf(['9'], '<img src=x onerror=1>')}]}); W.e.open.click(); await advance(1); await advance(10000);"
             "out({text: W.doneText.textContent, html: W.doneText.innerHTML});")
    assert o["text"].startswith("<img src=x onerror=1>9 를 이었다") and o["html"] == ""


def test_reopening_hides_the_line_of_the_phone_linked_before():
    """A 를 잇고 B 를 잇으려고 다시 열면 새 그림 위에 「A 를 이었다」가 남아 있으면 안 된다."""
    o = _run("var W = boot({phones: ['1'], page: [{status: 200, text: pageOf(['1', '2'], 'Galaxy ')}]}); W.e.open.click(); await advance(0);"
             "await advance(10000); var linked = W.done.hidden; W.e.open.click(); await advance(0);"
             "out({linked: linked, reopened: W.done.hidden, panel: W.e.panel.hidden});")
    assert o == {"linked": False, "reopened": True, "panel": False}


def test_a_failed_reread_does_not_stop_the_polling():
    o = _run("var W = boot({phones: ['1'], page: ['net', {status: 500, text: ''}, {text: pageOf(['1', '2'], 'P')}]}); W.e.open.click(); await advance(1);"
             "await advance(30000); out({pages: pageCalls().length, done: W.done.hidden});")
    assert o == {"pages": 3, "done": False}


def test_no_rereading_when_the_code_is_dead():
    """다섯 번을 다 바꾼 뒤 멈추면 읽기도 멈춘다."""
    o = _run("var W = boot({phones: ['1']}); W.e.open.click(); await advance(1); await advance(60 * 7 * 1000);"
             "var n = pageCalls().length; await advance(10 * 60000); out({n: n, after: pageCalls().length});")
    assert o["after"] == o["n"]


def test_rereading_is_not_done_while_the_screen_is_hidden():
    o = _run("var W = boot({phones: ['1']}); W.e.open.click(); await advance(1); await advance(9000);"
             "W.doc.hidden = true; W.doc.listeners.visibilitychange.forEach(function(f){ f(); }); await advance(60000);"
             "out({pages: pageCalls().length});")
    assert o == {"pages": 0}


def test_secrets_never_leave_the_panel():
    """그림·코드·주소는 칸 안에만 있고, 접으면 비운다 — 다른 요소에 옮겨 적지 않는다."""
    o = _run("var W = boot({}); W.e.open.click(); await advance(1);"
             "var holders = ['msg', 'clock', 'fix', 'open', 'again'].map(function(k){ return W.e[k].textContent + W.e[k].innerHTML; }).join('|');"
             "out({holders: holders, done: W.doneText.textContent});")
    assert "ABCD" not in o["holders"] and "192.0.2.5" not in o["holders"] and "A3F2" not in o["holders"] and o["done"] == ""
