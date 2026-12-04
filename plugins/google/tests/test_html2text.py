#!/usr/bin/env python3
"""`html2text.html_to_text` 그물.

이 부품의 호출처는 여럿이라(watchdog 콘솔 + 셸 세션) 회귀 하나가 여러 곳을
같이 깨뜨린다. 그래서 개별 동작뿐 아니라 **원본 사슬과의 동등성**까지 잰다 —
`ORIGINAL_CHAIN` 은 `watchdog/assist.py:strip_html`(지금은 `plugins/google/assist.py`) 에서 옮겨 오기 직전 모습을
박제한 것이고, 승격이 "옮기기"였지 "고치기"가 아니었다는 증거다.

    python3 tools/watchdog/plugins/google/tests/test_html2text.py   # 단독
    (관제소 `bin/claude-test` 의 pytest 레인도 이 파일을 모은다 — 판 F 에서 옮겨 왔다)
"""
import html
import os
import re
import subprocess
import sys
import tempfile
import unittest

# 부품은 이 파일 기준 `../gapi` 에 산다(판 F — 옛 자리 `tools/lib/html2text.py` 는 심링크).
_GAPI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi")
sys.path.insert(0, _GAPI)
from html2text import html_to_text  # noqa: E402

MODULE_PATH = os.path.join(_GAPI, "html2text.py")


def ORIGINAL_CHAIN(text):
    """승격 전 `assist.strip_html` 을 **의미 동일하게** 옮겼다(주석을 빼고,
    원본에 리터럴 바이트로 있던 NBSP 를 `\\xa0` 이스케이프로 다시 썼다).
    손대지 마라 — 이 함수가 변하면 동등성 검사가 스스로를 통과시키는 거울이
    된다."""
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>|</h[1-6]>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\s*\n\s*(\n\s*)+", "\n\n", text)
    return text.strip()


# 대표 표본 — 승격 근거가 된 네 갈래(관제소 HTML·메일 본문·로컬 산출물·docx
# XML)에서 실제로 문제가 됐던 모양을 한 덩어리에 모았다.
SAMPLE = """<!doctype html>
<html><head>
  <style>.card{color:#fff}  .b{}</style>
  <script>var t="</p>"; evil(&quot;x&quot;);</script>
</head>
<body>
  <h2>이슈&nbsp;#347</h2>
  <div class="card"><p>야간&nbsp;풀테스트 &lt;실패&gt;</p>
  첫째<br>둘째<br/>셋째</div>
  <table><tr><td>A</td><td>B&amp;C</td></tr>
  <tr><td>D</td></tr></table>
  <ul><li>하나</li><li>둘</li></ul>


  <w:t xml:space="preserve">docx 조각</w:t>
</body></html>"""


class TestBehavior(unittest.TestCase):
    def test_script_and_style_contents_removed(self):
        """태그만 벗기면 코드가 본문으로 둔갑한다 — 내용째 지우는지."""
        out = html_to_text(
            "<style>.a{color:red}</style><script>evil()</script><p>본문</p>")
        self.assertNotIn("evil", out)
        self.assertNotIn("color:red", out)
        self.assertIn("본문", out)

    def test_multiline_script_and_style_removed(self):
        """**여러 줄짜리**도 내용째 지워야 한다 — `(?is)` 의 `s` 가 그 일을
        한다. 한 줄 표본만 재면 `s` 를 떼도 그물이 통과한다(변이 실측 M1):
        실제 HTML 의 script/style 은 거의 항상 여러 줄이라 그때만 새는 구멍이
        가장 위험하다."""
        out = html_to_text(
            "<script>\nvar a = 1;\nevil();\n</script>"
            "<style>\n.a { color: red }\n</style><p>본문</p>")
        self.assertNotIn("evil", out)
        self.assertNotIn("var a", out)
        self.assertNotIn("color", out)
        self.assertIn("본문", out)

    def test_block_end_tags_become_newline(self):
        """끝태그가 줄을 나눈다. **여는 태그는 공백이 되므로 다음 줄이 공백
        하나로 시작한다** — 원본의 실제 동작이고 접기 정규식(`\\s*\\n\\s*` 은
        줄이 둘 이상일 때만 문다)이 그걸 안 지운다. 눈에 거슬려도 고치지
        마라: 이 한 칸까지가 옮겨 온 계약이다(`<br>` 만 여는 짝이 없어 깨끗)."""
        for frag, want, why in (("첫<br>둘", "첫\n둘", "br"),
                                ("첫<br />둘", "첫\n둘", "br 자기닫힘"),
                                ("<p>첫</p><p>둘</p>", "첫\n 둘", "/p"),
                                ("<div>첫</div><div>둘</div>", "첫\n 둘", "/div"),
                                ("<li>첫</li><li>둘</li>", "첫\n 둘", "/li"),
                                ("<tr>첫</tr><tr>둘</tr>", "첫\n 둘", "/tr"),
                                ("<h3>첫</h3><h3>둘</h3>", "첫\n 둘", "/h3")):
            with self.subTest(why=why):
                self.assertEqual(html_to_text(frag), want)

    def test_inline_tags_do_not_become_newline(self):
        """`<span>`·`</b>` 는 줄을 나누지 않는다 — 공백일 뿐이다."""
        self.assertEqual(html_to_text("<b>가</b><span>나</span>"), "가 나")

    def test_uppercase_block_end_tags_become_newline(self):
        """끝태그도 대소문자를 안 가린다(`(?i)`). Outlook 이 생성하는 메일
        HTML 이 대문자 태그를 쏟고 메일 본문이 이 함수의 운영 호출처라,
        이게 빠지면 본문이 통째로 한 줄로 뭉친다."""
        self.assertEqual(html_to_text("<P>첫</P><P>둘</P>"), "첫\n 둘")
        self.assertEqual(html_to_text("첫<BR>둘"), "첫\n둘")
        for frag in ("<DIV>가</DIV><DIV>나</DIV>", "<LI>가</LI><LI>나</LI>",
                     "<TR>가</TR><TR>나</TR>", "<H2>가</H2><H2>나</H2>"):
            with self.subTest(frag=frag):
                self.assertIn("\n", html_to_text(frag))

    def test_entities_unescaped(self):
        self.assertEqual(html_to_text("A&amp;B"), "A&B")
        self.assertEqual(html_to_text("&lt;tag&gt;"), "<tag>")
        # &nbsp; 는 해제되면 \xa0 이고, 마지막 접기가 보통 공백으로 만든다.
        self.assertEqual(html_to_text("안내&nbsp;사항"), "안내 사항")

    def test_entity_unescape_runs_after_tag_strip(self):
        """순서가 뒤집히면 `&lt;script&gt;` 가 진짜 태그로 되살아난다."""
        self.assertEqual(html_to_text("&lt;script&gt;evil()&lt;/script&gt;"),
                         "<script>evil()</script>")

    def test_remaining_tags_stripped(self):
        out = html_to_text('<div class="a" data-x="<">가</div>')
        self.assertNotIn("<", out)
        self.assertNotIn("class", out)

    def test_whitespace_collapsed(self):
        self.assertEqual(html_to_text("가 \t\xa0 나"), "가 나")
        # 빈 줄 3개 이상은 2개로 접힌다(문단 경계는 남긴다).
        self.assertEqual(html_to_text("가<br><br><br><br>나"), "가\n\n나")

    def test_stripped_at_edges(self):
        self.assertEqual(html_to_text("  <p>가</p>  "), "가")

    def test_empty_input(self):
        self.assertEqual(html_to_text(""), "")


class TestParity(unittest.TestCase):
    """승격은 옮기기였지 고치기가 아니다 — 원본 사슬과 글자까지 같아야 한다."""

    CASES = (
        SAMPLE,
        "",
        " ",
        "평문에 태그가 없다",
        "<script src=x></script>",
        "<script>\nvar a=1;\nevil();\n</script>본문",
        "<style>\n.a{color:red}\n</style>본문",
        "<SCRIPT>A</SCRIPT><STYLE>B</STYLE>",
        # 끝태그 정규식의 `(?i)` 를 재는 유일한 표본 — 대문자는 이론이 아니라
        # Outlook 이 생성하는 메일 HTML 의 일상이고, 메일 본문이 이 함수의
        # 실제 운영 호출처다. 빼면 그 플래그를 아무것도 안 잰다(리뷰 I4).
        "<P>첫</P><P>둘</P><BR>셋",
        "<DIV>가</DIV><LI>나</LI><TR>다</TR><H2>라</H2>",
        "<script>a</script>중간<script>b</script>",
        "미닫힌 <script>evil()",
        "<p>가</p>\n\n\n<p>나</p>",
        "a &amp;amp; b",
        "&nbsp;&nbsp;&nbsp;",
        "<br><br><br>",
        "<h1>1</h1><h6>6</h6><h7>7</h7>",
        "<!-- 주석 -->본문",
        "a < b 그리고 c > d",
        "<div\n class='x'\n>줄바꿈 든 태그</div>",
    )

    def test_same_output_as_original_chain(self):
        for i, case in enumerate(self.CASES):
            with self.subTest(i=i, case=case[:40]):
                self.assertEqual(html_to_text(case), ORIGINAL_CHAIN(case))

    def test_sample_is_actually_exercising_the_chain(self):
        """표본이 빈 문자열이나 무변환이면 동등성 검사가 아무것도 안 잰다."""
        out = html_to_text(SAMPLE)
        self.assertNotEqual(out.strip(), "")
        self.assertNotEqual(out, SAMPLE)
        self.assertNotIn("evil", out)       # script 내용
        self.assertNotIn(".card", out)      # style 내용
        self.assertIn("B&C", out)           # 엔티티
        self.assertIn("docx 조각", out)     # 네임스페이스 태그도 벗겨진다
        for tag in ("<html", "<div", "<table", "<w:t", "<!doctype"):
            self.assertNotIn(tag, out.lower())
        # 남은 `<` 는 **본문**이어야 한다 — `&lt;실패&gt;` 가 태그 제거 뒤에
        # 풀린 결과다(순서가 뒤집혔으면 이게 태그로 먹혀 사라진다).
        self.assertIn("<실패>", out)


class TestCli(unittest.TestCase):
    """세션이 셸에서 부르는 길 — 여기가 막히면 즉석 re.sub 로 되돌아간다."""

    def _run(self, args, stdin=""):
        return subprocess.run([sys.executable, MODULE_PATH] + args,
                              input=stdin, capture_output=True, text=True)

    def _run_bytes(self, stdin_bytes, env_extra):
        env = dict(os.environ)
        env.update(env_extra)
        return subprocess.run([sys.executable, MODULE_PATH],
                              input=stdin_bytes, capture_output=True, env=env)

    def test_stdin_survives_undecodable_bytes(self):
        """stdin 은 **바이트로 읽고 replace 로 푼다** — `sys.stdin.read()` 는
        로케일의 에러 핸들러를 타서 `C.UTF-8` 에선 통과하고
        `ko_KR.UTF-8`·`en_US.UTF-8` 에선 깨진 바이트 하나에 죽었다(실측).

        재현 레버는 로케일이 아니라 `PYTHONIOENCODING` 이다 — 로케일 이름은
        머신마다 있고 없고가 갈려서, 그걸로 재면 없는 머신에서 조용히 건너뛴다
        (검사 안 함이 통과로 둔갑). 이건 어디서나 같게 발화한다."""
        r = self._run_bytes(b"<p>\xed\x95\x9c\xea\xb8\x80 \xff\xfe</p>",
                            {"PYTHONIOENCODING": "utf-8:strict"})
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertIn("한글", r.stdout.decode("utf-8", "replace"))

    def test_stdin_locale_independent(self):
        """파일 인자 경로(`errors="replace"`)와 stdin 경로의 정책이 같은지 —
        로케일을 바꿔도 같은 답이 나와야 한다. 없는 로케일은 리눅스가 C 로
        떨어뜨리므로 이 검사는 어디서나 돈다(결과가 셋 다 같기만 하면 된다)."""
        raw = b"<p>\xed\x95\x9c\xea\xb8\x80 \xff\xfe</p>"
        outs = set()
        for loc in ("C.UTF-8", "en_US.UTF-8", "ko_KR.UTF-8"):
            r = self._run_bytes(raw, {"LANG": loc, "LC_ALL": loc})
            self.assertEqual(r.returncode, 0,
                             f"{loc}: {r.stderr.decode('utf-8', 'replace')}")
            outs.add(r.stdout)
        self.assertEqual(len(outs), 1, f"로케일마다 답이 달랐다: {outs}")

    def test_stdin(self):
        r = self._run([], "<p>가&amp;나</p>")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "가&나")

    def test_file_argument(self):
        with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8",
                                         delete=False) as f:
            f.write(SAMPLE)
            path = f.name
        try:
            r = self._run([path])
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stdout.rstrip("\n"), html_to_text(SAMPLE))
        finally:
            os.unlink(path)

    def test_too_many_arguments_is_usage_error(self):
        r = self._run(["a", "b"])
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage", r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
