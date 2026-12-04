"""화면 CSS 위생 — **주석이 제때 닫히는가.**

이 파일이 있는 이유(2026-08-21, 이슈 #145 라이브 게이트가 실측):
`roadmap._CSS` 의 마커 주석이 `*/` 를 **하나 더** 들고 있었다. CSS 주석은 첫
`*/` 에서 닫히므로 그 뒤 한국어 문장이 **셀렉터로 먹혔고**, 파서는 다음 `{` 까지
집어삼켜 `.track [data-drag]{cursor:grab;touch-action:none;…}` 규칙을 통째로
버렸다. 결과: 로드맵 마커의 드래그 계약이 **한 번도 걸린 적이 없었다**(배포본
computed touch-action = auto).

그물이 이걸 못 봤던 이유가 핵심이다 — pytest 는 `_CSS` 를 **문자열**로만 보고,
`"touch-action:none" in css` 는 버려진 규칙에서도 참이다. 브라우저만 아는 사실
이라 라이브 게이트가 잡았고, 여기서는 그 **서명**(닫히지 않은/두 번 닫힌 주석)을
파일 단위로 훑어 다음번엔 pytest 가 먼저 잡게 한다.

소스 파일을 읽어 훑는다 — 모듈을 import 하면 부수효과가 따라오고, 화면 목록을
손으로 적으면 새 화면이 조용히 빠진다.
"""
import pathlib
import re

from helpers import module_sources, report_name, web_css_files, web_js_files

ROOT = pathlib.Path(__file__).resolve().parent.parent
BLOCK = re.compile(r'"""(.*?)"""', re.S)
RULE = re.compile(r"[.#\[a-zA-Z][^{}\n]*\{[^{}]*:[^{}]*\}", re.S)
# 블록 바로 앞의 대입 이름 — `SHEET_JS = """` 의 `SHEET_JS`.
ASSIGN = re.compile(r"(\w+)\s*=\s*$")

# 반드시 걷혀야 하는 것 — 화면이 늘면 여기 늘리는 게 아니라, 안 걷히는 게
# 생겼을 때 아래 테스트가 빨개져서 알려 주는 자리다.
# `web/sheet.js` 는 web/ 쪽 훑기가 살아 있는지의 표본이다(이슈 #735).
# `web/shell.css` 는 전 화면이 상속하는 공통 CSS(`ui.CSS`)다 — #738 이 ui.py 에서
# 옮겼다. 옛 표본 "ui.py" 를 그대로 두면 ui.py 에 남은 CSS 가 없어 빨개지고, 지우기만
# 하면 가장 큰 본문이 그물 밖으로 조용히 빠진다.
MUST = {"web/shell.css", "plan.py", "roadmap.py", "web/sheet.js"}


def _name(f):
    """보고용 이름 — 관제소 안은 그 상대경로, 개인 플러그인(개인 묶음 `<이름>/`)은
    `watchdog-personal/<이름>/x.py`. 관제소 밖 파일에 `relative_to(ROOT)` 를 걸면 ValueError 로
    스캔 전체가 죽는다(판 C Task 4 — 개인 플러그인의 첫 CSS 본문이 `claude_usage_page.CSS` 다)."""
    return report_name(f)


def _css_blocks():
    """`<style>` 태그로 고르지 마라. 이 저장소에서 **가장 큰 CSS 본문**인
    `ui.CSS` 는 태그 없이 시작하고(지금은 `web/shell.css`, #738), 렌더 시점에 `f"<style>{CSS}</style>"`
    로 감싸진다 — 태그로 거르면 전 화면이 상속하는 그 20KB 가 통째로 그물 밖에
    남는다(독립 리뷰 C1: 그 상태에서 같은 결함을 주입했더니 전건 초록이었다).
    **CSS 규칙처럼 생겼는가**로 고른다."""
    for f in map(pathlib.Path, module_sources()):       # 최상위 + plugins/<이름>/(#929)
        text = f.read_text()
        for m in BLOCK.finditer(text):
            body = m.group(1)
            if "<style>" not in body and len(RULE.findall(body)) < 3:
                continue
            head = ASSIGN.search(text[:m.start()].rstrip())
            yield _name(f), body, bool(head and head.group(1).endswith("_JS")
                                       and "<style>" not in body)
    # web/*.js(이슈 #735) — ui.py 에서 옮긴 셸 스크립트. 파일 하나가 본문 하나이고
    # 전부 JS 라 셋째 값은 True 다(셀렉터 검사는 건너뛴다). 주석 짝 검사는 그대로
    # 먹는다. 8진 이스케이프 검사는 파이썬이 먼저 먹는 글자를 찾는 것이라 .js 에는
    # 안 건다 — raw JS 의 `\b`(단어 경계)가 거짓 빨강이 된다.
    for f in web_js_files():
        body = f.read_text(encoding="utf-8")
        if "<style>" not in body and len(RULE.findall(body)) < 3:
            continue
        yield "web/" + f.name, body, True
    # web/*.css(이슈 #738) — 파일 하나가 CSS 본문 하나다. 셋째 값은 False 라 셀렉터
    # 검사까지 먹는다. 규칙 수로 거르지 않는다 — .css 는 이름이 곧 CSS 라는 뜻이다.
    for f in web_css_files():
        yield "web/" + f.name, f.read_text(encoding="utf-8"), False


def test_the_biggest_css_bodies_are_actually_covered():
    """훑을 게 0 건이면 이 파일은 아무것도 안 지키면서 초록을 낸다. 개수만
    세면 부족하다 — **어느 파일이** 걷혔는지 봐야 `ui.CSS` 처럼 형태가 다른
    본문이 조용히 빠지는 걸 잡는다(독립 리뷰 C1·Minor)."""
    found = {name for name, _, _js in _css_blocks()}
    assert MUST <= found, f"안 걷힌 CSS 본문: {sorted(MUST - found)}"


def test_every_css_comment_opens_and_closes_exactly_once():
    for name, css, _js in _css_blocks():
        rest = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        assert "*/" not in rest, (
            f"{name}: 짝 없는 `*/` — 주석이 앞에서 닫혔고 그 뒤 문장이 셀렉터로 "
            f"먹힌다. 바로 다음 규칙이 통째로 버려진다: "
            f"…{rest[max(0, rest.index('*/') - 60):rest.index('*/') + 90]}…")
        assert "/*" not in rest, f"{name}: 안 닫힌 `/*` — 뒤 규칙이 전부 주석이 된다"


def test_no_rule_body_swallowed_a_sentence():
    """주석 밖 텍스트가 셀렉터 자리에 서 있으면 그 규칙은 죽는다. 균형이 맞아도
    (`/*` 를 아예 안 연 채 문장만 놓는 경우) 같은 사고가 나므로 따로 본다.

    **`*_JS` 상수는 건너뛴다**(이슈 #522, 독립 리뷰 I2). 한 줄 객체 리터럴
    (`{ path: href, icon: iconOf(a) }`)이 CSS 규칙과 같은 모양이라 위 판정을
    통과하는데, 셀렉터 검사에 걸면 한글이 든 JS 문자열마다 거짓 빨강이 난다.
    **건너뛰는 것은 이 검사 하나뿐이다** — 주석 짝·8진 이스케이프는 JS 본문에도
    그대로 먹는다(처음엔 `_css_blocks()` 에서 걸렀다가 JS 13개·89KB 가 그 둘에서
    같이 빠졌다)."""
    for name, css, is_js in _css_blocks():
        if is_js:
            continue
        body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        body = body.replace("<style>", "").replace("</style>", "")
        for sel in re.findall(r"(?:^|[};])\s*([^{};]+)\{", body):
            sel = sel.strip()
            if not sel or sel.startswith("@"):
                continue
            assert not re.search(r"[가-힣]", sel), (
                f"{name}: 셀렉터 자리에 한국어 문장이 있다 — 이 규칙은 파서가 "
                f"버린다: {sel[:90]!r}")


# 파이썬이 CSS 보다 **먼저 먹는** 꼴 — 홑 백슬래시 + (8진 숫자 | a·b·f·v).
# 8진만 잡으면 절반이다: CSS 의 줄바꿈 관용구 백슬래시+a 와 b·f·v 도 파이썬이
# 제어문자로 바꿔 같은 결함을 낸다(실측: 백슬래시+a → U+0007). 16진 CSS
# 이스케이프(백슬래시+A0)는 파이썬이 안 먹고 그대로 남으므로 여기 안 넣는다 —
# 넣으면 정상 CSS 를 빨갛게 만든다. 앞의 부정 룩비하인드는 이미 이스케이프된
# 백슬래시(JS 정규식의 \\d 같은 것)를 걸러 낸다.
OCTAL_ESCAPE = re.compile(r"(?<!\\)\\[0-7abfv]")


def test_no_css_body_smuggled_an_octal_escape():
    """CSS 이스케이프(백슬래시 + 25B6 꼴)를 **raw 아닌 파이썬 문자열**에 적으면
    파이썬이 백슬래시 다음 숫자를 8진 이스케이프로 먼저 먹는다 — 그 다섯 글자가
    U+0015 + 글자 "B6" 이 되어, 브라우저엔 삼각형 대신 제어문자 두부 옆에 "B6" 이
    뜬다(이슈 #390 보정 6 · 라이브 실측: 접이 머리마다 두부 옆 "B8"·"BE" 였다).

    **어디를 보느냐가 이 그물의 전부다.** `_css_blocks()` 는 소스 *글자*를 준다
    (모듈을 import 하면 부수효과가 따라오므로 파일을 읽는다). 그래서 소스의
    `content:"\\25B6"` 은 파싱된 제어문자가 아니라 백슬래시·2·5·B·6 **다섯
    글자**다 — 제어문자를 세는 서명은 이 결함에 영원히 초록이다(독립 리뷰 C-1,
    2026-09-07: 결함을 주입하고 이 파일을 돌렸더니 그대로 통과했다).

    그래서 **소스에 적힌 꼴**을 잡는다. 서명 둘을 함께 두는 이유는 잡는 게 서로
    달라서다: `OCTAL_ESCAPE` 는 소스에 적은 이스케이프를(진짜 재발 경로 — 8진
    숫자와 a·b·f·v 둘 다),
    제어문자 검사는 누가 파싱된 제어문자를 그대로 붙여넣은 경우를 본다.
    글자로 적으면(`content:"▶"`) 둘 다 애초에 안 생긴다."""
    smuggled = [(name, m.group(0), body[max(0, m.start() - 30):m.start() + 8])
                for name, body, _js in _css_blocks()
                if not name.startswith("web/")          # 파이썬을 안 거친다(#735)
                for m in OCTAL_ESCAPE.finditer(body)]
    assert not smuggled, (
        "CSS 본문에 홑 백슬래시 + 8진 숫자 — 파이썬이 CSS 보다 먼저 먹는다. "
        f"글자 자체를 넣어라: {smuggled}")

    literal = []
    for name, body, _js in _css_blocks():
        if name.startswith("web/"):     # web/ 의 제어문자는 test_web_assets 가 잰다
            continue
        for ch in sorted(set(body)):
            if ord(ch) < 0x20 and ch not in "\n\t\r":
                literal.append((name, f"U+{ord(ch):04X}"))
    assert not literal, f"CSS 본문에 제어문자를 그대로 붙여넣었다: {literal}"


def test_btn_rule_itself_kills_link_underline():
    """`a.btn`(달력 「오늘·업무·개인」·로드맵 ◀▶) 에 밑줄이 그어졌다(이슈 #695 F)
    — `a.row`·`a.pill` 은 지우는데 `.btn{` 본체만 빠져 있었다. 파일 전체에서
    `text-decoration:none` 을 찾으면 그 두 규칙이 대신 초록을 내므로, **`.btn{`
    규칙 본문 안**에서만 찾는다."""
    src = (ROOT / "web" / "shell.css").read_text(encoding="utf-8")   # #738 이 ui.py 에서 옮겼다
    m = re.search(r"\n\.btn\{([^}]*)\}", src)
    assert m, "web/shell.css 에 `.btn{` 규칙이 없다"
    assert "text-decoration:none" in m.group(1), ".btn{} 본문에 text-decoration:none 이 없다"
