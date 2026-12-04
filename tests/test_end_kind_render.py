"""#703 — 끝난 것이 목록에서 읽힌다(spec §9.1) — `/recent` 목록 몫.

`issue.end_kind`·`issue_report.verdict`·`triage_chip` 은 Task 1~6 이 이미
컬럼·계산을 채웠다. 이 판(Task 7)이 하는 일은 그 값을 `/recent` 목록과
브리핑 두 슬롯(개시·마감)에 **보이게** 하는 것뿐이다 — 담기만 하고 아무도
안 보면 `issue_session.verdict` 와 같은 운명이 된다(머리말 spec 인용).
브리핑 두 슬롯의 몫은 판 G 가 google 플러그인 `tests/test_end_kind_briefing.py` 로 옮겼다.

**write-in 값 함정(컨트롤러 R7)을 피한다.** `_row_html` 단위 테스트는 dict literal 에
`end_kind`/`verdict` 를 직접 써넣고 그 값이 HTML 에 보이는지만 잰다 — `_rows` 가 그 키를
**진짜** 채우는지는 하나도 안 잰다(그 함수가 절대 안 채워도 초록이다). 그래서 아래에 DB 를 직접
써서 실제 배선을 확인하는 테스트를 따로 둔다(`_actually_` 접두)."""
import datetime as dt

import recent
import tracker


def test_recent_row_shows_end_kind(conn):
    """리포트를 열지 않고 훑는다."""
    r = {"kind": "close", "issue_id": 703, "at": "2026-09-20T18:00:00",
         "detail": "", "end_kind": "절단", "verdict": ""}
    html = recent._row_html(r, {703: "이슈 제목"})
    assert "절단" in html


def test_recent_row_shows_verdict_line(conn):
    r = {"kind": "close", "issue_id": 703, "at": "2026-09-20T18:00:00",
         "detail": "", "end_kind": "완료", "verdict": "게이트 둘과 칩 하나를 놓았다"}
    html = recent._row_html(r, {703: "이슈 제목"})
    assert "게이트 둘과 칩 하나를 놓았다" in html


def test_recent_row_without_end_kind_still_renders(conn):
    """이 판 이전에 닫힌 이슈는 값이 없다 — 빈 값으로 조용히 넘어간다."""
    r = {"kind": "close", "issue_id": 1, "at": "2026-09-01T10:00:00",
         "detail": "", "end_kind": "", "verdict": ""}
    assert "#1" in recent._row_html(r, {1: "옛 이슈"})


def test_recent_row_end_kind_pill_tone_matches_completion():
    """수리 라운드 1, 리뷰 finding 5 — 완료는 `ok`(초록), 절단·인계는
    `warn`(주황) 톤이어야 한다(브리프 단계 3 스니펫 그대로, 이 판의 이탈은
    아니지만 톤이 안 재졌다). ok/warn 을 맞바꿔도 글자(`ui.pill` 의
    `text` 인자)는 여전히 맞아 문자열 단언만으로는 안 잡힌다 — CSS 클래스
    자체를 잰다."""
    done_html = recent._row_html(
        {"kind": "close", "issue_id": 1, "at": "t", "detail": "",
         "end_kind": "완료", "verdict": ""}, {1: "제목"})
    assert 'class="pill ok"' in done_html
    cut_html = recent._row_html(
        {"kind": "close", "issue_id": 1, "at": "t", "detail": "",
         "end_kind": "절단", "verdict": ""}, {1: "제목"})
    assert 'class="pill warn"' in cut_html


def test_recent_shows_fragment_title_not_deleted_via_raw_issue_table(conn):
    """수리 라운드 1, 리뷰 finding 3 — `tracker.issue_meta_map` 이
    `issue_task` 뷰가 아니라 `issue` 표를 직접 봐야 하는 이유를 실측한다
    (컨트롤러 판정). 조각(kind='idea')은 그 뷰 밖이다 — 뷰로 좁히면
    `/recent` 목록에서 조각의 제목이 사라지고 `#N(삭제됨)` 으로 잘못
    그려진다. `tests/test_inbox_leak.py` 의 allow 항목이 이 테스트를
    근거로 댄다 — 여기가 없으면 그 주석이 다시 거짓말이 된다(리뷰어가
    `issue_meta_map` 을 `issue_task` 로 좁혀도 `test_recent.py`·이 파일의
    나머지 테스트는 전부 초록이었다 — 둘 다 kind='idea' 를 한 번도 안
    썼기 때문)."""
    iid = tracker.create(conn, "조각 제목", kind="idea")
    at = (dt.datetime.now() - dt.timedelta(hours=1)).strftime(
        "%Y-%m-%dT%H:%M:%S")
    conn.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
                 " VALUES(?,?,?,?,?)", (at, "close", iid, "", ""))
    conn.commit()
    html = recent.render_page({})
    assert "조각 제목" in html
    assert "(삭제됨)" not in html


# ── 배선이 진짜 값을 채우는지(컨트롤러 R7 — write-in 값 함정 회피) ──────────

def test_rows_actually_populates_end_kind_and_verdict_from_db(conn):
    """`recent._rows` 가 DB 에서 진짜 `end_kind`·`verdict` 를 채우는지 —
    위 `test_recent_row_shows_end_kind` 류는 dict literal 에 값을 직접
    써넣어 `_rows` 를 한 줄도 안 지난다(컨트롤러 R7, 메커니즘 ②)."""
    iid = tracker.create(conn, "종료 유형 배선 확인", size="M")
    tracker.update(conn, iid, end_kind="절단")
    tracker.add_report(conn, iid, "결과 리포트", 10, verdict="배선 확인용 판정")
    at = (dt.datetime.now() - dt.timedelta(hours=1)).strftime(
        "%Y-%m-%dT%H:%M:%S")
    conn.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
                 " VALUES(?,?,?,?,?)", (at, "close", iid, "", ""))
    conn.commit()
    rows = recent._rows(conn, recent.since_iso(7), 50)
    row = next(r for r in rows if r["kind"] == "close" and r["issue_id"] == iid)
    assert row["end_kind"] == "절단"
    assert row["verdict"] == "배선 확인용 판정"


def test_latest_verdicts_map_picks_the_newest_report_not_any_report(conn):
    """이슈에 리포트가 여럿이면 **최신** 것의 verdict 만 낸다 — MAX(id) 를
    MIN(id) 로 바꿔도(가장 오래된 리포트를 고름) 리포트가 하나뿐인
    테스트로는 절대 안 잡힌다. 둘을 넣어 순서 자체를 잰다."""
    iid = tracker.create(conn, "리포트 두 번", size="M")
    tracker.add_report(conn, iid, "1차", 5, verdict="1차 판정(옛것)")
    tracker.add_report(conn, iid, "2차", 5, verdict="2차 판정(최신)")
    got = tracker.latest_verdicts_map(conn, [iid])
    assert got[iid] == "2차 판정(최신)"


def test_rows_does_not_leak_end_kind_onto_non_close_rows_of_same_issue(conn):
    """같은 이슈에 `close` 행과 `report` 행이 **둘 다** 있어도 `report` 행은
    end_kind 를 안 받는다 — end_kind 는 "이슈가 어떻게 닫혔나" 이지 "이
    사건이 뭐였나" 가 아니다. **이슈를 하나만 두면 이 그물은 아무것도 안
    잡는다** — close 행이 없으면 배치 조회 자체가 그 issue_id 를 안 담아
    `kind` 게이트를 안 거쳐도 통과해 버린다(실측: `kind == "close"` 게이트를
    지운 뮤테이션이 이 실수 때문에 처음엔 GREEN 이었다). 그래서 같은
    이슈에 close·report 를 둘 다 심는다."""
    iid = tracker.create(conn, "닫히고 리포트도 낸 이슈", size="M")
    tracker.update(conn, iid, end_kind="완료")
    close_at = (dt.datetime.now() - dt.timedelta(hours=2)).strftime(
        "%Y-%m-%dT%H:%M:%S")
    report_at = (dt.datetime.now() - dt.timedelta(hours=1)).strftime(
        "%Y-%m-%dT%H:%M:%S")
    conn.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
                 " VALUES(?,?,?,?,?)", (close_at, "close", iid, "", ""))
    conn.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
                 " VALUES(?,?,?,?,?)", (report_at, "report", iid, "", "1차 결과"))
    conn.commit()
    rows = recent._rows(conn, recent.since_iso(7), 50)
    close_row = next(r for r in rows if r["kind"] == "close" and r["issue_id"] == iid)
    report_row = next(r for r in rows if r["kind"] == "report" and r["issue_id"] == iid)
    assert close_row["end_kind"] == "완료"
    assert "end_kind" not in report_row
    assert "verdict" not in report_row
