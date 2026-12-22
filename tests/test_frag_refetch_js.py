"""web/frag.js 의 고정 간격 다시 읽기(`data-refetch-every`, 이슈 #20494 답 초안 세션) — 가려진 탭은 그 번을 건너뛰고, 잇달아 못 받으면
`FIXED_FAILS`(6) 번에 멈추고 「다시 읽기」 단추를 단다(최종 리뷰 I4, 이슈 #20506). 받으면 실패 수를 지운다.

node 위에 최소 가짜 DOM·fetch·타이머를 두고 frag.js 를 싣는다(`test_next_refetch_js.py` 와 같은 방식). node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui

_HARNESS = r"""
var realImmediate = setImmediate;
var timers = [], fetches = 0, replies = [], made = [];
function mk(html){
  var attrs = {};
  if (html.indexOf('R') >= 0) { attrs['data-refetch'] = '/frag/again'; attrs['data-refetch-every'] = '5000'; }
  var el = {html: html, isConnected: false, dataset: {}, kids: [],
    getAttribute: function(k){ return k in attrs ? attrs[k] : null; },
    setAttribute: function(k, v){ attrs[k] = v; }, removeAttribute: function(k){ delete attrs[k]; },
    querySelector: function(){ return null; }, querySelectorAll: function(){ return []; },
    appendChild: function(c){ this.kids.push(c); },
    replaceWith: function(n){ this.isConnected = false; n.isConnected = true; cur = n; }};
  made.push(el);
  return el;
}
var cur = mk('first'); cur.isConnected = true; cur.dataset.frag = '/frag/first';
function textOf(n){ return (n.textContent || '') + (n.kids || []).map(textOf).join(''); }
var document = {hidden: false, activeElement: null, body: {},
  querySelectorAll: function(s){ return s === '[data-frag]' ? [cur] : []; },
  createElement: function(tag){
    if (tag === 'template') { var t = {content: {}}; Object.defineProperty(t, 'innerHTML', {set: function(h){ t.content.firstElementChild = mk(h); }}); return t; }
    return {tag: tag, textContent: '', kids: [], setAttribute: function(){}, appendChild: function(c){ this.kids.push(c); },
      insertAdjacentHTML: function(at, h){ this.textContent += h; }};
  }};
var window = {};
setTimeout = function(f, ms){ timers.push({f: f, ms: ms}); };
fetch = function(){ fetches++; var r = replies.length ? replies.shift() : {ok: true, h: 'R'};
  return Promise.resolve({ok: r.ok, status: r.ok ? 200 : 500, text: function(){ return Promise.resolve(r.h || ''); }}); };
function flush(){ return new Promise(function(r){ realImmediate(function(){ realImmediate(r); }); }); }
async function one(){ var t = timers.shift(); t.f(); await flush(); return t.ms; }
"""


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — frag.js 다시 읽기 검사를 건너뛴다")
    js = _HARNESS + str(ui.FRAG_JS) + "\n(async function(){\nawait flush();\n" + body + "\n})();"
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_hidden_tab_skips_the_round_without_fetching():
    out = _run("""
      var first = fetches;                       // 첫 로드 한 번 — 받은 조각에 고정 간격 표식이 있다
      document.hidden = true;
      var a = await one(), b = await one();      // 가려진 동안 두 번 — 읽지 않고 다시 잰다
      var hidden = fetches;
      document.hidden = false;
      await one();
      console.log(JSON.stringify({first: first, hidden: hidden, shown: fetches, ms: [a, b], left: timers.length}));
    """)
    assert out == {"first": 1, "hidden": 1, "shown": 2, "ms": [5000, 5000], "left": 1}


def test_six_failures_in_a_row_stop_and_offer_reload():
    out = _run("""
      for (var i = 0; i < 10; i++) replies.push({ok: false});
      var rounds = 0;
      while (timers.length && rounds < 20) { await one(); rounds++; }
      console.log(JSON.stringify({fetches: fetches, rounds: rounds, left: timers.length, text: textOf(cur)}));
    """)
    assert out["fetches"] == 1 + 6 and out["rounds"] == 6 and out["left"] == 0
    assert out["text"].startswith('다시 읽지 못해 멈췄다 <a class="btn ghost sm" href="" data-keep-label="next">')
    assert "다시 읽기</a>" in out["text"]


def test_a_success_clears_the_failure_count():
    out = _run("""
      for (var i = 0; i < 5; i++) replies.push({ok: false});
      replies.push({ok: true, h: 'R2'});
      for (var j = 0; j < 5; j++) replies.push({ok: false});
      var rounds = 0;
      while (timers.length && rounds < 11) { await one(); rounds++; }
      console.log(JSON.stringify({fetches: fetches, left: timers.length, stopped: textOf(cur).indexOf('멈췄다') >= 0}));
    """)
    # 다섯 번 실패 → 받음 → 다섯 번 더 실패해도 아직 멈추지 않는다(잇단 실패가 다섯뿐이다)
    assert out == {"fetches": 1 + 11, "left": 1, "stopped": False}


def test_open_row_menu_holds_the_swap_then_reads_again():
    """이슈 #20619 — 맡길 거리는 세션 상태를 모으는 첫 1분 동안 목록을 통째 갈아 끼운다. 그 안 행의 ⋯ 메뉴가 열려 있거나 맡기기 유예가 도는
    동안은 갈지 않고, 놓으면 그때 새로 받아 간다(연 채 둔 동안의 묵은 답을 끼우지 않는다)."""
    out = _run("""
      var el = cur, menu = true, ra = false, pend = false;
      window.esqSwipe = {pending: function(){ return pend; }};
      el.querySelector = function(s){ return s === 'details.rowmenu[open]' ? (menu || null) : s === 'details.ra' ? (ra || null) : null; };
      await one();                                // 고정 간격 차례 — 받았지만 메뉴가 열려 있다
      var a = [cur === el, fetches, timers[0].ms];
      await one(); var b = [cur === el, fetches];
      menu = null; ra = true; pend = true; await one(); var c = [cur === el, fetches];
      pend = false; await one(); var d = [cur === el, fetches];
      console.log(JSON.stringify([a, b, c, d]));
    """)
    assert out == [[True, 2, 500], [True, 2], [True, 2], [False, 3]]
