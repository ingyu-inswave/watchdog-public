"""세션 CLI 는 DB 를 열지 않는다 — 폴백 함수 밖에서는(이슈 #1153 Task 8, 하위 설계 2 의 8절).

팀 모드에서 세션 CLI 는 개인 DB 가 없는 장비에서도 돈다. 콘솔에 HTTP 로 부탁하는 길만 쓰고,
DB 를 직접 여는 길은 개인 모드 폴백 함수 `_emit_local` 안에만 둔다. 상수만 가져오는 import 는
걸지 않는다 — 호출(`tracker.connect(...)`·`sqlite3.connect(...)`)만 센다.

콘솔 머신 셸 전용 하위 명령은 DB 를 직접 여는 것이 설계다(팀 콘솔 P3 Task 10, 이슈 #1157 — `executor token …`·
`executor default` 는 화면이 없을 때 쓰는 길이고 세션에서 치는 명령이 아니다). 그 함수 이름만 `ADMIN_SHELL` 에
적어 연다 — 새 DB 호출이 이 이름 밖에 생기면 여전히 선다."""
import ast
import os

import pytest

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 세션에서 칠 수 있는 CLI 전부(이슈 #1159 Task 11) — 콘솔에는 `config.cli_request` 로만 닿는다
# (`tests/test_cli_helper_net.py`).
SESSION_CLIS = tuple(f"bin/{n}" for n in (
    "issue", "issue-answer", "issue-attach", "issue-close", "issue-commit", "issue-decided", "issue-decisions",
    "issue-followup", "issue-ledger", "issue-log", "issue-merge", "issue-milestone", "issue-new",
    "issue-owner-hint", "issue-report", "issue-said", "issue-scope", "issue-secret", "issue-split", "issue-wait-decision", "secret-run",
    "coord-launch", "coord-handover", "console", "merge-request", "merge-status", "merge-bump", "relay-guard",
    "project-brief", "steward", "repo", "notify", "show", "secretary-ledger", "secretary-start", "pc",
    "pc-run", "fetch", "door"))
FALLBACK = "_emit_local"
DB_CALLS = {("tracker", "connect"), ("sqlite3", "connect")}


def _db_calls_outside_fallback(path, allowed=()):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    found = []

    def walk(node, in_fallback):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in (FALLBACK, *allowed):
            in_fallback = True
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and (node.func.value.id, node.func.attr) in DB_CALLS and not in_fallback):
            found.append(node.lineno)
        for child in ast.iter_child_nodes(node):
            walk(child, in_fallback)

    walk(tree, False)
    return found


@pytest.mark.parametrize("rel", SESSION_CLIS)
def test_session_cli_does_not_open_db(rel):
    assert _db_calls_outside_fallback(os.path.join(WD, rel)) == []


def test_the_net_catches_a_call_outside_the_fallback(tmp_path):
    """그물 자체의 시험 — 폴백 밖 호출은 잡고 안의 호출은 놓아 준다."""
    p = tmp_path / "cli"
    p.write_text("import tracker\n"
                 "def _emit_local():\n    tracker.connect()\n"
                 "def main():\n    tracker.connect()\n", encoding="utf-8")
    assert _db_calls_outside_fallback(str(p)) == [5]
