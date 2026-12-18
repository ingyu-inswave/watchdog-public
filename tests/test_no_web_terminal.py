"""웹 터미널(ttyd 8098) 단추가 되살아나지 않게 지키는 그물(이슈 #2395).

ttyd-term 은 2026-11-14 부터 꺼져 있고 다시 켜지 않는다 — 화면의 「터미널」·터미널 「답하기」 단추는 전부 죽은 링크였다.
그 주소를 짓던 한 자리 `issues.resume_href` 를 걷었고, 제품 코드(.py·.js — 시험·spec 과 `.claude/`·`.worktrees/` 는 뺀다) 어디에도
`:8098` 주소가 없어야 한다. 팀 서버 기본 포트(`server/conf.py` 의 `DEFAULT_PORT = 8098`)는 주소 꼴(`:8098`)이 아니라 걸리지
않는다.
"""
import os

import issues

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SKIP_TOP = {"tests", "specs", ".claude", ".worktrees", ".git", "node_modules", "__pycache__"}
_SKIP_ANY = {"tests", "__pycache__", "node_modules"}


def test_resume_href_is_gone():
    assert not hasattr(issues, "resume_href")
    with open(os.path.join(HERE, "issues.py"), encoding="utf-8") as f:
        assert "resume_href" not in f.read()


def test_no_product_file_builds_a_terminal_address():
    bad = []
    for dirpath, dirnames, filenames in os.walk(HERE):
        rel = os.path.relpath(dirpath, HERE)
        top = rel.split(os.sep)[0]
        if rel == ".":
            dirnames[:] = [d for d in dirnames if d not in _SKIP_TOP]
        else:
            dirnames[:] = [d for d in dirnames if d not in _SKIP_ANY]
        if top in _SKIP_TOP:
            continue
        for name in filenames:
            if not name.endswith((".py", ".js")):
                continue
            path = os.path.join(dirpath, name)
            try:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
            except (OSError, UnicodeDecodeError):
                continue
            if ":8098" in text:
                bad.append(os.path.relpath(path, HERE))
    assert bad == []


def test_now_line_terminal_hints_name_the_cli_way():
    """리뷰 m3 — 지금 줄의 「터미널에서 확인」은 옆의 웹 터미널 [답하기]·[터미널] 단추를 가리켰다. 단추가 걷혔으니 터미널을
    말하는 글은 PC 터미널에서 붙는 길(`claude attach`)을 적는다."""
    import sessionchat
    said = {k: v for k, v in sessionchat.NOW_TEXT.items() if "터미널" in v}
    assert set(said) == {"held", "wait", "perm_term"}
    assert all("claude attach" in v for v in said.values()), said
