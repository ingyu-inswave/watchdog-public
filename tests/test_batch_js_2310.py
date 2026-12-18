"""배치 화면의 손맛(이슈 #2310 판 2 Task 2) — 스위치 10초 유예, 폰 아래 판, 접힌 묶음까지 거르기.

진짜 콘솔 라우트(`LiveConsole`)와 시험 DB 위에서 브라우저로 `web/batch.js`·`web/swipe.js`·`web/listfind.js` 를 함께 돌린다.
서버 값은 화면 밖에서 따로 받은 `/batch` 글로 읽는다 — 마지막에 보이는 스위치와 서버 값이 같은지가 이 시험의 물음이다.
"""
import json
import os
import shutil
import subprocess

import pytest

import batch
import tracker
import ui
import helpers  # noqa: E402
from helpers import LiveConsole, mark_catalog_registered, no_sessions
from test_batch_page_2310 import F, GOOD, NOW, _add
from test_batch_places import cat  # noqa: F401 — 자리 판 시험의 가짜 카탈로그(픽스처)

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
needs_browser = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")


@pytest.fixture
def world(tmp_path, monkeypatch):
    """켠 잡 열둘(9장 뒤 셋은 접힌다), 회복 하나, 오래전에 끈 잡 둘(접힌다)."""
    import console
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(tracker, "_now", lambda: NOW)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    no_sessions(monkeypatch)
    c = tracker.connect()
    mark_catalog_registered(c)
    ids = {"회복": _add(c, "회복한 push", runs=[(F, 0, "종료 1"), GOOD])}
    for i in range(1, 13):
        ids[f"켬{i}"] = _add(c, f"켠 잡 {i:02d}" + (" push" if i == 12 else ""), runs=[GOOD])
    ids["끔1"], ids["끔2"] = _add(c, "끈 잡 push", on=False), _add(c, "끈 잡 나", on=False)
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
/* 서버 값 — 화면과 따로 받은 쪽에서 읽는다 */
async function srv(id){ const h = await (await fetch(BASE + '/batch')).text(); return /aria-checked="true"/.test(h.split(`/batch/${id}/toggle"`)[1].split('</form>')[0]); }
async function open(opts, path){
  const ctx = await b.newContext(opts), page = await ctx.newPage(), posts = [];
  page.on('request', (r) => { if (r.method() === 'POST' && /\/toggle$/.test(r.url())) posts.push([+r.url().split('/').at(-2), new URLSearchParams(r.postData()).get('on')]); });
  page.on('pageerror', (e) => { out.error = String(e); });
  await page.clock.install();
  await page.goto(BASE + (path || '/batch'));
  await page.clock.runFor(300);
  return { ctx, page, posts };
}
const T = (id) => `.bt[data-job="${id}"]`, SW = (id) => `${T(id)} [data-bt-sw]`;
/* 한 잡이 화면에서 말하는 것 — 스위치, 숨은 값, 펼친 칸과 타일의 꺼짐 표식. 타일과 시트 속 복제가 모두 같은 말이어야 한다 */
const say = (page, id) => page.evaluate((id) => [...new Set([...document.querySelectorAll(`form[action$="/batch/${id}/toggle"]`)].map((f) => {
  const own = f.closest('[data-job]');
  return [f.querySelector('[data-bt-sw]').getAttribute('aria-checked'), f.querySelector('[name=on]').value, own.classList.contains('off'),
          document.querySelector(`.bt[data-job="${id}"]`).classList.contains('off')].join(); }))].join(' | '), id);
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.nx-toast span'); return t ? t.textContent : null; });
const ON = 'true,0,false,false', OFF = 'false,1,true,true';
const unfold = async (page, id) => { await page.click(`${T(id)} summary >> nth=0`); await page.clock.runFor(50); };
try {
"""
_TAIL = r"""
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _drive(ids, tmp_path, js):
    f = tmp_path / "t.mjs"
    f.write_text((_HEAD + js + _TAIL).replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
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


# ── 스위치 유예 ───────────────────────────────────────────────────────────

@needs_browser
def test_switch_waits_ten_seconds_and_can_be_undone(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const a = ID['켬1'], { page, posts } = await open(DESK);
      await unfold(page, a);
      const spot = () => page.evaluate((s) => { const t = document.querySelector(s); return [...t.parentElement.children].indexOf(t); }, T(a)), was = await spot();
      await page.click(SW(a)); await page.clock.runFor(100);
      out.off = [await say(page, a) === OFF, await toast(page), posts.length, await srv(a)];
      out.words = await page.evaluate((s) => [...document.querySelectorAll(s + ' .bt-st, ' + s + ' .bt-vals dd')].map((e) => e.innerText), T(a));
      out.stay = await spot() === was;
      await page.click('.nx-toast button'); await page.clock.runFor(100);
      // 토스트는 빠지는 움직임(esqFeel.leave, 이슈 #20186) 끝에 걷힌다 — Motion 은 opacity 를 문서 시계(WAAPI)로, y 를 rAF 로 돌려
      // 가짜 시계와 진짜 시간을 함께 조금씩 지나며 걷히기를 기다린다(2초 상한)
      for (let i = 0; i < 40 && await toast(page); i++) { await page.clock.runFor(50); await wait(50); }
      out.undo = [await say(page, a) === ON, await toast(page)];
      await page.clock.runFor(11000); await wait(100);
      out.undone = [posts.length, await srv(a)];
      await page.click(SW(a)); await page.clock.runFor(9000);
      out.nine = [await toast(page), posts.length];
      await page.clock.runFor(1500);
      out.sent = [await until(async () => !(await srv(a))), await say(page, a) === OFF, posts];
    """)
    text = "켠 잡 01 끔 — {}초 뒤에 보낸다. 화면을 떠나면 바로 보낸다"
    assert got["off"] == [True, text.format(10), 0, True]
    # 켜진 타일 꼬리의 상태 자리는 꺼질 때만 「꺼짐 · 」이 선다(이슈 #20223 r3 판단 92)
    assert got["words"][0].strip(" ·") == "꺼짐" and "꺼져 있어 돌지 않는다" in got["words"]
    assert got["stay"] is True
    assert got["undo"] == [True, None] and got["undone"] == [0, True]
    assert got["nine"] == [text.format(1), 0]
    assert got["sent"] == [True, True, [[world["켬1"], "0"]]]
    assert _on(world["켬1"]) is False


@needs_browser
def test_second_press_and_other_press_keep_screen_and_server_the_same(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const a = ID['켬1'], c = ID['켬2'], { page, posts } = await open(DESK);
      await unfold(page, a);                                                // 같은 스위치를 다시 — 앞 것은 바로 나가고 새 값이 기다린다
      await page.click(SW(a)); await page.clock.runFor(1000); await page.click(SW(a)); await page.clock.runFor(100);
      out.again = [await say(page, a) === ON, await toast(page), await until(async () => !(await srv(a)))];
      await page.click('.nx-toast button'); await page.clock.runFor(11000);  // 되돌리면 이미 나간 앞 값(끔)이다
      out.undo = [await say(page, a) === OFF, await srv(a), posts.length];
      await page.click(SW(a)); await page.clock.runFor(10500);
      out.back = [await until(() => srv(a)), await say(page, a) === ON, posts.map((x) => x[1]).join('')];
      await unfold(page, c);                                                // 다른 잡 — 앞 것은 바로, 뒤 것은 10초 뒤
      await page.click(SW(c)); await page.clock.runFor(500);
      await unfold(page, a); await page.click(SW(a)); await page.clock.runFor(100);
      out.other = [await until(async () => !(await srv(c))), await srv(a), await say(page, c) === OFF, await say(page, a) === OFF];
      await page.clock.runFor(10500);
      out.last = await until(async () => !(await srv(a)));
    """)
    assert got["again"] == [True, "켠 잡 01 켬 — 10초 뒤에 보낸다. 화면을 떠나면 바로 보낸다", True]
    assert got["undo"] == [True, False, 1]
    assert got["back"] == [True, True, "01"]
    assert got["other"] == [True, True, True, True] and got["last"] is True


@needs_browser
def test_leaving_sends_at_once_and_a_reload_shows_the_server_value(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const c = ID['켬2'], d = ID['끔1'];
      { const { ctx, page } = await open(DESK);
        await page.click('.bt-more summary >> nth=0'); await page.click('.bt-more>summary >> nth=1');   /* 꺼짐 접이 */ await unfold(page, d);
        await page.click(SW(d)); await page.clock.runFor(100);
        out.before = [await say(page, d) === ON, await srv(d)];
        await page.evaluate(() => { const l = document.createElement('a'); l.href = '/keys'; l.id = 'go'; l.textContent = '가기'; document.querySelector('.bt-health').append(l); });
        await page.click('#go'); await page.waitForURL('**/keys');
        out.left = await until(() => srv(d));
        await ctx.close(); }
      /* 새로 고침 — 떠나며 보낸 요청과 새 쪽 요청이 나란히 가서 다시 그린 화면이 옛 값일 수 있다. 그러면 스스로 한 번 다시 받는다 */
      out.reload = [];
      for (let i = 0; i < 6; i++) {
        const { ctx, page } = await open(DESK), was = await srv(c);
        await unfold(page, c);
        await page.click(SW(c)); await page.clock.runFor(50);
        await page.reload(); await page.clock.runFor(400); await wait(300);
        const now = await srv(c);
        out.reload.push([now === !was, await say(page, c) === (now ? ON : OFF)].join());
        await ctx.close();
      }
    """)
    assert got["before"] == [True, False] and got["left"] is True
    assert got["reload"] == ["true,true"] * 6


@needs_browser
def test_refusal_puts_the_switch_back_and_says_so(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const a = ID['켬1'], { ctx, page } = await open(DESK);
      await unfold(page, a);
      let mode = 'refuse';
      await ctx.route('**/toggle', (r) => mode === 'cut' ? r.abort() : r.fulfill({ status: 500, contentType: 'text/html', body: 'x' }));
      for (mode of ['refuse', 'cut']) {
        await page.click(SW(a)); await page.clock.runFor(10500);
        out[mode] = [await until(async () => /되돌렸다/.test(await toast(page))), await toast(page), await say(page, a) === ON, await srv(a)];
      }
      mode = 'refuse';                                                      // 앞 것(끔)이 거절되고 뒤 것(켬)이 기다리던 때
      await page.click(SW(a)); await page.clock.runFor(700); await page.click(SW(a)); await page.clock.runFor(50);
      await until(async () => /되돌렸다/.test(await toast(page))); await page.clock.runFor(11000); await wait(100);
      out.both = [await say(page, a) === ON, await srv(a)];
    """)
    assert got["refuse"] == [True, "서버가 받지 않았다 — 켠 잡 01 스위치를 되돌렸다", True, True]
    assert got["cut"] == [True, "보내지 못했다 — 켠 잡 01 스위치를 되돌렸다", True, True]
    assert got["both"] == [True, True]


@needs_browser
def test_switch_still_works_without_the_engine_or_scripts(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const a = ID['켬1'], c = ID['켬2'];
      { const ctx = await b.newContext({ ...DESK, javaScriptEnabled: false }), page = await ctx.newPage();
        await page.goto(BASE + '/batch'); await page.click(`${T(a)} summary >> nth=0`); await page.click(SW(a));
        out.noscript = [await until(async () => !(await srv(a))), new URL(page.url()).pathname]; }
      { const ctx = await b.newContext(DESK), page = await ctx.newPage();
        await page.addInitScript(() => Object.defineProperty(window, 'esqSwipe', { get: () => undefined, set: () => {} }));
        await page.goto(BASE + '/batch'); await page.click(`${T(c)} summary >> nth=0`); await page.click(SW(c));
        out.noengine = await until(async () => !(await srv(c))); }
    """)
    assert got == {"noscript": [True, "/batch"], "noengine": True}


# ── 폰 아래 판 ────────────────────────────────────────────────────────────

@needs_browser
def test_phone_row_opens_the_sheet_and_everything_works_inside(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const a = ID['켬1'], r = ID['회복'], { page, posts } = await open(PHONE);
      const tapRow = async (id) => { await page.tap(`${T(id)} summary >> nth=0`); await page.clock.runFor(500); await wait(400); };
      const S = '.sheet.sdet.on';
      /* 폰 처음 열림은 탈 난 절만 편다(이슈 #20223 판 1, 결정 20223.5) — 회복뿐인 관제소 절은 머리만 서고, 머리를 누르면 펴진다 */
      const sec = '[data-wd-tiles]>details[data-bt-sec]';
      out.first = await page.evaluate((s) => document.querySelector(s).open, sec);
      await page.tap(`${sec}>summary`); await page.clock.runFor(500);
      out.unfolded = await page.evaluate((s) => document.querySelector(s).open, sec);
      const small = (sel) => page.evaluate((s) => [...document.querySelectorAll(s)].filter((e) => e.checkVisibility() && e.getBoundingClientRect().height < 44)
        .map((e) => e.outerHTML.slice(0, 80)), sel);
      await tapRow(a);
      out.opened = await page.evaluate(([s, t]) => [document.querySelector(s + ' .sd-t').textContent, document.querySelector(t + '>details').open,
        document.querySelectorAll(s + ' .bt-x').length], [S, T(a)]);
      out.small = await small(`${S} .bt-x :is(button,summary)`);
      await page.tap(`${S} [data-bt-sw]`); await page.clock.runFor(100);
      out.off = [await say(page, a) === OFF, await toast(page), await page.innerText(`${S} .sd-m`), await page.innerText(`${T(a)} .bt-tail`), posts.length];
      out.onTop = await page.evaluate(() => { const r = document.querySelector('.nx-toast button').getBoundingClientRect();
        return !!document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2).closest('.nx-toast'); });
      await page.tap('.nx-toast button'); await page.clock.runFor(100);
      out.undo = [await say(page, a) === ON, await page.isVisible(S)];
      await page.tap(`${S} .bt-edit>summary`); await page.clock.runFor(500);
      out.over = await page.evaluate((s) => { const e = document.querySelector(s); return e.scrollWidth - e.clientWidth; }, S);
      out.smallEdit = await small(`${S} .bt-form :is(button,summary,select,input[type=time])`);
      out.clean = await page.locator('.sheet [data-dirty]').count();
      await page.fill(`${S} input[type=time] >> nth=0`, '07:10');
      out.dirty = await page.locator('.sheet [data-dirty]').count();
      await page.tap(`${S} form[action$="/schedules"] button:text("저장")`); await page.waitForURL('**/batch?saved=*');
      out.saved = (await page.innerText('.bt-note')).replace(/\s+/g, ' ');
      await page.clock.runFor(500);
      await tapRow(r);
      out.state = await page.evaluate((s) => { const c = (e) => getComputedStyle(e.querySelector('.bt-st')).color, m = document.querySelector(s + ' .sd-m');
        return [m.querySelector('.bt-st').innerText, c(m) === c(document.querySelector('.st-recovered'))]; }, S);
      await page.tap(`${S} .bt-run button`); await page.waitForURL('**/run**');
      out.run = new URL(page.url()).pathname;
    """)
    assert (got["first"], got["unfolded"]) == (False, True)
    assert got["opened"] == ["켠 잡 01", False, 1]
    assert got["small"] == [] and got["smallEdit"] == [] and got["over"] <= 0
    assert got["off"][0] is True and got["off"][1].startswith("켠 잡 01 끔 — ") and got["off"][4] == 0
    assert got["off"][2].strip().endswith(got["off"][3]) and got["off"][3].startswith("꺼짐 · ") and "다음" not in got["off"][3]
    assert got["onTop"] is True and got["undo"] == [True, True]
    assert (got["clean"], got["dirty"]) == (0, 1)
    assert "켠 잡 01" in got["saved"]
    assert got["state"] == ["회복", True]
    assert got["run"] == f"/batch/{world['회복']}/run"
    c = tracker.connect()
    assert [s["at"] for s in tracker.batch_schedules(c) if s["job_id"] == world["켬1"]] == ["07:10"]
    c.close()


# ── 거르기와 키 ───────────────────────────────────────────────────────────

@needs_browser
def test_filter_reaches_folded_jobs_and_gives_the_folds_back(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const { ctx, page } = await open(DESK), box = '[data-wd-filter]';
      const look = () => page.evaluate(() => ({ seen: [...document.querySelectorAll('.bt')].filter((e) => e.checkVisibility()).map((e) => e.dataset.title),
        folds: [...document.querySelectorAll('.bt-more')].map((d) => d.open), tab: [...document.querySelectorAll('.bt[tabindex="0"]')].map((e) => e.dataset.title),
        secs: [...document.querySelectorAll('[data-bt-sec]')].filter((e) => e.checkVisibility()).map((e) => e.querySelector('h2').textContent),
        heads: [...document.querySelectorAll('.bt-more>summary')].filter((e) => e.checkVisibility()).length,
        health: document.querySelector('.bt-health').checkVisibility() }));
      await page.click('.bt-more>summary >> nth=1');                         // 꺼짐 접이는 사람이 펴 두었다
      out.before = await look();
      await page.fill(box, 'push'); out.push = await look();
      await page.fill(box, '켠 잡 12'); out.one = await look();
      await page.fill(box, '켠 잡 03'); out.nofold = await look();
      await page.fill(box, '없는 것'); out.none = await look();
      await page.fill(box, '켠 잡 12'); await page.press(box, 'Enter');
      out.enter = await page.evaluate(() => [document.activeElement.dataset.title, document.activeElement.querySelector('details').open]);
      await page.fill(box, ''); out.after = await look();
      await ctx.close();
      const p = await open(PHONE, '/batch?q=' + encodeURIComponent('켠 잡 12'));
      out.address = await p.page.evaluate(() => [...document.querySelectorAll('.bt')].filter((e) => e.checkVisibility()).map((e) => e.dataset.title));
      await p.page.press(box, 'Enter'); await p.page.clock.runFor(500);
      out.phone = [await p.page.innerText('.sheet.sdet.on .sd-t'), await p.page.locator('.bt>details[open]').count()];
    """)
    first9 = [f"켠 잡 {i:02d}" for i in range(1, 10)]
    secs = ["관제소"]                                   # 자리 판(이슈 #20223 판 1) — 핵심 잡은 모두 관제소 판 한 갈래다
    assert got["before"]["folds"] == [False, True] and got["before"]["seen"] == ["회복한 push"] + first9 + ["끈 잡 push", "끈 잡 나"]
    assert got["push"] == {"seen": ["회복한 push", "켠 잡 12 push", "끈 잡 push"], "folds": [True, True], "tab": ["회복한 push"], "health": True,
                           "secs": secs, "heads": 2}
    assert got["one"]["seen"] == got["one"]["tab"] == ["켠 잡 12 push"] and (got["one"]["secs"], got["one"]["heads"]) == (secs, 1)
    assert got["nofold"]["seen"] == ["켠 잡 03"] and (got["nofold"]["secs"], got["nofold"]["heads"]) == (secs, 0)
    assert got["none"]["seen"] == got["none"]["secs"] == got["none"]["tab"] == [] and got["none"]["health"] is True
    assert got["enter"] == ["켠 잡 12 push", True]
    assert got["after"] == got["before"]
    assert got["address"] == ["켠 잡 12 push"] and got["phone"] == ["켠 잡 12 push", 0]


@needs_browser
def test_keys_walk_tiles_and_fold_them(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const { page } = await open(DESK);
      const at = () => page.evaluate(() => { const a = document.activeElement, t = a.closest('.bt');
        return [a.matches('.bt') ? a.dataset.title : (a.textContent || a.tagName).trim(), !!t && t.querySelector('details').open]; });
      const key = async (k) => { await page.keyboard.press(k); await page.clock.runFor(30); return at(); };
      out.walk = [await key('j'), await key('j'), await key('ArrowRight'), await key('ArrowLeft'), await key('ArrowDown'), await key('k')];
      out.fold = [await key('Enter'), await key('Enter'), await key('Space'), await key('Space')];
      await key('Enter');
      out.tab = [await key('Tab'), await key('Tab'), await key('Tab')].map((x) => x[0]);
      out.esc = await key('Escape');
      await page.focus('.bt[data-title="켠 잡 09"]');
      out.skip = [await key('j'), await key('k')];                             // 뒤는 접힌 타일뿐이라 제자리다
      out.head = await page.evaluate(() => [...document.querySelectorAll('.bt-more>summary')].every((s) => s.tabIndex === 0));
    """)
    assert [x[0] for x in got["walk"]] == ["회복한 push", "켠 잡 01", "켠 잡 02", "켠 잡 01", "켠 잡 04", "켠 잡 03"]
    assert got["fold"] == [["켠 잡 03", True], ["켠 잡 03", False]] * 2
    assert "스케줄대로 돌기" in got["tab"][1] and "지금 실행" in got["tab"][2]
    assert got["esc"] == ["켠 잡 03", False]
    assert got["skip"] == [["켠 잡 09", False], ["켠 잡 08", False]] and got["head"] is True


# ── 자리 판: 데스크톱 탭 · 폰 절(이슈 #20223 판 1 Task 4, 시안 r3 판단 46~49·73·74·80) ───────────────

@pytest.fixture
def places(tmp_path, monkeypatch, cat):
    """자리 넷 — claude-home(자기 저장소, 탈 1) · EdgeSquare(팀, 탈 1) · 저장소 밖 · 옛 행. 데이터는 `test_batch_places` 의 world 와 같다."""
    import console
    import test_batch_places as P
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(tracker, "_now", lambda: P.NOW)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    no_sessions(monkeypatch)
    c = tracker.connect()
    try:
        P._repo(c, "edge", team=True)
        P._repo(c, "claude")
        ids = {
            "core": P._add(c, "core", cat="t-core", runs=[P.GOOD]),
            "core_bad": P._add(c, "core_bad", cat="t-core", runs=[P.BAD]),
            "edge_pl": P._add(c, "edge_pl", cat="t-edge", runs=[P.GOOD]),
            "edge_card": P._add(c, "repo.edge.cmd", repo="edge", runs=[P.BAD]),
            "claude_card": P._add(c, "repo.claude.cmd", repo="claude", runs=[P.GOOD], at="02:00"),
            "out": P._add(c, "out", cat="t-out", runs=[P.GOOD]),
            "gone": P._add(c, "gone", cat="t-gone-zz", on=False),
        }
        mark_catalog_registered(c)
        c.commit()
    finally:
        c.close()
    return ids


_LOOK = r"""
const look = (page) => page.evaluate(() => { const ps = [...document.querySelectorAll('[data-wd-tiles]>details[data-bt-sec]')], k = (d) => d.dataset.placeKey;
  return { tab: [...document.querySelectorAll('[data-bt-tabs] a.tab[aria-selected="true"]')].map((a) => a.dataset.tab),
    ti: [...document.querySelectorAll('[data-bt-tabs] a.tab[tabindex="0"]')].map((a) => a.dataset.tab),
    seen: ps.filter((d) => d.checkVisibility()).map(k), open: ps.filter((d) => d.open).map(k),
    heads: [...document.querySelectorAll('.bt-sh')].filter((e) => e.checkVisibility()).length,
    strip: document.querySelector('[data-bt-tabs]').checkVisibility(), ready: document.documentElement.classList.contains('bt-ready'), ph: document.documentElement.classList.contains('bt-phone'),
    first: [...document.querySelectorAll('[data-wd-tiles] [data-title][tabindex="0"]')].map((e) => e.dataset.title),
    hash: location.hash, y: scrollY, n: history.length,
    focus: document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.tab || null : null }; });
"""


@needs_browser
def test_desktop_tab_starts_at_address_then_saved_then_server_and_writes_only_for_people(places, tmp_path):
    got = _drive(places, tmp_path, _LOOK + r"""
      const at = async (path) => { const { ctx, page } = await open(DESK, path); const r = await look(page); await ctx.close(); return r; };
      out.plain = await at('/batch');
      out.hash = await at('/batch#place-personal');
      out.saved = await at('/batch?saved=' + ID.edge_pl);
      out.both = await at('/batch?saved=' + ID.edge_pl + '#place-personal');
      out.card = await at('/batch?saved=' + ID.edge_card);                     // 카드로 옮긴 잡은 타일이 없다 — 서버 .sel 로
      out.nojs = await (async () => { const ctx = await b.newContext({ ...DESK, javaScriptEnabled: false }), page = await ctx.newPage();
        await page.goto(BASE + '/batch'); const r = await page.evaluate(() => [document.querySelector('[data-bt-tabs]').checkVisibility(),
          [...document.querySelectorAll('[data-wd-tiles]>details[data-bt-sec]')].filter((d) => d.checkVisibility()).length]); await ctx.close(); return r; })();
    """)
    assert got["plain"]["tab"] == got["plain"]["ti"] == got["plain"]["seen"] == ["claude"]
    assert got["plain"]["open"] == ["claude", "edge", "personal", "old"]          # 고른 판은 연다 — 옛 행도(판단 73)
    assert (got["plain"]["heads"], got["plain"]["strip"], got["plain"]["hash"], got["plain"]["y"], got["plain"]["ph"]) == (0, True, "", 0, False)
    assert got["plain"]["first"] == ["core_bad"]                                     # Tab 이 고른 판의 첫 타일로 든다
    assert (got["hash"]["tab"], got["hash"]["seen"], got["hash"]["y"]) == (["personal"], ["personal"], 0)
    assert got["hash"]["first"] == ["out"]
    assert (got["saved"]["tab"], got["saved"]["hash"]) == (["edge"], "")             # 처음 고르기는 주소를 안 쓴다
    assert got["both"]["tab"] == ["personal"] and got["card"]["tab"] == ["claude"]
    assert got["nojs"] == [False, 4]                                                  # 스크립트가 없으면 탭 줄 없이 판이 모두 쌓인다


@needs_browser
def test_desktop_tab_click_keys_health_link_and_hashchange(places, tmp_path):
    got = _drive(places, tmp_path, _LOOK + r"""
      const { page } = await open(DESK), n0 = (await look(page)).n;
      const key = async (k) => { await page.keyboard.press(k); await page.clock.runFor(30); const r = await look(page); return [r.tab[0], r.focus]; };
      await page.click('[data-bt-tabs] a.tab[data-tab="edge"]'); await page.clock.runFor(30);
      out.click = await look(page);
      out.keys = [await key('ArrowRight'), await key('ArrowRight'), await key('ArrowRight'), await key('ArrowLeft'), await key('Home'), await key('End')];
      out.keyHash = (await look(page)).hash;
      await page.click('.bt-hp a[href="#place-edge"]'); await page.clock.runFor(30);
      out.health = await look(page);
      await page.evaluate(() => { location.hash = '#place-personal'; }); await page.clock.runFor(30);
      out.hashchange = await look(page);
      await page.click('[data-bt-tabs] a.tab[data-tab="claude"]'); await page.clock.runFor(30);
      await page.focus('.bt[data-title="core"]'); await page.keyboard.press('j'); await page.clock.runFor(30);
      out.walk = await page.evaluate(() => document.activeElement.dataset.title);  // 고른 탭 안에서 멈춘다(판단 51)
      out.n0 = n0;
    """)
    c = got["click"]
    assert (c["tab"], c["ti"], c["seen"], c["hash"], c["n"], c["y"]) == (["edge"], ["edge"], ["edge"], "#place-edge", got["n0"], 0)
    assert c["first"] == ["edge_pl"]
    assert got["keys"] == [["personal", "personal"], ["old", "old"], ["claude", "claude"], ["old", "old"], ["claude", "claude"], ["old", "old"]]
    assert got["keyHash"] == "#place-old"
    h = got["health"]
    assert (h["tab"], h["hash"], h["n"]) == (["edge"], "#place-edge", got["n0"])     # 건강 줄 링크도 뒤로를 쌓지 않는다
    assert (got["hashchange"]["tab"], got["hashchange"]["seen"]) == (["personal"], ["personal"])
    assert got["walk"] == "core"


@needs_browser
def test_phone_opens_troubled_places_then_one_at_a_time(places, tmp_path):
    got = _drive(places, tmp_path, _LOOK + r"""
      const ons = (page) => page.evaluate(() => [...document.querySelectorAll('[data-wd-tiles]>details[data-bt-sec]')].map((d) =>
        [d.dataset.placeKey, [...d.querySelectorAll('details[data-bt-ons]')].map((o) => o.open)]));
      const head = (k) => `[data-wd-tiles]>details#bt-place-${k}>summary`;
      const p = await open(PHONE), page = p.page, n0 = (await look(page)).n;
      out.first = await look(page); out.ons = await ons(page);
      await page.evaluate(() => { document.body.style.paddingBottom = '2000px'; });   // 잡이 적어 쪽이 짧다 — 머리가 위로 갈 자리를 둔다
      await page.tap(head('personal')); await page.clock.runFor(500); await wait(300);
      out.one = await look(page); out.onsOne = await ons(page);
      out.top = await page.evaluate((s) => Math.round(document.querySelector(s).getBoundingClientRect().top), head('personal'));
      await page.tap(head('personal')); await page.clock.runFor(100);
      out.shut = (await look(page)).open;
      await page.evaluate(() => scrollTo(0, 0)); await page.tap('.bt-hp a[href="#place-edge"]'); await page.clock.runFor(500);
      out.health = await look(page);
      await page.tap(head('claude')); await page.clock.runFor(500); await wait(300);
      await page.tap('.bt[data-title="core_bad"] summary >> nth=0'); await page.clock.runFor(500); await wait(300);
      out.sheet = await page.evaluate(() => [document.querySelector('.sheet.sdet.on .sd-place').textContent, document.querySelector('.sheet.sdet.on .sd-t').textContent]);
      out.n0 = n0;
      for (const [name, path] of [['hash', '/batch#place-personal'], ['saved', '/batch?saved=' + ID.out]]) {
        const q = await open(PHONE, path); await q.page.clock.runFor(500); out[name] = await look(q.page); await q.ctx.close(); }
    """)
    f = got["first"]
    assert (f["strip"], f["ready"], f["ph"], f["seen"], f["open"]) == (False, True, True, ["claude", "edge", "personal", "old"], ["claude", "edge"])
    assert dict(got["ons"])["claude"] == [False] and dict(got["ons"])["personal"] == [True]   # 탈 난 절 안 켜짐 접이는 닫힌다
    assert (got["one"]["open"], got["one"]["hash"], got["one"]["n"]) == (["personal"], "", got["n0"])
    assert abs(got["top"]) <= 1 and got["shut"] == []                                # 편 머리를 위로(판단 49)
    assert (got["health"]["open"], got["health"]["hash"], got["health"]["n"]) == (["edge"], "", got["n0"])
    assert got["sheet"] == ["claude-home · 개인 · 이 관제소가 돌린다", "core_bad"]   # 누가 돌리나까지(#20223 판 3 P15)
    assert got["hash"]["open"] == ["personal"] and got["saved"]["open"] == ["personal"]


@needs_browser
def test_filter_crosses_places_and_gives_the_tab_and_folds_back(places, tmp_path):
    """거르기는 모든 자리 판을 거른다(시안 r3 판단 50·82, 몫 1) — 맞은 판만 머리와 함께 보이고, 탭마다 맞은 수, 0건이면 탭 줄이
    숨는다. 타일 없이 머지 큐 줄만 맞은 판도 남는다. 지우면 고르던 탭과 거르기 전 열림으로. 폰은 닫힌 옛 행 판이 맞으면 펴지고
    지우면 다시 닫힌다 — 주소 `?q=` 로 연 폰도 지우면 처음 열림(탈 난 절만)이다."""
    got = _drive(places, tmp_path, _LOOK + r"""
      const box = '[data-wd-filter]';
      const fl = async (page, q) => { await page.fill(box, q); await page.clock.runFor(30); const r = await look(page);
        return { ...r, th: await page.evaluate(() => [...document.querySelectorAll('[data-bt-tabs] [data-th]')].map((e) => e.textContent).join(' ')),
          n: await page.evaluate(() => document.querySelector('[data-wd-fcount]').textContent),
          lines: await page.evaluate(() => [...document.querySelectorAll('[data-wd-tiles] [data-wd-mq]')].filter((e) => e.checkVisibility()).map((e) => e.dataset.mqRepo)),
          tiles: await page.evaluate(() => [...document.querySelectorAll('[data-wd-tiles] .bt')].filter((e) => e.checkVisibility()).map((e) => e.dataset.title)) }; };
      const d = await open(DESK), page = d.page;
      await page.click('[data-bt-tabs] a.tab[data-tab="edge"]'); await page.clock.runFor(30);
      out.card = await fl(page, 'repo.edge.cmd');
      out.core = await fl(page, 'core');
      out.cmd = await fl(page, 'cmd');
      out.gone = await fl(page, 'gone');
      out.none = await fl(page, '없는 것');
      out.back = await fl(page, '');
      await d.ctx.close();
      const p = await open(PHONE);
      out.phone = [(await look(p.page)).open, (await fl(p.page, 'gone')), (await fl(p.page, ''))];
      await p.ctx.close();
      const a = await open(PHONE, '/batch?q=gone'); await a.page.clock.runFor(300);
      out.addr = [await look(a.page), await fl(a.page, '')];
    """)
    c = got["card"]
    assert (c["seen"], c["tiles"], c["lines"], c["n"], c["heads"], c["strip"]) == (["edge"], [], ["edge"], "배치 1건", 1, True)
    assert c["th"] == "(0) (1) (0) (0)" and c["tab"] == ["edge"]
    assert (got["core"]["seen"], got["core"]["tiles"], got["core"]["th"], got["core"]["heads"]) == (["claude"], ["core_bad", "core"], "(2) (0) (0) (0)", 1)
    assert (got["cmd"]["seen"], got["cmd"]["lines"], got["cmd"]["th"], got["cmd"]["heads"]) == (["claude", "edge"], ["claude", "edge"], "(1) (1) (0) (0)", 2)
    assert (got["gone"]["seen"], got["gone"]["tiles"], got["gone"]["th"]) == (["old"], ["gone"], "(0) (0) (0) (1)")
    assert (got["none"]["seen"], got["none"]["strip"], got["none"]["th"]) == ([], False, "(0) (0) (0) (0)")
    b = got["back"]
    assert (b["tab"], b["seen"], b["heads"], b["strip"], b["th"].strip(), b["first"]) == (["edge"], ["edge"], 0, True, "", ["edge_pl"])
    assert b["open"] == ["claude", "edge", "personal", "old"]
    first, hit, clear = got["phone"]
    assert first == ["claude", "edge"] and (hit["seen"], hit["tiles"]) == (["old"], ["gone"]) and "old" in hit["open"]
    assert (clear["open"], clear["seen"], clear["th"].strip()) == (["claude", "edge"], ["claude", "edge", "personal", "old"], "")
    at, cleared = got["addr"]
    assert (at["seen"], "old" in at["open"]) == (["old"], True)
    assert cleared["open"] == ["claude", "edge"]                                    # 처음 열림 — 서버 그림(모두 펴짐)이 아니다


# ── 싣기 ──────────────────────────────────────────────────────────────────

@needs_browser
def test_phone_opens_the_place_with_a_stuck_strip(places, tmp_path, monkeypatch):
    """막힌 띠(이슈 #20277)가 든 절과 그 켜짐 접이는 폰에서 펼친 채 선다 — 탈 없는 절이라고 접히면 사람이 풀 줄을 못 본다."""
    def opened():
        got = _drive(places, tmp_path, _LOOK + r"""
      const { page } = await open(PHONE);
      out.look = await look(page);
      out.seen = await page.evaluate(() => [...document.querySelectorAll('.ar-st')].some((e) => e.checkVisibility()));
    """)
        return got["look"]["open"], got["seen"]
    strip = '<span class="ar-st ar-{}">막힘</span>'
    monkeypatch.setattr(batch, "live_strips", lambda conn, now: {"out": strip.format("run")})
    assert opened() == (["claude", "edge"], False)
    monkeypatch.setattr(batch, "live_strips", lambda conn, now: {"out": strip.format("stuck")})
    assert opened() == (["claude", "edge", "personal"], True)
    monkeypatch.setattr(batch, "live_strips", lambda conn, now: {"core": strip.format("stuck")})
    assert opened() == (["claude", "edge"], True)        # 탈이 난 절이어도 그 켜짐 접이를 펴 둔다


@needs_browser
def test_job_address_lands_on_the_folded_tile(places, tmp_path):
    """`?job=<번호>#job-<번호>`(이슈 #20277) — 안 고른 탭·접힌 절과 켜짐 접이 안이어도 그 타일이 화면에 선다. 모르는 번호는 조용히 넘어간다."""
    got = _drive(places, tmp_path, _LOOK + r"""
const at = (page, id) => page.evaluate((id) => { const t = document.querySelector(`.bt[data-key="job-${id}"]`), r = t.getBoundingClientRect();
  return { vis: t.checkVisibility() && r.top >= 0 && r.bottom <= innerHeight, mark: t.hasAttribute('data-landed'), folded: !t.querySelector('details').open,
    focus: document.activeElement === t, search: location.search }; }, id);
for (const [n, opts] of [['desk', DESK], ['phone', PHONE]]) {
  for (const [w, path] of [['both', `?job=${ID.out}#job-${ID.out}`], ['query', `?job=${ID.out}`], ['ons', `?job=${ID.edge_pl}#job-${ID.edge_pl}`]]) {
    const { ctx, page } = await open(opts, '/batch' + path), id = w === 'ons' ? ID.edge_pl : ID.out;
    out[n + w] = { ...await look(page), ...await at(page, id) };
    await ctx.close();
  }
  const { ctx, page } = await open(opts, '/batch?job=99999#job-99999'), p2 = await open(opts, '/batch');
  out[n + 'none'] = [await look(page), await look(p2.page)].map((x) => ({ ...x, hash: '' }));
  await ctx.close(); await p2.ctx.close();
}
""")
    for n in ("desk", "phone"):
        for w, key in (("both", "personal"), ("query", "personal"), ("ons", "edge")):
            g = got[n + w]
            assert (g["vis"], g["mark"], g["folded"], g["search"], g["hash"]) == (True, True, True, "", f"#place-{key}"), (n, w, g)
            assert g["focus"] in ((True,) if n == "desk" else (False, None)), (n, w, g)
        assert got["deskboth"]["tab"] == ["personal"] and got["phoneboth"]["open"] == ["personal"]
        assert got[n + "none"][0] == got[n + "none"][1], n


def test_engine_comes_before_the_screen_script(world):
    html = batch.render_page("T", now=NOW)
    at = [html.index(f"<script>{x}</script>") for x in (ui.FILTERBOX_JS, ui.LISTFIND_JS, ui.SWIPE_JS, ui.BATCH_JS)]
    assert at == sorted(at)
    for p in ("/batch/", "/toggle"):
        assert p not in ui.BATCH_JS.replace("`/batch`", ""), p                # 주소는 화면이 그린 폼에서 읽는다
