"""DB 문(이슈 #20676 판 2) — 파일을 바로 연 것과 같은 답을 내나, 끊겼을 때 잃거나 두 번 쓰지 않나.

문은 진짜 자식 프로세스다. 죽는 자리는 문의 `_seam` 에 끼운 함수가 정한다 — 「그쯤 됐겠지」 하고 기다리지 않는다."""
import array
import datetime
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

import pytest

import dbdoor
import owner
import tracker
import wdhome

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 자식의 머리: 상수를 줄이고 이음매를 끼운 뒤 진짜 `main` 을 돈다. 이음매는 `arm` 파일이 있을 때 한 번만 듣는다.
HEAD = """
import os, signal, sys, time
import dbdoor
for k, v in {const!r}.items():
    assert hasattr(dbdoor, k)
    setattr(dbdoor, k, v)
def seam(where):
    if where == {where!r}:
        try:
            os.unlink({arm!r})
        except FileNotFoundError:
            return
        os.kill(os.getpid(), signal.{sig})
dbdoor._seam = seam if {where!r} else None
sys.exit(dbdoor.main({argv!r}))
"""


class Door:
    def __init__(self, d, *, any_path=True, sock="door.sock", where="", sig="SIGKILL", env=None, **const):
        self.d, self.sock, self.arm_file = d, os.path.join(d, sock), os.path.join(d, "arm")
        self.any_path, self.where, self.sig, self.const = any_path, where, sig, const
        self.env = {**os.environ, "PYTEST_CURRENT_TEST": "door", **(env or {})}
        self.env.pop(dbdoor.TEST_ENV, None)
        self.procs = []

    def start(self):
        argv = ["serve", "--sock", self.sock, "--until-eof"] + (["--any-path"] if self.any_path else [])
        code = HEAD.format(const=self.const, where=self.where, arm=self.arm_file, sig=self.sig, argv=argv)
        p = subprocess.Popen([sys.executable, "-c", code], cwd=WD, env=self.env, stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL)
        self.procs.append(p)
        return self

    @property
    def proc(self):
        return self.procs[-1]

    def arm(self):
        open(self.arm_file, "w").close()

    def kill(self):
        self.proc.kill()
        self.proc.wait()

    def again_when_dead(self):
        """지금 문이 죽으면 곧바로 새 문을 띄운다."""
        old = self.proc

        def go():
            old.wait()
            self.start()
        t = threading.Thread(target=go)
        t.start()
        return t

    def stop(self):
        for p in self.procs:
            p.kill()
            p.wait()
            p.stdin.close()


@pytest.fixture
def short(monkeypatch):
    """소켓을 둘 짧은 자리 — 유닉스 소켓의 이름은 107바이트까지라 pytest 의 tmp_path 가 넘을 수 있다."""
    d = tempfile.mkdtemp(prefix="wddoor-")
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def make(short, monkeypatch):
    made = []

    def go(**kw):
        door = Door(short, **kw).start()
        made.append(door)
        monkeypatch.setenv(dbdoor.TEST_ENV, door.sock)
        return door
    yield go
    for door in made:
        door.stop()


@pytest.fixture
def door(make):
    return make()


@pytest.fixture
def db(tmp_path):
    p = str(tmp_path / "t.db")
    c = sqlite3.connect(p)
    c.executescript("PRAGMA journal_mode=WAL; CREATE TABLE t(id INTEGER PRIMARY KEY, a, b);"
                    "CREATE TABLE door_commit(id TEXT PRIMARY KEY, at TEXT) WITHOUT ROWID;")
    c.close()
    return p


def raw(p, sql, *a):
    c = sqlite3.connect(p)
    try:
        return c.execute(sql, a).fetchall()
    finally:
        c.close()


# ── 파일과 같은 답 ────────────────────────────────────────────────────────

class SubStr(str):
    pass


class SubInt(int):
    pass


class Conforms:
    def __conform__(self, proto):
        return "맞춘 값"


def _gen(n):
    for i in range(n):
        yield (i, f"g{i}")


X, M, S = "execute", "executemany", "executescript"
SAME = {
    "값의 형": [(X, "SELECT ?,?,?,?,?,?,?", (None, True, 3, -2.5, "글\x00자", b"\x00\xff", bytearray(b"ab"))),
             (X, "SELECT ?,?,?", (float("inf"), float("-inf"), float("nan"))), (X, "SELECT ?, ?", (-0.0, 1e308)),
             (X, "SELECT ?,?", (2**63 - 1, -2**63)), (X, "SELECT ?", (2**63,)), (X, "SELECT ?", (10**5000,)),
             (X, "SELECT ?,?", (SubStr("s"), SubInt(7))), (X, "SELECT ?", (Conforms(),)), (X, "SELECT ?", ("\ud800",)),
             (X, "SELECT ?", ("\ud83d\ude00".encode("utf-16", "surrogatepass").decode("utf-16"),)),
             (X, "SELECT ?", ("\ud83d" + "\ude00",)), (X, "SELECT ?", (memoryview(b"xyz"),)),
             (X, "SELECT ?", (array.array("b", [1, 2]),)), (X, "SELECT ?", ("",)), (X, "SELECT ?", (b"",))],
    "못 넣는 값": [(X, "SELECT ?", (object(),)), (X, "SELECT ?", ((1, 2),)), (X, "SELECT ?", ([1],)), (X, "SELECT ?", ({"$b": "x"},)),
              (X, "SELECT ?", ({1, 2},)), (X, "SELECT ?", 5), (X, "SELECT ?", None), (X, "SELECT ?", {1}), (X, "SELECT ?", "ab"),
              (X, "SELECT ?", "a"), (X, "SELECT ?", ()), (X, "SELECT ?", (1, 2)), (X, "SELECT :a", {}), (X, "SELECT :a", (1,)),
              (X, "SELECT ?", {"a": 1}), (X, "SELECT :a", {"a": object()}), (X, "SELECT 1; SELECT 2"), (X, "SELECT 1\x00")],
    "이름으로": [(X, "SELECT :a, @b, $c", {"a": 1, "b": b"q", "c": None, "남음": object()}),
             (X, "INSERT INTO t(a,b) VALUES(:x,:y)", {"x": "ㄱ", "y": 2})],
    "이름과 행": [(X, "SELECT 1 a, 2 a, 3 A, 4 'x\"y', 5 [대 괄호], 6 ''"), (X, "SELECT 1"), (X, ""), (X, "-- 말만"), (X, "  /* a */ SELECT 1"),
              (X, "SELECT 1 WHERE 0"), (X, "SELECT * FROM t"), (X, "PRAGMA table_info(t)"), (X, "EXPLAIN SELECT 1")],
    "쓰기": [(X, "INSERT INTO t(a) VALUES(1)"), (X, "SELECT * FROM t"), (X, "UPDATE t SET a=2 WHERE a=1"),
           (X, "UPDATE t SET a=2 WHERE a=77"), (M, "INSERT INTO t(a,b) VALUES(?,?)", lambda: _gen(5)), (X, "SELECT count(*) FROM t"),
           (X, "SELECT total_changes(), changes(), last_insert_rowid()"), ("commit",),
           (X, "INSERT INTO t(a) VALUES(9) RETURNING id, a"), (X, "REPLACE INTO t(id,a) VALUES(1,5)"),
           (X, "WITH q AS (SELECT 3 z) INSERT INTO t(a) SELECT z FROM q"), ("rollback",), (X, "DELETE FROM t"), (X, "SELECT * FROM t"),
           ("commit",), (X, "SELECT * FROM t"), ("commit",), ("rollback",)],
    "여럿": [(M, "INSERT INTO t(a,b) VALUES(?,?)", []), ("rollback",), (M, "INSERT INTO t(a) VALUES(:v)", [{"v": 1}, {"v": b"2"}]),
           (M, "INSERT INTO t(a) VALUES(?)", 5), (M, "INSERT INTO t(a) VALUES(?)", [(1,), (object(),)]), (M, "SELECT ?", [(1,)]),
           (M, "INSERT INTO t(a) VALUES(?)", [5]), ("commit",), (X, "SELECT a FROM t")],
    "스크립트": [(X, "INSERT INTO t(a) VALUES(1)"), (S, "CREATE TABLE u(x); INSERT INTO u VALUES(1);"), (X, "SELECT * FROM u"),
             ("rollback",), (X, "SELECT * FROM t"), (S, "INSERT INTO u VALUES(2); 틀린 말;"), (X, "SELECT * FROM u"),
             (S, "BEGIN; INSERT INTO u VALUES(3);"), ("rollback",), (X, "SELECT * FROM u"), (S, 5), (S, "")],
    "손으로 여는 트랜잭션": [(X, "BEGIN IMMEDIATE"), (X, "INSERT INTO t(a) VALUES(1)"), (X, "BEGIN"), (X, "COMMIT"), (X, "COMMIT"),
                   (X, "ROLLBACK"), (X, "BEGIN"), (X, "ROLLBACK"), (X, "SAVEPOINT s"), (X, "INSERT INTO t(a) VALUES(2)"),
                   (X, "ROLLBACK TO s"), (X, "RELEASE s"), (X, "SELECT a FROM t"), (X, "BEGIN"), (X, "CREATE TABLE v(x)"), ("rollback",),
                   (X, "SELECT * FROM v"), (X, "BEGIN"), (X, "CREATE TABLE v(x)"), (X, "END"), (X, "SELECT * FROM v")],
    "오류": [(X, "SELECT x FROM t"), (X, "말이 안 됨"), (X, "INSERT INTO t(id) VALUES(1)"), (X, "INSERT INTO t(id) VALUES(1)"),
           (X, "SELECT count(*) FROM t"), ("commit",), (X, "INSERT INTO t(id) VALUES('글')"), (X, 5), (M, 5, []),
           (X, "SELECT CAST(x'ff' AS TEXT)"), (X, "PRAGMA user_version=3"), (X, "PRAGMA user_version")],
    "늦춘 외래 열쇠": [(S, "CREATE TABLE p(id INTEGER PRIMARY KEY); CREATE TABLE k(p REFERENCES p(id) DEFERRABLE INITIALLY DEFERRED);"),
                 (X, "PRAGMA foreign_keys=ON"), (X, "INSERT INTO k VALUES(9)"), ("commit",), (X, "SELECT * FROM k"), ("commit",),
                 (X, "INSERT INTO p VALUES(9)"), ("commit",), (X, "SELECT * FROM k")],
    "자동 커밋": [("iso", None), (X, "INSERT INTO t(a) VALUES(1)"), ("rollback",), (X, "SELECT a FROM t"), ("iso", "immediate"),
              (X, "INSERT INTO t(a) VALUES(2)"), ("iso", None), ("rollback",), (X, "SELECT a FROM t"), ("iso", "이상한 값"), ("iso", 5),
              ("iso", ""), (X, "DELETE FROM t"), ("rollback",), (X, "SELECT a FROM t")],
}


def _step(c, cu, step):
    """한 걸음의 결과 — 값이든 예외든 견줄 수 있는 꼴로."""
    op, a = step[0], [x() if callable(x) and not isinstance(x, type) else x for x in step[1:]]
    try:
        if op in ("commit", "rollback"):
            out = getattr(c, op)()
        elif op == "iso":
            c.isolation_level = a[0]
            out = c.isolation_level
        else:
            got = getattr(cu, op)(*a)
            assert got is cu
            rows = None if op == S else cu.fetchall()
            out = (rows and [tuple(r) for r in rows], rows and [type(r).__name__ for r in rows],
                   rows and [r.keys() for r in rows], rows and [[type(v) for v in r] for r in rows], cu.description)
    except Exception as e:  # noqa: BLE001
        out = (type(e), str(e), getattr(e, "sqlite_errorcode", None), getattr(e, "sqlite_errorname", None))
    return repr(out), cu.rowcount, cu.lastrowid, c.in_transaction, c.total_changes


@pytest.mark.parametrize("name", SAME)
def test_same_as_file(name, door, tmp_path):
    seen = {}
    for kind in ("file", "door"):
        p = str(tmp_path / f"{kind}.db")
        c = sqlite3.connect(p) if kind == "file" else dbdoor.connect(p)
        c.row_factory = sqlite3.Row
        c.executescript("PRAGMA journal_mode=WAL; CREATE TABLE t(id INTEGER PRIMARY KEY, a, b);"
                        "CREATE TABLE door_commit(id TEXT PRIMARY KEY, at TEXT) WITHOUT ROWID;")
        cu = c.cursor()
        seen[kind] = [_step(c, cu, s) for s in SAME[name]]
        c.close()
    for step, a, b in zip(SAME[name], seen["file"], seen["door"]):
        assert b == a, step


def _both(db):
    f = sqlite3.connect(db)
    return f, dbdoor.connect(db)


def test_rows_are_real_rows(door, db):
    f, d = _both(db)
    for c in (f, d):
        c.row_factory = sqlite3.Row
        r = c.execute("SELECT 1 a, 'ㄴ' AS B, 3 a").fetchone()
        assert type(r) is sqlite3.Row and r["a"] == 1 and r["b"] == "ㄴ" and r[2] == 3 and r.keys() == ["a", "B", "a"]
        assert dict(r) and len(r) == 3 and r[-1] == 3
        with pytest.raises(IndexError):
            r["없다"]
    assert f.execute("SELECT 1 a, 2 b").fetchone() == d.execute("SELECT 1 a, 2 b").fetchone()       # Row 끼리 같다
    assert hash(f.execute("SELECT 1 a").fetchone()) == hash(d.execute("SELECT 1 a").fetchone())


def test_cursor_reads_the_same_way(door, db):
    f, d = _both(db)
    q = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<7) SELECT i FROM n"
    got = []
    for c in (f, d):
        cu = c.execute(q)
        got.append([cu.arraysize, cu.fetchone(), cu.fetchmany(), cu.fetchmany(2), cu.fetchmany(size=0) if sys.version_info < (3, 14)
                    else None, next(cu, None), list(cu), cu.fetchone(), cu.fetchall(), cu.fetchmany(3)])
        cu.arraysize = 3
        got[-1].append(cu.execute(q).fetchmany())
        assert cu.connection is c
        cu.close()
        for call in (cu.fetchone, cu.fetchall, lambda: cu.execute("SELECT 1"), lambda: next(cu)):
            with pytest.raises(sqlite3.ProgrammingError, match="closed cursor"):
                call()
    assert got[0] == got[1]


def test_row_factory_of_any_kind(door, db):
    f, d = _both(db)

    class Sub(sqlite3.Row):
        pass

    for factory in (None, sqlite3.Row, Sub, lambda cur, r: {c[0]: v for c, v in zip(cur.description, r)}, lambda cur, r: r[0]):
        out = []
        for c in (f, d):
            c.row_factory = factory
            cu = c.cursor()
            c.row_factory = None                    # 커서는 만들 때의 것을 든다
            r = cu.execute("SELECT 1 a, x'00' b").fetchone()
            out.append((type(r), tuple(r) if isinstance(r, sqlite3.Row) else r))
        assert out[0] == out[1]


def test_context_manager(door, db):
    for i, c in enumerate(_both(db)):
        with c as same:
            assert same is c
            c.execute("INSERT INTO t(a) VALUES(1)")
        assert not c.in_transaction
        with pytest.raises(KeyError):
            with c:
                c.execute("INSERT INTO t(a) VALUES(2)")
                raise KeyError
        assert not c.in_transaction and len(raw(db, "SELECT * FROM t")) == i + 1
        c.executescript("CREATE TABLE IF NOT EXISTS p(id INTEGER PRIMARY KEY);"
                        "CREATE TABLE IF NOT EXISTS k(p REFERENCES p(id) DEFERRABLE INITIALLY DEFERRED); PRAGMA foreign_keys=ON;")
        with pytest.raises(sqlite3.IntegrityError):
            with c:
                c.execute("INSERT INTO k VALUES(9)")
        assert not c.in_transaction and raw(db, "SELECT * FROM k") == []        # 커밋이 지면 되돌린다
        c.close()


def test_use_after_close_and_from_another_thread(door, db):
    for c in _both(db):
        cu = c.execute("SELECT 1")
        seen = []

        def other():
            for call in (lambda: c.execute("SELECT 1"), cu.fetchone, c.commit, c.rollback, c.close, c.cursor):
                try:
                    seen.append(call())
                except Exception as e:  # noqa: BLE001
                    seen.append((type(e), str(e).split(".")[0]))
        t = threading.Thread(target=other)
        t.start()
        t.join()
        assert seen == [(sqlite3.ProgrammingError, "SQLite objects created in a thread can only be used in that same thread")] * 6
        c.close()
        c.close()
        for call in (lambda: c.execute("SELECT 1"), cu.fetchone, c.commit, c.rollback, c.cursor, lambda: c.in_transaction,
                     lambda: c.total_changes, lambda: c.isolation_level, c.__enter__):
            with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
                call()


def test_close_leaves_a_clean_file(door, db):
    c = dbdoor.connect(db)
    c.execute("INSERT INTO t(a) VALUES(1)")
    c.commit()
    assert os.path.exists(db + "-wal")
    c.close()
    assert not os.path.exists(db + "-wal")


def test_unknown_settings_are_refused_not_ignored(door, db):
    c = dbdoor.connect(db)
    with pytest.raises(AttributeError):
        c.foo = 1
    for call in (lambda: c.set_progress_handler(None, 0), lambda: c.create_function("f", 0, int), lambda: c.backup(c)):
        with pytest.raises(sqlite3.NotSupportedError, match="문 너머"):
            call()
    with pytest.raises(sqlite3.NotSupportedError):
        c.text_factory = bytes


def test_dates_and_dump(door, db):
    f, d = _both(db)
    with pytest.warns(DeprecationWarning):
        d.execute("INSERT INTO t(a) VALUES(?)", (datetime.date(2026, 12, 24),))
    d.commit()
    assert list(f.iterdump()) == list(d.iterdump()) and any("2026-12-24" in x for x in d.iterdump())


def test_big_answers_and_values(door, db):
    c = dbdoor.connect(db)
    big = os.urandom(3 << 20)
    assert c.execute("SELECT ?, ?", (big, "가" * 700000)).fetchone() == (big, "가" * 700000)
    c.executemany("INSERT INTO t(a,b) VALUES(?,?)", ((i, str(i) * 20) for i in range(20000)))
    c.commit()
    assert len(c.execute("SELECT * FROM t").fetchall()) == 20000


def test_locks_between_connections(door, db):
    a, b = dbdoor.connect(db), dbdoor.connect(db, busy=0)
    a.execute("BEGIN IMMEDIATE")
    with pytest.raises(sqlite3.OperationalError, match="^database is locked$") as e:
        b.execute("BEGIN IMMEDIATE")
    assert e.value.sqlite_errorname == "SQLITE_BUSY" and not b.in_transaction
    a.close()                               # 닫으면 답이 온 뒤라 곧바로 풀려 있다
    b.execute("BEGIN IMMEDIATE")
    b.rollback()


def test_read_only(door, db, tmp_path):
    c = dbdoor.connect(db, ro=True)
    assert c.execute("SELECT count(*) FROM t").fetchone() == (0,)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        c.execute("INSERT INTO t(a) VALUES(1)")
    with pytest.raises(sqlite3.OperationalError, match="unable to open") as e:
        dbdoor.connect(str(tmp_path / "없다.db"), ro=True)
    assert e.value.sqlite_errorname == "SQLITE_CANTOPEN" and not (tmp_path / "없다.db").exists()


SLOW = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n) SELECT max(i) FROM n"


def test_limit_cuts_a_slow_statement(door, db):
    for c in _both(db):
        dbdoor.limit(c, 0.2)
        with pytest.raises(sqlite3.OperationalError, match="interrupted") as e:
            c.execute(SLOW).fetchall()
        assert e.value.sqlite_errorname == "SQLITE_INTERRUPT"
        dbdoor.limit(c, None)
        assert c.execute("SELECT 1").fetchone() == (1,)


# ── 문장의 갈래(순수) ─────────────────────────────────────────────────────

@pytest.mark.parametrize("sql,kind", [
    ("SELECT 1", "read"), (" \n-- 말\n/* 말 */ select 1", "read"), ("WITH a AS (SELECT 1) SELECT replace('a','b','c')", "read"),
    ("WITH a AS (SELECT 1) INSERT INTO t SELECT * FROM a", "other"), ("WITH a AS (SELECT 1) DELETE FROM t", "other"),
    ("WITH a AS (SELECT 1) UPDATE t SET a=1", "other"), ("insert into t values(1)", "dml"), ("BEGIN IMMEDIATE", "begin"),
    ("COMMIT", "end"), ("end transaction", "end"), ("ROLLBACK", "undo"), ("ROLLBACK TO s", "other"), ("CREATE TABLE t(x)", "other"),
    ("VACUUM", "other"), ("PRAGMA query_only=1", "pragma"), ("", "other"), (" " * 5000 + "9", "other")])
def test_sort_kind(sql, kind):
    assert dbdoor._sort(sql).kind == kind


def test_sort_marks():
    keep = {q: dbdoor._sort(q).keep for q in ("PRAGMA query_only=1", "PRAGMA busy_timeout(5)", "PRAGMA table_info(t)",
                                              "PRAGMA user_version=3", "PRAGMA data_version", "PRAGMA main.cache_size = 3")}
    assert list(keep.values()) == [True, True, False, False, False, True]
    pin = [dbdoor._sort(q).pin for q in ("CREATE TEMP TABLE x(a)", "create temporary view v as select 1", "ATTACH 'x' AS y",
                                         "CREATE TABLE temp.x(a)", "CREATE TABLE x(temp)", "SELECT temp.a FROM temp")]
    assert pin == [True, True, True, True, False, False]
    assert dbdoor._short("INSERT INTO issue(title) VALUES('비밀')") == "INSERT issue"
    assert dbdoor._short("UPDATE setting SET value='비밀' WHERE key='토큰'") == "UPDATE setting"


# ── 끊김 ──────────────────────────────────────────────────────────────────

def test_read_and_first_statement_go_on_after_a_restart(door, db):
    c = dbdoor.connect(db)
    c.execute("PRAGMA busy_timeout=1234")
    c.isolation_level = "IMMEDIATE"
    before, changes = dbdoor.stats(), c.total_changes
    door.kill()
    door.start()
    assert c.execute("SELECT 5").fetchone() == (5,)
    assert c.execute("PRAGMA busy_timeout").fetchone() == (1234,)        # 연결마다의 설정이 따라온다
    door.kill()
    door.start()
    c.execute("INSERT INTO t(a) VALUES('한 번')")
    assert c.in_transaction and c.total_changes == changes + 1
    c.commit()
    assert raw(db, "SELECT a FROM t") == [("한 번",)]
    after = dbdoor.stats()
    assert after["reconnects"] - before["reconnects"] == 2 and after["lost"] == before["lost"]


def test_query_only_survives_a_restart(door, db):
    c = dbdoor.connect(db)
    c.execute("PRAGMA query_only=1")
    door.kill()
    door.start()
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        c.execute("INSERT INTO t(a) VALUES(1)")


def test_late_door_is_waited_for(short, db, monkeypatch):
    late = Door(short)
    monkeypatch.setenv(dbdoor.TEST_ENV, late.sock)
    t = threading.Timer(0.3, late.start)
    t.start()
    try:
        assert dbdoor.connect(db).execute("SELECT 1").fetchone() == (1,)
    finally:
        t.join()
        late.stop()


def test_door_that_never_opens(short, db, monkeypatch):
    monkeypatch.setenv(dbdoor.TEST_ENV, os.path.join(short, "없다"))
    monkeypatch.setattr(dbdoor, "DIAL_SEC", 0.2)
    with pytest.raises(sqlite3.OperationalError, match="^database is locked: DB 문이") as e:
        dbdoor.connect(db)
    assert e.value.sqlite_errorname == "SQLITE_BUSY"
    monkeypatch.setenv(dbdoor.TEST_ENV, os.path.join(short, "x" * 200))      # 기다려도 안 풀리는 것은 곧바로 말한다
    monkeypatch.setattr(dbdoor, "DIAL_SEC", 60)
    with pytest.raises(sqlite3.OperationalError, match="못 붙는다"):
        dbdoor.connect(db)


def test_short_reader_does_not_wait_the_full_dial(short, db, monkeypatch):
    """짧게 기다리겠다고 한 읽기는 닫힌 문도 그만큼만 두드린다(상태 알림이 읽을 때마다 60초씩 서지 않게)."""
    monkeypatch.setenv(dbdoor.TEST_ENV, os.path.join(short, "없다"))
    t0 = time.monotonic()
    with pytest.raises(sqlite3.OperationalError, match="^database is locked: DB 문이"):
        tracker.connect_ro(db, busy=0.2)
    assert time.monotonic() - t0 < 10


def test_middle_of_a_transaction(door, db):
    """앞 문장을 잃었으면 뒤 문장도 안 들어간다."""
    c = dbdoor.connect(db)
    c.execute("INSERT INTO t(a) VALUES('앞')")
    lost = dbdoor.stats()["lost"]
    door.kill()
    door.start()
    for call in (lambda: c.execute("INSERT INTO t(a) VALUES('뒤')"), lambda: c.execute("SELECT 1"), c.commit,
                 lambda: c.executescript("SELECT 1"), lambda: c.executemany("INSERT INTO t(a) VALUES(?)", [(1,)])):
        with pytest.raises(sqlite3.OperationalError, match="^database is locked: "):
            call()
        assert c.in_transaction             # 뒷정리(`if conn.in_transaction: conn.rollback()`)가 돈다
    assert dbdoor.stats()["lost"] == lost + 1
    c.rollback()
    assert not c.in_transaction
    c.execute("INSERT INTO t(a) VALUES('다시')")
    c.commit()
    assert raw(db, "SELECT a FROM t") == [("다시",)]


def test_context_manager_heals_after_a_loss(door, db):
    c = dbdoor.connect(db)
    with pytest.raises(sqlite3.OperationalError, match="^database is locked: "):
        with c:
            c.execute("INSERT INTO t(a) VALUES(1)")
            door.kill()
            door.start()
            c.execute("INSERT INTO t(a) VALUES(2)")
    c.execute("BEGIN")
    door.kill()
    door.start()
    with pytest.raises(sqlite3.OperationalError):
        c.execute("SELECT 1")
    c.execute("ROLLBACK")
    assert c.execute("SELECT count(*) FROM t").fetchone() == (0,)


def test_rollback_and_close_with_a_dead_door(door, db):
    c, d = dbdoor.connect(db), dbdoor.connect(db)
    c.execute("INSERT INTO t(a) VALUES(1)")
    door.kill()
    c.rollback()
    c.close()
    d.close()                               # 문이 없어도 기다리지 않는다
    assert raw(db, "SELECT * FROM t") == []


@pytest.mark.parametrize("how", ["commit", "COMMIT", "with"])
@pytest.mark.parametrize("where,kept", [("commit-before", False), ("commit-after", True)])
def test_commit_whose_answer_is_lost(make, db, where, kept, how):
    """커밋하기 직전과 커밋한 직후에 문이 죽는다. 됐으면 됐다고, 안 됐으면 안 됐다고 한다."""
    door = make(where=where)
    c = dbdoor.connect(db)

    def go():
        if how == "with":
            with c:
                c.execute("INSERT INTO t(a) VALUES('한 번')")
            return
        if how == "COMMIT":
            c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT INTO t(a) VALUES('한 번')")
        c.commit() if how == "commit" else c.execute("COMMIT")
    door.arm()
    t = door.again_when_dead()
    if kept:
        go()
        assert not c.in_transaction
    else:
        with pytest.raises(sqlite3.OperationalError, match="^database is locked: 커밋 앞에서"):
            go()
        assert c.in_transaction is (how != "with")
        with pytest.raises(sqlite3.OperationalError) if how != "with" else __import__("contextlib").nullcontext():
            c.commit()                      # 되돌아간 트랜잭션을 다시 커밋하면 됐다고 하지 않는다
        c.rollback()
        go()                                # 부르는 쪽의 되풀이가 그대로 된다
    t.join()
    assert door.procs[0].returncode == -signal.SIGKILL
    assert raw(db, "SELECT a FROM t") == [("한 번",)]
    c.execute("INSERT INTO t(a) VALUES('뒤')")
    c.commit()
    assert len(raw(db, "SELECT a FROM t")) == 2


def test_commit_of_nothing_is_not_a_loss(make, db):
    door = make(where="commit-before")
    c = dbdoor.connect(db)
    c.execute("BEGIN")
    c.execute("UPDATE t SET a=1 WHERE id=99")
    door.arm()
    t = door.again_when_dead()
    c.commit()
    t.join()
    assert not c.in_transaction and raw(db, "SELECT * FROM door_commit") == []


def test_commit_of_a_table_is_recorded(make, db):
    """표를 짓는 것은 바뀐 행 수에 안 잡힌다. 그래도 번호가 남아야 「안 됐다」고 잘못 말하지 않는다."""
    door = make(where="commit-after")
    c = dbdoor.connect(db)
    c.execute("BEGIN IMMEDIATE")
    c.execute("CREATE TABLE made(x)")
    door.arm()
    t = door.again_when_dead()
    c.commit()
    t.join()
    assert raw(db, "SELECT * FROM made") == []


def test_unknown_commit_says_so(make, db, monkeypatch):
    """물을 문이 끝내 안 열리면 「모른다」다."""
    door = make(where="commit-after")
    c = dbdoor.connect(db)
    c.execute("INSERT INTO t(a) VALUES(1)")
    monkeypatch.setattr(dbdoor, "DIAL_SEC", 0.2)
    door.arm()
    with pytest.raises(sqlite3.OperationalError, match="^database is locked: .*됐는지 모른다"):
        c.commit()
    assert c.in_transaction


def test_commit_is_asked_after_the_old_connection_ends(make, db):
    """길만 끊기고 문은 살아 있다. 앞 연결이 커밋하는 중이면 끝나기를 기다렸다가 답한다."""
    door = make(where="commit-before", sig="SIGSTOP")
    c = dbdoor.connect(db)
    c.execute("INSERT INTO t(a) VALUES(1)")
    door.arm()
    held = []

    def cut():
        os.waitid(os.P_PID, door.proc.pid, os.WSTOPPED | os.WNOWAIT)       # 문이 커밋 바로 앞에서 멎었다
        c._pipe.sock.shutdown(socket.SHUT_RDWR)
        door.proc.send_signal(signal.SIGCONT)
        held.append(1)
    t = threading.Thread(target=cut)
    t.start()
    try:
        c.commit()
        done = True
    except sqlite3.OperationalError as e:
        assert "커밋 앞에서" in str(e)
        done = False
    t.join()
    assert held and len(raw(db, "SELECT * FROM t")) == (1 if done else 0)      # 말과 사실이 같다


def test_unsafe_statement_is_not_repeated(make, db):
    """트랜잭션 밖에서 바로 커밋되는 것은 되풀이하지 않는다. 다음 문장은 된다."""
    make(QUIET_SEC=20)
    c = dbdoor.connect(db)
    c.isolation_level = None
    real, calls = c._round, []

    class Pipe:                             # 말은 나갔는데 답이 안 온 것
        def __init__(self, p):
            self.p, self.sock = p, p.sock

        def send(self, data):
            calls.append(1)
            self.p.send(data)
            self.p.recv()

        def recv(self):
            raise dbdoor._Broken("답이 없다")
    c._pipe = Pipe(c._pipe)
    with pytest.raises(sqlite3.OperationalError, match="^database is locked: .*됐는지 모른다"):
        c.execute("INSERT INTO t(a) VALUES(1)")
    assert calls == [1] and raw(db, "SELECT a FROM t") == [(1,)] and real
    assert c.execute("SELECT count(*) FROM t").fetchone() == (1,)
    door_gone = c._pipe
    door_gone.sock.shutdown(socket.SHUT_RDWR)       # 말이 나가지도 못한 것은 되풀이해도 된다
    c.execute("INSERT INTO t(a) VALUES(2)")
    assert len(raw(db, "SELECT a FROM t")) == 2


def test_temp_tables_are_not_silently_reconnected(door, db):
    c = dbdoor.connect(db)
    c.execute("CREATE TEMP TABLE x(a)")
    c.commit()
    door.kill()
    door.start()
    for _ in range(2):
        with pytest.raises(sqlite3.OperationalError, match="^database is locked: .*TEMP"):
            c.execute("SELECT 1")
        c.rollback()
    c.close()


def test_questions_about_this_connection_after_a_restart(door, db):
    c = dbdoor.connect(db)
    c.execute("INSERT INTO t(a) VALUES(1)")
    c.commit()
    assert c.execute("SELECT last_insert_rowid()").fetchone() == (1,)
    v = c.execute("PRAGMA data_version").fetchone()
    door.kill()
    door.start()
    with pytest.raises(sqlite3.OperationalError, match="^database is locked: "):
        c.execute("SELECT last_insert_rowid()")             # 0 이라고 답하면 틀린 행을 고친다
    assert c.execute("PRAGMA data_version").fetchone() != v     # 그사이 남이 바꿨을 수 있다
    c.execute("INSERT INTO t(a) VALUES(1)")
    assert c.execute("SELECT last_insert_rowid()").fetchone() == (2,)


def test_signal_in_the_middle_of_a_statement(door, db):
    """신호 처리기가 답을 기다리는 가운데서 던져도 뒤 문장이 앞 문장의 답을 받지 않는다."""
    c = dbdoor.connect(db)

    class Stop(Exception):
        pass

    def ring(*_):
        raise Stop
    old = signal.signal(signal.SIGALRM, ring)
    try:
        signal.setitimer(signal.ITIMER_REAL, 0.2)
        with pytest.raises(Stop):
            c.execute(SLOW)
        assert c.execute("SELECT 'b'").fetchone() == ("b",)
        c.execute("INSERT INTO t(a) VALUES(1)")
        signal.setitimer(signal.ITIMER_REAL, 0.2)
        with pytest.raises(Stop):
            c.execute(SLOW)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)
    with pytest.raises(sqlite3.OperationalError, match="^database is locked: "):
        c.execute("INSERT INTO t(a) VALUES(2)")
    c.rollback()
    assert raw(db, "SELECT * FROM t") == []


def test_fork_does_not_touch_the_parents_connection(door, db):
    c = dbdoor.connect(db)
    c.execute("INSERT INTO t(a) VALUES(1)")
    pid = os.fork()
    if not pid:
        code = 1
        try:
            c.execute("SELECT 1")
        except sqlite3.ProgrammingError:
            c.__del__()
            code = 0
        finally:
            os._exit(code)
    assert os.waitpid(pid, 0)[1] == 0
    c.commit()
    assert raw(db, "SELECT a FROM t") == [(1,)]


# ── 시한과 맥박 ───────────────────────────────────────────────────────────

def test_long_transaction_is_rolled_back(make, db):
    make(TX_CAP_SEC=0.3, TX_GRACE_SEC=0.05)
    c, other = dbdoor.connect(db), dbdoor.connect(db, busy=20)
    c.execute("INSERT INTO t(a) VALUES('쥔 채')")
    other.execute("INSERT INTO t(a) VALUES('남')")          # 앞의 것이 되돌아가야 들어간다
    other.commit()
    with pytest.raises(sqlite3.OperationalError, match="^database is locked: 트랜잭션을 0.3초"):
        c.execute("INSERT INTO t(a) VALUES('뒤')")
    with pytest.raises(sqlite3.OperationalError):
        c.commit()
    c.rollback()
    c.execute("INSERT INTO t(a) VALUES('다시')")
    c.commit()
    assert raw(db, "SELECT a FROM t") == [("남",), ("다시",)]


def test_commit_and_rollback_after_the_cap(make, db):
    make(TX_CAP_SEC=0.2, TX_GRACE_SEC=0.05)
    other = dbdoor.connect(db, busy=20)
    for end in ("commit", "rollback"):
        c = dbdoor.connect(db)
        c.execute("INSERT INTO t(a) VALUES(1)")
        other.execute("BEGIN IMMEDIATE")                # 되돌아갔다는 뜻이다
        other.rollback()
        if end == "commit":
            with pytest.raises(sqlite3.OperationalError, match="쥐고 있어"):
                c.commit()
        c.rollback()
        assert c.execute("SELECT count(*) FROM t").fetchone() == (0,)


def test_slow_statement_is_not_taken_for_a_break(make, db, monkeypatch):
    make(WORKING_SEC=0.1, TICK_SEC=0.05)
    monkeypatch.setattr(dbdoor, "QUIET_SEC", 1.0)
    c = dbdoor.connect(db)
    before = dbdoor.stats()["reconnects"]
    dbdoor.limit(c, 2.5)
    t0 = time.monotonic()
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        c.execute(SLOW)
    assert time.monotonic() - t0 > 1.5 and dbdoor.stats()["reconnects"] == before


def test_silent_door_is_a_break(door, db, monkeypatch):
    """다리나 문이 말없이 멎으면 시한 안에 안다."""
    dbdoor.connect(db).close()          # 문이 뜬 뒤에 시한을 줄인다 — 바쁜 PC 에서는 뜨는 데만 그보다 걸린다
    monkeypatch.setattr(dbdoor, "QUIET_SEC", 0.3)
    monkeypatch.setattr(dbdoor, "DIAL_SEC", 0.3)
    c = dbdoor.connect(db)
    c.execute("INSERT INTO t(a) VALUES(1)")
    door.proc.send_signal(signal.SIGSTOP)
    os.waitid(os.P_PID, door.proc.pid, os.WSTOPPED | os.WNOWAIT)
    with pytest.raises(sqlite3.OperationalError, match="^database is locked: 트랜잭션 가운데서"):
        c.execute("INSERT INTO t(a) VALUES(2)")
    c.rollback()
    with pytest.raises(sqlite3.OperationalError, match="안 열렸다"):
        c.execute("SELECT 1")
    door.proc.send_signal(signal.SIGCONT)
    monkeypatch.setattr(dbdoor, "DIAL_SEC", 60)
    monkeypatch.setattr(dbdoor, "QUIET_SEC", 20)
    assert c.execute("SELECT count(*) FROM t").fetchone() == (0,)


def test_gone_client_frees_the_lock(make, db):
    """느린 문장을 돌리다 사라진 연결은 문장이 끝나기 앞에서도 풀린다."""
    make(WORKING_SEC=0.05, TICK_SEC=0.05)
    code = ("import dbdoor,sys\nc=dbdoor.connect(sys.argv[1])\nc.execute('INSERT INTO t(a) VALUES(1)')\nprint('쥐었다',flush=True)\n"
            f"c.execute({SLOW!r})")
    p = subprocess.Popen([sys.executable, "-c", code, db], cwd=WD, stdout=subprocess.PIPE, text=True)
    p.stdout.readline()
    p.kill()
    p.wait()
    p.stdout.close()
    c = dbdoor.connect(db, busy=20)
    c.execute("BEGIN IMMEDIATE")
    assert c.execute("SELECT count(*) FROM t").fetchone() == (0,)


def test_four_writers_lose_nothing_over_restarts(make, db):
    """넷이 쓰는 동안 문을 거듭 죽인다. 됐다고 들은 것은 꼭 한 번 있고, 안 됐다고 들은 것은 없다."""
    door = make()
    code = """
import dbdoor, sqlite3, sys
c = dbdoor.connect(sys.argv[1], busy=20)
for i in range(60):
    key = f"{sys.argv[2]}-{i}"
    while True:
        try:
            c.execute("INSERT INTO t(a,b) VALUES(?,1)", (key,))
            c.execute("UPDATE t SET b=b+1 WHERE a=?", (key,))
            c.commit()
            break
        except sqlite3.OperationalError as e:
            assert str(e).startswith("database is locked") and "모른다" not in str(e), e
            c.rollback()
    print(key, flush=True)
"""
    who = [subprocess.Popen([sys.executable, "-c", code, db, str(n)], cwd=WD, stdout=subprocess.PIPE, text=True) for n in range(4)]
    for _ in range(4):
        for _line in range(8):
            who[0].stdout.readline()
        door.kill()
        door.start()
    for p in who:
        p.stdout.read()
        p.stdout.close()
        assert p.wait() == 0
    want = sorted(f"{n}-{i}" for n in range(4) for i in range(60))
    assert sorted(a for a, in raw(db, "SELECT a FROM t")) == want and raw(db, "SELECT count(*) FROM t WHERE b<>2") == [(0,)]


# ── 어디로 여나 ───────────────────────────────────────────────────────────

@pytest.fixture
def home(short, monkeypatch):
    """짧은 상태 뿌리 하나. 사이트 설정은 `site(글)` 로 쓴다."""
    monkeypatch.setenv("WATCHDOG_HOME", short)
    monkeypatch.setattr(dbdoor, "_beside", "")

    def site(text):
        p = os.path.join(short, f"site-{len(text)}.toml")       # 읽은 값을 경로로 묶어 두니 글마다 다른 이름을 쓴다
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        monkeypatch.setenv("WATCHDOG_SITE", p)
    site("")
    return type("Home", (), {"d": short, "db": os.path.join(short, "tracker.db"), "site": staticmethod(site)})


def _door_on(d):
    os.makedirs(os.path.join(d, "run"), exist_ok=True)
    open(os.path.join(d, "run", dbdoor.ON_MARK), "w").close()


def test_switched_off_under_a_running_program(home):
    """배포가 도중에 끄면, 켜진 채 시작한 프로그램(설정을 이미 읽었다)도 다음 접속부터 파일로 간다."""
    home.site("[pc]\nloopback = true\n")
    _door_on(home.d)
    assert dbdoor.side(home.db) == "door"
    os.unlink(os.path.join(home.d, "run", dbdoor.ON_MARK))
    tracker.connect(home.db).close()
    assert dbdoor.side(home.db) == "file" and os.path.exists(home.db)


def test_command_text_never_becomes_a_name():
    for flag in ("-c", "-lc", "-ec", "-Ic"):
        assert "비밀" not in dbdoor._cmd_name(["/bin/bash", flag, "sqlite3 x 'UPDATE 비밀'"])
    assert dbdoor._cmd_name(["bash", "/opt/x/statusline-command.sh"]) == "statusline-command.sh"


def test_side(home, tmp_path, monkeypatch):
    other = str(tmp_path / "x.db")
    assert dbdoor.side(home.db) == dbdoor.side() == dbdoor.side(other) == "file"        # 한 PC 구성
    home.site("[pc]\nloopback = true\n")
    assert dbdoor.side(home.db) == "file"       # 설정만 켜졌고 문이 아직 없다
    _door_on(home.d)
    assert dbdoor.side(home.db) == "door" and dbdoor.side(other) == dbdoor.side(":memory:") == "file"
    link = tmp_path / "link.db"
    link.symlink_to(home.db)
    assert dbdoor.side(str(link)) == "door"
    monkeypatch.setattr(dbdoor, "_beside", "색인")
    assert dbdoor.side(home.db) == "file"
    home.site("")
    owner.write(False, 2, "tower")
    with pytest.raises(dbdoor.NotOwner, match="색인.*tower"):
        dbdoor.side(home.db)
    assert dbdoor.side(other) == "file"
    monkeypatch.setattr(dbdoor, "_beside", "")
    assert dbdoor.side(home.db) == "door"
    with open(os.path.join(home.d, "owner.json"), "w") as f:
        f.write("깨짐")
    assert dbdoor.side(home.db) == "door"
    monkeypatch.setattr(wdhome, "in_pytest", lambda: False)
    monkeypatch.setenv(dbdoor.TEST_ENV, "/x")
    assert dbdoor.side(other) == "file"         # 시험용 변수는 시험 밖에서 안 듣는다


def test_not_owner_never_writes_a_local_file(home, monkeypatch):
    """작업자와 주인 파일이 깨진 PC 는 문이 닫혀 있어도 제 자리에 DB 를 만들지 않는다."""
    monkeypatch.setattr(dbdoor, "DIAL_SEC", 0.1)
    with open(os.path.join(home.d, "owner.json"), "w") as f:
        f.write("{")
    for open_ in (tracker.connect, tracker.connect_ro):
        with pytest.raises(sqlite3.OperationalError, match="^database is locked: "):
            open_(home.db)
        monkeypatch.setattr(dbdoor, "_beside", "콘솔")
        with pytest.raises(dbdoor.NotOwner, match="알 수 없다"):
            open_(home.db)
        monkeypatch.setattr(dbdoor, "_beside", "")
    assert not os.path.exists(home.db)


def test_one_pc_opens_the_file_and_starts_nothing(home, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("프로세스를 띄웠다"))
    c = tracker.connect(home.db)
    assert type(c) is sqlite3.Connection
    assert c.execute("SELECT count(*) FROM door_commit").fetchone()[0] == 0
    c.close()
    r = tracker.connect_ro(home.db)
    assert type(r) is sqlite3.Connection and r.execute("SELECT count(*) n FROM issue").fetchone()["n"] == 0
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        r.execute("DELETE FROM issue")
    r.close()
    assert not os.path.exists(os.path.join(home.d, "run"))


@pytest.fixture
def loop(home):
    """loopback 으로 켠 한 PC — 문은 기본 자리만 여는 진짜 꼴이고, 다리 대신 링크를 둔다."""
    home.site("[pc]\nloopback = true\n")
    run = os.path.join(home.d, "run")
    _door_on(home.d)
    os.symlink("door.sock", os.path.join(run, "db.sock"))
    made = []

    def go(**const):
        door = Door(home.d, any_path=False, sock="run/door.sock", **const).start()
        made.append(door)
        return door
    yield type("Loop", (), {"home": home, "start": staticmethod(go), "run": run})
    for d in made:
        d.stop()


def _log(loop, name):
    try:
        with open(os.path.join(loop.run, name + ".jsonl"), encoding="utf-8") as f:
            return [json.loads(x) for x in f]
    except FileNotFoundError:
        return []


def _until(what, sec=30):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        got = what()
        if got:
            return got
        time.sleep(0.02)
    raise AssertionError("시한 안에 안 됐다")


def test_tracker_goes_through_the_door(loop, monkeypatch, tmp_path):
    loop.start()
    monkeypatch.setattr(tracker, "PLUGIN_SCHEMA", [])
    ran = []
    real = tracker._prepare
    monkeypatch.setattr(tracker, "_prepare", lambda conn: ran.append(1) or real(conn))
    monkeypatch.setattr(dbdoor, "_print_cache", None)
    want = dbdoor._prints()
    monkeypatch.setattr(dbdoor, "_prints", lambda: want)
    c = tracker.connect(loop.home.db)               # 여는 쪽의 준비 함수가 문의 것과 다르다 → 문 너머로 준비한다
    assert type(c) is dbdoor.Conn and not c.prepared and len(ran) == 1
    tracker.connect(loop.home.db).close()
    assert len(ran) == 1                            # 같은 파일은 프로세스마다 한 번
    iid = tracker.create(c, "문을 지난 이슈", size="M")
    assert tracker.get(c, iid)["title"] == "문을 지난 이슈"


def test_prepared_when_the_code_is_the_same(loop, monkeypatch):
    loop.start()
    monkeypatch.setattr(tracker, "PLUGIN_SCHEMA", [])
    c = tracker.connect(loop.home.db)
    assert type(c) is dbdoor.Conn and c.prepared
    assert type(c.execute("SELECT 1 a").fetchone()) is sqlite3.Row
    r = tracker.connect_ro(loop.home.db)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        r.execute("DELETE FROM issue")
    # 문이 모르는 플러그인 표가 있으면 여는 쪽이 만든다
    monkeypatch.setattr(tracker, "PLUGIN_SCHEMA", [("새것", "CREATE TABLE IF NOT EXISTS brand_new(x);")])
    d = tracker.connect(loop.home.db)
    assert not d.prepared and d.execute("SELECT count(*) FROM brand_new").fetchone()[0] == 0


def test_door_opens_only_the_default_place(loop, tmp_path):
    loop.start()
    c = dbdoor.connect(loop.home.db)
    c.close()
    other = str(tmp_path / "x.db")
    with pytest.raises(sqlite3.OperationalError, match="거절했다.*기본 자리"):
        dbdoor.Conn(other)
    assert not os.path.exists(other)
    st = os.stat(os.path.join(loop.run, "door.sock"))
    assert st.st_mode & 0o777 == 0o600


def test_other_protocol_is_refused(loop, monkeypatch):
    loop.start()
    monkeypatch.setattr(dbdoor, "PROTO", 2)
    with pytest.raises(sqlite3.OperationalError, match="거절했다.*판이 다르다"):
        dbdoor.connect(loop.home.db)


def test_second_door_waits_for_the_first(loop):
    a = loop.start()
    dbdoor.connect(loop.home.db).close()
    b = loop.start()
    c = dbdoor.connect(loop.home.db)
    a.kill()
    assert c.execute("SELECT 1").fetchone() == (1,) and b.proc.poll() is None


def test_door_does_not_start_on_a_worker(loop):
    owner.write(False, 1, "tower")
    door = loop.start()
    assert door.proc.wait(timeout=60) == owner.EXIT_NOT_OWNER


def test_any_path_door_is_only_for_tests(monkeypatch):
    monkeypatch.setattr(wdhome, "in_pytest", lambda: False)
    with pytest.raises(RuntimeError, match="시험"):
        dbdoor.serve("/없는/자리", any_path=True)


def test_old_commit_marks_are_swept(loop):
    c = sqlite3.connect(loop.home.db)
    c.executescript("CREATE TABLE door_commit(id TEXT PRIMARY KEY, at TEXT) WITHOUT ROWID;"
                    "INSERT INTO door_commit VALUES('옛것', datetime('now','-2 day')), ('새것', datetime('now'));")
    c.close()
    loop.start(TICK_SEC=0.05)

    def left():
        try:
            return raw(loop.home.db, "SELECT id FROM door_commit")
        except sqlite3.OperationalError:        # 문이 표를 짓는 사이에 읽으면 스키마가 바뀌었다고 한다
            return None
    assert _until(lambda: left() == [("새것",)])


# ── 기록 ──────────────────────────────────────────────────────────────────

def _child(loop, code, *a):
    """시험 표지를 뺀 자식 — 운영 프로그램처럼 돈다."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_CURRENT_TEST", dbdoor.TEST_ENV)}
    p = subprocess.run([sys.executable, "-c", "import dbdoor\n" + code, *a], cwd=WD, env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout


def test_wait_is_written_at_exit(loop):
    loop.start()
    _child(loop, "c = dbdoor.connect()\nfor _ in range(3): c.execute(\"SELECT '비밀'\")")
    row, = _log(loop, "door-wait")
    assert (row["conns"], row["stmts"], row["reconnects"], row["lost"]) == (1, 4, 0, 0)
    assert 0 < row["longest"] <= row["wait"] and row["prog"] and row["at"] and "비밀" not in json.dumps(row, ensure_ascii=False)
    _child(loop, "")
    assert len(_log(loop, "door-wait")) == 1            # 문을 안 연 프로그램은 안 적는다


def test_long_and_undone_transactions_are_written(loop, monkeypatch):
    loop.start(TX_CAP_SEC=0.3, TX_GRACE_SEC=0.05, TX_SLOW_SEC=0.1)
    c = dbdoor.connect()
    c.execute("CREATE TABLE t(a)")
    c.execute("INSERT INTO t VALUES('비밀')")
    rows = _until(lambda: _log(loop, "door-txn"))
    assert (rows[0]["how"], rows[0]["first"], rows[0]["stmts"]) == ("cap", "INSERT t", 1) and rows[0]["sec"] >= 0.3
    c.rollback()
    c.execute("BEGIN")
    c.execute("INSERT INTO t VALUES('비밀')")
    c._drop()
    rows = _until(lambda: _log(loop, "door-txn")[1:])
    assert (rows[0]["how"], rows[0]["first"]) == ("drop", "INSERT t")
    assert "비밀" not in json.dumps(rows, ensure_ascii=False)


def test_bypass_is_written(loop):
    """감사 훅은 파이썬 안에서, 훑기는 `/proc` 에서 본다. 곁의 프로그램은 안 적는다."""
    _child(loop, "import sqlite3, sys\ndbdoor.beside('색인')\nsqlite3.connect(sys.argv[1]).execute('SELECT 1')", loop.home.db)
    assert _log(loop, "door-bypass") == []
    _child(loop, "import sqlite3, sys\nsqlite3.connect('file:' + sys.argv[1] + '?mode=ro', uri=True)\nsqlite3.connect(':memory:')\n"
                 "sqlite3.connect(sys.argv[1])", loop.home.db)
    row, = _log(loop, "door-bypass")
    assert row["how"] == "python" and row["where"].startswith("<string>:")
    hold = ("import sqlite3, sys\n{}\nc = sqlite3.connect(sys.argv[1])\nc.execute('SELECT * FROM sqlite_master').fetchall()\n"
            "print('열었다', flush=True)\nsys.stdin.read()")
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    # 하나는 감사 훅이 없는 남의 프로그램, 하나는 곁이라고 말한 프로그램이다
    held = [subprocess.Popen([sys.executable, "-c", hold.format(x), loop.home.db, "UPDATE 비밀"], cwd=WD, env=env, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE) for x in ("", "import dbdoor; dbdoor.beside('백업')")]
    try:
        for p in held:
            p.stdout.readline()
        loop.start(TICK_SEC=0.05, SCAN_SEC=0.05)
        rows = _until(lambda: [r for r in _log(loop, "door-bypass") if r["how"] == "proc"])
        c = dbdoor.connect()
        c.execute("SELECT 1")
        assert [r["pid"] for r in rows] == [held[0].pid]
        time.sleep(0.5)             # 여러 번 훑어도 한 줄이다
        rows = [r for r in _log(loop, "door-bypass") if r["how"] == "proc"]
        assert [r["pid"] for r in rows] == [held[0].pid] and "비밀" not in json.dumps(rows, ensure_ascii=False)
    finally:
        for p in held:
            p.stdin.close()
            p.wait()
            p.stdout.close()


def _bare_env():
    return {k: v for k, v in os.environ.items() if k not in ("PYTEST_CURRENT_TEST", dbdoor.TEST_ENV)}


def test_a_glance_is_not_a_bypass(loop, monkeypatch):
    """문을 지나는 프로그램도 등록 표는 파일로 잠깐 읽는다 — 걸린 순간만 보고 적으면 머지 워커가 「문을 안 지났다」로 남는다."""
    code = ("import sqlite3, sys\nc = sqlite3.connect(sys.argv[1])\nc.execute('SELECT * FROM sqlite_master').fetchall()\nprint('열었다', flush=True)\n"
            "sys.stdin.readline()\nc.close()\nprint('닫았다', flush=True)\nsys.stdin.read()")
    p = subprocess.Popen([sys.executable, "-c", code, loop.home.db], env=_bare_env(), text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    wrote, slept = [], []
    monkeypatch.setattr(dbdoor, "note", lambda name, row: wrote.append(row["pid"]))
    try:
        p.stdout.readline()

        def shut(_sec):
            slept.append(1)
            p.stdin.write("\n")
            p.stdin.flush()
            p.stdout.readline()
        with monkeypatch.context() as m:
            m.setattr(dbdoor.time, "sleep", shut)
            assert dbdoor._scan(set()) == set() and slept == [1] and not wrote
    finally:
        p.stdin.close()
        p.wait()
        p.stdout.close()


def test_the_mark_outlives_the_connection(loop):
    """곁의 표지가 연결보다 먼저 지워지면, 그 틈에 걸린 색인과 사본 뜨기가 「문을 안 지났다」로 남는다."""
    beside = os.path.join(loop.run, "beside")
    _child(loop, "dbdoor.beside('색인')")
    old, = os.listdir(beside)
    assert not dbdoor._marked(old)              # 끝난 프로세스의 것은 표지로 안 친다
    _child(loop, "dbdoor.beside('백업')")
    assert old not in os.listdir(beside)        # 다음 곁의 프로그램이 걷는다


@pytest.mark.parametrize("argv", (["dbdoor.py", "serve"], ["pclink.py", "run", "--name", "loopback", "--target", "localhost", "--loopback"]))
def test_a_unit_that_starts_after_its_folder_is_gone_leaves(home, argv):
    """유닛을 띄운 쪽이 `run/` 을 만들어 두었다 — 없으면 그새 지워진 것이라 다시 만들지 않는다."""
    p = subprocess.run([sys.executable, os.path.join(WD, argv[0]), *argv[1:]], env={**_bare_env(), dbdoor.UNIT_MARK: "1"}, capture_output=True, text=True,
                       timeout=60)
    assert p.returncode == dbdoor.EXIT_GONE and "사라졌다" in p.stderr and not os.path.exists(os.path.join(home.d, "run"))


@pytest.mark.parametrize("again", (False, True))
def test_a_running_door_leaves_when_its_folder_is_deleted(home, again):
    """`again` 은 지운 뒤 누가 같은 이름으로 다시 만든 것이다 — 뜨는 도중에 지우면 문 자신의 `makedirs` 가 그렇게 한다."""
    run = os.path.join(home.d, "run")
    os.mkdir(run)
    p = subprocess.Popen([sys.executable, "-c", "import sys, dbdoor\ndbdoor.GONE_SEC = 0.3\nsys.exit(dbdoor.main(['serve']))"], cwd=WD,
                         env={**_bare_env(), dbdoor.UNIT_MARK: "1"}, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        assert "듣는다" in p.stdout.readline() and p.poll() is None
        shutil.rmtree(run)
        if again:
            os.mkdir(run)
        assert p.wait(30) == dbdoor.EXIT_GONE
    finally:
        p.kill()
        p.wait()
        p.stdout.close()


def test_the_door_never_reports_itself(loop):
    """운영에서 뜨는 꼴(`python3 dbdoor.py serve`)이면 모듈이 `__main__` 과 `dbdoor` 두 벌이다. 문이 제가 연 것을 「문을 안 지났다」로 적지 않는다."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_CURRENT_TEST", dbdoor.TEST_ENV)}
    p = subprocess.Popen([sys.executable, os.path.join(WD, "dbdoor.py"), "serve"], cwd=WD, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _until(lambda: os.path.exists(os.path.join(loop.run, "door.sock")))
        c = dbdoor.connect()
        assert c.execute("SELECT 1").fetchone()[0] == 1
        c.close()
        assert _log(loop, "door-bypass") == []
    finally:
        p.kill()
        p.wait()


def test_scan_compares_the_file_not_the_name(loop, monkeypatch):
    """컨테이너 안에서 같은 이름의 다른 파일을 연 프로세스는 우리 DB 를 연 것이 아니다."""
    import dbguard
    other = os.path.join(loop.run, "other.db")
    code = "import sys\nf = open(sys.argv[1], 'ab')\nprint('열었다', flush=True)\nsys.stdin.read()"
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    held = [subprocess.Popen([sys.executable, "-c", code, p], env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            for p in (other, loop.home.db)]
    try:
        for p in held:
            p.stdout.readline()
        pids = {str(p.pid) for p in held}
        real = os.path.realpath(loop.home.db)
        monkeypatch.setattr(dbguard, "_fd_links", lambda pid: {real} if pid in pids else set())
        assert {pid for pid, _born in dbdoor._scan(set())} == {str(held[1].pid)}
    finally:
        for p in held:
            p.stdin.close()
            p.wait()
            p.stdout.close()


def test_known_reader_does_not_hide_the_next_one(loop):
    """작은 사본을 읽기로 한 자리는 안 적고, 그 뒤에 온 다른 자리는 적는다. 같은 자리는 한 번이다."""
    code = ("import sqlite3, sys\n"
            "for f, n in (('config.py', '_registry_ro'), ('x.py', 'lost'), ('x.py', 'lost')):\n"
            "    ns = {}\n"
            "    exec(compile(f'def {n}(p):\\n import sqlite3\\n sqlite3.connect(p).close()', f, 'exec'), ns)\n"
            "    ns[n](sys.argv[1])")
    _child(loop, code, loop.home.db)
    assert [r["where"] for r in _log(loop, "door-bypass")] == ["x.py:lost"]


def test_door_cannot_reach_other_files(loop):
    """작업자는 관제소 DB 만 다룬다 — ATTACH 나 VACUUM INTO 로 관제소 PC 의 다른 파일을 읽거나 만들지 못한다."""
    loop.start()
    c = dbdoor.connect()
    other = os.path.join(loop.home.d, "other.db")
    for sql in (f"ATTACH '{other}' AS o", f"VACUUM INTO '{other}'"):
        with pytest.raises(sqlite3.Error):
            c.execute(sql)
    assert not os.path.exists(other)


def test_log_is_halved_and_never_raises(home, monkeypatch):
    monkeypatch.setattr(dbdoor, "LOG_MAX", 4000)
    for i in range(200):
        dbdoor.note("x", {"i": i, "글": "ㄱ" * 10})
    p = os.path.join(home.d, "run", "x.jsonl")
    with open(p, encoding="utf-8") as f:
        rows = [json.loads(x) for x in f]
    assert os.path.getsize(p) <= 4000 and rows[-1]["i"] == 199 and [r["i"] for r in rows] == list(range(rows[0]["i"], 200))
    dbdoor.note("x", {"못 싣는 것": object()})
    shutil.rmtree(os.path.join(home.d, "run"))
    open(os.path.join(home.d, "run"), "w").close()          # 폴더를 만들 수 없는 자리
    dbdoor.note("x", {"i": 1})


def test_tests_never_write_to_the_real_place(monkeypatch):
    monkeypatch.delenv("WATCHDOG_HOME", raising=False)
    with monkeypatch.context() as m:
        m.setattr(os, "open", lambda *a, **kw: pytest.fail("운영 자리에 썼다"))
        dbdoor.note("x", {"i": 1})
