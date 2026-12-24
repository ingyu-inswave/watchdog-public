"""보는 저장소 고르개와 「다른 저장소 n」(이슈 #20179 판 4 작업 7 — r2 판단 4·5·6·8·9·14·33·50·57·58·61·64·76·77·78·82·83).

판 조각(`GET /scope/picker`)의 줄·수·키·「팀」, 레일 머리·폰 이름표·표시줄 첫 칸·결정 빈 상태가 고르개를 여는 표지, 고정 키 `g r`
(`ui.HOTKEY_FIXED`)의 겹침·적재·`/keys` 줄을 잰다. 판의 손(열기·고르기·되돌리기)은 tests/test_scope_js.py 가 node 로 잰다."""
import json
import os
import re
import shutil
import subprocess
import types

import pytest

import config
import decisions
import hotkeys
import keys_page
import menucount
import repos
import scope
import scope_picker
import statusbar
import tracker
import ui
import helpers  # noqa: E402
from helpers import LiveConsole
from test_transfer import _raw


@pytest.fixture(autouse=True)
def clean_scope(monkeypatch):
    ui.clear_scope()
    monkeypatch.setattr(scope_picker, "MENU", None)
    monkeypatch.setattr(scope, "_PLUGIN_FOLLOW", [])       # 플러그인이 더한 따라가는 화면(`reg.scope_follow`) — 플러그인을 켰든 껐든 같게
    yield
    ui.clear_scope()


def T(n, by, bad_by=None, halted=()):
    """메뉴 셈 한 칸(`menucount.Tally` 의 쓰는 몫만)."""
    return types.SimpleNamespace(n=n, by=dict(by), bad_by=dict(bad_by or {}), halted=tuple(halted))


VIEW = {menucount.ISSUES: T(5, {"edge": 3, "claude": 1, "-": 1}, bad_by={"edge": 1}),
        menucount.DECISIONS: T(3, {"edge": 1, "": 2}),
        menucount.MERGE: T(1, {"edge": 1}, halted=("claude",))}


def _rows(html):
    """판의 줄 `[(낱말, 이름, 숫자 키, 고른 줄인가, 열린 이슈 수 글, 배지 글, 표지 글)]`."""
    out = []
    for m in re.finditer(r'<button type="button" class="scp-o( on)?"[^>]*data-scope-word="([^"]*)" data-scope-name="([^"]*)"'
                         r'(?: data-scope-key="(\d)")?[^>]*>(.*?)</button>', html, re.S):
        body = m.group(5)
        n = re.search(r'<span class="scp-n"[^>]*>([^<]*)</span>', body).group(1)
        b = re.search(r'<span class="scp-b">(.*?)</span></span>$|<span class="scp-b">()</span>$', body)
        badge = re.sub(r"<[^>]+>", "", (b.group(1) or "") if b else "")
        marks = re.sub(r"<span class=\"msr\"[^>]*>[^<]*</span>", "", re.search(r'<span class="scp-nm">(.*?)</span><span class="scp-n"', body).group(1))
        out.append((m.group(2), m.group(3), m.group(4), bool(m.group(1)), n, badge, re.sub(r"<[^>]+>", "|", marks)))
    return out


@pytest.fixture
def conn():
    c = tracker.connect()
    for tags in ("repo:edge", "repo:edge", "repo:claude", "", "repo:none"):
        tracker.create(c, "일", size="S", tags=tags)
    done = tracker.create(c, "끝난 일", size="S", tags="repo:edge")
    tracker.update(c, done, state="done")
    c.commit()
    yield c
    c.close()


def test_picker_rows_counts_and_keys(conn):
    """줄 차례는 전체 · 등록 저장소(등록 차례) · (선) · 저장소 없음 · 안 정함(판단 6·77). 줄마다 열린 이슈 수(끝난 것은 빼고 「전체」는 합),
    손댈 것 배지(내 차례 + 결정, 메뉴 셈의 `by` — 「전체」는 배지가 없다), 줄 정지·문제 n(판단 8·80). 숫자 키는 위에서부터 0,1,2…"""
    html = scope_picker.render(conn, "claude", view=VIEW, keys_on=True)
    rows = _rows(html)
    assert [r[:3] for r in rows] == [("all", "전체", "0"), ("edge", "EdgeSquare", "1"), ("claude", "claude-home", "2"),
                                     ("none", repos.NO_REPO_NAME, "3"), ("undecided", repos.UNDECIDED_NAME, "4")]
    assert [r[3] for r in rows] == [False, False, True, False, False]                     # 기억한 범위가 고른 줄
    assert [r[4] for r in rows] == ["5", "2", "1", "1", "1"]
    assert [r[5] for r in rows] == ["", "4", "1", "", "2"]
    assert "문제 1" in rows[1][6] and "edge" in rows[1][6] and "줄 정지" in rows[2][6] and "줄 정지" not in rows[1][6]
    assert html.index('class="scp-sep"') < html.index('data-scope-word="none"')
    assert "<kbd>g</kbd> <kbd>r</kbd> · 숫자 0~4" in html and 'data-scope-current="claude"' in html
    assert scope_picker.FOLLOWS in html and scope_picker.DEVICE in html                   # 판단 14, 판 아래 「따라가는 화면」
    # 폴더를 못 읽은 이슈 없는 줄(범위 키 `-`, 판단 57)이 있으면 그 한 줄
    assert "이슈 없는 세션 1건은 작업 폴더를 못 읽어 「전체」에서만 보인다" in html
    quiet = scope_picker.render(conn, None, view={k: T(v.n, {kk: vv for kk, vv in v.by.items() if kk != "-"}) for k, v in VIEW.items()},
                                keys_on=False)
    assert "작업 폴더를 못 읽어" not in quiet and "숫자 0~" not in quiet and "data-scope-key" not in quiet
    assert [r[3] for r in _rows(quiet)] == [True, False, False, False, False]
    assert 'class="scp-f"' not in html                                                     # 등록이 여섯 밑이면 거르기 칸이 없다


def test_picker_without_counts_and_with_many_repos(conn, monkeypatch):
    """메뉴 셈을 못 셌으면 배지가 「?」, 손잡이가 아예 없으면 배지 없이 선다. 등록이 여섯 이상이면 거르기 칸, 숫자 키는 9 까지(판단 77)."""
    miss = scope_picker.render(conn, None, view={menucount.ISSUES: None, menucount.DECISIONS: T(0, {})}, keys_on=True)
    assert [r[5] for r in _rows(miss)][1:] == ["?"] * 4
    assert [r[5] for r in _rows(scope_picker.render(conn, None, view={}, keys_on=True))] == [""] * 5
    many = {f"r{i}": {"label": f"R{i}"} for i in range(8)}
    monkeypatch.setattr(config, "MERGE_REPOS", many)
    rows = _rows(scope_picker.render(conn, None, view={}, keys_on=True))
    assert len(rows) == 11 and [r[2] for r in rows] == [str(i) for i in range(10)] + [None]   # 안 정함은 키 없음
    html = scope_picker.render(conn, None, view={}, keys_on=True)
    assert 'class="scp-f"' in html and "숫자 0~9" in html


def test_team_mark_comes_from_the_team_repo_rule(conn, monkeypatch):
    """「팀」은 팀 이슈 올리기와 같은 판정(`teamsync._team_repo` — 켜진 팀 저장소, 판단 76)."""
    import teamsync
    monkeypatch.setattr(teamsync, "_team_repo", lambda c, key: key == "edge")
    rows = _rows(scope_picker.render(conn, None, view={}, keys_on=True))
    assert "팀" in rows[1][6] and "팀" not in rows[2][6]


def test_open_counts_agree_with_scope_ids_and_unpicked_open(conn):
    got = repos.open_counts(conn)
    assert got == {"edge": 2, "claude": 1, "": 1, "none": 1}
    assert got[""] == repos.unpicked_open(conn)
    open_ids = {r["id"] for r in conn.execute("SELECT id FROM issue_task WHERE state<>'done'")}
    for key, n in got.items():
        assert len(repos.scope_ids(conn, key) & open_ids) == n, key


def test_other_count_is_the_same_rule_as_the_badge_script():
    """「다른 저장소 n」(판단 64) — 이슈·결정 두 칸 `n - by[범위]` 의 합. `web/menucnt.js` `pure.other` 와 같은 식이고 표시줄 첫 칸
    (`statusbar._scope_val`)과도 같은 수다."""
    assert scope_picker.other_count(VIEW, "edge") == (5 - 3) + (3 - 1)
    assert scope_picker.other_count(VIEW, None) == 0
    assert scope_picker.other_count({menucount.ISSUES: None, menucount.DECISIONS: VIEW[menucount.DECISIONS]}, "edge") is None
    assert scope_picker.other_count({menucount.DECISIONS: VIEW[menucount.DECISIONS]}, "edge") is None
    assert scope_picker.menu_other("edge") is None                                         # 손잡이가 없다
    scope_picker.MENU = lambda: VIEW
    assert scope_picker.menu_other("edge") == 4


def test_decisions_empty_state_opens_the_picker_with_the_same_count(monkeypatch):
    """결정 빈 상태의 「다른 저장소에 손댈 것 n」은 고르개·레일의 「다른 저장소 n」과 같은 셈(메뉴 숫자의 내 차례 + 결정)이다 — 이 화면이 거른
    결정만 세면 레일 수와 갈렸다. 「저장소 고르기」는 고르개를 연다(`data-scope-open`)."""
    monkeypatch.setattr(decisions, "question_cards", lambda conn: [])
    monkeypatch.setattr(decisions, "waiting_perms", lambda conn: [])
    c = tracker.connect()
    a = tracker.create(c, "엣지 일", size="S", tags="repo:edge")
    tracker.add_decision(c, a, title="물음", body="b", options=["가", "나"])
    c.commit()
    c.close()
    ui.set_scope("claude", None)
    plain = decisions.render_page("tok", {})
    assert "다른 저장소에 손댈 것이 1건 있다." in plain                                     # 손잡이 없이는 이 화면이 거른 결정 수
    scope_picker.MENU = lambda: VIEW
    html = decisions.render_page("tok", {})
    assert "다른 저장소에 손댈 것이 7건 있다." in html and scope_picker.other_count(VIEW, "claude") == 7
    assert re.search(r'<a class="ni-new" href="/decisions\?repo=all" data-scope-open data-keep-label="next">.*?저장소 고르기</a>', html)


def test_rail_head_is_the_picker_and_fold_moved_to_the_foot():
    """레일 머리는 제품 이름 대신 두 줄 고르개(판단 4·82) — 이름은 기억한 범위(잠시 보기가 아니다). 그 아래 「다른 저장소」 줄 자리는 비운 채
    서지 않는다(이슈 #20485 4-2 — 다른 저장소의 문제·줄 정지는 고르개의 빨간 배지 `.dscr` 가 맡는다), 접기 손잡이는 맨 아래 줄로 옮겼다."""
    ui.set_scope("edge", "claude")
    d = ui.drawer("")
    head = d[d.index('<div class="dhead">'):d.index('<label class="dclose"')]
    assert f'<b>{ui.brand()}</b>' not in d
    assert re.search(r'<button type="button" class="dscope" data-scope-open data-scope-word="edge" data-scope-token="[^"]*"'
                     r' aria-haspopup="dialog" aria-label="보는 저장소: EdgeSquare — 바꾸기"', head)
    assert '<span class="dsccap">보는 저장소</span><span class="dscn" data-scope-name>EdgeSquare</span>' in head
    assert '<span class="dscb" aria-hidden="true" hidden></span>' in head                 # 접힌 레일 배지 자리
    assert '<span class="dscr" aria-hidden="true" hidden></span>' in head                 # 펼친 레일 빨간 배지 자리(문제·줄 정지가 있을 때만)
    assert "dothers" not in d and "data-scope-others" not in d and "dfold" not in head
    foot = d[d.index('<div class="drfeet">'):]
    assert foot.index('class="drfoot') < foot.index('<button class="dfold"') and "레일 접기" in foot
    ui.clear_scope()
    assert 'data-scope-word="all"' in ui.drawer("") and "data-scope-name>전체<" in ui.drawer("")


def test_rail_has_no_others_line_but_a_red_badge_for_problems():
    """레일의 「다른 저장소 n」 줄(`.dothers`)은 걷었다(이슈 #20485 4-2) — 펼친 레일은 고르개 모서리의 빨간 배지(`.dscr`)가 다른 저장소의 문제·줄 정지가
    있을 때만 서고, 무엇인지는 툴팁(`data-tip`·`title`)과 `aria-label` 이 말한다. 접힌 레일의 수 배지(`.dscb`)와 빨간 테는 그대로다.
    폭 1180 미만 머리의 「다른」 칩(`.topother`)은 그 폭의 유일한 표지라 남는다."""
    assert "dothers" not in ui.CSS and "dother" not in ui.CSS and "dothers" not in ui.DESK_CSS
    assert ".dscr:not([hidden]){display:block;position:absolute;" in ui.CSS and "background:var(--danger)" in ui.CSS[ui.CSS.index(".dscr:not([hidden])"):][:400]
    # 접힌 꼴(레일 접힘·칸 여럿 셸 레일)은 수 배지가 맡아 빨간 배지는 숨는다
    assert "html.navfold .dscr:not([hidden]){display:none}" in ui.CSS
    assert "body.desk:where(:not([data-desk-solo])) .dscr:not([hidden]){display:none}" in ui.DESK_CSS
    js = str(ui.MENUCNT_JS)
    assert "data-scope-others" not in js and "dother" not in js
    assert ".dscr" in js and "data-tip" in js and "topother" in js


def test_phone_title_chip_and_screen_acts():
    """폰 머리 제목 옆 이름표(읽는 이름 「보는 저장소: X」)와 감춘 「다른」 칩(판단 58·82·83) — 패널과 탭 줄 셸의 칸 문서에는 없다(칸 하나 꼴의 칸은 `test_desk_window.py`). 칸 문서는 드로어가 없어
    보는 저장소 스크립트를 따로 싣는다."""
    ui.set_scope("", None)
    html = ui.page("이슈", "<p>x</p>", active="/issues", acts=(ui.SCOPE_ACT,))
    top = html[html.index('<div class="top"'):]
    assert re.search(r'<h1>이슈</h1><button type="button" class="topscope" data-scope-open data-pact="scope" aria-haspopup="dialog"'
                     rf' aria-label="보는 저장소: {repos.UNDECIDED_NAME}">', top)
    assert '<button type="button" class="topother" data-scope-open aria-haspopup="dialog" hidden></button>' in top
    # 내 메뉴를 안 고른 콘솔이라 ＋ 판에 저장소 칸이 남는다(고른 콘솔은 메뉴 시트의 「보는 저장소」 줄이 연다, 이슈 #20679). `SCOPE_ACT` 는 `fab_html` 이 걸러 낸다
    assert html.count('data-pact="scope"') == 1 and 'data-fab-pact="scope"' not in html and html.count('class="fabact fabscope"') == 1
    assert "topscope" not in ui.page("이슈", "<p>x</p>", chrome=False)
    was = ui._DESK_WINDOW
    ui.set_desk_window("tabs")
    ui.set_slot(True)
    try:
        slot = ui.page("이슈", "<p>x</p>")
    finally:
        ui.set_slot(False)
        ui.set_desk_window(was)
    assert "topscope" not in slot and f'<script src="{ui.SCOPE_JS_URL}"></script>' in slot
    assert ui.SCOPE_ACT == ("scope", "보는 저장소", "source", "scope")


def test_three_screens_carry_the_scope_act(monkeypatch):
    import merge_queue
    monkeypatch.setattr(decisions, "question_cards", lambda conn: [])
    monkeypatch.setattr(decisions, "waiting_perms", lambda conn: [])
    for html in (decisions.render_page("tok", {}), merge_queue.render_page("tok")):
        assert html.count('class="fabact fabscope"') == 1 and 'data-fab-pact="scope"' not in html and html.count('data-pact="scope"') == 1


def test_statusbar_first_cell_opens_the_picker():
    v = {"name": "관제소", "other": 2, "red": ["EdgeSquare 문제 1"]}
    cell = statusbar._c_scope(v, 0, None)
    assert " data-scope-open " in cell and "누르면 보는 저장소를 고른다" in cell and "저장소 화면" not in cell


def test_fixed_key_is_refused_and_dropped(monkeypatch):
    """`g r` 은 고정 키다(판단 33·50) — 저장은 이 글자를 쓰는 칸을 거절하고, 적재는 그런 저장값을 미배정으로 둔다. 공장값·플러그인·바로가기
    어디에도 이 글자가 없다."""
    assert ui.HOTKEY_FIXED == {"r": "보는 저장소"}
    fac = hotkeys.factory()
    assert "r" not in fac.values()
    errs = hotkeys.validate({**fac, "/merge": "r"})
    assert ("/merge", "'r' 는 보는 저장소 고정 키다 — 다른 글자를 고른다") in errs
    c = tracker.connect()
    try:
        import people
        people.pref_set(c, hotkeys.KEY_MAP, None, json.dumps({**fac, "/merge": "r"}))
        c.commit()
        got, _on = hotkeys.load(c)
    finally:
        c.close()
    assert got["/merge"] == ""
    assert "if(c==='r'&&window.wdScope)" in ui.KEYS_JS                                     # 키 자산이 그 글자로 판을 연다
    for ch in ui.HOTKEY_FIXED:
        assert f"c==='{ch}'" in ui.KEYS_JS
    row = keys_page.fixed_rows()
    assert '<kbd>g</kbd><kbd>r</kbd>' in row and "보는 저장소" in row and "<input" not in row


def test_fixed_key_on_the_keys_page():
    html = keys_page.render_page("tok")
    assert 'data-keyfix="r"' in html and "고정 — 바꾸지 않는다" in html


def test_routes_picker_fragment_and_names(monkeypatch):
    """`GET /scope/picker` 는 기억한 범위(쿠키 — 잠시 보기 아님)의 줄을 고른 판 조각이다. `/menu-counts` 는 답에 나온 범위 키의 이름(`nm`)을
    더 싣는다 — 레일·칩의 「<저장소> 문제 n」 글이 쓴다."""
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)
    c = tracker.connect()
    for key in ("edge", "claude"):
        repos.add(c, key, github=f"own/{key}", base="main")
    c.commit()
    c.close()
    with LiveConsole() as lc:
        st, head, raw = _raw(lc, scope_picker.PATH + "?repo=claude", {"Cookie": "wd_repo_8097=edge"})
        body = raw.decode()
        assert st == 200 and 'data-scope-current="edge"' in body
        assert re.search(r'class="scp-o on"[^>]*data-scope-word="edge"', body)
        got = json.loads(_raw(lc, menucount.PATH, {"Cookie": "wd_repo_8097=edge"})[2])
        assert got["s"] == "edge" and isinstance(got["nm"], dict) and got["nm"].get("edge") == "EdgeSquare"


def test_names_follow_registration_order():
    reply = {"by": {"/issues": {"claude": 1, "zz": 2, "": 1}, "/merge": None}, "bby": {"/issues": {"edge": 1}}, "halt": ["edge"], "s": "-"}
    got = scope.names(reply)
    assert list(got) == ["edge", "claude", "zz", "", "-"]
    assert got == {"edge": "EdgeSquare", "claude": "claude-home", "zz": "zz", "": repos.UNDECIDED_NAME, "-": "폴더 모름"}


def test_desk_shell_icon_rail_folds_the_picker():
    """한 창 여러 칸 셸의 768~1179 띠는 레일이 아이콘 줄 56px 이다(`web/desk.css` — `html.navfold` 꼴을 빌려 다시 적는다). 레일 머리 고르개도
    접힌 꼴(44px 아이콘·작은 배지·빨간 테, 판단 78)이어야 레일 폭을 안 넘는다(리뷰 고침 1회차 — 1000px 에서 scrollWidth 180/55 로 넘쳤다)."""
    css = ui.DESK_CSS
    P = "body.desk:where(:not([data-desk-solo]))"          # 칸 하나 꼴 셸(이슈 #20445 판 2)은 이 폭에 레일이 없어 아이콘 줄 규칙을 받지 않는다
    band = css[css.index("@media (min-width:768px) and (max-width:1179px){"):]
    band = band[:band.index("\n}\n")]
    assert ".dhead b" not in band
    assert P + " .dscope{flex:none;width:44px;height:44px;min-height:0;padding:0;justify-content:center;border-radius:10px}" in band
    assert P + " .dscope>.dsc2," + P + " .dscope>.dsc2+.msr," + P + " .dpeek{display:none}" in band
    assert P + " .dscope.hot{border:2px solid var(--danger)}" in band and P + " .dscb:not([hidden]){display:block;" in band


PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
needs_browser = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")

_CHIP_FIT_JS = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const b = await chromium.launch();
const out = {};
for (const w of P.widths) {
  const ctx = await b.newContext({ viewport: { width: w, height: 700 }, hasTouch: true, isMobile: true });
  const page = await ctx.newPage();
  await page.route('**/*', (r) => {
    const u = r.request().url();
    if (u.includes('msr.woff2')) return r.fulfill({ status: 200, contentType: 'font/woff2', body: fs.readFileSync(P.font) });
    if (r.request().resourceType() === 'document') return r.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P.html });
    return r.abort();
  });
  await page.goto('https://wd.test/merge');
  await page.evaluate(() => document.fonts.ready);
  out[w] = await page.evaluate((P) => {
    const q = (s) => document.querySelector(s);
    q('.tsn').textContent = P.name;
    const c = q('.topother');   /* menucnt.js 가 채우는 꼴 — 문제 줄 정지가 있고 수가 두 자리인 가장 넓은 칩 */
    c.classList.add('hot'); c.innerHTML = '<span class="msr">report_problem</span><span class="lb">다른</span>12'; c.hidden = false;
    const r = (e) => { const x = q(e).getBoundingClientRect(); return { l: x.left, t: x.top, r: x.right, b: x.bottom }; };
    const n = q('.tsn');
    return { scope: r('.topscope'), other: r('.topother'), tsn: r('.tsn'), clip: n.scrollWidth > n.clientWidth, vw: innerWidth,
             docw: document.documentElement.scrollWidth };
  }, P);
  if (w === 390) await page.screenshot({ path: P.shot, clip: { x: 0, y: 0, width: 390, height: 120 } });
  await ctx.close();
}
await b.close();
console.log(JSON.stringify(out));
"""


@needs_browser
def test_phone_head_long_scope_name_keeps_other_chip_on_its_line(tmp_path):
    """폰 머리의 긴 범위 이름(「EdgeSquare-vapid」)이 이름표를 넓혀 「다른」 칩을 둘째 줄로 밀지 않는다(이슈 #20179 판 5 작업 7 — 판 4 에서
    넘어왔다). 이름표에 최대 폭과 말줄임을 주어, 가장 긴 제목(「머지 큐」)·가장 넓은 칩(빨간 문제 표지와 두 자리 수)에서도 이름표와 칩이 한
    줄에 서고 머리가 가로로 넘치지 않는다 — 390 과 가장 흔한 좁은 폰 360 에서 잰다."""
    ui.set_scope("", None)
    html = ui.page("머지 큐", "<p>x</p>", active="/merge", subtitle="줄 1")
    html = re.sub(r'<script[^>]*src=[^>]*></script>', "", html)
    css = re.sub(r'<link rel="stylesheet"[^>]*>', lambda m: "<style>" + ui.SHELL_CSS + "</style>", html, count=1)
    long_name = "EdgeSquare-vapid"
    shot = str(tmp_path / "390.png")
    (tmp_path / "p.json").write_text(json.dumps({"html": css, "name": long_name, "widths": [390, 360], "shot": shot,
                                                 "font": os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "msr.woff2")}),
                                     encoding="utf-8")
    js = tmp_path / "fit.mjs"
    js.write_text(_CHIP_FIT_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")
    p = subprocess.run(["node", str(js), str(tmp_path / "p.json")], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    for w, m in got.items():
        assert abs(m["scope"]["t"] - m["other"]["t"]) < 2, (w, m)         # 이름표와 칩이 한 줄이다(칩이 둘째 줄로 안 간다)
        assert m["other"]["r"] <= m["vw"] - 8 and m["docw"] <= m["vw"], (w, m)
        assert m["clip"] is True, (w, m)                                   # 긴 이름은 말줄임으로 줄어든다


def test_phone_scope_name_tag_is_capped_with_ellipsis():
    """이름표 글(`.tsn`)은 최대 폭·말줄임·줄 안 바꿈을 가진다 — 글자 폭이 다른 기기 글꼴에서도 머리 줄이 안 부푼다(위 브라우저 시험의 CSS 짝)."""
    import pathlib
    css = (pathlib.Path(__file__).resolve().parent.parent / "web" / "shell.css").read_text(encoding="utf-8")
    rule = re.search(r"\.topscope \.tsn\{([^}]*)\}", css)
    assert rule, "이름표 글 규칙이 없다"
    body = rule.group(1)
    assert re.search(r"max-width:\s*\d", body) and "text-overflow:ellipsis" in body and "overflow:hidden" in body
    assert "white-space:nowrap" in body and "min-width:0" in body


def test_name_tag_and_picker_read_the_same_table_and_a_missing_key_shows_as_its_letters(monkeypatch):
    """폰 이름표(`scope.name`·`scope.names`)와 고르개 줄(`scope_picker.rows`)은 같은 표 `config.MERGE_REPOS` 를 본다(이슈 #20179 판 6 작업 5).
    명세 조립에서 빠진 키는 `config.merge_repo` 가 None 이라 이름표가 키 글자를 낸다 — 고르개 줄에는 없다(표에 없으니 고를 수 없다).
    둘이 갈리면(고르개엔 있는데 이름표가 키 글자) 안 된다: 표에 있는 키는 두 쪽 이름이 같다."""
    table = {"edge": {"label": "EdgeSquare"}, "claude": {"label": "claude-home"}}
    monkeypatch.setattr(config, "MERGE_REPOS", table)
    assert config.merge_repo("watchdog") is None
    assert scope.name("watchdog") == "watchdog"                       # 표에서 빠진 키 — 키 글자(고정된 동작)
    assert "watchdog" not in [r[0] for r in scope_picker.rows()]      # 고르개 줄에도 없다
    assert scope.names({"by": {"/issues": {"watchdog": 1, "edge": 1}}}) == {"edge": "EdgeSquare", "watchdog": "watchdog"}
    for key, _word, nm, reg in scope_picker.rows():
        assert nm == scope.name(key)                                  # 같은 낱말 짓기 하나
        if reg:
            assert nm == table[key]["label"]
    # 표에 키를 더하면 두 쪽이 함께 바뀐다 — 고르개 줄과 이름표가 같은 표를 읽는다
    table["watchdog"] = {"label": "관제소"}
    assert scope.name("watchdog") == "관제소"
    assert ("watchdog", "watchdog", "관제소", "watchdog") in scope_picker.rows()


# ── 한 창 여러 칸(판 6 작업 3, r1 판단 53) ──────────────────────────────────

def _foot(html):
    return [re.sub(r"<[^>]+>", "", m) for m in re.findall(r'<p class="scp-ft">.*?</p>', html, re.S)]


def test_picker_foot_says_all_panes_follow_only_with_two_panes(conn):
    """칸이 둘 이상 열린 창이면(판이 `?panes=<n>` 으로 받는다) 바닥에 「이 창의 칸 모두가 같은 저장소를 본다」가 따라가는 화면 줄 바로 뒤에 선다.
    칸 하나·셸 밖이면 없다."""
    one, two = scope_picker.render(conn, None, view={}), scope_picker.render(conn, None, view={}, panes=2)
    assert scope_picker.PANES == "이 창의 칸 모두가 같은 저장소를 본다."
    assert not any(scope_picker.PANES in f for f in _foot(one))
    assert scope_picker.render(conn, None, view={}, panes=1) == one
    feet = _foot(two)
    assert feet.index(next(f for f in feet if scope_picker.PANES in f)) == feet.index(next(f for f in feet if scope_picker.FOLLOWS in f)) + 1


def test_picker_route_reads_the_pane_count(monkeypatch):
    """`GET /scope/picker?panes=2` 가 그 줄을 낸다 — 숫자가 아니거나 하나면 없다."""
    monkeypatch.setattr(config, "CONSOLE_PORT", 8097)
    with LiveConsole() as lc:
        bodies = {q: _raw(lc, scope_picker.PATH + q, {})[2].decode() for q in ("", "?panes=2", "?panes=x", "?panes=1")}
    assert scope_picker.PANES in bodies["?panes=2"]
    assert all(scope_picker.PANES not in bodies[q] for q in ("", "?panes=x", "?panes=1"))


def test_pane_count_reads_only_ascii_digits():
    """최종 리뷰 Minor — `²`(`panes=%C2%B2`) 같은 숫자 글자는 `isdigit` 가 참이어도 `int` 가 못 읽는다. 500 대신 하나로 읽는다."""
    assert scope_picker.panes_of("panes=%C2%B2") == 1
    assert scope_picker.panes_of("panes=%D9%A3") == 1       # 아라비아 숫자 ٣ — 브라우저가 싣는 꼴(ASCII)이 아니면 하나
    assert scope_picker.panes_of("panes=2") == 2 and scope_picker.panes_of("panes=x") == 1 and scope_picker.panes_of("") == 1


def test_desk_pane_document_carries_its_scope_word():
    """레일 없는 데스크톱 칸 문서는 `<html data-scope-now="<낱말>">` 로 지금 범위를 든다 — 칸 사이 따라가기(`web/scope.js` `curWord`)가 같은 낱말을
    건너뛰는 표지이고 라이브 장면 C 가 칸마다 읽는다. 칸이 아닌 문서는 글자 하나까지 그대로다."""
    ui.set_scope("edge", None)
    plain = ui.page("이슈", "<p>x</p>", active="/issues")
    ui.set_slot(True)
    try:
        slot = ui.page("이슈", "<p>x</p>", active="/issues")
        ui.set_scope(None, None)
        slot_all = ui.page("이슈", "<p>x</p>", active="/issues")
    finally:
        ui.set_slot(False)
    assert re.search(r'<html lang="ko"[^>]* data-scope-now="edge"', slot)
    assert re.search(r'<html lang="ko"[^>]* data-scope-now="all"', slot_all)
    assert "data-scope-now" not in plain
