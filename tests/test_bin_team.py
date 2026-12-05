"""`watchdog team join|status|held|check|leave`(이슈 #2294 판 C 작업 11, spec 3.10) — 하위 프로세스로 쳐서 하위 명령
잡기·종료 코드·줄을 잰다. 서버는 `team_server.ServerProc`(하위 프로세스, 루프백), 콘솔 DB·리포트·첨부 자리는 이
시험의 임시 자리를 환경변수로 넘긴다."""
import os
import subprocess

import pytest

import issue_file
import issue_report
import teamapi
import teamapply
import teamrange
import teamschema
import teamsync
import tracker
from team_server import ServerProc, console_site

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WATCHDOG = os.path.join(WD, "bin", "watchdog")


@pytest.fixture
def srv(tmp_path):
    s = ServerProc(tmp_path)
    yield s
    s.close()


def _run(tmp_path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update({"HOME": str(tmp_path / "home"), "WATCHDOG_SITE": os.environ["WATCHDOG_SITE"],
                "WATCHDOG_TRACKER_DB": tracker.DB_PATH, "WATCHDOG_REPORTS_DIR": issue_report.REPORTS_DIR,
                "WATCHDOG_FILES_DIR": issue_file.FILES_DIR, "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": ""})
    return subprocess.run([WATCHDOG, "team", *args], capture_output=True, text=True, env=env, timeout=60)


def _db():
    return tracker.connect()


def test_join_status_held_check_leave(srv, tmp_path, monkeypatch):
    console_site(tmp_path, monkeypatch, srv)
    code, body, _h = teamapi.call("POST", "/issues", json={"op_id": "t-bin", "fields": {
        "title": "팀 일", "size": "S", "assignee": "alice"}, "projects": ["team"], "src": {"kind": "cli", "detail": "t"}})
    assert code == 201, body
    iid = body["issue"]["id"]
    c = _db()
    try:
        teamrange.reserve(c)
    finally:
        c.close()

    p = _run(tmp_path, "status")
    assert p.returncode == 1 and "합류하지 않았다" in p.stderr

    p = _run(tmp_path, "join")
    assert p.returncode == 0, p.stderr
    assert p.stdout.startswith(f"합류: 서버 {srv.url}, 나 alice, 세대 {srv.epoch}, 받은 변경 ")

    p = _run(tmp_path, "status")
    assert p.returncode == 0, p.stderr
    assert "상태 맞음" in p.stdout and "나 alice" in p.stdout and "보낼 것 0" in p.stdout

    # 막힌 줄 — 목록, 다시 보내기, 버리고 서버 것으로
    c = _db()
    try:
        assert tracker.get(c, iid)["title"] == "팀 일"
        with c:
            oid = c.execute("INSERT INTO sync_outbox(at, entity, row_id, issue_id, state, error)"
                            " VALUES('2026-12-05T10:00:00', 'issue', ?, ?, 'held', 'conflict')", (iid, iid)).lastrowid
    finally:
        c.close()
    p = _run(tmp_path, "held")
    assert p.returncode == 0 and f"#{oid}" in p.stdout and "conflict" in p.stdout
    p = _run(tmp_path, "held", "retry", str(oid))
    assert p.returncode == 0, p.stderr
    c = _db()
    try:
        assert c.execute("SELECT state FROM sync_outbox WHERE id=?", (oid,)).fetchone()[0] == "pending"
        with c:
            c.execute("UPDATE sync_outbox SET state='held' WHERE id=?", (oid,))
    finally:
        c.close()
    p = _run(tmp_path, "held", "drop", str(oid))
    assert p.returncode == 0, p.stderr
    p = _run(tmp_path, "held", "retry", "999999")
    assert p.returncode == 1 and "999999" in p.stderr
    p = _run(tmp_path, "held", "retry")
    assert p.returncode == 2

    # check 는 거절 뒤 곧바로 다시 보게 한다
    c = _db()
    try:
        teamsync.on_refused(c, 401)
    finally:
        c.close()
    p = _run(tmp_path, "check")
    assert p.returncode == 0, p.stderr
    c = _db()
    try:
        assert teamsync.setting(c, "team.recheck_at") == ""
        teamsync.set_setting(c, "team.state", "ok")
        tracker.update(c, iid, title="안 보낸 고침")                  # 안 보낸 줄 하나
    finally:
        c.close()

    # leave --purge 는 안 보낸 줄이 있으면 --drop-unsent 없이 거절, --yes 없이는 미리 보기만
    p = _run(tmp_path, "leave", "--purge", "--yes")
    assert p.returncode == 1 and "팀 이슈 1개" in p.stderr and "--drop-unsent 없이는 지우지 않는다" in p.stderr
    p = _run(tmp_path, "leave", "--purge", "--drop-unsent")
    assert p.returncode == 1 and "팀 이슈 1개" in p.stdout and "--yes" in p.stderr
    c = _db()
    try:
        assert teamsync.setting(c, "team.state") == "ok" and tracker.get(c, iid) is not None
    finally:
        c.close()
    p = _run(tmp_path, "leave")
    assert p.returncode == 0 and "읽기 전용" in p.stdout
    p = _run(tmp_path, "status")
    assert p.returncode == 0 and "상태 떠남" in p.stdout
    p = _run(tmp_path, "leave", "--purge", "--drop-unsent", "--yes")
    assert p.returncode == 0, p.stderr
    c = _db()
    try:
        assert tracker.get(c, iid) is None
    finally:
        c.close()


# ── 팀 서버에 닿지 못할 때(판 5 결함 6) — traceback·여러 줄이 아니라 한 줄과 종료 코드 3 ──────────────────

UNREACHABLE_RC = 3


def _closed_site(tmp_path, monkeypatch):
    """아무도 듣지 않는 루프백 포트를 `[team] url` 로 — 연결이 곧바로 거절된다. 토큰은 꼴만 맞는 가짜."""
    import sitecfg
    from team_fixture import closed_port
    url = f"http://127.0.0.1:{closed_port()}"
    token = tmp_path / "team-token"
    token.write_text("wdc_" + "x" * 40 + "\n", encoding="utf-8")
    os.chmod(token, 0o600)
    site = tmp_path / "console-site.toml"
    site.write_text(f'[team]\nurl = "{url}"\ntoken_file = "{token}"\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    sitecfg.reset_for_tests()
    return url


def _assert_unreachable(p, url):
    assert p.returncode == UNREACHABLE_RC, (p.returncode, p.stdout, p.stderr)
    assert "Traceback" not in p.stderr
    lines = p.stderr.splitlines()
    assert len(lines) == 1, p.stderr
    assert lines[0].startswith(f"팀 서버에 닿지 못했다({url}): "), lines[0]
    assert lines[0] != f"팀 서버에 닿지 못했다({url}): "                 # 까닭이 붙는다


@pytest.mark.parametrize("cmd", ["check", "join"])
def test_unreachable_check_join_one_line_rc3(tmp_path, monkeypatch, cmd):
    url = _closed_site(tmp_path, monkeypatch)
    _assert_unreachable(_run(tmp_path, cmd), url)


def test_unreachable_held_drop_one_line_rc3_keeps_line(srv, tmp_path, monkeypatch):
    console_site(tmp_path, monkeypatch, srv)
    code, body, _h = teamapi.call("POST", "/issues", json={"op_id": "t-bin-down", "fields": {
        "title": "팀 일", "size": "S", "assignee": "alice"}, "projects": ["team"], "src": {"kind": "cli", "detail": "t"}})
    assert code == 201, body
    iid = body["issue"]["id"]
    c = _db()
    try:
        teamrange.reserve(c)
    finally:
        c.close()
    assert _run(tmp_path, "join").returncode == 0
    c = _db()
    try:
        with c:
            oid = c.execute("INSERT INTO sync_outbox(at, entity, row_id, issue_id, state, error)"
                            " VALUES('2026-12-05T10:00:00', 'issue', ?, ?, 'held', 'conflict')", (iid, iid)).lastrowid
    finally:
        c.close()
    srv.stop()
    _assert_unreachable(_run(tmp_path, "held", "drop", str(oid)), srv.url)
    c = _db()
    try:
        assert c.execute("SELECT state FROM sync_outbox WHERE id=?", (oid,)).fetchone()[0] == "held"
    finally:
        c.close()


def _team_cli():
    import importlib.machinery
    import importlib.util
    path = os.path.join(WD, "bin", "team")
    spec = importlib.util.spec_from_loader("team_cli", importlib.machinery.SourceFileLoader("team_cli", path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_team_call_raising_is_one_line_rc3(tmp_path, monkeypatch, capsys):
    """`teamapi` 가 망 예외를 그대로 내도(지금은 안에서 삼키지만 그 약속이 깨져도) CLI 는 한 줄과 3 으로 끝난다."""
    import http.client
    url = _closed_site(tmp_path, monkeypatch)

    def boom(*a, **kw):
        raise http.client.RemoteDisconnected("Remote end closed connection without response")
    monkeypatch.setattr(teamapi, "_send", boom)
    real_call = teamapi.call
    rc = _team_cli().main(["check"])
    err = capsys.readouterr().err
    assert rc == UNREACHABLE_RC, err
    lines = err.splitlines()
    assert len(lines) == 1, err
    assert lines[0].startswith(f"팀 서버에 닿지 못했다({url}): Remote end closed connection without response — "), err
    assert teamapi.call is real_call                                   # 대역을 걷었다 — 프로세스 밖으로 새지 않는다


# ── leave --purge 가 플러그인 삭제 훅을 진짜로 부른다(판 5 리뷰 반영 — 결함 3 의 훅이 운영에서 안 돌던 것) ───────────

_LEAVE_PLUGIN = '''
SQL = "CREATE TABLE IF NOT EXISTS zzleave_row(issue_id INTEGER NOT NULL);"


def _purge(conn, iid):
    conn.execute("DELETE FROM zzleave_row WHERE issue_id=?", (iid,))


def register(reg):
    reg.schema(SQL, on_issue_delete=_purge)
'''

_BROKEN_PLUGIN = '''
def register(reg):
    raise RuntimeError("일부러 깨진 플러그인")
'''

_TEAM_ID = 150


def _leave_fixture(tmp_path, body):
    import helpers
    import team_fixture
    root = tmp_path / "plugins"
    (root / "zzleave").mkdir(parents=True)
    (root / "zzleave" / "plugin.py").write_text(body, encoding="utf-8")
    c = _db()
    try:
        team_fixture.joined(c)
        team_fixture.team_issue(c, _TEAM_ID, title="팀", assignee="alice", size="S")
        mine = helpers.new_issue(c, "개인 일")
        c.execute("CREATE TABLE IF NOT EXISTS zzleave_row(issue_id INTEGER NOT NULL)")
        c.executemany("INSERT INTO zzleave_row(issue_id) VALUES(?)", [(_TEAM_ID,), (mine,)])
        c.commit()
    finally:
        c.close()
    return root, mine


def _run_plugins(tmp_path, root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update({"HOME": str(tmp_path / "home"), "WATCHDOG_SITE": os.environ["WATCHDOG_SITE"],
                "WATCHDOG_TRACKER_DB": tracker.DB_PATH, "WATCHDOG_REPORTS_DIR": issue_report.REPORTS_DIR,
                "WATCHDOG_FILES_DIR": issue_file.FILES_DIR, "WATCHDOG_PLUGIN_PATH": str(root),
                "WATCHDOG_PLUGINS": "zzleave"})
    return subprocess.run([WATCHDOG, "team", *args], capture_output=True, text=True, env=env, timeout=60)


def _zz_rows():
    c = _db()
    try:
        return sorted(r[0] for r in c.execute("SELECT issue_id FROM zzleave_row"))
    finally:
        c.close()


def test_leave_purge_runs_plugin_delete_hook_in_cli(tmp_path):
    """`watchdog team leave --purge --drop-unsent --yes` 는 지우기 전에 플러그인 표 자리(`schema`)를 실어 삭제 훅을 부른다 —
    팀 이슈에 매인 플러그인 행은 걷히고 개인 이슈의 것은 남는다."""
    root, mine = _leave_fixture(tmp_path, _LEAVE_PLUGIN)
    p = _run_plugins(tmp_path, root, "leave", "--purge", "--drop-unsent", "--yes")
    assert p.returncode == 0, p.stderr
    assert _zz_rows() == [mine]
    c = _db()
    try:
        assert tracker.get(c, _TEAM_ID) is None
    finally:
        c.close()


def test_leave_purge_refuses_when_plugin_schema_fails(tmp_path):
    """켠 플러그인의 표 자리를 못 실으면 훅 없이 지우지 않는다 — 한 줄로 거절하고 아무것도 바꾸지 않는다."""
    root, mine = _leave_fixture(tmp_path, _BROKEN_PLUGIN)
    p = _run_plugins(tmp_path, root, "leave", "--purge", "--drop-unsent", "--yes")
    assert p.returncode == 1, (p.stdout, p.stderr)
    refuse = [ln for ln in p.stderr.splitlines() if "지우지 않는다" in ln]
    assert len(refuse) == 1 and "zzleave" in refuse[0], p.stderr
    assert _zz_rows() == sorted([_TEAM_ID, mine])
    c = _db()
    try:
        assert tracker.get(c, _TEAM_ID) is not None
        assert teamsync.setting(c, "team.state") != "left"
    finally:
        c.close()
    # 미리 보기는 플러그인과 상관없이 돈다(바꾸지 않으니까)
    p = _run_plugins(tmp_path, root, "leave", "--purge", "--drop-unsent")
    assert p.returncode == 1 and "팀 이슈 1개" in p.stdout and "--yes" in p.stderr


def test_first_ids_cli_prints_toml_and_show(tmp_path):
    import tomllib
    p = _run(tmp_path, "first-ids", "--show")
    assert p.returncode == 1 and "first-ids" in p.stderr
    p = _run(tmp_path, "first-ids")
    assert p.returncode == 0, p.stderr
    got = tomllib.loads(p.stdout)["server"]["first_ids"]
    assert set(got) == set(teamrange.TABLES) and "되돌릴 수 없다" in p.stderr
    p2 = _run(tmp_path, "first-ids", "--show")
    assert p2.returncode == 0 and tomllib.loads(p2.stdout)["server"]["first_ids"] == got
    p3 = _run(tmp_path, "first-ids")
    assert p3.returncode == 0 and "이미 맞췄다" in p3.stderr
    assert tomllib.loads(p3.stdout)["server"]["first_ids"] == got


def _links(iid):
    c = _db()
    try:
        return sorted(r[0] for r in c.execute("SELECT p.key FROM issue_project ip JOIN project p ON p.id=ip.project_id"
                                              " WHERE ip.issue_id=?", (iid,)))
    finally:
        c.close()


def test_check_conflicts_and_adopt_project(srv, tmp_path, monkeypatch):
    console_site(tmp_path, monkeypatch, srv)
    code, body, _h = teamapi.call("POST", "/issues", json={"op_id": "t-adopt", "fields": {
        "title": "팀 일", "size": "S", "assignee": "alice"}, "projects": ["team"], "src": {"kind": "cli", "detail": "t"}})
    assert code == 201, body
    iid = body["issue"]["id"]
    c = _db()
    try:
        pid = tracker.project_create(c, "team", "내 team")
        teamrange.reserve(c)
    finally:
        c.close()
    assert _run(tmp_path, "join").returncode == 0
    assert _links(iid) == []                                     # 개인 프로젝트에는 묶지 않는다
    c = _db()
    try:                                                         # 서버 포털의 프로젝트 변경이 들어온 장면(시드는 일지에 안 쓴다)
        with teamschema.applying(c, "t"):
            assert teamapply.reconcile_project(c, {"key": "team", "name": "팀 프로젝트", "state": "active",
                                                   "brief": ""}) == "ㄹ"
    finally:
        c.close()
    p = _run(tmp_path, "check")
    assert p.returncode == 0 and "부딪힘 1" in p.stdout and "watchdog team adopt-project team" in p.stdout
    assert "watchdog team adopt-project team" in _run(tmp_path, "status").stdout
    p = _run(tmp_path, "adopt-project", "team")
    assert p.returncode == 0, p.stderr
    assert "팀 프로젝트로 입양: team" in p.stdout
    c = _db()
    try:
        assert tuple(c.execute("SELECT id, team, name FROM project WHERE key='team'").fetchone()) == (pid, 1, "팀 프로젝트")
        assert teamsync.setting(c, "team.resync") == ""          # 같은 프로세스에서 처음부터 다시 받았다
    finally:
        c.close()
    assert _links(iid) == ["team"]
    assert _run(tmp_path, "adopt-project", "team").returncode == 1
    p = _run(tmp_path, "adopt-project", "nope")
    assert p.returncode == 1 and "nope" in p.stderr
    assert "부딪힘 0" in _run(tmp_path, "check").stdout


def test_adopt_project_not_joined_and_unreachable(tmp_path, monkeypatch):
    import team_fixture
    p = _run(tmp_path, "adopt-project", "team")
    assert p.returncode == 1 and "합류하지 않았다" in p.stderr
    url = _closed_site(tmp_path, monkeypatch)
    c = _db()
    try:
        tracker.project_create(c, "team", "내 team")
        team_fixture.joined(c)
    finally:
        c.close()
    p = _run(tmp_path, "adopt-project", "team")
    _assert_unreachable(p, url)
    c = _db()
    try:
        assert c.execute("SELECT team FROM project WHERE key='team'").fetchone()[0] == 0
    finally:
        c.close()


def test_first_ids_show_broken_record_one_line(tmp_path):
    import migrate
    c = _db()
    try:
        c.execute("INSERT INTO setting(key, value, updated) VALUES(?, ?, ?)", (migrate.CUTOVER_KEY, "{}", "2026-12-05T10:00:00"))
        c.commit()
    finally:
        c.close()
    for args in (("first-ids", "--show"), ("first-ids",)):
        p = _run(tmp_path, *args)
        assert p.returncode == 1 and "깨졌다" in p.stderr and "Traceback" not in p.stderr


def test_adopt_project_refused_on_left_console(tmp_path):
    import team_fixture
    import teamsync
    c = _db()
    try:
        tracker.project_create(c, "team", "내 team")
        team_fixture.joined(c)
        teamsync.set_setting(c, "team.state", "left")
        c.commit()
    finally:
        c.close()
    p = _run(tmp_path, "adopt-project", "team")
    assert p.returncode == 1 and "떠난" in p.stderr
    c = _db()
    try:
        assert c.execute("SELECT team FROM project WHERE key='team'").fetchone()[0] == 0
    finally:
        c.close()
