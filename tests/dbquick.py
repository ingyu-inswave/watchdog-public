"""시험이 새 DB 를 지을 때의 지름길(이슈 #20816) — 루트 conftest 가 켠다.

빈 DB 에 `tracker._prepare` 를 처음 돌리면 CPU 0.18초다. 뒤에 더한 칸 187개를 `ALTER TABLE` 로 하나씩 붙이고, SQLite 는 한 번 붙일
때마다 스키마를 처음부터 다시 읽는다. 시험은 저마다 새 DB 를 짓는다 — 12-29 표본 2,021건에서 시험 시간의 41% 가 이것이었다.

그래서 프로세스에서 한 번 진짜로 지은 뒤 그 결과의 `CREATE` 문장들(칸이 이미 다 든 것)을 적어 두고, 빈 DB 에는 그 문장들을 한 트랜잭션으로
먼저 깐다. **그 뒤에 진짜 `_prepare` 가 그대로 다시 돈다** — 씨앗 행과 시각, 플러그인 표는 지름길이 만들지 않는다. 지은 것이 같은지는
`tests/test_dbquick.py` 가 잰다.

지름길을 안 타는 것: 이미 무엇이든 든 DB, 표를 짓는 함수를 바꿔 끼운 시험(짓는 길 자체를 재는 시험이다), DB 문의 연결
(파일이 아니라 문에 말한다)."""
import os
import sqlite3

import tracker

_BUILDERS = ("_prepare", "_migrate", "_show_by_pc", "_add_launch_mode", "_backfill_pin_rank", "fill_asker")
_REAL = {name: getattr(tracker, name) for name in _BUILDERS}
_ensure = tracker._ensure_prepared
_made = []          # [(표 정의의 지문, [CREATE 문장])] — 시험이 정의를 바꾸면 하나 더 생긴다


def statements():
    """지금 표 정의로 진짜로 지은 DB 의 `CREATE` 문장들(만들어진 차례). 플러그인 표는 뺀다 — 진짜 `_prepare` 가 깐다."""
    want = tracker._schema_print()[:-1]
    for have, made in _made:
        if have == want:
            return made
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(tracker.SCHEMA)
        tracker._migrate(conn)
        tracker._show_by_pc(conn)
        conn.executescript(tracker.JOURNAL_SCHEMA)
        made = [r[0] for r in conn.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'"
                                           " ORDER BY rowid")]
    finally:
        conn.close()
    _made.append((want, made))
    return made


def usable(conn, p):
    """빈 파일은 파일 크기로 먼저 거른다 — 문장을 하나 더 돌리면 화면의 문장 수를 세는 시험(`test_db_opens`)이 흔들린다."""
    try:
        if os.path.getsize(p):
            return False
    except (OSError, TypeError):        # `:memory:` 는 파일이 아니다
        return False
    return isinstance(conn, sqlite3.Connection) and all(getattr(tracker, n) is f for n, f in _REAL.items())


def _empty(conn):
    return conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0


def ensure_prepared(conn, p, key=None):
    """`tracker._ensure_prepared` 와 같은 약속. 잠금 오류도 그대로 던진다 — `tracker.connect` 가 처음부터 다시 한다."""
    if usable(conn, p):
        made = statements()
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("BEGIN IMMEDIATE")
        try:
            if _empty(conn):            # 잠금 안에서 다시 본다 — 다른 프로세스가 먼저 지었으면 손대지 않는다
                # 지운 DB 의 inode 를 이 파일이 물려받았을 수 있다. 여기서 지은 DB 는 번호(`schema_version`)가 늘 같아, 앞 DB 의 점검 기록이 남아
                # 있으면 진짜 `_prepare` 가 건너뛰어져 씨앗 행이 빠진다.
                with tracker._PREPARED_LOCK:
                    tracker._PREPARED.pop(key or tracker._file_key(p), None)
                for sql in made:
                    conn.execute(sql)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    return _ensure(conn, p, key)


def install():
    tracker._ensure_prepared = ensure_prepared
