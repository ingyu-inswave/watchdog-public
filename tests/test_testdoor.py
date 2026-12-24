"""전체 시험을 DB 문으로 도는 길(이슈 #20676 판 2) — `testdoor.py` 와 문을 끄고 도는 시험의 목록 `door_direct.txt`."""
import ast
import json
import os
import re
import sqlite3
import subprocess
import sys

import pytest

import dbdoor
import testdoor
import tracker

WD = testdoor.WD
THROUGH = os.environ.get(testdoor.ENV) == "1"


def _names(path):
    """시험 파일의 `test_…`·`Class`·`Class::test_…` 이름들."""
    with open(os.path.join(WD, path), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    funcs = (ast.FunctionDef, ast.AsyncFunctionDef)
    out = {n.name for n in tree.body if isinstance(n, (*funcs, ast.ClassDef))}
    out |= {f"{c.name}::{n.name}" for c in tree.body if isinstance(c, ast.ClassDef) for n in c.body if isinstance(n, funcs)}
    return out


def test_every_exception_exists_and_has_a_reason():
    """없는 시험을 적은 줄은 이름이 바뀐 것이다 — 그 시험은 이제 문을 지나는데 목록은 아니라고 말한다."""
    listed = testdoor.direct()
    assert listed, "목록이 비었다 — 읽는 자리가 틀렸다"
    for name, why in listed.items():
        path, sep, rest = name.partition("::")
        assert re.fullmatch(r"(tests|secret-scrub/tests|plugins/\w+/tests)/test_\w+\.py", path), name
        assert os.path.isfile(os.path.join(WD, path)), f"없는 파일이다: {name}"
        assert not sep or rest.partition("[")[0] in _names(path), f"없는 시험이다: {name}"
        assert len(why) >= 10, f"까닭이 너무 짧다: {name}"


@pytest.mark.parametrize("text", ["tests/a.py", "tests/a.py —", " — 까닭", "tests/a.py - 까닭",
                                  "tests/a.py — 까닭\ntests/a.py — 또"])
def test_a_line_without_a_reason_is_refused(text):
    with pytest.raises(ValueError, match="째 줄"):
        testdoor.parse(text)


def test_an_entry_covers_its_file_class_or_test():
    names = testdoor.parse("# 설명\n\ntests/a.py — 까닭\ntests/b.py::T — 까닭\ntests/c.py::t — 까닭\ntests/d.py::t[x::y] — 까닭\n")
    for yes in ("tests/a.py::t", "tests/a.py::T::t[1]", "tests/b.py::T::t", "tests/c.py::t", "tests/c.py::t[a::b]", "tests/d.py::t[x::y]"):
        assert testdoor.goes_direct(yes, names), yes
    for no in ("tests/b.py::t", "tests/b.py::T2::t", "tests/c.py::t2", "tests/d.py::t", "tests/d.py::t[x]"):
        assert not testdoor.goes_direct(no, names), no


@pytest.fixture(scope="module")
def early(tmp_path_factory):
    """함수 범위 고정물보다 먼저 서는 것도 문을 지나야 한다."""
    c = tracker.connect(str(tmp_path_factory.mktemp("early") / "t.db"))
    yield type(c)
    c.close()


def test_connect_goes_where_this_run_says(early, tmp_path):
    want = dbdoor.Conn if THROUGH else sqlite3.Connection
    c = tracker.connect(str(tmp_path / "t.db"))
    try:
        assert type(c) is early is want
        assert c.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 0
    finally:
        c.close()


@pytest.mark.skipif(THROUGH, reason="이미 문을 지나는 판이다")
def test_the_switch_starts_a_door_and_takes_it_down(tmp_path):
    env = {**os.environ, testdoor.ENV: "1", testdoor.LOG_ENV: str(tmp_path), dbdoor.TEST_ENV: "/물려받은/값"}
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                        f"{os.path.relpath(__file__, WD)}::test_connect_goes_where_this_run_says"],
                       cwd=WD, env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    got = json.loads((tmp_path / "stats.jsonl").read_text())
    assert got["conns"] == 2 and got["stmts"] > 2 and not got["lost"] and not got["reconnects"]
    assert not os.path.exists(f"/proc/{got['door']}"), "문이 남았다"
