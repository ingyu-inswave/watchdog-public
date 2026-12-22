"""팀 기본값·잠금 끝점(이슈 #20575 작업 1, `server/console_settings.py`) — 표·끝점 둘·일지 `console_setting`·닿음 셈.

서버는 같은 프로세스의 스레드다(`server_api_fixture.Running` — alice·bob 과 토큰). 시각은 `tracker._now` 를 갈아 끼워 정한다
(연결 토큰의 마지막 사용·`cs_seen`·`updated` 가 모두 이 시계를 쓴다)."""
import datetime as dt
import sqlite3

import pytest

import tracker
from server import conntoken, console_settings as cs, journal, people_srv, schema
from server_api_fixture import Running

T0 = dt.datetime(2026, 12, 21, 9, 0, 0)
ROW_KEYS = {"key", "value", "mode", "label", "shown", "note", "by", "updated"}


@pytest.fixture
def run(monkeypatch):
    r = Running()
    r.now = [T0]
    monkeypatch.setattr(tracker, "_now", lambda: r.now[0].strftime("%Y-%m-%dT%H:%M:%S"))
    yield r
    r.close()


def later(r, **kw):
    r.now[0] = r.now[0] + dt.timedelta(**kw)


def stamp(r):
    return r.now[0].strftime("%Y-%m-%dT%H:%M:%S")


def make_admin(r, login="alice"):
    uid = r.conn.execute("SELECT id FROM user WHERE github_login=?", (login,)).fetchone()[0]
    people_srv.set_admin(r.conn, uid, True)


def setting_rows(r):
    _, _, out = r.api.changes()
    return [c for c in out["changes"] if c["entity"] == "console_setting"]


def put(r, key="launch.model", value="sonnet", mode="default", who="alice", **kw):
    return r.api.post(f"/console-settings/{key}", {"value": value, "mode": mode, **kw}, who=who)


def test_only_admin_can_set(run):
    make_admin(run)
    code, _, out = put(run, who="bob")
    assert code == 403 and out["error"] == "admin_only"
    code, _, out = run.api.post("/console-settings/launch.model/clear", {}, who="bob")
    assert code == 403 and out["error"] == "admin_only"
    assert put(run, who="alice")[0] == 200
    assert run.api.get("/console-settings", who="bob")[0] == 200            # 읽기는 누구나
    assert setting_rows(run)[0]["by"] == "alice"


def test_no_admin_server_everyone_can_set(run):
    assert put(run, who="bob")[0] == 200
    assert run.api.post("/console-settings/launch.model/clear", {}, who="alice")[0] == 200


def test_set_returns_prev_and_journals_once(run):
    code, _, out = put(run, value="sonnet", label="모델", shown="소넷", note="팀 합의")
    assert code == 200 and out["prev"] is None and set(out) == {"setting", "prev", "epoch", "seq"}
    assert set(out["setting"]) == ROW_KEYS
    assert out["setting"] == {"key": "launch.model", "value": "sonnet", "mode": "default", "label": "모델",
                              "shown": "소넷", "note": "팀 합의", "by": "alice", "updated": stamp(run)}
    first = out["seq"]
    assert first is not None
    later(run, minutes=5)
    code, _, out = put(run, value="opus", mode="lock", who="bob")
    assert code == 200 and out["prev"]["value"] == "sonnet" and out["prev"]["by"] == "alice"
    assert out["setting"]["value"] == "opus" and out["setting"]["mode"] == "lock" and out["setting"]["by"] == "bob"
    assert out["setting"]["label"] == "" and out["seq"] > first            # 빠진 칸은 빈 글
    rows = setting_rows(run)
    assert [(c["op"], c["id"]) for c in rows] == [("upsert", "launch.model")] * 2
    assert rows[1]["data"] == out["setting"] and rows[1]["by"] == "bob"
    assert set(rows[0]["fields"]) == {"value", "mode", "label", "shown", "note"}
    assert set(rows[1]["fields"]) == {"value", "mode", "label", "shown", "note"}


def test_same_value_writes_no_journal(run):
    code, _, out = put(run, value="sonnet", label="모델")
    assert code == 200
    before = len(setting_rows(run))
    later(run, minutes=5)
    code, _, out = put(run, value="sonnet", label="모델", who="bob")
    assert code == 200 and out["seq"] is None
    assert out["setting"] == out["prev"] and out["setting"]["by"] == "alice"       # 같은 값은 누가 건 줄도 그대로
    assert len(setting_rows(run)) == before == 1
    code, _, out = put(run, value="sonnet", label="모델", mode="lock")             # 모드만 달라도 바뀐 것이다
    assert code == 200 and out["seq"] is not None and len(setting_rows(run)) == 2


def test_clear_journals_cleared_row(run):
    put(run, value="sonnet", mode="lock", label="모델")
    later(run, minutes=1)
    code, _, out = run.api.post("/console-settings/launch.model/clear", {}, who="bob")
    assert code == 200 and out["setting"] is None and out["prev"]["value"] == "sonnet"
    assert out["seq"] is not None
    last = setting_rows(run)[-1]
    assert last["op"] == "delete" and last["id"] == "launch.model" and last["by"] == "bob"
    assert last["data"] == out["prev"] and set(last["data"]) == ROW_KEYS      # 풀린 행 그대로
    assert run.api.get("/console-settings")[2]["settings"] == []


def test_clear_missing_is_noop(run):
    head = run.api.get("/console-settings")[2]["head"]
    code, _, out = run.api.post("/console-settings/nothing.here/clear", {})
    assert code == 200 and out["setting"] is None and out["prev"] is None and out["seq"] is None
    assert setting_rows(run) == [] and run.api.get("/console-settings")[2]["head"] == head


@pytest.mark.parametrize("key", ["A", "1abc", "a", "a-b", "a" * 65, "ab%20c"])
def test_bad_key_is_400(run, key):
    code, _, out = run.api.post(f"/console-settings/{key}", {"value": "x", "mode": "default"})
    assert code == 400 and out["error"] == "bad_request", out
    code, _, out = run.api.post(f"/console-settings/{key}/clear", {})
    assert code == 400 and out["error"] == "bad_request", out


def test_bad_key_value_mode_are_400(run):
    path = "/console-settings/launch.model"
    good = {"value": "x", "mode": "default"}
    for bad in ({"value": "x" * 2001}, {"value": 3}, {"value": None}, {"mode": "locked"}, {"mode": ""},
                {"label": "x" * 201}, {"shown": "x" * 2001}, {"note": "x" * 501}, {"label": 5}):
        code, _, out = run.api.post(path, {**good, **bad})
        assert code == 400 and out["error"] == "bad_request", bad
    for body in ({"mode": "default"}, {"value": "x"}, {**good, "extra": 1}):
        assert run.api.post(path, body)[0] == 400, body
    for ok_body in ({"value": "x" * 2000, "mode": "lock"}, {"value": "", "mode": "default"},
                    {**good, "label": "x" * 200, "shown": "x" * 2000, "note": "x" * 500}):
        assert run.api.post(path, ok_body)[0] == 200
    assert run.api.post("/console-settings/launch.model/clear", {"extra": 1})[0] == 400
    assert run.api.post("/console-settings/ab.c/clear/more", {})[0] == 404


def test_src_goes_to_via(run):
    code, _, out = put(run, src={"kind": "web", "detail": "x"})
    assert code == 200
    assert setting_rows(run)[0]["via"] == "web"
    assert put(run, key="a.b", src={"kind": "bogus"})[0] == 400


def test_get_lists_and_marks_token(run):
    code, _, out = run.api.get("/console-settings", who="bob")
    assert code == 200 and out["settings"] == [] and out["head"] == 0 and set(out) == {"settings", "head", "epoch", "seq"}
    put(run, key="a.one")
    later(run, minutes=1)
    put(run, key="b.two", mode="lock")
    later(run, minutes=1)
    put(run, key="a.one", value="new")                                  # 고치면 맨 앞으로
    code, _, out = run.api.get("/console-settings", who="bob")
    assert [s["key"] for s in out["settings"]] == ["a.one", "b.two"] and out["head"] == 3
    assert all(set(s) == ROW_KEYS for s in out["settings"])

    def seen(who):
        return run.conn.execute("SELECT cs_seen FROM conn_token t JOIN user u ON u.id=t.user_id"
                                " WHERE u.github_login=?", (who,)).fetchone()[0]
    first = seen("bob")
    assert first == "2026-12-21T09:00:00"                               # 처음 부른 때
    later(run, hours=3)
    run.api.get("/console-settings", who="bob")
    assert seen("bob") == first                                         # 하루 안에는 다시 적지 않는다
    later(run, hours=22)
    run.api.get("/console-settings", who="bob")
    assert seen("bob") == stamp(run) and seen("bob") != first           # 하루가 지났으면 다시 적는다
    assert seen("alice") == ""                                          # 쓰기만 한 alice 는 비어 있다(쓰기 끝점은 적지 않는다)


def test_same_op_id_replays_answer(run):
    body = {"op_id": "same-op-1", "value": "sonnet", "mode": "default"}
    code, _, first = run.api.post("/console-settings/launch.model", body)
    assert code == 200 and first["seq"] is not None
    code, _, again = run.api.post("/console-settings/launch.model", body)
    assert code == 200 and again["replayed"] is True and again["setting"] == first["setting"]
    assert len(setting_rows(run)) == 1
    code, _, out = run.api.post("/console-settings/launch.model", {**body, "value": "opus"})
    assert code == 409                                                  # 같은 op_id 에 다른 본문


def test_reach_counts_only_live_person_tokens(run):
    c = run.conn
    alice = c.execute("SELECT id FROM user WHERE github_login='alice'").fetchone()[0]
    bob = c.execute("SELECT id FROM user WHERE github_login='bob'").fetchone()[0]
    tid_extra, _ = conntoken.issue(c, bob, "bob-노트북")                    # 한 번도 안 쓴 토큰은 세지 않는다
    _, ask_token = conntoken.issue(c, bob, "bob-ask", scope="ask")
    machine = conntoken.machine_issue(c, "143-runner", "edge")[1]
    run.api.get("/me", token=ask_token)                                  # 요청 토큰은 썼어도 안 센다
    run.api.get("/teamjobs", token=machine)
    run.api.get("/console-settings", who="alice")
    later(run, minutes=10)
    run.api.get("/console-settings", who="bob")
    t_set = stamp(run)
    later(run, minutes=1)
    run.api.get("/console-settings", who="alice")
    reach = cs.reach(c, t_set)
    assert reach["all"] == 2                                             # alice-pc·bob-pc
    assert reach == {"got": 2, "all": 2, "missing": []}                  # bob 은 t_set 시각에, alice 는 그 뒤에 불렀다
    later(run, hours=1)
    reach = cs.reach(c, stamp(run))
    assert reach["got"] == 0 and reach["all"] == 2
    assert sorted((m["login"], m["label"], m["why"]) for m in reach["missing"]) == [
        ("alice", "alice-pc", "away"), ("bob", "bob-pc", "away")]
    # 폐기·꺼진 사람은 센 것에서 빠진다
    conntoken.revoke(c, bob, tid_extra)
    people_srv.set_disabled(c, bob, True)
    reach = cs.reach(c, stamp(run))
    assert reach["all"] == 1 and [m["login"] for m in reach["missing"]] == ["alice"]


def test_reach_old_console_is_missing_with_why(run):
    c = run.conn
    run.api.get("/me", who="bob")                                        # 옛 판 관제소 — 이 끝점은 안 부르고 다른 데만 부른다
    later(run, minutes=10)
    run.api.get("/console-settings", who="alice")
    later(run, minutes=1)
    t_set = stamp(run)
    later(run, minutes=1)
    run.api.get("/me", who="bob")
    run.api.get("/console-settings", who="alice")
    reach = cs.reach(c, t_set)
    assert reach["all"] == 2 and reach["got"] == 1
    assert reach["missing"] == [{"login": "bob", "label": "bob-pc", "why": "old"}]


def test_reach_within_a_minute_is_soon_not_away(run):
    """`last_used` 는 1분에 한 번만 적힌다 — 건 직후에는 멀쩡히 부르는 관제소도 건 때보다 이르다. 끊긴 것이 아니라 곧 받을 것이다."""
    c = run.conn
    run.api.get("/console-settings", who="bob")
    later(run, minutes=30)
    run.api.get("/console-settings", who="alice")
    later(run, seconds=20)
    t_set = stamp(run)
    later(run, seconds=20)
    run.api.get("/console-settings", who="alice")                        # 받아 갔지만 `last_used` 는 그대로다
    why = lambda: {m["login"]: m["why"] for m in cs.reach(c, t_set)["missing"]}      # noqa: E731
    assert why() == {"alice": "soon", "bob": "away"}                     # 30분 말이 없던 쪽은 건 직후에도 끊김이다
    later(run, seconds=30)
    run.api.get("/console-settings", who="alice")
    assert why() == {"bob": "away"} and cs.reach(c, t_set)["got"] == 1
    later(run, minutes=5)
    assert cs.reach(c, stamp(run))["missing"][0]["why"] == "away"        # 그 뒤로 말이 없으면 이제 끊김이다


def test_list_head_is_read_before_the_rows(run, monkeypatch):
    """줄을 읽은 뒤 순번을 읽으면 그 사이 걸린 값이 옛 값에 새 순번을 달고 나간다 — 순번이 먼저여야 콘솔이 일지로 따라잡는다."""
    put(run, key="a.one", value="1")
    real = cs.rows

    def rows(conn):
        put(run, key="a.one", value="2")                                 # 읽는 사이 다른 관리자가 걸었다
        return real(conn)
    monkeypatch.setattr(cs, "rows", rows)
    before = cs.jrn.head(run.conn)
    body = run.api.get("/console-settings", who="alice")[2]
    assert body["head"] == before and body["settings"][0]["value"] == "2"


def test_last_cleared_disappears_after_set_again(run):
    assert cs.last_cleared(run.conn) is None
    put(run, key="a.one", value="1", mode="lock", label="가")
    put(run, key="b.two", value="2")
    later(run, minutes=1)
    run.api.post("/console-settings/a.one/clear", {})
    last = cs.last_cleared(run.conn)
    assert last is not None and last["key"] == "a.one" and last["value"] == "1" and last["mode"] == "lock"
    later(run, minutes=1)
    run.api.post("/console-settings/b.two/clear", {})
    assert cs.last_cleared(run.conn)["key"] == "b.two"                   # 마지막으로 푼 것
    put(run, key="b.two", value="3")
    assert cs.last_cleared(run.conn) is None                             # 그 키가 다시 걸렸다
    assert [r["key"] for r in cs.rows(run.conn)] == ["b.two"]


def test_old_db_gets_cs_seen_column(tmp_path):
    c = sqlite3.connect(str(tmp_path / "old.db"))
    c.executescript("CREATE TABLE conn_token (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, label TEXT NOT NULL DEFAULT '',"
                    " token_hash TEXT NOT NULL UNIQUE, created TEXT NOT NULL, last_used TEXT NOT NULL DEFAULT '',"
                    " last_version TEXT NOT NULL DEFAULT '', revoked_at TEXT NOT NULL DEFAULT '');"
                    "INSERT INTO conn_token(user_id, token_hash, created) VALUES (1, 'h', 't');")
    schema.ensure(c)
    schema.ensure(c)
    assert "cs_seen" in {r[1] for r in c.execute("PRAGMA table_info(conn_token)")}
    assert c.execute("SELECT cs_seen FROM conn_token").fetchone()[0] == ""
    assert "console_setting" in schema.TABLES
    assert [r[1] for r in c.execute("PRAGMA table_info(console_setting)")] == [
        "key", "value", "mode", "label", "shown", "note", "by", "updated"]
    assert "console_setting" in journal.ENTITIES
    c.close()
