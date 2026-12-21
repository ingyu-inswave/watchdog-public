"""서버 뼈대(이슈 #2294 판 B 작업 2) — init·health·status·번호 상한·raw 라우트·비워 둔 자리·백업.

서버 시험은 임시 자리의 서버 DB 만 쓴다(`tracker.DB_PATH` 는 루트 conftest 가 임시로 돌려 둔다)."""
import http.client
import importlib.machinery
import importlib.util
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import threading
import time

import pytest

import release
import state_backup
import teamrange
import tracker

from server import app, db, schema

WD = pathlib.Path(__file__).resolve().parent.parent
BIN = WD / "bin" / "watchdog-server"


# ── 도우미 ────────────────────────────────────────────────────────────

@pytest.fixture
def serve():
    """서버를 루프백 빈 포트에 띄우고 (host, port) 를 낸다 — 시험이 끝나면 내린다."""
    started = []

    def start(router=None, base=""):
        srv = app.make_server("127.0.0.1", 0, router=router, base=base)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        started.append(srv)
        return srv.server_address[1]

    yield start
    for srv in started:
        srv.shutdown()
        srv.server_close()


def _get(port, path, method="GET", body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request(method, path, body=body)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, dict(r.getheaders()), data


def _site(tmp_path, monkeypatch, text):
    p = tmp_path / "site.toml"
    p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    import sitecfg
    sitecfg.reset_for_tests()
    return p


def _cli(tmp_path, *args, site=""):
    """`bin/watchdog-server` 를 새 프로세스로 — HOME 을 임시로 두어 서버 자리(`~/.watchdog-server/`)가 그 아래로 간다."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env["HOME"] = str(tmp_path)
    if site:
        d = tmp_path / ".watchdog-server"
        d.mkdir(exist_ok=True)
        (d / "site.toml").write_text(site, encoding="utf-8")
    return subprocess.run([sys.executable, str(BIN), *args], capture_output=True, text=True, env=env, timeout=120)


# ── init ──────────────────────────────────────────────────────────────

FIRST_SITE = """
[server.first_ids]
issue = 2400
issue_report = 2300
issue_log = 33000
"""


def test_init_twice_is_idempotent(tmp_path):
    p1 = _cli(tmp_path, "init", site=FIRST_SITE)
    assert p1.returncode == 0, p1.stderr
    dbp = tmp_path / ".watchdog-server" / "tracker.db"
    c = sqlite3.connect(dbp)
    c.row_factory = sqlite3.Row

    def snap():
        seq = {r["name"]: r["seq"] for r in c.execute("SELECT name, seq FROM sqlite_sequence")}
        sett = {r["key"]: r["value"] for r in c.execute(
            "SELECT key, value FROM setting WHERE key LIKE 'server.%'")}
        users = [tuple(r) for r in c.execute("SELECT id, kind, github_login, disabled FROM user ORDER BY id")]
        return seq, sett, users

    first = snap()
    p2 = _cli(tmp_path, "init")
    assert p2.returncode == 0, p2.stderr
    assert snap() == first
    seq, sett, users = first
    assert seq["issue"] == 2399 and seq["issue_report"] == 2299 and seq["issue_log"] == 32999
    assert json.loads(sett["server.first_ids"]) == {"issue": 2400, "issue_report": 2300, "issue_log": 33000}
    assert len(sett["server.epoch"]) == 16
    # 씨앗 「나」(아이디 없는 사람)는 꺼졌고 클로드 행은 그대로다
    assert [u for u in users if u[1] == "person"] == [(1, "person", "", 1)]
    assert "(새로 정했다)" in p1.stdout and "(새로 정했다)" not in p2.stdout
    # 서버 표(schema.TABLES)가 모두 섰다
    have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(schema.TABLES) <= have and "install_code" in schema.TABLES
    c.close()


def test_init_refuses_changed_first_ids(tmp_path):
    assert _cli(tmp_path, "init", site=FIRST_SITE).returncode == 0
    p = _cli(tmp_path, "init", site=FIRST_SITE.replace("2400", "2500"))
    assert p.returncode == 1
    assert "이미 남긴 시작 번호" in p.stderr


@pytest.mark.parametrize("bad", ["nope = 5", "issue = 0", "issue = 20001", 'issue = "1"'])
def test_init_rejects_bad_first_ids(tmp_path, bad):
    p = _cli(tmp_path, "init", site=f"[server.first_ids]\n{bad}\n")
    assert p.returncode == 1 and "first_ids" in p.stderr


def test_init_in_process_records_and_disables_seed():
    conn = db.connect()
    try:
        done = db.init(conn)
        assert done["epoch_new"] and done["seed_off"] == 1
        again = db.init(conn)
        assert not again["epoch_new"] and again["seed_off"] == 0 and again["epoch"] == done["epoch"]
        assert db.ranges(conn) == {t: [1, c] for t, c in teamrange.CEILINGS.items()}
    finally:
        conn.close()


# ── status ────────────────────────────────────────────────────────────

def test_status_reads_only(tmp_path):
    assert _cli(tmp_path, "init", site=FIRST_SITE).returncode == 0
    dbp = tmp_path / ".watchdog-server" / "tracker.db"
    for side in ("", "-wal", "-shm"):
        f = pathlib.Path(str(dbp) + side)
        if f.exists():
            os.utime(f, (1_000_000_000, 1_000_000_000))
    before = {s: pathlib.Path(str(dbp) + s).read_bytes() for s in ("",) if pathlib.Path(str(dbp) + s).exists()}
    p = _cli(tmp_path, "status")
    assert p.returncode == 0, p.stderr
    assert f"서버 판 {release.compat()}." in p.stdout
    assert "issue\t2400\t2400 ~ 20000" in p.stdout
    assert "issue_report\t2300\t2300 ~ 2000000" in p.stdout
    assert "human_todo\t1\t1 ~ 1000000" in p.stdout
    assert "\t1\tperson\t-\t1" in p.stdout
    assert {s: pathlib.Path(str(dbp) + s).read_bytes() for s in before} == before
    assert os.stat(dbp).st_mtime == 1_000_000_000


def test_status_without_db_does_not_create_it(tmp_path):
    p = _cli(tmp_path, "status")
    assert p.returncode == 1 and "init 을 먼저" in p.stderr
    assert not (tmp_path / ".watchdog-server" / "tracker.db").exists()


def test_connect_ro_refuses_writes():
    c = db.connect()
    db.init(c)
    c.close()
    ro = db.connect_ro()
    try:
        with pytest.raises(sqlite3.OperationalError):
            ro.execute("UPDATE setting SET value='x' WHERE key=?", (db.EPOCH_KEY,))
    finally:
        ro.close()


# ── health·판 머리·비워 둔 자리 ────────────────────────────────────────

def test_health(serve):
    conn = db.connect()
    db.init(conn)
    ep = db.epoch(conn)
    conn.close()
    port = serve()
    code, headers, body = _get(port, "/api/v1/health")
    assert code == 200
    assert json.loads(body) == {"ok": True, "server": "watchdog-server", "schema": 1,
                                "version": app.version(), "epoch": ep, "seq": None}
    assert headers["X-Watchdog-Server-Version"] == f"{release.compat()}.{release.number()}"
    assert headers["Content-Type"].startswith("application/json")


def test_base_path_is_stripped(serve):
    port = serve(base="/watchdog")
    assert _get(port, "/watchdog/api/v1/health")[0] == 200
    # 접두 없이 와도 앱 경로로 받는다(프록시가 떼고 넘기는 설치)
    assert _get(port, "/api/v1/health")[0] == 200
    assert _get(port, "/watchdogx/api/v1/health")[0] == 404


@pytest.mark.parametrize("path", ["/c/someone/issues", "/c/", "/c", "/relay/", "/relay/x", "/watchdog/c/a/b"])
def test_reserved_paths_are_404(serve, path):
    port = serve(base="/watchdog")
    for method in ("GET", "POST"):
        code, headers, body = _get(port, path, method=method, body=b"" if method == "POST" else None)
        assert code == 404
        assert json.loads(body)["error"] == "reserved"
        assert "X-Watchdog-Server-Version" in headers


def test_doubled_slash_404_line_has_no_perm_key(serve, capsys):
    """접두 뒤 빗금이 겹친 승인 화면 주소는 404 고, 그 로그 줄에 승인 키가 없다(이슈 #20127)."""
    port = serve(base="/watchdog")
    assert _get(port, "/watchdog//c/alice/perm/SECRETKEY")[0] == 404
    err = ""
    for _ in range(100):                    # 로그 줄은 응답을 보낸 뒤에 적힌다
        err += capsys.readouterr().err
        if " -> 404" in err:
            break
        time.sleep(0.05)
    assert "GET /watchdog//c/alice/perm -> 404" in err and "SECRETKEY" not in err


def test_unknown_api_path_is_json_404(serve):
    port = serve()
    code, headers, body = _get(port, "/api/v1/nope")
    assert code == 404 and json.loads(body) == {"error": "not_found", "message": "없는 경로다"}
    assert "X-Watchdog-Server-Version" in headers


def test_routes_refuse_reserved_patterns():
    for pat in ("/c/x", "/relay/", "/c", "/relay"):
        with pytest.raises(ValueError):
            app.Route("GET", pat, lambda req: None)


# ── 번호 상한 ─────────────────────────────────────────────────────────

def _ceiling_router():
    def handler(req):
        conn = db.connect()
        try:
            with db.tx(conn):
                db.check_ceiling(conn, req.arg("table"), int(req.arg("n", "1")))
        finally:
            conn.close()
        return app.json_response(200, {"ok": True})
    return app.Router([app.Route("GET", "/api/v1/_ceiling", handler)])


@pytest.mark.parametrize("table", sorted(teamrange.CEILINGS))
def test_each_table_over_ceiling_is_409(serve, tmp_path, monkeypatch, table):
    _site(tmp_path, monkeypatch, f"[server.ceilings]\n{table} = 50\n")
    conn = db.connect()
    tracker.bump_next_id(conn, table, 50)          # 다음 번호 50 = 상한 — 아직 들어간다
    conn.close()
    port = serve(router=_ceiling_router())
    assert _get(port, f"/api/v1/_ceiling?table={table}")[0] == 200
    code, headers, body = _get(port, f"/api/v1/_ceiling?table={table}&n=2")
    assert code == 409
    assert json.loads(body) == {"error": "id_ceiling", "message": f"{table} 의 번호가 상한 50 에 닿았다",
                                "table": table, "ceiling": 50}
    assert "X-Watchdog-Server-Version" in headers
    conn = db.connect()
    tracker.bump_next_id(conn, table, 51)
    conn.close()
    assert _get(port, f"/api/v1/_ceiling?table={table}")[0] == 409


def test_ceilings_follow_site_overrides(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, "[server.ceilings]\nissue_report = 7\n")
    assert db.ceilings() == {**teamrange.CEILINGS, "issue_report": 7}
    conn = db.connect()
    try:
        assert db.ranges(conn)["issue_report"] == [1, 7]
    finally:
        conn.close()


# ── raw 라우트 ────────────────────────────────────────────────────────

def test_raw_route_streams_without_content_length(serve):
    def stream(handler, req):
        handler.send_response(200)
        handler.send_header("Content-Type", "text/plain; charset=utf-8")
        handler.end_headers()
        for piece in (b"one\n", b"two\n", b"three\n"):
            handler.wfile.write(piece)
            handler.wfile.flush()
        handler.close_connection = True

    router = app.Router([app.Route("GET", "/api/v1/_stream", stream, raw=True)])
    port = serve(router=router)
    code, headers, body = _get(port, "/api/v1/_stream")
    assert code == 200 and body == b"one\ntwo\nthree\n"
    assert "Content-Length" not in headers
    assert headers["X-Watchdog-Server-Version"] == app.version()


# ── 오류 바꾸기 ───────────────────────────────────────────────────────

def test_busy_and_io_errors(serve):
    def busy(req):
        raise db.DbBusy("locked")

    def io(req):
        raise db.IoError("disk I/O error")

    port = serve(router=app.Router([app.Route("GET", "/api/v1/_busy", busy),
                                    app.Route("GET", "/api/v1/_io", io)]))
    code, headers, body = _get(port, "/api/v1/_busy")
    assert code == 503 and json.loads(body)["error"] == "db_busy" and headers["Retry-After"] == "5"
    code, _h, body = _get(port, "/api/v1/_io")
    assert code == 500 and json.loads(body)["error"] == "io_error"


def test_unexpected_error_is_500_internal(serve):
    """처리기가 모르는 예외는 연결을 끊지 않고 500 — `/api/` 아래는 JSON `internal`, 밖은 글. 둘 다 판 머리."""
    def boom(req):
        raise RuntimeError("뜻밖의 실패")

    def overflow(req):
        raise OverflowError("Python int too large to convert to SQLite INTEGER")

    def known(req):
        raise app.ApiError(418, "teapot", "알려진 오류")      # 알려진 오류는 그대로 — 뒤의 그물이 삼키지 않는다

    port = serve(router=app.Router([app.Route("GET", "/api/v1/_boom", boom),
                                    app.Route("GET", "/api/v1/_overflow", overflow),
                                    app.Route("GET", "/api/v1/_known", known),
                                    app.Route("GET", "/page", boom)]))
    for path in ("/api/v1/_boom", "/api/v1/_overflow"):
        code, headers, body = _get(port, path)
        assert code == 500 and headers["Content-Type"].startswith("application/json")
        assert json.loads(body)["error"] == "internal" and json.loads(body)["message"]
        assert headers["X-Watchdog-Server-Version"] == app.version()
    code, _h, body = _get(port, "/api/v1/_known")
    assert code == 418 and json.loads(body)["error"] == "teapot"
    code, headers, body = _get(port, "/page")
    assert code == 500 and headers["Content-Type"].startswith("text/plain")
    assert headers["X-Watchdog-Server-Version"] == app.version()


def test_body_over_limit_is_413(serve):
    def echo(req):
        return app.json_response(200, {"n": len(req.body())})
    port = serve(router=app.Router([app.Route("POST", "/api/v1/_echo", echo, max_bytes=10)]))
    assert json.loads(_get(port, "/api/v1/_echo", "POST", b"x" * 10)[2]) == {"n": 10}
    code, _h, body = _get(port, "/api/v1/_echo", "POST", b"x" * 11)
    assert code == 413 and json.loads(body)["limit"] == 10


# ── 유닛 ──────────────────────────────────────────────────────────────

def test_units_render_server_templates(tmp_path):
    out = tmp_path / "units"
    p = _cli(tmp_path, "units", "--out", str(out))
    assert p.returncode == 0, p.stderr
    names = sorted(os.listdir(out))
    assert names == ["watchdog-server-backup.service", "watchdog-server-backup.timer", "watchdog-server.service"]
    svc = (out / "watchdog-server.service").read_text(encoding="utf-8")
    exec_line = [ln for ln in svc.splitlines() if ln.startswith("ExecStart=")]
    assert len(exec_line) == 1 and exec_line[0].endswith("/bin/watchdog-server serve") and "@" not in exec_line[0]
    assert "console.service" not in svc
    bk = (out / "watchdog-server-backup.service").read_text(encoding="utf-8")
    assert "bin/backup-state --server" in bk
    assert "OnCalendar=*-*-* 04:30:00" in (out / "watchdog-server-backup.timer").read_text(encoding="utf-8")
    for text in (svc, bk):
        assert "WATCHDOG_TRACKER_DB=%h/.watchdog-server/tracker.db" in text
        assert "@WD_DIR@" not in text and "@PYTHON@" not in text


# ── 백업 ──────────────────────────────────────────────────────────────

def _seed_server_state():
    import issue_file
    import issue_report
    conn = db.connect()
    db.init(conn)
    iid = tracker.create(conn, "서버 이슈", size="S", src=("web", "", ""))
    tracker.add_log(conn, iid, "한 줄")
    conn.execute("INSERT INTO team_change(tx, at, by_login, entity, op, entity_id, data)"
                 " VALUES (1, ?, 'tester', 'issue', 'create', ?, '{}')", (tracker._now(), str(iid)))
    conn.commit()
    issue_report.save(conn, iid, "리포트", b"<html><body>r</body></html>")
    issue_file.save(conn, iid, "a.txt", b"hello")
    conn.close()


def test_server_snapshot_holds_three_and_restore_md_names_server():
    _seed_server_state()
    out = state_backup.backup(targets=state_backup.server_sources(), restore=state_backup.SERVER_RESTORE)
    held = sorted(n for n in os.listdir(out) if n not in ("meta.json", "RESTORE.md"))
    assert held == ["files", "reports", "tracker.db"]
    meta = json.loads(pathlib.Path(out, "meta.json").read_text(encoding="utf-8"))
    assert sorted(meta["sources"]) == ["files", "reports", "tracker.db"]
    assert meta["plugin_failed"] == {}
    md = pathlib.Path(out, "RESTORE.md").read_text(encoding="utf-8")
    assert "console.service" not in md and "~/.watchdog/" not in md
    assert "systemctl --user stop watchdog-server.service" in md
    assert "watchdog-server new-epoch" in md
    steps, skipped = md.split("## 담지 않은 것")
    assert "ask-files" in steps and "ask-files" in skipped      # 팀원 요청 파일은 스냅숏에 없다 — 되살리기 차례와 담지 않은 것 둘 다 적는다
    assert f"mv {tracker.DB_PATH} {tracker.DB_PATH}.before-restore" in md


def test_console_restore_md_keeps_its_words():
    """기본(콘솔) 복원 글은 옛 글자 그대로다 — 인자를 더한 것이 콘솔 스냅숏을 바꾸지 않는다."""
    meta = {"sources": {"tracker.db": {"rows": {"issue": 1}, "source": "/x/tracker.db"}},
            "backed_up_at": "2026-12-04T04:00:00", "same_device_as_source": False}
    md = state_backup._restore_md("2026-12-04", "/bk/2026-12-04", meta)
    assert "systemctl --user stop console.service" in md
    assert "mv ~/.watchdog/tracker.db ~/.watchdog/tracker.db.before-restore" in md
    assert "# 복원 — 관제소 상태 저장소 (2026-12-04)" in md
    assert "new-epoch" not in md


def test_backup_state_cli_server_flag(tmp_path):
    _seed_server_state()
    loader = importlib.machinery.SourceFileLoader("bin_backup_state_srv", str(WD / "bin" / "backup-state"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    dest = tmp_path / "srv-backup"
    assert mod.main(["--server", "--no-prune", "--dir", str(dest)]) == 0
    (snap,) = os.listdir(dest)
    assert sorted(os.listdir(dest / snap)) == ["RESTORE.md", "files", "meta.json", "reports", "tracker.db"]
