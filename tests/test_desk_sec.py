"""데스크톱 셸의 조수 단추(이슈 #20111 판 3 → 이슈 #20243 판 2 작업 9, 판단 14·20·54) — 칸 줄 끝 단추·칸 안 `g 9`·표시줄 조수 칸이 모두
같은 조수 창을 여닫는다. 창은 칸 줄 밖 오른쪽 열에 서서 칸 자리를 그만큼 좁히고 칸을 덮지 않는다(지금 칸을 덮던 조수 칸은 걷혔다).

브라우저 장면은 `test_screensend_desk` 의 틀(셸 문서와 칸 문서는 진짜, 앱 창은 흉내)에 조수 상태 답(`GET /secretary/state`)만 더해 돈다.
순수 판정(옛 조수 칸 행 버리기)은 `test_desk_js.py` 가 잰다."""
import pytest

import desk
import ui
from test_decpanel_js import needs_browser
from test_screensend_desk import _PROBE, _SCENES as _DESK_SCENES
from test_screensend_js import _BODY, run_scene, write_payload

_URL = "/issues?view=made"

_SCENES = _DESK_SCENES + r"""
const ST = { at: 1, name: '조수', sec: { id: 5, word: '작업 중', since: 0, tail: '', url: '/secretary/5' }, temps: [], see: 0, full: false, busy: true };
async function secShell(st, opt) {
  const x = await shell(opt), { page, ctx } = x;
  await ctx.route('**/secretary/state', (r) => r.fulfill(J(st)));
  await page.evaluate(() => wdSec.ask()); await page.waitForFunction(() => wdSec.state());
  return x;
}
const look = (page) => page.evaluate(() => {
  const b = document.getElementById('desk-sec'), cell = document.querySelector('footer.sb [data-c="sec"]'), w = document.getElementById('secwin');
  const fr = {}; document.querySelectorAll('#desk-slots iframe').forEach((e) => { fr[e.dataset.id] = e.className; });
  return { front: wdDesk.front(), tabs: [...document.querySelectorAll('#desk-strip [role=tab]')].map((e) => e.dataset.id), on: b.classList.contains('on'),
    pressed: b.getAttribute('aria-pressed'), fill: b.querySelector('.msr').classList.contains('msr--fill'), label: b.getAttribute('aria-label'),
    title: b.title, win: !!w && !w.hidden && wdSecWin.isOpen(), winW: w && !w.hidden ? Math.round(w.getBoundingClientRect().width) : 0,
    slots: Math.round(document.getElementById('desk-slots').getBoundingClientRect().width), fr, path: location.pathname,
    cell: cell && [cell.getAttribute('aria-pressed'), cell.getAttribute('aria-label')], lay: wdDesk.layout(),
    saved: JSON.parse(sessionStorage.getItem('wd.desk.tabs') || '{"tabs":[]}').tabs.map((t) => t.id) };
});
const winUp = (page, on) => page.waitForFunction((o) => wdSecWin.isOpen() === o && document.getElementById('desk-sec').getAttribute('aria-pressed') === String(o), on);
/* ① 칸 줄 끝 단추 — 창이 오른쪽 열에 서고 칸 자리가 그 폭만큼 준다. 지금 칸은 그대로다(덮지 않는다) ② 다시 누르면 닫히고 폭이 돌아온다 */
S.secPress = async () => {
  const x = await secShell(ST), { page } = x, a = await x.front(), r = { a };
  r.before = await look(page);
  await page.click('#desk-sec'); await winUp(page, true); await page.waitForTimeout(150); r.up = await look(page);
  await page.click('#desk-sec'); await winUp(page, false); await page.waitForTimeout(150); r.back = await look(page);
  return { ...r, x };
};
/* ③ 칸 문서 안 `g 9` — 셸의 창이 열린다(칸 이동이 아니다) */
S.secKey = async () => {
  const x = await secShell(ST), { page } = x, a = await x.front(), f = await x.frame(a);
  await f.click('#probe'); await page.keyboard.press('g'); await page.keyboard.press('9');
  await winUp(page, true);
  const r = { a, up: await look(page), slotPath: await f.evaluate(() => location.pathname) };
  await f.click('#probe'); await page.keyboard.press('g'); await page.keyboard.press('9');
  await winUp(page, false); r.shut = await look(page);
  return { ...r, x };
};
/* ④ 표시줄 조수 칸 — 같은 창, 칸은 눌린 꼴. 레일 「조수」(정확히 `/secretary`)도 같은 누름이다 */
S.secBar = async () => {
  const x = await secShell(ST), { page } = x, a = await x.front(), r = { a };
  await page.waitForSelector('footer.sb [data-c="sec"]');
  await page.click('footer.sb [data-c="sec"]'); await winUp(page, true); await page.waitForTimeout(150); r.up = await look(page);
  await page.click('footer.sb [data-c="sec"]'); await winUp(page, false);
  await page.evaluate(() => wdDesk.open('/secretary', 'menu')); await winUp(page, true); r.menu = await look(page);
  await page.evaluate(() => wdDesk.open('/secretary/7')); await x.idle(); r.big = await look(page);
  return { ...r, x };
};
"""


@pytest.fixture(scope="module")
def scene(tmp_path_factory):
    d = tmp_path_factory.mktemp("dsec")

    def slot_page(title, body, **kw):
        ui.set_slot(True)
        try:
            return ui.page(title, body, chrome=True, **kw)
        finally:
            ui.set_slot(False)

    def slots():
        talk = slot_page("조수", "<p>조수 대화</p>", active="/issues")
        tagged = slot_page("#5", '<div id="sessionchat" class="sc talk" data-role="sec" data-sec="5"><p>조수 대화</p></div>', active="/issues")
        plain = slot_page("#6", '<div id="sessionchat" class="sc talk"><p>이슈 대화</p></div>', active="/issues")
        return {"*": slot_page("이슈", _PROBE + _BODY, active="/issues", fresh="issues"), "/secretary/5": talk, "/secretary/7": talk, "/secretary/8": talk,
                "/issues/5/talk": tagged, "/issues/6/talk": plain,
                "/decisions": slot_page("결정", "<p>결정</p>", active="/decisions")}
    with pytest.MonkeyPatch.context() as mp:
        js = write_payload(d, mp, lambda: desk.render_shell("/__target__", stamp=("B", 5), solo=False), _SCENES, slots)
        text = js.read_text(encoding="utf-8").replace("A.url", f"'{_URL}'")
        text = text.replace("const H = ", "A.html = A.html.replace('/__target__', (opt.url || '').replace(/&/g, '&amp;'));\n  const H = ", 1)
        js.write_text(text, encoding="utf-8")
        yield run_scene((js, d / "p.json"))


@needs_browser
def test_button_opens_the_window_beside_the_slots_and_closes_it(scene):
    r = scene("secPress")
    a, before, up, back = r["a"], r["before"], r["up"], r["back"]
    assert before["tabs"] == [a] and not before["win"] and before["pressed"] == "false" and before["label"] == "조수 — 작업 중"
    assert before["title"] == "조수 창 — 단축키 g 다음 9"
    assert up["win"] and up["pressed"] == "true" and up["fill"] and up["on"] and up["front"] == a and up["tabs"] == [a]
    assert up["winW"] == 400 and before["slots"] - up["slots"] == 400            # 칸 자리가 창 폭만큼 준다 — 덮지 않는다
    assert up["fr"] == {a: ""} and up["path"] == "/issues" and "cover" not in up["lay"]
    assert up["cell"][0] == "true" and up["cell"][1] == before["cell"][1]       # 표시줄 칸도 눌린 꼴, 접근 이름은 그대로
    assert not back["win"] and back["pressed"] == "false" and not back["fill"] and back["slots"] == before["slots"] and back["front"] == a
    assert back["cell"][0] == "false" and "sec" not in back["saved"]


@needs_browser
def test_g9_in_a_slot_toggles_the_shell_window(scene):
    r = scene("secKey")
    assert r["up"]["win"] and r["up"]["front"] == r["a"] and r["slotPath"] == "/issues"
    assert not r["shut"]["win"]


@needs_browser
def test_bar_cell_and_rail_item_are_the_same_press_and_big_view_is_a_plain_slot(scene):
    r = scene("secBar")
    assert r["up"]["win"] and r["up"]["cell"][0] == "true" and r["up"]["front"] == r["a"]
    assert r["menu"]["win"] and r["menu"]["tabs"] == [r["a"]]                   # 레일 「조수」는 칸을 열지 않는다
    big = r["big"]                                                              # 조수 대화 주소(크게 보기)는 보통 칸이다
    assert big["front"] != r["a"] and big["path"] == "/secretary/7" and len(big["tabs"]) == 2 and "sec" not in big["tabs"]
