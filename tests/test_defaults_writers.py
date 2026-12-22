"""설정 칸을 직접 읽고 쓰는 자리 그물(이슈 #20575 task 4).

`defaults.SPECS` 와 플러그인 설정 칸의 키를 `tracker.setting_get/_set`·`people.pref_get/_set` 의 인자로 글자나 그 모듈
상수로 넘기면 진다. 직접 읽으면 팀 기본값·잠금이 안 닿고(값의 차례는 `defaults.resolve` 하나다), 직접 쓰면
「내가 고른 칸」 표지가 안 남고 잠금을 지나친다. 읽기는 `defaults.get`·`defaults.raw`, 쓰기는 `defaults.put`.
허용 목록은 `defaults.py` 하나다(차례가 사는 곳). 키가 변수(`s.key`)로 오는 자리는 정적으로 못 읽어 이 그물 밖이다.
"""
import ast
import pathlib
import re

import defaults
from helpers import tree_py

WD = pathlib.Path(__file__).resolve().parent.parent
CALLS = {"setting_get", "setting_set", "pref_get", "pref_set"}
ALLOWED = {"defaults.py"}
SKIP_PARTS = {"tests", "specs"}


def _rel_parts(p):
    return p.relative_to(WD).parts


def _sources():
    out = {}
    for p in tree_py(WD):
        parts = _rel_parts(p)
        if SKIP_PARTS & set(parts[:-1]) or any(x.startswith(".") for x in parts):
            continue
        out[p.relative_to(WD).as_posix()] = p.read_text(encoding="utf-8")
    return out


def _str_const(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _tables(trees):
    """모듈 글자 상수 `{(모듈 이름, 이름): 글}` 과 「글자 하나만 돌려주는 함수」 `{(모듈 이름, 함수): 글}`."""
    consts, funcs = {}, {}
    for path, tree in trees.items():
        stem = pathlib.PurePosixPath(path).stem
        for n in tree.body:
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                v = _str_const(n.value)
                if v is not None:
                    consts[(stem, n.targets[0].id)] = v
            elif isinstance(n, ast.FunctionDef):
                body = [b for b in n.body if not (isinstance(b, ast.Expr) and _str_const(b.value) is not None)]
                if len(body) == 1 and isinstance(body[0], ast.Return):
                    r = body[0].value
                    v = _str_const(r)
                    if v is None and isinstance(r, ast.Name):
                        v = consts.get((stem, r.id))
                    if v is not None:
                        funcs[(stem, n.name)] = v
    return consts, funcs


def _plugin_trees(sources):
    return {p: ast.parse(t) for p, t in sources.items() if p.startswith("plugins/") and "Spec" in t}


def _plugin_keys(trees):
    """플러그인이 `Spec(...)` 으로 만든 설정 칸의 키(첫 인자 글자)."""
    keys = set()
    for path, tree in trees.items():
        if not path.startswith("plugins/"):
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and (getattr(n.func, "attr", None) or getattr(n.func, "id", None)) == "Spec":
                if n.args and _str_const(n.args[0]) is not None:
                    keys.add(n.args[0].value)
    return keys


def _resolve(node, stem, consts, funcs):
    v = _str_const(node)
    if v is not None:
        return v
    if isinstance(node, ast.Name):
        return consts.get((stem, node.id))
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return consts.get((node.value.id, node.attr))
    if isinstance(node, ast.Call) and not node.args and not node.keywords:
        f = node.func
        if isinstance(f, ast.Name):
            return funcs.get((stem, f.id))
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            return funcs.get((f.value.id, f.attr))
    return None


def violations(sources, cell_keys=None):
    """`{경로: 소스}` → 어긴 자리 `["경로:줄 호출(키)", ...]`. `cell_keys` 가 없으면 표의 키와 플러그인 칸."""
    keys = set(cell_keys) if cell_keys is not None else {s.key for s in defaults.SPECS} | _plugin_keys(_plugin_trees(sources))
    # 부르는 이름이나 칸의 키가 글로 든 파일만 읽는다 — 어김에는 둘 다 있어야 하고(키는 상수를 둔 다른 파일에라도), 나머지는 헛일이다
    near = re.compile("|".join(map(re.escape, sorted(keys | CALLS))))
    trees = {p: ast.parse(t) for p, t in sources.items() if near.search(t)}
    consts, funcs = _tables(trees)
    bad = []
    for path, tree in trees.items():
        if pathlib.PurePosixPath(path).name in ALLOWED or not any(c in sources[path] for c in CALLS):
            continue
        stem = pathlib.PurePosixPath(path).stem
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            name = getattr(n.func, "attr", None) or getattr(n.func, "id", None)
            if name not in CALLS:
                continue
            arg = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "key"), None)
            if arg is None:
                continue
            key = _resolve(arg, stem, consts, funcs)
            if key in keys:
                bad.append(f"{path}:{n.lineno} {name}({key})")
    return sorted(bad)


def test_no_direct_cell_access_in_repo():
    bad = violations(_sources())
    assert not bad, "설정 칸을 직접 읽거나 쓴다 — `defaults.get`·`raw`·`put` 으로:\n" + "\n".join(bad)


def test_net_catches_planted_violations():
    """그물이 헛돌지 않는다 — 글자·모듈 상수·키워드·함수 돌려주기 꼴 어김을 모두 잡고, 칸이 아닌 키는 넘긴다."""
    planted = {
        "a.py": "import tracker\ntracker.setting_get(conn, 'merge.auto', '1')\n",
        "b.py": "KEY = 'chat.phone_slot'\ndef f():\n    people.pref_set(conn, KEY, None, 'x')\n",
        "c.py": "tracker.setting_set(conn, key='launch.pace', value='x')\n",
        "d.py": "import e\ntracker.setting_get(conn, e.auto_key(), '1')\n",
        "e.py": "AUTO = 'merge.auto'\ndef auto_key():\n    return AUTO\n",
        "ok.py": "tracker.setting_get(conn, 'steward.lease_until')\ntracker.setting_set(conn, s.key, 1)\n",
        "defaults.py": "tracker.setting_get(conn, 'merge.auto')\n",
    }
    bad = violations(planted, cell_keys={"merge.auto", "chat.phone_slot", "launch.pace"})
    assert [b.split()[0] for b in bad] == ["a.py:2", "b.py:3", "c.py:1", "d.py:2"]


def test_net_sees_plugin_cells():
    """플러그인 칸(`plugins/google` 의 `cal.work_id`)도 칸 키 모음에 든다."""
    keys = _plugin_keys(_plugin_trees(_sources()))
    assert {"cal.work_id", "cal.overlay_personal"} <= keys
