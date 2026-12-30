"""규칙 화면의 손맛(이슈 #20293 판 2 Task 9) — 거르기 이월, 맡기기 폼(빈 글 끄기·10초 유예·보낸 뒤 카드), 입구 열기.

진짜 콘솔 라우트(`LiveConsole`)와 시험 DB 위에서 브라우저로 `web/rules.js`·`web/swipe.js`·`web/rowpanel.js`·`web/keys.js` 를
함께 돌린다(`tests/test_batch_js_2310.py` 꼴). 이슈가 만들어졌는지는 화면 밖에서 시험 DB 를 따로 읽어 잰다 — 화면이 「맡겼다」 해도
서버에 안 닿았으면 거짓이다.
"""
import json
import os
import shutil
import subprocess
import time

import pytest

import repos
import tracker
import helpers  # noqa: E402
from helpers import LiveConsole
from test_rules import LIM, world  # noqa: F401
from test_rules_fix import _fake_launch

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
needs_browser = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")

OVER = "p-over:~/git/bb/src/CLAUDE.md"
TITLE = "규칙 고치기: src/CLAUDE.md 상한 넘음"
PREFILL = "12,001/12,000자다"
SUB = "src 아래 규칙으로 나눈다"


@pytest.fixture
def screen(world, monkeypatch):  # noqa: F811
    """판 1 의 가짜 홈(저장소 aa·bb·cc)에 bb 를 등록 저장소로 — `/rules?repo=bb` 가 선다. 세션 발사는 대역."""
    import console
    c = tracker.connect()
    repos.add(c, "bb", github="", base="main", label="비비")
    c.close()
    _fake_launch(monkeypatch)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    return world


_HEAD = r"""
import { chromium } from '__PW__';
const BASE = process.argv[2], out = {};
const DESK = { viewport: { width: 1280, height: 900 } };
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 };
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(f){ for (let i = 0; i < 100; i++) { if (await f()) return true; await wait(30); } return false; }
async function open(opts, path){
  const ctx = await b.newContext(opts), page = await ctx.newPage(), posts = [];
  page.on('request', (r) => { if (r.method() === 'POST' && /\/rules\/fix$/.test(r.url())) posts.push(Object.fromEntries(new URLSearchParams(r.postData() || ''))); });
  page.on('pageerror', (e) => { out.error = String(e); });
  await page.clock.install();
  await page.goto(BASE + (path || '/rules?repo=bb'));
  await page.clock.runFor(300);
  return { ctx, page, posts };
}
const ROW = (k) => `.rp-row[data-key="${k}"]`;
const PANEL = '.rp-panel:not([hidden])';
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.nx-toast'); return t ? t.textContent : null; });
const goText = (page, sel) => page.evaluate((s) => { const x = document.querySelector(s + ' [data-ru-go]'); return x ? x.lastChild.nodeValue : null; }, sel);
const goOff = (page, sel) => page.evaluate((s) => document.querySelector(s + ' [data-ru-go]').disabled, sel);
const seen = (page, sel) => page.evaluate((s) => { const x = document.querySelector(s); return !!x && x.getClientRects().length > 0 && !x.hidden; }, sel);
/* 거른 뒤 보이는 줄 열쇠 */
const rows = (page) => page.evaluate(() => [...document.querySelectorAll('[data-ru-list] [data-title]')].filter((r) => !r.hidden).map((r) => r.dataset.key));
/* 조각 다시 받기 — 뿌리를 갈아 끼운다(web/frag.js 와 같은 일) */
const reload = (page) => page.evaluate(async () => {
  const h = await (await fetch('/rules/list?repo=bb')).text(), t = document.createElement('template'); t.innerHTML = h.trim();
  document.querySelector('[data-ru-list]').replaceWith(t.content.querySelector('[data-ru-list]'));
});
const fire = (page, sel) => page.evaluate((s) => document.querySelector(s).click(), sel);
try {
"""
_TAIL = r"""
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _drive(tmp_path, js):
    f = tmp_path / "t.mjs"
    f.write_text((_HEAD + js + _TAIL).replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as con:
        p = subprocess.run([shutil.which("node"), str(f), con.base], capture_output=True, text=True, timeout=150)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert "error" not in got, got["error"]
    return got


def _made():
    """시험 DB 에서 규칙 화면이 만든 이슈 — `(제목, 본문)` 목록."""
    c = tracker.connect()
    try:
        return [(r["title"], r["body"]) for r in c.execute(
            "SELECT title, body FROM issue WHERE (','||tags||',') LIKE '%,from:rules,%' ORDER BY id")]
    finally:
        c.close()


# ── 이월(C9) — 거르기 칸 ──────────────────────────────────────────────────

@needs_browser
def test_filter_survives_a_fragment_swap_and_opens_the_folds_that_hit(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { page } = await open(DESK), box = '.ru-bar [data-wd-filter]';
      await page.fill(box, 'src'); await page.clock.runFor(400);
      out.src = await rows(page);
      await reload(page); await page.clock.runFor(400);
      out.swapped = await rows(page);
      await page.fill(box, ''); await page.clock.runFor(400);
      // 묶음 — 기준 안 나머지는 닫혀 있다. 맞는 줄이 있으면 열리고, 글을 지우면 우리가 연 것만 닫힌다
      await page.evaluate(() => { document.querySelector('details.ru-common').open = true; });
      out.shut = await page.evaluate(() => document.querySelector('details.ru-rest').open);
      await page.fill(box, 'notes/a'); await page.clock.runFor(400);
      out.opened = await page.evaluate(() => [document.querySelector('details.ru-rest').open, document.querySelector('details.ru-rest').hasAttribute('data-ru-opened')]);
      await page.fill(box, ''); await page.clock.runFor(400);
      out.cleared = await page.evaluate(() => [document.querySelector('details.ru-rest').open, document.querySelector('details.ru-common').open]);
    """)
    assert got["src"] == [OVER, "f-sub-~/git/bb/src/CLAUDE.md"]
    assert got["swapped"] == got["src"]                       # 조각을 다시 받아도 거른 채다
    assert got["shut"] is False
    assert got["opened"] == [True, True]
    assert got["cleared"] == [False, True]                    # 연 것만 닫힌다 — 사람이 연 공통 몫은 그대로


@needs_browser
def test_phone_find_row_stands_and_folds_away(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { page } = await open(PHONE);
      const find = () => page.evaluate(() => document.body.classList.contains('ru-find'));
      out.before = await find();
      await fire(page, '[data-pact="filter"]'); await page.clock.runFor(100);
      out.open = [await find(), await page.evaluate(() => document.activeElement.matches('[data-wd-filter]'))];
      await page.click('[data-ru-close]'); await page.clock.runFor(100);
      out.shut = await find();
    """)
    assert got["before"] is False and got["open"] == [True, True] and got["shut"] is False


# ── 맡기기 폼 — 빈 글 끄기 ────────────────────────────────────────────────

@needs_browser
def test_problem_panel_prefills_and_empty_text_turns_the_button_off(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { page } = await open(DESK), ta = PANEL + ' textarea[name=text]';
      await page.click(ROW('__OVER__') + ' .rp-t'); await page.clock.runFor(100);
      out.prefill = await page.inputValue(ta);
      out.on = !(await goOff(page, PANEL));
      out.hintHidden = !(await seen(page, PANEL + ' [data-ru-empty]'));
      await page.fill(ta, ''); await page.clock.runFor(50);
      out.empty = [await goOff(page, PANEL), await seen(page, PANEL + ' [data-ru-empty]')];
      await page.fill(ta, '  \n '); await page.clock.runFor(50);
      out.blank = await goOff(page, PANEL);                              // 공백만도 빈 글이다
      await page.fill(ta, '나눈다'); await page.clock.runFor(50);
      out.again = [!(await goOff(page, PANEL)), await seen(page, PANEL + ' [data-ru-empty]')];
    """.replace("__OVER__", OVER))
    assert PREFILL in got["prefill"] and got["on"] and got["hintHidden"]
    assert got["empty"] == [True, True] and got["blank"] is True and got["again"] == [True, False]


# ── 맡기기 폼 — 10초 유예·바로 보내기·보낸 뒤 카드 ─────────────────────────────

@needs_browser
def test_ctrl_enter_waits_then_second_press_sends_and_card_takes_the_form(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { page, posts } = await open(DESK), ta = PANEL + ' textarea[name=text]';
      await page.click(ROW('__OVER__') + ' .rp-t'); await page.clock.runFor(100);
      await page.fill(ta, '__SUB__'); await page.focus(ta);
      await page.keyboard.press('Control+Enter'); await page.clock.runFor(100);
      out.first = [await toast(page), await goText(page, PANEL), posts.length];
      await page.keyboard.press('Control+Enter'); await page.clock.runFor(100);      // 빠른 둘째 — 엔진이 무시한다(판단 20)
      out.fast = posts.length;
      await page.clock.runFor(700);
      await page.keyboard.press('Control+Enter');
      out.sent = await until(async () => await page.evaluate((s) => !!document.querySelector(s + ' .ru-sent'), PANEL));
      out.posts = posts.length;
      out.card = await page.evaluate((s) => document.querySelector(s + ' .ru-sent').textContent, PANEL);
      out.focus = await page.evaluate(() => document.activeElement.textContent);
      out.href = await page.evaluate(() => new URL(document.activeElement.getAttribute('href'), location.href).pathname);
      out.mark = await page.evaluate((k) => document.querySelector(`.rp-row[data-key="${k}"] .rp-tail .ru-mark`)?.textContent, '__OVER__');
      out.formsLeft = await page.evaluate((k) => document.querySelectorAll(`form[data-ru-fix][data-row-key="${k}"]`).length, '__OVER__');
    """.replace("__OVER__", OVER).replace("__SUB__", SUB))
    assert "되돌리기" in got["first"][0] and got["first"][1] == "보내는 중 — 한 번 더 누르면 바로" and got["first"][2] == 0
    assert got["fast"] == 0 and got["sent"] is True and got["posts"] == 1
    assert "맡겼다 ·" in got["card"] and "비비 이슈 #" in got["card"] and TITLE in got["card"]
    assert "세션이 떴다 — 고쳐서 머지 큐로 보낸다" in got["card"]
    assert "이슈로" in got["focus"] and got["href"].startswith("/issues/")
    assert got["mark"] == "맡김" and got["formsLeft"] == 0
    made = _made()
    assert len(made) == 1 and made[0][0] == TITLE and SUB in made[0][1] and PREFILL not in made[0][1]


@needs_browser
def test_enter_primary_from_the_panel_sends_the_edited_text_not_the_prefill(screen, tmp_path):
    """판의 주 동작(Enter)은 줄 원본 폼의 단추를 누른다 — 판에서 고친 글이 원본에 거울로 가 있어야 그 글이 나간다."""
    got = _drive(tmp_path, r"""
      const { page, posts } = await open(DESK), ta = PANEL + ' textarea[name=text]';
      await page.click(ROW('__OVER__') + ' .rp-t'); await page.clock.runFor(100);
      await page.fill(ta, '__SUB__');
      await page.evaluate(() => document.activeElement.blur());                  // 글 칸 밖 — Enter 는 판의 주 동작이다
      await page.keyboard.press('Enter'); await page.clock.runFor(100);
      out.toast = await toast(page);
      out.panelOpen = await seen(page, PANEL);
      await page.clock.runFor(10500);
      out.sent = await until(() => posts.length === 1);
      out.text = posts[0] && posts[0].text;
    """.replace("__OVER__", OVER).replace("__SUB__", SUB))
    assert "되돌리기" in got["toast"] and got["sent"] is True and got["text"] == SUB
    made = _made()
    assert len(made) == 1 and SUB in made[0][1] and PREFILL not in made[0][1]


@needs_browser
def test_leaving_sends_by_beacon_and_the_card_survives_without_an_answer(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { page } = await open(DESK), ta = PANEL + ' textarea[name=text]';
      await page.click(ROW('__OVER__') + ' .rp-t'); await page.clock.runFor(100);
      await page.fill(ta, '__SUB__'); await page.focus(ta);
      await page.keyboard.press('Control+Enter'); await page.clock.runFor(100);
      await page.evaluate(() => esqSwipe.leave());                                // 떠나는 길 — 답을 못 받는 beacon
      out.card = await until(async () => await page.evaluate((s) => !!document.querySelector(s + ' .ru-sent'), PANEL));
      out.text = await page.evaluate((s) => document.querySelector(s + ' .ru-sent').textContent.trim(), PANEL);
      out.link = await page.evaluate((s) => !!document.querySelector(s + ' .ru-sent a'), PANEL);
    """.replace("__OVER__", OVER).replace("__SUB__", SUB))
    assert got["card"] is True and got["link"] is False
    assert "맡겼다 — 이슈 화면에서 확인한다" in got["text"]
    for _ in range(100):                                                           # beacon 은 화면 밖에서 늦게 닿는다
        if _made():
            break
        time.sleep(0.05)
    assert [t for t, _b in _made()] == [TITLE]


@needs_browser
@pytest.mark.parametrize("key", [OVER, "entry-add"])
@pytest.mark.parametrize("pick", ["edit", "allow", "fail"])
def test_left_while_the_notice_is_up(screen, tmp_path, key, pick):
    """떠나며 낸 글을 서버가 비밀값이라 거절했다(이슈 #20765) — 「고쳐 쓴다」면 카드를 걷고 폼과 글이 돌아온다. 「그대로」면 한 번 더 나가고, 그것마저 안
    나가면 역시 돌아온다."""
    got = _drive(tmp_path, r"""
      const { ctx, page, posts } = await open(DESK), K = '__KEY__', P = '__PICK__', ta = PANEL + ' textarea[name=text]';
      let n = 0; await ctx.route('**/rules/fix', (r) => (++n === 1 || P === 'fail') ? r.fulfill({ status: 422, contentType: 'application/json', body: '{"ok":false,"error":"막힘"}' }) : r.continue());
      await page.evaluate(() => { window.wdSecret = { check: () => new Promise((r) => { window.__tell = r; }) }; });
      if (K === 'entry-add') await page.evaluate(() => document.querySelector('[data-ru-open=entry-add]').click()); else await page.click(ROW(K) + ' .rp-t');
      await page.clock.runFor(100); await page.fill(ta, '__SUB__'); await page.focus(ta);
      await page.keyboard.press('Control+Enter'); await page.clock.runFor(100); await page.evaluate(() => esqSwipe.leave());
      out.card = await until(() => page.evaluate((s) => !!document.querySelector(s + ' .ru-sent'), PANEL));
      await page.evaluate((a) => window.__tell(a), P === 'edit' ? 'edit' : 'allow'); await wait(600); await page.clock.runFor(100);
      out.n = posts.length; out.after = await page.evaluate((s) => !!document.querySelector(s + ' .ru-sent'), PANEL);
      out.mark = await page.evaluate(() => document.querySelectorAll('.ru-mark').length);
      if (P !== 'allow') {
        out.back = [await page.inputValue(ta), await goText(page, PANEL), await goOff(page, PANEL), await page.evaluate((s) => document.querySelector(s).readOnly, ta)];
        out.orig = await page.evaluate((k) => document.querySelector(`.rp-row[data-key="${k}"] textarea[name=text]`).value, K);
      }
    """.replace("__KEY__", key).replace("__PICK__", pick).replace("__SUB__", SUB))
    assert got["card"] is True and got["n"] == (1 if pick == "edit" else 2), got
    if pick == "allow":
        assert got["after"] is True and len(_made()) == 1, got
    else:
        assert got["after"] is False and got["mark"] == 0 and got["back"] == [SUB, "맡기기", False, False] and got["orig"] == SUB and _made() == [], got


@needs_browser
def test_refusal_puts_the_button_back_and_keeps_the_text(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { ctx, page, posts } = await open(DESK), ta = PANEL + ' textarea[name=text]';
      await ctx.route('**/rules/fix', (r) => r.fulfill({ status: 400, contentType: 'application/json', body: JSON.stringify({ ok: false, error: '이슈를 둘 저장소를 모른다' }) }));
      await page.click(ROW('__OVER__') + ' .rp-t'); await page.clock.runFor(100);
      await page.fill(ta, '__SUB__'); await page.focus(ta);
      await page.keyboard.press('Control+Enter'); await page.clock.runFor(10500);
      out.said = await until(async () => /저장소를 모른다/.test(await toast(page) || ''));
      out.toast = await toast(page);
      out.back = [await goText(page, PANEL), await goOff(page, PANEL), await page.inputValue(ta), await page.evaluate((s) => document.querySelector(s).readOnly, ta)];
      out.card = await page.evaluate(() => !!document.querySelector('.ru-sent'));
    """.replace("__OVER__", OVER).replace("__SUB__", SUB))
    assert got["said"] is True and "이슈를 둘 저장소를 모른다" in got["toast"]
    assert got["back"] == ["맡기기", False, SUB, False] and got["card"] is False
    assert _made() == []


# ── 입구 — 규칙 추가·점검 맡기기 ─────────────────────────────────────────────

@needs_browser
def test_add_entry_opens_with_focus_and_place_picker_drives_the_form(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { page } = await open(DESK), P = PANEL, ta = P + ' textarea[name=text]';
      out.hidden0 = await page.evaluate(() => document.querySelector('.rp-row[data-key="entry-add"]').hidden);
      await page.click('.ru-bar [data-ru-open="entry-add"]'); await page.clock.runFor(100);
      out.open = [await seen(page, P), await page.evaluate(() => document.activeElement.matches('.rp-panel textarea[name=text]')),
                  await page.evaluate(() => document.querySelector('.rp-row[data-key="entry-add"]').hidden)];
      out.empty = [await goOff(page, P), await seen(page, P + ' [data-ru-empty]')];
      await page.fill(ta, '새 규칙'); await page.clock.runFor(50);
      out.typed = !(await goOff(page, P));
      // 자리를 고르면 「이슈가 생긴다」 줄의 저장소 이름이 그 자리 것으로 바뀐다
      out.to = [];
      for (const v of ['auto', 'repo', 'memory', 'global', 'sub']) {
        await page.click(`${P} input[name=place][value=${v}]`); await page.clock.runFor(30);
        out.to.push([v, await page.evaluate((s) => document.querySelector(s + ' [data-ru-toname]').textContent, P)]);
      }
      // 하위 폴더 — 폴더 칸이 서고 비어 있는 동안 단추가 꺼진다
      out.sub = [await seen(page, P + ' [data-ru-folder]'), await goOff(page, P)];
      await page.fill(P + ' input[name=folder]', 'web/ui'); await page.clock.runFor(50);
      out.folder = !(await goOff(page, P));
      await page.click(`${P} input[name=place][value=repo]`); await page.clock.runFor(30);
      out.leftSub = [await seen(page, P + ' [data-ru-folder]'), !(await goOff(page, P))];
      await page.click(P + ' .rp-x'); await page.clock.runFor(400);
      out.closed = [await seen(page, P), await page.evaluate(() => document.querySelector('.rp-row[data-key="entry-add"]').hidden)];
    """)
    assert got["hidden0"] is True and got["open"] == [True, True, False]
    assert got["empty"] == [True, True] and got["typed"] is True
    assert got["to"] == [["auto", "비비"], ["repo", "홈"], ["memory", "홈"], ["global", "홈"], ["sub", "비비"]]
    assert got["sub"] == [True, True] and got["folder"] is True
    assert got["leftSub"] == [False, True]
    assert got["closed"] == [False, True]                      # 판을 닫으면 입구 줄은 다시 숨는다


@needs_browser
def test_add_entry_keeps_the_list_place_and_is_reusable_after_sending(screen, tmp_path):
    """입구 줄은 목록 끝에 숨어 있다 — 열어도 목록이 끝으로 굴러가지 않고, 닫으면 초점이 연 단추로 돌아오며, 한 번 맡긴 뒤 다시 열면
    카드가 아니라 빈 폼이 선다(규칙 둘을 연달아 넣는 장면, 머지 전 리뷰)."""
    got = _drive(tmp_path, r"""
      const { page } = await open({ viewport: { width: 1280, height: 360 } }), P = PANEL, ta = P + ' textarea[name=text]';
      const btn = '.ru-bar [data-ru-open="entry-add"]';
      out.tall = await page.evaluate(() => document.documentElement.scrollHeight > innerHeight + 100);
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.click(btn); await page.clock.runFor(100);
      out.y = await page.evaluate(() => window.scrollY);
      await page.fill(ta, '첫 규칙'); await page.focus(ta);
      await page.keyboard.press('Control+Enter'); await page.clock.runFor(700);
      await page.keyboard.press('Control+Enter');
      out.sent = await until(async () => await page.evaluate((s) => !!document.querySelector(s + ' .ru-sent'), P));
      await page.click(P + ' .rp-x'); await page.clock.runFor(400);
      out.back = [await page.evaluate((b) => document.activeElement === document.querySelector(b), btn), await page.evaluate(() => window.scrollY)];
      await page.click(btn); await page.clock.runFor(100);
      out.again = [await seen(page, ta), await page.evaluate((s) => !!document.querySelector(s + ' .ru-sent'), P),
                   await page.inputValue(ta), await goOff(page, P), await goText(page, P)];
    """)
    assert got["tall"] is True and got["y"] == 0
    assert got["sent"] is True and got["back"] == [True, 0]
    assert got["again"] == [True, False, "", True, "맡기기"]
    assert [t for t, _ in _made()] == ["규칙 추가: 첫 규칙"]


@needs_browser
def test_audit_entry_undo_sends_nothing(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { page, posts } = await open(DESK), P = PANEL;
      await page.click('.ru-bar [data-ru-open="entry-audit"]'); await page.clock.runFor(100);
      out.prefill = (await page.inputValue(P + ' textarea[name=text]')).length > 10;
      await page.click(P + ' [data-ru-go]'); await page.clock.runFor(100);
      out.toast = await toast(page);
      await page.click('.nx-toast button'); await page.clock.runFor(11000); await wait(150);
      out.after = [posts.length, await goText(page, P), await page.evaluate((s) => document.querySelector(s + ' textarea').readOnly, P)];
    """)
    assert got["prefill"] is True and "되돌리기" in got["toast"]
    assert got["after"] == [0, "맡기기", False]
    assert _made() == []


@needs_browser
def test_orphan_group_button_opens_its_entry(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { page } = await open(DESK);
      await page.click('details.ru-common > summary'); await page.click('details.ru-grp > summary');
      await page.click('[data-ru-open^="entry-orphan-"]'); await page.clock.runFor(100);
      out.open = [await seen(page, PANEL), await page.evaluate(() => document.activeElement.matches('.rp-panel textarea[name=text]'))];
      await page.keyboard.press('Escape'); await page.keyboard.press('Escape'); await page.clock.runFor(400);   // 첫 Esc 는 글 칸에서 나온다
      out.hidden = await page.evaluate(() => document.querySelector('.rp-row[data-key^="entry-orphan-"]').hidden);
    """)
    assert got["open"] == [True, True] and got["hidden"] is True


@needs_browser
def test_j_never_lands_on_a_hidden_entry_row(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { page } = await open(DESK);
      await page.evaluate(() => document.body.focus());
      out.keys = [];
      for (let i = 0; i < 40; i++) {
        await page.keyboard.press('j'); await page.clock.runFor(30);
        out.keys.push(await page.evaluate(() => document.activeElement.getAttribute('data-key')));
      }
    """)
    keys = [k for k in got["keys"] if k]
    assert len(set(keys)) >= 5, got["keys"]                    # 정말 줄을 따라 내려갔다
    assert not [k for k in keys if k.startswith("entry-")]


@needs_browser
def test_phone_entry_opens_in_the_sheet_and_hides_again_when_it_shuts(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { page } = await open(PHONE), ent = ROW('entry-add');
      await fire(page, '.ru-bar [data-ru-open="entry-add"]'); await page.clock.runFor(400);   // 폰 ＋ 판 칸의 숨은 대상과 같은 길
      out.open = [await seen(page, '.sheet.on'), await page.evaluate(() => document.activeElement.matches('.sheet textarea[name=text]')),
                  await page.evaluate((e) => document.querySelector(e).hidden, ent)];
      await page.fill('.sheet textarea[name=text]', '새 규칙'); await page.clock.runFor(50);
      out.typed = !(await page.evaluate(() => document.querySelector('.sheet [data-ru-go]').disabled));
      await page.evaluate(() => esqSheet.close()); await page.clock.runFor(600);
      out.shut = [await seen(page, '.sheet.on'), await page.evaluate((e) => document.querySelector(e).hidden, ent)];
    """)
    assert got["open"] == [True, True, False] and got["typed"] is True
    assert got["shut"] == [False, True]


# ── 조각이 갈려도 폼이 산다 ─────────────────────────────────────────────────────

@needs_browser
def test_fragment_swap_keeps_the_typed_text_of_an_open_problem_panel(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { page, posts } = await open(DESK), ta = PANEL + ' textarea[name=text]';
      await page.click(ROW('__OVER__') + ' .rp-t'); await page.clock.runFor(100);
      await page.fill(ta, '__SUB__'); await page.focus(ta);
      await reload(page); await page.clock.runFor(100);
      out.panel = [await seen(page, PANEL), await page.inputValue(ta), !(await goOff(page, PANEL)),
                   await page.evaluate(() => document.activeElement.matches('.rp-panel textarea[name=text]'))];
      out.orig = await page.evaluate((k) => document.querySelector(`.rp-row[data-key="${k}"] .rp-acts textarea`).value, '__OVER__');
      await page.keyboard.type('!'); await page.clock.runFor(50);                  // 초점이 새 칸에 있어 이어 쓸 수 있다
      await page.keyboard.press('Control+Enter'); await page.clock.runFor(700); await page.keyboard.press('Control+Enter');
      await until(() => posts.length === 1);
      out.sent = posts[0] && posts[0].text;
    """.replace("__OVER__", OVER).replace("__SUB__", SUB))
    assert got["panel"] == [True, SUB, True, True] and got["orig"] == SUB
    assert got["sent"] == SUB + "!"


@needs_browser
def test_fragment_swap_keeps_an_open_entry_panel_with_its_text_and_place(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { page } = await open(DESK), P = PANEL, ent = ROW('entry-add');
      await page.click('.ru-bar [data-ru-open="entry-add"]'); await page.clock.runFor(100);
      await page.fill(P + ' textarea[name=text]', '새 규칙'); await page.click(`${P} input[name=place][value=sub]`);
      await page.fill(P + ' input[name=folder]', 'web/ui'); await page.clock.runFor(50);
      await reload(page); await page.clock.runFor(100);
      out.open = [await seen(page, P), await page.evaluate((e) => document.querySelector(e).hidden, ent),
                  await page.inputValue(P + ' textarea[name=text]'), await page.inputValue(P + ' input[name=folder]'),
                  await page.evaluate((s) => document.querySelector(s + ' input[name=place]:checked').value, P),
                  await seen(page, P + ' [data-ru-folder]'), !(await goOff(page, P)),
                  await page.evaluate(() => document.activeElement.matches('.rp-panel textarea[name=text]'))];
      await page.click(P + ' .rp-x'); await page.clock.runFor(400);                // 닫으면 새 줄도 다시 숨는다
      out.closed = [await seen(page, P), await page.evaluate((e) => document.querySelector(e).hidden, ent)];
    """)
    assert got["open"] == [True, False, "새 규칙", "web/ui", "sub", True, True, True]
    assert got["closed"] == [False, True]


@needs_browser
def test_fragment_swap_keeps_a_live_grace_locked_and_sending(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { page, posts } = await open(DESK), ta = PANEL + ' textarea[name=text]';
      await page.click(ROW('__OVER__') + ' .rp-t'); await page.clock.runFor(100);
      await page.fill(ta, '__SUB__'); await page.focus(ta);
      await page.keyboard.press('Control+Enter'); await page.clock.runFor(700);
      await reload(page); await page.clock.runFor(100);
      out.after = [await goText(page, PANEL), await page.evaluate((s) => document.querySelector(s).readOnly, ta), await page.inputValue(ta), posts.length];
      await page.keyboard.press('Control+Enter');                                  // 새 폼에서도 한 번 더 누르면 바로
      out.sent = await until(async () => await page.evaluate(() => !!document.querySelector('.ru-sent')));
      out.posts = posts.length;
    """.replace("__OVER__", OVER).replace("__SUB__", SUB))
    assert got["after"] == ["보내는 중 — 한 번 더 누르면 바로", True, SUB, 0]
    assert got["sent"] is True and got["posts"] == 1 and len(_made()) == 1


@needs_browser
def test_card_says_why_when_the_issue_was_made_but_no_session_started(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { ctx, page } = await open(DESK), ta = PANEL + ' textarea[name=text]';
      await ctx.route('**/rules/fix', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(
        { ok: true, issue: 7, repo: 'bb', repo_name: '비비', title: '제목', launched: false, queued: false, why: '세션 자리가 없다', loc: '/issues/7' }) }));
      await page.click(ROW('__OVER__') + ' .rp-t'); await page.clock.runFor(100);
      await page.focus(ta); await page.keyboard.press('Control+Enter'); await page.clock.runFor(700); await page.keyboard.press('Control+Enter');
      await until(async () => await page.evaluate(() => !!document.querySelector('.ru-sent')));
      out.card = await page.evaluate((s) => document.querySelector(s + ' .ru-sent').textContent, PANEL);
    """.replace("__OVER__", OVER))
    assert "비비 이슈 #7 「제목」를 만들었다" in got["card"]
    assert "세션을 띄우지 못했다 — 세션 자리가 없다" in got["card"] and "세션이 떴다" not in got["card"]


@needs_browser
def test_card_says_the_session_waits_for_a_slot(screen, tmp_path):
    got = _drive(tmp_path, r"""
      const { ctx, page } = await open(DESK), ta = PANEL + ' textarea[name=text]';
      await ctx.route('**/rules/fix', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(
        { ok: true, issue: 7, repo: 'bb', repo_name: '비비', title: '제목', launched: false, queued: false, waiting: true, why: 'x', loc: '/issues/7' }) }));
      await page.click(ROW('__OVER__') + ' .rp-t'); await page.clock.runFor(100);
      await page.focus(ta); await page.keyboard.press('Control+Enter'); await page.clock.runFor(700); await page.keyboard.press('Control+Enter');
      await until(async () => await page.evaluate(() => !!document.querySelector('.ru-sent')));
      out.card = await page.evaluate((s) => document.querySelector(s + ' .ru-sent').textContent, PANEL);
    """.replace("__OVER__", OVER))
    assert "비비 이슈 #7 「제목」를 만들었다" in got["card"]
    assert "API 자리가 나면 세션을 띄운다" in got["card"] and "못했다" not in got["card"]
