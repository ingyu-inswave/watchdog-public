"""팀 모드가 다시 들어오지 않는 그물(이슈 #2294 판 B 3.13·작업 9).

팀 모드 갈래(`config.is_team()` 과 그 짝들)는 판 B 가 모두 걷었고, 팀 쪽 몫은 서버 모듈(`server/`)이 맡는다.
시험·`specs/` 밖의 `.py` 와 `bin/*` 에서 아래 이름이 낱말로 0건이어야 하고, 지운 모듈을 import 하는 줄도 0건이어야
한다. 낱말로 재는 까닭: 판 C 가 더할 `teamrange.is_team_id` 같은 다른 이름은 걸리지 않아야 한다.

이 시험이 빨개지면 걷은 갈래를 되살린 것이다 — 팀에서만 필요한 일은 서버 모듈에 짓는다.
"""
import ast
import os
import re
import subprocess

import pytest

import pubgate
from helpers import in_work_checkout

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

BANNED_NAMES = ("is_team", "CONSOLE_MODE", "WATCHDOG_MODE", "executor_conf")
BANNED_RE = re.compile(r"\b(" + "|".join(BANNED_NAMES) + r")\b")

# 판 B 작업 8 이 지운 모듈(3.13 「통째로 지우는 모듈」).
REMOVED_MODULES = ("executor_api", "executor", "executor_beat", "sesstoken", "sessowner", "team_merge_exec",
                   "team_queue", "merge_bundles", "pool", "pool_page", "setup_page", "setup_check", "menu_counts",
                   "people_api")
REMOVED_BINS = ("executor", "submit", "user")


def _candidates():
    """(상대경로) — 작업 체크아웃이면 git 이 아는 파일(추적 + 무시 안 된 새 파일), 아니면 트리를 걷는다.

    발행 pytest 는 `git archive` 로 뜬 사본(git 저장소가 아니거나 남의 저장소 안)에서 돈다(이슈 #2381). 거기서는
    무시 파일이 애초에 없으니 발행 게이트와 같은 걷기(`pubgate.files` — 캐시·`.git` 이름은 뺀다)로 같은 그물을 친다."""
    if in_work_checkout():
        out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                             cwd=WD, capture_output=True, text=True, check=True).stdout
        return sorted(set(filter(None, out.split("\0"))))
    return [rel for _full, rel in pubgate.files(WD)]


def _files():
    """잴 파일 — `_candidates` 가운데 시험·`specs/` 밖의 `.py` 와 `bin/` 의 파일."""
    for rel in _candidates():
        parts = rel.split("/")
        if parts[0] == "specs" or "tests" in parts[:-1] or parts[-1] == "conftest.py":
            continue
        full = os.path.join(WD, rel)
        if not os.path.isfile(full):
            continue                                   # 지운 채 아직 커밋 안 한 파일
        if rel.endswith(".py") or (parts[0] == "bin" and len(parts) == 2):
            yield rel, full


def _read(full):
    with open(full, encoding="utf-8", errors="replace") as f:
        return f.read()


MUST_FIND = {"config.py", "console.py", "auth.py", "bin/deploy-console", "server/api.py"}


def test_files_are_found():
    rels = {rel for rel, _ in _files()}
    assert MUST_FIND <= rels


def test_walk_finds_files_without_git():
    """git 없는 길(발행 트리의 `pubgate.files` 걷기)을 작업 체크아웃에서도 직접 잰다 — 이 길은 발행 때만 타서,
    깨지면 머지 게이트는 초록인 채 공개 발행만 빨개진다(이슈 #2382)."""
    walked = {rel for _full, rel in pubgate.files(WD)}
    assert MUST_FIND <= walked
    assert not any(rel.startswith(".git/") or "/__pycache__/" in rel for rel in walked)


def test_no_team_mode_names():
    hits = []
    for rel, full in _files():
        for n, line in enumerate(_read(full).splitlines(), 1):
            if BANNED_RE.search(line):
                hits.append(f"{rel}:{n}: {line.strip()[:120]}")
    assert not hits, "팀 모드 이름이 돌아왔다:\n" + "\n".join(hits)


def _imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield node.lineno, a.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.lineno, node.module.split(".")[0]


_SHELL_IMPORT = re.compile(r"^\s*(?:import|from)\s+(" + "|".join(REMOVED_MODULES) + r")\b", re.M)


def test_no_import_of_removed_modules():
    hits = []
    for rel, full in _files():
        text = _read(full)
        try:
            tree = ast.parse(text)
        except SyntaxError:                            # 셸 스크립트 — 안에 박은 파이썬 줄을 글로 잰다
            hits += [f"{rel}: import {m.group(1)}" for m in _SHELL_IMPORT.finditer(text)]
            continue
        hits += [f"{rel}:{n}: import {mod}" for n, mod in _imports(tree) if mod in REMOVED_MODULES]
    assert not hits, "지운 모듈을 import 한다:\n" + "\n".join(hits)


@pytest.mark.parametrize("name", REMOVED_MODULES)
def test_removed_module_files_stay_gone(name):
    assert not os.path.exists(os.path.join(WD, name + ".py"))


@pytest.mark.parametrize("name", REMOVED_BINS)
def test_removed_bins_stay_gone(name):
    assert not os.path.exists(os.path.join(WD, "bin", name))


def test_ratchet_catches_a_planted_name():
    """그물이 실제로 걸리는지 — 심은 줄은 잡고, 판 C 의 `is_team_id` 같은 다른 이름은 놓아준다."""
    assert BANNED_RE.search("    if config.is_team():")
    assert BANNED_RE.search('os.environ.get("WATCHDOG_MODE")')
    assert not BANNED_RE.search("teamrange.is_team_id(n)")
    assert not BANNED_RE.search("SITE_CONSOLE_MODES = 1")
    tree = ast.parse("import sesstoken\nfrom team_queue import x\nimport executor_api.sub\n")
    assert {mod for _n, mod in _imports(tree)} == {"sesstoken", "team_queue", "executor_api"}
