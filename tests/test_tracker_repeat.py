"""매주 하는 일의 반복 줄 `issue_repeat`(이슈 #20152 판 3, 계획이 정한 것 1~3).

작업 하나는 이슈 하나(유일 색인), 닫아도 줄은 남고 다시 열면 기한을 오늘부터 센다, 지우면 줄도 지운다.
기준일은 `tracker.today_str` 를 바꿔 정한다(금요일 2026-12-11)."""
import sqlite3

import pytest

import tracker
from helpers import new_issue

TODAY = "2026-12-11"      # 금요일 — 넣은 기준일


@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr(tracker, "today_str", lambda: TODAY)
    return TODAY


def test_put_get_drop(conn):
    iid = new_issue(conn, "주간보고 초안")
    assert tracker.repeat_get(conn, iid) is None
    tracker.repeat_put(conn, iid, days="목", job="repo.wd.weekly")
    row = tracker.repeat_get(conn, iid)
    assert (row["days"], row["job"], row["done"], row["draft_due"], row["draft_at"]) == \
        ("목", "repo.wd.weekly", "", "", "")
    assert row["updated"]
    # 준 칸만 고친다 — days 를 안 줘도 된다
    tracker.repeat_put(conn, iid, done="2026-12-10")
    row = tracker.repeat_get(conn, iid)
    assert (row["days"], row["job"], row["done"]) == ("목", "repo.wd.weekly", "2026-12-10")
    tracker.repeat_put(conn, iid, days="월목", job="")
    row = tracker.repeat_get(conn, iid)
    assert (row["days"], row["job"], row["done"]) == ("월목", "", "2026-12-10")
    tracker.repeat_mark_draft(conn, iid, "2026-12-17", "2026-12-16T08:30:00")
    row = tracker.repeat_get(conn, iid)
    assert (row["draft_due"], row["draft_at"]) == ("2026-12-17", "2026-12-16T08:30:00")
    # 요일 꼴이 틀리면 거절, 새 줄은 요일이 있어야 한다
    with pytest.raises(ValueError):
        tracker.repeat_put(conn, iid, days="목월")
    other = new_issue(conn, "월간 정리")
    with pytest.raises(ValueError):
        tracker.repeat_put(conn, other, job="repo.wd.monthly")
    assert tracker.repeat_get(conn, other) is None
    assert tracker.repeat_map(conn, [iid, other]) == {iid: tracker.repeat_get(conn, iid)}
    assert tracker.repeat_map(conn, []) == {}
    tracker.repeat_drop(conn, iid)
    assert tracker.repeat_get(conn, iid) is None


def test_one_job_one_issue(conn):
    a = new_issue(conn, "주간보고 초안")
    b = new_issue(conn, "월간 정리")
    tracker.repeat_put(conn, a, days="목", job="repo.wd.weekly")
    with pytest.raises(sqlite3.IntegrityError):
        tracker.repeat_put(conn, b, days="월", job="repo.wd.weekly")
    conn.rollback()
    # 빈 키는 여럿이어도 된다
    tracker.repeat_put(conn, b, days="월")
    c = new_issue(conn, "세 번째")
    tracker.repeat_put(conn, c, days="화", job="")
    assert tracker.repeat_by_job(conn, "repo.wd.weekly")["issue_id"] == a
    assert tracker.repeat_by_job(conn, "repo.wd.none") is None


def test_take_job_from_closed_and_refuse_open(conn):
    a = new_issue(conn, "주간보고 초안")
    b = new_issue(conn, "월간 정리")
    tracker.repeat_put(conn, a, days="목", job="repo.wd.weekly")
    tracker.repeat_put(conn, b, days="월")
    before = (tracker.repeat_get(conn, a), tracker.repeat_get(conn, b))
    assert tracker.repeat_take_job(conn, b, "repo.wd.weekly") == a
    assert (tracker.repeat_get(conn, a), tracker.repeat_get(conn, b)) == before
    assert tracker.update(conn, a, state="done")
    assert tracker.repeat_take_job(conn, b, "repo.wd.weekly") is None
    assert tracker.repeat_get(conn, a)["job"] == ""
    assert tracker.repeat_get(conn, b)["job"] == "repo.wd.weekly"
    assert tracker.repeat_by_job(conn, "repo.wd.weekly")["issue_id"] == b
    # 제가 쥔 키를 다시 잡는 것은 그대로 된다
    assert tracker.repeat_take_job(conn, b, "repo.wd.weekly") is None


def test_reopen_moves_due_from_today(conn, today):
    iid = new_issue(conn, "주간보고 초안", due="2026-12-03")
    tracker.repeat_put(conn, iid, days="목")
    assert tracker.update(conn, iid, state="done")
    assert tracker.update(conn, iid, state="open")
    assert tracker.get(conn, iid)["due"] == "2026-12-17"      # 금요일 다음 첫 목요일
    # 같은 호출이 기한도 보내면 사람 값이 이긴다
    assert tracker.update(conn, iid, state="done")
    assert tracker.update(conn, iid, state="open", due="2026-12-24")
    assert tracker.get(conn, iid)["due"] == "2026-12-24"
    # 반복 없는 이슈는 기한 그대로
    plain = new_issue(conn, "월간 정리", due="2026-12-03")
    assert tracker.update(conn, plain, state="done")
    assert tracker.update(conn, plain, state="open")
    assert tracker.get(conn, plain)["due"] == "2026-12-03"


def test_reopen_today_is_the_day(conn, monkeypatch):
    monkeypatch.setattr(tracker, "today_str", lambda: "2026-12-10")   # 목요일 — 오늘이 그 요일이면 오늘
    iid = new_issue(conn, "주간보고 초안", due="2026-12-03")
    tracker.repeat_put(conn, iid, days="목")
    assert tracker.update(conn, iid, state="done")
    assert tracker.update(conn, iid, state="doing")
    assert tracker.get(conn, iid)["due"] == "2026-12-10"


def test_close_keeps_repeat_row(conn, today):
    iid = new_issue(conn, "주간보고 초안", due="2026-12-17")
    tracker.repeat_put(conn, iid, days="목", job="repo.wd.weekly", done="2026-12-10")
    row = tracker.repeat_get(conn, iid)
    assert tracker.update(conn, iid, state="done")
    assert tracker.repeat_get(conn, iid) == row
    assert tracker.get(conn, iid)["due"] == "2026-12-17"


def test_delete_drops_repeat(conn):
    iid = new_issue(conn, "주간보고 초안")
    tracker.repeat_put(conn, iid, days="목", job="repo.wd.weekly")
    assert tracker.delete(conn, iid)
    assert tracker.repeat_get(conn, iid) is None
    assert tracker.repeat_by_job(conn, "repo.wd.weekly") is None


def test_old_db_gets_table(conn):
    conn.execute("DROP TABLE issue_repeat")
    conn.commit()
    conn.close()
    c = tracker.connect()
    try:
        names = {r["name"] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE name IN ('issue_repeat','idx_repeat_job')")}
        assert names == {"issue_repeat", "idx_repeat_job"}
    finally:
        c.close()
