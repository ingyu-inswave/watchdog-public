"""다시 챙길 날(이슈 #20147) — 칸 둘과 쓰기 함수.

날짜는 보관 칸 `archived_until` 을 그대로 쓰고 `wait_since`(기다린 첫날)·`wait_note`(기다리는 것)를 더한다. `wait_since` 가 차
있으면 다시 챙길 날, 비어 있으면 그냥 보관이다. 기다리는 것은 어떤 로그 줄에도 적지 않는다.
"""
import datetime

import tracker
from tests.helpers import new_issue


def _day(offset):
    return (datetime.date.fromisoformat(tracker.today_str()) + datetime.timedelta(days=offset)).isoformat()


def _force(conn, iid, until, since="", note=""):
    """검사를 건너뛰고 칸에 바로 박는다 — 지난 날짜로 걸린 행을 만들 다른 길이 없다."""
    conn.execute("UPDATE issue SET archived_until=?, wait_since=?, wait_note=? WHERE id=?", (until, since, note, iid))
    conn.commit()


def _three(conn, iid):
    r = tracker.get(conn, iid)
    return (r["archived_until"], r["wait_since"], r["wait_note"])


def _texts(conn, iid):
    return [x["text"] for x in tracker.logs(conn, iid)]


def test_columns_exist_and_default_blank(conn):
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(issue)")}
    assert {"wait_since", "wait_note"} <= cols
    iid = new_issue(conn, "이슈")
    r = tracker.get(conn, iid)
    assert (r["wait_since"], r["wait_note"]) == ("", "")
    view = {r["name"] for r in conn.execute("PRAGMA table_info(issue_task)")}
    assert {"wait_since", "wait_note"} <= view


def test_set_writes_three_and_logs_date_only(conn):
    iid = new_issue(conn, "이슈")
    until, today = _day(7), tracker.today_str()
    assert tracker.recheck_set(conn, iid, until, today, "제품 담당 확인") == ("", "", "")
    assert _three(conn, iid) == (until, today, "제품 담당 확인")
    assert _texts(conn, iid)[0] == f"다시 챙길 날 {until}"
    assert not any("제품 담당 확인" in t for t in _texts(conn, iid))
    # 날짜를 바꾸면 앞 값을 주고 로그 한 줄
    later = _day(14)
    assert tracker.recheck_set(conn, iid, later, today, "제품 담당 확인") == (until, today, "제품 담당 확인")
    assert _texts(conn, iid)[0] == f"다시 챙길 날 {later}"


def test_set_refuses_bad_input(conn):
    iid = new_issue(conn, "이슈")
    today = tracker.today_str()
    assert tracker.recheck_set(conn, 999999, _day(3), today, "") is None          # 없는 이슈
    assert tracker.recheck_set(conn, iid, "2026-13-01", today, "") is None         # 꼴이 아닌 날짜
    assert tracker.recheck_set(conn, iid, _day(3), "어제", "") is None              # 꼴이 아닌 첫날
    assert tracker.recheck_set(conn, iid, _day(3), _day(1), "") is None             # 첫날이 앞날
    assert tracker.recheck_set(conn, iid, _day(-1), today, "") is None              # 지난 날
    assert _three(conn, iid) == (None, "", "")
    done = new_issue(conn, "닫힘")
    tracker.update(conn, done, state="done")
    assert tracker.recheck_set(conn, done, _day(3), today, "") is None             # 닫힌 이슈


def test_note_or_since_only_edit_leaves_no_log(conn):
    iid = new_issue(conn, "이슈")
    until, today = _day(7), tracker.today_str()
    tracker.recheck_set(conn, iid, until, today, "처음")
    n = len(_texts(conn, iid))
    assert tracker.recheck_set(conn, iid, until, _day(-3), "고친 글") == (until, today, "처음")
    assert _three(conn, iid) == (until, _day(-3), "고친 글")
    assert len(_texts(conn, iid)) == n


def test_due_today_is_back_and_today_cannot_be_picked(conn):
    iid = new_issue(conn, "이슈")
    today = tracker.today_str()
    assert tracker.recheck_set(conn, iid, today, today, "") is None                # 처음 넣을 때 오늘은 못 고른다
    assert _three(conn, iid) == (None, "", "")
    # 이미 걸린 지난 날짜는 그대로 두고 글만 고칠 수 있다(규칙 카)
    _force(conn, iid, _day(-2), _day(-10), "앞 글")
    assert tracker.recheck_set(conn, iid, _day(-2), _day(-10), "새 글") == (_day(-2), _day(-10), "앞 글")
    assert _three(conn, iid) == (_day(-2), _day(-10), "새 글")
    # 그 지난 날짜를 다른 지난 날로 바꾸는 것은 거절
    assert tracker.recheck_set(conn, iid, _day(-1), _day(-10), "새 글") is None
    # 당일 행은 이미 돌아왔다 — 목록에 선다
    back = new_issue(conn, "당일")
    _force(conn, back, today, _day(-5), "")
    assert back in {r["id"] for r in tracker.list_issues(conn)}


def test_clear_needs_recheck_and_empties_three(conn):
    plain = new_issue(conn, "그냥 보관")
    assert tracker.archive(conn, plain, _day(5))
    assert tracker.recheck_clear(conn, plain) is None
    assert tracker.get(conn, plain)["archived_until"] == _day(5)
    iid = new_issue(conn, "이슈")
    tracker.recheck_set(conn, iid, _day(5), tracker.today_str(), "글")
    assert tracker.recheck_clear(conn, iid) == (_day(5), tracker.today_str(), "글")
    assert _three(conn, iid) == (None, "", "")
    assert _texts(conn, iid)[0] == "다시 챙길 날 지움"


def test_restore_accepts_past_dates(conn):
    iid = new_issue(conn, "이슈")
    assert tracker.recheck_restore(conn, iid, _day(-4), _day(-20), "회신")
    assert _three(conn, iid) == (_day(-4), _day(-20), "회신")
    assert _texts(conn, iid)[0] == "다시 챙길 날 되돌림"
    other = new_issue(conn, "로그 없이")
    n = len(_texts(conn, other))
    assert tracker.recheck_restore(conn, other, _day(3), tracker.today_str(), "", log=False)
    assert len(_texts(conn, other)) == n
    assert not tracker.recheck_restore(conn, other, "엉뚱", tracker.today_str(), "")


def test_edit_does_not_clear_a_returned_recheck(conn):
    iid = new_issue(conn, "이슈")
    _force(conn, iid, _day(-3), _day(-10), "회신")
    tracker.update(conn, iid, title="고친 제목")
    assert _three(conn, iid) == (_day(-3), _day(-10), "회신")
    plain = new_issue(conn, "그냥 보관")
    _force(conn, plain, _day(-3))
    tracker.update(conn, plain, title="고친 제목")
    assert tracker.get(conn, plain)["archived_until"] is None


def test_archive_and_unarchive_refuse_recheck_rows(conn):
    iid = new_issue(conn, "이슈")
    tracker.recheck_set(conn, iid, _day(5), tracker.today_str(), "글")
    assert tracker.archive(conn, iid, _day(9)) is False
    assert tracker.unarchive(conn, iid) is False
    assert _three(conn, iid) == (_day(5), tracker.today_str(), "글")


def test_due_ids(conn):
    past, today_, future, plain, done = (new_issue(conn, t) for t in ("지남", "오늘", "앞날", "그냥", "닫힘"))
    _force(conn, past, _day(-3), _day(-9))
    _force(conn, today_, tracker.today_str(), _day(-9))
    _force(conn, future, _day(3), _day(-9))
    _force(conn, plain, _day(-3))
    _force(conn, done, _day(-3), _day(-9))
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (done,))
    conn.commit()
    assert tracker.recheck_due_ids(conn, tracker.today_str()) == {past, today_}
