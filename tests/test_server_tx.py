"""서버 쓰기 트랜잭션 `server.db.tx`(이슈 #2294 판 B 3.3) — 행과 일지는 같이 들어가고 같이 빠진다.

서버가 부르는 `tracker`·`people`·저장 함수와 그 안의 commit·rollback·BEGIN 자리(2026-12-04 이 워크트리에서 잼 —
줄 번호는 코드가 바뀌면 움직인다. 수는 아래 `SITES` 가 지키고, 같은 모듈 안에서 부르는 함수까지 따라가 센다):

| 함수 | commit | rollback | BEGIN | tx() 안에서 |
|---|---|---|---|---|
| `tracker.connect` → `_migrate`·`_seed_people`·`_migrate_notification_read`·`setting_set`·`fill_asker`(#20259)·`_add_launch_mode`(#20611)·`_show_by_pc`(#20676) | 16곳(`_seed_people` 1429·1443, 1466, 4152, 옛 창 `issue_task` 바꾸기 `_migrate` 2곳(#20544), `_add_launch_mode` 2곳, `_show_by_pc` 2곳, `said.since` 찍기 `_migrate` 1곳(#20836), 통화 줄의 `own` 옮기기 `_migrate` 1곳(#20871), 답을 본 표의 기준선 `_migrate` 1곳(#20883) 등) | `_seed_people` 1곳, `_migrate` 의 창 바꾸기 1곳, 새 DB 를 함께 연 상대에 걸려 처음부터 다시 할 때 1곳(#20493), `_add_launch_mode` 1곳, `_show_by_pc` 1곳 | 1430, `_migrate` 1곳, `_add_launch_mode` 1곳, `_show_by_pc` 1곳 | **tx 안에서 안 부른다** — 연결 때 tx 밖에서 돈다 |
| `tracker.create`(+`_event`) | 1899 · 따라간 `set_issue_projects`·`add_log` | 팀 길 세 곳(표지 걷기 둘, 떠난 콘솔의 서버 먼저 만들기 되돌림 하나 — 판 5 리뷰) | — | 미뤄진다. 따라간 둘과 rollback 은 합류한 콘솔의 팀 길(판 C 3.5)에서만 돈다 — 서버 DB 는 합류하지 않아 닿지 않는다 |
| `tracker.update` | 2249 · 따라간 `press_forget`(#20731, 여기서는 늘 `commit=False` 라 안 돈다) | 2230(`expect` 어긋남) | — | 미뤄진다. `expect=` 는 열린 트랜잭션에서 ValueError 라(1987) 서버는 `expect` 없이 부른다 |
| `tracker.set_parent` | 4490·4504 | — | — | 미뤄진다 |
| `tracker.add_log` | 5186 | — | — | 미뤄진다 |
| `tracker.add_decision` | 3494 | — | — | 미뤄진다 |
| `tracker.answer_decision` | 3583 | — | — | 미뤄진다 |
| `tracker.set_decision_state` | 3628 | — | — | 미뤄진다 |
| `tracker.link_decision_carried`·`set_decision_carried_from` | 3656·3668 | — | — | 미뤄진다 |
| `tracker.add_report`(+`_insert_todos`) | 5547 | 5549(할 일 넣기 실패) | — | 되돌리면 `Abort` |
| `tracker.todo_done`·`todo_undone` | 5722·5731 | — | — | 미뤄진다 |
| `tracker.add_file`·`set_file_note` | 5764·5783 | — | — | 미뤄진다 |
| `tracker.commit_add` | 4293 | — | — | 미뤄진다 |
| `tracker.set_issue_projects` | 6699 | — | — | 미뤄진다 |
| `tracker.add_dep`·`remove_dep` | 4576·4605 | — | — | 미뤄진다 |
| `tracker.setting_set`·`bump_next_id` | 4152·1774 | — | — | 미뤄진다(`bump_next_id` 는 `commit=False` 로도 부른다) |
| `tracker.project_create`·`project_update` | 6222·6283 | — | — | 미뤄진다 |
| `issue_report.save`·`save_with_bundle`·`issue_file.save` | (안의 `tracker.add_report`·`add_file`) | — | — | 행 다음 파일. 버리면 파일을 지운다 |
| `tracker.delete_report`·`drop_report_todos`·`delete_file`(위 저장의 실패 길) | 5628·5739·5802 | — | — | 미뤄진다 — 곧 던지므로 tx 가 버린다 |
| `tracker.decision_by_addr`·`get_decision`·`get_file`·`report_todos` | — | — | — | 읽기만 |
| `people.add` | 147 | — | — | 미뤄진다 |
| `people.bind_github` | 131 | 129(사람 없음, 곧 ValueError) | — | 되돌리면 `Abort` |
| `people.by_github`·`get`·`by_login`·`list_people` | — | — | — | 읽기만 |
| `people.set_disabled`·`set_role` → `_begin` | 218·197·182 | 220·199 | 183 | **안 부른다** — 「트랜잭션 안의 트랜잭션」. `server/people_srv.py` 가 아래 둘과 날 SQL 로 대신한다 |
| `people.put_role`·`guard_last_admin`·`login_admin_count` | — | — | — | 검사와 쓰기만 — 트랜잭션은 부르는 쪽 |

수가 바뀌면 `test_sites_are_as_listed` 가 빨개진다 — 위 표와 `DeferCommit` 의 가정(안의 commit 은 미뤄도 되고, 안의
rollback 은 트랜잭션 전체를 버리는 신호다)을 다시 읽고 고쳐라."""
import ast
import functools
import pathlib
import re
import sqlite3

import pytest

import people
import tracker

from server import db

WD = pathlib.Path(__file__).resolve().parent.parent

# (모듈, 함수) → (commit 수, rollback 수, BEGIN 수) — 같은 모듈 안에서 부르는 함수까지 따라가 센다.
SITES = {
    ("tracker", "connect"): (16, 5, 4),
    ("tracker", "create"): (3, 3, 0),
    ("tracker", "update"): (2, 1, 0),
    ("tracker", "set_parent"): (2, 0, 0),
    ("tracker", "add_log"): (1, 0, 0),
    ("tracker", "add_decision"): (1, 0, 0),
    ("tracker", "answer_decision"): (1, 0, 0),
    ("tracker", "set_decision_state"): (1, 0, 0),
    ("tracker", "link_decision_carried"): (1, 0, 0),
    ("tracker", "set_decision_carried_from"): (1, 0, 0),
    ("tracker", "add_report"): (1, 1, 0),
    ("tracker", "todo_done"): (1, 0, 0),
    ("tracker", "todo_undone"): (1, 0, 0),
    ("tracker", "add_file"): (1, 0, 0),
    ("tracker", "set_file_note"): (1, 0, 0),
    ("tracker", "commit_add"): (1, 0, 0),
    ("tracker", "set_issue_projects"): (1, 0, 0),
    ("tracker", "add_dep"): (1, 0, 0),
    ("tracker", "remove_dep"): (1, 0, 0),
    ("tracker", "setting_set"): (1, 0, 0),
    ("tracker", "bump_next_id"): (1, 0, 0),
    ("tracker", "project_create"): (1, 0, 0),
    ("tracker", "project_update"): (1, 0, 0),
    ("tracker", "delete_report"): (1, 0, 0),
    ("tracker", "drop_report_todos"): (1, 0, 0),
    ("tracker", "delete_file"): (1, 0, 0),
    ("tracker", "decision_by_addr"): (0, 0, 0),
    ("tracker", "get_decision"): (0, 0, 0),
    ("tracker", "get_file"): (0, 0, 0),
    ("tracker", "report_todos"): (0, 0, 0),
    ("issue_report", "save"): (0, 0, 0),
    ("issue_report", "save_with_bundle"): (0, 0, 0),
    ("issue_file", "save"): (0, 0, 0),
    ("people", "add"): (1, 0, 0),
    ("people", "bind_github"): (1, 1, 0),
    ("people", "by_github"): (0, 0, 0),
    ("people", "get"): (0, 0, 0),
    ("people", "by_login"): (0, 0, 0),
    ("people", "list_people"): (0, 0, 0),
    ("people", "put_role"): (0, 0, 0),
    ("people", "guard_last_admin"): (0, 0, 0),
    ("people", "login_admin_count"): (0, 0, 0),
    ("people", "set_disabled"): (2, 1, 1),
    ("people", "set_role"): (2, 1, 1),
}
# 안에서 BEGIN 을 여는 함수 — 서버 코드는 이것들을 tx() 안에서 부르지 않는다(connect 는 tx 밖).
NO_CALL_IN_SERVER = ("people.set_disabled", "people.set_role", "people._begin", "tracker._seed_people")


@functools.cache
def _module(mod):
    """모듈의 줄과 함수 정의 — 표의 줄마다 다시 읽으면 짧은 점검에 3초 넘게 든다."""
    src = (WD / f"{mod}.py").read_text(encoding="utf-8")
    return src.splitlines(), {n.name: n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef)}


def _count(mod, name):
    lines, defs = _module(mod)
    seen, stack = set(), [name]
    c = r = b = 0
    while stack:
        f = stack.pop()
        if f in seen or f not in defs:
            continue
        seen.add(f)
        node = defs[f]
        for line in lines[node.lineno - 1:node.end_lineno]:
            s = line.strip()
            if s.startswith("#"):
                continue
            c += len(re.findall(r"\.commit\(\)", s))
            r += len(re.findall(r"\.rollback\(\)", s))
            b += 1 if ("BEGIN" in s and "execute" in s) else 0
        stack.extend(x.func.id for x in ast.walk(node)
                     if isinstance(x, ast.Call) and isinstance(x.func, ast.Name) and x.func.id in defs)
    return c, r, b


def test_sites_are_as_listed():
    got = {k: _count(*k) for k in SITES}
    diff = {f"{m}.{n}": (SITES[(m, n)], got[(m, n)]) for (m, n) in SITES if SITES[(m, n)] != got[(m, n)]}
    assert not diff, f"commit·rollback·BEGIN 수가 바뀌었다(기대, 실제) — 머리 표를 다시 재라: {diff}"


def test_server_code_never_calls_begin_functions():
    hits = []
    for p in sorted((WD / "server").glob("*.py")):
        text = p.read_text(encoding="utf-8")
        for name in NO_CALL_IN_SERVER:
            if re.search(r"\b" + re.escape(name) + r"\s*\(", text):
                hits.append(f"{p.name}: {name}")
    assert not hits, hits


# ── 같이 들어가고 같이 빠진다 ────────────────────────────────────────

def _journal(conn, iid):
    conn.execute("INSERT INTO team_change(tx, at, by_login, via, entity, op, entity_id, issue_id, data)"
                 " VALUES (0, ?, 'tester', 'web', 'issue', 'create', ?, ?, '{}')",
                 (tracker._now(), str(iid), iid))


def _counts():
    c = db.connect()
    try:
        return (c.execute("SELECT COUNT(*) FROM issue").fetchone()[0],
                c.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0],
                c.execute("SELECT COUNT(*) FROM team_change").fetchone()[0])
    finally:
        c.close()


@pytest.fixture
def conn():
    c = db.connect()
    db.init(c)
    yield c
    c.close()


def test_create_and_journal_land_together(conn):
    with db.tx(conn):
        tracker.set_src("web")
        iid = db.need(tracker.create(conn, "같이", size="S"), "이슈 만들기")
        tracker.add_log(conn, iid, "첫 줄")
        _journal(conn, iid)
        # 안의 commit 은 미뤄졌다 — 다른 연결에서는 아직 안 보인다
        assert _counts() == (0, 0, 0)
    tracker.clear_src()
    assert _counts() == (1, 1, 1)


def test_exception_in_the_middle_drops_both(conn):
    with pytest.raises(RuntimeError, match="가운데"):
        with db.tx(conn):
            iid = tracker.create(conn, "버린다", size="S", src=("web", "", ""))
            tracker.add_log(conn, iid, "줄")
            _journal(conn, iid)
            raise RuntimeError("가운데서 죽었다")
    assert _counts() == (0, 0, 0)
    # 번호도 되돌아갔다 — 다음 이슈가 같은 번호를 받는다
    assert db.next_id(conn, "issue") == 1


def test_inner_rollback_aborts_whole_tx(conn):
    """안의 함수가 스스로 되돌리고 예외를 부르는 쪽이 삼켜도, tx 는 그 되돌림을 보고 전부 버린다 — 되돌림 뒤에 쓴
    줄이 반쪽 트랜잭션으로 커밋되지 않는다. `tracker.add_report` 의 실패 길(할 일 넣기가 깨짐)로 재현한다."""
    iid = tracker.create(conn, "있던 이슈", size="S", src=("web", "", ""))
    before = _counts()
    with pytest.raises(db.Abort):
        with db.tx(conn):
            tracker.add_log(conn, iid, "버려질 줄")
            _journal(conn, iid)
            try:
                tracker.add_report(conn, iid, "깨진 리포트", 10, todos=[("라벨", 123)])
            except AttributeError:
                pass
            tracker.add_log(conn, iid, "되돌림 뒤에 쓴 줄도 버려진다")
    assert _counts() == before
    assert tracker.reports_for(conn, iid) == []


def test_bind_github_rollback_aborts(conn):
    with pytest.raises(db.Abort):
        with db.tx(conn):
            _journal(conn, 1)
            with pytest.raises(ValueError):
                people.bind_github(conn, 9999, 42, "ghost")
    assert _counts()[2] == 0


def test_update_expect_is_refused_inside_tx(conn):
    """`update(expect=…)` 는 열린 트랜잭션에서 ValueError 다 — 서버는 칸 고치기를 expect 없이 부른다."""
    iid = tracker.create(conn, "조건부", size="S", src=("web", "", ""))
    with pytest.raises(ValueError, match="열린 트랜잭션"):
        with db.tx(conn):
            tracker.update(conn, iid, expect={"state": "open"}, title="x")
    assert tracker.get(conn, iid)["title"] == "조건부"


def test_need_turns_failure_into_abort(conn):
    with pytest.raises(db.Abort):
        with db.tx(conn):
            _journal(conn, 1)
            db.need(tracker.add_log(conn, 1, "   "), "로그")      # 빈 글이면 None
    assert _counts()[2] == 0


def test_begin_inside_tx_is_an_error(conn):
    """`people.set_disabled` 는 안에서 BEGIN IMMEDIATE 를 연다 — tx() 안에서는 「트랜잭션 안의 트랜잭션」이다.
    그래서 서버의 사람 끄기는 `server/people_srv.py` 가 날 SQL 로 한다."""
    uid = people.add(conn, "alice")
    with pytest.raises(sqlite3.OperationalError, match="within a transaction"):
        with db.tx(conn):
            people.set_disabled(conn, uid, True)
    assert people.get(conn, uid)["disabled"] == 0


def test_commit_outside_tx_is_plain(conn):
    tracker.setting_set(conn, "x.plain", "1")
    other = db.connect()
    try:
        assert tracker.setting_get(other, "x.plain") == "1"
    finally:
        other.close()


def test_nested_tx_is_refused(conn):
    with pytest.raises(RuntimeError, match="tx\\(\\) 안에서"):
        with db.tx(conn):
            with db.tx(conn):
                pass


def test_lock_held_elsewhere_is_db_busy(conn, monkeypatch):
    monkeypatch.setattr(tracker, "BUSY_TIMEOUT_SEC", 0.2)
    holder = sqlite3.connect(tracker.DB_PATH, timeout=0.2)
    holder.execute("BEGIN IMMEDIATE")
    try:
        c = db.connect()
        try:
            with pytest.raises(db.DbBusy):
                with db.tx(c):
                    pass
        finally:
            c.close()
    finally:
        holder.rollback()
        holder.close()


def test_tx_requires_defer_commit_connection():
    plain = tracker.connect()
    try:
        with pytest.raises(TypeError):
            with db.tx(plain):
                pass
    finally:
        plain.close()
