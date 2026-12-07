"""서버 DB 연결·쓰기 트랜잭션·세대·번호대(이슈 #2294 판 B 3.3~3.5).

**쓰기 한 번은 한 트랜잭션이다.** 서버 쓰기는 `tracker` 의 함수를 그대로 부른다(값 검사·번호·맡는 방식 문턱이
콘솔과 한 벌). 그런데 `tracker.create`·`add_log` 같은 함수가 안에서 `commit()` 한다 — 그러면 행은 들어가고 일지는
안 들어간 순간이 생긴다. 그래서 서버 연결은 `commit()` 을 미루는 하위 클래스 `DeferCommit` 으로 열고, `tx(conn)` 이
`BEGIN IMMEDIATE` 로 연 뒤 그 안의 `commit()` 을 모두 건너뛰고 끝에서 한 번 커밋한다.

- 안에서 함수가 스스로 `rollback()` 하면(서버가 부르는 길에서는 `tracker.add_report` 의 실패 길) 그 되돌림은 그대로
  일어나고 `tx` 는 끝에서 `Abort` 로 트랜잭션 전체를 버린다. 함수가 실패를 `None`·`False` 로 돌려주면 부르는 쪽이
  `need(값)` 으로 같은 `Abort` 를 낸다.
- **안에서 `BEGIN IMMEDIATE` 를 스스로 여는 함수는 `tx()` 안에서 부르지 않는다** — 「트랜잭션 안의 트랜잭션」 오류다.
  `people._begin`(`set_role`·`set_disabled`)과 `tracker._seed_people` 이 그렇다. 앞의 것은 `server/people_srv.py` 가
  `people.put_role` 과 날 SQL 로 대신하고, 뒤의 것은 `tracker.connect` 안에서 `tx()` 밖에 돈다. 서버가 부르는 함수 목록과 그 안의
  commit·rollback·BEGIN 자리는 `tests/test_server_tx.py` 머리에 있다.
- 잠금을 `tracker.BUSY_TIMEOUT_SEC` 동안 못 잡으면 `DbBusy`(503), 디스크 쓰기 실패는 `IoError`(500) — 둘 다 트랜잭션을
  버려 반쯤 쓴 상태를 남기지 않는다(3.14).

**세대.** 서버 DB 마다 세대 글 하나(`setting` 의 `server.epoch`)를 둔다. 백업에서 되돌리면 순번이 뒤로 가므로 사람이
`watchdog-server new-epoch` 로 바꾼다(3.4). `server.` 로 시작하는 키는 팀 설정이 아니라 일지에 쓰지 않는다.

**번호대.** 일곱 표(`teamrange.CEILINGS`)는 「시작 번호 ~ 상한」 안에서 번호를 받는다. 시작 번호는 `init` 이 사이트
`[server.first_ids]` 로 올리고 `setting` 의 `server.first_ids` 에 남긴다. 상한으로 쓰기를 거절하는 곳은
`check_ceiling` 한 자리뿐이다 — 행을 넣기 전에 다음 번호(`sqlite_sequence` + 1)를 잰다(3.5)."""
import contextlib
import json
import secrets
import sqlite3
import sys
import urllib.parse

import sitecfg
import teamrange
import tracker

from server import schema

EPOCH_KEY = "server.epoch"
FIRST_IDS_KEY = "server.first_ids"


class DbBusy(Exception):
    """쓰기 잠금을 못 잡았다 — 503 `db_busy`."""


class IoError(Exception):
    """디스크 쓰기 실패 — 500 `io_error`. 트랜잭션은 버렸다."""


class Abort(Exception):
    """`tracker` 함수가 실패를 알렸다(None·False 를 돌려줬거나 스스로 되돌렸다) — 트랜잭션 전체를 버린다."""


class IdCeiling(Exception):
    """번호대가 있는 표의 다음 번호가 상한을 넘는다 — 409 `id_ceiling`."""

    def __init__(self, table, ceiling, next_id):
        super().__init__(f"{table} 의 다음 번호 {next_id} 이 상한 {ceiling} 을 넘는다")
        self.table, self.ceiling, self.next_id = table, ceiling, next_id


class DeferCommit(sqlite3.Connection):
    """`tx()` 안에서만 `commit()` 을 건너뛰는 연결. `tx()` 밖에서는 보통 연결과 같다."""

    _tx_depth = 0
    _tx_rolled = False

    def commit(self):
        if self._tx_depth:
            return None
        return super().commit()

    def rollback(self):
        if self._tx_depth:
            self._tx_rolled = True
        return super().rollback()


def connect(path=None):
    """서버 DB 연결 — `tracker` 스키마 + 서버 표. 호출자가 닫는다."""
    conn = tracker.connect(path, factory=DeferCommit)
    schema.ensure(conn)
    return conn


def connect_ro(path=None):
    """읽기 전용 연결(`mode=ro`) — 스키마를 만들거나 고치지 않는다. 없는 DB 면 sqlite3.OperationalError.
    `watchdog-server status` 가 쓴다(운영 중인 서버 DB 를 보는 일이 쓰기를 부르면 안 된다)."""
    p = path or tracker.DB_PATH
    c = sqlite3.connect("file:" + urllib.parse.quote(p) + "?mode=ro", uri=True,
                        timeout=tracker.BUSY_TIMEOUT_SEC)
    c.row_factory = sqlite3.Row
    return c


def _is_busy(e):
    msg = str(e).lower()
    return "locked" in msg or "busy" in msg


def _is_io(e):
    msg = str(e).lower()
    return "disk" in msg or "i/o" in msg or "readonly" in msg or "read-only" in msg


@contextlib.contextmanager
def tx(conn, on_abort=None):
    """쓰기 트랜잭션 하나 — `BEGIN IMMEDIATE` … 끝에서 한 번 커밋. 안에서 던지면(또는 안의 함수가 되돌렸으면)
    전부 버린다. 중첩하지 않는다.

    `on_abort` 는 버릴 때 부를 함수 목록이다(안에서 더해도 된다). 되돌리기 **전**, 쓰기 잠금을 쥔 채 부른다 — 풀린 뒤에
    지우면 되감긴 AUTOINCREMENT 번호를 받은 다른 쓰기가 막 커밋한 같은 이름의 파일을 지울 수 있다."""
    if not isinstance(conn, DeferCommit):
        raise TypeError("tx() 는 server.db.connect() 의 연결만 받는다")
    if conn._tx_depth:
        raise RuntimeError("tx() 안에서 tx() 를 다시 열 수 없다")
    if conn.in_transaction:          # 앞선 읽기의 암묵 트랜잭션 — 닫고 시작한다
        sqlite3.Connection.commit(conn)
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as e:
        if _is_busy(e):
            raise DbBusy(str(e)) from e
        raise
    conn._tx_depth, conn._tx_rolled = 1, False
    try:
        yield conn
        if conn._tx_rolled:
            raise Abort("tracker 함수가 트랜잭션을 되돌렸다")
    except BaseException as e:
        _abort_hooks(on_abort)
        conn._tx_depth = 0
        try:
            sqlite3.Connection.rollback(conn)
        except sqlite3.Error:
            pass
        if isinstance(e, sqlite3.OperationalError):
            if _is_busy(e):
                raise DbBusy(str(e)) from e
            if _is_io(e):
                raise IoError(str(e)) from e
        raise
    conn._tx_depth = 0
    try:
        sqlite3.Connection.commit(conn)
    except sqlite3.OperationalError as e:
        _abort_hooks(on_abort)
        try:
            sqlite3.Connection.rollback(conn)
        except sqlite3.Error:
            pass
        raise (DbBusy if _is_busy(e) else IoError)(str(e)) from e


def _abort_hooks(fns):
    """`tx` 를 버릴 때의 정리 — 하나가 실패해도 나머지와 되돌리기는 돈다(정리 실패가 원래 예외를 가리지 않게)."""
    for fn in list(fns or ()):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            print(f"[server] tx 정리 실패: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def need(value, what="쓰기"):
    """`tracker` 함수의 실패 신호(None·False)를 `Abort` 로 — `tx()` 가 트랜잭션을 버린다."""
    if value is None or value is False:
        raise Abort(f"{what} 실패")
    return value


# ── 세대 ──────────────────────────────────────────────────────────────

def epoch(conn):
    return tracker.setting_get(conn, EPOCH_KEY, "")


def new_epoch(conn):
    """새 세대 글을 정하고 돌려준다 — 백업에서 되돌린 뒤 사람이 친다."""
    value = secrets.token_hex(8)
    with tx(conn):
        tracker.setting_set(conn, EPOCH_KEY, value)
    return value


# ── 번호대 ────────────────────────────────────────────────────────────

def ceilings():
    """일곱 표의 상한 — 사이트 `[server.ceilings]` 를 `teamrange.CEILINGS` 에 덮은 값(유일한 자리)."""
    return teamrange.ceilings(sitecfg.get("server.ceilings"))


def site_first_ids():
    """사이트 `[server.first_ids]`(표 이름 → 시작 번호) — 검사한 사전. 없으면 {}. 틀리면 SiteError."""
    raw = sitecfg.get("server.first_ids")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise sitecfg.SiteError(f"site.toml 의 [server.first_ids] 는 표 이름 → 정수 표다 — {sitecfg.site_path()}: {raw!r}")
    caps = ceilings()
    out = {}
    for table, value in raw.items():
        if table not in teamrange.CEILINGS:
            raise sitecfg.SiteError(f"[server.first_ids] 의 {table!r} 는 번호대가 없는 표다"
                                    f"(받는 표: {', '.join(teamrange.CEILINGS)}) — {sitecfg.site_path()}")
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= caps[table]:
            raise sitecfg.SiteError(f"[server.first_ids] 의 {table} 는 1 ~ 상한 {caps[table]} 의 정수다: {value!r}"
                                    f" — {sitecfg.site_path()}")
        out[table] = value
    return out


def recorded_first_ids(conn):
    raw = tracker.setting_get(conn, FIRST_IDS_KEY, "")
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {}
    return {k: v for k, v in data.items() if k in teamrange.CEILINGS and isinstance(v, int)} if isinstance(data, dict) else {}


def next_id(conn, table):
    """`table` 이 다음에 낼 번호 — `sqlite_sequence` + 1(행이 그보다 크면 최댓값 + 1)."""
    if table not in teamrange.CEILINGS:
        raise ValueError(f"번호대가 없는 표다: {table!r}")
    r = conn.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,)).fetchone()
    seq = int(r[0]) if r and r[0] is not None else 0
    m = conn.execute(f'SELECT MAX(id) FROM "{table}"').fetchone()[0] or 0
    return max(seq, int(m)) + 1


def check_ceiling(conn, table, n=1):
    """`table` 에 행 `n` 개를 넣으면 상한을 넘는가 — 넘으면 쓰기 전에 `IdCeiling`."""
    cap = ceilings()[table]
    nxt = next_id(conn, table)
    if nxt + n - 1 > cap:
        raise IdCeiling(table, cap, nxt)
    return nxt


def ranges(conn):
    """`me` 의 `ranges` — {표: [첫 번호, 상한]}. 첫 번호는 `init` 이 남긴 값(없으면 1)."""
    first = recorded_first_ids(conn)
    caps = ceilings()
    return {t: [first.get(t, 1), caps[t]] for t in teamrange.CEILINGS}


def head(conn):
    """일지의 마지막 순번(없으면 0)."""
    return conn.execute("SELECT COALESCE(MAX(seq), 0) FROM team_change").fetchone()[0]


# ── init ──────────────────────────────────────────────────────────────

def init(conn):
    """서버 DB 를 세운다 — 두 번 불러도 같다. 세대가 없으면 정하고, 사이트 `[server.first_ids]` 로 표마다 다음 번호를
    올리고(내려가지 않는다) 그 값을 남기며, 아이디 없는 씨앗 사람 행(`tracker._seed_people` 의 「나」)을 끈다.
    한 트랜잭션이다. 이미 남긴 시작 번호와 다른 값을 사이트가 적으면 ValueError — 데이터가 선 뒤 시작 번호를 바꾸면
    `me` 의 `ranges` 가 실제와 어긋난다. 한 일을 사전으로 돌려준다."""
    firsts = site_first_ids()
    done = {"epoch_new": False, "first_ids": {}, "seed_off": 0}
    with tx(conn):
        if not epoch(conn):
            tracker.setting_set(conn, EPOCH_KEY, secrets.token_hex(8))
            done["epoch_new"] = True
        recorded = recorded_first_ids(conn)
        clash = {t: (recorded[t], v) for t, v in firsts.items() if t in recorded and recorded[t] != v}
        if clash:
            raise ValueError("이미 남긴 시작 번호와 사이트 값이 다르다 — "
                             + ", ".join(f"{t}: 남긴 {a} · 사이트 {b}" for t, (a, b) in sorted(clash.items())))
        for table, value in sorted(firsts.items()):
            tracker.bump_next_id(conn, table, value, commit=False)
            recorded[table] = value
        if firsts or not tracker.setting_get(conn, FIRST_IDS_KEY, ""):
            tracker.setting_set(conn, FIRST_IDS_KEY, json.dumps(recorded, sort_keys=True))
        done["first_ids"] = dict(recorded)
        cur = conn.execute("UPDATE user SET disabled=1 WHERE kind='person' AND github_login='' AND disabled=0")
        done["seed_off"] = cur.rowcount
    done["epoch"] = epoch(conn)
    return done


def status(conn):
    """`watchdog-server status` 의 재료 — 읽기만 한다(`connect_ro` 연결을 받는다)."""
    def has(table):
        return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    caps = ceilings()
    first = recorded_first_ids(conn) if has("setting") else {}
    tables = {}
    for t in teamrange.CEILINGS:
        tables[t] = {"next": next_id(conn, t) if has(t) else None, "first": first.get(t, 1), "ceiling": caps[t]}
    people = [dict(r) for r in conn.execute(
        "SELECT id, kind, github_login, disabled, role FROM user ORDER BY id")] if has("user") else []
    return {"epoch": tracker.setting_get(conn, EPOCH_KEY, "") if has("setting") else "",
            "head": head(conn) if has("team_change") else 0,
            "tables": tables, "people": people}
