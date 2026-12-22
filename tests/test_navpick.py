"""폰 하단 줄의 고르개(이슈 #20564, web/navpick.js) — DOM 없는 판정(`pure`)과, 뜬 뒤의 손짓이 무엇을 하고 취소가 무엇을 안 하나.

자리와 꼴, 기기의 뒤로는 브라우저가 있어야 해서 tests/live/phone-slot.mjs 가 잰다. 부르는 쪽(끝 단추)의 길게 누르기는 tests/test_phone_slot.py 다."""
import json
import pathlib
import subprocess

import pytest

JS = pathlib.Path(__file__).resolve().parent.parent / "web" / "navpick.js"


def _run(src):
    r = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _pure(expr):
    return _run(f"global.window={{}};require({json.dumps(str(JS))});const P=window.wdNavPick.pure;console.log(JSON.stringify({expr}));")


# ── 순수 판정 ──

def test_hit_gives_sixteen_px_on_each_side_only():
    box, rows = "{left:200,right:384}", "[{top:100,bottom:148},{top:148,bottom:196},{top:196,bottom:244}]"
    at = "[[300,100],[300,147],[300,148],[300,243],[184,120],[183,120],[400,120],[401,120],[300,99],[300,244]]"
    assert _pure(f"{at}.map(p=>P.hit({box},{rows},p[0],p[1],P.SIDE))") == [0, 0, 1, 2, 0, -1, 0, -1, -1, -1]


def test_over_forgives_a_rolled_thumb_and_the_screen_edge():
    r = "{left:330,right:386,top:790,bottom:838}"
    assert _pure(f"[[350,800],[322,782],[321,800],[394,800],[395,800],[350,781],[350,900]].map(p=>P.over({r},p[0],p[1],8))") == [
        True, True, False, True, False, False, True]


def test_release_table():
    """안 움직였으면 어디서 떼든 남는다. 밀었으면 줄 위는 고르기, 단추 위는 남기, 그 밖은 닫기(판단 9·10)."""
    assert _pure("[{slid:false,at:-1,over:false},{slid:false,at:1,over:true},{slid:true,at:0,over:false},{slid:true,at:-1,over:true},"
                 "{slid:true,at:-1,over:false}].map(P.release)") == ["stay", "stay", "pick", "stay", "close"]


def test_spot():
    """하단 칸은 칸 가운데(왼쪽 최소 8px, 오른쪽도 화면 안), 끝 단추는 단추 오른쪽 끝. 둘 다 하단 줄 위 8px."""
    s = "vw:390,vh:844,w:184,top:784"
    assert _pure(f"[P.spot({{{s},end:true,a:{{left:330,right:386}}}}),P.spot({{{s},a:{{left:140,right:200}}}}),"
                 f"P.spot({{{s},a:{{left:0,right:66}}}}),P.spot({{{s},a:{{left:330,right:390}}}})]") == [
        {"bottom": 68, "right": 4}, {"bottom": 68, "left": 78}, {"bottom": 68, "left": 8}, {"bottom": 68, "left": 198}]


def test_move_wraps_and_ignores_other_keys():
    assert _pure("[['ArrowDown',-1],['ArrowDown',2],['ArrowUp',-1],['ArrowUp',0],['Home',2],['End',0],['Enter',1],['a',1]].map(a=>P.move(a[0],a[1],3))") == [
        0, 0, 2, 2, 0, 2, -1, -1]


def test_a_lost_release_does_not_kill_the_long_press():
    """뗐다는 소식이 안 온 누름 기록(`hd`)은 낡으면 버린다 — 안 버리면 길게 누르기가 새로 읽기 전까지 죽는다(#20544 Task 14 리뷰 Minor 1)."""
    assert _pure("[P.lost(null,9000,500),P.lost({at:1000},1000+500+1500,500),P.lost({at:1000},1000+500+1501,500)]") == [False, False, True]


def test_others_tells_a_foreign_entry_from_a_shell_step():
    assert _pure("[null,{},{wdStage:2},{fab:2},{sheet:1},{wdStage:1,iw:1}].map(P.others)") == [False, False, False, True, True, True]


# ── 손짓 — 가짜 문서에서 고르개를 세우고 손가락을 흘린다 ──

_HARNESS = r"""
const on = {}, picks = [], hist = [{st: null}];
let fired = 0;
function el(tag){ const o = {tag, kids: [], attrs: {}, cls: new Set(), style: {}, isConnected: true, offsetWidth: 184, rect: {left: 0, right: 0, top: 0, bottom: 0},
  classList: {add: c => o.cls.add(c), remove: c => o.cls.delete(c), contains: c => o.cls.has(c)},
  set className(v){ o.cls = new Set(String(v).split(' ').filter(Boolean)); }, get className(){ return [...o.cls].join(' '); },
  setAttribute(k, v){ o.attrs[k] = v; }, removeAttribute(k){ delete o.attrs[k]; }, getAttribute(k){ return k in o.attrs ? o.attrs[k] : null; },
  appendChild(c){ c.up = o; o.kids.push(c); return c; }, remove(){ if (o.up) o.up.kids = o.up.kids.filter(x => x !== o); },
  contains(c){ for (; c; c = c.up) if (c === o) return true; return false; }, closest(s){ for (let c = o; c; c = c.up) if (c.tag === s) return c; return null; },
  focus(){ document.activeElement = o; }, getBoundingClientRect(){ return o.rect; }}; return o; }
global.window = global;
global.document = {body: el('body'), documentElement: {clientWidth: 390, clientHeight: 844}, activeElement: null, createElement: el, createTextNode: t => ({text: t}), querySelector: () => null, addEventListener(){}};
global.addEventListener = (t, f) => (on[t] = on[t] || []).push(f);
global.history = {get state(){ return hist[hist.length - 1].st; }, pushState(st){ hist.push({st}); }, back(){ setTimeout(() => { hist.pop(); fire('popstate', {}); }, 0); }};
global.localStorage = {getItem: () => '1', setItem(){}};
Object.defineProperty(global, 'navigator', {value: {}, configurable: true});
const fire = (t, o) => { let stopped = false; const e = Object.assign({type: t, target: btn, pointerId: 7, isPrimary: true, preventDefault(){}, stopImmediatePropagation(){ stopped = true; }}, o);
  for (const f of on[t] || []) { f(e); if (stopped) break; } return stopped; };
const wait = ms => new Promise(r => setTimeout(r, ms));
const btn = el('a'); btn.rect = {left: 330, right: 386, top: 790, bottom: 838};
require(JS_PATH);
const NP = window.wdNavPick, body = document.body;
const box = () => body.kids.find(k => k.cls.has('navpick')), veil = () => body.kids.find(k => k.cls.has('npveil'));
function open(held){
  const r = NP.open({anchor: btn, label: '고르기', held, pick: k => picks.push([k, hist.length]), rows: ['a', 'b', 'c'].map((k, i) => ({key: k, name: k, on: i === 0}))});
  if (box()) { box().rect = {left: 202, right: 386, top: 580, bottom: 732}; box().kids.forEach((b, i) => { b.rect = {left: 206, right: 382, top: 584 + 48 * i, bottom: 632 + 48 * i}; }); }
  return r;
}
const HELD = {id: 7, x: 358, y: 814};
const done = o => console.log(JSON.stringify(Object.assign({open: NP.isOpen(), up: !!box(), picks, hist: hist.length}, o || {})));
"""


def _hand(body):
    return _run(_HARNESS.replace("JS_PATH", json.dumps(str(JS))) + "(async () => {" + body + "})().catch(e => { console.error(e); process.exit(1); });")


def test_open_seats_one_entry_and_refuses_a_second():
    got = _hand("""const a = open(HELD), b = open(HELD); done({a, b, role: box().getAttribute('role'), exp: btn.getAttribute('aria-expanded'),
      rows: box().kids.map(k => [k.getAttribute('role'), k.getAttribute('aria-checked')])});""")
    assert got == {"open": True, "up": True, "picks": [], "hist": 2, "a": True, "b": False, "role": "menu", "exp": "true",
                   "rows": [["menuitemradio", "true"], ["menuitemradio", "false"], ["menuitemradio", "false"]]}


SLIDE = "open(HELD); fire('pointermove', {clientX: 300, clientY: 650}); "


@pytest.mark.parametrize("end", ["pointercancel", "pointerup"])
def test_a_cancelled_slide_picks_nothing(end):
    """짝으로 잰다(이슈 #149) — 같은 밀기가 줄 위에서 끝나면 고르고(양성 대조), 취소되면 아무것도 안 고르고 닫기만 한다. 둘 다 기록 칸은 남지 않는다."""
    got = _hand(SLIDE + f"fire('{end}', {{clientX: 300, clientY: 650}}); await wait(30); done();")
    # 고른 뒤의 일은 기록 칸이 걷힌 뒤에 불린다(그때 기록은 하나)
    assert got == {"open": False, "up": False, "picks": [["b", 1]] if end == "pointerup" else [], "hist": 1}


def test_a_cancelled_hold_without_moving_closes_too():
    assert _hand("open(HELD); fire('pointercancel', {}); await wait(30); done();") == {"open": False, "up": False, "picks": [], "hist": 1}


def test_a_still_release_stays_and_its_click_is_swallowed():
    """떼고 나서 따라온 click 은 막에 떨어진다(실측) — 삼키지 않으면 떼자마자 닫힌다. 그다음 누름은 듣는다."""
    got = _hand("""open(HELD); fire('pointerup', {clientX: 358, clientY: 814});
      const eaten = fire('click', {target: veil()}); await wait(20); const stays = NP.isOpen();
      fire('pointerdown', {target: veil()}); fire('click', {target: veil()}); await wait(20); done({eaten, stays});""")
    assert got == {"eaten": True, "stays": True, "open": False, "up": False, "picks": [], "hist": 1}


def test_a_tap_on_a_row_picks():
    got = _hand("""open(HELD); fire('pointerup', {clientX: 358, clientY: 814}); fire('click', {target: veil()});
      const b = box().kids[2]; fire('pointerdown', {target: b}); fire('click', {target: Object.assign(b, {closest: () => b})}); await wait(20); done();""")
    assert got == {"open": False, "up": False, "picks": [["c", 1]], "hist": 1}


def test_a_slide_released_outside_closes_and_over_the_button_stays():
    assert _hand(SLIDE + "fire('pointermove', {clientX: 40, clientY: 300}); fire('pointerup', {clientX: 40, clientY: 300}); await wait(30); done();")["open"] is False
    got = _hand(SLIDE + "fire('pointermove', {clientX: 350, clientY: 800}); fire('pointerup', {clientX: 350, clientY: 800}); await wait(30); done();")
    assert (got["open"], got["picks"]) == (True, [])


def test_the_device_back_closes_without_another_back():
    assert _hand("open(null); history.back(); await wait(30); done();") == {"open": False, "up": False, "picks": [], "hist": 1}


def test_keys():
    got = _hand("""open(null); const at = () => box().kids.indexOf(document.activeElement), seen = [at()];
      for (const key of ['ArrowDown', 'End', 'ArrowDown', 'ArrowUp', 'Home']) { fire('keydown', {key}); seen.push(at()); }
      fire('keydown', {key: 'Escape'}); await wait(20); done({seen, back: document.activeElement === btn});""")
    assert got == {"seen": [0, 1, 2, 0, 2, 0], "back": True, "open": False, "up": False, "picks": [], "hist": 1}


# ── 팀이 잠근 자리(이슈 #20575, 시안 12절) ──

_LOCKED = """const clicks = [], mk = document.createElement;
  document.createElement = t => { const o = mk(t); o.click = () => clicks.push(o.href); return o; };
  const lock = {text: '팀이 잠갔다 — 설정에서 보기', href: '/settings?at=chat.phone_slot'};
  const lopen = held => NP.open({anchor: btn, label: '고르기', held, pick: k => picks.push([k, hist.length]), lock,
    rows: ['a', 'b', 'c'].map((k, i) => ({key: k, name: k, on: i === 0, off: i !== 0}))});
  const link = () => box().kids[3];
"""


def test_locked_rows_cannot_be_picked_and_the_link_line_stands():
    got = _hand(_LOCKED + """lopen(null); const b = box().kids[1];
      fire('pointerdown', {target: b}); fire('click', {target: Object.assign(b, {closest: () => b})}); await wait(20);
      done({kids: box().kids.map(k => [k.tag, k.className, k.getAttribute('aria-disabled'), k.textContent || null]).slice(0, 4)});""")
    assert got["picks"] == [] and got["open"] is True
    assert got["kids"] == [["button", "on", None, None], ["button", "off", "true", None], ["button", "off", "true", None],
                           ["a", "nplock tlock", None, "팀이 잠갔다 — 설정에서 보기"]]


def test_a_locked_slide_over_an_off_row_picks_nothing_and_over_the_link_follows_it():
    got = _hand(_LOCKED + """lopen(HELD); box().rect = {left: 202, right: 386, top: 536, bottom: 732};
      box().kids.forEach((k, i) => { k.rect = {left: 206, right: 382, top: 584 + 48 * i, bottom: 632 + 48 * i}; });
      fire('pointermove', {clientX: 300, clientY: 650}); fire('pointerup', {clientX: 300, clientY: 650}); await wait(30);
      const stay = NP.isOpen();
      fire('pointerdown', {target: link()});
      fire('pointermove', {clientX: 300, clientY: 700}); fire('pointermove', {clientX: 300, clientY: 790});
      done({stay, link: link().getAttribute('href')});""")
    assert got["stay"] is True and got["picks"] == [] and got["link"] == "/settings?at=chat.phone_slot"


def test_a_click_on_the_link_line_is_left_to_the_browser():
    got = _hand(_LOCKED + """lopen(null); const a = link();
      const stopped = fire('click', {target: a}); await wait(20);
      done({stopped, clicks});""")
    assert got["stopped"] is False and got["picks"] == [] and got["open"] is True


def test_arrow_keys_reach_the_link_line_and_a_slide_release_there_follows_it():
    got = _hand(_LOCKED + """lopen(HELD); box().rect = {left: 202, right: 386, top: 536, bottom: 732};
      box().kids.forEach((k, i) => { k.rect = {left: 206, right: 382, top: 584 + 48 * i, bottom: 632 + 48 * i}; });
      fire('keydown', {key: 'End'}); const at = box().kids.indexOf(document.activeElement);
      fire('pointermove', {clientX: 300, clientY: 650}); fire('pointermove', {clientX: 300, clientY: 584 + 48 * 3 + 10});
      fire('pointerup', {clientX: 300, clientY: 584 + 48 * 3 + 10}); await wait(40);
      done({at, clicks});""")
    assert got["at"] == 3 and got["clicks"] == ["/settings?at=chat.phone_slot"] and got["open"] is False and got["picks"] == []
