"""설정 카드 「PC 에 붙기」의 손맛(이슈 #20898 작업 8) — 진짜 콘솔의 설정 화면을 브라우저로 열어 `web/termset.js` 를 돌린다.

카드와 `/settings/term/<일>` 은 진짜이고, 허락 받기의 걸음(`/term/pair/<걸음>`)만 브라우저 쪽에서 대신 답한다 — 답이 늦거나 끊기는 차례를 시험이 정하려는 것이다.
산 셸은 `termdoor` 의 대역이라 셸을 띄우지 않는다."""
import json
import os
import shutil
import subprocess

import pytest

import config
import defaults
import helpers
from test_termset_view import _db, _shell, act, clock, door, gate, shells, stand, term  # noqa: F401 — 픽스처

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
pytestmark = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")

_HEAD = r"""
import { chromium } from '__PW__';
const [BASE, COOKIE] = process.argv.slice(2), out = {}, errs = [];
const b = await chromium.launch(), ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
const at = COOKIE.indexOf('=');
await ctx.addCookies([{ name: COOKIE.slice(0, at), value: COOKIE.slice(at + 1), url: BASE }]);
const p = await ctx.newPage();
p.setDefaultTimeout(15000);
p.on('pageerror', (e) => errs.push(String(e)));
/* 허락 받기의 대역 — `say[걸음]` 이 답이고, `hold(걸음)` 이면 놓을 때까지 쥔다 */
const calls = [], held = {}, say = { open: { open: true, left: 300 }, seen: { open: true, left: 300, seen: null }, stop: { open: false }, enter: { s: 'none' } };
const hold = (s) => { let go; held[s] = new Promise((r) => { go = r; }); return () => { delete held[s]; go(); }; };
await p.route('**/term/pair/*', async (r) => {
  const s = r.request().url().split('/').pop(), now = say[s], wait = held[s];
  calls.push(s);
  if (wait) await wait;
  calls.push(s + '.');
  if (now === null) return r.abort().catch(() => {});
  return r.fulfill({ status: now.code || 200, contentType: 'application/json', body: JSON.stringify(now) }).catch(() => {});
});
const C = '#sec-term ', BOX = C + '[data-rx]', CODE = BOX + ' .tms-code', STOP = BOX + ' [data-act=rx-stop]', RX = C + '[data-act=rx]';
const vis = (s) => p.locator(s).first().isVisible();
const until = async (f, what) => { const end = Date.now() + 15000; while (Date.now() < end) { if (await f()) return; await new Promise((r) => setTimeout(r, 20)); } throw new Error('기다리다 지침: ' + what); };
const count = (s) => calls.filter((c) => c === s).length;
const foc = () => p.evaluate(() => { const e = document.activeElement; return e.getAttribute('data-act') || e.getAttribute('data-post') || e.name || e.id || e.tagName; });
const bad = () => p.locator(BOX + ' [data-rx-bad]').innerText();
const SEEN = (t, label = '새 폰') => ({ open: true, left: 300, seen: { at: t, left_tries: 2, label, way: 'domain' } });
const openBox = async () => { await p.click(RX); await p.waitForSelector(CODE, { state: 'visible' }); };
await p.goto(BASE + '/settings#sec-term');
await p.waitForSelector(C, { state: 'visible' });
await until(() => p.evaluate(() => !!window.wdKeep && !!window._termset), '스크립트');
try {
"""
_TAIL = r"""
} finally { await b.close(); }
out.errs = errs;
console.log(JSON.stringify(out));
"""


@pytest.fixture
def drive(act, tmp_path):  # noqa: F811
    def go(js):
        f = tmp_path / "t.mjs"
        f.write_text((_HEAD + js + _TAIL).replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
        r = subprocess.run([shutil.which("node"), str(f), act.term.door.live.base, act.term.cookie], capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stderr
        got = json.loads(r.stdout.strip().splitlines()[-1])
        assert got.pop("errs") == []
        return got
    go.act = act
    return go


# ── 그만(지적 3) ────────────────────────────────────────────────────────────

def test_a_lost_stop_keeps_the_box(drive):
    """못 닿은 「그만」은 닫은 것이 아니다 — 관제소는 아직 받고 있다."""
    got = drive("""
      await openBox();
      say.stop = null;
      await p.click(STOP);
      await until(() => count('stop.') === 1, '그만');
      await new Promise((r) => setTimeout(r, 200));
      out.box = await vis(BOX); out.bad = await bad(); out.open = await vis(RX); out.off = await p.getAttribute(STOP, 'aria-disabled');
      say.stop = { open: false };
      await p.click(STOP);
      await p.waitForSelector(BOX, { state: 'hidden' });
      out.end = [await vis(RX), await foc()];
    """)
    assert got["box"] is True and "그만두지 못했다" in got["bad"] and got["open"] is False and got["off"] is None
    assert got["end"] == [True, "rx"]


OLD = "await p.evaluate(() => { document.querySelector('#sec-term').dataset.old = 1; });\n"
SWAPPED = "await until(() => p.evaluate(() => !document.querySelector('#sec-term').dataset.old), '새 카드');\n"


def test_a_server_error_on_stop_keeps_the_box(drive):
    got = drive("""
      await openBox();
      say.stop = { code: 500 };
      await p.click(STOP);
      await until(() => count('stop.') === 1, '그만');
      await new Promise((r) => setTimeout(r, 200));
      out.box = await vis(BOX); out.bad = await bad();
    """)
    assert got["box"] is True and "그만두지 못했다" in got["bad"]


@pytest.mark.parametrize("code", [403, 404])
def test_a_refused_stop_redraws_the_card(drive, code):
    """다른 창에서 기능을 껐거나(404) 이 브라우저의 등록이 끊겼으면(403) 「아직 받고 있다」는 거짓이다."""
    got = drive("""
      await openBox();
      say.stop = { code: CODE_ };
    """.replace("CODE_", str(code)) + OLD + """
      await p.click(STOP);
    """ + SWAPPED + """
      await new Promise((r) => setTimeout(r, 200));
      out.box = await vis(BOX); out.text = await p.locator(C).innerText(); out.open = await vis(RX);
    """)
    assert got["box"] is False and "그만두지 못했다" not in got["text"] and got["open"] is True


def test_a_refused_stop_and_look_closes_the_box(drive):
    got = drive("""
      await openBox();
      await p.route('**/settings/term/look', (r) => r.fulfill({ status: 403, contentType: 'application/json', body: JSON.stringify({ error: '토큰이 맞지 않는다' }) }));
      say.stop = { code: 403 };
      await p.click(STOP);
      await p.waitForSelector(BOX, { state: 'hidden' });
      out.end = await p.locator(C + '[data-rx-end]').innerText(); out.open = await vis(RX);
    """)
    assert "받기가 닫혔다" in got["end"] and got["open"] is True


def test_the_closed_reason_stays_on_the_new_card_until_opened_again(drive):
    got = drive("""
      await openBox();
    """ + OLD + """
      say.seen = { open: false, left: 0, seen: null };
    """ + SWAPPED + """
      await new Promise((r) => setTimeout(r, 200));
      out.end = await p.locator(C + '[data-rx-end]').innerText();
      say.seen = { open: true, left: 300, seen: null };
      await openBox();
      out.again = await vis(C + '[data-rx-end]');
    """)
    assert "받기가 닫혔다" in got["end"] and got["again"] is False


def test_opening_again_waits_for_the_stop(drive):
    """늦게 닿은 「그만」이 새로 연 받기를 닫지 않게 — 답이 오기 전에는 다시 못 연다. 그사이 시간이 다 돼도 그렇다."""
    got = drive("""
      say.open = { open: true, left: 2 }; say.seen = { ...say.seen, left: 2 };
      await openBox();
      const go = hold('stop');
      await p.click(STOP);
      await p.locator(STOP).click({ force: true });
      await new Promise((r) => setTimeout(r, 3500));
      out.wait = [await vis(BOX), await vis(RX), count('stop'), await p.getAttribute(STOP, 'aria-disabled')];
      say.open = { open: true, left: 300 };
      go();
      await p.waitForSelector(BOX, { state: 'hidden' });
      await openBox();
      await until(() => count('open.') === 2, '다시 열기');
      out.order = calls.filter((c) => /^(stop|open)/.test(c));
      out.off = await p.getAttribute(STOP, 'aria-disabled');
    """)
    assert got == {"wait": [True, False, 1, "true"], "order": ["open", "open.", "stop", "stop.", "open", "open."], "off": None}


def test_opening_waits_even_when_the_box_closed_first(drive):
    """「허락」의 답이 먼저 와 상자가 접혀도, 떠 있는 「그만」이 끝나기 전에는 새로 안 연다."""
    got = drive("""
      say.seen = SEEN(100); say.enter = { s: 'ok' };
      await openBox();
      await p.fill(CODE, '123456');
      const enter = hold('enter'), stop = hold('stop');
      await p.press(CODE, 'Enter');
      await p.click(STOP);
      await until(() => count('stop') === 1, '그만');
      enter();
      await p.waitForSelector(BOX, { state: 'hidden' });
      await until(() => p.evaluate(() => document.activeElement.matches('[data-act=rx]')), '카드가 갈림');
      await p.click(RX);
      await new Promise((r) => setTimeout(r, 400));
      out.wait = [count('open'), await vis(BOX)];
      stop();
      await p.waitForSelector(BOX, { state: 'visible' });
      out.order = calls.filter((c) => /^(stop|open)/.test(c));
    """)
    assert got == {"wait": [1, False], "order": ["open", "open.", "stop", "stop.", "open", "open."]}


# ── 끄기를 물을 때(지적 4) ──────────────────────────────────────────────────

def test_asking_to_turn_off_keeps_the_typed_digits(drive):
    drive.act.term.near("open")                     # 카드를 다시 그릴 때 받기가 열려 있어야 한다
    drive.act.shells.append(_shell("lg"))
    got = drive("""
      say.seen = SEEN(100);
      await p.waitForSelector(CODE, { state: 'visible' });                 /* 열린 받기라 상자가 저절로 선다 */
      await p.fill(CODE, '123');
      await p.click(C + '[data-post=off]');
      await p.waitForSelector(C + '[data-post=off].dg', { state: 'visible' });
      out.ask = [await vis(BOX), await p.inputValue(CODE)];
      await p.click(C + '[data-act=off-no]');
      out.no = [await vis(BOX), await p.inputValue(CODE)];
      await p.click(C + '[data-post=off]');
      await p.click(C + '[data-post=off].dg');
      await p.waitForSelector(C + '[data-post=on]', { state: 'visible' });
      const n = calls.length;
      await new Promise((r) => setTimeout(r, 2500));
      out.off = [await p.locator(BOX).count(), calls.length - n, await foc()];
    """)
    assert got == {"ask": [True, "123"], "no": [True, "123"], "off": [0, 0, "on"]}


# ── 늦은 답(지적 5) ─────────────────────────────────────────────────────────

def test_a_late_look_does_not_wipe_the_wrong_number(drive):
    got = drive("""
      say.seen = SEEN(100);
      await openBox();
      await until(async () => (await p.locator(BOX).innerText()).includes('새 폰'), '새 폰');
      const go = hold('seen'), n = count('seen');
      await until(() => count('seen') > n, '다음 물음');                     /* 이 답은 숫자를 보내기 전의 형편이다 */
      say.enter = { s: 'no', open: true, left_tries: 2 };
      say.seen = { open: true, left: 300, seen: null };
      await p.fill(CODE, '111111');
      await p.press(CODE, 'Enter');
      await until(async () => (await bad()).includes('숫자가 다르다'), '틀림');
      const done = count('seen.');
      go();
      await until(() => count('seen.') > done, '늦은 답');
      await new Promise((r) => setTimeout(r, 200));
      out.late = await bad();
      await until(() => count('seen.') > done + 1, '그다음 물음');
      out.still = await bad();
      say.seen = SEEN(200, '둘째 폰');
      await until(async () => (await p.locator(BOX).innerText()).includes('둘째 폰'), '둘째 폰');
      out.fresh = [await p.locator(BOX + ' [data-rx-bad]').isVisible(), await p.inputValue(BOX + ' .tms-dn')];
    """)
    assert "숫자가 다르다" in got["late"] and "숫자가 다르다" in got["still"] and got["fresh"] == [False, "둘째 폰"]


# ── 다른 데서 닫힘(지적 6) ──────────────────────────────────────────────────

@pytest.mark.parametrize("inside", [True, False])
def test_closed_elsewhere_keeps_the_focus(drive, inside):
    """상자 안을 쓰고 있었으면 「기기 허락하기」로 가고, 다른 데를 쓰고 있었으면 안 뺏는다."""
    got = drive("""
      await openBox();
      if (!INSIDE) await p.evaluate(() => { const i = document.createElement('input'); i.id = 'else'; document.querySelector('#sec-term').before(i); i.focus(); });
      await p.evaluate(() => { document.querySelector('#sec-term').dataset.old = 1; });
      say.seen = { open: false, left: 0, seen: null };
      await until(() => p.evaluate(() => !document.querySelector('#sec-term').dataset.old), '새 카드');
      await new Promise((r) => setTimeout(r, 100));
      out.foc = await foc(); out.box = await vis(BOX);
    """.replace("INSIDE", json.dumps(inside)))
    assert got == {"foc": "rx" if inside else "else", "box": False}


# ── 도메인 닫고 열기(지적 1) ────────────────────────────────────────────────

PICK = "const D = C + 'select[name=term_domain]', was = () => p.locator('#sec-term [data-pick]').first().locator('.tms-was').innerText();\n"


def test_the_direct_address_closes_and_opens_the_domain(drive):
    got = drive(PICK + """
      await p.selectOption(D, '0');
      await until(async () => (await was()).includes('전 값 연다'), '닫음');
      await p.reload();
      await until(() => p.evaluate(() => !!window.wdKeep && !!window._termset), '스크립트');
      out.shut = await p.inputValue(D);
      await p.selectOption(D, '1');
      await until(async () => (await was()).includes('전 값 안 연다'), '열음');
      await p.route('**/settings/term/domain', (r) => r.abort());
      await p.selectOption(D, '0');
      await until(async () => (await was()).includes('저장하지 못했다'), '못 닫음');
      out.lost = await p.inputValue(D);
    """)
    assert got == {"shut": "0", "lost": "1"} and _db(lambda c: defaults.get(c, "term.domain")) is True


def test_the_domain_asks_before_it_closes_and_cannot_open(drive, monkeypatch):
    """도메인에서는 닫기 전에 도로 여는 자리를 말하고, 닫힌 뒤에는 고르개가 없다."""
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    got = drive(PICK + """
      const ASK = C + '[data-domain-ask]', posts = [];
      p.on('request', (r) => { if (r.method() === 'POST' && /settings/.test(r.url())) posts.push(r.url().split('/').pop()); });
      await p.selectOption(D, '0');
      await p.waitForSelector(ASK, { state: 'visible' });
      out.ask = [await p.inputValue(D), await foc(), posts.length, (await p.innerText(ASK)).includes('다시 여는 것은 직접 주소로 연 관제소에서만 한다')];
      await p.click(ASK + ' [data-act=domain-no]');
      out.no = [await vis(ASK), await foc(), posts.length];
      await p.selectOption(D, '0');
      await p.click(ASK + ' [data-post=domain]');
      await p.waitForSelector(C + '[data-domain-shut]', { state: 'visible' });
      out.shut = [await p.locator(D).count(), await p.evaluate(() => document.activeElement.matches('[data-domain-shut] a')), posts.join()];
    """)
    assert got == {"ask": ["1", "domain", 0, True], "no": [False, "term_domain", 0], "shut": [0, True, "domain"]}
    assert _db(lambda c: defaults.get(c, "term.domain")) is False
