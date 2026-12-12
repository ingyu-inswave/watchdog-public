"""목록과 대화 키보드(이슈 #20252 판 4) — 서버가 그린 진짜 이슈 목록과 대화 면을 실제 브라우저에서 키 층(`web/keys.js`)·작업 흐름
(`web/flow.js`)·대화 면(`web/sessionchat.js`·`web/talkmenu.js`)으로 돌린다.

- `t` — 고정·고정 풀기. 이슈 목록은 포커스한 행의 「고정」 줄(숨은 시트 줄, `flow_view._pin_form`)을 판과 같은 JSON 길로 내고 10초
  되돌리기 알림을 세운다. 대화 면은 ⋮ 메뉴 「이슈 고정」과 같은 길(`/talk/pin`, 알림 줄). 글 칸 안과 떠 있는 층에서는 아무 일 없다.
- `→` — 이슈 목록 행에서 판이 닫혀 있으면 그 행의 주 링크(대화)로 들어가고 들어간 이슈를 이 탭에 적는다(`wd.talkfrom`). 판이 열려 있으면
  종전대로 판으로 들어간다.
- `Esc` — 대화 면 글 칸에서 흐름 상자로(쓰던 글은 그대로). 떠 있는 층(⋮ 메뉴)이 있으면 그것부터 닫는다. 흐름 상자에서 PageDown 이 흐름을
  굴린다.
- `←` — 대화 면 글 칸 밖에서 목록으로. 목록에서 왔으면 뒤로 가기, 바로 왔으면 목록을 열고 그 이슈 행에 포커스. 글 칸 안의 ←·→ 는 글자
  사이 이동 그대로다.

서버 답은 가짜다(라우트가 받은 것을 적고 정해진 꼴로 답한다). Playwright·node 가 없으면 건너뛴다."""
import json
import os
import re
import subprocess

import pytest
from helpers import inline_assets, new_issue

import commits
import config
import flow
import flow_view as fv
import sessionlist as sl
import talkview
import tracker
from test_decpanel_js import PW, needs_browser
from test_flow_page import NOW
from test_flow_undo_js import _sess

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function open(path){
  const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } });
  const log = { posts: [], gets: [] }, pinned = new Set();
  await ctx.route('**/*', async (route) => {
    const q = route.request(), u = new URL(q.url());
    if (u.origin !== ORIGIN) return route.abort();
    const html = (body) => route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body }).catch(() => {});
    const json = (obj) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(obj) }).catch(() => {});
    if (q.method() === 'POST') {
      const f = new URLSearchParams(q.postData() || ''), m = /^\/issues\/(\d+)\/talk\/pin$/.exec(u.pathname);
      log.posts.push([u.pathname, Object.fromEntries(f)]);
      if (!m) return route.fulfill({ status: 204, body: '' }).catch(() => {});
      const id = +m[1];
      if (f.get('on') === '1') { pinned.add(id); return json({ ok: true, pinned: true, ids: [id], ranks: {} }); }
      pinned.delete(id); return json({ ok: true, pinned: false, ids: [id], ranks: { [id]: 1 } });
    }
    log.gets.push(u.pathname);
    if (u.pathname === '/issues') return html(P.list);
    if (u.pathname === '/issues/flow') return html(P.frag);
    const pn = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);
    if (pn) return html(P.panels[pn[1]]);
    if (/^\/issues\/\d+(\/talk)?$/.test(u.pathname)) return html(P.talk);
    return route.fulfill({ status: 404, body: '' }).catch(() => {});
  });
  const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(ORIGIN + path); await page.waitForLoadState('load'); await wait(300);
  return { ctx, page, log, errs };
}
const at = (page) => page.evaluate(() => { const a = document.activeElement;
  return a ? (a.getAttribute('data-key') || (a.classList.contains('sc-body') ? 'sc-body' : a.tagName)) : null; });
const path = (page) => new URL(page.url()).pathname;
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.nx-toast'); return t ? t.querySelector('span').textContent : null; });
const pins = (log) => log.posts.filter((x) => /\/pin$/.test(x[0]));     /* 키 사용 날(`/keys/used`) 같은 다른 POST 는 빼고 센다 */
const note = (page) => page.evaluate(() => { const t = document.querySelector('#sessionchat .tk-noteslot .tk-note'); return t ? t.textContent : null; });
async function toRow(page, key){
  for (let i = 0; i < 8; i++) {
    await page.keyboard.press('j');
    if (await page.evaluate((k) => document.activeElement.getAttribute('data-key') === k, key)) return;
  }
  throw new Error('j 로 ' + key + ' 에 닿지 못했다');
}
const ROW = 'issue-' + P.plain;
try {
  out.hk = null;
  /* 이슈 목록 t — 포커스한 행의 고정 줄을 판과 같은 JSON 길로, 되돌리기 알림. 글 칸·겹침 도움말에서는 아무 일 없다 */
  { const { ctx, page, log, errs } = await open('/issues');
    out.hk = await page.evaluate(() => !!window._hk);
    await toRow(page, ROW);
    await page.keyboard.press('t'); await page.waitForSelector('.nx-toast');
    out.pinList = { posts: pins(log), toast: await toast(page), path: path(page) };
    await page.evaluate(() => document.querySelector('.nx-toast') && document.querySelector('.nx-toast').remove());
    const n = pins(log).length;
    await page.keyboard.press('Shift+Slash'); await page.waitForSelector('dialog.keyhelp[open]');
    out.helpRows = await page.evaluate(() => [...document.querySelectorAll('dialog.keyhelp p')].map((p) => p.textContent));
    await page.keyboard.press('Escape'); await wait(100);
    await page.keyboard.press('t'); await wait(400);
    out.pinAfterHelp = pins(log).length - n;              /* 겹침을 닫은 뒤의 t 는 다시 낸다 */
    const m = pins(log).length;
    await page.keyboard.press('Shift+Slash'); await page.waitForSelector('dialog.keyhelp[open]');
    await page.keyboard.press('t'); await wait(400);      /* 겹침 거르기 칸에 쳐진다 — 고정이 아니다 */
    out.pinInHelp = pins(log).length - m;
    out.listErrs = errs; await ctx.close(); }

  /* → — 판이 닫혀 있으면 대화로(들어간 이슈를 적는다), 판이 열려 있으면 판으로 */
  { const { ctx, page, errs } = await open('/issues');
    await toRow(page, ROW);
    await page.keyboard.press('ArrowRight'); await page.waitForURL('**/talk**'); await page.waitForLoadState('load');
    out.right = { path: path(page), mark: await page.evaluate(() => JSON.parse(sessionStorage.getItem('wd.talkfrom'))) };
    out.rightErrs = errs; await ctx.close(); }
  { const { ctx, page } = await open('/issues');
    await page.click(`[data-key="${ROW}"] [data-nav-main]`);           /* 데스크톱 한 번 누름이 판을 연다 */
    await page.waitForSelector(`[data-pane=detail]:not([hidden]) [data-panel="${P.plain}"]`);
    await page.evaluate((k) => { const r = document.querySelector(`[data-key="${k}"]`); r.focus(); }, ROW);
    await page.keyboard.press('ArrowRight'); await wait(300);
    out.rightPanel = { path: path(page), inPanel: await page.evaluate(() => document.querySelector('[data-pane=detail]').contains(document.activeElement)),
                       mark: await page.evaluate(() => sessionStorage.getItem('wd.talkfrom')) };
    await ctx.close(); }

  /* 대화 면 — 글 칸 ←→·t 는 글, Esc 는 흐름으로(글은 그대로), 흐름에서 PageDown 이 굴리고 ← 는 목록으로(바로 왔으면 목록을 열고 그 행에 포커스) */
  { const { ctx, page, log, errs } = await open(`/issues/${P.plain}/talk`);
    await page.evaluate(() => { const f = document.createElement('div'); f.style.height = '4000px'; f.textContent = '긴 흐름';
      const b = document.querySelector('#sessionchat .sc-body'); b.appendChild(f); b.scrollTop = 0; });
    const ta = '#sessionchat textarea[name=text]';
    await page.$eval(ta, (t) => { t.disabled = false; });   /* 흐름 조각이 없어(가짜 서버) 받는 세션을 모르는 잠금 — 키만 잰다 */
    await page.click(ta); await page.keyboard.type('쓰던 글');
    await page.keyboard.press('ArrowLeft'); await page.keyboard.press('ArrowLeft'); await page.keyboard.press('ArrowRight'); await page.keyboard.press('t');
    out.typing = { path: path(page), at: await at(page), value: await page.$eval(ta, (t) => [t.value, t.selectionStart]), posts: pins(log).length };
    await page.keyboard.press('Escape');
    out.esc = { at: await at(page), value: await page.$eval(ta, (t) => t.value), name: await page.$eval('#sessionchat .sc-body', (b) => [b.getAttribute('tabindex'), b.getAttribute('aria-label')]),
                ring: await page.$eval('#sessionchat .sc-body', (b) => getComputedStyle(b).outlineStyle) };
    const s0 = await page.$eval('#sessionchat .sc-body', (b) => b.scrollTop);
    await page.keyboard.press('PageDown'); await wait(400);
    out.pgdn = [s0, await page.$eval('#sessionchat .sc-body', (b) => b.scrollTop), await at(page)];
    /* 층이 먼저 — ⋮ 메뉴가 열린 동안 Esc 는 메뉴만 닫고 흐름으로 가지 않는다 */
    await page.click('#sessionchat .tk-dmore'); await page.waitForSelector('#sessionchat .tk-menu:not([hidden])');
    const before = await at(page);
    await page.keyboard.press('t'); await wait(300);
    out.layerT = pins(log).length;
    await page.keyboard.press('Escape'); await wait(100);
    out.layered = { menu: await page.$eval('#sessionchat .tk-menu', (m) => m.hidden), at: await at(page), before };
    await page.keyboard.press('Escape');
    out.layered.second = await at(page);
    /* t — ⋮ 「이슈 고정」과 같은 길, 알림 줄 */
    await page.keyboard.press('t'); await page.waitForSelector('#sessionchat .tk-noteslot .tk-note');
    out.pinTalk = { posts: pins(log), note: await note(page) };
    /* ← — 바로 들어온 면이라 목록을 열고 그 행에 포커스한다. 같은 이슈의 묵은 표지(옛 거르기 주소)가 있어도 그 주소로 가지 않는다 —
       표지의 목록 주소는 뒤로 가기를 가를 때만 쓴다 */
    await page.evaluate((k) => sessionStorage.setItem('wd.talkfrom', JSON.stringify({ iid: k.slice(6), key: k, list: '/issues?q=foo' })), ROW);
    await page.keyboard.press('Escape');
    await page.keyboard.press('ArrowLeft'); await page.waitForURL(ORIGIN + '/issues'); await page.waitForLoadState('load'); await wait(300);
    out.back = { path: path(page) + new URL(page.url()).search, at: await at(page),
                 seen: await page.evaluate((k) => { const r = document.querySelector(`[data-key="${k}"]`).getBoundingClientRect();
                   return r.top >= 0 && r.bottom <= window.innerHeight; }, ROW) };
    out.talkErrs = errs; await ctx.close(); }

  /* 목록에서 → 로 들어간 대화 면의 ← 는 뒤로 가기 — 목록의 그 행으로 돌아온다 */
  { const { ctx, page, errs } = await open('/issues');
    await toRow(page, ROW);
    await page.keyboard.press('ArrowRight'); await page.waitForURL('**/talk**'); await page.waitForLoadState('load'); await wait(300);
    const len = await page.evaluate(() => history.length);
    await page.keyboard.press('Escape');
    await page.keyboard.press('ArrowLeft'); await page.waitForURL(ORIGIN + '/issues'); await page.waitForLoadState('load'); await wait(300);
    out.backHist = { len, after: await page.evaluate(() => history.length), at: await at(page),
                     nav: await page.evaluate(() => performance.getEntriesByType('navigation')[0].type) };
    out.histErrs = errs; await ctx.close(); }

  /* 데스크톱 앱 창 — 셸이 열린 목록 칸(`?wdslot=1`)을 다시 싣지 않고 앞으로 내면 창이 포커스를 받는다. 대화 칸의 ← 가 적은 자리(「‹」 목록 주소,
     칸 표시 없이)가 그 행으로 돌린다. 제출 때 적은 자리(`v` 없음)와 다른 목록의 자리는 쓰지 않는다 */
  { const { ctx, page, errs } = await open('/issues?wdslot=1');
    const front = async (rec) => { await page.evaluate((rec) => { document.activeElement && document.activeElement.blur();
      sessionStorage.setItem('esq:fk', JSON.stringify(rec)); window.dispatchEvent(new Event('focus')); }, rec); await wait(100);
      return [await at(page), await page.evaluate(() => sessionStorage.getItem('esq:fk') !== null)]; };
    const now = await page.evaluate(() => Date.now());
    out.paneSubmit = await front({ p: '/issues?wdslot=1', k: 'k:' + ROW + '\ns', t: now });
    out.paneOther = await front({ p: '/issues?q=foo', k: 'k:' + ROW + '\ns', t: now, v: 1 });
    out.paneBack = await front({ p: '/issues', k: 'k:' + ROW + '\ns', t: now, v: 1 });
    out.paneErrs = errs; await ctx.close(); }

  /* 알림 판(web/noteover.js) 안의 대화 면 — ← 는 머리 「‹」 처럼, Esc 는 판의 Esc 처럼 판을 닫는다. 밑 목록은 그대로다 */
  out.over = {};
  for (const k of ['ArrowLeft', 'Escape']) {
    const { ctx, page, errs } = await open('/issues');
    const ok = await page.evaluate((src) => new Promise((res) => { const ch = new MessageChannel(); ch.port1.onmessage = (e) => res(e.data);
      navigator.serviceWorker.dispatchEvent(new MessageEvent('message', { data: { type: 'wd-over', url: src }, ports: [ch.port2] })); }),
      `/issues/${P.plain}/talk`);
    await page.waitForSelector('dialog.nover[open]');
    const fr = page.frameLocator('dialog.nover iframe');
    await fr.locator('#sessionchat .sc-body').waitFor({ state: 'attached' }); await wait(600);
    await fr.locator('#sessionchat .tk-dmore').focus();              /* 글 칸 밖 머리 ⋮ 단추 — 판 안 문서에 포커스 */
    const inner = await page.evaluate(() => document.querySelector('dialog.nover iframe').contentWindow.location.search);
    await page.keyboard.press(k); await wait(500);
    out.over[k] = { ok, inner, open: await page.locator('dialog.nover').count(), path: path(page), errs };
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture
def scene(monkeypatch, tmp_path):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    monkeypatch.setattr(config, "BASE_PATH", "")
    conn = tracker.connect()
    ids = {k: new_issue(conn, k) for k in ("plain", "other")}
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (ids["plain"],))
    _sess(conn, ids["plain"])
    conn.commit()
    rows = {i: fv._attach_boards(conn, [flow.one(conn, i, now=NOW)])[0] for i in ids.values()}
    conn.close()
    lst = '<div class="wf-list" data-pane="list">' + "".join(fv.row_html(r, token="T") for r in rows.values()) + "</div>"
    body = re.sub(r'<div class="wf-list lite".*?(?=<aside class="wf-detail")', lambda _m: lst, inline_assets(fv.render_page("T", now=NOW)),
                  count=1, flags=re.S)
    if lst not in body:
        pytest.fail("목록 자리를 못 찾았다")
    code, talk = talkview.render_page("tok", ids["plain"], agents={}, registry=None)
    assert code == 200
    (tmp_path / "p.json").write_text(json.dumps({**ids, "list": body, "frag": lst, "talk": inline_assets(talk),
                                                     "panels": {str(i): fv.render_panel("T", i, now=NOW)[1] for i in ids.values()}}), encoding="utf-8")
    return ids, tmp_path


@needs_browser
def test_list_and_talk_keys_in_a_browser(scene):
    ids, tmp = scene
    js = tmp / "s.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    plain, row = ids["plain"], f"issue-{ids['plain']}"
    assert got["hk"] is True
    assert got["listErrs"] == got["rightErrs"] == got["talkErrs"] == got["histErrs"] == []
    # t — 이슈 목록: 판의 고정 줄과 같은 JSON 길, 10초 되돌리기 알림. 겹침 도움말에 줄이 선다. 겹침 거르기 칸에 친 t 는 고정이 아니다
    assert got["pinList"] == {"posts": [[f"/issues/{plain}/talk/pin", {"token": "T", "back": "flow", "on": "1", "fmt": "json"}]],
                              "toast": f"#{plain} 고정했다", "path": "/issues"}
    assert any(r.startswith("t고정 · 고정 풀기") for r in got["helpRows"]), got["helpRows"]
    assert got["pinAfterHelp"] == 1 and got["pinInHelp"] == 0
    # → — 판이 닫혀 있으면 행 링크(대화)로, 들어간 이슈를 적는다. 판이 열려 있으면 판으로(쪽을 옮기지 않는다)
    assert got["right"]["path"] == f"/issues/{plain}/talk"
    assert {k: got["right"]["mark"][k] for k in ("iid", "key", "list")} == {"iid": str(plain), "key": row, "list": "/issues"}
    assert got["rightPanel"] == {"path": "/issues", "inPanel": True, "mark": None}
    # 대화 면 — 글 칸 안 ←·→·t 는 글 몫이다(쪽을 안 옮기고 POST 도 없다)
    assert got["typing"] == {"path": f"/issues/{plain}/talk", "at": "TEXTAREA", "value": ["쓰던 t글", 4], "posts": 0}   # ←← → 로 글자 사이를 옮긴 자리에 t
    # Esc — 흐름 상자로, 쓰던 글은 그대로. 흐름 상자는 이름과 옅은 테를 단다
    assert got["esc"] == {"at": "sc-body", "value": "쓰던 t글", "name": ["-1", "대화 흐름"], "ring": "solid"}
    s0, s1, where = got["pgdn"]
    assert s1 > s0 and where == "sc-body"
    # 층이 먼저 — 메뉴가 열린 동안 t 는 아무 일 없고, Esc 는 메뉴만 닫는다. 다음 Esc 가 흐름으로
    assert got["layerT"] == 0
    assert got["layered"]["menu"] is True and got["layered"]["at"] != "sc-body" and got["layered"]["second"] == "sc-body"
    # t — 대화 면: ⋮ 「이슈 고정」과 같은 길과 알림 줄
    assert got["pinTalk"]["posts"] == [[f"/issues/{plain}/talk/pin", {"token": "tok", "on": "1"}]]
    assert got["pinTalk"]["note"].startswith("push_pin고정했다")
    # ← — 바로 들어온 면은 목록을 열고 그 이슈 행에 포커스(화면 안)
    assert got["back"] == {"path": "/issues", "at": row, "seen": True}
    # ← — 목록에서 들어온 면은 뒤로 가기(기록이 늘지 않는다)로 그 행에 돌아온다
    assert got["backHist"]["nav"] == "back_forward" and got["backHist"]["after"] == got["backHist"]["len"]
    assert got["backHist"]["at"] == row
    # 데스크톱 앱 창 — 앞으로 나온 목록 칸이 대화 칸 ← 가 적은 행으로 돌아간다(칸 표시 `wdslot` 은 떼고 견준다). 제출 자리·다른 목록 자리는 안 쓴다
    assert got["paneSubmit"] == ["BODY", True] and got["paneOther"] == ["BODY", True]
    assert got["paneBack"] == [row, False] and got["paneErrs"] == []
    # 알림 판 안 — ← 와 Esc 가 판을 닫는다(Esc 한 번, 목록을 판 안에 싣지 않는다)
    for k in ("ArrowLeft", "Escape"):
        assert got["over"][k] == {"ok": True, "inner": "?chrome=0", "open": 0, "path": "/issues", "errs": []}, (k, got["over"][k])
    # ⋮ 「이슈 고정」 줄의 글쇠 — 단축키를 켰을 때만
    assert ids and "<kbd>t</kbd></button>" in json.loads((tmp / "p.json").read_text())["talk"]


def test_talk_menu_pin_draws_t_only_with_hotkeys(monkeypatch):
    """⋮ 「이슈 고정」(이슈 #20252 판 4) — 「화면 보내기」 p 처럼 단축키를 켰을 때만 `<kbd>t</kbd>` 를 그린다(폰은 CSS 가 감춘다)."""
    import ui
    facts = {"pinned": False, "rounds": 1, "coord": False, "pm": "", "pe": "", "dm": "", "de": "", "rc": ""}
    on = talkview._menu_html(7, None, token="t", facts=facts)
    pin = on[on.index('data-act="pin"'):].split("</button>", 1)[0]
    assert pin.endswith("<kbd>t</kbd>")
    monkeypatch.setattr(ui, "hotkeys_on", lambda: False)
    off = talkview._menu_html(7, None, token="t", facts=facts)
    assert "<kbd>t</kbd>" not in off
    assert "#sessionchat.talk>.tk-menu kbd{display:none}" in ui.TALK_CSS
