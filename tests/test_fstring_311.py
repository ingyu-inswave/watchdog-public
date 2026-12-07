"""Python 3.11 이 못 읽는 f-string 을 막는 그물(이슈 #20048).

저장소는 3.11 이상을 약속하는데 개발 머신은 더 새 판이라, 3.12 가 푼 f-string 규칙(PEP 701)을 쓴 줄이 시험을
다 지나고도 3.11 에서는 SyntaxError 로 콘솔을 못 뜨게 한다. `ast.parse(feature_version=(3, 11))` 은 이 꼴을 못 잡아
토큰으로 잰다. 3.11 은 f-string 을 보통 문자열 하나로 먼저 자르므로, 중괄호 안의 식에는 이런 것이 못 들어간다.

- 감싼 f-string 의 따옴표(세 겹이면 세 겹이 그대로 나올 때만)
- 역슬래시 — raw 문자열이나 안쪽 f-string 의 글자에 있어도 마찬가지다
- 주석, 그리고 한 겹 따옴표 안의 줄바꿈

고치는 법은 안쪽 따옴표를 바꾸거나 값을 먼저 변수로 빼는 것이다.
"""
import io
import pathlib
import sys
import tokenize

import pytest

WD = pathlib.Path(__file__).resolve().parent.parent

# 3.11 에는 f-string 토큰이 없다 — 거기서는 파일을 읽는 것 자체가 이 시험이다.
pytestmark = pytest.mark.skipif(sys.version_info < (3, 12), reason="f-string 토큰은 3.12 부터 있다")


def _bad(text):
    """3.11 이 못 읽는 자리 `[(행, 까닭)]`."""
    out, quotes = [], []        # quotes: 지금 열려 있는 f-string 들의 따옴표(바깥부터)
    for t in tokenize.generate_tokens(io.StringIO(text).readline):
        kind = tokenize.tok_name[t.type]
        if kind == "FSTRING_END":
            quotes.pop()
            continue
        # FSTRING_MIDDLE 은 맨 안쪽 f-string 의 글자라 그 바깥 것들에게만 「식 안」이다.
        outer = quotes[:-1] if kind == "FSTRING_MIDDLE" else quotes
        if outer:
            if any(q in t.string for q in outer):
                out.append((t.start[0], "바깥과 같은 따옴표"))
            elif "\\" in t.string:
                out.append((t.start[0], "역슬래시"))
            elif kind == "COMMENT":
                out.append((t.start[0], "주석"))
            elif "\n" in t.string and any(len(q) == 1 for q in outer):
                out.append((t.start[0], "줄바꿈"))
        if kind == "FSTRING_START":
            quotes.append(t.string.lstrip("fFrR"))
    return out


def _is_python(p):
    if p.suffix == ".py":
        return True
    if p.suffix:
        return False
    with open(p, "rb") as f:
        head = f.readline(200)
    return head.startswith(b"#!") and b"python" in head


def _sources():
    got = list(WD.glob("*.py"))
    for d in ("plugins", "server", "bin"):
        got += [p for p in (WD / d).rglob("*") if p.is_file() and _is_python(p)]
    return sorted(got)


def test_sources_read_on_311():
    files = _sources()
    names = {str(p.relative_to(WD)) for p in files}
    assert {"console.py", "bin/issue-log", "server/conf.py", "plugins/google/plugin.py"} <= names   # 훑기가 비지 않았다
    bad = [f"{p.relative_to(WD)}:{row} {why}" for p in files for row, why in _bad(p.read_text(encoding="utf-8"))]
    assert not bad, "Python 3.11 이 못 읽는 f-string — 안쪽 따옴표를 바꾸거나 값을 변수로 빼라:\n" + "\n".join(bad)


@pytest.mark.parametrize("src, why", [
    ('''f"{d["id"]}"''', "바깥과 같은 따옴표"),
    ("""f'{g(f"{d['id']}")}'""", "바깥과 같은 따옴표"),            # 두 겹 바깥의 따옴표
    ('''f"{f"{x}"}"''', "바깥과 같은 따옴표"),
    ('''f"{g('say "hi"')}"''', "바깥과 같은 따옴표"),              # 다른 따옴표 문자열의 속 글자
    (r"""f"{re.sub(r'\s', '', x)}" """, "역슬래시"),
    (r"""f'{f"<b class=\"r\">{x}</b>"}'""", "역슬래시"),           # 안쪽 f-string 의 글자
    ('f"""{x  # 말\n}"""', "주석"),
    ("""f'{g("a"\n"b")}'""", "줄바꿈"),
])
def test_net_catches(src, why):
    assert why in [w for _row, w in _bad(src)]


@pytest.mark.parametrize("src", [
    '''f"{d['id']}"''',
    '''f"a\\n{x}\\t"''',                        # 식 밖의 역슬래시
    '''f"\\"{x}\\""''',
    """f'{g(f"{x}")}'""",
    '''f"""{d["id"]} {g('a')}"""''',            # 세 겹 안의 한 겹
    'f"""{g(\n  x)}"""',
    '''f"{x:>{w}}" "b\\n"''',
    '''rf"\\d{x}"''',
])
def test_net_passes(src):
    assert _bad(src) == []
