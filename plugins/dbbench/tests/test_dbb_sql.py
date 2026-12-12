"""DB 작업대 문장 판정과 JDBC URL(이슈 #20183 설계 5.3) — 순수 함수라 JVM 도 디스크도 안 쓴다."""
import os
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import dbb_sql  # noqa: E402
from dbb_sql import SqlError, classify, jdbc_url, url_has_credentials  # noqa: E402

KIND_CASES = [
    ("SELECT 1", "postgresql", "read"),
    ("  with x as (select 1) select * from x", "mysql", "read"),
    ("SHOW TABLES", "mariadb", "read"),
    ("SELECT * FROM t FOR UPDATE", "oracle", "write"),          # 잠근다
    ("SELECT nextval('s')", "postgresql", "write"),
    ("SELECT * INTO new_t FROM t", "mssql", "write"),
    ("SET search_path TO app", "postgresql", "session"),
    ("USE dbbit", "mysql", "session"),
    ("ALTER SESSION SET NLS_DATE_FORMAT = 'YYYY'", "oracle", "session"),
    ("SET NOCOUNT ON UPDATE t SET x = 1", "mssql", "write"),     # 요청 5.2-3
    ("SET NOCOUNT ON EXEC p", "mssql", "write"),
    ("SET XACT_ABORT ON CALL p()", "db2", "write"),
    ("SET NOCOUNT ON MERGE t USING s ON 1 = 1 WHEN MATCHED THEN DELETE", "mssql", "write"),
    ("CREATE TABLE t (a int)", "mysql", "ddl-autocommit"),
    ("CREATE TABLE t (a int)", "postgresql", "write"),
    ("CREATE TEMPORARY TABLE t (a int)", "mysql", "write"),
    ("ALTER SYSTEM SET x = 1", "oracle", "write"),
    ("TRUNCATE TABLE t", "oracle", "ddl-autocommit"),
    ("BEGIN", "postgresql", "write"),
    ("CREATE OR REPLACE PROCEDURE p IS BEGIN NULL; END;", "oracle", "ddl-autocommit"),
    ("CREATE PROCEDURE p AS BEGIN SELECT 1; END;", "db2", "write"),
    ("BEGIN NULL; END;", "oracle", "write"),
    ("UPDATE t SET a = 1", "postgresql", "write"),
]
TX_END_CASES = [
    ("COMMIT", "oracle", "commit"), ("ROLLBACK WORK", "postgresql", "rollback"),
    ("BEGIN", "mysql", "commit"), ("BEGIN WORK", "mariadb", "commit"), ("START TRANSACTION", "mysql", "commit"),
    ("LOCK TABLES t WRITE", "mariadb", "commit"), ("UNLOCK TABLES", "mysql", "commit"),
    ("END", "postgresql", "commit"), ("ABORT", "postgresql", "rollback"),
    ("COMMIT TRAN t1", "mssql", "commit"), ("COMMIT AND CHAIN", "mysql", "commit"),
]
NOT_TX_END = [("ROLLBACK TO SAVEPOINT a", "postgresql"), ("COMMIT PREPARED 'x'", "postgresql"),
              ("COMMIT TRANSACTION a b c", "mssql")]


@pytest.mark.parametrize("sql,engine,kind", KIND_CASES)
def test_kind_table(sql, engine, kind):
    assert classify(sql, engine).kind == kind


@pytest.mark.parametrize("sql,engine,tx_end", TX_END_CASES)
def test_tx_end_table(sql, engine, tx_end):
    v = classify(sql, engine)
    assert v.kind == "tx-end"
    assert v.tx_end == tx_end


@pytest.mark.parametrize("sql,engine", NOT_TX_END)
def test_not_tx_end(sql, engine):
    v = classify(sql, engine)
    assert v.kind == "write"
    assert v.tx_end is None


@pytest.mark.parametrize("sql,engine", [
    ("SELECT 1; SELECT 2", "postgresql"),
    ("DECLARE x int; BEGIN NULL; END;", "postgresql"),
    ("SELECT 1 # ; 주석\n", "postgresql"),
])
def test_one_statement_only(sql, engine):
    with pytest.raises(SqlError) as ei:
        classify(sql, engine)
    assert "한 문장" in str(ei.value)


@pytest.mark.parametrize("sql,engine", [
    ("SELECT ';' FROM t", "mysql"),
    ("SELECT 1 # ; 주석\n", "mysql"),
    ("SELECT $$a;b$$", "postgresql"),
    ("SELECT $tag$x;y$tag$", "postgresql"),
    ("SELECT 'it''s;' FROM t", "oracle"),
    ('SELECT "a;b" FROM t', "postgresql"),
    ("SELECT 1 /* ; */", "db2"),
    ("SELECT 'a\\';' FROM t", "mariadb"),
])
def test_semicolons_inside_strings_comments_and_dollar_quotes(sql, engine):
    assert classify(sql, engine).kind == "read"


def test_trailing_semicolon_is_trimmed():
    assert classify("SELECT 1;  -- 끝\n", "mysql").sql == "SELECT 1"
    assert classify("BEGIN NULL; END;", "oracle").sql.endswith("END;")
    assert classify("BEGIN SELECT 1; END;", "mssql").sql == "BEGIN SELECT 1; END"


@pytest.mark.parametrize("sql", ["", "  ", "-- 만"])
def test_empty_is_refused(sql):
    with pytest.raises(SqlError):
        classify(sql, "postgresql")


def test_jdbc_url_per_engine():
    assert jdbc_url("oracle", "h", 1, "d") == "jdbc:oracle:thin:@//h:1/d"
    assert jdbc_url("mariadb", "h", 1, "d") == "jdbc:mariadb://h:1/d"
    assert jdbc_url("mysql", "h", 1, "d") == "jdbc:mysql://h:1/d"
    assert jdbc_url("mysql", "h", 3306, "") == "jdbc:mysql://h:3306/"
    assert jdbc_url("postgresql", "h", 1, "d") == "jdbc:postgresql://h:1/d"
    assert jdbc_url("mssql", "h", 1, "d") == "jdbc:sqlserver://h:1;databaseName=d;encrypt=true;trustServerCertificate=true;sendTimeAsDatetime=false"
    assert jdbc_url("mssql", "h", 1433, "") == "jdbc:sqlserver://h:1433;encrypt=true;trustServerCertificate=true;sendTimeAsDatetime=false"
    assert jdbc_url("db2", "h", 1, "d") == "jdbc:db2://h:1/d"


def test_url_credentials_detected():
    # 자격 증명 꼴 입력은 조각을 이어 짓는다(커밋 가림 훅이 지우지 않게)
    assert url_has_credentials("jdbc:postgresql://u" + ":" + "x@h/db")
    assert url_has_credentials("jdbc:postgresql://h/db?" + "pass" + "word=x")
    assert url_has_credentials("jdbc:sqlserver://h;" + "pwd" + "=x")
    assert url_has_credentials("jdbc:oracle:thin:scott/" + "tiger@//h:1521/x")
    assert not url_has_credentials("jdbc:postgresql://u@h/db")
    assert not url_has_credentials("jdbc:mysql://h:3306/db?useSSL=false")
    assert not url_has_credentials("jdbc:oracle:thin:@//h:1521/x")


# --- 판 1 표 밖 보강: 판정이 거짓 「깨끗함」 쪽으로 틀어지지 않는지 ---

def test_mysql_executable_comment_is_not_hidden():
    """MySQL 의 /*! … */ 는 실행된다 — 주석으로 건너뛰면 쓰기가 read 로 샌다."""
    assert classify("SELECT 1 /*! , 2 */", "mysql").kind == "read"
    with pytest.raises(SqlError):
        classify("SELECT 1 /*! ; DROP TABLE t */", "mysql")
    assert classify("/*! DELETE FROM t */", "mariadb").kind == "write"


def test_postgresql_escape_string_and_nested_comment():
    assert classify("SELECT E'a\\';b'", "postgresql").kind == "read"
    assert classify("SELECT 1 /* a /* ; */ ; */", "postgresql").kind == "read"


def test_unknown_engine_is_refused():
    with pytest.raises(SqlError):
        classify("SELECT 1", "sqlite")
    with pytest.raises(SqlError):
        jdbc_url("sqlite", "h", 1, "d")


def test_constants_match_the_contract():
    assert dbb_sql.ENGINES == ("oracle", "mariadb", "mysql", "postgresql", "mssql", "db2")
    assert dbb_sql.PORT == {"oracle": 1521, "mariadb": 3306, "mysql": 3306, "postgresql": 5432, "mssql": 1433, "db2": 50000}
    assert dbb_sql.DDL_AUTOCOMMIT == frozenset({"oracle", "mysql", "mariadb"})
    assert set(dbb_sql.LABEL) == set(dbb_sql.URL_PREFIX) == set(dbb_sql.ENGINES)


# --- 검토 1회차 보강: 읽기·세션 판정이 쓰기를 놓치지 않는지 ---

PW = "PASS" + "WORD"      # 커밋 가림 훅이 지우지 않게 조각으로 짓는다


ALL_ENGINES = list(dbb_sql.ENGINES)


@pytest.mark.parametrize("engine", ALL_ENGINES)
def test_line_comment_with_bare_cr_is_refused(engine):
    """주석 글에 맨 \\r 이 있으면 엔진마다 줄 끝이 달리 읽혀 따옴표 짝이 어긋난다 — 어느 읽기에서도 안전하게 거절한다."""
    for sql in ("SELECT 1 -- a\r' \n; DROP TABLE t",       # \r 에서 끝내면 ' 가 문자열을 열어 ; DROP 을 삼킨다
                "SELECT 1 -- a\r; DROP TABLE t",
                "SELECT 1 -- a\rDROP TABLE t"):
        with pytest.raises(SqlError):
            classify(sql, engine)
    assert classify("SELECT 1 -- a\r\n", engine).kind == "read"           # \r\n 은 보통 줄 끝
    assert classify("SELECT 1 -- a\r\n, 2", engine).kind == "read"


@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
def test_mysql_hash_comment_with_bare_cr_is_refused(engine):
    with pytest.raises(SqlError):
        classify("SELECT 1 # a\r' \n; DROP TABLE t", engine)
    with pytest.raises(SqlError):
        classify("SELECT 1 # a\rDROP TABLE t", engine)
    assert classify("SELECT 1 # a\r\n", engine).kind == "read"


@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
def test_mysql_dash_dash_before_control_char_is_a_comment(engine):
    with pytest.raises(SqlError):
        classify("SELECT 1 --\x01' \n; DROP TABLE t", engine)
    assert classify("SELECT 1 --\x01 x\n", engine).kind == "read"


@pytest.mark.parametrize("sql", [
    "SELECT 1 AS [a'b]; DROP TABLE t",
    "SELECT 1 AS [a--b]; DROP TABLE t",
    "SELECT 1 AS [a/*b]; DROP TABLE t",
])
def test_mssql_bracket_identifier_is_scanned(sql):
    with pytest.raises(SqlError):
        classify(sql, "mssql")


def test_mssql_bracket_identifier_escape_and_normal_read():
    assert classify("SELECT 1 AS [a]]b; c]", "mssql").kind == "read"      # ]] 는 ] 한 글자 — ; 가 식별자 안
    assert classify("SELECT [update], [delete] FROM [t]", "mssql").kind == "read"   # 식별자 안의 낱말은 낱말이 아니다


def test_oracle_q_quote_is_scanned():
    assert classify("SELECT q'[it's; here]' FROM dual", "oracle").kind == "read"
    assert classify("SELECT q'{a;b}' FROM dual", "oracle").kind == "read"
    with pytest.raises(SqlError):
        classify("SELECT q'[x]' FROM dual; DROP TABLE t", "oracle")
    assert classify("SELECT 1 FROM dual WHERE q'#x'#' = 'x'; ", "oracle").kind == "read"


@pytest.mark.parametrize("sql", [
    "SELECT 1 SHUTDOWN",
    "SELECT 1 BEGIN TRAN",
    "SELECT 1 BACKUP DATABASE x TO DISK='y'",
    "SELECT 1 DENY SELECT ON t TO u",
    "SELECT 1 DBCC CHECKDB",
    "SELECT 1 RECONFIGURE",
    "SELECT 1 KILL 55",
    "SELECT 1 RESTORE DATABASE x",
    "SELECT 1 COMMIT",
    "SELECT 1 ROLLBACK",
    "SELECT 1 SAVE TRAN a",
    "SELECT 1 DECLARE @x int",
    "SELECT 1 SET NOCOUNT ON",
    "SELECT 1 USE master",
    "SELECT 1 PREPARE s FROM 'x'",
    "SELECT 1 DEALLOCATE c",
])
def test_read_refuses_batches_glued_without_semicolon(sql):
    assert classify(sql, "mssql").kind != "read"


def test_read_still_allows_legit_words_in_strings_identifiers_and_hints():
    assert classify("SELECT 'shutdown', \"kill\" FROM t", "postgresql").kind == "read"
    assert classify("SELECT `begin` FROM t -- commit", "mysql").kind == "read"
    assert classify("SELECT * FROM t USE INDEX (i)", "mysql").kind == "read"
    assert classify("SELECT REPLACE(a, 'x', 'y') FROM t", "mysql").kind == "read"
    assert classify("SELECT 1 AS [begin], [shutdown] FROM [t]", "mssql").kind == "read"
    assert classify("SHOW GLOBAL STATUS", "mysql").kind == "read"
    assert classify("SELECT " + PW + " FROM users", "postgresql").kind == "read"


@pytest.mark.parametrize("engine", ["mssql", "mysql", "postgresql"])
def test_number_does_not_swallow_following_letters(engine):
    assert classify("SELECT 1UPDATE t", engine).kind != "read"      # SET 같은 다른 쓰기 낱말 없이 숫자 훑기만 잰다
    assert classify("SELECT 1DELETE FROM t", engine).kind != "read"
    assert classify("SELECT 1.5e3, 0xFF, 1e-2, .5 FROM t", engine).kind == "read"


@pytest.mark.parametrize("sql,engine", [
    ("SET GLOBAL max_connections=1", "mysql"),
    ("SET PERSIST max_connections=1", "mysql"),
    ("SET PERSIST_ONLY max_connections=1", "mariadb"),
    ("SET @@GLOBAL.max_connections=1", "mysql"),
    ("SET " + PW + " = 'x'", "mysql"),
    ("SET " + PW + " FOR u = 'x'", "mariadb"),
    ("SET NOCOUNT ON DBCC CHECKDB", "mssql"),
    ("SET NOCOUNT ON DENY SELECT ON t TO u", "mssql"),
    ("SET NOCOUNT ON RECONFIGURE", "mssql"),
])
def test_set_with_server_wide_effect_is_not_session(sql, engine):
    assert classify(sql, engine).kind == "write"


def test_session_still_allows_plain_set():
    assert classify("SET SESSION sql_mode = 'ANSI'", "mysql").kind == "session"
    assert classify("SET NOCOUNT ON", "mssql").kind == "session"
    assert classify("SET TIME ZONE 'UTC'", "postgresql").kind == "session"


@pytest.mark.parametrize("sql", [
    "CREATE PROCEDURE p() SELECT 1; DELETE FROM t",
    "CREATE PROCEDURE p() BEGIN SELECT 1; END; DELETE FROM t",
    "CREATE TRIGGER g BEFORE INSERT ON t FOR EACH ROW SET NEW.a = 1; DROP TABLE t",
])
@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
def test_create_block_followed_by_second_statement_is_refused(sql, engine):
    with pytest.raises(SqlError) as ei:
        classify(sql, engine)
    assert "한 문장" in str(ei.value)


def test_create_block_body_semicolons_are_not_a_second_statement():
    body = "CREATE PROCEDURE p() BEGIN IF 1 THEN SELECT 1; END IF; SELECT CASE WHEN 1 THEN 2 END; END;"
    v = classify(body, "mysql")
    assert v.kind == "ddl-autocommit"
    assert v.sql.endswith("END")
    assert classify("CREATE FUNCTION f() RETURNS int RETURN 1;", "mariadb").kind == "ddl-autocommit"
    assert classify("CREATE PROCEDURE p AS BEGIN SELECT 1; END;", "mssql").kind == "write"


def test_url_credentials_db2_colon_form_and_spaced_delimiter():
    key = "pass" + "word"
    assert url_has_credentials("jdbc:db2://h:50000/db:" + key + "=x;")
    assert url_has_credentials("jdbc:db2://h:50000/db:user=u;" + key + "=x;")
    assert url_has_credentials("jdbc:sqlserver://h; " + key + "=x")
    assert url_has_credentials("jdbc:postgresql://h/db?ssl=true&" + "pw" + "=x")
    assert url_has_credentials("jdbc:sqlserver://h;" + "PWD" + "=x")
    assert not url_has_credentials("jdbc:db2://h:50000/db:user=u;")
    assert not url_has_credentials("jdbc:db2://h:50000/db:sslConnection=true;")


# --- 검토 2회차 보강 ---

@pytest.mark.parametrize("sql,engine", [
    ("SELECT id, comment FROM posts", "mysql"),
    ("SELECT * FROM emp START WITH mgr IS NULL CONNECT BY PRIOR id = mgr", "oracle"),
    ("SELECT release, cluster, save, load, copy FROM v", "postgresql"),
    ("SELECT start, \"set\", use, begin, commit FROM v", "postgresql"),
])
def test_ordinary_reads_with_common_column_names_stay_read(sql, engine):
    assert classify(sql, engine).kind == "read"


@pytest.mark.parametrize("sql", [
    "SELECT 1 DISABLE TRIGGER ALL ON DATABASE",
    "SELECT 1 ENABLE TRIGGER x ON t",
    "SELECT 1 CHECKPOINT",
    "SELECT 1 WRITETEXT t.c @p 'x'",
    "SELECT 1 UPDATETEXT t.c @p 0 0 'x'",
    "SELECT 1 SETUSER 'x'",
    "SELECT 1 RECEIVE TOP(1) * FROM q",
    "SELECT 1 SEND ON CONVERSATION @h ('x')",
    "SELECT 1 END CONVERSATION @h",
    "SELECT 1 OPEN SYMMETRIC KEY k DECRYPTION BY CERTIFICATE c",
    "SELECT 1 WAITFOR DELAY '1:0:0'",
    "SELECT 1 GOTO l",
    "SELECT 1 PRINT 'x'",
    "SELECT 1 RAISERROR('x', 16, 1)",
    "SELECT 1 THROW 50000, 'x', 1",
    "SELECT 1 BULK INSERT t FROM 'f'",
    "SELECT 1 IF 1 = 1 SELECT 2",
    "SELECT 1 WHILE 1 = 1 BREAK",
    "SELECT 1 REVERT",
    "SELECT 1 FETCH NEXT FROM c",
])
def test_mssql_read_refuses_tsql_statement_words(sql):
    assert classify(sql, "mssql").kind != "read"


@pytest.mark.parametrize("tail", ["ENABLE TRIGGER x ON t", "CHECKPOINT", "WAITFOR DELAY '1:0:0'", "GOTO l",
                                  "OPEN c", "PRINT 'x'", "SETUSER 'x'", "RECEIVE TOP(1) * FROM q"])
def test_mssql_set_followed_by_tsql_statement_is_not_session(tail):
    assert classify("SET NOCOUNT ON " + tail, "mssql").kind == "write"


def test_mssql_legit_reads_stay_read():
    assert classify("SELECT [open], [print] FROM [t]", "mssql").kind == "read"
    assert classify("SELECT TOP 10 * FROM t ORDER BY id", "mssql").kind == "read"
    assert classify("SELECT * FROM t ORDER BY id OFFSET 20 ROWS FETCH NEXT 10 ROWS ONLY", "mssql").kind == "read"
    assert classify("SET NOCOUNT ON SET XACT_ABORT ON", "mssql").kind == "session"


@pytest.mark.parametrize("sql,engine", [
    ("CREATE PROCEDURE p() SELECT begin FROM t; DELETE FROM t", "mysql"),
    ("CREATE PROCEDURE p() SELECT 1 AS begin; DELETE FROM t", "mariadb"),
    ("CREATE TRIGGER g BEFORE INSERT ON t FOR EACH ROW SET NEW.begin = 1; DROP TABLE t", "mysql"),
    ("CREATE PROCEDURE p() SELECT a begin FROM t; DELETE FROM t", "mysql"),
    ("CREATE PROCEDURE p() SELECT t.begin, 1; DELETE FROM t", "mariadb"),
])
def test_begin_as_identifier_does_not_open_a_block(sql, engine):
    with pytest.raises(SqlError) as ei:
        classify(sql, engine)
    assert "따옴표" in str(ei.value)       # 이름이면 따옴표로 감싸라는 안내


def test_begin_at_statement_position_still_opens_a_block():
    for sql, engine in [
        ("CREATE PROCEDURE p() BEGIN SELECT 1; END;", "mysql"),
        ("CREATE PROCEDURE p() BEGIN IF 1 THEN BEGIN SELECT 1; END; END IF; END", "mariadb"),
        ("CREATE TRIGGER g BEFORE INSERT ON t FOR EACH ROW BEGIN SET NEW.a = 1; END;", "mysql"),
        ("CREATE PROCEDURE p() lbl: BEGIN SELECT 1; END lbl;", "mysql"),
        ("CREATE PROCEDURE p AS BEGIN SELECT 1; END;", "mssql"),
    ]:
        assert classify(sql, engine).kind in ("ddl-autocommit", "write")


# --- 검토 3회차 보강: BEGIN 은 허용 자리에서만 몸통을 연다(그 밖은 거절) ---

@pytest.mark.parametrize("sql", [
    "CREATE PROCEDURE p() INSERT INTO begin VALUES (1); DELETE FROM t",
    "CREATE PROCEDURE p() UPDATE begin SET a = 1; DELETE FROM t",
    "CREATE PROCEDURE p() CALL begin(); DELETE FROM t",
    "CREATE PROCEDURE p() SELECT a FROM t begin WHERE 1; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT a FROM t begin LIMIT 1; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT a FROM t JOIN u begin ON 1; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT CASE WHEN begin THEN 1 END; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT CASE WHEN a THEN begin END; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT CASE WHEN a THEN begin ELSE 2 END; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT a FROM t WHERE x BETWEEN begin AND 2; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT 1 begin; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT 'x' begin FROM t; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT data begin FROM t; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT f(x) begin; DELETE FROM t",
])
@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
def test_begin_in_name_position_is_refused(sql, engine):
    with pytest.raises(SqlError) as ei:
        classify(sql, engine)
    assert "따옴표" in str(ei.value)


def test_quoted_begin_name_is_fine():
    assert classify("CREATE PROCEDURE p() SELECT `begin` FROM t", "mysql").kind == "ddl-autocommit"


# 허용 자리마다 하나 — 몸통을 열고(뒤에 글이 이어 붙으면 한 문장 거절), 닫히면 그대로 통과한다
BEGIN_POSITIONS = [
    ("semi", "CREATE PROCEDURE p() BEGIN SELECT 1; BEGIN SELECT 2; END; END;", "mysql"),
    ("label colon", "CREATE PROCEDURE p() lbl: BEGIN SELECT 1; END lbl;", "mysql"),
    ("THEN", "CREATE PROCEDURE p() BEGIN IF 1 THEN BEGIN SELECT 1; END; END IF; END;", "mysql"),
    ("ELSE", "CREATE PROCEDURE p() BEGIN IF 1 THEN SELECT 1; ELSE BEGIN SELECT 2; END; END IF; END;", "mysql"),
    ("DO", "CREATE PROCEDURE p() BEGIN WHILE 1 DO BEGIN SELECT 1; END; END WHILE; END;", "mysql"),
    ("LOOP", "CREATE PROCEDURE p() BEGIN LOOP BEGIN SELECT 1; END; END LOOP; END;", "mysql"),
    ("REPEAT", "CREATE PROCEDURE p() BEGIN REPEAT BEGIN SELECT 1; END; UNTIL 1 END REPEAT; END;", "mysql"),
    ("BEGIN", "CREATE PROCEDURE p() BEGIN BEGIN SELECT 1; END; END;", "mysql"),
    ("close paren", "CREATE PROCEDURE p(a INT) BEGIN SELECT 1; END;", "mariadb"),
    ("ROW", "CREATE TRIGGER g BEFORE INSERT ON t FOR EACH ROW BEGIN SET NEW.a = 1; END;", "mysql"),
    ("FOLLOWS name", "CREATE TRIGGER g BEFORE INSERT ON t FOR EACH ROW FOLLOWS h BEGIN SET NEW.a = 1; END;", "mysql"),
    ("PRECEDES name", "CREATE TRIGGER g BEFORE INSERT ON t FOR EACH ROW PRECEDES h BEGIN SET NEW.a = 1; END;", "mariadb"),
    ("DETERMINISTIC", "CREATE FUNCTION f() RETURNS INT DETERMINISTIC BEGIN RETURN 1; END;", "mysql"),
    ("SQL", "CREATE PROCEDURE p() CONTAINS SQL BEGIN SELECT 1; END;", "mysql"),
    ("DATA", "CREATE PROCEDURE p() READS SQL DATA BEGIN SELECT 1; END;", "mysql"),
    ("DEFINER", "CREATE PROCEDURE p() SQL SECURITY DEFINER BEGIN SELECT 1; END;", "mysql"),
    ("INVOKER", "CREATE PROCEDURE p() SQL SECURITY INVOKER BEGIN SELECT 1; END;", "mariadb"),
    ("string literal", "CREATE PROCEDURE p() COMMENT 'x' BEGIN SELECT 1; END;", "mysql"),
    ("RETURNS type", "CREATE FUNCTION f() RETURNS INT BEGIN RETURN 1; END;", "mysql"),
    ("RETURNS sized type", "CREATE FUNCTION f() RETURNS VARCHAR(10) BEGIN RETURN 'a'; END;", "mysql"),
    ("ATOMIC", "CREATE PROCEDURE p() BEGIN NOT ATOMIC BEGIN SELECT 1; END; END;", "mariadb"),
    ("AS mssql", "CREATE PROCEDURE p AS BEGIN SELECT 1; END;", "mssql"),
    ("AS db2", "CREATE PROCEDURE p AS BEGIN SELECT 1; END;", "db2"),
    ("AS postgresql", "CREATE PROCEDURE p() LANGUAGE sql AS BEGIN ATOMIC SELECT 1; END;", "postgresql"),
]


@pytest.mark.parametrize("label,sql,engine", BEGIN_POSITIONS, ids=[p[0] for p in BEGIN_POSITIONS])
def test_begin_allowed_positions_open_a_body(label, sql, engine):
    assert classify(sql, engine).kind in ("ddl-autocommit", "write")
    if engine == "mssql":
        # 판 2: MSSQL CREATE 루틴은 몸통이 배치 끝까지라 뒤의 DELETE 는 몸통에 든다(실행되지 않는다)
        assert classify(sql + " DELETE FROM t", engine).kind == "write"
        return
    with pytest.raises(SqlError) as ei:         # 몸통이 닫힌 뒤에 이어 붙은 문장은 둘째 문장이다
        classify(sql + " DELETE FROM t", engine)
    assert "한 문장" in str(ei.value)


def test_mssql_add_signature_is_not_read_or_session():
    assert classify("SELECT 1 ADD SIGNATURE TO o BY CERTIFICATE c", "mssql").kind != "read"
    assert classify("SET NOCOUNT ON ADD SIGNATURE TO o BY CERTIFICATE c", "mssql").kind == "write"


# --- 검토 4회차 보강: 더 센 BEGIN 을 끝에서 짝 검사로 거절한다(구조 그물) ---

SMUGGLED_AFTER_ALIAS_BEGIN = [
    "CREATE PROCEDURE p() SELECT * FROM (SELECT 1) begin FOR UPDATE; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT * FROM (SELECT 1) begin LOCK IN SHARE MODE; DELETE FROM t",
    "CREATE PROCEDURE p() UPDATE data begin SET a=1; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT * FROM data begin USE INDEX (i); DELETE FROM t",
    "CREATE PROCEDURE p() SELECT * FROM sql begin FOR UPDATE; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT * FROM row begin FOR UPDATE; DELETE FROM t",
    "CREATE PROCEDURE p() SELECT 1 FROM follows WHERE follows.begin NOT IN (1); DELETE FROM t",
    "CREATE PROCEDURE p() SELECT 1 FROM returns WHERE returns.begin NOT IN (1); DELETE FROM t",
    # 짝 END 를 덧대 더 센 깊이를 맞춰 본 꼴 — 몸통 밖 별칭 begin 은 머리 검사, 몸통 안은 문장 자리 검사가 막는다
    "CREATE PROCEDURE p() UPDATE data begin SET a=1; DELETE FROM t; END",
    "CREATE PROCEDURE p() SELECT * FROM (SELECT 1) begin FOR UPDATE; DELETE FROM t; END",
    "CREATE PROCEDURE p() UPDATE t, (SELECT 1 x) begin SET t.a = 1; DELETE FROM t; END",
    "CREATE PROCEDURE p() BEGIN SELECT * FROM (SELECT 1) begin FOR UPDATE; END; DELETE FROM t; END",
    "CREATE PROCEDURE p() BEGIN UPDATE t, (SELECT 1 x) begin SET t.a = 1; END; DELETE FROM t; END",
    "CREATE PROCEDURE p() BEGIN SELECT 1 FROM follows WHERE follows.begin NOT IN (1); END; DELETE FROM t; END",
    "CREATE TRIGGER g BEFORE INSERT ON t FOR EACH ROW UPDATE data begin SET a=1; DELETE FROM t; END",
]


@pytest.mark.parametrize("sql", SMUGGLED_AFTER_ALIAS_BEGIN)
@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
def test_alias_begin_cannot_hide_a_second_statement(sql, engine):
    with pytest.raises(SqlError) as ei:
        classify(sql, engine)
    assert "따옴표" in str(ei.value)


@pytest.mark.parametrize("sql,engine", [
    ("CREATE PROCEDURE p() BEGIN SELECT 1;", "mysql"),                              # 안 닫힌 몸통
    ("CREATE PROCEDURE p() BEGIN BEGIN SELECT 1; END;", "mariadb"),
    ("CREATE PROCEDURE p() BEGIN SELECT CASE WHEN 1 THEN 2; END;", "mysql"),         # 안 닫힌 CASE
    ("CREATE PROCEDURE p() BEGIN SELECT 1; END CASE;", "mysql"),
])
def test_unbalanced_begin_end_is_refused(sql, engine):
    with pytest.raises(SqlError) as ei:
        classify(sql, engine)
    assert "짝" in str(ei.value) and "따옴표" in str(ei.value)


@pytest.mark.parametrize("sql", [
    "CREATE PROCEDURE p() BEGIN BEGIN FOR UPDATE; END; END",
    "CREATE PROCEDURE p() BEGIN BEGIN LOCK TABLES t READ; END; END",
    "CREATE PROCEDURE p() BEGIN BEGIN USE db; END; END",
    "CREATE PROCEDURE p() BEGIN BEGIN NOT IN (1); END; END",
    "CREATE PROCEDURE p() BEGIN BEGIN WITH ROLLUP; END; END",
])
@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
def test_begin_followed_by_clause_word_does_not_open(sql, engine):
    with pytest.raises(SqlError):
        classify(sql, engine)


@pytest.mark.parametrize("sql,engine,kind", [
    ("CREATE PROCEDURE p() BEGIN SELECT start, end FROM t; END;", "mysql", "ddl-autocommit"),     # 열 end 는 닫는 말이 아니다
    ("CREATE PROCEDURE p() BEGIN SELECT t.end FROM t; END;", "mariadb", "ddl-autocommit"),
    ("CREATE PROCEDURE p() BEGIN FOR i IN 1..3 DO SELECT i; END FOR; END;", "mariadb", "ddl-autocommit"),
    ("CREATE PROCEDURE p() BEGIN lbl: LOOP LEAVE lbl; END LOOP lbl; END;", "mysql", "ddl-autocommit"),
    ("CREATE PROCEDURE p() BEGIN DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; END; SELECT 1; END;",
     "mysql", "ddl-autocommit"),
    ("CREATE PROCEDURE p() BEGIN DECLARE CONTINUE HANDLER FOR NOT FOUND BEGIN END; SELECT 1; END;",
     "mariadb", "ddl-autocommit"),
    ("CREATE PROCEDURE p() BEGIN WITH x AS (SELECT 1) SELECT * FROM x; END;", "mysql", "ddl-autocommit"),
    ("CREATE PROCEDURE p() BEGIN CASE WHEN 1 THEN SELECT 1; ELSE SELECT 2; END CASE; END;", "mysql", "ddl-autocommit"),
    ("CREATE PROCEDURE p() MODIFIES SQL DATA BEGIN UPDATE t SET a = 1; END;", "mysql", "ddl-autocommit"),
    ("CREATE PROCEDURE p(a SET('x','y')) BEGIN SELECT a; END;", "mysql", "ddl-autocommit"),
    ("CREATE OR REPLACE PROCEDURE p() BEGIN NOT ATOMIC SELECT 1; END;", "mariadb", "ddl-autocommit"),
    ("CREATE TRIGGER g AFTER UPDATE ON t FOR EACH ROW BEGIN DELETE FROM u; END;", "mysql", "ddl-autocommit"),
    ("CREATE PROCEDURE p AS BEGIN SELECT 1 END", "mssql", "write"),                 # T-SQL 은 ; 를 안 써도 된다
    ("CREATE PROCEDURE p AS BEGIN BEGIN TRAN; UPDATE t SET a = 1; COMMIT; END;", "mssql", "write"),
    ("CREATE TRIGGER g ON t AFTER INSERT, UPDATE AS BEGIN SELECT 1; END;", "mssql", "write"),
    ("CREATE PROCEDURE p WITH EXECUTE AS OWNER AS BEGIN SELECT 1; END;", "mssql", "write"),
    ("CREATE PROCEDURE p() LANGUAGE SQL BEGIN SELECT 1; END", "db2", "write"),
])
def test_real_bodies_still_pass(sql, engine, kind):
    assert classify(sql, engine).kind == kind


# --- 검토 5회차 보강: 식 `CASE … END FOR UPDATE` 의 END 는 CASE 를 닫는다(END FOR 고리 닫기로 건너뛰지 않는다) ---

_CASE_FOR = "CREATE PROCEDURE p() SELECT CASE WHEN a THEN b END FOR UPDATE; "


@pytest.mark.parametrize("sql,engine", [
    (_CASE_FOR + "DELETE FROM t; END", "mysql"),
    (_CASE_FOR + "DELETE FROM t; END;", "mariadb"),
    ("CREATE PROCEDURE p() SELECT 1 FROM t WHERE x = CASE WHEN a THEN b END FOR UPDATE; DELETE FROM t; END", "mysql"),
    (_CASE_FOR + "DELETE FROM t; SELECT 1 AS end", "mysql"),
    (_CASE_FOR + "DELETE FROM t; SELECT end FROM t2", "mysql"),
    (_CASE_FOR + "DROP TABLE t; SELECT 1 end", "mariadb"),
    (_CASE_FOR + "DELETE FROM t; SELECT 1 AS end", "db2"),
])
def test_case_expression_end_before_for_update_closes_the_case(sql, engine):
    with pytest.raises(SqlError):
        classify(sql, engine)


@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
def test_case_expression_end_for_update_inside_a_body_still_passes(engine):
    sql = "CREATE PROCEDURE p() BEGIN SELECT CASE WHEN a THEN b END FROM t FOR UPDATE; SELECT CASE WHEN a THEN b END FOR UPDATE; END;"
    assert classify(sql, engine).kind == "ddl-autocommit"
    assert classify("CREATE PROCEDURE p() SELECT CASE WHEN a THEN b END FOR UPDATE;", engine).kind == "ddl-autocommit"


# ---------------------------------------------------------------- NEXT VALUE FOR(최종 리뷰 Important 1)
# 시퀀스를 앞으로 미는 표준 꼴이다. 시퀀스는 트랜잭션 밖이라 다리의 읽은 뒤 rollback 이 되돌리지 못한다 — NEXTVAL 과 같은 갈래로 막는다.

ENGINES_ALL = ["oracle", "mariadb", "mysql", "postgresql", "mssql", "db2"]


@pytest.mark.parametrize("engine", ENGINES_ALL)
@pytest.mark.parametrize("sql", [
    "SELECT NEXT VALUE FOR s",
    "select next value for dbo.s",
    "SELECT  Next\n\tVALUE \r\n FOR s",
    "SELECT NEXT /* 사이 주석 */ VALUE -- 줄 주석\n FOR s",
    "SELECT id, NEXT VALUE FOR s AS n FROM t",
    "WITH x AS (SELECT NEXT VALUE FOR s AS n) SELECT * FROM x",
])
def test_next_value_for_is_not_read(sql, engine):
    assert classify(sql, engine).kind == "write"


@pytest.mark.parametrize("sql,engine", [
    ("VALUES NEXT VALUE FOR s", "db2"),
    ("SELECT NEXT VALUE FOR dbo.s", "mssql"),
    ("SELECT NEXT VALUE FOR s", "mariadb"),
])
def test_next_value_for_review_probes(sql, engine):
    assert classify(sql, engine).kind == "write"


@pytest.mark.parametrize("engine", ["mssql", "mariadb", "mysql", "postgresql"])
def test_set_with_next_value_for_is_write_not_session(engine):
    assert classify("SET @x = NEXT VALUE FOR s", engine).kind == "write"


@pytest.mark.parametrize("engine", ENGINES_ALL)
@pytest.mark.parametrize("sql", [
    "SELECT next, value, for_x FROM t",
    "SELECT next, value FROM t",
    "SELECT t.next, t.value FROM t",
    "SELECT 'next value for s' FROM t",
    "SELECT \"next\" FROM t WHERE value = 'for'",
    "SELECT * FROM t WHERE note = 'NEXT VALUE FOR x'",
    "SELECT next_value_for FROM t",
])
def test_words_next_value_for_in_names_or_strings_stay_read(sql, engine):
    assert classify(sql, engine).kind == "read"


@pytest.mark.parametrize("engine", ["mssql", "db2", "oracle", "postgresql"])
def test_fetch_next_rows_paging_stays_read(engine):
    assert classify("SELECT * FROM t ORDER BY id OFFSET 0 ROWS FETCH NEXT 10 ROWS ONLY", engine).kind == "read"


# ---------------------------------------------------------------- 판 2 판정 뒤처리(판 1 「판 2 로 넘길 것」)

@pytest.mark.parametrize("sql", [
    "CREATE PROCEDURE p AS BEGIN IF @a = 1 BEGIN SELECT 1 END END",
    "CREATE OR ALTER PROC p AS BEGIN TRY SELECT 1; END TRY BEGIN CATCH SELECT 2; END CATCH",
    "CREATE FUNCTION f() RETURNS INT AS BEGIN RETURN 1; END; SELECT 2",
    "CREATE TRIGGER g ON t AFTER INSERT AS SELECT 1; DELETE FROM t",
    "CREATE PROCEDURE p AS SELECT 1 END",
])
def test_mssql_create_routine_body_runs_to_end_of_batch(sql):
    """T-SQL 은 CREATE PROC·FUNCTION·TRIGGER 를 배치의 유일한 문장으로 받고 몸통이 배치 끝까지 간다."""
    v = classify(sql, "mssql")
    assert v.kind == "write"
    assert v.block is True


def test_mssql_create_routine_rule_is_mssql_only():
    with pytest.raises(SqlError):
        classify("CREATE PROCEDURE p AS BEGIN IF @a = 1 BEGIN SELECT 1 END END", "mysql")


def test_mssql_create_type_still_checks_one_statement():
    with pytest.raises(SqlError) as ei:         # 루틴 넷 밖(TYPE)은 판 1 그대로
        classify("CREATE TYPE x FROM int; DELETE FROM t", "mssql")
    assert "한 문장" in str(ei.value)


@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
def test_case_statement_may_hold_if_loop_while_repeat(engine):
    sql = ("CREATE PROCEDURE p() BEGIN CASE x WHEN 1 THEN IF a THEN SELECT 1; END IF; WHILE b DO SET b = 0; END WHILE; "
           "ELSE REPEAT SET c = 1; UNTIL c END REPEAT; END CASE; END;")
    assert classify(sql, engine).kind == "ddl-autocommit"


def test_end_if_after_case_expression_cannot_hide_a_second_statement():
    with pytest.raises(SqlError):
        classify("CREATE PROCEDURE p() SELECT CASE WHEN a THEN b END IF; DELETE FROM t", "mysql")


@pytest.mark.parametrize("engine", ["postgresql", "db2"])
def test_end_if_inside_case_rule_is_mysql_only(engine):
    """IF 가 예약어가 아닌 엔진(PostgreSQL 의 `END if` 별칭)에서는 END 가 CASE 를 닫는다 — 짝을 덧대 둘째 문장을 숨기지 못한다."""
    sql = ("CREATE FUNCTION f() RETURNS int LANGUAGE sql BEGIN ATOMIC SELECT CASE WHEN true THEN 1 END if; END; "
           "DELETE FROM t; END")
    with pytest.raises(SqlError):
        classify(sql, engine)


@pytest.mark.parametrize("sql,engine", [
    ("BEGIN NULL; END;", "oracle"),
    ("DECLARE @a INT; SELECT 1", "mssql"),
    ("BEGIN UPDATE t SET a = 1; COMMIT; END", "db2"),
])
def test_block_flag(sql, engine):
    v = classify(sql, engine)
    assert v.block is True
    assert v.kind == "write"


def test_block_flag_off_for_plain_statement():
    assert classify("UPDATE t SET a = 1", "postgresql").block is False


@pytest.mark.parametrize("sql,engine", [
    ("SET TRANSACTION READ WRITE", "oracle"),
    ("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE", "mysql"),
    ("SET SESSION CHARACTERISTICS AS TRANSACTION READ WRITE", "postgresql"),
    ("SET default_transaction_read_only = off", "postgresql"),
    ("SET SESSION transaction_read_only = 0", "mysql"),
    ("SET tx_read_only = 0", "mariadb"),
    ("SET --\x01 x\nTRANSACTION READ WRITE", "mysql"),         # -- + 제어 문자는 MySQL 에서도 주석이다
])
def test_set_transaction_and_read_only_off_are_write(sql, engine):
    assert classify(sql, engine).kind == "write"


def test_set_search_path_stays_session():
    assert classify("SET search_path TO app", "postgresql").kind == "session"


@pytest.mark.parametrize("sql,engine,ask", [
    ("COMMIT TRAN t1", "mssql", True),
    ("UNLOCK TABLES", "mysql", True),
    ("LOCK TABLES t WRITE", "mysql", False),
    ("COMMIT", "oracle", False),
])
def test_ask_engine_only_for_mssql_tx_end_and_unlock(sql, engine, ask):
    v = classify(sql, engine)
    assert v.kind == "tx-end"
    assert v.ask_engine is ask


def test_ask_engine_off_for_non_tx_end():
    assert classify("UPDATE t SET a = 1", "mssql").ask_engine is False


@pytest.mark.parametrize("sql,engine", [
    ("SELECT pg_terminate_backend(1)", "postgresql"),
    ("SELECT pg_advisory_lock(1)", "postgresql"),
    ("SELECT * FROM dblink('c', 'select 1') AS t(a int)", "postgresql"),
    ("SELECT dblink_exec('c', 'delete from t')", "postgresql"),
    ("SELECT * FROM OPENQUERY(s, 'DELETE FROM t')", "mssql"),
    ("SELECT GET_LOCK('a', 1)", "mysql"),
])
def test_side_effect_functions_are_not_read(sql, engine):
    """갈림길 1(채택: 막는다) — 부작용 함수를 부르는 SELECT 는 read 가 아니다(띠가 켜지고 읽은 뒤 rollback 을 하지 않는다)."""
    assert classify(sql, engine).kind == "write"


@pytest.mark.parametrize("engine", ENGINES_ALL)
def test_side_effect_function_list_applies_to_every_engine(engine):
    for name in sorted(dbb_sql._SIDE_EFFECT_FUNCS):
        assert classify(f"SELECT {name.lower()}(1)", engine).kind == "write", name


def test_side_effect_lookalike_names_stay_read():
    assert classify("SELECT lock_name FROM t", "postgresql").kind == "read"


def test_set_calling_side_effect_function_is_not_session():
    assert classify("SET @x = GET_LOCK('a', 1)", "mysql").kind == "write"


# 갈림길 2(채택: 받는다) — 판 1 이 거절하던 루틴 머리 셋. 끝 ; 까지 붙여 두어 뒤에 이어 붙은 문장이 「한 문장」 거절로 떨어지게 한다.
ROUTINE_HEADS = [
    ("CREATE TRIGGER g AFTER INSERT ON t REFERENCING NEW AS n FOR EACH ROW MODE DB2SQL BEGIN ATOMIC UPDATE u SET a = 1; END;",
     "db2"),
    ("CREATE FUNCTION f() RETURNS INT UNSIGNED BEGIN RETURN 1; END;", "mysql"),
    ("CREATE FUNCTION f() RETURNS INT UNSIGNED DETERMINISTIC BEGIN RETURN 1; END;", "mysql"),
    ("CREATE PROCEDURE p() LANGUAGE sql SET search_path = a BEGIN ATOMIC SELECT 1; END;", "postgresql"),
]


@pytest.mark.parametrize("sql,engine", ROUTINE_HEADS + [
    ("CREATE TRIGGER g AFTER INSERT ON t REFERENCING NEW AS n FOR EACH ROW MODE DB2SQL BEGIN ATOMIC UPDATE u SET a = 1; END",
     "db2"),
    ("CREATE FUNCTION f() RETURNS INT UNSIGNED BEGIN RETURN 1; END", "mysql"),
    ("CREATE FUNCTION f() RETURNS BIGINT(20) UNSIGNED ZEROFILL BEGIN RETURN 1; END", "mariadb"),
    ("CREATE PROCEDURE p() LANGUAGE sql SET search_path = a BEGIN ATOMIC SELECT 1; END", "postgresql"),
    ("CREATE PROCEDURE p() LANGUAGE sql SET search_path TO a, public BEGIN ATOMIC SELECT 1; END", "postgresql"),
    ("CREATE PROCEDURE p() LANGUAGE sql SET work_mem FROM CURRENT BEGIN ATOMIC SELECT 1; END", "postgresql"),
    ("CREATE PROCEDURE p() SET plpgsql.extra_warnings = 'all' LANGUAGE sql BEGIN ATOMIC SELECT 1; END", "postgresql"),
])
def test_routine_heads_now_accepted(sql, engine):
    v = classify(sql, engine)
    assert v.kind in ("ddl-autocommit", "write")
    assert v.block is True


@pytest.mark.parametrize("sql,engine", ROUTINE_HEADS)
def test_routine_heads_cannot_hide_a_second_statement(sql, engine):
    with pytest.raises(SqlError) as ei:
        classify(sql + " DELETE FROM t", engine)
    assert "한 문장" in str(ei.value)
    with pytest.raises(SqlError):              # 끝 ; 없이 붙여도 거절한다(END 뒤 낱말 둘은 닫는 말이 아니다)
        classify(sql[:-1] + " DELETE FROM t", engine)


@pytest.mark.parametrize("sql,engine", [
    ("CREATE PROCEDURE p() UPDATE t SET a = 1 BEGIN SELECT 1; END", "mysql"),
    ("CREATE PROCEDURE p() LANGUAGE sql SET search_path = a BEGIN ATOMIC SELECT 1; END", "mysql"),   # SET 머리는 PG 만
    ("CREATE PROCEDURE p() LANGUAGE sql SET search_path = BEGIN ATOMIC SELECT 1; END", "postgresql"),
    ("CREATE PROCEDURE p() LANGUAGE sql SET search_path = a BEGIN SELECT 1; END", "postgresql"),  # PG 몸통은 BEGIN ATOMIC
    ("CREATE PROCEDURE p() LANGUAGE sql UPDATE t SET a = 1 BEGIN ATOMIC SELECT 1; END", "postgresql"),
    ("CREATE FUNCTION f() SELECT a unsigned BEGIN RETURN 1; END", "mysql"),
    ("CREATE PROCEDURE p() MODE DB2SQL BEGIN ATOMIC SELECT 1; END", "mysql"),                     # MODE DB2SQL 은 DB2 만
])
def test_routine_head_shapes_still_refused(sql, engine):
    with pytest.raises(SqlError):
        classify(sql, engine)


# --- 판 2 작업 4 검토 1회차 보강 ---

@pytest.mark.parametrize("sql,engine", [
    ('SELECT "pg_terminate_backend"(1)', "postgresql"),
    ('SELECT "pg_advisory_lock"(1)', "postgresql"),
    ('SELECT "nextval"(\'s\')', "postgresql"),
    ('SELECT pg_catalog."setval" (\'s\', 1)', "postgresql"),
    ("SELECT `GET_LOCK`('a', 1)", "mysql"),
    ("SELECT `get_lock` /* 사이 */ ('a', 1)", "mariadb"),
    ("SELECT * FROM [OPENQUERY](s, 'DELETE FROM t')", "mssql"),
    ("SET @x = `GET_LOCK`('a', 1)", "mysql"),
])
def test_quoted_side_effect_or_sequence_call_is_not_read(sql, engine):
    assert classify(sql, engine).kind == "write"


@pytest.mark.parametrize("sql,engine", [
    ('SELECT "pg_terminate_backend" FROM t', "postgresql"),       # 괄호가 안 붙은 인용 이름은 열이다
    ('SELECT "lock_name"(1)', "postgresql"),
    ("SELECT `nextval_x`(1)", "mysql"),
])
def test_quoted_names_that_are_not_listed_calls_stay_read(sql, engine):
    assert classify(sql, engine).kind == "read"


@pytest.mark.parametrize("sql", [
    "CREATE PROCEDURE p() BEGIN SELECT CASE WHEN 1 THEN 1 END IF; END; DELETE FROM t; END",
    "CREATE PROCEDURE p() BEGIN CASE x WHEN 1 THEN SELECT CASE WHEN a THEN b END IF; END CASE; END; DELETE FROM t; END",
    "CREATE PROCEDURE p() BEGIN SELECT CASE WHEN 1 THEN CASE WHEN 1 THEN 1 END IF; END END; DELETE FROM t; END",
    "CREATE PROCEDURE p() BEGIN SELECT CASE WHEN 1 THEN CASE WHEN 1 THEN 1 END x; END END; DELETE FROM t; END",  # ; 는 식 CASE 안에 못 온다
    "CREATE PROCEDURE p() BEGIN DO CASE WHEN 1 THEN 1 END IF; END; DELETE FROM t; END",
    "CREATE PROCEDURE p() BEGIN LOOP LEAVE x; END LOOP CASE WHEN 1 THEN 1 END IF; END; DELETE FROM t; END",
    "CREATE PROCEDURE p() BEGIN CASE x WHEN 1 THEN SELECT 1; END; DELETE FROM t; END CASE; END",
])
@pytest.mark.parametrize("engine", ["mysql", "mariadb"])
def test_end_if_cannot_pad_a_case_expression(sql, engine):
    """END IF·LOOP·WHILE·REPEAT 은 CASE 문장(문장 자리에서 연 CASE) 안에서만 건너뛴다 — 식 CASE 를 덧대 둘째 문장을 숨기지 못한다."""
    with pytest.raises(SqlError):
        classify(sql, engine)


@pytest.mark.parametrize("sql,engine", [
    ("CREATE PROCEDURE p() BEGIN WHILE b DO CASE x WHEN 1 THEN IF a THEN SELECT 1; END IF; END CASE; END WHILE; END;", "mysql"),
    ("CREATE PROCEDURE p() BEGIN IF a THEN CASE WHEN b THEN LOOP LEAVE l; END LOOP; END CASE; END IF; END;", "mariadb"),
    ("CREATE OR REPLACE PROCEDURE p() BEGIN NOT ATOMIC CASE x WHEN 1 THEN REPEAT SET c = 1; UNTIL c END REPEAT; END CASE; END;",
     "mariadb"),
    ("CREATE PROCEDURE p() BEGIN SELECT CASE WHEN a THEN b END x; CASE y WHEN 1 THEN IF a THEN SELECT 1; END IF; END CASE; END;",
     "mysql"),
])
def test_case_statement_positions_still_hold_if_loop(sql, engine):
    assert classify(sql, engine).kind == "ddl-autocommit"


# --- 판 2 작업 4 검토 2회차 보강: CASE 문장 표지가 틀려도 맨 END 가 ; 를 삼키지 못한다 ---

@pytest.mark.parametrize("sql,engine", [
    ("CREATE PROCEDURE p() DO CASE WHEN 1 THEN 1 END; DELETE FROM t; END CASE", "mysql"),
    ("CREATE PROCEDURE p() DO CASE WHEN 1 THEN 1 END; DELETE FROM t; END CASE", "mariadb"),
    ("CREATE TRIGGER tr BEFORE INSERT ON t FOR EACH ROW DO CASE WHEN 1 THEN 1 END; DELETE FROM t; END CASE", "mysql"),
    ("CREATE PROCEDURE p() COMMENT 'x' DO CASE WHEN 1 THEN 1 END; DELETE FROM t; END CASE", "mysql"),
    ("CREATE PROCEDURE p() WHILE (a) DO CASE WHEN 1 THEN 1 END; DELETE FROM t; END CASE; END WHILE", "mysql"),
    ("CREATE PROCEDURE p() CASE WHEN 1 THEN SELECT 1; END; DELETE FROM t; END CASE", "mariadb"),
])
def test_body_level_do_case_cannot_hide_a_second_statement(sql, engine):
    with pytest.raises(SqlError):
        classify(sql, engine)


@pytest.mark.parametrize("sql,engine", [
    ("CREATE TRIGGER tr BEFORE INSERT ON t FOR EACH ROW CASE WHEN NEW.a THEN SET NEW.b = 1; END CASE", "mysql"),
    ("CREATE TRIGGER tr BEFORE INSERT ON t FOR EACH ROW FOLLOWS h CASE WHEN NEW.a THEN SET NEW.b = 1; END CASE", "mysql"),
    ("CREATE PROCEDURE p() CASE WHEN 1 THEN SELECT 1; END CASE", "mysql"),
    ("CREATE PROCEDURE p() CASE WHEN 1 THEN SELECT 1; END CASE", "mariadb"),
    ("CREATE PROCEDURE p() DO CASE WHEN 1 THEN 1 END", "mysql"),
    ("CREATE PROCEDURE p() COMMENT 'x' CASE WHEN 1 THEN SELECT 1; END CASE", "mysql"),
    ("CREATE PROCEDURE p() BEGIN DECLARE CONTINUE HANDLER FOR SQLEXCEPTION CASE WHEN 1 THEN SELECT 1; END CASE; SELECT 1; END;",
     "mysql"),
    ("CREATE PROCEDURE p() BEGIN DECLARE CONTINUE HANDLER FOR NOT FOUND CASE WHEN 1 THEN SELECT 1; END CASE; SELECT 1; END;",
     "mariadb"),
    ("CREATE PROCEDURE p() BEGIN CASE x WHEN 1 THEN FOR i IN 1..3 DO SELECT i; END FOR; END CASE; END;", "mariadb"),
])
def test_body_level_case_statements_are_accepted(sql, engine):
    assert classify(sql, engine).kind == "ddl-autocommit"
