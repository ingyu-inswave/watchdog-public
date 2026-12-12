"""DB 작업대 문장 판정과 JDBC URL(이슈 #20183 설계 5.3).

다리를 부르기 전에 문장을 `read`·`session`·`tx-end`·`ddl-autocommit`·`write` 로 가른다.
애매하면 `write` 다 — 거짓 「깨끗함」이 거짓 「반영 대기」보다 위험하다. 순수 함수라 JVM·디스크·네트워크를 건드리지 않는다.
"""
import dataclasses
import re

ENGINES = ("oracle", "mariadb", "mysql", "postgresql", "mssql", "db2")
LABEL = {"oracle": "Oracle", "mariadb": "MariaDB", "mysql": "MySQL", "postgresql": "PostgreSQL",
         "mssql": "MSSQL", "db2": "DB2"}
PORT = {"oracle": 1521, "mariadb": 3306, "mysql": 3306, "postgresql": 5432, "mssql": 1433, "db2": 50000}
URL_PREFIX = {"oracle": "jdbc:oracle:", "mariadb": "jdbc:mariadb:", "mysql": "jdbc:mysql:",
              "postgresql": "jdbc:postgresql:", "mssql": "jdbc:sqlserver:", "db2": "jdbc:db2:"}
DDL_AUTOCOMMIT = frozenset({"oracle", "mysql", "mariadb"})
CRED_KEYS = ("password", "passwd", "pwd", "pw")

_MYSQLISH = ("mysql", "mariadb")


class SqlError(ValueError):
    """글이 그대로 400 응답의 error 다."""


@dataclasses.dataclass(frozen=True)
class Verdict:
    sql: str                         # 다듬은 문장(끝 최상위 ; 뗌 — Oracle 블록만 그대로)
    kind: str                        # "read" | "session" | "tx-end" | "ddl-autocommit" | "write"
    tx_end: str | None = None        # kind == "tx-end" 일 때 "commit" | "rollback"
    block: bool = False              # BEGIN·DECLARE 익명 블록·CREATE 루틴 — 몸통 안 COMMIT 을 판정이 못 본다
    ask_engine: bool = False         # tx-end 뒤 다리가 엔진에 묻는다(MSSQL 중첩 COMMIT TRAN·UNLOCK TABLES 는 판정만으로 모른다)


# ---------------------------------------------------------------- 훑기

_DOLLAR_RE = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*)?\$")
_WORD_START = re.compile(r"[A-Za-z_]")
_WORD_CHARS = {True: re.compile(r"[A-Za-z0-9_$]*"), False: re.compile(r"[A-Za-z0-9_$#]*")}
_NUMBER_RE = re.compile(r"0[xX][0-9A-Fa-f]+|[0-9]+(?:\.[0-9]*)?(?:[eE][+-]?[0-9]+)?")   # 뒤따르는 글자는 낱말 훑기 몫
_BARE_CR_RE = re.compile(r"\r(?!\n)")     # \n 이 안 뒤따르는 \r — 엔진마다 줄 끝으로 읽는지 달라 훑기가 갈린다


def _skip_quoted(sql: str, i: int, quote: str, backslash: bool) -> int:
    """`sql[i]` 가 여는 따옴표다. 닫는 따옴표 다음 자리를 돌려준다(겹친 따옴표는 글자, 못 닫으면 끝)."""
    n = len(sql)
    i += 1
    while i < n:
        c = sql[i]
        if backslash and c == "\\":
            i += 2
            continue
        if c == quote:
            if i + 1 < n and sql[i + 1] == quote:
                i += 2
                continue
            return i + 1
        i += 1
    return n


def _line_end(sql: str, i: int) -> int:
    """줄 주석(`sql[i]` 에서 시작)의 끝 다음 자리. 주석 글에 맨 \\r 이 있으면 줄 끝이 엔진마다 달리 읽혀(MySQL 은 \\n 만,
    PostgreSQL 등은 \\r 도) 뒤의 따옴표 짝이 어긋나므로 거절한다. \\r\\n 은 보통 줄 끝이다."""
    j = sql.find("\n", i)
    end = len(sql) if j < 0 else j + 1
    if _BARE_CR_RE.search(sql, i, end):
        raise SqlError("주석 안에 줄 끝이 모호한 글자(\\r 단독)가 있어 실행할 수 없다")
    return end


def _after_prefix_word(items: list, sql: str, i: int, names: tuple[str, ...]) -> bool:
    """`sql[i]` 의 따옴표 바로 앞이 접두 낱말(E·Q·NQ)이면 그 낱말을 낱말 목록에서 빼고 참을 돌려준다."""
    if not items or items[-1][0] != "word" or items[-1][1] not in names:
        return False
    pos = items[-1][2]
    if pos + len(items[-1][1]) != i or (pos and (sql[pos - 1].isalnum() or sql[pos - 1] in "_$")):
        return False
    items.pop()
    return True


_Q_CLOSER = {"[": "]", "{": "}", "(": ")", "<": ">"}


def _scan(sql: str, engine: str) -> list[tuple[str, str, int]]:
    """뜻 있는 조각만 모은다 — `("word", 대문자 낱말, 자리)`·`("semi", ";", 자리)`·`("other", "", 자리)`.
    주석과 공백은 버린다. 문자열·인용 식별자는 `other` 하나다."""
    my = engine in _MYSQLISH
    pg = engine == "postgresql"
    word_chars = _WORD_CHARS[my]
    items: list[tuple[str, str, int]] = []
    n = len(sql)
    i = 0
    exec_comment = False        # MySQL `/*! … */` 는 실행되는 글이라 주석으로 건너뛰지 않는다
    while i < n:
        c = sql[i]
        if c.isspace():
            i += 1
        elif exec_comment and sql.startswith("*/", i):
            exec_comment = False
            i += 2
        elif sql.startswith("--", i) and (not my or i + 2 >= n or sql[i + 2].isspace() or ord(sql[i + 2]) < 32):
            i = _line_end(sql, i)
        elif c == "#" and my:
            i = _line_end(sql, i)
        elif sql.startswith("/*", i):
            if my and (sql.startswith("/*!", i) or sql.startswith("/*M!", i)):
                i += 3 if sql[i + 2] == "!" else 4
                while i < n and "0" <= sql[i] <= "9":
                    i += 1
                exec_comment = True
                continue
            depth = 1
            i += 2
            while i < n and depth:
                if pg and sql.startswith("/*", i):
                    depth += 1
                    i += 2
                elif sql.startswith("*/", i):
                    depth -= 1
                    i += 2
                else:
                    i += 1
        elif c in "'\"":
            backslash = my
            start = i
            if pg and c == "'" and _after_prefix_word(items, sql, i, ("E",)):
                backslash = True        # E'…' 의 E 는 낱말이 아니라 문자열 머리다
            elif engine == "oracle" and c == "'" and i + 1 < n and not sql[i + 1].isspace() \
                    and _after_prefix_word(items, sql, i, ("Q", "NQ")):
                closer = _Q_CLOSER.get(sql[i + 1], sql[i + 1]) + "'"       # q'[ … ]' 대체 인용
                end = sql.find(closer, i + 2)
                i = n if end < 0 else end + 2
                items.append(("other", "'", start))
                continue
            i = _skip_quoted(sql, i, c, backslash)
            items.append(("other", c, start))       # 따옴표 글자가 문자열 표지다
        elif c == "[" and engine == "mssql":      # [식별자] — 안의 따옴표·주석 머리는 글자이고 ]] 는 ] 한 글자
            start = i
            i += 1
            while i < n:
                if sql[i] == "]":
                    if i + 1 < n and sql[i + 1] == "]":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            items.append(("other", "", start))
        elif c == "`":
            start = i
            i = _skip_quoted(sql, i, "`", False)
            items.append(("other", "`", start))
        elif c == "$" and pg and (m := _DOLLAR_RE.match(sql, i)):
            end = sql.find(m.group(0), m.end())
            items.append(("other", "", i))
            i = n if end < 0 else end + len(m.group(0))
        elif _WORD_START.match(c):
            m = word_chars.match(sql, i + 1)
            items.append(("word", sql[i:m.end()].upper(), i))
            i = m.end()
        elif "0" <= c <= "9":
            m = _NUMBER_RE.match(sql, i)
            items.append(("other", "", i))
            i = m.end()
        elif c == ";":
            items.append(("semi", ";", i))
            i += 1
        else:
            items.append(("other", c, i))       # 낱글자 구두점은 글자를 남긴다(낱말 자리 판정용)
            i += 1
    return items


# ---------------------------------------------------------------- 블록

_BLOCK_TYPES = frozenset({"PROCEDURE", "FUNCTION", "PACKAGE", "TRIGGER", "TYPE"})
_DEFINER_STOP = frozenset({"VIEW", "EVENT", "TABLE", "INDEX"})
# T-SQL 은 이 넷을 배치의 유일한 문장으로 받고 몸통이 배치 끝까지 간다 — 뒤에 이어 붙은 글은 실행되지 않고 몸통에 든다
_MSSQL_ROUTINES = frozenset({"PROC", "PROCEDURE", "FUNCTION", "TRIGGER"})


def _is_block(words: list[str], engine: str) -> bool:
    first = words[0]
    if first == "BEGIN":
        return engine not in ("postgresql", "mysql", "mariadb")
    if first == "DECLARE":
        return engine != "postgresql"
    return _create_type(words, engine) is not None


def _create_type(words: list[str], engine: str) -> str | None:
    """`CREATE [OR REPLACE|OR ALTER] … <루틴 종류>` 의 종류 낱말. 블록 루틴이 아니면 None."""
    if words[0] != "CREATE":
        return None
    mssql = engine == "mssql"
    i = 1
    if words[i:i + 2] == ["OR", "REPLACE"] or (mssql and words[i:i + 2] == ["OR", "ALTER"]):
        i += 2
    if i < len(words) and words[i] in ("EDITIONABLE", "NONEDITIONABLE"):
        i += 1
    if i < len(words) and words[i] == "DEFINER":
        i += 1
        skipped = 0
        while i < len(words) and words[i] not in _BLOCK_TYPES and words[i] not in _DEFINER_STOP and skipped < 3:
            i += 1          # DEFINER = 사용자@호스트 의 풀어 쓴 낱말
            skipped += 1
    if i >= len(words):
        return None
    w = words[i]
    if not (w in _BLOCK_TYPES or (mssql and w == "PROC")) or (w == "TYPE" and engine == "postgresql"):
        return None
    return w


# ---------------------------------------------------------------- 판정

_BASE_ACTION_WORDS = frozenset("""INSERT UPDATE DELETE MERGE UPSERT REPLACE INTO TRUNCATE CREATE DROP ALTER RENAME GRANT REVOKE
COMMENT CALL EXEC EXECUTE DO LOAD HANDLER LOCK UNLOCK BEGIN START COMMIT ROLLBACK SAVEPOINT RELEASE SAVE DECLARE PREPARE
DEALLOCATE COPY VACUUM CLUSTER REINDEX REFRESH NEXTVAL SETVAL SELECT WITH BACKUP RESTORE KILL SHUTDOWN""".split())
# SET·USE 머리 뒤에 붙으면 session 이 아니라 write 로 보내는 낱말 — 서버 전체에 닿는 SET(GLOBAL·PERSIST·비밀 바꾸기)과 MSSQL 배치에 이어 붙는 명령
_ACTION_WORDS = _BASE_ACTION_WORDS | frozenset("GLOBAL PERSIST PERSIST_ONLY PASSWORD DBCC DENY RECONFIGURE".split())
_READ_FIRST = frozenset("SELECT SHOW DESC DESCRIBE EXPLAIN VALUES TABLE WITH".split())
# read 를 막는 낱말 — 설계 5.3 의 목록이다. REPLACE·COMMENT·START·SAVE 같은 낱말은 열·함수 이름으로 흔해 read 에서 막지 않는다.
_WRITE_WORDS = frozenset("""INSERT UPDATE DELETE MERGE UPSERT INTO LOCK SHARE ANALYZE CALL EXEC EXECUTE NEXTVAL SETVAL
TRUNCATE CREATE DROP ALTER GRANT REVOKE""".split())
# 갈림길 1(결정 20183.12: 막는다) — SELECT 로 부르지만 트랜잭션 밖에 부작용이 남는 함수(세션 끊기·권고 잠금·알림·원격 실행).
# 낱말로 있으면 모든 엔진에서 read 가 아니다 — 띠가 켜지고 읽은 뒤 rollback 을 하지 않는다. 실행은 막지 않는다.
_SIDE_EFFECT_FUNCS = frozenset("""PG_TERMINATE_BACKEND PG_CANCEL_BACKEND PG_ADVISORY_LOCK PG_ADVISORY_LOCK_SHARED
PG_ADVISORY_XACT_LOCK PG_ADVISORY_XACT_LOCK_SHARED PG_TRY_ADVISORY_LOCK PG_TRY_ADVISORY_LOCK_SHARED PG_TRY_ADVISORY_XACT_LOCK
PG_TRY_ADVISORY_XACT_LOCK_SHARED PG_ADVISORY_UNLOCK PG_ADVISORY_UNLOCK_SHARED PG_ADVISORY_UNLOCK_ALL PG_NOTIFY DBLINK DBLINK_EXEC
DBLINK_SEND_QUERY DBLINK_OPEN OPENQUERY OPENROWSET OPENDATASOURCE GET_LOCK RELEASE_LOCK RELEASE_ALL_LOCKS""".split())
# 인용 이름으로 불러도(`"nextval"(…)`·`` `GET_LOCK`(…) ``·`[OPENQUERY](…)`) read·session 이 아니다 — 훑기는 인용 이름을 낱말로 세지 않는다
_QUOTED_CALL_DENY = _SIDE_EFFECT_FUNCS | {"NEXTVAL", "SETVAL"}
# MSSQL 은 `;` 없이 문장이 이어 붙는 배치(`SELECT 1 SHUTDOWN`)가 되므로 T-SQL 의 문장 머리 낱말을 모두 막는다 — 낱말 나열이고 문법은 아니다.
_TSQL_WORDS = frozenset("""DISABLE ENABLE CHECKPOINT WRITETEXT UPDATETEXT READTEXT SETUSER RECEIVE SEND CONVERSATION OPEN CLOSE
FETCH WAITFOR GOTO PRINT RAISERROR THROW REVERT EXECUTE EXEC BULK TRUNCATE MERGE IF WHILE RETURN BREAK CONTINUE TRY CATCH
DENY DBCC RECONFIGURE ADD""".split())
_MSSQL_ACTION_WORDS = _ACTION_WORDS | _TSQL_WORDS                         # SET 머리 뒤(session 판정)
_MSSQL_WRITE_WORDS = (_BASE_ACTION_WORDS - {"SELECT", "WITH", "REPLACE"}) | _TSQL_WORDS | {"LOCK", "SHARE", "ANALYZE", "SET", "USE"}
_DDL_FIRST = frozenset("CREATE ALTER DROP TRUNCATE RENAME GRANT REVOKE COMMENT".split())
_NOT_TXEND = frozenset({"TO", "SAVEPOINT", "PREPARED", "FORCE", "COMMENT"})


def _tx_end(words: list[str], engine: str) -> str | None:
    first = words[0]
    n = len(words)
    my = engine in _MYSQLISH
    if my:
        if first == "BEGIN" and (n == 1 or (n == 2 and words[1] == "WORK")):
            return "commit"
        if first == "START" and n >= 2 and words[1] == "TRANSACTION":
            return "commit"
        if first in ("LOCK", "UNLOCK") and n >= 2 and words[1] in ("TABLE", "TABLES"):
            return "commit"
    if engine == "postgresql" and first in ("END", "ABORT"):
        if n == 1 or (n == 2 and words[1] in ("WORK", "TRANSACTION")):
            return "commit" if first == "END" else "rollback"
    if first in ("COMMIT", "ROLLBACK"):
        if _NOT_TXEND.intersection(words):
            return None
        kind = "commit" if first == "COMMIT" else "rollback"
        if n == 1:
            return kind
        second = words[1]
        if second == "WORK":
            if n == 2 or my or (engine == "postgresql" and n >= 3 and words[2] == "AND"):
                return kind
        elif second in ("TRANSACTION", "TRAN"):
            if engine == "mssql" and n <= 3:
                return kind
            if engine == "postgresql" and (n == 2 or (n >= 3 and words[2] == "AND")):
                return kind
        elif second == "AND":
            if my or engine == "postgresql":
                return kind
    return None


def _read_denied(words: list[str], engine: str) -> bool:
    deny = _MSSQL_WRITE_WORDS if engine == "mssql" else _WRITE_WORDS
    for i, w in enumerate(words):
        if w in _SIDE_EFFECT_FUNCS:
            return True
        if w not in deny:
            continue
        if w == "FETCH" and words[i - 1:i] in (["ROW"], ["ROWS"]):
            continue                    # `OFFSET 0 ROWS FETCH NEXT 10 ROWS ONLY` 쪽매김
        return True
    return False


def _next_value_for(items: list[tuple[str, str, int]]) -> bool:
    """`NEXT VALUE FOR s`(MSSQL·DB2·MariaDB 의 시퀀스 다음 값)가 있는지 — NEXTVAL 과 같이 시퀀스를 앞으로 민다.

    낱말 셋이 조각 목록에서 바로 붙어 있어야 한다. 주석은 조각이 아니라 사이에 끼어도 붙은 것이고,
    쉼표·점·따옴표(`next, value`·`t.next`·`'next value for'`)는 조각이라 끊는다."""
    for k in range(len(items) - 2):
        if (items[k][0] == items[k + 1][0] == items[k + 2][0] == "word"
                and (items[k][1], items[k + 1][1], items[k + 2][1]) == ("NEXT", "VALUE", "FOR")):
            return True
    return False


def _quoted_name_end(sql: str, pos: int, engine: str) -> tuple[int, str] | None:
    """`sql[pos]` 가 여는 인용 이름(`"…"`·`` `…` ``·MSSQL `[…]`)이면 (닫은 다음 자리, 안 글자). 아니면 None."""
    c = sql[pos:pos + 1]
    if c in ('"', "`"):
        end = _skip_quoted(sql, pos, c, False)
        return end, sql[pos + 1:end - 1].replace(c + c, c)
    if c == "[" and engine == "mssql":
        i = pos + 1
        while i < len(sql):
            if sql[i] == "]":
                if sql[i + 1:i + 2] == "]":
                    i += 2
                    continue
                return i + 1, sql[pos + 1:i].replace("]]", "]")
            i += 1
    return None


def _quoted_call(items: list[tuple[str, str, int]], sql: str, engine: str) -> bool:
    """인용 이름 바로 뒤가 `(` 이고 그 이름(대소문자 무시)이 `_QUOTED_CALL_DENY` 에 있는지 — 막는 쪽으로만 틀린다."""
    for k, (kind, _, pos) in enumerate(items):
        if kind != "other" or _tok(items, k + 1)[:2] != ("other", "("):
            continue
        q = _quoted_name_end(sql, pos, engine)
        if q is not None and q[1].upper() in _QUOTED_CALL_DENY:
            return True
    return False


def _kind(words: list[str], engine: str, block: bool, seq: bool = False) -> tuple[str, str | None]:
    """`seq` 는 판정 낱말 밖의 쓰기 표지다 — `NEXT VALUE FOR`(시퀀스는 트랜잭션 밖이라 rollback 이 되돌리지 못한다)나
    인용 이름으로 부른 부작용 함수·NEXTVAL. 있으면 read·session 으로 두지 않는다."""
    first = words[0]
    tx = _tx_end(words, engine)
    if tx:
        return "tx-end", tx
    rest = None
    if first in ("SET", "USE"):
        rest = words[1:]
    elif first == "ALTER" and len(words) > 1 and words[1] == "SESSION":
        rest = words[2:]
    if rest is not None:       # session 머리에 행동 낱말이 붙으면 read·ddl 로 넘기지 않고 바로 write
        actions = _MSSQL_ACTION_WORDS if engine == "mssql" else _ACTION_WORDS
        # SET TRANSACTION·SET SESSION CHARACTERISTICS·…_READ_ONLY = off 는 트랜잭션을 바꾼다 — 상태 기계가 쓰기로 다룬다
        tx_shape = any(w in ("TRANSACTION", "CHARACTERISTICS") or w.endswith("_READ_ONLY") for w in rest)
        side = not _SIDE_EFFECT_FUNCS.isdisjoint(rest)
        return ("write" if seq or tx_shape or side or actions.intersection(rest) else "session"), None
    if first in _READ_FIRST and not seq and not _read_denied(words, engine):
        return "read", None
    if (engine in DDL_AUTOCOMMIT and first in _DDL_FIRST and "TEMPORARY" not in words
            and not (first == "ALTER" and len(words) > 1 and words[1] == "SYSTEM")
            and (not block or first == "CREATE")):
        return "ddl-autocommit", None
    return "write", None


_CLOSES_OTHER = frozenset({"IF", "LOOP", "WHILE", "REPEAT", "FOR"})      # END IF 처럼 BEGIN 이 아닌 것을 닫는 END
# MySQL 계열 CASE 문장(문장 자리에서 연 CASE, 표지 "case-stmt") 안에서 건너뛰는 END 뒤 낱말 — 넷은 예약어라 식 CASE 뒤 이름일 수
# 없다(FOR 는 `END FOR UPDATE` 라 뺀다). 식 CASE 가 맨 위면 END 는 CASE 를 닫는다. PostgreSQL·DB2 는 판 1 그대로(CASE 표지 하나).
_CLOSES_IN_CASE = frozenset({"IF", "LOOP", "WHILE", "REPEAT"})
_STMT_BEFORE_CASE = frozenset({"BEGIN", "THEN", "ELSE", "LOOP", "REPEAT", "DO", "SQLEXCEPTION", "SQLWARNING"})
# 깊이 0 몸통 첫 자리로 읽으려면 머리에 없어야 하는 몸통 낱말 — `WHILE (a) DO` 의 `)` 를 머리 끝으로 잘못 읽지 않게
_BODY_WORDS = frozenset("WHILE IF CASE LOOP REPEAT DO RETURN DECLARE LEAVE ITERATE THEN ELSE END".split())
_TX_AFTER_BEGIN = frozenset({"TRAN", "TRANSACTION", "DISTRIBUTED", "WORK"})   # BEGIN TRAN 은 거래 문장이지 블록이 아니다

# BEGIN 이 몸통을 여는 자리 — 이 밖의 BEGIN 은 열·별칭 이름인지 블록 머리인지 가를 수 없어 거절한다(깊이를 짐작하지 않는다).
# 몸통 머리(깊이 0)에서 BEGIN 바로 앞에 올 수 있는 낱말은 뒤의 `_begin_opens_body` 가 앞앞 낱말까지 본다(READS SQL DATA 등).
# 몸통 안(깊이 1 이상)에서는 문장 자리만 — 앞이 ; · 라벨 · 아래 낱말.
_BODY_BEFORE_BEGIN = frozenset("THEN ELSE DO LOOP REPEAT BEGIN SQLEXCEPTION SQLWARNING".split())
# BEGIN 뒤에 와야 하는 문장 머리 낱말. FOR·NOT·WITH 는 별칭 뒤 절(FOR UPDATE·NOT IN·WITH ROLLUP)과 겹쳐 따로 본다.
_STMT_START = frozenset("""SELECT INSERT UPDATE DELETE SET IF WHILE DECLARE CALL RETURN EXEC EXECUTE BEGIN END CASE MERGE
CREATE DROP ALTER TRUNCATE OPEN FETCH CLOSE PRINT THROW RAISE SIGNAL RESIGNAL LOOP REPEAT LEAVE ITERATE NULL COMMIT
ROLLBACK SAVEPOINT TRY ATOMIC REPLACE GET START""".split())
# 몸통 머리(CREATE … 부터 몸통 BEGIN 앞까지)에 오면 그 BEGIN 은 몸통이 아니다 — 머리 대신 문장이 먼저 나온 것이다.
# 트리거 사건(BEFORE INSERT·AFTER UPDATE OF·INSERT OR UPDATE·FOR INSERT, UPDATE), CREATE OR REPLACE|ALTER,
# SET(…) 형, MSSQL WITH EXECUTE AS 는 머리로 읽는다.
_HEADER_DENY = frozenset("""SELECT FROM WHERE JOIN INTO VALUES CALL LOCK USE LOAD SET UPDATE INSERT DELETE REPLACE UNION
ALTER DROP GRANT REVOKE RENAME TRUNCATE CREATE EXECUTE""".split())

_BEGIN_NAME_MSG = "낱말 begin 이 블록을 여는 말인지 이름인지 가릴 수 없다 — 열·별칭·표 이름이면 따옴표로 감싸 달라"
_UNBALANCED_MSG = "블록의 BEGIN 과 END 짝이 맞지 않는다 — begin·end 라는 열·별칭·표 이름은 따옴표로 감싸 달라"

_NO_TOKEN = ("", "", -1)


def _tok(items: list[tuple[str, str, int]], k: int) -> tuple[str, str, int]:
    return items[k] if 0 <= k < len(items) else _NO_TOKEN


def _is_word(items: list[tuple[str, str, int]], k: int, *names: str) -> bool:
    kind, text, _ = _tok(items, k)
    return kind == "word" and (not names or text in names)


def _after_name(items: list[tuple[str, str, int]], k: int) -> int:
    """`items[k]` 에서 시작하는 설정 이름(`a` 또는 `a.b`) 다음 자리. 이름이 아니면 -1."""
    if not _is_word(items, k):
        return -1
    if _tok(items, k + 1)[:2] == ("other", ".") and _is_word(items, k + 2):
        return k + 3
    return k + 1


def _pg_set_clause(items: list[tuple[str, str, int]], k: int) -> str | None:
    """`items[k]` 의 SET 이 PostgreSQL 루틴 머리 `SET <이름> = 값`·`TO 값`·`FROM CURRENT` 면 그 꼴("value"·"current")."""
    j = _after_name(items, k + 1)
    if j < 0:
        return None
    if _tok(items, j)[:2] == ("other", "=") or _is_word(items, j, "TO"):
        return "value"
    if _is_word(items, j, "FROM") and _is_word(items, j + 1, "CURRENT"):
        return "current"
    return None


def _from_current_of_set(items: list[tuple[str, str, int]], k: int) -> bool:
    """`items[k]` 의 FROM 이 `SET <이름> FROM CURRENT` 의 FROM 인지(이름은 한 낱말이거나 `a.b`)."""
    return _is_word(items, k + 1, "CURRENT") and any(
        _is_word(items, s, "SET") and _after_name(items, s + 1) == k for s in (k - 2, k - 4))


def _header_is_clean(items: list[tuple[str, str, int]], idx: int, engine: str) -> bool:
    """몸통 BEGIN(`items[idx]`) 앞이 루틴 머리뿐인지 — 문장 낱말(SELECT·UPDATE·FROM …)이 끼어 있으면 False."""
    pg = engine == "postgresql"
    for k in range(1, idx):
        kind, w, _ = items[k]
        if kind != "word" or w not in _HEADER_DENY:
            continue
        if pg and w == "SET" and _pg_set_clause(items, k):
            continue        # PG 루틴 머리 SET 설정 = 값 · TO 값 · FROM CURRENT
        if pg and w == "FROM" and _from_current_of_set(items, k):
            continue
        pk, pt, _ = _tok(items, k - 1)
        if w in ("INSERT", "UPDATE", "DELETE") and (
                _is_word(items, k - 1, "BEFORE", "AFTER", "OF", "OR", "FOR") or (pk == "other" and pt == ",")):
            continue        # 트리거 사건
        if w in ("REPLACE", "ALTER") and _is_word(items, k - 1, "OR"):
            continue        # CREATE OR REPLACE|ALTER
        if w == "SET" and _tok(items, k + 1)[:2] == ("other", "("):
            continue        # SET('a','b') 형
        if w == "EXECUTE" and _is_word(items, k + 1, "AS"):
            continue        # MSSQL WITH EXECUTE AS …
        return False
    return True


_INT_MODIFIERS = frozenset({"UNSIGNED", "SIGNED", "ZEROFILL"})
_PG_SET_VALUE = frozenset({"", "'", '"', ",", ".", "-", "+"})      # 값 조각 — 숫자·문자열·인용 이름·목록 쉼표·부호


def _after_returns_modifiers(items: list[tuple[str, str, int]], idx: int) -> bool:
    """MySQL 계열 `RETURNS <형>[(n)] UNSIGNED|SIGNED|ZEROFILL… BEGIN` 인지 — 형 뒤 꾸밈말을 거슬러 RETURNS 를 찾는다."""
    k = idx - 1
    if not _is_word(items, k, *_INT_MODIFIERS):
        return False
    while _is_word(items, k, *_INT_MODIFIERS):
        k -= 1
    if _tok(items, k)[:2] == ("other", ")"):
        return True             # RETURNS BIGINT(20) UNSIGNED — `)` 뒤 BEGIN 과 같은 자리(머리 검사는 따로 돈다)
    return _is_word(items, k) and _is_word(items, k - 1, "RETURNS")


def _after_pg_set_clause(items: list[tuple[str, str, int]], idx: int) -> bool:
    """PostgreSQL 머리 끝 `SET <이름> = 값` · `TO 값` · `FROM CURRENT` 바로 뒤의 `BEGIN ATOMIC` 인지.
    PG 의 SQL 표준 몸통은 늘 BEGIN ATOMIC 이라 ATOMIC 까지 본다."""
    if not _is_word(items, idx + 1, "ATOMIC"):
        return False
    k = idx - 1
    if _is_word(items, k, "CURRENT") and _is_word(items, k - 1, "FROM"):
        return _from_current_of_set(items, k - 1)
    values = 0
    while k > 0:
        kind, text, _ = items[k]
        if (kind == "other" and text == "=") or (kind == "word" and text == "TO"):
            break
        if not (kind == "word" or (kind == "other" and text in _PG_SET_VALUE)):
            return False
        values += 1
        k -= 1
    if values == 0 or k <= 0:
        return False
    return any(_is_word(items, s, "SET") and _after_name(items, s + 1) == k for s in (k - 2, k - 4))


def _routine_head_ends(items: list[tuple[str, str, int]], idx: int, engine: str) -> bool:
    """`items[idx]` 가 루틴 머리(매개변수 목록·특성·트리거 사건) 바로 뒤, 곧 깊이 0 몸통의 첫 자리인지 — 앞이 머리뿐이어야 한다."""
    pk, pt, _ = _tok(items, idx - 1)
    pw = pk == "word"
    ok = (
        (pk == "other" and pt == ")")                                         # 매개변수 목록 끝·RETURNS VARCHAR(10)
        or (pw and pt == "DETERMINISTIC")
        or (pw and pt == "SQL" and _is_word(items, idx - 2, "CONTAINS", "NO", "LANGUAGE"))
        or (pw and pt == "DATA" and _is_word(items, idx - 2, "SQL") and _is_word(items, idx - 3, "READS", "MODIFIES"))
        or (pw and pt in ("DEFINER", "INVOKER") and _is_word(items, idx - 2, "SECURITY"))
        or (pw and pt == "ROW" and _is_word(items, idx - 2, "EACH"))          # FOR EACH ROW BEGIN
        or (pw and pt == "AS" and engine not in _MYSQLISH)                    # mssql·db2·PG `AS BEGIN`
        or (pk == "other" and pt in ("'", '"') and _is_word(items, idx - 2, "COMMENT"))      # COMMENT '…' BEGIN
        or ((pw or (pk == "other" and pt == "`")) and _is_word(items, idx - 2, "FOLLOWS", "PRECEDES"))
        or (pw and _is_word(items, idx - 2, "RETURNS"))                       # RETURNS 형 BEGIN
        or (engine == "db2" and pw and pt == "DB2SQL" and _is_word(items, idx - 2, "MODE"))   # MODE DB2SQL BEGIN [ATOMIC]
        or (engine in _MYSQLISH and _after_returns_modifiers(items, idx))     # RETURNS INT UNSIGNED BEGIN
        or (engine == "postgresql" and _after_pg_set_clause(items, idx))      # SET 설정 = 값 BEGIN ATOMIC
    )
    return ok and _header_is_clean(items, idx, engine)


def _begin_opens_body(items: list[tuple[str, str, int]], idx: int, engine: str, depth: int) -> bool:
    """`BEGIN` 이 몸통을 연다고 볼 수 있으면 True, 이름일 수 있으면 False — 앞 자리가 허용 목록에 있고 뒤가 문장 머리여야 연다.
    깊이 0 이면 루틴 머리 바로 뒤(그리고 앞이 머리뿐), 1 이상이면 몸통 안의 문장 자리여야 한다."""
    pk, pt, _ = _tok(items, idx - 1)
    p2k, p2t, _ = _tok(items, idx - 2)
    p3k, p3t, _ = _tok(items, idx - 3)
    pw = pk == "word"
    label = pk == "other" and pt == ":" and p2k == "word" and not (p3k == "other" and p3t in (":", "."))
    if depth == 0:
        # lbl: BEGIN(앞이 머리뿐일 때) · 머리 끝 BEGIN
        if not ((label and _header_is_clean(items, idx, engine)) or _routine_head_ends(items, idx, engine)):
            return False
    else:
        ok = (
            pk == "semi"
            or label
            or (pw and pt in _BODY_BEFORE_BEGIN)
            or (pw and pt == "ATOMIC" and (p2t == "BEGIN" or (p2t == "NOT" and p3t == "BEGIN")))     # BEGIN [NOT] ATOMIC BEGIN
            or (pw and pt == "FOUND" and p2t == "NOT")                            # HANDLER FOR NOT FOUND BEGIN
        )
        if not ok:
            return False
        if pw and pt in ("THEN", "ELSE") and _is_word(items, idx + 1, "END"):
            return False        # `CASE WHEN a THEN begin END` 의 열 이름
    nk, nt, _ = _tok(items, idx + 1)
    if nk != "word":
        return False
    if _tok(items, idx + 2)[:2] == ("other", ":") and _tok(items, idx + 3)[:2] != ("other", ":"):
        return True             # BEGIN lbl: LOOP …
    if nt == "NOT":
        return _is_word(items, idx + 2, "ATOMIC")                                 # MariaDB BEGIN NOT ATOMIC
    if nt == "FOR":
        return _is_word(items, idx + 2) and _is_word(items, idx + 3, "IN", "AS")  # FOR i IN … · DB2 FOR v AS …
    if nt == "WITH":
        return _is_word(items, idx + 2, "RECURSIVE") or (
            _is_word(items, idx + 2) and (_is_word(items, idx + 3, "AS") or _tok(items, idx + 3)[:2] == ("other", "(")))
    return nt in _STMT_START


def _end_in_statement_position(items: list[tuple[str, str, int]], idx: int) -> bool:
    """`END` 가 BEGIN 을 닫는 문장 자리인지 — 앞이 ; 이거나 바로 그 BEGIN([NOT] ATOMIC), 뒤가 ;·끝·라벨 하나."""
    pk, pt, _ = _tok(items, idx - 1)
    p2t = _tok(items, idx - 2)[1]
    prev_ok = (pk == "semi" or (pk == "word" and pt == "BEGIN")
               or (pk == "word" and pt == "ATOMIC" and (p2t == "BEGIN" or (p2t == "NOT" and _tok(items, idx - 3)[1] == "BEGIN"))))
    nk, nt, _ = _tok(items, idx + 1)
    label = nk == "word" or (nk == "other" and nt == "`")
    next_ok = nk in ("", "semi") or (label and _tok(items, idx + 2)[0] in ("", "semi"))
    return prev_ok and next_ok


def _stmt_position(items: list[tuple[str, str, int]], k: int, engine: str, top: bool) -> bool:
    """`items[k]` 가 MySQL 계열 몸통의 문장 자리인지 — 앞이 ; 이거나 문장을 여는 낱말(BEGIN·THEN·ELSE·LOOP·REPEAT·WHILE … DO·
    HANDLER FOR 조건), 또는 `top`(열린 짝 없음)이고 루틴 머리 바로 뒤. `END LOOP`·`END REPEAT` 의 닫는 낱말과
    DO 문장(`; DO 식`)의 DO 는 문장 자리를 열지 않는다. 틀려도 CASE 문장 표지는 아래 END 규칙이 거절 쪽으로 받는다."""
    pk, pt, _ = _tok(items, k - 1)
    if pk == "semi":
        return True
    if top and _routine_head_ends(items, k, engine) and not any(
            kind == "word" and w in _BODY_WORDS for kind, w, _ in items[1:k]):
        return True
    if pk != "word":
        return False
    if pt == "ATOMIC":
        return _is_word(items, k - 2, "BEGIN") or (_is_word(items, k - 2, "NOT") and _is_word(items, k - 3, "BEGIN"))
    if pt == "FOUND":
        return _is_word(items, k - 2, "NOT")                                  # HANDLER FOR NOT FOUND
    if pt not in _STMT_BEFORE_CASE or _is_word(items, k - 2, "END"):
        return False
    return pt != "DO" or not _stmt_position(items, k - 1, engine, top)


def _end_for_loop(items: list[tuple[str, str, int]], idx: int) -> bool:
    """`END FOR [라벨]` 뒤가 ;·끝인지 — MariaDB FOR 고리 닫기. `END FOR UPDATE`·`FOR SHARE` 잠금 절은 아니다."""
    if not _is_word(items, idx + 1, "FOR"):
        return False
    nk, nt, _ = _tok(items, idx + 2)
    if nk in ("", "semi"):
        return True
    return ((nk == "word" and nt not in ("UPDATE", "SHARE")) or (nk == "other" and nt == "`")) \
        and _tok(items, idx + 3)[0] in ("", "semi")


def _first_top_semi(items: list[tuple[str, str, int]], engine: str) -> int | None:
    """BEGIN … END 몸통(CASE … END 포함) 밖의 첫 `;` 자리. 없으면 None.
    몸통을 여는지 가릴 수 없는 BEGIN, 짝이 안 맞는 BEGIN·END 는 SqlError — 더 센 깊이가 둘째 문장을 숨기지 못하게
    끝에서 짝을 맞춰 본다(이름 begin 을 여는 말로 잘못 세면 짝 END 가 모자라 거절로 떨어진다)."""
    stack: list[str] = []           # "begin" | "case"(식) | "case-stmt"(MySQL 계열 CASE 문장 — END CASE 로만 닫힌다)
    my = engine in _MYSQLISH
    body_done = False
    for idx, (kind, text, _) in enumerate(items):
        if kind == "semi":
            if not stack:
                return idx
            if my and stack[-1] == "case":
                raise SqlError(_UNBALANCED_MSG)     # 식 CASE 안에는 ; 가 올 수 없다 — 덜 닫힌 식 CASE 가 ; 를 삼키지 못하게
            continue
        if kind != "word":
            continue
        pk, pt, _ = _tok(items, idx - 1)
        dotted = pk == "other" and pt == "."         # t.begin·t.end 는 이름이다
        if text == "BEGIN":
            if not dotted and _is_word(items, idx + 1, *_TX_AFTER_BEGIN):
                continue            # BEGIN TRAN — 세지 않는다(덜 세면 짝 검사·한 문장 검사가 거절 쪽으로 받는다)
            depth = stack.count("begin")
            if dotted or (depth == 0 and body_done) or not _begin_opens_body(items, idx, engine, depth):
                raise SqlError(_BEGIN_NAME_MSG)
            stack.append("begin")
        elif dotted:
            continue
        elif text == "CASE":
            if not (pk == "word" and pt == "END"):
                # 식 CASE 안(맨 위가 "case")의 THEN·ELSE 뒤는 식이라 CASE 문장이 아니다
                stmt = my and not (stack and stack[-1] == "case") and _stmt_position(items, idx, engine, not stack)
                stack.append("case-stmt" if stmt else "case")
        elif text == "END":
            if _is_word(items, idx + 1, "CASE"):
                if not stack or stack[-1] not in ("case", "case-stmt"):
                    raise SqlError(_UNBALANCED_MSG)
                stack.pop()                     # END CASE
            elif stack and stack[-1] == "case-stmt":
                if _is_word(items, idx + 1, *_CLOSES_IN_CASE) or _end_for_loop(items, idx):
                    continue                    # CASE 문장 안의 END IF·END LOOP …·END FOR — 예약어라 식 CASE 를 닫을 수 없다
                # 그 밖의 END 는 거절한다 — CASE 문장 표지가 틀렸어도(식 CASE 를 문장으로 셌어도) 맨 END 가 ; 를 삼키지 못한다
                raise SqlError(_UNBALANCED_MSG)
            elif stack and stack[-1] == "case":
                stack.pop()                     # CASE … END 식 — 뒤가 FOR 여도(`END FOR UPDATE`) CASE 를 닫는다
            elif _is_word(items, idx + 1, *_CLOSES_OTHER):
                continue                        # END IF·END LOOP … (맨 위가 CASE 가 아닐 때만)
            elif engine == "mssql" or _end_in_statement_position(items, idx):
                # T-SQL 은 END 앞 ; 를 안 써도 된다(그리고 END 는 예약어다)
                if not stack or stack[-1] != "begin":
                    raise SqlError(_UNBALANCED_MSG)     # CASE 문장은 END CASE 로만 닫힌다
                stack.pop()
                body_done = body_done or not stack
            # 그 밖의 END 는 이름(열 end 등)이라 세지 않는다 — 덜 닫히면 끝에서 짝 거절로 떨어진다
    if stack:
        raise SqlError(_UNBALANCED_MSG)
    return None


def classify(sql: str, engine: str) -> Verdict:
    if engine not in ENGINES:
        raise SqlError(f"지원하지 않는 엔진이다: {engine}")
    text = (sql or "").strip()
    items = _scan(text, engine)
    words = [t for k, t, _ in items if k == "word"]
    if not words:
        raise SqlError("SQL 이 비었다")
    block = _is_block(words, engine)
    semis = [idx for idx, it in enumerate(items) if it[0] == "semi"]
    mssql_routine = engine == "mssql" and _create_type(words, engine) in _MSSQL_ROUTINES
    if block:
        if engine != "oracle" and words[0] == "CREATE" and not mssql_routine:
            # `CREATE PROCEDURE p() SELECT 1; DELETE …` — 몸통 밖 첫 ; 뒤에 글이 있으면 둘째 문장이다
            cut = _first_top_semi(items, engine)
            if cut is not None and any(it[0] != "semi" for it in items[cut + 1:]):
                raise SqlError("한 번에 한 문장만 실행할 수 있다")
        if engine != "oracle" and items[-1][0] == "semi":
            text = text[:items[-1][2]].rstrip()      # 끝 ; 하나만 뗀다
    elif semis:
        cut = semis[0]
        if any(it[0] != "semi" for it in items[cut + 1:]):
            raise SqlError("한 번에 한 문장만 실행할 수 있다")
        text = text[:items[cut][2]].rstrip()
        words = [t for k, t, p in items[:cut] if k == "word"]
        if not words:
            raise SqlError("SQL 이 비었다")
    kind, tx = _kind(words, engine, block, _next_value_for(items) or _quoted_call(items, text, engine))
    ask = kind == "tx-end" and (engine == "mssql" or words[0] == "UNLOCK")
    return Verdict(sql=text, kind=kind, tx_end=tx, block=block, ask_engine=ask)


# ---------------------------------------------------------------- JDBC URL

def _host(host: str) -> str:
    return f"[{host}]" if ":" in host and not host.startswith("[") else host


def jdbc_url(engine: str, host: str, port: int, database: str) -> str:
    if engine not in ENGINES:
        raise SqlError(f"지원하지 않는 엔진이다: {engine}")
    h = _host(host)
    if engine == "oracle":
        return f"jdbc:oracle:thin:@//{h}:{port}/{database}"
    if engine == "mssql":
        db = f";databaseName={database}" if database else ""
        # sendTimeAsDatetime=false — 기본(true)은 시각 인자를 datetime(1/300초)으로 보내 TIME 소수 초가 .789→.790 으로 바뀐다(이슈 #20250)
        return f"jdbc:sqlserver://{h}:{port}{db};encrypt=true;trustServerCertificate=true;sendTimeAsDatetime=false"
    return f"{URL_PREFIX[engine]}//{h}:{port}/{database}"


_URL_USERINFO_RE = re.compile(r"//[^/?;@]*:[^/?;@]*@")                       # //사람:값@호스트
_URL_ORACLE_RE = re.compile(r"jdbc:oracle:[A-Za-z]+:[^@/:\s]+/[^@\s]+@", re.I)   # thin:사람/값@
_URL_PARAM_RE = re.compile(r"[?&;:]\s*(?:" + "|".join(CRED_KEYS) + r")\s*=", re.I)   # DB2 는 `:키=값;` 꼴도 쓴다


def url_has_credentials(url: str) -> bool:
    """URL 에 비밀 칸이 들었는지 — 들었으면 저장 전에 거절한다(비밀은 따로 둔다)."""
    u = url or ""
    return bool(_URL_USERINFO_RE.search(u) or _URL_ORACLE_RE.search(u) or _URL_PARAM_RE.search(u))
