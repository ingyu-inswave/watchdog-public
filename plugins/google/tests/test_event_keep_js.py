"""「일정 추가」 폼의 쓰던 글(이슈 #20683, web/keep.js) — 판과 시트의 폼은 열 때마다 행에서 새로 베낀 것이라 닫으면 친 글이 사라졌다.

진짜 콘솔의 `/assist` 를 브라우저로 열어 폰 시트(390)와 데스크톱 판(1280)에서 잰다. gcal 은 부르지 않는다(`assist._run` 대역).
Playwright·node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import assist  # noqa: E402
import console  # noqa: E402
import helpers  # noqa: E402
from helpers import LiveConsole  # noqa: E402
from test_decpanel_js import PW, needs_browser  # noqa: E402

_JS = r"""
import { chromium } from '__PW__';
const BASE = process.argv[2], out = {}, errs = [];
const SIZES = { desk: { viewport: { width: 1280, height: 900 } }, phone: { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } };
const b = await chromium.launch();
try {
  for (const [k, o] of Object.entries(SIZES)) {
    const r = out[k] = {}, phone = k === 'phone', p = await (await b.newContext(o)).newPage(); p.on('pageerror', (e) => errs.push(e.message));
    const BOX = phone ? '.sheet.sdet ' : '.rp-panel ', F = BOX + 'form[data-draft=event] ';
    const show = async () => { const row = p.locator('[data-key=cal-add] .rp-t').first(); await row.waitFor(); await (phone ? row.tap() : row.click()); await p.waitForSelector(F + '[name=title]'); };
    const kept = () => p.evaluate(() => { const e = window.wdKeep.get('event'); return e && e.v; });
    const raw = () => p.evaluate(() => document.querySelector('.rp-acts form[data-draft=event] [name=title]').value);
    const moves = async (act) => { await p.evaluate(() => { window.__old = 1; }); await act(); await p.waitForFunction(() => !window.__old && document.readyState === 'complete' && window.wdKeep); };
    await p.goto(BASE + '/assist'); await show(); r.lines0 = await p.locator('.kp-line').count();
    await p.fill(F + '[name=title]', '치과 예약'); await p.fill(F + '[name=time_start]', '14:30'); await p.check(F + '[name=allday]');
    if (phone) await p.goBack(); else await p.click('.rp-panel .rp-x');
    await p.waitForSelector(F + '[name=title]', { state: 'hidden' }); await p.waitForTimeout(400);
    if (!/\/assist$/.test(p.url())) r.left = p.url();
    await show(); const box = await p.locator(F + '.kp-x').boundingBox();
    /* 시트가 오르는 동안 재면 44px 이 43.99997 로 나온다 — `h` 는 반올림한다 */
    r.back = [await p.inputValue(F + '[name=title]'), await p.inputValue(F + '[name=time_start]'), await p.isChecked(F + '[name=allday]'), await p.locator(F + '.kp-line').count()];
    r.h = Math.round(box.height); r.raw = await raw(); r.kept = await kept(); r.typing = await p.evaluate(() => window.wdPopout.typing());
    /* 「비우기」는 시트를 닫지 않는다 */
    await p.click(F + '.kp-x'); await p.waitForTimeout(400); r.cleared = [await p.isVisible(F + '[name=title]'), await p.inputValue(F + '[name=title]'), await p.isChecked(F + '[name=allday]'), await kept()];
    /* 제목 없이는 보내지 않는다 */
    await p.fill(F + '[name=location]', '사무실'); r.valid = await p.evaluate((f) => document.querySelector(f).checkValidity(), F.trim());
    await p.fill(F + '[name=title]', '거절'); await moves(() => p.click(F + 'button[type=submit]')); r.refused = await kept();
    await p.goto(BASE + '/assist'); await show(); r.again = await p.inputValue(F + '[name=title]');
    await p.fill(F + '[name=title]', '받아짐'); await moves(() => p.click(F + 'button[type=submit]')); r.sent = await kept();
    await show(); r.empty = [await p.inputValue(F + '[name=title]'), await p.locator('.kp-line').count()];
    /* 비서의 메모 칸은 인박스 담기와 같은 초안이다 */
    await p.goto(BASE + '/inbox'); await p.fill('textarea[name=text]', '이어질 메모'); await p.goto(BASE + '/assist'); r.memo = await p.inputValue('textarea[name=text]');
  }
} catch (e) { out.error = String(e && e.stack || e); }
out.errs = errs; console.log(JSON.stringify(out)); await b.close();
"""


@needs_browser
def test_event_sheet_reopens_with_text(monkeypatch, tmp_path):
    made = []

    def run(argv, *a, **k):
        if "거절" in argv:
            raise RuntimeError("gcal 시간 초과")
        made.append(argv[argv.index("--title") + 1])
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(assist, "_run", run)
    monkeypatch.setattr(assist, "fetch_calendar", lambda: [])
    monkeypatch.setattr(assist, "invalidate_calendars", lambda: None)
    f = tmp_path / "t.mjs"
    f.write_text(_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as con:
        p = subprocess.run([shutil.which("node"), str(f), con.base], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert "error" not in got, got["error"]
    assert got["errs"] == []
    for k, least in (("desk", 32), ("phone", 44)):
        r = got[k]
        assert "left" not in r and r["lines0"] == 0, (k, r)
        assert r["back"] == ["치과 예약", "14:30", True, 1] and r["h"] >= least, (k, r)
        assert r["raw"] == "" and r["typing"] is False, (k, r)         # 행 속 숨은 원본에는 되살리지 않는다 — 판의 Enter 가 그것을 보낸다
        assert r["cleared"] == [True, "", False, None] and r["valid"] is False, (k, r)
        assert r["refused"] == {"title": "거절", "location": "사무실"} and r["again"] == "거절", (k, r)
        assert r["sent"] is None and r["empty"] == ["", 0] and r["memo"] == "이어질 메모", (k, r)
    assert made == ["받아짐", "받아짐"]


@needs_browser
def test_calendar_issue_title_stays_until_it_is_taken(monkeypatch, tmp_path):
    """달력 빈 칸의 이슈 제목 — 떠났다 와도 서고, 거절이면 남고, 받아지면 없다."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(assist, "invalidate_calendars", lambda: None)
    js = r"""
import { chromium } from '__PW__';
const BASE = process.argv[2], out = {}, errs = [], b = await chromium.launch(), T = '#ci-title';
try {
  const p = await b.newPage(); p.on('pageerror', (e) => errs.push(e.message)); p.on('dialog', (d) => d.accept());
  const kept = () => p.evaluate(() => { const e = window.wdKeep.get('cal-issue'); return e && e.v; });
  const show = async () => { await p.goto(BASE + '/calendar?view=month'); await p.evaluate(() => { const c = document.querySelector('[data-cell]'); c.scrollIntoView({ block: 'center' }); c.click(); }); await p.waitForSelector(T, { state: 'visible' }); };
  const say = (status) => p.route('**/calendar/issue/new', (r) => r.fulfill({ status, body: '답' }));
  await show(); await p.fill(T, '달력 이슈'); await show(); out.back = [await p.inputValue(T), await p.locator('#ci-pop .kp-line').count()];
  await say(400); await p.click('#ci-save'); await p.waitForTimeout(300); out.refused = await kept(); await p.unroute('**/calendar/issue/new');
  /* 로그인이 풀렸다 — 로그인 화면으로 돌려보낸 답도 200 이다 */
  await p.evaluate(() => { window.__fetch = window.fetch; window.fetch = (u, o) => (o && o.method === 'POST' ? Promise.resolve({ ok: true, status: 200, redirected: true, url: location.origin + '/login?next=x', text: () => Promise.resolve('<h1>로그인</h1>') }) : window.__fetch(u, o)); });
  await p.evaluate(() => { window.__old = 1; }); await p.click('#ci-save'); await p.waitForTimeout(500); out.login = [await kept(), await p.evaluate(() => window.__old === 1)];
  await p.evaluate(() => { window.fetch = window.__fetch; });
  await say(200); await Promise.all([p.waitForNavigation(), p.click('#ci-save')]); out.taken = await kept();
} catch (e) { out.error = String(e && e.stack || e); }
out.errs = errs; console.log(JSON.stringify(out)); await b.close();
"""
    f = tmp_path / "t.mjs"
    f.write_text(js.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    with LiveConsole() as con:
        p = subprocess.run([shutil.which("node"), str(f), con.base], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout.strip().splitlines()[-1]) == {"back": ["달력 이슈", 1], "refused": "달력 이슈", "login": ["달력 이슈", True], "taken": None, "errs": []}
