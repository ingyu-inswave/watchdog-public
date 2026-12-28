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
from test_flow_page import NOW, _closed, _fact, _issue, _rows, _sess


def _hidden_tail(h):
    """행의 숨은 시트 재료(`.rp-acts`·`.rp-info`)."""
    return h[h.index('<div class="rp-acts" hidden>'):]


def _info(h):
    return h[h.index('<div class="rp-info" hidden>'):] if '<div class="rp-info" hidden>' in h else ""


def _primary(h):
    return re.search(r'<div class="rp-p" data-rp-primary>(.*?)</div></div>', _hidden_tail(h), re.S).group(1)


# ── 서버: 숨은 시트 재료(줄의 차례와 조건은 test_flow_lines.py) ───────────────────

def test_sheet_carries_the_same_lines_as_the_panel_without_the_log():
    """데스크톱 판과 같은 줄(기록 쓰기만 뺀다, 이슈 #20145 판단 39)과 채운 단추 하나. 줄 하나가 `.rp-acts` 의 자식 하나라 엔진이 줄마다 복제한다."""
    (r,) = _rows([_issue(5)])
    h = fv.row_html(r, token="T")
    assert re.search(r'<div class="wf-row" data-nav-item data-key="issue-5"[^>]* data-lp data-rp-full>', h) and "data-dp-root" not in h
    assert _info(h) == ""                                      # 띄운 적도 다음 판도 없으면 덧줄이 없다
    acts = _hidden_tail(h)
    for _k, line in fv.panel_lines(r, token="T", phone=True):
        assert line in acts
    assert _primary(h) == fv.panel_primary(r, token="T")[1] and 'href="/issues/5#info"' in _primary(h)
    # 묶음 사이 빈 자리 — 띄우기 | 고정…값 고치기 | 완료로(넓게)
    assert re.findall(r'<hr class="([^"]+)">(?:<[a-z]+ data-pl="([a-z]+)")', acts) == [("wf-gap", "pin"), ("wf-gap end", "done")]
    assert h.count("data-nav-main") == 1 and h.count("data-nav-item") == 1
    assert '<span class="wf-t" data-lp-t data-wd-name>' in h and '<span class="wf-st" data-lp-m ' in h


def test_issueless_row_sheet_is_short_and_goes_to_the_session_list():
    (r,) = _rows([], sess=[dict(_sess(None, "wait", "question", bg="dddddddd"), stop=True)])
    h = fv.row_html(r, token="T")
    assert r["free"] and "data-lp>" in h                        # 줄 하나라 반 높이로 연다
    assert "세션 끄기" in _hidden_tail(h) and 'href="/sessions?s=dddddddd"' in _primary(h) and 'href="/issues/' not in h


def test_halt_row_has_no_sheet():
    h = fv.render_list([], token="T", halts=[("develop", "까닭")], now=NOW)
    h = h[h.index('<div class="wf-row"'):]
    assert 'data-key="halt-develop"' in h and "data-noiid" in h
    assert not [x for x in ("data-lp-m", "data-lp-t", "rp-acts", "rp-info", "rowmenu", "data-swipe") if x in re.sub(r"<a .*?</a>", "", h, flags=re.S)]


def test_decision_row_carries_the_shared_board_and_its_primary():
    """열린 결정이 있는 행(`row["board"]`) — 행이 판의 원본 뿌리(`data-dp-root`)·시트 92%·판 보존 표식을 달고, 숨은 덧줄에
    공유 결정 판(흐름 꼴, 복귀 `back=flow`)과 그 줄, 줄 끝에 주 단추(`decision_panel.go`)."""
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
    pri = re.search(r'<div class="rp-p" data-rp-primary>(<button[^>]*>)', tail).group(1)
    assert f'data-dp-go data-dkey="dec-{iid}"' in pri
    info = tail[tail.index('<div class="rp-info" hidden>'):]
    assert f'<form class="dp" data-dkey="dec-{iid}"' in info and 'name="back" value="flow"' in info
    assert "밀어 두기" in info and "결정 화면에서 보기" in info and "dp-dfr" not in info
    assert h.count('<form class="dp"') == 1 and h.count("data-dp-go") == 1 and h.count("data-nav-main") == 1


def test_attach_boards_picks_the_latest_member_with_open_decisions():
    """답할 결정을 품은 이슈(`ask_iid`)가 없으면 사슬 구성원 가운데 열린 결정이 있는 가장 늦은 이슈 하나 — 결정 없는 행·이슈 없는 행은
    판이 없다(`ask_iid` 가 먼저인 것은 test_flow_lines.py)."""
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


# ── 덧줄 ─────────────────────────────────────────────────────────────────────

def _done(issues_, fups, facts, **kw):
    """닫힌 #1 과 그 후속 — 최근 끝남 #1 행."""
    rows = _rows(issues_, followups={1: fups}, ffacts={1: _fact(1, "done"), **facts}, **kw)
    return next(r for r in rows if r["iid"] == 1)


def test_done_row_info_says_sessions_files_and_a_lost_followup():
    r = _done([_closed(1)], [], {1: dict(_fact(1, "done"), files_n=2, mine="이어서 <b>해</b>", sess_n=3)})
    info = _info(fv.row_html(r, token="T"))
    assert "첨부 파일 2개 · 이슈 정보 면에서" in info
    assert "세션 3번 띄움 · 나: 이어서 &lt;b&gt;해&lt;/b&gt;" in info and "<b>해</b>" not in info
    assert fv.FU_MISSING in _info(fv.row_html(dict(r, fu_missing=True), token="T"))


def test_done_row_with_code_keeps_2415_fix_lines_and_info_block():
    import codestage_view
    from test_flow_view import _code
    r = _done([_closed(1), _issue(2408)], [(2408, "부모 연결")], {1: _fact(1, "done", rep_n=1), 2408: _fact(2408)})
    item = {"repo": "watchdog", "label": "관제소", "rid": 5, "iid": 1, "k": "fail", "word": "배포 실패", "fix": "deploy",
            "done": 1, "n": 3, "end": "배포 확인", "steps": [("ok", "머지 게이트", "", ""), ("fail", "배포", "", "")]}
    r["code"] = _code("fail", "배포 실패", "관제소", items=[item])
    r["code_meta"] = {"state": "done", "end_kind": "완료", "done_at": "2026-10-14T12:00:00"}
    _lp, sheet = fv._sheet(r, token="T", now=NOW)
    fix = codestage_view.fix_lines(r["code"]["items"], NOW)
    lines = re.findall(r'href="([^"]+)"', dict(fv.panel_lines(r, token="T", phone=True, now=NOW))["merge"])
    assert lines == re.findall(r'href="([^"]+)"', fix) and all(f'href="{x}"' in sheet for x in lines)     # 다음 걸음은 세션·머지 묶음의 줄
    info = sheet[sheet.index('<div class="rp-info" hidden>'):]
    block = codestage_view.issue_info(r["code"], r["code_meta"], NOW)
    assert block in info


def test_running_row_sheet_opens_the_latest_session_spot():
    (r,) = _rows([_issue(1, "doing")], sess=[_sess(1, "work", "working")],
                 ffacts={1: dict(_fact(1, "doing", sess_n=2), sid8="abcd1234", mine="계속")})
    h = fv.row_html(r, token="T")
    assert 'href="/issues/1/talk#s-abcd1234"' in _primary(h)
    assert '<p class="wf-si">세션 2번 띄움 · 1회차 · 나: 계속</p>' in _info(h)


# ── 값 표(이슈 #20284 S4) ─────────────────────────────────────────────────────

VT_ORDER = ["stage", "now", "block", "report", "merge", "holds", "first", "left", "closed", "repo", "note"]


def _brief(first, *, state="open", closed="", blocking=(), left=()):
    """목록 요약(`workspan.index` 값) 꼴 — 값 표와 `issues._work_span` 이 읽는 키만."""
    return {"first": first, "first_state": state, "first_closed": closed, "end": None, "blocking": list(blocking),
            "left": list(left), "size": 2 + len(blocking) + len(left), "start": "2026-10-13T09:00:00",
            "first_title": "처음 이슈 제목", "last_closer": first, "reopen": None}


def _vt(h):
    """값 표 html 하나 — `<dl class="wf-vt">…</dl>`."""
    m = re.search(r'<dl class="wf-vt">.*?</dl>', h, re.S)
    return m.group(0) if m else ""


def _vt_keys(h):
    return re.findall(r'<div data-vt="([a-z]+)">', _vt(h))


def _vt_row(h, key):
    m = re.search(rf'<div data-vt="{key}"><dt>([^<]+)</dt><dd>(.*?)</dd></div>', _vt(h), re.S)
    return (m.group(1), m.group(2)) if m else None


def _subseq(keys, order):
    it = iter(order)
    return all(k in it for k in keys)


def _nums(text):
    return {int(n) for n in re.findall(r"#(\d+)", text)}


def _linked(dd):
    """dd 안의 번호 링크 — 번호마다 `<a href="/issues/N">#N</a>` 여야 센다."""
    return {int(n) for href, n in re.findall(r'<a href="([^"]+)">#(\d+)</a>', dd) if href == ui.addr(f"/issues/{n}")}


def test_value_table_rows_and_links():
    """닫힌 처음 이슈 — 막는 것 셋·남겨 둔 것 둘·닫힌 때. 줄 차례는 단계 · 지금 · 막는 것 … 의 부분열, 막는 것·남겨 둔 것 번호는
    `workspan.list_title` 의 번호와 같고 번호마다 그 이슈 링크다."""
    import workspan
    w = _brief(20181, state="done", closed="2026-10-14T09:00:00", blocking=[20182, 20190, 20183], left=[20300, 20301])
    from test_flow_view import _stage
    (r,) = _rows([_closed(20181)])
    # 흐름이 「일 아직」 행에 다는 값(test_workspan_list 경우 2) — 막힘 표지, 까닭·덧말 없음, 단계 dict 는 그대로
    r = dict(r, work=w, work_wait=True, lead="block", why="", note=[], closed_text="닫힘 6시간 전",
             stage=_stage(closed=True, reqs=[{"id": 1, "state": "merged"}]))
    h = fv.value_table(r)
    keys = _vt_keys(h)
    assert keys[:3] == ["stage", "now", "block"] and _subseq(keys, VT_ORDER) and "left" in keys and "closed" in keys
    blocks, lefts = workspan.list_title(w, 20181).split("\n")
    name, dd = _vt_row(h, "block")
    assert name == "막는 것" and _plain(dd).startswith("일 아직 — ") and "이것들이 닫혀야 일이 끝난다" in dd
    assert _linked(dd) == _nums(blocks) == {20182, 20183, 20190}
    assert re.findall(r"#(\d+)", _plain(dd)) == ["20182", "20183", "20190"]          # 작은 번호부터
    name, dd = _vt_row(h, "left")
    assert name == "남겨 둔 것" and _linked(dd) == _nums(lefts) == {20300, 20301}
    assert workspan.LEFT_TITLE_TAIL.removeprefix(" — ") in dd
    assert _vt_row(h, "closed") == ("닫힌 때", "닫힘 6시간 전")
    name, dd = _vt_row(h, "stage")
    assert name == "단계" and f"<b>{fv.WAIT_STAGE}</b>" in dd
    assert _vt_row(h, "now")[0] == "지금" and "막힘" in _vt_row(h, "now")[1]
    # 열린 처음 이슈가 자기도 막으면 「이 이슈」가 맨 앞이다
    own = dict(r, work=_brief(20181, blocking=[20181, 20190]), work_wait=False, closed=False, closed_text="")
    assert _plain(_vt_row(fv.value_table(own), "block")[1]).startswith("일 아직 — 이 이슈 · #20190")


def test_value_table_member_row_merge_report_repo_note():
    """구성원 행 — 「처음 이슈」 링크, why 의 「큐 N」 마디는 「머지」 줄로 가고 「지금」 줄에는 없다, 안 본 리포트, 「전체」의 저장소, 덧말."""
    (r,) = _rows([_issue(20190)])
    r = dict(r, work=_brief(20181, blocking=[20181, 20190]), lead="wait", why="머지 차례 · 큐 2630", note=["조용함 28분", "안 닫힘"],
             unseen=[20190], repo="")
    h = fv.value_table(r, names=True)
    keys = _vt_keys(h)
    assert _subseq(keys, VT_ORDER) and {"now", "report", "merge", "first", "repo", "note"} <= set(keys) and "block" not in keys
    assert _vt_row(h, "merge") == ("머지", "큐 2630")
    now = _plain(_vt_row(h, "now")[1])
    assert "머지 차례" in now and "큐 2630" not in now
    name, dd = _vt_row(h, "first")
    assert name == "처음 이슈" and _linked(dd) == {20181} and "처음 이슈 제목" in dd
    assert fv.UNSEEN_WORD in _vt_row(h, "report")[1] and "data-unseen" not in h and "wf-unseen" not in h   # 「봤음」 지우기(`unmark`)는 행 꼬리 표지만 본다
    assert _vt_row(h, "note") == ("덧말", "조용함 28분 · 안 닫힘")
    import scope
    assert _vt_row(h, "repo") == ("저장소", scope.name(""))
    assert "repo" not in _vt_keys(fv.value_table(r))                                  # 「전체」가 아니면 저장소 줄이 없다
    # 저장소 글 안의 큐(「관제소 큐 12 차례 기다림」)도 머지 줄로 가고 지금 줄은 남은 글이다
    q = fv.value_table(dict(r, why="관제소 큐 12 차례 기다림"))
    assert _vt_row(q, "merge")[1] == "큐 12" and _plain(_vt_row(q, "now")[1]).endswith("관제소 차례 기다림")


def test_sheet_has_value_table_once():
    """시트 덧줄 맨 앞이 값 표 하나 — 옛 일 알약 줄(`wf-swk`)은 없고, 계보 세 줄 가운데 「일 시작」·「일 끝」만 뒤에 남는다(「처음 이슈」는 값 표에만)."""
    (r,) = _rows([_issue(20190)])
    r = dict(r, work=_brief(20181, blocking=[20181, 20190]))
    _lp, sheet = fv._sheet(r, token="T", now=NOW)
    info = _info(sheet)
    assert info.startswith('<div class="rp-info" hidden><dl class="wf-vt">') and info.count('class="wf-vt"') == 1
    assert "wf-swk" not in sheet
    assert "<dt>일 시작</dt>" in info and "<dt>일 끝</dt>" in info and info.count("<dt>처음 이슈</dt>") == 1
    assert info.index("<dt>처음 이슈</dt>") < info.index("</dl>") < info.index("<dt>일 시작</dt>")
    (lone,) = _rows([_issue(5)])                                      # 값이 하나도 없는 행 — 빈 값 표를 두지 않는다
    assert "wf-vt" not in fv.row_html(lone, token="T") and fv.value_table(lone) == ""


def _plain(h):
    return re.sub(r"<[^>]+>", "", h)


# ── 스크립트: 등록과 30초 갱신 ─────────────────────────────────────────────────

def test_flow_js_registers_the_long_press_sheet_on_list_rows():
    js = ui.FLOW_JS
    m = re.search(r"S\.detail\('\[data-pane=list\]', '\[data-lp\]\[data-key\]', \{(.*?)\}\);", js, re.S)
    assert m, "흐름 행 시트 등록이 없다"
    cfg = m.group(1)
    for part in ("title: '[data-lp-t]'", "extra: '.rp-info'", "menu: '.rp-acts > *'",
                 "primary: '[data-rp-primary]'", "lines: true", "key: 'data-key'", "full: '[data-rp-full]'", "open: sheetOpen", "close: sheetClose"):
        assert part in cfg, part
    assert "meta:" not in cfg                                      # 시트 머리 꼬리 복제(`.sd-m`)는 값 표가 대신한다(이슈 #20284 S4)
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
  await ctx.addInitScript(() => { try { if (localStorage.getItem('wd.sfold') === null) localStorage.setItem('wd.sfold', 'block stall new'); } catch (e) {} });   /* 대기 접이는 펴 둔다(이슈 #20361 작업 5) */
  await ctx.addInitScript(() => { const f = window.fetch.bind(window);
    window.fetch = (u, o) => (o && o.method === 'POST')
      ? f(u, o).then(() => ({ ok: true, status: 200, redirected: true, url: location.origin + '/issues' })) : f(u, o); });
  await ctx.route('**/*', async (route) => {
    const req = route.request(), u = new URL(req.url());
    if (u.origin !== ORIGIN) return route.abort();
    if (req.method() === 'POST') { log.posts.push({ path: u.pathname, body: req.postData() || '' });
      return route.fulfill({ status: 200, contentType: 'text/html', body: '<p>ok</p>' }); }
    log.gets.push(u.pathname + u.search);
    const body = u.pathname === '/issues' ? P.page : u.pathname === '/issues/flow' ? P.list
      : `<p>쪽 ${u.pathname}</p>`;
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
    lines: on ? [...s.querySelectorAll('.sd-lines [data-pl]')].filter((x) => x.getClientRects().length).map((x) => x.getAttribute('data-pl')) : [],
    board: on && !!s.querySelector('.rp-info form.dp'),
    foot: on ? [...s.querySelectorAll('.sd-foot .sd-b')].map((x) => ({ text: x.textContent, disabled: !!x.disabled })) : [] }; });
const toast = (page) => page.evaluate(() => { const t = document.querySelector('.nx-toast span'); return t ? t.textContent : null; });
const n = (log, p) => log.gets.filter((x) => x === p).length;
try {
  /* 탭 = 링크대로 결정 카드가 펴진 대화(시트 아님, 이슈 #20145) */
  { const { ctx, page } = await open(PHONE);
    await tap(page, link('issue-' + IID));
    await page.waitForURL('**/issues/' + IID + '/talk#dec');
    out.tap = new URL(page.url()).pathname + new URL(page.url()).hash;
    await ctx.close(); }
  /* 길게 누름 = 시트(결정 판 92%·줄·주 단추), 주소 그대로. 뒤로 = 시트만 닫힘(판단 86). 결정 없는 행은 줄만, 채운 「정보 열기」 = 상세 */
  { const { ctx, page } = await open(PHONE);
    const cdp = await ctx.newCDPSession(page);
    await hold(page, cdp, link('issue-' + IID));
    out.held = await sheet(page);
    await page.goBack(); await page.clock.runFor(400); await wait(100);
    out.back = await sheet(page);
    await hold(page, cdp, link('issue-' + PLAIN));
    out.plain = await sheet(page);
    /* 「정보 열기」는 정보를 고른 링크라 표지(#info)를 단다 — 산 세션이어도 정보 면이 대화로 넘기지 않는다(이슈 #20090) */
    await tap(page, '.sheet.on .sd-foot a.sd-b[href$="/issues/' + PLAIN + '#info"]');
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
    await page.evaluate(() => window.addEventListener('click', (e) => e.preventDefault()));      /* 손을 떼면 링크대로 들어간다 */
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
    """폰(390, 터치) 실제 `/issues` 쪽(render_page, 셸 자산 인라인) — 탭은 결정 카드, 길게 누름은 시트(열린 결정이 있으면 결정 판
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
    assert got["tap"] == f"/issues/{iid}/talk#dec"
    held = got["held"]
    assert held["on"] and held["full"] and held["path"] == "/issues" and held["board"]
    assert held["title"] == f"#{iid} 결정 걸린 이슈"   # 시트 머리도 번호와 제목 사이 띄움(행 CSS 여백이 시트엔 없다 — live 실측)
    rest = ["launch", "pin", "asker", "next", "recheck", "archive", "state", "edit", "done"]   # 다시 챙길 날 줄(#20147)은 보관 바로 위
    assert held["lines"] == ["info", *rest]
    assert held["foot"] == [{"text": "물음 1개 중 0개 골랐다", "disabled": True}]
    assert got["back"]["on"] is False and got["back"]["path"] == "/issues"
    pl = got["plain"]
    assert pl["on"] and pl["full"] and not pl["board"] and [x["text"].split()[-2:] for x in pl["foot"]] == [["정보", "열기"]]
    assert pl["lines"] == rest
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


def test_mine_sheet_move_line():
    """폰 시트 재료에도 판과 같은 「옮기기」 단추 넷이 있고, 채운 단추는 「완료」다(이슈 #20152 판 1 작업 4)."""
    import mine_view
    import test_flow
    from test_flow_view import _me
    (r,) = test_flow._rows([_me(6)])
    r["mb"] = mine_view.item_of(r, NOW.date())
    _lp, sheet = fv._sheet(r, token="T", now=NOW)
    acts = sheet[sheet.index('<div class="rp-acts" hidden>'):]
    assert re.findall(r'data-mine-to="(\w+)"', acts) == ["now", "wait", "todo", "decide"]
    assert 'data-pl="done"' in _primary(sheet)
