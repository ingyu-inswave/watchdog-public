"""조정 이슈의 하위 이슈를 「조각」으로 부르지 않는다(이슈 #1952) — 이름의 정본은 GLOSSARY.md 「조정 하위 이슈」.

사람이 읽는 글만 잰다. 주석과 docstring 은 옛 이름 그대로 두기로 했고(결정 1952.2), 프로그램이 읽는 글자
(`[조각 #N 발견]` 줄머리, 원장 표의 「조각」 칸)는 남는다."""
import ast
import os
import re

import pytest

import coord
import ledger

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEEP = re.compile(r"\[조각 #|\| 조각 \||「조각」|조각 칸은 #번호")


def _read(*p):
    with open(os.path.join(WD, *p), encoding="utf-8") as f:
        return f.read()


def _left(text):
    return [ln.strip()[:120] for ln in KEEP.sub("", text).splitlines() if "조각" in ln]


@pytest.mark.parametrize("path", ["prompts/coordinator.md", "docs/coordinator.md", "docs/coordinator-guide.html"])
def test_coordinator_texts_use_the_new_name(path):
    if not os.path.isfile(os.path.join(WD, path)):
        pytest.skip("공개판에는 없다")
    text = re.sub(r'alt="[^"]*"|data:image/[^"]*', "", _read(path))      # 캡처 속 글자를 옮긴 alt 는 옛 이름 그대로다
    assert "조정 하위 이슈" in text
    assert _left(text) == []


@pytest.mark.parametrize("path", ["coord.py", "ledger.py", "disposition.py", "diagnose.py", "resvact.py",
                                  "bin/coord-launch", "bin/coord-approve"])
def test_coordinator_messages_use_the_new_name(path):
    tree = ast.parse(_read(path))
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    said = [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]
    allowed = {coord.FINDING_RE.pattern, ledger.COLUMNS[0]}
    assert [s for s in said if s not in allowed and _left(s)] == []


def test_the_machine_read_words_stay():
    assert ledger.COLUMNS[0] == "조각"
    assert coord.FINDING_RE.match("[조각 #12 발견] 요지").group(1) == "12"
