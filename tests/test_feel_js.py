"""web/feel.js — 공용 손맛 모듈(`window.esqFeel`, 이슈 #20186 계획 Task 1). 손맛 상수 `K` 한 벌과 Motion 둘레 도우미
(`follow`·`drag`·`hold`·`press`·`cross`·`glide`·`enter`·`leave`)를 잰다. 정본은 `specs/2026-12-09-motion-gestures-20186-design.md` 2.2·2.4.

대역은 셋이다 — 부른 것을 적는 `Motion`(애니메이션은 `stop`·`then` 을 가진 꼴, `drag`·`press` 는 받은 옵션을 적고 걷개를 준다),
`style`·`classList`·`addEventListener` 만 가진 요소, 시계·진동·`matchMedia`. 시계(`setTimeout`·`Date`)와 진동(`navigator`)은
스크립트를 감싼 함수의 인자로 넘긴다 — node 의 진짜 전역을 덮지 않는다(`tests/test_talkdrawer_js.py` 와 같은 꼴). node 가 없으면
건너뛴다."""
import ui
from test_sessionchat_js import _node

_FAKE = r"""
var CALLS = [], VIB = [], TIMERS = [], NOW = {t: 0}, MQ = {still: false, phone: false};
function setTimeout_(f, ms){ TIMERS.push({f: f, at: NOW.t + (ms || 0)}); return TIMERS.length; }
function clearTimeout_(id){ if (id && TIMERS[id - 1]) TIMERS[id - 1].f = null; }
function tick(ms){ NOW.t += ms; TIMERS.forEach(function(x){ if (x.f && x.at <= NOW.t){ var f = x.f; x.f = null; f(); } }); }
var Date_ = {now: function(){ return NOW.t; }};
var navigator_ = {vibrate: function(ms){ VIB.push(ms); return true; }};
function El(){
  var s = this; this.ls = {}; this.cls = {}; this.props = {};
  this.style = {transform: '', transition: '',
    setProperty: function(k, v){ s.props[k] = String(v); }, removeProperty: function(k){ delete s.props[k]; }};
  this.classList = {add: function(c){ s.cls[c] = 1; }, remove: function(c){ delete s.cls[c]; },
                    contains: function(c){ return !!s.cls[c]; }};
}
El.prototype.addEventListener = function(t, f){ (this.ls[t] = this.ls[t] || []).push(f); };
El.prototype.removeEventListener = function(t, f){ var a = this.ls[t] || [], i = a.indexOf(f); if (i >= 0) a.splice(i, 1); };
El.prototype.fire = function(t, e){ e = e || {}; e.type = t; (this.ls[t] || []).slice().forEach(function(f){ f(e); }); };
El.prototype.count = function(){ var n = 0, ls = this.ls; Object.keys(ls).forEach(function(k){ n += ls[k].length; }); return n; };
function MV(v){ var o = {v: v, vel: 0, subs: []};
  o.get = function(){ return o.v; }; o.getVelocity = function(){ return o.vel; };
  o.set = function(x){ o.v = x; o.subs.forEach(function(f){ f(x); }); };
  o.on = function(ev, f){ if (ev === 'change') o.subs.push(f); return function(){}; };
  return o; }
var FakeMotion = {
  motionValue: function(v){ CALLS.push(['motionValue', v]); return MV(v); },
  animate: function(a, b, c){ var an = {stops: 0, cbs: [], args: [a, b, c]};
    an.stop = function(){ an.stops++; }; an.then = function(f, g){ an.cbs.push(f); return an; };
    an.finish = function(){ an.cbs.forEach(function(f){ f(); }); };
    CALLS.push(['animate', a, b, c]); FakeMotion.last = an; return an; },
  drag: function(el, o){ CALLS.push(['drag', o]); FakeMotion.dragOpts = o; FakeMotion.undrag = 0;
    if (FakeMotion.wipe) el.style.transform = '';     /* 진짜 Motion 은 묶을 때 요소의 inline transform 을 지운다(2026-12-09 실측) */
    return function(){ FakeMotion.undrag++; }; },
  press: function(el, fn, o){ CALLS.push(['press', o]); FakeMotion.pressFn = fn; FakeMotion.unpress = 0;
    return function(){ FakeMotion.unpress++; }; }
};
var window = {matchMedia: function(q){ return {matches: (/reduce/.test(q) && MQ.still) || (/coarse/.test(q) && MQ.phone)}; }};
"""


def _run(body, motion=True):
    """대역 위에 feel.js 를 싣고 `body` 를 돌린다 — 마지막 `console.log` JSON 을 돌려준다."""
    js = (_FAKE + ("window.Motion = FakeMotion;\n" if motion else "")
          + "(function(setTimeout, clearTimeout, Date, navigator){\n" + ui.FEEL_JS + "\n"
          + "var F_ = window.esqFeel;\n" + body + "\n})(setTimeout_, clearTimeout_, Date_, navigator_);\n")
    return _node(js)


# ── 상수와 싣기 ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_k_values_are_the_spec_values():
    k = _run("console.log(JSON.stringify(F_.K));")
    assert k == {"swipe": 0.5, "flingV": 120, "flingMin": 60, "slop": 8, "edge": 20, "pull": 80, "resist": 0.5,
                 "close": 0.25, "full": 24, "hold": 500, "buzz": 10, "buzzBack": 5, "undo": 10000, "again": 600,
                 "dur": 300, "sheetDur": 220, "eat": 450, "eatLong": 1000, "pending": 5000, "note": 4000,
                 "shot": 5000, "leave": 160, "findWait": 200, "findLand": 0.33,
                 "skyFly": 700, "skyGrow": 300, "skyPulse": 600, "skyLoop": 900,   # 이슈 스카이라인(#20328 판 2·3, 시안 R4.8)
                 "skyPeek": 5000, "skyShift": 60000, "mkMin": 8, "mkStep": 8, "noteAct": 10000,
                 "askSettle": 250, "askGap": 36, "askLate": 4000, "askMark": 1500, "askFling": 0.28,   # 여기서 묻기(#20628 시안 11절)
                 "sendAgain": [800, 2500], "sendShot": 180000, "sendPut": 60000,   # 사진 올리기(#20792)
                 "tkCount": 1200, "tkPlus": 2600, "tkBar": 600, "tkEase": [0.05, 0.7, 0.1, 1],   # 진행 중 줄의 새 출력(#20699)
                 "breaths": 3, "breath": 2000, "breathGap": 600000, "cool": 30000, "loadLen": 600,   # ＋ 단추 부하(#20679 설계 8절)
                 "gkMove": 300, "gkMouse": 3, "gkDbl": 300, "gkDblNear": 28, "gkFling": 325, "gkFlingMin": 0.08, "gkFlingMax": 4,
                 "gkEdge": 0.35, "gkZoomEdge": 0.3, "gkGlide": 55, "gkBusy": 250,   # 이슈 그림(#20806)
                 "micShow": 200, "micOut": 80, "micLock": 70,   # 대화 마이크를 누르고 있기(#20870)
                 "pairSeen": 3000, "pairLand": 16, "pairTop": 8, "pairNear": 0.5, "pairTall": 0.4,   # 흐름 끝의 내 글과 답(#20883)
                 "spring": {"stiffness": 420, "ratio": 0.92, "restDelta": 0.5, "restSpeed": 4},
                 "sheet": {"stiffness": 380, "ratio": 0.92}, "pop": {"stiffness": 520, "damping": 30}}


def test_loads_in_bare_window():
    """실릴 때 `document`·`matchMedia`·`Motion` 을 건드리지 않는다 — `window` 만 있는 node 에서도 선다."""
    r = _node("var window = {};\n" + ui.FEEL_JS + "\nconsole.log(JSON.stringify([window.esqFeel.K.hold,"
              " window.esqFeel.still(), window.esqFeel.phone()]));")
    assert r == [500, False, False]


def test_still_is_read_per_call():
    r = _run("var a = F_.still(), b = F_.phone(); MQ.still = true; MQ.phone = true; var c = F_.still(), d = F_.phone();"
             " MQ.still = false; console.log(JSON.stringify([a, b, c, d, F_.still()]));")
    assert r == [False, False, True, True, False]


def test_buzz_defaults_and_swallows():
    r = _run("F_.buzz(); F_.buzz(5); navigator.vibrate = function(){ throw new Error('x'); }; F_.buzz();"
             " console.log(JSON.stringify(VIB));")
    assert r == [10, 5]


# ── follow ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_follow_is_one_per_element_and_writes_transform():
    r = _run("var el = new El(), F = F_.follow(el, 'x'); F.set(-40); var y = new El(), G = F_.follow(y, 'y'); G.set(12);"
             " console.log(JSON.stringify([F === F_.follow(el, 'x'), el.style.transform, y.style.transform, F.get(),"
             " !!F.mv]));")
    assert r == [True, "translateX(-40px)", "translateY(12px)", -40, True]


def test_follow_to_uses_spring_with_velocity():
    """놓은 속도를 이어받는 스프링. 값(`F.mv`) 자체가 아니라 지금 자리에서 끝자리까지의 수를 굴려 `onUpdate` 로 값에 넣는다 —
    Motion `drag()` 는 누르는 순간(탭 포함) 제 값에 걸린 애니메이션을 멈춰, 값을 직접 굴리면 탭 한 번에 행이 도중에 선다
    (2026-12-09 실측, 계획 이탈 — 보고서)."""
    r = _run("var el = new El(), F = F_.follow(el, 'x'); F.set(-120); var p = F.to(0, {velocity: 900});"
             " var c = CALLS.filter(function(x){ return x[0] === 'animate'; })[0]; c[3].onUpdate(-60);"
             " console.log(JSON.stringify([c[1], c[2], c[3], typeof p.then, F.get(), F.mv.get(), el.style.transform]));")
    assert r[0] == -120 and r[1] == 0 and r[3] == "function"
    o = r[2]
    assert o["type"] == "spring" and o["velocity"] == 900 and o["stiffness"] == 420
    assert abs(o["damping"] - 2 * 420 ** 0.5 * 0.92) < 1e-9 and round(o["damping"], 1) == 37.7
    assert (o["restDelta"], o["restSpeed"]) == (0.5, 4)
    assert r[4:] == [-60, -60, "translateX(-60px)"]           # 굴린 수가 값과 transform 으로 간다


def test_follow_to_takes_another_spring():
    """`spring` 을 주면 그 단단함·감쇠(`ratio` 에서 짓는다) — 시트는 `K.sheet`, `damping` 이 있으면 그대로."""
    r = _run("var el = new El(), F = F_.follow(el, 'y'); F.to(300, {velocity: -50, spring: F_.K.sheet});"
             " var a = FakeMotion.last.args[2]; F.to(0, {spring: {stiffness: 100, damping: 7}});"
             " console.log(JSON.stringify([a, FakeMotion.last.args[2]]));")
    assert r[0]["stiffness"] == 380 and abs(r[0]["damping"] - 2 * 380 ** 0.5 * 0.92) < 1e-9 and r[0]["velocity"] == -50
    assert (r[1]["stiffness"], r[1]["damping"]) == (100, 7)


def test_follow_to_resolves_when_spring_finishes():
    r = _run("var el = new El(), F = F_.follow(el, 'x'), got = [];"
             " F.to(50, {velocity: 0}).then(function(){ got.push('done'); }); FakeMotion.last.finish();"
             " Promise.resolve().then(function(){ console.log(JSON.stringify(got)); });")
    assert r == ["done"]


def test_follow_to_promise_says_whether_it_arrived():
    """끝자리에 닿으면 true, `F.stop()`·다음 `F.to()` 가 끊으면 false — 끊긴 스프링 뒤에 실행·숨김을 하지 않게."""
    r = _run("var el = new El(), F = F_.follow(el, 'x'), got = {};"
             " F.to(0).then(function(v){ got.reach = v; }); FakeMotion.last.finish();"
             " F.to(-50).then(function(v){ got.stopped = v; }); F.stop();"
             " F.to(-90).then(function(v){ got.replaced = v; }); var a = FakeMotion.last;"
             " F.to(0).then(function(v){ got.last = v; }); a.finish(); FakeMotion.last.finish();"
             " setTimeout(function(){}, 0); Promise.resolve().then(function(){ return 0; }).then(function(){"
             " console.log(JSON.stringify(got)); });")
    assert r == {"reach": True, "stopped": False, "replaced": False, "last": True}


def test_follow_stop_mid_css_transition_moves_a_late_motion_value_too():
    """대체 전환 도중 Motion 이 오고 다시 잡으면, 값(mv)도 전환이 멈춘 자리로 — `get()` 이 끝자리에 남지 않는다."""
    r = _run("var el = new El(), F = F_.follow(el, 'y'); F.set(200); F.to(0);"
             " window.Motion = FakeMotion; window.getComputedStyle = function(){ return {transform: 'matrix(1, 0, 0, 1, 0, 120)'}; };"
             " var s = F.stop();"
             " console.log(JSON.stringify([s.at, F.get(), F.mv.get(), el.style.transform, el.style.transition]));", motion=False)
    assert r == [120, 120, 120, "translateY(120px)", ""]


def test_follow_to_is_instant_when_still():
    r = _run("MQ.still = true; var el = new El(), F = F_.follow(el, 'x'), got = []; F.set(-80);"
             " F.to(0, {velocity: 900}).then(function(){ got.push('done'); });"
             " Promise.resolve().then(function(){ console.log(JSON.stringify([got, F.get(), el.style.transform,"
             " CALLS.filter(function(x){ return x[0] === 'animate'; }).length])); });")
    assert r == [["done"], 0, "translateX(0px)", 0]


def test_follow_regrab_stops_and_keeps_place():
    r = _run("var el = new El(), F = F_.follow(el, 'x'), got = []; F.to(-300, {velocity: -600});"
             " var an = FakeMotion.last; F.mv.set(-140); F.mv.vel = -420;"
             " var s = F.stop(); var s2 = F.stop();"
             " console.log(JSON.stringify([s, an.stops, s2, F.get(), el.style.transform]));")
    assert r[0] == {"at": -140, "v": -420}
    assert r[1] == 1                                 # 도는 애니메이션의 stop 은 한 번
    assert r[2]["at"] == -140                        # 두 번째 stop 은 그 자리 그대로(멈출 것이 없다)
    assert r[3] == -140 and r[4] == "translateX(-140px)"


def test_follow_without_motion_uses_css_transition():
    r = _run("var el = new El(), F = F_.follow(el, 'y'), got = []; F.set(200); var mv = F.mv;"
             " F.to(0).then(function(){ got.push('done'); }); var mid = [el.style.transition, el.style.transform];"
             " tick(299); var early = got.length; tick(1);"
             " Promise.resolve().then(function(){ console.log(JSON.stringify([mv, mid, early, got, el.style.transition,"
             " F.get()])); });", motion=False)
    assert r[0] is None
    assert r[1] == ["transform 300ms cubic-bezier(0.2,0,0,1)", "translateY(0px)"]
    assert r[2] == 0 and r[3] == ["done"] and r[4] == "" and r[5] == 0


def test_follow_picks_up_motion_when_it_arrives_later():
    """Motion 은 `defer` 로 실린다 — 엔진이 `follow` 를 먼저 불러도 Motion 이 온 뒤 손짓부터 그 값을 쓴다."""
    r = _run("var el = new El(), F = F_.follow(el, 'x'); F.set(-30); var before = F.mv;"
             " window.Motion = FakeMotion; var after = F.mv; F.set(-10);"
             " console.log(JSON.stringify([before, !!after, after && after.get(), el.style.transform]));", motion=False)
    assert r == [None, True, -10, "translateX(-10px)"]


# ── drag ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_drag_uses_motion_drag_with_limits():
    r = _run("var el = new El(), F = F_.follow(el, 'x'), got = [];"
             " var un = F_.drag(el, {axis: 'x', follow: F, min: -50, max: 0,"
             "  onStart: function(){ got.push('start'); }, onMove: function(o){ got.push(['move', o]); },"
             "  onEnd: function(o, v){ got.push(['end', o, v]); }});"
             " var o = FakeMotion.dragOpts; o.onStart({}, {}); o.onMove({}, {offset: {x: -20, y: 3}});"
             " o.onEnd({}, {offset: {x: -70, y: 0}, velocity: {x: -800, y: 0}}); un(); un();"
             " console.log(JSON.stringify([o.axis, o.momentum, o.elastic, o.constraints, o.x === F.mv, 'y' in o,"
             " got, FakeMotion.undrag]));")
    assert r[0:4] == ["x", False, 0, {"left": -50, "right": 0}]
    assert r[4] is True and r[5] is False
    assert r[6] == ["start", ["move", -20], ["end", -70, -800]]
    assert r[7] == 1                                 # 걷개는 두 번 불러도 한 번


def test_drag_motion_routes_pointercancel_to_on_cancel():
    """Motion 은 pointercancel(브라우저가 스크롤로 가져감)도 onEnd 로 낸다 — 엔진이 onEnd 에서 실행하므로 묶인 손짓의
    취소는 `onCancel` 로 가고 뒤따르는 onEnd 는 삼킨다. 다음 손짓은 다시 onEnd 를 받는다."""
    r = _run("var el = new El(), F = F_.follow(el, 'x'), got = [];"
             " var un = F_.drag(el, {axis: 'x', follow: F, onStart: function(){ got.push('start'); },"
             "  onEnd: function(o, v){ got.push(['end', o, v]); }, onCancel: function(){ got.push('cancel'); }});"
             " var o = FakeMotion.dragOpts;"
             " el.fire('pointercancel', {pointerId: 1}); var early = got.slice();"            # 시작 전 취소 — 아무것도
             + "el.fire('pointerdown', {clientX: 100, clientY: 50, pointerId: 1, isPrimary: true});"
             " o.onStart({}, {}); el.fire('pointercancel', {pointerId: 1});"
             " o.onEnd({}, {offset: {x: -90}, velocity: {x: -700}});"                         # Motion 이 낸 onEnd — 삼킨다
             " el.fire('pointerdown', {clientX: 100, clientY: 50, pointerId: 2, isPrimary: true});"
             " o.onStart({}, {}); o.onEnd({}, {offset: {x: -30}, velocity: {x: -200}});"
             " un(); var left = el.count();"
             " console.log(JSON.stringify([early, got, left]));")
    assert r[0] == []
    assert r[1] == ["start", "cancel", "start", ["end", -30, -200]]
    assert r[2] == 0                                 # 걷개가 취소 귀도 걷는다


def test_drag_motion_ignores_a_second_pointer_mid_drag():
    """Motion 의 끌기는 두 번째 손가락(비 primary)·마우스 오른쪽 단추를 무시한다 — 그 누름이 손짓 상태를 지우면 onEnd·onCancel
    둘 다 안 와 행이 도중에 선다. 그래서 그런 누름은 손짓 상태(시작 여부·포인터 id)를 건드리지 않는다."""
    r = _run("var el = new El(), F = F_.follow(el, 'x'), got = [];"
             " F_.drag(el, {axis: 'x', follow: F, onMove: function(o){ got.push(['move', o]); },"
             "  onEnd: function(o, v){ got.push(['end', o, v]); }, onCancel: function(){ got.push('cancel'); }});"
             " var o = FakeMotion.dragOpts;"
             " el.fire('pointerdown', {clientX: 100, clientY: 50, pointerId: 1, isPrimary: true, button: 0}); o.onStart({}, {});"
             " el.fire('pointerdown', {clientX: 200, clientY: 60, pointerId: 2, isPrimary: false, button: 0});"
             " el.fire('pointerdown', {clientX: 200, clientY: 60, pointerId: 3, isPrimary: true, button: 2});"
             " o.onMove({}, {offset: {x: -40}}); o.onEnd({}, {offset: {x: -60}, velocity: {x: -500}});"
             # 둘째 손짓: 같은 일이 있은 뒤 원래 포인터의 취소는 여전히 onCancel
             " el.fire('pointerdown', {clientX: 100, clientY: 50, pointerId: 4, isPrimary: true, button: 0}); o.onStart({}, {});"
             " el.fire('pointerdown', {clientX: 200, clientY: 60, pointerId: 5, isPrimary: false, button: 0});"
             " el.fire('pointercancel', {pointerId: 4}); o.onEnd({}, {offset: {x: -90}, velocity: {x: -700}});"
             " console.log(JSON.stringify(got));")
    assert r == [["move", -40], ["end", -60, -500], "cancel"]


def test_drag_bind_keeps_the_inline_transform():
    """진짜 Motion `drag()` 는 묶는 순간 요소의 inline transform 을 지운다(2026-12-09 정적 쪽 실측 — `translateX(-40px)` → "").
    되돌아가던 행을 누르면 그 자리에 잡혀야 하는데(다시 잡기) 0 으로 튀었다가 떼면 되튄다(#20186 Task 9 M3). 묶기 전 글을
    떠 두고 묶은 바로 뒤 돌려놓는다 — 따라가는 값이 다른 요소의 것(행 밀기 그림자)이어도, 제 것(검색 창 목록)이어도."""
    r = _run("FakeMotion.wipe = true;"
             " var row = new El(), ghost = new El(), P = F_.follow(ghost, 'x'), R = F_.follow(row, 'x');"
             " R.set(-45.9); P.set(-45.9); var un = F_.drag(row, {axis: 'x', follow: P}); var a = row.style.transform;"
             " un(); var L = new El(), FL = F_.follow(L, 'x'); FL.set(120); F_.drag(L, {axis: 'x', follow: FL}); var b = L.style.transform;"
             " FakeMotion.dragOpts.x.set(80); var c = L.style.transform;"
             " var bare = new El(); F_.drag(bare, {axis: 'y', follow: F_.follow(new El(), 'y')}); var d = bare.style.transform;"
             " console.log(JSON.stringify([a, b, c, d]));")
    assert r == ["translateX(-45.9px)", "translateX(120px)", "translateX(80px)", ""]


def test_drag_y_constraints_and_no_limits():
    r = _run("var el = new El(), F = F_.follow(el, 'y'); F_.drag(el, {axis: 'y', follow: F, min: 0});"
             " var a = FakeMotion.dragOpts; F_.drag(el, {axis: 'y', follow: F}); var b = FakeMotion.dragOpts;"
             " console.log(JSON.stringify([a.constraints, a.y === F.mv, 'constraints' in b]));")
    assert r == [{"top": 0}, True, False]


def test_drag_start_stops_a_running_spring():
    """다시 잡기 — 끌기가 시작되는 순간 도는 스프링을 멈춘다(그 자리에서 손가락을 따라간다). 누름만으로는 멈추지 않는다 —
    탭이 되돌아가는 행을 도중에 세우면 끌기가 안 일어나 `onEnd` 도 없어 행이 그 자리에 남는다."""
    r = _run("var el = new El(), F = F_.follow(el, 'x'), got = []; F.to(-300, {velocity: -600}); var an = FakeMotion.last;"
             " F_.drag(el, {axis: 'x', follow: F, onStart: function(){ got.push(an.stops); }});"
             " el.fire('pointerdown', {clientX: 10, clientY: 0, isPrimary: true}); var tap = an.stops;"
             " FakeMotion.dragOpts.onStart({}, {});"
             " console.log(JSON.stringify([tap, an.stops, got]));")
    assert r == [0, 1, [1]]                          # 누름 0, 시작에서 1 — 부르는 쪽 onStart 보다 먼저


_DOWN = "el.fire('pointerdown', {clientX: 100, clientY: 50, pointerId: 1, isPrimary: true});"


def test_drag_fallback_follows_and_reports_recent_velocity():
    r = _run("var el = new El(), F = F_.follow(el, 'x'), got = [];"
             " F_.drag(el, {axis: 'x', follow: F, min: -200, max: 0,"
             "  onStart: function(){ got.push('start'); }, onMove: function(o){ got.push(['move', o]); },"
             "  onEnd: function(o, v){ got.push(['end', o, Math.round(v)]); }});"
             + _DOWN +
             " tick(10); el.fire('pointermove', {clientX: 98, clientY: 50, pointerId: 1});"   # 2px — 시작 안 됨
             " var early = got.length;"
             " tick(10); el.fire('pointermove', {clientX: 60, clientY: 52, pointerId: 1});"   # 40px — 시작
             " tick(400); el.fire('pointermove', {clientX: 40, clientY: 52, pointerId: 1});"  # 오래전 표본(평균을 끌어내릴 값)
             " tick(450); el.fire('pointermove', {clientX: 20, clientY: 52, pointerId: 1});"  # 마지막 100ms 안 둘
             " tick(50); el.fire('pointermove', {clientX: -40, clientY: 52, pointerId: 1});"
             " var at = [F.get(), el.style.transform];"
             " tick(10); el.fire('pointerup', {clientX: -40, clientY: 52, pointerId: 1});"
             " console.log(JSON.stringify([early, got, at]));", motion=False)
    assert r[0] == 0
    got = r[1]
    assert got.count("start") == 1 and got[0] == "start"
    assert ["move", -40] in got and ["move", -140] in got
    # 마지막 100ms 안 표본 둘(-80 @t=870, -140 @t=920) → -60px/0.05s = -1200px/s. 누른 때부터 평균(-140/0.93s ≈ -151)이 아니다
    assert got[-1] == ["end", -140, -1200]
    assert r[2] == [-140, "translateX(-140px)"]


def test_drag_fallback_clamps_to_limits_and_cancel():
    r = _run("var el = new El(), F = F_.follow(el, 'x'), got = [];"
             " F_.drag(el, {axis: 'x', follow: F, min: -50, max: 0, onStart: function(){ got.push('start'); },"
             "  onEnd: function(o, v){ got.push(['end', o]); }, onCancel: function(){ got.push('cancel'); }});"
             + _DOWN +
             " el.fire('pointermove', {clientX: 20, clientY: 50, pointerId: 1}); var a = F.get();"
             " el.fire('pointermove', {clientX: 160, clientY: 50, pointerId: 1}); var b = F.get();"
             " el.fire('pointercancel', {pointerId: 1});"
             " console.log(JSON.stringify([a, b, got]));", motion=False)
    assert r == [-50, 0, ["start", "cancel"]]


def test_drag_fallback_cancel_never_ends():
    """대체 경로도 같다 — `onCancel` 이 없어도 pointercancel 은 onEnd 로 가지 않는다."""
    r = _run("var el = new El(), F = F_.follow(el, 'x'), got = [];"
             " F_.drag(el, {axis: 'x', follow: F, onEnd: function(o){ got.push(['end', o]); }});"
             + _DOWN + " el.fire('pointermove', {clientX: 40, clientY: 50, pointerId: 1}); el.fire('pointercancel', {pointerId: 1});"
             " el.fire('pointerup', {pointerId: 1}); console.log(JSON.stringify(got));", motion=False)
    assert r == []


def test_drag_fallback_unbind_twice_is_safe():
    r = _run("var el = new El(), F = F_.follow(el, 'x'), got = [];"
             " var un = F_.drag(el, {axis: 'x', follow: F, onStart: function(){ got.push('start'); }});"
             " var bound = el.count(); un(); un();"
             + _DOWN + " el.fire('pointermove', {clientX: 20, clientY: 50, pointerId: 1});"
             " console.log(JSON.stringify([bound > 0, el.count(), got]));", motion=False)
    assert r == [True, 0, []]



def test_drag_gate_holds_the_follow_until_open():
    """`gate` — 부르는 쪽 방향 판정(첫 `K.slop`)이 끝나기 전에는 따라가는 값이 끌기 시작 자리에 머문다(task-6 리뷰 Minor 2: 세로
    끌기에 목록이 3px 부터 옆으로 밀렸다). 판정에 쓰는 offset(`onMove`·`onEnd`)은 그대로 간다. 문이 열리면 손가락 거리 전부를
    따라간다(옛 `lock === 'x'` 뒤 `translateX(mx)` 와 같다). Motion 경로는 Motion 에 따로 지은 값을 넘긴다 — Motion 은 우리 onStart
    보다 먼저 첫 움직임을 값에 쓰고 되돌려도 다음 움직임에 다시 써서(진짜 터치 실측), 따라가는 값을 넘기면 문이 새어 1~2px 밀렸다."""
    r = _run("var el = new El(), F = F_.follow(el, 'x'), open = false, got = []; F.set(-30);"
             " F_.drag(el, {axis: 'x', follow: F, min: -40, gate: function(){ return open; }, onMove: function(o){ got.push(o); }});"
             " var o = FakeMotion.dragOpts, own = o.x !== F.mv && !!o.x;"
             " o.x.set(-2); o.onStart({}, {}); o.x.set(-5); o.onMove({}, {offset: {x: -5, y: 9}}); var a = [F.get(), el.style.transform];"
             " open = true; o.onMove({}, {offset: {x: -8, y: 9}}); var b = [F.get(), el.style.transform];"
             " o.onMove({}, {offset: {x: -25, y: 9}}); var c = F.get();"
             " console.log(JSON.stringify([own, a, b, c, got]));")
    assert r == [True, [-30, "translateX(-30px)"], [-38, "translateX(-38px)"], -40, [-5, -8, -25]]
    r = _run("var el = new El(), F = F_.follow(el, 'x'), open = false, got = [];"
             " F_.drag(el, {axis: 'x', follow: F, gate: function(){ return open; }, onMove: function(o){ got.push(o); }});"
             + _DOWN + " el.fire('pointermove', {clientX: 95, clientY: 54, pointerId: 1}); var a = [F.get(), el.style.transform];"
             " open = true; el.fire('pointermove', {clientX: 88, clientY: 54, pointerId: 1}); var b = F.get();"
             " console.log(JSON.stringify([a, b, got]));", motion=False)
    assert r == [[0, ""], -12, [-5, -12]]


# ── hold · press ───────────────────────────────────────────────────────────────────────────────────────────────

def test_hold_cancel_rewinds_and_does_not_fire():
    r = _run("var el = new El(), H = F_.hold(el, 500); var a = FakeMotion.last.args;"
             " a[2].onUpdate(0.4); var mid = [el.props['--hold'], el.cls.holding];"
             " H.cancel(); var b = FakeMotion.last.args; var during = !!el.cls.holding;"
             " b[2].onUpdate(0.1); b[2].onComplete();"
             " console.log(JSON.stringify([a[0], a[1], a[2].duration, a[2].ease, mid, b[0], b[1], b[2].type,"
             " b[2].stiffness, during, !!el.cls.holding, el.props['--hold']]));")
    assert r[0:4] == [0, 1, 0.5, "linear"]               # 곧은 곡선 0→1, 500ms
    assert r[4] == ["0.4", 1]
    assert r[5:9] == [0.4, 0, "spring", 420]             # 그 자리(0.4)에서 0 으로 되감는 스프링
    assert r[9] is True and r[10] is False and r[11] == "0"


def test_hold_end_clears_at_once():
    r = _run("var el = new El(), H = F_.hold(el); var an = FakeMotion.last; an.args[2].onUpdate(1); H.end();"
             " console.log(JSON.stringify([an.args[2].duration, an.stops, !!el.cls.holding, el.props['--hold']]));")
    assert r == [0.5, 1, False, "0"]


def test_hold_when_still_only_marks_class():
    r = _run("MQ.still = true; var el = new El(), H = F_.hold(el, 500); var a = [!!el.cls.holding, '--hold' in el.props,"
             " CALLS.length]; H.cancel(); console.log(JSON.stringify([a, !!el.cls.holding, '--hold' in el.props,"
             " CALLS.length]));")
    assert r == [[True, False, 0], False, False, 0]


def test_hold_without_motion_ticks_the_same_clock():
    r = _run("var el = new El(), H = F_.hold(el, 500); tick(250); var mid = +el.props['--hold']; H.cancel();"
             " console.log(JSON.stringify([mid, !!el.cls.holding, el.props['--hold']]));", motion=False)
    assert 0.4 <= r[0] <= 0.6 and r[1] is False and r[2] == "0"


def test_press_maps_to_motion_press_hold_seconds():
    r = _run("var el = new El(), got = [];"
             " var un = F_.press(el, {onStart: function(){ got.push('start'); }, onFire: function(){ got.push('fire'); },"
             "  onCancel: function(){ got.push('cancel'); }});"
             " var opt = CALLS.filter(function(x){ return x[0] === 'press'; })[0][1];"
             " var h = FakeMotion.pressFn(el, {}); h.onHold(0.3); var mid = [el.props['--hold'], !!el.cls.holding];"
             " h.onActive(); var fired = [!!el.cls.holding]; h.onComplete({}, {success: true});"
             " var h2 = FakeMotion.pressFn(el, {}); h2.onHold(0.5); h2.onComplete({}, {success: false});"
             " un(); un();"
             " console.log(JSON.stringify([opt, got, mid, fired, FakeMotion.unpress]));")
    assert r[0] == {"hold": 0.5}
    assert r[1] == ["start", "fire", "start", "cancel"]
    assert r[2] == ["0.3", True] and r[3] == [False]
    assert r[4] == 1


def test_press_again_while_rewinding_keeps_the_new_progress():
    """앞 누름의 되감기 스프링이 도는 동안 다시 누르면 — 앞 되감기의 진행·끝(`fin`)이 새 누름의 `holding`·`--hold` 를
    지우지 않는다(요소마다 진행 상태 하나)."""
    r = _run("var el = new El(), got = [];"
             " F_.press(el, {onCancel: function(){ got.push('cancel'); }});"
             " var h = FakeMotion.pressFn(el, {}); h.onHold(0.6); h.onComplete({}, {success: false}); var old = FakeMotion.last;"
             " var h2 = FakeMotion.pressFn(el, {}); h2.onHold(0.3);"
             " old.args[2].onUpdate(0.2); old.args[2].onComplete();"
             " console.log(JSON.stringify([old.args[0], old.stops, !!el.cls.holding, el.props['--hold'], got]));")
    assert r[0] == 0.6 and r[1] == 1                 # 앞 되감기는 0.6 에서 시작했고 새 누름이 멈췄다
    assert r[2] is True and r[3] == "0.3" and r[4] == ["cancel"]


def test_hold_stale_handle_does_nothing():
    r = _run("var el = new El(), A = F_.hold(el, 500); var B = F_.hold(el, 500); FakeMotion.last.args[2].onUpdate(0.5);"
             " A.cancel(); A.end(); console.log(JSON.stringify([!!el.cls.holding, el.props['--hold']]));")
    assert r == [True, "0.5"]


def test_press_motion_path_cancels_past_8px_inside_motion():
    """Motion 경로의 움직임 취소는 Motion `press` 가 한다 — `hold` 를 준 누름은 창 `pointermove` 를 듣고 누른 점에서 직선
    8px(`Math.hypot` > 8) 넘게 움직이면 그 누름을 `onComplete(e, {success: false})` 로 끝낸다(feel 은 되감고 `onCancel`, 발동 없음 —
    `test_press_maps_to_motion_press_hold_seconds`). 대체 경로의 `K.slop` 과 같은 값이라 feel.js 는 따로 재지 않는다. 진짜 브라우저
    실측(2026-12-09, CDP 터치): 12·20px 는 취소, 5px·대각 7.1px 는 발동. Motion 을 갈아 끼우면 이 그물이 먼저 갈린다."""
    import os
    with open(os.path.join(os.path.dirname(ui.__file__), "web", "vendor", "motion.js"), encoding="utf-8") as f:
        mo = f.read()
    assert "Ou=(t,e,n)=>Math.hypot(t.clientX-e.clientX,t.clientY-e.clientY)>n" in mo
    assert "D=e=>{Uc(e)&&((c||!x)&&Ou(t,e,8)||o>1&&su())&&V(e)}" in mo          # 발동 전(`!x`) 8px 넘으면 취소
    assert '(y||o>1)&&window.addEventListener("pointermove",D,M)' in mo            # hold 누름이면 움직임을 듣는다
    assert _run("console.log(JSON.stringify(F_.K.slop));") == 8


def test_press_ms_is_passed_in_seconds():
    r = _run("var el = new El(); F_.press(el, {ms: 800}); console.log(JSON.stringify(CALLS[CALLS.length - 1][1]));")
    assert r == {"hold": 0.8}


def test_press_fallback_fires_on_timer():
    r = _run("var el = new El(), got = [];"
             " F_.press(el, {onStart: function(){ got.push('start'); }, onFire: function(){ got.push('fire'); },"
             "  onCancel: function(){ got.push('cancel'); }});"
             + _DOWN + " tick(499); var early = got.slice(); tick(1); var at = got.slice();"
             " el.fire('pointerup', {pointerId: 1});"
             " console.log(JSON.stringify([early, at, got, !!el.cls.holding]));", motion=False)
    assert r == [["start"], ["start", "fire"], ["start", "fire"], False]


def test_press_fallback_cancels_past_8px():
    r = _run("var el = new El(), got = [];"
             " var un = F_.press(el, {onStart: function(){ got.push('start'); }, onFire: function(){ got.push('fire'); },"
             "  onCancel: function(){ got.push('cancel'); }});"
             + _DOWN + " tick(100); el.fire('pointermove', {clientX: 106, clientY: 55, pointerId: 1});"   # 7.8px — 남는다
             " var still = got.slice(); el.fire('pointermove', {clientX: 109, clientY: 50, pointerId: 1});"  # 9px — 취소
             " tick(600); un(); un();"
             " console.log(JSON.stringify([still, got, !!el.cls.holding, el.count()]));", motion=False)
    assert r == [["start"], ["start", "cancel"], False, 0]


def test_press_fallback_cancels_on_early_release():
    r = _run("var el = new El(), got = [];"
             " F_.press(el, {onFire: function(){ got.push('fire'); }, onCancel: function(){ got.push('cancel'); }});"
             + _DOWN + " tick(200); el.fire('pointerup', {pointerId: 1}); tick(600);"
             " console.log(JSON.stringify(got));", motion=False)
    assert r == ["cancel"]


# ── glide — transform 이 아닌 수 하나(띠 높이·표시 거리)를 스프링으로(이슈 #20186 Task 2) ─────────────────────────────

def test_glide_springs_a_number_and_says_whether_it_arrived():
    """`glide(from, to, onUpdate)` 는 `K.spring`(px 눈금 멈춤 문턱)으로 수를 굴려 `onUpdate` 에 넘긴다. Promise 는 닿으면 true,
    `stop()` 이 끊으면 false 이고 끊긴 뒤의 `onUpdate` 는 버린다."""
    r = _run("var got = [], seen = []; var g = F_.glide(120, 0, function(v){ seen.push(v); });"
             " var a = FakeMotion.last; a.args[2].onUpdate(60); a.finish(); g.then(function(v){ got.push(v); });"
             " var h = F_.glide(40, 0, function(v){ seen.push(v); }); var b = FakeMotion.last; h.stop(); h.stop();"
             " b.args[2].onUpdate(20); b.finish(); h.then(function(v){ got.push(v); });"
             " Promise.resolve().then(function(){ return 0; }).then(function(){"
             " console.log(JSON.stringify([a.args[0], a.args[1], a.args[2], seen, got, b.stops])); });")
    assert (r[0], r[1]) == (120, 0)
    o = r[2]
    assert o["type"] == "spring" and o["stiffness"] == 420 and abs(o["damping"] - 2 * 420 ** 0.5 * 0.92) < 1e-9
    assert (o["restDelta"], o["restSpeed"]) == (0.5, 4) and "velocity" not in o
    assert r[3] == [60] and r[4] == [True, False] and r[5] == 1


def test_glide_takes_a_time_and_a_curve():
    """세어 올리기처럼 끝이 튀면 안 되는 수는 스프링이 아니라 시간과 곡선으로 굴린다."""
    r = _run("F_.glide(10, 20, function(){}, {ms: 1200, ease: [0.05, 0.7, 0.1, 1]}); var o = CALLS[0][3];"
             " console.log(JSON.stringify([CALLS[0][1], CALLS[0][2], o.duration, o.ease, o.type === undefined]));")
    assert r == [10, 20, 1.2, [0.05, 0.7, 0.1, 1], True]


def test_play_runs_keyframes_and_is_silent_when_still():
    r = _run("var el = new El(), n = []; F_.play(el, {scaleY: [0.3, 1.25, 1]}, {duration: 0.6}); n.push(CALLS.length);"
             " MQ.still = true; F_.play(el, {scaleY: [0.3, 1.25, 1]}, {duration: 0.6}); n.push(CALLS.length);"
             " console.log(JSON.stringify([n, CALLS[0][2]]));")
    assert r == [[1, 1], {"scaleY": [0.3, 1.25, 1]}]


def test_glide_is_instant_when_still_or_without_motion():
    """움직임 줄이기·Motion 없음이면 끝값 한 번을 넘기고 바로 true — 지금(바로 걷기)과 같은 꼴로 물러선다."""
    r = _run("MQ.still = true; var seen = [], got = []; F_.glide(90, 0, function(v){ seen.push(v); }).then(function(v){ got.push(v); });"
             " Promise.resolve().then(function(){ console.log(JSON.stringify([seen, got, CALLS.length])); });")
    assert r == [[0], [True], 0]
    r = _run("var seen = [], got = []; F_.glide(90, 0, function(v){ seen.push(v); }).then(function(v){ got.push(v); });"
             " Promise.resolve().then(function(){ console.log(JSON.stringify([seen, got])); });", motion=False)
    assert r == [[0], [True]]


def test_glide_settles_when_motion_throws_or_rejects():
    """task-2 리뷰 Minor 2·3 — `m.animate` 가 던져도 약속은 풀린다(`play` 와 같은 꼴: 끝값 한 번, true). 던짐이 부르는 쪽
    (touchend 처리기)으로 올라가지 않는다. 애니메이션이 거절로 끝나도 끝값을 한 번 넘기고 true — 「닿으면 true」와 맞춘다."""
    r = _run("var seen = [], got = [], threw = false;"
             " FakeMotion.animate = function(){ throw new Error('boom'); };"
             " try { var g = F_.glide(90, 0, function(v){ seen.push(v); }); g.then(function(v){ got.push(v); }); g.stop(); }"
             " catch (e) { threw = true; }"
             " FakeMotion.animate = function(){ return {stop: function(){}, then: function(f, h){ h(new Error('no')); }}; };"
             " F_.glide(50, 10, function(v){ seen.push(v); }).then(function(v){ got.push(v); });"
             " Promise.resolve().then(function(){ return 0; }).then(function(){ console.log(JSON.stringify([threw, seen, got])); });")
    assert r == [False, [0, 10], [True, True]]


# ── cross · enter · leave ──────────────────────────────────────────────────────────────────────────────────────

def test_cross_fires_only_on_change():
    r = _run("var el = new El(); F_.cross(el, true); F_.cross(el, true); var a = [VIB.slice(), !!el.cls.crossed];"
             " F_.cross(el, false); F_.cross(el, false);"
             " console.log(JSON.stringify([a, VIB, !!el.cls.crossed]));")
    assert r == [[[10], True], [10, 5], False]


def test_enter_leave_resolve_without_motion():
    r = _run("var el = new El(), got = []; F_.enter(el).then(function(){ got.push('in'); });"
             " F_.leave(el).then(function(){ got.push('out'); });"
             " Promise.resolve().then(function(){ return 0; }).then(function(){ console.log(JSON.stringify(got)); });",
             motion=False)
    assert r == ["in", "out"]


def test_enter_leave_use_pop_spring_and_short_exit():
    r = _run("var el = new El(), got = []; F_.enter(el).then(function(){ got.push('in'); }); var a = FakeMotion.last;"
             " F_.leave(el).then(function(){ got.push('out'); }); var b = FakeMotion.last; a.finish(); b.finish();"
             " Promise.resolve().then(function(){ return 0; }).then(function(){"
             " console.log(JSON.stringify([a.args[0] === el, a.args[1], a.args[2], b.args[1], b.args[2], got])); });")
    assert r[0] is True
    assert r[1] == {"opacity": [0, 1], "y": [6, 0], "scale": [0.97, 1]}
    assert r[2] == {"type": "spring", "stiffness": 520, "damping": 30}
    assert r[3] == {"opacity": 0, "y": 6} and r[4] == {"duration": 0.16}
    assert r[5] == ["in", "out"]


def test_enter_is_instant_when_still():
    r = _run("MQ.still = true; var el = new El(), got = []; F_.enter(el).then(function(){ got.push('in'); });"
             " Promise.resolve().then(function(){ console.log(JSON.stringify([got, CALLS.length])); });")
    assert r == [["in"], 0]


def test_enter_when_still_clears_what_an_animated_leave_left():
    """Motion `leave` 는 끝 값(`opacity:0`·`translateY(6px)`)을 inline 으로 남긴다. 그 뒤 움직임 줄이기로 바뀌어(설정은 부를 때마다
    읽는다) `enter` 가 애니메이션 없이 끝나면 그 값이 남아 안 보이는 채 눌리는 메뉴가 됐다(Task 5 리뷰 I1, 진짜 브라우저 재현).
    움직임 줄이기·Motion 없음의 `enter` 는 inline `opacity`·`transform` 을 지워 끝 꼴(보임)로 둔다."""
    for motion in (True, False):
        r = _run("MQ.still = " + ("true" if motion else "false") + ";"
                 " var el = new El(); el.style.opacity = '0'; el.style.transform = 'translateY(6px)'; var got = [];"
                 " F_.enter(el).then(function(){ got.push([el.style.opacity, el.style.transform]); });"
                 " Promise.resolve().then(function(){ console.log(JSON.stringify([got, CALLS.length])); });", motion=motion)
        assert r == [[["", ""]], 0], motion


def test_enter_stops_a_running_leave_on_the_same_element():
    """task-5 재리뷰·task-4 리뷰 — 나가는 도중(`leave`, 160ms) 다시 들어오면 `enter` 가 그 요소의 도는 `leave` 를 먼저 멈춘다.
    안 멈추면 늦게 끝난 `leave` 가 `opacity:0` 을 다시 써 보이지 않는 채 눌리는 줄이 된다. 움직임 줄이기로 바뀐 뒤의 `enter` 도
    같다. 멈춘 `leave` 의 약속은 풀린다(부르는 쪽은 표·세대로 늦은 해소를 거른다). 이미 끝난 `leave` 는 건드리지 않는다."""
    r = _run("var el = new El(), got = [];"
             " F_.leave(el).then(function(){ got.push('out1'); }); var a = FakeMotion.last;"
             " F_.enter(el).then(function(){ got.push('in1'); }); var b = FakeMotion.last;"
             " var live = [a.stops, b !== a, b.args[1]];"
             " F_.leave(el).then(function(){ got.push('out2'); }); var c = FakeMotion.last; var enterStops = b.stops;"
             " MQ.still = true; el.style.opacity = '0.4'; el.style.transform = 'translateY(3px)';"
             " F_.enter(el).then(function(){ got.push('in2'); });"
             " var still = [c.stops, el.style.opacity, el.style.transform, FakeMotion.last.args.slice(1)];"
             " MQ.still = false; var e2 = new El(); F_.leave(e2); var d = FakeMotion.last; d.finish(); F_.enter(e2);"
             " Promise.resolve().then(function(){ return 0; }).then(function(){"
             " console.log(JSON.stringify([live, enterStops, still, d.stops, got])); });")
    assert r[0] == [1, True, {"opacity": [0, 1], "y": [6, 0], "scale": [0.97, 1]}]
    assert r[1] == 1                                 # leave 도 도는 enter 를 멈춘다(같은 요소에 하나만 돈다)
    # 움직임 줄이기 enter 도 도는 leave 를 멈추고 끝 꼴(보임) — 멈춘 자리 값을 Motion 이 다음 프레임에 쓰지 않게 값도 끝으로 바로
    assert r[2] == [1, "", "", [{"opacity": 1, "y": 0, "scale": 1}, {"duration": 0}]]
    assert r[3] == 0                                 # 끝난 leave 는 멈추지 않는다
    assert r[4] == ["out1", "in1", "out2", "in2"]



# 엔진 머리에 남은 손맛 상수 — 값은 `esqFeel.K` 한 곳이다(계획 Task 7 Step 1). `swipe.js` 는 Task 8 이 옮기며 이 목록에 더한다.
_LOCAL_FEEL = (r"var FEEL\b|\bFEEL\s*=\s*\{|\bLP_\w+\s*=|\b(?:\w+_)?(?:HOLD|BUZZ|TOAST|MOVE|PENDING)_(?:MS|PX)\b"
               r"|\bAGAIN\s*=|\bvar\s+T\s*=\s*\{\s*swipe")
# 손맛 상수가 아닌 같은 꼴 이름 — (파일, 이름). 검색 창 알림 3초(#20007 결정 58)는 `K` 에 짝이 없는 그 창만의 값이다
_NOT_FEEL = {("searchwin.js", "TOAST_MS")}
_NOT_YET = {"feel.js"}   # 정본 하나 — swipe.js 는 Task 8 이 옮겼다(`T` 는 `esqFeel.K` 별칭)


def test_engines_have_no_local_feel_constants():
    """`web/*.js` 중 `feel.js`(정본) 밖에서 손맛 상수를 머리에 따로 두지 않는다 — 같은 값이 두 곳에
    살면 한쪽만 바뀐다(길게 누르기 450·430 이 500 하나로 모인 까닭)."""
    import os
    import re
    web = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")
    pat = re.compile(_LOCAL_FEEL)
    hits = []
    for n in sorted(os.listdir(web)):
        if not n.endswith(".js") or n in _NOT_YET:
            continue
        with open(os.path.join(web, n), encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                for f_, name in _NOT_FEEL:
                    if f_ == n:
                        line = re.sub(r"\b" + name + r"\b", "", line)
                if pat.search(line):
                    hits.append(f"{n}:{i}: {line.strip()[:90]}")
    assert hits == []


def test_local_feel_constants_pattern_catches_known_shapes():
    """task-7 리뷰 Minor 2 — 그물의 빈틈(`LP_HOLD_MS`·`TOAST_MS`·띄어 쓴 `var T = {swipe`)을 막는다. 문자열 대역(`var T = {hint`)은 잡지 않는다."""
    import re
    pat = re.compile(_LOCAL_FEEL)
    caught = ["var AGAIN=600", "const AGAIN = 600", "var FEEL = {", "W.FEEL={", "var LP_MS=450", "var HOLD_MS = 500",
              "var T={swipe", "var LP_HOLD_MS = 500", "var TOAST_MS=4000", "var T = { swipe: 0.5", "var A = 1, BUZZ_MS = 10",
              "var MOVE_PX=8", "var PENDING_MS = 5000"]
    missed = [c for c in caught if not pat.search(c)]
    assert missed == []
    for ok in ["var T = {hint: '끌어서'", "var T = {on: '켜짐'", "var WAIT_WIN = 10000", "K.hold", "esqFeel.K.note"]:
        assert not pat.search(ok), ok
