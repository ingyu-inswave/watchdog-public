"""web/codelate.js(이슈 #20668) — 안 푼 판으로 먼저 그린 파일 화면을 뒤에 채운다. 푸는 중(`data-again`)이면 다시 묻고, 다 풀리면 아웃라인
자리에 조각의 글을 넣고 잠근 미리보기 단추를 푼다. 풀기가 졌으면 까닭을 적고 잠근 채 둔다. 1분이 지나면 멈추고 그렇다고 적는다.

node 위에 최소 가짜 DOM·fetch·타이머를 두고 싣는다(`test_frag_refetch_js.py` 와 같은 방식). node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui

_HARNESS = r"""
var realImmediate = setImmediate, timers = [], fetched = [], replies = [];
function el(attrs, more){
  return Object.assign({getAttribute: function(k){ return attrs[k]; }, removeAttribute: function(k){ delete attrs[k]; },
    has: function(k){ return k in attrs; }}, more);
}
var outline = el({'data-late': 'outline'}, {innerHTML: '준비 중'});
var btn = el({'data-late-btn': '화면 미리보기'}, {textContent: '화면 미리보기 — 준비 중', disabled: true, title: ''});
var document = {
  currentScript: {getAttribute: function(){ return '/code/edge/abc/blob/a.java?frag=late'; }},
  querySelectorAll: function(s){ return [outline, btn].filter(function(e){ return e.has(s.slice(1, -1)); }); },
  createElement: function(){
    var t = {content: {}};
    Object.defineProperty(t, 'innerHTML', {set: function(h){
      var parts = JSON.parse(h);        // 가짜 조각 — {again, why, html}
      t.content.firstElementChild = {
        classList: {contains: function(c){ return c === 'late-frag'; }}, innerHTML: parts.html || '',
        hasAttribute: function(){ return !!parts.again; }, getAttribute: function(){ return parts.why || null; }};
    }});
    return t;
  }};
var window = {fetch: true};
setTimeout = function(f, ms){ timers.push({f: f, ms: ms}); };
fetch = function(u){ fetched.push(u); var r = replies.shift() || {again: 1};
  return r === 'down' ? Promise.reject(new Error('끊김')) :
    Promise.resolve({ok: r !== 500, status: 200, text: function(){ return Promise.resolve(JSON.stringify(r)); }}); };
function flush(){ return new Promise(function(r){ realImmediate(function(){ realImmediate(r); }); }); }
async function one(){ var t = timers.shift(); t.f(); await flush(); }
var state = function(){ return [outline.innerHTML, btn.textContent, btn.disabled, btn.title]; };
"""


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — codelate.js 검사를 건너뛴다")
    js = _HARNESS + str(ui.CODELATE_JS) + "\n(async function(){\n" + body + "\n})();"
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_asks_again_until_ready_then_fills_and_unlocks():
    urls, state, timers = _run("""
      replies = [{again: 1}, 500, 'down', {html: '<i>심볼</i>'}];
      for (var i = 0; i < 4; i++) await one();
      console.log(JSON.stringify([fetched, state(), timers.length]));""")
    assert urls == ["/code/edge/abc/blob/a.java?frag=late"] * 4
    assert state == ["<i>심볼</i>", "화면 미리보기", False, ""]
    assert timers == 0, "채운 뒤에는 묻지 않는다"


def test_file_without_symbols_does_not_keep_the_waiting_line():
    assert _run("replies = [{}]; await one(); console.log(JSON.stringify(state()));")[0] == ""


def test_failure_keeps_the_button_locked_and_says_why():
    out = _run("""replies = [{why: '디스크가 찼다', html: '못 만들었다'}]; await one();
      console.log(JSON.stringify([state(), timers.length]));""")
    assert out == [["못 만들었다", "화면 미리보기 — 스냅샷을 못 만들었다", True, "디스크가 찼다"], 0]


def test_stops_after_a_minute_and_says_so():
    n, state = _run("""var n = 0; while (timers.length && n < 500) { n++; await one(); }
      console.log(JSON.stringify([n, state()]));""")
    assert n == 60 and "오래 걸린다" in state[0] and "오래 걸린다" in state[1] and state[2]
