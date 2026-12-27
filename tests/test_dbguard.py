"""운영 DB 지킴이(`dbguard.py`, 이슈 #1837) — 2026-11-16 장애를 실제 프로세스로 되밟고, 막이와 점검이 그것을 잡는지 잰다."""
import os
import shutil
import sqlite3
import subprocess
import sys

import pytest

import dbguard
import selfcheck
import tracker

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 줄마다 명령 하나를 받는 자식. `hold` 는 연결을 쥐고, `write` 는 요청마다 새 연결을 여는 콘솔 꼴이다.
CHILD = r'''
import os, sqlite3, sys
sys.path.insert(0, sys.argv[2])
import dbguard
path, held = sys.argv[1], None
def opn():
    c = sqlite3.connect(path, timeout=5); c.execute("PRAGMA journal_mode=WAL"); return c
def put(c, n):
    for _ in range(n):
        c.execute("INSERT INTO t(v) VALUES (?)", ("x" * 3000,)); c.commit()
for line in sys.stdin:
    op = line.strip()
    try:
        if op == "guard": dbguard.guard(path)
        elif op == "hold": held = opn(); held.execute("SELECT count(*) FROM t").fetchone()
        elif op == "slurp": open(path, "rb").close()
        elif op == "put": put(held, 4)
        elif op == "ddl": held.execute("CREATE TABLE u(x)"); held.commit()
        elif op == "write": c = opn(); put(c, 5); c.close()
        elif op == "close": held.close()
        elif op == "unlink": os.unlink(path + "-shm")
        elif op == "pid": print(os.getpid(), flush=True); continue
        print("ok", flush=True)
    except Exception as e:
        print(type(e).__name__, flush=True)
'''


class Proc:
    def __init__(self, path, walls=()):
        self.p = subprocess.Popen([*walls, sys.executable, "-c", CHILD, path, ROOT], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)

    def __call__(self, op):
        self.p.stdin.write(op + "\n")
        self.p.stdin.flush()
        return self.p.stdout.readline().strip()


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "t.db")
    c = sqlite3.connect(path)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, v)")
    c.executemany("INSERT INTO t(v) VALUES (?)", [("s" * 3000,)] * 50)
    c.commit()
    c.close()
    return path


@pytest.fixture
def procs(db):
    made = []

    def make(walls=()):
        made.append(Proc(db, walls))
        return made[-1]
    yield make
    for x in made:
        x.p.kill()
        x.p.wait()
        x.p.stdin.close()
        x.p.stdout.close()


def _incident(procs, guarded):
    """콘솔이 DB 파일을 열고 닫은 뒤 워커가 교대한다 → 콘솔의 열기 결과. 콘솔·새 워커는 산 채로 둔다."""
    console, old = procs(), procs()
    if guarded:
        assert console("guard") == "ok"
    assert [console("hold"), old("hold"), old("put")] == ["ok"] * 3
    got = console("slurp")
    assert old("close") == "ok"
    new = procs()
    assert [new("hold"), new("ddl"), new("put"), console("write")] == ["ok"] * 4
    return got


def test_opening_the_db_file_breaks_it_and_check_sees_it(db, procs):
    assert _incident(procs, guarded=False) == "ok"
    got = " / ".join(dbguard.check(db))
    if sqlite3.sqlite_version_info >= (3, 47) and "file is not a database" not in got:
        # 새 SQLite(3.55 에서 쟀다, 이슈 #20670)는 같은 순서에도 안 깨진다 — 63행이 다 남고, 잠금이 풀린 것은 그대로 잡힌다.
        # 막이는 여전히 있어야 한다: 배치와 머지 워커는 지금 파이썬(3.46)으로 돈다.
        c = sqlite3.connect(db)
        assert c.execute("SELECT count(*) FROM t").fetchone()[0] == 50 + 4 + 4 + 5
        c.close()
        assert "DB 잠금이 풀렸다" in got
        return
    assert "file is not a database" in got and "다른 세대" in got and "지워진 색인" in got


def test_guard_refuses_and_db_survives(db, procs):
    assert _incident(procs, guarded=True) == "LiveDbOpen"
    assert dbguard.check(db) == []
    c = sqlite3.connect(db)
    assert c.execute("SELECT count(*) FROM t").fetchone()[0] == 50 + 4 + 4 + 5      # 아무 커밋도 안 사라진다
    c.close()


@pytest.mark.skipif(not os.path.exists("/proc/locks"), reason="리눅스 잠금 표")
def test_check_sees_lost_lock_before_anything_breaks(db, procs):
    console = procs()
    assert console("hold") == "ok"
    assert dbguard.check(db) == []
    assert console("slurp") == "ok"
    assert dbguard.check(db) == [f"프로세스 {console.p.pid}: DB 잠금이 풀렸다"]


def test_guard_covers_every_python_open_but_not_sqlite(db, tmp_path, monkeypatch):
    monkeypatch.setattr(dbguard, "_paths", set())
    monkeypatch.setattr(dbguard, "_names", set())
    link = tmp_path / "sub"
    link.symlink_to(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    (other / "t.db").write_bytes(b"x")
    dbguard.guard(db)
    for f in (lambda: open(db, "rb"), lambda: os.open(db + "-shm", os.O_RDWR | os.O_CREAT), lambda: shutil.copy(db, other / "c"),
              lambda: open(os.fsencode(db + "-wal"), "rb"), lambda: open(link / "t.db", "rb")):
        with pytest.raises(dbguard.LiveDbOpen):
            f()
    (other / "t.db").read_bytes()                # 이름만 같은 남의 파일은 연다
    c = sqlite3.connect(db)
    assert c.execute("SELECT count(*) FROM t").fetchone()[0] == 50
    c.close()


def test_salts_differ_ignores_reset_and_short_heads():
    wal, shm = bytearray(32), bytearray(48)
    wal[16:24] = b"A" * 8
    assert not dbguard.salts_differ(bytes(wal), bytes(shm))          # 프레임 0 — 되감기 직후
    shm[16:20] = (3).to_bytes(4, sys.byteorder)
    assert dbguard.salts_differ(bytes(wal), bytes(shm))
    assert not dbguard.salts_differ(b"", bytes(shm))


def test_selfcheck_reports_db(monkeypatch, tmp_path):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    tracker.connect().close()
    monkeypatch.setattr(dbguard, "check", lambda p: ["읽기 실패: x", "y"])
    r = {x["name"]: x for x in selfcheck.gather(0)}["tracker_db"]
    assert (r["ok"], r["severity"], r["detail"]) == (False, "urgent", "읽기 실패: x / y")


def test_broken_db_alarms_once_from_connect_and_still_sends(monkeypatch, tmp_path):
    """진짜 깨진 DB 로 — 원장을 못 적어도 발송은 나간다."""
    import notify
    path = tmp_path / "t.db"
    path.write_bytes(b"not a database at all" * 400)
    sent = []
    monkeypatch.setattr(tracker, "DB_PATH", str(path))
    monkeypatch.setattr(notify, "_dispatch", lambda note: sent.append(note) or True)
    monkeypatch.setattr(dbguard, "_alarm_on", True)
    monkeypatch.setattr(dbguard, "_alarm_at", None)
    real = dbguard.alarm
    monkeypatch.setattr(dbguard, "alarm", lambda e: real(e, spawn=False))
    for _ in range(2):
        with pytest.raises(sqlite3.DatabaseError):
            tracker.connect()
    assert len(sent) == 1 and "DB 깨짐" in sent[0]["title"] and sent[0]["prio"] == 5


def test_alarm_ignores_ordinary_errors(monkeypatch):
    monkeypatch.setattr(dbguard, "_alarm_on", True)
    monkeypatch.setattr(dbguard, "_alarm_at", None)
    assert not dbguard.alarm(sqlite3.OperationalError("database is locked"), spawn=False)
    assert not dbguard.alarm(ValueError("malformed"), spawn=False)
    assert not dbguard.alarm(sqlite3.OperationalError("malformed JSON"), spawn=False)


@pytest.mark.parametrize("spoil,why", [(lambda p: open(p, "wb").close(), "표가 하나도 없다"),
                                       (lambda p: os.chmod(p, 0), "unable to open")])
def test_unreadable_db_is_not_reported_healthy(db, spoil, why):
    if why == "unable to open" and os.geteuid() == 0:
        pytest.skip("root 는 권한 0 도 연다")
    spoil(db)
    got = dbguard.probe(db, tries=1)
    assert len(got) == 1 and why in got[0]


def test_busy_db_is_healthy(db, monkeypatch):
    class Busy:
        def execute(self, sql):
            raise sqlite3.OperationalError("database is locked")

        def close(self):
            pass
    monkeypatch.setattr(dbguard.sqlite3, "connect", lambda *a, **kw: Busy())
    assert dbguard._read_problem(db) == ""


def test_deleted_index_is_seen_without_a_new_one(db, procs):
    console = procs()
    assert console("hold") == "ok"
    os.unlink(db + "-shm")
    assert dbguard.lost_locks(db) == [(console.p.pid, "지워진 색인을 쥐고 있다")]


# ── 다른 마운트 이름공간(가상 PC·컨테이너, 이슈 #20740) ───────────────────

def _walls(*binds):
    """마운트 이름공간만 다른 자식의 머리 명령. 못 만드는 기계면 건너뛴다."""
    argv = ["bwrap", "--die-with-parent", "--dev-bind", "/", "/", *binds]
    try:
        p = subprocess.run([*argv, "true"], capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        pytest.skip("bwrap 이 없다(꾸러미 bubblewrap)")
    if p.returncode:
        pytest.skip(f"이름공간을 못 만든다: {p.stderr[:200]}")
    return argv


@pytest.fixture
def elsewhere(db, tmp_path_factory):
    """같은 경로에 제 DB 파일이 있는 이름공간."""
    other = tmp_path_factory.mktemp("other")
    shutil.copy(db, other / "t.db")
    return _walls("--bind", str(other), os.path.dirname(db))


def _links(pid):
    return {os.path.basename(x) for x in dbguard._fd_links(pid) if "t.db" in x}


@pytest.mark.skipif(not os.path.exists("/proc/locks"), reason="리눅스 잠금 표")
@pytest.mark.parametrize("spoil,link", [("slurp", "t.db-shm"), ("unlink", "t.db-shm (deleted)")])
def test_same_path_in_another_namespace_is_not_ours(db, procs, elsewhere, spoil, link):
    """가상 PC 의 관제소는 같은 경로로 제 DB 를 쥔다 — 거기서 무슨 일이 나도 우리 경보가 아니고, 그때도 우리 사고는 잡는다."""
    ours, guest = procs(), procs(elsewhere)
    assert [ours("hold"), guest("hold")] == ["ok"] * 2
    assert dbguard.lost_locks(db) == []                       # 둘 다 멀쩡하다
    assert guest(spoil) == "ok"
    assert link in _links(guest("pid"))                       # 글자로는 우리 것과 같다
    assert dbguard.check(db) == []
    assert ours("slurp") == "ok"
    assert dbguard.lost_locks(db) == [(ours.p.pid, "DB 잠금이 풀렸다")]


@pytest.mark.skipif(not os.path.exists("/proc/locks"), reason="리눅스 잠금 표")
@pytest.mark.parametrize("spoil,why", [("slurp", "DB 잠금이 풀렸다"), ("unlink", "지워진 색인을 쥐고 있다")])
def test_our_file_held_from_another_namespace_is_still_seen(db, procs, spoil, why):
    """이름공간만 다르고 파일은 우리 것이면 진짜 사고다."""
    guest = procs(_walls())
    assert guest("hold") == "ok"
    pid = guest("pid")
    assert os.readlink(f"/proc/{pid}/ns/mnt") != os.readlink("/proc/self/ns/mnt")
    assert dbguard.lost_locks(db) == []
    assert guest(spoil) == "ok"
    assert dbguard.lost_locks(db) == [(int(pid), why)]


def test_deleted_index_is_seen_after_the_db_file_was_swapped(db, procs, tmp_path):
    """옛 DB 를 쥔 채 파일이 통째로 바뀌었다(복원) — 본 DB 까지 지워진 것이어도 잡는다."""
    console = procs()
    assert console("hold") == "ok"
    shutil.copy(db, tmp_path / "new")
    os.unlink(db + "-shm")
    os.replace(tmp_path / "new", db)
    assert {"t.db (deleted)", "t.db-shm (deleted)"} <= _links(console.p.pid)
    assert dbguard.lost_locks(db) == [(console.p.pid, "지워진 색인을 쥐고 있다")]


def _outside_pytest(code, tmp_path):
    """시험 밖 프로세스로 — 막이는 pytest 안에서 꺼지므로 배선은 여기서만 잴 수 있다."""
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    env.update(WATCHDOG_HOME=str(tmp_path), WATCHDOG_TRACKER_DB=str(tmp_path / "w.db"), WATCHDOG_NOTIFY_SINKS="none-test")
    p = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    return p.stdout.split()


def test_tracker_connect_arms_the_guard(tmp_path):
    assert _outside_pytest("""
import tracker
tracker.connect().close()
try:
    open(tracker.DB_PATH, "rb"); print("opened")
except PermissionError as e: print(type(e).__name__)
""", tmp_path) == ["LiveDbOpen"]


def test_console_alarms_from_get_and_post(monkeypatch):
    """콘솔 시작이 알림을 켜고, GET 과 POST 처리기가 놓친 깨짐 오류를 알림에 넘긴다."""
    import console
    boom = sqlite3.DatabaseError("database disk image is malformed")
    seen = []
    monkeypatch.setattr(dbguard, "alarm", seen.append)

    def die(*a, **kw):
        raise boom
    monkeypatch.setattr(console, "handle_confirm", die)       # GET /confirm 라우트가 만난 오류
    for name, inner in (("do_GET", ""), ("do_POST", "_do_post")):
        h = console.Handler.__new__(console.Handler)
        h.headers, h.path, h.command = {}, "/confirm", name[3:]
        h.client_address = ("127.0.0.1", 0)
        for k in ("_bind_relay_base", "_bind_scope", "_forward_sealed", "_send"):
            monkeypatch.setattr(h, k, lambda *a, **kw: None, raising=False)
        monkeypatch.setattr(h, "_req_src", lambda: ("", "", ""), raising=False)
        monkeypatch.setattr(h, "_req_mid", lambda: "", raising=False)
        monkeypatch.setattr(h, "_guest_refused", lambda *a: False, raising=False)
        if inner:
            monkeypatch.setattr(h, inner, die, raising=False)
        try:
            getattr(h, name)()
        except sqlite3.DatabaseError:
            pass
    assert seen == [boom, boom]


def test_console_main_turns_the_alarm_on_first(monkeypatch):
    """시작 일들이 DB 를 열기 전에 켠다. 첫 시작 단계에서 멈춰 세워, 켜기가 빠져도 시험 안에서 콘솔이 뜨지 않는다."""
    import console

    class Stop(Exception):
        pass

    def stop(*a):
        raise Stop
    on = []
    monkeypatch.setattr(dbguard, "enable_alarm", lambda: on.append(1))
    monkeypatch.setattr(console.malloctune, "apply", stop)
    monkeypatch.setattr(console.coord, "IN_CONSOLE", False)
    with pytest.raises(Stop):
        console.main()
    assert on == [1]
