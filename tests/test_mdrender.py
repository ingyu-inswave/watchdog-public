"""mdrender 검사 — 마크다운 미니 렌더러(escape-first·표·목록). ai_sessions 에서 올라왔다."""
import os
import random
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import mdrender  # noqa: E402


# ── markdown 렌더 ──────────────────────────────────────────────────────────

def test_md_html_escape_first_everywhere():
    # 본문·코드 펜스 안 어디서든 원격 텍스트가 태그로 살아나가면 안 된다
    out = mdrender.md_html("<script>x</script>\n```\n<script>y</script>\n```")
    assert "<script>" not in out
    assert out.count("&lt;script&gt;") == 2


def test_md_html_blocks():
    out = mdrender.md_html(
        "## 제목\n\n- 하나\n- 둘\n\n1. 첫\n2. 둘\n\n> 인용\n\n---\n본문 **굵게** `코드`")
    assert "<h4>제목</h4>" in out
    assert out.count("<li>") == 4 and "<ul>" in out and "<ol>" in out
    assert "<blockquote>인용</blockquote>" in out
    assert "<hr>" in out
    assert "<b>굵게</b>" in out and "<code>코드</code>" in out


def test_md_html_links_http_only():
    out = mdrender.md_html("[문서](https://example.com/a?b=1) [악](javascript:alert(1))")
    assert '<a href="https://example.com/a?b=1"' in out and 'rel="noopener"' in out
    assert "javascript:" in out and "<a href=\"javascript" not in out  # 평문으로만 남는다


def test_md_html_unclosed_fence_kept_as_code():
    out = mdrender.md_html("```bash\necho 1")
    assert "<pre><code>echo 1</code></pre>" in out


def test_md_html_fence_hook_is_opt_in():
    src = "a\n```sql\nSELECT 1;\n```\nb\n```\nopen"
    assert mdrender.md_html(src) == mdrender.md_html(src, fence=None)
    got = []
    out = mdrender.md_html(src, fence=lambda lang, code: (got.append((lang, code)), "<X>")[1])
    assert got == [("sql", "SELECT 1;"), ("", "open")] and out.count("<X>") == 2 and "<pre><code>" not in out
    assert "<pre><code>SELECT 1;</code></pre>" in mdrender.md_html(src, fence=lambda lang, code: None)


def test_md_html_fence_hook_gets_raw_lines_and_first_word():
    got = []
    mdrender.md_html("  ```html  extra\n<b>&amp;</b>\n  x\n```", fence=lambda lang, code: got.append((lang, code)))
    assert got == [("html", "<b>&amp;</b>\n  x")]                          # escape 하지 않은 원문 줄, 여는 줄 첫 낱말
    assert "&lt;b&gt;&amp;amp;" in mdrender.md_html("```\n<b>&amp;\n```", fence=lambda lang, code: None)


# ── 표 렌더(이슈 #371) ────────────────────────────────────────────────
_TBL = "| 항목 | 값 |\n|---|---|\n| 슬롯 | x16 |\n| 역할 | 데이터 |"


def test_md_table_renders():
    out = mdrender.md_html(_TBL)
    assert out.count("<table") == 1
    assert "<th>항목</th>" in out and "<th>값</th>" in out
    assert out.count("<tr>") == 3  # 머리행 1 + 본문 2
    assert "<td>슬롯</td>" in out and "<td>데이터</td>" in out


def test_md_table_needs_separator_row():
    """구분행이 유일한 관문이다 — 파이프 든 평범한 문장이 표가 되면 안 된다."""
    out = mdrender.md_html("문장 | 파이프가 있어도 표가 아니다\n다음 줄")
    assert "<table" not in out
    assert "파이프가 있어도 표가 아니다" in out


def test_md_table_second_row_with_pipes_is_not_a_separator():
    """다음 줄에 파이프가 **있어도** 구분행 꼴이 아니면 표가 아니다.

    이 줄이 없으면 `"|" not in raw` 조기 반환이 대신 막아 주어, 구분행 판정을
    통째로 무력화해도 그물이 초록으로 통과한다(2026-09-06 변이 주입 실측)."""
    out = mdrender.md_html("| a | b |\n| c | d |\n| e | f |")
    assert "<table" not in out
    assert "| a | b |" in out or "a | b" in out


def test_md_table_separator_needs_all_cells_dashed():
    """한 셀이라도 `---` 꼴이 아니면 구분행이 아니다."""
    out = mdrender.md_html("| a | b |\n|---| 값 |\n| 1 | 2 |")
    assert "<table" not in out


def test_md_table_ignored_inside_code_fence():
    out = mdrender.md_html("```\n| a | b |\n|---|---|\n| 1 | 2 |\n```")
    assert "<table" not in out
    assert "<pre><code>" in out


def test_md_table_alignment():
    out = mdrender.md_html("| a | b | c |\n|:--|--:|:-:|\n| 1 | 2 | 3 |")
    assert 'style="text-align:right"' in out
    assert 'style="text-align:center"' in out


def test_md_table_ragged_rows_normalize_to_header():
    """열 수가 어긋나도 표는 낸다 — 머리행 기준으로 자르고 채운다(GFM)."""
    out = mdrender.md_html("| a | b | c |\n|---|---|---|\n| 1 |\n| 1 | 2 | 3 | 4 |")
    rows = out.split("<tr>")[2:]  # thead 뒤
    assert all(r.count("<td") == 3 for r in rows), out


def test_md_table_escape_first():
    out = mdrender.md_html("| a |\n|---|\n| <script>x</script> |")
    assert "<script>" not in out and "&lt;script&gt;" in out


def test_md_table_escaped_pipe_is_not_a_cell_break():
    out = mdrender.md_html("| a | b |\n|---|---|\n| x \\| y | z |")
    assert "<td>x | y</td>" in out


def test_md_table_console_has_no_inline_color():
    """콘솔은 다크가 1급 — 색을 인라인으로 박으면 밤에 깨진다."""
    out = mdrender.md_html(_TBL)
    assert 'class="mdt"' in out
    assert "#bbb" not in out and "background:" not in out


def test_md_table_email_inlines_styles_and_drops_wrapper():
    """메일엔 콘솔 CSS 가 없다 — 클래스만 주면 테두리 없는 표가 간다."""
    out = mdrender.md_html(_TBL, email=True)
    assert 'class="mdt"' not in out
    assert "border-collapse:collapse" in out
    assert out.count("border:1px solid #bbb") >= 4  # th 2 + td 4 중 최소


def test_md_table_ends_at_block_start_line_with_pipes():
    """표 바로 뒤의 **블록 시작줄**은 셀이 아니다 — 파이프를 품고 있어도.

    빈 줄 없이 이어지는 헤딩·목록·인용이 셀로 삼켜지면 절 제목이 오류 없이
    표 안으로 사라진다(#371 재리뷰 Important). GFM 은 다른 블록이 시작되면
    표를 끊는다."""
    base = "| a | b |\n|---|---|\n| 1 | 2 |\n"
    for line, tag, gone in [
            ("## 다음 | 섹션", "<h4>", "<td>## 다음</td>"),
            ("- 목록 | 항목", "<li>", "<td>- 목록</td>"),
            ("1. 첫째 | 값", "<li>", "<td>1. 첫째</td>"),
            ("> 인용 | 문장", "<blockquote>", "<td>&gt; 인용</td>"),
    ]:
        out = mdrender.md_html(base + line)
        assert "<table" in out, line
        assert gone not in out, f"{line} 이 셀로 삼켜졌다"
        assert tag in out, f"{line} 이 {tag} 로 안 났다"
        assert out.count("<tr>") == 2, line  # 머리행 1 + 본문 1


def test_md_table_block_guard_does_not_eat_normal_rows():
    """반대면 — 대시·별표·숫자로 *시작하는 정상 행*은 그대로 셀이어야 한다.

    블록 판정이 뒤따르는 공백을 요구하므로 `-1`·`*3`·`1.5` 는 안 걸린다."""
    out = mdrender.md_html("| a | b |\n|---|---|\n-1 | 2\n*3 | 4\n1.5 | 6")
    assert out.count("<tr>") == 4  # 머리행 1 + 본문 3
    for cell in ("<td>-1</td>", "<td>*3</td>", "<td>1.5</td>"):
        assert cell in out, cell
    out2 = mdrender.md_html("| a | b |\n|---|---|\n| - 앞파이프 | x |")
    assert "<td>- 앞파이프</td>" in out2  # 파이프로 시작하면 블록이 아니다


def test_md_table_followed_by_paragraph():
    out = mdrender.md_html(_TBL + "\n\n뒤 문단")
    assert "</table>" in out and "<p>뒤 문단</p>" in out


def test_md_table_header_only():
    """구분행까지만 있고 본문이 없어도 머리행 표는 낸다."""
    out = mdrender.md_html("| a | b |\n|---|---|")
    assert "<table" in out and "<tbody></tbody>" in out


def test_md_html_blank_separated_numbered_items_stay_one_list():
    """이슈 본문 번호 목록이 전부 `1.` 로 떴다(이슈 #695 D) — 항목 사이 빈 줄이
    `<ol>` 을 둘로 갈랐다(CRLF 무관). 재현 케이스 그대로."""
    out = mdrender.md_html("1. a\n\n2. b")
    assert out.count("<ol>") == 1 and out.count("<li>") == 2
    # 빈 줄 뒤 **문단**은 목록을 닫는다 — 문단이 목록 안에 갇히면 안 된다.
    out = mdrender.md_html("1. a\n\ntext\n\n2. b")
    assert "</ol><p>text</p>" in out
    assert '<ol start="2"><li>b</li>' in out  # 글쓴이의 번호가 산다
    # 종류가 다르면 빈 줄이 있든 없든 따로다.
    out = mdrender.md_html("- a\n\n1. b")
    assert "</ul><ol>" in out


# ── 문서 화면 상대 링크(이슈 #20234) ──────────────────────────────────────────

def _docs(text, links):
    return mdrender.md_html(text, anchors=lambda raw: "", links=links)


def test_link_text_may_hold_inline_code_on_docs_screen():
    """`[`이름`](경로)` — 문서가 파일 이름을 코드 글씨로 쓴 링크가 글자로 새던 결함(이슈 #20234)."""
    out = _docs("[`console-screens.md`](console-screens.md) 「x」", lambda t: "/docs/console/" + t)
    assert '<a href="/docs/console/console-screens.md"><code>console-screens.md</code></a> 「x」' in out
    assert _docs("[`x`](#abc)", None).count('<a href="#abc"><code>x</code></a>') == 1


def test_relative_link_hook_gets_unescaped_target_and_output_is_escaped():
    got = []
    out = _docs('[a](b.md#c&d) [e](f"g.md)', lambda t: got.append(t) or f'/x?{t}')
    assert got == ["b.md#c&d", 'f"g.md']
    assert 'href="/x?b.md#c&amp;d"' in out and 'href="/x?f&quot;g.md"' in out


def test_relative_link_left_as_text_when_hook_declines_or_inside_code():
    out = _docs("[a](nope.md) `[b](yes.md)` [c](javascript:x) [d](/abs.md)", lambda t: "/ok" if t == "yes.md" else None)
    assert "<a " not in out
    assert "[a](nope.md)" in out and "<code>[b](yes.md)</code>" in out


def test_relative_links_off_without_hook():
    """이슈 본문·리포트·메일은 `links` 를 안 준다 — 상대 링크는 글자 그대로다."""
    text = "[`a`](a.md) [b](b.md)"
    assert "<a " not in mdrender.md_html(text)
    assert "<a " not in mdrender.md_html(text, email=True)


def test_relative_links_without_anchors_code_screen():
    """코드 화면 md(이슈 #20402)는 `anchors` 없이 `links` 만 준다 — 상대 링크(글 칸 코드 포함, 표 칸 포함)는 걸고,
    머리글 id 가 없으니 닻 링크 `[글](#닻)` 은 글자로 둔다. 인라인 코드 안 예시는 글자다."""
    text = "## 절\n\n[`a`](a.md) [b](#c) `[d](d.md)`\n\n| x | y |\n|---|---|\n| [`e`](e.md) | z |"
    out = mdrender.md_html(text, links=lambda t: "/code/" + t)
    assert '<a href="/code/a.md"><code>a</code></a>' in out
    assert '<a href="/code/e.md"><code>e</code></a>' in out
    assert "[b](#c)" in out and 'href="#c"' not in out
    assert "<code>[d](d.md)</code>" in out
    assert "<h4>절</h4>" in out and " id=" not in out


def test_stars_inside_inline_code_stay_stars():
    """코드 조각 안의 `*` 는 기울임·굵게가 아니다(이슈 #20455). 코드를 감싼 굵게와 코드 없는 글은 종전 그대로다."""
    for email in (False, True):
        out = mdrender.md_html("a `f(x, *, y)` b `g(*, z)` c *기울임*", email=email)
        assert "<code>f(x, *, y)</code> b <code>g(*, z)</code> c <i>기울임</i>" in out
        assert "<code>**kw</code>" in mdrender.md_html("`**kw` 와 `**opts`", email=email)
        assert "<b>앞 <code>이름</code> 뒤</b>" in mdrender.md_html("**앞 `이름` 뒤**", email=email)


# ── 줄 닻 `line_ids`(이슈 #20571) ───────────────────────────────────────────

import re  # noqa: E402

_LN = '<span class="mdln" id="L%d"></span>'
_LINE_DOC = ("# 제목\n"           # 1
             "문단 첫 줄\n"        # 2
             "문단 둘째 줄\n"      # 3
             "## 절\n"            # 4  문단 바로 뒤 머리글
             "\n"                 # 5
             "<!-- 표지 -->\n"    # 6
             "- 하나\n"           # 7
             "\n"                 # 8
             "- 둘\n"             # 9
             "\n"                 # 10
             "```py\n"            # 11
             "x = 1\n"            # 12
             "\n"                 # 13
             "```\n"              # 14
             "| a | b |\n"        # 15
             "|---|---|\n"        # 16
             "| 1 | 2 |\n"        # 17
             "---\n"              # 18
             "> 인용\n"           # 19
             "\n"                 # 20
             "1. 첫\n"            # 21
             "\n")                # 22 꼬리 빈 줄 + 23(빈 문자열)


def _ids(out):
    return [int(n) for n in re.findall(r'<span class="mdln" id="L(\d+)"></span>', out)]


def test_line_ids_default_output_is_byte_identical():
    for text in (_LINE_DOC, "a\nb\n\n- c", ""):
        assert mdrender.md_html(text) == mdrender.md_html(text, line_ids=False)
        assert "mdln" not in mdrender.md_html(text)


def test_line_ids_each_line_exactly_once_in_order():
    out = mdrender.md_html(_LINE_DOC, line_ids=True)
    n = len(_LINE_DOC.split("\n"))
    assert _ids(out) == list(range(1, n + 1))


def test_line_ids_paragraph_lines_inside_p_and_heading_gets_own():
    out = mdrender.md_html("문단 하나\n문단 둘\n## 절\n본문", line_ids=True)
    assert f"<p>{_LN % 1}{_LN % 2}문단 하나<br>문단 둘</p>" in out
    # 문단 바로 뒤 머리글은 자기 줄(3)을 갖는다 — 문단이 먹지 않는다
    assert f"<h4>{_LN % 3}절</h4>" in out
    assert f"<p>{_LN % 4}본문</p>" in out


def test_line_ids_blank_and_comment_lines_go_to_next_block():
    out = mdrender.md_html("앞\n\n<!-- x -->\n\n뒤", line_ids=True)
    assert f"<p>{_LN % 1}앞</p>" in out
    assert f"<p>{_LN % 2}{_LN % 3}{_LN % 4}{_LN % 5}뒤</p>" in out


def test_line_ids_list_items_and_never_direct_child_of_list():
    out = mdrender.md_html("\n- 하나\n\n- 둘\n\n1. 가\n2. 나", line_ids=True)
    assert f"<ul><li>{_LN % 1}{_LN % 2}하나</li>" in out
    assert f"<li>{_LN % 3}{_LN % 4}둘</li></ul>" in out
    assert f'<ol><li>{_LN % 5}{_LN % 6}가</li><li>{_LN % 7}나</li></ol>' in out
    assert "<ul><span" not in out and "<ol><span" not in out and "</li><span" not in out


def test_line_ids_code_fence_table_hr_blockquote():
    out = mdrender.md_html(_LINE_DOC, line_ids=True)
    # 울타리 — 여는 줄(11)부터 닫는 줄(14)까지가 <pre> 앞
    assert "".join(_LN % k for k in (11, 12, 13, 14)) + '<pre><code>x = 1\n</code></pre>' in out
    # 표(15~17)는 래퍼 앞, hr(18) 앞, 인용(19) 안
    assert "".join(_LN % k for k in (15, 16, 17)) + '<div class="mdt"><table>' in out
    assert _LN % 18 + "<hr>" in out
    assert f"<blockquote>{_LN % 19}인용</blockquote>" in out
    # 꼬리 빈 줄은 산출 맨 끝
    assert out.endswith(_LN % 22 + _LN % 23 + "</div>")


def test_line_ids_unclosed_fence_and_empty_text():
    out = mdrender.md_html("```\na\nb", line_ids=True)
    assert _ids(out) == [1, 2, 3] and out.index(_LN % 3) < out.index("<pre>")
    assert _ids(mdrender.md_html("", line_ids=True)) == [1]


def test_line_ids_fence_hook_keeps_anchor_before_hook_output():
    out = mdrender.md_html("```x\nq\n```", line_ids=True, fence=lambda lang, code: "<div>F</div>")
    assert out == '<div class="md">%s<div>F</div></div>' % "".join(_LN % k for k in (1, 2, 3))


def test_line_ids_ignored_for_email():
    assert mdrender.md_html(_LINE_DOC, email=True, line_ids=True) == mdrender.md_html(_LINE_DOC, email=True)


def test_line_ids_with_anchors_heading_keeps_id_and_span_inside():
    out = mdrender.md_html("## 가나\n본문", anchors=lambda t: "g-" + t, line_ids=True)
    assert f'<h4 id="g-가나">{_LN % 1}가나</h4>' in out


# ── 링크 찾기의 시간(이슈 #20643) ─────────────────────────────────────────
# API 세션의 상자가 이슈 본문·로그·결정으로 보내는 글도 이 렌더러를 지난다. 글 길이의 제곱이 걸리면 글 하나가 콘솔을 멈춘다.

_LINK_BOMBS = {"open": "[", "open_words": "[a ", "no_close": "[a](http://x", "no_close_anchor": "[a](#x", "no_close_rel": "[a](x"}


@pytest.mark.parametrize("bomb", _LINK_BOMBS.values(), ids=_LINK_BOMBS)
def test_link_scan_is_linear(bomb):
    """제곱이던 때는 16KB 에 0.09~0.7초여서 이 길이면 짧은 것도 20초를 넘는다. 지금은 0.1초 안쪽이라 바쁜 기계에서도 상한이 넉넉하다."""
    text = (bomb * (256 * 1024 // len(bomb) + 1))[:256 * 1024]
    t0 = time.process_time()
    out = mdrender.md_html(text, anchors=lambda raw: "", links=lambda target: None)
    assert time.process_time() - t0 < 8 and len(out) > len(text)


def test_link_scan_matches_the_regex():
    """`_sub_links` 는 같은 정규식의 `sub` 와 글자 하나까지 같다 — 괄호가 겹치거나 덜 닫힌 글 2만 개로 견준다."""
    rnd = random.Random(20643)
    bits = ["[", "]", ")", "[a", "](https://x", "](http://", "](#n", "](#", "](a.md", "](/", "](z:", "b", " ", "\u3000", "\x00"]
    hits = 0
    for _ in range(20_000):
        s = "".join(rnd.choice(bits) for _ in range(rnd.randint(1, 14)))
        for head, rx in mdrender._LINKS:
            want = rx.sub(lambda m: f"<{m[1]}|{m[2]}|{m.span()}>", s)
            assert mdrender._sub_links((head, rx), lambda m: f"<{m[1]}|{m[2]}|{m.span()}>", s) == want, repr(s)
            hits += want != s
    assert hits > 500


def test_a_short_text_cannot_become_a_huge_table():
    """머리행 2천 칸에 빈 행 2천 개는 8KB 인데 칸으로는 4백만이다. 채우는 칸은 글 하나에 상한이 있고 남은 줄은 글자로 남는다."""
    for text in ("|" * 2000 + "\n|-|\n" + "|\n" * 2000,                          # 표 하나
                 ("|" * 100 + "\n|-|\n" + "|\n" * 200 + "\n") * 40):             # 작은 표 여럿
        out = mdrender.md_html(text)
        assert out.count("<td") <= mdrender.MD_PAD_MAX + text.count("\n") * 2


def test_rows_past_the_pad_cap_stay_as_text(monkeypatch):
    monkeypatch.setattr(mdrender, "MD_PAD_MAX", 3)
    out = mdrender.md_html("|a|b|c|\n|-|-|-|\n|1|\n|2|3|\n|4|\n끝")
    assert out.count("<tr>") == 3 and "<td>3</td><td></td>" in out and "<p>|4|<br>끝</p>" in out
    assert "<td>4</td><td></td><td></td>" in mdrender.md_html("|a|b|c|\n|-|-|-|\n|4|")         # 글마다 새로 센다
