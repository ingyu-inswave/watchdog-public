"""결정 답 그림 판 3 Task B(이슈 #2403) — 판 2 머지 전 리뷰의 Minor 셋.

1. 공유 판(web/decpanel.js)에서 그림을 올리는 중 판이 다시 그려지면(rowpanel 재그림) 막대·[그만]·실패 글이 다시 그려진 판의
   같은 블록에 선다 — 떨어진 옛 폼에 남지 않는다.
2. 판의 Enter 가로채기는 rowpanel 의 `primary` 가 Enter 를 받을 때만 — 겹창(modal)이면 쉰다. 화면이 스스로 연 판(quiet)은
   그 판을 열던 「지금」 쪽과 함께 걷었다(#20145 판 2).
3. 기록의 답 그림 줄(정보 면 기록·결정 화면 기록 보기)은 첨부가 남았는지를 그림마다가 아니라 한 번에 잰다.
"""
import base64
import json
import os
import shutil
import subprocess

import pytest

import batch
import decision_panel
import decisions as dmod
import issue_file
import rowpanel
import timeline
import tracker
import ui
from tests.test_decision_answer_image_2394 import PNG, _img
from tests.test_decision_panel import ISSUE, _row


@pytest.fixture()
def conn(monkeypatch, tmp_path):
    monkeypatch.setattr(issue_file, "FILES_DIR", str(tmp_path / "files"))
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


# ── 3. 지워진 첨부를 한 번에 잰다 ─────────────────────────────────────────────

def _answered(conn, iid, n, *, delete=()):
    did = tracker.add_decision(conn, iid, title=f"물음 {n}", body="b", options=["가", "나"])
    code, _b, _l = dmod.handle_answer(did, {"opt": ["1"]}, [_img(f"p{i}.png", PNG) for i in range(n)])
    assert code == 200
    fids = [f for _n, f in dmod.answer_attached(tracker.get_decision(conn, did)["answer"])[0]]
    for k in delete:
        issue_file.delete(conn, iid, fids[k])
    return did, fids


def _file_queries(conn):
    seen = []
    conn.set_trace_callback(lambda q: seen.append(q) if "issue_file" in q else None)
    return seen


def test_timeline_measures_all_answer_images_in_one_query(conn):
    """정보 면 기록 — 답한 결정 셋(그림 3·2·0장)의 첨부를 `issue_file` 한 번으로 잰다(그림마다 묻던 것: 5번)."""
    iid = tracker.create(conn, "그림 기록 시험", size="S")
    d1, f1 = _answered(conn, iid, 3, delete=(1,))
    d2, f2 = _answered(conn, iid, 2, delete=(0, 1))
    d3, _f3 = _answered(conn, iid, 0)
    seen = _file_queries(conn)
    evs = timeline.events(conn, iid)
    conn.set_trace_callback(None)
    assert len(seen) == 1, seen
    rows = {r["id"]: r for e in evs if e["kind"] == "dec_q" for r in e["rows"]}
    assert rows[d1]["_gone"] == {f1[1]} and rows[d2]["_gone"] == set(f2) and rows[d3]["_gone"] == frozenset()


def test_gone_map_keeps_the_issue_boundary(conn):
    """남의 이슈 첨부 번호를 꼬리에 적은 답은 지워진 것으로 친다 — `get_file` 과 같은 경계(첨부 id 로 묻고 이슈를 맞춘다)."""
    a = tracker.create(conn, "가", size="S")
    b = tracker.create(conn, "나", size="S")
    _d, (fa,) = _answered(conn, a, 1)
    tail = dmod.answer_files_suffix([("x.png", fa, issue_file.path_for(a, fa))])
    rows = [{"id": 1, "issue_id": a, "state": "answered", "answer": "1) 가" + tail},
            {"id": 2, "issue_id": b, "state": "answered", "answer": "1) 가" + tail},
            {"id": 3, "issue_id": b, "state": "open", "answer": "1) 가" + tail}]
    got = dmod.gone_map(conn, rows)
    assert got == {1: frozenset(), 2: frozenset({fa})}
    assert dmod.gone_fids(conn, b, rows[1]["answer"]) == {fa} and dmod.gone_fids(conn, a, rows[0]["answer"]) == frozenset()
    seen = _file_queries(conn)
    assert dmod.gone_map(conn, [{"id": 9, "issue_id": a, "state": "answered", "answer": "그냥 답"}]) == {9: frozenset()}
    conn.set_trace_callback(None)
    assert seen == []                                   # 그림 없는 답은 묻지 않는다


def test_decisions_record_view_batches_the_lookup(conn, monkeypatch):
    """결정 화면 「전체」 보기 — 행이 여럿이어도 `files_present` 한 번, 그림마다 `get_file` 은 부르지 않는다."""
    i1 = tracker.create(conn, "하나", size="S")
    i2 = tracker.create(conn, "둘", size="S")
    _d1, f1 = _answered(conn, i1, 2, delete=(0,))
    _answered(conn, i2, 3)
    calls = []
    real = tracker.files_present
    monkeypatch.setattr(tracker, "files_present", lambda c, pairs: calls.append(len(set(pairs))) or real(c, pairs))
    monkeypatch.setattr(tracker, "get_file", lambda *a: pytest.fail("그림마다 첨부를 따로 묻는다"))
    h = dmod.render_page("tok", {"f": ["all"]})
    assert calls == [5]
    assert h.count('class="dgot-x"') == 1 and f"/issues/{i1}/file/{f1[1]}/img" in h


# ── 1·2. 공유 판 — 다시 그려진 판의 올리기 상태, Enter 가로채기 ─────────────────────────────────

def test_wiring_redrawn_panel_adopts_upload_state_and_enter_asks_rowpanel():
    js = ui.DECPANEL_JS
    # 1 — 판이 다시 그려지면(watch 가 새 폼을 본다) 올리기를 거친 그림 상태를 새 폼으로 옮기고, 올리기 콜백은 지금 폼(fm)에 칠한다
    assert "fs.forEach(function(f){seat(f);" in js and "function seat(nf){" in js
    send = js[js.index("function sendPhotos(sh,go){"):js.index("/* 주 단추(원본·판·시트 어디든)")]
    for s in ("paintPics(form,", "paintProg(form,", "refresh(form)", "look(", "pic(form,"):
        assert s not in send, s
    # 2 — Enter 가로채기는 rowpanel 의 판정(`enterIsPrimary`)을 묻는다
    key = js[js.index("window.addEventListener('keydown'"):]
    assert "R.enterIsPrimary(t)" in key and "rp-sel" not in key
    assert "enterIsPrimary:enterIsPrimary" in ui.ROWPANEL_JS


PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
needs_browser = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")

_PANEL_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test', out = {};
const b = await chromium.launch();
try {
  const ctx = await b.newContext({ viewport: { width: 1280, height: 900 } });
  const log = { checks: 0, posts: 0 };
  let release = null;
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (u.pathname === `/issues/${P.iid}/talk/deccard`) { log.checks++;
      return route.fulfill({ status: 200, contentType: 'text/html', body: `<article class="dc-d" data-did="${P.did}" data-state="open"></article>` }); }
    if (req.method() === 'POST') { log.posts++;
      await new Promise((r) => { release = r; });          /* 올리는 중 — 시험이 풀 때까지 붙든다 */
      return route.fulfill({ status: 500, contentType: 'text/html; charset=utf-8', body: '<div class="card">관제소가 거절했다</div>' }); }
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P.page });
  });
  const page = await ctx.newPage();
  await page.goto(ORIGIN + '/now');
  const until = (f, a) => page.waitForFunction(f, a, { timeout: 5000 });
  const panel = () => page.evaluate(() => { const f = document.querySelector('.rp-panel form.dp');
    const pr = f && f.querySelector('[data-dp-prog]'), go = document.querySelector('.rp-panel [data-dp-go]');
    const ms = f && f.querySelector('[data-dp-msg]'), r = f && f.querySelector('input[type=radio][value="2"]');
    return { old: !!(f && f._old), prog: !!pr && !pr.hidden && !!pr.querySelector('.bar') && !!pr.querySelector('[data-dp-abort]'),
             go: go ? [go.textContent, go.disabled] : null, msg: ms ? ms.textContent : '', picked2: !!(r && r.checked),
             tiles: f ? f.querySelectorAll('[data-dp-tiles] .dp-pic').length : -1,
             /* 입력 표지(이슈 #20004 설계 2.6) — 원본 행 머리 표지·보내는 중 칸·토스트 */
             mark: [].map.call(document.querySelectorAll('.nw-todo .rp-row .fr-mark'), (m) => m.textContent),
             pend: localStorage.getItem('wd.pendans'),
             toast: (document.querySelector('.nx-toast span') || {}).textContent || null }; });
  /* 사람이 행을 눌러 판을 열고, 보기 2를 고르고 그림 한 장을 붙여 보낸다 — 올리기는 붙들려 있다 */
  await page.click('.rp-row .rp-cue');
  await page.click('.rp-panel .dp-opt:has(input[value="2"])');
  await page.setInputFiles('.rp-panel input[data-dp-pick]:not([capture])',
                           { name: 'a.png', mimeType: 'image/png', buffer: Buffer.from(P.png, 'base64') });
  await page.click('.rp-panel [data-dp-go]');
  await until(() => !!document.querySelector('.rp-panel [data-dp-prog]:not([hidden]) .bar'));
  for (let i = 0; i < 50 && !release; i++) await page.waitForTimeout(50);
  out.before = await panel();
  /* 다른 결정의 유예가 끝나 손댈 것을 다시 받는 사이 이 행이 한 번 빠졌다 돌아온다 — rowpanel 이 「이미 답했다」 판을 새로 짓는다 */
  /* 서버가 다시 그린 행은 표지가 없다 — 옮겨 붙이는 행 글에서도 뗀다 */
  await page.evaluate(() => { document.querySelector('.rp-panel form.dp')._old = 1;
    const r = document.querySelector('.nw-todo .rp-row'), c = r.cloneNode(true);
    c.querySelectorAll('.fr-mark').forEach((m) => m.remove()); window._rowHtml = c.outerHTML; r.remove(); });
  await page.waitForTimeout(100);
  out.goneLine = await page.evaluate(() => !!document.querySelector('.rp-panel .rp-gone'));
  await page.evaluate(() => document.querySelector('.nw-todo').insertAdjacentHTML('beforeend', window._rowHtml));
  await until(() => { const f = document.querySelector('.rp-panel form.dp'); return !!f && !f._old; });
  await page.waitForTimeout(50);
  out.redrawn = await panel();
  release(); release = null;
  await until(() => /보내지 못했다/.test((document.querySelector('.rp-panel [data-dp-msg]') || {}).textContent || ''));
  out.failed = await panel();
  out.postsAfterFail = log.posts;
  /* 2 — 겹창(검색 창 `html.sw-open`)이 떠 있으면 rowpanel 이 Enter 를 주 동작으로 받지 않는다 → 그림 판도 가로채 보내지 않는다 */
  out.openPanel = await panel();
  const c0 = log.checks;
  await page.evaluate(() => { document.documentElement.classList.add('sw-open'); if (document.activeElement) document.activeElement.blur(); });
  await page.keyboard.press('Enter'); await page.waitForTimeout(300);
  out.modalChecks = log.checks - c0;
  /* 겹창을 걷으면 rowpanel 이 받을 Enter 다 — 그림 판이 가로채 판의 주 단추(다시 보내기)를 누른다 */
  await page.evaluate(() => document.documentElement.classList.remove('sw-open'));
  await page.keyboard.press('Enter');
  for (let i = 0; i < 50 && !release; i++) await page.waitForTimeout(50);
  out.liveChecks = log.checks - c0; out.livePosts = log.posts;
  out.panelOpen = await page.evaluate(() => !document.querySelector('.rp-panel').hidden);
  if (release) release();
  await ctx.close();
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_redrawn_panel_keeps_upload_state_and_enter_follows_rowpanel(tmp_path):
    """1 — 그림을 올리는 중 판이 다시 그려지면(행이 빠졌다 돌아와 rowpanel 이 판을 새로 짓는다) 새 판의 같은 블록에 막대·[그만]이
    서고 고른 보기·그림이 남는다. 올리기가 실패하면 그 글과 「다시 보내기」가 새 판에 선다(떨어진 옛 폼이 아니라).
    2 — 판의 Enter 가로채기는 rowpanel 이 Enter 를 주 동작으로 받을 때만: 겹창이면 보내지 않고,
    겹창을 걷은 사람이 연 판이면 판의 주 단추를 누른다(판은 닫히지 않는다)."""
    rows = [_row("[결정 필요] 화면 머리 색 — 1) 그대로 2) 강조색 · 기본값(답 없으면): 2")]
    iid, did = ISSUE["id"], rows[0]["id"]
    row = rowpanel.row(key=f"nw-ask-{iid}", icon="", icon_html="", title_html=f"#{iid} 결정", tail_html="",
                       acts_html=rowpanel.acts(decision_panel.lines("TOK", iid, rows), decision_panel.go(iid, rows)),
                       info_html=decision_panel.render("TOK", ISSUE, rows, prior={}),
                       attrs=f' data-kind="ask" data-iid="{iid}"' + rowpanel.FULL + rowpanel.KEEP)
    # 셸 번들(web/fresh.js 포함)은 화면 스크립트 뒤에 실린다
    scripts = "".join(f"<script>{s}</script>" for s in (ui.FEEL_JS, ui.SWIPE_JS, ui.ROWPANEL_JS, ui.DECSEND_JS, ui.DECPANEL_JS, ui.KEEP_JS, ui.FRESH_JS))
    page = f'<!doctype html><meta charset="utf-8"><body><section class="nw-todo">{row}</section>{scripts}</body>'
    (tmp_path / "p.json").write_text(json.dumps({"iid": iid, "did": did, "page": page,
                                                 "png": base64.b64encode(PNG).decode()}), encoding="utf-8")
    js = tmp_path / "panel.mjs"
    js.write_text(_PANEL_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    b = got["before"]
    pend = json.loads(b.pop("pend"))
    assert b == {"old": False, "prog": True, "go": ["보내는 중", True], "msg": "", "picked2": True, "tiles": 1,
                 "mark": ["답함 · 보내는 중"], "toast": None}
    assert [(x["iid"], x["did"]) for x in pend] == [(iid, did)]
    assert got["goneLine"] is True
    r = got["redrawn"]
    assert json.loads(r.pop("pend")) == pend
    # 다시 그린 원본 행에 표지를 새로 달지는 않는다(올리기 시작 때 한 번) — 칸은 그대로다
    assert r == {"old": False, "prog": True, "go": ["보내는 중", True], "msg": "", "picked2": True, "tiles": 1,
                 "mark": [], "toast": None}
    f = got["failed"]
    assert f["mark"] == [] and f["pend"] is None and f["toast"] == "못 보냈다 — 다시 눌러 주세요"
    assert f["old"] is False and f["prog"] is False and f["go"] == ["다시 보내기", False] and f["picked2"] and f["tiles"] == 1
    assert f["msg"].startswith("warning보내지 못했다 — 관제소가 거절했다. ")   # 아이콘 글자 + 실패 글
    assert got["postsAfterFail"] == 1
    assert got["openPanel"]["go"] == ["다시 보내기", False] and got["openPanel"]["tiles"] == 1
    assert got["modalChecks"] == 0
    assert got["liveChecks"] == 1 and got["livePosts"] == 2 and got["panelOpen"] is True


_ENTER_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = { posts: [] }, b = await chromium.launch();
try {
  const page = await (await b.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
  await page.route('**/*', async (r) => { const q = r.request(); if (q.method() !== 'POST') return r.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P.page });
    out.posts.push([...new URLSearchParams(q.postData())].filter(([k]) => k !== 'token' && k !== 'back')); await r.abort(); });
  await page.goto(ORIGIN + '/now'); await page.click('.rp-row .rp-cue');
  await page.click(`.rp-panel fieldset[data-did="${P.ids[1]}"] .dp-opt:has(input[value="1"])`);
  /* 목록이 다시 왔다 — 숨은 원본은 첫 결정의 제안을 미리 켠 꼴이다 */
  await page.evaluate((d) => { const x = document.querySelector(`.nw-todo .rp-row fieldset[data-did="${d}"] input[value="2"]`); x.defaultChecked = x.checked = true; }, P.ids[0]);
  out.go = await page.locator('.rp-panel [data-dp-go]').innerText();
  await page.evaluate(() => { document.activeElement.blur(); }); await page.keyboard.press('Enter'); await page.waitForTimeout(800);
  await page.click('.nx-toast [data-now]'); for (let i = 0; i < 60 && !out.posts.length; i++) await page.waitForTimeout(50);
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@needs_browser
def test_panel_enter_sends_what_the_panel_showed(tmp_path):
    """이슈 #20683 — 오른쪽 판의 Enter 는 판을 닫고 원래 단추를 누르지만, 나가는 것은 숨은 원본이 아니라 판에 보인 답이다."""
    rows = [_row(f"[결정 필요] {t} — 1) 그대로 2) 강조색 · 기본값(답 없으면): 2", did=i) for i, t in ((71, "머리 색"), (72, "바닥 색"))]
    iid = ISSUE["id"]
    row = rowpanel.row(key=f"nw-ask-{iid}", icon="", icon_html="", title_html=f"#{iid} 결정", tail_html="",
                       acts_html=rowpanel.acts(decision_panel.lines("TOK", iid, rows), decision_panel.go(iid, rows)),
                       info_html=decision_panel.render("TOK", ISSUE, rows, prior={}),
                       attrs=f' data-kind="ask" data-iid="{iid}"' + rowpanel.FULL + rowpanel.KEEP)
    scripts = "".join(f"<script>{s}</script>" for s in (ui.FEEL_JS, ui.SWIPE_JS, ui.ROWPANEL_JS, ui.DECSEND_JS, ui.DECPANEL_JS, ui.FRESH_JS))
    (tmp_path / "p.json").write_text(json.dumps({"ids": [71, 72], "page": f'<!doctype html><meta charset="utf-8"><body><section class="nw-todo">{row}</section>{scripts}</body>'}), encoding="utf-8")
    (tmp_path / "e.mjs").write_text(_ENTER_JS.replace("__PW__", f"{PW}/index.mjs"), encoding="utf-8")
    p = subprocess.run([shutil.which("node"), str(tmp_path / "e.mjs"), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got == {"go": "답하기 (결정 2 중 1)", "posts": [[["d", "72"], ["d72_opt", "1"]]]}
