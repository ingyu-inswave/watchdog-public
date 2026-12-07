"""이슈 #20018 판 2 — 보류는 사람만 세운다.

세션이 보류를 걸면 네 길(`issue set`·상태 폼·사이드바·편집 폼)과 진단 탭의 일괄 판정 모두 409 로 거절하고 예약 명령을 알려 준다. 같은 요청의 다른
칸도 쓰지 않는다. 사람 화면과 사람 터미널(세션 머리가 빈 `issue set`)은 그대로 된다. 편집 폼은 지금 상태를 되보내므로 정말로
보류로 들어가는 것만 거절한다.

뒤 절은 보류로 들어가고 나온 사건(`hold_on`·`hold_off`)과, 사람이 보류를 풀 때 가는 상태를 잰다."""
import json

import pytest

import auth
import batch
import console
import hold_review
import issues
import pan_ledger
import plan
import tracker

SID = "ab12cd34"
ROUTES = ("api", "state", "set", "update")


@pytest.fixture(autouse=True)
def _clean():
    auth.clear()
    yield
    auth.clear()
    tracker.clear_src()


def _as(who):
    """지금 요청의 손 — 세션이 친 `issue set`, 세션이 부른 `bin/console post`, 사람 화면, 사람 터미널."""
    auth.clear()
    if who == "session-cli":
        tracker.set_src("cli", "issue", SID)
    elif who == "session-console":
        tracker.set_src("web", "POST /issues/1/state", "")
        auth.bind(None, caller=auth.CALLER_SESSION)
    elif who == "web":
        tracker.set_src("web", "POST /issues/1/state", "")
    else:
        tracker.set_src("cli", "issue", "")


def _form(conn, iid, **kw):
    """편집 폼이 되보내는 칸 — `kw` 만 바꾼다."""
    row = tracker.get(conn, iid)
    f = {k: [str(row[k] or "")] for k in ("title", "body", "state", "prio", "tags", "kind", "size", "owner")}
    return {**f, **{k: [v] for k, v in kw.items()}}


def _post(conn, route, iid, state):
    """`route` 로 상태를 바꾸고 같은 요청에 태그도 싣는다(상태 폼은 태그 칸이 없다) — (코드, 글)."""
    if route == "api":
        code, body = issues.handle_api_update(iid, {"state": [state], "tags": ["새태그"], "dep": [""]})[:2]
        return code, json.loads(body).get("error", "") if isinstance(body, (str, bytes)) else str(body)
    if route == "state":
        return issues.handle_state(iid, {"state": [state]})[:2]
    if route == "set":
        return issues.handle_set(iid, {"set": ["state", "tags"], "state": [state], "tags": ["새태그"]})[:2]
    return issues.handle_update(iid, _form(conn, iid, state=state, tags="새태그"))[:2]


# ── 거절 ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("who", ["session-cli", "session-console"])
@pytest.mark.parametrize("was", ["open", "doing"])
def test_a_session_cannot_hold(conn, route, who, was):
    iid = tracker.create(conn, "기다리는 일", size="M", tags="옛태그")
    tracker.update(conn, iid, state=was)
    before = tracker.get(conn, iid)
    _as(who)
    code, text = _post(conn, route, iid, "hold")
    assert code == 409
    assert "보류는 사람만 세운다" in text and f"issue-followup {iid} " in text
    assert "--wait-until" in text and "--cond" in text and "--pan" in text
    assert tracker.get(conn, iid) == before                       # 같은 요청의 다른 칸도 안 썼다


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("who", ["web", "terminal"])
def test_a_person_can_hold_from_the_screen_and_the_terminal(conn, route, who):
    iid = tracker.create(conn, "사람이 멈춘다", size="M")
    _as(who)
    assert _post(conn, route, iid, "hold")[0] == 200
    assert tracker.get(conn, iid)["state"] == "hold"


@pytest.mark.parametrize("route", ["api", "set", "update"])
def test_a_session_may_send_the_hold_back_unchanged(conn, route):
    """이미 보류인 이슈의 다른 칸을 고치는 요청은 보류를 거는 것이 아니다 — 편집 폼은 늘 지금 상태를 되보낸다."""
    iid = tracker.create(conn, "보류 중", size="M", state="hold")
    _as("session-cli")
    assert _post(conn, route, iid, "hold")[0] == 200
    row = tracker.get(conn, iid)
    assert (row["state"], row["tags"]) == ("hold", "새태그")


@pytest.mark.parametrize("route", ROUTES)
def test_a_session_may_still_set_the_other_states(conn, route):
    iid = tracker.create(conn, "진행으로", size="M")
    _as("session-cli")
    assert _post(conn, route, iid, "doing")[0] == 200 and tracker.get(conn, iid)["state"] == "doing"


def test_an_unknown_issue_is_not_found_before_it_is_refused(conn):
    _as("session-cli")
    assert _post(conn, "api", 987654, "hold")[0] == 404 and _post(conn, "set", 987654, "hold")[0] == 404


# 진단 탭의 일괄 판정(`/issues/scan-act` act=stale)도 같은 문이다 — 세션은 `bin/console post` 로 닿는다.

def _scan(verdict, *ids):
    return plan.handle_scan_act({"act": ["stale"], "verdict": [verdict], "sids": [str(i) for i in ids]})


@pytest.mark.parametrize("who", ["session-cli", "session-console"])
def test_a_session_cannot_hold_from_the_scan_tab(conn, who):
    held = tracker.create(conn, "이미 보류", size="M", state="hold")
    a, b = tracker.create(conn, "정체 하나", size="M"), tracker.create(conn, "정체 둘", size="M")
    before = [tracker.get(conn, i) for i in (held, a, b)]
    _as(who)
    code, text, loc = _scan("hold", held, a, b)
    assert code == 409 and loc == "" and "보류는 사람만 세운다" in text and f"issue-followup {a} " in text
    assert [tracker.get(conn, i) for i in (held, a, b)] == before      # 앞의 것도 안 썼다
    assert _scan("hold", held)[0] == 302                               # 이미 보류면 거는 것이 아니다
    assert _scan("done", a)[0] == 302 and tracker.get(conn, a)["state"] == "done"


@pytest.mark.parametrize("who", ["web", "terminal"])
def test_a_person_can_hold_from_the_scan_tab(conn, who):
    a, b = tracker.create(conn, "정체 하나", size="M"), tracker.create(conn, "정체 둘", size="M")
    _as(who)
    assert _scan("hold", a, b)[0] == 302
    assert [tracker.get(conn, i)["state"] for i in (a, b)] == ["hold", "hold"]


# ── 사건 — 누가 세우고 풀었나 ──────────────────────────────────────────

def _holds(conn, iid):
    return [(r["kind"], r["detail"]) for r in conn.execute(
        "SELECT kind, detail FROM session_event WHERE issue_id=? AND kind IN ('hold_on','hold_off') ORDER BY id", (iid,))]


def test_hold_events_say_whose_hand_it_was(conn):
    iid = tracker.create(conn, "멈췄다 풀었다", size="M")
    _as("web")
    tracker.update(conn, iid, state="hold")
    _as("terminal")
    tracker.update(conn, iid, state="doing")
    tracker.update(conn, iid, state="hold")
    _as("session-cli")
    tracker.update(conn, iid, state="open")
    _as("web")
    tracker.update(conn, iid, state="hold")
    _as("session-console")                                      # `bin/console` 은 세션 번호를 안 싣는다
    tracker.update(conn, iid, state="open")
    auth.clear()
    tracker.set_src("batch", "tick")
    tracker.update(conn, iid, state="hold")
    tracker.update(conn, iid, state="done")
    assert _holds(conn, iid) == [
        ("hold_on", "사람"), ("hold_off", "사람"), ("hold_on", "사람"), ("hold_off", f"세션 {SID}"), ("hold_on", "사람"),
        ("hold_off", "세션"), ("hold_on", "관제소 batch"), ("hold_off", "관제소 batch")]


def test_no_hold_event_without_a_transition(conn):
    """편집 폼은 지금 상태를 되보낸다 — 제목만 고쳐도 사건이 남으면 기계 보류가 사람 보류로 바뀐다."""
    iid = tracker.create(conn, "보류 중", size="M", state="hold")
    tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=iid)
    _as("web")
    assert issues.handle_update(iid, _form(conn, iid, title="새 제목"))[0] == 200
    tracker.update(conn, iid, state="hold")
    tracker.update(conn, iid, tags="x")
    assert not tracker.update(conn, iid, state="open", expect={"state": "doing"})      # 어긋난 조건부 쓰기
    assert _holds(conn, iid) == [] and pan_ledger.wait_hold_is_ours(conn, iid)


def test_merge_rollback_restoring_a_hold_is_recorded(conn):
    """병합 해제가 원본의 앞 상태(보류)를 되살린다 — 누른 사람의 보류로 남는다."""
    a, b = (tracker.create(conn, t, size="M") for t in ("가", "나"))
    tracker.update(conn, a, state="hold")
    tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=a)
    _as("web")
    new, err = tracker.merge_register(conn, [a, b], "합친 것", "")
    assert new and not err
    assert tracker.get(conn, a)["state"] == "done"
    restored, err = tracker.merge_rollback(conn, new)
    assert set(restored) == {a, b} and err is None and tracker.get(conn, a)["state"] == "hold"
    assert [k for k, _d in _holds(conn, a)][-2:] == ["hold_off", "hold_on"] and _holds(conn, a)[-1][1] == "사람"
    assert not pan_ledger.wait_hold_is_ours(conn, a)


def test_a_person_holding_again_is_not_read_as_an_old_machine_hold(conn):      # facts F-10
    """옛 기계 보류를 사람이 열었다 다시 멈추면 사람 것이다 — 기다림 보류와 결정 차단 보류 둘 다."""
    for ev, ours in ((pan_ledger.WAIT_BLOCK_EV, pan_ledger.wait_hold_is_ours), ("decision_block", batch._decision_hold_is_ours)):
        iid = tracker.create(conn, ev, size="M", state="hold")
        tracker.add_event(conn, ev, issue_id=iid, detail="1:x")
        assert ours(conn, iid)                                  # 그대로 두면 우리 것이다
        _as("web")
        tracker.update(conn, iid, state="open")
        tracker.update(conn, iid, state="hold")
        assert not ours(conn, iid)
        batch.hold_undecided_issues(emit_fn=lambda *a, **k: (True, ""))
        assert tracker.get(conn, iid)["state"] == "hold"


def test_the_event_feed_has_words_for_holds():
    for kind, word in (("hold_on", "보류"), ("hold_off", "보류 풀림"), (pan_ledger.RESV_ON_EV, "예약")):
        assert console._FEED_KIND[kind][1] == word


# ── 사람이 보류를 풀면 — 회차가 있었으면 진행, 없으면 열림 ───────────────

@pytest.mark.parametrize("route", ["state", "set"])
@pytest.mark.parametrize("ran,want", [(True, "doing"), (False, "open")])
def test_releasing_a_hold_goes_back_to_where_the_issue_was(conn, route, ran, want):
    """돌던 이슈를 열림으로 풀면 담당이 클로드일 때 승인 대기열이 새 일감처럼 집는다."""
    iid = tracker.create(conn, "풀기", size="M", state="hold")
    if ran:
        tracker.add_session(conn, iid, "t", bg_id=SID)
    _as("web")
    assert _post(conn, route, iid, "open")[0] == 200
    assert tracker.get(conn, iid)["state"] == want


@pytest.mark.parametrize("was", ["doing", "done"])
@pytest.mark.parametrize("route", ["state", "set"])
def test_only_a_hold_is_released_that_way(conn, route, was):
    iid = tracker.create(conn, "그냥 열기", size="M")
    tracker.add_session(conn, iid, "t", bg_id=SID)
    tracker.update(conn, iid, state=was)
    _as("web")
    assert _post(conn, route, iid, "open")[0] == 200 and tracker.get(conn, iid)["state"] == "open"


def test_the_edit_form_writes_what_the_person_chose(conn):
    iid = tracker.create(conn, "편집 폼", size="M", state="hold")
    tracker.add_session(conn, iid, "t", bg_id=SID)
    _as("web")
    assert _post(conn, "update", iid, "open")[0] == 200 and tracker.get(conn, iid)["state"] == "open"


@pytest.mark.parametrize("ran,want,word", [(True, "doing", "진행"), (False, "open", "열림")])
def test_hold_review_reopen_goes_the_same_way_and_says_so(conn, ran, want, word):
    iid = tracker.create(conn, "오래된 보류", size="M", state="hold")
    conn.execute("UPDATE issue SET owner='claude', updated='2020-01-01T00:00:00' WHERE id=?", (iid,))
    conn.commit()
    if ran:
        tracker.add_session(conn, iid, "t", bg_id=SID)
    _n, (did,) = hold_review.ask(emit_fn=lambda *a, **k: (True, ""))
    opt = tracker.decision_options(tracker.get_decision(conn, did))[1]
    assert f"{word}으로 돌린다" in opt and ("곧 세션이 뜬다" in opt) == (not ran)      # 진행은 대기열이 안 집는다
    tracker.answer_decision(conn, did, answer="2) 다시 열기", answer_opt=hold_review.OPT_REOPEN, by="user")
    assert hold_review.apply_answers() == (0, 1, 0)
    assert tracker.get(conn, iid)["state"] == want
    assert any(r["text"] == f"[보류 재고] 답(다시 열기)대로 {word}으로 돌렸다" for r in tracker.logs(conn, iid))
