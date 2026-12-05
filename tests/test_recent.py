"""처리 사건(`recent._rows`)과 옛 `/recent` 주소.

화면 `/recent`(이슈 #477 4항)는 #2348 판 2 로 걷혔고 옛 주소는 만든 순 「처리된 순」으로
302 한다. 여기는 산 함수(`_rows`·`_titles`·`_name`·오늘 끝남 재료)를 직접 잰다.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import recent  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    yield c
    c.close()


def _ago(hours):
    return (dt.datetime.now() - dt.timedelta(hours=hours)).strftime(
        "%Y-%m-%dT%H:%M:%S")


def _event(conn, kind, at, issue_id=None, detail="", bg_id=""):
    """`at` 을 골라 박는 이벤트 — `tracker.add_event` 는 지금 시각만 찍는다.

    **오래된 것부터 박아라.** `session_event` 는 append-only 라 라이브에선
    `id` 순서가 곧 시각 순서이고, `tracker.events` 의 상한(`ORDER BY id DESC
    LIMIT ?`)이 그 전제 위에 선다. 거꾸로 박은 픽스처는 라이브에 없는 상태를
    만들어 **그물이 틀린 가정에 동의**하게 만든다."""
    conn.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
                 " VALUES(?,?,?,?,?)", (at, kind, issue_id, bg_id, detail))
    conn.commit()


def _merge(conn, issue_id, branch, at, state="merged", repo="edge", detail=""):
    conn.execute(
        "INSERT INTO merge_request(issue_id,repo,branch,base,green,state,"
        "detail,created,updated) VALUES(?,?,?,'develop','초록',?,?,?,?)",
        (issue_id, repo, branch, state, detail, at, at))
    conn.commit()


def _week(conn):
    return recent._rows(conn, recent.since_iso(7), recent.MAX_N)


def test_bad_period_folds_to_the_default_instead_of_dying():
    """옛 링크·손으로 친 값이 500 이 되면 안 된다."""
    assert recent.parse_period("nope") == recent.DEFAULT_PERIOD
    assert recent.parse_period("") == recent.DEFAULT_PERIOD


# ── 어떤 종류를 세는가 ───────────────────────────────────────────────────

def test_close_report_and_merge_are_listed(conn):
    a = tracker.create(conn, "닫힌 것", size="M")
    b = tracker.create(conn, "리포트 낸 것", size="M")
    c = tracker.create(conn, "머지된 것", size="M")
    _event(conn, "close", _ago(1), a)
    _event(conn, "report", _ago(2), b, detail="1차 결과")
    _merge(conn, c, "i9-branch", _ago(3))
    rows = _week(conn)
    assert {(r["kind"], r["issue_id"]) for r in rows} == {
        ("close", a), ("report", b), ("merge", c)}
    assert any("i9-branch" in r["detail"] for r in rows)


def test_start_and_nag_and_undo_kinds_stay_out(conn):
    """시작(launch·attach)·독촉(decision_*)·취소(reopen)·세션 청소(cleanup)는
    '처리' 가 아니다 — 하나라도 새면 처리 목록이 `/sessions` 타임라인의 사본이
    된다."""
    ghost = tracker.create(conn, "안 나와야 하는 것", size="M")
    for kind in ("launch", "auto_launch", "attach", "reopen",
                 "decision_reopen", "decision_warn", "decision_remind"):
        _event(conn, kind, _ago(1), ghost)
    _event(conn, "cleanup", _ago(1), None, detail="3개: aaaa bbbb")
    assert _week(conn) == []


def test_failed_and_canceled_merges_stay_out(conn):
    ok = tracker.create(conn, "머지됨", size="M")
    bad = tracker.create(conn, "머지 실패", size="M")
    gone = tracker.create(conn, "취소됨", size="M")
    _merge(conn, ok, "good-branch", _ago(1))
    _merge(conn, bad, "bad-branch", _ago(1), state="failed")
    _merge(conn, gone, "dead-branch", _ago(1), state="canceled")
    details = " ".join(r["detail"] for r in _week(conn))
    assert "good-branch" in details
    assert "bad-branch" not in details and "dead-branch" not in details


def test_merge_row_names_the_repo(conn):
    """행이 어느 저장소 머지인지 말해야 한다 — 두 저장소가 같은 큐를 탄다."""
    i = tracker.create(conn, "저장소 표기", size="M")
    _merge(conn, i, "claude-branch", _ago(1), repo="claude")
    (r,) = _week(conn)
    assert "claude-home" in r["detail"]


def test_rows_keep_only_the_window_on_both_sources(conn):
    """창(`since`) 밖 사건은 두 출처 모두에서 빠진다 — 이벤트는 SQL 이, 머지는 파이썬 거르기가 맡는다.
    날짜는 실제 지금 기준 상대값이다(절대 날짜는 실행일과 부딪친다)."""
    old_c = tracker.create(conn, "사흘 전 닫음", size="M")
    old_m = tracker.create(conn, "사흘 전 머지", size="M")
    new_c = tracker.create(conn, "한 시간 전 닫음", size="M")
    new_m = tracker.create(conn, "한 시간 전 머지", size="M")
    _event(conn, "close", _ago(72), old_c)            # 오래된 것부터(위 `_event` 주석)
    _merge(conn, old_m, "old-branch", _ago(72))
    _event(conn, "close", _ago(1), new_c)
    _merge(conn, new_m, "new-branch", _ago(1))
    rows = recent._rows(conn, recent.since_iso(1), recent.MAX_N)
    assert {(r["kind"], r["issue_id"]) for r in rows} == {("close", new_c), ("merge", new_m)}


# ── 삭제된 이슈 ─────────────────────────────────────────────────────────

def test_deleted_issue_row_shows_but_never_links(conn):
    """이벤트 행은 감사 기록이라 이슈가 지워져도 남는다 — 링크를 감으면
    눌러서 404 다(옛 오늘 화면·`/sessions` 타임라인과 같은 규칙)."""
    gone = tracker.create(conn, "곧 지울 이슈", size="M")
    alive = tracker.create(conn, "살아 있는 이슈", size="M")
    _event(conn, "close", _ago(1), gone)
    _event(conn, "close", _ago(2), alive)
    tracker.delete(conn, gone)
    rows = _week(conn)
    titles = recent._titles(conn, rows)
    assert gone in {r["issue_id"] for r in rows}      # 행은 남는다
    assert gone not in titles
    assert recent._name(gone, titles) == f"#{gone}(삭제됨)"
    assert f'href="/issues/{alive}"' in recent._name(alive, titles)   # 양 상태 — 산 이슈는 그대로 링크


def test_deleted_issue_merge_row_also_has_no_anchor(conn):
    gone = tracker.create(conn, "머지 뒤 지운 이슈", size="M")
    _merge(conn, gone, "orphan-branch", _ago(1))
    tracker.delete(conn, gone)
    rows = _week(conn)
    assert any("orphan-branch" in r["detail"] for r in rows)
    assert "href=" not in recent._name(gone, recent._titles(conn, rows))


# ── 순서 ────────────────────────────────────────────────────────────────

def test_newest_first_across_both_sources(conn):
    a = tracker.create(conn, "먼저", size="M")
    b = tracker.create(conn, "나중", size="M")
    _event(conn, "close", _ago(5), a)
    _merge(conn, b, "late-branch", _ago(1))
    assert [(r["kind"], r["issue_id"]) for r in _week(conn)] == [("merge", b), ("close", a)]


# ── 오늘 끝남 재료(#2349 Task 3 — 문항 18~21, 판단 7·44) ──────────────────

def _r(at, kind, iid, seq=0):
    return {"at": at, "kind": kind, "issue_id": iid, "detail": "", "seq": seq}


def test_today_done_merges_within_60s():
    rows = [_r("2026-12-04T22:10:00", "report", 2), _r("2026-12-04T22:06:37", "close", 1),
            _r("2026-12-04T22:06:24", "merge", 1), _r("2026-12-04T21:00:00", "report", 1)]
    got = recent.today_done(rows)
    assert [g["issue_id"] for g in got] == [2, 1]
    assert got[0]["kinds"] == ["report"]
    assert got[1]["kinds"] == ["close", "merge"] and got[1]["at"] == "2026-12-04T22:06:37"
    assert got[1]["last"] == "close"


def test_today_done_kind_order_is_close_merge_report():
    rows = [_r("2026-12-04T10:00:30", "report", 1), _r("2026-12-04T10:00:10", "merge", 1),
            _r("2026-12-04T10:00:00", "close", 1)]
    (g,) = recent.today_done(rows)
    assert g["kinds"] == ["close", "merge", "report"] and g["last"] == "report"


def test_today_done_limit_and_none_issue():
    rows = [_r("2026-12-04T12:00:00", "close", None)] + [
        _r(f"2026-12-04T11:{59 - i:02d}:00", "report", 100 + i) for i in range(5)]
    got = recent.today_done(rows, limit=3)
    assert [g["issue_id"] for g in got] == [100, 101, 102]


def test_today_counts():
    rows = [_r("2026-12-04T22:10:00", "report", 2), _r("2026-12-04T22:06:37", "close", 1),
            _r("2026-12-04T22:06:24", "merge", 1), _r("2026-12-04T21:00:00", "report", 1),
            _r("2026-12-04T20:00:00", "close", None)]
    assert recent.today_counts(rows) == {"close": 2, "merge": 1, "report": 2}


def test_today_since_is_midnight():
    assert recent.today_since(dt.datetime(2026, 12, 4, 13, 5)) == "2026-12-04T00:00:00"


# ── 옛 `/recent` 주소(#2348 판 2) ────────────────────────────────────────

def test_old_recent_address_goes_to_done_order(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        assert c.get_raw("/recent?p=30&n=100")[:2] == (302, "/issues?view=made&order=done")


def test_done_destination_is_one_address():
    import console, flow, now_view
    assert (console.ABSORBED["/recent"] == flow.DONE_MORE_HREF == now_view.DONE_MORE
            == "/issues?view=made&order=done")
