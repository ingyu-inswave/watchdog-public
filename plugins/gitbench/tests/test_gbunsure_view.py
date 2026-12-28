"""「됐는지 모른다」의 Git 화면(이슈 #20676 판 5) — 답을 잃은 쓰기가 데스크톱(1280)과 폰(390)에서 무엇으로 서고, 「다시 보기」가 무엇을 하나를 브라우저로 잰다.

그 PC 는 진짜 `errand.py serve` 다(`test_gbfar_write.Writer`). 브라우저가 `DO <일>` 을 말하면 이쪽이 다리를 끊고 잇는다.
Playwright·node 가 없으면 건너뛴다. `GB_SHOTS=<폴더>` 를 주면 장면을 그림으로 남긴다."""
import json
import os
import shutil
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [_HERE, os.path.dirname(_HERE), os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))]
from gbfixture import _isolated_gbstore  # noqa: E402,F401
from test_gbfar import hub, settled  # noqa: E402,F401
from test_gbfar_write import _halfway, _older, w  # noqa: E402,F401

import config  # noqa: E402
import gbfar  # noqa: E402
from helpers import LiveConsole, pw_stage_off  # noqa: E402
from test_decpanel_js import PW, needs_browser  # noqa: E402

_JS = r"""
import { chromium } from '__PW__';
import readline from 'node:readline';
const BASE = process.argv[2], SHOTS = process.argv[3], out = {}, errs = [];
const lines = readline.createInterface({ input: process.stdin })[Symbol.asyncIterator]();
const say = async (what) => { console.log('DO ' + what); await lines.next(); };
const b = await chromium.launch();
const WRITES = ['fetch', 'pull', 'push', 'merge', 'upd', 'selmode', 'rowdel', 'selbehind'].map((a) => '#gb-root [data-act="' + a + '"]').join(',');
const DLG = '#gb-root [role=dialog]', BAR = '#gb-root .gb-unsure';
const shot = async (p, n) => { if (SHOTS) await p.screenshot({ path: SHOTS + '/' + n + '.png' }); };
const wide = (p) => p.evaluate(() => document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth);
const count = (p, sel) => p.locator(sel).count();
const dlg = (p, re) => p.waitForFunction((s) => new RegExp(s).test(document.querySelector('#gb-root [role=dialog]')?.innerText || ''), re)
  .then(() => p.locator(DLG).innerText()).catch(async (e) => { throw new Error(re + ' ← ' + await p.locator('#gb-root').innerText()); });
// 찾기와 재기를 화면 안에서 한 번에 한다 — `$$eval` 은 둘 사이에 다시 그려지면 떨어져 나간 옛 단추(높이 0)를 잰다(이슈 #20761)
const small = (p, sel) => p.evaluate((s) => [...document.querySelectorAll(s)].filter((x) => Math.round(x.getBoundingClientRect().height) < 44).length, sel);
const acts = (p) => p.$$eval(DLG + ' .gb-df button', (bs) => bs.map((x) => x.innerText.trim()));
async function open(name, how, key) {
  const ctx = await b.newContext(how), p = await ctx.newPage();
  p.on('pageerror', (e) => errs.push(name + ': ' + e.message));
  await p.goto(BASE + '/gitbench?repo=' + encodeURIComponent(key));
  await p.waitForSelector('#gb-root [data-row="refs/heads/main"]');
  await p.evaluate(() => document.documentElement.classList.add('hkon'));
  return p;
}
const again = async (p) => { await p.reload(); await p.waitForSelector('#gb-root [data-row="HEAD"]'); await p.evaluate(() => document.documentElement.classList.add('hkon')); };
const KEY = 'w:solo@w1';

// 데스크톱 — 답을 잃은 지우기
const d = await open('desk', { viewport: { width: 1280, height: 860 } }, KEY);
out.before = { bar: await count(d, BAR), writes: await count(d, WRITES) };
const del = async (p) => { await p.locator('#gb-root [data-row="refs/heads/old"]').click({ button: 'right' }); await p.click('#gb-root [data-act="rowdel"]');
  await p.click('#gb-root [data-act="run"]:not([disabled])'); };
await say('answer');
await del(d);
out.lost = { text: await dlg(d, '됐는지 모른다'), acts: await acts(d), wide: await wide(d) };
await shot(d, 'desk-unsure');
await d.keyboard.press('Control+Enter');
await d.click(DLG + ' [data-fk="dlgok"]');
await d.waitForSelector(BAR);
out.bar = { text: await d.locator(BAR).innerText(), writes: await count(d, WRITES), wide: await wide(d) };
await d.click('#gb-root [data-row="g:deleted"]');
out.rec = await d.locator('#gb-root [data-row="del:old"]').innerText();
await shot(d, 'desk-bar');
await d.keyboard.press('f');
out.key = [await d.locator('#gb-root .gb-stline').innerText(), await count(d, DLG)];
await d.click('#gb-root [data-row="del:old"]');
out.recDlg = await dlg(d, '됐는지 모른다');
await d.keyboard.press('Escape');
await again(d);                                                  // 화면을 다시 열어도 선다
await d.waitForSelector(BAR);
out.reopened = await count(d, WRITES);
await say('');
await d.click(BAR + ' [data-act="look"]');
await d.waitForSelector('.gb-toast');
out.known = { toast: await d.locator('.gb-toast').innerText(), bar: await count(d, BAR), dlg: await count(d, DLG) };
await d.waitForFunction((s) => document.querySelectorAll(s).length >= 5, WRITES);
await shot(d, 'desk-known');

// 폰 — 안 나간 되살리기, 닿지 않는 PC
const ph = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
const m = await open('phone', ph, KEY);
await m.waitForSelector('#gb-root [data-row="g:deleted"]');
await m.tap('#gb-root [data-row="g:deleted"]');
await say('sent');
await m.tap('#gb-root [data-row="del:old"]');
await m.tap('#gb-root [data-act="run"]:not([disabled])');
out.phone = { text: await dlg(m, '됐는지 모른다'), acts: await acts(m), wide: await wide(m),
  small: await small(m, DLG + ' .gb-df button') };
await shot(m, 'phone-unsure');
await say('stop');
await m.tap(DLG + ' [data-act="look"]');
out.away = { text: await dlg(m, '아직 못 가렸다'), acts: await acts(m) };
await shot(m, 'phone-away');
await m.tap(DLG + ' [data-fk="dlgok"]');
await m.waitForSelector(BAR);
out.phoneBar = { text: await m.locator(BAR).innerText(), writes: await count(m, WRITES), wide: await wide(m),
  small: await small(m, BAR + ' button') };
await shot(m, 'phone-bar');
await say('start');
await m.tap(BAR + ' [data-act="look"]');
out.undone = { text: await dlg(m, '안 했다'), acts: await acts(m) };
await shot(m, 'phone-undone');
await m.tap(DLG + ' [data-fk="dlgok"]');
out.undoneBar = await count(m, BAR);

// 데스크톱 — 하다가 멈춘 push. 이 답이 마지막이라 글이 서 있어야 한다
await say('answer');
await again(d);
await d.waitForSelector('#gb-root [data-act="push"]');
await d.locator('#gb-root [data-row="HEAD"]').focus();
await d.keyboard.press('p');
await d.click('#gb-root [data-act="run"]:not([disabled])');
await dlg(d, '됐는지 모른다');
await say('running');
await d.click(DLG + ' [data-act="look"]');
out.running = { text: await dlg(d, '아직'), acts: await acts(d) };
await say('halfway');
await d.click(DLG + ' [data-act="look"]');
out.end = { text: await dlg(d, '알 길이 없다'), acts: await acts(d) };
await shot(d, 'desk-lost');
await d.click(DLG + ' [data-fk="dlgok"]');
out.endBar = { text: await d.locator(BAR).innerText(), writes: await count(d, WRITES) };
await shot(d, 'desk-lost-bar');
await d.click(BAR + ' [data-act="unlost"]');
out.endGone = await count(d, BAR);

// 끊긴 것을 모르고 누른 가져오기 — 안 나갔으니 「안 했다」다
await say('stop');
await d.click('#gb-root [data-act="fetch"]');
out.notSent = await dlg(d, '가져오기');
await shot(d, 'desk-notsent');
await d.click(DLG + ' [data-fk="dlgx"]');
await say('start');

// 다른 창이 먼저 가린 것
await say('sent');
await again(d);
await d.click('#gb-root [data-act="fetch"]');
await dlg(d, '됐는지 모른다');
await say('settle');
await d.click(DLG + ' [data-act="look"]');
await d.waitForFunction((s) => !document.querySelector(s), DLG);
out.gone = [await d.locator('#gb-root .gb-stline').innerText(), await count(d, BAR)];

// 다른 창의 쓰기가 끝나기를 묻다가 한 번 못 읽었다
let polls = 0;
const busy = { id: 'f'.repeat(32), act: 'fetch', say: '가져오기', at: '2026-12-26T00:00:00', form: {}, hint: '', running: true };
await d.route(/\/unsure$/, (r) => { polls += 1; return r.fulfill(polls === 2 ? { status: 503, json: { error: '끊겼다' } } : { json: { unsure: polls === 1 ? busy : null } }); });
await again(d);
await d.waitForFunction(() => /끝났다/.test(document.querySelector('#gb-root .gb-stline')?.innerText || ''), null, { timeout: 15000 });
out.polled = [polls, await count(d, BAR)];
await d.unroute(/\/unsure$/);

// 이 PC 의 저장소에는 아무것도 없다
const asked = [];
d.on('request', (r) => { if (/unsure|look/.test(r.url())) asked.push(r.url()); });
await d.selectOption('#gb-root select', 'r:edge');
await d.waitForFunction(() => /hub/.test(document.querySelector('#gb-root [data-commit]')?.innerText || ''));
out.hub = { asked: asked.length, bar: await count(d, BAR), writes: await count(d, WRITES) };
await b.close();
console.log(JSON.stringify({ out, errs }));
"""


@needs_browser
def test_a_write_whose_answer_was_lost_on_the_screen(w, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(w.hub_edge))
    settled()
    f = tmp_path / "unsure.mjs"
    f.write_text(_JS.replace("__PW__", pw_stage_off(PW)), encoding="utf-8")
    key, did = "w:solo@w1", []

    def obey(what):
        if what == "stop":
            w.stop()
        elif what == "start":
            w.cut = ""
            did.extend(w.did())                                 # 다시 띄우면 비운다
            w.start()
        elif what == "running":
            _halfway(w)
        elif what == "halfway":
            _older(monkeypatch, gbfar.START_SEC + 1)
        elif what == "settle":
            w.cut = ""
            gbfar.look(w.name, key, gbfar.gbstore.asked(key)["id"])
        else:
            w.cut = what
    with LiveConsole() as con, open(tmp_path / "err", "w+") as err:
        p = subprocess.Popen([shutil.which("node"), str(f), con.base, os.environ.get("GB_SHOTS", "")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=err, text=True)
        last = ""
        try:
            for last in p.stdout:
                if not last.startswith("DO "):
                    break
                obey(last[3:].strip())
                p.stdin.write("했다\n")
                p.stdin.flush()
            p.stdin.close()
            p.wait(30)
        finally:
            p.kill()
        err.seek(0)
        assert p.returncode == 0, err.read()[-3000:]
    got = json.loads(last)
    out = got["out"]
    assert got["errs"] == []
    assert out["before"]["bar"] == 0 and out["before"]["writes"] >= 5
    for one in (out["lost"], out["phone"]):                     # 다시 하는 단추가 없다
        assert one["acts"] == ["닫기", "다시 보기"] and one["wide"] == 0
        assert all(x in one["text"] for x in ("w1", "old", "다시 보기", "저절로")), one["text"]
    assert (out["phone"]["small"], out["phoneBar"]["small"]) == (0, 0)
    assert "브랜치 지우기" in out["bar"]["text"] and "됐는지 모른다" in out["bar"]["text"] and out["bar"]["writes"] == out["bar"]["wide"] == 0
    assert "됐는지 모른다" in out["rec"] and "브랜치 지우기" in out["recDlg"]
    assert "됐는지 모른다" in out["key"][0] and out["key"][1] == 0 and out["reopened"] == 0
    assert "old 지움" in out["known"]["toast"] and "되살리기" in out["known"]["toast"] and out["known"]["bar"] == out["known"]["dlg"] == 0
    assert "닿지 않는다" in out["away"]["text"] and "됐는지 모른다" in out["away"]["text"] and out["away"]["acts"] == ["닫기", "다시 보기"]
    assert "되살리기" in out["phoneBar"]["text"] and out["phoneBar"]["writes"] == out["phoneBar"]["wide"] == 0
    assert out["undone"]["acts"] == ["닫기"] and "되살리기" in out["undone"]["text"] and out["undoneBar"] == 0
    assert out["running"]["acts"] == ["닫기", "다시 보기"] and "하는 중" in out["running"]["text"]
    assert out["end"]["acts"] == ["닫기"] and "원격 브랜치" in out["end"]["text"]
    assert "원격 브랜치" in out["endBar"]["text"] and out["endBar"]["writes"] >= 5 and out["endGone"] == 0
    assert "가져오기 안 함" in out["notSent"] and "모른다" not in out["notSent"] and "닿지 않는다" in out["notSent"] and \
        "이어진 뒤" in out["notSent"]
    assert "이미 가려졌다" in out["gone"][0] and out["gone"][1] == 0
    assert out["polled"] == [3, 0]
    assert out["hub"] == {"asked": 0, "bar": 0, "writes": out["hub"]["writes"]} and out["hub"]["writes"] >= 5
    assert did + w.did() == ["delete-branch", "restore-branch", "push", "fetch"]
