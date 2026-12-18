"""web/talkbg.js(이슈 #20124) — 도는 작업 목록의 차례, 세는 것, 글(순수 함수)과 목록·상세 판. 정본은
`specs/2026-12-08-bg-tasks-20124-mockups/decisions.md` 판단 5~17·23~27 과 같은 폴더 `src/` 다.

항목은 서버 `bgtasks.running` 의 꼴이고 시작 시각(`t0`)만 초로 적는다.
"""
import json

import pytest

import icon_scan
import ui
from test_sessionchat_js import _node
from test_talkmine_js import _DOM

_HEAD = "var window = {};\n" + ui.BUSY_JS + ui.TALKBG_JS + "\nvar G = window.WDTalkBg;\n"


def it(tid, kind="shell", t0=0, **o):
    """서버 항목 하나 — `t0` 는 초."""
    return {"id": tid, "kind": kind, "name": tid, "mono": False, "brief": "", "t0": t0 * 1000, "by": None, "byname": "", "type": "",
            "doing": "", "wait": None, **o}


def run(expr, items=None):
    return _node(_HEAD + f"var I = {json.dumps(items)};\nconsole.log(JSON.stringify({expr}));")


def icon(name):
    return f'<span class="msr" aria-hidden="true">{name}</span>'


# 시안 「세 종류가 섞였다」 — 하위 작업 slow 가 명령 slp 를 띄우고 기다린다
MIX = [it("cnt", t0=33), it("tick", "monitor", 41), it("slow", "agent", 48, wait=63000), it("slp", t0=62, by="slow", byname="slow")]


def rows(items):
    return run("G.order(I).map(function(r){ return [r.x.id, r.dep]; })", items)


def test_order_is_newest_first_with_children_under_their_owner():
    assert rows(MIX) == [["slow", 0], ["slp", 1], ["tick", 0], ["cnt", 0]]
    two = [*MIX, it("late", t0=70, by="slow"), it("new", t0=80)]
    assert rows(two) == [["new", 0], ["slow", 0], ["late", 1], ["slp", 1], ["tick", 0], ["cnt", 0]]


def test_order_puts_an_orphan_in_its_own_turn():
    """띄운 하위 작업이 끝나 목록에 없으면 제 시작 차례에 들임 없이 선다."""
    assert rows([x for x in MIX if x["id"] != "slow"]) == [["slp", 0], ["tick", 0], ["cnt", 0]]


def test_order_keeps_a_nested_agent_and_does_not_touch_the_list():
    items = [it("a", "agent", 1), it("b", "agent", 2, by="a"), it("c", t0=3, by="b")]
    assert rows(items) == [["a", 0], ["b", 1], ["c", 1]]
    assert run("(G.order(I), I.map(function(x){ return x.id; }))", items) == ["a", "b", "c"]


def test_sum_counts_only_what_the_session_waits_for():
    """판단 5 — 산 하위 작업이 띄운 것은 안 세고, 소유자가 끝나면 세고 이름도 댄다. 이름은 시작이 가장 늦은 것이다."""
    pick = "(function(s){ return [s.n, s.noun, s.cnt, s.first.id, s.more]; })(G.sum(I))"
    assert run(pick, MIX) == [3, "백그라운드 작업", "백그라운드 작업 3개", "slow", "외 2개"]
    assert run(pick, MIX[2:]) == [1, "하위 작업", "하위 작업 1개", "slow", ""]
    assert run(pick, MIX[3:]) == [1, "백그라운드 작업", "백그라운드 작업 1개", "slp", ""]
    # 열린 판은 끝난 소유자의 행도 쥐고 있다 — 그래도 남은 명령은 세션의 몫이다
    ended = [{**x, "end": {"status": "completed", "code": None, "at": 70000}} if x["id"] == "slow" else x for x in MIX]
    assert run(pick, ended) == [3, "백그라운드 작업", "백그라운드 작업 3개", "slp", "외 2개"]
    assert run(pick, [it("a", "agent", 1), it("b", "agent", 2)]) == [2, "하위 작업", "하위 작업 2개", "b", "외 1개"]


def test_sum_is_null_when_nothing_runs_or_the_list_is_unknown():
    ended = [it("a", end={"status": "completed", "code": 0, "at": 9000})]
    assert run("[G.sum(undefined), G.sum(null), G.sum([]), G.sum(I)]", ended) == [None, None, None, None]


def test_line_icon_names_the_kind_only_when_there_is_one():
    f = "G.lineIcon(G.tops(I))"
    assert run(f, MIX) == icon("hourglass_top")
    assert run(f, MIX[2:]) == icon("group")                 # 하위 작업이 띄운 명령은 안 세니 안 섞였다
    assert run(f, [it("a"), it("b")]) == icon("build")
    assert run(f, [it("a", "monitor")]) == icon("radar")
    assert run(f, []) == icon("hourglass_top")


@pytest.mark.parametrize("x, kids, want", [
    (dict(doing="Read docs/a.md"), [], "Read docs/a.md"),
    (dict(), [], "생각하는 중"),
    (dict(), ["shell"], "생각하는 중"),                                  # 띄운 명령이 살아 있어도 턴이 안 끝났으면 생각하는 중(판단 10)
    (dict(doing="Bash ls", wait=5), ["shell"], "Bash ls"),
    (dict(wait=5), ["shell"], "아래 명령을 기다리는 중"),
    (dict(wait=5), ["monitor"], "아래 지켜보기를 기다리는 중"),
    (dict(wait=5), ["agent"], "아래 하위 작업을 기다리는 중"),
    (dict(wait=5), ["other"], "아래 작업을 기다리는 중"),
    (dict(wait=5), ["shell", "monitor"], "아래 작업 2개를 기다리는 중"),
    (dict(wait=5), [], "생각하는 중"),                                   # 띄운 것이 방금 끝났다
])
def test_doing_of_an_agent(x, kids, want):
    items = [it("a", "agent", 1, **x), *(it(f"k{i}", k, 2, by="a") for i, k in enumerate(kids))]
    assert run("[G.doing(I[0], I), G.meta(I[0], I)]", items) == [want, "하위 작업 · " + want]


def test_doing_does_not_wait_for_a_child_that_ended_in_an_open_panel():
    items = [it("a", "agent", 1, wait=5), it("k", t0=2, by="a"), it("e", t0=3, by="a", end={})]
    assert run("G.doing(I[0], I)", items) == "아래 명령을 기다리는 중"


def test_meta_of_commands():
    items = [it("s", brief="python3 -m pytest"), it("bare", mono=True), it("m", "monitor", brief="while true; do echo tick"),
             it("a", "agent"), it("k", by="a", brief="sleep 200"), it("o", by="zz", byname="끝난 것", brief="sleep 200"),
             it("f", end={"status": "failed", "code": 144, "at": 1})]
    assert run("I.map(function(x){ return G.meta(x, I); })", items) == [
        "명령 · python3 -m pytest", "명령", "지켜보기 · while true; do echo tick", "하위 작업 · 생각하는 중",
        "명령 · 하위 작업이 띄움", "명령 · 끝난 하위 작업이 띄움", "명령 · 오류로 끝남(코드 144)"]
    items[3]["end"] = {"status": "stopped", "code": None, "at": 1}
    assert run("[G.meta(I[3], I), G.meta(I[4], I)]", items) == ["하위 작업 · 중단됨", "명령 · 끝난 하위 작업이 띄움"]


@pytest.mark.parametrize("end, w, ic, tone, say", [
    (dict(status="completed", code=0), "끝남(코드 0)", "check", "ok", "끝났다(코드 0)"),
    (dict(status="completed", code=None), "끝남", "check", "ok", "끝났다"),
    (dict(status="failed", code=144), "오류로 끝남(코드 144)", "report_problem", "bad", "오류로 끝났다(코드 144)"),
    (dict(status="killed", code=137), "중단됨", "stop_circle", "", "중단됐다"),
    (dict(status="stopped", code=143), "중단됨", "stop_circle", "", "중단됐다"),
    (dict(status="gone"), "세션과 함께 꺼짐", "stop_circle", "", "세션이 꺼져서 결과를 모른다"),
    ({}, "끝남", "", "", "끝났다"),                                      # 끝난 꼴을 아직 못 읽었다 — 체크를 안 단다
    (None, "끝남", "", "", "끝났다"),
])
def test_end_words(end, w, ic, tone, say):
    """판단 11 — 성공, 오류, 중단, 세션 꺼짐, 모름."""
    assert run("G.endOf(I)", end) == {"w": w, "ic": icon(ic) if ic else "", "tone": tone, "say": say}


def test_unknown_kind_is_counted_and_shown():
    """판단 27 — 서버 낱말은 `other` 이고, 화면이 모르는 낱말이 와도 빠지거나 `undefined` 가 서지 않는다."""
    for kind in ("other", "workflow"):
        items = [it("w", kind, brief="scan")]
        assert run("[G.sum(I).cnt, G.meta(I[0], I), G.lineIcon(G.tops(I))]", items) == [
            "백그라운드 작업 1개", "그 밖의 작업 · scan", icon("hourglass_top")]


def test_ago():
    assert run("[G.ago(0), G.ago(4999), G.ago(5000), G.ago(125000)]") == ["방금", "방금", "5초 전", "2분 5초 전"]


def test_kind_words_and_icons_survive_the_font_rebuild():
    """서버 낱말 넷에 이름과 그림이 다 있고, 그림 이름은 폰트 재생성 걷기가 본다."""
    assert run("G.KIND") == {"shell": "명령", "monitor": "지켜보기", "agent": "하위 작업", "other": "그 밖의 작업"}
    names = {"shell": "build", "monitor": "radar", "agent": "group", "other": "hourglass_top"}
    assert run("G.ICON") == {k: icon(v) for k, v in names.items()}
    seen = set(icon_scan.RE_CALL.findall(ui.TALKBG_JS))
    assert seen >= {*names.values(), "check", "report_problem", "stop_circle", "expand_less"}


MARK = '<i class="mk" aria-hidden="true"></i>'
UP = '<span class="msr up" aria-hidden="true">expand_less</span>'


def test_tail_html():
    """판단 1·3 — 기다리는 중이면 점, 아니면 종류 그림. 「외 N개」는 여럿일 때만."""
    assert run("G.tailHtml(G.sum(I), true)", MIX) == (
        f'<span class="ic">{MARK}</span><span class="ld">기다리는 중 ·</span><span class="nm">slow</span><span class="more">외 2개</span>{UP}')
    assert run("G.tailHtml(G.sum(I), false)", [it("bash a.sh", mono=True)]) == (
        f'<span class="ic">{icon("build")}</span><span class="ld">백그라운드 ·</span><span class="nm mono">bash a.sh</span>{UP}')
    assert f'<span class="ic">{icon("hourglass_top")}</span>' in run("G.tailHtml(G.sum(I), false)", MIX)


def test_line_html():
    """판단 8 — 여럿이면 수와 이름 전부, 하나면 낱말과 돈 시간. 초는 읽어 주지 않는다."""
    f = "G.lineHtml(G.sum(I), G.tops(I), 200000)"
    assert run(f, [*MIX[:2], it("ls -l", t0=99, mono=True)]) == (
        f'<span class="ic">{icon("hourglass_top")}</span><span class="n">백그라운드 작업 3개</span>'
        f'<span class="nm"><span class="mono">ls -l</span>, tick, cnt</span><span class="tm" aria-hidden="true"></span>{UP}')
    assert run(f, MIX[2:]) == (
        f'<span class="ic">{icon("group")}</span><span class="n">하위 작업</span><span class="nm">slow</span>'
        f'<span class="tm" aria-hidden="true">2분 32초</span>{UP}')


def test_html_is_text():
    """이름은 글자로만 들어간다 — 설명과 명령은 세션이 쓴 글이다."""
    bad, esc = '<img onerror=x>"&', "&lt;img onerror=x&gt;&quot;&amp;"
    for mono in (False, True):
        for html in run("[G.tailHtml(G.sum(I), true), G.tailHtml(G.sum(I), false), G.lineHtml(G.sum(I), G.tops(I), 9)]",
                        [it(bad, mono=mono), it(bad, t0=1, mono=mono)]):
            assert "<img" not in html and esc in html


# ── 판 — 목록과 상세. 대역 DOM 과 가짜 받기·가짜 시계. 셸 시트는 기록 칸을 세는 대역이고 진짜 기록은 test_sheet_talk.py 가 잰다 ──

_PANEL = r"""
var T0 = 1000000, NOW = 0, Q = [], qn = 0;
Date.now = function(){ return NOW; };
setTimeout = function(f, ms){ Q.push({id: ++qn, at: NOW + (ms || 0), f: f}); return qn; };
clearTimeout = function(id){ Q = Q.filter(function(x){ return x.id !== id; }); };
function flush(){ return new Promise(function(r){ setImmediate(function(){ setImmediate(r); }); }); }
async function adv(ms){
  var end = NOW + ms, x;
  for (;;) {
    x = Q.filter(function(y){ return y.at <= end; }).sort(function(a, b){ return a.at - b.at; })[0];
    if (!x) break;
    Q.splice(Q.indexOf(x), 1); NOW = Math.max(NOW, x.at); x.f(); await flush();
  }
  NOW = end;
}
var R, ST, GO, hist = 0, backs = [];
/* 글쇠와 누름의 시작은 창의 잡는 단계에서 받는다 */
window.ls = {}; window.addEventListener = function(t, f){ (window.ls[t] = window.ls[t] || []).push(f); };
function cap(t, e){ (window.ls[t] || []).forEach(function(f){ f(e); }); }
function press(k, o){
  var e = Object.assign({type: 'keydown', key: k, target: doc.activeElement || R,
    preventDefault: function(){ e.defaultPrevented = true; }, stopPropagation: function(){ e.stopped = true; }}, o || {});
  cap('keydown', e);
  return !!e.stopped;
}
function mount(items, o){
  o = o || {};
  env.phone = !!o.phone; env.sheet = null;
  var box = new N('div');
  box.innerHTML = '<div id="sessionchat" class="sc talk" data-flow="/x/issues/7/talk/flow"><div class="sc-body"></div><div class="dock">'
    + '<button type="button" class="tk-bgl" data-bgo="" aria-expanded="false">줄</button><textarea></textarea></div><div class="tk-bgp" hidden></div></div>';
  R = box.firstElementChild; GO = R.querySelector('[data-bgo]'); env.body = R.querySelector('.sc-body');
  ST = {root: R, sid: 'S1', n: '5회차', items: items, ends: {}, t: T0, lost: false, gone: false};
  doc.querySelector = function(s){ return s === '.sheet' ? env.sheet : null; };
  if (o.phone) shellSheet();
  window.WDTalkBg.look(ST);
}
function shellSheet(){
  var sh = new N('div'), det = null, on = false, rowFull = false;
  sh.setAttribute('class', 'sheet');
  env.sheet = sh; env.full = function(){ return sh.classList.contains('full'); };
  window.esqSheet = {open: function(h, o){ sh.innerHTML = h; det = o; on = true; hist = 1; backs = []; env.label = o.label; return true; },
    swap: function(h, o){ var f = !!(o && o.full); if (f) sh.classList.add('full'); else if (rowFull) sh.classList.remove('full');
      rowFull = f; sh.innerHTML = h; return true; },
    step: function(f){ hist++; backs.push(f); return true; },
    close: function(how){ if (!on) return; on = false; hist = 0; backs = []; det.onClose(how); }, isOpen: function(){ return on; }};
}
/* 폰 뒤로 가기 */
var history = {back: function(){ if (backs.length) { hist--; backs.pop()(); } else window.esqSheet.close('pop'); }};
/* 화면이 다시 판정했다 — 바뀐 것만 준다. 새 조각이 온 것은 `items` 를 줄 때다 */
function look(o){ ST = Object.assign({}, ST, o || {}); window.WDTalkBg.look(ST); }
function sec(n){ look({t: ST.t + n * 1000}); }
function P(){ return (env.sheet || R).querySelector('.tk-bg'); }
function pop(){ return R.querySelector('.tk-bgp'); }
function $(s){ var p = P(); return p ? p.querySelector(s) : null; }
function $$(s){ var p = P(); return p ? p.querySelectorAll(s) : []; }
function tx(s){
  var e = typeof s === 'string' ? $(s) : s;
  return !e ? null : e.textContent.replace(/(build|radar|group|hourglass_top|chevron_left|chevron_right|close|check|report_problem|stop_circle|sync|swap_horiz)/g, '');
}
function act(k){ return $$('[data-bf]').filter(function(r){ return r.getAttribute('data-bf') === k; })[0]; }
function rowIds(){ return $$('.bg-row').map(function(r){ return r.getAttribute('data-bf').slice(2); }); }
function row(id){ return $$('.bg-row').filter(function(r){ return r.getAttribute('data-bf') === 'i:' + id; })[0]; }
function foc(){ var a = doc.activeElement; return a ? a.getAttribute('data-bf') || a.getAttribute('class') : null; }
function it(id, o){
  return Object.assign({id: id, kind: 'shell', name: id, mono: false, brief: '', t0: T0 - 60000, by: null, byname: '', type: '', doing: '', wait: null}, o || {});
}
function D(o){
  return Object.assign({v: 'v1', now: T0, id: 'a', kind: 'shell', cmd: 'run me', to: '', out: {text: 'line 1\nline 2', cut: false, mt: T0 - 25000},
                        miss: false, agent: null, end: null}, o || {});
}
function out(t, o){ return D(Object.assign({out: {text: t, cut: false, mt: T0 - 25000}}, o || {})); }
async function ans(status, body){ reply(fetches.length - 1, status, body); await flush(); }
async function one(o, d){ mount([it('a', o)]); click(GO); await ans(200, d || D()); }
/* 시안 「세 종류가 섞였다」 */
var MIX = [it('cnt', {t0: T0 - 90000}), it('tick', {kind: 'monitor', t0: T0 - 82000}), it('slow', {kind: 'agent', t0: T0 - 75000, wait: T0 - 5000}),
  it('slp', {t0: T0 - 61000, by: 'slow', byname: 'slow'})];
"""


def panel(scenario):
    return _node("var window = {};\n" + _DOM + _PANEL + ui.BUSY_JS + ui.TALKBG_JS + "\n(async function(){\n" + scenario
                 + "\n})().then(function(r){ console.log(JSON.stringify(r)); },"
                 " function(e){ console.error(e && e.stack || e); process.exit(3); });")


def test_one_opens_the_detail_and_two_open_the_list():
    r = panel("""
      mount([it('a')]); click(GO);
      var one = [tx(act('title')), foc(), !!act('list'), fetches.map(function(f){ return f.url; }), GO.getAttribute('aria-expanded'), pop().hidden];
      click(GO); var shut = [pop().hidden, GO.getAttribute('aria-expanded'), doc.activeElement === GO];
      mount(MIX); click(GO);
      return {one: one, shut: shut, two: [tx(act('title')), foc(), rowIds(), $$('.dep').length, fetches.length], row: tx(row('slow')), dep: tx(row('slp'))};
    """)
    assert r["one"] == ["a", "title", False, ["/x/issues/7/talk/task?sid=S1&id=a"], "true", False]
    assert r["shut"] == [True, "false", True]
    assert r["two"] == ["백그라운드 작업 3개그 밖에 하위 작업이 띄운 것 1개", "i:slow", ["slow", "slp", "tick", "cnt"], 1, 1]
    assert r["row"] == "slow하위 작업 · 아래 명령을 기다리는 중1분 15초" and r["dep"] == "slp명령 · 하위 작업이 띄움1분 1초"


def test_nothing_opens_without_a_list():
    assert panel("mount(null); click(GO); var a = pop().hidden; mount([]); click(GO); return [a, pop().hidden, GO.getAttribute('aria-expanded')];") == [
        True, True, "false"]


def test_desktop_steps_with_keys():
    """판단 16 — Esc 는 한 걸음, 왼쪽 화살표는 목록, 위아래는 행. 화면 글쇠 `r`·`;` 도 판이 열린 동안 뒤 화면에 안 간다."""
    r = panel("""
      mount(MIX); click(GO); var log = [];
      log.push([press('ArrowDown'), foc()]); press('ArrowDown'); press('ArrowDown'); press('ArrowDown'); log.push(foc());
      press('ArrowUp'); log.push(foc());
      $('.ml-body').scrollTop = 40; click(row('tick')); await ans(200, D()); log.push([tx(act('title')), foc()]);
      log.push([press('ArrowLeft', {altKey: true}), tx(act('title'))]);
      log.push([press('ArrowLeft'), foc(), $('.ml-body').scrollTop]);
      click(row('tick')); press('Escape'); log.push(foc());
      log.push([press('r', {code: 'KeyR'}), press('ㄱ', {code: 'KeyR'}), press(';', {code: 'Semicolon'}), press('k', {ctrlKey: true}), press('?')]);
      press('Escape', {repeat: true}); log.push(pop().hidden);
      press('Escape'); log.push([pop().hidden, doc.activeElement === GO, press('Escape')]);
      return log;
    """)
    assert r == [[True, "i:slp"], "i:cnt", "i:tick", ["tick", "title"], [False, "tick"], [True, "i:tick", 40], "i:tick",
                 [True, True, True, False, False], False, [True, True, False]]


def test_keys_go_to_a_window_above_the_panel():
    r = panel("""mount(MIX); click(GO); doc.querySelector = function(s){ return s === 'dialog[open]' ? {} : null; }; var a = press('Escape');
      doc.querySelector = function(){ return null; }; window._sw = {isOpen: function(){ return true; }};
      return [a, press('Escape'), pop().hidden];""")
    assert r == [False, False, False]


def test_typing_outside_the_panel_is_left_alone():
    r = panel("""mount(MIX); click(GO); R.querySelector('textarea').focus();
      return [press('r', {code: 'KeyR'}), press('ArrowDown'), press('Escape', {isComposing: true}), pop().hidden, press('Escape'), pop().hidden];""")
    assert r == [False, False, False, False, True, True]


def test_phone_back_steps_and_close():
    """판단 16 — 뒤로 한 번에 목록(굴린 자리와 초점), 두 번에 닫힘. 상세의 × 는 한 번에 닫고 쌓은 칸이 없다."""
    r = panel("""
      mount(MIX, {phone: true}); click(GO); var log = [[env.label, hist, foc(), rowIds().length]];
      $('.ml-body').scrollTop = 30; click(row('tick')); log.push([hist, foc()]);
      history.back(); log.push([hist, foc(), $('.ml-body').scrollTop]);
      click(row('cnt')); click(act('list')); log.push([hist, foc()]);
      click(row('cnt')); press('Escape'); log.push([hist, foc()]);
      history.back(); log.push([hist, window.esqSheet.isOpen(), doc.activeElement === GO, GO.getAttribute('aria-expanded')]);
      click(GO); click(row('cnt')); click(act('close')); log.push([hist, window.esqSheet.isOpen(), doc.activeElement === GO]);
      return log;
    """)
    assert r == [["백그라운드 작업", 1, "i:slow", 4], [2, "title"], [1, "i:tick", 30], [1, "i:cnt"], [1, "i:cnt"],
                 [0, False, True, "false"], [0, False, True]]


def test_pressing_back_twice_before_the_browser_answers_is_one_step():
    r = panel("""mount(MIX, {phone: true}); click(GO); click(row('tick')); var n = 0, go = history.back; history.back = function(){ n++; };
      press('Escape'); press('Escape'); click(act('list')); go(); return [n, hist, foc()];""")
    assert r == [1, 1, "i:tick"]


def test_closing_while_the_browser_is_still_going_back_closes_once():
    """목록으로 가는 뒤로 가기가 아직 안 왔는데 닫으면 그것이 온 뒤에 닫는다 — 겹쳐 물러서면 화면을 떠난다."""
    r = panel("""mount(MIX, {phone: true}); click(GO); click(row('tick')); var go = history.back, n = 0, shut = window.esqSheet.close, log = [];
      history.back = function(){ n++; }; window.esqSheet.close = function(how){ log.push(hist); shut(how); };
      press('Escape'); click(act('close')); log.push(window.esqSheet.isOpen()); go();
      return [n, log, window.esqSheet.isOpen(), doc.activeElement === GO, GO.getAttribute('aria-expanded')];""")
    assert r == [1, [True, 1], False, True, "false"]


def test_a_row_survives_its_agent_changing_tools():
    """하위 작업이 도구를 바꿔도 행 노드가 그대로다 — 갈면 누르고 있던 행의 누름이 사라진다. 글은 글자로만 들어간다."""
    r = panel("""var a = function(d){ return [it('a', {kind: 'agent', doing: d}), it('b')]; }; mount(a('Bash ls')); click(GO); var n = row('a');
      look({items: a('Read <b>x</b>')}); return [row('a') === n, tx(n), n.querySelectorAll('b').length];""")
    assert r == [True, "a하위 작업 · Read <b>x</b>1분", 0]


def test_owner_link_and_children_lead_to_their_detail():
    r = panel("""
      mount(MIX); click(GO); click(row('slp')); var own = tx('.bg-own'); click($('.bg-own'));
      await ans(200, D({id: 'slow', kind: 'agent', cmd: '', out: null, agent: {mt: T0 - 6000, doing: '', wait: T0 - 5000, say: '', recent: [], prompt: 'p'}}));
      var a = [tx(act('title')), tx('.bg-now'), rowIds()]; click(act('list'));
      return [own, a, foc()];
    """)
    assert r == ["slow 하위 작업이 띄움", ["slow", "지금마지막 움직임 6초 전명령을 기다리는 중slp명령 · 하위 작업이 띄움1분 1초", ["slp"]], "i:slp"]


def test_outside_press_closes_without_moving_focus():
    r = panel("""
      mount(MIX); click(GO); var ta = R.querySelector('textarea'); ta.focus(); cap('pointerdown', {target: ta}); click(ta);
      var a = [pop().hidden, doc.activeElement === ta];
      click(GO); click(act('title')); var b = pop().hidden;
      cap('pointerdown', {target: act('title')}); click(R);                       // 글을 끌어 고르다 판 밖에서 뗐다
      return [a, b, pop().hidden];
    """)
    assert r == [[True, True], False, False]


def test_focus_goes_to_the_flow_when_the_line_is_gone():
    r = panel("""mount([it('a')]); click(GO); look({items: [], ends: {}}); GO.hidden = true; press('Escape');
      return [foc(), env.body.getAttribute('tabindex')];""")
    assert r == ["sc-body", "-1"]


def test_end_while_open():
    """판단 11 — 목록에서 빠져도 행이 남고 시간이 선다. 상세는 한 번 더 받고 멈춘다."""
    r = panel("""
      var log = [], b = it('b', {t0: T0 - 30000}); mount([it('a'), b]); click(GO);
      look({items: [b], ends: {}}); log.push([rowIds(), tx(row('a')), row('a').getAttribute('class'), tx(act('title'))]);
      look({t: T0 + 5000, ends: {a: {status: 'failed', code: 144, at: T0 - 1000}}}); log.push([tx(row('a')), tx(row('b')), row('a').getAttribute('class')]);
      click(GO); click(GO); log.push([rowIds(), tx(act('title'))]);                  // 닫으면 끝난 것은 없다 — 하나뿐이라 바로 상세
      await ans(200, D({id: 'b', v: 'x'})); var n = fetches.length;
      look({items: [], ends: {b: {status: 'completed', code: 0, at: T0 + 6000}}, t: T0 + 7000}); log.push([tx('.bg-end'), tx('.bg-mt')]);
      await adv(2000); log.push(fetches.length - n, fetches[n].url);
      await ans(200, out('done', {id: 'b', v: 'y', end: {status: 'completed', code: 0, at: T0 + 6000}}));
      log.push([tx('.bg-out'), tx('.bg-res')]); sec(3); await adv(30000); sec(3); await adv(30000); log.push(fetches.length - n, tx('.bg-mt'));
      return log;
    """)
    assert r[0] == [["b", "a"], "a명령 · 끝남1분", "bg-row gone", "백그라운드 작업 1개끝난 것 1개"]
    assert r[1] == ["a명령 · 오류로 끝남(코드 144)59초", "b명령35초", "bg-row gone t-bad"]
    assert r[2] == [[], "b"]
    assert r[3][0] == "끝났다(코드 0). 결과는 대화에 이어진다." and r[3][1].endswith("시작 ·36초")
    assert r[4] == 1 and r[5] == "/x/issues/7/talk/task?sid=S1&id=b&v=x"
    assert r[6][0] == "done" and "마지막 출력 " in r[6][1] and "전" not in r[6][1]
    assert r[7] == 1 and r[8].endswith("36초")


def test_resumed_agent_is_not_frozen_on_its_old_end():
    """다시 이어 띄운 하위 작업은 잠깐 앞 회의 끝을 말한다 — 새 조각에서 그것이 돌거나 끝이 바뀌면 그것을 따르고 다시 받는다."""
    r = panel("""
      var log = [], A = {mt: T0, doing: 'Read x', wait: null, say: '', recent: [], prompt: ''}, a = it('a', {kind: 'agent'});
      var old = {status: 'completed', code: null, at: T0 - 5000}, d = function(v, end){ return D({v: v, kind: 'agent', out: null, agent: A, end: end || null}); };
      mount([a]); click(GO); await ans(200, d('1', old)); var n = fetches.length;
      log.push(tx('.bg-end')); sec(1); await adv(9000); log.push(fetches.length - n);          // 같은 조각 — 멈춘 채다
      look({items: [a]}); log.push([$('.bg-end') && 1, fetches.length - n, fetches[n].url]);
      await ans(200, d('2')); log.push(tx('.bg-now'));
      look({items: [], ends: {a: old}}); await adv(2000); await ans(200, d('3', old)); n = fetches.length;
      sec(1); await adv(9000); log.push(fetches.length - n);
      var late = {status: 'failed', code: null, at: T0 + 20000};
      look({items: [], ends: {a: late}}); log.push(fetches.length - n, tx('.bg-end'));
      await ans(200, d('4', late)); sec(1); await adv(9000); log.push(fetches.length - n);
      look({items: [a], ends: {}}); log.push(fetches.length - n);
      return log;
    """)
    assert r[0] == "끝났다. 결과는 대화에 이어진다." and r[1] == 0
    assert r[2] == [None, 1, "/x/issues/7/talk/task?sid=S1&id=a"] and "Read x" in r[3]
    assert r[4:6] == [0, 1] and r[6].startswith("오류로 끝났다") and r[7:] == [1, 2]


def test_new_task_goes_to_the_bottom_and_order_stays():
    """판단 24 — 열 때의 차례를 닫을 때까지 지킨다. 상세에 갔다 와도 같다."""
    r = panel("""
      mount(MIX); click(GO); look({items: MIX.concat([it('new', {t0: T0, by: 'slow'}), it('n2', {t0: T0 + 1})])}); sec(1);
      var a = [rowIds(), $$('.dep').length, tx(act('title')), foc()]; click(row('new')); click(act('list')); var b = rowIds(); click(GO); click(GO);
      return [a, b, rowIds()];
    """)
    assert r[0] == [["slow", "slp", "tick", "cnt", "new", "n2"], 1, "백그라운드 작업 4개그 밖에 하위 작업이 띄운 것 2개", "i:slow"]
    assert r[1] == r[0][0] and r[2] == ["n2", "slow", "new", "slp", "tick", "cnt"]


def test_session_swap_closes():
    r = panel("""mount(MIX); click(GO); window.WDTalkBg.swap(); look({sid: 'S2', items: null, ends: null});
      return [pop().hidden, GO.getAttribute('aria-expanded')];""")
    assert r == [True, "false"]


def test_next_round_keeps_the_old_panel():
    """판단 26 — 저절로 넘어가면 앞 회차의 판이 시간을 세운 채 남는다. 줄은 새 회차의 것이라 누르면 새로 연다."""
    r = panel("""
      mount(MIX); click(GO); var t = tx(row('cnt')); look({sid: 'S2', n: '6회차', items: [it('z'), it('y')], t: T0 + 9000});
      var a = [tx('.bg-note'), tx(row('cnt')) === t, rowIds().length, GO.getAttribute('aria-expanded')]; click(GO);
      return [a, rowIds(), $('.bg-note') && 1, GO.getAttribute('aria-expanded')];
    """)
    assert r == [["6회차로 넘어갔다. 여기는 5회차의 작업이다.", True, 4, "false"], ["z", "y"], None, "true"]


def test_session_gone_and_lost():
    """판단 18·26 — 끊기면 글이 서고 받아 둔 것이 남고 안 묻는다. 세션이 꺼지면 404 는 실패가 아니고 행이 「세션과 함께 꺼짐」이다."""
    r = panel("""
      var log = []; await one(); var n = fetches.length; look({lost: true}); log.push(tx('.bg-note')); await adv(9000); sec(0);
      log.push(fetches.length - n, tx('.bg-out')); look({lost: false}); log.push($('.bg-note') && 1, fetches.length - n);
      look({items: [], ends: null, gone: true}); await ans(404); log.push([tx('.bg-note'), tx('.bg-end'), tx('.bg-out'), tx('.bg-res').indexOf('못 받았다')]);
      await adv(9000); sec(1); log.push(fetches.length - n);
      mount(MIX); click(GO); look({items: [], gone: true}); log.push(tx(row('cnt'))); click(row('cnt')); log.push(tx('.bg-no'), !!act('retry'), fetches.length - n);
      return log;
    """)
    assert r[:3] == ["새 줄을 못 받았다 — 다시 받는 중", 0, "line 1\nline 2"] and r[3:5] == [None, 1]
    assert r[5] == ["세션이 꺼졌다. 이 작업들의 결과는 모른다.", "세션이 꺼져서 결과를 모른다.", "line 1\nline 2", -1]
    assert r[6] == 1 and r[7] == "cnt명령 · 세션과 함께 꺼짐1분 30초" and r[8:] == ["내용을 못 받았다", False, 1]


@pytest.mark.parametrize("d, want", [
    ("out('')", "아직 출력이 없다. 시작한 지 1분."),
    ("out('', {to: 'after.log'})", "명령이 출력을 after.log 파일로 보내서 여기에는 안 나온다."),
    ("D({out: null, miss: true})", "출력 파일이 이 컴퓨터에 없다. 다른 컴퓨터에서 도는 세션이거나 파일이 지워졌다."),
    ("out('', {end: {status: 'completed', code: 0, at: T0}})", "출력 없이 끝났다."),
])
def test_why_there_is_no_output(d, want):
    assert panel(f"await one({{}}, {d}); return [tx('.bg-no'), !!$('.bg-out')];") == [want, False]


def test_no_output_yet_keeps_counting():
    assert panel("await one({}, out('')); sec(5); return tx('.bg-no');") == "아직 출력이 없다. 시작한 지 1분 5초."


def test_output_label():
    """판단 12 — 잘렸으면 몇 줄인지, 마지막 출력이 언제인지."""
    r = panel("""await one({}, D({out: {text: 'a\\nb\\nc', cut: true, mt: T0 - 25000}})); var a = tx($$('.r')[1]); sec(5);
      return [a, tx($$('.r')[1]), tx('.bg-mt'), tx('.bg-in')];""")
    assert r[:2] == ["끝 3줄 · 마지막 출력 25초 전", "끝 3줄 · 마지막 출력 30초 전"]
    assert r[2].startswith("명령 · ") and r[2].endswith("시작 ·1분 5초") and r[3] == "명령다 보기run me"


def test_other_kind_without_a_command_shows_its_output():
    r = panel("await one({kind: 'other', name: 'Flow'}, D({kind: 'other', cmd: ''})); return [tx('.bg-mt').slice(0, 8), !!$('.bg-in'), tx('.bg-out')];")
    assert r == ["그 밖의 작업 ", False, "line 1\nline 2"]


def test_poll_every_two_seconds_and_unchanged_answer():
    r = panel("""await one(); var log = [fetches.length]; await adv(1900); log.push(fetches.length); await adv(100); log.push(fetches.length, fetches[1].url);
      await adv(5000); log.push(fetches.length);                          // 앞 요청이 안 끝났다
      await ans(304); log.push(tx('.bg-out'), fetches.length); await adv(0); log.push(fetches.length); await ans(200, out('more', {v: 'v2'})); log.push(tx('.bg-out'));
      return log;""")
    assert r == [1, 1, 2, "/x/issues/7/talk/task?sid=S1&id=a&v=v1", 2, "line 1\nline 2", 2, 3, "more"]


def test_one_failure_is_silent_and_two_say_so():
    """판단 25 — 보이던 출력은 안 지운다. 둘째부터 5초마다 묻고 되면 글이 돌아온다."""
    r = panel("""var say = function(){ return tx($$('.r')[1]); };
      await one(); await adv(2000); await ans(500); var log = [say()]; await adv(2000); await ans(500); log.push(say(), tx('.bg-out'));
      var n = fetches.length; await adv(4900); log.push(fetches.length - n); await adv(100); log.push(fetches.length - n); await ans(304); log.push(say());
      await adv(2000); log.push(fetches.length - n);
      await ans(404); await adv(2000); await ans(404); log.push(say());
      return log;""")
    stale = "새 출력을 못 받았다 — 다시 받는 중"
    assert r == ["마지막 출력 25초 전", stale, "line 1\nline 2", 0, 1, "마지막 출력 25초 전", 2, stale]


def test_first_failure_offers_retry():
    """판단 23 — 0.3초까지는 비우고, 넘으면 「내용을 받는 중」, 실패하면 [다시 받기]. 5초마다 저절로도 받는다."""
    r = panel("""mount([it('a')]); click(GO); var log = [$('.bg-no') && 1]; await adv(300); log.push(tx('.bg-no')); await ans(500); log.push(tx('.bg-no'));
      act('retry').focus(); click(act('retry')); log.push(tx('.bg-no'), fetches.length, foc()); await ans(500); await adv(4900); log.push(fetches.length); await adv(100);
      log.push(fetches.length, tx('.bg-no')); await ans(200, D()); log.push(tx('.bg-out'));
      return log;""")
    assert r == [None, "내용을 받는 중", "내용을 못 받았다refresh다시 받기", "내용을 받는 중", 2, "title", 2, 3, "내용을 못 받았다refresh다시 받기", "line 1\nline 2"]


def test_request_is_cut_after_eight_seconds():
    r = panel("""await one(); await adv(2000); var n = fetches.length; await adv(7900); var a = fetches.length - n; await adv(100); await adv(0);
      return [a, fetches.length - n];""")
    assert r == [0, 1]


def test_hidden_tab_does_not_ask():
    r = panel("""await one(); doc.hidden = true; await adv(2000); sec(2); await adv(60000); var a = fetches.length; doc.hidden = false; sec(1);
      return [a, fetches.length];""")
    assert r == [1, 2]


def test_late_answer_of_another_item_is_dropped():
    r = panel("""mount([it('a'), it('b')]); click(GO); click(row('a')); click(act('list')); click(row('b'));
      reply(1, 200, out('of b', {id: 'b'})); await flush(); reply(0, 200, out('of a')); await flush();
      var t = [tx(act('title')), tx('.bg-out')]; click(act('list')); await adv(9000); return [t, fetches.length, rowIds().length];""")
    assert r == [["b", "of b"], 2, 2]


def test_agent_detail():
    """판단 13 — 지금, 마지막에 한 말, 최근 도구, 맡긴 글. 없는 절은 뺀다. 못 받으면 「지금」 오른쪽이 말한다."""
    r = panel("""
      var A = {mt: T0 - 6000, doing: 'Bash ls', wait: null, say: 'hello', recent: [['Bash', 'ls -l', T0], ['Read', 'a.md', T0]], prompt: 'do it'};
      var d = function(a, o){ return D(Object.assign({kind: 'agent', cmd: '', out: null, agent: Object.assign({}, A, a)}, o || {})); };
      await one({kind: 'agent', type: 'watchdog:independent-er'}, d());
      var all = function(){ return $$('.bg-sec').map(function(s){ return tx(s).replace(/[0-9]{2}:[0-9]{2}/g, 'HH:MM'); }); };
      var log = [tx('.bg-mt').split(' · ')[0], all()]; click(act('say'));
      log.push([act('say').getAttribute('aria-expanded'), tx(act('say')), act('prompt').getAttribute('aria-expanded')]);
      await adv(2000); await ans(500); await adv(2000); await ans(500); log.push(tx('.bg-now'), act('say').getAttribute('aria-expanded'));
      await adv(5000); await ans(200, d({say: '', recent: [], doing: ''}, {v: 'v2', end: {status: 'completed', code: null, at: T0}})); log.push(all());
      return log;""")
    assert r[0] == "하위 작업(independent-er)"
    assert r[1] == ["지금마지막 움직임 6초 전Bash ls", "마지막에 한 말다 보기hello", "최근 도구Bash ls -lHH:MMRead a.mdHH:MM", "맡긴 글다 보기do it"]
    assert r[2] == ["true", "접기", "false"] and r[3] == "지금새 내용을 못 받았다 — 다시 받는 중Bash ls" and r[4] == "true"
    assert r[5] == ["맡긴 글다 보기do it"]


def test_agent_detail_keeps_its_nodes_while_the_agent_works():
    """일하는 하위 작업의 지금, 한 말, 도구만 바뀌면 본문 노드가 그대로다 — 갈면 고른 「맡긴 글」이 풀리고 누르던 [다 보기]를 잃는다."""
    r = panel("""
      var A = {mt: T0, doing: 'Bash ls', wait: null, say: 'hello', recent: [['Bash', 'ls -l', T0]], prompt: 'do it'};
      var d = function(v, a){ return D({v: v, kind: 'agent', cmd: '', out: null, agent: Object.assign({}, A, a)}); };
      await one({kind: 'agent'}, d('v1')); var p = $$('p'), b = act('prompt');
      await adv(2000); await ans(200, d('v2', {doing: 'Read <b>x</b>', say: 'bye', recent: [['Read', '<i>y</i>', T0]]})); var q = $$('p');
      var log = [q.every(function(n, i){ return n === p[i]; }), act('prompt') === b, q.map(function(n){ return tx(n); }),
                 tx('.bg-tl').indexOf('Read <i>y</i>') >= 0, $$('i').length];
      /* 도구 줄 수와 절이 달라져도(그림을 읽은 큰 결과가 끼면 그런다) 맡긴 글은 그대로다 */
      await adv(2000); await ans(200, d('v3', {say: '', recent: [['Read', 'a', T0], ['Bash', 'b', T0]]})); q = $$('p');
      log.push([q.length, q[1] === p[2], act('prompt') === b, $$('.bg-tl').length]); return log;""")
    assert r == [True, True, ["Read <b>x</b>", "bye", "do it"], True, 0, [2, True, True, 2]]


def test_unfold_command_raises_the_phone_sheet():
    r = panel("""mount([it('a')], {phone: true}); click(GO); await ans(200, D()); var log = [env.full()]; click(act('all'));
      log.push([env.full(), foc(), tx(act('all')), tx('.bg-out')]); click(act('all')); log.push([env.full(), foc()]); return log;""")
    assert r == [False, [True, "all", "접기", "line 1\nline 2"], [False, "all"]]


def test_unfolding_does_not_lower_a_sheet_the_person_raised():
    """판단 12 — 접으면 올리기 전 높이다. 사람이 끌어 올린 92% 는 접어도, 편 채 목록으로 돌아가도 그대로다."""
    r = panel("""mount([it('a'), it('b')], {phone: true}); click(GO); click(row('a')); await ans(200, D()); var log = [];
      env.sheet.classList.add('full'); click(act('all')); log.push(env.full()); click(act('all')); log.push(env.full());
      click(act('all')); click(act('list')); log.push(env.full(), foc());
      env.sheet.classList.remove('full'); click(row('a')); await ans(200, D()); click(act('all')); log.push(env.full()); click(act('list')); log.push(env.full());
      return log;""")
    assert r == [True, True, True, "i:a", True, False]


def test_unfolded_command_keeps_its_scroll():
    """판단 14 — 새 응답이 와도 편 명령의 굴린 자리를 지킨다. 높이를 다시 재는 동안 브라우저가 자리를 0 으로 당기고, 출력이 처음 생기면 칸째 갈린다."""
    r = panel("""
      var clamp = function(){ var c = act('cmd'); Object.defineProperty(c.style, 'maxHeight', {get: function(){ return ''; }, set: function(v){ if (!v) c.scrollTop = 0; }}); return c; };
      await one({}, out('')); click(act('all')); var c = clamp(), log = []; c.scrollTop = 400; fire(c, 'scroll');
      await adv(2000); await ans(200, out('', {v: '2'})); log.push(act('cmd') === c, c.scrollTop);
      await adv(2000); await ans(200, out('x', {v: '3'})); log.push(act('cmd') === c, act('cmd').scrollTop);
      click(act('all')); click(act('all')); log.push(act('cmd').scrollTop);
      return log;""")
    assert r == [True, 400, False, 400, 0]


def test_output_follows_the_end_and_keeps_a_reader_in_place():
    r = panel("""await one(); var o = $('.bg-out'), to = function(n){ o.scrollTop = n; fire(o, 'scroll'); }; o.clientHeight = 100;
      Object.defineProperty(o, 'scrollHeight', {get: function(){ return tx(o) === 'b' ? 600 : 500; }}); to(380);
      await adv(2000); await ans(200, out('b', {v: '2'})); var a = [$('.bg-out') === o, o.scrollTop]; to(100);
      await adv(2000); await ans(200, out('c', {v: '3'})); return [a, o.scrollTop, tx('.bg-out')];""")
    assert r == [[True, 600], 100, "c"]


def test_panel_html_is_text():
    """이름, 명령, 출력, 하위 작업의 글은 글자로만 들어간다."""
    r = panel("""
      var bad = '<img src=x onerror=y>"&amp;', all = {name: bad, brief: bad, byname: bad, type: bad, doing: bad}, log = [];
      var chk = function(){ log.push([$$('img').length, P().textContent.split(bad).length - 1]); };
      mount([it('a', all), it('b', Object.assign({}, all, {kind: 'agent'})), it('c', Object.assign({}, all, {by: 'zz'}))]); click(GO); chk();
      click(row('a')); await ans(200, D({cmd: bad, out: {text: bad, cut: false, mt: T0}})); chk();
      await adv(2000); await ans(200, D({v: 'n', cmd: bad, out: {text: 'x' + bad, cut: false, mt: T0}})); chk();
      click(act('list')); click(row('c')); await ans(200, D({cmd: bad, to: bad, out: {text: '', cut: false, mt: T0}})); chk();
      click(act('list')); click(row('b'));
      await ans(200, D({kind: 'agent', out: null, agent: {mt: T0, doing: bad, wait: null, say: bad, recent: [[bad, bad, T0]], prompt: bad}})); chk();
      return log;""")
    assert r == [[0, 5], [0, 4], [0, 4], [0, 5], [0, 7]]


def test_a_sheet_taken_by_another_is_left_alone():
    r = panel("""mount([it('a'), it('b')], {phone: true}); click(GO); env.sheet.innerHTML = '<p>other</p>'; sec(1);
      return [env.sheet.textContent, GO.getAttribute('aria-expanded'), press('Escape')];""")
    assert r == ["other", "false", False]


def test_panel_icons_are_in_the_font():
    have = set(open("assets/msr-icons.txt", encoding="utf-8").read().split())
    seen = set(icon_scan.RE_CALL.findall(ui.TALKBG_JS))
    assert {"chevron_left", "chevron_right", "close", "sync", "swap_horiz"} <= seen <= have
