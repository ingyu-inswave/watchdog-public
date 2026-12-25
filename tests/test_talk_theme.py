"""대화 면 글꼴과 테마(이슈 #2295, 이슈 #20317 작업 6) — 머리 보기 설정 단추 마크업·CSS 계약·팔레트 대비·글꼴 자산·`web/talkzoom.js`
단추 동작.

동작 시나리오는 `test_talk_zoom._ZOOM` 가짜 DOM(보기 값 대역 `fView` 포함)을 빌려 쓴다. 그 하네스의 머리 줄에는 보기 설정 단추가
없어서, 스크립트가 뿌리를 찾는 순간(`document.getElementById`)에 머리 단추·좁은 창 뜬 칸 줄·판 끝 틀을 단다."""
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess

import pytest

import console
import talkview
import ui
from test_sessionchat_js import _node
from test_talk_contrast import _hex, _ratio, _talk_backgrounds
from test_talk_zoom import _ZOOM

HERE = pathlib.Path(__file__).resolve().parent.parent
WEB = HERE / "web"
ASSETS = HERE / "assets"
TERMS = tuple(v for v, _n in talkview.THEMES[1:])
PAINTED = tuple(t for t in TERMS if talkview.THEME_HL[t])


def _page(monkeypatch, tmp_path):
    """대화 면 페이지 본문 — 빈 이슈 하나를 만들어 `render_page` 를 그대로 부른다(`test_talkview_render._page` 와 같은 꼴)."""
    import commits
    import tracker
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    conn = tracker.connect()
    iid = tracker.create(conn, "테마 시험", size="S")
    code, html = talkview.render_page("tok", iid, agents={}, registry=None)
    assert code == 200
    return html


# ── 마크업 ────────────────────────────────────────────────────────────────────────────────────

def test_head_has_view_button_narrow_row_and_panel_tail():
    """판단 9 — 아이콘 `tune`, 이름 「보기 설정 — 100% · 기본 (관제소 전체)」, 판(대화 상자)을 연다. 테마 열 항목은 머리 줄에 없고 판에
    있다. 좁은 창 뜬 칸 아래 「보기 설정」 줄, 판 끝에 실을 글(새 창으로 열기)은 틀(`template`)에 둔다."""
    html = talkview._theme_html("<a class=\"tk-win1\">x</a>")
    btn = html[:html.index("</button>")]
    assert 'data-th="pop"' in btn and 'aria-haspopup="dialog"' in btn and ui.icon("tune") in btn and "terminal" not in html
    assert 'aria-label="보기 설정 — 100% · 기본 (관제소 전체)"' in btn and 'title="보기 설정 — 100% · 기본 (관제소 전체)"' in btn
    assert '<div class="tk-thm"><button type="button" class="btn ghost tk-thv" data-th="row"' in html and "<span>보기 설정</span>" in html
    assert '<template class="tk-thx"><a class="tk-win1">x</a></template>' in html
    for v, _name in talkview.THEMES:
        assert f'data-th="{v}"' not in html
    assert len(talkview.THEMES) == 10 and all(v.startswith("term-") for v in TERMS)   # CSS 고르개 `[data-theme^=term]` 가 묶는다
    assert set(TERMS) == set(talkview.THEME_HL)


def test_head_button_name_carries_the_bound_view_value():
    """처음 이름은 이 요청의 보기 값(데스크톱 크기) — 스크립트 전에도 지금 값이다."""
    ui.bind_request_view({"theme": "term-dark", "fz_desk": 16, "fz_phone": 20, "at": "", "unset": ()})
    try:
        assert 'aria-label="보기 설정 — 114% · 터미널 어두움 (관제소 전체)"' in talkview._theme_html()
    finally:
        ui.clear_request_view()


def test_talk_face_has_no_own_boot_line_the_document_root_carries_the_theme(monkeypatch, tmp_path):
    """테마는 문서 뿌리 값이다(이슈 #20317) — 대화 면 뿌리에 달던 선적용 한 줄은 걷었고 셸 머리 인라인(`view.boot_script`)이 맡는다."""
    html = _page(monkeypatch, tmp_path)
    assert "document.getElementById('sessionchat').setAttribute('data-theme'" not in html
    assert not hasattr(talkview, "_theme_boot")
    assert html.index('<div id="sessionchat"') < html.index('<header class="hd">')
    assert html.index('data-th="pop"') < html.index('data-fz="down"')          # 크기 칸 왼쪽


def test_theme_hl_rules_follow_the_shell_and_precede_talk_css(monkeypatch, tmp_path):
    html = _page(monkeypatch, tmp_path)
    shell_hl = html.index(":where(:root[data-scheme=dark]:not([data-theme^=term])) .hl ")
    theme_hl = html.index(":where(:root[data-theme=term-dark]) .hl ")
    talk_css = html.index("/* ── 글꼴과 테마")
    assert shell_hl < theme_hl < talk_css


# ── CSS 계약 ──────────────────────────────────────────────────────────────────────────────────

def test_default_theme_font_fix_is_scoped_to_the_talk_face():
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    root = css.split("#sessionchat.talk{--talk-sans:")[1].split("}")[0]
    assert '"Noto Sans CJK KR"' in root and '"Malgun Gothic"' in root and "font-family:var(--talk-sans)" in root
    assert root.index('"Noto Sans KR"') < root.index('"Noto Sans CJK KR"') < root.index("sans-serif")
    assert ("#sessionchat.talk code,#sessionchat.talk samp,#sessionchat.talk pre,#sessionchat.talk .sc-body kbd"
            "{font-family:var(--mono)}") in css
    # 셸 body 스택은 그대로다(관제소 전체는 판 밖)
    assert '"Apple SD Gothic Neo","Noto Sans KR",sans-serif;' in (WEB / "shell.css").read_text(encoding="utf-8")


def test_terminal_themes_override_tokens_and_use_one_mono():
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    term = css.split(":root[data-theme^=term] #sessionchat.talk{")[1].split("}")[0]
    assert "--mono:var(--term-mono)" in term and "font-family:var(--term-mono)" in term
    assert '--term-mono:"D2Coding Talk"' in ui.CSS and "--term-mono:" not in css      # 정의는 셸 뿌리 하나(이슈 #20317)
    mine = css.split(":root[data-theme^=term] #sessionchat.talk .ln.mine>div:not([class^=sa-]){")[1].split("}")[0]
    assert "justify-self:stretch" in mine and "max-width:none" in mine
    assert 'content:"›"' in css
    # 넓은 창은 단추가 판을 열고, 좁은 창은 단추를 숨기고 크기 뜬 칸 아래 「보기 설정」 줄을 함께 띄운다(옛 테마 메뉴 꼴 `thpop` 은 없다)
    assert "thpop" not in css and "#sessionchat.talk .tk-thm{display:none;" in css
    narrow = css.split("@media (max-width:1023px),(max-width:1179px) and (pointer:coarse){")[-1].split("\n}")[0]
    assert "#sessionchat.talk .tk-th{display:none}" in narrow and "#sessionchat.talk.fzpop .tk-thm{display:flex" in narrow


def _palettes():
    """셸 CSS 의 터미널 팔레트 아홉 덩이(문서 뿌리 `:root[data-theme=…]`, 이슈 #20317) — 이름 → (r,g,b). 같은 덩이 토큰을 가리키는
    값(`--del-fg:var(--danger)`)은 그 값으로 풀고, 섞은 값(`color-mix`)은 뺀다."""
    css = (WEB / "shell.css").read_text(encoding="utf-8")
    out = {}
    for t in TERMS:
        block = css.split(f":root[data-theme={t}]{{")[1].split("}")[0]
        out[t] = {k: _hex(v) for k, v in re.findall(r"--([\w-]+):(#[0-9a-fA-F]{3,6})\b", block)}
        for k, ref in re.findall(r"--([\w-]+):var\(--([\w-]+)\)", block):
            if ref in out[t]:
                out[t][k] = out[t][ref]
    return out


def test_palettes_live_in_the_shell_and_keep_aa_on_every_background():
    pal = _palettes()
    worst = []
    for t, tok in pal.items():
        for fg in ("text", "muted", "accent", "ok", "warn", "danger"):
            for bg in ("bg", "surface", "surface-2"):
                q = _ratio(tok[fg], tok[bg])
                if q < 4.5:
                    worst.append((t, fg, bg, round(q, 2)))
        for fg, bg in (("accent-ink", "accent"), ("danger-ink", "danger"), ("ok", "ok-bg"), ("warn", "warn-bg"),
                       ("danger", "danger-bg"), ("add-fg", "add-bg"), ("del-fg", "del-bg")):
            q = _ratio(tok[fg], tok[bg])
            if q < 4.5:
                worst.append((t, fg, bg, round(q, 2)))
    assert worst == []


def _theme_token_colours(theme):
    css = talkview._theme_hl_css()
    got = {}
    for cls, body in re.findall(r":where\(:root\[data-theme=" + theme + r"\]\) \.hl \.([\w-]+)\{([^}]*)\}", css):
        m = re.search(r"(?<![-\w])color:\s*(#[0-9a-fA-F]{3,6})\b", body)
        if m and cls not in ("err", "cs", "w"):
            got[cls] = _hex(m.group(1))
    return got


def test_painted_tokens_keep_4_5_on_terminal_backgrounds():
    pal = _palettes()
    worst = []
    for t in PAINTED:
        cols = _theme_token_colours(t)
        assert len(cols) > 30, t
        cols["muted"] = pal[t]["muted"]
        for place, bg in _talk_backgrounds(pal[t]).items():
            for cls, fg in cols.items():
                q = _ratio(fg, bg)
                if q < 4.5:
                    worst.append((t, place, cls, round(q, 2)))
    assert worst == []


def test_theme_hl_rules_stay_at_shell_specificity_and_drop_native_underline():
    css = talkview._theme_hl_css()
    for sel in re.findall(r"^([^{]+)\{", css.removeprefix("<style>"), flags=re.M):
        assert sel.startswith(":where(:root[data-theme"), sel                     # 특이도는 `.hl .x` 와 같은 (0,2,0)
    dark = css.split(":where(:root[data-theme=term-dark]) .hl .nc{")[1].split("}")[0]
    assert "underline" not in dark


# ── 글꼴 자산 ─────────────────────────────────────────────────────────────────────────────────

def test_subset_fonts_are_served_small_and_cache_busted_by_md5():
    css = ui.CSS                                    # 터미널 테마가 관제소 전체라 글꼴은 셸 CSS 에 산다(이슈 #20317 판단 18)
    for name in ("d2coding.woff2", "d2coding-bold.woff2"):
        data = (ASSETS / name).read_bytes()
        assert data[:4] == b"wOF2" and len(data) < 400_000           # 힌팅 남긴 판 339·375KB
        assert name in console.ASSET_STATIC and console.ASSET_STATIC[name][0] == "font/woff2"
        v = hashlib.md5(data).hexdigest()[:10]
        assert f"url(/assets/{name}?v={v})" in css, f"{name} 를 바꿨으면 shell.css 의 ?v= 를 {v} 로"
        assert f"assets/{name}" in (HERE / "bin" / "deploy-console").read_text(encoding="utf-8")
    lic = (ASSETS / "LICENSE").read_text(encoding="utf-8")
    assert "SIL OPEN FONT LICENSE Version 1.1" in lic and "NAVER Corporation" in lic


def test_font_url_gets_the_base_path_prefix():
    css = ui.css_with_base("/watchdog")
    assert "url(/watchdog/assets/d2coding.woff2?v=" in css and "url(/assets/d2coding" not in css


# ── 동작(node 가짜 DOM) ───────────────────────────────────────────────────────────────────────

_TH = _ZOOM + r"""
var _gid = fDoc.getElementById, wins = [];
fDoc.getElementById = function(id){
  var r = _gid(id);
  if (r && !r.querySelector('.tk-th')) {
    mk('BUTTON', 'btn ghost tk-th', head, {'data-th': 'pop', 'aria-expanded': 'false'});
    var m = mk('DIV', 'tk-thm', head);
    mk('BUTTON', 'btn ghost tk-thv', m, {'data-th': 'row'});
    mk('TEMPLATE', 'tk-thx', head).innerHTML = '<a class="btn ghost tk-win1" href="/issues/7/talk?chrome=0">새 창으로 열기</a>';
  }
  return r;
};
fWin.open = function(u, n, f){ wins.push([u, n, f]); return {focus: function(){}}; };
fWin.wdPopout = {open: function(u, n, s){ wins.push([u, n, s]); return {win: {focus: function(){}}, how: 'opened'}; }};   /* 공용 부품(이슈 #20297) */
function th(v){ return root.querySelector('[data-th="' + v + '"]'); }
"""


def test_theme_button_opens_panel():
    """판단 9 — 머리 단추를 누르면 관제소 보기 설정 판을 그 단추에 붙여 연다(`wdView.openPanel(단추, 판 끝 글)`). 같은 단추를 다시
    누르면 닫는다. 이름은 지금 크기·테마와 「관제소 전체」."""
    r = _node(_TH + "boot({}); fire('click', th('pop')); var a=[vcalls.slice(), vopen === th('pop')];"
              " fire('click', th('pop')); a.push(vcalls.slice(-1), vopen); vset({theme: 'term-dark', fz: 16});"
              " a.push(th('pop').getAttribute('aria-label'), th('pop').getAttribute('title'), fWin.talkTheme.get());"
              " console.log(JSON.stringify(a));")
    tail = '<a class="btn ghost tk-win1" href="/issues/7/talk?chrome=0">새 창으로 열기</a>'
    assert r == [[["open", "pop", tail]], True, ["close"], None,
                 "보기 설정 — 114% · 터미널 어두움 (관제소 전체)", "보기 설정 — 114% · 터미널 어두움 (관제소 전체)", "term-dark"]


def test_narrow_row_closes_the_size_pop_and_opens_the_panel_on_the_pop_button():
    """좁은 창 — 크기 뜬 칸 아래 「보기 설정」 줄은 뜬 칸을 닫고 판을 백분율 단추에 붙인다. 그 단추를 다시 누르면 판만 닫는다."""
    r = _node(_TH + "boot({}); click('pop'); fire('click', th('row'));"
              " var a=[!root.cls.fzpop, vcalls[0][1]]; click('pop'); a.push(vcalls.slice(-1), !root.cls.fzpop);"
              " click('pop'); a.push(root.cls.fzpop === 1); console.log(JSON.stringify(a));")
    assert r == [True, "pop", ["close"], True, True]


def test_theme_set_goes_to_the_global_value():
    """`talkTheme`(⋮ 보기 설정 시트가 부른다)은 이름 그대로 관제소 보기 값을 가리킨다 — 모르는 값은 버린다. 옛 기억 키를 쓰지 않는다."""
    r = _node(_TH + "boot({}); fWin.talkTheme.set('term-hc'); fWin.talkTheme.set('neon');"
              " console.log(JSON.stringify([vcalls, fWin.talkTheme.get(), Object.keys(store), root.getAttribute('data-theme')]));")
    assert r == [["th:term-hc"], "term-hc", [], None]           # 대화 면 뿌리에는 테마를 달지 않는다(팔레트는 문서 뿌리)


def test_panel_new_window_item_opens_the_sized_window_and_closes_the_panel():
    """판 끝 「새 창으로 열기」 — 판은 뿌리 밖이라 머리 줄 링크와 같은 따로 창(공용 부품 `wdPopout.open` 좁게, 이슈 #20297)을 여기서 띄우고 판을 닫는다. 수정키는 브라우저 몫."""
    r = _node(_TH + "boot({}); fire('click', th('pop')); var pan = mk('DIV', 'vpanel');"
              " var a = mk('A', 'btn ghost tk-win1', pan, {href: '/issues/7/talk?chrome=0', target: 'wd-talk-7'});"
              " var p1 = fire('click', a); var out=[p1, wins.slice(), vcalls.slice(-1)];"
              " out.push(fire('click', a, {ctrlKey: true}), wins.length); console.log(JSON.stringify(out));")
    assert r == [True, [["/issues/7/talk?chrome=0", "wd-talk-7", "narrow"]], ["close"], False, 1]


def test_js_theme_names_match_the_python_list():
    js = (WEB / "talkzoom.js").read_text(encoding="utf-8")
    got = dict(re.findall(r"'(default|term-[\w-]+)': '([^']+)'", js.split("var THEMES = {")[1].split("}")[0]))
    assert got == dict(talkview.THEMES)


def test_fonts_are_always_fetched_not_taken_from_the_device():
    css = re.sub(r"/\*.*?\*/", "", ui.CSS, flags=re.S)
    faces = [f for f in re.findall(r"@font-face\{[^}]*\}", css) if "D2Coding Talk" in f]
    assert len(faces) == 2 and not any("local(" in f for f in faces)     # 결정 2295.3 — 기기 판 렌더가 번졌다
    talk = re.findall(r"@font-face\{[^}]*\}", re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S))
    assert len(talk) == 4 and not any("local(" in f or "D2Coding" in f for f in talk)     # 고른 대화 글꼴 둘(이슈 #20662)도 같은 까닭


def test_talk_fonts_are_served_whole_and_cache_busted_by_md5():
    """고른 대화 글꼴(이슈 #20662) — 예약된 이름이라 줄이지 않은 원본이고, 허용 목록·배포 목록·고지에 다 있다."""
    TTFont = pytest.importorskip("fontTools.ttLib").TTFont
    pytest.importorskip("brotli")       # woff2 를 푸는 C 모듈 — 없으면 fontTools 가 여는 중에 던진다(GIL 없는 시험 자리엔 안 넣는다, 싣는 순간 GIL 이 켜진다)
    lic = (ASSETS / "LICENSE").read_text(encoding="utf-8")
    for name in ("pretendard", "pretendard-bold", "plexkr", "plexkr-bold"):
        name += ".woff2"
        data = (ASSETS / name).read_bytes()
        assert f"url(/assets/{name}?v={hashlib.md5(data).hexdigest()[:10]})" in ui.TALK_CSS, name
        assert console.ASSET_STATIC[name][0] == "font/woff2" and name in lic
        assert f"assets/{name}" in (HERE / "bin" / "deploy-console").read_text(encoding="utf-8")
        assert sum(0xAC00 <= c <= 0xD7A3 for c in TTFont(ASSETS / name).getBestCmap()) == 11172, name     # 한글 전부 — 줄인 파일이 아니다
    assert "Reserved Font Name Pretendard" in lic and 'Reserved Font Name "Plex"' in lic



def test_terminal_control_border_keeps_3_to_1():
    """셸 `--control-border` 밝음·어두움 값은 터미널 바탕 몇에서 3:1 아래다 — 터미널 팔레트마다 `--muted` 로 돌린다(WCAG 1.4.11,
    관제소 전체 — 이슈 #20317 판단 17). 대화 면 CSS 는 더 덮지 않는다."""
    shell = (WEB / "shell.css").read_text(encoding="utf-8")
    for t in TERMS:
        assert "--control-border:var(--muted)" in shell.split(f":root[data-theme={t}]{{")[1].split("}")[0], t
    assert "--control-border:" not in re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    pal = _palettes()
    low = [(t, bg, round(_ratio(tok["muted"], tok[bg]), 2)) for t, tok in pal.items() for bg in ("bg", "surface-2")
           if _ratio(tok["muted"], tok[bg]) < 3]
    assert low == []


def test_reset_rule_covers_every_shell_token_so_unpainted_themes_do_not_leak():
    """풀기 규칙이 셸 `hl_css` 의 이름을 다 덮어야 녹색 인광·호박색(칠하지 않음)에 OS 셸 색이 새지 않는다."""
    import codeview
    css = talkview._theme_hl_css()
    reset = css.split(":where(:root[data-theme^=term]) .hl :is(")[1].split(")")[0].split(",")
    assert "color:inherit" in css.split(":where(:root[data-theme^=term]) .hl :is(")[1].split("}")[0]
    shell = set(re.findall(r"\.hl \.([\w-]+)\s*\{", codeview.hl_css()))
    assert shell and shell <= {n.lstrip(".") for n in reset}
    for t in TERMS:
        if not talkview.THEME_HL[t]:
            assert f"[data-theme={t}])" not in css


def test_missing_pygments_style_only_drops_that_theme(monkeypatch):
    """옛 pygments 에 스타일이 없으면 그 테마만 칠하지 않고 페이지는 산다."""
    from pygments.formatters import HtmlFormatter
    from pygments.util import ClassNotFound
    real = HtmlFormatter.__init__

    def init(self, **kw):
        if kw.get("style") == "nord":
            raise ClassNotFound("no nord")
        real(self, **kw)
    monkeypatch.setattr(HtmlFormatter, "__init__", init)
    talkview._theme_hl_css.cache_clear()
    try:
        css = talkview._theme_hl_css()
        assert "[data-theme=term-cool])" not in css and "[data-theme=term-dark]) .hl .k{" in css
    finally:
        talkview._theme_hl_css.cache_clear()


# ── 내 글 강조(이슈 #20071 작업 3) — 토큰 · 대비 · 규칙 ──────────────────────────────────────────

def _mine_pcts():
    """팔레트마다 `--mine-pct` — 기본 밝음(`:root`)·기본 어두움(뿌리 `data-scheme=dark`)·터미널 아홉. 없으면 None."""
    css = (WEB / "shell.css").read_text(encoding="utf-8")
    root = css.split(":root{", 1)[1].split("\n}", 1)[0]
    dark = css.split(":root[data-scheme=dark]{", 1)[1].split("\n}", 1)[0]

    def pick(blk):
        m = re.search(r"--mine-pct:\s*(\d+)%", blk)
        return int(m.group(1)) if m else None
    out = {"default-light": pick(root), "default-dark": pick(dark)}
    for t in TERMS:
        out[t] = pick(css.split(f":root[data-theme={t}]{{")[1].split("}")[0])
    return out


def _mine_palettes():
    """`--mine-bg` 대비를 잴 팔레트 — 이름 → 토큰(r,g,b). 기본 밝음·어두움은 셸 첫·둘째 선언."""
    css = (WEB / "shell.css").read_text(encoding="utf-8")
    out = {}
    for which, name in ((0, "default-light"), (1, "default-dark")):
        out[name] = {n: _hex(re.findall(r"--" + n + r":\s*(#[0-9a-fA-F]{3,6})\b", css)[which])
                     for n in ("text", "muted", "ok", "accent", "bg", "surface")}
    out.update(_palettes())
    return out


def test_mine_tokens_in_every_palette():
    pct = _mine_pcts()
    assert set(pct) == {"default-light", "default-dark", *TERMS}
    assert all(isinstance(v, int) and 0 <= v <= 18 for v in pct.values()), pct
    assert pct["default-light"] == 10 and pct["default-dark"] == 18
    assert pct["term-dark"] == 12 and pct["term-light"] == 10
    talk = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    block = talk.split("#sessionchat.talk{--mine-bg:", 1)[1].split("}", 1)[0]
    assert block.startswith("color-mix(in srgb,var(--accent) var(--mine-pct),var(--surface))")
    assert "--mine-line:color-mix(in srgb,var(--accent) 40%,var(--surface))" in block
    assert "--mine-edge:var(--accent)" in block


def test_mine_contrast():
    """내 글 칸 위 글자 `--text`·`--muted`·`--ok` 4.5:1, 띠(`--mine-edge`=강조색)는 칸·흐름 바탕 위 3:1.
    섞음은 CSS `color-mix(in srgb)` 처럼 부호화된 값을 성분별로 섞는다(`_talk_backgrounds` 와 같은 셈)."""
    pct = _mine_pcts()
    bad = []
    for name, tok in _mine_palettes().items():
        p = pct[name] / 100
        bg = tuple(a * p + s * (1 - p) for a, s in zip(tok["accent"], tok["surface"]))
        for fg in ("text", "muted", "ok"):
            if _ratio(tok[fg], bg) < 4.5:
                bad.append((name, fg, round(_ratio(tok[fg], bg), 2)))
        for place, under in (("칸", bg), ("바탕", tok["bg"]), ("카드", tok["surface"])):
            if _ratio(tok["accent"], under) < 3:
                bad.append((name, "edge/" + place, round(_ratio(tok["accent"], under), 2)))
    assert bad == []


def test_mine_rule_left_edge():
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    rules = {}
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        rules.setdefault(sel.strip(), body)  # 같은 선택자는 첫 규칙(질의 안 덮어쓰기는 폭만 바꾼다)
    bubble = rules["#sessionchat.talk .ln.mine>div:not([class^=sa-])"]
    assert "background:var(--mine-bg)" in bubble
    assert "inset 4px 0 0 var(--mine-edge)" in bubble and "inset 0 0 0 1px var(--mine-line)" in bubble
    assert "font-weight:600" in rules["#sessionchat.talk .ln.mine .who"]
    term = rules[":root[data-theme^=term] #sessionchat.talk .ln.mine>div:not([class^=sa-])"]
    assert "box-shadow:inset 4px 0 0 var(--mine-edge)" in term and "--mine-line" not in term
    assert "padding:4px 12px 4px 28px" in term
    assert 'content:"›"' in rules[":root[data-theme^=term] #sessionchat.talk .ln.mine>div:not([class^=sa-])::before"]
    # 작업 4 의 가리킴 테(outline)를 막지 않는다
    assert not [s for s, b in rules.items() if ".ln.mine" in s and "outline" in b]


# ── 진짜 브라우저 — 대화 면 머리 단추·좁은 창 줄·폰 ⋮ 보기 설정 시트(이슈 #20317 작업 6) ─────────────────────────────

_PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
_needs_browser = pytest.mark.skipif(not (os.path.isdir(_PW) and shutil.which("node")), reason="Playwright·node 없음")

_LIVE = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const HTML = fs.readFileSync(process.argv[2], 'utf8'), out = {};
const b = await chromium.launch();
async function open(opts){
  const ctx = await b.newContext(opts);
  await ctx.route('**/*', (r) => new URL(r.request().url()).pathname === '/t'
    ? r.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: HTML }) : r.fulfill({ status: 404, body: '' }));
  const page = await ctx.newPage(); await page.goto('https://wd.test/t'); await page.waitForLoadState('load');
  return { ctx, page };
}
/* 머리에 안 보이는 단추와, ⋮ 메뉴에 켜진 그 단추의 줄 */
const gone = (page) => page.evaluate(() => { const no = (s) => { const e = document.querySelector('#sessionchat>.hd ' + s); return !!e && !e.getClientRects().length; };
  return [[['1', '.tk-win'], ['2', '.tk-tl'], ['4', '.tk-th']].filter((x) => no(x[1])).map((x) => x[0]),
          [...document.querySelectorAll('#tk-menu [data-fold]')].filter((x) => !x.hidden).map((x) => x.dataset.fold)]; });
const st = (page) => page.evaluate(() => { const p = document.querySelector('.vpop'), th = document.querySelector('#sessionchat .tk-th');
  const w = p && p.querySelector('.vpanel > .tk-win1');
  return { pop: !!p, tail: w ? getComputedStyle(w).display : null, label: th.getAttribute('aria-label'), expanded: th.getAttribute('aria-expanded'),
           fz: document.documentElement.style.getPropertyValue('--fz'), theme: document.documentElement.getAttribute('data-theme'),
           reset: document.querySelector('#sessionchat [data-fz=reset]').textContent, pill: document.querySelector('#sessionchat .tk-zind').textContent,
           own: document.getElementById('sessionchat').style.getPropertyValue('--fz'),
           body: getComputedStyle(document.querySelector('#sessionchat .sc-body')).getPropertyValue('--fs-body').trim() }; });
try {
  { const { ctx, page } = await open({ viewport: { width: 1280, height: 800 } });
    const d = out.desk = [];
    await page.click('#sessionchat .tk-th'); d.push(await st(page));
    await page.click('.vpop [data-vtheme="term-dark"]'); d.push(await st(page));
    await page.click('#sessionchat .tk-th'); d.push(await st(page));
    await page.click('#sessionchat [data-fz=up]'); d.push(await st(page));
    await ctx.close(); }
  { const { ctx, page } = await open({ viewport: { width: 800, height: 800 } });
    const n = out.narrow = {};
    await page.click('#sessionchat [data-fz=pop]');
    n.row = await page.$eval('#sessionchat .tk-thm', (e) => getComputedStyle(e).display);
    await page.click('#sessionchat .tk-thv'); n.open = await st(page);
    n.fzpop = await page.$eval('#sessionchat', (e) => e.classList.contains('fzpop'));
    await page.click('#sessionchat [data-fz=pop]'); n.again = await st(page);
    n.at = {};
    for (const w of [1023, 800]) { await page.setViewportSize({ width: w, height: 800 }); await page.waitForTimeout(200); n.at[w] = await gone(page); }
    await page.click('#sessionchat .tk-dmore'); await page.click('#tk-menu [data-th=menu]'); n.menu = await st(page);
    n.near = await page.evaluate(() => [document.getElementById('tk-menu').hidden, document.querySelector('.vpop').getBoundingClientRect().top >= document.querySelector('#sessionchat .tk-dmore').getBoundingClientRect().bottom]);
    await page.click('#sessionchat .tk-dmore');
    n.back = [(await st(page)).pop, await page.$eval('#tk-menu', (e) => e.hidden), await page.getAttribute('#sessionchat .tk-dmore', 'aria-expanded')];
    await page.click('#sessionchat .tk-dmore'); await page.setViewportSize({ width: 1280, height: 800 }); await page.waitForTimeout(200); n.wide = await gone(page);
    await ctx.close(); }
  { const { ctx, page } = await open({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
    const ph = out.phone = {};
    await page.evaluate(() => document.getElementById('sessionchat').tkMenu.openView(document.querySelector('#sessionchat [data-act=viewset]')));
    await page.waitForSelector('.sheet .tm-sh .vthl');
    ph.sheet = await page.$eval('.sheet .tm-sh', (s) => ({ lead: s.querySelector('.tm-lead').textContent, select: s.querySelectorAll('select').length,
      cols: getComputedStyle(s.querySelector('.vthl')).gridTemplateColumns.split(' ').length, radios: s.querySelectorAll('[role=radio][data-tm=th]').length }));
    await page.tap('.sheet [data-tm=th][data-v="term-paper"]');
    await page.waitForFunction(() => document.documentElement.getAttribute('data-theme') === 'term-paper');
    ph.checked = await page.$eval('.sheet [data-tm=th][aria-checked=true]', (e) => e.getAttribute('data-v'));
    ph.label = await page.getAttribute('#sessionchat .tk-th', 'aria-label');
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@_needs_browser
def test_talk_face_handles_drive_the_global_view_in_a_real_browser(monkeypatch, tmp_path):
    """실제 대화 면 페이지(셸 번들이 대화 면 인라인보다 늦게 실리는 차례 그대로) — 넓은 창 머리 단추가 판을 열고 다시 누름에 닫고,
    판에서 고른 테마·머리 [+] 가 문서 뿌리 값과 단추 이름을 바꾼다(대화 면 뿌리에는 `--fz` 를 걸지 않고 흐름이 뿌리 값을 물려받는다).
    1024 밑 창은 뜬 칸 아래 줄이 판을 백분율 단추에 붙여 열고 판 끝에 「새 창으로 열기」가 보인다. 폰 ⋮ 보기 설정 시트는 새 머리글과
    두 줄 격자 견본 열 개."""
    import config
    from helpers import inline_assets
    monkeypatch.setattr(config, "BASE_PATH", "")
    page = tmp_path / "talk.html"
    page.write_text(inline_assets(_page(monkeypatch, tmp_path)), encoding="utf-8")
    (tmp_path / "run.mjs").write_text(_LIVE.replace("__PW__", os.path.join(_PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(tmp_path / "run.mjs"), str(page)], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    r = json.loads(p.stdout.strip().splitlines()[-1])
    d = r["desk"]
    assert [x["pop"] for x in d] == [True, True, False, False] and [x["expanded"] for x in d[:3]] == ["true", "true", "false"]
    assert d[0]["tail"] == "none"                                    # 넓은 창은 머리 줄 새 창 단추가 있어 판 끝 항목을 숨긴다
    assert d[1]["theme"] == "term-dark" and d[1]["label"] == "보기 설정 — 100% · 터미널 어두움 (관제소 전체)"
    assert (d[3]["fz"], d[3]["reset"], d[3]["pill"], d[3]["own"], d[3]["body"]) == ("16px", "114%", "글자 114% · 모든 화면", "", "16px")
    assert d[3]["label"] == "보기 설정 — 114% · 터미널 어두움 (관제소 전체)"
    n = r["narrow"]
    assert n["row"] == "flex" and n["open"]["pop"] is True and n["open"]["tail"] == "flex" and n["fzpop"] is False
    assert n["again"]["pop"] is False
    # 이슈 #20502 — 좁은 꼴이 머리에서 감춘 단추는 ⋮ 메뉴 줄로 선다. 보기 설정 줄은 판을 ⋮ 아래에 열고, 그때 ⋮ 를 누르면 판 대신 메뉴다
    assert n["at"] == {"1023": [["1", "4"], ["1", "4"]], "800": [["1", "4"], ["1", "4"]]} and n["wide"] == [[], []]
    assert n["menu"]["pop"] is True and n["near"] == [True, True]
    assert n["back"] == [False, False, "true"]
    ph = r["phone"]
    assert ph["sheet"] == {"lead": "글자 크기와 테마는 관제소 모든 화면에, 줄 간격과 글꼴은 대화 화면에만 걸린다. 도구 줄 보기는 이 기기에만 남는다.",
                           "select": 0, "cols": 2, "radios": 10}
    assert ph["checked"] == "term-paper" and ph["label"] == "보기 설정 — 100% · 바랜 미색 밝음 (관제소 전체)"
