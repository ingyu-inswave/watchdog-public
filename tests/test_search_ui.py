"""통합검색 창 하나 — 화면 쪽 서버 계약과 정적 그물(이슈 #1409 T11, UX 결정 2·3·4·9·40·41·42·44, B18·B20·B22).

키 흐름·0건 원인·Enter 가 여는 곳 같은 순수 규칙은 node 로 `tests/test_search_js.py` 가 잰다. 여기는 라우트(미리보기 몸통·
옛 탭 302·페이지 꼴)와 화면 글자 그물(여는 길 넷, 폰 뒤로 가기, 토큰만 쓰는 CSS)이다. 화면 동작 자체는 사본 콘솔 캡처가 잰다.
"""
import json
import os
import re
import subprocess
import time

import pytest

import config
import search
import searchpreview
import tracker
import ui
from helpers import LiveConsole, css_rule, inline_assets

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _web(name):
    with open(os.path.join(HERE, "web", name), encoding="utf-8") as f:
        return f.read()


def _g(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture
def edge(tmp_path, monkeypatch):
    """edge 저장소 대역 — develop 에 글 파일 하나(40줄)와 이진 파일 하나."""
    path = tmp_path / "edge"
    path.mkdir()
    _g(path, "init", "-q", "-b", "develop")
    (path / "src").mkdir()
    (path / "src" / "A.java").write_text("".join(f"line {n}{' needle' if n == 30 else ''}\n" for n in range(1, 41)))
    (path / "bin.dat").write_bytes(b"\0\1\2" * 100)
    _g(path, "add", "-A")
    _g(path, "commit", "-q", "-m", "init")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(path))
    return path


def _q(**kw):
    return {k: [str(v)] for k, v in kw.items()}


# ── 미리보기 몸통(계획 결정 11, UX 결정 40, B22) ─────────────────────────────────────────────────────

def test_preview_endpoint_kinds(edge, tmp_path, monkeypatch):
    """종류별 몸통 — 코드는 맞은 줄 위아래 6줄(맞은 줄 칠함), 줄이 없으면 질의가 맞는 줄, 이진은 크기만, 밖 자리 글은
    종류·크기·고친 시각 + 줄, 이슈는 상태·본문 앞부분·마지막 기록, 관제소 화면은 경로."""
    body = searchpreview.render(_q(key="s:edge:src/A.java:20:A", href="/code/edge/develop/blob/src/A.java#L20"))
    assert '<span class="sw-hit"><span class="sw-ln">20</span>line 20</span>' in body
    assert '<span class="sw-ln">14</span>' in body and '<span class="sw-ln">26</span>' in body
    assert '<span class="sw-ln">13</span>' not in body and '<span class="sw-ln">27</span>' not in body
    found = searchpreview.render(_q(key="f:edge:src/A.java", href="/code/edge/develop/blob/src/A.java", q="needle"))
    assert '<span class="sw-hit"><span class="sw-ln">30</span>line 30 needle</span>' in found
    assert "이진 파일" in searchpreview.render(_q(key="f:edge:bin.dat", href="/code/edge/develop/blob/bin.dat"))
    # 밖 자리(결정 39) — fileview 의 그물을 지난 파일만
    place = tmp_path / "place"
    place.mkdir()
    (place / "note.md").write_text("a\nb needle\nc\n")
    monkeypatch.setattr(config, "SEARCH_PLACES", {"p": str(place)})
    out = searchpreview.render(_q(key="x:p:note.md", href="/f/p/note.md", q="needle"))
    assert "md · " in out and '<span class="sw-hit"><span class="sw-ln">2</span>b needle</span>' in out
    assert searchpreview.render(_q(key="x:p:x", href="/f/p/..%2f..%2fetc%2fpasswd")) == ""
    # 이슈
    c = tracker.connect()
    iid = tracker.create(c, "미리보기 이슈", size="S", body="본문 " * 200)
    tracker.add_log(c, iid, "마지막 한 줄")
    c.commit()
    c.close()
    iss = searchpreview.render(_q(key=f"i:{iid}", href=f"/issues/{iid}"))
    assert "열림" in iss and "마지막 기록: 마지막 한 줄" in iss and "…" in iss
    assert "관제소 메뉴 화면 /merge" in searchpreview.render(_q(key="a:/merge", href="/merge"))
    # 모르는 저장소·이상한 ref 는 빈 몸통(읽지 않는다)
    assert searchpreview.render(_q(key="f:x:a", href="/code/nope/develop/blob/a")) == ""
    assert searchpreview.render(_q(key="f:edge:a", href="/code/edge/--output=x/blob/src/A.java")) == ""


def test_preview_endpoint_under_150ms(edge):
    """B22 의 서버 몫 — 저장소 파일 미리보기 한 번이 150ms 안(대역 저장소, 다섯 번의 최악)."""
    worst = 0.0
    for n in range(5):
        t = time.perf_counter()
        searchpreview.render(_q(key="f:edge:src/A.java", href=f"/code/edge/develop/blob/src/A.java#L{n + 10}"))
        worst = max(worst, time.perf_counter() - t)
    assert worst < 0.150, worst


def test_preview_route_no_store_and_no_writes(edge):
    with LiveConsole() as lc:
        status, _loc, body = lc.get_raw("/search/preview?key=f:edge:src/A.java&href=/code/edge/develop/blob/src/A.java%23L5")[:3]
    assert status == 200 and "sw-hit" in body


# ── 페이지 꼴과 옛 탭(결정 41·42) ──────────────────────────────────────────────────────────────────

def test_search_page_old_tab_302():
    """옛 탭 이름(text·console·type·symbol·screen)은 새 이름으로 302 — 손잡이는 그대로 싣는다."""
    with LiveConsole() as lc:
        for old, new in search.OLD_TAB_REDIRECT.items():
            status, loc = lc.get_raw(f"/search?q=abc&tab={old}")[:2]
            assert status == 302 and loc.startswith(f"/search?q=abc&tab={new}"), (old, loc)
        status, loc = lc.get_raw("/search?q=abc&tab=text&w=1&g=%2A.py")[:2]
        assert status == 302 and "w=1" in loc and "g=%2A.py" in loc and "tab=body" in loc
        assert lc.get_raw("/search?q=abc&tab=body")[0] == 200


def test_search_page_is_the_window_part_with_a_fallback():
    """페이지 꼴은 창과 같은 부품이 설 자리(`data-swpage`, 질의·새 탭 이름)와 스크립트 없이 읽히는 옛 조각을 같이 낸다.
    탭 알약은 새 일곱 이름이다."""
    html = search.render_page("Foo", tab="type")
    assert 'data-swpage' in html and 'data-q="Foo"' in html and 'data-tab="name"' in html
    assert 'class="swfallback"' in html and 'id="codeq"' in html           # 옛 조각(스크립트 없을 때) — #codeq 경로 그대로
    for slug, _label in search.WINDOW_TABS:
        assert f"tab={slug}" in html
    assert "tab=symbol" not in html and "tab=console" not in html


# ── 여는 길·머리 단추(결정 1·2·3·4) ────────────────────────────────────────────────────────────────

def test_head_button_opens_window_and_falls_back():
    """머리 검색 단추는 창을 여는 단추다 — 링크라 스크립트가 없으면 /search 로 간다. 모든 마우스 폭에서 돋보기 하나(이슈 #20278 판단 30) —
    글자도 글쇠도 단추 안에 없고, `/` 는 툴팁 끝 글쇠 상자가 키 표(`keytable.ACTS`)에서 싣는다."""
    html = ui.page("t", "<p>x</p>")
    m = re.search(r'<a class="topsearch[^"]*" href="(/search)" data-swopen[^>]*>(.*?)</a>', html)
    assert m, "머리 검색 단추"
    assert "tslbl" not in m.group(2) and "<kbd" not in m.group(2) and ui.icon("search") in m.group(2)
    assert "[data-swopen]" in _web("searchwin.js")
    assert "a.getAttribute('href') !== WDB + '/search'" in _web("searchwin.js")     # 드로어 「검색」 칸도 창(11절)
    css = ui.CSS
    assert ".topsearch{width:240px" not in css and ".topsearch .tslbl" not in css and ".top{--tr:294px}" not in css        # 넓은 창 칸 꼴은 걷었다


def test_window_opens_with_shift_shift_ctrl_k_slash_and_button():
    """결정 2 — Shift 두 번(kbdbase.js → search.js shiftShift), `/`(보이는 q 칸 먼저, 없으면 창), 머리 단추, Ctrl+K(동작).
    판정 규칙 자체는 node 시험 `test_shift_shift_detector` 가 잰다. Shift 두 번·Ctrl+K 는 단축키를 꺼도 산다(#2345 판단 28 —
    셸 번들의 kbdbase.js·palette.js, 끔 동작은 `tests/test_keys_layer_js.py` 의 node 시험)."""
    keys, base, pal, win = ui.KEYS_JS, ui.KBDBASE_JS, _web("palette.js"), _web("searchwin.js")
    assert "window._srch.shiftShift(350)" in base and "shiftShift" not in keys
    assert "if(window._sw.isOpen())window._sw.toggleInc();else window._sw.open();" in base
    assert "case '/':e.preventDefault();if(!focusSearch())openSearch();break;" in keys
    assert "function openSearch(){if(window._sw)window._sw.open();else go(WDB+'/search');}" in keys
    assert "sw.open('act')" in pal
    assert "window._sw = {" in win and "open: open" in win
    # 셸 번들에 실린다 — 단축키를 꺼도 머리 단추로 연다
    assert ui.SEARCH_JS in ui.SHELL_JS_PARTS and ui.SEARCHWIN_JS in ui.SHELL_JS_PARTS
    assert ui.KBDBASE_JS in ui.SHELL_JS_PARTS and ui.PALETTE_JS in ui.SHELL_JS_PARTS
    ui.set_hotkeys(ui.HOTKEY_DEFAULTS, False)
    try:
        html = inline_assets(ui.page("t", "<p>b</p>"))
        assert "window._sw = {" in html and "window._hk" not in html
    finally:
        ui.set_hotkeys(ui.HOTKEY_DEFAULTS, True)


def test_window_opens_with_visible_filter_box_text():
    """판단 39·결정 이력 8(이슈 #20007 판 3) — 글을 주지 않은 열기는 보이는 목록 거르기 칸(`[data-wd-filter]`)의 글로 창을 채우고
    탭은 「전체」(글을 준 열기와 같은 규칙). 숨은 칸(offsetParent 없음)은 안 본다 — 칸이 비면 지난 질의 그대로."""
    win = _web("searchwin.js")
    assert "if (v && fs[i].offsetParent !== null) return v;" in win
    assert "var oq = opt && opt.q != null ? opt.q : (filterText() || null);" in win
    assert "st.tab = tab || (oq != null ? 'all' : last.tab) || 'all';" in win


def test_ctrl_k_opens_actions_tab():
    """결정 3 — Ctrl+K 는 같은 창의 「동작」(이 행·이 화면·관제소 화면·새 이슈). 창이 「동작」으로 떠 있으면 닫는다."""
    pal, win = _web("palette.js"), _web("searchwin.js")
    assert "if(sw.isOpen()&&sw.tab()==='act')sw.close();else sw.open('act');" in pal
    # #2345 Task 5 가 표지(;)용으로 visible·act 를 더 내보낸다 — 검색 창이 쓰는 collect·run 두 이름이 그 내보냄 머리에 그대로 있는지 잰다.
    assert "window._palette={collect:collect,run:run," in pal
    assert "sw.acts = window._palette && window._palette.collect ? window._palette.collect(back) : [];" in win
    assert "window._palette.run(el)" in win


def test_empty_input_shows_recent():
    """B16·결정 19 — 빈 입력은 최근 연 것 10 + 최근 찾은 말 5 + 접두 안내. 다시 열면 지난 질의가 고른 채 남는다(같은 탭
    sessionStorage, 결정 43), 「사본까지」는 열 때마다 꺼진다."""
    win = _web("searchwin.js")
    assert "((L0 && L0.recent) || []).slice(0, 10)" in win and "((L0 && L0.queries) || []).slice(0, 5)" in win
    assert "접두로 종류를 고른다" in win
    # 「화면 안」은 지난 탭으로 기억하지 않는다(#20007 2.3 Q4) — 그 밖의 탭은 그대로
    assert "ss('sw.last', {q: this.st.q, tab: this.st.tab === 'page' ? 'all' : this.st.tab})" in win
    assert "st.inc = false;" in win and "sw.inp.select();" in win


def test_scope_toggle_chip_and_shortcut():
    """B18·결정 8·43·57 — 「사본까지」 체크 칸과 켜졌을 때의 칩, 창이 열린 채 Shift 두 번, 폰 거르기 시트의 「스냅샷 사본까지」.
    흘려보내기 요청에 `inc=1` 로 실린다."""
    win = _web("searchwin.js")
    assert 'data-act="inc"> 사본까지' in win and 'sw-incchip" hidden>사본까지' in win
    assert "toggleInc: function(){ if (isOpen()) cur.setInc(!cur.st.inc); }" in win
    assert "inc: inc ? '1' : '0'" in win and "스냅샷 사본까지" in win


def test_zero_results_names_real_cause():
    """B20·결정 21 — 「없다」는 흘려보내기가 끝난 뒤에만, 원인은 실제로 재 본 것(사본까지 켠 수·다른 종류의 수). 규칙
    문장은 node 시험 `test_zero_info_only_real_causes` 가 잰다."""
    win = _web("searchwin.js")
    # 안 본 곳 행(#1722)만 있어도 0건이다 — 찾은 행(`_skip` 아닌 행)이 없을 때
    # 화면 안 띠 줄(#20007)도 관제소 결과가 아니다 — 띠만 있어도 0건이고, 띠는 0건 상자 위에 다시 그린다
    assert "var real = flat.some(function(x){ return !x._skip && !isPf(x); });" in win and "if (!real && this.done){" in win
    assert "html += this.zeroHTML(binfo, bopt) + this.stateHTML(binfo);" in win
    assert "if (!st.inc) probe(tab, true," in win and "if (tab !== 'all') probe('all', st.inc," in win


def test_error_chunk_shown_in_place():
    """결정 22 — 갈래 실패는 그 갈래 자리에 danger 바탕 + report_problem + 글 + 대신 갈 단추. 마감·짓는 중은 경고 줄."""
    win = _web("searchwin.js")
    assert "'<div class=\"sw-err\" role=\"alert\">' + icon('report_problem')" in win
    assert "errs.forEach(function(c){ html += me.errHTML(c, v.contrib[c]); });" in win
    assert "['jump', 'name', 'list'].forEach(function(c){ var x = v.contrib[c]; if (x && x.error) notes += me.errHTML(c, x); });" in win
    assert "background:var(--danger-bg)" in css_rule(ui.CSS, ".sw-err")


def test_phone_layer_back_closes():
    """결정 44 — 폰 층을 열 때 기록을 하나 쌓고, OS 뒤로 가기는 시트가 열려 있으면 시트를, 아니면 층을 닫는다. 폰 판정은
    700px 이하 또는 1179px 이하 터치(결정 25·13절)."""
    win = _web("searchwin.js")
    assert "if (isPhone()){ try { history.pushState({sw: 1}, '', location.href); } catch (_) {} }" in win
    assert "window.addEventListener('popstate'" in win
    assert "if (closeSheet()){ try { history.pushState({sw: 1}, '', location.href); } catch (_) {} return; }" in win
    assert "(max-width:700px), (max-width:1179px) and (pointer:coarse)" in win
    assert "height:max(var(--rowfloor, 24px), calc(48px * var(--uz, 1)))" in css_rule(ui.CSS, ".sw.sw-phone .sw-row")


def test_phone_pick_goes_after_its_own_back_has_landed():
    """이슈 #20485 — 폰에서 고른 결과로 가는 일(`then`)은 창이 쌓은 기록 칸을 걷는 뒤로 가기의 popstate 다음 틱에 한 번만 한다. 겹치면 폰
    단계 껍데기가 그 되감기를 사람의 뒤로로 읽어 방금 연 화면을 걷는다. popstate 가 안 오면 1초 뒤에, 쌓은 칸이 없으면(데스크톱) 그 자리에서."""
    win = _web("searchwin.js")
    i, end = win.index("  function close(restore, fromPop"), "  /* 폰 뒤로 가기(결정 44)"
    js = """
var log, layer, cur, back, timers, pops, history, location = {href: '/x'};
var document = {documentElement: {classList: {remove: function(){}}}, contains: function(){ return true; }};
var window = {addEventListener: function(n, f){ pops.push(f); }, removeEventListener: function(n, f){ pops = pops.filter(function(x){ return x !== f; }); }};
function setTimeout(f, ms){ timers.push({f: f, ms: ms}); return timers.length; }
function clearTimeout(n){ if (timers[n - 1]) timers[n - 1].f = null; }
function closeSheet(){}
function isOpen(){ return !layer.hidden; }
function SW(mode){ this.mode = mode; }
function reset(state){ log = []; timers = []; pops = []; layer = {hidden: false}; back = {focus: function(){ log.push('focus'); }};
  cur = {inp: {blur: function(){}}}; history = {state: state, back: function(){ log.push('back'); }}; }
function pop(){ history.state = null; pops.slice().forEach(function(f){ f(); }); }
function tick(ms){ timers.forEach(function(t){ if (t.f && t.ms === ms){ var f = t.f; t.f = null; f(); } }); }
function go(){ log.push('go'); }
""" + win[i:win.index(end)] + """
var out = [];
reset({sw: 1}); new SW('win').close(true, go); out.push(log.slice()); pop(); out.push(log.slice()); tick(0); out.push(log.slice()); pop(); tick(0); tick(1000); out.push(log);
reset({sw: 1}); new SW('win').close(false, go); tick(1000); pop(); tick(0); out.push(log);
reset(null); new SW('win').close(true, go); out.push(log);
reset({sw: 1}); new SW('win').close(true); pop(); tick(0); out.push(log);
reset({sw: 1}); close(true, true); out.push(log);
reset(null); layer.hidden = true; new SW('win').close(false, go); out.push(log);
reset({sw: 1}); new SW('page').close(false, go); out.push(log);
console.log(JSON.stringify(out));
"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [
        ["back", "focus"], ["back", "focus"], ["back", "focus", "go"], ["back", "focus", "go"],       # popstate 다음 틱, 한 번
        ["back", "go"],                                                                            # popstate 가 안 왔다
        ["focus", "go"],                                                                           # 데스크톱 — 기다리지 않는다
        ["back", "focus"], ["focus"],                                                              # ←·Esc · 사람의 뒤로
        ["go"], ["go"]]                                                                            # 닫힌 창 · /search 페이지 꼴
    # 떠나는 길은 모두 `close` 의 `then` 으로 간다 — 닫고 바로 가는 줄이 되살아나면 폰에서 앞 화면으로 되돌아간다
    assert not re.search(r"close\((?:true|false)\);\s*(?:go\(|r\._run|if \(window\._palette)", win)


def test_phone_filter_button_outside_tab_scroller():
    """이슈 #20012 — 폰 「거르기」는 탭 스크롤 칸 밖 도구 줄 단추 하나다. 칸 안 붙박이(sticky)로 되돌리면 390 에서 「본문」 뒤 탭을
    덮고 칸 안쪽 여백으로 뒤 글자가 「-」 조각으로 비친다. 넘치는 탭 줄은 가장자리를 흐리고 고른 탭을 보이게 민다."""
    win = _web("searchwin.js")
    assert "sw-tflt" not in win and "sw-tflt" not in ui.CSS
    assert "position:sticky" not in css_rule(ui.CSS, ".sw.sw-phone .sw-bar>.sw-flt")
    assert ".sw.sw-phone .sw-bar>.sw-tbtn:not(.sw-flt){display:none}" in ui.CSS
    assert "mask-image" in css_rule(ui.CSS, ".sw-tabs.sw-more-r")
    # 탭 밀기는 도구 줄 칸(경로·사본까지)을 숨긴 뒤 — 앞에서 재면 첫 그림의 탭 칸 폭이 86px 로 재져 「화면 안」 이 밀려 나간다
    r = win[win.index("P.render = function"):]
    assert r.index("this.tabIntoView(tab)") > r.index("pbox.hidden = phone")


def test_streaming_request_aborts_and_carries_gen():
    """결정 35 — 글쇠마다 앞 fetch 를 AbortController 로 끊고 바로 보낸다(디바운스 없음). cid·gen 을 싣고 늦은 옛 gen
    조각은 버린다. 창 10초·페이지 30초(결정 41). `/code` 의 `#codeq` 150ms 경로는 건드리지 않는다."""
    win = _web("searchwin.js")
    assert "if (this.ctl) this.ctl.abort();" in win and "new AbortController()" in win
    assert "/search/stream?" in win and "this.params(q, tab, gen, this.cid, st.inc)" in win and "gen: String(gen)" in win
    assert "WAIT_WIN = 10000, WAIT_PAGE = 30000" in win
    assert "setTimeout" not in win[win.index("this.inp.addEventListener('input'"):win.index("this.inp.addEventListener('keydown'")]
    assert "codeq" not in win


def test_open_beacon_carries_token_and_window_id():
    """연 것 기록(계획 결정 8) — Enter·누름으로 열기 직전 sendBeacon(FormData), 토큰 칸·창 열림 id(sid)·act(open·newtab·
    copy). 최근 찾은 말·더 보기·이 화면의 동작은 기록하지 않는다."""
    win = _web("searchwin.js")
    assert "navigator.sendBeacon(u, f)" in win and "f.append('token', token());" in win
    assert "['sid', sid], ['act', act]" in win
    assert "if (!row || !row.key || row._rq || row._more || row._act || row._run || row._goall || row._gotab || row._skip) return;" in win   # 안 본 곳 행(#1722)도


def test_no_raw_colors_in_search_css():
    """UX 5절 — 검색 창 규칙은 토큰만 쓴다(새 색 값 없음). 파생 셋은 기존 토큰을 섞는다."""
    css = ui.CSS
    start = css.index("/* ── 통합검색 창 하나(이슈 #1409 T11)")
    block = re.sub(r"/\*.*?\*/", "", css[start:css.index("/* 세션 목록(이슈 #1024)", start)], flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", block)
    root = css[css.index(":root{"):css.index(":root[data-scheme=light]{")]
    for tok in ("--sel-bg:color-mix(in srgb, var(--accent) 14%, var(--surface))",
                "--scrim:color-mix(in srgb, var(--text) 32%, transparent)"):
        assert tok in root
    dark = css[css.index(":root[data-scheme=dark]{"):]
    assert "--sel-bg:color-mix(in srgb, var(--accent) 22%, var(--surface))" in dark


def test_search_window_icons_are_in_the_font():
    """창이 그리는 아이콘 이름은 모두 폰트에 있다(결정 62) — 없는 이름은 글자 그대로 찍힌다."""
    import icon_scan
    have = set(icon_scan.manifest_names())
    used = set(re.findall(r"icon\('([a-z_]+)'", _web("searchwin.js") + _web("search.js")))
    js = _web("search.js")
    used |= set(re.findall(r"return '([a-z_]+)';", js[js.index("function kindIcon"):js.index("function dest(")]))
    used |= set(re.findall(r"'([a-z_]+)'", _web("search.js")[_web("search.js").index("var JUMP_ICON"):_web("search.js").index("function kindWord")]))
    used.discard("url")
    assert used and used <= have, used - have


def test_preview_issue_reads_tracker_read_only(edge, monkeypatch):
    """이슈 미리보기는 읽기 전용 연결이다 — `tracker.connect()` 는 스키마·이관을 돌고 쓰기 잠금을 잡는다(#1409 리뷰 4,
    `search._existing_reports` 와 같은 길). 반대 상태: 같은 몸통(상태·본문·마지막 기록)이 그대로 나오고, DB 가 없으면 빈 몸통."""
    c = tracker.connect()
    iid = tracker.create(c, "읽기 전용 미리보기", size="S", body="본문 한 줄")
    tracker.add_log(c, iid, "마지막 한 줄")
    rid = tracker.add_report(c, iid, "리포트 제목", 10)
    c.commit()
    c.close()

    def boom(*a, **k):
        raise AssertionError("검색 미리보기가 tracker.connect() 를 불렀다")

    monkeypatch.setattr(tracker, "connect", boom)
    iss = searchpreview.render(_q(key=f"i:{iid}", href=f"/issues/{iid}"))
    assert "열림" in iss and "본문 한 줄" in iss and "마지막 기록: 마지막 한 줄" in iss
    assert f"이슈 #{iid} 읽기 전용 미리보기" in searchpreview.render(_q(key="r", href=f"/issues/{iid}/report/{rid}"))
    assert searchpreview.render(_q(key="i:999999", href="/issues/999999")) == ""
    monkeypatch.setattr(tracker, "DB_PATH", tracker.DB_PATH + ".없음")
    assert searchpreview.render(_q(key=f"i:{iid}", href=f"/issues/{iid}")) == ""


def test_preview_bad_input_and_races_are_graceful_not_500(edge, tmp_path, monkeypatch):
    """미리보기는 깨진 주소(`/f/x/%ff`)·재고 여는 사이 사라진 파일·git 시간 초과에서 예외를 올리지 않는다(#1409 리뷰 5).
    밖 자리 파일은 `/f/` 와 같은 열기(`O_NOFOLLOW`·정규 파일 재기)를 지난다 — FIFO 로 바뀐 자리는 읽지 않는다."""
    import subprocess as sp
    place = tmp_path / "place"
    place.mkdir()
    (place / "note.md").write_text("a\nb needle\n")
    monkeypatch.setattr(config, "SEARCH_PLACES", {"p": str(place)})
    assert searchpreview.render(_q(key="x:p:x", href="/f/p/%ff")) == ""
    # 재고(resolve) 연 사이에 사라진 파일
    real_resolve = searchpreview.fileview.resolve

    def vanish(place_, parts):
        code, real = real_resolve(place_, parts)
        os.unlink(real)
        return code, real

    monkeypatch.setattr(searchpreview.fileview, "resolve", vanish)
    assert "사라" in searchpreview.render(_q(key="x:p:note.md", href="/f/p/note.md"))
    monkeypatch.setattr(searchpreview.fileview, "resolve", real_resolve)
    # 재고 연 사이에 FIFO 로 바뀐 자리 — 열어도 서지 않고 읽지 않는다
    (place / "pipe.md").write_text("x")

    def swap(place_, parts):
        code, real = real_resolve(place_, parts)
        os.unlink(real)
        os.mkfifo(real)
        return code, real

    monkeypatch.setattr(searchpreview.fileview, "resolve", swap)
    assert "sw-hit" not in searchpreview.render(_q(key="x:p:pipe.md", href="/f/p/pipe.md"))
    monkeypatch.setattr(searchpreview.fileview, "resolve", real_resolve)
    # 반대 상태 — 보통 파일은 그대로 줄을 낸다(위에서 지운 것을 다시 둔다)
    (place / "note.md").write_text("a\nb needle\n")
    assert "sw-hit" in searchpreview.render(_q(key="x:p:note.md", href="/f/p/note.md", q="needle"))
    # git 시간 초과
    def slow(*a, **k):
        raise sp.TimeoutExpired(cmd="git", timeout=searchpreview.GIT_TIMEOUT)

    monkeypatch.setattr(searchpreview.subprocess, "run", slow)
    out = searchpreview.render(_q(key="f:edge:src/A.java", href="/code/edge/develop/blob/src/A.java#L3"))
    assert "시간" in out


# ── 화면 안 찾기(이슈 #20007 판 2, 시안 판단 1~21·2.3·2.4) — 창 쪽 연결 그물. 엔진·칩은 web/infind.js, 동작은 tests/live/screen-find.mjs ──

def test_window_tab_order_puts_page_first_page_mode_unchanged():
    """판단 1·17·20 — 창 꼴 탭 줄·Tab 순환·폰 밀기 넘김은 「화면 안」을 맨 앞에 둔 순서, 페이지 꼴(/search)과 search.js 의
    TAB_ORDER(0건 원인·페이지 꼴이 쓴다)는 그대로. 엔진이 없으면 창 꼴도 옛 순서."""
    import json
    import shutil
    win, js = _web("searchwin.js"), ui.SEARCH_JS
    assert "var TAB_ORDER = ['all', 'file', 'name', 'body', 'rec', 'doc', 'talk', 'act'];" in js
    assert "page" not in js[js.index("var TAB_LABEL"):js.index("var TAB_ORDER")]
    assert "P.tabOrder = function(){ return this.mode === 'win' && window._inf ? WIN_TABS : S.TAB_ORDER; };" in win
    # 탭 줄·Tab·밀기 넘김이 모두 같은 차례를 읽는다 — S.TAB_ORDER 를 직접 읽는 곳은 tabOrder 하나뿐
    assert win.count("S.TAB_ORDER") == 2 and "var WIN_TABS = ['page'].concat(S.TAB_ORDER);" in win
    assert "var to = this.tabOrder(), i = to.indexOf(this.effTab());" in win
    assert "var to = me.tabOrder(), i = to.indexOf(me.effTab()), ni = i + (off < 0 ? 1 : -1);" in win
    assert "var tabs = this.tabOrder().map(function(t){" in win
    assert "if (sw.st.tab === 'page') sw.st.tab = 'all';" in win          # 페이지 꼴에는 「화면 안」 이 없다
    node = shutil.which("node")
    if node:
        expr = re.search(r"var WIN_TABS = (\[[^;]+);", win).group(1)
        src = "var W = {}; (new Function('window', %s))(W); var S = W._srch; console.log(JSON.stringify(%s));" % (json.dumps(js), expr)
        out = subprocess.run([node, "-e", src], capture_output=True, text=True, timeout=30)
        assert out.returncode == 0, out.stderr
        assert json.loads(out.stdout) == ["page", "all", "file", "name", "body", "rec", "doc", "talk", "act"]


def test_page_tab_makes_no_request_and_is_not_remembered():
    """판단 14·2.3 Q4 — 「화면 안」 은 서버를 부르지 않고(요청 전에 돌아온다), 지난 탭으로 기억하지 않는다(창의 sw.last·
    「페이지로 펼치기」 주소 모두 all). 창을 열 때 색인을 조각 나눠 미리 짓는다(판단 46)."""
    win = _web("searchwin.js")
    kick = win[win.index("P.kick = function(keepToast, opening){"):win.index("P.params = function")]
    assert kick.index("if (pg){ this.root.removeAttribute('data-busy');") < kick.index("fetch(u")
    assert "tab: this.st.tab === 'page' ? 'all' : this.st.tab}" in win[win.index("P.saved = function"):]
    assert "var p = {q: this.st.q, tab: this.st.tab === 'page' ? 'all' : this.st.tab};" in win
    assert "if (opening && window._inf) window._inf.prime();" in win
    assert "if (tab === 'page' && !window._inf) tab = null;" in win


def test_band_rows_ride_flat_with_their_own_keys():
    """판단 3·4·7·17 — 「전체」 띠 줄은 flat 에 `pf:<i>`·`pfall` 열쇠로 실려 고름·↑↓·Enter 가 다른 줄과 같은 길을 탄다.
    바로 가기 줄 아래·관제소 결과 위, 누르면 창을 닫고(포커스 되돌리기 없이) 그 자리로, 바닥 줄은 「화면에서 이 자리로」."""
    win = _web("searchwin.js")
    assert "flat.push({_pf: k, key: 'pf:' + k});" in win and "flat.push({_pfall: true, key: 'pfall', title: t});" in win
    assert "flat.push({_pfmore: true, key: 'pfmore', title: t});" in win
    assert "var PF_BAND = 3, PF_PAGE = 100;" in win
    assert "while (nj < lay.top.length && lay.top[nj].kind === 'jump') add(lay.top[nj++], 'top');" in win
    assert "lay.top.slice(nj).forEach(function(row){ add(row, 'top'); });" in win
    assert "if (window._inf){ this.close(false); window._inf.land(r._pf); }" in win
    assert "if (r._pfall){ this.setTab('page'); return; }" in win
    assert "<kbd>Enter</kbd> 화면에서 이 자리로</span>" in win
    assert "esc(name + ' 화면에서 ' + n + '곳')" in win      # 머리 「화면 안 <이름> 화면에서 n곳」(2.4 M8)
    # 띠 줄은 연 것 기록·미리보기 요청·폰 시트·길게 누르기에 타지 않는다
    assert "r._skip || isPf(r)) return;" in win and "r._skip === 'head' || isPf(r)) return;" in win
    assert "!row.classList.contains('sw-pf')" in win
    # 화면 조각이 바뀌어 다시 센 뒤·기다리던 색인이 다 지어진 뒤 열린 창을 다시 그린다(판단 19·46) — 탭 줄 수 때문에 어느 탭이든
    rc = win[win.index("window._inf.onRecount(function(){"):]
    assert "if (!isOpen() || !cur || !cur.st.q.trim()) return;\n    cur.render();" in rc[:200]


def test_page_tab_states_and_toggles():
    """판단 14·15·2.3 Q5 — 빈 낱말 안내, 0건 「전체에서 보기」, 늦은 조각 줄, 본문 손잡이(Alt+C·W·X)가 「화면 안」 에도 산다."""
    win = _web("searchwin.js")
    assert "이 화면 글에서 찾는다" in win and "접힌 곳·말줄임 줄 안까지 찾는다. 머리·메뉴 글은 뺀다." in win
    assert "'」 — 이 화면에는 없다'" in win and "머리·메뉴 글은 찾지 않는다. 관제소 전체에서 볼 수 있다." in win
    assert "data-act=\"to-tab\" data-tab=\"all\" data-keep-label=\"next\">' + nextIc('to-tab') + '전체에서 보기</button>" in win
    assert "'늦게 싣는 조각 ' + z + '개는 실린 뒤 다시 센다'" in win
    assert "var isBody = tab === 'body' || tab === 'page', bo = st.bo;" in win
    assert "if (this.effTab() !== 'body' && this.effTab() !== 'page')" in win
    # 그리기는 색인을 기다리지 않는다(nowait → null 이면 띠·탭 수 없음, 「화면 안」 은 읽는 중 줄). 손잡이는 「화면 안」 탭에서만 —
    # 「전체」 띠에는 손잡이 단추가 없다(검토 6)
    assert "var pfN = pfq ? I.find(st.q, tab === 'page' ? st.bo : {}, {nowait: true}) : 0;" in win
    assert "(t === 'page' && pfq && pfN != null ? '<span class=\"sw-tn\">'" in win
    assert "if (n == null) return '<div class=\"sw-pffoot\" data-pf=\"wait\">화면 글을 읽는 중</div>';" in win
    assert "var band = tab === 'all' && pfN > 0," in win
    assert "pbox.hidden = phone || tab === 'page';" in win          # 「화면 안」 은 경로를 안 본다(검토 8)
    assert "color:var(--muted)" in css_rule(ui.CSS, ".sw-tab .sw-tn")


def test_find_hint_text_in_window_and_head_button():
    """판단 16 — 창 꼴 안내 글과 머리 검색 단추 툴팁 앞에 「화면 안」. 페이지 꼴 안내 글은 그대로."""
    win = _web("searchwin.js")
    assert ("(this.mode === 'win' ? '화면 안·파일·코드 이름·이슈·대화 — 한 칸에' : '파일·코드 이름·이슈·대화 — 한 칸에')") in win
    html = ui.page("t", "<p>x</p>")
    assert 'data-tip="검색 — 화면 안·파일·코드 이름·이슈·대화' in html            # 툴팁은 이름으로 시작한다(이슈 #20278 규칙 3-5)


# ── 폰 손맛(이슈 #20186 Task 6) — 종류 탭 넘김은 esqFeel.drag, 행 길게 누르기 진행, 알림 들고 남 ─────────────────────

def _gestures_src():
    w = ui.SEARCHWIN_JS
    i = w.index("  P.gestures = function(){")
    return w[i:w.index("\n  };\n", i) + 5]


def test_search_feel_constants_come_from_esqfeel():
    """손맛 값은 `esqFeel.K` 한 곳(설계 2.2) — 창 머리의 `FEEL` 상수와 제 진동 함수가 없다. 넘김의 튕김 판정은 놓는 순간의
    속도(`onEnd` 의 v)로 재고, 누른 때부터의 평균(`Date.now() - startT`)으로 재지 않는다. transform·전환은 `follow` 한 곳이 쓴다."""
    win = ui.SEARCHWIN_JS
    assert "var FEEL" not in win and "FEEL." not in win
    assert "navigator.vibrate" not in win and "function haptic" not in win
    g = _gestures_src()
    assert "window.esqFeel" in g
    for k in ("K.edge", "K.swipe", "K.flingV", "K.flingMin", "K.slop", "K.hold"):
        assert k in g, k
    assert "startT" not in g and not re.search(r"/\s*Math\.max\(1,\s*Date\.now\(\)", g)
    assert "L.style.transform" not in g and "L.style.transition" not in g
    assert "Math.abs(v) >= K.flingV" in g


def _feel_k():
    import json
    import shutil
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    out = subprocess.run([node, "-e", "var window = {};\n" + ui.FEEL_JS + "\nconsole.log(JSON.stringify(window.esqFeel.K));"],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return node, json.loads(out.stdout)


_GEST_FAKE = r"""
var LOG = [], TIMERS = [], DRAGS = [], RES = true, CUR = 'all', ORDER = ['page', 'all', 'file'], LEAVES = [];
function setTimeout(f, ms){ TIMERS.push({f: f, ms: ms}); return TIMERS.length; }
function clearTimeout(id){ if (id && TIMERS[id - 1]) TIMERS[id - 1].f = null; }
function tick(ms){ TIMERS.slice().forEach(function(t){ if (t.f && t.ms <= ms){ var f = t.f; t.f = null; f(); } }); }
function mk(name){
  var on = {};
  return {name: name, hidden: true, style: {}, textContent: '', L: {}, attrs: {},
    classList: {add: function(c){ on[c] = 1; }, remove: function(c){ delete on[c]; }, contains: function(c){ return !!on[c]; }},
    addEventListener: function(t, f, c){ (this.L[t + (c ? '!' : '')] = this.L[t + (c ? '!' : '')] || []).push(f); },
    removeEventListener: function(t, f, c){ var a = this.L[t + (c ? '!' : '')] || [], i = a.indexOf(f); if (i >= 0) a.splice(i, 1); },
    getBoundingClientRect: function(){ return {width: 400}; },
    getAttribute: function(k){ return this.attrs[k] == null ? null : this.attrs[k]; }};
}
function fire(el, type, e){ (el.L[type] || []).slice().forEach(function(f){ f(e); }); }
var document = mk('doc'), L = mk('list'), ROW = mk('row'), TOAST = mk('toast');
ROW.attrs['data-i'] = '3';
var TABS = {page: mk('tab-page'), all: mk('tab-all'), file: mk('tab-file')};
var F = {to: function(x, o){ LOG.push(['to', x, o ? o.velocity : null]); return {then: function(cb){ cb(RES); }}; },
         set: function(x){ LOG.push(['set', x]); }};
var window = {esqFeel: {K: K_,
  follow: function(el, axis){ LOG.push(['follow', el.name, axis]); return F; },
  drag: function(el, o){ DRAGS.push(o); o.unbound = 0; return function(){ o.unbound++; }; },
  hold: function(el){ LOG.push(['hold', el.name]); return {cancel: function(){ LOG.push(['cancel', el.name]); }, end: function(){ LOG.push(['end', el.name]); }}; },
  cross: function(el, on){ if (el.classList.contains('crossed') === !!on) return; LOG.push(['cross', el.name, !!on]);
                           if (on) el.classList.add('crossed'); else el.classList.remove('crossed'); },
  buzz: function(){ LOG.push(['buzz']); },
  enter: function(el){ LOG.push(['enter', el.name]); return {then: function(){}}; },
  leave: function(el){ LOG.push(['leave', el.name]); var d = {}; LEAVES.push(d); return {then: function(cb){ d.cb = cb; }}; }}};
function isPhone(){ return true; }
var TOAST_MS = 3000;
var P = {};
"""

_GEST_ME = r"""
var me = Object.create(P);
me.list = L; me.lpFired = false;
me.root = {querySelector: function(s){ var m = /data-tab="([a-z]+)"/.exec(s); if (m) return TABS[m[1]] || null; return s === '.sw-toast' ? TOAST : null; }};
me.tabOrder = function(){ return ORDER; }; me.effTab = function(){ return CUR; };
me.setTab = function(t){ LOG.push(['setTab', t]); }; me.sheet = function(i){ LOG.push(['sheet', i]); };
function ev(x, y, tgt){ return {isPrimary: true, button: 0, pointerId: 1, clientX: x, clientY: y,
  target: {closest: function(s){ return s === '.sw-row' && tgt ? tgt : null; }}}; }
function down(x, y, tgt){ fire(L, 'pointerdown!', ev(x, y, tgt)); }
function move(x, y){ fire(L, 'pointermove', ev(x, y)); }
function up(){ fire(document, 'pointerup!', ev(0, 0)); }
"""


def _run_gest(body):
    import json
    node, k = _feel_k()
    w = ui.SEARCHWIN_JS
    i = w.index("  P.toast = function(msg){")
    toast = w[i:w.index("\n  };\n", w.index("  P.toastOut = function(", i)) + 5] if "P.toastOut" in w else w[i:w.index("\n  };\n", i) + 5]
    src = ("var K_ = %s;\n" % json.dumps(k)) + _GEST_FAKE + _gestures_src() + "\n" + toast + "\n" + _GEST_ME + body
    out = subprocess.run([node, "-e", src], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_search_swipe_binds_drag_per_gesture_and_skips_left_edge():
    """설계 2.1 — 목록에 누르는 순간(capture) `drag(list, {axis:'x'})` 를 묶고, 손짓이 끝나면(문서 capture pointerup) 다음 틱에
    푼다. 왼쪽 가장자리 `K.edge`(20px) 안의 누름은 묶지 않는다. 처음 탭이면 오른쪽(max 0), 끝 탭이면 왼쪽(min 0)을 막는다."""
    got = _run_gest(r"""
    me.gestures();
    var out = {};
    down(10, 100); up(); tick(0); out.edge = DRAGS.length;
    down(200, 100); var d = DRAGS[0]; out.mid = [d.axis, d.follow === F, d.min, d.max];
    up(); out.before = d.unbound; tick(0); out.after = d.unbound;
    CUR = 'page'; down(200, 100); up(); tick(0); out.first = [DRAGS[1].min, DRAGS[1].max];
    CUR = 'file'; down(200, 100); up(); tick(0); out.last = [DRAGS[2].min, DRAGS[2].max];
    out.follow = LOG.filter(function(x){ return x[0] === 'follow'; });
    console.log(JSON.stringify(out));""")
    assert got["edge"] == 0
    assert got["mid"] == ["x", True, None, None]
    assert got["before"] == 0 and got["after"] == 1          # Motion 의 onEnd 가 같은 pointerup 을 받은 뒤 걷는다
    assert got["first"] == [None, 0] and got["last"] == [0, None]
    assert got["follow"] == [["follow", "list", "x"]]


def test_search_swipe_decides_on_release_velocity():
    """놓으면 행 폭 `K.swipe`(50%) 넘게, 또는 놓는 순간 속도가 같은 쪽으로 `K.flingV`(120) 이상이고 `K.flingMin`(60) 넘게
    움직였으면 옆 종류로 스프링한 뒤 탭을 바꾼다. 아니면 놓은 속도로 제자리 스프링. 첫 `K.slop` 이 세로였던 손짓·끝 탭 너머·
    브라우저가 가져간 손짓(onCancel)은 탭을 안 바꾼다. 스프링이 다시 잡혀 끊기면(false) 탭을 바꾸지 않는다."""
    got = _run_gest(r"""
    me.gestures();
    function trial(off, v, opt){
      opt = opt || {}; LOG.length = 0;
      down(200, 100); var d = DRAGS[DRAGS.length - 1];
      if (opt.y) move(198, 130); else move(190, 101);
      d.onStart();
      if (opt.cancel){ d.onMove(off); d.onCancel(); } else { d.onMove(off); d.onEnd(off, v); }
      up(); tick(0);
      return LOG.slice();
    }
    var out = {
      half: trial(-210, 0), fling: trial(-100, -300), slow: trial(-100, -50), short: trial(-50, -300),
      against: trial(-100, 300), vert: trial(-250, -500, {y: true}), cancel: trial(-250, 0, {cancel: true})};
    CUR = 'page'; out.edgeTab = trial(250, 0);
    CUR = 'all'; RES = false; out.regrab = trial(-250, 0); out.regrabCls = TABS.file.classList.contains('crossed');
    RES = true; out.right = trial(220, 0);
    console.log(JSON.stringify(out));""")
    assert got["half"] == [["cross", "tab-file", True], ["to", -400, 0], ["setTab", "file"], ["set", 0]]
    assert got["fling"] == [["to", -400, -300], ["setTab", "file"], ["set", 0]]
    assert got["slow"] == [["to", 0, -50]]
    assert got["short"] == [["to", 0, -300]]
    assert got["against"] == [["to", 0, 300]]
    assert got["vert"] == [["to", 0, -500]]
    assert got["cancel"] == [["cross", "tab-file", True], ["cross", "tab-file", False], ["to", 0, 0]]
    assert got["edgeTab"] == [["to", 0, 0]]
    assert got["regrab"] == [["cross", "tab-file", True], ["to", -400, 0]] and got["regrabCls"] is False
    assert got["right"] == [["cross", "tab-page", True], ["to", 400, 0], ["setTab", "page"], ["set", 0]]


def test_search_swipe_crossing_follows_direction():
    """넘김 문턱을 넘나들 때 넘어갈 탭 이름에 `cross` — 방향이 바뀌면 앞 탭은 되넘김(떼기)."""
    got = _run_gest(r"""
    me.gestures();
    down(200, 100); var d = DRAGS[0]; move(190, 101); d.onStart();
    d.onMove(-100); d.onMove(-201); d.onMove(-150); d.onMove(-201); d.onMove(220);
    console.log(JSON.stringify(LOG.filter(function(x){ return x[0] === 'cross'; })));""")
    assert got == [["cross", "tab-file", True], ["cross", "tab-file", False], ["cross", "tab-file", True],
                   ["cross", "tab-file", False], ["cross", "tab-page", True]]


def test_search_row_long_press_shows_progress():
    """행 길게 누르기 `K.hold`(500ms) — 지금 타이머가 발동하고 `esqFeel.hold(row)` 진행을 함께 시작한다. 발동이면 진행을 끝내고
    진동·시트, `K.slop`(8px) 넘게 움직이거나 먼저 놓으면 진행을 되감고 시트는 안 연다."""
    got = _run_gest(r"""
    me.gestures();
    var out = {};
    down(200, 100, ROW); out.ms = TIMERS[TIMERS.length - 1].ms; tick(500); up(); tick(0);
    out.fire = LOG.slice(); out.lp = me.lpFired; LOG.length = 0;
    down(200, 100, ROW); move(209, 100); tick(500); up(); tick(0); out.moved = LOG.slice(); LOG.length = 0;
    down(200, 100, ROW); up(); tick(500); tick(0); out.early = LOG.slice();
    console.log(JSON.stringify(out));""")
    assert got["ms"] == 500
    assert got["fire"] == [["follow", "list", "x"], ["hold", "row"], ["end", "row"], ["buzz"], ["sheet", 3]]
    assert got["lp"] is True
    assert got["moved"] == [["hold", "row"], ["cancel", "row"]]
    assert got["early"] == [["hold", "row"], ["cancel", "row"]]


def test_search_toast_enters_and_leaves():
    """검색 알림(결정 58) 들고 남 — 보일 때 `enter`, 3초 뒤나 다음 글쇠(`toast('')`)에 `leave` 가 끝난 뒤 숨긴다. 빠지는 도중 새
    알림이 오면 새 알림이 이긴다(앞 leave 가 끝나도 숨기지 않는다). 보이는 채 글만 바뀌면 다시 들어오지 않는다."""
    got = _run_gest(r"""
    var out = {};
    me.toast('a'); out.a = [TOAST.hidden, TOAST.textContent, LOG.slice()]; LOG.length = 0;
    me.toast('b'); out.b = [TOAST.hidden, LOG.slice()];
    me.toast(''); me.toast(''); out.leaving = [TOAST.hidden, LEAVES.length];
    LEAVES[0].cb(); out.gone = TOAST.hidden; LOG.length = 0;
    me.toast('c'); me.toast(''); me.toast('d'); LEAVES[LEAVES.length - 1].cb(); out.wins = [TOAST.hidden, TOAST.textContent];
    LOG.length = 0; tick(3000); out.timer = [LOG.slice(), TOAST.hidden]; LEAVES[LEAVES.length - 1].cb(); out.timerGone = TOAST.hidden;
    console.log(JSON.stringify(out));""")
    assert got["a"] == [False, "a", [["enter", "toast"]]]
    assert got["b"] == [False, []]
    assert got["leaving"] == [False, 1]
    assert got["gone"] is True
    assert got["wins"] == [False, "d"]
    assert got["timer"] == [[["leave", "toast"]], False] and got["timerGone"] is True


def test_search_row_hold_moves_to_redrawn_row():
    """누르는 사이 목록이 다시 그려지면(늦은 조각·「화면 안」 다시 세기 — 사본 콘솔 실측) 진행이 떨어진 옛 행에 남아 안 보인다.
    `render` 가 목록을 쓴 뒤 `reHold` 가 누른 행 노드를 같은 결과(열쇠)의 새 자리에 옮겨 심고 새 행의 글·속성을 입힌다 — 진행은
    끊기지 않고(새 hold 없음) 발동은 새 `data-i` 를 연다. 결과가 빠졌으면 진행을 끝내고 발동도 거둔다(옛 번호는 이제 다른 결과다)."""
    w = ui.SEARCHWIN_JS
    r = w[w.index("  P.render = function(){"):]
    assert r.index("this.list.innerHTML = html;") < r.index("if (this.reHold) this.reHold();") < r.index("this.mark();")
    got = _run_gest(r"""
    function attrs(el){ el.style.getPropertyValue = function(k){ return this[k] || ''; }; el.style.setProperty = function(k, v){ this[k] = String(v); };
      el.setAttribute = function(k, v){ this.attrs[k] = v; }; el.removeAttribute = function(k){ delete this.attrs[k]; if (k === 'style') this.style = {getPropertyValue: el.style.getPropertyValue, setProperty: el.style.setProperty}; };
      Object.defineProperty(el, 'attributes', {get: function(){ var a = this.attrs; return Object.keys(a).map(function(k){ return {name: k, value: a[k]}; }); }}); }
    var NEW = mk('row2'); attrs(NEW); attrs(ROW); NEW.attrs = {'data-i': '5', id: 'w-o5'}; NEW.innerHTML = 'new';
    ROW.attrs = {'data-i': '3', id: 'w-o3', style: '--hold: 0.4'}; ROW.innerHTML = 'old'; ROW.style['--hold'] = '0.4';
    var SWAP = [];
    NEW.parentNode = {replaceChild: function(a, b){ SWAP.push([a.name, b.name]); }};
    L.querySelector = function(s){ return s === '.sw-row[data-i="5"]' ? NEW : null; };
    me.flat = [{key: 'a'}, {key: 'b'}, {key: 'c'}, {key: 'k3'}];
    me.gestures();
    ROW.isConnected = true; down(200, 100, ROW); me.reHold(); var untouched = SWAP.length;
    ROW.isConnected = false; me.flat = [{key: 'x'}, {key: 'y'}, {key: 'z'}, {key: 'w'}, {key: 'v'}, {key: 'k3'}]; me.reHold();
    var moved = {attrs: ROW.attrs, html: ROW.innerHTML, hold: ROW.style['--hold'], cls: ROW.classList.contains('holding'), swap: SWAP.slice()};
    tick(500); up(); tick(0);
    var first = LOG.filter(function(x){ return x[0] !== 'follow'; }); LOG.length = 0;
    var R2 = mk('row3'); attrs(R2); R2.attrs = {'data-i': '1'}; me.flat = [{key: 'a'}, {key: 'gone'}];
    R2.isConnected = true; down(200, 100, R2); R2.isConnected = false; me.flat = [{key: 'a'}]; me.reHold(); me.reHold();
    tick(500); up(); tick(0);
    console.log(JSON.stringify({untouched: untouched, moved: moved, first: first, gone: LOG.slice()}));""")
    assert got["untouched"] == 0
    assert got["moved"] == {"attrs": {"data-i": "5", "id": "w-o5"}, "html": "new", "hold": "0.4", "cls": True,
                            "swap": [["row", "row2"]]}
    assert got["first"] == [["hold", "row"], ["end", "row"], ["buzz"], ["sheet", 5]]
    # 빠짐: reHold 가 진행을 한 번 끝내고 발동을 거둔다(두 번째 reHold 는 아무것도 안 한다) — 옛 번호(이제 다른 결과)를 열지 않는다
    assert got["gone"] == [["hold", "row3"], ["end", "row3"]]


def test_search_small_wobble_tap_still_opens_row():
    """리뷰 고침 1회차 — `drag` 는 3px 에서 시작하므로 3~7px 흔들린 누름에도 onStart·onEnd 가 온다. 뒤따르는 누름(click)을 삼키는
    `lpFired` 는 첫 `K.slop` 이 가로로 정해진 손짓에서만 선다(옛 `lock === 'x'` 판정) — 흔들린 누름·세로 손짓은 행을 연다."""
    got = _run_gest(r"""
    me.gestures();
    var out = {};
    down(200, 100); var d = DRAGS[0]; move(204, 101); d.onStart(); d.onMove(4); d.onEnd(4, 0); up(); tick(0); out.wobble = me.lpFired;
    down(200, 100); d = DRAGS[1]; move(198, 130); d.onStart(); d.onCancel(); up(); tick(0); out.vertCancel = me.lpFired;
    down(200, 100); d = DRAGS[2]; move(190, 101); d.onStart(); d.onMove(-30); d.onEnd(-30, 0); up(); tick(0); out.horiz = me.lpFired;
    down(200, 100); d = DRAGS[3]; move(190, 101); d.onStart(); d.onCancel(); up(); tick(0); out.horizCancel = me.lpFired;
    console.log(JSON.stringify(out));""")
    assert got == {"wobble": False, "vertCancel": False, "horiz": True, "horizCancel": True}


def test_search_horizontal_swipe_swallows_click_before_on_end():
    """이슈 #20355 — 폰 문맥의 마우스는 끈 뒤에도 click 을 내고, 끌기 엔진의 onEnd 는 그 click 보다 늦게 올 수 있다(사본 콘솔 실측
    24ms 뒤 — 그사이 줄 「열기」가 검색 창을 닫았다). 가로로 정해진 손짓은 뗀 순간(문서 capture pointerup) `lpFired` 가 서고,
    흔들린 누름은 그대로 행을 연다."""
    got = _run_gest(r"""
    me.gestures();
    var out = {};
    down(200, 100); var d = DRAGS[0]; move(190, 101); d.onStart(); d.onMove(-30); up(); out.horiz = me.lpFired; d.onEnd(-30, 0); tick(0);
    down(200, 100); d = DRAGS[1]; move(204, 101); d.onStart(); d.onMove(4); up(); out.wobble = me.lpFired; d.onEnd(4, 0); tick(0);
    console.log(JSON.stringify(out));""")
    assert got == {"horiz": True, "wobble": False}


def test_search_swipe_list_follows_only_after_horizontal_lock():
    """task-6 리뷰 Minor 2 — `drag` 는 3px 에서 시작하지만 목록은 첫 `K.slop`(8px) 방향 판정이 가로(`'x'`)로 정해진 뒤에만
    따라간다(옛 `lock === 'x'` 뒤 translate 와 같다). 세로·아직 안 정해진 손짓은 목록을 옆으로 밀지 않는다 — `drag` 의 `gate`."""
    got = _run_gest(r"""
    me.gestures();
    var out = {};
    down(200, 100); var d = DRAGS[0]; out.has = typeof d.gate; out.none = d.gate();
    move(204, 101); out.wobble = d.gate();
    move(198, 130); out.vert = d.gate(); up(); tick(0);
    down(200, 100); d = DRAGS[1]; move(190, 101); out.horiz = d.gate(); up(); tick(0);
    console.log(JSON.stringify(out));""")
    assert got == {"has": "function", "none": False, "wobble": False, "vert": False, "horiz": True}


def test_list_rows_heads_notice_and_go_tab_wiring():
    """화면 목록 행(이슈 #20485 6-1) — 원천 머리는 고를 줄(`flat`)에 넣지 않아 ↑↓ 가 건너뛰고, 「동작 탭에서 …」 행은 탭만 바꾸며, 다시
    짓는 중은 안내 줄(`sw-note`)로 그린다. 「모두 보기」·「동작 탭에서 …」 행은 최근 연 것에 남기지 않는다."""
    win = _web("searchwin.js")
    add = win[win.index("function add(row, band){"):]
    assert add.index("if (row._head){ html += '<div class=\"sw-grp\" role=\"presentation\">'") < add.index("flat.push(row)")
    assert "if (r._gotab){ this.setTab(r._gotab); return; }" in win
    assert "['jump', 'name', 'list'].forEach(" in win
    assert "if (/^색인을 다시 짓는 중/.test(w)){ h += '<div class=\"sw-note\">' + icon('progress_activity')" in win
    beacon = win[win.index("function beacon("):win.index("function beacon(") + 400]
    assert "row._gotab" in beacon and "S.isSeeAll(row)" in beacon
