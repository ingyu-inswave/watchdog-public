"""web/bake.js — 지금 보이는 화면을 브라우저에서 JPEG 로 굽는다(이슈 #20110 작업 1).

진짜 크로미움에서 실제 셸 CSS 를 실은 시험용 쪽을 열고, 구운 그림의 픽셀을 쪽 안 `canvas` 로 읽어 화면의 좌표와 견준다.
그림이 되기 직전의 SVG 글은 `opt.onsvg` 로 받는다. 장면은 시험이 처음 찾을 때 하나씩 굽고
그 워커가 다시 쓴다(`shots`)."""
import json
import os
import re
import subprocess

import pytest

import ui
from test_decpanel_js import PW, needs_browser

pytestmark = needs_browser

ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
MASK = "••••••"


def _page(body, css=""):
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<style>{ui.CSS}</style><style>{css}</style></head><body>{body}</body></html>")


# 색 띠 — JPEG 를 거쳐도 헷갈리지 않을 원색. `data-band` 가 이름이고 그림에서 그 색이 서는 상자를 잰다.
_BANDS = "".join(f"[data-band={n}]{{height:24px;background:{c}}}" for n, c in (
    ("red", "#f00"), ("lime", "#0f0"), ("blue", "#00f"), ("aqua", "#0ff"), ("pink", "#f0f"), ("gold", "#ff0")))

_BASE = """
<p id="ic"><span class="msr">home</span></p>
<input id="i1" value="비밀-a" data-token="비밀-tok" onclick="비밀()">
<textarea id="i2">비밀-b</textarea>
<div id="i3" contenteditable="true">비밀-c <b>비밀-c2</b></div>
<input id="i4" type="password" value="비밀-d">
<input type="hidden" name="token" value="비밀-hidden">
<input placeholder="찾을 말" id="empty">
<textarea placeholder="적을 글"></textarea>
<details><summary>접힘</summary><input value="비밀-folded"></details>
<input type="submit" value="보내기 단추"><button value="비밀-btn">글 단추</button>
<div style="height:20px;overflow:hidden"><div style="height:60px"></div><input value="비밀-clip"></div>
<div style="position:absolute;top:3000px"><input value="비밀-off"></div>
"""

_NUM = """<input type="number" value="4321"><input type="date" value="2031-02-03"><input type="email" value="비밀@a.b">
<svg width="200" height="40"><foreignObject width="200" height="40"><div xmlns="http://www.w3.org/1999/xhtml"><input value="비밀-svg"></div></foreignObject></svg>"""

_CHOICE = """
<input type="checkbox" id="c1" value="비밀-cv"><input type="checkbox" id="c2" checked>
<input type="radio" name="r" id="r1"><input type="radio" name="r" id="r2" checked>
<select id="s1"><option value="비밀-o1">첫째 보기</option><option value="비밀-o2">둘째 보기</option></select>
<input type="range" id="g1" min="0" max="10" value="1"><input type="color" id="k1" value="#ff0000">
<input type="checkbox" id="tg" hidden><div class="tgd" data-band="lime"></div>
"""

_ODD = """<p id="odd">앞</p><p title="x" @click="a" foo:bar="1" id="names">이름</p><div id="host"></div>"""

# 스크롤한 화면의 어긋남을 만드는 것들 — 위로 지나간 자리마다 하나씩
# (`.vb` 는 보이는 자리다 — 변수를 품은 줄임 속성 뒤에 한 변만 고치면 브라우저가 그 규칙을 빈 값으로 되돌려 준다)
_TALL = """
<div class="card"><h2 style="margin:40px 0">위 여백이 부모 밖으로 새는 제목</h2></div>
<section><h2 style="margin:48px 0 32px">부모 위로 접히는 여백</h2><p style="margin:0 0 56px">아래로 새는 여백</p></section>
<section><div><h3 style="margin:36px 0">두 겹</h3></div></section>
<div style="display:contents"><section><h3 style="margin:44px 0">상자 없는 부모 밑</h3></section></div>
<div style="display:flex;flex-direction:column"><span class="grow1">세로 줄기에서 flex:1 인 제목<br>두 줄</span>
  <div class="gone">비면 숨는 칸</div><div style="height:700px;width:20px;background:#888"></div></div>
<div id="mix" style="line-height:1.4"><span style="display:inline-block;padding:20px 8px">인라인 상자</span> 글 <b>굵은 글</b></div>
<div class="grid2"><div class="side"><div data-band="gold"></div></div>
  <div><table id="tb"><thead><tr><th>머리</th><th>둘째</th></tr></thead><tbody>
  <tr><td><div style="width:180px;height:40px">넓은 칸</div></td><td>a</td></tr>
  <tr><td>b</td><td><div style="width:30px;height:900px"></div></td></tr>
  <tr><td>c</td><td id="cell"><div data-band="lime" style="width:30px"></div></td></tr></tbody></table>
  <p class="vb">선</p><p class="vb">선</p><p style="margin:24px 0">글 한 줄이 여기 있다</p><div data-band="blue" style="width:50%"></div>
  <div style="position:relative;height:120px;overflow:auto;width:60%" id="sc"><div style="height:200px">속</div>
    <div data-band="aqua"></div><div style="height:400px"></div></div>
  </div></div>
<div style="height:2000px"></div>
"""
_TALL_CSS = _BANDS + """
.vb{margin:0;border:2px solid var(--border);border-left-width:6px} .grow1{flex:1} .gone:empty{display:none} .gone{height:36px}
.bar{position:sticky;top:0;z-index:5;margin-bottom:14px}
.grid2{display:grid;grid-template-columns:60px minmax(0,1fr);gap:8px} .side{position:sticky;top:60px;align-self:start}
"""
_TALL = '<div class="bar" data-band="red"></div>' + _TALL

_LAYER = """
<section id="past"><div data-band="lime" style="position:fixed;left:0;bottom:0;width:80px"></div><p>지나간 칸</p></section>
<canvas id="cv" width="60" height="30" style="display:block"></canvas>
<video width="120" height="60" style="display:block"></video>
<iframe id="fr" srcdoc="<p>비밀-frame</p>" width="300" height="120" style="display:block;border:0"></iframe>
<dialog id="dlg" style="border:0;padding:0;width:200px"><div data-band="red"></div></dialog>
<div id="pop" popover style="border:0;padding:0;inset:auto;left:20px;top:300px;margin:0;width:100px"><div data-band="blue"></div></div>
<div style="height:3000px"></div>
"""

# 안쪽 스크롤 — 스크롤 상자 안의 붙박이 머리, 가로로 굴린 칩 줄과 표, 글만 든 상자
_INNER = """
<div id="v" style="height:200px;overflow:auto"><p style="margin:30px 0">앞</p><div style="height:90px"></div>
  <div class="hd" data-band="red"></div><div style="height:140px"></div><div data-band="lime" style="width:40%"></div><div style="height:600px"></div></div>
<div id="h" style="display:flex;gap:10px;overflow:auto;width:400px"><i style="flex:none;width:300px;height:30px"></i>
  <div data-band="blue" style="flex:none;width:50px"></div><i style="flex:none;width:900px"></i></div>
<div id="w" style="overflow:auto;width:400px;height:100px"><div style="width:1500px;height:20px"></div><div style="width:1500px;padding-left:500px">
  <div data-band="aqua" style="width:60px"></div></div><div style="height:500px"></div></div>
<div id="g" style="display:grid;overflow:auto;height:100px;width:300px"><i style="height:150px"></i><div data-band="pink" style="width:70px"></div><i style="height:400px"></i></div>
"""
# 속을 비우거나 값을 지우면 안 걸리는 선택자 — 조상이 속을 보고(:has) 모양을 정하거나, 고른 보기의 값을 보는 규칙
_HAS = """<div style="height:2000px"><p>위</p><div><b class="deep">속</b></div></div>
<div id="a" data-band="lime"></div><label class="lb"><input type="radio" name="q" value="pick" checked>날짜</label><div id="b" data-band="blue"></div>
<select class="s1"><option value="" selected>모두</option><option value="x">하나</option></select><div style="height:3000px"></div>"""
_HAS_CSS = _BANDS + """#a{width:100px;margin-top:80px!important} body:has(.deep) #a{width:300px} #b{display:none} .lb:has(input[value=pick]:checked)+#b{display:block;width:200px}
.s1{display:block;background:#fff;border:0;width:200px;height:40px} .s1:has(option:checked:not([value=""])){background:#f0f}"""

# 주소 해시(`:target`)로 연 것 — 그림에는 주소가 없다. 시트 둘(설정·저장소)과 접이는 실제 CSS 의 클래스를 그대로 쓴다
_SHEET = """<section><p>칩 줄</p><div id="iset"><div data-band="red"></div><input value="비밀-set"><p>설정</p></div></section><div style="height:3000px"></div>"""
_REPO = """<p>칩 줄</p><section id="irepo" class="rk-sheet"><div data-band="red"></div><p>저장소</p></section><a class="rk-scrim" href="#"></a><div style="height:3000px"></div>"""
_FOLD = """<div class="f"><input type="checkbox" class="tgl"><label class="fh">접이</label><div class="fc">
  <div><p id="L1">첫 줄</p></div><div style="height:%dpx"></div><div data-band="lime"></div></div></div><div data-band="blue"></div><div style="height:3000px"></div>"""
# 포커스나 마우스가 있을 때만 서는 줄 — 글 칸 안내 줄(`.cmphint`)과 올린 행에만 펴지는 칸(옛 이슈 행의 아홉 칸 꼴, 이슈 #20145 가 걷어
# 장면 CSS 로 옮겼다)
_FOCUS = """<form><input id="fi"><span class="cmphint"><span class="ch-in">보내는 키</span></span></form><div data-band="lime"></div>
<div class="wf-row" id="hv" style="display:flex"><span class="hvc"><i style="width:90px;height:20px"></i></span><div data-band="blue" style="width:60px"></div></div>
<button data-tip="말풍선">단추</button>"""

# 줄 높이의 반올림은 화면 배율마다 다르다 — 줄마다 조금씩 어긋나 쌓이는 목록(이슈 목록의 행과 같은 꼴)
_ROWS = '<div class="rows">' + "".join(
    f'<div class="row"><div class="row-main"><div class="row-name"><a href="#">#{n} 목록의 상태 글이 두 줄로 밀린다 견본 {n}</a></div>'
    f'<div class="row-sub">진행 · <span class="msr">check</span> 하루 <span class="tag">repo</span> <span class="tag">화면</span></div></div></div>' for n in range(1, 9)) + "</div>"
_ROWS += '<div data-band="lime"></div>'

# 코드 알약이 든 글줄(이슈 #20205) — 리눅스 크로미움은 배율이 1 보다 큰 화면에서 descent 를 내림한 시스템 글꼴의 ascent 1 화소를 descent 로
# 빌려 주고, 그림 안(배율 1)과 웹 글꼴은 안 빌린다. 알약은 빌리고 본문은 안 빌리는 `monospace` 크기 짝을 그 자리 canvas 로 골라 세운다(판정은
# `web/bake.js` 의 `lent` 와 같은 식이되 경계에서 먼 크기만 고른다. 시스템 글꼴이라
# 기계마다 크기가 다르다 — 짝이 없으면 `data-pair="none"` 을 달고 시험은 건너뛴다). 줄 높이가 같으면 알약 상자가 본문 줄 상자 아래로 넘쳐, 화면에서는
# 줄마다 1 화소 더 늘어난다. 끝 줄의 띠가 그 쌓임을 잰다
_PILLS = '<p id="pl">' + "<br>".join(f"줄 {n} <code>pill_{n}()</code> 끝" for n in range(1, 13)) + ' <span data-band="aqua">끝줄</span></p>'
_PILLS_CSS = ('#pl{font-family:monospace;line-height:20px;margin:8px} #pl code{font-family:monospace;padding:1px 5px;background:#eee}'
              '[data-band=aqua]{background:#0ff;color:#0ff}')
_PILLS_SETUP = ("var pen=document.createElement('canvas').getContext('2d'),z=devicePixelRatio,pair;"
                "function at(px){pen.font=px+'px monospace';return pen.measureText('x')}"
                "function lent(px){var m=at(px*z),b=at(px*z*64);"
                "return (m.fontBoundingBoxDescent-b.fontBoundingBoxDescent/64)-(m.fontBoundingBoxAscent-b.fontBoundingBoxAscent/64)}"
                "for(var c=10;c<=14&&!pair;c+=0.5)if(lent(c)>1.2)for(var q=c+3;q<=c+6&&!pair;q+=0.5)if(lent(q)<0.8)pair=[c,q];"
                "if(pair){pl.style.fontSize=pair[1]+'px';document.querySelectorAll('#pl code').forEach(function(e){e.style.fontSize=pair[0]+'px'})}"
                "else pl.setAttribute('data-pair','none')")

# 닫힌 접이 속의 떠 있는 판 — 자리를 물으면 브라우저가 그 속을 새로 짠다(요소 1만 개 목록에서 굽기의 3분의 1이었다)
_LOCKED = '<details id="dt"><summary>⋯</summary><div class="pop">속 글</div></details><p>밖</p>'

_SETUP = {
    "hands": "v.scrollTop=90;h.scrollLeft=200;i1.value='가나다라';i1.focus();i1.setSelectionRange(1,3)",
    "gone": "window.gone=function(){document.getElementById('list').remove();document.body.style.background='#f00'}",
    "locked": "var f=Element.prototype.getBoundingClientRect;Element.prototype.getBoundingClientRect=function(){if(this.closest('.pop'))window.asked=(window.asked||0)+1;return f.call(this)}",
    "foldpast": "scrollTo(0,500)", "focus": "fi.focus()", "pills2.625": _PILLS_SETUP, "pills2": _PILLS_SETUP,
    "inner": "v.scrollTop=210;h.scrollLeft=200;w.scrollLeft=300;w.scrollTop=10;g.scrollTop=100", "has": "scrollTo(0,2070)",
    "choice": "tg.checked=true;c1.checked=true;c2.checked=false;r1.checked=true;s1.selectedIndex=1;g1.value=9;k1.value='#0000ff'",
    "odd": ("odd.textContent='가\\u0000\\u0001\\u000b\\ud800나\\udc00다\\ud83d\\ude00\\uffff';odd.title='속\\u0002성\\ud801';"
            "host.appendChild(document.createElement('o:p')).textContent='콜론 이름'"),
    "layer": ("var g=cv.getContext('2d');g.fillStyle='#f0f';g.fillRect(0,0,60,30);scrollTo(0,0)"),
    "modal": "dlg.showModal()",
    "popover": "pop.showPopover()",
    "past": "past.style.marginTop='0';scrollTo(0,400)",
    "tall390": "sc.scrollTop=160;scrollTo(0,TARGET)", "tall1280": "sc.scrollTop=160;scrollTo(0,TARGET)",
}

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), out = {};
for (const s of P.scenes) {
  /* 데스크톱의 자리 먹는 스크롤 막대까지 진짜대로. `scale` 은 화면 배율 — 흉내(deviceScaleFactor)는 레이아웃을 안 바꿔서 창째로 그 배율로 띄운다 */
  const b = await chromium.launch({ ignoreDefaultArgs: ['--hide-scrollbars'], args: s.scale ? ['--force-device-scale-factor=' + s.scale, `--window-size=${s.w},${s.h}`] : [] });
  const ctx = await b.newContext({ viewport: s.scale ? null : { width: s.w, height: s.h }, colorScheme: s.dark ? 'dark' : 'light', ...(s.phone ? { deviceScaleFactor: 2, isMobile: true, hasTouch: true } : {}) });
  await ctx.route('**/*', (r) => { const u = new URL(r.request().url());
    if (u.origin !== 'https://wd.test') return r.abort();
    if (u.pathname.startsWith('/assets/')) return r.fulfill({ path: P.assets + u.pathname.slice(7) });
    return r.fulfill({ contentType: 'text/html; charset=utf-8', body: s.html }); });
  const p = await ctx.newPage();
  await p.goto('https://wd.test/' + (s.hash || ''));
  await p.addScriptTag({ content: P.js });
  await p.evaluate(() => document.fonts.ready);
  if (s.setup) await p.evaluate((js) => { (0, eval)(js.replace('TARGET', "document.getElementById('cell')?.getBoundingClientRect().top-300")); }, s.setup);
  if (s.hover) await p.hover(s.hover);
  await p.waitForTimeout(100);
  out[s.name] = await p.evaluate(async (opt) => {
    const before = document.documentElement.outerHTML, y0 = [scrollX, scrollY];
    /* 속성에 안 남는 것 — 안쪽 스크롤, 포커스와 커서, 친 값 */
    const hands = () => JSON.stringify([[...document.querySelectorAll('*')].map((e, i) => [i, e.scrollLeft, e.scrollTop, e.value]).filter((x) => x[1] || x[2] || x[3]),
      document.activeElement.id, document.activeElement.selectionStart, document.activeElement.selectionEnd, String(getSelection())]), held = hands();
    const muts = []; const mo = new MutationObserver((l) => muts.push(...l)); mo.observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
    let svg = ''; const r = await (() => { const j = window.wdBake({ onsvg: (s) => { svg = s; }, ...opt }); if (window.gone) window.gone(); return j; })();
    muts.push(...mo.takeRecords()); mo.disconnect(); const after = hands();
    const im = new Image(); im.src = r.url; await im.decode();
    const cv = document.createElement('canvas'); cv.width = r.w; cv.height = r.h; const g = cv.getContext('2d'); g.drawImage(im, 0, 0, r.w, r.h);
    const D = g.getImageData(0, 0, r.w, r.h).data, at = (x, y) => [...D.slice((y * r.w + x) * 4, (y * r.w + x) * 4 + 3)];
    /* 띠마다 실제 상자(보이는 만큼)와 그림에서 그 색이 서는 상자 */
    const bands = {};
    for (const e of document.querySelectorAll('[data-band]')) {
      const q = e.getBoundingClientRect(), c = getComputedStyle(e).backgroundColor.match(/\d+/g).map(Number);
      let x0 = 1e9, y0 = 1e9, x1 = -1, y1 = -1;
      for (let i = 0, k = 0; i < D.length; i += 4, k++) if (Math.abs(D[i] - c[0]) + Math.abs(D[i + 1] - c[1]) + Math.abs(D[i + 2] - c[2]) < 60) {
        const x = k % r.w, y = (k / r.w) | 0; if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
      bands[e.dataset.band] = { real: [q.left, q.top, q.right, q.bottom], img: x1 < 0 ? null : [x0, y0, x1 + 1, y1 + 1] };
    }
    const box = (id) => { const e = document.getElementById(id); if (!e) return null; const q = e.getBoundingClientRect(); return [q.left, q.top, q.right, q.bottom]; };
    /* 상자 안 한가운데 색·어두운 픽셀 수 */
    const ink = (id) => { const q = box(id); if (!q) return null; let n = 0; for (let y = Math.max(0, q[1] | 0); y < Math.min(r.h, q[3]); y++) for (let x = q[0] | 0; x < q[2]; x++) { const a = at(x, y); if (a[0] + a[1] + a[2] < 300) n++; } return n; };
    return { type: r.blob.type, size: r.blob.size, w: r.w, h: r.h, iw: im.naturalWidth, masked: r.masked, svg, bands, scrolled: y0, dpr: devicePixelRatio,
      same: document.documentElement.outerHTML === before && scrollX === y0[0] && scrollY === y0[1], hands: [held === after, JSON.parse(held)], muts: muts.length, asked: window.asked || 0,
      bg: getComputedStyle(document.body).backgroundColor.match(/\d+/g).map(Number).slice(0, 3), corner: at(r.w - 3, r.h - 3),
      icon: box('ic') && [document.querySelector('#ic .msr').getBoundingClientRect().right, ink('ic')],
      mid: Object.fromEntries(['cv', 'k1'].map((id) => { const q = box(id); return [id, q && at(((q[0] + q[2]) / 2) | 0, ((q[1] + q[3]) / 2) | 0)]; })),
      fr: (() => { const q = box('fr'); if (!q) return null; const h = getComputedStyle(document.documentElement).getPropertyValue('--surface-2').trim().slice(1);
        return { in: at((q[2] - 4) | 0, (q[3] - 4) | 0), out: at((q[2] + 4) | 0, (q[3] - 4) | 0), token: [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)) }; })(),
      scrim: at(60, 5), pink: (() => { let n = 0; for (let i = 0; i < D.length; i += 4) if (D[i] > 200 && D[i + 1] < 60 && D[i + 2] > 200) n++; return n; })() };
  }, s.opt || {}).catch((e) => ({ error: String(e) }));
  await b.close();
}
console.log(JSON.stringify(out));
"""


def _scene(body, css="", w=1280, h=900, **kw):
    return dict(kw, body=body, css=css, w=w, h=h)


_PHONE = dict(w=390, h=844, phone=True)
SCENES = {
    "base": _scene(_BASE), "dark": _scene(_BASE, dark=True), "typed": _scene(_NUM), "odd": _scene(_ODD),
    "choice": _scene(_CHOICE, _BANDS + ".tgd{display:none} #tg:checked~.tgd{display:block}"),
    "layer": _scene(_LAYER, _BANDS), "modal": _scene(_LAYER, _BANDS), "popover": _scene(_LAYER, _BANDS), "past": _scene(_LAYER, _BANDS),
    "skip": _scene('<div class="markui">빼는 글</div><div class="ss">보내기 창</div><div class="hkpromo">익히기 알림</div><div class="mine">내 글</div><code><span class="ss">:기호</span></code>'),
    "skip2": _scene('<div class="markui">빼는 글</div><div class="mine">내 글</div>', opt={"skip": ".mine"}),
    "inner": _scene(_INNER, _BANDS + ".hd{position:sticky;top:0}"), "has": _scene(_HAS, _HAS_CSS),
    "sheet": _scene(_SHEET, _BANDS, hash="#iset", **_PHONE), "repo": _scene(_REPO, ui.REPOPICK_CSS + _BANDS, hash="#irepo", **_PHONE),
    "fold": _scene(_FOLD % 200, _BANDS, hash="#L1"), "foldpast": _scene(_FOLD % 700, _BANDS, hash="#L1"),
    "focus": _scene(_FOCUS, _BANDS + ".hvc{display:none;align-items:center;gap:2px;flex:none} #hv:hover .hvc{display:inline-flex}", hover="#hv"),
    "tall1280": _scene(_TALL, _TALL_CSS), "tall390": _scene(_TALL, _TALL_CSS, **_PHONE),
    "pills2.625": _scene(_PILLS, _PILLS_CSS, scale=2.625, w=500, h=800), "pills2": _scene(_PILLS, _PILLS_CSS, **_PHONE),
    "rows2": _scene(_ROWS, _BANDS, **_PHONE), "rows2.625": _scene(_ROWS, _BANDS, scale=2.625, w=500, h=800), "rows1.25": _scene(_ROWS, _BANDS, scale=1.25, w=500, h=800),
    "hands": _scene(_BASE + _INNER, _BANDS), "gone": _scene('<div id="list"><p>있던 줄</p><div data-band="lime"></div></div><div style="height:400px"></div>', _BANDS),
    "folded": _scene('<iframe srcdoc="<p>비밀-frame</p>" style="display:none"></iframe><div style="height:2000px"></div><div><iframe srcdoc="<p>비밀-off</p>"></iframe></div>'),
    "locked": _scene(_LOCKED, ".pop{position:absolute}"),
}


class _Shots(dict):
    """장면 이름 → 구운 결과. 처음 찾을 때 그 장면 하나만 굽는다 — 병렬 시험이 워커마다 장면을 다 굽지 않게."""

    def __init__(self, d):
        super().__init__()
        self.d = d
        (d / "bake.mjs").write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")

    def __missing__(self, name):
        sc = dict(SCENES[name], name=name, setup=_SETUP.get(name, ""))
        sc["html"] = _page(sc.pop("body"), sc.pop("css"))
        f = self.d / f"{name}.json"
        f.write_text(json.dumps({"js": ui.BAKE_JS, "assets": ASSETS, "scenes": [sc]}), encoding="utf-8")
        p = subprocess.run(["node", str(self.d / "bake.mjs"), str(f)], capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr
        self[name] = json.loads(p.stdout.strip().splitlines()[-1])[name]
        return self[name]


@pytest.fixture(scope="module")
def shots(tmp_path_factory):
    return _Shots(tmp_path_factory.mktemp("bake"))


def _ok(shots, name):
    assert "error" not in shots[name], shots[name]["error"]
    return shots[name]


@pytest.fixture
def shot(shots):
    return _ok(shots, "base")


def _near(band, tol=2):
    """띠가 그림에서 실제 자리에 서나 — 화면 밖으로 나간 변은 견주지 않는다."""
    assert band["img"], band
    return all(abs(a - b) <= tol for a, b in zip(band["real"], band["img"]))


def test_bake_returns_jpeg_of_the_viewport(shot):
    assert shot["type"] == "image/jpeg" and (shot["w"], shot["h"]) == (1280, 900)
    assert shot["iw"] == 1280 and shot["size"] > 5000


def test_phone_bakes_css_size_at_double_pixels(shots):
    s = _ok(shots, "tall390")
    assert (s["w"], s["h"], s["iw"]) == (390, 844, 780)


def test_icons_are_drawn_with_the_icon_font(shot):
    """글꼴이 안 실리면 아이콘 이름(home)이 글자로 서거나 빈칸이 된다."""
    assert "url(\"data:font/woff2" in shot["svg"] or "url(data:font/woff2" in shot["svg"]
    assert shot["icon"][1] > 20


def test_typed_values_never_reach_the_svg(shot):
    assert "비밀" not in shot["svg"] and shot["masked"] == 4
    assert shot["svg"].count(MASK) == 5                       # 상자에 잘려 안 보이는 칸도 점이지만 세지 않는다
    assert 'placeholder="찾을 말"' in shot["svg"] and 'placeholder="적을 글"' in shot["svg"]
    assert "보내기 단추" in shot["svg"] and "글 단추" in shot["svg"]


def test_number_date_and_svg_inputs_are_masked_too(shots):
    """숫자·날짜 칸은 점을 값으로 못 받아 빈칸이 되기 쉽다. SVG 안의 HTML 칸도 같은 길을 지난다."""
    s = _ok(shots, "typed")
    assert not re.search("비밀|4321|2031", s["svg"])
    assert s["masked"] == 4 and s["svg"].count(MASK) == 4
    assert not re.search('<input[^>]*type="(number|date)"', s["svg"])


def test_offscreen_and_empty_inputs_are_not_counted(shot):
    # 빈 칸 둘, 접힌 칸, 상자에 잘린 칸, 화면 밖 칸, 숨은 칸이 빠진 수
    assert shot["masked"] == 4


def test_checkbox_radio_select_stay_as_seen(shots):
    """속성이 아니라 지금 상태를 담는다 — 눌러 바꾼 것은 속성에 안 남는다."""
    s = _ok(shots, "choice")
    tag = {i: re.search(rf'<input[^>]*id="{i}"[^>]*>', s["svg"]).group(0) for i in ("c1", "c2", "r1", "r2", "g1", "k1")}
    assert [("checked" in tag[i]) for i in ("c1", "c2", "r1", "r2")] == [True, False, True, False]
    assert "둘째 보기" in s["svg"] and "첫째 보기" not in s["svg"]
    assert 'value="9"' in tag["g1"] and 'value="#0000ff"' in tag["k1"]
    assert s["masked"] == 0 and "비밀" not in s["svg"]
    assert _near(s["bands"]["lime"])                          # 숨은 체크칸으로 펴는 칸(`:checked~`)
    r, g, b = s["mid"]["k1"]
    assert b > 200 and r < 60 and g < 60


def test_iframe_becomes_a_grey_box_with_text(shots):
    s = _ok(shots, "layer")
    assert "이 칸은 그림에 안 담긴다" in s["svg"] and "<iframe" not in s["svg"] and "비밀-frame" not in s["svg"]
    assert all(abs(a - b) <= 3 for a, b in zip(s["fr"]["in"], s["fr"]["token"]))
    assert any(abs(a - b) > 3 for a, b in zip(s["fr"]["out"], s["fr"]["token"]))          # 상자 바로 밖은 쪽 바탕


def test_control_chars_and_lone_surrogates_do_not_throw(shots):
    s = _ok(shots, "odd")
    assert "가나다😀" in s["svg"] and 'title="속성"' in s["svg"]
    assert "콜론 이름" in s["svg"] and "@click" not in s["svg"] and "foo:bar" not in s["svg"]


@pytest.mark.parametrize("name", ["base", "layer", "modal", "popover", "tall390", "tall1280", "hands"])
def test_page_is_untouched_after_bake(shots, name):
    s = _ok(shots, name)
    assert s["same"] and s["muts"] == 0 and s["hands"][0]


def test_the_untouched_check_sees_scroll_focus_caret_and_values(shots):
    kept, focus, a, b, _sel = _ok(shots, "hands")["hands"][1]
    assert {90, 200} <= {n for row in kept for n in row[1:3]} and "가나다라" in [row[3] for row in kept if len(row) > 3]
    assert (focus, a, b) == ("i1", 1, 3)


def test_what_vanishes_while_baking_is_still_in_the_picture(shots):
    """목록이 스스로 새로 그려지는 때와 겹쳐도 누른 순간의 화면이 나온다."""
    s = _ok(shots, "gone")
    assert "있던 줄" in s["svg"] and s["corner"][1] > 200 and s["masked"] == 0


def test_a_frame_that_is_not_drawn_leaves_no_source_behind(shots):
    assert "비밀" not in _ok(shots, "folded")["svg"]


@pytest.mark.parametrize("name", ["tall390", "tall1280"])
def test_scrolled_page_is_aligned_within_2px(shots, name):
    s = _ok(shots, name)
    assert s["scrolled"][1] > 1000
    assert {k: v for k, v in s["bands"].items() if not _near(v)} == {}


@pytest.mark.parametrize("name,dpr", [("rows2", 2), ("rows1.25", 1.25), ("rows2.625", 2.625)])
def test_rows_do_not_drift_at_other_screen_scales(shots, name, dpr):
    """그림 안의 레이아웃은 배율 1 이라 글줄 높이를 거칠게 반올림한다 — 행 여덟 개 아래의 띠가 제자리여야 한다."""
    s = _ok(shots, name)
    assert s["dpr"] == dpr and s["bands"]["lime"]["real"][1] > 350
    real, img = s["bands"]["lime"]["real"], s["bands"]["lime"]["img"]
    assert abs(real[1] - img[1]) <= 1 and abs(real[3] - img[3]) <= 1, (real, img)


@pytest.mark.parametrize("name", ["pills2.625", "pills2"])
def test_lines_with_code_pills_do_not_drift(shots, name):
    """알약 든 줄 열둘 아래 끝 줄이 제자리여야 한다 — 고치기 전 배율 2.625 는 줄마다 기기 화소 하나씩 위로 쌓였다(3.3px).
    폰 흉내(배율 2)는 레이아웃이 글꼴을 1 배로 짜서 빌림이 없다 — canvas 는 빌림이라 하니, 고침이 여기 걸리면 줄마다 내려간다(5px)."""
    s = _ok(shots, name)
    if 'data-pair="none"' in s["svg"]:
        pytest.skip("이 기계의 monospace 는 알약만 빌리는 크기 짝이 없다")
    real, img = s["bands"]["aqua"]["real"], s["bands"]["aqua"]["img"]
    assert real[1] > 200 and abs(real[1] - img[1]) <= 1 and abs(real[3] - img[3]) <= 1, (real, img)


def test_closed_folds_are_not_laid_out(shots):
    s = _ok(shots, "locked")
    assert s["asked"] == 0 and "밖" in s["svg"]


def test_inner_scroll_is_where_it_was(shots):
    s = _ok(shots, "inner")
    assert {k: v for k, v in s["bands"].items() if not _near(v)} == {}


def test_selectors_that_look_inside_or_at_values_still_match(shots):
    """`body:has(.deep)` 의 `.deep` 이 지나간 칸 속에 있고, 값은 그림에 안 남긴다 — 그래도 모양은 화면과 같다."""
    s = _ok(shots, "has")
    assert {k: v for k, v in s["bands"].items() if not _near(v)} == {}
    assert not re.search('<(input|option)[^>]* value="', s["svg"]) and s["pink"] == 0


@pytest.mark.parametrize("name", ["sheet", "repo"])
def test_sheet_opened_by_the_hash_is_in_the_picture(shots, name):
    s = _ok(shots, name)
    assert s["bands"]["red"]["real"][1] > 300 and _near(s["bands"]["red"])            # 아래에서 뜬 시트
    assert s["masked"] == (1 if name == "sheet" else 0) and "비밀" not in s["svg"]
    if name == "repo":
        assert max(s["scrim"]) < 200                                                  # 시트 뒤 막


def test_fold_opened_by_a_visible_target_stays_open(shots):
    s = _ok(shots, "fold")
    assert s["bands"]["lime"]["real"][3] > 200 and {k: v for k, v in s["bands"].items() if not _near(v)} == {}


def test_fold_stays_open_when_its_target_has_scrolled_away(shots):
    """`.f:has(:target)` 의 과녁이 자리표 속으로 사라져도 접이는 열려 있다."""
    s = _ok(shots, "foldpast")
    assert s["scrolled"][1] == 500 and re.search('<div[^>]*data-bk-off', s["svg"]) and 'id="L1"' not in s["svg"]
    assert {k: v for k, v in s["bands"].items() if not _near(v)} == {}


def test_lines_that_stand_only_with_focus_or_mouse_keep_their_room(shots):
    s = _ok(shots, "focus")
    assert s["bands"]["blue"]["real"][0] > 350 and {k: v for k, v in s["bands"].items() if not _near(v)} == {}


def test_canvas_video_dialog_popover(shots):
    s = _ok(shots, "layer")
    r, g, b = s["mid"]["cv"]
    assert r > 200 and g < 60 and b > 200
    assert s["bands"]["red"]["img"] is None and s["bands"]["blue"]["img"] is None     # 닫힌 판은 안 보인다
    m = _ok(shots, "modal")
    assert _near(m["bands"]["red"])
    assert sum(m["scrim"]) < sum(s["scrim"])                                          # 뒤 화면 막
    assert _near(_ok(shots, "popover")["bands"]["blue"])


def test_fixed_child_of_a_scrolled_away_block_is_kept(shots):
    """지나간 칸 안에 살지만 화면에 붙어 있는 것(알림·시트)은 그림에 남는다."""
    assert _near(_ok(shots, "past")["bands"]["lime"])


def test_skip_selector(shots):
    s, t = _ok(shots, "skip"), _ok(shots, "skip2")
    assert "빼는 글" not in s["svg"] and "내 글" in s["svg"]
    assert "보내기 창" not in s["svg"] and "익히기 알림" not in s["svg"] and ":기호" in s["svg"]           # 창의 뿌리와 코드 색칠 토큰의 이름이 같다(`div.ss`·`span.ss`)
    assert "빼는 글" in t["svg"] and "내 글" not in t["svg"]


def test_dark_theme_uses_the_screen_background(shots):
    s = _ok(shots, "dark")
    assert sum(s["bg"]) < 120 and all(abs(a - b) <= 4 for a, b in zip(s["bg"], s["corner"]))
