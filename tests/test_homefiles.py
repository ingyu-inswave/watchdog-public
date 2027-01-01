"""`~/.watchdog` 이름의 쪽 그물(이슈 #20676 판 6) — 코드의 새 이름이 표에 없으면 진다.

코드의 이름은 `wdhome.path(<첫 칸>, …)` 의 AST 와 셸의 `$WD_HOME/<이름>` 에서 모은다. `join(<뿌리>, …)` 과 DB 곁의 파일처럼
둘에 안 걸리는 것은 아래 `INDIRECT` 에 그 글자가 든 파일을 적는다. 핵심과 여러 곳이 쓰는 이름은 `homefiles.SIDES`, 한
플러그인만 쓰는 이름은 그 폴더의 `homefiles.toml` 이다.
"""
import ast
import collections
import functools
import os
import re

import homefiles
import mirror
from helpers import is_python, is_shell, scan_files

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# AST 로 첫 칸을 못 읽는 자리 — 파일 → 부른 글. 줄 번호가 아니라 글자로 묶는다. 플러그인 것은 그 homefiles.toml 의 `[unread]`.
UNREAD = {
    "config.py": "wdhome.path()",               # 뿌리 자체
    "prompt_pieces.py": "config.wdhome.path()", # 뿌리 자체
    "pccode.py": "wdhome.path(n)",              # 위에 적힌 이름들의 고리
    "consolecopy.py": "wdhome.path(n)",         # `LOOSE` 의 고리
}
# 뿌리에 있는 것을 표로 갈라 통째로 다루는 자리 — 새 이름을 짓지 않는다
UNREAD_SEAT = [("seat.py", t) for t in ("wdhome.path(k)", "wdhome.path(k)", "os.path.join(root, name)", "wdhome.path(*parts)")] + [
    ("copywatch.py", 'os.path.join(os.environ.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog"), *parts)')]      # 혼자 놓이는 파일이라 `wdhome` 이 없다
# `wdhome.path` 도 셸의 `$WD_HOME/` 도 아닌 자리의 이름 → (그 글자가 든 파일, 글자). 글자가 사라지면 죽은 줄로 진다.
INDIRECT = {
    "site.local.toml": ("sitecfg.py", 'stem + ".local" + ext'),
    ".site.local.toml.new.*": ("sitecfg.py", 'prefix=".site.local.toml.new."'),
    "subagent-model-fills.jsonl": ("claude-plugin/hooks/subagent-model.py", '"subagent-model-fills.jsonl"'),   # 뿌리를 인자로 받는다
    # 다른 상태 파일 곁
    "issueload-far.json": ("issuelow.py", '"issueload-far.json"'),
    "pcs-net.json": ("pcnet.py", 'FILE = "pcs-net.json"'),
    "tracker.db.*.lock": ("plainchat.py", '{tracker.DB_PATH}.talk.'),
    "usage.db.lock": ("usagescan.py", 'config.USAGE_DB_PATH + ".lock"'),
    "talk-draft": ("talkdraft.py", 'DIR_NAME = "talk-draft"'),
    "term-devices.json": ("termkeys.py", 'FILE_NAME = "term-devices.json"'),
    "term-devices.json.bad-*": ("termkeys.py", 'BAD = ".bad-"'),
    "term-devices.json.lock": ("termkeys.py", 'at + ".lock"'),
    "viewing.json": ("viewing.py", '"viewing.json"'),
    "remote-view": ("remoteview.py", 'os.path.dirname(tracker.DB_PATH), "remote-view"'),
}


_HELPERS = {"wd_home", "_wd_home"}          # 트리를 안 싣는 훅과 도구가 뿌리를 얻는 함수
_WRAPS = {"expanduser", "realpath", "abspath", "normpath", "Path"}


def _called(func):
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""


def _is_wd(func, *attrs):
    """`wdhome.<attr>` 와 `config.wdhome.<attr>`."""
    if not (isinstance(func, ast.Attribute) and func.attr in attrs):
        return False
    base = func.value
    return (isinstance(base, ast.Name) and base.id == "wdhome") or (isinstance(base, ast.Attribute) and base.attr == "wdhome")


def _join(node):
    """`os.path.join(…)` 모양의 호출인가."""
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join"
            and _called(node.func.value) in ("path", "posixpath") and bool(node.args))


def _is_root(node, names, far):
    """이 식이 상태 뿌리인가. `names` 는 이 자리에서 뿌리를 담은 이름, `far` 는 다른 모듈의 `(모듈, 이름)`."""
    if isinstance(node, ast.Name):
        return node.id in names
    if isinstance(node, ast.Attribute):
        return isinstance(node.value, ast.Name) and (node.value.id, node.attr) in far
    if isinstance(node, ast.BoolOp):
        return any(_is_root(v, names, far) for v in node.values)
    if isinstance(node, ast.IfExp):
        return _is_root(node.body, names, far) or _is_root(node.orelse, names, far)
    if isinstance(node, ast.Subscript):
        return isinstance(node.slice, ast.Constant) and node.slice.value == "WATCHDOG_HOME"
    if not isinstance(node, ast.Call):
        return False
    if _is_wd(node.func, "root", "default_root") or (_is_wd(node.func, "path") and not node.args):
        return True
    name = _called(node.func)
    if name == "get":
        return bool(node.args) and isinstance(node.args[0], ast.Constant) and node.args[0].value == "WATCHDOG_HOME"
    return name in _HELPERS or (name in _WRAPS and bool(node.args) and _is_root(node.args[0], names, far))


def _own(scope):
    """그 자리(모듈이나 함수)의 마디 — 안의 함수 속은 안 들어간다. 안의 함수는 마디 하나로 준다."""
    todo = list(ast.iter_child_nodes(scope))
    while todo:
        node = todo.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            todo += ast.iter_child_nodes(node)


def _assigned(node):
    """`(이름, 값)` — 대입 하나가 담는 것(튜플 풀기 포함)."""
    if isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and isinstance(node.target, ast.Name) and node.value:
        yield node.target.id, node.value
    if not isinstance(node, ast.Assign):
        return
    for target in node.targets:
        if isinstance(target, ast.Name):
            yield target.id, node.value
        elif isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
            for t, v in zip(target.elts, node.value.elts):
                if isinstance(t, ast.Name):
                    yield t.id, v


def _rooted(nodes, outer, far):
    """`outer` 에, 이 마디들이 뿌리를 담는 이름을 더한 것."""
    names, grew = set(outer), True
    pairs = [p for n in nodes for p in _assigned(n)]
    while grew:
        grew = False
        for name, value in pairs:
            if name not in names and _is_root(value, names, far):
                names.add(name)
                grew = True
    return names


def _text(node, consts, far):
    """글로 읽히는 값 — 글, 글 묶음, 그것을 담은 상수(다른 모듈 것 포함). f 문자열의 값 자리는 `*`. 못 읽으면 None."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.Name):
        return consts.get(node.id)
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return far.get((node.value.id, node.attr))
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "*" for v in node.values)
    if isinstance(node, ast.Tuple) and node.elts:
        got = tuple(_text(e, consts, far) for e in node.elts)
        return got if all(isinstance(g, str) for g in got) else None
    if _join(node):
        return _text(node.args[0], consts, far)
    return None


def _first(args, consts, far):
    """인자들의 첫 칸에 오는 이름(뿌리 아래 첫 칸). 못 읽으면 None."""
    if not args:
        return None
    arg = args[0]
    if isinstance(arg, ast.Starred):
        got = _text(arg.value, consts, far)
        got = got[0] if isinstance(got, tuple) else None
    else:
        got = _text(arg, consts, far)
    return got.split("/")[0] or None if isinstance(got, str) else None


def _strings(tree, far):
    """모듈 맨 위의 글 상수."""
    out = {}
    for node in tree.body:
        for name, value in _assigned(node):
            got = _text(value, out, far)
            if got is not None:
                out[name] = got
    return out


def _calls(scope, outer, consts, roots, strings):
    """`(호출, 첫 칸 이름이나 None)` — `wdhome.path(<이름>…)` 과 `join(<뿌리>, <이름>…)`."""
    nodes = list(_own(scope))
    names = _rooted(nodes, outer, roots)
    for node in nodes:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield from _calls(node, names, consts, roots, strings)
        elif isinstance(node, ast.Call) and _is_wd(node.func, "path"):
            yield node, _first(node.args, consts, strings)
        elif _join(node) and len(node.args) > 1 and _is_root(node.args[0], names, roots):
            yield node, _first(node.args[1:], consts, strings)


def _shell_names(src):
    """셸 글에서 `<뿌리를 담은 변수>/<이름>` 의 이름. 이름 속의 `$…` 는 `*`. 뿌리만 담는 다른 이름의 변수도 따라간다."""
    lines = [line for line in src.splitlines() if not line.lstrip().startswith("#")]
    names = ["WD_HOME", "WATCHDOG_HOME"]
    # `$X` 이거나 `${X}`, `${X:-기본}`, `${X:?}` — 중괄호를 열었으면 닫힘까지 읽는다(기본값 속의 `/.watchdog` 을 이름으로 안 읽게)
    tail = r"""(?![A-Za-z0-9_])(?:(?::?[-?=+](?:[^{}]|\$\{[^{}]*\})*)?\})?"?"""
    for line in lines:
        ref = r"\$\{?(?:%s)%s" % ("|".join(names), tail)
        got = re.match(r"""\s*(?:export\s+|local\s+)?([A-Za-z_]\w*)="?%s\s*(?:#.*)?$""" % ref, line)
        if got and got[1] not in names:
            names.append(got[1])
    var = r"\$\{[^{}]*\}|\$\w+|\$\$"
    pattern = re.compile(r"\$\{?(?:%s)%s/((?:[A-Za-z0-9._*-]|%s)+)" % ("|".join(names), tail, var))
    return [re.sub(var, "*", name) for line in lines for name in pattern.findall(line)]


def _collect(wd):
    """(`이름 → 쓰는 파일들`, 첫 칸을 못 읽은 `(파일, 부른 글)` 목록). 부른 쪽이 고쳐 쓰니 훑은 것의 사본을 준다."""
    names, unread = _scan(wd)
    return collections.defaultdict(set, {n: set(f) for n, f in names.items()}), unread


@functools.cache
def _scan(wd):
    names, unread = collections.defaultdict(set), []
    mods = {}
    for path in scan_files(wd):
        rel = os.path.relpath(path, wd)
        if is_python(path):
            with open(path, encoding="utf-8") as f:
                src = f.read()
            mods[rel] = src, ast.parse(src)
        elif is_shell(path):
            with open(path, encoding="utf-8") as f:
                for name in _shell_names(f.read()):
                    names[name].add(rel)
    # 다른 모듈이 `<모듈>.<상수>` 로 읽는 것 — 뿌리를 담은 것과 글. 별칭(`_WD_HOME = audiofind.WD_HOME`)이 있어 두 번 돈다.
    roots, strings = set(), {}
    for _ in range(2):
        for rel, (_src, tree) in mods.items():
            mod = os.path.splitext(os.path.basename(rel))[0]
            roots |= {(mod, n) for n in _rooted(list(_own(tree)), (), roots) if any(n == a for node in tree.body for a, _v in _assigned(node))}
            strings.update({(mod, n): v for n, v in _strings(tree, strings).items()})
    for rel, (src, tree) in mods.items():
        for node, name in _calls(tree, (), _strings(tree, strings), roots, strings):
            if name is None:
                unread.append((rel, ast.get_source_segment(src, node)))
            else:
                names[name].add(rel)
    return names, unread


def _owner(files):
    """그 이름을 적을 곳 — 쓰는 파일이 모두 한 플러그인 안이면 그 플러그인, 아니면 핵심(`""`)."""
    owners = {p.split("/")[1] if p.startswith("plugins/") else "" for p in files}
    return owners.pop() if len(owners) == 1 else ""


def _plugins(wd):
    """`{플러그인 이름: 그 homefiles.toml}`."""
    base = os.path.join(wd, "plugins")
    names = sorted(os.listdir(base)) if os.path.isdir(base) else []
    return {name: homefiles.plugin_table(os.path.join(base, name)) for name in names}


def _tables(wd):
    """`{"": 핵심 표, 플러그인 이름: 그 표}`."""
    return {"": homefiles.SIDES, **{name: t.get("sides", {}) for name, t in _plugins(wd).items()}}


def _named(wd, indirect):
    """`이름 → 쓰는 파일들` — 훑은 것에, 적어 둔 글자가 아직 있는 간접 이름을 더한 것."""
    names, _unread = _collect(wd)
    for name, (path, text) in indirect.items():
        try:
            with open(os.path.join(wd, path), encoding="utf-8") as f:
                if text in f.read():
                    names[name].add(path)
        except FileNotFoundError:
            pass
    return names


def _missing(wd, indirect):
    """코드에는 있는데 적을 표에 없는 이름."""
    names = _named(wd, indirect)
    tables = _tables(wd)
    return sorted(f"{name} → {_owner(files) or 'homefiles.py'} ({', '.join(sorted(files))})"
                  for name, files in names.items() if name not in tables.get(_owner(files), {}))


def test_every_name_in_code_has_a_side():
    bad = _missing(WD, INDIRECT)
    assert not bad, ("`~/.watchdog` 의 새 이름에 쪽이 없다 — 핵심은 homefiles.SIDES, 한 플러그인만 쓰면 그 homefiles.toml:\n"
                     + "\n".join(bad))


def test_every_table_entry_is_in_code():
    names = _named(WD, INDIRECT)
    stale = sorted(f"{owner or 'homefiles.py'}: {name}" for owner, table in _tables(WD).items()
                   for name in table if name not in names or _owner(names[name]) != owner)
    assert not stale, "코드에 없거나 다른 표의 몫인 줄:\n" + "\n".join(stale)


def test_sides_are_known_words_and_mirrored_names_are_mirror_kinds():
    for owner, table in _tables(WD).items():
        for name, side in table.items():
            assert side in homefiles.KINDS, f"{owner or 'homefiles.py'}: {name} = {side}"
            if side.endswith(">mirror"):
                assert name in mirror.KINDS, f"{name} 은 {side} 인데 mirror.KINDS 에 없다"


def test_unreadable_calls_are_the_allowed_ones():
    _names, unread = _collect(WD)
    allowed = list(UNREAD.items()) + UNREAD_SEAT + [(f"plugins/{plugin}/{path}", text) for plugin, table in _plugins(WD).items()
                                      for path, text in table.get("unread", {}).items()]
    assert sorted(unread) == sorted(allowed), "첫 칸이 글이나 같은 파일의 상수가 아니면 이름이 그물을 빠진다"


def test_net_catches_a_planted_name(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "plugins" / "foo").mkdir(parents=True)
    (tmp_path / "a.py").write_text('import wdhome\nNAME = "planted-const"\nA, B = "planted-a", "x"\n'
                                   'P = wdhome.path("planted.json")\nQ = wdhome.path(NAME, "y")\nR = wdhome.path(A)\n'
                                   'S = wdhome.path("token")\n', encoding="utf-8")
    (tmp_path / "bin" / "s.sh").write_text('#!/bin/sh\n# $WD_HOME/commented\ncat "$WD_HOME/planted-sh"\n', encoding="utf-8")
    (tmp_path / "plugins" / "foo" / "plugin.py").write_text(
        'import wdhome\nP = wdhome.path("mine.json")\nQ = wdhome.path("forgot.json")\n', encoding="utf-8")
    (tmp_path / "plugins" / "foo" / "homefiles.toml").write_text('[sides]\n"mine.json" = "console"\n', encoding="utf-8")
    assert [line.split(" ")[0] for line in _missing(str(tmp_path), {})] == [
        "forgot.json", "planted-a", "planted-const", "planted-sh", "planted.json"]


def test_net_catches_names_joined_onto_the_root(tmp_path):
    """`wdhome.path` 를 안 거치는 꼴 — 뿌리에 잇기, `WATCHDOG_HOME` 폴백, 다른 모듈의 뿌리 상수, 셸의 중괄호 꼴과 뿌리를 담은 변수."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "a.py").write_text(
        'import os\nimport wdhome\nLOCKS = wdhome.default_root()\nNAME = os.path.join("j-const", "x")\n'
        'P = os.path.join(wdhome.root(), "j-root")\nQ = os.path.join(wdhome.default_root(), "j-default", "sub")\n'
        'R = os.path.join(wdhome.path(), NAME)\nS = os.path.join(LOCKS, f"j-{P}.lock")\n'
        'H = os.environ.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog")\nT = os.path.join(H, "j-fallback")\n\n\n'
        'def inside(env, root=None):\n    home = env.get("WATCHDOG_HOME") or "/srv/wd"\n'
        '    return os.path.join(home, "j-local"), os.path.join(root or wdhome.root(), "j-or")\n\n\n'
        'def elsewhere(home):\n    return os.path.join(home, "not-state")\n', encoding="utf-8")
    (tmp_path / "b.py").write_text('import os\nimport a\nP = os.path.join(a.LOCKS, "j-far")\n', encoding="utf-8")
    (tmp_path / "bin" / "s.sh").write_text(
        '#!/bin/sh\n# ${WATCHDOG_HOME}/commented\ncat "${WATCHDOG_HOME:-$HOME/.watchdog}/s-default"\n'
        'cat "${WD_HOME:?}/s-must"\ncat "${WATCHDOG_HOME:-${HOME}/.watchdog}/s-nested"\nD="$WD_HOME"\n'
        'echo x > "$D/s-alias-$1.log"\nV="${OTHER:-${WATCHDOG_HOME:-$HOME/.watchdog}/s-inner/venv}"\n', encoding="utf-8")
    assert [line.split(" ")[0] for line in _missing(str(tmp_path), {})] == [
        "j-*.lock", "j-const", "j-default", "j-fallback", "j-far", "j-local", "j-or", "j-root",
        "s-alias-*.log", "s-default", "s-inner", "s-must", "s-nested"]


def test_a_root_join_with_an_unreadable_name_is_reported(tmp_path):
    (tmp_path / "a.py").write_text('import os\nimport wdhome\n\n\ndef f(name):\n    return os.path.join(wdhome.root(), name)\n',
                                   encoding="utf-8")
    assert _collect(str(tmp_path))[1] == [("a.py", "os.path.join(wdhome.root(), name)")]


def test_every_unit_template_has_a_side():
    """옮기는 명령은 표에 적힌 유닛만 만진다 — 안 적으면 관제소를 옮긴 뒤 두 PC 에서 돈다."""
    for folder, table in (("", homefiles.UNITS), *((f"plugins/{n}", t.get("units", {})) for n, t in _plugins(WD).items())):
        d = os.path.join(WD, folder, "systemd")
        have = {f[:-3] for f in (os.listdir(d) if os.path.isdir(d) else []) if f.endswith(".in")}
        assert have == set(table), f"{folder or '핵심'} 의 유닛과 쪽의 표가 다르다"
        assert set(table.values()) <= set(homefiles.UNIT_KINDS)


def test_side_of_reads_patterns_and_the_files_beside_a_db():
    sides, _units = homefiles.tables([])
    assert homefiles.side_of("tracker.db-wal", sides) == "console>copy" and homefiles.side_of("usage.db-shm", sides) == "console"
    assert homefiles.side_of("once-3.log", sides) == "console" and homefiles.side_of("남의것", sides) == ""
    for name in homefiles.FRESH | homefiles.STAY:
        assert name in sides, name
