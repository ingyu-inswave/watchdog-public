"""쓰던 글을 이 기기에 남기는 조각 `web/keep.js`(이슈 #20683).

앞은 순수 함수를 node 로 잰다(담기, 되살리기, 버리기, 비밀 칸 빼기). 뒤는 진짜 콘솔 라우트(`LiveConsole`)를 브라우저로 열어 인박스를 잰다 —
받아지면 초안이 사라지고 거절되면 남는 두 방향, 두 창, 새로 받기와 셸의 묻는 셈이다. 일정 추가 시트는 플러그인 시험
(`plugins/google/tests/test_event_keep_js.py`)이 잰다. Playwright·node 가 없으면 건너뛴다."""
import json
import re
import shutil
import subprocess
import time

import pytest

import console
import desk
import helpers  # noqa: E402
import tracker
import ui
from helpers import LiveConsole
from test_decpanel_js import PW, needs_browser

DAY = 86400000
NOW = 1_800_000_000_000

_FAKE = r"""
var noop = function(){};
var _ls = {};
var localStorage = {get length(){ return Object.keys(_ls).length; }, key: function(i){ return Object.keys(_ls)[i]; },
  getItem: function(k){ return k in _ls ? _ls[k] : null; }, setItem: function(k, v){ if (localStorage.full) throw new Error('full'); _ls[k] = String(v); },
  removeItem: function(k){ delete _ls[k]; }};
var _ss = {};
var sessionStorage = {get length(){ return Object.keys(_ss).length; }, key: function(i){ return Object.keys(_ss)[i]; },
  getItem: function(k){ return k in _ss ? _ss[k] : null; }, setItem: function(k, v){ _ss[k] = String(v); }, removeItem: function(k){ delete _ss[k]; }};
var document = {addEventListener: noop, querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }, documentElement: {},
  visibilityState: 'hidden', readyState: 'loading', referrer: '', body: {getAttribute: function(){ return null; }}};
var window = {addEventListener: noop, location: {pathname: '/x', search: '', origin: 'http://a'}, localStorage: localStorage, sessionStorage: sessionStorage};
window.top = {};
"""


def _call(expr, pre="", fresh=True):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — keep.js 동작 검사를 건너뛴다")
    js = (_FAKE + str(ui.KEEP_JS) + "\n" + (str(ui.FRESH_JS) if fresh else "") + "\nvar K = window.wdKeep, P = K.pure;\n" + pre
          + "\nconsole.log(JSON.stringify(" + expr + "));")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


# ── 순수 함수 ──

def test_fields_skips_secret_file_hidden_and_unchanged():
    els = [
        {"tagName": "TEXTAREA", "name": "text", "value": "새 글", "defaultValue": ""},
        {"tagName": "INPUT", "type": "text", "name": "same", "value": "그대로", "defaultValue": "그대로"},
        {"tagName": "INPUT", "type": "text", "name": "blanked", "value": "", "defaultValue": "있던 글"},
        {"tagName": "INPUT", "type": "text", "name": "", "value": "이름 없음", "defaultValue": ""},
        {"tagName": "INPUT", "type": "password", "name": "secret", "value": "비밀", "defaultValue": ""},
        {"tagName": "INPUT", "type": "file", "name": "file", "value": "C:/a", "defaultValue": ""},
        {"tagName": "INPUT", "type": "hidden", "name": "token", "value": "tok2", "defaultValue": "tok"},
        {"tagName": "BUTTON", "type": "submit", "name": "go", "value": "1", "defaultValue": ""},
        {"tagName": "INPUT", "type": "date", "name": "date", "value": "2026-12-30", "defaultValue": "2026-12-24"},
        {"tagName": "INPUT", "type": "date", "name": "until", "value": "2026-12-24", "defaultValue": "2026-12-24"},
        {"tagName": "INPUT", "type": "checkbox", "name": "on", "value": "1", "checked": True, "defaultChecked": False},
        {"tagName": "INPUT", "type": "checkbox", "name": "off", "value": "1", "checked": True, "defaultChecked": True},
        {"tagName": "INPUT", "type": "checkbox", "name": "many", "value": "a", "checked": True, "defaultChecked": True},
        {"tagName": "INPUT", "type": "checkbox", "name": "many", "value": "b", "checked": True, "defaultChecked": False},
        {"tagName": "INPUT", "type": "radio", "name": "pick", "value": "a", "checked": False, "defaultChecked": True},
        {"tagName": "INPUT", "type": "radio", "name": "pick", "value": "b", "checked": True, "defaultChecked": False},
        {"tagName": "INPUT", "type": "radio", "name": "still", "value": "a", "checked": True, "defaultChecked": True},
        {"tagName": "SELECT", "type": "select-one", "name": "size", "value": "M",
         "options": [{"value": "S", "selected": False, "defaultSelected": True}, {"value": "M", "selected": True, "defaultSelected": False}]},
        {"tagName": "SELECT", "type": "select-one", "name": "kept", "value": "S",
         "options": [{"value": "S", "selected": True, "defaultSelected": True}, {"value": "M", "selected": False, "defaultSelected": False}]},
    ]
    assert _call(f"P.fields({json.dumps(els)})") == {
        "text": "새 글", "blanked": "", "date": "2026-12-30", "on": True, "many": ["a", "b"], "pick": "b", "size": "M"}


def test_it_judges_by_itself_where_the_refresher_is_not_loaded():
    """데스크톱 셸 문서에는 `web/fresh.js` 가 없다. 있는 문서에서는 두 판정이 같은 함수다."""
    el = '{tagName: "TEXTAREA", name: "text", value: "글", defaultValue: ""}'
    assert _call(f"P.fields([{el}])", fresh=False) == {"text": "글"}
    assert _call(f"[P.dirty({el}), window.wdFresh.pure.dirty({el})]") == [True, True]


def test_loading_it_twice_keeps_the_first():
    assert _call("(function(){ var was = window.wdKeep; __SRC__; return window.wdKeep === was; })()".replace("__SRC__", str(ui.KEEP_JS))) is True


def test_unpack_drops_after_14_days():
    raw = f"P.pack({{text: '글'}}, {NOW}, {{text: ''}})"
    assert _call(f"P.unpack({raw}, {NOW + 13 * DAY})") == {"v": {"text": "글"}, "at": NOW, "base": {"text": ""}}
    assert _call(f"P.unpack({raw}, {NOW + 14 * DAY + 1})") is None
    assert _call(f"[P.unpack(null, {NOW}), P.unpack('', {NOW}), P.unpack('깨진 글', {NOW}), P.unpack('[]', {NOW})]") == [None] * 4


def test_prune_keeps_newest_40():
    rows = [[f"wd.draft::n{i}", json.dumps({"v": {"a": "글"}, "at": NOW - i * 1000})] for i in range(41)]
    assert _call(f"P.prune({json.dumps(rows)}, {NOW})") == ["wd.draft::n40"]
    assert _call(f"P.prune({json.dumps(rows[:40])}, {NOW})") == []
    # 지금 화면의 이름이 가장 오래됐으면 그다음 오래된 것을 버린다
    assert _call(f"P.prune({json.dumps(rows)}, {NOW}, ['wd.draft::n40'])") == ["wd.draft::n39"]
    old = [["wd.draft::old", json.dumps({"v": {"a": "글"}, "at": NOW - 15 * DAY})], ["wd.draft::bad", "깨진 글"]]
    assert sorted(_call(f"P.prune({json.dumps(old)}, {NOW})")) == ["wd.draft::bad", "wd.draft::old"]


def test_stale_compares_the_value_the_draft_was_written_on():
    assert _call("[P.stale({v:{a:'x'}, base:{a:'1'}}, {a:'2'}), P.stale({v:{a:'x'}, base:{a:'1'}}, {a:'1', b:'9'}), P.stale({v:{a:'x'}}, {a:'2'}),"
                 " P.stale(null, {a:'2'}), P.stale({v:'x', base:'옛'}, '새'), P.stale({v:'x', base:'옛'}, '옛')]") == [True, False, False, False, True, False]


# ── 저장 함수 ──

def test_store_roundtrip_and_base_path_in_the_key():
    assert _call("[K.set('a', {text:'글'}, {text:''}), K.get('a').v, K.get('a').base, Object.keys(_ls), (K.del('a'), K.get('a')), Object.keys(_ls)]") == [
        True, {"text": "글"}, {"text": ""}, ["wd.draft::a"], None, []]
    assert _call("(K.set('a', '글'), Object.keys(_ls))", "window.WD_BASE = '/wd';") == ["wd.draft:/wd:a"]
    assert _call("[K.set('a', '글'), K.set('a', {}), K.get('a')]") == [True, True, None]      # 빈 것을 적으면 지운다


def test_set_says_false_when_this_device_did_not_keep_it():
    big = "'가'.repeat(200001)"
    assert _call(f"[K.set('a', {{text: {big}}}), K.get('a')]") == [False, None]
    assert _call("[K.set('a', {text: '가'.repeat(200000)}), K.get('a').v.text.length]") == [True, 200000]
    # 기기 저장소가 꽉 찼다 — 탭 저장소에라도 두고 되살리지만, 남겼다고 말하지는 않는다. 기기 쪽의 지난 글은 걷는다
    assert _call("[K.set('a', '옛 글'), (localStorage.full = true, K.set('a', '새 글')), K.get('a').v, Object.keys(_ls)]") == [True, False, "새 글", []]


def test_storing_the_41st_name_drops_the_oldest():
    pre = f"for (var i = 0; i < 40; i++) _ls['wd.draft::n' + i] = JSON.stringify({{v: '글', at: Date.now() - (i + 1) * 1000}});"
    assert _call("(K.set('new', '글'), [Object.keys(_ls).length, 'wd.draft::n39' in _ls, 'wd.draft::new' in _ls])", pre) == [40, False, True]


# ── 브라우저 — 인박스 ──

_HEAD = r"""
import { chromium } from '__PW__';
const BASE = process.argv[2], out = {};
const DESK = { viewport: { width: 1280, height: 900 } }, PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
const SIZES = { desk: DESK, phone: PHONE };
const b = await chromium.launch();
const T = 'textarea[name=text]', GO = 'form[action$="/inbox/new"] button[type=submit]';
const errs = [];
async function tab(ctx, path = '/inbox') { const page = await ctx.newPage(); page.on('pageerror', (e) => errs.push(e.message)); await page.goto(BASE + path); return page; }
const open = async (o, path) => tab(await b.newContext(o), path);
const kept = (p, n = 'inbox') => p.evaluate((n) => { const e = window.wdKeep.get(n); return e && e.v; }, n);
const lines = (p) => p.locator('.kp-line').count();
const val = (p) => p.inputValue(T);
const blur = (p) => p.evaluate(() => document.activeElement && document.activeElement.blur());
/* 문서가 바뀔 때까지 — 누름이 부른 이동을 기다린다 */
const moves = async (p, act) => { await p.evaluate(() => { window.__old = 1; }); await act(); await p.waitForFunction(() => !window.__old && document.readyState === 'complete' && window.wdKeep); };
try {
"""
_TAIL = r"""
} catch (e) { out.error = String(e && e.stack || e); }
out.errs = errs;
console.log(JSON.stringify(out));
await b.close();
"""


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")


def _drive(tmp_path, js):
    f = tmp_path / "t.mjs"
    f.write_text((_HEAD + js + _TAIL).replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as con:
        p = subprocess.run([shutil.which("node"), str(f), con.base], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert "error" not in got, got["error"]
    assert got.pop("errs") == []
    return got


def _ideas():
    c = tracker.connect()
    try:
        return [r["title"] for r in c.execute("SELECT title FROM issue WHERE kind='idea' ORDER BY id")]
    finally:
        c.close()


@needs_browser
def test_inbox_text_survives_the_new_changes_bar(token, tmp_path):
    """「새 변경 있음」 띠는 바쁨을 보지 않고 다시 싣는다 — 그래도 쓰던 글이 그 자리에 서고 줄이 하나 선다. 줄의 글은 정한 그대로다."""
    got = _drive(tmp_path, r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const p = await open(o); await p.fill(T, '쓰던 메모'); const before = await lines(p);
        await moves(p, () => p.evaluate(() => { window.wdFresh.check('bar', true); }));
        const box = await p.locator('.kp-line button').boundingBox();
        out[k] = { before, val: await val(p), lines: await lines(p), text: await p.textContent('.kp-line'), h: box.height,
          over: await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth) };
        await p.evaluate(() => { window.wdKeep.restore(document); window.wdKeep.restore(document); });
        out[k].again = [await val(p), await lines(p)];
      }
    """)
    for k, least in (("desk", 32), ("phone", 44)):
        r = got[k]
        assert r["before"] == 0 and r["val"] == "쓰던 메모" and r["lines"] == 1 and r["again"] == ["쓰던 메모", 1], (k, r)
        assert re.fullmatch(r"이어 쓰는 중 · \d\d-\d\d \d\d:\d\d · 비우기", r["text"]), r["text"]
        assert r["h"] >= least and r["over"] <= 0, (k, r)


@needs_browser
def test_inbox_draft_goes_after_save(token, tmp_path):
    got = _drive(tmp_path, r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const p = await open(o); await p.fill(T, '담을 글 ' + k); const had = await kept(p);
        await moves(p, () => p.click(GO));
        out[k] = [had, await val(p), await kept(p), await lines(p), await p.evaluate(() => Object.keys(sessionStorage).filter((x) => x.startsWith('wd.draft')))];
        /* 받아진 뒤 「뒤로」로 옛 문서를 다시 열어도 보낸 글이 서지 않는다 */
        await p.goBack(); await p.waitForFunction(() => window.wdKeep); await p.waitForTimeout(300);
        out[k].push(await val(p), await kept(p));
      }
    """)
    for k in ("desk", "phone"):
        assert got[k] == [{"text": f"담을 글 {k}"}, "", None, 0, [], "", None], (k, got[k])
    assert _ideas() == ["담을 글 desk", "담을 글 phone"]


@needs_browser
def test_a_page_back_from_the_cache_drops_the_sent_text(token, tmp_path):
    """뒤로가기 캐시에 든 옛 문서에는 보낸 글이 칸에 그대로 있고, 얼어 있는 동안 storage 사건을 못 받는다. 되살아날 때(`pageshow`) 저장소를
    다시 본다. 시험 브라우저는 이 캐시를 쓰지 않아 문서가 남는 답(204)과 그 사건을 직접 내어 잰다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK); await p.route('**/inbox/new', (r) => r.fulfill({ status: 204 }));
      /* 되살아난 화면은 곧 스스로 다시 받는다(web/fresh.js) — 그 앞의 상태를 사건과 한 번에 읽는다 */
      const back = (gone) => p.evaluate(([t, gone]) => { if (gone) localStorage.removeItem('wd.draft::inbox');
        window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })); const e = window.wdKeep.get('inbox');
        return [document.querySelector(t).value, e && e.v, Object.keys(sessionStorage).filter((x) => x.startsWith('wd.draft'))]; }, [T, gone]);
      const send = async () => { await p.fill(T, '보낸 글'); await p.click(GO); await p.waitForTimeout(300); };
      await send(); out.refused = await back(false); await p.waitForTimeout(500); await p.goto(BASE + '/inbox'); await send(); out.accepted = await back(true);
    """)
    assert got == {"refused": ["보낸 글", {"text": "보낸 글"}, []], "accepted": ["", None, []]}


@needs_browser
def test_inbox_draft_stays_when_refused(token, monkeypatch, tmp_path):
    """400 으로 그 자리에서 그린 화면은 거절이고, 끊긴 것도 거절이다 — 돌아오면 글이 있다."""
    import inbox
    real = inbox.handle_new
    monkeypatch.setattr(inbox, "handle_new", lambda f: (400, ui.page("인박스", ui.empty("담지 못했다."), active="/inbox"), "")
                        if "거절" in f["text"][0] else real(f))
    got = _drive(tmp_path, r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const p = await open(o); await p.fill(T, '거절될 글'); await moves(p, () => p.click(GO));
        const at = await p.evaluate(() => location.pathname);
        await p.goto(BASE + '/inbox'); out[k] = [at, await val(p), await lines(p)];
        /* 망이 끊겼다 — 돌아와서 다른 곳으로 돌려보내는 링크를 눌러도 받아진 것으로 읽지 않는다 */
        await p.route('**/inbox/new', (r) => r.abort()); await p.click(GO).catch(() => {}); await p.waitForTimeout(500);
        await p.unroute('**/inbox/new'); await p.goto(BASE + '/inbox'); out[k].push(await val(p));
        await p.route('**/jump', (r) => r.fulfill({ status: 302, headers: { location: '/inbox' } }));
        await moves(p, () => p.evaluate(() => { const a = document.createElement('a'); a.href = '/jump'; document.body.appendChild(a); a.click(); }));
        out[k].push(await val(p));
        /* 고쳐 다시 보내면 받아진다 */
        await p.fill(T, '고친 글'); await moves(p, () => p.click(GO)); out[k].push(await val(p), await kept(p));
      }
    """)
    for k in ("desk", "phone"):
        assert got[k] == ["/inbox/new", "거절될 글", 1, "거절될 글", "거절될 글", "", None], (k, got[k])


@needs_browser
def test_login_page_is_not_a_receipt(token, monkeypatch, tmp_path):
    """로그인이 끊긴 채 보내면 팀 서버가 로그인 화면으로 돌려보낸다 — 문서를 바꾸는 폼도 fetch 로 보내는 폼(`data-stay`)도 글이 남는다.
    로그인한 뒤 다시 보내면 한 번 담기고 초안은 없다."""
    gate = helpers.login_gate(monkeypatch)
    got = _drive(tmp_path, r"""
      const off = (p, n) => p.request.get(BASE + '/__gate?off=' + n);
      for (const [k, o] of Object.entries(SIZES)) for (const stay of [false, true]) {
        const p = await open(o), t = `글 ${k} ${stay}`, r = out[k + (stay ? '-stay' : '')] = {};
        const arm = () => p.evaluate((s) => { if (s) document.querySelector('form[action$="/inbox/new"]').setAttribute('data-stay', ''); }, stay);
        await arm(); await p.fill(T, t); await off(p, 1); await p.click(GO); await p.waitForURL(/\/login/, { timeout: 8000 }); await p.waitForFunction(() => window.wdKeep); r.kept = await kept(p);
        await off(p, 0); await p.goto(BASE + '/inbox'); r.back = [await val(p), await lines(p)];
        await arm(); await moves(p, () => p.click(GO)); r.sent = [await val(p), await kept(p), await lines(p)];
      }
    """)
    for k in ("desk", "phone"):
        for stay in (False, True):
            t = f"글 {k} {stay}".replace("True", "true").replace("False", "false")
            assert got[k + ("-stay" if stay else "")] == {"kept": {"text": t}, "back": [t, 1], "sent": ["", None, 0]}, (k, stay, got)
    assert len(gate["posts"]) >= 4 and _ideas() == ["글 desk false", "글 desk true", "글 phone false", "글 phone true"]


@needs_browser
def test_cancelled_send_then_a_redirecting_link_is_not_a_receipt(token, tmp_path):
    """보내기가 문서를 바꾸지 않고 끝난 뒤(끊김·204) 같은 문서에서 돌려보내는 링크를 눌렀다 — 받아진 것이 아니다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK); await p.route('**/inbox/new', (r) => r.fulfill({ status: 204 }));
      await p.route('**/jump', (r) => r.fulfill({ status: 302, headers: { location: '/inbox' } }));
      await p.fill(T, '남을 글'); await p.click(GO); await p.waitForTimeout(400);
      await moves(p, () => p.evaluate(() => { const a = document.createElement('a'); a.href = '/jump'; document.body.appendChild(a); a.click(); }));
      out.r = [await val(p), await kept(p)];
    """)
    assert got["r"] == ["남을 글", {"text": "남을 글"}]


@needs_browser
def test_another_redirecting_post_is_not_a_receipt(token, tmp_path):
    """보내기가 문서를 바꾸지 않고 끝난 뒤(204) 같은 화면의 다른 POST 가 돌려보내졌다 — 앞의 글은 받아진 적이 없다. 다른 폼이 초안
    폼이어도 같고, `submit` 사건 없이 스크립트가 낸 폼(`form.submit()`)도 같다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK); await p.route('**/inbox/new', (r) => r.fulfill({ status: 204 }));
      await p.route('**/jump', (r) => r.fulfill({ status: 302, headers: { location: '/inbox' } }));
      const other = (how, name) => p.evaluate(([how, name]) => { const f = document.createElement('form'); f.method = 'post'; f.action = '/jump'; f.innerHTML = '<input name="t">';
        if (name) f.setAttribute('data-draft', name); document.body.appendChild(f); if (name) window.wdKeep.restore(f); f.elements.t.value = '둘째'; f[how](); }, [how, name]);
      const send = async () => { await p.fill(T, '남을 글'); await p.click(GO); await p.waitForTimeout(300); };
      await send(); await moves(p, () => other('requestSubmit')); out.plain = [await val(p), await kept(p)];
      await send(); await moves(p, () => other('requestSubmit', 'second')); out.draft = [await val(p), await kept(p), await kept(p, 'second')];
      await send(); await p.waitForTimeout(2500); await moves(p, () => other('submit')); out.script = [await val(p), await kept(p)];
    """)
    stay = ["남을 글", {"text": "남을 글"}]
    assert got == {"plain": stay, "draft": stay + [None], "script": stay}


@needs_browser
def test_a_slow_receipt_still_drops_the_draft(token, monkeypatch, tmp_path):
    """답이 3초 늦어도 받아진 글은 지워진다 — 새 문서의 `performance.timeOrigin` 은 답이 온 때가 아니라 누른 때다."""
    import inbox
    real = inbox.handle_new
    monkeypatch.setattr(inbox, "handle_new", lambda f: (time.sleep(3), real(f))[1])
    got = _drive(tmp_path, r"""
      const p = await open(DESK); await p.fill(T, '늦게 담길 글'); await moves(p, () => p.click(GO)); out.r = [await val(p), await kept(p)];
    """)
    assert got["r"] == ["", None] and _ideas() == ["늦게 담길 글"]


@needs_browser
def test_clear_button_drops(token, tmp_path):
    got = _drive(tmp_path, r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const p = await open(o); await p.fill(T, '버릴 글'); await p.reload(); await p.click('.kp-line button');
        out[k] = [await val(p), await kept(p), await lines(p)]; await p.reload(); out[k].push(await val(p), await lines(p));
        await p.fill(T, '되돌릴 글'); await p.evaluate((t) => document.querySelector(t).form.reset(), T); await p.waitForTimeout(50);
        out[k].push(await val(p), await kept(p));
      }
    """)
    for k in ("desk", "phone"):
        assert got[k] == ["", None, 0, "", 0, "", None], (k, got[k])


@needs_browser
def test_other_window_follows_when_untouched(token, tmp_path):
    """두 창 — 손대지 않은 창은 따라 비워지고, 보내는 사이 손댄 창의 글은 화면에도 저장소에도 남는다."""
    got = _drive(tmp_path, r"""
      const ctx = await b.newContext(DESK), a = await tab(ctx), c = await tab(ctx);
      await a.fill(T, '한쪽 글'); await c.waitForFunction((t) => document.querySelector(t).value === '한쪽 글', T); out.follow = await lines(c);
      await moves(a, () => a.click(GO));
      await c.waitForFunction((t) => document.querySelector(t).value === '', T); out.empty = [await val(c), await lines(c), await kept(c)];
      /* 보내는 사이 다른 창이 이어 썼다 */
      let go; const gate = new Promise((r) => { go = r; });
      await a.route('**/inbox/new', async (r) => { await gate; r.continue(); });
      await a.fill(T, '보낼 글'); await c.waitForFunction((t) => document.querySelector(t).value === '보낼 글', T);
      await a.evaluate(() => { window.__old = 1; }); await a.click(GO, { noWaitAfter: true }); await a.waitForTimeout(200);
      await c.fill(T, '그새 쓴 글'); go(); await a.waitForFunction(() => !window.__old && window.wdKeep && document.readyState === 'complete');
      out.mine = [await val(c), await kept(c), await val(a)];
    """)
    assert got["follow"] == 1 and got["empty"] == ["", 0, None]
    assert got["mine"] == ["그새 쓴 글", {"text": "그새 쓴 글"}, "그새 쓴 글"]
    assert _ideas() == ["한쪽 글", "보낼 글"]


@needs_browser
def test_kept_text_does_not_block_refresh_or_closing(token, tmp_path):
    """남긴 칸은 떠나도 되는 칸이다. 초점이 있는 동안은 새로 받기만 미룬다. 기기에 적지 못한 글은 지금처럼 셸이 묻는다."""
    pane = json.dumps(str(ui.PANE_JS))
    got = _drive(tmp_path, r"""
      const p = await open(DESK), shell = () => p.evaluate((s) => { (0, eval)(s); }, """ + pane + r"""); await shell();
      const state = () => p.evaluate((t) => { const s = window.wdFresh.pure, el = document.querySelector(t);
        return [window.wdPane.typing(window), window.wdPopout ? window.wdPopout.typing() : false, window.wdKeep.held(el), s.dirty(el)]; }, T);
      await p.fill(T, '쓰던 글'); await p.focus(T); await p.evaluate(() => window.wdFresh.check('push')); await p.waitForTimeout(200);
      out.focus = [await p.locator('.fr-bar').count(), await val(p)];
      await blur(p); out.kept = await state();
      await moves(p, () => p.evaluate(() => { window.wdFresh.check('push', false, true); })); out.after = await val(p); await shell();
      await p.evaluate(() => { Storage.prototype.setItem = () => { throw new Error('full'); }; }); await p.fill(T, '못 적은 글'); await blur(p); out.lost = await state();
      await p.evaluate(() => window.wdFresh.check('push', false, true)); await p.waitForTimeout(300); out.asks = [await val(p), await p.locator('.fr-bar').count()];
    """)
    assert got["focus"] == [1, "쓰던 글"]
    assert got["kept"] == [False, False, True, True] and got["after"] == "쓰던 글"
    assert got["lost"][0] is True and got["lost"][2:] == [False, True] and got["asks"] == ["못 적은 글", 1]


_FORM = r"""
      /* 고치기 폼 꼴 — 처음부터 글이 들었고 칸 종류가 여럿이다. 서버가 그린 처음 값을 바꿔 다시 세운다 */
      const form = (p, body = '서버 글', id = 'x') => p.evaluate(([body, id]) => { document.querySelectorAll('#' + id).forEach((x) => x.remove());
        const d = document.createElement('div'); d.id = id; d.innerHTML = '<form method="post" action="/none" data-draft="edit:1"><textarea name="body"></textarea><input name="tag" value="">'
          + '<input type="password" name="pw"><select name="size"><option>S</option><option>M</option></select><input type="checkbox" name="on" value="1" checked>'
          + '<input type="radio" name="r" value="a" checked><input type="radio" name="r" value="b"></form>';
        d.querySelector('textarea').defaultValue = body; document.querySelector('main, body').appendChild(d); window.wdKeep.restore(d); }, [body, id]);
      const all = (p, id = 'x') => p.evaluate((id) => { const f = document.querySelector('#' + id + ' form').elements; return [f.body.value, f.tag.value, f.pw.value, f.size.value, f.on.checked, f.r.value]; }, id);
      const note = (p) => p.evaluate(() => (document.querySelector('#x .kp-line') || {}).textContent || '');
"""


@needs_browser
def test_draft_wins_over_a_changed_server_value_and_says_so(token, tmp_path):
    """초안이 남은 사이 서버 값이 바뀌었다 — 초안이 서고 줄이 말한다. 이어 써도 그 말은 남는다. 처음 값이 초안과 같아졌으면 초안이 걷힌다."""
    got = _drive(tmp_path, _FORM + r"""
      const p = await open(DESK); await form(p); await p.fill('#x [name=body]', '고친 글'); await p.fill('#x [name=pw]', '비밀'); await p.selectOption('#x select', 'M');
      await p.uncheck('#x [name=on]'); await p.check('#x [name=r][value=b]');
      await form(p); out.back = [await all(p), await note(p)]; out.raw = await p.evaluate(() => JSON.stringify({ ...localStorage }));
      await form(p, '그새 바뀐 글'); out.changed = [await all(p), await note(p)];
      await p.fill('#x [name=tag]', '하나 더'); await form(p, '그새 바뀐 글'); out.still = [await all(p), await note(p)];
      await p.click('#x .kp-x'); out.cleared = await all(p);
      await p.fill('#x [name=body]', '받아진 글'); await form(p, '받아진 글'); out.took = [await kept(p, 'edit:1'), await note(p)];
    """)
    assert got["back"][0] == ["고친 글", "", "", "M", False, "b"] and "바뀌었다" not in got["back"][1] and "비밀" not in got["raw"]
    assert got["changed"][0] == ["고친 글", "", "", "M", False, "b"]
    assert re.fullmatch(r"이어 쓰는 중 · \d\d-\d\d \d\d:\d\d · 쓰는 사이 바뀌었다 · 비우기", got["changed"][1]), got["changed"][1]
    assert got["still"][0][:2] == ["고친 글", "하나 더"] and "쓰는 사이 바뀌었다" in got["still"][1]
    assert got["cleared"] == ["그새 바뀐 글", "", "", "S", True, "a"] and got["took"] == [None, ""]


@needs_browser
def test_same_document_copies_late_forms_and_done(token, tmp_path):
    """한 문서의 같은 이름 폼은 서로 따른다. 늦게 끼워져 아무도 `restore` 를 안 부른 폼은 초점이 들어올 때 되살린다. `done` 뒤 늦은
    change 는 보낸 글을 되살리지 않고, 보내는 사이 고친 글은 `done` 이 지우지 않는다."""
    got = _drive(tmp_path, _FORM + r"""
      const p = await open(DESK); await form(p); await form(p, '서버 글', 'y'); await p.fill('#x [name=tag]', '한쪽'); out.copy = (await all(p, 'y'))[1];
      await p.evaluate(() => { const o = document.querySelector('#y'); o.querySelectorAll('.kp-line').forEach((x) => x.remove()); o.innerHTML = o.innerHTML; });
      out.bare = (await all(p, 'y'))[1]; await p.focus('#y [name=body]'); out.focused = (await all(p, 'y'))[1];
      out.done = await p.evaluate(() => { const f = document.querySelector('#x form'); window.wdKeep.done(f); f.elements.tag.dispatchEvent(new Event('change', { bubbles: true }));
        return [window.wdKeep.get('edit:1'), !!f.querySelector('.kp-line')]; }); out.other = (await all(p, 'y'))[1];
      out.late = await p.evaluate(() => { const f = document.querySelector('#x form'), t = f.elements.tag, put = (v) => { t.value = v; t.dispatchEvent(new Event('input', { bubbles: true })); };
        f.addEventListener('submit', (e) => e.preventDefault()); put('보낸 것'); f.requestSubmit(); put('그새 고친 것'); window.wdKeep.done(f); return window.wdKeep.get('edit:1').v; });
      /* 다른 창이 바꾸면 듣는 쪽이 부름을 받는다 — 제 창이 바꾼 것은 아니다 */
      const q = await tab(p.context()); await p.evaluate(() => { window.__h = []; window.__off = window.wdKeep.on('card', (e) => window.__h.push(e && e.v)); window.wdKeep.set('card', '내 것'); });
      await q.evaluate(() => { window.wdKeep.set('card', '남의 것'); window.wdKeep.del('card'); }); await p.waitForFunction(() => window.__h.length >= 2); out.heard = await p.evaluate(() => window.__h.slice(-1));
    """)
    assert got["copy"] == "한쪽" and got["bare"] == "" and got["focused"] == "한쪽"
    assert got["done"] == [None, False] and got["other"] == ""
    assert got["late"] == {"tag": "그새 고친 것"} and got["heard"] == [None]


@needs_browser
def test_a_redrawn_form_lets_go_once_the_text_is_taken(token, tmp_path):
    """거절하며 다시 그린 폼(`data-draft-redrawn`)은 처음 값이 친 글이다 — 받아졌거나 다른 창이 지웠으면, 그 폼에서 고쳤다 되돌리고 다시
    묶어도 그 글이 초안으로 되살아나지 않는다. 그 전에는 되돌려도 남는다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK), q = await tab(p.context()), seed = () => p.evaluate(() => { window.wdKeep.set('red:1', { t: '거절된 글' });
        document.querySelectorAll('#red').forEach((x) => x.remove()); const d = document.createElement('div'); d.id = 'red';
        d.innerHTML = '<form method="post" action="/none" data-draft="red:1" data-draft-redrawn><textarea name="t">거절된 글</textarea></form>'; document.body.appendChild(d); window.wdKeep.restore(d); });
      const undo = async () => { await p.fill('#red textarea', '거절된 글!'); await p.fill('#red textarea', '거절된 글'); await p.evaluate(() => window.wdKeep.restore(document.querySelector('#red'))); return kept(p, 'red:1'); };
      await seed(); out.before = await undo();
      await p.evaluate(() => window.wdKeep.done(document.querySelector('#red form'))); out.done = await undo();
      await seed(); await q.evaluate(() => window.wdKeep.del('red:1')); await p.waitForFunction(() => !window.wdKeep.get('red:1')); await p.waitForTimeout(200); out.other = await undo();
      await p.fill('#red textarea', '새로 쓴 글'); out.fresh = await kept(p, 'red:1');
    """)
    assert got == {"before": {"t": "거절된 글"}, "done": None, "other": None, "fresh": {"t": "새로 쓴 글"}}


@needs_browser
def test_a_drafted_field_stays_when_the_server_default_catches_up(token, tmp_path):
    """내일로 고른 날짜는 날이 바뀌어 처음 값과 같아져도 초안에 남는다 — 이어 써도, 날짜만 골랐어도. 스스로 처음 값으로 되돌린 칸은 빠진다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK), at = () => kept(p, 'ev'), type = (n, v) => p.fill('#d [name=' + n + ']', v);
      const day = (v) => p.evaluate((v) => { document.querySelectorAll('#d').forEach((x) => x.remove()); const d = document.createElement('div'); d.id = 'd';
        d.innerHTML = '<form method="post" action="/none" data-draft="ev"><input type="date" name="date" value="' + v + '"><input name="title"></form>';
        document.body.appendChild(d); window.wdKeep.restore(d); return d.querySelector('[name=date]').value; }, v);
      await day('2026-12-24'); await type('date', '2026-12-25'); await day('2026-12-25'); out.only = await at();
      await type('title', '회의'); out.typed = await at(); out.next = await day('2026-12-26');
      await type('date', '2026-12-26'); out.undone = await at();
    """)
    assert got == {"only": {"date": "2026-12-25"}, "typed": {"date": "2026-12-25", "title": "회의"}, "next": "2026-12-25", "undone": {"title": "회의"}}


@needs_browser
def test_picks_come_back_only_to_their_own_boxes(token, tmp_path):
    """고른 것은 그 보기가 있을 때만 되살린다. 칸이 하나이던 때의 켬·끔은 여러 칸 가운데 누구 것인지 몰라 아무 칸도 바꾸지 않는다. 고른 것
    가운데 하나가 목록에서 빠졌어도 되살린 것이 있으면 줄이 선다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK), see = (saved, boxes) => p.evaluate(([saved, boxes]) => { document.querySelectorAll('#c').forEach((x) => x.remove()); window.wdKeep.set('picks', { m: saved });
        const d = document.createElement('div'); d.id = 'c'; d.innerHTML = '<form method="post" action="/none" data-draft="picks">' + boxes.map((b) => `<input type="checkbox" name="m" value="${b}"${b[0] === '+' ? ' checked' : ''}>`).join('') + '</form>';
        document.body.appendChild(d); window.wdKeep.restore(d); const e = window.wdKeep.get('picks');
        return [[...d.querySelectorAll('input:checked')].map((x) => x.value), !!d.querySelector('.kp-line'), e && e.v.m]; }, [saved, boxes]);
      out.on = await see(true, ['a', 'b']); out.off = await see(false, ['+a', 'b']); out.one = await see(true, ['a']);
      out.all = await see(['a', 'b'], ['a', 'b', 'c']); out.part = await see(['a', 'b'], ['b', 'c']); out.none = await see(['a'], ['b', 'c']);
    """)
    assert got["on"] == [[], False, True] and got["off"] == [["+a"], False, False] and got["one"] == [["a"], True, True]
    assert got["all"] == [["a", "b"], True, ["a", "b"]] and got["part"] == [["b"], True, ["a", "b"]] and got["none"] == [[], False, ["a"]]


@needs_browser
def test_done_without_a_draft_leaves_what_another_window_wrote(token, tmp_path):
    """초안 없이 낸 폼의 답이 왔다 — 그새 다른 창이 쓴 같은 이름의 글은 그 답과 무관하다."""
    got = _drive(tmp_path, _FORM + r"""
      const p = await open(DESK), q = await tab(p.context()); await form(p);
      await p.evaluate(() => { const f = document.querySelector('#x form'); f.addEventListener('submit', (e) => e.preventDefault()); f.requestSubmit(); });
      await q.evaluate(() => window.wdKeep.set('edit:1', { tag: '다른 창 글' })); await p.waitForFunction(() => window.wdKeep.get('edit:1'));
      await p.evaluate(() => window.wdKeep.done(document.querySelector('#x form'))); out.r = await kept(p, 'edit:1');
    """)
    assert got["r"] == {"tag": "다른 창 글"}


@needs_browser
def test_a_revealed_password_is_never_stored(token, tmp_path):
    """「비밀번호 보기」로 `type` 이 `text` 가 돼도 남기지 않는다. 늦게 끼워진 폼은 초점이 들어온 때부터 알아본다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK); await p.evaluate(() => { for (const id of ['a', 'b']) { const d = document.createElement('div'); d.id = id;
        d.innerHTML = '<form method="post" action="/none" data-draft="pw-' + id + '"><input name="who"><input type="password" name="pw"><input type="text" name="fresh" autocomplete="new-password">'
          + '<button type="button">보기</button></form>'; document.body.appendChild(d); if (id === 'a') window.wdKeep.restore(d);
        d.querySelector('button').addEventListener('click', () => { d.querySelector('[name=pw]').type = 'text'; }); } });
      for (const id of ['a', 'b']) { await p.click('#' + id + ' button'); await p.fill('#' + id + ' [name=pw]', '비밀1'); await p.fill('#' + id + ' [name=fresh]', '비밀2');
        await p.fill('#' + id + ' [name=who]', '이름'); out[id] = await kept(p, 'pw-' + id); }
      /* 묶인 뒤에 끼워진 칸 */
      await p.evaluate(() => { const f = document.querySelector('#a form'), i = document.createElement('input'); i.type = 'password'; i.name = 'late'; f.appendChild(i);
        f.querySelector('button').addEventListener('click', () => { i.type = 'text'; }); });
      await p.click('#a button'); await p.fill('#a [name=late]', '비밀3'); out.late = await kept(p, 'pw-a'); out.raw = await p.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }));
    """)
    assert got["a"] == got["b"] == got["late"] == {"who": "이름"} and "비밀" not in got["raw"]


@needs_browser
def test_regrown_root_gets_the_text_back(token, tmp_path):
    """문서를 다시 싣지 않고 뿌리만 가는 화면(`F.regrow`)도 새 뿌리에 되살린다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK); await p.evaluate((t) => { document.querySelector(t).closest('.card').id = 'root1'; }, T);
      await p.route('**/inbox', async (r) => { const a = await r.fetch(); r.fulfill({ response: a, body: (await a.text()).replace('<div class="card"><form action="/inbox/new"', '<div class="card" id="root1"><form action="/inbox/new"') }); });
      await p.fill(T, '쓰던 글'); await blur(p); out.ok = await p.evaluate(() => { document.querySelector('#root1').__old = 1; return window.wdFresh.regrow('#root1', false); });
      out.r = [await p.evaluate(() => !!document.querySelector('#root1').__old), await val(p), await lines(p)];
    """)
    assert got == {"ok": True, "r": [False, "쓰던 글", 1]}


@needs_browser
def test_too_long_text_is_not_held(token, tmp_path):
    got = _drive(tmp_path, r"""
      const p = await open(DESK); await p.fill(T, '가'.repeat(200001));
      out.r = await p.evaluate((t) => [window.wdKeep.held(document.querySelector(t)), window.wdKeep.get('inbox')], T);
    """)
    assert got["r"] == [False, None]


@needs_browser
def test_own_marks_a_screen_that_keeps_its_own_fields(token, tmp_path):
    got = _drive(tmp_path, r"""
      const p = await open(DESK); out.r = await p.evaluate(() => { const d = document.createElement('div'); d.innerHTML = '<input name=a>'; document.body.appendChild(d);
        const i = d.firstChild, K = window.wdKeep, r = [K.held(i)]; K.own(d, true); r.push(K.held(i)); K.own(d, false); r.push(K.held(i)); return r; });
    """)
    assert got["r"] == [False, True, False]


@needs_browser
def test_add_form_and_stay_form_keep_their_own_names(token, tmp_path):
    """덧붙이기는 조각마다 다른 이름이다. `data-stay` 폼은 문서를 바꾸지 않고 보내니 `web/fresh.js` 의 판정을 쓴다."""
    c = tracker.connect()
    ids = [tracker.create(c, t, kind="idea") for t in ("가 조각", "나 조각")]
    c.close()
    got = _drive(tmp_path, r"""
      const [x, y] = """ + json.dumps(ids) + r""", p = await open(DESK, '/inbox/' + x); const ADD = 'form[action$="/add"] ';
      await p.fill(ADD + T, '덧붙일 글'); await p.goto(BASE + '/inbox/' + y); out.other = await p.inputValue(ADD + T);
      await p.goto(BASE + '/inbox/' + x); out.back = await p.inputValue(ADD + T);
      const stay = () => p.evaluate(() => document.querySelector('form[action$="/add"]').setAttribute('data-stay', ''));
      await p.route('**/add', (r) => r.fulfill({ status: 400, contentType: 'text/html', body: '<p class="alert">안 된다</p>' }));
      await stay(); await p.click(ADD + 'button[type=submit]'); await p.waitForTimeout(400); out.refused = await kept(p, 'inbox-add:' + x);
      await p.unroute('**/add'); await p.reload(); await stay();
      await p.click(ADD + 'button[type=submit]'); await p.waitForFunction(() => document.body.textContent.includes('덧붙일 글') && document.querySelector('form[action$="/add"] textarea').value === '');
      out.sent = [await kept(p, 'inbox-add:' + x), await p.inputValue(ADD + T)];
    """)
    assert got["other"] == "" and got["back"] == "덧붙일 글"
    assert got["refused"] == {"text": "덧붙일 글"} and got["sent"] == [None, ""]


_SHELL = r"""
  const o = MODE === 'stage' ? PHONE : DESK, ctx = await b.newContext(o);
  if (MODE === 'stage') await ctx.addCookies([{ name: 'wd_stage', value: '1', url: BASE }]);
  const p = await ctx.newPage(); await p.goto(BASE + '/inbox');
  const pane = async (want) => { for (let i = 0; i < 100; i++) { for (const f of p.frames()) if (f !== p.mainFrame()) {
      const v = await f.evaluate((t) => { const e = document.querySelector(t); return e && window.wdKeep && document.readyState === 'complete' ? [e.value] : null; }, T).catch(() => null);
      if (v && (want === undefined || v[0] === want)) return f; } await p.waitForTimeout(100); }
    throw new Error('칸이 안 섰다: ' + want); };
  let f = await pane(); await f.fill(T, '껍데기 안 글');
  await f.evaluate(() => { location.reload(); }); await p.waitForTimeout(300); f = await pane('껍데기 안 글'); out.back = await f.locator('.kp-line').count();
  await f.locator(GO).click(); f = await pane(''); out.sent = await f.evaluate(() => window.wdKeep.get('inbox'));
  await p.route('**/inbox/new*', (r) => r.fulfill({ status: 400, contentType: 'text/html', body: '<p>안 된다</p>' }));
  await f.fill(T, '거절될 글'); await f.locator(GO).click(); await p.waitForTimeout(600);
  out.refused = await p.evaluate(() => JSON.parse(localStorage.getItem('wd.draft::inbox')).v);
"""


@needs_browser
@pytest.mark.parametrize("mode", ["tabs", "single", "stage"])
def test_receipt_works_inside_the_shell_frames(token, monkeypatch, tmp_path, mode):
    """화면은 셸의 iframe 안에 선다 — 데스크톱 셸 둘과 폰 단계 껍데기에서도 받아짐과 거절이 갈린다."""
    if mode != "stage":
        ui.set_desk_window(mode)
        desk.PLAIN = False             # conftest 가 시험이 끝나면 되돌린다
    got = _drive(tmp_path, f"const MODE = {json.dumps(mode)};" + _SHELL)
    assert got == {"back": 1, "sent": None, "refused": {"text": "거절될 글"}}
    assert _ideas() == ["껍데기 안 글"]


@needs_browser
@pytest.mark.parametrize("mode", ["tabs", "single"])
def test_the_desktop_shell_document_keeps_what_it_draws_itself(token, tmp_path, mode):
    """「맡길 일」 판은 셸 문서에 뜬다. 거기에는 `web/fresh.js` 가 없어, 판정을 빌리면 아무것도 안 남고 되살린 글도 곧바로 지워졌다."""
    ui.set_desk_window(mode)
    desk.PLAIN = False                 # conftest 가 시험이 끝나면 되돌린다
    got = _drive(tmp_path, r"""
      const ctx = await b.newContext(DESK), F = 'form[data-draft="sec-temp"] textarea';
      await ctx.route('**/secretary/state', (r) => r.fulfill({ contentType: 'application/json', body: JSON.stringify({ at: 1800000000, name: '조수',
        sec: { id: 7, word: '작업 중', since: 1799999700, tail: '빌드', url: '/secretary/7' }, temps: [], see: 0, full: false, busy: true }) }));
      const p = await tab(ctx, '/issues');
      const pick = async () => { for (let i = 0; i < 40 && !(await p.locator(F).count()); i++) { await p.evaluate(() => window.wdSec.pick('click')); await p.waitForTimeout(250); } };
      out.fresh = await p.evaluate(() => [document.body.className.split(' ')[0], !!(window.wdFresh && window.wdFresh.pure)]);
      await pick(); await p.fill(F, '셸에서 맡길 일'); out.kept = await kept(p, 'sec-temp');
      await p.reload(); await p.waitForFunction(() => window.wdKeep && window.wdSec); await pick();
      out.back = [await p.inputValue(F), await lines(p), await kept(p, 'sec-temp')];
    """)
    assert got["fresh"] == ["desk", False]
    assert got["kept"] == {"text": "셸에서 맡길 일"} and got["back"] == ["셸에서 맡길 일", 1, {"text": "셸에서 맡길 일"}]
