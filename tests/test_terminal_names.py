"""터미널 붙기 링크의 이름(이슈 #1116, spec `specs/2026-10-15-console-flow-1113-design.md` §4.2 f4).

같은 터미널 붙기 링크가 화면마다 「이어하기」로 남으면 한 클릭이 두 이름을 갖는다. 그래서 이름을 누르면 일어나는 일로
맞춘다 — 그냥 붙으면 「터미널」, 물음(질문 카드·권한 요청)에 답하러 붙으면 「답하기」.

웹 터미널 붙기 링크 자체는 걷었다(이슈 #2395 — 그물은 `tests/test_no_web_terminal.py`). 남은 것은 두 가지다.
- 세션 대화 상태 안내 글이 옛 이름을 쓰지 않는다.
- 소스: 제품 코드(.py 의 문자열 상수 — docstring 은 뺀다 — 와 web/*.js, 사용자 가이드 html)에 「이어하기」가 없다."""
import ast
import glob
import os

import sessionchat
import sessionsteps

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORD = "이어하기"
_SKIP = ("__pycache__", "tests", "evidence", "docs", "specs", "plans", ".git", "node_modules",
         ".claude", ".worktrees")      # 원래 체크아웃 안 다른 세션의 워크트리(이슈 #20536)


def test_session_chat_status_hints_say_terminal():
    # 이슈 #2112: 승인 대기는 터미널 길이다(질문 카드는 대화 면 답)
    s = sessionchat.NOW_TEXT["held"]
    assert "터미널에서" in s and WORD not in s, s
    assert "대화 면에서 답합니다" in sessionsteps.CARD_NOTE and WORD not in sessionsteps.CARD_NOTE


def _strings(path):
    """docstring 을 뺀 문자열 상수(f-string 조각 포함) — 주석과 설명 글은 옛 이름을 말할 수 있다."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                docs.add(id(body[0].value))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def test_no_product_string_says_resume_for_the_terminal_link():
    bad = []
    for dirpath, dirnames, filenames in os.walk(HERE):
        dirnames[:] = [d for d in dirnames if d not in _SKIP]
        for f in filenames:
            p = os.path.join(dirpath, f)
            if f.endswith(".py"):
                if any(WORD in s for s in _strings(p)):
                    bad.append(os.path.relpath(p, HERE))
            elif f.endswith(".js") and os.path.basename(dirpath) == "web":
                if WORD in open(p, encoding="utf-8").read():
                    bad.append(os.path.relpath(p, HERE))
    # 사용자 가이드(관제소 문서 화면에 그대로 실린다)
    for p in glob.glob(os.path.join(HERE, "docs", "console-guide*.html")):
        if WORD in open(p, encoding="utf-8").read():
            bad.append(os.path.relpath(p, HERE))
    assert bad == []
