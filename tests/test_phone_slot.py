"""폰 하단 오른쪽 끝 단추 — 조수와 대화 바꾸기(이슈 #20544 Task 14). 정본은
specs/2026-12-18-plain-chat-20544-mockups/phone-slot/decisions.md 이다(이름은 결정 20544.3 대로 「대화」).

서버 몫(설정, 첫 그림, `POST /talk/slot`, `/secretary/state` 의 `slot`)과 `web/phoneslot.js` 의 DOM 없는 판정을 잰다. 손짓과 화면은
tests/live/phone-slot.mjs 가 사본 콘솔에서 잰다."""
import json
import pathlib
import re
import subprocess

import pytest

import console
import defaults
import people
import phoneslot
import plainchat
import tracker
import ui

ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = ROOT / "web" / "phoneslot.js"


@pytest.fixture(autouse=True)
def _slot_back():
    yield
    ui.set_phone_slot(None)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    yield c
    c.close()


def _btn(v):
    ui.set_phone_slot(v)
    return ui.sec_html()


# ── 설정 ──

def test_setting_spec():
    s = defaults.spec("chat.phone_slot") if hasattr(defaults, "spec") else defaults._BY_KEY["chat.phone_slot"]
    assert (s.group, s.scope, s.default) == ("chat", "person", "secretary")
    assert s.label == "폰 하단 오른쪽 끝 단추"
    assert tuple(s.options) == (("secretary", "조수"), ("chat", "대화"))
    assert s.help == "그 단추를 길게 눌러도 바뀐다. 여기에 없는 쪽은 폰 메뉴의 「이슈」 아래에 선다. 데스크톱은 그대로다"


# ── 첫 그림 ──

def test_secretary_is_the_factory_look():
    h = _btn(None)
    assert h == _btn("secretary") == _btn("bogus")
    tag = h[:h.index(">") + 1]
    assert 'href="/secretary"' in tag and 'role="button"' in tag and " data-sec " in tag and 'aria-pressed="false"' in tag
    assert 'data-slot="secretary"' in tag and 'aria-label="조수"' in tag
    assert 'aria-description="길게 누르면 대화로 바뀐다"' in tag and 'draggable="false"' in tag
    assert "room_service" in h and '<span class="bn">조수</span>' in h


def test_chat_look_is_a_plain_link():
    h = _btn("chat")
    tag = h[:h.index(">") + 1]
    assert tag.startswith('<a class="secbtn" href="/talk"') and 'data-slot="chat"' in tag and 'aria-label="대화"' in tag
    assert 'aria-description="길게 누르면 조수로 바뀐다"' in tag and 'draggable="false"' in tag
    # 조수 창을 여는 표지를 남기면 누름이 조수 창을 연다(8절)
    assert not re.search(r" data-sec[ >=]", tag) and "role=" not in tag and "aria-pressed" not in tag
    assert "chat_bubble" in h and '<span class="bn">대화</span>' in h and "room_service" not in h


def test_desktop_buttons_do_not_follow_the_slot():
    ui.set_phone_slot("secretary")
    a = ui.top_sec_html()
    ui.set_phone_slot("chat")
    assert ui.top_sec_html() == a


def test_prebuilt_screens_follow_the_slot():
    """미리 짓는 화면의 지문(`ctx["shell"]`)에 자리 값이 든다 — 안 들면 바꾼 뒤에도 옛 단추가 나간다."""
    ui.set_phone_slot("chat")
    assert console.target_ctx(("/issues", None))["shell"]["slot"] == "chat"
    ui.set_phone_slot(None)
    assert console.target_ctx(("/issues", None))["shell"]["slot"] == "secretary"


# ── 저장 ──

def test_save_slot(db):
    code, out = phoneslot.handle({"value": ["chat"]})
    assert code == 200 and out["ok"] is True and out["value"] == "chat" and out["at"] > 0
    assert defaults.get(db, "chat.phone_slot") == "chat" and ui.phone_slot() == "chat"
    assert people.pref_get(db, "chat.phone_slot", None, "") == "chat"


@pytest.mark.parametrize("form", [{}, {"value": [""]}, {"value": ["talk"]}, {"value": ["조수"]}])
def test_unknown_value_is_refused(db, form):
    code, out = phoneslot.handle(form)
    assert code == 400 and out["ok"] is False and out["error"]
    assert defaults.get(db, "chat.phone_slot") == "secretary" and ui.phone_slot() == "secretary"


def test_route_is_its_own():
    """`/talk/<번호>/<동작>` 손잡이가 `/talk/slot` 을 먹지 않고, 토큰은 본문 필드로 잰다."""
    assert not plainchat.is_op_path("/talk/slot")
    hit = [r for r in console.POST_ROUTES.routes() if r.method == "POST" and r.name == "/talk/slot"]
    assert len(hit) == 1 and hit[0].auth == "field" and hit[0].handler == "_post_talk_slot"


def test_warm_reads_the_saved_value(db):
    tracker.setting_set(db, "chat.phone_slot", "chat")
    phoneslot.warm()
    assert ui.phone_slot() == "chat"


# ── 스크립트의 판정 ──

def _node(expr):
    src = f"global.window={{}};require({json.dumps(str(JS))});const P=window.wdSlotPure;console.log(JSON.stringify({expr}));"
    r = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_look_matches_the_mockup_table():
    got = _node("[{},{wait:1},{wait:120},{fresh:true},{wait:2,fresh:true},{at:'conv',wait:1},{at:'list',fresh:true,back:'이슈'}].map(P.look)")
    keys = ("bn", "fill", "cnt", "label", "cur")
    assert [tuple(x[k] for k in keys) for x in got] == [
        ("대화", False, "", "대화", False),
        ("대화", False, "1", "대화 — 나를 기다림 1", False),
        ("대화", False, "99+", "대화 — 나를 기다림 120", False),
        ("새 답", True, "", "대화 — 새 답", False),
        ("대화", False, "2", "대화 — 나를 기다림 2", False),       # 표지는 하나만 선다
        ("대화", True, "", "대화 목록", False),
        ("대화", True, "", "돌아가기 · 이슈", True)]


def test_where_and_press():
    assert _node("['/talk','/talk/12','/talk/12/files','/issues','/talkx'].map(P.where)") == ["list", "conv", "conv", "", ""]
    # 조수 창이 열려 있으면 창부터 닫고, 이미 /talk 이면 창만 닫는다(판단 14). 연 뒤 600ms 안의 둘째 누름은 치지 않는다(판단 6)
    assert _node("[P.press('',false,9e9),P.press('conv',false,9e9),P.press('list',false,9e9),P.press('list',false,300),"
                 "P.press('',true,9e9),P.press('list',true,9e9),P.press('conv',true,9e9)]") == [
        {"go": "list"}, {"go": "list"}, {"go": "back"}, {}, {"close": True, "go": "list"}, {"close": True}, {"close": True}]


def test_notes():
    assert _node("[P.note('chat',false),P.note('secretary',false),P.note('chat',true),P.note('secretary',true),P.note('',true)]") == [
        ["대화로 바꿨다", ""], ["조수로 바꿨다", ""],
        ["대화로 바꿨다", "조수는 메뉴의 「이슈」 아래에 있다. 다시 길게 누르면 돌아온다."],
        ["조수로 바꿨다", "대화는 메뉴의 「이슈」 아래에 있다. 다시 길게 누르면 돌아온다."],
        ["못 바꿨다", "연결을 확인하고 다시 길게 누른다."]]


def test_stale_answers_do_not_undo_a_switch():
    """저장하는 동안, 누르고 있는 동안, 그리고 저장보다 앞서 센 답의 자리 값은 버린다(8절, 판단 15)."""
    assert _node("[P.accept({at:10},{saving:true,saved:0}),P.accept({at:10},{holding:true,saved:0}),P.accept({at:10},{saved:11}),"
                 "P.accept({at:12},{saved:11})]") == [False, False, False, True]


def test_bundled_after_secwin_and_in_the_stage_shell():
    import stageshell
    parts = list(ui.SHELL_JS_PARTS)
    assert parts.index(ui.PHONESLOT_JS) > parts.index(ui.SECWIN_JS)
    assert ui.PHONESLOT_JS_URL in stageshell.render_shell("/issues")
    # 길게 누르기는 한 곳이 받는다 — 조수 창 스크립트의 옛 손잡이(저장소 고르개)가 남으면 둘이 함께 돈다
    assert "data-sec-hold" not in ui.SECWIN_JS and "data-sec-hold" not in _btn(None)
    # 저장소 고르개의 새 자리는 조수 창 머리의 칩이다(판단 7) — 옛 정규식은 함수 뒤 어디든 `openPick(` 이 있으면 참이라 아무것도 못 잡았다.
    # 칩(`data-secwin-chip`)을 누르는 갈래가 고르개를 연다 — 같은 줄에 칩 선택자와 openPick 호출이 있다
    assert re.search(r"closest\('\[data-secwin-chip\]'\)\).*openPick\(", ui.SECWIN_JS)


def test_a_lost_release_does_not_kill_the_long_press_and_the_hint_waits_for_the_save():
    """뗐다는 소식이 안 온 누름 기록(`hd`)은 낡으면 버린다 — 안 버리면 길게 누르기가 새로 읽기 전까지 죽는다(Task 14 리뷰 Minor 1).
    첫 안내 표식은 저장이 된 뒤에 쓴다(Minor 4) — 판정은 이미 본 표식이 없고 저장 중인 첫 안내도 없을 때만 참."""
    assert _node("[P.lost(null,9000,500),P.lost({at:1000},1000+500+1500,500),P.lost({at:1000},1000+500+1501,500)]") == [False, False, True]
    assert _node("[P.firstHint(null,false),P.firstHint('1',false),P.firstHint(null,true)]") == [True, False, False]
    js = str(ui.PHONESLOT_JS)
    assert js.index("hintDue = false; } }") < js.index("function toggle")   # 표식은 저장 끝(done)에서 쓴다
    assert "store(localStorage, HINT, '1')" in js.split("function send(")[1].split("function toggle")[0]
    assert "store(localStorage, HINT, '1')" not in js.split("function toggle")[1].split("/* ── 손짓")[0]


# ── 취소는 저장이 아니다(이슈 #149) ──

_HOLD_HARNESS = r"""
// 가짜 문서 — 길게 누르기 배선(pointerdown·pointerup·pointercancel)과 저장(fetch)만 본다
const fetched = [], on = {};
function el(){ const o = {attrs: {'data-slot': 'secretary'}, style: {setProperty(){}}, classList: {add(){}, remove(){}, toggle(){}, contains(){ return false; }},
  isConnected: true, hidden: false, textContent: '', offsetWidth: 0, className: '', children: [],
  getAttribute(k){ return k in this.attrs ? this.attrs[k] : null; }, setAttribute(k, v){ this.attrs[k] = v; }, removeAttribute(k){ delete this.attrs[k]; },
  querySelector(){ return el(); }, querySelectorAll(){ return []; }, closest(s){ return /secbtn/.test(s) ? btn : null; },
  appendChild(){}, remove(){}, addEventListener(){}, dispatchEvent(){} }; return o; }
const btn = el();
global.window = global; global.W = global;
global.document = {readyState: 'complete', body: {classList: {contains(){ return false; }}, appendChild(){}}, visibilityState: 'visible',
  querySelector(s){ return /secbtn/.test(s) ? btn : /data-token/.test(s) ? {getAttribute(){ return 't'; }} : null; },
  querySelectorAll(){ return []; }, getElementById(){ return null; }, createElement(){ return el(); }, addEventListener(){} };
global.addEventListener = (t, f) => { (on[t] = on[t] || []).push(f); };
global.dispatchEvent = () => true; global.Event = function(){};
global.matchMedia = () => ({matches: true});
global.requestAnimationFrame = f => setTimeout(f, 5);
global.location = {pathname: '/issues', search: '', hash: ''};
global.localStorage = {getItem(){ return null; }, setItem(){}}; global.sessionStorage = global.localStorage;
global.esqFeel = {K: {hold: 40, slop: 8, buzz: 1, note: 10, noteAct: 10, again: 600, eat: 450}};
global.fetch = (u, o) => { fetched.push(u); return Promise.resolve({ok: true, json: () => Promise.resolve({ok: true, at: 1})}); };
const buzz = []; Object.defineProperty(global, 'navigator', {value: {vibrate: v => buzz.push(v)}, configurable: true});
require(JS_PATH);
const fire = (t, o) => (on[t] || []).forEach(f => f(Object.assign({type: t, target: btn, button: 0, pointerId: 7, clientX: 5, clientY: 5}, o || {})));
const wait = ms => new Promise(r => setTimeout(r, ms));
let clicked = 0;
const click = () => { let stopped = false; (on.click || []).forEach(f => f({preventDefault(){}, stopImmediatePropagation(){ stopped = true; }})); return stopped; };
"""


def _hold(body):
    src = _HOLD_HARNESS.replace("JS_PATH", json.dumps(str(JS))) + "(async () => {" + body + "})().catch(e => { console.error(e); process.exit(1); });"
    r = subprocess.run(["node", "-e", src], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_a_cancelled_long_press_changes_nothing():
    """짝으로 잰다 — 같은 누름이 끝까지 가면 저장이 나가고(양성 대조), 도중에 pointercancel 이 오면 아무것도 안 나간다.
    취소 뒤에는 click 도 삼키지 않는다(누른 적 없는 것으로 돌아간다)."""
    kept = _hold("""
      fire('pointerdown'); await wait(120);
      console.log(JSON.stringify({fetched: fetched.length, buzz: buzz.length, eaten: click()}));""")
    assert kept["fetched"] == 1 and kept["buzz"] == 1 and kept["eaten"] is True      # 끝까지 간 누름은 바뀌고 click 을 삼킨다
    cancelled = _hold("""
      fire('pointerdown'); await wait(10); fire('pointercancel'); await wait(120);
      console.log(JSON.stringify({fetched: fetched.length, buzz: buzz.length, eaten: click(), slot: btn.getAttribute('data-slot')}));""")
    assert cancelled == {"fetched": 0, "buzz": 0, "eaten": False, "slot": "secretary"}
    # 취소 뒤 새 누름은 다시 된다(누르던 기록이 남아 막지 않는다)
    again = _hold("""
      fire('pointerdown'); await wait(10); fire('pointercancel');
      fire('pointerdown'); await wait(120);
      console.log(JSON.stringify({fetched: fetched.length}));""")
    assert again == {"fetched": 1}
