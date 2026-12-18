"""만든 순 일괄 조회(이슈 #2344 판 2, 판단 8·10·13·32, r1 점검 문항 10·12·13) — `tracker.made_rows`.

- 상태 다섯: 진행 `doing`, 보류 `hold`, 끝남 `done`, 대기 = `open` 이고 보관 아님, 보관 = `open` 이고 `archived_until > 오늘`.
  「전체」는 보관까지 든다. 오늘은 파이썬에서 받는다(`archive_visible` 과 같은 경계 — 그날 당일은 돌아온 것).
- 거르기 `q`(번호 앞자리·제목 낱말), `report`, `from`(내림이면 그날과 그 앞, 오름이면 그날과 그 뒤), 차례, `offset`·남은 수.
- 날짜별 건수는 거른 결과 전체, 칩 수는 `q`·`from` 만 건 같은 거르기다.
"""
import pytest

from helpers import new_issue

import tracker

TODAY = "2026-12-04"


@pytest.fixture
def db():
    """번호 1~8. 만든 날은 번호 차례로 12-01, 12-01, 12-02, 12-03, 12-03, 12-03, 12-04, 12-04."""
    conn = tracker.connect()
    days = ["2026-12-01", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-03", "2026-12-03", "2026-12-04", "2026-12-04"]
    titles = ["대화 면 고치기", "머지 큐 손보기", "대화 기록 정리", "리포트 열람", "보관 하나", "보관 경계",
              "진행 중 일", "보류 일"]
    ids = []
    for d, t in zip(days, titles):
        iid = new_issue(conn, t)
        conn.execute("UPDATE issue SET created=? WHERE id=?", (d + "T09:00:00", iid))
        ids.append(iid)
    a = dict(zip(range(1, 9), ids))
    conn.execute("UPDATE issue SET state='done', done_at=?, end_kind='인계' WHERE id=?", ("2026-12-02T10:00:00", a[1]))
    conn.execute("UPDATE issue SET state='done', done_at=?, end_kind='완료' WHERE id=?", ("2026-12-03T10:00:00", a[4]))
    conn.execute("UPDATE issue SET archived_until='2026-12-20' WHERE id=?", (a[5],))      # 보관
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?", (TODAY, a[6]))          # 오늘 돌아옴 = 대기
    conn.execute("UPDATE issue SET state='doing', started_at=? WHERE id=?", ("2026-12-04T09:28:00", a[7]))
    conn.execute("UPDATE issue SET state='hold', parent_id=? WHERE id=?", (a[3], a[8]))
    for iid, n in ((a[1], 1), (a[4], 2)):
        for k in range(n):
            conn.execute("INSERT INTO issue_report(issue_id, title, created) VALUES (?,?,?)",
                         (iid, f"리포트 {k}", "2026-12-04T09:00:00"))
    idea = tracker.create(conn, "조각 대화", kind="idea")                               # 조각은 만든 순에 안 든다
    conn.commit()
    yield conn, a, idea
    conn.close()


def _ids(got):
    return [r["id"] for r in got["rows"]]


def test_all_is_newest_first_and_includes_archived_but_not_fragments(db):
    conn, a, idea = db
    got = tracker.made_rows(conn, today=TODAY)
    assert _ids(got) == [a[i] for i in range(8, 0, -1)]
    assert idea not in _ids(got)
    assert got["total"] == 8 and got["remaining"] == 0
    st = {r["id"]: r["st"] for r in got["rows"]}
    assert st[a[5]] == "arch" and st[a[6]] == "open" and st[a[7]] == "doing" and st[a[8]] == "hold" and st[a[1]] == "done"


def test_row_fields(db):
    conn, a, _ = db
    r = {x["id"]: x for x in tracker.made_rows(conn, today=TODAY)["rows"]}
    assert r[a[1]]["reports"] == 1 and r[a[4]]["reports"] == 2 and r[a[2]]["reports"] == 0
    assert r[a[1]]["done_at"] == "2026-12-02T10:00:00" and r[a[1]]["end_kind"] == "인계"
    assert r[a[8]]["parent_id"] == a[3] and r[a[7]]["started_at"] == "2026-12-04T09:28:00"
    assert r[a[1]]["created"].startswith("2026-12-01") and r[a[5]]["archived_until"] == "2026-12-20"
    assert r[a[1]]["state"] == "done" and r[a[1]]["title"] == "대화 면 고치기"


@pytest.mark.parametrize("state,archived,want", [
    ("doing", False, [7]), ("hold", False, [8]), ("done", False, [4, 1]),
    ("open", False, [6, 3, 2]),                      # 보관 아님 — 6 은 오늘 돌아온 것(경계 당일)
    (None, True, [5]), ("done", True, [5]),          # 보관이 이긴다
    ("nope", False, [8, 7, 6, 5, 4, 3, 2, 1]),       # 모르는 상태는 전체
])
def test_state_filters(db, state, archived, want):
    conn, a, _ = db
    got = tracker.made_rows(conn, state=state, archived=archived, today=TODAY)
    assert _ids(got) == [a[i] for i in want] and got["total"] == len(want)


def test_archive_boundary_moves_with_today(db):
    conn, a, _ = db
    # 보관 기한 12-20 — 그날 당일은 대기로 돌아온다, 전날까지는 보관
    assert a[5] in _ids(tracker.made_rows(conn, archived=True, today="2026-12-19"))
    assert a[5] not in _ids(tracker.made_rows(conn, archived=True, today="2026-12-20"))
    assert a[5] in _ids(tracker.made_rows(conn, state="open", today="2026-12-20"))
    # 12-04 기한(6번)은 전날이면 보관
    assert a[6] in _ids(tracker.made_rows(conn, archived=True, today="2026-12-03"))


def test_q_is_number_prefix_and_title_words(db):
    conn, a, _ = db
    assert _ids(tracker.made_rows(conn, q="대화", today=TODAY)) == [a[3], a[1]]
    assert _ids(tracker.made_rows(conn, q="대화 정리", today=TODAY)) == [a[3]]
    assert _ids(tracker.made_rows(conn, q=f"#{a[2]}", today=TODAY))[-1] == a[2]


def test_report_filter(db):
    conn, a, _ = db
    assert _ids(tracker.made_rows(conn, report=True, today=TODAY)) == [a[4], a[1]]
    assert _ids(tracker.made_rows(conn, report=True, state="done", q="리포트", today=TODAY)) == [a[4]]


def test_from_both_orders(db):
    conn, a, _ = db
    assert _ids(tracker.made_rows(conn, frm="2026-12-02", today=TODAY)) == [a[3], a[2], a[1]]
    assert _ids(tracker.made_rows(conn, frm="2026-12-03", order="asc", today=TODAY)) == [a[4], a[5], a[6], a[7], a[8]]
    assert tracker.made_rows(conn, frm="12-03", today=TODAY)["total"] == 8                 # 꼴이 아니면 무시


def test_order_offset_and_remaining(db):
    conn, a, _ = db
    got = tracker.made_rows(conn, order="asc", limit=3, today=TODAY)
    assert _ids(got) == [a[1], a[2], a[3]] and got["total"] == 8 and got["remaining"] == 5
    got = tracker.made_rows(conn, order="asc", limit=3, offset=6, today=TODAY)
    assert _ids(got) == [a[7], a[8]] and got["remaining"] == 0
    got = tracker.made_rows(conn, limit=3, offset=3, today=TODAY)
    assert _ids(got) == [a[5], a[4], a[3]] and got["remaining"] == 2


def test_day_counts_cover_the_whole_filtered_set(db):
    conn, a, _ = db
    got = tracker.made_rows(conn, limit=2, today=TODAY)
    assert got["days"] == {"2026-12-01": 2, "2026-12-02": 1, "2026-12-03": 3, "2026-12-04": 2}
    got = tracker.made_rows(conn, q="대화", limit=1, today=TODAY)
    assert got["days"] == {"2026-12-01": 1, "2026-12-02": 1}
    got = tracker.made_rows(conn, state="open", today=TODAY)
    assert got["days"] == {"2026-12-01": 1, "2026-12-02": 1, "2026-12-03": 1}


def test_chip_counts_use_only_q_and_from(db):
    conn, a, _ = db
    want = {"all": 8, "doing": 1, "resv": 0, "open": 3, "hold": 1, "pend": 0, "done": 2, "arch": 1, "report": 2}
    assert tracker.made_rows(conn, today=TODAY)["chips"] == want
    # 상태·리포트 거르기는 칩 수를 바꾸지 않는다
    assert tracker.made_rows(conn, state="done", report=True, today=TODAY)["chips"] == want
    assert tracker.made_rows(conn, q="대화", today=TODAY)["chips"] == {
        "all": 2, "doing": 0, "resv": 0, "open": 1, "hold": 0, "pend": 0, "done": 1, "arch": 0, "report": 1}
    assert tracker.made_rows(conn, frm="2026-12-02", today=TODAY)["chips"] == {
        "all": 3, "doing": 0, "resv": 0, "open": 2, "hold": 0, "pend": 0, "done": 1, "arch": 0, "report": 1}


def test_empty_db_counts_are_zero():
    conn = tracker.connect()
    got = tracker.made_rows(conn, today=TODAY)
    conn.close()
    assert got["rows"] == [] and got["total"] == 0 and got["remaining"] == 0 and got["days"] == {}
    assert set(got["chips"].values()) == {0}


# ── 처리된 순(`order="done"`, #2348 판단 79) ───────────────────────────────────────────────────────────────────

def _ev(conn, kind, iid, at):
    conn.execute("INSERT INTO session_event(at, kind, issue_id) VALUES (?,?,?)", (at, kind, iid))


def _merged(conn, iid, at, state="merged"):
    conn.execute("INSERT INTO merge_request(issue_id, branch, state, created, updated) VALUES (?,?,?,?,?)",
                 (iid, f"b{iid}-{at}", state, at, at))


@pytest.fixture
def proc(db):
    """db 위에 처리 사건 — 1: 12-02 닫힘. 2: 12-01 리포트, 12-03 머지. 3: 12-03 10:00 리포트(열린 채). 4: 12-03 09:00 닫힘 + 같은 날
    10:00 리포트. 7: 12-04 머지 실패(안 셈)·launch(안 셈). 5·6·8: 없음. 지운 이슈(번호 9999)·번호 없는 사건·조각의 사건은 날
    수에만 든다."""
    conn, a, idea = db
    _ev(conn, "close", a[1], "2026-12-02T10:00:00")
    _ev(conn, "report", a[2], "2026-12-01T11:00:00")
    _merged(conn, a[2], "2026-12-03T15:00:00")
    _ev(conn, "report", a[3], "2026-12-03T10:00:00")
    _ev(conn, "close", a[4], "2026-12-03T09:00:00")
    _ev(conn, "report", a[4], "2026-12-03T10:00:00")
    _merged(conn, a[7], "2026-12-04T08:00:00", state="failed")
    _ev(conn, "launch", a[7], "2026-12-04T08:30:00")
    _ev(conn, "close", 9999, "2026-12-03T11:00:00")
    _ev(conn, "report", None, "2026-12-03T12:00:00")
    _ev(conn, "report", idea, "2026-12-03T13:00:00")
    conn.commit()
    return conn, a


def test_done_order_is_latest_processing_one_row_per_issue(proc):
    conn, a = proc
    got = tracker.made_rows(conn, order="done", today=TODAY)
    # 2(12-03 15:00 머지) → 4(12-03 10:00 리포트, 같은 시각 3 보다 번호가 커 앞) → 3 → 1(12-02 닫힘). 처리 없는 5~8 은 없다
    assert _ids(got) == [a[2], a[4], a[3], a[1]]
    r = {x["id"]: x for x in got["rows"]}
    assert (r[a[2]]["pat"], r[a[2]]["pkind"]) == ("2026-12-03T15:00:00", "merge")
    assert (r[a[4]]["pat"], r[a[4]]["pkind"]) == ("2026-12-03T10:00:00", "report")
    assert r[a[1]]["pkind"] == "close" and r[a[3]]["st"] == "open" and r[a[4]]["reports"] == 2
    assert got["total"] == 4 and got["days"] == {"2026-12-03": 3, "2026-12-02": 1}


def test_done_order_same_second_prefers_close(proc):
    conn, a = proc
    _ev(conn, "report", a[1], "2026-12-02T10:00:00")
    _merged(conn, a[1], "2026-12-02T10:00:00")
    conn.commit()
    r = {x["id"]: x for x in tracker.made_rows(conn, order="done", today=TODAY)["rows"]}
    assert r[a[1]]["pkind"] == "close"


def test_done_day_tail_counts_are_closed_daily_for_that_day(proc):
    conn, a = proc
    got = tracker.made_rows(conn, order="done", today=TODAY)
    ev = got["dayev"]
    assert set(ev) == {"2026-12-03", "2026-12-02"}                   # 이 조각에 선 날만
    # 12-03: 닫힘 4·지운 이슈 = 2, 리포트 3·4·번호 없음·조각 = 4, 머지 2 = 1 (실패한 머지·launch 는 안 센다)
    assert ev["2026-12-03"] == {"close": 2, "report": 4, "merge": 1}
    assert ev["2026-12-02"] == {"close": 1, "report": 0, "merge": 0}
    daily = dict(tracker.closed_daily(conn, days=7, now="2026-12-04T12:00:00"))
    for d, k in ev.items():
        assert sum(k.values()) == daily[d], d
    # 거르기를 걸어도 날 머리 수는 그날 전체다(줄만 거른다)
    assert tracker.made_rows(conn, order="done", q="리포트", today=TODAY)["dayev"]["2026-12-03"] == ev["2026-12-03"]
    assert "dayev" not in tracker.made_rows(conn, today=TODAY)


def test_done_order_filters_from_chips_and_offset(proc):
    conn, a = proc
    # from 은 처리 날 기준(그날과 그 앞)
    assert _ids(tracker.made_rows(conn, order="done", frm="2026-12-02", today=TODAY)) == [a[1]]
    # 상태 칩 — 「전체」는 열린 채 리포트가 난 3 도 싣는다. 칩 수는 처리된 이슈 안에서
    got = tracker.made_rows(conn, order="done", state="done", today=TODAY)
    assert _ids(got) == [a[4], a[1]]
    assert got["chips"] == {"all": 4, "doing": 0, "resv": 0, "open": 2, "hold": 0, "pend": 0, "done": 2, "arch": 0, "report": 2}
    assert _ids(tracker.made_rows(conn, order="done", report=True, today=TODAY)) == [a[4], a[1]]
    assert _ids(tracker.made_rows(conn, order="done", q="대화", today=TODAY)) == [a[3], a[1]]
    got = tracker.made_rows(conn, order="done", limit=3, offset=2, today=TODAY)
    assert _ids(got) == [a[3], a[1]] and got["remaining"] == 0
    assert set(got["dayev"]) == {"2026-12-03", "2026-12-02"}


def test_processed_by_kind_ignores_bad_days(proc):
    conn, _a = proc
    assert tracker.processed_by_kind(conn, []) == {}
    assert tracker.processed_by_kind(conn, ["", "x", "2026-11-30"]) == {"2026-11-30": {"close": 0, "report": 0, "merge": 0}}


def test_made_count_open_is_the_made_open_total(db):
    conn, a, _ = db
    want = tracker.made_rows(conn, state="open", today=TODAY)["total"]
    assert tracker.made_count(conn, state="open", today=TODAY) == want == 3
    assert tracker.made_count(conn, "대화", state="open", today=TODAY) == 1
    assert tracker.made_count(conn, state="open", today="2026-12-03") == 2              # 6 이 아직 보관


def test_ids_narrow_rows_days_chips_and_counts(db):
    """`ids` 는 보는 저장소의 이슈 집합(`repos.scope_ids`, 이슈 #20179 판 4 작업 4)이다 — 행·날짜별 수·칩 수·전체 수·
    `made_count`·`list_issues` 가 모두 그 안에서만 센다(한 층에서만 거르면 칩 수와 행이 다른 말을 한다). None 은 거르지 않는다."""
    conn, a, _ = db
    ids = {a[1], a[3], a[7]}
    got = tracker.made_rows(conn, ids=ids, today=TODAY)
    assert _ids(got) == [a[7], a[3], a[1]] and got["total"] == 3
    assert got["days"] == {"2026-12-01": 1, "2026-12-02": 1, "2026-12-04": 1}
    assert got["chips"] == {"all": 3, "doing": 1, "resv": 0, "open": 1, "hold": 0, "pend": 0, "done": 1, "arch": 0, "report": 1}
    assert _ids(tracker.made_rows(conn, ids=set(), today=TODAY)) == []
    assert tracker.made_rows(conn, ids=None, today=TODAY)["total"] == 8
    assert tracker.made_count(conn, ids=ids) == 3 and tracker.made_count(conn, state="done", ids=ids) == 1
    assert tracker.made_count(conn, state="open", ids=ids, today=TODAY) == 1
    assert {r["id"] for r in tracker.list_issues(conn, ids=ids)} == {r["id"] for r in tracker.list_issues(conn)} & ids
    assert [r["id"] for r in tracker.list_issues(conn, state="done", ids=ids)] == [a[1]]
    assert tracker.list_issues(conn, ids=set()) == []


def test_ids_narrow_the_processed_order(proc):
    """처리된 순은 처리 사건 표(`pl`)와 묶여도 `ids` 가 이슈 번호로 건다."""
    conn, a = proc
    assert _ids(tracker.made_rows(conn, ids={a[1], a[3], a[7]}, order="done", today=TODAY)) == [a[3], a[1]]


# ── 보낸 때 순(`order="sent"`, 이슈 #20525 판 2) ───────────────────────────────────────────────────────────────

SENT_AT = {1: "2026-12-02T10:00:00", 3: "2026-12-03T12:00:00", 4: "2026-12-03T09:00:00", 7: "2026-12-04T08:00:00"}


def _sent(a):
    return {a[i]: t for i, t in SENT_AT.items()}


def test_sent_order_is_last_sent_time_desc_and_only_sent_issues(db):
    conn, a, _ = db
    got = tracker.made_rows(conn, order="sent", sent=_sent(a), today=TODAY)
    assert _ids(got) == [a[7], a[3], a[4], a[1]]
    r = {x["id"]: x for x in got["rows"]}
    assert (r[a[3]]["pat"], r[a[3]]["pkind"]) == ("2026-12-03T12:00:00", "sent") and r[a[1]]["reports"] == 1
    assert got["total"] == 4 and got["days"] == {"2026-12-04": 1, "2026-12-03": 2, "2026-12-02": 1}   # 날은 보낸 날
    assert "dayev" not in got
    assert got["chips"]["all"] == 4 and got["chips"]["done"] == 2 and got["chips"]["doing"] == 1


def test_sent_order_same_time_breaks_by_id_desc_and_ignores_unknown_ids(db):
    conn, a, _ = db
    sent = {a[2]: "2026-12-03T09:00:00", a[5]: "2026-12-03T09:00:00", 99999: "2026-12-05T00:00:00"}
    assert _ids(tracker.made_rows(conn, order="sent", sent=sent, today=TODAY)) == [a[5], a[2]]
    assert tracker.made_rows(conn, order="sent", sent={}, today=TODAY)["total"] == 0


def test_sent_order_with_state_q_report_frm_and_paging(db):
    conn, a, _ = db
    s = _sent(a)
    assert _ids(tracker.made_rows(conn, order="sent", sent=s, state="done", today=TODAY)) == [a[4], a[1]]
    assert _ids(tracker.made_rows(conn, order="sent", sent=s, q="대화", today=TODAY)) == [a[3], a[1]]
    assert _ids(tracker.made_rows(conn, order="sent", sent=s, report=True, today=TODAY)) == [a[4], a[1]]
    assert _ids(tracker.made_rows(conn, order="sent", sent=s, state="done", q="리포트", today=TODAY)) == [a[4]]
    assert _ids(tracker.made_rows(conn, order="sent", sent=s, frm="2026-12-03", today=TODAY)) == [a[3], a[4], a[1]]
    got = tracker.made_rows(conn, order="sent", sent=s, limit=2, today=TODAY)
    assert _ids(got) == [a[7], a[3]] and got["total"] == 4 and got["remaining"] == 2
    got = tracker.made_rows(conn, order="sent", sent=s, limit=2, offset=2, today=TODAY)
    assert _ids(got) == [a[4], a[1]] and got["remaining"] == 0
    arch = tracker.made_rows(conn, order="sent", sent={a[5]: "2026-12-04T00:00:00", **s}, archived=True, today=TODAY)
    assert _ids(arch) == [a[5]]                                                # 날짜 바인딩(arch 의 `?`)과 json 차례가 안 얽힌다
    assert tracker.made_rows(conn, order="sent", sent=s, ids={a[1], a[3]}, today=TODAY)["total"] == 2


def test_sent_order_without_sent_reads_as_desc(db):
    conn, a, _ = db
    assert _ids(tracker.made_rows(conn, order="sent", today=TODAY)) == _ids(tracker.made_rows(conn, today=TODAY))
    assert "pat" not in tracker.made_rows(conn, order="sent", today=TODAY)["rows"][0]
