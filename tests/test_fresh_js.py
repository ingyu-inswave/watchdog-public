"""web/fresh.js(이슈 #20004 설계 2.2·2.5·2.6) — 순수 함수는 node 위 최소 가짜 DOM 으로(test_decpanel_js.py 와 같은 방식),
DOM 연결은 글자 단언과 라이브 하네스(tests/live/fresh/)로 잰다. node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui


_SRC = str(ui.KEEP_JS) + "\n" + str(ui.FRESH_JS)          # 셸 번들처럼 — 친 칸인지의 규칙은 `web/keep.js` 가 든다(이슈 #20683)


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
    return _node(_HARNESS + _SRC + "\nvar P = window.wdFresh.pure;\nconsole.log(JSON.stringify(" + expr + "));")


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
    assert _call(f"P.busyWhy({json.dumps(dict(base, leaving=True))})") == "leaving"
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


# 한 박자 — 5ms 타이머 네 번을 이어 건다. 20ms 하나로 기다리면 부하로 node 가 그만큼 멈춘 날, 제품이 0ms 타이머를 이어 건 일의 둘째보다
# 먼저 깨어 「아직 안 했다」로 읽는다(이슈 #20696). 이어 걸면 한 번 깰 때마다 그 사이 걸린 짧은 타이머가 한 단씩 먼저 돈다.
_TICK = r"""
var tick = async function(){ for (var i = 0; i < 4; i++) await new Promise(function(r){ setTimeout(r, 5); }); };
"""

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
""" + _TICK


def _live(steps):
    return _node(_LIVE + _SRC + "\n(async function(){ var o = {};\n" + steps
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


def test_leaving_page_is_not_reloaded_until_the_move_ends():
    """이동이 시작되면(`beforeunload` — 링크·낸 폼·스크립트 이동) 스스로 다시 받지 않고 줄을 세운다(이슈 #20132 — 결정 되돌림을 `u` 로
    눌렀을 때 밀려온 변경의 새로 고침이 대화 카드로 가는 이동을 취소했다). 묶음에 걸려 기다리던 받기도 같다. 되살아나면 풀린다."""
    o = _live_move(_SS_PRE, """
        _ss['wd.fresh.at'] = JSON.stringify({p: '/x', t: Date.now() - 4950});   // 50ms 뒤에 받을 것이 잡혀 있다
        window.wdFresh.check('push');
        fire(H.win, 'beforeunload');
        await tick(); await tick(); await tick(); await tick(); await tick(); o.timer = refreshed;
        window.wdFresh.check('push'); await tick(); o.push = refreshed; o.bar = barShown;
        show(); await tick(); o.back = refreshed;
        console.log(JSON.stringify(o)); process.exit(0);
    """)
    assert o == {"timer": 0, "push": 0, "bar": 1, "back": 1}


def test_move_that_stays_here_frees_the_reload_after_a_minute():
    """내려받기처럼 문서가 남는 이동 뒤에는 60초가 지나면 다시 받는다 — 영영 낡은 채로 서지 않는다."""
    o = _live_move(_SS_PRE, """
        var real = Date.now, off = 0; Date.now = function(){ return real() + off; };
        fire(H.win, 'beforeunload');
        off = 59000; o.before = window.wdFresh.leaving();
        off = 61000; o.after = window.wdFresh.leaving();
        window.wdFresh.check('push'); await tick(); o.refreshed = refreshed;
    """)
    assert o == {"before": True, "after": False, "refreshed": 1}


def test_own_reload_and_asked_unload_are_not_leaving():
    """제 새로 고침이 부른 `beforeunload` 는 떠남이 아니다 — 세면 잇달아 밀려온 변경이 갈아 치우는 중인 화면에 줄을 세운다.
    한 창 여러 칸의 셸이 물어보려고 만든 사건(`isTrusted` 거짓, web/desk.js)도 떠남이 아니다."""
    o = _live_move(_SS_PRE, """
        delete window.wdFresh.refresh;
        var n = 0; window.location.reload = function(){ n++; fire(H.win, 'beforeunload'); };
        window.wdFresh.check('push'); await tick(); o.reloads = n; o.own = window.wdFresh.leaving();
        H.win.beforeunload.forEach(function(f){ f({isTrusted: false}); }); o.asked = window.wdFresh.leaving();
        fire(H.win, 'beforeunload'); o.real = window.wdFresh.leaving();
    """)
    assert o == {"reloads": 1, "own": False, "asked": False, "real": True}


def test_slot_timer_waits_while_the_page_is_leaving():
    """한 창 여러 칸의 칸을 간격마다 다시 싣는 타이머(web/slot.js)도 떠나는 중에는 쉰다. 머지 큐 타이머(web/mq.js)는 같은 물음을 글자로 잰다."""
    o = _node("""
        var every = null, n = 0, go = false;
        var setInterval = function(f){ every = f; };
        var location = {reload: function(){ n++; }, href: 'https://x/'};
        var document = {addEventListener: function(){}, readyState: 'complete', hidden: false, querySelector: function(){ return null; },
                        body: {getAttribute: function(){ return '30'; }}};
        var window = {wdFresh: {leaving: function(){ return go; }}}; window.parent = window;
    """ + str(ui.SLOT_JS) + """
        var o = {}; go = true; every(); o.going = n; go = false; every(); o.still = n; delete window.wdFresh; every(); o.without = n;
        console.log(JSON.stringify(o));
    """)
    assert o == {"going": 0, "still": 1, "without": 2}
    mq = str(ui.MQ_JS)
    at = mq.index("window.wdFresh.leaving()")
    assert mq.index("data-mqreload") < at < mq.index("location.reload()", at)


def test_summary_and_review_jobs_wait_while_the_page_is_leaving():
    """일이 끝나면 저절로 새로 고치거나 옮기는 자리(요약 중인 이슈 상세, 리뷰 작업 화면)도 떠나는 중에는 기다렸다가 한다."""
    import issue_summary
    pre = """
        var q = [], n = 0, go = true;
        var setTimeout = function(f){ q.push(f); };
        var location = {reload: function(){ n++; }, replace: function(){ n++; }};
        var window = {wdFresh: {leaving: function(){ return go; }}};
        var fetch = function(){ return Promise.resolve({json: function(){ return {state: 'done'}; }}); };
        var document = {addEventListener: function(){}, querySelector: function(){ return {getAttribute: function(k){
          return {'data-rvjob': '/j', 'data-go': '1', 'data-state': 'done', 'data-next': '/n'}[k] || ''; }}; }};
        var history = {replaceState: function(){}};
    """
    run = """
        ;(async function(){ var o = {}, w = function(){ return new Promise(function(r){ setImmediate(r); }); };
        q.shift()(); await w(); o.going = n; go = false; q.shift()(); await w(); o.then = n; console.log(JSON.stringify(o)); })();
    """
    for js in (issue_summary._poll_js(7), str(ui._web("rvjob.js"))):
        assert _node(pre + js + run) == {"going": 0, "then": 1}, js[:80]
    wt = str(ui._web("wt.js"))
    assert wt.index("function wtBusy()") < wt.index("window.wdFresh.leaving()") < wt.index("function wtTopLine()")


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


def test_stay_result_reads_the_login_page_as_not_received():
    """팀 서버는 로그인이 끊긴 요청을 `302 /login` 으로 돌려보내고 그 화면은 200 이다(이슈 #20683). 관제소 주소 안으로 돌려보낸 것만 받아짐이다."""
    def go(base, url):
        return _call(f'(window.WD_BASE={json.dumps(base)}, P.stayResult({{ok:true, redirected:true, url:"https://h{url}"}}, "https://h{base}/issues/5/log"))')
    assert [go("", u) for u in ("/login?next=%2Fissues%2F5", "/login", "/login/")] == ["native"] * 3
    assert [go("", u) for u in ("/issues/5#log3", "/", "/loginfo", "/issues?back=/login")] == ["go"] * 4
    b = "/w/c/kim"
    assert [go(b, u) for u in ("/w/login?next=x", "/login", "/w/c/kimlee/issues/5", "/w/", b + "/login")] == ["native"] * 5
    assert [go(b, u) for u in (b + "/issues/5?x=1", b, b + "/")] == ["go"] * 3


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
    return _node(_LIVE + pre + _SRC + "\n(async function(){ var o = {};\n" + steps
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


def test_tick_outlasts_a_stalled_node():
    """기계가 바빠 node 가 멈춰 있던 만큼 타이머가 한꺼번에 밀려도 한 박자가 이어 건 0ms 타이머 셋보다 늦게 끝난다."""
    o = _live_move("", """
        var n = 0, step = function(){ if (++n < 3) setTimeout(step, 0); };
        setTimeout(step, 0); var t = tick(), end = Date.now() + 60; while (Date.now() < end); await t; o.n = n;
    """)
    assert o == {"n": 3}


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


# ── 뿌리 갈기(이슈 #20200 판 1 작업 4) — 같은 주소를 받아 뿌리 하나만 간다 ─────────────────────────────
# 가짜 DOM 나무 — 뿌리([data-fresh-root])·경고(.fresh-stale)·「새 변경 있음」 줄(.fr-bar)만 찾는다. 받기는 G.mode 로 고른다
_GROW_PRE = r"""
function E(tag){ var me = this; this.tagName = tag; this.children = []; this.parentNode = null; this.attrs = {};
  this.className = ''; this.listeners = {}; this.textContent = '';
  this.classList = {contains: function(c){ return (' ' + me.className + ' ').indexOf(' ' + c + ' ') >= 0; }}; }
E.prototype.setAttribute = function(k, v){ this.attrs[k] = String(v); };
E.prototype.getAttribute = function(k){ return k in this.attrs ? this.attrs[k] : null; };
E.prototype.hasAttribute = function(k){ return k in this.attrs; };
E.prototype.appendChild = function(c){ c.parentNode = this; this.children.push(c); return c; };
E.prototype.insertBefore = function(c, ref){ c.parentNode = this; var i = this.children.indexOf(ref);
  if (i < 0) this.children.push(c); else this.children.splice(i, 0, c); return c; };
E.prototype.removeChild = function(c){ this.children.splice(this.children.indexOf(c), 1); c.parentNode = null; };
E.prototype.replaceWith = function(n){ var p = this.parentNode, i = p.children.indexOf(this); p.children[i] = n;
  n.parentNode = p; this.parentNode = null; };
E.prototype.addEventListener = function(k, f){ (this.listeners[k] = this.listeners[k] || []).push(f); };
E.prototype.removeAttribute = function(k){ delete this.attrs[k]; };
Object.defineProperty(E.prototype, 'firstChild', {get: function(){ return this.children[0] || null; }});
function walk(n, pred, out){ n.children.forEach(function(c){ if (pred(c)) out.push(c); walk(c, pred, out); }); return out; }
// 속성 하나짜리 선택자(`[이름]`)만 안다 — 필터 칸을 찾는 `querySelector(All)`
E.prototype.querySelectorAll = function(s){ var m = /^\[([a-z-]+)\]$/.exec(s), k = m && m[1];
  return k ? walk(this, function(c){ return k in c.attrs; }, []) : []; };
E.prototype.querySelector = function(s){ return this.querySelectorAll(s)[0] || null; };
var body = new E('BODY'); body.attrs = {'data-fresh': 'issues', 'data-fresh-seq': '0', 'data-fresh-boot': 'b'};
function rootEl(text){ var r = new E('DIV'); r.attrs['data-fresh-root'] = ''; r.textContent = text; return r; }
var oldRoot = body.appendChild(rootEl('옛 목록'));
var G = {mode: 'ok', hrefs: 0, reloads: 0, events: [], inputs: [], details: [], hold: null};
function q(s){
  var p = s === '[data-fresh-root]' ? function(c){ return c.hasAttribute('data-fresh-root'); }
        : s === '.fresh-stale' ? function(c){ return c.classList.contains('fresh-stale'); } : null;
  return p ? walk(body, p, []) : [];
}
document.body = body;
document.querySelector = function(s){ return q(s)[0] || null; };
document.querySelectorAll = function(s){ return s.indexOf('textarea') >= 0 ? G.inputs : s === 'details[open]' ? G.details : q(s); };
// 답 폼이 든 결정 접이(details.more) — decide.js 가 `#d<번호>` 로 편다. 셸은 폼 든 열린 접이를 시트로 센다
var MORE = {hasAttribute: function(){ return false; }, querySelector: function(s){ return s === 'form' ? {} : null; }};
document.createElement = function(t){ return new E(t.toUpperCase()); };
document.importNode = function(n){ return n; };
document.dispatchEvent = function(e){ G.events.push(e.type + ':' + (e.detail && e.detail.sel)); };
globalThis.DOMParser = function(){ this.parseFromString = function(t){ return {querySelector: function(s){
  return s === '[data-fresh-root]' && t.indexOf('data-fresh-root') >= 0 ? rootEl('새 목록') : null; }}; }; };
window.location.href = 'https://h/w/decisions'; window.location.reload = function(){ G.reloads++; };
var _now = Date.now, ahead = 0; Date.now = function(){ return _now() + ahead; };   // 받는 중인 받기의 나이를 늘린다
G.aborts = 0;
globalThis.fetch = window.fetch = function(u, o){
  if (u !== window.location.href) return new Promise(function(){});      // /fresh 묻기는 답하지 않는다
  G.hrefs++;
  if (G.mode === 'fail') return Promise.reject(new Error('망 끊김'));
  // hold — 답을 손으로 준다. 끊기(signal)는 AbortError 로 거절한다(낡은 연결 위에서 멈춘 받기)
  if (G.mode === 'hold') return new Promise(function(res, rej){ G.hold = res;
    if (o && o.signal) o.signal.addEventListener('abort', function(){ G.aborts++; rej(new Error('AbortError')); }); });
  return Promise.resolve({status: 200, text: function(){ return Promise.resolve('<div data-fresh-root>새 목록</div>'); }});
};
function stale(){ return q('.fresh-stale').length; }
function bars(){ return walk(body, function(c){ return c.className === 'fr-bar'; }, []).length; }
function cur(){ return document.querySelector('[data-fresh-root]'); }
"""


def _grow(steps):
    return _live_move(_GROW_PRE, steps + "\nconsole.log(JSON.stringify(o)); process.exit(0);")


def test_run_prefers_fresh_root_over_reload():
    """화면이 받기(`wdFresh.refresh`)를 안 걸었어도 뿌리(`[data-fresh-root]`)가 있으면 문서를 다시 싣지 않고 뿌리만 간다."""
    o = _grow("""
        window.wdFresh.check('push'); await tick(); await tick();
        o.hrefs = G.hrefs; o.reloads = G.reloads; o.swapped = cur() !== oldRoot; o.text = cur().textContent;
        o.events = G.events;
    """)
    assert o == {"hrefs": 1, "reloads": 0, "swapped": True, "text": "새 목록",
                 "events": ["wd:regrown:[data-fresh-root]"]}


def test_run_still_reloads_without_root_or_refresh():
    o = _grow("""
        oldRoot.parentNode.removeChild(oldRoot);
        window.wdFresh.check('push'); await tick(); await tick(); o.hrefs = G.hrefs; o.reloads = G.reloads;
    """)
    assert o == {"hrefs": 0, "reloads": 1}


def test_regrow_failure_keeps_old_and_warns_once():
    """받기가 되풀이해 실패해도(폰 망 끊김) 옛 뿌리를 두고 경고 하나만 세운다 — 다시 싣기로 물러서지 않는다. 다음 성공에 걷힌다."""
    o = _grow("""
        G.mode = 'fail'; var F = window.wdFresh;
        o.r1 = await F.regrow('[data-fresh-root]'); o.r2 = await F.regrow('[data-fresh-root]');
        o.kept = cur() === oldRoot; o.stale = stale(); o.reloads = G.reloads;
        var w = q('.fresh-stale')[0];
        o.role = w.getAttribute('role'); o.first = oldRoot.firstChild === w;
        o.copy = w.children.map(function(c){ return c.textContent; });
        G.mode = 'ok'; o.r3 = await F.regrow('[data-fresh-root]');
        o.after = stale(); o.swapped = cur() !== oldRoot; o.hrefs = G.hrefs;
    """)
    assert o == {"r1": False, "r2": False, "kept": True, "stale": 1, "reloads": 0, "role": "alert", "first": True,
                 "copy": ["새 목록을 받지 못했다", "다시 받기"], "r3": True, "after": 0, "swapped": True, "hrefs": 3}


def test_regrow_stale_button_asks_again():
    o = _grow("""
        G.mode = 'fail'; await window.wdFresh.regrow('[data-fresh-root]');
        G.mode = 'ok'; var btn = q('.fresh-stale')[0].children[1];
        btn.listeners.click[0]({}); await tick(); await tick();
        o.stale = stale(); o.swapped = cur() !== oldRoot; o.reloads = G.reloads;
    """)
    assert o == {"stale": 0, "swapped": True, "reloads": 0}


def test_regrow_holds_when_busy_after_fetch():
    """받는 사이 칸에 글을 치기 시작했으면 갈지 않고 「새 변경 있음」 줄로 미룬다."""
    o = _grow("""
        G.mode = 'hold'; var p = window.wdFresh.regrow('[data-fresh-root]');
        await tick(); G.inputs = [{tagName: 'TEXTAREA', value: '치는 중', defaultValue: ''}];
        G.hold({status: 200, text: function(){ return Promise.resolve('<div data-fresh-root>새 목록</div>'); }});
        o.r = await p; o.kept = cur() === oldRoot; o.bars = bars(); o.stale = stale(); o.events = G.events.length;
    """)
    assert o == {"r": False, "kept": True, "bars": 1, "stale": 0, "events": 0}


def test_forced_regrow_swaps_regardless_of_busy():
    """사람이 누른 받기(forced — 「새 변경 있음」 줄·「다시 받기」)는 옛 다시 싣기처럼 바쁨을 보지 않고 간다. `#d<번호>` 로 편
    결정 접이(폼 든 details.more)는 셸이 시트로 세어 화면이 영영 바쁘다 — 미루면 눌러도 안 받는다(리뷰 I1). 누르지 않은 받기는 그대로 미룬다."""
    o = _grow("""
        var F = window.wdFresh; G.details = [MORE];
        o.plain = await F.regrow('[data-fresh-root]'); o.plainKept = cur() === oldRoot; o.bar = bars();
        o.sheet = await F.regrow('[data-fresh-root]', true); o.sheetSwapped = cur() !== oldRoot; o.barAfter = bars();
        var mid = cur(); fire(H.doc, 'pointerdown'); G.inputs = [{tagName: 'TEXTAREA', value: '치는 중', defaultValue: ''}];
        o.typed = await F.regrow('[data-fresh-root]', true); o.typedSwapped = cur() !== mid;
        G.details = []; mid = cur(); o.typedPlain = await F.regrow('[data-fresh-root]'); o.typedPlainKept = cur() === mid;
    """)
    assert o == {"plain": False, "plainKept": True, "bar": 1, "sheet": True, "sheetSwapped": True, "barAfter": 0,
                 "typed": True, "typedSwapped": True, "typedPlain": False, "typedPlainKept": True}


def test_filter_box_never_blocks_regrow_and_survives_it():
    """필터 칸(`[data-wd-fbar]`, 이슈 #20485 I1) — 거기에 친 글·초점은 바쁨이 아니고, 갈아 끼워도 칸은 그 자리의 같은 원소다(글·초점·캐럿을 안 잃는다). 서버가 센 전체 수(`data-wd-total-all`)만 새 칸에서 받는다. 한글 조합 중에는 미룬다(칸을 옮기면 조합이 끊긴다)."""
    o = _grow("""
        var F = window.wdFresh;
        function bar(total){ var b = new E('DIV'); b.attrs['data-wd-fbar'] = '';
          var i = new E('INPUT'); i.type = 'search'; i.attrs['data-wd-filter'] = ''; i.attrs['data-wd-total-all'] = String(total);
          i.value = ''; i.defaultValue = ''; b.appendChild(i); return b; }
        function inBar(el){ return {closest: function(s){ return s.indexOf('data-wd-fbar') >= 0 ? {} : null; }}; }
        oldRoot.appendChild(bar(5));
        var box = oldRoot.children[0], inp = box.children[0];
        inp.tagName = 'INPUT'; inp.value = '머지'; inp.defaultValue = ''; inp.closest = inBar().closest;
        G.inputs = [inp]; document.activeElement = inp;
        globalThis.DOMParser = function(){ this.parseFromString = function(t){ return {querySelector: function(s){
          var r = rootEl('새 목록'); r.appendChild(bar(9)); return r; }}; }; };
        o.plain = await F.regrow('[data-fresh-root]');
        var nr = cur(); o.swapped = nr !== oldRoot;
        o.sameBox = nr.children[0] === box && nr.children.length === 1;
        o.total = inp.attrs['data-wd-total-all'];
        o.value = inp.value;
        // 한글 조합 중에는 미룬다
        (H.doc.compositionstart || []).forEach(function(f){ f({target: inp}); });
        var mid = cur(); o.held = await F.regrow('[data-fresh-root]'); o.heldKept = cur() === mid;
        (H.doc.compositionend || []).forEach(function(f){ f({target: inp}); });
        o.after = await F.regrow('[data-fresh-root]'); o.afterSwapped = cur() !== mid;
    """)
    assert o == {"plain": True, "swapped": True, "sameBox": True, "total": "9", "value": "머지",
                 "held": False, "heldKept": True, "after": True, "afterSwapped": True}


def test_filter_box_focus_holds_the_whole_page_reload():
    """일정 간트·진단과 할 일 — 필터 칸은 있지만 뿌리도 화면 받기도 없어 받기가 쪽 전체 다시 싣기다. 칸에 초점이 있으면 줄로 미루고,
    초점이 떠나면 다시 싣는다(글은 주소 `q` 로 돌아온다). 화면이 받기(`wdFresh.refresh`)를 걸었으면 칸에 초점이 있어도 그 받기로 간다."""
    o = _grow("""
        oldRoot.parentNode.removeChild(oldRoot);
        var inp = {tagName: 'INPUT', type: 'search', value: '머지', defaultValue: '',
          closest: function(s){ return s.indexOf('data-wd-fbar') >= 0 ? {} : null; }};
        G.inputs = [inp]; document.activeElement = inp;
        window.wdFresh.check('push'); await tick(); await tick(); o.typing = [G.reloads, bars()];
        window.wdFresh.refresh = function(){ o.own = (o.own || 0) + 1; };
        window.wdFresh.check('push'); await tick(); await tick(); o.refresh = [G.reloads, o.own];
        delete window.wdFresh.refresh; document.activeElement = null;
        window.wdFresh.check('push', false, true); await tick(); await tick(); o.left = G.reloads;
    """)
    assert o == {"typing": [0, 1], "own": 1, "refresh": [0, 1], "left": 1}


def test_pressed_bar_regrows_a_decision_page_opened_by_hash():
    """`#d<번호>` 로 연 결정 화면(열린 details.more) — 줄을 누르면(`check('bar', true)`) 뿌리를 간다."""
    o = _grow("""
        G.details = [MORE];
        window.wdFresh.check('push'); await tick(); o.bar = bars(); o.hrefs = G.hrefs;
        window.wdFresh.check('bar', true); await tick(); await tick();
        o.swapped = cur() !== oldRoot; o.barAfter = bars(); o.reloads = G.reloads;
    """)
    assert o == {"bar": 1, "hrefs": 0, "swapped": True, "barAfter": 0, "reloads": 0}


def test_forced_call_upgrades_the_fetch_in_flight():
    """같은 뿌리를 받는 중에 누른 받기가 오면 그 받기를 forced 로 올린다 — 받는 사이 바빠졌어도 간다(리뷰 M1)."""
    o = _grow("""
        var F = window.wdFresh; G.mode = 'hold';
        var p = F.regrow('[data-fresh-root]'); await tick();
        var p2 = F.regrow('[data-fresh-root]', true); o.same = p === p2; o.hrefs = G.hrefs;
        G.inputs = [{tagName: 'TEXTAREA', value: '치는 중', defaultValue: ''}];
        G.hold({status: 200, text: function(){ return Promise.resolve('<div data-fresh-root>새 목록</div>'); }});
        o.r = await p; o.swapped = cur() !== oldRoot; o.bars = bars(); o.aborts = G.aborts;
    """)
    assert o == {"same": True, "hrefs": 1, "r": True, "swapped": True, "bars": 0, "aborts": 0}


def test_hung_fetch_hits_the_deadline_and_warns_once():
    """폰 망이 바뀌어 받기가 거절도 없이 멈추면 시한(F.GROW_MS, 실제는 15초)에 끊고 망 실패로 친다 — 경고 하나, forced 여도
    다시 싣지 않는다. 쥔 자리(growing)를 놓아 다음 받기는 새로 받는다(마지막 리뷰)."""
    o = _grow("""
        var F = window.wdFresh; o.ms = F.GROW_MS; F.GROW_MS = 60; G.mode = 'hold';
        o.r1 = await F.regrow('[data-fresh-root]'); o.stale1 = stale(); o.aborts = G.aborts;
        o.r2 = await F.regrow('[data-fresh-root]', true); o.stale2 = stale(); o.reloads = G.reloads; o.hrefs2 = G.hrefs;
        G.mode = 'ok'; o.r3 = await F.regrow('[data-fresh-root]'); o.hrefs3 = G.hrefs; o.swapped = cur() !== oldRoot; o.stale3 = stale();
    """)
    assert o == {"ms": 15000, "r1": False, "stale1": 1, "aborts": 1, "r2": False, "stale2": 1, "reloads": 0, "hrefs2": 2,
                 "r3": True, "hrefs3": 3, "swapped": True, "stale3": 0}


def test_forced_call_replaces_an_old_fetch_in_flight():
    """누른 받기가 시한 절반(7.5초)보다 오래 받는 중인 받기를 만나면 그것을 끊고 새로 받는다 — 끊긴 쪽은 경고 없이 false."""
    o = _grow("""
        var F = window.wdFresh; G.mode = 'hold';
        var p1 = F.regrow('[data-fresh-root]'); await tick();
        ahead = 7600; G.mode = 'ok';
        var p2 = F.regrow('[data-fresh-root]', true); o.same = p1 === p2;
        o.r1 = await p1; o.r2 = await p2;
        o.aborts = G.aborts; o.hrefs = G.hrefs; o.swapped = cur() !== oldRoot; o.stale = stale();
        o.events = G.events.length;
    """)
    assert o == {"same": False, "r1": False, "r2": True, "aborts": 1, "hrefs": 2, "swapped": True, "stale": 0, "events": 1}


def test_renew_call_replaces_even_a_young_fetch_in_flight():
    """보는 저장소를 바꾼 뒤의 받기(셋째 인자 renew — web/scope.js·web/mq.js)는 받는 중인 받기가 어려도 끊고 새로 받는다 — 그 받기는
    `POST /scope` 앞에 옛 쿠키로 나가 옛 범위 본문을 받는다(작업 7 리뷰 Minor 1)."""
    o = _grow("""
        var F = window.wdFresh; G.mode = 'hold';
        var p1 = F.regrow('[data-fresh-root]'); await tick();
        G.mode = 'ok';
        var p2 = F.regrow('[data-fresh-root]', true, true); o.same = p1 === p2;
        o.r1 = await p1; o.r2 = await p2; o.aborts = G.aborts; o.hrefs = G.hrefs; o.swapped = cur() !== oldRoot;
    """)
    assert o == {"same": False, "r1": False, "r2": True, "aborts": 1, "hrefs": 2, "swapped": True}


def test_forced_regrow_reloads_when_the_answer_has_no_root():
    """누른 받기가 200 아닌 답이나 뿌리 없는 문서(세션이 끝나 로그인 화면으로 간 302 등)를 받으면 다시 싣는다 — 경고만 되풀이하면
    로그인으로 갈 길이 없다(리뷰 M3). 망이 끊긴 것은 forced 여도 경고다. 누르지 않은 받기는 경고만 세운다(아래 시험)."""
    o = _grow("""
        var F = window.wdFresh;
        globalThis.fetch = function(){ return Promise.resolve({status: 200, text: function(){ return Promise.resolve('<form>로그인</form>'); }}); };
        o.login = await F.regrow('[data-fresh-root]', true); o.loginReloads = G.reloads; o.loginStale = stale();
        globalThis.fetch = function(){ return Promise.resolve({status: 503, text: function(){ return Promise.resolve(''); }}); };
        o.s503 = await F.regrow('[data-fresh-root]', true); o.s503Reloads = G.reloads;
        globalThis.fetch = function(){ return Promise.reject(new Error('망 끊김')); };
        o.down = await F.regrow('[data-fresh-root]', true); o.downReloads = G.reloads; o.downStale = stale();
    """)
    assert o == {"login": False, "loginReloads": 1, "loginStale": 0, "s503": False, "s503Reloads": 2,
                 "down": False, "downReloads": 2, "downStale": 1}


def test_regrow_fails_on_non_200_or_missing_root():
    o = _grow("""
        var F = window.wdFresh;
        globalThis.fetch = function(){ return Promise.resolve({status: 500, text: function(){ return Promise.resolve(''); }}); };
        o.s500 = await F.regrow('[data-fresh-root]');
        globalThis.fetch = function(){ return Promise.resolve({status: 200, text: function(){ return Promise.resolve('<p>딴 문서</p>'); }}); };
        o.gone = await F.regrow('[data-fresh-root]');
        o.stale = stale(); o.kept = cur() === oldRoot; o.reloads = G.reloads;
    """)
    assert o == {"s500": False, "gone": False, "stale": 1, "kept": True, "reloads": 0}


def test_regrow_clears_its_slot_even_when_the_failure_path_throws():
    """받기 실패 갈래가 던져도(console.warn 고장) 받는 자리를 비운다 — 안 비우면 첫 약속이 거절된 채 `growing` 에 남아
    다음 받기가 모두 같은 약속을 돌려받고 영영 다시 묻지 않는다(판 1 리뷰 Minor). 실패 갈래는 던지지 않고 false 로 풀린다."""
    o = _grow("""
        var F = window.wdFresh, warn = console.warn;
        window.console = console;
        console.warn = function(){ throw new Error('warn 고장'); };
        process.on('unhandledRejection', function(){ o.unhandled = (o.unhandled || 0) + 1; });
        G.mode = 'fail';
        var p1 = F.regrow('[data-fresh-root]'); try { o.r1 = await p1; } catch (e) { o.r1 = 'threw'; }
        await tick(); await tick();
        var p2 = F.regrow('[data-fresh-root]'); o.same = p1 === p2; try { await p2; } catch (e) {}
        await tick();
        console.warn = warn; o.hrefs = G.hrefs; o.stale = stale();
    """)
    assert o == {"r1": False, "same": False, "hrefs": 2, "stale": 1}


# 스스로 새로 고치는 화면(`<meta name=wd-refresh>`)의 타이머를 가짜 시계로 돌리는 창 — 칸 안이면 window.parent 가 다르다
def _tick_run(parent, body):
    """parent — 'top'(위층 창), 'stage'(폰 껍데기 칸: 부모 wdStage 에 껍데기만 다는 how), 'shell'(일반 셸 부모: stageback.js 가 만든
    wdStage 는 있되 how 없음 — 데스크톱 한 창 여러 칸의 셸이 그렇다), 'desk'(부모에 wdStage 없음)"""
    return _node(r"""
var H = {win: {}, doc: {}}, now = 0, timers = [], tid = 0, reloads = 0;
function on(m){ return function(k, f){ (m[k] = m[k] || []).push(f); }; }
function fire(m, k, e){ (m[k] || []).forEach(function(f){ f(e || {}); }); }
var setTimeout = function(f, ms){ var t = {id: ++tid, at: now + (ms || 0), f: f}; timers.push(t); return t.id; };
var clearTimeout = function(id){ timers = timers.filter(function(t){ return t.id !== id; }); };
var setInterval = function(){ return 0; }, clearInterval = function(){};
function advance(ms){
  var end = now + ms;
  for (;;) {
    var due = timers.filter(function(t){ return t.at <= end; }).sort(function(a, b){ return a.at - b.at || a.id - b.id; })[0];
    if (!due) break;
    timers = timers.filter(function(t){ return t !== due; });
    now = due.at; due.f();
  }
  now = end;
}
var meta = {getAttribute: function(k){ return k === 'content' ? '30' : null; }};
var vis = 'visible';
var document = {addEventListener: on(H.doc), querySelector: function(s){ return s === 'meta[name="wd-refresh"]' ? meta : null; },
                querySelectorAll: function(){ return []; }, documentElement: {}, readyState: 'complete',
                hasFocus: function(){ return false; }, body: {getAttribute: function(){ return null; }}};
Object.defineProperty(document, 'visibilityState', {get: function(){ return vis; }});
Object.defineProperty(document, 'hidden', {get: function(){ return vis === 'hidden'; }});
var store = {getItem: function(){ return null; }, setItem: function(){}, removeItem: function(){}};
var localStorage = store, sessionStorage = store;
globalThis.fetch = function(){ return new Promise(function(){}); };
var window = {addEventListener: on(H.win), location: {pathname: '/infra', search: '', hash: '',
              reload: function(){ reloads++; }}, fetch: globalThis.fetch};
window.top = window;
window.parent = """ + {"top": "window", "stage": "{wdStage: {how: function(){ return 'open'; }}}", "shell": "{wdStage: {}}",
                         "desk": "{}"}[parent] + r""";
function show(v){ vis = v; fire(H.doc, 'visibilitychange'); }
""" + _SRC + "\nvar o = {};\n" + body + "\nconsole.log(JSON.stringify(o));")


def test_tick_waits_in_hidden_frame():
    """숨은 칸은 스스로 다시 싣지 않는다(이슈 #20200 판 3 정한 것 7) — 칸 안(`window.parent!==window`)이고 가려졌으면(껍데기 `S.cloak`
    이 덮는 `visibilityState`) 간격이 와도 `reloadSelf` 를 부르지 않고 기다린다. 드러나면 바로 다시 싣지 않고 주기를 처음부터 다시 걸어
    간격(`every`) 뒤에 부른다. 실측은 장면 `hidden`."""
    o = _tick_run('stage', """
        o.start = reloads;
        vis = 'hidden';
        advance(30000); o.atTick = reloads;
        advance(60000); o.stillHidden = reloads;
        show('visible'); o.onReveal = reloads;
        advance(29000); o.before = reloads;
        advance(1000); o.after = reloads;
    """)
    assert o == {"start": 0, "atTick": 0, "stillHidden": 0, "onReveal": 0, "before": 0, "after": 1}, o
    # 간격 전에 잠깐 가려졌다 드러나도 주기를 처음부터 다시 건다 — 드러난 직후 남은 몇 초에 다시 싣지 않는다
    o = _tick_run('stage', """
        advance(20000); show('hidden'); advance(5000); show('visible');
        advance(29000); o.before = reloads;
        advance(1000); o.after = reloads;
    """)
    assert o == {"before": 0, "after": 1}, o


def test_tick_top_window_unchanged():
    """위층 창(`parent===window`)은 지금 그대로 — 가려져 있어도 간격마다 다시 싣고, 드러남이 주기를 다시 걸지 않는다."""
    o = _tick_run('top', """
        vis = 'hidden';
        advance(30000); o.hidden = reloads;
    """)
    assert o == {"hidden": 1}, o
    # 드러남이 주기를 다시 걸지 않는다 — 20초에 가렸다 드러내도 30초에 그대로 부른다
    o = _tick_run('top', """
        advance(20000); show('hidden'); advance(5000); show('visible');
        advance(5000); o.at30 = reloads;
    """)
    assert o == {"at30": 1}, o


def test_tick_desktop_pane_unchanged():
    """데스크톱 한 창 여러 칸(desk.js)의 칸 iframe — 부모에 `wdStage` 가 없으면 칸 안이어도 지금 그대로다(「끄면 지금과 같다」): 가려져
    있어도 간격마다 다시 싣고, 드러남이 주기를 다시 걸지 않는다. 부모를 못 읽으면(다른 출처) 같은 갈래다."""
    o = _tick_run('desk', """
        vis = 'hidden';
        advance(30000); o.hidden = reloads;
    """)
    assert o == {"hidden": 1}, o
    o = _tick_run('desk', """
        advance(20000); show('hidden'); advance(5000); show('visible');
        advance(5000); o.at30 = reloads;
    """)
    assert o == {"at30": 1}, o
    js = str(ui.FRESH_JS)
    assert "try{inFrame=window.parent!==window&&!!window.parent.wdStage&&typeof window.parent.wdStage.how==='function';}catch(e){inFrame=false;}" in js


def test_tick_plain_shell_parent_unchanged():
    """칸 판정은 껍데기만 다는 표지(`wdStage.how`)로 가른다 — `wdStage` 자체는 `stageback.js` 가 일반 셸 번들에도 만들어, 데스크톱 한 창
    여러 칸의 셸(부모)에도 있다. 그런 부모의 칸은 지금 그대로다: 가려져 있어도 간격마다 다시 싣고, 드러남이 주기를 다시 걸지 않는다."""
    o = _tick_run('shell', """
        vis = 'hidden';
        advance(30000); o.hidden = reloads;
    """)
    assert o == {"hidden": 1}, o
    o = _tick_run('shell', """
        advance(20000); show('hidden'); advance(5000); show('visible');
        advance(5000); o.at30 = reloads;
    """)
    assert o == {"at30": 1}, o


# ── 내 쓰기(이슈 #20299) — 표(F.mine)가 사는 동안 밀려온 변경은 미루고, 다시 그린 쪽(F.adopt)의 번호로 가른다 ─────────────
def test_own_write_covers_only_changes_inside_the_redrawn_page():
    assert _call("P.ownCovers(0, 11, 11)") is True             # 미룬 변경이 다시 그린 쪽 번호 안
    assert _call("P.ownCovers(0, 12, 11)") is False            # 그 뒤 변경(남이 바꿨다)
    assert _call("P.ownCovers(9, 11, 11)") is False            # 표를 받기 전부터 못 받은 변경이 있었다
    assert _call("P.ownCovers(0, 0, 11)") is False             # 미룬 것이 없다
    assert _call("P.staleAnswer(10, 10, 11)") == ""            # 보낸 번호 그대로 — 받는다
    assert _call("P.staleAnswer(10, 11, 11)") == "skip"        # 당긴 번호까지 이미 받았다
    assert _call("P.staleAnswer(10, 11, 12)") == "again"       # 그 뒤 변경도 있다 — 당긴 번호로 다시 묻는다
    assert _call("P.staleAnswer(10, 11, null)") == ""


# 긴 대기 답을 손으로 주는 가짜 창 — W.ans(번호, iids) 가 기다리는 긴 대기에 답한다. 다시 받기는 R.n, 줄은 R.bars 로 센다
_OWN = r"""
var H = {win: {}, doc: {}}, calls = [], W = {wait: []}, R = {n: 0, bars: 0};
function on(m){ return function(k, f){ (m[k] = m[k] || []).push(f); }; }
var attrs = {'data-fresh': 'issue:7', 'data-fresh-seq': '10', 'data-fresh-boot': 'b'};
var el = {setAttribute: function(){}, addEventListener: function(){}, appendChild: function(){}};
var document = {addEventListener: on(H.doc), querySelector: function(){ return null; },
                querySelectorAll: function(){ return []; }, documentElement: {}, visibilityState: 'visible',
                readyState: 'complete', hasFocus: function(){ return true; },
                createElement: function(t){ if (t === 'div') R.bars++; return el; },   // 줄 하나 = div 하나(안의 단추는 button)
                body: {getAttribute: function(k){ return attrs[k] || null; }, insertBefore: function(){}}};
var store = {getItem: function(){ return null; }, setItem: function(){}, removeItem: function(){}};
var localStorage = store, sessionStorage = store;
function fakeFetch(u){
  calls.push(u.replace(/&boot=b/, ''));
  return new Promise(function(res){
    var reply = function(seq, iids){ res({status: 200, json: function(){
      return Promise.resolve({seq: seq, boot: 'b', kinds: iids.length ? ['issues'] : [], iids: iids, wait: 1}); }}); };
    if (u.indexOf('wait=1') >= 0) W.wait.push(reply); else reply(10, []);
  });
}
globalThis.fetch = fakeFetch;
var window = {addEventListener: on(H.win), location: {pathname: '/issues/7', search: '', hash: ''}, fetch: fakeFetch,
              AbortController: AbortController};
window.top = window;
""" + _TICK + r"""W.ans = async function(seq, iids){ var f = W.wait.shift(); f(seq, iids || [7]); await tick(); };
function page(seq, boot){ return {body: {getAttribute: function(k){
  return k === 'data-fresh-seq' ? String(seq) : k === 'data-fresh-boot' ? (boot || 'b') : null; }}}; }
var F;
async function start(){
  F = window.wdFresh; F.refresh = function(){ R.n++; };
  (H.win.focus || []).forEach(function(f){ f({}); }); await tick();
}
"""


def _own(steps):
    return _node(_OWN + _SRC + "\n(async function(){ var o = {}; await start();\n" + steps
                 + "\nconsole.log(JSON.stringify(o)); process.exit(0); })();")


def test_push_of_my_own_write_puts_up_no_bar_and_no_refresh():
    """내 쓰기의 변경이 다시 그리기보다 먼저 밀려와도, 다시 그린 쪽이 그 번호를 실었으면 띠도 다시 받기도 없다(바쁜 화면·한가한 화면 둘 다)."""
    o = _own("""
        F.hold(10000); var t = F.mine();
        await W.ans(11); o.during = [R.n, R.bars];
        o.adopted = F.adopt(t, page(11)); await tick(); o.busy = [R.n, R.bars];
        F.hold(0); var t2 = F.mine();
        await W.ans(12); o.idle = F.adopt(t2, page(12)); await tick(); await new Promise(function(r){ setTimeout(r, 120); });
        o.after = [R.n, R.bars]; o.calls = calls;
    """)
    assert o["during"] == [0, 0]                  # 표가 사는 동안은 미룬다
    assert o["adopted"] is True and o["busy"] == [0, 0]
    assert o["idle"] is True and o["after"] == [0, 0]
    assert o["calls"] == ["/fresh?since=10&wait=1", "/fresh?since=11&wait=1", "/fresh?since=12&wait=1"]   # 번호는 밀려온 답대로 간다


def test_push_after_my_redraw_or_before_my_write_still_puts_up_the_bar():
    """다시 그린 쪽보다 뒤 번호(남이 그 뒤에 바꿨다)거나 표를 받기 전부터 못 받은 변경이 있었으면 지금처럼 줄이 선다."""
    o = _own("""
        F.hold(10000); var t = F.mine();
        await W.ans(12); o.later = F.adopt(t, page(11)); await tick(); o.bar1 = R.bars;
        var t2 = F.mine(); o.kept = F.adopt(t2, page(13)); await tick(); o.bar2 = R.bars; o.n = R.n;
    """)
    assert o["later"] is False and o["bar1"] == 1          # 다시 그린 쪽(11)보다 뒤 변경(12) — 줄
    assert o["kept"] is False and o["n"] == 0              # 줄이 선 뒤의 내 쓰기는 그 줄을 걷지 않는다(다시 받기도 없다)


def test_answer_to_an_old_number_after_adopt_is_dropped_or_asked_again():
    """옛 번호로 나간 긴 대기의 답이 당긴 뒤에 오면 — 당긴 번호까지면 버리고, 그 뒤가 있으면 당긴 번호로 곧바로 다시 묻는다."""
    o = _own("""
        F.hold(10000); var t = F.mine();
        o.adopted = F.adopt(t, page(11)); await tick();
        await W.ans(11); o.dropped = [R.n, R.bars, calls.slice(-1)[0]];
        var t2 = F.mine(); F.adopt(t2, page(13)); await tick();
        await W.ans(14, [7]); o.again = [R.n, R.bars, calls.slice(-1)[0]];
        await W.ans(14, [7]); o.real = [R.n, R.bars];
    """)
    assert o["adopted"] is False                                    # 미룬 변경이 없었다 — 번호만 당긴다
    assert o["dropped"] == [0, 0, "/fresh?since=11&wait=1"]
    assert o["again"] == [0, 0, "/fresh?since=13&wait=1"]           # 옛 번호(11) 뒤의 합은 버리고 당긴 번호로 다시 묻는다
    assert o["real"] == [0, 1]                                      # 당긴 번호 뒤 진짜 변경 — 줄


def test_failed_redraw_or_other_boot_releases_the_ticket_to_the_bar():
    """다시 그리기가 실패했거나(문서 없음) 기동이 다른 쪽이면 번호를 당기지 않고, 미룬 변경은 지금처럼 줄로 간다. 표는 30초 뒤 스스로도 풀린다."""
    o = _own("""
        F.hold(10000); var t = F.mine();
        await W.ans(11); o.fail = F.adopt(t, null); await tick(); o.bar1 = R.bars;
        o.twice = F.adopt(t, page(11));
        var t2 = F.mine(); o.boot = F.adopt(t2, page(99, 'x')); await tick(); o.calls = calls.slice(-1)[0];
    """)
    assert o["fail"] is False and o["bar1"] == 1
    assert o["twice"] is False                                      # 푼 표는 다시 쓰지 않는다
    assert o["boot"] is False and o["calls"] == "/fresh?since=11&wait=1"


def test_own_write_wiring_strings():
    """쓰는 쪽 셋이 보내기 전에 표를 받고, 다시 그리기(`wdParts.redraw`)가 받은 쪽을 그 표와 함께 돌려준다."""
    rp, ih, dg = (open(f"web/{n}.js", encoding="utf-8").read() for n in ("repopick", "idvals", "diag"))
    assert 0 < rp.index("swap(document,d,names||OWN);") < rp.index("'wd:parts'") < rp.index("adopt(t,d);") and ".catch(function(){adopt(t,null);" in rp
    assert rp.count("var t=ticket();") == 2                         # 고르기와 되돌리기
    assert ih.count("t=ticket();") == 1 and "wdParts.redraw(names,t)" in ih
    assert "if(on)ticket(n);" in dg and "wdParts.redraw(HEAD,t)" in dg


def test_adopt_takes_a_fragment_root_with_the_number():
    """작업 탭 목록 조각(이슈 #20326) — 문서가 아니라 번호를 실은 뿌리 요소를 받아도 같게 가른다."""
    o = _own("""
        function root(seq, boot){ return {getAttribute: function(k){
          return k === 'data-fresh-seq' ? String(seq) : k === 'data-fresh-boot' ? (boot || 'b') : null; }}; }
        F.hold(10000); var t = F.mine();
        await W.ans(11); o.mine = F.adopt(t, root(11)); await tick(); o.bar1 = R.bars;
        var t2 = F.mine();
        await W.ans(13); o.other = F.adopt(t2, root(12)); await tick(); o.bar2 = R.bars;
    """)
    assert o["mine"] is True and o["bar1"] == 0             # 내 쓰기가 부른 변경뿐 — 줄 없음
    assert o["other"] is False and o["bar2"] == 1           # 조각 뒤 번호(남의 변경) — 줄


def test_flow_writes_carry_an_own_ticket():
    """작업 탭 판·행 동작과 되돌리기(web/flow.js)는 보내기 전에 표를 받고, 다시 받은 목록 조각으로 돌려준다(이슈 #20326)."""
    js = open("web/flow.js", encoding="utf-8").read()
    assert js.count("var t = ticket(id);") == 2                     # 행 동작 폼과 알림 되돌리기 — 쓰는 이슈 번호를 표에 적는다
    assert "F.mine(id ? [+id] : null)" in js
    assert "stay(key, t); else refreshList(false, true, t);" in js
    assert "function refreshList(force, kept, t, q, poll){" in js and "function pullList(force, kept, t, q, poll){" in js
    assert "chase();\n      adopt(t, node);\n      return true;" in js
    assert ".catch(function(e){\n      adopt(t, null);" in js


def test_alien_issue_numbers_in_a_push():
    assert _call("P.alien([15], [15])") is False
    assert _call("P.alien([15, 16], [15])") is True             # 남이 같은 회차에 다른 이슈를 바꿨다
    assert _call("P.alien([15, 16], null)") is False            # 표가 이슈를 안 적었다 — 가르지 않는다
    assert _call("P.alien([], [15])") is False


def test_push_with_another_issue_in_the_same_number_puts_up_the_bar():
    """독립 확인이 잡은 틈(이슈 #20326) — 남이 같은 순간에 다른 이슈를 바꿔 내 쓰기와 한 번호로 묶여 와도, 표가 이슈를 적었으면 줄이 선다.
    내 이슈만이면 그대로 줄이 없다."""
    o = _own("""
        F.hold(10000); var t0 = F.mine([7]);
        await W.ans(11, [7]); o.alone = F.adopt(t0, page(11)); await tick(); o.bar0 = R.bars;
        var t = F.mine([7]);
        await W.ans(12, [7, 8]); o.mixed = F.adopt(t, page(12)); await tick(); o.bar1 = R.bars;
        var t2 = F.mine([7]);
        await W.ans(13, [7]); o.mine = F.adopt(t2, page(13)); await tick(); o.bar2 = R.bars;
    """)
    assert o["alone"] is True and o["bar0"] == 0            # 내 이슈만 — 줄 없음
    assert o["mixed"] is False and o["bar1"] == 1           # 같은 번호에 다른 이슈가 섞였다 — 줄
    assert o["mine"] is False and o["bar2"] == 1            # 줄이 선 뒤의 내 쓰기는 그 줄을 걷지도 새 줄을 세우지도 않는다
