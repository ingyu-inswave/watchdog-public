"""망 흉내 셋에서 쓰기가 상한 안에 끝난다(이슈 #2294 판 C 작업 6e, spec 3.5·3.8).

서버 먼저 쓰기 네 자리(팀 이슈 만들기·결정·리포트·첨부)가 닫힌 포트(즉시 거절)·매달린 서버(받기만 하고 답하지 않음)·
503 서버 앞에서 기다림 상한(JSON 5초, 리포트·첨부 30초) 안에 끝나 임시·개인 번호로 만들고, 같은 자리의 둘째 쓰기는
끊김 표시 덕에 망을 기다리지 않는지 진짜 소켓으로 잰다. 콘솔은 이 프로세스, 서버는 하위 프로세스(`ServerProc`)다 —
응답을 잃은 만들기를 자동 올리기가 같은 `op_id` 로 다시 보내 서버의 팀 이슈가 하나로 남는지, 열린 트랜잭션 안의 쓰기가
서버를 한 번도 부르지 않는지도 잰다."""
import contextlib
import os
import re
import time
import types

import pytest

import issue_file
import issue_report
import migrate
import team_fixture
import teamapi
import teampromote
import teamsync
import tracker
from team_server import ServerProc, console_site

NOW = "2026-12-05T10:00:00"
TEAM = 150
HTML = b"<html><body>report</body></html>"
WAIT = {"create": teamsync.JSON_TIMEOUT, "decision": teamsync.JSON_TIMEOUT,
        "report": teamsync.BLOB_TIMEOUT, "file": teamsync.BLOB_TIMEOUT}
QUICK = 1.0          # 닫힌 포트·503 은 이 안에 끝난다
SECOND = 0.5         # 끊김 표시 뒤의 둘째 쓰기


@contextlib.contextmanager
def _net(kind):
    """망 흉내 하나의 주소."""
    if kind == "closed":
        yield f"http://127.0.0.1:{team_fixture.closed_port()}"
    elif kind == "hang":
        with team_fixture.HangServer() as s:
            yield s.url
    else:
        with team_fixture.Busy503Server() as s:
            yield s.url


def _console(tmp_path, monkeypatch, url, *, epoch="e0"):
    """합류한 콘솔 — 팀 레포 `edge`, 팀 이슈 #150, 사이트 설정은 `url` 을 가리킨다."""
    console_site(tmp_path, monkeypatch, types.SimpleNamespace(url=url, tokens={"alice": "wdc_test"}))
    conn = tracker.connect()
    team_fixture.joined(conn, epoch=epoch)
    conn.execute("INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
                 " VALUES('edge', 'edge', 'org/edge', 'develop', 1, 1, ?, ?)", (NOW, NOW))
    conn.commit()
    team_fixture.team_issue(conn, TEAM, title="팀", size="S", tags="repo:edge")
    teamsync.mark_up(conn)
    return conn


def _write(conn, site, n):
    """그 자리의 쓰기 한 번 → 만든 행의 번호."""
    if site == "create":
        return tracker.create(conn, f"팀 일 {n}", size="S", tags="repo:edge")
    if site == "decision":
        return tracker.add_decision(conn, TEAM, title=f"고를 것 {n}", body="", options=["가", "나"])
    if site == "report":
        return issue_report.save(conn, TEAM, f"리포트 {n}", HTML)
    return issue_file.save(conn, TEAM, f"a{n}.txt", b"abc")


def _assert_temp(conn, site, rid):
    """서버에 닿지 못한 쓰기의 결과 — 개인·임시 번호."""
    assert rid is not None
    if site == "create":
        assert rid >= migrate.PERSONAL_FIRST_ID
        assert conn.execute("SELECT 1 FROM team_pending WHERE issue_id=?", (rid,)).fetchone()
    elif site == "decision":
        row = tracker.get_decision(conn, rid)
        assert rid > 1_000_000 and row["seq"] >= 1001
    elif site == "report":
        assert rid > 2_000_000
    else:
        assert rid > 1_000_000


def _timed(fn):
    t = time.monotonic()
    out = fn()
    return out, time.monotonic() - t


@pytest.mark.parametrize("site", ["create", "decision", "report", "file"])
@pytest.mark.parametrize("net", ["closed", "hang", "busy503"])
def test_write_ends_within_limit_and_second_is_instant(tmp_path, monkeypatch, net, site):
    with _net(net) as url:
        conn = _console(tmp_path, monkeypatch, url)
        try:
            teamsync.mark_up(conn)                                   # 끊김 표시 없이 시작한다
            rid, took = _timed(lambda: _write(conn, site, 1))
            _assert_temp(conn, site, rid)
            if net == "hang":
                assert WAIT[site] - 1 <= took <= WAIT[site] + 1, took
            else:
                assert took <= QUICK, took
            assert not teamsync.can_talk(conn)                       # 끊김 표시가 섰다
            rid2, took2 = _timed(lambda: _write(conn, site, 2))
            _assert_temp(conn, site, rid2)
            assert took2 <= SECOND, took2
        finally:
            conn.close()


def test_hang_first_write_actually_waited(tmp_path, monkeypatch):
    """매달림 갈래의 첫 쓰기는 정말 기다렸다 — 끊김 표시가 남아 0초로 지나간 것이 아니다."""
    with team_fixture.HangServer() as s:
        conn = _console(tmp_path, monkeypatch, s.url)
        try:
            teamsync.mark_up(conn)
            assert teamsync.can_talk(conn)
            rid, took = _timed(lambda: _write(conn, "decision", 1))
            assert took >= teamsync.JSON_TIMEOUT - 1, took
            _assert_temp(conn, "decision", rid)
        finally:
            conn.close()


# ── 하위 프로세스 서버 ────────────────────────────────────────────────

@pytest.fixture
def srv(tmp_path):
    s = ServerProc(tmp_path)
    yield s
    s.close()


def _server_counts(srv):
    db = srv.db()
    try:
        return {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("issue", "op_seen", "team_change")}
    finally:
        db.close()


def test_lost_response_create_no_duplicate(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv.url, epoch=srv.epoch)
    console_site(tmp_path, monkeypatch, srv)                         # 진짜 토큰
    real = teamapi.call
    lost = []

    def lossy(method, path, **kw):
        if method == "POST" and path == "/issues" and not lost:
            lost.append(real(method, path, **kw))                    # 서버가 받아 만들었다 — 응답은 잃는다
            srv.hang()
            return real(method, path, **kw)                          # 매달린 서버 — 기다림 상한 뒤 시간 초과
        return real(method, path, **kw)

    monkeypatch.setattr(teamapi, "call", lossy)
    try:
        iid, took = _timed(lambda: tracker.create(conn, "응답 잃은 팀 일", size="S", tags="repo:edge"))
        assert lost and lost[0][0] == 201                            # 처음 요청은 서버에 닿았다
        assert teamsync.JSON_TIMEOUT - 1 <= took <= teamsync.JSON_TIMEOUT + 1, took
        assert iid >= migrate.PERSONAL_FIRST_ID
        (pend,) = conn.execute("SELECT * FROM team_pending").fetchall()
        assert pend["issue_id"] == iid
        srv.resume()
        teamsync.mark_up(conn)                                       # 미루기가 지났다
        assert teampromote.auto_pending(conn) == 1
        new_id = lost[0][1]["issue"]["id"]
        assert migrate.sealed_link(conn, iid) == f"/issues/{new_id}"
        assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 0
        db = srv.db()
        try:
            assert db.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 1          # 팀 이슈는 하나
            assert db.execute("SELECT title FROM issue WHERE id=?", (new_id,)).fetchone()[0] == "응답 잃은 팀 일"
        finally:
            db.close()
    finally:
        srv.resume()
        conn.close()


def test_in_transaction_calls_nothing(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv.url, epoch=srv.epoch)
    console_site(tmp_path, monkeypatch, srv)
    calls = []
    real = teamapi.call
    monkeypatch.setattr(teamapi, "call", lambda *a, **kw: calls.append(a) or real(*a, **kw))
    before = _server_counts(srv)
    try:
        conn.execute("BEGIN")
        did, took = _timed(lambda: tracker.add_decision(conn, TEAM, title="트랜잭션 안", body="", options=["가"]))
        assert took <= SECOND, took
        assert calls == []
        assert tracker.get_decision(conn, did)["seq"] >= 1001                 # 임시 결정
        assert teamsync.can_talk(conn)                                       # 끊김 표시도 세우지 않는다
    finally:
        conn.close()
    assert _server_counts(srv) == before


# 본문을 올리는 CLI(리포트·첨부)의 기다림 — 매달린 서버 앞에서 콘솔이 연결 상한 + 본문 상한을 다 기다리고 DB 잠금까지 기다려
# 임시 행으로 넘어가기 **전에** CLI 가 먼저 끊기면, 세션이 다시 보내 리포트·첨부가 둘 생긴다(최종 리뷰 I2).
BLOB_CLIS = {"bin/issue-report": "issue-report", "bin/req-check": "req-check"}


@pytest.mark.parametrize("path", sorted(BLOB_CLIS))
def test_blob_cli_outwaits_server_first(path):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, path), encoding="utf-8") as f:
        src = f.read()
    # 본문을 싣는 `cli_request(…, data=data, …)` 호출 — 그 호출의 `timeout=` 값(없으면 cli_request 기본 15)
    calls = [m.group(0) for m in re.finditer(r'cli_request\("%s",[^)]*?data=data[^)]*\)' % BLOB_CLIS[path], src, re.S)]
    assert calls, f"{path}: 본문을 싣는 cli_request 호출을 못 찾았다"
    floor = teamapi.CONNECT_TIMEOUT + teamsync.BLOB_TIMEOUT + tracker.BUSY_TIMEOUT_SEC
    for c in calls:
        m = re.search(r"timeout=(\d+)", c)
        got = int(m.group(1)) if m else 15
        assert got > floor, f"{path}: CLI 기다림 {got}초 ≤ 콘솔 서버 먼저 최장 {floor}초"
