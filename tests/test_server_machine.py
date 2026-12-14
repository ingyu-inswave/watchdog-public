"""기계 주체와 기계 토큰(이슈 #20223 판 3 작업 2).

기계 주체는 `user` 행 `kind='machine'` 이다 — 사람 목록·마지막 사람·관리자 수에 들지 않는다. 기계 토큰은 팀 주기 작업의
실행기 끝점만 쓰고(그 밖의 끝점은 403), 사외 길(`relay`)의 조회는 지금처럼 사람만 받는다. 발급은 관리자만(포털·셸)."""
import people
import pytest

from server import conntoken, db, journal, people_srv
from server_api_fixture import Running
from test_server_portal import Running as PortalRunning
from test_server_skeleton import _cli


@pytest.fixture
def run():
    r = Running()
    yield r
    r.close()


@pytest.fixture
def prun():
    r = PortalRunning()
    yield r
    r.close()


def test_machine_issue_makes_machine_principal(run):
    c = run.conn
    before = (people_srv.list_people(c), people_srv.live_count(c), people.login_admin_count(c))
    tid, token = conntoken.machine_issue(c, "143-runner", "edge")
    row = c.execute("SELECT u.kind, u.github_login, u.name, u.role FROM conn_token t JOIN user u ON u.id=t.user_id"
                    " WHERE t.id=?", (tid,)).fetchone()
    assert dict(row) == {"kind": "machine", "github_login": "", "name": "143-runner", "role": "member"}
    # 사람 목록·마지막 사람·관리자 수는 그대로다
    assert (people_srv.list_people(c), people_srv.live_count(c), people.login_admin_count(c)) == before
    assert journal.person_row(c, "143-runner") is None
    # 같은 이름은 같은 주체에 토큰을 더한다
    tid2, _ = conntoken.machine_issue(c, "143-runner", "edge")
    assert c.execute("SELECT COUNT(DISTINCT user_id) FROM conn_token WHERE id IN (?,?)", (tid, tid2)).fetchone()[0] == 1
    assert [t["machine"] for t in conntoken.machine_tokens(c)] == ["143-runner", "143-runner"]
    # 사람 토큰은 기계 목록에 없다
    assert all(t["machine"] == "143-runner" for t in conntoken.machine_tokens(c))


@pytest.mark.parametrize("bad", ["", "143 runner", "A", "x" * 41, "-x", "기계"])
def test_machine_name_rules(run, bad):
    with pytest.raises(ValueError):
        conntoken.machine_issue(run.conn, bad, "edge")


def test_lookup_takes_machine_only_when_asked(run):
    _tid, token = conntoken.machine_issue(run.conn, "143-runner", "edge")
    assert conntoken.lookup(run.conn, token) is None                  # 사외 길 등 지금의 부르는 곳
    row = conntoken.lookup(run.conn, token, machine=True)
    assert row["kind"] == "machine" and row["login"] == "machine:143-runner" and row["repo"] == "edge"
    person = conntoken.lookup(run.conn, run.tokens["alice"], machine=True)
    assert person["kind"] == "person" and person["login"] == "alice" and person["repo"] == ""


@pytest.mark.parametrize("bad", ["", "a", "edge/x", "x" * 33, "-edge", None])
def test_machine_token_needs_one_repo(run, bad):
    """기계 토큰은 저장소 하나에 묶인다 — 저장소 키 꼴이 아니면 발급하지 않는다."""
    with pytest.raises(ValueError, match="저장소"):
        conntoken.machine_issue(run.conn, "143-runner", bad)
    assert conntoken.machine_tokens(run.conn) == []


def test_old_db_gets_the_added_columns(tmp_path):
    """칸 더하기 — 옛 서버 DB 의 `conn_token`·`tjob` 에 `repo_key`·`disabled_by`·`missed_slot` 이 붙는다."""
    import sqlite3
    from server import schema
    c = sqlite3.connect(str(tmp_path / "old.db"))
    c.executescript("CREATE TABLE conn_token (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, label TEXT NOT NULL DEFAULT '',"
                    " token_hash TEXT NOT NULL UNIQUE, created TEXT NOT NULL, last_used TEXT NOT NULL DEFAULT '',"
                    " last_version TEXT NOT NULL DEFAULT '', revoked_at TEXT NOT NULL DEFAULT '');"
                    "INSERT INTO conn_token(user_id, token_hash, created) VALUES (1, 'h', 't');"
                    "CREATE TABLE tjob (id INTEGER PRIMARY KEY, repo_key TEXT NOT NULL, job_key TEXT NOT NULL,"
                    " name TEXT NOT NULL, unit TEXT NOT NULL, timeout_s INTEGER NOT NULL, created_at TEXT NOT NULL,"
                    " updated_at TEXT NOT NULL);")
    schema.ensure(c)
    schema.ensure(c)                                                 # 두 번째는 그대로
    cols = {t: {r[1] for r in c.execute(f"PRAGMA table_info({t})")} for t in ("conn_token", "tjob")}
    assert "repo_key" in cols["conn_token"] and {"disabled_by", "missed_slot"} <= cols["tjob"]
    assert c.execute("SELECT repo_key FROM conn_token").fetchone()[0] == ""
    c.close()


def test_machine_token_refused_outside_runner_endpoints(run):
    _tid, token = conntoken.machine_issue(run.conn, "143-runner", "edge")
    for path in ("/me", "/changes?after=0", "/people", "/repos", "/issues/1"):
        code, _, out = run.api.get(path, token=token)
        assert code == 403 and out["error"] == "machine_not_allowed", path
    code, _, out = run.api.post("/issues", {"fields": {"title": "x", "size": "S"}}, token=token)
    assert code == 403 and out["error"] == "machine_not_allowed"


def test_machine_revoke_and_disable(run):
    tid, token = conntoken.machine_issue(run.conn, "143-runner", "edge")
    assert not conntoken.machine_revoke(run.conn, 1)            # 사람(alice)의 토큰은 못 거둔다
    assert conntoken.machine_revoke(run.conn, tid)
    assert not conntoken.machine_revoke(run.conn, tid)
    assert conntoken.lookup(run.conn, token, machine=True) is None
    _tid, token2 = conntoken.machine_issue(run.conn, "143-runner", "edge")
    with db.tx(run.conn):
        run.conn.execute("UPDATE user SET disabled=1 WHERE kind='machine'")
    assert conntoken.lookup(run.conn, token2, machine=True) is None
    with pytest.raises(ValueError):
        conntoken.machine_issue(run.conn, "143-runner", "edge")


# ── 포털 ──────────────────────────────────────────────────────────────

def _plain(text):
    return [w for w in text.replace("<", " ").replace(">", " ").split() if w.startswith("wdc_")]


def test_portal_admin_issues_and_revokes(prun):
    people_srv.set_admin(prun.conn, prun.alice, True)
    me = prun.login(prun.alice)
    code, _, text = me.get("/token")
    assert code == 200 and "기계 토큰" in text and 'action="/token/machine/new"' in text
    assert 'name="repo"' in text
    assert me.post("/token/machine/new", {"name": "143-runner"})[0] == 400          # 저장소 없이는 발급하지 않는다
    code, _, text = me.post("/token/machine/new", {"name": "143-runner", "repo": "edge"})
    assert code == 200
    plain = _plain(text)
    assert len(plain) == 1 and conntoken.lookup(prun.conn, plain[0], machine=True)["login"] == "machine:143-runner"
    _, _, again = me.get("/token")
    assert plain[0] not in again and "143-runner" in again and "저장소 edge" in again
    assert conntoken.lookup(prun.conn, plain[0], machine=True)["repo"] == "edge"
    assert me.post("/token/machine/new", {"name": "Bad Name", "repo": "edge"})[0] == 400
    tid = conntoken.machine_tokens(prun.conn)[0]["id"]
    assert me.post("/token/machine/revoke", {"id": str(tid)})[0] == 303
    assert conntoken.lookup(prun.conn, plain[0], machine=True) is None
    assert me.post("/token/machine/revoke", {"id": str(tid)})[0] == 404
    assert prun.conn.execute("SELECT COUNT(*) FROM team_change").fetchone()[0] == 0     # 기계 토큰은 일지에 없다


def test_portal_member_sees_no_machine_part(prun):
    people_srv.set_admin(prun.conn, prun.alice, True)
    bob = prun.login(prun.bob)
    code, _, text = bob.get("/token")
    assert code == 200 and "기계 토큰" not in text and "/token/machine/new" not in text
    assert bob.post("/token/machine/new", {"name": "143-runner", "repo": "edge"})[0] == 403
    assert conntoken.machine_tokens(prun.conn) == []
    tid, _ = conntoken.machine_issue(prun.conn, "143-runner", "edge")
    assert bob.post("/token/machine/revoke", {"id": str(tid)})[0] == 403
    assert len(conntoken.machine_tokens(prun.conn)) == 1


def test_portal_no_admins_means_everyone(prun):
    """관리자가 없는 서버는 켜진 사람 모두가 관리자 일을 한다(`people_srv.can_admin`) — 기계 토큰도 같다."""
    code, _, text = prun.login(prun.bob).get("/token")
    assert code == 200 and "기계 토큰" in text


def test_cli_machine_token(tmp_path):
    assert _cli(tmp_path, "init").returncode == 0
    p = _cli(tmp_path, "machine", "token", "143-runner", "--repo", "edge")
    assert p.returncode == 0, p.stderr
    assert any(line.startswith("wdc_") for line in p.stdout.splitlines()) and "저장소 edge" in p.stdout
    bad = _cli(tmp_path, "machine", "token", "Bad Name", "--repo", "edge")
    assert bad.returncode == 1 and "기계 이름" in bad.stderr
    assert _cli(tmp_path, "machine", "token", "143-runner").returncode != 0           # 저장소는 꼭 정한다
    bad = _cli(tmp_path, "machine", "token", "143-runner", "--repo", "a/b")
    assert bad.returncode == 1 and "저장소" in bad.stderr
