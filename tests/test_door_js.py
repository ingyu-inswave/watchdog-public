"""직접 주소의 문에 막힌 열린 화면(이슈 #20757) — `web/view.js` 머리의 fetch 감싸개. 열린 화면의 요청이 문의 401
(`X-Watchdog-Door`)을 받으면 등록 화면이 서도록 맨 위 창을 한 번만 새로 읽고, 되풀이해 묻는 쪽은 거기서 멈춘다. node 위에서 진짜
`view.js`·`keep.js`·`fresh.js`·`frag.js` 를 싣는다. node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess
import tempfile

import pytest

import door_page
import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 문 감싸개 검사를 건너뛴다")
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as f:     # `-e` 로는 인자 길이를 넘는다
        f.write(js)
        f.flush()
        p = subprocess.run([node, f.name], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


# `window.wdView` 를 미리 두어 보기 값 저장소는 서지 않게 하고 감싸개만 싣는다
_HEAD = r"""
var VIEW = """ + json.dumps(ui.VIEW_JS) + r""";
function answer(status, door){
  return {status: status, ok: status < 300, headers: {get: function(k){ return door && k === 'X-Watchdog-Door' ? '1' : null; }},
          json: function(){ return Promise.resolve({seq: 0, boot: 'b', kinds: [], iids: [], wait: 1}); },
          text: function(){ return Promise.resolve(''); }};
}
function win(top, reply){
  var w = {wdView: true, reloads: 0, asked: []};
  w.location = {reload: function(){ w.reloads++; }};
  w.top = top || w;
  w.fetch = function(u, o){ w.asked.push(u); return Promise.resolve(reply(u, o)); };
  new Function('window', 'document', VIEW)(w, {documentElement: {}});
  return w;
}
var tick = async function(){ for (var i = 0; i < 6; i++) await new Promise(function(r){ setImmediate(r); }); };
function watch(p){ var s = {state: 'pending'}; p.then(function(r){ s.state = r.status; }, function(){ s.state = 'fail'; }); return s; }
"""


def _wrap(body):
    return _node(_HEAD + "(async function(){ var o = {};\n" + body + "\nconsole.log(JSON.stringify(o)); })();")


def test_door_401_reloads_once_and_the_asker_never_hears_back():
    o = _wrap("""
        var w = win(null, function(){ return answer(401, true); });
        var a = watch(w.fetch('/fresh?since=1')), b = watch(w.fetch('/todos', {cache: 'no-store'}));
        await tick(); o = {reloads: w.reloads, a: a.state, b: b.state};
        watch(w.fetch('/fresh?since=1')); await tick(); o.again = w.reloads;
    """)
    assert o == {"reloads": 1, "a": "pending", "b": "pending", "again": 1}


@pytest.mark.parametrize("status, door", [(401, False), (503, True), (403, True), (200, False)])
def test_other_answers_pass_as_before(status, door):
    o = _wrap("""
        var w = win(null, function(){ return answer(%d, %s); });
        var a = watch(w.fetch('/x')); await tick(); o = {reloads: w.reloads, a: a.state};
    """ % (status, "true" if door else "false"))
    assert o == {"reloads": 0, "a": status}


def test_pressed_button_still_gets_its_answer():
    """POST 는 답을 그대로 돌려준다 — 누른 자리가 「보내는 중」에 멈추지 않고 친 글이 남는다(새로 읽기를 물리친 때에도)."""
    o = _wrap("""
        var w = win(null, function(){ return answer(401, true); });
        var a = watch(w.fetch('/issues/1/say', {method: 'post'})); await tick(); o = {reloads: w.reloads, a: a.state};
    """)
    assert o == {"reloads": 1, "a": 401}


def test_two_frames_reload_the_top_once():
    o = _wrap("""
        var door = function(){ return answer(401, true); };
        var top = win(null, door), a = win(top, door), b = win(top, door);
        watch(a.fetch('/x')); watch(b.fetch('/y')); watch(top.fetch('/z')); await tick();
        o = {top: top.reloads, a: a.reloads, b: b.reloads};
    """)
    assert o == {"top": 1, "a": 0, "b": 0}


def test_foreign_top_reloads_this_window():
    o = _wrap("""
        var foreign = {};
        Object.defineProperty(foreign, '__wdDoorGone', {get: function(){ throw new Error('SecurityError'); }});
        Object.defineProperty(foreign, 'location', {get: function(){ throw new Error('SecurityError'); }});
        var w = win(foreign, function(){ return answer(401, true); });
        watch(w.fetch('/x')); watch(w.fetch('/y')); await tick(); o = {reloads: w.reloads};
    """)
    assert o == {"reloads": 1}


# ── 진짜 되풀이 둘 — `fresh.js` 의 긴 대기와 `frag.js` 의 조각 다시 읽기 ───────────────

_LOOP = _HEAD + r"""
var timers = [], status = 401, door = true;
globalThis.setTimeout = function(f, ms){ timers.push({f: f, ms: ms}); return timers.length; };
globalThis.clearTimeout = function(){};
var noop = function(){};
var w = win(null, function(){ return answer(status, door); });
globalThis.fetch = w.fetch;                 /* 브라우저에서는 `window.fetch` 가 곧 전역 `fetch` 다 */
globalThis.window = w;
w.addEventListener = noop;
w.location.pathname = '/x'; w.location.search = ''; w.location.hash = ''; w.location.href = '/x';
"""


@pytest.mark.parametrize("door, reloads", [(True, 1), (False, 0)])
def test_fresh_long_wait_stops_at_the_door(door, reloads):
    o = _node(_LOOP + "door = %s;\n" % ("true" if door else "false") + r"""
var attrs = {'data-fresh': 'issues', 'data-fresh-seq': '0', 'data-fresh-boot': 'b'};
globalThis.document = {addEventListener: noop, querySelector: function(){ return null; },
  querySelectorAll: function(){ return []; }, documentElement: {}, visibilityState: 'visible', readyState: 'complete',
  hasFocus: function(){ return true; }, body: {getAttribute: function(k){ return attrs[k] || null; }}};
globalThis.localStorage = globalThis.sessionStorage = {getItem: function(){ return null; }, setItem: noop, removeItem: noop};
""" + str(ui.KEEP_JS) + "\n" + str(ui.FRESH_JS) + r"""
(async function(){
  await tick();
  var first = w.asked.length, waits = timers.filter(function(t){ return t.ms === 5000; });
  var queued = waits.length;
  if (queued) { waits[0].f(); await tick(); }
  console.log(JSON.stringify({first: first, queued: queued, after: w.asked.length, reloads: w.reloads}));
})();
""")
    want = {"first": 1, "queued": 0, "after": 1} if door else {"first": 1, "queued": 1, "after": 2}
    assert o == dict(want, reloads=reloads)


@pytest.mark.parametrize("door, reloads", [(True, 1), (False, 0)])
def test_fragment_load_waits_for_the_reload_at_the_door(door, reloads):
    o = _node(_LOOP + "door = %s;\n" % ("true" if door else "false") + r"""
var el = {dataset: {frag: '/frag/x'}, isConnected: true, getAttribute: function(k){ return k === 'data-refetch-every' ? '5000' : null; },
          querySelectorAll: function(){ return []; }, querySelector: function(){ return null; }, contains: function(){ return false; }};
globalThis.document = {querySelectorAll: function(s){ return s === '[data-frag]' ? [el] : []; }, hidden: false,
                       activeElement: null, body: {}, addEventListener: noop};
""" + str(ui.FRAG_JS) + r"""
(async function(){
  await tick();
  console.log(JSON.stringify({asked: w.asked.length, card: el.className === 'alert', reloads: w.reloads}));
})();
""")
    assert o == {"asked": 1, "card": not door, "reloads": reloads}       # 문에 막히면 「불러오지 못했다」 카드도 안 그린다


def test_registration_page_carries_none_of_these_scripts():
    """새로 읽기가 다시 401 을 만나도 돌고 돌지 않는다 — 등록 화면은 감싸개를 싣지 않는다."""
    html = door_page.page("기기", next_path="/issues")
    assert "/assets/" not in html.split("<body", 1)[1] and "__wdDoorGone" not in html
