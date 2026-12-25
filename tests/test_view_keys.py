"""전역 글자 크기 키와 크기 알약(이슈 #20317 판 2 작업 5, 시안 판단 15·16·28·37).

글 칸 밖에서 `-` 작게, `=`·`+` 크게. 키 층(`web/keys.js`)이 받으니 단축키를 켰을 때만 먹는다(끄면 키 층을 안 싣는다 — `ui.page`).
바꾸면 알약 「글자 nn% · 모든 화면」(`role=status`)이 1초 뜬다 — 본문 칸 가로 가운데, 위 80px(폰 머리 꼴이면 64px). 판 안 단추로
바꿀 때는 띄우지 않는다. 보기 설정 판 바닥 키 줄은 단축키를 켰을 때 데스크톱 겹판에만 선다. 마크업·CSS 는 글자로, 키 동작은 진짜
브라우저로 잰다(Playwright 가 없으면 건너뛴다)."""
import json
import os
import re
import shutil
import subprocess

import pytest

import config
import ui
from helpers import inline_assets

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
needs_browser = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")


def test_layer_takes_the_keys_and_hands_the_talk_face_its_own_handle():
    js = ui.KEYS_JS
    assert "case '-':if(fontKey(-1))e.preventDefault();break;" in js
    assert "case '=':case '+':if(fontKey(1))e.preventDefault();break;" in js
    body = js[js.index("function fontKey(d){"):js.index("function submitForm")]
    # 대화 면이면 그 면 손잡이(읽던 줄을 지키고 그 면 알약), 아니면 보기 값 — 둘 다 없으면 흘린다
    assert body.index("talkZoom") < body.index("wdView") and "tz.step(d,true)" in body and "w.bump(d)" in body
    assert "return false" in body


def test_pill_is_a_frame_and_sits_under_the_head():
    css = ui.CSS
    assert ".tk-lp.tk-lpb,.vzpill," in css and re.search(r"\.tk-lp\.tk-lpb,\.vzpill[^{}]*\{--uz:1\}", css)
    rule = css[css.index(".vzpill{position:fixed"):]
    rule = rule[:rule.index("}")]
    for s in ("top:80px", "transform:translateX(-50%)", "pointer-events:none", "font-size:calc(13px * var(--uz, 1))"):
        assert s in rule, s
    assert ".vzpill:empty{display:none}" in css
    assert "@media (max-width:767px),(max-width:1179px) and (pointer:coarse){.vzpill{top:64px}}" in css
    assert "@media (pointer:coarse){.vkeys{display:none}}" in css


def test_key_line_only_with_the_key_layer():
    """판 바닥 키 줄 — 키 층 표(`window._keyActs`)가 있을 때만, 폰 시트(`ph`)에는 없다."""
    js = ui.VIEW_JS
    assert ("(!ph && window._keyActs ? '<p class=\"vkeys\">글 칸 밖 어디서나 <kbd>-</kbd> 작게 · <kbd>=</kbd> 크게. 대화 화면에서 <kbd>Alt</kbd>+<kbd>-</kbd>, <kbd>Alt</kbd>+<kbd>=</kbd> 는 줄 간격</p>' : '')"
            in js)


def test_hotkeys_off_page_has_no_key_layer(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(ui, "hotkeys_on", lambda: False)
    html = ui.page("인박스", "<p>x</p>", active="/inbox")
    assert ui.KEYS_JS_URL not in html and "fontKey" not in html


_LIVE = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
let saves = [];
const b = await chromium.launch();
async function open(name, opts){
  const ctx = await b.newContext(opts);
  await ctx.route('**/*', (route) => { const u = new URL(route.request().url()), r = route.request();
    if (u.pathname === '/settings/save') { saves.push(r.postData()); return route.fulfill({ status: 204, body: '' }); }
    if (u.pathname === '/inbox') return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P[name] });
    return route.fulfill({ status: 404, body: '' }); });
  const page = await ctx.newPage(); await page.goto(ORIGIN + '/inbox');
  await page.evaluate(() => { const d = document.createElement('div'); d.innerHTML = '<input id="q"><textarea id="ta"></textarea>' +
    '<div id="ce" contenteditable="true">x</div><select id="sel"><option>a</option></select>'; document.body.appendChild(d); });
  return { ctx, page };
}
const fz = (page) => page.evaluate(() => document.documentElement.style.getPropertyValue('--fz'));
const pill = (page) => page.evaluate(() => { const p = document.querySelector('.vzpill');
  if (!p) return null; const r = p.getBoundingClientRect(), t = document.querySelector('body > .top').getBoundingClientRect(), s = getComputedStyle(p);
  return { text: p.textContent, role: p.getAttribute('role'), display: s.display, top: Math.round(r.top), mid: Math.round(r.left + r.width / 2),
           head: Math.round(t.left + t.width / 2), fs: s.fontSize }; });
const shown = (page) => page.waitForFunction(() => { const p = document.querySelector('.vzpill'); return p && p.textContent; });
/* 알약 글은 크기보다 한 차례 늦게 들어간다(`setTimeout 0`) — 앞 누름의 글을 읽지 않게 그 글을 기다린다. 안 오면 아래 견주기가 진다 */
const said = (page, pct) => page.waitForFunction((t) => document.querySelector('.vzpill').textContent.includes(t), ' ' + pct + '%', { timeout: 5000 }).catch(() => {});
const blur = (page) => page.evaluate(() => { if (document.activeElement) document.activeElement.blur(); });
try {
  { const { ctx, page } = await open('on', { viewport: { width: 1280, height: 800 } });
    const d = out.desk = {};
    d.fz0 = await fz(page);
    await page.keyboard.press('Equal'); await shown(page);
    d.up = { fz: await fz(page), uz: await page.evaluate(() => document.documentElement.style.getPropertyValue('--uz')), pill: await pill(page) };
    await page.waitForFunction(() => !document.querySelector('.vzpill').textContent, null, { timeout: 3000 });
    d.gone = await pill(page);
    await page.keyboard.press('Minus'); await page.keyboard.press('Minus'); await said(page, 86);
    d.down2 = { fz: await fz(page), pill: (await pill(page)).text };
    await page.keyboard.press('Shift+Equal'); d.plus = await fz(page);
    for (let i = 0; i < 12; i++) await page.keyboard.press('Minus');
    await said(page, 57); d.floor = { fz: await fz(page), pill: (await pill(page)).text };
    for (let i = 0; i < 12; i++) await page.keyboard.press('Equal');
    await said(page, 171); d.ceil = { fz: await fz(page), pill: (await pill(page)).text };
    await page.keyboard.press('Minus'); await page.keyboard.press('Minus'); await page.keyboard.press('Minus');   /* 24 → 18 */
    d.mid = await fz(page);
    /* 글 칸 — 글자로 들어가고 크기는 그대로 */
    d.fields = {};
    for (const id of ['q', 'ta', 'ce']) { await page.focus('#' + id); await page.keyboard.press('Minus'); await page.keyboard.press('Equal');
      d.fields[id] = { fz: await fz(page), text: await page.$eval('#' + id, (e) => e.value !== undefined && e.tagName !== 'DIV' ? e.value : e.textContent) }; }
    await page.focus('#sel'); await page.keyboard.press('Minus'); d.fields.sel = await fz(page);
    await blur(page);
    /* 수정 키 — Ctrl/Cmd/Alt 가 섞이면 브라우저 몫 */
    for (const k of ['Control+Minus', 'Control+Equal', 'Meta+Minus', 'Alt+Minus', 'Alt+Equal']) await page.keyboard.press(k);
    d.mods = await fz(page);
    /* 한글 조합 중(isComposing) — 대조로 조합 아닌 같은 이벤트는 먹는다 */
    d.ime = await page.evaluate(() => { const f = () => document.documentElement.style.getPropertyValue('--fz');
      const ev = (c) => { const e = new KeyboardEvent('keydown', { key: '-', code: 'Minus', bubbles: true, cancelable: true, isComposing: c }); document.body.dispatchEvent(e); return e.defaultPrevented; };
      const a = [ev(true), f()]; a.push(ev(false), f()); return a; });
    /* 판 — 바닥 키 줄, 판 안 단추로 바꾸면 알약이 없다 */
    await page.waitForFunction(() => !document.querySelector('.vzpill').textContent, null, { timeout: 3000 });
    await page.click('.drview');
    d.keys = await page.evaluate(() => { const k = document.querySelector('.vpop .vkeys'); return k && [k.textContent, k.nextElementSibling.className]; });
    await page.click('.vpop [data-vstep="1"]'); await page.waitForTimeout(50);
    d.panelStep = { fz: await fz(page), pill: (await pill(page)).text };
    /* 판에 포커스가 있으면 판이 글자를 먹는다(화면 키로 새지 않는다) */
    await page.focus('.vpop [data-vstep="-1"]'); await page.keyboard.press('Equal'); d.inPanel = await fz(page);
    await page.keyboard.press('Escape');
    d.saves = saves.slice(-1);
    await ctx.close(); }
  { const { ctx, page } = await open('off', { viewport: { width: 1280, height: 800 } });
    const o = out.off = {};
    await page.keyboard.press('Equal'); await page.keyboard.press('Minus'); await page.waitForTimeout(50);
    o.fz = await fz(page); o.pill = await page.$('.vzpill') !== null;
    await page.click('.drview'); o.keys = await page.$('.vpop .vkeys') !== null;
    await ctx.close(); }
  { const { ctx, page } = await open('on', { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
    const ph = out.phone = {};
    await page.keyboard.press('Equal'); await shown(page);
    ph.fz = await fz(page); ph.pill = await pill(page);
    ph.save = saves[saves.length - 1];
    await page.tap('body > nav .nmenu');
    await page.waitForFunction(() => document.querySelector('.sheet.on') && !document.querySelector('.sheet').getAnimations().length);
    await page.tap('.sheet [data-smtab="fn"]');      /* 보기 설정 줄은 「보기·고치기」 탭에 선다(이슈 #20677) */
    await page.tap('.sheet .sview'); await page.waitForSelector('.sheet [data-vpanel]');
    ph.keys = await page.$('.sheet .vkeys') !== null;
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(config, "BASE_PATH", "")
        mp.setattr(ui, "_page_token", lambda: "tok")     # 빈 토큰이면 남기기가 안 나간다 — 이 머신의 진짜 토큰에 기대지 않는다
        for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
            mp.setattr(ui, name, getattr(ui, name))
        ui.set_mine(("/issues", "/decisions", "/docs", "/infra", "/merge"))
        pages = {}
        for name, on in (("on", True), ("off", False)):
            mp.setattr(ui, "hotkeys_on", lambda on=on: on)
            pages[name] = inline_assets(ui.page("인박스", "<p>x</p>", active="/inbox"))
    finally:
        mp.undo()
    d = tmp_path_factory.mktemp("viewkeys")
    (d / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    (d / "run.mjs").write_text(_LIVE.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(d / "run.mjs"), str(d / "pages.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
def test_keys_step_and_pill(live):
    d = live["desk"]
    assert d["fz0"] == "14px"
    assert (d["up"]["fz"], d["up"]["uz"]) == ("16px", "1.142857")
    p = d["up"]["pill"]
    assert (p["text"], p["role"], p["top"], p["fs"]) == ("글자 114% · 모든 화면", "status", 80, "13px")   # 틀 — 114% 에서도 13px
    assert abs(p["mid"] - p["head"]) <= 1                     # 본문 칸(머리 줄) 가로 가운데 — 1280 은 레일 오른쪽 칸
    assert d["gone"]["text"] == "" and d["gone"]["display"] == "none"      # 1초 뒤 숨는다
    assert d["down2"] == {"fz": "12px", "pill": "글자 86% · 모든 화면"}
    assert d["plus"] == "14px"                                # + 는 = 와 같다
    assert d["floor"] == {"fz": "8px", "pill": "글자 57% · 모든 화면"}     # 끝에서 멈춘다 — 알약은 그대로 뜬다
    assert d["ceil"] == {"fz": "24px", "pill": "글자 171% · 모든 화면"}
    assert d["mid"] == "18px"
    assert "view_fz_desk=" in d["saves"][0] and "_live=1" in d["saves"][0]   # 판과 같은 남기기 길(기기 꼴 키)


@needs_browser
def test_keys_skip_fields_modifiers_and_composition(live):
    d = live["desk"]
    assert d["fields"]["q"] == {"fz": "18px", "text": "-="}
    assert d["fields"]["ta"] == {"fz": "18px", "text": "-="}
    assert d["fields"]["ce"]["fz"] == "18px" and "-=" in d["fields"]["ce"]["text"]
    assert d["fields"]["sel"] == "18px"
    assert d["mods"] == "18px"                                # Ctrl/Cmd/Alt+± 는 브라우저 확대 몫(판단 16)
    assert d["ime"] == [False, "18px", True, "16px"]          # 조합 중은 비키고, 같은 이벤트가 조합 밖이면 먹는다


@needs_browser
def test_panel_key_line_and_no_pill_from_panel_buttons(live):
    d = live["desk"]
    assert d["keys"] == ["글 칸 밖 어디서나 - 작게 · = 크게. 대화 화면에서 Alt+-, Alt+= 는 줄 간격", "vgo"]
    assert d["panelStep"] == {"fz": "18px", "pill": ""}       # 판 단추(16 → 18)는 알약 없이
    assert d["inPanel"] == "18px"


@needs_browser
def test_hotkeys_off_ignores_keys_and_hides_the_line(live):
    assert live["off"] == {"fz": "14px", "pill": False, "keys": False}


@needs_browser
def test_phone_pill_and_sheet(live):
    ph = live["phone"]
    assert ph["fz"] == "16px" and ph["pill"]["text"] == "글자 114% · 모든 화면" and ph["pill"]["top"] == 64
    assert abs(ph["pill"]["mid"] - ph["pill"]["head"]) <= 1
    assert "view_fz_phone=16" in ph["save"]                   # 폰은 폰 꼴 키
    assert ph["keys"] is False                                # 폰 시트엔 키 줄이 없다
