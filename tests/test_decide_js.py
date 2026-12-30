"""web/decide.js 의 행동(이슈 #1326 결정 8·25·28, 구현 계약) — 「제안대로 n건 보내기」 유예·되돌리기·beacon.

node 위에서 가짜 DOM·fetch·타이머로 스크립트를 실제로 돌린다(test_sessionchat_js.py 와 같은 방식).
가짜 원소는 스크립트가 쓰는 선택자만 사전(`sel`·`all`·`up`)으로 답한다. node 가 없으면 건너뛴다."""
import json
import os
import shutil
import subprocess

import pytest

import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — decide.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
function CL(){ this.s = {}; }
CL.prototype.add = function(c){ this.s[c] = 1; };
CL.prototype.remove = function(c){ delete this.s[c]; };
CL.prototype.contains = function(c){ return !!this.s[c]; };
CL.prototype.toggle = function(c, on){ if (on) this.add(c); else this.remove(c); };
function El(tag, attrs){
  this.tagName = tag; this.attrs = attrs || {}; this.classList = new CL(); this.children = [];
  this.listeners = {}; this.sel = {}; this.all = {}; this.up = {}; this.is = {};
  this.hidden = false; this.disabled = false; this.parentNode = null; this._html = ''; this._text = '';
}
El.prototype.getAttribute = function(k){ return k in this.attrs ? this.attrs[k] : null; };
El.prototype.setAttribute = function(k, v){ this.attrs[k] = String(v); };
El.prototype.hasAttribute = function(k){ return k in this.attrs; };
El.prototype.removeAttribute = function(k){ delete this.attrs[k]; };
El.prototype.querySelector = function(s){ return this.sel[s] || null; };
El.prototype.querySelectorAll = function(s){ return this.all[s] || []; };
El.prototype.closest = function(s){ return this.up[s] || null; };
El.prototype.matches = function(s){ return !!this.is[s]; };
El.prototype.appendChild = function(c){ this.children.push(c); c.parentNode = this; return c; };
El.prototype.removeChild = function(c){ this.children = this.children.filter(function(x){ return x !== c; }); c.parentNode = null; };
El.prototype.insertBefore = function(c){ this.children.push(c); c.parentNode = this; return c; };
El.prototype.remove = function(){ if (this.parentNode) this.parentNode.removeChild(this); };
El.prototype.addEventListener = function(t, f){ (this.listeners[t] = this.listeners[t] || []).push(f); };
El.prototype.submit = function(){ W.nativeSubmits.push(this.action); };
Object.defineProperty(El.prototype, 'innerHTML', {get: function(){ return this._html; }, set: function(v){ this._html = String(v); }});
Object.defineProperty(El.prototype, 'textContent', {get: function(){ return this._text; }, set: function(v){ this._text = String(v); }});
var W = {timers: [], tid: 0, calls: [], beacons: [], reloads: 0, store: {}, nativeSubmits: []};
function boot(src, opts){
  opts = opts || {};
  var card = new El('DIV', {'data-iid': '7', 'data-grace': opts.grace || '10', 'data-wait': '0'});
  var bulk = new El('DIV'), form = new El('FORM'), btn = new El('BUTTON'), meta = new El('SPAN');
  form.action = '/issues/7/decisions/accept-proposals'; form.is['form.bulkf'] = true; form.up['.dz'] = card;
  form.sel['button[type=submit]'] = btn; meta.sel['.bn'] = new El('SPAN'); meta.sel['.bx'] = new El('SPAN');
  var rows = [], ins = [];
  ['11', '13'].forEach(function(did, i){
    var r = new El('DIV', {'data-did': did, 'data-addr': '7.' + (i + 1), id: 'd' + did});
    r.sel['.qs'] = new El('SPAN'); r.sel['.dec-t'] = new El('H3');
    var hd = new El('DIV'); r.appendChild(hd); r.sel['.dec-h'] = hd;
    var inp = new El('INPUT', {'data-did': did, name: 'd'});
    card.sel['.drow[data-did="' + did + '"]'] = r; rows.push(r); ins.push(inp);
  });
  card.all['form.bulkf input[name=d]'] = ins;
  card.sel['form.bulkf'] = form; card.sel['.bulk'] = bulk; card.sel['.bulkm'] = meta; card.sel['.resbox'] = new El('DIV');
  bulk.sel['.bulkm'] = meta;
  var single = new El('FORM'); single.action = '/decisions/12/answer'; single.up['.dz'] = card;
  var body = new El('BODY');
  var doc = {hidden: false, readyState: 'complete', listeners: {}, body: body,
    addEventListener: El.prototype.addEventListener,
    createElement: function(t){ return new El(t.toUpperCase()); },
    querySelector: function(){ return null; }, querySelectorAll: function(){ return []; },
    getElementById: function(){ return null; }};
  var win = {listeners: {}, addEventListener: El.prototype.addEventListener};
  function st(fn, ms){ W.timers.push({id: ++W.tid, fn: fn, ms: ms, live: true, rep: false}); return W.tid; }
  function si(fn, ms){ W.timers.push({id: ++W.tid, fn: fn, ms: ms, live: true, rep: true}); return W.tid; }
  function ct(id){ W.timers.forEach(function(t){ if (t.id === id) t.live = false; }); }
  function fetch(url, o){ return new Promise(function(res, rej){ W.calls.push({url: url, o: o, res: res, rej: rej}); }); }
  function FD(f){ this.form = f; }
  function USP(fd){ this.fd = fd; }
  var nav = {sendBeacon: function(url, fd){ W.beacons.push({url: url, form: fd.form === form}); return !opts.beaconFails; },
             vibrate: function(){}};
  var loc = {hash: '', reload: function(){ W.reloads++; }};
  var ss = {getItem: function(k){ return W.store[k] || null; }, setItem: function(k, v){ W.store[k] = v; },
            removeItem: function(k){ delete W.store[k]; }};
  new Function('window', 'document', 'navigator', 'location', 'sessionStorage', 'setTimeout', 'clearTimeout',
               'setInterval', 'clearInterval', 'fetch', 'FormData', 'URLSearchParams', src)(
    win, doc, nav, loc, ss, st, ct, si, ct, fetch, FD, USP);
  W.doc = doc; W.win = win; W.loc = loc; W.card = card; W.form = form; W.rows = rows; W.single = single;
  W.emit = function(el, type, ev){
    ev = ev || {}; ev.defaultPrevented = false; ev.preventDefault = function(){ ev.defaultPrevented = true; };
    (el.listeners[type] || []).forEach(function(f){ f(ev); }); return ev;
  };
  W.submit = function(f){ return W.emit(doc, 'submit', {target: f}); };
  W.undoBtn = function(){ var b = new El('BUTTON'); b.up['[data-undo]'] = b; return b; };
  W.armed = function(){ return W.timers.filter(function(t){ return t.live && !t.rep; }).map(function(t){ return t.ms; }); };
  W.fire = function(){ W.timers.filter(function(t){ return t.live && !t.rep; }).forEach(function(t){ t.live = false; t.fn(); }); };
  W.bulk = bulk; W.body = body;
  /* 화면에 남은 「되돌리기」 — 실제 DOM 의 querySelectorAll('[data-undo]') 자리. 가짜는 innerHTML 글을 센다 */
  W.undoCount = function(){
    var n = 0;
    function walk(e){ if ((e._html || '').indexOf('data-undo') >= 0) n++; e.children.forEach(walk); }
    walk(bulk); walk(body); return n;
  };
  W.posts = function(){ return W.calls.filter(function(c){ return c.o && c.o.method === 'POST'; }); };
  return W;
}
function flush(){ return new Promise(function(r){ setImmediate(r); }).then(function(){ return new Promise(function(r){ setImmediate(r); }); }); }
"""


def _run(scenario):
    return _node(f"var SRC = {json.dumps(ui.DECIDE_JS)};\n" + _HARNESS
                 + "(async function(){\n" + scenario + "\n})().then(function(r){"
                   "console.log(JSON.stringify(r)); }, function(e){ console.error(e && e.stack || e); process.exit(3); });")


def test_bulk_waits_grace_then_posts_once_and_reloads():
    """결정 8 — 일괄 단추는 바로 보내지 않는다. 유예(카드 data-grace 초)가 끝나면 같은 폼을 JSON 으로 한 번 보낸다."""
    r = _run("""
      var w = boot(SRC);
      var ev = w.submit(w.form);
      var before = {prevented: ev.defaultPrevented, posts: w.posts().length, armed: w.armed(),
                    pend: w.rows.map(function(x){ return x.classList.contains('pend'); })};
      w.fire();
      var c = w.posts()[0];
      c.res({ok: true, status: 200, json: function(){ return Promise.resolve({ok: [11, 13], fail: [], open_left: 1, resume: ''}); }});
      await flush();
      return {before: before, n: w.posts().length, url: c.url, accept: c.o.headers.Accept, reloads: w.reloads,
              stored: JSON.parse(w.store['wd.decres']).ok};""")
    assert r["before"] == {"prevented": True, "posts": 0, "armed": [10000], "pend": [True, True]}
    assert r["n"] == 1 and r["url"] == "/issues/7/decisions/accept-proposals"
    assert r["accept"] == "application/json"
    assert r["reloads"] == 1 and r["stored"] == ["7.1", "7.2"]


def test_grace_comes_from_card_attribute():
    r = _run("var w = boot(SRC, {grace: '3'}); w.submit(w.form); return {armed: w.armed()};")
    assert r["armed"] == [3000]


def test_undo_cancels_without_sending():
    """결정 25 — 「되돌리기」(줄·토스트 같은 동작)는 보류를 거두고 아무것도 보내지 않는다."""
    r = _run("""
      var w = boot(SRC); w.submit(w.form);
      w.emit(w.doc, 'click', {target: w.undoBtn()});
      w.fire();
      return {posts: w.posts().length, beacons: w.beacons.length, armed: w.armed(),
              pend: w.rows.map(function(x){ return x.classList.contains('pend'); }), hidden: w.form.hidden};""")
    assert r == {"posts": 0, "beacons": 0, "armed": [], "pend": [False, False], "hidden": False}


def test_page_hide_sends_beacon_with_form_body():
    """구현 계약 — 유예 중 화면이 가려지면 sendBeacon(FormData — 토큰은 본문)으로 바로 보낸다."""
    r = _run("""
      var w = boot(SRC); w.submit(w.form);
      w.doc.hidden = true; w.emit(w.doc, 'visibilitychange');
      w.fire();
      return {beacons: w.beacons, posts: w.posts().length};""")
    assert r == {"beacons": [{"url": "/issues/7/decisions/accept-proposals", "form": True}], "posts": 0}


def test_single_answer_during_grace_beacons_pending_first():
    """결정 28 — 유예 중 단건 답이 나가면 보류분을 beacon 으로 먼저 보내고, 단건 전체 POST 는 막지 않는다."""
    r = _run("""
      var w = boot(SRC); w.submit(w.form);
      var ev = w.submit(w.single);
      w.fire();
      return {beacons: w.beacons.length, prevented: ev.defaultPrevented, posts: w.posts().length};""")
    assert r == {"beacons": 1, "prevented": False, "posts": 0}


def test_single_answer_without_pending_is_untouched():
    """단건 답은 종전 전체 POST 다 — 유예가 없으면 아무것도 하지 않는다(구현 계약)."""
    r = _run("var w = boot(SRC); var ev = w.submit(w.single); return {p: ev.defaultPrevented, b: w.beacons.length, a: w.armed()};")
    assert r == {"p": False, "b": 0, "a": []}


def test_after_beacon_no_undo_handle_remains():
    """리뷰 지적 2 — beacon 으로 이미 보냈으면 「되돌리기」가 남으면 안 된다(눌러도 아무 일 없이 답·세션 발사는 이미 나갔다).
    줄은 「N건 보냈다 — 되돌리려면 아래 기록의 「답 고치기」」로 바뀐다."""
    r = _run("""
      var w = boot(SRC); w.submit(w.form);
      var before = w.undoCount();
      w.doc.hidden = true; w.emit(w.doc, 'visibilitychange');
      var line = w.bulk.children.filter(function(c){ return c.className === 'pendbar'; })[0];
      return {before: before, after: w.undoCount(), beacons: w.beacons.length, line: line && line.innerHTML};""")
    assert r["before"] >= 1 and r["after"] == 0 and r["beacons"] == 1
    assert "2건 보냈다 — 되돌리려면 아래 기록의 「답 고치기」" in r["line"]


def test_the_sent_line_of_a_folded_approval_card_says_what_went():
    """접힌 승인 카드에는 제안 한 줄(`.qs`)이 없다 — 떠난 뒤의 줄도 `data-said` 를 읽는다(이슈 #20794)."""
    r = _run("""
      var w = boot(SRC), r = w.rows[0], pl = null; delete r.sel['.qs']; r.setAttribute('data-said', '이대로 승인 · 나머지');
      w.submit(w.form); pl = r.children.filter(function(c){ return c.className === 'pendline'; })[0]; r.sel['.pendline'] = pl;
      w.doc.hidden = true; w.emit(w.doc, 'visibilitychange');
      return {html: pl.innerHTML};""")
    assert r["html"].endswith("보냈다 · 이대로 승인 · 나머지</span>")


def test_beacon_refused_falls_back_to_keepalive_fetch_not_form_submit():
    """리뷰 minor — beacon 이 못 실리면 폼을 submit() 하지 않는다(단건 답 제출과 부딪혀 보류분이 사라질 수 있다).
    keepalive fetch 로 보낸다."""
    r = _run("""
      var w = boot(SRC, {beaconFails: true}); w.submit(w.form);
      var ev = w.submit(w.single);
      var c = w.posts()[0];
      return {native: w.nativeSubmits.length, posts: w.posts().length, keepalive: !!(c && c.o.keepalive),
              url: c && c.url, prevented: ev.defaultPrevented};""")
    assert r == {"native": 0, "posts": 1, "keepalive": True,
                 "url": "/issues/7/decisions/accept-proposals", "prevented": False}


def test_server_error_reason_is_shown_not_connection_lost():
    """리뷰 minor — 403·413 은 「연결이 끊겼다」가 아니라 서버가 준 이유를 보인다."""
    r = _run("""
      var w = boot(SRC); w.submit(w.form); w.fire();
      var c = w.posts()[0];
      c.res({ok: false, status: 403, json: function(){ return Promise.resolve({error: '토큰 불일치'}); }});
      await flush();
      var err = w.rows[0].children.filter(function(x){ return x.className === 'err'; })[0];
      return {err: err && err.innerHTML, reloads: w.reloads};""")
    assert "토큰 불일치" in r["err"] and "연결이 끊겼다" not in r["err"] and r["reloads"] == 0


_FRESH_STUB = """
      var log = [];
      w.win.wdFresh = {pendPut: function(i, d){ log.push('put ' + i + ' ' + d); },
                       pendDone: function(d){ log.push('done ' + d); }};
"""
_PENDLINES = ("w.rows.map(function(r){ var p = r.children.filter(function(c){ return c.className === 'pendline'; })[0];"
              " return p ? p.innerHTML : null; })")


def test_bulk_marks_rows_sending_and_undo_drops_pending():
    """#20004 설계 2.6 — 누른 즉시 행 글이 「답함 · 곧 보냄」(나가면 「보내는 중」, 이슈 #20024)이고 결정마다 보내는 중 칸에 든다. 되돌리기는 칸에서 뺀다."""
    r = _run("var w = boot(SRC);" + _FRESH_STUB + """
      w.submit(w.form);
      var pl = """ + _PENDLINES + """;
      var put = log.slice();
      w.emit(w.doc, 'click', {target: w.undoBtn()});
      return {pl: pl, put: put, after: log.slice(put.length)};""")
    assert all("답함 · 곧 보냄" in p for p in r["pl"]), r["pl"]
    assert r["put"] == ["put 7 11", "put 7 13"]
    assert r["after"] == ["done 11", "done 13"]


def test_bulk_success_stores_saved_time_and_drops_pending():
    r = _run("var w = boot(SRC);" + _FRESH_STUB + """
      w.submit(w.form); w.fire();
      var c = w.posts()[0];
      c.res({ok: true, status: 200, json: function(){ return Promise.resolve({ok: [11, 13], fail: [], open_left: 1}); }});
      await flush();
      var res = JSON.parse(w.store['wd.decres']);
      return {done: log.filter(function(x){ return x.indexOf('done') === 0; }), saved: typeof res.saved};""")
    assert r == {"done": ["done 11", "done 13"], "saved": "number"}


def test_bulk_failure_copy_and_drops_pending():
    r = _run("var w = boot(SRC);" + _FRESH_STUB + """
      w.submit(w.form); w.fire();
      w.posts()[0].rej(new Error('net'));
      await flush();
      var err = w.rows[0].children.filter(function(x){ return x.className === 'err'; })[0];
      return {err: err && err.innerHTML, done: log.filter(function(x){ return x.indexOf('done') === 0; })};""")
    assert r["err"].startswith("<span>못 보냈다 — 다시 눌러 주세요"), r["err"]
    assert "연결이 끊겼다" in r["err"]                         # 뒤 까닭은 그대로
    assert r["done"] == ["done 11", "done 13"]


def test_result_line_shows_saved_time():
    r = _run("""
      var w = boot(SRC);
      w.doc.querySelector = function(s){ return s.indexOf('.dz[') === 0 ? w.card : null; };
      w.store['wd.decres'] = JSON.stringify({iid: '7', at: Date.now(), saved: new Date(2026, 11, 6, 14, 3).getTime(),
                                             wait: '0', ok: ['7.1'], fail: [], left: 1});
      w.win._wdDecideApi.restore();
      return {box: w.card.sel['.resbox'].innerHTML};""")
    assert "저장됨 14:03" in r["box"], r["box"]


def test_bulk_without_fresh_namespace_still_works():
    """decide.js 는 셸보다 먼저 실린다 — window.wdFresh 가 없어도 일괄은 그대로 돈다."""
    r = _run("var w = boot(SRC); w.submit(w.form); return {pl: " + _PENDLINES + ", armed: w.armed()};")
    assert r["armed"] == [10000] and all("답함 · 곧 보냄" in p for p in r["pl"])


def test_typed_answer_is_not_covered_by_bulk(tmp_path, monkeypatch):
    """이슈 #20056 「손댄 답을 덮지 않는다」 — 정보 면에서 「선택지 밖 답」에 글을 쓰면 그 결정은 일괄에서 빠지고 건수가 준다. 지우면
    다시 든다. 일괄을 보낸 뒤 화면을 다시 읽어도 쓰던 글이 남는다. 진짜 카드를 크로미움으로 잰다."""
    import pathlib
    import decisions
    import issues
    import tracker
    pw = pathlib.Path(os.environ.get("PLAYWRIGHT_MODULE") or pathlib.Path.home() / "git/EdgeSquare/tests/e2e/node_modules/playwright")
    if not pw.is_dir() or not shutil.which("node"):
        pytest.skip("playwright 없음")
    conn = tracker.connect(tmp_path / "t.db")
    iid = tracker.create(conn, "글 쓰던 결정", size="S")
    for t in ("첫째", "둘째"):
        x = f"{tracker.DECISION_PREFIX} {t} — 1) 가로 간다 — 가가 된다 (권장, 쉽다) 2) 나로 간다 — 나가 된다 · 기본값(답 없으면): 없음 — 기다린다"
        issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, x), x)
    rows = conn.execute("SELECT * FROM issue_decision WHERE issue_id=? ORDER BY seq", (iid,)).fetchall()
    a, b = [r["id"] for r in rows]
    html = decisions.decision_area("TOK", iid, rows, on=False)
    js = f"{ui.DECSEND_JS}</script><script>{ui.DECIDE_JS}"
    page = tmp_path / "p.html"
    page.write_text(f"<!doctype html><meta charset=utf-8><body>{html}<script>{js}</script></body>")
    run = tmp_path / "r.cjs"
    run.write_text("""
const { chromium } = require(%s), fs = require('fs');
(async () => {
  const b = await chromium.launch(), p = await b.newPage(), posts = [], html = fs.readFileSync(%s, 'utf8');
  await p.route('http://t.test/**', r => {
    if (r.request().method() !== 'POST') return r.fulfill({ contentType: 'text/html', body: html });
    posts.push(r.request().postData());
    return r.fulfill({ contentType: 'application/json', body: JSON.stringify({ ok: [%d], fail: [], open_left: 1, resume: '' }) });
  });
  await p.goto('http://t.test/');
  const btn = () => p.locator('form.bulkf button').textContent(), box = '#dfree%d input[name=text]', out = [await btn()];
  await p.evaluate(() => document.querySelectorAll('details').forEach(d => { d.open = true; }));
  await p.fill(box, '내가 쓴 답'); out.push(await btn(), await p.locator('.bx').textContent());
  await p.fill(box, ''); out.push(await btn());
  await p.fill(box, '내가 쓴 답');
  await p.click('form.bulkf button'); await p.waitForTimeout(700);
  await Promise.all([p.waitForNavigation(), p.click('[data-now]')]);
  out.push(await p.inputValue(box), await btn());
  console.log(JSON.stringify({ out, posts })); await b.close();
})().catch(e => { console.error(e); process.exit(1); });
""" % (json.dumps(str(pw)), json.dumps(str(page)), b, a))
    r = subprocess.run(["node", str(run)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    o = got["out"]
    assert o[:2] == ["제안대로 2건 보내기", "제안대로 1건 보내기"] and "첫째은 쓰던 글이 있어 빠진다" in o[2]
    assert o[3] == "제안대로 2건 보내기"
    assert len(got["posts"]) == 1 and f"d={b}%3A1" in got["posts"][0] and f"d={a}%3A" not in got["posts"][0]
    assert o[4:] == ["내가 쓴 답", "제안대로 1건 보내기"]


def test_refresh_words_match_the_server(monkeypatch):
    """이슈 #20056 판단 14·31 — 빠진 결정이 생기면 `refresh` 가 단추와 건수 글을 다시 쓴다. 서버가 처음 그린 글과 같은 꼴이다."""
    import re
    import decisions
    monkeypatch.setattr(decisions, "BULK_GRACE_SECONDS", 7)

    def server(n):
        a = [({"id": k, "seq": k, "title": "t"}, {"suggest": {"kind": "opt", "opt": 1}}) for k in range(n)]
        h = decisions._bulk_html("tok", 7, a, [], on=False, kept="")
        return [re.search(r"<button[^>]*>(.*?)</button>", h).group(1), re.search(r'class="bn">(.*?)</span>', h).group(1)]
    r = _run("""
      var w = boot(SRC, {grace: '7'}), api = w.win._wdDecideApi, f = w.form.sel['button[type=submit]'],
          bn = w.card.sel['.bulkm'].sel['.bn'], out = [];
      function say(){ api.refresh(w.card); out.push([f.textContent, bn.textContent, f.disabled]); }
      say();
      w.rows[0].classList.add('edited'); say();
      w.rows[1].classList.add('failed'); say();
      return out;""")
    assert [x[:2] for x in r[:2]] == [server(2), server(1)]
    assert r[0][0] == "제안대로 2건 보내기" and "위에 보이는 답 2건이 나간다 · 7초 안에" in r[0][1]
    assert r[2][0] == "보낼 답이 없다" and r[2][2] is True and "0건" not in r[2][1]


def test_restored_page_reloads_after_its_second_frame():
    """뒤로 가기 캐시에서 돌아오면 다시 받되, 되살아난 그림이 선 뒤(두 번째 그림 틀)에 한 번만 — 미리 지어 둔 화면은
    첫 바이트가 0.01초라 바로 받으면 되살아난 그림이 서기 전에 문서가 갈린다(이슈 #20060 판 3)."""
    r = _run("""
      var w = boot(SRC), frames = [], out = {};
      w.win.requestAnimationFrame = function(f){ frames.push(f); return frames.length; };
      function frame(){ var q = frames; frames = []; q.forEach(function(f){ f(16); }); }
      w.emit(w.win, 'pageshow', {persisted: false}); out.notRestored = w.reloads;
      w.emit(w.win, 'pageshow', {persisted: true}); out.shown = w.reloads; out.armed = w.armed();
      frame(); out.one = w.reloads;
      frame(); out.two = w.reloads;
      w.fire(); out.fallback = w.reloads;
      return out;""")
    assert r == {"notRestored": 0, "shown": 0, "armed": [250], "one": 0, "two": 1, "fallback": 1}


def test_restored_hidden_page_reloads_at_quarter_second():
    """가려진 창은 그림 틀이 안 온다 — 0.25초에 받는다."""
    r = _run("""
      var w = boot(SRC);
      w.win.requestAnimationFrame = function(){ return 1; };
      w.emit(w.win, 'pageshow', {persisted: true}); var before = w.reloads;
      w.fire(); return [before, w.reloads];""")
    assert r == [0, 1]


def test_decide_pageshow_steps_aside():
    """셸 신선도(web/fresh.js)가 되살아난 화면을 받을 수 있으면(화면 받기 `wdFresh.refresh` 나 뿌리 `[data-fresh-root]`)
    decide.js 는 문서를 다시 싣지 않고 비켜선다 — 그 둘이 없을 때만 지금처럼 다시 싣는다(이슈 #20200 판 1)."""
    r = _run("""
      var out = {};
      function shown(w){ w.emit(w.win, 'pageshow', {persisted: true}); w.fire(); return w.reloads; }
      var a = boot(SRC); a.win.wdFresh = {refresh: function(){}}; out.refresh = shown(a);
      W.reloads = 0; W.timers = [];
      var b = boot(SRC); b.win.wdFresh = {};
      b.doc.querySelector = function(s){ return s === '[data-fresh-root]' ? new El('DIV') : null; }; out.root = shown(b);
      W.reloads = 0; W.timers = [];
      var c = boot(SRC); c.doc.querySelector = function(s){ return s === '[data-fresh-root]' ? new El('DIV') : null; };
      out.rootNoFresh = shown(c);
      W.reloads = 0; W.timers = [];
      var d = boot(SRC); d.win.wdFresh = {}; out.neither = shown(d);
      return out;""")
    assert r == {"refresh": 0, "root": 0, "rootNoFresh": 1, "neither": 1}


def test_decide_reopens_hash_decision_after_regrow():
    """뿌리를 간 뒤(`wd:regrown`)에도 주소 조각 `#d<번호>` 의 결정 접이를 다시 편다 — 다시 싣던 때와 같다."""
    r = _run("""
      var w = boot(SRC), det = new El('DETAILS'), row = new El('DIV');
      row.sel['details.more'] = det; det.open = false;
      w.doc.getElementById = function(id){ return id === 'd12' ? row : null; };
      w.loc.hash = '#d12';
      w.emit(w.doc, 'wd:regrown', {detail: {sel: '[data-fresh-root]'}});
      return det.open;""")
    assert r is True


def test_the_result_line_says_a_queued_issue_reads_the_answer_later():
    """API 자리를 기다리는 이슈(이슈 #20731) — 이어 발사 표식이 없어도 「꺼져 있다」고 말하지 않는다. 표식이 없고 줄에도 없으면 그대로다."""
    src = ui.DECIDE_JS
    fn = src[src.index("function resumeText(res){"):src.index("function result(card,res){")]
    got = _node(fn + "console.log(JSON.stringify([['queued','0'],['queued','1'],['','0']].map(function(x){return resumeText({resume:x[0],wait:x[1]});})));")
    assert got[0] == got[1] and "뜨는 세션이 답을 읽는다" in got[0] and "꺼져 있어" in got[2]
