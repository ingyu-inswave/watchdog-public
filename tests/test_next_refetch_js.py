"""web/next.js 의 다시 받기(`refetch`)가 「모으는 중」 조각(`data-refetch`)을 따라 다시 받는지 — 이슈 #20004 독립 확인.

쓰기 뒤 세션 목록 캐시를 지우면(설계 2.4) 미는 변경이 부른 다시 받기가 「모으는 중」 조각을 받는다. 첫 로드의 백오프는
web/frag.js 몫이라 여기서는 돌지 않았고, 손댈 것이 「모으는 중」에 멈춘 채 열린 결정 행까지 사라졌다.
node 위에 최소 가짜 DOM·fetch·타이머를 두고 next.js 를 실은 뒤 `window.nxRefetch(조각)` 을 부른다(test_decpanel_js.py
와 같은 방식 — 결정 판·저장소 고르기가 같은 길로 부른다). 「지금」 화면의 `wdFresh.refresh` hook 은 그 쪽과 함께 걷었다
(#20145 판 2). node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui

_HARNESS = r"""
var realImmediate = setImmediate;
var noop = function(){};
var timers = [], fetches = 0, replies = [], shown = [];
function mk(html){
  var attrs = {'data-src': '/now/next'};
  if (html.indexOf('data-refetch') >= 0) attrs['data-refetch'] = '/now/next';
  var give = html.indexOf('data-giveup') >= 0 ? {textContent: '', getAttribute: function(){ return '못 읽었다'; },
      insertAdjacentHTML: function(at, h){ this.textContent += h; }} : null;
  return {html: html, isConnected: false, getAttribute: function(k){ return attrs[k] || null; },
    hasAttribute: function(k){ return k in attrs; },
    querySelector: function(s){ return s === '[data-giveup]' ? give : null; },
    replaceWith: function(n){ this.isConnected = false; n.isConnected = true; cur = n; shown.push(n.html); }, give: give};
}
var cur = mk('first'); cur.isConnected = true;
var document = {addEventListener: noop, documentElement: {style: {}},
  querySelectorAll: function(){ return []; },
  querySelector: function(s){ if (s === '.nw-todo[data-src]') return cur; return null; },
  createElement: function(tag){
    if (tag === 'template') { var t = {content: {}}; Object.defineProperty(t, 'innerHTML', {set: function(h){ t.content.firstElementChild = mk(h); }}); return t; }
    return {textContent: ''};
  }};
var window = {addEventListener: noop, scrollY: 0,
  esqSwipe: {T: {}, EASE: '', phone: function(){ return false; }, dur: function(){ return 0; }, buzz: noop, toast: noop,
             pending: function(){ return false; }, defer: noop, bind: noop, hint: noop}};
var sessionStorage = {getItem: function(){ return null; }, setItem: noop, removeItem: noop};
setTimeout = function(f, ms){ timers.push({f: f, ms: ms}); };
fetch = function(){ fetches++; var h = replies.length ? replies.shift() : 'ok';
  return Promise.resolve({ok: true, text: function(){ return Promise.resolve(h); }}); };
function flush(){ return new Promise(function(r){ realImmediate(function(){ realImmediate(r); }); }); }
async function runTimers(){ var ms = []; while (timers.length) { var t = timers.shift(); ms.push(t.ms); t.f(); await flush(); } return ms; }
"""


def _run(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — next.js 다시 받기 검사를 건너뛴다")
    js = _HARNESS + str(ui.NEXT_JS) + "\n(async function(){\n" + body + "\n})();"
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_pending_fragment_is_fetched_again_until_filled():
    """미는 변경의 다시 받기가 「모으는 중」을 받으면 1초 뒤 다시 받아 채워진 조각으로 바꾼다 — 거기서 멈춘다."""
    r = _run("""
      replies = ['<div data-refetch>pending</div>', 'filled'];
      window.nxRefetch(document.querySelector('.nw-todo[data-src]')); await flush();
      var ms = await runTimers();
      console.log(JSON.stringify({ms: ms, fetches: fetches, last: cur.html, shown: shown}));
    """)
    assert r == {"ms": [1000], "fetches": 2, "last": "filled", "shown": ["filled"]}


def test_filled_card_is_not_blanked_by_a_pending_fragment():
    """채워진 카드가 서 있으면 「모으는 중」 조각으로 바꾸지 않는다 — 바꾸면 답하지 않은 결정 행까지 1초쯤 통째로 비었다
    (독립 확인 2회차). 첫 로드처럼 서 있는 것이 이미 「모으는 중」이면 그대로 바꾼다."""
    r = _run("""
      cur = mk('<div data-refetch>first-pending</div>'); cur.isConnected = true;
      replies = ['<div data-refetch>pending</div>', 'filled'];
      window.nxRefetch(document.querySelector('.nw-todo[data-src]')); await flush();
      var ms = await runTimers();
      console.log(JSON.stringify({ms: ms, shown: shown}));
    """)
    assert r == {"ms": [1000], "shown": ["<div data-refetch>pending</div>", "filled"]}


def test_pending_forever_backs_off_then_gives_up_with_a_reread_button():
    """끝내 「모으는 중」이면 1·2·4·8·16초 다섯 번 더 받고 멈춰 「못 읽었다」 글과 「다시 읽기」 단추를 단다(frag.js 와 같은 끝)."""
    r = _run("""
      for (var i = 0; i < 10; i++) replies.push('<div data-refetch data-giveup>pending</div>');
      window.nxRefetch(document.querySelector('.nw-todo[data-src]')); await flush();
      var ms = await runTimers();
      console.log(JSON.stringify({ms: ms, fetches: fetches, give: cur.give.textContent}));
    """)
    assert r["ms"] == [1000, 2000, 4000, 8000, 16000]
    assert r["fetches"] == 6
    assert r["give"].startswith("못 읽었다 <a class=\"btn ghost sm\" href=\"\" data-keep-label=\"next\">") and "다시 읽기" in r["give"]


def test_superseded_retry_does_not_fetch():
    """다시 받기 줄이 기다리는 사이 새 다시 받기가 자리를 바꿨으면, 옛 줄의 타이머는 받지 않고 멈춘다(줄이 겹쳐 쌓이지 않는다)."""
    r = _run("""
      replies = ['<div data-refetch>pending</div>', 'filled'];
      window.nxRefetch(document.querySelector('.nw-todo[data-src]')); await flush();        // 옛 줄: 「모으는 중」, 1초 타이머가 걸림
      window.nxRefetch(document.querySelector('.nw-todo[data-src]')); await flush();        // 새 다시 받기가 자리를 채움
      var before = fetches;
      var ms = await runTimers();                      // 옛 줄 타이머 — 자리가 바뀌어 받지 않는다
      console.log(JSON.stringify({before: before, after: fetches, ms: ms, last: cur.html}));
    """)
    assert r == {"before": 2, "after": 2, "ms": [1000], "last": "filled"}


def test_hook_does_not_pass_the_index_as_the_retry_count():
    """`forEach(refetch)` 는 순번을 둘째 인자로 넘겨 다시 받기 횟수를 앞당긴다 — 여러 조각을 받을 때는 조각마다 감싸서 부른다."""
    src = ui.NEXT_JS.read_text() if hasattr(ui.NEXT_JS, "read_text") else str(ui.NEXT_JS)
    assert "forEach(refetch)" not in src and "map(refetch)" not in src
