"""펼침 기억(`data-keep-tab`, web/scroll_keep.js, 이슈 #2309) — 사람이 펴거나 접은 것을 그 탭이 사는 동안 경로별로 기억한다.

자동 갱신(`location.reload`)과 다시 열기가 펼친 것을 도로 접지 않아야 하고, 다른 이슈의 같은 이름 접이는 건드리지 않아야 한다.
진짜 브라우저로 잰다(Playwright 가 없으면 건너뛴다)."""
import json
import subprocess

import commits
import issues
import livediff
import projects
import tracker
import ui
from test_decpanel_js import PW, needs_browser

_PAGE = """<!doctype html><meta charset=utf-8>
<details data-keep-tab="docs" id="docs"><summary>문서</summary><p id="in">안</p>
 <details id="plain"><summary>표지 없는 안쪽</summary>글</details></details>
<details data-keep-tab="code-fail" id="code" open><summary>단계</summary>안</details>
<details data-keep="old" id="old"><summary>폼 제출 때만</summary>안</details>
<input type="checkbox" id="body" data-keep-tab="body">"""

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const ctx = await b.newContext();
const page = await ctx.newPage();
await ctx.route('**/*', r => r.fulfill({ status: 200, contentType: 'text/html', body: A.page + `<script>${A.js}</script>` }));
const st = (p) => (p || page).evaluate(() => Object.fromEntries([...document.querySelectorAll('details,input')].map(e => [e.id, e.type === 'checkbox' ? e.checked : e.open])));
const out = {};
await page.goto('http://t/issues/7');
out.first = await st();
await page.click('#docs>summary');
await page.click('#plain>summary');
await page.click('#code>summary');
await page.click('#old>summary');
await page.check('#body');
await page.reload();
out.reloaded = await st();
await page.goto('http://t/issues/8');
out.other = await st();
await page.goto('http://t/issues/7?editlog=3');           // 경로가 같으면 물음표 뒤는 안 본다
out.back = await st();
await page.focus('#docs>summary');
await page.keyboard.press('Enter');                       // 키보드로 접은 것도 기억한다
await page.uncheck('#body');
await page.reload();
out.closed = await st();
await page.goto('http://t/issues/8');
await page.goto('http://t/issues/7#in');                  // 주소가 안을 가리키면 접어 둔 기억이 덮지 않는다
out.hash = await st();
const tab2 = await ctx.newPage();
await tab2.goto('http://t/issues/7');
out.newTab = await st(tab2);
for (let i = 100; i < 145; i++) { await page.goto('http://t/issues/' + i); await page.click('#docs>summary'); await page.waitForTimeout(5); }
out.kept = await page.evaluate(() => Object.keys(JSON.parse(sessionStorage.getItem('wd.keeptab'))));
console.log(JSON.stringify(out));
await b.close();
"""


def _run(js, args, tmp_path):
    (tmp_path / "p.json").write_text(json.dumps(args), encoding="utf-8")
    f = tmp_path / "s.mjs"
    f.write_text(js.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(f), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


@needs_browser
def test_folds_are_remembered_per_path_while_the_tab_lives(tmp_path):
    got = _run(_JS, {"page": _PAGE, "js": str(ui.SCROLL_KEEP_JS)}, tmp_path)
    first = {"docs": False, "plain": False, "code": True, "old": False, "body": False}      # 서버가 그린 대로
    assert got["first"] == first
    mine = {"docs": True, "plain": False, "code": False, "old": False, "body": True}        # 표지 없는 것과 `data-keep` 은 그대로
    assert got["reloaded"] == mine and got["back"] == mine
    assert got["other"] == first and got["newTab"] == first
    assert got["closed"] == dict(mine, docs=False, body=False)
    assert got["hash"]["docs"] is True
    assert got["kept"] == [f"/issues/{i}" for i in range(105, 145)]                          # 최근 40 경로만


_BODY_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const out = {};
for (const [name, vp, touch] of [['phone', { width: 390, height: 844 }, true], ['tablet', { width: 1100, height: 800 }, true], ['narrow', { width: 900, height: 800 }, false],
    ['desk', { width: 1280, height: 800 }, false]]) {
  const ctx = await b.newContext({ viewport: vp, hasTouch: touch, isMobile: touch });
  const page = await ctx.newPage();
  await page.route('**/*', r => r.request().url().endsWith('/issues/7') ? r.fulfill({ status: 200, contentType: 'text/html', body: A.html }) : r.fulfill({ status: 204, body: '' }));
  await page.goto('http://t/issues/7');
  await page.addStyleTag({ content: A.css });
  await page.addStyleTag({ content: A.own });             /* 쪽 안 스타일이 셸 뒤에 서는 진짜 차례 */
  const st = () => page.evaluate(() => { const q = s => document.querySelector('.pane.view ' + s), c = q('.id-clip'), l = q('.bodylbl'),
    vis = e => !!e && e.getClientRects().length > 0, lh = parseFloat(getComputedStyle(c.querySelector('.md')).lineHeight);
    return { lines: Math.round(c.getBoundingClientRect().height / lh * 10) / 10, label: vis(l) ? l.innerText.replace(/\s+/g, ' ').trim() : '', h: vis(l) ? l.getBoundingClientRect().height : 0,
      edit: vis(q('.bodyhead label')), over: document.documentElement.scrollWidth - innerWidth }; });
  out[name] = { shut: await st() };
  if (name === 'phone' || name === 'narrow') { await (touch ? page.tap('.bodylbl') : page.click('.bodylbl')); out[name].open = await st(); }
  await ctx.close();
}
console.log(JSON.stringify(out));
await b.close();
"""


@needs_browser
def test_body_shows_three_lines_on_one_column_only(tmp_path, monkeypatch):
    monkeypatch.setattr(commits, "discover", lambda iid: ([], ""))
    conn = tracker.connect()
    iid = tracker.create(conn, "본문이 긴 이슈", size="M", body="\n\n".join(f"{i}째 문단이다." for i in range(12)))
    conn.close()
    html = issues.render_issue_detail("T", iid, agents={})[1]
    got = _run(_BODY_JS, {"html": html, "css": str(ui.CSS), "own": str(ui.IDHEAD_CSS)}, tmp_path)
    for name in ("phone", "narrow"):
        shut, opened = got[name]["shut"], got[name]["open"]
        assert shut["lines"] == 3 and shut["label"].endswith("본문 모두 보기") and shut["edit"], got
        assert opened["lines"] > 10 and opened["label"].endswith("본문 접기") and opened["edit"], got
        assert shut["h"] >= 44 and shut["over"] == opened["over"] == 0, got
    assert got["tablet"]["shut"]["lines"] == 3, got            # 1180px 아래 창은 읽기 폭이 772px 라 한 칸이다(이슈 #20621 결정 7)
    shut = got["desk"]["shut"]                                 # 두 칸이면 끝까지 편다(결정 1)
    assert shut["lines"] > 10 and shut["label"] == "" and shut["edit"], got


_SWAP_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const page = await (await b.newContext()).newPage();
let n = 0, fold = true;
const list = () => `<div id="livebody" data-lvfp="${n}" data-lvv="/v" data-lvfrag="/frag" data-lvpoll="30"><p id="n">${n}</p><a id="top" href="/live/a">a</a>`
  + (fold ? `<details id="rest" data-keep-tab="rest"><summary>쉬는 것</summary><a id="in" href="/live/b">b</a></details>` : '') + `</div>`;
await page.route('**/*', r => { const p = new URL(r.request().url()).pathname;
  r.fulfill(p === '/v' ? { status: 200, contentType: 'application/json', body: JSON.stringify({ fp: String(n) }) }
    : { status: 200, contentType: 'text/html', body: p === '/frag' ? list() : '<!doctype html><meta charset=utf-8>' + list() + `<script>${A.keep}</script><script>${A.live}</script>` }); });
const swap = async () => { n++; await page.waitForFunction(v => document.getElementById('n').textContent === String(v), n); };
const st = () => page.evaluate(() => { const d = document.getElementById('rest'), a = document.activeElement;
  return [d ? d.open : null, a.id || (a.tagName === 'SUMMARY' ? a.parentNode.id + '>summary' : a.tagName)]; });
const out = {};
await page.goto('http://t/live');
await swap(); out.untouched = await st();
await page.focus('#rest>summary'); await page.keyboard.press('Enter');
await swap(); out.opened = await st();
await swap(); out.again = await st();
await page.focus('#in'); await swap(); out.inside = await st();
await page.focus('#top'); await swap(); out.row = await st();
fold = false; await swap(); fold = true; await swap(); out.gone_and_back = await st();
await page.reload(); out.reloaded = await st();
await page.click('#rest>summary'); await swap(); out.closed = await st();
await page.reload(); out.closed_reloaded = await st();
await page.evaluate(() => { document.getElementById('rest').open = true; }); await swap(); out.found = await st();
console.log(JSON.stringify(out));
await b.close();
"""


@needs_browser
def test_a_swapped_list_keeps_the_fold_and_the_focus(tmp_path):
    """관전 목록은 조각을 통째로 갈아 끼운다 — 편 접이는 편 채로, 접은 것과 안 만진 것은 접힌 채로 서고 키보드 자리도 남는다."""
    got = _run(_SWAP_JS, {"keep": str(ui.SCROLL_KEEP_JS), "live": livediff.LIVE_JS}, tmp_path)
    assert got["untouched"] == [False, "BODY"]
    assert got["opened"] == got["again"] == [True, "rest>summary"]
    assert got["inside"] == [True, "in"] and got["row"] == [True, "top"]
    assert got["gone_and_back"][0] is True and got["reloaded"][0] is True
    assert got["closed"] == [False, "rest>summary"] and got["closed_reloaded"][0] is False
    assert got["found"][0] is True            # 「화면 안」 찾기가 편 접이는 누른 적이 없다 — 갈아 끼우기 전 모습을 잇는다


_NEW_JS = r"""
import { readFileSync } from 'node:fs';
import { chromium } from '__PW__';
const { shut, open } = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch(), page = await b.newPage(), out = {};
const at = async () => { await page.waitForTimeout(80); return page.evaluate(() => document.activeElement.name || document.activeElement.id || document.activeElement.tagName); };
const load = (h) => page.setContent('<button id="next">다음</button>' + h);
await load(shut); out.shut = await at();
await page.click('.pj-new>summary'); out.click = await at();
await load(shut); await page.focus('.pj-new>summary'); await page.keyboard.press('Enter'); out.key = await at();
await load(shut);
await page.evaluate(() => { document.querySelector('.pj-new').open = true; document.getElementById('next').focus(); });
out.find = await at();
await load(open); out.again = await at();
console.log(JSON.stringify(out));
await b.close();
"""


@needs_browser
def test_new_project_form_takes_the_focus_only_from_its_own_button(tmp_path):
    """「새 프로젝트」를 사람이 펴거나 거절돼 펴진 채 오면 첫 칸에 포커스가 선다. 화면 안 찾기처럼 제 단추에 포커스를 둔
    스크립트가 편 것이면 뺏지 않는다."""
    got = _run(_NEW_JS, {"shut": projects._new_form("t"), "open": projects._new_form("t", {"key": "a", "name": "b"})}, tmp_path)
    assert got == {"shut": "BODY", "click": "key", "key": "key", "find": "next", "again": "key"}
