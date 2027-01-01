"""이슈 화면의 한 줄 머리(이슈 #20762 설계 7절) — 진짜 콘솔(`LiveConsole`)을 실제 브라우저로 연다.

- 폭 1180 이상은 탭, 거르기 칸, ⋯, 새 이슈가 한 줄이다. 최근 칩이 있어도 둘째 줄이 생기지 않는다. 「내가 할 일」에 「오늘 n」 표지가 서도, 최근 칩의 이름이 길어도
  같다(이슈 #20869) — 자리가 모자라면 칩이 빠진다.
- 좁은 창과 큰 글자는 도구줄째 둘째 줄로 내려가고 어느 폭에서도 옆으로 넘치거나 겹치지 않는다.
- 폰은 탭 줄 오른쪽 끝에 보는 저장소가 선다 — 「전체」면 아이콘만, 고르면 그 이름이다.
- ⋯ 의 앞쪽 줄마다 제 일을 하고, 폰은 ＋ 「이 화면」의 「더 보기」가 같은 메뉴를 연다.
모두 펼치기의 접이는 test_foldall_js.py, 「내 요청만 보기」의 받기와 되돌리기는 test_asked_js.py 가 잰다. Playwright·node 가 없으면 건너뛴다."""
import json
import subprocess

import pytest

import console
import flow_view as fv
import pulse_view
import ui
from helpers import LiveConsole, pw_stage_off
from test_asked_view import seed  # noqa: F401 — seed 는 픽스처다
from test_decpanel_js import PW, needs_browser
from test_pulse_view import AT, entry

pytestmark = needs_browser

_JS = r"""
import { chromium } from '__PW__';
const BASE = process.argv[2], I = JSON.parse(process.argv[3]), out = { wide: {}, today: {}, narrow: {}, errs: [] };
const b = await chromium.launch(), wait = (ms) => new Promise((r) => setTimeout(r, ms));
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
const VIEWS = { work: '/issues?t=work', mine: '/issues?t=mine', done: '/issues?t=done', made: '/issues?view=made', chains: '/issues?view=chains' };
async function open(path, opts, pulse){
  const ctx = await b.newContext(opts);
  await ctx.addInitScript(() => { try { localStorage.setItem('wd.recent', JSON.stringify([{ p: '/merge', t: localStorage.getItem('test.long') === '1' ? '이것도 이름이 긴 최근 화면' : '머지' }, { p: '/code', t: '아주 긴 이름의 최근 화면' }, { p: '/decisions', t: '결정' }])); } catch (e) {} });
  await ctx.route('**/*', (r) => { const u = new URL(r.request().url());
    if (u.origin !== BASE) return r.abort();
    if (pulse && u.pathname === '/issues/pulse') return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(pulse()) });
    return r.continue().catch(() => {}); });
  const page = await ctx.newPage(); page.on('pageerror', (e) => out.errs.push(path + ' ' + e.message));
  await go(page, path); return { ctx, page };
}
async function go(page, path){ await page.goto(BASE + path);
  await page.addStyleTag({ content: '.msr{display:inline-block;width:1.2em;overflow:hidden;white-space:nowrap}' }); await wait(120); }     /* 글꼴이 없어 아이콘 이름이 글자로 넓게 선다 */
const head = (page) => page.evaluate(() => {
  const top = document.querySelector('body>.top'), R = (e) => { const r = e.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; };
  const seen = (s) => { const e = top.querySelector(s); if (!e || !e.checkVisibility({ visibilityProperty: true })) return null; const r = R(e); return r.w > 1 ? r : null; };
  const at = { tabs: seen('nav.wf-tabs'), box: seen('.wf-bar .fbox'), more: seen('.wf-tools>summary'), neu: seen('.wf-bar .ni-new'), sec: seen('.topsec'), search: seen('.topsearch'), scope: seen('.topscope'), recent: seen('.recents'), sub: seen('p.sub') };
  const kids = Object.entries(at).filter((x) => x[1]), hits = [];
  kids.forEach((x, i) => kids.slice(i + 1).forEach((y) => { const a = x[1], c = y[1]; if (a.l < c.r - 1 && c.l < a.r - 1 && a.t < c.b - 1 && c.t < a.b - 1) hits.push(x[0] + '×' + y[0]); }));
  const mid = (r) => r && Math.round((r.t + r.b) / 2);
  return { over: document.documentElement.scrollWidth - innerWidth, hits, at, top: R(top), rows: [...new Set(['tabs', 'box', 'more', 'neu'].filter((k) => at[k]).map((k) => Math.round(mid(at[k]) / 6)))].length,
    lines: Object.fromEntries(kids.map(([k, r]) => [k, mid(r)])) };
});
const items = (page) => page.evaluate(() => [...document.querySelector('.wf-tools .rmenu').children].filter((x) => x.checkVisibility()).map((x) => x.tagName === 'HR' ? '—' : (x.querySelector('summary') || x).textContent.replace(/check$/, '').trim()));
const list = (page, on) => page.waitForFunction((on) => { const r = document.querySelector('[data-pane=list]'); return r && !r.hasAttribute('aria-busy') && (r.getAttribute('data-asked') === '1') === on; }, on);
try {
  { const { ctx, page } = await open(VIEWS.work, { viewport: { width: 1280, height: 900 } });
    for (const w of [1180, 1280, 1440, 1920]) for (const v in VIEWS) { await page.setViewportSize({ width: w, height: 900 }); await go(page, VIEWS[v]); out.wide[v + w] = await head(page); }
    /* 「오늘 n」 표지가 선 머리 — 칩 이름이 짧을 때와 둘 다 길 때. 폭만 바꿔 가며 잰다 */
    for (const long of [0, 1]) for (const v in VIEWS) { await page.evaluate((l) => localStorage.setItem('test.long', l), long); await go(page, VIEWS[v]);
      for (const w of [1180, 1240, 1280, 1439, 1440, 1480, 1920]) { await page.setViewportSize({ width: w, height: 900 });
        let m;
        for (let n = 0; n < 9; n++) {      /* 목록이 새로 서면 화면이 제 수(0)로 표지를 걷는다 — 재고 난 뒤에도 서 있을 때만 쓴다 */
          await page.evaluate((h) => { const t = document.querySelector('nav.wf-tabs a[data-wtab=mine]'); if (!t.querySelector('[data-tn]')) t.insertAdjacentHTML('beforeend', h); }, I.today);
          await wait(40); m = out.today[v + (long ? 'L' : 'S') + w] = await head(page);
          m.word = await page.evaluate(() => { const e = document.querySelector('.wf-tnw'); return e && e.checkVisibility(); });
          if (m.word !== null) break; }
        m.chips = await page.evaluate(() => { const b = document.querySelector('.recents').getBoundingClientRect(); return [...document.querySelectorAll('.rchip')].filter((c) => { const r = c.getBoundingClientRect(); return r.width > 1 && r.bottom <= b.bottom + 1; }).length; });
        /* 글을 치면 건수와 지우기가 칸 안에 선다 — 그래도 친 글이 보인다 */
        if (v !== 'chains' && w % 20 === 0) { const f = '.top [data-wd-filter]'; await page.click(f); await page.keyboard.type('보고서 초안'); await wait(60); const t = await head(page);
          m.typed = await page.evaluate((f) => { const e = document.querySelector(f); return [e.value, e.clientWidth]; }, f); m.typed.push(t.rows, t.top.h); await page.fill(f, ''); await page.evaluate(() => document.activeElement.blur()); } } }
    await page.evaluate(() => localStorage.removeItem('test.long'));
    for (const w of [1024, 768]) for (const v in VIEWS) { await page.setViewportSize({ width: w, height: 900 }); await go(page, VIEWS[v]); out.narrow[v + w] = await head(page); }
    for (const w of [1440, 1280, 1024, 768]) { await page.setViewportSize({ width: w, height: 900 }); await go(page, VIEWS.work);
      await page.evaluate(() => { const r = document.documentElement; r.style.setProperty('--uz', '1.4'); r.style.setProperty('--uzr', '1.4'); r.setAttribute('data-big', ''); }); await wait(60); out.narrow['big' + w] = await head(page); }
    await ctx.close(); }
  /* ⋯ 와 키 */
  { const { ctx, page } = await open('/issues', { viewport: { width: 1280, height: 900 } });
    await page.evaluate(() => document.activeElement.blur()); await page.keyboard.press('f');
    out.f = await page.evaluate(() => document.activeElement.matches('.top [data-wd-filter]')); await page.evaluate(() => document.activeElement.blur());
    const menu = '.wf-tools>summary';
    await page.click(menu); out.items = await items(page);
    await page.click('.wf-legend>summary'); await wait(60);
    out.legend = await page.evaluate(() => [document.querySelector('.wf-tools').open, document.querySelector('.wf-legend-b').checkVisibility(), document.documentElement.scrollWidth - innerWidth]);
    await page.click('.wf-tools [data-foldall]'); await wait(80);
    out.all = await page.evaluate(() => { const l = [...document.querySelectorAll('[data-pane=list] [data-sf]')].filter((x) => x.checkVisibility());
      return [document.querySelector('.wf-tools').open, document.querySelector('.wf-tools [data-foldall]').textContent, l.filter((x) => x.getAttribute('aria-expanded') !== 'true').length, l.length > 0]; });
    await page.click(menu); await page.click('button[data-asked-set]'); await list(page, true);
    const state = () => page.evaluate(() => { const r = document.querySelector('[data-pane=list]'), l = r.querySelector('[data-asked-on]');
      return { open: document.querySelector('.wf-tools').open, first: r.firstElementChild === l, line: l && l.textContent, set: document.querySelector('[data-asked-set]').getAttribute('aria-pressed'), url: location.search }; });
    out.on = await state(); await wait(450);
    await page.click('[data-asked-on] a'); await list(page, false); out.off = await state();
    await page.click(menu); await page.click('button[data-asked-set]'); await list(page, true); await page.click(menu);
    out.check = await page.evaluate(() => getComputedStyle(document.querySelector('[data-asked-set] .msr')).visibility);
    await page.click('button[data-asked-set]'); await list(page, false); out.off2 = await state();
    await page.click(menu); await Promise.all([page.waitForNavigation(), page.click('.wf-tools [data-scope-to]')]); await wait(200);
    out.undecided = await page.evaluate(() => ({ url: location.pathname + location.search, now: document.querySelector('[data-scope-name]').textContent, gone: !document.querySelector('.wf-tools [data-scope-to]') }));
    await ctx.close(); }
  /* 처리 중 합계 — 도는 것이 없으면 숨고, 생기면 메뉴를 연 채로 오른다 */
  { let n = 130000; const { ctx, page } = await open('/issues', { viewport: { width: 1280, height: 900 } }, () => { n += 5000; return { state: 'ready', rows: [{ ...I.row, round: n }] }; });
    const tka = () => page.evaluate(() => { const t = document.querySelector('[data-tka]'); return [t.hidden, t.querySelector('b').textContent, t.title]; });
    out.sum = [await tka()];
    await page.evaluate((h) => document.querySelector('#wf-g-run').insertAdjacentHTML('beforeend', '<div class="wf-row">' + h + '</div>'), I.cell);
    await page.click('.wf-tools>summary'); await page.waitForFunction(() => !document.querySelector('[data-tka]').hidden, null, { timeout: 15000 }); out.sum.push(await tka());
    const was = out.sum[1][1]; await page.waitForFunction((w) => document.querySelector('[data-tka] b').textContent !== w, was, { timeout: 15000 }); await wait(1200); out.sum.push(await tka());
    out.sumSeen = await page.isVisible('[data-tka]'); await ctx.close(); }
  /* 폰 */
  { const { ctx, page } = await open('/issues', PHONE);
    out.phone = [await head(page)]; const name = () => page.evaluate(() => { const s = document.querySelector('.topscope'); return s.querySelector('.tsn').checkVisibility() ? s.querySelector('.tsn').textContent : ''; });
    out.names = [await name()];
    await page.tap('label.fabmain'); await wait(350); await page.tap('.fabhere [data-fab-pact=viewmore]'); await wait(350);
    out.pitems = await items(page); out.pin = await page.evaluate(() => { const r = document.querySelector('.wf-tools .rmenu').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth; });
    await page.tap('button[data-asked-set]'); await list(page, true); out.pon = await page.evaluate(() => document.querySelector('[data-asked-on]').checkVisibility());
    await wait(450); await page.tap('[data-asked-on] a'); await list(page, false);
    await page.tap('.topscope'); await page.tap('.scp-o[data-scope-word="none"]'); await page.waitForFunction(() => !document.querySelector('.topscope').hasAttribute('data-all')); await wait(300);
    out.phone.push(await head(page)); out.names.push(await name()); await go(page, '/issues'); out.phone.push(await head(page)); out.names.push(await name());
    for (const v of ['made', 'done', 'chains']) { await go(page, VIEWS[v]); out.phone.push(await head(page)); }
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture
def run(tmp_path, seed, monkeypatch):  # noqa: F811
    monkeypatch.setattr(console, "_read_token", lambda: "T0K")                 # 저장소 고르기(`POST /scope`)가 토큰을 본다
    monkeypatch.setattr(ui, "_page_token", lambda: "T0K")                       # 루트 conftest 가 비워 둔 값
    js = tmp_path / "head.mjs"
    js.write_text(_JS.replace("__PW__", pw_stage_off(PW)), encoding="utf-8")
    e = entry()
    row = {"key": e["key"], "round": 0, "bars": e["bars"], "live": True, "gate": None, "wait": {"k": ""}, "missing": False, "say": pulse_view.said(e, AT)}
    with LiveConsole() as c:
        c.ready_list()
        p = subprocess.run(["node", str(js), c.base, json.dumps({"cell": pulse_view.cell(e, AT, slim=True), "row": row, "today": fv.tab_num(123)})],
                           capture_output=True, text=True, timeout=400)
    assert p.returncode == 0, p.stderr[-3000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_the_issue_head(run):
    """장면마다 콘솔을 새로 띄우지 않게 한 시험이 한 번에 잰다."""
    assert run["errs"] == []
    for k, m in {**run["wide"], **run["today"], **run["narrow"]}.items():
        assert m["over"] <= 0 and m["hits"] == [], (k, m["over"], m["hits"])
        assert m["at"]["more"] and (k.startswith("chains") or m["at"]["box"]["w"] >= 100), (k, m["at"])
    for k, m in run["wide"].items():
        assert m["rows"] == 1 and (k[:4] in ("mine", "done") or m["top"]["h"] <= 44), (k, m["rows"], m["top"])       # 끝남·내가 할 일만 부제가 둘째 줄이다
        assert bool(m["at"]["recent"]) is (int(k[-4:]) >= 1440), k                         # 자리가 있을 때만 최근 칩
        order = [m["at"][x]["l"] for x in ("tabs", "box", "more", "neu") if m["at"][x]]
        assert order == sorted(order), k
    assert len(run["today"]) == 70
    for k, m in run["today"].items():
        w = int(k[-4:])
        assert m["rows"] == 1 and m["top"]["h"] <= (66 if k[:4] in ("mine", "done") else 44), (k, m["rows"], m["top"])
        assert m["word"] is (w >= 1280) and (m["chips"] >= 1) is (w >= 1440), (k, m["word"], m["chips"])      # 좁으면 수만 서고, 칩은 적어도 하나 남는다
        if "typed" in m:
            said, wide, rows, h = m["typed"]
            assert said == "보고서 초안" and wide >= 60 and rows == 1 and h <= m["top"]["h"] + 1, (k, m["typed"])
    assert sum("typed" in m for m in run["today"].values()) == 48
    for w in ("1024", "768"):
        m = run["narrow"]["work" + w]
        assert m["at"]["box"]["t"] >= m["at"]["tabs"]["b"] - 4 and abs(m["at"]["scope"]["t"] + m["at"]["scope"]["b"] - m["at"]["tabs"]["t"] - m["at"]["tabs"]["b"]) < 12
        assert m["at"]["more"]["r"] >= m["top"]["r"] - 60, w                               # 둘째 줄은 머리 폭을 다 쓴다

    assert run["f"] is True
    said = [x.split(" ")[0] if x.startswith("안 정함") else x for x in run["items"]]
    assert said[:5] == ["모두 펼치기", fv.ASKED_ITEM, "안", "행 읽는 법", "—"] and said[5:11] == [fv.STUCK_NAME, "사슬 보기", "기술지원 시작", "조수 시작", "맡길 거리", "머지 큐 열기"]
    assert said[-1] == "따로 열기"
    assert run["legend"] == [True, True, 0]
    assert run["all"] == [False, "모두 접기", 0, True]                                    # 메뉴가 닫히고 접힌 것이 다 펴진다
    on, off, off2 = run["on"], run["off"], run["off2"]
    assert not on["open"] and on["first"] and fv.ASKED_ON in on["line"] and on["set"] == "true" and "asked=1" in on["url"]
    for s in (off, off2):
        assert s["line"] is None and s["set"] == "false" and "asked" not in s["url"] and not s["open"]
    assert run["check"] == "visible"
    assert run["undecided"]["now"] == "안 정함" and run["undecided"]["gone"] and run["undecided"]["url"].startswith("/issues")

    first, seen, later = run["sum"]
    assert first[0] is True and seen[0] is False and later[1] != seen[1] and "처리 중 1개 줄" in later[2] and run["sumSeen"]

    assert run["names"] == ["", "저장소 없음", "저장소 없음"]
    for m in run["phone"]:
        a = m["at"]
        assert m["over"] <= 0 and m["hits"] == [] and a["box"] is None and a["neu"] is None
        assert abs(a["scope"]["r"] - m["top"]["r"]) < 2 and a["scope"]["h"] >= 44 and abs(m["lines"]["scope"] - m["lines"]["tabs"]) <= 3, m
    assert run["pitems"] == [x for x in run["items"] if x not in ("모두 펼치기", fv.STUCK_NAME, "맡길 거리", "따로 열기")]      # 앞 셋은 「이 화면」의 칸이 맡고 폰에는 따로 창이 없다
    assert run["pin"] and run["pon"]
