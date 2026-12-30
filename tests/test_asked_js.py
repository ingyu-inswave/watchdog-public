"""이슈 화면 「내 요청만 보기」를 켜고 끄기(이슈 #20525 판 2 작업 3 → #20762 에서 ⋯ 로) — 진짜 콘솔(`LiveConsole`)의 두 보기(작업·만든 순)를 실제 브라우저로 연다.

- 켜는 자리는 ⋯ 의 「내 요청만 보기」이고, 켜지면 목록 맨 위에 한 줄이 서서 거기서도 끈다.
- 켜고 끄면 쪽을 새로 열지 않고 주소와 링크의 `asked` 를 고친 뒤 목록 조각만 갈린다. 못 받으면 칩·주소·링크를 되돌리고 알린다.
  빠르게 켜고 끄면 마지막 상태가 이긴다.
- 글이 비고 칩만 켜진 목록도 거르는 중이다 — 칸 안에 수가 서고 다른 탭 층이 남는다. 글을 치면 보내기 전 묶음이 숨는다.
- 30초 갱신이 칩을 지키고, 펴 둔 묶음 줄이 있으면 미룬다.
- 보내기 전 묶음의 줄은 그 자리에서 펴지고, 조각으로 갈린 새 묶음에도 「보내는 때」가 한 벌만 붙는다.
Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길). 이름은 모두 지어낸 것이다."""
import json
import subprocess

import pytest

import ui
from helpers import LiveConsole, pw_stage_off, swap_js
from test_asked_view import NOW, _unsent, seed  # noqa: F401 — seed 는 픽스처다
from test_decpanel_js import PW, needs_browser

pytestmark = needs_browser

_LIB = r"""
import { chromium } from '__PW__';
const BASE = process.argv[2], I = JSON.parse(process.argv[3]);
const out = {};
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const PHONE = { hasTouch: true, isMobile: true };
const PATH = { turn: '/issues', made: '/issues?view=made' };
const ROOT = '[data-pane=list],[data-pane=ilist],[data-pane=made]';
/* 목록 조각 받기 — 두 보기의 길 */
const isFrag = (u) => u.pathname === '/issues/flow' || u.pathname === '/issues/made/rows' || u.searchParams.get('frag') === 'rows';
/* net.frags: 나간 조각 주소 · net.plan: 조각마다 할 일 차례로({ms} 늦춤 · {fail} 500) · net.posts: 받은 POST */
async function open(path, width, extra){
  const ctx = await b.newContext({ viewport: { width: width || 1280, height: 800 }, ...(extra || {}) });
  await swapWatch(ctx);
  const net = { frags: [], plan: [], posts: [], docs: 0 };
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== BASE) return route.abort();
    if (req.method() === 'POST') {
      if (/sessionchat\/keep/.test(u.pathname)) { net.posts.push({ path: u.pathname, f: Object.fromEntries(new URLSearchParams(req.postData() || '')) });
        return route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true,"state":"sched"}' }); }
      return route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true}' });
    }
    if (req.isNavigationRequest()) net.docs++;
    if (isFrag(u)) {
      net.frags.push(u.pathname + u.search);
      const p = net.plan.shift() || {};
      if (p.ms) await wait(p.ms);
      if (p.fail) return route.fulfill({ status: 500, contentType: 'text/plain', body: 'x' }).catch(() => {});
    }
    return route.continue().catch(() => {});
  });
  const page = await ctx.newPage();
  page.on('pageerror', (e) => { (out.errors = out.errors || []).push(String(e)); });
  await page.goto(BASE + path);
  await page.addStyleTag({ content: '.msr{width:1.2em;overflow:hidden}' });      /* 글꼴이 없어 아이콘 이름 글자가 옆 단추 위로 넘친다 */
  return { ctx, page, net };
}
const state = (page) => page.evaluate((sel) => { const r = document.querySelector(sel), box = r.querySelector('[data-unsent-box]'),
    it = document.querySelector('button[data-asked-set]'), g = r.querySelector('[data-guides]');
  return { asked: r.getAttribute('data-asked'), busy: r.getAttribute('aria-busy'), item: it.getAttribute('aria-pressed') === 'true', line: !!r.querySelector('[data-asked-on]'), url: location.pathname + location.search,
    keys: [...r.querySelectorAll('[data-title][data-key]')].filter((x) => x.offsetParent).map((x) => +x.getAttribute('data-key').replace('issue-', '')),
    n: document.querySelector('[data-wd-fcount]').textContent, box: box ? !box.hidden : null, guides: g ? !g.hidden : null, aside: (r.querySelector('[data-xtab] h2') || {}).textContent || null }; }, ROOT);
/* ⋯ 의 「내 요청만 보기」 — 켜고 끄는 단추 하나다. off 는 켜진 목록 맨 위 줄의 「필터 끄기」다 */
const press = async (page) => { await page.click('.wf-tools>summary'); await page.click('button[data-asked-set]'); };
const off = async (page) => { await page.waitForSelector('[data-asked-on]'); await wait(450);      /* 갈린 직후 0.4초는 누름을 삼킨다(flow.js `EAT_MS`) */
  await page.click('[data-asked-on] [data-asked-off]'); };
/* 폰의 거르기 칸은 접혀 선다 — 하단 「검색」이 펴는 길로 편다 */
const unfold = (page) => page.evaluate(() => window._wfUnfold(document.querySelector('[data-wd-filter]')));
const settled = (page, on) => page.waitForFunction(([sel, on]) => { const r = document.querySelector(sel);
  return r && !r.hasAttribute('aria-busy') && (r.getAttribute('data-asked') === '1') === on; }, [ROOT, on], { timeout: 8000 });
const toast = (page) => page.evaluate(() => [...document.querySelectorAll('.toast')].map((t) => t.textContent).join('|'));
"""


# 작업 탭의 둘은 a·new 다. 닫힌 둘(b, 인계로 닫힌 old)은 끝남 탭의 것이라 안 세고 「끝남 탭에서 n」 층에 선다
COUNT = {"turn": "이슈 2건", "made": "이슈 4건"}


def _browse(tmp_path, scene, ids=None):
    js = tmp_path / "scene.mjs"
    js.write_text(_LIB.replace("__PW__", pw_stage_off(PW)) + swap_js() + "try {\n" + scene
                  + "\n} finally { await b.close(); }\nconsole.log(JSON.stringify(out));\n", encoding="utf-8")
    with LiveConsole() as c:
        c.ready_list()
        p = subprocess.run(["node", str(js), c.base, json.dumps(ids or {})], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr[-3000:]
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert "errors" not in out, out["errors"]
    return out


def test_toggle_swaps_the_list_in_place_and_fixes_every_address(tmp_path, seed):  # noqa: F811
    _unsent(seed["a"])
    got = _browse(tmp_path, r"""
      for (const v of ['turn', 'made']) {
        const { ctx, page, net } = await open(PATH[v]), r = out[v] = {};
        r.before = await state(page);
        /* 몸통 밖 폼의 돌아올 자리 — 지금 이 쪽에는 서지 않는 때가 많아 하나 끼운다 */
        await page.evaluate(() => document.body.insertAdjacentHTML('beforeend', '<form><input type="hidden" name="back" value="/issues?view=made"></form>'));
        net.plan = [{ ms: 400 }];
        await press(page); await wait(120);
        r.mid = await state(page);
        await settled(page, true);
        r.on = await state(page);
        r.links = await page.evaluate(() => { const h = (s) => [...document.querySelectorAll(s)].map((x) => x.getAttribute('href') || x.value);
          return { seg: h('nav.wf-tabs a[data-keepq]'), tab: h('a[data-wtab]'), fab: ['turn', 'made'].flatMap((k) => h(`a.fabact[data-fk="${k}"]`)),
            back: [...document.querySelectorAll('form input[name=back]')].filter((x) => !x.closest('[data-pane]') && /^\/issues\?/.test(x.value)).map((x) => x.value),
            opt: h('option[data-keepq]') }; });
        r.docs = net.docs;
        await off(page); await settled(page, false); await wait(150);
        r.off = await state(page); r.frags = net.frags;
        r.linksOff = await page.evaluate(() => [...document.querySelectorAll('a[data-keepq],a[data-wtab],a.fabact[data-fk],option[data-keepq],input[name=back]')]
          .map((x) => x.getAttribute('href') || x.value || '').filter((x) => /asked/.test(x)));
        await ctx.close();
      }
    """)
    src = {"turn": "/issues/flow?asked=1", "made": "/issues/made/rows?view=made&asked=1"}
    for v, r in got.items():
        assert r["before"]["asked"] is None and r["before"]["n"] == "" and r["before"]["box"] is None, v
        assert r["mid"]["busy"] == "true" and r["mid"]["item"] and r["mid"]["asked"] is None, v            # 받는 동안
        assert "asked=1" in r["mid"]["url"] and r["docs"] == 1, v                                        # 쪽을 새로 안 연다
        on = r["on"]
        assert on["asked"] == "1" and on["busy"] is None and on["box"] is True and on["line"] and on["item"], v
        assert {seed["a"], seed["new"]} <= set(on["keys"]) and not {seed["x"], seed["y"]} & set(on["keys"]), v
        assert on["n"] == COUNT[v]
        assert on["guides"] is (v == "turn"), v                                  # 글 없이 설 길잡이는 차례별 만든 순 줄뿐이다
        assert r["frags"][0] == src[v]
        for k, n in (("seg", 1 if v == "turn" else 2), ("fab", 2)):      # 작업 화면의 글 싣는 탭은 만든 순, 그 밖은 작업·만든 순
            assert len(r["links"][k]) == n and all("asked=1" in h for h in r["links"][k]), (v, k, r["links"][k])
        assert all("asked=1" in h for k in ("tab", "back", "opt") for h in r["links"][k]), (v, r["links"])
        assert not r["off"]["item"] and not r["off"]["line"] and r["off"]["keys"] == r["before"]["keys"] and r["off"]["n"] == "" and r["off"]["box"] is None, v
        assert "asked" not in r["off"]["url"] and r["linksOff"] == [], v
    assert got["turn"]["links"]["tab"] and got["turn"]["links"]["back"] and got["made"]["links"]["opt"]
    assert {seed["b"], seed["old"]} <= set(got["turn"]["on"]["keys"])            # 다른 탭 층 「끝남 탭에서 2」가 선 채다
    assert got["turn"]["on"]["aside"] == "끝남 탭에서 2" and got["made"]["on"]["aside"] is None


def test_last_press_wins_when_answers_cross(tmp_path, seed):  # noqa: F811
    got = _browse(tmp_path, r"""
      for (const v of ['turn', 'made']) {
        const { ctx, page, net } = await open(PATH[v]), r = out[v] = {};
        net.plan = [{ ms: 900 }, { ms: 500 }, { ms: 50 }];
        await press(page); await press(page); await press(page);
        await settled(page, true); await wait(1100);
        r.on = await state(page); r.toast = await toast(page); r.n = net.frags.length;
        await ctx.close();
      }
    """)
    for v, r in got.items():
        assert r["n"] == 3 and r["on"]["asked"] == "1" and r["on"]["item"] and "asked=1" in r["on"]["url"] and r["toast"] == "", v


def test_failure_puts_chip_address_and_links_back(tmp_path, seed):  # noqa: F811
    got = _browse(tmp_path, r"""
      const day = new Date().toISOString().slice(0, 10);
      for (const [k, p, plan] of [['turn', PATH.turn], ['made', PATH.made + '&from=' + I.day]]) {
        const { ctx, page, net } = await open(p), r = out[k] = {};
        r.before = await state(page);
        net.plan = [{ fail: 1, ms: 200 }];
        await press(page); await wait(60); r.mid = (await state(page)).url;
        await settled(page, false); await wait(100);
        r.after = await state(page); r.toast = await toast(page);
        r.links = await page.evaluate(() => [...document.querySelectorAll('a[data-keepq],a[data-wtab],a.fabact[data-fk]')].map((x) => x.getAttribute('href')).filter((h) => /asked/.test(h)));
        await ctx.close();
      }
      /* 켠 채 끄다가 못 받으면 켠 채로 되돌아간다 */
      const { page, net } = await open('/issues?asked=1'); net.plan = [{ fail: 1 }];
      await off(page); await settled(page, true); await wait(100);
      out.back = await state(page);
    """, {"day": __import__("time").strftime("%Y-%m-%d")})
    for v in ("turn", "made"):
        r = got[v]
        assert r["after"] == r["before"], v                                      # 칩·주소(`from` 까지)·행·수가 처음 그대로다
        assert "내 요청 필터를 못 받았다" in r["toast"] and r["links"] == [], v
    assert "from=" not in got["made"]["mid"] and "asked=1" in got["made"]["mid"]
    assert got["back"]["item"] and got["back"]["line"] and "asked=1" in got["back"]["url"] and got["back"]["n"] == COUNT["turn"]


def test_a_soft_refresh_crossing_the_toggle_still_lands_the_chip(tmp_path, seed):  # noqa: F811
    """칩 받기가 나간 사이 다른 받기(30초 갱신·쓰기 뒤 갱신)가 앞지르면 그 받기가 칩 목록을 세운다 — 목록 안 접이가 열려 바빠도."""
    got = _browse(tmp_path, r"""
      const { page, net } = await open('/issues');
      await page.evaluate(() => { const d = document.createElement('details'); d.open = true; document.querySelector('[data-pane=list]').append(d); });
      net.plan = [{ ms: 300 }, { ms: 500 }];
      await press(page); await wait(60);
      await page.evaluate(() => { window._wfRefreshSoft(); });
      await settled(page, true); await wait(100);
      out.ok = await state(page); out.toast = await toast(page);
      /* 앞지른 받기가 지면 되돌린다 */
      await off(page); await settled(page, false);
      net.plan = [{ ms: 200 }, { ms: 400, fail: 1 }];
      await press(page); await wait(60); await page.evaluate(() => { window._wfRefreshSoft(); });
      await settled(page, false); await wait(100);
      out.bad = await state(page); out.badToast = await toast(page);
    """)
    assert got["ok"]["asked"] == "1" and got["ok"]["item"] and got["toast"] == ""
    assert not got["bad"]["item"] and "asked" not in got["bad"]["url"] and "못 받았다" in got["badToast"]


def test_typing_with_the_chip_hides_the_bundle_and_clearing_brings_it_back(tmp_path, seed):  # noqa: F811
    _unsent(seed["a"])
    got = _browse(tmp_path, r"""
      for (const v of ['turn', 'made']) {
        const { ctx, page, net } = await open(PATH[v] + (v === 'turn' ? '?' : '&') + 'asked=1'), r = out[v] = {};
        r.load = await state(page); r.loadFrags = net.frags.length;             /* 주소로 연 쪽 — 안 받고도 수가 선다 */
        net.plan = [{ ms: 400 }, { ms: 400 }];
        await page.fill('[data-wd-filter]', '가나'); r.typed = await state(page);
        await wait(1000); r.server = await state(page);
        await page.fill('[data-wd-filter]', ''); await wait(1000); r.cleared = await state(page);
        await page.fill('[data-wd-filter]', '없는낱말'); await wait(1000); r.zero = await page.evaluate(() => !document.querySelector('[data-wd-fzero]').hidden);
        await ctx.close();
      }
      /* 글이 있는 채로 켠다 */
      const { page, net } = await open('/issues?q=%EA%B0%80%EB%82%98');
      out.q0 = await state(page); await press(page); await settled(page, true); await wait(100); out.q1 = await state(page); out.qf = net.frags;
    """)
    for v in ("turn", "made"):
        r = got[v]
        assert r["load"]["n"] == COUNT[v] and r["load"]["box"] and r["loadFrags"] == 0, v
        assert r["typed"]["box"] is False and r["typed"]["keys"] == [seed["a"]], v
        assert r["server"]["keys"] == [seed["a"]] and "asked=1" in r["server"]["url"] and r["server"]["n"] == "이슈 1건", v
        assert r["cleared"] == r["load"], v
        assert r["zero"], v
    assert {seed["a"], seed["x"]} <= set(got["q0"]["keys"]) and got["q1"]["keys"] == [seed["a"]] and got["q1"]["n"] == "이슈 1건"
    assert len(got["qf"]) == 1 and "asked=1" in got["qf"][0] and "q=" in got["qf"][0]


def test_number_jump_text_is_not_sent_with_the_chip(tmp_path, seed):  # noqa: F811
    """번호 주소 꼴 글이 칸에 있으면 글 없이 받는다 — 실으면 서버가 그 이슈로 302 하거나 빈 목록이 온다."""
    got = _browse(tmp_path, r"""
      for (const v of ['turn', 'made']) {
        const { ctx, page, net } = await open(PATH[v]), r = out[v] = {};
        await page.fill('[data-wd-filter]', '#999'); await wait(250);
        await press(page); await settled(page, true); r.frags = net.frags; r.s = await state(page); await ctx.close();
      }
    """)
    for v, r in got.items():
        assert len(r["frags"]) == 1 and "q=" not in r["frags"][0] and "asked=1" in r["frags"][0] and seed["a"] in r["s"]["keys"], v


def test_the_off_link_turns_the_chip_off_in_place(tmp_path):
    import myreq_data as d
    import tracker
    conn = tracker.connect(); d.issue(conn, "가나 남의 것", at=d.stamp(NOW, 880)); conn.close()
    got = _browse(tmp_path, r"""
      for (const v of ['turn', 'made']) {
        const { ctx, page, net } = await open(PATH[v] + (v === 'turn' ? '?' : '&') + 'asked=1'), r = out[v] = {};
        r.on = await state(page);
        await page.click('[data-asked-off]'); await settled(page, false); await wait(150);
        r.off = await state(page); r.frags = net.frags.length;
        r.rows = await page.evaluate((s) => document.querySelector(s).querySelectorAll('[data-title][data-key]').length, ROOT); await ctx.close();   /* 차례별은 대기 접이 안이다 */
      }
    """)
    for v, r in got.items():
        assert r["on"]["keys"] == [] and r["on"]["n"] == "이슈 0건" and r["on"]["guides"] is False, v
        assert r["rows"] == 1 and not r["off"]["item"] and "asked" not in r["off"]["url"] and r["frags"] == 1, v


def test_made_day_jump_and_order_menu_follow_the_chip(tmp_path, seed):  # noqa: F811
    got = _browse(tmp_path, r"""
      const items = (page) => page.evaluate(() => { const s = document.querySelector('[data-pact="viewmore"]');
        return { it: [...s.parentNode.querySelectorAll('a[data-keepq]')].map((a) => [a.textContent, a.getAttribute('href')]),
          rest: s.parentNode.querySelectorAll('.rmenu a:not([data-keepq])').length }; });
      let o = await open('/issues?view=made&from=' + I.day);
      out.off = await items(o.page);
      await press(o.page); await settled(o.page, true); out.on = await items(o.page); out.url = (await state(o.page)).url;
      await o.page.fill('[data-wd-filter]', '가나'); await wait(400); out.typed = await items(o.page);
      await o.page.fill('[data-wd-filter]', ''); await off(o.page); await settled(o.page, false); await wait(400); out.again = await items(o.page);
      o = await open('/issues?view=made&order=asc&from=' + I.day);
      await press(o.page); await settled(o.page, true); out.asc = { m: await items(o.page), url: (await state(o.page)).url };
    """, {"day": __import__("time").strftime("%Y-%m-%d")})
    names = lambda m: [n for n, _h in m["it"]]
    assert names(got["off"]) == ["만든 순을 오래된 번호부터", "처리된 순으로"]
    assert names(got["on"]) == ["만든 순을 최신 번호부터", "만든 순을 오래된 번호부터", "처리된 순으로"]
    assert all("asked=1" in h for _n, h in got["on"]["it"]) and got["on"]["rest"] == got["off"]["rest"] > 2
    assert got["url"] == "/issues?view=made&asked=1"                             # 날 축이 바뀌어 `from` 을 뺀다
    assert all("q=" in h for _n, h in got["typed"]["it"])
    assert names(got["again"]) == names(got["off"]) and all("asked" not in h for _n, h in got["again"]["it"])
    assert names(got["asc"]["m"])[0] == "보낸 순으로" and "from=" in got["asc"]["url"] and "order=asc" in got["asc"]["url"]


def test_refresh_keeps_the_chip_and_waits_for_an_open_bundle_row(tmp_path, seed):  # noqa: F811
    _unsent(seed["a"])
    got = _browse(tmp_path, r"""
      const { page, net } = await open('/issues?asked=1');
      const soft = () => page.evaluate(async () => { const r = document.querySelector('[data-pane=list]'); const v = await window._wfRefreshSoft();
        return [v, r.isConnected]; });
      out.plain = await soft(); out.url = net.frags[0];
      await wait(450);                                                           /* 갈린 직후 0.4초는 누름을 삼킨다(flow.js `EAT_MS`) */
      await page.click('.rq-pre'); out.open = await soft();
      await page.click('.rq-pre'); out.shut = await soft();
      out.s = await state(page);
    """)
    assert got["plain"] == [True, False] and got["url"] == "/issues/flow?asked=1"
    assert got["open"] == ["later", True] and got["shut"] == [True, False] and got["s"]["asked"] == "1"


_ROW = r"""
const row = (page) => page.evaluate(() => { const r = document.querySelector('.rq-pre'), d = r.nextElementSibling;
  return [r.getAttribute('aria-expanded'), !!d.offsetParent, r.hidden]; });
const menus = (page) => page.evaluate(() => [document.querySelectorAll('.tk-lpb').length, [...document.querySelectorAll('.tk-lpb')].filter((m) => m.offsetParent || getComputedStyle(m).display !== 'none').length]);
"""


@pytest.mark.parametrize("view", ["turn", "made"])
def test_bundle_row_opens_in_place_and_binds_again_after_a_swap(view, tmp_path, seed):  # noqa: F811
    cid = _unsent(seed["a"])
    got = _browse(tmp_path, _ROW + r"""
      for (const [w, x] of [[1280, {}], [390, PHONE]]) {
        const { ctx, page, net } = await open(PATH[I.view] + (I.view === 'turn' ? '?' : '&') + 'asked=1', w, x), r = out[w] = {};
        const hit = (s) => x.hasTouch ? page.tap(s) : page.click(s);
        r.first = await row(page); await hit('.rq-pre'); r.open = await row(page); await hit('.rq-pre'); r.shut = await row(page);
        /* 조각으로 두 번 갈린 뒤 — 새 묶음에 한 벌만 붙는다 */
        if (x.hasTouch) await unfold(page);
        await afterSwap(page, () => page.fill('[data-wd-filter]', '가나')); await afterSwap(page, () => page.fill('[data-wd-filter]', ''), 2);
        await hit('.rq-pre'); r.again = await row(page);
        await hit('.rq-predet [data-pact=when]'); await wait(300); r.menu = await menus(page);
        /* 넓은 창의 메뉴는 손잡이 왼쪽 끝에서 펴진다 — 본문 왼쪽 레일 밑으로 들어가면 끝 줄이 가린다 */
        r.lead = await page.evaluate(() => { const m = [...document.querySelectorAll('.tk-lpb')].find((e) => e.getClientRects().length), b = document.querySelector('.rq-predet [data-pact=when]');
          return Math.round(m.getBoundingClientRect().left - b.getBoundingClientRect().left); });
        await page.keyboard.press('Escape'); await wait(400); r.esc = await menus(page);
        await hit('.rq-predet [data-pact=when]'); await wait(300);
        await Promise.all([page.waitForNavigation(), page.click('.tk-lpb [data-when=kept]')]);
        r.posts = net.posts; r.after = await state(page); r.wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
        await ctx.close();
      }
    """, {"view": view})
    for w, r in got.items():
        assert r["first"] == ["false", False, False] and r["open"] == ["true", True, False] and r["shut"] == ["false", False, False], (w, r)
        assert r["again"] == ["true", True, False] and r["menu"] == [1, 1] and r["esc"] == [1, 0], (w, r)
        assert w != "1280" or abs(r["lead"]) <= 1, (w, r)
        assert [(p["path"], p["f"]["id"], p["f"]["due"], bool(p["f"]["token"])) for p in r["posts"]] \
            == [(f'/issues/{seed["a"]}/sessionchat/keep/when', str(cid), "", True)], w
        assert "asked=1" in r["after"]["url"] and r["after"]["item"] and r["after"]["box"] and r["wide"] <= 0, w


@pytest.mark.parametrize("phone", [False, True])
def test_deleted_bundle_row_stays_hidden_across_a_swap_and_undo_brings_it_back(phone, tmp_path, seed):  # noqa: F811
    """폰은 메뉴가 바닥에 붙는다 — 하단 탭에 가리면 끝 줄 「지우기」가 안 눌린다(이슈 #20558)."""
    _unsent(seed["a"])
    got = _browse(tmp_path, _ROW + r"""
      const { page, net } = await open('/issues?asked=1', I.phone ? 390 : 1280, I.phone ? PHONE : {});
      const hit = (s) => I.phone ? page.tap(s, { timeout: 5000 }) : page.click(s, { timeout: 5000 });
      await hit('.rq-pre'); await hit('.rq-predet [data-pact=when]'); await wait(300);
      await hit('.tk-lpb [data-when=delete]'); await wait(300);
      const seen = () => page.evaluate(() => [...document.querySelectorAll('.rq-pre,.rq-predet')].map((x) => !!x.offsetParent));
      out.gone = await seen();
      out.soft = await page.evaluate(() => window._wfRefreshSoft()); out.swapped = await seen();
      await hit('.toast button'); await wait(200); out.undo = await seen(); out.posts = net.posts;
    """, {"phone": phone})
    assert got == {"gone": [False, False], "soft": True, "swapped": [False, False], "undo": [True, False], "posts": []}


def test_delete_grace_end_never_reloads_the_page(tmp_path, seed):  # noqa: F811
    """유예가 끝나 지우기가 나가도 쪽을 다시 읽지 않는다 — 그새 「할 일 한 줄」에 치던 글과 초점이 남고 그 줄만 빠진다. 못 지우면 줄이 돌아온다."""
    _unsent(seed["a"])
    _unsent(seed["new"], mid="c0000u002", text="둘째 글")
    got = _browse(tmp_path, _ROW + r"""
      const drop = async (page) => { await page.click('.rq-pre:not([hidden])'); await page.click('.rq-predet:not([hidden]) [data-pact=when]'); await wait(300);
        await page.click('.tk-lpb [data-when=delete]'); };
      const seen = (page) => page.evaluate(() => ({ rows: [...document.querySelectorAll('.rq-pre')].filter((x) => x.offsetParent).length,
        head: (document.querySelector('[data-unsent-box] .rq-dh') || {}).textContent || null, menus: document.querySelectorAll('body > .tk-lpb').length }));
      const p2 = await open('/issues?view=made&asked=1');
      await p2.page.route('**/sessionchat/keep/delete', (r) => r.fulfill({ status: 500, contentType: 'application/json', body: '{"ok":false,"error":"못 지웠다"}' }));
      await drop(p2.page); await wait(200); out.hid = await seen(p2.page); await wait(12500); out.back = await seen(p2.page); out.docs3 = p2.net.docs;
      await p2.ctx.close();
      const { page, net } = await open('/issues?t=mine&asked=1');
      let dels = 0;                                                              /* 진짜로 지운다 — 대역으로 받으면 30초 갱신이 남은 글을 되살린다 */
      await page.route('**/sessionchat/keep/delete', (r) => { dels++; return r.continue(); });
      await drop(page);
      const inp = await page.evaluateHandle(() => [...document.querySelectorAll('input[type=text],input:not([type]),textarea')].find((x) => x.offsetParent));
      await inp.focus(); await page.keyboard.type('치던 글');
      await wait(11500);
      out.one = await seen(page); out.docs = net.docs; out.posts = dels;
      out.val = await inp.evaluate((x) => [x.value, document.activeElement === x]);
      await inp.evaluate((x) => { x.value = ''; x.dispatchEvent(new Event('input', { bubbles: true })); x.blur(); }); await page.mouse.click(5, 5); await wait(200);      /* 한 줄 담기의 「기한」 줄이 묶음을 덮는다 */
      await drop(page); await wait(11500); out.none = await seen(page); out.docs2 = net.docs;
    """)
    assert got["one"] == {"rows": 1, "head": "보내기 전 1", "menus": 1} and got["docs"] == 1 and got["posts"] == 1
    assert got["val"] == ["치던 글", True]
    assert got["none"] == {"rows": 0, "head": None, "menus": 0} and got["docs2"] == 1
    assert got["hid"]["rows"] == 1 and got["back"]["rows"] == 2 and got["docs3"] == 1


def test_sending_now_removes_only_that_row_and_keeps_typed_text(tmp_path, seed):  # noqa: F811
    """「지금 보내기」가 나갔거나(200) 이미 나간 글이면(409 `late`) 그 줄만 빠진다 — 쪽을 다시 읽지 않아 치던 글이 남는다. 시각만 바꾼 글은 치던 글이 있으면
    새로 읽지 않고 줄을 접어 30초 갱신이 이어진다."""
    _unsent(seed["a"])
    _unsent(seed["new"], mid="c0000u002", text="둘째 글")
    got = _browse(tmp_path, _ROW + r"""
      const when = async (page, w) => { await page.click('.rq-pre'); await page.click('.rq-predet:not([hidden]) [data-pact=when]'); await wait(300); await page.click('.tk-lpb [data-when=' + w + ']'); };
      const seen = (page) => page.evaluate(() => ({ rows: document.querySelectorAll('.rq-pre').length, open: document.querySelectorAll('.rq-pre[aria-expanded=true]').length,
        head: (document.querySelector('[data-unsent-box] .rq-dh') || {}).textContent || null, val: (document.querySelector('[data-zz]') || {}).value }));
      for (const v of ['turn', 'made']) {
        const { ctx, page, net } = await open(PATH[v] + (v === 'turn' ? '?' : '&') + 'asked=1'), r = out[v] = {};
        await page.route('**/issues/flow*', (q) => q.abort());                   /* 보내기는 대역이라 DB 에 글이 남는다 — 자동 갱신이 되살리지 못하게 */
        await page.evaluate(() => document.body.insertAdjacentHTML('beforeend', '<input type="text" data-zz>')); await page.fill('[data-zz]', '치던 글');
        await when(page, 'kept'); await wait(900); r.when = await seen(page);
        await page.route('**/sessionchat/keep/send', (q) => q.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true,"state":"sent"}' }));
        await when(page, 'now'); await wait(900); r.sent = await seen(page);
        await page.route('**/sessionchat/keep/send', (q) => q.fulfill({ status: 409, contentType: 'application/json', body: '{"error":"이미 나갔다","late":"sent"}' }));
        await when(page, 'now'); await wait(1600); r.late = await seen(page); r.docs = net.docs;
        await ctx.close();
      }
    """)
    for v, r in got.items():
        assert r["when"] == {"rows": 2, "open": 0, "head": "보내기 전 2", "val": "치던 글"}, v
        assert r["sent"] == {"rows": 1, "open": 0, "head": "보내기 전 1", "val": "치던 글"}, v
        assert r["late"]["rows"] == 0 and r["late"]["head"] is None and r["docs"] == 1, v


def test_failed_off_after_another_refresh_landed_the_chip_goes_back_to_on(tmp_path, seed):  # noqa: F811
    """켜기 받기가 늦은 사이 보통 갱신이 칩 목록을 세웠다. 그 뒤 끄기를 못 받으면 칩도 켠 채로 돌아간다 — 걸러진 목록 위에 꺼진 칩이 남지 않는다."""
    got = _browse(tmp_path, r"""
      const { page, net } = await open('/issues');
      net.plan = [{ ms: 1500 }, {}, { ms: 100, fail: 1 }];
      await press(page); await wait(60); await page.evaluate(() => window._wfRefreshSoft());
      await page.waitForFunction(() => document.querySelector('[data-pane=list]').hasAttribute('data-asked'));
      await off(page); await wait(2200);
      out.s = await state(page); out.toast = await toast(page);
    """)
    s = got["s"]
    assert s["asked"] == "1" and s["item"] and s["line"] and "asked=1" in s["url"] and s["busy"] is None and "못 받았다" in got["toast"]


def test_chip_off_removes_the_old_menu(tmp_path, seed):  # noqa: F811
    _unsent(seed["a"])
    got = _browse(tmp_path, _ROW + r"""
      for (const v of ['turn', 'made']) {
        const { ctx, page } = await open(PATH[v] + (v === 'turn' ? '?' : '&') + 'asked=1');
        out[v] = [await menus(page)]; await off(page); await settled(page, false); out[v].push(await menus(page)); await ctx.close();
      }
    """)
    assert got == {"turn": [[1, 0], [0, 0]], "made": [[1, 0], [0, 0]]}


def test_stage_head_tabs_follow_the_chip(tmp_path, seed):  # noqa: F811
    """폰 단계 이동(이슈 #20200) — 껍데기의 면 줄은 칸 문서 `<body data-faces>` 를 읽는다. 칩을 켜면 그 주소도 `asked=1` 을 싣는다."""
    got = _browse(tmp_path, r"""
      const ctx = await b.newContext({ viewport: { width: 390, height: 800 }, ...PHONE });
      await ctx.addCookies([{ name: 'wd_stage', value: '1', url: BASE }]);
      const page = await ctx.newPage(); await page.goto(BASE + '/issues');
      await page.waitForFunction(() => document.querySelectorAll('nav.sg-faces a').length > 2, null, { timeout: 8000 });
      let f = null; for (let i = 0; i < 40 && !f; i++) { for (const x of page.frames()) if (x !== page.mainFrame() && await x.$('button[data-asked-set]')) f = x; await wait(100); }
      const faces = () => page.evaluate(() => [...document.querySelectorAll('nav.sg-faces a')].map((a) => a.getAttribute('href')));
      out.before = await faces();
      await f.evaluate(() => { document.querySelector('button[data-asked-set]').click(); });
      await f.waitForFunction(() => { const r = document.querySelector('[data-pane=list]'); return r && r.hasAttribute('data-asked'); });
      out.on = await faces();
      await f.evaluate(() => { document.querySelector('[data-asked-on] [data-asked-off]').click(); });
      await f.waitForFunction(() => { const r = document.querySelector('[data-pane=list]'); return r && !r.hasAttribute('data-asked'); });
      out.off = await faces();
    """)
    assert not any("asked" in h for h in got["before"]) and got["off"] == got["before"]
    mine = lambda h: "/issues?t=" in h or "/issues?view=made" in h          # 목록 탭 셋과 만든 순
    on = [h for h in got["on"] if mine(h)]
    assert len(on) == 4 and all("asked=1" in h for h in on) and [h for h in got["on"] if h not in on] == [h for h in got["before"] if not mine(h)]


def test_scripts_find_places_by_data_attributes():
    for js in (ui.ISSUEFIND_JS, ui.MADELIST_JS):
        assert ".wf-tools" not in js and ".fabact" not in js
