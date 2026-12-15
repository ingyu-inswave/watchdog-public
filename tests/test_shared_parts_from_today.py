"""옛 오늘 화면 시험에서 살린 공용 부품 그물(이슈 #2348 판 4).

오늘 화면(`today.py`)과 그 시험을 걷으며, 시험 파일에 같이 들어 있던 **화면이 아닌 부품**의 시험은 다른 그물이
없어 여기로 옮겼다 — `tracker.batch_last_runs`(GROUP BY 한 번)·`tracker.closed_daily`(일별 처리 정의)·`ui.bar_chart`(막대 부품)·`.tile` 칸의
`min-width:0`(개인 mangru 화면이 아직 쓴다). 화면 모양을 재던 시험은 화면과 함께 갔다. 이슈 단위 접기(`recent.fold_by_issue`)는
쓰던 곳이 없어져 부품과 함께 걷었다(판 4 최종 리뷰 정리)."""
import datetime as dt

import pytest

import recent
import tracker
import ui


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(tmp_path / "t.db"))
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    yield c
    c.close()


def _ago(hours):
    return (dt.datetime.now() - dt.timedelta(hours=hours)).strftime(
        "%Y-%m-%dT%H:%M:%S")


def _today_at(sec):
    """오늘 00:00:<sec>. **같은 달력일**에 행을 박아야 하는 그물이 쓴다 —
    `_ago` 는 굴러가는 시각이라 자정 근처에 행이 두 날로 갈라지고, 그러면
    그물이 잡느냐가 스위트를 돌린 시각에 매인다(머지 게이트는 밤에도 돈다 —
    conftest `_daytime_notify_clock` 이 같은 사고를 적는다)."""
    return dt.datetime.combine(dt.date.today(), dt.time(0, 0, sec)).strftime(
        "%Y-%m-%dT%H:%M:%S")


def _event(conn, kind, at, issue_id=None, detail=""):
    """`at` 을 골라 박는 이벤트 — **오래된 것부터** 박아라(`tracker.events` 의
    상한이 `id DESC` 라 라이브에선 id 순서가 곧 시각 순서다, test_recent.py)."""
    conn.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
                 " VALUES(?,?,?,'',?)", (at, kind, issue_id, detail))
    conn.commit()


def _merge(conn, issue_id, branch, at, state="merged", repo="edge"):
    conn.execute(
        "INSERT INTO merge_request(issue_id,repo,branch,base,green,state,"
        "detail,created,updated) VALUES(?,?,?,'develop','초록',?,'',?,?)",
        (issue_id, repo, branch, state, at, at))
    conn.commit()


def _at(html, mark, start=0):
    """`mark` 의 위치. **없으면 단언으로 떨어진다.**

    `str.index` 는 없을 때 ValueError 를 던져, 변이가 표식을 지우면 그물이
    단언에 닿기 전에 크래시로 빨개진다. 변이 판정은 AssertionError 만 잡은
    것으로 치므로(#568) 그런 그물은 아무것도 안 잡은 것으로 세어진다."""
    assert mark in html[start:], mark
    return html.index(mark, start)


def _job(conn, key, name, ok=None, at="09:00", enabled=True):
    jid = tracker.batch_job_create(conn, key, key, name)
    tracker.batch_sched_add(conn, jid, "*", at)
    if not enabled:
        tracker.batch_set_enabled(conn, jid, False)
    if ok is not None:
        tracker.batch_mark_run(conn, jid, None, "slot", ok, detail="결과")
    return jid


def test_batch_last_runs_keeps_only_the_latest_row_per_job(conn):
    jid = _job(conn, "wr", "주간보고")
    tracker.batch_mark_run(conn, jid, None, "s1", True, detail="첫 회")
    tracker.batch_mark_run(conn, jid, None, "s2", False, detail="마지막 회")
    got = tracker.batch_last_runs(conn)
    assert set(got) == {jid}
    assert got[jid]["ok"] == 0 and got[jid]["detail"] == "마지막 회"


def test_batch_last_runs_is_one_query_regardless_of_job_count(conn):
    """잡마다 `batch_runs` 를 도는 것(라이브 14잡 = 14질의)을 막는 그물.
    이 단언이 없으면 '한 번에 모은다'는 계약이 조용히 되돌려진다."""
    for i in range(6):
        _job(conn, f"j{i}", f"잡{i}", ok=(i % 2 == 0))
    seen = []
    conn.set_trace_callback(seen.append)
    try:
        tracker.batch_last_runs(conn)
    finally:
        conn.set_trace_callback(None)
    assert len([s for s in seen if "batch_run" in s]) == 1, seen


def test_closed_daily_buckets_seven_days_including_empty_ones(conn):
    iid = tracker.create(conn, "일감", size="M")
    # `_ago(1)` 이면 00~01시에 돌 때 어제 칸으로 떨어져 "오늘 1건" 이 깨진다.
    _event(conn, "close", _today_at(1), iid)
    got = tracker.closed_daily(conn, days=7)
    assert len(got) == 7
    assert [d for d, _n in got] == sorted(d for d, _n in got)   # 오래된 것부터
    assert got[-1][1] == 1                                      # 오늘 1건
    assert sum(n for _d, n in got[:-1]) == 0                    # 나머지는 0


def test_closed_daily_counts_exactly_the_events_recent_rows_defines(conn):
    """막대(`closed_daily`)와 `recent._rows` 는 **같은 사건 정의**를 읽는다.

    정의 하나: `session_event.kind IN ('close','report')` + `merge_request.state='merged'`. 정의가 갈리면 같은
    화면 한 장이 서로 다른 '처리' 를 말한다."""
    a = tracker.create(conn, "세 번 일어난 일", size="M")
    b = tracker.create(conn, "한 번 일어난 일", size="M")
    # **한 달력일 안에** 박는다. 굴러가는 시각으로 박으면 자정 근처에 한 이슈의 행이 두 날로 갈라져
    # 새벽 세 시엔 통과하는 그물이 된다 — 돌리는 시각이 그물을 정하면 그물이 아니다.
    _event(conn, "close", _today_at(1), a)
    _event(conn, "report", _today_at(2), a)
    _event(conn, "launch", _today_at(3), a)     # 시작은 처리가 아니다
    _event(conn, "reopen", _today_at(4), a)     # 되돌림도 아니다
    _event(conn, "close", _today_at(5), b)
    _merge(conn, a, "feature/y", _today_at(6))
    _merge(conn, a, "feature/z", _today_at(7), state="failed")   # 착지 안 함
    rows = recent._rows(conn, recent.since_iso(7), 500)
    days = tracker.closed_daily(conn, days=7)
    # 막대 합이 곧 처리 행 수다(시작·되돌림·실패 머지는 밖).
    assert sum(n for _d, n in days) == len(rows) == 4


def test_closed_daily_window_does_not_reach_past_the_bars(conn):
    """창 밖(8일 전)은 세지 않는다 — 막대가 일곱 칸인데 여덟째 날을 어딘가에
    더하면 '오늘 몇 건' 이 틀린다."""
    iid = tracker.create(conn, "일감", size="M")
    _event(conn, "close", _ago(24 * 9), iid)
    assert sum(n for _d, n in tracker.closed_daily(conn, days=7)) == 0


def test_promoted_bar_chart_keeps_its_behaviour():
    assert ui.bar_heights([1, 2, 4]) == [25.0, 50.0, 100.0]
    assert ui.bar_heights([0, 0]) == [0, 0]
    assert ui.bar_heights([-5, "x", 10]) == [0, 0, 100.0]
    out = ui.bar_chart([{"label": "월", "n": 1}, {"label": "화", "n": 3}],
                       "n", lambda v: f"{int(v)}건")
    # 막대만 센다 — `.xlab` 도 span 셋을 들고 있어 통짜로 세면 그물이 거짓말한다.
    bars = out[_at(out, 'class="cbars"'):_at(out, 'class="xlab"')]
    assert bars.count("<span") == 2
    assert "화 최대 3건" in out
    assert ui.bar_chart([], "n", str) == ui.empty("데이터가 없다")


def test_the_shared_bar_chart_default_is_unchanged():
    """`ui.bar_chart` 는 플러그인도 부르는 공용 부품이다. 기본값(`mid="peak"`)은 옛 `/ai/usage`(개인 플러그인 화면 —
    이슈 #20436 에서 `/usage` 로 흡수돼 걷힌다)가 쓰던 꼴이고, 건드리면 기본값으로 부르는 화면의 축이 조용히 바뀐다 —
    일별 처리는 인자로 달리 요청할 뿐이다."""
    b = [{"label": "월", "n": 1}, {"label": "화", "n": 3}]
    fmt = (lambda v: f"{int(v)}건")
    assert ui.bar_chart(b, "n", fmt) == ui.bar_chart(b, "n", fmt, mid="peak")
    assert "화 최대 3건" in ui.bar_chart(b, "n", fmt)          # 종전 그대로
    assert "최대" not in ui.bar_chart(b, "n", fmt, mid="label")


def test_tile_min_width_lets_the_ellipsis_fire():
    """`1fr` 은 `minmax(auto,1fr)` 이라 트랙 최소폭이 칸 내용의 min-content 다. `.tile .s{white-space:nowrap}` 이 그걸
    한 줄 통짜 폭으로 만들어 390px 폰에서 넘쳤다(이슈 #558, 리뷰 I4 실측) — `min-width:0` 이 그 자동 최소 크기를 0으로
    내린다. 오늘 화면이 걷혀도 `.tile` 은 개인 mangru 화면이 쓴다."""
    i = ui.CSS.index(".tile{")
    assert "min-width:0" in ui.CSS[i:i + 700]
