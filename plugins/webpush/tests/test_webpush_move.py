"""도메인으로 옮기는 차례의 알림 걸음 둘(이슈 #20149) — 조각 `settings.domain`, 구독 끄기 단추, `/webpush` 의 안내."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # wpfake
import config  # noqa: E402
import ui  # noqa: E402
import wpfake  # noqa: E402
import wppage  # noqa: E402

D = "https://out.example/watchdog/c/alice"
WEBPUSH = os.path.join(_PLUGIN, "web", "webpush.js")


@pytest.fixture
def conf(monkeypatch, tmp_path):
    wpfake.env(monkeypatch, tmp_path, "http://127.0.0.1:9")
    yield
    config.set_request_base(None)
    ui.set_domain("")


def test_steps_have_the_button_only_on_the_direct_screen(conf):
    direct, domain = wppage.move_steps(D, True), wppage.move_steps(D, False)
    for html in (direct, domain):
        assert html.count("<li") == html.count("</li>") == 2
        assert f'href="{D}/webpush" target="_blank" rel="noopener"' in html and "알림이 두 번 온다" in html
    assert direct.count("<button") == 1 and 'data-wp-act="unsub"' in direct and 'data-icon="/assets/' in direct
    assert "<button" not in domain and "data-wp-" not in domain and "직접 주소로 연 설정 화면" in domain


def test_no_steps_without_the_push_server(monkeypatch):
    wpfake.no_env(monkeypatch)
    assert wppage.move_steps(D, True) == ""


def test_webpush_page_says_where_to_subscribe(conf):
    def told():
        return re.search(r"알아 둘 것.*", wppage.page("/webpush", {})[1], re.S)[0]
    assert "평소 여는 바로가기로" in told() and "두 번 온다" not in told()
    ui.set_domain(D)
    assert f'구독은 <a href="{D}/webpush" target="_blank" rel="noopener">도메인으로 연 화면</a>에서 한다' in told()
    assert "평소 여는 바로가기로" not in told() and "둘 다 구독하면 알림이 두 번 온다" in told()
    config.set_request_base("/watchdog/c/alice", "https://out.example")
    assert "구독은 도메인으로 연 이 화면에서 한다" in told() and f"{D}/webpush" not in told()


_MOVE_JS = r"""
const fs = require('fs'), vm = require('vm');
const [file, hasSub, reply] = [process.argv[1], process.argv[2] === '1', JSON.parse(process.argv[3])];
let sub = hasSub ? {unsubscribe: async () => { sub = null; }, toJSON: () => ({})} : null, posts = [], regs = [], press;
const sw = {active: null, getNotifications: async () => [], pushManager: {getSubscription: async () => sub}};
const btn = {disabled: true, getAttribute: () => 'unsub'}, state = {textContent: ''}, msg = {textContent: ''};
const li = {querySelector: s => ({'[data-wp-off]': btn, '[data-wp-state]': state, '[data-wp-msg]': msg})[s] || null,
            getAttribute: () => '/assets/i.png', addEventListener: (k, f) => { press = f; }};
const doc = {hidden: false, getElementById: id => id === 'webpush-move' ? li : null,
             querySelector: s => s.includes('data-token') ? {getAttribute: () => 'tok'} : null, addEventListener() {}, removeEventListener() {}};
const win = {isSecureContext: true, PushManager: 1, Notification: 1, location: {pathname: '/settings'}};
vm.runInNewContext(fs.readFileSync(file, 'utf8'), {window: win, document: doc, URLSearchParams, Date, Promise, encodeURIComponent,
  localStorage: {getItem: k => k === 'wd.webpush.device' ? 'abcd1234' : String(Date.now()), setItem() {}, removeItem() {}},
  Notification: {permission: 'granted'}, location: win.location,
  navigator: {serviceWorker: {getRegistration: async () => sw, register: async u => { regs.push(u); }, ready: Promise.resolve(sw)}},
  fetch: async (u, o) => { if (o && o.method === 'POST') posts.push([u, String(o.body)]); return {json: async () => u.includes('unsubscribe') ? reply : {ok: true}}; }});
const tick = () => new Promise(r => setTimeout(r, 20)), now = () => [btn.disabled, state.textContent, msg.textContent];
(async () => {
  await tick(); const out = [now()];
  if (hasSub) { press({target: {closest: () => btn}}); await tick(); out.push(now()); }
  out.push(posts.filter(p => p[0].includes('unsubscribe')).map(p => p[1]), regs);
  console.log(JSON.stringify(out));
})();
"""


def _move(has_sub, reply=None):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — webpush.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", _MOVE_JS, WEBPUSH, "1" if has_sub else "0", json.dumps(reply or {"ok": True})],
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_the_button_turns_off_this_address_and_says_so():
    before, after, posts, regs = _move(True)
    assert before == [False, "이 기기는 이 주소로 알림을 받고 있다", ""]
    assert after == [True, "이 기기는 이 주소로 알림을 받지 않는다", "해지했다"]
    assert posts == ["device=abcd1234&token=tok"] or posts == ["token=tok&device=abcd1234"]
    assert regs == ["/sw.js?icon=%2Fassets%2Fi.png"]             # 다시 등록해도 아이콘 주소를 잃지 않는다


def test_the_button_stays_pressable_when_the_server_refuses():
    _before, after, _posts, _regs = _move(True, {"ok": False, "code": "UNREACHABLE"})
    assert after == [False, "이 기기는 이 주소로 알림을 받고 있다", "서버 구독 해지 실패 — UNREACHABLE"]


def test_nothing_to_turn_off_is_said_and_locked():
    before, posts, _regs = _move(False)
    assert before == [True, "이 기기는 이 주소로 알림을 받지 않는다", ""] and posts == []
