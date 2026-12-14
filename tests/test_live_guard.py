"""시험 속 운영 자리 막이(이슈 #20411) — 루트 conftest 없이 돈 시험이 운영 DB·토큰에 닿지 않는다.

12-12 「배치 게이트 빨강」 이슈 20건은 다른 저장소 디렉터리에서 `PYTHONPATH` 로 관제소 모듈을 싣고 push 게이트 시험을
돌려 생겼다 — 루트 conftest 가 안 실려 `tracker.DB_PATH` 가 기본값(운영 DB)이었다. 여기서는 HOME 을 가짜로 돌려 「운영
자리」를 tmp 아래로 옮긴 뒤 같은 꼴을 재고, 진짜 운영 DB 는 건드리지 않는다.
"""
import os
import sqlite3
import subprocess
import sys

import pytest

import config
import tracker
import wdhome

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".watchdog").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv(wdhome.LIVE_HOME_TEST_ENV, str(home))   # 가짜 홈을 「실제 홈」으로 친다
    return home


def test_in_pytest_is_true_here():
    assert wdhome.in_pytest()


@pytest.mark.parametrize("root", [".watchdog", ".watchdog-server"])
def test_live_tracker_db_is_refused_before_it_is_created(fake_home, root):
    live = fake_home / root / "tracker.db"
    with pytest.raises(wdhome.LiveStateInTest, match="루트 conftest"):
        tracker.connect(str(live))
    assert not live.exists()


def test_a_tmp_db_still_opens(fake_home, tmp_path):
    p = tmp_path / "elsewhere" / "tracker.db"
    tracker.connect(str(p)).close()
    assert p.exists()


def test_live_token_file_is_refused(fake_home, monkeypatch):
    (fake_home / ".watchdog" / "token").write_text("live-token\n", encoding="utf-8")
    monkeypatch.delenv("WATCHDOG_TOKEN", raising=False)
    monkeypatch.setattr(config, "TOKEN_PATH", str(fake_home / ".watchdog" / "token"))
    with pytest.raises(wdhome.LiveStateInTest, match="토큰 파일"):
        config.cli_token()


def test_symlinked_path_to_live_db_is_refused(fake_home, tmp_path):
    link = tmp_path / "alias"
    link.symlink_to(fake_home / ".watchdog")
    with pytest.raises(wdhome.LiveStateInTest):
        tracker.connect(str(link / "tracker.db"))


def test_fake_home_alone_is_not_live(tmp_path, monkeypatch):
    """`HOME` 만 tmp 로 돌린 시험(서버 경계 시험 등)의 기본 자리는 운영이 아니다 — 실제 홈만 운영이다."""
    monkeypatch.delenv(wdhome.LIVE_HOME_TEST_ENV, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    tracker.connect(str(tmp_path / ".watchdog-server" / "tracker.db")).close()


def test_real_home_db_is_live(monkeypatch):
    """계정의 실제 홈 운영 DB 는 HOME 을 바꿔도 운영이다 — 여는 대신 던지므로 파일을 건드리지 않는다."""
    import pwd
    real = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".watchdog", "tracker.db")
    monkeypatch.setenv("HOME", "/nonexistent")
    with pytest.raises(wdhome.LiveStateInTest):
        tracker.connect(real)


def test_outside_pytest_nothing_is_refused(fake_home, monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delitem(sys.modules, "_pytest")
    wdhome.refuse_live_in_test(str(fake_home / ".watchdog" / "tracker.db"), "트래커 DB")


LEAK_TEST = '''
import config, tracker
def test_issue_lands_in_default_db():
    conn = tracker.connect()
    tracker.create(conn, "배치 게이트 빨강 — 재현", body="x", size="S")
    conn.commit()
def test_cli_reads_live_token():
    config.cli_token()
'''


def test_run_without_root_conftest_leaves_nothing_in_live_db(tmp_path):
    """사고 꼴 재현 — 관제소 밖 디렉터리의 시험 파일을 `PYTHONPATH` 로 관제소를 싣고 루트 conftest 없이 돌린다.
    고치기 전에는 가짜 홈 운영 DB 에 이슈 1건이 생기고 운영 토큰이 읽혔다."""
    home = tmp_path / "home"
    (home / ".watchdog").mkdir(parents=True)
    (home / ".watchdog" / "token").write_text("live-token\n", encoding="utf-8")
    t = tmp_path / "t"
    t.mkdir()
    (t / "test_leak.py").write_text(LEAK_TEST, encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if k not in ("WATCHDOG_TRACKER_DB", "WATCHDOG_TOKEN", "WATCHDOG_HOME", "WATCHDOG_TOKEN_FILE",
                        "PYTEST_CURRENT_TEST", "PYTEST_ADDOPTS")}
    env.update(HOME=str(home), PYTHONPATH=WD, PYTHONDONTWRITEBYTECODE="1", **{wdhome.LIVE_HOME_TEST_ENV: str(home)})
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_leak.py"],
                       cwd=t, env=env, capture_output=True, text=True, timeout=120)
    out = r.stdout + r.stderr
    assert r.returncode != 0, out
    assert "2 failed" in out, out
    assert out.count("LiveStateInTest") >= 2, out
    db = home / ".watchdog" / "tracker.db"
    if db.exists():     # 열기 전에 막으므로 보통 파일조차 없다
        assert sqlite3.connect(db).execute(
            "SELECT name FROM sqlite_master WHERE name='issue'").fetchone() is None
