"""달력 저장 라우트 — 평문 계약·소유권 게이트·경로 파싱."""
import os
import re
import sys

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import cal_source  # noqa: E402
import calendar_page  # noqa: E402
import calsync  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def _seed(owned=1):
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, {
        "id": "e1", "cal_id": "cal-1", "title": "회의",
        "start_at": "2026-08-24T09:00:00+09:00",
        "end_at": "2026-08-24T10:00:00+09:00", "allday": 0, "location": "",
        "body": "", "category": "", "issue_id": None, "owned": owned,
        "etag": ""})
    return conn


def test_이동_저장은_평문_ok_다():
    _seed()
    code, body, loc = calendar_page.handle_event_move(
        _f(id="e1", start="2026-08-24T11:00:00+09:00",
           end="2026-08-24T12:00:00+09:00"))
    assert (code, body.strip(), loc) == (200, "ok", "")
    row = tracker.connect().execute(
        "SELECT start_at, dirty FROM cal_event WHERE id='e1'").fetchone()
    assert row["start_at"] == "2026-08-24T11:00:00+09:00" and row["dirty"] == 1


def test_남의_일정_이동은_거절한다():
    _seed(owned=0)
    code, body, _ = calendar_page.handle_event_move(
        _f(id="e1", start="2026-08-24T11:00:00+09:00",
           end="2026-08-24T12:00:00+09:00"))
    assert code == 400 and body.strip() != "ok"


def test_시각_형식이_아니면_거절한다():
    # 화면 밖에서 오는 POST 가 미러에 쓰레기를 넣지 못하게 한다.
    _seed()
    code, _, _ = calendar_page.handle_event_move(
        _f(id="e1", start="어제", end="오늘"))
    assert code == 400


def test_끝이_시작보다_이르면_거절한다():
    _seed()
    code, _, _ = calendar_page.handle_event_move(
        _f(id="e1", start="2026-08-24T12:00:00+09:00",
           end="2026-08-24T11:00:00+09:00"))
    assert code == 400


def test_빈_슬롯_작성은_로컬_행을_만든다():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    code, body, _ = calendar_page.handle_event_new(
        _f(day="2026-08-24", start="2026-08-24T14:00:00+09:00",
           end="2026-08-24T15:00:00+09:00"))
    assert (code, body.strip()) == (200, "ok")
    row = tracker.connect().execute(
        "SELECT id, owned, dirty FROM cal_event").fetchone()
    assert row["id"].startswith("local:") and row["owned"] == 1


def test_빈_슬롯_작성이_제목을_받으면_그대로_쓴다():
    """독립 리뷰 I5 — 화면이 드래그가 끝난 뒤 prompt 로 물어 실어 보내는
    제목. 저장 경로는 이미 이걸 받는다(`_one(form, "title")`) — 화면만
    안 물어봤을 뿐이었다."""
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calendar_page.handle_event_new(
        _f(day="2026-08-24", start="2026-08-24T14:00:00+09:00",
           end="2026-08-24T15:00:00+09:00", title="회의 준비"))
    row = tracker.connect().execute(
        "SELECT title FROM cal_event").fetchone()
    assert row["title"] == "회의 준비"


def test_빈_슬롯_작성에_제목이_없으면_placeholder_다():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calendar_page.handle_event_new(
        _f(day="2026-08-24", start="2026-08-24T14:00:00+09:00",
           end="2026-08-24T15:00:00+09:00"))
    row = tracker.connect().execute(
        "SELECT title FROM cal_event").fetchone()
    assert row["title"] == "(제목 없음)"


def test_전용_캘린더가_없으면_작성을_거절한다():
    tracker.connect()
    code, _, _ = calendar_page.handle_event_new(
        _f(day="2026-08-24", start="2026-08-24T14:00:00+09:00",
           end="2026-08-24T15:00:00+09:00"))
    assert code == 400


def test_삭제는_소유권_게이트를_지난다():
    _seed(owned=0)
    code, _, _ = calendar_page.handle_event_delete("e1", _f())
    assert code == 400
    assert tracker.connect().execute(
        "SELECT deleted FROM cal_event WHERE id='e1'").fetchone()["deleted"] == 0


def test_경로_파싱():
    assert calendar_page.parse_event_path("/calendar/event/move") == (None, "move")
    assert calendar_page.parse_event_path("/calendar/event/new") == (None, "new")
    assert calendar_page.parse_event_path(
        "/calendar/event/abc/delete") == ("abc", "delete")
    # 화면 스크립트는 번호를 `encodeURIComponent` 로 접어 보낸다 — 안 풀면 「지울 수 없는 일정」이 된다(이슈 #20680)
    assert calendar_page.parse_event_path("/calendar/event/local%3Aab12/delete") == ("local:ab12", "delete")
    assert calendar_page.parse_event_path("/calendar/nope") == (None, "")


def test_플러그인이_저장_라우트를_물고_있다():
    # 핸들러가 있어도 배선이 빠지면 화면에서만 죽는다 — pytest 가 그 자리를 본다(판 G: 콘솔이 아니라
    # google 플러그인의 POST 술어 행과 화면 어댑터가 문다).
    rows = {p.label for p in ghelpers.register().pages if p.method == "POST" and p.kind == "pred"}
    assert "/calendar/event/<id>/delete" in rows
    src = open(os.path.join(ghelpers.PLUGIN_DIR, "gscreens.py"), encoding="utf-8").read()
    for fn in ("handle_event_move", "handle_event_new", "handle_event_delete"):
        assert f"cp.{fn}" in src


def test_월_일_범위_밖_시각은_거절한다():
    # 리뷰 라운드 1 재현 — 문자 위치 검사는 월/일 유효성을 안 본다.
    _seed()
    code, _, _ = calendar_page.handle_event_move(
        _f(id="e1", start="2026-08-24T09:00:00+09:00",
           end="2026-99-99T09:00:00+09:00"))
    assert code == 400
    row = tracker.connect().execute(
        "SELECT end_at FROM cal_event WHERE id='e1'").fetchone()
    assert row["end_at"] == "2026-08-24T10:00:00+09:00"  # 원래 값 그대로


def test_분_뒤_쓰레기_꼬리는_거절한다():
    # 리뷰 라운드 1 재현 — 문자 위치 검사는 인덱스 16 이후를 안 본다.
    _seed()
    code, _, _ = calendar_page.handle_event_move(
        _f(id="e1", start="2026-08-24T09:00garbage<script>",
           end="2026-08-24T10:00:00+09:00"))
    assert code == 400
    row = tracker.connect().execute(
        "SELECT start_at FROM cal_event WHERE id='e1'").fetchone()
    assert row["start_at"] == "2026-08-24T09:00:00+09:00"  # 원래 값 그대로


def test_오프셋_없는_시각은_거절한다():
    # naive 값은 파싱은 되지만 cal_source._key() 의 s[:16] 비교에서
    # 엉뚱한 셀에 앉는다 — 파싱 성공과 저장 가능은 다른 질문이다.
    _seed()
    code, _, _ = calendar_page.handle_event_move(
        _f(id="e1", start="2026-08-24T11:00:00", end="2026-08-24T12:00:00"))
    assert code == 400


def test_Z_오프셋은_KST_벽시계로_정규화해_저장한다():
    _seed()
    code, body, _ = calendar_page.handle_event_move(
        _f(id="e1", start="2026-08-24T09:00:00Z",
           end="2026-08-24T10:00:00Z"))
    assert (code, body.strip()) == (200, "ok")
    row = tracker.connect().execute(
        "SELECT start_at, end_at FROM cal_event WHERE id='e1'").fetchone()
    assert row["start_at"] == "2026-08-24T18:00:00+09:00"
    assert row["end_at"] == "2026-08-24T19:00:00+09:00"


def test_다른_오프셋도_KST로_변환해_저장한다():
    _seed()
    code, body, _ = calendar_page.handle_event_move(
        _f(id="e1", start="2026-08-24T00:00:00+00:00",
           end="2026-08-24T01:00:00+00:00"))
    assert (code, body.strip()) == (200, "ok")
    row = tracker.connect().execute(
        "SELECT start_at, end_at FROM cal_event WHERE id='e1'").fetchone()
    assert row["start_at"] == "2026-08-24T09:00:00+09:00"
    assert row["end_at"] == "2026-08-24T10:00:00+09:00"


def test_plus09_00_요청은_그대로_왕복한다():
    # 하네스 자체 케이스(정규화가 기존 동작을 깨면 안 된다).
    _seed()
    code, body, _ = calendar_page.handle_event_move(
        _f(id="e1", start="2026-08-24T11:00:00+09:00",
           end="2026-08-24T12:00:00+09:00"))
    assert (code, body.strip()) == (200, "ok")
    row = tracker.connect().execute(
        "SELECT start_at, end_at FROM cal_event WHERE id='e1'").fetchone()
    assert row["start_at"] == "2026-08-24T11:00:00+09:00"
    assert row["end_at"] == "2026-08-24T12:00:00+09:00"


def test_이동은_길이_0을_막지_않는다():
    # handle_event_move 는 e == s(역전은 아닌 길이 0)를 거절하지 않는다 —
    # 기존 일정을 순간으로 접는 것은 드문 값일 뿐 저장을 막을 이유가 아니다.
    _seed()
    code, body, _ = calendar_page.handle_event_move(
        _f(id="e1", start="2026-08-24T11:00:00+09:00",
           end="2026-08-24T11:00:00+09:00"))
    assert (code, body.strip()) == (200, "ok")


def test_새_일정은_길이_0을_막는다():
    # handle_event_new 는 e == s 도 거절한다 — 아직 없는 일정을 만드는
    # 자리라 길이 0 은 애초에 의미가 없다(handle_event_move 와 다른 규칙).
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    code, _, _ = calendar_page.handle_event_new(
        _f(day="2026-08-24", start="2026-08-24T14:00:00+09:00",
           end="2026-08-24T14:00:00+09:00"))
    assert code == 400
    assert tracker.connect().execute(
        "SELECT COUNT(*) c FROM cal_event").fetchone()["c"] == 0


import json  # noqa: E402


def test_peek_payload_가_JSON_으로_실린다():
    _seed()
    conn = tracker.connect()
    evs = cal_source.events_in(conn, "2026-08-24", "2026-08-25")
    html = calendar_page.peek_data(evs)
    assert 'type="application/json"' in html and 'data-peek' in html
    raw = html.split(">", 1)[1].rsplit("<", 1)[0]
    assert json.loads(raw)["e1"]["title"] == "회의"


def test_peek_payload_는_HTML_로_안_샌다():
    # `</script>` 가 본문에 있으면 스크립트가 거기서 끊겨 페이지가 깨진다.
    _seed()
    conn = tracker.connect()
    conn.execute("UPDATE cal_event SET title='</script><b>x' WHERE id='e1'")
    conn.commit()
    evs = cal_source.events_in(conn, "2026-08-24", "2026-08-25")
    assert "</script><b>" not in calendar_page.peek_data(evs)


def test_이벤트_페이지가_JS_없이도_열린다():
    _seed()
    html = calendar_page.render_event_page("e1")
    assert "회의" in html and "/calendar/event/e1/delete" in html


def test_남의_일정_페이지엔_삭제_버튼이_없다():
    _seed(owned=0)
    html = calendar_page.render_event_page("e1")
    assert "/calendar/event/e1/delete" not in html


def test_없는_일정은_빈_화면이_아니라_사유를_낸다():
    tracker.connect()
    assert "없" in calendar_page.render_event_page("nope")


def test_back_목적지가_등재돼_있다():
    # 빠지면 `?back=` 이 조용히 버려진다(spec 함정) — 달력 블록 링크는 일정 보기(`/plan?view=…`)로 돌아온다(#2348 판 3).
    import issues
    assert issues.safe_back("/plan?view=week&off=1") == "/plan?view=week&off=1"
    assert issues.safe_back("/plan?view=month") == "/plan?view=month"


def test_이슈_링크는_인코딩된다():
    # 자매 삭제 링크가 encodeURIComponent 를 쓰는 것과 짝을 맞춘다(리뷰 지적
    # — issue_id 가 오늘 INTEGER 라 안전할 뿐, 계약으로 보장된 게 아니다).
    _seed()
    conn = tracker.connect()
    conn.execute("UPDATE cal_event SET issue_id=42 WHERE id='e1'")
    conn.commit()
    html = calendar_page.render_event_page("e1")
    assert "/issues/42?back=/plan" in html


def test_폴백_페이지_삭제_폼은_확인을_받는다():
    """독립 리뷰 I3 — 되돌릴 수 없는 쪽인데 확인이 없었다. C1(delete 의
    --json 오탈)이 고쳐진 지금은 확정 삭제가 실제로 구글까지 나간다."""
    _seed()
    html = calendar_page.render_event_page("e1")
    assert "/calendar/event/e1/delete" in html
    assert "confirm(" in html


def test_peek_JS_삭제도_확인을_받는다():
    assert "confirm(" in ui.PEEK_JS


def test_peek_JS_편집_버튼은_열기로_불린다():
    """독립 리뷰 I5 — 이 버튼은 이슈 상세를 여는 링크일 뿐 편집 폼이 아니다.
    '편집'이라 부르면 눌러도 아무 것도 안 바뀌는 화면에서 사용자가 자기
    손짓을 의심한다."""
    assert "textContent='열기'" in ui.PEEK_JS
    assert "textContent='편집'" not in ui.PEEK_JS


def test_종일_일정은_배타적_종료일을_고쳐_보여준다():
    # 구글의 종일 종료일은 배타적 다음날이라, 그대로 찍으면 하루짜리도
    # 이틀처럼 보인다(리뷰 지적: "중복된 날짜에 오프셋이 붙은 것처럼" 읽힌다).
    _seed()
    conn = tracker.connect()
    conn.execute("UPDATE cal_event SET allday=1, start_at='2026-08-24', "
                 "end_at='2026-08-25' WHERE id='e1'")
    conn.commit()
    html = calendar_page.render_event_page("e1")
    assert "2026-08-24 종일" in html
    assert "2026-08-25" not in html


def test_일_뷰가_생겼다():
    assert "day" in calendar_page.VIEWS
    s, e, a = calendar_page.window("day", "0", today="2026-08-24")
    assert (s.isoformat(), e.isoformat()) == ("2026-08-24", "2026-08-25")


def test_일_뷰_오프셋이_하루씩_민다():
    s, _, _ = calendar_page.window("day", "3", today="2026-08-24")
    assert s.isoformat() == "2026-08-27"


def test_주_일_뷰는_시간_그리드를_그린다():
    _seed()
    html = calendar_page.render_page(view_raw="day", today="2026-08-24")
    assert "timegrid" in html and "data-slotgrid" in html


def test_창_시작_전에_시작하는_종일_일정도_레인에_보인다():
    """Minor(독립 리뷰) — 종일 일정이 창 시작 **전**에 시작해 창 안까지
    걸치면, 레인 키가 `start_at[:10]`(창 밖 날짜) 이라 그 키의 레인
    자체가 없어(`cal_grid.time_grid` 는 실제로 그리는 날짜만 레인을 연다)
    조용히 안 그려졌다 — 헤더 집계(`n`)는 `evs` 를 그대로 세므로 그쪽은
    이미 맞고 화면만 어긋나 있었다. 주 창은 2026-08-24(월)~08-31."""
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, {
        "id": "allday1", "cal_id": "cal-1", "title": "창밖에서 시작",
        "start_at": "2026-08-20", "end_at": "2026-08-26", "allday": 1,
        "location": "", "body": "", "category": "", "issue_id": None,
        "owned": 1, "etag": ""})
    html = calendar_page.render_page(view_raw="week", off_raw="0",
                                     today="2026-08-24")
    assert "창밖에서 시작" in html
    assert 'data-cell="2026-08-24">' in html
    # 창의 첫 날 레인 안에 실려야 한다 — 다른 칸(예: 그 다음 날)에 잘못
    # 얹히면 이 문자열이 안 맞는다.
    first_lane = html.split('data-cell="2026-08-24">')[1].split(
        'data-cell="2026-08-25"')[0]
    assert "창밖에서 시작" in first_lane


def test_월_뷰는_배치판을_그대로_쓴다():
    # 폐기는 단계 4 다 — 여기서 걷어내면 되돌릴 자리가 없다.
    html = calendar_page.render_page(view_raw="month", today="2026-08-24")
    assert "calgrid" in html and "data-caldrag" in html


def test_소스_토글_기본은_넷_다_켜짐이다():
    # 독립 리뷰 I4 — `done`(완료 표시) 이 네 번째 토글로 늘었다. 기본은
    # 켜짐(spec §완료 고정 — "완료가 그 날에 남는 것이 이 판의 감각").
    assert calendar_page.sources_of("") == ("work", "personal", "issue", "done")


def test_소스_토글이_개인을_끈다():
    assert calendar_page.sources_of("work,issue") == ("work", "issue")


def test_모르는_소스는_버린다():
    assert calendar_page.sources_of("work,해킹") == ("work",)


def test_소스가_전부_꺼지면_기본으로_되돌린다():
    # 빈 화면을 주면 "고장났다" 로 읽힌다.
    assert calendar_page.sources_of(",") == ("work", "personal", "issue", "done")


def test_이슈_소스를_끄면_마크_약속_마일스톤_트레이가_전부_사라진다():
    """독립 리뷰 I4 — `sources` 가 예전엔 `cal_source.events_in` 하나에만
    닿아, `이슈` 알약을 꺼도 URL 과 알약 스타일만 바뀌고 화면은 그대로였다
    (실측: 화면이 고장난 것처럼 읽힌다)."""
    conn = tracker.connect()
    tracker.create(conn, "마감 이슈", due="2026-08-24", size="M")
    tracker.create(conn, "약속 이슈", promised="2026-08-24", size="M")
    tracker.create(conn, "미지정 이슈", size="M")
    pid = tracker.project_create(conn, "p9", "프로젝트 아홉")
    tracker.milestone_add(conn, pid, "이관 판", "2026-08-24")
    conn.close()

    # 주 뷰로 잰다 — 월 뷰엔 트레이가 없다(2026-09-02 사용자 요청). 마크·약속·
    # 마일스톤은 두 뷰가 같은 항목을 쓰므로 이 테스트가 재는 것은 안 바뀐다.
    html_on = calendar_page.render_page(view_raw="week", today="2026-08-24")
    assert "마감 이슈" in html_on and "약속 이슈" in html_on
    assert "이관 판" in html_on
    assert '<details class="card caltray fold-inline"' in html_on

    html_off = calendar_page.render_page(
        view_raw="week", today="2026-08-24", src_raw="work,personal")
    assert "마감 이슈" not in html_off
    assert "약속 이슈" not in html_off
    assert "이관 판" not in html_off
    assert '<details class="card caltray fold-inline"' not in html_off


def test_완료_토글을_끄면_완료_마크만_사라지고_마감은_남는다():
    """독립 리뷰 I4 — spec §완료 고정 규칙이 요구하는 네 번째 토글. 완료만
    끄고 마감·롤오버는 그대로 살아야 한다(양 상태 확인)."""
    conn = tracker.connect()
    tracker.create(conn, "펜딩건", due="2026-08-24", size="M")
    b = tracker.create(conn, "종료건", due="2026-08-20", size="M")
    tracker.update(conn, b, state="done")
    # done_at 은 tracker.update 가 실제 벽시계로 찍는다(시한폭탄 수리,
    # 2026-09-07) — 이 테스트가 재는 것은 완료 토글의 온/오프이지 완료
    # 시각이 아니므로, 아래 렌더 창(월 뷰 today=2026-08-24) 안의 고정
    # 시각으로 덮어써 실제 날짜와 무관하게 만든다.
    conn.execute("UPDATE issue SET done_at=? WHERE id=?",
                 ("2026-08-20T09:00:00", b))
    conn.commit()
    conn.close()

    html_on = calendar_page.render_page(view_raw="month", today="2026-08-24")
    assert "펜딩건" in html_on and "종료건" in html_on

    html_off = calendar_page.render_page(
        view_raw="month", today="2026-08-24", src_raw="work,personal,issue")
    assert "펜딩건" in html_off
    assert "종료건" not in html_off


def test_기한_지난_미완료가_오늘_칸에_선다():
    conn = tracker.connect()
    tracker.create(conn, "밀린 일", due="2026-08-01", size="M")
    html = calendar_page.render_page(view_raw="month", today="2026-08-24")
    assert "밀린 일" in html or "지남" in html


def test_칸을_누르면_그_날_일_뷰로_간다():
    # Outlook 의 "N개 더 보기" 자리다 — 넘치는 칸을 펴는 진입로가 있어야 한다.
    html = calendar_page.render_page(view_raw="month", today="2026-08-24")
    assert "view=day&amp;off=" in html or "view=day&off=" in html


def test_넓은_화면_사이드에_미니_달력이_있다():
    html = calendar_page.render_page(view_raw="day", today="2026-08-24")
    assert "calmini" in html


def test_미니_달력이_오늘을_표시한다():
    html = calendar_page.render_page(view_raw="day", today="2026-08-24")
    assert "mini today" in html or 'class="today"' in html


def test_뷰_전환에_일이_있다():
    html = calendar_page.render_page(view_raw="month", today="2026-08-24")
    assert "view=day" in html


def test_반응형_2단_규약이_CSS_에_있다():
    """문턱을 **규칙 문자열**로 잰다 — `"1600px" in css` 로 재면 주석이
    통과시킨다. 실제로 그랬다: 문턱을 1100→1600 으로 옮긴 커밋에서 옛 주석에
    남은 `1100px` 글자가 이 단언을 초록으로 지나가게 했고(이슈 #167 독립 리뷰
    C-1), 이 화면의 반응형 계약을 붙드는 유일한 그물이 그렇게 무증거가 됐다.

    이슈 #240 D 가 3단을 2단으로 줄였다 — 트레이가 우측 20rem **열**에서 그리드
    아래 전폭 **행**(`grid-column:1/-1`)이 되어, 700~1600 구간의 `.calshell` 은
    기본 1열과 같아졌다(그래서 700 규칙은 없다 — 있으면 no-op 이 규약처럼
    읽힌다). 남은 문턱은 미니 달력이 켜지는 1600 하나다."""
    import re
    from helpers import css_rule
    css = calendar_page._CSS + __import__("cal_grid").CSS
    assert ("@media (min-width:1600px){.calshell{grid-template-columns:"
            "14rem minmax(0,1fr)}") in css
    assert "@media (min-width:700px){.calshell{" not in css
    assert "@media (min-width:1100px){.calshell{" not in css
    # 트레이 열의 흔적(20rem 트랙·빈 열을 되접던 :not(:has)) 이 남지 않는다
    for body in re.findall(r"\.calshell[^{]*\{([^}]*)\}", calendar_page._CSS):
        assert "20rem" not in body, body
    assert ".calshell:not(:has(.caltray))" not in css
    assert "grid-column:1/-1" in css_rule(calendar_page._CSS, ".caltray")


def test_calshell_의_유연_트랙은_최소값이_0_이다():
    """`1fr` 은 `minmax(auto,1fr)` 이라 트랙 최소값이 **그 칸 내용의
    min-content** 다. 트레이 칩은 `white-space:nowrap` 이라 제목 한 줄이 통째로
    트랙 하한이 되고, 같은 트랙에 선 `.calmain` 이 거기까지 늘어난다 — 폰 390 에서
    `.calshell` 370 인데 `.calmain`·`.caltray` 가 나란히 484 였다(이슈 #172).

    **실측으로 배제한 레버 넷은 전부 칩·본판 쪽이었다**(`.calmain{min-width:0}` ·
    `.caltray .ev{min-width:0}` · `.trayrow>*{min-width:0}` · 조합). 항목 쪽이
    원리적으로 불가한 건 아니다 — `.caltray` **본체**에 건 `min-width:0` 은
    그리드 항목의 자동 최소값을 0 으로 내려 규격상 듣고, 같은 처방의 선례가 이
    저장소에 이미 있다(`cal_grid.py` 의 `.alllane>div{min-width:0}`). 실제로
    그 줄도 두 번째 겹으로 넣어 뒀다. **그물을 트랙 선언에 두는 이유는 그쪽이
    정본이기 때문이다**: 항목 쪽 레버는 그 항목 하나만 막아, 형제가 하나 더
    붙거나 본판이 안 접히는 자식을 얻는 날 다시 뚫린다.

    두 선언(1·2열 — #240 D 전엔 셋)을 낱개 문자열로 재지 않고 **모든 `.calshell`
    선언을 훑는 이유**는 열 구성이 하나 더 붙는 날 그 새 선언만 조용히 `1fr` 로
    남는 것을 잡기 위해서다. 서식은 정규화하고 잰다 — `minmax(0, 1fr)`(공백)·
    `minmax(0px,1fr)` 은 **둘 다 올바른 CSS 라 빨개지면 안 된다**."""
    import re
    decls = re.findall(r"\.calshell\{([^}]*)\}", calendar_page._CSS)
    assert len(decls) >= 2, f"`.calshell` 선언이 {len(decls)}건뿐이다"
    for body in decls:
        m = re.search(r"grid-template-columns:([^;}]*)", body)
        if not m:
            continue
        tracks = re.sub(r"\s+", "", m.group(1))
        assert "1fr" in tracks, f"유연 트랙이 없다: {tracks}"
        assert re.search(r"(?<!minmax\(0,)(?<!minmax\(0px,)1fr", tracks) is None, (
            f"트랙 최소값이 안 열렸다(맨 `1fr`) — {tracks}")


def test_레일_문턱이_세_파일에서_같다():
    """1180/1280 은 `ui.CSS`(레일)·`plan._CSS`(간트 라벨)·`calendar_page._CSS`
    (시간 그리드 여백) 세 곳에 흩어진 매직 넘버다. 한 곳만 옮기면 나머지가
    조용히 어긋나 — 레일은 섰는데 간트 라벨만 폰 폭으로 남는 식이다. CSS 에는
    미디어 쿼리를 담을 변수가 없으니 그물로 묶는다."""
    import re
    import plan
    import ui
    rail = "@media (min-width:1180px)"
    for name, css in (("ui.CSS", ui.CSS), ("plan._CSS", plan._CSS),
                      ("calendar_page._CSS", calendar_page._CSS)):
        assert rail in css, f"{name} 에 레일 문턱 {rail} 이 없다"
    # ui 와 plan 은 넓은 데스크탑 단(1280)도 함께 쓴다
    for name, css in (("ui.CSS", ui.CSS), ("plan._CSS", plan._CSS)):
        assert "@media (min-width:1280px)" in css, f"{name} 에 1280 단이 없다"
    # 데스크탑 판에 1024 미만 문턱이 새로 생기면 폰이 끌려온다. **미디어 쿼리
    # 안의 값만** 센다 — `min-width` 는 flex 항목에도 쓰여(`.searchbar input`
    # 등) 그것까지 세면 그물이 제 코드에 걸린다.
    for name, css in (("ui.CSS", ui.CSS), ("plan._CSS", plan._CSS),
                      ("calendar_page._CSS", calendar_page._CSS)):
        for w in re.findall(r"@media \(min-width:(\d+)px", css):
            assert int(w) >= 700, f"{name} 의 @media {w}px 문턱이 너무 낮다"


def test_약속만_있는_이슈는_사라지지_않는다():
    # 리뷰 Ruling 1 — issue_marks() 는 promised kind 를 안 낸다. 마감이
    # 없고 약속만 있는 이슈가 갈아끼우기 뒤에도 화면에 남는지 고정한다.
    #
    # round 2 리뷰(finding 1) — "약속만" in html 만으로는 그물이 아니었다.
    # 이 이슈는 due 가 없어 "마감 미지정" 트레이(_ev, kind="due" → 클래스
    # ev-du)에도 뜨므로, issue_items() 를 [] 로 스텁해 Ruling 1 을 통째로
    # 되돌려도(=약속 경로 전체 삭제) 트레이가 여전히 "약속만"을 낸다 —
    # 그 상태로도 이 단언은 통과했다. **달력 칸의 약속(●) 블록 자체**
    # (`class="ev ev-pm"`)로 좁혀서, 다른 컴포넌트가 대신 답할 수 없게 한다.
    conn = tracker.connect()
    tracker.create(conn, "약속만", promised="2026-08-24", size="M")
    html = calendar_page.render_page(view_raw="month", today="2026-08-24")
    assert 'class="ev ev-pm"' in html


def test_밀린_순서가_우선순위를_따른다():
    # 리뷰 Ruling 3 — by_day 가 issue_marks 의 정렬(핀·우선순위·손순서)을
    # 번호순으로 다시 섞으면 안 된다. 번호가 큰 쪽을 pinned 로 만들어 앞에
    # 세우면, 정렬이 살아 있을 때만 초록이다.
    conn = tracker.connect()
    tracker.create(conn, "먼저 만든 밀린 일", due="2026-08-01", size="M")
    i2 = tracker.create(conn, "핀 꽂은 밀린 일", due="2026-08-01", size="M")
    conn.execute("UPDATE issue SET pinned=1 WHERE id=?", (i2,))
    conn.commit()
    html = calendar_page.render_page(view_raw="month", today="2026-08-24")
    assert html.index("핀 꽂은 밀린 일") < html.index("먼저 만든 밀린 일")


def test_완료_이슈가_완료일_칸에_취소선으로_남는다():
    # round 2 리뷰(finding 1) — "ev-done" 맨 문자열은 CSS 규칙(`.ev-done{...}`)
    # 과 범례가 늘 실어 나르므로 완료 항목을 걸러도 계속 통과했다. DOM 요소의
    # class 속성값(`class="ev ev-done"`)으로 좁혀 실제 블록 렌더를 잰다.
    conn = tracker.connect()
    iid = tracker.create(conn, "끝난 일", due="2026-08-10", size="M")
    conn.execute("UPDATE issue SET state='done', done_at=? WHERE id=?",
                 ("2026-08-24T09:00:00", iid))
    conn.commit()
    html = calendar_page.render_page(view_raw="month", today="2026-08-24")
    assert "끝난 일" in html and 'class="ev ev-done"' in html


def test_GET_calendar_event_라우트가_플러그인에_있다():
    assert ghelpers.page_fn("GET", "/calendar/event/") is not None     # 접두 행
    src = open(os.path.join(ghelpers.PLUGIN_DIR, "gscreens.py"), encoding="utf-8").read()
    assert "cp.render_event_page" in src


# ------------------------------------------- 이슈 #189 8항 — 달력 개선


def test_뷰_나눔은_머리_줄에_묶이고_오늘은_상시다():
    """버튼 정렬(8항) — 월|주|일|간트는 화면 머리 줄의 나눔 단추 무리(`plan.view_bar` 의 `wf-seg`, #2348 판 3)이고
    조작 줄에는 나눔이 없다. `오늘` 은 off=0 에도 선다(조건부로 사라지면 버튼 줄이 뷰마다 접혔다 펴진다).
    제자리에선 앞·뒤 clamp 와 같은 흐린 꼴(`dead`)로 '눌러도 그대로'를 말한다."""
    html = calendar_page.render_page(view_raw="month", today="2026-08-24")
    seg = html[html.index('class="chips wf-seg"'):]
    seg = seg[:seg.index("</div>")]
    assert re.findall(r'data-seg="([^"]+)"', seg) == ["month", "week", "day", "gantt"]
    assert 'class="cseg"' not in html
    # 오늘은 아이콘만(`today`, 단추 규칙 #20278 어긋남 21) — 이름은 aria-label·툴팁이고 보이는 글은 없다
    today_a = [a for a in html.split("<a ") if 'aria-label="오늘"' in a][0]
    assert "dead" in today_a.split(">")[0] and ">today</span></a>" in today_a and 'data-tip="오늘"' in today_a
    assert ">오늘</a>" not in html
    # 이동한 창에서는 살아 있는 버튼이다
    html2 = calendar_page.render_page(view_raw="month", off_raw="2",
                                      today="2026-08-24")
    today_a2 = [a for a in html2.split("<a ") if 'aria-label="오늘"' in a][0]
    assert "dead" not in today_a2.split(">")[0]


def test_빈_view_는_마지막_뷰를_기억한다():
    """주/월 선택 유지(8항) — 나눔 단추(`remember=1`)의 `view=` 만 `plan.view` 로
    저장되고, 빈 값은 그 설정으로 열린다. 사이드바에서 /plan 맨 링크로
    들어와도 월로 쓰던 사람이 기본 보기로 떨어지지 않는다(판 3 — 옛 `cal.view`, 기억이 없을 때 기본은 「주」)."""
    import plan
    calendar_page.render_page(view_raw="month", remember_raw="1",
                              today="2026-08-24")
    conn = tracker.connect()
    assert tracker.setting_get(conn, plan.VIEW_KEY, "") == "month"
    conn.close()
    html = calendar_page.render_page(view_raw="", today="2026-08-24")
    assert 'data-view="month"' in html
    # 나눔 단추 자신이 표식을 실어 나른다 — 빠지면 저장 경로가 통째로 죽는다
    assert "remember=1" in html


def test_기억이_없으면_주_보기로_열리고_옛_cal_view_는_읽는다():
    """기억이 없을 때 빈 `view` 의 기본은 「주」다(옛 「월」 — 판단 16). 옛 `cal.view` 저장값은 읽기만 한다 —
    데스크톱 기억이 이어진다. 새 열쇠(`plan.view`)가 있으면 그쪽이 이긴다."""
    import plan
    html = calendar_page.render_page(view_raw="", today="2026-08-24")
    assert 'data-view="week"' in html
    conn = tracker.connect()
    tracker.setting_set(conn, plan.LEGACY_VIEW_KEY, "day")
    conn.close()
    assert 'data-view="day"' in calendar_page.render_page(view_raw="", today="2026-08-24")
    conn = tracker.connect()
    tracker.setting_set(conn, plan.VIEW_KEY, "month")
    conn.close()
    assert 'data-view="month"' in calendar_page.render_page(view_raw="", today="2026-08-24")


def test_드릴인은_뷰_선호를_덮지_않는다():
    """독립 리뷰 Important 1 — 날짜 숫자("하루 보기")·미니 달력의 view=day 는
    remember 표식이 없어 저장하지 않는다. 넘친 칸을 잠깐 편 것이 기본 뷰를
    day 로 덮으면 8항 목표(뷰 유지)의 정반대 회귀다."""
    import plan
    conn = tracker.connect()
    tracker.setting_set(conn, plan.VIEW_KEY, "week")
    conn.close()
    calendar_page.render_page(view_raw="day", today="2026-08-24")
    conn = tracker.connect()
    assert tracker.setting_get(conn, plan.VIEW_KEY, "") == "week"
    conn.close()


def test_이슈_블록_옆에_완료_토글이_선다():
    """Outlook 플래그 대응(8항) — 열린 이슈 블록 옆 ✓ 폼이 기존
    `POST /issues/<id>/state` 로 나가고, back 이 지금 창을 실어 나른다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "할 일", due="2026-08-26", size="M")
    conn.commit()
    html = calendar_page.render_page(token="T", view_raw="month",
                                     today="2026-08-24")
    assert '<div class="evwrap">' in html
    assert f'action="/issues/{iid}/state"' in html
    assert 'name="state" value="done"' in html
    assert 'name="back" value="/plan?view=month&amp;off=0"' in html


def test_완료_블록은_재개_토글을_단다():
    conn = tracker.connect()
    iid = tracker.create(conn, "끝난 일", due="2026-08-10", size="M")
    conn.execute("UPDATE issue SET state='done', done_at=? WHERE id=?",
                 ("2026-08-24T09:00:00", iid))
    conn.commit()
    html = calendar_page.render_page(token="T", view_raw="month",
                                     today="2026-08-24")
    assert 'name="state" value="open"' in html and '>undo</span>' in html   # 글리프 ↺ 대신 MSR(이슈 #2308 판 3)


def test_토큰_없으면_토글이_없다():
    """트레이·비로그인 렌더 — token 이 빈 호출은 지금 모양 그대로다."""
    conn = tracker.connect()
    tracker.create(conn, "할 일", due="2026-08-26", size="M")
    conn.commit()
    html = calendar_page.render_page(view_raw="month", today="2026-08-24")
    # CSS 규칙은 늘 실리므로 DOM 사용처(class 속성값)로 좁혀 잰다 —
    # test_완료_이슈…의 ev-done 그물과 같은 논거.
    assert 'class="evwrap"' not in html and 'class="evtog"' not in html


def test_마일스톤_블록엔_토글이_없다():
    """num=0(이슈 아님) — 상태 전이 주소 자체가 없다."""
    it = {"kind": "ms", "date": "2026-08-24", "short": "출시", "num": 0,
          "title": "출시", "text": "", "href": "", "url": "", "field": "due",
          "mid": "1"}
    html = calendar_page._ev(it, token="T", back="/plan?view=month&off=0")
    assert "evtog" not in html


def test_종일_레인_제목은_한_줄_말줄임이다():
    """제목 줄바꿈 블록(칸 100px 이상)은 걷었다 — 레인이 여러 줄로 자라면
    아래 시간 그리드가 밀린다. 죽은 규칙(.calgrid.week .ev 줄바꿈)도 함께
    떠났다."""
    import cal_grid
    import re
    # 블록(`.ev`) 규칙만 본다 — 범례 손짓 안내(`.khint`)는 좁은 창에서 접혀야 한다(#20317 확인 3회차)
    for css in (cal_grid.CSS, calendar_page._CSS):
        for sel, body in re.findall(r"([^{}]*)\{([^{}]*)\}", css):
            if ".ev" in sel:
                assert "white-space:normal" not in body, sel


# ── 달력 빈 칸 이슈 등록(이슈 #214) ─────────────────────────────────────

def test_이슈등록_제목은_필수다():
    code, body, _ = calendar_page.handle_issue_new(_f(due="2026-09-01"))
    assert code == 400 and "제목" in body
    code, body, _ = calendar_page.handle_issue_new(
        _f(title="   ", due="2026-09-01"))
    assert code == 400


def test_이슈등록_날짜_형식_검증():
    code, body, _ = calendar_page.handle_issue_new(
        _f(title="달력 등록", due="2026-13-99"))
    assert code == 400 and "날짜 형식" in body


def test_월_칸은_마감만_채운다():
    code, body, _ = calendar_page.handle_issue_new(
        _f(title="월 칸 등록", due="2026-09-01"))
    assert code == 200 and body.startswith("ok #")
    iid = int(body.split("#")[1].split()[0])
    conn = tracker.connect()
    row = tracker.get(conn, iid)
    assert row["title"] == "월 칸 등록" and row["due"] == "2026-09-01"
    n = conn.execute("SELECT COUNT(*) c FROM cal_event WHERE issue_id=?",
                     (iid,)).fetchone()["c"]
    conn.close()
    assert n == 0                       # 시간 없이 왔으면 일정은 안 만든다


def test_시간_칸은_슬롯_일정을_이슈에_연결한다():
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    conn.close()
    code, body, _ = calendar_page.handle_issue_new(
        _f(title="시간 칸 등록", due="2026-09-01",
           start="2026-09-01T10:00:00+09:00", end="2026-09-01T11:00:00+09:00"))
    assert code == 200 and body.startswith("ok #") and "캘린더" not in body
    iid = int(body.split("#")[1].split()[0])
    conn = tracker.connect()
    ev = conn.execute("SELECT * FROM cal_event WHERE issue_id=?",
                      (iid,)).fetchone()
    conn.close()
    assert ev is not None and ev["id"].startswith("local:")
    assert ev["start_at"] == "2026-09-01T10:00:00+09:00"
    assert ev["title"] == "시간 칸 등록"


def test_전용_캘린더_없으면_이슈만_등록하고_알린다():
    code, body, _ = calendar_page.handle_issue_new(
        _f(title="캘린더 없음", due="2026-09-01",
           start="2026-09-01T10:00:00+09:00", end="2026-09-01T11:00:00+09:00"))
    assert code == 200 and body.startswith("ok #")
    assert "전용 캘린더가 없어" in body   # 부분 성공을 정직하게
    iid = int(body.split("#")[1].split()[0])
    conn = tracker.connect()
    assert tracker.get(conn, iid) is not None
    n = conn.execute("SELECT COUNT(*) c FROM cal_event WHERE issue_id=?",
                     (iid,)).fetchone()["c"]
    conn.close()
    assert n == 0


def test_이슈등록_시각_검증은_이벤트와_같다():
    code, body, _ = calendar_page.handle_issue_new(
        _f(title="역전", due="2026-09-01",
           start="2026-09-01T11:00:00+09:00", end="2026-09-01T10:00:00+09:00"))
    assert code == 400 and "이르거나" in body
    code, body, _ = calendar_page.handle_issue_new(
        _f(title="naive", due="2026-09-01",
           start="2026-09-01T10:00:00", end="2026-09-01T11:00:00"))
    assert code == 400 and "시각 형식" in body


def test_달력_페이지에_등록_팝오버가_실린다():
    html = calendar_page.render_page(token="tok")
    assert 'id="ci-pop"' in html
    assert "/calendar/issue/new" in html


def test_이슈등록_날짜는_정규형으로_편다():
    # 3.11+ fromisoformat 은 '20260901' 도 통과 — 저장 전 재직렬화(리뷰 Minor)
    code, body, _ = calendar_page.handle_issue_new(
        _f(title="basic format", due="20260901"))
    assert code == 200
    iid = int(body.split("#")[1].split()[0])
    conn = tracker.connect()
    assert tracker.get(conn, iid)["due"] == "2026-09-01"
    conn.close()


def test_이슈_삭제가_연결_일정을_정리한다():
    # 시안 라운드 실보고 — 이슈를 지워도 슬롯 일정이 달력에 고아로 남았다.
    conn = tracker.connect()
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    conn.close()
    code, body, _ = calendar_page.handle_issue_new(
        _f(title="삭제 연쇄", due="2026-09-02",
           start="2026-09-02T10:00:00+09:00", end="2026-09-02T11:00:00+09:00"))
    assert code == 200
    iid = int(body.split("#")[1].split()[0])
    conn = tracker.connect()
    calsync.upsert(conn, {
        "id": "gsync-1", "cal_id": "cal-1", "title": "동기화된 소유",
        "start_at": "2026-09-03T10:00:00+09:00",
        "end_at": "2026-09-03T11:00:00+09:00", "allday": 0, "location": "",
        "body": "", "category": "", "issue_id": iid, "owned": 1, "etag": "e1"})
    calsync.upsert(conn, {
        "id": "gother-1", "cal_id": "cal-1", "title": "남이 만든 행",
        "start_at": "2026-09-04T10:00:00+09:00",
        "end_at": "2026-09-04T11:00:00+09:00", "allday": 0, "location": "",
        "body": "", "category": "", "issue_id": iid, "owned": 0, "etag": "e2"})
    tracker.delete(conn, iid)
    rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM cal_event")}
    conn.close()
    assert not any(k.startswith("local:") for k in rows)   # local: 은 행 삭제
    assert rows["gsync-1"]["deleted"] == 1 and rows["gsync-1"]["dirty"] == 1
    assert rows["gother-1"]["deleted"] == 0                # 남의 행은 못 지운다
    assert rows["gother-1"]["issue_id"] is None            # 연결만 푼다


# ── 일정 상세의 이슈 참조 링크(이슈 #715 작업 6) ────────────────────────
#
# 구글에서 내려온 일정 제목·본문은 자유 문장이다 — 「#N 회의」 가 글자로만
# 남으면 그 이슈로 가는 길이 없다.

def test_event_page_links_existing_refs_only():
    conn = tracker.connect()
    iid = tracker.create(conn, "기준", size="M")
    gone = iid + 9999
    tracker.setting_set(conn, "cal.work_id", "cal-1")
    calsync.upsert(conn, {
        "id": "e9", "cal_id": "cal-1", "title": f"#{iid} 점검 회의",
        "start_at": "2026-08-24T09:00:00+09:00",
        "end_at": "2026-08-24T10:00:00+09:00", "allday": 0, "location": "",
        "body": f"안건 #{iid} · 보류 #{gone}", "category": "",
        "issue_id": None, "owned": 1, "etag": ""})
    conn.commit()
    conn.close()
    html = calendar_page.render_event_page("e9", "tok")
    assert f'<a href="/issues/{iid}">#{iid}</a>' in html
    assert f"/issues/{gone}" not in html
    assert f"#{gone}" in html


def test_오늘_단추는_아이콘만이고_폰_이_화면_칸이_대신_누른다():
    """단추 규칙 #20278 어긋남 21 — 오늘은 `today` 아이콘만이라 폰의 떠 있는 메뉴 「이 화면」에 글자 칸이 있어야 한다.
    칸은 본문 단추의 `data-pact` 를 대신 누르므로 둘이 같은 이름이어야 한다."""
    html = calendar_page.render_page(view_raw="month", today="2026-08-24")
    assert 'data-pact="cal-today"' in html and 'data-fab-pact="cal-today"' in html
    cell = html[html.index('data-fab-pact="cal-today"'):]
    assert ">오늘</span>" in cell[:cell.index("</button>")]
