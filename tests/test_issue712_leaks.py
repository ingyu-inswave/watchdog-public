"""#712 — 보관이 새는 네 자리.

목록·큐만 가리면 보관은 **화면에서만** 사라진다. 분류기는 계속 제안을 쓰고,
push·머지는 계속 깨우고, 08:30 알림은 계속 폰을 울린다. 그러면 사람은 치운
일을 네 곳에서 따로 또 치워야 하고, 보관은 일을 줄이는 대신 늘린다.

네 자리 전부 백엔드 구현 범위 **밖**이라 따로 찾아 닫았다 — 「목록에서 가린다」
와 「보관한다」가 같은 말이 아니라는 것이 이 파일이 지키는 사실이다.
"""
import datetime as _dt

import batch
import issue_triage
import remind
import tracker


def _mk(conn, **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, kw.pop("title", "이슈"),
                              size=kw.pop("size", "M"), **kw)
    finally:
        tracker.clear_src()


def _day(n):
    return (_dt.date.today() + _dt.timedelta(days=n)).isoformat()


def _returned(conn, iid, days_ago=3):
    """기한이 지나 돌아온 상태를 직접 만든다 — `archive()` 는 과거를 안 받고
    (그 거절이 계약이다), 여기서 재려는 것은 그 뒤의 가시성이다."""
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?",
                 (_day(-days_ago), iid))
    conn.commit()


# ── ① 분류기 — 가장 센 누수 ─────────────────────────────────────

def test_classifier_skips_archived(conn):
    """안 가리면 분류기가 보관 건에 `owner_hint` 와 `[분류 제안]` 로그를
    계속 쓴다. 그러면 ① `hint_count` 는 이제 가리므로 카드 숫자와 큐 목록이
    어긋나고 ② 보관 중에 멈춤 문턱을 넘긴 미분류 이슈가 「안 함」으로 미리
    찍힌다 — 기한부 보관이 막으려는 바로 그 모양이 이 한 자리로 샌다."""
    keep = _mk(conn, title="치워둔것")
    live = _mk(conn, title="살아있는것")
    assert tracker.archive(conn, keep, _day(30))
    ids = [r["id"] for r in issue_triage.candidates(conn)]
    assert live in ids
    assert keep not in ids


def test_classifier_sees_it_again_after_return(conn):
    iid = _mk(conn)
    _returned(conn, iid)
    assert iid in [r["id"] for r in issue_triage.candidates(conn)]


# ── ② push 축 자동 발사 ─────────────────────────────────────────

def test_push_wake_skips_archived(conn):
    """`launch_queue` 와 같은 급의 자동 발사 경로다 — 사람이 "지금은 안
    본다"고 정한 것을 push 한 번이 뒤집으면 안 된다."""
    keep = _mk(conn, title="보관+대기", tags=batch.WAIT_PUSH_TAG)
    live = _mk(conn, title="그냥대기", tags=batch.WAIT_PUSH_TAG)
    assert tracker.archive(conn, keep, _day(30))
    ready, held = batch.push_waiters(conn)
    assert [r["id"] for r in ready] == [live]
    assert held == []


def test_push_wake_still_reports_hold_separately(conn):
    """보관을 가리느라 `hold` 를 함께 삼키면 안 된다 — 보류는 조용히 빼면
    영구 대기라 호출자가 로그로 남겨야 한다(독립 리뷰 F1)."""
    h = _mk(conn, title="보류대기", tags=batch.WAIT_PUSH_TAG)
    tracker.update(conn, h, state="hold")
    ready, held = batch.push_waiters(conn)
    assert [r["id"] for r in held] == [h]
    assert ready == []


# ── ③ 머지 축 자동 발사 ─────────────────────────────────────────

def test_merge_wake_skips_archived(conn):
    parent = _mk(conn, title="부모")
    keep = _mk(conn, title="보관후속", parent_id=parent,
               tags=batch.WAIT_MERGE_TAG)
    live = _mk(conn, title="그냥후속", parent_id=parent,
               tags=batch.WAIT_MERGE_TAG)
    assert tracker.archive(conn, keep, _day(30))
    ready, held = batch.merge_waiters(conn, parent)
    assert [r["id"] for r in ready] == [live]
    assert held == []


# ── ④ 매일 08:30 마감 알림 ──────────────────────────────────────

def test_remind_does_not_ring_for_archived(conn):
    """화면에서만 숨고 알림은 그대로면 사람은 두 곳을 따로 치워야 한다."""
    keep = _mk(conn, title="보관마감", due=tracker.today_str())
    live = _mk(conn, title="진짜마감", due=tracker.today_str())
    assert tracker.archive(conn, keep, _day(30))
    ids = [r["id"] for r in remind.rows_for(conn)]
    assert live in ids
    assert keep not in ids


def test_remind_rings_again_after_return(conn):
    iid = _mk(conn, due=tracker.today_str())
    _returned(conn, iid)
    assert iid in [r["id"] for r in remind.rows_for(conn)]


# ── ⑤ 사슬 이어발사 축(머지 전 리뷰 C2) ──────────────────────────

def _chain(conn, *, archive_child):
    """부모–후속 사슬 + 부모에 `auto_next` 켠 발사분. 후속을 보관할지 고른다."""
    import issues
    parent = _mk(conn, title="판1")
    child = _mk(conn, title="판2", parent_id=parent)
    tracker.add_session(conn, parent, "i1x1", bg_id="aaaa1111",
                        auto_next=1, skip_perms=1, notify=1)
    if archive_child:
        assert tracker.archive(conn, child, _day(30))
    return parent, child


def test_archived_next_pan_is_not_auto_launched(conn, monkeypatch):
    """보관 중인 다음 판은 `state='open'` 그대로라 종전 게이트 넷(auto_next·
    세션 없음·대기 태그 없음·open)을 전부 통과했다 — 「#B 는 다음 달에」라고
    치워 둔 판이 #A 를 닫는 순간 세션으로 떴다."""
    import issues
    calls = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw: calls.append(iid) or "launched")
    parent, child = _chain(conn, archive_child=True)
    code, text = issues.handle_close_api(parent, "다 했다", no_report="그물", end="완료")
    assert code == 200
    assert calls == []
    # **안내 줄은 살아 있어야 한다** — `open_chain_members` 를 가려서 고치면
    # 다음 판이 아예 없는 것처럼 보인다(리뷰가 짚은 과잉수리 함정).
    assert f"next: #{child}" in text
    assert "next-archived" in text


def test_unarchived_next_pan_still_launches(conn, monkeypatch):
    """음성 대조군 — 게이트를 넓게 잡아 정상 이어발사를 죽이지 않았는지."""
    import issues
    calls = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw: calls.append(iid) or "launched")
    parent, child = _chain(conn, archive_child=False)
    code, _text = issues.handle_close_api(parent, "다 했다", no_report="그물", end="완료")
    assert code == 200
    assert calls == [child]


# ── ⑥ 일정 진단 「정체」 목록(머지 전 리뷰 I3) ────────────────────

def test_plan_scan_does_not_list_archived_as_stale(conn):
    """`/plan?tab=scan` 은 병합·에픽·정체 일괄 처리 버튼을 달아 「지금
    결정하라」고 말하는 자리다 — 사람이 그 날짜까지 안 보기로 정해 치운
    것을 여기 세우면 보관이 곧 잔소리가 된다(브리핑 정체 절과 같은 판단)."""
    import plan
    keep = _mk(conn, title="치워둔정체")
    live = _mk(conn, title="진짜정체")
    old = (_dt.date.today() - _dt.timedelta(days=400)).isoformat() + "T00:00:00"
    for i in (keep, live):
        conn.execute("UPDATE issue SET updated=? WHERE id=?", (old, i))
    conn.commit()
    assert tracker.archive(conn, keep, _day(30))
    html = plan.render_scan(conn, "tok")
    assert "진짜정체" in html
    assert "치워둔정체" not in html


# ── ⑦ 브리핑 「새로 생긴 미판정」(머지 전 리뷰 I4) — google 플러그인 `tests/test_issue712_leaks_google.py`
# 로 옮겼다(판 G). 소급 생성(`--day`) 갈래도 같은 파일이다.


# ── ⑧ 달력·로드맵(머지 전 리뷰 I2) ────────────────────────────────

def _win():
    """오늘을 품는 한 달 창."""
    t = _dt.date.today()
    return (t - _dt.timedelta(days=15)).isoformat(), \
           (t + _dt.timedelta(days=15)).isoformat(), t.isoformat()


def test_calendar_window_skips_archived(conn):
    keep = _mk(conn, title="치워둔마감", due=_day(3))
    live = _mk(conn, title="진짜마감", due=_day(3))
    assert tracker.archive(conn, keep, _day(30))
    start, end, _t = _win()
    ids = [r["id"] for r in tracker.dated_issues_between(conn, start, end)]
    assert live in ids and keep not in ids


def test_calendar_rollover_does_not_renag_every_day(conn):
    """가장 고약했던 자리다 — 기한이 지난 보관분이 **롤오버 절**로 오늘
    칸에 서면 보관 기간 내내 매일 다시 들이민다. 합집합 쿼리라 절을 괄호
    없이 붙이면 `AND` 가 `OR` 보다 세서 미완료 갈래가 그대로 샌다."""
    keep = _mk(conn, title="지난치움", due=_day(-5))
    live = _mk(conn, title="지난진짜", due=_day(-5))
    assert tracker.archive(conn, keep, _day(30))
    start, end, today = _win()
    ids = [r["id"] for r in tracker.calendar_issue_rows(conn, start, end, today)]
    assert live in ids and keep not in ids


def test_undated_tray_list_and_count_agree(conn):
    """목록만 가리고 수를 안 가리면 "몇 건 남았나"가 실제 줄 수와 어긋난다."""
    keep = _mk(conn, title="날짜없음치움")
    live = _mk(conn, title="날짜없음진짜")
    assert tracker.archive(conn, keep, _day(30))
    ids = [r["id"] for r in tracker.undated_open_issues(conn)]
    assert live in ids and keep not in ids
    assert tracker.undated_open_count(conn) == len(ids)


def test_roadmap_unassigned_skips_archived(conn):
    keep = _mk(conn, title="미배정치움", due=_day(3))
    live = _mk(conn, title="미배정진짜", due=_day(3))
    assert tracker.archive(conn, keep, _day(30))
    ids = [r["id"] for r in tracker.unassigned_dated_issues(conn)]
    assert live in ids and keep not in ids


# ── ⑨ 수리가 만든 반대 방향 회귀(재리뷰 N1·N2·N3) ─────────────────

def test_archived_next_pan_does_not_nag_the_phone(conn, monkeypatch):
    """발사만 접고 알림 분기를 안 고치면 **폰이 「확인 후 발사해라」로 찌른다**
    — 그 날짜까지 안 보기로 치운 판을 지금 쏘라고 미는 꼴이다. 화면에서만
    숨고 알림은 그대로면 보관은 일을 줄이는 대신 늘린다."""
    import issues, notify
    notes = []
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **kw: "launched")
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: notes.append(kw.get("body", ""))
                        or True)
    parent, child = _chain(conn, archive_child=True)
    issues.handle_close_api(parent, "다 했다", no_report="그물", end="완료")
    assert notes, "다음 판 알림이 아예 안 나갔다"
    assert "발사해라" not in notes[-1]
    assert "보관" in notes[-1]


def test_roadmap_lane_and_unassigned_answer_the_same(conn):
    """같은 화면의 두 절이 같은 사실에 반대로 답하면 안 된다 — 더 나쁜 것은
    레인의 「다음 할 일」이 치워 둔 이슈를 지목하는 것이다."""
    import roadmap
    pid = tracker.project_create(conn, "lane", "레인프로젝트")
    keep = _mk(conn, title="레인치움", due=_day(3))
    live = _mk(conn, title="레인진짜", due=_day(3))
    for i in (keep, live):
        tracker.set_issue_projects(conn, i, [pid])
    assert tracker.archive(conn, keep, _day(30))
    html = roadmap.render_page("tok")
    assert "레인진짜" in html
    assert "레인치움" not in html


def test_handoff_continue_does_not_launch_an_archived_issue(conn, monkeypatch):
    """자동 발사 자리 ⑥ 합격선 안 이어달리기(목록은 `tracker.launch_queue`
    주석). 방아쇠가 배치가 아니라 붙어 도는 세션이라
    성격은 다르지만 결과는 `hold` 갈래가 막는 것과 같은 자기모순이다 —
    화면에는 없는데 세션은 돈다."""
    import issues
    calls = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw: calls.append(iid) or "launched")
    iid = _mk(conn, title="치운이어달리기")
    tracker.add_session(conn, iid, "i1x1", bg_id="aaaa1111",
                        auto_next=1, skip_perms=1, notify=1)
    assert tracker.archive(conn, iid, _day(30))
    code, text = issues._handoff_continue(conn, iid, "잔여", "본문",
                                          True, False, "aaaa1111")
    assert code == 200
    assert calls == []
    assert "보관 중이다" in text


def test_calendar_still_shows_completed_work(conn):
    """보관은 앞일을 미루는 것이지 **지난 일을 지우는 것이 아니다** — 완료
    갈래는 「과거 통계는 안 가린다」와 같은 편이라 취소선으로 남아야 한다."""
    iid = _mk(conn, title="치우고끝냄")
    assert tracker.archive(conn, iid, _day(30))
    conn.execute("UPDATE issue SET state='done', done_at=? WHERE id=?",
                 (tracker.today_str() + "T10:00:00", iid))
    conn.commit()
    start, end, today = _win()
    ids = [r["id"] for r in tracker.calendar_issue_rows(conn, start, end, today)]
    assert iid in ids


# ── ⑩ 사슬 접기가 보관분을 대표로 끌어온다(운영 검증에서 실측) ────

def test_collapsed_chain_does_not_resurrect_an_archived_member(conn):
    """`collapse_chains` 는 `list_issues` 가 거른 목록을 받는 것이 아니라
    사슬을 **새로 읽는다** — 가만두면 목록에서 뺀 행을 대표로 도로 끌어온다.
    실측(2026-09-21 미리보기): 유일한 미완이 보관분인 사슬이 판정 칸과
    「보관 ~」 알약을 단 채 일반 목록에 섰다. 한 층에서만 참인 가림은
    가린 것이 아니다."""
    import issues
    root = _mk(conn, title="사슬뿌리")
    tail = _mk(conn, title="사슬말단", parent_id=root)
    tracker.update(conn, root, state="done")
    assert tracker.archive(conn, tail, _day(30))
    html = issues.render_issues_page("tok")
    assert "사슬말단" not in html
    assert "사슬뿌리" not in html      # 사슬 전체가 치워졌다
    # 보관함에서는 보인다 — 꺼낼 길이 없으면 되돌릴 수 없는 버림이 된다.
    assert "사슬말단" in issues.render_issues_page("tok", archived=True)


def test_collapsed_chain_still_shows_its_unarchived_member(conn):
    """음성 대조군 — 미완이 둘인데 하나만 보관했으면 사슬은 남은 쪽으로 선다."""
    import issues
    root = _mk(conn, title="둘뿌리")
    mid = _mk(conn, title="둘가운데", parent_id=root)
    tail = _mk(conn, title="둘말단", parent_id=root)
    tracker.update(conn, root, state="done")
    assert tracker.archive(conn, tail, _day(30))
    html = issues.render_issues_page("tok")
    assert "둘가운데" in html


# ── ⑪ 화면 안 숫자 정합(3라운드 리뷰 Important 1) ────────────────

def test_roadmap_lane_count_and_milestone_left_agree(conn):
    """한 카드가 「미완 1건 / 잔여 2건」이라고 두 말을 하면, 사람은
    `/roadmap` 어디에도 없는 한 건을 찾아 헤맨다. **숫자는 그 화면의 목록과
    같은 기준이어야 한다.** 프로젝트 상세는 목록을 안 거르므로 기본값이
    그대로여야 하고, 그것도 같이 잰다."""
    pid = tracker.project_create(conn, "msproj", "마일스톤프로젝트")
    mid = tracker.milestone_add(conn, pid, "M1", _day(20))
    keep = _mk(conn, title="M1치움")
    live = _mk(conn, title="M1진짜")
    for i in (keep, live):
        tracker.set_issue_projects(conn, i, [pid])
        tracker.set_issue_milestones(conn, i, [mid])
    assert tracker.archive(conn, keep, _day(30))
    # **화면 층에서 잰다.** tracker 함수만 직접 재면 로드맵이 그 인자를
    # 안 넘기는 배선 결함을 못 잡는다(3라운드 변이 L 이 살아남아 드러났다).
    import roadmap
    html = roadmap.render_page("tok")
    assert "미완 1건" in html
    assert "잔여 2건" not in html
    assert "잔여 1건" in html
    # 프로젝트 상세는 목록을 안 거르니 숫자도 안 거른다 — 그 화면 안에서는
    # 둘이 여전히 같다. 기준은 화면마다 다를 수 있고, 같아야 하는 것은
    # **한 화면 안의 목록과 숫자**다.
    assert tracker.milestone_open_counts(conn, pid)[mid] == 2
    assert tracker.milestone_open_counts(
        conn, pid, exclude_archived=True)[mid] == 1


# ── ⑫ 「손에 쥔 날짜를 넘긴다」 계약(3라운드 리뷰 Minor) ──────────

def test_calendar_uses_the_day_it_was_given(conn):
    """`archive_visible()` 를 인자 없이 부르면 벽시계를 읽어, 가짜-오늘로
    달력을 미는 테스트가 이 절만 못 민다 — `archive_visible` docstring 이
    명시한 계약이다. 기한이 지난 뒤로 달력을 밀면 그 행은 다시 보여야 한다."""
    iid = _mk(conn, title="기한5일", due=_day(-5))
    assert tracker.archive(conn, iid, _day(5))
    start = _day(-15)
    end = _day(15)
    now_ids = [r["id"] for r in
               tracker.calendar_issue_rows(conn, start, end, _day(0))]
    later_ids = [r["id"] for r in
                 tracker.calendar_issue_rows(conn, _day(-5), _day(25), _day(10))]
    assert iid not in now_ids      # 오늘은 아직 보관 중
    assert iid in later_ids        # +10일이면 기한이 지나 돌아왔다
