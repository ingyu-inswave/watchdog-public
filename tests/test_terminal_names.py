"""터미널 붙기 링크의 이름(이슈 #1116, spec `specs/2026-10-15-console-flow-1113-design.md` §4.2 f4).

같은 터미널 붙기 링크가 화면마다 「이어하기」로 남으면 한 클릭이 두 이름을 갖는다. 그래서 이름을 누르면 일어나는 일로
맞춘다 — 그냥 붙으면 「터미널」, 물음(질문 카드·권한 창)에 답하러 붙으면 「답하기」.

두 겹으로 지킨다.
- 렌더: 이슈 상세 세션 행, `/sessions` 이슈 없는 행·질문 카드, 세션 대화 상태 안내, 작업 흐름 목록.
- 소스: 제품 코드(.py 의 문자열 상수 — docstring 은 뺀다 — 와 web/*.js, 사용자 가이드 html)에 「이어하기」가 없다."""
import ast
import glob
import os

import pytest

import console
import issues
import sessionchat
import sessionsteps

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORD = "이어하기"
_SKIP = ("__pycache__", "tests", "evidence", "docs", "specs", "plans", ".git", "node_modules")


def _srow(bg_id="abc12345"):
    return {"tmux": "sess-1", "bg_id": bg_id, "created": "2026-08-21T09:00:00", "claude_sid": "", "model": "opus",
            "effort": "", "ctx_max": 70, "auto_next": 0, "notify": 0, "skip_perms": 0}


@pytest.mark.parametrize("state,name", [("working", "터미널"), ("done", "터미널"), ("blocked", "답하기")])
def test_issue_detail_session_row_names_the_terminal_link(state, name):
    agents = {"abc12345": {"id": "abc12345", "state": state, "kind": "background", "sid": "s1"}}
    html = issues._session_row(1, "T", _srow(), agents, "https://tower", "이슈")
    assert f'<span class="msr" aria-hidden="true">terminal</span> {name}</a>' in html
    assert WORD not in html


def test_issue_detail_session_row_unknown_agents_is_terminal():
    html = issues._session_row(1, "T", _srow(), None, "https://tower", "이슈")
    assert '<span class="msr" aria-hidden="true">terminal</span> 터미널</a>' in html


def test_session_chat_status_hints_say_terminal():
    # 이슈 #2112: 승인 대기는 터미널 길이고, 팀 모드 질문 카드는 관제소 답을 못 받아 터미널에서 답한다(판 2 — 개인 모드는 대화 면 답)
    for s in (sessionchat.NOW_TEXT["held"], sessionchat.CARD_NOTE_TERM):
        assert "터미널에서" in s and WORD not in s, s
    assert "대화 면에서 답합니다" in sessionsteps.CARD_NOTE and WORD not in sessionsteps.CARD_NOTE


def test_agent_card_terminal_link(monkeypatch):
    monkeypatch.setattr(console, "ttyd_base", lambda: "https://tower")
    card = console._agent_card({"id": "0a1b2c3d", "sid": "", "kind": "background", "name": "n",
                                "state": "working", "cwd": "/x"}, "tok")
    assert "terminal</span> 터미널</a>" in card and WORD not in card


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
