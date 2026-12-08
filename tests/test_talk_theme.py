"""대화 면 글꼴과 테마(이슈 #2295) — 머리 손잡이 마크업·선적용 한 줄·CSS 계약·팔레트 대비·글꼴 자산·`web/talkzoom.js` 테마 동작.

동작 시나리오는 `test_talk_zoom._ZOOM` 가짜 DOM 을 빌려 쓴다. 그 하네스의 머리 줄에는 테마 손잡이가 없어서, 스크립트가 뿌리를 찾는
순간(`document.getElementById`)에 단추와 세 항목을 머리 줄에 단다."""
import hashlib
import json
import pathlib
import re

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

def test_head_has_theme_button_and_ten_items_with_default_checked():
    html = talkview._theme_html()
    assert 'data-th="pop"' in html and 'aria-haspopup="menu"' in html and '>terminal</span>' in html
    for v, name in talkview.THEMES:
        assert f'data-th="{v}"' in html and f"<span>{name}</span>" in html
    assert len(talkview.THEMES) == 10 and all(v.startswith("term-") for v in TERMS)   # CSS 고르개 `[data-theme^=term]` 가 묶는다
    assert set(TERMS) == set(talkview.THEME_HL)
    assert html.count('aria-checked="true"') == 1 and 'data-th="default" aria-checked="true"' in html
    assert '>check</span>' in html


def test_boot_line_sits_right_after_root_and_before_head(monkeypatch, tmp_path):
    html = _page(monkeypatch, tmp_path)
    root = html.index('<div id="sessionchat"')
    boot = html.index("localStorage.getItem('talk:theme')")
    head = html.index('<header class="hd">')
    assert root < boot < head
    # 기본은 달지 않는다 — 터미널 값만 받는다
    line = html[boot:html.index("</script>", boot)]
    assert "[" + ",".join(f"'{t}'" for t in TERMS) + "]" in line and "'default'" not in line
    assert html.index('data-th="pop"') < html.index('data-fz="down"')          # 크기 칸 왼쪽


def test_theme_hl_rules_follow_the_shell_and_precede_talk_css(monkeypatch, tmp_path):
    html = _page(monkeypatch, tmp_path)
    shell_hl = html.index("@media (prefers-color-scheme: dark)")
    theme_hl = html.index(":where(.sc.talk[data-theme=term-dark]) .hl ")
    talk_css = html.index("/* ── 글꼴과 테마")
    assert shell_hl < theme_hl < talk_css


# ── CSS 계약 ──────────────────────────────────────────────────────────────────────────────────

def test_default_theme_font_fix_is_scoped_to_the_talk_face():
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    root = css.split("#sessionchat.talk{--talk-sans:")[1].split("}")[0]
    assert '"Noto Sans CJK KR"' in root and '"Malgun Gothic"' in root and "font-family:var(--talk-sans)" in root
    assert root.index('"Noto Sans KR"') < root.index('"Noto Sans CJK KR"') < root.index("sans-serif")
    assert ("#sessionchat.talk code,#sessionchat.talk kbd,#sessionchat.talk samp,#sessionchat.talk pre"
            "{font-family:var(--mono)}") in css
    # 셸 body 스택은 그대로다(관제소 전체는 판 밖)
    assert '"Apple SD Gothic Neo","Noto Sans KR",sans-serif;' in (WEB / "shell.css").read_text(encoding="utf-8")


def test_terminal_themes_override_tokens_and_use_one_mono():
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    term = css.split("#sessionchat.talk[data-theme^=term]{")[1].split("}")[0]
    assert "--mono:var(--term-mono)" in term and "font-family:var(--term-mono)" in term
    assert '--term-mono:"D2Coding Talk"' in css
    mine = css.split("#sessionchat.talk[data-theme^=term] .ln.mine>div{")[1].split("}")[0]
    assert "justify-self:stretch" in mine and "max-width:none" in mine
    assert 'content:"›"' in css
    # 넓은 창은 단추가 메뉴를 열고, 좁은 창은 단추를 숨기고 크기 뜬 칸과 함께 띄운다
    assert "#sessionchat.talk.thpop .tk-thm{display:flex}" in css
    narrow = css.split("@media (max-width:1023px),(max-width:1179px) and (pointer:coarse){")[-1].split("\n}")[0]
    assert "#sessionchat.talk .tk-th{display:none}" in narrow and "#sessionchat.talk.fzpop .tk-thm{display:flex" in narrow


def _palettes():
    """셸 CSS 의 터미널 팔레트 두 블록 — 이름 → (r,g,b). 섞은 값(`color-mix`)은 뺀다."""
    css = (WEB / "shell.css").read_text(encoding="utf-8")
    out = {}
    for t in TERMS:
        block = css.split(f"#sessionchat.talk[data-theme={t}]{{")[1].split("}")[0]
        out[t] = {k: _hex(v) for k, v in re.findall(r"--([\w-]+):(#[0-9a-fA-F]{3,6})\b", block)}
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
    for cls, body in re.findall(r":where\(\.sc\.talk\[data-theme=" + theme + r"\]\) \.hl \.([\w-]+)\{([^}]*)\}", css):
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
        assert sel.startswith(":where(.sc.talk[data-theme"), sel                 # 특이도는 `.hl .x` 와 같은 (0,2,0)
    dark = css.split(":where(.sc.talk[data-theme=term-dark]) .hl .nc{")[1].split("}")[0]
    assert "underline" not in dark


# ── 글꼴 자산 ─────────────────────────────────────────────────────────────────────────────────

def test_subset_fonts_are_served_small_and_cache_busted_by_md5():
    css = ui.TALK_CSS
    for name in ("d2coding.woff2", "d2coding-bold.woff2"):
        data = (ASSETS / name).read_bytes()
        assert data[:4] == b"wOF2" and len(data) < 400_000           # 힌팅 남긴 판 339·375KB
        assert name in console.ASSET_STATIC and console.ASSET_STATIC[name][0] == "font/woff2"
        v = hashlib.md5(data).hexdigest()[:10]
        assert f"url(/assets/{name}?v={v})" in css, f"{name} 를 바꿨으면 talk.css 의 ?v= 를 {v} 로"
        assert f"assets/{name}" in (HERE / "bin" / "deploy-console").read_text(encoding="utf-8")
    lic = (ASSETS / "LICENSE").read_text(encoding="utf-8")
    assert "SIL OPEN FONT LICENSE Version 1.1" in lic and "NAVER Corporation" in lic


def test_font_url_gets_the_base_path_prefix(monkeypatch, tmp_path):
    import config
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    html = _page(monkeypatch, tmp_path)
    assert "url(/watchdog/assets/d2coding.woff2?v=" in html and "url(/assets/d2coding" not in html


# ── 동작(node 가짜 DOM) ───────────────────────────────────────────────────────────────────────

_TH = _ZOOM + r"""
var _gid = fDoc.getElementById;
fDoc.getElementById = function(id){
  var r = _gid(id);
  if (r && !r.querySelector('.tk-th')) {
    mk('BUTTON', 'btn ghost tk-th', head, {'data-th': 'pop', 'aria-expanded': 'false'});
    var m = mk('DIV', 'tk-thm', head);
    ['default', 'term-dark', 'term-light'].forEach(function(v){ mk('BUTTON', 'btn', m, {'data-th': v, 'aria-checked': 'false'}); });
  }
  return r;
};
function th(v){ return root.querySelector('[data-th="' + v + '"]'); }
function checked(){ return ['default', 'term-dark', 'term-light'].filter(function(v){ return th(v).getAttribute('aria-checked') === 'true'; }); }
"""


def test_pick_sets_root_attr_store_check_and_closes_menu():
    r = _node(_TH + "boot({}); var a=[root.getAttribute('data-theme'), checked()];"
              " fire('click', th('pop')); a.push(root.cls.thpop === 1, th('pop').getAttribute('aria-expanded'));"
              " fire('click', th('term-dark')); a.push(root.getAttribute('data-theme'), store['talk:theme'], checked(),"
              " !root.cls.thpop, th('pop').getAttribute('aria-label'));"
              " fire('click', th('default')); a.push(root.getAttribute('data-theme'), store['talk:theme']);"
              " console.log(JSON.stringify(a));")
    assert r == [None, ["default"], True, "true", "term-dark", "term-dark", ["term-dark"], True, "대화 테마: 터미널 어두움",
                 None, "default"]


def test_stored_theme_is_applied_on_boot_and_bad_value_falls_back():
    for saved, want in (("term-light", "term-light"), ("neon", None), (None, None)):
        pre = f"store['talk:theme'] = {json.dumps(saved)};" if saved else ""
        r = _node(_TH + pre + "boot({}); console.log(JSON.stringify([root.getAttribute('data-theme'), checked()]));")
        assert r == [want, [want or "default"]]


def test_menu_closes_on_outside_press_and_escape_but_not_inside():
    r = _node(_TH + "boot({}); var a=[]; fire('click', th('pop')); fire('click', root.querySelector('.tk-thm'));"
              " a.push(root.cls.thpop === 1); fire('click', body); a.push(!root.cls.thpop);"
              " fire('click', th('pop')); key('Escape'); a.push(!root.cls.thpop, focused === th('pop'));"
              " console.log(JSON.stringify(a));")
    assert r == [True, True, True, True]


def test_narrow_pop_stays_open_when_a_theme_is_picked_inside_it():
    """좁은 창 — 크기 뜬 칸(`fzpop`)과 함께 뜬 테마 항목을 눌러도 뜬 칸은 닫히지 않는다(바깥 누름 판정에서 `.tk-thm` 은 안쪽)."""
    r = _node(_TH + "boot({}); click('pop'); fire('click', th('term-light'));"
              " console.log(JSON.stringify([root.cls.fzpop === 1, root.getAttribute('data-theme')]));")
    assert r == [True, "term-light"]


def test_js_theme_names_match_the_python_list():
    js = (WEB / "talkzoom.js").read_text(encoding="utf-8")
    got = dict(re.findall(r"'(default|term-[\w-]+)': '([^']+)'", js.split("var THEMES = {")[1].split("}")[0]))
    assert got == dict(talkview.THEMES)


def test_fonts_are_always_fetched_not_taken_from_the_device():
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    faces = re.findall(r"@font-face\{[^}]*\}", css)
    assert len(faces) == 2 and not any("local(" in f for f in faces)     # 결정 2295.3 — 기기 판 렌더가 번졌다



def test_terminal_control_border_keeps_3_to_1():
    """셸 `--control-border` 는 OS 값 둘뿐이라 터미널 바탕 몇에서 3:1 아래다 — 터미널 테마는 `--muted` 로 돌린다(WCAG 1.4.11)."""
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    term = css.split("#sessionchat.talk[data-theme^=term]{--mono:")[1].split("}")[0]
    assert "--control-border:var(--muted)" in term
    pal = _palettes()
    low = [(t, bg, round(_ratio(tok["muted"], tok[bg]), 2)) for t, tok in pal.items() for bg in ("bg", "surface-2")
           if _ratio(tok["muted"], tok[bg]) < 3]
    assert low == []


def test_reset_rule_covers_every_shell_token_so_unpainted_themes_do_not_leak():
    """풀기 규칙이 셸 `hl_css` 의 이름을 다 덮어야 녹색 인광·호박색(칠하지 않음)에 OS 셸 색이 새지 않는다."""
    import codeview
    css = talkview._theme_hl_css()
    reset = css.split(":where(.sc.talk[data-theme^=term]) .hl :is(")[1].split(")")[0].split(",")
    assert "color:inherit" in css.split(":where(.sc.talk[data-theme^=term]) .hl :is(")[1].split("}")[0]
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
    """팔레트마다 `--mine-pct` — 기본 밝음(`:root`)·기본 어두움(OS 다크 질의 안)·터미널 아홉. 없으면 None."""
    css = (WEB / "shell.css").read_text(encoding="utf-8")
    root = css.split(":root{", 1)[1].split("\n}", 1)[0]
    dark = css.split("@media (prefers-color-scheme:dark){", 1)[1].split("\n  }", 1)[0]

    def pick(blk):
        m = re.search(r"--mine-pct:\s*(\d+)%", blk)
        return int(m.group(1)) if m else None
    out = {"default-light": pick(root), "default-dark": pick(dark)}
    for t in TERMS:
        out[t] = pick(css.split(f"#sessionchat.talk[data-theme={t}]{{")[1].split("}")[0])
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
    bubble = rules["#sessionchat.talk .ln.mine>div"]
    assert "background:var(--mine-bg)" in bubble
    assert "inset 4px 0 0 var(--mine-edge)" in bubble and "inset 0 0 0 1px var(--mine-line)" in bubble
    assert "font-weight:600" in rules["#sessionchat.talk .ln.mine .who"]
    term = rules["#sessionchat.talk[data-theme^=term] .ln.mine>div"]
    assert "box-shadow:inset 4px 0 0 var(--mine-edge)" in term and "--mine-line" not in term
    assert "padding:4px 12px 4px 28px" in term
    assert 'content:"›"' in rules["#sessionchat.talk[data-theme^=term] .ln.mine>div::before"]
    # 작업 4 의 가리킴 테(outline)를 막지 않는다
    assert not [s for s, b in rules.items() if ".ln.mine" in s and "outline" in b]
