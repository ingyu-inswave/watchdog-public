"""폰 길게 누름 동작 시트(이슈 #2344 판 4, #2280 판단 41·83·85·86) — 차례별 행의 숨은 시트 재료(`flow_view._sheet`)와
`web/flow.js` 의 등록, 그리고 실제 브라우저에서 길게 누름 → 시트 → 뒤로(닫힘) → 고르고 답(10초 유예, 그 사이 30초 갱신이
접힌 행을 갈지 않는다)까지. 브라우저 장면은 Playwright·node 가 없으면 건너뛴다(test_decpanel_js.py 와 같은 길)."""
import json
import os
import re
import subprocess
import urllib.parse

import pytest
from helpers import inline_assets, new_issue

import flow_view as fv
import tracker
import ui
from test_decpanel_js import PW, needs_browser
from test_flow_page import NOW, _closed, _fact, _issue, _round_end, _rows, _sess


def _hidden_tail(h):
    """행의 숨은 시트 재료 — `.wf-a` 뒤(`.rp-acts`·`.rp-info`)."""
    return h[h.index('<div class="rp-acts" hidden>'):]


def _lines(h):
    """시트 줄(`.rp-acts` 의 자식)의 글 — 아이콘 글자를 뺀 이름."""
    acts = re.search(r'<div class="rp-acts" hidden>(.*?)(?:<div class="rp-p"|</div>$|</div><div class="rp-info")',
                     _hidden_tail(h), re.S).group(1)
    names = re.findall(r'<span class="msr"[^>]*>[a-z_]+</span> ([^<]+)</(?:a|button)>', acts)
    return [n.strip() for n in names]


# ── 서버: 숨은 시트 재료 ──────────────────────────────────────────────────────

def test_issue_row_sheet_lines_in_order_without_decision():
    """결정 없는 이슈 행 — 줄은 행 동작(늘 아이콘+글) · 세션에 보내기(대화 면) · 이슈 열기. 주 단추·덧줄·결정 표식 없음."""
    (r,) = _rows([_issue(5)])
    h = fv.row_html(r, token="T")
    assert r["action"]["kind"] == "launch"
    assert re.search(r'<div class="wf-row" data-nav-item data-key="issue-5"[^>]* data-lp>', h)
    assert "data-dp-root" not in h and "data-rp-full" not in h
    # 덧줄은 「세션 n번 띄움」 한 줄뿐(이슈 #2417 판단 8·9 — 결정 판 없음)
    assert '<div class="rp-info" hidden><p class="wf-si">세션 0번 띄움</p></div>' in h
    assert "data-rp-primary" not in h
    assert _lines(h) == ["띄우기", fv.SHEET_PIN, fv.SHEET_TALK, fv.SHEET_OPEN]
    tail = _hidden_tail(h)
    assert 'href="/issues/5#launch"' in tail and 'href="/issues/5/talk"' in tail and 'href="/issues/5#info"' in tail
    assert h.count("data-nav-main") == 1                       # Enter 표적은 본문 링크 하나
    assert h.index('<div class="wf-a">') < h.index('<div class="rp-acts" hidden>')
    assert '<span class="wf-t" data-lp-t data-wd-name>' in h and '<span class="wf-st" data-lp-m ' in h


def test_round_end_row_adds_next_round_line_before_talk():
    (r,) = _rows([_issue(5)])
    r["next_bg"] = "abcd1234"
    h = fv.row_html(r, token="T")
    assert _lines(h) == ["띄우기", fv.SHEET_ROUND, fv.SHEET_PIN, fv.SHEET_TALK, fv.SHEET_OPEN]
    form = re.search(r'<form action="/sessions/launch" method="post">(.*?)</form>', _hidden_tail(h), re.S).group(1)
    for k, v in (("token", "T"), ("iid", "5"), ("s", "abcd1234"), ("back", "flow")):
        assert f'name="{k}" value="{v}"' in form, k


def test_issueless_row_sheet_is_the_row_action_only():
    (r,) = _rows([], sess=[_sess(None, "wait", "question", bg="dddddddd")])
    h = fv.row_html(r, token="T")
    assert r["free"] and "data-lp>" in h
    # 웹 터미널 「답하기」는 걷었다(#2395) — 그 세션을 보는 화면 「열기」 한 줄이다
    assert _lines(h) == ["열기"] and fv.SHEET_TALK not in h and fv.SHEET_OPEN not in h
    assert 'target="_blank"' not in _hidden_tail(h)


def test_halt_row_has_no_sheet():
    h = fv._halt_row("develop", "", NOW)
    assert "data-lp" not in h and "rp-acts" not in h


def test_decision_row_carries_the_shared_board_and_its_primary():
    """열린 결정이 있는 행(`row["board"]`) — 행이 판의 원본 뿌리(`data-dp-root`)·시트 92%·판 보존 표식을 달고, 숨은 덧줄에
    공유 결정 판(복귀 `back=flow`), 줄 끝에 주 단추(`decision_panel.go`)."""
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "결정 행")
        text = f"{tracker.DECISION_PREFIX} A 로 갈까 B 로 갈까 — 1) A 2) B"
        import issues
        issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, text), text)
        conn.commit()
        (r,) = _rows([_issue(iid)], dcounts=tracker.open_decision_counts(conn))
        fv._attach_boards(conn, [r])
    finally:
        conn.close()
    assert r["board"]["issue"]["id"] == iid
    h = fv.row_html(r, token="T")
    assert re.search(rf' data-lp data-dp-root data-rp-full data-rp-keep data-ask-iid="{iid}">', h)   # #20004 2.6 보내는 중 자리
    tail = _hidden_tail(h)
    assert _lines(h) == ["답하기", fv.SHEET_PIN, fv.SHEET_TALK, fv.SHEET_OPEN]
    pri = re.search(r'<div class="rp-p" data-rp-primary>(<button[^>]*>)', tail).group(1)
    assert f'data-dp-go data-dkey="dec-{iid}"' in pri
    info = tail[tail.index('<div class="rp-info" hidden>'):]
    assert f'<form class="dp" data-dkey="dec-{iid}"' in info and 'name="back" value="flow"' in info
    assert h.count('<form class="dp"') == 1 and h.count("data-dp-go") == 1 and h.count("data-nav-main") == 1


def test_attach_boards_picks_the_latest_member_with_open_decisions():
    """사슬 구성원 가운데 열린 결정이 있는 가장 늦은 이슈(「답하기」 `dec_iid` 와 같은 규칙) 하나 — 결정 없는 행·이슈 없는 행은
    판이 없다."""
    conn = tracker.connect()
    try:
        a, b, c = (new_issue(conn, t) for t in ("앞", "뒤", "결정 없음"))
        import issues
        for i in (a, b):
            text = f"{tracker.DECISION_PREFIX} 고를까 — 1) 예 2) 아니오"
            issues.decision_from_log(conn, i, tracker.add_log(conn, i, text), text)
        conn.commit()
        rows = [{"free": False, "iid": a, "member_ids": [a, b]}, {"free": False, "iid": c, "member_ids": [c]},
                {"free": True, "iid": None}]
        fv._attach_boards(conn, rows)
    finally:
        conn.close()
    assert rows[0]["board"]["issue"]["id"] == b
    assert "board" not in rows[1] and "board" not in rows[2]


# ── 이슈 #2417 — 최근 끝남 행 시트 줄 차례·주 단추·덧줄(판단 8·9·24), 그 밖 행의 세션 줄 ─────────────────

def _primary(h):
    """주 단추 — (글, href 또는 폼 action)."""
    m = re.search(r'<div class="rp-p" data-rp-primary>(.*?)</div></div>', _hidden_tail(h), re.S)
    if not m:
        return None
    p = m.group(1)
    text = re.sub(r"<[^>]+>", "", re.sub(r'<span class="msr"[^>]*>[a-z_]+</span>', "", p)).strip()
    ref = re.search(r'(?:href|action)="([^"]+)"', p).group(1)
    ic = re.search(r'<span class="msr"[^>]*>([a-z_]+)</span>', p).group(1)
    return text, ref, ic


def _info(h):
    t = _hidden_tail(h)
    return t[t.index('<div class="rp-info" hidden>'):] if '<div class="rp-info" hidden>' in t else ""


def _done(issues_, fups, facts, **kw):
    """닫힌 #1 과 그 후속 — 최근 끝남 #1 행."""
    rows = _rows(issues_, followups={1: fups}, ffacts={1: _fact(1, "done"), **facts}, **kw)
    return next(r for r in rows if r["iid"] == 1)


def test_done_launch_row_sheet_order_and_primary():
    r = _done([_closed(1), _issue(2408)], [(2408, "부모 연결")],
              {1: _fact(1, "done", rep_n=1), 2408: _fact(2408, title="새 판")})
    assert r["verdict"] == "launch"
    h = fv.row_html(r, token="T")
    assert _lines(h) == ["리포트 열기", fv.SHEET_PIN, fv.SHEET_TALK, fv.SHEET_OPEN]
    assert _primary(h) == ("후속 #2408 띄우러 가기", "/issues/2408#launch", "launch")
    tail = _hidden_tail(h)
    assert 'href="/issues/1/report/91"' in tail and 'href="/issues/1/talk"' in tail
    info = _info(h)
    assert '<p class="wf-si"><b>후속 #2408</b> <span class="nw-k st-warn">대기 · 띄운 적 없음</span> · 새 판 (부모 연결)</p>' in info
    assert "리포트 1개 · 최신: 리포트" in info and "세션 0번 띄움" in info and "첨부 파일" not in info


def test_done_many_followups_sheet():
    fids = [1619, 1620, 1621, 1622]
    rows = _rows([_closed(1611), _closed(1619)] + [_issue(i) for i in fids[1:]],
                 followups={1611: [(i, "부모 연결") for i in fids]},
                 ffacts={1611: _fact(1611, "done", rep_n=1), 1619: _fact(1619, "done"),
                         **{i: _fact(i) for i in fids[1:]}})
    r = next(x for x in rows if x["iid"] == 1611)
    h = fv.row_html(r, token="T")
    assert _primary(h) == ("후속 #1620 띄우러 가기", "/issues/1620#launch", "launch")
    assert _lines(h) == ["후속 #1621 띄우러 가기", "후속 #1622 띄우러 가기", "후속 #1619 열기 (닫힘)", "리포트 열기",
                         fv.SHEET_PIN, fv.SHEET_TALK, fv.SHEET_OPEN]
    tail = _hidden_tail(h)
    assert 'href="/issues/1621#launch"' in tail and 'href="/issues/1619"' in tail


def test_done_check_row_primary_opens_first_open_followup():
    r = _done([_closed(1), _issue(4, "doing")], [(4, "[인계] 로그")], {4: _fact(4, "doing", sess_n=1)},
              sess=[_sess(4, "work", "working")])
    assert r["verdict"] == "check"
    h = fv.row_html(r, token="T")
    assert _primary(h) == ("후속 #4 열기", "/issues/4", "arrow_right_alt")
    assert _lines(h) == [fv.SHEET_PIN, fv.SHEET_TALK, fv.SHEET_OPEN]
    assert "· 이슈 4 ([인계] 로그)" in _info(h) and "리포트 없음" in _info(h)


def test_done_end_row_primary_is_latest_report_of_n():
    r = _done([_closed(1)], [], {1: _fact(1, "done", rep_n=3)})
    assert r["verdict"] == "end"
    h = fv.row_html(r, token="T")
    assert _primary(h) == ("최신 리포트 열기 (3개 중)", "/issues/1/report/93", "description")
    assert _lines(h) == [fv.SHEET_PIN, fv.SHEET_TALK, fv.SHEET_OPEN]


def test_done_end_row_without_report_primary_is_open_issue():
    r = _done([_closed(1)], [], {1: dict(_fact(1, "done"), files_n=2, mine="이어서 <b>해</b>", sess_n=3)})
    h = fv.row_html(r, token="T")
    assert _primary(h) == (fv.SHEET_OPEN, "/issues/1#info", "article")      # 정보를 고른 링크 표지(#20090)
    assert _lines(h) == [fv.SHEET_PIN, fv.SHEET_TALK]                                         # 위 줄에 「이슈 열기」 없음
    info = _info(h)
    assert "리포트 없음" in info and "첨부 파일 2개 · 이슈 정보 면에서" in info
    assert "세션 3번 띄움 · 나: 이어서 &lt;b&gt;해&lt;/b&gt;" in info and "<b>해</b>" not in info


def test_round_end_row_primary_is_next_round_form():
    (r,) = _rows([_issue(5)], sess=[_round_end(5, bg="abcd1234ffff")])
    assert r["verdict"] == "launch" and r["next_bg"] == "abcd1234"
    h = fv.row_html(r, token="T")
    text, ref, ic = _primary(h)
    assert (text, ref, ic) == (fv.SHEET_ROUND, "/sessions/launch", "play_circle")
    assert fv.SHEET_ROUND not in _lines(h) and _lines(h) == [fv.SHEET_PIN, fv.SHEET_TALK, fv.SHEET_OPEN]
    pri = re.search(r'<div class="rp-p" data-rp-primary>(.*?)</div></div>', _hidden_tail(h), re.S).group(1)
    for k, v in (("token", "T"), ("iid", "5"), ("s", "abcd1234"), ("back", "flow")):
        assert f'name="{k}" value="{v}"' in pri, k


def test_done_row_with_code_keeps_2415_fix_lines_first_and_info_block():
    import codestage_view
    from test_flow_view import _code
    r = _done([_closed(1), _issue(2408)], [(2408, "부모 연결")], {1: _fact(1, "done", rep_n=1), 2408: _fact(2408)})
    item = {"repo": "watchdog", "label": "관제소", "rid": 5, "iid": 1, "k": "fail", "word": "배포 실패", "fix": "deploy",
            "done": 1, "n": 3, "end": "배포 확인", "steps": [("ok", "머지 게이트", "", ""), ("fail", "배포", "", "")]}
    r["code"] = _code("fail", "배포 실패", "관제소", items=[item])
    r["code_meta"] = {"state": "done", "end_kind": "완료", "done_at": "2026-10-14T12:00:00"}
    _lp, sheet = fv._sheet(r, token="T", now=NOW)
    fix = codestage_view.fix_lines(r["code"]["items"], NOW)
    acts = sheet[sheet.index('<div class="rp-acts" hidden>') + len('<div class="rp-acts" hidden>'):]
    assert acts.startswith(fix)                                                 # #2415 다음 걸음이 맨 앞
    info = sheet[sheet.index('<div class="rp-info" hidden>'):]
    block = codestage_view.issue_info(r["code"], r["code_meta"], NOW)
    assert block in info and info.index(block) < info.index("<b>후속 #2408</b>")
    assert _primary(fv.row_html(r, token="T", now=NOW))[0] == "후속 #2408 띄우러 가기"


def test_other_rows_keep_their_lines_with_talk_href_and_session_line():
    (r,) = _rows([_issue(1, "doing")], sess=[_sess(1, "work", "working")],
                 ffacts={1: dict(_fact(1, "doing", sess_n=2), sid8="abcd1234", mine="계속")})
    assert r["bucket"] == "run" and r["talk_href"] == "/issues/1/talk#s-abcd1234"
    h = fv.row_html(r, token="T")
    assert _lines(h) == ["열기", fv.SHEET_PIN, fv.SHEET_TALK, fv.SHEET_OPEN] and _primary(h) is None
    assert 'href="/issues/1/talk#s-abcd1234"' in _hidden_tail(h)
    assert '<p class="wf-si">세션 2번 띄움 · 나: 계속</p>' in _info(h)


# ── 스크립트: 등록과 30초 갱신 ─────────────────────────────────────────────────

def test_flow_js_registers_the_long_press_sheet_on_list_rows():
    js = ui.FLOW_JS
    m = re.search(r"S\.detail\('\[data-pane=list\]', '\[data-lp\]\[data-key\]', \{(.*?)\}\);", js, re.S)
    assert m, "흐름 행 시트 등록이 없다"
    cfg = m.group(1)
    for part in ("title: '[data-lp-t]'", "meta: '[data-lp-m]'", "extra: '.rp-info'", "menu: '.rp-acts > *'",
                 "primary: '[data-rp-primary]'", "lines: true", "key: 'data-key'", "full: '[data-rp-full]'"):
        assert part in cfg, part
    assert "esqRowPanel" not in js and "rp-panel" not in js        # 데스크톱 오른쪽 판(rowpanel.js)은 이 화면 몫이 아니다


def test_list_refresh_waits_while_an_answer_is_held():
    """판단 83 — 결정 판에서 낸 답의 10초 유예 중에는 30초 갱신이 목록을 갈지 않는다(접힌 원본 행이 떨어지면 답할 수 있는 새
    행이 되살아난다). 행동은 아래 브라우저 장면이 잰다."""
    body = re.search(r"function busy\(\)\{(.*?)\n  \}", ui.FLOW_JS, re.S).group(1)
    assert "esqSwipe.pending()" in body


# ── 실제 브라우저 ──────────────────────────────────────────────────────────

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const ORIGIN = 'https://wd.test', IID = P.iid, PLAIN = P.plain;
const out = {};
const b = await chromium.launch();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(f){ for (let i = 0; i < 80 && !(await f()); i++) await wait(50); }
/* `/issues` 는 실제 render_page 쪽, `/issues/flow` 는 같은 목록 조각(갈았는지는 노드 표지로 본다), 그 밖 GET 은 빈 쪽.
   POST 는 받아 적고, 쪽의 fetch 는 POST 를 「`/issues` 로 돌아왔다」(back=flow PRG)로 바꿔 돌려준다(Playwright route 가
   303 을 fetch 에 못 따라가게 한다 — test_decpanel_js.py 와 같은 길) */
async function open(opts){
  const ctx = await b.newContext(opts);
  const log = { posts: [], gets: [] };
  await ctx.addInitScript(() => { const f = window.fetch.bind(window);
    window.fetch = (u, o) => (o && o.method === 'POST')
      ? f(u, o).then(() => ({ ok: true, status: 200, redirected: true, url: location.origin + '/issues' })) : f(u, o); });
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (req.method() === 'POST') { log.posts.push({ path: u.pathname, body: req.postData() || '' });
      return route.fulfill({ status: 200, contentType: 'text/html', body: '<p>ok</p>' }); }
    log.gets.push(u.pathname + u.search);
    const body = u.pathname === '/issues' ? P.page : u.pathname === '/issues/flow' ? P.list : `<p>쪽 ${u.pathname}</p>`;
    return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body });
  });
  const page = await ctx.newPage();
  await page.clock.install();
  await page.goto(ORIGIN + '/issues');
  await page.clock.runFor(100);
  return { ctx, page, log };
}
const PHONE = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true };
const link = (k) => `[data-pane=list] [data-key="${k}"] [data-nav-main]`;
async function centre(page, sel){ await page.locator(sel).scrollIntoViewIfNeeded();
  const r = await page.locator(sel).boundingBox(); return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) }; }
/* 길게 누름 — 진짜 터치(CDP). 엔진의 500ms 는 쪽 시계로, 브라우저 손짓 판정(길게 누름이라 click 을 안 낸다)은 실제 시간으로 */
async function hold(page, cdp, sel){
  const at = await centre(page, sel), pt = [{ x: at.x, y: at.y, id: 1 }];
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: pt });
  await page.clock.runFor(600); await wait(800);
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  await page.clock.runFor(500); await wait(100);     /* 시트를 연 손가락의 뒤따르는 click 삼킴(web/sheet.js, 450ms)이 풀리게 */
}
async function tap(page, sel){ const at = await centre(page, sel); await page.touchscreen.tap(at.x, at.y); }
const sheet = (page) => page.evaluate(() => { const s = document.querySelector('.sheet');
  const on = !!s && s.classList.contains('on');
  return { on, full: on && s.classList.contains('full'), path: location.pathname,
    title: on ? (s.querySelector('.sd-t') || {}).textContent : null,
    lines: on ? [...s.querySelectorAll('.sd-lines .sd-b')].map((x) => x.textContent.replace(/^\s*[a-z_]+\s*/, '').trim()) : [],
    board: on && !!s.querySelector('.rp-info form.dp'),
    foot: on ? [...s.querySelectorAll('.sd-foot .sd-b')].map((x) => ({ text: x.textContent, disabled: x.disabled })) : [] }; });
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.nx-toast span'); return t ? t.textContent : null; });
const n = (log, p) => log.gets.filter((x) => x === p).length;
try {
  /* 탭 = 링크대로 이슈 상세(시트 아님) */
  { const { ctx, page } = await open(PHONE);
    await tap(page, link('issue-' + IID));
    await page.waitForURL('**/issues/' + IID);
    out.tap = new URL(page.url()).pathname;
    await ctx.close(); }
  /* 길게 누름 = 시트(결정 판 92%·줄·주 단추), 주소 그대로. 뒤로 = 시트만 닫힘(판단 86). 결정 없는 행은 줄만, 줄 「이슈 열기」 = 상세 */
  { const { ctx, page } = await open(PHONE);
    const cdp = await ctx.newCDPSession(page);
    await hold(page, cdp, link('issue-' + IID));
    out.held = await sheet(page);
    await page.goBack(); await page.clock.runFor(400); await wait(100);
    out.back = await sheet(page);
    await hold(page, cdp, link('issue-' + PLAIN));
    out.plain = await sheet(page);
    /* 「이슈 열기」는 정보를 고른 링크라 표지(#info)를 단다 — 산 세션이어도 정보 면이 대화로 넘기지 않는다(이슈 #20090) */
    await tap(page, '.sheet.on .sd-lines a.sd-b[href$="/issues/' + PLAIN + '#info"]');
    await page.waitForURL((u) => u.pathname === '/issues/' + PLAIN);
    out.plainOpen = new URL(page.url()).pathname;
    await ctx.close(); }
  /* 고르고 답 — 30초 갱신이 목록을 갈아도 시트·고른 보기는 그대로(판단 85), 주 단추는 다시 찾은 새 행의 원본을 누른다.
     유예 10초 동안 30초 갱신은 목록을 갈지 않고(접힌 행이 되살아나지 않는다), 보낸 뒤 목록을 다시 받는다(판단 83) */
  { const { ctx, page, log } = await open(PHONE);
    const cdp = await ctx.newCDPSession(page);
    await page.evaluate(() => { document.querySelector('[data-pane=list]').__old = 1; });
    await hold(page, cdp, link('issue-' + IID));
    await tap(page, '.sheet.on .dp-opt:has(input[value="2"])');
    out.picked = await sheet(page);
    await page.clock.runFor(30000); await until(() => n(log, '/issues/flow') >= 1);
    await wait(150); await page.clock.runFor(50);
    out.swapped = await page.evaluate(() => !document.querySelector('[data-pane=list]').__old);
    out.kept = { ...(await sheet(page)), checked: await page.evaluate(() =>
      (document.querySelector('.sheet.on input[type=radio]:checked') || {}).value || null) };
    await page.clock.runFor(24000);                                  /* 다음 30초 갱신 직전까지 */
    await tap(page, '.sheet.on .sd-foot .sd-b');
    await page.clock.runFor(400);
    const row = () => page.evaluate((k) => { const r = document.querySelector(`[data-pane=list] [data-key="${k}"]`);
      return r ? { display: getComputedStyle(r).display, same: !!r.__held } : null; }, 'issue-' + IID);
    out.sentSheet = (await sheet(page)).on;
    out.folded = (await row()).display;
    /* 입력 표지(이슈 #20004 설계 2.6) — 행은 유예 동안 접지 않는다. 보이는 「보내는 중」은 행 상태 칸의 알약이고(web/fresh.js),
       행 머리 표지는 숨은 판 머리(p.dp-it)에 선다. 받아지면 그 표지가 「저장됨 HH:MM」이 되고 2초 뒤 접힌다 */
    const marks = () => page.evaluate((k) => { const r = document.querySelector(`[data-pane=list] [data-key="${k}"]`);
      const vis = (x) => x.getClientRects().length > 0;
      return { pills: [...r.querySelectorAll('.fr-pend')].map((x) => [x.textContent, vis(x)]),
               marks: [...r.querySelectorAll('.fr-mark')].map((x) => [x.textContent, vis(x)]) }; }, 'issue-' + IID);
    out.sending = await marks();
    await page.evaluate((k) => { const r = document.querySelector(`[data-pane=list] [data-key="${k}"]`); r.__held = 1; window.__heldRow = r; }, 'issue-' + IID);
    out.deferToast = await toast(page);
    await page.clock.runFor(6000); await wait(300);                  /* 유예 안에서 30초 갱신 자리를 지난다 */
    out.during = { posts: log.posts.length, listGets: n(log, '/issues/flow'), row: await row() };
    await page.clock.runFor(4500); await until(() => log.posts.length >= 1);
    await until(() => page.evaluate((k) => !!document.querySelector(`[data-pane=list] [data-key="${k}"] .fr-mark.ok`), 'issue-' + IID));
    out.saved = { ...(await marks()), row: await row(), listGets: n(log, '/issues/flow') };
    await page.clock.runFor(2100);
    out.foldedAfter = await page.evaluate(() => window.__heldRow.style.height);   /* 2초 뒤 그 행을 접는다(높이 0 으로) */
    await until(() => n(log, '/issues/flow') >= 2);
    out.posts = log.posts; out.listGets = n(log, '/issues/flow');
    await ctx.close(); }
  /* 데스크톱 — 길게 눌러도 시트가 없고 오른쪽 판(rowpanel.js 의 aside#rp-panel)도 서지 않는다 */
  { const { ctx, page } = await open({ viewport: { width: 1280, height: 900 } });
    const at = await centre(page, link('issue-' + IID));
    await page.mouse.move(at.x, at.y); await page.mouse.down(); await page.clock.runFor(700); await page.mouse.up();
    out.desk = { sheet: (await sheet(page)).on, rpPanel: await page.evaluate(() => !!document.getElementById('rp-panel')) };
    /* Space — 결정 행의 숨은 판 안 접이(「글 덧붙이기」)를 열지 않는다. 열면 보이는 것 없이 키를 삼키고 30초 갱신이 멈춘다 */
    await page.focus(link('issue-' + IID));
    await page.evaluate(() => { window.__sp = null; window.addEventListener('keydown', (e) => { if (e.key === ' ') {
      window.__sp = e.defaultPrevented; e.preventDefault(); } }); });
    await page.keyboard.press(' ');
    out.space = { prevented: await page.evaluate(() => window.__sp),
                  open: await page.evaluate(() => document.querySelectorAll('[data-pane=list] details[open]').length) };
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture
def _no_sessions(monkeypatch):
    import sessionlist as sl
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


@needs_browser
def test_long_press_sheet_back_and_answer_in_a_browser(_no_sessions, tmp_path):
    """폰(390, 터치) 실제 `/issues` 쪽(render_page, 셸 자산 인라인) — 탭은 상세, 길게 누름은 시트(열린 결정이 있으면 결정 판
    92%·주 단추), 뒤로는 시트만 닫는다. 시트에서 고른 보기는 30초 갱신을 지나도 남고, 주 단추는 새 행의 원본을 눌러 10초
    유예로 `back=flow` 답을 보낸다 — 유예 중 갱신은 목록을 갈지 않는다. 데스크톱은 시트도 오른쪽 판도 없다."""
    import issues
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "결정 걸린 이슈")
        text = f"{tracker.DECISION_PREFIX} A 로 갈까 B 로 갈까 — 1) A 2) B"
        issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, text), text)
        plain = new_issue(conn, "결정 없는 이슈")
        conn.commit()
        (did,) = [int(r["id"]) for r in tracker.decisions(conn, iid, state="open")]
    finally:
        conn.close()
    page = inline_assets(fv.render_page("TOK", now=NOW))
    assert "function spaceTarget(){" in page                     # 키 층(keys.js)이 실린 쪽이라야 Space 장면이 뜻이 있다
    lst = fv.render_list_fragment("TOK", now=NOW)
    assert f'data-key="issue-{iid}"' in lst and "data-dp-root" in lst
    (tmp_path / "p.json").write_text(json.dumps({"iid": iid, "plain": plain, "page": page, "list": lst}), encoding="utf-8")
    js = tmp_path / "sheet.mjs"
    js.write_text(_JS.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert got["tap"] == f"/issues/{iid}"
    held = got["held"]
    assert held["on"] and held["full"] and held["path"] == "/issues" and held["board"]
    assert held["title"] == f"#{iid} 결정 걸린 이슈"   # 시트 머리도 번호와 제목 사이 띄움(행 CSS 여백이 시트엔 없다 — live 실측)
    assert held["lines"] == ["답하기", fv.SHEET_PIN, fv.SHEET_TALK, fv.SHEET_OPEN]
    assert held["foot"] == [{"text": "물음 1개 중 0개 골랐다", "disabled": True}]
    assert got["back"]["on"] is False and got["back"]["path"] == "/issues"
    pl = got["plain"]
    assert pl["on"] and not pl["full"] and not pl["board"] and pl["foot"] == []
    assert pl["lines"] == ["띄우기", fv.SHEET_PIN, fv.SHEET_TALK, fv.SHEET_OPEN]
    assert got["plainOpen"] == f"/issues/{plain}"
    assert got["picked"]["foot"] == [{"text": "고른 대로 답하기", "disabled": False}]
    assert got["swapped"] is True                                    # 30초 갱신이 목록을 갈았다
    assert got["kept"]["on"] and got["kept"]["checked"] == "2"
    assert got["kept"]["foot"] == [{"text": "고른 대로 답하기", "disabled": False}]
    # 이슈 #20004 설계 2.6 — 「접기는 저장된 뒤로 미룬다」: 유예 동안 행은 보이고 상태 칸에 「답함 · 보내는 중」 알약 하나
    assert got["sentSheet"] is False and got["folded"] != "none"
    assert got["sending"] == {"pills": [["답함 · 보내는 중", True]], "marks": [["답함 · 보내는 중", False]]}
    assert got["deferToast"].startswith(f"#{iid} 고른 대로 답했다 — ")
    assert got["during"]["posts"] == 0 and got["during"]["listGets"] == 1    # 유예 중 30초 갱신은 목록을 안 받는다
    assert got["during"]["row"]["display"] != "none" and got["during"]["row"]["same"] is True   # 그 행이 그대로다(갈리지 않았다)
    # 받아지면 칸이 비어 알약이 걷히고 표지는 「저장됨 HH:MM」, 2초 동안은 접지도 목록을 다시 받지도 않는다
    sv = got["saved"]
    assert sv["pills"] == [] and len(sv["marks"]) == 1 and re.fullmatch(r"저장됨 \d\d:\d\d", sv["marks"][0][0])
    assert sv["row"]["display"] != "none" and sv["listGets"] == 1
    assert got["foldedAfter"] == "0px"
    (post,) = got["posts"]
    assert post["path"] == f"/issues/{iid}/decisions/answers"
    assert urllib.parse.parse_qsl(post["body"]) == [("token", "TOK"), ("back", "flow"), ("d", str(did)), (f"d{did}_opt", "2")]
    assert got["listGets"] == 2                                      # 받아진 뒤 목록만 다시 받는다(패널 없음)
    assert got["desk"] == {"sheet": False, "rpPanel": False}
    assert got["space"] == {"prevented": False, "open": 0}       # 숨은 접이를 열지도, 키를 삼키지도 않는다
