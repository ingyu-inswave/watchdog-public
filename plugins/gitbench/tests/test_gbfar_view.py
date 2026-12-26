"""작업자 PC 의 저장소를 연 Git 화면(이슈 #20676 판 5) — 데스크톱(1280)과 폰(390)에서 고르기, 쓰기 입구, 끊긴 때 그것이 없고 까닭이 서는 것을 브라우저로 잰다.

Playwright·node 가 없으면 건너뛴다. `GB_SHOTS=<폴더>` 를 주면 장면을 그림으로 남긴다."""
import json
import os
import shutil
import subprocess
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [_HERE, os.path.dirname(_HERE), os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))]
from gbfixture import _isolated_gbstore  # noqa: E402,F401
from test_gbfar import hub, settled  # noqa: E402,F401 — 핵심·플러그인·tests/ 자리도 이것이 얹는다

import pcmark  # noqa: E402
from helpers import LiveConsole, pw_stage_off  # noqa: E402
from test_decpanel_js import PW, needs_browser  # noqa: E402

_JS = r"""
import { chromium } from '__PW__';
import readline from 'node:readline';
const BASE = process.argv[2], SHOTS = process.argv[3], out = {}, errs = [];
const lines = readline.createInterface({ input: process.stdin })[Symbol.asyncIterator]();
const b = await chromium.launch();
const WRITES = ['fetch', 'pull', 'push', 'merge', 'upd', 'selmode', 'rowdel', 'selbehind'].map((a) => '#gb-root [data-act="' + a + '"]').join(',');
async function open(name, how, key) {
  const ctx = await b.newContext(how), p = await ctx.newPage();
  p.on('pageerror', (e) => errs.push(name + ': ' + e.message));
  await p.goto(BASE + '/gitbench?repo=' + encodeURIComponent(key));
  await p.waitForSelector('#gb-root [data-row]').catch(async (e) => { await shot(p, name + '-fail'); throw new Error(await p.locator('#gb-root').innerHTML().catch(() => p.url())); });
  return p;
}
const shot = async (p, n) => { if (SHOTS) await p.screenshot({ path: SHOTS + '/' + n + '.png' }); };
const text = (p, sel) => p.locator('#gb-root ' + sel).first().innerText();
const count = (p, sel) => p.locator(sel).count();
const wide = (p) => p.evaluate(() => document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth);

/* 서버가 w1 의 목록을 아직 재는 중에 연 링크 — 딴 저장소로 가지 않고 기다린다 */
const e = await (await b.newContext({ viewport: { width: 1280, height: 860 } })).newPage();
let early = 2;
await e.route('**/gitbench/api/repos', async (r) => {
  const a = await r.fetch(), rows = await a.json();
  await r.fulfill({ response: a, json: early-- > 0 ? rows.filter((x) => x.key !== 'w:solo@w1').map((x) => (x.pc === 'w1' ? { ...x, wait: true } : x)) : rows });
});
await e.goto(BASE + '/gitbench?repo=' + encodeURIComponent('w:solo@w1'));
await e.waitForSelector('#gb-root .gb-busy'); out.early = [await e.locator('#gb-root .gb-busy').first().innerText(), new URL(e.url()).searchParams.get('repo')];
await shot(e, 'desk-early');
await e.waitForSelector('#gb-root [data-commit]'); out.early.push(new URL(e.url()).searchParams.get('repo'), await e.locator('#gb-root select').first().inputValue());
await e.context().close();

const d = await open('desk', { viewport: { width: 1280, height: 860 } }, 'r:edge@w1');
await d.waitForSelector('#gb-root [data-commit]');
await d.waitForFunction(() => document.querySelector('#gb-root option[value="w:solo@w1"]'));
out.desk = { subj: await text(d, '[data-commit] .gb-ell'), note: await count(d, '#gb-root .gb-notice'), writes: await count(d, WRITES), mark: await text(d, '.gb-bar .pc-n'),
  groups: await d.$$eval('#gb-root optgroup', (gs) => gs.map((g) => [g.label, [...g.querySelectorAll('option')].map((o) => o.textContent)])), wide: await wide(d) };
await shot(d, 'desk');
await d.evaluate(() => document.documentElement.classList.add('hkon'));
await d.locator('#gb-root [data-row="HEAD"]').focus();
await d.keyboard.press('p');
await d.waitForFunction(() => /둘째 커밋/.test(document.querySelector('#gb-root [role=dialog]')?.innerText || ''));
out.push = await d.locator('#gb-root [role=dialog]').innerText();
await shot(d, 'desk-push');
await d.keyboard.press('Escape');
await d.locator('#gb-root [data-row="refs/heads/feat"]').click({ button: 'right' });
out.menu = await d.locator('#gb-root .gb-menu').innerText();
await d.keyboard.press('Escape');
await d.selectOption('#gb-root select', 'r:edge');
await d.waitForFunction(() => /hub/.test(document.querySelector('#gb-root [data-commit]')?.innerText || ''));
out.hub = { writes: await count(d, WRITES), note: await count(d, '#gb-root .gb-notice'), mark: await count(d, '#gb-root .gb-bar .pc-n') };
await shot(d, 'desk-hub');

const ph = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
const m = await open('phone', ph, 'r:edge@w1');
out.phone = { note: await count(m, '#gb-root .gb-notice'), writes: await count(m, WRITES), mark: await text(m, '.gb-mrepo .pc-n'), wide: await wide(m) };
await shot(m, 'phone');
await m.tap('#gb-root [data-act="repos"]');
out.sheet = await m.locator('#gb-root [role=dialog]').innerText();
await shot(m, 'phone-repos');
await m.tap('#gb-root [data-act="pickrepo"][data-id="r:edge@w1"]');
await m.tap('#gb-root [data-row="refs/heads/feat"]');
await m.waitForSelector('#gb-root [data-commit]');
await m.tap('#gb-root [data-act="rowmore"]');
out.rowsheet = await m.locator('#gb-root [role=dialog]').innerText();

console.log('CUT'); await lines.next();
for (const [n, how] of [['cut-desk', { viewport: { width: 1280, height: 860 } }], ['cut-phone', ph]]) {
  const ctx = await b.newContext(how), p = await ctx.newPage();
  p.on('pageerror', (e) => errs.push(n + ': ' + e.message));
  await p.goto(BASE + '/gitbench?repo=' + encodeURIComponent('r:edge@w1'));
  await p.waitForSelector('#gb-root .gb-empty');
  await p.waitForFunction(() => /닿지 않는다/.test(document.querySelector('#gb-root .gb-notice')?.innerText || ''));
  out[n] = { all: await p.locator('#gb-root').innerText(), note: await text(p, '.gb-notice'), wide: await wide(p), writes: await count(p, WRITES) };
  if (n === 'cut-desk') {
    await p.evaluate(() => document.documentElement.classList.add('hkon'));
    out.keys = {};
    for (const k of ['f', 'l', 'p', 'm', 'u']) {
      await p.keyboard.press(k);
      out.keys[k] = [await text(p, '.gb-stline'), await count(p, '#gb-root [role=dialog]')];
    }
  }
  await shot(p, n);
}
await b.close();
console.log(JSON.stringify({ out, errs }));
"""


@needs_browser
def test_the_screen_of_a_worker_repository(hub, tmp_path):  # noqa: F811
    w = hub("w1")
    hub("w2")
    settled("w1"), settled("w2")
    f = tmp_path / "far.mjs"
    f.write_text(_JS.replace("__PW__", pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as con:
        p = subprocess.Popen([shutil.which("node"), str(f), con.base, os.environ.get("GB_SHOTS", "")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        try:
            first = p.stdout.readline()
            if first == "CUT\n":
                w.stop()
                import wtread
                wtread._behind.clear()
            said, err = p.communicate("끊었다\n", timeout=120)
        finally:
            p.kill()
    assert first == "CUT\n" and p.returncode == 0, err[-3000:]
    got = json.loads(said)
    out = got["out"]
    assert got["errs"] == []
    assert out["early"] == [out["early"][0], "w:solo@w1", "w:solo@w1", "w:solo@w1"] and "w1 의 저장소 목록 읽는 중" in out["early"][0], out["early"]
    desk = out["desk"]
    assert desk["subj"] == "w1 둘째 커밋" and desk["note"] == 0 and desk["writes"] >= 5 and desk["mark"] == "w1" and desk["wide"] == 0
    assert desk["groups"] == [["등록 저장소", ["edge"]], ["w1", ["edge", "solo"]], ["w2", ["edge", "solo"]]]
    assert all("닿지 않는다" in line and dialogs == 0 for line, dialogs in out["keys"].values()), out["keys"]
    assert "w1 둘째 커밋" in out["push"]
    assert all(x in out["menu"] for x in ("비교", "머지", "push")) and "지우기" not in out["menu"]          # 등록 저장소다
    assert out["hub"]["writes"] >= 5 and out["hub"]["note"] == out["hub"]["mark"] == 0
    assert out["phone"]["note"] == 0 and out["phone"]["writes"] >= 3 and out["phone"]["mark"] == "w1" and out["phone"]["wide"] == 0
    assert out["sheet"].count("edge") >= 3 and "w1" in out["sheet"] and "w2" in out["sheet"]
    assert all(x in out["rowsheet"] for x in ("즐겨찾기", "push", "머지"))
    for n in ("cut-desk", "cut-phone"):
        assert "닿지 않는다" in out[n]["note"] and "커밋이 아직 없다" not in out[n]["all"] and "detached" not in out[n]["all"] and \
            "가져온 적" not in out[n]["all"] and out[n]["wide"] == out[n]["writes"] == 0
        assert "읽지 못했다" in out[n]["all"]
        assert out[n]["all"].count("닿지 않는다") == 1, out[n]["all"]          # 까닭은 위의 한 줄에만 선다


def test_the_name_mark_is_the_one_of_the_other_screens():
    with open(os.path.join(os.path.dirname(_HERE), "web", "gitbench.js"), encoding="utf-8") as f:
        assert "el.className = 'pc-n'" in f.read() and pcmark.label("w1") == '<span class="pc-n">w1</span>'
