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
        {"silent": False, "badge": A + "badge-radar-todo-96.png", "icon": A + "notif-todo-192.png"},
        {"silent": False, "badge": A + "badge-radar-96.png", "icon": A + "notif-reply-192.png"},
        {"silent": False, "badge": A + "badge-radar-96.png", "icon": ico},
        {"silent": True, "badge": A + "badge-radar-todo-96.png", "icon": A + "notif-count-4-192.png"},
        {"silent": True, "badge": A + "badge-radar-todo-96.png", "icon": A + "notif-count-9plus-192.png"},
        {"silent": True, "badge": A + "badge-radar-96.png", "icon": A + "notif-calm-192.png"},
        {"silent": True, "badge": A + "badge-radar-96.png", "icon": A + "notif-unknown-192.png"},
        {"silent": True, "badge": A + "badge-radar-96.png", "icon": ico},                                    # 쿼리 없음 — 앱 아이콘
        {"silent": True, "badge": A + "badge-radar-todo-96.png", "icon": ico},         # 안 본인데 수가 없다 — 큰 아이콘은 앱 아이콘
        {"silent": False, "badge": A + "badge-radar-96.png", "icon": ico},
        {"silent": False, "badge": A + "badge-radar-96.png", "icon": ico},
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
        ["a", False, True, A + "badge-radar-todo-96.png", A + "notif-todo-192.png"],
        ["b", False, True, A + "badge-radar-96.png", A + "notif-reply-192.png"],
        ["c", True, False, A + "badge-radar-96.png", A + "notif-calm-192.png"],
        ["d", False, False, A + "badge-radar-96.png", A + "i.png"],
    ]


def test_ringing_status_card_sounds_and_renotifies():
    """이슈 #20176 — 묶은 할 일이 울릴 차례인 맨 위 카드(`wds=1`)만 소리와 renotify, 같은 카드라도 쿼리가 없으면 소리 없음.
    본 할 일만 남은 카드(`wdc=calm`)는 `wds` 가 붙어 와도 울리지 않는다."""
    got = _sw("await push({title: 'r', tag: 'wd.status', eventId: '1', url: '/wd/?wdc=new&wdn=2&wds=1'});"
              "await push({title: 's', tag: 'wd.status', eventId: '2', url: '/wd/?wdc=new&wdn=2'});"
              "await push({title: 'c', tag: 'wd.status', eventId: '3', url: '/wd/?wdc=calm&wdn=0&wds=1'});"
              "OUT = log.map(function(l){ return [l.title, !!l.o.silent, !!l.o.renotify]; });")
    assert got == [["r", False, True], ["s", True, False], ["c", True, False]]


def test_push_without_tag_has_no_renotify_and_keeps_app_icon():
    """tag 가 없으면 renotify 를 못 쓴다(브라우저가 TypeError) — 켜지 않는다."""
    got = _sw("await push({title: 'x'}); OUT = [!!log[0].o.renotify, log[0].o.icon, log[0].o.badge];")
    assert got == [False, A + "i.png", A + "badge-radar-96.png"]


def test_reshown_notification_keeps_the_radar_badge():
    """탭했는데 창을 못 열어 되돌린 알림도 같은 작은 아이콘이다 — 안 실으면 브라우저 그림이 선다(이슈 #20139)."""
    got = _sw("var out = [];"
              "for (var d of [{tag: 'n5', data: {url: ''}}, {tag: 'wd.status', data: {url: '/wd/?wdc=new&wdn=2'}}, {tag: 'i1', data: null}])"
              " { await tapped(Object.assign({title: 't'}, d), 'https://wd.example/wd/'); out.push(log.pop().o.badge); }"
              "OUT = out;")
    assert got == [A + "badge-radar-todo-96.png", A + "badge-radar-todo-96.png", A + "badge-radar-96.png"]


def test_notificationclose_records_a_close_event():
    """밀어 치움 — `notificationclose` 가 `type=close` 관측 한 줄을 보낸다(할 일 하나를 「봤다」로 센다)."""
    got = _sw("var e = {notification: {tag: 'n9', data: {eventId: '77'}}}; await fire('notificationclose', e);"
              "OUT = hits.filter(function(u){ return u.indexOf('/webpush/event') >= 0; })"
              ".map(function(u){ var q = new URL(u).searchParams; return [q.get('type'), q.get('eventId'), q.get('tag')]; });")
    assert got == [["close", "77", "n9"]]


def test_sw_comment_and_header_do_not_claim_old_status_close():
    """상태 카드는 늘 선다 — 화면 스크립트의 거두기 정규식에 `wd.status` 가 없다(원장 행 `n<id>` 와 결정 장 `wd.dec.<이슈>` 만 묻는다)."""
    js = _read(WEBPUSH)
    line = next(ln for ln in js.splitlines() if "shown = (await r.getNotifications())" in ln)
    assert r"n\d+" in line and r"wd\.dec\.\d+" in line and "wd.status" not in line and "wd.talk" not in line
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


def test_plain_chat_screen_sends_its_number_too():
    """대화(이슈 #20544) 화면 `/talk/<번호>` 도 그 대화의 답 카드를 닫는다. 목록 `/talk` 와 다른 길은 아니다."""
    assert _page("/wd/talk/42")[3] == ["42", "42"]
    assert _page("/talk/7/")[3] == ["7", "7"]
    assert _page("/talk")[3] == [None, None] and _page("/wd/talk/42/x")[3] == [None, None]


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
if ('shell' in C) win.parent = {wdDesk: {auto: w => w === win ? C.shell : 'x'}};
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


def test_slot_asks_the_desk_shell_first():
    """한 창 여러 칸(이슈 #20088)의 칸은 왜 실렸는지를 셸에 묻는다 — 표지는 칸끼리 함께 써서 옆 칸이 덮고, 셸이 스스로 새로 읽으면 칸의 이동은
    reload 가 아니다. 셸이 모르면(null) 지금 판정으로 간다. 가려진 칸과 간격마다 새로 고치는 칸은 셸의 답과 상관없이 기다린다."""
    for c in ({"nav": "reload", "mark": "/wd/other"}, {"nav": "navigate"}, {"nav": "navigate", "boom": True}):
        assert _load(shell=True, then=["pointerdown", "keydown"], **c) == [0, 1, 1], c
    assert _load(shell=False, nav="reload", mark=HERE, then=["keydown"]) == [1, 1]
    assert _load(shell=None, nav="reload", mark=HERE, then=["keydown"]) == [0, 1]
    assert _load(shell=None, nav="navigate", then=["keydown"]) == [1, 1]
    assert _load(shell=False, hidden=True, then=["visible"]) == [0, 1]
    assert _load(shell=False, meta="data-slot-refresh", then=["keydown"]) == [0, 1]


def test_screens_that_reload_themselves_leave_the_mark():
    """스스로 다시 읽는 스크립트(신선도·머지 큐 30초)는 같은 표지를 남기고 다시 읽는다 — 표지를 읽는 쪽과 열쇠가 같다."""
    key = "wd.move.auto"
    assert f"'{key}'" in _read(WEBPUSH) and f"AUTO='{key}'" in _read(os.path.join(_ROOT, "web", "fresh.js"))
    mq = _read(os.path.join(_ROOT, "web", "mq.js"))
    # 머지 큐의 30초 틱(`regrow`)은 목록 칸만 갈아 끼우고(이슈 #20200 판 1) 문서를 다시 싣는 것은 셸이 없는 창 하나뿐이다 — 그 다시 싣기에 표지가 앞선다
    grow = mq[mq.index("function regrow("):mq.index("function settled(")]
    assert grow.count("location.reload()") == 1
    assert grow.index(f"sessionStorage.setItem('{key}',location.pathname+location.search)") < grow.index("location.reload()")
    assert "regrow('tick'" in mq[mq.index("root.hasAttribute('data-mqreload')"):]


def test_screen_has_icon_test_button():
    code, html, _ = wppage.page("/webpush", {})
    assert code == 200 and 'data-wp-act="icons"' in html and "아이콘 시험" in html
    js = _read(WEBPUSH)
    for tag in ("notif-todo", "notif-count-4", "notif-calm", "notif-unknown", "wd.icontest."):
        assert tag in js, tag


def test_acct_card_sounds_and_renotifies_only_with_wds():
    """한도 알림 카드(이슈 #20290, 판단 29·30) — 표지 `wd.acct` 는 소리 차례(주소 쿼리 `wds=1`)만 소리와 renotify, 고쳐 쓰기는 조용히."""
    got = _sw("await push({title: 's', tag: 'wd.acct', eventId: '1', url: '/wd/issues?wds=1#wf-g-lim'});"
              "await push({title: 'q', tag: 'wd.acct', eventId: '2', url: '/wd/issues#wf-g-lim'});"
              "OUT = log.map(function(l){ return [l.title, !!l.o.silent, !!l.o.renotify, l.o.tag]; });")
    assert got == [["s", False, True, "wd.acct"], ["q", True, False, "wd.acct"]]
    src = _read(SW)
    assert "var ACCT = 'wd.acct'" in src and "opts.tag === ACCT" in src


def test_look_dec_tag():
    """이슈 #20415 — 결정 장(`wd.dec.<이슈>`)은 소리 나는 할 일 그림이다."""
    got = _sw("OUT = look('wd.dec.77', '/wd/decisions?d=5');")
    assert got == {"silent": False, "badge": A + "badge-radar-todo-96.png", "icon": A + "notif-todo-192.png"}


def test_look_quiet_query():
    """이슈 #20415 — 주소 쿼리 `wds=0` 은 그 장의 그림은 두고 소리만 끈다. 쿼리가 없으면 지금대로."""
    got = _sw("OUT = [look('i9', '/wd/batch?wds=0'), look('wd.dec.77', '/wd/decisions?d=5&wds=0'), look('i9', '/wd/batch'),"
              "look('n3', '/wd/notifications?wds=0')];")
    ico = A + "i.png"
    assert got == [
        {"silent": True, "badge": A + "badge-radar-96.png", "icon": ico},
        {"silent": True, "badge": A + "badge-radar-todo-96.png", "icon": A + "notif-todo-192.png"},
        {"silent": False, "badge": A + "badge-radar-96.png", "icon": ico},
        {"silent": True, "badge": A + "badge-radar-todo-96.png", "icon": A + "notif-todo-192.png"},
    ]


def test_look_status_ignores_wds0():
    """맨 위 카드는 `wds=1` 만 읽는다 — `wds=0` 은 소리 판정을 바꾸지 않는다(원래 조용, 울릴 때만 `wds=1`)."""
    got = _sw("OUT = [look('wd.status', '/wd/?wdc=new&wdn=1&wds=0'), look('wd.status', '/wd/?wdc=new&wdn=1&wds=1'),"
              "look('wd.acct', '/wd/issues?wds=0'), look('wd.acct', '/wd/issues?wds=1')];")
    assert [g["silent"] for g in got] == [True, False, True, False]


def test_renotify_dec():
    """이슈 #20415 — 결정 장은 같은 표지로 바꿔 껴도 소리가 나게 renotify, 조용한 장(`wds=0`)은 renotify 없이 조용히."""
    got = _sw("await push({title: 'd', tag: 'wd.dec.77', eventId: '1', url: '/wd/decisions?d=5'});"
              "await push({title: 'q', tag: 'wd.dec.77', eventId: '2', url: '/wd/decisions?d=5&wds=0'});"
              "OUT = log.map(function(l){ return [l.title, !!l.o.silent, !!l.o.renotify, l.o.tag]; });")
    assert got == [["d", False, True, "wd.dec.77"], ["q", True, False, "wd.dec.77"]]


_LANES = [("ask", "답 필요"), ("alert", "이상"), ("result", "결과"), ("log", "기록")]


def test_look_lane_icon_by_title_head():
    """이슈 #20415 판 3 — 제목 머리 말 + ` · ` 이면 `n<id>`·`i<id>`·`wd.dec.<이슈>` 의 큰 아이콘이 갈래 그림. 작은 아이콘·소리는 그대로."""
    for lane, head in _LANES:
        icon = A + f"notif-lane-{lane}-192.png"
        got = _sw("OUT = [look('n1', '', %s), look('i2', '', %s), look('wd.dec.3', '/wd/decisions?d=5', %s)];"
                  % tuple([json.dumps(head + " · 제목")] * 3))
        assert got == [
            {"silent": False, "badge": A + "badge-radar-todo-96.png", "icon": icon},
            {"silent": False, "badge": A + "badge-radar-96.png", "icon": icon},
            {"silent": False, "badge": A + "badge-radar-todo-96.png", "icon": icon},
        ], lane


def test_look_lane_icon_leaves_talk_status_acct_and_unshaped_titles_alone():
    """답(`wd.talk`)·맨 위 카드·한도 카드는 제목과 상관없이 지금 그대로, 머리 말 없는(옛·머리 말만 붙은) 제목은 갈래 그림이 아니다."""
    head = json.dumps("답 필요 · 제목")
    got = _sw("OUT = [look('wd.talk.7', '', %s), look('wd.status', '/wd/?wdc=calm&wdn=1', %s),"
              "look('wd.acct', '/wd/issues?wds=1', %s), look('n1', '', '이슈 제목'), look('n1', '', '답 필요 제목'),"
              "look('n1', '', '제목 · 답 필요 · x'), look('i2', '', '이상'), look('n1', '')];" % (head, head, head))
    ico, todo = A + "i.png", A + "notif-todo-192.png"
    assert [g["icon"] for g in got] == [A + "notif-reply-192.png", A + "notif-calm-192.png", ico, todo, todo, todo, ico, todo]


def test_sw_lane_head_table_equals_notify_lane_head():
    """sw.js 의 머리 말 → 갈래 표 키가 `notify.LANE_HEAD` 값과 같고, 그림 이름이 콘솔 자산에 있다."""
    import re
    import console
    import notify
    src = _read(SW)
    table = dict(re.findall(r"'([^']+)': 'notif-lane-(\w+)-192\.png'", src[src.index("var LANE_ICON"):src.index("function laneIcon")]))
    assert {h: lane for h, lane in table.items()} == {v: k for k, v in notify.LANE_HEAD.items()}
    for lane in notify.LANE_HEAD:
        assert f"notif-lane-{lane}-192.png" in console.ASSET_STATIC


def test_push_unflattens_only_last_arrow_when_title_has_lane_head():
    """갈래 제목이면 본문의 마지막 ` → ` 하나만 줄바꿈으로(요지 안의 화살표는 그대로), 머리 말 없는 옛 알림·화살표 없는 본문은 그대로."""
    got = _sw("await push({title: '답 필요 · 배포', body: 'A → B 고침 → 이슈 20415', tag: 'n1', eventId: '1'});"
              "await push({title: '기록 · 끝', body: '요지만', tag: 'i2', eventId: '2'});"
              "await push({title: '옛 제목', body: '요지 → 갈 곳', tag: 'n3', eventId: '3'});"
              "await push({title: '결과 · 이미 줄바꿈', body: '요지\\n→ 곳', tag: 'n4', eventId: '4'});"
              "await push({title: '이상 · x', tag: 'n5', eventId: '5'});"
              "OUT = log.map(function(l){ return [l.o.body, l.o.icon]; });")
    assert got == [
        ["A → B 고침\n→ 이슈 20415", A + "notif-lane-ask-192.png"],
        ["요지만", A + "notif-lane-log-192.png"],
        ["요지 → 갈 곳", A + "notif-todo-192.png"],
        ["요지\n→ 곳", A + "notif-lane-result-192.png"],
        ["", A + "notif-lane-alert-192.png"],
    ]


def test_icon_test_button_also_shows_four_lanes():
    """아이콘 시험이 갈래 넷(제목 머리 말 + 본문 `요지\\n→ 갈 곳`)을 더 띄운다."""
    js = _read(WEBPUSH)
    for lane, head in _LANES:
        assert f"notif-lane-{lane}-192.png" in js and head + " · " in js, lane
