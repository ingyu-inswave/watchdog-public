"""이슈 드래그 상태 전환(이슈 #138) — 구획 간 드래그 한 제출의 계약.

한 판의 세 겹이 서로를 깨는데 각자 초록일 수 있어 한 그물에 둔다: ① 구획 →
(pinned, state) 매핑(순수) ② 한 제출에 순서와 상태를 함께 적용하는 서버 계약
③ 그 계약이 실제로 발화하도록 화면이 내는 표식·JS 문자열.
"""
import issues
import tracker
import ui
from helpers import inline_assets

# 「완료」 줄의 여는 마커(이슈 #2344 판단 35 — 완료 접이 카드를 갈음했다).
# class 까지 잡아야 미결 카드가 아닌 그 줄 하나만 문다.
_DONE_CARD = '<div class="card iss-done"'


def _conn():
    return tracker.connect()


def _state(iid):
    conn = _conn()
    try:
        return tracker.get(conn, iid)["state"]
    finally:
        conn.close()


def _row(iid):
    conn = _conn()
    try:
        return tracker.get(conn, iid)
    finally:
        conn.close()


def _ranks():
    conn = _conn()
    try:
        return {r["id"]: r["rank"]
                for r in conn.execute("SELECT id,rank FROM issue")}
    finally:
        conn.close()


def _logs(iid):
    conn = _conn()
    try:
        return [e["text"] for e in tracker.logs(conn, iid)]
    finally:
        conn.close()


def _decision(iid, text):
    """`[결정 필요]` 로그 + 매칭 결정 행을 실 경로(issues.handle_log)로 함께
    만든다(이슈 #404). 이 파일의 게이트 테스트들은 원래 로그 한 줄만으로
    미응답 결정을 흉내냈는데, 판정 원천이 issue_decision 으로 바뀌어 로그만
    으로는 게이트가 안 걸린다. 발송은 conftest 의 `_isolate_sinks` 가
    `notify._dispatch` 를 스텁으로 막아 이미 무해하다(직접 `publish` 를 부르는 길도 같은 곳에서 막는다)."""
    issues.handle_log(iid, {"text": [text], "back": [""]})


# ── 구획 → (pinned, state) 매핑(순수) ───────────────────────────────────

def test_drag_target_maps_each_bucket():
    """네 구획의 목표값. `None` = 그대로 둔다."""
    assert issues.drag_target({"state": "open"}, "doing") == (0, "doing")
    assert issues.drag_target({"state": "open"}, "done") == (0, "done")
    assert issues.drag_target({"state": "doing"}, "wait") == (0, "open")
    assert issues.drag_target({"state": "done"}, "wait") == (0, "open")


def test_drag_target_wait_keeps_hold_and_open():
    """대기 구획은 open 과 hold 를 함께 담는다 — 구획 안에서 순서만 옮긴
    보류가 조용히 풀리면 안 된다."""
    assert issues.drag_target({"state": "hold"}, "wait") == (0, None)
    assert issues.drag_target({"state": "open"}, "wait") == (0, None)


def test_drag_target_pin_does_not_touch_state():
    """고정은 상태 축이 아니라 그 위에 얹히는 표식(#70 8항)."""
    for st in ("open", "hold", "doing", "done"):
        assert issues.drag_target({"state": st}, "pin") == (1, None)


def test_drag_target_state_buckets_unpin():
    """상태 구획으로 옮기면 핀을 푼다 — 안 풀면 렌더가 그 행을 고정 구획에
    도로 세워 '드래그가 먹지 않았다'가 된다."""
    for to in ("doing", "wait", "done"):
        assert issues.drag_target({"state": "open"}, to)[0] == 0


# ── 서버 계약: 순서만(회귀) ─────────────────────────────────────────────

def test_plain_reorder_unchanged():
    """`to` 없는 제출은 옛 계약 그대로 — /plan 순서 드래그가 여기 얹혀 산다."""
    issues.handle_create({"title": ["a"], "back": ["/"]})
    issues.handle_create({"title": ["b"], "back": ["/"]})
    assert issues.handle_reorder({"ids": ["2,1"]}) == (200, "ok", "")
    assert _ranks() == {1: 2, 2: 1}
    assert (_state(1), _state(2)) == ("open", "open")


def test_bad_bucket_rejected_before_anything_runs():
    """허용목록이 첫 관문 — 밖의 값은 400 이고 순서도 안 바뀐다."""
    issues.handle_create({"title": ["a"], "back": ["/"]})
    before = _ranks()
    for form in ({"ids": ["1"], "to": ["archive"], "sid": ["1"]},
                 {"ids": ["1"], "to": ["done"], "sid": ["x"]},
                 {"ids": ["1"], "to": ["done"]},
                 {"ids": ["1"], "sid": ["1"]}):
        assert issues.handle_reorder(form) == (400, "bad bucket", ""), form
    assert _ranks() == before


def test_missing_issue_is_404():
    issues.handle_create({"title": ["a"], "back": ["/"]})
    code, body, _ = issues.handle_reorder(
        {"ids": ["1"], "to": ["doing"], "sid": ["99"]})
    assert code == 404 and "#99" in body


# ── 서버 계약: 상태 + 순서 한 제출 ──────────────────────────────────────

def test_drop_into_doing_sets_state_and_rank_in_one_submit():
    issues.handle_create({"title": ["a"], "back": ["/"]})
    issues.handle_create({"title": ["b"], "back": ["/"]})
    assert issues.handle_reorder(
        {"ids": ["2,1"], "to": ["doing"], "sid": ["2"]}) == (200, "ok", "")
    assert _state(2) == "doing"
    assert _ranks() == {1: 2, 2: 1}


def test_drop_into_wait_reopens_doing():
    issues.handle_create({"title": ["a"], "back": ["/"]})
    issues.handle_state(1, {"state": ["doing"], "back": ["/issues"]})
    assert issues.handle_reorder(
        {"ids": ["1"], "to": ["wait"], "sid": ["1"]}) == (200, "ok", "")
    assert _state(1) == "open"


def test_drop_into_done_closes_and_ids_may_omit_it():
    """완료로 간 행은 화면에서 다른 카드로 넘어가 ids 에서 빠진다 — 남은
    행들만 재랭크되고, 옮긴 행의 rank 는 완료 전이가 지운다(tracker.update)."""
    issues.handle_create({"title": ["a"], "back": ["/"]})
    issues.handle_create({"title": ["b"], "back": ["/"]})
    assert issues.handle_reorder(
        {"ids": ["2"], "to": ["done"], "sid": ["1"]}) == (200, "ok", "")
    assert _state(1) == "done"
    assert _ranks() == {1: None, 2: 1}


def test_state_is_applied_before_rank():
    """적용 순서 계약 — 완료 전이가 rank 를 지우므로(tracker.update) 순서를
    뒤집으면 방금 매긴 순번이 완료된 행에 남는다. 화면은 완료된 행을 ids 에서
    빼지만, 계약을 순서에 기대게 두면 다음 호출자가 그 전제를 모른다."""
    issues.handle_create({"title": ["a"], "back": ["/"]})
    issues.handle_create({"title": ["b"], "back": ["/"]})
    assert issues.handle_reorder(
        {"ids": ["1,2"], "to": ["done"], "sid": ["1"]}) == (200, "ok", "")
    assert _state(1) == "done"
    assert _ranks()[1] is None


def test_last_row_to_done_with_empty_ids_is_not_bad_ids():
    """미결이 한 건뿐일 때 그걸 완료로 밀면 ids 가 빈다 — 옛 계약대로 400 을
    내면 상태는 바뀌었는데 화면엔 실패 알림이 뜬다(조용한 어긋남의 반대꼴)."""
    issues.handle_create({"title": ["a"], "back": ["/"]})
    assert issues.handle_reorder(
        {"ids": [""], "to": ["done"], "sid": ["1"]}) == (200, "ok", "")
    assert _state(1) == "done"


def test_drag_out_of_done_reopens_and_gets_rank():
    issues.handle_create({"title": ["a"], "back": ["/"]})
    issues.handle_create({"title": ["b"], "back": ["/"]})
    issues.handle_state(2, {"state": ["done"], "back": ["/issues"]})
    assert issues.handle_reorder(
        {"ids": ["2,1"], "to": ["wait"], "sid": ["2"]}) == (200, "ok", "")
    assert _state(2) == "open"
    assert _ranks() == {1: 2, 2: 1}


# ── 고정 구획 ───────────────────────────────────────────────────────────

def test_drop_into_pin_sets_flag_only():
    issues.handle_create({"title": ["a"], "back": ["/"]})
    issues.handle_state(1, {"state": ["doing"], "back": ["/issues"]})
    assert issues.handle_reorder(
        {"ids": ["1"], "to": ["pin"], "sid": ["1"]}) == (200, "ok", "")
    r = _row(1)
    assert r["pinned"] == 1 and r["state"] == "doing"


def test_drag_out_of_pin_unpins_whole_chain():
    """접힌 사슬은 **구성원 하나라도** 핀이면 핀이다(collapse_chains) —
    표시 행만 풀면 숨은 구성원 때문에 행이 고정 구획에 그대로 남는다."""
    conn = _conn()
    root = tracker.create(conn, "부모", size="M")
    kid = tracker.create(conn, "후속", parent_id=root, size="M")
    tracker.set_pinned(conn, root, 1)
    tracker.set_pinned(conn, kid, 1)
    conn.close()
    assert issues.handle_reorder(
        {"ids": [str(root)], "to": ["wait"], "sid": [str(kid)]}) \
        == (200, "ok", "")
    assert _row(root)["pinned"] == 0 and _row(kid)["pinned"] == 0


# ── 접힌 사슬: rid(순번) 와 sid(전이 대상)가 다르다 ─────────────────────

def test_chain_transition_hits_the_displayed_issue_not_the_root():
    """표시 행은 말단 미완(스펙 A)이고 rank 는 사슬 시작에 산다 — 전이가
    root 로 가면 화면이 말한 판과 다른 판이 닫힌다."""
    conn = _conn()
    root = tracker.create(conn, "판1", size="M")
    kid = tracker.create(conn, "판2", parent_id=root, size="M")
    tracker.update(conn, root, state="done")
    conn.close()
    assert issues.handle_reorder(
        {"ids": [str(root)], "to": ["doing"], "sid": [str(kid)]}) \
        == (200, "ok", "")
    assert _state(kid) == "doing"
    assert _state(root) == "done"
    assert _ranks()[root] == 1


def test_chain_row_renders_root_rid_and_representative_sid():
    conn = _conn()
    root = tracker.create(conn, "판1", size="M")
    kid = tracker.create(conn, "판2", parent_id=root, size="M")
    tracker.update(conn, root, state="done")
    conn.close()
    html = issues.render_issues_page("tok")
    assert f'data-rid="{root}" data-sid="{kid}"' in html


def test_split_chain_row_shows_and_groups_by_its_own_state():
    """분할 사슬(미완 여럿)의 표시 행은 min(live) 인데 종전 상태 표기는
    max(live) 의 것이었다 — 판1 제목 옆에 판5 의 상태가 서고, 드래그·한 탭
    완료는 판1 을 건드린다. 소제목·라벨·전이 대상이 한 이슈를 말해야 옮긴
    결과가 화면에 나타난다(라이브 실측: 열린 사슬 15개 중 4개가 다중 미완)."""
    conn = _conn()
    root = tracker.create(conn, "판1", size="M")
    last = tracker.create(conn, "판5", parent_id=root, size="M")
    tracker.update(conn, last, state="doing")     # 뒤판만 진행
    conn.close()
    html = issues.render_issues_page("tok")
    # 표시 행은 판1(min(live)) — 그 행이 대기 구획 아래 서야 한다.
    assert f'data-sid="{root}"' in html
    i_wait = html.index('data-sect="wait"')
    i_doing = html.index('data-sect="doing"')
    i_row = html.index(f'data-sid="{root}"')
    assert i_wait < i_row and i_doing < i_wait
    # 라벨도 같은 이슈를 말한다 — 행 조각만 잘라 본다(구획 소제목의 '진행'이
    # 같은 페이지에 있어 전체 문자열로 재면 가짜 통과가 된다).
    row = html[i_row:html.index("</div></div>", i_row)]
    # 이 테스트가 지키는 것은 **표시 행이 남의 상태를 말하지 않는다** 이다.
    # 이슈 #712 태스크 C 부터 미판정 열림 행은 상태 라벨을 안 낸다(「열림 ·
    # 미판정」이 같은 말을 두 번 해서다) — 그래서 "열림이 있다" 대신 "판5 의
    # 진행이 없다" + "판1 자신의 칩이 섰다" 로 같은 계약을 잰다. 다른 상태면
    # 라벨은 그대로 선다(test_issue712_row.test_other_states_keep_their_label).
    assert tracker.STATE_LABEL["doing"] not in row
    assert tracker.CHIP_LABEL["untriaged"] in row


def test_split_chain_row_moves_between_sections():
    """그 행을 진행 구획으로 끌면 진행 아래에 선다 — 이게 안 되면 이 판의
    기능이 분할 사슬(관제소가 가장 많이 쓰는 꼴)에서 통째로 죽는다."""
    conn = _conn()
    root = tracker.create(conn, "판1", size="M")
    tracker.create(conn, "판2", parent_id=root, size="M")
    conn.close()
    assert issues.handle_reorder(
        {"ids": [str(root)], "to": ["doing"], "sid": [str(root)]}) \
        == (200, "ok", "")
    html = issues.render_issues_page("tok")
    assert html.index('data-sect="doing"') < html.index(f'data-sid="{root}"')
    assert html.index(f'data-sid="{root}"') < html.index('data-sect="wait"')


def test_chain_drag_to_done_closes_only_the_displayed_round():
    """사슬 행을 완료로 밀면 **그 판만** 닫힌다(한 탭 완료 버튼과 같다) —
    남은 판이 있으면 사슬 행은 새 대표로 목록에 남는다. 완료 카드로 사라지길
    기대하면 안 된다는 것을 계약으로 박는다."""
    conn = _conn()
    root = tracker.create(conn, "판1", size="M")
    kid = tracker.create(conn, "판2", parent_id=root, size="M")
    conn.close()
    assert issues.handle_reorder(
        {"ids": [""], "to": ["done"], "sid": [str(root)]}) == (200, "ok", "")
    assert _state(root) == "done" and _state(kid) == "open"
    html = issues.render_issues_page("tok")
    assert f'data-rid="{root}" data-sid="{kid}"' in html


# ── 완료 드래그 × 결정 승계 게이트(이슈 #107 2항과 정합) ────────────────

def test_done_drag_asks_again_when_decision_unanswered():
    """열린 후속이 없으면 되묻는다 — 409 + `confirm:` 접두어. 상태는 그대로."""
    conn = _conn()
    iid = tracker.create(conn, "결정 남은 일", size="M")
    conn.close()
    _decision(iid, f"{tracker.DECISION_PREFIX} A 로 갈까 B 로 갈까")
    code, body, _ = issues.handle_reorder(
        {"ids": [""], "to": ["done"], "sid": [str(iid)]})
    assert code == 409 and body.startswith("confirm:")
    assert _state(iid) == "open"


def test_ask_again_writes_nothing():
    """되물음은 사람이 취소할 수 있는 질문이다 — 그 시점에 순서가 이미
    저장돼 있으면 "취소했는데 절반은 됐다"가 된다."""
    conn = _conn()
    a = tracker.create(conn, "a", size="M")
    b = tracker.create(conn, "결정 남은 일", size="M")
    conn.close()
    _decision(b, f"{tracker.DECISION_PREFIX} A 로 갈까")
    before = _ranks()
    code, _, _ = issues.handle_reorder(
        {"ids": [f"{b},{a}"], "to": ["done"], "sid": [str(b)]})
    assert code == 409
    assert _ranks() == before
    assert _logs(b) and not any(t.startswith("[결정 폐기]") for t in _logs(b))


def test_done_drag_proceeds_on_confirm_and_records_the_drop():
    """사람이 확인하면 통과하되 **조용히 지나가지 않는다** — 폐기 사실이
    로그로 남는 것이 이 게이트의 목적이다."""
    conn = _conn()
    iid = tracker.create(conn, "결정 남은 일", size="M")
    conn.close()
    _decision(iid, f"{tracker.DECISION_PREFIX} A 로 갈까")
    conn = _conn()
    did = tracker.decisions(conn, iid)[0]["id"]
    conn.close()
    assert issues.handle_reorder(
        {"ids": [""], "to": ["done"], "sid": [str(iid)],
         "confirm": ["1"]}) == (200, "ok", "")
    assert _state(iid) == "done"
    assert any(t.startswith("[결정 폐기]") for t in _logs(iid))
    # 최종 리뷰 finding 1 — 드래그 경로도 닫기 API 와 같은 dropped 전이를
    # 지켜야 /decisions·홈 배지가 완료 이슈를 계속 보여주지 않는다.
    conn = _conn()
    state = tracker.get_decision(conn, did)["state"]
    conn.close()
    assert state == "dropped"


def test_done_drag_carries_decisions_to_open_child():
    """열린 후속이 있으면 되묻지 않고 이월한다 — 닫기 경로와 같은 몸통
    (`_carry_decisions`)이라 접두어가 유지돼 후속에서 게이트가 다시 걸린다."""
    conn = _conn()
    root = tracker.create(conn, "부모", size="M")
    kid = tracker.create(conn, "후속", parent_id=root, size="M")
    conn.close()
    _decision(root, f"{tracker.DECISION_PREFIX} 세트 신원 결정")
    conn = _conn()
    orig_did = tracker.decisions(conn, root)[0]["id"]
    conn.close()
    assert issues.handle_reorder(
        {"ids": [""], "to": ["done"], "sid": [str(root)]}) == (200, "ok", "")
    assert _state(root) == "done"
    assert any(t.startswith("[결정 이월]") for t in _logs(root))
    carried = [t for t in _logs(kid) if t.startswith(tracker.DECISION_PREFIX)]
    assert carried and f"(#{root} 이월)" in carried[0]
    # Task 11 — 드래그 경로도 같은 몸통을 타므로 닫기 경로(test_issue107.py)
    # 와 같은 행 이동 보장이 서야 한다.
    conn = _conn()
    orig = tracker.get_decision(conn, orig_did)
    moved = tracker.unanswered_decisions(conn, kid)
    conn.close()
    assert orig["state"] == "carried"
    assert len(moved) == 1
    assert moved[0]["carried_from"] == orig_did
    assert orig["carried_to"] == moved[0]["id"]


def test_done_drag_of_a_coord_issue_asks_instead_of_carrying_to_its_fragment():
    """조정 이슈는 열린 조각이 있어도 미응답 결정을 조각으로 이월하지 않고 되묻는다 — 닫기 경로(`handle_close_api`)와
    같은 판정이다(이슈 #883). `_open_child` 는 조정 이슈의 열린 조각을 후속으로 집는데, 이월하면 조정자에게 묻던 결정이
    조각 결정함으로 옮겨 가 사람이 답해도 조정자에게 닿지 않는다. 되물음은 아무것도 안 쓰고(결정은 조정 이슈에 열린 채,
    조각 로그 그대로, 이슈도 열린 채), 사람이 확인해도 조각으로 옮기지 않고 열린 후속이 없는 이슈처럼 폐기를 남긴다.
    반대 상태(일반 부모는 열린 후속으로 이월)는 바로 위 테스트가 잰다."""
    conn = _conn()
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    frag = tracker.create(conn, "조각", parent_id=cid, size="S")
    assert issues._open_child(conn, cid)["id"] == frag     # 판정이 없으면 이 조각이 이월 대상이다
    conn.close()
    _decision(cid, f"{tracker.DECISION_PREFIX} 계획 승인 — 1) 이대로 2) 고쳐서")
    conn = _conn()
    did = tracker.decisions(conn, cid)[0]["id"]
    frag_logs = [(e["id"], e["text"]) for e in tracker.logs(conn, frag)]
    conn.close()

    def untouched():
        c = _conn()
        try:
            return (tracker.unanswered_decisions(c, frag) == []
                    and [(e["id"], e["text"]) for e in tracker.logs(c, frag)] == frag_logs)
        finally:
            c.close()

    code, body, _ = issues.handle_reorder(
        {"ids": [""], "to": ["done"], "sid": [str(cid)]})
    assert code == 409 and body.startswith("confirm:")
    assert _state(cid) == "open" and untouched()
    assert not any(t.startswith("[결정 이월]") for t in _logs(cid))
    conn = _conn()
    assert tracker.get_decision(conn, did)["state"] == "open"
    conn.close()
    assert issues.handle_reorder(
        {"ids": [""], "to": ["done"], "sid": [str(cid)],
         "confirm": ["1"]}) == (200, "ok", "")
    assert _state(cid) == "done" and untouched()
    assert any(t.startswith("[결정 폐기]") for t in _logs(cid))
    conn = _conn()
    assert tracker.get_decision(conn, did)["state"] == "dropped"
    conn.close()


def test_done_drag_of_a_fragment_still_carries_its_decisions_to_its_open_child():
    """조각(조정 이슈의 자식)은 제 열린 자식이 있으면 완료 드래그에서도 미응답 결정을 그 자식으로 이월한다 — 닫기 경로의
    짝(test_issue494 의 `test_decision_gate_still_carries_a_fragments_decisions_to_an_open_child`)과 같은 판정이다(이슈
    #883). 되묻는 갈래는 조정 이슈 자신(`coord.is_coord`)뿐이다: 조정자에게 묻던 결정이 조각 결정함으로 가면 답이
    조정자에게 안 닿아서인데, 조각의 결정은 조각 세션이 묻던 것이고 조각의 자식은 조각이 아니라(조각 판정은 직접 부모뿐)
    일반 부모와 같은 이월을 탄다. 판정을 조각(`coord.parent_coord`)까지 넓히면 이 이월이 되물음이 되고, 확인하면 결정이
    폐기된다. 바로 위 테스트(조정 이슈는 되묻는다)의 반대 상태다."""
    conn = _conn()
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    frag = tracker.create(conn, "조각", parent_id=cid, size="S")
    kid = tracker.create(conn, "조각의 후속", parent_id=frag, size="S")
    assert issues._open_child(conn, frag)["id"] == kid      # 이월 대상이 있다는 전제
    conn.close()
    _decision(frag, f"{tracker.DECISION_PREFIX} 값을 1 로 둘까 2 로 둘까")
    conn = _conn()
    orig_did = tracker.decisions(conn, frag)[0]["id"]
    conn.close()
    assert issues.handle_reorder(
        {"ids": [""], "to": ["done"], "sid": [str(frag)]}) == (200, "ok", "")
    assert _state(frag) == "done" and _state(kid) == "open"
    assert any(t.startswith("[결정 이월]") for t in _logs(frag))
    assert not any(t.startswith("[결정 폐기]") for t in _logs(frag))
    conn = _conn()
    orig = tracker.get_decision(conn, orig_did)
    moved = tracker.unanswered_decisions(conn, kid)
    conn.close()
    assert orig["state"] == "carried"
    assert len(moved) == 1 and moved[0]["carried_from"] == orig_did


def test_answered_decision_does_not_block_done_drag():
    """응답된 결정은 게이트를 막지 않는다 — 판정 원천은
    issue_decision.state 다(이슈 #404 이후, "뒤에 오는 로그"가 아니라)."""
    conn = _conn()
    iid = tracker.create(conn, "결정 끝난 일", size="M")
    conn.close()
    _decision(iid, f"{tracker.DECISION_PREFIX} A 로 갈까")
    conn = _conn()
    did = tracker.decisions(conn, iid)[0]["id"]
    tracker.answer_decision(conn, did, answer="A 로 간다", by="user")
    conn.close()
    assert issues.handle_reorder(
        {"ids": [""], "to": ["done"], "sid": [str(iid)]}) == (200, "ok", "")
    assert _state(iid) == "done"


def test_other_buckets_skip_the_decision_gate():
    """게이트는 완료 전이에만 걸린다 — 진행으로 옮기는 데 결정이 필요할 이유가
    없다(닫기 경로와 같은 범위)."""
    conn = _conn()
    iid = tracker.create(conn, "결정 남은 일", size="M")
    tracker.add_log(conn, iid, f"{tracker.DECISION_PREFIX} A 로 갈까")
    conn.close()
    assert issues.handle_reorder(
        {"ids": [str(iid)], "to": ["doing"], "sid": [str(iid)]}) \
        == (200, "ok", "")
    assert _state(iid) == "doing"


def test_reclosing_a_done_issue_by_drag_is_a_noop_not_a_gate():
    """이미 완료인 이슈에 완료 착지가 다시 온 경우(화면에는 완료 행이 없지만 낡은 화면·재전송으로 올 수 있다) —
    게이트를 다시 태우면 멱등이 깨진다(닫기 API 의 재호출 계약과 같은 태도)."""
    conn = _conn()
    iid = tracker.create(conn, "끝난 일", size="M")
    tracker.add_log(conn, iid, f"{tracker.DECISION_PREFIX} A 로 갈까")
    tracker.update(conn, iid, state="done")
    conn.close()
    assert issues.handle_reorder(
        {"ids": [""], "to": ["done"], "sid": [str(iid)]}) == (200, "ok", "")
    assert _state(iid) == "done"


# ── 화면: 착지 지점이 실제로 그려지는가 ─────────────────────────────────

def test_drag_view_keeps_empty_section_headers_as_drop_targets():
    """진행 중인 게 하나도 없을 때 진행으로 옮길 자리가 없으면 이 판의 기능은
    첫 사용 상황에서 죽는다 — 드래그가 켜진 화면은 빈 구획도 세운다."""
    conn = _conn()
    tracker.create(conn, "열린일", size="M")
    conn.close()
    html = issues.render_issues_page("tok")
    for k in ("pin", "doing", "wait"):
        assert f'data-sect="{k}"' in html, k


def test_done_card_exists_as_a_bucket_even_with_no_done_rows():
    """「완료」 줄이 곧 '완료' 구획이다 — 없으면 첫 건을 드래그로 못 닫는다. 끄는 행이 들어설
    빈 `.rows` 를 품는다(이슈 #2344 판단 35 — 줄이 착지를 이어 받는다)."""
    conn = _conn()
    tracker.create(conn, "열린일", size="M")
    conn.close()
    html = issues.render_issues_page("tok")
    assert '<div class="card iss-done" data-drop="done">' in html
    assert '<div class="rows"></div></div>' in html[html.index(_DONE_CARD):]


def test_only_done_rows_left_shows_the_empty_note_not_a_bare_drag_card():
    """미결이 0건이면 빈 문구 카드다 — 구획 소제목만 남은 카드는 완료 행을 끌어 되돌릴 착지였는데, 완료 행이
    「완료」 줄로 접힌 뒤로는 끌 행이 없다(이슈 #2344 판단 35)."""
    conn = _conn()
    iid = tracker.create(conn, "끝난 일", size="M")
    tracker.update(conn, iid, state="done")
    conn.close()
    html = issues.render_issues_page("tok")
    assert 'data-reorder="1"' not in html
    assert "미결 이슈가 없다" in html and "완료 1건은 아래 「완료」 줄에서 만든 순으로 본다" in html
    assert "완료 <b>1</b>" in html[html.index(_DONE_CARD):]


# ── JS 계약(화면에 실제로 실리는 문자열) ────────────────────────────────

def test_reorder_js_is_loaded_on_the_issues_page():
    conn = _conn()
    tracker.create(conn, "열린일", size="M")
    conn.close()
    assert ui.REORDER_JS in inline_assets(issues.render_issues_page("tok"))


def test_reorder_js_submits_bucket_and_sid():
    """**문(statement) 통째로** 단언한다 — `"&to=" in js` 만 보면 그 줄을
    `if(false)` 로 죽여도 초록이다(변이 주입에서 살아남은 실측). 문자열 존재는
    행동이 아니다."""
    js = ui.REORDER_JS
    assert "if(to)body+='&to='+encodeURIComponent(to)" in js
    assert "+'&sid='+encodeURIComponent(el.dataset.sid||'')" in js
    # 구획이 안 바뀐 드롭은 to 를 안 보낸다(무의미한 쓰기 금지 계약).
    assert "send(el,now,moved?nb:'',0);" in js


def test_reorder_js_lands_drags_in_the_done_line():
    """「완료」 줄(이슈 #2344 판단 35)은 접이가 아니다 — 펼 것이 없고, 끄는 행은 줄 안의 빈 `.rows` 로 옮겨
    그 자리에 선다(`bucket()` 이 그 안이면 'done')."""
    js = ui.REORDER_JS
    assert "'[data-drop=\"done\"]'" in js
    assert "box.open" not in js
    assert "if(boxrows.lastChild!==drag)boxrows.appendChild(drag);" in js
    assert "if(boxrows&&boxrows.contains(r))return 'done';" in js


def test_reorder_js_treats_past_the_done_card_top_as_done():
    """「완료」 줄은 페이지 마지막 요소다 — 아래로 자동 스크롤을 걸려면 손가락이
    화면 맨 아래(하단 nav 위)에 있어야 하는데, 엄밀히 '카드 안'을 요구하면 그
    자리에서 손을 떼도 완료가 안 된다(폰 700px 실측 · 라이브 재현)."""
    assert "if(y>=bb.top){" in ui.REORDER_JS


def test_reorder_js_reloads_only_on_state_change():
    """순서만 바뀐 드롭은 reload 하지 않는다(옛 계약) — 상태가 바뀌면 구획
    수·뱃지·「완료」 줄의 수가 통째로 달라져 반드시 다시 그려야 한다. /plan 처럼
    data-reorder-reload 를 단 목록은 저장 뒤 늘 다시 그린다(#780 D11). reload
    직전 reloading=true 는 대기 중인 chain 링크가 또 보내지 않게 서는 깃발이다
    (라운드1 리뷰 Minor 3)."""
    js = ui.REORDER_JS
    assert ("if(to||list.hasAttribute('data-reorder-reload')){"
            "reloading=true;location.reload();return false;}") in js


def test_reorder_js_handles_the_confirm_round_trip():
    js = ui.REORDER_JS
    assert "r.status===409" in js and "confirm:" in js
    assert "window.confirm(t.slice(8))" in js
    assert "send(el,ids,to,1)" in js


def test_reorder_js_autoscrolls_and_replaces_while_scrolling():
    """「완료」 줄은 목록 맨 아래라 폰 한 화면에 안 들어온다. 손가락이 멈춰
    있으면 pointermove 가 안 오므로 스크롤 틱마다 자리를 다시 잡아야 한다."""
    js = ui.REORDER_JS
    assert "window.scrollBy(0,sc.d);place(lastY);" in js
    # 드롭·취소 어느 쪽으로 끝나도 타이머가 살아 있으면 화면이 계속 흐른다.
    # **정의부를 빼고 호출 지점을 문 단위로 센다** — `js.count("stopScroll()")`
    # 는 `function stopScroll(){` 을 함께 세어 그물 여유가 0이 된다.
    assert "if(!d){stopScroll();return}" in js        # 가장자리를 벗어남
    assert "if(!drag){stopScroll();return}" in js     # 틱 안 fail-closed
    assert "    stopScroll();\n" in js               # drop


def test_reorder_js_keeps_the_old_pointer_traps():
    """옛 함정 셋(capture 는 안정 노드에·종료는 window 에도·pointerId 대조)은
    컨테이너가 둘로 늘어난 뒤에도 그대로 유효하다.

    **`pointercancel` 이 `drop` 이던 자리는 이슈 #149 가 갈랐다** — 낡은 단언을
    그대로 두면 수리가 빨갛게 뜨고, 그 빨강은 "빨간 걸 무시하는 법"을 가르친다.
    소유권은 아래 `test_reorder_cancel_does_not_save` 로 옮겼다."""
    js = ui.REORDER_JS
    assert "list.setPointerCapture(pid)" in js
    assert "window.addEventListener('pointerup',drop)" in js
    assert "window.addEventListener('pointercancel',cancel)" in js
    assert js.count("e.pointerId!==pid") >= 2


# ── 독립 리뷰 반영(2026-08-21) — 각 결함마다 회귀 1건 ───────────────────

def test_hidden_pinned_chain_member_is_unpinned_too():
    """리뷰 I1 — 표시 행 자신은 pinned=0 인데 숨은 구성원이 핀인 사슬. 렌더는
    구성원 any 로 고정 구획에 세우는데(`collapse_chains._pinned`) 판정이 표시
    행만 보면 "안 바뀐다"로 접혀 사슬 unpin 이 통째로 안 돈다 → 상태만 바뀌고
    행은 고정에 남는다(재현됨). 판정과 렌더가 같은 자를 써야 한다."""
    conn = _conn()
    root = tracker.create(conn, "판1", size="M")
    kid = tracker.create(conn, "판2", parent_id=root, size="M")
    tracker.update(conn, root, state="done")
    tracker.set_pinned(conn, root, 1)      # 숨은 구성원만 핀
    conn.close()
    html = issues.render_issues_page("tok")
    assert html.index('data-sect="pin"') < html.index(f'data-sid="{kid}"') \
        < html.index('data-sect="doing"')
    assert issues.handle_reorder(
        {"ids": [str(root)], "to": ["doing"], "sid": [str(kid)]}) \
        == (200, "ok", "")
    assert _row(root)["pinned"] == 0
    html = issues.render_issues_page("tok")
    assert html.index('data-sect="doing"') < html.index(f'data-sid="{kid}"') \
        < html.index('data-sect="wait"')


def test_done_row_pinned_into_the_live_card_keeps_its_handle():
    """리뷰 I2 — 완료 행을 고정 구획에 놓으면 완료 카드에서 사라지고(#70 8항)
    미결 카드 고정 구획에 선다. 그 자리에 손잡이가 없으면 드래그로는 다시 못
    꺼내는 막다른 골목이 된다."""
    conn = _conn()
    iid = tracker.create(conn, "끝난 일", size="M")
    tracker.update(conn, iid, state="done")
    conn.close()
    assert issues.handle_reorder(
        {"ids": [""], "to": ["pin"], "sid": [str(iid)]}) == (200, "ok", "")
    r = _row(iid)
    assert r["pinned"] == 1 and r["state"] == "done"
    html = issues.render_issues_page("tok")
    assert f'data-sid="{iid}"' in html            # 끌 수 있다
    assert f'data-rid="{iid}"' not in html        # 순번은 안 받는다
    live = html[:html.index(_DONE_CARD)]
    assert f'data-sid="{iid}"' in live            # 고정 구획(미결 카드)에 섰다


def test_done_row_never_enters_the_rank_submission():
    """완료 행에 rid 가 붙으면 `ids` 에 실려 순번을 받는다 — 재열림 때 낡은
    손순서로 랭크 블록 한가운데 부활하는 경로(tracker.update 리뷰 I1)."""
    conn = _conn()
    a = tracker.create(conn, "열린일", size="M")
    d = tracker.create(conn, "끝난 일", size="M")
    tracker.update(conn, d, state="done")
    tracker.set_pinned(conn, d, 1)         # 고정 구획으로 끌어올린다
    conn.close()
    html = issues.render_issues_page("tok")
    import re
    rids = set(re.findall(r'data-rid="(\d+)"', html))
    assert rids == {str(a)}


def test_decision_log_is_not_written_when_the_transition_fails():
    """리뷰 I3 — `add_log` 는 자체 commit 이라, 로그를 전이 앞에 쓰면 전이가
    실패(락 타임아웃·그새 삭제)해도 로그만 영속한다. 안 닫힌 이슈에 "사람이
    확인하고 폐기했다"가 남는다. handle_close_api 가 같은 자리에 박아 둔
    불변식(로그는 상태가 바뀐 뒤)을 드래그 경로도 지켜야 한다."""
    conn = _conn()
    iid = tracker.create(conn, "결정 남은 일", size="M")
    _decision(iid, f"{tracker.DECISION_PREFIX} A 로 갈까")
    code, plan = issues._bucket_gate(conn, iid, "done", True)
    assert code == 200
    conn.execute("DELETE FROM issue WHERE id=?", (iid,))   # 전이를 실패시킨다
    conn.commit()
    code, _msg = issues._bucket_commit(conn, iid, plan)
    texts = [e["text"] for e in tracker.logs(conn, iid)]
    conn.close()
    assert code == 500
    assert not any(t.startswith("[결정 폐기]") for t in texts), texts


def test_carry_is_not_written_when_the_transition_fails():
    """같은 불변식의 이월 갈래 — 부모가 안 닫혔는데 같은 미응답 결정이 부모·
    자식 두 열린 이슈에 동시에 살면 게이트가 두 번 걸린다."""
    conn = _conn()
    root = tracker.create(conn, "부모", size="M")
    kid = tracker.create(conn, "후속", parent_id=root, size="M")
    _decision(root, f"{tracker.DECISION_PREFIX} 세트 신원 결정")
    code, plan = issues._bucket_gate(conn, root, "done", False)
    assert code == 200 and plan["kid"] == kid
    conn.execute("DELETE FROM issue WHERE id=?", (root,))
    conn.commit()
    code, _msg = issues._bucket_commit(conn, root, plan)
    kid_logs = [e["text"] for e in tracker.logs(conn, kid)]
    conn.close()
    assert code == 500 and kid_logs == []


def test_drag_target_rejects_unknown_buckets():
    """순수 SOT 는 자기 자리에서 거른다 — 호출자 한 곳의 허용목록에만 기대면
    두 번째 호출자가 생기는 날 조용히 '대기'로 떨어진다."""
    import pytest
    with pytest.raises(ValueError):
        issues.drag_target({"state": "open"}, "archive")


def test_reorder_js_redraws_when_the_dom_moved_but_nothing_was_sent():
    """리뷰 I4 — 완료 카드 안에서만 옮긴 드래그는 rank 컨테이너 순서도 구획도
    안 바뀌어 서버로 아무것도 안 간다. 그런데 DOM 은 이미 움직였다: 그대로
    두면 화면은 새 순서, DB 는 옛 순서인데 알림도 새로고침도 없다."""
    js = ui.REORDER_JS
    assert "beforeprev=drag.previousElementSibling;" in js
    assert "if(el.previousElementSibling!==beforeprev)location.reload();" in js


def test_reorder_js_fails_closed_when_the_bucket_is_unreadable():
    """구획은 바뀌었는데 목표를 못 읽으면 순서만 저장되고 조용히 어긋난다 —
    오늘은 도달 불가지만 그 도달 불가가 렌더 한 줄에만 걸려 있다."""
    assert "if(moved&&!nb){" in ui.REORDER_JS


def test_reorder_js_stops_the_scroll_timer_from_inside_the_tick():
    """drop 이 안 불린 채 상태가 풀리는 경로에서도 타이머가 죽어야 한다."""
    assert "if(!drag){stopScroll();return}" in ui.REORDER_JS


def test_reorder_js_guards_secondary_pointers():
    """자동 스크롤이 붙은 뒤로 우클릭 드래그는 화면이 흐르는 사고가 된다."""
    assert "if(drag||e.button||e.isPrimary===false)return;" in ui.REORDER_JS


def test_drag_affordance_does_not_shift_the_layout():
    """드래그 시작 순간 소제목 여백을 바꾸면 방금 잡은 행이 손가락 밖으로
    튄다(소제목 3개 × 약 10px). 배경·테두리만 바꾼다."""
    css = ui.CSS if hasattr(ui, "CSS") else ui.page("t", "")
    assert ".rows.dnd .sect{padding" not in css


def test_plan_screen_has_no_buckets_so_it_can_never_send_a_transition():
    """/plan 은 같은 JS·같은 엔드포인트를 쓴다 — 거기에 `.sect` 나 완료 드롭
    카드가 하나라도 생기면 순서 드래그가 조용히 상태 전이를 쏘기 시작한다.
    회귀가 아니라 **앞으로 생길 회귀**를 막는 가드다."""
    import plan
    conn = _conn()
    a = tracker.create(conn, "열린일", size="M")
    tracker.update(conn, a, state="doing")
    tracker.create(conn, "또 열린일", size="M")
    conn.close()
    html = plan.render_page("tok")
    assert 'data-reorder="1"' in html           # 순서 드래그는 살아 있고
    assert 'class="sect"' not in html           # 구획 소제목은 없고
    assert '<div class="card iss-done" data-drop="done"' not in html
