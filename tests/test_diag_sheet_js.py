"""지금 화면 멈춤 행의 진단 판(이슈 #20018 판 3 작업 4) — 누를 때 조각을 받아 데스크톱 오른쪽 판과 폰 시트에 싣는다(web/rowpanel.js 의 `late*`,
web/now.js, web/diag.js). 서버가 그린 행과 조각을 진짜 브라우저에 싣고 답만 흉내 낸다.

브라우저 장면은 Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길)."""
import json
import subprocess

import pytest

import next_action as na
import next_view as nv
import now_list
import tracker
import ui
from test_decpanel_js import PW, needs_browser
from test_diag_view import snap  # noqa: F401
from test_diagnose import _issue, _merge, _pans, _quiet  # noqa: F401
from test_next_view import conn  # noqa: F401

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const out = {};
const undo = { undo: '1', state: 'doing', tags: '', rank: '', closed: '77' };
async function open(phone) {
  const ctx = await b.newContext(phone ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } : { viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  const s = { posts: [], navs: [], slow: {}, fail: false, rows: ['close', 'merged', 'ended'], diag: { ...A.diag }, list: 0 };
  s.todo = () => `<div class="nw-todo" data-src="/now/next"><span class="nw-cnt">${s.rows.length}</span><section>${s.rows.map((k) => A.row[k]).join('')}</section></div>`;
  await ctx.route('**/*', async (route) => {
    const r = route.request(), u = new URL(r.url()), m = u.pathname.match(/^\/issues\/(\d+)\/(\w+)$/);
    if (r.method() === 'POST') {
      const f = Object.fromEntries(new URLSearchParams(r.postData() || ''));
      s.posts.push([u.pathname, f]);
      if (!f.fmt) return route.fulfill({ status: 200, contentType: 'text/html', body: 'x' });
      const j = f.undo ? { ok: true, said: '닫기를 취소했다 — 진행으로 돌아갔다', undo: null } : { ok: true, said: f.end + '로 닫았다', undo };
      s.rows = f.undo ? ['close', 'merged', 'ended'] : s.rows.filter((k) => String(A.id[k]) !== m[1]);
      s.diag[m[1]] = f.undo ? A.diag[m[1]] : A.done[m[1]];
      return route.fulfill({ status: 200, contentType: 'text/html', body: JSON.stringify(j) });
    }
    if (m && m[2] === 'diag') {
      if (s.fail) return route.fulfill({ status: 500, contentType: 'text/html', body: '<p class="dgn-fail">진단을 읽지 못했다 — X</p>' });
      const h = s.diag[m[1]];
      if (s.slow[m[1]]) await new Promise((k) => setTimeout(k, s.slow[m[1]]));
      return route.fulfill({ status: 200, contentType: 'text/html', body: h }).catch(() => {});
    }
    if (u.pathname === '/now/next') { s.list++; return route.fulfill({ status: 200, contentType: 'text/html', body: s.todo() }); }
    if (r.isNavigationRequest()) s.navs.push(u.pathname);
    return route.fulfill({ status: 200, contentType: 'text/html', body:
      `<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width"><style>${A.css}</style><body><div class="nw-pg" data-own-ptr>${s.todo()}</div><nav></nav><aside class=drawer></aside><div class=sheetscrim></div><div class=sheet></div>`
      + A.js.map((x) => `<script>${x}</script>`).join('') });
  });
  await page.goto('http://t/');
  const box = phone ? '.sheet.on' : '.rp-panel', row = (k) => page.locator(`.nw-todo .rp-row[data-iid="${A.id[k]}"]`);
  return { ctx, page, s, box, row,
    hit: (k) => (phone ? row(k).tap() : row(k).click()),
    ready: (k) => page.waitForSelector(`${box} .dgn[data-dg="${A.id[k]}"]`),
    /* 폰은 시트가 다 올라온 뒤 × 를 누른다 — 올라오는 중(0.3초 곡선)에 누르면 손가락은 × 에, 뒤따르는 클릭은 그새 움직인 머리에 떨어져
       시트가 안 닫히고 다음 행을 가린다(이슈 #20086, 느린 기계 재현) */
    shut: async () => { if (phone) { await page.waitForFunction(() => !document.querySelector('.sheet').getAnimations().length); await page.tap('.sclose'); }
      else await page.keyboard.press('Escape'); await page.waitForTimeout(420); },
    st: () => page.evaluate((sel) => { const x = document.querySelector(sel), q = (a) => x.querySelector(a), vis = (e) => !!e && e.getClientRects().length > 0;
      const f = q('.dg-foot'), t = q('.sd-m,.rp-ptail'), h = q('.shandle');
      return { first: (q('.dg-f') || {}).textContent || '', foot: vis(f) ? [...f.querySelectorAll('button')].map((e) => e.textContent.replace(/^\w+ /, '').trim()) : [],
        at: f ? !!f.closest('.rp-pfoot,.sd-foot') : null, lines: [...x.querySelectorAll('.sd-line,.rp-line')].filter(vis).map((e) => e.textContent.replace(/^\w+ /, '').trim()),
        undo: !!q('[data-dg-undo]'), note: (q('.dg-note .t') || {}).textContent || '', tail: vis(t) && !t.classList.contains('rp-dup') ? t.textContent : '',
        roots: document.querySelectorAll('[data-dg]').length, wide: document.documentElement.scrollWidth - innerWidth, hdl: h ? h.offsetHeight : null }; }, box) };
}
for (const ph of [false, true]) {
  const o = out[ph ? 'phone' : 'desk'] = {}, x = await open(ph), { page, s } = x;
  o.before = s.posts.length;
  await x.hit('close'); await x.ready('close'); o.close = await x.st();
  /* 바닥 단추는 내용이 굴러도 제자리다 */
  o.stick = await page.evaluate((sel) => { const b = document.querySelector(sel), f = b.querySelector('.dg-foot'), y = () => Math.round(f.getBoundingClientRect().bottom);
    b.style.height = '400px'; b.style.bottom = 'auto'; const a = y(); b.scrollTop = 120; const c = y(); const went = b.scrollTop; b.style.height = b.style.bottom = ''; b.scrollTop = 0; return [a === c, went > 0]; }, x.box);
  /* 닫기 → 행은 빠지고 판은 남는다 → 취소 */
  if (ph) await page.tap(x.box + ' [data-dg-go]'); else await page.keyboard.press('Enter');
  await page.waitForSelector(x.box + ' [data-dg-undo]'); await x.row('close').waitFor({ state: 'detached' });
  await page.waitForFunction((b) => /끝났다/.test(document.querySelector(b + ' .dg-f').textContent), x.box);
  o.closed = await x.st(); o.cnt = await page.textContent('.nw-cnt');
  await (ph ? page.tap(x.box + ' [data-dg-undo]') : page.click(x.box + ' [data-dg-undo]'));
  await x.row('close').waitFor({ state: 'visible' }); await page.waitForSelector(x.box + ' [data-dg-go]'); await page.waitForTimeout(150); o.undone = await x.st();
  await x.shut(); o.left = await page.evaluate(() => document.querySelectorAll('[data-dg],.dg-foot,[id^=dgc-]').length);
  /* 다시 열면 앞의 알림이 없다 */
  await x.hit('close'); await x.ready('close'); o.reopen = (await x.st()).note; await x.shut();
  /* 고르기 전에는 안 닫힌다 */
  s.posts.length = 0; await x.hit('merged'); await x.ready('merged'); o.merged = await x.st();
  o.locked = await page.evaluate(() => document.querySelector('[data-dg-go]').disabled);
  if (!ph) { await page.keyboard.press('Enter'); await page.keyboard.press('Enter'); await page.waitForTimeout(100);
    o.enter = [s.posts.length, await page.evaluate(() => document.activeElement.name + ':' + document.activeElement.checked)]; }
  await x.shut();
  /* 늦게 온 앞 행의 진단 */
  s.slow[A.id.close] = 400; await x.hit('close'); if (ph) { await page.waitForTimeout(350); await x.shut(); }
  await x.hit('ended'); await x.ready('ended'); await page.waitForTimeout(600); o.race = await x.st(); await x.shut();
  await x.hit('close'); await page.waitForTimeout(350); await x.shut(); await page.waitForTimeout(300); o.midway = await page.evaluate(() => document.querySelectorAll('[data-dg],.dg-foot').length);
  s.slow = {};
  /* 다른 곳에서 빠진 행 */
  await x.hit('ended'); await x.ready('ended'); s.rows = ['close', 'merged']; s.diag[A.id.ended] = A.done[A.id.ended];
  await page.evaluate(() => window.nxRefetch(document.querySelector('.nw-todo')));
  await page.waitForFunction((b) => /끝났다/.test(document.querySelector(b + ' .dg-f').textContent), x.box); o.elsewhere = await x.st();
  await x.shut();
  /* 못 읽으면 다시 받기 */
  s.fail = true; await x.hit('close'); await page.waitForSelector(x.box + ' [data-rp-again]'); o.fail = await page.textContent(x.box + ' .dgn-fail');
  s.fail = false; await (ph ? page.tap('[data-rp-again]') : page.click('[data-rp-again]')); await x.ready('close'); o.retried = (await x.st()).foot;
  /* 답이 오기 전에 닫으면 알림으로 말한다 · 보류로는 행의 단추를 누른다 */
  await x.shut(); o.navs = s.navs.length; s.posts.length = 0; await x.hit('close'); await x.ready('close');
  await (ph ? page.tap(x.box + ' .sd-line >> text=보류로') : page.click(x.box + ' .rp-line >> text=보류로')); await page.waitForTimeout(400); o.hold = s.posts[0];
  await x.ctx.close();
}
console.log(JSON.stringify(out));
await b.close();
"""


@pytest.fixture
def args(conn):  # noqa: F811
    ids = {"close": _issue(conn, state="doing", body=_pans("끝남 08ee24e271"), rounds=1),
           "merged": _issue(conn, state="open", rounds=1, age_h=30), "ended": _issue(conn, state="doing", rounds=2)}
    _merge(conn, ids["merged"], "merged", age_h=20)
    turn = {"close": {"kind": "close", "code": "", "word": "닫을 차례", "short": "1판 모두 끝남", "tag": "", "at": ""},
            "merged": {"kind": "broken", "code": "B2", "word": "닫을지 정할 차례", "short": "머지됨 10-10", "tag": "", "at": ""}}

    def row(k):
        r = {"iid": ids[k], "title": k, "now": "stall", "stall": "next", "bg8": "b0000001", "stall_min": 5, "stall_src": "round",
             "turn": turn.get(k), "ran": 2 if k == "ended" else 0, "issue": {"state": tracker.get(conn, ids[k])["state"]}}
        d = na.decide([na.stall_hit(r)])
        return now_list.row_html(dict(d, iid=ids[k]), {"chains": {}}, token="T")

    def diag():
        return {str(i): nv.render_diag_for(conn, i, token="T", registry=((), "")) for i in ids.values()}

    a = {"css": ui.CSS, "id": ids, "row": {k: row(k) for k in ids}, "diag": diag(),
         "js": [str(x) for x in (ui.SHEET_JS, ui.NOW_JS, ui.SWIPE_JS, ui.ROWPANEL_JS, ui.NEXT_JS, ui.DIAG_JS)]}
    for i in ids.values():
        tracker.update(conn, i, state="done", end_kind="완료")
    a["done"] = diag()
    return a


@needs_browser
def test_diagnosis_panel_and_sheet_in_a_real_browser(args, tmp_path):
    (tmp_path / "p.json").write_text(json.dumps(args), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    rows = ["보관", "보류로", "이슈 열기"]
    for where, g in got.items():
        c = g["close"]
        assert (c["foot"], c["at"], c["lines"], c["wide"]) == (["완료로 닫기"], True, rows, 0), where
        assert "닫을 차례" in c["tail"] and g["stick"] == [True, True], where
        # 시트 손잡이는 긴 진단이 실려도 26px 그대로다 — 눌리면 × 가 22px 뛰어 막 누른 탭이 아래 줄에 떨어진다(이슈 #20086)
        assert c["hdl"] == (26 if where == "phone" else None), (where, c["hdl"])
        x = g["closed"]
        assert x["undo"] and x["note"] == "완료로 닫았다" and (x["foot"], x["lines"], x["tail"]) == ([], ["이슈 열기"], ""), (where, x)
        assert g["cnt"] == "2", where
        u = g["undone"]
        assert not u["undo"] and u["note"].startswith("닫기를 취소했다") and (u["foot"], u["lines"]) == (["완료로 닫기"], rows), (where, u)
        assert (g["left"], g["reopen"], g["midway"]) == (0, "", 0), where
        assert g["merged"]["foot"] == ["닫기", "다시 띄우기"] and g["locked"], where
        r = g["race"]
        assert (r["first"], r["foot"], r["roots"]) == ("띄울 차례 · 2회차 끝남", ["다시 띄우기"], 1), (where, r)
        assert r["tail"] == "", where                      # 꼬리가 결론과 같은 말이면 한 번만
        assert g["elsewhere"]["lines"] == ["이슈 열기"] and not g["elsewhere"]["foot"], where
        assert "진단을 읽지 못했다" in g["fail"] and g["retried"] == ["완료로 닫기"], where
        path, f = g["hold"]
        assert path.endswith("/state") and (f["state"], f["was"], f["back"]) == ("hold", "doing", "/"), where
        assert g["navs"] == 1, where                       # 닫기·취소·다시 받기는 쪽을 옮기지 않는다
    assert got["desk"]["enter"] == [0, "end:false"]


def test_diagnosis_is_fetched_on_press_not_while_drawing_the_list(args, conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(nv, "render_diag_for", lambda *a, **k: pytest.fail("목록을 그리며 진단했다"))
    for h in args["row"].values():
        assert h.count("data-rp-src=") == 1 and "data-dg=" not in h
