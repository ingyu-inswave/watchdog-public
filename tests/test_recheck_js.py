"""web/recheck.js — 다시 챙길 날 창의 단추 글과 잠김, 보내기와 10초 되돌리기, 판·시트의 「완료로」(이슈 #20147 작업 5).

창 여닫기는 web/resv.js 의 것이다(`test_resv_js.py`). 서버가 그린 창을 진짜 브라우저에 싣고 답만 흉내 낸다. Playwright·node 가 없으면
건너뛴다(test_decpanel_js.py 와 같은 길)."""
import datetime
import json
import os
import subprocess

import pytest

import auth
import issues
import recheck_view
import sessionlist
import tracker
import ui
from test_decpanel_js import PW, needs_browser

NOTE = "제품 담당 확인"

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const out = {};
async function open(o = {}) {
  const ctx = await b.newContext({ viewport: { width: o.w || 1280, height: 844 }, hasTouch: !!o.w, isMobile: !!o.w });
  const page = await ctx.newPage();
  if (o.clock) await page.clock.install();
  const s = { posts: [], answer: o.answer || [], reloads: 0 };
  await ctx.route('**/*', async (route) => {
    const r = route.request(), u = new URL(r.url());
    if (r.method() === 'POST') {
      s.posts.push([u.pathname, Object.fromEntries(new URLSearchParams(r.postData() || ''))]);
      const a = s.answer.shift();
      return a ? route.fulfill({ status: a.status || 200, contentType: 'application/json', body: JSON.stringify(a.body) }) : route.abort();
    }
    if (u.searchParams.get('frag') === '1') return route.fulfill({ status: 200, contentType: 'text/html', body: o.win });
    if (u.pathname === '/issues/1') s.reloads++;
    return route.fulfill({ status: 200, contentType: 'text/html', body:
      `<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><style>${A.css}</style>`
      + `<a data-resv href="/issues/7/recheck">다시 챙길 날</a>${o.more || ''}`
      + (o.heard ? "<script>document.addEventListener('wd:diag',function(e){e.preventDefault();(window.heard=window.heard||[]).push([e.detail.said,e.detail.quiet])})</script>" : '')
      + `<script>${A.feel}</script><script>${A.swipe}</script><script>${A.resv}</script><script>${A.js}</script>` });
  });
  await page.goto('http://t/issues'); await page.goto('http://t/issues/1');
  return { ctx, page, s };
}
const go = async (p) => { await p.locator('a[data-resv]').click(); await p.waitForSelector('dialog.rsv .rsv-h h2'); await p.waitForTimeout(350); };
const st = (p) => p.evaluate(() => { const d = document.querySelector('dialog.rsv'), q = (x) => d && d.querySelector(x);
  const t = document.querySelector('.toast.nx-toast');
  return { open: !!(d && d.open), lab: q('[data-rc-lab]') ? q('[data-rc-lab]').textContent : null, dis: q('[data-rc-go]') ? q('[data-rc-go]').disabled : null,
    day: q('[data-rc-day]') ? q('[data-rc-day]').textContent : null, err: q('.rsv-err .t') ? q('.rsv-err .t').textContent : null,
    toast: t ? t.querySelector('span').innerText : null, undo: !!(t && t.querySelector('button')), hold: !!(t && t.hasAttribute('data-fresh-hold')) }; });

/* 글만 고치면 「적은 것만 바꾸기」, 되돌리면 잠김. 날짜 고르기에서 오늘이면 내일부터. 첫날 고치기 */
{ const x = await open({ win: A.future }), p = x.page; await go(p); out.edit = [await st(p)];
  await p.fill('input[name=note]', '다른 글'); out.edit.push(await st(p));
  await p.fill('input[name=note]', ' ' + A.note + ' '); out.edit.push(await st(p));
  await p.click('label:has-text("날짜 고르기")'); await p.fill('input[name=day]', A.today); out.edit.push(await st(p));
  await p.fill('input[name=day]', A.d9); out.edit.push(await st(p));
  await p.click('label:has-text("지금 날짜 그대로")'); await p.click('[data-rc-sn]');
  out.sn = await p.evaluate(() => [document.querySelector('[data-rc-sn-in]').hidden, document.activeElement.name]);
  await p.fill('input[name=since]', A.dm60); out.edit.push(await st(p)); await x.ctx.close(); }
/* 넣기 — 창이 닫히고 알림 막대 두 줄, 되돌리기는 받은 칸 그대로. 목록이 받으면 쪽을 다시 열지 않는다 */
{ const x = await open({ win: A.plain, heard: true, answer: [{ body: A.setAns }, { body: { ok: true, said: '되돌렸다', undo: null } }] }), p = x.page; await go(p);
  await p.click('[data-rc-go]'); await p.waitForFunction(() => !document.querySelector('dialog.rsv').open); await p.waitForSelector('.toast.nx-toast');
  out.set = await st(p); out.setPost = x.s.posts[0];
  await p.click('.toast.nx-toast button'); await p.waitForTimeout(400);
  out.undoPost = x.s.posts[1]; out.afterUndo = await st(p); out.heard = await p.evaluate(() => window.heard); out.reloads = x.s.reloads; await x.ctx.close(); }
/* 거절은 창 안 단추 위에 */
{ const x = await open({ win: A.plain, answer: [{ status: 409, body: { ok: false, said: '그새 바뀌었다 — 창을 다시 연다. 아무것도 바꾸지 않았다' } }] }), p = x.page; await go(p);
  await p.click('[data-rc-go]'); await p.waitForSelector('.rsv-err'); out.refused = await st(p); await x.ctx.close(); }
/* 지우기 — 받는 쪽이 없으면 알림이 걷힌 뒤(10초) 쪽을 다시 연다 */
{ const x = await open({ win: A.past, clock: true, answer: [{ body: A.clearAns }] }), p = x.page; await go(p);
  await p.click('.rsv-cx'); await p.waitForSelector('.toast.nx-toast'); out.clear = await st(p); out.clearPost = x.s.posts[0];
  const n = x.s.reloads; await p.clock.runFor(9000); out.at9 = [(await st(p)).toast !== null, x.s.reloads - n];
  await p.clock.runFor(1500); await p.waitForTimeout(300); await p.clock.runFor(600); await p.waitForTimeout(300);
  out.at11 = x.s.reloads - n; await x.ctx.close(); }
/* 판의 「완료로」 — 지금 닫기 폼을 fmt=json 으로, 되돌리기는 undo=1 과 받은 칸 */
{ const x = await open({ win: A.plain, more: A.done, heard: true, answer: [{ body: A.doneAns }, { body: { ok: true, said: '닫기를 취소했다 — 열림으로 돌아갔다', undo: null } }] }), p = x.page;
  await p.click('form[data-rc-do=done] button'); await p.waitForSelector('.toast.nx-toast'); out.done = await st(p); out.donePost = x.s.posts[0];
  await p.click('.toast.nx-toast button'); await p.waitForTimeout(400); out.doneUndo = x.s.posts[1]; out.doneAfter = await st(p); await x.ctx.close(); }
/* 폰 — 아래 시트이고 넘치지 않는다 */
{ const x = await open({ win: A.past, w: 390 }), p = x.page; await go(p);
  out.phone = await p.evaluate(() => { const d = document.querySelector('dialog.rsv'), r = d.getBoundingClientRect();
    return { bottom: Math.round(innerHeight - r.bottom), width: r.width, wide: [d.scrollWidth - d.clientWidth, document.documentElement.scrollWidth - innerWidth],
             go: Math.round(d.querySelector('[data-rc-go]').getBoundingClientRect().height) >= 44 }; });
  await x.ctx.close(); }
/* 데스크톱 — 오른쪽 420px 판 */
{ const x = await open({ win: A.past }), p = x.page; await go(p);
  out.desk = await p.evaluate(() => { const r = document.querySelector('dialog.rsv').getBoundingClientRect(); return [Math.round(r.width), Math.round(innerWidth - r.right)]; });
  await x.ctx.close(); }
console.log(JSON.stringify(out));
await b.close();
"""


def _day(delta):
    return (datetime.date.fromisoformat(tracker.today_str()) + datetime.timedelta(days=delta)).isoformat()


def _wd(at):
    return f"{at[5:]}({'월화수목금토일'[datetime.date.fromisoformat(at).weekday()]})"


@pytest.fixture(autouse=True)
def snap(monkeypatch):
    monkeypatch.setattr(sessionlist, "_assembled", lambda *a, **k: (([], [], 0), None))
    monkeypatch.setattr(sessionlist, "list_state", lambda stale: "ok")
    monkeypatch.setattr(issues, "_registry_once", lambda: ([], ""))
    auth.clear()
    tracker.set_src("web", "t", "")
    yield
    auth.clear()
    tracker.clear_src()


def _win(conn, until="", since="", note=""):
    iid = tracker.create(conn, "고객사 나 — 새 버전 전달", size="S")
    conn.execute("UPDATE issue SET archived_until=?, wait_since=?, wait_note=? WHERE id=?", (until or None, since, note, iid))
    conn.commit()
    now = datetime.datetime.combine(datetime.date.fromisoformat(tracker.today_str()), datetime.time(11, 40))
    return iid, recheck_view.window(conn, tracker.get(conn, iid), token="T", now=now)


@needs_browser
def test_recheck_window_in_a_real_browser(conn, tmp_path):
    head = "#7 고객사 나 — 새 버전 전달"
    set_undo = {"act": "undo", "until": "", "since": "", "note": "", "cur": f"{_day(7)}|{_day(0)}"}
    clear_undo = {"act": "undo", "until": _day(-8), "since": _day(-50), "note": NOTE, "cur": "|", "tag": "1"}
    done_undo = {"undo": "1", "state": "open", "tags": "", "rank": "", "closed": "41", "as": "완료", "resv": "", "resv_cond": "",
                 "rc_until": _day(-8), "rc_since": _day(-50), "rc_note": NOTE}
    done = (f'<form method="post" action="/issues/7/state" data-rc-do="done" data-rc-iid="7" data-rc-head="{head}">'
            + ui.hidden("token", "T") + ui.hidden("state", "done") + ui.hidden("end", "완료") + ui.hidden("was", "open")
            + ui.hidden("back", "/issues") + '<button type="submit" class="btn sm ghost">완료로</button></form>')
    pid, plain = _win(conn)
    _qid, past = _win(conn, _day(-8), _day(-50), NOTE)
    args = {"css": ui.CSS, "feel": str(ui.FEEL_JS), "swipe": ui.SWIPE_JS, "resv": ui.RESV_JS, "js": ui.RECHECK_JS, "note": NOTE, "today": _day(0), "d9": _day(9),
            "dm60": _day(-60), "future": _win(conn, _day(5), _day(-3), NOTE)[1], "plain": plain, "past": past,
            "setAns": {"ok": True, "said": f"{_wd(_day(7))}에 다시 챙긴다 · 보관함에 있다", "head": head, "undo": set_undo},
            "clearAns": {"ok": True, "said": "날짜를 지웠다 · 「대기」에 있다", "head": head, "undo": clear_undo},
            "doneAns": {"ok": True, "said": "완료로 닫았다", "undo": done_undo, "state": "done"}, "done": done}
    (tmp_path / "p.json").write_text(json.dumps(args), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])

    first, note, back, today, d9, since = got["edit"]
    assert (first["lab"], first["dis"]) == ("바꾼 것이 없다", True)
    assert (note["lab"], note["dis"]) == ("적은 것만 바꾸기", False) and (back["lab"], back["dis"]) == ("바꾼 것이 없다", True)
    assert (today["lab"], today["dis"], today["day"]) == ("내일부터 고를 수 있다", True, "")
    assert (d9["lab"], d9["dis"], d9["day"]) == (f"{_wd(_day(9))}에 다시 챙긴다", False, _wd(_day(9)))
    assert got["sn"] == [False, "since"] and (since["lab"], since["dis"]) == ("적은 것만 바꾸기", False)

    assert not got["set"]["open"] and got["set"]["toast"] == f"{head}\n{_wd(_day(7))}에 다시 챙긴다 · 보관함에 있다"
    assert got["set"]["undo"] and got["set"]["hold"]
    path, sent = got["setPost"]
    assert path == f"/issues/{pid}/recheck" and sent == {"token": "T", "act": "set", "was": "|", "back": "", "at": _day(7), "day": _day(1),
                                                    "note": "", "since": _day(0), "fmt": "json"}
    assert got["undoPost"] == [f"/issues/{pid}/recheck", {**set_undo, "token": "T", "fmt": "json"}]
    assert got["afterUndo"]["toast"] == f"{head}\n되돌렸다" and not got["afterUndo"]["undo"]
    assert got["heard"] == [[f"{_wd(_day(7))}에 다시 챙긴다 · 보관함에 있다", True], ["되돌렸다", True]] and got["reloads"] == 1

    assert got["refused"]["open"] and got["refused"]["err"] == "그새 바뀌었다 — 창을 다시 연다. 아무것도 바꾸지 않았다"

    assert got["clear"]["toast"] == f"{head}\n날짜를 지웠다 · 「대기」에 있다" and got["clear"]["undo"]
    assert got["clearPost"][1]["act"] == "clear" and got["clearPost"][1]["was"] == f"{_day(-8)}|{_day(-50)}"
    assert got["at9"] == [True, 0] and got["at11"] == 1          # 10초 동안 서 있고, 걷힌 뒤 한 번 다시 연다

    assert got["done"]["toast"] == f"{head}\n완료로 닫았다" and got["done"]["undo"]
    path, sent = got["donePost"]
    assert path == "/issues/7/state" and sent == {"token": "T", "state": "done", "end": "완료", "was": "open", "back": "/issues", "fmt": "json"}
    assert got["doneUndo"] == ["/issues/7/state", {**done_undo, "token": "T", "fmt": "json"}]
    assert got["doneAfter"]["toast"] == f"{head}\n닫기를 취소했다 — 열림으로 돌아갔다"

    assert got["phone"] == {"bottom": 0, "width": 390, "wide": [0, 0], "go": True}
    assert got["desk"] == [420, 0]


def test_done_button_close_and_undo_restore_the_three(conn, monkeypatch):
    """판·시트의 「완료로」가 보내는 폼(`/state`, end=완료, fmt=json)으로 닫고 그 답의 undo 를 되보내면 세 칸이 돌아온다 — 설정 칸
    (`/set`)의 닫기와 달리 이 길의 취소는 다시 챙길 날을 되살린다."""
    monkeypatch.setattr(issues, "_emit_unblocked", lambda rows, iid: None)
    iid = tracker.create(conn, "이슈", size="S")
    conn.execute("UPDATE issue SET archived_until=?, wait_since=?, wait_note=? WHERE id=?", (_day(-8), _day(-50), NOTE, iid))
    conn.commit()
    code, body, _loc = issues.handle_state(iid, {"state": ["done"], "end": ["완료"], "was": ["open"], "fmt": ["json"]})
    got = json.loads(body)
    r = tracker.get(conn, iid)
    assert code == 200 and r["state"] == "done" and (r["archived_until"], r["wait_since"], r["wait_note"]) == (None, "", "")
    form = {k: [v] for k, v in got["undo"].items() if v is not None}
    form["fmt"] = ["json"]
    assert issues.handle_state(iid, form)[0] == 200
    r = tracker.get(conn, iid)
    assert r["state"] == "open" and (r["archived_until"], r["wait_since"], r["wait_note"]) == (_day(-8), _day(-50), NOTE)
