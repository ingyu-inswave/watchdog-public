"""web/fresh.js(이슈 #20004 설계 2.2·2.5·2.6) — 순수 함수는 node 위 최소 가짜 DOM 으로(test_decpanel_js.py 와 같은 방식),
DOM 연결은 글자 단언과 라이브 하네스(tests/live/fresh/)로 잰다. node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — fresh.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
var noop = function(){};
var _attrs = {};
var document = {addEventListener: noop, querySelector: function(){ return null; },
                querySelectorAll: function(){ return []; }, documentElement: {}, visibilityState: 'hidden',
                body: {getAttribute: function(k){ return _attrs[k] || null; }}};
var window = {addEventListener: noop, location: {pathname: '/x', search: ''}};
window.top = {};
var localStorage = {getItem: function(){ return null; }, setItem: noop, removeItem: noop};
var sessionStorage = localStorage;
"""


def _call(expr):
    return _node(_HARNESS + str(ui.FRESH_JS) + "\nvar P = window.wdFresh.pure;\nconsole.log(JSON.stringify(" + expr + "));")


def test_wants_filters_by_screen_words():
    ev = {"kinds": ["decisions"], "iids": [7]}
    assert _call(f'P.wants(["issues","decisions"], {json.dumps(ev)})') is True
    assert _call(f'P.wants(["issues"], {json.dumps(ev)})') is False
    assert _call(f'P.wants(["issue:7"], {json.dumps(ev)})') is True
    assert _call(f'P.wants(["issue:8"], {json.dumps(ev)})') is False
    assert _call('P.wants([], {"kinds":["*"],"iids":[]})') is False        # 속성 없는 화면은 미는 변경을 안 본다
    assert _call('P.wants(["issue:8"], {"kinds":["*"],"iids":[]})') is True  # 기동이 바뀌었거나 고리를 놓쳤다
    assert _call('P.words("  issues   issue:12 ")') == ["issues", "issue:12"]


def test_dirty_compares_against_defaults():
    assert _call('P.dirty({tagName:"TEXTAREA", value:"글", defaultValue:""})') is True
    assert _call('P.dirty({tagName:"INPUT", type:"text", value:"a", defaultValue:"a"})') is False
    assert _call('P.dirty({tagName:"INPUT", type:"hidden", value:"x", defaultValue:""})') is False
    assert _call('P.dirty({tagName:"INPUT", type:"checkbox", checked:true, defaultChecked:false})') is True
    assert _call('P.dirty({tagName:"SELECT", options:[{selected:false, defaultSelected:true}, {selected:true, defaultSelected:false}]})') is True


def test_busy_reasons_in_order_and_touch_window():
    base = {"dirty": False, "focus": False, "sheet": False, "pending": 0, "grace": False, "touchAgo": None}
    assert _call(f"P.busyWhy({json.dumps(base)})") == ""
    assert _call(f"P.busyWhy({json.dumps(dict(base, dirty=True, focus=True))})") == "dirty"
    assert _call(f"P.busyWhy({json.dumps(dict(base, grace=True))})") == "grace"
    assert _call(f"P.busyWhy({json.dumps(dict(base, pending=1))})") == "pending"
    assert _call(f"P.busyWhy({json.dumps(dict(base, touchAgo=1999))})") == "touch"
    assert _call(f"P.busyWhy({json.dumps(dict(base, touchAgo=2000))})") == ""


def test_refresh_is_coalesced_to_one_per_five_seconds():
    assert _call("P.delay(null, 1000)") == 0
    assert _call("P.delay(1000, 2000)") == 4000
    assert _call("P.delay(1000, 7000)") == 0


def test_step_bars_when_busy_and_coalesces_when_idle():
    assert _call('P.step("dirty", null, 0, false)') == {"act": "bar", "delay": 0}
    assert _call('P.step("", 1000, 3000, false)') == {"act": "refresh", "delay": 3000}
    assert _call('P.step("focus", 1000, 1500, true)') == {"act": "refresh", "delay": 0}   # 줄을 눌렀다


def test_only_the_visible_focused_top_window_with_words_waits():
    assert _call('P.shouldWait(true, true, true, ["issues"])') is True
    assert _call('P.shouldWait(false, true, true, ["issues"])') is False       # 패널 iframe
    assert _call('P.shouldWait(true, false, true, ["issues"])') is False       # 가려진 탭
    assert _call('P.shouldWait(true, true, false, ["issues"])') is False       # 포커스 없는 데스크톱 창(최종 리뷰 I3)
    assert _call('P.shouldWait(true, true, true, [])') is False                # 속성 없는 화면


# 처리기를 모아 두고 손으로 부르는 가짜 창 — 포커스와 긴 대기 연결(최종 리뷰 I3)
_LIVE = r"""
var H = {win: {}, doc: {}}, calls = [], aborted = 0, focus = false;
function on(m){ return function(k, f){ (m[k] = m[k] || []).push(f); }; }
function fire(m, k){ (m[k] || []).forEach(function(f){ f({}); }); }
var attrs = {'data-fresh': 'issues', 'data-fresh-seq': '0', 'data-fresh-boot': 'b'};
var document = {addEventListener: on(H.doc), querySelector: function(){ return null; },
                querySelectorAll: function(){ return []; }, documentElement: {}, visibilityState: 'visible',
                readyState: 'complete', hasFocus: function(){ return focus; },
                body: {getAttribute: function(k){ return attrs[k] || null; }}};
var store = {getItem: function(){ return null; }, setItem: function(){}, removeItem: function(){}};
var localStorage = store, sessionStorage = store;
function fakeFetch(u, o){
  calls.push(u);
  if (o && o.signal) o.signal.addEventListener('abort', function(){ aborted++; });
  return new Promise(function(res){
    if (u.indexOf('wait=1') < 0) res({status: 200, json: function(){
      return Promise.resolve({seq: 0, boot: 'b', kinds: [], iids: [], wait: 1}); }});
  });
}
globalThis.fetch = fakeFetch;
var window = {addEventListener: on(H.win), location: {pathname: '/x', search: '', hash: ''}, fetch: fakeFetch,
              AbortController: AbortController};
window.top = window;
var tick = function(){ return new Promise(function(r){ setTimeout(r, 20); }); };
"""


def _live(steps):
    return _node(_LIVE + str(ui.FRESH_JS) + "\n(async function(){ var o = {};\n" + steps
                 + "\nconsole.log(JSON.stringify(o)); })();")


def test_unfocused_window_holds_no_long_wait_until_focus():
    o = _live("""
        await tick(); o.atLoad = calls.slice();
        focus = true; fire(H.win, 'focus'); await tick(); o.afterFocus = calls.slice();
        fire(H.win, 'focus'); await tick(); o.focusAgain = calls.length;
        focus = false; fire(H.win, 'blur'); await tick(); o.abortedOnBlur = aborted;
        focus = true; fire(H.win, 'focus'); await tick(); o.refocus = calls.length;
        fire(H.win, 'blur'); await tick(); o.abortedIframeBlur = aborted;
    """)
    assert o["atLoad"] == []                                  # 포커스 없이 열린 창은 연결을 쥐지 않는다
    assert o["afterFocus"] == ["/fresh?since=0&boot=b", "/fresh?since=0&boot=b&wait=1"]   # 한 번 묻고 잇는다
    assert o["focusAgain"] == 2                               # 이미 기다리는 중이면 겹쳐 걸지 않는다
    assert o["abortedOnBlur"] == 1                            # 포커스를 잃으면 놓는다
    assert o["refocus"] == 4
    assert o["abortedIframeBlur"] == 1                        # 포커스가 문서 안(패널 iframe)에 남았으면 그대로


def test_hold_puts_off_the_reload_until_it_ends():
    """「되돌리기」 알림이 서 있는 동안(`F.hold`) 스스로 다시 받지 않고, 풀면 다시 받는다(이슈 #20028)."""
    o = _live("""
        var n = 0, el = {setAttribute: function(){}, addEventListener: function(){}, appendChild: function(){}};
        window.wdFresh.refresh = function(){ n++; };
        document.createElement = function(){ return el; }; document.body.insertBefore = function(){};
        window.wdFresh.hold(10000); window.wdFresh.check('push'); await tick(); o.held = n;
        window.wdFresh.hold(0); window.wdFresh.check('push'); await tick(); o.freed = n;
    """)
    assert o == {"held": 0, "freed": 1}


def test_focus_busy_is_only_text_entry():
    assert _call('P.focusBusy("TEXTAREA", "", false)') is True
    assert _call('P.focusBusy("INPUT", "text", false)') is True
    assert _call('P.focusBusy("INPUT", "search", false)') is True
    assert _call('P.focusBusy("INPUT", "date", false)') is True
    assert _call('P.focusBusy("DIV", "", true)') is True                  # contenteditable
    for t in ("radio", "checkbox", "range", "color", "submit", "button", "hidden"):
        assert _call(f'P.focusBusy("INPUT", "{t}", false)') is False, t   # 누르면 끝나는 칸(최종 리뷰 I2)
    assert _call('P.focusBusy("SELECT", "select-one", false)') is False   # 바뀐 값은 dirty 가 잡는다
    assert _call('P.focusBusy("A", "", false)') is False


def test_only_a_marked_overlay_target_is_an_open_sheet():
    assert _call('P.sheetTarget(true, "fixed")') is True              # 폰 #iset 아래 시트
    assert _call('P.sheetTarget(true, "static")') is False            # 데스크톱 #iset 은 옆 칸이다
    assert _call('P.sheetTarget(false, "static")') is False           # #idec·#req 같은 절 앵커
    assert _call('P.sheetTarget(false, "fixed")') is False


def test_dirty_still_counts_a_changed_radio_outside_ignored_parts():
    """넓은 「숨은 칸은 뺀다」 규칙을 쓰지 않는다 — 고른 값·친 글은 dirty 로 남고, 빼는 것은 `[data-fresh-ignore]` 안뿐이다."""
    assert _call('P.dirty({tagName:"INPUT", type:"radio", checked:true, defaultChecked:false})') is True
    assert _call('P.dirty({tagName:"TEXTAREA", value:"숨은 탭에 친 글", defaultValue:"", hidden:true})') is True
    src = str(ui.FRESH_JS)
    assert "closest('[data-fresh-ignore]')" in src
    assert "offsetParent" not in src and "display" not in src         # 보이는지로 거르지 않는다


def test_shell_wiring_strings():
    src = str(ui.FRESH_JS)
    assert ui.FRESH_JS in ui.SHELL_JS_PARTS and ui.SHELL_JS_PARTS[-1] == ui.FRESH_JS
    for s in ("pageshow", "visibilitychange", "pagehide", "/fresh?since=", "wait=1", "AbortController",
              "새 변경 있음 · 눌러서 새로 고침", "location.reload()", "wd.freshnote", "data-fresh-ignore",
              "hasFocus", "'blur'", "'focus'", "data-sheet-target", "data-fresh-ok", "data-fresh-hold",
              "/fresh?move=", "first-contentful-paint", "keepalive:true"):
        assert s in src, s
    assert "graceOn" in ui.KEYS_JS


def test_stay_result_needs_a_real_redirect():
    post = "https://h/issues/5/set"
    assert _call(f'P.stayResult({{ok:true, redirected:true, url:"https://h/issues/5?back=%2Fissues"}}, "{post}")') == "go"
    assert _call(f'P.stayResult({{ok:true, redirected:false, url:"{post}"}}, "{post}")') == "native"   # 서버가 그린 실패·게이트
    assert _call(f'P.stayResult({{ok:false, status:400, redirected:false, url:"{post}"}}, "{post}")') == "fail"
    assert _call(f'P.stayResult(null, "{post}")') == "fail"


def test_stay_wiring_strings():
    src = str(ui.FRESH_JS)
    for s in ("data-stay", "data-stay-native", "URLSearchParams", "redirect:'follow'", "location.replace(",
              "requestSubmit", "data-sheet", "못 보냈다 — 다시 눌러 주세요"):
        assert s in src, s


def test_pending_answers_expire_after_sixty_seconds():
    raw = json.dumps([{"iid": 5, "did": 9, "t": 1000}, {"iid": 6, "did": 10, "t": 50000}, {"bad": 1}])
    assert _call(f"P.pendLoad({json.dumps(raw)}, 61000)") == [{"iid": 6, "did": 10, "t": 50000}]
    assert _call('P.pendLoad("{not json", 0)') == []
    assert _call('P.pendPut([{"iid":5,"did":9,"t":1}], 5, 9, 2)') == [{"iid": 5, "did": 9, "t": 2}]
    assert _call('P.pendDrop([{"iid":5,"did":9,"t":1},{"iid":6,"did":10,"t":1}], 9)') == [{"iid": 6, "did": 10, "t": 1}]
    assert _call("P.hhmm(new Date(2026, 11, 6, 9, 5))") == "09:05"
    assert _call("P.PEND_MS") == 60000


def test_mark_text_is_the_fixed_copy():
    assert _call('P.markText("sending")') == "답함 · 보내는 중"
    assert _call('P.markText("saved", new Date(2026, 11, 6, 14, 3))') == "저장됨 14:03"
    assert _call('P.markText(null)') == ""


def test_mark_wiring_strings():
    src = str(ui.FRESH_JS)
    for s in ("wd.pendans", "data-ask-iid", "data-fr-head", "fr-mark", "fr-pend", "storage", " 결정 저장됨 "):
        assert s in src, s
    assert "답함 · 보내는 중" in ui.DECIDE_JS and "못 보냈다 — 다시 눌러 주세요" in ui.DECIDE_JS
    assert "pendPut" in ui.DECIDE_JS and "pendDone" in ui.DECIDE_JS


# ── 재는 줄(이슈 #20060 설계 2.1) ─────────────────────────────────────────────────

def test_move_words_and_line():
    assert _call('P.movePage("/", "")') == "now"
    assert _call('P.movePage("/issues", "")') == "issues"
    assert _call('P.movePage("/issues/12", "")') == "issue"
    assert _call('P.movePage("/w/c/a/issues/12/talk", "/w/c/a")') == "talk"      # 사외 길 접두를 뗀다
    assert _call('P.movePage("/w/c/a", "/w/c/a")') == "now"
    assert _call('P.movePage("/issues/12/report", "")') == "other"
    for p in ("merge", "decisions", "code"):
        assert _call(f'P.movePage("/{p}", "")') == p
    assert _call('P.moveHow("back_forward", false)') == "back"
    assert _call('P.moveHow("reload", false)') == "reload"
    assert _call('P.moveHow("prerender", false)') == "open"
    assert _call('P.moveHow("navigate", true)') == "back"
    assert _call('P.moveHow("reload", false, true)') == "auto"      # 스스로 건 다시 받기는 사람 다시 받기와 가른다
    assert _call('P.moveHow("navigate", false, true)') == "open"
    assert _call('P.moveMark("issue", "open", false, 120.4, 41.6)') == "page:issue,how:open,bf:0,paint:120,ttfb:42"
    assert _call('P.moveMark("issue", "back", true, null, -1)') == "page:issue,how:back,bf:1,paint:-,ttfb:-"
    assert _call('P.moveMark("now", "open", false, 600000.6, NaN)') == "page:now,how:open,bf:0,paint:-,ttfb:-"


# 성능 API 와 답하는 fetch 를 단 위층 창 — 재는 줄(이슈 #20060). 답에 kinds:['*'] 를 실어도 다시 받기가 안 불려야 한다.
_MOVE_PRE = r"""
var refreshed = 0;
window.location.pathname = '/w/issues/12'; window.WD_BASE = '/w';
window.performance = {getEntriesByType: function(t){ return t === 'navigation' ? [{type: 'navigate', responseStart: 41.6}] : []; },
                      getEntriesByName: function(n){ return n === 'first-contentful-paint' ? [{startTime: 120.4}] : []; },
                      now: function(){ return 1016; }};
window.wdFresh = {refresh: function(){ refreshed++; }};
globalThis.fetch = window.fetch = function(u){ calls.push(u); return Promise.resolve({status: 200, json: function(){
  return Promise.resolve({seq: 9, boot: 'z', kinds: ['*'], iids: [], wait: 1}); }}); };
"""


def _live_move(pre, steps):
    return _node(_LIVE + pre + str(ui.FRESH_JS) + "\n(async function(){ var o = {};\n" + steps
                 + "\nconsole.log(JSON.stringify(o)); })();")


def test_move_line_once_per_show_and_never_refreshes():
    o = _live_move(_MOVE_PRE, """
        await tick(); o.first = calls.slice(); o.refreshFirst = refreshed;
        (H.win.pageshow || []).forEach(function(f){ f({persisted: true, timeStamp: 1000}); });
        await tick(); o.after = calls.slice(); o.refreshed = refreshed;
        (H.win.pageshow || []).forEach(function(f){ f({persisted: false}); });
        await tick(); o.final = calls.length;
    """)
    m1 = "/w/fresh?move=page%3Aissue%2Chow%3Aopen%2Cbf%3A0%2Cpaint%3A120%2Cttfb%3A42"
    m2 = "/w/fresh?move=page%3Aissue%2Chow%3Aback%2Cbf%3A1%2Cpaint%3A16%2Cttfb%3A-"
    assert o["first"] == [m1] and o["refreshFirst"] == 0     # 한 줄, 답은 안 읽는다, 긴 대기 없음
    assert o["after"] == [m1, m2] and o["refreshed"] == 1    # 되살아남 한 줄 — 다시 받기 1번은 pageshow 몫이다
    assert o["final"] == 2                                   # 되살아나지 않은 pageshow 는 안 싣는다


def test_move_line_only_from_top_window():
    o = _live_move(_MOVE_PRE + "window.top = {};", "await tick(); o.n = calls.length;")
    assert o == {"n": 0}                                     # 패널 iframe(chrome=0)은 안 싣는다
