"""web/newissue.js — 주소 `#new` 로 막 온 쪽에서 글 칸이 포커스를 지킨다(이슈 #20136). 서버가 그린 판을 진짜 브라우저에 싣는다.

브라우저는 문서를 다 읽고 주소 조각 `#new`(폼)로 가면서 그때 포커스가 있던 칸을 푼다. 글로는 못 재는 일이라 브라우저로만 잰다
(Playwright·node 가 없으면 건너뛴다 — test_decpanel_js.py 와 같은 길)."""
import json
import subprocess

import newissue
from test_decpanel_js import PW, needs_browser

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const out = {};
/* 문서 끝에 늦는 스크립트를 둔다 — 놓아 주기 전까지 문서를 읽는 중이고, 놓으면 조각 이동이 온다 */
async function run(name, click) {
  const page = await b.newPage({ viewport: { width: 1280, height: 900 } });
  /* 풀림을 다 들은 바로 그때 포커스가 어디 있나 — 나중에 돌려주면 그 사이 친 글자가 사라진다 */
  await page.addInitScript(() => { window.after = []; window.addEventListener('focusout', () => window.after.push(document.activeElement.name || 'BODY')); });
  let go; const held = new Promise((r) => { go = r; });
  await page.route('**/*', async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname === '/late.js') { await held; return route.fulfill({ contentType: 'text/javascript', body: '' }); }
    if (u.pathname !== '/issues') return route.fulfill({ status: 404, body: '' });
    return route.fulfill({ contentType: 'text/html', body:
      `<!doctype html><meta charset=utf-8>${A.block}<input id=other name=other><p id=blank>빈 자리</p><script src="/late.js"></script>` });
  });
  page.goto('http://t.test/issues#new').catch(() => {});
  await page.waitForFunction(() => document.getElementById('blank') && document.activeElement.name === 'text');
  if (click) await page.click(click, { noWaitAfter: true });
  go();
  await page.waitForLoadState('load');
  await page.waitForTimeout(300);
  await page.keyboard.type('abc');
  out[name] = await page.evaluate(() => [document.activeElement.name || document.activeElement.tagName,
    document.querySelector('#new textarea[name=text]').value, document.getElementById('other').value]);
  if (name === 'arrive') out.after = await page.evaluate(() => window.after);
  await page.close();
}
await run('arrive', '');
await run('again', '#new textarea[name=text]');
await run('other', '#other');
await run('blank', '#blank');
await b.close();
console.log(JSON.stringify(out));
"""


@needs_browser
def test_주소_조각으로_온_판은_글_칸_포커스를_지키고_사람이_옮긴_포커스는_안_빼앗는다(tmp_path):
    (tmp_path / "p.json").write_text(json.dumps({"block": newissue.block("TOK", "/issues")}), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["arrive"] == ["text", "abc", ""]
    assert got["after"] == ["text"]                     # 한 번 풀리고, 풀린 그 자리에서 돌아왔다
    assert got["again"] == ["text", "abc", ""]          # 읽는 중 글 칸을 다시 눌러도 같다
    assert got["other"] == ["other", "", "abc"]         # 사람이 고른 칸에 남는다
    assert got["blank"] == ["BODY", "", ""]             # 빈 자리를 눌러 푼 것은 그대로 둔다
