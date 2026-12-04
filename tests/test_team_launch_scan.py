"""모든 세션 발사가 이슈를 싣는지 훑는 그물(이슈 #2294 판 C 작업 8, spec 3.9).

담당 문턱은 `dispatch.run_claude`·`resume_claude` 한 자리에 있다. 그 문턱이 이슈를 알아야 걸리므로, 세션을 띄우는
`claude_run.build_argv` 가 그 둘의 몸통(`dispatch._launch_now`·`_resume_now`)에서만 불리는지, `run_claude` 를 부르는
자리마다 이슈가 실리는지(`issue_id=` 키워드나 이슈 seq 꼴), 이어 깨우기(`resume=dispatch.resume_claude`)를 넘기는 자리가
아는 자리뿐인지 AST 로 잰다. 새 자리가 생기면 빨갛다 — 사람이 그 자리에 문턱이 필요한지 본다."""
import ast
import os

import helpers

# 이슈 없이 띄우는 발사 — (파일 이름, 그 호출을 감싼 맨 바깥 함수): 사유. 2026-12-05 에 잰 자리 전부다.
NO_ISSUE_LAUNCHES = {
    ("issues.py", "_launch_merge"): "여러 이슈를 한 번에 재는 합치기 제안 세션(imrg) — 이슈 하나에 매이지 않는다",
    ("issues.py", "_launch_owner_propose"): "여러 이슈의 맡는 방식 제안 세션(ownp)",
    ("batch.py", "_launch_session"): "배치 목록의 세션 발사 — 이슈를 고르는 일은 고르는 조회의 mine_clause 가 막는다",
    ("console.py", "handle_claude_run"): "사람이 친 자유 프롬프트 세션 — 이슈 없음",
    ("coord.py", "_launch_new"): "조정자 새 세대 — 문턱은 coord._call_locked 입구에서 건다",
    ("memos.py", "launch"): "meetings 플러그인 메모 세션 — 이슈 없음",
    ("meetings.py", "launch"): "meetings 플러그인 회의록 세션 — 이슈 없음",
    ("subexec.py", "handle"): "개인 묶음 home 의 폰 claude-run — 이슈 없음",
}

# `resume=dispatch.resume_claude` 를 넘기는 자리(파일 이름 없는 모듈.함수) — 새 자리가 생기면 문턱이 필요한지 본다.
RESUME_SITES = {"console.code_inbox_send", "console.sessionchat_send", "console.sessionchat_act",
                "coord._call_locked", "coord.deliver_all", "sessionwake.start"}

ISSUE_SEQ_HEADS = ("x", "re", "ms")


def _outer_functions(tree):
    """노드 → 그 노드를 감싼 맨 바깥 함수 이름(모듈 최상위 함수, 클래스면 그 메서드)."""
    owner = {}

    def walk(node, name):
        for child in ast.iter_child_nodes(node):
            here = name
            if name is None and isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                here = child.name
            owner[child] = here
            walk(child, here)
    walk(tree, None)
    return owner


def _is_dispatch_attr(node, name):
    return (isinstance(node, ast.Attribute) and node.attr == name
            and isinstance(node.value, ast.Name) and node.value.id == "dispatch")


def _issue_seq(node):
    """seq 인자가 `i<식><x|re|ms>…` 꼴 JoinedStr 인가."""
    if not isinstance(node, ast.JoinedStr) or len(node.values) < 3:
        return False
    head, _expr, tail = node.values[0], node.values[1], node.values[2]
    return (isinstance(head, ast.Constant) and head.value == "i" and isinstance(_expr, ast.FormattedValue)
            and isinstance(tail, ast.Constant) and str(tail.value).startswith(ISSUE_SEQ_HEADS))


def test_build_argv_called_only_in_two_places():
    """세션 argv 는 `dispatch._launch_now`·`_resume_now` 두 곳에서만 짓는다 — `issue_triage.build_argv`·
    `claude-plugin/lib/relay.py` 는 이름만 같은 다른 함수라 모듈 이름(`claude_run.`)으로 가른다."""
    found = set()
    for path in helpers.module_sources():
        tree = ast.parse(open(path, encoding="utf-8").read())
        owner = _outer_functions(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            bare = os.path.basename(path) == "claude_run.py" and isinstance(f, ast.Name) and f.id == "build_argv"
            if bare or (isinstance(f, ast.Attribute) and f.attr == "build_argv"
                        and isinstance(f.value, ast.Name) and f.value.id == "claude_run"):
                found.add((os.path.basename(path), owner.get(node)))
    assert found == {("dispatch.py", "_launch_now"), ("dispatch.py", "_resume_now")}, found


def test_every_run_claude_carries_issue():
    """`dispatch.run_claude(…)` 를 부르는 자리마다 이슈가 실린다 — `issue_id=` 키워드, 이슈 seq 꼴(`i<번호>x|re|ms…`),
    아니면 사유를 단 허용 목록. 목록의 열쇠가 더는 없는 자리를 가리키면 그것도 빨강이다(지운 자리를 목록이 숨기지
    않게) — 개인 묶음(`subexec.py`)은 그 묶음을 훑을 때만 잰다."""
    bare, seen, scanned = [], set(), set()
    for path in helpers.module_sources():
        name = os.path.basename(path)
        scanned.add(name)
        tree = ast.parse(open(path, encoding="utf-8").read())
        owner = _outer_functions(tree)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and _is_dispatch_attr(node.func, "run_claude")):
                continue
            kw = {k.arg: k.value for k in node.keywords if k.arg}
            seq = kw.get("seq", node.args[1] if len(node.args) > 1 else None)
            where = (name, owner.get(node))
            if "issue_id" in kw or _issue_seq(seq):
                continue
            if where in NO_ISSUE_LAUNCHES:
                seen.add(where)
                continue
            bare.append(f"{name}:{node.lineno} ({owner.get(node)})")
    assert bare == [], "이슈를 싣지 않는 발사 — issue_id= 를 넘기거나 사유와 함께 NO_ISSUE_LAUNCHES 에 더해라: " + ", ".join(bare)
    stale = {k for k in NO_ISSUE_LAUNCHES if k[0] in scanned} - seen
    assert stale == set(), f"허용 목록이 없는 자리를 가리킨다: {sorted(stale)}"


def test_resume_injection_sites_are_known():
    found = set()
    for path in helpers.module_sources():
        mod = os.path.basename(path)[:-3]
        tree = ast.parse(open(path, encoding="utf-8").read())
        owner = _outer_functions(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for k in node.keywords:
                if k.arg != "resume":
                    continue
                vals = k.value.values if isinstance(k.value, ast.BoolOp) else [k.value]
                if any(_is_dispatch_attr(v, "resume_claude") for v in vals):
                    found.add(f"{mod}.{owner.get(node)}")
    assert found == RESUME_SITES, found
