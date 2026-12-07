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


def test_sw_click_opens_body_button_or_home():
    data = "{url: 'https://wd.example/wd/issues/1', actionUrls: {a1: 'https://wd.example/wd/decisions?d=1&o=1'}}"
    assert _sw(f"await click('', {data}); await click('a1', {data}); await click('', {{}});") == [
        ["open", "https://wd.example/wd/issues/1"], ["open", "https://wd.example/wd/decisions?d=1&o=1"],
        ["open", "https://wd.example/wd/"]]


def test_sw_click_moves_open_window_or_falls_back():
    data = "{url: 'https://wd.example/wd/issues/1'}"
    ok = ("[{url: 'https://wd.example/wd/', navigate: async function(u){ log.push(['move', u]); return null; },"
          " focus: async function(){ log.push(['focus']); }}]")
    assert _sw(f"await click('', {data});", ok) == [["move", "https://wd.example/wd/issues/1"], ["focus"]]
    bad = "[{url: 'https://wd.example/wd/', navigate: async function(){ throw new Error('막힘'); }}]"
    assert _sw(f"await click('', {data});", bad) == [["open", "https://wd.example/wd/issues/1"]]
