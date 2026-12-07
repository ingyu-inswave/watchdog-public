"""화면 CSS 의 맨 클래스 이름이 코드 색칠(pygments) 토큰 이름과 겹치지 않는다(이슈 #20023).

pygments 는 토큰마다 `<span class="ni">` 같은 짧은 이름을 붙인다. 화면 CSS 가 같은 이름을 맨 클래스로
쓰면(`.ni{display:none;position:fixed}` — 새 이슈 판) 그 규칙이 코드 칸 글자에 그대로 걸린다. 마크다운의
`#731` 이 그렇게 사라졌다."""
import re

import pytest
from helpers import web_css_files

# 겹쳐도 글자를 숨기거나 옮기지 않는 이름. 새로 더하지 말고 선택자를 좁혀라(`form.ni` 처럼).
ALLOWED = {
    "l": "diff·코드 줄 상자 — 여백과 white-space 만 정한다(토큰은 이름 없는 Literal 하나)",
    "sc": "세션 대화 패널 — CSS 변수만 정한다(토큰은 String.Char)",
}

_BARE = re.compile(r"\.([A-Za-z][\w-]*)(?:::?[\w-]+(?:\([^()]*\))?)*")


def bare_classes(css):
    """클래스 하나로만 된 선택자(`.x`, `.x:hover`) → 그 규칙 선언들. `form.x`·`.a .x`·`.x.on` 은 안 센다."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out = {}
    for sels, decl in re.findall(r"([^{};]+)\{([^{}]*)\}", css):
        for sel in sels.split(","):
            m = _BARE.fullmatch(sel.strip())
            if m:
                out.setdefault(m.group(1), []).append(decl)
    return out


def token_names():
    token = pytest.importorskip("pygments.token")
    return {v for v in token.STANDARD_TYPES.values() if v}


def test_bare_classes_reads_only_single_class_selectors():
    css = "/* .x{} */.ni{a:b}@media (x:y){\n  .l,form.sc{c:d}}.nv.on{e:f}.a .nb{g:h}.k:hover{i:j}"
    assert set(bare_classes(css)) == {"ni", "l", "k"}


def test_web_css_does_not_take_pygments_token_names():
    names = token_names()
    assert "ni" in names
    hits = {f"{p.name} .{c}" for p in web_css_files()
            for c in bare_classes(p.read_text(encoding="utf-8")) if c in names and c not in ALLOWED}
    assert not hits, f"코드 색칠 토큰과 이름이 겹친다 — 선택자를 좁혀라: {sorted(hits)}"


def test_allowed_names_never_hide_or_move_text():
    """허용 목록의 이유가 계속 참인지 — 글자를 숨기거나 자리·크기를 바꾸는 선언이 들어오면 빨개진다."""
    bad = re.compile(r"(?:^|;)\s*(display|position|visibility|opacity|font|font-size|float)\s*:")
    for p in web_css_files():
        rules = bare_classes(p.read_text(encoding="utf-8"))
        for c in ALLOWED:
            for decl in rules.get(c, []):
                assert not bad.search(decl), f"{p.name} .{c}{{{decl}}}"
