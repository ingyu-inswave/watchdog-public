"""작업 탭 묶음의 스크립트(이슈 #20762) — 서버가 그린 진짜 쪽을 실제 브라우저로 돌린다. 시험 자료는 모든 묶음에 줄이 있다.

- 접이: 고정한 줄이 접힌 구간을 끊어 상자가 여럿이어도 단추 하나가 다 여닫고, 새로 고쳐도 목록을 다시 받아도 남는다. 접이 단추의 초점도 남는다.
- 거르기: 치는 순간 화면이 거른 묶음과 수가 서버가 그 글로 거른 조각과 같다. 비춘 묶음은 수 밖이고 겹친 줄은 한 번만 보인다. 이슈가 아닌 줄은 숨는다.
- 두 번 선 이슈: 아래 묶음의 줄도 제 판을 열고, 그 줄이 빠지면 판은 남은 줄을 따라간다.
- 출력 칸: 숫자와 막대만 고치고, 비어 있던 칸에는 단위까지 채운다. 조용해졌다 다시 움직여도 목록을 다시 받지 않는다.
- CPU: 행에는 표지가 없고 값 표의 줄만 채운다.
Playwright·node 가 없으면 건너뛴다."""
import json
import os
import re
import subprocess

import pytest
from helpers import inline_assets

import flow_view as fv
import sessionlist as sl
from test_decpanel_js import PW, needs_browser
from test_flow_view import NOW, _layout_rows, _tpl

QS = ("하나", "가지 하나", "나무", "13", "없는말")
_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const b = await chromium.launch();
async function open(o = {}){
  const ctx = await b.newContext(o.phone ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } : { viewport: { width: 1280, height: 900 } });
  const st = { list: '', slow: 0, flows: 0, pulse: null, load: null };
  await ctx.route('**/*', async (r) => { const u = new URL(r.request().url());
    const html = (body) => r.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body }).catch(() => {});
    const js = (v) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(v) }).catch(() => {});
    if (u.pathname === '/issues') return html(P.page);
    if (u.pathname === '/issues/flow') { st.flows++; if (st.slow) await new Promise((x) => setTimeout(x, st.slow)); return html(P.lists[u.searchParams.get('q') || st.list]); }
    if (u.pathname === '/issues/pulse' && st.pulse) return js({ state: 'ready', rows: st.pulse() });
    if (u.pathname === '/issues/load' && st.load) return js(st.load);
    const m = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);
    if (m) return html(`<div class="wf-panel" data-panel="${m[1]}"><div data-wf-body><div class="wf-dh">${P.x}</div><dl><div data-vt="cpu" hidden><dt>CPU</dt><dd data-ldv="${m[1]}"></dd></div></dl></div><div data-wf-foot></div></div>`);
    return r.fulfill({ status: 404, body: '' }).catch(() => {}); });
  if (o.sf) await ctx.addInitScript((v) => { if (localStorage.getItem('wd.sfold') === null) localStorage.setItem('wd.sfold', v); }, o.sf);
  const page = await ctx.newPage(), errs = []; page.on('pageerror', (e) => errs.push(e.message));
  if (o.before) o.before(st);
  await page.goto(ORIGIN + '/issues'); await page.waitForTimeout(200);
  return { ctx, page, st, errs };
}
const boxes = (page, k) => page.evaluate((k) => { const f = document.querySelector(`[data-sf="${k}"]`);
  return [f.getAttribute('aria-expanded'), f.getAttribute('aria-controls').split(' ').map((i) => document.getElementById(i).hidden)]; }, k);
const swap = (page) => page.evaluate(async () => { const d = new Promise((r) => document.addEventListener('wf:swapped', r, { once: true })); window._wfRefreshSoft(); await d; });
const type = (page, q) => page.evaluate((q) => { const i = document.querySelector('[data-wd-filter]'); i.value = q; i.dispatchEvent(new Event('input', { bubbles: true })); }, q);
/* 묶음마다 보이는 줄과 머리의 수, 칸 안의 수 */
const see = (page) => page.evaluate(() => ({ count: document.querySelector('[data-wd-fcount]').textContent,
  made: [...document.querySelectorAll('[data-noiid]')].filter((x) => x.checkVisibility()).length,
  gby: [...document.querySelectorAll('[data-gby]')].filter((x) => x.checkVisibility()).map((x) => x.textContent),
  g: Object.fromEntries([...document.querySelectorAll('[data-groups]>section')].filter((s) => s.checkVisibility()).map((s) => [s.dataset.g,
    [(s.querySelector('[data-gn]') || {}).textContent || '', [...s.querySelectorAll('[data-title]')].filter((x) => x.checkVisibility()).map((x) => x.dataset.key)]])) }));
try {
  { const { ctx, page, st, errs } = await open();
    out.shut = await boxes(page, 'resv');
    await page.click('[data-sf="resv"]'); out.open = await boxes(page, 'resv');
    await swap(page); out.kept = [await boxes(page, 'resv'), await page.evaluate(() => document.activeElement.getAttribute('data-sf'))];
    await page.reload(); await page.waitForTimeout(200); out.again = await boxes(page, 'resv');
    await page.waitForTimeout(450); await page.click('[data-sf="resv"]'); out.closed = [await boxes(page, 'resv'), await page.evaluate(() => localStorage.getItem('wd.sfold'))];
    out.errs1 = errs; await ctx.close(); }
  for (const phone of [false, true]) { const { ctx, page, st, errs } = await open({ phone }); const k = phone ? 'phone' : 'desk';
    out[k] = { plain: await see(page), q: {} };
    st.slow = 400;
    for (const q of P.qs) {
      await type(page, q); const here = await see(page);
      await page.waitForFunction((q) => document.querySelector('[data-pane=list]').dataset.q === q, q); await page.waitForTimeout(60);
      out[k].q[q] = [here, await see(page)];
      out[k].head = out[k].head ?? await page.evaluate(() => [...document.querySelectorAll('[data-sf]')].map((x) => [x.hasAttribute('data-sfhead'), x.hidden, x.disabled]));
      await type(page, ''); await page.waitForTimeout(30); out[k].back = [...(out[k].back || []), JSON.stringify(await see(page))];
      await page.waitForFunction(() => !document.querySelector('[data-pane=list]').dataset.q); await page.waitForTimeout(600);
    }
    out[k].locked = await page.evaluate(() => [...document.querySelectorAll('[data-sf]')].filter((x) => x.hidden || x.disabled).length);
    out[k].errs = errs; await ctx.close(); }
  { const { ctx, page, st, errs } = await open({ sf: 'pins' });
    const at = () => page.evaluate(() => [document.querySelector('[data-pane=detail] [data-panel]')?.dataset.panel ?? null, [...document.querySelectorAll('.sel')].map((x) => x.dataset.key), !!document.querySelector('[data-wf-left]')]);
    await page.click('[data-key="pins-13"] [data-nav-main]'); await page.waitForSelector('[data-panel="13"]'); out.dup = [await at()];
    await swap(page); await page.waitForTimeout(150); out.dup.push(await at());
    st.list = 'nopin'; await swap(page); await page.waitForTimeout(150); out.dup.push(await at());
    st.list = 'gone'; await swap(page); await page.waitForTimeout(150); out.dup.push(await at());
    out.errs3 = errs; await ctx.close(); }
  { let n = 5000, quiet = false;
    const pulse = () => [1, 12].map((i) => ({ key: 'k' + i, round: (n += 700), bars: [1, 1, 1, 1, 1, 1, 1, 1, 1, 4000], live: !quiet, gate: null, wait: { k: quiet ? 'quiet' : '' }, missing: false,
      say: { run: '1분', sub: '', subm: '', tip: '올림 글', cls: '', vt: 'v', vtlast: 'l' } }));
    const { ctx, page, st, errs } = await open({ before: (st) => { st.pulse = pulse; st.load = { state: 'ready', issues: { 1: { cpu: 1.25, n: 3 } }, low: [] }; } });
    const cells = () => page.evaluate(() => ['k1', 'k12'].map((k) => { const c = document.querySelector(`[data-tk="${k}"]`); return [c.querySelector('.wtk-num').textContent, c.querySelectorAll('.wtk-bars em').length, c.getAttribute('data-k')]; }));
    out.tk = [await cells()]; const f0 = st.flows;
    quiet = true; await page.waitForTimeout(5300); out.tk.push(await cells()); quiet = false; await page.waitForTimeout(6200); out.tk.push(await cells());
    out.flows = st.flows - f0;
    await page.click('[data-key="issue-1"] [data-nav-main]'); await page.waitForSelector('[data-panel="1"]'); await page.waitForTimeout(150);
    out.cpu = await page.evaluate(() => { const d = document.querySelector('[data-pane=detail] [data-ldv]'); return [d.textContent, d.parentNode.hidden, document.querySelectorAll('[data-groups] .wf-ld').length]; });
    out.errs4 = errs; await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _scene():
    """`_layout_rows` 에 예약 여섯(넷째가 고정이라 접힌 구간이 끊긴다)을 더한다. #1·#12 는 출력 칸이 있고 #12 는 아직 토큰을 모른다."""
    rows = _layout_rows()
    for i in range(6):
        r = _tpl(50 + i, "resv", pin=i == 4, pin_rank=9)
        rows.append(dict(r, grp=dict(r["grp"], resv_on=f"2026-10-2{i}T09:00")))
    for r in rows:
        r["title"] = "가지 하나" if r["iid"] in (1, 21, 5, 22, 9, 12, 13, 24, 27, 52) else "나무 둘"
        if r["iid"] in (1, 12):
            r["tk"] = {"key": f"k{r['iid']}", "round": 4000 if r["iid"] == 1 else None, "bars": [0] * 10 if r["iid"] == 1 else None, "live": True, "gate": None,
                       "wait": {"k": "", "at": NOW.timestamp()}, "missing": False, "run": 60, "issue": 0, "irun": 60, "last": None}
    shut = [r for r in rows if r.get("closed") and r["iid"] in (6, 13)]
    kw = {"token": "T", "now": NOW, "halts": [("관제소", "2026-10-14T12:00:00 진 시험")]}

    def drawn(rs, shut):
        return fv.render_list(rs, mirror=fv.DoneMirror(shut, 1, 1), **kw)
    lists = {"": drawn(rows, shut), "nopin": drawn([dict(r, pin=False) if r["iid"] == 13 else r for r in rows], shut),
             "gone": drawn([r for r in rows if r["iid"] != 13], shut[:1]),
             **{q: fv.render_list(rows, q=q, **{**kw, "halts": ()}) for q in QS}}
    page = re.sub(r'<div class="wf-list lite".*?(?=<aside class="wf-detail")', lambda _m: lists[""] + fv.FOLD_OPEN_JS + f"<script>{fv.ui.FOLDALL_JS}</script>",
                  inline_assets(fv.render_page("T", now=NOW)), count=1, flags=re.S)
    assert lists[""] in page and 'data-key="pins-13"' in page
    return {"page": page, "lists": lists, "qs": QS, "x": fv.PANEL_X}


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    if not os.path.isdir(PW):
        pytest.skip("Playwright·node 없음")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
        data = _scene()
    tmp = tmp_path_factory.mktemp("groups")
    (tmp / "p.json").write_text(json.dumps(data), encoding="utf-8")
    js = tmp / "s.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
def test_one_button_opens_every_box_and_the_device_remembers(got):
    assert got["shut"] == ["false", [True, True]]                      # 고정한 줄이 접힌 구간을 끊어 상자가 둘
    assert got["open"] == got["again"] == ["true", [False, False]]
    assert got["kept"] == [["true", [False, False]], "resv"]           # 목록을 다시 받아도 펴진 채이고 초점도 그 단추
    assert got["closed"] == [["false", [True, True]], None] and got["errs1"] == []


@needs_browser
@pytest.mark.parametrize("dev", ["desk", "phone"])
def test_typing_shows_what_the_server_will_show(got, dev):
    g = got[dev]
    assert g["plain"]["made"] == 1 and len(g["plain"]["gby"]) == 2
    mirror = {"done", "pins", "tail"}
    for q, (here, srv) in g["q"].items():
        assert {k: v for k, v in here["g"].items() if k not in mirror} == srv["g"], q      # 서버 조각에는 비춘 묶음이 없다
        for n, keys in srv["g"].values():
            assert n == str(len(keys)), q
        n = sum(len(keys) for _n, keys in srv["g"].values())
        # 맞는 행이 없으면 서버가 답하기 전까지 「0건+」 이다. 「번호가 같은 이슈」 층의 행은 서버 조각에서만 센다
        assert here["count"].rstrip("+") == f"이슈 {n}건" and (q == "13" or srv["count"] == f"이슈 {n}건"), q
        seen = [re.sub(r"\D", "", k) for k in (x for m in mirror for x in here["g"].get(m, ["", []])[1])]
        assert len(seen) == len(set(seen)) and here["made"] == 0 and here["gby"] == [], q
    assert g["q"]["하나"][0]["g"]["done"][1] == ["issue-13"] and g["q"]["하나"][0]["g"]["pins"][1] == ["issue-22"]
    assert "me" in g["q"]["하나"][1]["g"] and g["q"]["없는말"][1]["g"] == {}
    # 머리가 단추인 묶음은 못 누르게만 하고 「n건 더」는 숨긴다. 글을 지우면 그 자리에서 처음 목록이다
    assert all((not hid and dis) if head else hid for head, hid, dis in g["head"])
    assert set(g["back"]) == {json.dumps(g["plain"], ensure_ascii=False, separators=(",", ":"))}
    assert g["locked"] == 0 and g["errs"] == []


@needs_browser
def test_a_repeated_line_opens_its_own_panel_and_hands_over_when_it_leaves(got):
    first, again, nopin, gone = got["dup"]
    assert first == again == ["13", ["pins-13"], False]
    assert nopin == ["13", ["issue-13"], False]                        # 고정을 풀어 그 줄이 빠졌다 — 판은 끝남 줄을 따라간다
    assert gone == ["13", [], True] and got["errs3"] == []


@needs_browser
def test_pulse_fills_the_slim_cells_and_never_asks_for_the_list(got):
    first, quiet, back = got["tk"]
    assert [re.fullmatch(r"[\d.]+K 토큰", x[0]) is not None for x in first + quiet + back] == [True] * 6
    assert [x[1] for x in back] == [10, 10] and [x[2] for x in quiet] == ["quiet", "quiet"] and [x[2] for x in back] == ["", ""]
    assert back[0][0] != quiet[0][0] and got["flows"] == 0


@needs_browser
def test_cpu_stands_in_the_value_table_not_on_the_row(got):
    assert got["cpu"] == ["1.3코어", False, 0] and got["errs4"] == []
