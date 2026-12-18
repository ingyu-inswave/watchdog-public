"""보낼 칸 표와 트리거(이슈 #2294 판 C 작업 2, spec 3.3·3.11) — 개인 이슈가 새지 않게 하는 첫 겹.

트리거 조건은 숫자로 박은 팀 번호대다. 팀 이슈의 쓰기는 보낼 칸에 한 줄을 남기고, 같은 쓰기를 개인 이슈에
하면 0줄이다. 받기·서버 먼저 넣기(`teamschema.applying`) 안의 쓰기는 메아리를 남기지 않는다."""
import ast
import os
import sqlite3

import pytest

import helpers
import team_fixture
import teamrange
import teamschema
import tracker

TEAM = 150


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    team_fixture.team_issue(c, TEAM, title="팀")
    team_fixture.team_issue(c, TEAM + 1, title="팀 선행")
    yield c
    c.close()


def _outbox(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM sync_outbox ORDER BY id")]


def _seed(conn, table, rid=None, **cols):
    """서버에서 받은 것처럼 한 행을 넣는다(`applying` 안 — 보낼 칸 0줄). `rid` 가 None 이면 자동 번호."""
    row = ({"id": rid} if rid is not None else {}) | cols
    names = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    with teamschema.applying(conn, "seed"):
        cur = conn.execute(f"INSERT INTO {table}({names}) VALUES({marks})", tuple(row.values()))
    return rid if rid is not None else cur.lastrowid


NOW = "2026-12-05T00:00:00"


def _dec(conn, iid, rid=None, **kw):
    seq = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM issue_decision WHERE issue_id=?", (iid,)).fetchone()[0]
    return _seed(conn, "issue_decision", rid, issue_id=iid, seq=seq, title="결정", created=NOW, **kw)


def _rid(iid, n):
    """팀 이슈면 서버 번호대의 행 번호, 개인 이슈면 None(자동 번호 — 개인 번호대)."""
    return n if iid == TEAM else None


def _dep_target(conn, iid):
    if iid == TEAM:
        return TEAM + 1
    return helpers.new_issue(conn, "개인 선행")


def _project(conn):
    return tracker.project_create(conn, f"P{conn.execute('SELECT COUNT(*) FROM project').fetchone()[0] + 1}", "프로젝트")


# (이름, 준비(conn, iid) → 문맥, 쓰기(conn, iid, 문맥), 기대 entity, 기대 fields 또는 None)
CASES = [
    ("issue_title", lambda c, i: None,
     lambda c, i, x: tracker.update(c, i, title="새 제목"), "issue", "title"),
    ("issue_two_fields", lambda c, i: None,
     lambda c, i, x: tracker.update(c, i, title="새 제목", prio="high"), "issue", "title,prio"),
    ("log_insert", lambda c, i: None,
     lambda c, i, x: tracker.add_log(c, i, "로그 한 줄"), "log", ""),
    ("decision_insert", lambda c, i: None,
     lambda c, i, x: (c.execute("INSERT INTO issue_decision(issue_id, seq, title, created) VALUES(?, 1, '결정', ?)",
                                (i, NOW)), c.commit()), "decision", ""),
    ("decision_answer", lambda c, i: _dec(c, i, _rid(i, 300)),
     lambda c, i, x: tracker.answer_decision(c, x, answer="네", by="user"), "decision_answer", ""),
    ("decision_dropped", lambda c, i: _dec(c, i, _rid(i, 301)),
     lambda c, i, x: tracker.set_decision_state(c, x, "dropped"), "decision_state", ""),
    ("decision_carried_to", lambda c, i: _dec(c, i, _rid(i, 302), state="carried"),
     lambda c, i, x: tracker.link_decision_carried(c, x, 999), "decision_state", ""),
    ("report_insert", lambda c, i: None,
     lambda c, i, x: (c.execute("INSERT INTO issue_report(issue_id, title, created) VALUES(?, '리포트', ?)",
                                (i, NOW)), c.commit()), "report", ""),
    ("file_insert", lambda c, i: None,
     lambda c, i, x: (c.execute("INSERT INTO issue_file(issue_id, name, created) VALUES(?, 'a.txt', ?)",
                                (i, NOW)), c.commit()), "file", ""),
    ("file_note", lambda c, i: _seed(c, "issue_file", _rid(i, 400), issue_id=i, name="a.txt", created=NOW),
     lambda c, i, x: tracker.set_file_note(c, i, x, "설명"), "file_meta", ""),
    ("todo_done", lambda c, i: _seed(c, "human_todo", _rid(i, 500), issue_id=i, report_id=1, text="할 일",
                                     created=NOW),
     lambda c, i, x: tracker.todo_done(c, x), "todo", ""),
    ("commit_insert", lambda c, i: None,
     lambda c, i, x: tracker.commit_add(c, i, "a" * 40, "제목"), "commit", ""),
    ("projects_insert", lambda c, i: _project(c),
     lambda c, i, x: tracker.set_issue_projects(c, i, [x]), "issue_projects", ""),
    ("projects_delete", lambda c, i: (lambda p: (_seed(c, "issue_project", issue_id=i, project_id=p), p)[1])(_project(c)),
     lambda c, i, x: tracker.set_issue_projects(c, i, []), "issue_projects", ""),
    ("dep_insert", _dep_target,
     lambda c, i, x: tracker.add_dep(c, i, x), "issue_deps", ""),
    ("dep_remove", lambda c, i: (lambda d: (_seed(c, "issue_dep", issue_id=i, dep_id=d, created=NOW), d)[1])(
        _dep_target(c, i)),
     lambda c, i, x: tracker.remove_dep(c, i, x), "issue_deps", ""),
    ("dep_proposed", lambda c, i: (lambda d: (_seed(c, "issue_dep", issue_id=i, dep_id=d, created=NOW), d)[1])(
        _dep_target(c, i)),
     lambda c, i, x: (c.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?", (i, x)),
                      c.commit()), "issue_deps", ""),
]


@pytest.mark.parametrize("name,setup,act,entity,fields", CASES, ids=[c[0] for c in CASES])
def test_each_trigger_row_writes_one_outbox_line(conn, name, setup, act, entity, fields):
    # 팀 이슈 — 한 줄(프로젝트 갈아 끼우기만 넣기·지우기가 여럿일 수 있어 「한 줄 이상」)
    ctx = setup(conn, TEAM)
    assert _outbox(conn) == []
    act(conn, TEAM, ctx)
    rows = _outbox(conn)
    if entity == "issue_projects":
        assert rows and all(r["entity"] == entity for r in rows)
    else:
        assert len(rows) == 1, rows
        assert rows[0]["entity"] == entity
    r = rows[0]
    assert r["issue_id"] == TEAM and r["state"] == "pending" and r["at"]
    assert r["fields"] == fields
    if entity in ("issue", "issue_projects", "issue_deps"):
        assert r["row_id"] == TEAM
    conn.execute("DELETE FROM sync_outbox")
    conn.commit()
    # 같은 쓰기를 개인 이슈에 — 0줄
    mine = helpers.new_issue(conn, "개인")
    assert mine > teamrange.CEILINGS["issue"]
    ctx = setup(conn, mine)
    act(conn, mine, ctx)
    assert _outbox(conn) == []


def test_local_only_columns_do_not_enqueue(conn):
    for col, value in (("rank", 3), ("pinned", 1), ("today_on", "2026-12-05"), ("archived_until", "2026-12-31"),
                       ("sched", "am"), ("plan_days", 1.5), ("owner_hint", "claude"), ("req_id", 7),
                       ("wait_since", "2026-12-01"), ("wait_note", "기다림")):
        conn.execute(f"UPDATE issue SET {col}=? WHERE id=?", (value, TEAM))
        conn.commit()
    did = _dec(conn, TEAM, 310)
    assert tracker.defer_decision(conn, did, True)
    assert tracker.mark_decision_notified(conn, did)
    tracker.add_session(conn, TEAM, "t1", bg_id="bg-1")
    assert _outbox(conn) == []


def test_raw_sql_writers_outside_tracker(conn, tmp_path):
    import inbox
    import issue_file
    import issue_triage
    import steward

    # inbox.settle_promotion — 마킹 묶음이면 자식 마크를 날 SQL 로 닫는다(상태 바꾸기)
    team_fixture.team_issue(conn, 160, title="묶음", kind="idea")
    team_fixture.team_issue(conn, 161, title="마크", kind="idea", parent_id=160)
    assert inbox.settle_promotion(conn, 160, True, "끝")
    rows = _outbox(conn)
    assert any(r["entity"] == "issue" and r["row_id"] == 161 and "state" in r["fields"].split(",") for r in rows), rows

    # steward._do_size — 빈 크기 채우기
    team_fixture.team_issue(conn, 170, title="크기 없음", size="")
    code, _ = steward._do_size(conn, {"iid": "170", "size": "S"}, None)
    assert code == 200
    assert any(r["entity"] == "issue" and r["row_id"] == 170 and r["fields"] == "size" for r in _outbox(conn))

    # issue_triage.apply — 분류 제안의 크기
    team_fixture.team_issue(conn, 180, title="분류", size="")
    issue_triage.apply(conn, 180, {"size": "M", "owner_hint": "", "deps": [], "reason": ""})
    assert any(r["entity"] == "issue" and r["row_id"] == 180 and r["fields"] == "size" for r in _outbox(conn))

    # issue_file.store_files(evidence=True) — 증적 표시
    results, saved = issue_file.store_files(conn, TEAM, [{"filename": "e.txt", "data": b"x"}], [""], evidence=True)
    assert saved, results
    fid = saved[0][3]
    assert any(r["entity"] == "file_meta" and r["row_id"] == fid for r in _outbox(conn))


def test_applying_writes_nothing(conn):
    other = tracker.connect()
    try:
        with teamschema.applying(conn, "t"):
            conn.execute("UPDATE issue SET title='받은 제목' WHERE id=?", (TEAM,))
            conn.execute("INSERT INTO issue_log(issue_id, at, text) VALUES(?, ?, '받은 로그')", (TEAM, NOW))
            assert tracker.update(conn, TEAM, prio="high", commit=False)
            assert conn.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0] == 1
            assert other.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0] == 0
        assert _outbox(conn) == []
        assert tracker.get(conn, TEAM)["title"] == "받은 제목"
    finally:
        other.close()


def test_applying_rolls_back_on_error(conn):
    with pytest.raises(RuntimeError, match="넣기 실패") as e:
        with teamschema.applying(conn, "t"):
            conn.execute("UPDATE issue SET title='버릴 제목' WHERE id=?", (TEAM,))
            raise RuntimeError("넣기 실패")
    assert not isinstance(e.value, teamschema.ApplyingCommitted)
    assert tracker.get(conn, TEAM)["title"] == "팀"
    assert conn.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0] == 0
    assert not conn.in_transaction


def _marker_rows_elsewhere():
    other = tracker.connect()
    try:
        return other.execute("SELECT COUNT(*) FROM sync_applying").fetchone()[0]
    finally:
        other.close()


def _team_write_enqueues(conn):
    """표지가 남지 않았다는 실제 효과 — 다른 연결의 팀 쓰기가 보낼 칸에 한 줄을 남긴다."""
    conn.execute("DELETE FROM sync_outbox")
    conn.commit()
    other = tracker.connect()
    try:
        tracker.add_log(other, TEAM, "다른 연결의 쓰기")
    finally:
        other.close()
    return [r["entity"] for r in _outbox(conn)] == ["log"]


def test_applying_commit_in_body_then_raise_clears_marker(conn):
    with pytest.raises(teamschema.ApplyingCommitted) as e:
        with teamschema.applying(conn, "t"):
            tracker.add_log(conn, TEAM, "몸통이 커밋한다")   # add_log 는 스스로 커밋한다
            raise ValueError("넣기 실패")
    assert isinstance(e.value.__cause__, ValueError)
    assert _marker_rows_elsewhere() == 0
    assert not conn.in_transaction
    assert _team_write_enqueues(conn)


def test_applying_commit_in_body_then_normal_exit_raises_and_clears(conn):
    with pytest.raises(teamschema.ApplyingCommitted):
        with teamschema.applying(conn, "t"):
            tracker.add_log(conn, TEAM, "몸통이 커밋한다")
    assert _marker_rows_elsewhere() == 0
    assert not conn.in_transaction
    assert _team_write_enqueues(conn)


def test_applying_commit_then_more_writes_still_clears(conn):
    """커밋 뒤 다른 쓰기로 트랜잭션이 다시 열리면 ①은 못 알아챈다 — 그래도 표지는 문맥 밖에 남지 않는다."""
    with teamschema.applying(conn, "t"):
        tracker.add_log(conn, TEAM, "몸통이 커밋한다")
        conn.execute("UPDATE issue SET rank=1 WHERE id=?", (TEAM,))
    assert _marker_rows_elsewhere() == 0
    assert _team_write_enqueues(conn)


def _guarded(fn):
    with pytest.raises(sqlite3.IntegrityError) as e:
        fn()
    assert teamschema.GUARD_MSG in str(e.value)


def test_server_rows_guarded(conn):
    _seed(conn, "issue_log", 200, issue_id=TEAM, at=NOW, text="서버 로그")
    _seed(conn, "issue_report", 210, issue_id=TEAM, title="서버 리포트", created=NOW)
    did = _dec(conn, TEAM, 220, state="answered", answer="네")
    _guarded(lambda: tracker.log_delete(conn, TEAM, 200))
    conn.rollback()
    _guarded(lambda: tracker.log_update(conn, TEAM, 200, "고친 글"))
    conn.rollback()
    _guarded(lambda: conn.execute("DELETE FROM issue_report WHERE id=210"))
    conn.rollback()
    _guarded(lambda: tracker.reopen_decision(conn, did))
    conn.rollback()
    _guarded(lambda: conn.execute(f"DELETE FROM issue WHERE id={TEAM}"))
    conn.rollback()
    assert conn.execute("SELECT text FROM issue_log WHERE id=200").fetchone()[0] == "서버 로그"
    assert tracker.get_decision(conn, did)["state"] == "answered"
    assert tracker.get(conn, TEAM) is not None
    assert _outbox(conn) == []


def test_temp_row_delete_drops_its_outbox_line(conn):
    lid = tracker.add_log(conn, TEAM, "임시 로그")
    assert lid > teamrange.CEILINGS["issue_log"]
    assert [r["entity"] for r in _outbox(conn)] == ["log"]
    assert tracker.log_delete(conn, TEAM, lid)
    assert _outbox(conn) == []

    conn.execute("INSERT INTO issue_decision(issue_id, seq, title, created) VALUES(?, 1001, '임시 결정', ?)",
                 (TEAM, NOW))
    did = conn.execute("SELECT MAX(id) FROM issue_decision").fetchone()[0]
    conn.commit()
    assert did > teamrange.CEILINGS["issue_decision"]
    assert tracker.answer_decision(conn, did, answer="네", by="user")
    assert sorted(r["entity"] for r in _outbox(conn)) == ["decision", "decision_answer"]
    conn.execute("DELETE FROM issue_decision WHERE id=?", (did,))
    conn.commit()
    assert _outbox(conn) == []


def test_temp_row_delete_keeps_done_lines(conn):
    """이미 보낸(`done`) 줄은 기록이라 남긴다 — 지우는 것은 아직 안 간 줄뿐이다."""
    lid = tracker.add_log(conn, TEAM, "임시 로그")
    conn.execute("UPDATE sync_outbox SET state='done'")
    conn.commit()
    tracker.log_delete(conn, TEAM, lid)
    assert [r["state"] for r in _outbox(conn)] == ["done"]


def _readonly(fn):
    with pytest.raises(sqlite3.IntegrityError) as e:
        fn()
    assert teamschema.READONLY_MSG in str(e.value)


def test_readonly_triggers(conn):
    did = _dec(conn, TEAM, 330)
    teamschema.install(conn, team_fixture.RANGES, readonly=True)
    _readonly(lambda: tracker.update(conn, TEAM, title="못 고친다"))
    conn.rollback()
    _readonly(lambda: tracker.add_log(conn, TEAM, "못 쓴다"))
    conn.rollback()
    _readonly(lambda: tracker.answer_decision(conn, did, answer="네", by="user"))
    conn.rollback()
    # 각자 칸과 개인 이슈는 된다
    conn.execute("UPDATE issue SET rank=5 WHERE id=?", (TEAM,))
    conn.commit()
    assert tracker.mark_decision_notified(conn, did)
    assert tracker.defer_decision(conn, did, True)
    mine = helpers.new_issue(conn, "개인")
    assert tracker.update(conn, mine, title="개인 제목")
    assert tracker.add_log(conn, mine, "개인 로그")
    assert tracker.get(conn, TEAM)["title"] == "팀"
    assert _outbox(conn) == []


def _team_triggers(conn):
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'team\\_%' ESCAPE '\\'")]


def test_trigger_sql_is_pure_and_names_prefixed(conn):
    for readonly in (False, True):
        sqls = teamschema.trigger_sql(team_fixture.RANGES, readonly=readonly)
        assert sqls and all(s.startswith("CREATE TRIGGER team_") for s in sqls)
    n = len(_team_triggers(conn))
    assert n == len(teamschema.trigger_sql(team_fixture.RANGES))
    teamschema.install(conn, team_fixture.RANGES)
    assert len(_team_triggers(conn)) == n
    teamschema.install(conn, team_fixture.RANGES, readonly=True)
    assert len(_team_triggers(conn)) == len(teamschema.trigger_sql(team_fixture.RANGES, readonly=True))
    teamschema.drop_triggers(conn)
    assert _team_triggers(conn) == []
    # 다른 트리거(본문 색인 일지)는 그대로다
    assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name LIKE 'sj\\_%' ESCAPE '\\'"
                        ).fetchone()[0] > 0


def test_unjoined_db_has_no_team_triggers():
    c = tracker.connect()
    try:
        assert _team_triggers(c) == []
        assert c.execute("SELECT 1 FROM sqlite_master WHERE name='sync_outbox'").fetchone() is None
    finally:
        c.close()


def test_shared_fields_match_server():
    from server import api
    assert teamschema.SHARED_ISSUE_FIELDS == api.ISSUE_FIELDS


# ── 서버 요청은 teamapi 하나로(spec 3.11-2) ─────────────────────────────

# relay_client.lan_login_target 의 `POST /login-code` — 사용자가 직접 주소에서 `/lan-login` 을 열 때만 내는 일회용 로그인
# 코드 받기다(이슈 #20219 판 2). 이슈 쓰기가 아니라 로그인이고, 그 함수 하나로만 허용한다.
# usageshare._call 은 토큰 사용량 팀 칸의 `POST /usage`·`POST /usage/clear` 다(이슈 #20436 판 4). 이슈 쓰기가 아니라
# 자기 사용량 올리기·지우기이고, 그 감싸개 하나로만 허용한다.
# askweb._write 는 팀원 요청의 보내기·공 넘기기·초안 칸 저장이다(이슈 #20494 판 2). 사람이 누른 관제소 화면 폼에서만 부르고(명령·세션 머리는
# 콘솔 라우트와 `askweb.from_session` 이 403), 못 닿으면 보낼 칸에 쌓지 않고 거절한다 — 그 감싸개 하나로만 허용한다.
WRITE_ALLOWED = {"teampush.py": None, "teampromote.py": None, "teamsync.py": {"remote_first", "api"},
                 "relay_client.py": {"lan_login_target"}, "usageshare.py": {"_call"}, "askweb.py": {"_write"}}


def _imports(tree, module):
    """`from <module> import x as y` 의 {y: x}."""
    out = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == module:
            for a in node.names:
                out[a.asname or a.name] = a.name
    return out


def _server_calls(tree, base):
    """(메서드 식, 둘러싼 함수 이름들) — `teamapi.call(…)`·`teamsync.api(…)` 와 그 별칭, teamsync 안의 `api(…)`."""
    calls = {k for k, v in _imports(tree, "teamapi").items() if v == "call"}
    apis = {k for k, v in _imports(tree, "teamsync").items() if v == "api"}
    if base == "teamsync.py":
        apis.add("api")
    found = []

    def visit(node, scopes):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            scopes = scopes + (node.name,)
        if isinstance(node, ast.Call):
            f = node.func
            pair = (f.value.id, f.attr) if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else None
            name = f.id if isinstance(f, ast.Name) else None
            via_api = pair == ("teamsync", "api") or name in apis
            if via_api or pair == ("teamapi", "call") or name in calls:
                pos = 1 if via_api else 0        # `teamsync.api(conn, method, …)` 는 연결이 첫 인자다
                method = node.args[pos] if len(node.args) > pos else next(
                    (k.value for k in node.keywords if k.arg == "method"), None)
                found.append((method, scopes, node.lineno))
        for child in ast.iter_child_nodes(node):
            visit(child, scopes)

    visit(tree, ())
    return found


def _reads_teamapi_address(tree):
    names = {k for k, v in _imports(tree, "teamapi").items() if v in ("url", "API")}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "teamapi"
                and node.attr in ("url", "API")):
            return True
        if isinstance(node, ast.Name) and node.id in names:
            return True
    return False


def _loads_urllib_request(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name == "urllib.request" for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and (
                node.module == "urllib.request"
                or (node.module == "urllib" and any(a.name == "request" for a in node.names))):
            return True
    return False


def test_server_requests_only_via_teamapi():
    bad_writes, raw_callers = [], []
    for path in helpers.module_sources():
        base = os.path.basename(path)
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=path)
        if base != "teamapi.py":
            for method, scopes, line in _server_calls(tree, base):
                if isinstance(method, ast.Constant) and method.value == "GET":
                    continue
                if base in WRITE_ALLOWED:
                    allowed = WRITE_ALLOWED[base]
                    if allowed is None or allowed & set(scopes):
                        continue
                bad_writes.append(f"{path}:{line}")
        if _reads_teamapi_address(tree) and _loads_urllib_request(tree):
            raw_callers.append(base)
    assert not bad_writes, (f"GET 아닌 서버 요청은 teampush·teamsync.remote_first·teampromote·relay_client.lan_login_target·usageshare._call·askweb._write 만 낸다: "
                            f"{bad_writes}")
    assert raw_callers in ([], ["teamapi.py"]), f"teamapi 밖에서 urllib.request 로 서버를 부른다: {raw_callers}"
