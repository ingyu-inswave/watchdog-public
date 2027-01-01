"""닫힌 검색 창은 떠 있는 층이 아니다(이슈 #20904).

검색 창(`web/searchwin.js`)의 미리보기 시트 `#sw-sheet` 는 닫혀도 `role=dialog` 로 문서에 남고 `aria-hidden=true` 만 단다. 층 판정
(`web/keys.js` `LAYERED`)이 그것을 세면 Ctrl+K 를 한 번 쓴 화면에서 `t` 같은 글쇠가 새로 고칠 때까지 안 듣는다. 시험 콘솔
(`LiveConsole`)의 진짜 `/issues` 를 실제 브라우저로 밟는다."""
import json
import os
import re
import subprocess

import tracker
import ui
from helpers import LiveConsole, new_issue
from test_decpanel_js import PW, needs_browser

_JS = r"""
import { chromium } from '__PW__';
const base = process.argv[2], iid = process.argv[3], out = {}, posts = [];
const b = await chromium.launch();
try {
  const page = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  page.on('request', (q) => { if (q.method() === 'POST' && /\/talk\/pin$/.test(q.url())) posts.push(new URL(q.url()).pathname); });
  const ROW = `[data-pane=list] [data-key="issue-${iid}"]`;
  const layered = () => page.evaluate(() => window._kb0.layered());
  const focusRow = () => page.$eval(ROW, (r) => { const a = r.matches('a,[tabindex]') ? r : r.querySelector('a[href]'); a.focus(); });
  const press = async () => {          /* 포커스 든 행에서 t — 나간 고정 요청 수 */
    const n = posts.length; await focusRow(); await page.keyboard.press('t'); await page.waitForTimeout(600); return posts.length - n; };
  const openWin = async () => { await page.keyboard.press('Control+k'); await page.waitForSelector('html.sw-open #sw-win input', { state: 'visible' }); };
  const shutWin = async () => { await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.documentElement.classList.contains('sw-open')); };
  await page.goto(base + '/issues');
  await page.waitForSelector(ROW); await page.waitForFunction(() => window._kb0 && window._sw);
  out.before = [await layered(), await press()];
  await focusRow(); await openWin();
  out.open = [await layered(), await press()];      /* 창이 떠 있는 동안 행에 초점을 억지로 줘도 안 듣는다 */
  await page.focus('#sw-win input'); await shutWin();
  out.sheet = await page.$eval('#sw-sheet', (s) => [s.getAttribute('role'), s.getAttribute('aria-hidden'), s.getClientRects().length > 0]);
  out.after = [await layered(), await press()];
  await focusRow(); await openWin(); await shutWin();
  out.again = [await layered(), await press()];
  /* 시트가 열리면(aria-hidden=false) 창 표시 없이도 층이다 */
  out.sheetOpen = await page.$eval('#sw-sheet', (s) => { s.setAttribute('aria-hidden', 'false'); const v = window._kb0.layered(); s.setAttribute('aria-hidden', 'true'); return v; });
  /* 다른 층 — 행 메뉴 */
  await focusRow(); await page.keyboard.press('.'); await page.waitForTimeout(400);
  out.menu = [await layered(), await press()];
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


def test_the_layer_lists_agree():
    """`web/pace.js` 의 사본이 `web/keys.js` 와 같다 — 한쪽만 고치면 갈린다."""
    def pick(name):
        with open(os.path.join(os.path.dirname(ui.__file__), "web", name), encoding="utf-8") as f:
            return re.search(r"var LAYERED ?= ?'([^']+)';", f.read()).group(1)
    assert pick("keys.js") == pick("pace.js")
    assert "[role=dialog]:not([hidden]):not([aria-hidden=true])" in pick("keys.js")


@needs_browser
def test_keys_work_again_after_the_search_window_closes(tmp_path):
    conn = tracker.connect()
    iid = new_issue(conn, "층 판정 시험")
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (iid,))
    conn.commit()
    conn.close()
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    with LiveConsole() as c:
        c.ready_list()
        p = subprocess.run(["node", str(js), c.base, str(iid)], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["before"] == [False, 1]
    assert got["open"] == [True, 0]
    assert got["sheet"] == ["dialog", "true", True]          # 닫힌 시트는 여전히 문서에 자리를 갖는다 — 이 시험이 재는 형편
    assert got["after"] == [False, 1]
    assert got["again"] == [False, 1]
    assert got["sheetOpen"] is True
    assert got["menu"] == [True, 0]
