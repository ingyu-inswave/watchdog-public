"""세션이 사는 PC 칸(이슈 #20676 판 3) — 다섯 표의 이행, 물려받기와 찾기. 빈 글은 관제소 PC 다."""
import os
import signal
import sqlite3
import subprocess
import sys
import threading

import pytest

import dbdoor
import showreg
import teamschema
import tracker
from test_dbdoor import door, make, short  # noqa: F401 — 문 픽스처

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLES = ("issue_session", "bg_launch", "launch_sched", "merge_request", "show")

# 이 칸이 생기기 바로 앞(0845b0dea) DB 에 저장된 정의에 #20701 의 두 칸을 더한 것.
OLD = """
CREATE TABLE issue_session (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL, tmux TEXT NOT NULL,
  claude_sid TEXT NOT NULL DEFAULT '', created TEXT NOT NULL,
  bg_id TEXT NOT NULL DEFAULT '',
  auto_next INTEGER NOT NULL DEFAULT 0,
  ctx_max INTEGER NOT NULL DEFAULT 70,
  model TEXT NOT NULL DEFAULT '',
  effort TEXT NOT NULL DEFAULT '',
  skip_perms INTEGER NOT NULL DEFAULT 0,
  perm_mode TEXT NOT NULL DEFAULT '', notify INTEGER NOT NULL DEFAULT 0, verdict TEXT NOT NULL DEFAULT '', verdict_at TEXT,
  verdict_note TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL DEFAULT 'launch', attached_at TEXT NOT NULL DEFAULT '',
  user_id INTEGER, executor_id TEXT NOT NULL DEFAULT '', keep INTEGER DEFAULT 0, launch_by TEXT NOT NULL DEFAULT '',
  driver TEXT NOT NULL DEFAULT '');
CREATE TABLE bg_launch (
  bg_id TEXT PRIMARY KEY, at TEXT NOT NULL, via TEXT NOT NULL DEFAULT '',
  driver TEXT NOT NULL DEFAULT '');
CREATE TABLE launch_sched (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL,
  at TEXT NOT NULL,
  prompt TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL DEFAULT 'opus',
  effort TEXT NOT NULL DEFAULT '-',
  ctx_max INTEGER NOT NULL DEFAULT 70,
  auto_next INTEGER NOT NULL DEFAULT 0,
  skip_perms INTEGER NOT NULL DEFAULT 0,
  perm_mode TEXT NOT NULL DEFAULT '',
  notify INTEGER NOT NULL DEFAULT 0,
  created TEXT NOT NULL,
  fired_at TEXT,
  result TEXT NOT NULL DEFAULT '',
  canceled_at TEXT);
CREATE TABLE merge_request (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL,
  repo TEXT NOT NULL DEFAULT 'edge',
  branch TEXT NOT NULL,
  base TEXT NOT NULL DEFAULT 'develop',
  green TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'waiting',
  detail TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL, updated TEXT NOT NULL, executor TEXT NOT NULL DEFAULT 'local', work_id INTEGER, requested_by INTEGER,
  submission INTEGER, head_sha TEXT NOT NULL DEFAULT '', pan INTEGER NOT NULL DEFAULT 0, bump INTEGER NOT NULL DEFAULT 0,
  bumped_at TEXT NOT NULL DEFAULT '', bumped_by TEXT NOT NULL DEFAULT '', pack TEXT NOT NULL DEFAULT '',
  bundle INTEGER NOT NULL DEFAULT 0);
CREATE TABLE show (
  key TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  target TEXT NOT NULL UNIQUE,
  workdir TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  issue INTEGER,
  session TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL,
  last_opened TEXT NOT NULL DEFAULT '',
  pid INTEGER NOT NULL DEFAULT 0,
  sub TEXT NOT NULL DEFAULT '');
INSERT INTO issue_session(issue_id, tmux, claude_sid, created, bg_id, origin, driver) VALUES
  (1, 'a', 'sid-a', 't1', 'aaaaaaaa', 'launch', 'api'), (1, 'b', '', 't2', 'bbbbbbbb', 'attach', ''), (2, 'c', '', 't3', '', 'launch', '');
INSERT INTO bg_launch VALUES ('aaaaaaaa', 't1', 'issue', 'api'), ('cccccccc', 't2', 'batch', '');
INSERT INTO launch_sched(issue_id, at, prompt, created) VALUES (1, '2099-01-01T00:00', '글', 't'), (2, '2099-01-02T00:00', '', 't');
INSERT INTO merge_request(issue_id, repo, branch, created, updated, pan, bumped_by) VALUES (1, 'edge', 'x', 't', 't', 3, '나');
INSERT INTO show VALUES ('k2', 'port', 'http://127.0.0.1:1', '/w', '이름', 7, 's', 't2', 't9', 42, 'a/b?c=1'),
  ('k1', 'folder', '/w/두 칸', '', '', NULL, '', 't1', '', 0, '');
"""


@pytest.fixture
def old(tmp_path):
    """(자리, 표마다의 행) — 핵심 표는 지금 코드가 깔고 다섯 표만 옛 꼴로 되돌린 DB."""
    p = str(tmp_path / "old.db")
    tracker.connect(p).close()
    c = sqlite3.connect(p)
    c.executescript("".join(f"DROP TABLE {t};" for t in TABLES) + OLD)
    c.commit()
    rows = _rows(c)
    c.close()
    assert all(rows.values())
    return p, rows


def _rows(c, cut=False):
    """표마다의 행을 넣은 차례로. `cut` 이면 맨 끝 칸(`pc`)을 뗀다."""
    return {t: [tuple(r)[:-1] if cut else tuple(r) for r in c.execute(f"SELECT * FROM {t} ORDER BY rowid")] for t in TABLES}


def _cols(c, t):
    return [tuple(r)[1:] for r in c.execute(f"PRAGMA table_info({t})")]


def _uniq(c):
    return sorted(",".join(r[0] for r in c.execute("SELECT name FROM pragma_index_info(?)", (i[1],)))
                  for i in c.execute("PRAGMA index_list(show)").fetchall() if i[2])


def _moved(p, rows):
    """이행이 끝났나 — 행과 값이 그대로이고 새 칸은 비었다."""
    c = sqlite3.connect(p)
    try:
        assert _rows(c, cut=True) == rows
        for t in TABLES:
            assert {r[0] for r in c.execute(f"SELECT pc FROM {t}")} == {""}
        assert _uniq(c) == ["key", "target"]
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        c.close()


def _forget(monkeypatch):
    monkeypatch.setattr(tracker, "_PREPARED", {})       # 다른 프로세스처럼 처음부터 점검한다


def test_old_db_keeps_rows_and_second_run_writes_nothing(old, monkeypatch):
    p, rows = old
    tracker.connect(p).close()
    _moved(p, rows)
    _forget(monkeypatch)
    c = tracker.connect(p)
    before = tracker._schema_version(c)
    c.close()
    _forget(monkeypatch)
    c = tracker.connect(p)
    assert tracker._schema_version(c) == before and c.total_changes == 0
    c.close()
    _moved(p, rows)


def test_old_and_new_db_have_the_same_tables(old, tmp_path):
    a, b = tracker.connect(old[0]), tracker.connect(str(tmp_path / "new.db"))
    try:
        for t in TABLES:
            assert _cols(a, t) == _cols(b, t), t
            assert _cols(a, t)[-1] == ("pc", "TEXT", 1, "''", 0), t
        assert _uniq(a) == _uniq(b)
    finally:
        a.close()
        b.close()


KILL = """
import os, signal, sqlite3, sys
import tracker
class C(sqlite3.Connection):
    def execute(self, sql, *a):
        if sql.startswith(sys.argv[2]):
            os.kill(os.getpid(), signal.SIGKILL)
        return super().execute(sql, *a)
tracker.connect(sys.argv[1], factory=C)
"""


@pytest.mark.parametrize("at", ["ALTER TABLE show ADD COLUMN pc", "ALTER TABLE merge_request ADD COLUMN pc"])
def test_killed_midway_is_finished_by_the_next_open(old, at):
    p, rows = old
    r = subprocess.run([sys.executable, "-c", KILL, p, at], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == -signal.SIGKILL, r.stderr
    c = sqlite3.connect(p)
    c.row_factory = sqlite3.Row
    assert [r["key"] for r in c.execute("SELECT key FROM show ORDER BY rowid")] == ["k2", "k1"]     # 죽은 채로도 행은 있다
    c.close()
    tracker.connect(p).close()
    _moved(p, rows)


def test_many_open_at_once(old, monkeypatch):
    p, rows = old
    monkeypatch.setattr(tracker, "_PREPARED", {})
    gate, bad = threading.Barrier(6), []

    def run():
        gate.wait()
        try:
            tracker.connect(p).close()
        except Exception as e:      # noqa: BLE001 — 스레드 밖으로 옮긴다
            bad.append(e)
    ts = [threading.Thread(target=run) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert bad == []
    _moved(p, rows)


def test_migrates_through_the_door(old, door, monkeypatch):  # noqa: F811
    p, rows = old
    _forget(monkeypatch)
    c = tracker.connect(p)
    assert isinstance(c, dbdoor.Conn)
    assert tracker.pc_of_session(c, bg="aaaaaaaa") == ""
    c.close()
    _moved(p, rows)


# 이 칸 앞(0845b0dea) 코드의 INSERT 문 그대로 — 되돌린 배포나 아직 안 다시 뜬 콘솔이 이행된 DB 에 쓴다.
OLD_INSERTS = (
    ("issue_session", "INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,"
     "auto_next,ctx_max,model,effort,skip_perms,notify,perm_mode,origin,"
     "user_id,executor_id,launch_by,driver)"
     " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
     (9, "t", "", "t", "99999999", 0, 70, "", "", 0, 0, "", "launch", None, "", "", "")),
    ("issue_session", "INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,"
     "origin,attached_at,driver) VALUES(?,?,?,?,?,?,?,?)",
     (9, "t", "", "t", "88888888", "attach", "t", "")),
    ("bg_launch", "INSERT OR IGNORE INTO bg_launch(bg_id,at,via,driver) VALUES(?,?,?,?)", ("99999999", "t", "", "")),
    ("launch_sched", "INSERT INTO launch_sched(issue_id,at,prompt,model,effort,ctx_max,"
     "auto_next,skip_perms,notify,perm_mode,created)"
     " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
     (9, "2099-01-01T00:00", "", "opus", "-", 70, 0, 0, 0, "", "t")),
    ("merge_request", "INSERT INTO merge_request(issue_id,repo,branch,base,green,state,"
     "detail,created,updated,head_sha,pan) VALUES(?,?,?,?,?,'waiting','',?,?,?,?)",
     (9, "r", "one", "main", "g", "t", "t", "", 0)),
    ("merge_request", "INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated,"
     "executor,requested_by,pan) VALUES(?,?,?,?,?,'waiting','',?,?,?,?,?)",
     (9, "r", "two", "main", "g", "t", "t", "e", 1, 0)),
    ("show", "INSERT INTO show(key, kind, target, workdir, title, issue, session, created, pid, sub)"
     " VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(target) DO NOTHING",
     ("k9", "folder", "/w/새 자리", "", "", None, "", "t", 0, "")),
)


def test_old_inserts_work_on_a_migrated_db(old):
    c = tracker.connect(old[0])
    try:
        for t, sql, args in OLD_INSERTS:
            cur = c.execute(sql, args)
            assert cur.rowcount == 1, sql
            assert c.execute(f"SELECT pc FROM {t} WHERE rowid=?", (cur.lastrowid,)).fetchone()[0] == "", sql
        t, sql, args = OLD_INSERTS[-1]
        assert c.execute(sql, args).rowcount == 0          # 있던 대상은 그대로 둔다
    finally:
        c.close()


@pytest.fixture
def conn(tmp_path):
    c = tracker.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _by_pc(conn):
    """`show` 를 유일함이 `(pc, target)` 인 꼴로 손으로 다시 짓는다 — 뒤의 배포가 바꿀 꼴이다."""
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='show'").fetchone()[0]
    sql = sql.replace("target TEXT NOT NULL UNIQUE", "target TEXT NOT NULL")
    conn.execute("DROP TABLE show")
    conn.execute(sql[:sql.rindex(")")] + ", UNIQUE(pc, target))")
    conn.commit()
    assert _uniq(conn) == ["key", "pc,target"]


@pytest.mark.parametrize("by_pc", [False, True], ids=["target", "pc-target"])
def test_register_on_both_shapes(conn, tmp_path, monkeypatch, by_pc):
    if by_pc:
        _by_pc(conn)
    monkeypatch.setattr(showreg, "check_folder", lambda t: t)
    d, now = str(tmp_path), tracker._now()
    row, existing = showreg.register(conn, d, issue=None, title="처음", session="", now=now)
    assert (existing, row["pc"], row["title"]) == (False, "", "처음")
    again, existing = showreg.register(conn, d, issue=5, title="새 이름", session="", now=now)
    assert (existing, again["key"], again["title"], again["issue"]) == (True, row["key"], "새 이름", 5)
    assert conn.execute("SELECT COUNT(*) FROM show").fetchone()[0] == 1


def test_same_target_stands_on_two_pcs(conn):
    _by_pc(conn)
    put = "INSERT INTO show(key, kind, target, created, pc) VALUES(?, 'port', 'http://127.0.0.1:1', 't', ?)"
    conn.execute(put, ("a", ""))
    conn.execute(put, ("b", "lg"))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(put, ("c", "lg"))
    assert showreg.find_target(conn, "http://127.0.0.1:1")["key"] == "a"
    assert showreg.find_target(conn, "http://127.0.0.1:1", "lg")["key"] == "b"
    assert showreg.find_target(conn, "http://127.0.0.1:1", "x1") is None


def test_register_leaves_the_other_pcs_row_alone(conn, tmp_path, monkeypatch):
    _by_pc(conn)
    monkeypatch.setattr(showreg, "check_folder", lambda t: t)
    d, now = str(tmp_path), tracker._now()
    conn.execute("INSERT INTO show(key, kind, target, title, created, pc) VALUES('far', 'folder', ?, '저쪽', ?, 'lg')", (d, now))
    row, existing = showreg.register(conn, d, issue=None, title="이쪽", session="", now=now)
    assert (existing, row["pc"], row["title"]) == (False, "", "이쪽")
    again, existing = showreg.register(conn, d, issue=5, title="새 이름", session="", now=now)
    assert (existing, again["key"], again["title"]) == (True, row["key"], "새 이름")
    far = showreg.get(conn, "far")
    assert (far["title"], far["issue"]) == ("저쪽", None)


def test_sessions_carry_their_pc(conn):
    iid = tracker.create(conn, "이슈", size="M")
    tracker.add_session(conn, iid, "t", "", "aaaaaaaa", pc="lg")
    tracker.add_session(conn, iid, "t", "", "bbbbbbbb")
    n = tracker.attach_session(conn, iid, "cccccccc", {}, pc="x1")
    assert tracker.attach_session(conn, iid, "cccccccc", {}, pc="lg") == n       # 멱등 — 먼저 적힌 PC 가 남는다
    assert {r["bg_id"]: r["pc"] for r in tracker.sessions_for(conn, iid)} == {"aaaaaaaa": "lg", "bbbbbbbb": "", "cccccccc": "x1"}


def test_pc_of_session(conn):
    a = tracker.create(conn, "가", size="M")
    b = tracker.create(conn, "나", size="M")
    sid = "aaaaaaaa-0000-4000-8000-000000000000"
    conn.execute("INSERT INTO bg_launch(bg_id, at, pc) VALUES('aaaaaaaa', 't', 'x1'), ('dddddddd', 't', 'x1')")
    assert tracker.pc_of_session(conn, sid=sid) == tracker.pc_of_session(conn, bg="aaaaaaaa") == "x1"   # 세션 행이 없으면 원장
    tracker.add_session(conn, a, "t", "", "aaaaaaaa", pc="lg")
    assert tracker.pc_of_session(conn, sid=sid) == "lg"                       # 전체 번호를 못 구한 행도 앞 여덟 글자로 찾는다
    tracker.add_session(conn, b, "t", sid, "aaaaaaaa")
    assert tracker.pc_of_session(conn, sid=sid) == tracker.pc_of_session(conn, bg="aaaaaaaa") == ""     # 가장 새 행이 관제소 PC 다
    assert tracker.pc_of_session(conn, bg="eeeeeeee") == "" and tracker.pc_of_session(conn, bg="eeeeeeee", unknown=None) is None
    assert tracker.pc_of_session(conn, bg="aaaaaaaa", unknown=None) == ""
    tracker.add_session(conn, a, "옛 tmux 행", pc="lg")                        # 번호가 빈 행
    assert tracker.pc_of_session(conn) == tracker.pc_of_session(conn, sid="", bg="") == ""


def test_merge_request_takes_pc_from_the_newest_session(conn, monkeypatch):
    import config
    monkeypatch.setattr(config, "merge_repo", lambda k: {"base": "main"})
    iid = tracker.create(conn, "이슈", size="M")

    def pc(branch):
        return tracker.merge_req(conn, tracker.merge_req_create(conn, iid, branch, "초록", repo="r"))["pc"]
    assert pc("none") == ""
    tracker.add_session(conn, iid, "t", "", "aaaaaaaa", pc="lg")
    assert pc("one") == "lg"
    other = tracker.create(conn, "다른 이슈", size="M")
    tracker.add_session(conn, other, "t", "", "bbbbbbbb", pc="x1")
    assert pc("two") == "lg"
    tracker.add_session(conn, iid, "t", "", "cccccccc")
    assert pc("three") == ""


@pytest.mark.parametrize("origin", ["commit", "repair"])
def test_merge_request_skips_commit_and_repair_rows(conn, monkeypatch, origin):
    import config
    monkeypatch.setattr(config, "merge_repo", lambda k: {"base": "main"})
    iid = tracker.create(conn, "이슈", size="M")

    def pc(branch):
        return tracker.merge_req(conn, tracker.merge_req_create(conn, iid, branch, "초록", repo="r"))["pc"]

    def put(bg, where):
        if origin == "repair":
            assert tracker.add_session(conn, iid, "t", "", bg, origin=origin, pc=where)
        else:
            assert tracker.attach_session(conn, iid, bg, {}, origin=origin, pc=where)
    put("aaaaaaaa", "x1")
    assert pc("only") == ""                                   # 세는 행이 없으면 관제소 PC
    tracker.add_session(conn, iid, "t", "", "bbbbbbbb", pc="lg")
    put("cccccccc", "x1")
    assert pc("newer") == "lg"                                # 더 새 행이어도 건너뛴다


def test_team_executor_merge_takes_pc_too(conn, monkeypatch):
    import repos
    monkeypatch.setattr(repos, "get", lambda c, k: {"enabled": 1, "base": "main"})
    iid = tracker.create(conn, "이슈", size="M")
    tracker.add_session(conn, iid, "t", "", "aaaaaaaa", pc="lg")
    rid = tracker.merge_req_create(conn, iid, "b", "초록", repo="r", executor="e", requested_by=1, pan=2)
    r = tracker.merge_req(conn, rid)
    assert (r["pc"], r["executor"], r["requested_by"], r["pan"]) == ("lg", "e", 1, 2)


def test_pc_stays_in_this_console():
    """PC 이름은 이 관제소 안의 사정이다 — 팀 서버와 주고받는 칸에도, 옮길 것을 적는 트리거에도 없다."""
    src = open(teamschema.__file__, encoding="utf-8").read()
    assert not [t for t in TABLES[:4] if t in src]
    assert "pc" not in teamschema.SHARED_ISSUE_FIELDS


def test_launch_and_sched_rows_carry_the_pc(conn):
    assert tracker.bg_launch_add(conn, "aaaaaaaa", via="x", pc="w1") and tracker.bg_launch_add(conn, "bbbbbbbb")
    assert [tracker.pc_of_session(conn, bg=b) for b in ("aaaaaaaa", "bbbbbbbb")] == ["w1", ""]
    iid = tracker.create(conn, "일", size="M")
    tracker.launch_sched_add(conn, iid, "2099-01-01T00:00", pc="w1")
    tracker.launch_sched_add(conn, iid, "2099-01-02T00:00")
    assert [r["pc"] for r in tracker.launch_scheds_pending(conn, iid)] == ["w1", ""]


def test_issues_of_session_uses_an_index(old):
    c = tracker.connect(old[0])                   # 옛 DB 에도 선다
    try:
        said = []
        c.set_trace_callback(said.append)
        tracker.issues_of_session(c, "aaaaaaaa")
        c.set_trace_callback(None)
        [sql] = [s for s in said if "FROM issue_session" in s]
        plan = " / ".join(r[3] for r in c.execute("EXPLAIN QUERY PLAN " + sql))
        assert "idx_sess_bg" in plan and "SCAN s" not in plan, plan
    finally:
        c.close()
