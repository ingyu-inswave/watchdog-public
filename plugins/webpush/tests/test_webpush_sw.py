"""서비스 워커·화면 스크립트의 갈래 가르기(이슈 #20072 Task 6) — 표지(tag)와 카드 주소 쿼리로 소리·작은 아이콘·큰 아이콘을 고르고,
밀어 치움을 기록하고, 화면이 앞에 올 때 본 때를 보낸다. node 가 없으면 건너뛴다(순수 함수 `look` 은 실제로 실행해 견준다)."""
import json
import os
import shutil
import subprocess
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ROOT = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, _ROOT)                                       # 핵심
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # wpfake
import pytest  # noqa: E402
import wppage  # noqa: E402

SW = os.path.join(_ROOT, "web", "sw.js")
WEBPUSH = os.path.join(_PLUGIN, "web", "webpush.js")
A = "/wd/assets/"


def _node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 서비스 워커·화면 스크립트 동작 검사를 건너뛴다")
    return node


def _read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


_SW_HARNESS = r"""
var H = {}, log = [], hits = [];
var self = {
  location: {href: 'https://wd.example/wd/sw.js?icon=%2Fwd%2Fassets%2Fi.png', origin: 'https://wd.example'},
  addEventListener: function(k, f){ H[k] = f; }, skipWaiting: function(){},
  registration: {scope: 'https://wd.example/wd/',
    getNotifications: async function(){ return []; },
    showNotification: async function(t, o){ log.push({title: t, o: o}); }},
  clients: {claim: function(){}, matchAll: async function(){ return []; }}};
var fetch = async function(u){ hits.push(String(u)); return {status: 200}; };
function fire(k, e){ var p; e.waitUntil = function(x){ p = x; }; H[k](e); return p; }
function push(d){ return fire('push', {data: {json: function(){ return d; }}}); }
"""


def _sw(script):
    js = _SW_HARNESS + _read(SW) + "\n(async function(){" + script + "})().then(function(){ console.log(JSON.stringify(OUT)); });"
    p = subprocess.run([_node(), "-e", "var OUT;" + js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_look_picks_sound_badge_and_icon_by_tag_and_card_query():
    """표지 갈래 여덟 줄 — 할 일·답·낱장·카드 셋(안 본·본 것만·못 셈)·쿼리 없는 카드·그 밖. 9 넘는 수는 9plus, 수가 없으면 앱 아이콘."""
    cases = [("n12", ""), ("wd.talk.7", ""), ("i3", ""),
             ("wd.status", "/wd/issues?wdc=new&wdn=4"), ("wd.status", "/wd/issues?wdc=new&wdn=12"),
             ("wd.status", "/wd/issues?wdc=calm&wdn=2"), ("wd.status", "/wd/issues?wdc=unknown"),
             ("wd.status", "/wd/"), ("wd.status", "/wd/issues?wdc=new"), ("zz", ""), ("", "")]
    got = _sw("OUT = " + json.dumps(cases) + ".map(function(c){ return look(c[0], c[1]); });")
    ico = A + "i.png"
    assert got == [
        {"silent": False, "badge": A + "badge-assignment-96.png", "icon": A + "notif-todo-192.png"},
        {"silent": False, "badge": A + "badge-forum-96.png", "icon": A + "notif-reply-192.png"},
        {"silent": False, "badge": A + "badge-notifications-96.png", "icon": ico},
        {"silent": True, "badge": A + "badge-assignment-96.png", "icon": A + "notif-count-4-192.png"},
        {"silent": True, "badge": A + "badge-assignment-96.png", "icon": A + "notif-count-9plus-192.png"},
        {"silent": True, "badge": A + "badge-check_circle_outline-96.png", "icon": A + "notif-calm-192.png"},
        {"silent": True, "badge": A + "badge-sync-96.png", "icon": A + "notif-unknown-192.png"},
        {"silent": True, "badge": "", "icon": ico},                                    # 쿼리 없음 — 지금처럼 앱 아이콘
        {"silent": True, "badge": A + "badge-assignment-96.png", "icon": ico},         # 안 본인데 수가 없다 — 큰 아이콘은 앱 아이콘
        {"silent": False, "badge": "", "icon": ico},
        {"silent": False, "badge": "", "icon": ico},
    ]


def test_look_asset_names_exist_in_console_asset_list():
    """sw.js 가 부르는 고정 이름은 전부 콘솔이 내는 자산(`console.ASSET_STATIC`)에 있다 — 없으면 알림 그림이 깨진다."""
    import console
    names = set(console.ASSET_STATIC)
    import re
    used = set(re.findall(r"(?:badge|notif)-[A-Za-z0-9_]+-?\d*-?\d*\.png", _read(SW)))
    assert used and used <= names, sorted(used - names)
    # 이름을 조립하는 자리(`notif-count-<n>-192`)는 열거해 대조한다
    built = {f"notif-count-{n}-192.png" for n in (*range(1, 10), "9plus")}
    assert built <= names


def test_push_shows_with_look_options_and_renotify_for_sounded_tags_only():
    """`onPush` 가 `look` 결과를 싣는다. 소리 나는 할 일·답 낱장은 같은 표지로 바꿔 껴도 소리가 나게 renotify, 카드는 소리 없음."""
    got = _sw("await push({title: 'a', tag: 'n5', eventId: '1'});"
              "await push({title: 'b', tag: 'wd.talk.3', eventId: '2'});"
              "await push({title: 'c', tag: 'wd.status', eventId: '3', url: '/wd/?wdc=calm&wdn=1'});"
              "await push({title: 'd', tag: 'i9', eventId: '4'});"
              "OUT = log.map(function(l){ return [l.title, !!l.o.silent, !!l.o.renotify, l.o.badge || '', l.o.icon || '']; });")
    assert got == [
        ["a", False, True, A + "badge-assignment-96.png", A + "notif-todo-192.png"],
        ["b", False, True, A + "badge-forum-96.png", A + "notif-reply-192.png"],
        ["c", True, False, A + "badge-check_circle_outline-96.png", A + "notif-calm-192.png"],
        ["d", False, False, A + "badge-notifications-96.png", A + "i.png"],
    ]


def test_push_without_tag_has_no_renotify_and_keeps_app_icon():
    """tag 가 없으면 renotify 를 못 쓴다(브라우저가 TypeError) — 켜지 않는다."""
    got = _sw("await push({title: 'x'}); OUT = [!!log[0].o.renotify, log[0].o.icon, 'badge' in log[0].o];")
    assert got == [False, A + "i.png", False]


def test_notificationclose_records_a_close_event():
    """밀어 치움 — `notificationclose` 가 `type=close` 관측 한 줄을 보낸다(할 일 하나를 「봤다」로 센다)."""
    got = _sw("var e = {notification: {tag: 'n9', data: {eventId: '77'}}}; await fire('notificationclose', e);"
              "OUT = hits.filter(function(u){ return u.indexOf('/webpush/event') >= 0; })"
              ".map(function(u){ var q = new URL(u).searchParams; return [q.get('type'), q.get('eventId'), q.get('tag')]; });")
    assert got == [["close", "77", "n9"]]


def test_sw_comment_and_header_do_not_claim_old_status_close():
    """상태 카드는 늘 선다 — 화면 스크립트의 거두기 정규식에 `wd.status` 가 없다."""
    js = _read(WEBPUSH)
    line = next(ln for ln in js.splitlines() if "shown = (await r.getNotifications())" in ln)
    assert r"n\d+" in line and "wd" not in line
    assert "답할 결정이 없을 때 닫는다" not in js


# ── 화면 스크립트 ──

_PAGE_JS = r"""
const fs = require('fs'), vm = require('vm');
let on = {}, posts = [], now = 1000000, path = PATH, hasTok = HASTOK;
const reg = {active: null, getNotifications: async () => []};
const doc = {hidden: false, getElementById: () => null,
             querySelector: s => hasTok && s.indexOf('data-token') >= 0 ? ({getAttribute: () => 'tok'}) : null,
             addEventListener: (k, f) => { on[k] = f; }, removeEventListener: () => {}};
const win = {isSecureContext: true, PushManager: 1, Notification: 1, WD_BASE: '/wd', location: {pathname: path}};
class D extends Date { static now() { return now; } }
const box = {window: win, document: doc, localStorage: {getItem: () => null}, URLSearchParams, Date: D, Promise,
  Notification: {permission: 'granted'}, navigator: {serviceWorker: {getRegistration: async () => reg}}, location: win.location,
  fetch: async (u, o) => { if (o && o.method === 'POST') posts.push([String(u), String(o.body)]); return {json: async () => ({ok: true, tags: []})}; }};
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), box);
const tick = () => new Promise(r => setTimeout(r, 20));
(async () => {
  const out = [];
  await tick(); out.push(posts.filter(p => p[0].includes('/webpush/seen')).length);
  doc.hidden = true; on.visibilitychange(); now += 1000; doc.hidden = false; on.visibilitychange(); await tick();
  out.push(posts.filter(p => p[0].includes('/webpush/seen')).length);        // 10초 안 — 되풀이 안 함
  now += 11000; doc.hidden = true; on.visibilitychange(); doc.hidden = false; on.visibilitychange(); await tick();
  out.push(posts.filter(p => p[0].includes('/webpush/seen')).length);        // 10초 뒤 — 다시
  out.push(posts.filter(p => p[0].includes('/webpush/seen')).map(p => new URLSearchParams(p[1]).get('talk')));
  console.log(JSON.stringify(out));
})();
"""


def _page(path, tok=True):
    js = _PAGE_JS.replace("PATH", json.dumps(path)).replace("HASTOK", "true" if tok else "false")
    p = subprocess.run([_node(), "-e", js, WEBPUSH], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_screen_posts_seen_on_load_and_on_return_but_not_within_ten_seconds():
    assert _page("/wd/issues") == [1, 1, 2, [None, None]]


def test_talk_screen_sends_its_issue_number():
    assert _page("/wd/issues/42/talk") == [1, 1, 2, ["42", "42"]]
    assert _page("/issues/7/talk/")[3] == ["7", "7"]
    assert _page("/wd/issues/42/talk/x")[3] == [None, None]


def test_screen_without_token_does_not_post_seen():
    assert _page("/wd/issues", tok=False)[0:3] == [0, 0, 0]


_LOAD_JS = r"""
const fs = require('fs'), vm = require('vm'), C = JSON.parse(process.argv[2]);
let on = {}, posts = 0, now = 1000000;
const reg = {active: null, getNotifications: async () => []};
const add = (k, f) => { (on[k] = on[k] || []).push(f); }, del = (k, f) => { on[k] = (on[k] || []).filter(x => x !== f); };
const fire = k => (on[k] || []).slice().forEach(f => f({}));
const doc = {hidden: !!C.hidden, getElementById: () => null, addEventListener: add, removeEventListener: del,
             querySelector: s => s.indexOf('data-token') >= 0 ? {getAttribute: () => 'tok'}
               : C.meta && s.indexOf(C.meta) >= 0 ? {} : null};
const loc = {pathname: '/wd/issues', search: '?a=1'};
const win = {isSecureContext: true, PushManager: 1, Notification: 1, WD_BASE: '/wd', location: loc};
class D extends Date { static now() { return now; } }
const box = {window: win, document: doc, location: loc, localStorage: {getItem: () => null}, URLSearchParams, Date: D, Promise,
  sessionStorage: {getItem: k => { if (C.boom) throw new Error('막힘'); return k === 'wd.move.auto' ? (C.mark || null) : null; },
                   removeItem: () => { throw new Error('표지는 fresh.js 가 지운다'); }},
  Notification: {permission: 'granted'}, navigator: {serviceWorker: {getRegistration: async () => reg}},
  fetch: async (u, o) => { if (o && o.method === 'POST' && String(u).includes('/webpush/seen')) posts++; return {json: async () => ({ok: true, tags: []})}; }};
if (C.nav) box.performance = win.performance = {getEntriesByType: () => [{type: C.nav}]};
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), box);
const tick = () => new Promise(r => setTimeout(r, 20));
(async () => {
  const out = [];
  await tick(); out.push(posts);
  for (const k of C.then || []) {
    now += 11000;
    if (k === 'visible' || k === 'hidden') { doc.hidden = k === 'hidden'; fire('visibilitychange'); } else fire(k);
    await tick(); out.push(posts);
  }
  console.log(JSON.stringify(out));
})();
"""


def _load(**c):
    p = subprocess.run([_node(), "-e", _LOAD_JS, WEBPUSH, json.dumps(c)], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


HERE = "/wd/issues?a=1"


def test_human_load_sends_seen_at_once_and_input_adds_nothing():
    """사람이 연 화면은 바로 보낸다 — 새로 열기, 손으로 다시 읽기, 다른 화면의 낡은 표지, 저장소가 막힌 창."""
    for c in ({"nav": "navigate"}, {"nav": "reload"}, {"nav": "reload", "mark": "/wd/other"}, {"nav": "navigate", "mark": HERE},
              {"nav": "back_forward"}, {"nav": "reload", "boom": True}, {}):
        assert _load(then=["pointerdown", "keydown"], **c) == [1, 1, 1], c


def test_load_without_a_human_waits_for_input_or_return():
    """스스로 다시 실린 화면(표지 + reload)·`meta refresh` 화면·가려진 채 실린 화면은 싣는 순간 안 보내고, 첫 손길이나 앞으로 올 때 한 번 보낸다."""
    for c in ({"nav": "reload", "mark": HERE}, {"mark": HERE}, {"nav": "navigate", "meta": "wd-refresh"}, {"nav": "reload", "meta": "wd-refresh"},
              {"nav": "reload", "meta": "data-slot-refresh"}):
        assert _load(then=["pointerdown", "keydown", "pointerdown"], **c) == [0, 1, 1, 1], c
        assert _load(then=["keydown", "pointerdown"], **c) == [0, 1, 1], c
        assert _load(then=["hidden", "visible", "pointerdown"], **c) == [0, 0, 1, 1], c
    assert _load(hidden=True, nav="navigate", then=["visible", "keydown"]) == [0, 1, 1]


def test_screens_that_reload_themselves_leave_the_mark():
    """스스로 다시 읽는 스크립트(신선도·머지 큐 30초)는 같은 표지를 남기고 다시 읽는다 — 표지를 읽는 쪽과 열쇠가 같다."""
    key = "wd.move.auto"
    assert f"'{key}'" in _read(WEBPUSH) and f"AUTO='{key}'" in _read(os.path.join(_ROOT, "web", "fresh.js"))
    mq = _read(os.path.join(_ROOT, "web", "mq.js"))
    timer = mq[mq.index("root.hasAttribute('data-mqreload')"):]
    assert timer.index(f"sessionStorage.setItem('{key}',location.pathname+location.search)") < timer.index("location.reload()")


def test_screen_has_icon_test_button():
    code, html, _ = wppage.page("/webpush", {})
    assert code == 200 and 'data-wp-act="icons"' in html and "아이콘 시험" in html
    js = _read(WEBPUSH)
    for tag in ("notif-todo", "notif-count-4", "notif-calm", "notif-unknown", "wd.icontest."):
        assert tag in js, tag
