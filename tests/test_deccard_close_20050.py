"""결정 답을 보내면 대화 결정 카드가 바로 닫힌다(이슈 #20050) — 열린 결정이 더 있으면 바로 다음 장, 없으면 카드를 닫고 그 답은 카드 밖
줄(`.dc-outs`)에서 10초 되돌리기·지금 보내기·올린 양·저장됨·못 보냄을 보인다. 실제 스크립트를 브라우저에서 시계를 멈춰 놓고 잰다."""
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
async function open(hash = '#dec-' + A) {
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 } });
  const log = { posts: [], done: new Set(), say: 'ok', hold: null };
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
        log.done.add(u.pathname.split('/').slice(-2)[0]);
        return route.fulfill({ status: 302, headers: { location: '/decisions' } });
      }
      const ds = f.getAll('d').map((x) => x.split(':')[0]), no = log.say === 'half' ? ds.slice(1) : [];
      const ok = ds.filter((d) => !no.includes(d)); ok.forEach((d) => log.done.add(d));
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: ok.map(Number),
        fail: no.map((d, i) => ({ id: +d, why: i ? '제안이 바뀌었다' : '이미 답했다' })) }) });
    }
    if (u.pathname.endsWith('/talk/deccard')) { if (log.slow) await log.slow; return html(card()); }
    if (u.pathname === '/decisions') return html('ok');
    return html(P.page);
  });
  const page = await ctx.newPage(); await page.clock.install();
  page.on('pageerror', (e) => { (out.errors = out.errors || []).push(String(e)); });
  await page.addInitScript(() => { window.__b = []; navigator.sendBeacon = (u) => { window.__b.push(u); return true; }; });
  await page.goto(`${O}/issues/${P.iid}/talk${hash}`);
  await page.waitForSelector('#deccard:not([hidden])');
  await page.clock.pauseAt(new Date(Date.now() + 60000));
  const st = () => page.evaluate(() => {
    const c = document.querySelector('#deccard'), on = !!c && !c.hidden, a = on ? c.querySelector('article:not([hidden])') : null;
    return { on, did: a ? a.dataset.did : '', rows: [...document.querySelectorAll('.dc-out')].map((x) => x.querySelector('.t').textContent.replace(/\s+/g, ' ')),
             btns: [...document.querySelectorAll('.dc-out')].map((x) => [...x.querySelectorAll('button')].map((y) => y.textContent)),
             left: on ? c.querySelector('.dc-left').textContent : '', pick: a ? [...a.querySelectorAll('input:checked')].map((x) => x.value).join() : '',
             text: on ? c.querySelector('[data-dc-text]').value : '', msg: on ? c.querySelector('[data-dc-msg]').textContent : '',
             end: (document.querySelector('.dc-doneline .t') || {}).textContent || '', beacons: window.__b.length };
  });
  const hit = (s, n = 0) => page.evaluate(([s, n]) => { const x = document.querySelectorAll(s)[n]; if (x) x.click(); return !!x; }, [s, n]);
  const run = async (ms) => { await page.clock.runFor(ms); await wait(120); };
  return { ctx, page, log, st, hit, run };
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
    await t.run(200); await t.hit('[data-dc-now]'); await t.hit('[data-dc-now]'); await wait(200); r.saved = await t.st();
    await t.page.evaluate(() => window.dispatchEvent(new Event('pagehide'))); await t.run(20000);
    r.posts = t.log.posts.length; r.end = await t.st(); return [t, r];
  },
  async bulk() {                                                   /* 제안대로 3건 — 바로 닫히고, 되돌리면 누른 장이 다시 선다 */
    const t = await open('#dec-' + B); const r = {};
    await t.hit('[data-dc-all]'); r.closed = await t.st(); await t.hit('[data-dc-undo]'); r.undo = await t.st();
    await t.run(700); t.log.say = 'half'; await t.hit('[data-dc-all]'); await t.run(10100); r.half = await t.st();
    await t.run(2100); r.after = await t.st(); await t.hit('[data-dc-reopen]'); r.reopen = await t.st(); r.posts = t.log.posts.length; return [t, r];
  },
  async touched() {                                                /* 손댄 결정이 남으면 카드는 그 장으로 */
    const t = await open(); const r = {};
    await t.page.evaluate((d) => document.querySelector(`input[name=d${d}_opt][value="2"]`).click(), C);
    await t.hit('[data-dc-all]'); r.st = await t.st(); return [t, r];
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
    await t.hit('[data-dc-go]'); await t.run(700); await t.hit('[data-dc-go]'); await t.run(700);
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
    t.log.say = 'cut'; go(); t.log.hold = null; await wait(150); await t.hit('[data-dc-go]'); await wait(300); r.cut = await t.st(); await t.run(700);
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
};
try { for (const k of Object.keys(S)) { const [t, r] = await S[k](); out[k] = r; await t.ctx.close(); } } finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture
def got(conn, live, tmp_path):  # noqa: F811
    iid = tracker.create(conn, "결정 셋", size="S")
    ids = [tracker.add_decision(conn, iid, title=t, body="배경", options=["가 안", "나 안"], default_opt=1) for t in ("첫째", "둘째", "셋째")]
    conn.commit()
    _code, card = live.get(f"/issues/{iid}/talk/deccard")
    page = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<div id="sessionchat" class="talk" data-iid="{iid}"><div class="sc-dockwrap"><div class="sc-midslot"></div>'
            f'<div class="sc-decslot">{card}</div></div></div><script>{ui.DECSEND_JS}</script><script>{ui.DECCARD_JS}</script>')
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

    k = r["bulk"]
    assert not k["closed"]["on"] and k["closed"]["rows"] == ["제안대로 3건 답함 10초 뒤 보냄"]
    assert (k["undo"]["did"], k["undo"]["rows"], k["undo"]["left"]) == (b, [], "3")
    assert "제안대로 1건 저장됨" in "".join(k["half"]["rows"])
    assert [x.split(" — ")[0] for x in k["after"]["rows"]] == [f"{n(2)} 「둘째」 다른 곳에서 이미 답했다", f"{n(3)} 「셋째」 못 보냈다"]
    assert "제안이 바뀌었다" in k["after"]["rows"][1]
    assert k["reopen"]["did"] == c and "제안이 바뀌었다" in k["reopen"]["msg"] and k["posts"] == 1

    assert r["touched"]["st"]["did"] == c and r["touched"]["st"]["rows"] == ["제안대로 2건 답함 · 손댄 1건은 빠짐 10초 뒤 보냄"]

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
