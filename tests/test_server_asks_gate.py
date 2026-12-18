"""팀원 요청(이슈 #20494 판 1 Task 1) — 표, 요청 토큰, 「볼 수 있는 사람」의 문.

문은 하나의 일을 두 쪽에서 말한다. 못 보는 요청은 없는 번호와 똑같이 답하고(404, 본문 검사보다 앞), 볼 수 있는 요청은
일반 쓰기를 409 `use_ask` 로 거절한다. 시험은 서버 `api` 의 라우트 표를 한 줄도 빼지 않고 걸어 숨은 번호가 새는 길이 없음을 잰다.
요청 행은 시험이 `ask`·`issue` 표에 바로 넣는다(`server_ask_fixture.make_ask`). 사람은 alice, bob 과 carol 이다."""
import re
import sqlite3
import types

import pytest

import tracker

from relay_fixture import FakeConsole, RelayRun
from server import api, asks, conntoken, db, journal, people_srv, relay, schema
from server_ask_fixture import all_ask, make_ask, picked_ask, run, pair_ask      # noqa: F401
from server_api_fixture import op

NOT_FOUND = (404, "not_found", "없는 이슈다")


def _code(res):
    return res[0], res[2].get("error"), res[2].get("message")


# ── 요청 토큰 ─────────────────────────────────────────────────────────

def test_ask_token_is_refused_everywhere_but_asks(run):
    for m, p in (("GET", "/changes?after=0"), ("GET", "/people"), ("POST", "/issues"), ("GET", "/me"),
                 ("GET", "/repos"), ("GET", "/issues/1"), ("POST", "/login-code"), ("GET", "/usage?since=2026-01-01&until=2026-01-02")):
        code, _, out = run.api.call(m, p, {"op_id": op()} if m == "POST" else None, token=run.ask_token)
        assert (code, out["error"]) == (403, "ask_only"), (m, p)


def test_connection_token_still_works_and_ask_token_does_not_reach_machine_endpoints(run):
    assert run.api.get("/me")[0] == 200
    code, _, out = run.api.call("POST", "/teamjobs/turn", {"op_id": op()}, token=run.ask_token)
    assert (code, out["error"]) == (403, "machine_only")


def test_check_kind_ask_endpoint_takes_both_person_tokens():
    person = api.Caller(1, "alice", "A", 1, "x", "", "")
    ask = api.Caller(1, "alice", "A", 2, "x", "", "", scope=conntoken.ASK)
    machine = api.Caller(9, "machine:r", "r", 3, "x", "", "", kind=conntoken.MACHINE)
    api.check_kind(person, "ask")
    api.check_kind(ask, "ask")
    api.check_kind(person, "person")
    for who, allowed, err in ((ask, "person", "ask_only"), (machine, "ask", "machine_not_allowed"),
                              (machine, "person", "machine_not_allowed"), (ask, conntoken.MACHINE, "machine_only"),
                              (person, conntoken.MACHINE, "machine_only")):
        with pytest.raises(api.ApiError) as e:
            api.check_kind(who, allowed)
        assert (e.value.code, e.value.error) == (403, err), (who.scope, allowed)


def test_ask_token_counts_toward_the_ten_cap(run):
    uid = run.user_id("alice")
    live = run.conn.execute("SELECT COUNT(*) FROM conn_token WHERE user_id=? AND revoked_at=''", (uid,)).fetchone()[0]
    for i in range(conntoken.MAX_PER_PERSON - live):
        conntoken.issue(run.conn, uid, f"x{i}", scope=conntoken.ASK)
    with pytest.raises(conntoken.TooMany):
        conntoken.issue(run.conn, uid, "넘침")
    with pytest.raises(ValueError):
        conntoken.issue(run.conn, uid, "이상한 갈래", scope="admin")


def test_lookup_and_list_carry_the_scope(run):
    row = conntoken.lookup(run.conn, run.ask_token)
    assert row["scope"] == conntoken.ASK == "ask"
    assert conntoken.lookup(run.conn, run.tokens["alice"])["scope"] == ""
    rows = {r["label"]: r["scope"] for r in conntoken.list_for(run.conn, run.user_id("alice"))}
    assert rows == {"alice-pc": "", "alice-ask": "ask"}


def test_old_db_gets_the_scope_column(tmp_path):
    c = sqlite3.connect(str(tmp_path / "old.db"))
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE conn_token (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,"
              " label TEXT NOT NULL DEFAULT '', token_hash TEXT NOT NULL UNIQUE, created TEXT NOT NULL,"
              " last_used TEXT NOT NULL DEFAULT '', last_version TEXT NOT NULL DEFAULT '',"
              " revoked_at TEXT NOT NULL DEFAULT '', repo_key TEXT NOT NULL DEFAULT '')")
    c.execute("INSERT INTO conn_token(user_id, label, token_hash, created) VALUES (1, 'old', 'h', '2026-01-01T00:00:00')")
    c.commit()
    schema.ensure(c)
    schema.ensure(c)                                   # 두 번째도 같다
    assert c.execute("SELECT scope FROM conn_token").fetchone()[0] == ""
    have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"ask", "ask_draft", "ask_file"} <= have and {"ask", "ask_draft", "ask_file"} <= set(schema.TABLES)
    c.close()


def test_ask_tables_have_exactly_the_spec_columns(run):
    cols = lambda t: [r[1] for r in run.conn.execute(f"PRAGMA table_info({t})")]      # noqa: E731
    assert cols("ask") == ["issue_id", "from_login", "to_login", "state", "due_at", "back_count", "items", "visible",
                           "viewers", "sent_at", "turned_at"]
    assert cols("ask_draft") == ["id", "owner_id", "kind", "issue_id", "body", "by", "rev", "updated"]
    assert cols("ask_file") == ["id", "owner_id", "draft_id", "issue_id", "name", "sha256", "bytes", "days", "expires"]


# ── 볼 수 있는 사람 ───────────────────────────────────────────────────

def test_can_see_matrix_is_case_insensitive(run, pair_ask, all_ask, picked_ask):
    c = run.conn
    for who, seen in (("alice", True), ("BOB", True), ("carol", False)):
        assert asks.can_see(c, who, pair_ask) is seen, who
    assert asks.can_see(c, "carol", all_ask) and asks.can_see(c, "CAROL", picked_ask) and asks.can_see(c, "Bob", picked_ask)
    assert not asks.can_see(c, "dave", picked_ask)
    assert asks.can_see(c, "carol", 999999) is True                # 요청이 아닌(없는) 번호는 참 — 없음 판정은 부르는 쪽 몫
    plain = run.api.new_issue("그냥 팀 일")
    assert asks.can_see(c, "carol", plain) is True
    assert asks.hidden_ids(c, "carol") == frozenset({pair_ask})
    assert asks.hidden_ids(c, "CAROL") == frozenset({pair_ask})
    assert asks.hidden_ids(c, "alice") == frozenset()
    assert asks.ask_of(c, pair_ask)["to_login"] == "bob" and asks.ask_of(c, plain) is None


def test_unknown_visible_value_fails_closed(run):
    iid = make_ask(run, visible="whatever")
    assert asks.can_see(run.conn, "alice", iid) and asks.can_see(run.conn, "bob", iid)
    assert not asks.can_see(run.conn, "carol", iid)


def test_ask_row_shape(run, pair_ask):
    run.conn.execute("INSERT INTO ask_file(owner_id, issue_id, name, sha256, bytes, days, expires)"
                     " VALUES (1, ?, 'a.txt', 'x', 5, 7, 123)", (pair_ask,))
    run.conn.commit()
    row = journal.ask_row(run.conn, pair_ask)
    assert list(row) == ["issue_id", "from", "to", "state", "due_at", "back_count", "items", "visible", "viewers",
                         "sent_at", "turned_at", "files"]
    assert (row["from"], row["to"], row["visible"], row["viewers"]) == ("alice", "bob", "pair", [])
    assert row["items"] == [{"seq": 1, "kind": "fact"}]
    assert row["files"] == [{"id": 1, "name": "a.txt", "bytes": 5, "expires": 123}]
    assert journal.ask_row(run.conn, 999999) is None and "ask" in journal.ENTITIES


# ── 번호를 받는 길마다: 못 보면 없는 번호처럼 ──────────────────────────

def test_hidden_ask_looks_like_a_missing_issue(run, pair_ask):
    for m, sub in (("GET", ""), ("POST", ""), ("POST", "/logs"), ("POST", "/decisions/1/answer"), ("POST", "/files")):
        hid = run.api.call(m, f"/issues/{pair_ask}{sub}", {"bad": 1} if m == "POST" else None, who="carol")
        gone = run.api.call(m, f"/issues/999999{sub}", {"bad": 1} if m == "POST" else None, who="carol")
        assert (hid[0], hid[2]["error"], hid[2]["message"]) == (gone[0], gone[2]["error"], gone[2]["message"]) == NOT_FOUND


def _live_table():
    """서버가 단 번호 경로 전부 — `(방법, 정규식 글)`. 시험이 따로 적은 목록이 아니라 `api._table()` 를 그대로 걷는다."""
    return [(m, rx.pattern[len(api.API):]) for m, rx, _ in api._table()]


GATED = ("issues", "reports", "files", "todos")


def test_route_table_has_no_numbered_segment_the_gate_does_not_know():
    """번호 경로의 첫 마디가 문이 아는 넷(이슈·리포트·첨부·할 일)이거나 이슈와 무관한 팀 작업이다 — 새 마디가 생기면 문을 다시 본다."""
    segs = {p.split("/")[1] for _, p in _live_table()}
    assert segs == set(GATED) | {"teamjobs", "asks"}, segs


@pytest.mark.parametrize("method,pat", [(m, p) for m, p in _live_table() if not p.startswith(("/teamjobs", "/asks"))])
def test_every_issue_route_answers_hidden_like_missing(run, pair_ask, method, pat):
    """라우트 표의 모든 번호 경로 — 못 보는 요청의 번호(이슈·리포트·첨부·할 일 어느 쪽이든)는 없는 번호와 같은 코드·오류·글이다.
    본문이 틀려도 같다(404 가 본문 검사보다 앞)."""
    ids = run.rows[pair_ask]
    seg = pat.split("/")[1]
    real = {"issues": pair_ask, "reports": ids["report"], "files": ids["file"], "todos": ids["todo"]}[seg]
    nums = iter([real, 1, 1])
    hid_path = re.sub(r"\(\\d\+\)", lambda m: str(next(nums)), pat)
    nums = iter([999999, 1, 1])
    gone_path = re.sub(r"\(\\d\+\)", lambda m: str(next(nums)), pat)
    for body in (None, {"bad": 1}, {"op_id": op()}):
        if method == "GET" and body is not None:
            continue
        hid = run.api.call(method, hid_path, body, who="carol")
        gone = run.api.call(method, gone_path, body, who="carol")
        assert _code(hid) == _code(gone), (method, hid_path, body, _code(hid), _code(gone))
        assert hid[0] == 404, (method, hid_path)
        assert str(pair_ask) not in str(hid[2]) and "DB 확인" not in str(hid[2])


@pytest.mark.parametrize("method,pat", [(m, p) for m, p in _live_table() if not p.startswith(("/teamjobs", "/asks")) and m == "POST"])
def test_every_general_write_to_a_visible_ask_is_409(run, all_ask, method, pat):
    """볼 수 있는 요청에 일반 끝점으로 쓰면 모두 409 `use_ask` — 물은 사람도, 받은 사람도, 구경하는 사람도 같다. 본문 검사보다 앞이다."""
    ids = run.rows[all_ask]
    seg = pat.split("/")[1]
    real = {"issues": all_ask, "reports": ids["report"], "files": ids["file"], "todos": ids["todo"]}[seg]
    nums = iter([real, 1, 1])
    path = re.sub(r"\(\\d\+\)", lambda m: str(next(nums)), pat)
    for who in ("alice", "bob", "carol"):
        for body in ({"bad": 1}, {"op_id": op()}):
            code, _, out = run.api.call(method, path, body, who=who)
            assert (code, out["error"]) == (409, "use_ask"), (who, path, body)
    assert run.conn.execute("SELECT COUNT(*) FROM team_change WHERE seq > (SELECT MAX(seq) FROM team_change WHERE entity='ask')"
                            ).fetchone()[0] == 0                              # 아무것도 안 썼다


def test_reading_a_visible_ask_still_works_and_hidden_order_is_404_before_409(run, pair_ask, all_ask):
    assert run.api.get(f"/issues/{all_ask}", who="carol")[0] == 200
    assert run.api.get(f"/issues/{pair_ask}", who="bob")[0] == 200
    # 못 보는 사람이 쓰면 409 가 아니라 404 — 409 가 숨은 번호가 있음을 알리면 안 된다
    code, _, out = run.api.post(f"/issues/{pair_ask}/logs", {"text": "x"}, who="carol")
    assert (code, out["error"]) == (404, "not_found")


def test_general_write_to_an_ask_is_409(run, all_ask):     # 물은 사람이 해도 같다
    code, _, out = run.api.post(f"/issues/{all_ask}/logs", {"text": "x"}, who="alice")
    assert (code, out["error"]) == (409, "use_ask")


def test_plain_issues_are_unchanged(run):
    iid = run.api.new_issue("그냥 팀 일")
    assert run.api.post(f"/issues/{iid}/logs", {"text": "x"}, who="carol")[0] == 201
    # 없는 번호의 쓰기는 이제 본문보다 앞서 404 다(없는 것과 못 보는 것이 같아야 해서)
    assert _code(run.api.post("/issues/999999/logs", {"bad": 1}, who="carol")) == NOT_FOUND
    assert _code(run.api.post("/todos/999999", {"bad": 1}, who="carol"))[:2] == (404, "not_found")


# ── 일지 ──────────────────────────────────────────────────────────────

def test_changes_skip_hidden_rows_and_the_cursor_moves(run, pair_ask):
    code, _, out = run.api.changes(0, 1000, who="carol")
    assert all(c["issue_id"] != pair_ask for c in out["changes"]) and out["next"] == out["head"] and out["more"] is False
    assert any(c["issue_id"] == pair_ask for c in run.api.changes(0, 1000, who="bob")[2]["changes"])
    assert any(c["entity"] == "ask" for c in run.api.changes(0, 1000, who="alice")[2]["changes"])
    assert not any(c["entity"] == "ask" for c in out["changes"])


def test_ask_committed_during_the_hide_lookup_never_reaches_carol(run, monkeypatch):
    """숨길 목록을 읽는 사이에 새 비공개 요청이 들어와도 carol 에게 그 줄이 나가지 않는다(행을 먼저 읽고 목록을 나중에 읽는다)."""
    real = asks.hidden_ids
    made = []

    def racing(conn, login):
        got = real(conn, login)
        if not made:      # 서버 스레드 안이라 시험의 연결을 못 쓴다 — 둘째 연결로 넣는다
            c2 = db.connect()
            try:
                shim = types.SimpleNamespace(conn=c2, user_id=lambda login: c2.execute(
                    "SELECT id FROM user WHERE github_login=?", (login,)).fetchone()["id"])
                made.append(make_ask(shim, visible="pair"))
            finally:
                c2.close()
        return got
    monkeypatch.setattr(asks, "hidden_ids", racing)
    _, _, out = run.api.changes(0, 1000, who="carol")
    assert made and not any(c["issue_id"] == made[0] for c in out["changes"])
    monkeypatch.setattr(asks, "hidden_ids", real)
    _, _, after = run.api.changes(0, 1000, who="carol")
    assert not any(c["issue_id"] == made[0] for c in after["changes"])
    assert any(c["issue_id"] == made[0] for c in run.api.changes(0, 1000, who="bob")[2]["changes"])


def test_ask_row_without_issue_id_is_still_hidden_from_carol(run, pair_ask):
    run.conn.execute("UPDATE team_change SET issue_id=NULL WHERE entity='ask' AND entity_id=?", (pair_ask,))
    run.conn.commit()
    _, _, out = run.api.changes(0, 1000, who="carol")
    assert not any(c["entity"] == "ask" for c in out["changes"])
    assert any(c["entity"] == "ask" for c in run.api.changes(0, 1000, who="bob")[2]["changes"])


def test_a_page_of_only_hidden_rows_still_advances(run, pair_ask):
    run.api.new_issue("뒤의 보이는 일")
    after, seen, pages = 0, [], 0
    while True:
        code, _, out = run.api.changes(after, 1, who="carol")
        assert code == 200
        assert out["next"] > after, (after, out)             # 거른 줄까지 지나가야 받기가 멈추지 않는다
        seen += [c["issue_id"] for c in out["changes"]]
        after, pages = out["next"], pages + 1
        if not out["more"]:
            break
        assert pages < 100
    assert pair_ask not in seen and after == out["head"]
    # 한 묶음(tx)은 페이지 경계에서 안 갈린다 — 요청 행 네 줄이 한 묶음이라 limit 1 에도 한 번에 지나간다
    code, _, first = run.api.changes(0, 1, who="carol")
    assert first["changes"] == [] and first["next"] >= 4 and first["more"] is True


def test_changes_for_the_viewer_keep_the_rows(run, pair_ask):
    got = [c for c in run.api.changes(0, 1000, who="bob")[2]["changes"] if c["issue_id"] == pair_ask]
    assert [c["entity"] for c in got] == ["issue", "log", "decision", "ask"]
    assert got[-1]["data"]["visible"] == "pair" and got[-1]["data"]["from"] == "alice"


# ── 번호를 안에 넣는 길(선행·부모·이월) ────────────────────────────────

def _probe(run, who, target, other_did):
    """못 보는/없는 번호를 칸에 넣어 보는 모든 길 → 응답 코드 목록."""
    base = run.api.new_issue("남의 일", who=who)
    child = run.api.new_issue("내 일", who=who)
    code_dec, _, dec = run.api.post(f"/issues/{base}/decisions", {"title": "결정"}, who=who)
    assert code_dec == 201, dec
    out = {}
    code = lambda res: (lambda c: (c[0], c[1], c[2].replace(f": {other_did}", ": N")))(_code(res))      # noqa: E731 — 낸 번호를 되울린 글은 같게 본다
    out["deps"] = code(run.api.post(f"/issues/{base}/deps", {"deps": [target]}, who=who))
    out["parent_update"] = code(run.api.post(f"/issues/{base}", {"fields": {"parent_id": target}}, who=who))
    out["parent_create"] = code(run.api.post("/issues", {"fields": {"title": "새", "size": "S", "parent_id": target},
                                                          "projects": ["team"]}, who=who))
    out["carried_to"] = code(run.api.post(f"/issues/{base}/decisions/1", {"state": "carried", "carried_to": other_did},
                                           who=who))
    out["carried_from"] = code(run.api.post(f"/issues/{base}/decisions", {"title": "d2", "carried_from": other_did},
                                             who=who))
    return out


def test_hidden_number_cannot_be_probed_by_refs(run, pair_ask):
    hid = _probe(run, "carol", pair_ask, run.rows[pair_ask]["decision"])
    gone = _probe(run, "carol", 999999, 999999)
    assert hid == gone, (hid, gone)
    assert hid["deps"][:2] == (422, "personal_ref") and hid["parent_update"][:2] == (422, "personal_ref")
    assert hid["carried_to"][0] == 422 and hid["carried_from"][0] == 422
    # 아무것도 안 썼다 — 선행·부모·이월 어느 칸에도 숨은 번호가 안 앉았다
    assert run.conn.execute("SELECT COUNT(*) FROM issue_dep WHERE dep_id=?", (pair_ask,)).fetchone()[0] == 0
    assert run.conn.execute("SELECT COUNT(*) FROM issue WHERE parent_id=?", (pair_ask,)).fetchone()[0] == 0


def test_private_ask_cannot_be_linked_even_by_who_sees_it(run, pair_ask):
    """볼 수 있는 사람이 이어도 선행·부모 칸은 모두에게 읽혀 번호가 샌다 — 비공개 요청은 누구도 못 잇는다."""
    got = _probe(run, "bob", pair_ask, run.rows[pair_ask]["decision"])
    assert got["deps"][:2] == (422, "personal_ref") and got["parent_update"][:2] == (422, "personal_ref")


def test_an_all_ask_can_be_referenced(run, all_ask):
    base = run.api.new_issue("선행을 단다")
    code, _, out = run.api.post(f"/issues/{base}/deps", {"deps": [all_ask]}, who="carol")
    assert (code, out["deps"]) == (200, [all_ask])


# ── 이슈 번호를 안 쓰는 목록 ───────────────────────────────────────────

def test_lists_not_keyed_by_one_issue_do_not_name_a_hidden_ask(run, pair_ask):
    for path in ("/people", "/repos", "/projects", "/settings", "/me"):
        code, _, out = run.api.get(path, who="carol")
        assert code == 200 and "DB 확인" not in str(out) and f'"{pair_ask}"' not in str(out)


def test_usage_rows_hide_a_hidden_ask_number(run, pair_ask, all_ask):
    for login, iid in (("alice", pair_ask), ("alice", all_ask), ("alice", 0), ("bob", 0), ("carol", 0)):   # 보낸 사람끼리 열린다
        uid = run.user_id(login)
        run.conn.execute("INSERT INTO usage_day(user_id, date, model, sub, repo, issue_id, acct, inp, cw, cr, out, usd, n,"
                         " lost, sent_at) VALUES (?, '2026-12-16', 'm', 0, 'edge', ?, 'a', 1, 1, 1, 1, 0.5, 1, 0, ?)",
                         (uid, iid, tracker._now()))
    run.conn.commit()
    for who, shows in (("carol", False), ("bob", True)):
        code, _, out = run.api.get("/usage?since=2026-12-15&until=2026-12-20", who=who)
        assert code == 200, out
        col = out["cols"].index("issue")
        issues = {r[col] for r in out["rows"]}
        assert (pair_ask in issues) is shows and all_ask in issues, (who, issues)


# ── 사외 길 ───────────────────────────────────────────────────────────

def test_relay_grant_and_admit_refuse_an_ask_token(tmp_path):
    r = RelayRun(tmp_path)
    try:
        tid, tok = conntoken.issue(r.conn, r.alice, "요청", scope=conntoken.ASK)
        with pytest.raises(ValueError):
            relay.grant(r.conn, r.alice, tid)
        assert r.grant_rows() == []
        r.conn.execute("INSERT INTO relay_grant(user_id, token_id, granted_at) VALUES (?, ?, 'x')", (r.alice, tid))
        r.conn.commit()                       # 누가 억지로 허용 행을 넣어도 연결 받기는 거절한다
        c = FakeConsole(r, tok)
        assert (c.status, c.body["error"]) == (403, "relay_not_allowed")
        assert relay.HUB.get(r.alice) is None
    finally:
        r.close()


def test_login_code_is_ask_only_for_an_ask_token(run):
    code, _, out = run.api.call("POST", "/login-code", {"state": "x" * 40}, token=run.ask_token)
    assert (code, out["error"]) == (403, "ask_only")


# ── 정리자와 사람 지우기 ───────────────────────────────────────────────

def test_steward_never_picks_an_ask(conn):
    """요청은 사본 표 `team_ask` 의 행으로 알아본다(M-4) — 출처 글만 「팀원 요청」인 이슈는 요청이 아니라 정리자가 집을 수 있다."""
    import teamschema
    conn.executescript(teamschema.ASK_SQL)                      # 합류 안 한 시험 DB 에 사본 표만 깐다
    mine = tracker.create(conn, "내가 만든 요청", size="S")
    other = tracker.create(conn, "받은 요청", size="S")
    src_only = tracker.create(conn, "출처 글만 흉내", size="S", src=(*tracker.ASK_SRC, ""))
    plain = tracker.create(conn, "그냥 일", size="S")
    conn.execute("UPDATE issue SET created_login='me-login' WHERE id=?", (mine,))
    conn.execute("UPDATE issue SET created_login='someone' WHERE id=?", (other,))
    for iid, frm, to in ((mine, "me-login", "bob"), (other, "someone", "me-login")):
        conn.execute("INSERT INTO team_ask(issue_id, from_login, to_login, state) VALUES (?, ?, ?, 'waiting')", (iid, frm, to))
    conn.commit()
    clause = tracker.by_hand_clause(conn, "issue_task.id")
    held = {r[0] for r in conn.execute(f"SELECT id FROM issue_task WHERE {clause}")}
    assert held == {mine, other} and plain not in held and src_only not in held
    assert tracker.is_ask(conn, mine) and tracker.is_ask(conn, other) and not tracker.is_ask(conn, src_only)
    import steward
    assert not steward.is_candidate(conn, mine, for_action=False) and not steward.is_candidate(conn, other, for_action=False)
    assert steward.is_candidate(conn, plain, for_action=False) and steward.is_candidate(conn, src_only, for_action=False)
    assert tracker.ASK_SRC == ("web", "팀원 요청")


def test_person_with_an_ask_is_not_deletable(run):
    uid = people_srv.add(run.conn, "dave", name="Dave")["id"]
    assert people_srv.delete_blockers(run.conn, uid) == []
    make_ask(run, frm="alice", to="Dave")                       # 아이디 비교는 대소문자를 안 가린다
    reasons = people_srv.delete_blockers(run.conn, uid)
    assert any("요청" in x for x in reasons), reasons
    with pytest.raises(people_srv.InUseError):
        people_srv.delete(run.conn, uid, me=run.user_id("alice"))
    uid2 = people_srv.add(run.conn, "erin")["id"]
    make_ask(run, frm="ERIN", to="alice")
    assert any("요청" in x for x in people_srv.delete_blockers(run.conn, uid2))


def test_delete_removes_the_persons_drafts_and_files(run):
    uid = people_srv.add(run.conn, "frank")["id"]
    keep = run.user_id("alice")
    for owner in (uid, keep):
        did = run.conn.execute("INSERT INTO ask_draft(owner_id, kind, body, updated) VALUES (?, 'request', '{}', 'x')",
                               (owner,)).lastrowid
        run.conn.execute("INSERT INTO ask_file(owner_id, draft_id, name, sha256, bytes) VALUES (?, ?, 'a', 'x', 1)",
                         (owner, did))
    run.conn.commit()
    people_srv.delete(run.conn, uid, me=keep)
    owners = lambda t: [r[0] for r in run.conn.execute(f"SELECT owner_id FROM {t}")]      # noqa: E731
    assert owners("ask_draft") == [keep] and owners("ask_file") == [keep]


# ── 일반 만들기는 요청 출처를 빌리지 못한다(M-4 서버 쪽) ──────────────────

def _changes(run):
    return run.api.get("/changes?after=0")[2]


def test_general_create_cannot_borrow_the_ask_src(run):
    before = _changes(run)
    # 팀 프로젝트가 걸려 있어 `not_team` 로는 거절되지 않는다 — 거절하는 것은 출처 막이 하나뿐이다
    body = {"op_id": op(), "fields": {"title": "x", "size": "S"}, "projects": ["team"],
            "src": {"kind": "web", "detail": "팀원 요청"}}
    code, _, out = run.api.post("/issues", body, who="alice")
    assert (code, out["error"], out["message"]) == (422, "ask_src", "팀원 요청은 보내기로만 만든다")
    assert _changes(run) == before


def test_other_web_detail_is_still_accepted(run):
    body = {"op_id": op(), "fields": {"title": "x", "size": "S"}, "projects": ["team"], "src": {"kind": "web", "detail": "화면"}}
    assert run.api.post("/issues", body, who="alice")[0] == 201


def test_send_still_makes_an_ask(run):
    code, _, out = run.api.post("/asks/drafts", {"to": "bob", "title": "확인", "repo": "edge",
                                                 "items": [{"kind": "person", "title": "되나?", "options": ["된다"]}]}, who="alice")
    assert code == 201, out
    code, _, sent = run.api.post(f"/asks/drafts/{out['draft']['id']}/send", {"rev": 1, "src": {"kind": "web"}}, who="alice")
    assert code == 201 and sent["ask"]["issue_id"]
