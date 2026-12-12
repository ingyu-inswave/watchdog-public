"""Esc 닫기(#953) — 달력 빠른 만들기 창, google 플러그인 몫(판 G #1022).

`tests/test_esc_close_js.py` 의 달력 절을 옮겼다. node 로 스크립트를 돌리는 도구(`_node`)는 핵심 파일
것을 쓴다."""
import json

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import calendar_page  # noqa: E402
import test_esc_close_js as core  # noqa: E402


# ── 달력 빠른 만들기 창의 Esc(#953) ─────────────────────────────────────────
# calendar_page._ISSUE_JS 가 만지는 것만: .cal, #ci-pop 과 그 안 칸·버튼, 문서 keydown. 창을 여는 것은
# 포인터 클릭뿐이라 여기서는 show() 가 남기는 상태(display:flex, 제목 칸에 포커스)를 직접 만든다.
_CALPOP = r"""
var SRC = __SRC__;
function boot(o){
  o = o || {};
  var W = {keydown: [], blurred: null}, doc = {}, els = {};
  var body = {name: 'body'};
  function mk(id){
    return {id: id, style: {display: 'none'}, value: '', textContent: '', offsetWidth: 240, offsetHeight: 120,
            addEventListener: function(){}, focus: function(){ doc.activeElement = this; },
            blur: function(){ W.blurred = id; doc.activeElement = body; }};
  }
  ['ci-pop', 'ci-when', 'ci-title', 'ci-save', 'ci-cancel'].forEach(function(id){ els[id] = mk(id); });
  var pop = els['ci-pop'];
  pop.contains = function(x){ return x === els['ci-title'] || x === els['ci-save'] || x === els['ci-cancel']; };
  doc.querySelector = function(s){ return s === '.cal' ? {dataset: {}} : null; };
  doc.getElementById = function(id){ return els[id] || null; };
  doc.addEventListener = function(t, f){ if (t === 'keydown') W.keydown.push(f); };
  doc.activeElement = body;
  /* 닫은 뒤 포커스(#20316) — o.kb0 가 있으면 _kb0.giveBack 대역을 단다. 대역은 받은 층을 적고, o.kb0 === 'move' 면
     포커스를 창 밖 자리(cell)로 옮긴 척한다. 없으면 _kb0 가 없는 화면이다 */
  var win = {};
  if (o.kb0) win._kb0 = {giveBack: function(layer){
    W.layer = layer === pop ? 'ci-pop' : String(layer);
    if (o.kb0 === 'move'){ doc.activeElement = {id: 'cell'}; return true; }
    return false;
  }};
  new Function('document', 'window', 'innerWidth', 'innerHeight', SRC)(doc, win, 1280, 900);
  if (o.shown){ pop.style.display = 'flex'; els[o.focus || 'ci-title'].focus(); }
  W.esc = function(over){
    var e = {key: 'Escape', defaultPrevented: false, calls: 0,
             preventDefault: function(){ this.defaultPrevented = true; this.calls++; }};
    for (var k in (over || {})) e[k] = over[k];
    W.keydown.forEach(function(f){ f(e); });
    var r = {calls: e.calls, shown: pop.style.display !== 'none', blurred: W.blurred,
             active: doc.activeElement.id || doc.activeElement.name};
    if (W.layer) r.layer = W.layer;
    return r;
  };
  return W;
}
"""


def test_calendar_quick_create_consumes_esc_only_while_it_is_shown():
    got = core._node(_CALPOP.replace("__SRC__", json.dumps(calendar_page._ISSUE_JS)) + r"""
var out = {};
out.shown_title = boot({shown: 1}).esc();
out.shown_button = boot({shown: 1, focus: 'ci-cancel'}).esc();
out.hidden = boot().esc();                                   // 안 떠 있으면 소비하지 않는다 — 뒤의 빠른 액션·서랍 몫
out.consumed = boot({shown: 1}).esc({defaultPrevented: true});  // 팔레트 등 앞선 처리기가 이미 받았다
out.other_key = boot({shown: 1}).esc({key: 'Enter'});
out.give_moved = boot({shown: 1, kb0: 'move'}).esc();          // 연 자리(또는 연 칸)로 돌려줬다 — 풀지 않는다
out.give_none = boot({shown: 1, kb0: 'stay'}).esc();           // 돌려줄 자리가 없다 — 숨은 칸에 남기지 않게 푼다
console.log(JSON.stringify(out));
""")
    assert got["shown_title"] == {"calls": 1, "shown": False, "blurred": "ci-title", "active": "body"}
    assert got["shown_button"] == {"calls": 1, "shown": False, "blurred": "ci-cancel", "active": "body"}
    assert got["hidden"]["calls"] == 0
    assert got["consumed"]["calls"] == 0 and got["consumed"]["shown"] is True
    assert got["other_key"]["calls"] == 0 and got["other_key"]["shown"] is True
    # 닫은 뒤 포커스(#20316) — 창 층을 주고 giveBack 을 부른다. 돌려줬으면 그대로 두고, 못 돌려줬을 때만 푼다
    assert got["give_moved"] == {"calls": 1, "shown": False, "blurred": None, "active": "cell", "layer": "ci-pop"}
    assert got["give_none"] == {"calls": 1, "shown": False, "blurred": "ci-title", "active": "body", "layer": "ci-pop"}
