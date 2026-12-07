"""서비스 워커 `/sw.js`(이슈 #2406 W1) — 고정 주소·js 형식·no-cache·토큰 없이 열린다. 본문은 `web/sw.js` 그대로이고
비밀(토큰 머리 이름)이 없다."""
import json
import shutil
import subprocess

import pytest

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
    openWindow: async function(u){ log.push(['open', u]); }}};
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
    assert got == [["close", "n1"], ["show", "제목", "n9", icon, 1]] + [["show", "관제소", "", icon, 0]] * 3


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


def test_sw_status_card_is_not_shown_while_console_is_focused():
    """관제소 창이 앞에 있으면 카드는 안 띄우고 거두기만 한다. 다른 알림은 그대로 띄운다."""
    win = "[{url: 'https://wd.example/wd/', focused: true}]"
    got = _sw(_CARD + "await push(card('100', '2건')); await push(function(){ return {title: 'x', tag: 'n9'}; });", win)
    assert got == [["close", "n1"], ["show", "x", False]]


def test_sw_click_opens_body_button_or_home():
    data = "{url: 'https://wd.example/wd/issues/1', actionUrls: {a1: 'https://wd.example/wd/decisions?d=1&o=1'}}"
    assert _sw(f"await click('', {data}); await click('a1', {data}); await click('', {{}});") == [
        ["open", "https://wd.example/wd/issues/1"], ["open", "https://wd.example/wd/decisions?d=1&o=1"],
        ["open", "https://wd.example/wd/?open=1"]]          # 갈 곳 없는 알림 — 고른 첫 화면(이슈 #20025)


def test_sw_click_moves_open_window_or_falls_back():
    data = "{url: 'https://wd.example/wd/issues/1'}"
    ok = ("[{url: 'https://wd.example/wd/', navigate: async function(u){ log.push(['move', u]); return null; },"
          " focus: async function(){ log.push(['focus']); }}]")
    assert _sw(f"await click('', {data});", ok) == [["move", "https://wd.example/wd/issues/1"], ["focus"]]
    bad = "[{url: 'https://wd.example/wd/', navigate: async function(){ throw new Error('막힘'); }}]"
    assert _sw(f"await click('', {data});", bad) == [["open", "https://wd.example/wd/issues/1"]]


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
