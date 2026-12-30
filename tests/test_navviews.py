"""폰 하단 칸으로 보기 바꾸기(이슈 #20564, web/navviews.js) — DOM 없는 판정과, 껍데기를 끈 폰에서 켜진 칸을 눌렀을 때 무엇을 하나.

길게 누르기는 tests/test_navpick.py·test_phone_slot.py, 껍데기 쪽은 tests/test_stage_js.py, 손가락과 화면은 tests/live/nav-retap.mjs 가 잰다."""
import inspect
import json
import pathlib
import subprocess

import pytest

import ui

JS = pathlib.Path(__file__).resolve().parent.parent / "web" / "navviews.js"


def _run(src):
    r = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _pure(expr):
    return _run(f"global.window={{}};require({json.dumps(str(JS))});const P=window.wdNavViews.pure;console.log(JSON.stringify({expr}));")


# ── 순수 판정 ──

def test_retap_table():
    """판단 1·2·18 — 안쪽이면 첫 단계, 보기 줄이 없거나 안 보이면 맨 위, 설정이 「맨 위로만」이면 맨 위, 나머지만 다음 보기."""
    got = _pure("[[1,1,1,'view'],[1,0,0,'top'],[0,0,0,'view'],[0,1,0,'view'],[0,1,1,'top'],[0,1,1,'view'],[0,1,1,'']]"
                ".map(a=>P.retap({deep:!!a[0],bar:!!a[1],shown:!!a[2],mode:a[3]}))")
    assert got == ["first", "first", "top", "top", "top", "next", "next"]


def test_next_goes_round():
    assert _pure("[P.next(0,3),P.next(1,3),P.next(2,3),P.next(3,4),P.next(-1,3)]") == [1, 2, 0, 0, 0]


def test_shown_is_more_than_half_of_the_row():
    r = "[[0,46],[-22,24],[-23,23],[-46,0],[800,846],[821,867],[822,868]]"
    assert _pure(f"{r}.map(a=>P.shown({{top:a[0],bottom:a[1]}},844))") == [True, True, False, False, True, False, False]


def test_early_is_only_the_first_600ms():
    assert _pure("[P.early(0,100,600),P.early(1000,1599,600),P.early(1000,1600,600),P.early(2000,1000,600)]") == [False, True, False, False]


def test_at_reads_the_view_from_an_address():
    iss, dec = "[['/issues','가'],['/issues?view=made','나'],['/issues?view=list','다']]", "[['/w/decisions','가'],['/w/decisions?f=all','나']]"
    assert _pure(f"[P.at({iss},'/issues'),P.at({iss},'/issues?q=a&view=list'),P.at({iss},'/issues?t=mine'),P.at({iss},'/issues/12'),"
                 f"P.at({dec},'/w/decisions?f=all#x'),P.at([['/plan?view=day','일']],'/plan')]") == [0, 2, 0, -1, 1, -1]


def test_words():
    v = "{i:1,names:['차례별','만든 순','상태별']}"
    assert _pure(f"[P.say('이슈',{v},''),P.say('이슈',{v},'내 차례 2건'),P.tell({v}),P.tell({{i:2,names:['가','나','다']}})]") == [
        "이슈 — 만든 순, 3칸 가운데 2째", "이슈 — 만든 순, 3칸 가운데 2째 — 내 차례 2건",
        "다시 누르면 상태별, 길게 누르면 보기를 고른다", "다시 누르면 가, 길게 누르면 보기를 고른다"]


def test_the_resting_words_match_the_server():
    """켜졌던 칸이 꺼지면 설명이 서버가 낸 글로 돌아간다."""
    assert f' aria-description="{_pure("P.DESC")}"' in inspect.getsource(ui._team_nav)


# ── 끈 폰의 누름 — 가짜 문서 ──

_HARNESS = r"""
const on = {}, went = [], tops = [], store = {};
function el(tag, cls, attrs){ const o = {tagName: tag, kids: [], nodeType: 1, cls: new Set((cls || '').split(' ').filter(Boolean)), attrs: attrs || {}, up: null, rect: {top: 100, bottom: 146},
  get children(){ return o.kids; }, get childNodes(){ return o.txt ? [...o.kids, {nodeType: 3, data: o.txt}] : o.kids; }, get firstChild(){ return o.kids[0] || null; }, get lastChild(){ return o.kids.at(-1); },
  get parentNode(){ return o.up; }, get parentElement(){ return o.up; }, get nextElementSibling(){ return o.up && o.up.kids[o.up.kids.indexOf(o) + 1] || null; }, ownerDocument: global.document, style: {},
  classList: {add: c => o.cls.add(c), remove: c => o.cls.delete(c), contains: c => o.cls.has(c), toggle: (c, v) => v ? o.cls.add(c) : o.cls.delete(c)}, set className(v){ o.cls = new Set(v.split(' ')); },
  getAttribute(k){ return k in o.attrs ? o.attrs[k] : null; }, hasAttribute(k){ return k in o.attrs; }, setAttribute(k, v){ o.attrs[k] = v; }, removeAttribute(k){ delete o.attrs[k]; },
  appendChild(c){ if (c.up) c.up.kids = c.up.kids.filter(x => x !== c); c.up = o; o.kids.push(c); return c; }, insertBefore(c, r){ c.up.kids = c.up.kids.filter(x => x !== c); c.up = o; o.kids.unshift(c); }, remove(){ if (o.up) o.up.kids = o.up.kids.filter(x => x !== o); },
  querySelectorAll(s){ return o.kids.filter(k => /data-view-tab/.test(s) ? 'data-view-tab' in k.attrs : /role=/.test(s) ? k.attrs.role === 'tab' : k.cls.has('chip')); },
  querySelector(s){ if (/aria-selected/.test(s)) return o.kids.find(k => k.attrs['aria-selected'] === 'true') || null; return s === '.msr' ? o.kids.find(k => k.cls.has('msr')) || null : s.startsWith('a.on') ? cell : null; },
  closest(s){ return s.startsWith('body>nav') ? (o.up === nav && (!/data-views/.test(s) || 'data-views' in o.attrs) ? o : null) : null; }, getClientRects(){ return [1]; }, getBoundingClientRect(){ return o.rect; }, ls: {}, addEventListener(t, f){ (o.ls[t] = o.ls[t] || []).push(f); }, removeEventListener(t, f){ o.ls[t] = (o.ls[t] || []).filter(x => x !== f); },
  click(){ went.push(o.attrs.href); if (!SWALLOW) (o.ls.click || []).splice(0).forEach(f => f({})); }}; return o; }
global.window = global; global.document = {readyState: 'complete', addEventListener: (t, f) => (on[t] = on[t] || []).push(f), createElement: t => el(t)};
global.addEventListener = (t, f) => (on['w' + t] = on['w' + t] || []).push(f);
global.removeEventListener = (t, f) => { on['w' + t] = (on['w' + t] || []).filter(x => x !== f); };
global.matchMedia = () => ({matches: PHONE}); global.innerHeight = 844; global.scrollTo = o => tops.push(o.top); global.esqFeel = {K: {again: 600}, still: () => true};
global.sessionStorage = {getItem: k => store[k] || null, setItem: (k, v) => { store[k] = v; }, removeItem: k => { delete store[k]; }};
const body = el('BODY'), bar = body.appendChild(el('DIV')), list = body.appendChild(el('DIV')), nav = body.appendChild(el('NAV', '', {'data-retap': MODE}));
document.body = body;
['/issues', '/issues?view=made', '/issues?view=list'].forEach((h, i) => { const c = bar.appendChild(el('A', i ? 'chip' : 'chip on', {href: h})); c.txt = '가나다'[i]; c.rect = bar.rect; if (!i) { c.attrs['aria-current'] = 'page'; c.appendChild(el('SPAN', 'msr')); } });
const cell = nav.appendChild(el('A', 'on', {href: '/issues', 'data-views': '[]'})), other = nav.appendChild(el('A', '', {href: '/merge'})), find = nav.appendChild(el('A', '', {href: '/search', 'data-swopen': ''}));
[cell, other, find].forEach(a => { a.pathname = a.attrs.href; a.search = ''; });
global.location = {pathname: '/issues', search: ''};
document.querySelector = s => s === '[data-viewbar]' ? (NOBAR ? null : bar) : s.includes('a.on') ? cell : nav;
if (ENTER) store['wd.nav.enter'] = JSON.stringify({t: Date.now() - 900, p: '/issues'});
{ const st = global.setTimeout; global.setTimeout = (f, ms, ...a) => { const t = st(f, ms, ...a); if (ms >= 1500 && t.unref) t.unref(); return t; }; }      // 뒤 청소 시계가 시험을 붙들지 않게
require(JS_PATH);
const tap = (a, o) => { let kept = false; const e = Object.assign({target: a, button: 0, defaultPrevented: false, preventDefault(){ kept = true; }}, o); on.click.forEach(f => f(e)); return kept; };
const lit = () => bar.kids.map(c => c.cls.has('on') && c.attrs['aria-current'] === 'page' && c.kids.length === 1 ? 1 : 0).join('');
const dots = () => { const d = cell.kids.find(k => k.cls.has('vdots')); return d ? d.kids.map(k => k.cls.has('on') ? 'O' : '.').join('') : ''; };
const out = o => console.log(JSON.stringify(Object.assign({went, tops, lit: lit(), dots: dots(), dim: list.cls.has('vwait')}, o)));
"""


def _hand(body, *, phone=True, mode="view", nobar=False, enter=False, swallow=False):
    src = _HARNESS
    for k, v in (("PHONE", phone), ("MODE", mode), ("NOBAR", nobar), ("ENTER", enter), ("SWALLOW", swallow), ("JS_PATH", str(JS))):
        src = src.replace(k, json.dumps(v))
    return _run(src + body)


def test_the_lit_cell_presses_the_next_chip():
    """누르는 즉시 칩의 표지와 점이 옮고 목록은 흐려진다. 받는 동안 또 누르면 옮긴 칸에서 다음이고, 셋째 뒤에는 첫째다."""
    assert _hand("const k = tap(cell); out({k});") == {"k": True, "went": ["/issues?view=made"], "tops": [], "lit": "010", "dots": ".O.", "dim": True}
    got = _hand("tap(cell); tap(cell); tap(cell); out({});")
    assert (got["went"], got["lit"], got["dots"]) == (["/issues?view=made", "/issues?view=list", "/issues"], "100", "O..")


def test_what_the_tap_leaves_alone():
    """다른 칸, 검색, 누름쇠를 곁들인 누름, 앞에서 삼킨 누름, 하위 화면, 마우스 창은 링크 그대로다 — 보통 누름을 짝으로 둔다."""
    got = _hand("""const r = [tap(other), tap(find), tap(cell, {ctrlKey: true}), tap(cell, {defaultPrevented: true})];
      location.pathname = '/issues/12'; r.push(tap(cell)); location.pathname = '/issues'; r.push(tap(cell)); out({r});""")
    assert got["r"] == [False] * 5 + [True] and got["went"] == ["/issues?view=made"]
    assert _hand("out({k: tap(cell)});", phone=False)["k"] is False


def test_to_the_top_instead():
    """줄이 화면 밖이거나 설정이 「맨 위로만」이면 맨 위로만 간다. 「맨 위로만」이면 점도 없다. 줄이 없는 면은 링크대로 첫 화면으로."""
    got = _hand("bar.kids.forEach(c => { c.rect = {top: -300, bottom: -254}; }); out({k: tap(cell)});")
    assert (got["k"], got["went"], got["tops"], got["lit"]) == (True, [], [0], "100")
    got = _hand("out({k: tap(cell)});", mode="top")
    assert (got["k"], got["went"], got["tops"], got["dots"]) == (True, [], [0], "")
    got = _hand("location.search = '?t=sky'; const a = tap(cell); location.search = ''; out({k: [a, tap(cell)]});", nobar=True)
    assert (got["k"], got["went"], got["tops"], got["dots"]) == ([False, True], [], [0], "")


def test_a_second_tap_just_after_entering_does_nothing():
    got = _hand("const k = tap(cell); setTimeout(() => { const n = went.length; tap(cell); out({k, n}); }, 650);", enter=True)
    assert (got["k"], got["n"], got["went"]) == (True, 0, ["/issues?view=made"])


def test_a_page_revived_by_back_undoes_the_early_move():
    got = _hand("tap(cell); tap(cell); on.wpageshow.forEach(f => f({persisted: true})); out({});")
    assert (got["lit"], got["dots"], got["dim"]) == ("100", "O..", False)


def test_a_swallowed_chip_click_puts_the_bar_back():
    """칩의 click 이 앞에서 삼켜져 이동이 시작되지 않았으면 줄·점·흐림이 앞 보기로 돌아온다(이슈 #20564 리뷰). 삼켜지지 않으면 옮긴 채다."""
    got = _hand("tap(cell); out({});", swallow=True)
    assert (got["lit"], got["dots"], got["dim"]) == ("100", "O..", False)
    got = _hand("tap(cell); tap(cell); out({});", swallow=True)      # 되돌린 뒤의 둘째 누름은 다시 둘째 보기부터다
    assert (got["lit"], got["dots"], got["dim"]) == ("100", "O..", False)
    got = _hand("tap(cell); out({});")
    assert (got["lit"], got["dots"], got["dim"]) == ("010", ".O.", True)


def test_a_blocked_leave_puts_the_bar_back():
    """떠남을 막아 사람이 「머무르기」를 고른 경우(beforeunload 가 막힌 채 끝남) — 막지 않고 떠나는 경우는 옮긴 채 둔다."""
    got = _hand("tap(cell); setTimeout(() => { on.wbeforeunload.forEach(f => f({defaultPrevented: true})); setTimeout(() => out({}), 20); }, 5);")
    assert (got["lit"], got["dots"], got["dim"]) == ("100", "O..", False)
    got = _hand("tap(cell); setTimeout(() => { on.wbeforeunload.forEach(f => f({defaultPrevented: false})); setTimeout(() => out({}), 20); }, 5);")
    assert (got["lit"], got["dots"], got["dim"]) == ("010", ".O.", True)


# ── 이슈 화면의 탭 줄(이슈 #20619) — 보기는 작업 ↔ 만든 순 둘뿐이고, 그 밖의 탭에서는 한 번에 작업 ──

_TABS = r"""
const tabs = body.appendChild(el('NAV', 'wf-tabs', {'data-viewbar': 'issues'}));
[['/issues?t=work', '작업', 1], ['/issues?t=mine', '내가 할 일'], ['/issues?t=done', '끝남'], ['/issues?view=made', '만든 순', 1], ['/skyline', '스카이라인'], ['/river', '최근 2주']].forEach(([h, n, v], i) => {
  const a = tabs.appendChild(el('A', '', Object.assign({href: h, role: 'tab', 'aria-selected': i === LIT ? 'true' : 'false'}, v ? {'data-view-tab': ''} : {}))); a.txt = n; a.rect = tabs.rect; });
body.kids = [tabs, bar, list, nav];
cell.pathname = '/issues';
document.querySelector = s => s === '[data-viewbar]' ? tabs : s === '.wf-bar' ? bar : s.includes('a.on') ? cell : nav;
const sel = () => tabs.kids.findIndex(k => k.attrs['aria-selected'] === 'true');
"""


def _tabs(body, lit, **kw):
    return _hand(_TABS.replace("LIT", str(lit)) + body, **kw)


def test_tabs_toggle_between_work_and_made_only():
    got = _tabs("tap(cell); out({sel: sel()});", 0)
    assert (got["went"], got["sel"], got["dots"], got["dim"]) == (["/issues?view=made"], 3, ".O", True)
    got = _tabs("tap(cell); tap(cell); out({sel: sel()});", 0)
    assert (got["went"], got["sel"], got["dots"]) == (["/issues?view=made", "/issues?t=work"], 0, "O.")


@pytest.mark.parametrize("lit", [1, 2, 4, 5, -1])
def test_tabs_any_other_tab_goes_to_work_in_one_press(lit):
    """내가 할 일·끝남·스카이라인·최근 2주, 켜진 탭이 없는 상태별(-1)에서는 한 번에 작업이다. 점은 아무것도 안 켠 둘이다."""
    got = _tabs("tap(cell); out({sel: sel()});", lit)
    assert (got["went"], got["sel"], got["dots"]) == (["/issues?t=work"], 0, "O.")


@pytest.mark.parametrize("path,lit", [("/skyline", 4), ("/river", 5)])
def test_tabs_on_a_page_tab_count_as_the_issue_screen(path, lit):
    """스카이라인과 최근 2주는 주소가 `/issues` 가 아니어도 탭 줄의 `data-viewbar` 로 이슈 칸의 화면이다 — 링크(기억한 탭)가 아니라 작업으로 간다."""
    got = _tabs(f"location.pathname = '{path}'; const k = tap(cell); out({{k}});", lit)
    assert (got["k"], got["went"]) == (True, ["/issues?t=work"])


@pytest.mark.parametrize("lit", [2, -1])
def test_tabs_a_swallowed_click_puts_the_lit_tab_back(lit):
    got = _tabs("tap(cell); out({sel: sel()});", lit, swallow=True)
    assert (got["sel"], got["dim"]) == (lit, False)


def test_at_treats_t_work_as_the_plain_address():
    v = "[['/issues?t=work','작업'],['/issues?view=made','만든 순']]"
    assert _pure(f"[P.at({v},'/issues'),P.at({v},'/issues?t=work'),P.at({v},'/issues?view=made&q=a'),P.at({v},'/issues?t=mine'),"
                 f"P.at({v},'/issues/12')]") == [0, 0, 1, 0, -1]
