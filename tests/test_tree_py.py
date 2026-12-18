"""`helpers.tree_py` — 저장소를 걷는 시험이 원래 체크아웃 안 다른 세션의 워크트리를 읽지 않는다(이슈 #20536)."""
from helpers import tree_py


def _tree(root):
    for rel in ("a.py", "plugins/p/b.py", "web/c.js", ".claude/worktrees/x/a.py", ".worktrees/y/a.py",
                "node_modules/n/d.py", "plugins/p/__pycache__/e.py"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("", encoding="utf-8")


def test_skips_other_sessions_worktrees(tmp_path):
    _tree(tmp_path)
    assert [p.relative_to(tmp_path).as_posix() for p in tree_py(tmp_path)] == ["a.py", "plugins/p/b.py"]


def test_still_reads_when_the_root_is_itself_a_worktree(tmp_path):
    """절대 경로로 가르면 여기서 빈 목록이 되어 시험들이 헛돈다."""
    root = tmp_path / ".claude" / "worktrees" / "mine"
    _tree(root)
    assert [p.relative_to(root).as_posix() for p in tree_py(root)] == ["a.py", "plugins/p/b.py"]
