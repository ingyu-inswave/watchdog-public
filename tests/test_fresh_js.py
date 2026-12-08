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


def test_select_without_a_marked_option_defaults_to_the_first_choosable_one():
    """서버가 `selected` 를 안 단 홑 고르기 칸은 브라우저가 첫 고를 수 있는 보기를 고른다 — 그대로면 손대지 않은 것이다
    (이슈 #20045, 이슈 상세 「세션 붙이기」 칸 때문에 화면이 스스로 다시 읽지 않았다)."""
    def sel(picked, first="", extra="", n=3):
        ops = ", ".join("{selected:%s, defaultSelected:false%s}" % ("true" if i == picked else "false", first if i == 0 else "")
                        for i in range(n))
        return _call('P.dirty({tagName:"SELECT", options:[%s]%s})' % (ops, extra))
    assert sel(0) is False                                                    # 손대지 않았다
    assert sel(1) is True                                                     # 다른 보기를 골랐다
    assert sel(None, n=0) is False                                            # 보기가 없는 칸
    for off in (", disabled:true", ', parentNode:{tagName:"OPTGROUP", disabled:true}'):
        assert sel(1, first=off) is False                                     # 못 고르는 첫 보기는 브라우저가 건너뛴다
        assert sel(2, first=off) is True
    for many in (", multiple:true", ", size:4"):                              # 브라우저가 대신 고르지 않는 칸
        assert sel(None, extra=many) is False
        assert sel(0, extra=many) is True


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


# ── 되살아난 뒤 다시 받기(이슈 #20060 판 2) ─────────────────────────────────────────

def test_cached_back_is_a_back_forward_served_from_cache():
    """뒤로가기 캐시를 놓친 뒤로가기 — 이동 방식이 back_forward 이고 본문이 캐시에서 왔을 때만."""
    rows = [
        ({"type": "back_forward", "deliveryType": "cache", "transferSize": 300}, True),
        ({"type": "back_forward", "deliveryType": "", "transferSize": 0}, True),
        ({"type": "back_forward", "transferSize": 0}, True),
        ({"type": "back_forward", "deliveryType": "", "transferSize": 5120}, False),   # 서버에서 받았다
        ({"type": "back_forward"}, False),                                             # transferSize 없는 옛 브라우저
        ({"type": "navigate", "deliveryType": "cache", "transferSize": 0}, False),
        ({"type": "reload", "transferSize": 0}, False),
    ]
    for nav, want in rows:
        assert _call(f"P.cachedBack({json.dumps(nav)})") is want, nav
    assert _call("P.cachedBack(null)") is False and _call("P.cachedBack(undefined)") is False


def test_step_without_last_skips_the_gap_but_not_busy():
    """nogap 은 `step` 에 last=null 을 넘기는 것 — 5초 묶음은 건너뛰고 바쁨은 그대로 줄이다."""
    assert _call('P.step("", null, 3000, false)') == {"act": "refresh", "delay": 0}
    assert _call('P.step("", 1000, 3000, false)') == {"act": "refresh", "delay": 3000}   # 같은 순간 묶음이면 기다린다
    for w in ("dirty", "focus", "sheet", "pending", "grace"):
        assert _call(f'P.step("{w}", null, 3000, false)') == {"act": "bar", "delay": 0}, w


# 값이 남는 sessionStorage — 마지막 다시 받기 시각(wd.fresh.at)을 미리 심는다
_SS_PRE = r"""
var _ss = {};
sessionStorage = {getItem: function(k){ return k in _ss ? _ss[k] : null; },
                  setItem: function(k, v){ _ss[k] = String(v); }, removeItem: function(k){ delete _ss[k]; }};
var refreshed = 0, barShown = 0;
window.wdFresh = {refresh: function(){ refreshed++; }};
var _el = {setAttribute: function(){}, addEventListener: function(){}, appendChild: function(){}};
document.createElement = function(t){ if (t === 'div') barShown++; return _el; }; document.body.insertBefore = function(){};
function show(){ (H.win.pageshow || []).forEach(function(f){ f({persisted: true, timeStamp: 1}); }); }
"""


def test_restored_page_refreshes_now_despite_recent_touch_and_refresh():
    """떠나기 전 누른 손가락(2초 안)과 방금 다시 받은 시각(5초 안)이 문서와 함께 되살아나도 바로 다시 받는다."""
    o = _live_move(_SS_PRE, """
        _ss['wd.fresh.at'] = JSON.stringify({p: '/x', t: Date.now()});
        fire(H.doc, 'pointerdown');
        show(); await tick(); o.refreshed = refreshed; o.bar = barShown;
    """)
    assert o == {"refreshed": 1, "bar": 0}


def test_restored_refresh_leaves_the_five_second_window_closed():
    """되살아난 뒤 다시 받기는 5초 묶음을 열지 않는다 — 떠날 때 beacon 으로 나간 답이 그 받기보다 늦게 닿아 곧이어 밀려온
    변경도 바로 받는다(신선도 하네스 s3a). 그 밖의 다시 받기는 지금처럼 묶음을 연다."""
    o = _live_move(_SS_PRE, """
        show(); await tick(); o.at = _ss['wd.fresh.at'] || null;
        window.wdFresh.check('push'); await tick(); o.after = refreshed;
        window.wdFresh.check('push'); await tick(); o.at2 = !!_ss['wd.fresh.at'];
    """)
    assert o == {"at": None, "after": 2, "at2": True}


def test_restored_page_clears_a_pending_timer_and_refreshes_once():
    """5초 묶음에 걸려 잡혀 있던 다시 받기는 지우고 0 으로 다시 건다 — 한 번만 받는다."""
    o = _live_move(_SS_PRE, """
        _ss['wd.fresh.at'] = JSON.stringify({p: '/x', t: Date.now()});
        window.wdFresh.check('push'); await tick(); o.before = refreshed;
        show(); await tick(); o.after = refreshed;
    """)
    assert o == {"before": 0, "after": 1}


def test_restored_page_still_defers_to_the_bar_when_typing():
    """친 글이 있으면 되살아나도 다시 받지 않고 「새 변경 있음」 줄을 세운다."""
    o = _live_move(_SS_PRE, """
        var ta = {tagName: 'TEXTAREA', value: '친 글', defaultValue: ''};
        document.querySelectorAll = function(q){ return q.indexOf('textarea') >= 0 ? [ta] : []; };
        show(); await tick(); o.refreshed = refreshed; o.bar = barShown;
        console.log(JSON.stringify(o)); process.exit(0);   // 줄의 한가함 재기(setInterval)가 node 를 붙든다
    """)
    assert o == {"refreshed": 0, "bar": 1}


def _nav_pre(nav):
    return (r"""
window.performance = {getEntriesByType: function(t){ return t === 'navigation' ? [""" + json.dumps(nav) + r"""] : []; },
                      getEntriesByName: function(n){ return n === 'first-contentful-paint' ? [{startTime: 120.4}] : []; },
                      now: function(){ return 1016; }};
globalThis.fetch = window.fetch = function(u){ calls.push(u); return Promise.resolve({status: 200, json: function(){
  return Promise.resolve({seq: 0, boot: 'b', kinds: [], iids: [], wait: 1}); }}); };
""" + _SS_PRE)


def test_cached_back_on_first_load_refreshes_once_after_the_move_line():
    """뒤로가기 캐시를 놓쳐 캐시 저장본으로 실린 뒤로가기는 첫 실림에서 다시 받는다 — 재는 줄은 지금처럼 how:back·bf:0."""
    o = _live_move(_nav_pre({"type": "back_forward", "transferSize": 0, "responseStart": 3}), """
        _ss['wd.fresh.at'] = JSON.stringify({p: '/x', t: Date.now()});
        await tick(); o.calls = calls.slice(); o.refreshed = refreshed;
    """)
    assert o["refreshed"] == 1
    assert len(o["calls"]) == 1 and "how%3Aback%2Cbf%3A0" in o["calls"][0]


def test_server_served_back_or_open_does_not_refresh_on_load():
    for nav in ({"type": "back_forward", "transferSize": 4096, "responseStart": 30},
                {"type": "navigate", "transferSize": 0, "responseStart": 30}):
        o = _live_move(_nav_pre(nav), "await tick(); o.refreshed = refreshed;")
        assert o == {"refreshed": 0}, nav


def test_restore_wiring_strings():
    src = str(ui.FRESH_JS)
    i = src.index("window.addEventListener('pageshow'")
    handler = src[i:src.index("});", i)]
    assert "lastTouch=null" in handler and "F.check('back',false,true)" in handler
    assert src.count("F.check('back',false,true)") == 2          # pageshow 와 첫 실림(backCheck)
    assert "cachedBack(nav)" in src


# 되살아난 그림이 선 뒤에 다시 받는다(이슈 #20060 판 3 back-nav 재기) — 그림 틀을 손으로 돌리는 창
_RAF_PRE = _SS_PRE + r"""
var frames = [];
window.requestAnimationFrame = function(f){ frames.push(f); return frames.length; };
function frame(){ var q = frames; frames = []; q.forEach(function(f){ f(16); }); }
"""


def test_restored_page_refreshes_after_its_second_frame():
    """미리 지어 둔 화면은 다시 받기가 0.1초 안에 와 되살아난 그림을 앞지른다 — 두 번째 그림 틀 뒤에 받는다."""
    o = _live_move(_RAF_PRE, """
        show(); await tick(); o.none = refreshed;
        frame(); await tick(); o.one = refreshed;
        frame(); await tick(); o.two = refreshed;
        frame(); await tick(); o.three = refreshed;
        await new Promise(function(r){ setTimeout(r, 300); }); o.late = refreshed;
        console.log(JSON.stringify(o)); process.exit(0);
    """)
    assert o == {"none": 0, "one": 0, "two": 1, "three": 1, "late": 1}   # 0.25초 그물은 한 번 더 받지 않는다


def test_restored_hidden_page_refreshes_after_quarter_second_without_frames():
    """가려진 창은 그림 틀이 안 온다 — 0.25초에 받는다."""
    o = _live_move(_RAF_PRE, """
        show(); await tick(); o.early = refreshed;
        await new Promise(function(r){ setTimeout(r, 300); }); o.late = refreshed;
        console.log(JSON.stringify(o)); process.exit(0);
    """)
    assert o == {"early": 0, "late": 1}


def test_bfcache_hidden_page_holds_refresh_until_restored_paint():
    """되살아날 때 visibilitychange 가 pageshow 보다 먼저 와 묻기(resume)의 답이 그림을 앞선다 — 뒤로가기 캐시에 든 문서는
    두 번째 그림 틀까지 다시 받지 않고, 그 뒤 한 번만 받는다. 캐시에 안 든 pagehide 는 붙들지 않는다."""
    o = _live_move(_RAF_PRE, """
        (H.win.pagehide || []).forEach(function(f){ f({persisted: true}); });
        window.wdFresh.check('tab'); await tick(); o.held = refreshed;
        show(); frame(); await tick(); o.oneFrame = refreshed;
        frame(); await tick(); o.painted = refreshed;
        window.wdFresh.check('push', true); await tick(); o.released = refreshed;
        (H.win.pagehide || []).forEach(function(f){ f({persisted: false}); });
        window.wdFresh.check('push', true); await tick(); o.notHeld = refreshed;
        console.log(JSON.stringify(o)); process.exit(0);
    """)
    assert o == {"held": 0, "oneFrame": 0, "painted": 1, "released": 2, "notHeld": 3}
