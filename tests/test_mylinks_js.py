"""설정 화면 「내 링크」·「켤 때 빠진 것」 카드의 브라우저 쪽(이슈 #20434 판 1) — `web/mylinks.js`.

진짜 콘솔 라우트(`LiveConsole`)와 시험 DB 위에서 브라우저로 돌린다. 포트 등록은 대역(`test_mylinks_view.ports`)이다. 물음은 셋이다:
화면을 새로 열지 않고 카드와 메뉴가 함께 바뀌나, 적다 만 글과 저장 안 한 설정 값이 남나, 포커스가 사라지지 않나.
Playwright·node 가 없으면 건너뛴다."""
import json
import os
import shutil
import subprocess

import pytest

import console
import desk
import mylinks
import ui
import helpers  # noqa: E402
from helpers import LiveConsole
from test_decpanel_js import PW, needs_browser
from test_my_menu import mine  # noqa: F401 — 픽스처다
from test_mylinks_view import _clean, conn, ports  # noqa: F401 — 픽스처다

pytestmark = needs_browser

_HEAD = r"""
import { chromium } from '__PW__';
const BASE = process.argv[2], out = {};
const DESK = { viewport: { width: 1280, height: 900 } }, PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function open(ctx, path = '/settings') {
  const page = await (await b.newContext(ctx)).newPage();
  page.errs = []; page.navs = 0;
  page.on('pageerror', (e) => page.errs.push(e.message));
  page.on('domcontentloaded', () => page.navs++);      // 새로 열림만 센다 — 시트가 쌓고 걷는 기록 칸(이슈 #20682)은 framenavigated 에 잡힌다
  await page.goto(BASE + path);
  return page;
}
const focus = (p) => p.evaluate(() => { const a = document.activeElement; return [a.tagName, a.getAttribute('data-a') || a.name || a.className].join(' '); });
const names = (p) => p.$$eval('#sec-links li[data-id] .lk-n', (l) => l.map((x) => x.textContent));
const rail = (p) => p.$$eval('aside.drawer a[data-ext]', (l) => l.map((x) => x.textContent));
const note = (p, t) => p.waitForFunction((t) => (document.querySelector('#sec-links .lk-note span:not(.msr)') || {}).textContent?.includes(t), t);
const row = (p, n) => p.locator('#sec-links li[data-id]', { has: p.locator('.lk-n', { hasText: n }) });
const NEW = '[data-form=new] ';
try {
"""
_TAIL = r"""
} catch (e) { out.error = String(e && e.stack || e); }
console.log(JSON.stringify(out));
await b.close();
"""


@pytest.fixture
def world(conn, ports, monkeypatch):  # noqa: F811
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    for i in range(3):
        mylinks.add(conn, f"도구 {i}", f"http://127.0.0.1:818{i}/", show=False)
    return conn


def _drive(tmp_path, js):
    f = tmp_path / "t.mjs"
    f.write_text((_HEAD + js + _TAIL).replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as con:
        p = subprocess.run([shutil.which("node"), str(f), con.base], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert "error" not in got, got["error"]
    return got


def test_actions_swap_card_and_menu_without_reload(world, tmp_path):
    """더하기(거절 → 붙이기 → 저장)·옮기기·지우기·되돌리기 — 카드와 레일이 함께 바뀌고 포커스가 남고 저장 안 한 설정 값이 산다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK), num = p.locator('form:has(.set-bar) input[type=number]').first();
      const v = String(+(await num.inputValue()) + 1); await num.fill(v);
      await p.click('.lk-add>summary'); await p.fill(NEW + '[name=name]', '새 도구'); await p.fill(NEW + '[name=url]', '127.0.0.1:8190/');
      await p.press(NEW + '[name=url]', 'Enter'); await p.waitForSelector(NEW + '[aria-invalid]'); out.bad = await focus(p);
      await p.click('[data-a=fix]'); await p.waitForFunction(() => !document.querySelector('[data-form=new] .lk-wayf').hidden);
      out.fixed = [await p.inputValue(NEW + '[name=url]'), await p.locator('#sec-links .lk-err').count(), await focus(p)];
      await p.click(NEW + '[type=submit]'); await note(p, '새 도구'); out.added = [await names(p), await rail(p), await focus(p)];
      await row(p, '새 도구').locator('summary').click(); await row(p, '새 도구').locator('[data-a=up]').click();
      await p.waitForFunction(() => document.querySelectorAll('#sec-links li[data-id] .lk-n')[2].textContent === '새 도구');
      out.moved = [await names(p), await focus(p)];
      await row(p, '새 도구').locator('[data-a=del]').click(); await note(p, '지웠다'); out.gone = await rail(p);
      await p.click('[data-a=undo]'); await note(p, '되돌렸다'); out.back = [await names(p), await rail(p)];
      out.kept = (await num.inputValue()) === v; out.navs = p.navs; out.errs = p.errs;
    """)
    old = ["도구 0", "도구 1", "도구 2"]
    moved = ["도구 0", "도구 1", "새 도구", "도구 2"]
    assert got["bad"] == "INPUT url" and got["fixed"] == ["http://127.0.0.1:8190/", 0, "INPUT url"]
    assert got["added"][0] == old + ["새 도구"] and got["added"][1][:4] == old + ["새 도구"] and "lk-note" in got["added"][2]
    assert got["moved"] == [moved, "BUTTON up"]
    assert got["gone"][:3] == old and "새 도구" not in got["gone"]
    assert got["back"][0] == moved and got["back"][1][:4] == moved
    assert got["kept"] and got["navs"] == 1 and got["errs"] == []
    assert mylinks.load(world)[2]["url"] == "http://127.0.0.1:8190/"


def test_undo_stays_until_it_is_used(world, tmp_path):
    """「되돌리기」는 화면을 떠날 때까지 남는다(결정 12) — 지운 뒤 옮기고 더해도 남고, 누르면 걷힌다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK), undo = () => p.locator('#sec-links [data-a=undo]').count();
      const first = (n) => p.waitForFunction((n) => document.querySelector('#sec-links li[data-id] .lk-n').textContent === n, n);
      await row(p, '도구 0').locator('summary').click(); await row(p, '도구 0').locator('[data-a=del]').click(); await note(p, '지웠다');
      await row(p, '도구 2').locator('summary').click(); await row(p, '도구 2').locator('[data-a=up]').click(); await first('도구 2'); out.moved = await undo();
      await p.click('.lk-add>summary'); await p.fill(NEW + '[name=name]', '새 도구'); await p.fill(NEW + '[name=url]', 'https://a.example/');
      await p.click(NEW + '[type=submit]'); await note(p, '새 도구'); out.added = [await undo(), await p.locator('#sec-links .lk-note').count()];
      await p.click('[data-a=undo]'); await note(p, '되돌렸다'); out.back = [await undo(), await names(p)]; out.errs = p.errs;
    """)
    assert got["moved"] == 1 and got["added"] == [1, 2]
    assert got["back"] == [0, ["도구 0", "도구 2", "도구 1", "새 도구"]] and got["errs"] == []


def test_typed_text_survives_other_actions_and_lost_answers(world, tmp_path):
    """다른 폼에 적다 만 글은 카드를 갈아도 남고, 「그만」만 버린다. 망이 끊기거나 JSON 이 아니면 지금 카드에 한 줄이 선다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK);
      await p.click('.lk-add>summary'); await p.fill(NEW + '[name=name]', '적다 만 글'); await p.fill(NEW + '[name=url]', 'https://a.example/x');
      await row(p, '도구 1').locator('summary').click(); await row(p, '도구 1').locator('[name=name]').fill('고치다 만 글');
      out.hold = await p.locator('#sec-links form[data-fresh-hold]').count();
      await row(p, '도구 1').locator('[data-a=up]').click(); await p.waitForFunction(() => document.querySelector('#sec-links li[data-id] .lk-n').textContent === '도구 1');
      const mine = row(p, '도구 1').locator('[name=name]');
      out.kept = [await mine.inputValue(), await p.inputValue(NEW + '[name=name]'), await p.inputValue(NEW + '[name=url]'), await focus(p)];
      await mine.focus(); await p.keyboard.press('Escape'); out.esc1 = await p.locator('#sec-links details[open]').count();
      await p.keyboard.press('Escape'); out.esc2 = [await p.locator('#sec-links details[open]').count(), await focus(p)];
      await p.keyboard.press('Enter'); out.again = await mine.inputValue();
      await row(p, '도구 1').locator('[data-a=close]').click(); out.cancel = [await mine.inputValue(), await focus(p), await p.locator('#sec-links form[data-fresh-hold]').count()];
      await p.route('**/settings/links/add', (r) => r.abort()); await p.click('.lk-add>summary'); await p.click(NEW + '[type=submit]');
      await p.waitForSelector('[data-lk-lost]'); out.lost = [await p.textContent('[data-lk-lost]'), await p.inputValue(NEW + '[name=name]'), await focus(p), await p.isVisible(NEW + '.lk-busy')];
      await p.unroute('**/settings/links/add'); await p.route('**/settings/links/add', (r) => r.fulfill({ status: 413, contentType: 'text/html', body: '<h1>x</h1>' }));
      await p.click(NEW + '[type=submit]'); await p.waitForFunction(() => document.querySelector('[data-lk-lost]').textContent.includes('413'));
      out.odd = [await p.locator('[data-lk-lost]').count(), await p.inputValue(NEW + '[name=name]')];
      await p.unroute('**/settings/links/add'); await p.click(NEW + '[type=submit]'); await note(p, '적다 만 글'); out.names = await names(p); out.errs = p.errs;
    """)
    assert got["hold"] == 2 and got["kept"] == ["고치다 만 글", "적다 만 글", "https://a.example/x", "BUTTON down"]
    assert got["esc1"] == 1 and got["esc2"][0] == 0 and got["esc2"][1].startswith("SUMMARY")
    assert got["again"] == "고치다 만 글" and got["cancel"][0] == "도구 1" and got["cancel"][1].startswith("SUMMARY") and got["cancel"][2] == 1
    assert "관제소의 답을 받지 못했다" in got["lost"][0] and got["lost"][1] == "적다 만 글" and "lk-note" in got["lost"][2] and not got["lost"][3]
    assert got["odd"] == [1, "적다 만 글"] and got["names"][-1] == "적다 만 글" and got["errs"] == []


def test_late_answer_does_not_take_the_focus(world, tmp_path):
    """답을 기다리는 동안 단추는 한 번만 보내고, 사람이 설정 칸으로 갔으면 포커스를 뺏지 않는다."""
    got = _drive(tmp_path, r"""
      const p = await open(DESK); let n = 0, let_go; const gate = new Promise((r) => { let_go = r; });
      await p.route('**/settings/links/add', async (r) => { n++; await gate; r.continue(); });
      await p.click('.lk-add>summary'); await p.fill(NEW + '[name=name]', '늦은 도구'); await p.fill(NEW + '[name=url]', 'https://a.example/');
      await p.click(NEW + '[type=submit]'); await p.waitForSelector(NEW + '.lk-busy'); out.busy = await focus(p);
      await p.click(NEW + '[type=submit]', { force: true });   // 잠긴 단추(`aria-disabled`)는 Playwright 가 풀릴 때까지 기다린다 — 사람은 그냥 누른다
      const num = p.locator('form:has(.set-bar) input[type=number]').first(), name = await num.getAttribute('name');
      await num.focus(); let_go(); await note(p, '늦은 도구'); out.focus = (await focus(p)) === 'INPUT ' + name; out.sent = n; out.names = await names(p);
    """)
    assert got["busy"].startswith("BUTTON") and got["focus"] and got["sent"] == 1 and got["names"].count("늦은 도구") == 1


def test_look_fills_state_and_keeps_focus(world, monkeypatch, tmp_path):
    """실린 뒤에 상태를 채운다. 이 PC 가 아닌 이름 주소는 「여는 길」의 처음 값을 「폰에서도 열기」로 골라 두되 고친 값으로 세지 않는다."""
    import showreg
    import mylinks_view
    real = mylinks.add(world, "이름 주소", "http://tool.example/", show=False)
    mylinks.add(world, "닫힌 도구", "http://127.0.0.1:8195/", show=True)
    monkeypatch.setattr(showreg, "check_live_cached", lambda row: "moved")
    monkeypatch.setattr(mylinks_view, "_judge", lambda url: (False, False) if "tool.example" in url else mylinks_view._quick(url))
    got = _drive(tmp_path, r"""
      const p = await open(DESK); await p.waitForSelector('#sec-links .lk-st.wr');
      out.badge = await row(p, '닫힌 도구').locator('.lk-st').textContent(); out.why = await row(p, '닫힌 도구').locator('.lk-why').textContent();
      out.via = await row(p, '이름 주소').locator('form').evaluate((f) => [f.querySelector('[name=via]:checked').value, f.querySelector('.lk-wayf').hidden, f.hasAttribute('data-fresh-hold'),
        [...f.querySelectorAll('[name=via]')].some((r) => r.checked !== r.defaultChecked)]);
    """)
    assert real["show"] == "" and "닫힘" in got["badge"] and "다시 잇는다" in got["why"]
    assert got["via"] == ["1", True, False, False]


def test_look_leaves_the_form_of_an_unread_row_alone(world, monkeypatch, tmp_path):
    """못 잰 행(`unread`)은 상태만 채운다 — 이 PC 인지 모르는 채라 「여는 길」의 처음 값을 고르지도, 감춘 것을 바꾸지도 않는다."""
    import mylinks_view
    mylinks.add(world, "이름 주소", "http://tool.example/", show=False)

    def judge(url):
        if "tool.example" in url:
            raise RuntimeError("못 잼")
        return mylinks_view._quick(url)
    monkeypatch.setattr(mylinks_view, "_judge", judge)
    got = _drive(tmp_path, r"""
      const p = await open(DESK), li = row(p, '이름 주소'); await li.locator('.lk-st.wr').waitFor({ state: 'attached' });
      out.badge = await li.locator('.lk-st').textContent();
      out.via = await li.locator('form').evaluate((f) => [f.querySelector('[name=via]:checked').value, f.querySelector('.lk-wayf').hidden, f.hasAttribute('data-fresh-hold')]);
    """)
    assert "확인 못 함" in got["badge"] and got["via"] == ["0", True, False]


def test_phone_sheet_shows_the_new_link_without_reload(world, mine, tmp_path):  # noqa: F811
    """폰 시트는 열 때마다 드로어를 읽는다. 바로가기 줄은 「최근·대화」 탭에 선다(이슈 #20677). 아래로 읽는 동안 접히는 하단 탭(`navhide`)은 사람처럼 위로 올려 꺼낸다."""
    mine(["/issues", "/merge", "/code", "/docs"])
    got = _drive(tmp_path, r"""
      const p = await open(PHONE);
      const sheet = async () => {
        await p.waitForFunction(() => { scrollTo(0, 0); return !document.body.classList.contains('navhide'); });
        await p.tap('nav .nmenu'); await p.tap('.sheet [data-smtab="talk"]'); await p.waitForSelector('.sheet a.sli');
        const l = await p.$$eval('.sheet a.sli[target=_blank]', (l) => l.map((x) => x.textContent));
        await p.tap('.sheet .smx'); await p.waitForSelector('.sheet a.sli', { state: 'hidden' }); return l; };
      out.before = await sheet();
      await p.tap('.lk-add>summary'); await p.fill(NEW + '[name=name]', '폰 도구'); await p.fill(NEW + '[name=url]', 'https://a.example/'); await p.tap(NEW + '[type=submit]');
      await note(p, '폰 도구'); out.after = await sheet(); out.navs = p.navs; out.errs = p.errs;
    """)
    assert got["before"][:3] == ["도구 0", "도구 1", "도구 2"] and got["after"][:4] == ["도구 0", "도구 1", "도구 2", "폰 도구"]
    assert got["navs"] == 1 and got["errs"] == []


def test_desk_shell_swaps_the_menu_of_the_top_document(world, monkeypatch, tmp_path):
    """한 창 여러 칸 셸 — 카드는 칸 문서에, 드로어는 위층 문서에 있다. 절이 새로 서거나 사라져도 새로 연 화면과 같은 자리다.

    시험의 기본은 셸 없음(루트 conftest `_plain_window`)이라 여기서 켠다."""
    ui.set_desk_window("tabs")
    desk.PLAIN = False             # conftest 가 시험이 끝나면 되돌린다
    monkeypatch.setattr(ui, "EXT_LINKS", [r for r in ui.EXT_LINKS if r[0].startswith("my-")])   # 플러그인이 낸 줄을 빼야 절이 비는 때가 생긴다
    for r in mylinks.load(world)[1:]:
        mylinks.remove(world, r["id"])
    got = _drive(tmp_path, r"""
      const p = await open(DESK, '/relay/up');
      const shell = async () => { await p.goto(BASE + '/settings?desk=1');
        await p.waitForFunction(() => window.wdDesk && wdDesk.tabs().length && wdDesk.tabs().every((t) => !t.loading));
        return (await p.$('#desk-slots iframe')).contentFrame(); };
      const menu = () => p.$$eval('aside.drawer>*', (l) => l.map((x) => x.textContent.trim()));
      let f = await shell(); const at = p.navs; out.pane = await f.locator('aside.drawer').count(); out.first = await rail(p);
      await f.locator('#sec-links li[data-id] summary').click(); await f.click('#sec-links [data-a=del]'); await note(f, '지웠다');
      out.none = await p.locator('aside.drawer [data-ext]').count(); await f.waitForSelector(NEW + '[name=name]');
      await f.fill(NEW + '[name=name]', '셸 도구'); await f.fill(NEW + '[name=url]', 'https://a.example/'); await f.click(NEW + '[type=submit]');
      await note(f, '셸 도구'); out.rail = await rail(p); out.head = await p.locator('aside.drawer div[data-ext]').count(); out.navs = p.navs - at;
      const live = await menu(); await shell(); out.same = JSON.stringify(live) === JSON.stringify(await menu()); out.errs = p.errs;
    """)
    assert got["pane"] == 0 and got["first"] == ["도구 0"] and got["none"] == 0
    assert got["rail"] == ["셸 도구"] and got["head"] == 1 and got["navs"] == 0 and got["same"] and got["errs"] == []
