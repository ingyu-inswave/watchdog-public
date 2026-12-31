"""이슈 상세의 「이 화면」 칸 일곱(이슈 #20111 판 4, 시안 결정 47) — 대화·고정·지금 할 일·편집·더 보기·이슈 설정·완료.

글자 시험은 칸의 차례와 빠짐, 본문의 대신 누를 손잡이(`data-pact`), 폰에서 걷는 머리 단추(`data-pc`)와 `noscript` 를 본다. 칸 이름
따라가기(지금 할 일 줄이 조각으로 바뀔 때)와 완료·고정의 아래 알림 줄 「되돌리기」는 진짜 브라우저(Playwright)에 쪽 글자를 심어
잰다 — 없으면 건너뛴다. 진짜 콘솔에서의 폰 장면은 `tests/test_phone_top.py` 가 잰다."""
import json
import os
import re
import subprocess

import pytest

import icon_scan
import issue_file_view
import issue_report_view
import issues
import links
import talkview
import next_view as nv
import tracker
import ui
from test_decpanel_js import PW, needs_browser
from test_next_view import conn, _ok_sessions  # noqa: F401 — 픽스처(임시 DB·세션 목록 없음)
from test_page_acts import _fab, _names, _sec
from test_shell_2308 import PHONE_TOUCH


def _mk(conn, title, state="doing", **kw):  # noqa: F811
    iid = tracker.create(conn, title, size="M", **kw)
    if state != "open":
        tracker.update(conn, iid, state=state)
    return iid


def _here(html):
    return _sec(_fab(html), "fabhere")[2]


def _cells(here):
    """「이 화면」 칸을 DOM 차례로 — 빈칸은 None, 칸은 (열쇠, 이름, 아이콘, 대상)."""
    out = []
    for m in re.finditer(r'<span class="fabgap" aria-hidden="true"></span>|<(a|button) (?:type="button" )?class="fabact"([^>]*)>'
                         r'<span class="msr[^"]*" aria-hidden="true">([a-z_]+)</span><span class="fabn">([^<]+)</span>', here):
        if not m.group(1):
            out.append(None)
            continue
        attrs = m.group(2)
        key = re.search(r'data-fk="([^"]+)"', attrs).group(1)
        tgt = re.search(r'(?:href|data-fab-pact)="([^"]+)"', attrs).group(1)
        out.append((key, m.group(4), m.group(3), tgt))
    return out


def test_open_issue_gets_seven_cells_in_seat_order(conn):  # noqa: F811
    """열린 이슈 — 대화·고정·지금 할 일(답하기)·편집·더 보기·이슈 설정·완료. 아랫줄 오른쪽 끝이 대화, 윗줄에 완료(결정 47·67)."""
    a = _mk(conn, "열린 것")
    tracker.add_decision(conn, a, title="고를 것", body="b", options=("가", "나"))
    _, html = issues.render_issue_detail("tok", a)
    cells = _cells(_here(html))
    assert cells == [None, ("done", "완료로 닫기", "check_circle", "id-done"), ("set", "이슈 설정", "tune", "id-set"),
                     ("more", "더 보기", "more_horiz", "id-more"),
                     ("edit", "편집", "edit", "id-edit"), ("go", "답하기", "call_split", "id-go"),
                     ("pin", "고정", "push_pin", "id-pin"), ("talk", "대화", "chat", "id-talk")]
    # 칸마다 본문에 대신 누를 것이 하나 — 대화는 면 탭(폰에서 `location.replace`, 판 4 결정 49 · tests/test_face_swipe.py)
    for key in ("done", "set", "more", "edit", "go", "pin", "talk"):
        assert html.count(f'data-pact="id-{key}"') == 1, key
    assert "aria-current" not in _here(html)                     # 고정 안 한 이슈는 켜진 칸이 없다
    # 고정 칸은 켜고 끄는 단추다 — 「지금 페이지」(`aria-current`)가 아니라 눌림(`aria-pressed`)
    assert re.search(r'data-fk="pin" aria-pressed="false">', _here(html))


def test_closed_pinned_issue_drops_done_and_go(conn):  # noqa: F811
    """닫힌 이슈는 머리에 서는 단추만 칸이 된다 — 완료 단추가 없으면 완료 칸도, 지금 할 일 단추가 없으면 그 칸도 없다. 고정했으면
    「고정 해제」와 눌린 칸(`aria-pressed="true"`, 켜진 바탕)."""
    d = _mk(conn, "끝난 것", state="done")
    tracker.set_pinned(conn, d, 1)
    _, html = issues.render_issue_detail("tok", d)
    here = _here(html)
    assert [c and c[0] for c in _cells(here)] == [None, None, None, "set", "more", "edit", "pin", "talk"]
    assert _names(here) == ["이슈 설정", "더 보기", "편집", "고정 해제", "대화"]
    on = re.findall(r'<(?:a|button) (?:type="button" )?class="fabact"([^>]*aria-pressed="true"[^>]*)>', here)
    assert len(on) == 1 and 'data-fk="pin"' in on[0] and "aria-current" not in here
    assert 'data-pact="id-done"' not in html and 'data-pact="id-go"' not in html


def test_head_handles_are_walked_on_phone_and_come_back_without_script(conn):  # noqa: F811
    """머리의 완료·편집·고정·⋯ 는 `data-pc`(폰에서 걷는다)와 `data-pact`(칸이 대신 누른다). 정보·대화 탭과 설정 줄은 값을 말하므로
    남는다(설정 줄은 `data-pact` 만). 스크립트가 없으면 폰에서도 걷은 단추가 서고 「이 화면」 절은 숨는다."""
    a = _mk(conn, "열린 것")
    _, html = issues.render_issue_detail("tok", a)
    head = html[html.index('<div class="card id-head">'):html.index('<div class="id-grid">')]
    assert re.search(r'<span class="id-done"[^>]*>.*?<button type="submit" class="btn ghost sm" data-pc data-pact="id-done" data-keep-label="risk"', head)
    assert re.search(r'<label class="btn ghost sm icon" for="edittog\d+" data-pc data-pact="id-edit" aria-label="편집"', head)
    assert re.search(r'<button type="submit" class="btn sm icon ghost" data-pc data-pact="id-pin" data-on="0" aria-label="고정" aria-pressed="false"', head)
    assert re.search(r'<details class="id-more" id="imore"><summary aria-label="더 보기" data-pc data-pact="id-more"', head)
    assert re.search(r'<a class="id-set" href="#iset" data-sheet data-pact="id-set"', head)
    assert "data-pc" not in re.search(r"<nav class=\"faces\".*?</nav>", head, re.S).group(0)
    assert "data-pc" not in re.search(r'<a class="id-set"[^>]*>', head).group(0)
    ns = [x for x in re.findall(r"<noscript>.*?</noscript>", html, re.S) if "id-hacts" in x]
    assert len(ns) == 1 and PHONE_TOUCH in ns[0] and ".fabhere{display:none" in ns[0]
    assert ".id-hacts .btn[data-pc]{display:inline-flex}" in ns[0] and ".id-more>summary[data-pc]{display:flex}" in ns[0]
    # 본문의 걷은 손잡이를 감추는 폰 규칙은 판 4 의 것 하나 그대로다
    assert "body:not(.nochrome,.slot) [data-pc]{display:none}" in ui.CSS


# ── 이름·아이콘·지우기 단추(이슈 #20621 결정 6·20) ──────────────────────────────


def test_talk_and_session_buttons_say_what_they_do(conn):  # noqa: F811
    a = _mk(conn, "세션 있는 것")
    tracker.add_session(conn, a, "t", bg_id="abc12345")
    assert "대화 열기</a>" in nv._talk(a) and ">chat<" in nv._talk(a) and "forum" not in nv._talk(a)
    assert talkview.TALK_GO == "대화 열기"
    row = tracker.sessions_for(conn, a)[0]
    kill = re.search(r'<form action="[^"]*/session/kill".*?</form>', issues._session_row(a, "T", row, None, "t"), re.S).group(0)
    assert "세션 끝내기</button>" in kill and "종료" not in kill and "이 세션을 끝낼까요?" in kill


def test_code_server_shortcut_opens_elsewhere():
    assert links.ICON[links.EDIT_LABEL] == "open_in_new"


def _menu(row):
    m = re.search(r'<details class="rowmenu">.*?</details>', row, re.S)
    return m.group(0) if m else ""


def test_report_delete_and_download_live_in_the_row_menu(conn):  # noqa: F811
    a = _mk(conn, "리포트")
    rep = {"id": 9, "title": "판 1", "created": "2026-01-02T03:04:00", "bytes": 10}
    row = issue_report_view.render_row("tok", a, rep)
    menu = _menu(row)
    assert re.search(r'<summary aria-label="더 보기"[^>]*data-tip=|<summary aria-label="더 보기"[^>]*title=', menu)
    assert f'/issues/{a}/report/9?dl=1' in menu and "리포트 지우기</button>" in menu and "confirm(" in menu
    assert row.count("?dl=1") == 1 and "내려받기" not in row.replace(menu, "") and "btn sm danger" not in row
    locked = issue_report_view.render_row("tok", a, rep, lock=lambda table, rid: True)
    assert "?dl=1" in _menu(locked) and "/delete" not in locked and "리포트 지우기" not in locked


def test_attachment_delete_is_a_text_button_in_the_row_menu(conn):  # noqa: F811
    a = _mk(conn, "첨부")
    f = {"id": 3, "name": "a.txt", "note": "", "created": "2026-01-02T03:04:00", "bytes": 1, "evidence": 0}
    card = issue_file_view.render_card("tok", a, [f])
    menu = _menu(card)
    assert re.search(r'<summary aria-label="더 보기"', menu) and "첨부 지우기</button>" in menu and "confirm(" in menu
    assert "btn sm danger" not in card and f"/issues/{a}/file/3/delete" in menu
    locked = issue_file_view.render_card("tok", a, [f], lock=lambda table, rid: True)
    assert "/delete" not in locked and "첨부 지우기" not in locked                  # 잠긴 팀 첨부는 지우기가 없다
    assert "설명 고치기" in _menu(locked)


def test_detail_page_carries_the_row_menu_script(conn):  # noqa: F811
    a = _mk(conn, "스크립트")
    _, html = issues.render_issue_detail("tok", a)
    assert "window._rowmenu" in html


def test_detail_act_icons_are_in_the_icon_table():
    assert {ic for _k, _n, ic in issues.DETAIL_ACTS} <= icon_scan._constant_icons()
    assert [k for k, _n, _i in issues.DETAIL_ACTS] == ["talk", "pin", "go", "close", "edit", "more", "set", "cu", "done", "watch"]


# ── 지금 할 일 칸 — 줄의 주 동작 단추 ────────────────────────────────────

def _line(go):
    return (f'<div class="nx-line" id="launch" data-rk-part="line"><details class="dg-d"><summary>s</summary>'
            f'<div class="dg-go"><button type="submit" class="btn sm">{ui.icon("done_all")} 고치기</button></div></details>'
            f'<div class="what">w</div><div class="go">{go}</div><div class="rk-where">x</div></div>')


def test_go_marks_the_main_button_of_the_line():
    talk = f'<a class="btn sm ghost nx-b sec" href="/issues/5/talk">{ui.icon("chat")} 대화 열기</a>'
    main = (f'<form class="nw-f" action="/issues/5/session" method="post"><button type="submit" class="btn sm ghost nx-b risk" '
            f'data-nav-main title="t">{ui.icon("restart_alt")} 멈추고 다시 띄우기</button></form>')
    out = nv.mark_go(_line(talk + main))
    assert out.count('data-pact="id-go"') == 1
    # 주 동작(`data-nav-main`)이 대상 — 「대화 열기」는 대화 칸과 같은 일이다. 이름은 여덟 자에 맞춰 앞 낱말을 뗀다
    assert ('data-nav-main title="t" data-pact="id-go" data-pact-name="다시 띄우기" data-pact-icon="restart_alt">' in out)
    assert nv.go_act(out) == ("다시 띄우기", "restart_alt")
    # 고치기 단추(진단 근거 안)는 대상이 아니다
    assert out.index("고치기") < out.index('<div class="go">') and "고치기</button>" in out.split('<div class="go">')[0]


def test_go_falls_back_to_first_button_and_flag():
    again = f'<a class="btn sm ghost nx-b" data-dg-again href="/issues/5?fresh=1#launch">{ui.icon("sync")} 다시 확인</a>'
    out = nv.mark_go(_line(again))
    assert nv.go_act(out) == ("다시 확인", "sync")
    # 아이콘이 다른 칸과 겹치거나 없으면 flag
    talk_only = f'<a class="btn sm ghost nx-b sec" href="/issues/5/talk">{ui.icon("chat")} 대화 열기</a>'
    assert nv.go_act(nv.mark_go(_line(talk_only))) is None                     # 대화로 가는 것뿐이면 칸이 없다
    clash = f'<a class="btn sm" data-nav-main href="/x">{ui.icon("edit")} 리포트 열기</a>'
    assert nv.go_act(nv.mark_go(_line(clash))) == ("리포트 열기", "flag")
    # 팀원 요청 단추의 forum 은 대화 칸이 chat 으로 바뀐 뒤에도 flag 다(이슈 #20621)
    ask = f'<a class="btn sm" data-nav-main href="/x#ask">{ui.icon("forum")} 답하러 가기</a>'
    assert nv.go_act(nv.mark_go(_line(ask))) == ("답하러 가기", "flag")
    bare = '<a class="btn sm ghost nx-b sec" href="/x" data-remeasure="/y">다시 재기</a>'
    assert nv.go_act(nv.mark_go(_line(bare))) == ("다시 재기", "flag")
    locked = f'<form><button type="submit" class="btn sm rk-lock" disabled title="t">{ui.icon("play_arrow")} 띄우기</button></form>'
    assert nv.go_act(nv.mark_go(_line(locked))) is None                        # 잠긴 단추는 누를 수 없다
    assert nv.go_act(nv.mark_go(_line(""))) is None and nv.mark_go(_line("")) == _line("")
    long = f'<a class="btn sm" data-nav-main href="/x">{ui.icon("play_arrow")} 아주아주긴한낱말하나</a>'
    assert nv.go_act(nv.mark_go(_line(long))) == ("아주아주긴한낱말", "play_arrow")


def test_line_fragment_carries_the_go_mark(conn):  # noqa: F811
    """조각(`render_line_for`)도 같은 표식을 단다 — 줄이 조각으로 바뀌면 칸이 그 표식을 다시 읽는다."""
    a = _mk(conn, "열린 것")
    tracker.add_decision(conn, a, title="고를 것", body="b", options=("가", "나"))
    frag = nv.render_line_for(conn, a, token="T", registry=((), ""))
    assert frag.count('data-pact="id-go"') == 1 and nv.go_act(frag) == ("답하기", "call_split")


def test_phone_top_rows_for_issue_detail_after_pan4():
    rows = {sel: why for sel, _n, why in ui.PHONE_TOP["/issues/<n>"]}
    assert set(rows) == {"nav.faces > a", "a.id-set", "button.ivb"}
    for why in rows.values():
        assert "판 4 가" not in why and "「이 화면」에도 있다" in why


# ── 칸 이름 따라가기와 되돌리기 알림(진짜 브라우저에 쪽 글자) ─────────────────────

_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
import http from 'http';
const A = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
const p = await ctx.newPage();
const errs = [], posts = [];
let pinN = 0;
p.on('pageerror', e => errs.push(String(e)));
/* 진짜 302 가 있어야 고정의 「이 상세로 돌아왔나」를 잰다 — 가로챈 요청의 fulfill 302 는 fetch 가 따라가지 못해 작은 서버를 띄운다 */
const srv = http.createServer((q, res) => {
  const u = new URL(q.url, 'http://x'), send = (code, type, body, head) => { res.writeHead(code, { 'content-type': type, ...(head || {}) }); res.end(body); };
  if (q.method === 'POST') {
    let raw = ''; q.on('data', (c) => { raw += c; });
    q.on('end', () => {
      const f = Object.fromEntries(new URLSearchParams(raw));
      posts.push([u.pathname, f]);
      /* 고정 — 처음 둘은 이 상세(`/`)로 302, 셋째는 로그인 쪽 200 에 내려앉는다(실패로 읽어야 한다) */
      if (u.pathname.endsWith('/pin')) return send(302, 'text/plain', '', { location: ++pinN > 2 ? '/login' : '/' });
      if (f.undo) return send(200, 'application/json', JSON.stringify({ ok: true, said: '다시 열었다', state: 'doing' }));
      send(200, 'application/json', JSON.stringify({ ok: true, said: '완료로 닫았다', state: 'done', undo: { undo: '1', state: 'doing', was: 'done' } }));
    });
    return;
  }
  if (u.pathname === '/') return send(200, 'text/html; charset=utf-8', A.page);
  if (A.assets[u.pathname]) return send(200, A.assets[u.pathname][0], A.assets[u.pathname][1]);
  if (u.pathname === '/login') return send(200, 'text/html; charset=utf-8', '<p>로그인</p>');
  send(404, 'text/plain', '');
});
await new Promise((ok) => srv.listen(0, '127.0.0.1', ok));
await p.goto(`http://127.0.0.1:${srv.address().port}/`);
await p.waitForTimeout(100);
const cells = () => p.evaluate(() => [...document.querySelectorAll('.fabhere .fabcells>*')].map(e => e.classList.contains('fabgap') ? null
  : [e.getAttribute('data-fk'), e.querySelector('.fabn').textContent, e.querySelector('.msr').textContent, e.getAttribute('aria-pressed') === 'true']));
const toast = () => p.evaluate(() => { const t = document.querySelector('.nx-toast'); return t ? [t.querySelector('span').textContent, !!t.querySelector('button')] : null; });
const tapCell = async (k) => { await p.tap('label.fabmain'); await p.waitForTimeout(350); await p.tap(`.fabact[data-fk=${k}]`); };
const out = { start: await cells() };
/* 칸과 무관한 본문 바뀜 — 칸 격자는 그대로 남는다(같은 노드, 다시 짓지 않는다) */
await p.evaluate(() => { window._keep = [...document.querySelectorAll('.fabhere .fabcells>*')]; document.body.appendChild(document.createElement('p')); });
await p.waitForTimeout(80);
out.same = await p.evaluate(() => { const now = [...document.querySelectorAll('.fabhere .fabcells>*')];
  return now.length === _keep.length && now.every((e, i) => e === _keep[i]); });
/* 지금 할 일 줄이 조각으로 바뀐다 — 다른 단추, 단추 없음, 다시 단추 */
for (const [k, h] of [['other', A.other], ['none', A.none], ['back', A.ask]]) {
  await p.evaluate(h => { const t = document.createElement('template'); t.innerHTML = h; document.getElementById('launch').replaceWith(t.content.firstElementChild); }, h);
  await p.waitForTimeout(80);
  out[k] = await cells();
}
/* 고정 — 칸으로 누르면 폼을 fetch 로 보내고 이름·켜짐·제목 앞 핀이 바뀌며 아래 알림 줄에 「되돌리기」 */
const pinState = () => p.evaluate(() => [!!document.querySelector('.id-head .card-title .msr'), document.querySelector('[data-pact="id-pin"]').getAttribute('data-on'), location.pathname]);
await tapCell('pin'); await p.waitForFunction(() => document.querySelector('.nx-toast'));
await p.waitForTimeout(50);
out.pinned = { cells: await cells(), toast: await toast(), st: await pinState(),
  cur: await p.evaluate(() => document.querySelectorAll('.fabhere [aria-current]').length) };
await p.tap('.nx-toast button'); await p.waitForFunction(() => /고정을 풀었다/.test((document.querySelector('.nx-toast span') || {}).textContent || ''));
out.unpinned = { cells: await cells(), toast: await toast(), st: await pinState() };
/* 완료 — 진단 길(web/diag.js)이 받아 아래 알림 줄에 「되돌리기」, 누르면 그 길의 취소 */
await tapCell('done'); await p.waitForFunction(() => /완료로 닫았다/.test((document.querySelector('.nx-toast span') || {}).textContent || ''));
out.closed = { toast: await toast(), cells: await cells() };
await p.tap('.nx-toast button'); await p.waitForFunction(() => /다시 열었다/.test((document.querySelector('.nx-toast span') || {}).textContent || ''));
out.reopened = { toast: await toast(), cells: await cells() };
/* 고정 셋째 — 로그인 쪽에 내려앉았다. 실패 알림이고 화면 값은 그대로다 */
await tapCell('pin'); await p.waitForFunction(() => /바꾸지 못했다/.test((document.querySelector('.nx-toast span') || {}).textContent || ''));
out.lost = { toast: await toast(), cells: await cells(), st: await pinState() };
out.posts = posts; out.errs = errs; out.path = await p.evaluate(() => location.pathname);
console.log(JSON.stringify(out));
await b.close(); srv.close();
"""


@needs_browser
def test_cells_follow_the_line_and_undo_toast_in_a_real_browser(conn, tmp_path):  # noqa: F811
    a = _mk(conn, "열린 것")
    tracker.add_decision(conn, a, title="고를 것", body="b", options=("가", "나"))
    _, html = issues.render_issue_detail("tok", a)
    ask = nv.render_line_for(conn, a, token="tok", registry=((), ""))
    other = nv.mark_go(_line(f'<a class="btn sm" data-nav-main href="/issues/{a}/report/1">{ui.icon("description")} 리포트 열기</a>'))
    other = other.replace('<div class="nx-line"', '<div class="nx-line" data-dg="%d"' % a, 1)
    none = _line("").replace('<div class="nx-line"', '<div class="nx-line" data-dg="%d"' % a, 1)
    assets = {}
    for name in set(re.findall(r'/assets/([A-Za-z0-9_.-]+)', html)):
        got = ui.shell_asset(name)
        if got:
            assets["/assets/" + name] = [got[1], got[0].decode("utf-8")]
    args = {"page": html, "ask": ask, "other": other, "none": none, "assets": assets}
    (tmp_path / "a.json").write_text(json.dumps(args, ensure_ascii=False), encoding="utf-8")
    js = tmp_path / "s.mjs"
    js.write_text(_JS.replace("__PW__", PW + "/index.mjs"), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "a.json")], capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    assert not got["errs"], got["errs"]
    seven = [None, ["done", "완료로 닫기", "check_circle", False], ["set", "이슈 설정", "tune", False], ["more", "더 보기", "more_horiz", False],
             ["edit", "편집", "edit", False], ["go", "답하기", "call_split", False], ["pin", "고정", "push_pin", False],
             ["talk", "대화", "chat", False]]
    assert got["start"] == seven
    assert got["same"] is True                                      # 칸과 무관한 바뀜에 격자를 다시 짓지 않는다
    # 줄이 바뀌면 칸 이름·아이콘이 따라가고, 단추가 없어지면 칸이 빠져 자리를 다시 앉힌다(대화는 늘 아랫줄 오른쪽 끝)
    assert got["other"][5] == ["go", "리포트 열기", "description", False]
    assert got["none"] == [None, None, ["done", "완료로 닫기", "check_circle", False], ["set", "이슈 설정", "tune", False],
                           ["more", "더 보기", "more_horiz", False], ["edit", "편집", "edit", False],
                           ["pin", "고정", "push_pin", False], ["talk", "대화", "chat", False]]
    assert got["back"] == seven
    # 고정 — 같은 폼 POST, 칸 이름 「고정 해제」와 켜진 바탕, 제목 앞 핀. 되돌리기는 반대 뜻의 같은 POST
    assert got["pinned"]["toast"] == ["고정했다", True]
    assert got["pinned"]["cells"][6] == ["pin", "고정 해제", "push_pin", True]
    assert got["pinned"]["st"] == [True, "1", "/"] and got["pinned"]["cur"] == 0
    assert got["unpinned"]["cells"][6] == ["pin", "고정", "push_pin", False] and got["unpinned"]["st"] == [False, "0", "/"]
    pins = [f for path, f in got["posts"] if path.endswith("/pin")]
    # 토글이 아니라 뜻을 보낸다 — 고정은 on=1, 되돌리기는 on=0(다른 창이 먼저 바꿨어도 알림과 실제 값이 같다)
    assert [f["on"] for f in pins] == ["1", "0", "1"] and pins[0]["token"] == "tok"
    # 이 상세로 돌아오지 않은 302(로그인 쪽 200)는 실패다 — 실패 알림, 칸·머리 값은 그대로
    assert got["lost"]["toast"] == ["고정을 바꾸지 못했다. 다시 누른다", False]
    assert got["lost"]["cells"][6] == ["pin", "고정", "push_pin", False] and got["lost"]["st"] == [False, "0", "/"]
    # 완료 — 진단 길의 닫기와 취소. 닫힌 동안은 완료 칸이 빠진다
    assert got["closed"]["toast"] == ["완료로 닫았다", True]
    assert "done" not in [c and c[0] for c in got["closed"]["cells"]]
    assert got["reopened"]["toast"][0] == "다시 열었다"
    assert "done" in [c and c[0] for c in got["reopened"]["cells"]]
    states = [f for path, f in got["posts"] if path.endswith("/state")]
    assert states[0]["state"] == "done" and states[0]["fmt"] == "json" and states[1]["undo"] == "1"
    assert got["path"] == "/"                                       # 화면을 떠나지 않는다


def test_pin_tooltip_words_match_between_server_and_idacts_js():
    """머리 고정 단추는 아이콘만이라 툴팁 글이 곧 설명이다(#20278 어긋남 40) — 폰 칸으로 누른 뒤 `web/idacts.js` 의 `put` 이 고치는 글이
    서버가 그리는 글과 같아야 한다."""
    js = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web", "idacts.js"), encoding="utf-8").read()
    assert f"'{issues.PIN_TIP_OFF}'" in js and f"'{issues.PIN_TIP_ON}'" in js
