"""usagescan 배치 — 카탈로그 행, 유닛 띄우기, 잠금, 진입점, 상태 백업(이슈 #20436 판 2 작업 3).

진짜 systemd 도 진짜 `~/.claude/projects` 도 건드리지 않는다(`subprocess.run`·`Popen` 은 대역)."""
import fcntl
import json
import os
import sqlite3
import sys

import pytest

import batch
import config
import state_backup
import usagescan


class _P:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def _fake_run(calls, active="inactive", spawn_rc=0):
    def run(argv, **k):
        calls.append(argv)
        if "is-active" in argv:
            return _P(0, active + "\n")
        if argv[0] == "systemd-run":
            return _P(spawn_rc, "", "boom" if spawn_rc else "")
        return _P()
    return run


# ── 카탈로그 ───────────────────────────────────────────────────────────

def test_catalog_row_shape_and_runner():
    row = batch.CATALOG["usage-scan"]
    assert row["action"] == "command" and row["run"] == "usage_scan"
    assert row["name"] == "토큰 사용량 모으기"
    assert row["seed"] == [("*", f"{h:02d}:50") for h in range(24)]
    assert batch.RUNNERS["usage_scan"] is usagescan.run_batch


# ── run_batch ──────────────────────────────────────────────────────────

def test_run_batch_spawns_a_unit_with_idle_io_and_env(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(usagescan.subprocess, "run", _fake_run(calls))
    monkeypatch.setattr(usagescan.claude_run, "systemd_user_ok", lambda: True)
    for k in ("WATCHDOG_HOME", "WATCHDOG_SITE", "WATCHDOG_USAGE_DB", "WATCHDOG_CLAUDE_PROJECTS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "proj"))
    ok, line = usagescan.run_batch()
    assert ok and usagescan.UNIT in line
    spawn = [a for a in calls if a[0] == "systemd-run"][0]
    assert f"--unit={usagescan.UNIT}" in spawn and "--collect" in spawn
    assert "--property=Nice=10" in spawn and "--property=IOSchedulingClass=idle" in spawn
    assert any(a.startswith("--property=RuntimeMaxSec=") for a in spawn)
    assert f"--setenv=WATCHDOG_HOME={tmp_path / 'home'}" in spawn
    assert f"--setenv=WATCHDOG_USAGE_DB={config.USAGE_DB_PATH}" in spawn
    assert f"--setenv=WATCHDOG_CLAUDE_PROJECTS={tmp_path / 'proj'}" in spawn
    assert not any(a.startswith("--setenv=WATCHDOG_SITE") for a in spawn)      # 안 정한 것은 안 이어 준다
    assert spawn[-3] == sys.executable and spawn[-2].endswith("usagescan.py") and spawn[-1] == "scan"
    assert os.path.dirname(config.USAGE_DB_PATH) in " ".join(spawn)           # 로그가 DB 옆에 선다


def test_run_batch_skips_when_the_unit_is_already_active(monkeypatch):
    calls = []
    monkeypatch.setattr(usagescan.subprocess, "run", _fake_run(calls, active="active"))
    monkeypatch.setattr(usagescan.claude_run, "systemd_user_ok", lambda: True)
    ok, line = usagescan.run_batch()
    assert ok and "이미 도는 중" in line
    assert not [a for a in calls if a[0] == "systemd-run"]


def test_run_batch_reports_a_failed_spawn(monkeypatch):
    calls = []
    monkeypatch.setattr(usagescan.subprocess, "run", _fake_run(calls, spawn_rc=1))
    monkeypatch.setattr(usagescan.claude_run, "systemd_user_ok", lambda: True)
    ok, line = usagescan.run_batch()
    assert not ok and "boom" in line


def test_run_batch_without_systemd_detaches_through_merge_queue(monkeypatch):
    import merge_queue
    got = {}
    monkeypatch.setattr(usagescan.claude_run, "systemd_user_ok", lambda: False)
    monkeypatch.setattr(usagescan.subprocess, "run", lambda *a, **k: pytest.fail("systemd 없는 자리에서 systemctl 을 불렀다"))

    def detached(workdir, argv, *, log_path=None, who=""):
        got.update(workdir=workdir, argv=argv, log=log_path)
        return True
    monkeypatch.setattr(merge_queue, "_spawn_detached", detached)
    ok, line = usagescan.run_batch()
    assert ok and "systemd" in line
    assert got["argv"][0] == sys.executable and got["argv"][-1] == "scan"
    assert got["log"].endswith("usage-scan.log")


def test_run_batch_without_systemd_skips_when_the_lock_is_held(monkeypatch):
    import merge_queue
    monkeypatch.setattr(usagescan.claude_run, "systemd_user_ok", lambda: False)
    monkeypatch.setattr(merge_queue, "_spawn_detached", lambda *a, **k: pytest.fail("잠금이 있는데 띄웠다"))
    f = open(usagescan.lock_path(), "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ok, line = usagescan.run_batch()
    finally:
        f.close()
    assert ok and "이미 도는 중" in line


def test_lock_path_follows_the_db_path(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "USAGE_DB_PATH", str(tmp_path / "x.db"))
    assert usagescan.lock_path() == str(tmp_path / "x.db.lock")


# ── main ───────────────────────────────────────────────────────────────

def test_main_scan_json_prints_the_summary(monkeypatch, tmp_path, capsys):
    root = tmp_path / "proj"
    root.mkdir()
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(root))
    assert usagescan.main(["scan", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["files"] == 0 and out["errors"] == 0 and "took_s" in out
    assert os.path.exists(config.USAGE_DB_PATH)


def test_main_scan_plain_prints_one_line(monkeypatch, tmp_path, capsys):
    root = tmp_path / "proj"
    root.mkdir()
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(root))
    assert usagescan.main(["scan"]) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 1


def test_main_scan_returns_zero_without_touching_the_db_when_the_lock_is_held(capsys):
    f = open(usagescan.lock_path(), "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert usagescan.main(["scan"]) == 0
    finally:
        f.close()
    assert "이미 도는" in capsys.readouterr().out
    assert not os.path.exists(config.USAGE_DB_PATH)


@pytest.mark.parametrize("argv", [[], ["nope"], ["scan", "--bad"], ["scan", "extra"]])
def test_main_unknown_args_return_2(argv, capsys):
    assert usagescan.main(argv) == 2
    assert not os.path.exists(config.USAGE_DB_PATH)


def test_script_runs_as_main_guarded(tmp_path):
    """Pool(forkserver)이 모듈을 다시 불러도 진입점이 안 돈다 — 가드가 있어야 한다."""
    src = open(usagescan.__file__, encoding="utf-8").read()
    assert 'if __name__ == "__main__":' in src and "sys.exit(main())" in src


# ── 상태 백업 ──────────────────────────────────────────────────────────

def test_backup_sources_add_usage_db_only_when_the_file_exists():
    names = lambda: [(k, n) for k, n, _p, _t in state_backup._core_sources()]   # noqa: E731
    assert ("db", "usage.db") not in names()
    usagescan.connect().close()
    got = {n: (k, p, t) for k, n, p, t in state_backup._core_sources()}
    assert got["usage.db"] == ("db", config.USAGE_DB_PATH, ("file", "use"))
    assert list(got)[0] == "tracker.db"


def test_backup_without_usage_db_still_succeeds_and_with_it_holds_the_rows():
    import tracker
    conn = tracker.connect()
    try:
        tracker.create(conn, "이슈", size="M")
        conn.commit()
    finally:
        conn.close()
    out = state_backup.backup()
    assert not os.path.exists(os.path.join(out, "usage.db"))
    conn = usagescan.connect()
    conn.execute("INSERT INTO file(path, sid, role, role_v, size, mtime_ns, off, head) VALUES ('a','s','r',1,1,1,1,'h')")
    conn.close()
    out = state_backup.backup()
    meta = json.load(open(os.path.join(out, "meta.json"), encoding="utf-8"))
    assert meta["sources"]["usage.db"]["ok"] is True and meta["sources"]["usage.db"]["rows"] == {"file": 1, "use": 0}
    chk = sqlite3.connect(os.path.join(out, "usage.db"))
    try:
        assert chk.execute("SELECT COUNT(*) FROM file").fetchone()[0] == 1
    finally:
        chk.close()
    md = open(os.path.join(out, "RESTORE.md"), encoding="utf-8").read()
    assert f"cp {os.path.join(out, 'usage.db')} {config.USAGE_DB_PATH}" in md
    # tracker 자리를 치우는 줄은 tracker.db 것뿐이다 — usage.db 가 그 자리로 안 들어간다
    assert f"mv {config.USAGE_DB_PATH}" not in md
    assert f"rm -f {config.USAGE_DB_PATH}-wal {config.USAGE_DB_PATH}-shm" in md
    assert f"cp {os.path.join(out, 'usage.db')} {state_backup.tracker.DB_PATH}" not in md


def test_restore_md_tracker_sidecar_line_appears_once_and_usage_gets_its_own(tmp_path):
    """콘솔 되살리기 글은 db 자리가 `~/…` 꼴이고 원본은 절대경로라, 원본 비교로는 tracker.db 도 한 줄 더 받았다."""
    tr = os.path.join(str(tmp_path), "home", "tracker.db")
    us = os.path.join(str(tmp_path), "home", "usage.db")
    meta = {"backed_up_at": "2026-12-15T00:00:00", "sources": {
        "tracker.db": {"source": tr, "rows": {"issue": 1}}, "usage.db": {"source": us, "rows": {"file": 1}}}}
    md = state_backup._restore_md("2026-12-15", str(tmp_path / "out"), meta)
    rms = [ln for ln in md.splitlines() if ln.startswith("rm -f ")]
    assert len(rms) == 2 and f"rm -f {tr}-wal" not in md   # 콘솔 글의 tracker 줄은 `~/…` 꼴 하나뿐이다
    assert rms.count(f"rm -f {us}-wal {us}-shm") == 1
