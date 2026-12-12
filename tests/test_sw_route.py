"""서비스 워커 `/sw.js`(이슈 #2406 W1) — 고정 주소·js 형식·no-cache·토큰 없이 열린다. 본문은 `web/sw.js` 그대로이고
비밀(토큰 머리 이름)이 없다."""
import base64
import hashlib
import json
import shutil
import subprocess

import pytest

import permask
import ui
from helpers import LiveConsole


def test_sw_served_without_token_as_js_no_cache():
    with LiveConsole() as c:
        code, headers, body = c.request("GET", "/sw.js")
    assert code == 200
    assert headers["content-type"].startswith("text/javascript")
    assert headers["cache-control"] == "no-cache"
    assert body == ui.SW_JS


def test_sw_body_handles_push_close_and_click():
    js = ui.SW_JS
    for word in ("showNotification", "getNotifications", "notificationclick", "closeTags", "skipWaiting",
                 "clients.claim", "openWindow", "/webpush/event"):
        assert word in js, word


def test_sw_body_has_no_secret_names():
    js = ui.SW_JS
    for word in ("X-ESQ-Api-Token", "X-Watchdog-Token", "webpush-token", "token="):
        assert word not in js, word


_SW_HARNESS = r"""
var H = {}, log = [], open = [{tag: 'n1'}, {tag: 'n2'}], wins = WINS;
open.forEach(function(n){ n.close = function(){ log.push(['close', n.tag]); }; });
var self = {
  location: {href: 'https://wd.example/wd/sw.js?icon=%2Fwd%2Fassets%2Fi.png', origin: 'https://wd.example'},
  addEventListener: function(k, f){ H[k] = f; }, skipWaiting: function(){},
  registration: {scope: 'https://wd.example/wd/',
    getNotifications: async function(q){ return open.filter(function(n){ return n.tag === q.tag; }); },
    showNotification: async function(t, o){ log.push(['show', t, o.tag || '', o.icon || '', o.actions.length]); }},
  clients: {claim: function(){}, matchAll: async function(){ return wins; },
    openWindow: async function(u){ log.push(['open', u]); if (self.used) throw new Error('누름 허가를 이미 썼다'); }}};
var fetch = async function(){ throw new Error('관측 불통'); };
function fire(k, e){ var p; e.waitUntil = function(x){ p = x; }; H[k](e); return p; }
function push(read){ return fire('push', {data: read ? {json: read} : null}); }
function click(action, data){ return fire('notificationclick',
  {action: action, notification: {tag: 'n9', data: data, close: function(){}}}); }
"""


def _sw(script, wins="[]"):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — sw.js 동작 검사를 건너뛴다")
    js = (_SW_HARNESS.replace("WINS", wins) + ui.SW_JS
          + "\n(async function(){" + script + "})().then(function(){ console.log(JSON.stringify(log)); });")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_sw_push_closes_tags_then_always_shows():
    """거둘 tag 만 닫고 알림을 띄운다. 본문이 없거나 깨졌거나 객체가 아니어도 알림은 뜬다(관측이 실패해도)."""
    got = _sw("await push(function(){ return {title: '제목', tag: 'n9', closeTags: ['n1', 'n7'],"
              " actions: [{action: 'a1', title: '가', url: 'https://wd.example/x'}]}; });"
              "await push(null); await push(function(){ throw new Error('x'); }); await push(function(){ return [1]; });")
    icon = "/wd/assets/i.png"
    todo = "/wd/assets/notif-todo-192.png"          # 표지 `n<id>` 는 할 일 큰 아이콘(이슈 #20072) — 표지 없는 알림은 앱 아이콘
    assert got == [["close", "n1"], ["show", "제목", "n9", todo, 1]] + [["show", "관제소", "", icon, 0]] * 3


_CARD = ("var card = function(id, t){ return function(){ return {title: t, body: 'b', tag: 'wd.status', eventId: id, closeTags: ['n1']}; }; };"
         "self.registration.showNotification = async function(t, o){"
         " open = open.filter(function(n){ return n.tag !== o.tag; });"
         " open.push({tag: o.tag, title: t, body: o.body, data: o.data, close: function(){ log.push(['close', o.tag]); }});"
         " log.push(['show', t, !!o.silent]); };")


def test_sw_status_card_replaces_silently_and_keeps_the_newer_count():
    """상태 카드(이슈 #2428)는 소리 없이 바꾸고, 늦게 온 옛 카드는 떠 있는 새 건수를 안 덮는다. 다른 알림은 소리가 난다."""
    got = _sw(_CARD + "await push(card('100', '2건')); await push(card('99', '3건')); await push(card('101', '1건'));"
              "await push(function(){ return {title: 'x', tag: 'n9'}; });")
    assert [g for g in got if g[0] == "show"] == [["show", "2건", True], ["show", "2건", True], ["show", "1건", True],
                                                  ["show", "x", False]]


def test_sw_status_card_stands_while_console_is_focused():
    """관제소 창이 앞에 있어도 카드는 소리 없이 바꿔 낀다(이슈 #20072 판단 11) — 안 띄우면 서버는 보낸 줄 알고 한 시간까지 다시 안 쓴다.
    늦게 온 옛 카드가 새 건수를 안 덮는 것도 같다. 카드를 닫지 않고 같은 표지로 덮고, 다시 알림(renotify)도 안 켠다."""
    win = "[{url: 'https://wd.example/wd/', focused: true}]"
    got = _sw(_CARD.replace("!!o.silent]", "!!o.silent, !!o.renotify]")
              + "await push(card('100', '2건')); await push(card('99', '3건')); await push(card('101', '1건'));", win)
    assert [g for g in got if g[0] == "show"] == [["show", "2건", True, False], ["show", "2건", True, False],
                                                  ["show", "1건", True, False]]
    assert ["close", "wd.status"] not in got


def test_sw_click_opens_body_button_or_home():
    data = "{url: 'https://wd.example/wd/issues/1', actionUrls: {a1: 'https://wd.example/wd/decisions?d=1&o=1'}}"
    assert _sw(f"await click('', {data}); await click('a1', {data}); await click('', {{}});") == [
        ["open", "https://wd.example/wd/issues/1"], ["open", "https://wd.example/wd/decisions?d=1&o=1"],
        ["open", "https://wd.example/wd/?open=1"]]          # 갈 곳 없는 알림 — 고른 첫 화면(이슈 #20025)


def _win(wid, *, over="null", focused="false", frame="top-level", url="https://wd.example/wd/code/x", nav="return this;"):
    """보던 창 대역 — `over` 는 덮기 요청에 줄 답(`null` 이면 답하지 않는다, 스크립트 없는 화면)."""
    return (f"{{id: '{wid}', url: '{url}', frameType: '{frame}', focused: {focused}, visibilityState: 'hidden',"
            f" postMessage: function(m, p){{ log.push(['{wid}', m.type]); var r = {over}; if (p && r !== null) p[0].postMessage(r); }},"
            f" focus: async function(){{ log.push(['{wid}', 'focus']); self.used = true; return this; }},"
            f" navigate: async function(u){{ log.push(['{wid}', 'move', u]); {nav} }}}}")


_TO = "https://wd.example/wd/perm/k"
_TAP = f"await click('', {{url: '{_TO}'}});"


def test_sw_click_lays_over_the_viewed_window_without_moving_it():
    """덮었다고 답하면 보던 창을 옮기지 않는다(이슈 #20043). iframe 과 접두 밖 창은 고르지 않는다."""
    wins = "[" + ",".join([_win("f", frame="nested", over="true"), _win("o", url="https://wd.example/other", over="true"),
                           _win("a", over="true")]) + "]"
    assert _sw(_TAP, wins) == [["a", "wd-over"], ["a", "focus"]]


def test_sw_click_moves_window_that_cannot_be_covered_and_says_so():
    moved = [["a", "wd-over"], ["a", "focus"], ["a", "move", _TO], ["a", "wd-moved"]]
    assert _sw(_TAP, "[" + _win("a") + "]") == moved                        # 답 없음(사진·리포트 원문)
    assert _sw(_TAP, "[" + _win("a", over="false") + "]") == moved          # 못 덮는다고 답함
    assert _sw(_TAP, "[" + _win("a", nav="throw new Error('막힘');") + "]") == (
        moved[:3] + [["open", _TO], ["show", "관제소", "n9", "", 0]])      # 새 창도 막히면 알림을 되돌린다


def test_sw_click_elsewhere_or_home():
    """다른 출처·접두 밖 주소는 보던 창을 안 건드리고 새 창, 갈 곳 없는 알림(첫 화면)은 덮지 않고 옮긴다."""
    win = "[" + _win("a", over="true") + "]"
    for url in ("https://github.com/x", "https://wd.example/other"):
        assert _sw(f"await click('', {{url: '{url}'}});", win) == [["open", url]]
    assert ["a", "wd-over"] not in _sw("await click('', {});", win)


def test_sw_click_picks_the_window_seen_last():
    """`matchAll` 차례가 아니라 포커스 있는 창, 없으면 화면이 마지막으로 알린 창이다."""
    seen = ("var kept = {}; globalThis.caches = {open: async function(n){ return {put: async function(k, r){ kept[n + k] = r; },"
            " match: async function(k){ return kept[n + k] && kept[n + k].clone(); }, keys: async function(){ return []; }, delete: async function(){}}; }};"
            "await fire('message', {data: {type: 'wd-seen'}, source: {id: 'b'}});")
    a, b = _win("a", over="true"), _win("b", over="true")
    assert _sw(seen + _TAP, f"[{a},{b}]")[0] == ["b", "wd-over"]
    assert _sw(seen + _TAP, f"[{_win('a', over='true', focused='true')},{b}]")[0] == ["a", "wd-over"]
    assert _sw(_TAP, f"[{a},{b}]")[0] == ["a", "wd-over"]                   # 적힌 창이 없으면 첫 창


def test_sw_click_skips_popout_windows():
    """따로 창(`?chrome=0` 최상위)은 포커스가 있어도 후보가 아니다. 후보가 따로 창뿐이면 새 창이다(이슈 #20297 설계 3.6)."""
    pop = _win("p", over="true", focused="true", url="https://wd.example/wd/issues/1?chrome=0")
    assert _sw(_TAP, f"[{pop},{_win('a', over='true')}]")[0] == ["a", "wd-over"]
    assert _sw(_TAP, f"[{pop}]") == [["open", _TO]]


def test_note_over_takes_only_console_addresses():
    """판은 같은 출처·같은 접두 안 주소만 연다 — 밖 주소와 스크립트 주소는 빈 글이다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    urls = ["https://wd.example/wd/perm/k", "https://wd.example/wd/decisions?d=1#dec-1", "https://evil.example/wd/", "//evil.example/wd/",
            "https://wd.example/other", "https://wd.example/wdx/", "javascript:alert(1)", "data:text/html,x"]
    js = ("var window = {WD_BASE: '/wd'};" + ui.NOTEOVER_JS + f"\nconsole.log(JSON.stringify({json.dumps(urls)}.map(function(u){{"
          " return window.esqNoteOver.inner(u, 'https://wd.example/wd/issues/1'); })));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == ["https://wd.example/wd/perm/k?chrome=0", "https://wd.example/wd/decisions?d=1&chrome=0#dec-1"] + [""] * 6


def test_perm_page_runs_only_the_return_button_script():
    """승인 화면의 CSP 는 「보던 화면으로」 스크립트 한 벌만 해시로 열고, 관제소 자신만 이 화면을 덮어 띄운다."""
    csp = dict(permask.PAGE_HEADERS)["Content-Security-Policy"]
    want = base64.b64encode(hashlib.sha256(ui.NOTEBACK_JS.encode()).digest()).decode()
    assert f"script-src 'sha256-{want}';" in csp and "frame-ancestors 'self'" in csp and "default-src 'none'" in csp
    page = permask.render_missing()
    assert page.count("<script") == 1 and f"<script>{ui.NOTEBACK_JS}</script>" in page


_CACHE = r"""
var boxed = [];                      /* 캐시 `wp-events` 대역 — 넣은 차례대로 */
globalThis.caches = {open: async function(){ return {
  put: async function(u){ boxed.push(u); }, keys: async function(){ return boxed.map(function(u){ return {url: u}; }); },
  delete: async function(k){ boxed = boxed.filter(function(u){ return u !== k.url; }); }}; }};
var net = 0;                                      /* net: 0 못 닿음, 그 밖은 HTTP 상태 */
fetch = async function(u){ if (!net) throw new Error('불통');
  log.push(['sent', new URL(u).searchParams.get('eventId'), /^\d{13}$/.test(new URL(u).searchParams.get('t'))]); return {status: net}; };
function ev(id){ return push(function(){ return {title: id, eventId: id}; }); }
log.sent = function(){ return log.filter(function(x){ return x[0] === 'sent'; }); };
"""


def _sw_events(script):
    return _sw(_CACHE + script + "log.splice(0, log.length, log.sent(), boxed.length);")


def test_sw_keeps_events_when_console_unreachable_and_sends_later():
    """못 닿으면 기록을 남기고, 다음 알림 때 오래된 것부터 폰이 겪은 시각과 함께 보낸다(이슈 #2406 실기기 실측)."""
    assert _sw_events("await ev('1'); await ev('2');") == [[], 2]
    assert _sw_events("await ev('1'); await ev('2'); net = 200; await ev('3');") == [
        [["sent", "1", True], ["sent", "2", True], ["sent", "3", True]], 0]


def test_sw_flushes_on_page_message_and_drops_rejected_but_keeps_5xx():
    assert _sw_events("await ev('1'); net = 200; await fire('message', {data: {type: 'wp-flush'}});") == [[["sent", "1", True]], 0]
    assert _sw_events("net = 404; await ev('1');") == [[["sent", "1", True]], 0]      # 플러그인 꺼짐 — 쌓지 않는다
    assert _sw_events("net = 502; await ev('1');") == [[["sent", "1", True]], 1]


def test_sw_event_box_is_capped():
    got = _sw_events("for (var i = 0; i < 60; i++) await ev(String(i)); net = 200; await fire('message', {data: {type: 'wp-flush'}});")
    assert len(got[0]) == 50 and got[0][0][1] == "10" and got[1] == 0
