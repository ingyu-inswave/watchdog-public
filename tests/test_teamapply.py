"""받은 변경 넣기(이슈 #2294 판 C 작업 3, spec 3.7) — 날 SQL 로 넣고, 아직 안 간 내 쓰기는 건너뛰고, 레포·프로젝트
부딪힘(판 E 3.6 ㄱ~ㅁ)을 고르고, 커밋 뒤 할 일(재개·알림)을 쌓는다. 넣기는 보낼 칸에 메아리를 남기지 않는다."""
import datetime
import json

import pytest

import team_fixture
import teamapply
import teamschema
import tracker

TEAM = 150
TS = "%Y-%m-%dT%H:%M:%S"


def _ago(days):
    return (datetime.datetime.now() - datetime.timedelta(days=days)).strftime(TS)


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    team_fixture.team_issue(c, TEAM, title="팀", assignee="alice", size="S")
    team_fixture.team_issue(c, TEAM + 1, title="팀 둘", assignee="carol", size="S")
    yield c
    c.close()


def _ctx(me="alice", seen=None):
    return teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me=me, after=[], seen=seen)


def _ch(entity, op, data, *, rid=None, iid=None, fields=(), by="bob"):
    rid = rid if rid is not None else data.get("id", data.get("key", data.get("login", data.get("issue_id"))))
    iid = iid if iid is not None else data.get("issue_id", data.get("id") if entity == "issue" else None)
    return {"seq": 1, "tx": 1, "at": _ago(0), "by": by, "via": "web", "entity": entity, "op": op,
            "id": str(rid), "issue_id": iid, "fields": list(fields), "data": data}


def _apply(conn, *changes, ctx=None):
    ctx = ctx if ctx is not None else _ctx()
    with teamschema.applying(conn, "t"):
        for c in changes:
            teamapply.apply(conn, c, ctx)
    return ctx


def _issue_data(iid, **kw):
    base = {"id": iid, "title": f"서버 {iid}", "body": "", "state": "open", "prio": "normal", "kind": "normal",
            "size": "S", "tags": "", "due": None, "end_kind": "", "owner": "", "launch_model": "",
            "launch_effort": "", "parent_id": None, "assignee": "", "created_login": "bob", "closed_login": "",
            "created": _ago(1), "updated": _ago(0), "done_at": None, "src_kind": "web", "src_detail": "폼",
            "sync_seq": 7}
    return base | kw


def _decision_data(did, iid=TEAM, seq=1, **kw):
    base = {"id": did, "issue_id": iid, "seq": seq, "log_id": None, "title": "고를 것", "body": "본문",
            "options": ["가", "나"], "default_opt": None, "default_note": "", "step": "", "state": "open",
            "answer": "", "answer_opt": None, "answered_at": None, "answered_by": None, "answered_login": "",
            "created": _ago(0), "carried_from": None, "carried_to": None}
    return base | kw


def _outbox(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM sync_outbox ORDER BY id")]


def _row(conn, sql, *args):
    return conn.execute(sql, args).fetchone()


# ── 개체마다 ─────────────────────────────────────────────────────────

def test_issue_create_and_update(conn):
    data = _issue_data(160, title="새 팀 이슈", prio="high", assignee="bob", tags="repo:edge")
    _apply(conn, _ch("issue", "create", data, fields=["title", "prio", "assignee", "tags"]))
    r = _row(conn, "SELECT * FROM issue WHERE id=160")
    assert (r["title"], r["prio"], r["assignee"], r["tags"]) == ("새 팀 이슈", "high", "bob", "repo:edge")
    assert (r["created"], r["src_kind"], r["src_detail"], r["sync_seq"], r["created_login"]) == \
        (data["created"], "web", "폼", 7, "bob")
    # 고치기 — fields 의 칸만 쓴다(body 는 서버 data 에 있어도 fields 에 없으면 그대로)
    upd = data | {"title": "고친 제목", "body": "서버 본문", "state": "done", "closed_login": "bob",
                  "done_at": _ago(0), "sync_seq": 9, "created": "1999-01-01T00:00:00", "src_kind": "cli"}
    conn.execute("UPDATE issue SET rank=5 WHERE id=160")    # 각자 칸 — 표지 밖이지만 트리거 대상이 아니다
    conn.commit()
    _apply(conn, _ch("issue", "update", upd, fields=["title", "state"]))
    r = _row(conn, "SELECT * FROM issue WHERE id=160")
    assert (r["title"], r["state"], r["body"]) == ("고친 제목", "done", "")
    assert (r["closed_login"], r["done_at"], r["sync_seq"]) == ("bob", upd["done_at"], 9)
    assert (r["created"], r["src_kind"]) == (data["created"], "web")     # 만들 때만 쓰는 칸은 그대로
    assert r["rank"] == 5


def test_log_append_idempotent(conn):
    log = {"id": 700, "issue_id": TEAM, "at": _ago(0), "text": "서버 로그", "by": "bob", "src_kind": "cli",
           "src_detail": "s"}
    _apply(conn, _ch("log", "append", log))
    _apply(conn, _ch("log", "append", log | {"text": "다시 온 같은 줄"}))
    rows = conn.execute("SELECT * FROM issue_log WHERE issue_id=?", (TEAM,)).fetchall()
    assert [(r["id"], r["text"], r["src_kind"], r["src_detail"]) for r in rows] == [(700, "서버 로그", "cli", "s")]


def test_decision_upsert(conn):
    _apply(conn, _ch("decision", "create", _decision_data(300)))
    r = _row(conn, "SELECT * FROM issue_decision WHERE id=300")
    assert (r["state"], json.loads(r["options"]), r["seq"]) == ("open", ["가", "나"], 1)
    conn.execute("UPDATE issue_decision SET notified_at='x' WHERE id=300")   # 각자 칸
    conn.commit()
    ans = _decision_data(300, state="answered", answer="가", answer_opt=0, answered_at=_ago(0),
                         answered_by="user", answered_login="bob")
    _apply(conn, _ch("decision", "answer", ans))
    r = _row(conn, "SELECT * FROM issue_decision WHERE id=300")
    assert (r["state"], r["answer"], r["answer_opt"], r["answered_by"], r["answered_login"]) == \
        ("answered", "가", 0, "user", "bob")
    assert r["notified_at"] == "x"


def test_report_meta_queues_fetch(conn):
    team_fixture.team_issue(conn, 152, state="done", updated=_ago(40), size="S")
    team_fixture.team_issue(conn, 153, state="done", updated=_ago(3), size="S")
    rep = lambda rid, iid: {"id": rid, "issue_id": iid, "title": "리포트", "bytes": 10, "created": _ago(0),
                            "verdict": "", "commit_sha": "", "no_change_reason": "", "sha256": f"h{rid}",
                            "bundle_files": 2, "bundle_bytes": 20}
    ctx = _apply(conn, _ch("report", "append", rep(800, TEAM)), _ch("report", "append", rep(801, 152)),
                 _ch("report", "append", rep(802, 153)))
    r = _row(conn, "SELECT * FROM issue_report WHERE id=800")
    assert (r["sha256"], r["bundle_files"], r["bundle_bytes"]) == ("h800", 2, 20)
    fetch = {r["id"]: (r["kind"], r["issue_id"], r["sha256"], r["state"])
             for r in conn.execute("SELECT * FROM team_fetch")}
    assert fetch == {800: ("report", TEAM, "h800", "wait"), 801: ("report", 152, "h801", "lazy"),
                     802: ("report", 153, "h802", "wait")}
    assert ("fetch", "report", 800) in ctx.after and ("fetch", "report", 801) not in ctx.after


def test_file_meta_queues_lazy(conn):
    f = {"id": 900, "issue_id": TEAM, "name": "a.png", "bytes": 3, "created": _ago(0), "note": "", "evidence": 0,
         "sha256": "fh"}
    _apply(conn, _ch("file", "append", f))
    _apply(conn, _ch("file", "update", f | {"note": "설명", "evidence": 1}, fields=["note", "evidence"]))
    r = _row(conn, "SELECT * FROM issue_file WHERE id=900")
    assert (r["name"], r["note"], r["evidence"], r["sha256"]) == ("a.png", "설명", 1, "fh")
    assert [tuple(r) for r in conn.execute("SELECT kind, id, issue_id, sha256, state FROM team_fetch")] == \
        [("file", 900, TEAM, "fh", "lazy")]


def test_todo_upsert(conn):
    t = {"id": 950, "issue_id": TEAM, "report_id": 800, "label": "확인", "text": "눌러 보기", "created": _ago(0),
         "done_at": None, "done_login": ""}
    _apply(conn, _ch("todo", "append", t))
    _apply(conn, _ch("todo", "update", t | {"done_at": _ago(0), "done_login": "bob", "text": "바뀌지 않는다"},
                     fields=["done_at", "done_login"]))
    r = _row(conn, "SELECT * FROM human_todo WHERE id=950")
    assert (r["text"], r["done_login"]) == ("눌러 보기", "bob") and r["done_at"]


def test_commit_replaces_temp_commit(conn):
    tracker.commit_add(conn, TEAM, "a" * 40, "임시")          # 표지 밖 — 임시 번호, 보낼 칸 한 줄
    temp = _row(conn, "SELECT id FROM issue_commit WHERE issue_id=?", TEAM)["id"]
    assert temp > 10_000_000 and [r["entity"] for r in _outbox(conn)] == ["commit"]
    c = {"id": 600, "issue_id": TEAM, "sha": "a" * 40, "subject": "서버", "at": _ago(0), "branch": "main",
         "source": "push", "gh_repo": "o/r", "recorded": _ago(0)}
    _apply(conn, _ch("commit", "append", c), _ch("commit", "append", c | {"id": 601, "sha": "b" * 40}))
    assert [r[0] for r in conn.execute("SELECT id FROM issue_commit WHERE issue_id=? ORDER BY id", (TEAM,))] == \
        [600, 601]
    assert _outbox(conn) == []
    _apply(conn, _ch("commit", "append", c))      # 다시 와도 하나
    assert _row(conn, "SELECT COUNT(*) FROM issue_commit")[0] == 2


def _project(conn, key, name=None, team=0):
    conn.execute("INSERT INTO project(key, name, created, updated, team) VALUES(?, ?, ?, ?, ?)",
                 (key, name or key, _ago(0), _ago(0), team))
    conn.commit()
    return _row(conn, "SELECT id FROM project WHERE key=?", key)["id"]


def _links(conn, iid):
    return sorted(r[0] for r in conn.execute(
        "SELECT p.key FROM issue_project ip JOIN project p ON p.id=ip.project_id WHERE ip.issue_id=?", (iid,)))


def test_issue_projects_keeps_personal_links(conn):
    mine, t1, _t2 = _project(conn, "mine"), _project(conn, "t1", team=1), _project(conn, "t2", team=1)
    with teamschema.applying(conn, "seed"):
        conn.executemany("INSERT INTO issue_project(issue_id, project_id) VALUES(?, ?)", [(TEAM, mine), (TEAM, t1)])
    _apply(conn, _ch("issue_projects", "set", {"issue_id": TEAM, "projects": ["t2", "모르는키"]}))
    assert _links(conn, TEAM) == ["mine", "t2"]


def test_issue_deps_keeps_personal_deps(conn):
    with teamschema.applying(conn, "seed"):
        conn.executemany("INSERT INTO issue_dep(issue_id, dep_id, created, proposed) VALUES(?, ?, ?, ?)",
                         [(TEAM, 20005, _ago(0), 0), (TEAM, TEAM + 1, _ago(0), 1)])
    _apply(conn, _ch("issue_deps", "set", {"issue_id": TEAM, "deps": [152]}))
    assert [tuple(r) for r in conn.execute("SELECT dep_id, proposed FROM issue_dep WHERE issue_id=? ORDER BY dep_id",
                                           (TEAM,))] == [(152, 0), (20005, 0)]


def test_person_and_setting(conn):
    _apply(conn, _ch("person", "upsert", {"login": "bob", "name": "밥", "disabled": 0}),
           _ch("setting", "upsert", {"key": "team_merge.auto", "value": "1"}))
    _apply(conn, _ch("person", "upsert", {"login": "bob", "name": "밥", "disabled": 1}))
    assert tuple(_row(conn, "SELECT login, name, disabled FROM team_person")) == ("bob", "밥", 1)
    assert tracker.setting_get(conn, "team.srv.team_merge.auto") == "1"
    assert tracker.setting_get(conn, "team_merge.auto") in (None, "")


def test_person_delete_removes_copy_and_replay_ends_the_same(conn):
    """서버가 잘못 넣은 사람을 지웠다(이슈 #20104) — 사본에서 빠지고, 처음부터 다시 받아도(넣고 지우고 다시 넣기) 끝이 같다."""
    add = _ch("person", "upsert", {"login": "Sonhwang", "name": "손", "disabled": 0})
    gone = _ch("person", "delete", {"login": "Sonhwang", "name": "손", "disabled": 1})
    _apply(conn, add, _ch("person", "upsert", {"login": "carol", "name": "캐럴", "disabled": 0}))
    _apply(conn, gone)
    assert [r[0] for r in conn.execute("SELECT login FROM team_person ORDER BY login")] == ["carol"]
    _apply(conn, add, gone, _ch("person", "upsert", {"login": "sonhwang", "name": "손", "disabled": 0}))
    assert [tuple(r) for r in conn.execute("SELECT login, disabled FROM team_person ORDER BY login")] == [
        ("carol", 0), ("sonhwang", 0)]


def test_person_delete_on_old_apply_leaves_a_disabled_row():
    """옛 콘솔은 `delete` 를 모르고 upsert 로 넣는다 — 서버가 `disabled` 1 을 실으므로 켜진 사람으로 되살아나지 않는다.
    옛 길(`apply_person`)에 지우기 행의 data 를 그대로 넣어 잰다."""
    c = tracker.connect()
    try:
        team_fixture.joined(c)
        teamapply.apply_person(c, {"login": "Sonhwang", "name": "손", "disabled": 1})
        assert tuple(_row(c, "SELECT login, disabled FROM team_person")) == ("Sonhwang", 1)
    finally:
        c.close()


# ── 아직 안 간 내 쓰기 ────────────────────────────────────────────────

def test_pending_fields_are_skipped(conn):
    tracker.update(conn, TEAM, title="내가 고친 제목")
    assert teamapply.pending_fields(conn, TEAM) == {"title"}
    _apply(conn, _ch("issue", "update", _issue_data(TEAM, title="서버 제목", prio="high", assignee="alice"),
                     fields=["title", "prio"]))
    r = _row(conn, "SELECT title, prio FROM issue WHERE id=?", TEAM)
    assert tuple(r) == ("내가 고친 제목", "high")
    # 보낸 뒤(done)에는 건너뛰지 않는다
    conn.execute("UPDATE sync_outbox SET state='done'")
    conn.commit()
    assert teamapply.pending_fields(conn, TEAM) == set()


def test_unsent_answer_is_not_overwritten(conn):
    _apply(conn, _ch("decision", "create", _decision_data(300)))
    tracker.answer_decision(conn, 300, answer="내 답", by="user")         # 보낼 칸 decision_answer pending
    srv = _decision_data(300, state="answered", answer="남의 답", answer_opt=1, answered_at=_ago(0),
                         answered_by="user", answered_login="bob", title="서버가 고친 제목")
    ctx = _apply(conn, _ch("decision", "answer", srv))
    r = _row(conn, "SELECT * FROM issue_decision WHERE id=300")
    assert (r["answer"], r["answered_login"], r["title"]) == ("내 답", "", "서버가 고친 제목")
    assert ctx.after == []


def test_null_parent_keeps_personal_parent(conn):
    with teamschema.applying(conn, "seed"):
        conn.execute("UPDATE issue SET parent_id=20005 WHERE id=?", (TEAM,))
        conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (TEAM, TEAM + 1))
    _apply(conn, _ch("issue", "update", _issue_data(TEAM, parent_id=None, assignee="alice"), fields=["parent_id"]),
           _ch("issue", "update", _issue_data(TEAM + 1, parent_id=None, assignee="carol"), fields=["parent_id"]))
    assert _row(conn, "SELECT parent_id FROM issue WHERE id=?", TEAM)[0] == 20005
    assert _row(conn, "SELECT parent_id FROM issue WHERE id=?", TEAM + 1)[0] is None


def test_live_line_skips_whole_set_changes(conn):
    """브리프 밖 — 아직 안 간 통째 바꾸기(프로젝트·선행)·「했다」는 받은 값으로 덮지 않는다(나중 도착이 이긴다)."""
    t2 = _project(conn, "t2", team=1)
    tracker.set_issue_projects(conn, TEAM, [t2])                             # issue_projects pending
    _apply(conn, _ch("issue_projects", "set", {"issue_id": TEAM, "projects": []}))
    assert _links(conn, TEAM) == ["t2"]
    conn.execute("UPDATE sync_outbox SET state='done'")
    conn.commit()
    _apply(conn, _ch("issue_projects", "set", {"issue_id": TEAM, "projects": []}))
    assert _links(conn, TEAM) == []


def test_apply_writes_no_outbox(conn):
    t2 = _project(conn, "t2", team=1)
    assert t2
    ctx = _ctx(seen=set())
    _apply(conn,
           _ch("issue", "create", _issue_data(170, assignee="alice")),
           _ch("issue", "update", _issue_data(TEAM, title="새", assignee="alice"), fields=["title"]),
           _ch("log", "append", {"id": 701, "issue_id": TEAM, "at": _ago(0), "text": "x", "by": "bob"}),
           _ch("decision", "create", _decision_data(301)),
           _ch("decision", "answer", _decision_data(301, state="answered", answer="가", answered_by="user")),
           _ch("report", "append", {"id": 803, "issue_id": TEAM, "title": "r", "bytes": 1, "created": _ago(0),
                                    "verdict": "", "commit_sha": "", "no_change_reason": "", "sha256": "",
                                    "bundle_files": 0, "bundle_bytes": 0}),
           _ch("file", "append", {"id": 901, "issue_id": TEAM, "name": "f", "bytes": 1, "created": _ago(0),
                                  "note": "", "evidence": 0, "sha256": ""}),
           _ch("todo", "append", {"id": 951, "issue_id": TEAM, "report_id": 803, "label": "", "text": "t",
                                  "created": _ago(0), "done_at": None, "done_login": ""}),
           _ch("commit", "append", {"id": 602, "issue_id": TEAM, "sha": "c" * 40, "subject": "", "at": "",
                                    "branch": "", "source": "", "gh_repo": "", "recorded": _ago(0)}),
           _ch("issue_projects", "set", {"issue_id": TEAM, "projects": ["t2"]}),
           _ch("issue_deps", "set", {"issue_id": TEAM, "deps": [TEAM + 1]}),
           _ch("repo", "upsert", {"key": "tr", "label": "팀", "github": "o/tr", "base": "main", "project": "t2",
                                  "enabled": 1}),
           _ch("project", "upsert", {"key": "t3", "name": "셋", "state": "active", "brief": ""}),
           _ch("person", "upsert", {"login": "bob", "name": "밥", "disabled": 0}),
           _ch("setting", "upsert", {"key": "k", "value": "v"}),
           ctx=ctx)
    assert _outbox(conn) == []
    assert {("issue", 170), ("issue", TEAM), ("issue_log", 701), ("issue_decision", 301), ("issue_report", 803),
            ("issue_file", 901), ("human_todo", 951), ("issue_commit", 602)} <= ctx.seen


# ── 부딪힘 다섯(판 E 3.6) ─────────────────────────────────────────────

REPO_COLS = {"key", "label", "github", "base", "project_id", "manifest_path", "enabled", "maint_executor",
             "merge_executor", "created", "updated", "merge_redirect", "team", "home"}
ADOPT_CHANGED = {"team", "label", "project_id", "enabled", "updated"}
ADOPT_UNCHANGED = {"key", "github", "base", "manifest_path", "maint_executor", "merge_executor", "created",
                   "merge_redirect", "home"}      # home: 내 PC 가운데 어디에 저장소가 있나 — 이 관제소만의 값


def _repo(conn, key, github, **kw):
    row = {"key": key, "label": "개인", "github": github, "base": "develop", "manifest_path": "x/repo.toml",
           "enabled": 0, "maint_executor": "ex1", "merge_executor": "ex2", "created": "2000-01-01T00:00:00",
           "updated": "2000-01-01T00:00:00", "merge_redirect": "https://elsewhere"} | kw
    conn.execute(f"INSERT INTO repo({', '.join(row)}) VALUES({', '.join('?' for _ in row)})", tuple(row.values()))
    conn.commit()


def _reconcile(conn, fn, row):
    with teamschema.applying(conn, "t"):
        return fn(conn, row)


def test_rule_g_adopts_keeps_merge_cols(conn):
    assert {r[1] for r in conn.execute("PRAGMA table_info(repo)")} == REPO_COLS == ADOPT_CHANGED | ADOPT_UNCHANGED
    tp = _project(conn, "tp", team=1)
    _repo(conn, "edge", "Org/Edge", home="lap")
    before = dict(_row(conn, "SELECT * FROM repo WHERE key='edge'"))
    got = _reconcile(conn, teamapply.reconcile_repo,
                     {"key": "edge", "label": "팀 엣지", "github": "org/edge", "base": "main", "project": "tp",
                      "enabled": 1})
    after = dict(_row(conn, "SELECT * FROM repo WHERE key='edge'"))
    assert got == "ㄱ"
    assert (after["team"], after["label"], after["project_id"], after["enabled"]) == (1, "팀 엣지", tp, 1)
    assert {c: after[c] for c in ADOPT_UNCHANGED} == {c: before[c] for c in ADOPT_UNCHANGED}
    assert _row(conn, "SELECT COUNT(*) FROM team_conflict")[0] == 0


def test_rule_n_records_conflict_no_change(conn):
    _repo(conn, "edge", "me/edge")
    before = dict(_row(conn, "SELECT * FROM repo WHERE key='edge'"))
    got = _reconcile(conn, teamapply.reconcile_repo,
                     {"key": "edge", "label": "팀", "github": "org/edge", "base": "main", "project": "", "enabled": 1})
    assert got == "ㄴ"
    assert dict(_row(conn, "SELECT * FROM repo WHERE key='edge'")) == before
    c = _row(conn, "SELECT * FROM team_conflict")
    assert (c["kind"], c["key"], c["rule"]) == ("repo", "edge", "ㄴ") and "me/edge" in c["detail"]


def test_rule_d_inserts_team_keeps_personal(conn):
    _repo(conn, "mine", "org/edge")
    got = _reconcile(conn, teamapply.reconcile_repo,
                     {"key": "edge", "label": "팀", "github": "org/edge", "base": "main", "project": "", "enabled": 1})
    assert got == "ㄷ"
    rows = {r["key"]: (r["team"], r["github"]) for r in conn.execute("SELECT * FROM repo")}
    assert rows == {"mine": (0, "org/edge"), "edge": (1, "org/edge")}
    assert tuple(_row(conn, "SELECT kind, key, rule FROM team_conflict")) == ("repo", "edge", "ㄷ")
    # 같은 키가 다시 오면 이미 팀 행 — same
    assert _reconcile(conn, teamapply.reconcile_repo,
                      {"key": "edge", "label": "팀2", "github": "org/edge", "base": "x", "project": "",
                       "enabled": 1}) == "same"
    assert _row(conn, "SELECT label, base FROM repo WHERE key='edge'")[:] == ("팀2", "main")


def test_rule_new_repo(conn):
    assert _reconcile(conn, teamapply.reconcile_repo,
                      {"key": "fresh", "label": "새", "github": "o/f", "base": "main", "project": "",
                       "enabled": 1}) == "new"
    assert tuple(_row(conn, "SELECT team, base FROM repo WHERE key='fresh'")) == (1, "main")


def test_rule_r_project_link_not_bound(conn):
    mine = _project(conn, "P1", "개인 P1")
    got = _reconcile(conn, teamapply.reconcile_project, {"key": "P1", "name": "팀 P1", "state": "active", "brief": ""})
    assert got == "ㄹ"
    assert tuple(_row(conn, "SELECT name, team FROM project WHERE id=?", mine)) == ("개인 P1", 0)
    assert tuple(_row(conn, "SELECT kind, key, rule FROM team_conflict")) == ("project", "P1", "ㄹ")
    _apply(conn, _ch("issue_projects", "set", {"issue_id": TEAM, "projects": ["P1"]}))
    assert _links(conn, TEAM) == []


def test_rule_m_info_only(conn):
    _project(conn, "mine", "공용")
    got = _reconcile(conn, teamapply.reconcile_project, {"key": "team1", "name": "공용", "state": "active",
                                                         "brief": "팀"})
    assert got == "ㅁ"
    rows = {r["key"]: (r["name"], r["team"]) for r in conn.execute("SELECT * FROM project")}
    assert rows == {"mine": ("공용", 0), "team1": ("공용", 1)}
    assert tuple(_row(conn, "SELECT kind, key, rule FROM team_conflict")) == ("project", "team1", "ㅁ")
    # 팀 프로젝트라 연결은 묶인다
    _apply(conn, _ch("issue_projects", "set", {"issue_id": TEAM, "projects": ["team1"]}))
    assert _links(conn, TEAM) == ["team1"]
    assert _reconcile(conn, teamapply.reconcile_project, {"key": "team1", "name": "공용2", "state": "done",
                                                          "brief": ""}) == "same"


def test_adopt_project_keeps_local_cols_and_records_brief(conn):
    pid = _project(conn, "P1", "개인 P1")
    with conn:
        conn.execute("UPDATE project SET branch='feat', default_repo='edge', maint=1, brief='옛 브리프' WHERE id=?", (pid,))
        conn.execute("INSERT INTO project_milestone(project_id, label, due) VALUES(?, '첫 판', '2026-12-31')", (pid,))
    _reconcile(conn, teamapply.reconcile_project, {"key": "P1", "name": "팀 P1", "state": "active", "brief": ""})
    before = dict(_row(conn, "SELECT * FROM project WHERE id=?", pid))
    got = teamapply.adopt_project(conn, {"key": "P1", "name": "팀 P1", "state": "paused", "brief": "팀 브리프"})
    after = dict(_row(conn, "SELECT * FROM project WHERE id=?", pid))
    assert got == {"id": pid, "brief_changed": True}
    assert (after["team"], after["name"], after["state"], after["brief"]) == (1, "팀 P1", "paused", "팀 브리프")
    assert {c: after[c] for c in ("key", "branch", "default_repo", "maint", "created")} == \
           {c: before[c] for c in ("key", "branch", "default_repo", "maint", "created")}
    assert _row(conn, "SELECT brief FROM project_rev WHERE project_id=? ORDER BY id DESC", pid)[0] == "팀 브리프"
    assert _row(conn, "SELECT COUNT(*) FROM project_milestone WHERE project_id=?", pid)[0] == 1
    assert _row(conn, "SELECT COUNT(*) FROM team_conflict")[0] == 0
    assert tracker.setting_get(conn, "team.resync") == "1"
    assert not conn.in_transaction


def test_adopt_project_same_brief_and_unknown_state(conn):
    pid = _project(conn, "P2", "개인 P2")
    with conn:
        conn.execute("UPDATE project SET brief='같은 글' WHERE id=?", (pid,))
    got = teamapply.adopt_project(conn, {"key": "P2", "name": "팀 P2", "state": "weird", "brief": "같은 글"})
    assert got == {"id": pid, "brief_changed": False}
    assert tuple(_row(conn, "SELECT team, state FROM project WHERE id=?", pid)) == (1, "active")
    assert _row(conn, "SELECT COUNT(*) FROM project_rev WHERE project_id=?", pid)[0] == 0
    assert tracker.setting_get(conn, "team.resync") == "1"
    assert not conn.in_transaction


def test_adopt_project_refuses_missing_or_team(conn):
    with pytest.raises(ValueError, match="없다"):
        teamapply.adopt_project(conn, {"key": "nope", "name": "x", "state": "active", "brief": ""})
    _project(conn, "tp", team=1)
    with pytest.raises(ValueError, match="이미 팀"):
        teamapply.adopt_project(conn, {"key": "tp", "name": "x", "state": "active", "brief": ""})
    assert tracker.setting_get(conn, "team.resync") == ""
    assert not conn.in_transaction


# ── 넣은 뒤 할 일 ─────────────────────────────────────────────────────

def _answered(did=300, iid=TEAM):
    return _decision_data(did, iid=iid, state="answered", answer="가", answer_opt=0, answered_at=_ago(0),
                          answered_by="user", answered_login="bob")


def test_others_answer_on_my_issue_resumes(conn, monkeypatch):
    import batch
    calls = []
    monkeypatch.setattr(batch, "resume_on_decision", lambda c, iid, **kw: calls.append((c, iid, kw)) or ("", ""))
    _apply(conn, _ch("decision", "create", _decision_data(300), by="alice"),
           _ch("decision", "create", _decision_data(310, iid=TEAM + 1), by="bob"))
    ctx = _apply(conn, _ch("decision", "answer", _answered(), by="bob"))
    assert ctx.after == [("resume", TEAM, "user")]
    teamapply.run_after(conn, ctx)
    assert calls == [(conn, TEAM, {"by": "user", "source": "answer"})]
    # 같은 답이 다시 와도(겹친 받기) 또 부르지 않는다
    assert _apply(conn, _ch("decision", "answer", _answered(), by="bob")).after == []
    # 내 답 — 부르지 않는다
    _apply(conn, _ch("decision", "create", _decision_data(302, seq=2), by="alice"))
    assert _apply(conn, _ch("decision", "answer", _answered(302) | {"seq": 2}, by="alice")).after == []
    # 남의 담당 이슈 — 부르지 않는다
    assert _apply(conn, _ch("decision", "answer", _answered(310, iid=TEAM + 1), by="bob")).after == []


def test_run_after_swallows_errors(conn, monkeypatch, capsys):
    import batch
    import notify

    def boom(*a, **kw):
        raise RuntimeError("터짐")
    sent = []
    monkeypatch.setattr(batch, "resume_on_decision", boom)
    monkeypatch.setattr(notify, "emit_detail", lambda *a, **kw: sent.append(a) or (False, "quiet"))
    ctx = _ctx()
    ctx.after += [("resume", TEAM, "user"), ("notify", "제목", "본문", TEAM), ("fetch", "report", 1)]
    teamapply.run_after(conn, ctx)
    assert sent == [("team", "제목")]
    assert "터짐" in capsys.readouterr().err


def _capture_notify(monkeypatch, pushed=True):
    import notify
    sent = []
    monkeypatch.setattr(notify, "emit_detail", lambda kind, title, **kw: sent.append((kind, title, kw))
                        or (pushed, ""))
    return sent


def test_assigned_to_me_notifies(conn, monkeypatch):
    sent = _capture_notify(monkeypatch)
    ctx = _apply(conn, _ch("issue", "update", _issue_data(TEAM + 1, title="팀 둘", assignee="alice"),
                           fields=["assignee"], by="bob"))
    assert ctx.after == [("notify", f"#{TEAM + 1} 담당이 나에게 넘어왔다(bob)", "팀 둘", TEAM + 1)]
    teamapply.run_after(conn, ctx)
    assert [(k, t, kw["issue_id"]) for k, t, kw in sent] == [("team", f"#{TEAM + 1} 담당이 나에게 넘어왔다(bob)", TEAM + 1)]
    assert sent[0][2]["url"].endswith(f"/issues/{TEAM + 1}")
    # 이미 내 담당이면(다시 온 변경), 내가 나에게 맡겼으면, 남에게 갔으면 — 알리지 않는다
    assert _apply(conn, _ch("issue", "update", _issue_data(TEAM + 1, assignee="alice"), fields=["assignee"],
                            by="bob")).after == []
    assert _apply(conn, _ch("issue", "update", _issue_data(TEAM, assignee="carol"), fields=["assignee"],
                            by="bob")).after == []
    assert _apply(conn, _ch("issue", "update", _issue_data(TEAM, assignee="alice"), fields=["assignee"],
                            by="alice")).after == []


def test_others_decision_on_my_issue_notifies(conn, monkeypatch):
    sent = _capture_notify(monkeypatch)
    log = {"id": 702, "issue_id": TEAM, "at": _ago(0), "text": f"{tracker.DECISION_PREFIX} 무엇을 고를까\n보기 가·나",
           "by": "bob", "src_kind": "cli", "src_detail": ""}
    ctx = _apply(conn, _ch("log", "append", log, by="bob"),
                 _ch("decision", "create", _decision_data(300, log_id=702), by="bob"))
    teamapply.run_after(conn, ctx)
    assert len(sent) == 1
    kind, title, kw = sent[0]
    assert (kind, title) == ("decision", f"🧭 결정 필요: #{TEAM} 팀")
    assert kw["body"] == "무엇을 고를까\n보기 가·나"
    assert kw["url"].endswith("/decisions?d=300") and kw["prio"] == 4 and kw["issue_id"] == TEAM
    assert kw["tags"] == ["compass"]
    assert _row(conn, "SELECT notified_at FROM issue_decision WHERE id=300")[0]    # 닿았으면 박는다
    # 내가 만든 결정·남의 담당 이슈의 결정·다시 온 만들기 — 알리지 않는다
    assert _apply(conn, _ch("decision", "create", _decision_data(303, seq=2), by="alice")).after == []
    assert _apply(conn, _ch("decision", "create", _decision_data(311, iid=TEAM + 1), by="bob")).after == []
    assert _apply(conn, _ch("decision", "create", _decision_data(300, log_id=702), by="bob")).after == []
