"""web/backlayer.js(이슈 #20682) — 뜬 것이 쌓는 기록 한 칸 `window.wdBack`. 진짜처럼 늦게 오는 가짜 `history`(go 는 다음 틱에 옮기고 popstate 를
쏜다)와 가짜 `dialog`(close 사건은 다음 틱)를 두고 node 로 돌린다. node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui

_ENV = r"""
var LS = {}, HTML = {}, phone = true, hold = null;     // hold 가 배열이면 go 는 거기 쌓였다가 `free()` 때 옮긴다
var H = {es: [{url: 'home', state: null}, {url: 'here', state: null}], i: 1, gos: [], pushes: 0, stuck: false};
Object.defineProperty(H, 'state', {get: function(){ return H.es[H.i].state; }});
H.pushState = function(s){ H.pushes++; H.es.length = H.i + 1; H.es.push({url: 'here', state: s}); H.i++; };
H.replaceState = function(s){ H.es[H.i].state = s; };
function move(n){ H.i = Math.max(0, H.i + n); fire('popstate', {state: H.state}); }
H.go = function(n){ H.gos.push(n); if(H.stuck)return; if(hold)hold.push(n);else setTimeout(function(){ move(n); }, 0); };
function free(){ var q = hold; hold = null; q.forEach(move); }
function fire(t, e){
  var stop = false; e = e || {}; e.stopImmediatePropagation = function(){ stop = true; };
  (LS[t] || []).slice().sort(function(a, b){ return b.cap - a.cap; }).forEach(function(l){ if(!stop)l.f(e); });
}
var window = {history: H, esqFeel: {phone: function(){ return phone; }},
  addEventListener: function(t, f, cap){ (LS[t] = LS[t] || []).push({f: f, cap: cap ? 1 : 0}); }};
var DS = {};
var document = {addEventListener: function(t, f){ DS[t] = f; }, documentElement: {classList: {toggle: function(c, on){ HTML[c] = !!on; }}}};
window.document = document;
function El(name){ this.name = name; this.open = false; this.ls = {}; this.closes = 0; }
El.prototype.addEventListener = function(t, f){ (this.ls[t] = this.ls[t] || []).push(f); };
El.prototype.emit = function(t){ var s = this; setTimeout(function(){ (s.ls[t] || []).forEach(function(f){ f({target: s}); }); }, 0); };
El.prototype.close = function(){ if(!this.open)return; this.open = false; this.closes++; this.emit('close'); };
function show(n){ var d = new El(n); d.open = true; window.wdBack.modal(d); return d; }
/* 겹친 0초 타이머가 다 돌게 여러 번 넘긴다 — 정한 시간만 기다리면 바쁜 기계에서 차례가 뒤집힌다 */
async function rest(ms){ if(ms)await new Promise(function(r){ setTimeout(r, ms); }); for(var i = 0; i < 12; i++)await new Promise(function(r){ setTimeout(r, 1); }); }
function back(){ move(-1); }
function tapped(){ fire('pointerdown', {type: 'pointerdown'}); fire('click', {type: 'click'}); }     // 사람이 화면을 눌렀다
function st(){ return [H.i - 1, H.state && H.state.bk || 0, !!HTML['bk-open']]; }
"""


def _run(body, pre=""):
    """body 는 async 함수 몸 — `return` 한 값을 낸다. `st()` = [이 화면 위에 쌓인 칸 수, 지금 칸의 깊이, bk-open]"""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — backlayer.js 동작 검사를 건너뛴다")
    js = (_ENV + pre + "\n" + str(ui.BACKLAYER_JS) + "\n(async function(){" + body
          + "})().then(function(v){ console.log(JSON.stringify(v)); process.exit(0); }, function(e){ console.error(e); process.exit(1); });")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_plan():
    got = _run("var p = window.wdBack.pure.plan; return [p(0,0), p(1,1), p(1,0), p(2,0), p(0,1), p(1,3)];")
    assert got == [{}, {}, {"close": 1}, {"close": 2}, {"rewind": 1}, {"rewind": 2}]


def test_back_closes_the_window_and_only_it():
    got = _run("var d = show('a'), o = st(); back(); await rest(); return [o, d.open, d.closes, st(), H.gos];")
    assert got == [[1, 1, True], False, 1, [0, 0, False], []]


def test_button_and_esc_take_the_entry_away():
    """닫기 단추·Esc·안드로이드가 스스로 닫음 — 모두 `close` 만 온다. 칸이 걷혀 다음 뒤로가 헛돌지 않는다."""
    got = _run("var d = show('a'); d.close(); await rest(); return [st(), H.gos];")
    assert got == [[0, 0, False], [-1]]


def test_two_windows_close_one_per_back():
    got = _run("var a = show('a'), b = show('b'), o = st(); back(); await rest(); var m = [a.open, b.open, st()]; back(); await rest();"
               "return [o, m, a.open, st(), H.gos];")
    assert got == [[2, 2, True], [True, False, [1, 1, True]], False, [0, 0, False], []]


def test_window_after_a_back_without_a_tap_waits_for_the_tap():
    """뒤로로 닫은 뒤 보낸 것의 답이 확인 창을 연다 — 누름 없이 쌓은 칸은 안드로이드 Chrome 이 건너뛰어 다음 뒤로가 관제소를 떠난다.
    창을 누른 때 쌓고, 그 뒤의 뒤로는 그 창만 닫는다."""
    got = _run("var a = show('a'); back(); await rest(); var b = show('b'), o = [b.open, st(), H.pushes]; tapped(); var m = [st(), H.pushes];"
               "back(); await rest(); return [a.open, o, m, b.open, st(), H.gos];")
    assert got == [False, [True, [0, 0, True], 1], [[1, 1, True], 2], False, [0, 0, False], []]


def test_two_closes_in_a_tick_go_once():
    got = _run("var a = show('a'), b = show('b'); b.close(); a.close(); await rest(); return [st(), H.gos];")
    assert got == [[0, 0, False], [-2]]


def test_new_window_before_the_rewind_takes_the_entry_over():
    got = _run("var a = show('a'); a.close(); var b = show('b'); await rest(); var m = [b.open, st(), H.pushes, H.gos.slice()];"
               "back(); await rest(); return [m, b.open, st()];")
    assert got == [[True, [1, 1, True], 1, []], False, [0, 0, False]]


def test_new_window_during_the_rewind_waits_for_it():
    """되감기를 낸 뒤 선 창은 그 popstate 뒤에 칸을 쌓는다 — 앞 창의 되감기가 새 창까지 닫지 않는다."""
    got = _run("hold = []; var a = show('a'); a.close(); await rest(); var go = H.gos.slice(), b = show('b'), w = H.pushes;"
               "free(); await rest(); var m = [b.open, st(), H.pushes]; back(); await rest(); return [go, w, m, b.open, st()];")
    assert got == [[-1], 1, [True, [1, 1, True], 2], False, [0, 0, False]]


def test_two_closed_one_opened_keeps_one_entry():
    got = _run("var a = show('a'), b = show('b'); b.close(); a.close(); var c = show('c'); await rest(); return [c.open, st(), H.gos];")
    assert got == [True, [1, 1, True], [-1]]


def test_desktop_pushes_nothing():
    got = _run("phone = false; var d = show('a'), n = 0; window.wdBack.after(function(){ n = 1; }); d.close(); await rest();"
               "return [H.pushes, H.gos, n, !!HTML['bk-open']];")
    assert got == [0, [], 1, False]


def test_after_waits_for_the_rewind():
    """`dialog.close()` 의 `close` 사건은 한 박자 뒤다 — 그 앞에 부른 `after` 도 닫힌 것을 알아보고 기다린다."""
    got = _run("var o = []; window.wdBack.after(function(){ o.push('now'); }); var d = show('a'); window.wdBack.after(function(){ o.push('open'); });"
               "d.close(); window.wdBack.after(function(){ o.push(H.i - 1); }); var m = o.slice(); await rest(); return [m, o, H.gos];")
    assert got == [["now", "open"], ["now", "open", 0], [-1]]


def test_after_still_runs_when_no_popstate_comes():
    got = _run("H.stuck = true; var n = 0, d = show('a'); d.close(); window.wdBack.after(function(){ n++; }); await rest(1700); return [n, H.gos];")
    assert got == [1, [-1]]


def test_fold_follows_toggle():
    got = _run("var d = new El('d'); window.wdBack.fold(d); window.wdBack.fold(d); var z = st(); d.open = true; d.emit('toggle'); await rest(); var o = st();"
               "back(); await rest(); var m = [d.open, st()]; tapped(); d.open = true; d.emit('toggle'); await rest(); d.open = false; d.emit('toggle'); await rest();"
               "return [z, o, m, st(), H.pushes, H.gos];")
    assert got == [[0, 0, False], [1, 1, True], [False, [0, 0, False]], [0, 0, False], 2, [-1]]


def test_panel_keeps_an_entry_while_shown():
    """`hidden` 으로 여닫는 판(대화 면의 서랍·⋮ 메뉴) — 뒤로 한 번이 저만 닫고, 스스로 닫히면 칸을 걷고, 앞 판을 닫고 연 판은 그 칸을 물려받는다."""
    pre = ("function pan(n){ var p = {hidden: true, n: 0}; p.set = function(on){ p.hidden = !on; window.wdBack.panel(p, function(){ p.n++; p.set(false); }); }; return p; }")
    got = _run("var a = pan(), b = pan(); a.set(true); var o = st(); back(); await rest(); var m = [a.hidden, a.n, st(), H.gos.slice()];"
               "tapped(); a.set(true); a.set(false); b.set(true); await rest(); var h = [st(), H.pushes, H.gos.slice()]; b.set(false); await rest();"
               "return [o, m, h, st(), H.gos];", pre)
    assert got == [[1, 1, True], [True, 1, [0, 0, False], []], [[1, 1, True], 2, []], [0, 0, False], [-1]]


def test_panel_asks_its_own_word_for_open():
    """닫는 움직임 동안 `hidden` 이 늦는 판은 `up` 이 답한다 — `hidden` 이 아직 false 여도 칸을 걷는다."""
    got = _run("var on = true, p = {hidden: false}, up = function(){ return on; }, shut = function(){ on = false; };"
               "window.wdBack.panel(p, shut, up); var o = st(); on = false; window.wdBack.panel(p, shut, up); await rest(); return [o, st(), H.gos];")
    assert got == [[1, 1, True], [0, 0, False], [-1]]


def test_leaving_with_a_fold_open_takes_the_entry_first():
    """펴진 접이는 화면을 안 막는다 — 그 채로 누른 링크·폼은 칸을 걷은 뒤에 다시 눌린다. 창(modal)만 열렸거나 새 탭 누름이면 그대로 둔다."""
    pre = """var log = [], A = {target: '', click: function(){ log.push(['a', H.i - 1]); }}, F = {requestSubmit: function(b){ log.push(['f', H.i - 1, b]); }};
      function ev(o){ var e = {held: 0, preventDefault: function(){ this.held++; }, stopImmediatePropagation: function(){}}; for(var k in o)e[k] = o[k]; return e; }
      function tap(o){ var e = ev(o || {}); e.target = {closest: function(){ return A; }}; DS.click(e); return e.held; }
      function send(){ var e = ev({target: F, submitter: 'b'}); DS.submit(e); return e.held; }"""
    got = _run("var z = [tap(), send()], d = new El('d'); window.wdBack.fold(d); d.open = true; d.emit('toggle'); await rest(); var c = tap({ctrlKey: true}), h = tap();"
               "await rest(); d.open = true; d.emit('toggle'); await rest(); var s = send(); await rest(); var m = show('m'); return [z, c, h, s, log, tap(), d.open];", pre=pre)
    assert got == [[0, 0], 0, 1, 1, [["a", 0], ["f", 0, "b"]], 0, False]


def test_panel_that_stays_is_left_as_it_is():
    """`stay` 로 연 판(「녹음한 생각」의 고르기) — 링크를 눌러 떠나도 닫지 않고, 돌아와 새로 실린 문서는 남은 칸을 새로 쌓지 않고 물려받는다."""
    pre = """var n = 0, p = {hidden: false}, A = {target: '', click: function(){ n += 10; }};
      function sit(){ window.wdBack.panel(p, function(){ n++; p.hidden = true; }, null, true); }
      function tap(){ var e = {held: 0, preventDefault: function(){ this.held++; }, stopImmediatePropagation: function(){}, target: {closest: function(){ return A; }}}; DS.click(e); return e.held; }"""
    assert _run("sit(); var h = tap(); await rest(); var o = [h, n, st()]; back(); await rest(); return [o, n, st()];", pre) == [[0, 0, [1, 1, True]], 1, [0, 0, False]]
    pre += "H.pushState({bk: 1}); H.pushes = 0;"
    assert _run("sit(); fire('pageshow'); await rest(); var o = [st(), H.pushes]; back(); await rest(); return [o, n, st()];", pre) == [[[1, 1, True], 0], 1, [0, 0, False]]


def test_other_layers_do_not_hear_our_steps():
    """우리 칸에 내려앉은 popstate 는 셸 시트·＋ 의 듣개에 안 간다 — 시트가 남긴 칸이 있으면 아무 popstate 에나 한 칸 더 물러서서 아래 창까지 닫았다."""
    got = _run("var a = show('a'), b = show('b'); back(); await rest(); var one = heard; back(); await rest(); return [one, heard];",
               pre="var heard = 0; window.addEventListener('popstate', function(){ heard++; });")
    assert got == [0, 1]


def test_left_entry_is_stepped_off_on_return():
    """창을 연 채 떠났다가 돌아온 새 문서 — 열린 것이 없는데 `bk` 칸이면 물러선다. 앞 칸이 다른 문서면 화면이 바뀌므로 표지만 뗀다."""
    pre = "H.pushState({bk: 1}); H.pushes = 0;"
    assert _run("fire('pageshow'); await rest(); return [st(), H.gos];", pre=pre) == [[0, 0, False], [-1]]
    pre += "window.navigation = {currentEntry: {index: 2}, entries: function(){ return [{}, {sameDocument: false}, {sameDocument: true}]; }};"
    assert _run("fire('pageshow'); await rest(); return [st(), H.gos];", pre=pre) == [[1, 0, False], []]


def test_forward_onto_an_empty_entry_steps_back():
    got = _run("var d = show('a'); back(); await rest(); move(1); await rest(); return [d.open, st(), H.gos];")
    assert got == [False, [0, 0, False], [-1]]


def test_bundled():
    assert ui.BACKLAYER_JS in ui.SHELL_JS_PARTS


def test_leave_closes_everything_and_waits_for_the_entries():
    """바깥이 문서를 갈기 전(조수 시트의 대화 바꾸기, 이슈 #20705) — 열린 것을 모두 닫고 칸을 걷은 뒤에 부른다. 뜬 것이 없거나 데스크톱이면 바로."""
    got = _run("var o = [], a = show('a'), b = show('b'); window.wdBack.leave(function(){ o.push(st()); }); var m = o.length; await rest(); var g = H.gos.slice();"
               "window.wdBack.leave(function(){ o.push('now'); }); phone = false; show('c'); window.wdBack.leave(function(){ o.push('desk'); }); return [m, a.open, b.open, o, g];")
    assert got == [0, False, False, [[0, 0, False], "now", "desk"], [-2]]


def test_entries_we_return_to_do_not_scroll_and_get_their_mode_back():
    """돌아올 칸은 굴림을 되살리지 않는다(이슈 #20741) — 폰 껍데기에서 주소의 `#` 자리로 굴러가 읽던 줄을 잃었다. 다 걷고 나면 처음 값이다."""
    mode = ("Object.defineProperty(H, 'scrollRestoration', {get: function(){ return H.es[H.i].sr || 'auto'; }, set: function(v){ H.es[H.i].sr = v; }});"
            "function srs(){ return H.es.slice(1).map(function(e){ return e.sr || 'auto'; }); }")
    assert _run("show('a'); var o = srs(); show('b'); var m = srs(); back(); var x = srs(); await rest(); var y = srs(); back(); await rest(); return [o, m, x, y, srs()[0], st()];", mode) == [
        ["manual", "auto"], ["manual", "manual", "auto"], ["manual", "manual", "auto"], ["manual", "manual", "auto"], "auto", [0, 0, False]]
    assert _run("var a = show('a'); a.close(); await rest(); return [srs()[0], st()];", mode) == ["auto", [0, 0, False]]      # 단추로 닫은 길
