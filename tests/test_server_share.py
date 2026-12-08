"""미리보기 공유 표와 읽고 쓰는 자리(이슈 #20059 판 4 작업 1) — `server/share.py`.

사람 셋(alice 주인, bob, carol)은 `people_srv.add` 로, DB 는 루트 conftest 가 시험마다 돌린 임시 `tracker.DB_PATH` 다.
시각은 모두 시험이 `now` 로 넘기는 epoch 초라 시계에 기대지 않는다."""
import subprocess
import sys

import pytest

import tracker

from server import db, people_srv, schema, share

NOW = 1_800_000_000
DAY = 86400
KEY = "0123456789abcdef0123456789abcdef"
KEY2 = "fedcba9876543210fedcba9876543210"


@pytest.fixture
def conn():
    c = db.connect()
    db.init(c)
    yield c
    c.close()


@pytest.fixture
def who(conn):
    """alice(주인)·bob·carol 의 번호."""
    return {n: people_srv.add(conn, n)["id"] for n in ("alice", "bob", "carol")}


def _add(conn, owner, **kw):
    args = dict(key=KEY, path="", name="시안", kind="team", to_user=None, days=7, write=False, now=NOW)
    args.update(kw)
    return share.add(conn, owner, **args)


def _count(conn):
    return conn.execute("SELECT COUNT(*) FROM relay_share").fetchone()[0]


def _off(conn, user_id):
    conn.execute("UPDATE user SET disabled=1 WHERE id=?", (user_id,))
    conn.commit()


# ── 표 ────────────────────────────────────────────────────────────────

def test_table_is_in_schema(conn):
    assert "relay_share" in schema.TABLES
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(relay_share)")}
    assert cols == {"id", "owner_id", "show_key", "path", "name", "kind", "to_user", "link", "can_write",
                    "expires", "created", "last_opened"}


# ── add: 거절 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("key", ["", "ABCDEF0123456789abcdef0123456789", KEY[:-1], KEY + "0", "g" * 32, None, 5])
def test_add_rejects_bad_key(conn, who, key):
    with pytest.raises(share.Bad):
        _add(conn, who["alice"], key=key)
    assert _count(conn) == 0


@pytest.mark.parametrize("path", [
    "x" * 301, "a b", "a\tb", "a\nb", "한글", "café", "a\x00b", "..", "../x", "a/../../x", "a/%2e%2e/x", "a%2Fb",
    "a%5Cb", "a\\b", "./", "a/./b", 5, None,
])
def test_add_rejects_bad_path(conn, who, path):
    with pytest.raises(share.Bad):
        _add(conn, who["alice"], path=path)
    assert _count(conn) == 0


@pytest.mark.parametrize("path", ["", "a", "a/b.html", "dir/", "a/b?x=1", "x" * 300, "a%20b"])
def test_add_accepts_plain_path(conn, who, path):
    assert _add(conn, who["alice"], path=path)["path"] == path


def test_add_rejects_unknown_kind_and_days(conn, who):
    a = who["alice"]
    for kind in ("", "all", "TEAM", None):
        with pytest.raises(share.Bad):
            _add(conn, a, kind=kind)
    with pytest.raises(share.Bad):
        _add(conn, a, kind="link", days=30)          # 링크는 30일이 없다
    for days in (0, 2, 31, -1, "7", 7.0, True, None):
        with pytest.raises(share.Bad):
            _add(conn, a, kind="team", days=days)
    assert _count(conn) == 0
    for days in (1, 7, 30):
        _add(conn, a, kind="team", days=days, key=KEY if days == 1 else KEY2)
    _add(conn, a, kind="link", days=1)
    _add(conn, a, kind="link", days=7)


def test_link_cannot_write(conn, who):
    with pytest.raises(share.Bad):
        _add(conn, who["alice"], kind="link", days=1, write=True)
    assert _count(conn) == 0
    assert _add(conn, who["alice"], kind="team", write=True)["can_write"] == 1


def test_person_needs_a_live_other_recipient(conn, who):
    a, b = who["alice"], who["bob"]
    for to in (None, 0, 9999, a, "2", True):
        with pytest.raises(share.Bad):
            _add(conn, a, kind="person", to_user=to)
    _off(conn, b)
    with pytest.raises(share.Bad):
        _add(conn, a, kind="person", to_user=b)
    assert _count(conn) == 0
    conn.execute("UPDATE user SET disabled=0 WHERE id=?", (b,))
    conn.commit()
    assert _add(conn, a, kind="person", to_user=b)["to_user"] == b


def test_add_rejects_an_off_owner(conn, who):
    """세션을 확인한 뒤 꺼진 주인 — 행이 남으면 다시 켤 때 되살아난다."""
    a, b = who["alice"], who["bob"]
    kinds = (dict(kind="person", to_user=b), dict(kind="team"), dict(kind="link", days=1))
    _off(conn, a)
    for kw in kinds:
        with pytest.raises(share.Bad):
            _add(conn, a, **kw)
        with pytest.raises(share.Bad):
            _add(conn, 9999, **kw)                   # 그 사이 지워진 주인
    assert _count(conn) == 0
    conn.execute("UPDATE user SET disabled=0 WHERE id=?", (a,))
    conn.commit()
    for kw in kinds:
        _add(conn, a, **kw)
    assert _count(conn) == 3


def test_team_and_link_ignore_to_user(conn, who):
    assert _add(conn, who["alice"], kind="team", to_user=who["bob"])["to_user"] is None
    assert _add(conn, who["alice"], kind="link", days=1, to_user=who["bob"])["to_user"] is None


# ── add: 값 ───────────────────────────────────────────────────────────

def test_name_is_folded_and_cut(conn, who):
    a = who["alice"]
    assert _add(conn, a, name="  가   나\t다\n라 ")["name"] == "가 나 다 라"
    assert _add(conn, a, name="")["name"] == "이름 없음"
    assert _add(conn, a, name="  \n ")["name"] == "이름 없음"
    assert _add(conn, a, name=None)["name"] == "이름 없음"
    assert len(_add(conn, a, name="가" * 200)["name"]) == 80


def test_row_shape_and_expiry(conn, who):
    row = _add(conn, who["alice"], kind="team", days=7, path="a/b", write=True)
    assert row["owner_login"] == "alice" and row["owner_id"] == who["alice"]
    assert row["expires"] == NOW + 7 * DAY and row["created"] == NOW and row["last_opened"] == 0
    assert (row["show_key"], row["path"], row["can_write"], row["link"], row["replaced"]) == (KEY, "a/b", 1, None, [])


def test_link_value_is_random_hex(conn, who):
    a = _add(conn, who["alice"], kind="link", days=1)
    b = _add(conn, who["alice"], kind="link", days=1, key=KEY2)
    for r in (a, b):
        assert len(r["link"]) == 32 and set(r["link"]) <= set("0123456789abcdef")
    assert a["link"] != b["link"]


def test_add_replaces_same_target_and_reports_ids(conn, who):
    a, b, c = who["alice"], who["bob"], who["carol"]
    first = _add(conn, a, kind="person", to_user=b, days=1)
    other_person = _add(conn, a, kind="person", to_user=c)
    other_key = _add(conn, a, kind="person", to_user=b, key=KEY2)
    other_owner = _add(conn, b, kind="person", to_user=c)
    other_kind = _add(conn, a, kind="team")
    second = _add(conn, a, kind="person", to_user=b, days=30, write=True)
    assert second["replaced"] == [first["id"]] and second["id"] != first["id"]
    assert second["can_write"] == 1 and second["expires"] == NOW + 30 * DAY
    ids = {r[0] for r in conn.execute("SELECT id FROM relay_share")}
    assert ids == {other_person["id"], other_key["id"], other_owner["id"], other_kind["id"], second["id"]}


def test_add_replaces_team_and_link_rows_too(conn, who):
    a = who["alice"]
    t1 = _add(conn, a, kind="team")
    t2 = _add(conn, a, kind="team", write=True)
    assert t2["replaced"] == [t1["id"]]
    l1 = _add(conn, a, kind="link", days=1)
    l2 = _add(conn, a, kind="link", days=7)
    assert l2["replaced"] == [l1["id"]]
    assert share.by_link(l1["link"], NOW) is None and share.by_link(l2["link"], NOW)["id"] == l2["id"]


def test_add_sweeps_every_expired_row(conn, who):
    a, b = who["alice"], who["bob"]
    old1 = _add(conn, a, kind="team", days=1, now=NOW - 5 * DAY)
    old2 = _add(conn, b, kind="team", days=1, key=KEY2, now=NOW - 5 * DAY)
    edge = _add(conn, a, kind="person", to_user=b, days=1, now=NOW - DAY)         # expires == NOW → 죽었다
    live = _add(conn, a, kind="person", to_user=b, days=7, key=KEY2, now=NOW - DAY)
    got = _add(conn, a, kind="link", days=1)
    ids = {r[0] for r in conn.execute("SELECT id FROM relay_share")}
    assert ids == {live["id"], got["id"]} and not {old1["id"], old2["id"], edge["id"]} & ids


def test_bad_add_leaves_the_table_alone(conn, who):
    a = who["alice"]
    old = _add(conn, a, kind="team", days=1, now=NOW - 5 * DAY)
    with pytest.raises(share.Bad):
        _add(conn, a, kind="person", to_user=a)
    with pytest.raises(share.Bad):
        _add(conn, a, kind="person", to_user=9999)             # 받는 사람 검사는 트랜잭션 안 — 쓸어 낸 것도 되돌아간다
    assert [r[0] for r in conn.execute("SELECT id FROM relay_share")] == [old["id"]]


# ── for_viewer ────────────────────────────────────────────────────────

def test_for_viewer_person_only_for_that_person(conn, who):
    a, b, c = who["alice"], who["bob"], who["carol"]
    _add(conn, a, kind="person", to_user=b)
    assert share.for_viewer("alice", KEY, b, NOW)["to_user"] == b
    assert share.for_viewer("alice", KEY, c, NOW) is None
    assert share.for_viewer("alice", KEY, a, NOW) is None


def test_for_viewer_person_refuses_an_off_recipient(conn, who):
    a, b = who["alice"], who["bob"]
    row = _add(conn, a, kind="person", to_user=b)
    assert share.for_viewer("alice", KEY, b, NOW)["id"] == row["id"]
    _off(conn, b)
    assert share.for_viewer("alice", KEY, b, NOW) is None and _count(conn) == 1          # 행이 남아 있어도 못 연다


def test_for_viewer_team_for_any_live_person(conn, who):
    a, b, c = who["alice"], who["bob"], who["carol"]
    _add(conn, a, kind="team")
    assert share.for_viewer("alice", KEY, b, NOW) and share.for_viewer("alice", KEY, c, NOW)
    _off(conn, c)
    assert share.for_viewer("alice", KEY, c, NOW) is None          # 꺼진 사람은 팀 몫도 못 연다


def test_for_viewer_never_returns_a_link(conn, who):
    _add(conn, who["alice"], kind="link", days=1)
    assert share.for_viewer("alice", KEY, who["bob"], NOW) is None


def test_for_viewer_refuses_expired_off_owner_other_key(conn, who):
    a, b = who["alice"], who["bob"]
    _add(conn, a, kind="team", days=1)
    assert share.for_viewer("alice", KEY, b, NOW + DAY - 1)
    assert share.for_viewer("alice", KEY, b, NOW + DAY) is None
    assert share.for_viewer("alice", KEY, b, NOW + 9 * DAY) is None
    assert share.for_viewer("alice", KEY2, b, NOW) is None
    assert share.for_viewer("carol", KEY, b, NOW) is None
    assert share.for_viewer("nobody", KEY, b, NOW) is None
    _off(conn, a)
    assert share.for_viewer("alice", KEY, b, NOW) is None


def test_for_viewer_owner_login_ignores_case_and_row_carries_it(conn, who):
    _add(conn, who["alice"], kind="team")
    row = share.for_viewer("ALICE", KEY, who["bob"], NOW)
    assert row["owner_login"] == "alice"
    assert {"id", "owner_id", "show_key", "path", "name", "kind", "to_user", "link", "can_write", "expires",
            "created", "last_opened"} <= set(row)


def test_for_viewer_prefers_write_then_later_expiry(conn, who):
    a, b = who["alice"], who["bob"]
    ro_long = _add(conn, a, kind="team", days=30)
    ro_person = _add(conn, a, kind="person", to_user=b, days=7)
    assert share.for_viewer("alice", KEY, b, NOW)["id"] == ro_long["id"]               # 보기끼리는 늦게 끝나는 것
    rw = _add(conn, a, kind="person", to_user=b, days=1, write=True)
    assert rw["replaced"] == [ro_person["id"]]
    got = share.for_viewer("alice", KEY, b, NOW)
    assert got["id"] == rw["id"] and got["can_write"] == 1                              # 쓰기가 더 짧아도 쓰기 쪽


def test_for_viewer_fails_closed_on_junk_and_db_trouble(conn, who, monkeypatch):
    _add(conn, who["alice"], kind="team")
    for args in ((None, KEY, who["bob"]), ("alice", None, who["bob"]), ("alice", "x", who["bob"]),
                 ("alice", KEY, None), ("alice", KEY, True), ("alice", KEY, "2")):
        assert share.for_viewer(*args, NOW) is None
    monkeypatch.setattr(tracker, "DB_PATH", "/nonexistent-dir/none.db")
    assert share.for_viewer("alice", KEY, who["bob"], NOW) is None
    assert share.by_link("0" * 32, NOW) is None
    assert share.alive(1, NOW) is False
    share.touch(1, NOW)                                                                 # 던지지 않는다


# ── by_link ───────────────────────────────────────────────────────────

def test_by_link_only_live_link_rows(conn, who):
    a = who["alice"]
    ln = _add(conn, a, kind="link", days=1)
    _add(conn, a, kind="team", key=KEY2)
    row = share.by_link(ln["link"], NOW)
    assert row["id"] == ln["id"] and row["owner_login"] == "alice" and row["link"] == ln["link"]
    assert share.by_link(ln["link"], NOW + DAY) is None
    for junk in ("", None, "0" * 32, ln["link"].upper(), ln["link"][:-1], str(ln["id"]), 5):
        assert share.by_link(junk, NOW) is None
    _off(conn, a)
    assert share.by_link(ln["link"], NOW) is None


def test_by_link_refuses_a_non_link_row_even_with_a_link_value(conn, who):
    team = _add(conn, who["alice"], kind="team")
    conn.execute("UPDATE relay_share SET link=? WHERE id=?", ("a" * 32, team["id"]))
    conn.commit()
    assert share.by_link("a" * 32, NOW) is None


# ── alive ─────────────────────────────────────────────────────────────

def test_alive_matrix(conn, who):
    a, b = who["alice"], who["bob"]
    p = _add(conn, a, kind="person", to_user=b, days=1)
    t = _add(conn, a, kind="team", key=KEY2, days=1)
    ln = _add(conn, a, kind="link", days=1)
    assert all(share.alive(r["id"], NOW) for r in (p, t, ln))
    assert not any(share.alive(r["id"], NOW + DAY) for r in (p, t, ln))                # 기한
    assert not share.alive(9999, NOW) and not share.alive(None, NOW) and not share.alive(True, NOW)
    _off(conn, b)
    assert not share.alive(p["id"], NOW)                                               # 받는 사람 꺼짐
    assert share.alive(t["id"], NOW) and share.alive(ln["id"], NOW)                    # 팀·링크는 받는 사람이 없다
    _off(conn, a)
    assert not any(share.alive(r["id"], NOW) for r in (p, t, ln))                      # 주인 꺼짐


# ── list_for ──────────────────────────────────────────────────────────

def test_list_for_newest_first_with_recipient_and_mine_only(conn, who):
    a, b, c = who["alice"], who["bob"], who["carol"]
    r1 = _add(conn, a, kind="person", to_user=b, name="첫째")
    r2 = _add(conn, a, kind="team", key=KEY2, name="둘째")
    r3 = _add(conn, a, kind="link", days=1, name="셋째")
    _add(conn, c, kind="team")
    _add(conn, a, kind="team", days=1, key="1" * 32, now=NOW - 5 * DAY)               # 기한 지남 — 목록에 안 나온다
    got = share.list_for(conn, a, NOW)
    assert [r["id"] for r in got] == [r3["id"], r2["id"], r1["id"]]
    by = {r["id"]: r for r in got}
    assert (by[r1["id"]]["to_login"], by[r1["id"]]["to_name"]) == ("bob", "bob")
    assert by[r2["id"]]["to_login"] is None and by[r3["id"]]["link"] == r3["link"]
    assert by[r1["id"]]["owner_login"] == "alice"
    assert share.list_for(conn, b, NOW) == []


# ── remove ────────────────────────────────────────────────────────────

def test_remove_only_mine(conn, who):
    a, b = who["alice"], who["bob"]
    mine = _add(conn, a, kind="team")
    assert share.remove(conn, b, mine["id"]) is None and _count(conn) == 1
    assert share.remove(conn, a, 9999) is None
    gone = share.remove(conn, a, mine["id"])
    assert gone["id"] == mine["id"] and gone["show_key"] == KEY and _count(conn) == 0
    assert share.remove(conn, a, mine["id"]) is None


# ── drop_person ───────────────────────────────────────────────────────

def _fill(conn, who):
    a, b, c = who["alice"], who["bob"], who["carol"]
    rows = {
        "a_person": _add(conn, a, kind="person", to_user=b),
        "a_team": _add(conn, a, kind="team"),
        "a_link": _add(conn, a, kind="link", days=1),
        "b_to_c": _add(conn, b, kind="person", to_user=c),
        "c_to_b": _add(conn, c, kind="person", to_user=b),
        "c_team": _add(conn, c, kind="team"),
    }
    return {k: v["id"] for k, v in rows.items()}


def test_drop_person_alone_removes_owner_and_recipient_rows(conn, who):
    ids = _fill(conn, who)
    got = share.drop_person(conn, who["bob"])
    assert got == sorted([ids["a_person"], ids["b_to_c"], ids["c_to_b"]])
    left = {r[0] for r in conn.execute("SELECT id FROM relay_share")}
    assert left == {ids["a_team"], ids["a_link"], ids["c_team"]}        # 팀·링크는 주인일 때만 걸린다
    assert share.drop_person(conn, who["bob"]) == []
    assert share.drop_person(conn, who["alice"]) == sorted([ids["a_team"], ids["a_link"]])


def test_drop_person_inside_an_open_tx(conn, who):
    _fill(conn, who)
    with db.tx(conn):
        got = share.drop_person(conn, who["bob"])
        assert got and _count(conn) == 3
    assert _count(conn) == 3 and not conn.in_transaction
    # 바깥이 버리면 같이 되돌아간다
    ids = _fill(conn, who)
    with pytest.raises(RuntimeError):
        with db.tx(conn):
            share.drop_person(conn, who["alice"])
            raise RuntimeError("boom")
    assert {r[0] for r in conn.execute("SELECT id FROM relay_share")} == set(ids.values())


def test_add_and_remove_also_work_inside_an_open_tx(conn, who):
    with db.tx(conn):
        row = _add(conn, who["alice"], kind="team")
        assert share.remove(conn, who["alice"], row["id"])["id"] == row["id"]
    assert _count(conn) == 0


def test_people_delete_clears_share_rows_for_that_person(conn):
    a = people_srv.add(conn, "alice")["id"]
    admin = people_srv.add(conn, "admin1", admin=True)["id"]
    b = people_srv.add(conn, "bob")["id"]
    c = people_srv.add(conn, "carol")["id"]
    x = _add(conn, b, kind="team")
    y = _add(conn, b, kind="link", days=1, key=KEY2)
    z = _add(conn, a, kind="person", to_user=b)
    keep = _add(conn, a, kind="person", to_user=c)
    people_srv.delete(conn, b, me=admin)
    assert {r[0] for r in conn.execute("SELECT id FROM relay_share")} == {keep["id"]}
    for dead in (x, y, z):
        assert not conn.execute("SELECT 1 FROM relay_share WHERE id=?", (dead["id"],)).fetchone()
    assert conn.execute("SELECT COUNT(*) FROM relay_share WHERE owner_id=? OR to_user=?", (b, b)).fetchone()[0] == 0


def test_people_delete_rolls_back_shares_when_it_refuses(conn):
    admin = people_srv.add(conn, "admin1", admin=True)["id"]
    b = people_srv.add(conn, "bob")["id"]
    _add(conn, b, kind="team")
    with pytest.raises(people_srv.SelfError):
        people_srv.delete(conn, admin, me=admin)
    assert _count(conn) == 1


# ── touch ─────────────────────────────────────────────────────────────

def _last(conn, sid):
    return conn.execute("SELECT last_opened FROM relay_share WHERE id=?", (sid,)).fetchone()[0]


def test_touch_writes_at_most_once_a_minute(conn, who):
    row = _add(conn, who["alice"], kind="team")
    sid = row["id"]
    share.touch(sid, NOW + 10)
    assert _last(conn, sid) == NOW + 10
    share.touch(sid, NOW + 69)                      # 59초 뒤 — 쓰지 않는다
    assert _last(conn, sid) == NOW + 10
    share.touch(sid, NOW + 70)                      # 60초 뒤 — 쓴다
    assert _last(conn, sid) == NOW + 70
    share.touch(9999, NOW + 500)                    # 없는 번호 — 조용히
    share.touch(None, NOW)
    assert _count(conn) == 1


# ── 고리 ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("first", ["share", "relay", "webauth", "people_srv", "conntoken"])
def test_each_module_imports_first_in_a_fresh_python(first):
    code = f"import server.{first}; import server.share, server.people_srv, server.relay; print('ok')"
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                       cwd=str(__import__("pathlib").Path(__file__).resolve().parent.parent))
    assert p.returncode == 0 and p.stdout.strip() == "ok", p.stderr
