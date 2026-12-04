"""일정 화면(이슈 #49) — 예측 엔진·생애주기·편성 조작·진단·라우팅."""
import datetime
import re

import console
import issues
import plan
from helpers import css_rule as _rule
import pytest
import tracker


@pytest.fixture(autouse=True)
def _pin_row_clock(monkeypatch):
    """행의 접수·갱신·완료 시각을 창 안 고정 시각에 못 박는다.

    이 파일은 `today="2026-08-16"` 으로 그리는데(창 08-03 ~ 09-14 미포함) 행의
    시각은 `tracker._now()` 실시간이었다 — 달력이 09-14 에 닿자 완료 막대가
    창 밖으로 떨어져 `test_finished_rows_are_marked_beyond_the_bar_colour` 가
    코드 변경 0건으로 red 가 됐다(2026-09-14, 머지 큐 370 정지). 시계를
    박아야 "오늘" 과 행 시각의 거리가 날짜에 흔들리지 않는다."""
    monkeypatch.setattr(tracker, "_now", lambda: "2026-08-14T10:00:00")


def _conn():
    return tracker.connect()


def _mk(conn, title="t", **kw):
    return tracker.create(conn, title, size=kw.pop("size", "M"), **kw)


D = datetime.date.fromisoformat


# ── 창·근무일 산술 ───────────────────────────────────────────────────────

def test_window_starts_last_monday_42_days():
    start, end = plan.window("2026-08-16")     # 일요일
    assert start == D("2026-08-03")            # 지난주 월요일
    assert (end - start).days == 42


def test_workday_to_cal_skips_weekend():
    base = D("2026-08-14")                     # 금요일
    assert plan.workday_to_cal(base, 0.5) == 0.5
    assert plan.workday_to_cal(base, 1.0) == 3.0   # 월요일(주말 이틀 건넘)


def test_workday_span_boundary_pulls_back_to_worked_day():
    base = D("2026-08-14")                     # 금요일
    a, b = plan.workday_span(base, 0.0, 1.0)
    assert (a, b) == (0.0, 1.0)                # 금요일 하루 — 주말을 안 덮는다
    a, b = plan.workday_span(base, 1.0, 1.5)
    assert (a, b) == (3.0, 3.5)                # 월요일 오전


def test_finish_date_lands_on_last_worked_day():
    base = D("2026-08-14")                     # 금
    assert plan.finish_date(base, 1.0) == D("2026-08-14")
    assert plan.finish_date(base, 1.5) == D("2026-08-17")   # 월
    assert plan.finish_date(base, 0.0) == base


# ── 예측 엔진 ───────────────────────────────────────────────────────────

def test_forecast_cascades_in_order():
    items = [{"id": 1, "size": "M", "plan_days": None},
             {"id": 2, "size": "M", "plan_days": None}]
    f = plan.forecast(items, cap=2.0)
    assert f[0]["w0"] == 0.0 and f[0]["w1"] == 0.5
    assert f[1]["w0"] == 0.5 and f[1]["w1"] == 1.0


def test_forecast_manual_days_beats_size():
    items = [{"id": 1, "size": "S", "plan_days": 3.0}]
    f = plan.forecast(items, cap=2.0)
    assert f[0]["dur"] == 3.0                  # 수동 기간이 자동 계산을 이긴다


def test_forecast_size_effort_and_default():
    items = [{"id": 1, "size": "L", "plan_days": None},
             {"id": 2, "size": None, "plan_days": None}]
    f = plan.forecast(items, cap=2.0)
    assert f[0]["dur"] == 1.0                  # L=2일감 / cap2
    assert f[1]["dur"] == 0.5                  # 미지정=M


def test_cap_float_clamps_and_defaults():
    assert plan.cap_float("") == plan.CAP_DEFAULT
    assert plan.cap_float("abc") == plan.CAP_DEFAULT
    assert plan.cap_float("0") == plan.CAP_MIN
    assert plan.cap_float("999") == plan.CAP_MAX


def test_deadline_of_prefers_earlier():
    assert plan.deadline_of({"due": "2026-09-01",
                             "promised": "2026-08-20"}) == "2026-08-20"
    assert plan.deadline_of({"due": None, "promised": None}) is None


# ── 진단(순수 함수) ─────────────────────────────────────────────────────

def test_similar_pairs_finds_near_duplicate_titles():
    rows = [{"id": 1, "title": "웹탑 매니저 연동 교육 액션 4건",
             "parent_id": None},
            {"id": 2, "title": "웹탑 매니저 연동 교육 액션 2건",
             "parent_id": None},
            {"id": 3, "title": "완전히 다른 주제", "parent_id": None}]
    pairs = plan.similar_pairs(rows)
    assert len(pairs) == 1
    assert {pairs[0][1]["id"], pairs[0][2]["id"]} == {1, 2}


def test_similar_pairs_skips_chained():
    rows = [{"id": 1, "title": "같은 제목 하나", "parent_id": None},
            {"id": 2, "title": "같은 제목 하나", "parent_id": 1}]
    assert plan.similar_pairs(rows) == []


def test_prefix_groups_two_or_more():
    rows = [{"title": "[분산DB] A"}, {"title": "[분산DB] B"},
            {"title": "[혼자] C"}, {"title": "접두 없음"}]
    g = plan.prefix_groups(rows)
    assert list(g) == ["분산DB"] and len(g["분산DB"]) == 2


def test_stale_rows_by_updated():
    rows = [{"updated": "2026-01-01T00:00:00"},
            {"updated": "2026-08-15T00:00:00"}]
    assert plan.stale_rows(rows, today="2026-08-16") == [rows[0]]


# ── 저장(tracker) ───────────────────────────────────────────────────────

def test_started_at_stamped_on_first_doing_only():
    conn = _conn()
    iid = _mk(conn)
    assert tracker.get(conn, iid)["started_at"] is None
    tracker.update(conn, iid, state="doing")
    first = tracker.get(conn, iid)["started_at"]
    assert first
    tracker.update(conn, iid, state="hold")
    tracker.update(conn, iid, state="doing")   # 재전이 — 원래 착수를 안 덮는다
    assert tracker.get(conn, iid)["started_at"] == first
    conn.close()


def test_set_sched_validates_mode():
    conn = _conn()
    iid = _mk(conn)
    assert tracker.set_sched(conn, iid, "off") is True
    assert tracker.get(conn, iid)["sched"] == "off"
    assert tracker.set_sched(conn, iid, "") is True
    assert tracker.set_sched(conn, iid, "weird") is False
    conn.close()


def test_set_plan_days_range_and_clear():
    conn = _conn()
    iid = _mk(conn)
    assert tracker.set_plan_days(conn, iid, 2.5) is True
    assert tracker.get(conn, iid)["plan_days"] == 2.5
    assert tracker.set_plan_days(conn, iid, None) is True
    assert tracker.get(conn, iid)["plan_days"] is None
    assert tracker.set_plan_days(conn, iid, 0.1) is False
    assert tracker.set_plan_days(conn, iid, 99) is False
    assert tracker.set_plan_days(conn, iid, "abc") is False
    conn.close()


def test_sched_and_plan_days_do_not_touch_updated():
    conn = _conn()
    iid = _mk(conn)
    before = tracker.get(conn, iid)["updated"]
    tracker.set_sched(conn, iid, "off")
    tracker.set_plan_days(conn, iid, 1.0)
    assert tracker.get(conn, iid)["updated"] == before
    conn.close()


def test_plan_rows_sections():
    conn = _conn()
    q = _mk(conn, "큐")
    off = _mk(conn, "제외")
    hold = _mk(conn, "보류")
    done = _mk(conn, "완료")
    tracker.set_sched(conn, off, "off")
    tracker.update(conn, hold, state="hold")
    tracker.update(conn, done, state="done")
    d, qs, offs = tracker.plan_rows(conn, "2000-01-01")
    assert [r["id"] for r in d] == [done]
    assert {r["id"] for r in qs} == {q}
    assert {r["id"] for r in offs} == {off, hold}
    conn.close()


# ── 편성 조작 핸들러 ────────────────────────────────────────────────────

def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def test_handle_sched_days_plain_ok():
    conn = _conn()
    iid = _mk(conn)
    conn.close()
    code, body, loc = issues.handle_sched(iid, _form(days="1.5"))
    assert (code, body) == (200, "ok")
    conn = _conn()
    assert tracker.get(conn, iid)["plan_days"] == 1.5
    conn.close()


def test_handle_sched_days_zero_clears():
    conn = _conn()
    iid = _mk(conn)
    tracker.set_plan_days(conn, iid, 2.0)
    conn.close()
    code, _b, _l = issues.handle_sched(iid, _form(days="0"))
    assert code == 200
    conn = _conn()
    assert tracker.get(conn, iid)["plan_days"] is None
    conn.close()


def test_handle_sched_mode_with_back_redirects():
    conn = _conn()
    iid = _mk(conn)
    conn.close()
    code, _b, loc = issues.handle_sched(iid, _form(mode="off", back="/plan"))
    assert (code, loc) == (302, "/plan")
    conn = _conn()
    assert tracker.get(conn, iid)["sched"] == "off"
    conn.close()
    code, _b, loc = issues.handle_sched(iid, _form(mode="auto", back="/plan"))
    assert (code, loc) == (302, "/plan")
    conn = _conn()
    assert tracker.get(conn, iid)["sched"] == ""
    conn.close()


def test_handle_sched_rejects_bad_input():
    conn = _conn()
    iid = _mk(conn)
    conn.close()
    assert issues.handle_sched(iid, _form(days="abc"))[0] == 400
    assert issues.handle_sched(iid, _form(days="99"))[0] == 400
    assert issues.handle_sched(iid, _form(mode="weird"))[0] == 400
    assert issues.handle_sched(iid, _form())[0] == 400
    assert issues.handle_sched(999999, _form(days="1"))[0] == 404


def test_handle_sched_back_must_be_internal():
    conn = _conn()
    iid = _mk(conn)
    conn.close()
    # 허용목록(safe_back) 밖은 전부 기본 경로로 접힌다 — 절대 URL 도,
    # protocol-relative(`//evil`, 독립 리뷰 I3)도.
    for evil in ("https://evil.example", "//evil.example/x"):
        code, _b, loc = issues.handle_sched(iid, _form(mode="off", back=evil))
        assert code == 302
        assert loc in issues.BACKS and not loc.startswith("//")


def test_clear_days_form_round_trips_through_parse_qs():
    """✋해제 폼의 엔드투엔드 — 렌더된 hidden 값이 콘솔 파서(parse_qs, 빈 값
    버림)를 **살아서 통과**해 해제로 떨어지는지. 핸들러만 직접 찌르면 폼의
    빈 문자열이 키째 사라지는 사고(독립 리뷰 C1)를 영영 못 본다."""
    import re
    import urllib.parse
    conn = _conn()
    iid = _mk(conn, "수동 기간 이슈")
    tracker.set_plan_days(conn, iid, 2.0)
    conn.close()
    html = plan.render_page("tok", today="2026-08-16")
    forms = re.findall(
        r'<form method="post" action="/issues/%d/sched">(.*?)</form>' % iid,
        html, re.S)
    clear = [f for f in forms if 'name="days"' in f]
    assert clear, "해제 폼이 렌더되지 않았다"
    fields = dict(re.findall(r'name="([^"]+)" value="([^"]*)"', clear[0]))
    body = urllib.parse.urlencode(fields)
    form = urllib.parse.parse_qs(body)      # 콘솔 do_POST 와 같은 파서 경로
    assert "days" in form, "days 가 파서에서 증발했다 — 해제 토큰이 빈 값이다"
    code, _b, loc = issues.handle_sched(iid, form)
    assert code == 302
    conn = _conn()
    assert tracker.get(conn, iid)["plan_days"] is None
    conn.close()


def test_plan_bar_carries_server_dur():
    """기간 조정 드래그의 저장 기준(data-dur)이 막대에 실린다 — 폭 역산 금지
    계약(독립 리뷰 C2)의 렌더 쪽 절반."""
    conn = _conn()
    iid = _mk(conn, "기간 기준 이슈", size="L")
    conn.close()
    html = plan.render_page("tok", today="2026-08-16")
    assert 'data-dur="1.00"' in html          # L=2일감 / cap2 = 1.0 근무일


# ── 라우팅(trip-wire #35) ───────────────────────────────────────────────

def test_parse_issue_path_accepts_sched():
    assert console.parse_issue_path("/issues/7/sched") == (7, "sched")


# ── 렌더 스모크 ─────────────────────────────────────────────────────────

def test_render_page_gantt_smoke():
    conn = _conn()
    a = _mk(conn, "첫 일")
    b = _mk(conn, "밀린 약속", promised="2026-08-01")
    _mk(conn, "제외 대상")
    tracker.set_sched(conn, _mk(conn, "제외됨"), "off")
    done = _mk(conn, "끝난 일")
    tracker.update(conn, done, state="done")
    conn.close()
    html = plan.render_page("tok", today="2026-08-16")
    assert "data-reorder" in html               # 순서 드래그 컨테이너
    assert 'data-rid="%d"' % a in html
    assert "예측 큐" in html and "일정 미지정" in html and "실적" in html
    assert "지각" in html                        # b 의 약속(과거)은 지각 판정
    assert "/issues/%d/sched" % a in html        # 제외 버튼 폼
    assert "gwrap" in html and "data-zoom" in html   # 줌 도구


def test_render_page_scan_smoke():
    conn = _conn()
    _mk(conn, "[분산DB] 클러스터 설정")
    _mk(conn, "[분산DB] 노드 합류")
    _mk(conn, "웹탑 교육 액션 4건")
    _mk(conn, "웹탑 교육 액션 2건")
    conn.close()
    html = plan.render_page("tok", tab="scan")
    assert "중복 의심" in html and "주제 군집" in html and "정체 재고" in html
    assert "분산DB" in html


def test_doing_bar_anchors_at_started_at():
    conn = _conn()
    iid = _mk(conn, "진행 중 일")
    tracker.update(conn, iid, state="doing")
    # started_at 을 이틀 전으로 조작 — 막대 왼쪽이 예측 시작보다 이르다
    conn.execute("UPDATE issue SET started_at=? WHERE id=?",
                 ("2026-08-14T09:00:00", iid))
    conn.commit()
    conn.close()
    html = plan.render_page("tok", today="2026-08-16")
    assert "진행 중 일" in html


# ── 좌/우 열 고정 (이슈 #64 4항) ────────────────────────────────────────

def test_label_and_action_columns_are_pinned_while_scrolling():
    """확대하면 트랙만 길어지는 게 아니라 라벨까지 흘러 나가, 확대할수록
    '어느 이슈의 막대인지'를 못 읽었다."""
    conn = _conn()
    _mk(conn, "고정 확인")
    conn.close()
    html = plan.render_page("tok", today="2026-08-16")
    css = plan._CSS                                 # 화면 전용 CSS(페이지 CSS 아님)
    label = _rule(css, ".glabel")
    assert "position:sticky" in label and "left:0" in label
    assert "background:var(--surface)" in label     # 막대가 글자를 뚫지 않게
    act = _rule(css, ".rowact")
    assert "position:sticky" in act and "right:0" in act
    # 절 제목도 글자만 따라온다 — 띠까지 sticky 로 만들면 줄이 끊겨 보인다
    assert "position:sticky" in _rule(css, ".seclab .sk")
    assert '<span class="sk">' in html


# ── 완료 / 진행 중 / 예정 구분 (이슈 #64 5항) ───────────────────────────

def test_finished_rows_are_marked_beyond_the_bar_colour():
    """막대가 창 밖으로 밀린 행도 상태를 잃지 않아야 한다 — 라벨 쪽 표식."""
    conn = _conn()
    d = _mk(conn, "끝난 일")
    tracker.update(conn, d, state="done")
    conn.close()
    html = plan.render_page("tok", today="2026-08-16")
    assert 'class="row done"' in html
    assert '<span class="gtag ok">완료</span>' in html
    assert 'class="gbar done"' in html


def test_not_started_rows_draw_a_hollow_bar():
    """채움 = 실측, 빈 칸 = 예측. 색만 다르게 두면 흑백·야간에서 구분이 사라진다."""
    conn = _conn()
    _mk(conn, "아직 안 한 일")
    conn.close()
    html = plan.render_page("tok", today="2026-08-16")
    assert 'class="gbar plan"' in html
    hollow = _rule(plan._CSS, ".gbar.plan")
    assert "background:var(--surface)" in hollow and "dashed" in hollow


def test_doing_row_splits_actual_from_forecast_at_today():
    """진행 중인 건은 오늘선에서 갈라 왼쪽 채움(실제로 한 몫)·오른쪽 빈 칸
    (계산). 손잡이·data-dur 는 **마지막 토막에만** 붙는다."""
    conn = _conn()
    iid = _mk(conn, "진행 중 일", size="L")
    tracker.update(conn, iid, state="doing")
    conn.execute("UPDATE issue SET started_at=? WHERE id=?",
                 ("2026-08-12T09:00:00", iid))
    conn.commit()
    conn.close()
    html = plan.render_page("tok", today="2026-08-16")
    bars = re.findall(r'<div class="gbar ([^"]*)"([^>]*)>', html)
    assert len(bars) == 2                       # 실측 토막 + 예측 토막
    assert bars[0][0].strip() == ""             # cls 없음 = 채운 막대
    assert bars[1][0] == "plan"                 # 뒤 토막만 빈 막대
    assert "data-dur" not in bars[0][1] and "data-dur" in bars[1][1]
    # 경계가 **오늘선과 같은 좌표**여야 한다 — 옛 판은 위치를 안 재서
    # split 을 하루 밀어도 전건 초록이었다(독립 리뷰 I-5 실측).
    lefts = re.findall(r'<div class="gbar [^"]*"[^>]*left:([\d.]+)%', html)
    today_line = re.search(r'class="gline today" style="left:([\d.]+)%',
                           html).group(1)
    assert lefts[1] == today_line
    assert 'class="row doing"' in html
    assert "진행중" in html


def test_late_keeps_its_colour_on_a_hollow_bar():
    conn = _conn()
    _mk(conn, "밀린 약속", promised="2026-08-01")
    conn.close()
    html = plan.render_page("tok", today="2026-08-16")
    assert 'class="gbar plan late"' in html
    assert "border-color:var(--danger)" in _rule(plan._CSS, ".gbar.plan.late")


def test_legend_shows_real_swatches_not_only_words():
    conn = _conn()
    _mk(conn, "범례용")
    conn.close()
    html = plan.render_page("tok", today="2026-08-16")
    for k in ("k-done", "k-doing", "k-plan", "k-late"):
        assert f'<i class="{k}">' in html
    assert "완료(실측)" in html and "진행 중" in html and "예정(계산)" in html


def test_handle_paints_only_the_visible_stripe_not_the_tap_area():
    """탭 영역(22px)까지 칠하면 최소폭 막대를 손잡이가 통째로 덮어, 빈 막대가
    '채운 막대'로 읽힌다(캡처 실측). 칠하는 건 ::after 4px 뿐이다."""
    conn = _conn()
    _mk(conn, "손잡이")
    conn.close()
    hnd = _rule(plan._CSS, ".gbar .hnd")
    after = _rule(plan._CSS, ".gbar .hnd::after")
    # **부재를 단언한다** — 접두 부분문자열 검사는 탭 영역을 다시 칠하는
    # 변이를 통과시켰다(독립 리뷰 I-4 실측: 그 변이로 전건 초록).
    assert "background" not in hnd
    assert "width:22px" in hnd and "right:-6px" in hnd   # 탭 영역은 넓게
    assert "background:rgba(255,255,255,.75)" in after   # 칠하는 건 여기뿐
    assert "width:4px" in after


def test_split_is_skipped_when_a_segment_would_be_invisible():
    """최소폭 바닥(1.2%)이 **토막마다** 걸리므로, 얇은 토막이 생기면 둘을 합친
    폭이 실제보다 넓어지고 뒤 토막(.plan, 불투명)이 앞 토막을 덮어 '진행 중'이
    '예정'으로 읽힌다(독립 리뷰 Minor 실측). 그럴 땐 가르지 않는다."""
    conn = _conn()
    iid = _mk(conn, "오늘 착수한 짧은 일", size="S")   # S=0.5일감 / cap2 = 0.25일
    tracker.update(conn, iid, state="doing")
    conn.execute("UPDATE issue SET started_at=? WHERE id=?",
                 ("2026-08-16T09:00:00", iid))          # 착수 = 오늘
    conn.commit()
    conn.close()
    html = plan.render_page("tok", today="2026-08-16")
    bars = re.findall(r'<div class="gbar ([^"]*)"([^>]*)>', html)
    assert len(bars) == 1                       # 가르지 않았다
    assert bars[0][0].strip() == ""             # 색은 행 상태(진행 중=채움)
    # 막대가 겹치지 않는다: 토막이 둘이면 뒤 토막 left < 앞 토막 right 가 된다
    boxes = [(float(l), float(w)) for l, w in re.findall(
        r'<div class="gbar [^"]*"[^>]*left:([\d.]+)%;width:([\d.]+)%', html)]
    for (l1, w1), (l2, _w2) in zip(boxes, boxes[1:]):
        assert l2 >= l1 + w1 - 1e-6, "막대 토막이 겹친다 — 뒤 토막이 앞을 덮는다"


def test_stale_row_without_updated_still_says_something():
    """`updated` 가 비면 '갱신 ' 만 남아 값이 없는 건지 안 읽은 건지 모른다."""
    conn = _conn()
    iid = _mk(conn, "갱신 없는 일")
    conn.execute("UPDATE issue SET updated='' WHERE id=?", (iid,))
    conn.commit()
    conn.close()
    html = plan.render_page("tok", tab="scan")
    assert "갱신 ?" in html


# ── 진단 쓰기 액션(이슈 #51) ────────────────────────────────────────────

def test_similar_pairs_skips_dismissed():
    rows = [{"id": 1, "title": "같은 제목 하나", "parent_id": None},
            {"id": 2, "title": "같은 제목 하나", "parent_id": None}]
    assert len(plan.similar_pairs(rows)) == 1
    assert plan.similar_pairs(rows, dismissed={(1, 2)}) == []


def test_scan_dismiss_remembers_pair_normalized():
    conn = _conn()
    a, b = _mk(conn), _mk(conn)
    # 큰 번호를 먼저 줘도 (작,큰) 으로 정규화 저장된다
    assert tracker.scan_dismiss_add(conn, b, a) is None
    assert tracker.scan_dismissed(conn) == {(a, b)}
    assert tracker.scan_dismiss_add(conn, a, b) is None      # 멱등
    assert tracker.scan_dismiss_add(conn, a, a) is not None  # 같은 이슈
    assert tracker.scan_dismiss_add(conn, a, 99999) is not None
    conn.close()


def test_render_scan_hides_dismissed_pair():
    # 무시 기억 후 같은 쌍을 다시 묻지 않는다(이슈 #51 핵심 계약)
    conn = _conn()
    a, b = _mk(conn, "중복 의심 제목"), _mk(conn, "중복 의심 제목")
    html = plan.render_scan(conn, "tok")
    assert "scan-act" in html and "제목 유사도" in html
    assert tracker.scan_dismiss_add(conn, a, b) is None
    html2 = plan.render_scan(conn, "tok")
    assert "제목 유사도" not in html2
    conn.close()


def test_handle_scan_act_merge_wires_engine():
    conn = _conn()
    a, b = _mk(conn, "병합 대상 제목"), _mk(conn, "병합 대상 제목 2")
    conn.close()
    code, _body, loc = plan.handle_scan_act(
        {"act": ["merge"], "a": [str(a)], "b": [str(b)]})
    assert code == 302 and loc.startswith("/issues/")
    new_id = int(loc.rsplit("/", 1)[1])
    conn = _conn()
    assert tracker.get(conn, new_id)["title"] == "병합 대상 제목"  # 승계
    assert tracker.get(conn, a)["state"] == "done"
    assert tracker.get(conn, b)["state"] == "done"
    conn.close()


def test_handle_scan_act_chain_newer_becomes_followup():
    conn = _conn()
    a, b = _mk(conn), _mk(conn)
    conn.close()
    # a·b 를 뒤집어 보내도 큰 번호가 작은 번호의 후속이 된다
    code, _b, loc = plan.handle_scan_act(
        {"act": ["chain"], "a": [str(b)], "b": [str(a)]})
    assert code == 302 and loc == "/plan?tab=scan"
    conn = _conn()
    assert tracker.get(conn, b)["parent_id"] == a
    conn.close()


def test_handle_scan_act_epic_preserves_existing_parent():
    conn = _conn()
    rep = _mk(conn, "[군집] 대표")
    x = _mk(conn, "[군집] 갑")
    y = _mk(conn, "[군집] 을")
    other = _mk(conn, "다른 부모")
    assert tracker.set_parent(conn, y, other) is None   # 기존 계보
    conn.close()
    code, _b, _l = plan.handle_scan_act(
        {"act": ["epic"], "rep": [str(rep)], "ids": [f"{rep},{x},{y}"]})
    assert code == 302
    conn = _conn()
    assert tracker.get(conn, x)["parent_id"] == rep
    assert tracker.get(conn, y)["parent_id"] == other   # 안 덮는다
    conn.close()


def test_handle_scan_act_stale_batch_transition():
    conn = _conn()
    a, b = _mk(conn), _mk(conn)
    conn.close()
    code, _b, _l = plan.handle_scan_act(
        {"act": ["stale"], "verdict": ["hold"], "sids": [str(a), str(b)]})
    assert code == 302
    conn = _conn()
    assert tracker.get(conn, a)["state"] == "hold"
    assert tracker.get(conn, b)["state"] == "hold"
    conn.close()


def test_scan_act_route_does_not_clobber_issue(monkeypatch):
    # 라우팅 trip-wire(#35 유형): scan-act 가 handle_update 로 새면
    # title/body 가 빈 값으로 덮인다 — 경로를 실제로 지나며 확인한다.
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = _conn()
    a, b = _mk(conn, "원제목 유지"), _mk(conn)
    conn.close()
    from helpers import LiveConsole
    with LiveConsole() as c:
        code, loc, _ = c.post("/issues/scan-act",
                              {"act": "dismiss", "a": str(a), "b": str(b)},
                              token="tok")
    assert code == 302 and loc == "/plan?tab=scan"
    conn = _conn()
    assert tracker.get(conn, a)["title"] == "원제목 유지"
    assert tracker.scan_dismissed(conn) == {(a, b)}
    conn.close()


def test_handle_scan_act_rejects_unknown_and_bad_input():
    code, body, _ = plan.handle_scan_act({"act": ["nope"]})
    assert code == 400
    code, body, _ = plan.handle_scan_act(
        {"act": ["chain"], "a": ["x"], "b": ["1"]})
    assert code == 200 and "이슈 번호가 아니다" in body
    code, body, _ = plan.handle_scan_act(
        {"act": ["stale"], "verdict": ["delete"], "sids": ["1"]})
    assert code == 200 and "모르는 판정" in body


# ── 독립 리뷰 반영(이슈 #51 2R) ─────────────────────────────────────────

def test_handle_scan_act_stale_done_emits_unblock(monkeypatch):
    # done 일괄은 handle_state 와 같은 선행 해제 알림을 낸다 — 단 같은
    # 일괄에서 함께 닫히는 이슈는 대상에서 뺀다(알림 직후 저도 닫히는 노이즈).
    conn = _conn()
    a = _mk(conn, "선행")
    b = _mk(conn, "대기")
    c = _mk(conn, "함께 닫힘")
    assert tracker.add_dep(conn, b, a) is None    # b 가 a 를 기다린다
    assert tracker.add_dep(conn, c, a) is None
    conn.close()
    emitted = []
    monkeypatch.setattr(issues, "_emit_unblocked",
                        lambda u, iid: emitted.append((u, iid)))
    code, _b, _l = plan.handle_scan_act(
        {"act": ["stale"], "verdict": ["done"], "sids": [str(a), str(c)]})
    assert code == 302
    conn = _conn()
    assert tracker.get(conn, a)["state"] == "done"
    assert tracker.get(conn, c)["state"] == "done"
    conn.close()
    assert len(emitted) == 1
    u, src = emitted[0]
    assert src == a and [x[0] for x in u] == [b]  # c 는 같은 일괄 — 제외


def test_handle_scan_act_dismiss_clear_restores_pairs():
    conn = _conn()
    a, b = _mk(conn, "같은 주제 하나"), _mk(conn, "같은 주제 하나")
    assert tracker.scan_dismiss_add(conn, a, b) is None
    conn.close()
    code, _b, loc = plan.handle_scan_act({"act": ["dismiss-clear"]})
    assert code == 302
    conn = _conn()
    assert tracker.scan_dismissed(conn) == set()
    conn.close()


def test_render_scan_shows_dismiss_count_and_clear():
    conn = _conn()
    a, b = _mk(conn, "중복 후보 제목"), _mk(conn, "중복 후보 제목")
    assert tracker.scan_dismiss_add(conn, a, b) is None
    html = plan.render_scan(conn, "tok")
    conn.close()
    assert "무시 기억 1쌍" in html and "dismiss-clear" in html


def test_group_confirm_sanitizes_quote_prefix():
    conn = _conn()
    _mk(conn, "[접두'] 하나")
    _mk(conn, "[접두'] 둘")
    html = plan.render_scan(conn, "tok")
    conn.close()
    # ' 가 든 접두가 confirm('…') 을 SyntaxError 로 못 깨게 선세척(리뷰 I1).
    # HTML 파서는 속성값을 JS 보다 먼저 디코드하므로 &#x27; 도 못 쓴다.
    assert "confirm('[접두]" in html
    assert "confirm('[접두&#x27;]" not in html


def test_delete_clears_scan_dismiss_rows():
    conn = _conn()
    a, b = _mk(conn), _mk(conn)
    assert tracker.scan_dismiss_add(conn, a, b) is None
    tracker.delete(conn, a)
    assert tracker.scan_dismissed(conn) == set()
    conn.close()


# ── 일정 화면의 이슈 참조 링크(이슈 #715 작업 6) ────────────────────────

def test_row_number_is_a_link():
    """행 번호가 글자였다 — 제목만 링크라 번호를 눌러도 아무 일이 없었다."""
    conn = _conn()
    iid = tracker.create(conn, "가", size="M")
    conn.commit()
    conn.close()
    html = plan.render_page("tok", today="2026-08-16")
    assert f'href="/issues/{iid}?back=/plan%3Fview%3Dgantt">#{iid}</a>' in html   # 간트로 돌아온다(#2348 판 3)


def test_milestone_label_links_existing_refs_only():
    conn = _conn()
    iid = tracker.create(conn, "기준", size="M")
    gone = iid + 9999
    pid = tracker.project_create(conn, "proj-a", "프로젝트")
    tracker.set_issue_projects(conn, iid, [pid])
    tracker.milestone_add(conn, pid, f"1차 #{iid} · #{gone}", "2026-08-20")
    conn.commit()
    conn.close()
    html = plan.render_page("tok", today="2026-08-16")
    assert f'<a href="/issues/{iid}">#{iid}</a>' in html
    assert f"/issues/{gone}" not in html
