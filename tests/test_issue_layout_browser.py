"""이슈 목록 짜임 「세 열」·「시간 순 한 줄」의 손맛(이슈 #20762) — 진짜 콘솔을 브라우저로 열어 잰다.

「세 열」은 목록이 900px 보다 좁으면 열 하나와 탭 셋이다. 고른 탭은 새로 고침과 목록 갱신을 넘기고, 주소가 가리킨 행의 열이 열리고, 거르는 동안에는 맞는
이슈가 어느 열에 있든 보인다. 앱의 관제소 이름은 보이는 첫 줄에 선다. 시간이 아니라 화면의 상태를 기다린다. 브라우저가 없으면 건너뛴다."""
import json
import os
import subprocess

import pytest

import tracker
from test_decpanel_js import PW, needs_browser
from test_phone_top import FIX, live, repo  # noqa: F401 — 시험 콘솔(고정 자료 심기·바깥 연결 막이)을 그대로 쓴다

MINE, FRESH, DONE = "폰 위쪽 시험 이슈", "폰 위쪽 시험 대화", "이미 끝난 이슈"      # 앞의 둘은 고정 자료다 — 결정이 붙은 이슈와 띄운 적 없는 이슈
JS = r"""
import fs from 'node:fs';
import { chromium } from '__PW__';
const S = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), out = {};
const b = await chromium.launch();
// 열이 그려질 때마다 어느 열이 섰나 적는다 — 한 틀이라도 다른 열이 서면 남는다
const watch = () => { window.__cols = []; const f = () => { const c = [...document.querySelectorAll('[data-c]')].filter((x) => x.getClientRects().length).map((x) => x.dataset.c).join();
  if (c && window.__cols.at(-1) !== c) window.__cols.push(c); requestAnimationFrame(f); }; requestAnimationFrame(f); };
async function open(path, { w = 1024, h = 800, touch = false, nat = null } = {}) {
  const c = await b.newContext({ viewport: { width: w, height: h }, hasTouch: touch, isMobile: touch });
  await c.addCookies([{ name: 'wd_stage', value: '0', url: S.base }]);
  await c.addInitScript(watch);
  if (nat) await c.addInitScript(`window.wdNative=${JSON.stringify(nat)};window.ReactNativeWebView={postMessage:function(){}};`);
  const p = await c.newPage(); p.setDefaultTimeout(30000);
  await p.goto(S.base + path, { waitUntil: 'load' });
  return p;
}
const state = (p) => p.evaluate(() => {
  const vis = (e) => !!e && e.getClientRects().length > 0, a = document.activeElement;
  return { cols: [...document.querySelectorAll('[data-c]')].filter(vis).map((x) => x.dataset.c), sel: [...document.querySelectorAll('[data-ct][aria-selected=true]')].map((x) => x.dataset.ct),
    stop: [...document.querySelectorAll('[data-ct]:not([tabindex="-1"])')].map((x) => x.dataset.ct), tabs: vis(document.querySelector('.wf-ct')), at: a && a.dataset ? a.dataset.ct || a.dataset.key || '' : '',
    mem: localStorage.getItem('wd.wcol'), rows: [...document.querySelectorAll('.wf-list .wf-row[data-title]')].filter(vis).map((x) => x.dataset.title), over: document.documentElement.scrollWidth - innerWidth };
});
const col = (p, k) => p.waitForFunction((k) => [...document.querySelectorAll('[data-c]')].filter((x) => x.getClientRects().length).map((x) => x.dataset.c).join() === k, k);
const row = (t) => `.wf-list .wf-row[data-title="${t}"]`;

async function tabs() {                                     // 폰에서 고른 탭 — 새로 고침과 목록 갱신을 넘긴다
  const p = await open('/issues', { w: 390, touch: true }), o = {};
  await col(p, 'now'); o.first = await state(p);
  o.box = await p.evaluate(() => { const r = document.querySelector('.wf-ct').getBoundingClientRect(), t = [...document.querySelectorAll('[data-ct]')].map((x) => x.getBoundingClientRect()); return { left: r.left, right: innerWidth - r.right, h: t.map((x) => x.height), w: t.map((x) => x.width) }; });
  await p.tap('[data-ct=next]'); await col(p, 'next'); o.picked = await state(p);
  await p.reload({ waitUntil: 'load' }); await col(p, 'next'); o.reloaded = await state(p); o.seen = await p.evaluate(() => window.__cols);
  await p.evaluate(() => { document.querySelector('.wf-list').dataset.old = '1'; window._wfAnswered(null); });
  await p.waitForSelector('.wf-list:not([data-old]) .wf-ct', { state: 'attached' }); o.pulled = await state(p); o.seen2 = await p.evaluate(() => window.__cols);
  await p.context().close(); return o;
}
async function jump() {                                     // 주소가 가리킨 행이나 묶음의 열이 열린다. 기억은 안 바뀐다
  const p = await open('/issues#sel=issue-' + S.fresh), o = {};
  await col(p, 'next'); o.sel = await state(p);
  await p.evaluate(() => { location.hash = '#wf-g-me'; }); await col(p, 'now'); o.group = await state(p);
  await p.context().close(); return o;
}
async function filter() {                                   // 안 고른 탭의 이슈도 보인다 — 서버 답이 오기 전에도(답을 붙잡아 둔다), 온 뒤에도
  const p = await open('/issues'), o = {}; let go; const held = new Promise((r) => { go = r; });
  await p.click('[data-ct=next]'); await col(p, 'next');
  await p.route(/\/issues\/flow\?.*q=/, async (r) => { await held; await r.continue(); });
  const box = p.locator('input[type=search]').locator('visible=true').first();
  await box.fill(S.mine); await p.waitForSelector(row(S.mine)); o.typed = await state(p);
  go(); await p.waitForSelector('.wf-list[data-q]'); await p.waitForSelector(row(S.mine)); o.served = await state(p);
  await box.fill(''); await p.waitForSelector('.wf-list:not([data-q]):not([data-lq]) .wf-ct'); await col(p, 'next'); o.cleared = await state(p);
  await p.context().close(); return o;
}
async function keys() {                                     // 탭의 화살표, 그리고 j 는 안 선 열의 행을 안 밟는다
  const p = await open('/issues'), o = { at: [] };
  await col(p, 'now'); await p.focus('[data-ct=now]');
  for (const k of ['ArrowRight', 'ArrowRight', 'ArrowRight', 'ArrowLeft', 'ArrowLeft', 'ArrowLeft']) { await p.keyboard.press(k); const s = await state(p); o.at.push([s.at, s.cols.join(), s.sel.join(), s.stop.join()]); }
  o.rows = [];
  for (let i = 0; i < 6; i++) { await p.keyboard.press('j'); o.rows.push(await p.evaluate(() => { const c = document.activeElement.closest('[data-c]'); return c && document.activeElement.getClientRects().length ? c.dataset.c : ''; })); }
  o.end = await state(p); await p.context().close(); return o;
}
async function narrow() {                                   // 넓으면 세 열, 좁아지면 마지막으로 만진 열과 탭
  const p = await open('/issues', { w: 1280 }), o = {};
  await col(p, 'now,next,end'); o.wide = await state(p);
  await p.keyboard.press('j'); await p.keyboard.press('j'); o.key = (await state(p)).at; await p.setViewportSize({ width: 1024, height: 800 }); await col(p, 'next'); o.narrow = await state(p);
  await p.setViewportSize({ width: 1280, height: 800 }); await col(p, 'now,next,end'); o.back = await state(p);
  await p.context().close(); return o;
}
async function names() {                                    // 앱의 관제소 이름 — 보이는 첫 줄의 남는 자리에 서고, 글자도 단추도 안 덮고 줄도 안 키운다
  const o = {}, spots = S.layout === 'cols' ? ['now', 'next', 'end'] : ['time'];
  const measure = (p) => p.evaluate(() => {
    const L = document.querySelector('[data-app-name]'), r = [...document.querySelectorAll('[data-app-name-room]')].find((x) => x.getClientRects().length), b = r.getBoundingClientRect(), g = document.createRange(), over = [];
    const l = L && L.getClientRects().length ? L.getBoundingClientRect() : null; g.selectNodeContents(r);
    if (l) for (const q of g.getClientRects()) if (q.width && q.left < l.right && q.right > l.left && q.top < l.bottom && q.bottom > l.top) over.push([q.left, q.right]);
    return { name: l && L.textContent, inside: !!l && l.top >= b.top - 1 && l.bottom <= b.bottom + 1 && l.right <= b.right, over, h: b.height, wide: document.documentElement.scrollWidth - innerWidth };
  });
  for (const k of spots) {
    const one = {};
    for (const many of [false, true]) {
      const p = await open('/issues', { w: 390, touch: true, nat: { v: 1, many, name: '집' } });
      if (S.layout === 'cols' && k !== 'now') await p.tap(`[data-ct=${k}]`);
      if (S.layout === 'cols') await col(p, k);
      if (many) await p.waitForFunction(() => { const L = document.querySelector('[data-app-name]'), r = [...document.querySelectorAll('[data-app-name-room]')].find((x) => x.getClientRects().length); if (!L || !r || !L.getClientRects().length) return false; const a = L.getBoundingClientRect(), b = r.getBoundingClientRect();
        const e = r.querySelector(':scope > a, :scope > button'), x = e && e.getClientRects().length ? e.getBoundingClientRect().left : Infinity;      // 첫 줄의 높이는 탭마다 같아, 줄 끝 단추 앞으로 다시 설 때까지 기다린다
        return a.top >= b.top - 1 && a.bottom <= b.bottom + 1 && a.right <= x; });
      one[many ? 'many' : 'one'] = await measure(p); await p.context().close();
    }
    o[k] = one;
  }
  return o;
}
async function stray() {                                    // 목록 밖의 `data-c`(화면 마킹의 모서리 손잡이)는 열을 안 바꾼다
  const p = await open('/issues'), o = {};
  await p.click('[data-ct=next]'); await col(p, 'next');
  await p.evaluate(() => { const b = document.createElement('button'); b.id = 'stray'; b.dataset.c = 'se'; b.style.cssText = 'position:fixed;left:0;bottom:0;z-index:99999;width:40px;height:40px'; document.body.append(b); });
  await p.focus('#stray'); await p.click('#stray'); await p.evaluate(() => document.querySelector('#stray').remove()); o.after = await state(p);
  await p.context().close(); return o;
}
async function moved() {                                    // 초점 둔 행이 갱신으로 안 선 열에 갔다 — 열은 그대로고 초점은 고른 탭이 받는다
  const p = await open('/issues'), o = {};
  await p.click('[data-ct=next]'); await col(p, 'next');
  for (let i = 0; i < 8 && !(await p.evaluate((t) => document.activeElement.dataset.title === t, S.freshTitle)); i++) await p.keyboard.press('j');
  o.before = await state(p);
  await p.route(/\/issues\/flow/, async (r) => { const a = await r.fetch(), t = await a.text(); await r.fulfill({ response: a, body: t.replace('data-c="now"', 'data-c="x"').replace('data-c="next"', 'data-c="now"').replace('data-c="x"', 'data-c="next"') }); });
  await p.evaluate(() => { document.querySelector('.wf-list').dataset.old = '1'; window._wfAnswered(null); });
  await p.waitForSelector('.wf-list:not([data-old]) .wf-ct', { state: 'attached' }); await p.waitForFunction(() => document.activeElement !== document.body); o.after = await state(p);
  await p.context().close(); return o;
}
const all = { tabs, jump, filter, keys, narrow, names, stray, moved };
for (const k of S.do) out[k] = await all[k]();
await b.close(); console.log(JSON.stringify(out));
"""


def _run(live, tmp_path, layout, *do):
    """끝난 이슈 하나를 더 심고 짜임을 고른 뒤 `do` 의 장면을 잰다."""
    conn = tracker.connect()
    try:
        done = tracker.create(conn, DONE, body="본문", state="doing", size="S")
        tracker.update(conn, done, state="done")
        tracker.setting_set(conn, "issues.layout", layout)
        conn.commit()
    finally:
        conn.close()
    spec, js = tmp_path / "spec.json", tmp_path / "layout.mjs"
    spec.write_text(json.dumps({"base": live.base, "layout": layout, "do": do, "fresh": FIX["talk"], "mine": MINE, "freshTitle": FRESH}), encoding="utf-8")
    js.write_text(JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(spec)], capture_output=True, text=True, timeout=300, env={**os.environ, "HOME": os.path.expanduser("~")})
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
def test_the_picked_tab_stays_and_an_address_opens_its_column(live, tmp_path):
    got = _run(live, tmp_path, "cols", "tabs", "jump")
    t = got["tabs"]
    assert t["first"]["cols"] == t["first"]["sel"] == ["now"] and t["first"]["tabs"] and MINE in t["first"]["rows"]      # 처음은 「지금」
    assert (t["box"]["left"], t["box"]["right"]) == (12, 12) and min(t["box"]["h"]) >= 44 and max(t["box"]["w"]) - min(t["box"]["w"]) < 2
    for k in ("picked", "reloaded", "pulled"):
        s = t[k]
        assert s["cols"] == s["sel"] == s["stop"] == ["next"] and s["mem"] == "next" and FRESH in s["rows"] and MINE not in s["rows"], (k, s)
        assert s["over"] == 0, (k, s)
    assert t["seen"] == t["seen2"] == ["next"]                                         # 다시 열 때도 갈아 끼울 때도 다른 열이 한 번도 안 섰다
    j = got["jump"]
    assert j["sel"]["cols"] == j["sel"]["sel"] == ["next"] and FRESH in j["sel"]["rows"] and j["group"]["cols"] == j["group"]["sel"] == ["now"]
    assert j["sel"]["mem"] is None and j["group"]["mem"] is None                       # 주소가 연 열은 기억하지 않는다


@needs_browser
def test_a_filter_shows_every_match_whatever_tab_is_picked(live, tmp_path):
    f = _run(live, tmp_path, "cols", "filter")["filter"]
    for k in ("typed", "served"):
        assert f[k]["rows"] == [MINE] and not f[k]["tabs"], (k, f[k])
    assert f["cleared"]["cols"] == f["cleared"]["sel"] == ["next"] and f["cleared"]["tabs"] and FRESH in f["cleared"]["rows"]


@needs_browser
def test_the_keys_and_the_width_choose_the_column(live, tmp_path):
    got = _run(live, tmp_path, "cols", "keys", "narrow")
    k, n = got["keys"], got["narrow"]
    assert k["at"] == [[c] * 4 for c in ("next", "end", "end", "next", "now", "now")]      # 초점, 선 열, 고른 탭, Tab 이 서는 탭이 함께 간다
    assert set(k["rows"]) == {"now"} and k["end"]["cols"] == ["now"]
    assert n["wide"]["cols"] == ["now", "next", "end"] and not n["wide"]["tabs"] and {MINE, FRESH, DONE} <= set(n["wide"]["rows"])
    assert n["key"] == f"issue-{FIX['talk']}" and n["narrow"]["cols"] == n["narrow"]["sel"] == ["next"] and n["narrow"]["tabs"]
    assert not n["back"]["tabs"] and [n[x]["over"] for x in ("wide", "narrow", "back")] == [0, 0, 0]


@needs_browser
@pytest.mark.parametrize("layout", ["cols", "time"])
def test_the_app_name_stands_in_the_first_visible_line(live, tmp_path, layout):
    got = _run(live, tmp_path, layout, "names")["names"]
    assert list(got) == (["now", "next", "end"] if layout == "cols" else ["time"])
    for k, r in got.items():
        assert r["one"]["name"] is None, (k, r)
        assert r["many"]["name"] == "집" and r["many"]["inside"] and r["many"]["over"] == [], (k, r)
        assert r["many"]["h"] == r["one"]["h"] and r["many"]["wide"] == 0, (k, r)


@needs_browser
def test_nothing_outside_the_list_and_no_refresh_changes_the_picked_column(live, tmp_path):
    got = _run(live, tmp_path, "cols", "stray", "moved")
    after = got["stray"]["after"]
    assert (after["cols"], after["sel"], after["stop"]) == (["next"], ["next"], ["next"])
    before, after = got["moved"]["before"], got["moved"]["after"]
    assert before["at"].startswith("issue-") and FRESH in before["rows"]
    assert FRESH not in after["rows"] and (after["cols"], after["at"]) == (["next"], "next")
