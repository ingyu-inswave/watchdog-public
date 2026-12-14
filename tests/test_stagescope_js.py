"""web/stagescope.js(이슈 #20283) — 폰 단계 껍데기의 보는 저장소 이름표·「다른」 칩이 맨 칸 문서의 머리 칩을 베끼는 판정.

DOM 없는 판정(`wdStageScope.pure`)만 node 로 잰다 — 베끼기·누름은 라이브 하네스(`tests/live/stage-scope.mjs`)가 본다. 칸 사이 따라가기는
데스크톱 셸과 한 함수(`wdPane.scopeFollow`, 이슈 #20179 판 6 작업 3)라 tests/test_pane_js.py 가 잰다."""
import json

import ui
from test_sessionchat_js import _node

_HARNESS = r"""
var document = {readyState: 'loading', addEventListener: function(){}};
var window = {};
new Function('window', 'document', SRC)(window, document);
var P = window.wdStageScope.pure;
"""


def _run(js):
    return _node(f"var SRC = {json.dumps(ui.STAGESCOPE_JS)};\n" + _HARNESS + js)


def test_view_hides_without_a_front_chip_and_copies_the_other_chip():
    """맨 칸에 이름표가 없으면(그 화면이 머리를 안 그린다·아직 안 실렸다) 감춘다. 있으면 이름·읽는 이름을 베끼고, 「다른」 칩은 맨 칸 그대로
    (없는 문서면 감춘다). 읽는 이름이 비면 「보는 저장소: 이름」."""
    got = _run(r"""
    console.log(JSON.stringify({
      none: P.view(null), noname: P.view({name: null}),
      bare: P.view({name: '관제소', label: null, other: null}),
      full: P.view({name: 'EdgeSquare', label: '보는 저장소: EdgeSquare',
                    other: {html: '<span class="lb">다른</span> 3', hidden: false, hot: true, label: '다른 저장소 — 눌러서'}})
    }));
    """)
    assert got["none"] == {"show": False} and got["noname"] == {"show": False}
    assert got["bare"] == {"show": True, "name": "관제소", "label": "보는 저장소: 관제소",
                           "other": {"html": "", "hidden": True, "hot": False, "label": ""}}
    assert got["full"]["other"] == {"html": '<span class="lb">다른</span> 3', "hidden": False, "hot": True, "label": "다른 저장소 — 눌러서"}
    assert got["full"]["label"] == "보는 저장소: EdgeSquare"


# ── 쉬는 칸(창 없는 칸)의 사외 길 주소(이슈 #20179 판 6 작업 3 리뷰 I-3) ───────────────────────────────────────────
_START = r"""
function Sx(kids){
  var e = {hidden: false, attrs: {}, textContent: '', kids: kids || {}, style: {removeProperty: function(){}, setProperty: function(){}},
    classList: {contains: function(){ return false; }, toggle: function(){}}, addEventListener: function(){},
    querySelector: function(q){ return e.kids[q] || null; }, getAttribute: function(k){ return k in e.attrs ? e.attrs[k] : null; },
    hasAttribute: function(k){ return k in e.attrs; }, setAttribute: function(k, v){ e.attrs[k] = String(v); },
    removeAttribute: function(k){ delete e.attrs[k]; }, getBoundingClientRect: function(){ return {left: 0}; }};
  return e;
}
function stage(relay){
  var chip = Sx({'[data-scope-name]': Sx()}), box = Sx({'.sg-scope': chip, '.sg-other': Sx()}), html = Sx(), shell = {}, calls = [];
  if (relay) html.attrs['data-relay-scope'] = 'edge';
  var document = {readyState: 'complete', body: Sx(), documentElement: html, addEventListener: function(){},
    getElementById: function(id){ return id === 'sg-scope' ? box : null; }, querySelectorAll: function(){ return []; }, querySelector: function(){ return null; }};
  var window = {addEventListener: function(){}, wdScope: SCOPE, WD_BASE: '/o/x',
    wdPane: {scopeShell: function(wins, count, idle){ shell.idle = idle; }, hookScope: function(){}},
    wdStageShell: {restUrls: function(fn){ calls.push(['/code?ref=main', '/issues?view=made&repo=edge', '/gitbench?repo=w', '/code/files?repo=a'].map(fn)); return 4; }}};
  new Function('window', 'document', 'setTimeout', SRC)(window, document, function(){});
  return {shell: shell, calls: calls};
}
"""


def test_resting_panes_take_the_new_scope_on_the_relay_path_only():
    """폰 단계 껍데기도 데스크톱 셸처럼 `scopeShell` 에 `idle(낱말)` 을 건다 — 사외 길이면 창 없는 칸의 깰 주소를 scope.js 의 한 함수
    (`relayHref`, SKIP 경로는 `wdscope=` 이고 그 경로의 `repo=` 는 그대로 — 플러그인 경로 포함)로 간다(`wdStageShell.restUrls`). 칸 주소는 접두를 뗀
    앱 주소라 접두 없이 간다. 쿠키 길은 깰 때 쿠키를 읽으니 아무것도 안 한다."""
    import test_scope_js
    pre = (f"var SSRC = {json.dumps(ui.SCOPE_JS)};\n" + test_scope_js._HARNESS.replace("SRC)(window", "SSRC)(window")
           + "\nvar SCOPE = run({href: 'https://h/o/x/issues', base: '/o/x', htmlAttrs: {'data-relay-scope': 'edge', 'data-relay-skip': '/gitbench'}}).S;\n")
    got = _node(pre + f"var SRC = {json.dumps(ui.STAGESCOPE_JS)};\n" + _START + r"""
    var r = stage(true), c = stage(false);
    r.shell.idle('none'); c.shell.idle('none');
    console.log(JSON.stringify({relay: r.calls, cookie: c.calls, wired: typeof c.shell.idle}));
    """)
    assert got["wired"] == "function" and got["cookie"] == []
    assert got["relay"] == [["/code?ref=main&wdscope=none", "/issues?view=made&repo=none", "/gitbench?repo=w&wdscope=none",
                             "/code/files?repo=a&wdscope=none"]]


def test_chip_is_not_drawn_even_when_the_front_pane_has_one():
    """위 머리의 저장소 칩은 더 안 세운다(이슈 #20420 ①, 「보는 저장소」는 ＋ 판 칸이 맡는다) — 맨 칸에 이름표가 있어도 `#sg-scope` 는 감춘 채이고
    몸에 `sg-sc`·`--sg-scw` 를 달지 않는다. 칸 사이 따라가기(`scopeShell`)는 그대로 걸린다."""
    got = _node(f"var SRC = {json.dumps(ui.STAGESCOPE_JS)};\n" + _START + r"""
    var set = [], toggled = [], box = Sx({'.sg-scope': Sx({'[data-scope-name]': Sx()}), '.sg-other': Sx()}), wired = 0;
    box.hidden = true;
    var body = Sx();
    body.classList = {contains: function(){ return false; }, toggle: function(c, on){ toggled.push([c, on]); }};
    body.style = {removeProperty: function(){}, setProperty: function(k){ set.push(k); }};
    var name = Sx(); name.textContent = '관제소';
    var ts = Sx({'[data-scope-name]': name}); ts.attrs['aria-label'] = '보는 저장소: 관제소';
    var fdoc = {querySelector: function(q){ return q === '.topscope' ? ts : null; }};
    var frame = {contentDocument: fdoc, contentWindow: {}};
    var slot = {querySelector: function(){ return frame; }};
    var html = Sx();
    var document = {readyState: 'complete', body: body, documentElement: html, addEventListener: function(){},
      getElementById: function(id){ return id === 'sg-scope' ? box : null; },
      querySelectorAll: function(q){ return q.indexOf('.sg-slot:not(.off)') >= 0 ? [slot] : q.indexOf('iframe') >= 0 ? [frame] : []; },
      querySelector: function(){ return null; }};
    var window = {addEventListener: function(){}, requestAnimationFrame: function(f){ f(); }, WD_BASE: '',
      wdPane: {scopeShell: function(){ wired++; }, hookScope: function(){}}};
    new Function('window', 'document', 'setTimeout', SRC)(window, document, function(){});
    console.log(JSON.stringify({hidden: box.hidden, toggled: toggled, set: set, wired: wired}));
    """)
    assert got["hidden"] is True and got["set"] == [] and got["wired"] == 1
    assert all(on is False for _c, on in got["toggled"])
