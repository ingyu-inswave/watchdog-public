"""새 DB 의 지름길(`tests/dbquick.py`, 이슈 #20816)이 진짜로 지은 것과 같은 DB 를 내는가."""
import re
import sqlite3
import threading

import dbquick
import tracker

_WHEN = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d")


def _all(path):
    """DB 의 모든 것 — 표 정의(만들어진 차례까지)와 행. 시각 글자는 지은 때라 「때」 로 접는다."""
    conn = sqlite3.connect(path)
    try:
        made = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY rowid").fetchall()
        rows = {}
        for name in (r[1] for r in made if r[0] == "table"):
            cols = [c[1] for c in conn.execute(f'PRAGMA table_info("{name}")')]
            rows[name] = [{k: "때" if _WHEN.match(str(v)) else v for k, v in zip(cols, r)} for r in conn.execute(f'SELECT * FROM "{name}"')]
        return made, rows, conn.execute("PRAGMA journal_mode").fetchone()[0], conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()


def _build(path, monkeypatch, real, plugin=()):
    with monkeypatch.context() as m:
        m.setattr(tracker, "PLUGIN_SCHEMA", list(plugin))
        if real:
            m.setattr(tracker, "_ensure_prepared", dbquick._ensure)
        tracker.connect(str(path)).close()
    return _all(path)


def test_shortcut_builds_the_same_db(tmp_path, monkeypatch):
    plugin = [("p", "CREATE TABLE IF NOT EXISTS p_note (id INTEGER PRIMARY KEY, t TEXT)")]
    quick, real = (_build(tmp_path / f"{r}.db", monkeypatch, r, plugin) for r in (False, True))
    assert quick == real
    assert len(quick[0]) > 100 and quick[2] == "wal"


def test_shortcut_is_on_and_skips_the_column_by_column_road(tmp_path, monkeypatch):
    seen = []
    with monkeypatch.context() as m:
        m.setattr(dbquick, "_ensure", lambda conn, p, key=None: seen.append(
            {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}))
        tracker.connect(str(tmp_path / "a.db")).close()
    assert "issue_task" in seen[0] and "search_journal" in seen[0]      # 진짜 점검 앞에 이미 다 서 있다


def test_db_with_anything_in_it_takes_the_real_road(tmp_path, monkeypatch):
    p = str(tmp_path / "old.db")
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE mine (x)")
    c.commit()
    c.close()
    monkeypatch.setattr(dbquick, "statements", lambda: 1 / 0)
    c = tracker.connect(p)
    assert tracker.create(c, "x", size="M")
    c.close()


def test_changed_builder_or_definition_is_not_answered_from_memory(tmp_path, monkeypatch):
    real = tracker._migrate
    with monkeypatch.context() as m:
        m.setattr(tracker, "_migrate", lambda conn: real(conn))
        assert not dbquick.usable(sqlite3.connect(tmp_path / "e.db"), str(tmp_path / "e.db"))
    assert dbquick.usable(sqlite3.connect(tmp_path / "e.db"), str(tmp_path / "e.db"))
    with monkeypatch.context() as m:
        m.setattr(tracker, "SCHEMA", tracker.SCHEMA + "\nCREATE TABLE IF NOT EXISTS zz_new (a);")
        tracker.connect(str(tmp_path / "n.db")).close()
    assert "zz_new" in {r[1] for r in _all(tmp_path / "n.db")[0]}
    tracker.connect(str(tmp_path / "o.db")).close()
    assert "zz_new" not in {r[1] for r in _all(tmp_path / "o.db")[0]}


def test_a_reused_inode_does_not_hide_the_seed_rows(tmp_path, monkeypatch):
    """지운 DB 의 inode 를 물려받은 새 DB 도 씨앗 행이 든다 — 앞 DB 의 점검 기록이 진짜 `_prepare` 를 건너뛰게 하지 않는다."""
    monkeypatch.setattr(tracker, "PLUGIN_SCHEMA", [])      # 플러그인 표가 있으면 번호가 갈려 증상이 안 난다
    old, new = str(tmp_path / "a.db"), str(tmp_path / "b.db")
    for _ in range(2):
        tracker.connect(old).close()        # 둘째 접속이 점검 기록을 적는다
    done = tracker._PREPARED[tracker._file_key(old)]
    want = _all(old)[1]
    open(new, "w").close()
    tracker._PREPARED[tracker._file_key(new)] = done
    tracker.connect(new).close()
    assert {t: len(r) for t, r in _all(new)[1].items()} == {t: len(r) for t, r in want.items()}


def test_two_first_openers_do_not_lose_a_row(tmp_path):
    """새 DB 를 여럿이 함께 처음 열어도 먼저 쓴 행이 남는다."""
    for turn in range(5):
        p, bad = str(tmp_path / f"r{turn}.db"), []
        gate = threading.Barrier(6)

        def go():
            try:
                gate.wait()
                c = tracker.connect(p)
                tracker.create(c, "x", size="M")
                c.close()
            except Exception as e:      # noqa: BLE001 — 스레드의 실패를 본문에서 단언한다
                bad.append(repr(e))
        ts = [threading.Thread(target=go) for _ in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        c = tracker.connect(p)
        assert not bad and c.execute("SELECT count(*) FROM issue").fetchone()[0] == 6
        c.close()
