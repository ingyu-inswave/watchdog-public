"""이슈 상세 머리의 동작(web/idhead.js, 이슈 #2309 판 1) — 진짜 브라우저와 진짜 콘솔 라우트로 잰다.

폰은 390×844 터치(`hasTouch`·`isMobile`)다. 시트에 담은 노드는 어떻게 닫아도 제자리로 돌아온다. 설정 줄에서 값을 고르고 저장하는 길과 뒤로 가기는
tests/test_idvals_js.py 가 재고, 여기서는 그 저장이 머리와 편집 폼에 닿는 것만 본다.
시험마다 이슈 하나를 심고 장면(`_JS` 의 `S`) 하나를 돈다. 쓴 것은 트래커에서 읽는다. 서버 쪽 답은 tests/test_issue_side_set.py 와
tests/test_issue_head_done.py 가 잰다. Playwright·node 가 없으면 건너뛴다."""
import json
import os
import subprocess

import pytest

import batch
import commits
import console
import issues
import secretary_ledger
import sessionlist
import tracker
import helpers  # noqa: E402
from helpers import LiveConsole
from test_decpanel_js import PW, needs_browser
from test_repo_pick import w  # noqa: F401 — 저장소 다섯을 세우는 fixture

pytestmark = needs_browser
HOME = os.path.expanduser("~")                      # `w` 가 시험 동안 바꾼다 — 브라우저는 진짜 자리에 있다
SHOTS = os.environ.get("IDHEAD_SHOTS", "")          # 눈으로 볼 때만 — 폴더를 주면 장면마다 찍는다


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: ({}, ""))
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: ({}, 0))
    monkeypatch.setattr(console, "_registry_shown", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))      # 머리 줄이 「확인 중」에 안 멈추게
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    with LiveConsole() as c:
        yield c


_JS = r"""
import { chromium } from '__PW__';
const [scene, base, iid, shots] = process.argv.slice(2);
const URL_ = `${base}/issues/${iid}`;
const b = await chromium.launch();
const errs = [], posts = [];
async function open(where = '', desk = false) {
  const ctx = await b.newContext(desk ? { viewport: { width: 1280, height: 800 } }
    : { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
  const p = await ctx.newPage();
  p.on('pageerror', e => errs.push(String(e)));
  p.on('request', r => { if (r.method() === 'POST' && r.url().includes('/issues/')) posts.push([new URL(r.url()).pathname.replace(/^\/issues\/\d+/, ''), Object.fromEntries(new URLSearchParams(r.postData() || ''))]); });
  if (where) { await p.goto(base + '/keys'); }                     /* 뒤로 갈 앞 화면 */
  await p.goto(URL_ + where);
  await p.waitForFunction(() => document.readyState === 'complete');
  await p.waitForTimeout(50);
  return p;
}
const snap = async (p, n) => { if (shots) { await p.waitForTimeout(350); await p.screenshot({ path: `${shots}/${scene}-${n}.png` }); } };
const at = (p) => p.evaluate(() => { const s = document.querySelector('.sheet'), up = s.classList.contains('on'), i = document.getElementById('iset'), m = document.querySelector('.id-mpanel');
  return { up, label: up ? s.getAttribute('aria-label') : '', set: i.closest('.sheet') ? 'sheet' : i.parentNode.className, more: m.closest('.sheet') ? 'sheet' : m.parentNode.id,
    hash: location.hash, hold: document.querySelectorAll('#iset[data-fresh-hold],.id-mpanel[data-fresh-hold],#imore[data-fresh-hold]').length,
    focus: document.activeElement.id || document.activeElement.className || document.activeElement.tagName.toLowerCase(), n: document.querySelectorAll('#iset').length }; });
const home = (p) => p.waitForFunction(() => !document.querySelector('.sheet #iset, .sheet .id-mpanel') && !document.querySelector('.sheet.on'));
const row = (k) => `.sheet>#iset summary[data-v-open="${k}"]`;
/* 설정 줄을 눌러 시트 안의 판으로 들어간다 */
const enter = async (p, k) => { await p.tap(row(k)); await p.waitForFunction(k => { const e = document.querySelector('.sheet.on>.ivs .vp-in'); return e && e.getAttribute('data-vp-key') === k; }, k); };
const pickOf = (name) => `.sheet>.ivs .vo:has(.n:text-is("${name}"))`;
const val = (p, k) => p.evaluate(k => document.querySelector(`[data-rk-part="${k}-v"]`).innerText.replace(/\s+/g, ' ').trim(), k);
const toast = (p) => p.evaluate(() => { const t = document.querySelector('.nx-toast'); return t ? [t.querySelector('span').textContent, !!t.querySelector('button')] : null; });
const said = (p, t) => p.waitForFunction(t => { const e = document.querySelector('.nx-toast span'); return e && e.textContent.startsWith(t); }, t);
/* 폰은 머리의 ⋯ 를 걷었다(`data-pc`) — 떠 있는 메뉴 「이 화면」의 「더 보기」가 대신 누른다(이슈 #20111 판 4 결정 47) */
const moreCell = async (p) => { await p.tap('label.fabmain'); await p.waitForTimeout(350); await p.tap('.fabact[data-fk=more]'); };
/* 꼬리 줄의 값들을 ` · ` 로 이은 글 — 아이콘 이름은 뺀다 */
const tail = (p) => p.evaluate(() => [...document.querySelectorAll('.id-tail .ivb')].map(e => { const c = e.cloneNode(true);
  c.querySelectorAll('.msr').forEach(m => m.remove()); return c.textContent.replace(/\s+/g, ' ').trim(); }).join(' · '));
const idle = (p, k) => p.waitForFunction(k => !document.querySelector(`#iset summary[data-v-open="${k}"]`).hasAttribute('aria-busy'), k);
/* 상태가 서는 두 자리 — 꼬리 줄 첫 글, 설정 칸의 값과 고르기 — 와 머리 「완료」가 서 있나 */
const states = (p) => p.evaluate(() => ({ tail: (c => (c.querySelectorAll('.msr').forEach(m => m.remove()), c.textContent.trim()))(document.querySelector('.id-tail .pill').cloneNode(true)),
  v: document.querySelector('[data-rk-part="state-v"]').innerText.trim(), sel: document.querySelector('#iset form[data-rk-part="state"] select[name=state]').value,
  btn: !!document.querySelector('.id-done form:not([hidden])'), bar: !!document.querySelector('.fr-bar') }));
/* 걷은 일 둘째 줄과 그 자리 — 없어야 한다(이슈 #20621) */
const work = (p) => p.evaluate(() => { const b = document.querySelector('[data-rk-part="work"]'), c = b && getComputedStyle(b);
  return { line: !!document.querySelector('.id-wk'), box: b && !b.childElementCount ? [b.getBoundingClientRect().height, c.marginTop, c.marginBottom] : null }; });
const turns = (p, word) => p.waitForFunction(w => document.querySelector('[data-rk-part="state-v"]').innerText.trim() === w, word, { timeout: 4000 }).catch(() => {});
async function closeAndUndo(desk) {
  const p = await open('', desk), out = { start: await states(p), wk: [await work(p)] };
  if (desk) await p.click('.id-done button');
  else { await p.tap('label.fabmain'); await p.waitForTimeout(350); await p.tap('.fabact[data-fk=done]'); }      /* 폰은 머리 단추가 걷혀 「이 화면」 칸이 누른다 */
  await p.waitForSelector('#launch [data-dg-undo]'); await turns(p, '완료');
  out.closed = await states(p);
  out.wk.push(await work(p));
  out.lineUndo = await p.evaluate(() => document.querySelector('#launch [data-dg-undo]').getClientRects().length > 0);      /* 폰도 알림 줄 10초 뒤에 진단 줄 「취소」가 남는다 */
  await snap(p, (desk ? 'done-desk' : 'done-phone') + '-closed');
  if (!desk) { await p.tap('.id-set'); await p.waitForTimeout(350); out.sheet = await p.evaluate(() => document.querySelector('.sheet #iset [data-rk-part="state-v"]').innerText.trim()); await p.keyboard.press('Escape'); await home(p); }
  if (desk) await p.click('#launch [data-dg-undo]'); else await p.tap('.nx-toast button');
  await p.waitForFunction(() => document.querySelector('.id-done form:not([hidden])')); await turns(p, '열림');      /* 폰은 단추가 그려지지 않는다 — 숨김 표지만 본다 */
  out.undone = await states(p);
  out.wk.push(await work(p));
  await snap(p, (desk ? 'done-desk' : 'done-phone') + '-undone');
  out.posts = posts.map(x => [x[0], x[1].state, x[1].undo || '']);
  return out;
}
/* 넓은 화면의 ⋯ 가 그렇게 됐고 그 `toggle` 까지 처리됐다(표지와 주소는 거기서 바뀐다) — 안 되면 그대로 두어 아래 단언이 값을 보인다 */
const more = (p, open) => p.waitForFunction(o => { const m = document.getElementById('imore'); return m.open === o && m.hasAttribute('data-fresh-hold') === o; }, open, { timeout: 20000 }).catch(() => {});
const S = {
  /* 꼬리 줄 → 시트 → 닫는 길 넷. 노드는 늘 제자리로 */
  async sheet() {
    const p = await open(), out = { start: await at(p) };
    await p.evaluate(() => { document.getElementById('iset')._same = 1; });
    await p.tap('.id-set');
    out.up = await at(p);
    out.len = await p.evaluate(() => history.length);
    out.same = await p.evaluate(() => document.querySelector('.sheet>#iset')._same === 1);
    out.shown = await p.evaluate(() => ['.idh-tip', '#iset details[data-keep="iset-prio"]', '#iset .isethead', '.shead>b'].map(s => { const e = document.querySelector('.sheet ' + s); return !!e && e.getClientRects().length > 0; }));
    out.small = await p.evaluate(() => [...document.querySelectorAll('.sheet summary,.sheet button')].filter(e => e.getClientRects().length && Math.round(Math.min(e.getBoundingClientRect().height, e.getBoundingClientRect().width)) < 44).map(e => e.outerHTML.slice(0, 80)));
    out.over = await p.evaluate(() => [document.documentElement.scrollWidth - innerWidth, document.querySelector('.sheet').scrollWidth - document.querySelector('.sheet').clientWidth]);
    await snap(p, 'set');
    out.ways = {};
    await p.tap('.sheet .sclose'); await home(p); out.ways.x = await at(p);
    for (const [k, f] of [['esc', () => p.keyboard.press('Escape')], ['back', () => p.goBack()], ['scrim', () => p.touchscreen.tap(195, 20)]]) {
      await p.tap('.id-set'); await p.waitForTimeout(350); await f(); await home(p); out.ways[k] = await at(p);
    }
    out.url = p.url();
    return out;
  },
  /* 상태 — 보류로 걸고 되돌리고, 완료로 닫고 되돌린다 */
  async state() {
    const p = await open(), out = { steps: [], wk: [await work(p)] };
    await p.tap('.id-set');
    for (const [to, t, back] of [['보류', '보류로 바꿨다', '보류를 풀었다'], ['완료로 닫기', '완료로 닫았다', '닫기를 취소했다']]) {
      await enter(p, 'state'); await p.tap(pickOf(to)); await said(p, t); await idle(p, 'state');
      out.wk.push(await work(p));
      out.steps.push([await tail(p), await p.evaluate(() => !!document.querySelector('.id-done')), (await toast(p))[1]]);
      await p.tap('.nx-toast button'); await said(p, back); await idle(p, 'state');
      out.wk.push(await work(p));
      out.steps.push([await tail(p), await p.evaluate(() => document.querySelector('.id-done input[name=was]').value), (await toast(p))[1]]);
    }
    out.posts = posts;
    return out;
  },
  /* 머리 「완료」(이슈 #20144) — 닫으면 꼬리 줄과 설정 칸의 상태가 쪽을 다시 읽지 않아도 「완료」로, 취소하면 앞 상태로 돌아온다 */
  async doneDesk() { return closeAndUndo(true); },
  async donePhone() { return closeAndUndo(false); },
  /* 태그는 「저장」을 누르고 같은 알림을 받는다. 프로젝트는 편집 폼이 고를 수 있는 일정을, 유지보수 표기는 머리의 사실을 함께 바꾼다 */
  async typed() {
    const p = await open(), out = {};
    await p.tap('.id-set');
    await enter(p, 'tags'); await p.fill('.sheet>.ivs input[name=tags]', '');
    await p.tap('.sheet>.ivs button[type=submit]'); await said(p, '태그를 없음으로'); await idle(p, 'tags');
    out.tags = [await val(p, 'tags'), await toast(p), await p.evaluate(() => document.querySelector('.pane.edit [name=tags]').value), (await at(p)).up];
    await p.tap('.nx-toast button'); await said(p, '태그를 a, b 로 되돌렸다'); await idle(p, 'tags');
    out.back = [await val(p, 'tags'), await p.evaluate(() => document.querySelector('.pane.edit [name=tags]').value)];
    await enter(p, 'proj'); await p.tap(pickOf('알파')); await said(p, '프로젝트를 알파'); await idle(p, 'proj');
    out.proj = [await val(p, 'proj'), await p.evaluate(() => [document.querySelector('.pane.edit [name=project_ids]').checked, document.querySelectorAll('.pane.edit [name=milestone_ids]').length])];
    await enter(p, 'kind'); await p.tap(pickOf('유지보수')); await said(p, '유지보수 표기를'); await idle(p, 'kind');
    out.kind = await p.evaluate(() => document.querySelector('.id-tail .facts').innerText.includes('유지보수'));
    await snap(p, 'rows');
    return out;
  },
  /* 폰의 ⋯ — 시트에 담기고 요약설명이 보인다. 주소로 와도 같다 */
  async more() {
    let p = await open(), out = {};
    await moreCell(p);
    out.up = await at(p);
    out.sum = await p.evaluate(() => document.querySelector('.sheet #summary>summary').getClientRects().length);
    out.pos = await p.evaluate(() => getComputedStyle(document.querySelector('.sheet>.id-mpanel')).position);
    out.over = await p.evaluate(() => document.querySelector('.sheet').scrollWidth - document.querySelector('.sheet').clientWidth);
    await snap(p, 'more');
    /* 막을 눌러 닫은 손가락이 그 밑 「설정」을 누르지 않는다 */
    await p.waitForTimeout(350);
    const t = await p.evaluate(() => { const r = document.querySelector('.id-set').getBoundingClientRect(), s = document.querySelector('.sheet').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2, s.y]; });
    out.under = t[1] < t[2];
    await p.evaluate(() => { window._hs = []; addEventListener('hashchange', e => _hs.push(new URL(e.newURL).hash)); });
    await p.touchscreen.tap(t[0], t[1]); await home(p); await p.waitForTimeout(500);
    out.shut = await at(p); out.went = await p.evaluate(() => _hs);
    p = await open('#summary');
    out.hash = await at(p); out.hashOpen = await p.evaluate(() => [document.querySelector('.sheet #summary').open, document.getElementById('imore').open]);
    await snap(p, 'summary');
    await p.reload(); await p.waitForFunction(() => document.querySelector('.sheet.on #summary[open]'));
    out.reload = (await at(p)).label;
    await p.goBack(); await home(p);
    out.back = await at(p);
    return out;
  },
  /* 넓은 화면의 ⋯ — 뜬 칸이고 Esc·바깥 누름으로 닫힌다 */
  async desk() {
    let p = await open('', true), out = {};
    await p.click('#imore>summary'); await more(p, true);
    out.open = await p.evaluate(() => [document.getElementById('imore').open, getComputedStyle(document.querySelector('.id-mpanel')).position, document.querySelector('#imore').hasAttribute('data-fresh-hold'), !!document.querySelector('.sheet .id-mpanel')]);
    await p.click('#summary>summary');
    out.inside = await p.evaluate(() => [document.getElementById('imore').open, document.getElementById('summary').open]);
    await snap(p, 'pop');
    await p.keyboard.press('Escape');
    const st = () => p.evaluate(() => [document.getElementById('imore').open, document.activeElement === document.querySelector('#imore>summary'), document.getElementById('imore').hasAttribute('data-fresh-hold')]);
    await more(p, false); out.esc = await st();
    await p.click('#imore>summary'); await more(p, true); await p.click('.id-hrow>.card-title'); await more(p, false); out.outside = await st();
    await p.click('#imore>summary'); await more(p, true); await p.click('#iset summary[data-v-open=kind]'); await more(p, false);
    out.other = [(await st())[0], await p.evaluate(() => !!document.activeElement.closest('.ivp'))];      /* 다른 것을 누른 초점은 안 뺏는다 */
    p = await open('#summary', true); await more(p, true);
    out.hash = await p.evaluate(() => [document.getElementById('imore').open, document.getElementById('summary').open]);
    await p.keyboard.press('Escape'); await more(p, false); out.hashGone = await p.evaluate(() => location.href.endsWith(location.pathname));
    p = await open('#docs', true); await p.waitForFunction(() => document.querySelector('#docs details[data-keep-tab]').open, null, { timeout: 20000 }).catch(() => {});
    out.docs = await p.evaluate(() => document.querySelector('#docs details[data-keep-tab]').open);
    return out;
  },
  /* 조수 원장 닻 — 폰은 세 줄로 접힌 본문을 펴고, 넓은 화면은 그대로 원장 머리글이 보인다(이슈 #20640) */
  async ledger() {
    const out = {};
    for (const desk of [false, true]) {
      const p = await open('#ledger', desk);
      await p.waitForFunction(() => { const r = document.getElementById('ledger').getBoundingClientRect(); return r.height > 0 && r.top >= 0 && r.bottom <= innerHeight; }, null, { timeout: 10000 }).catch(() => {});
      out[desk ? 'desk' : 'phone'] = await p.evaluate(() => { const h = document.getElementById('ledger'), r = h.getBoundingClientRect(), c = document.querySelector('.pane.view>.id-clip'), t = h.nextElementSibling.getBoundingClientRect();
        return [h.textContent, r.top >= 0 && r.bottom <= innerHeight, c.scrollHeight <= c.clientHeight + 1, t.top < innerHeight]; });
      await snap(p, 'ledger-' + (desk ? 'desk' : 'phone'));
    }
    return out;
  },
  /* 본문의 한 절(이슈 #20839) — 접힌 본문이 펴지고 그 절이 위쪽에 칠해져 선다. 굴리면 칠이 걷힌다. 없는 절이면 그렇게 말한다 */
  async section() {
    const out = {}, name = encodeURIComponent('보낼-글');
    for (const desk of [false, true]) {
      const k = desk ? 'desk' : 'phone';
      let p = await open('#sec-' + name, desk);
      await p.waitForFunction(() => { const s = document.querySelector('.sec-hit'), r = s && s.getBoundingClientRect(); return r && r.height > 0 && r.top >= 0 && r.top < innerHeight / 3; }, null, { timeout: 10000 }).catch(() => {});
      const st = () => p.evaluate(() => { const s = document.querySelector('.sec-hit'), r = s.getBoundingClientRect(); return [r.top >= 0 && r.top < innerHeight / 3, s.firstElementChild.textContent, s.lastElementChild.textContent, s.classList.contains('read')]; });
      out[k] = await st();
      await snap(p, 'section-' + k);
      await p.evaluate(() => dispatchEvent(new Event(matchMedia('(pointer:coarse)').matches ? 'touchmove' : 'wheel'))); out[k + 'Read'] = (await st())[3];
      await p.evaluate(() => scrollBy(0, -60)); await p.waitForTimeout(300);
      const y0 = await p.evaluate(() => scrollY);
      await p.reload(); await p.waitForTimeout(700);
      out[k + 'Reload'] = await p.evaluate(y => [Math.abs(scrollY - y) < 40, location.hash, document.querySelectorAll('.sec-hit.read').length, document.querySelector('.id-clip').scrollHeight <= document.querySelector('.id-clip').clientHeight + 1], y0);
      await p.evaluate(() => { location.hash = '#sec-' + encodeURIComponent('배경'); });
      await p.waitForFunction(() => (document.querySelector('.sec-hit') || document.body).firstElementChild.textContent === '배경');
      out[k + 'Next'] = await p.evaluate(() => [document.querySelectorAll('.sec-hit').length, document.querySelector('.sec-hit').lastElementChild.textContent]);
      p = await open('#sec-' + encodeURIComponent('없는-절'), desk);
      await p.waitForSelector('.sec-gone');
      out[k + 'Gone'] = await p.evaluate(() => { const g = document.querySelector('.sec-gone'), r = g.getBoundingClientRect(); return [g.children[1].textContent, r.top >= 0 && r.bottom <= innerHeight, document.querySelectorAll('.sec-hit').length]; });
    }
    return out;
  },
  /* 옛 링크 — `#iset` 은 시트로 열리고 주소에서 빠지며 닫아도 떠 있지 않는다. `#irepo` 는 저장소 판의 시트다 */
  async links() {
    let p = await open('#iset'), out = {};
    await p.waitForSelector('.sheet.on>#iset');
    out.set = await at(p); out.url = p.url();
    await p.tap('.sheet .sclose'); await home(p);
    out.after = await p.evaluate(() => { const i = document.getElementById('iset'); return [i.matches(':target'), getComputedStyle(i).display]; });
    await p.goBack(); out.left = new URL(p.url()).pathname;
    p = await open('#irepo'); await p.waitForSelector('.sheet.on>.ivs');
    out.repo = [(await at(p)).label, new URL(p.url()).hash, await p.evaluate(() => getComputedStyle(document.getElementById('irepo')).display)];
    p = await open('#docs');
    out.docs = await p.evaluate(() => document.querySelector('#docs details[data-keep-tab]').open);
    return out;
  },
  /* ⋯ 시트 안 접이의 「바꾸기」와 설정 시트의 저장소 줄 — 둘 다 그 시트 안의 저장소 판이다 */
  async repo() {
    const p = await open(), out = {};
    await moreCell(p); await p.tap('.sheet .lfold>summary'); await p.waitForTimeout(400);
    out.fold = await p.evaluate(() => document.querySelector('.sheet .lfold form.lform').getClientRects().length);
    await snap(p, 'fold');
    await p.tap('.sheet a[href="#irepo"]:visible'); await p.waitForSelector('.sheet>.ivs .vp-in[data-vp-key=repo]');
    out.repo = await p.evaluate(() => [location.hash, document.querySelector('.sheet>.id-mpanel').getClientRects().length]);
    await p.tap('.sheet .sclose:visible'); await home(p);
    await p.tap('.id-set'); await enter(p, 'repo'); await p.tap(pickOf('Alpha'));
    await p.waitForSelector('.nx-toast button'); await idle(p, 'repo');
    out.picked = [(await at(p)).up, (await at(p)).label, (await toast(p))[0]];
    await snap(p, 'repo');
    return out;
  },
  /* ⋯ 시트에서 띄우기 — 폼이 나가고 시트가 걷힌다 */
  async launch() {
    const p = await open(), out = {};
    await p.route('**/session', r => r.fulfill({ status: 204, body: '' }));      /* 화면은 남는다 — 누른 뒤의 꼴을 본다 */
    await moreCell(p); await p.tap('.sheet .lfold>summary'); await p.waitForTimeout(400);
    await p.evaluate(() => { document.querySelector('.sheet .lfold form[data-launch] .acts button[type=submit]').click(); });
    await home(p);
    out.busy = await p.evaluate(() => [document.getElementById('launch').dataset.busy, document.querySelector('.id-mpanel').parentNode.id]);
    out.posts = posts.map(x => x[0]);
    return out;
  },
  /* 본문 「펼치기」 — 세 줄 안이면 없고 폭이 좁아져 넘치면 선다 */
  async body() {
    const p = await open(), out = {};
    const st = () => p.evaluate(() => { const l = document.querySelector('.bodylbl'), c = document.querySelector('.id-clip'); return [l.getClientRects().length > 0, c.scrollHeight > c.clientHeight + 1]; });
    out.wide = await st();
    await p.setViewportSize({ width: 320, height: 844 }); await p.waitForTimeout(100); out.narrow = await st();
    await p.tap('.bodylbl'); await p.waitForTimeout(50); out.open = await st();
    await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(100); out.again = await st();
    return out;
  },
  /* 접힌 본문의 아래 끝이 글줄 가운데를 지나지 않는다 */
  async cut() {
    const p = await open();
    return { cut: await p.evaluate(() => {
      const c = document.querySelector('.id-clip'), end = c.getBoundingClientRect().bottom, r = document.createRange();
      r.selectNodeContents(c);
      return [c.scrollHeight > c.clientHeight, [...r.getClientRects()].filter(b => b.height < 30 && b.top < end - 2 && b.bottom > end + 2).length];
    }) };
  },
  /* 기록 쓰기 — `r` 로 펴고, Esc·「닫기」로 접어도 글이 남고, 쓰던 글이 있으면 화면이 스스로 다시 안 받는다(이슈 #20621 결정 10) */
  async write() {
    const p = await open('', true), out = {};
    const st = () => p.evaluate(() => { const d = document.querySelector('details.logw'), a = document.activeElement, s = d.firstElementChild;
      return { open: d.open, focus: a === s ? 'summary' : (a.name || a.tagName.toLowerCase()), label: s.innerText.replace(/\s+/g, ' ').trim().replace(/^edit_note /, ''), text: d.querySelector('textarea').value }; });
    /* 다시 실려 스크립트가 다 설 때까지 — 시간으로 기다리면 느린 기계에서는 떠나는 문서에 묻다가 진다. 전에 누르면 글쇠도 안 듣는다 */
    const reloads = async () => { await p.evaluate(() => { window._same = 1; wdFresh.check('push', false, true); }); await p.waitForFunction(() => window._same !== 1 && document.readyState === 'complete'); return true; };
    out.start = await st();
    /* 빈 채로 편 칸은 다시 받기를 막지 않는다 */
    await p.keyboard.press('r'); out.r = await st();
    await p.evaluate(() => document.activeElement.blur());
    out.emptyReload = await reloads();
    await p.keyboard.press('r'); await p.keyboard.type('쓰던 글');
    await p.evaluate(() => document.querySelector('.logw textarea').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', isComposing: true, bubbles: true, cancelable: true })));
    out.composing = (await st()).open;
    await p.keyboard.press('Escape'); out.esc = await st();
    out.keptReload = await reloads(); out.kept = await st();
    await p.keyboard.press('r'); out.again = await st();
    await p.click('.logw .cp-log [data-logw-close]'); out.button = await st();
    /* 다른 탭을 고른 채 접었으면 `r` 은 그 탭의 칸으로 */
    await p.click('.logw>summary'); await p.waitForFunction(() => document.activeElement.name === 'text');
    await p.click('.logw label[for$="-2"]'); await p.fill('.logw input[name=title]', '후속');
    await p.click('.logw .cp-follow [data-logw-close]'); await p.keyboard.press('r'); out.follow = await st();
    out.over = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    return out;
  },
  /* 시트가 열린 채 메뉴 시트가 같은 껍데기를 쓰거나 화면이 넓어져도 노드를 잃지 않는다 */
  async keep() {
    const p = await open(), out = {};
    await p.tap('.id-set');
    await p.setViewportSize({ width: 1200, height: 900 }); await home(p);
    out.wide = await at(p);
    await p.setViewportSize({ width: 390, height: 844 });
    await moreCell(p); await p.evaluate(() => { esqSheet.close(); esqSheet.open('<p>남의 시트</p>', {}); });      /* 내려가는 사이 다른 시트 */
    await p.waitForTimeout(500);
    out.over = [await p.evaluate(() => document.querySelector('.id-mpanel').parentNode.id), await p.evaluate(() => document.querySelector('.sheet').innerText.trim())];
    return out;
  },
};
const out = await S[scene]();
out.errs = errs;
console.log(JSON.stringify(out));
await b.close();
"""


def _run(live, scene, iid, tmp_path):
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    p = subprocess.run(["node", str(js), scene, live.base, str(iid), SHOTS], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "HOME": HOME})
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got.pop("errs") == []
    return got


def _issue(conn, **kw):
    """`src` 를 꼭 준다(이슈 #20621) — 안 주면 출처 줄에 시험 파일과 cwd 의 경로가 실려, 워크트리 이름이 길수록 ⋯ 판이 길어진다. 머지 게이트의
    자리(`.worktrees/_gate-<브랜치>`)에서만 판이 설정 줄을 덮어 `desk` 장면이 졌다."""
    iid = tracker.create(conn, kw.pop("title", "머리를 줄인 이슈"), size="M", body=kw.pop("body", "본문 한 줄"), src=("web", "시험"))
    tracker.update(conn, iid, **{"tags": "a,b", "prio": "normal", "owner": "me", **kw})
    return iid


def test_tail_opens_settings_and_every_way_of_closing_brings_them_back(live, conn, tmp_path):
    got = _run(live, "sheet", _issue(conn), tmp_path)
    shut = {"up": False, "label": "", "set": "id-side", "more": "imore", "hash": "", "hold": 0, "n": 1}
    assert got["start"] == shut | {"focus": "body"}
    assert got["up"] == {"up": True, "label": "설정", "set": "sheet", "more": "imore", "hash": "", "hold": 1, "focus": "b", "n": 1}
    assert got["same"] and got["shown"] == [True, True, False, True] and got["small"] == [] and got["over"] == [0, 0]
    assert got["ways"].pop("scrim").pop("focus") == "body"            # 막을 누른 손가락이 초점을 가져간다
    assert got["ways"] == {k: shut | {"focus": "id-set"} for k in ("x", "esc", "back")}
    assert got["url"].endswith("/issues/1")


def test_state_goes_to_the_state_route_and_comes_back_exactly(live, conn, tmp_path):
    iid = _issue(conn)
    tracker.add_session(conn, iid, "i1x", bg_id="ab12cd34")          # 회차가 있는 열린 이슈 — 보류를 풀면 진행으로 바꿔 읽던 자리
    got = _run(live, "state", iid, tmp_path)
    (hold, _, u1), (opened, was1, _), (done, btn, u2), (again, was2, _) = got["steps"]
    assert hold.split(" · ")[0].endswith("보류") and done.split(" · ")[0].endswith("닫힘") and opened == again and u1 and u2 and not btn
    assert was1 == was2 == "open"                                     # 머리 「완료」 폼도 지금 상태다
    assert [p[0] for p in got["posts"]] == ["/state"] * 4
    assert got["posts"][2][1] == {"token": "tok", "back": "/issues", "state": "done", "was": "open", "undo_any": "1", "end": "완료", "fmt": "json"}
    row = tracker.get(conn, iid)
    assert (row["state"], row["end_kind"]) == ("open", "")


@pytest.mark.parametrize("scene,was,word", [("doneDesk", "open", "열림"), ("donePhone", "doing", "진행")])
def test_head_done_redraws_tail_and_state_row_and_undo_brings_them_back(live, conn, tmp_path, scene, was, word):
    """이슈 #20144 — 머리 「완료로 닫기」로 닫으면 쪽을 다시 읽지 않아도 꼬리 줄은 「닫힘」, 설정 칸의 상태는 「완료」가 되고, 취소하면 닫기 전 상태로 돌아온다."""
    iid = _issue(conn, state=was)
    got = _run(live, scene, iid, tmp_path)
    look = lambda s: (s["tail"].split()[-1], s["v"], s["sel"], s["btn"])  # noqa: E731
    assert look(got["start"]) == (word, word, was, True)
    assert look(got["closed"]) == ("닫힘", "완료", "done", False)        # 꼬리 줄의 알약은 닫힌 이슈면 「닫힘」만(이슈 #20621)
    assert look(got["undone"]) == (word, word, was, True)
    assert got["lineUndo"]                                              # 폰도 진단 줄에 「취소」가 남는다
    if scene == "donePhone":
        assert got["sheet"] == "완료"                                   # 꼬리 줄을 눌러 연 설정 시트도 같은 값
    assert got["posts"] == [["/state", "done", ""], ["/state", was, "1"]]
    assert tracker.get(conn, iid)["state"] == was


def _followup(conn, first):
    """`first` 의 세션이 곁에서 만든 이슈 — 이슈 둘인 일이 된다."""
    child = tracker.create(conn, "곁에서 만든 이슈", size="S")
    conn.execute("UPDATE issue SET from_id=? WHERE id=?", (first, child))
    conn.commit()


@pytest.mark.parametrize("scene,times", [("doneDesk", 3), ("donePhone", 3), ("state", 5)])
def test_head_never_draws_the_work_line(live, conn, tmp_path, scene, times):
    """머리의 「일 아직」 줄과 그 자리를 걷었다(이슈 #20621 작업 7) — 닫고 취소하며 머리를 다시 그려도 돌아오지 않는다."""
    iid = _issue(conn) if scene == "state" else _issue(conn, state="doing")
    if scene == "state":
        tracker.add_session(conn, iid, "i1x", bg_id="ab12cd34")
    _followup(conn, iid)
    assert _run(live, scene, iid, tmp_path)["wk"] == [{"line": False, "box": None}] * times


def test_typed_rows_keep_their_save_button_and_share_the_undo(live, conn, tmp_path):
    iid = _issue(conn)
    pid = tracker.project_create(conn, "alpha", "알파")
    tracker.milestone_add(conn, pid, "시연", "2026-12-20")
    got = _run(live, "typed", iid, tmp_path)
    assert got["tags"] == ["없음", ["태그를 없음으로 바꿨다", True], "", True]
    assert got["back"] == ["#a #b", "a,b"]
    assert got["proj"] == ["알파", [True, 1]]                         # 편집 폼이 고를 수 있는 일정도 따라온다
    assert got["kind"] is True


def test_more_is_a_sheet_on_phones(live, conn, tmp_path):
    got = _run(live, "more", _issue(conn), tmp_path)
    assert got["up"] == {"up": True, "label": "더 보기", "set": "id-side", "more": "sheet", "hash": "", "hold": 1, "focus": "b", "n": 1}
    assert got["sum"] == 1 and got["pos"] == "static" and got["over"] == 0
    shut = {"up": False, "label": "", "set": "id-side", "more": "imore", "hash": "", "hold": 0, "n": 1}
    assert got["under"] and got["went"] == [] and got["shut"] == shut | {"focus": got["shut"]["focus"]}                      # 막을 누른 손가락이 설정을 열지 않는다
    assert got["hash"]["label"] == got["reload"] == "더 보기" and got["hashOpen"] == [True, False]      # 요약이 끝나 다시 읽어도 열려 있다
    assert got["back"] == shut | {"focus": got["back"]["focus"]}


def _report(conn, iid, n):
    for i in range(n):
        conn.execute("INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)", (iid, f"리포트 {i}", 1, f"2026-11-05T00:00:0{i}"))
    conn.commit()


def test_more_floats_on_wide_screens_and_closes_by_esc_and_outside(live, conn, tmp_path):
    iid = _issue(conn)
    _report(conn, iid, 3)
    got = _run(live, "desk", iid, tmp_path)
    assert got["open"] == [True, "absolute", True, False] and got["inside"] == [True, True]
    assert got["esc"] == [False, True, False] and got["outside"] == [False, True, False] and got["other"] == [False, True]
    assert got["hash"] == [True, True] and got["hashGone"] and got["docs"] is True


def test_ledger_link_opens_the_folded_body_at_the_ledger(live, conn, tmp_path):
    rows = "\n".join(f"| 12-0{n} 10:00 | 부탁 {n} | 진행 | — | 다음 {n} |" for n in range(1, 8))
    body = "\n".join(("조수가 사는 이슈다.", "", secretary_ledger.BEGIN, secretary_ledger.HEAD, "", secretary_ledger.EMPTY, rows, secretary_ledger.END))
    iid = tracker.create(conn, "[조수] 관제소", size="S", tags=secretary_ledger.TAG, body=body)
    for n in range(40):
        tracker.add_log(conn, iid, f"기록 {n}")
    got = _run(live, "ledger", iid, tmp_path)
    assert got["phone"] == got["desk"] == ["조수 원장", True, True, True]


def test_section_link_marks_that_part_of_the_body(live, conn, tmp_path):
    long = "\n\n".join(f"{n}번째 문단이다. 이 글은 화면을 넘기려고 길게 적었다." for n in range(40))
    iid = _issue(conn, body=f"## 배경\n\n{long}\n\n끝 문단\n\n## 보낼 글\n\n안녕하세요.\n\n### 덧붙임\n\n감사합니다.\n\n## 뒤\n\n한 줄")
    got = _run(live, "section", iid, tmp_path)
    for k in ("phone", "desk"):
        assert got[k] == [True, "보낼 글", "감사합니다.", False] and got[k + "Read"] is True and got[k + "Next"] == [1, "끝 문단"], got
        assert got[k + "Reload"] == [True, "", 1, True], got          # 읽던 자리와 편 본문이 그대로다
        said, seen, marks = got[k + "Gone"]
        assert said.startswith("「없는 절」 절이 지금 이슈 본문에 없다") and seen and marks == 0


def test_old_links_never_land_on_hidden_content(live, w, tmp_path):  # noqa: F811
    """Review Focus 5 — 흐름 화면 칩의 `#iset`·`#irepo` 와 리포트 목록의 `#docs`."""
    iid = _issue(w, tags="repo:aa")
    _report(w, iid, 3)
    got = _run(live, "links", iid, tmp_path)
    assert got["set"]["label"] == "설정" and got["set"]["hash"] == "" and got["url"].endswith(f"/issues/{iid}")
    assert got["after"] == [False, "none"] and got["left"] == "/keys"                                   # 한 번 뒤로 가면 앞 화면이다
    assert got["repo"] == ["저장소 고르기", "", "none"] and got["docs"] is True


def test_repo_choices_are_not_buried_under_the_sheet(live, w, tmp_path):  # noqa: F811
    iid = _issue(w, tags="repo:nt", state="done")                 # 끝난 이슈 — 접이가 ⋯ 안이고, 못 띄우는 저장소라 거기에 「바꾸기」가 선다
    got = _run(live, "repo", iid, tmp_path)
    assert got["fold"] == 1 and got["repo"] == ["", 0]
    assert got["picked"][:2] == [True, "설정"] and tracker.get(w, iid)["tags"] == "repo:aa"


def test_launching_from_the_more_sheet_clears_it(live, w, tmp_path):  # noqa: F811
    got = _run(live, "launch", _issue(w, tags="repo:aa", state="done"), tmp_path)
    assert got["busy"] == ["1", "imore"] and got["posts"] == ["/session"]


def test_body_label_only_when_the_text_is_cut(live, conn, tmp_path):
    got = _run(live, "body", _issue(conn, body="폭이 좁아지면 넉 줄이 되는 본문이다. " * 3 + "그래도 조금 더 이어지는 말."), tmp_path)
    assert got == {"wide": [False, False], "narrow": [True, True], "open": [True, False], "again": [False, False]}


def test_folded_body_never_cuts_through_a_line(live, conn, tmp_path):
    body = "## 사람 말\n\n첫 문단이다.\n\n- 목록 하나\n- 목록 둘\n\n" + "긴 문단이다. " * 20
    assert _run(live, "cut", _issue(conn, body=body), tmp_path)["cut"] == [True, 0]


def test_moved_nodes_survive_rotation_and_other_sheets(live, conn, tmp_path):
    got = _run(live, "keep", _issue(conn), tmp_path)
    assert got["wide"]["set"] == "id-side" and got["wide"]["hold"] == 0
    assert got["over"] == ["imore", "남의 시트"]


def test_record_box_opens_by_key_and_keeps_the_draft_through_a_refetch(live, conn, tmp_path):
    got = _run(live, "write", _issue(conn), tmp_path)
    shut = {"open": False, "focus": "summary", "label": "기록 쓰기 r", "text": ""}
    assert got["start"] == {**shut, "focus": "body"}
    assert got["r"] == {"open": True, "focus": "text", "label": "기록 쓰기 r", "text": ""}
    assert got["emptyReload"] is True and got["composing"] is True and got["keptReload"] is True      # 기기에 남은 글은 다시 받기를 막지 않는다(이슈 #20683)
    draft = {"open": False, "focus": "summary", "label": "쓰던 글 있음 r", "text": "쓰던 글"}
    assert got["esc"] == draft and got["kept"] == {**draft, "focus": "body"} and got["button"] == draft
    assert got["again"] == {"open": True, "focus": "text", "label": "기록 쓰기 r", "text": "쓰던 글"}
    assert got["follow"]["open"] and got["follow"]["focus"] == "title" and got["over"] == 0
