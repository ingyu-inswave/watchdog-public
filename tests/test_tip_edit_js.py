"""편집 토글에 키보드 포커스가 가면 툴팁은 하나다(web/tip.js `focusTip`, 이슈 #20135) — 진짜 브라우저와 진짜 콘솔 라우트로 잰다.

이슈 상세에는 같은 토글의 「편집」 라벨이 둘(머리·본문 아래)이다. 글과 키가 든 상자는 포커스 링이 선 라벨에 뜨고, Esc 로 숨고,
포커스가 나갔다 오면 되돌아온다. Playwright·node 가 없으면 건너뛴다."""
import json
import os
import subprocess

from test_decpanel_js import PW, needs_browser
from test_idhead_js import HOME, _issue, live  # noqa: F401 — live 는 fixture
from test_repo_pick import w  # noqa: F401 — 저장소 다섯을 세우는 fixture

pytestmark = needs_browser

_JS = r"""
import { chromium } from '__PW__';
const [url] = process.argv.slice(2);
const b = await chromium.launch(), out = {}, errs = [];
/* 머리 라벨과 본문 아래 라벨이 한 화면에 들어야 「지나간 뒤 링 선 라벨로 되돌아온다」를 잰다 — 정보 면 단계 카드(#20145)만큼 높였고,
   「안 정함」 이슈의 띄우기 저장소 라디오(#20179 판 5)로 두 라벨 사이가 1100px 을 넘어 다시 높였다 */
const p = await (await b.newContext({ viewport: { width: 1280, height: 1250 }, ignoreHTTPSErrors: true })).newPage();
p.on('pageerror', e => errs.push(String(e)));
await p.goto(url);
await p.waitForFunction(() => document.readyState === 'complete' && window._keyActs);
const onTog = () => p.evaluate(() => document.activeElement.classList.contains('edittog'));
/* 보이는 툴팁 — [라벨 자리, 키]. 상자의 자리는 가로 가운데가 맞고 위아래로 8px 떨어진 라벨이다 */
const tips = async () => { await p.waitForTimeout(200); return p.evaluate(() => {
  const o = [], name = l => l.closest('.pane.view') ? 'view' : l.closest('.pane.edit') ? 'edit' : 'head';
  const ls = [...document.querySelectorAll('label[for^="edittog"][data-tip]')].filter(l => l.getClientRects().length);
  for (const l of ls) { const c = getComputedStyle(l, '::after'); if (c.display !== 'none' && c.opacity !== '0') o.push([name(l), '']); }
  const t = document.querySelector('.tipbox');
  if (t && !t.hidden) { const r = t.getBoundingClientRect();
    const l = ls.find(l => { const q = l.getBoundingClientRect(); return Math.abs(q.top - r.bottom - 8) < 2 || Math.abs(r.top - q.bottom - 8) < 2; });
    o.push([l ? name(l) : '?', t.querySelector('kbd').textContent]); }
  return o; }); };
for (let i = 0; i < 300 && !await onTog(); i++) await p.keyboard.press('Tab');
out.reached = await onTog();
out.focus = await tips();
out.inview = await p.evaluate(() => { const r = document.querySelector('.pane.view label[for^="edittog"]').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; });
await p.keyboard.press('Escape'); out.esc = await tips();
await p.mouse.wheel(0, 40); out.escScroll = await tips();
await p.keyboard.press('Tab'); out.away = await tips();
await p.keyboard.press('Shift+Tab'); out.back = await tips();
await p.keyboard.press('Space'); out.open = await tips();
await p.keyboard.press('Space'); out.shut = await tips();
/* 머리 라벨이 위로 잘려 있으면 hover 가 쪽을 굴리고, 그 scroll 이 backToFocus 로 상자를 링 선 라벨에 되돌린다 — 굴림 없이 지나가게
   먼저 들여 놓는다(머리 카드에 줄이 늘면 잘린다 — #20147 다시 챙길 날 줄) */
await p.evaluate(() => { const r = document.querySelector('.id-head label[for^="edittog"]').getBoundingClientRect(); if (r.top < 0) scrollBy(0, r.top - 4); });
await p.waitForTimeout(200);
await p.locator('.id-head label[for^="edittog"]').hover(); out.over = await tips();       /* 포커스를 둔 채 마우스가 지나간다 */
await p.mouse.move(640, 5); out.passed = await tips();
await p.evaluate(() => document.activeElement.blur());
await p.locator('.id-head label[for^="edittog"]').hover(); out.hover = await tips();
await b.close();
console.log(JSON.stringify({ ...out, errs }));
"""


def test_edit_toggle_focus_shows_one_tip_on_the_ringed_label(live, conn, tmp_path):  # noqa: F811
    iid = _issue(conn, body="\n\n".join(f"본문 {i}째 줄" for i in range(60)))      # 라벨이 체크 칸에서 멀다
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), f"{live.base}/issues/{iid}"], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "HOME": HOME})
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    one = [["view", "e"]]
    assert got == {"reached": True, "focus": one, "inview": True, "esc": [], "escScroll": [], "away": [], "back": one,
                   "open": [["edit", ""]], "shut": one, "over": [["head", "e"]], "passed": one, "hover": [["head", "e"]], "errs": []}
