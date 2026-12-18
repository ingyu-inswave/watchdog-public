"""놓은 글자(#20145 판 2 판단 22) — 「지금」 칸이 메뉴에서 빠져 `h` 를 가진 칸이 없어도 `g h` 는 이슈로 간다.

키 스크립트가 `data-hk-old`(서버 `ui.hk_old_json` — 놓은 글자 → 접두 붙은 주소)를 싣고 `web/keys.js` 의 `chord` 가 그 글자를
가진 드로어 칸이 없을 때만 읽는다. 사람이 `h` 를 다른 칸에 주었으면 그 칸이 먼저다. 실제 브라우저에서 키 바탕·키 자산 원문을
그대로 돌린다(가짜 문서 방식은 test_flow_click_js 그대로). Playwright·node 가 없으면 건너뛴다."""
import html as _html
import json
import os
import subprocess

import keytable
import ui
from test_decpanel_js import PW, needs_browser

_SCENE = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
try {
  for (const [name, page0] of Object.entries(P.pages)) {
    const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } });
    await ctx.route('**/*', (route) => {
      const u = new URL(route.request().url());
      if (u.origin !== ORIGIN) return route.abort();
      const body = u.pathname === '/start' ? page0 : `<!doctype html><meta charset="utf-8"><p id="at">${u.pathname}</p>`;
      return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
    });
    const page = await ctx.newPage();
    await page.goto(ORIGIN + '/start');
    await page.keyboard.press('g');
    await Promise.all([page.waitForURL((u) => u.pathname !== '/start', { timeout: 5000 }).catch(() => {}),
                       page.keyboard.press('h')]);
    out[name] = new URL(page.url()).pathname;
    await ctx.close();
  }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _page(drawer):
    """드로어 칸(`a.ditem[data-hk]`)과 키 바탕·키 표·키 자산을 실은 쪽. 키 스크립트는 셸과 같은 `data-hk-old` 를 단다."""
    keys = "window._WDKEYS=" + keytable.as_json() + ";\n;\n" + ui.KEYS_JS
    return ('<!doctype html><meta charset="utf-8"><body><aside class="drawer">' + drawer + '</aside><p>본문</p>'
            f'<script>{ui.KBDBASE_JS}</script>'
            f'<script data-hk-old="{_html.escape(ui.hk_old_json())}">{keys}</script></body>')


@needs_browser
def test_g_h_goes_to_issues_without_h_slot_and_own_h_slot_wins(tmp_path):
    pages = {
        # 드로어에 h 칸이 없다 — 옛 「지금」 칸이 빠진 지금 메뉴
        "retired": _page('<a class="ditem" href="/plan" data-hk="p">일정</a>'),
        # 사람이 h 를 일정에 주었다 — 그 칸이 먼저다
        "own": _page('<a class="ditem" href="/plan" data-hk="h">일정</a>'),
    }
    (tmp_path / "p.json").write_text(json.dumps({"pages": pages}), encoding="utf-8")
    js = tmp_path / "scene.mjs"
    js.write_text(_SCENE.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got == {"retired": "/issues", "own": "/plan"}


def test_retired_map_is_built_with_addr(monkeypatch):
    """주소는 `ui.addr` 로 짓는다 — 경로 접두 설치에서도 `g h` 가 접두 안 이슈로 간다(글자로 박지 않는다)."""
    import config
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    assert json.loads(ui.hk_old_json()) == {"1": "/wd/issues?asked=1", "h": "/wd/issues", "9": "/wd/secretary"}


def test_secretary_letter_follows_the_saved_letter(monkeypatch):
    """조수 글자는 사람이 바꾼 글자를 따른다 — 글자를 비웠으면 싣지 않는다(이슈 #20278)."""
    monkeypatch.setitem(ui._HK, "map", {"/secretary": "7"})
    assert json.loads(ui.hk_old_json())["7"] == ui.addr("/secretary")
    monkeypatch.setitem(ui._HK, "map", {})
    assert set(json.loads(ui.hk_old_json())) == {"h", "1"}


_SEC_SCENE = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
try {
  for (const start of ['/top', '/outer', '/bare']) {
    const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } });
    await ctx.route('**/*', (route) => {
      const u = new URL(route.request().url());
      if (u.origin !== ORIGIN) return route.abort();
      const body = P[u.pathname.slice(1)] || `<!doctype html><p id="at">${u.pathname}</p>`;
      return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
    });
    const page = await ctx.newPage();
    await page.goto(ORIGIN + start);
    const doc = page.frames().find((f) => f !== page.mainFrame()) || page.mainFrame();
    await doc.waitForSelector('#body'); await doc.focus('#body');
    await page.keyboard.press('g'); await page.keyboard.press('9');
    await page.waitForTimeout(400);
    out[start] = { at: new URL(page.url()).pathname, claimed: await page.evaluate(() => window.claimed || null), doc: await doc.evaluate(() => location.pathname).catch(() => 'gone') };
    await ctx.close();
  }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_secretary_key_works_when_its_menu_slot_is_hidden(tmp_path):
    """메뉴에서 조수 칸을 숨긴 관제소(이슈 #20278) — 머리 「조수」 단추의 툴팁이 알려 주는 `g 9` 가 그래도 듣는다. 누름 규칙(`wdSec.claim`)이
    있으면 그것이 받고, 창·칸 속 문서는 부모가 받으며(문서는 안 옮긴다), 누름 규칙이 없으면 조수 화면으로 간다."""
    sec = ('<script>window.claimed=[];window.wdSec={claim:function(h){var p=new URL(h,location.href).pathname;'
           'if(p!=="/secretary")return false;window.claimed.push(p);return true;}};</script>')
    bare = _page('<a class="ditem" href="/plan" data-hk="p">일정</a>').replace("<p>본문</p>", '<p id="body" tabindex="-1">본문</p>')
    outer = ('<!doctype html><meta charset="utf-8"><body><aside class="drawer"><a class="ditem" href="/plan" data-hk="p">일정</a></aside>'
             + sec + '<iframe src="/bare" style="width:400px;height:300px"></iframe></body>')
    (tmp_path / "p.json").write_text(json.dumps({"top": bare.replace("<body>", "<body>" + sec), "outer": outer, "bare": bare}), encoding="utf-8")
    js = tmp_path / "scene.mjs"
    js.write_text(_SEC_SCENE.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["/top"] == {"at": "/top", "claimed": ["/secretary"], "doc": "/top"}
    assert got["/outer"] == {"at": "/outer", "claimed": ["/secretary"], "doc": "/bare"}
    assert got["/bare"]["at"] == "/secretary"


_FRAME_SCENE = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
try {
  const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } });
  await ctx.route('**/*', (route) => {
    const u = new URL(route.request().url());
    if (u.origin !== ORIGIN) return route.abort();
    const body = u.pathname === '/outer' ? P.outer : u.pathname === '/inner' ? P.inner : `<!doctype html><p id="at">${u.pathname}</p>`;
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
  });
  const page = await ctx.newPage();
  await page.goto(ORIGIN + '/outer');
  const inner = page.frames().find((f) => f !== page.mainFrame());
  await inner.waitForSelector('#body');
  await inner.focus('#body');
  for (const k of ['9', '5']) {
    await page.keyboard.press('g'); await page.keyboard.press(k);
    await page.waitForTimeout(200);
    out[k] = { claimed: await page.evaluate(() => window.claimed.slice()), outer: new URL(page.url()).pathname,
               inner: await inner.evaluate(() => location.pathname) };
  }
  await ctx.close();
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_g_key_in_a_menu_less_frame_hands_the_secretary_to_the_parent(tmp_path):
    """조수 창 속 문서(이슈 #20243 판 2 전체 리뷰 Minor 5) — 메뉴가 없는 창 속 대화에서 `g 9` 는 「갈 화면 없음」이 아니라 같은 출처 부모의
    누름 규칙(`wdSec.claim`)에 넘겨 창을 닫는다. 부모의 다른 메뉴 줄(`g 5`)은 부모 쪽도 창 속도 옮기지 않는다."""
    outer = ('<!doctype html><meta charset="utf-8"><body><aside class="drawer">'
             '<a class="ditem" href="/secretary" data-hk="9">조수</a><a class="ditem" href="/dash" data-hk="5">대시보드</a></aside>'
             '<script>window.claimed=[];window.wdSec={claim:function(h){var p=new URL(h).pathname;'
             'if(p!=="/secretary")return false;window.claimed.push(p);return true;}};</script>'
             '<iframe id="win" src="/inner" style="width:400px;height:300px"></iframe></body>')
    keys = "window._WDKEYS=" + keytable.as_json() + ";\n;\n" + ui.KEYS_JS
    inner = ('<!doctype html><meta charset="utf-8"><body class="nochrome"><p id="body" tabindex="-1">창 속 본문</p>'
             f'<script>{ui.KBDBASE_JS}</script><script data-hk-old="{_html.escape(ui.hk_old_json())}">{keys}</script></body>')
    (tmp_path / "p.json").write_text(json.dumps({"outer": outer, "inner": inner}), encoding="utf-8")
    js = tmp_path / "scene.mjs"
    js.write_text(_FRAME_SCENE.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["9"] == {"claimed": ["/secretary"], "outer": "/outer", "inner": "/inner"}
    assert got["5"] == {"claimed": ["/secretary"], "outer": "/outer", "inner": "/inner"}


_HK_SCENE = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test';
const out = {};
const b = await chromium.launch();
try {
  for (const [name, start] of Object.entries(P.starts)) {
    const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } });
    await ctx.route('**/*', (route) => {
      const u = new URL(route.request().url());
      if (u.origin !== ORIGIN) return route.abort();
      const body = u.pathname === '/outer' ? P.outer.replace('__SRC__', u.searchParams.get('src')) : u.pathname === '/inner' ? P.inner
        : `<!doctype html><p id="at">${u.pathname}</p>`;
      return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
    });
    const page = await ctx.newPage();
    await page.goto(ORIGIN + start);
    const doc = page.frames().find((f) => f !== page.mainFrame()) || page.mainFrame();
    await doc.waitForSelector('#body');
    await doc.focus('#body');
    await page.keyboard.press('g');
    await page.keyboard.press('5');
    await page.waitForTimeout(400);
    out[name] = { outer: new URL(page.url()).pathname, doc: await doc.evaluate(() => location.pathname).catch(() => 'gone') };
    await ctx.close();
  }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_g_key_in_a_chrome0_iframe_does_not_use_the_hidden_frame(tmp_path):
    """따로 창 숨은 틀(`#slot-hk`, 이슈 #20297)은 최상위 따로 창 몫이다 — `chrome=0` iframe(알림 판)은 그 틀을 받아도 종전대로 옮기지
    않는다(「갈 화면 없음」, 머지 전 리뷰 3). 최상위 `chrome=0` 문서는 그 틀로 옮기고, 칸 iframe(`chrome=0` 아님)도 그대로 옮긴다."""
    outer = '<!doctype html><meta charset="utf-8"><body><iframe src="__SRC__" style="width:400px;height:300px"></iframe></body>'
    keys = "window._WDKEYS=" + keytable.as_json() + ";\n;\n" + ui.KEYS_JS
    inner = ('<!doctype html><meta charset="utf-8"><body class="nochrome"><p id="body" tabindex="-1">본문</p>'
             '<div id="slot-hk" hidden><a class="ditem" href="/dash" data-hk="5">대시보드</a></div>'
             f'<script>{ui.KBDBASE_JS}</script><script data-hk-old="{_html.escape(ui.hk_old_json())}">{keys}</script></body>')
    starts = {"panel": "/outer?src=" + "/inner%3Fchrome%3D0", "pop": "/inner?chrome=0", "slot": "/outer?src=" + "/inner%3Fwdslot%3D1"}
    (tmp_path / "p.json").write_text(json.dumps({"outer": outer, "inner": inner, "starts": starts}), encoding="utf-8")
    js = tmp_path / "scene.mjs"
    js.write_text(_HK_SCENE.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["panel"] == {"outer": "/outer", "doc": "/inner"}
    assert got["pop"]["outer"] == "/dash"
    assert got["slot"] == {"outer": "/outer", "doc": "/dash"}
