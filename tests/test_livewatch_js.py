"""web/livewatch.js · web/idacts.js · web/talkmenu.js 의 「이 일 지켜보기」(이슈 #20791) — 진짜 콘솔(`LiveConsole`)과 진짜 브라우저로 잰다.

켜고 끄는 서버의 답은 tests/test_livewatch_page.py 가, 화면의 눈 확인은 tests/live/live-watch.mjs 가 맡는다. 다시 묻기 장면은 답을 가로채 정하고 시계를
손으로 넘긴다. Playwright·node 가 없으면 건너뛴다."""
import datetime as dt
import json
import subprocess

import pytest

import livewatch
import notify
from test_apppush import _phone
from test_decpanel_js import PW, needs_browser
from test_idhead_js import live  # noqa: F401 — 바깥을 막은 진짜 콘솔
from test_livewatch_facts import NOW, conn, issue, world  # noqa: F401 — 고정구

pytestmark = needs_browser

_JS = r"""
import { chromium } from '__PW__';
const [scene, base, iid] = process.argv.slice(2);
const b = await chromium.launch(), errs = [], asks = [], posts = [];
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
async function open(path, view = { viewport: { width: 1280, height: 900 } }, before = null) {
  const ctx = await b.newContext(view), p = await ctx.newPage();
  await ctx.addCookies([{ name: 'wd_stage', value: '0', url: base }]);
  p.on('pageerror', e => errs.push(String(e)));
  p.on('request', r => { if (new URL(r.url()).pathname.endsWith('/watch')) (r.method() === 'POST' ? posts : asks).push(r.method() === 'POST' ? new URLSearchParams(r.postData()).get('act') : 1); });
  if (before) await before(p);
  await p.goto(base + path);
  await p.waitForFunction(() => document.readyState === 'complete' && window.wdWatch);
  return p;
}
const URL_ = `/issues/${iid}`, B = '[data-pact="id-watch"]';
const face = p => p.evaluate(() => { const b = document.querySelector('[data-pact="id-watch"]'), l = document.querySelector('[data-lw-at]');
  return { on: b.getAttribute('aria-pressed'), act: [...document.querySelectorAll('form[data-lw] input[name=act]')].map(i => i.value), line: l.textContent, next: l.getAttribute('data-next') }; });
/* 다른 화면이나 폰이 바꿨다 — 이 쪽의 스크립트를 거치지 않는다 */
const elsewhere = (p, act) => p.evaluate(([u, act]) => { const t = document.querySelector('input[name=token]').value;
  return fetch(u, { method: 'POST', body: new URLSearchParams({ token: t, act, fmt: 'json' }) }).then(r => r.status); }, [URL_ + '/watch', act]);
const S = {
  async ask() {
    let say = { ok: true, on: true, line: '<div class="lw-line"><p>섰다</p></div>', next: 60 };
    /* 시계를 세워 둔다 — `install` 만 하면 실제 시간과 함께 흘러, 여는 데 3초를 넘긴 바쁜 PC 에서는 첫 물음이 재기 전에 나간다(이슈 #20890).
       세울 때는 넉넉히 앞이다 — `install` 과 `pauseAt` 사이가 그보다 벌어지면 「과거로 못 간다」로 진다 */
    const t0 = Date.now();
    const p = await open(URL_, undefined, async p => { await p.clock.install({ time: t0 }); await p.clock.pauseAt(t0 + 60000);
      await p.route('**/watch', r => r.request().method() === 'GET' ? r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(say) }) : r.continue()); });
    const out = {}, text = t => p.waitForFunction(t => document.querySelector('[data-lw-at]').textContent === t, t, { polling: 50 });
    /* 시계를 넘기고, 나간 물음이 있으면 그 답까지 기다린다 */
    const pass = async (s, asked) => { const n = asks.length, got = asked ? p.waitForResponse(r => r.url().endsWith('/watch')) : null; await p.clock.runFor(s * 1000); if (got) { await (await got).finished(); await p.evaluate(() => 0); } return asks.length - n; };
    const eye = async v => { await p.evaluate(v => { Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => v }); document.dispatchEvent(new Event('visibilitychange')); }, v); };
    out.first = await face(p);
    out.soon = await pass(3, true); await text('섰다');
    await p.evaluate(() => { window.__was = document.querySelector('[data-lw-at]').firstChild; });
    out.calm = await pass(58, false); out.minute = await pass(3, true);
    out.same = await p.evaluate(() => window.__was === document.querySelector('[data-lw-at]').firstChild);
    await eye('hidden'); out.hidden = await pass(300, false);
    say = { ok: true, on: false, line: '', next: 0 }; await eye('visible'); await text(''); out.off = await face(p);
    out.quiet = await pass(600, false);
    say = { ok: true, on: true, line: '<div class="lw-line"><p>또 섰다</p></div>', next: 60 };
    const n = asks.length; await eye('hidden'); await eye('visible'); await text('또 섰다'); out.back = asks.length - n; out.on = await face(p);
    return out;
  },
  async parts() {
    const p = await open(URL_), out = { was: await face(p) };
    out.code = await elsewhere(p, 'on');
    await p.click('#ival [data-v-open="prio"]');
    const drawn = p.evaluate(() => new Promise(k => document.addEventListener('wd:parts', () => k(), { once: true })));
    await p.locator('.vp-in[data-vp-key="prio"] .vo[data-body]:not([aria-checked=true])').first().click();
    await drawn; out.now = await face(p);
    const n = asks.length; await p.waitForFunction(n => 1, n); await p.waitForResponse(r => r.url().endsWith('/watch') && r.request().method() === 'GET', { timeout: 6000 }); out.asked = asks.length - n;
    await p.click(B); await p.waitForFunction(() => !document.querySelector('[data-lw-at]').textContent); out.off = await face(p);
    return out;
  },
  async twice() {
    const p = await open(URL_), out = {};
    const got = p.waitForResponse(r => r.request().method() === 'POST');
    await p.click(B); await got; await p.waitForFunction(() => document.querySelector('[data-pact="id-watch"]').getAttribute('aria-pressed') === 'true', null, { polling: 5 });
    await p.evaluate(() => document.querySelector('[data-pact="id-watch"]').click()); await p.waitForTimeout(150); out.fast = [...posts];
    await p.waitForTimeout(500); await p.click(B); await p.waitForFunction(() => document.querySelector('[data-pact="id-watch"]').getAttribute('aria-pressed') === 'false'); out.slow = [...posts];
    return out;
  },
  /* 「그만 지켜본다」 막대가 서자마자 되돌리기를 누른다 */
  async undo() {
    const p = await open(URL_), is = v => p.waitForFunction(v => document.querySelector('[data-pact="id-watch"]').getAttribute('aria-pressed') === v, v);
    await p.click(B); await is('true'); await p.waitForTimeout(500);
    await p.evaluate(() => { new MutationObserver((_, o) => { const u = document.querySelector('body>.nx-toast button'); if (u) { o.disconnect(); u.click(); } }).observe(document.body, { childList: true, subtree: true }); });
    const back = p.waitForResponse(r => r.request().method() === 'POST' && r.request().postData().includes('act=undo'), { timeout: 3000 }).then(() => true, () => false);
    await p.click(B); const out = { sent: await back }; if (out.sent) await is('true'); out.now = await face(p);
    return out;
  },
  /* 마우스를 단추에 둔 채 — 글이 바뀌거나 쪽을 새로 받아도 툴팁이 창 밖으로 나가 쪽이 옆으로 밀리지 않는다 */
  async tip() {
    const p = await open(URL_), out = {}, over = () => p.evaluate(() => [document.documentElement.scrollWidth - innerWidth, getComputedStyle(document.querySelector('[data-pact="id-watch"]'), '::after').display]);
    const on = v => p.waitForFunction(v => document.querySelector('[data-pact="id-watch"]').getAttribute('aria-pressed') === v, v);
    await p.hover(B); await p.waitForTimeout(60); out.rest = await over(); await p.click(B); await on('true'); await p.waitForTimeout(500); out.on = await over();
    await p.reload(); await p.waitForTimeout(300); out.again = await over();
    await p.mouse.move(5, 5); await p.hover(B); await p.waitForTimeout(60); await p.click(B); await on('false'); await p.waitForTimeout(60); out.off = await over();      /* 짧은 글로 자리를 잡은 뒤 긴 글로 바뀐다 */
    return out;
  },
  async cells() {
    const p = await open(URL_, PHONE), out = {};
    const look = async () => { await p.waitForTimeout(80); return p.evaluate(() => ({ keys: [...document.querySelectorAll('.fabhere .fabcells .fabact')].map(c => c.getAttribute('data-fk')).sort(),
      row: [...document.querySelectorAll('.id-mwatch')].map(f => !f.hidden) })); };
    const add = k => p.evaluate(k => { const b = document.createElement('button'); b.type = 'button'; b.setAttribute('data-pact', 'id-' + k); b.setAttribute('data-pact-name', '답하기'); b.setAttribute('data-pact-icon', 'flag');
      document.querySelector('.id-hacts').appendChild(b); }, k), drop = k => p.evaluate(k => document.querySelector(`.id-hacts>[data-pact="id-${k}"]`).remove(), k);
    out.base = await look();
    for (const k of ['go', 'close', 'cu']) if (!out.base.keys.includes(k)) await add(k);
    out.ten = await look(); await drop('close'); out.nine = await look(); await drop('cu'); out.eight = await look();
    return out;
  },
  async menu() {
    const p = await open(URL_ + '/talk'), out = {}, row = () => p.evaluate(() => { const b = document.querySelector('.tk-menu [data-act=watch]'); return [b.getAttribute('aria-checked'), b.querySelector('.l').textContent, b.querySelector('.msr').classList.contains('msr--fill')]; });
    out.was = await row(); out.code = await elsewhere(p, 'off'); out.stale = await row();
    const n = asks.length, got = p.waitForResponse(r => r.url().endsWith('/watch') && r.request().method() === 'GET');
    await p.evaluate(() => { document.querySelector('.tk-menu').hidden = false; }); await got; await p.waitForTimeout(60);
    out.now = await row(); out.asked = asks.length - n;
    return out;
  },
};
try { console.log(JSON.stringify({ ...(await S[scene]()), errs, posts })); } finally { await b.close(); }
"""


@pytest.fixture
def run(live, conn, monkeypatch, tmp_path):  # noqa: F811
    """장면 하나를 돌린다 — 알림이 가는 가짜 폰 하나가 있다."""
    monkeypatch.setattr(notify, "enabled_sinks", lambda env=None, conn=None: ["app"])
    _phone(conn, "https://team.example", "p1")

    def go(scene, iid):
        js = tmp_path / "s.mjs"
        js.write_text(_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
        p = subprocess.run(["node", str(js), scene, live.base, str(iid)], capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr[-2500:]
        got = json.loads(p.stdout.strip().splitlines()[-1])
        assert got.pop("errs") == []
        return got
    return go


def test_asks_again_as_the_answer_says(run, conn):  # noqa: F811
    a = issue(conn)
    # 지금 켠다 — `NOW` 는 시험을 모을 때의 시각이라, 전체 시험에서 차례가 60초(`livewatch.LATE_SEC`) 넘어 오면 쪽이 「아직 안 섰다」(60초 간격)로 서서 첫 물음이 안 나간다(이슈 #20892)
    livewatch.start(conn, a, dt.datetime.now().replace(microsecond=0))
    got = run("ask", a)
    assert got["first"]["next"] == "3" and "폰에 세우는 중" in got["first"]["line"]
    assert (got["soon"], got["calm"], got["minute"], got["hidden"]) == (1, 0, 1, 0)
    assert got["same"] is True                                       # 같은 글을 다시 넣지 않는다
    assert (got["off"]["on"], got["off"]["line"], got["off"]["next"]) == ("false", "", "0") and got["quiet"] == 0
    assert got["back"] == 1 and got["on"]["on"] == "true" and got["on"]["line"] == "또 섰다"      # 꺼진 쪽도 다시 보이면 한 번 묻는다


def test_a_value_change_brings_the_line_with_the_button(run, conn):  # noqa: F811
    got = run("parts", issue(conn))
    assert got["code"] == 200 and got["was"]["on"] == "false"
    assert got["now"]["on"] == "true" and "폰에 세우는 중" in got["now"]["line"] and set(got["now"]["act"]) == {"off"}
    assert got["asked"] == 1 and (got["off"]["on"], got["off"]["line"]) == ("false", "")


def test_a_double_press_is_one_press(run, conn):  # noqa: F811
    got = run("twice", issue(conn))
    assert got["fast"] == ["on"] and got["slow"] == ["on", "off"]


def test_undo_pressed_at_once_is_not_swallowed(run, conn):  # noqa: F811
    got = run("undo", issue(conn))
    assert got["sent"] and got["posts"] == ["on", "off", "undo"] and got["now"]["on"] == "true"


def test_the_tooltip_stays_inside_when_its_words_change(run, conn):  # noqa: F811
    got = run("tip", issue(conn))
    assert [got[k] for k in ("rest", "on", "again", "off")] == [[0, "block"]] * 4


def test_cells_step_back_customer_first_then_watch(run, conn):  # noqa: F811
    got = run("cells", issue(conn))
    assert "watch" in got["base"]["keys"] and got["base"]["row"] == [False]
    all_ = {"talk", "pin", "go", "close", "edit", "more", "set", "cu", "done", "watch"}
    assert set(got["ten"]["keys"]) == all_ - {"cu", "watch"} and got["ten"]["row"] == [True]
    assert set(got["nine"]["keys"]) == all_ - {"cu", "close"} and got["nine"]["row"] == [False]
    assert set(got["eight"]["keys"]) == all_ - {"cu", "close"} and got["eight"]["row"] == [False]


def test_talk_menu_row_is_fresh_when_the_menu_opens(run, conn):  # noqa: F811
    a = issue(conn)
    livewatch.start(conn, a, NOW)
    got = run("menu", a)
    assert got["was"] == ["true", "그만 지켜보기", True] and got["code"] == 200 and got["stale"] == got["was"]
    assert got["now"] == ["false", "이 일 지켜보기", False] and got["asked"] == 1
