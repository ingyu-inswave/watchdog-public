"""이슈 상세의 키보드 길(이슈 #20621 결정 15) — 진짜 브라우저와 진짜 콘솔 라우트로, 마우스 창에서 잰다.

Tab 차례는 머리 → 결정 → 리포트 → 기록 → 본문 → 옆 칸, 접이는 Enter, 기록 쓰기는 `r`, 답할 결정의 제안은 `d`, 닫기는 Esc 다.
꼬리 줄은 값마다 Tab 이 한 번 선다. 값을 여는 판의 글쇠는 tests/test_idvals_js.py 가 잰다. Playwright·node 가 없으면 건너뛴다."""
import json
import os
import subprocess

import pytest

import tracker
import issues
import helpers  # noqa: E402
from test_decpanel_js import PW, needs_browser
from test_idhead_js import HOME, live  # noqa: F401 — 콘솔을 띄우는 fixture

pytestmark = needs_browser

_JS = r"""
import { chromium } from '__PW__';
const [base, iid] = process.argv.slice(2);
const b = await chromium.launch();
const out = { errs: [], posts: [] };
async function open(width) {
  const ctx = await b.newContext({ viewport: { width, height: 900 } });
  const p = await ctx.newPage();
  p.on('pageerror', e => out.errs.push(String(e)));
  p.on('request', r => { if (r.method() === 'POST' && /\/(issues|decisions)\//.test(r.url())) out.posts.push([new URL(r.url()).pathname, r.postData() || '']); });
  await p.goto(`${base}/issues/${iid}?desk=0`);
  await p.waitForFunction(() => document.readyState === 'complete');
  await p.waitForTimeout(400);
  return p;
}
/* 초점이 선 자리 — 칸 이름. 머리에는 「지금 할 일」 줄까지 든다 */
const where = (p) => p.evaluate(() => { const e = document.activeElement; if (!e || e === document.body) return null;
  for (const [n, s] of [['결정', '.ig-top'], ['리포트', '.ig-rep'], ['기록', '.ig-log'], ['본문', '.ig-body'], ['옆', '.id-side']]) if (e.closest(s)) return n;
  return e.closest('.id-head, .id-tail, #launch') ? '머리' : null; });
/* 문서 처음부터 Tab 으로 한 바퀴 — 칸이 바뀌는 차례와 꼬리 줄에서 선 값 */
async function walk(p) {
  const zones = [], tail = [];
  for (let i = 0; i < 200; i++) {
    await p.keyboard.press('Tab');
    const z = await where(p);
    const v = await p.evaluate(() => { const e = document.activeElement; return e && e.closest('.id-tail') ? e.getAttribute('data-v-open') || e.className : null; });
    if (v !== null) tail.push(v);
    if (z === null) { if (zones.length && await p.evaluate(() => document.activeElement === document.body)) break; continue; }
    if (zones[zones.length - 1] !== z) zones.push(z);
  }
  return { zones, tail };
}
out.walk = {};
for (const w of [2241, 1440, 768]) out.walk[w] = await walk(await open(w));

/* 접이 — 머리와 네 칸, 옆 칸의 보이는 접이를 Enter 로 펴고 다시 Enter 로 접는다. 펴면 새로 보이는 접이도 이어 누른다 */
{
  const p = await open(1440);
  const todo = () => p.evaluate(() => { const l = [...document.querySelectorAll('.id-wrap details > summary, .id-head details > summary, #launch details > summary')]
    .filter(s => !s.dataset.seen && s.getClientRects().length && getComputedStyle(s).visibility !== 'hidden');
    if (!l.length) return null; const s = l[0]; s.dataset.seen = '1'; s.focus();
    return [s.parentElement.className || s.parentElement.id || 'details', s.textContent.replace(/\s+/g, ' ').trim().slice(0, 30), s.parentElement.open, document.activeElement === s,
      s.getAttribute('data-v-open') || '']; });
  out.folds = [];
  out.panels = [];
  for (let t; (t = await todo()) && out.folds.length < 60;) {
    const [name, text, was, focused, value] = t;
    if (value) {      /* 설정 줄은 접이가 아니라 값의 판을 연다 — Enter 로 열고 Esc 로 닫으면 그 줄로 돌아온다 */
      const up = () => p.evaluate(k => [...document.querySelectorAll(`.vp-in[data-vp-key="${k}"]`)].some(e => e.getClientRects().length), value);
      await p.keyboard.press('Enter'); await p.waitForTimeout(150);
      const a = await up();
      await p.keyboard.press('Escape'); await p.waitForTimeout(150);
      out.panels.push([value, a, await up(), await p.evaluate(() => document.activeElement.getAttribute('data-v-open'))]);
      continue;
    }
    const state = () => p.evaluate(() => { const s = document.activeElement.closest('details'); return s ? s.open : null; });
    await p.keyboard.press('Enter');
    await p.waitForTimeout(60);
    const first = await state();
    await p.evaluate(() => { const d = [...document.querySelectorAll('summary[data-seen]')].pop(); d.focus(); });
    await p.keyboard.press('Enter');
    await p.waitForTimeout(60);
    const second = await state();
    out.folds.push({ name, text, ok: focused && first === !was && second === was, got: [focused, was, first, second] });
    if (!was) { await p.keyboard.press('Enter'); await p.waitForTimeout(60); }      /* 편 채 두어 속 접이도 훑는다 */
  }
  out.foldUrl = new URL(p.url()).pathname;
}

/* r 은 기록 쓰기를 펴고, Esc 는 접고 머리 단추로, 쓰던 글은 남는다. ⋯ 는 Enter 로 열고 Esc 로 닫는다. l 은 관계 칸으로 */
{
  const p = await open(1440);
  const w = () => p.evaluate(() => { const d = document.querySelector('details.logw'), a = document.activeElement;
    return [d.open, a.tagName.toLowerCase(), (d.querySelector('textarea') || {}).value]; });
  await p.keyboard.press('r'); await p.waitForTimeout(100); out.r = await w();
  await p.keyboard.type('쓰던 글');
  await p.keyboard.press('Escape'); await p.waitForTimeout(100); out.esc = await w();
  await p.keyboard.press('r'); await p.waitForTimeout(100); out.again = await w();
  await p.keyboard.press('Escape'); await p.waitForTimeout(100);
  await p.focus('#imore > summary');
  await p.keyboard.press('Enter'); await p.waitForTimeout(150);
  const more = () => p.evaluate(() => [document.getElementById('imore').open, !!document.activeElement.closest('#imore')]);
  out.moreOpen = await more();
  await p.keyboard.press('Escape'); await p.waitForTimeout(150);
  out.moreShut = await more();
  await p.evaluate(() => document.activeElement.blur());
  await p.keyboard.press('l'); await p.waitForTimeout(200);
  out.l = await p.evaluate(() => !!document.activeElement.closest('#lineage'));
}

/* d — 초점이 결정 카드에 있으면 제안대로 답한다 */
{
  const p = await open(1440);
  out.before = out.posts.length;
  await p.locator('.ig-top form.def button').focus();
  await p.keyboard.press('d');
  await p.waitForFunction(() => !document.querySelector('.ig-top form.def'), null, { timeout: 15000 }).catch(() => {});
  out.d = out.posts.slice(out.before).map(x => [x[0], new URLSearchParams(x[1]).get('opt')]);
}
console.log(JSON.stringify(out));
await b.close();
"""


def _seed(conn):
    """결정(기본값 있음), 리포트, 뜻 있는 기록과 뒷정리, 링크가 든 본문, 후속 이슈 — 칸마다 누를 것이 하나는 있게."""
    iid = tracker.create(conn, "키보드로 다 닿는 이슈", size="M", src=("web", "시험"),
                         body="첫 줄 https://example.com/a\n\n둘째 문단\n\n셋째 문단")
    tracker.update(conn, iid, tags="a,b", prio="normal", owner="me")
    tracker.project_create(conn, "p1", "일감 하나")      # 프로젝트가 있어야 꼬리 줄에 그 값이 선다
    tracker.create(conn, "후속 이슈", size="S", parent_id=iid, src=("web", "시험"))
    for i in range(8):
        tracker.add_log(conn, iid, f"뜻 있는 줄 {i} — https://example.com/{i}", src=("web", "시험"))
        tracker.add_log(conn, iid, f"[배포] 배포 {i}", src=("web", "시험"))
        tracker.add_log(conn, iid, f"[push] push {i}", src=("web", "시험"))
    conn.execute("INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)", (iid, "리포트", 1, "2026-11-05T00:00:00"))
    text = f"{tracker.DECISION_PREFIX} 어느 쪽으로 갈까 — 1) 가 2) 나 · 기본값: 1"
    did = issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, text, src=("web", "시험")), text)
    conn.commit()
    return iid, did


def test_keyboard_reaches_every_part_of_issue_detail(live, conn, tmp_path):  # noqa: F811
    iid, did = _seed(conn)
    js = tmp_path / "k.mjs"
    js.write_text(_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    p = subprocess.run(["node", str(js), live.base, str(iid)], capture_output=True, text=True, timeout=150,
                       env={**os.environ, "HOME": HOME})
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["errs"] == []
    for width, w in got["walk"].items():
        assert w["zones"] == ["머리", "결정", "리포트", "기록", "본문", "옆"], (width, w["zones"])
        assert w["tail"] == ["state", "size", "prio", "owner", "repo", "proj", "id-set"], (width, w["tail"])
    assert len(got["folds"]) >= 5
    assert [(f["name"], f["text"], f["got"]) for f in got["folds"] if not f["ok"]] == []
    assert got["panels"] and got["panels"] == [[k, True, False, k] for k, *_ in got["panels"]]
    assert got["foldUrl"] == f"/issues/{iid}"
    assert got["r"] == [True, "textarea", ""]
    assert got["esc"] == [False, "summary", "쓰던 글"]
    assert got["again"] == [True, "textarea", "쓰던 글"]
    assert got["moreOpen"][0] is True and got["moreShut"] == [False, True]
    assert got["l"] is True
    assert got["d"] == [[f"/decisions/{did}/answer", "1"]]
