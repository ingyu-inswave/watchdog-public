"""주소 `#new` 로 막 온 이슈 화면 — 새 이슈 창(이슈 #20485 판 2)의 글 칸에 초점이 가고 주소에 `#new` 가 남지 않는다(이슈 #20136 의 그물을
창으로 옮겼다). 쪽 폼은 갈고리(`web/newissue_hook.js`)가 걷고, 창 틀(`web/secwin.js`)이 창을 열어 창 속(`web/newissue.js`)이 조각을 받는다.
그사이 사람이 다른 칸으로 옮겼으면 그 초점을 빼앗지 않는다. 글로는 못 재는 일이라 브라우저로만 잰다
(Playwright·node 가 없으면 건너뛴다 — test_decpanel_js.py 와 같은 길)."""
import json
import subprocess

import newissue
import ui
from test_decpanel_js import PW, needs_browser

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const out = {};
/* 문서 끝에 늦는 스크립트를 둔다 — 놓아 주기 전까지 문서를 읽는 중이다. 조각은 조금 늦게 준다 */
async function run(name, click) {
  const page = await b.newPage({ viewport: { width: 1280, height: 900 } });
  let go; const held = new Promise((r) => { go = r; });
  await page.route('**/*', async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname === '/late.js') { await held; return route.fulfill({ contentType: 'text/javascript', body: '' }); }
    if (u.pathname === '/ni.js') return route.fulfill({ contentType: 'text/javascript', body: A.ni });
    if (u.pathname === '/issues/new') { await new Promise((r) => setTimeout(r, 150)); return route.fulfill({ contentType: 'text/html', body: A.frag }); }
    if (u.pathname !== '/issues') return route.fulfill({ status: 404, body: '' });
    return route.fulfill({ contentType: 'text/html', body:
      `<!doctype html><meta charset=utf-8><style>${A.css}</style><body>${A.block}<input id=other name=other><p id=blank>빈 자리</p>`
      + `<script>window.wdNewIssueUrl='/ni.js';</script><script>${A.secwin}</script><script src="/late.js"></script></body>` });
  });
  page.goto('http://t.test/issues#new').catch(() => {});
  await page.waitForFunction(() => document.getElementById('blank'));
  if (click) await page.click(click, { noWaitAfter: true });
  go();
  await page.waitForLoadState('load');
  await page.waitForFunction(() => document.querySelector('.secwin form.ni textarea[name=text]'));
  await page.waitForTimeout(300);
  await page.keyboard.type('abc');
  out[name] = await page.evaluate(() => [document.activeElement.name || document.activeElement.tagName,
    document.querySelector('.secwin form.ni textarea[name=text]').value, document.getElementById('other').value,
    location.hash, document.querySelectorAll('form#new').length]);
  await page.close();
}
await run('arrive', '');
await run('other', '#other');
await b.close();
console.log(JSON.stringify(out));
"""


@needs_browser
def test_주소_조각으로_온_이슈_화면은_새_이슈_창_글_칸에_초점을_준다(tmp_path):
    data = {"block": newissue.block("TOK", "/issues"), "frag": newissue.frag("TOK", {"back": ["/issues"]})[1],
            "ni": ui.NEWDRAFT_JS + ui.NEWISSUE_JS, "secwin": ui.SECWIN_JS, "css": ui.SHELL_CSS}
    (tmp_path / "p.json").write_text(json.dumps(data), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["arrive"] == ["text", "abc", "", "", 1]   # 창 속 글 칸, 주소에 #new 없음, 쪽 폼은 걷혀 창 폼 하나
    assert got["other"] == ["other", "", "abc", "", 1]   # 조각이 오기 전에 사람이 고른 칸은 그대로다
