"""이슈 목록 고정 순서(이슈 #20011 판 1) — `issue.pin_rank` 와 그 두 저장 길.

고정하면 고정 구획 끝에 붙고(pin_rank = 지금 최댓값 + 1), 해제하면 NULL 이 된다. 순서는 사람이 끌어 바꿀 때까지
그대로다. **`_ORDER`·`_QUEUE_ORDER` 에는 넣지 않는다** — 그 정렬은 plan 예측 큐 같은 여러 화면이 함께 쓴다
(`tracker.set_pinned` docstring 의 계약). 끌기 저장은 두 길이다: 차례별 보기의 `POST /issues/pin-order`, 상태별 목록의
`/issues/reorder`(rank 를 쓴 뒤 같은 ids 로 `pin_order` 를 한 번 더)."""
import re

from helpers import LiveConsole, new_issue

import issues
import tracker


def _conn():
    return tracker.connect()


def _pr(conn, iid):
    return tracker.get(conn, iid)["pin_rank"]


# ── tracker ──────────────────────────────────────────────────────────────────

def test_pin_rank_never_enters_shared_orders():
    assert "pin" not in tracker._ORDER and "pin" not in tracker._QUEUE_ORDER


def test_pinning_appends_to_the_end_and_unpin_clears():
    conn = _conn()
    a, b, c = (new_issue(conn, t) for t in ("가", "나", "다"))
    for i in (a, b, c):
        assert tracker.set_pinned(conn, i, 1)
    assert [_pr(conn, i) for i in (a, b, c)] == [1, 2, 3]
    assert tracker.set_pinned(conn, b, 1)            # 이미 고정 — 자리를 그대로 둔다
    assert _pr(conn, b) == 2
    assert tracker.set_pinned(conn, a, 0)
    row = tracker.get(conn, a)
    assert row["pinned"] == 0 and row["pin_rank"] is None
    d = new_issue(conn, "라")
    tracker.set_pinned(conn, d, 1)                   # 해제된 자리를 메우지 않고 끝에 붙는다
    assert _pr(conn, d) == 4
    assert not tracker.set_pinned(conn, 999999, 1)    # 없는 이슈는 거짓(옛 계약)
    conn.close()


def test_set_pinned_keeps_updated():
    conn = _conn()
    a = new_issue(conn, "가")
    before = tracker.get(conn, a)["updated"]
    tracker.set_pinned(conn, a, 1)
    tracker.set_pinned(conn, a, 0)
    assert tracker.get(conn, a)["updated"] == before
    conn.close()


def test_pin_order_writes_only_pin_rank():
    conn = _conn()
    a, b, c = (new_issue(conn, t) for t in ("가", "나", "다"))
    for i in (a, b, c):
        tracker.set_pinned(conn, i, 1)
    tracker.reorder(conn, [a, b, c])
    before = {i: (tracker.get(conn, i)["rank"], tracker.get(conn, i)["updated"]) for i in (a, b, c)}
    assert tracker.pin_order(conn, [str(c), a, b])
    assert [_pr(conn, i) for i in (c, a, b)] == [1, 2, 3]
    assert {i: (tracker.get(conn, i)["rank"], tracker.get(conn, i)["updated"]) for i in (a, b, c)} == before
    conn.close()


def test_pin_order_leaves_unlisted_pins_and_unpinned_rows_alone():
    conn = _conn()
    a, b, c = (new_issue(conn, t) for t in ("가", "나", "다"))
    tracker.set_pinned(conn, a, 1)
    tracker.set_pinned(conn, b, 1)
    assert tracker.pin_order(conn, [c, b])           # c 는 고정이 아니다 — 차례 1 을 받아도 쓰지 않는다
    assert _pr(conn, c) is None and _pr(conn, b) == 2 and _pr(conn, a) == 1
    conn.close()


def test_pin_order_rejects_bad_ids_without_writing():
    conn = _conn()
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    tracker.set_pinned(conn, a, 1)
    tracker.set_pinned(conn, b, 1)
    for bad in ([], [a, "x"], [a, a], ["-1"]):
        assert tracker.pin_order(conn, bad) is False
    assert (_pr(conn, a), _pr(conn, b)) == (1, 2)
    conn.close()


def test_pin_order_reaches_the_pinned_member_through_the_chain_start():
    """접힌 행의 `data-rid` 는 사슬 시작점이다 — 자식만 고정이어도 시작점 id 로 그 자식의 pin_rank 가 써진다."""
    conn = _conn()
    root = new_issue(conn, "뿌리")
    child = new_issue(conn, "후속", parent_id=root)
    other = new_issue(conn, "딴것")
    tracker.set_pinned(conn, other, 1)
    tracker.set_pinned(conn, child, 1)
    assert (_pr(conn, other), _pr(conn, child)) == (1, 2)
    assert tracker.pin_order(conn, [root, other])
    assert (_pr(conn, child), _pr(conn, other)) == (1, 2)
    assert _pr(conn, root) is None
    conn.close()


def test_collapse_chains_carries_min_pin_rank():
    conn = _conn()
    root = new_issue(conn, "뿌리")
    child = new_issue(conn, "후속", parent_id=root)
    lone = new_issue(conn, "혼자")
    tracker.update(conn, root, state="done")
    tracker.set_pinned(conn, lone, 1)
    tracker.set_pinned(conn, root, 1)
    rows = {r["id"]: r for r in tracker.collapse_chains(conn, tracker.list_issues(conn))}
    conn.close()
    assert rows[child]["_pinned"] == 1 and rows[child]["_pin_rank"] == 2
    assert rows[lone]["_pin_rank"] == 1


def test_pin_key_prefers_collapsed_rank_and_puts_legacy_first():
    """NULL(옛 코드가 꽂은 고정)은 **앞**이다 — 새 고정이 끝에 붙는다는 규칙이 옛 고정 위로 뛰어오르지 않게."""
    rows = [{"id": 1, "pin_rank": None}, {"id": 2, "_pin_rank": 3, "pin_rank": 9}, {"id": 3, "pin_rank": 1},
            {"id": 4, "_pin_rank": None, "pin_rank": 0}]
    assert [r["id"] for r in sorted(rows, key=tracker.pin_key)] == [1, 4, 3, 2]


def test_new_pin_lands_after_legacy_pins():
    conn = _conn()
    a, b, c = (new_issue(conn, t) for t in ("옛1", "옛2", "새"))
    conn.execute("UPDATE issue SET pinned=1, pin_rank=NULL WHERE id IN (?,?)", (a, b))   # 옛 코드가 꽂은 고정
    conn.commit()
    tracker.set_pinned(conn, c, 1)
    rows = [r for r in tracker.collapse_chains(conn, tracker.list_issues(conn)) if r["_pinned"]]
    conn.close()
    order = [r["id"] for r in sorted(rows, key=tracker.pin_key)]
    assert order[-1] == c and set(order[:2]) == {a, b}
    html = issues.render_issues_page("tok")
    assert _live_block(html)[-1] == c


def test_pin_order_reuses_the_targets_slots_and_never_touches_unlisted_pins():
    """거른 목록(C·D 만)에서 D 를 C 위로 — C·D 는 자기들 자리(3·4)를 맞바꿀 뿐 A·B 사이로 끼지 않는다."""
    conn = _conn()
    a, b, c, d = (new_issue(conn, t) for t in "ABCD")
    for i in (a, b, c, d):
        tracker.set_pinned(conn, i, 1)
    assert tracker.pin_order(conn, [d, c])
    assert [_pr(conn, i) for i in (a, b, c, d)] == [1, 2, 4, 3]
    conn.close()


def test_pin_order_gives_null_targets_slots_after_the_max():
    conn = _conn()
    a, b, c = (new_issue(conn, t) for t in "ABC")
    tracker.set_pinned(conn, a, 1)
    tracker.set_pinned(conn, b, 1)
    conn.execute("UPDATE issue SET pinned=1, pin_rank=NULL WHERE id=?", (c,))
    conn.commit()
    assert tracker.pin_order(conn, [c, b])        # b 의 자리 2 와 새 자리 3(최댓값 + 1)을 차례대로 나눠 준다
    assert (_pr(conn, a), _pr(conn, c), _pr(conn, b)) == (1, 2, 3)
    conn.close()


# ── issues · console ─────────────────────────────────────────────────────────

def _live_block(html):
    """상태별 목록의 고정 구획 행 번호 차례."""
    i = html.index('data-sect="pin"')
    j = html.index('data-sect="doing"', i)
    return [int(x) for x in re.findall(r'data-sid="(\d+)"', html[i:j])]


def test_status_list_pin_section_follows_pin_rank():
    conn = _conn()
    a, b, c = (new_issue(conn, t) for t in ("가", "나", "다"))
    for i in (a, b, c):
        tracker.set_pinned(conn, i, 1)
    tracker.pin_order(conn, [b, c, a])
    conn.close()
    html = issues.render_issues_page("tok")
    assert _live_block(html) == [b, c, a]


def test_reorder_carries_pin_order_into_pin_rank():
    conn = _conn()
    a, b, c = (new_issue(conn, t) for t in ("가", "나", "다"))
    tracker.set_pinned(conn, a, 1)
    tracker.set_pinned(conn, b, 1)
    conn.close()
    code, body, _ = issues.handle_reorder({"ids": [f"{b},{a},{c}"], "pin": ["1"]})
    assert (code, body) == (200, "ok")
    conn = _conn()
    assert (_pr(conn, b), _pr(conn, a), _pr(conn, c)) == (1, 2, None)
    assert tracker.get(conn, b)["rank"] == 1
    conn.close()


def test_drop_into_pin_section_keeps_the_dropped_place():
    conn = _conn()
    a, b, c = (new_issue(conn, t) for t in ("가", "나", "다"))
    tracker.set_pinned(conn, a, 1)
    tracker.set_pinned(conn, b, 1)
    conn.close()
    code, body, _ = issues.handle_reorder({"ids": [f"{a},{c},{b}"], "to": ["pin"], "sid": [str(c)], "pin": ["1"]})
    assert (code, body) == (200, "ok")
    conn = _conn()
    assert tracker.get(conn, c)["pinned"] == 1
    assert (_pr(conn, a), _pr(conn, c), _pr(conn, b)) == (1, 2, 3)
    conn.close()


def test_drag_out_of_pin_section_unpins_and_clears_rank():
    """두 상태 매트릭스 — `pin=1` 이 실린 구획 이동 `to=doing` 은 종전대로 핀을 풀고(pin_rank 도 지움), 남은 고정 차례는 그대로."""
    conn = _conn()
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    tracker.set_pinned(conn, a, 1)
    tracker.set_pinned(conn, b, 1)
    conn.close()
    code, body, _ = issues.handle_reorder({"ids": [f"{a},{b}"], "to": ["doing"], "sid": [str(b)], "pin": ["1"]})
    assert (code, body) == (200, "ok")
    conn = _conn()
    rb = tracker.get(conn, b)
    assert (rb["pinned"], rb["pin_rank"], rb["state"]) == (0, None, "doing")
    assert (tracker.get(conn, a)["pinned"], _pr(conn, a)) == (1, 1)
    conn.close()


def test_reorder_without_pin_flag_leaves_pin_rank_alone():
    """`/plan` 예측 큐도 `/issues/reorder` 를 쓴다 — 거기서 끈 순서가 고정 차례를 바꾸면 안 된다(`pin=1` 은 상태별 목록만)."""
    conn = _conn()
    a, b, c = (new_issue(conn, t) for t in ("가", "나", "다"))
    tracker.set_pinned(conn, a, 1)
    tracker.set_pinned(conn, b, 1)
    conn.close()
    assert issues.handle_reorder({"ids": [f"{c},{b},{a}"]})[:2] == (200, "ok")
    conn = _conn()
    assert (_pr(conn, a), _pr(conn, b)) == (1, 2) and tracker.get(conn, c)["rank"] == 1
    conn.close()


def test_only_status_list_container_carries_pin_order():
    import plan
    conn = _conn()
    a = new_issue(conn, "가")
    tracker.set_pinned(conn, a, 1)
    conn.close()
    html = issues.render_issues_page("tok")
    assert re.search(r'<div class="rows" data-reorder="1" data-token="tok" data-pin-carry>', html)
    page = plan.render_page("tok")
    assert "data-reorder=" in page and "data-pin-carry" not in page        # 예측 큐는 고정 차례를 옮기지 않는다
    js = open(issues.__file__.rsplit("/", 1)[0] + "/web/reorder.js", encoding="utf-8").read()
    assert "data-pin-carry" in js and "'&pin=1'" in js


def test_chain_unpin_from_sheet_unpins_every_pinned_member():
    """사슬 구성원 any 로 「고정 해제」를 보였으면 해제도 사슬 전체다 — 표시 행만 토글하면 그 행까지 고정되어 영영 못 빠진다."""
    conn = _conn()
    root = new_issue(conn, "뿌리")
    tracker.set_pinned(conn, root, 1)
    child = new_issue(conn, "후속", parent_id=root)
    tracker.update(conn, root, state="done")
    conn.close()
    code, _b, loc = issues.handle_pin(child, {"back": ["flow"], "on": ["0"]})
    assert (code, loc) == (200, "/issues")
    conn = _conn()
    assert tracker.get(conn, root)["pinned"] == 0 and tracker.get(conn, child)["pinned"] == 0
    assert tracker.get(conn, root)["pin_rank"] is None
    conn.close()
    issues.handle_pin(child, {"back": ["flow"], "on": ["1"]})
    issues.handle_pin(child, {"back": ["flow"], "on": ["1"]})          # 뜻이 명시라 두 번 눌러도 고정 그대로
    conn = _conn()
    assert tracker.get(conn, child)["pinned"] == 1 and tracker.get(conn, root)["pinned"] == 0
    conn.close()


def test_pin_without_intent_keeps_the_old_toggle():
    """상세 머리 PIN 단추·상태별 행 메뉴는 `on` 없이 보낸다 — 종전 토글 그대로."""
    conn = _conn()
    a = new_issue(conn, "가")
    conn.close()
    for want in (1, 0, 1):
        issues.handle_pin(a, {})
        conn = _conn()
        assert tracker.get(conn, a)["pinned"] == want
        conn.close()


def test_pin_from_flow_sheet_returns_to_the_flow_list():
    conn = _conn()
    a = new_issue(conn, "가")
    conn.close()
    code, _body, loc = issues.handle_pin(a, {"back": ["flow"]})
    assert code == 200 and loc == "/issues"
    code, _body, loc = issues.handle_pin(a, {})
    assert loc == f"/issues/{a}"
    conn = _conn()
    assert tracker.get(conn, a)["pinned"] == 0
    conn.close()


def test_handle_pin_order_ok_and_refusal():
    conn = _conn()
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    tracker.set_pinned(conn, a, 1)
    tracker.set_pinned(conn, b, 1)
    conn.close()
    assert issues.handle_pin_order({"ids": [f"{b},{a}"]}) == (200, "ok", "")
    assert issues.handle_pin_order({"ids": ["x"]})[:2] == (400, "bad ids")
    assert issues.handle_pin_order({})[:2] == (400, "bad ids")
    conn = _conn()
    assert (_pr(conn, b), _pr(conn, a)) == (1, 2)
    conn.close()


def test_pin_order_route_needs_token_and_answers_plain(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = _conn()
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    tracker.set_pinned(conn, a, 1)
    tracker.set_pinned(conn, b, 1)
    conn.close()
    with LiveConsole() as c:
        code, _loc, body = c.post("/issues/pin-order", {"ids": f"{b},{a}"}, token="tok")
        assert code == 200 and body.strip() == "ok"
        code, _loc, _body = c.post("/issues/pin-order", {"ids": f"{a},{b}"}, token="bad")
        assert code == 403
    conn = _conn()
    assert (_pr(conn, b), _pr(conn, a)) == (1, 2)
    conn.close()


def test_adding_the_column_numbers_legacy_pins_in_list_order():
    """옛 DB(칸 없음)의 고정은 칸을 덧붙이는 순간 지금 목록 차례대로 1..N 을 받는다 — 비워 두면 두 화면이 옛 고정의 차례를
    제 정렬대로 달리 보인다(이슈 #20011)."""
    conn = _conn()
    a, b, c = (new_issue(conn, t) for t in ("가", "나", "다"))
    tracker.reorder(conn, [c, a, b])
    conn.execute("UPDATE issue SET pinned=1 WHERE id IN (?, ?)", (a, c))
    conn.execute("DROP VIEW issue_task")
    conn.execute("ALTER TABLE issue DROP COLUMN pin_rank")
    conn.commit()
    conn.close()
    conn = _conn()                                    # 덧붙임 열 적용이 칸을 다시 더하고 채운다
    assert (_pr(conn, c), _pr(conn, a), _pr(conn, b)) == (1, 2, None)
    d = new_issue(conn, "라")
    tracker.set_pinned(conn, d, 1)
    assert _pr(conn, d) == 3                          # 새 고정은 그 뒤 끝
    conn.close()
