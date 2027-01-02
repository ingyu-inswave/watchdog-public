"""따로 창(이슈 #20297) — 설정 두 키와 `ui` 캐시, 공용 부품 `web/popout.js`, 머리 단추 「따로 열기」."""
import json
import re
import shutil
import subprocess

import pytest

import config
import defaults
import desk
import tracker
import ui
from helpers import LiveConsole


@pytest.fixture(autouse=True)
def _popout_factory():
    """`ui` 캐시는 프로세스 전역이다 — 시험마다 공장 상태(켬·보통)로 돌려놓는다."""
    ui.set_popout(True, "mid")
    yield
    ui.set_popout(True, "mid")


# ---- 작업 1: 설정 두 키와 ui 캐시 ----

def test_specs_registered():
    s = defaults.spec("desk.popout_btn")
    z = defaults.spec("desk.popout_size")
    assert (s.group, s.kind, s.default, s.scope) == ("ui", "bool", "1", "team")
    assert (z.group, z.kind, z.default) == ("ui", "select", "mid")
    assert [v for v, _l in z.options] == ["narrow", "mid", "wide"]
    f = defaults.spec("desk.code_open")
    assert (f.group, f.kind, f.default, [v for v, _l in f.options]) == ("ui", "select", "window", ["window", "page"])
    n = defaults.spec("desk.link_open")
    assert (n.group, n.kind, n.default, [v for v, _l in n.options]) == ("ui", "select", "window", ["window", "page"])


def test_factory_cache():
    assert ui.popout_shell() == {"btn": True, "size": "mid", "code": True, "link": True}
    assert ui.POPOUT_SIZES == {"narrow": (560, 860), "mid": (960, 860), "wide": (1280, 900)}


def test_warm_popout_loads_cache():
    # tracker DB 는 루트 conftest 가 임시 자리로 준다
    c = tracker.connect()
    try:
        tracker.setting_set(c, "desk.popout_btn", "0")
        tracker.setting_set(c, "desk.popout_size", "wide")
        tracker.setting_set(c, "desk.code_open", "page")
        tracker.setting_set(c, "desk.link_open", "page")
        assert desk.warm_popout(c) is True
    finally:
        c.close()
    assert ui.popout_shell() == {"btn": False, "size": "wide", "code": False, "link": False}
    assert ui.popout_btn_on() is False and ui.popout_size() == "wide"
    ui.set_popout(True, "bogus")
    assert ui.popout_size() == "mid"


def test_warm_popout_own_connection():
    c = tracker.connect()
    try:
        tracker.setting_set(c, "desk.popout_size", "narrow")
    finally:
        c.close()
    assert desk.warm_popout() is True
    assert ui.popout_shell() == {"btn": True, "size": "narrow", "code": True, "link": True}


# ---- 작업 2: 공용 부품 web/popout.js ----

def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — popout.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


# 최소 가짜 창 — window.open 은 이름 표(같은 이름이면 그 창, 없으면 about:blank 새 창), BroadcastChannel 은 보낸 글을 `sent` 에 모으고
# `emit` 이 받은 글을 흉내 낸다. `[data-dock]` 은 DOCK 하나다.
_HARNESS = r"""
var OPENS = [], CHANNELS = [], CLOSED = false, NAMED = {};
var DOCK = {hidden: true};                 /* 서버가 hidden 으로 그린다 — 데스크톱 따로 창에서만 popout.js 가 보인다 */
var location = {href: %(href)s};
var window = {WD_BASE: %(base)s, location: location};
var PHONE = %(phone)s, MQL = [], MQS = [];
window.matchMedia = function(q){ MQS.push(q); var m = {media: q, get matches(){ return PHONE && q === '(max-width:1179px) and (pointer:coarse)'; },
  addEventListener: function(t, f){ if(t === 'change') MQL.push(f); }}; return m; };
window.top = %(top)s ? window : {};
window.open = function(url, name, feat){
  OPENS.push([url, name, feat]);
  if(name && name !== '_blank' && NAMED[name]) return NAMED[name];
  var w = {location: {href: 'about:blank'}, focused: 0, focus: function(){ this.focused++; }};
  if(name && name !== '_blank') NAMED[name] = w;
  return w;
};
window.close = function(){ CLOSED = true; window.closed = true; };    /* 스크립트가 연 창 — 닫기가 듣는다(closed 가 곧 참) */
var document = {readyState: 'complete', listeners: {},
  addEventListener: function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); },
  querySelectorAll: function(sel){ return sel === '[data-dock]' ? [DOCK] : []; }};
function BroadcastChannel(name){
  this.name = name; this.sent = []; this.fns = []; CHANNELS.push(this);
}
BroadcastChannel.prototype.postMessage = function(m){ this.sent.push(m); };
BroadcastChannel.prototype.addEventListener = function(t, f){ if(t === 'message') this.fns.push(f); };
BroadcastChannel.prototype.emit = function(m){ for(var i = 0; i < this.fns.length; i++) this.fns[i]({data: m}); };
"""


def _pop(expr, base="", top=True, href="https://x/wd/inbox", phone=False):
    pre = _HARNESS % {"href": json.dumps(href), "base": json.dumps(base), "top": "true" if top else "false", "phone": "true" if phone else "false"}
    return _node(pre + str(ui.POPOUT_JS) + "\n;\nvar P = window.wdPopout.pure; var CH = CHANNELS[0];\n"
                 + "console.log(JSON.stringify(" + expr + "));")


def test_popout_js_pure():
    r = _pop("[P.feat('mid'), P.feat('x'), P.popHref('/wd/inbox?wdslot=1&a=1'), P.popHref('/wd/inbox?chrome=0'),"
             " P.dockHref('/wd/issues/7/talk?chrome=0&secwin=1#m3'), P.pickShell([{id:'a',seen:3},{id:'b',seen:9}]), P.pickShell([]),"
             " P.isPop('https://x/wd/inbox?chrome=0', true), P.isPop('https://x/wd/inbox?chrome=0', false), P.isPop('https://x/wd/s/1?chrome=0&secwin=1', true),"
             " P.sizeFor('/issues/7/talk', 'wide'), P.sizeFor('/inbox', 'wide')]", base="/wd")
    assert r == ["popup,width=960,height=860", "popup,width=960,height=860", "/wd/inbox?a=1&chrome=0", "/wd/inbox?chrome=0",
                 "/wd/issues/7/talk#m3", "b", None, True, False, False, "narrow", "wide"]


def test_popout_js_sizes_match_server():
    assert _pop("window.wdPopout.SIZES") == {k: list(v) for k, v in ui.POPOUT_SIZES.items()}
    assert _pop("[P.feat('narrow'), P.feat('wide')]") == ["popup,width=560,height=860", "popup,width=1280,height=900"]


def test_popout_js_features_reads_size_where_server_drew_it():
    # 이슈 목록의 따로 창(이슈 #20445)이 쓰는 창 꼴 — 뿌리 표지 data-popout-size 가 먼저, 없으면 머리 「따로 열기」 단추 data-size, 둘 다 없으면 보통
    q = ("(function(){var out = [], ROOT = null, BTN = null;"
         " document.querySelector = function(s){ return s === '[data-popout-size]' ? ROOT : s === 'a[data-popout][data-size]' ? BTN : null; };"
         " var el = function(k, v){ return {getAttribute: function(n){ return n === k ? v : null; }}; };"
         " out.push(window.wdPopout.features());"
         " BTN = el('data-size', 'narrow'); out.push(window.wdPopout.features());"
         " ROOT = el('data-popout-size', 'wide'); out.push(window.wdPopout.features());"
         " out.push(window.wdPopout.features('mid')); return out;})()")
    assert _pop(q) == ["popup,width=960,height=860", "popup,width=560,height=860", "popup,width=1280,height=900", "popup,width=960,height=860"]


def test_popout_js_open_regrabs_same_name():
    # 대역 window.open: 이름 표에 있으면 그 창(location.href 그대로), 없으면 about:blank 새 창.
    # 같은 화면(질의의 셸 표지·chrome·secwin·조각을 빼고 같은 경로+질의)을 든 창이면 다시 싣지 않고 앞으로만(`same`)
    r = _pop("(function(){ var a = window.wdPopout.open('/wd/inbox?chrome=0', 'wd-pop-inbox', 'mid');"
             " a.win.location.href = 'https://x/wd/inbox?wdslot=1&chrome=0#k'; a.win.mark = 1;"
             " var b = window.wdPopout.open('/wd/inbox?chrome=0', 'wd-pop-inbox', 'mid');"
             " return [a.how, a.win === b.win, b.how, b.win.location.href, b.win.focused, OPENS]; })()", base="/wd")
    assert r[:5] == ["opened", True, "same", "https://x/wd/inbox?wdslot=1&chrome=0#k", 2]
    assert r[5] == [["", "wd-pop-inbox", "popup,width=960,height=860"], ["", "wd-pop-inbox", "popup,width=960,height=860"]]


# 같은 이름 창이 다른 화면을 들고 있을 때(창 이름은 화면 열쇠마다라 `/code/blob/a`·`/code/blob/b` 가 같은 이름이다) — 쓰던 글이 없으면
# 그 창을 새 주소로 옮기고(`moved`), 있거나 읽을 수 없으면 앞으로만 가져오고 옮기지 않는다(`kept`)
_OTHER = ("(function(){ var a = window.wdPopout.open('/wd/code/blob/a?chrome=0', 'wd-pop-code', 'mid');"
          " a.win.location.href = 'https://x/wd/code/blob/a?chrome=0'; %s"
          " var b = window.wdPopout.open('/wd/code/blob/b?chrome=0', 'wd-pop-code', 'mid');"
          " return [b.how, a.win === b.win, b.win.location.href, b.win.focused]; })()")


def test_popout_js_open_moves_clean_window_to_other_screen():
    r = _pop(_OTHER % "a.win.wdPopout = {typing: function(){ return false; }};", base="/wd")
    assert r == ["moved", True, "https://x/wd/code/blob/b?chrome=0", 2]


def test_popout_js_open_keeps_other_screen_with_typed_text():
    for pre in ("a.win.wdPopout = {typing: function(){ return true; }};",          # 쓰던 글이 있다
                "",                                                                # 부품이 없다(읽을 수 없음 = 쓰던 글로 본다)
                "a.win.wdPopout = {typing: function(){ throw new Error('x'); }};"):
        r = _pop(_OTHER % pre, base="/wd")
        assert r == ["kept", True, "https://x/wd/code/blob/a?chrome=0", 2], pre


def test_popout_js_open_keeps_unreadable_window():
    # 다른 출처로 옮겨 간 창 — 주소 읽기가 던지면 싣지 않고 앞으로만
    r = _pop("(function(){ var w = {focused: 0, focus: function(){ this.focused++; }};"
             " Object.defineProperty(w, 'location', {get: function(){ throw new Error('cross'); }});"
             " window.open = function(){ return w; }; var r = window.wdPopout.open('/wd/inbox?chrome=0', 'n', 'mid');"
             " return [r.how, r.win === w, w.focused]; })()", base="/wd")
    assert r == ["kept", True, 1]


def test_popout_js_same_screen_pure():
    r = _pop("[P.sameScreen('https://x/wd/a?chrome=0&q=1#z', '/wd/a?q=1&chrome=0', 'https://x/'),"
             " P.sameScreen('https://x/wd/a?wdslot=1&chrome=0&secwin=1', '/wd/a', 'https://x/'),"
             " P.sameScreen('https://x/wd/issues/7/talk?chrome=0&session=aa', '/wd/issues/7/talk?chrome=0&session=bb', 'https://x/'),"
             " P.sameScreen('https://x/wd/a?chrome=0', '/wd/b?chrome=0', 'https://x/')]", base="/wd")
    assert r == [True, True, False, False]


def test_popout_js_exposes_typing():
    pre = ("window.wdFresh = {pure: {dirty: function(el){ return el.v !== ''; }}};"
           "document.querySelectorAll = function(sel){ return sel === '[data-dock]' ? [DOCK] : [{v: 'abc', closest: function(){ return null; }}]; };")
    assert _pop("(function(){ var t0 = window.wdPopout.typing(); " + pre + " return [t0, window.wdPopout.typing()]; })()") == [False, True]


def test_popout_js_open_loads_blank_and_reports_block():
    r = _pop("(function(){ var a = window.wdPopout.open('/wd/inbox?chrome=0', 'wd-pop-inbox', 'wide');"
             " window.open = function(){ return null; }; return [a.how, a.win.location.href, a.win.focused, window.wdPopout.open('/x', 'n', 'mid')]; })()")
    assert r == ["opened", "https://x/wd/inbox?chrome=0", 1, None]


def test_popout_js_ignores_iframes():        # 살필 곳 1
    r = _pop("[DOCK.hidden, CHANNELS.length]", top=False, href="https://x/wd/inbox?chrome=0")
    assert r == [True, 0]


def test_popout_js_not_popout_hides_dock():
    # 크롬 화면·조수 창(secwin=1) — 최상위여도 따로 창이 아니다
    assert _pop("[DOCK.hidden, CHANNELS.length]", href="https://x/wd/inbox") == [True, 0]
    assert _pop("[DOCK.hidden, CHANNELS.length]", href="https://x/wd/secretary/3?chrome=0&secwin=1") == [True, 0]


def test_popout_js_dock_hidden_on_phone():
    # 폰(터치 폭 — 폰 CSS 꼴과 같은 조건)의 최상위 chrome=0 문서(대화 면 테마 메뉴 「새 창으로 열기」가 연 탭)에는 다시 붙이기가 안 선다.
    # 데스크톱 좁은 마우스 창(560px)은 이 조건이 아니라 보인다. 조건이 바뀌면(창을 옮김) 다시 잰다
    r = _pop("(function(){ var a = DOCK.hidden; PHONE = false; MQL.forEach(function(f){ f(); }); return [a, DOCK.hidden, MQS]; })()",
             href="https://x/wd/issues/7/talk?chrome=0", phone=True)
    assert r == [True, False, ["(max-width:1179px) and (pointer:coarse)"]]
    assert _pop("DOCK.hidden", href="https://x/wd/issues/7/talk?chrome=0") is False


def test_popout_js_answers_when_popout():
    r = _pop("(function(){ CH.emit({type:'pop-ask', base:''}); CH.emit({type:'close-all', base:''}); return [CH.name, DOCK.hidden, CH.sent, CLOSED]; })()",
             top=True, href="https://x/wd/inbox?chrome=0")
    assert r == ["wd-desk", False, [{"type": "pop-here", "base": ""}, {"type": "pop-closed", "base": ""}], True]


def test_popout_js_ignores_other_base():
    # 같은 출처의 다른 관제소(접두가 다른 설치) 셸이 보낸 글에는 답하지 않는다(머지 전 리뷰 5)
    r = _pop("(function(){ CH.emit({type:'pop-ask', base:'/other'}); CH.emit({type:'close-all', base:'/other'}); CH.emit({type:'close-all'});"
             " return [CH.sent, CLOSED]; })()", base="/wd", href="https://x/wd/inbox?chrome=0")
    assert r == [[], False]


def test_popout_js_close_all_reports_window_it_could_not_close():
    # 스크립트가 열지 않은 창(링크 기본 동작으로 뜬 탭)은 window.close() 가 듣지 않는다 — 닫혔다고 세지 않고 남았다고 답한다(머지 전 리뷰 4)
    r = _pop("(function(){ window.close = function(){ CLOSED = true; }; CH.emit({type:'close-all', base:''}); return [CH.sent, CLOSED, !!window.closed]; })()",
             href="https://x/wd/inbox?chrome=0")
    assert r == [[{"type": "pop-kept", "why": "blocked", "base": ""}], True, False]


def test_popout_js_keeps_window_with_typed_text():
    pre = ("window.wdFresh = {pure: {dirty: function(el){ return el.v !== ''; }}};"
           "document.querySelectorAll = function(sel){ return sel === '[data-dock]' ? [DOCK] : [{v: 'abc', closest: function(){ return null; }}]; };")
    r = _pop("(function(){ " + pre + " CH.emit({type:'close-all', base:''}); return [CH.sent, CLOSED]; })()", href="https://x/wd/inbox?chrome=0")
    assert r == [[{"type": "pop-kept", "why": "typing", "base": ""}], False]


def test_popout_js_dock_href_with_base():    # 살필 곳 5 — 접두는 그대로 한 번
    assert _pop("[P.dockHref('https://x/wd/inbox?chrome=0'), P.popHref('https://x/wd/inbox?desk=1&q=a%20b')]", base="/wd") == [
        "https://x/wd/inbox", "https://x/wd/inbox?q=a%20b&chrome=0"]


# ---- 작업 3: 머리 단추 「따로 열기」와 popout.js 싣기 ----

@pytest.fixture
def live():
    with LiveConsole() as c:
        yield c


def test_popout_href_and_name():
    assert ui.popout_href("/inbox") == "/inbox?chrome=0"
    assert ui.popout_href("/issues?view=list&wdslot=1") == "/issues?view=list&chrome=0"
    assert ui.popout_href("/inbox?chrome=0") == "/inbox?chrome=0"
    assert ui.popout_href("/issues/5?wdstage=1&desk=1&stage=2#c3") == "/issues/5?chrome=0"
    assert ui.popout_name("/issues/20060") == "wd-pop-i20060"
    assert ui.popout_name("/issues/20060/talk") == "wd-talk-20060"
    assert ui.popout_name("/issues/20060/around") == "wd-pop-issues-20060-around"      # 이슈의 창과 갈린다 — 같으면 하나가 다른 하나를 바꿔 싣는다
    assert ui.popout_name("/inbox") == "wd-pop-inbox"
    assert ui.popout_name("/issues/7/report/3") == "wd-pop-issues-7-report-3"
    assert ui._TALK_PATH_RE.fullmatch("/secretary/12") and not ui._TALK_PATH_RE.fullmatch("/issues/12")


def test_popout_name_matches_js():          # 서버와 popout.js 가 같은 이름을 짓는다
    paths = ["/issues/20060", "/issues/20060/talk", "/issues/20060/around", "/inbox", "/issues/7/report/3", "/infra/check", "/secretary/9", "/river", "/map", "/skyline"]
    menu = [m for m, _l, _i in desk.menu_rows()]
    keys = [desk.screen_key(p, menu) for p in paths]
    assert _pop("[" + ",".join(f"P.name({json.dumps(p)}, {json.dumps(k)})" for p, k in zip(paths, keys)) + "]") == [
        ui.popout_name(p) for p in paths]


def test_button_drawn_on_chrome_and_slot_only(live):
    _s, body = live.get("/inbox")
    top = re.search(r'<a [^>]*class="toppop tipdown"[^>]*>', body).group(0)
    assert ' href="/inbox?chrome=0" target="wd-pop-inbox" data-popout data-size="mid"' in top and " data-pc" in top
    _s, body = live.get("/inbox?wdslot=1")
    assert 'data-popout' in body
    _s, body = live.get("/inbox?chrome=0")
    assert 'data-popout' not in body
    # 이슈 화면은 ⋯ 의 끝 항목이다 — 머리에는 안 선다(이슈 #20762)
    _s, body = live.get("/issues")
    assert 'class="toppop' not in body and re.search(r'<a [^>]*data-popout[^>]* class="mi"[^>]*>따로 열기</a></div></details>', body)
    assert "따로 열기</a>" not in live.get("/issues?chrome=0")[1]
    c = tracker.connect()
    try:
        iid = tracker.create(c, "대화 면 단추", size="S")
    finally:
        c.close()
    _s, body = live.get(f"/issues/{iid}/talk")
    assert 'class="toppop' not in body                    # 대화 면은 자기 단추(tk-win)
    ui.set_popout(True, "wide")
    _s, body = live.get("/inbox")
    assert 'data-popout data-size="wide"' in body
    ui.set_popout(False, "mid")
    _s, body = live.get("/inbox")
    assert 'data-popout' not in body


def test_button_keeps_query(live):
    _s, body = live.get("/issues?view=made")
    assert 'href="/issues?view=made&amp;chrome=0" target="wd-pop-issues" data-popout' in body


def test_popout_js_on_every_page_and_shell(live):
    for path in ("/inbox", "/inbox?chrome=0", "/inbox?wdslot=1"):
        assert ui.addr(ui.POPOUT_JS_URL) in live.get(path)[1]
    shell = desk.render_shell("/inbox")
    assert ui.addr(ui.POPOUT_JS_URL) in shell and 'data-popout-size="mid"' in shell


def test_popout_href_with_prefix(monkeypatch):   # 살필 곳 5 — ui.url 이 접두를 한 번 붙인다
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    assert ui.url(ui.popout_href("/inbox")) == "/wd/inbox?chrome=0"


# ---- 작업 4: 따로 창 안 — g+글자, POST 착지, /issues 보기 ----

def test_popout_doc_gets_hotkey_frame():
    ui.set_chrome(False)
    try:
        html = ui.page("x", "", active="/issues")
    finally:
        ui.set_chrome(True)
    assert '<div id="slot-hk" hidden><a class="ditem' in html and 'class="drawer"' not in html


def test_secwin_gets_no_hotkey_frame_or_dock():   # 살필 곳 2
    ui.set_chrome(False)
    ui.set_secwin(True)
    try:
        html = ui.page("x", "", active="/issues")
    finally:
        ui.set_secwin(False)
        ui.set_chrome(True)
    assert 'id="slot-hk"' not in html and "data-dock" not in html


def test_keys_chord_moves_through_go():
    chord = ui.KEYS_JS.split("function chord(c,key){", 1)[1].split("\n  }\n", 1)[0]
    assert "claim(old)))go(old);" in chord and "claim(a.href)))go(a.href);" in chord and "location.href=" not in chord


def test_issues_flow_view_ignores_chrome_query(live):
    # 제목 줄 탭의 켜진 칸이 둘 다 「작업」이다 — `chrome=0` 이 상태별(켜진 탭 없음)로 떨어지던 것(before/3-chrome0.png)
    on = re.compile(r'role="tab" aria-selected="true"[^>]*data-wtab="work"')
    _s, plain = live.get("/issues")
    _s, pop = live.get("/issues?chrome=0")
    assert on.search(plain) and on.search(pop)


# ---- 작업 7: 다시 붙이기 — 따로 창 단추·셸 wdDesk.dock·wd-desk 채널 ----

def test_dock_button_only_in_popout_docs():
    ui.set_chrome(False)
    try:
        pop = ui.page("x", "")
    finally:
        ui.set_chrome(True)
    assert '<button type="button" class="topdock tipdown" data-dock hidden aria-label="다시 붙이기"' in pop
    assert pop.index("data-dock") < pop.index('class="topmark')
    assert ui.icon("open_in_browser") in pop
    assert "data-dock" not in ui.page("x", "")


def test_dock_button_has_no_phone_mark():
    # 따로 창은 데스크톱에만 선다(폰에는 따로 열기 단추가 없다) — 다시 붙이기에 `data-pc` 를 달면 좁은 따로 창(560px)에서 폰 CSS 가 걷는다.
    # iframe(알림 판) 안에서는 `web/popout.js` 가, 조수 창(`secwin`)은 서버가 뺀다.
    ui.set_chrome(False)
    try:
        pop = ui.page("x", "")
    finally:
        ui.set_chrome(True)
    tag = re.search(r'<button[^>]*class="topdock[^>]*>', pop).group(0)
    assert "data-pc" not in tag


def test_dock_button_not_on_talk_face_head():
    ui.set_chrome(False)
    ui.set_request_path("/issues/7/talk")
    try:
        html = ui.page("x", "")
    finally:
        ui.set_request_path(None)
        ui.set_chrome(True)
    assert 'class="topdock' not in html          # 대화 면은 자기 머리 줄 단추(tk-dock)


# 다시 붙이기 대역 — 시계는 손으로 돌린다(`tick()` 이 걸어 둔 setTimeout 을 모두 부른다)
_DOCK = r"""
var TIMERS = [];
var setTimeout = function(f, ms){ TIMERS.push([f, ms]); return TIMERS.length; };
function tick(){ var t = TIMERS; TIMERS = []; t.forEach(function(x){ x[0](); }); }
var ASKED = [];
window.confirm = function(q){ ASKED.push(q); return CONFIRM; };
var CONFIRM = true;
"""


def _dock(body, href="https://x/wd/inbox?chrome=0", base="/wd", pre=""):
    return _node(
        (_HARNESS % {"href": json.dumps(href), "base": json.dumps(base), "top": "true", "phone": "false"}) + _DOCK + pre
        + str(ui.POPOUT_JS) + "\n;\nvar P = window.wdPopout.pure; var CH = CHANNELS[0];\n"
        + "console.log(JSON.stringify((function(){ " + body + " })()));")


def test_popout_js_dock_steps():
    # ① 연 창이 셸이면 그 dock(주소) 하나 부르고 그 창을 앞으로, 이 창은 닫는다
    pre1 = ("var DOCKED = []; var SHELL = {focused: 0, focus: function(){ this.focused++; }, wdDesk: {dock: function(u){ DOCKED.push(u); return true; }}};"
            "window.opener = {closed: false, top: SHELL};")
    r = _dock("window.wdPopout.dock(); return [DOCKED, SHELL.focused, CLOSED, CH.sent, OPENS];", pre=pre1)
    assert r == [["https://x/wd/inbox"], 1, True, [], []]
    # ② 연 창이 없고 채널 답이 둘 — seen 이 늦은 셸에 붙이고 닫는다
    # 다른 접두 설치의 셸(`base` 다름)은 seen 이 늦어도 고르지 않는다(머지 전 리뷰 5)
    r = _dock("window.wdPopout.dock(); var asked = CH.sent.slice(); CH.emit({type:'dock-here', id:'a', seen:1, base:'/wd'});"
              " CH.emit({type:'dock-here', id:'b', seen:5, base:'/wd'}); CH.emit({type:'dock-here', id:'z', seen:99, base:''}); var before = CLOSED; tick();"
              " return [asked, TIMERS.length, before, CH.sent.slice(1), CLOSED, OPENS];")
    assert r == [[{"type": "dock-ask", "base": "/wd"}], 0, False, [{"type": "dock", "id": "b", "url": "https://x/wd/inbox", "base": "/wd"}], True, []]
    # ③ 답이 없으면 같은 주소를 크롬 있는 새 창으로 열고 닫는다 — 그 open 이 막히면(null) 닫지 않는다
    r = _dock("window.wdPopout.dock(); tick(); return [OPENS, CLOSED];")
    assert r == [[["https://x/wd/inbox", "_blank", None]], True]
    r = _dock("window.open = function(u, n){ OPENS.push([u, n]); return null; }; window.wdPopout.dock(); tick(); return [OPENS, CLOSED];")
    assert r == [[["https://x/wd/inbox", "_blank"]], False]


def test_popout_js_dock_asks_when_typing():
    pre = ("window.wdFresh = {pure: {dirty: function(el){ return el.v !== ''; }}};"
           "document.querySelectorAll = function(sel){ return sel === '[data-dock]' ? [DOCK] : [{v: 'abc', closest: function(){ return null; }}]; };"
           "CONFIRM = false;")
    r = _dock("window.wdPopout.dock(); tick(); return [ASKED, CH.sent, OPENS, CLOSED];", pre=pre)
    assert r == [["쓰던 글이 있다 — 붙이면 그 글은 본 창으로 옮겨지지 않는다"], [], [], False]
    r = _dock("CONFIRM = true; window.wdPopout.dock(); return [ASKED.length, CH.sent];", pre=pre)
    assert r == [1, [{"type": "dock-ask", "base": "/wd"}]]


def test_popout_js_dock_skips_dead_or_foreign_opener():
    # 닫힌 opener·다른 출처(읽기가 던진다)·셸 아닌 opener 는 ① 을 건너뛰고 ② 로 간다
    for pre in ("window.opener = {closed: true, top: {wdDesk: {dock: function(){ throw 1; }}}};",
                "window.opener = {closed: false, get top(){ throw new Error('cross'); }};",
                "window.opener = {closed: false, top: {}};"):
        assert _dock("window.wdPopout.dock(); return CH.sent;", pre=pre) == [{"type": "dock-ask", "base": "/wd"}]


def test_popout_js_dock_button_click():
    # [data-dock] 누름이 dock 을 부른다
    r = _dock("var f = document.listeners.click; var ev = {defaultPrevented: false, button: 0,"
              " target: {closest: function(s){ return s === '[data-dock]' ? DOCK : null; }}, preventDefault: function(){ this.p = 1; }};"
              " f.forEach(function(h){ h(ev); }); return [CH.sent, ev.p];")
    assert r == [[{"type": "dock-ask", "base": "/wd"}], 1]


def test_shell_answers_dock_channel():
    js = ui.DESK_JS
    assert "new BroadcastChannel('wd-desk')" in js
    assert "type:'dock-here', id:shellId, base:base(), seen:" in js
    assert "if(m.base!==base())return;" in js          # 다른 접두 설치의 글은 받지 않는다(머지 전 리뷰 5)
    assert "D.dock=function(url)" in js and "'따로 창에서 붙임'" in js


# ---- 파일 링크를 따로 창으로(이슈 #20581) ----

def test_body_carries_code_window():
    """크롬·칸·크롬 끔 문서의 `<body>` 가 창 크기를 싣고, 설정이 「링크대로」면 속성이 없다."""
    ui.set_popout(True, "wide", "window")
    assert 'data-codewin="wide"' in re.search(r"<body[^>]*>", str(ui.page("결정", "x"))).group(0)
    ui.set_chrome(False)
    try:
        assert 'data-codewin="wide"' in re.search(r"<body[^>]*>", str(ui.page("결정", "x"))).group(0)
    finally:
        ui.set_chrome(True)
    ui.set_popout(True, "wide", "page")
    assert "data-codewin" not in str(ui.page("결정", "x"))


def test_file_win_pure():
    """파일·미리보기 링크만, 코드 화면 밖에서만. 창 이름은 파일마다(한글 이름도 갈린다)고 미리보기에는 `chrome=0` 을 안 단다."""
    here = "https://x/wd/issues/7/talk?wdslot=1"
    r = _pop("[" + ",".join(f"P.fileWin({json.dumps(h)}, {json.dumps(w)})" for h, w in [
        ("https://x/wd/code/edge/main/blob/docs/a.md?wdslot=1&q=k#L3", here),
        ("https://x/wd/code/edge/main/preview/m/index.html", here),
        ("https://x/wd/code/edge/main/blob/%EA%B0%80.md", here),
        ("https://x/wd/code/edge/main/blob/%EB%82%98.md", here),
        ("https://x/wd/code/edge/main/tree/docs", here),
        ("https://x/wd/code/edge", here),
        ("https://x/wd/issues/8", here),
        ("https://else/wd/code/edge/main/blob/a.md", here),
        ("https://x/wd/code/edge/main/blob/b.md", "https://x/wd/code/edge/main/tree?chrome=0"),
    ]) + "]", base="/wd")
    assert r[0] == {"name": "wd-file-/code/edge/main/blob/docs/a.md", "apart": False,
                    "href": "https://x/wd/code/edge/main/blob/docs/a.md?q=k&chrome=0#L3"}
    assert r[1] == {"name": "wd-file-/code/edge/main/preview/m/index.html", "apart": True, "href": "https://x/wd/code/edge/main/preview/m/index.html"}
    assert r[2]["name"] != r[3]["name"]
    assert r[4:] == [None] * 5


_CLICK = """(function(){
  document.body = {getAttribute: function(){ return %(size)s; }};
  var stop = 0, a = {href: 'https://x/wd/code/edge/main/blob/a.md#L3', hasAttribute: function(){ return false; }, getAttribute: function(){ return '_blank'; }};
  var ev = {button: 0, ctrlKey: %(ctrl)s, defaultPrevented: false, target: {closest: function(s){ return s === 'a[href]' ? a : null; }}, preventDefault: function(){ stop++; }};
  document.listeners.click.forEach(function(f){ f(ev); });
  a.href = 'https://x/wd/code/edge/main/blob/a.md#L9';
  document.listeners.click.forEach(function(f){ f(ev); });
  var w = NAMED['wd-file-/code/edge/main/blob/a.md'];
  return [stop, OPENS.length, w ? [w.location.href, w.location.hash || ''] : null];
})()"""


@pytest.mark.parametrize("size,ctrl,phone,want", [
    ("wide", False, False, [2, 2, ["https://x/wd/code/edge/main/blob/a.md?chrome=0#L3", "#L9"]]),      # 같은 파일의 다른 줄 — 싣지 않고 줄만
    ("wide", True, False, [0, 0, None]),
    ("wide", False, True, [0, 0, None]),
    (None, False, False, [0, 0, None]),
])
def test_file_link_click(size, ctrl, phone, want):
    assert _pop(_CLICK % {"size": json.dumps(size), "ctrl": json.dumps(ctrl)}, base="/wd", href="https://x/wd/issues/7/talk", phone=phone) == want


# ---- 새 창 링크를 따로 창으로(이슈 #20665) ----

def test_body_carries_link_window():
    """파일 링크와 새 창 링크는 서로 다른 설정이다 — 하나를 꺼도 다른 하나는 남는다."""
    body = lambda: re.search(r"<body[^>]*>", str(ui.page("결정", "x"))).group(0)   # noqa: E731
    ui.set_popout(True, "wide", "page", "window")
    assert 'data-linkwin="wide"' in body() and "data-codewin" not in body()
    ui.set_popout(True, "wide", "window", "page")
    assert "data-linkwin" not in body() and 'data-codewin="wide"' in body()


def _links(pairs, base="/wd"):
    return _pop("[" + ",".join(f"P.linkWin({json.dumps(h)}, {json.dumps(w)})" for h, w in pairs) + "]", base=base)


def test_link_win_screens():
    """관제소 화면이면 `chrome=0` 을 달고, 창은 이슈·대화마다 하나, 그 밖은 경로와 질의마다 하나다. 대화는 좁게 뜬다."""
    here = "https://x/wd/decisions?wdslot=1"
    r = _links([(u, here) for u in (
        "https://x/wd/issues/7?wdslot=1#log", "https://x/wd/issues/7/talk#m3", "https://x/wd/secretary/9", "https://x/wd/talk/9",
        "https://x/wd/decisions?all=1#d5", "https://x/wd/decisions", "https://x/wd/docs/watchdog/deploy.md", "https://x/wd/code/edge/main/tree/docs",
        "https://x/wd/issues/7/around?wdslot=1#t=5")])
    assert [(x["name"], x["size"], x["href"].removeprefix("https://x/wd")) for x in r] == [
        ("wd-pop-i7", None, "/issues/7?chrome=0#log"), ("wd-talk-7", "narrow", "/issues/7/talk?chrome=0#m3"),
        ("wd-talk-9", "narrow", "/secretary/9?chrome=0"), ("wd-pop-talk-9", "narrow", "/talk/9?chrome=0"),
        ("wd-pop-decisions?all=1", None, "/decisions?all=1&chrome=0#d5"), ("wd-pop-decisions", None, "/decisions?chrome=0"),
        ("wd-pop-docs-watchdog-deploy-md", None, "/docs/watchdog/deploy.md?chrome=0"),
        ("wd-pop-code-edge-main-tree-docs", None, "/code/edge/main/tree/docs?chrome=0"),
        ("wd-pop-issues-7-around", None, "/issues/7/around?chrome=0#t=5")]


def test_link_win_leaves_the_rest():
    """다른 출처, 접두 밖, 셸이 안 서는 주소(리포트·첨부·출처를 끊은 문서), 들머리, 넘기는 주소는 링크 그대로다."""
    here = "https://x/wd/decisions"
    assert _links([(u, here) for u in (
        "https://else/wd/issues/7", "http://x/wd/issues/7", "https://x/portal/ask/7", "https://x/wd", "https://x/wd/", "mailto:a@b",
        "https://x/wd/issues/7/report/3", "https://x/wd/issues/7/file/2/img", "https://x/wd/issues/7/around.json", "https://x/wd/issues/7/report/3/a/m.html",
        "https://x/wd/show/k1/index.html", "https://x/wd/offsite/https/h/1/", "https://x/wd/o/remote", "https://x/wd/login")]) == [None] * 14


def test_link_win_file_links():
    """파일 링크는 「파일 링크 열기」의 몫이다 — 코드 화면 안에서 새 창으로 여는 것만 여기서 받고, 창 이름은 그쪽과 같다."""
    f, pre = "https://x/wd/code/edge/main/blob/a.md#L3", "https://x/wd/code/edge/main/preview/m/i.html"
    code = "https://x/wd/code/edge/main/tree"
    r = _links([(f, "https://x/wd/issues/7"), (f, code), (pre, code)])
    assert r[0] is None
    assert (r[1]["name"], r[1]["href"], r[1]["apart"]) == ("wd-file-/code/edge/main/blob/a.md", "https://x/wd/code/edge/main/blob/a.md?chrome=0#L3", False)
    assert (r[2]["href"], r[2]["apart"], r[2]["link"]) == (pre, True, False)


def test_link_win_apart_matches_shell():
    """출처를 끊은 문서의 표가 셸(`web/pane.js` `apart`)과 갈리지 않는다."""
    pane = re.search(r"return /\^\\/\((.+)\)\\//\.test\(pathOf", str(ui.PANE_JS)).group(1).split("|")
    mine = re.search(r"var APART = /\^\\/\((.+)\)\\//;", str(ui.POPOUT_JS)).group(1).split("|")
    assert [x for x in pane if not x.startswith("code")] == mine


_LINK_CLICK = """(function(){
  var opened = [], prevented = 0, HOW = %(how)s;
  document.body = {getAttribute: function(n){ return %(body)s[n] || null; }};
  window.open = function(u, n, f){ opened.push([n, f]);
    var busy = HOW === 'kept' && n !== '_blank';
    var loc = {href: busy ? 'https://x/wd/issues/9?chrome=0' : 'about:blank'};
    return {location: loc, focus: function(){}, wdPopout: {typing: function(){ return true; }}}; };
  var A = %(attrs)s, a = {href: A.href, getAttribute: function(n){ return n in A ? A[n] : null; }, hasAttribute: function(n){ return n in A; }};
  var ev = Object.assign({defaultPrevented: false, button: 0, preventDefault: function(){ this.defaultPrevented = true; prevented++; },
    target: {closest: function(s){ return s === 'a[href]' ? a : null; }}}, %(ev)s);
  document.listeners.click.forEach(function(h){ h(ev); });
  return [opened.map(function(o){ return o[0]; }), prevented];
})()"""


def _click(attrs, ev=None, body=None, how="", phone=False):
    a = {"href": "https://x/wd/issues/7", "target": "_blank", **attrs}
    b = {"data-codewin": "mid", "data-linkwin": "mid"} if body is None else body
    return _pop(_LINK_CLICK % {"attrs": json.dumps(a), "ev": json.dumps(ev or {}), "body": json.dumps(b), "how": json.dumps(how)}, base="/wd", phone=phone)


def test_link_click_opens_window():
    assert _click({}) == [["wd-pop-i7"], 1]
    # 그 이름의 창이 다른 화면으로 가 글을 쓰는 중이면 누른 화면은 새 창으로 뜬다
    assert _click({}, how="kept") == [["wd-pop-i7", "_blank"], 1]


@pytest.mark.parametrize("attrs, ev, body, phone", [
    ({}, {"ctrlKey": True}, None, False), ({}, {"button": 1}, None, False), ({}, {"defaultPrevented": True}, None, False),
    ({"target": ""}, None, None, False), ({"target": "wd-x"}, None, None, False), ({"data-shot": "x"}, None, None, False),
    ({"download": ""}, None, None, False), ({}, None, {"data-codewin": "mid"}, False),
    ({}, None, None, True)])
def test_link_click_leaves_alone(attrs, ev, body, phone):
    assert _click(attrs, ev, body, phone=phone) == [[], 0]


def test_menu_shortcuts_follow_the_same_rule():
    """셸 메뉴의 「바로가기」에 선 관제소 화면도 따로 창이다 — 셸 몸이 표지를 싣고, `g` 글쇠도 누름과 같은 길을 먼저 묻는다."""
    ui.set_popout(True, "wide")
    assert 'data-linkwin="wide"' in re.search(r"<body[^>]*>", desk.render_shell("/issues")).group(0)
    ui.set_popout(True, "wide", "window", "page")
    assert "data-linkwin" not in re.search(r"<body[^>]*>", desk.render_shell("/issues")).group(0)
    assert _click({"href": "https://x/wd/webpush", "data-ext": ""}) == [["wd-pop-webpush"], 1]
    assert "window.wdPopout.follow(a)" in str(ui.KEYS_JS)
