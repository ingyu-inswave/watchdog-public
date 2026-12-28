"""보낸 답의 10초를 셸이 이어 센다(이슈 #20683, `web/hold.js`) — 진짜 콘솔을 폰 단계 껍데기와 데스크톱 셸로 열어 잰다.

답은 정확히 한 번 나가야 한다: 여기 시험은 모두 결정에 가는 POST 수를 센다. Playwright·node 가 없으면 건너뛴다."""
import json
import math
import os
import shutil
import subprocess
import threading
import time

import pytest

import desk
import tracker
import ui
from test_decision_draft_js import _TAIL, _TWO, _park, _seed, con  # noqa: F401  (con 은 픽스처)
from test_decpanel_js import PW, needs_browser

pytestmark = needs_browser

ONE = "순서 — 1) 먼저 2) 나중"
TWO = "자리 — 1) 위 2) 아래"

_HEAD = r"""
import { chromium } from '__PW__/index.mjs';
const P = JSON.parse(process.argv[2]), BASE = P.base, IID = P.iid, D = P.ids, W = P.shell, out = {}, errs = [];
const b = await chromium.launch(), posts = [];
const ctx = await b.newContext(W === 'phone' ? { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true } : { viewport: { width: 1280, height: 900 }, extraHTTPHeaders: { 'sec-ch-ua-mobile': '?0' } });
ctx.on('request', (r) => { if (r.method() === 'POST' && /\/decisions\//.test(r.url())) posts.push([r.resourceType(), r.url().replace(BASE, ''), r.postData()]); });
const sleep = (n) => new Promise((r) => setTimeout(r, n)), KEY = 'talk:dc:' + IID;
const TALK = `/issues/${IID}/talk`;
/* 셸로 연다. raw 면 셸 없는 창 */
async function open(path, raw) {
  const p = await ctx.newPage(); p.on('pageerror', (e) => errs.push(e.message));
  await p.goto(BASE + (raw ? path.replace(/(#|$)/, '?chrome=0$1') : path.replace(/(#|$)/, (W === 'phone' ? '?stage=1' : '?desk=1') + '$1')));
  if (!raw) await p.waitForFunction(() => window.wdHold);
  return p;
}
/* 그 주소의 칸 문서 */
async function slot(p, re, sel) {
  for (let i = 0; i < 100; i++) {
    for (const f of p.frames()) if (f !== p.mainFrame() && re.test(f.url()) && await f.evaluate((s) => document.visibilityState === 'visible' && (!s || !!document.querySelector(s)), sel).catch(() => false)) return f;
    await sleep(100);
  }
  throw new Error('칸이 없다 ' + re + ' ' + p.frames().map((f) => f.url()));
}
const talk = (p) => slot(p, /\/talk/, '#deccard:not([hidden])');
const go = (p, path) => W === 'phone' ? p.evaluate((u) => wdStageShell.over(u), BASE + path) : p.evaluate((u) => { wdDesk.open(u, 'menu'); }, path);
/* 한 결정에 답하고 「보내기」 — 결정이 여럿이면 다 고르고 「보낼 답」에서 */
async function answer(f, v = 1) {
  await f.locator(`#deccard input[name="d${D[0]}_opt"][value="${v}"]`).evaluate((x) => x.click());
  await sleep(700); await f.locator('#deccard [data-dc-go]').first().click();
  await f.waitForSelector('.dc-out [data-dc-undo]');
}
const bar = (p) => p.evaluate(() => { const x = document.querySelector('.wd-hold'); return x && !x.hidden ? x.innerText.replace(/\s+/g, ' ').trim() : ''; });
const barOn = (p) => p.waitForSelector('.wd-hold:not([hidden]) .h-line');
const draft = (p) => p.evaluate((k) => JSON.parse(localStorage.getItem(k) || 'null'), KEY);
/* 결정이 여럿인 카드에서 하나만 골라 보낸다 — 줄이 하나 는다 */
async function one(f, did, v) {
  const n = await f.locator('.dc-out').count(), r = f.locator(`#deccard input[name="d${did}_opt"][value="${v}"]`);
  const see = () => r.evaluate((x) => x.closest('.dc-opt').checkVisibility({ visibilityProperty: true }) && !x.disabled);
  await sleep(600);
  for (let i = 0; i < 8 && !await see(); i++) { await f.evaluate((i) => { const b = [...document.querySelectorAll(`#deccard [data-dc-pg="${i < 4 ? -1 : 1}"]`)].filter((x) => x.checkVisibility({ visibilityProperty: true }) && !x.disabled)[0] || document.querySelector('a.tk-dec'); b.click(); }, i); await sleep(300); }
  await r.evaluate((x) => x.click()); await sleep(900);
  /* 여럿이 남았으면 「보낼 답」에서, 하나만 남았으면 그 장에서 바로 나간다 */
  const tap = (l) => f.evaluate((l) => { for (const s of l) for (const b of document.querySelectorAll(s)) if (b.checkVisibility({ visibilityProperty: true }) && !b.disabled) { b.click(); return s; } return ''; }, l), S = '[data-dc-sendall]';
  if (await tap(['[data-dc-sum]'])) await sleep(700);
  await tap([S, '#deccard [data-dc-go]']); await sleep(200);
  const k = await f.locator('.dc-out').count(); if (k !== n + 1) { throw new Error('안 보내졌다 ' + did + ' ' + n + '>' + k); }
}
const rows = (f) => f.evaluate(() => [...document.querySelectorAll('.dc-out')].map((x) => x.innerText.replace(/\s+/g, ' ').trim()));
/* 결정마다 몇 번 나갔나 */
const sent = () => { const n = {}; for (const x of posts) { const m = /decisions\/(\d+)\/answer$/.exec(x[1]); for (const v of m ? [m[1]] : new URLSearchParams(x[2]).getAll('d')) n[v.split(':')[0]] = (n[v.split(':')[0]] || 0) + 1; } return n; };
/* 셸 줄이 덮는 것 — 보이는 칸, 셸의 ＋. 줄이 화면 안에 있고 맨 위에 있나도 본다 */
const cover = (p) => p.evaluate(() => {
  const r = document.querySelector('.wd-hold').getBoundingClientRect(), hit = [];
  for (const x of document.querySelectorAll('iframe,.fab,nav,footer.sb')) { const q = x.getBoundingClientRect(); if (x.checkVisibility({ visibilityProperty: true }) && q.width && q.height && q.left < r.right - 1 && q.right > r.left + 1 && q.top < r.bottom - 1 && q.bottom > r.top + 1) hit.push(x.tagName + '.' + x.className + ' ' + [q.top, q.bottom, r.top, r.bottom].map(Math.round)); }
  if (!document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2).closest('.wd-hold')) hit.push('줄이 가려졌다');
  if (r.bottom > innerHeight + 1 || r.height < 32) hit.push('줄이 화면 밖이다');
  return hit; });
/* 칸 안의 그것이 줄 위에 다 보이나 */
const above = (p, f, sel) => p.evaluate(() => document.querySelector('.wd-hold').getBoundingClientRect().top).then((t) => f.evaluate(([s, t]) => {
  const x = [...document.querySelectorAll(s)].filter((e) => e.checkVisibility({ visibilityProperty: true }))[0]; if (!x) return '없다 ' + s;
  let y = x.getBoundingClientRect().bottom, w = window; while (w !== w.top) { y += w.frameElement.getBoundingClientRect().top; w = w.parent; } return y <= t + 1 ? '' : s + ' ' + y + '>' + t; }, [sel, t]));
const picks = (f) => f.evaluate(() => [...document.querySelectorAll('#deccard input:checked')].map((x) => x.value));
try {
"""


def _drive(tmp_path, con, iid, ids, js, shell):  # noqa: F811
    f = tmp_path / "t.mjs"
    f.write_text((_HEAD + js + "\nout.posts = posts;" + _TAIL).replace("__PW__", PW), encoding="utf-8")
    p = subprocess.run([shutil.which("node"), str(f), json.dumps({"base": con.base, "iid": iid, "ids": ids, "shell": shell})], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert "error" not in got, got["error"]
    assert got.pop("errs") == []
    return got


def _state(did):
    c = tracker.connect()
    try:
        return tuple(c.execute("SELECT state, answer_opt FROM issue_decision WHERE id=?", (did,)).fetchone())
    finally:
        c.close()


@pytest.fixture(autouse=True)
def shell_on(request):
    """루트 conftest 는 데스크톱 셸을 꺼 둔다 — 여기서는 켠다. solo 는 한 화면씩 여는 꼴이라 화면을 옮기면 칸 문서가 바뀐다."""
    desk.PLAIN = False
    ui.set_desk_window("single" if "solo" in request.node.name else "tabs")


both = pytest.mark.parametrize("shell", ["phone", "desk", "solo"])


@both
def test_undo_follows_to_other_tab(con, tmp_path, shell):  # noqa: F811
    """다른 화면으로 가면 답은 안 나가고 셸 아래 줄이 남은 초를 이어 센다. 되돌리면 끝내 안 나가고 고른 것이 카드에 남는다."""
    iid, ids = _seed(ONE)
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await answer(f, 1);
      await sleep(1500); await go(p, '/inbox'); await barOn(p);
      out.bar = await bar(p); out.n0 = posts.length;
      out.box = await p.evaluate(() => { const r = (s) => document.querySelector(s).getBoundingClientRect(), u = r('.wd-hold button'), l = r('.wd-hold .h-line'), n = r(__BELOW__); return { h: u.height, gap: n.top - l.bottom, over: l.right <= innerWidth && l.left >= 0 }; });
      if (__SHOT__) await p.screenshot({ path: __SHOT__ + W + '.png' });
      const s = await slot(p, /\/inbox/); await sleep(300);
      out.fab = await s.evaluate(() => { const x = document.querySelector('label.fab,.fab'); if (!x || !x.offsetParent && getComputedStyle(x).position !== 'fixed') return null; const r = x.getBoundingClientRect(), h = frameElement.getBoundingClientRect(); return r.height ? r.bottom + h.top : null; });
      out.line = await p.evaluate(() => document.querySelector('.wd-hold').getBoundingClientRect().top);
      await p.click('.wd-hold [data-hold=undo]'); out.after = await bar(p);
      await sleep(11000); out.n1 = posts.length; out.draft = await draft(p);
      await go(p, TALK + '#dec-' + D[0]); out.picks = await picks(await talk(p));
    """.replace("__BELOW__", "document.body.classList.contains('desk') ? 'footer.sb' : 'body > nav:not(.sg-faces)'")
       .replace("__SHOT__", json.dumps(os.environ.get("HOLD_SHOT", ""))), shell)
    left = int(got["bar"].split(" — ")[1].split("초")[0])
    assert got["bar"].startswith(f"{iid}.1 에 답했다 — ") and "초 뒤 보냄" in got["bar"] and "되돌리기" in got["bar"] and 4 <= left <= 9, got
    assert got["n0"] == got["n1"] == 0 and got["after"] == "" and _state(ids[0])[0] == "open", got
    assert got["draft"][str(ids[0])]["sel"] == {"opt": "1"} and got["picks"] == ["1"], got
    assert got["box"]["h"] >= (44 if shell == "phone" else 32) and got["box"]["gap"] >= 0 and got["box"]["over"], got
    if shell == "phone" and got["fab"] is not None:
        assert got["fab"] <= got["line"] + 1, got


@both
def test_sent_after_ten_seconds(con, tmp_path, shell):  # noqa: F811
    """칸이 걷힌 채 두어도 한 번 나가고, 받아지면 셸이 초안을 지운다."""
    iid, ids = _seed(ONE)
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await answer(f, 2);
      const t0 = Date.now(); await go(p, '/inbox'); await barOn(p);
      out.dead = await p.evaluate(() => { let n = 0; for (const x of document.querySelectorAll('iframe')) if (/\/talk/.test(x.contentWindow.location.pathname)) { x.remove(); n++; } return n; });
      out.mid = !!(await draft(p));
      for (let i = 0; i < 150 && !posts.length; i++) await sleep(100);
      out.took = Date.now() - t0; await sleep(1500); out.draft = await draft(p); out.bar = await bar(p); await sleep(2000);
    """, shell)
    assert got["dead"] >= 1 and got["mid"] and len(got["posts"]) == 1 and 8000 < got["took"] < 11500, got
    assert got["draft"] is None and got["bar"] == "" and _state(ids[0]) == ("answered", 2), got


@both
def test_frame_dropped_while_showing_hands_over(con, tmp_path, shell):  # noqa: F811
    """가려진 적 없이 칸이 걷혀도(뒤로, 새 문서로 바뀜) 답이 셸로 넘어간다 — 두 번도 영 번도 아니다."""
    iid, ids = _seed(ONE)
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await answer(f, 1);
      await p.evaluate(() => { for (const x of document.querySelectorAll('iframe')) if (/\/talk/.test(x.contentWindow.location.pathname)) x.remove(); });
      out.bar = await bar(p); out.n0 = posts.length; await sleep(11500);
    """, shell)
    assert "에 답했다" in got["bar"] and got["n0"] == 0 and len(got["posts"]) == 1 and _state(ids[0]) == ("answered", 1), got


@both
def test_back_to_card_takes_over(con, tmp_path, shell):  # noqa: F811
    """유예 중에 돌아오면 카드 위 줄이 남은 초를 잇고 셸 줄은 걷힌다. 칸이 새로 실려도 같다."""
    iid, ids = _seed(ONE)
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await answer(f, 1); const t0 = Date.now();
      await go(p, '/inbox'); await barOn(p); await go(p, TALK);
      let g = await slot(p, /\/talk/, '.dc-out [data-dc-undo]'); out.bar = await bar(p); out.row = await g.evaluate(() => document.querySelector('.dc-outs').innerText); out.at = Date.now() - t0;
      await go(p, '/inbox'); await barOn(p); await sleep(1200);
      await p.evaluate(() => { for (const x of document.querySelectorAll('iframe')) if (/\/talk/.test(x.contentWindow.location.pathname)) x.contentWindow.location.reload(); });
      await sleep(1200); await go(p, TALK);
      g = await slot(p, /\/talk/, '.dc-out [data-dc-undo]'); [out.fresh, out.at2] = await g.evaluate(() => [document.querySelector('.dc-left-s').textContent, Date.now()]); out.at2 -= t0; out.bar2 = await bar(p); out.n0 = posts.length;
      for (let i = 0; i < 150 && !posts.length; i++) await sleep(100);
      out.took = Date.now() - t0; await sleep(4000); out.draft = await draft(p);
    """, shell)
    assert got["bar"] == "" == got["bar2"] and "초 뒤 보냄" in got["row"] and got["n0"] == 0, got
    # 화면의 초는 0.25초마다 바뀌고 기계가 바쁘면 더 늦다 — 0.75초를 봐준다. 새로 10초를 센 줄이면 그래도 넘는다
    assert got["at2"] > 1750 and int(got["fresh"]) <= math.ceil(10.75 - got["at2"] / 1000) and 9000 < got["took"] < 12500, got
    assert len(got["posts"]) == 1 and got["draft"] is None and _state(ids[0]) == ("answered", 1), got


@both
def test_leaving_console_sends_now(con, tmp_path, shell):  # noqa: F811
    """셸 문서가 떠나면 바로 한 번 나간다 — 셸이 들고 있을 때도, 카드가 세고 있을 때도."""
    iid, ids = _seed(ONE)
    jid, jds = _seed(TWO)
    js = r"""
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await answer(f, 1);
      if (__GO__) { await go(p, '/inbox'); await barOn(p); }
      await p.goto('about:blank'); await sleep(1500);
    """
    a = _drive(tmp_path, con, iid, ids, js.replace("__GO__", "true"), shell)
    z = _drive(tmp_path, con, jid, jds, js.replace("__GO__", "false"), shell)
    assert len(a["posts"]) == 1 and a["posts"][0][0] == "ping" and _state(ids[0]) == ("answered", 1), a
    assert len(z["posts"]) == 1 and _state(jds[0]) == ("answered", 1), z


@both
def test_failed_send_keeps_pick(con, tmp_path, shell):  # noqa: F811
    """서버가 거절하면 셸 줄이 말하고, 고른 것은 초안에 남고, 링크가 그 이슈를 연다."""
    iid, ids = _seed(ONE)
    got = _drive(tmp_path, con, iid, ids, r"""
      await ctx.route('**/decisions/answers', (r) => r.fulfill({ status: 500, contentType: 'application/json', body: '{"error":"고장"}' }));
      await ctx.route('**/decisions/accept-proposals', (r) => r.fulfill({ status: 500, contentType: 'application/json', body: '{"error":"고장"}' }));
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await answer(f, 1); await go(p, '/inbox');
      await p.waitForSelector('.wd-hold .bad', { timeout: 15000 }); out.bar = await bar(p); out.draft = await draft(p);
      out.href = await p.getAttribute('.wd-hold .bad a', 'href'); await p.click('.wd-hold .bad a'); const g = await talk(p); out.picks = await picks(g); out.bar2 = await bar(p); out.top = p.url();
    """, shell)
    assert "못 보냈다 — 고른 것은 카드에 남아 있다" in got["bar"] and got["href"] == f"/issues/{iid}/talk#dec-{ids[0]}", got
    assert got["draft"][str(ids[0])]["sel"] == {"opt": "1"} and got["picks"] == ["1"] and got["bar2"] == "", got
    assert len(got["posts"]) == 1 and _state(ids[0])[0] == "open", got


def test_popout_sends_now(con, tmp_path):  # noqa: F811
    """셸 없는 창은 지금처럼 떠날 때 바로 보낸다."""
    iid, ids = _seed(ONE)
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await open(TALK + '#dec-' + D[0], true); out.shell = await p.evaluate(() => !!window.wdHold || window.parent !== window);
      await p.waitForSelector('#deccard:not([hidden])'); await answer(p.mainFrame(), 1); await p.goto(BASE + '/inbox?chrome=0'); await sleep(1500);
    """, "desk")
    assert got["shell"] is False and len(got["posts"]) == 1 and _state(ids[0]) == ("answered", 1), got


@both
def test_other_actions_unchanged(con, tmp_path, shell):  # noqa: F811
    """결정이 아닌 유예(이슈 완료 등)는 떠날 때 지금처럼 바로 나간다 — 셸이 맡지 않는다."""
    iid, ids = _seed(ONE)
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await open('/issues'), f = await slot(p, /\/issues/), seen = []; await f.waitForFunction(() => window.esqSwipe);
      ctx.on('request', (r) => { if (/\/zz-other/.test(r.url())) seen.push(r.resourceType()); });
      await f.evaluate(() => { const x = document.createElement('form'); x.method = 'post'; x.action = '/zz-other'; document.body.appendChild(x); esqSwipe.defer(x, { text: '완료 — {s}초' }); });
      await go(p, '/inbox'); await sleep(1500); out.seen = seen; out.bar = await bar(p);
    """, shell)
    assert got["seen"] == ["ping"] and got["bar"] == "" and got["posts"] == [], got


@both
def test_row_panel_hands_over_and_looks_going_out(con, tmp_path, shell):  # noqa: F811
    """행 판에서 보낸 답도 셸이 맡는다. 그동안 판은 잠기고, 셸에서 되돌리면 다시 답할 수 있다."""
    iid, ids = _seed(ONE)
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await open(TALK), f = await talk(p).catch(() => slot(p, /\/talk/)); await p.close();
      const q = await open('/issues'), s = await slot(q, /\/issues/, 'form.dp');
      await s.evaluate((d) => { const x = document.querySelector(`form.dp input[name="d${d}_opt"][value="1"]`) || document.querySelector('form.dp input[type=radio][value="1"]'); x.click(); }, D[0]);
      await s.evaluate(() => document.querySelector('[data-dp-go]').click()); await sleep(300); out.pend = await s.evaluate(() => esqSwipe.pending());
      await go(q, '/inbox'); await barOn(q); out.bar = await bar(q); out.n0 = posts.length;
      out.held = await s.evaluate(() => { const g = document.querySelector('[data-dp-go]'); return [g.textContent, g.disabled, document.querySelector('form.dp').inert]; });
      await q.click('.wd-hold [data-hold=undo]'); out.free = await s.evaluate(() => { const g = document.querySelector('[data-dp-go]'); return [g.disabled, document.querySelector('form.dp').inert]; });
      await sleep(10500);
    """, shell)
    assert got["pend"] and got["bar"].startswith(f"{iid}.1 에 답했다 — ") and got["held"] == ["곧 보냄", True, True] and got["free"] == [False, False], got
    assert got["n0"] == 0 and got["posts"] == [] and _state(ids[0])[0] == "open", got


def test_decisions_page_bulk_hands_over(con, tmp_path):  # noqa: F811
    """이슈 정보의 「제안대로 n건 보내기」도 셸이 맡고, 되돌리면 그 줄이 처음으로 돌아간다."""
    iid, ids = _seed(ONE)
    c = tracker.connect()
    try:
        for t in ("하나", "둘"):
            tracker.add_decision(c, iid, title=t, body="b", options=["가", "나"], default_opt=1)
        c.commit()
    finally:
        c.close()
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await open('/issues/' + IID), f = await slot(p, /\/issues\/\d+/, '.dz'); out.bulk = await f.locator('form.bulkf').count();
      if (out.bulk) {
        await f.locator('form.bulkf button[type=submit]').first().click(); await sleep(300); await go(p, '/inbox'); await barOn(p); out.bar = await bar(p); out.n0 = posts.length;
        await p.click('.wd-hold [data-hold=undo]'); out.back = await f.evaluate(() => [document.querySelector('form.bulkf').hidden, document.querySelectorAll('.pendbar,.dz-toast,.drow.pend').length]);
        await sleep(10500); }
    """, "desk")
    assert got["bulk"], got
    assert "에 답했다" in got["bar"] and got["n0"] == 0 and got["back"] == [False, 0] and got["posts"] == [], got


def test_decisions_page_sends_once_without_and_with_a_shell(con, tmp_path):  # noqa: F811
    """이슈 정보의 일괄 답 — 셸이 있으면 셸이 한 번, 셸 없는 창이면 떠날 때 바로 한 번."""
    seeds = []
    for _ in range(2):
        iid, _ids = _seed()
        c = tracker.connect()
        try:
            tracker.add_decision(c, iid, title="하나", body="b", options=["가", "나"], default_opt=1)
            c.commit()
        finally:
            c.close()
        seeds.append(iid)
    for raw, iid in zip(("true", "false"), seeds):
        got = _drive(tmp_path, con, iid, [], r"""
          const p = await open('/issues/' + IID, RAW), f = RAW ? p.mainFrame() : await slot(p, /\/issues\/\d+/, '.dz');
          await f.locator('form.bulkf button[type=submit]').first().click(); await sleep(300);
          if (RAW) await p.goto(BASE + '/inbox?chrome=0'); else { await go(p, '/inbox'); await barOn(p); await sleep(10500); }
          await sleep(1200);
        """.replace("RAW", raw), "desk")
        assert len(got["posts"]) == 1, got
        c = tracker.connect()
        try:
            assert [r[0] for r in c.execute("SELECT state FROM issue_decision WHERE issue_id=?", (iid,))] == ["answered"], got
        finally:
            c.close()


ANSWERS = "**/decisions/answers"


@both
def test_part_of_a_batch_refused_names_only_the_refused(con, tmp_path, shell):  # noqa: F811
    """묶음의 일부만 받아지면 거절된 결정만 못 보냈다고 하고, 까닭을 글로 보인다. 받아진 것의 초안은 지워진다."""
    iid, ids = _seed(ONE, TWO)
    got = _drive(tmp_path, con, iid, ids, r"""
      await ctx.route('__A__', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: [D[0]], fail: [{ id: D[1], why: '보기가 바뀌었다' }] }) }));
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await one(f, D[0], 1); await one(f, D[1], 2); out.rows = await rows(f);
      await go(p, '/inbox'); await barOn(p); await p.waitForSelector('.wd-hold .bad', { timeout: 15000 }); out.bad = await p.innerText('.wd-hold .bad .h-t'); if (SHOT) await p.screenshot({ path: SHOT + W + '-bad.png' }); out.n = await p.locator('.wd-hold .bad').count(); out.draft = await draft(p); out.sent = sent();
    """.replace("__A__", ANSWERS).replace("SHOT", json.dumps(os.environ.get("HOLD_SHOT", ""))), shell)
    assert len(got["rows"]) == 2 and got["n"] == 1, got
    assert f"{iid}.2 못 보냈다" in got["bad"] and f"{iid}.1" not in got["bad"] and "보기가 바뀌었다" in got["bad"], got
    assert list(got["draft"]) == [str(ids[1])] and set(got["sent"].values()) == {1}, got


@both
def test_two_failed_lines_close_one_by_one(con, tmp_path, shell):  # noqa: F811
    """못 보낸 줄이 둘이면 누른 줄만 걷힌다 — 「닫기」도 「이슈 열기」도."""
    iid, ids = _seed(ONE, TWO)
    got = _drive(tmp_path, con, iid, ids, r"""
      await ctx.route('__A__', (r) => { const d = new URLSearchParams(r.request().postData()).getAll('d'); r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: [], fail: d.map((x) => ({ id: +x, why: '까닭' + D.indexOf(+x) })) }) }); });
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await one(f, D[0], 1); await one(f, D[1], 2);
      await go(p, '/inbox'); await p.waitForFunction(() => document.querySelectorAll('.wd-hold .bad').length === 2, null, { timeout: 15000 });
      const left = () => p.evaluate(() => [...document.querySelectorAll('.wd-hold .bad b')].map((x) => x.textContent));
      out.a = await left(); await p.locator('.wd-hold .bad [data-hold=close]').nth(0).click(); out.b = await left();
      await p.locator('.wd-hold .bad [data-hold=open]').nth(0).click(); out.c = await left(); out.hold = await p.evaluate(() => [wdHold.busy(), wdHold.unseen(), document.querySelector('.wd-hold').hidden, document.documentElement.style.getPropertyValue('--wd-hold')]);
    """.replace("__A__", ANSWERS), shell)
    assert got["a"] == [f"{iid}.1", f"{iid}.2"] and got["b"] == [f"{iid}.2"] and got["c"] == [], got
    assert got["hold"] == [False, False, True, ""], got


@both
@pytest.mark.parametrize("end", ["undo", "send", "back"])
def test_two_rows_leave_as_one_line(con, tmp_path, shell, end):  # noqa: F811
    """한 카드의 두 줄은 한 줄로 합쳐 늦은 쪽 초까지 센다. 되돌리면 영 건, 두면 답마다 한 건, 돌아가면 카드가 두 줄을 다 이어 센다."""
    iid, ids = _seed(ONE, TWO)
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await one(f, D[0], 1); await sleep(2000); await one(f, D[1], 2); const t0 = Date.now();
      out.rows = await rows(f); await go(p, '/inbox'); await barOn(p); out.n0 = posts.length; out.bar = await bar(p);
      if (END === 'undo') { await p.click('.wd-hold [data-hold=undo]'); await sleep(11500); out.draft = Object.keys(await draft(p)); }
      if (END === 'back') { await go(p, TALK); const g = await slot(p, /\/talk/, '.dc-out [data-dc-undo]'); await sleep(300); out.back = await rows(g); out.bar2 = await bar(p); for (let i = 0; i < 150 && posts.length < 2; i++) await sleep(100); await sleep(2500); }
      if (END === 'send') { for (let i = 0; i < 150 && !posts.length; i++) await sleep(100); out.took = Date.now() - t0; await sleep(2500); out.bar2 = await bar(p); }
      out.sent = sent();
    """.replace("END", json.dumps(end)), shell)
    assert len(got["rows"]) == 2 and got["n0"] == 0 and got["bar"].startswith(f"{iid}.1 · {iid}.2 에 답했다 — "), got
    if end == "undo":
        assert got["posts"] == [] and got["draft"] == [str(d) for d in ids] and [_state(d)[0] for d in ids] == ["open", "open"], got
        return
    assert got["sent"] == {str(d): 1 for d in ids} and [_state(d) for d in ids] == [("answered", 1), ("answered", 2)] and got["bar2"] == "", got
    if end == "send":
        assert 8000 < got["took"] < 11500, got
    else:
        assert "초 뒤 보냄" in " ".join(got["back"]) and f"{iid}.1" in " ".join(got["back"]) or "2건" in " ".join(got["back"]), got


@both
def test_merged_line_goes_once_when_the_shell_leaves(con, tmp_path, shell):  # noqa: F811
    """합쳐진 줄을 든 채 관제소를 떠나도 답마다 한 번이다. 카드가 새로 실려 넘겨받은 뒤 떠나도 같다."""
    for fresh in ("false", "true"):
        iid, ids = _seed(ONE, TWO)
        got = _drive(tmp_path, con, iid, ids, r"""
          const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await one(f, D[0], 1); await one(f, D[1], 2); await go(p, '/inbox'); await barOn(p);
          if (FRESH) { await p.evaluate(() => { for (const x of document.querySelectorAll('iframe')) if (/\/talk/.test(x.contentWindow.location.pathname)) x.contentWindow.location.reload(); }); await sleep(1200); await go(p, TALK); const g = await slot(p, /\/talk/, '.dc-out [data-dc-undo]'); out.rows = await rows(g); out.bar = await bar(p); }
          await p.goto('about:blank'); await sleep(1500); out.sent = sent();
        """.replace("FRESH", fresh), shell)
        assert got["sent"] == {str(d): 1 for d in ids} and [_state(d) for d in ids] == [("answered", 1), ("answered", 2)], got
        assert fresh == "false" or (got["bar"] == "" and "2건" in got["rows"][0]), got


@both
def test_slow_send_says_sending(con, tmp_path, shell):  # noqa: F811
    """요청이 1초 넘게 걸리면 셸 줄도, 돌아온 카드와 그사이 새로 실린 카드도 「보내는 중」이라고 말한다. 두 번 나가지 않는다."""
    for fresh in ("false", "true"):
        iid, ids = _seed(ONE)
        got = _drive(tmp_path, con, iid, ids, r"""
          await ctx.route('**/decisions/*', async (r) => { if (r.request().method() === 'POST') await sleep(7000); await r.continue(); });
          const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await answer(f, 1); await go(p, '/inbox'); await barOn(p);
          for (let i = 0; i < 150 && !posts.length; i++) await sleep(100);
          await sleep(1500); out.bar = await bar(p); out.busy = await p.evaluate(() => [wdHold.busy(), wdHold.unseen()]);
          if (FRESH) { await p.evaluate(() => { for (const x of document.querySelectorAll('iframe')) if (/\/talk/.test(x.contentWindow.location.pathname)) x.contentWindow.location.reload(); }); await sleep(800); }
          await go(p, TALK); const g = await slot(p, /\/talk/, '.dc-out'); out.row = await rows(g); out.undo = await g.locator('.dc-out [data-dc-undo]').count();
          for (let i = 0; i < 100 && await p.evaluate(() => wdHold.busy()); i++) await sleep(100);
          await sleep(300); out.after = await rows(g); await sleep(2600); out.end = await rows(g); out.bar2 = await bar(p);
        """.replace("FRESH", fresh), shell)
        assert got["bar"] == f"{iid}.1 답을 보내는 중" and got["busy"] == [True, False], got
        assert len(got["row"]) == 1 and "보내는 중" in got["row"][0] and got["undo"] == 0, got
        assert "저장됨" in got["after"][0] and got["end"] == [] and got["bar2"] == "", got
        assert len(got["posts"]) == 1 and _state(ids[0]) == ("answered", 1), got


@both
def test_answered_elsewhere_is_said(con, tmp_path, shell):  # noqa: F811
    """세는 사이 다른 곳에서 먼저 답했으면 이 답이 안 쓰였다고 말하고 고른 것을 보인다. 초안은 안 남는다."""
    iid, ids = _seed(ONE, TWO)
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await one(f, D[0], 2); await go(p, '/inbox'); await barOn(p);
      const tok = new URLSearchParams(await p.evaluate(() => { const r = wdHold.take([__D0__]); wdHold.put(r); return r.posts[0].data; })).get('token');
      await ctx.request.post(BASE + `/issues/${IID}/decisions/answers`, { form: { token: tok, d: String(D[0]), ['d' + D[0] + '_opt']: '1' } });
      await p.waitForSelector('.wd-hold .h-line[data-n]', { timeout: 15000 }); out.text = await p.innerText('.wd-hold .h-line[data-n] .h-t'); out.draft = await draft(p); out.unseen = await p.evaluate(() => wdHold.unseen());
    """.replace("__D0__", str(ids[0])), shell)
    assert f"{iid}.1 는 다른 곳에서 먼저 답했다 — 이 답은 안 쓰였다" in got["text"] and "2번" in got["text"], got
    assert got["draft"] is None and got["unseen"] and _state(ids[0]) == ("answered", 1), got


@both
def test_new_boot_waits_for_the_answer_and_the_notice(con, tmp_path, shell):  # noqa: F811
    """관제소가 새로 올라와도 들고 있는 답과 닫지 않은 알림이 있으면 셸이 스스로 새로 읽지 않는다. 닫으면 새로 읽는다."""
    iid, ids = _seed(ONE)
    got = _drive(tmp_path, con, iid, ids, r"""
      let boot = false;
      /* Playwright 의 evaluate 는 누름으로 친다 — 폰 껍데기는 막 누른 뒤면 어차피 안 떠나니 그 신호를 끈다 */
      await ctx.addInitScript(() => Object.defineProperty(UserActivation.prototype, 'isActive', { get: () => false }));
      await ctx.route('**/decisions/*', (r) => r.request().method() === 'POST' ? r.fulfill({ status: 500, contentType: 'application/json', body: '{"error":"고장"}' }) : r.continue());
      /* 기다리는 물음은 여기서 붙들고 있다가 새 기동으로 답한다 */
      let told = 0;
      await ctx.route(/\/fresh\?/, async (r) => { if (!/wait=1/.test(r.request().url()) && !boot) return r.continue().catch(() => {}); for (let i = 0; i < 300 && !boot; i++) await sleep(100); told++; return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ seq: 1, boot: 'zz-new', kinds: ['*'], iids: [] }) }).catch(() => {}); });
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p);
      await p.evaluate(() => { window.__first = 1; }); const same = () => p.evaluate(() => window.__first === 1).catch(() => false);
      const eye = (v) => p.evaluate((v) => { Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => v }); document.dispatchEvent(new Event('visibilitychange')); }, v).catch(() => {});
      /* 폰 껍데기는 앱이 뒤로 갈 때만 다시 싣는다 */
      const hide = async () => { if (W === 'phone') { await eye('hidden'); await sleep(400); await eye('visible'); } };
      await answer(f, 1); await go(p, '/inbox'); await barOn(p); boot = true;
      if (W === 'phone') { await sleep(2500); await p.evaluate(() => { navigator.sendBeacon = () => false; }); } else await sleep(4000);
      out.told = told; out.busy = await p.evaluate(() => wdHold.busy()); await hide(); out.held = await same();
      await p.waitForSelector('.wd-hold .bad', { timeout: 15000 }); await sleep(3500); await hide(); await sleep(500); out.bad = await same();
      out.say = await p.evaluate(() => [...document.querySelectorAll('.dbar')].filter((x) => !x.hidden).map((x) => x.innerText).join('|')); out.sent = posts.length;
      await p.evaluate(() => document.querySelector('.wd-hold [data-hold=close]').click()); await sleep(200); await hide();
      for (let i = 0; i < 100 && await same(); i++) await sleep(100);
      out.gone = !(await same()); boot = false; await sleep(500);
    """, shell)
    assert got["told"] and got["busy"] and got["held"] and got["bad"] and got["gone"] and got["sent"] == 1, got
    if shell != "phone":
        assert "아래 줄의 답 알림을 닫으면 새로 읽는다" in got["say"], got


@both
def test_line_covers_nothing(con, tmp_path, shell):  # noqa: F811
    """셸 줄은 칸 자리를 줄이고 그 아래에 선다 — 대화의 글 칸, 결정 카드의 아래 줄, 이슈 목록의 오른쪽 판, 폰 자판이 열린 꼴에서 아무것도 안 덮는다."""
    iid, ids = _seed(ONE)
    jid, jds = _seed(ONE, TWO)
    kid, _ = _seed()
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p), shot = (n) => SHOT ? p.screenshot({ path: SHOT + W + '-' + n + '.png' }) : 0; await answer(f, 1); await go(p, '/inbox'); await barOn(p);
      /* 10초 안에 다 못 돈다 — 남은 초를 늘린 답을 다시 건넨다 */
      await p.evaluate((d) => { const r = wdHold.take([d]); r.until = Date.now() + 60000; wdHold.put(r); }, D[0]);
      out.inbox = await cover(p); await shot('inbox');
      await go(p, '/issues/JID/talk#dec-JD0'); let g = await slot(p, /\/JID\/talk/, '#deccard:not([hidden])'); await sleep(700); out.card = await cover(p); out.foot = await above(p, g, '#deccard'); await shot('card');
      await go(p, '/issues/KID/talk'); g = await slot(p, /\/KID\/talk/, 'textarea'); await sleep(700); out.talk = await cover(p); out.box = await above(p, g, '#sessionchat textarea'); await shot('talk');
      if (W === 'phone') { await g.focus('#sessionchat textarea'); await p.setViewportSize({ width: 390, height: 480 }); await sleep(700); out.kbd = await p.evaluate(() => document.body.classList.contains('sg-kbd')); out.kcover = await cover(p); out.kbox = await above(p, g, '#sessionchat textarea'); await shot('kbd');
        await go(p, '/issues/JID/talk#dec-JD0'); g = await slot(p, /\/JID\/talk/, '#deccard:not([hidden])'); await sleep(700); out.kcard = await cover(p); out.kfoot = await above(p, g, '#deccard'); await shot('kbdcard'); await p.setViewportSize({ width: 390, height: 844 }); await sleep(500); }
      await go(p, '/issues'); g = await slot(p, /\/issues(\?|$)/); await sleep(1000); out.list = await cover(p); await shot('list');
      if (W !== 'phone') { await g.click('[data-key="issue-JID"] [data-nav-main]'); await sleep(1500); out.pcover = await cover(p); out.panel = await above(p, g, '[data-panel="JID"]'); await shot('panel'); } out.n = posts.length;
      await p.click('.wd-hold [data-hold=undo]'); await sleep(200); out.free = await p.evaluate(() => { const f = [...document.querySelectorAll('iframe')].filter((x) => x.checkVisibility({ visibilityProperty: true }))[0].getBoundingClientRect().bottom, n = document.querySelector(document.body.classList.contains('desk') ? 'footer.sb' : 'body > nav:not(.sg-faces)').getBoundingClientRect().top; return Math.abs(f - n); });
    """.replace("JID", str(jid)).replace("JD0", str(jds[0])).replace("KID", str(kid)).replace("SHOT", json.dumps(os.environ.get("HOLD_SHOT", ""))), shell)
    assert [got.get(k) for k in ("inbox", "card", "talk", "list")] == [[], [], [], []] and got["foot"] == got["box"] == "", got
    assert got["posts"] == [] and got["free"] <= 4, got
    if shell != "phone":
        assert got["pcover"] == [] and got["panel"] == "", got
    else:
        assert got["kbd"] and got["kcover"] == got["kcard"] == [] and got["kbox"] == got["kfoot"] == "", got


@both
def test_row_panel_that_did_not_send_never_looks_unanswered(con, tmp_path, shell):  # noqa: F811
    """대화 카드가 보낸 답 — 이슈 목록의 그 행 판은 받아진 뒤 목록이 새로 올 때까지도 다시 답할 수 있는 꼴로 서지 않는다."""
    iid, ids = _seed(ONE)
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await answer(f, 1); await go(p, '/issues'); await barOn(p);
      const s = await slot(p, /\/issues(\?|$)/, 'form.dp'), look = () => s.evaluate(() => { const g = document.querySelector('[data-dp-go]'); return g ? g.textContent + '/' + g.disabled + '/' + document.querySelector('form.dp').inert : '없다'; }).catch(() => '실리는 중');
      for (let i = 0; i < 40 && !/곧/.test(await look()); i++) await sleep(50);
      out.held = await look(); const t = Date.now(); out.seen = [];
      while (Date.now() - t < 17000) { const x = await look(); if (out.seen[out.seen.length - 1] !== x) out.seen.push(x); await sleep(60); }
    """, shell)
    assert got["held"] == "곧 보냄/true/true" and len(got["posts"]) == 1 and _state(ids[0]) == ("answered", 1), got
    assert not [x for x in got["seen"] if "/false" in x], got


_ROW = r"""
      /* 폰은 행의 시트. 데스크톱 셸에서는 행을 누르면 대화가 탭으로 열려 판이 안 서니 목록 행에 든 원본 폼으로 잰다 */
      const ROW = `[data-key="issue-${IID}"]`, BOX = W === 'phone' ? '.sheet.on' : ROW, LIST = /\/issues(\?|$)/;
      const list = (p) => slot(p, LIST, ROW);
      /* 문서가 아직 실리는 중이면 `openRow` 는 아무것도 안 연다 */
      const board = async (f) => { await f.waitForFunction(() => document.readyState !== 'loading' && window.wdKeep && window.esqSwipe && window.wdFresh);
        if (W === 'phone') await f.evaluate((s) => window.esqSwipe.openRow(document.querySelector(s)), ROW);
        await f.waitForSelector(BOX + ' form.dp', { state: 'attached' }); await sleep(500); };
      const look = (f) => f.evaluate((s) => { const x = document.querySelector(s), g = x.querySelector('[data-dp-go]'); return { send: x.querySelector('[data-send]').innerHTML.replace(/<br>/g, ' ').replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim(), go: g.textContent, off: g.disabled, inert: x.querySelector('form.dp').inert }; }, BOX);
      const pickRow = (f, i, v) => f.evaluate(([s, d, v]) => document.querySelector(`${s} input[name="d${d}_opt"][value="${v}"]`).click(), [BOX, D[i], v]);
      const tapRow = (f) => f.evaluate((s) => document.querySelector(s + ' [data-dp-go]').click(), BOX);
      const reload = (p, re) => p.evaluate((s) => { for (const x of document.querySelectorAll('iframe')) if (new RegExp(s).test(x.contentWindow.location.pathname)) x.contentWindow.location.reload(); }, re);
      const until = async (n, ms = 15000) => { const t = Date.now(); while (posts.length < n && Date.now() - t < ms) await sleep(100); };
      /* 셸 없는 다른 창에서 그 결정의 초안을 고친다 */
      const edit = async (i, t) => { const w = await ctx.newPage(); await w.goto(BASE + '/decisions?f=all&chrome=0'); await w.waitForFunction(() => window.esqDecSend);
        await w.evaluate(([i, d, t]) => window.esqDecSend.draft.save(i, d, { sel: { opt: '2' }, touched: true, fill: {}, mode: '', text: t }), [String(IID), String(D[i]), t]); await w.close(); };
      const left = async (p) => { const g = await draft(p); return Object.fromEntries(Object.entries(g || {}).map(([d, x]) => [d, [x.text, !!x.again]])); };
"""


@both
@pytest.mark.parametrize("fresh", [False, True])
def test_reopened_panel_shows_only_what_the_shell_holds(con, tmp_path, shell, fresh):  # noqa: F811
    """둘 가운데 「나」만 보내고 다른 화면에 갔다 왔다. 다시 연 판은 셸이 든 그 답만 「보낼 답」으로 보이고 잠긴 채다. 새로 실린 판도 같다. 그 답만 한 번 간다."""
    iid, ids = _seed(*_TWO)
    got = _drive(tmp_path, con, iid, ids, (_ROW + r"""
      const p = await open('/issues'); let f = await list(p); await board(f); await pickRow(f, 1, 1); await sleep(300); out.first = await look(f); await tapRow(f); await sleep(300);
      await go(p, '/inbox'); await barOn(p); out.bar = await bar(p);
      if (__FRESH__) { await reload(p, '/issues$'); await sleep(1200); }
      await go(p, '/issues'); f = await list(p); await board(f); out.held = await look(f); await tapRow(f); out.n0 = posts.length;
      await until(1); await sleep(300); out.sent = sent(); out.after = await look(f).catch(() => null); await sleep(4000); out.end = sent();
    """).replace("__FRESH__", str(fresh).lower()), shell)
    line = "보낼 답 1건 나 정하기: 하나 안 보내는 결정 — 가 정하기"
    assert got["first"]["send"] == line and got["bar"].startswith(f"{iid}.2 에 답했다 — "), got
    assert got["held"] == {"send": line, "go": "곧 보냄", "off": True, "inert": True} and got["n0"] == 0, got
    assert got["sent"] == got["end"] == {str(ids[1]): 1} and len(got["posts"]) == 1, got
    assert got["after"] is None or got["after"]["off"] or got["after"]["send"] == "보낼 답 — 둘", got      # 새 목록이 왔으면 남은 「가」의 판이다
    assert "opt=2" not in got["posts"][0][2] and [_state(d)[0] for d in ids] == ["open", "answered"], got


@both
def test_new_list_without_the_held_decision_offers_nothing(con, tmp_path, shell):  # noqa: F811
    """셸이 든 결정이 그새 밀려나 새 목록에는 「가」만 제안을 미리 켠 채 온다 — 그 제안이 「보낼 답」으로 서지도 나가지도 않는다."""
    iid, ids = _seed(*_TWO)
    mark = tmp_path / "go"

    def later():
        for _ in range(1200):
            if mark.exists():
                break
            time.sleep(.05)
        _park(ids[1])
        (tmp_path / "did").write_text("1")
    threading.Thread(target=later, daemon=True).start()
    got = _drive(tmp_path, con, iid, ids, (_ROW + r"""
      const fs = await import('node:fs'), p = await open('/issues'); let f = await list(p); await board(f); await pickRow(f, 1, 1); await sleep(300); await tapRow(f); await sleep(300); await go(p, '/inbox'); await barOn(p);
      fs.writeFileSync('__M__/go', '1'); while (!fs.existsSync('__M__/did')) await sleep(50);
      await reload(p, '/issues$'); await sleep(1200); await go(p, '/issues'); f = await list(p); await board(f); out.held = await look(f); await tapRow(f);
      await until(1); await sleep(3000); out.sent = sent();
    """).replace("__M__", str(tmp_path)), shell)
    assert got["held"]["go"] == "곧 보냄" and got["held"]["off"] and got["held"]["send"].startswith("보낼 답 1건 나 정하기: 하나 안 보내는 결정"), got
    assert got["sent"] == {str(ids[1]): 1} and _state(ids[0])[0] == "open", got


@both
@pytest.mark.parametrize("who", ["panel", "card", "claim"])
def test_draft_changed_elsewhere_while_the_shell_holds_is_kept(con, tmp_path, shell, who):  # noqa: F811
    """셸이 답을 든 사이 다른 창이 그 초안을 고쳤다 — 받아진 뒤에도 남는다. 새로 실린 카드가 그 답을 넘겨받아 보내도 같다(카드가 읽은 초안은 이미 고친 것이다)."""
    iid, ids = _seed(ONE)
    got = _drive(tmp_path, con, iid, ids, (_ROW + r"""
      const who = '__WHO__', p = await open(who === 'panel' ? '/issues' : TALK + '#dec-' + D[0]); let f;
      if (who === 'panel') { f = await list(p); await board(f); await pickRow(f, 0, 1); await sleep(300); await tapRow(f); await sleep(300); } else { f = await talk(p); await answer(f, 1); }
      await go(p, '/inbox'); await barOn(p); await edit(0, '그새'); out.n0 = posts.length;
      if (who === 'claim') { await reload(p, '/talk$'); await sleep(1200); await go(p, TALK); await slot(p, /\/talk/, '.dc-out [data-dc-undo]'); out.bar = await bar(p); }
      await until(1); await sleep(1500); out.left = await left(p); await go(p, '/inbox'); await sleep(2500); out.left2 = await left(p);
    """).replace("__WHO__", who), shell)
    assert got["n0"] == 0 and len(got["posts"]) == 1 and _state(ids[0]) == ("answered", 1), got
    assert got["left"] == got["left2"] == {str(ids[0]): ["그새", True]}, got


@pytest.mark.parametrize("end", ["send", "undo"])
def test_decisions_page_opened_while_the_shell_holds(con, tmp_path, end):  # noqa: F811
    """카드가 보낸 답을 셸이 든 사이 이슈 정보를 열었다 — 그 결정은 나가는 중으로 접히고 일괄에서 빠진다. 되돌리면 다시 선다."""
    iid, ids = _seed(*_TWO)
    got = _drive(tmp_path, con, iid, ids, r"""
      const p = await open(TALK + '#dec-' + D[1]), f = await talk(p); await one(f, D[1], 1); await go(p, '/issues/' + IID); await barOn(p);
      const s = await slot(p, /\/issues\/\d+(\?|$)/, '.dz .drow'); await sleep(500);
      const st = () => s.evaluate((ds) => ds.map((d) => { const r = document.querySelector(`.drow[data-did="${d}"]`); return r ? [r.classList.contains('pend'), (r.querySelector('.pendline') || {}).innerText || '', document.querySelector(`form.bulkf input[data-did="${d}"]`).disabled] : null; }), D);
      out.held = await st();
      if ('__END__' === 'undo') { await p.click('.wd-hold [data-hold=undo]'); out.after = await st(); await sleep(10500); }
      else { for (let i = 0; i < 130 && !posts.length; i++) await sleep(100); await sleep(1000); out.after = await st().catch(() => null); }
      out.sent = sent();
    """.replace("__END__", end), "desk")
    assert got["held"][0] == [False, "", False] and got["held"][1][0] and "곧 보냄" in got["held"][1][1] and got["held"][1][2], got
    if end == "undo":
        assert got["after"] == [[False, "", False], [False, "", True]] and got["sent"] == {}, got      # 「나」는 고르던 보기가 제안과 달라 일괄에서 빠진다
    else:
        assert got["sent"] == {str(ids[1]): 1} and got["after"][1][0] and "저장됨" in got["after"][1][1], got


def test_bulk_draft_changed_while_the_shell_holds_is_kept(con, tmp_path):  # noqa: F811
    """이슈 정보의 일괄 답도 같다 — 셸이 든 사이 고친 초안은 남고, 안 고친 것은 지워진다."""
    iid, ids = _seed(*_TWO)
    got = _drive(tmp_path, con, iid, ids, _ROW + r"""
      const p = await open('/issues/' + IID), f = await slot(p, /\/issues\/\d+(\?|$)/, '.dz'); await f.locator('form.bulkf button[type=submit]').first().click(); await sleep(300);
      await go(p, '/inbox'); await barOn(p); await edit(0, '그새'); await until(1); await sleep(2000); out.left = await left(p); out.sent = sent();
    """, "desk")
    assert got["sent"] == {str(d): 1 for d in ids} and len(got["posts"]) == 1 and got["left"] == {str(ids[0]): ["그새", True]}, got


@both
@pytest.mark.parametrize("who", ["card", "panel", "page"])
def test_failed_notice_goes_when_the_answer_is_accepted_elsewhere(con, tmp_path, shell, who):  # noqa: F811
    """셸의 「못 보냈다」 줄은 그 결정에 다시 답해 받아지면 걷힌다 — 셸을 안 거치고 칸 안에서 보냈어도. 남으면 셸이 새로 읽지도 못한다."""
    iid, ids = _seed(ONE)
    got = _drive(tmp_path, con, iid, ids, (_ROW + r"""
      const who = '__WHO__', bad = '**/decisions/answers', no = (r) => r.fulfill({ status: 500, contentType: 'application/json', body: '{"error":"고장"}' });
      await ctx.route(bad, no); const p = await open(TALK + '#dec-' + D[0]); let f = await talk(p); await answer(f, 1); await go(p, '/inbox');
      await p.waitForSelector('.wd-hold .bad', { timeout: 15000 }); out.was = await p.evaluate(() => wdHold.unseen()); await ctx.unroute(bad, no); const n = posts.length;
      const back = async () => { if (W === 'phone') await go(p, TALK + '#dec-' + D[0]); else await p.evaluate((u) => { wdDesk.open(u, 'link'); }, TALK + '#dec-' + D[0]); return talk(p); };
      if (who === 'card') { f = await back(); await answer(f, 1); await sleep(700); await f.click('[data-dc-now]'); }
      else if (who === 'panel') { await go(p, '/issues'); f = await list(p); await board(f); await pickRow(f, 0, 1); await sleep(300); await tapRow(f); await sleep(800); await f.click('.nx-toast [data-now]'); }
      else { await (await back()).evaluate((u) => { location.href = u; }, '/issues/' + IID).catch(() => {}); f = await slot(p, /\/issues\/\d+(\?|$)/, '.dz .drow'); await sleep(500); await f.evaluate(() => document.querySelector('.drow button[name=opt][value="1"]').click()); }
      await until(n + 1); await sleep(1500); out.n = posts.length - n; out.bar = await bar(p); out.unseen = await p.evaluate(() => wdHold.unseen());
    """).replace("__WHO__", who), shell)
    assert got["was"] and got["n"] == 1 and _state(ids[0]) == ("answered", 1), got
    assert got["bar"] == "" and got["unseen"] is False, got


@both
def test_lock_goes_when_a_later_list_still_shows_it_open(con, tmp_path, shell):  # noqa: F811
    """셸이 낸 답이 받아졌는데 목록을 다시 받지 못했고, 그새 결정이 다시 열렸다. 그 뒤에 받은 목록에 열린 채 있으면 판의 「저장됨」 잠금이 풀린다."""
    iid, ids = _seed(ONE)

    def later():
        for _ in range(1200):
            if (tmp_path / "go").exists():
                break
            time.sleep(.05)
        c = tracker.connect()
        try:
            tracker.reopen_decision(c, ids[0])
            c.commit()
        finally:
            c.close()
        (tmp_path / "did").write_text("1")
    threading.Thread(target=later, daemon=True).start()
    got = _drive(tmp_path, con, iid, ids, (_ROW + r"""
      const fs = await import('node:fs'), p = await open(TALK + '#dec-' + D[0]), f = await talk(p); await answer(f, 1); await go(p, '/issues'); await barOn(p);
      const s = await list(p); await s.waitForSelector('form.dp', { state: 'attached' }); await s.waitForFunction(() => window._wfRefresh && window.wdFresh);
      const row = () => s.evaluate((r) => { const x = document.querySelector(r), g = x.querySelector('[data-dp-go]'); return [g.textContent, g.disabled, x.querySelector('form.dp').inert]; }, ROW);
      const stop = (r) => /^(fetch|xhr)$/.test(r.request().resourceType()) ? r.abort() : r.continue(); await ctx.route(/\/issues(?!.*decisions)/, stop);
      await until(1); await sleep(1500); out.lock = await row();
      fs.writeFileSync('__M__/go', '1'); while (!fs.existsSync('__M__/did')) await sleep(50);
      await ctx.unrouteAll(); await s.evaluate(() => window._wfRefresh()); await sleep(2500); out.open = await row();
    """).replace("__M__", str(tmp_path)), shell)
    assert got["lock"] == ["저장됨", True, True] and _state(ids[0])[0] == "open", got
    assert got["open"] == ["물음 1개 중 0개 골랐다", True, False], got      # 다시 고를 수 있다


_ELSEWHERE = r"""
      const RE = /답을 보냈다|못 보냈다/, tok = (f) => f.evaluate(() => document.querySelector('form.dp input[name=token]').value);
      const other = (t, i) => ctx.request.post(BASE + `/issues/${IID}/decisions/answers`, { form: { token: t, d: String(D[i]), ['d' + D[i] + '_opt']: '1' } });
      /* 화면에 선 알림 글을 모은다. `방금 처리` 는 목록이 새로 실려도 남는 저장소에서 읽는다 */
      const listen = async (p, ms) => { const l = [], t0 = Date.now(); while (Date.now() - t0 < ms) { for (const w of p.frames()) for (const t of await w.evaluate(() => [...document.querySelectorAll('.toast,.nx-toast,[role=status]')].filter((x) => x.checkVisibility()).map((x) => x.innerText.replace(/\s+/g, ' ').trim())).catch(() => [])) if (RE.test(t) && !l.includes(t)) l.push(t); await sleep(100); } return l; };
      const spy = (f) => f.evaluate(() => { const R = window.esqRecent; window.__rec = []; if (R) { const was = R.add; R.add = function (i, k, o) { window.__rec.push((o && o.dids || []).map(Number)); return was.apply(R, arguments); }; }
        window.__marks = []; const F = window.wdFresh, m = F.mark; F.mark = function (r, s) { window.__marks.push(s); return m.apply(F, arguments); }; });
      const heard = (f) => f.evaluate(() => [window.__rec, window.__marks]);
"""


@pytest.mark.parametrize("shell", ["phone", "desk"])
@pytest.mark.parametrize("lost", ["all", "part", "none"])
def test_row_panel_does_not_say_sent_for_an_answer_given_elsewhere(con, tmp_path, shell, lost):  # noqa: F811
    """행 판의 답을 셸이 세는 사이 다른 창이 먼저 답했다 — 안 쓰인 답을 「보냈다」고도 「못 보냈다」고도 하지 않고, 「방금 처리」에도 안 싣는다.
    일부만 그랬으면 받아진 것만 말한다. 다 받아졌으면 지금까지와 같다."""
    iid, ids = _seed(ONE, TWO)
    got = _drive(tmp_path, con, iid, ids, (_ROW + _ELSEWHERE + r"""
      const p = await open('/issues'), f = await list(p), LOST = '__LOST__'; await board(f); await spy(f);
      for (const i of [0, 1]) { await pickRow(f, i, 2); await sleep(200); } await sleep(300); const t = await tok(f); await tapRow(f); await sleep(300);
      await go(p, '/inbox'); await barOn(p); out.n0 = posts.length;
      if (LOST !== 'none') await other(t, 0); if (LOST === 'all') await other(t, 1);
      await go(p, '/issues'); out.toasts = await listen(p, 15000); out.heard = await heard(f).catch((e) => String(e)); out.bar = await bar(p); out.draft = await draft(p);
      const g = await list(p); out.again = await g.evaluate((s) => { const b = document.querySelector(s + ' [data-dp-go]'); return b ? b.disabled : true; }, ROW);
    """).replace("__LOST__", lost), shell)
    a, b = ids
    want = {"all": [], "part": [b], "none": [a, b]}[lost]
    assert got["n0"] == 0 and got["draft"] is None and got["again"] is True, got
    assert got["heard"][0] == ([want] if want else []) and ("saved" in got["heard"][1]) is bool(want), got
    assert not [t for t in got["toasts"] if "못 보냈다" in t], got
    said = [t for t in got["toasts"] if "답을 보냈다" in t]
    assert len(said) == (1 if want else 0), got
    if lost == "part":
        assert said[0].startswith(f"#{iid}.2 답을 보냈다"), got
    if lost == "none":
        assert said[0].startswith(f"#{iid} 답을 보냈다") and "안 쓰였다" not in got["bar"], got
    else:
        assert "다른 곳에서 먼저 답했다 — 이 답은 안 쓰였다" in got["bar"], got
    assert [_state(d) for d in ids] == [("answered", 1 if d not in want else 2) for d in ids]
