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
import helpers  # noqa: E402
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


# ── `?job=<잡>` 착지(이슈 #20223 판 1 Task 6 — r3 판단 61·76, 구현자 몫 13) ─────────────────────────────

@needs_browser
def test_desktop_job_query_centers_the_landed_row_focuses_its_switch_and_drops_the_query(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const a = ID.a, x = ID.b, { page } = await open(DESK, `/settings?job=${x}#merge-rk`);
      await wait(300); await page.clock.runFor(100);
      out.rows = await page.evaluate(() => [...document.querySelectorAll('.mq-job>details[open]')].map((d) =>
        [+d.closest('.mq-job').getAttribute('data-job'), d.hasAttribute('data-landed')]));
      out.focus = await page.evaluate((r) => { const a = document.activeElement;
        return a.getAttribute('data-bt-sw') !== null && a.closest('.mq-job') === document.querySelector(r); }, R(x));
      out.mid = await page.evaluate((r) => { const b = document.querySelector(r + '>details').getBoundingClientRect();
        return Math.round(Math.abs((b.top + b.bottom) / 2 - innerHeight / 2)); }, R(x));
      out.edge = await page.evaluate((r) => getComputedStyle(document.querySelector(r + '>details>summary')).boxShadow, R(x));
      out.fold = await page.evaluate((r) => { const f = document.querySelector(r + ' .ed-fold'); return f ? f.open : null; }, R(x));
      out.url = await page.evaluate(() => [location.search, location.hash]);
      await page.reload(); await page.clock.runFor(300); await wait(200);
      out.reload = await page.evaluate(() => document.querySelectorAll('.mq-job>details[open]').length);
      const k = await open(DESK, `/settings?saved=${a}&job=${x}#merge-rk`);
      await wait(200);
      out.keep = await k.page.evaluate(() => [location.search, location.hash]);
      out.a = a; out.x = x;
    """)
    assert got["rows"] == [[got["x"], True]]
    assert got["focus"] is True, got
    assert got["mid"] <= 8 and "inset" in got["edge"] and got["fold"] is False
    assert got["url"] == ["", "#merge-rk"] and got["reload"] == 0
    assert got["keep"] == [f"?saved={got['a']}", "#merge-rk"]


@needs_browser
def test_phone_job_query_opens_that_rows_sheet(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const x = ID.b, { page } = await open(PHONE, `/settings?job=${x}#merge-rk`), S = '.sheet.sdet.on';
      await page.clock.runFor(500); await wait(400);
      out.sheet = await page.evaluate(([s, r]) => { const t = document.querySelector(s + ' .sd-t');
        return [t && t.textContent, document.querySelector(r + '>details').open, document.querySelectorAll(s + ' .mq-ed').length]; }, [S, R(x)]);
      out.first = await page.evaluate((s) => ['.ed-sw', '.ed-run', '.mq-hist h4'].map((q) => {
        const e = document.querySelector(s + ' ' + q); return !!e && e.getBoundingClientRect().bottom <= innerHeight; }), S);
      out.url = await page.evaluate(() => location.search);
      out.edge = await page.evaluate(() => document.querySelectorAll('[data-landed]').length);   // 시트가 착지라 행의 테를 뗀다
    """)
    assert got["sheet"] == ["둘째 작업", False, 1]
    assert got["first"] == [True, True, True]
    assert got["url"] == "" and got["edge"] == 0


@needs_browser
def test_job_outside_the_card_just_focuses_the_card(world, tmp_path):
    got = _drive(world, tmp_path, r"""
      const { page } = await open(DESK, '/settings?job=99999#merge-rk');
      out.focus = await act(page);
      out.open = await page.evaluate(() => document.querySelectorAll('.mq-job>details[open]').length);
    """)
    assert got == {"focus": "merge-rk", "open": 0}


# load 를 붙잡는 꾸러미 — DOMContentLoaded 에 붙인 그림 하나가 풀어 줄 때까지 load 를 늦춘다(느린 폰 흉내)
_HOLD = r"""
async function held(opts, path){
  const ctx = await b.newContext(opts), page = await ctx.newPage();
  let release; const gate = new Promise((r) => { release = r; });
  await page.route('**/hold-load.png', async (r) => { await gate; await r.fulfill({ status: 204, body: '' }); });
  await page.addInitScript(() => document.addEventListener('DOMContentLoaded', () => {
    const i = new Image(); i.src = '/hold-load.png'; document.body.appendChild(i); }));
  page.on('pageerror', (e) => { out.error = String(e); });
  await page.clock.install();
  await page.goto(BASE + path, { waitUntil: 'domcontentloaded' });
  const loaded = page.evaluate(() => document.readyState);
  return { ctx, page, release, loaded };
}
"""


@needs_browser
def test_phone_landed_row_closes_before_load_and_the_sheet_waits_for_load(world, tmp_path):
    got = _drive(world, tmp_path, _HOLD + r"""
      const x = ID.b, h = await held(PHONE, `/settings?job=${x}#merge-rk`), S = '.sheet.sdet.on';
      out.before = await h.page.evaluate(([s, r]) => [document.readyState, document.querySelector(r + '>details').open,
        !!document.querySelector(s)], [S, R(x)]);
      h.release(); await h.page.waitForLoadState('load'); await h.page.clock.runFor(500); await wait(400);
      out.after = await h.page.evaluate((s) => { const t = document.querySelector(s + ' .sd-t'); return t && t.textContent; }, S);
    """)
    assert got["before"] == ["interactive", False, False]
    assert got["after"] == "둘째 작업"


@needs_browser
def test_landing_stands_down_when_the_person_moved_before_load(world, tmp_path):
    got = _drive(world, tmp_path, _HOLD + r"""
      const x = ID.b, d = await held(DESK, `/settings?job=${x}#merge-rk`);
      await d.page.keyboard.press('Shift');
      d.release(); await d.page.waitForLoadState('load'); await d.page.clock.runFor(300); await wait(200);
      out.desk = [await d.page.evaluate(() => document.readyState), await act(d.page) === 'sw', await d.page.evaluate(() => location.search)];
      const p = await held(PHONE, `/settings?job=${x}#merge-rk`), S = '.sheet.sdet.on';
      await p.page.tap('#sec-merge .mset-head h2');                    // 누를 것 없는 머리 — pointerdown 만 난다
      p.release(); await p.page.waitForLoadState('load'); await p.page.clock.runFor(500); await wait(400);
      out.phone = await p.page.evaluate(([s, r]) => [!!document.querySelector(s), document.querySelector(r + '>details').open,
        location.search], [S, R(x)]);
    """)
    assert got["desk"] == ["complete", False, ""]
    assert got["phone"] == [False, False, ""]


def _long_failure(jid):
    """착지 값 줄 「마지막 실패」가 세 줄을 넘게 — 글 안에 이슈 번호 링크(`ui.link_refs`)를 하나 둔다."""
    c = tracker.connect()
    try:
        at, iid = tracker._now(), tracker.create(c, "게이트 빨강 고치기", size="S")
        c.execute("INSERT INTO batch_run(job_id,schedule_id,at,slot,ok,detail) VALUES(?,NULL,?,'',0,?)",
                  (jid, at, f"종료 1 — 게이트 빨강, 이슈 #{iid} 에서 본다\n" + "\n".join(f"실패한 줄 {i} — 긴 출력" for i in range(12))))
        c.commit()
    finally:
        c.close()
    return iid


@needs_browser
def test_phone_sheet_folds_a_long_value_line_with_its_own_button_and_links_still_go(world, tmp_path):
    """시트 속 긴 값 줄(이슈 #20223 Task 8) — 세 줄로 접고 「더 보기」 단추가 따로 연다. 값 글 안의 링크는 접힘과 상관없이 막히지 않는다."""
    iid = _long_failure(world["b"])
    got = _drive(world, tmp_path, r"""
      const x = ID.b, { page } = await open(PHONE, `/settings?job=${x}#merge-rk`), S = '.sheet.sdet.on';
      await page.clock.runFor(500); await wait(400);
      const st = () => page.evaluate((s) => { const w = document.querySelector(s + ' .mq-vals .vl-body'), b = document.querySelector(s + ' .mq-vals .vl-more');
        return w && b && { clamp: w.classList.contains('vl-clamp'), h: w.clientHeight, full: w.scrollHeight <= w.clientHeight + 1, exp: b.getAttribute('aria-expanded'),
          label: b.textContent, name: b.getAttribute('aria-label'), ctl: b.getAttribute('aria-controls') === w.id, nested: !!w.closest('button,[role=button]') || !!b.querySelector('a') }; }, S);
      out.folded = await st();
      await page.evaluate(() => { window.__clk = [];
        window.addEventListener('click', (e) => { if (e.target.closest && e.target.closest('a[href]')) { window.__clk.push(e.defaultPrevented); e.preventDefault(); } }); });
      await page.evaluate((s) => document.querySelector(s + ' .mq-vals .vl-body a[href]').click(), S);
      await page.tap(S + ' .mq-vals .vl-more'); await page.clock.runFor(50);
      out.opened = await st();
      await page.evaluate((s) => document.querySelector(s + ' .mq-vals .vl-body a[href]').click(), S);
      out.link = await page.evaluate((s) => [document.querySelector(s + ' .mq-vals .vl-body a[href]').getAttribute('href'), window.__clk], S);
      await page.focus(S + ' .mq-vals .vl-more'); await page.keyboard.press('Enter'); await page.clock.runFor(50);
      out.keyed = await st();
    """)
    assert got["folded"] == {"clamp": True, "h": 54, "full": False, "exp": "false", "label": "더 보기", "name": "마지막 실패 더 보기",
                             "ctl": True, "nested": False}
    assert got["opened"]["exp"] == "true" and got["opened"]["label"] == "접기" and got["opened"]["full"]
    assert got["opened"]["name"] == "마지막 실패 접기"                   # 단추 이름이 어느 값인지 말한다(화면 낭독기)
    assert got["link"] == [f"/issues/{iid}", [False, False]]          # 접힘·편 상태 모두 링크 누름을 막지 않는다
    assert got["keyed"]["exp"] == "false" and got["keyed"]["h"] == 54
