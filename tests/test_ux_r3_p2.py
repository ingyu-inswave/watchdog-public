"""UX 감사 3회차(이슈 #760) — P2 묶음 그물.

감사 결과(`G1~G6-result.json`·`SYS.md`·흐름 `F4-*`)의 행이 계약이다. 여기서 재는 것은
렌더 문자열·라우트·스타일시트 규칙이고, 실제 픽셀(44px·말줄임)은 컨트롤러의 라이브
A/B 스윕이 잰다 — pytest 는 브라우저가 아니다."""
import os
import re
import sys
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import mdrender
import console          # noqa: E402
import decision_graph   # noqa: E402
import defaults         # noqa: E402
import docs_page        # noqa: E402
import issue_report     # noqa: E402
import issue_report_view     # noqa: E402
import keys_page        # noqa: E402
import settings_page    # noqa: E402
import tracker          # noqa: E402
from helpers import LiveConsole, fake_ops  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _block(css, head):
    """`head{` 로 시작하는 블록 본문 — 중괄호 깊이로 끝을 찾는다."""
    i = css.index(head)
    j = css.index("{", i) + 1
    depth, k = 1, j
    while depth:
        depth += {"{": 1, "}": -1}.get(css[k], 0)
        k += 1
    return css[j:k - 1]


def _lum(hexcolor):
    h = hexcolor.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    out = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]


def _contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _tokens(block):
    return dict(re.findall(r"(--dg-[a-z]+):\s*(#[0-9a-fA-F]{3,6})", block))


# ── SYS-D 결정 흐름 그림의 다크 ─────────────────────────────────────────────

def test_sys_d_decision_graph_has_a_dark_token_block():
    """다크 폰에서 범례 굵은 글자가 짙은 잉크 그대로라 1.12:1 이었고, 그림 상자는
    흰 카드로 남았다. `--dg-*` 를 다크 값으로 다시 세우는 블록이 있어야 한다."""
    css = decision_graph.CSS
    light = _tokens(_block(css, ":root"))
    dark = _tokens(_block(css, ":root[data-scheme=dark]"))
    # 상자·잉크·흐린 글자·선·옅은 바탕 — 다섯은 반드시 다크 값이 따로 선다.
    for k in ("--dg-bg", "--dg-ink", "--dg-dim", "--dg-line", "--dg-soft"):
        assert k in dark and dark[k].lower() != light[k].lower(), k
    # 글자 토큰은 다크 바탕·옅은 바탕 둘 다에서 AA(4.5) 를 넘는다.
    for k in ("--dg-ink", "--dg-dim", "--dg-user", "--dg-done", "--dg-open",
              "--dg-carry", "--dg-session", "--dg-backfill"):
        v = dark.get(k, light[k])
        for bg in (dark["--dg-bg"], dark["--dg-soft"]):
            assert _contrast(v, bg) >= 4.5, (k, v, bg)


def test_dg_auto_is_readable_text_in_both_themes():
    """`--dg-auto` 는 안 고른 선택지·「(무응답 시 기본값)」 글자에도 칠한다 — 밝은 쪽
    #9ca3af 가 흰 바탕 2.54:1, 다크 #6e7681 이 4.12:1 이었다(A/B 스윕 결과 리포트 13건).
    흐림은 글자 굵기(400)와 점선 동그라미가 맡고, 색은 AA 를 지킨다."""
    css = decision_graph.CSS
    light = _tokens(_block(css, ":root"))
    dark = _tokens(_block(css, ":root[data-scheme=dark]"))
    for toks in (light, dark):
        for bg in (toks["--dg-bg"], toks["--dg-soft"]):
            assert _contrast(toks["--dg-auto"], bg) >= 4.5, (toks["--dg-auto"], bg)


def _dot_look(css, sel, toks):
    """스트립 점 하나가 실제로 그려지는 모양 — (칠한 색, 고리) 를 토큰 값까지 풀어서.
    같은 선택자가 여러 규칙에 걸리면 뒤 규칙이 이긴다."""
    body = ""
    for sels, b in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
        if sel in [s.strip() for s in sels.split(",")]:
            body = b

    def val(prop):
        m = re.search(r"(?:^|;)\s*" + prop + r":([^;]+)", body)
        v = m.group(1).strip() if m else ""
        return re.sub(r"var\((--dg-[a-z]+)\)", lambda x: toks[x.group(1)].lower(), v)
    return val("background"), val("box-shadow")


def test_dg_answered_dot_differs_from_auto_dots_in_both_themes():
    """`--dg-auto` 를 글자 대비로 어둡게 한 뒤(위 테스트) 라이트에서 `--dg-dim` 과 같은
    #6b7280 이 됐다 — 스트립의 answered 점(누가 골랐는지 기록 없음)이 auto·expired 점
    (사람이 안 골랐다)과 같은 색이 되어 「아무도 안 골랐다」로 읽혔다(재리뷰 2라운드
    Important). 8px 점이라 색 말고는 가를 것이 없으니, 그려지는 모양 자체를 두 테마에서
    잰다. 점이 안 보이게 되는 것(칠도 고리도 없음)도 여기서 막는다."""
    css = decision_graph.CSS
    light = _tokens(_block(css, ":root"))
    dark = {**light, **_tokens(_block(css, ":root[data-scheme=dark]"))}
    for toks in (light, dark):
        ans = _dot_look(css, ".dg-dot.dg-answered", toks)
        assert ans[1] or ans[0] not in ("", "transparent"), ans
        for sel in (".dg-dot.dg-auto", ".dg-dot.dg-expired"):
            assert _dot_look(css, sel, toks) != ans, (sel, ans)


def test_sys_d_strip_row_rule_is_not_a_hard_light_line_in_dark():
    """스트립 행 구분선이 `#eef0f3` 으로 박혀 있어 다크에서 밝은 줄이 된다."""
    m = re.search(r":root\[data-scheme=dark\] \.dg-row\{([^}]*)\}", decision_graph.CSS)
    assert m and "border-top-color" in m.group(1)


def test_sys_d_report_fallback_matches_the_root_scheme_block():
    """결과 리포트(`diff-report` 가 이 조각을 API 로 받아 싣는다, 판단 22)는 뿌리 `data-scheme` 이 없다 — OS 어두움 폴백
    `:root:not([data-scheme])` 가 뿌리 갈래와 같은 선언을 건다(이슈 #20317)."""
    css = decision_graph.CSS
    fb = _block(css, "@media (prefers-color-scheme:dark)")
    assert _tokens(_block(fb, ":root:not([data-scheme])")) == _tokens(_block(css, ":root[data-scheme=dark]"))
    assert (re.search(r":root:not\(\[data-scheme\]\) \.dg-row\{([^}]*)\}", fb).group(1)
            == re.search(r":root\[data-scheme=dark\] \.dg-row\{([^}]*)\}", css).group(1))


# ── G2-16 좁은 폭에서 그림을 줄이지 않고 가로로 민다 ──────────────────────────

def test_g2_16_decision_graph_scrolls_instead_of_shrinking_on_phones():
    narrow = _block(decision_graph.CSS, "@media (max-width:700px)")
    assert re.search(r"\.dg-svgwrap\{[^}]*overflow-x:auto", narrow)
    m = re.search(r"\.dg-svgwrap svg\{[^}]*min-width:(\d+)px", narrow)
    assert m and int(m.group(1)) >= 640


# ── SYS-F 설정 도움말의 백틱 ─────────────────────────────────────────────────

def test_sys_f_settings_help_backticks_become_code_after_escaping():
    # 설명 문구는 쉬운 말로 자주 고치므로 시험이 든 글로 잰다(#20432 가 실제 문구를 고쳐 main 이 졌다, #20437).
    spec = defaults.spec("launch.spawn_cap")._replace(help="자리가 없으면 `wait:slot` 으로 기다린다")
    html = settings_page._field(spec, 2)
    assert "<code>wait:slot</code>" in html
    assert "`" not in html


def test_sys_f_help_is_escaped_before_code_is_inserted():
    spec = defaults.spec("issue.tags")._replace(help="a `<zz>` b & c")
    html = settings_page._field(spec, "v")
    assert "<code>&lt;zz&gt;</code>" in html
    assert "<zz>" not in html and "&amp; c" in html


# ── G1-21 없는 주소 404 ─────────────────────────────────────────────────────

def test_g1_21_not_found_page_says_what_and_where_to_go():
    html = console._not_found("/nonexistent-path")
    assert "없는 주소다" in html and "/nonexistent-path" in html
    assert "not found" not in html
    assert re.search(r'<a href="/issues">.*?이슈로</a>', html)      # 갈 곳은 글 링크(#1180 규칙 3) — 「지금」은 이슈로 합쳤다(#20145 판 2)
    assert re.search(r'<a href="/search">.*?검색</a>', html)


def test_g1_21_not_found_path_is_decoded_and_escaped():
    assert "/한" in console._not_found("/%ED%95%9C")
    html = console._not_found("/<zz>")
    assert "&lt;zz&gt;" in html and "<zz>" not in html


def test_g1_21_every_not_found_site_uses_the_helper():
    src = open(os.path.join(ROOT, "console.py"), encoding="utf-8").read()
    assert '_page("not found")' not in src
    # 정의 1 + 부르는 곳 4. 부르는 곳 둘(`/ai/s/` 갈래의 잡동사니 깊이와 이벤트 프록시의 잘못된 참조)은
    # 판 B 에서 mangru 플러그인으로 옮겨 갔고, 거기서는 같은 본문인 `ui.not_found_page` 를 부른다
    # (`watchdog-personal/mangru/tests/test_plugin_mangru.py` 가 본문 일치를 잰다). 녹음 조각 갈래
    # 하나는 판 E 에서 meetings 플러그인으로 갔다(같은 `ui.not_found_page` — 그 플러그인의
    # `test_core_slots.py::test_missing_clip_is_the_core_not_found_page` 가 잰다).
    assert src.count("_not_found(") >= 5


def test_g1_21_live_get_and_post_fallthrough():
    with LiveConsole() as c:
        st, body = c.get("/nonexistent-path")
        assert st == 404 and "없는 주소다" in body and "/nonexistent-path" in body
        st, _loc, body = c.post("/no-such-post", {"x": "1"})
        assert st == 404 and "없는 주소다" in body


# ── G2-4 · F4-c HTML 주석 줄은 본문에 안 보인다 ─────────────────────────────

def test_g2_4_md_html_skips_whole_line_html_comments():
    body = ("앞 문단\n\n<!-- 합격선:시작 -->\n## 합격선\n\n합격선 본문\n"
            "<!-- 합격선:끝 -->\n뒤 문단")
    out = mdrender.md_html(body)
    assert "&lt;!--" not in out and "합격선:" not in out
    assert "<h4>합격선</h4>" in out
    # 주석이 구획 경계다 — 양옆 글이 한 문단으로 합쳐지지 않는다.
    assert "<p>합격선 본문</p>" in out and "<p>뒤 문단</p>" in out


def test_g2_4_comment_inside_fence_or_with_text_stays_visible():
    out = mdrender.md_html("```\n<!-- 코드 안 -->\n```")
    assert "&lt;!-- 코드 안 --&gt;" in out
    out = mdrender.md_html("앞 <!-- 가운데 --> 뒤")
    assert "앞 &lt;!-- 가운데 --&gt; 뒤" in out
    # 두 주석 사이에 글이 있으면 줄 전체가 주석이 아니다.
    out = mdrender.md_html("<!-- a --> 글 <!-- b -->")
    assert "글" in out


# ── G3-6 · G6-6 줄을 넘는 굵게 ──────────────────────────────────────────────

def test_g3_6_bold_can_span_a_soft_line_break():
    out = mdrender.md_html("관제소는 이제 이슈가 **어느 경로로\n"
                              "만들어졌는지**를 기록·표시하고, **지나간 대화를 "
                              "발화 단위로** 검색한다.")
    assert "<b>어느 경로로<br>만들어졌는지</b>" in out
    assert "<b>지나간 대화를 발화 단위로</b>" in out
    assert "**" not in out
    assert "<b>를 기록" not in out


def test_g3_6_paragraph_lines_still_break_and_code_does_not_span():
    assert "<p>a<br>b</p>" in mdrender.md_html("a\nb")
    out = mdrender.md_html("`a\nb`")
    assert "<code>" not in out


# ── G2-15 · F4-e 리포트 열람 바 ─────────────────────────────────────────────

def test_g2_15_view_bar_goes_one_line_on_phones_and_hides_duplicate_back():
    bar = issue_report_view.view_bar(7, "아주 긴 이슈 제목 " * 5, "회차 제목")
    style = re.search(r"<style>(.*?)</style>", bar, re.S).group(1)
    # 숨기는 것은 바와 목적지가 같은 복귀 링크뿐이다(리뷰 1라운드 Minor) — 저장
    # 리포트 407장 중 8장은 다른 이슈로 돌아가고(2026-09-25 실측), 업로드된 남의
    # 리포트도 제 뜻으로 p.back 을 쓸 수 있다.
    assert re.search(r'p\.back:has\(a\[href\$="/issues/7"\]\)\{display:none\}', style)
    assert "p.back{" not in style
    phone = _block(style, "@media (max-width:640px)")
    assert "flex-wrap:nowrap!important" in phone
    for decl in ("min-width:0", "overflow:hidden", "text-overflow:ellipsis",
                 "white-space:nowrap"):
        assert decl in phone, decl
    # 구분점은 줄지 않는다 — 줄면 「·」 한 글자가 말줄임표로 바뀐다.
    assert re.search(r'<span style="[^"]*flex:none[^"]*">·</span>', bar)
    # 옛 계약(E3-5) — 클래스·스크립트 없이, 꺾쇠 짝이 맞는다.
    # 폰 뒤로 단추(이슈 #20200)는 스크립트가 집는 class(stg-back·stg-bl)만 단다
    plain = re.sub(r'class="stg-(?:back|bl)"', "", bar)
    assert 'class="' not in plain and "<script" not in bar
    assert bar.count("<") == bar.count(">")


# ── F4-f 리포트 카드의 「열기」 ─────────────────────────────────────────────

def test_f4_f_open_is_a_row_button_not_a_detail_line_link():
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "이슈", size="M")
        rid = issue_report.save(conn, iid, "회차", b"x")
        html = issue_report_view.render_card("T", iid, tracker.reports_for(conn, iid))
    finally:
        conn.close()
    m = re.search(r'<a class="btn ghost" href="/issues/%d/report/%d" '
                  r'target="_blank"[^>]*>.*?열기</a>' % (iid, rid), html)
    assert m, html
    detail = re.search(r'<div class="row-detail">(.*?)</div>', html).group(1)
    assert "열기" not in detail
    menu = re.search(r'<details class="rowmenu">.*?</details>', html, re.S).group(0)     # 내려받기는 행의 ⋯ 안(이슈 #20621)
    assert f'href="/issues/{iid}/report/{rid}?dl=1" download>' in menu and re.search(r"내려받기 · \d+B</a>", menu)


# ── G6-1 · G6-2 저장 리포트 3종 ────────────────────────────────────────────

_OLD = (b'<!doctype html><meta charset="utf-8">\n<title>t</title>\n'
        b'<style>body{margin:0}</style>\n<h1>stored-marker</h1>\n<p>x</p>\n')
_VP = b'name="viewport"'


def test_g6_1_old_stored_file_gets_the_phone_rule_with_its_viewport():
    # viewport 만 끼우면 옛 파일의 표가 폰 폭 밖으로 넘친다(A/B 스윕: 낡음 0 → 310px).
    body = issue_report_view.inject_viewport(_OLD)
    assert body.count(_VP) == 1
    style = re.search(rb"<style>(@media \(max-width:40rem\)\{.*?\})</style>", body)
    assert style and b"overflow-wrap:anywhere" in style.group(1), body[:300]
    # 새 템플릿(남은 생성기는 브리핑이다)이 같은 규칙을 갖는지는 google 플러그인
    # `tests/test_ux_r3_p2_google.py` 가 잰다(판 G).


def test_g6_1_file_with_viewport_gets_nothing_extra():
    new = _OLD.replace(b"\n<title>", b'\n<meta name="viewport" content="width=device-width,'
                       b'initial-scale=1">\n<title>')
    assert issue_report_view.inject_viewport(new) == new


# 브리핑 라우트의 viewport·복귀 줄(G6-1·G6-2)은 google 플러그인 `tests/test_ux_r3_p2_google.py` 로
# 옮겼다(판 G).


def test_g6_2_inject_bar_without_body_tag_lands_after_the_head():
    out = issue_report_view.inject_bar(_OLD, b"<div>B</div>")
    assert out.index(b"</style>") < out.index(b"<div>B</div>") < out.index(b"<h1>")
    assert out.replace(b"<div>B</div>", b"", 1) == _OLD
    # 머리가 없는 조각은 종전대로 맨 앞(E3-5 계약).
    assert issue_report_view.inject_bar(b"plain", "B") == b"Bplain"


@pytest.mark.parametrize("lead,mid", [
    (b"\xef\xbb\xbf", b""),                                   # BOM
    (b"<!-- generated -->\n", b""),                           # doctype 앞 주석
    (b"", b"<!-- theme -->\n"),                               # 머리 가운데 주석
    (b"", b"<script>var t=1;</script>\n"),                    # 머리 가운데 스크립트
])
def test_g6_1_g6_2_head_run_skips_bom_comments_and_scripts(lead, mid):
    """머리 앞의 BOM·주석이나 머리 가운데 주석·`<script>` 에서 머리 훑기가 멈추면
    viewport 와 바가 doctype 앞(quirks 모드)이나 머리 가운데로 들어가고, 뒤에 선
    viewport 를 못 봐 하나를 더 끼운다(리뷰 1라운드 Minor)."""
    doc = lead + _OLD.replace(b"\n<title>", b"\n" + mid + b"<title>")
    body = issue_report_view.inject_viewport(doc)
    assert body.index(b"<!doctype") < body.index(_VP) < body.index(b"<h1>")
    assert body.index(b"</style>") < body.index(_VP)                  # 머리 뒤다
    out = issue_report_view.inject_bar(doc, b"<div>B</div>")
    assert out.index(b"</style>") < out.index(b"<div>B</div>") < out.index(b"<h1>")
    has = doc.replace(b"\n<title>", b'\n<meta name="viewport" content="width=device-width,'
                      b'initial-scale=1">\n<title>')
    assert issue_report_view.inject_viewport(has) == has                   # 있는 것은 한 벌 그대로


# ── G6-9·G6-25·G6-26·G6-27 회의록 상세·목록 — meetings 플러그인 `tests/test_meetings_ux.py` 로 옮겼다(판 E)


# ── G6-10 설정의 링크 버튼 ─────────────────────────────────────────────────

def test_g6_10_settings_links_are_text_links_not_buttons():
    """이동은 글 링크다(#1180 단추 꼴 규칙 3) — 옛 `.btns` 줄의 `a.btn` 은 걷었다."""
    html = settings_page.render_page("T")
    for href in ("/notifications", "/keys"):
        assert '<p class="meta"><a href="%s">' % href in html, href
        assert not re.search(r'<a class="btn[^"]*" href="%s"' % href, html), href


# ── G6-11 단축키 저장 버튼 자리 · 공장값 확인 ──────────────────────────────────

def test_g6_11_save_card_comes_right_after_the_editable_cards():
    html = keys_page.render_page("T")
    save = html.index("공장값으로")
    # #2345 판단 19 — 카드 이름이 「화면 이동 — g 다음 글자」·「고정 키」로 바뀌었다. 단추는 여전히 g 글자 카드 끝(고정 키 표 앞)이다.
    assert html.index("화면 이동 — <kbd>g</kbd>") < save < html.index("<h2>고정 키</h2>")


def test_g6_11_factory_reset_asks_first():
    html = keys_page.render_page("T")
    btn = re.search(r'<button type="submit" class="btn ghost" name="reset"[^>]*>', html)
    assert btn and 'onclick="return confirm(' in btn.group(0)


# ── G6-13 /infra 제목 ───────────────────────────────────────────────────────

def test_g6_13_infra_title_is_its_screen_name():
    snap = {"ts": 1, "checks": [{"name": "ntfy", "ok": True, "detail": ""}]}
    for page in (console.render_dashboard(snap), console.render_dashboard(None)):
        assert "<h1>현황</h1>" in page
        assert "<title>관제소 · 현황</title>" in page


# ── G6-21 확인 화면의 취소 ───────────────────────────────────────────────────

def test_g6_21_confirm_offers_cancel_to_where_it_came_from(monkeypatch):
    fake_ops(monkeypatch)   # 동작 대역 — 실제 동작은 개인 플러그인이 넣는다
    _c, body = console.handle_confirm("slot-down", token="T", params={"slot": "2"})
    assert re.search(r'<p class="meta"><a href="/infra">[^<]*'   # 취소는 글 링크(#1180 규칙 3)
                     r'(<span class="msr" aria-hidden="true">[^<]*</span>)?\s*취소 — 돌아가기</a>', body)
    assert '<a class="chip on" href="/infra" aria-current="page">현황</a>' in body
    _c, body = console.handle_confirm("claude-switch", token="T",
                                      params={"acct": "edge04"})
    assert 'href="/infra/claude"' in body and "취소 — 돌아가기" in body
    # 그 탭(`Claude 계정` 칩)이 켜지는지는 메뉴를 넣는 개인 claude_accounts 테스트가 잰다(4단계 판 A)


def test_g6_21_confirm_without_known_origin_goes_back(monkeypatch):
    fake_ops(monkeypatch)   # 동작 대역 — 실제 동작은 개인 플러그인이 넣는다
    _c, body = console.handle_confirm("zombie-kill", token="T", params={"pid": "42"})
    m = re.search(r'<p class="meta"><a [^>]*>[^<]*(<span[^>]*>[^<]*</span>)?'
                  r'\s*취소 — 돌아가기</a>', body)
    assert m and "history.back()" in m.group(0)
    assert '<a class="chip on" href="/infra" aria-current="page">현황</a>' in body


# ── G6-22 · G6-23 문서 ──────────────────────────────────────────────────────
# G6-22 두 그물(문서 목록 행의 최신 표지·산출 시각)은 문서 제공자가 edgesquare `esq_docs` 라
# `plugins/edgesquare/tests/test_esq_docs_index_ux.py` 로 옮겼다(4단계 판 A).

@pytest.mark.parametrize("origin,n", [
    (None, 2),                          # 떠나온 곳을 모르면 지금 줄 그대로(문서 허브·관제소)
    (("/docs", "문서 허브"), 2),         # 허브에서 왔으면 맨 앞이 「문서 허브」(뒤로 가기와 같다)
    (("/merge", "머지 큐"), 3),          # 떠나온 화면 이름이 맨 앞에 선다(이슈 #1619, #1611 결정 25)
])
def test_g6_23_docs_back_bar_links_are_44px_targets(origin, n):
    bar = docs_page._bar(origin).decode("utf-8")
    font = re.search(r"font:(\d+)px/([\d.]+)", bar)
    line = float(font.group(1)) * float(font.group(2))
    tags = re.findall(r'<a [^>]*style="[^"]*"', bar)
    back = [t for t in tags if "data-stage-back" in t]       # 폰 뒤로 단추(이슈 #20200) — 칸 높이를 min-height 로 세운다
    assert len(back) == 1 and "min-height:44px" in back[0]
    links = [re.search(r'style="([^"]*)"', t).group(1) for t in tags if "data-stage-back" not in t]
    assert len(links) == n
    for st in links:
        pad = re.search(r"padding:(\d+)px", st)
        assert pad and line + 2 * int(pad.group(1)) >= 44, st


# ── G5-9 handoff · F1-e 회의록 인코딩 select 셰브런 — meetings 플러그인 `tests/test_meetings_ux.py` 로 옮겼다(판 E)
