"""web/repopanel.js(이슈 #20179 판 5 작업 3) — 「안 정함」 정리 칸의 고르는 판을 진짜 브라우저와 진짜 콘솔 라우트로 잰다.

데스크톱은 1280(마우스)·폰은 390 터치다. 이슈 세 개를 「안 정함」으로 심고(`bug` 꼬리표 → 제안 관제소, 단서 없음, 제목 낱말 「문의」 → 제안 저장소 없음) 장면
하나씩 돈다: 행 누름이 판을 열고(이슈로 들어가지 않는다), 제안 줄에 포커스가 서되 고르지 않고, 고르면 200ms 뒤 행이 빠지고 같은 판에 다음 이슈가
들어오고, 둘째 누름은 600ms 안에 받지 않고, 알림 되돌리기와 `Ctrl z`(알림이 떠 있는 동안만)가 되돌리고, 거절은 그 줄을 잠그고, 끄개가 설정을 바꾸고,
키(`1`~`9` 바로 정하기·Tab 가두기·Esc)가 되고, 만든 순·상태별 보기에서도 같고, 폰은 아래 시트다. 쓴 것은 트래커에서 읽는다. 서버 몫은
tests/test_repo_panel.py 가 잰다. Playwright·node 가 없으면 건너뛴다."""
import json
import os
import subprocess

import pytest

import auth
import batch
import commits
import config
import console
import defaults
import repo_suggest
import repos
import sessionlist
import sitecfg
import tracker
import helpers  # noqa: E402
from helpers import LiveConsole
from test_decpanel_js import PW, needs_browser
from test_repo_pick import queued, tags, w  # noqa: F401 — 저장소 다섯을 세우는 fixture

pytestmark = needs_browser
HOME = os.path.expanduser("~")                      # `w` 가 시험 동안 바꾼다 — 브라우저는 진짜 자리에 있다
SHOTS = os.environ.get("REPOPANEL_SHOTS", "")       # 눈으로 볼 때만 — 폴더를 주면 장면마다 찍는다


@pytest.fixture
def live(monkeypatch, tmp_path):
    p = tmp_path / "site.toml"
    p.write_text('[repo_suggest.bb]\ntags = ["bug"]\n[repo_suggest.none]\nwords = ["문의"]\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: ({}, ""))
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: ({}, 0))
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    with LiveConsole() as c:
        yield c
    sitecfg.reset_for_tests()


@pytest.fixture
def ids(w, tmp_path, monkeypatch):
    """안 정함 이슈 셋 — 제안 관제소(`bug`)·제안 없음·제안 저장소 없음(제목 낱말). 중립 작업 폴더는 믿는 폴더다(「저장소 없음」 줄이 열린다)."""
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "neutral"))
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {
        str(tmp_path / k): {"hasTrustDialogAccepted": True} for k in ("aa", "bb", "off", "aa-fork", "neutral")}}), encoding="utf-8")
    return {"sug": tracker.create(w, "고르기 하나 bug", size="S", tags="bug"),
            "bare": tracker.create(w, "고르기 둘 단서 없음", size="S"),
            "none": tracker.create(w, "고르기 셋 문의 정리", size="S")}


_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const [scene, base, argfile, shots] = process.argv.slice(2);
const A = JSON.parse(fs.readFileSync(argfile, 'utf8'));
const b = await chromium.launch();
const errs = [], posts = [], out = {};
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function open(path, desk = true) {
  const ctx = await b.newContext(desk ? { viewport: { width: 1280, height: 800 } }
    : { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
  /* 「안 정함」 세 이슈는 대기 「시작 전」 접이(기본 접힘) 안에 서니 기기 기억으로 펴 둔다(이슈 #20361 작업 5, test_flow_click_js 와 같은 꼴) */
  await ctx.addInitScript(() => { try { if (localStorage.getItem('wd.sfold') === null) localStorage.setItem('wd.sfold', 'block stall new'); } catch (e) {} });
  const p = await ctx.newPage();
  p.on('pageerror', e => errs.push(String(e)));
  p.on('request', r => { if (r.method() === 'POST') posts.push([new URL(r.url()).pathname, Object.fromEntries(new URLSearchParams(r.postData() || ''))]); });
  await p.goto(base + path);
  await p.waitForFunction(() => document.readyState === 'complete');
  await p.waitForSelector('[data-repo-pick="sort"]');
  await p.waitForTimeout(80);
  return p;
}
const snap = async (p, n) => { if (shots) { await p.waitForTimeout(350); await p.screenshot({ path: `${shots}/${scene}-${n}.png` }); } };
const order = (p) => p.$$eval('[data-repo-pick="sort"][data-repo-iid]', els => els.map(e => +e.dataset.repoIid));
const shown = (p) => p.$$eval('[data-repo-pick="sort"][data-repo-iid]', els => els.filter(e => !e.hidden && e.style.display !== 'none').map(e => +e.dataset.repoIid));
const panel = (p) => p.evaluate(() => {
  const r = document.querySelector('[data-rp]');
  if (!r) return null;
  const box = r.closest('.rp-pop');
  const a = document.activeElement;
  return { iid: +r.dataset.rpIid, kind: r.dataset.rpKind, above: box && box.previousElementSibling ? +box.previousElementSibling.dataset.repoIid : null,
    sheet: !!r.closest('.sheet'), focus: a && a.type === 'radio' ? a.value : (a ? a.tagName.toLowerCase() : ''), checked: [...r.querySelectorAll('input[type=radio]:checked')].map(x => x.value),
    why: r.querySelector('.rp-why').textContent.replace(/\s+/g, ' ').trim(), say: r.querySelector('.rp-say').hidden ? '' : r.querySelector('.rp-say').textContent,
    recent: [...r.querySelectorAll('.rp-rcn')].map(x => x.textContent), left: r.querySelector('[data-rp-left]').textContent,
    locked: [...r.querySelectorAll('input:disabled')].map(x => x.value), adv: r.querySelector('[data-rp-box]').checked };
});
const toast = (p) => p.evaluate(() => { const t = document.querySelector('.nx-toast'); return t ? [t.querySelector('span').textContent, !!t.querySelector('button')] : null; });
const panelIs = (p, iid) => p.waitForFunction(i => { const r = document.querySelector('[data-rp]'); return r && +r.dataset.rpIid === i && !r.closest('[aria-busy=true]'); }, iid);
const noPanel = (p, t = 30000) => p.waitForFunction(() => !document.querySelector('[data-rp]'), null, { timeout: t });
const main = (iid) => `[data-repo-iid="${iid}"][data-repo-pick] :is(a[data-nav-main], a[href]):not([data-rp-open])`;
const S = {
  /* 데스크톱 차례별 — 열기·포커스·고르기·다음·둘째 누름·되돌리기·Ctrl z·끄개 */
  async desk() {
    const p = await open('/issues?repo=undecided'), o = await order(p);
    out.order = o;
    await p.click(main(o[0]));
    await p.waitForSelector('.rp-pop [data-rp]');
    out.url = new URL(p.url()).pathname;
    out.opened = await panel(p);
    await snap(p, 'open');
    /* 짚인 줄에 포커스가 있다 — Enter 가 고른다. 둘째 Enter 는 600ms 안이라 받지 않는다 */
    await p.keyboard.press('Enter'); await p.keyboard.press('Enter');
    await p.waitForFunction(i => { const r = document.querySelector('[data-rp]'); return r && +r.dataset.rpIid !== i; }, o[0], {timeout: 4000})
      .catch(async e => { console.log(JSON.stringify({dbg: await panel(p), posts, errs, html: await p.evaluate(() => document.querySelector('.rp-pop') && document.querySelector('.rp-pop').outerHTML.slice(0, 600))})); throw e; });
    out.afterPick = await panel(p);
    out.shown1 = await shown(p);
    out.toast1 = await toast(p);
    await snap(p, 'next');
    out.postsAfterPick = posts.length;
    /* Ctrl z — 알림이 떠 있는 동안 되돌린다. 행이 돌아온다 */
    await p.keyboard.press('Control+z');
    await p.waitForFunction(i => { const r = document.querySelector(`[data-repo-iid="${i}"]`); return r && !r.hidden && r.style.display !== 'none'; }, o[0]);
    out.shown2 = await shown(p);
    out.toast2 = await toast(p);
    out.undoPost = posts[posts.length - 1];
    /* 알림이 없는 동안 Ctrl z 는 아무 일도 안 한다 */
    const n = posts.length; await wait(300); await p.keyboard.press('Control+z'); await wait(200); out.idleZ = posts.length - n;
    /* 끄개를 끄면 고른 뒤 판이 닫힌다 */
    await p.click('[data-rp-box]');
    await p.waitForFunction(() => document.querySelector('[data-rp]') && !document.querySelector('[data-rp-box]').checked);
    await wait(700);
    out.setPost = posts[posts.length - 1];
    await p.keyboard.press('2');                 // 판 안 숫자 — 둘째 줄(관제소)
    await noPanel(p, 4000).catch(async e => { console.log(JSON.stringify({dbg: await panel(p), posts, errs, toast: await toast(p)})); throw e; });
    out.shown3 = await shown(p);
    out.lastPost = posts[posts.length - 1];
  },
  /* 열린 판의 둘째 행 마우스 누름·Esc·Tab 가두기·o·「방금 정한 것」 되돌리기 */
  async desk2() {
    const p = await open('/issues?repo=undecided'), o = await order(p);
    out.order = o;
    await p.click(main(o[1])); await p.waitForSelector('.rp-pop [data-rp]');
    out.first = await panel(p);
    await p.keyboard.press('Escape');
    await noPanel(p);
    out.esc = await p.evaluate(() => document.activeElement.dataset.repoIid || document.activeElement.className);
    await p.click(main(o[1])); await p.waitForSelector('.rp-pop [data-rp]');
    await p.click(main(o[1]));                   // 같은 행을 마우스로 다시 누르면 닫는다
    await noPanel(p);
    await p.click(main(o[0])); await p.waitForSelector('.rp-pop [data-rp]');
    /* Tab 은 안에서만 돈다 */
    const seen = [];
    const at = () => p.evaluate(() => { const a = document.activeElement; return (a.closest('.rp-pop') ? '' : '밖:') + a.tagName.toLowerCase() + (a.type ? ':' + a.type : '') + (a.className ? '.' + a.className : ''); });
    seen.push(await at(p));
    for (let i = 0; i < 9; i++) { await p.keyboard.press('Tab'); seen.push(await at(p)); }
    for (let i = 0; i < 6; i++) { await p.keyboard.press('Shift+Tab'); seen.push(await at(p)); }
    out.tab = seen;
    /* 고르고 나서 판 안 「방금 정한 것」에서 되돌린다 */
    await p.click('.rp-pop label:has(input[value=bb])');
    await p.waitForFunction(i => { const r = document.querySelector('[data-rp]'); return r && +r.dataset.rpIid !== i; }, o[0]);
    out.recent = (await panel(p)).recent;
    await p.click('[data-rp-undo="0"]');
    await p.waitForFunction(i => { const r = document.querySelector(`[data-repo-iid="${i}"]`); return !r.hidden && r.style.display !== 'none'; }, o[0]);
    out.afterUndo = { shown: await shown(p), recent: (await panel(p)).recent, undo: posts[posts.length - 1] };
    /* o — 그 이슈로 간다(방금 되돌린 뒤에도 포커스는 판 안에 있다) */
    out.focusIn = await p.evaluate(() => !!document.activeElement.closest('[data-rp]'));
    await p.keyboard.press('o');
    await p.waitForURL(u => /\/issues\/\d+$/.test(u.pathname));
    out.openedTo = new URL(p.url()).pathname;
  },
  /* 판 없이 행에서 숫자 키 — j 로 행에 닿고 1 로 바로 정한다. 다음 행에 포커스가 간다 */
  async digit() {
    const p = await open('/issues?repo=undecided'), o = await order(p);
    await p.focus(`[data-repo-iid="${o[0]}"]`).catch(() => {});
    await p.evaluate(i => { const r = document.querySelector(`[data-repo-iid="${i}"]`); if (!r.hasAttribute('tabindex') && !r.matches('a')) r.setAttribute('tabindex', '-1'); r.focus(); }, o[0]);
    await p.keyboard.press('2');
    await p.waitForFunction(i => document.querySelector(`[data-repo-iid="${i}"]`).hidden, o[0]);
    out.panel = await panel(p);
    out.shown = await shown(p);
    out.post = posts[posts.length - 1];
    out.toast = await toast(p);
    out.focus = await p.evaluate(() => +(document.activeElement.closest('[data-repo-iid]') || {dataset: {}}).dataset.repoIid);
    out.gaps = { head: await p.evaluate(() => document.querySelector('[data-repo-sort] b').textContent) };
    await p.keyboard.press('z');                  // z 홑 키는 집중 보기 — 알림이 있어도 되돌리지 않는다
    await wait(200);
    out.zen = await p.evaluate(() => document.documentElement.classList.contains('zen'));
    out.zPosts = posts.length;
    /* Enter — 링크대로 들어가지 않고 판을 연다 */
    const next = out.focus;
    await p.keyboard.press('Enter');
    await p.waitForSelector('[data-rp]');
    out.enter = await panel(p);
    out.url = new URL(p.url()).pathname;
  },
  /* 어긋남 절의 행 — 지금 저장소 줄을 다시 고르면 「맞다」, 다른 줄이면 고친다. 둘 다 그 절의 다음 이슈로 넘어간다 */
  async mis() {
    const p = await open('/issues?repo=undecided');
    const rows = await p.$$eval('[data-repo-pick="mis"][data-repo-iid]', els => els.map(e => +e.dataset.repoIid));
    out.rows = rows;
    await p.click(main(rows[0])); await p.waitForSelector('.rp-pop [data-rp]');
    out.opened = await panel(p);
    out.path = new URL(p.url()).pathname;
    await p.click('.rp-pop label:has(input[value=aa])');
    await p.waitForFunction(i => { const r = document.querySelector('[data-rp]'); return r && +r.dataset.rpIid !== i; }, rows[0]);
    out.confirm = posts[posts.length - 1];
    out.next = await panel(p);
    out.toast = await toast(p);
    await wait(700);
    await p.click('.rp-pop label:has(input[value=bb])');
    await noPanel(p);
    out.fix = posts[posts.length - 1];
    out.toast2 = await toast(p);
    out.hidden = await p.$$eval('[data-repo-pick="mis"][data-repo-iid]', els => els.filter(e => e.hidden).map(e => +e.dataset.repoIid));
  },
  /* 느린 저장 — 답이 온 뒤 600ms 안의 둘째 누름(DWELL 200ms 안)은 받지 않는다. 첫 누름 때부터 재면 이미 지난 시각이라 샌다 */
  async again() {
    const p = await open('/issues?repo=undecided'), o = await order(p);
    await p.click(main(o[0])); await p.waitForSelector('.rp-pop [data-rp]');
    await p.route('**/issues/*/repo', async r => { await wait(700); await r.continue(); });
    const back = p.waitForResponse(r => r.url().includes('/repo') && r.request().method() === 'POST');
    await p.keyboard.press('2');
    await back;
    await wait(30);
    await p.keyboard.press('5');                 // 답이 온 직후 — 아직 판이 그 이슈에 있다
    await wait(900);
    out.posts1 = posts.filter(x => x[0].endsWith('/repo')).map(x => [x[0], x[1].key]);
    out.hidden = (await order(p)).length - (await shown(p)).length;
  },
  /* `K.again` 막이 자체(이슈 #20332) — 다음 이슈가 판에 들어온 뒤(busy 는 이미 풀렸다) 막이 폭을 늘려 누르면 안 나가고, 0 으로 줄여 누르면 나간다.
     위 `again` 장면의 둘째 누름은 busy 가 막아서 이 막이만으로는 재지 못한다 */
  async againGate() {
    const p = await open('/issues?repo=undecided'), o = await order(p);
    await p.click(main(o[0])); await p.waitForSelector('.rp-pop [data-rp]');
    await p.keyboard.press('2');
    await p.waitForFunction(i => { const r = document.querySelector('[data-rp]'); return r && +r.dataset.rpIid !== i && !r.closest('[aria-busy=true]'); }, o[0]);
    const n0 = posts.filter(x => x[0].endsWith('/repo')).length;
    const gate = (ms) => p.evaluate(ms => { const f = window.esqFeel = window.esqFeel || {}; f.K = Object.assign({ undo: 10000, again: 600 }, f.K || {}, { again: ms }); }, ms);
    await gate(60000);
    await p.keyboard.press('2');
    await wait(400);
    out.held = posts.filter(x => x[0].endsWith('/repo')).length - n0;
    out.still = (await panel(p)).iid;
    await gate(0);
    await p.keyboard.press('2');
    await wait(400);
    out.sent = posts.filter(x => x[0].endsWith('/repo')).length - n0;
    out.second = o[1];
  },
  /* 판 없이 행에서 숫자 키로 고른 것이 거절되거나 끊기면 까닭이 알림으로 선다(받아 둔 조각은 화면에 없다) */
  async directRefuse() {
    const p = await open('/issues?repo=undecided'), o = await order(p);
    const focus = async (i) => p.evaluate(i => { const r = document.querySelector(`[data-repo-iid="${i}"]`); if (!r.hasAttribute('tabindex') && !r.matches('a')) r.setAttribute('tabindex', '-1'); r.focus(); }, i);
    await p.route('**/issues/*/repo', r => r.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ ok: false, toast: A.why }) }));
    await focus(o[0]);
    await p.keyboard.press('2');
    await p.waitForSelector('.nx-toast');
    out.toast = await toast(p);
    out.panel = await panel(p);
    out.shown = await shown(p);
    await p.unroute('**/issues/*/repo');
    await p.route('**/issues/*/repo', r => r.abort());
    await wait(700);
    await p.evaluate(() => document.querySelectorAll('.nx-toast').forEach(e => e.remove()));
    await focus(o[0]);
    await p.keyboard.press('2');
    await p.waitForSelector('.nx-toast');
    out.netToast = await toast(p);
    out.shown2 = await shown(p);
  },
  /* 서버 거절 — 판이 열린 뒤 머지 요청이 줄에 섰다. 409 는 그 줄을 잠근 까닭으로 판에 서고 넘어가지 않는다 */
  async refuse() {
    const p = await open('/issues?repo=undecided'), o = await order(p);
    out.order = o;
    await p.click(main(o[0])); await p.waitForSelector('.rp-pop [data-rp]');
    /* 그새 머지 요청이 줄에 섰다 — 서버가 409 로 거절한다(그 글은 tests/test_repo_pick.py 가 잰다) */
    await p.route('**/issues/*/repo', r => r.fulfill({ status: 409, contentType: 'application/json',
      body: JSON.stringify({ ok: false, toast: A.why }) }));
    await p.keyboard.press('2');
    /* 부하에서 한 번 여기서 졌는데 까닭을 못 가렸다(이슈 #20816) — 또 지면 판과 보낸 것이 실패 글의 맨 앞에 선다 */
    await p.waitForFunction(() => document.querySelector('.rp-say') && !document.querySelector('.rp-say').hidden)
      .catch(async (e) => { throw new Error(JSON.stringify({ panel: await panel(p), toast: await toast(p), posts }) + ' ' + e.message); });
    out.panel = await panel(p);
    out.shown = await shown(p);
    out.toast = await toast(p);
    out.row = await p.evaluate(() => document.querySelector('[data-rp] input[value=bb]').closest('label').textContent.replace(/\s+/g, ' ').trim());
    await snap(p, 'refused');
  },
  /* 만든 순·상태별에서도 행 누름이 같은 판을 연다 */
  async views() {
    for (const [name, path] of [['made', '/issues?view=made&repo=undecided'], ['state', '/issues?view=state&repo=undecided']]) {
      const p = await open(path), o = await order(p);
      const sel = `[data-repo-iid="${o[0]}"][data-repo-pick]`;
      const link = await p.evaluate(s => { const r = document.querySelector(s); return r.matches('a[href]') ? 'self' : r.querySelector('a[href]') ? 'inner' : 'none'; }, sel);
      await p.click(`${sel}${link === 'self' ? '' : ' a[href]'}`);
      await p.waitForSelector('.rp-pop [data-rp]');
      out[name] = { link, url: new URL(p.url()).pathname + new URL(p.url()).search, panel: await panel(p) };
      await snap(p, name);
      await p.keyboard.press('Enter');
      await p.waitForFunction(i => { const r = document.querySelector('[data-rp]'); return r && +r.dataset.rpIid !== i; }, o[0]);
      out[name].next = await panel(p);
      out[name].shown = await shown(p);
      await p.context().close();
    }
  },
  /* 세션이 있는 이슈 행은 링크가 대화(`/issues/N/talk`)다 — 판 주소는 링크가 아니라 행의 이슈 번호로 짓는다 */
  async talk() {
    const p = await open('/issues?repo=undecided'), o = await order(p);
    await p.evaluate(s => { const a = document.querySelector(s); const u = new URL(a.href); u.pathname = u.pathname.replace(/\/+$/, '') + '/talk'; a.setAttribute('href', u.pathname + u.search); }, main(o[0]));
    out.href = await p.evaluate(s => new URL(document.querySelector(s).href).pathname, main(o[0]));
    out.first = o[0];
    await p.click(main(o[0]));
    await p.waitForSelector('.rp-pop [data-rp]', { timeout: 6000 }).catch(() => {});
    out.opened = await p.evaluate(() => { const r = document.querySelector('.rp-pop [data-rp]'); return r ? +r.dataset.rpIid : null; });
    out.toast = await toast(p);
  },
  /* 폰 — 아래 시트, 라디오를 누르면 정하고 다음이 같은 시트에 들어온다 */
  async phone() {
    const p = await open('/issues?repo=undecided', false), o = await order(p);
    await p.tap(main(o[0]));
    await p.waitForSelector('.sheet.on [data-rp]');
    out.url = new URL(p.url()).pathname;
    out.opened = await panel(p);
    out.hint = await p.evaluate(() => getComputedStyle(document.querySelector('.rp-hint')).display);
    await snap(p, 'open');
    await p.tap('.sheet label:has(input[value=bb])');
    await p.waitForFunction(i => { const r = document.querySelector('.sheet [data-rp]'); return r && +r.dataset.rpIid !== i; }, o[0]);
    out.next = await panel(p);
    out.toast = await toast(p);
    out.shown = await shown(p);
    out.sheetOn = await p.evaluate(() => document.querySelector('.sheet').classList.contains('on'));
    await snap(p, 'next');
    await p.tap('.sheet .sclose');
    await p.waitForFunction(() => !document.querySelector('.sheet.on'));
    out.closed = await p.evaluate(() => !window.wdRepoPanel.isOpen());
  },
};
await S[scene]();
out.posts = posts; out.errs = errs;
await b.close();
console.log(JSON.stringify(out));
"""


def _run(live, scene, tmp_path, **arg):
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    af = tmp_path / "arg.json"
    af.write_text(json.dumps(arg), encoding="utf-8")
    p = subprocess.run(["node", str(js), scene, live.base, str(af), SHOTS], capture_output=True, text=True, timeout=180,
                       env={**os.environ, "HOME": HOME})
    assert p.returncode == 0, p.stderr[-3000:] + p.stdout[-2000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got.pop("errs") == []
    return got


def log_where(conn, iid):
    return [r["text"].split(" — ")[1] for r in tracker.logs(conn, iid) if r["text"].startswith("[저장소]")]


def test_desk_opens_below_the_row_focuses_the_suggestion_and_goes_on_to_the_next(live, w, ids, tmp_path):
    got = _run(live, "desk", tmp_path)
    first, second = got["order"][0], got["order"][1]
    sug = {ids["sug"]: "bb", ids["none"]: repos.NO_REPO}                       # 제안 줄 — 제안이 없으면 첫 줄이 포커스를 받는다
    o = got["opened"]
    assert got["url"] == "/issues" and (o["iid"], o["kind"], o["above"], o["sheet"]) == (first, "sort", first, False)      # 이슈로 들어가지 않고 그 행 아래 판
    assert o["focus"] == sug.get(first, "aa") and o["checked"] == [] and o["adv"] is True                                 # 포커스만 — 고르지 않는다
    assert o["left"] == "남은 3건" and o["recent"] == [] and not o["say"]
    # Enter 한 번이 정한다(둘째는 600ms 안이라 안 받는다) — 같은 판에 다음 이슈가 들어오고 행이 빠진다
    key = sug.get(first, "aa")
    assert got["posts"][0] == ["/issues/%d/repo" % first, {"token": got["posts"][0][1]["token"], "key": key, "where": "sort"}]
    assert [p[0] for p in got["posts"][:1]] == ["/issues/%d/repo" % first] and got["postsAfterPick"] == 1
    a = got["afterPick"]
    assert a["iid"] == second and a["above"] == second and a["left"] == "남은 2건" and a["recent"][0].startswith(f"#{first} — ")
    assert got["shown1"] == [x for x in got["order"] if x != first]
    assert got["toast1"][1] is True and got["toast1"][0].startswith(f"#{first} 저장소를")
    # Ctrl z — 알림이 떠 있는 동안만 되돌린다. 행이 돌아오고 태그도 돌아온다
    assert got["undoPost"] == ["/issues/%d/repo" % first, {"token": got["undoPost"][1]["token"], "key": "", "undo": "1"}]
    assert got["shown2"] == got["order"] and got["idleZ"] == 0                                          # 알림이 없으면 Ctrl z 는 아무 일도 안 한다
    assert tags(w, first) == ("bug" if first == ids["sug"] else "")
    # 끄개 — 같은 값을 설정으로 바꾼다. 끈 뒤에는 고르면 판이 닫힌다
    assert got["setPost"][0] == "/settings/save" and got["setPost"][1]["repo_pick_advance"] == "0"
    assert defaults.get(w, "repo.pick_advance", auth.acting_user()) is False
    assert got["lastPost"][1]["key"] == "bb" and got["lastPost"][1]["where"] == "sort" and got["lastPost"][0] == "/issues/%d/repo" % second
    assert got["shown3"] == [x for x in got["order"] if x != second]                                     # 끈 뒤 숫자 키 — 판이 닫히고 그 행이 빠졌다
    assert tags(w, second) == ("bug," if second == ids["sug"] else "") + "repo:bb"
    assert log_where(w, second) == ["안 정함 칸에서 골랐다"] and log_where(w, first) == ["되돌렸다", "안 정함 칸에서 골랐다"]


def test_desk_close_tab_trap_recent_undo_and_open_issue(live, w, ids, tmp_path):
    got = _run(live, "desk2", tmp_path)
    one, two = got["order"][0], got["order"][1]
    f = got["first"]
    assert (f["iid"], f["above"], f["sheet"]) == (two, two, False)
    assert got["esc"] == str(two)                                                                       # Esc 는 판을 닫고 포커스를 그 행으로 돌린다
    assert not [x for x in got["tab"] if x.startswith("밖:")], got["tab"]                                # Tab 은 판 안에서만 돈다(앞으로도 뒤로도)
    assert len(set(got["tab"])) >= 4                                                                    # 닫기 · 이슈 열기 · 라디오 · 끄개
    assert got["recent"] == [f"#{one} — 관제소"]                                                          # 방금 정한 것(팀 저장소가 아니라 「(팀)」 없음)
    u = got["afterUndo"]
    assert u["undo"] == ["/issues/%d/repo" % one, {"token": u["undo"][1]["token"], "key": "", "undo": "1"}]
    assert u["recent"] == [] and one in u["shown"] and got["focusIn"] is True                              # 줄의 되돌리기 — 행이 돌아오고 포커스는 판 안에
    assert got["openedTo"] == f"/issues/{two}"                                                           # 판 안 o — 지금 판의 이슈로
    assert tags(w, one) == ("bug" if one == ids["sug"] else "") and log_where(w, one) == ["되돌렸다", "안 정함 칸에서 골랐다"]


def test_digit_keys_pick_without_a_panel_and_ctrl_z_leaves_z_alone(live, w, ids, tmp_path):
    got = _run(live, "digit", tmp_path)
    assert got["panel"] is None and got["post"][1]["key"] == "bb" and got["post"][1]["where"] == "sort"      # 판 없이 바로 — 둘째 줄
    assert "안 정함 2건" in got["gaps"]["head"]                                                          # 머리 글의 수가 한 건 줄었다
    assert got["toast"][1] is True and got["zen"] is True and got["zPosts"] == len(got["posts"])             # z 는 집중 보기다
    assert got["enter"]["kind"] == "sort" and got["url"] == "/issues"                                      # Enter 는 판을 연다


def test_a_refused_pick_locks_that_row_with_the_reason_and_stays(live, w, ids, tmp_path):
    why = "머지 요청이 줄에 서 있다 — 머지되거나 빠진 뒤 바꾼다. 아무것도 바꾸지 않았다"
    got = _run(live, "refuse", tmp_path, why=why)
    p = got["panel"]
    assert p["iid"] == got["order"][0] and p["say"] == why and p["checked"] == []                       # 판은 그 이슈에 남고 아무것도 고르지 않았다
    assert p["locked"] == ["bb", "off", "nt"] and why in got["row"] and p["focus"] not in ("body", "")  # 그 줄이 까닭과 함께 잠겼다
    assert got["shown"] == got["order"] and got["toast"] is None                                         # 행은 안 빠지고 넘어가지도 않는다
    assert tags(w, got["order"][0]) in ("", "bug")                                                       # 서버 안 건드림(가로챈 요청은 서버에 안 간다)


def test_made_and_state_views_open_the_same_panel(live, w, ids, tmp_path):
    got = _run(live, "views", tmp_path)
    for name in ("made", "state"):
        g = got[name]
        assert g["panel"]["kind"] == "sort" and "/issues/" not in g["url"].split("?")[0].replace("/issues", "", 1)
        left = int(g["panel"]["left"][len("남은 "):-1])                                   # 앞 보기에서 이미 정한 것은 빠져 있다
        assert g["next"]["iid"] != g["panel"]["iid"] and len(g["shown"]) == left - 1 and g["next"]["left"] == f"남은 {left - 1}건"


def test_phone_opens_a_bottom_sheet_and_goes_on_inside_it(live, w, ids, tmp_path):
    got = _run(live, "phone", tmp_path)
    o = got["opened"]
    assert got["url"] == "/issues" and o["sheet"] is True and o["kind"] == "sort" and got["hint"] == "none"      # 폰은 아래 시트, 키 안내는 안 보인다
    assert got["next"]["iid"] != o["iid"] and got["sheetOn"] is True and got["toast"][1] is True
    assert got["closed"] is True


def test_mismatch_rows_open_the_panel_and_the_current_row_closes_them_as_right(live, w, ids, tmp_path):
    one = tracker.create(w, "관제소 점검 하나", size="S", tags="repo:aa")
    two = tracker.create(w, "관제소 점검 둘", size="S", tags="repo:aa")
    got = _run(live, "mis", tmp_path)
    assert sorted(got["rows"]) == [one, two]
    first, second = got["rows"]
    o = got["opened"]
    assert (o["kind"], o["iid"], o["checked"], o["focus"]) == ("mis", first, ["aa"], "bb")             # 지금 저장소가 골라져 있고 포커스는 제목 쪽(관제소)
    assert "지금 Alpha — 제목은 관제소" in o["why"] and got["path"] == "/issues"
    c = got["confirm"]
    assert c == ["/issues/%d/repo" % first, {"token": c[1]["token"], "confirm": "1"}]                  # 지금 줄을 다시 고르면 「맞다」 — 저장소는 그대로
    assert tags(w, first) == "repo:aa" and repo_suggest.has_confirm(w, first, "aa")
    assert got["next"]["iid"] == second and got["next"]["kind"] == "mis" and got["toast"][1] is False  # 「맞다」는 되돌리기가 없다
    assert got["fix"][1]["key"] == "bb" and got["fix"][1]["where"] == "mis" and tags(w, second) == "repo:bb"
    assert log_where(w, second) == ["어긋남 절에서 골랐다"] and sorted(got["hidden"]) == [one, two]
    assert got["toast2"][1] is True                                                                    # 고친 것은 되돌릴 수 있다


def test_second_press_after_a_slow_save_returns_is_dropped_within_600ms(live, w, ids, tmp_path):
    got = _run(live, "again", tmp_path)
    assert len(got["posts1"]) == 1 and got["posts1"][0][1] == "bb"                                         # 둘째 누름(3)은 안 나갔다
    assert got["hidden"] == 1


def test_the_again_gate_itself_drops_a_press_once_busy_is_cleared(live, w, ids, tmp_path):
    """busy 가 풀린 뒤의 누름을 막는 것은 `K.again` 이다 — 폭을 늘리면 안 나가고(판은 그 이슈에 그대로), 0 이면 나간다(이슈 #20332)."""
    got = _run(live, "againGate", tmp_path)
    assert got["held"] == 0 and got["still"] == got["second"]
    assert got["sent"] == 1


def test_a_refused_direct_pick_tells_the_reason_in_a_toast(live, w, ids, tmp_path):
    why = "머지 요청이 줄에 서 있다 — 머지되거나 빠진 뒤 바꾼다. 아무것도 바꾸지 않았다"
    got = _run(live, "directRefuse", tmp_path, why=why)
    assert got["toast"] == [why, False] and got["panel"] is None and len(got["shown"]) == 3               # 거절은 알림으로 말하고 행은 그대로
    assert got["netToast"] == ["저장소를 바꾸지 못했다. 다시 고른다", False] and len(got["shown2"]) == 3     # 끊겨도 말하고 행은 그대로


def test_a_row_whose_link_is_the_talk_opens_the_panel_by_its_issue_number(live, w, ids, tmp_path):
    got = _run(live, "talk", tmp_path)
    assert got["href"] == "/issues/%d/talk" % got["first"]
    assert got["opened"] == got["first"] and got["toast"] is None
