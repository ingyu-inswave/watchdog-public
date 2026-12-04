"""검색 창의 브랜치·워크트리 몫(이슈 #1722 Task 9, spec D10 · 시안 decisions.md 5절 B1~B45·9절 글귀).

원문 계약(빠르다)과 진짜 브라우저(Playwright — `tests/test_search_1720_path_ui.py` 의 `PW`·`skipif` 꼴) 두 겹이다. 브라우저 시험은
시험 콘솔(`LiveConsole`, 임시 자료)에 대역 저장소(`changes_fixture`)를 걸고 색인기 회차(changes·names)를 한 번 돌려 잰다 —
운영 콘솔·검색 자리는 건드리지 않는다.
"""
import json
import os
import shutil
import subprocess

import pytest

import searchstream
import textindex
import ui
from helpers import LiveConsole, sync_index
from test_branch_search import _edge
from test_search_1720_path_ui import PW

_HAS_PW = os.path.isdir(PW) and bool(shutil.which("node"))


# ── 원문 계약 ──────────────────────────────────────────────────────────────────

def test_window_contract_1722():
    w = ui.SEARCHWIN_JS
    assert 'data-grp="\' + g.key + \'"' in w and "{key: 'branch', word: '브랜치·워크트리'" in w
    assert "S.chipLabel(" in w and "'+' + (ps.length - 1) + '곳'" in w
    assert "S.skipRows(" in w and "S.branchZero(" in w and "S.stateLine(" in w and "S.skipHead(" in w
    assert "beacon({key: r.key, kind: r.kind, title: r.title, href: p.href}, q, this.st.sel, this.sid, 'place')" in w   # F7
    assert "dir:" in w and "path:" in w                                     # 미리보기 워크트리 자리 인자
    assert "data-branch-state=" in w and "data-place=" in w
    assert ".sw-place{" in ui.CSS and ".sw-places a{" in ui.CSS
    assert ".sw.sw-narrow .sw-hasplace .sw-mb{display:inline-flex}" in ui.CSS            # B44


def test_window_icons_are_existing_names_only():
    """B33 — 새 아이콘 없음. 이 판이 그리는 자리의 아이콘은 지금 창의 이름들이다."""
    s = ui.SEARCH_JS
    assert "row._skip === 'head' ? 'expand_more' : 'search'" in s
    for name in ("call_split", "fork_right"):
        assert f"icon('{name}')" not in ui.SEARCHWIN_JS


def test_team_mode_has_no_branch_chip_or_group_in_the_source():
    """팀 콘솔에는 브랜치 기여자가 없다(B27) — 거르기 칸을 빼는 자리와 묶음을 끄는 자리가 원문에 있다. 실제 화면은 아래
    브라우저 시험이 팀 콘솔로 띄워 잰다."""
    w = ui.SEARCHWIN_JS
    assert "function isTeam(){ return document.documentElement.classList.contains('team'); }" in w
    assert "return rows.filter(function(x){ return x[0] !== 'branch' && x[0] !== 'all:branch'; });" in w
    assert "var brOn = !isTeam() && " in w
    assert "branch" not in [c.name for c in _team_contributors()]


def _team_contributors():
    import config
    old = config.CONSOLE_MODE
    try:
        config.CONSOLE_MODE = "team"
        return searchstream.contributors()
    finally:
        config.CONSOLE_MODE = old


# ── 진짜 브라우저 ────────────────────────────────────────────────────────────────

_BRANCH_JS = r"""
import { chromium } from '__PW__';
const base = process.argv[2];
const out = {};
const b = await chromium.launch();
async function openQ(page, tab, q) {
  await page.evaluate(([t, x]) => { window._sw.close(); window._sw.open(t, { q: x }); }, [tab, q]);
  await page.waitForSelector('#sw-win[data-done]', { timeout: 20000 });
}
async function rows(page) {
  return page.evaluate(() => [...document.querySelectorAll('#sw-win .sw-list .sw-row')].map((r) => ({
    nm: (r.querySelector('.sw-nm') || {}).textContent || '',
    chip: r.querySelector('.sw-place') ? r.querySelector('.sw-place').textContent : null,
    plus: r.querySelector('.sw-pplus') ? r.querySelector('.sw-pplus').textContent : null,
    code: r.classList.contains('sw-code'), skip: r.getAttribute('data-skip'),
  })));
}
try {
  // 1280 전체 탭
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  await page.goto(base + '/batch');
  await openQ(page, 'all', 'IntegrityErrorEquipVO');
  out.groups = await page.$$eval('#sw-win .sw-grp[data-grp]', (gs) => gs.map((g) => [g.getAttribute('data-grp'), g.textContent]));
  out.rows = await rows(page);
  out.state = await page.$$eval('#sw-win [data-branch-state]', (x) => x.length);
  // 고른 행이 브랜치 줄이면 미리보기에 자리 줄과 자리 목록
  const bi = out.rows.findIndex((r) => r.code && r.chip);
  out.bi = bi;
  for (let k = 0; k < bi; k++) await page.keyboard.press('ArrowDown');
  await page.waitForSelector('#sw-win .sw-prev .sw-places li');
  out.prev = await page.evaluate(() => ({
    path: document.querySelector('#sw-win .sw-prev .sw-path').textContent,
    plh: document.querySelector('#sw-win .sw-prev .sw-plh').textContent,
    places: [...document.querySelectorAll('#sw-win .sw-prev .sw-places a')].map((a) => [a.textContent, a.getAttribute('href')]),
    dest: document.querySelector('#sw-win .sw-keys .sw-k1').textContent,
  }));
  out.devKeep = await (async () => { await openQ(page, 'all', 'Keep.java'); return rows(page); })();
  // 거르기 「브랜치·워크트리」 끔(B22)
  await openQ(page, 'all', 'IntegrityErrorEquipVO');
  await page.click('#sw-win [data-act=filters]');
  await page.uncheck('#sw-win .sw-filters input[data-f="all:branch"]');
  await page.waitForSelector('#sw-win[data-done]', { timeout: 20000 });
  out.off = {
    grp: await page.$$eval('#sw-win .sw-grp[data-grp=branch]', (x) => x.length),
    skip: await page.$$eval('#sw-win .sw-skiprow', (x) => x.length),
    chips: await page.$$eval('#sw-win .sw-place', (x) => x.length),
    filt: await page.evaluate(() => JSON.parse(localStorage.getItem('sw.opts')).filt['all:branch']),
    hash: await page.evaluate(() => location.hash),
  };
  await page.check('#sw-win .sw-filters input[data-f="all:branch"]');
  await page.waitForSelector('#sw-win[data-done]', { timeout: 20000 });
  // 아무 데도 없는 말(B37·B38)
  await openQ(page, 'all', 'IntegrityErrorDeviceVO');
  out.zero = await page.evaluate(() => ({
    h3: (document.querySelector('#sw-win .sw-empty h3') || {}).textContent,
    items: [...document.querySelectorAll('#sw-win .sw-empty li')].map((x) => x.textContent),
    primary: document.querySelectorAll('#sw-win .sw-empty .sw-primary').length,
    label: (document.querySelector('#sw-win .sw-empty .sw-primary') || {}).textContent,
    skip: document.querySelectorAll('#sw-win .sw-skiprow').length,
    help: !!document.querySelector('#sw-win .sw-skiphead'),
  }));
  // 본문 탭 0건 — 안 본 곳이 있어도 다른 종류·사본의 까닭과 그 단추가 남는다(I1, 결정 21)
  await openQ(page, 'body', 'esq-test');
  await page.waitForSelector('#sw-win .sw-empty [data-act=to-tab]', { timeout: 15000 }).catch(() => {});
  out.bodyZero = await page.evaluate(() => ({
    bz: !!document.querySelector('#sw-win .sw-empty[data-branchzero]'),
    h3: (document.querySelector('#sw-win .sw-empty h3') || {}).textContent,
    items: [...document.querySelectorAll('#sw-win .sw-empty li')].map((x) => x.textContent),
    toTab: [...document.querySelectorAll('#sw-win .sw-empty [data-act=to-tab]')].map((x) => [x.getAttribute('data-tab'), x.textContent, x.classList.contains('sw-primary')]),
    primary: [...document.querySelectorAll('#sw-win .sw-empty .sw-primary')].map((x) => x.getAttribute('data-act')),
  }));
  // 좁은 데스크톱(B44)
  const nctx = await b.newContext({ viewport: { width: 900, height: 800 } });
  const np = await nctx.newPage();
  await np.goto(base + '/batch');
  await openQ(np, 'all', 'IntegrityErrorEquipVO');
  const nb = await np.$$eval('#sw-win .sw-row.sw-hasplace', (rs) => rs.map((r) => getComputedStyle(r.querySelector('.sw-mb')).display));
  out.narrow = { mb: nb };
  await np.click('#sw-win .sw-row.sw-hasplace .sw-mb');
  await np.waitForSelector('#sw-sheet.open .sw-places li');
  out.narrow.sheet = await np.$$eval('#sw-sheet .sw-places li', (x) => x.length);
  // 폰(B30) — 길게 누르기 시트의 자리 목록, 자리 누름 → 그 자리 주소에서 연 줄(.fcur)
  const pc = await b.newContext({ viewport: { width: 390, height: 800 }, hasTouch: true, isMobile: true });
  const ph = await pc.newPage();
  const opened = [];
  await ph.route('**/search/open', async (route) => { opened.push(route.request().postData() || ''); await route.fulfill({ status: 200, body: '{"ok":true}', contentType: 'application/json' }); });
  await ph.goto(base + '/batch');
  await openQ(ph, 'all', 'IntegrityErrorEquipVO');
  const pi = await ph.$$eval('#sw-win .sw-row', (rs) => rs.findIndex((r) => r.classList.contains('sw-code') && r.querySelector('.sw-place')));
  const box = await ph.$eval(`#sw-win .sw-row[data-i="${pi}"]`, (r) => { const b = r.getBoundingClientRect(); return { x: b.x + 60, y: b.y + b.height / 2 }; });
  await ph.mouse.move(box.x, box.y);
  await ph.mouse.down();
  await ph.waitForTimeout(700);
  await ph.mouse.up();
  await ph.waitForSelector('#sw-sheet.open .sw-places li');
  out.phone = { li: await ph.$$eval('#sw-sheet .sw-places li a', (x) => x.map((a) => a.getBoundingClientRect().height)) };
  const want = await ph.$eval('#sw-sheet .sw-places a[data-place="0"]', (a) => a.getAttribute('href'));
  out.phone.want = want;
  await ph.waitForTimeout(500);
  await Promise.all([ph.waitForNavigation({ timeout: 30000 }), ph.click('#sw-sheet .sw-places a[data-place="0"]')]);
  out.phone.url = ph.url();
  await ph.waitForSelector('.l.fcur', { timeout: 30000 }).catch(() => {});
  out.phone.fcur = await ph.evaluate(() => { const c = document.querySelector('.l.fcur'); return c ? c.id || c.getAttribute('data-n') || c.textContent.slice(0, 40) : null; });
  await ph.waitForTimeout(300);
  out.phone.opened = opened;
  // 워크트리 줄 — 작업 트리 모드(/code/edge/wt-a/blob/…#L4)
  const wctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
  const wp = await wctx.newPage();
  await wp.goto(base + '/batch');
  await openQ(wp, 'body', 'wtOnly');
  out.wt = { rows: await rows(wp) };
  const wi = out.wt.rows.findIndex((r) => r.code && r.chip);
  for (let k = 0; k < wi; k++) await wp.keyboard.press('ArrowDown');
  await wp.waitForSelector('#sw-win .sw-prev .sw-places a');
  await wp.waitForSelector('#sw-win .sw-prev .pvcode', { timeout: 10000 }).catch(() => {});
  out.wt.pv = await wp.$eval('#sw-win .sw-prev', (e) => e.textContent);
  await Promise.all([wp.waitForNavigation({ timeout: 30000 }), wp.click('#sw-win .sw-prev .sw-places a[data-place="0"]')]);
  out.wt.url = wp.url();
  await wp.waitForSelector('.l.fcur', { timeout: 30000 }).catch(() => {});
  out.wt.fcur = await wp.evaluate(() => { const c = document.querySelector('.l.fcur'); return c ? c.textContent.slice(0, 60) : null; });
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def _run(tmp_path, script, name, *args):
    js = tmp_path / name
    js.write_text(script.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    with LiveConsole() as c:
        p = subprocess.run(["node", str(js), c.base, *args], capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr[-4000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(not _HAS_PW, reason="Playwright·node 없음")
def test_branch_group_in_a_real_browser(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    assert sync_index(["names"])["sources"]["names"]["error"] is None
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", tuple(c._replace(deadline_ms=5000) for c in searchstream.CONTRIBUTORS))
    out = _run(tmp_path, _BRANCH_JS, "branch_ui.mjs")
    groups = dict(out["groups"])
    assert groups["branch"].startswith("브랜치·워크트리") and "안 본 1곳" in groups["branch"], out["groups"]
    assert "코드에는 없음" in groups["body"] and "· 아래 브랜치·워크트리에" in groups["body"], out["groups"]   # B29
    assert [g for g, _t in out["groups"]].index("body") < [g for g, _t in out["groups"]].index("branch")      # B1
    br = [r for r in out["rows"] if r["code"] and r["chip"]]
    assert br and br[0]["chip"] == "for-site", out["rows"]
    top = [r for r in out["rows"] if r["nm"] == "IntegrityErrorEquipVO.java"]
    assert top and top[0]["chip"] == "for-site" and not top[0]["code"], out["rows"]                       # B9
    assert out["state"] == 0                                                                             # ready — 경고 줄 없음
    assert out["prev"]["path"].startswith("edge · for-site (") and "IntegrityErrorEquipVO.java" in out["prev"]["path"]
    assert out["prev"]["plh"].startswith("같은 줄이 있는 곳 1곳 — 누르면 그 자리의 코드 화면")
    assert out["prev"]["places"][0][0].startswith("for-site:2") and "로컬" in out["prev"]["places"][0][0]
    assert "origin/for-site 도 같은 커밋" in out["prev"]["places"][0][0]
    assert "/blob/" in out["prev"]["places"][0][1] and out["prev"]["places"][0][1].endswith("#L2")
    assert "코드 화면 for-site 2행 열기" in out["prev"]["dest"]                                          # B20
    keep = [r for r in out["devKeep"] if r["nm"] == "Keep.java"]
    assert keep and all(r["chip"] is None for r in keep), out["devKeep"]                                # develop 행에는 칩이 없다
    assert out["off"] == {"grp": 0, "skip": 0, "chips": 0, "filt": False, "hash": out["off"]["hash"]}
    assert "branch" not in out["off"]["hash"]                                                            # B22 — 주소에 싣지 않는다
    z = out["zero"]
    assert z["h3"] == "「IntegrityErrorDeviceVO」 — 찾은 곳에는 없다", z                                 # B37
    assert z["items"][0].startswith("develop 과 브랜치 ") and z["primary"] == 1
    assert z["label"] == "안 본 1곳에서 찾기 — 코드 화면" and z["skip"] >= 2 and z["help"]              # B38 펼친 채
    bz = out["bodyZero"]                                                                                 # I1
    assert bz["bz"] and bz["h3"] == "「esq-test」 — 찾은 곳에는 없다", bz
    assert bz["toTab"] and all(not p for _t, _l, p in bz["toTab"]), bz                                  # 채우지 않은 단추
    assert any(t == "file" for t, _l, _p in bz["toTab"]) and any(x.startswith("다른 종류에는 있다: ") for x in bz["items"]), bz
    assert bz["primary"] == ["zero-skip"], bz                                                            # 채운 단추는 하나(B37)
    assert out["narrow"]["mb"] and "none" not in out["narrow"]["mb"] and out["narrow"]["sheet"] >= 1     # B44 — ⋯ 가 보인다
    ph = out["phone"]
    assert ph["li"] and min(ph["li"]) >= 44                                                              # B30
    assert ph["url"].endswith(ph["want"].split("/", 3)[-1]) or ph["want"] in ph["url"], ph
    assert "/code/edge/" in ph["url"] and "#L2" in ph["url"] and ph["fcur"], ph                         # 연 줄 선택이 sha 주소에서도
    assert any("act=place" in o or 'name="act"\r\n\r\nplace' in o for o in ph["opened"]), ph["opened"]    # F7
    wt = out["wt"]
    assert "wtOnly" in wt["pv"], wt                                                                      # 미리보기가 작업 사본
    assert "/code/edge/wt-a/blob/" in wt["url"] and "#L4" in wt["url"] and wt["fcur"] and "wtOnly" in wt["fcur"], wt


_STATE_JS = r"""
import { chromium } from '__PW__';
const base = process.argv[2];
const q = process.argv[3];
const out = {};
const b = await chromium.launch();
try {
  const page = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  await page.goto(base + '/batch');
  await page.evaluate((x) => window._sw.open('all', { q: x }), q);
  await page.waitForSelector('#sw-win[data-done]', { timeout: 20000 });
  out.zero = await page.$$eval('#sw-win .sw-empty h3', (x) => x.map((e) => e.textContent));
  out.state = await page.$$eval('#sw-win [data-branch-state]', (x) => x.map((e) => [e.getAttribute('data-branch-state'),
    e.textContent.replace(e.querySelector('.msr').textContent, '')]));
  out.retry = await page.$$eval('#sw-win [data-branch-state] [data-act=retry]', (x) => x.length);
  out.groups = await page.$$eval('#sw-win .sw-grp[data-grp]', (gs) => gs.map((g) => g.getAttribute('data-grp')));
  await page.click('#sw-win [data-act=filters]');
  out.filt = await page.$$eval('#sw-win .sw-filters input[data-f]', (x) => x.map((e) => e.getAttribute('data-f')));
  out.team = await page.evaluate(() => document.documentElement.classList.contains('team'));
  if (out.retry) {
    await page.click('#sw-win [data-branch-state] [data-act=retry]');
    await page.waitForSelector('#sw-win[data-done]', { timeout: 20000 });
    out.retried = true;
  }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not _HAS_PW, reason="Playwright·node 없음")
def test_branch_state_lines_in_a_real_browser(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch, sync=False)
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", tuple(c._replace(deadline_ms=5000) for c in searchstream.CONTRIBUTORS))
    building = [["building", "브랜치·워크트리는 이번에 찾지 않았다 — 관제소가 뜬 뒤 변경분을 처음 모으는 중이다(1분 남짓). 다시 찾기"]]
    out = _run(tmp_path, _STATE_JS, "state_building.mjs", "shared")        # 목록 없음 → building, develop 줄은 있다
    assert out["state"] == building, out
    assert out["retry"] == 1 and out.get("retried") and out["groups"][:2] == ["body", "branch"], out
    assert "all:branch" in out["filt"] and out["team"] is False
    out = _run(tmp_path, _STATE_JS, "state_building0.mjs", "IntegrityErrorEquipVO")   # 0건이어도 사정을 말한다
    assert out["zero"] == ["「IntegrityErrorEquipVO」 — 맞는 것이 없다"] and out["state"] == building, out
    sync_index(["changes"])
    real = textindex.status

    def stale():
        st = real()
        st.setdefault("sources", {})["changes"] = {**(st.get("sources", {}).get("changes") or {}), "error": "GitFailure: x"}
        return st
    monkeypatch.setattr(textindex, "status", stale)
    out = _run(tmp_path, _STATE_JS, "state_stale.mjs", "IntegrityErrorEquipVO")
    assert [s for s, _t in out["state"]] == ["stale"], out
    assert out["state"][0][1].startswith("브랜치·워크트리 결과는 ") and " 에 모은 것이다 — 그 뒤 모으기가 실패했다." in out["state"][0][1]
    assert out["retry"] == 0


@pytest.mark.skipif(not _HAS_PW, reason="Playwright·node 없음")
def test_team_console_shows_no_branch_chip_or_group(tmp_path, monkeypatch):
    """controller 가 넘긴 ⚠(Task 5 리뷰) — 팀 콘솔은 「브랜치·워크트리」 거르기 칸도 묶음도 없다(기여자가 등록되지 않는다)."""
    import config
    _edge(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    out = _run(tmp_path, _STATE_JS, "state_team.mjs", "shared")
    assert out["team"] is True, out
    assert out["filt"] and "branch" not in out["groups"] and out["state"] == [], out      # 대비(개인 콘솔)는 위 시험이 잰다
    assert not [f for f in out["filt"] if "branch" in f], out


def test_filter_passes_branch_rows_by_places():
    """B22 — 「브랜치·워크트리」 를 끄면 줄 행·자리 단 파일 행(`bf:`)·안 본 곳 행이 빠진다. `bf:` 는 저장소 밖 자리가 아니다
    (파일 탭의 「저장소 밖 자리」·「edge」 를 꺼도 남는다). 팀 콘솔은 그 칸이 없어 기억에 남은 값도 `x=` 로 가지 않는다."""
    from test_search_js import _node, _win_methods
    got = _node(_win_methods(["keep", "filtNow", "dropKeys", "passes"]) + """
    function mk(tab, filt){ var o = Object.create(P); o.st = {tab: tab, q: 'x', filt: filt, over: {}, bo: {}}; o.effTab = function(){ return this.st.tab; }; return o; }
    var br = {kind: 'branch', key: 'b:a:1', places: [{label: 'x'}]}, bf = {kind: 'file', key: 'bf:a/B.java', places: [{label: 'x'}]},
        sk = {_skip: 'ref', key: 'skip:ref:0:x'}, f = {kind: 'file', key: 'f:edge:a'}, x = {kind: 'file', key: 'x:home:a'};
    var all = mk('all', {'all:branch': false}), file = mk('file', {branch: false}), place = mk('file', {place: false, edge: false});
    var out = [[all.passes(br), all.passes(bf), all.passes(sk), all.passes(f)],
               [file.passes(bf), file.passes(sk), file.passes(f)],
               [place.passes(bf), place.passes(x), place.passes(f)], all.dropKeys('all')];
    TEAM = true;
    out.push(all.dropKeys('all'), file.dropKeys('file'), mk('all', {}).passes(br));
    console.log(JSON.stringify(out));""")
    assert got[0] == [False, False, False, True]
    assert got[1] == [False, False, True]
    assert got[2] == [True, False, False]
    assert got[3] == ["branch"]
    assert got[4:] == [[], [], True]
