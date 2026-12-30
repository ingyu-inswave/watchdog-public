"""DB 를 여는 값의 그물(이슈 #20668) — ① 스키마 점검은 프로세스에서 DB 파일마다 한 번 ② 화면마다 여는 횟수와 SQL 문장 수의 상한.

시간이 아니라 횟수를 잰다 — 바쁜 머신에서도 흔들리지 않는다. sqlite 는 문장과 행마다 GIL 을 놓았다 다시 잡아서, 횟수가 곧 뒤쪽 일이
도는 동안 화면이 줄 서는 횟수다."""
import os
import pathlib
import shutil
import sqlite3
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import around_page  # noqa: E402
import dash_collect  # noqa: E402
import sessionlist  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402


@pytest.fixture
def prepared(monkeypatch):
    """`_prepare` 가 돈 횟수를 세고, 프로세스 기억은 빈 채로 시작한다."""
    ran, real = [], tracker._prepare

    def spy(conn):
        ran.append(1)
        real(conn)
    monkeypatch.setattr(tracker, "_prepare", spy)
    monkeypatch.setattr(tracker, "_PREPARED", {})
    return ran


def _open(path):
    tracker.connect(str(path)).close()


def test_prepare_runs_once_per_file(prepared, tmp_path):
    a, b = tmp_path / "a.db", tmp_path / "b.db"
    _open(a)                    # 표를 짓는다 — 번호가 움직여 적지 않는다
    _open(a)                    # 한 번 더 점검하고 적는다
    n = len(prepared)
    assert n == 2
    for _ in range(5):
        _open(a)
    assert len(prepared) == n
    _open(b)
    assert len(prepared) == n + 1


def test_prepare_runs_again_when_the_schema_moves(prepared, tmp_path, monkeypatch):
    """다른 프로세스가 칸을 바꿨거나(번호), 플러그인 표가 늦게 실렸거나(지문), 파일이 바뀌었으면(inode) 다시 점검한다."""
    p = tmp_path / "a.db"
    _open(p), _open(p)
    n = len(prepared)
    other = sqlite3.connect(str(p))
    other.execute("DROP VIEW issue_task")
    other.commit()
    conn = tracker.connect(str(p))
    assert len(prepared) == n + 1 and conn.execute("SELECT COUNT(*) FROM issue_task").fetchone()[0] == 0
    conn.close()
    other.close()
    _open(p)
    n = len(prepared)
    monkeypatch.setattr(tracker, "PLUGIN_SCHEMA", [*tracker.PLUGIN_SCHEMA, ("t", "CREATE TABLE IF NOT EXISTS t_late(id INTEGER)")])
    conn = tracker.connect(str(p))
    assert len(prepared) == n + 1 and conn.execute("SELECT COUNT(*) FROM t_late").fetchone()[0] == 0
    conn.close()
    _open(p)
    n = len(prepared)
    shutil.copy(p, tmp_path / "new.db")
    os.replace(tmp_path / "new.db", p)
    _open(p)
    assert len(prepared) == n + 1


def test_memory_db_is_always_prepared(prepared):
    for k in (1, 2, 3):
        conn = tracker.connect(":memory:")
        assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 0 and len(prepared) == k
        conn.close()


def test_many_threads_open_the_same_file(prepared, tmp_path):
    p, bad = tmp_path / "a.db", []

    def run():
        try:
            conn = tracker.connect(str(p))
            conn.execute("SELECT COUNT(*) FROM issue_task").fetchone()
            conn.close()
        except Exception as e:  # noqa: BLE001
            bad.append(e)
    ts = [threading.Thread(target=run) for _ in range(12)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not bad
    n = len(prepared)
    _open(p), _open(p), _open(p)
    assert len(prepared) <= n + 1


# ── ② 화면마다의 상한 ────────────────────────────────────────────────────────

ISSUES = 40


def _seed():
    """화면이 일을 하게 만드는 최소 자료 — 이슈 40건, 그 절반에 세션, 로그와 답한 결정, 몇 건은 열린 결정."""
    conn = tracker.connect()
    try:
        ids = [tracker.create(conn, f"{chr(0xAC00 + 61 * k) * 5} 고치기", body="본문 글", tags="repo:edge", size="S") for k in range(ISSUES)]
        for k, iid in enumerate(ids):
            tracker.add_log(conn, iid, "한 일 한 줄")
            if k % 2:
                tracker.add_session(conn, iid, tmux="", bg_id=f"{k:08x}")
            for n in range(3):
                did = tracker.add_decision(conn, iid, log_id=None, title=f"물음 {n}", body="배경",
                                           options=["가", "나"])
                if n or k % 5:
                    tracker.answer_decision(conn, did, answer="가", answer_opt=1, by="user" if n else "default-auto")
        conn.commit()
        return ids
    finally:
        conn.close()


@pytest.fixture
def counted(monkeypatch):
    """요청 스레드가 DB 를 연 횟수와 돌린 문장 수. 뒤쪽 갱신 스레드의 것은 세지 않는다. `ro` 를 켜면 읽기 전용 연결
    (`dash_collect.open_ro`)도 센다."""
    n, real, real_ro = {"opens": 0, "sql": 0, "ro": False}, tracker.connect, dash_collect.open_ro

    def mine():
        return "process_request_thread" in threading.current_thread().name

    class Con(sqlite3.Connection):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            if mine():
                n["opens"] += 1
                self.set_trace_callback(lambda _q: n.__setitem__("sql", n["sql"] + 1))

    def open_ro(path=None):
        if not n["ro"]:
            return real_ro(path)
        return sqlite3.connect(pathlib.Path(path or tracker.DB_PATH).resolve().as_uri() + "?mode=ro", uri=True, factory=Con)

    monkeypatch.setattr(tracker, "connect", lambda path=None, factory=None: real(path, factory or Con))
    monkeypatch.setattr(dash_collect, "open_ro", open_ro)
    return n


# 화면 → (DB 를 여는 횟수, SQL 문장 수)의 상한. 넘으면 화면이 같은 것을 되풀이해 읽게 됐다는 뜻이다 — 올리기 전에 연 자리를
# 하나로 모으거나, 행마다 묻는 것을 한 문장으로 묶을 수 있는지 먼저 본다.
CAPS = {
    "/issues": (17, 900),
    "/issues/{iid}": (24, 300),
    "/issues/{iid}/talk": (7, 80),
    "/issues/{iid}/around": (3, 12),       # 둘레는 트래커를 한 번 통째로 읽는다(이슈 #20806) — 이슈 수만큼 묻지 않는다
    "/decisions": (2, 80),
    "/settings": (8, 70),
}


@pytest.mark.parametrize("path", list(CAPS))
def test_screen_stays_under_its_db_budget(path, counted):
    ids = _seed()
    url = path.format(iid=ids[1])
    counted["ro"] = path.endswith("/around")
    with LiveConsole() as c:
        assert c.get(url)[0] == 200          # 첫 번은 빈 캐시를 채운다
        # 세션 목록은 뒤에서 모은다. 다 모이기 전의 이슈 상세는 흐름 행을 안 읽어 문장이 50개쯤 적다 — 운영은 늘 모인 뒤라 기다렸다 잰다(이슈 #20862)
        sessionlist._assembled(False, None)
        seen = []
        for _ in range(2):                   # 짧게 사는 캐시가 다한 뒤의 값까지 상한 안이다 — 바쁜 머신에서도 안 진다
            around_page.forget()             # 둘레는 읽은 그림을 3초 든다 — 다시 읽는 값을 잰다
            counted.update(opens=0, sql=0)
            assert c.get(url)[0] == 200
            seen.append((counted["opens"], counted["sql"]))
    opens, sql = (min(v) for v in zip(*seen))
    print(f"{path}: DB 열기 {opens}번, 문장 {sql}개")
    assert opens and sql, "세지 못했다"
    assert opens <= CAPS[path][0] and sql <= CAPS[path][1], f"{path}: DB 열기 {opens}번, 문장 {sql}개 — 상한 {CAPS[path]}"
