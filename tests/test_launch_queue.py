"""#703 — 자동 발사 큐(spec §7). 정렬이 이 과제의 요점이다."""
import pytest

import batch
import issues
import tracker


def _claude_issue(conn, title, **kw):
    tracker.set_src("web", "판정 칸")
    try:
        return tracker.create(conn, title, size="M", owner="claude", **kw)
    finally:
        tracker.clear_src()


@pytest.fixture
def agents_ok(monkeypatch):
    """`claude agents` 조회는 됐고 산 세션은 없다. 동시 상한은 이 숫자를 얻어야 발사가 나간다 — 조회 실패는
    「모름」이라 안 띄운다(이슈 #914). conftest 는 `dispatch.agents` 를 던지게 막아 두므로 발사를 재는 시험은
    이 픽스처로 조회를 성공으로 돌려놓는다."""
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})


def test_queue_orders_oldest_first(conn):
    """_ORDER 를 그대로 쓰면 오래된 이슈가 영원히 안 뜬다.

    실측(2026-09-19, open 43건): rank 는 20건만 매겨져 있고 prio≠normal 과
    due 있음은 **각각 0건**이라, 나머지 23건이 _ORDER 의 마지막 조각 id DESC
    로 떨어진다 — 최신부터 뜨고 #92(31일째)는 계속 밀린다. 적체를 줄이는
    것이 목적이므로 기본 정렬과 방향이 반대인 것이 맞다.

    `_QUEUE_ORDER` 는 rank 를 안 본다(컨트롤러 룰링 — 수리 라운드 1, 아래
    `test_queue_orders_by_age_not_by_rank` 참고) — 그래서 이 테스트는 rank
    를 건드릴 필요가 없다. `created`/`id` 만으로 오래된 것이 먼저 뜨는지
    잰다."""
    first = _claude_issue(conn, "오래된 것")
    second = _claude_issue(conn, "새것")
    rows = tracker.launch_queue(conn, limit=10)
    assert [r["id"] for r in rows] == [first, second]


def test_queue_orders_by_created_not_id(conn):
    """created 오름차순 자체를 id 오름차순과 갈라 잰다.

    (이름 정정 — 처음엔 `_when_ranks_tied` 였다: `_QUEUE_ORDER` 가 rank 를
    아예 안 보게 된 뒤로는(수리 라운드 1) 두 이슈의 rank 를 "묶을" 필요가
    없다 — rank 는 그냥 무관하다. `UPDATE ... rank=NULL` 두 줄도 이 라운드
    에서 뺐다.)

    위 테스트는 두 이슈가 같은 초에 생성되면 `created` 값이 같아 마지막
    조각 `id ASC` 가 결과를 결정한다 — 그러면 `created ASC` 를 `id ASC` 로
    바꿔치는 변이도 들키지 않는다(우연히 같은 답을 낸다). 여기서는 id 가
    낮은 쪽의 `created` 를 일부러 더 늦게 박아 두 기준이 어긋나게 만든다."""
    lower_id = _claude_issue(conn, "id 는 낮지만 나중 생성")
    higher_id = _claude_issue(conn, "id 는 높지만 먼저 생성")
    conn.execute("UPDATE issue SET created=? WHERE id=?",
                 ("2020-06-01T00:00:00", lower_id))
    conn.execute("UPDATE issue SET created=? WHERE id=?",
                 ("2020-01-01T00:00:00", higher_id))
    conn.commit()
    ids = [r["id"] for r in tracker.launch_queue(conn, limit=10)]
    assert ids == [higher_id, lower_id]


def test_queue_orders_by_age_not_by_rank(conn):
    """rank 는 "사람이 손으로 매긴 순서"가 아니라 "최근에 등록한 순서"다 —
    큐 정렬에서 아예 뺀다(컨트롤러 룰링, 사본 DB 실측: open 43건 중 순위
    최하 5개가 정확히 최근 5건 #699~#703(rank -5~-1, 9/19·9/20 등록)이고,
    8/19 부터 open 인 #92 는 rank=NULL 이라 `(rank IS NULL) ASC` 아래
    순위 매겨진 20건 전부보다 밀렸다 — spec §7 이 막으려던 증상이 방향만
    바꿔 그대로 재발한 것).

    `old` 는 rank=NULL(23/43 이 이 상태 — 대개 parent_id 있는 후속, `create()`
    가 자동 rank 를 안 준다), `new` 는 `create()` 가 실제로 주는 자동 rank
    (MIN-1, 이슈 #189 4항)를 그대로 둔다 — 라이브의 #92-vs-#699~#703 구도를
    그대로 재현한다. rank 를 정렬에 되살리는 회귀가 나면 `new` 가 먼저
    뜬다(이 테스트가 원래 `test_queue_honors_manual_rank_first` 자리를
    대체한다 — 그 테스트의 전제 "사람이 손으로 매긴 순서가 먼저다" 자체가
    틀렸다: rank 는 사람이 매긴 것이 아니라 create() 가 자동으로 채운다).

    **순서가 중요하다**: `old` 를 먼저 만들고(rank=1) `new` 를 그 다음에
    만들어야(MIN(rank)=1 을 보고 0 을 받는다 — 진짜 MIN-1) `new` 의 rank 를
    안 만들고 나서 `old` 를 NULL 로 되돌린다. 반대로 `old` 를 먼저 NULL 로
    돌리고 `new` 를 만들면 `SELECT MIN(rank)` 가 전부 NULL 인 열을 보고
    NULL 을 돌려줘 `new` 가 1 을 받는다 — 값 자체는 non-NULL 이라 이 테스트
    는 그래도 통과하지만, docstring 이 말하는 "MIN-1" 과 실제 값이 어긋난다."""
    old = _claude_issue(conn, "오래됐고 rank 없음 — #92 흉내")
    new = _claude_issue(conn, "방금 등록 — create() 자동 rank 그대로, #699 흉내")
    conn.execute("UPDATE issue SET rank=NULL WHERE id=?", (old,))
    conn.commit()
    ids = [r["id"] for r in tracker.launch_queue(conn, limit=10)]
    assert ids == [old, new]


def test_queue_orders_high_priority_then_due_then_age(conn):
    """#914 spec 4.4 — 관리인이 우선순위 메모가 지목한 일을 `--prio high` 로 승인하면
    대기열 앞에 선다. 같은 우선순위 안에서는 기한 이른 것, 기한 없는 것은 그 뒤에
    오래된 것부터다(옛 순서 「오래된 것부터」는 마지막 기준으로 남는다).

    `limit=None` 은 상한 없이 전부다 — `issues.launch_ready_now` 가 이 이슈보다 앞선
    🟢 의 수(순번)를 셀 때 쓴다."""
    old = _claude_issue(conn, "오래된 보통")
    due_late = _claude_issue(conn, "기한 늦음", due="2026-12-31")
    due_soon = _claude_issue(conn, "기한 이른", due="2026-10-10")
    high = _claude_issue(conn, "높음", prio="high")
    rows = tracker.launch_queue(conn, limit=10)
    assert [r["id"] for r in rows] == [high, due_soon, due_late, old]
    assert [r["id"] for r in tracker.launch_queue(conn, limit=None)] == [high, due_soon, due_late, old]
    assert [r["id"] for r in tracker.launch_queue(conn)] == [high, due_soon]   # 기본 상한 2 는 그대로


def test_queue_excludes_untriaged(conn):
    """판정 안 된 것은 안 뜬다 — 판정이 곧 착수 승인이다."""
    tracker.set_src("web", "t")
    try:
        un = tracker.create(conn, "미판정", size="M")
    finally:
        tracker.clear_src()
    assert un not in [r["id"] for r in tracker.launch_queue(conn, limit=10)]


def test_queue_excludes_owner_me(conn):
    tracker.set_src("web", "t")
    try:
        mine = tracker.create(conn, "내가 함", size="M", owner="me")
    finally:
        tracker.clear_src()
    assert mine not in [r["id"] for r in tracker.launch_queue(conn, limit=10)]


def test_queue_sql_filters_owner_independent_of_chip(conn, monkeypatch):
    """owner='claude' SQL 조건 자체가 거른다 — triage_chip 이 없어도.

    평소엔 owner='me' 이슈가 실제로 큐에서 빠지는 이유가 SQL 조건인지
    `triage_chip` 의 owner 분기(owner=='me' → "mine")인지 겉보기 결과만으론
    안 갈린다 — OWNERS 가 ('', 'me', 'claude') 세 값뿐이라 두 층이 같은
    이슈를 이중으로 막는다. `triage_chip` 을 강제로 "ready" 로 눌러 그
    redundancy 를 뚫으면 SQL 층 하나만 남는다 — owner='claude' 필터를
    지우는 변이는 이 테스트가 아니면 안 잡힌다(mutation 표 실측, 아래
    보고서 참고)."""
    tracker.set_src("web", "t")
    try:
        mine = tracker.create(conn, "내가 함(칩 무력화)", size="M", owner="me")
    finally:
        tracker.clear_src()
    monkeypatch.setattr(tracker, "triage_chip", lambda *a, **k: ("ready", ""))
    assert mine not in [r["id"] for r in tracker.launch_queue(conn, limit=10)]


def test_queue_excludes_hint_only(conn):
    """오제안이 큐에 못 들어간다 — claude_queue 의 기존 관례와 같다."""
    tracker.set_src("web", "t")
    try:
        hinted = tracker.create(conn, "제안만 됨", size="M")
    finally:
        tracker.clear_src()
    tracker.set_owner_hint(conn, hinted, "claude")
    assert hinted not in [r["id"] for r in tracker.launch_queue(conn, limit=10)]


def test_queue_excludes_blocked_by_open_dep(conn):
    """칩이 🟢 인 것만 뜬다."""
    dep = _claude_issue(conn, "선행")
    blocked = _claude_issue(conn, "후행")
    tracker.add_dep(conn, blocked, dep)
    ids = [r["id"] for r in tracker.launch_queue(conn, limit=10)]
    assert blocked not in ids
    assert dep in ids


def test_queue_ignores_proposed_dep(conn):
    """proposed=1 은 승인 전이라 발사를 멎게 하면 안 된다."""
    dep = _claude_issue(conn, "선행 제안")
    iid = _claude_issue(conn, "후행")
    tracker.add_dep(conn, iid, dep)
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?",
                 (iid, dep))
    conn.commit()
    assert iid in [r["id"] for r in tracker.launch_queue(conn, limit=10)]


def test_queue_excludes_wait_tags(conn):
    waiting = _claude_issue(conn, "푸시 대기", tags="wait:push")
    assert waiting not in [r["id"] for r in tracker.launch_queue(conn, limit=10)]


def test_queue_excludes_hold(conn):
    held = _claude_issue(conn, "보류", state="hold")
    assert held not in [r["id"] for r in tracker.launch_queue(conn, limit=10)]


def test_queue_excludes_issue_with_live_session(conn):
    """이미 세션이 붙은 이슈는 건너뛴다."""
    busy = _claude_issue(conn, "이미 돈다")
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (busy,))
    conn.commit()
    assert busy not in [r["id"] for r in tracker.launch_queue(conn, limit=10)]


def test_queue_respects_limit(conn):
    """N 기본값 2 — 상한을 정하는 것은 이슈 수가 아니라 동시에 돌 수 있는
    세션·슬롯·워크트리 수다."""
    for i in range(5):
        _claude_issue(conn, f"일 {i}")
    assert len(tracker.launch_queue(conn, limit=2)) == 2


# ── batch.fill_launch_queue — tick 이 승인 대기열을 채운다(이슈 #914) ──────────
# launch_queue 의 정렬·필터 그물은 위에서 이미 다 잰다. 여기서는 그 결과를
# 받아 실제로 발사하는 쪽만 잰다 — (last or {}) 가드(과제 9 의 `_auto_launch`
# 수정 없인 AttributeError), auto_next=False 전파, skip_perms_override 전파
# (컨트롤러 룰링 — 수리 라운드 1), 동시 상한.
#
# `dispatch.run_claude` 는 conftest 의 autouse 스텁이 항상
# "backgrounded · deadbeef · stub" (rc=0) 을 준다 — `claude_run.parse_bg_id`
# 의 `_BG_LINE` 정규식(8자리 hex)과 "deadbeef" 가 정확히 맞아 `_auto_launch`
# 는 발사 실패 갈래를 안 타고 끝까지 간다. 재발사 차단 검사(`sessguard`, 이슈
# #841)는 `claude agents` 를 안 보고 conftest 가 만든 **빈 레지스트리 폴더**를
# 읽으므로 안 걸린다 — 실 세션은 뜨지 않는다. 동시 상한(`_live_claude_active_count`)
# 은 `dispatch.agents` 를 `_launch_agents` 로 받아 세는데 conftest 가 그 조회를 던지게
# 막아 둔다 — 조회 실패는 「모름」이라 안 뜨므로(이슈 #914) 발사를 재는 시험은
# `agents_ok` 로 조회를 성공(산 세션 없음)으로 돌려놓는다.
def test_fill_launch_queue_launches_ready_issue_unattended(
        conn, _isolate_dispatch_run_claude, agents_ok):
    """(last or {}) 가드·auto_next=False 전파·skip_perms_override 전파를
    한 번에 증명한다.

    `launch_ready_now` 가 `_auto_launch(conn, iid, None, ...)` 로
    부르는 것 — `last` 자리에 진짜 `None` 을 넘기는 것 — 은 이 코드베이스
    전체에서 이 호출 하나뿐이다(기존 호출자 일곱은 전부 `last_launch_session`
    ·`sessions_for` 가 주는 dict 나 `{}` 를 넘긴다, 절대 `None` 이 아니다 —
    `_auto_launch` 를 고치며 grep 으로 확인). 가드가 빠지면 `last.get(...)`
    에서 AttributeError 가 나 이 테스트가 그대로 에러로 죽는다.

    `skip_perms == 1` 도 잰다(컨트롤러 룰링 — 수리 라운드 1): `last=None`
    이면 승계할 것이 없어 `skip_perms_override` 없이는 늘 0(권한 프롬프트
    켜짐)으로 떨어진다 — 무인 큐 발사가 사람 없는 순간 프롬프트 앞에 서서
    조용히 멈추는 시나리오를 이 자리에서 막는다.

    **`dispatch.run_claude` 로 실제로 나가는 kwarg 도 잰다(수리 라운드 2,
    재리뷰가 잡은 커버리지 구멍)**: 위 `sess[0]["skip_perms"]` 는 `tracker.
    add_session` 이 **기록한** 값이지, `_auto_launch` 가 실제로 발사에 쓴
    값이 아니다 — 둘은 같은 지역변수 `skip_perms` 를 읽지만, 발사 호출부만
    골라 `skip_perms=False` 로 하드코딩해도(기록 쪽 변수는 안 건드리고)
    16개 테스트가 전부 그대로 초록이었다(재리뷰 실측). `_isolate_dispatch_
    run_claude`(conftest 의 autouse 스텁, `test_merge_push.py` 의 `calls[0][1]
    .get("skip_perms")` 관례를 그대로 따른다)가 잡은 실제 호출 kwargs 를
    직접 봐야 그 구멍이 막힌다."""
    ready = _claude_issue(conn, "발사 대상")
    n, msg = batch.fill_launch_queue()
    assert n == 1
    assert f"#{ready}" in msg
    row = tracker.get(conn, ready)
    assert row["state"] == "doing"
    sess = tracker.sessions_for(conn, ready)
    assert sess and sess[0]["auto_next"] == 0
    assert sess[0]["skip_perms"] == 1
    calls = _isolate_dispatch_run_claude
    assert len(calls) == 1
    assert calls[0][1].get("skip_perms") is True


def test_auto_launch_without_override_still_inherits_from_last(
        conn, _isolate_dispatch_run_claude):
    """skip_perms_override 를 안 주는 기존 호출자 일곱은 행동이 그대로다.

    `_auto_launch` 를 직접 불러(`launch_ready_now` 를 안 거쳐) `last` 에
    실린 값을 그대로 승계하는지 잰다 — 컨트롤러 룰링(수리 라운드 1)의
    "기존 호출자는 아무것도 안 넘기므로 그 행동이 바뀌면 안 된다 — 테스트로
    박아라"를 직접 만족한다. `skip_perms_override` 자리에 아무것도 안 주면
    (기존 일곱 호출자와 동일) `None` 기본값으로 떨어져 `(last or {}).get(
    "skip_perms")` 승계만 남는다.

    **폴백 방향도 `dispatch.run_claude` 실제 kwarg 로 잰다(수리 라운드 2)**
    — 위 큐 발사 테스트가 override 가 이기는 방향을 재듯, 이 테스트는
    override 가 없을 때 `last` 승계가 기록뿐 아니라 실제 발사 kwarg 까지
    도달하는지를 같은 픽스처로 잰다(두 번째 fixture 를 안 만든다 — 이미
    쓰는 것에 단언만 보탠다)."""
    with_flag = _claude_issue(conn, "last 에 skip_perms=1")
    line = issues._auto_launch(conn, with_flag, {"skip_perms": 1},
                               auto_next=False, why="테스트")
    assert line.startswith("launched")
    sess = tracker.sessions_for(conn, with_flag)
    assert sess[0]["skip_perms"] == 1

    without_flag = _claude_issue(conn, "last 가 빈 dict")
    line2 = issues._auto_launch(conn, without_flag, {}, auto_next=False,
                                why="테스트")
    assert line2.startswith("launched")
    calls = _isolate_dispatch_run_claude
    assert len(calls) == 2
    assert calls[0][1].get("skip_perms") is True
    assert calls[1][1].get("skip_perms") is False
    sess2 = tracker.sessions_for(conn, without_flag)
    assert sess2[0]["skip_perms"] == 0


def test_fill_launch_queue_falls_back_to_settings_notify(conn, agents_ok):
    """최종 리뷰 I3 — `last=None` 인 큐 발사는 승계할 `last` 가 없으니
    `launch.notify` 설정으로 떨어진다(ctx_max·model·effort 와 같은 그룹 —
    `_auto_launch` 독스트링의 "notify 는 다르다" 문단 참고. auto_next·
    skip_perms 는 위험 플래그라 이 폴백이 없다). 공장값은 0 이지만
    사용자가 명시로 켰다면(1) 큐 발사도 그 값을 물려받아야 한다 — 세션이
    막혀도 폰에 알림이 안 오는 것이 최종 리뷰가 잡은 증상이다."""
    tracker.setting_set(conn, "launch.notify", "1")
    ready = _claude_issue(conn, "발사 대상 — 알림 켜져야 한다")
    n, msg = batch.fill_launch_queue()
    assert n == 1
    assert f"#{ready}" in msg
    sess = tracker.sessions_for(conn, ready)
    assert sess[0]["notify"] == 1


def test_fill_launch_queue_respects_concurrency_headroom(conn, monkeypatch):
    """살아 있는 bg 세션이 동시 상한(`launch.queue_cap`)에 닿아 있으면 그만큼 덜 띄운다
    — 큐가 비는 것보다 슬롯이 터지는 쪽이 비싸다. `_live_claude_active_
    count`(최종 리뷰 I1) 는 doing·hold 이슈 중 **살아 있는 세션이 있는
    것만** 센다.

    최종 리뷰 이전에는 이 테스트가 `state='doing'` 만 직접 세우고 세션
    기록이 아예 없었다 — `_live_claude_active_count` 로 바뀐 뒤엔 그런
    이슈는 "죽은 세션"과 똑같이 안 잡혀 이 테스트 자체가 거짓 초록이 될
    뻔했다(아래 `test_fill_launch_queue_dead_doing_session_does_not_
    consume_headroom` 이 바로 그 증상을 정면으로 잰다). 그래서 여기서는
    `tracker.add_session` 으로 진짜 세션 행을 달고 `_launch_agents` 를
    그 bg_id 들이 `working` 인 dict 로 바꿔치기해 "정말 살아 있다"를
    흉내 낸다."""
    agents = {}
    for i in range(2):
        busy = _claude_issue(conn, f"이미 도는 중 {i}")
        bg = f"live{i:04x}"
        tracker.add_session(conn, busy, f"t{i}", bg_id=bg, skip_perms=1)
        conn.execute("UPDATE issue SET state='doing' WHERE id=?", (busy,))
        agents[bg] = {"id": bg, "state": "working", "pid": "1"}
    monkeypatch.setattr(issues, "_launch_agents", lambda: agents)
    ready = _claude_issue(conn, "대기 중 — 안 떠야 한다")
    conn.commit()
    tracker.setting_set(conn, "launch.queue_cap", "2")
    assert batch.fill_launch_queue() == (0, "")
    assert tracker.get(conn, ready)["state"] == "open"


def test_fill_launch_queue_dead_doing_session_does_not_consume_headroom(
        conn, monkeypatch):
    """최종 리뷰 I1 — 세션이 죽었는데(크래시·컨텍스트 소진·`--end` 409 게이트
    포기) 이슈가 doing 에 남으면, 그 슬롯은 영원히 잠기면 안 된다.
    `doing→open` 되돌림이 이 저장소 어디에도 없어(함수 독스트링 참고) 이
    상한이 DB 상태만 보면 두 건만 죽어도 발사 큐가 영구히 멎는다 — 그래서
    **정확히 상한(`launch.queue_cap`, 아래에서 2 로 둔다)만큼** 죽은 doing
    이슈를 만든다. 하나만 만들면 옛 계산도 room=1 을 남겨(2-1) 이 버그를
    안 밟는다 — 반드시 상한 개수를 채워야 옛 코드가 room=0 으로 떨어지는
    자리를 잰다.

    `_launch_agents` 를 **채워는 있지만 이 세션들의 bg_id 는 없는** dict
    로 바꿔치기한다 — agents 조회 자체가 실패한 것(`None` — 승인 대기열은
    fail-closed 라 그 tick 은 아무것도 안 띄운다, 아래 조회 실패 시험이
    잰다)과 다른 경로를 잰다: 조회는 됐고, 이 세션들만 정말 안 살아 있다."""
    for i in range(2):
        dead = _claude_issue(conn, f"세션이 죽은 doing {i}")
        tracker.add_session(conn, dead, f"d{i}", bg_id=f"dead{i:04x}",
                            skip_perms=1)
        conn.execute("UPDATE issue SET state='doing' WHERE id=?", (dead,))
    conn.commit()
    monkeypatch.setattr(
        issues, "_launch_agents",
        lambda: {"other0000": {"id": "other0000", "state": "working", "pid": "1"}})
    ready = _claude_issue(conn, "대기 중 — 떠야 한다")
    tracker.setting_set(conn, "launch.queue_cap", "2")
    n, msg = batch.fill_launch_queue()
    assert n == 1
    assert f"#{ready}" in msg
    assert tracker.get(conn, ready)["state"] == "doing"


def test_fill_launch_queue_skips_the_agents_query_when_nothing_waits(conn, monkeypatch):
    """대부분의 tick 은 띄울 것이 없다 — 그때 `claude agents` 를 묻지 않는다
    (`batch.resume_on_slot` FR-M8 과 같은 이유)."""
    def boom():
        raise AssertionError("빈 대기열인데 살아 있는 세션을 물었다")
    monkeypatch.setattr(issues, "_launch_agents", boom)
    assert batch.fill_launch_queue() == (0, "")


def test_fill_launch_queue_does_nothing_when_the_cap_is_zero(conn, monkeypatch):
    """`launch.queue_cap` 0 은 자동 발사 끔이다 — 승인된 이슈가 대기열에 서 있어도 안 띄우고
    `claude agents` 도 묻지 않는다(대기열을 읽기 전에 끝난다, spec 4.4)."""
    ready = _claude_issue(conn, "승인됐지만 자동 발사는 꺼져 있다")
    tracker.setting_set(conn, "launch.queue_cap", "0")

    def boom():
        raise AssertionError("상한 0 인데 살아 있는 세션을 물었다")
    monkeypatch.setattr(issues, "_launch_agents", boom)
    assert batch.fill_launch_queue() == (0, "")
    assert tracker.get(conn, ready)["state"] == "open"


def test_fill_launch_queue_launches_only_into_the_free_slots_oldest_first(
        conn, monkeypatch, _isolate_dispatch_run_claude):
    """산 세션이 하나 있고 상한이 3 이면 빈 자리 둘만 채운다 — 셋이 서 있어도 오래된 둘만 뜨고
    셋째는 다음 tick 몫이다. 건마다 세션 수가 하나씩 는다(`live += 1`) — 안 늘리면 셋째가
    상한을 넘겨 뜬다. 센 값은 `live=` 로 건마다 넘겨 `claude agents` 는 tick 당 한 번만 묻는다."""
    busy = _claude_issue(conn, "이미 도는 중")
    tracker.add_session(conn, busy, "t0", bg_id="live0000", skip_perms=1)
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (busy,))
    conn.commit()
    asked = []

    def agents():
        asked.append(1)
        return {"live0000": {"id": "live0000", "state": "working", "pid": "1"}}
    monkeypatch.setattr(issues, "_launch_agents", agents)
    ids = [_claude_issue(conn, f"대기 {i}") for i in range(3)]
    tracker.setting_set(conn, "launch.queue_cap", "3")
    n, msg = batch.fill_launch_queue()
    assert n == 2
    assert msg.startswith(f"#{ids[0]} launched") and f" · #{ids[1]} launched" in msg
    assert f"#{ids[2]} " not in msg
    assert [tracker.get(conn, i)["state"] for i in ids] == ["doing", "doing", "open"]
    assert len(_isolate_dispatch_run_claude) == 2
    assert asked == [1], "건마다 claude agents 를 다시 물었다"


def test_fill_launch_queue_one_failure_does_not_stop_the_rest(conn, monkeypatch):
    """한 건이 예외로 터져도 다음 건은 뜬다 — 터진 건은 `[발사 시도 예외]` 줄(`issues.launch_exception_line` — 이슈를
    다시 읽어 뒷말을 만든다)로 요약과 그 이슈 로그에 남고 발사 수에는 안 든다."""
    first = _claude_issue(conn, "먼저")
    second = _claude_issue(conn, "다음")
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})

    def flaky(conn, iid, why, *, live=None):
        if iid == first:
            raise RuntimeError("터짐")
        return f"launched · cafe0000 ({why})"
    monkeypatch.setattr(issues, "launch_ready_now", flaky)
    n, msg = batch.fill_launch_queue()
    exc = "[발사 시도 예외] RuntimeError: 터짐 — 대기열에 남아 tick 이 다시 띄운다"
    assert n == 1
    assert f"#{first} {exc}" in msg and f"#{second} launched" in msg
    assert exc in [e["text"] for e in tracker.logs(conn, first)]


def test_fill_launch_queue_launches_nothing_when_the_agents_lookup_fails(
        conn, monkeypatch, _isolate_dispatch_run_claude):
    """`claude agents` 조회가 실패하면(None) 살아 있는 세션 수를 모른다 — 0 으로 읽으면 매 tick 이 상한만큼
    또 얹어 상한이 무너지고, 같은 ssh 가 끊긴 날에는 발사가 줄줄이 실패해 승인된 이슈가 사람 몫으로 넘어간다.
    모르면 이번 tick 은 안 띄운다 — 상태·로그는 그대로이고 이유만 요약에 실린다. 조회는 이 경우에도 tick 당
    한 번이고, 조회가 돌아온 다음 tick 이 다시 센다."""
    ready = _claude_issue(conn, "승인됨 — 조회가 돌아오면 뜬다")
    asked = []

    def lookup_fails():
        asked.append(1)
        return None
    monkeypatch.setattr(issues, "_launch_agents", lookup_fails)
    n, msg = batch.fill_launch_queue()
    assert n == 0 and "살아 있는 세션 수를 모른다" in msg and "조회 실패" in msg
    assert asked == [1]
    assert _isolate_dispatch_run_claude == []
    assert tracker.get(conn, ready)["state"] == "open"
    assert not [e for e in tracker.logs(conn, ready) if e["text"].startswith("[발사 실패]")]
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    n, msg = batch.fill_launch_queue()
    assert n == 1 and msg.startswith(f"#{ready} launched")


@pytest.mark.parametrize("line", [
    "launch-failed: rc=255 ssh — 후속 이슈는 등록됐다, 발사는 관제소에서",
    "launch-blocked: 프리플라이트 실패 — 디스크 (자원 복구 후 발사는 관제소에서)",
    "launch-skipped: 사슬이 12단 — 폭주 백스톱(MAX_AUTO_CHAIN=12), 발사는 관제소에서",
], ids=["failed", "blocked", "skipped"])
def test_fill_launch_queue_stops_at_the_first_failed_launch(conn, monkeypatch, line):
    """`launch_ready_now` 가 이슈를 사람 차례로 넘긴 줄(`launch-failed`·`launch-blocked`·`launch-skipped`)이 나오면 이번 tick 은
    거기서 멈춘다 — 체계적 실패(ssh·원격 래퍼 고장, 레지스트리 조회 실패·프리플라이트 자원 부족)는 건마다 같은 줄이
    돌아오고 그때마다 사람 몫과 알림이 쌓이므로, 한 tick 은 이슈를 최대 한 건만 사람 차례로 넘기고 나머지는 다음 tick 이
    다시 시도한다. 조정 이슈가 아닌 이슈의 `launch-blocked` 도 그래서 멈춘다(`coord.retry_later` 는 접두만 보므로
    조정 이슈인지까지 봐야 한다)."""
    first = _claude_issue(conn, "먼저")
    second = _claude_issue(conn, "다음")
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    tried = []
    outcome = [line]

    def fake(conn, iid, last, auto_next=True, why="", skip_perms_override=None, **kw):
        tried.append(iid)
        return outcome[0]
    monkeypatch.setattr(issues, "_auto_launch", fake)
    n, msg = batch.fill_launch_queue()
    assert n == 0 and tried == [first]
    assert msg.startswith(f"#{first} {line}") and f"#{second} " not in msg
    assert (tracker.get(conn, first)["state"], tracker.get(conn, first)["tags"]) == ("open", tracker.NO_LAUNCH_TAG)
    assert (tracker.get(conn, second)["state"], tracker.get(conn, second)["tags"]) == ("open", "")
    assert not [e for e in tracker.logs(conn, second) if e["text"].startswith("[발사 실패]")]
    outcome[0] = "launched · deadbeef (승인 대기열 자동 발사)"      # 다음 tick — 첫 건은 사람이 띄울 판이라 대기열에서 빠졌다
    n, msg = batch.fill_launch_queue()
    assert n == 1 and tried == [first, second]


def test_fill_launch_queue_goes_on_past_a_coordinator_issue_the_console_could_not_be_asked(
        conn, agents_ok, _isolate_dispatch_run_claude):
    """조정 이슈를 콘솔 경유로 부르다 콘솔에 못 물었다면(`launch-failed: 콘솔에 못 물어봄 — …`) 그건 보류도 안 하는
    일시 상태다(`coord.retry_later`) — 이번 tick 을 멈추지 않는다. 앞에 선 조정 이슈 하나가 콘솔이 닫힌 동안
    뒤의 일반 이슈를 전부 막으면 안 된다(그 이슈들은 콘솔 없이 ssh 로 뜬다)."""
    coordinator = _claude_issue(conn, "큰 일", tags="조정")
    plain = _claude_issue(conn, "다음")
    n, msg = batch.fill_launch_queue()
    assert n == 1
    assert msg.startswith(f"#{coordinator} launch-failed: 콘솔에 못 물어봄") and f" · #{plain} launched" in msg
    assert tracker.get(conn, coordinator)["state"] == "open"
    assert not [e for e in tracker.logs(conn, coordinator) if e["text"].startswith("[발사 실패]")]
    assert tracker.get(conn, plain)["state"] == "doing"
    assert len(_isolate_dispatch_run_claude) == 1


def test_fill_launch_queue_stops_after_a_coordinator_issue_that_really_failed(conn, monkeypatch):
    """조정 이슈라고 통째로 면제하는 것이 아니다 — 소켓·못 깨웠다 같은 진짜 실패는 `launch_ready_now` 가 사람에게 넘기므로
    그 줄에서 멈춘다(면제는 `launch_ready_now` 항목 7 의 일시 줄뿐이다)."""
    coordinator = _claude_issue(conn, "큰 일", tags="조정")
    plain = _claude_issue(conn, "다음")
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    tried = []

    def fake(conn, iid, last, auto_next=True, why="", skip_perms_override=None, **kw):
        tried.append(iid)
        return "launch-failed: 1세대 이슈 조정 세션 cccccccc 소켓 — 거부"
    monkeypatch.setattr(issues, "_auto_launch", fake)
    n, msg = batch.fill_launch_queue()
    assert n == 0 and tried == [coordinator]
    assert tracker.NO_LAUNCH_TAG in tracker.get(conn, coordinator)["tags"].split(",")
    assert tracker.get(conn, coordinator)["state"] == "open"
    assert tracker.get(conn, plain)["state"] == "open"


def test_the_live_count_is_unknown_not_zero_when_the_agents_lookup_failed(conn, monkeypatch):
    """조회 실패(None)는 0 도, DB 상태로 센 값도 아니라 None(모름)이다 — 호출자는 이번에는 안 띄운다. DB 에는
    진행 중인 클로드 이슈와 세션 행이 있어 DB 로 되접어 세면 1 이 나온다(죽은 세션이 남긴 doing 이 상한을
    영구히 잠그는 #703 최종 리뷰 I1 의 버그). 조회가 됐으면 센다(`{}` 는 조회는 됐고 산 세션이 없다는 0).
    `agents` 를 넘기면 다시 안 묻는다."""
    busy = _claude_issue(conn, "도는 중")
    tracker.add_session(conn, busy, "t0", bg_id="live0000", skip_perms=1)
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (busy,))
    conn.commit()
    up = {"live0000": {"id": "live0000", "state": "working", "pid": "1"}}
    monkeypatch.setattr(issues, "_launch_agents", lambda: None)
    assert issues._live_claude_active_count(conn) is None
    assert issues._live_claude_active_count(conn, None) is None
    assert issues._live_claude_active_count(conn, {}) == 0
    assert issues._live_claude_active_count(conn, up) == 1
    ended = {"live0000": {"id": "live0000", "state": "blocked", "pid": ""}}     # 막힌 채 끝난 세션(이슈 #20150)
    assert issues._live_claude_active_count(conn, ended) == 0
    monkeypatch.setattr(issues, "_launch_agents", lambda: up)
    assert issues._live_claude_active_count(conn) == 1

    def boom():
        raise AssertionError("이미 조회한 agents 를 넘겼는데 다시 물었다")
    monkeypatch.setattr(issues, "_launch_agents", boom)
    assert issues._live_claude_active_count(conn, up) == 1


def test_fill_launch_queue_follows_the_throughput_level(conn, monkeypatch, _isolate_dispatch_run_claude):
    """처리량 단계(이슈 #20511 판 2) — 높음이면 기준 1 이 2 로(max(1, min(2, 6))), 멈춤이면 대기열을 보지도 않는다."""
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    ids = [_claude_issue(conn, f"대기 {i}") for i in range(3)]
    tracker.setting_set(conn, "launch.queue_cap", "1")
    tracker.setting_set(conn, "launch.pace", "high")
    assert batch.fill_launch_queue()[0] == 2
    assert [tracker.get(conn, i)["state"] for i in ids] == ["doing", "doing", "open"]
    tracker.setting_set(conn, "launch.pace", "stop")
    monkeypatch.setattr(issues, "_launch_agents", lambda: (_ for _ in ()).throw(AssertionError("멈춤인데 물었다")))
    assert batch.fill_launch_queue() == (0, "")
