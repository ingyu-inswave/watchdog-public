"""게이트 로그 링크 아이콘은 제품 전체에서 `history` 하나다(이슈 #2413 판 3).

결정 문서 §5 는 `description` 이라 적었지만 `description` 은 제품에서 이미 「리포트」(흐름 목록 규칙 4 — spec 1113 §4.5:
목록 안 아이콘 하나는 뜻 하나)라, 게이트 로그는 나머지 다섯 자리와 같은 `history` 로 맞췄다(계획 「코드 대조」). 이
그물은 관제소 디렉터리 최상위 `*.py` 에서 `ui.icon("description")` 을 든 **문장**(그 아이콘을 감싼 가장 작은 문장 —
링크 한 개를 짓는 단위)에 게이트 로그 표지가 함께 있으면 잡는다. 함수 몸 단위면 리포트·게이트 로그 단추를 함께 짓는
함수(`next_view._main_action`)를 잘못 잡는다. 범위 diff·리포트 링크와 게이트 로그 보기 안의 「원문 텍스트」(`/log` 링크 —
문서 아이콘이 맞다, 표지에서 뺐다)는 안 잡힌다.
"""
import ast
import os

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_MARKS = ("gate_path(", "gate_href", "/gate'", '/gate"', "게이트 로그")


def _is_desc_icon(node):
    f = node.func
    return (isinstance(f, ast.Attribute) and f.attr == "icon" and isinstance(f.value, ast.Name) and f.value.id == "ui"
            and node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == "description")


def _offenders(src, name="<src>"):
    tree = ast.parse(src)
    parent = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parent[child] = node
    bad = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and _is_desc_icon(node)):
            continue
        stmt = node
        while stmt in parent and not isinstance(stmt, ast.stmt):
            stmt = parent[stmt]
        seg = ast.get_source_segment(src, stmt) or ""
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            seg = ""                       # 기본값 자리의 아이콘 — 링크를 짓는 문장이 아니다
        if any(m in seg for m in _MARKS):
            bad.append(f"{name}:{node.lineno}")
    return bad


def test_gate_log_links_use_history():
    bad = []
    for fn in sorted(os.listdir(WD)):
        if fn.endswith(".py"):
            with open(os.path.join(WD, fn), encoding="utf-8") as f:
                bad += _offenders(f.read(), fn)
    assert not bad, "게이트 로그 링크에 description 아이콘 — history 로(제품 하나):\n  " + "\n  ".join(bad)


def test_net_catches_gate_log_and_spares_range_and_report():
    caught = ('def a(r):\n'
              '    return f"<a href=\'/merge/1/gate\'>{ui.icon("description")} 게이트 로그</a>"\n')
    assert _offenders(caught)
    for spared in ('def b(add):\n    add("/git/x/a..b", ui.icon("description"), "범위")\n',
                   'def c(add):\n    add("/issues/1/report/2", ui.icon("description"), "리포트")\n'):
        assert not _offenders(spared), spared
