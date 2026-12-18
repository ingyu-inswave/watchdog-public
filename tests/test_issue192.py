"""이슈 #192 — 선행 관계(issue_dep). spec: specs/2026-08-27-issue-deps-design.md"""
import pytest

import tracker


@pytest.fixture(autouse=True)
def _tmp_db(tmp_path, monkeypatch):
    """라이브 ~/.watchdog/tracker.db 를 절대 건드리지 않는다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))


def _three(conn):
    a = tracker.create(conn, "선행 A", size="M")
    b = tracker.create(conn, "중간 B", size="M")
    c = tracker.create(conn, "후행 C", size="M")
    return a, b, c


def test_add_and_deps_of_roundtrip():
    conn = tracker.connect()
    a, b, _ = _three(conn)
    assert tracker.add_dep(conn, b, a) is None
    got = tracker.deps_of(conn, b)
    assert [r["id"] for r in got] == [a]
    conn.close()


def test_add_dep_rejects_self_missing_done():
    conn = tracker.connect()
    a, b, _ = _three(conn)
    assert tracker.add_dep(conn, a, a)          # 자기 자신 → 사유 문자열
    assert tracker.add_dep(conn, a, 9999)       # 없는 이슈
    tracker.update(conn, b, state="done")
    assert tracker.add_dep(conn, a, b)          # done 선행 → 무의미 거절
    conn.close()


def test_add_dep_rejects_cycle_direct_and_indirect():
    conn = tracker.connect()
    a, b, c = _three(conn)
    assert tracker.add_dep(conn, b, a) is None   # b 는 a 를 기다림
    assert tracker.add_dep(conn, c, b) is None   # c 는 b 를 기다림
    assert tracker.add_dep(conn, a, b)           # 직접 순환 거절
    assert tracker.add_dep(conn, a, c)           # 간접 순환 거절
    conn.close()


def test_remove_dep_and_idempotent_readd():
    conn = tracker.connect()
    a, b, _ = _three(conn)
    tracker.add_dep(conn, b, a)
    tracker.add_dep(conn, b, a)                  # INSERT OR IGNORE — 중복 무해
    tracker.remove_dep(conn, b, a)
    assert tracker.deps_of(conn, b) == []
    conn.close()


def test_open_blockers_map_batch_and_done_excluded():
    conn = tracker.connect()
    a, b, c = _three(conn)
    tracker.add_dep(conn, c, a)
    tracker.add_dep(conn, c, b)
    m = tracker.open_blockers_map(conn, [a, b, c])
    assert m == {c: [a, b]}                      # 선행 없는 행은 키 자체가 없다
    tracker.update(conn, a, state="done")
    assert tracker.open_blockers_map(conn, [c]) == {c: [b]}
    conn.close()


def test_unblocked_by_done_only_when_all_cleared():
    conn = tracker.connect()
    a, b, c = _three(conn)
    tracker.add_dep(conn, c, a)
    tracker.add_dep(conn, c, b)
    tracker.update(conn, a, state="done")
    assert tracker.unblocked_by_done(conn, a) == []       # b 가 아직 열림
    tracker.update(conn, b, state="done")
    got = tracker.unblocked_by_done(conn, b)
    assert [r["id"] for r in got] == [c]
    conn.close()


def test_unblocked_by_done_skips_done_dependents():
    conn = tracker.connect()
    a, b, _ = _three(conn)
    tracker.add_dep(conn, b, a)
    tracker.update(conn, b, state="done")        # 기다리던 쪽이 먼저 닫힘
    tracker.update(conn, a, state="done")
    assert tracker.unblocked_by_done(conn, a) == []
    conn.close()


def test_dep_candidates_excludes_self_existing_cycle_done():
    conn = tracker.connect()
    a, b, c = _three(conn)
    d = tracker.create(conn, "완료 D", size="M")
    tracker.update(conn, d, state="done")
    tracker.add_dep(conn, b, a)                  # b→a
    ids = {r["id"] for r in tracker.dep_candidates(conn, a)}
    assert a not in ids                          # 자신
    assert b not in ids                          # a 의 선행으로 b 를 걸면 순환
    assert d not in ids                          # done
    assert c in ids
    ids_b = {r["id"] for r in tracker.dep_candidates(conn, b)}
    assert a not in ids_b                        # 이미 선행
    conn.close()


def test_delete_clears_dep_both_directions():
    conn = tracker.connect()
    a, b, c = _three(conn)
    tracker.add_dep(conn, b, a)                  # b 가 a 를 기다림
    tracker.add_dep(conn, c, b)                  # c 가 b 를 기다림
    tracker.delete(conn, b)
    rows = list(conn.execute("SELECT * FROM issue_dep"))
    assert rows == []                            # 양방향 모두 소거
    conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# Task 2 — 라우팅 + handle_dep 테스트

import console
import issues
import preflight


def test_parse_issue_path_accepts_dep_action():
    """화이트리스트가 첫 관문 — 여기 없으면 폼 elif 는 영영 안 불린다
    (2026-08-15·08-19 두 번 밟은 함정)."""
    assert console.parse_issue_path("/issues/7/dep") == (7, "dep")
    assert console.parse_issue_path("/issues/7/dep/x") == (None, "")


def test_console_routes_dep_before_catchall():
    """폼 elif 누락 시 catch-all(handle_update)이 제목·본문을 비운다 —
    소스 스캔으로 배선을 고정(test_reinterpret_parent 관용)."""
    # 이슈 #737 — 소스 글자 대신 동작 표를 실제로 지나가 잰다.
    from helpers import issue_action_dispatch
    assert issue_action_dispatch("dep") == ["handle_dep"]


def test_handle_dep_add_del_and_reject():
    conn = tracker.connect()
    a = tracker.create(conn, "선행", size="M")
    b = tracker.create(conn, "후행", size="M")
    conn.close()
    code, _body, loc = issues.handle_dep(
        b, {"op": ["add"], "dep_id": [str(a)], "back": [f"/issues/{b}"]})
    assert (code, loc) == (200, f"/issues/{b}")
    code, body, _loc = issues.handle_dep(
        a, {"op": ["add"], "dep_id": [str(b)]})   # 순환 → 사유 화면
    assert code == 400 and "순환" in body
    code, _body, _loc = issues.handle_dep(
        b, {"op": ["del"], "dep_id": [str(a)], "back": [f"/issues/{b}"]})
    assert code == 200
    code, _body, _loc = issues.handle_dep(
        b, {"op": ["add"], "dep_id": ["abc"]})    # 숫자 아님
    assert code == 400


# ─────────────────────────────────────────────────────────────────────────────
# Task 3 — 화면: 상세 카드 + 목록·오늘 대기 알약


def test_issue_rows_blocked_pill_only_when_open_blockers():
    conn = tracker.connect()
    a = tracker.create(conn, "선행", size="M")
    b = tracker.create(conn, "후행", size="M")
    tracker.add_dep(conn, b, a)
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM issue ORDER BY id")]
    blockers = tracker.open_blockers_map(conn, [r["id"] for r in rows])
    conn.close()
    html = issues.issue_rows(rows, "tok", "/issues", blockers=blockers)
    assert f"대기 #{a}" in html
    assert "hourglass_top" in html
    html2 = issues.issue_rows(rows, "tok", "/issues")   # 미전달 → 알약 없음
    assert "대기 #" not in html2


def test_detail_has_dep_card_with_candidates():
    conn = tracker.connect()
    a = tracker.create(conn, "선행", size="M")
    b = tracker.create(conn, "후행", size="M")
    tracker.add_dep(conn, b, a)
    conn.close()
    # render_issue_page 가 아니라 실제 시그니처(token, iid) — 기존 상세
    # 테스트(tests/test_issue142.py 등)가 이 순서로 호출한다.
    code, html = issues.render_issue_detail("tok", b)
    assert code == 200
    assert "선행 이슈" in html and f'action="/issues/{b}/dep"' in html


# ─────────────────────────────────────────────────────────────────────────────
# Task 4 — 발사 인터스티셜 절 + 프롬프트 선행 블록


def test_session_prompt_no_deps_has_no_dep_block():
    """선행 없는 이슈는 절 자체가 없다 — 전문 바이트 동일은 test_projects 의
    기존 등가 테스트가 고정한다(이 판에서 그 테스트가 그대로 초록이어야 한다)."""
    conn = tracker.connect()
    iid = tracker.create(conn, "그냥 이슈", body="본문", size="M")
    row = tracker.get(conn, iid)
    conn.close()
    assert "선행 이슈" not in issues.session_prompt(row)


def test_session_prompt_injects_dep_block():
    conn = tracker.connect()
    a = tracker.create(conn, "선행 A", size="M")
    b = tracker.create(conn, "후행 B", body="본문", size="M")
    tracker.add_dep(conn, b, a)
    row = tracker.get(conn, b)
    conn.close()
    p = issues.session_prompt(row)
    assert "선행 이슈" in p and f"#{a} 선행 A — 미완" in p


def test_preflight_blocks_on_open_deps_and_pf_force_passes(monkeypatch):
    """missing_ms 등 다른 신호가 같이 뜨지 않도록 이정표를 채운 본문 +
    도달성 검사 초록으로 픽스처를 좁힌다(test_issue107.py
    test_preflight_page_passes_when_green_and_milestone_present 관용)."""
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    conn = tracker.connect()
    a = tracker.create(conn, "선행 A", size="M")
    b = tracker.create(conn, "후행 B",
                       body=issues.apply_milestone("본문", "계획"), size="M")
    tracker.add_dep(conn, b, a)
    row = tracker.get(conn, b)
    conn.close()
    page = issues._preflight_page(b, row, {})
    assert page and "선행 미완" in page and f"#{a}" in page
    tracker_conn = tracker.connect()
    tracker.update(tracker_conn, a, state="done")
    row = tracker.get(tracker_conn, b)
    tracker_conn.close()
    assert issues._preflight_page(b, row, {}) == ""   # 선행 완료 → 통과


# ─────────────────────────────────────────────────────────────────────────────
# Task 5 — 해제 ntfy: done 전이 2경로 + notify.KINDS


def test_close_emits_unblocked_notify(monkeypatch):
    import notify
    sent = []
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: sent.append((kind, title, kw)))
    conn = tracker.connect()
    a = tracker.create(conn, "선행 A", size="M")
    b = tracker.create(conn, "후행 B", size="M")
    tracker.add_dep(conn, b, a)
    conn.close()
    issues.handle_close_api(a, "완료", no_report="스모크 — 리포트 불요",
                            end="완료")
    hits = [s for s in sent if s[0] == "dep_unblocked"]
    assert len(hits) == 1 and f"#{b}" in hits[0][1]


def test_close_no_notify_when_still_blocked(monkeypatch):
    import notify
    sent = []
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: sent.append((kind, title, kw)))
    conn = tracker.connect()
    a = tracker.create(conn, "선행 A", size="M")
    b = tracker.create(conn, "선행 B", size="M")
    c = tracker.create(conn, "후행 C", size="M")
    tracker.add_dep(conn, c, a)
    tracker.add_dep(conn, c, b)
    conn.close()
    issues.handle_close_api(a, "완료", no_report="스모크 — 리포트 불요",
                            end="완료")
    assert not [s for s in sent if s[0] == "dep_unblocked"]   # b 가 남았다


def test_state_done_via_form_emits_unblocked(monkeypatch):
    import notify
    sent = []
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: sent.append((kind, title, kw)))
    conn = tracker.connect()
    a = tracker.create(conn, "선행 A", size="M")
    b = tracker.create(conn, "후행 B", size="M")
    tracker.add_dep(conn, b, a)
    conn.close()
    issues.handle_state(a, {"state": ["done"], "back": ["/issues"]})
    assert [s for s in sent if s[0] == "dep_unblocked"]


def test_notify_kinds_has_dep_unblocked():
    import notify
    assert "dep_unblocked" in notify.KINDS


# ─────────────────────────────────────────────────────────────────────────────
# 최종 리뷰(2026-08-27) F1 — 나머지 두 done 전이 경로도 같은 해제 ntfy


def test_handle_update_save_done_emits_unblocked(monkeypatch):
    import notify
    sent = []
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: sent.append((kind, title, kw)))
    conn = tracker.connect()
    a = tracker.create(conn, "선행 A", size="M")
    b = tracker.create(conn, "후행 B", size="M")
    tracker.add_dep(conn, b, a)
    conn.close()
    issues.handle_update(a, {"title": ["선행 A"], "state": ["done"]})
    hits = [s for s in sent if s[0] == "dep_unblocked"]
    assert len(hits) == 1 and f"#{b}" in hits[0][1]


def test_handle_update_save_already_done_no_emit(monkeypatch):
    """이미 done 인 이슈를 편집(제목만 등)해도 state 필드는 그대로 "done" 으로
    제출된다 — prev-state 가드가 없으면 저장할 때마다 같은 알림이 재발행된다
    (ntfy dedup 에 기대지 않는다, 최종 리뷰 F1 요구)."""
    import notify
    sent = []
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: sent.append((kind, title, kw)))
    conn = tracker.connect()
    a = tracker.create(conn, "선행 A", size="M")
    b = tracker.create(conn, "후행 B", size="M")
    tracker.add_dep(conn, b, a)
    tracker.update(conn, a, state="done")
    conn.close()
    issues.handle_update(a, {"title": ["선행 A (제목만 수정)"],
                            "state": ["done"]})
    assert not [s for s in sent if s[0] == "dep_unblocked"]


def test_handle_followup_close_parent_moves_dep_to_followup(monkeypatch):
    """후속 등록이 곧 인계라 후행은 풀리지 않고 새 후속을 기다린다(이슈 #20539) — 해제 알림은 후속이 닫힐 때 나간다."""
    import notify
    sent = []
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: sent.append((kind, title, kw)))
    conn = tracker.connect()
    a = tracker.create(conn, "선행 A", size="M")
    b = tracker.create(conn, "후행 B", size="M")
    tracker.add_dep(conn, b, a)
    conn.close()
    code, _body, loc = issues.handle_followup(
        a, {"title": ["후속 잔여"], "close_parent": ["1"]})
    assert code == 200 and loc.startswith("/issues/")
    assert not [s for s in sent if s[0] == "dep_unblocked"]
    new = int(loc.rsplit("/", 1)[1])
    issues.handle_update(new, {"title": ["후속 잔여"], "state": ["done"]})
    hits = [s for s in sent if s[0] == "dep_unblocked"]
    assert len(hits) == 1 and f"#{b}" in hits[0][1]


# ─────────────────────────────────────────────────────────────────────────────
# 최종 리뷰(2026-08-27) I2 수리 — 병합은 선행을 복사 승계한다(원본 간선 보존)


def test_merge_inherits_inbound_deps():
    """X → src1(병합 원본) ⇒ 병합 후 X → new_id 로 승계. src1 은 done 이라
    open_blockers_map 에서 빠지고 new_id 만 남는다."""
    conn = tracker.connect()
    src1 = tracker.create(conn, "원본1", size="M")
    src2 = tracker.create(conn, "원본2", size="M")
    x = tracker.create(conn, "대기 X", size="M")
    tracker.add_dep(conn, x, src1)
    new_id, err = tracker.merge_register(conn, [src1, src2], "병합본", "")
    assert err is None
    assert tracker.open_blockers_map(conn, [x]) == {x: [new_id]}
    conn.close()


def test_merge_inherits_outbound_deps():
    """src1 → Y(열린 선행) ⇒ 병합 후 new_id → Y 로 승계."""
    conn = tracker.connect()
    src1 = tracker.create(conn, "원본1", size="M")
    src2 = tracker.create(conn, "원본2", size="M")
    y = tracker.create(conn, "선행 Y", size="M")
    tracker.add_dep(conn, src1, y)
    new_id, err = tracker.merge_register(conn, [src1, src2], "병합본", "")
    assert err is None
    got = {r["id"] for r in tracker.deps_of(conn, new_id)}
    assert y in got
    conn.close()


def test_merge_skips_internal_edges_between_sources():
    """src1 → src2(둘 다 병합 원본) — 양쪽 다 이 병합으로 닫히니 new_id 에
    자기참조·잡음 간선을 만들지 않는다."""
    conn = tracker.connect()
    src1 = tracker.create(conn, "원본1", size="M")
    src2 = tracker.create(conn, "원본2", size="M")
    tracker.add_dep(conn, src1, src2)
    new_id, err = tracker.merge_register(conn, [src1, src2], "병합본", "")
    assert err is None
    assert tracker.deps_of(conn, new_id) == []
    rows = list(conn.execute(
        "SELECT * FROM issue_dep WHERE issue_id=? OR dep_id=?",
        (new_id, new_id)))
    assert rows == []
    conn.close()


def test_merge_skips_inbound_from_done_dependent():
    """이미 done 인 X 가 X → src1 을 걸어 뒀어도 승계하지 않는다 — done 이슈는
    더 이상 아무것도 기다리지 않는다."""
    conn = tracker.connect()
    src1 = tracker.create(conn, "원본1", size="M")
    src2 = tracker.create(conn, "원본2", size="M")
    x = tracker.create(conn, "이미 완료 X", size="M")
    tracker.add_dep(conn, x, src1)
    tracker.update(conn, x, state="done")
    new_id, err = tracker.merge_register(conn, [src1, src2], "병합본", "")
    assert err is None
    rows = list(conn.execute(
        "SELECT * FROM issue_dep WHERE issue_id=? AND dep_id=?", (x, new_id)))
    assert rows == []
    conn.close()


def test_merge_rollback_restores_original_dep_edges():
    """복사 승계라 원본 간선은 그대로 남는다 — 롤백은 delete() 의 양방향
    소거만으로 X → src1 을 되살린다(별도 간선 원장 불필요, 롤백 대칭)."""
    conn = tracker.connect()
    src1 = tracker.create(conn, "원본1", size="M")
    src2 = tracker.create(conn, "원본2", size="M")
    x = tracker.create(conn, "대기 X", size="M")
    tracker.add_dep(conn, x, src1)
    new_id, err = tracker.merge_register(conn, [src1, src2], "병합본", "")
    assert err is None
    assert tracker.open_blockers_map(conn, [x]) == {x: [new_id]}
    restored, rerr = tracker.merge_rollback(conn, new_id)
    assert rerr is None and sorted(restored) == sorted([src1, src2])
    assert tracker.open_blockers_map(conn, [x]) == {x: [src1]}
    conn.close()
