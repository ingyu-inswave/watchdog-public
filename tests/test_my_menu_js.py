"""「내 메뉴」 고치기 화면이 저장 전 초안을 이 기기에 남기고 돌아오면 다시 세운다(이슈 #20683, `web/mymenu.js` · `web/keep.js`).

앞은 순수 함수를 node 로, 뒤는 진짜 콘솔 라우트를 브라우저로 잰다. Playwright·node 가 없으면 건너뛴다."""
import pytest

import mymenu
import tracker
import ui
from test_decpanel_js import needs_browser
from test_keep_js import _drive, token  # noqa: F401 — 픽스처
from test_mymenu_js import _node

SAVED = ["/issues", "/decisions", "/infra", "/merge", "/docs"]


# ── 순수 함수 ──

def test_patch_keeps_only_changed_pieces():
    got = _node("""var b = {mine: ['/a'], home: '', order: [['/', ['/a', '/b']]], 'name:/a': '', 'group:/': ''};
      console.log(JSON.stringify([M.patch(b, b), M.patch(Object.assign({}, b, {'name:/a': '가'}), b),
        M.patch(Object.assign({}, b, {order: [['/', ['/a']], ['+1', ['/b']]], 'group:+1': '내 것'}), b)]));""")
    assert got == [{}, {"name:/a": "가"}, {"order": [["/", ["/a"]], ["+1", ["/b"]]], "group:+1": "내 것"}]


def test_stale_reads_only_what_the_draft_touches():
    got = _node("""var now = {mine: ['/a', '/b'], order: [['/', ['/a', '/b', '/new']]], 'name:/a': '나'};
      console.log(JSON.stringify([M.staleAt({mine: ['/b']}, {mine: ['/a']}, now), M.staleAt({mine: ['/b']}, {mine: ['/a', '/b']}, now),
        M.staleAt({order: 1}, {order: [['/', ['/a', '/b', '/old']]]}, now), M.staleAt({order: 1}, {order: [['/', ['/b', '/a']]]}, now),
        M.staleAt({'name:/x': '가'}, {'name:/x': ''}, now), M.staleAt({'name:/a': '가'}, {'name:/a': ''}, now), M.staleAt({}, {mine: []}, now)]));""")
    assert got == [True, False, False, True, False, True, False]


def test_kept_line_copy():
    assert _node("console.log(JSON.stringify([M.keptText(false, 0), M.keptText(true, 0), M.keptText(false, 1), M.keptText(true, 2)]));") == [
        "", "쓰는 사이 바뀌었다", "1건은 메뉴가 바뀌어 뺐다", "쓰는 사이 바뀌었다 · 2건은 메뉴가 바뀌어 뺐다"]


# ── 브라우저 ──

_H = r"""
const page = async (o) => { const p = await open(o, '/settings/menu'); watch(p); return p; };
const watch = (p) => { p.asked = 0; p.posts = 0; p.on('dialog', (d) => { p.asked++; d.accept(); }); p.on('request', (r) => { if (r.method() === 'POST' && r.url().includes('/settings')) p.posts++; }); };
const leave = async (p) => { await p.goto(BASE + '/issues'); await p.goto(BASE + '/settings/menu'); };
const act = (p, s) => p.evaluate((s) => { const b = document.querySelector(s); if (!b) throw new Error('없다: ' + s); b.click(); }, s);
const row = (q) => 'li.mm-row[data-p="' + q + '"] ';
const mine = (p) => p.$$eval('ol[data-list=mine] > li.mm-row:not(.mm-auto)', (l) => l.map((x) => x.dataset.p));
const hid = (p) => p.$$eval('ul[data-list=hidden] > li.mm-row', (l) => l.map((x) => x.dataset.p));
const boxes = (p) => p.$$eval('.mm-grp ul[data-group]', (l) => l.map((u) => [u.dataset.group, u.dataset.gl, [...u.querySelectorAll(':scope > li.mm-row')].map((x) => x.dataset.p)]));
const label = (p, q) => p.getAttribute(row(q).trim(), 'data-label');
const chg = (p) => p.evaluate(() => { const s = document.querySelector('.mm-stat'), g = document.querySelector('.mm-chgn'); return s.hidden ? g.textContent : s.textContent; });
const note = (p) => p.evaluate(() => { const e = document.querySelector('.mm-kept'); return e && e.textContent; });
const name = async (p, q, t) => { await act(p, row(q) + 'button.mm-lb'); await p.fill('.mm-row.editing input', t); };
const post = async (p, o) => { const b = new URLSearchParams({ token: 'tok', n: String(o.p.length) }); o.p.forEach((x) => b.append('p', x)); ['home', 'names', 'tools'].forEach((k) => { if (k in o) b.append(k, o[k]); });
  const r = await p.request.post(BASE + '/settings/menu/save', { data: b.toString(), headers: { 'Content-Type': 'application/x-www-form-urlencoded' } }); if (!r.ok()) throw new Error(await r.text()); };
const three = async (p) => { await act(p, '.mm-grp ' + row('/plan') + '[data-act=hide]'); await act(p, 'ol[data-list=mine] ' + row('/merge') + '[data-mv=top]'); await name(p, '/code', '소스'); await p.keyboard.press('Enter'); };
"""


@pytest.fixture
def drive(token, tmp_path, monkeypatch):                  # noqa: F811
    for k in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, k, getattr(ui, k))
    c = tracker.connect()
    try:
        mymenu.save(c, SAVED)
    finally:
        c.close()
    return lambda js: _drive(tmp_path, _H + js)


@needs_browser
def test_menu_draft_returns(drive):
    got = drive(r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const p = await page(o); await three(p); p.posts = 0; await leave(p);
        out[k] = { mine: await mine(p), hid: await hid(p), label: await label(p, '/code'), revert: await p.isVisible('[data-act=revert]'), chg: await chg(p),
          note: await note(p), asked: p.asked, posts: p.posts, over: await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth) };
        await p.click('[data-act=revert]'); out[k].back = [await mine(p), await hid(p), await kept(p, 'mymenu')];
        await leave(p); out[k].clean = [await p.isVisible('[data-act=revert]'), await chg(p)];
      }
    """)
    want = ["/merge", "/issues", "/decisions", "/infra", "/docs"]
    for k in ("desk", "phone"):
        r = got[k]
        assert (r["mine"], r["hid"], r["label"], r["revert"], r["note"]) == (want, ["/plan"], "소스", True, None), (k, r)
        assert r["chg"].startswith("바꾼 것 3") and r["asked"] == r["posts"] == 0 and r["over"] <= 0, (k, r)
        assert r["back"] == [SAVED, [], None] and r["clean"] == [False, "저장한 그대로"], (k, r)


@needs_browser
def test_menu_draft_skips_what_is_gone(drive):
    got = drive(r"""
      for (const [k, o] of Object.entries(SIZES)) {
        const p = await page(o); await three(p); await p.goto(BASE + '/issues');
        /* 숨긴 화면이 그새 사라졌다 — 초안의 그 경로만 없는 경로로 바꾼다 */
        await p.evaluate(() => { const e = 'wd.draft::mymenu'; localStorage.setItem(e, localStorage.getItem(e).split('hide:/plan').join('hide:/zz-gone')); });
        await p.goto(BASE + '/settings/menu'); const h = await p.locator('.mm-kept').boundingBox();
        out[k] = [await mine(p), await hid(p), await label(p, '/code'), await note(p), !!h && h.height > 0, (await chg(p)).slice(0, 6), Object.keys(await kept(p, 'mymenu'))];
        await act(p, 'ol[data-list=mine] ' + row('/docs') + '[data-act=out]'); out[k].push(await note(p));
        await leave(p); out[k].push(await note(p));
      }
    """)
    for k in ("desk", "phone"):
        assert got[k] == [["/merge", "/issues", "/decisions", "/infra", "/docs"], [], "소스", "1건은 메뉴가 바뀌어 뺐다", True, "바꾼 것 2",
                          ["mine", "name:/code"], None, None], (k, got[k])


@needs_browser
def test_menu_draft_goes_after_save_and_stays_after_a_failure(drive):
    got = drive(r"""
      const p = await page(DESK); await three(p); await p.route('**/settings/menu/save', (r) => r.abort());
      await act(p, 'form.mm-save [data-act=save]'); await p.waitForSelector('.mm-err:not([hidden])'); await p.unroute('**/settings/menu/save');
      await leave(p); out.failed = [await mine(p), await hid(p), await label(p, '/code')];
      await moves(p, () => act(p, 'form.mm-save [data-act=save]')); out.saved = [await mine(p), await hid(p), await label(p, '/code'), await kept(p, 'mymenu'), await chg(p)];
      await leave(p); out.again = [await p.isVisible('[data-act=revert]'), p.asked];
    """)
    want = [["/merge", "/issues", "/decisions", "/infra", "/docs"], ["/plan"], "소스"]
    assert got["failed"] == want and got["saved"] == want + [None, "저장한 그대로"] and got["again"] == [False, 0]


@needs_browser
def test_menu_says_the_saved_menu_moved_meanwhile(drive):
    """초안을 둔 사이 다른 기기가 메뉴를 저장했다 — 초안이 서고 그 말을 한다. 초안이 안 건드린 것(이름)은 새 저장값이 선다."""
    got = drive(r"""
      const p = await page(DESK); await act(p, 'ol[data-list=mine] ' + row('/merge') + '[data-mv=top]');
      await post(p, { p: ['/issues', '/merge', '/plan'], names: JSON.stringify({ name: { '/code': '소스함' }, tab: {} }) }); await leave(p);
      out.a = [await mine(p), await label(p, '/code'), await note(p)]; await act(p, 'ol[data-list=mine] ' + row('/docs') + '[data-act=out]'); out.b = await note(p);
      await leave(p); out.c = await note(p); await p.click('[data-act=revert]'); out.d = [await mine(p), await note(p), await kept(p, 'mymenu')];
    """)
    assert got["a"] == [["/merge", "/issues", "/decisions", "/infra", "/docs"], "소스함", "쓰는 사이 바뀌었다"]
    assert got["b"] == got["c"] == "쓰는 사이 바뀌었다"
    assert got["d"] == [["/issues", "/merge", "/plan"], None, None]


@needs_browser
def test_menu_groups_and_half_typed_names_return(drive):
    got = drive(r"""
      const p = await page(DESK), g0 = await boxes(p); await act(p, '[data-act=gadd]'); await p.fill('.mm-ghead.editing input', '모아 둔 것'); await p.keyboard.press('Enter');
      const ks = (await boxes(p)).map((x) => x[0]), nk = ks.find((k) => !g0.some((g) => g[0] === k));
      await act(p, '.mm-grp ' + row('/plan') + '[data-act=sub]'); await act(p, '[data-act=moveto][data-to="' + nk + '"]');
      await act(p, '.mm-grp[data-group-box="' + g0[1][0] + '"] [data-act=gup]'); await act(p, '.mm-grp[data-group-box="' + g0[2][0] + '"] [data-act=gdel]');
      await name(p, '/code', '적다 만 이름'); const b1 = await boxes(p);
      out.own = await p.evaluate(() => [window.wdKeep.held(document.querySelector('.mm-row.editing input')), window.wdPopout ? window.wdPopout.typing() : false]);
      await leave(p); const b2 = await boxes(p); out.same = JSON.stringify(b1) === JSON.stringify(b2) || [b1, b2]; out.nk = b2.find((x) => x[0] === nk);
      out.label = await label(p, '/code'); out.editing = await p.locator('.editing').count(); out.asked = p.asked;
      /* 다른 기기가 같은 열쇠로 다른 묶음을 만들었다 — 내 묶음은 새 열쇠로 따로 선다 */
      const t = g0.map((x) => [x[0], x[2]]); await p.goto(BASE + '/issues');
      await post(p, { p: ['/issues'], tools: JSON.stringify({ order: t.concat([[nk, []]]), hide: [], names: { [nk]: '다른 데서' } }) });
      await p.goto(BASE + '/settings/menu'); out.two = (await boxes(p)).filter((x) => /^\+/.test(x[0])).map((x) => [x[1], x[2]]).sort();
      /* 이름을 안 적은 새 묶음은 남기지 않는다 */
      await p.click('[data-act=revert]'); await act(p, '[data-act=gadd]'); out.blank = await kept(p, 'mymenu'); await leave(p); out.last = [await p.locator('.mm-grp').count() - g0.length, p.asked];
      /* 쓸 수 없는 이름을 적다 떠났다 — 까닭과 함께 연 채로 선다 */
      await name(p, '/code', '검색'); await leave(p); out.bad = [await p.inputValue('.mm-row.editing input'), await p.locator('.mm-hint.bad').count()];
    """)
    assert got["own"] == [True, False] and got["same"] is True, got["same"]
    assert got["nk"][1:] == ["모아 둔 것", ["/plan"]] and got["label"] == "적다 만 이름" and got["editing"] == got["asked"] == 0
    assert got["two"] == [["다른 데서", []], ["모아 둔 것", ["/plan"]]]
    assert got["blank"] is None and got["last"] == [1, 0]                    # 「다른 데서」 하나만 더 있다
    assert got["bad"] == ["검색", 1]


@needs_browser
def test_menu_asks_only_when_it_could_not_keep_and_never_covers_a_team_lock(drive):
    got = drive(r"""
      const p = await page(DESK); await three(p); await leave(p); await p.goto(BASE + '/issues');
      /* 그새 팀이 「코드」 이름을 잠갔다 — 서버가 그린 행에 잠금 속성을 단다 */
      await p.route('**/settings/menu', async (r) => { const a = await r.fetch(); await r.fulfill({ response: a, body: (await a.text()).replace(/(<li class="mm-row[^>]*data-p="\/code")/, '$1 data-tn="팀 코드" data-tmode="lock"') }); });
      await p.goto(BASE + '/settings/menu'); out.lock = [await p.getAttribute(row('/code').trim(), 'data-own'), await note(p), (await chg(p)).slice(0, 6)]; await p.unroute('**/settings/menu');
      const q = await open(DESK, '/settings/menu'); watch(q); await q.evaluate(() => { Storage.prototype.setItem = function(){ throw new Error('full'); }; });
      await act(q, 'ol[data-list=mine] ' + row('/merge') + '[data-mv=top]');
      /* 다른 창이 저장해도 못 남긴 차례는 그대로고, 그동안은 다시 받지 않는다 */
      const r = await tab(q.context(), '/settings/menu'); await act(r, 'ol[data-list=mine] ' + row('/docs') + '[data-act=out]'); await moves(r, () => act(r, 'form.mm-save [data-act=save]'));
      await q.waitForSelector('.fr-bar'); await q.waitForTimeout(4000); out.own = [(await mine(q))[0], q.asked]; await q.goto(BASE + '/issues'); out.asked = q.asked;
    """)
    assert got["lock"] == ["", "1건은 메뉴가 바뀌어 뺐다", "바꾼 것 2"] and got["own"] == ["/merge", 0] and got["asked"] == 1


@needs_browser
def test_two_menu_windows_follow_one_draft(drive):
    got = drive(r"""
      const p = await page(DESK), q = await tab(p.context(), '/settings/menu'); await three(p); await q.waitForFunction(() => document.querySelector('li.mm-row[data-p="/code"]').dataset.label === '소스');
      out.q = [await mine(q), await hid(q)]; await act(q, 'ol[data-list=mine] ' + row('/docs') + '[data-act=out]');
      await p.waitForFunction(() => !document.querySelector('ol[data-list=mine] > li.mm-row[data-p="/docs"]')); out.p = [await mine(p), await hid(p), await label(p, '/code')];
      const at = () => p.evaluate(() => localStorage.getItem('wd.draft::mymenu')); await p.waitForTimeout(300); const a = await at(); await p.waitForTimeout(500); out.quiet = a === await at();
      await moves(q, () => p.click('[data-act=revert]')); out.after = [await mine(q), await kept(q, 'mymenu')];
    """)
    assert got["q"] == [["/merge", "/issues", "/decisions", "/infra", "/docs"], ["/plan"]]
    assert got["p"] == [["/merge", "/issues", "/decisions", "/infra"], ["/plan"], "소스"]
    assert got["quiet"] is True and got["after"] == [SAVED, None]


@needs_browser
def test_the_other_menu_window_takes_the_saved_menu(drive):
    """다른 창이 저장했다 — 이 창은 저장 전 옛 메뉴로 돌아가지 않고 새 저장값을 받는다. 아직 못 받은 때 저장을 눌러도 옛 메뉴로 덮지 않는다."""
    got = drive(r"""
      const look = async (q) => [await mine(q), await hid(q), await label(q, '/code'), await chg(q)], save = (p) => moves(p, () => act(p, 'form.mm-save [data-act=save]'));
      const p = await page(DESK), q = await tab(p.context(), '/settings/menu'); watch(q); await three(p);
      await q.waitForFunction(() => document.querySelector('li.mm-row[data-p="/code"]').dataset.label === '소스');
      await moves(q, () => save(p)); out.took = (await look(q)).concat([await kept(q, 'mymenu')]);
      /* 받기를 미루는 동안(알림이 서 있다) 고치고 저장을 누른다 */
      await q.evaluate(() => window.wdFresh.hold(60000)); await act(p, 'ol[data-list=mine] ' + row('/docs') + '[data-act=out]'); await q.waitForFunction(() => !document.querySelector('ol[data-list=mine] > li.mm-row[data-p="/docs"]'));
      await save(p); await q.waitForSelector('.fr-bar'); await name(q, '/plan', '할 일감'); await q.keyboard.press('Enter');
      q.posts = 0; await save(q); out.behind = (await look(q)).concat([await label(q, '/plan'), await note(q), q.posts, q.asked]);
      await save(q); out.last = (await look(q)).concat([await label(q, '/plan'), q.posts]);
    """)
    want = ["/merge", "/issues", "/decisions", "/infra", "/docs"]
    assert got["took"] == [want, ["/plan"], "소스", "저장한 그대로", None]
    b = got["behind"]
    assert b[:3] == [want[:-1], ["/plan"], "소스"] and b[3].startswith("바꾼 것 1") and b[4:] == ["할 일감", None, 0, 0], b
    assert got["last"] == [want[:-1], ["/plan"], "소스", "저장한 그대로", "할 일감", 1]
