"""`watchdog team join|status|held|check|leave`(이슈 #2294 판 C 작업 11, spec 3.10) — 하위 프로세스로 쳐서 하위 명령
잡기·종료 코드·줄을 잰다. 서버는 `team_server.ServerProc`(하위 프로세스, 루프백), 콘솔 DB·리포트·첨부 자리는 이
시험의 임시 자리를 환경변수로 넘긴다."""
import os
import subprocess

import pytest

import issue_file
import issue_report
import teamapi
import teamrange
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
