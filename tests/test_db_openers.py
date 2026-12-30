"""DB 를 바로 여는 자리의 목록(이슈 #20676 판 2, 계획서 3절, 설계서 4절 5항).

관제소가 다른 PC 에 있으면 `tracker.connect` 만 DB 문으로 간다. `sqlite3.connect` 나 `sqlite3` 명령으로 파일을 바로 여는
자리는 그 PC 의 파일(작은 읽기 사본이거나 빈 것)을 만지고도 오류 없이 지나간다. 그래서 자리를 전부 여기에 적고, 새로 생기거나
없어지면 진다. 시험·설계서·증거·팀 서버(`server/`)는 보지 않는다."""
import ast
import os
import re
import subprocess
import sys

import pytest

from helpers import TREE_SKIP

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

BESIDE, OTHER, SLIM, CONSOLE, MOVE, DOOR = "곁의 프로그램", "다른 DB", "작은 사본", "콘솔 안", "이관과 되살리기", "문"
KINDS = (BESIDE, OTHER, SLIM, CONSOLE, MOVE, DOOR)

# (파일, 둘러싼 함수) → (그 안의 자리 수, 갈래, 까닭). 함수 밖이면 함수 자리가 "" 다.
SITES = {
    # 문 — 파일이냐 문이냐를 정하고 여는 자리
    ("tracker.py", "connect"): (1, DOOR, "`dbdoor.side` 가 파일이라고 한 때만 바로 연다"),
    ("tracker.py", "connect_ro"): (1, DOOR, "읽기 전용 — `dbdoor.side` 가 파일이라고 한 때만 바로 연다"),
    ("tracker.py", "connect_plain"): (1, DOOR, "표를 안 까는 쓰기 연결(배포 전의 코드가 쓴다) — `dbdoor.side` 가 파일이라고 한 때만 바로 연다"),
    ("work.py", "_Ledger._open"): (1, DOOR, "일 장부의 가벼운 연결 — 머지 워커가 작업자 PC 에서도 쓴다. 문이면 `dbdoor.connect`"),
    ("dbdoor.py", "_Session._open"): (2, DOOR, "문 자신이 DB 파일을 연다"),
    ("dbdoor.py", "_shape"): (1, DOOR, "행 꼴을 만드는 메모리 DB"),
    # 곁의 프로그램 — 진입점이 `dbdoor.beside` 를 부른다(콘솔의 색인기·점검 스레드도 여기다)
    ("bin/uninstall", ""): (1, BESIDE, "지우기 전에 서버로 못 보낸 줄을 센다"),
    ("state_backup.py", "_copy_db"): (3, BESIDE, "백업 — 파일을 sqlite backup API 로 뜬다"),
    ("dbguard.py", "_read_problem"): (1, BESIDE, "DB 깨짐 점검 — 파일을 새 연결로 읽는다"),
    ("indexer.py", "_ro"): (1, BESIDE, "색인의 원천 DB 를 읽는다"),
    ("namesrc.py", "_tracker_ro"): (1, BESIDE, "이름 색인의 원천 — 색인기만 부른다"),
    ("prebuild_worker.py", "isolate"): (1, BESIDE, "콘솔의 자식이 원래 `connect` 를 쥐고 query_only 를 건다"),
    ("slimdb.py", "read"): (1, BESIDE, "다리가 작은 읽기 사본을 짓는다 — 원본을 읽기 전용으로 연다"),
    ("installrec.py", "joined"): (1, BESIDE, "설치가 콘솔을 띄우기 전에 아무것도 안 만들고 합류를 본다"),
    # 콘솔 안 — 콘솔 프로세스(beside)에서만 부른다
    ("auth.py", "_light_connect"): (1, CONSOLE, "콘솔과 팀 서버가 요청마다 여는 사람 확인·세션 갱신"),
    ("changes.py", "Watcher._open"): (1, CONSOLE, "화면 갱신을 알리는 지켜보기 스레드"),
    ("dash_collect.py", "open_ro"): (1, CONSOLE, "대시보드 화면의 읽기"),
    ("search.py", "_existing_reports"): (1, CONSOLE, "검색 경로의 읽기"),
    ("search.py", "issue_words"): (1, CONSOLE, "검색 경로의 읽기"),
    ("searchpreview.py", "_tracker_ro"): (1, CONSOLE, "검색 미리보기의 읽기"),
    ("searchrecent.py", "_ro"): (1, CONSOLE, "검색 최근 항목의 읽기"),
    ("searchstream.py", "_tracker_ro"): (1, CONSOLE, "검색 흐름의 읽기"),
    # 작은 사본 — 작업자 PC 에서는 다리가 놓는 읽기 전용 사본을 바로 읽는다(계획서 4절). 문이 닫혀도 돈다
    ("statusline_merge.py", "main"): (1, SLIM, "상태 줄의 머지 수집기"),
    ("config.py", "_registry_ro"): (1, SLIM, "저장소 목록 — 워크트리 삭제 막이가 읽는다"),
    ("claude-plugin/hooks/subagent-model.py", "read_settings"): (1, SLIM, "subagent 모델 훅"),
    # 다른 DB — 관제소의 `tracker.db` 가 아니다
    ("slimdb.py", "build"): (1, OTHER, "작은 읽기 사본을 담는 메모리 DB"),
    ("tracker.py", "check_plugin_schema"): (1, OTHER, "플러그인 표를 재는 메모리 DB"),
    ("indexer.py", "connect_rw"): (2, OTHER, "본문 색인 DB"),
    ("textindex.py", "_conn"): (1, OTHER, "본문 색인 DB"),
    ("searchscan.py", "_run"): (1, OTHER, "본문 색인 DB"),
    ("talk.py", "connect"): (1, OTHER, "발화 캐시의 스캔 DB"),
    ("talk.py", "indexed_at"): (1, OTHER, "발화 캐시의 스캔 DB"),
    ("talk.py", "stats"): (1, OTHER, "발화 캐시의 스캔 DB"),
    ("usagescan.py", "connect"): (1, OTHER, "토큰 사용량 DB"),
    ("usagescan.py", "open_ro"): (1, OTHER, "토큰 사용량 DB"),
    ("instowner.py", "_owned_ro"): (1, OTHER, "같은 PC 의 다른 벌의 DB"),
    ("stagelog.py", "_dry_run"): (1, OTHER, "`--db` 로 준 사본"),
    ("plugins/google/live/calendar-drag.mjs", ""): (11, OTHER, "라이브 하네스의 사본 DB"),
    ("plugins/google/live/calendar-grid.mjs", ""): (1, OTHER, "라이브 하네스의 사본 DB"),
    ("plugins/google/live/calendar-issue.mjs", ""): (1, OTHER, "라이브 하네스의 사본 DB"),
    # 이관과 되살리기
    ("migrate.py", "connect_ro"): (1, MOVE, "개인 콘솔에서 팀 콘솔로 옮길 때 읽는다"),
    ("migrate.py", "_export"): (1, MOVE, "옮길 묶음 `bundle.db`"),
    ("bin/backfill-decisions", "_dry_run_copy"): (2, MOVE, "한 번 쓰는 되채우기의 임시 사본"),
    ("consolecopy_restore.py", "check_db"): (1, MOVE, "되살린 사본의 점검"),
    ("console_move.py", "_copy_db"): (2, MOVE, "관제소를 옮길 때 보낼 사본 뜨기와 점검"),
    ("fromcopy.py", "checked"): (1, MOVE, "켜기 앞에 사본의 DB 를 읽어 점검"),
    ("fromcopy.py", "_aim"): (1, MOVE, "앉기 앞에 받은 DB 의 ssh 대상을 풀린 주소로"),
}

# 파일 곁에서 돌아야 하는 프로그램의 진입점 — 모두 `dbdoor.beside` 를 부른다(`dbdoor.py` 의 `serve` 는 문 자신이라 `_serving` 이 맡는다).
BESIDE_ENTRIES = (
    "console.py", "prebuild_worker.py", "searchscan.py", "talk.py", "indexer.py", "dbguard.py", "consolecopy.py",
    "pclink.py",
    "bin/backup-state", "bin/console-copy", "bin/console-move", "bin/install", "bin/uninstall", "bin/migrate",
)

_TOP_SKIP = {"tests", "specs", "evidence", "plans", "docs", "server"}
_DIR_SKIP = TREE_SKIP | {"tests", ".pytest_cache"}
# 셸의 명령 자리에 선 `sqlite3` — `import os, sqlite3` 같은 파이썬 글은 아니다.
_SHELL_CLI = re.compile(r"(?:^\s*|[;&|(`]\s*|\$\(\s*)(?:command\s+)?sqlite3\s", re.M)
_CODE_CONNECT = re.compile(r"sqlite3\.connect\(")
_STR_CLI = re.compile(r"(?:^|[;&|]\s*)sqlite3\s+[-\"'$~./A-Za-z{]")


def _files():
    """`(상대 경로, 갈래 python|shell|js)`."""
    for dirpath, dirnames, filenames in os.walk(WD):
        top = dirpath == WD
        dirnames[:] = sorted(d for d in dirnames if d not in _DIR_SKIP and not (top and d in _TOP_SKIP))
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, WD).replace(os.sep, "/")
            if name == "conftest.py":
                continue
            if name.endswith(".py"):
                yield rel, "python"
            elif name.endswith((".sh", ".bash")):
                yield rel, "shell"
            elif name.endswith((".js", ".mjs", ".cjs", ".ts")):
                yield rel, "js"
            elif "." not in name:
                try:
                    with open(path, "rb") as f:
                        head = f.readline(200)
                except OSError:
                    continue
                if head.startswith(b"#!"):
                    yield rel, "python" if b"python" in head else "shell" if b"sh" in head else "js"


class _Openers(ast.NodeVisitor):
    """파이썬 한 파일에서 `sqlite3.connect` 를 가리키는 자리와 `sqlite3` 명령 글을 둘러싼 함수 이름으로 모은다."""

    def __init__(self, tree):
        self.modules, self.names, self.found, self._stack = {"sqlite3"}, set(), [], []
        docs, argv = set(), set()
        for n in ast.walk(tree):
            # 모듈 이름 목록의 「sqlite3」와 명령 목록의 첫 칸·`which("sqlite3")` 를 가른다
            if isinstance(n, (ast.List, ast.Tuple)) and n.elts:
                argv.add(id(n.elts[0]))
            elif isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", "")) == "which":
                argv |= {id(a) for a in n.args}
            if isinstance(n, ast.Import):
                self.modules |= {a.asname for a in n.names if a.name == "sqlite3" and a.asname}
            elif isinstance(n, ast.ImportFrom) and n.module == "sqlite3":
                self.names |= {a.asname or a.name for a in n.names if a.name == "connect"}
            elif isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
                docs.add(id(n.value))           # 문서 글은 코드가 아니다
        self._docs, self._argv = docs, argv
        self.visit(tree)

    def _hit(self):
        self.found.append(".".join(self._stack))

    def _scope(self, node):
        self._stack.append(node.name)
        self.generic_visit(node)
        self._stack.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _scope

    def visit_ImportFrom(self, node):
        if node.module == "sqlite3" and any(a.name in ("connect", "*") for a in node.names):
            self._hit()

    def visit_Attribute(self, node):
        if node.attr == "connect" and isinstance(node.ctx, ast.Load) and isinstance(node.value, ast.Name) \
                and node.value.id in self.modules:
            self._hit()
        self.generic_visit(node)

    def visit_Name(self, node):
        if node.id in self.names and isinstance(node.ctx, ast.Load):
            self._hit()

    def visit_Constant(self, node):
        v = node.value
        if isinstance(v, str) and id(node) not in self._docs \
                and ((v == "sqlite3" and id(node) in self._argv) or _CODE_CONNECT.search(v) or _STR_CLI.search(v)):
            self._hit()


def _sites_in(src, kind):
    """한 파일의 글 → 자리마다의 둘러싼 함수 이름 목록."""
    if kind == "python":
        return _Openers(ast.parse(src)).found
    if kind == "js":
        return [""] * len(re.findall(r"""['"`]sqlite3['"`\s]""", src))
    code = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("#"))
    return [""] * (len(_SHELL_CLI.findall(code)) + len(_CODE_CONNECT.findall(code)))


def _read(rel):
    with open(os.path.join(WD, rel), encoding="utf-8") as f:
        return f.read()


def _scan():
    out = {}
    for rel, kind in _files():
        if "sqlite3" not in (src := _read(rel)):
            continue
        for func in _sites_in(src, kind):
            out[(rel, func)] = out.get((rel, func), 0) + 1
    return out


HOW = f"""
DB 를 바로 여는 자리가 목록(`tests/test_db_openers.py` 의 SITES)과 다르다. 새 자리라면 먼저 고른다:
  · 기본 자리의 DB(관제소의 `tracker.db`)를 작업자 PC 에서도 읽거나 쓰는 코드 → 바로 열지 말고 `tracker.connect()` /
    `tracker.connect_ro()` 를 쓴다(그러면 목록에 안 든다).
  · 그래도 바로 열어야 하면 갈래를 골라 까닭과 함께 적는다: {", ".join(KINDS)}.
    「{BESIDE}」이면 진입점에서 `dbdoor.beside(…)` 를 부르고 BESIDE_ENTRIES 에 올린다.
없어진 자리라면 목록에서 지운다."""


def test_every_db_opener_is_listed():
    found, want = _scan(), {k: v[0] for k, v in SITES.items()}
    diff = [f"  {f} :: {fn or '(함수 밖)'} — 코드 {found.get((f, fn), 0)}곳, 목록 {want.get((f, fn), 0)}곳"
            for f, fn in sorted(set(found) | set(want)) if found.get((f, fn), 0) != want.get((f, fn), 0)]
    assert not diff, "\n".join([HOW, *diff])


def test_every_site_has_a_kind_and_a_reason():
    bad = [k for k, (n, kind, why) in SITES.items() if n < 1 or kind not in KINDS or not why.strip()]
    assert not bad, f"갈래나 까닭이 빈 자리: {bad}"


@pytest.mark.parametrize("src, kind, want", [
    ("import sqlite3\ndef f():\n    sqlite3.connect('a')\n", "python", ["f"]),
    ("import sqlite3 as s\nclass A:\n    def f(self):\n        return s.connect\n", "python", ["A.f"]),
    ("from sqlite3 import connect as c\nc('a')\n", "python", ["", ""]),
    ("import subprocess\ndef f(db):\n    subprocess.run(['sqlite3', db])\n", "python", ["f"]),
    ("def f():\n    return 'sqlite3 -readonly x.db'\n", "python", ["f"]),
    ('def f():\n    """sqlite3.connect(x) 를 설명한다"""\n    return "sqlite3 연결"\n', "python", []),
    ("import shutil\nmods = ('json', 'sqlite3')\nshutil.which('sqlite3')\n", "python", [""]),
    ("#!/bin/bash\n# sqlite3 x\nv=$(sqlite3 \"$db\" 'select 1')\nimport os, sqlite3, sys\n", "shell", [""]),
    ("execFileSync('sqlite3', [DB, sql])\n", "js", [""]),
])
def test_scanner_sees_each_shape(src, kind, want):
    assert _sites_in(src, kind) == want


def _beside_calls(rel):
    """그 진입점의 `dbdoor.beside(…)` 자리 → `(함수나 __main__ 안인가)` 목록. 셸은 들고 있는 파이썬 글을 본다."""
    src = _read(rel)
    with open(os.path.join(WD, rel), "rb") as f:
        head = f.readline(200)
    if head.startswith(b"#!") and b"python" not in head:
        return [True] * len(re.findall(r"^\s*dbdoor\.beside\(", src, re.M))
    out = []

    def walk(node, inside):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inside = True
        elif isinstance(node, ast.If) and "__main__" in ast.dump(node.test):
            inside = True
        if isinstance(node, ast.Call) and isinstance(f := node.func, ast.Attribute) and f.attr == "beside" \
                and isinstance(f.value, ast.Name) and f.value.id == "dbdoor":
            out.append(inside)
        for child in ast.iter_child_nodes(node):
            walk(child, inside)

    walk(ast.parse(src), False)
    return out


@pytest.mark.parametrize("rel", BESIDE_ENTRIES)
def test_beside_entry_says_so_and_not_at_import(rel):
    calls = _beside_calls(rel)
    assert calls, f"{rel} 는 DB 파일 곁의 프로그램인데 `dbdoor.beside` 를 안 부른다"
    assert all(calls), f"{rel} 가 싣기만 해도 `dbdoor.beside` 를 부른다 — 진입점(`__main__` 이나 main) 안에서 불러라"


# ── 주기 진입점은 관제소 PC 만 돈다 ───────────────────────────────────────

@pytest.mark.parametrize("argv", [["talk.py", "refresh"], ["indexer.py", "once"], ["bin/backup-state"], ["remind.py"],
                                  ["merge_worker.py", "--tick"]], ids=lambda a: a[0])
def test_periodic_entry_refuses_on_a_worker_pc(tmp_path, argv):
    home = tmp_path / "wd"
    home.mkdir()
    (home / "owner.json").write_text('{"gen": 1, "here": false, "owner": "tower"}', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update(HOME=str(tmp_path), WATCHDOG_HOME=str(home), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, os.path.join(WD, argv[0]), *argv[1:]], env=env, capture_output=True, text=True,
                       timeout=60)
    assert p.returncode == 3, p.stdout + p.stderr
    assert "관제소 PC 가 아니다" in p.stderr
    assert not (home / "tracker.db").exists()
