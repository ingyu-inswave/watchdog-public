"""설정 화면이 저장 전 칸을 이 기기에 남기고 돌아오면 다시 세운다(이슈 #20683, `web/settings.js` · `web/keep.js`).

진짜 콘솔 라우트(`LiveConsole`)를 데스크톱과 폰 폭으로 열어 잰다. Playwright·node 가 없으면 건너뛴다."""
import pytest

import defaults
import tracker
from test_decpanel_js import needs_browser
from test_keep_js import _drive, token  # noqa: F401 — 픽스처

_H = r"""
const F = (n) => '.set-form [name=' + n + ']', NUM = F('launch_ctx_max'), BOX = F('launch_notify');
const n = (p) => p.textContent('.set-n'), was = (p, k) => p.locator('[data-set=' + k + '] .set-was').textContent();
const leave = async (p) => { await p.goto(BASE + '/issues'); await p.goto(BASE + '/settings'); };
const put = async (p, k, v) => { const r = await p.request.post(BASE + '/settings/save', { form: { token: 'tok', [k]: v } }); if (!r.ok()) throw new Error('저장 ' + r.status()); };
const page = async (o) => { const p = await open(o, '/settings'); p.asked = 0; p.posts = 0; p.on('dialog', (d) => { p.asked++; d.accept(); }); p.on('request', (r) => { if (r.method() === 'POST' && r.url().includes('/settings')) p.posts++; }); return p; };
const save = (p) => moves(p, () => p.click('.set-bar button[type=submit]'));
const ls = (p) => p.evaluate(() => JSON.stringify(Object.assign({}, localStorage)) + JSON.stringify(Object.assign({}, sessionStorage)));
"""


@pytest.fixture
def drive(token, tmp_path):                  # noqa: F811
    return lambda js: _drive(tmp_path, _H + js)


@needs_browser
def test_setting_change_returns_after_leaving(drive):
    got = drive(r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const p = await page(o), had = await p.isChecked(BOX); await p.setChecked(BOX, !had, { force: true });
        const held = await p.evaluate((s) => [window.wdKeep.held(document.querySelector(s)), window.wdPopout ? window.wdPopout.typing() : false, window.wdFresh.pure.dirty(document.querySelector(s)), window.wdSetBar.n()], BOX);
        p.posts = 0; await leave(p);
        out[k] = [(await p.isChecked(BOX)) !== had, await n(p), p.asked, p.posts, held, await was(p, 'launch_notify'),
          await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)];
      }
    """)
    for k in ("desk", "phone"):
        assert got[k] == [True, "저장 전 1건", 0, 0, [True, False, True, 0], "저장 전 — 전 값 끔", 0], (k, got[k])


@needs_browser
def test_setting_draft_goes_after_save(drive):
    got = drive(r"""
      const p = await page(DESK); await p.fill(NUM, '055'); await leave(p); out.back = [await p.inputValue(NUM), await n(p)];
      await save(p); out.saved = [p.url().replace(BASE, ''), await p.inputValue(NUM), await n(p), await kept(p, 'settings')];
      await p.goto(BASE + '/settings'); out.again = [await p.inputValue(NUM), await n(p), p.asked];
    """)
    assert got["back"] == ["055", "저장 전 1건"]
    assert got["saved"][1:] == ["55", "저장 전 없음", None], got["saved"]      # 서버가 다듬은 수도 받아진 것이다
    assert got["again"] == ["55", "저장 전 없음", 0]


@needs_browser
def test_setting_undo_drops_draft(drive):
    got = drive(r"""
      const p = await page(DESK); await p.fill(NUM, '55'); await leave(p); await p.click('.set-undo');
      out.now = [await p.inputValue(NUM), await n(p), await kept(p, 'settings')]; await leave(p); out.then = [await p.inputValue(NUM), await n(p)];
    """)
    assert got["now"] == ["70", "저장 전 없음", None] and got["then"] == ["70", "저장 전 없음"]


@needs_browser
def test_setting_base_moved(drive):
    got = drive(r"""
      const p = await page(DESK); await p.fill(NUM, '55'); await put(p, 'launch_ctx_max', '40'); await leave(p);
      out.a = [await p.inputValue(NUM), await was(p, 'launch_ctx_max'), await n(p)];
      await p.fill(NUM, '56'); await leave(p); out.b = [await p.inputValue(NUM), await was(p, 'launch_ctx_max')];
      /* 그새 저장값이 초안과 같아졌으면 남길 것이 없다 */
      await put(p, 'launch_ctx_max', '56'); await leave(p); out.c = [await n(p), await kept(p, 'settings')];
    """)
    assert got["a"] == ["55", "저장 전 — 전 값 40% · 쓰는 사이 바뀌었다", "저장 전 1건"]
    assert got["b"] == ["56", "저장 전 — 전 값 40% · 쓰는 사이 바뀌었다"]      # 이어 고쳐도 말이 남는다
    assert got["c"] == ["저장 전 없음", None]


@needs_browser
def test_refused_number_wins_over_draft(drive):
    got = drive(r"""
      const p = await page(DESK); await p.fill(NUM, '95'); await p.setChecked(BOX, true, { force: true }); await save(p);
      out.refused = [await p.inputValue(NUM), await n(p), await p.locator('#set-launch_ctx_max-err').count()];
      /* 초안이 다른 글이어도 서버가 거절한 글이 선다 */
      await p.goto(BASE + '/issues'); await p.evaluate(() => window.wdKeep.set('settings', { launch_ctx_max: { v: '12', base: '70' } }));
      await p.goto(BASE + '/settings?bad=launch_ctx_max&v_launch_ctx_max=95'); out.server = await p.inputValue(NUM);
      /* 그 글을 보고 고친 뒤에는 같은 주소를 다시 읽어도 고친 글이 선다 */
      await p.fill(NUM, '60'); await p.reload(); out.fixed = [await p.inputValue(NUM), await n(p)];
    """)
    assert got["refused"] == ["95", "저장 전 1건", 1] and got["server"] == "95"
    assert got["fixed"] == ["60", "저장 전 1건"]


@needs_browser
def test_password_cell_is_not_stored(drive):
    got = drive(r"""
      const p = await page(DESK);
      await p.evaluate(() => { const d = document.createElement('div'); d.setAttribute('data-set', 'hook');
        d.innerHTML = '<label for="hk">주소</label><input id="hk" name="hook" type="password"><p class="set-was" hidden></p>';
        document.querySelector('.set-form').prepend(d); window.wdSetBar.scan(); });
      await p.fill('#hk', 'secret-글'); await p.fill(NUM, '55');
      out.has = (await ls(p)).includes('secret-글'); out.n = await n(p); out.kept = Object.keys(await kept(p, 'settings'));
      out.held = await p.evaluate((s) => ['#hk', s].map((x) => window.wdKeep.held(document.querySelector(x))), NUM);
      await p.goto(BASE + '/issues'); out.asked = p.asked;
    """)
    assert got == {"has": False, "n": "저장 전 2건", "kept": ["launch_ctx_max"], "held": [False, True], "asked": 1}


@needs_browser
def test_a_locked_row_drops_its_draft_and_a_swap_that_discards_does_too(drive):
    """팀이 잠근 칸은 저장 줄이 안 세는 칸(`data-set` 없음)이다 — 초안이 그 값을 덮지 않는다. 고친 것을 버리고 갈아 끼운 줄도 되살리지 않는다."""
    got = drive(r"""
      const p = await page(DESK); await p.fill(NUM, '55'); await p.fill(F('share_recent'), '4'); await p.fill(F('launch_spawn_cap'), '7');
      const html = (k) => p.evaluate((k) => { const r = window.wdSetRow.rowOf(k).cloneNode(true); const i = r.querySelector('.set-v input'); i.setAttribute('value', '2'); return r.outerHTML; }, k);
      const a = await html('launch.ctx_max'), b = await html('share.recent'), c = (await html('launch.spawn_cap')).replace(/ data-set="[^"]*"/, '');
      await p.evaluate(([a, b, c]) => { window.wdSetRow.swap('launch.ctx_max', a, true); window.wdSetRow.swap('share.recent', b, false); window.wdSetRow.swap('launch.spawn_cap', c, false); }, [a, b, c]);
      out.v = [await p.inputValue(NUM), await p.inputValue(F('share_recent')), await p.inputValue(F('launch_spawn_cap'))];
      out.n = await n(p); out.was = await was(p, 'launch_ctx_max'); out.kept = Object.keys(await kept(p, 'settings'));
    """)
    assert got == {"v": ["55", "2", "2"], "n": "저장 전 1건", "was": "저장 전 — 전 값 2%", "kept": ["launch_ctx_max"]}


@needs_browser
def test_two_windows_follow_one_draft(drive):
    got = drive(r"""
      const p = await page(DESK), q = await tab(p.context(), '/settings'); await p.fill(NUM, '55'); await q.waitForFunction((s) => document.querySelector(s).value === '55', NUM);
      await q.setChecked(BOX, true, { force: true }); await p.waitForFunction((s) => document.querySelector(s).checked, BOX); out.both = [await n(p), await n(q)];
      await p.waitForTimeout(300); const at = await p.evaluate(() => localStorage.getItem('wd.draft::settings')); await p.waitForTimeout(500);
      out.quiet = at === await p.evaluate(() => localStorage.getItem('wd.draft::settings'));
      /* 저장되면 다른 창은 서버에서 다시 받는다 — 처음 열 때 값이 아니라 새 저장값이 선다. 받기는 한 번이다(다시 받기 묶음 5초를 넘겨 센다) */
      q.docs = 0; q.on('request', (r) => { if (r.isNavigationRequest() && r.frame() === q.mainFrame()) q.docs++; });
      await moves(q, () => save(p)); out.saved = [await q.inputValue(NUM), await q.isChecked(BOX), await n(q), await kept(q, 'settings')];
      await q.waitForTimeout(6500); out.docs = q.docs;
    """)
    assert got == {"both": ["저장 전 2건", "저장 전 2건"], "quiet": True, "saved": ["55", True, "저장 전 없음", None], "docs": 1}
    c = tracker.connect()
    try:
        assert (defaults.get(c, "launch.ctx_max"), bool(defaults.get(c, "launch.notify"))) == (55, True)
    finally:
        c.close()


@needs_browser
def test_a_window_that_is_typing_waits_to_take_the_saved_values(drive):
    got = drive(r"""
      const p = await page(DESK), q = await tab(p.context(), '/settings'); await p.setChecked(BOX, true, { force: true }); await q.waitForFunction((s) => document.querySelector(s).checked, BOX);
      await q.evaluate(() => { window.__same = 1; const set = Storage.prototype.setItem; Storage.prototype.setItem = function(k, v) { if (/^wd\.draft:/.test(k)) throw new Error('full'); set.call(this, k, v); }; });      /* 치던 글을 못 적는 창 */
      await q.fill(NUM, '60'); await save(p); await q.waitForSelector('.fr-bar'); await q.waitForTimeout(4000);
      out.typing = [await q.inputValue(NUM), await n(q), await q.evaluate(() => window.__same)];
    """)
    assert got["typing"] == ["60", "저장 전 1건", 1]


@needs_browser
def test_a_refused_text_does_not_come_back_after_another_window_saved(drive):
    """거절이 주소에 남은 창 — 다른 창이 고쳐 저장한 뒤 다시 받을 때 거절된 옛 글이 초안으로 되살아나면 안 된다."""
    got = drive(r"""
      const p = await page(DESK); await p.fill(NUM, '95'); await save(p); const q = await tab(p.context(), '/settings'); out.had = [await p.inputValue(NUM), await q.inputValue(NUM)];
      /* 자동화에서는 모든 창이 초점을 쥔 것으로 나온다 — 실제로는 다른 창에 가 있다. 거절된 칸에 초점이 남아 있어도 받아야 한다 */
      await p.evaluate(() => { document.hasFocus = () => false; });
      await q.fill(NUM, '55'); await p.waitForFunction((s) => document.querySelector(s).value === '55', NUM); await moves(p, () => save(q));
      out.p = [await p.inputValue(NUM), await n(p), await kept(p, 'settings')]; out.q = [await q.inputValue(NUM), await n(q)];
    """)
    assert got["had"] == ["95", "95"] and got["p"] == ["55", "저장 전 없음", None] and got["q"][0] == "55"


@needs_browser
def test_overload_hours_stand_only_while_ringing_for_long_ones(drive):
    """「오래간다고 보는 시간」은 위가 「오래갈 때만」일 때만 고른다(이슈 #20886) — 고른 그 자리에서, 돌아왔을 때, 되돌렸을 때 모두."""
    got = drive(r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const p = await page(o), on = () => p.isVisible(F('pc_overload_hours')), r = [await on()];
        await p.selectOption(F('pc_overload_ring'), 'every'); r.push(await on());
        await leave(p); r.push(await on());
        await p.click('.set-undo'); r.push(await on());
        await p.selectOption(F('pc_overload_ring'), 'off'); await save(p); r.push(await on());
        await put(p, 'pc_overload_ring', 'long'); out[k] = r;
      }
    """)
    assert got["desk"] == got["phone"] == [True, False, False, True, False]
