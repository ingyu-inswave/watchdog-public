"""접힌 승인 카드를 키보드로 밟는다(이슈 #20794) — 진짜 브라우저와 진짜 콘솔 라우트로, 이슈 상세에서 잰다. Playwright·node 가 없으면 건너뛴다."""
import json
import os
import subprocess

import helpers
import settle
import tracker
from test_decpanel_js import PW, needs_browser
from test_idhead_js import HOME, live  # noqa: F401 — 콘솔을 띄우는 fixture
from test_settle_bundle import _post

pytestmark = needs_browser

_JS = r"""
import { chromium } from '__PW__';
const [url, did] = process.argv.slice(2);
const b = await chromium.launch(), p = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
const out = { errs: [], posts: 0 }, R = '#d' + did + ' ';
p.on('pageerror', e => out.errs.push(String(e)));
p.on('request', r => { if (r.method() === 'POST' && r.url().includes('/decisions/')) out.posts++; });
await p.goto(url);
await p.waitForFunction(() => document.readyState === 'complete');
await p.waitForTimeout(400);
const go = R + '[data-sf-go]', note = R + '.bund input[name=note]', act = () => p.evaluate(() => document.activeElement.name);
await p.focus(R + '[data-sfold] > summary');
await p.keyboard.press('Enter');
for (let i = 0; i < 3 && await act() !== 'b1'; i++) await p.keyboard.press('Tab');      /* 물음의 「볼 것」 링크를 지난다 */
out.first = await act();
await p.keyboard.press('ArrowDown');
out.moved = [await act(), await p.locator(R + 'input[name=b1]:checked').inputValue(), await p.locator(R + '.sf-c').innerText()];
/* 고칠 곳은 글이 있어야 나간다 — 비었으면 단추가 잠기고, 손으로 고르면 글 칸에 선다 */
const st = async () => [await p.locator(go).innerText(), await p.locator(go).isDisabled()];
await p.focus(R + 'input[name=b0]:checked');
await p.keyboard.press('ArrowDown');
out.arrow = await act();
await p.click(go, { force: true });
await p.waitForTimeout(300);
out.empty = [...await st(), out.posts];
await p.fill(note, '더 크게');
out.typed = await st();
await p.fill(note, '');
await p.fill(R + '.dfree input[name=text]', '더 크게');
out.free = [...await st(), await p.locator(note).evaluate(e => e.required)];
await p.fill(R + '.dfree input[name=text]', '');
out.wiped = await st();
await p.locator(R + 'label.rad', { hasText: '이대로 승인' }).click();
await p.locator(R + 'label.rad', { hasText: '고칠 곳을 적는다' }).click();
out.tapped = await act();
await p.focus(R + 'input[name=b0]:checked');
await p.keyboard.press('ArrowUp');
out.back = [await p.locator(go).innerText(), await p.locator(note).evaluate(e => e.required)];
await p.focus(go);
await p.keyboard.press('Enter');
await p.waitForFunction(d => !document.querySelector('#d' + d + ' .bund'), did, { timeout: 15000 }).catch(() => {});
console.log(JSON.stringify(out));
await b.close();
"""


def test_a_fork_changes_by_arrow_and_an_empty_fix_stays(live, conn, tmp_path):  # noqa: F811
    row = _post(conn)
    conn.commit()
    js = tmp_path / "f.mjs"
    js.write_text(_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    p = subprocess.run(["node", str(js), f"{live.base}/issues/{row['issue_id']}?desk=0#idec", str(row["id"])], capture_output=True, text=True,
                       timeout=120, env={**os.environ, "HOME": HOME})
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["errs"] == []
    assert got["first"] == "b1" and got["moved"] == ["b1", "1", "바꿈 1"]
    assert got["empty"] == ["고칠 곳을 적는다", True, 0] and got["wiped"] == ["고칠 곳을 적는다", True]
    assert got["typed"] == ["고칠 곳 보내기", False] and got["free"] == ["고칠 곳 보내기", False, False]
    assert got["arrow"] == "b0" and got["tapped"] == "note"
    assert got["back"] == ["승인 보내기", False] and got["posts"] == 1
    answer = tracker.get_decision(conn, row["id"])["answer"]
    assert "이대로 승인" in answer and "위에 띄운다" in answer
    assert [r[0] for r in conn.execute("SELECT pick FROM settled WHERE did=? ORDER BY q", (row["id"],))] == [2, 1, 2]
    assert settle.off_why(conn, "fork") is None
