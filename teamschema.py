"""팀 사본 동기화의 표와 트리거(이슈 #2294 판 C 3.3) — 합류한 콘솔에만 깐다, 서버 DB 에는 깔리지 않는다.

보낼 칸(`sync_outbox`)은 SQLite 트리거가 채운다. `tracker` 밖에서 이슈 표들을 날 SQL 로 고치는 자리가 많고 다른
프로세스(배치·tick·머지 워커)도 쓰므로, 함수마다 보내기를 심으면 다음에 생기는 쓰기가 조용히 빠진다(본문 색인
일지 `search_journal` 과 같은 까닭). 트리거 조건은 합류 때 받은 서버 번호대를 **숫자로 박아** 짓는다 — 개인
번호대 이슈의 쓰기는 보낼 칸에 오지 못한다(3.11 「새지 않게」 첫 겹).

모든 트리거에는 `NOT EXISTS (SELECT 1 FROM sync_applying)` 가 붙는다. 받기와 서버 먼저 넣기는 자기 트랜잭션 안에서만
그 표에 한 행을 넣었다 지운다(`applying`) — 다른 연결은 커밋 전의 그 행을 보지 못하므로 메아리 보내기가 생기지 않고,
다른 연결의 쓰기는 막히지 않는다. 그래서 표지 안에서는 커밋하는 함수(`tracker.add_log` 같은)를 부르지 않는다.

트리거 이름은 모두 `team_` 로 시작한다 — `install` 은 그 머리의 트리거를 모두 지우고 새로 깐다(떠날 때의 읽기 전용
갈아 끼우기도 같은 길이다, 3.12).

맨 위에서는 표준 라이브러리만 싣는다."""
import contextlib
import sqlite3

SHARED_ISSUE_FIELDS = ("title", "body", "state", "prio", "kind", "size", "tags", "due", "end_kind", "owner",
                       "launch_model", "launch_effort", "parent_id", "assignee")

TRIGGER_PREFIX = "team_"
GUARD_MSG = "팀 이슈의 기록은 서버에 지우기가 없어 고치지 않는다"
READONLY_MSG = "팀을 떠난 콘솔이다 — 팀 사본은 읽기 전용이다(watchdog team join 으로 다시 합류)"

# 떠난 콘솔이 막는 고치기 칸 — 함께 쓰는 칸만(8절 갈림 ②). 결정의 notified_at·deferred_at 같은 각자 칸은 떠난 뒤에도 쓰인다.
RO_UPDATE_COLS = {
    "issue_log": ("text",),
    "issue_decision": ("state", "answer", "answer_opt", "answered_at", "answered_by", "carried_to"),
    "issue_report": ("title",),
    "issue_file": ("note", "evidence"),
    "human_todo": ("done_at",),
    "issue_dep": ("proposed",),
}

# 팀 작업(이슈 #20223 판 3) — 서버 `tjob` 행 사본. 일지가 싣는 칸은 받기가, 지금 상태 셋(`running_since`·`run_now_at`·
# `overdue_slot`)은 배치 tick 의 목록 읽기(`teamjobs.refresh`)가 채운다. `schedules` 는 JSON 글이다.
TJOB_SQL = """
CREATE TABLE IF NOT EXISTS team_tjob (
  id INTEGER PRIMARY KEY, repo_key TEXT NOT NULL DEFAULT '', job_key TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL DEFAULT '', unit TEXT NOT NULL DEFAULT '', timeout_s INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '', enabled INTEGER NOT NULL DEFAULT 1,
  last_result TEXT, last_at TEXT, prev_result TEXT, schedules TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT '',
  running_since TEXT, run_now_at TEXT, overdue_slot TEXT);
"""

# 팀원 요청(이슈 #20494 판 2) — 서버 `ask` 행 사본(`team_ask`, 일지가 싣는 칸 그대로, JSON 칸은 글)과 이 콘솔의 장부 둘.
# `ask_wait` 는 요청을 올린 세션이 답을 기다리는 줄(`ask_id` 는 보낸 뒤, `draft_id` 는 보내기 전 — 이슈마다 한 줄),
# 초안 줄(`ask_id` 비어 있음)은 UNIQUE(ask_id, issue_id) 에 안 걸려(NULL 은 서로 다르다) 부분 유일 색인으로 따로 막는다.
# `ask_notice` 는 기한 알림을 이미 낸 표시다. 둘은 서버가 모르는 이 콘솔 몫이라 일지에 안 실린다.
# `ask_draft_run` 은 답 초안 세션 한 판의 기록이다(판 3, `askdraft`) — `how` manual·auto, `state` queued·running·done·error·dropped.
# `started` 는 queued 면 넣은 때, running 부터는 실제로 띄운 때다. 이것도 이 콘솔 몫이다.
ASK_SQL = """
CREATE TABLE IF NOT EXISTS team_ask (
  issue_id INTEGER PRIMARY KEY, from_login TEXT NOT NULL DEFAULT '', to_login TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT '', due_at TEXT NOT NULL DEFAULT '', back_count INTEGER NOT NULL DEFAULT 0,
  items TEXT NOT NULL DEFAULT '[]', visible TEXT NOT NULL DEFAULT 'all', viewers TEXT NOT NULL DEFAULT '[]',
  sent_at TEXT NOT NULL DEFAULT '', turned_at TEXT NOT NULL DEFAULT '', files TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS ask_wait (
  ask_id INTEGER, draft_id INTEGER, issue_id INTEGER NOT NULL, created TEXT NOT NULL,
  UNIQUE(ask_id, issue_id));
CREATE INDEX IF NOT EXISTS idx_ask_wait_ask ON ask_wait(ask_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_ask_wait_draft ON ask_wait(draft_id, issue_id) WHERE ask_id IS NULL;
CREATE TABLE IF NOT EXISTS ask_notice (
  issue_id INTEGER NOT NULL, kind TEXT NOT NULL, due_at TEXT NOT NULL, at TEXT NOT NULL,
  PRIMARY KEY (issue_id, kind, due_at));
CREATE TABLE IF NOT EXISTS ask_draft_run (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ask_id INTEGER NOT NULL, turned_at TEXT NOT NULL DEFAULT '',
  how TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', state TEXT NOT NULL, started TEXT NOT NULL DEFAULT '',
  ended TEXT NOT NULL DEFAULT '', cost_usd REAL, duration_ms INTEGER, error TEXT NOT NULL DEFAULT '',
  draft_rev INTEGER, from_login TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_ask_draft_run_ask ON ask_draft_run(ask_id, id);
CREATE INDEX IF NOT EXISTS idx_ask_draft_run_state ON ask_draft_run(state, id);
"""

ASK_TABLES = ("team_ask", "ask_wait", "ask_notice", "ask_draft_run")   # `ASK_SQL` 이 세우는 표 — 떠날 때(`teamsync._purge`) 비운다

TABLES_SQL = """
CREATE TABLE IF NOT EXISTS sync_outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL,
  entity TEXT NOT NULL, row_id INTEGER NOT NULL, issue_id INTEGER NOT NULL,
  fields TEXT NOT NULL DEFAULT '', op_id TEXT NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'pending',
  tries INTEGER NOT NULL DEFAULT 0, next_try TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '', done_at TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_outbox_state ON sync_outbox(state, issue_id, id);
CREATE TABLE IF NOT EXISTS sync_applying (tx TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS team_pending (
  issue_id INTEGER PRIMARY KEY, at TEXT NOT NULL, op_id TEXT NOT NULL, body TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'wait', new_id INTEGER, error TEXT NOT NULL DEFAULT '',
  confirmed TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS team_person (
  login TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', disabled INTEGER NOT NULL DEFAULT 0, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS team_fetch (
  kind TEXT NOT NULL, id INTEGER NOT NULL, issue_id INTEGER NOT NULL, sha256 TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'wait', tries INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (kind, id));
CREATE TABLE IF NOT EXISTS team_conflict (
  kind TEXT NOT NULL, key TEXT NOT NULL, rule TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL, PRIMARY KEY (kind, key));
""" + TJOB_SQL + ASK_SQL

NOT_APPLYING = "NOT EXISTS (SELECT 1 FROM sync_applying)"
_NOW = "strftime('%Y-%m-%dT%H:%M:%S','now','localtime')"   # tracker._now() 꼴


def ensure_tables(conn):
    """판 C 의 표(여섯 + 팀 작업 `team_tjob` + 팀원 요청 넷) — 있으면 그대로(`IF NOT EXISTS`). `executescript` 라 열린 트랜잭션은 먼저
    커밋된다. 옛 `team_pending` 에는 `confirmed` 칸을 더한다(`ensure_confirmed`)."""
    conn.executescript(TABLES_SQL)
    ensure_confirmed(conn)


def ensure_tjob(conn):
    """이미 합류한 콘솔에 `team_tjob` 을 더한다(이슈 #20223 판 3) — 합류(`ensure_tables`)는 다시 돌지 않아 `tracker._migrate` 가
    점검 때마다 부른다. 합류 안 한 DB(`team_pending` 없음)나 표가 이미 있으면 읽기만 하고 끝난다(정착한 접속은 쓰지 않는다)."""
    have = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('team_pending','team_tjob')")}
    if "team_pending" not in have or "team_tjob" in have:
        return
    conn.executescript(TJOB_SQL)


def ensure_ask(conn):
    """이미 합류한 콘솔에 팀원 요청 표(`ASK_SQL`)를 더한다(이슈 #20494 판 2·3) — `ensure_tjob` 과 같은 조건이다. 합류했고 판마다 처음
    더한 표(판 2 `team_ask`, 판 3 `ask_draft_run`) 가운데 하나가 없을 때만 쓴다 — 판 2 에서 합류한 콘솔은 `team_ask` 는 있고
    `ask_draft_run` 만 없다. `IF NOT EXISTS` 라 있는 표는 그대로다. `tracker._migrate` 가 `ensure_tjob` 다음에 점검 때마다 부른다."""
    have = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('team_pending','team_ask','ask_draft_run')")}
    if "team_pending" not in have or {"team_ask", "ask_draft_run"} <= have:
        return
    conn.executescript(ASK_SQL)


def ensure_confirmed(conn):
    """옛 `team_pending` 에 `confirmed` 칸(이슈 #20080 — 사람이 확인한 줄)을 더한다. 표가 없으면(합류 안 함) 아무것도 안 한다.
    합류(`ensure_tables`)는 한 번만 돌아 이미 합류한 콘솔은 거기를 다시 지나지 않는다 — 그래서 `tracker._migrate` 가 점검 때마다
    부른다. 칸이 이미 있으면 읽기만 하고 끝난다(정착한 접속은 쓰지 않는다). 남이 방금 더한 `duplicate column` 은 넘어간다."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(team_pending)")}
    if not cols or "confirmed" in cols:
        return
    try:
        conn.execute("ALTER TABLE team_pending ADD COLUMN confirmed TEXT NOT NULL DEFAULT ''")
    except sqlite3.OperationalError as e:
        if "duplicate column" not in str(e).lower():
            raise


def _in(col, rng):
    return f"({col} BETWEEN {int(rng[0])} AND {int(rng[1])})"


def _ob(entity, row, iid, fields="''"):
    return (f"INSERT INTO sync_outbox(at, entity, row_id, issue_id, fields)"
            f" VALUES ({_NOW}, '{entity}', {row}, {iid}, {fields});")


def _drop_ob(entities, row):
    ents = ",".join(f"'{e}'" for e in entities)
    return f"DELETE FROM sync_outbox WHERE entity IN ({ents}) AND row_id={row} AND state<>'done';"


def trigger_sql(ranges, *, readonly=False):
    """`team_` 트리거의 `CREATE TRIGGER` 글 목록 — 순수(글만 짓는다). `ranges` 는 `{표: (첫, 상한)}`.
    번호는 `int()` 를 지나 박히므로 설정 글이 SQL 로 새지 않는다. 칸 목록·조건이 spec 3.3 표의 줄마다 한 트리거다."""
    R = {t: tuple(ranges[t]) for t in ranges}
    team = lambda col: _in(col, R["issue"])
    server_row = lambda table, col: _in(col, R[table])            # 서버에 간 행(서버 번호)
    temp_row = lambda table, col: f"({col} > {int(R[table][1])})"  # 아직 안 간 임시 행
    out = []

    def trig(name, event, cond, body):
        out.append(f"CREATE TRIGGER {TRIGGER_PREFIX}{name} {event} FOR EACH ROW"
                   f" WHEN {cond} AND {NOT_APPLYING} BEGIN {body} END")

    abort = lambda msg: f"SELECT RAISE(ABORT, '{msg}');"
    shared_changed = " OR ".join(f"OLD.{f} IS NOT NEW.{f}" for f in SHARED_ISSUE_FIELDS)
    if readonly:
        # 떠난 콘솔(3.12) — 함께 쓰는 칸 고치기와 팀 이슈의 덧붙이기·지우기를 모두 막는다.
        # 각자 칸(rank·pinned …)은 막지 않는다(8절 갈림 ②).
        trig("ro_issue_upd", "BEFORE UPDATE ON issue", f"{team('NEW.id')} AND ({shared_changed})", abort(READONLY_MSG))
        trig("ro_issue_del", "BEFORE DELETE ON issue", team("OLD.id"), abort(READONLY_MSG))
        for t in ("issue_log", "issue_decision", "issue_report", "issue_file", "human_todo", "issue_commit",
                  "issue_project", "issue_dep"):
            for ev, ref in (("INSERT", "NEW"), ("DELETE", "OLD")):
                trig(f"ro_{t}_{ev.lower()}", f"BEFORE {ev} ON {t}", team(f"{ref}.issue_id"), abort(READONLY_MSG))
        # 고치기는 함께 쓰는 칸만 막는다 — 결정의 notified_at·deferred_at 같은 각자 칸은 떠난 뒤에도 쓰인다
        for t, cols in RO_UPDATE_COLS.items():
            changed = " OR ".join(f"OLD.{c} IS NOT NEW.{c}" for c in cols)
            trig(f"ro_{t}_update", f"BEFORE UPDATE OF {','.join(cols)} ON {t}",
                 f"{team('NEW.issue_id')} AND ({changed})", abort(READONLY_MSG))
        return out
    fields = " || ".join(f"CASE WHEN OLD.{f} IS NOT NEW.{f} THEN '{f},' ELSE '' END" for f in SHARED_ISSUE_FIELDS)
    trig("issue_upd", "AFTER UPDATE ON issue", f"{team('NEW.id')} AND ({shared_changed})",
         _ob("issue", "NEW.id", "NEW.id", f"rtrim({fields}, ',')"))
    trig("log_ins", "AFTER INSERT ON issue_log", team("NEW.issue_id"), _ob("log", "NEW.id", "NEW.issue_id"))
    trig("dec_ins", "AFTER INSERT ON issue_decision", team("NEW.issue_id"), _ob("decision", "NEW.id", "NEW.issue_id"))
    trig("dec_ans", "AFTER UPDATE OF state ON issue_decision",
         f"{team('NEW.issue_id')} AND OLD.state='open' AND NEW.state='answered'",
         _ob("decision_answer", "NEW.id", "NEW.issue_id"))
    trig("dec_state", "AFTER UPDATE ON issue_decision",
         f"{team('NEW.issue_id')} AND ((OLD.state IS NOT NEW.state AND NEW.state IN ('expired','dropped','carried'))"
         f" OR OLD.carried_to IS NOT NEW.carried_to)",
         _ob("decision_state", "NEW.id", "NEW.issue_id"))
    trig("report_ins", "AFTER INSERT ON issue_report", team("NEW.issue_id"), _ob("report", "NEW.id", "NEW.issue_id"))
    trig("file_ins", "AFTER INSERT ON issue_file", team("NEW.issue_id"), _ob("file", "NEW.id", "NEW.issue_id"))
    trig("file_meta", "AFTER UPDATE ON issue_file",
         f"{team('NEW.issue_id')} AND (OLD.note IS NOT NEW.note OR OLD.evidence IS NOT NEW.evidence)",
         _ob("file_meta", "NEW.id", "NEW.issue_id"))
    trig("todo_upd", "AFTER UPDATE ON human_todo", f"{team('NEW.issue_id')} AND OLD.done_at IS NOT NEW.done_at",
         _ob("todo", "NEW.id", "NEW.issue_id"))
    trig("commit_ins", "AFTER INSERT ON issue_commit", team("NEW.issue_id"), _ob("commit", "NEW.id", "NEW.issue_id"))
    for ev, ref in (("INSERT", "NEW"), ("DELETE", "OLD")):
        trig(f"proj_{ev.lower()}", f"AFTER {ev} ON issue_project", team(f"{ref}.issue_id"),
             _ob("issue_projects", f"{ref}.issue_id", f"{ref}.issue_id"))
        trig(f"dep_{ev.lower()}", f"AFTER {ev} ON issue_dep", team(f"{ref}.issue_id"),
             _ob("issue_deps", f"{ref}.issue_id", f"{ref}.issue_id"))
    trig("dep_upd", "AFTER UPDATE OF proposed ON issue_dep",
         f"{team('NEW.issue_id')} AND OLD.proposed IS NOT NEW.proposed",
         _ob("issue_deps", "NEW.issue_id", "NEW.issue_id"))
    # 두 번째 그물 — 서버에 간 행의 지우기·되돌리기(3.3). 첫 그물은 Task 9 의 함수 거절이다.
    trig("g_issue_del", "BEFORE DELETE ON issue", team("OLD.id"), abort(GUARD_MSG))
    for t in ("issue_log", "issue_decision", "issue_report", "issue_file"):
        trig(f"g_{t}_del", f"BEFORE DELETE ON {t}", f"{team('OLD.issue_id')} AND {server_row(t, 'OLD.id')}",
             abort(GUARD_MSG))
    trig("g_log_upd", "BEFORE UPDATE OF text ON issue_log",
         f"{team('OLD.issue_id')} AND {server_row('issue_log', 'OLD.id')} AND OLD.text IS NOT NEW.text", abort(GUARD_MSG))
    trig("g_dec_reopen", "BEFORE UPDATE OF state ON issue_decision",
         f"{team('OLD.issue_id')} AND {server_row('issue_decision', 'OLD.id')} AND OLD.state<>'open' AND NEW.state='open'",
         abort(GUARD_MSG))
    # 임시 행을 지우면 그 행의 보낼 칸 줄도 지운다
    for t, ents in (("issue_log", ("log",)), ("issue_decision", ("decision", "decision_answer", "decision_state")),
                    ("issue_report", ("report",)), ("issue_file", ("file", "file_meta")), ("issue_commit", ("commit",))):
        trig(f"c_{t}_del", f"AFTER DELETE ON {t}", f"{team('OLD.issue_id')} AND {temp_row(t, 'OLD.id')}",
             _drop_ob(ents, "OLD.id"))
    return out


def _team_trigger_names(conn):
    return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND substr(name, 1, ?) = ?",
                                       (len(TRIGGER_PREFIX), TRIGGER_PREFIX))]


def _drop_all(conn):
    for name in _team_trigger_names(conn):
        conn.execute(f'DROP TRIGGER IF EXISTS "{name}"')


@contextlib.contextmanager
def _tx(conn):
    """열린 트랜잭션이 없으면 `BEGIN IMMEDIATE` — 끝에 커밋, 예외면 되돌리고 다시 던진다."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def install(conn, ranges, *, readonly=False):
    """`team_` 트리거를 모두 지우고 `trigger_sql(ranges, readonly=)` 을 깐다 — 한 트랜잭션이라 중간에 트리거가 빈
    틈이 다른 연결에 보이지 않는다. 두 번 불러도 같다(갈아 끼우기)."""
    sqls = trigger_sql(ranges, readonly=readonly)
    with _tx(conn):
        _drop_all(conn)
        for sql in sqls:
            conn.execute(sql)


def drop_triggers(conn):
    """`team_` 트리거를 모두 걷는다(표는 그대로)."""
    with _tx(conn):
        _drop_all(conn)


def mark_applying(conn, label):
    """표지를 세운다 — 커밋하지 않는다(호출자의 트랜잭션 안에서만 부른다)."""
    conn.execute("INSERT INTO sync_applying(tx) VALUES(?)", (str(label),))


def unmark_applying(conn):
    """표지를 지운다 — 커밋하지 않는다."""
    conn.execute("DELETE FROM sync_applying")


class ApplyingCommitted(RuntimeError):
    """`applying` 몸통이 커밋했다 — 표지가 다른 연결에 보였던 동안 그쪽 쓰기가 보낼 칸에서 빠졌을 수 있다."""


_COMMITTED_MSG = "applying 안에서 커밋했다 — 몸통은 커밋하지 않는 쓰기(날 SQL·commit=False)만 써야 한다"


def _marker_count(conn):
    return conn.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0]


@contextlib.contextmanager
def applying(conn, label):
    """받기·서버 먼저 넣기의 쓰기 묶음 — 안의 쓰기는 보낼 칸에 오지 않는다(메아리 없음).

    열린 트랜잭션이 없으면 `BEGIN IMMEDIATE` 로 열고, 표지 넣기 → 몸통 → 표지 지우기 → 커밋. 예외면 되돌리고 다시
    던진다(표지도 함께 사라진다). **몸통에서 커밋하지 마라** — 커밋된 표지는 다른 연결에도 보여 그쪽 쓰기까지
    보낼 칸에서 빠진다. 그래서 두 겹을 둔다.

    ① 몸통 뒤에 트랜잭션이 아직 열려 있고 표지가 한 행인지 본다. 아니면 `ApplyingCommitted` 로 크게 넘어진다.
       몸통이 예외로 끝났는데 되돌린 뒤에도 표지가 남아 있으면(커밋된 것이다) 같은 오류를 원래 예외에 이어 던진다.
       커밋 뒤 다른 쓰기로 트랜잭션이 다시 열렸으면 ①은 못 알아챈다 — ②가 남은 표지를 치운다.
    ② 어느 길로 나가든 끝에 표지가 남아 있으면 지우고 커밋한다 — 커밋된 표지가 이 문맥보다 오래 살지 못한다
       (살아 있으면 모든 연결·프로세스의 `team_` 트리거가 꺼진다)."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    try:
        mark_applying(conn, label)
        try:
            yield conn
        except BaseException as exc:
            conn.rollback()
            if _marker_count(conn):
                raise ApplyingCommitted(_COMMITTED_MSG) from exc
            raise
        if not conn.in_transaction or _marker_count(conn) != 1:
            conn.rollback()
            raise ApplyingCommitted(_COMMITTED_MSG)
        unmark_applying(conn)
        conn.commit()
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        if _marker_count(conn):
            unmark_applying(conn)
            conn.commit()
