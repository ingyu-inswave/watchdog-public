"""web/decpanel.js 의 순수 함수(이슈 #2349 Task 5, 판단 53·80·81·82) — 주 단추 글·잠금(`label`)과 판 폼의 값 → POST 목록(`posts`).

node 위에서 `window`·`document` 를 빈 값을 주는 최소 가짜로 두고 스크립트를 실은 뒤 `window.esqDecPanel` 을 부른다
(test_decide_js.py 와 같은 방식). node 가 없으면 건너뛴다. DOM 연결은 글자 단언으로만 잰다(라이브 손짓은 Task 9)."""
import json
import os
import re
import shutil
import subprocess
import urllib.parse

import pytest

import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — decpanel.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
var noop = function(){};
var document = {addEventListener: noop, querySelector: function(){ return null; },
                querySelectorAll: function(){ return []; }, documentElement: {}};
var window = {addEventListener: noop};
"""


def _call(expr):
    src = str(ui.DECPANEL_JS)
    return _node(_HARNESS + src + "\nvar P = window.esqDecPanel;\nconsole.log(JSON.stringify(" + expr + "));")


def _label(blocks):
    return _call(f"P.label({json.dumps(blocks)})")


def _posts(meta, entries, token="T", iid=7, back="now"):
    out = _call(f"P.posts({json.dumps(meta)}, {json.dumps(entries)}, {json.dumps(token)}, {iid}, {json.dumps(back)})")
    return [(p["action"], urllib.parse.parse_qsl(p["data"])) for p in out]


_B = {"kind": "bundle", "n": 2, "picked": 2, "prop": True, "changed": False, "sq": False, "text": False}


def test_label_single_bundle():
    assert _label([_B]) == {"text": "제안대로 답하기 (물음 2)", "disabled": False}
    assert _label([dict(_B, changed=True)]) == {"text": "고른 대로 답하기 (물음 2)", "disabled": False}
    assert _label([dict(_B, picked=1, prop=False)]) == {"text": "물음 2개 중 1개 골랐다", "disabled": True}
    assert _label([dict(_B, sq=True)]) == {"text": "현 상태 유지로 답하기", "disabled": False}


def test_label_single_opt_has_no_count():
    assert _label([dict(_B, kind="opt", n=1, picked=1)]) == {"text": "제안대로 답하기", "disabled": False}
    assert _label([dict(_B, kind="opt", n=1, picked=0, prop=False)]) == {"text": "물음 1개 중 0개 골랐다", "disabled": True}


def test_label_free_text():
    free = {"kind": "free", "n": 1, "picked": 0, "prop": False, "changed": False, "sq": False}
    assert _label([dict(free, text=False)]) == {"text": "답 보내기", "disabled": True}
    assert _label([dict(free, text=True)]) == {"text": "답 보내기", "disabled": False}


def test_label_many():
    assert _label([_B, _B]) == {"text": "제안대로 답하기 (결정 2)", "disabled": False}
    assert _label([_B, dict(_B, picked=0)]) == {"text": "답하기 (결정 2 중 1)", "disabled": False}
    assert _label([dict(_B, picked=0), dict(_B, picked=1)]) == {"text": "답하기 (결정 2 중 0)", "disabled": True}
    assert _label([_B, dict(_B, changed=True)]) == {"text": "고른 대로 답하기 (결정 2)", "disabled": False}


_M11 = {"did": "11", "kind": "bundle", "prop": "b", "sq": "", "nq": 2, "def": {"b0": "0", "b1": "1"}}
_M12 = {"did": "12", "kind": "opt", "prop": "2", "sq": "3", "nq": 1, "def": {"opt": "2"}}
_TB = [["token", "T"], ["back", "now"]]


def test_posts_accept_proposals_when_untouched():
    got = _posts([_M11], _TB + [["d11_b0", "0"], ["d11_b1", "1"], ["note", ""]])
    assert len(got) == 1
    action, data = got[0]
    assert action == "/issues/7/decisions/accept-proposals"
    assert ("d", "11:b") in data and ("token", "T") in data and ("back", "now") in data
    raw = _call(f"P.posts({json.dumps([_M11])}, {json.dumps(_TB + [['d11_b0', '0'], ['d11_b1', '1']])}, 'T', 7, 'now')")
    assert "d=11%3Ab" in raw[0]["data"]


def test_posts_answer_when_changed():
    got = _posts([_M11], _TB + [["d11_b0", "1"], ["d11_b1", "0"]])
    assert got == [("/decisions/11/answer", [("token", "T"), ("back", "now"), ("b0", "1"), ("b1", "0")])]
    got = _posts([_M11], _TB + [["d11_b0", "1"], ["d11_b1", "0"], ["note", "고칠 곳"]])
    assert ("note", "고칠 곳") in got[0][1]
    # 제안 그대로여도 덧붙인 글이 있으면 answer 로 간다 — accept-proposals 는 글을 못 싣는다
    got = _posts([_M11], _TB + [["d11_b0", "0"], ["d11_b1", "1"], ["note", "왜"]])
    assert got[0][0] == "/decisions/11/answer" and ("note", "왜") in got[0][1]


def test_posts_status_quo_and_single_text():
    got = _posts([_M12], _TB + [["d12_opt", "2"], ["d12_sq", "3"]])
    assert got == [("/decisions/12/answer", [("token", "T"), ("back", "now"), ("opt", "3"), ("sq", "1")])]
    got = _posts([_M12], _TB + [["d12_opt", "2"], ["note", "왜"]])
    assert got == [("/decisions/12/answer", [("token", "T"), ("back", "now"), ("opt", "2"), ("text", "왜")])]
    free = {"did": "13", "kind": "free", "prop": "", "sq": "", "nq": 1, "def": {}}
    got = _posts([free], _TB + [["d13_text", " 이렇게 "]])
    assert got == [("/decisions/13/answer", [("token", "T"), ("back", "now"), ("text", "이렇게")])]
    assert _posts([free], _TB + [["d13_text", "  "]]) == []


def test_posts_mixed_two_decisions():
    m14 = {"did": "14", "kind": "opt", "prop": "", "sq": "", "nq": 1, "def": {}}
    got = _posts([_M11, _M12, m14], _TB + [["d11_b0", "0"], ["d11_b1", "1"], ["d12_opt", "1"]])
    assert [a for a, _ in got] == ["/issues/7/decisions/accept-proposals", "/decisions/12/answer"]
    assert ("d", "11:b") in got[0][1] and ("d", "14:") not in got[0][1]
    assert ("opt", "1") in got[1][1]


def test_posts_base_prefix():
    out = _call(f"P.posts({json.dumps([_M12])}, {json.dumps(_TB + [['d12_opt', '1']])}, 'T', 7, 'now', '/wd')")
    assert out[0]["action"] == "/wd/decisions/12/answer"


def test_decpanel_wiring():
    js = str(ui.DECPANEL_JS)
    for s in ("[data-dp-go]", "esqSwipe.defer(", "posts:", "{s}초 안에 되돌리기", "esqRowPanel.open(",
              "손댈 것을 다 끝냈다", "data-dirty", "esqRecent.add(", "window.nxRefetch", "rp-gone",
              "이미 답했다 — 다른 곳에서", "결정 다시 열기", "new URLSearchParams("):
        assert s in js, s


def test_posts_carry_their_decision_ids():
    """리뷰 I2(a) — POST 마다 그 POST 가 답하는 결정 id 를 단다. 일부만 받아졌을 때 받아진 결정을 다시 보내지 않는 데 쓴다."""
    m14 = {"did": "14", "kind": "opt", "prop": "", "sq": "", "nq": 1, "def": {}}
    out = _call(f"P.posts({json.dumps([_M11, _M12, m14])}, "
                f"{json.dumps(_TB + [['d11_b0', '0'], ['d11_b1', '1'], ['d12_opt', '1'], ['d14_opt', '2']])}, 'T', 7, 'now')")
    assert [p["dids"] for p in out] == [[11], [12], [14]]


def test_decpanel_partial_failure_wiring():
    """리뷰 I2(a) — 엔진의 onFail({sent, left}) 를 받아 받아진 결정을 기억하고(`gone`), 손댈 것을 다시 받는다. 다시 누르면
    받아진 결정은 POST 목록에서 뺀다 — `handle_answer` 는 열린 결정인지 보지 않는다(`bin/issue-answer` 가 답한 결정을 고쳐
    답하는 길이라 서버에서 막지 않았다)."""
    js = str(ui.DECPANEL_JS)
    for s in ("onFail:function(r){", "gone[d]=1", "filter(function(m){return !gone[+m.did]&&!flying[+m.did];})",
              "dids:q.dids", "window.nxRefetch(document.querySelector('.nw-todo[data-src]'))"):
        assert s in js, s


_M15 = {"did": "15", "kind": "opt", "prop": "3", "sq": "3", "nq": 1, "def": {}}


def test_status_quo_proposal_counts_as_proposal():
    """리뷰 I1 — 제안이 현 상태 유지(서버가 그 상자를 미리 켠다)면 주 단추는 서버 `go_label` 과 같은 「현 상태 유지로 답하기」,
    결정 여럿이면 「제안대로」에 들고, 덧붙인 글이 없으면 accept-proposals 로 `d=15:3` 을 보낸다."""
    en = _TB + [["d15_sq", "3"]]
    one = _call(f"P.label([P.state({json.dumps(_M15)}, {json.dumps(en)})])")
    assert one == {"text": "현 상태 유지로 답하기", "disabled": False}
    en2 = en + [["d11_b0", "0"], ["d11_b1", "1"]]
    two = _call(f"P.label([P.state({json.dumps(_M11)}, {json.dumps(en2)}), P.state({json.dumps(_M15)}, {json.dumps(en2)})])")
    assert two == {"text": "제안대로 답하기 (결정 2)", "disabled": False}
    got = _posts([_M15], en)
    assert got == [("/issues/7/decisions/accept-proposals", [("token", "T"), ("back", "now"), ("d", "15:3")])]
    got = _posts([_M15], en + [["note", "왜"]])
    assert got == [("/decisions/15/answer", [("token", "T"), ("back", "now"), ("opt", "3"), ("sq", "1"), ("text", "왜")])]
    # 상자를 끄면 아무것도 안 고른 것이다 — 잠긴다
    off = _call(f"P.label([P.state({json.dumps(_M15)}, {json.dumps(_TB)})])")
    assert off == {"text": "물음 1개 중 0개 골랐다", "disabled": True}


# ── 이슈 화면 뿌리(`[data-dp-root]`, 이슈 #2344 판 4) — 진짜 브라우저로 잰다 ─────────────────────────────

def test_issue_root_wiring_leaves_the_now_screen_path_alone():
    """뿌리는 `.rp-row` 또는 `[data-dp-root]`(복제본 `.sheet`·`.rp-panel` 안은 아니다). 지금 쪽 행만 손댈 것을 다시 받고
    데스크톱 판을 다음 행으로 옮긴다 — 이슈 화면 뿌리는 flow.js `_wfAnswered` 를 부른다."""
    js = str(ui.DECPANEL_JS)
    for s in ("var ROOT='.rp-row,[data-dp-root]';", "!r.closest('.sheet,.rp-panel')", "var rp=row.matches('.rp-row');",
              "window._wfAnswered(row)", "if(rp&&!S.phone()&&window.esqRowPanel){", "formFor(key,root)"):
        assert s in js, s


PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
needs_browser = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")

_ROOT_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test', IID = P.iid;
const out = {};
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(f){ for (let i = 0; i < 60 && !f(); i++) await wait(50); }
/* 쪽 하나 — `/issues` 는 그 장면의 쪽, 패널·목록 조각은 서버 글, POST 는 받아 적는다. 가로챈 응답의 303 을 fetch 가 따라가지
   못해(Playwright route) 쪽의 fetch 가 POST 만 「`/issues` 로 돌아왔다」(흐름 복귀 `back=flow` 의 PRG)로 바꿔 돌려준다 */
async function open(pageHtml, opts, listBody){
  const ctx = await b.newContext(opts);
  const log = { posts: [], gets: [], gone: false };
  await ctx.addInitScript(() => { const f = window.fetch.bind(window);
    window.fetch = (u, o) => (o && o.method === 'POST')
      ? f(u, o).then(() => ({ ok: true, status: 200, redirected: true, url: location.origin + '/issues' })) : f(u, o); });
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (req.method() === 'POST') { log.posts.push({ path: u.pathname, body: req.postData() || '' });
      return route.fulfill({ status: 200, contentType: 'text/html', body: '<p>ok</p>' }); }
    log.gets.push(u.pathname);
    if (u.pathname === `/issues/${IID}/panel`) return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: log.gone ? P.panelGone : P.panel });
    const other = /^\/issues\/(\d+)\/panel$/.exec(u.pathname);   /* 다른 행의 패널 — 판 없는 조각 */
    if (other) return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: `<div data-panel="${other[1]}"><p>패널 ${other[1]}</p></div>` });
    if (u.pathname === '/issues/flow') return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: listBody || P.list });
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: pageHtml });
  });
  const page = await ctx.newPage();
  await page.clock.install();
  await page.goto(ORIGIN + '/issues');
  await page.clock.runFor(200);
  return { ctx, page, log };
}
const n = (log, p) => log.gets.filter((x) => x === p).length;
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.nx-toast span'); return t ? t.textContent : null; });
const PANEL = `/issues/${IID}/panel`, DESK = { viewport: { width: 1280, height: 900 } };
async function desk(){
  const o = await open(P.desk, DESK);
  await until(() => n(o.log, PANEL) >= 1); await o.page.clock.runFor(100);
  await o.page.waitForSelector('[data-pane=detail] [data-dp-root] [data-dp-go]');
  return o;
}
try {
  /* 데스크톱 패널 — 보기를 바꾸고 주 단추 → 판이 접히고 유예 토스트, 10초 뒤 POST, 받아지면 패널·목록을 다시 받는다 */
  { const { ctx, page, log } = await desk();
    const go = '[data-pane=detail] [data-dp-go]';
    out.first = await page.textContent(go);
    await page.click('[data-pane=detail] .dp-opt:has(input[value="2"])');
    out.picked = await page.textContent(go);
    await page.click(go); await page.clock.runFor(400);
    out.folded = await page.evaluate(() => getComputedStyle(document.querySelector('[data-pane=detail] [data-dp-root]')).display);
    out.deferToast = await toast(page);
    out.postsDuringUndo = log.posts.length;
    await page.clock.runFor(10500);
    await until(() => n(log, PANEL) >= 2 && n(log, '/issues/flow') >= 1);
    await wait(200); await page.clock.runFor(50);
    out.posts = log.posts; out.panelGets = n(log, PANEL); out.listGets = n(log, '/issues/flow');
    out.sentToast = await toast(page);
    out.recent = await page.evaluate(() => JSON.parse(sessionStorage.getItem('dlg-recent') || '[]').map((x) => [x.iid, x.kind, x.dids]));
    out.boardBack = await page.evaluate(() => { const r = document.querySelector('[data-pane=detail] [data-dp-root]');
      return !!r && getComputedStyle(r).display !== 'none'; });
    await ctx.close(); }
  /* 되돌리기 — 판을 되살리고 아무것도 안 보낸다 */
  { const { ctx, page, log } = await desk();
    await page.click('[data-pane=detail] .dp-opt:has(input[value="1"])');
    await page.click('[data-pane=detail] [data-dp-go]'); await page.clock.runFor(400);
    await page.click('.nx-toast button'); await page.clock.runFor(11000); await wait(300);
    out.undo = { posts: log.posts.length, panelGets: n(log, PANEL), shown: await page.evaluate(() =>
      getComputedStyle(document.querySelector('[data-pane=detail] [data-dp-root]')).display !== 'none') };
    await ctx.close(); }
  /* 복제본 안의 뿌리 표식은 뿌리가 아니다 — 시트(`.sheet`)에 든 판의 주 단추를 눌러도 이 파일은 보내지 않는다 */
  { const { ctx, page, log } = await desk();
    await page.evaluate(() => { const s = document.createElement('div'); s.className = 'sheet on';
      s.innerHTML = document.querySelector('[data-pane=detail] [data-dp-root]').outerHTML; document.body.appendChild(s);
      s.querySelector('input[value="2"]').click(); });
    await page.click('.sheet [data-dp-go]'); await page.clock.runFor(11000); await wait(300);
    out.clone = { posts: log.posts.length, toast: await toast(page) };
    await ctx.close(); }
  /* 판단 85 — 판에서 고른 채 다른 곳에서 답했다: 30초 갱신이 받은 패널에 그 판이 없으면 「이미 답했다」 줄 + 주 단추 잠금,
     보기를 다시 바꿔도 잠긴 채 */
  { const { ctx, page, log } = await desk();
    await page.click('[data-pane=detail] .dp-opt:has(input[value="2"])');
    log.gone = true;
    await page.clock.runFor(30500);
    await until(() => n(log, PANEL) >= 2); await wait(200); await page.clock.runFor(50);
    const st = () => page.evaluate(() => { const r = document.querySelector('[data-pane=detail] [data-dp-root]');
      const g = r && r.querySelector('.rp-gone');
      return { line: g ? g.textContent : null, locked: r.querySelector('[data-dp-go]').disabled,
               dirty: r.querySelector('form.dp').hasAttribute('data-dirty') }; });
    out.goneLocked = await st();
    await page.click('[data-pane=detail] .dp-opt:has(input[value="1"])');
    out.goneAfterPick = await st();
    out.gonePosts = log.posts.length;
    await ctx.close(); }
  /* 폰 — 목록 행이 원본 뿌리(폰 시트가 원본 단추를 누르는 길): 행을 접고, 받아지면 목록만 다시 받는다(패널 없음) */
  { const { ctx, page, log } = await open(P.phone, { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
    await page.evaluate(() => { const i = document.querySelector('.wf-row input[value="2"]'); i.checked = true;
      i.dispatchEvent(new Event('change', { bubbles: true })); document.querySelector('.wf-row [data-dp-go]').click(); });
    await page.clock.runFor(400);
    out.phoneFolded = await page.evaluate(() => getComputedStyle(document.querySelector('.wf-row')).display);
    await page.clock.runFor(10500);
    await until(() => n(log, '/issues/flow') >= 1);
    out.phone = { posts: log.posts.map((p) => p.path), panelGets: n(log, PANEL), listGets: n(log, '/issues/flow') };
    await ctx.close(); }
  /* 리뷰 I1 — 유예 중인 결정이 답할 수 있는 꼴로 다시 서도 두 번째 누름은 POST 를 또 보내지 않는다. 데스크톱: 답 → 다른 행 누름 →
     처음 행으로 돌아와 아직 열린 판을 새로 받음 → 다시 고르고 주 단추 */
  { const { ctx, page, log } = await desk();
    await page.click('[data-pane=detail] .dp-opt:has(input[value="2"])');
    await page.click('[data-pane=detail] [data-dp-go]'); await page.clock.runFor(400);
    const t0 = await toast(page);
    await page.click('[data-key="issue-90"] [data-nav-main]');
    await until(() => n(log, "/issues/90/panel") >= 1); await wait(100); await page.clock.runFor(50);
    await page.click(`[data-key="issue-${IID}"] [data-nav-main]`);
    await until(() => n(log, PANEL) >= 2); await wait(100); await page.clock.runFor(50);
    await page.waitForSelector('[data-pane=detail] [data-dp-root] [data-dp-go]');
    await page.click('[data-pane=detail] .dp-opt:has(input[value="1"])');
    await page.click('[data-pane=detail] [data-dp-go]'); await page.clock.runFor(400);
    const t1 = await toast(page);
    await page.clock.runFor(10500); await wait(300); await page.clock.runFor(11000); await wait(300);
    /* 토스트는 남은 초를 세므로 글 앞머리와 되돌리기 단추로 같은 유예 토스트인지 본다 */
    const head = (t) => String(t || '').split(' — ')[0];
    out.twiceDesk = { posts: log.posts.map((p) => [p.path, p.body]), toasts: [head(t0), head(t1)],
                      undoAfter: /초 안에 되돌리기$/.test(t1 || '') };
    await ctx.close(); }
  /* 폰: 시트로 답 → 유예 중 거르기 칸이 목록을 강제로 다시 받아 접힌 행이 열린 새 행으로 갈림 → 새 행에서 다시 답 */
  { const { ctx, page, log } = await open(P.phone, { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }, P.phoneList);
    const answer = (v) => page.evaluate((v) => { const i = document.querySelector(`.wf-row input[value="${v}"]`); i.checked = true;
      i.dispatchEvent(new Event('change', { bubbles: true })); document.querySelector('.wf-row [data-dp-go]').click(); }, v);
    await answer('2'); await page.clock.runFor(400);
    await page.evaluate(() => window._wfRefresh());
    await until(() => n(log, '/issues/flow') >= 1); await wait(100); await page.clock.runFor(50);
    const swapped = await page.evaluate(() => getComputedStyle(document.querySelector('.wf-row')).display !== 'none');
    await answer('1'); await page.clock.runFor(400);
    await page.clock.runFor(10500); await wait(300); await page.clock.runFor(11000); await wait(300);
    out.twicePhone = { swapped, posts: log.posts.map((p) => [p.path, p.body]) };
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture
def _no_sessions(monkeypatch):
    import sessionlist as sl
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


@needs_browser
def test_issue_panel_root_answers_folds_and_refetches_in_a_browser(_no_sessions, tmp_path):
    """이슈 화면(#2344 판 4) — 패널의 결정 자리(`[data-dp-root]`)가 원본 뿌리다. 데스크톱: 보기를 고르면 주 단추 글이 바뀌고,
    누르면 판이 접히고 「n초 안에 되돌리기」, 10초 뒤 `back=flow` 로 POST, 받아지면 패널·목록을 다시 받는다(flow.js
    `_wfAnswered`)·「방금 처리」 기록. 되돌리기는 판을 되살리고 아무것도 안 보낸다. 시트 복제 안의 표식은 뿌리가 아니다.
    폰: 행이 원본 뿌리면 행을 접고 목록만 다시 받는다."""
    import decision_panel
    import flow_view as fv
    import tracker
    from test_flow_panel import NOW, _seed_panel_issue
    iid = _seed_panel_issue()
    conn = tracker.connect()
    try:
        rows = tracker.decisions(conn, iid, state="open")
        issue = tracker.get(conn, iid)
    finally:
        conn.close()
    (did,) = [int(r["id"]) for r in rows]
    _c, panel = fv.render_panel("TOK", iid, now=NOW)
    lst = (f'<div data-pane="list"><div class="wf-row" data-nav-item data-key="issue-{iid}">'
           f'<a class="wf-go" data-nav-main href="/issues/{iid}">#{iid}</a></div>'
           f'<div class="wf-row" data-nav-item data-key="issue-90"><a class="wf-go" data-nav-main href="/issues/90">#90</a></div></div>')
    scripts = "".join(f"<script>{s}</script>" for s in (ui.SWIPE_JS, ui.RECENT_DONE_JS, ui.DECPANEL_JS, ui.FLOW_JS))
    desk = f'<!doctype html><meta charset="utf-8"><div>{lst}<div data-pane="detail" hidden></div></div>{scripts}'
    board = decision_panel.render("TOK", issue, rows, prior={}, back="flow") + decision_panel.go(iid, rows)
    phone_list = (f'<div data-pane="list"><div class="wf-row" data-nav-item '
                  f'data-key="issue-{iid}" data-dp-root><a class="wf-go" href="/issues/{iid}">#{iid}</a><div hidden>{board}</div>'
                  f'</div></div>')
    phone = (f'<!doctype html><meta charset="utf-8"><div>{phone_list}<div data-pane="detail" hidden></div></div>{scripts}')
    (tmp_path / "p.json").write_text(json.dumps({"iid": iid, "panel": panel, "list": lst, "desk": desk, "phone": phone,
                                                 "phoneList": phone_list,
                                                 "panelGone": re.sub(r'<section class="wf-dec".*?</section>', "", panel, flags=re.S)}),
                                     encoding="utf-8")
    js = tmp_path / "root.mjs"
    js.write_text(_ROOT_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["first"] == "물음 1개 중 0개 골랐다" and got["picked"] == "고른 대로 답하기"
    assert got["folded"] == "none" and got["deferToast"].startswith(f"#{iid} 고른 대로 답했다 — ")
    assert got["postsDuringUndo"] == 0
    (post,) = got["posts"]
    assert post["path"] == f"/decisions/{did}/answer"
    assert urllib.parse.parse_qsl(post["body"]) == [("token", "TOK"), ("back", "flow"), ("opt", "2")]
    assert got["panelGets"] == 2 and got["listGets"] == 1
    assert got["sentToast"] == f"#{iid} 답을 보냈다 — 되돌리려면 「지금」 화면 「방금 처리」에서 「결정 다시 열기」"
    assert got["recent"] == [[iid, "answer", [did]]]
    assert got["boardBack"] is True                               # 다시 받은 패널(사본 서버는 같은 판을 낸다)
    assert got["undo"] == {"posts": 0, "panelGets": 1, "shown": True}
    assert got["clone"] == {"posts": 0, "toast": None}
    assert got["phoneFolded"] == "none"
    assert got["phone"] == {"posts": [f"/decisions/{did}/answer"], "panelGets": 0, "listGets": 1}
    assert got["goneLocked"] == {"line": "이미 답했다 — 다른 곳에서", "locked": True, "dirty": False}
    assert got["goneAfterPick"]["locked"] is True and got["gonePosts"] == 0
    # 리뷰 I1 — 유예 중 같은 결정의 두 번째 답은 보내지 않는다(처음 답 하나만 · 유예 토스트는 그대로 — 새 토스트가 유예를 걷지 않는다)
    first = [f"/decisions/{did}/answer", "token=TOK&back=flow&opt=2"]
    assert got["twiceDesk"] == {"posts": [first], "toasts": [f"#{iid} 고른 대로 답했다"] * 2, "undoAfter": True}
    assert got["twicePhone"] == {"swapped": True, "posts": [first]}
