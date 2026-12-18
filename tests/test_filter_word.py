"""화면 글 「거르기」 0(이슈 #20485 6-1 판단 80) — 화면에 보이는 글·안내 글·이름·툴팁·키 표 설명은 「필터」다. 코드 이름·주석은 대상이 아니다."""
import ast
import pathlib
import re

import iconwords
import keytable
import ui

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKIP = {"tests", "docs", "specs", "plans", ".claude", ".worktrees", ".superpowers", "node_modules", "evidence"}
WORD = re.compile(r"거르기|거른|거르는|걸러|(?<![가-힣])거를")   # 「거를」만 낱말 첫머리 — 「근거를」「트리거를」은 아니다
# 화면에 나오지 않는 개발자용 글(까닭 글·예외 글·로그) — (파일, 최상위 대입 이름 또는 글 조각, 까닭)
ALLOW_ASSIGN = {("ui.py", "PHONE_TOP"), ("ui.py", "_ISSUES_TOP")}   # 폰 머리 표의 「까닭」 열은 시험 실패 글에만 나온다
ALLOW_TEXT = (
    ("ui.py", "거르기 칸 키는", "filter_box 인자 검사 ValueError — 개발자 글"),
    ("ui.py", "거르기 칸 목록 뿌리는", "filter_box 인자 검사 ValueError — 개발자 글"),
    ("sessionlist.py", "거르기 전체 수 못 셈", "stderr 로그 — 화면 글 아님"),
)


def _files(suffix):
    for p in ROOT.rglob("*" + suffix):
        if not (set(p.relative_to(ROOT).parts) & SKIP):
            yield p


def _py_hits():
    """python 문자열 상수(docstring 제외) 가운데 낱말을 든 것 — 안에 인라인으로 든 JS·CSS 의 `/* */` 주석 글은 뺀다."""
    out = []
    for p in _files(".py"):
        rel = str(p.relative_to(ROOT))
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        doc = set()
        for n in ast.walk(tree):
            if (isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body
                    and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)):
                doc.add(id(n.body[0].value))
        for top in tree.body:
            names = {t.id for t in getattr(top, "targets", []) if isinstance(t, ast.Name)}
            if isinstance(top, ast.AnnAssign) and isinstance(top.target, ast.Name):
                names.add(top.target.id)
            if any((rel, nm) in ALLOW_ASSIGN for nm in names):
                continue
            for n in ast.walk(top):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc:
                    s = re.sub(r"/\*.*?\*/", "", n.value, flags=re.S)
                    if WORD.search(s) and not any(rel == f and frag in s for f, frag, _why in ALLOW_TEXT):
                        out.append(f"{rel}:{n.lineno}")
    return out


def _js_strings(src):
    """JS 소스의 따옴표 글(주석 밖) — (줄 번호, 글). 정규식 리터럴은 따로 거르지 않는다."""
    i, n, line, out = 0, len(src), 1, []
    while i < n:
        c = src[i]
        if c == "\n":
            line += 1
        elif src.startswith("//", i):
            while i < n and src[i] != "\n":
                i += 1
            continue
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            line += src.count("\n", i, j)
            i = j
            continue
        elif c in "'\"`":
            j, start = i + 1, line
            while j < n and src[j] != c and not (c != "`" and src[j] == "\n"):
                j += 2 if src[j] == "\\" else 1
            out.append((start, src[i + 1:j]))
            line += src.count("\n", i, j)
            i = j
        i += 1
    return out


def _js_hits():
    return [f"{p.relative_to(ROOT)}:{ln}" for p in _files(".js")
            for ln, s in _js_strings(p.read_text(encoding="utf-8")) if WORD.search(s)]


def test_no_filter_word_in_product_string_literals():
    assert _py_hits() + _js_hits() == []


def test_shared_box_and_zero_say_filter():
    html = ui.filter_box("설정", "항목", q="x") + ui.filter_zero("설정 항목이", "x")
    assert "거르기" not in html
    assert 'placeholder="설정 필터"' in html and 'aria-label="필터 글 지우기"' in html


def test_key_table_and_icon_words_say_filter():
    rows = list(keytable.ROWS) + [r for _t, rs in keytable.FOLDS for r in rs]
    assert not [r.d for r in rows if "거르기" in r.d + r.more + r.where]
    assert next(r for r in keytable.ROWS if r.keys == ("f",)).d == "이 화면의 필터 칸으로"
    assert not [k for k, v in iconwords.ICONS.items() if any("거르기" in w for w in v)]
