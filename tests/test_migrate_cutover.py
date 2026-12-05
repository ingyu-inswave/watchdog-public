"""판 E 번호 맞추기(이슈 #2294, spec 2026-12-03-team-shape-pan-e-143-cutover 3.2) — `migrate.cutover_ids` 가 한
트랜잭션 안에서 일곱 표의 서버 첫 번호를 재고 개인 다음 번호를 올린다. DB 는 루트 conftest 가 시험마다 `tmp_path` 로
격리한다."""
import threading
import time
import tomllib

import pytest

import migrate
import team_fixture
import teamrange
import tracker

TS = "2026-12-05T10:00:00"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _seq(c, t):
    r = c.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (t,)).fetchone()
    return r[0] if r else None


def test_empty_db_first_ids_are_one_and_personal_bumped(conn):
    got = migrate.cutover_ids(conn)
    assert got["new"] is True
    assert got["first_ids"] == {t: 1 for t in teamrange.TABLES}
    assert got["personal_next"] == {t: teamrange.personal_first(t) for t in teamrange.TABLES}
    assert _seq(conn, "issue") == teamrange.CEILINGS["issue"]
    assert tracker.create(conn, "뒤", size="S") == teamrange.personal_first("issue")


def test_deleted_ids_count_via_sequence(conn):
    for i in range(3):
        tracker.create(conn, f"이슈 {i}", size="S")
    with conn:
        conn.execute("DELETE FROM issue WHERE id=3")
    assert migrate.cutover_ids(conn)["first_ids"]["issue"] == 4


def test_already_bumped_sequence_is_ignored(conn):
    tracker.create(conn, "하나", size="S")
    tracker.create(conn, "둘", size="S")
    tracker.bump_next_id(conn, "issue", teamrange.personal_first("issue"))   # migrate seal 이 남긴 꼴
    assert migrate.cutover_ids(conn)["first_ids"]["issue"] == 3


def test_second_call_same_values_no_write(conn):
    first = migrate.cutover_ids(conn)
    before = conn.total_changes
    again = migrate.cutover_ids(conn)
    assert again["new"] is False and conn.total_changes == before
    assert {k: again[k] for k in ("at", "first_ids", "personal_next")} == \
           {k: first[k] for k in ("at", "first_ids", "personal_next")}
    assert migrate.cutover_show(conn)["first_ids"] == first["first_ids"]


def test_ceiling_refuses_and_writes_nothing(conn):
    for i in range(3):
        tracker.create(conn, f"이슈 {i}", size="S")
    with pytest.raises(migrate.CutoverRefused, match="issue"):
        migrate.cutover_ids(conn, {"issue": (20_001, 2)})
    assert migrate.cutover_show(conn) is None and _seq(conn, "issue") == 3
    assert not conn.in_transaction


def test_refuses_on_joined_console(conn):
    team_fixture.joined(conn)
    with pytest.raises(migrate.CutoverRefused, match="합류"):
        migrate.cutover_ids(conn)
    assert migrate.cutover_show(conn) is None


def test_refuses_inside_caller_transaction(conn):
    conn.execute("BEGIN")
    with pytest.raises(RuntimeError):
        migrate.cutover_ids(conn)
    conn.rollback()
    assert migrate.cutover_show(conn) is None


def _cutover_in_thread(out):
    c = tracker.connect()
    try:
        out.update(migrate.cutover_ids(c))
    finally:
        c.close()


def test_writer_holding_lock_lands_in_M(conn):
    other = tracker.connect()
    other.execute("BEGIN IMMEDIATE")
    other.execute("INSERT INTO issue(title, created, updated) VALUES('끼어든', ?, ?)", (TS, TS))
    mid = other.execute("SELECT MAX(id) FROM issue").fetchone()[0]
    got = {}
    t = threading.Thread(target=_cutover_in_thread, args=(got,))
    t.start()
    time.sleep(0.3)
    other.commit()
    other.close()
    t.join(30)
    assert got["first_ids"]["issue"] == mid + 1


def test_writer_during_cutover_gets_personal_number(conn, monkeypatch):
    tracker.create(conn, "앞", size="S")
    entered, real, res = threading.Event(), tracker.bump_next_id, {}

    def slow(c, table, n, **kw):
        if not entered.is_set():
            entered.set()
            time.sleep(0.3)
        return real(c, table, n, **kw)
    monkeypatch.setattr(tracker, "bump_next_id", slow)

    def writer():
        entered.wait(10)
        c = tracker.connect()
        try:
            res["id"] = tracker.create(c, "끼어든", size="S")
        finally:
            c.close()
    t = threading.Thread(target=writer)
    t.start()
    got = migrate.cutover_ids(conn)
    t.join(30)
    assert got["first_ids"]["issue"] == 2 and res["id"] >= teamrange.personal_first("issue")


def test_toml_reads_back(conn):
    got = migrate.cutover_ids(conn)
    text = migrate.first_ids_toml(got)
    assert tomllib.loads(text) == {"server": {"first_ids": got["first_ids"]}}
    assert text.splitlines()[0].startswith("# ")


@pytest.mark.parametrize("raw", ["{}", "not json", '{"at": "x", "first_ids": [1], "personal_next": {"issue": 20001}}',
                                 '{"at": "x", "first_ids": {"issue": "2"}, "personal_next": {"issue": 20001}}'])
def test_broken_record_refuses_and_writes_nothing(conn, raw):
    # 깨진 기록을 「없음」으로 읽고 다시 재면 이미 올린 seq 를 버려 서버 첫 번호가 내려갈 수 있다(판 E 리뷰 Minor 1·2)
    conn.execute("INSERT INTO setting(key, value, updated) VALUES(?, ?, ?)", (migrate.CUTOVER_KEY, raw, TS))
    conn.commit()
    before = conn.total_changes
    with pytest.raises(migrate.CutoverRefused):
        migrate.cutover_show(conn)
    with pytest.raises(migrate.CutoverRefused):
        migrate.cutover_ids(conn)
    assert conn.total_changes == before and not conn.in_transaction
    assert conn.execute("SELECT value FROM setting WHERE key=?", (migrate.CUTOVER_KEY,)).fetchone()[0] == raw
