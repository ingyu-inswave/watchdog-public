"""#712 — 기한부 보관(archived_until) 한 칸.

보관은 **상태가 아니라 칸 하나**다. 그래서 그물의 무게중심이 둘로 갈린다.

① 「무엇을 할까」에 답하는 자리(목록·큐·카운트)는 보관 중인 행을 가려야
   한다 — 가리는 절은 호출 지점마다 명시적으로 박는다.
② 「무엇이 사실인가」에 답하는 자리(의존·중복 검사)는 **그대로 봐야** 한다.
   뷰(`issue_task`)에서 가렸다면 보관한 이슈에 걸린 후행이 ⛔ 에서 🟢 로
   뒤집혀 자동 발사되고, 중복 검사가 보관분을 못 봐 같은 이슈를 다시 만든다.
   이 파일의 `test_archived_issue_still_blocks_its_dependent` 가 그 함정을
   직접 잰다.

경계는 **`archived_until > 오늘` 일 때만 가린다**이다 — 그 날짜 당일은 이미
돌아온 것이다. 칸은 만료되어도 안 지운다(그래야 「돌아옴」이 유도된다).
"""
import datetime

import pytest

import tracker


# ── 재료 ────────────────────────────────────────────────────────────────

def _mk(conn, title="이슈", **kw):
    """이슈 한 건. owner='claude' 는 출처 게이트(이슈 #703)가 웹만 통과시킨다."""
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, title, size=kw.pop("size", "M"), **kw)
    finally:
        tracker.clear_src()


def _day(offset):
    """오늘 기준 offset 일 뒤의 'YYYY-MM-DD'."""
    return (datetime.date.fromisoformat(tracker.today_str())
            + datetime.timedelta(days=offset)).isoformat()


def _force_archive(conn, iid, until):
    """검증을 건너뛰고 칸에 직접 박는다 — 경계(오늘·과거)는 `archive()` 가
    정당하게 거절하므로 '이미 돌아온 행'을 만들 다른 길이 없다."""
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?", (until, iid))
    conn.commit()


def _age(conn, iid, days):
    """created·updated 를 days 일 전으로 민다 — 멈춤 시계를 재려면 필요하다.
    `tracker.create` 는 늘 `_now()` 를 박아 과거를 만들 수 없다."""
    at = (datetime.datetime.fromisoformat(tracker._now()[:19])
          - datetime.timedelta(days=days)).isoformat(timespec="seconds")
    conn.execute("UPDATE issue SET created=?, updated=? WHERE id=?",
                 (at, at, iid))
    conn.commit()


# ── 1. 계약: 무엇을 받고 무엇을 거절하나 ───────────────────────────────

def test_archive_accepts_a_future_date(conn):
    iid = _mk(conn)
    assert tracker.archive(conn, iid, _day(30)) is True
    assert tracker.get(conn, iid)["archived_until"] == _day(30)


def test_archive_rejects_a_past_date(conn):
    iid = _mk(conn)
    assert tracker.archive(conn, iid, _day(-1)) is False
    assert tracker.get(conn, iid)["archived_until"] is None


def test_archive_rejects_today(conn):
    """오늘까지 보관 = 오늘 이미 돌아옴 = 가리는 구간이 0일이다.
    받아 주면 "보관했다"는 로그만 남고 화면은 그대로인 거짓말이 된다."""
    iid = _mk(conn)
    assert tracker.archive(conn, iid, tracker.today_str()) is False
    assert tracker.get(conn, iid)["archived_until"] is None


@pytest.mark.parametrize("bad", ["", None, "내일", "2026-13-01", "2026/10/21",
                                 "20261021", "2026-9-1"])
def test_archive_rejects_malformed(conn, bad):
    """칸은 SQL 에서 문자열로 비교된다 — 정규형이 아닌 값은 모든 `<=` 를
    조용히 어긋나게 한다. 그래서 파싱이 아니라 **왕복 일치**로 잰다."""
    iid = _mk(conn)
    assert tracker.archive(conn, iid, bad) is False
    assert tracker.get(conn, iid)["archived_until"] is None


def test_archive_rejects_unknown_issue(conn):
    assert tracker.archive(conn, 999999, _day(30)) is False


def test_archive_writes_a_log_line(conn):
    iid = _mk(conn)
    tracker.archive(conn, iid, _day(30))
    texts = [r["text"] for r in tracker.logs(conn, iid)]
    assert any(_day(30) in t and "보관" in t for t in texts), texts


def test_unarchive_clears_and_logs(conn):
    iid = _mk(conn)
    tracker.archive(conn, iid, _day(30))
    assert tracker.unarchive(conn, iid) is True
    assert tracker.get(conn, iid)["archived_until"] is None
    assert any("보관" in r["text"] for r in tracker.logs(conn, iid))


def test_unarchive_rejects_unknown_issue(conn):
    assert tracker.unarchive(conn, 999999) is False


def test_default_days_is_a_module_constant(conn):
    """화면이 한 번 눌러 고를 기본값 — 30 을 다른 자리에 박지 마라."""
    assert tracker.ARCHIVE_DEFAULT_DAYS == 30


def test_archive_is_not_a_state(conn):
    """보관은 칸 하나다. STATES 에 새면 상태 전이 전부가 어휘를 하나 더 진다."""
    assert "archived" not in tracker.STATES


def test_archived_until_is_not_editable_through_update(conn):
    """`update()` 로 임의 값이 들어오면 `archive()` 의 검증이 우회된다."""
    iid = _mk(conn)
    tracker.update(conn, iid, archived_until="아무거나")
    assert tracker.get(conn, iid)["archived_until"] is None


# ── 2. 「무엇을 할까」에 답하는 자리에서 사라진다 ────────────────────────

def test_hidden_from_list_issues(conn):
    iid = _mk(conn, title="보관분")
    live = _mk(conn, title="살아 있는 것")
    tracker.archive(conn, iid, _day(30))
    ids = [r["id"] for r in tracker.list_issues(conn)]
    assert iid not in ids
    assert live in ids


def test_hidden_from_triage(conn):
    iid = _mk(conn, title="긴급", kind="urgent")
    tracker.archive(conn, iid, _day(30))
    ids = [r["id"] for b in tracker.triage(conn).values() for r in b]
    assert iid not in ids


def test_hidden_from_today_issues(conn):
    iid = _mk(conn, title="오늘", due=tracker.today_str())
    tracker.archive(conn, iid, _day(30))
    assert iid not in [r["id"] for r in tracker.today_issues(conn)]


def test_hidden_from_claude_queue(conn):
    iid = _mk(conn, title="위임", owner="claude")
    tracker.archive(conn, iid, _day(30))
    assert iid not in [r["id"] for r in tracker.claude_queue(conn)]


def test_archived_issue_is_not_in_the_launch_queue(conn):
    """발사 큐는 기계가 읽는 자리다 — 여기에 남으면 보관한 일이 밤중에 돈다.

    **이름이 재는 것보다 넓으면 안 된다**(머지 전 리뷰 C3). 이 함수는
    발사 자리(`tracker.launch_queue` 주석 목록) 중 큐 **하나**만 잰다. 옛 이름이
    `..._never_auto_launches` 라, 결정 재개 축과 사슬 이어발사 축이 보관을
    안 보는 것을 초록 5,910건이 통과시켰다. 나머지 축은 각자의 자리에서
    잰다 — `test_issue712_leaks.py`(사슬 이어발사) ·
    `test_decision_resume.py`(결정 재개)."""
    iid = _mk(conn, title="위임", owner="claude")
    assert iid in [r["id"] for r in tracker.launch_queue(conn, limit=5)]
    tracker.archive(conn, iid, _day(30))
    assert iid not in [r["id"] for r in tracker.launch_queue(conn, limit=5)]


def test_hidden_from_backlog_count(conn):
    _mk(conn, title="살아 있는 것")
    iid = _mk(conn, title="보관분")
    assert tracker.backlog_count(conn) == 2
    tracker.archive(conn, iid, _day(30))
    assert tracker.backlog_count(conn) == 1


def test_hidden_from_hint_count(conn):
    iid = _mk(conn, title="제안만 붙음")
    assert tracker.set_owner_hint(conn, iid, "claude") is None
    assert tracker.hint_count(conn) == 1
    tracker.archive(conn, iid, _day(30))
    assert tracker.hint_count(conn) == 0


def test_hidden_from_plan_queue_and_not_moved_to_off(conn):
    """예측 큐에서 빠지되 미지정 절로 옮겨 가지도 않는다 — 보관의 기본값은
    '안 보인다'이지 '다른 칸에 선다'가 아니다."""
    iid = _mk(conn, title="보관분")
    _done, queue, off = tracker.plan_rows(conn, "2000-01-01")
    assert iid in [r["id"] for r in queue]
    tracker.archive(conn, iid, _day(30))
    _done, queue, off = tracker.plan_rows(conn, "2000-01-01")
    assert iid not in [r["id"] for r in queue]
    assert iid not in [r["id"] for r in off]


def test_hidden_from_plan_off_section_when_held(conn):
    """보류(hold)인 채 보관한 행도 미지정 절에서 사라진다 — 그 절의 조건
    (`state='hold'`)이 보관과 무관하게 걸리기 때문이다."""
    iid = _mk(conn, title="보류분", state="hold")
    tracker.archive(conn, iid, _day(30))
    _done, _queue, off = tracker.plan_rows(conn, "2000-01-01")
    assert iid not in [r["id"] for r in off]


# ── 3. 보관함 한 벌 ─────────────────────────────────────────────────────

def test_list_issues_archived_true_returns_only_archived(conn):
    """보관함 화면은 이 한 번의 조회로 그린다 — 두 번째 쿼리를 만들지 마라."""
    a = _mk(conn, title="보관 A")
    b = _mk(conn, title="보관 B")
    _mk(conn, title="살아 있는 것")
    tracker.archive(conn, a, _day(10))
    tracker.archive(conn, b, _day(20))
    assert sorted(r["id"] for r in tracker.list_issues(conn, archived=True)) \
        == sorted([a, b])


def test_list_issues_archived_false_also_hides(conn):
    a = _mk(conn, title="보관 A")
    tracker.archive(conn, a, _day(10))
    assert a not in [r["id"] for r in tracker.list_issues(conn, archived=False)]


# ── 4. 함정: 의존의 진실은 안 바뀐다 ────────────────────────────────────

def test_archived_issue_still_blocks_its_dependent(conn):
    """**이 판의 함정.** 보관한 선행이 뷰에서 사라지면 후행의 칩이 ⛔ 에서
    🟢 로 뒤집혀 자동 발사된다 — 보관이 곧 '차단 해제'가 되는 셈이다."""
    dep = _mk(conn, title="선행")
    tgt = _mk(conn, title="후행", owner="claude")
    assert tracker.add_dep(conn, tgt, dep) is None
    tracker.archive(conn, dep, _day(30))

    assert tracker.open_blockers_map(conn, [tgt]) == {tgt: [dep]}
    chip, _why = tracker.triage_chip(conn.execute(
        "SELECT * FROM issue WHERE id=?", (tgt,)).fetchone(), [], [dep])
    assert chip == "wait"
    assert tgt not in [r["id"] for r in tracker.launch_queue(conn, limit=5)]


def test_archived_issue_still_visible_to_deps_of(conn):
    dep = _mk(conn, title="선행")
    tgt = _mk(conn, title="후행")
    assert tracker.add_dep(conn, tgt, dep) is None
    tracker.archive(conn, dep, _day(30))
    assert dep in [r["id"] for r in tracker.deps_of(conn, tgt)]


# ── 5. 중복 검사는 보관분도 본다 ────────────────────────────────────────

def test_dedup_still_sees_an_archived_title(conn):
    """중복 검사가 보관분을 못 보면 같은 이슈가 한 벌 더 생긴다."""
    iid = _mk(conn, title="같은 제목")
    tracker.archive(conn, iid, _day(30))
    assert tracker.recent_by_title(conn, "같은 제목") == iid


# ── 6. 돌아오는 날 ──────────────────────────────────────────────────────

def test_visible_again_on_the_return_day(conn):
    """`archived_until` 이 **오늘**이면 이미 돌아온 것이다 — 그날 하루가
    조용히 사라지면 사용자는 하루 늦게 그 일을 본다."""
    iid = _mk(conn, title="돌아온 것", owner="claude")
    _force_archive(conn, iid, tracker.today_str())
    assert iid in [r["id"] for r in tracker.list_issues(conn)]
    assert iid in [r["id"] for r in tracker.claude_queue(conn)]
    assert iid in [r["id"] for r in tracker.launch_queue(conn, limit=5)]
    _done, queue, _off = tracker.plan_rows(conn, "2000-01-01")
    assert iid in [r["id"] for r in queue]


def test_returned_issue_visible_in_person_worklists(conn):
    iid = _mk(conn, title="돌아온 긴급", kind="urgent",
              due=tracker.today_str())
    _force_archive(conn, iid, tracker.today_str())
    assert iid in [r["id"] for b in tracker.triage(conn).values() for r in b]
    assert iid in [r["id"] for r in tracker.today_issues(conn)]
    assert tracker.backlog_count(conn) == 1


def test_column_survives_expiry_so_return_is_derivable(conn):
    """만료돼도 칸을 안 지운다 — 「돌아옴」은 `archived_until <= 오늘` 로
    유도하는 값이지 따로 저장하는 표식이 아니다."""
    iid = _mk(conn, title="돌아온 것")
    _force_archive(conn, iid, _day(-3))
    assert tracker.get(conn, iid)["archived_until"] == _day(-3)


# ── 7. 멈춤 시계 — 보관이 「안 함」으로 굳지 않는다 ──────────────────────

def test_returning_today_has_zero_idle_and_no_drop(conn):
    """어떤 보관 기간도 `IDLE_DROP_DAYS` 보다 길다. 이 축이 없으면 보관에서
    **돌아오는 모든 이슈**가 돌아오는 그 순간 「안 함」으로 미리 찍힌다 —
    사용자가 거절한 '아카이브 = 느린 안 함' 그 자체다."""
    iid = _mk(conn, title="돌아온 것")
    _age(conn, iid, 30)
    _force_archive(conn, iid, tracker.today_str())
    idle = tracker.idle_days_map(conn, [iid])[iid]
    assert idle == 0, idle
    row = conn.execute("SELECT * FROM issue WHERE id=?", (iid,)).fetchone()
    assert tracker.verdict_preselect(row, idle) != "drop"


def test_untouched_old_issue_still_drops(conn):
    """음성 대조군 — 축이 생겼다고 「안 함」 자체가 멎으면 안 된다."""
    iid = _mk(conn, title="그냥 오래된 것")
    _age(conn, iid, 30)
    idle = tracker.idle_days_map(conn, [iid])[iid]
    assert idle >= tracker.IDLE_DROP_DAYS
    row = conn.execute("SELECT * FROM issue WHERE id=?", (iid,)).fetchone()
    assert tracker.verdict_preselect(row, idle) == "drop"


def test_clock_restarts_at_return_not_at_archive(conn):
    """돌아온 뒤로 문턱을 넘도록 방치하면 다시 「안 함」이다 — 보관이
    「안 함」을 영구히 막는 면죄부가 아니라 시계를 되감을 뿐임을 잰다."""
    iid = _mk(conn, title="돌아왔지만 또 방치")
    _age(conn, iid, 60)
    _force_archive(conn, iid, _day(-(tracker.IDLE_DROP_DAYS + 1)))
    idle = tracker.idle_days_map(conn, [iid])[iid]
    assert idle == tracker.IDLE_DROP_DAYS + 1, idle
    row = conn.execute("SELECT * FROM issue WHERE id=?", (iid,)).fetchone()
    assert tracker.verdict_preselect(row, idle) == "drop"


def test_future_archive_does_not_freshen_the_clock(conn):
    """아직 안 돌아온 행의 미래 날짜는 축에 안 든다 — 들면 보관하는 것만으로
    멈춤이 0 이 되어, 돌아온 뒤에도 문턱이 한참 뒤로 밀린다.

    칸을 직접 박는 이유는 `archive()` 가 로그를 한 줄 남기기 때문이다 — 그
    줄은 **사람이 방금 손댄 사실**이라 로그 축이 정당하게 멈춤을 0 으로
    만든다. 그러면 이 축만 따로 잴 수 없다."""
    iid = _mk(conn, title="보관 중")
    _age(conn, iid, 30)
    _force_archive(conn, iid, _day(30))
    assert tracker.idle_days_map(conn, [iid])[iid] == 30


def test_archive_log_is_normal_human_activity(conn):
    """보관 로그는 사람이 남긴 줄이라 `IDLE_BLIND_PREFIX` 에 안 들어간다."""
    iid = _mk(conn, title="보관분")
    tracker.archive(conn, iid, _day(30))
    for p in tracker.IDLE_BLIND_PREFIX:
        assert not any(r["text"].startswith(p)
                       for r in tracker.logs(conn, iid))


# ── 8. 보통의 편집이 보관을 풀지 않는다(비대칭) ─────────────────────────

def test_update_inside_the_window_keeps_the_archive(conn):
    """보관 중인 이슈의 제목을 고쳤다고 보관이 풀리면, 편집 한 번이 조용한
    복귀가 된다."""
    iid = _mk(conn, title="보관분")
    tracker.archive(conn, iid, _day(30))
    assert tracker.update(conn, iid, title="제목 고침")
    assert tracker.get(conn, iid)["archived_until"] == _day(30)
    assert iid not in [r["id"] for r in tracker.list_issues(conn)]


def test_update_on_a_returned_issue_clears_the_column(conn):
    """이미 돌아온 행을 사람이 손대는 순간 「돌아옴」 표식은 소임을 다한다 —
    안 지우면 그 알약이 영원히 붙어 있다."""
    iid = _mk(conn, title="돌아온 것")
    _force_archive(conn, iid, _day(-3))
    assert tracker.update(conn, iid, title="제목 고침")
    assert tracker.get(conn, iid)["archived_until"] is None


def test_rejected_update_does_not_clear_the_column(conn):
    """허용 목록 밖 값으로 통째 거절된 갱신은 아무것도 안 바꾼다 — 칸도."""
    iid = _mk(conn, title="돌아온 것")
    _force_archive(conn, iid, _day(-3))
    assert tracker.update(conn, iid, state="없는상태") is False
    assert tracker.get(conn, iid)["archived_until"] == _day(-3)


def test_returned_issue_is_counted_again_by_hint_count(conn):
    """분류 대기 카드도 돌아오는 날 되살아난다 — 가리는 절과 되돌아오는 절이
    같은 경계(`<= 오늘`)를 쓰는지 카운트 쪽에서도 한 번 잰다."""
    iid = _mk(conn, title="돌아온 미분류")
    assert tracker.set_owner_hint(conn, iid, "claude") is None
    _force_archive(conn, iid, tracker.today_str())
    assert tracker.hint_count(conn) == 1
