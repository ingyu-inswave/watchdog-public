"""시각 표기 부품(이슈 #64 2항) — 화면에 `2026-08-18T11:10:47` 이 그대로
나오던 자리를 사람 표기로 바꾼 `ui.fmt_dt`/`ui.ago`/`ui.ts` 의 계약."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ui

NOW = dt.datetime(2026, 8, 18, 13, 0, 0)


def test_iso_t_never_reaches_the_screen():
    """이 판의 본론 — 'T' 가 낀 원문이 화면 글자로 남으면 안 된다."""
    out = ui.ts("2026-08-18T11:10:47", now=NOW)
    assert "T" not in out.replace("class=", "").replace("title=", "")
    assert ">1시간 전<" in out
    # 원본은 title 에 남긴다 — 다만 'T' 없이 사람이 읽는 꼴로 다시 쓴다.
    assert 'title="2026-08-18 11:10:47"' in out


def test_absolute_drops_year_within_this_year():
    assert ui.fmt_dt("2026-08-18T11:10:47", now=NOW) == "08-18 11:10"
    assert ui.fmt_dt("2025-12-30T10:00:00", now=NOW) == "2025-12-30 10:00"


def test_space_separated_and_date_only_forms():
    """meetings·memos 는 `2026-08-18 11:10`, due·promised 는 날짜만 준다."""
    assert ui.fmt_dt("2026-08-18 11:10", now=NOW) == "08-18 11:10"
    assert ui.fmt_dt("2026-08-18", now=NOW) == "08-18"


def test_date_only_never_claims_clock_resolution():
    """날짜만 있는 값에 '13시간 전'(자정 기준)을 붙이면 없는 정보를 지어낸다."""
    assert ui.ago("2026-08-18", now=NOW) == "오늘"
    assert ui.ago("2026-08-17", now=NOW) == "어제"
    assert ui.ago("2026-08-19", now=NOW) == "내일"


def test_relative_scale():
    assert ui.ago("2026-08-18T12:59:40", now=NOW) == "방금"
    assert ui.ago("2026-08-18T12:30:00", now=NOW) == "30분 전"
    assert ui.ago("2026-08-18T09:00:00", now=NOW) == "4시간 전"
    assert ui.ago("2026-08-15T13:00:00", now=NOW) == "3일 전"
    assert ui.ago("2026-08-01T13:00:00", now=NOW) == "2주 전"
    assert ui.ago("2026-05-01T13:00:00", now=NOW) == "3개월 전"


def test_future_says_after_not_before():
    """약속일·마감은 미래다 — '전'으로 찍으면 거꾸로 읽힌다."""
    assert ui.ago("2026-08-18T15:00:00", now=NOW) == "2시간 후"


def test_offset_aware_moves_to_local_naive_stays(monkeypatch):
    """오프셋이 **있는** 값만 옮긴다. 없는 값(tracker 가 박는 로컬)을 UTC 로
    가정하면 모든 시각이 시간대만큼 어긋난다.

    TZ 는 monkeypatch 로 건다 — 맨 `os.environ` 은 프로세스 전역에 남아 뒤
    테스트의 시간대를 바꾼다(독립 리뷰 Minor)."""
    import time
    try:
        with monkeypatch.context() as mp:
            mp.setenv("TZ", "Asia/Seoul")
            time.tzset()
            assert ui.fmt_dt("2026-08-18T04:00:00Z", now=NOW) == "08-18 13:00"
            assert ui.fmt_dt("2026-08-18T13:00:00", now=NOW) == "08-18 13:00"
    finally:
        time.tzset()                          # 되돌린 env 를 C 런타임에도 다시 읽힌다


def test_old_values_show_the_date_not_n_days_ago():
    """'83일 전'은 그게 언제인지 못 알려준다."""
    assert ">05-01 13:00<" in ui.ts("2026-05-01T13:00:00", now=NOW)


def test_both_keeps_absolute_and_relative():
    out = ui.ts("2026-08-18T11:10:47", now=NOW, both=True)
    assert ">08-18 11:10 (1시간 전)<" in out


def test_unparsable_is_shown_not_swallowed():
    """조용히 빈 칸이 되면 '기록이 없다'와 구분되지 않는다."""
    assert ui.ts("쓰레기", now=NOW) == "쓰레기"
    assert ui.ts("", now=NOW) == ""


def test_escapes_hostile_input():
    assert "<script>" not in ui.ts("<script>x</script>", now=NOW)


# ── 화면 전체 그물 — 원문 ISO 가 글자로 새지 않는다 ───────────────────────
# 자리마다 assert 를 다는 대신 **렌더 결과에서 태그를 걷어내고** 본다: 새 화면·
# 새 필드가 생겨도 이 그물에 걸린다(자리 목록을 손으로 관리하지 않는다).
# title 속성의 원본은 태그와 함께 걷혀 나가므로 여기 안 걸린다 — 의도다.

import re                                            # noqa: E402
import sqlite3                                       # noqa: E402

import pytest                                        # noqa: E402

import flow_view                                     # noqa: E402
import issues                                        # noqa: E402
import made_view                                     # noqa: E402
import plan                                          # noqa: E402
import projects                                      # noqa: E402
import tracker                                       # noqa: E402

ISO_T = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")


def visible(html):
    return re.sub(r"<[^>]*>", " ", html)


@pytest.fixture
def _db(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))


def test_no_raw_iso_reaches_the_tracker_backed_screens(_db, monkeypatch):
    """트래커 DB 를 읽는 화면들. 회의록·메모는 파일 저장소라 여기 없고,
    그쪽 `created` 는 애초에 공백형(`2026-08-18 11:10`)이라 이 그물(=`T` 형)의
    대상이 아니다 — 이름을 '화면 전체'로 부르면 범위를 넓게 읽게 된다
    (독립 리뷰 Minor)."""
    import sessionlist                                   # 작업 목록이 세션을 모으는 중 자리로 서지 않게
    monkeypatch.setattr(sessionlist, "_assembled", lambda *a, **k: (([], [], 0), ""))
    monkeypatch.setattr(sessionlist, "list_state", lambda stale: "ok")
    conn = tracker.connect()
    iid = tracker.create(conn, "시각 확인 이슈", size="M")
    tracker.update(conn, iid, state="doing")
    tracker.add_log(conn, iid, "결정 한 줄")
    done = tracker.create(conn, "끝난 이슈", size="M")
    tracker.update(conn, done, state="done")
    pid = tracker.project_create(conn, "proj", "테스트 프로젝트")
    tracker.set_issue_projects(conn, iid, [str(pid)])
    tracker.brief_set(conn, pid, "브리프 본문", note="첫 판")
    conn.close()

    # 반환 형태가 함수마다 다르다 — `render_issue_detail` 만 (code, html) 튜플이고
    # 나머지는 문자열이다. 옛 판은 문자열에 `[1]` 을 걸어 **글자 한 개**를 검사해
    # `/projects/<key>` 를 통째로 비워 두고 있었다(변이 M17 이 안 걸려 드러났다).
    screens = {
        "/issues": flow_view.render_page("TOK"),
        "/issues?view=made": made_view.render_page({}, token="TOK"),
        "/issues/<id>": issues.render_issue_detail("TOK", iid)[1],
        "/plan": plan.render_page("TOK"),
        "/projects": projects.render_projects_page("TOK"),
        "/projects/proj": projects.render_project_detail("TOK", "proj"),
    }
    for name, html in screens.items():
        # 화면을 실제로 그렸는지부터 본다 — 빈 문자열·한 글자면 그 아래 단언이
        # 무엇도 재지 않는다.
        assert len(html) > 1000, f"{name} 를 안 그렸다(len={len(html)})"
        assert not ISO_T.search(visible(html)), f"{name} 에 원문 ISO 가 글자로 남았다"
    # 활동 카드가 실제로 그려졌는지 — 이 화면의 ISO 자리가 거기다
    assert "최근 활동" in screens["/projects/proj"]


def test_revert_note_is_stored_human_readable(_db):
    """되돌리기 메모는 **DB 에 글자로 남는다** — 박을 때부터 사람 표기여야
    한다. 렌더 부품으로는 나중에 못 고친다."""
    conn = tracker.connect()
    pid = tracker.project_create(conn, "proj", "테스트")
    tracker.brief_set(conn, pid, "1판", note="처음")
    tracker.brief_set(conn, pid, "2판", note="둘째")
    first = tracker.project_revs(conn, pid)[-1]
    conn.close()
    projects.handle_revert("proj", {"rev": [str(first["id"])], "token": ["t"]})
    conn = tracker.connect()
    notes = [r["note"] for r in tracker.project_revs(conn, pid)]
    conn.close()
    assert any("판으로 되돌림" in (n or "") for n in notes)
    assert not any(ISO_T.search(n or "") for n in notes)
