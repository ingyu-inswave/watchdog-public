"""`showreg` — 세션이 보여 줄 폴더·파일의 허용 자리와 `show` 표(이슈 #20059 판 2, 설계 4.2).

허용 자리(저장소·워크트리 아래, 잡 하위 폴더, 증거 자리, 리포트 서빙 자리)만 받고, 뿌리·비밀·심링크·`.git` 은 거절한다.
가짜 저장소는 `tmp_path` 의 진짜 git 저장소다 — 워크트리 뿌리를 `git worktree list` 로 찾는 길까지 지난다.
"""
import http.server
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time

import pytest

import claudedirs
import config
import showreg
import tracker
from helpers import LiveConsole, git_commit, git_tester


@pytest.fixture
def area(tmp_path, monkeypatch):
    """저장소 `repo`(+ 워크트리 `wt`)·잡 자리·잡 보관 자리·증거 자리·서빙 자리를 만들고 모듈 값을 그리로 돌린다."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git_tester(repo, "init", "-q", "-b", "main")
    git_commit(repo, "첫", **{"README": "x\n"})
    wt = tmp_path / "wt"
    git_tester(repo, "worktree", "add", "-q", "-b", "side", str(wt))
    (repo / "docs").mkdir()
    (repo / "docs" / "index.html").write_text("<p>hi</p>", encoding="utf-8")
    (repo / "report.html").write_text("<p>r</p>", encoding="utf-8")
    (repo / "a.txt").write_text("t", encoding="utf-8")
    (repo / ".env").mkdir()
    (repo / "x").mkdir()
    (repo / "x" / "site.key").mkdir()
    (repo / "link").symlink_to(repo / "docs")
    (wt / "out").mkdir()
    jobs = tmp_path / "jobs"
    (jobs / "abcd1234" / "tmp" / "shot").mkdir(parents=True)
    archive = tmp_path / "jobs-archive"
    archive.mkdir()
    proof = tmp_path / "proof"
    (proof / "20059-x" / "after").mkdir(parents=True)
    served = tmp_path / "served"
    served.mkdir()
    monkeypatch.setattr(config, "MERGE_REPOS", {"r": {"path": str(repo)}})
    monkeypatch.setattr(showreg, "JOBS_ROOT", str(jobs))
    monkeypatch.setattr(showreg, "JOBS_ARCHIVE_ROOT", str(archive))
    monkeypatch.setattr(showreg, "PROOF_ROOT", str(proof))
    monkeypatch.setattr(showreg, "SERVED_ROOT", str(served))
    return {"repo": repo, "wt": wt, "jobs": jobs, "archive": archive, "proof": proof, "served": served}


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def test_checkout_roots_include_worktree(area):
    roots = showreg.checkout_roots()
    assert os.path.realpath(area["repo"]) in roots
    assert os.path.realpath(area["wt"]) in roots


def test_folder_under_repo_and_job_and_proof_is_accepted(area):
    for p in (area["repo"] / "docs", area["wt"] / "out", area["jobs"] / "abcd1234" / "tmp" / "shot",
              area["proof"] / "20059-x" / "after", area["served"]):
        assert showreg.check_folder(str(p)) == os.path.realpath(p), p


def test_roots_and_outside_are_refused(area):
    for p in (area["repo"], area["wt"], area["jobs"] / "abcd1234", area["jobs"], area["proof"],
              os.path.expanduser("~"), "/etc", area["repo"] / "nope", "relative/docs"):
        with pytest.raises(showreg.Refused) as e:
            showreg.check_folder(str(p))
        msg = str(e.value)
        assert msg, p
        if p not in (area["repo"] / "nope", "relative/docs"):
            assert "뿌리" in msg or "허용한 자리 밖" in msg, (p, msg)


def test_secret_symlink_and_git_are_refused(area):
    (area["repo"] / ".git" / "x").mkdir(parents=True, exist_ok=True)
    for p, why in ((area["repo"] / ".env", "비밀"), (area["repo"] / "x" / "site.key", "비밀"),
                   (area["repo"] / "link", "심링크"), (area["repo"] / ".git" / "x", ".git")):
        with pytest.raises(showreg.Refused, match=why):
            showreg.check_folder(str(p))
    with pytest.raises(showreg.Refused, match="심링크"):
        showreg.check_file(str(area["repo"] / "link" / "index.html"))


def test_jobs_root_inside_a_checkout_is_still_cut(area, monkeypatch):
    """`~/.claude` 가 체크아웃이라 잡 자리가 저장소 안에 있다 — 잡 뿌리들은 그래도 거절, 잡 하위 폴더만 받는다."""
    jobs = area["repo"] / "jobs"
    (jobs / "beef0001" / "tmp").mkdir(parents=True)
    monkeypatch.setattr(showreg, "JOBS_ROOT", str(jobs))
    for p in (jobs, jobs / "beef0001"):
        with pytest.raises(showreg.Refused, match="뿌리"):
            showreg.check_folder(str(p))
    assert showreg.check_folder(str(jobs / "beef0001" / "tmp")) == os.path.realpath(jobs / "beef0001" / "tmp")


def test_job_roots_follow_claude_config_dir(area, tmp_path):
    """계정 문맥(`claudedirs.account`)이 있으면 잡 자리는 그 설정 자리 아래 jobs·jobs-archive 다(이슈 #20357).
    문맥 안에서는 그쪽 잡 하위 폴더를 받고 뿌리는 거절하며, 끝난 잡도 그쪽 archive 에서 찾는다."""
    cfg = tmp_path / "acct"
    (cfg / "jobs" / "feed0001" / "tmp").mkdir(parents=True)
    (cfg / "jobs-archive" / "feed0002" / "tmp").mkdir(parents=True)
    sub = cfg / "jobs" / "feed0001" / "tmp"
    with claudedirs.account(str(cfg)):
        assert showreg.check_folder(str(sub)) == os.path.realpath(sub)
        for p in (cfg / "jobs", cfg / "jobs" / "feed0001", cfg / "jobs-archive"):
            with pytest.raises(showreg.Refused, match="뿌리"):
                showreg.check_folder(str(p))
        moved = {"kind": "folder", "target": str(cfg / "jobs" / "feed0002" / "tmp")}
        assert showreg.locate(moved) == str(cfg / "jobs-archive" / "feed0002" / "tmp")
    with pytest.raises(showreg.Refused):                       # 문맥 밖이면 기본 잡 자리만 잡 자리다
        showreg.check_folder(str(sub))


def test_file_kind_accepts_html_only(area):
    assert showreg.check_file(str(area["repo"] / "report.html")) == os.path.realpath(area["repo"] / "report.html")
    assert showreg.check_file(str(area["repo"] / "docs" / "index.html")).endswith("/docs/index.html")
    with pytest.raises(showreg.Refused):
        showreg.check_file(str(area["repo"] / "a.txt"))
    with pytest.raises(showreg.Refused):
        showreg.check_file(str(area["repo"] / "docs"))          # 폴더는 파일 종류가 아니다


def test_same_target_returns_existing_key(area, conn):
    now = "2026-12-08T10:00:00"
    row, existing = showreg.register(conn, str(area["repo"] / "docs"), issue=20059, title="문서", session="s1", now=now)
    assert existing is False
    assert showreg.KEY_RE.fullmatch(row["key"])
    assert row["kind"] == "folder" and row["target"] == os.path.realpath(area["repo"] / "docs")
    again, existing = showreg.register(conn, str(area["repo"] / "docs"), issue=None, title="", session="s2", now=now)
    assert existing is True
    assert again["key"] == row["key"]
    assert (again["title"], again["issue"]) == ("문서", 20059)    # 빈 새 값은 있던 값을 지우지 않는다
    renamed, _ = showreg.register(conn, str(area["repo"] / "docs"), issue=7, title="새 이름", session="", now=now)
    assert (renamed["title"], renamed["issue"]) == ("새 이름", 7)
    frow, _ = showreg.register(conn, str(area["repo"] / "report.html"), issue=None, title="", session="", now=now)
    assert frow["kind"] == "file"
    assert showreg.public_url(frow).endswith(f"/show/{frow['key']}/report.html")
    assert showreg.public_url(row).endswith(f"/show/{row['key']}/")


def test_purge_after_30_days_and_off(area, conn):
    old, _ = showreg.register(conn, str(area["repo"] / "docs"), issue=None, title="", session="",
                              now="2026-11-01T00:00:00")
    kept, _ = showreg.register(conn, str(area["served"]), issue=None, title="", session="",
                               now="2026-11-01T00:00:00")
    showreg.touch(conn, kept["key"], "2026-12-01T00:00:00")
    keys = [r["key"] for r in showreg.list_rows(conn, "2026-12-08T00:00:00")]
    assert old["key"] not in keys
    assert kept["key"] in keys
    assert showreg.get(conn, old["key"]) is None
    assert showreg.off(conn, kept["key"]) is True
    assert showreg.get(conn, kept["key"]) is None
    assert showreg.off(conn, kept["key"]) is False


def test_find_target_by_target_text(area, conn):
    """대상 글자(`scheme://호스트:포트` 또는 폴더·파일 경로)로 행 하나를 찾는다 — 없으면 None(이슈 #20059 판 3)."""
    conn.execute("INSERT INTO show(key, kind, target, workdir, created) VALUES(?,?,?,?,?)",
                 ("c" * 32, "port", "http://192.0.2.8:8104", "/w", "2026-12-08T10:00:00"))
    conn.commit()
    row = showreg.find_target(conn, "http://192.0.2.8:8104")
    assert row is not None and (row["key"], row["kind"]) == ("c" * 32, "port")
    assert showreg.find_target(conn, "http://192.0.2.8:8105") is None
    assert showreg.find_target(conn, "https://192.0.2.8:8104") is None
    folder, _ = showreg.register(conn, str(area["repo"] / "docs"), issue=None, title="", session="",
                                 now="2026-12-08T10:00:00")
    assert showreg.find_target(conn, folder["target"])["key"] == folder["key"]


def test_touch_skips_within_60_seconds(area, conn):
    row, _ = showreg.register(conn, str(area["served"]), issue=None, title="", session="", now="2026-12-08T10:00:00")
    showreg.touch(conn, row["key"], "2026-12-08T10:01:00")
    showreg.touch(conn, row["key"], "2026-12-08T10:01:30")
    assert showreg.get(conn, row["key"])["last_opened"] == "2026-12-08T10:01:00"
    showreg.touch(conn, row["key"], "2026-12-08T10:02:01")
    assert showreg.get(conn, row["key"])["last_opened"] == "2026-12-08T10:02:01"


def test_lookup_caches_and_forget(area, conn):
    assert showreg.lookup("not-a-key") is None
    row, _ = showreg.register(conn, str(area["served"]), issue=None, title="", session="", now=tracker._now())
    conn.commit()
    assert showreg.lookup(row["key"])["target"] == row["target"]
    showreg.off(conn, row["key"])
    conn.commit()
    showreg.forget(row["key"])
    assert showreg.lookup(row["key"]) is None


def test_locate_falls_back_to_jobs_archive(area, conn):
    row, _ = showreg.register(conn, str(area["jobs"] / "abcd1234" / "tmp"), issue=None, title="", session="",
                              now="2026-12-08T10:00:00")
    assert showreg.locate(row) == os.path.realpath(area["jobs"] / "abcd1234" / "tmp")
    (area["archive"] / "abcd1234").mkdir()
    shutil.move(str(area["jobs"] / "abcd1234" / "tmp"), str(area["archive"] / "abcd1234" / "tmp"))
    assert showreg.locate(row) == os.path.realpath(area["archive"] / "abcd1234" / "tmp")
    shutil.rmtree(area["archive"] / "abcd1234")
    assert showreg.locate(row) is None


# ── 주소(포트) 대상 ───────────────────────────────────────────────────────────
# 포트는 `127.0.0.1:0` 에서 받아 닫은 값이다 — 운영 콘솔·공유 포트는 건드리지 않는다.

def _free_port():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def _serve(port, cwd):
    """`cwd` 에서 `http.server` 를 띄우고 그 포트가 받을 때까지 기다린다 → Popen."""
    proc = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"], cwd=str(cwd),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"http.server 가 바로 끝났다: rc={proc.returncode}")
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return proc
        except OSError:
            time.sleep(0.05)
    proc.kill()
    raise RuntimeError("http.server 가 10초 안에 듣지 않았다")


def _stop(proc):
    if proc is not None and proc.poll() is None:
        proc.kill()
    if proc is not None:
        proc.wait(timeout=10)


def test_listener_reads_own_process_cwd():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        assert showreg.listener(port) == showreg.Listener(os.getuid(), os.getpid(), os.getcwd())
    finally:
        s.close()
    assert showreg.listener(port) is None


def test_port_registered_then_inherited_by_other_folder_is_moved(tmp_path, conn):
    """등록한 포트를 다른 폴더의 프로그램이 물려받으면 「moved」, 같은 폴더에서 다시 띄우면 열린다(Review Focus 1)."""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    port = _free_port()
    proc = None
    try:
        proc = _serve(port, a)
        row, existing = showreg.register(conn, f"http://127.0.0.1:{port}/x.html?y=1", issue=None, title="",
                                         session="", now="2026-12-08T10:00:00")
        assert existing is False
        assert row["kind"] == "port"
        assert row["target"] == f"http://127.0.0.1:{port}"
        assert row["workdir"] == os.path.realpath(a)
        assert showreg.check_live(row) == ""
        assert showreg.url_sub(f"http://127.0.0.1:{port}/x.html?y=1") == "x.html?y=1"
        assert showreg.public_url(row, showreg.url_sub(f"http://127.0.0.1:{port}/x.html?y=1")).endswith(
            f"/show/{row['key']}/x.html?y=1")
        _stop(proc)
        proc = None
        assert showreg.check_live(row) == "down"
        proc = _serve(port, b)
        assert showreg.check_live(row) == "moved"
        _stop(proc)
        proc = _serve(port, a)
        assert showreg.check_live(row) == ""
    finally:
        _stop(proc)


def test_port_refusals(monkeypatch):
    port = _free_port()
    with pytest.raises(showreg.Refused, match="듣는 서버가 없다"):
        showreg.check_port(f"http://127.0.0.1:{port}/")
    with pytest.raises(showreg.Refused, match="이 머신의 주소가 아니다"):
        showreg.check_port("http://192.0.2.1:8104/")
    with pytest.raises(showreg.Refused, match="주소 꼴이 아니다"):
        showreg.check_port(f"ftp://127.0.0.1:{port}/")
    with pytest.raises(showreg.Refused, match="주소 꼴이 아니다"):
        showreg.check_port("http://127.0.0.1/")              # 포트 없음
    monkeypatch.setattr(config, "CONSOLE_PORT", port)
    assert port in showreg.refused_ports()
    with pytest.raises(showreg.Refused, match="관제소·code-server·웹 터미널"):
        showreg.check_port(f"http://127.0.0.1:{port}/")


def test_refused_ports_skip_preview_port(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_PORT", 18097)
    monkeypatch.setattr(config, "internal_only_origins",
                        lambda: ("https://cs.example:18443", f"https://{'.'.join(('10', '0', '0', '1'))}:{config.PREVIEW_PORT}"))
    assert showreg.refused_ports() == {18097, 18443}


class _Portal(http.server.BaseHTTPRequestHandler):
    server_version = "watchdog-server"

    def do_GET(self):
        body = b"{}"
        self.send_response(404)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def test_probe_refuses_console_and_team_portal(tmp_path):
    import console
    assert showreg.CONSOLE_MARKER in console._not_found("/x").encode("utf-8")
    with LiveConsole() as lc:
        assert showreg.probe_is_console(lc.base) is True
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Portal)
    th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    th.start()
    try:
        assert showreg.probe_is_console(f"http://127.0.0.1:{srv.server_address[1]}") is True
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=5)
    port = _free_port()
    proc = None
    try:
        proc = _serve(port, tmp_path)
        assert showreg.probe_is_console(f"http://127.0.0.1:{port}") is False
    finally:
        _stop(proc)
    assert showreg.probe_is_console(f"http://127.0.0.1:{_free_port()}") is False     # 연결 실패


def test_local_host_needs_every_address_local(monkeypatch):
    """이름이 이 머신 주소 하나와 바깥 주소 하나로 풀리면 거절 — 나중에 다시 풀 때 바깥으로 갈 수 있다."""
    assert showreg.local_host("127.0.0.1") is True
    real = socket.getaddrinfo

    def mixed(host, *a, **kw):
        if host == "mixed.test":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 0)),
                    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.1", 0))]
        if host == "empty.test":
            return []
        return real(host, *a, **kw)

    monkeypatch.setattr(socket, "getaddrinfo", mixed)
    assert showreg.local_host("mixed.test") is False
    assert showreg.local_host("empty.test") is False
    with pytest.raises(showreg.Refused, match="이 머신의 주소가 아니다"):
        showreg.check_port(f"http://mixed.test:{_free_port()}/")


class _Redirect(http.server.BaseHTTPRequestHandler):
    """평문 요청을 바깥 호스트(TEST-NET)의 같은 포트로 308 한다."""

    def do_GET(self):
        port = self.server.server_address[1]
        self.send_response(308)
        self.send_header("Location", f"https://192.0.2.1:{port}/__show_probe__")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *a):
        pass


def test_probe_does_not_follow_redirect_off_machine(monkeypatch):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Redirect)
    th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    th.start()
    calls = []
    real = showreg._probe_once

    def spy(scheme, host, port):
        calls.append((scheme, host, port))
        return real(scheme, host, port)

    monkeypatch.setattr(showreg, "_probe_once", spy)
    try:
        # 따라가지 못하는 https 308 — 관제소인지 모른다. 모르면 받지 않는다(판 2 Task 11)
        with pytest.raises(showreg.Refused, match="관제소인지 확인하지 못했다"):
            showreg.probe_is_console(f"http://127.0.0.1:{srv.server_address[1]}")
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=5)
    assert calls == [("http", "127.0.0.1", srv.server_address[1])]      # 바깥 308 은 따라가지 않았다


# ── 판 2 Task 11 — 다른 폴더에서 다시 등록·사본 콘솔 거르기·루프백 경고 ─────────────────────────────────────────

def test_port_reregistered_from_other_folder_gets_new_key(tmp_path, conn):
    """R-T11-1 — 같은 대상이라도 지금 잰 작업 폴더가 다르면 다른 프로그램이다. 옛 행을 지우고(옛 주소는 없는 주소) 새 열쇠로
    넣는다. 같은 폴더면 있던 열쇠다."""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    port = _free_port()
    proc = None
    try:
        proc = _serve(port, a)
        first, existing = showreg.register(conn, f"http://127.0.0.1:{port}/", issue=1, title="A", session="",
                                           now="2026-12-08T10:00:00")
        assert existing is False and not first.get("replaced")
        same, existing = showreg.register(conn, f"http://127.0.0.1:{port}/", issue=None, title="", session="",
                                          now="2026-12-08T10:00:00")
        assert existing is True and same["key"] == first["key"] and not same.get("replaced")
        _stop(proc)
        proc = _serve(port, b)
        second, existing = showreg.register(conn, f"http://127.0.0.1:{port}/", issue=2, title="B", session="",
                                            now="2026-12-08T10:00:00")
        assert existing is False and second["replaced"] == first["key"]
        assert second["key"] != first["key"] and second["workdir"] == os.path.realpath(b)
        assert showreg.get(conn, first["key"]) is None and showreg.lookup(first["key"]) is None
        assert showreg.check_live(second) == ""
    finally:
        _stop(proc)


def test_swap_key_db_error_does_not_fail_the_registration(tmp_path, conn, monkeypatch, capsys):
    """열쇠 갈이는 옛 등록이 이미 바뀌고 커밋된 뒤다 — 내 링크 갈이의 DB 오류가 등록을 실패시키면 안 된다(이슈 #20434)."""
    import mylinks
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    port = _free_port()
    proc = None
    try:
        proc = _serve(port, a)
        first, _ = showreg.register(conn, f"http://127.0.0.1:{port}/", issue=1, title="A", session="",
                                    now="2026-12-08T10:00:00")
        _stop(proc)
        proc = _serve(port, b)

        def boom(*_a):
            raise sqlite3.OperationalError("database is locked")
        monkeypatch.setattr(mylinks, "swap_key", boom)
        second, existing = showreg.register(conn, f"http://127.0.0.1:{port}/", issue=2, title="B", session="",
                                            now="2026-12-08T10:00:00")
        assert existing is False and second["replaced"] == first["key"]
        assert showreg.get(conn, second["key"]) is not None
        assert "database is locked" in capsys.readouterr().err
    finally:
        _stop(proc)


def test_handle_api_says_replaced_and_warns_loopback_only(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    port = _free_port()
    proc = None
    try:
        proc = _serve(port, a)
        code, first = showreg.handle_api("register", {"target": f"http://127.0.0.1:{port}/"}, "")
        assert code == 200 and first["existing"] is False and not first.get("replaced")
        assert "0.0.0.0" in first["warn"]                         # 127.0.0.1 에만 듣는다
        _stop(proc)
        proc = _serve(port, b)
        code, second = showreg.handle_api("register", {"target": f"http://127.0.0.1:{port}/"}, "")
        assert code == 200 and second["replaced"] is True and second["key"] != first["key"]
        assert second["existing"] is False
    finally:
        _stop(proc)


def test_loopback_only_reads_listen_address():
    for addr, want in (("127.0.0.1", True), ("0.0.0.0", False)):
        s = socket.socket()
        try:
            s.bind((addr, 0))
            s.listen()
            assert showreg.loopback_only(s.getsockname()[1]) is want, addr
        finally:
            s.close()
    s = socket.socket(socket.AF_INET6)
    try:
        try:
            s.bind(("::1", 0))
        except OSError:
            return                                    # IPv6 가 꺼진 머신 — 위 둘로 족하다
        s.listen()
        assert showreg.loopback_only(s.getsockname()[1]) is True
    finally:
        s.close()


class _Slow(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        time.sleep(showreg.PROBE_SEC + 1)

    def log_message(self, *a):
        pass


def test_probe_timeout_and_tls_error_refuse(monkeypatch):
    """R-T11-3 (가) — 시간 초과·TLS 오류는 「관제소 아님」이 아니라 「모른다」 — 받지 않는다. 연결 거절은 그대로 False."""
    monkeypatch.setattr(showreg, "PROBE_SEC", 0.3)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Slow)
    srv.daemon_threads = True
    th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    th.start()
    try:
        port = srv.server_address[1]
        with pytest.raises(showreg.Refused, match="관제소인지 확인하지 못했다"):
            showreg.probe_is_console(f"http://127.0.0.1:{port}")
        with pytest.raises(showreg.Refused, match="관제소인지 확인하지 못했다"):
            showreg.probe_is_console(f"https://127.0.0.1:{port}")       # 평문 서버에 TLS — TLS 오류(또는 시간 초과)
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=5)
    assert showreg.probe_is_console(f"http://127.0.0.1:{_free_port()}") is False


def test_live_reprobes_when_listener_pid_changes(monkeypatch):
    """R-T11-3 (나) — 등록 때 잰 pid 와 지금 듣는 pid 가 다르면 관제소인지 다시 묻는다. 같은 폴더에서 사본 콘솔을 띄웠으면
    열지 않고, 보통 앱을 다시 띄웠으면 열린다(한 번 잰 pid 는 다시 묻지 않는다)."""
    with LiveConsole() as lc:
        port = int(lc.base.rsplit(":", 1)[1].split("/")[0])
        me = showreg.listener(port)
        assert me.pid == os.getpid()
        row = {"key": "c" * 32, "kind": "port", "target": f"http://127.0.0.1:{port}", "workdir": me.cwd,
               "pid": me.pid}
        showreg.forget(row["key"])
        assert showreg.check_live(row) == ""                              # 잰 그 프로세스 그대로 — 묻지 않는다
        moved = dict(row, key="d" * 32, pid=me.pid + 100000)
        showreg.forget(moved["key"])
        assert showreg.check_live(moved) == "console"                     # 같은 폴더·새 pid 가 관제소다
    calls = []

    def not_console(origin):
        calls.append(origin)
        return False

    monkeypatch.setattr(showreg, "probe_is_console", not_console)
    monkeypatch.setattr(showreg, "listener", lambda port: showreg.Listener(os.getuid(), 4242, "/w"))
    app = {"key": "e" * 32, "kind": "port", "target": "http://127.0.0.1:9", "workdir": "/w", "pid": 4141}
    showreg.forget(app["key"])
    assert showreg.check_live(app) == "" and showreg.check_live(app) == ""
    assert len(calls) == 1                                                 # 보통 앱의 새 pid 는 한 번만 묻는다

    def unsure(origin):
        raise showreg.Refused("관제소인지 확인하지 못했다")

    monkeypatch.setattr(showreg, "probe_is_console", unsure)
    other = dict(app, key="f" * 32)
    showreg.forget(other["key"])
    assert showreg.check_live(other) == "unsure"


def test_register_stores_probed_pid(tmp_path, conn):
    port = _free_port()
    proc = None
    try:
        proc = _serve(port, tmp_path)
        row, _e = showreg.register(conn, f"http://127.0.0.1:{port}/", issue=None, title="", session="",
                                   now="2026-12-08T10:00:00")
        assert row["pid"] == proc.pid
    finally:
        _stop(proc)


def test_register_remembers_the_first_path_of_a_port(tmp_path, conn):
    """표에는 `scheme://호스트:포트` 만 있어 목록에서 열면 뿌리로 갔다(판 4) — 경로와 질의를 `sub` 에 적는다. 경로 없이 다시 등록해도
    있던 값을 지우지 않고, 새 경로는 덮는다."""
    port = _free_port()
    proc = _serve(port, str(tmp_path))
    base = f"http://127.0.0.1:{port}"
    try:
        def sub(url):
            row, _existing = showreg.register(conn, url, issue=None, title="", session="", now=tracker._now())
            return row["sub"]
        assert sub(base + "/cmp/가.html?x=1#조각") == "cmp/%EA%B0%80.html?x=1"
        assert sub(base) == sub(base + "/") == "cmp/%EA%B0%80.html?x=1"
        assert sub(base + "/b.html") == "b.html"
        assert showreg.get(conn, showreg.find_target(conn, base)["key"])["sub"] == "b.html"
    finally:
        _stop(proc)


def test_show_table_new_columns_migrate_old_db(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE show (key TEXT PRIMARY KEY, kind TEXT NOT NULL, target TEXT NOT NULL UNIQUE,"
              " workdir TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', issue INTEGER,"
              " session TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, last_opened TEXT NOT NULL DEFAULT '')")
    c.execute("INSERT INTO show(key, kind, target, created) VALUES('k', 'port', 'http://127.0.0.1:1', 'x')")
    c.commit()
    c.close()
    conn = tracker.connect(str(path))
    try:
        assert dict(conn.execute("SELECT pid, sub FROM show WHERE key='k'").fetchone()) == {"pid": 0, "sub": ""}
    finally:
        conn.close()


# ── 결정 카드 주소 등록(이슈 #20059 판 3, 설계 4.4) ─────────────────────────────────────────────

APP = "http://192.0.2.8:8104"
CARD = "[결정 필요] 비교 확인 — 매뉴얼 비교를 띄웠다"


@pytest.fixture
def card(https_console_base, code_server_base, monkeypatch):
    """`register` 대역 — 부른 (대상, 이슈, 제목) 을 쌓고, `refuse` 에 든 까닭이 있으면 그것으로 거절한다."""
    calls, refuse = [], {}

    def fake_register(conn, target, *, issue, title, session, now, pc=""):
        calls.append((target, issue, title))
        if refuse:
            raise showreg.Refused(refuse["why"])
        return {"key": "k" * 32, "target": target}, False
    monkeypatch.setattr(showreg, "register", fake_register)
    return calls, refuse


def test_card_registers_port_url_once_with_label(card, conn):
    calls, _r = card
    text = f"{CARD} — 볼 것: 비교 화면 {APP}/_compare/index.html — 볼 것: 원본 {APP}/a.html"
    assert showreg.card_refusals(conn, text, issue=7) == []
    assert calls == [(f"{APP}/_compare/index.html", 7, "비교 화면")]      # 같은 origin 은 한 번


def _card_row(conn):
    conn.execute("INSERT INTO show(key, kind, target, workdir, created) VALUES(?,?,?,?,?)",
                 ("d" * 32, "port", APP, "/w", "2026-12-08T10:00:00"))
    conn.commit()


def test_card_skips_already_registered_and_live(card, conn, monkeypatch):
    calls, _r = card
    _card_row(conn)
    monkeypatch.setattr(showreg, "check_live", lambda row: "")
    assert showreg.card_refusals(conn, f"{CARD} — 볼 것: 비교 화면 {APP}/_compare/index.html", issue=7) == []
    assert calls == []


def _listener(monkeypatch, cwd):
    """8104 를 쥔 프로세스 대역 — `cwd` 가 None 이면 듣는 서버가 없다. 실제 포트와 `/proc` 은 보지 않는다."""
    import types
    who = None if cwd is None else types.SimpleNamespace(uid=os.getuid(), cwd=cwd, pid=4321)
    monkeypatch.setattr(showreg, "local_host", lambda h: True)
    monkeypatch.setattr(showreg, "listener", lambda port: who)
    monkeypatch.setattr(showreg, "probe_is_console", lambda origin: False)


def test_card_reregisters_port_taken_over_by_other_folder(https_console_base, conn, monkeypatch):
    """행은 있지만 다른 폴더의 서버가 포트를 물려받았다 — 건너뛰면 카드가 「다른 폴더의 프로그램」 화면을 가리킨다. 새 열쇠로 바뀐다."""
    _card_row(conn)
    _listener(monkeypatch, "/other")
    assert showreg.check_live(showreg.find_target(conn, APP)) == "moved"
    assert showreg.card_refusals(conn, f"{CARD} — 볼 것: 비교 화면 {APP}/a.html", issue=7) == []
    row = showreg.find_target(conn, APP)
    assert row["key"] != "d" * 32 and (row["workdir"], row["issue"], row["title"]) == ("/other", 7, "비교 화면")
    assert showreg.check_live(row) == ""


def test_card_refuses_registered_but_dead_port(https_console_base, conn, monkeypatch):
    _card_row(conn)
    _listener(monkeypatch, None)
    assert showreg.card_refusals(conn, f"{CARD} — 볼 것: 비교 화면 {APP}/a.html", issue=7) == [
        (f"{APP}/a.html", "8104 에서 듣는 서버가 없다")]


def test_card_refusal_carries_url_and_reason(card, conn):
    calls, refuse = card
    refuse["why"] = "8104 에서 듣는 서버가 없다"
    text = f"{CARD} — 볼 것: 비교 화면 {APP}/_compare/index.html."
    assert showreg.card_refusals(conn, text, issue=7) == [
        (f"{APP}/_compare/index.html", "8104 에서 듣는 서버가 없다")]
    assert len(calls) == 1


def test_card_internal_only_mark_skips_segment(card, conn):
    calls, _r = card
    text = (f"{CARD} — 볼 것: 편집기 (사내 전용) https://192.0.2.8:8443/?folder=/w"
            f" — 슬롯 화면 {APP}/x 는 (사내 전용) 이다")
    assert showreg.card_refusals(conn, text, issue=7) == []
    assert calls == []


def test_card_ignores_urls_outside_port_rule(card, conn):
    """관제소 주소, 바깥 주소, 사내 전용 origin(미리보기 8100·code-server)은 판정 밖이라 등록하지 않는다."""
    import helpers
    calls, _r = card
    text = (f"{CARD} — 볼 것: 이슈 {helpers.TEST_OPS_BASE}/issues/3 — 볼 것: 바깥 https://example.com/x"
            f" — 볼 것: 미리보기 https://192.0.2.8:8100/p/a — 볼 것: 코드 {helpers.TEST_CODE_SERVER_BASE}/?folder=/w")
    assert showreg.card_refusals(conn, text, issue=7) == []
    assert calls == []
