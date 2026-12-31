"""이슈 상세 정보 면의 칸과 기록(web/idinfo.css, 이슈 #20621 판 3 작업 1·3, 결정 3·7·8·9·19) — 진짜 브라우저와 진짜 콘솔 라우트로 잰다.

칸 수는 창이 아니라 내용 폭으로 갈린다. 그래서 창 폭을 맞춰 `.id-wrap` 이 재려는 폭이 되게 한 뒤 잰다(레일과 여백은 셸 몫이라 여기서 외우지
않는다). Playwright·node 가 없으면 건너뛴다."""
import json
import os
import subprocess

import helpers
import tracker
import ui
from test_decpanel_js import PW, needs_browser
from test_idhead_js import live  # noqa: F401 — 콘솔을 띄우는 fixture

pytestmark = needs_browser
HOME = os.path.expanduser("~")

_JS = r"""
import { chromium } from '__PW__';
const [base, bare, asked, waiting] = process.argv.slice(2);
const b = await chromium.launch();
const errs = [];
async function open(iid, w, o = {}, hash = '') {
  const c = await b.newContext({ viewport: { width: w, height: 900 }, ...o }), p = await c.newPage();
  p.on('pageerror', e => errs.push(String(e)));
  await p.goto(`${base}/issues/${iid}${o.hasTouch ? '' : '?desk=0'}${hash}`);
  await p.waitForTimeout(80);
  return p;
}
const touch = { hasTouch: true, isMobile: true };
/* 내용 폭이 `want` 가 되는 창 폭으로 — 레일 폭이 창 폭에서 갈려 두 번 맞춘다 */
async function fit(p, want) {
  for (let i = 0; i < 4; i++) {
    const [w, at] = await p.evaluate(() => [innerWidth, document.querySelector('.id-wrap').getBoundingClientRect().width]);
    if (at === want) return;
    await p.setViewportSize({ width: Math.round(w + want - at), height: 900 });
    await p.waitForTimeout(50);
  }
}
const read = (p) => p.evaluate(() => {
  const g = document.querySelector('.id-grid'), cs = getComputedStyle(g), r = s => { const e = document.querySelector(s).getBoundingClientRect(); return [e.left, e.top, e.width, e.height].map(Math.round); };
  const clip = document.querySelector('.bodycard .id-clip');
  return { wrap: document.querySelector('.id-wrap').getBoundingClientRect().width, cols: cs.display === 'grid' ? cs.gridTemplateColumns.split(' ').map(parseFloat) : [1], grid: r('.id-grid'),
    top: r('.ig-top'), rep: r('.ig-rep'), log: r('.ig-log'), body: r('.ig-body'), side: r('.id-side'), head: r('.id-head'),
    over: document.documentElement.scrollWidth - innerWidth, cut: clip && clip.scrollHeight > clip.clientHeight + 1 };
});
const out = { bare: {}, asked: {}, waiting: {} };
await Promise.all([['bare', bare], ['asked', asked], ['waiting', waiting]].map(async ([k, iid]) => {
  const p = await open(iid, 1700);
  for (const w of [1520, 1519, 960, 959]) { await fit(p, w); out[k][w] = await read(p); }
  await p.setViewportSize({ width: 3000, height: 900 }); await p.waitForTimeout(50);
  out[k].max = await read(p);
}));
/* 설정 칸이 서는 꼴 */
const set = (p) => p.evaluate(() => { const e = document.getElementById('iset'), r = e.getBoundingClientRect(), last = [...document.querySelectorAll('.id-wrap .card,.id-wrap .sblk')].filter(x => x.getClientRects().length);
  return { shown: e.getClientRects().length > 0, pos: getComputedStyle(e).position, bottom: Math.round(r.bottom), top: Math.round(r.top), h: innerHeight, lifted: !!e.closest('.sheet'),
    side: !!e.closest('.id-side'), under: r.top >= document.querySelector('.ig-body').getBoundingClientRect().bottom, over: document.documentElement.scrollWidth - innerWidth,
    dup: [...e.querySelectorAll('.kvr-dup')].filter(x => x.getClientRects().length).length, dups: e.querySelectorAll('.kvr-dup').length }; });
{
  const p = await open(bare, 390, { ...touch, javaScriptEnabled: false }); out.plain = await set(p);
  const q = await open(bare, 390, { ...touch, javaScriptEnabled: false }, '#iset'); out.target = await set(q);
}
{
  const p = await open(bare, 700); out.mouse = await set(p);
  await p.click('.id-set'); await p.waitForTimeout(100); out.mouseSet = await set(p);
}
for (const w of [390, 1100]) {
  const p = await open(bare, w, touch); const a = await set(p);
  await p.tap('.id-set'); await p.waitForSelector('.sheet.on>#iset'); await p.waitForTimeout(400);
  out['touch' + w] = [a, await set(p)];
}
console.log(JSON.stringify({ out, errs }));
await b.close();
"""


def _issue(conn, title, **kw):
    # `src` 를 안 주면 출처 줄에 워크트리 경로가 실려 머지 게이트에서만 배치가 달라진다(tests/test_idhead_js.py)
    return tracker.create(conn, title, size="M", body="\n\n".join(f"문단 {i}" for i in range(12)), src=("web", "시험"), **kw)


def test_columns_follow_the_content_width(live, tmp_path, monkeypatch):  # noqa: F811
    import issues
    conn = tracker.connect()
    bare, asked, waiting = (_issue(conn, t) for t in ("빈 이슈", "물음이 있는 이슈", "받은 요청"))
    for iid in (asked, waiting):
        tracker.add_decision(conn, iid, title="무엇으로 할까", body="둘 가운데 고른다", options=("가", "나"))
        tracker.add_report(conn, iid, "결과", 10)
    conn.commit()
    conn.close()
    real = issues._recv_of
    monkeypatch.setattr(issues, "_recv_of", lambda c, row: ("screen", "alice", True) if row["id"] == waiting else real(c, row))
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    p = subprocess.run(["node", str(js), live.base, str(bare), str(asked), str(waiting)], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "HOME": HOME})
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["errs"] == []
    out = got["out"]
    L, T, W, H = range(4)
    for kind in ("bare", "asked", "waiting"):
        for want in ("1520", "1519", "960", "959", "max"):
            m = out[kind][want]
            say = (kind, want, m)
            assert (m["cut"] is None) == (kind == "waiting"), say      # 받은 요청의 본문은 요청 카드라 자르지 않는다
            assert m["wrap"] == (2240 if want == "max" else int(want)) and m["over"] <= 0, say
            assert m["head"][W] == m["grid"][W] and m["head"][L] == m["grid"][L], say      # 머리도 같은 폭이다
            cols, top, rep, log, body, side = m["cols"], *(m[k] for k in ("top", "rep", "log", "body", "side"))
            assert len(cols) == {"1520": 3, "max": 3, "1519": 2, "960": 2, "959": 1}[want], say
            if kind == "bare":      # 빈 자리는 틈을 만들지 않는다
                assert top[H] == rep[H] == 0 and top[T] == m["grid"][T], say
                assert (body if len(cols) == 3 else log)[T] == m["grid"][T], say
            order = [top, rep, body, log] if kind == "waiting" else [top, rep, log, body]
            if len(cols) == 1:
                assert all(a[T] + a[H] <= b[T] + 1 for a, b in zip(order + [side], (order + [side])[1:])) and m["cut"] in (True, None), say
                continue
            assert cols[-1] == side[W] == 352 and side[T] == m["grid"][T] and not m["cut"], say
            assert side[L] + side[W] == m["grid"][L] + m["grid"][W], say
            if len(cols) == 2:
                assert all(a[T] + a[H] <= b[T] + 1 for a, b in zip(order, order[1:])), say
                assert {x[L] for x in order} == {m["grid"][L]} and side[L] - rep[L] - rep[W] == 16, say
            else:
                assert abs(cols[0] - cols[1]) < 1 and rep[L] == body[L] == m["grid"][L], say
                assert abs(log[L] - body[L] - body[W] - 16) <= 1 and abs(side[L] - log[L] - log[W] - 16) <= 1, say
                assert log[T] == rep[T] and abs(rep[T] - top[T] - top[H]) <= 1 and abs(body[T] - rep[T] - rep[H]) <= 1, say
                assert abs(top[W] - (side[L] - 16 - top[L])) <= 1, say

    # 설정 — 폰은 시트, 좁은 마우스 창은 페이지 끝의 보통 칸이다
    assert not out["plain"]["shown"]
    t = out["target"]
    assert t["shown"] and t["pos"] == "fixed" and t["bottom"] == t["h"] and t["dup"] == t["dups"] and t["over"] <= 0, t
    m, after = out["mouse"], out["mouseSet"]
    assert m["shown"] and m["pos"] == "static" and m["under"] and m["over"] <= 0, m
    assert after["pos"] == "static" and not after["lifted"] and 0 <= after["top"] < after["h"], after
    for w in ("touch390", "touch1100"):
        before, sheet = out[w]
        assert not before["shown"] and before["side"], (w, before)
        assert sheet["lifted"] and sheet["shown"] and sheet["dup"] == sheet["dups"] and sheet["over"] <= 0, (w, sheet)


_LOG_JS = r"""
import { chromium } from '__PW__';
const [base, iid, deep] = process.argv.slice(2);
const b = await chromium.launch();
const errs = [], out = {};
const W = { 1600: {}, 1200: {}, 800: {}, 390: { hasTouch: true, isMobile: true } };
/* 내용 폭으로 잰다 — 폰은 창이 곧 폭이다 */
async function open(w, hash = '', js = true) {
  const o = W[w], c = await b.newContext({ viewport: { width: +w, height: 900 }, javaScriptEnabled: js, ...o }), p = await c.newPage();
  p.on('pageerror', e => errs.push(String(e)));
  await p.goto(`${base}/issues/${iid}${o.hasTouch ? '' : '?desk=0'}`);
  if (!o.hasTouch) for (let i = 0; i < 4; i++) {
    const [iw, at] = await p.evaluate(() => [innerWidth, document.querySelector('.id-wrap').getBoundingClientRect().width]);
    if (at === +w) break;
    await p.setViewportSize({ width: Math.round(iw + +w - at), height: 900 }); await p.waitForTimeout(50);
  }
  if (hash) { await p.goto('about:blank'); await p.goto(`${base}/issues/${iid}${o.hasTouch ? '' : '?desk=0'}${hash}`); }
  await p.waitForTimeout(120);
  return p;
}
const read = (p) => p.evaluate(() => {
  const on = e => e.getClientRects().length > 0 && !e.closest('details:not([open])>:not(summary)'), q = s => [...document.querySelectorAll(s)].filter(on), f = document.querySelector('.tlmore');
  return { wrap: document.querySelector('.id-wrap').getBoundingClientRect().width, lines: q('.tl .tlu').length, groups: q('.tl .tlg').length, bad: q('.tl .tlg:not([data-fail="0"])').length,
    fold: on(f), says: f.querySelector('summary').innerText.replace(/^\s*expand_more\s*/, '').trim(), over: document.documentElement.scrollWidth - innerWidth,
    small: q('.tl summary,.tl .jump').filter(e => e.getBoundingClientRect().height < (matchMedia('(pointer:coarse)').matches ? 44 : 32)).map(e => e.outerHTML.slice(0, 60)) };
});
const seen = (p, h) => p.evaluate(h => { const e = document.querySelector(h), r = e.getBoundingClientRect(); return r.height > 0 && r.top >= 0 && r.bottom <= innerHeight; }, h);
await Promise.all(Object.keys(W).map(async w => {
  const o = out[w] = {}, p = await open(w);
  o.shut = await read(p);
  await p.locator('.tlmore>summary').click(); await p.waitForTimeout(60);
  o.open = await read(p);
  await p.context().close();
  o.deep = [];
  for (const h of deep.split(',')) { const q = await open(w, h), was = await seen(q, h); o.deep.push([h, was, (await read(q)).lines]); await q.context().close(); }
  const n = await open(w, '', true); await n.evaluate(h => { location.hash = h; }, deep.split(',')[1]); await n.waitForTimeout(120);
  o.hop = await seen(n, deep.split(',')[1]);
  await n.context().close();
}));
/* 스크립트가 없어도 — 주소가 가리킨 줄은 CSS 와 브라우저가 드러낸다 */
out.plain = await Promise.all(deep.split(',').map(async h => { const p = await open(390, h, false); return [h, await p.locator(h).isVisible()]; }));
{ const p = await open(390, '', false); out.plainShut = await Promise.all(deep.split(',').map(h => p.locator(h).isVisible())); }
console.log(JSON.stringify({ out, errs }));
await b.close();
"""


def test_log_opens_fourteen_six_or_three_lines_by_width(live, tmp_path):  # noqa: F811
    """뜻 있는 줄 20 — 새것부터 둘째 줄에 실패 없는 뒷정리, 셋째 줄에 실패한 뒷정리가 딸린다."""
    conn = tracker.connect()
    iid = _issue(conn, "기록이 긴 이슈")
    conn.execute("UPDATE issue SET created='2026-10-13T09:00:00' WHERE id=?", (iid,))
    ids = []
    for n in range(19):
        ids.append(tracker.add_log(conn, iid, f"[진행] 기록 {n} — " + "긴 글이 이어진다 " * 12, src=("cli", "x", "")))
    ok = tracker.add_log(conn, iid, "[push] a → origin/main — rc=0", src=("batch", "x", ""))
    bad = tracker.add_log(conn, iid, "[배포] a — rc=2", src=("batch", "x", ""))
    for lid, at in [(x, f"10:{n:02d}:00") for n, x in enumerate(ids)] + [(ok, "10:17:30"), (bad, "10:16:30")]:
        conn.execute("UPDATE issue_log SET at=? WHERE id=?", ("2026-10-13T" + at, lid))
    conn.commit()
    conn.close()
    deep = [f"#log{x}" for x in (ok, ids[-10], ids[1])]      # 묶음 안 · 열째 줄 · 접이 안
    js = tmp_path / "l.mjs"
    js.write_text(_LOG_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    p = subprocess.run(["node", str(js), live.base, str(iid), ",".join(deep)], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "HOME": HOME})
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["errs"] == []
    out = got["out"]
    # 사건 22 = 등록 1 + 진행 19 + 뒷정리 2. 폰은 실패 없는 뒷정리도 접힌 것으로 센다
    for w, lines, groups, left in (("1600", 14, 2, 6), ("1200", 6, 2, 14), ("800", 6, 2, 14), ("390", 3, 1, 18)):
        m, full = out[w]["shut"], out[w]["open"]
        assert (m["lines"], m["groups"], m["bad"], m["fold"]) == (lines, groups, 1, True), (w, m)
        assert m["says"] == f"이전 기록 {left}건 · {ui.fmt_dt('2026-10-13T09:00:00')} 부터", (w, m)
        assert m["over"] <= 0 and m["small"] == [], (w, m)
        assert (full["lines"], full["groups"], full["fold"]) == (20, 2, True) and full["over"] <= 0, (w, full)
        assert [x[:2] for x in out[w]["deep"]] == [[h, True] for h in deep] and out[w]["hop"], (w, out[w])
    assert out["plain"] == [[h, True] for h in deep] and out["plainShut"] == [False] * 3


_REL_JS = r"""
import { chromium } from '__PW__';
const [base, me, bare, req, hung] = process.argv.slice(2);
const b = await chromium.launch();
const errs = [], out = {};
async function open(path, w) {
  const touch = w < 500, c = await b.newContext({ viewport: { width: w, height: 900 }, ...(touch ? { hasTouch: true, isMobile: true } : {}) });
  const p = await c.newPage();
  p.on('pageerror', e => errs.push(String(e)));
  await p.goto(`${base}/issues/${path.replace('#', (touch ? '' : '?desk=0') + '#')}`);
  await p.waitForTimeout(200);
  return p;
}
/* 펴진 접이, 초점, 초점 자리가 화면 안인가 */
const at = p => p.evaluate(() => {
  const c = document.getElementById('lineage'), f = document.activeElement, r = f.getBoundingClientRect(), o = s => { const d = c.querySelector(s); return d ? d.open : null; };
  return { all: o('details[data-keep-tab="rel-all"]'), more: o('details.cs-more'), ed: o('details.rl-ed'), self: o('details.rl-req'),
    focus: (f.matches('.card-title') ? 'title' : f.matches('summary') ? 'summary:' + f.parentElement.className.replace('ifo ', '') : f.id),
    seen: c.contains(f) && r.height > 0 && r.top >= 0 && r.bottom <= innerHeight };
});
for (const w of [1600, 390]) {
  const o = out[w] = {};
  for (const [k, path] of [['lineage', `${me}#lineage`], ['bare', `${bare}#req`], ['self', `${req}#req`], ['hung', `${hung}#req`]]) {
    const p = await open(path, w); o[k] = await at(p); await p.context().close();
  }
}
{
  const p = await open(`${me}`, 1600);
  out.before = await p.evaluate(() => document.querySelector('#lineage details[data-keep-tab="rel-all"]').open);
  await p.keyboard.press('l'); await p.waitForTimeout(100);
  out.key = await at(p);
  /* 요건에 단다 — 옆 칸만 다시 그려진다 */
  await p.evaluate(() => { window.__same = true; });
  await p.locator('#lineage details.rl-ed>summary').click();
  await p.locator('#lineage .rq-entry>summary').click();
  await p.locator('#lineage .rq-entry input[name=req]').last().fill(req);
  await p.locator('#lineage .rq-entry button[type=submit]', { hasText: '달기' }).click();
  await p.waitForSelector('#lineage a.rl[data-rel="요건"]', { timeout: 8000 });
  await p.waitForTimeout(800);
  out.after = await p.evaluate(() => {
    const c = document.getElementById('lineage');
    return { same: window.__same === true, all: c.querySelector('details[data-keep-tab="rel-all"]').open,
      row: c.querySelector('a.rl[data-rel="요건"] .no').textContent,
      pending: c.querySelectorAll('[data-frag]').length + [...c.querySelectorAll('.cs-pend')].filter(e => e.textContent === '띄우기 전 확인 중').length,
      boxes: document.querySelectorAll('#lineage').length };
  });
  await p.evaluate(() => { document.activeElement.blur(); document.querySelector('#lineage details[data-keep-tab="rel-all"]').open = false; });
  await p.keyboard.press('l'); await p.waitForTimeout(100);
  out.again = await at(p);
}
console.log(JSON.stringify({ out, errs }));
await b.close();
"""


def test_relation_box_opens_from_the_address_and_redraws_in_place(live, tmp_path):  # noqa: F811
    """`#lineage`·`#req`·`l` 이 관계 칸의 접이를 펴고 초점을 두고, 요건을 달면 칸만 다시 그려진다(`web/lineage.js`·`web/req_card.js`)."""
    conn = tracker.connect()
    first = _issue(conn, "처음 이슈")
    me = _issue(conn, "지금 이슈", parent_id=first)
    bare = _issue(conn, "아무것도 아닌 이슈")
    req = _issue(conn, "요건", is_req=1)
    hung = _issue(conn, "달린 이슈", req_id=req)
    tracker.add_session(conn, me, "t", bg_id="s0000001")        # 띄웠던 이슈라 「띄우기 자리」가 선다
    conn.commit()
    conn.close()
    js = tmp_path / "r.mjs"
    js.write_text(_REL_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    p = subprocess.run(["node", str(js), live.base, str(me), str(bare), str(req), str(hung)], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "HOME": HOME})
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["errs"] == []
    out = got["out"]
    for w in ("1600", "390"):
        o = out[w]
        assert (o["lineage"]["all"], o["lineage"]["more"], o["lineage"]["focus"], o["lineage"]["seen"]) == (True, True, "title", True), (w, o)
        assert (o["bare"]["ed"], o["bare"]["focus"], o["bare"]["seen"]) == (True, "summary:rl-ed", True), (w, o)
        assert (o["self"]["self"], o["self"]["focus"], o["self"]["seen"]) == (True, "summary:rl-req", True), (w, o)
        assert (o["hung"]["ed"], o["hung"]["focus"], o["hung"]["seen"]) == (False, "req", True), (w, o)
    assert out["before"] is False
    for k in ("key", "again"):
        assert (out[k]["all"], out[k]["focus"], out[k]["seen"]) == (True, "title", True), (k, out[k])
    after = out["after"]
    assert (after["same"], after["all"], after["row"], after["boxes"]) == (True, True, f"#{req}", 1), after
    assert after["pending"] == 0, after      # 다시 그린 칸의 띄우기 자리 조각도 받아 온다
