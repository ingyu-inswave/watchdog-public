"""#20134 판 2 Task 3 — 옛 행 `from_id` 채우기 명령(`workspan.py backfill`).

만들 때 규칙(`tracker._resolve_from`)이 없던 때의 행을 같은 규칙으로 한 번 채운다. 세션 집합은 모든 origin,
출처는 `dispose` 이거나 `cli`·`issue-new`, 부모 칸이 있는 행·허브·조각·처음 쪽이 더 늦게 생긴 행은 뺀다."""
import datetime

import pytest

import tracker
import workspan


def _old_row(conn, bg8, title="이어", kind=("cli", "issue-new"), **kw):
    """만들 때 칸이 채워지지 않던 옛 행 — 만든 뒤 `from_id` 를 비운다."""
    tracker.set_src(kind[0], kind[1], bg8)
    try:
        iid = tracker.create(conn, title, size="S", **kw)
    finally:
        tracker.clear_src()
    conn.execute("UPDATE issue SET from_id=NULL WHERE id=?", (iid,))
    conn.commit()
    return iid


def _origin(conn, bg_id="abcd1234-xxxx", title="처음", **kw):
    a = tracker.create(conn, title, size="S", **kw)
    tracker.add_session(conn, a, "t", bg_id=bg_id)
    # 같은 초에 만들면 「더 앞선」 쪽이 없다 — 처음 쪽은 하루 앞서 만든 것으로 한다
    early = (datetime.datetime.now() - datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE issue SET created=? WHERE id=?", (early, a))
    conn.commit()
    return a


def _from(conn, iid):
    return conn.execute("SELECT from_id FROM issue WHERE id=?", (iid,)).fetchone()[0]


def test_backfill_links_cli_issue_new(conn):
    a = _origin(conn)
    b = _old_row(conn, "abcd1234")
    d = _old_row(conn, "abcd1234", title="처리", kind=("dispose", "등록만"))
    assert workspan.backfill_plan(conn) == [(b, a), (d, a)]
    assert workspan.backfill(conn, apply=True) == 2
    assert _from(conn, b) == a and _from(conn, d) == a


def test_backfill_prefers_launch_when_several_sessions_share_id8(conn):
    a = _origin(conn)
    c = tracker.create(conn, "붙인 쪽", size="S")
    tracker.attach_session(conn, c, "abcd1234-xxxx", {})
    b = _old_row(conn, "abcd1234")
    assert workspan.backfill_plan(conn) == [(b, a)]


def test_backfill_links_when_only_session_is_attach(conn):
    """세션 집합은 모든 origin 이다(20134.7 답 5) — 붙이기(attach)로만 이어진 처음 쪽도 잇는다."""
    a = tracker.create(conn, "붙인 처음", size="S")
    tracker.attach_session(conn, a, "abcd1234-xxxx", {})
    assert conn.execute("SELECT origin FROM issue_session WHERE issue_id=?", (a,)).fetchone()[0] != "launch"
    early = (datetime.datetime.now() - datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE issue SET created=? WHERE id=?", (early, a))
    conn.commit()
    b = _old_row(conn, "abcd1234")
    assert workspan.backfill_plan(conn) == [(b, a)]


def test_backfill_ambiguous_session_stays_empty(conn):
    _origin(conn)
    _origin(conn, title="처음 2")
    _old_row(conn, "abcd1234")
    assert workspan.backfill_plan(conn) == []


def test_backfill_skips_origin_created_later(conn):
    a = _origin(conn)
    b = _old_row(conn, "abcd1234")
    later = (datetime.datetime.now() + datetime.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE issue SET created=? WHERE id=?", (later, a))
    conn.commit()
    assert workspan.backfill_plan(conn) == []
    assert _from(conn, b) is None


def test_backfill_skips_parent_and_hub(conn):
    a = _origin(conn)
    p = tracker.create(conn, "부모", size="S")
    _old_row(conn, "abcd1234", title="후속", parent_id=p)
    hub = _origin(conn, bg_id="ffff0000-yyyy", title="허브", tags="기술지원")
    _old_row(conn, "ffff0000", title="허브에서")
    idea = tracker.create(conn, "조각", size="S", kind="idea")
    tracker.add_session(conn, idea, "t", bg_id="eeee1111-zzzz")
    _old_row(conn, "eeee1111", title="조각에서")
    assert hub and a
    assert workspan.backfill_plan(conn) == []


def test_backfill_ignores_other_sources(conn):
    _origin(conn)
    _old_row(conn, "abcd1234", kind=("web", "폼"))
    assert workspan.backfill_plan(conn) == []


def test_backfill_is_idempotent(conn):
    _origin(conn)
    _old_row(conn, "abcd1234")
    assert workspan.backfill(conn, apply=True) == 1
    assert workspan.backfill(conn, apply=True) == 0


def test_backfill_dry_run_writes_nothing(conn):
    _origin(conn)
    b = _old_row(conn, "abcd1234")
    assert workspan.backfill(conn) == 1
    assert _from(conn, b) is None


def test_backfill_keeps_existing_from_id(conn):
    a = _origin(conn)
    other = tracker.create(conn, "다른 처음", size="S")
    b = _old_row(conn, "abcd1234")
    conn.execute("UPDATE issue SET from_id=? WHERE id=?", (other, b))
    conn.commit()
    assert workspan.backfill_plan(conn) == []
    assert workspan.backfill(conn, apply=True) == 0
    assert _from(conn, b) == other and a


def test_cli_dry_run_and_apply(conn, capsys):
    _origin(conn)
    b = _old_row(conn, "abcd1234")
    assert workspan.main(["backfill"], conn=conn) == 0
    out = capsys.readouterr().out
    assert "1" in out and "UPDATE issue SET from_id=NULL WHERE from_id IS NOT NULL" in out
    assert _from(conn, b) is None
    assert workspan.main(["backfill", "--apply"], conn=conn) == 0
    assert _from(conn, b) is not None


def test_backfill_points_at_new_number_after_promote(conn):
    """올려 봉한 처음 쪽은 새 번호로 잇는다. 앞섬 비교는 바꾸기 전 옛 행의 created 로 한다 — 새 행의 created 는 올린
    시각이라 올리기 전에 만든 이슈가 빠지면 안 된다."""
    import migrate
    a = _origin(conn)                                     # created = 하루 전
    b = _old_row(conn, "abcd1234", title="올리기 전에 만든 이어")
    n = tracker.create(conn, "올린 새 번호", size="S")      # 새 행 created = 지금(b 보다 뒤)
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES('seal', ?, ?, '2000-01-01T00:00:00')", (a, n))
    tracker.add_session(conn, n, "t", bg_id="abcd1234-xxxx")
    conn.execute("UPDATE issue_session SET origin='promote' WHERE issue_id=?", (n,))
    soon = (datetime.datetime.now() + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE issue SET created=? WHERE id=?", (soon, n))
    conn.commit()
    c = _old_row(conn, "abcd1234", title="올린 뒤에 만든 이어")
    assert workspan.backfill_plan(conn) == [(b, n), (c, n)]


def test_backfill_apply_returns_rows_written(conn):
    _origin(conn)
    _old_row(conn, "abcd1234")
    assert workspan.backfill(conn) == 1                   # 안 쓰면 계획 수
    assert workspan.backfill(conn, apply=True) == 1       # 쓰면 실제로 바뀐 행 수
    assert workspan.backfill(conn, apply=True) == 0
