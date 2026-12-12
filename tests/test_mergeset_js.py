"""설정 화면 머지 큐 카드의 손맛(이슈 #20168 Task 5) — 데스크톱 펼침·Esc, 스위치 유예 공유, 폰 상세 시트, `#merge-<키>` 초점.

진짜 콘솔 라우트(`LiveConsole`)와 시험 DB 위에서 브라우저로 `web/swipe.js`·`web/batch.js`·`web/mergeset.js` 를 함께 돌린다.
서버 값은 화면 밖에서 따로 받은 `/settings` 글로 읽는다 — 보이는 스위치와 서버 값이 같은지가 물음이다(Review Focus 4).
"""
import json
import os
import shutil
import subprocess

import pytest

import tracker
from helpers import LiveConsole, mark_catalog_registered, no_sessions
from test_batch_js_2310 import PW, needs_browser
from test_merge_settings import _job, _repo

MANI = """schema = 1
[repo]
base = "develop"
[gate]
cmd = ["bin/t"]
[[jobs]]
key = "pre"
name = "미리 돌리기"
action = "command"
run = ["x"]
when = [{ at = "06:20" }]
[[jobs]]
key = "two"
name = "둘째 작업"
action = "command"
run = ["x"]
when = [{ at = "09:00" }]
"""


@pytest.fixture
def world(tmp_path, monkeypatch):
    import console
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    no_sessions(monkeypatch)
    c = tracker.connect()
    mark_catalog_registered(c)
    _repo(c, "rk", text=MANI)
    ids = {"a": _job(c, "repo.rk.pre", repo="rk", at="06:20"), "b": _job(c, "repo.rk.two", repo="rk", at="09:00")}
    c.execute("UPDATE batch_job SET name=? WHERE id=?", ("미리 돌리기", ids["a"]))
    c.execute("UPDATE batch_job SET name=? WHERE id=?", ("둘째 작업", ids["b"]))
    c.commit()
    c.close()
    return ids


_HEAD = r"""
import { chromium } from '__PW__';
const BASE = process.argv[2], ID = JSON.parse(process.argv[3]), out = {};
const DESK = { viewport: { width: 1280, height: 900 } };
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 };
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(f){ for (let i = 0; i < 100; i++) { if (await f()) return true; await wait(30); } return false; }
async function srv(id){ const h = await (await fetch(BASE + '/settings')).text(); return /aria-checked="true"/.test(h.split(`/batch/${id}/toggle"`)[1].split('</form>')[0]); }
async function open(opts, path){
  const ctx = await b.newContext(opts), page = await ctx.newPage(), posts = [];
  page.on('request', (r) => { if (r.method() === 'POST' && /\/toggle$/.test(r.url())) posts.push([+r.url().split('/').at(-2), new URLSearchParams(r.postData()).get('on')]); });
  page.on('pageerror', (e) => { out.error = String(e); });
  await page.clock.install();
  await page.goto(BASE + (path || '/settings'));
  await page.clock.runFor(300);
  return { ctx, page, posts };
}
const R = (id) => `.mq-job[data-job="${id}"]`, SW = (id) => `${R(id)} [data-bt-sw]`;
const off = (page, id) => page.evaluate((id) => [...document.querySelectorAll(`form[action$="/batch/${id}/toggle"]`)].map((f) =>
  [f.querySelector('[data-bt-sw]').getAttribute('aria-checked'), f.closest('[data-job]').classList.contains('off')].join()).join(' | '), id);
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.nx-toast span'); return t ? t.textContent : null; });
const act = (page) => page.evaluate(() => { const a = document.activeElement; return a.id || a.getAttribute('data-bt-sw') !== null && 'sw' || a.tagName; });
try {
"""
_TAIL = r"""
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _drive(ids, tmp_path, js):
    f = tmp_path / "t.mjs"
    f.write_text((_HEAD + js + _TAIL).replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    with LiveConsole() as con:
        p = subprocess.run([shutil.which("node"), str(f), con.base, json.dumps(ids)], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert "error" not in got, got["error"]
    return got


def _on(jid):
    c = tracker.connect()
    try:
        return bool(tracker.batch_job(c, jid)["enabled"])
    finally:
        c.close()


@needs_browser
def test_desktop_row_unfolds_to_the_switch_and_esc_folds_back(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const a = ID.a, x = ID.b, { page, posts } = await open(DESK);
      out.blk = await page.evaluate(() => [...document.querySelectorAll('.mset details.blk')].map((d) => d.open));
      await page.click(`${R(a)} summary`); await page.clock.runFor(100);
      out.open = [await page.evaluate((s) => document.querySelector(s + '>details').open, R(a)), await act(page)];
      await page.keyboard.press('Space'); await page.clock.runFor(100);
      out.off = [await off(page, a), await toast(page), posts.length, await srv(a)];
      await page.click('.nx-toast button'); await page.clock.runFor(11000); await wait(100);
      out.undone = [await off(page, a), posts.length, await srv(a)];
      await page.click(`${R(x)} summary`); await page.clock.runFor(100);         // 같은 이름 — 앞 행은 브라우저가 닫는다
      out.one = await page.evaluate(() => document.querySelectorAll('.mq-job>details[open]').length);
      await page.keyboard.press('Escape'); await page.clock.runFor(50);
      out.esc = [await page.evaluate(() => document.querySelectorAll('.mq-job>details[open]').length),
                 await page.evaluate((s) => document.activeElement === document.querySelector(s + ' summary'), R(x))];
      out.over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    """)
    assert got["blk"] == [True, True]
    assert got["open"] == [True, "sw"]
    assert got["off"] == ["false,true", "미리 돌리기 끔 — 10초 뒤에 보낸다. 화면을 떠나면 바로 보낸다", 0, True]
    assert got["undone"] == ["true,false", 0, True]
    assert got["one"] == 1 and got["esc"] == [0, True] and got["over"] <= 0
    assert _on(world["a"]) is True


@needs_browser
def test_reload_right_after_the_switch_shows_the_server_value(world, tmp_path):   # Review Focus 4
    got = _drive(world, tmp_path, r"""
      const a = ID.a;
      out.reload = [];
      for (let i = 0; i < 4; i++) {
        const { ctx, page } = await open(DESK), was = await srv(a);
        await page.click(`${R(a)} summary`); await page.clock.runFor(50);
        await page.click(SW(a)); await page.clock.runFor(50);
        await page.reload(); await page.clock.runFor(400); await wait(300);
        const now = await srv(a);
        out.reload.push([now === !was, await off(page, a) === (now ? 'true,false' : 'false,true')].join());
        await ctx.close();
      }
    """)
    assert got["reload"] == ["true,true"] * 4


@needs_browser
def test_phone_row_opens_the_sheet_and_saves_from_it(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const a = ID.a, { page, posts } = await open(PHONE), S = '.sheet.sdet.on';
      out.blk = await page.evaluate(() => [...document.querySelectorAll('.mset details.blk')].map((d) => d.open));
      out.over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      await page.tap(`${R(a)} summary`); await page.clock.runFor(500); await wait(400);
      out.opened = await page.evaluate(([s, r]) => [document.querySelector(s + ' .sd-t').textContent, document.querySelector(r + '>details').open,
        document.querySelectorAll(s + ' .mq-ed').length], [S, R(a)]);
      out.small = await page.evaluate((s) => [...document.querySelectorAll(s + ' .mq-ed :is(button,summary,select,input[type=time])')]
        .filter((e) => e.checkVisibility() && e.getBoundingClientRect().height < 44).map((e) => e.outerHTML.slice(0, 80)), S);
      await page.tap(`${S} [data-bt-sw]`); await page.clock.runFor(100);
      out.off = [await off(page, a), await toast(page), posts.length];
      await page.tap('.nx-toast button'); await page.clock.runFor(100);
      out.undo = await off(page, a);
      await page.fill(`${S} input[type=time] >> nth=0`, '06:40');
      out.dirty = await page.locator('.sheet [data-dirty]').count();
      await page.tap(`${S} button:text("시각 저장")`); await page.waitForURL('**/settings?saved=*');
      out.url = new URL(page.url()).hash;
      out.saved = (await page.innerText('#merge-rk .bt-note')).replace(/\s+/g, ' ');
    """)
    assert got["blk"] == [False, False] and got["over"] <= 0
    assert got["opened"] == ["미리 돌리기", False, 1] and got["small"] == []
    assert got["off"][0] == "false,true | false,true" and got["off"][1].startswith("미리 돌리기 끔 — ") and got["off"][2] == 0
    assert got["undo"] == "true,false | true,false" and got["dirty"] == 1
    assert got["url"] == "#merge-rk" and "저장했다" in got["saved"] and "미리 돌리기" in got["saved"]
    c = tracker.connect()
    assert [s["at"] for s in tracker.batch_schedules(c) if s["job_id"] == world["a"]] == ["06:40"]


@needs_browser
def test_card_address_lands_focus_on_the_card(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const { page } = await open(DESK, '/settings#merge-rk');
      out.focus = await act(page);
      await page.evaluate(() => { document.activeElement.blur(); location.hash = '#merge-rk'; location.hash = ''; location.hash = '#merge-rk'; });
      await page.clock.runFor(50);
      out.again = await act(page);
    """)
    assert got == {"focus": "merge-rk", "again": "merge-rk"}


@needs_browser
def test_card_row_looks_like_the_mockup_on_desk_and_phone(world, tmp_path):
    """화면 결함(리뷰 화면 확인) — 숨은 상태 글은 안 보이고, 스위치 글은 스위치 옆에 서고(셸 검색 창의 `.sw` 가 새어 세로로 쌓이던
    것), 「빼기」는 체크 상자 없는 글 단추이되 누르면 골라지고, 「시각 저장」은 데스크톱에서도 채운 단추이고, 폰 카드 머리 글은
    토막 사이에서만 꺾인다."""
    got = _drive(world, tmp_path, r"""
      const look = (root) => {
        const sw = root.querySelector('[data-bt-sw]'), k = sw.querySelector('.knob').getBoundingClientRect(), s = sw.getBoundingClientRect();
        const save = root.querySelector('.ed-acts [type=submit]'), probe = document.createElement('i');
        probe.style.color = 'var(--accent)'; root.appendChild(probe);
        const accent = getComputedStyle(probe).color; probe.remove();
        const del = root.querySelector('.t-del'), box = del.querySelector('input').getBoundingClientRect();
        return [getComputedStyle(sw).flexDirection, s.height < 64 && Math.abs((k.top + k.bottom) / 2 - (s.top + s.bottom) / 2) < 2,
                getComputedStyle(save).backgroundColor === accent, box.width <= 1 && box.height <= 1, del.innerText.trim()];
      };
      const vh = (sel) => document.querySelectorAll(sel).length > 0 && [...document.querySelectorAll(sel)].every((e) => {
        const r = e.getBoundingClientRect(); return r.width <= 1 && r.height <= 1; });
      const a = ID.a;
      const d = await open(DESK);
      await d.page.click(`${R(a)} summary`); await d.page.clock.runFor(100);
      out.desk = await d.page.evaluate(`(${look})(document.querySelector('${R(a)} .mq-ed'))`);
      out.deskVh = await d.page.evaluate(`(${vh})('.mset .jic .vh')`);
      await d.page.click(`${R(a)} .t-del`);
      out.picked = await d.page.evaluate((r) => { const l = document.querySelector(r + ' .t-del');
        return [l.querySelector('input').checked, getComputedStyle(l).color !== getComputedStyle(l.parentElement).color]; }, R(a));
      await d.ctx.close();
      const p = await open(PHONE);
      out.meta = await p.page.evaluate(() => [...document.querySelectorAll('#merge-rk .rc-meta .mi')].map((m) => m.getClientRects().length));
      out.metaOver = await p.page.evaluate(() => { const m = document.querySelector('#merge-rk .rc-meta'); return m.scrollWidth - m.clientWidth; });
      await p.page.tap(`${R(a)} summary`); await p.page.clock.runFor(500); await wait(400);
      out.phone = await p.page.evaluate(`(${look})(document.querySelector('.sheet.sdet.on .mq-ed'))`);
      out.phoneVh = await p.page.evaluate(`(${vh})('.sheet.sdet.on .vh')`);
    """)
    assert got["desk"] == ["row", True, True, True, "빼기"] and got["deskVh"] is True
    assert got["picked"] == [True, True]
    assert got["meta"] and all(n == 1 for n in got["meta"]) and got["metaOver"] <= 0
    assert got["phone"] == ["row", True, True, True, "빼기"] and got["phoneVh"] is True


@needs_browser
def test_broken_hash_does_not_stop_the_card_landing(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const { page } = await open(DESK, '/settings#merge-%E0%A4%A');
      await page.evaluate(() => { location.hash = '#merge-rk'; });
      await page.clock.runFor(50);
      out.focus = await act(page);
    """)
    assert got == {"focus": "merge-rk"}
