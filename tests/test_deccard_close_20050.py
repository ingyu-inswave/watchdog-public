"""결정 답을 보내면 대화 결정 카드가 바로 닫힌다(이슈 #20050) — 열린 결정이 더 있으면 바로 다음 장, 없으면 카드를 닫고 그 답은 카드 밖
줄(`.dc-outs`)에서 10초 되돌리기·지금 보내기·올린 양·저장됨·못 보냄을 보인다. 실제 스크립트를 브라우저에서 시계를 멈춰 놓고 잰다.

장마다 바로 보내는 길이라 밀어 두지 않은 결정은 하나이고 나머지 둘은 밀어 두었다 — 여럿을 골라 한 번에 보내는 길(이슈 #20056)과 「제안대로
고르기」는 tests/test_deccard_answer_all_20056.py 가 잰다."""
import json
import os
import subprocess

import pytest

import tracker
import ui
from test_deccard_2403 import conn, live  # noqa: F401 — fixture
from test_decision_minor_2403p3 import PW, needs_browser

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), O = 'https://wd.test', out = {}, [A, B, C] = P.ids.map(String);
const b = await chromium.launch(), wait = (ms) => new Promise((r) => setTimeout(r, ms));
/* 서버 대역 — 받은 답을 기억해 조각에 답함으로 싣고, 열린 것이 없으면 빈 조각이다. say: 다음 POST 를 어떻게 받나 */
async function open(hash = '#dec-' + A, live = false) {
  const as = (h) => live ? h.replace('data-live="0"', 'data-live="1"') : h;
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 } });
  const log = { posts: [], done: new Set(), say: 'ok', hold: null, r302: {} };
  const card = () => [A, B, C].every((d) => log.done.has(d)) ? ''
    : P.card.replace(/data-did="(\d+)"([^>]*?)data-state="open"/g, (m, d, x) => log.done.has(d) ? `data-did="${d}"${x}data-state="answered"` : m);
  await ctx.route('**/*', async (route) => {
    const q = route.request(), u = new URL(q.url()), html = (body) => route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
    if (q.method() === 'POST') {
      const img = /multipart/.test(q.headers()['content-type'] || ''), f = img ? null : new URLSearchParams(q.postData());
      log.posts.push([u.pathname.split('/').slice(-2).join('/'), f ? [...f].filter((x) => x[0] !== 'token').map((x) => x.join('=')).join('&') : 'img']);
      if (log.hold) await log.hold;
      if (log.say === 'cut') return route.abort();
      if (u.pathname.endsWith('/answer')) {
        if (log.say === 'bad') return route.fulfill({ status: 409, contentType: 'text/plain; charset=utf-8', body: '서버가 막았다' });
        const k = log.posts[log.posts.length - 1][0]; log.done.add(k.split('/')[0]); log.r302[k] = (log.r302[k] || 0) + 1;
        return route.fulfill({ status: 302, headers: { location: '/decisions' } });
      }
      const ds = f.getAll('d').map((x) => x.split(':')[0]), no = log.say === 'half' ? ds.slice(1) : [];
      const ok = ds.filter((d) => !no.includes(d)); ok.forEach((d) => log.done.add(d));
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: ok.map(Number),
        fail: no.map((d, i) => ({ id: +d, why: i ? '제안이 바뀌었다' : '이미 답했다' })) }) });
    }
    if (u.pathname.endsWith('/talk/deccard')) { if (log.slow) await log.slow; return html(as(card())); }
    if (u.pathname === '/decisions') return html('ok');
    return html(as(P.page));
  });
  const page = await ctx.newPage(); await page.clock.install();
  page.on('pageerror', (e) => { (out.errors = out.errors || []).push(String(e)); });
  await page.addInitScript(() => { window.__b = []; navigator.sendBeacon = (u) => { window.__b.push(u); return true; };
    /* __pend: 페이지가 건 요청 중 아직 안 끝난 수 — tests/test_deccard_answer_all_20056.py 와 같은 기다림이다(이슈 #20160 → #20304).
       화면이 그 답을 다 읽고 뒤 처리(열림 확인 GET 뒤 저장 POST 걸기 포함)를 마친 다음 매크로태스크에서 내린다. 가짜 시계가 못 잡는
       MessageChannel 로 미룬다 — 그 사이 새 요청은 이미 수를 올렸다. 화면이 끊으면(signal) 바로 내린다.
       `redirect: 'follow'` 를 적은 keepalive POST(하나짜리 답)는 route 가 걸린 컨텍스트에서 대역이 302 로 답하면 답이 영영 안 올 수
       있다 — 그것은 __ka 에 주소별로 따로 세고, 대역이 302 로 답한 몫(log.r302)만큼은 요청 기록에 닿은 것으로 끝낸다. 409·끊김은
       이 대역에서 답이 온다(실측 100ms 안) — 화면이 「못 보냈다」를 그릴 때까지 센다. JSON 답 keepalive POST 는 끝까지 센다 */
    const key = (u) => new URL(u, location.href).pathname.split('/').slice(-2).join('/');
    window.__pend = 0; window.__ka = {}; window.__kr = {}; const done = () => { window.__pend--; };
    const later = () => new Promise((ok) => { const ch = new MessageChannel(); ch.port1.onmessage = () => ok(); ch.port2.postMessage(0); });
    const f = window.fetch; window.fetch = (u, o) => {
      const ka = !!(o && o.method === 'POST' && o.keepalive && o.redirect === 'follow'), k = key(u);
      if (ka) window.__ka[k] = (window.__ka[k] || 0) + 1; else window.__pend++;
      let once = false; const end = () => { if (!once) { once = true; if (ka) window.__ka[k]--; else done(); } };
      if (o && o.signal) o.signal.addEventListener('abort', end, { once: true });
      const p = f(u, o);
      p.then(async (r) => {                       /* 화면의 then 보다 먼저 선다 — 본문 읽기를 가로채 그 끝을 안다 */
        let used = null; if (ka && r.redirected) window.__kr[k] = (window.__kr[k] || 0) + 1;   /* 302 답이 왔으면 302 몫에서도 뺀다 */
        for (const m of ['text', 'json', 'arrayBuffer', 'blob']) { const g = r[m].bind(r); r[m] = () => (used = g()); }
        await r.clone().arrayBuffer().catch(() => {}); await later();
        if (used) { await used.catch(() => {}); await later(); }
      }).catch(() => later()).then(end, end);
      return p; };
    const xs = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send = function (b) { window.__pend++; this.addEventListener('loadend', () => later().then(done), { once: true }); return xs.call(this, b); }; });
  await page.goto(`${O}/issues/${P.iid}/talk${hash}`);
  if (hash) await page.waitForSelector('#deccard:not([hidden])');
  await page.clock.pauseAt(new Date(Date.now() + 60000));
  const st = () => page.evaluate(() => {
    const c = document.querySelector('#deccard'), on = !!c && !c.hidden, a = on ? c.querySelector('article:not([hidden])') : null;
    return { on, did: a ? a.dataset.did : '', rows: [...document.querySelectorAll('.dc-out')].map((x) => x.querySelector('.t').textContent.replace(/\s+/g, ' ')),
             btns: [...document.querySelectorAll('.dc-out')].map((x) => [...x.querySelectorAll('button')].map((y) => y.textContent)),
             left: on ? c.getAttribute('aria-label').replace(/\D/g, '') : '', pick: a ? [...a.querySelectorAll('input:checked')].map((x) => x.value).join() : '',
             text: on ? c.querySelector('[data-dc-text]').value : '', msg: on ? c.querySelector('[data-dc-msg]').textContent : '',
             end: (document.querySelector('.dc-doneline .t') || {}).textContent || '', beacons: window.__b.length };
  });
  const hit = (s, n = 0) => page.evaluate(([s, n]) => { const x = document.querySelectorAll(s)[n]; if (x) x.click(); return !!x; }, [s, n]);
  /* 요청이 다 돌아올 때까지(벽시계 15초 상한) 기다린 뒤 화면이 그 답을 그릴 틈. 대역이 일부러 붙든 요청(hold·slow)은 세지 않는다 —
     그 장면은 붙든 채로 시계를 돌린다 */
  const busy = async () => { if (log.hold || log.slow) return false; const [n, ka, kr] = await page.evaluate(() => [window.__pend, window.__ka, window.__kr]);
    return n > 0 || Object.entries(ka).some(([u, c]) => c > (log.r302[u] || 0) - (kr[u] || 0)); };
  const settle = async () => { for (let i = 0; i < 300 && await busy(); i++) await wait(50); await wait(90); };
  const run = async (ms) => { await page.clock.runFor(ms); await settle(); };
  return { ctx, page, log, st, hit, run, settle };
}
const S = {
  async one() {                                                    /* 셋을 차례로 — 바로 다음 장, 마지막은 바로 닫힘, 줄마다 따로 되돌리기 */
    const t = await open(); const r = {};
    await t.hit('[data-dc-go]'); r.first = await t.st();
    await t.hit('[data-dc-go]'); r.fast = await t.st();            /* 빠른 두 번 누름은 다음 결정에 닿지 않는다 */
    await t.run(1000); await t.page.evaluate((d) => document.querySelector(`input[name=d${d}_opt][value="2"]`).click(), B);
    await t.page.fill('[data-dc-text]', '덧글'); await t.hit('[data-dc-go]'); r.second = await t.st();
    await t.run(1000); await t.hit('[data-dc-go]'); r.third = await t.st(); r.sentBefore = t.log.posts.length;
    await t.hit('[data-dc-undo]', 1); r.undo = await t.st();       /* 가운데(B)만 되돌린다 — 고른 보기·쓴 글 그대로 */
    await t.run(8100); r.later = await t.st();                     /* A 는 나갔고 C 는 아직, B 는 안 나간다 */
    await t.run(10000); await t.run(5000); r.posts = t.log.posts; r.end = await t.st(); return [t, r];
  },
  async now() {                                                    /* 지금 보내기 — 0.6초 안은 무시, 겹쳐 눌러도 한 번 */
    const t = await open(); const r = {}; t.log.done.add(B); t.log.done.add(C);
    await t.page.reload(); await t.page.waitForSelector('#deccard:not([hidden])');
    await t.hit('[data-dc-go]'); r.closed = await t.st(); await t.run(500); await t.hit('[data-dc-now]'); await wait(100); r.fast = t.log.posts.length;
    await t.run(200); await t.hit('[data-dc-now]'); await t.hit('[data-dc-now]'); await t.settle(); r.saved = await t.st();
    await t.page.evaluate(() => window.dispatchEvent(new Event('pagehide'))); await t.run(20000);
    r.posts = t.log.posts.length; r.end = await t.st(); return [t, r];
  },
  async fail() {                                                   /* 끊김 — 어느 결정인지와 까닭, 다시 열면 쓰던 답 그대로 */
    const t = await open(); const r = {}; t.log.say = 'bad';
    await t.page.fill('[data-dc-text]', '내 글'); await t.hit('[data-dc-go]'); await t.run(10100); r.bad = await t.st();
    await t.run(30000); r.stays = (await t.st()).rows.length; await t.hit('[data-dc-reopen]'); r.reopen = await t.st();
    t.log.say = 'cut'; await t.hit('[data-dc-go]'); await t.run(10100); r.cut = await t.st(); return [t, r];
  },
  async gone() {                                                   /* 유예 동안 다른 곳에서 답했다 — 보내지 않고 줄로 알린다 */
    const t = await open(); const r = {};
    await t.page.fill('[data-dc-text]', '내 글'); await t.hit('[data-dc-go]'); t.log.done.add(A); await t.run(10100); r.st = await t.st();
    await t.run(30000); r.stays = (await t.st()).rows.length; r.posts = t.log.posts.length; await t.hit('[data-dc-close]'); r.closed = (await t.st()).rows; return [t, r];
  },
  async leave() {                                                  /* 줄 셋이 도는 중에 떠난다 — 저마다 beacon 하나, 뒤에 다시 안 나간다 */
    const t = await open(); const r = {};
    await t.hit('[data-dc-go]'); await t.run(700); await t.page.evaluate((d) => document.querySelector(`input[name=d${d}_opt][value="1"]`).click(), B);
    await t.hit('[data-dc-go]'); await t.run(700);
    await t.page.evaluate(() => { window.dispatchEvent(new Event('pagehide')); window.dispatchEvent(new Event('pagehide')); });
    r.st = await t.st(); t.log.done.add(A); t.log.done.add(B); await t.run(20000); r.end = await t.st(); r.posts = t.log.posts.length; return [t, r];
  },
  async checking() {                                               /* 열림을 재는 중에 떠난다 — beacon 하나, 잰 뒤 POST 없음 */
    const t = await open(); const r = {}; let go;
    await t.hit('[data-dc-go]'); await t.run(700); t.log.slow = new Promise((x) => { go = x; }); await t.hit('[data-dc-now]'); await wait(100); r.st = await t.st();
    await t.page.evaluate(() => window.dispatchEvent(new Event('pagehide'))); t.log.slow = null; go(); await wait(150); await t.run(20000);
    r.n = [t.log.posts.length, (await t.st()).beacons]; return [t, r];
  },
  async image() {                                                  /* 그림 답 — 카드는 닫히고 올리는 줄에 [그만], 그만두면 그림이 남은 장이 선다 */
    const t = await open(); const r = {}; let go; t.log.hold = new Promise((x) => { go = x; });
    const pic = { name: 'a.png', mimeType: 'image/png', buffer: Buffer.alloc(2048, 1) };
    await t.page.setInputFiles('[data-dc-pick]', pic); await t.hit('[data-dc-go]'); await wait(200); r.up = await t.st();
    await t.run(700); await t.hit('[data-dc-abort]'); r.stop = await t.st(); r.tiles = await t.page.locator('.dc-pic').count();
    t.log.say = 'cut'; go(); t.log.hold = null; await wait(150); await t.hit('[data-dc-go]'); await t.settle(); r.cut = await t.st(); await t.run(700);
    await t.hit('[data-dc-reopen]'); r.again = await t.page.locator('.dc-pic').count(); r.posts = t.log.posts.map((x) => x[1]); return [t, r];
  },
  async keep() {                                                   /* 앞 답이 받아져 카드를 다시 받아도 읽던 장·굴린 자리·쓰던 글이 그대로 */
    const t = await open(); const r = {};
    await t.hit('[data-dc-go]'); await t.run(700); await t.page.fill('[data-dc-text]', '쓰는 중');
    await t.page.evaluate(() => { document.querySelector('#deccard article:not([hidden])').dataset.mark = '1'; });
    await t.run(10000); await t.run(3000); r.mark = await t.page.evaluate(() => document.querySelector('#deccard article:not([hidden])').dataset.mark || '');
    r.st = await t.st(); r.first = await t.page.evaluate((d) => document.querySelector(`article[data-did="${d}"]`).dataset.state, A);
    r.order = await t.page.evaluate(() => [...document.querySelectorAll('article.dc-d')].map((x) => x.dataset.did)); return [t, r];
  },
  async line() {                                                   /* 다 답함 줄(이슈 #20435) — 산 세션이면 6초 뒤 걷히고 되살아나지 않는다 */
    const t = await open('', true); const r = {}; t.log.done.add(B); t.log.done.add(C);
    const line = () => t.page.evaluate(() => { const x = document.querySelector('.dc-doneline:not(.off)'); return x ? x.querySelector('.t').textContent : ''; });
    const go = async () => { await t.page.evaluate(() => document.querySelector('a.tk-dec').click()); await t.settle(); await t.hit('[data-dc-go]');
      await t.run(700); await t.hit('[data-dc-now]'); await t.settle(); await t.run(2000); await t.settle(); };
    await go(); r.on = await line(); await t.run(5000); r.mid = await line();
    await t.page.evaluate(() => document.querySelector('.dc-doneline').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })));
    await t.run(5000); r.touched = await line();                    /* 만지면 처음부터 다시 센다 */
    await t.run(1500); r.off = await line(); r.left = await t.page.locator('.dc-doneline').count();
    /* 옛 화면이 다시 떴다 — 서버가 옛 카드를 그린 쪽을 주고 조각이 그사이 답한 것을 알린다 */
    const old = () => t.page.evaluate(() => { const f = document.createElement('div'); f.className = 'sc-frag'; f.setAttribute('data-decs', ''); f.setAttribute('data-live', '1');
      const root = document.getElementById('sessionchat'); root.appendChild(f); root.dispatchEvent(new CustomEvent('tk:frag')); });
    await t.page.reload(); await t.run(100); await old(); await t.settle(); r.back = await line(); r.card = await t.page.locator('#deccard').count();
    t.log.done.delete(A); await t.page.reload(); await t.run(100); await go(); r.again = await line();                /* 다시 열어 다시 답했으면 다시 알린다 */
    await t.page.fill('#say', '쓰던 글'); await t.page.focus('#say'); await t.page.click('[data-dc-lineoff]'); r.x = await line();
    r.focus = await t.page.evaluate(() => document.activeElement.id + '|' + document.activeElement.value); return [t, r];
  },
  async wait() {                                                   /* 산 세션이 없으면 남고, 세션이 뜬 조각이 오면 걷힌다 */
    const t = await open(); const r = {}; t.log.done.add(B); t.log.done.add(C); await t.page.reload(); await t.page.waitForSelector('#deccard:not([hidden])');
    await t.hit('[data-dc-go]'); await t.run(700); await t.hit('[data-dc-now]'); await t.settle(); await t.run(2000); await t.settle();
    await t.run(60000); r.stays = (await t.st()).end;
    await t.page.evaluate(() => { const f = document.createElement('div'); f.className = 'sc-frag'; f.setAttribute('data-decs', ''); f.setAttribute('data-live', '1');
      const root = document.getElementById('sessionchat'); root.appendChild(f); root.dispatchEvent(new CustomEvent('tk:frag')); });
    await t.run(7000); r.off = (await t.st()).end; return [t, r];
  },
};
try { for (const k of Object.keys(S)) { const [t, r] = await S[k](); out[k] = r; await t.ctx.close(); } } finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture
def got(conn, live, tmp_path):  # noqa: F811
    iid = tracker.create(conn, "결정 셋", size="S")
    ids = [tracker.add_decision(conn, iid, title=t, body="배경", options=["가 안", "나 안"], default_opt=1) for t in ("첫째", "둘째", "셋째")]
    for did in ids[1:]:
        tracker.defer_decision(conn, did, True)
    conn.commit()
    _code, card = live.get(f"/issues/{iid}/talk/deccard")
    page = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<div id="sessionchat" class="talk" data-iid="{iid}"><div class="sc-dockwrap"><div class="sc-midslot"></div>'
            f'<div class="sc-decslot">{card}</div><a class="tk-dec" href="#dec" hidden>결정</a>'
            f'<form class="sc-form"><textarea id="say"></textarea></form></div></div><script>{ui.DECSEND_JS}</script><script>{ui.DECCARD_JS}</script>')
    (tmp_path / "p.json").write_text(json.dumps({"iid": iid, "ids": ids, "card": card, "page": page}), encoding="utf-8")
    js = tmp_path / "t.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    return iid, [str(d) for d in ids], json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
def test_card_closes_at_once_and_the_row_outside_carries_the_answer(got):
    iid, (a, b, c), r = got
    assert "errors" not in r, r["errors"]
    n = lambda k: f"결정 {iid}.{k}"                                    # noqa: E731

    o = r["one"]
    assert (o["first"]["did"], o["first"]["left"], o["first"]["rows"]) == (b, "2", [f"{n(1)} 제안대로 답함 10초 뒤 보냄"])
    assert o["first"]["btns"] == [["되돌리기", "지금 보내기"]]
    assert o["fast"]["did"] == b and len(o["fast"]["rows"]) == 1
    assert o["second"]["did"] == c and len(o["second"]["rows"]) == 2
    assert not o["third"]["on"] and len(o["third"]["rows"]) == 3 and o["sentBefore"] == 0
    assert (o["undo"]["on"], o["undo"]["did"], o["undo"]["pick"], o["undo"]["text"]) == (True, b, "2", "덧글")
    assert len(o["undo"]["rows"]) == 2 and o["undo"]["left"] == "1"
    assert "저장됨" in o["later"]["rows"][0] and "초 뒤 보냄" in o["later"]["rows"][1]
    assert [p[1] for p in o["posts"]] == [f"d={a}:1", f"d={c}:1"]
    assert (o["end"]["did"], o["end"]["text"], o["end"]["rows"], o["end"]["left"]) == (b, "덧글", [], "1")

    w = r["now"]
    assert not w["closed"]["on"] and w["fast"] == 0 and "저장됨" in w["saved"]["rows"][0] and w["saved"]["btns"] == [[]]
    assert w["posts"] == 1 and w["end"]["beacons"] == 0 and w["end"]["rows"] == [] and w["end"]["end"].startswith("결정 3건 답함")

    f = r["fail"]
    assert f["bad"]["rows"] == [f"{n(1)} 「첫째」 못 보냈다 — 서버가 막았다"] and f["bad"]["did"] == b and f["stays"] == 1
    assert (f["reopen"]["did"], f["reopen"]["text"], f["reopen"]["rows"]) == (a, "내 글", []) and "서버가 막았다" in f["reopen"]["msg"]
    assert "연결이 끊겼다" in f["cut"]["rows"][0]

    g = r["gone"]
    assert g["st"]["rows"] == [f"{n(1)} 「첫째」 다른 곳에서 이미 답했다 — 보내지 않았다"]
    assert g["stays"] == 1 and g["posts"] == 0 and g["closed"] == []

    v = r["leave"]
    assert v["st"]["beacons"] == 2 and all("떠날 때 보냈다" in x for x in v["st"]["rows"])
    assert v["posts"] == 0 and v["end"]["beacons"] == 2 and v["end"]["rows"] == [] and v["end"]["did"] == c

    h = r["checking"]
    assert "보내는 중" in h["st"]["rows"][0] and h["st"]["btns"] == [[]] and h["n"] == [0, 1]

    i = r["image"]
    assert i["up"]["did"] == b and "그림 1장 올리는 중" in i["up"]["rows"][0] and i["up"]["btns"] == [["그만"]]
    assert i["stop"]["did"] == a and i["tiles"] == 1 and i["stop"]["rows"] == [] and "멈췄다" in i["stop"]["msg"]
    assert "연결이 끊겼다" in i["cut"]["rows"][0] and i["again"] == 1 and i["posts"] == ["img", "img"]   # 받아진 그림 답은 사본 콘솔에서 잰다(302 는 대역이 못 흉내낸다)

    e = r["keep"]
    assert e["mark"] == "1" and (e["st"]["did"], e["st"]["text"], e["st"]["rows"]) == (b, "쓰는 중", [])
    assert e["first"] == "answered" and e["order"] == [a, b, c]

    q = r["line"]
    assert q["on"] == q["mid"] == q["touched"] == "결정 3건 답함 — 산 세션에 전했다"
    assert (q["off"], q["left"], q["back"], q["card"]) == ("", 0, "", 0)
    assert q["again"] == q["on"] and q["x"] == "" and q["focus"] == "say|쓰던 글"
    assert r["wait"]["stays"].startswith("결정 3건 답함") and r["wait"]["off"] == ""
