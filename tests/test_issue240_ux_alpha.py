"""이슈 #240 E3 UX 감사 구현 그물 — α 묶음(E3-4·5·6·7·9·10·11·12·16).

감사 표(docs/ux-audit-2026-09.md)의 행이 계약이다. 여기서 재는 것은 렌더
문자열·라우트·스타일시트 규칙이고, 실제 픽셀(44px·16px)은 폰 390 캡처 증적
(evidence/2026-09-02-ux-sweep/after/)이 잰다 — pytest 는 브라우저가 아니다."""
import os
import json
import re
import shutil
import sqlite3
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import console            # noqa: E402
import issue_file         # noqa: E402
import issue_file_view         # noqa: E402
import issue_report       # noqa: E402
import issue_report_view       # noqa: E402
import project_file       # noqa: E402
import tracker            # noqa: E402
import ui                 # noqa: E402
from helpers import inline_assets, module_sources  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(issue_report, "REPORTS_DIR", str(tmp_path / "reports"))
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _block(css, head):
    """`head{` 로 시작하는 @media 블록 본문 — 중괄호 깊이로 끝을 찾는다."""
    i = css.index(head)
    j = css.index("{", i) + 1
    depth = 1
    k = j
    while depth:
        depth += {"{": 1, "}": -1}.get(css[k], 0)
        k += 1
    return css[j:k - 1]


# ── E3-4 데스크톱 레일 메뉴 레벨 구분 ───────────────────────────────────────

def test_e3_4_rail_distinguishes_group_heads_from_children():
    """1180px+ 레일 블록 **안**에서만: 그룹 머리(.dsect)는 굵게·상단 구분선,
    하위(a.ditem.sub)는 12px 들여쓰기·가는 글자. 폰 드로어 규칙은 손대지 않는다."""
    rail = _block(ui.CSS, "@media (min-width:1180px){")
    dsect = re.search(r"\.dsect\{([^}]*)\}", rail).group(1)
    assert "font-weight:750" in dsect and "border-top:1px solid" in dsect
    sub = re.search(r"a\.ditem\.sub\{([^}]*)\}", rail).group(1)
    assert "margin-left:12px" in sub and "font-weight:400" in sub
    # 폰 드로어 원 규칙(13px 가이드 선)은 그대로 — 레일 밖에서 바뀌면 폰이 흔들린다
    assert "a.ditem.sub{margin-left:13px;padding:8px;font-size:calc(13.5px * var(--uz, 1));" in ui.CSS


def test_e3_4_drawer_html_has_group_heads_and_sub_items():
    html = ui.drawer("/issues")
    assert html.count('class="dsect"') >= len(ui.SUBNAV)
    assert 'class="ditem sub on" href="/issues"' in html


# ── E3-5 리포트 열람 복귀 바 ───────────────────────────────────────────────

def test_e3_5_view_bar_names_issue_round_and_way_back(conn):
    iid = tracker.create(conn, "설정 <레지스트리>", size="M")
    rid = issue_report.save(conn, iid, "2회차 & 결과", b"<html><body>R</body></html>")
    out = issue_report_view.with_view_bar(conn, iid, rid,
                                     issue_report.read(conn, iid, rid))
    text = out.decode("utf-8")
    assert f"#{iid} 설정 &lt;레지스트리&gt;" in text
    assert "2회차 &amp; 결과" in text
    assert f'href="/issues/{iid}"' in text and "관제소 이슈로" in text
    # 바는 <body> 바로 뒤 — doctype 앞이면 quirks 모드로 리포트 CSS 가 달라진다
    assert text.index("<body>") < text.index("data-issue-bar") < text.index("R</body>")


def test_view_bar_has_no_second_back_button_inside_the_phone_shell():
    """폰 껍데기의 칸 안에서 연 리포트(이슈 #20682) — 껍데기 머리에 뒤로 단추가 있어 바의 것은 뺀다. 칸 밖(새 창·주소로 연 것)에서는 그대로다."""
    assert "data-stage-back" in issue_report_view.view_bar(7, "이슈", "회차")
    ui.set_stage_slot(True)
    try:
        bar = issue_report_view.view_bar(7, "이슈", "회차")
    finally:
        ui.set_stage_slot(False)
    assert "data-stage-back aria-label" not in bar and "관제소 이슈로" in bar


def test_e3_5_bar_is_inline_style_only_and_leaves_stored_bytes_intact(conn):
    """CSP `default-src 'none'; style-src 'unsafe-inline'` 안에서 살아야 한다 —
    class·script·img 없이 style 속성만. 바를 빼면 저장본과 바이트 동일."""
    iid = tracker.create(conn, "이슈", size="M")
    body = b"<!doctype html><html><head><style>b{}</style></head><body class=\"r\">X</body></html>"
    rid = issue_report.save(conn, iid, "회차", body)
    stored = open(issue_report.path_for(iid, rid), "rb").read()
    assert stored == body
    out = issue_report_view.with_view_bar(conn, iid, rid, stored)
    bar = issue_report_view.view_bar(iid, "이슈", "회차").encode("utf-8")
    assert out.replace(bar, b"", 1) == stored
    # 폰 뒤로 단추(이슈 #20200)는 스크립트가 집는 class(stg-back·stg-bl)를 단다 — 그 밖의 class 는 여전히 없다
    plain = re.sub(r'class="stg-(?:back|bl)"', "", bar.decode())
    assert "<script" not in plain and 'class="' not in plain
    assert bar.decode().count("<") == bar.decode().count(">")


def test_e3_5_route_injects_bar_on_view_but_not_download():
    """라우트 배선 — 순수 함수만 재면 배선이 죽어도 초록이다(test_issue_report
    의 _report_get_block 과 같은 기법). 열람은 with_view_bar 를 타고, 그 조건에
    dl 판정이 들어 있어야 `?dl=1` 파일이 저장본 그대로다."""
    src = open(os.path.join(ROOT, "console.py"), encoding="utf-8").read()
    blk = src.split('elif u.path.startswith("/issues/") and "/report/" in u.path:', 1)[1]
    blk = blk.split("\n            elif ", 1)[0]
    blk = "\n".join(l for l in blk.splitlines() if not l.lstrip().startswith("#"))
    assert "issue_report_view.with_view_bar(" in blk
    assert "not want_dl" in blk
    assert 'want_dl = (q.get("dl") or [""])[0] == "1"' in blk


def test_e3_5_bar_prepends_when_no_body_tag():
    assert issue_report_view.inject_bar(b"plain", "B") == b"Bplain"


# ── E3-6 최근 화면 칩 ─────────────────────────────────────────────────────

def test_e3_6_recent_chips_js_is_shipped_after_toast_cleanup():
    html = inline_assets(ui.page("이슈", "<p>x</p>", active="/issues"))
    assert "wd.recent" in html and "localStorage" in html
    # ?added= 를 지운 URL 을 기록해야 되돌아갔을 때 토스트가 다시 안 뜬다
    assert html.index("added=") < html.index("wd.recent")


def test_e3_6_recent_js_is_defensive_and_server_renders_nothing():
    js = ui.RECENT_JS
    assert js.count("try{") >= 2 and "catch(e)" in js        # 읽기·쓰기 둘 다 방어
    assert "Array.isArray(list)" in js                        # 손상 JSON 방어
    assert "x.p!==here" in js                                 # 현재 화면은 뺀다
    assert "SHOW=2" in js
    # 서버 렌더에는 칩이 없다 — 저장소가 없으면 미렌더가 계약이다
    assert 'class="recents"' not in ui.page("t", "b")
    assert ".recents{" in ui.CSS and ".rchip{" in ui.CSS


def test_recent_line_follows_a_screen_that_moves_without_loading():
    """「이슈 둘레」는 문서를 안 바꾸고 가운데를 옮긴다(이슈 #20806) — 옮길 때마다 제 줄 하나를 고쳐 적고, 줄은 늘지 않는다."""
    js = """var window = globalThis, store = {'wd.recent': JSON.stringify([{p: '/merge', t: '머지 큐'}])};
globalThis.localStorage = {getItem: k => store[k] || null, setItem(k, v) { store[k] = v; }};
globalThis.location = {href: 'https://h/issues/12/around', pathname: '/issues/12/around', search: ''};
globalThis.document = {querySelector: () => ({getAttribute: () => null, querySelector: () => ({textContent: '#12 둘레'}), appendChild() {}}),
  createElement: () => ({appendChild() {}, style: {}, getBoundingClientRect: () => ({})})};
""" + str(ui.RECENT_JS) + """
for (const id of [20, 31]) { location.pathname = '/issues/' + id + '/around'; window.wdRecentMoved('#' + id + ' 둘레'); }
console.log(store['wd.recent']);"""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == [{"p": "/issues/31/around", "t": "#31 둘레"}, {"p": "/merge", "t": "머지 큐"}]


def test_e3_6_recent_chip_name_can_be_declared_by_the_screen():
    """h1 만 보면 **한 화면의 여러 상태가 전부 같은 이름**의 칩이 된다 — /code 는 h1 이
    고정 "코드" 라 `?q=get&w=1` 과 `?q=public` 이 둘 다 "코드" 였다(이슈 #390 보정 2).
    이름은 화면이 대고(`ui.page(recent=...)`), 안 대면 종전대로 h1 로 떨어진다."""
    js = ui.RECENT_JS
    assert "getAttribute('data-recent')" in js
    assert "h1?h1.textContent:''" in js                    # 폴백이 살아 있다
    # 안 쓰는 화면의 `.top` 은 글자 하나까지 종전과 같다(속성이 안 붙는다 —
    # `data-recent` 라는 낱말 자체는 RECENT_JS 본문에 늘 있으니 태그로 잰다)
    assert '<div class="top">' in ui.page("이슈", "<p>x</p>", active="/issues")
    assert '<div class="top" data-recent="코드 · get">' in ui.page("코드", "b", recent="코드 · get")
    # 이름도 escape 한다 — 질의는 사용자가 친 값이다
    assert 'data-recent="코드 · &lt;b&gt;"' in ui.page("코드", "b", recent="코드 · <b>")


def test_e3_6_recent_js_strips_chrome_param_before_recording():
    """패널(iframe) 안 방문이 최근 화면 기록에 `chrome=0` 으로 남지 않는다 — 최종 리뷰
    Important 2. 패널과 최상위 관제소가 localStorage `wd.recent` 를 공유해, 패널 안에서
    적은 `chrome=0` 이 최상위 최근 화면 칩에 그대로 노출되면 눌렀을 때 드로어·하단 탭·
    FAB 없는 화면으로 떨어진다."""
    js = ui.RECENT_JS
    assert "u.searchParams.delete('chrome')" in js
    assert "here=location.pathname+location.search" not in js


# ── E3-7 홈 타일 순서 == SUBNAV 순서 ─────────────────────────────────────

def test_e3_7_screen_tiles_order_equals_nav_subnav_order():
    html = console.screen_tiles()
    hrefs = re.findall(r'<a class="chip" href="([^"]+)"', html)
    expected = []
    for gpath, glabel, _ic in ui.NAV:
        # 타일 모집단은 SUBNAV 가 아니라 드로어와 같은 목록이다(이슈 #412) —
        # DRAWER_EXTRA 화면이 여기만 빠지면 모집단이 갈린다.
        expected += [p for p, _l, _i in (ui.drawer_items(gpath, glabel, _ic)
                                         or ((gpath, glabel, _ic),))]
    assert hrefs == expected
    assert len(hrefs) == len(set(hrefs))          # 한 경로가 두 번 서지 않는다


def test_e3_7_screen_tiles_follow_subnav_when_it_changes(monkeypatch):
    """SUBNAV 를 바꾸면 타일이 따라온다 — 별도 목록이 없다는 증거."""
    monkeypatch.setattr(ui, "SUBNAV",
                        {"/issues": (("/issues", "이슈", "label"),
                                     ("/zzz", "새 화면", "label"))})
    hrefs = re.findall(r'<a class="chip" href="([^"]+)"', console.screen_tiles())
    assert hrefs[:2] == ["/issues", "/zzz"]          # 「지금」(`/`)은 메뉴에서 빠졌다(#20145 판 2) — 첫 묶음은 이슈


# ── E3-9 제목은 글자, 링크는 짧은 토큰 ───────────────────────────────────────

def _anchor_texts(html):
    """<a> 안의 사람 글자 — MSR 아이콘 ligature(span.msr)는 글자가 아니라 뺀다."""
    return [re.sub(r"<[^>]+>", "", re.sub(r'<span class="msr[^"]*"[^>]*>[^<]*</span>', "", t)).strip()
            for t in re.findall(r"<a [^>]*>(.*?)</a>", html, re.S)]


def test_e3_9_report_card_title_is_text_links_are_tokens(conn):
    iid = tracker.create(conn, "이슈", size="M")
    title = "아주 긴 리포트 제목 — 설정 레지스트리 C1~C7 결과"
    issue_report.save(conn, iid, title, b"x")
    html = issue_report_view.render_card("T", iid, tracker.reports_for(conn, iid))
    assert title in html
    for t in _anchor_texts(html):
        assert title not in t, t
        assert len(t) <= 12, t          # 열기·내려받기 같은 짧은 토큰만
    assert "열기" in _anchor_texts(html) and any("내려받기" in t for t in _anchor_texts(html))


def test_e3_9_file_cards_title_is_text(conn):
    row = {"id": 1, "name": "첨부 파일 이름이 길다 — 설계서 v3 최종본.pdf",
           "bytes": 2048, "created": "2026-09-02T10:00:00+09:00"}
    html = project_file.render_card("T", "pj", [row])
    assert row["name"] in html
    for t in _anchor_texts(html):
        assert row["name"] not in t, t
    # 이슈 상세 첨부 칸은 예외다 — 이름이 곧 내려받기 링크다(이슈 #20621 결정 11)
    assert any(row["name"] in t for t in _anchor_texts(issue_file_view.render_card("T", 1, [row])))


# ── E3-10 입력 글자 16px — 무효 shorthand 금지 ───────────────────────────────

def test_e3_10_no_font_shorthand_with_inherit_and_inputs_get_16px():
    """`font:16px/1.4 inherit` 는 shorthand 에 inherit 를 섞은 무효 선언이라
    통째로 버려진다(전 화면 입력이 13.33px 였다). 낱개 속성이어야 한다."""
    css = re.sub(r"/\*.*?\*/", "", ui.CSS, flags=re.S)      # 주석의 예시는 제외
    assert re.search(r"font:[^;{}]*\binherit\b", css) is None
    rule = re.search(r"textarea,input\[type=text\][^{]*\{([^}]*)\}", ui.CSS, re.S).group(1)
    assert "font-size:max(16px, calc(16px * var(--uz, 1)))" in rule and "line-height:1.4" in rule
    assert "font-family:inherit" in rule
    for t in ("search", "number", "date", "time"):
        assert f"input[type={t}]" in ui.CSS
    btn = re.search(r"\nbutton\{([^}]*)\}", ui.CSS).group(1)
    assert "font-size:calc(16px * var(--uz, 1))" in btn


# 선언 자리(`{`·`;`·style 속성 따옴표 뒤)의 `font:` 가 inherit 를 **다른 값과 섞은** 꼴.
# `font:inherit` 한 낱말은 CSS 전역 키워드라 유효하다 — 그건 잡지 않는다.
_FONT_MIXED_INHERIT = re.compile(
    r"[{;\"']\s*font\s*:\s*(?!inherit\s*(?:!important\s*)?(?:[;}\"']|$))[^;{}\"'<>]*\binherit\b")
# 알려진 예외는 없다 — meetings.py 인코딩 select 의 인라인 style 은 #760 G5-9
# handoff 로 걷어 공통 select 규칙에 맡겼다. 새로 생기면 여기 담지 말고 그 자리를 고쳐라(아래 끝 단언이
# 낡은 항목도 잡는다).
_KNOWN_FONT_INHERIT = set()


def _module_strings(path):
    """모듈 소스의 문자열 상수 전부(f-string 의 글자 조각 포함) — 모듈 CSS 문자열과
    HTML 조각의 style 속성이 사는 자리다. `#` 주석은 AST 에 없어 저절로 빠진다."""
    import ast
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def test_e3_10_no_font_inherit_shorthand_in_module_css_or_style_attrs():
    """위 단언은 `ui.CSS` 만 본다 — 같은 무효 선언이 화면 전용 CSS(`livediff.CSS` 의
    `.lvchip{font:12px inherit}`)에 되살아나 칩이 12px 대신 전역 button 16px 로 떴다
    (이슈 #760 G5-9, 1회차 E3-10 의 회귀). 그물을 모든 모듈의 CSS 문자열과 인라인
    style 속성으로 넓힌다."""
    found = set()
    for path in module_sources():
        name = os.path.relpath(path, ROOT).replace(os.sep, "/")
        for s in _module_strings(path):
            s = re.sub(r"/\*.*?\*/", "", s, flags=re.S)             # CSS 주석의 예시는 제외
            for m in _FONT_MIXED_INHERIT.finditer(s):
                found.add((name, re.sub(r"\s+", " ", m.group(0)[1:].strip())))
    # web/ 의 CSS·JS(이슈 #735·#738) — ui.py 에서 옮긴 본문이라 파일째 한 문자열로 본다.
    # 안 넣으면 `ui.CSS`(web/shell.css)와 옮긴 스크립트의 style 글자가 이 그물 밖으로 빠진다.
    from helpers import web_css_files, web_js_files
    for p in web_css_files() + web_js_files():
        s = re.sub(r"/\*.*?\*/", "", p.read_text(encoding="utf-8"), flags=re.S)
        for m in _FONT_MIXED_INHERIT.finditer(s):
            found.add(("web/" + p.name, re.sub(r"\s+", " ", m.group(0)[1:].strip())))
    assert found - _KNOWN_FONT_INHERIT == set(), sorted(found - _KNOWN_FONT_INHERIT)
    assert _KNOWN_FONT_INHERIT - found == set(), \
        ("고쳐진 자리가 허용 목록에 남았다 — 지워라", sorted(_KNOWN_FONT_INHERIT - found))


def test_e3_10_mixed_inherit_pattern_self_check():
    """그물이 무엇을 잡고 무엇을 흘려보내는지 — 유효한 `font:inherit` 를 잡으면 거짓 양성이다."""
    bad = [".a{font:12px inherit;x:1}", "x;font:16px/1.4 inherit\">", ".b{\n  font: 12px inherit}"]
    ok = [".c{font:inherit;font-size:12px}", "x;font:inherit;color:red\"", ".d{font-family:inherit}",
          ".e{font:12px/1.5 ui-monospace,monospace}", "`font:… inherit` 는 무효", ".f{font:inherit}"]
    assert all(_FONT_MIXED_INHERIT.search(s) for s in bad), bad
    assert not any(_FONT_MIXED_INHERIT.search(s) for s in ok), [s for s in ok if _FONT_MIXED_INHERIT.search(s)]


# ── E3-11 입력 type(옛 /sessions 세션명 입력 시험은 #1024 로 화면과 함께 지웠다) ─────────────────────────────────────────

_INPUT = re.compile(r"<input\b[^>]*>")


def _typeless_inputs(html):
    return [m.group(0) for m in _INPUT.finditer(html)
            if not re.search(r"\btype=", m.group(0))]


def test_e3_11_ui_shell_has_no_typeless_inputs():
    body = inline_assets(ui.page("t", "b")).split("</style>", 1)[1]  # CSS 주석의 예시 태그는 제외
    assert _typeless_inputs(body) == []


# ── E3-12 터치 타깃 44px 하한 ────────────────────────────────────────────────

def test_e3_12_coarse_pointer_block_gives_44px_and_keeps_fine_density():
    coarse = _block(ui.CSS, "@media (pointer:coarse){")
    for sel in (".btn", "button.pill", "a.pill", ".chip", "details>summary",
                ".rowmenu>summary"):
        assert sel in coarse, sel
    assert "min-height:44px" in coarse and ".btn{min-width:44px}" in coarse
    # 데스크탑 밀도는 그대로 — 레일 밀도 규칙은 (pointer:fine) 안에 살아 있다.
    # **`.sub` 를 함께 단언한다**(이슈 #412 M2): 종전 `a.ditem{...}` 한 줄은
    # 레일 24항목 중 22를 차지하는 `a.ditem.sub`(0,3,1)에 특이도로 져서, 값을
    # 바꿔도 렌더 높이가 안 변했다(35.6px 고정 — 규칙은 있는데 안 먹는 C2 형태).
    # 실효는 tests/live/layout.mjs [10] 이 렌더로 재고, 여기서는 선택자가
    # 도로 좁아지지 않는지만 지킨다.
    fine = _block(ui.CSS, "@media (min-width:1180px) and (pointer:fine){")
    assert "a.ditem,a.ditem.sub{padding:4px 8px;font-size:calc(13.5px * var(--uz, 1))}" in fine
    assert "min-height:44px" not in fine
    # 마우스 기본값도 그대로(.btn 40px)
    assert re.search(r"\n\.btn\{\s*flex:1;min-height:40px", ui.CSS)


# ── E3-16 .meta 긴 토큰 넘침 ──────────────────────────────────────────────────

def test_e3_16_meta_and_card_wrap_long_tokens():
    meta = re.search(r"\n\.meta\{([^}]*)\}", ui.CSS).group(1)
    assert "overflow-wrap:anywhere" in meta
    assert ".card{overflow-wrap:anywhere}" in ui.CSS


# #285 스모크 발견(달력 칸 토글)은 판 G 가 google 플러그인으로 옮겼다 —
# `plugins/google/tests/test_issue240_ux_alpha_google.py`.
