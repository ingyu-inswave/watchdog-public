"""코드가 제 트리 안 파일을 경로로 읽는 자리를 모은다(이슈 #20019) — 배포 사본·설치본에 그 파일이 실렸는지 잰다.

저장소에서 도는 시험은 원본 옆에 모든 파일이 있어 「배포 목록에서 빠진 파일」을 못 잡는다. 그래서 놓인 트리의 파이썬
파일을 훑어 `os.path.join(<제 트리 자리>, "글자", …)` 를 풀고, 원본 트리에는 있는데 놓인 트리에는 없는 상대 경로를 낸다.
푸는 「제 트리 자리」는 `__file__` 에서 지은 식, 그 식을 담은 모듈 이름, `config.WD_DIR` 이다. 함수 인자로 받은
자리(`units.owners` 의 `systemd/` 등)는 풀지 않는다."""
import ast
import os


def _attr(node):
    """`os.path.join` 같은 점 이름 → 글자, 아니면 ""."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def _eval(node, names, path, root):
    """(풀린 절대 경로, 끝까지 풀었나) 또는 None. 글자가 아닌 조각을 만나면 거기까지의 앞부분만 준다."""
    if isinstance(node, ast.Name):
        if node.id == "__file__":
            return path, True
        v = names.get(node.id)
        return (v, True) if v else None
    if isinstance(node, ast.Attribute):
        return (root, True) if _attr(node) in ("config.WD_DIR", "_config.WD_DIR") else None
    if not isinstance(node, ast.Call) or not node.args:
        return None
    fn = _attr(node.func)
    if fn in ("os.path.abspath", "os.path.realpath"):
        return _eval(node.args[0], names, path, root)
    if fn == "os.path.dirname":
        v = _eval(node.args[0], names, path, root)
        return (os.path.dirname(v[0]), True) if v and v[1] else None
    if fn == "os.path.join":
        v = _eval(node.args[0], names, path, root)
        if not v or not v[1]:
            return None
        out = v[0]
        for a in node.args[1:]:
            if not (isinstance(a, ast.Constant) and isinstance(a.value, str)):
                return out, False
            out = os.path.join(out, a.value)
        return out, True
    return None


def _is_python(path):
    """`*.py` 이거나, 확장자 없이 첫 줄이 python 인 실행 파일(`diff-report/capture`)."""
    if path.endswith(".py"):
        return True
    if "." in os.path.basename(path) or not os.path.isfile(path):
        return False
    with open(path, "rb") as f:
        head = f.readline(200)
    return head.startswith(b"#!") and b"python" in head


def referenced(tree):
    """{상대 경로: 처음 읽는 파일} — `tree` 안 파이썬 파일이 제 트리에서 경로로 읽는 자리."""
    tree = os.path.abspath(tree)
    out = {}
    for dp, dns, fns in os.walk(tree):
        dns[:] = sorted(d for d in dns if d not in ("__pycache__", "tests"))
        for fn in sorted(fns):
            path = os.path.join(dp, fn)
            if fn.startswith("test_") or not _is_python(path):
                continue
            with open(path, encoding="utf-8") as f:
                mod = ast.parse(f.read(), path)
            names = {}
            for st in mod.body:      # 모듈 이름은 위에서 아래로 쌓인다
                if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                    v = _eval(st.value, names, path, tree)
                    if v and v[1]:
                        names[st.targets[0].id] = v[0]
            for node in ast.walk(mod):
                if isinstance(node, ast.Call) and _attr(node.func) == "os.path.join":
                    v = _eval(node, names, path, tree)
                    if v and v[0].startswith(tree + os.sep):
                        out.setdefault(os.path.relpath(v[0], tree), os.path.relpath(path, tree))
    return out


def missing(src, dst, skip=()):
    """[「상대 경로 ← 읽는 파일」] — 놓인 트리 `dst` 의 코드가 읽는데 원본 `src` 에만 있는 자리. `skip` 은 빼는 상대 경로."""
    return [f"{rel} ← {by}" for rel, by in sorted(referenced(dst).items())
            if rel not in skip and os.path.exists(os.path.join(src, rel)) and not os.path.exists(os.path.join(dst, rel))]


if __name__ == "__main__":      # python3 tests/runtime_paths.py <배포 사본> — 손으로 잴 때
    import sys
    gone = missing(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), sys.argv[1], skip=("bin", "server/systemd"))      # 둘은 저장소 트리에서 돈다
    print("\n".join(f"빠짐: {g}" for g in gone) or "빠진 파일 없음")
    sys.exit(1 if gone else 0)
