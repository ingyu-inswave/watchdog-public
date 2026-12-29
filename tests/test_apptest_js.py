"""web/apptest.js(이슈 #20775) — 설정 「폰 앱」 카드의 「시험 알림」. 가짜 브라우저(가짜 시계·가짜 fetch)로 node 에서 돌린다.

누르면 `POST /api/app/test` 를 부르고, 받았으면 1초마다 스무 번까지 `test/got` 를 물어 폰이 받았는지 본다. 단추는 그동안 눌리지 않는다."""
import json
import os
import shutil
import subprocess

import pytest

import ui

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_HEAD = r"""
var W;
function boot(opts){
  opts = opts || {};
  W = {now: 0, timers: [], seq: 0, calls: [], answers: (opts.answers || []).slice(), got: (opts.got || []).slice(), listeners: {}};
  var out = {textContent: ''};
  var row = {getAttribute: function(k){ return k === 'data-app-phone' ? '7' : null; }, querySelector: function(s){ return s === '[data-app-test-out]' ? out : null; }};
  var btn = {disabled: false, closest: function(s){ return s === '[data-app-test]' ? this : s === '[data-app-phone]' ? row : null; }};
  var icon = {closest: function(s){ return btn.closest(s); }};
  var root = {getAttribute: function(k){ return k === 'data-token' ? 'tk-1' : null; },
    addEventListener: function(t, f){ (W.listeners[t] = W.listeners[t] || []).push(f); }};
  var doc = {querySelector: function(s){ return s === '[data-app-tests]' && !opts.noRoot ? root : null; }};
  var win = {};
  if (opts.base) win.WD_BASE = opts.base;
  var fetchFn = function(url, o){
    W.calls.push({url: url, o: o});
    var r = (/\/got$/.test(url) ? W.got : W.answers).shift();
    if (r === undefined) r = {body: {got: ''}};
    if (r === 'net') return Promise.reject(new TypeError('Failed to fetch'));
    var st = r.status === undefined ? 200 : r.status;
    return Promise.resolve({ok: st >= 200 && st < 300, status: st, json: function(){ return Promise.resolve(r.body); }});
  };
  var setT = function(fn, ms){ var t = {id: ++W.seq, at: W.now + ms, fn: fn}; W.timers.push(t); return t.id; };
  new Function('window', 'document', 'fetch', 'setTimeout', SRC)(win, doc, fetchFn, setT);
  W.btn = btn; W.icon = icon; W.out = out;
  W.press = function(target){ (W.listeners.click || []).forEach(function(f){ f({target: target || btn}); }); };
  return W;
}
function flush(){ return new Promise(function(r){ setImmediate(r); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }); }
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
function gotCalls(){ return W.calls.filter(function(c){ return /\/got$/.test(c.url); }).length; }
function out(o){ console.log(JSON.stringify(o)); }
function ok(way, got){ return {body: {ok: true, way: way, why: '', got: got || ''}}; }
"""


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — apptest.js 동작 검사를 건너뛴다")
    js = "var SRC = " + json.dumps(ui.APPTEST_JS) + ";\n" + _HEAD + "(async function(){\n" + body + "\n})().catch(function(e){ console.error(e); process.exit(1); });"
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_script_parses():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    p = subprocess.run([node, "--check", "web/apptest.js"], capture_output=True, text=True, cwd=HERE)
    assert p.returncode == 0, p.stderr


def test_no_card_means_nothing_happens():
    assert _run("var W = boot({noRoot: true}); W.press(); await advance(5000); out({calls: W.calls.length});") == {"calls": 0}


def test_press_calls_the_door_with_token_and_id_and_disables_the_button():
    o = _run("var W = boot({base: '/c/kim', answers: [ok('wp', 'a')]}); W.press(W.icon); var dis = W.btn.disabled; await flush();"
             "out({dis: dis, url: W.calls[0].url, o: W.calls[0].o, msg: W.out.textContent, after: W.btn.disabled});")
    assert o["dis"] is True and o["url"] == "/c/kim/api/app/test" and o["o"]["method"] == "POST"
    assert o["o"]["headers"] == {"Content-Type": "application/json", "X-Watchdog-Token": "tk-1"} and json.loads(o["o"]["body"]) == {"id": 7}
    assert o["msg"] == "구글이 받았다. 폰을 기다린다" and o["after"] is True


@pytest.mark.parametrize("way,msg", [("server", "팀 서버가 받았다. 폰을 기다린다"), ("own", "구글이 받았다. 폰을 기다린다")])
def test_the_accepted_line_follows_the_way(way, msg):
    assert _run(f"var W = boot({{answers: [ok('{way}')]}}); W.press(); await flush(); out({{m: W.out.textContent}});") == {"m": msg}


def test_a_new_got_value_means_the_phone_has_it():
    o = _run("var W = boot({answers: [ok('wp', 'a')], got: [{body: {got: 'a'}}, 'net', {body: {got: 'b'}}]}); W.press(); await advance(3000);"
             "var m = W.out.textContent; await advance(30000); out({m: m, dis: W.btn.disabled, n: gotCalls()});")
    assert o == {"m": "폰이 받았다", "dis": False, "n": 3}


def test_a_late_report_of_an_older_note_is_not_this_one():
    o = _run("var a = ok('wp', '2026-12-28T10:00:00'); a.body.since = '2026-12-28T10:09:55';"
             "var W = boot({answers: [a], got: [{body: {got: '2026-12-28T10:05:00'}}, {body: {got: '2026-12-28T10:09:58'}}]}); W.press(); await advance(1000);"
             "var m = W.out.textContent; await advance(1000); out({m: m, m2: W.out.textContent});")
    assert o == {"m": "구글이 받았다. 폰을 기다린다", "m2": "폰이 받았다"}


def test_twenty_quiet_seconds():
    o = _run("var W = boot({answers: [ok('wp', 'a')], got: new Array(40).fill({body: {got: 'a'}})}); W.press(); await advance(19000);"
             "var mid = [gotCalls(), W.btn.disabled]; await advance(10000); out({mid: mid, m: W.out.textContent, dis: W.btn.disabled, n: gotCalls()});")
    assert o == {"mid": [19, True], "m": "20초 안에 폰의 답이 없다. 폰에 떴으면 간 것이다", "dis": False, "n": 20}


def test_a_failure_shows_the_reason_and_does_not_poll():
    o = _run("var W = boot({answers: [{body: {ok: false, way: 'wp', why: '까닭 글', got: ''}}]}); W.press(); await advance(30000);"
             "out({m: W.out.textContent, dis: W.btn.disabled, n: gotCalls()});")
    assert o == {"m": "까닭 글", "dis": False, "n": 0}


@pytest.mark.parametrize("answer", ["'net'", "{status: 404, body: {}}", "{status: 500, body: {}}"])
def test_a_broken_answer_frees_the_button(answer):
    o = _run(f"var W = boot({{answers: [{answer}]}}); W.press(); await advance(1000); out({{m: W.out.textContent, dis: W.btn.disabled}});")
    assert o["m"] == "관제소가 답하지 못했다. 잠시 뒤 다시 한다" and o["dis"] is False


def test_a_second_press_while_busy_is_ignored():
    o = _run("var W = boot({answers: [ok('wp'), ok('wp')]}); W.press(); W.press(); await flush(); out({n: W.calls.length});")
    assert o == {"n": 1}
