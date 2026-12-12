"""DB 작업대 엔진 통합 시험(이슈 #20183 설계 10.2, 판 1·판 2) — 진짜 다리와 진짜 DB 로 돈다.

이름이 `test_` 로 시작하지 않아 관제소 레인이 모으지 않는다(그물 `test_dbb_plugin.py::test_integ_file_is_not_collected_by_the_lane`).
부르는 길은 `bin/dbbench-integ <접속정보.json>` 하나다 — 임시 `WATCHDOG_DBBENCH_DIR` 에 드라이버를 갖추고
`WATCHDOG_DBBENCH_TEST_DBS` 로 접속정보 파일(`dbbench-testdb up` 이 쓴다)을, `WATCHDOG_DBBENCH_IDLE_MS=3000` 으로 자동 롤백 3초를 준다.

- 판 1 — `test_scenario1`(파일에 키가 있는 엔진만, 연결 확인 → 표 만들기 → 스키마·표·열·데이터·읽기 쿼리 → 표 지우기),
  `test_closed_port_is_a_connection_error_not_no_suitable_driver`(여섯 엔진 모두, 컨테이너 없이 돈다), `test_system_schema_lists_its_tables`.
- 판 2 — 설계 10.2 표의 규칙 1~9·시나리오 2~6(함수 29개, 계획 Task 9 표). 엔진 성질로 못 도는 칸은 까닭을 단 건너뜀이다.
- 맨 끝 `# 추가 실측` — 앞 작업 검토가 넘긴 엔진 사실. 안전한 기대를 단언하고, 잰 값은 `엔진 실측` 경고 줄로 남긴다(통과해도 요약에 보인다).

반영 대기를 쥔 단계 사이에 3초 넘게 쉬지 않는다(자동 롤백이 먼저 돈다) — 오래 기다리는 단계는 `_keep_busy` 로 그 연결을 깨워 둔다.
"""
import contextlib
import importlib.machinery
import importlib.util
import json
import os
import signal
import socket
import sys
import threading
import time
import warnings

import pytest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_PLUGIN = os.path.dirname(_TESTS)
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import dbb_api  # noqa: E402
import dbb_bridge  # noqa: E402
import dbb_store  # noqa: E402
import dbb_tx  # noqa: E402


def _load_testdb():
    path = os.path.join(_PLUGIN, "bin", "dbbench-testdb")
    loader = importlib.machinery.SourceFileLoader("dbb_testdb_cli", path)
    spec = importlib.util.spec_from_loader("dbb_testdb_cli", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


TESTDB = _load_testdb()
ENGINES = TESTDB.ENGINES
TABLE = "dbb_it_s1"

# 엔진별 DDL 차이는 이 표 하나 — DB2 는 PK 열에 NOT NULL 을 따로 적어야 한다
_DDL_STD = f"CREATE TABLE {TABLE} (id INT PRIMARY KEY, name VARCHAR(40), qty INT DEFAULT 7 NOT NULL)"
DDL = {
    "oracle": _DDL_STD,
    "mariadb": _DDL_STD,
    "mysql": _DDL_STD,
    "postgresql": _DDL_STD,
    "mssql": _DDL_STD,
    "db2": f"CREATE TABLE {TABLE} (id INT NOT NULL PRIMARY KEY, name VARCHAR(40), qty INT DEFAULT 7 NOT NULL)",
}
INSERT = f"INSERT INTO {TABLE} (id, name) VALUES (1, 'one')"
DROP = f"DROP TABLE {TABLE}"


@pytest.fixture(scope="module", autouse=True)
def _integ_place():
    """`dbbench-integ` 가 세운 임시 자리에서만 돈다 — 없이 돌리면 라이브 `~/.watchdog/dbbench` 에 연결을 쓴다."""
    d = os.environ.get("WATCHDOG_DBBENCH_DIR") or ""
    live = os.path.join(os.path.expanduser("~"), ".watchdog", "dbbench")
    if not d or os.path.abspath(d) == os.path.abspath(live):
        pytest.skip("bin/dbbench-integ 로 돈다 — 임시 WATCHDOG_DBBENCH_DIR 가 없다")
    yield
    dbb_api.reset_bridge()


def _dbs() -> dict:
    path = os.environ.get("WATCHDOG_DBBENCH_TEST_DBS") or ""
    if not path:
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def _call(fn, **fields):
    code, text, _ctype = fn("/dbbench/api/" + fn.__name__, {k: [str(v)] for k, v in fields.items()}, "")
    return code, json.loads(text)


def _closed_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


@pytest.mark.parametrize("engine", ENGINES)
def test_scenario1(engine):
    info = _dbs().get(engine)
    if not info:
        pytest.skip(f"{engine}: 접속정보 파일에 이 엔진 칸이 없다")
    row = dbb_store.save_conn({"name": f"it-{engine}", "engine": engine, "host": info["host"], "port": str(info["port"]),
                               "database": info.get("database") or "", "user": info.get("user") or "",
                               "secret": info.get("secret") or ""}, repos=set())
    cid, schema = row["id"], info["schema"]
    setup_conn = TESTDB.bridge_conn_of(info)
    TESTDB.run_setup(setup_conn, [DROP])            # 앞 판이 남긴 표 — 없으면 실패하고 그만이다
    try:
        code, body = _call(dbb_api.test, id=cid)
        assert code == 200, body
        assert body["product"] and body["version"], body
        assert isinstance(body["ms"], int) and not isinstance(body["ms"], bool) and body["ms"] >= 0, body

        ok, msg = TESTDB.run_setup(setup_conn, [DDL[engine], INSERT])
        assert ok, msg

        code, body = _call(dbb_api.schemas, id=cid)
        assert code == 200, body
        assert schema.upper() in {str(s).strip().upper() for s in body["schemas"]}, body

        code, body = _call(dbb_api.tables, id=cid, schema=schema)
        assert code == 200, body
        names = [t["name"] for t in body["tables"] if str(t["name"]).lower() == TABLE]
        assert len(names) == 1, body
        table = names[0]

        code, body = _call(dbb_api.columns, id=cid, schema=schema, table=table)
        assert code == 200, body
        cols = {str(c["name"]).upper(): c for c in body["columns"]}
        assert [str(c["name"]).upper() for c in body["columns"]] == ["ID", "NAME", "QTY"], body
        assert cols["ID"]["pk"] == 1, body
        assert cols["NAME"]["nullable"] is True, body
        assert "7" in str(cols["QTY"]["default"] or ""), body

        code, body = _call(dbb_api.data, id=cid, schema=schema, table=table)
        assert code == 200, body
        assert len(body["rows"]) == 1 and body["order"] == "pk", body

        code, body = _call(dbb_api.query, id=cid, sql=f"SELECT name FROM {TABLE}")
        assert code == 200, body
        assert len(body["rows"]) == 1, body
    finally:
        try:
            _call(dbb_api.conn_delete, id=cid)       # 다리의 연결 칸을 먼저 닫는다(롤백 뒤 닫는다) — DROP 이 잠금에 막히지 않게
        except Exception:
            pass
        try:
            TESTDB.run_setup(setup_conn, [DROP])       # 실패해도 시험 결과를 덮지 않는다
        except Exception:
            pass


@pytest.mark.parametrize("engine", ENGINES)
def test_closed_port_is_a_connection_error_not_no_suitable_driver(engine):
    spec = TESTDB.SPECS[engine]
    secret = "closed-port-" + engine
    code, body = _call(dbb_api.test, name=f"closed-{engine}", engine=engine, host="127.0.0.1", port=_closed_port(),
                       database=spec["database"], user=spec["user"], secret=secret)
    assert code == 400, body
    assert "no suitable driver" not in str(body.get("error") or "").lower(), body


# 엔진마다 드라이버가 「SYSTEM TABLE」·「SYSTEM VIEW」로 내는 스키마 — 나무에 서는 스키마를 펼쳐 빈 목록이 나오면 안 된다
SYSTEM_SCHEMA = {"oracle": "SYS", "mariadb": "information_schema", "mysql": "mysql",
                 "postgresql": "pg_catalog", "mssql": "sys", "db2": "SYSIBM"}


@pytest.mark.parametrize("engine", ENGINES)
def test_system_schema_lists_its_tables(engine):
    info = _dbs().get(engine)
    if not info:
        pytest.skip(f"{engine}: 접속정보 파일에 이 엔진 칸이 없다")
    row = dbb_store.save_conn({"name": f"sys-{engine}", "engine": engine, "host": info["host"], "port": str(info["port"]),
                               "database": info.get("database") or "", "user": info.get("user") or "",
                               "secret": info.get("secret") or ""}, repos=set())
    try:
        code, body = _call(dbb_api.tables, id=row["id"], schema=SYSTEM_SCHEMA[engine])
        assert code == 200, body
        assert body["tables"], f"{engine}: {SYSTEM_SCHEMA[engine]} 스키마 표 0개"
    finally:
        dbb_store.delete_conn(row["id"])


# ================================================================ 판 2 — 쓰기(설계 10.2 규칙 1~9·시나리오 2~6)

W = "dbb_it_w"
MY = ("mysql", "mariadb")


def _wait_for(n):
    return f"WAITFOR DELAY '00:00:{int(n):02d}'"


_D10 = "(" + " UNION ALL ".join(["SELECT 0 AS n"] + [f"SELECT {i}" for i in range(1, 10)]) + ")"
_MY_BIG = (f"SELECT REPEAT('x', 4000) FROM {_D10} a CROSS JOIN {_D10} b CROSS JOIN {_D10} c CROSS JOIN {_D10} e "
           "LIMIT 9000")                      # 재귀 CTE 를 쓰지 않는다 — MySQL cte_max_recursion_depth 기본 1000
_DB2_LOOP = ("WITH t(n) AS (SELECT 1 FROM SYSIBM.SYSDUMMY1 UNION ALL SELECT n + 1 FROM t WHERE n < 2000000000) "
             "SELECT COUNT(*) FROM t")

# 엔진별 차이는 이 표 하나 — 글 열 `vc`(MSSQL 은 master 기본 정렬이 한글을 못 담아 NVARCHAR), LOB 두 열과 이진 글자 `blob_lit`(00FF10),
# 끊기지 않고 끝나는 잠자기 `sleep_n(n)`, 끊을 수 있는 긴 쿼리 `loop`, 한 행 `one`, 끝 문장 `end_tx`,
# 다른 연결에서 반영 대기 행을 셀 때 붙는 `read_past`(MSSQL 만 — 커밋 안 된 행이 잠겨 읽기가 기다린다), 32MiB 를 넘는 `big`(4000자 9000행).
DIALECT = {
    "oracle": {"vc": "VARCHAR", "blob": "BLOB", "clob": "CLOB", "blob_lit": "HEXTORAW('00FF10')",
               "sleep_n": lambda n: f"BEGIN DBMS_SESSION.SLEEP({int(n)}); END;",
               "loop": "BEGIN LOOP NULL; END LOOP; END;",       # DBMS_SESSION.SLEEP 은 문장 시한에 안 끊긴다
               "one": "SELECT 1 FROM dual", "end_tx": "COMMIT WORK", "read_past": "",
               "big": "SELECT RPAD('x', 4000, 'x') FROM dual CONNECT BY LEVEL <= 9000"},
    "mariadb": {"vc": "VARCHAR", "blob": "LONGBLOB", "clob": "LONGTEXT", "blob_lit": "X'00FF10'",
                "sleep_n": lambda n: f"SELECT SLEEP({int(n)})", "loop": "SELECT SLEEP(30)",
                "one": "SELECT 1", "end_tx": "START TRANSACTION", "read_past": "", "big": _MY_BIG},
    "mysql": {"vc": "VARCHAR", "blob": "LONGBLOB", "clob": "LONGTEXT", "blob_lit": "X'00FF10'",
              "sleep_n": lambda n: f"SELECT SLEEP({int(n)})", "loop": "SELECT SLEEP(30)",
              "one": "SELECT 1", "end_tx": "START TRANSACTION", "read_past": "", "big": _MY_BIG},
    "postgresql": {"vc": "VARCHAR", "blob": "BYTEA", "clob": "TEXT", "blob_lit": "decode('00ff10', 'hex')",
                   "sleep_n": lambda n: f"SELECT pg_sleep({int(n)})", "loop": "SELECT pg_sleep(30)",
                   "one": "SELECT 1", "end_tx": "END", "read_past": "",
                   "big": "SELECT repeat('x', 4000) FROM generate_series(1, 9000)"},
    "mssql": {"vc": "NVARCHAR", "blob": "VARBINARY(MAX)", "clob": "NVARCHAR(MAX)", "blob_lit": "0x00FF10",
              "sleep_n": _wait_for, "loop": _wait_for(30),
              "one": "SELECT 1", "end_tx": "COMMIT TRAN", "read_past": " WITH (READPAST)",
              "big": "SELECT TOP 9000 REPLICATE('x', 4000) FROM sys.all_objects a CROSS JOIN sys.all_objects b"},
    "db2": {"vc": "VARCHAR", "blob": "BLOB(1M)", "clob": "CLOB(1M)", "blob_lit": "BLOB(X'00FF10')",
            "sleep_n": lambda n: f"CALL DBMS_ALERT.SLEEP({int(n)})", "loop": _DB2_LOOP,
            "one": "SELECT 1 FROM SYSIBM.SYSDUMMY1", "end_tx": "COMMIT WORK", "read_past": "",
            "big": ("WITH t(n) AS (SELECT 1 FROM SYSIBM.SYSDUMMY1 UNION ALL SELECT n + 1 FROM t WHERE n < 9000) "
                    "SELECT REPEAT('x', 4000) FROM t")},
}


def _rep(engine, ch, n):
    """글자 `ch` 를 n 번 이은 글을 내는 SQL 식(준비 문장용) — Oracle 은 SQL 글이 4000바이트까지라 CLOB 로 잇는다."""
    if engine == "oracle":
        if n > 4000:
            return f"TO_CLOB(RPAD('{ch}', 4000, '{ch}')) || RPAD('{ch}', {n - 4000}, '{ch}')"
        return f"RPAD('{ch}', {n}, '{ch}')"
    if engine == "mssql":
        return f"REPLICATE(CAST(N'{ch}' AS NVARCHAR(MAX)), {n})"
    if engine == "db2":
        return f"CLOB(REPEAT('{ch}', {n}))"
    return f"REPEAT('{ch}', {n})" if engine in MY else f"repeat('{ch}', {n})"


def _pk_col(engine) -> str:
    return "id INT NOT NULL PRIMARY KEY" if engine == "db2" else "id INT PRIMARY KEY"


def _n(engine, name) -> str:
    """따옴표 없이 만든 이름이 메타데이터에 서는 꼴 — Oracle·DB2 는 대문자로 접는다."""
    return name.upper() if engine in ("oracle", "db2") else name


def _fact(engine, text) -> None:
    """잰 엔진 사실 한 줄 — 통과해도 pytest 경고 요약에 남는다(controller 가 리포트에 옮긴다)."""
    warnings.warn(f"엔진 실측 {engine}: {text}", UserWarning, stacklevel=2)


def _need(engine, only=None, why="") -> dict:
    """엔진 성질로 못 도는 칸이면 까닭을 달아 건너뛰고, 파일에 엔진 칸이 없으면 건너뛴다. 접속정보 칸을 돌려준다."""
    if only is not None and engine not in only:
        pytest.skip(f"{engine}: {why}")
    info = _dbs().get(engine)
    if not info:
        pytest.skip(f"{engine}: 접속정보 파일에 이 엔진 칸이 없다")
    return info


@contextlib.contextmanager
def _table(engine, drop, sqls, cleanup=()):
    """준비 문장으로 표를 만들고 끝에 `cleanup` → `drop` 을 돌린다(실패해도 시험 결과를 덮지 않는다)."""
    setup = TESTDB.bridge_conn_of(_dbs()[engine])
    TESTDB.run_setup(setup, [drop])                  # 앞 판이 남긴 표 — 없으면 실패하고 그만이다
    ok, msg = TESTDB.run_setup(setup, list(sqls))
    assert ok, msg
    try:
        yield setup
    finally:
        for sql in cleanup:
            try:
                TESTDB.run_setup(setup, [sql])
            except Exception:
                pass
        try:
            TESTDB.run_setup(setup, [drop])
        except Exception:
            pass


def _date_lit(engine, iso) -> str:
    return f"DATE '{iso}'" if engine == "oracle" else f"'{iso}'"


def _w_table(engine, cleanup=()):
    """`dbb_it_w(id PK, name <vc>(40), d DATE, amt DECIMAL(10,2))` 3행 — (1,one) (2,two) (3,three), 날짜 2026-12-10."""
    vc = DIALECT[engine]["vc"]
    rows = [f"INSERT INTO {W} (id, name, d, amt) VALUES ({i}, '{name}', {_date_lit(engine, '2026-12-10')}, {i}.50)"
            for i, name in ((1, "one"), (2, "two"), (3, "three"))]
    return _table(engine, f"DROP TABLE {W}",
                  [f"CREATE TABLE {W} ({_pk_col(engine)}, name {vc}(40), d DATE, amt DECIMAL(10,2))", *rows], cleanup)


@contextlib.contextmanager
def _two(engine):
    """같은 좌표의 연결 기록 A·B(다른 id). 끝에 둘 다 `conn-delete`·`confirm_rollback=1`(반영 대기면 롤백 → 닫기 → 지우기)."""
    info = _dbs()[engine]
    ids = []
    try:
        for tag in ("a", "b"):
            row = dbb_store.save_conn({"name": f"it-{engine}-{tag}", "engine": engine, "host": info["host"],
                                       "port": str(info["port"]), "database": info.get("database") or "",
                                       "user": info.get("user") or "", "secret": info.get("secret") or ""}, repos=set())
            ids.append(row["id"])
        yield ids[0], ids[1]
    finally:
        for cid in ids:
            try:
                _call(dbb_api.conn_delete, id=cid, confirm_rollback=1)
            except Exception:
                pass


def _ok(r):
    code, body = r
    assert code == 200, body
    return body


def _q(conn, sql, **kw):
    """쿼리 하나 — 연결 id 는 `conn`(폼 칸 `cid` 는 취소 표지라 `**kw` 로 그대로 간다)."""
    return _call(dbb_api.query, id=conn, sql=sql, **kw)


def _scalar(cid, sql) -> str:
    body = _ok(_q(cid, sql))
    assert body["rows"], body
    return str(body["rows"][0][0])


def _count(engine, cid, where) -> int:
    return int(_scalar(cid, f"SELECT COUNT(*) FROM {W}{DIALECT[engine]['read_past']} WHERE {where}"))


def _insert(cid, n, name="ten"):
    body = _ok(_q(cid, f"INSERT INTO {W} (id, name) VALUES ({n}, '{name}')"))
    assert body["kind"] == "write" and body["tx"]["pending"] is True, body
    return body


def _state(cid) -> dict:
    """그 연결의 띠 상태 — 알림을 꺼낸다(한 번만 보인다)."""
    body = _ok(_call(dbb_api.tx, id=cid))
    return body["conns"][cid]


def _notices(cid, want, limit_s) -> tuple:
    """`want` 글의 알림이 올 때까지(최대 `limit_s` 초) `tx` 를 묻는다 → (본 알림 글 목록, 마지막 상태)."""
    seen = []
    end = time.monotonic() + limit_s
    while True:
        st = _state(cid)
        seen += [n.get("text") for n in st.get("notices") or []]
        if want in seen or time.monotonic() >= end:
            return seen, st
        time.sleep(0.2)


def _data(engine, info, cid, table=W, **kw):
    return _call(dbb_api.data, id=cid, schema=info["schema"], table=table, **kw)


def _by_id(body) -> dict:
    """`data`·`query` 결과 → {id 글: {열 이름 소문자: 값}}."""
    names = [str(c["name"]).lower() for c in body["columns"]]
    return {str(r[names.index("id")]): dict(zip(names, r)) for r in body["rows"]}


def _edit(engine, info, cid, pk_id, col, value, table=W, quoted_col=False):
    """셀 하나 고치기 — PK `id`. 열 이름은 따옴표 없이 만든 이름이면 엔진 꼴로 접는다."""
    column = col if quoted_col else _n(engine, col)
    return _call(dbb_api.update_row, id=cid, schema=info["schema"], table=table,
                 pk=json.dumps({_n(engine, "id"): str(pk_id)}), set=json.dumps({column: value}), before="")


class _Bg:
    """함수 하나를 스레드로 돌리고 결과·끝난 시각을 쥔다."""

    def __init__(self, fn, *args, **kw):
        self.result = None
        self.error = None
        self.done_at = None

        def run():
            try:
                self.result = fn(*args, **kw)
            except BaseException as e:      # noqa: BLE001 — join 이 다시 던진다
                self.error = e
            finally:
                self.done_at = time.monotonic()
        self._t = threading.Thread(target=run, daemon=True, name="dbbit-bg")
        self._t.start()

    def done(self) -> bool:
        return self.done_at is not None

    def check(self) -> None:
        """스레드가 예외로 끝났으면 지금 던진다 — 기다리는 고리 안에서 불러, 엉뚱한 단언이 대신 실패하지 않게."""
        if self.error is not None:
            raise AssertionError(f"뒤 스레드가 예외로 끝났다: {self.error!r}") from self.error

    def join(self, limit_s):
        self._t.join(limit_s)
        assert not self._t.is_alive(), f"스레드가 {limit_s}초 안에 끝나지 않았다"
        if self.error is not None:
            raise self.error
        return self.result


@contextlib.contextmanager
def _keep_busy(engine, cid):
    """오래 기다리는 동안 그 연결을 0.5초마다 읽기로 깨운다 — 읽기도 활동이라 3초 자동 롤백이 반영 대기를 지우지 않는다."""
    stop = threading.Event()

    def loop():
        while not stop.wait(0.5):
            try:
                _q(cid, DIALECT[engine]["one"])
            except Exception:
                pass
    t = threading.Thread(target=loop, daemon=True, name="dbbit-keep")
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join(15)


def _fail_class() -> str:
    """다리 stderr 의 마지막 「<op> 실패: <예외 클래스>」 줄의 클래스(다리는 op 이름과 클래스 이름만 적는다)."""
    for line in reversed(dbb_api.get_bridge().stderr_tail()):
        if " 실패: " in line:
            return line.split(" 실패: ", 1)[1].strip()
    return ""


def _wait_bridge_gone(pid, limit_s=20):
    end = time.monotonic() + limit_s
    while dbb_api.get_bridge().pid() == pid and time.monotonic() < end:
        time.sleep(0.1)
    assert dbb_api.get_bridge().pid() != pid, f"다리(pid {pid})가 {limit_s}초 안에 끝나지 않았다"


@pytest.mark.parametrize("engine", ENGINES)
def test_rule1_clean_read_releases_locks(engine):
    info = _need(engine)
    with _w_table(engine), _two(engine) as (a, b):
        body = _ok(_data(engine, info, a, table=_n(engine, W)))
        assert len(body["rows"]) == 3, body
        code, body = _q(b, f"ALTER TABLE {W} ADD c2 INT", timeout_s=10)
        assert code == 200, body


@pytest.mark.parametrize("engine", ENGINES)
def test_rule2_eof_rolls_back(engine):
    _need(engine)
    try:
        with _w_table(engine), _two(engine) as (a, b):
            _insert(a, 10)
            dbb_api.get_bridge().stop()             # stdin EOF — 다리가 칸마다 rollback 뒤 닫고 끝난다
            assert _count(engine, b, "id = 10") == 0
    finally:
        dbb_api.reset_bridge()                       # stop() 은 on_dead 를 부르지 않아 Tx 에 옛 반영 대기가 남는다


@pytest.mark.parametrize("engine", ENGINES)
def test_rule2_sigterm_rolls_back(engine):
    _need(engine)
    try:
        with _w_table(engine), _two(engine) as (a, b):
            _insert(a, 10)
            pid = dbb_api.get_bridge().pid()
            assert pid, "다리 pid 가 없다"
            os.kill(pid, signal.SIGTERM)             # JVM 종료 훅이 칸마다 rollback 뒤 닫는다
            _wait_bridge_gone(pid)
            assert _count(engine, b, "id = 10") == 0
    finally:
        dbb_api.reset_bridge()


@pytest.mark.parametrize("engine", ENGINES)
def test_scenario2_insert_then_rollback(engine):
    _need(engine)
    with _w_table(engine), _two(engine) as (a, b):
        _insert(a, 10)
        assert _count(engine, a, "id = 10") == 1     # 같은 트랜잭션 안이라 A 에는 보인다
        body = _ok(_call(dbb_api.rollback, id=a))
        assert body["rolled_back"] is True and body["tx"]["pending"] is False, body
        assert _count(engine, a, "id = 10") == 0
        assert _count(engine, b, "id = 10") == 0


@pytest.mark.parametrize("engine", ENGINES)
def test_scenario2_cell_edit_commit_visible_elsewhere(engine):
    info = _need(engine)
    day = "2026-12-11T00:00" if engine == "oracle" else "2026-12-11"   # Oracle DATE 는 TIMESTAMP 로 와 시각까지 보인다
    with _w_table(engine), _two(engine) as (a, b):
        table = _n(engine, W)
        body = _ok(_edit(engine, info, a, 1, "d", day, table=table))
        assert body["count"] == 1 and body["tx"]["pending"] is True, body
        body = _ok(_edit(engine, info, a, 1, "amt", "12.34", table=table))
        assert body["count"] == 1 and body["tx"]["changes_total"] == 2, body
        body = _ok(_call(dbb_api.commit, id=a))
        assert body["committed"] is True and body["tx"]["pending"] is False, body
        row = _by_id(_ok(_data(engine, info, b, table=table)))["1"]
        assert row["d"] == day and row["amt"] == "12.34", row


@pytest.mark.parametrize("engine", ENGINES)
def test_scenario3_zero_rows_and_db_error_undo_only_that_cell(engine):
    info = _need(engine)
    with _w_table(engine), _two(engine) as (a, b):
        table = _n(engine, W)
        _insert(a, 10)
        code, body = _edit(engine, info, a, 999, "name", "x", table=table)
        assert code == 400 and body.get("undone") == "savepoint" and body.get("count") == 0, body
        code, body = _edit(engine, info, a, 10, "name", "n" * 41, table=table)    # 40자 열 — 엔진 오류
        assert code == 400 and body.get("undone") == "savepoint", body
        st = _state(a)
        assert st["pending"] is True and len(st["changes"]) == 1, st
        _ok(_call(dbb_api.commit, id=a))
        assert _scalar(b, f"SELECT name FROM {W} WHERE id = 10") == "ten"
        assert _count(engine, b, "id = 999") == 0


@pytest.mark.parametrize("engine", ENGINES)
def test_scenario4_idle_auto_rollback(engine):
    _need(engine)
    assert dbb_tx.idle_ms_from_env() == 3000, "bin/dbbench-integ 로 돌려라(WATCHDOG_DBBENCH_IDLE_MS=3000)"
    want = "자동 롤백했다 — 3초 동안 손대지 않아 반영 안 된 변경을 되돌렸다"
    with _w_table(engine), _two(engine) as (a, b):
        _insert(a, 10)
        time.sleep(4)
        seen, st = _notices(a, want, 5)
        assert want in seen, seen
        assert st["pending"] is False, st
        assert _count(engine, a, "id = 10") == 0     # A 자신에게도 없다 — 롤백이 엔진에 닿았다(B 의 0 은 「커밋 안 됨」뿐)
        assert _count(engine, b, "id = 10") == 0


@pytest.mark.parametrize("engine", ENGINES)
def test_scenario5_mssql_set_nocount_update_stays_pending(engine):
    _need(engine, ("mssql",), "MSSQL 전용 시나리오(요청 7절 5)")
    with _w_table(engine), _two(engine) as (a, b):
        body = _ok(_q(a, f"SET NOCOUNT ON UPDATE {W} SET name = 'n5' WHERE id = 1"))
        assert body["kind"] == "write" and body["tx"]["pending"] is True, body
        assert _count(engine, b, "name = 'n5'") == 0


@pytest.mark.parametrize("engine", ENGINES)
def test_scenario6_unknown_then_not_run(engine, monkeypatch):
    info = _need(engine)
    want = "확인했다 — 앞 요청은 실행되지 않았다. 값은 그대로다"
    monkeypatch.setattr(dbb_tx, "TX_MS", 3000)
    monkeypatch.setattr(dbb_bridge, "GRACE_MS", 1000)
    dbb_api.reset_bridge()                           # GRACE_MS 는 다리를 만들 때 읽는다
    try:
        with _w_table(engine), _two(engine) as (a, b):
            table = _n(engine, W)
            sleep = _Bg(_q, a, DIALECT[engine]["sleep_n"](8), timeout_s=30)
            time.sleep(0.5)
            sleep.check()
            code, body = _edit(engine, info, a, 1, "name", "n6", table=table)    # 잠자기 뒤에 줄 선다 — 3초 + 1초에 떠난다
            assert code == 504 and body.get("unknown") is True, body
            st = _state(a)
            assert st["unknown"] is True, st
            code, body = sleep.join(30)
            # 잠자기 응답의 `tx` 가 그 사이 온 늦은 답 알림을 먼저 꺼냈을 수 있다 — 거기 든 알림도 센다
            early = [n.get("text") for n in ((body.get("tx") or {}).get("notices") or [])] if code == 200 else []
            seen, st = _notices(a, want, 0 if want in early else 10)
            assert want in early + seen, (early, seen)
            assert _scalar(b, f"SELECT name FROM {W} WHERE id = 1") == "one"
            body = _ok(_edit(engine, info, b, 1, "name", "n6b", table=table))     # A 가 그 행을 잠그지 않았다
            assert body["count"] == 1, body
            _ok(_call(dbb_api.rollback, id=b))
    finally:
        dbb_api.reset_bridge()                       # 짧은 여유로 지은 다리를 뒤 시험에 남기지 않는다(_two 정리 뒤)


@pytest.mark.parametrize("engine", ENGINES)
def test_rule4_set_autocommit_turned_back_off(engine):
    _need(engine, ("mysql", "mariadb", "mssql"), "문장으로 autocommit 을 켜는 길이 없다")
    sql = "SET IMPLICIT_TRANSACTIONS OFF" if engine == "mssql" else "SET autocommit=1"
    with _w_table(engine), _two(engine) as (a, b):
        _insert(a, 10)
        body = _ok(_q(a, sql))
        committed = bool(body.get("committed_before"))
        tail = dbb_tx.AUTOCOMMIT_COMMITTED_TAIL if committed else ""
        assert body.get("notice") == dbb_tx.AUTOCOMMIT_RESET_TEXT + tail, body
        if engine in MY:
            assert committed, body                   # MySQL 계열은 autocommit 을 켜는 순간 열린 트랜잭션을 커밋한다
        else:
            # 판정 10 — MSSQL 은 엔진이 열려 있다고 하면 반영 대기 그대로, 꼬리는 committed_before 가 사실일 때만
            _fact(engine, f"SET IMPLICIT_TRANSACTIONS OFF 뒤 committed_before={committed}, "
                          f"반영 대기={body['tx']['pending']}")
            assert body["tx"]["pending"] is (not committed), body
        _insert(a, 11)
        _ok(_call(dbb_api.rollback, id=a))
        assert _count(engine, b, "id = 10") == (1 if committed else 0)
        assert _count(engine, b, "id = 11") == 0


@pytest.mark.parametrize("engine", ENGINES)
def test_rule4_call_sets_autocommit(engine):
    _need(engine, MY, "CALL 안 autocommit 은 MySQL 계열만")
    drop = "DROP PROCEDURE IF EXISTS dbb_it_ac"
    with _w_table(engine, cleanup=[drop]) as setup, _two(engine) as (a, b):
        ok, msg = TESTDB.run_setup(setup, [drop, "CREATE PROCEDURE dbb_it_ac() BEGIN SET autocommit = 1; END"])
        assert ok, msg
        _insert(a, 10)
        body = _ok(_q(a, "CALL dbb_it_ac()"))
        assert dbb_tx.AUTOCOMMIT_RESET_TEXT in (body.get("notice") or ""), body
        assert _count(engine, b, "id = 10") == 1


@pytest.mark.parametrize("engine", ENGINES)
def test_rule5_tx_end_statements(engine):
    _need(engine)
    with _w_table(engine), _two(engine) as (a, b):
        _insert(a, 10)
        body = _ok(_q(a, DIALECT[engine]["end_tx"]))
        assert body.get("notice") == "앞선 변경 커밋됨" and body["tx"]["pending"] is False, body
        assert _count(engine, b, "id = 10") == 1


@pytest.mark.parametrize("engine", ENGINES)
def test_rule5_mssql_nested_commit_tran(engine):
    _need(engine, ("mssql",), "@@TRANCOUNT 는 MSSQL 만")
    with _w_table(engine), _two(engine) as (a, b):
        _ok(_q(a, "BEGIN TRAN t1"))
        _ok(_q(a, "BEGIN TRAN t1"))
        _insert(a, 10)
        n = int(_scalar(a, "SELECT @@TRANCOUNT"))
        _fact(engine, f"IMPLICIT_TRANSACTIONS ON 연결에서 BEGIN TRAN 둘 + INSERT 뒤 @@TRANCOUNT={n}")
        assert n >= 2, n
        body = _ok(_q(a, "COMMIT TRAN t1"))
        assert body.get("notice") == dbb_tx.STILL_OPEN_TEXT and body["tx"]["pending"] is True, body
        for _ in range(n - 2):                       # IMPLICIT_TRANSACTIONS 아래 첫 BEGIN TRAN 이 둘을 올리면 하나 더 남는다
            body = _ok(_q(a, "COMMIT TRAN"))
            assert body.get("notice") == dbb_tx.STILL_OPEN_TEXT and body["tx"]["pending"] is True, body
        assert _count(engine, b, "id = 10") == 0
        body = _ok(_q(a, "COMMIT TRAN"))
        assert body.get("tx_open") is False and body["tx"]["pending"] is False, body
        assert body.get("notice") == "앞선 변경 커밋됨", body
        assert _count(engine, b, "id = 10") == 1


@pytest.mark.parametrize("engine", ENGINES)
def test_rule5_unlock_tables(engine):
    _need(engine, MY, "LOCK·UNLOCK TABLES 는 MySQL 계열만")
    with _w_table(engine), _two(engine) as (a, b):
        _insert(a, 10)
        body = _ok(_q(a, "UNLOCK TABLES"))           # LOCK TABLES 없이 연 트랜잭션은 커밋하지 않는다
        assert body["tx"]["pending"] is True, body
        assert _count(engine, b, "id = 10") == 0
        body = _ok(_q(a, f"LOCK TABLES {W} WRITE"))
        assert body.get("notice") == "앞선 변경 커밋됨", body
        _ok(_q(a, "UNLOCK TABLES"))
        assert _count(engine, b, "id = 10") == 1


@pytest.mark.parametrize("engine", ENGINES)
def test_rule5_ddl_failure_tells_truth(engine):
    _need(engine, ("oracle", "mariadb", "mysql"), "DDL 이 트랜잭션 안이라 앞선 변경을 커밋하지 않는다 — 물을 것이 없다")
    with _w_table(engine), _two(engine) as (a, b):
        _insert(a, 10)
        code, body = _q(a, f"CREATE TABLE {W} (a INT)")    # 이미 있는 표 — 엔진은 DDL 앞에서 커밋한 뒤 실패한다
        assert code == 400 and body.get("notice") == dbb_tx.DDL_FAILED_COMMITTED_TEXT, body
        assert _state(a)["pending"] is False
        assert _count(engine, b, "id = 10") == 1
        _insert(a, 11)
        code, body = _q(a, "CREATE TABLE (")               # 구문 오류 — 실행 전에 막혀 커밋하지 않는다
        assert code == 400, body
        assert _state(a)["pending"] is True
        assert _count(engine, b, "id = 11") == 0
        _ok(_call(dbb_api.rollback, id=a))
        assert _count(engine, b, "id = 11") == 0


@pytest.mark.parametrize("engine", ENGINES)
def test_rule6_savepoint_refusal_full_rollback(engine):
    pytest.skip(f"{engine}: 여섯 엔진 모두 savepoint 를 받는다 — 거절을 만들 수 없다. 전체 롤백 길은 "
                "`test_dbb_tx.py::test_savepoint_refusal_full_rollback_clears_band_not_cell_undo` 와 "
                "`--selftest` `cellUpdate` ③ 이 잰다")


@pytest.mark.parametrize("engine", ENGINES)
def test_rule7_cancel_targets_only_long_query(engine):
    _need(engine)
    d = DIALECT[engine]
    with _w_table(engine), _two(engine) as (a, _b):
        _ok(_q(a, d["one"]))                         # 연결을 먼저 연다 — 여는 중에는 다리가 끊지 못한다
        long_q = _Bg(_q, a, d["loop"], cid="long", timeout_s=60)
        time.sleep(1.0)
        ones = [_Bg(_q, a, d["one"]) for _ in range(2)]
        time.sleep(0.3)
        state = "none"
        end = time.monotonic() + 5
        while state == "none" and time.monotonic() < end:
            long_q.check()
            assert not long_q.done(), f"긴 쿼리가 취소 전에 끝났다: {long_q.result}"
            state = _ok(_call(dbb_api.cancel, cid="long"))["state"]
            if state == "none":
                time.sleep(0.2)
        assert state == "running", state
        long_q.join(10)
        for one in ones:
            body = _ok(one.join(30))
            assert len(body["rows"]) == 1, body


def _deadlock(engine, a, b) -> dict:
    """A 1행·B 2행을 고친 뒤 A 2행(스레드), 0.7초 뒤 B 1행 — 오류로 돌아온 쪽이 희생자다.

    Oracle 밖은 엔진이 희생자의 트랜잭션을 통째로 되돌려 이긴 쪽이 곧 끝나고(그래서 「먼저 끝난 쪽」이 아니라 「오류인 쪽」으로 가른다),
    Oracle 은 ORA-00060 이 문장만 되돌려 이긴 쪽이 희생자의 롤백까지 기다린다.
    → {victim, winner, body(희생자 오류 본문), winner_bg, own(희생자가 먼저 고친 (id, 값))}.
    """
    _ok(_q(a, f"UPDATE {W} SET name = 'a1' WHERE id = 1"))
    _ok(_q(b, f"UPDATE {W} SET name = 'b2' WHERE id = 2"))
    bgs = {a: _Bg(_q, a, f"UPDATE {W} SET name = 'a2' WHERE id = 2", timeout_s=30)}
    time.sleep(0.7)
    bgs[b] = _Bg(_q, b, f"UPDATE {W} SET name = 'b1' WHERE id = 1", timeout_s=30)
    end = time.monotonic() + 40
    victim = None
    while victim is None and time.monotonic() < end:
        for cid, bg in bgs.items():
            if bg.done() and (bg.error is not None or bg.result[0] != 200):
                victim = cid
                break
        else:
            if all(bg.done() for bg in bgs.values()):
                break
            time.sleep(0.1)
    assert victim is not None, {cid: (bg.result, bg.error) for cid, bg in bgs.items()}
    code, body = bgs[victim].join(1)
    assert code == 400, body
    winner = b if victim == a else a
    return {"victim": victim, "winner": winner, "body": body, "winner_bg": bgs[winner],
            "own": (1, "a1") if victim == a else (2, "b2")}


def _victim_kept(engine, dl) -> bool:
    """희생자가 제 연결에서 자기가 먼저 고친 행을 읽어 그 값이 아직 있나 — 있으면 엔진이 그 변경을 쥐고 있다.

    MSSQL 은 이긴 쪽이 그 행을 막 고쳐 잠갔을 수 있어 `NOLOCK` 으로 읽는다(제 변경이 남았으면 제 값, 아니면 커밋된 값·이긴 쪽 값).
    """
    own_id, own_val = dl["own"]
    hint = " WITH (NOLOCK)" if engine == "mssql" else ""
    return _scalar(dl["victim"], f"SELECT name FROM {W}{hint} WHERE id = {own_id}") == own_val


def _deadlock_finish(dl) -> dict:
    """희생자를 롤백하고 이긴 쪽을 기다린다 → 이긴 쪽 응답 본문(200·반영 대기)."""
    _ok(_call(dbb_api.rollback, id=dl["victim"]))
    body = _ok(dl["winner_bg"].join(35))
    assert body["tx"]["pending"] is True, body
    return body


@pytest.mark.parametrize("engine", ENGINES)
def test_rule8_deadlock_victim_and_winner(engine):
    _need(engine)
    with _w_table(engine), _two(engine) as (a, b):
        dl = _deadlock(engine, a, b)
        body = dl["body"]
        st = _state(dl["victim"])
        if engine == "oracle":
            # ORA-00060 은 문장만 되돌린다 — 앞선 변경이 남아 반영 대기 그대로(설계 10.2 규칙 8 과 어긋남 14, 판정 11)
            assert not body.get("rolled_back") and st["pending"] is True, (body, st)
        else:
            assert body.get("rolled_back") is True and st["pending"] is False, (body, st)
            assert _victim_kept(engine, dl) is False, "희생자의 앞선 변경이 엔진에 남았다 — 띠만 거짓 「깨끗함」이다"
        _deadlock_finish(dl)


@pytest.mark.parametrize("engine", ENGINES)
def test_rule8_delete_conn_while_pending_rolls_back(engine):
    _need(engine)
    with _w_table(engine), _two(engine) as (a, b):
        _insert(a, 10)
        code, body = _call(dbb_api.conn_delete, id=a)
        assert code == 409 and body.get("need_confirm") is True, body
        body = _ok(_call(dbb_api.conn_delete, id=a, confirm_rollback=1))
        assert body["deleted"] is True, body
        assert _count(engine, b, "id = 10") == 0


QUOTED_TABLE = "dbb_It Mixed-1"
QUOTED_COL = "Odd Col"


@pytest.mark.parametrize("engine", ENGINES)
def test_quoted_identifiers_list_data_cell_edit(engine):
    info = _need(engine)
    q = "`" if engine in MY else '"'
    t, c = f"{q}{QUOTED_TABLE}{q}", f"{q}{QUOTED_COL}{q}"
    ddl = f"CREATE TABLE {t} ({_pk_col(engine)}, {c} {DIALECT[engine]['vc']}(40))"
    with _table(engine, f"DROP TABLE {t}", [ddl, f"INSERT INTO {t} (id, {c}) VALUES (1, 'old')"]), \
            _two(engine) as (a, b):
        body = _ok(_call(dbb_api.tables, id=a, schema=info["schema"]))
        assert QUOTED_TABLE in [x["name"] for x in body["tables"]], body
        body = _ok(_data(engine, info, a, table=QUOTED_TABLE))
        assert len(body["rows"]) == 1, body
        body = _ok(_edit(engine, info, a, 1, QUOTED_COL, "new", table=QUOTED_TABLE, quoted_col=True))
        assert body["count"] == 1, body
        _ok(_call(dbb_api.commit, id=a))
        row = _by_id(_ok(_data(engine, info, b, table=QUOTED_TABLE)))["1"]
        assert row[QUOTED_COL.lower()] == "new", row


@pytest.mark.parametrize("engine", ENGINES)
def test_real_bridge_stderr_has_no_secret_or_sql(engine):
    info = _need(engine)
    marker = "marker-sql-9"
    tail_dual = {"oracle": " FROM dual", "db2": " FROM SYSIBM.SYSDUMMY1"}.get(engine, "")
    with _w_table(engine), _two(engine) as (a, _b):
        _ok(_q(a, f"SELECT '{marker}' AS m{tail_dual}"))
        _insert(a, 10, name=marker)
        code, body = _q(a, f"SELECT '{marker}' FROM dbb_it_none")
        assert code == 400, body
        _call(dbb_api.rollback, id=a)
        tail = "\n".join(dbb_api.get_bridge().stderr_tail())
        assert marker not in tail, tail
        if info.get("secret"):
            assert info["secret"] not in tail, "다리 stderr 에 비밀번호가 있다"


@pytest.mark.parametrize("engine", ENGINES)
def test_row_cap_truncation_and_offset(engine):
    info = _need(engine)
    with _w_table(engine), _two(engine) as (a, _b):
        table = _n(engine, W)
        body = _ok(_data(engine, info, a, table=table, limit=2))
        assert len(body["rows"]) == 2 and body["truncated"] is True, body
        body = _ok(_data(engine, info, a, table=table, offset=2))
        assert len(body["rows"]) == 1 and body["truncated"] is False, body
        body = _ok(_q(a, f"SELECT id FROM {W} ORDER BY id", max_rows=2))
        assert len(body["rows"]) == 2 and body["truncated_reason"] == "rows", body


@pytest.mark.parametrize("engine", ENGINES)
def test_query_timeout_then_connection_still_usable(engine):
    _need(engine)
    with _w_table(engine), _two(engine) as (a, _b):
        code, body = _q(a, DIALECT[engine]["loop"], timeout_s=2)
        assert code in (400, 504), (code, body)
        body = _ok(_q(a, DIALECT[engine]["one"]))
        assert len(body["rows"]) == 1, body


@pytest.mark.parametrize("engine", ENGINES)
def test_slow_connection_does_not_block_another(engine):
    _need(engine)
    d = DIALECT[engine]
    with _w_table(engine), _two(engine) as (a, b):
        _ok(_q(b, d["one"]))                         # B 연결을 먼저 연다 — 재는 것은 연결 열기가 아니다
        slow = _Bg(_q, a, d["sleep_n"](10), timeout_s=30)
        time.sleep(0.5)
        t0 = time.monotonic()
        body = _ok(_q(b, d["one"]))
        took = time.monotonic() - t0
        assert len(body["rows"]) == 1 and took < 2, (took, body)
        slow.check()
        assert not slow.done(), "잠자기가 벌써 끝났다 — 겹쳐 재지 못했다"
        slow.join(30)


@pytest.mark.parametrize("engine", ENGINES)
def test_response_cap_32mib(engine):
    _need(engine)
    with _w_table(engine), _two(engine) as (a, _b):
        body = _ok(_q(a, DIALECT[engine]["big"], max_rows=10000, timeout_s=120))
        assert body["truncated_reason"] == "bytes" and len(body["rows"]) < 9000, \
            (body.get("truncated_reason"), len(body.get("rows") or []))


def _lob_text(v):
    """CLOB·NCLOB 칸은 {$clob, len, cut}, TEXT·LONGTEXT·NVARCHAR(MAX) 는 글 그대로 온다 → 글."""
    if isinstance(v, dict):
        assert v.get("cut") is False and v.get("len") == len(v.get("$clob") or ""), v
        return v["$clob"]
    return v


@pytest.mark.parametrize("engine", ENGINES)
def test_blob_clob_conversion_and_edit(engine):
    info = _need(engine)
    d = DIALECT[engine]
    lob = "dbb_it_lob"
    ddl = f"CREATE TABLE {lob} ({_pk_col(engine)}, b {d['blob']}, c {d['clob']})"
    ins = f"INSERT INTO {lob} (id, b, c) VALUES (1, {d['blob_lit']}, {_rep(engine, 'c', 5000)})"
    with _table(engine, f"DROP TABLE {lob}", [ddl, ins]), _two(engine) as (a, b):
        table = _n(engine, lob)
        row = _by_id(_ok(_data(engine, info, a, table=table)))["1"]
        assert row["b"] == {"$bytes": "00ff10", "len": 3}, row["b"]
        assert _lob_text(row["c"]) == "c" * 5000
        code, body = _edit(engine, info, a, 1, "b", "00", table=table)
        assert code == 400 and "이진 값은 보기만 한다 — 고칠 수 없다" in str(body.get("error")), body
        body = _ok(_edit(engine, info, a, 1, "c", "z" * 6000, table=table))
        assert body["count"] == 1, body
        _ok(_call(dbb_api.commit, id=a))
        row = _by_id(_ok(_data(engine, info, b, table=table)))["1"]
        assert _lob_text(row["c"]) == "z" * 6000


@pytest.mark.parametrize("engine", ENGINES)
def test_bridge_kill_lost_notice_then_next_request_ok(engine):
    _need(engine)
    try:
        with _w_table(engine), _two(engine) as (a, b):
            _insert(a, 10)
            pid = dbb_api.get_bridge().pid()
            assert pid, "다리 pid 가 없다"
            os.kill(pid, signal.SIGKILL)
            seen, st = _notices(a, dbb_tx.LOST_TEXT, 2)
            assert dbb_tx.LOST_TEXT in seen, seen
            assert st["pending"] is False, st
            _ok(_call(dbb_api.schemas, id=a))       # 새 다리가 뜬다
            assert _count(engine, b, "id = 10") == 0
    finally:
        dbb_api.reset_bridge()


@pytest.mark.parametrize("engine", ENGINES)
def test_pg_session_set_survives_read_rollback(engine):
    _need(engine, ("postgresql",), "SET 을 트랜잭션이 되돌리는 엔진은 PostgreSQL 만")
    with _two(engine) as (a, _b):
        _ok(_q(a, "SET application_name = 'dbbit'"))
        for _ in range(2):
            assert _scalar(a, "SELECT current_setting('application_name')") == "dbbit"


@pytest.mark.parametrize("engine", ENGINES)
def test_pg_error_rolls_back_whole_tx(engine):
    _need(engine, ("postgresql",), "오류 난 트랜잭션을 버려야 하는 엔진은 PostgreSQL 만(갈림길 3)")
    with _w_table(engine), _two(engine) as (a, b):
        _insert(a, 10)
        code, body = _q(a, "SELECT * FROM dbb_it_none")
        assert code == 400 and body.get("rolled_back") is True, body
        seen, st = _notices(a, dbb_tx.ENGINE_ROLLBACK_TEXT, 0)
        assert dbb_tx.ENGINE_ROLLBACK_TEXT in seen and st["pending"] is False, (seen, st)
        assert _count(engine, a, "id = 10") == 0     # A 자신에게도 없다 — 엔진이 실제로 되돌렸다
        assert _count(engine, b, "id = 10") == 0


# ================================================================ 추가 실측(앞 작업 검토가 넘긴 것)
# 엔진마다 안전한 기대를 단언한다 — 띠가 엔진이 실제로 쥔 것과 같고, 엔진이 쥔 앞선 변경을 우리가 지우지 않는다.
# 잰 값(SQLSTATE·예외 클래스·타입)은 `_fact` 경고 줄로 남긴다. 이 묶음은 위 32 × 6 셈 밖이고, 시험마다 그 엔진에만
# 매개한다(닿지 않는 엔진의 건너뜀으로 192 를 가리지 않게).


@pytest.mark.parametrize("engine", ("oracle",))
def test_extra_oracle_date_type_and_cell_round_trip(engine):
    info = _need(engine)
    with _w_table(engine), _two(engine) as (a, b):
        table = _n(engine, W)
        shown = _by_id(_ok(_data(engine, info, a, table=table)))["1"]["d"]
        # 다리 bind 는 TIMESTAMP(93) 만 `…T…` 글을 받는다 — DATE(91)면 「DATE 꼴이 아니다」로 400
        code, body = _edit(engine, info, a, 1, "d", "2026-12-11T13:45", table=table)
        _fact(engine, f"DATE 열 보기 값 {shown!r} · 시각 든 값 고치기 {code} → getColumns DATA_TYPE "
                      f"{'93(TIMESTAMP)' if code == 200 else '91(DATE)'} 로 읽힘 · {body.get('error', '')}")
        new = "2026-12-11T13:45" if "T" in shown else "2026-12-11"
        if new != "2026-12-11T13:45":
            code, body = _edit(engine, info, a, 1, "d", new, table=table)
        assert code == 200, (shown, body)                  # 보인 꼴 그대로 다시 보낼 수 있어야 한다
        _ok(_call(dbb_api.commit, id=a))
        assert _by_id(_ok(_data(engine, info, b, table=table)))["1"]["d"] == new


@pytest.mark.parametrize("engine", MY)
def test_extra_mysql_tinyint1_bit_cell_round_trip(engine):
    info = _need(engine)
    t = "dbb_it_bit"
    with _table(engine, f"DROP TABLE {t}", [f"CREATE TABLE {t} (id INT PRIMARY KEY, f TINYINT(1))",
                                            f"INSERT INTO {t} (id, f) VALUES (1, 0), (2, 1)"]), _two(engine) as (a, b):
        cols = {c["name"]: c for c in _ok(_call(dbb_api.columns, id=a, schema=info["schema"], table=t))["columns"]}
        rows = _by_id(_ok(_data(engine, info, a, table=t)))
        zero, one = rows["1"]["f"], rows["2"]["f"]
        _fact(engine, f"TINYINT(1) 열 타입 이름 {cols['f']['type']!r} · 보기 값 0→{zero!r} 1→{one!r}")
        assert zero != one, rows
        for value in (one, zero):                          # 보인 꼴 그대로 보내 되돌린다
            body = _ok(_edit(engine, info, a, 1, "f", value, table=t))
            assert body["count"] == 1, body
            _ok(_call(dbb_api.commit, id=a))
            assert _by_id(_ok(_data(engine, info, b, table=t)))["1"]["f"] == value
        assert _scalar(b, f"SELECT f + 0 FROM {t} WHERE id = 1") == "0"


@pytest.mark.parametrize("engine", MY)
def test_extra_mysql_lock_wait_timeout_keeps_band_true(engine):
    _need(engine)
    with _w_table(engine), _two(engine) as (a, b):
        engine_rolls_all = _scalar(b, "SELECT @@innodb_rollback_on_timeout") in ("1", "true", "ON")
        _ok(_q(b, "SET innodb_lock_wait_timeout = 1"))
        _ok(_q(b, f"UPDATE {W} SET name = 'b2' WHERE id = 2"))    # B 의 앞선 변경
        _ok(_q(a, f"UPDATE {W} SET name = 'a1' WHERE id = 1"))    # A 가 1행을 쥔다
        with _keep_busy(engine, a):
            code, body = _q(b, f"UPDATE {W} SET name = 'b1' WHERE id = 1", timeout_s=30)
        assert code == 400, body
        _fact(engine, f"잠금 대기 시한 sql_state={body.get('sql_state')!r} vendor={body.get('vendor_code')!r} "
                      f"예외={_fail_class()!r} rolled_back={body.get('rolled_back')!r} "
                      f"innodb_rollback_on_timeout={engine_rolls_all}")
        band = _state(b)["pending"]
        kept = _scalar(b, f"SELECT name FROM {W} WHERE id = 2") == "b2"
        assert kept is (not engine_rolls_all), "엔진이 쥔 앞선 변경을 다리가 지웠다(또는 그 반대)"
        assert band is kept, (band, kept)
        assert bool(body.get("rolled_back")) is (not kept), body


@pytest.mark.parametrize("engine", ("oracle",))
def test_extra_oracle_deadlock_ora00060_band_matches_engine(engine):
    _need(engine)
    with _w_table(engine), _two(engine) as (a, b):
        dl = _deadlock(engine, a, b)
        body = dl["body"]
        _fact(engine, f"교착 sql_state={body.get('sql_state')!r} vendor={body.get('vendor_code')!r} "
                      f"예외={_fail_class()!r} rolled_back={body.get('rolled_back')!r}")
        kept = _victim_kept(engine, dl)
        band = _state(dl["victim"])["pending"]
        assert kept is True, "ORA-00060 뒤 희생자의 앞선 변경이 사라졌다"
        assert band is kept and not body.get("rolled_back"), (band, body)
        _deadlock_finish(dl)


@pytest.mark.parametrize("engine", ("oracle",))
def test_extra_oracle_serialization_ora08177_band_matches_engine(engine):
    _need(engine)
    with _w_table(engine), _two(engine) as (a, b):
        _ok(_q(b, "SET TRANSACTION ISOLATION LEVEL SERIALIZABLE"))
        _ok(_q(b, f"UPDATE {W} SET name = 'b2' WHERE id = 2"))    # B 의 앞선 변경
        _ok(_q(a, f"UPDATE {W} SET name = 'a1' WHERE id = 1"))
        _ok(_call(dbb_api.commit, id=a))                          # B 의 스냅샷 뒤에 1행이 바뀌었다
        code, body = _q(b, f"UPDATE {W} SET name = 'b1' WHERE id = 1")
        assert code == 400, body
        _fact(engine, f"직렬화 실패 sql_state={body.get('sql_state')!r} vendor={body.get('vendor_code')!r} "
                      f"예외={_fail_class()!r} rolled_back={body.get('rolled_back')!r}")
        kept = _scalar(b, f"SELECT name FROM {W} WHERE id = 2") == "b2"
        band = _state(b)["pending"]
        assert kept is True, "ORA-08177 뒤 앞선 변경이 사라졌다 — 문장만 되돌리는 오류에 다리가 롤백했다"
        assert band is kept and not body.get("rolled_back"), (band, body)


def _mssql_second_statement(engine, sql):
    """MSSQL 루틴 머리 뒤 `; DELETE` — 요청 뒤에도 표에 3행이 남는다(둘째 문장은 돌지 않았다)."""
    with _w_table(engine, cleanup=["IF OBJECT_ID('dbb_it_f') IS NOT NULL DROP FUNCTION dbb_it_f"]), \
            _two(engine) as (a, _b):
        code, body = _q(a, sql)
        _fact(engine, f"{sql[:48]!r}… → {code} {str(body.get('error') or '')[:120]!r}")
        assert _count(engine, a, "1 = 1") == 3, "둘째 문장 DELETE 가 돌았다"   # A 자신의 트랜잭션 안에서도 지워지지 않았다
        _call(dbb_api.rollback, id=a)                 # 만든 함수가 잡은 스키마 잠금을 풀어 정리 DROP 이 막히지 않게


@pytest.mark.parametrize("engine", ("mssql",))
def test_extra_mssql_inline_tvf_second_statement_never_runs(engine):
    _need(engine)
    _mssql_second_statement(engine, f"CREATE FUNCTION dbb_it_f() RETURNS TABLE AS RETURN SELECT 1 AS a; DELETE FROM {W}")


@pytest.mark.parametrize("engine", ("mssql",))
def test_extra_mssql_clr_function_second_statement_never_runs(engine):
    _need(engine)
    _mssql_second_statement(engine, f"CREATE FUNCTION dbb_it_f() RETURNS INT AS EXTERNAL NAME a.b.c; DELETE FROM {W}")


@pytest.mark.parametrize("engine", MY)
def test_extra_mysql_tx_open_is_answered(engine):
    _need(engine)
    with _w_table(engine), _two(engine) as (a, _b):
        _insert(a, 10)
        body = _ok(_q(a, "UNLOCK TABLES"))
        assert body.get("tx_open") is True, body           # 모름(None)이 아니라 실제 답
        _ok(_call(dbb_api.rollback, id=a))
        body = _ok(_q(a, "UNLOCK TABLES"))
        _fact(engine, f"깨끗한 연결 UNLOCK TABLES 뒤 tx_open={body.get('tx_open')!r} 반영 대기={body['tx']['pending']!r}")


@pytest.mark.parametrize("engine", ("db2",))
def test_extra_db2_date_timestamp_iso_round_trip(engine):
    info = _need(engine)
    t = "dbb_it_dt"
    with _table(engine, f"DROP TABLE {t}",
                [f"CREATE TABLE {t} ({_pk_col(engine)}, d DATE, ts TIMESTAMP)",
                 f"INSERT INTO {t} (id, d, ts) VALUES (1, '2026-12-10', '2026-12-10 13:45:00')"]), \
            _two(engine) as (a, b):
        table = _n(engine, t)
        row = _by_id(_ok(_data(engine, info, a, table=table)))["1"]
        _fact(engine, f"DATE 보기 값 {row['d']!r} · TIMESTAMP 보기 값 {row['ts']!r}")
        assert row["d"] == "2026-12-10" and row["ts"] == "2026-12-10T13:45", row
        for col, sent, back in (("d", "2026-12-11", "2026-12-11"), ("ts", "2026-12-11T08:30", "2026-12-11T08:30"),
                                ("ts", "2026-12-12", "2026-12-12T00:00")):
            body = _ok(_edit(engine, info, a, 1, col, sent, table=table))
            assert body["count"] == 1, body
            _ok(_call(dbb_api.commit, id=a))
            assert _by_id(_ok(_data(engine, info, b, table=table)))["1"][col] == back, (col, sent)


# 이슈 #20250 — TIME 칸 소수 초. 소수 초를 담는 TIME 꼴이 엔진마다 다르다(MySQL·MariaDB 는 TIME 기본이 소수 0자리).
# DB2 TIME 은 소수 초가 없고, Oracle 은 TIME 형이 없다.
_TIME_COL = {"postgresql": "TIME(6)", "mysql": "TIME(6)", "mariadb": "TIME(6)", "mssql": "TIME(7)", "db2": "TIME"}


@pytest.mark.parametrize("engine", ENGINES)
def test_time_fraction_round_trip(engine):
    info = _need(engine, only=_TIME_COL, why="TIME 형이 없다")
    t = "dbb_it_tm"
    frac = engine != "db2"
    first = "01:02:03.5" if frac else "01:02:03"
    with _table(engine, f"DROP TABLE {t}",
                [f"CREATE TABLE {t} ({_pk_col(engine)}, tm {_TIME_COL[engine]})",
                 f"INSERT INTO {t} (id, tm) VALUES (1, '{first}')"]), \
            _two(engine) as (a, b):
        table = _n(engine, t)
        row = _by_id(_ok(_data(engine, info, a, table=table)))["1"]
        assert row["tm"] == ("01:02:03.500" if frac else "01:02:03"), row          # 읽기도 소수 초를 지닌다
        cases = [("08:30:15", "08:30:15"), ("08:30", "08:30")]                      # 소수 초 없는 값은 전과 같다
        if frac:
            cases += [("12:34:56.789", "12:34:56.789"), ("12:34:56.123456", "12:34:56.123456")]
        for sent, back in cases:
            body = _ok(_edit(engine, info, a, 1, "tm", sent, table=table))
            assert body["count"] == 1, (sent, body)
            _ok(_call(dbb_api.commit, id=a))
            got = _by_id(_ok(_data(engine, info, b, table=table)))["1"]["tm"]
            assert got == back, (sent, got)
        if not frac:
            code, body = _edit(engine, info, a, 1, "tm", "12:34:56.789", table=table)
            _call(dbb_api.rollback, id=a)
            _fact(engine, f"소수 초 TIME 보냄 → {code} {str(body.get('error') or body.get('count'))[:120]!r}")
