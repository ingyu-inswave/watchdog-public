"""모두 펼치기 · 모두 접기와 편 것 기억(이슈 #20681, web/foldall.js) — 실제 브라우저로 잰다.

- 이슈 목록: 서버가 그린 진짜 쪽(`test_flow_rel_js._scene`)에서 단추 하나가 관련 이슈·둘째 층·묶음 접이를 함께 여닫고(작업 탭의 펼침 칸은 숨어 있어 → ← 로 하나씩 여닫는다, 이슈 #20762), 새로 고쳐도 남는다.
  하나를 접으면 그것만 접힌 채 남고, 걸러진 동안의 모두 단추는 보이는 것만 바꾼다. 스크립트가 누른 것은 적지 않는다. 폰은 ＋ 판의 칸이 대신 누른다.
- 파일 카드와 기록 접이: 접이가 둘 이하면 단추가 숨고, 나중에 들어온 조각은 모두 편 뒤면 펴진 채 서고, 자리 밖 접이는 종전대로 탭에만 기억한다.
Playwright·node 가 없으면 건너뛴다."""
import json
import os
import re
import subprocess

import diff_report
import pytest

import flow_view as fv
import sessionlist as sl
import ui
from test_decpanel_js import PW, needs_browser
from test_flow_rel_js import _scene

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
const b = await chromium.launch();
async function open(path, o = {}){
  const ctx = await b.newContext(o.phone ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } : { viewport: { width: 1280, height: 800 } });
  await ctx.route('**/*', (r) => { const u = new URL(r.request().url());
    const html = (body) => r.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body }).catch(() => {});
    if (u.pathname === '/issues/flow') return html(P.list);
    return P[u.pathname] ? html(P[u.pathname]) : r.fulfill({ status: 404, body: '' }).catch(() => {}); });
  const page = await ctx.newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(ORIGIN + path); await page.waitForFunction(() => !!window._foldMem);
  await page.waitForTimeout(60);
  return { ctx, page, errs };
}
/* [편 것, 전부] 셋과 단추 이름 */
const list = (page) => page.evaluate(() => {
  const n = (s) => { const l = [...document.querySelectorAll('[data-pane=list] ' + s)]; return [l.filter((e) => e.getAttribute('aria-expanded') === 'true').length, l.length]; };
  const b = document.querySelector('button[data-foldall]');
  return { xp: n('.wf-xp'), layer: n('.wf-rel-fold'), sf: n('button[data-sf]'), name: b.getAttribute('aria-label'), said: b.textContent, hidden: b.hidden, menu: !!document.querySelector('.wf-tools[open]') };
});
/* 단추는 ⋯ 안에 있다(이슈 #20762) — 누르면 메뉴가 닫힌다 */
const press = async (page) => { await page.click('.wf-tools>summary'); await page.click('.wf-tools button[data-foldall]'); await page.waitForTimeout(60); };
const again = async (page) => { await page.reload(); await page.waitForFunction(() => !!window._foldMem); await page.waitForTimeout(60); };
const XP = (n) => `[data-pane=list] [data-key="issue-${n}"] .wf-xp`;
/* 행 하나를 사람이 여닫는다 — 행에 초점을 두고 → 나 ← */
const arrow = async (page, n, key) => { await page.evaluate((n) => { const r = document.querySelector(`[data-pane=list] [data-key="issue-${n}"]`); r.tabIndex = -1; r.focus(); }, n); await page.keyboard.press(key); };
const shown = (page, n) => page.getAttribute(XP(n), 'aria-expanded');
try {
  { const { ctx, page, errs } = await open('/issues');
    out.l0 = await list(page);
    await press(page); out.lall = await list(page);
    await again(page); out.lkept = await list(page);
    await page.evaluate(() => { const d = new Promise((r) => document.addEventListener('wf:swapped', r, { once: true })); window._wfRefresh(); return d; });
    await page.waitForTimeout(60); out.lswap = await list(page);
    await page.waitForTimeout(600);                                       /* 막 갈린 목록은 누름을 먹는다 */
    await arrow(page, 5, 'ArrowLeft'); await page.waitForTimeout(60); out.lone = await list(page);
    await again(page); out.loneKept = [await list(page), await shown(page, 5)];
    await press(page); await press(page); out.lshut = await list(page);
    await again(page); out.lshutKept = await list(page);
    /* 스크립트가 편 것은 적지 않는다 */
    await page.evaluate((s) => document.querySelector(s).click(), XP(5)); await page.waitForTimeout(60);
    out.script = [await shown(page, 5)]; await again(page); out.script.push(await shown(page, 5));
    /* 모두 접은 뒤에도 끝난 하위 이슈뿐인 행은 한 번에 다 보인다 */
    await page.evaluate(() => localStorage.setItem('wd.sfold', 'fresh later')); await again(page);
    await arrow(page, 200, 'ArrowRight'); await page.waitForTimeout(60);
    out.lead = await page.getAttribute('[data-pane=list] [data-rel-of="200"] .wf-rel-fold', 'aria-expanded');
    /* 지금 목록에 없는 행의 옛 기억도 모두 단추가 지운다 */
    await arrow(page, 30, 'ArrowRight'); await page.waitForTimeout(60);
    await page.evaluate(() => { document.querySelector('[data-pane=list] [data-key="issue-30"]').remove(); document.querySelector('[data-pane=list] [data-rel-of="30"]').remove(); });
    await press(page); await press(page);
    await again(page); out.gone = await shown(page, 30);
    out.lerrs = errs; await ctx.close(); }
  /* 서버가 거른 목록 — 안 맞는 행은 아예 없고 뿌리에 data-q 나 data-asked 가 선다 */
  for (const [at, v] of [['data-q', '알파'], ['data-asked', '1']]) { const { ctx, page } = await open('/issues');
    await page.evaluate(([at, v]) => { const l = document.querySelector('[data-pane=list]'), keep = ['issue-5', 'issue-30', 'issue-200'];
      l.setAttribute(at, v); l.querySelectorAll('[data-sf], [data-mirror]').forEach((x) => x.remove());
      l.querySelectorAll('.wf-row[data-key^="issue-"]').forEach((r) => { if (keep.includes(r.dataset.key)) return; const n = r.nextElementSibling; if (n && n.matches('[data-rel-of]')) n.remove(); r.remove(); });
      l.querySelectorAll('[data-sfbox]').forEach((x) => { x.hidden = false; }); }, [at, v]);
    await page.waitForTimeout(60);
    await page.evaluate(() => document.querySelector('button[data-foldall]').click()); await page.waitForTimeout(60);
    const mem = await page.evaluate(() => JSON.parse(localStorage.getItem('wd.folds'))['issues/work']);
    await again(page);
    out['srv ' + at] = [mem.a, await page.evaluate(() => [...document.querySelectorAll('[data-pane=list] .wf-xp[aria-expanded=true]')].map((x) => x.parentNode.dataset.key).sort()), (await list(page)).xp[1]];
    await ctx.close(); }
  /* 걸러진 동안 — 보이는 것만 */
  { const { ctx, page, errs } = await open('/issues'), b = 'button[data-foldall]';
    await page.evaluate(() => localStorage.setItem('wd.sfold', 'fresh later')); await again(page);
    await page.route('**/issues/flow**', () => {});                       /* 서버 조각은 안 온다 — 화면 거르기만 잰다 */
    await page.fill('[data-wd-filter]', '5'); await page.waitForTimeout(500);
    const vis = () => page.evaluate(() => [...document.querySelectorAll('[data-pane=list] .wf-xp')].map((x) => x.parentNode).filter((x) => x.getClientRects().length).map((x) => x.dataset.key));
    out.fvis = await vis();
    out.fbtn = await page.evaluate(() => { const x = document.querySelector('button[data-foldall]'); return x.hidden; });
    await page.evaluate((s) => document.querySelector(s).click(), b); await page.waitForTimeout(60);
    await page.fill('[data-wd-filter]', ''); await page.waitForTimeout(500);
    out.fopen = await page.evaluate(() => [...document.querySelectorAll('[data-pane=list] .wf-xp[aria-expanded=true]')].map((x) => x.parentNode.dataset.key));
    out.fmem = await page.evaluate(() => JSON.parse(localStorage.getItem('wd.folds')));
    out.ferrs = errs; await ctx.close(); }
  /* 폰 — 도구줄의 ⋯ 는 없고 ＋ 의 칸이 대신 누른다 */
  { const { ctx, page, errs } = await open('/issues', { phone: true });
    const cell = '.fabact[data-fk=foldall]', name = () => page.textContent(cell + ' .fabn');
    out.pbtn = await page.isVisible('button[data-foldall]');
    out.pname = [await name()];
    await page.tap('label.fabmain'); await page.waitForTimeout(350); await page.tap(cell); await page.waitForTimeout(400);
    out.pall = await list(page); out.pname.push(await name());
    await again(page); out.pkept = await list(page);
    out.perrs = errs; await ctx.close(); }
  /* 파일 카드와 기록 접이 */
  { const { ctx, page, errs } = await open('/files');
    const st = () => page.evaluate(() => ({ on: [...document.querySelectorAll('.tgl,details')].filter((e) => e.checked || e.open).map((e) => e.id),
      btn: Object.fromEntries([...document.querySelectorAll('[data-foldall]')].map((b) => [b.dataset.foldall, b.hidden ? null : b.getAttribute('aria-label')])) }));
    out.c0 = await st();
    await page.click('[data-foldall=files]'); await page.waitForTimeout(60); out.call = await st();
    await page.evaluate((h) => document.querySelector('[data-foldbox=files]').insertAdjacentHTML('beforeend', h), P.late); await page.waitForTimeout(60);
    out.clate = await st();
    await page.click('label[for=f2]'); await page.click('#rec1>summary'); await page.click('#tab>summary'); await page.click('#form>summary'); await page.waitForTimeout(60);
    await again(page); out.ckept = await st();
    const two = await ctx.newPage(); await two.goto(ORIGIN + '/files'); await two.waitForFunction(() => !!window._foldMem); await two.waitForTimeout(60);
    out.cnew = await two.evaluate(() => [...document.querySelectorAll('.tgl,details')].filter((e) => e.checked || e.open).map((e) => e.id));
    out.cerrs = errs; await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _file(i, open_=False):
    return diff_report.fold(f"f{i}", f"파일 {i}", f"<p>글 {i}</p>", open_=open_, attrs=ui.fold_keep(f"f{i}"))


def _det(i, name, keep=True):
    return f'<details id="{i}"{f" data-keep-tab={chr(34)}{name}{chr(34)}" if keep else ""}><summary>{name}</summary>글</details>'


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    if not os.path.isdir(PW):
        pytest.skip("Playwright·node 없음")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
        s = _scene()
    script = f"<script>{ui.FOLDALL_JS}</script>"
    page = s["page"].replace(fv.FOLD_OPEN_JS, fv.FOLD_OPEN_JS + script, 1)
    assert script in page
    files = ("<!doctype html><meta charset=utf-8><style>.tgl~.fc{display:none}.tgl:checked~.fc{display:block}[hidden]{display:none}</style>"
             f"<div data-foldmem='commit/w/1'><div data-foldbox=files>{ui.foldall_btn('files')}{_file(1, True)}{_file(2)}{_file(3)}</div>"
             f"<div data-foldbox=tl>{ui.foldall_btn('tl')}{_det('rec1', '기록 1')}{_det('rec2', '기록 2')}</div>{_det('form', '쓰는 폼', False)}</div>"
             f"{_det('tab', '자리 밖')}{script}<script>{ui.SCROLL_KEEP_JS}</script>")
    tmp = tmp_path_factory.mktemp("foldall")
    (tmp / "p.json").write_text(json.dumps({"/issues": page, "list": s["lists"]["base"], "/files": files, "late": _file(4)}), encoding="utf-8")
    js = tmp / "s.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _all(v):
    return all(v[k][0] == v[k][1] for k in ("xp", "layer", "sf"))


def _shut(v, first):
    """행과 묶음 접이는 다 접혔고, 둘째 층은 서버가 처음부터 펴서 낸 것만 펴져 있다."""
    return v["xp"][0] == v["sf"][0] == 0 and v["layer"] == first["layer"]


def test_names_match_server():
    """접이 이름 목록과 단추 이름은 서버와 스크립트에 한 벌씩 있다 — 갈리면 새 접이가 모두 펼치기에서 빠진다."""
    keys = re.search(r"SF_ALL = \[([^\]]*)\]", ui.FOLDALL_JS).group(1)
    assert tuple(re.findall(r"'([^']+)'", keys)) == fv.SF_KEYS
    assert f"['{ui.FOLDALL_NAME}', '모두 접기']" in ui.FOLDALL_JS
    assert f"'{fv.SF_KEY}'" in ui.FOLDALL_JS


def test_fold_without_attrs_unchanged():
    """`fold()` 를 인자 없이 부르는 변경 리포트의 글자는 그대로다."""
    assert diff_report.fold("t", "머리", "속", open_=True) == (
        '<div class="f"><input type="checkbox" class="tgl" id="t" checked><label class="fh" for="t">머리</label><div class="fc">속</div></div>')


@needs_browser
def test_list_open_all_and_keep(got):
    l0 = got["l0"]
    assert l0["xp"][0] == l0["sf"][0] == 0 and l0["layer"][0] < l0["layer"][1]        # 끝난 것뿐인 행의 둘째 층은 처음부터 펴져 있다
    assert l0["xp"][1] > 2 and l0["layer"][1] > 0 and l0["sf"][1] > 0
    assert (l0["name"], l0["said"], l0["hidden"]) == ("모두 펼치기", "모두 펼치기", False)
    for k in ("lall", "lkept", "lswap"):                                    # 누른 뒤, 새로 고친 뒤, 30초 갱신 뒤
        assert _all(got[k]) and (got[k]["name"], got[k]["said"], got[k]["menu"]) == ("모두 접기", "모두 접기", False), k
    assert _shut(got["lshut"], l0) and _shut(got["lshutKept"], l0) and got["lshutKept"]["name"] == "모두 펼치기"
    assert got["lead"] == "true" and got["gone"] == "false"
    assert got["lerrs"] == []


@needs_browser
@pytest.mark.parametrize("mark", ["data-q", "data-asked"])
def test_server_filtered_only_listed(got, mark):
    """거른 목록에서 모두 펼치고 글을 지워도 안 보이던 행은 접힌 채다 — 묶음 값(`a`)을 적으면 전부 펴진다."""
    a, opened, n = got["srv " + mark]
    assert a == {} and opened == ["issue-200", "issue-30", "issue-5"] and n >= 3


@needs_browser
def test_list_one_exception_kept(got):
    n = got["l0"]["xp"][1]
    kept, five = got["loneKept"]
    assert got["lone"]["xp"] == [n - 1, n] and kept["xp"] == [n - 1, n] and five == "false"
    assert got["script"] == ["true", "false"]                              # 스크립트가 누른 것은 다시 오면 처음대로


@needs_browser
def test_filtered_only_visible(got):
    assert "issue-5" in got["fvis"] and "issue-30" not in got["fvis"]
    assert sorted(got["fopen"]) == sorted(got["fvis"])                      # 안 보이던 행은 접힌 채다
    assert got["fmem"]["issues/work"]["a"] == {}
    assert got["ferrs"] == []


@needs_browser
def test_phone_cell(got):
    assert got["pbtn"] is False and got["pname"] == ["모두 펼치기", "모두 접기"]
    assert _all(got["pall"]) and _all(got["pkept"]) and got["perrs"] == []


@needs_browser
def test_files_and_records(got):
    assert got["c0"] == {"on": ["f1"], "btn": {"files": "모두 펼치기", "tl": None}}       # 접이가 둘이면 단추가 숨는다
    assert got["call"] == {"on": ["f1", "f2", "f3"], "btn": {"files": "모두 접기", "tl": None}}
    assert got["clate"]["on"] == ["f1", "f2", "f3", "f4"]                                 # 늦게 온 조각도 펴진 채
    assert got["ckept"]["on"] == ["f1", "f3", "rec1", "tab"]                             # 이름 없는 폼은 안 남는다
    assert got["cnew"] == ["f1", "f3", "rec1"]                                            # 새 탭 — 자리 밖(탭 기억)은 안 온다
    assert got["cerrs"] == []
