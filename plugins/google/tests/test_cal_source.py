"""cal_source — 창 필터·소스 갈래·§날짜 셋. 구글도 브라우저도 안 탄다.

DB 는 `tests/conftest.py` 의 `_isolate_tracker_db` 가 테스트마다 새로 준다."""
import sys

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import cal_source  # noqa: E402
import calsync  # noqa: E402
import tracker  # noqa: E402

WORK = "cal-work"


def _seed(conn, **kw):
    rec = {"id": "e1", "cal_id": WORK, "title": "회의",
           "start_at": "2026-08-24T09:00:00+09:00",
           "end_at": "2026-08-24T10:00:00+09:00", "allday": 0,
           "location": "", "body": "", "category": "", "issue_id": None,
           "owned": 1, "etag": ""}
    rec.update(kw)
    calsync.upsert(conn, rec)
    return rec


def _conn():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", WORK)
    return conn


def test_창_안의_일정을_낸다():
    conn = _conn()
    _seed(conn)
    got = cal_source.events_in(conn, "2026-08-24", "2026-08-25")
    assert [e["id"] for e in got] == ["e1"]
    assert got[0]["src"] == "work"


def test_창_밖의_일정은_안_낸다():
    conn = _conn()
    _seed(conn)
    assert cal_source.events_in(conn, "2026-08-25", "2026-08-26") == []


def test_창_시작에서_끝나는_일정은_안_걸린다():
    conn = _conn()
    _seed(conn, id="e2", start_at="2026-08-23T09:00:00+09:00",
          end_at="2026-08-24T00:00:00+09:00")
    assert cal_source.events_in(conn, "2026-08-24", "2026-08-25") == []


def test_종일_일정의_끝은_배타적이다():
    # 구글의 종일 end 는 다음 날이다 — 08-24 종일은 [08-24, 08-25).
    conn = _conn()
    _seed(conn, id="e3", allday=1, start_at="2026-08-24", end_at="2026-08-25")
    assert [e["id"] for e in
            cal_source.events_in(conn, "2026-08-24", "2026-08-25")] == ["e3"]
    assert cal_source.events_in(conn, "2026-08-25", "2026-08-26") == []


def test_전용_캘린더가_아니면_personal_이다():
    conn = _conn()
    _seed(conn, id="p1", cal_id="someone@example.com", owned=0)
    got = cal_source.events_in(conn, "2026-08-24", "2026-08-25")
    assert [e["src"] for e in got] == ["personal"]


def test_소스_토글이_personal_을_끈다():
    conn = _conn()
    _seed(conn)
    _seed(conn, id="p1", cal_id="someone@example.com", owned=0)
    got = cal_source.events_in(conn, "2026-08-24", "2026-08-25",
                               sources=("work",))
    assert [e["id"] for e in got] == ["e1"]


def test_삭제_표시된_행은_안_낸다():
    conn = _conn()
    _seed(conn)
    conn.execute("UPDATE cal_event SET deleted=1 WHERE id='e1'")
    conn.commit()
    assert cal_source.events_in(conn, "2026-08-24", "2026-08-25") == []


def test_저장_주소는_id_로_만든다():
    conn = _conn()
    _seed(conn)
    assert cal_source.events_in(
        conn, "2026-08-24", "2026-08-25")[0]["url"] == "/calendar/event/e1"


def _issue(iid, **kw):
    r = {"id": iid, "title": f"이슈{iid}", "state": "open", "prio": "normal",
         "due": None, "today_on": None, "done_at": None, "promised": None,
         "pinned": 0, "rank": None}
    r.update(kw)
    return r


TODAY = "2026-08-24"
WIN = ("2026-08-01", "2026-09-01")


def test_기한이_지난_미완료는_오늘_칸에_선다():
    got = cal_source.issue_marks([_issue(1, due="2026-08-20")], TODAY, *WIN)
    assert [(m["date"], m["kind"]) for m in got] == [(TODAY, "roll")]


def test_롤오버는_원래_칸에_안_남는다():
    # 남으면 '따라온다' 가 아니라 '복제된다' 가 된다.
    got = cal_source.issue_marks([_issue(1, due="2026-08-20")], TODAY, *WIN)
    assert [m["date"] for m in got] == [TODAY]


def test_롤오버가_due_를_안_바꾼다():
    rows = [_issue(1, due="2026-08-20")]
    got = cal_source.issue_marks(rows, TODAY, *WIN)
    assert got[0]["due"] == "2026-08-20"      # 항목이 들고 다니는 값
    assert rows[0]["due"] == "2026-08-20"     # 입력 행도 그대로
    assert got[0]["overdue"] == 4


def test_완료는_done_at_칸에_고정되고_안_따라온다():
    got = cal_source.issue_marks(
        [_issue(1, state="done", due="2026-08-10", done_at="2026-08-12")],
        TODAY, *WIN)
    assert [(m["date"], m["kind"]) for m in got] == [("2026-08-12", "done")]


def test_완료인데_done_at_이_없으면_안_선다():
    # 설 자리가 없다 — 오늘로 끌고 오면 완료가 롤오버되는 셈이 된다.
    assert cal_source.issue_marks(
        [_issue(1, state="done", due="2026-08-10")], TODAY, *WIN) == []


def test_완료는_done_at_타임스탐프를_날짜로_잘라_낸다():
    # 실제 DB에서 done_at 은 타임스탐프("2026-08-12T19:03:14")인데,
    # 달력 격자는 날짜("2026-08-12")로 키를 잡는다. 생 타임스탐프를 쓰면
    # 어느 셀도 매칭할 수 없으므로, 날짜 부분만 뽑아야 한다.
    got = cal_source.issue_marks(
        [_issue(1, state="done", due="2026-08-10", done_at="2026-08-12T19:03:14")],
        TODAY, *WIN)
    assert [(m["date"], m["kind"]) for m in got] == [("2026-08-12", "done")]
    assert got[0]["date"] == "2026-08-12"  # 타임스탐프가 아닌 근 날짜


def test_미래_기한은_그_칸에_선다():
    got = cal_source.issue_marks([_issue(1, due="2026-08-28")], TODAY, *WIN)
    assert [(m["date"], m["kind"]) for m in got] == [("2026-08-28", "due")]


def test_처리_예정일이_있으면_그_칸에_한_번만_선다():
    got = cal_source.issue_marks(
        [_issue(1, due="2026-08-28", today_on="2026-08-26")], TODAY, *WIN)
    assert [(m["date"], m["kind"]) for m in got] == [("2026-08-26", "due")]
    assert got[0]["due"] == "2026-08-28"      # 기한은 블록 안에 함께 적힌다


def test_날짜가_아예_없으면_안_따라온다():
    # 따라올 날짜가 없다 — '마감 미지정' 트레이가 그 자리다.
    assert cal_source.issue_marks([_issue(1)], TODAY, *WIN) == []


def test_창_밖의_미래_기한은_안_낸다():
    assert cal_source.issue_marks(
        [_issue(1, due="2026-12-01")], TODAY, *WIN) == []


def test_창_밖의_지난_기한은_오늘_칸으로_들어온다():
    # 창 밖이어도 롤오버 대상이면 서야 한다 — 호출자가 넘기는 이유가 이것이다.
    got = cal_source.issue_marks([_issue(1, due="2026-05-01")], TODAY, *WIN)
    assert [m["date"] for m in got] == [TODAY]


def test_오늘_칸은_우선순위_순으로_선다():
    rows = [_issue(1, due="2026-08-20", prio="low"),
            _issue(2, due="2026-08-19", prio="high"),
            _issue(3, due="2026-08-18", pinned=1, prio="low")]
    got = cal_source.issue_marks(rows, TODAY, *WIN)
    assert [m["num"] for m in got] == [3, 2, 1]


def test_같은_우선순위면_오래된_기한이_위다():
    rows = [_issue(1, due="2026-08-20"), _issue(2, due="2026-08-18")]
    assert [m["num"] for m in cal_source.issue_marks(rows, TODAY, *WIN)] == [2, 1]


# ---- #162 6·7: 항목의 링크 키와 owned=0 × local: id 교차 ----

def test_항목은_저장_주소와_열기_주소와_필드를_들고_다닌다():
    got = cal_source.issue_marks([_issue(7, due="2026-08-28")], TODAY, *WIN)
    assert len(got) == 1
    m = got[0]
    assert m["url"] == "/issues/7/date"               # 드래그 저장 POST
    assert m["href"] == "/issues/7?back=/calendar"    # 탭으로 열기
    assert m["field"] == "due"


def test_남의_일정은_local_id_여도_되밀_대상이_아니다():
    # owned=0 가드가 id 형태보다 먼저다 — `local:` 접두어만 보고 '우리 것' 으로
    # 오인해 구글에 create 를 쏘면 남의 일정이 우리 캘린더에 복제된다.
    conn = _conn()
    _seed(conn, id="local:9", cal_id="someone@example.com", owned=0)
    conn.execute("UPDATE cal_event SET dirty=1 WHERE id='local:9'")
    conn.commit()
    assert [r["id"] for r in calsync.pending_push(conn)] == []
    assert calsync.mark_local_move(conn, "local:9",
                                   "2026-08-24T11:00:00+09:00",
                                   "2026-08-24T12:00:00+09:00") is False
