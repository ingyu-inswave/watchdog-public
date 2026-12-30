"""화면 보내기의 입구(이슈 #20110 작업 4) — 머리 단추 하나, 빠른 액션 한 칸, `p`, 대화 면의 ＋ 서랍 칸과 ⋮ 줄. 화면 마킹은 그 창에서 고르고
있던 능력(한 번에 켜고 끄는 `m`, 담기, 세션에 보내기)은 그대로다.

브라우저 장면은 `test_screensend_js` 의 틀(진짜 셸 쪽, 진짜 찍기, 흉내 낸 답)로 돈다. 찍는 순간의 화면은 `wdBake` 를 감싸 적는다(`__at`)."""
import re

import pytest

import hotkeys
import keytable
import talkdrawer
import talkview
import tracker
import ui
from test_decpanel_js import needs_browser
from test_screensend_js import run_scene, write_payload

_SEND = re.compile(r'<button type="button" class="topsend tipdown"[^>]*>.*?</button>', re.S)
_MARK = re.compile(r'<button type="button" class="topmark tipdown"[^>]*>.*?</button>', re.S)


# ── 서버가 그리는 것 ─────────────────────────────────────────────────────────

@pytest.fixture
def keys_off():
    ui.set_hotkeys(hotkeys.factory(), False)
    yield
    ui.set_hotkeys(hotkeys.factory(), True)


def test_head_has_one_visible_button_and_hidden_mark_toggle(monkeypatch):
    monkeypatch.setattr(ui, "_page_token", lambda: "tok-1")
    html = ui.page("t", "<p>b</p>")
    (send,), (mark,) = _SEND.findall(html), _MARK.findall(html)
    assert ' data-ss-open' in send and ' aria-label="화면 보내기"' in send and ui.icon("screenshot_monitor") in send
    assert 'title="화면 보내기"' in send and 'data-tip="화면 보내기"' in send and "(p)" not in send and "aria-pressed" not in send   # 한 이름 — 글쇠 p 는 키 표가 싣는다(#20278 판단 29)
    # 화면 마킹 토글은 감춘 채 남는다 — mark.js 가 이것으로 서고 keys.js·screensend.js 가 토큰을 여기서 읽는다
    head = mark[:mark.index(">")]
    assert " hidden" in head and ' data-token="tok-1"' in head and ' aria-label="화면 마킹"' in head and ' aria-pressed="false"' in head
    assert html.index(mark) < html.index(send) < html.index('class="topsearch')
    assert ".topmark[hidden]{display:none}" in ui.CSS


def test_tooltip_has_no_keys_when_hotkeys_are_off(keys_off):
    html = ui.page("t", "<p>b</p>")
    assert 'title="화면 보내기"' in _SEND.search(html).group(0)
    assert "<kbd>p</kbd>" not in html


def test_panel_page_keeps_the_old_mark_button():
    html = ui.page("t", "<p>b</p>", chrome=False)
    mark = _MARK.search(html).group(0)
    assert " hidden" not in mark[:mark.index(">")] and "(m)" in mark
    assert "topsend" not in html and "data-ss-open" not in html


def test_dial_order():
    html = ui.page("t", "<p>b</p>")
    dial = re.search(r'<div class="fabacts">(.*?)<label class="fabmain"', html, re.S).group(1)
    order = re.findall(r'새 이슈|인박스에 던지기|화면 보내기|class="fabsep"|맨위로', dial)
    assert order == ["새 이슈", "인박스에 던지기", "화면 보내기", 'class="fabsep"', "맨위로"]
    b = re.search(r'<button type="button" class="fabact" data-ss-open="\.topsend">.*?</button>', dial, re.S).group(0)
    assert ui.icon("screenshot_monitor") in b and "<kbd>p</kbd>" in b


def test_key_table_lists_p_where_the_button_is():
    (r,) = [r for r in keytable.ROWS if r.keys == ("p",) and not r.by]   # 성능 탭 그래프 줄(#20163)·Git 작업대 Push(#20292)는 화면 줄(`by`)이라 따로
    assert (r.grp, r.d, r.when) == ("어디서나", "화면 보내기", ".topsend:not([data-nokey])")
    acts = {a[0]: a[1] for a in keytable.ACTS}
    assert acts[".topmark:not([data-nokey])"] == acts["body:not(:has(.topmark[data-nokey])) .topsend[aria-pressed]"] == "m" and acts[".topsend:not([aria-pressed]):not([data-nokey])"] == "p"


def test_float_window_has_no_screen_send():
    """리포트·문서 창 — 마킹 단추와 `m` 은 그대로이고 화면 보내기는 없다(대응표)."""
    html = ui.mark_float()
    assert 'class="topmark markfloat"' in html and 'data-mkey="m"' in html
    button = html[html.index("<button"):html.index("</button>")]
    assert " hidden" not in button and "data-ss-open" not in html[:html.index("<script")] and ui.SCREENSEND_JS not in html


def test_talk_surface_entries_and_saved_drawer_order():
    assert talkdrawer.TILES[-6:] == ("screen", "when", "ask", "to", "voice", "vtalk")            # 끝은 음성 대화(#20349), 그 앞이 음성 메시지(#20347), 그 앞이 「다른 대화로」(#20705)·「여기서 묻기」(#20628)·「보내는 때」·화면 보내기
    assert talkdrawer.order(["last", "pic"], talkdrawer.TILES)[-6:] == ["screen", "when", "ask", "to", "voice", "vtalk"]  # 차례를 저장해 둔 사람에게도 끝에 보인다
    h = talkview._drawer_html(7, None, "", saved=["last"], mine=1)
    tiles = re.findall(r' data-d="([a-z]+)"', h)
    assert tiles[-5:] == ["screen", "when", "ask", "to", "edit"]
    assert f'data-d="screen" data-ss-open=".tk-plus">{ui.icon("screenshot_monitor")}<span>화면 보내기</span>' in h
    facts = {"pinned": False, "coord": False, "pm": "", "pe": "", "dm": "", "de": "", "rounds": 2}
    m = talkview._menu_html(7, None, token="t", facts=facts)
    names = re.findall(r'<span class="l">([^<]+)</span>', m)
    assert names[-3:] == ["보기 설정", "화면 보내기", "세션 끄기"]


def test_talk_window_without_chrome_has_no_dead_entries():
    """새 창(`chrome=0`)에는 창을 여는 스크립트가 없다 — 누르면 아무 일도 없는 칸을 세우지 않는다. 기본 차례(`data-dflt`)는 그대로라
    저장해 둔 자리는 남는다."""
    facts = {"pinned": False, "coord": False, "pm": "", "pe": "", "dm": "", "de": "", "rounds": 1}
    ui.set_chrome(False)
    try:
        h = talkview._drawer_html(7, None, "", saved=["screen", "pic"], mine=1) + talkview._menu_html(7, None, token="t", facts=facts)
    finally:
        ui.set_chrome(True)
    assert "data-ss-open" not in h and 'data-d="screen"' not in h and "화면 보내기" not in h
    # 「음성 대화」(#20349)만은 받아쓰기를 못 하는 곳의 기본 차례에 없다 — 저장해 둔 자리(`data-order`)는 그대로다
    assert 'data-dflt="' + ",".join(k for k in talkdrawer.TILES if k != "vtalk") + '"' in h


# ── 브라우저 — 이슈 목록 ─────────────────────────────────────────────────────

_WRAP = r"""
/* 찍는 순간의 화면을 적는다 — 빠른 액션·서랍·⋮·마킹 띠가 닫혀 있나, 머리 단추가 무슨 꼴인가 */
const spy = (page) => page.evaluate(() => { const o = wdBake; window.__at = []; window.wdBake = function () { const q = (s) => document.querySelector(s), off = (s) => !q(s) || q(s).hidden;
  __at.push({ fab: !!(q('#fabtog') || {}).checked, drawer: !off('.tk-drawer'), menu: !off('.tk-menu'), bar: !!q('.markbar'), ic: q('.topsend .msr').textContent }); return o.apply(this, arguments); }; });
const shots = (page) => page.evaluate(() => __at.length);
const face = (page) => page.evaluate(() => { const t = document.querySelector('.topsend');
    return [t.querySelector('.msr').textContent, t.getAttribute('aria-pressed'), t.title, t.getAttribute('aria-label'), document.documentElement.classList.contains('marking')]; });
const key = (page, init, sel) => page.evaluate(([i, s]) => { const e = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...i });
    (s ? document.querySelector(s) : document.body).dispatchEvent(e); return e.defaultPrevented; }, [init, sel || '']);
async function start(opt) { const x = await fresh(opt || {}); await x.page.waitForFunction(() => window.wdScreenSend); await spy(x.page); return x; }
"""

_LIST_SCENES = _WRAP + r"""
S.pkey = async () => {
  const x = await start(), { page } = x, r = {};
  await page.focus('#in1'); await page.keyboard.press('p'); await page.focus('#ta1'); await page.keyboard.press('p');
  r.typed = await page.evaluate(() => [document.querySelector('#in1').value, document.querySelector('#ta1').value]);
  await page.evaluate(() => document.activeElement.blur());
  r.composing = [await key(page, { key: 'p', code: 'KeyP', isComposing: true }), await key(page, { key: 'ㅔ', code: 'KeyP', isComposing: true }, '#ta1')];
  r.held = await key(page, { key: 'p', code: 'KeyP', repeat: true });
  r.mod = [await key(page, { key: 'p', code: 'KeyP', ctrlKey: true }), await key(page, { key: 'p', code: 'KeyP', metaKey: true }), await key(page, { key: 'p', code: 'KeyP', altKey: true })];
  await sleep(300); r.none = [await shots(page), await page.evaluate(() => wdScreenSend.isOpen())];
  await page.keyboard.press('p'); await page.keyboard.press('p'); await x.ready(); r.once = await shots(page);
  /* 입구가 없는 화면은 키를 먹지 않는다 */
  await page.keyboard.press('Escape'); await page.evaluate(() => document.querySelector('.topsend').remove()); r.pass = await key(page, { key: 'p', code: 'KeyP' });
  return { ...r, x };
};
/* 맨 위 층(`showModal`)이 떠 있으면 창이 그 밑에 깔린다 — 알림 판·예약 창·도움말뿐 아니라 그림 덮개·띄우기 창·받는 세션 시트에서도 */
S.modal = async () => {
  const x = await start(), { page } = x, r = {}; await page.keyboard.press('?'); await page.waitForSelector('dialog.keyhelp[open]');
    await page.evaluate(() => document.activeElement.blur()); r.help = await key(page, { key: 'p', code: 'KeyP' }); await page.keyboard.press('Escape');
  for (const c of ['nover', 'rsv', 'other']) { await page.evaluate((n) => { const d = document.createElement('dialog'); d.className = n;
    d.innerHTML = '<button>x</button>'; document.body.append(d); d.showModal(); window.__d = d; }, c);
    r[c] = await key(page, { key: 'p', code: 'KeyP' }, 'dialog.' + c + ' button'); await page.keyboard.press('p'); await page.evaluate(() => { __d.close(); __d.remove(); }); }
  await sleep(300); r.none = [await shots(page), await page.evaluate(() => wdScreenSend.isOpen())]; await page.keyboard.press('p'); await x.ready(); r.after = await shots(page); return { ...r, x };
};
/* 검색 창은 `<dialog>` 가 아닌 층이다 — 초점이 본문으로 빠져도 그 밑에 창을 열지 않는다. 창과 그 시트(검색 화면에서도 선다) 둘 다 */
S.sw = async () => {
  const x = await start(), { page } = x, r = {}, st = () => page.evaluate(() => [__at.length, wdScreenSend.isOpen()]); await page.keyboard.press('/');
    await page.waitForFunction(() => window._sw && _sw.isOpen());
  await page.evaluate(() => document.activeElement.blur()); r.win = [await key(page, { key: 'p', code: 'KeyP' }), await key(page, { key: 'ㅔ', code: 'KeyP' })]; await sleep(300); r.none = await st();
  await page.evaluate(() => _sw.close()); await page.evaluate(() => { document.getElementById('sw-sheet').classList.add('open'); });
    r.sheet = await key(page, { key: 'p', code: 'KeyP' }); await sleep(300); r.none2 = await st();
  await page.evaluate(() => { document.getElementById('sw-sheet').classList.remove('open'); document.activeElement.blur(); }); await page.keyboard.press('p');
    await x.ready(); r.after = await st(); return { ...r, x };
};
/* 찍는 동안의 m — 켜지면 창이 열릴 때 적던 메모가 사라진다. 창을 닫은 채 보내는 동안의 m 은 된다 */
S.shotmark = async () => {
  const x = await start(), { page, s } = x, r = {}; await page.evaluate(() => { const o = wdBake; window.wdBake = () => o().then((v) => new Promise((k) => setTimeout(() => k(v), 700))); });
  await page.keyboard.press('p'); await page.keyboard.press('m'); r.key = await page.evaluate(() => wdMark.on());
    await page.evaluate(() => document.querySelector('.topmark').click()); r.act = await page.evaluate(() => wdMark.on());
  await x.ready(); r.open = await page.evaluate(() => [wdMark.on(), !!document.querySelector('.markbar')]);
  let go; s.gate = new Promise((k) => { go = k; }); await x.type('보내는 중'); await x.hit(x.main); await page.keyboard.press('Escape');
    await page.evaluate(() => document.activeElement.blur()); await page.keyboard.press('m'); r.sending = await page.evaluate(() => [wdScreenSend.busy(), wdMark.on()]);
  await page.click('#list .row >> nth=2'); await page.fill('.markbox textarea', '적던 메모'); go(); await x.toast(); r.memo = await page.inputValue('.markbox textarea'); return { ...r, x };
};
S.hangul = async () => { const x = await start(), { page } = x; const took = await key(page, { key: 'ㅔ', code: 'KeyP' }); await x.ready(); return { took, n: await shots(page), x }; };
S.mkey = async () => {
  const x = await start(), { page } = x, r = [await face(page)];
  await page.keyboard.press('m'); r.push(await face(page)); await page.keyboard.press('m'); r.push(await face(page));
  await key(page, { key: 'ㅡ', code: 'KeyM' }); r.push(await face(page)); await page.keyboard.press('Escape'); r.push(await face(page));
  return { r, shown: await page.isVisible('.topmark'), n: await shots(page), x };
};
for (const phone of [false, true]) S['modes' + (phone ? '390' : '')] = async () => {
  const x = await start({ phone }), { page } = x, r = {};
  /* 폰 머리에는 화면 보내기가 없다(시안 결정 45) — 떠 있는 메뉴 「어디서나」의 칸으로 연다 */
  if (phone) { await x.hit('.fabmain'); await sleep(250); await x.hit('.fabact[data-ss-open]'); } else await x.hit('.topsend');
  await x.ready(); await x.type('쓰던 글'); await x.hit('.ss [data-a=mark]');
  r.mark = [await page.evaluate(() => wdScreenSend.isOpen()), await face(page)]; r.bar = await page.$$eval('.markbar button', (l) => l.map((b) => b.textContent));
  r.box = await page.evaluate(() => { const b = document.querySelector('.markbar').getBoundingClientRect();
    return [b.left >= 0, b.right <= innerWidth, [...document.querySelectorAll('.markbar button')].every((e) => e.getBoundingClientRect().right <= b.right), document.documentElement.scrollWidth <= innerWidth]; });
  await page.waitForFunction(() => document.querySelector('.ss').hidden); await x.hit('.markbar [data-ss-open]'); await x.ready();
  const t = await x.st(); r.back = [t.text, t.pic, await face(page), await page.locator('.markbar').count()]; r.at = await page.evaluate(() => __at); return { ...r, x };
};
S.headoff = async () => {
  const x = await start(), { page } = x, r = {}; await page.keyboard.press('m'); await x.hit('.topsend'); r.off = await face(page); await sleep(200);
    r.n = [await shots(page), await page.evaluate(() => wdScreenSend.isOpen())];
  await x.hit('.topsend'); await x.ready(); r.again = await shots(page); return { ...r, x };
};
S.memo = async () => {
  const x = await start(), { page } = x, r = {}, memo = () => page.inputValue('.markbox textarea'), seen = () => page.evaluate(() => [!!document.querySelector('.markbox:not(.mkaway)'), !!document.querySelector('.markchip')]);
  await page.keyboard.press('m'); r.before = await page.isDisabled('.markbar [data-ss-open]');
  await page.click('#list .row >> nth=2'); r.open = [await page.locator('.markbar').count(), await page.evaluate(() => wdMark.on()), await seen()]; await page.fill('.markbox textarea', '적던 메모');
  await page.evaluate(() => document.activeElement.blur()); r.took = await key(page, { key: 'p', code: 'KeyP' }); await x.ready();
  r.kept = [await memo(), await shots(page), await seen()];
  await page.keyboard.press('Escape'); await page.click('.markchip .mkc-open'); r.again = [await memo(), await seen()];
  await page.click('.markbox >> text=버리기'); await page.evaluate(() => document.activeElement.blur()); await page.keyboard.press('p'); await x.ready();
    r.p = await page.evaluate(() => [__at.length, wdMark.on(), !!document.querySelector('.markbox')]); return { ...r, x };
};
S.saves = async () => {
  const x = await start(), { page, s } = x; s.answer.mark = [J({ ok: true, group: 5, n: 1 }), J({ ok: true, note: '세션에 보냈다' })];
  await page.keyboard.press('m'); await page.click('#list .row >> nth=2'); await page.fill('.markbox textarea', '여기 좁다'); await page.keyboard.press('Control+Enter');
    await page.waitForSelector('.markpill');
  const on = await page.evaluate(() => wdMark.on()), pill = await page.textContent('.markpill');
  await page.keyboard.press('m'); await page.click('#inpanel'); await page.fill('.markbox textarea', '패널이 좁다'); await page.click('.markbox >> text=#7 세션에 보내기');
    await page.waitForFunction(() => /보냈다/.test((document.querySelector('.markhint') || {}).textContent || ''));
  return { on, pill, posts: s.posts.map((p) => [p.path, p.f.token, JSON.parse(p.f.payload)]), nav: s.navs.length, x };
};
S.where = async () => {
  const x = await start(), { page } = x, w = () => page.evaluate(() => [wdMark.where(), wdMark.live()]), r = [await w()];
  await page.evaluate(() => { document.querySelector('.tk-go').dataset.live = '0'; }); r.push(await w());
  await page.evaluate(() => { document.querySelector('[data-pane=detail]').hidden = true; }); r.push(await w()); return { r, x };
};
for (const phone of [false, true]) S['dial' + (phone ? '390' : '')] = async () => {
  const x = await start({ phone }), { page } = x; await x.hit('.fabmain'); await page.waitForTimeout(250); const kbd = await page.isVisible('.fabact[data-ss-open] kbd');
    await x.hit('.fabact[data-ss-open]'); await x.ready();
  return { at: await page.evaluate(() => __at), kbd, open: await page.evaluate(() => document.querySelector('#fabtog').checked), x };
};
/* 폰 — 머리 단추가 감춰져 있으니 찍는 동안 도는 표시는 보이는 여는 단추(＋ `.fabmain`)에 서고, 닫은 뒤 초점도 그 단추의 토글로 간다(시안 결정 58).
   떠 있는 메뉴의 칸과 마킹 띠의 「화면 보내기」 둘 다. 머리 단추는 제 아이콘 그대로다 */
S.phonespin = async () => {
  const x = await start({ phone: true }), { page } = x, r = {};
  await page.evaluate(() => { const o = wdBake; window.wdBake = () => o().then((v) => new Promise((k) => setTimeout(() => k(v), 500))); });
  const peek = () => page.evaluate(() => { const m = document.querySelector('label.fabmain'), t = document.querySelector('.topsend');
    return [m.querySelector('.msr').textContent, m.getAttribute('aria-busy'), m.getClientRects().length > 0, t.querySelector('.msr').textContent, t.hasAttribute('aria-busy'), t.getClientRects().length]; });
  r.head = await page.evaluate(() => [...document.querySelectorAll('.top .topsend, .top .topsearch, .top .topmark')].map((e) => e.getClientRects().length));
  await x.hit('.fabmain'); await sleep(250); await x.hit('.fabact[data-ss-open]'); await sleep(100); r.dial = await peek();
  await x.ready(); r.after = await peek(); await x.hit('.ss [data-a=close]'); await sleep(400);
    r.focus = await page.evaluate(() => [document.activeElement.id, document.activeElement.getClientRects().length > 0]);
  await page.keyboard.press('m'); await x.hit('.markbar [data-ss-open]'); await sleep(100); r.band = await peek(); await x.ready(); r.band2 = await peek();
  await x.hit('.ss [data-a=close]'); await sleep(400); r.focus2 = await page.evaluate(() => document.activeElement.id);
  return { ...r, x };
};
/* 데스크톱은 지금 그대로 — 머리 단추가 돌고 초점도 그리로 돌아간다 */
S.deskspin = async () => {
  const x = await start(), { page } = x, r = {};
  await page.evaluate(() => { const o = wdBake; window.wdBake = () => o().then((v) => new Promise((k) => setTimeout(() => k(v), 500))); });
  await x.hit('.fabmain'); await sleep(250); await x.hit('.fabact[data-ss-open]'); await sleep(100);
    r.dial = await page.evaluate(() => [document.querySelector('.topsend .msr').textContent, document.querySelector('label.fabmain').hasAttribute('aria-busy')]);
  await x.ready(); await x.hit('.ss [data-a=close]'); await sleep(400); r.focus = await page.evaluate(() => document.activeElement.className);
  return { ...r, x };
};
/* 찍는 동안 m 을 쳐도 창과 마킹이 겹쳐 서지 않고, 머리 단추는 제 아이콘으로 돌아온다 */
S.race = async () => {
  const x = await start(), { page } = x; await page.evaluate(() => { const o = wdBake; window.wdBake = () => o().then((v) => new Promise((k) => setTimeout(() => k(v), 400))); });
  await page.keyboard.press('p'); await page.keyboard.press('m'); await x.ready(); return { f: await face(page), busy: await page.getAttribute('.topsend', 'aria-busy'), x };
};
S.tips = async () => {
  const x = await start(), { page } = x, r = {};
  const tip = async () => { await page.mouse.move(600, 500); await page.hover('.topsend'); await sleep(80);
    return page.evaluate(() => { const b = document.querySelector('.tipbox'), t = document.querySelector('.topsend'), a = getComputedStyle(t, '::after');
    return [b && !b.hidden ? b.textContent : '', a.display !== 'none' ? a.content : '']; }); };
  r.rest = await tip(); await page.keyboard.press('m'); r.on = await tip(); await page.keyboard.press('m'); r.back = await tip();
  r.acts = await page.evaluate(() => _palette.collect(null).filter((a) => /^화면 /.test(a.title)).map((a) => [a.title, a.tail]));
  await page.evaluate(() => _palette.run(_palette.collect(null).filter((a) => a.title === '화면 마킹')[0]._act)); r.ran = await page.evaluate(() => wdMark.on()); return { ...r, x };
};
/* 마우스로 누르면 뜨는 익히기 알림은 뜨되 그림에는 안 들어간다 */
S.promo = async () => {
  const x = await start(), { page } = x; await x.hit('.topsend'); await x.ready();
  const seen = await page.textContent('.hkpromo'), box = await page.locator('.hkpromo').boundingBox();
  const px = await page.evaluate(async (b) => { const i = document.querySelector('.ss-shot img'); await i.decode(); const c = document.createElement('canvas');
    c.width = i.naturalWidth; c.height = i.naturalHeight; const g = c.getContext('2d'); g.drawImage(i, 0, 0);
    const d = g.getImageData(b.x, b.y, b.width, b.height).data, s = new Set(); for (let k = 0; k < d.length;
      k += 4) s.add((d[k] >> 4) + ',' + (d[k + 1] >> 4) + ',' + (d[k + 2] >> 4)); return s.size; }, box);
  return { seen, px, x };
};
"""

_LIST = ("""<div class="card"><input id="in1" type="text"><textarea id="ta1"></textarea><div class="rows" id="list" data-pane="list">""" + "".join(
    f'<a class="row" href="/issues/{n}"><span class="row-name">#{n} 화면을 고치는 일</span></a>' for n in range(1, 9))
    + """</div><aside data-pane="detail"><div data-panel="7"><p id="inpanel">패널 안의 글</p><p class="tk-go" data-iid="7" data-live="1">대화 면에서 보내기</p></div></aside></div>""")


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    d = tmp_path_factory.mktemp("sse")
    with pytest.MonkeyPatch.context() as mp:
        return write_payload(d, mp, lambda: ui.page("이슈", _LIST, active="/issues", chrome=True), _LIST_SCENES), d / "p.json"


@pytest.fixture
def scene(harness):
    return run_scene(harness)


REST = ["screenshot_monitor", None, "화면 보내기", "화면 보내기", False]
ON = ["ads_click", "true", "화면 마킹 끄기", "화면 마킹", True]


@needs_browser
def test_p_opens_once_and_not_while_typing_or_composing(scene):
    r = scene("pkey")
    assert r["typed"] == ["p", "p"]                                   # 글 칸에는 글자가 들어간다
    assert r["composing"] == [False, False] and r["held"] is False and r["mod"] == [False, False, False]
    assert r["none"] == [0, False]
    assert r["once"] == 1 and r["pass"] is False


@needs_browser
def test_p_rests_under_a_modal_dialog(scene):
    r = scene("modal")
    assert (r["help"], r["nover"], r["rsv"], r["other"]) == (False, False, False, False) and r["none"] == [0, False]
    assert r["after"] == 1                                            # 닫으면 다시 된다


@needs_browser
def test_hangul_layout_p_opens(scene):
    r = scene("hangul")
    assert r["took"] is True and r["n"] == 1


@needs_browser
def test_m_still_toggles_marking_in_one_press(scene):
    r = scene("mkey")
    assert r["r"] == [REST, ON, REST, ON, REST]
    assert r["shown"] is False and r["n"] == 0


@needs_browser
@pytest.mark.parametrize("name", ["modes", "modes390"])
def test_mark_mode_from_window_then_back_keeps_draft(scene, name):
    r = scene(name)
    assert r["mark"] == [False, ON] and r["bar"] == ["화면 전체 고르기", "화면 보내기", "끄기"] and r["box"] == [True] * 4
    assert r["back"] == ["쓰던 글", True, REST, 0]
    assert len(r["at"]) == 2 and not r["at"][1]["bar"] and r["at"][1]["ic"] == "screenshot_monitor"         # 마킹을 끄고 새로 찍는다


@needs_browser
def test_head_button_turns_marking_off(scene):
    r = scene("headoff")
    assert r["off"] == REST and r["n"] == [0, False] and r["again"] == 1


@needs_browser
def test_screen_send_folds_the_memo_box_and_keeps_the_memo(scene):
    """메모 칸을 연 채 p — 창이 열리고 칸은 표지로 접힌다. 적던 글은 쓰는 마크에 남아 표지로 다시 연다(이슈 #20568)."""
    r = scene("memo")
    assert r["before"] is False and r["open"] == [0, False, [True, False]]
    assert r["took"] is True and r["kept"] == ["적던 메모", 1, [False, True]]
    assert r["again"] == ["적던 메모", [True, False]] and r["p"] == [2, False, False]


@needs_browser
def test_marking_still_saves_to_inbox_and_session(scene):
    r = scene("saves")
    (p1, t1, m1), (p2, t2, m2) = r["posts"]
    assert (p1, t1, m1["memo"], m1["path"]) == ("/inbox/mark", "tok-1", "여기 좁다", "/issues?view=made") and m1["selector"]
    assert (p2, t2, m2["memo"], m2["path"]) == ("/issues/7/sessionchat/mark", "tok-1", "패널이 좁다", "/issues?view=made#sel=issue-7")
    assert r["on"] is False and r["pill"] == "마킹 1" and r["nav"] == 1


@needs_browser
def test_where_reads_the_open_panel(scene):
    live, dead, shut = scene("where")["r"]
    assert live == [{"path": "/issues?view=made#sel=issue-7", "title": "이슈", "iid": "7"}, "7"]
    assert dead == [{"path": "/issues?view=made#sel=issue-7", "title": "이슈", "iid": ""}, ""]
    assert shut == [{"path": "/issues?view=made", "title": "이슈", "iid": ""}, ""]


@needs_browser
@pytest.mark.parametrize("name,kbd", [("dial", True), ("dial390", False)])
def test_dial_closes_before_the_shot(scene, name, kbd):
    r = scene(name)
    assert len(r["at"]) == 1 and not r["at"][0]["fab"] and r["open"] is False and r["kbd"] is kbd


@needs_browser
def test_phone_spinner_and_focus_go_to_the_visible_opener(scene):
    r = scene("phonespin")
    assert r["head"] == [0, 0, 0]                                         # 폰 머리의 셋은 걷었다
    assert r["dial"] == ["progress_activity", "true", True, "screenshot_monitor", False, 0]
    assert r["after"] == ["add", None, True, "screenshot_monitor", False, 0]
    assert r["focus"] == ["fabtog", True]
    assert r["band"][:3] == ["progress_activity", "true", True] and r["band2"][:2] == ["add", None]
    assert r["focus2"] == "fabtog"


@needs_browser
def test_desktop_spinner_stays_on_the_head_button(scene):
    r = scene("deskspin")
    assert r["dial"] == ["progress_activity", False]
    assert "topsend" in r["focus"]


@needs_browser
def test_p_stays_out_of_the_search_window(scene):
    r = scene("sw")
    assert r["win"] == [False, False] and r["none"] == r["none2"] == [0, False] and r["sheet"] is False
    assert r["after"] == [1, True]


def test_layers_above_the_window_are_known():
    """창(78)보다 높은 층을 새로 세우면 `p` 가 그 밑에 창을 여는지 본다(`keys.js` `sendScreen`). 검색 창과 그 시트는 막았고,
    마킹의 층(가리킴·끄는 넓이·자리 틀 `.mklayer`·띠·메모 칸·자리 크게 보기 `.mkview`, 이슈 #20485 2-1)은 마킹 중이라 띠의 단추가 맡고,
    툴팁은 눌리지 않는 글이며, 크게 보기와 알림은 이 창의 것이다. 보는 저장소 고르개 겹판(`.scp-pop`)은 열린 동안
    글자 키를 캡처로 먹어 `p` 가 닿지 않고(`scope.js`), 고르개의 받는 중·실패 한 줄(`.scp-line`)은 어느 층 위에서도 보여야 하는 알림이라
    창 위에 남는 것이 뜻이다(이슈 #20179 판 4 작업 7, 판단 35). 보기 설정 겹판(`.vpop`, 이슈 #20317 작업 4)은 열면 판 안에 포커스를 두고
    판 안 글자 키를 캡처로 먹으며(`view.js` `onKey`) 판 밖 누름은 판을 닫아 `p` 가 그 밑에 창을 열 수 없다. 하단 줄 고르개와 그 막(`.navpick`·`.npveil`,
    이슈 #20564)은 선 동안 `navpick.js` 가 창 캡처에서 글자 키를 먹어 `p` 가 닿지 않는다."""
    over = {re.split(r"[:{]", m.group(1).strip())[0] for m in re.finditer(r"([^{}/]+)\{[^{}]*z-index:(\d+)", ui.CSS) if int(m.group(2)) > 78}
    assert over == {".sw-layer", ".sw-sheet-scrim", ".sw-sheet", ".markhl", ".markbar", ".markbox", ".mkdraw", ".mklayer", ".mkview", ".tipbox", ".ss-view", ".ss-toast",
                    ".scp-pop", ".scp-line", ".vpop", ".navpick", ".npveil"}


@needs_browser
def test_marking_does_not_start_during_the_shot(scene):
    r = scene("shotmark")
    assert r["key"] is False and r["act"] is False and r["open"] == [False, False]
    assert r["sending"] == [True, True] and r["memo"] == "적던 메모"


@needs_browser
def test_marking_key_during_the_shot_does_not_stack(scene):
    r = scene("race")
    assert r["f"] == REST and r["busy"] is None


@needs_browser
def test_tooltip_and_action_search_know_both(scene):
    """툴팁은 한 이름 「화면 보내기」에 키 표의 글쇠 p 한 상자, 마킹 중에는 「화면 마킹 끄기」에 m(이슈 #20278 판단 29). 「동작」 찾기에는 감춘 화면 마킹도 남는다."""
    r = scene("tips")
    assert r["rest"] == r["back"] == ["화면 보내기p", ""]
    assert r["on"] == ["화면 마킹 끄기m", ""]
    assert r["acts"] == [["화면 마킹", "단축키 m"], ["화면 보내기", "단축키 p"]] and r["ran"] is True


@needs_browser
def test_learning_hint_is_not_in_the_picture(scene):
    r = scene("promo")
    assert "다음엔 키로 p 화면 보내기" in r["seen"] and r["px"] <= 4      # 알림 글과 테두리가 들었으면 색이 여럿이다


# ── 브라우저 — 대화 면 ───────────────────────────────────────────────────────

_TALK_SCENES = _WRAP + r"""
S.talk390 = async () => {
  const x = await start({ phone: true, url: '/issues/1/talk' }), { page } = x, r = {}; await x.hit('.tk-plus');
  r.tiles = await page.$$eval('.tk-drawer .tk-dt', (l) => l.filter((e) => e.getClientRects().length).map((e) => e.dataset.d));
  /* 순서 바꾸기 동안은 고르기일 뿐이다 */
  await x.hit('[data-d=edit]'); await x.hit('[data-d=screen]'); await sleep(200); r.edit = await shots(page); await x.hit('[data-e=done]');
  await x.hit('[data-d=screen]'); await x.ready(); r.at = await page.evaluate(() => __at); r.plus = await page.textContent('.tk-plus .msr');
  await x.hit('.ss [data-a=close]'); await x.hit('.tk-plus'); await x.hit('[data-d=menu]'); r.menu = await page.isVisible('.tk-menu [data-ss-open]');
    r.info = await page.isVisible('.tk-menu [data-act=viewset]'); return { ...r, x };
};
S.talk = async () => {
  const x = await start({ url: '/issues/1/talk' }), { page } = x, r = {}; await x.hit('.tk-dmore');
  r.rows = await page.$$eval('.tk-menu .tk-mi', (l) => l.filter((e) => e.getClientRects().length).map((e) => (e.querySelector('.l') || e).textContent));
  await page.keyboard.press('ArrowUp'); r.last = await page.evaluate(() => document.activeElement.hasAttribute('data-ss-open'));
  await page.keyboard.press('Enter'); await x.ready(); r.at = await page.evaluate(() => __at); r.more = await page.textContent('.tk-dmore .msr');
  await page.keyboard.press('Escape'); r.focus = await page.evaluate(() => document.activeElement.className); await page.evaluate(() => document.activeElement.blur());
  await page.keyboard.press('p'); await x.ready(); r.p = await shots(page); r.post = (await x.type('대화 면 이야기'), await x.hit(x.main), await x.toast(), x.s.posts[0].f.token); return { ...r, x };
};
"""


@needs_browser
def test_talk_drawer_and_menu_entries(tmp_path, monkeypatch):
    import commits
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    conn = tracker.connect()
    iid = tracker.create(conn, "대화 면 입구", size="S")
    conn.commit()
    conn.close()
    js = write_payload(tmp_path, monkeypatch, lambda: talkview.render_page("tok-1", iid, agents={}, registry=None)[1], _TALK_SCENES)
    get = run_scene((js, tmp_path / "p.json"))
    r = get("talk390")
    assert r["tiles"][-5:] == ["screen", "when", "ask", "to", "edit"] and r["edit"] == 0
    assert len(r["at"]) == 1 and not r["at"][0]["drawer"] and r["plus"] == "add"
    assert r["menu"] is False and r["info"] is True                   # 폰은 서랍 칸이 입구다 — ⋮ 에 또 세우지 않는다
    r = get("talk")
    assert r["rows"][-1] == "화면 보내기" and "보기 설정" not in r["rows"] and r["last"] is True
    assert len(r["at"]) == 1 and not r["at"][0]["menu"] and r["more"] == "more_horiz" and "tk-dmore" in r["focus"]
    assert r["p"] == 2 and r["post"] == "tok-1"
