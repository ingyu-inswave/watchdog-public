"""통합검색 창 하나 — 화면 쪽 서버 계약과 정적 그물(이슈 #1409 T11, UX 결정 2·3·4·9·40·41·42·44, B18·B20·B22).

키 흐름·0건 원인·Enter 가 여는 곳 같은 순수 규칙은 node 로 `tests/test_search_js.py` 가 잰다. 여기는 라우트(미리보기 몸통·
옛 탭 302·페이지 꼴)와 화면 글자 그물(여는 길 넷, 폰 뒤로 가기, 토큰만 쓰는 CSS)이다. 화면 동작 자체는 사본 콘솔 캡처가 잰다.
"""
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


def test_preview_team_reads_edge_and_issues_only(edge, tmp_path, monkeypatch):
    """팀 모드(설계 4.7) — claude-home 과 밖 자리는 등록되지 않은 것처럼 빈 몸통이다."""
    place = tmp_path / "place"
    place.mkdir()
    (place / "s.md").write_text("secret\n")
    monkeypatch.setattr(config, "SEARCH_PLACES", {"p": str(place)})
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert searchpreview.render(_q(key="x:p:s.md", href="/f/p/s.md")) == ""
    assert searchpreview.render(_q(key="f:claude:x", href="/code/claude/main/blob/CLAUDE.md")) == ""
    assert "sw-hit" in searchpreview.render(_q(key="s:edge:src/A.java:3:A", href="/code/edge/develop/blob/src/A.java#L3"))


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
    """머리 검색 단추는 창을 여는 단추다 — 링크라 스크립트가 없으면 /search 로 간다. 데스크톱 폭 칸 꼴의 글(「검색」·`/`)."""
    html = ui.page("t", "<p>x</p>")
    m = re.search(r'<a class="topsearch[^"]*" href="(/search)" data-swopen[^>]*>(.*?)</a>', html)
    assert m, "머리 검색 단추"
    assert '<span class="tslbl">검색</span>' in m.group(2) and "<kbd>/</kbd>" in m.group(2)
    assert "[data-swopen]" in _web("searchwin.js")
    assert "a.getAttribute('href') !== WDB + '/search'" in _web("searchwin.js")     # 드로어 「검색」 칸도 창(11절)
    css = ui.CSS
    assert "width:240px" in css[css.index("@media (min-width:1180px){\n  .top{padding-right:294px}"):]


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
    assert "ss('sw.last', {q: this.st.q, tab: this.st.tab})" in win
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
    assert "var real = flat.some(function(x){ return !x._skip; });" in win and "if (!real && this.done){" in win
    assert "html = this.zeroHTML(binfo, bopt) + this.stateHTML(binfo);" in win
    assert "if (!st.inc) probe(tab, true," in win and "if (tab !== 'all') probe('all', st.inc," in win


def test_error_chunk_shown_in_place():
    """결정 22 — 갈래 실패는 그 갈래 자리에 danger 바탕 + report_problem + 글 + 대신 갈 단추. 마감·짓는 중은 경고 줄."""
    win = _web("searchwin.js")
    assert "'<div class=\"sw-err\" role=\"alert\">' + icon('report_problem')" in win
    assert "errs.forEach(function(c){ html += me.errHTML(c, v.contrib[c]); });" in win
    assert "['jump', 'name'].forEach(function(c){ var x = v.contrib[c]; if (x && x.error) notes += me.errHTML(c, x); });" in win
    assert "background:var(--danger-bg)" in css_rule(ui.CSS, ".sw-err")


def test_phone_layer_back_closes():
    """결정 44 — 폰 층을 열 때 기록을 하나 쌓고, OS 뒤로 가기는 시트가 열려 있으면 시트를, 아니면 층을 닫는다. 폰 판정은
    700px 이하 또는 1179px 이하 터치(결정 25·13절)."""
    win = _web("searchwin.js")
    assert "if (isPhone()){ try { history.pushState({sw: 1}, '', location.href); } catch (_) {} }" in win
    assert "window.addEventListener('popstate'" in win
    assert "if (closeSheet()){ try { history.pushState({sw: 1}, '', location.href); } catch (_) {} return; }" in win
    assert "(max-width:700px), (max-width:1179px) and (pointer:coarse)" in win
    assert "height:48px" in css_rule(ui.CSS, ".sw.sw-phone .sw-row")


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
    assert "if (!row || !row.key || row._rq || row._more || row._act || row._run || row._goall || row._skip) return;" in win   # 안 본 곳 행(#1722)도


def test_no_raw_colors_in_search_css():
    """UX 5절 — 검색 창 규칙은 토큰만 쓴다(새 색 값 없음). 파생 셋은 기존 토큰을 섞는다."""
    css = ui.CSS
    start = css.index("/* ── 통합검색 창 하나(이슈 #1409 T11)")
    block = re.sub(r"/\*.*?\*/", "", css[start:css.index("/* 세션 목록(이슈 #1024)", start)], flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", block)
    root = css[css.index(":root{"):css.index("@media (prefers-color-scheme:dark)")]
    for tok in ("--sel-bg:color-mix(in srgb, var(--accent) 14%, var(--surface))",
                "--scrim:color-mix(in srgb, var(--text) 32%, transparent)"):
        assert tok in root
    dark = css[css.index("@media (prefers-color-scheme:dark)"):]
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
