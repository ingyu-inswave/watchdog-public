"""결정의 초안은 이슈마다 하나다(이슈 #20683) — 공용 저장 `esqDecSend.draft`(`web/decsend.js`)와 그것을 읽고 쓰는 화면들.

앞은 저장을 node 의 가짜 브라우저(`test_mark_store_js` 의 `origin()` — 탭 사이 storage 사건과 IndexedDB 가 있다)로 잰다. 뒤는 진짜 콘솔을
브라우저로 열어 대화 카드(`web/deccard.js`)를 폰과 데스크톱 폭으로 잰다. Playwright·node 가 없으면 건너뛴다."""
import json
import os
import re
import shutil
import subprocess
import threading
import time

import pytest

import batch
import commits
import console
import decisions
import helpers
import sessionchat_data as sd
import talkview
import test_keep_js
import tracker
import ui
from helpers import LiveConsole
from test_decpanel_js import PW, needs_browser
from test_mark_store_js import _FAKE as _ORIGIN
from test_sessionchat_js import _node

_DOC = _ORIGIN + r"""
var KEEP = (function(){ __KEEP__; return window.wdKeep; })();
var DAY = 86400000;
/* 탭 하나 — `T.d` 가 저장이고 `T.ss` 가 그 탭의 탭 저장소다 */
function tab(o, opt){
  opt = opt || {}; var x = o.open(opt), T = {ss: opt.ss || {}, win: x.win, fire: x.fire, d: x.win.esqDecSend.draft};
  x.win.sessionStorage = {getItem: function(k){ return k in T.ss ? T.ss[k] : null; }, removeItem: function(k){ delete T.ss[k]; },
    setItem: function(k, v){ if (T.full) throw new Error('QuotaExceededError'); T.ss[k] = String(v); }};
  var ls = x.win.localStorage;
  Object.defineProperty(ls, 'length', {get: function(){ return Object.keys(o.ls).length; }}); ls.key = function(i){ return Object.keys(o.ls)[i]; };
  x.win.wdKeep = KEEP;
  return T;
}
function dev(o, iid){ var v = o.ls['talk:dc:' + (iid || 7)]; return v ? JSON.parse(v) : null; }
function pic(n){ return new File(['abc'], n); }
function names(l){ return (l || []).map(function(f){ return f.name; }); }
async function settle(o){ for (var i = 0; i < 12; i++) { await o.tick(0); await new Promise(setImmediate); } }
var A = {sel: {b0: '1'}, touched: true, fill: {}, mode: '', text: '글'};
"""


def _run(scenario):
    keep = test_keep_js._FAKE + str(ui.KEEP_JS)
    return _node(f"var SRC = {json.dumps(ui.DECSEND_JS)};\n" + _DOC.replace("__KEEP__", keep) + "(async function(){\n" + scenario
                 + "\n})().then(function(r){ console.log(JSON.stringify(r)); process.exit(0); }, function(e){"
                   " console.error(e && e.stack || e); process.exit(3); });")


# ── 저장 ──

def test_save_changes_only_that_decision_and_keeps_its_time():
    """그 결정만 고쳐 쓴다. 같은 것을 다시 적으면 때가 당겨지지 않고, 폼 칸 이름의 `d<결정>_` 은 떼어 담는다."""
    r = _run("""var o = origin(), t = tab(o), out = {};
      out.ok = [t.d.save('7', 40, A), t.d.save('7', 41, {sel: {d41_opt: 2}, touched: true, fill: {d41_opt: 1}, mode: 'free', text: ''})];
      var at = dev(o)['40'].at; o.now += 5000;
      out.same = [t.d.save('7', 40, {sel: {d40_b0: '1'}, touched: true, fill: {}, mode: '', text: '글'}), dev(o)['40'].at === at];
      t.d.save('7', 40, Object.assign({}, A, {text: '글2'}));
      out.now = dev(o); out.later = out.now['40'].at - at; delete out.now['40'].at; delete out.now['41'].at;
      t.d.save('7', 40, null); t.d.save('7', 41, {sel: null, touched: true, fill: {}, mode: '', text: ''});
      out.gone = o.ls;
      return out;""")
    assert r["ok"] == [True, True] and r["same"] == [True, True] and r["later"] == 5000 and r["gone"] == {}
    assert r["now"] == {"40": {"sel": {"b0": "1"}, "touched": True, "fill": {}, "mode": "", "text": "글2"},
                        "41": {"sel": {"opt": "2"}, "touched": True, "fill": {"opt": 1}, "mode": "free", "text": ""}}


def test_old_tab_draft_moves_once_and_never_over_a_device_draft():
    """이 이슈 앞의 탭 초안(때가 없다)은 처음 읽을 때 기기로 옮기고 탭에서 지운다. 기기에 그 결정이 있으면 기기 것이 이긴다."""
    r = _run("""var o = origin(), old = {'40': {sel: {d40_b0: '0'}, touched: true, fill: {}, mode: '', text: '탭 40'}, '41': {sel: null, touched: false, fill: {}, mode: '', text: '탭 41'}};
      tab(o).d.save('7', 40, A);
      var t = tab(o, {ss: {'talk:dc:7': JSON.stringify(old), 'talk:dc:7:told': '9'}}), got = t.d.load('7');
      var out = [got['40'].text, got['41'].text, got['41'].at > 0, dev(o)['41'].text, Object.keys(t.ss)];
      t.d.save('7', 41, null);
      return out.concat([Object.keys(t.d.load('7'))]);""")
    assert r == ["글", "탭 41", True, "탭 41", ["talk:dc:7:told"], ["40"]]


def test_other_console_on_the_same_host_has_its_own_draft():
    r = _run("""var o = origin(), a = tab(o), b = tab(o, {base: '/i/3'}), heard = [];
      b.d.on('7', function(all){ heard.push(all); });
      a.d.save('7', 40, A); b.d.save('7', 40, Object.assign({}, A, {text: '저쪽'}));
      return [Object.keys(o.ls).sort(), a.d.load('7')['40'].text, heard.length];""")
    assert r == [["talk:dc:/i/3:7", "talk:dc:7"], "글", 0]


def test_full_device_falls_back_to_tab_then_memory_and_says_so():
    """못 적으면 탭(null), 탭도 안 되면 이 문서의 메모리(false)다. 어느 쪽이든 `load` 는 새것을 내고, 자리가 나면 기기로 옮긴다."""
    r = _run("""var o = origin(), t = tab(o), out = [];
      t.d.save('7', 40, A); o.full = true; o.now += 10;
      out.push(t.d.save('7', 40, Object.assign({}, A, {text: '새것'})), JSON.parse(t.ss['talk:dc:7'])['40'].text, t.d.load('7')['40'].text);
      t.full = true; o.now += 10;
      out.push(t.d.save('7', 40, Object.assign({}, A, {text: '더 새것'})), t.d.load('7')['40'].text);
      o.full = t.full = false; o.now += 10;
      out.push(t.d.load('7')['40'].text, dev(o)['40'].text, Object.keys(t.ss));
      return out;""")
    assert r == [None, "새것", "새것", False, "더 새것", "더 새것", "더 새것", []]


def test_other_tab_hears_at_once_and_this_document_once_after_all_writes():
    """다른 탭은 적을 때마다 듣는다. 이 문서는 이어 적기가 끝난 뒤 한 번 듣는다 — 중간에 들으면 아직 안 적은 결정을 옛것으로 되돌린다."""
    r = _run("""var o = origin(), a = tab(o), b = tab(o), mine = [], far = [], off;
      off = a.d.on('7', function(all){ mine.push(Object.keys(all)); }); b.d.on('7', function(all){ far.push(Object.keys(all)); });
      a.d.save('7', 40, A); a.d.save('7', 41, A); var now = [mine.length, far.length];
      await settle(o); off(); a.d.save('7', 40, null); await settle(o);
      b.fire('pageshow', {persisted: false}); b.fire('pageshow', {persisted: true});
      return [now, mine, far];""")
    assert r == [[0, 2], [["40", "41"]], [["40"], ["40", "41"], ["41"], ["41"]]]


def test_files_carry_a_mark_that_other_tabs_hear():
    """파일을 다 적은 뒤에 표가 바뀐다. 이어 건 두 번은 뒤 것만 표를 적고, 글만 고치는 저장은 표를 지키고, 초안을 지우면 파일도 지운다."""
    r = _run("""var o = origin(), a = tab(o), b = tab(o), out = {}, seen = [];
      b.d.on('7', function(all){ seen.push((all['40'] || {}).pic || ''); });
      var one = a.d.putFiles('7', 40, [pic('a.png')]), two = a.d.putFiles('7', 40, function(l){ return l.concat([pic('b.png')]); });
      one = await one; two = await two; await settle(o);
      out.marks = [one !== two, seen.length === 1 && seen[0] === two, dev(o)['40'].pic === two];
      out.files = names((await b.d.files('7'))['40']);
      a.d.save('7', 40, A); out.kept = dev(o)['40'].pic === two;
      a.d.save('7', 40, {sel: null, touched: false, fill: {}, mode: '', text: ''}); out.only = Object.keys(dev(o));
      a.d.save('7', 40, null); await settle(o); out.gone = [dev(o), Object.keys(o.pics)];
      await a.d.putFiles('7', 40, [pic('c.png')]); out.empty = [await a.d.putFiles('7', 40, []), dev(o), Object.keys(o.pics)];
      return out;""")
    assert r == {"marks": [True, True, True], "files": ["a.png", "b.png"], "kept": True, "only": ["40"], "gone": [None, []], "empty": ["", None, []]}


def test_files_that_cannot_be_read_or_written_are_refused():
    r = _run("""var o = origin(), t = tab(o), out = [];
      o.idb = 'quota'; await t.d.putFiles('7', 40, [pic('a.png')]).catch(function(){ out.push('쓰기'); });
      o.idb = 'error'; await t.d.files('7').catch(function(){ out.push('읽기'); });
      return out.concat([dev(o)]);""")
    assert r == ["쓰기", "읽기", None]


def test_sweep_drops_what_is_not_open_but_waits_for_a_reopened_one():
    """`again` 이 붙은 초안은 답한 결정이어도 남고, 열린 것으로 오면 표만 떨어진다. 그 뒤에는 보통 초안이라 답하면 지워진다."""
    r = _run("""var o = origin(), t = tab(o), out = {}, at = function(){ return o.now + 1; };
      o.pics['talk:dc:7'] = {'39': [pic('old.png')], '41': [pic('b.png')], '42': [pic('c.png')]};
      t.d.save('7', 40, A); t.d.save('7', 41, A); t.d.save('7', 42, Object.assign({}, A, {again: true}));
      out.part = [t.d.sweep('7', [], [40], at()), Object.keys(t.d.load('7'))];
      out.first = [t.d.sweep('7', [], null, at()), Object.keys(t.d.load('7')), t.d.load('7')['42'].again]; await settle(o);
      out.pics = Object.keys(o.pics['talk:dc:7']);
      out.open = [t.d.sweep('7', ['42'], null, at()), 'again' in t.d.load('7')['42']];
      out.after = [t.d.sweep('7', [], null, at()), Object.keys(o.ls)]; await settle(o); out.left = Object.keys(o.pics);
      t.d.save('7', 43, Object.assign({}, A, {again: true})); t.d.save('7', 43, A); out.typed = 'again' in t.d.load('7')['43'];
      return out;""")
    assert r == {"part": [["40"], ["41", "42"]], "first": [["41"], ["42"], True], "pics": ["42"], "open": [[], False], "after": [["42"], []],
                 "left": [], "typed": False}


def test_sweep_never_touches_what_is_newer_than_the_list():
    """목록을 달라고 한 때보다 새 초안과 파일은 그 목록이 모르는 결정의 것일 수 있다 — 두고, 때를 모르면 아무것도 하지 않는다."""
    r = _run("""var o = origin(), t = tab(o), out = {}, asked, names7 = function(){ return Object.keys(o.pics['talk:dc:7'] || {}); };
      t.d.save('7', 40, A); t.d.save('7', 41, Object.assign({}, A, {again: true})); await t.d.putFiles('7', 40, [pic('a.png')]);
      o.pics['talk:dc:7']['38'] = [pic('orphan.png')];
      out.blind = [t.d.sweep('7', []), t.d.sweep('7', ['41'], null, 0), Object.keys(t.d.load('7')), t.d.load('7')['41'].again]; await settle(o); out.blindPics = names7();
      asked = o.now - 1; o.pics['talk:dc:7']['37'] = [pic('orphan2.png')];
      out.old = [t.d.sweep('7', ['41'], null, asked), Object.keys(t.d.load('7')), t.d.load('7')['41'].again]; await settle(o); out.oldPics = names7();
      o.now += 10; asked = o.now; o.now += 10; t.d.save('7', 42, A); await t.d.putFiles('7', 42, [pic('n.png')]);
      out.now = [t.d.sweep('7', [41], null, asked), Object.keys(t.d.load('7'))]; await settle(o); out.pics = names7();
      return out;""")
    assert r["blind"] == [[], [], ["40", "41"], True] and sorted(r["blindPics"]) == ["38", "40"]
    assert r["old"] == [[], ["40", "41"], True] and sorted(r["oldPics"]) == ["38", "40"]      # 때가 없는 옛 고아(37)만 걷는다. 38 은 화면이 설 때 때를 받았다
    assert r["now"] == [["40"], ["41", "42"]] and r["pics"] == ["42"]


def test_files_without_a_draft_go_after_the_same_days():
    """탭에만 적힌 초안의 파일은 그 탭이 닫히면 주인이 없다 — 붙인 때부터 14일 뒤에 걷는다. 때가 없는 옛 파일은 처음 본 때부터 센다."""
    r = _run("""var o = origin(), out = [], a, dids = function(){ return Object.keys(o.pics['talk:dc:7'] || {}).sort(); };
      a = tab(o); await settle(o); o.now = Date.now(); a.d.save('7', 41, A); await a.d.putFiles('7', 41, [pic('b.png')]);
      o.full = true; a.d.save('7', 40, A); await a.d.putFiles('7', 40, [pic('a.png')]); o.full = false;
      o.pics['talk:dc:7']['39'] = [pic('old.png')]; o.pics['talk:7'] = 'other';
      tab(o); await settle(o); out.push(dids());
      o.now += 13 * DAY; a.d.save('7', 41, Object.assign({}, A, {text: '새 글'})); tab(o); await settle(o); out.push(dids());
      o.now += 2 * DAY; tab(o); await settle(o); out.push(dids(), o.pics['talk:7']);
      return out;""")
    assert r == [["39", "40", "41"], ["39", "40", "41"], ["41"], "other"]


def test_old_decisions_and_the_41st_issue_go():
    """기한(14일)은 결정마다 보고, 수(40)는 이슈로 센다 — `wdKeep` 의 규칙 하나다. 이 화면이 듣는 이슈는 수로 버리지 않는다."""
    r = _run("""var o = origin(), seed = tab(o), i, one = function(ago){ return Object.assign({at: Date.now() - ago}, A); };
      await settle(o); o.now = Date.now();
      o.ls['talk:dc:7'] = JSON.stringify({'40': one(15 * DAY), '41': one(DAY)}); o.ls['talk:dc:8'] = JSON.stringify({'50': one(15 * DAY)});
      for (i = 100; i < 140; i++) o.ls['talk:dc:' + i] = JSON.stringify({'1': one((i - 99) * 1000)});
      o.pics['talk:dc:7'] = {'40': [pic('a.png')], '41': [pic('b.png')]};
      var t = tab(o); t.d.on('7', function(){}); await settle(o);
      return [Object.keys(dev(o)), 'talk:dc:8' in o.ls, 'talk:dc:139' in o.ls, 'talk:dc:138' in o.ls, Object.keys(o.pics['talk:dc:7'])];""")
    assert r == [["41"], False, False, True, ["41"]]


def test_every_screen_with_a_decision_loads_the_store_first():
    """초안을 읽고 쓰는 화면은 저장을 먼저 싣는다 — 결정 화면, 이슈 정보, 폰 「공유」."""
    import issues
    src = ui._ASSETS[ui.SHARE_JS_URL.rsplit("/", 1)[1]][0]
    src = src.decode() if isinstance(src, bytes) else src
    assert 0 < src.index(str(ui.DECSEND_JS)) < src.index(str(ui.SHARE_JS))
    c = tracker.connect()
    try:
        iid = tracker.create(c, "초안 이슈", size="S")
        tracker.add_decision(c, iid, title="결정", body="b", options=["가", "나"])
        c.commit()
    finally:
        c.close()
    for page in (decisions.render_page("tok", {"f": ["all"]}), issues.render_issue_detail("tok", iid)):
        page = page[1] if isinstance(page, tuple) else page
        assert 0 < page.index(str(ui.DECSEND_JS)) < page.index(str(ui.DECIDE_JS))


# ── 브라우저 — 대화 카드 ──

_HEAD = r"""
import { chromium } from '__PW__';
const P = JSON.parse(process.argv[2]), BASE = P.base, IID = P.iid, D = P.ids, out = {}, errs = [];
const SIZES = { desk: { viewport: { width: 1280, height: 900 } }, phone: { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } };
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');
const b = await chromium.launch(), KEY = 'talk:dc:' + IID, TA = '#deccard [data-dc-text]';
/* 카드를 편 채로 연 탭 — i: 몇째 결정 */
async function card(ctx, i = 0) {
  const p = await ctx.newPage(); p.on('pageerror', (e) => errs.push(e.message));
  await p.goto(`${BASE}/issues/${IID}/talk#dec-${D[i]}`); await p.waitForSelector('#deccard:not([hidden])'); await p.waitForFunction(() => window.wdKeep); return p;
}
const radio = (i, f, v) => `#deccard input[name="d${D[i]}_${f}"][value="${v}"]`;
const pick = (p, i, f, v) => p.locator(radio(i, f, v)).evaluate((x) => x.click());
const on = (p, i, f, v) => p.waitForFunction((s) => { const x = document.querySelector(s); return !!x && x.checked; }, radio(i, f, v), { timeout: 8000 });
const says = (p, t) => p.waitForFunction(([s, t]) => { const x = document.querySelector(s); return !!x && x.value === t; }, [TA, t], { timeout: 8000 });
const st = (p) => p.evaluate((s) => ({ picks: [...document.querySelectorAll('#deccard input:checked')].map((x) => x.name.replace(/^d\d+_/, '') + '=' + x.value),
  text: document.querySelector(s) ? document.querySelector(s).value : null, files: [...document.querySelectorAll('#deccard [data-dc-tiles]>*')].map((x) => x.title) }), TA);
const kept = (p, k = KEY) => p.evaluate((k) => JSON.parse(localStorage.getItem(k) || 'null'), k);
const stored = (p, f) => p.waitForFunction(([k, f]) => new Function('v', 'return ' + f)(JSON.parse(localStorage.getItem(k) || '{}')), [KEY, f], { timeout: 8000 });
const blur = (p) => p.evaluate(() => document.activeElement && document.activeElement.blur());
const attach = (p, name) => p.locator('#deccard input[type=file]').last().setInputFiles({ name, mimeType: 'image/png', buffer: PNG });
try {
"""
_TAIL = test_keep_js._TAIL


@pytest.fixture
def con(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: (sd.live(), ""))
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: (sd.live(), 0))
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    try:
        with LiveConsole() as c:
            yield c
    finally:
        import viewing
        viewing.reset()      # 연 대화 화면의 「보는 중」이 남으면 뒤에 도는 test_decisions 의 같은 번호 이슈가 안 깨워진다


BUNDLE = "옮길 때 — 1) 언제: A 밤에 / B 낮에 · 2) 누가: A 세션이 / B 사람이 · 3) 띠: A 없음 / B 있음"
OTHER = "순서 — 1) 먼저 2) 나중"      # 결정이 둘 이상이어야 「이 장에서 고른 것 비우기」가 선다


def _seed(*texts):
    """이슈 하나와 결정들 — 발사 세션이 적는 결정 줄의 꼴."""
    import issues
    c = tracker.connect()
    try:
        iid, ids = tracker.create(c, "초안 하나", size="S"), []
        for t in texts:
            line = f"{tracker.DECISION_PREFIX} {t}"
            ids.append(issues.decision_from_log(c, iid, tracker.add_log(c, iid, line), line))
        c.commit()
        return iid, ids
    finally:
        c.close()


def _answer(did, opt=1):
    c = tracker.connect()
    try:
        tracker.answer_decision(c, did, answer="다른 곳에서", answer_opt=opt, by="human")
        c.commit()
    finally:
        c.close()


def _drive(tmp_path, con, iid, ids, js):
    f = tmp_path / "t.mjs"
    f.write_text((_HEAD + js + _TAIL).replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    p = subprocess.run([shutil.which("node"), str(f), json.dumps({"base": con.base, "iid": iid, "ids": ids})], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert "error" not in got, got["error"]
    assert got.pop("errs") == []
    return got


@needs_browser
def test_card_draft_is_there_in_a_new_window(con, tmp_path):
    """보기와 글이 탭이 아니라 이 기기에 남는다 — 탭을 닫고 새로 열어도 그대로고, 셸은 그 칸을 남겨 둔 칸으로 본다."""
    iid, ids = _seed(BUNDLE, OTHER)
    got = _drive(tmp_path, con, iid, ids, r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), p = await card(ctx);
        await pick(p, 0, 'b0', 1); await pick(p, 0, 'b2', 0); await p.fill(TA, '띠는 얇게'); await stored(p, `Object.values(v)[0].text === '띠는 얇게'`);
        const held = await p.evaluate((s) => window.wdKeep.held(document.querySelector(s)), TA); await p.close();
        const q = await card(ctx); out[k] = { held, st: await st(q), kept: Object.values(await kept(q)).map((d) => d.sel), tab: await q.evaluate((k) => sessionStorage.getItem(k), KEY),
          over: await q.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth) };
        await q.click('[data-dc-wipe]'); out[k].wiped = [await kept(q), await st(q)]; await ctx.close();
      }
    """)
    for k in ("desk", "phone"):
        r = got[k]
        assert r["st"] == {"picks": ["b0=1", "b2=0"], "text": "띠는 얇게", "files": []}, (k, r)
        assert r["held"] is True and r["kept"] == [{"b0": "1", "b2": "0"}] and r["tab"] is None and r["over"] <= 0, (k, r)
        assert r["wiped"] == [None, {"picks": [], "text": "", "files": []}], (k, r)


@needs_browser
def test_draft_left_in_the_tab_before_this_change_is_taken_once(con, tmp_path):
    iid, ids = _seed(BUNDLE, OTHER)
    got = _drive(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk);
      await ctx.addInitScript(([k, d]) => { if (!sessionStorage.getItem('seeded')) { sessionStorage.setItem('seeded', '1');
        sessionStorage.setItem(k, JSON.stringify({ [d]: { sel: { ['d' + d + '_b1']: '1' }, touched: true, fill: {}, mode: '', text: '옛 글' } })); } }, [KEY, D[0]]);
      const p = await card(ctx); out.first = await st(p); out.tab = await p.evaluate((k) => sessionStorage.getItem(k), KEY); out.kept = Object.values(await kept(p)).map((d) => [d.sel, d.text]);
      await p.click('[data-dc-wipe]'); await p.reload(); await p.waitForSelector('#deccard:not([hidden])'); out.after = await st(p);
    """)
    assert got == {"first": {"picks": ["b1=1"], "text": "옛 글", "files": []}, "tab": None, "kept": [[{"b1": "1"}, "옛 글"]],
                   "after": {"picks": [], "text": "", "files": []}}


@needs_browser
def test_open_cards_follow_but_never_over_text_being_typed(con, tmp_path):
    """떠 있는 두 카드가 서로 따라온다. 글을 치는 중인 카드는 그 글을 지키고 보기만 따른다. 한쪽에서 비우면 다른 쪽도 빈다."""
    iid, ids = _seed(BUNDLE, OTHER)
    got = _drive(tmp_path, con, iid, ids, r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), p = await card(ctx), q = await card(ctx), r = out[k] = {};
        await pick(p, 0, 'b0', 1); await p.fill(TA, '첫 글'); await blur(p); await on(q, 0, 'b0', 1); await says(q, '첫 글'); r.follow = await st(q);
        await q.bringToFront(); await q.focus(TA); await q.keyboard.type(' 더'); await says(p, '첫 글 더'); r.back = await st(p); await p.waitForTimeout(700);
        await q.evaluate((s) => { const t = document.querySelector(s); t.focus(); t.setSelectionRange(2, 2); }, TA);
        await p.evaluate((s) => { const t = document.querySelector(s); t.blur(); t.value = '저쪽 글'; t.dispatchEvent(new Event('input', { bubbles: true })); }, TA); await pick(p, 0, 'b1', 1);
        await on(q, 0, 'b1', 1); r.typing = await st(q); r.caret = await q.evaluate((s) => document.querySelector(s).selectionStart, TA);
        await q.keyboard.type('X'); r.typed = (await st(q)).text; await stored(q, `Object.values(v)[0].text.indexOf('X') > 0`); r.kept = Object.values(await kept(q)).map((d) => [d.sel, d.text]);
        await blur(q); await p.waitForTimeout(700); await p.click('[data-dc-wipe]'); await says(q, ''); r.wiped = await st(q); await ctx.close();
      }
    """)
    for k in ("desk", "phone"):
        r = got[k]
        assert r["follow"] == {"picks": ["b0=1"], "text": "첫 글", "files": []} and r["back"]["text"] == "첫 글 더", (k, r)
        assert r["typing"] == {"picks": ["b0=1", "b1=1"], "text": "첫 글 더", "files": []} and r["caret"] == 2, (k, r)
        assert r["typed"] == "첫 X글 더" and r["kept"] == [[{"b0": "1", "b1": "1"}, "첫 X글 더"]], (k, r)
        assert r["wiped"] == {"picks": [], "text": "", "files": []}, (k, r)


@needs_browser
def test_files_follow_and_survive_a_new_window(con, tmp_path):
    """붙인 파일도 같은 초안이다 — 새 탭에 있고, 떠 있는 카드에 붙고, 빼면 거기서도 빠진다."""
    iid, ids = _seed(BUNDLE, OTHER)
    got = _drive(tmp_path, con, iid, ids, r"""
      const n = (p, n) => p.waitForFunction((n) => document.querySelectorAll('#deccard [data-dc-tiles]>*').length === n, n, { timeout: 8000 });
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), p = await card(ctx), q = await card(ctx), r = out[k] = {};
        await attach(p, 'a.png'); await n(q, 1); await attach(p, 'b.png'); await n(q, 2); r.follow = (await st(q)).files;
        const w = await card(ctx); await n(w, 2); r.fresh = (await st(w)).files; await pick(w, 0, 'b0', 0); await on(q, 0, 'b0', 0); r.keep = (await st(q)).files; await q.waitForTimeout(700);
        await q.click('[data-dc-x="0"]'); await n(p, 1); r.drop = (await st(p)).files; await q.click('[data-dc-wipe]'); await n(p, 0); await on(p, 0, 'b0', 0).catch(() => {});
        await p.waitForTimeout(200); const z = await card(ctx); await z.waitForTimeout(300); r.none = [await st(z), await kept(z)]; await ctx.close();
      }
    """.replace(" await on(p, 0, 'b0', 0).catch(() => {});", ""))
    for k in ("desk", "phone"):
        assert got[k] == {"follow": ["a.png", "b.png"], "fresh": ["a.png", "b.png"], "keep": ["a.png", "b.png"], "drop": ["b.png"],
                          "none": [{"picks": [], "text": "", "files": []}, None]}, (k, got[k])


@needs_browser
def test_answered_elsewhere_drops_draft(con, tmp_path):
    """초안을 둔 결정에 서버에서 답이 났다 — 다시 연 카드와 저장소에 그 초안이 없고, 다른 결정의 것은 남는다. 모두 답했으면 카드 없이도 걷는다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘", "나 정하기 — 1) 하나 2) 둘")
    step = r"""
      const statef = process.argv[3], fs = await import('node:fs');
      let ctx = await b.newContext({ ...SIZES.desk, ...(fs.existsSync(statef) ? { storageState: statef } : {}) });
    """
    f = str(tmp_path / "s.json")
    js = lambda body: step.replace("process.argv[3]", json.dumps(f)) + body + "\n await ctx.storageState({ path: statef });"
    got = _drive(tmp_path, con, iid, ids, js(r"""
      const p = await card(ctx, 0); await p.fill(TA, '가의 글'); await p.locator('#deccard [data-dc-pg="1"], #deccard [data-dc-pg]').last().click(); await p.fill(TA, '나의 글');
      await stored(p, 'Object.keys(v).length === 2'); out.n = Object.keys(await kept(p));"""))
    assert got["n"] == [str(d) for d in ids]
    _answer(ids[0])
    got = _drive(tmp_path, con, iid, ids, js(r"""
      const p = await card(ctx, 1); out.kept = Object.entries(await kept(p)).map(([k, d]) => [k, d.text]); out.st = await st(p);"""))
    assert got["kept"] == [[str(ids[1]), "나의 글"]] and got["st"]["text"] == "나의 글"
    _answer(ids[1])
    got = _drive(tmp_path, con, iid, ids, js(r"""
      const p = await ctx.newPage(); await p.goto(`${BASE}/issues/${IID}/talk`); await p.waitForFunction(() => window.wdKeep); out.card = await p.locator('#deccard').count(); out.kept = await kept(p);"""))
    assert got == {"card": 0, "kept": None}


@needs_browser
def test_sent_answer_leaves_no_draft_even_when_the_page_left(con, tmp_path):
    """보내면 초안이 없다. 화면을 떠나며 beacon 으로 낸 답은 받아졌는지 못 듣는다 — 그 자리에서는 두고, 답한 것이 보이면 지운다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _drive(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.phone), p = await card(ctx), q = await card(ctx); await pick(p, 0, 'opt', 2); await p.fill(TA, '둘로'); await says(q, '둘로');
      await p.click('[data-dc-go]'); out.wait = Object.values(await kept(p)).map((d) => d.text);
      await p.goto(BASE + '/inbox');
      await p.waitForTimeout(400); await p.goto(`${BASE}/issues/${IID}/talk`); await p.waitForFunction(() => window.wdKeep); out.kept = await kept(p);
      /* 떠 있던 카드도 옛 글을 놓는다 — 답한 것을 먼저 들으면 카드째 걷힌다 */
      await q.waitForFunction((s) => { const x = document.querySelector(s); return !x || !x.value; }, TA, { timeout: 8000 });
    """)
    assert got == {"wait": ["둘로"], "kept": None}
    c = tracker.connect()
    try:
        assert tracker.get_decision(c, ids[0])["state"] == "answered"
    finally:
        c.close()


@needs_browser
def test_draft_for_changing_an_answer_waits_until_the_decision_reopens(con, tmp_path):
    """답을 고치려고 앞 답을 옮겨 둔 초안(`again`)은 결정이 아직 답한 채로 그려지는 동안 남는다. 다시 열리면 카드에 서고 표가 떨어진다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘", "나 정하기 — 1) 하나 2) 둘")
    _answer(ids[0])
    f = str(tmp_path / "s.json")
    got = _drive(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk), p = await card(ctx, 1);
      await p.evaluate(([i, d]) => window.esqDecSend.draft.save(i, d, { sel: { opt: '2' }, touched: true, fill: {}, mode: '', text: '앞 답의 글', again: true }), [String(IID), D[0]]);
      await p.reload(); await p.waitForSelector('#deccard:not([hidden])'); await p.waitForTimeout(200); out.kept = Object.entries(await kept(p)).map(([k, d]) => [k, d.again, d.text]);
      await ctx.storageState({ path: %s });
    """ % json.dumps(f))
    assert got["kept"] == [[str(ids[0]), True, "앞 답의 글"]]
    c = tracker.connect()
    try:
        assert tracker.reopen_decision(c, ids[0])
        c.commit()
    finally:
        c.close()
    got = _drive(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext({ ...SIZES.desk, storageState: %s }), p = await card(ctx, 0); await says(p, '앞 답의 글'); out.st = await st(p); out.kept = Object.values(await kept(p)).map((d) => 'again' in d);
    """ % json.dumps(f))
    assert got["st"]["picks"][0] == "opt=2" and got["kept"] == [False]


@needs_browser
def test_send_waits_for_files_and_full_storage_is_said(con, tmp_path):
    """붙인 파일을 아직 읽는 중이면 보내기가 잠긴다 — 파일 없이 나가고 초안까지 지워지지 않게. 기기에 못 적은 글은 셸이 떠나기 전에 묻는다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _drive(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk), p = await card(ctx), off = (q) => q.locator('[data-dc-go]').isDisabled();
      await pick(p, 0, 'opt', 2); await attach(p, 'a.png'); await stored(p, '!!Object.values(v)[0].pic');
      /* 다른 문서가 쓰기 거래를 쥐고 있으면 읽기가 기다린다 */
      const h = await ctx.newPage(); await h.goto(BASE + '/inbox');
      await h.evaluate(() => new Promise((ok) => { const r = indexedDB.open('watchdog-talk', 1); r.onsuccess = () => { const s = r.result.transaction('draft', 'readwrite').objectStore('draft');
        (function on(){ s.get('x').onsuccess = () => { if (!window.__stop) on(); }; })(); ok(); }; }));
      const q = await card(ctx); await on(q, 0, 'opt', 2); out.wait = [await off(q), (await st(q)).files];
      await h.evaluate(() => { window.__stop = 1; }); await q.waitForFunction(() => document.querySelectorAll('#deccard [data-dc-tiles]>*').length === 1); out.ready = [await off(q), (await st(q)).files];
      const held = () => q.evaluate((s) => window.wdKeep.held(document.querySelector(s)), TA);
      await q.fill(TA, '남는다'); out.held = [await held()];
      await q.evaluate(() => { Storage.prototype.setItem = () => { throw new Error('full'); }; }); await q.fill(TA, '안 남는다'); out.held.push(await held());
    """)
    assert got == {"wait": [True, []], "ready": [False, ["a.png"]], "held": [True, False]}


# ── 브라우저 — 이슈 목록의 행 판과 폰 시트 ──

_PANEL = r"""
const BOX = { desk: '[data-pane=detail]', phone: '.sheet.on' }, ROW = `[data-key="issue-${IID}"]`;
async function openBoard(p, k) {
  await p.waitForSelector(ROW, { state: 'attached' });
  if (k === 'desk') await p.click(ROW + ' [data-nav-main]'); else await p.evaluate((s) => window.esqSwipe.openRow(document.querySelector(s)), ROW);
  await p.waitForSelector(BOX[k] + ' form.dp'); if (k === 'phone') await p.waitForTimeout(400);
}
/* 행 판(폰은 시트)을 연 탭 */
async function board(ctx, k) {
  const p = await ctx.newPage(); p.on('pageerror', (e) => errs.push(e.message));
  await p.goto(`${BASE}/issues`); await p.waitForFunction(() => window.wdKeep && window.esqSwipe); await openBoard(p, k); return p;
}
const bradio = (k, i, f, v) => `${BOX[k]} input[name="d${D[i]}_${f}"][value="${v}"]`;
const bpick = (p, k, i, f, v) => p.locator(bradio(k, i, f, v)).evaluate((x) => x.click());
const bon = (p, k, i, f, v) => p.waitForFunction((s) => { const x = document.querySelector(s); return !!x && x.checked; }, bradio(k, i, f, v), { timeout: 8000 });
const NOTE = (k, i) => `${BOX[k]} textarea[name="${D.length > 1 ? 'd' + D[i] + '_note' : 'note'}"]`;
const bnote = async (p, k, i, t) => { await p.evaluate((s) => { for (let d = document.querySelector(s).closest('details'); d; d = d.parentElement.closest('details')) d.open = true; }, NOTE(k, i)); await p.fill(NOTE(k, i), t); };
const bsays = (p, k, i, t) => p.waitForFunction(([s, t]) => { const x = document.querySelector(s); return !!x && x.value === t; }, [NOTE(k, i), t], { timeout: 8000 });
const forms = (sel) => [...document.querySelectorAll(sel + ' form.dp')].map((f) => ({ picks: [...f.querySelectorAll('fieldset.dp-d input:checked')].map((x) => x.name.replace(/^d\d+_/, '') + '=' + x.value),
  text: [...f.querySelectorAll('textarea')].map((x) => x.value), files: [...f.querySelectorAll('[data-dp-tiles]>*')].map((x) => x.title), send: f.querySelector('[data-send]').innerText.replace(/\s+/g, ' ') }));
const bst = async (p, k) => (await p.evaluate(forms, BOX[k]))[0];
const go = (p, k) => p.locator(BOX[k] + ' [data-dp-go]').first();
/* 두 번 눌러 10초를 기다리지 않고 보낸다 — 나간 본문을 준다 */
async function send(p, k) {
  const r = p.waitForRequest((q) => q.method() === 'POST' && /\/decisions\/(answers|\d+\/answer)$/.test(q.url())), done = p.waitForEvent('requestfinished', (q) => q.method() === 'POST' && /\/decisions\/answers$/.test(q.url()));
  await go(p, k).click(); await p.waitForTimeout(800);
  await p.evaluate((s) => document.querySelector(s + ' [data-dp-go]').click(), ROW).catch(() => {});
  const q = await r; await done; return [...new URLSearchParams(q.postData())].filter(([n]) => n !== 'token' && n !== 'back');
}
"""


def _board(tmp_path, con, iid, ids, js):
    return _drive(tmp_path, con, iid, ids, _PANEL + js)


def _rows(ids):
    c = tracker.connect()
    try:
        return [tracker.get_decision(c, d) for d in ids]
    finally:
        c.close()


@needs_browser
def test_panel_pick_shows_in_talk_card(con, tmp_path):
    """행 판(폰은 시트)에서 고른 것과 덧붙인 글이 대화 카드에 있고, 판을 다시 열어도 있다."""
    iid, ids = _seed(BUNDLE, OTHER)
    got = _board(tmp_path, con, iid, ids, r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), p = await board(ctx, k), r = out[k] = {};
        await bpick(p, k, 0, 'b0', 1); await bnote(p, k, 0, '밤은 안 된다'); await stored(p, `Object.values(v)[0].text === '밤은 안 된다'`);
        r.held = await p.evaluate((s) => window.wdKeep.held(document.querySelector(s)), NOTE(k, 0)); r.same = await p.evaluate(forms, ''); r.old = await p.evaluate((i) => sessionStorage.getItem('wd:pd:' + i), IID);
        r.over = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        const q = await card(ctx); r.card = await st(q); await p.close(); const w = await board(ctx, k); r.again = await bst(w, k); await ctx.close();
      }
    """)
    for k in ("desk", "phone"):
        r = got[k]
        assert r["card"] == {"picks": ["b0=1"], "text": "밤은 안 된다", "files": []}, (k, r)
        assert r["again"]["picks"] == ["b0=1"] and r["again"]["text"] == ["밤은 안 된다", ""], (k, r)
        assert r["held"] is True and r["old"] is None and r["over"] <= 0, (k, r)
        # 숨은 원본까지 같은 것을 든다 — 주 단추는 원본의 것을 눌러 보낸다
        assert len(r["same"]) >= 2 and all((f["picks"], f["text"]) == (["b0=1"], ["밤은 안 된다", ""]) for f in r["same"]), (k, r)


@needs_browser
def test_card_pick_shows_in_panel(con, tmp_path):
    iid, ids = _seed(BUNDLE, OTHER)
    got = _board(tmp_path, con, iid, ids, r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), p = await card(ctx), r = out[k] = {};
        await pick(p, 0, 'b1', 1); await pick(p, 0, 'b2', 0); await p.fill(TA, '카드의 글'); await stored(p, `Object.values(v)[0].text === '카드의 글'`);
        const q = await board(ctx, k); r.panel = await bst(q, k); r.open = await q.locator(NOTE(k, 0)).isVisible(); await ctx.close();
      }
    """)
    for k in ("desk", "phone"):
        assert got[k]["panel"]["picks"] == ["b1=1", "b2=0"] and got[k]["panel"]["text"] == ["카드의 글", ""] and got[k]["open"], (k, got[k])


@needs_browser
def test_open_card_follows(con, tmp_path):
    """카드와 판이 함께 떠 있으면 서로 따라온다. 글을 치는 중인 쪽은 그 글을 지키고 보기만 따른다."""
    iid, ids = _seed(BUNDLE, OTHER)
    got = _board(tmp_path, con, iid, ids, r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), c = await card(ctx), p = await board(ctx, k), r = out[k] = {};
        await bpick(p, k, 0, 'b0', 1); await on(c, 0, 'b0', 1); await bnote(p, k, 0, '판의 글'); await says(c, '판의 글'); await blur(p);
        await c.waitForTimeout(700); await pick(c, 0, 'b1', 0); await bon(p, k, 0, 'b1', 0);
        /* 카드에서 치는 중 */
        await c.bringToFront(); await c.focus(TA); await c.keyboard.press('End'); await c.keyboard.type(' 더'); await bsays(p, k, 0, '판의 글 더');
        await p.waitForTimeout(700);      /* 카드 창이 고친 직후 0.6초는 판이 누름을 안 받는다(`moved`) — 두 창을 잇달아 만지는 시험이라 기다린다 */
        await p.evaluate((s) => { const t = document.querySelector(s); t.value = '저쪽 글'; t.dispatchEvent(new Event('input', { bubbles: true })); }, NOTE(k, 0));
        await bpick(p, k, 0, 'b2', 1); await on(c, 0, 'b2', 1); r.card = await st(c); await blur(c);
        /* 판에서 치는 중 */
        await p.bringToFront(); await p.focus(NOTE(k, 0)); await p.fill(NOTE(k, 0), '판에서 치는 글'); await says(c, '판에서 치는 글');
        await c.fill(TA, '카드가 고친 글'); await blur(c); await p.bringToFront(); await p.focus(NOTE(k, 0)); await c.waitForTimeout(700); await pick(c, 0, 'b0', 0); await bon(p, k, 0, 'b0', 0); r.panel = await bst(p, k);
        await ctx.close();
      }
    """)
    for k in ("desk", "phone"):
        r = got[k]
        assert r["card"] == {"picks": ["b0=1", "b1=0", "b2=1"], "text": "판의 글 더", "files": []}, (k, r)
        assert r["panel"]["picks"] == ["b0=0", "b1=0", "b2=1"] and r["panel"]["text"] == ["판에서 치는 글", ""], (k, r)


@needs_browser
def test_panel_typing_is_not_overwritten_and_goes_as_shown(con, tmp_path):
    """시트에서 글 칸에 있는 사이 다른 창이 같은 글을 고쳤다 — 칸은 그대로고, 보내면 그 칸에 보이는 글이 나간다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _board(tmp_path, con, iid, ids, r"""
      const k = 'phone', ctx = await b.newContext(SIZES.phone), c = await card(ctx); await pick(c, 0, 'opt', 2); await c.fill(TA, '처음 글'); await blur(c);
      const p = await board(ctx, k); await bsays(p, k, 0, '처음 글'); await p.focus(NOTE(k, 0));
      await c.evaluate((s) => { const t = document.querySelector(s); t.value = '다른 창의 글'; t.dispatchEvent(new Event('input', { bubbles: true })); }, TA); await pick(c, 0, 'opt', 1);
      await bon(p, k, 0, 'opt', 1); out.shown = await bst(p, k); out.sent = await send(p, k);
    """)
    assert got["shown"]["picks"] == ["opt=1"] and got["shown"]["text"] == ["처음 글"]
    assert got["sent"] == [["d", str(ids[0])], [f"d{ids[0]}_opt", "1"], [f"d{ids[0]}_text", "처음 글"]]


@needs_browser
def test_files_follow(con, tmp_path):
    """판에 붙인 파일이 카드에도 있고, 카드에서 빼면 판에서도 빠진다. 새로 연 판에도 있다."""
    iid, ids = _seed(BUNDLE, OTHER)
    got = _board(tmp_path, con, iid, ids, r"""
      const cn = (p, n) => p.waitForFunction((n) => document.querySelectorAll('#deccard [data-dc-tiles]>*').length === n, n, { timeout: 8000 });
      const bn = (p, k, n) => p.waitForFunction(([s, n]) => document.querySelectorAll(s + ' form.dp [data-dp-tiles]>*').length === n, [BOX[k], n], { timeout: 8000 });
      const put = (p, k, name) => p.locator(`${BOX[k]} fieldset.dp-d[data-did="${D[0]}"] input[type=file]`).last().setInputFiles({ name, mimeType: 'image/png', buffer: PNG });
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), c = await card(ctx), p = await board(ctx, k), r = out[k] = {};
        await put(p, k, 'a.png'); await cn(c, 1); await put(p, k, 'b.png'); await cn(c, 2); r.card = (await st(c)).files; r.panel = (await bst(p, k)).files;
        const w = await board(ctx, k); await bn(w, k, 2); r.fresh = await bst(w, k); await c.click('[data-dc-x="0"]'); await bn(p, k, 1); await bn(w, k, 1); r.drop = (await bst(p, k)).files;
        await p.click(`${BOX[k]} [data-dp-x="0"]`); await cn(c, 0); await stored(c, '!Object.keys(v || {}).length'); r.none = await kept(c); await ctx.close();
      }
    """)
    for k in ("desk", "phone"):
        r = got[k]
        assert r["card"] == r["panel"] == r["fresh"]["files"] == ["a.png", "b.png"] and r["drop"] == ["b.png"] and r["none"] is None, (k, r)
        assert "그림 2장" in r["fresh"]["send"], (k, r)


@needs_browser
def test_panel_send_waits_for_files(con, tmp_path):
    """붙인 파일을 아직 읽는 중이면 판의 주 단추가 잠긴다 — 파일 없이 나가고 초안까지 지워지지 않게."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _board(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk), c = await card(ctx); await pick(c, 0, 'opt', 2); await attach(c, 'a.png'); await stored(c, '!!Object.values(v)[0].pic');
      const h = await ctx.newPage(); await h.goto(BASE + '/inbox');
      await h.evaluate(() => new Promise((ok) => { const r = indexedDB.open('watchdog-talk', 1); r.onsuccess = () => { const s = r.result.transaction('draft', 'readwrite').objectStore('draft');
        (function on(){ s.get('x').onsuccess = () => { if (!window.__stop) on(); }; })(); ok(); }; }));
      const p = await board(ctx, 'desk'); await bon(p, 'desk', 0, 'opt', 2); out.wait = [await go(p, 'desk').isDisabled(), (await bst(p, 'desk')).files];
      await h.evaluate(() => { window.__stop = 1; }); await p.waitForFunction(() => document.querySelectorAll('[data-pane=detail] [data-dp-tiles]>*').length === 1); out.ready = [await go(p, 'desk').isDisabled(), (await bst(p, 'desk')).files];
    """)
    assert got == {"wait": [True, []], "ready": [False, ["a.png"]]}


@needs_browser
@pytest.mark.parametrize("k", ["desk", "phone"])
def test_note_per_decision(con, tmp_path, k):
    """결정 둘인 판은 글 칸이 결정마다 하나고, 저마다 제 글이 실린다. 보낸 뒤 초안은 없다."""
    iid, ids = _seed(BUNDLE, OTHER)
    got = _board(tmp_path, con, iid, ids, r"""
      const k = '%s', ctx = await b.newContext(SIZES[k]), p = await board(ctx, k); out.names = await p.evaluate((s) => [...document.querySelectorAll(s + ' form.dp textarea')].map((x) => x.name), BOX[k]);
      for (const f of ['b0', 'b1', 'b2']) await bpick(p, k, 0, f, 0); await bnote(p, k, 0, '첫째 글'); await bpick(p, k, 1, 'opt', 2); await bnote(p, k, 1, '둘째 글');
      out.sent = await send(p, k); await p.waitForFunction((k) => !localStorage.getItem(k), KEY, { timeout: 8000 }); out.kept = await kept(p);
    """ % k)
    a, o = ids
    assert got["names"] == [f"d{a}_note", f"d{o}_note"] and got["kept"] is None
    assert got["sent"] == [["d", str(a)], [f"d{a}_b0", "0"], [f"d{a}_b1", "0"], [f"d{a}_b2", "0"], [f"d{a}_note", "첫째 글"],
                           ["d", str(o)], [f"d{o}_opt", "2"], [f"d{o}_text", "둘째 글"]]
    x, y = _rows(ids)
    assert x["state"] == y["state"] == "answered" and "첫째 글" in x["answer"] and "둘째 글" not in x["answer"] and "둘째 글" in y["answer"]


def test_one_decision_panel_keeps_the_field_name(con):
    """결정 하나인 판의 폼 칸 이름은 그대로 `note` 다."""
    import decision_panel
    iid, ids = _seed(BUNDLE)
    h = decision_panel.render("T", {"id": iid, "title": "t"}, _rows(ids), prior={})
    assert h.count('<textarea name="note"') == 1 and f"d{ids[0]}_note" not in h


@needs_browser
def test_panel_answered_elsewhere_drops_draft(con, tmp_path):
    """초안을 둔 결정에 다른 곳에서 답이 났다 — 다시 연 판과 저장소에 그 초안이 없고 다른 결정의 것은 남는다. 모두 답했으면 폼 없는 판도 걷는다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘", "나 정하기 — 1) 하나 2) 둘")
    f = json.dumps(str(tmp_path / "s.json"))
    step = "const fs = await import('node:fs'), ctx = await b.newContext({ ...SIZES.desk, ...(fs.existsSync(%s) ? { storageState: %s } : {}) });\n" % (f, f)
    keep = "\n await ctx.storageState({ path: %s });" % f
    got = _board(tmp_path, con, iid, ids, step + r"""
      const p = await board(ctx, 'desk'); await bnote(p, 'desk', 0, '가의 글'); await bpick(p, 'desk', 1, 'opt', 2); await bnote(p, 'desk', 1, '나의 글');
      await stored(p, `Object.keys(v).length === 2 && Object.values(v)[1].text === '나의 글'`); out.n = Object.keys(await kept(p));""" + keep)
    assert got["n"] == [str(d) for d in ids]
    _answer(ids[0])
    got = _board(tmp_path, con, iid, ids[1:], step + r"""
      const p = await board(ctx, 'desk'); out.st = await bst(p, 'desk'); out.kept = Object.entries(await kept(p)).map(([k, d]) => [k, d.text]);""" + keep)
    assert got["kept"] == [[str(ids[1]), "나의 글"]] and got["st"]["picks"] == ["opt=2"] and got["st"]["text"] == ["나의 글"]
    _answer(ids[1])
    got = _board(tmp_path, con, iid, ids, step + r"""
      const p = await ctx.newPage(); await p.goto(`${BASE}/issues`); await p.waitForFunction(() => window.wdKeep); await p.locator(ROW + ' [data-nav-main]').first().evaluate((x) => x.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 })));
      await p.waitForSelector(`[data-pane=detail] [data-panel="${IID}"]`); await p.waitForTimeout(100); out.forms = await p.locator('[data-pane=detail] form.dp').count(); out.kept = await kept(p);""")
    assert got == {"forms": 0, "kept": None}


@needs_browser
def test_instead_of_options_goes_the_same_from_the_panel(con, tmp_path):
    """카드에서 「보기 대신 이 글로」로 둔 답은 판에서도 글만 나간다. 판에서 보기를 만지면 고른 보기와 글로 돌아온다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _board(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk), c = await card(ctx), p = await board(ctx, 'desk');
      const free = () => c.evaluate(([i, d]) => window.esqDecSend.draft.save(i, d, { sel: { opt: '2' }, touched: true, fill: {}, mode: 'free', text: '이렇게 하자' }), [String(IID), D[0]]);
      await free(); await bsays(p, 'desk', 0, '이렇게 하자'); out.free = [(await bst(p, 'desk')).send, await go(p, 'desk').innerText()];
      await p.waitForTimeout(700);      /* 다른 창이 고친 직후 0.6초는 판이 누름을 안 받는다(`moved`) */
      await bpick(p, 'desk', 0, 'opt', 1); await stored(p, `Object.values(v)[0].mode === ''`); out.picked = [(await bst(p, 'desk')).send, await go(p, 'desk').innerText()];
      await free(); await bon(p, 'desk', 0, 'opt', 2); await p.waitForTimeout(700); out.sent = await send(p, 'desk');
    """)
    assert "이렇게 하자" in got["free"][0] and "둘" not in got["free"][0] and got["free"][1] == "글·파일로 답하기"
    assert "하나" in got["picked"][0] and got["picked"][1] in ("고른 대로 답하기", "제안대로 답하기")
    assert got["sent"] == [["d", str(ids[0])], [f"d{ids[0]}_text", "이렇게 하자"]]


@needs_browser
def test_undone_answer_stays_in_every_copy(con, tmp_path):
    """시트에서 보낸 답을 되돌리면 초안이 그대로고, 다시 연 시트에도 있다."""
    iid, ids = _seed(BUNDLE, OTHER)
    got = _board(tmp_path, con, iid, ids, r"""
      const k = 'phone', ctx = await b.newContext(SIZES.phone), p = await board(ctx, k); await bpick(p, k, 1, 'opt', 2); await bnote(p, k, 1, '되돌릴 글');
      await go(p, k).click(); await p.click('.nx-toast button:has-text("되돌리기")'); await p.waitForTimeout(600); await openBoard(p, k); out.st = await bst(p, k); out.kept = Object.values(await kept(p)).map((d) => [d.sel, d.text]);
    """)
    assert got["st"]["picks"] == ["opt=2"] and got["st"]["text"] == ["", "되돌릴 글"] and got["kept"] == [[{"opt": "2"}, "되돌릴 글"]]
    assert [r["state"] for r in _rows(ids)] == ["open", "open"]




# ── 브라우저 — 리뷰가 찾은 자리 ──

def _later(tmp_path, iid, text="나 정하기 — 1) 하나 2) 둘"):
    """브라우저가 `m.go` 를 남기면 결정을 하나 더 적고 그 번호를 `m.did` 로 돌려주는 실."""
    import issues

    def run():
        for _ in range(3000):
            if (tmp_path / "m.go").exists():
                break
            time.sleep(.05)
        c = tracker.connect()
        try:
            line = f"{tracker.DECISION_PREFIX} {text}"
            did = issues.decision_from_log(c, iid, tracker.add_log(c, iid, line), line)
            c.commit()
        finally:
            c.close()
        (tmp_path / "x").write_text(str(did))
        os.rename(tmp_path / "x", tmp_path / "m.did")
    threading.Thread(target=run, daemon=True).start()


_ASK = r"""
      const fs = await import('node:fs'), M = '__M__';
      const born = async () => { fs.writeFileSync(M + '.go', '1'); while (!fs.existsSync(M + '.did')) await new Promise((r) => setTimeout(r, 50)); return fs.readFileSync(M + '.did', 'utf8'); };
"""
# 다른 문서가 파일 칸의 쓰기 거래를 쥐고 있으면 읽기도 쓰기도 기다린다
_HOLD = r"""
      const hold = async (ctx) => { const h = await ctx.newPage(); await h.goto(BASE + '/inbox');
        await h.evaluate(() => new Promise((ok) => { const r = indexedDB.open('watchdog-talk', 1); r.onsuccess = () => { const s = r.result.transaction('draft', 'readwrite').objectStore('draft');
          (function on(){ s.get('x').onsuccess = () => { if (!window.__stop) on(); }; })(); ok(); }; }));
        return () => h.evaluate(() => { window.__stop = 1; }); };
      const pics = (p) => p.evaluate((k) => new Promise((ok) => { const r = indexedDB.open('watchdog-talk', 1); r.onsuccess = () => { const q = r.result.transaction('draft').objectStore('draft').get(k);
        q.onsuccess = () => ok(Object.fromEntries(Object.entries(q.result || {}).map(([d, l]) => [d, l.map((f) => f.name)]))); }; }), KEY);
      const note = (p) => p.locator('#deccard [data-dc-msg]').innerText();
"""


@needs_browser
@pytest.mark.parametrize("first", [0, 1])
def test_back_to_an_old_page_keeps_the_new_decisions_draft(con, tmp_path, first):
    """「뒤로」가 캐시의 옛 화면을 그려도, 그 뒤에 생긴 결정에 쓴 글과 파일은 그대로다. 옛 화면에 카드가 없던 때와 있던 때."""
    iid, ids = _seed(*["가 정하기 — 1) 하나 2) 둘"][:first])
    _later(tmp_path, iid)
    got = _drive(tmp_path, con, iid, ids, (_ASK + _HOLD + r"""
      const ctx = await b.newContext(SIZES.desk), p = await ctx.newPage();
      await p.goto(`${BASE}/issues/${IID}/talk`); await p.waitForFunction(() => window.wdKeep); await p.goto(BASE + '/inbox');
      const did = await born(), q = await ctx.newPage(); await q.goto(`${BASE}/decisions?f=all`);
      await q.evaluate(async ([i, d]) => { const D = window.esqDecSend.draft; await D.putFiles(i, d, [new File(['abc'], 'a.png')]);
        D.save(i, d, { sel: { opt: '2' }, touched: true, fill: {}, mode: '', text: '새 결정의 글' }); }, [String(IID), did]);
      await p.goBack(); await p.waitForFunction(() => window.wdKeep); await p.waitForTimeout(1500);
      out.kept = Object.entries(await kept(p)).map(([k, d]) => [k === did, d.text]); out.pics = Object.values(await pics(p));
    """).replace("__M__", str(tmp_path / "m")))
    assert got == {"kept": [[True, "새 결정의 글"]], "pics": [["a.png"]]}


@needs_browser
def test_choice_made_on_the_alert_wins_over_an_old_draft(con, tmp_path):
    """전에 2번을 골라 둔 초안이 있어도 알림의 「1번」으로 열면 1번이다. 그 문서에서 만진 것은 지키고, 새로 읽어도 되돌리지 않는다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _drive(tmp_path, con, iid, ids, r"""
      const go = async (p, o) => { await p.evaluate((h) => { location.hash = h; }, `#dec-${D[0]}-o${o}`); await p.waitForFunction(() => !/-o\d/.test(location.hash)); };
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), p = await card(ctx), r = out[k] = {}; await pick(p, 0, 'opt', 2); await p.close();
        const q = await ctx.newPage(); await q.goto(`${BASE}/issues/${IID}/talk#dec-${D[0]}-o1`); await q.waitForSelector('#deccard:not([hidden])'); await on(q, 0, 'opt', 1);
        r.first = (await st(q)).picks; r.line = await q.locator('#deccard .kp-line').count(); await go(q, 2); await on(q, 0, 'opt', 2);
        await pick(q, 0, 'opt', 1); await go(q, 2); r.touched = (await st(q)).picks;
        await pick(q, 0, 'opt', 2); await q.reload(); await q.waitForSelector('#deccard:not([hidden])'); await on(q, 0, 'opt', 2); await q.waitForTimeout(300); r.reload = (await st(q)).picks; await ctx.close();
      }
    """)
    for k in ("desk", "phone"):
        assert got[k] == {"first": ["opt=1"], "line": 0, "touched": ["opt=1"], "reload": ["opt=2"]}, (k, got[k])


@needs_browser
def test_unread_file_is_said_and_never_dropped_silently(con, tmp_path):
    """붙인 파일을 못 읽었으면 카드가 말하고, 첫 누름은 나가지 않는다. 다시 눌러 파일 없이 나가도 파일은 이 기기에 남고 그렇게 말한다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _drive(tmp_path, con, iid, ids, _HOLD + r"""
      const ctx = await b.newContext(SIZES.phone), p = await card(ctx);
      await pick(p, 0, 'opt', 2); await attach(p, 'a.png'); await stored(p, '!!Object.values(v)[0].pic'); await p.close();
      const free = await hold(ctx), q = await card(ctx); await on(q, 0, 'opt', 2);
      await q.waitForFunction(() => /읽지 못했다/.test(document.querySelector('#deccard [data-dc-msg]').textContent)); out.say = await note(q);
      await q.waitForTimeout(700); await q.click('[data-dc-go]'); await q.waitForTimeout(200); out.once = [await note(q), await q.locator('.dc-out').count()];
      await q.waitForTimeout(700); await q.click('[data-dc-go]'); await q.waitForSelector('[data-dc-now]'); await free(); await q.waitForTimeout(700); await q.click('[data-dc-now]');
      await q.waitForFunction(() => /파일은 빠졌다/.test(document.querySelector('.dc-outs').textContent)); await q.waitForTimeout(3000);
      out.row = await q.locator('.dc-out.warn').count(); out.pics = Object.values(await pics(q)); out.kept = Object.values(await kept(q)).map((d) => [d.text, d.sel, d.again]);
      await q.goto(`${BASE}/issues/${IID}/talk`); await q.waitForFunction(() => window.wdKeep); await q.waitForTimeout(500); out.later = Object.values(await pics(q));
    """)
    assert "이대로 보내면 그 파일은 빠진다" in got["say"] and "한 번 더 누르면" in got["once"][0] and got["once"][1] == 0
    assert got["row"] == 1 and got["pics"] == got["later"] == [["a.png"]] and got["kept"] == [["", None, True]]


@needs_browser
def test_refused_file_read_is_said_and_a_late_one_joins(con, tmp_path):
    """읽기가 거절돼도 말한다. 읽는 중에 붙인 새 파일은 저장된 것에 잇는다 — 떠 있는 다른 카드에도 둘 다 있다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _drive(tmp_path, con, iid, ids, _HOLD + r"""
      const n = (p, n) => p.waitForFunction((n) => document.querySelectorAll('#deccard [data-dc-tiles]>*').length === n, n, { timeout: 8000 });
      const ctx = await b.newContext(SIZES.desk), p = await card(ctx); await pick(p, 0, 'opt', 2); await attach(p, 'a.png'); await stored(p, '!!Object.values(v)[0].pic');
      const free = await hold(ctx), q = await card(ctx); await on(q, 0, 'opt', 2); await attach(q, 'b.png'); await q.waitForTimeout(200);
      out.wait = [await q.locator('[data-dc-go]').isDisabled(), (await st(q)).files]; await free(); await n(q, 2); await n(p, 2);
      out.join = [await q.locator('[data-dc-go]').isDisabled(), (await st(q)).files, (await st(p)).files, Object.values(await pics(q)), (await note(q))];
      const w = await ctx.newPage(); await w.addInitScript(() => { const f = IDBFactory.prototype.open; IDBFactory.prototype.open = function(){ if (window.__ok) return f.apply(this, arguments); throw new Error('no'); }; });
      await w.goto(`${BASE}/issues/${IID}/talk#dec-${D[0]}`); await w.waitForFunction(() => { const x = document.querySelector('#deccard [data-dc-msg]'); return x && /읽지 못했다/.test(x.textContent); });
      await w.evaluate(() => { window.__ok = true; }); await w.waitForTimeout(700); await w.click('[data-dc-go]'); await n(w, 2); out.again = [(await st(w)).files, await note(w), await w.locator('.dc-out').count()];
    """)
    assert got["wait"] == [True, ["b.png"]]
    assert got["join"] == [False, ["a.png", "b.png"], ["a.png", "b.png"], [["a.png", "b.png"]], ""]
    assert got["again"] == [["a.png", "b.png"], "", 0]      # 첫 누름이 다시 읽어 보고, 읽히면 파일과 함께 다시 고르게 한다


@needs_browser
def test_restored_card_says_so_and_can_be_emptied(con, tmp_path):
    """되살린 카드에 「이어 쓰는 중 · 때 · 비우기」가 답 줄 위에 선다. 만져도 그대로고, 보내는 동안과 비운 뒤에는 없다. 새로 쓴 카드에는 없다."""
    iid, ids = _seed(BUNDLE, OTHER)
    got = _drive(tmp_path, con, iid, ids, r"""
      const line = (p) => p.locator('#deccard .kp-line'), txt = async (p) => (await line(p).count()) ? await line(p).innerText() : '';
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), p = await card(ctx), r = out[k] = {}; await pick(p, 0, 'b0', 1); await p.fill(TA, '쓰던 글'); await blur(p); r.fresh = await txt(p); await p.close();
        const q = await card(ctx); await line(q).waitFor(); r.line = await txt(q);
        r.box = await q.evaluate(() => { const g = (s) => document.querySelector('#deccard ' + s).getBoundingClientRect(), l = g('.kp-line'), x = g('.kp-x');
          return { under: l.top >= g('.dc-cards').bottom - 1, over: l.bottom <= g('.dc-row').top + 1, tap: Math.round(x.height), in: l.right <= innerWidth, wide: document.documentElement.scrollWidth - document.documentElement.clientWidth,
            read: Math.round(g('.dc-cards').height) }; });
        if (process.env.DRAFT_SHOT) await q.screenshot({ path: `${process.env.DRAFT_SHOT}/line-${k}.png` });
        await q.fill(TA, '쓰던 글 더'); await pick(q, 0, 'b1', 1); r.touched = (await txt(q)) === r.line;
        await q.locator('#deccard [data-dc-pg="1"]').click(); r.other = await txt(q); await q.locator('#deccard [data-dc-pg="-1"]').click(); r.back = (await txt(q)) === r.line;
        await line(q).locator('button').click(); r.empty = [await txt(q), await st(q), await kept(q)]; await ctx.close();
      }
    """)
    for k, tap in (("desk", 32), ("phone", 44)):
        r = got[k]
        assert r["fresh"] == r["other"] == "" and re.fullmatch(r"이어 쓰는 중 · \d\d-\d\d \d\d:\d\d ·\s*비우기", r["line"]), (k, r)
        b = r["box"]
        assert b["under"] and b["over"] and b["in"] and b["wide"] <= 0 and b["tap"] >= tap and b["read"] >= 120, (k, b)
        assert r["touched"] and r["back"] and r["empty"] == ["", {"picks": [], "text": "", "files": []}, None], (k, r)


@needs_browser
def test_press_after_another_window_changed_the_pick_does_not_send(con, tmp_path):
    """다른 창이 보기를 바꾼 직후의 누름은 보내지 않는다. 유예 중에 다른 창이 고친 것은 되돌리면 받는다 — 유예 중에는 되살린 줄이 없다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _drive(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk), p = await card(ctx), q = await card(ctx); await pick(q, 0, 'opt', 1); await on(p, 0, 'opt', 1); await p.waitForTimeout(700);
      await p.evaluate(() => { const go = document.querySelector('[data-dc-go]'), x = document.querySelector('#deccard input[value="2"]');
        window.addEventListener('storage', () => setTimeout(() => { if (x.checked && !window.__hit) { window.__hit = 1; go.click(); } }, 0)); });
      await pick(q, 0, 'opt', 2); await p.waitForFunction(() => window.__hit); out.hit = await p.locator('.dc-out').count(); await p.waitForTimeout(700);
      out.line = await p.locator('#deccard .kp-line').count(); await p.click('[data-dc-go]'); await p.waitForSelector('[data-dc-undo]'); await pick(q, 0, 'opt', 1); await q.fill(TA, '그새'); await p.waitForTimeout(300);
      await p.click('[data-dc-undo]'); await on(p, 0, 'opt', 1); out.st = await st(p); out.after = await p.locator('#deccard .kp-line').count();
    """)
    assert got == {"hit": 0, "line": 1, "st": {"picks": ["opt=1"], "text": "그새", "files": []}, "after": 1}


@needs_browser
def test_unheard_answer_keeps_its_draft_while_the_server_says_open(con, tmp_path):
    """떠나며 낸 답이 안 닿았을 수 있다 — 그 앞에 달라고 한 글이 「열림」으로 와도 초안을 지우지 않는다(여기서 답한 장으로 바꾼 것을 서버 말로 읽지 않는다)."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _drive(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk), p = await card(ctx); await pick(p, 0, 'opt', 2); await p.fill(TA, '안 닿은 답'); await stored(p, `Object.values(v)[0].text === '안 닿은 답'`);
      await p.waitForTimeout(100); await p.click('[data-dc-go]'); await p.waitForSelector('[data-dc-undo]');
      let free; const gate = new Promise((r) => { free = r; }), asked = p.waitForRequest(/talk\/deccard/);
      await p.route(/talk\/deccard/, async (r) => { const a = await r.fetch(); await gate; await r.fulfill({ response: a }); });
      await p.evaluate(() => { location.hash = '#dec'; }); await asked; await p.waitForTimeout(100);
      await p.evaluate(() => { navigator.sendBeacon = () => true; window.dispatchEvent(new Event('submit')); });
      const come = p.waitForResponse(/talk\/deccard/); free(); await come; await p.waitForTimeout(400); out.kept = Object.values(await kept(p)).map((d) => d.text);
    """)
    assert got == {"kept": ["안 닿은 답"]}


@needs_browser
def test_send_page_also_warns_once_about_an_unread_file(con, tmp_path):
    """「보낼 답」에서도 첫 누름은 알리기만 한다. 유예 중에 화면을 떠나도(beacon) 못 보낸 파일은 이 기기에 남는다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘", "나 정하기 — 1) 하나 2) 둘")
    got = _drive(tmp_path, con, iid, ids, _HOLD + r"""
      const ctx = await b.newContext(SIZES.phone), p = await card(ctx); await attach(p, 'a.png'); await stored(p, '!!(Object.values(v)[0] || {}).pic'); await pick(p, 0, 'opt', 2);
      await stored(p, '!!(Object.values(v)[0] || {}).sel'); await p.close(); const free = await hold(ctx), q = await card(ctx, 1); await pick(q, 1, 'opt', 1);
      await q.waitForSelector('[data-dc-sendall]:visible', { timeout: 3000 }).catch(() => q.click('[data-dc-sum]')); await q.waitForFunction(() => /읽지 못했다/.test(document.querySelector('[data-dc-rv]').textContent));
      await q.waitForTimeout(700); await q.click('[data-dc-sendall]'); await q.waitForTimeout(700); out.once = [await q.locator('.dc-out').count(), /한 번 더 누르면/.test(await q.locator('[data-dc-rv]').innerText())];
      await q.click('[data-dc-sendall]'); await q.waitForSelector('[data-dc-undo]'); await free(); await q.waitForTimeout(300); await q.goto(BASE + '/inbox'); await q.waitForTimeout(600);
      await q.goto(`${BASE}/issues/${IID}/talk`); await q.waitForFunction(() => window.wdKeep); await q.waitForTimeout(500); out.pics = await pics(q); out.kept = Object.keys(await kept(q)); out.card = await q.locator('#deccard').count();
    """)
    assert got == {"once": [0, True], "pics": {str(ids[0]): ["a.png"]}, "kept": [str(ids[0])], "card": 0}


# ── 브라우저 — 행 판과 시트의 리뷰가 찾은 자리(이슈 #20683 4b 수리) ──

DFLT = "가 정하기 — 1) 하나 2) 둘 · 기본값(답 없으면): 2 · 까닭"
_BODY = r"""
      /* 보내기를 막고 나가려던 본문을 준다 — 여러 요청이면 다 모은다. 파일은 이름만. 칸 이름의 `d<번호>_` 는 뗀다(하나짜리 길은 접두가 없다) */
      const bodies = async (p, act, n = 1) => { const got = []; await p.route(/\/decisions\/(answers|accept-proposals|\d+\/answer)$/, async (r) => {
          const q = r.request(), raw = (q.postDataBuffer() || Buffer.from('')).toString('utf8'), u = new URL(q.url()).pathname.match(/decisions\/(.*)$/)[1];
          const kv = /multipart/.test(q.headers()['content-type'] || '') ? [...raw.matchAll(/name="([^"]+)"(?:; filename="([^"]*)")?\r\n(?:Content-Type:[^\r]*\r\n)?\r\n([^]*?)\r\n--/g)].map((m) => [m[1], m[2] || m[3]]) : [...new URLSearchParams(raw)];
          got.push([u, ...kv.filter(([k]) => !['token', 'back', 'iback'].includes(k))]); await r.abort(); });
        await act(); for (let i = 0; i < 160 && got.length < n; i++) await p.waitForTimeout(50); return got; };
"""


def _bare(body):
    """요청 하나 → {결정: [[칸, 값]…]} — 어느 길로 갔든 같은 꼴."""
    out, url, did = {}, body[0], ""
    if url.endswith("/answer"):
        return {url.split("/")[0]: [list(kv) for kv in body[1:]]}
    for k, v in body[1:]:
        if k == "d":
            did = v
            out[did] = []
        else:
            out[did].append([k.removeprefix(f"d{did}_"), v])
    return out


@needs_browser
def test_text_only_never_sends_the_default_it_was_never_asked_about(con, tmp_path):
    """시트에서 글만 쓰고 닫았고 그새 결정이 하나 더 생겨 목록이 갈렸다 — 다시 연 시트는 아무 보기도 고르지 않았고, 나가는 것은 그 글뿐이다."""
    iid, ids = _seed(DFLT)
    _later(tmp_path, iid)
    got = _board(tmp_path, con, iid, ids, (_ASK + _BODY + r"""
      const k = 'phone', ctx = await b.newContext(SIZES.phone), p = await board(ctx, k); out.pre = (await bst(p, k)).picks;
      await bnote(p, k, 0, '글만 썼다'); await stored(p, `Object.values(v)[0].text === '글만 썼다'`); out.kept = Object.values(await kept(p)).map((d) => [d.sel, d.mode, d.touched]);
      await p.evaluate(() => window.esqSheet.close()); await p.waitForTimeout(500);
      const did = await born(); D.push(+did); await p.evaluate(() => window._wfRefresh());
      await p.waitForFunction(([s, d]) => !!document.querySelector(`${s} fieldset.dp-d[data-did="${d}"]`), [ROW, did], { timeout: 15000 });
      out.row = (await p.evaluate(forms, ROW))[0]; await openBoard(p, k); out.st = await bst(p, k); out.go = [await go(p, k).innerText(), await go(p, k).isDisabled()];
      out.sent = await bodies(p, async () => { await go(p, k).click(); await p.waitForTimeout(800); await p.evaluate((s) => document.querySelector(s + ' [data-dp-go]').click(), ROW); });
    """).replace("__M__", str(tmp_path / "m")))
    assert got["pre"] == ["opt=2"] and got["kept"] == [[None, "", False]]
    assert got["row"]["picks"] == got["st"]["picks"] == [] and got["st"]["text"] == ["글만 썼다", ""], got
    assert "보낼 답 1건" in got["st"]["send"] and "글만 썼다" in got["st"]["send"] and got["go"] == ["답하기 (결정 2 중 1)", False], got
    assert [_bare(x) for x in got["sent"]] == [{str(ids[0]): [["text", "글만 썼다"]]}]


# 초안의 꼴 — (결정 글, 초안). `sel` 의 null 은 아무도 안 만졌다, {} 는 사람이 비웠다
_OPT2 = "%s 정하기 — 1) 하나 2) 둘"
_SHAPES = [
    (_OPT2, {"sel": {"opt": "1"}, "touched": True}),
    (_OPT2, {"sel": {"opt": "2"}, "touched": True, "text": "고르고 쓴 글"}),
    (_OPT2, {"sel": {"opt": "2"}, "touched": False, "fill": {"opt": 1}, "text": "제안으로 채우고 쓴 글"}),
    (_OPT2, {"sel": {"opt": "2"}, "touched": False, "fill": {"opt": 1}}),
    (_OPT2, {"sel": {"opt": "2"}, "touched": True, "mode": "free", "text": "보기 대신 쓴 글"}),
    (_OPT2, {"sel": {"opt": "2"}, "touched": False, "mode": "attach", "text": "덧붙임을 누르고 쓴 글"}),
    (_OPT2, {"sel": None, "touched": False, "text": "글만"}),
    (_OPT2, {"sel": {}, "touched": True, "text": "비우고 쓴 글"}),
    ("%s 옮길 때 — 1) 언제: A 밤에 / B 낮에 · 2) 누가: A 세션이 / B 사람이", {"sel": {"b0": "1"}, "touched": True, "text": "덜 고르고 쓴 글"}),
    ("%s 옮길 때 — 1) 언제: A 밤에 / B 낮에 · 2) 누가: A 세션이 / B 사람이", {"sel": {"b0": "1", "b1": "0"}, "touched": True, "text": "다 고르고 쓴 글"}),
    ("%s 옮길 때 — 1) 언제: A 밤에 / B 낮에 · 2) 누가: A 세션이 / B 사람이", {"sel": {"b0": "1"}, "touched": True}),
    ("%s 는 어떻게 부르나", {"sel": None, "touched": False, "text": "자유로운 글"}),
]


@needs_browser
def test_every_screen_sends_the_same_body_for_every_shape_of_draft(con, tmp_path):
    """같은 초안이면 대화 카드, 행 판, 결정 화면이 같은 본문을 낸다 — 결정이 여럿일 때 초안의 모든 꼴을 한 번에 견준다."""
    iid, ids = _seed(*[t % chr(0xAC00 + 28 * i) for i, (t, _d) in enumerate(_SHAPES)])
    drafts = {str(i): d for i, (_t, d) in zip(ids, _SHAPES)}
    got = _board(tmp_path, con, iid, ids, _DECS + _BODY + "const G = " + json.dumps(drafts) + r""";
      const fresh = async (o) => { const ctx = await b.newContext(o), w = await ctx.newPage(); await w.goto(`${BASE}/decisions?f=all`);
        await w.evaluate(([i, G]) => Object.keys(G).forEach((d) => window.esqDecSend.draft.save(i, d, G[d])), [String(IID), G]); await w.close(); return ctx; };
      { const p = await card(await fresh(SIZES.desk)); await p.click('[data-dc-sum]'); await p.waitForSelector('[data-dc-sendall]:visible'); await p.waitForTimeout(700);
        out.card = await bodies(p, async () => { await p.click('[data-dc-sendall]'); await p.waitForSelector('[data-dc-now]'); await p.waitForTimeout(700); await p.click('[data-dc-now]'); }); }
      for (const k of ['desk', 'phone']) { const p = await board(await fresh(SIZES[k]), k); await p.waitForTimeout(300); const r = out[k] = { send: (await bst(p, k)).send };
        r.kept = await kept(p); r.sent = await bodies(p, async () => { await go(p, k).evaluate((x) => x.click()); await p.waitForTimeout(800); await p.evaluate((s) => document.querySelector(s + ' [data-dp-go]').click(), ROW); }); }
      /* 결정 화면은 단추가 갈래다 — 「고르던 보기」의 단추, 다 고른 묶음의 단추, 글이면 「이 글로 답」. 덜 고른 묶음은 낼 것이 없다 */
      const HOW = ['pick', 'pick', 'free', 'pick', 'free', 'pick', 'free', 'free', 'free', 'bund', '', 'free'], BTN = { pick: ' .ch:has(.dtag.pick) button[name=opt]', free: ' .dfree button', bund: ' .bund button' };
      { const ctx = await fresh(SIZES.desk); out.page = []; for (let i = 0; i < D.length; i++) { if (!HOW[i]) continue; const p = await decs(ctx); await reveal(p); out.page.push(...await bodies(p, () => p.click(ROWD(i) + BTN[HOW[i]]))); await p.close(); } }
    """)
    want, = [_bare(x) for x in got["card"]]
    assert want[str(ids[2])] == [["text", "제안으로 채우고 쓴 글"]] and want[str(ids[8])] == [["text", "덜 고르고 쓴 글"]] and str(ids[10]) not in want
    page = {d: b for x in got["page"] for d, b in _bare(x).items()}
    assert page == want, (page, want)
    for k in ("desk", "phone"):
        mine, = [_bare(x) for x in got[k]["sent"]]
        assert mine == want, (k, mine, want)
        assert "보낼 답 11건" in got[k]["send"] and "제안으로 채우고 쓴 글" in got[k]["send"], (k, got[k]["send"])
        assert {d: g["mode"] for d, g in got[k]["kept"].items()} == {d: g.get("mode", "") for d, g in drafts.items()}, k      # 사람이 누른 갈래만 적혀 있다


@needs_browser
def test_untouched_default_with_text_and_file_is_one_answer_everywhere(con, tmp_path):
    """하나뿐인 결정의 미리 켜진 제안에 글을 쓰고 파일을 붙였다 — 판, 다시 연 판, 대화 카드가 모두 글과 파일만 낸다. 갈래는 적지 않는다."""
    iid, ids = _seed(DFLT)
    got = _board(tmp_path, con, iid, ids, _BODY + r"""
      const n = (p, s) => p.waitForFunction((s) => document.querySelectorAll(s).length === 1, s, { timeout: 8000 });
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), p = await board(ctx, k), r = out[k] = {}; await bnote(p, k, 0, '판의 글'); r.text = [(await bst(p, k)).send, await go(p, k).innerText()];
        await p.locator(BOX[k] + ' form.dp input[type=file]').last().setInputFiles({ name: 'a.png', mimeType: 'image/png', buffer: PNG }); await stored(p, '!!Object.values(v)[0].pic');
        r.mode = Object.values(await kept(p))[0].mode; r.first = await bodies(p, () => go(p, k).click());
        const w = await board(ctx, k); await n(w, BOX[k] + ' form.dp [data-dp-tiles]>*'); r.again = await bodies(w, () => go(w, k).click());
        const c = await card(ctx); await n(c, '#deccard [data-dc-tiles]>*'); await c.waitForTimeout(700); r.card = await bodies(c, () => c.click('[data-dc-go]'));
        /* 이미 켜진 보기를 사람이 눌렀다 — 그것도 고른 것이다 */
        const q = await board(ctx, k); await n(q, BOX[k] + ' form.dp [data-dp-tiles]>*'); await bpick(q, k, 0, 'opt', 2); r.picked = await bodies(q, () => go(q, k).click()); await ctx.close();
      }
    """)
    for k in ("desk", "phone"):
        r, only = got[k], {str(ids[0]): [["text", "판의 글"], ["img", "a.png"]]}
        assert "판의 글" in r["text"][0] and r["text"][1] == "글·파일로 답하기" and r["mode"] == "", (k, r)
        assert [_bare(x) for x in r["first"]] == [_bare(x) for x in r["again"]] == [_bare(x) for x in r["card"]] == [only], (k, r)
        assert [_bare(x) for x in r["picked"]] == [{str(ids[0]): [["opt", "2"], ["text", "판의 글"], ["img", "a.png"]]}], (k, r)


@needs_browser
def test_every_decision_in_a_running_upload_is_locked(con, tmp_path):
    """파일 답 둘을 차례로 올리는 동안 둘째 답도 잠긴다 — 첫째가 실패하면 풀리고, 그때 고친 것이 나간다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘", "나 정하기 — 1) 하나 2) 둘")
    got = _board(tmp_path, con, iid, ids, _BODY + r"""
      const k = 'desk', ctx = await b.newContext(SIZES.desk), p = await board(ctx, k), box = (i) => `${BOX[k]} fieldset.dp-d[data-did="${D[i]}"]`;
      for (const i of [0, 1]) { await bpick(p, k, i, 'opt', 1); await p.locator(box(i) + ' input[type=file]').last().setInputFiles({ name: i + '.png', mimeType: 'image/png', buffer: PNG }); }
      await bnote(p, k, 1, '처음 글'); await stored(p, `Object.values(v).filter((d) => d.pic).length === 2`);
      let free, seen; const gate = new Promise((r) => { free = r; }), hit = new Promise((r) => { seen = r; });
      await p.route(new RegExp(`/decisions/${D[0]}/answer$`), async (r) => { seen(); await gate; await r.fulfill({ status: 500, body: '고장' }); }, { times: 1 });
      const look = () => p.evaluate(([f, n]) => { const x = document.querySelector(f), t = document.querySelector(n); return [!!x.closest('[inert]') || x.inert, t.readOnly, [...x.querySelectorAll('input[type=file]')].every((y) => y.disabled)]; }, [box(1), NOTE(k, 1)]);
      out.before = await look(); await go(p, k).click(); await hit; out.during = await look();
      await p.locator(box(1) + ' input[value="2"]').click({ timeout: 700, force: true }).catch(() => {}); await p.focus(NOTE(k, 1)).catch(() => {}); await p.keyboard.type('더'); out.held = [(await bst(p, k)).picks, (await bst(p, k)).text];
      free(); await p.waitForFunction((s) => !document.querySelector(s).inert, box(1), { timeout: 8000 }); out.after = await look();
      await bpick(p, k, 1, 'opt', 2); await bnote(p, k, 1, '고친 글'); const n = p.waitForResponse((r) => r.url().endsWith(`/decisions/${D[1]}/answer`) && r.request().method() === 'POST');
      await go(p, k).click(); await n; await p.waitForTimeout(300);
    """)
    assert got["before"] == got["after"] == [False, False, False] and got["during"] == [True, True, True], got
    assert got["held"] == [["opt=1", "opt=1"], ["", "처음 글"]]
    x, y = _rows(ids)
    assert x["state"] == y["state"] == "answered" and y["answer_opt"] == 2 and "고친 글" in y["answer"]


# ── 브라우저 — 누른 판이 보여 준 것만 나간다(이슈 #20683 4b 수리 2회차) ──

def _meanwhile(tmp_path, *acts):
    """브라우저가 `a0.go`, `a1.go` … 를 남길 때마다 차례대로 다른 곳에서 한 일(`acts`)을 하고 `a0.did` … 로 알리는 실."""
    def run():
        for i, act in enumerate(acts):
            for _ in range(3000):
                if (tmp_path / f"a{i}.go").exists():
                    break
                time.sleep(.05)
            act()
            (tmp_path / f"a{i}.did").write_text("1")
    threading.Thread(target=run, daemon=True).start()


def _park(did):
    c = tracker.connect()
    try:
        tracker.defer_decision(c, did, True)
        c.commit()
    finally:
        c.close()


_ELSE = r"""
      const fs = await import('node:fs'); let nth = 0;
      /* 다른 곳에서 한 일을 끝내고 목록을 다시 받는다 — ok: 숨은 원본이 이 꼴이 될 때까지 */
      const elsewhere = async (p, ok) => { const M = '__M__' + nth++; fs.writeFileSync(M + '.go', '1'); while (!fs.existsSync(M + '.did')) await new Promise((r) => setTimeout(r, 50));
        await p.evaluate(() => window._wfRefresh()); await p.waitForFunction(([s, ok]) => { const f = document.querySelector(s + ' form.dp'), g = {};
          if (!f) return false; for (const x of f.querySelectorAll('fieldset.dp-d')) g[x.dataset.did] = x.hasAttribute('data-parked') ? 'parked' : 'open'; return new Function('g', 'D', 'return ' + ok)(g, window.__D); }, [ROW, ok], { timeout: 15000 });
        await p.waitForTimeout(700); };
      const ids = (p) => p.evaluate((d) => { window.__D = d; }, D);
      const look = async (p, k) => ({ send: (await bst(p, k)).send, go: await go(p, k).innerText(), off: await go(p, k).isDisabled() });
      /* 사람이 누르고, 유예를 기다리지 않게 한 번 더 누른다(토스트의 「지금 보내기」) */
      const press = async (p, k) => { await go(p, k).evaluate((x) => x.click()); await p.waitForTimeout(800); out.toast = await p.evaluate(() => (document.querySelector('.nx-toast span') || {}).textContent || '');
        const n = p.locator('.nx-toast [data-now]'); if (await n.count()) await n.click(); };
"""
_TWO = ("가 정하기 — 1) 하나 2) 둘 · 기본값(답 없으면): 2 · 까닭", "나 정하기 — 1) 하나 2) 둘 · 기본값(답 없으면): 2 · 까닭")


@needs_browser
@pytest.mark.parametrize("k", ["phone", "desk"])
def test_only_what_the_pressed_panel_showed_goes(con, tmp_path, k):
    """둘 가운데 하나만 골랐고, 그새 그 결정이 밀려나 목록이 다시 왔다. 숨은 원본은 남은 하나의 제안을 미리 켠 꼴이 되지만 나가는 것은
    판이 「보낼 답 1건」으로 보인 그 답뿐이다. 단추도 판의 상태를 말한다."""
    iid, ids = _seed(*_TWO)
    _meanwhile(tmp_path, lambda: _park(ids[1]))
    got = _board(tmp_path, con, iid, ids, (_BODY + _ELSE + r"""
      const k = '__K__', ctx = await b.newContext(SIZES[k]), p = await board(ctx, k); await ids(p); await bpick(p, k, 1, 'opt', 1); out.before = await look(p, k);
      await elsewhere(p, `g[D[1]] === 'parked'`); out.after = await look(p, k); out.hidden = (await p.evaluate(forms, ROW))[0].picks;
      out.sent = await bodies(p, () => press(p, k));
    """).replace("__M__", str(tmp_path / "a")).replace("__K__", k))
    assert got["before"] == got["after"] and got["after"]["send"] == "보낼 답 1건 나 정하기: 하나 안 보내는 결정 — 가 정하기", got
    assert (got["after"]["go"], got["after"]["off"]) == ("답하기 (결정 2 중 1)", False), got
    assert [_bare(x) for x in got["sent"]] == [{str(ids[1]): [["opt", "1"]]}], got


@needs_browser
@pytest.mark.parametrize("k", ["phone", "desk"])
def test_untouched_panel_never_sends_a_default_it_did_not_show(con, tmp_path, k):
    """아무것도 안 골랐고 결정 하나가 다른 곳에서 답해져 목록이 다시 왔다 — 판은 「보낼 답 0건」이고 단추가 잠긴 채며, 눌러도 아무것도 안 나간다."""
    iid, ids = _seed(*_TWO)
    _meanwhile(tmp_path, lambda: _answer(ids[0]))
    got = _board(tmp_path, con, iid, ids, (_BODY + _ELSE + r"""
      const k = '__K__', ctx = await b.newContext(SIZES[k]), p = await board(ctx, k); await ids(p); out.before = await look(p, k);
      await elsewhere(p, `!g[D[0]]`); out.after = await look(p, k); out.hidden = (await p.evaluate(forms, ROW))[0].picks;
      out.sent = await bodies(p, () => press(p, k), 0); await p.waitForTimeout(300);
    """).replace("__M__", str(tmp_path / "a")).replace("__K__", k))
    assert "보낼 답 0건" in got["before"]["send"] and got["before"]["off"] and got["hidden"] == ["opt=2"], got
    assert got["after"]["send"] == "보낼 답 0건 안 보내는 결정 — 나 정하기 다른 곳에서 답했다 — 가 정하기" and got["after"]["off"] and got["sent"] == [], got


@needs_browser
@pytest.mark.parametrize("k", ["phone", "desk"])
def test_answered_elsewhere_is_left_out_and_said(con, tmp_path, k):
    """둘 다 골랐는데 하나가 다른 곳에서 답해졌다 — 그 결정만 빠지고, 빠졌다고 말한다."""
    iid, ids = _seed(*_TWO)
    _meanwhile(tmp_path, lambda: _answer(ids[0]))
    got = _board(tmp_path, con, iid, ids, (_BODY + _ELSE + r"""
      const k = '__K__', ctx = await b.newContext(SIZES[k]), p = await board(ctx, k); await ids(p); await bpick(p, k, 0, 'opt', 1); await bpick(p, k, 1, 'opt', 1);
      await elsewhere(p, `!g[D[0]]`); out.shown = await look(p, k);
      /* 그래도 그 결정을 다시 고르면 — 판에 남아 있다 — 나가지 않는다 */
      await bpick(p, k, 0, 'opt', 2); out.again = await look(p, k);
      out.sent = await bodies(p, () => press(p, k));
      out.over = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    """).replace("__M__", str(tmp_path / "a")).replace("__K__", k))
    assert [_bare(x) for x in got["sent"]] == [{str(ids[1]): [["opt", "1"]]}], got
    want = {"send": "보낼 답 1건 나 정하기: 하나 안 보내는 결정 없음 다른 곳에서 답했다 — 가 정하기", "go": "고른 대로 답하기", "off": False}
    assert got["shown"] == got["again"] == want, got
    assert "가 정하기」는 다른 곳에서 답했다" in got["toast"] and got["over"] <= 0, got


@needs_browser
def test_server_refusal_stays_on_screen_and_the_first_answer_wins(con, tmp_path):
    """다른 곳에서 답한 것을 목록이 아직 모른다 — 서버가 그 결정만 거절하고, 거절했다는 글이 화면에 남는다. 먼저 온 답은 그대로다."""
    iid, ids = _seed(*_TWO)
    _meanwhile(tmp_path, lambda: _answer(ids[0], 2))
    got = _board(tmp_path, con, iid, ids, (_BODY + _ELSE + r"""
      const k = 'phone', ctx = await b.newContext(SIZES.phone), p = await board(ctx, k); await bpick(p, k, 0, 'opt', 1); await bpick(p, k, 1, 'opt', 1);
      fs.writeFileSync('__M__0.go', '1'); while (!fs.existsSync('__M__0.did')) await p.waitForTimeout(50);
      const done = p.waitForResponse((r) => r.request().method() === 'POST' && /decisions\/answers$/.test(r.url())); await press(p, k); await done; await p.waitForTimeout(1500);
      out.said = await p.evaluate(() => (document.querySelector('.nx-toast span') || {}).textContent || '');
    """).replace("__M__", str(tmp_path / "a")))
    x, y = _rows(ids)
    assert "받지 않은 답이 있다" in got["said"], got
    assert (x["answer"], x["answer_opt"]) == ("다른 곳에서", 2) and (y["state"], y["answer_opt"]) == ("answered", 1)


@needs_browser
@pytest.mark.parametrize("k", ["phone", "desk"])
def test_rest_after_the_files_is_what_was_shown_at_the_press(con, tmp_path, k):
    """파일 답 하나와 고른 답 하나를 함께 눌렀다. 파일이 올라가는 동안 나머지도 잠기고, 목록이 바뀌어도 그 뒤에 나가는 것은 누른 때 보인 답뿐이다 —
    안 고른 셋째의 제안이 따라 나가지 않는다."""
    iid, ids = _seed(*_TWO, "다 정하기 — 1) 하나 2) 둘 · 기본값(답 없으면): 2 · 까닭")
    _meanwhile(tmp_path, lambda: (_answer(ids[0]), _park(ids[2])))
    got = _board(tmp_path, con, iid, ids, (_BODY + _ELSE + r"""
      const k = '__K__', ctx = await b.newContext(SIZES[k]), p = await board(ctx, k), box = (i) => `${BOX[k]} fieldset.dp-d[data-did="${D[i]}"]`; await ids(p);
      await bpick(p, k, 0, 'opt', 1); await p.locator(box(0) + ' input[type=file]').last().setInputFiles({ name: 'a.png', mimeType: 'image/png', buffer: PNG }); await bpick(p, k, 2, 'opt', 1); await stored(p, `Object.values(v).some((d) => d.pic)`);
      out.shown = (await bst(p, k)).send; let free, seen; const gate = new Promise((r) => { free = r; }), hit = new Promise((r) => { seen = r; }); out.sent = [];
      await p.route(/\/decisions\/answers$/, async (r) => { out.sent.push(['answers', ...[...new URLSearchParams(r.request().postData())].filter(([n]) => n !== 'token' && n !== 'back')]); await r.abort(); });
      await p.route(new RegExp(`/decisions/${D[0]}/answer$`), async (r) => { seen(); await gate; await r.continue(); });
      await go(p, k).evaluate((x) => x.click()); await hit; out.lock = await p.evaluate((s) => !!document.querySelector(s).inert, box(2));
      await elsewhere(p, `!g[D[0]] && g[D[2]] === 'parked'`); free();
      const n = p.locator('.nx-toast [data-now]'); await n.waitFor({ timeout: 8000 }).catch(() => {}); await p.waitForTimeout(800); if (await n.count()) await n.click();
      for (let i = 0; i < 100 && !out.sent.length; i++) await p.waitForTimeout(50); await p.waitForTimeout(300);
    """).replace("__M__", str(tmp_path / "a")).replace("__K__", k))
    assert "보낼 답 2건" in got["shown"] and "안 보내는 결정 — 나 정하기" in got["shown"] and got["lock"] is True, got
    assert [_bare(x) for x in got["sent"]] == [{str(ids[2]): [["opt", "1"]]}], got

# ── 브라우저 — 유예 중에 다시 연 판(이슈 #20683 4b 수리 3회차) ──

_AGAIN = r"""
      const k = '__K__', ctx = await b.newContext(SIZES[k]), p = await board(ctx, k); await ids(p);
      /* 답을 막지 않고 본문만 적는다. 10초 유예가 시험 도중 끝나지 않게 그 시계만 늘린다 */
      out.sent = []; p.on('request', (q) => { if (q.method() === 'POST' && /\/decisions\/answers$/.test(q.url())) out.sent.push(['answers', ...[...new URLSearchParams(q.postData())].filter(([n]) => n !== 'token' && n !== 'back')]); });
      await p.evaluate(() => { window.esqSwipe.T.undo = 90000; });
      const tap = () => go(p, k).evaluate((x) => x.click());
      /* 판을 다시 연다 — 폰은 시트를, 데스크톱은 다른 이슈로 갔다가 돌아온다(판을 새로 받는다) */
      const reopen = async () => { if (k === 'desk') { await p.locator('[data-key="issue-__OTHER__"] [data-nav-main]').first().evaluate((x) => x.click()); await p.waitForFunction((s) => !document.querySelector(s + ' form.dp'), BOX[k], { timeout: 8000 }); } await openBoard(p, k); await p.waitForTimeout(300); };
      /* 누르고, 다른 곳에서 한 일이 목록에 온 뒤, 그 판을 다시 연다 */
      const again = async (ok) => { await tap(); await p.waitForTimeout(800); await elsewhere(p, ok); await reopen(); };
      /* 「지금 보내기」를 누르고 서버가 받을 때까지, 그 뒤의 알림 글 */
      const now = async () => { const r = p.waitForResponse((q) => q.request().method() === 'POST' && /decisions\/answers$/.test(q.url())); await tap(); await r;
        await p.waitForFunction(() => /답을 보냈다|받지 않은|못 보냈다/.test((document.querySelector('.nx-toast span') || {}).textContent || ''), null, { timeout: 8000 });
        return p.evaluate(() => document.querySelector('.nx-toast span').textContent); };
"""


def _plain(waiting=None):
    """결정이 없는 다른 이슈 하나. waiting: 답하면 세션이 이어 뜨는 꼬리표를 달 이슈."""
    c = tracker.connect()
    try:
        if waiting:
            tracker.update(c, waiting, tags=tracker.WAIT_DECISION_TAG)
        iid = tracker.create(c, "다른 이슈", size="S")
        c.commit()
        return iid
    finally:
        c.close()


@needs_browser
@pytest.mark.parametrize("k", ["phone", "desk"])
def test_panel_opened_again_while_waiting_shows_only_what_waits(con, tmp_path, k):
    """「나」만 보냈고 유예 중에 그 결정이 밀려나 목록이 다시 왔다. 다시 연 판은 「가」의 미리 켠 제안을 보낼 답으로 세지 않는다."""
    iid, ids = _seed(*_TWO)
    other = _plain()
    _meanwhile(tmp_path, lambda: _park(ids[1]))
    got = _board(tmp_path, con, iid, ids, (_BODY + _ELSE + _AGAIN + r"""
      await bpick(p, k, 1, 'opt', 1); await again(`g[D[1]] === 'parked'`); out.shown = await look(p, k); out.said = await now();
    """).replace("__M__", str(tmp_path / "a")).replace("__K__", k).replace("__OTHER__", str(other)))
    assert got["shown"] == {"send": "보낼 답 1건 나 정하기: 하나 안 보내는 결정 — 가 정하기", "go": "지금 보내기", "off": False}, got
    assert [_bare(x) for x in got["sent"]] == [{str(ids[1]): [["opt", "1"]]}], got
    assert "답을 보냈다" in got["said"] and "이어 뜬다" not in got["said"], got
    assert [x["state"] for x in _rows(ids)] == ["open", "answered"]


@needs_browser
@pytest.mark.parametrize("k", ["phone", "desk"])
def test_waiting_answer_stays_on_the_line_when_its_decision_left_the_list(con, tmp_path, k):
    """「가」를 보냈고 유예 중에 그 결정이 다른 곳에서 답해졌다 — 새 판에는 「나」만 있지만, 나가는 것은 「가」라고 말한다. 되돌리면 그 판의 줄로 돌아온다."""
    iid, ids = _seed(*_TWO)
    other = _plain()
    _meanwhile(tmp_path, lambda: _answer(ids[0]))
    got = _board(tmp_path, con, iid, ids, (_BODY + _ELSE + _AGAIN + r"""
      await bpick(p, k, 0, 'opt', 1); await again(`!g[D[0]]`); out.shown = await look(p, k);
      await p.locator('.nx-toast button:not([data-now])').first().evaluate((x) => x.click()); await p.waitForTimeout(300); out.back = await look(p, k);
    """).replace("__M__", str(tmp_path / "a")).replace("__K__", k).replace("__OTHER__", str(other)))
    assert got["shown"] == {"send": "보낼 답 1건 가 정하기: 하나 안 보내는 결정 — 나 정하기", "go": "지금 보내기", "off": False}, got
    assert "가 정하기: 하나" not in got["back"]["send"] and got["back"]["go"] != "지금 보내기" and got["sent"] == [], got


@needs_browser
@pytest.mark.parametrize("k", ["phone", "desk"])
@pytest.mark.parametrize("more", [True, False])
def test_session_is_not_said_to_wake_while_a_new_decision_is_open(con, tmp_path, k, more):
    """판의 결정에 모두 답했어도 유예 중에 결정이 더 생겼으면 세션은 안 뜬다 — 그렇게 말하지 않는다. 안 생겼으면 전처럼 말한다."""
    iid, ids = _seed(*_TWO)
    other = _plain(iid)
    if more:
        _later(tmp_path, iid, "다 정하기 — 1) 하나 2) 둘")
    got = _board(tmp_path, con, iid, ids, (_BODY + _ELSE + _AGAIN + r"""
      await bpick(p, k, 0, 'opt', 1); await bpick(p, k, 1, 'opt', 1); out.word = await p.evaluate((s) => document.querySelector(s + ' form.dp').dataset.word, BOX[k]);
      if (__MORE__) { await tap(); await p.waitForTimeout(800); fs.writeFileSync('__N__.go', '1'); while (!fs.existsSync('__N__.did')) await p.waitForTimeout(50);
        await p.evaluate(() => window._wfRefresh()); await p.waitForFunction((s) => document.querySelectorAll(s + ' form.dp fieldset.dp-d').length === 3, ROW, { timeout: 15000 });
        await p.waitForTimeout(700); await reopen(); out.said = await now(); }
      else { await tap(); await p.waitForTimeout(800); await reopen(); out.said = await now(); }
    """).replace("__M__", str(tmp_path / "a")).replace("__N__", str(tmp_path / "m")).replace("__MORE__", str(more).lower()).replace("__K__", k).replace("__OTHER__", str(other)))
    assert got["word"] == "답하면 세션이 이어 뜬다" and "답을 보냈다" in got["said"] and ("이어 뜬다" in got["said"]) is not more, got


@needs_browser
@pytest.mark.parametrize("k", ["phone", "desk"])
def test_button_counts_what_the_line_counts_after_a_file_answer(con, tmp_path, k):
    """파일 답 하나가 받아지고 다음 파일 답이 실패했다 — 받아진 결정은 줄에서도 단추에서도 빠진다."""
    iid, ids = _seed(*_TWO, "다 정하기 — 1) 하나 2) 둘 · 기본값(답 없으면): 2 · 까닭")
    got = _board(tmp_path, con, iid, ids, (_BODY + _ELSE + r"""
      const k = '__K__', ctx = await b.newContext(SIZES[k]), p = await board(ctx, k), box = (i) => `${BOX[k]} fieldset.dp-d[data-did="${D[i]}"]`;
      for (const i of [0, 1]) { await bpick(p, k, i, 'opt', 1); await p.locator(box(i) + ' input[type=file]').last().setInputFiles({ name: i + '.png', mimeType: 'image/png', buffer: PNG }); }
      await stored(p, `Object.values(v).filter((d) => d.pic).length === 2`);
      await p.route(new RegExp(`/decisions/${D[1]}/answer$`), (r) => r.fulfill({ status: 500, body: '고장' }));
      await go(p, k).evaluate((x) => x.click()); await p.waitForFunction((s) => /다시 보내기/.test(document.querySelector(s + ' [data-dp-go]').textContent), BOX[k], { timeout: 15000 });
      await p.locator(box(1) + ' [data-dp-x]').first().evaluate((x) => x.click()); await p.waitForTimeout(200); out.shown = await look(p, k);
    """).replace("__M__", str(tmp_path / "a")).replace("__K__", k))
    assert got["shown"] == {"send": "보낼 답 1건 나 정하기: 하나 안 보내는 결정 — 다 정하기", "go": "답하기 (결정 2 중 1)", "off": False}, got


@needs_browser
def test_one_person_in_one_window_is_never_held_back(con, tmp_path):
    """다른 창이 고친 직후의 막이(0.6초)는 이 창에서 한 일에는 서지 않는다 — 글을 치자마자, 보기를 고르자마자 누른 것이 그대로 나간다."""
    iid, ids = _seed(*_TWO)
    got = _board(tmp_path, con, iid, ids, _BODY + _ELSE.replace("__M__", str(tmp_path / "a")) + r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), p = await board(ctx, k); await bnote(p, k, 0, '치자마자'); await bpick(p, k, 0, 'opt', 1); await p.waitForTimeout(30); await bpick(p, k, 1, 'opt', 2); await p.waitForTimeout(30);
        out[k] = await bodies(p, () => press(p, k)); await ctx.close();
      }
    """)
    for k in ("desk", "phone"):
        assert [_bare(x) for x in got[k]] == [{str(ids[0]): [["opt", "1"], ["text", "치자마자"]], str(ids[1]): [["opt", "2"]]}], (k, got[k])


@needs_browser
def test_keys_never_post_the_whole_form(con, tmp_path):
    """글 칸의 Ctrl+Enter 는 셸이 폼을 통째로 내는 키다(web/keys.js `submitForm`). 판의 폼은 보내기 단추가 없어 「보낼 답」도 유예도 거치지 않고
    나갔다 — 그 판의 주 단추를 누른 것과 같아야 한다. 보기 위 Enter 는 아무것도 내지 않는다."""
    iid, ids = _seed(*_TWO)
    got = _board(tmp_path, con, iid, ids, (_BODY + _ELSE).replace("__M__", str(tmp_path / "a")) + r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), p = await board(ctx, k), posts = [], r = out[k] = {}; p.on('request', (q) => { if (q.method() === 'POST' && /\/decisions/.test(q.url())) posts.push(new URL(q.url()).pathname); });
        await bpick(p, k, 1, 'opt', 1); await p.focus(bradio(k, 1, 'opt', 1)); await p.keyboard.press('Enter'); await p.waitForTimeout(500); r.radio = [posts.slice(), await p.locator('.nx-toast').count()];
        await bnote(p, k, 1, '쓴 글'); await p.focus(NOTE(k, 1));
        r.sent = await bodies(p, async () => { await p.keyboard.press('Control+Enter'); await p.waitForTimeout(800); const n = p.locator('.nx-toast [data-now]'); if (await n.count()) await n.click(); });
        r.at = [posts.slice(), new URL(p.url()).pathname]; await ctx.close();
      }
    """)
    for k in ("desk", "phone"):
        r = got[k]
        assert r["radio"] == [[], 0] and r["at"] == [[f"/issues/{iid}/decisions/answers"], "/issues"], (k, r)
        assert [_bare(x) for x in r["sent"]] == [{str(ids[1]): [["opt", "1"], ["text", "쓴 글"]]}], (k, r)


@needs_browser
def test_folds_opened_by_a_draft_do_not_stop_the_list(con, tmp_path):
    """되살린 글과 파일 때문에 저절로 펴진 접이는 데스크톱 목록의 30초 갱신을 멈추지 않는다(이름 없는 접이만 세는 `busy`)."""
    iid, ids = _seed(BUNDLE, OTHER)
    got = _board(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk), c = await card(ctx); await c.fill(TA, '쓰던 글'); await attach(c, 'a.png'); await stored(c, '!!Object.values(v)[0].pic && !!Object.values(v)[0].text'); await c.close();
      const p = await board(ctx, 'desk'); await p.waitForFunction(() => document.querySelectorAll('[data-pane=detail] [data-dp-tiles]>*').length === 1);
      out.open = await p.locator('[data-pane=detail] form.dp details[open]').count(); out.stops = await p.locator('[data-pane=detail] details[open]:not([data-wf-fold]), [data-pane=list] details[open]:not([data-keep-tab])').count();
    """)
    assert got == {"open": 2, "stops": 0}


@needs_browser
def test_panel_that_may_not_draw_the_form_keeps_the_draft(con, tmp_path, monkeypatch):
    """남의 요청처럼 결정이 열려 있는데 판이 폼을 안 그리는 이슈가 있다 — 폼이 없다고 답한 것으로 읽어 초안을 지우지 않는다."""
    import askcopy
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    monkeypatch.setattr(askcopy, "not_to_answer", lambda conn, iids=None: frozenset([iid]))
    got = _board(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk), w = await ctx.newPage(); await w.goto(`${BASE}/decisions?f=all`);
      await w.evaluate(([i, d]) => window.esqDecSend.draft.save(i, d, { sel: null, text: '남을 글' }), [String(IID), D[0]]); await w.waitForTimeout(50);
      const p = await ctx.newPage(); await p.goto(`${BASE}/issues?tab=all`); await p.waitForFunction(() => window.wdKeep); await p.waitForSelector(ROW, { state: 'attached' }); await p.locator(ROW + ' [data-nav-main]').first().evaluate((x) => x.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 })));
      await p.waitForSelector(`[data-pane=detail] [data-panel="${IID}"]`); await p.waitForTimeout(200); out.forms = await p.locator('[data-pane=detail] form.dp').count(); out.kept = Object.values(await kept(p) || {}).map((d) => d.text);
    """)
    assert got == {"forms": 0, "kept": ["남을 글"]}


@needs_browser
def test_restored_panel_says_so_for_each_decision(con, tmp_path):
    """되살린 결정마다 판과 시트에 「이어 쓰는 중 · 때 · 비우기」가 선다. 비우면 그 결정만 비고, 이 화면에서 새로 쓴 결정에는 서지 않는다."""
    iid, ids = _seed(BUNDLE, OTHER)
    got = _board(tmp_path, con, iid, ids, r"""
      const L = (k, i) => `${BOX[k]} fieldset.dp-d[data-did="${D[i]}"] .kp-line`;
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), c = await card(ctx), r = out[k] = {}; await pick(c, 0, 'b0', 1); await c.fill(TA, '쓰던 글'); await attach(c, 'a.png'); await stored(c, '!!Object.values(v)[0].pic && !!Object.values(v)[0].text'); await c.close();
        const p = await board(ctx, k); await p.waitForSelector(L(k, 0)); r.line = await p.locator(L(k, 0)).innerText(); r.n = await p.locator('.kp-line').count();
        r.box = await p.evaluate(([s, bx]) => { const l = document.querySelector(s), x = l.querySelector('button').getBoundingClientRect(), g = l.getBoundingClientRect(), f = document.querySelector(bx).getBoundingClientRect();
          return { tap: Math.round(x.height), in: g.left >= f.left && g.right <= f.right + 1, wide: document.documentElement.scrollWidth - document.documentElement.clientWidth }; }, [L(k, 0), BOX[k] + ' form.dp']);
        if (process.env.DRAFT_SHOT) { await p.screenshot({ path: `${process.env.DRAFT_SHOT}/panel-${k}.png` }); }
        await bpick(p, k, 1, 'opt', 2); await bnote(p, k, 1, '새로 쓴 글'); r.fresh = await p.locator(L(k, 1)).count(); await stored(p, `(Object.values(v)[1] || {}).text === '새로 쓴 글'`);
        await p.locator(L(k, 0) + ' button').click(); await stored(p, 'Object.keys(v).length === 1'); r.gone = await p.locator('.kp-line').count(); r.open = await p.locator(BOX[k] + ' form.dp').count(); r.st = await bst(p, k); r.kept = Object.values(await kept(p)).map((d) => d.text); await ctx.close();
      }
    """)
    for k, tap in (("desk", 32), ("phone", 44)):
        r = got[k]
        assert re.fullmatch(r"이어 쓰는 중 · \d\d-\d\d \d\d:\d\d ·\s*비우기", r["line"]) and r["n"] == 1 and r["fresh"] == 0, (k, r)
        assert r["box"]["tap"] >= tap and r["box"]["in"] and r["box"]["wide"] <= 0, (k, r["box"])
        assert r["gone"] == 0 and r["open"] == 1 and r["st"]["picks"] == ["opt=2"] and r["st"]["text"] == ["", "새로 쓴 글"] and r["st"]["files"] == [] and r["kept"] == ["새로 쓴 글"], (k, r)


@needs_browser
def test_panel_says_an_unread_file_and_keeps_it(con, tmp_path):
    """붙인 파일을 못 읽으면 판이 그렇게 말하고 보내기를 푼다. 파일 없이 나가도 파일은 이 기기에 남는다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _board(tmp_path, con, iid, ids, _HOLD + r"""
      const k = 'phone', ctx = await b.newContext(SIZES.phone), c = await card(ctx); await pick(c, 0, 'opt', 2); await attach(c, 'a.png'); await stored(c, '!!Object.values(v)[0].pic'); await c.close();
      const free = await hold(ctx), p = await board(ctx, k); await bon(p, k, 0, 'opt', 2); await p.waitForFunction((s) => /읽지 못했다/.test(document.querySelector(s + ' form.dp [data-dp-msg]').textContent), BOX[k], { timeout: 8000 });
      out.say = [(await bst(p, k)).send, await go(p, k).isDisabled()]; out.sent = await send(p, k); await free(); await p.waitForTimeout(3000); out.pics = Object.values(await pics(p));
    """)
    assert "못 읽은 파일은 빠진다" in got["say"][0] and got["say"][1] is False
    assert got["sent"] == [["d", str(ids[0])], [f"d{ids[0]}_opt", "2"]] and got["pics"] == [["a.png"]]


_MAKE = r"""
      const make = (q, did) => q.evaluate(([i, d]) => window.esqDecSend.draft.save(i, d, { sel: { opt: '2' }, touched: true, fill: {}, mode: '', text: '새 결정의 글' }), [String(IID), did]);
"""


@needs_browser
def test_late_panel_keeps_a_draft_newer_than_its_list(con, tmp_path):
    """판 조각이 오는 사이 새 결정이 생기고 초안이 섰다 — 그 결정을 모르는 옛 판이 늦게 와도 지우지 않는다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    _later(tmp_path, iid)
    got = _board(tmp_path, con, iid, ids, (_ASK + _MAKE + r"""
      const ctx = await b.newContext(SIZES.desk), q = await ctx.newPage(); await q.goto(`${BASE}/decisions?f=all`);
      const p = await ctx.newPage(); await p.goto(`${BASE}/issues`); await p.waitForFunction(() => window.wdKeep && window.esqSwipe); await p.waitForSelector(ROW, { state: 'attached' });
      let free, had; const gate = new Promise((r) => { free = r; }), asked = new Promise((r) => { had = r; }); await p.route(/\/issues\/\d+\/panel/, async (r) => { const a = await r.fetch(); had(); await gate; await r.fulfill({ response: a }); });
      await p.click(ROW + ' [data-nav-main]'); await asked; const did = await born(); await make(q, did); free(); await p.waitForSelector('[data-pane=detail] form.dp'); await p.waitForTimeout(200);
      out.blocks = await p.locator('[data-pane=detail] fieldset.dp-d').count(); out.kept = Object.entries(await kept(p) || {}).map(([d, g]) => [d === did, g.text]);
    """).replace("__M__", str(tmp_path / "m")))
    assert got == {"blocks": 1, "kept": [[True, "새 결정의 글"]]}


@needs_browser
def test_back_to_an_old_list_keeps_the_new_decisions_draft(con, tmp_path):
    """「뒤로」가 캐시의 옛 목록을 그려도 그 뒤에 생긴 결정의 초안은 남는다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    _later(tmp_path, iid)
    got = _board(tmp_path, con, iid, ids, (_ASK + _MAKE + r"""
      const ctx = await b.newContext(SIZES.phone), p = await ctx.newPage(); await p.goto(`${BASE}/issues`); await p.waitForFunction(() => window.wdKeep); await p.goto(BASE + '/inbox');
      const did = await born(), q = await ctx.newPage(); await q.goto(`${BASE}/decisions?f=all`); await make(q, did);
      await p.goBack(); await p.waitForFunction(() => window.wdKeep); await p.waitForTimeout(1500); out.kept = Object.entries(await kept(p) || {}).map(([d, g]) => [d === did, g.text]);
    """).replace("__M__", str(tmp_path / "m")))
    assert got == {"kept": [[True, "새 결정의 글"]]}


@needs_browser
def test_accepted_log_leaves_and_the_picked_option_stays(con, tmp_path):
    """판의 「기록 쓰기」를 내서 받아지면 그 글은 지워지고, 같은 이슈에서 골라 둔 보기는 남는다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _board(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk), p = await board(ctx, 'desk'); await bpick(p, 'desk', 0, 'opt', 2); await stored(p, 'Object.keys(v).length === 1');
      const log = '[data-pane=detail] [data-pl=log]', at = () => p.evaluate((i) => { const g = window.wdKeep.get('issue-log:' + i); return g && g.v.text; }, IID);
      await p.evaluate((s) => { document.querySelector(s).open = true; }, log); await p.fill(log + ' textarea', '낼 기록'); out.wrote = await at();
      await Promise.all([p.waitForNavigation(), p.click(log + ' button[type=submit]')]); await p.waitForFunction(() => window.wdKeep); await p.waitForTimeout(300); out.after = await at(); out.picks = Object.values(await kept(p)).map((d) => d.sel);
    """)
    assert got == {"wrote": "낼 기록", "after": None, "picks": [{"opt": "2"}]}


# ── 브라우저 — 결정 화면과 이슈 정보 ──

_DECS = r"""
const ROWD = (i) => `.drow[data-did="${D[i]}"]`, FREE = (i) => ROWD(i) + ' .dfree input[name=text]', NT = (i) => ROWD(i) + ' .bund input[name=note]';
/* 결정 화면(「전체」)이나 이슈 정보를 연 탭 */
async function decs(ctx, path = '/decisions?f=all') {
  const p = await ctx.newPage(); p.on('pageerror', (e) => errs.push(e.message));
  await p.goto(BASE + path); await p.waitForFunction(() => window.wdKeep && window.wdFresh && document.readyState === 'complete'); return p;
}
const INFO = `/issues/${IID}`;
const dst = (p, i) => p.evaluate((s) => { const r = document.querySelector(s), v = (q) => { const x = r.querySelector(q); return x ? x.value : null; };
  return { picks: [...r.querySelectorAll('input[type=radio]:checked')].map((x) => x.name + '=' + x.value), note: v('.bund input[name=note]'), free: v('.dfree input[name=text]'),
    mark: [...r.querySelectorAll('.dtag.pick')].map((x) => (x.closest('.ch') || x.closest('form')).querySelector('[name=opt],[data-dfix]').getAttribute(x.closest('.ch') && x.closest('.ch').querySelector('[data-dfix]') ? 'data-dfix' : 'value') + ' ' + x.textContent),
    line: [...r.querySelectorAll('.kp-line')].map((x) => x.textContent), open: !r.querySelector('details.more') || r.querySelector('details.more').open }; }, ROWD(i));
const dpick = (p, i, f, v) => p.locator(`${ROWD(i)} input[type=radio][name="${f}"][value="${v}"]`).evaluate((x) => x.click());
const reveal = (p) => p.evaluate(() => document.querySelectorAll('.drow details.more').forEach((d) => { d.open = true; }));
const marked = (p, i, t) => p.waitForFunction(([s, t]) => [...document.querySelectorAll(s + ' .dtag.pick')].map((x) => (x.closest('.ch') || x.closest('form')).querySelector('[name=opt]').value).join() === t, [ROWD(i), t], { timeout: 8000 });
const bulk = (p) => p.evaluate(() => [document.querySelector('form.bulkf button').textContent, document.querySelector('.bulkm .bx').textContent]);
const nodraft = (p) => p.waitForFunction((k) => !localStorage.getItem(k), KEY, { timeout: 8000 });
/* 누른 답의 본문 — 답이 받아져 화면이 바뀔 때까지 기다린다 */
async function dsend(p, sel) {
  const r = p.waitForRequest((q) => q.method() === 'POST' && /\/decisions\/\d+\/answer$/.test(q.url())), nav = p.waitForEvent('framenavigated');
  await p.locator(sel).click(); const q = await r; await nav; return [...new URLSearchParams(q.postData())].filter(([n]) => !['token', 'back', 'iback'].includes(n));
}
"""
REC = "%s 정하기 — 1) 하나 (권장, 쉽다) 2) 둘 · 기본값(답 없으면): 1"
BREC = "옮길 때 — 1) 언제: A 밤에 (권장) / B 낮에 · 2) 누가: A 세션이 (권장) / B 사람이"
LINE = r"이어 쓰는 중 · \d\d-\d\d \d\d:\d\d · 비우기"


def _decs(tmp_path, con, iid, ids, js):
    return _drive(tmp_path, con, iid, ids, _DECS + js)


@needs_browser
def test_decisions_page_form_uses_same_draft(con, tmp_path):
    """결정 화면에서 고르고 쓴 것이 대화 카드에 있고, 카드에서 고친 것이 떠 있는 결정 화면에 온다. 다시 열어도 있고 한 번에 비워진다."""
    iid, ids = _seed(BUNDLE, OTHER)
    got = _decs(tmp_path, con, iid, ids, r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const ctx = await b.newContext(o), p = await decs(ctx), r = out[k] = {};
        r.first = (await dst(p, 0)).line; await dpick(p, 0, 'b0', 1); await dpick(p, 0, 'b2', 0); await p.fill(NT(0), '띠는 얇게'); await stored(p, `Object.values(v)[0].text === '띠는 얇게'`);
        r.held = await p.evaluate((s) => window.wdKeep.held(document.querySelector(s)), NT(0));
        const q = await card(ctx); r.card = await st(q); await blur(p);
        await q.fill(TA, '띠는 굵게'); await p.waitForFunction(([s]) => document.querySelector(s).value === '띠는 굵게', [NT(0)], { timeout: 8000 });
        const w = await card(ctx, 1); await pick(w, 1, 'opt', 2); await marked(p, 1, '2'); r.live = await dst(p, 1); await p.close();
        const s = await decs(ctx, INFO); r.again = [await dst(s, 0), await dst(s, 1)];
        r.box = await s.evaluate((x) => { const b = document.querySelector(x).getBoundingClientRect(); return b.height; }, ROWD(0) + ' .kp-x');
        r.over = await s.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        if (P.shot) await s.screenshot({ path: `${P.shot}/info-${k}.png`, fullPage: true });
        await s.click(ROWD(0) + ' .kp-x'); await s.click(ROWD(1) + ' .kp-x'); r.wiped = [await kept(s), await dst(s, 0), await dst(s, 1)]; await ctx.close();
      }
    """)
    for k in ("desk", "phone"):
        r = got[k]
        assert r["first"] == [] and r["held"] is True and r["over"] <= 0 and r["box"] >= (44 if k == "phone" else 32), (k, r)
        assert r["card"] == {"picks": ["b0=1", "b2=0"], "text": "띠는 얇게", "files": []}, (k, r)
        assert r["live"]["mark"] == ["2 고르던 보기"] and len(r["live"]["line"]) == 1, (k, r)
        a, b = r["again"]
        # 덧붙인 글은 물음을 다 고르지 않아 「보기 대신」으로 간다 — 카드가 보낼 것과 같다
        assert a["picks"] == ["b0=1", "b2=0"] and sorted([a["note"], a["free"]]) == ["", "띠는 굵게"], (k, r)
        assert b["mark"] == ["2 고르던 보기"] and all(re.fullmatch(LINE, x["line"][0]) for x in (a, b)), (k, r)
        assert r["wiped"][0] is None and [x["line"] for x in r["wiped"][1:]] == [[], []], (k, r)
        assert r["wiped"][1]["picks"] == [] and r["wiped"][1]["note"] == r["wiped"][1]["free"] == "" and r["wiped"][2]["mark"] == [], (k, r)


@needs_browser
def test_bulk_leaves_out_what_was_being_picked_elsewhere(con, tmp_path):
    """다른 화면에서 제안과 다른 보기를 고르던 결정은 「제안대로 n건 보내기」에서 빠지고, 되돌리면 다시 든다. 묶음과 파일도 같다."""
    iid, ids = _seed(REC % "가", REC % "나", BREC)
    got = _decs(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk), p = await decs(ctx, INFO), n = (t) => p.waitForFunction((t) => document.querySelector('form.bulkf button').textContent === t, t, { timeout: 8000 });
      out.all = await bulk(p); const q = await card(ctx); await pick(q, 0, 'opt', 2); await n('제안대로 2건 보내기'); out.one = await bulk(p); out.st = await dst(p, 0);
      const w = await card(ctx, 2); await pick(w, 2, 'b1', 1); await n('제안대로 1건 보내기'); out.two = await bulk(p); await p.waitForTimeout(700); /* 다른 창이 고친 직후의 누름은 0.6초 막이가 삼킨다 */ await pick(q, 0, 'opt', 1); await n('제안대로 2건 보내기');
      const x = await card(ctx, 1); await attach(x, '사진.png'); await n('제안대로 1건 보내기'); out.file = await bulk(p); out.says = await p.locator(ROWD(1) + ' .dfile').textContent();
      const s = await decs(ctx, INFO); out.fresh = await bulk(s);
    """)
    assert got["all"] == ["제안대로 3건 보내기", ""]
    assert got["one"][0] == "제안대로 2건 보내기" and "가 정하기은 고르던 보기가 제안과 달라 빠진다" in got["one"][1]
    assert got["st"]["mark"] == ["2 고르던 보기"] and got["st"]["open"] is True
    assert got["two"][0] == "제안대로 1건 보내기" and "옮길 때" in got["two"][1]
    assert got["file"][0] == "제안대로 1건 보내기" and "나 정하기은 붙인 파일이 있어 빠진다" in got["file"][1] and "붙인 파일" in got["says"]
    assert got["fresh"] == got["file"]


@needs_browser
def test_answer_taken_on_the_page_leaves_no_draft(con, tmp_path):
    """결정 화면에서 낸 답이 받아지면 초안이 없다 — 보기 단추(쓰던 글도 함께 나간다), 묶음, 글, 제안 일괄. 거절되면 남는다."""
    iid, ids = _seed(REC % "가", BREC, "다 정하기 — 1) 하나 2) 둘", REC % "라")
    got = _decs(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk), ph = await b.newContext(SIZES.phone), left = async (p) => Object.keys((await kept(p)) || {}).map((d) => D.indexOf(+d));
      const q = await card(ctx); await pick(q, 0, 'opt', 2); await q.fill(TA, '둘인데 천천히'); await stored(q, `Object.values(v)[0].text === '둘인데 천천히'`); await q.close();
      let p = await decs(ctx, INFO); out.also = await p.locator(ROWD(0) + ' .dalso').first().textContent();
      await p.route(/\/decisions\/\d+\/answer$/, (r) => r.abort()); await p.click(ROWD(0) + ' button[name=opt][value="2"]'); await p.waitForTimeout(400); out.refused = await left(p); await p.unroute(/\/decisions\/\d+\/answer$/);
      out.opt = await dsend(p, ROWD(0) + ' button[name=opt][value="2"]'); await p.waitForLoadState('load'); out.after = await left(p);
      p = await decs(ctx, INFO); await reveal(p); await dpick(p, 1, 'b1', 1); await p.fill(NT(1), '밤에만'); await stored(p, `Object.values(v).some((d) => d.text === '밤에만')`);
      out.bund = await dsend(p, ROWD(1) + ' .bund button'); await p.waitForLoadState('load'); out.after2 = await left(p);
      p = await decs(ph); await p.fill(FREE(2), '둘 다 아니다'); await stored(p, `Object.values(v)[0].text === '둘 다 아니다'`);
      await dsend(p, ROWD(2) + ' .dfree button'); await p.waitForLoadState('load'); out.after3 = await left(p);
      p = await decs(ctx, INFO); await p.evaluate(([i, d]) => window.esqDecSend.draft.save(i, d, { sel: { opt: '1' }, touched: true, fill: {}, mode: '', text: '' }), [IID, D[3]]); out.before4 = await left(p);
      await p.reload(); await p.waitForFunction(() => window.wdFresh && document.readyState === 'complete'); await p.click('form.bulkf button'); await p.waitForTimeout(700); const nav = p.waitForNavigation(); await p.click('[data-now]'); await nav; out.after4 = await left(p);
    """)
    assert "함께 나간다" in got["also"] and got["refused"] == [0]
    assert sorted(got["opt"]) == [["opt", "2"], ["text", "둘인데 천천히"]]
    assert got["bund"] == [["b0", "0"], ["b1", "1"], ["note", "밤에만"]]
    assert got["after"] == got["after2"] == got["after3"] == got["after4"] == [] and got["before4"] == [3]
    rows = _rows(ids)
    assert [r["state"] for r in rows] == ["answered"] * 4 and rows[2]["answer"] == "둘 다 아니다" and "밤에만" in rows[1]["answer"]


@needs_browser
def test_answered_elsewhere_leaves_the_decisions_page_too(con, tmp_path):
    """다른 곳에서 답이 난 결정의 초안은 결정 화면과 이슈 정보가 걷는다. 화면이 모르는 새 결정의 초안은 둔다."""
    iid, ids = _seed(REC % "가", REC % "나")
    js = r"""
      const ctx = await b.newContext(SIZES.desk), p0 = await ctx.newPage(); await p0.goto(BASE + '/decisions'); const old = Date.now() - 5000;
      await p0.evaluate(([k, ds, at]) => localStorage.setItem(k, JSON.stringify(Object.fromEntries(ds.map((d) => [d, { sel: { opt: '2' }, touched: true, fill: {}, mode: '', text: '', at }])))), [KEY, [...D, 99999], old]);
      const p = await decs(ctx, P.path || INFO); await p.waitForTimeout(200); out.left = Object.keys((await kept(p)) || {}).map((d) => D.indexOf(+d));
    """
    _answer(ids[0])
    assert _decs(tmp_path, con, iid, ids, js)["left"] == [1, -1]
    assert _decs(tmp_path, con, iid, ids, js.replace("P.path || INFO", "'/decisions?f=all'"))["left"] == [1, -1]
    _answer(ids[1])
    assert _decs(tmp_path, con, iid, ids, js)["left"] == [-1]


@needs_browser
def test_file_kept_when_the_page_answers_without_it(con, tmp_path):
    """결정 화면은 파일을 못 싣는다 — 붙인 파일이 있다고 말하고, 여기서 답하면 글은 걷히고 파일은 이 기기에 남는다."""
    iid, ids = _seed(REC % "가")
    got = _decs(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.phone), q = await card(ctx); await attach(q, '사진.png'); await stored(q, `Object.values(v).some((d) => d.pic)`); await q.fill(TA, '사진대로'); await stored(q, `Object.values(v)[0].text === '사진대로'`); await q.close();
      const p = await decs(ctx, INFO); out.says = await p.locator(ROWD(0) + ' .dfile').textContent(); out.body = await dsend(p, ROWD(0) + ' .dfree button'); await p.waitForLoadState('load');
      const d = Object.values(await kept(p))[0]; out.d = [d.text, d.sel, !!d.pic, d.again]; out.n = await p.evaluate(async (i) => Object.values(await window.esqDecSend.draft.files(i))[0].length, IID);
    """)
    assert "파일" in got["says"] and got["body"] == [["text", "사진대로"]]
    assert got["d"] == ["", None, True, True] and got["n"] == 1


@needs_browser
def test_press_right_after_another_window_changed_it_is_not_taken(con, tmp_path):
    """다른 창이 보기나 글을 바꾼 직후 0.6초의 누름은 행 판도 결정 화면도 받지 않는다. 바뀐 것이 없으면 막지 않는다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘", OTHER)
    got = _drive(tmp_path, con, iid, ids, _PANEL + _DECS + r"""
      const ctx = await b.newContext(SIZES.desk), p = await board(ctx, 'desk'), d = await decs(ctx), q = await card(ctx); let n = 0;
      await ctx.route(/\/decisions\/(answers|\d+\/answer)$/, (r) => { n++; return r.abort(); });
      const arm = (pg, hit, seen) => pg.evaluate(([hit, seen]) => { window.__hit = 0; window.addEventListener('storage', () => { const t = setInterval(() => { if (document.querySelector(seen)) { clearInterval(t); if (!window.__hit) { window.__hit = 1; document.querySelector(hit).click(); } } }, 5); }); }, [hit, seen]);
      const all = async () => { for (const x of [p, d]) await x.waitForFunction(() => window.__hit); await p.waitForTimeout(200); };
      /* 판의 누름은 10초를 세우고 기다린다 — 요청 수로는 받았는지 모른다 */
      const took = () => p.evaluate(() => document.querySelectorAll('.nx-toast,.fr-pend').length);
      const GO = BOX.desk + ' [data-dp-go]', ONE = ROWD(0) + ' button[name=opt][value="1"]';
      await arm(p, GO, bradio('desk', 0, 'opt', 2) + ':checked'); await arm(d, ONE, ROWD(0) + ' .dtag.pick');
      await pick(q, 0, 'opt', 2); await all(); out.hit = [n, await took(), await go(p, 'desk').isEnabled()]; out.mark = (await dst(d, 0)).mark; await p.waitForTimeout(600);
      /* 다른 창이 적었지만 보이는 것은 그대로다 */
      await arm(p, GO, 'body'); await arm(d, ONE, 'body');
      await q.evaluate(([i, d]) => { const T = window.esqDecSend.draft; T.save(i, d, { ...T.load(i)[d], again: true }); }, [String(IID), String(D[0])]); await all(); out.same = [n, await took() > 0];
    """)
    assert got["hit"] == [0, 0, True] and got["mark"] == ["2 고르던 보기"], got
    assert got["same"] == [1, True], got


@needs_browser
def test_draft_changed_elsewhere_while_an_answer_waits_is_not_thrown_away(con, tmp_path):
    """보낸 답을 기다리는 사이 다른 창이 그 초안을 고쳤다 — 받아져도 고친 글은 남는다. 새로 열어도 있고, 결정이 다시 열리면 선다."""
    iid, ids = _seed(REC % "가", "나 정하기 — 1) 하나 2) 둘", "다 정하기 — 1) 하나 2) 둘", REC % "라")
    got = _drive(tmp_path, con, iid, ids, _PANEL + _DECS + r"""
      const ctx = await b.newContext(SIZES.desk), w = await ctx.newPage();
      await w.goto(BASE + '/decisions?f=all'); await w.waitForFunction(() => window.esqDecSend);
      const edit = (i, t) => w.evaluate(([i, d, t]) => window.esqDecSend.draft.save(i, d, { sel: { opt: '2' }, touched: true, fill: {}, mode: '', text: t }), [String(IID), String(D[i]), t]);
      const left = async (i) => { const g = ((await kept(w)) || {})[D[i]]; return g ? [g.text, !!g.again] : null; };
      /* 일괄 — 유예 중에 고쳤다 */
      let p = await decs(ctx, INFO); await p.click('form.bulkf button'); await edit(0, '그새 가'); await p.waitForTimeout(700);
      const nav = p.waitForNavigation(); await p.click('[data-now]'); await nav; await p.waitForLoadState('load'); out.bulk = [await left(0), await left(3)];
      /* 단건 — 답이 가는 동안 고쳤다 */
      p = await decs(ctx, INFO); await p.route(/\/decisions\/\d+\/answer$/, async (r) => { await edit(1, '그새 나'); await r.continue(); });
      await dsend(p, ROWD(1) + ' button[name=opt][value="1"]'); await p.waitForLoadState('load'); await decs(ctx, INFO); out.one = await left(1); await p.close();
      /* 행 판 — 유예 중에 고쳤다 */
      { const i = 2, q = await board(ctx, 'desk'); await bpick(q, 'desk', i, 'opt', 1); await stored(q, `!!v['${D[i]}']`); const done = q.waitForEvent('requestfinished', (x) => /\/decisions\/answers$/.test(x.url()));
        await go(q, 'desk').click(); await edit(i, '그새 다'); await q.waitForTimeout(800); await q.evaluate((s) => document.querySelector(s + ' [data-dp-go]').click(), ROW); await done; await q.waitForTimeout(500); await decs(ctx, INFO); out.panel = await left(i); }
    """)
    assert got["bulk"] == [["그새 가", True], None], got
    assert got["one"] == ["그새 나", True] and got["panel"] == ["그새 다", True], got
    assert [r["state"] for r in _rows(ids)] == ["answered"] * 4


@needs_browser
def test_draft_changed_elsewhere_while_the_card_waits_is_not_thrown_away(con, tmp_path, monkeypatch):
    """대화 카드도 같다 — 10초를 기다리는 사이 다른 창이 고친 글은 받아진 뒤에도 남고, 안 고친 것은 지워진다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    js = r"""
      const ctx = await b.newContext(SIZES.phone), w = await ctx.newPage(), p = await card(ctx); await w.goto(BASE + '/decisions?f=all');
      await pick(p, 0, 'opt', 2); await p.waitForTimeout(700); const done = p.waitForEvent('requestfinished', (x) => x.method() === 'POST' && /\/decisions\//.test(x.url()));
      await p.click('[data-dc-go]'); await p.waitForSelector('[data-dc-now]');
      if (EDIT) await w.evaluate(([i, d]) => window.esqDecSend.draft.save(i, d, { sel: { opt: '1' }, touched: true, fill: {}, mode: '', text: '그새' }), [String(IID), String(D[0])]);
      await p.waitForTimeout(700); await p.click('[data-dc-now]'); await done; await p.waitForTimeout(700);
      await w.reload(); await w.waitForFunction(() => window.wdFresh && document.readyState === 'complete'); out.left = Object.values((await kept(w)) || {}).map((g) => [g.text, !!g.again]);
    """
    assert _drive(tmp_path, con, iid, ids, js.replace("EDIT", "true"))["left"] == [["그새", True]]
    assert _rows(ids)[0]["state"] == "answered"
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    assert _drive(tmp_path, con, iid, ids, js.replace("EDIT", "false"))["left"] == []
    # 답의 끝(302 뒤의 결정 화면)이 늦어 새 카드 조각이 먼저 와도 같다 — 나가는 중인 결정은 걷지 않는다
    real, slow = decisions.render_page, []
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")

    def late(token, q):
        if not slow and _rows(ids)[0]["state"] == "answered":
            slow.append(1)
            time.sleep(2.5)
        return real(token, q)
    monkeypatch.setattr(decisions, "render_page", late)
    assert _drive(tmp_path, con, iid, ids, js.replace("EDIT", "true"))["left"] == [["그새", True]] and slow


@needs_browser
def test_words_in_either_box_go_with_every_answer_and_it_says_so(con, tmp_path):
    """묶음 결정의 두 칸 — 「이 글로 답」도 덧붙일 글을 함께 싣는다. 글이 어느 칸에 있든 「함께 나간다」가 누를 단추 곁, 같은 화면 안에 선다."""
    iid, ids = _seed(BREC, REC % "나")
    got = _decs(tmp_path, con, iid, ids, _BODY + r"""
      /* 단추를 화면 가운데에 두었을 때 보이는 「함께 나간다」까지의 거리(px) — 안 보이면 null */
      const near = (p, sel) => p.evaluate((sel) => { const x = document.querySelector(sel); if (!x || !x.offsetParent) return 'hidden'; x.scrollIntoView({ block: 'center' }); const a = x.getBoundingClientRect();
        const l = [...x.closest('.drow').querySelectorAll('.dalso')].filter((e) => e.offsetParent && /함께 나간다/.test(e.textContent)).map((e) => e.getBoundingClientRect()).filter((r) => r.top >= 0 && r.bottom <= innerHeight)
          .map((r) => Math.max(0, r.top - a.bottom, a.top - r.bottom)); return l.length ? Math.min(...l) : null; }, sel);
      for (const [k, o] of Object.entries(SIZES)) { const r = out[k] = {};
        for (const box of ['note', 'free']) { const ctx = await b.newContext(o), p = await decs(ctx, INFO); await reveal(p); r[box + '0'] = await p.locator('.dalso').count();
          await p.fill(box === 'note' ? NT(0) : FREE(0), '쓴 글'); if (box === 'free') await p.fill(FREE(1), '나의 글');
          r[box] = [await near(p, ROWD(0) + ' form.def button'), await near(p, ROWD(0) + ' .bund button')];
          if (box === 'note') { r.byfree = await near(p, ROWD(0) + ' .dfree button'); r.body = await bodies(p, () => p.click(ROWD(0) + ' .dfree button')); await p.waitForTimeout(300); r.kept = Object.values(await kept(p)).map((g) => g.text); }
          else { r.opt = [await near(p, ROWD(1) + ' form.def button'), await near(p, ROWD(1) + ' .chs button')]; r.over = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
            await p.fill(FREE(0), ''); r.off = await p.locator(ROWD(0) + ' .dalso').count(); await p.fill(FREE(0), '밖'); await p.fill(NT(0), '덧'); r.both = await bodies(p, () => p.click(ROWD(0) + ' .dfree button')); }
          await ctx.close(); } }
    """)
    for k in ("desk", "phone"):
        r = got[k]
        assert r["note0"] == r["free0"] == r["off"] == 0 and r["over"] <= 0, (k, r)
        for at in (*r["note"], *r["free"], *r["opt"], r["byfree"]):
            assert isinstance(at, (int, float)) and at <= 200, (k, r)
        assert _bare(r["body"][0]) == {str(ids[0]): [["text", "쓴 글"]]} and r["kept"] == ["쓴 글"], (k, r)
        assert _bare(r["both"][0]) == {str(ids[0]): [["text", "덧 — 밖"]]}, (k, r)


@needs_browser
def test_refused_free_answer_puts_the_words_back(con, tmp_path):
    """「이 글로 답」이 거절되면 한 칸으로 모아 보낸 글이 쓰던 두 칸으로 돌아온다. 덧붙일 글만 있을 때는 「덧붙일 글도」라고 하지 않는다."""
    iid, ids = _seed(BREC, REC % "나")
    got = _decs(tmp_path, con, iid, ids, r"""
      const p = await decs(await b.newContext(SIZES.desk), INFO); await reveal(p); await p.fill(NT(0), '덧'); out.only = await p.locator(ROWD(0) + ' .dalso-f').count(); await p.fill(FREE(0), '밖'); out.both = await p.locator(ROWD(0) + ' .dalso-f').count();
      const sent = []; await p.route(/\/decisions\/\d+\/answer$/, (r) => { sent.push(new URLSearchParams(r.request().postData()).get('text')); r.fulfill({ status: 500, contentType: 'text/plain', body: 'x' }); });
      await p.click(ROWD(0) + ' .dfree button'); for (let i = 0; i < 100 && !sent.length; i++) await p.waitForTimeout(50); await p.waitForTimeout(700);
      out.sent = sent; out.back = await dst(p, 0); out.draft = ((await kept(p)) || {})[D[0]].text;
    """)
    assert (got["only"], got["both"]) == (0, 1) and got["sent"] == ["덧 — 밖"], got
    assert (got["back"]["note"], got["back"]["free"], got["draft"]) == ("덧", "밖", "덧 — 밖"), got


@needs_browser
def test_emptied_choice_is_not_filled_again_nor_sent_in_bulk(con, tmp_path):
    """다른 화면에서 사람이 비운 결정 — 서버가 켠 제안을 다시 켜지 않고, 「제안대로 n건 보내기」에서 빠진 까닭을 말한다."""
    iid, ids = _seed(REC % "가", BREC, REC % "다")
    got = _decs(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk), p = await decs(ctx, INFO), w = await decs(ctx), n = (p, t) => p.waitForFunction((t) => document.querySelector('form.bulkf button').textContent === t, t, { timeout: 8000 });
      out.all = await bulk(p); await w.evaluate(([i, ds]) => ds.forEach((d) => window.esqDecSend.draft.save(i, String(d), { sel: {}, touched: true, fill: {}, mode: '', text: '' })), [String(IID), D.slice(0, 2)]);
      await n(p, '제안대로 1건 보내기'); out.one = await bulk(p); out.picks = (await dst(p, 1)).picks; out.qs = await p.locator(ROWD(1) + ' .qs').textContent();
      const s = await decs(ctx, INFO); out.fresh = [await bulk(s), (await dst(s, 1)).picks];
      await p.waitForTimeout(700);      /* 다른 창이 고친 직후 0.6초는 누름을 받지 않는다 */
      await reveal(p); await dpick(p, 1, 'b0', 0); await dpick(p, 1, 'b1', 0); await n(p, '제안대로 2건 보내기');
    """)
    assert got["all"] == ["제안대로 3건 보내기", ""] and got["one"][0] == "제안대로 1건 보내기", got
    assert "1.가 정하기, 2.옮길 때은 비워 둔 결정이라 빠진다" in got["one"][1] and "고친 조합" not in got["one"][1], got
    assert got["picks"] == [] and got["qs"] == "고른 것 없음" and got["fresh"] == [got["one"], []], got


@needs_browser
def test_words_outside_the_options_mean_the_same_in_the_card(con, tmp_path):
    """한 물음 결정의 「선택지 밖 답」에 쓴 글 — 다른 화면에서 고르던 보기가 있어도 카드가 내는 것은 그 칸 곁 단추처럼 글뿐이다. 덧붙이던 글을 여기서 고치면 덧붙임 그대로고, 비우면 갈래도 없다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘", "나 정하기 — 1) 하나 2) 둘", "다 정하기 — 1) 하나 2) 둘")
    got = _decs(tmp_path, con, iid, ids, _BODY + r"""
      const ctx = await b.newContext(SIZES.desk), w = await decs(ctx), g = (t) => ({ sel: { opt: '2' }, touched: true, fill: {}, mode: '', text: t });
      await w.evaluate(([i, ds, gs]) => ds.forEach((d, k) => window.esqDecSend.draft.save(i, String(d), gs[k])), [String(IID), D, [g(''), g('덧붙이던 글'), g('')]]); await w.close();
      const p = await decs(ctx, INFO); await reveal(p); await p.fill(FREE(0), '밖의 답'); await p.fill(FREE(1), '덧붙이던 글 고침'); await p.fill(FREE(2), '썼다'); await p.fill(FREE(2), '');
      const v = await kept(p); out.mode = D.map((d) => v[d].mode); await p.close();
      const q = await card(ctx); await q.click('[data-dc-sum]'); await q.waitForSelector('[data-dc-sendall]:visible'); await q.waitForTimeout(700);
      out.sent = await bodies(q, async () => { await q.click('[data-dc-sendall]'); await q.waitForSelector('[data-dc-now]'); await q.waitForTimeout(700); await q.click('[data-dc-now]'); });
    """)
    assert got["mode"] == ["free", "", ""], got
    a, b, c = map(str, ids)
    assert [_bare(x) for x in got["sent"]] == [{a: [["text", "밖의 답"]], b: [["opt", "2"], ["text", "덧붙이던 글 고침"]], c: [["opt", "2"]]}], got


@needs_browser
def test_fix_brings_back_pick(con, tmp_path):
    """「답 고치기」(이슈 #20683) — 결정 「전체」, 대화 기록의 답 줄, 이슈 정보의 어디서 눌러도 확인한 뒤 결정이 열리고, 답할 자리에 앞 보기와
    글이 서 있다(폰과 데스크톱). 그 카드는 화면 안에 있다 — 이슈 정보는 같은 문서를 다시 읽어, 두면 누르던 기록 자리로 돌아간다. 거절되면
    서버가 준 까닭을 보이고 넣은 초안이 남지 않는다."""
    iid, ids = _seed(BUNDLE, OTHER)
    form = {"b0": "1", "b1": "0", "b2": "1", "note": "앞에 쓴 글"}

    def answer():
        assert decisions.handle_answer(ids[0], dict(form))[0] == 200
        c = tracker.connect()
        try:                                    # 답 줄이 화면 아래로 밀릴 만큼 — 짧은 쪽에서는 카드가 어디서나 보인다
            for n in range(12):
                tracker.add_log(c, iid, f"뒤이은 기록 {n} — " + "긴 글 " * 30)
            c.commit()
        finally:
            c.close()

    press = r"""
      const ctx = await b.newContext(SIZES.%s), p = await ctx.newPage(); p.on('pageerror', (e) => errs.push(e.message));
      const said = []; p.on('dialog', (d) => { said.push(d.message()); d.%s(); });
      await p.goto(BASE + %s); await p.waitForFunction(() => window.esqDecSend && window.wdKeep);
      await p.evaluate(() => document.querySelectorAll('.tl details').forEach((d) => { d.open = true; }));
      const btn = p.locator('form[data-redo="' + D[0] + '"] button').first(); await btn.waitFor();
      const box = await btn.boundingBox(); out.h = Math.round(box.height); out.right = Math.round(box.x + box.width); out.wide = await p.evaluate(() => document.documentElement.clientWidth);
    """
    land = r"""
      await btn.click(); await p.waitForSelector('%s'); await p.waitForFunction(() => window.wdKeep && document.readyState === 'complete'); await p.waitForTimeout(400);
      out.at = await p.evaluate((s) => { const c = document.querySelector(s), r = c.getBoundingClientRect(), e = document.elementFromPoint(r.left + r.width / 2, r.top + 14);
        return [r.top >= 0 && r.top + Math.min(r.height, 120) <= innerHeight, !!e && c.contains(e), Math.round(r.top), innerHeight, history.scrollRestoration]; }, '%s');
      out.said = said; out.url = p.url().replace(BASE, ''); out.kept = Object.values((await kept(p)) || {}).map((d) => [d.sel, d.text, 'again' in d]);
    """
    want = [[{"b0": "1", "b1": "0", "b2": "1"}, "앞에 쓴 글", False]]
    for size, least in (("desk", 32), ("phone", 44)):
        for place, sel in (("'/decisions?f=all'", "#deccard:not([hidden])"), ("`/issues/${IID}/talk`", "#deccard:not([hidden])"),
                           ("`/issues/${IID}`", f"#d{ids[0]}[data-did]")):
            answer()
            got = _drive(tmp_path, con, iid, ids, press % (size, "accept", place) + land % (sel, sel) + (
                "out.st = await st(p);" if "deccard" in sel else
                "out.note = await p.evaluate((s) => [...document.querySelectorAll(s + ' input')].filter((x) => x.checked || (x.type === 'text' && x.value))"
                ".map((x) => x.value), '#d' + D[0]);"))
            assert got["h"] >= least and got["right"] <= got["wide"], (size, place, got)
            assert got["said"] == [decisions.FIX_NOTE] and got["kept"] == want, (size, place, got)
            assert got["at"][:2] == [True, True] and got["at"][4] == "auto", (size, place, got["at"])
            if "deccard" in sel:
                assert got["st"]["picks"] == ["b0=1", "b1=0", "b2=1"] and got["st"]["text"] == "앞에 쓴 글", (size, place, got)
                assert got["url"].startswith(f"/issues/{iid}/talk") and got["url"].endswith(f"#dec-{ids[0]}"), got["url"]
            else:
                assert "앞에 쓴 글" in got["note"] and got["url"].endswith(f"#d{ids[0]}"), (size, got)
            c = tracker.connect()
            try:
                assert tracker.get_decision(c, ids[0])["state"] == "open"
            finally:
                c.close()
    # 확인 창에서 그만두면 아무것도 안 한다. 누른 사이 이슈가 닫혀 거절되면 넣은 초안을 뺀다
    answer()
    got = _drive(tmp_path, con, iid, ids, press % ("desk", "dismiss", "'/decisions?f=all'") + r"""
      await btn.click(); await p.waitForTimeout(300); out.kept = await kept(p); out.said = said;
    """)
    assert got["kept"] is None and got["said"] == [decisions.FIX_NOTE]
    f = str(tmp_path / "go")
    close = threading.Thread(target=lambda: _close_when(f, iid))
    close.start()
    got = _drive(tmp_path, con, iid, ids, press % ("desk", "accept", "'/decisions?f=all'") + r"""
      const fs = await import('node:fs'); fs.writeFileSync(%s, ''); while (fs.existsSync(%s)) await p.waitForTimeout(100);
      await btn.click(); await p.waitForFunction(() => !document.querySelector('form[data-redo]')); out.kept = await kept(p); out.said = said;
    """ % (json.dumps(f), json.dumps(f)))
    close.join()
    assert got["kept"] is None and len(got["said"]) == 2 and "이슈가 닫혀 있어 답을 고칠 수 없다" in got["said"][1], got
    c = tracker.connect()
    try:
        assert tracker.get_decision(c, ids[0])["state"] == "answered"
    finally:
        c.close()


@needs_browser
def test_stale_fix_button_never_covers_a_newer_draft(con, tmp_path):
    """두 창이 같은 답 줄을 보다가 한쪽이 「답 고치기」로 열고 새로 썼다. 다른 창의 묵은 단추는 앞 답으로 그 글을 덮지 않고 카드로 간다 —
    아무것도 안 적었거나 비웠으면 앞 답을 다시 채우지도 않는다. 아직 답한 채여도 답한 뒤에 쓴 초안은 덮지 않고, 앞선 초안은 앞 답으로 바꾼다."""
    iid, ids = _seed(BUNDLE, OTHER)

    def answer():
        assert decisions.handle_answer(ids[0], {"b0": "1", "b1": "0", "b2": "1", "note": "앞에 쓴 글"})[0] == 200

    two = r"""
      const ctx = await b.newContext(SIZES.%s), open = async () => { const p = await ctx.newPage(); p.on('pageerror', (e) => errs.push(e.message)); p.said = [];
        p.on('dialog', (d) => { p.said.push(d.message()); d.accept(); }); await p.goto(BASE + '/decisions?f=all'); await p.waitForFunction(() => window.esqDecSend && window.wdKeep); return p; };
      const press = async (p) => { await p.locator('form[data-redo="' + D[0] + '"] button').click(); await p.waitForSelector('#deccard:not([hidden])'); await p.waitForTimeout(500); };
      const text = (p) => kept(p).then((v) => Object.values(v || {}).map((d) => [d.sel, d.text, 'again' in d]));
    """
    for size in ("desk", "phone"):
        answer()
        got = _drive(tmp_path, con, iid, ids, two % size + r"""
          const a = await open(), z = await open(); await press(a);
          await pick(a, 0, 'b0', 0); await a.fill(TA, '새로 쓰는 글'); await stored(a, `Object.values(v)[0].text === '새로 쓰는 글'`);
          await press(z); out.z = [await st(z), await text(z), z.said.length, z.url().replace(BASE, '')]; out.a = await st(a);
        """)
        new = {"picks": ["b0=0", "b1=0", "b2=1"], "text": "새로 쓰는 글", "files": []}
        assert got["a"] == new == got["z"][0] and got["z"][1:3] == [[[{"b0": "0", "b1": "0", "b2": "1"}, "새로 쓰는 글", False]], 1], (size, got)
        assert got["z"][3].startswith(f"/issues/{iid}/talk") and got["z"][3].endswith(f"#dec-{ids[0]}"), got
        answer()
        got = _drive(tmp_path, con, iid, ids, two % size + r"""
          const a = await open(), z = await open(); await press(a); await a.click('[data-dc-wipe]'); await press(z); out.z = [await st(z), await kept(z)];
        """)
        assert got["z"] == [{"picks": [], "text": "", "files": []}, None], (size, got)
        answer()
    c = tracker.connect()
    try:                                                    # 답한 때를 조금 앞으로 — 그 앞뒤의 초안을 심는다
        at = time.time() - 600
        c.execute("UPDATE issue_decision SET answered_at=? WHERE id=?", (time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(at)), ids[0]))
        c.commit()
    finally:
        c.close()
    for off, text, sel in ((300, "답한 뒤에 쓴 글", None), (-300, "앞에 쓴 글", {"b0": "1", "b1": "0", "b2": "1"})):
        got = _drive(tmp_path, con, iid, ids, two % "desk" + r"""
          const p = await open(); await p.evaluate(([k, d, at]) => localStorage.setItem(k, JSON.stringify({ [d]: { sel: null, touched: false, fill: {}, mode: 'free', text: '답한 뒤에 쓴 글', at } })), [KEY, D[0], %d]);
          await press(p); out.kept = await text(p);
        """ % int((at + off) * 1000))
        assert got["kept"] == [[sel, text, False]], (off, got)
        c = tracker.connect()
        try:
            tracker.answer_decision(c, ids[0], answer="1) 언제: B 낮에 · 2) 누가: A 세션이 · 3) 띠: B 있음 — 앞에 쓴 글", by="user",
                                    at=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(at)))
        finally:
            c.close()
    # 세션이 정한 답 — 단추는 있고, 열린 카드에 고른 것도 「이어 쓰는 중」도 없다
    c = tracker.connect()
    try:
        tracker.answer_decision(c, ids[0], answer="1) 언제: B 낮에 · 2) 누가: A 세션이 · 3) 띠: B 있음", by="session-decided")
    finally:
        c.close()
    got = _drive(tmp_path, con, iid, ids, two % "phone" + r"""const p = await open(); await press(p); out.r = [await st(p), await kept(p)];""")
    assert got["r"] == [{"picks": [], "text": "", "files": []}, None], got


def _close_when(path, iid):
    """화면이 다 그려졌다는 표지(`path`)가 서면 이슈를 닫고 표지를 걷는다."""
    end = time.time() + 60
    while time.time() < end and not os.path.exists(path):
        time.sleep(0.1)
    c = tracker.connect()
    try:
        tracker.update(c, iid, state="done")
        c.commit()
    finally:
        c.close()
    if os.path.exists(path):
        os.remove(path)


@needs_browser
@pytest.mark.parametrize("file", [False, True])
@pytest.mark.parametrize("k", ["desk", "phone"])
def test_login_page_is_not_an_answer(con, tmp_path, monkeypatch, k, file):
    """로그인이 끊기면 조각도 답도 로그인 화면으로 돌아온다. 카드는 「다른 곳에서 답했다」가 아니라 못 보냈다고 하고 초안을 둔다. 로그인하고 다시
    보내면 답해지고 초안은 없다."""
    gate = helpers.login_gate(monkeypatch)
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _drive(tmp_path, con, iid, ids, r"""
      const file = __FILE__, ctx = await b.newContext(SIZES['__K__']); let p = await card(ctx); const off = (n) => p.request.get(BASE + '/__gate?off=' + n);
      const all = async () => Object.values((await kept(p)) || {}).map((d) => [d.text, d.sel, !!d.pic]);
      const send = async () => { await p.waitForTimeout(700); await p.locator('#deccard [data-dc-go]').first().click(); if (!file) { await p.waitForSelector('[data-dc-now]'); await p.waitForTimeout(700); await p.click('[data-dc-now]'); } await p.waitForTimeout(1500); };      /* 파일 답은 유예 없이 바로 올린다 */
      await pick(p, 0, 'opt', 2); await p.fill(TA, '남을 글'); if (file) await attach(p, 'a.png'); await stored(p, `Object.values(v)[0].text === '남을 글'` + (file ? ' && !!Object.values(v)[0].pic' : ''));
      await off(1); await send(); out.said = (await p.evaluate(() => document.body.innerText)).replace(/\s+/g, ' '); out.kept = await all();
      await off(0); await p.close(); p = await card(ctx); await on(p, 0, 'opt', 2);
      if (file) await p.waitForFunction(() => document.querySelectorAll('#deccard [data-dc-tiles]>*').length === 1);
      await send(); out.after = await all();
    """.replace("__K__", k).replace("__FILE__", str(file).lower()))
    assert got["kept"] == [["남을 글", {"opt": "2"}, file]] and "이미 답했다" not in got["said"] and "못 보냈다" in got["said"].replace("보내지 못했다", "못 보냈다"), got
    assert got["after"] == [] and gate["posts"] and [(r["state"], r["answer_opt"]) for r in _rows(ids)] == [("answered", 2)], got


@needs_browser
def test_card_stays_when_the_piece_comes_back_as_the_login_page(con, tmp_path, monkeypatch):
    """대화 카드가 조각을 다시 받다 로그인 화면을 받았다 — 결정이 없어진 것이 아니다. 카드와 초안이 그대로다."""
    helpers.login_gate(monkeypatch)
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await card(await b.newContext(SIZES.desk)); await pick(p, 0, 'opt', 2); await p.fill(TA, '남을 글'); await stored(p, `Object.values(v)[0].text === '남을 글'`);
      await p.request.get(BASE + '/__gate?off=1'); const hit = p.waitForResponse((r) => /\/login/.test(r.url()));
      await p.evaluate((d) => document.dispatchEvent(new CustomEvent('wd:hold', { detail: { state: 'taken', iid: String(d[0]), dids: [String(d[1])] } })), [IID, D[0]]); await hit; await p.waitForTimeout(500);
      out.card = [await p.locator('#deccard:not([hidden])').count(), (await st(p)).text]; out.kept = Object.values((await kept(p)) || {}).map((d) => d.text); out.gone = await p.locator('.dc-out').count();
    """)
    assert got == {"card": [1, "남을 글"], "kept": ["남을 글"], "gone": 0}


@needs_browser
def test_redo_turned_to_the_login_page_leaves_nothing(con, tmp_path, monkeypatch):
    """「답 고치기」가 로그인 화면으로 돌아왔다 — 결정은 답한 채니 넣었던 초안을 도로 빼고 못 고쳤다고 한다."""
    helpers.login_gate(monkeypatch)
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    assert decisions.handle_answer(ids[0], {"token": ["tok"], "opt": ["2"], "text": ["앞에 쓴 글"]})[0] == 200
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await (await b.newContext(SIZES.desk)).newPage(), said = []; p.on('dialog', (d) => { said.push(d.message()); d.accept(); });
      await p.goto(BASE + '/decisions?f=all'); await p.waitForFunction(() => window.esqDecSend && window.wdKeep); await p.evaluate(() => document.querySelectorAll('.tl details').forEach((d) => { d.open = true; }));
      const btn = p.locator('form[data-redo="' + D[0] + '"] button').first(); await btn.waitFor(); await p.request.get(BASE + '/__gate?off=1');
      await btn.click(); await p.waitForURL(/\/login/, { timeout: 8000 }); out.kept = await kept(p); out.said = said; out.next = new URL(p.url()).searchParams.get('next');
    """)
    assert got["kept"] is None and len(got["said"]) == 2 and "로그인" in got["said"][1] and got["next"].startswith("/decisions"), got
    assert _rows(ids)[0]["state"] == "answered"


@needs_browser
def test_old_tab_log_text_moves_to_the_device_once(con, tmp_path):
    """이 이슈 앞의 화면이 탭에 둔 기록 글(`wd:pd:<이슈>`)은 판을 열 때 기기의 초안으로 옮긴다. 비우면 돌아오지 않는다. 기기에 다른 글이 이미
    있으면 그것이 서고, 탭의 글은 그 글이 빠질 때까지 그대로 둔다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _board(tmp_path, con, iid, ids, r"""
      const ctx = await b.newContext(SIZES.desk), OLD = 'wd:pd:' + IID, N = 'issue-log:' + IID;
      const look = (p) => p.evaluate(([o, n]) => { const t = document.querySelector('[data-pane=detail] [data-pl=log] textarea'), e = window.wdKeep.get(n);
        return [t.value, e && e.v.text, sessionStorage.getItem(o) !== null, /쓰던 글 있음/.test(document.querySelector('[data-pane=detail] [data-pl=log] > summary').textContent)]; }, [OLD, N]);
      const at = async (old, now) => { const p = await ctx.newPage(); await p.goto(BASE + '/inbox'); await p.waitForFunction(() => window.wdKeep);
        await p.evaluate(([o, v, n, w]) => { sessionStorage.setItem(o, v); if (w) window.wdKeep.set(n, { text: w }); }, [OLD, old, N, now]);
        await p.goto(BASE + '/issues'); await p.waitForFunction(() => window.wdKeep && window.esqSwipe); await openBoard(p, 'desk'); await p.waitForTimeout(300); return p; };
      const again = async (p) => { await p.goto(BASE + '/issues'); await p.waitForFunction(() => window.wdKeep && window.esqSwipe); await openBoard(p, 'desk'); await p.waitForTimeout(300); };
      let p = await at(JSON.stringify({ log: '탭에 쓰던 기록', dec: {} })); out.moved = await look(p);
      await p.evaluate((n) => window.wdKeep.del(n), N); await again(p); out.cleared = await look(p); await p.close();
      p = await at(JSON.stringify({ log: '탭의 글' }), '기기의 글'); out.both = await look(p); await p.evaluate((n) => window.wdKeep.del(n), N); await again(p); out.next = await look(p); await p.close();
      await ctx.newPage().then((q) => q.goto(BASE + '/inbox').then(() => q.evaluate(() => localStorage.clear())));
      p = await at('깨진 글'); out.bad = await look(p);
    """)
    assert got == {"moved": ["탭에 쓰던 기록", "탭에 쓰던 기록", False, True], "cleared": ["", None, False, False],
                   "both": ["기기의 글", "기기의 글", True, True], "next": ["탭의 글", "탭의 글", False, True], "bad": ["", None, False, False]}


@needs_browser
@pytest.mark.parametrize("k", ["desk", "phone"])
def test_panel_clear_with_an_unread_file_drops_only_what_is_shown(con, tmp_path, k):
    """못 읽은 파일이 있을 때 판의 「모두 빼기」 — 보이던 파일은 돌아오지 않고, 못 읽은 파일은 기기에 남는다. 다 읽은 뒤의 「모두 빼기」는 다 뺀다."""
    iid, ids = _seed("가 정하기 — 1) 하나 2) 둘")
    got = _board(tmp_path, con, iid, ids, _HOLD + r"""
      const k = '__K__', ctx = await b.newContext(SIZES[k]), c = await card(ctx); await pick(c, 0, 'opt', 2); await attach(c, 'a.png'); await stored(c, '!!Object.values(v)[0].pic'); await c.close();
      const put = (p, name) => p.locator(`${BOX[k]} fieldset.dp-d[data-did="${D[0]}"] input[type=file]`).last().setInputFiles({ name, mimeType: 'image/png', buffer: PNG });
      const bn = (p, n) => p.waitForFunction(([s, n]) => document.querySelectorAll(s + ' form.dp [data-dp-tiles]>*').length === n, [BOX[k], n], { timeout: 8000 }), clear = (p) => p.locator(BOX[k] + ' [data-dp-clear]').evaluate((x) => x.click());
      const free = await hold(ctx), p = await board(ctx, k); await p.waitForFunction((s) => /읽지 못했다/.test(document.querySelector(s + ' form.dp [data-dp-msg]').textContent), BOX[k], { timeout: 8000 });
      await put(p, 'b.png'); await put(p, 'c.png'); await bn(p, 2); await clear(p); await bn(p, 0); await free(); await p.waitForTimeout(2500);
      out.dev = Object.values(await pics(p)); out.shown = (await bst(p, k)).files;
      await put(p, 'd.png'); await bn(p, 2); await p.waitForTimeout(500); await clear(p); await bn(p, 0); await p.waitForTimeout(1500); out.all = [Object.values(await pics(p)), (await bst(p, k)).files];
    """.replace("__K__", k))
    assert got == {"dev": [["a.png"]], "shown": ["a.png"], "all": [[], []]}
