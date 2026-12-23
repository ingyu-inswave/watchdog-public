"""앱 받는 링크 장부(`server/applink_srv.py`, 이슈 #20594 판 5) — 열쇠는 해시만, 7일, 한 사람 10개, 끄기와 사람의 처지."""
import re
import time

import pytest

from server import applink_srv, db, people_srv, schema


@pytest.fixture
def conn():
    c = db.connect()
    db.init(c)
    yield c
    c.close()


@pytest.fixture
def who(conn):
    return {n: people_srv.add(conn, n)["id"] for n in ("alice", "bob")}


def stamp(days):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + days * 86400))


def rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM app_link ORDER BY id")]


def write(conn, sql, *args):
    with db.tx(conn):
        conn.execute(sql, args)


def test_schema_has_the_table():
    assert "app_link" in schema.TABLES and "CREATE TABLE IF NOT EXISTS app_link (" in schema.SCHEMA


def test_create_keeps_only_the_hash(conn, who):
    lid, key = applink_srv.create(conn, who["alice"], "  외주   김  ")
    assert re.fullmatch(r"wdl_[A-Za-z0-9_-]{32}", key)
    row, = rows(conn)
    assert (row["id"], row["user_id"], row["label"], row["off_at"], row["last_at"], row["n"]) == (lid, who["alice"], "외주 김", "", "", 0)
    assert key not in str(row) and key[4:] not in str(row) and len(row["hash"]) == 64
    assert stamp(6.99) < row["expires"] <= stamp(7.01)
    got = applink_srv.lookup(conn, key)
    assert (got["id"], got["user_id"], got["label"], got["login"], got["name"]) == (lid, who["alice"], "외주 김", "alice", "alice")
    assert "hash" not in got
    assert conn.execute("SELECT COUNT(*) FROM team_change WHERE entity LIKE '%link%'").fetchone()[0] == 0


@pytest.mark.parametrize("key", [None, 5, "", "wdl_", "wdl_" + "a" * 31, "wdl_" + "a" * 33, "wdn_" + "a" * 32,
                                 "wdl_" + "가" * 32, "wdl_" + "\ud800" * 32, "wdl_" + "a" * 32 + "\n", "wdl_" + "a" * 32])
def test_lookup_of_malformed_or_unknown_is_none(conn, who, key):
    applink_srv.create(conn, who["alice"])
    assert applink_srv.lookup(conn, key) is None


def test_label_limits(conn, who):
    for bad in ("가" * 41, "a\udc80"):
        with pytest.raises(ValueError):
            applink_srv.create(conn, who["alice"], bad)
    applink_srv.create(conn, who["alice"], "가" * 40)
    applink_srv.create(conn, who["alice"], None)
    assert [r["label"] for r in rows(conn)] == ["가" * 40, ""]


def test_expired_link_is_dead(conn, who):
    lid, key = applink_srv.create(conn, who["alice"])
    write(conn, "UPDATE app_link SET expires=? WHERE id=?", stamp(-0.001), lid)
    assert applink_srv.lookup(conn, key) is None and applink_srv.live_links(conn, who["alice"]) == []


def test_only_the_owner_turns_it_off(conn, who):
    lid, key = applink_srv.create(conn, who["alice"])
    assert applink_srv.off(conn, who["bob"], lid) is False and applink_srv.lookup(conn, key)
    assert applink_srv.off(conn, who["alice"], 999) is False
    assert applink_srv.off(conn, who["alice"], lid) is True and applink_srv.lookup(conn, key) is None
    assert applink_srv.off(conn, who["alice"], lid) is False


def test_live_links_are_mine_newest_first(conn, who):
    a, _ = applink_srv.create(conn, who["alice"], "하나")
    applink_srv.create(conn, who["bob"], "남의 것")
    b, _ = applink_srv.create(conn, who["alice"], "둘")
    dead, _ = applink_srv.create(conn, who["alice"], "끈 것")
    applink_srv.off(conn, who["alice"], dead)
    got = applink_srv.live_links(conn, who["alice"])
    assert [r["id"] for r in got] == [b, a] and set(got[0]) == {"id", "label", "created", "expires", "last_at", "n"}


def test_ten_live_links_then_an_error(conn, who):
    made = [applink_srv.create(conn, who["alice"]) for _ in range(10)]
    with pytest.raises(applink_srv.TooMany) as e:
        applink_srv.create(conn, who["alice"])
    assert "wdl_" not in str(e.value)
    assert all(applink_srv.lookup(conn, k) for _i, k in made)          # 옛것을 말없이 끄지 않는다
    applink_srv.create(conn, who["bob"])                               # 사람마다 따로 센다
    applink_srv.off(conn, who["alice"], made[0][0])
    applink_srv.create(conn, who["alice"])
    write(conn, "UPDATE app_link SET expires=? WHERE id=?", stamp(-1), made[1][0])
    applink_srv.create(conn, who["alice"])                             # 기한이 지난 것은 자리를 안 차지한다
    with pytest.raises(applink_srv.TooMany):
        applink_srv.create(conn, who["alice"])


def test_disabled_owner_kills_the_link_for_good(conn, who):
    _lid, key = applink_srv.create(conn, who["alice"])
    write(conn, "UPDATE user SET disabled=1 WHERE id=?", who["alice"])   # 조회가 사람 켜짐을 잰다
    assert applink_srv.lookup(conn, key) is None
    with pytest.raises(ValueError):
        applink_srv.create(conn, who["alice"])
    write(conn, "UPDATE user SET disabled=0 WHERE id=?", who["alice"])
    assert applink_srv.lookup(conn, key)
    people_srv.set_disabled(conn, who["alice"], True)
    people_srv.set_disabled(conn, who["alice"], False)
    assert applink_srv.lookup(conn, key) is None and rows(conn)[0]["off_at"]


def test_deleted_owner_takes_the_links_along(conn, who):
    _lid, key = applink_srv.create(conn, who["alice"])
    people_srv.delete(conn, who["alice"], me=who["bob"])
    assert rows(conn) == [] and applink_srv.lookup(conn, key) is None


def test_link_of_a_missing_user_row_is_dead(conn, who):
    lid, key = applink_srv.create(conn, who["alice"])
    write(conn, "UPDATE app_link SET user_id=999 WHERE id=?", lid)
    assert applink_srv.lookup(conn, key) is None


def test_long_dead_rows_are_cleaned_at_create(conn, who):
    ids = [applink_srv.create(conn, who["bob"])[0] for _ in range(5)]
    for lid, col, days in ((ids[0], "expires", -31), (ids[1], "expires", -29), (ids[2], "off_at", -31), (ids[3], "off_at", -29)):
        write(conn, f"UPDATE app_link SET {col}=? WHERE id=?", stamp(days), lid)
    new, _ = applink_srv.create(conn, who["alice"])
    assert [r["id"] for r in rows(conn)] == [ids[1], ids[3], ids[4], new]


def test_used_counts_and_never_raises_when_busy(conn, who, monkeypatch):
    lid, _ = applink_srv.create(conn, who["alice"])
    applink_srv.used(conn, lid)
    applink_srv.used(conn, lid)
    assert rows(conn)[0]["n"] == 2 and rows(conn)[0]["last_at"]
    other = db.connect()
    try:
        conn.execute("PRAGMA busy_timeout=0")
        with db.tx(other):
            applink_srv.used(conn, lid)
    finally:
        other.close()
    assert rows(conn)[0]["n"] == 2
