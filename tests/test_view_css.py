"""보기 설정 CSS 계약(이슈 #20317 판 1 작업 2) — 테마 열 벌을 문서 뿌리로, 밝음·어두움은 뿌리 `data-scheme` 하나로.

- 팔레트 아홉은 `:root[data-theme=term-X]{`, 기본 어두움은 `:root[data-scheme=dark]{`, 스크립트가 못 돈 문서의 폴백은
  `@media (prefers-color-scheme:dark){:root:not([data-scheme]){…}}` 로 같은 선언이다(Review Focus 1).
- 대비 값은 시안 `specs/2026-12-11-global-view-mockups/decisions.md` 8절(고친 뒤 11벌 × 15쌍)과 판단 17.
"""
import pathlib
import re

import codeview
import flow_view
import talkview
import ui
import view

ROOT = pathlib.Path(__file__).resolve().parent.parent
TERMS = tuple(v for v, _n in view.THEMES[1:])


def _src(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def _nocomment(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _block(css, head):
    """`head`(여는 `{` 까지 든 글자) 바로 뒤 본문 — 안에 중괄호가 없는 덩이. `:root{` 는 셸 첫 덩이(밝음 토큰)다 — 뒤의 `:root{`
    는 틀 폭 같은 다른 덩이라 첫 것만 잰다. 그 밖의 머리는 하나뿐이어야 한다."""
    assert head == ":root{" or css.count(head) == 1, (head, css.count(head))
    return css.split(head, 1)[1].split("}", 1)[0]


def _decls(css, head):
    body = _block(_nocomment(css), head)
    return {k.strip(): v.strip() for k, v in re.findall(r"([\w-]+)\s*:\s*([^;]+)", body)}


# ── OS 질의 ──────────────────────────────────────────────────────────────────────────────────

# 폴백 한 덩이만 남는 파일 — 셸 CSS 는 셸 토큰, 나머지 셋은 `data-scheme` 을 달지 않는 독립 문서(판단 22)에도 실린다:
# 결정 그림 조각은 결과 리포트(`diff-report` 가 API 로 받아 싣는다), 화면 마킹 뜬 판과 닿은 절 칠은 `/docs` 묶음의 독립 html
# (`docs_page.adapt_html`). 그 셋도 OS 질의는 `:root:not([data-scheme])` 폴백으로만 쓴다 — 고른 테마와 싸우지 않는다.
# 코드 칠하기(`codeview.hl_css`)도 스크립트가 못 돈 셸 창의 「기본」 + OS 어두움을 위해 같은 폴백을 둔다(`_HL_DARK_FB`).
FALLBACK_ONLY = {"web/shell.css": 1, "web/mark_float.css": 1, "docs_page.py": 1, "decision_graph.py": 1, "codeview.py": 1,
                 "web/dashboard.css": 1}


def test_no_os_query_left():
    for f in ("web/shell.css", "web/talk.css", "web/dashboard.css", "web/mark_float.css", "livediff.py", "codeview.py",
              "docs_page.py", "decision_graph.py", "web/bake.js", "ui.py", "desk.py", "stageshell.py"):
        src = _src(f)
        n = src.count("prefers-color-scheme")
        assert n == FALLBACK_ONLY.get(f, 0), (f, n)
        for m in re.finditer(r"prefers-color-scheme", src):
            after = re.sub(r"\s+", "", src[m.end():m.end() + 80])
            ok = after.startswith(":dark){:root:not([data-scheme])") or (
                f == "codeview.py" and after.startswith(':dark){\\n"+dark(_HL_DARK_FB)'))
            assert ok, (f, src[m.start():m.end() + 80])


def test_fallback_equals_dark_block():
    css = ui.CSS
    dark = _decls(css, ":root[data-scheme=dark]{")
    assert dark == _decls(css, ":root:not([data-scheme]){")
    assert dark["color-scheme"] == "dark" and dark["--bg"] == "#0f1216" and dark["--ok-ink"] == "#08121f"
    assert _decls(css, ":root[data-scheme=light]{") == {"color-scheme": "light"}
    # 폴백은 OS 어두움 질의 안에 있다
    fb = _nocomment(css).index(":root:not([data-scheme]){")
    assert _nocomment(css).rindex("@media (prefers-color-scheme:dark){", 0, fb) > fb - 80


def test_dashboard_fallback_equals_dark_branches():
    """대시보드 차트 파생·고른 행 바탕의 어두움 갈래도 스크립트 없는 창(뿌리 `data-scheme` 없음)엔 OS 질의 폴백이 같은 값을 건다
    (셸 CSS 와 같은 꼴)."""
    css = _src("web/dashboard.css")
    assert _decls(css, ":root[data-scheme=dark]{") == _decls(css, ":root:not([data-scheme]){")
    assert _decls(css, ":root[data-scheme=dark] .db{") == _decls(css, ":root:not([data-scheme]) .db{")
    fb = _nocomment(css).index(":root:not([data-scheme]){")
    assert _nocomment(css).rindex("@media (prefers-color-scheme:dark){", 0, fb) > fb - 80


def test_component_dark_branches_follow_the_root_scheme():
    """다른 화면 CSS 의 어두움 갈래는 `:root[data-scheme=dark] <선택자>` 로 쓴다."""
    assert ":root[data-scheme=dark] .tli>.ic>span.okf" not in ui.CSS          # 완료 동그라미는 토큰 하나로 걷었다
    dash = _nocomment(ui.DASHBOARD_CSS)
    assert ":root[data-scheme=dark]{" in dash and ":root[data-scheme=dark] .db{" in dash
    mark = _nocomment(ui.MARK_FLOAT_CSS)
    assert ":root[data-scheme=dark] .markui,:root[data-scheme=dark] .markfloat{" in mark.replace("\n", "").replace("  ", "")
    assert ":root[data-scheme=dark]" in codeview.hl_css()
    import decision_graph
    import docs_page
    assert ":root[data-scheme=dark]{" in decision_graph.CSS
    assert ":root[data-scheme=dark]{--dm-mark:" in docs_page._arrive_style()


def test_bake_reads_the_root_scheme():
    js = _src("web/bake.js")
    assert "H.getAttribute('data-scheme')" in js and "matchMedia" not in js.split("color-scheme:'", 1)[1][:300]


def test_livediff_counts_use_diff_tokens():
    import livediff
    css = _nocomment(livediff.CSS)
    assert ".lvnum .a{color:var(--add-fg)}" in css and ".lvnum .d{color:var(--del-fg)}" in css
    assert "#137333" not in css and "#7ee787" not in css


# ── 팔레트 ───────────────────────────────────────────────────────────────────────────────────

def test_palettes_on_root():
    for t in TERMS:
        assert f":root[data-theme={t}]{{" in ui.CSS
        assert f"#sessionchat.talk[data-theme={t}]" not in ui.CSS
    assert "#sessionchat.talk[data-theme" not in ui.CSS + ui.TALK_CSS


def _raw(head):
    return _decls(ui.CSS, head)


def test_contrast_fixes():      # decisions 8절·판단 17 값 그대로
    p = {t: _raw(f":root[data-theme={t}]{{") for t in TERMS}
    assert p["term-amber"]["--mark-bg"] == "#554e29"
    for t in ("term-phosphor", "term-amber"):
        assert (p[t]["--del-bg"], p[t]["--del-fg"]) == ("var(--danger-bg)", "var(--danger)"), t
    for t in TERMS:
        assert p[t]["--ok-ink"] in ("var(--accent-ink)", p[t]["--accent-ink"]), t
        assert p[t]["--control-border"] == "var(--muted)", t
    light = _decls(ui.CSS, ":root{")
    assert light["--ok-ink"] == "#ffffff"


# 쌍(앞 글자·뒤 바탕)과 기준 — decisions 8절 열 차례 그대로
PAIRS = (("text", "bg"), ("muted", "surface-2"), ("accent", "surface"), ("accent-ink", "accent"), ("text", "danger-bg"),
         ("danger", "danger-bg"), ("warn", "warn-bg"), ("ok", "ok-bg"), ("text", "sel-bg"), ("text", "mark-bg"),
         ("add-fg", "add-bg"), ("del-fg", "del-bg"), ("ok-ink", "ok"), ("control-border", "surface"), ("bar", "surface"))
NON_TEXT = {"control-border", "bar"}


def _rgb(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _lum(c):
    lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _ratio(a, b):
    x, y = _lum(a), _lum(b)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


def _resolve(tok, name, depth=0):
    """토큰 값 → (r,g,b). `var(--x)` 와 `color-mix(in srgb, var(--a) N%, var(--b))` 를 푼다(성분별 섞음 — CSS srgb 와 같은 셈)."""
    assert depth < 10, name
    v = tok[name].strip()
    if v.startswith("#"):
        return _rgb(v)
    m = re.fullmatch(r"var\(--([\w-]+)\)", v)
    if m:
        return _resolve(tok, m.group(1), depth + 1)
    m = re.fullmatch(r"color-mix\(in srgb,\s*var\(--([\w-]+)\)\s+(\d+)%,\s*var\(--([\w-]+)\)\)", v)
    assert m, (name, v)
    p = int(m.group(2)) / 100
    a, b = _resolve(tok, m.group(1), depth + 1), _resolve(tok, m.group(3), depth + 1)
    return tuple(x * p + y * (1 - p) for x, y in zip(a, b))


def _palette_tokens():
    """11벌 — 기본(밝음 `:root`), 기본 어두움(`:root` + 어두움 덩이), 터미널 아홉(그 scheme 의 기본 위에 팔레트 덩이)."""
    light = {k[2:]: v for k, v in _decls(ui.CSS, ":root{").items() if k.startswith("--")}
    dark = dict(light, **{k[2:]: v for k, v in _decls(ui.CSS, ":root[data-scheme=dark]{").items() if k.startswith("--")})
    out = {"default": light, "default-dark": dark}
    for t in TERMS:
        base = light if t in view.LIGHT else dark
        out[t] = dict(base, **{k[2:]: v for k, v in _decls(ui.CSS, f":root[data-theme={t}]{{").items() if k.startswith("--")})
    return out


def test_pairs_after_all_pass():
    bad = []
    for name, tok in _palette_tokens().items():
        for fg, bg in PAIRS:
            q = _ratio(_resolve(tok, fg), _resolve(tok, bg))
            need = 3.0 if fg in NON_TEXT else 4.5
            if q < need:
                bad.append((name, f"{fg}/{bg}", round(q, 2)))
    assert bad == []


def _rules(css):
    return re.findall(r"([^{}]+)\{([^{}]*)\}", _nocomment(css))


def test_sel_bg_text_not_accent():
    """`--sel-bg` 바탕 위 글자가 `--accent` 인 규칙 0 — 고른 칸 글자는 `--text`(판단 17, 기본 어두움 4.24·청록 4.29·회청 4.30)."""
    hit = [sel.strip() for css in (ui.CSS, ui.TALK_CSS) for sel, body in _rules(css)
           if "var(--sel-bg)" in body and re.search(r"(?<![-\w])color:\s*var\(--accent\)", body)]
    assert hit == []
    for sel in (".topsend.on", ".dpeek", ".fabmain"):
        bodies = [b for s, b in _rules(ui.CSS) if s.strip() == sel]
        assert any("background:var(--sel-bg)" in b and "color:var(--text)" in b for b in bodies), sel
    talk = dict((s.strip(), b) for s, b in _rules(ui.TALK_CSS))
    assert "color:var(--text)" in talk["#sessionchat.talk:not(.tk-dedit) .tk-dt[aria-checked=true]>.msr"]


def test_okf_uses_ok_ink():
    css = _nocomment(ui.CSS)
    okf = [b for s, b in _rules(css) if "span.okf" in s]
    assert okf and all("#fff" not in b and "#08121f" not in b for b in okf)
    assert any("color:var(--ok-ink)" in b and "background:var(--ok)" in b for b in okf)


def test_term_font_global():
    shell, talk = _nocomment(ui.CSS), _nocomment(ui.TALK_CSS)
    faces = re.findall(r"@font-face\{[^}]*\}", shell)
    d2 = [f for f in faces if '"D2Coding Talk"' in f]
    assert len(d2) == 2 and any("font-weight:400" in f for f in d2) and any("font-weight:700" in f for f in d2)
    assert "D2Coding Talk" not in "".join(re.findall(r"@font-face\{[^}]*\}", talk))
    term = _block(shell, ":root[data-theme^=term]{")
    assert "font-family:var(--term-mono)" in term and "--mono:var(--term-mono)" in term
    assert '--term-mono:"D2Coding Talk"' in term
    # 셸 body 와 `.sc` 가 제 글꼴·`--mono` 를 다시 정하므로 그 둘도 터미널이면 고정폭이다
    body = _block(shell, ":root[data-theme^=term] body,:root[data-theme^=term] .sc{")
    assert "font-family:var(--term-mono)" in body and "--mono:var(--term-mono)" in body


def test_hl_follows_root_theme():
    css = talkview._theme_hl_css()
    sels = re.findall(r"^([^{]+)\{", css.removeprefix("<style>"), flags=re.M)
    assert sels and all(s.startswith(":where(:root[data-theme") for s in sels), sels[:3]
    hl = codeview.hl_css()
    dark = re.findall(r"^([^{]+)\{", hl.removeprefix("<style>"), flags=re.M)
    native = [s for s in dark if "data-scheme=dark" in s]
    assert native and all(s.startswith(":where(:root[data-scheme=dark]:not([data-theme^=term])) .hl") for s in native)
    # 어두움 갈래가 터미널 뿌리에서 안 먹는다 — 그 고르개는 `:not([data-theme^=term])` 를 단다(위에서 잰다)
    assert hl.count("prefers-color-scheme") == 1


def test_hl_fallback_equals_the_scheme_branch():
    """스크립트가 못 돈 창(뿌리 `data-scheme` 없음) + OS 어두움 — 폴백 갈래가 뿌리 갈래와 접두만 다른 같은 규칙이다."""
    hl = codeview.hl_css()
    if not hl:
        return
    head = "@media (prefers-color-scheme:dark){\n"
    body, fb = hl.removeprefix("<style>").removesuffix("</style>").split(head)
    assert fb.endswith("}")
    fb = fb[:-1]
    scheme = body[body.index(codeview._HL_DARK):].rstrip("\n")
    assert fb.replace(codeview._HL_DARK_FB, "") == scheme.replace(codeview._HL_DARK, "")
    assert codeview._HL_DARK_FB == ":where(:root:not([data-scheme])) " and fb.count(codeview._HL_DARK_FB) > 30


def test_theme_hl_loads_with_the_code_viewer():
    """테마 칠하기는 `hl_css` 를 싣는 자리(코드 뷰어 `_code_block`)에도 함께 선다 — `/code` 가 고른 테마 색을 쓴다(판단 21)."""
    out = codeview._code_block(['<div class="l" id="L1"><span class="ln">1</span>x</div>'], "hl")
    if not codeview.hl_css():
        return
    assert out.index(codeview.hl_css()) < out.index(talkview._theme_hl_css())


def test_unseen_report_link():
    html = flow_view.unseen_mark({"unseen": [3]})
    assert 'class="wf-unseen"' in html and ">description</span>" in html
    body = dict((s.strip(), b) for s, b in _rules(ui.CSS))[".wf-unseen"]
    assert "color:var(--accent)" in body and "text-decoration:underline" in body


def test_line_number_gutter_on_surface_2():
    """줄 번호 칸 바탕은 `--surface-2`(판단 17) — 코드·diff 보기(`.code .ln`)와 대화 면 diff 줄(`pre.rows>.dl>.gn`). 그 위 흐린 글자는
    11벌 모두 4.5 이상(`muted/surface-2` 쌍, decisions 14절 「diff 줄 번호」 줄)."""
    shell = {s.strip(): b for s, b in _rules(ui.CSS)}
    talk = {s.strip(): b for s, b in _rules(ui.TALK_CSS)}
    for body in (shell[".code .ln"], talk["#sessionchat.talk pre.rows>.dl>.gn"]):
        assert "background:var(--surface-2)" in body and "color:var(--muted)" in body
    for name, tok in _palette_tokens().items():
        assert _ratio(_resolve(tok, "muted"), _resolve(tok, "surface-2")) >= 4.5, name


# ── 터미널 고정폭이 관제소 전체에 닿는가(판단 18) ─────────────────────────────────────────────────

def _font_sources():
    """제 글꼴을 박을 수 있는 셸·플러그인 CSS — `web/*.css`(독립 문서 몫 `mark_float.css` 는 뺀다), 플러그인 `web/*.css`, 셸 화면에
    실리는 파이썬 CSS(livediff·결정 그림)."""
    import decision_graph
    import livediff
    out = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
           for p in sorted((ROOT / "web").glob("*.css")) + sorted(ROOT.glob("plugins/*/web/*.css"))
           if p.name != "mark_float.css"}
    out["livediff.CSS"] = livediff.CSS
    out["decision_graph.CSS"] = decision_graph.CSS
    return out


TERM = ":root[data-theme^=term]"


def _term_cover(sources):
    """터미널 덮개가 덮는 고르개 → 덮는 선언(`font-family`·`--이름`) 모음."""
    cover = {}
    for css in sources.values():
        for sel, body in _rules(css):
            for one in re.split(r",(?![^(]*\))", sel.strip()):
                one = re.sub(r"\s+", " ", one.strip())
                if not one.startswith(TERM):
                    continue
                rest = one[len(TERM):].strip()
                inner = re.fullmatch(r":is\((.*)\)", rest, re.S)
                for target in (re.split(r",", inner.group(1)) if inner else [rest or ":root"]):
                    got = cover.setdefault(re.sub(r"\s+", " ", target.strip()), set())
                    got.update(k for k, v in re.findall(r"(font-family|--[\w-]+)\s*:\s*([^;]+)", body)
                               if v.strip() == "var(--term-mono)")
    return cover


def test_every_hard_coded_font_follows_the_terminal_mono():
    srcs = _font_sources()
    cover = _term_cover(srcs)
    loose = []
    for f, css in srcs.items():
        for sel, body in _rules(css):
            if "font-face" in sel or sel.strip().startswith(TERM):
                continue
            want = set()
            for prop, val in re.findall(r"(?<![-\w])(font-family|font|--[\w-]*(?:mono|sans)[\w-]*)\s*:\s*([^;]+)", body):
                v = val.strip()
                if "Material Symbols" in v or v.startswith("var(") or v in ("inherit", "initial", "unset"):
                    continue
                fam = re.sub(r"^.*?(\d[\w.%]*(/[\w.%()-]+)?\s+)(?=[A-Za-z\"'])", "", v) if prop == "font" else v
                if prop == "font" and (not re.search(r"[A-Za-z\"']{3,}", fam) or re.search(r"var\(", fam)):
                    continue
                want.add("font-family" if prop in ("font-family", "font") else prop)
            if not want:
                continue
            for one in re.split(r",(?![^(]*\))", sel.strip()):
                one = re.sub(r"\s+", " ", one.strip())
                have = cover.get(one, set()) | (cover.get(":root", set()) if one == ":root" else set())
                # 고른 대화 글꼴(이슈 #20662)은 `--talk-sans` 만 갈고 `font-family` 를 안 만진다 — 터미널은 대화 면의 `font-family` 를 덮어 이긴다
                base = re.sub(r"^:root\[data-talk-font=\w+\] ", "", one)
                have = have | (cover.get(base, set()) if want == {"--talk-sans"} else set())
                if not (want <= have or ("font-family" in have and want - {"font-family"} <= {"--talk-sans"})):
                    loose.append((f, one, sorted(want - have)))
    assert loose == []
