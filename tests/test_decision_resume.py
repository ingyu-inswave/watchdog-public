"""결정 답 뒤 세션 이어 발사(이슈 #580) — 설계서
`specs/2026-09-15-decision-resume-design.md` 10절의 T1~T21.

양 상태로 잰다. 발사하는 갈래마다 같은 조건에서 발사하지 않는 짝을 둔다.
라이브 DB·ssh·알림 발행은 `tests/conftest.py` 의 autouse 가 이미 막는다."""
import datetime
import importlib.machinery
import importlib.util
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import coord
import decisions
import issues
import notify
import peersock
import preflight
import sessguard
import tracker
from helpers import capture_notes, write_session

TAG = "wait:decision"
PAST = batch.DECISION_AUTO_MINUTES + 1          # 기한을 갓 넘긴 시각
SILENT = (lambda *a, **k: (True, ""))          # 보류 알림을 안 재는 emit


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def _quiet_notify(monkeypatch):
    capture_notes(monkeypatch)


def _ago(minutes):
    """지금부터 `minutes`분 전 — 절대 날짜를 박지 않는다."""
    return (datetime.datetime.now()
            - datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


# ── 태스크 1: 표식 저장 층 ─────────────────────────────────────────────

def test_t10_claim_issue_tag_only_one_connection_wins(conn):
    """선점(설계서 8.1) — 두 연결이 같은 표식을 떼면 한쪽만 참이다."""
    assert tracker.WAIT_DECISION_TAG == TAG
    iid = tracker.create(conn, "선점", tags=f"a,{TAG},b", size="M")
    other = tracker.connect()
    try:
        first = tracker.claim_issue_tag(conn, iid, TAG)
        second = tracker.claim_issue_tag(other, iid, TAG)
    finally:
        other.close()
    assert (first, second) == (True, False)
    assert tracker.get(conn, iid)["tags"] == "a,b"


def test_t10_tag_helpers_match_the_whole_tag_and_skip_done(conn):
    """`LIKE` 였다면 대소문자·`_` 와일드카드로 남의 태그를 뗀다."""
    look_alike = "wait:decisionx,WAIT:DECISION,wait_decision"
    iid = tracker.create(conn, "비슷한 태그", tags=look_alike, size="M")
    before = tracker.get(conn, iid)["updated"]
    assert tracker.claim_issue_tag(conn, iid, TAG) is False
    assert tracker.add_issue_tag(conn, iid, TAG) is True
    assert tracker.add_issue_tag(conn, iid, TAG) is False       # 이미 있다
    assert tracker.get(conn, iid)["tags"] == f"{look_alike},{TAG}"
    assert tracker.claim_issue_tag(conn, iid, TAG) is True
    assert tracker.get(conn, iid)["tags"] == look_alike
    assert tracker.get(conn, iid)["updated"] == before           # 기계 쓰기
    done = tracker.create(conn, "닫힘", state="done", size="M")
    assert tracker.add_issue_tag(conn, done, TAG) is False
    assert tracker.get(conn, done)["tags"] == ""


def test_t08_last_answer_source_prefers_latest_then_higher_id(conn):
    iid = tracker.create(conn, "마지막 답", size="M")
    assert tracker.last_answer_source(conn, iid) == ""
    a = tracker.add_decision(conn, iid, title="a", body="b")
    b = tracker.add_decision(conn, iid, title="b", body="b")
    same = "2026-09-15T10:00:00"
    tracker.answer_decision(conn, b, answer="x", by="user", at=same)
    tracker.answer_decision(conn, a, answer="x", by="default-auto", at=same)
    assert tracker.last_answer_source(conn, iid) == "user"        # 같은 시각 → id 큰 쪽
    tracker.answer_decision(conn, a, answer="x", by="default-auto",
                            at="2026-09-15T10:00:01")
    assert tracker.last_answer_source(conn, iid) == "default-auto"
    tracker.add_decision(conn, iid, title="열림", body="b")        # 열린 행은 안 본다
    assert tracker.last_answer_source(conn, iid) == "default-auto"


def test_t14_strip_wait_and_new_number_child_drop_the_marker(conn,
                                                            monkeypatch):
    assert issues._strip_wait(f"a,{TAG}") == "a"
    parent = tracker.create(conn, "부모", tags=f"proj,{TAG}", size="M")
    # 발사분이 없어도 후속은 곧바로 뜬다(이슈 #1481) — 발사는 가짜로 받고,
    # 이 시험이 보는 것은 대기 표식이 자식에게 안 넘어가는 것뿐이다.
    seen = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, nid, *a, **kw: seen.append(nid) or "launched · x")
    code, text = issues.handle_handoff_api(parent, "후속", "본문")
    assert code == 200
    child = int(text.splitlines()[0].split("#")[1].split(" ")[0])
    assert tracker.get(conn, child)["tags"] == "proj"
    assert seen == [child]


def test_t15_done_transition_drops_only_the_marker(conn):
    iid = tracker.create(conn, "닫는다", tags=f"a,{TAG},b", size="M")
    assert tracker.update(conn, iid, state="done")
    assert _tags(conn, iid) == ["a", "b"]


@pytest.mark.parametrize("state", ["open", "doing", "hold"])
def test_t15_other_transitions_keep_the_marker(conn, state):
    iid = tracker.create(conn, "안 닫는다", state="open" if state != "open"
                         else "hold", tags=f"a,{TAG}", size="M")
    assert tracker.update(conn, iid, state=state)
    assert _tags(conn, iid) == ["a", TAG]


def test_t15_done_again_is_not_a_transition(conn):
    iid = tracker.create(conn, "이미 닫힘", state="done", size="M")
    conn.execute("UPDATE issue SET tags=? WHERE id=?", (f"a,{TAG}", iid))
    conn.commit()
    assert tracker.update(conn, iid, state="done")
    assert _tags(conn, iid) == ["a", TAG]


def test_t15_done_with_tags_in_the_same_form_strips_that_value(conn):
    """편집 폼은 태그와 상태를 한 번에 쓴다 — 폼 값에서 떼야 한다."""
    iid = tracker.create(conn, "폼으로 닫는다", tags="x", size="M")
    assert tracker.update(conn, iid, state="done", tags=f"a,{TAG},b")
    assert _tags(conn, iid) == ["a", "b"]


# ── 태스크 2: 재개 함수(함수 직접 호출) ────────────────────────────────

@pytest.fixture()
def launches(monkeypatch):
    """`issues._auto_launch` 대역 — 부른 인자를 모으고 성공 줄을 낸다."""
    calls = []

    def _stub(c, iid, last, **kw):
        calls.append({"iid": iid, "last": dict(last), **kw})
        return "launched · stub1234 (결정 답 재개)"
    monkeypatch.setattr(issues, "_auto_launch", _stub)
    return calls


@pytest.fixture()
def sent(monkeypatch):
    """`notify.emit` 대역 — (kind, title, kw) 를 모은다."""
    got = []
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: got.append((kind, title, kw))
                        or True)
    return got


def _ready(conn, *, state="open", tags=TAG, n_decisions=1, launch=True,
           auto_next=0, parent_id=None, title="재개 대상"):
    """표식 + (선택) 이 이슈 발사분 + 열린 결정 n 건."""
    iid = tracker.create(conn, title, state=state, tags=tags,
                         parent_id=parent_id, size="M")
    if launch:
        tracker.add_session(conn, iid, "i1x1", bg_id="aaaa1111",
                            auto_next=auto_next, skip_perms=1, notify=1)
    dids = [tracker.add_decision(conn, iid, title=f"결정 {k}", body="본문",
                                 options=["가", "나"])
            for k in range(n_decisions)]
    return iid, dids


def _answer(conn, did, by="user"):
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by=by)


def _resume(conn, iid, by="user", source="answer", **kw):
    return batch.resume_on_decision(conn, iid, by=by, source=source, **kw)


def test_r2_missing_issue_is_silent(conn, launches):
    """5.2 표 2행."""
    assert _resume(conn, 999999) == ("", "")
    assert launches == []


def test_t04_no_marker_no_launch_no_log(conn, launches):
    """5.2 표 1행 — 표식 없음."""
    iid, dids = _ready(conn, tags="")
    _answer(conn, dids[0])
    assert _resume(conn, iid) == ("", "")
    assert launches == [] and _logs(conn, iid) == []


def test_r3_done_issue_only_drops_the_marker(conn, launches):
    """5.2 표 3행 — 완료 전이가 먼저 떼므로 드물다(raw 로 만든다)."""
    iid, _ = _ready(conn, tags="", n_decisions=0)
    tracker.update(conn, iid, state="done")
    conn.execute("UPDATE issue SET tags=? WHERE id=?", (TAG, iid))
    conn.commit()
    assert _resume(conn, iid) == ("skipped",
                                  "[결정 재개] 닫힌 이슈라 표식만 뗐다")
    assert launches == [] and TAG not in _tags(conn, iid)


def test_t02_open_decision_left_waits(conn, launches):
    """5.2 표 4행 — 로그는 답 경로의 사람 답일 때만 남긴다."""
    iid, dids = _ready(conn, n_decisions=2)
    _answer(conn, dids[0])
    assert _resume(conn, iid) == (
        "waiting", "[결정 재개 대기] 남은 결정 1건 — 모두 답하면 발사한다")
    assert _resume(conn, iid, by="default-auto",
                   source="auto-confirm") == ("waiting", "")
    assert launches == [] and TAG in _tags(conn, iid)
    assert len([t for t in _logs(conn, iid) if "[결정 재개 대기]" in t]) == 1


@pytest.mark.parametrize("by,expected", [
    ("default-auto", "[결정 재개 안 함] 마지막 결정이 60분 자동 확정으로 "
                     "닫혔다 — 발사는 사람이 이슈 화면에서"),
    ("session-default", "[결정 재개 안 함] 마지막 답이 세션 경로"
                        "(session-default)로 들어왔다"),
    ("session-decided", "[결정 재개 안 함] 마지막 답이 세션 경로"
                        "(session-decided)로 들어왔다"),
])
def test_t03_non_user_last_answer_does_not_launch(conn, launches, by,
                                                 expected):
    """5.2 표 5행 — 사람 답이 아닌 출처는 발사도 표식 떼기도 안 한다. 넷째 출처
    `user-via-session` 은 발사는 안 하지만 표식은 뗀다(이슈 #883) — 아래
    `test_i883_*` 가 잰다."""
    iid, dids = _ready(conn)
    _answer(conn, dids[0], by=by)
    assert _resume(conn, iid, by=by) == ("skipped", expected)
    assert launches == [] and TAG in _tags(conn, iid)


def test_i678_auto_confirm_is_silent_no_more(conn, launches, sent):
    """이슈 #678 RC-B — 60분 자동 확정으로 마지막 결정이 닫히면 발사는 접되
    **알림은 보낸다**. 실측 #674·#627 은 적용된 기본값이 전부 무동작이었는데도
    아무 기별이 없어 남은 일이 0 인 판이 열린 채 굳었다."""
    iid, dids = _ready(conn)
    _answer(conn, dids[0], by="default-auto")
    status, line = _resume(conn, iid, by="default-auto",
                           source="auto-confirm")
    assert status == "skipped" and launches == []
    assert [(k, t, kw["issue_id"], kw["body"]) for k, t, kw in sent] == [
        ("decision_resume", f"결정 재개: #{iid} 재개 대상", iid, line)]


@pytest.mark.parametrize("by,marker_kept", [("user-via-session", False),
                                            ("session-default", True),
                                            ("session-decided", True)])
def test_i678_session_path_answers_stay_silent(conn, launches, sent, by,
                                               marker_kept):
    """짝 — 세션 경로의 답은 그대로 무음이다. 답을 넣은 세션이 살아 있어
    알릴 사람이 화면 앞에 없다(RC-B 는 자동 확정 갈래 하나만 연다). 표식은
    출처가 가른다: 대리기록(`user-via-session`)만 뗀다(이슈 #883)."""
    iid, dids = _ready(conn)
    _answer(conn, dids[0], by=by)
    assert _resume(conn, iid, by=by)[0] == "skipped"
    assert launches == [] and sent == []
    assert (TAG in _tags(conn, iid)) is marker_kept


def test_r6_hold_waits_for_the_batch_or_leaves_a_human_hold(conn, launches):
    """5.2 표 6행 — 보류의 주인이 누구냐로 갈린다."""
    ours, d1 = _ready(conn, state="hold", title="우리 보류")
    tracker.add_event(conn, "decision_block", issue_id=ours, detail="x")
    human, d2 = _ready(conn, state="hold", title="사람 보류")
    _answer(conn, d1[0])
    _answer(conn, d2[0])
    assert _resume(conn, ours) == (
        "waiting", "[결정 재개 대기] 보류 중 — 배치가 보류를 푸는 "
                   "tick(10분 이내)에 발사한다")
    assert _resume(conn, human) == (
        "skipped", "[결정 재개 안 함] 사람이 내린 보류다 — 풀고 관제소에서 "
                   "발사해라")
    assert launches == []
    assert TAG in _tags(conn, ours) and TAG in _tags(conn, human)


def test_r7_cap_logs_and_notifies_without_launch(conn, launches, sent):
    """5.2 표 7행 — 보류 해제 tick 의 상한 초과."""
    iid, dids = _ready(conn)
    _answer(conn, dids[0])
    status, line = _resume(conn, iid, source="hold-release",
                           allow_launch=False)
    assert (status, line) == (
        "capped", "[결정 재개 보류] 한 tick 발사 상한(PUSH_RESUME_MAX) 초과 — "
                  "발사는 관제소에서")
    assert launches == [] and TAG in _tags(conn, iid)
    assert [(k, kw["issue_id"], kw["body"]) for k, _t, kw in sent] == [
        ("decision_resume", iid, line)]


def test_t10_two_callers_that_both_saw_the_marker_launch_once(
        conn, launches, monkeypatch):
    """5.2 표 9행 — 두 호출이 모두 표식을 "있음"으로 읽은 경합을 흉내 낸다."""
    iid, dids = _ready(conn)
    _answer(conn, dids[0])
    snapshot = tracker.get(conn, iid)
    real_get = tracker.get
    monkeypatch.setattr(tracker, "get", lambda c, i: dict(snapshot)
                        if i == iid else real_get(c, i))
    first = _resume(conn, iid)
    second = _resume(conn, iid)
    assert first[0] == "launched"
    assert second == ("raced", "[결정 재개] 다른 경로가 먼저 표식을 가져갔다 — "
                               "중복 발사하지 않는다")
    assert len(launches) == 1


def test_t11_launch_success_notifies_once(conn, launches, sent):
    """5.2 표 10행."""
    iid, dids = _ready(conn, auto_next=1)
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert (status, line) == ("launched", "[결정 재개] 마지막 결정에 사람이 "
                              "답했다 — 세션 자동 발사(옵션 출처: 이 이슈 발사분)")
    assert launches[0]["why"] == "결정 답 재개"
    assert launches[0]["auto_next"] is True
    assert TAG not in _tags(conn, iid)
    assert [(k, t, kw["url"].endswith(f"/issues/{iid}"))
            for k, t, kw in sent] == [
        ("decision_resume", f"결정 재개: #{iid} 재개 대상", True)]


@pytest.mark.parametrize("result", [
    "launch-failed: rc=255 ssh 실패 — 후속 이슈는 등록됐다, 발사는 관제소에서",
    "launch-skipped: 사슬이 12단 — 폭주 백스톱(MAX_AUTO_CHAIN=12), 발사는 관제소에서",
    "launch-blocked: 프리플라이트 실패 — x (자원 복구 후 발사는 관제소에서)",
])
def test_t11_failed_launch_restores_the_marker(conn, monkeypatch, sent,
                                              result):
    """5.2 표 11행."""
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **kw: result)
    iid, dids = _ready(conn)
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert status == "failed"
    assert line == (f"[결정 재개 실패] {result[:150]} "
                    "(표식 유지, 발사는 관제소에서)")
    assert TAG in _tags(conn, iid)
    assert [k for k, _t, _kw in sent] == ["decision_resume"]


# T12 — 발사 옵션 출처(설계서 6.2). 발사분만 본다.

def test_t12_own_launch_row_wins_over_the_parent(conn):
    parent = tracker.create(conn, "부모", size="M")
    tracker.add_session(conn, parent, "p1", bg_id="pppp0000", auto_next=0)
    iid = tracker.create(conn, "자식", parent_id=parent, size="M")
    tracker.add_session(conn, iid, "c1", bg_id="cccc0000", auto_next=1)
    row, origin = batch._decision_resume_opts(conn, iid)
    assert (row["bg_id"], bool(row["auto_next"]), origin) == (
        "cccc0000", True, "이 이슈 발사분")


def test_t12_attached_row_is_ignored_for_the_parent_launch_row(conn):
    """붙인 행은 옵션 칸이 스키마 기본값이다(설계서 3절 13항)."""
    parent = tracker.create(conn, "부모", size="M")
    tracker.add_session(conn, parent, "p1", bg_id="pppp0000", auto_next=1,
                        skip_perms=1, notify=1)
    iid = tracker.create(conn, "자식", parent_id=parent, size="M")
    assert tracker.attach_session(conn, iid, "dddd0000",
                                  {"name": "손 세션"}, origin="commit")
    row, origin = batch._decision_resume_opts(conn, iid)
    assert (row["bg_id"], bool(row["auto_next"]), origin) == (
        "pppp0000", True, f"조상 #{parent} 발사분")


def test_t12_walks_the_whole_chain_nearest_first(conn):
    grand = tracker.create(conn, "조부모", size="M")
    tracker.add_session(conn, grand, "g1", bg_id="gggg0000", auto_next=0)
    parent = tracker.create(conn, "부모", parent_id=grand, size="M")
    iid = tracker.create(conn, "자식", parent_id=parent, size="M")
    row, origin = batch._decision_resume_opts(conn, iid)
    assert (row["bg_id"], bool(row["auto_next"]), origin) == (
        "gggg0000", False, f"조상 #{grand} 발사분")
    tracker.add_session(conn, parent, "p1", bg_id="pppp1111", auto_next=1)
    row, origin = batch._decision_resume_opts(conn, iid)
    assert (row["bg_id"], origin) == ("pppp1111", f"조상 #{parent} 발사분")


def test_t12_cycle_stops_without_options(conn):
    a = tracker.create(conn, "a", size="M")
    b = tracker.create(conn, "b", parent_id=a, size="M")
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (b, a))
    conn.commit()
    assert batch._decision_resume_opts(conn, b) == ({}, "")


def test_t12_ancestors_beyond_max_auto_chain_are_not_searched(conn):
    top = tracker.create(conn, "맨 위", size="M")
    tracker.add_session(conn, top, "t1", bg_id="tttt0000")
    cur = top
    for k in range(issues.MAX_AUTO_CHAIN):
        cur = tracker.create(conn, f"사슬 {k}", parent_id=cur, size="M")
    child = tracker.create(conn, "끝", parent_id=cur, size="M")
    assert len(tracker.ancestor_ids(conn, child)) == issues.MAX_AUTO_CHAIN + 1
    assert batch._decision_resume_opts(conn, child) == ({}, "")
    assert batch._decision_resume_opts(conn, cur)[1] == f"조상 #{top} 발사분"


NO_OPTS_LINE = ("[결정 재개 안 함] 답은 받았지만 이어 받을 산 세션도 발사 설정도 없다 — "
                "이슈 화면에서 발사해라")


def test_t12_no_launch_row_anywhere_notifies_and_drops_the_marker(conn, launches, sent):
    """5.2 표 8행 — #560 모양(자기 발사분 없음, 부모도 붙인 행뿐). 산 세션도 없으면 사람에게
    알리고 표식을 뗀다(이슈 #1047 결정 1047.2 — 다시 발화할 이벤트가 없다)."""
    parent = tracker.create(conn, "부모", size="M")
    assert tracker.attach_session(conn, parent, "eeee0000", {"name": "손"},
                                  origin="inherit")
    iid, dids = _ready(conn, launch=False, parent_id=parent)
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert (status, line) == ("no-opts", NO_OPTS_LINE)
    assert launches == [] and TAG not in _tags(conn, iid)
    assert [(k, kw["url"].rsplit("/", 1)[1]) for k, _t, kw in sent] == [
        ("decision_resume", str(iid))]
    assert sent[0][2]["body"] == NO_OPTS_LINE


# ── 이슈 #1047: 발사분 없는 이슈 — 산 세션에 답 전달, 없으면 알림 ─────────────
# 설계서 specs/2026-10-13-decision-resume-noopts-design.md 4·5절.

SID = "0f0f0f0f-1111-4222-8333-444444444444"


def _live(sid=SID, status="idle", sock="/run/test/peer.sock"):
    """CLI 레지스트리에 산 세션 한 행을 둔다(`peersock.lookup` 이 읽는 꼴)."""
    d = os.environ["WATCHDOG_CLAUDE_SESSIONS"]
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{sid[:4]}.json"), "w", encoding="utf-8") as f:
        import json
        json.dump({"pid": os.getpid(), "sessionId": sid, "messagingSocketPath": sock,
                   "status": status}, f)
    return sock


def _commit_row(conn, iid, sid=SID, attached_at=None):
    tracker.attach_session(conn, iid, sid[:8], {"name": "터미널", "sid": sid},
                           origin="commit")
    if attached_at:
        conn.execute("UPDATE issue_session SET attached_at=? WHERE issue_id=? AND claude_sid=?",
                     (attached_at, iid, sid))
        conn.commit()


@pytest.fixture()
def posts(monkeypatch):
    """`peersock.post` 대역 — (소켓, 글) 을 모은다."""
    got = []
    monkeypatch.setattr(peersock, "post", lambda sock, text, **kw: got.append((sock, text)))
    return got


@pytest.mark.parametrize("status,label", [("idle", "쉬는 중"), ("busy", "일하는 중")])
def test_d1_live_session_gets_the_answer_instead_of_a_launch(conn, launches, sent, posts,
                                                             status, label):
    """D1 — `commit` 행뿐인 이슈(터미널 세션)에 산 세션이 있으면 답을 그 소켓에 넣는다. 발사는
    없고 표식은 뗀다. 양 상태는 T12(산 세션 없음 → 알림만)."""
    iid, dids = _ready(conn, launch=False, title="터미널 이슈")
    _commit_row(conn, iid)
    sock = _live(status=status)
    _answer(conn, dids[0])
    status_, line = _resume(conn, iid)
    want = (f"[결정 재개] 답을 산 세션 {SID[:8]}({label})에 전달했다 — 발사분이 없어 새 세션은 "
            "띄우지 않는다")
    assert (status_, line) == ("delivered", want)
    assert launches == [] and TAG not in _tags(conn, iid)
    assert [s for s, _t in posts] == [sock]
    text = posts[0][1]
    assert text.startswith(f"[관제소] 이슈 #{iid} 의 결정에 사람이 답했다 — {iid}.1 결정 0 → 1) 가")
    assert f"bin/issue-decisions {iid}`" in text and "--pending" not in text
    assert [k for k, _t, _kw in sent] == ["decision_resume"] and sent[0][2]["body"] == want


@pytest.mark.parametrize("moved", [True, False], ids=["moved-later", "other-issue-earlier"])
def test_d2_session_that_moved_to_another_issue_is_not_chosen(conn, launches, sent, posts,
                                                             moved):
    """D2 — 산 세션이 이 이슈 뒤에 다른 이슈에 붙었으면 일을 옮긴 것이라 끼어들지 않는다(설계서
    4.2 의 3). 양 상태: 다른 이슈에 붙은 것이 이 이슈보다 먼저면 그대로 전달한다."""
    iid, dids = _ready(conn, launch=False)
    other = tracker.create(conn, "다른 이슈", size="M")
    _commit_row(conn, iid, attached_at="2026-10-13T10:00:00")
    _commit_row(conn, other, attached_at="2026-10-13T11:00:00" if moved
                else "2026-10-13T09:00:00")
    _live()
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    if moved:
        assert (status, line) == ("no-opts", NO_OPTS_LINE) and posts == []
    else:
        assert status == "delivered" and len(posts) == 1
    assert launches == [] and TAG not in _tags(conn, iid) and len(sent) == 1


def test_d2_older_live_row_is_tried_when_the_newest_session_is_gone(conn, launches, posts):
    """4.2 의 1·2 — 최신 행이 죽었으면(레지스트리에 없다) 그 앞의 산 세션을 고른다."""
    iid, dids = _ready(conn, launch=False)
    dead = "deadbeef-1111-4222-8333-444444444444"
    _commit_row(conn, iid, attached_at="2026-10-13T10:00:00")
    _commit_row(conn, iid, sid=dead, attached_at="2026-10-13T11:00:00")
    conn.execute("UPDATE issue_session SET created=? WHERE claude_sid=?",
                 ("2026-10-13T11:00:00", dead))
    conn.commit()
    sock = _live()
    _answer(conn, dids[0])
    assert _resume(conn, iid)[0] == "delivered" and [s for s, _t in posts] == [sock]


@pytest.mark.parametrize("fail", ["post", "registry"])
def test_d3_delivery_failure_is_not_reported_as_delivery(conn, launches, sent, monkeypatch,
                                                         fail):
    """D3 — 소켓이 거절하거나 레지스트리를 못 읽으면 전달로 적지 않고 알림 갈래로 간다."""
    iid, dids = _ready(conn, launch=False)
    _commit_row(conn, iid)
    _live()
    if fail == "post":
        def _post(sock, text, **kw):
            raise peersock.PeerError("연결 실패(/run/test/peer.sock): 거부")
        monkeypatch.setattr(peersock, "post", _post)
    else:
        def _lookup(sid):
            raise peersock.RegistryError("읽기 거부")
        monkeypatch.setattr(peersock, "lookup", _lookup)
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert status == "no-opts" and line.startswith(NO_OPTS_LINE)
    assert "전달했다" not in line
    if fail == "post":
        assert "전달 실패" in line and "거부" in line
    assert launches == [] and TAG not in _tags(conn, iid)
    assert [k for k, _t, _kw in sent] == ["decision_resume"]


@pytest.mark.parametrize("shape", ["live", "nobody", "has-launch-row"])
def test_d4_our_hold_without_launch_rows_does_not_promise_a_tick(conn, launches, sent, posts,
                                                                shape):
    """D4 — 우리 보류 중에 답했는데 발사분이 없으면 tick 을 약속하지 않고 바로 전달하거나 알린다.
    양 상태: 발사분이 있으면 종전대로 tick 을 기다린다(`waiting`)."""
    iid, dids = _ready(conn, state="hold", launch=(shape == "has-launch-row"))
    tracker.add_event(conn, "decision_block", issue_id=iid, detail="x")
    _commit_row(conn, iid)
    if shape == "live":
        _live()
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert launches == []
    if shape == "has-launch-row":
        assert status == "waiting" and "tick(10분 이내)에 발사한다" in line
        assert TAG in _tags(conn, iid) and posts == [] and sent == []
        return
    assert status == ("delivered" if shape == "live" else "no-opts")
    assert len(posts) == (1 if shape == "live" else 0)
    assert not any("[결정 재개 대기]" in t for t in _logs(conn, iid))
    assert TAG not in _tags(conn, iid) and len(sent) == 1
    # 뒤에 배치가 보류를 풀어도 표식이 없어 같은 재개가 다시 닿지 않는다(재개 로그·알림·전달
    # 중복 0). 해제 자체의 `[발사 차단 해제]` 줄은 보류를 푼 기록이라 센다.
    def resume_logs():
        return [t for t in _logs(conn, iid) if t.startswith("[결정 재개")]
    before = resume_logs()
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 1)
    assert tracker.get(conn, iid)["state"] == "open"
    assert resume_logs() == before and len(sent) == 1
    assert len(posts) == (1 if shape == "live" else 0)


def test_d5_lost_claim_neither_delivers_nor_notifies(conn, launches, sent, posts, monkeypatch):
    """D5 — 다른 경로가 표식을 먼저 뗐으면(선점에 졌으면) 전달도 알림도 하지 않는다."""
    iid, dids = _ready(conn, launch=False)
    _commit_row(conn, iid)
    _live()
    _answer(conn, dids[0])
    monkeypatch.setattr(tracker, "claim_issue_tag", lambda *a, **kw: False)
    status, _line = _resume(conn, iid)
    assert status == "raced" and posts == [] and sent == [] and launches == []


def test_coord_issue_resumes_without_launch_options(conn, launches, sent):
    """조정 이슈(태그 `조정`, 이슈 #841)는 발사분이 하나도 없어도 `no-opts` 로 접지 않고 `{}` 로
    `_auto_launch` 를 부른다 — 조정 이슈의 발사는 현재 조정자 호출이라 발사 옵션이 필요 없다.
    조정자가 스스로 만든 조정 이슈에는 발사분이 없어, 여기서 접으면 계획 승인이 영영 안 간다.
    양 상태는 바로 위 `test_t12_no_launch_row_anywhere_logs_only`(일반 이슈는 no-opts)다."""
    iid, dids = _ready(conn, tags=f"조정,{TAG}", launch=False)
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert (status, line) == ("launched", "[결정 재개] 마지막 결정에 사람이 "
                              "답했다 — 세션 자동 발사(옵션 출처: 이슈 조정자 호출)")
    assert [(c["iid"], c["last"]) for c in launches] == [(iid, {})]
    assert launches[0]["why"] == "결정 답 재개" and launches[0]["auto_next"] is False
    assert TAG not in _tags(conn, iid)
    assert [k for k, _t, _kw in sent] == ["decision_resume"]


@pytest.mark.parametrize("called", [True, False], ids=["call-ok", "call-failed"])
def test_coord_resume_keeps_a_mark_set_while_the_coordinator_call_runs(conn, monkeypatch,
                                                                       called):
    """조정 이슈의 결정 재개(이슈 #841, 리뷰 Minor 1 판정) — 표식은 조정자를 부르기 **전에** 결정
    재개가 선점해 뗀다. 멈춘 조정자를 이어 깨우는 동안(~20초) 깨어난 조정자가 다음 결정에 새 표식을
    달 수 있다 — 호출이 끝난 뒤 그 표식을 떼면 사람이 그 결정에 답해도 재개가 표식 없음으로 접힌다.
    그래서 조정자 호출은 표식을 안 뗀다. 양 상태: 호출이 실패하면 결정 재개가 표식을 되단다."""
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    iid, dids = _ready(conn, tags=f"조정,{TAG}", launch=False)
    _answer(conn, dids[0])
    at_call = []

    def call(c, i, **kw):
        at_call.append(TAG in _tags(conn, i))           # 부를 때는 결정 재개가 이미 뗐다
        if not called:
            return False, "launch-failed: 1세대 이슈 조정 세션 cccccccc 를 못 깨웠다 — x"
        tracker.add_issue_tag(c, i, TAG)                # 깨어난 조정자가 다음 결정에 표식을 단다
        return True, "launched · cccccccc (1세대 이슈 조정 세션 — 깨움)"
    monkeypatch.setattr(coord, "call", call)
    status, _line = _resume(conn, iid)
    assert status == ("launched" if called else "failed") and at_call == [False]
    assert TAG in _tags(conn, iid)


def test_t12_the_chosen_row_and_its_auto_next_reach_auto_launch(conn,
                                                               launches):
    parent = tracker.create(conn, "부모", size="M")
    tracker.add_session(conn, parent, "p1", bg_id="pppp0000", auto_next=1,
                        model="sonnet")
    iid, dids = _ready(conn, launch=False, parent_id=parent)
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert status == "launched"
    assert line.endswith(f"(옵션 출처: 조상 #{parent} 발사분)")
    assert launches[0]["last"]["bg_id"] == "pppp0000"
    assert launches[0]["last"]["model"] == "sonnet"
    assert launches[0]["auto_next"] is True


# T9 — 라이브 가드 그물(설계서 8.4). 진짜 `_auto_launch` 를 태운다. 산 세션의 정본은 CLI
# 레지스트리다(이슈 #841) — 옛 그물은 `_launch_agents` 를 바꿔 「도는 세션」을 흉내 냈다.

def _real_launch_env(monkeypatch, *sessions):
    """진짜 `_auto_launch` 환경 — 프리플라이트는 통과시키고, `(bg, status)` 마다 산 세션
    하나를 레지스트리에 꽂는다(`status` 는 `busy`=일하는 중, `idle`=쉬는 중). 어느 이슈에
    묶였는지는 발사 행(`_ready` 의 `aaaa1111`)이 정한다."""
    monkeypatch.setattr(preflight, "check_body", lambda text: ([], ""))
    alive = {}
    monkeypatch.setattr(sessguard, "proc_start", alive.get)
    for pid, (bg, status) in enumerate(sessions, start=11):
        write_session(sessguard.root(), f"{bg}-1111-4222-8333-944455556666",
                      pid=pid, status=status)
        alive[pid] = "100"


def test_t09_live_session_on_the_issue_blocks_and_the_marker_survives(
        conn, monkeypatch, sent, _isolate_dispatch_run_claude):
    iid, dids = _ready(conn)
    _real_launch_env(monkeypatch, ("aaaa1111", "busy"))
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert status == "failed"
    assert "launch-blocked: 이 이슈에 산 세션이 있다 — aaaa1111(일하는 중)" in line
    assert _isolate_dispatch_run_claude == []
    assert TAG in _tags(conn, iid)
    assert [k for k, _t, _kw in sent] == ["launch_blocked", "decision_resume"]


def test_t09_session_recorded_only_on_the_parent_is_not_seen(
        conn, monkeypatch, _isolate_dispatch_run_claude):
    parent = tracker.create(conn, "부모", size="M")
    tracker.add_session(conn, parent, "p1", bg_id="aaaa1111", skip_perms=1)
    iid, dids = _ready(conn, launch=False, parent_id=parent)
    _real_launch_env(monkeypatch, ("aaaa1111", "busy"))
    _answer(conn, dids[0])
    status, _line = _resume(conn, iid)
    assert status == "launched"
    assert len(_isolate_dispatch_run_claude) == 1
    assert tracker.get(conn, iid)["state"] == "doing"
    assert TAG not in _tags(conn, iid)


def test_t09_unreadable_registry_blocks_and_the_marker_survives(
        conn, monkeypatch, _isolate_dispatch_run_claude):
    """레지스트리를 못 읽으면 막고 표식을 남긴다 — 못 물어본 것을 '없다'로 접지 않는다
    (fail-closed, spec 13). 옛 그물(`agents` 조회 실패면 통과)이 뒤집힌 자리다."""
    iid, dids = _ready(conn)
    monkeypatch.setattr(preflight, "check_body", lambda text: ([], ""))
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))  # 폴더 아님 = 못 읽음(없음은 빈 목록, #20089)
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert status == "failed"
    assert "launch-blocked: 세션 레지스트리를 못 읽었다" in line
    assert _isolate_dispatch_run_claude == []
    assert TAG in _tags(conn, iid)


# ── 태스크 3: 방아쇠 배선(실제 진입점) ────────────────────────────────

def _push_notified(conn, did, minutes):
    """이미 찍힌 `notified_at` 을 뒤로 민다 — `mark_decision_notified` 는 첫
    도달 전용(`notified_at IS NULL`)이라 raw UPDATE 로 한다."""
    conn.execute("UPDATE issue_decision SET notified_at=? WHERE id=?",
                 (_ago(minutes), did))
    conn.commit()


@pytest.mark.parametrize("state", ["open", "doing"])
def test_t01_human_answer_to_the_last_decision_launches(conn, launches,
                                                        state):
    iid, dids = _ready(conn, state=state)
    code, _body, loc = decisions.handle_answer(dids[0], {"opt": ["1"]})
    assert (code, loc) == (200, f"/decisions?d={dids[0]}")
    assert [(c["iid"], c["why"]) for c in launches] == [(iid, "결정 답 재개")]
    assert TAG not in _tags(conn, iid)
    assert _logs(conn, iid)[0].startswith(
        "[결정 재개] 마지막 결정에 사람이 답했다")


def test_t01_answer_is_kept_when_the_resume_crashes(conn, monkeypatch):
    """답은 이미 저장됐다 — 재개가 터져도 답 요청은 302 다."""
    _iid, dids = _ready(conn)

    def _boom(*a, **kw):
        raise RuntimeError("재개 사고")
    monkeypatch.setattr(batch, "resume_on_decision", _boom)
    code, _body, loc = decisions.handle_answer(dids[0], {"opt": ["1"]})
    assert (code, loc) == (200, f"/decisions?d={dids[0]}")
    assert tracker.get_decision(conn, dids[0])["state"] == "answered"


@pytest.mark.parametrize("via,marker_kept", [("session", False),
                                             ("session-default", True)])
def test_t03_session_path_answers_do_not_launch(conn, launches, via,
                                                marker_kept):
    """실제 진입점 — 세션 경로의 답은 어느 쪽이든 안 띄운다. 표식은
    `via=session`(대리기록, 출처 `user-via-session`)만 뗀다(이슈 #883)."""
    iid, dids = _ready(conn)
    decisions.handle_answer(dids[0], {"opt": ["1"], "via": [via]})
    assert launches == []
    assert (TAG in _tags(conn, iid)) is marker_kept


def test_t03_handle_decided_does_not_launch(conn, launches):
    iid, _ = _ready(conn, n_decisions=0)
    code, _body, _loc = decisions.handle_decided(
        iid, {"title": ["갈림길"], "chose": ["가"]})
    assert code == 200 and launches == [] and TAG in _tags(conn, iid)


def test_t05_a_blocked_issue_launches_on_the_answer_and_only_once(conn, launches):
    """막힘이 상태를 안 쓰므로 답한 순간 뜬다(이슈 #20018) — 배치가 푸는 tick 을 안 기다리고, 그 tick 은 또 띄우지 않는다."""
    iid, dids = _ready(conn)
    tracker.mark_decision_notified(conn, dids[0], at=_ago(PAST))
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    assert tracker.get(conn, iid)["state"] == "open"
    decisions.handle_answer(dids[0], {"opt": ["1"]})
    assert len(launches) == 1 and TAG not in _tags(conn, iid)
    assert _events(conn, iid, "decision_unblock") == 1
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert len(launches) == 1 and _events(conn, iid, "decision_unblock") == 1


def test_t05_a_failed_answer_launch_is_not_retried_by_the_tick(conn, sent, monkeypatch):
    """답으로 띄운 것이 실패하면 표식을 되살리고 사람에게 넘긴다. 푸는 tick 이 같은 답으로 한 번 더 띄우면 「떠 있을 수도 있다」는
    실패 뒤에 세션이 둘 선다."""
    tried = []
    monkeypatch.setattr(issues, "_auto_launch", lambda c, i, *a, **k: tried.append(i) or
                        "launch-failed: timed out — 세션은 떠 있을 수도 있다")
    iid, dids = _ready(conn)
    tracker.mark_decision_notified(conn, dids[0], at=_ago(PAST))
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    decisions.handle_answer(dids[0], {"opt": ["1"]})
    n = len(sent)
    assert tried == [iid] and TAG in _tags(conn, iid)
    batch.hold_undecided_issues(emit_fn=SILENT)
    assert tried == [iid] and len(sent) == n


def test_t05_an_old_decision_hold_launches_on_the_release_tick_not_on_the_answer(
        conn, launches):
    """판 2 앞의 코드가 세운 보류 — 답은 기다리고, 배치가 보류를 풀며 띄운다."""
    iid, dids = _ready(conn, state="hold")
    tracker.mark_decision_notified(conn, dids[0], at=_ago(PAST))
    tracker.add_event(conn, "decision_block", issue_id=iid, detail=f"{dids[0]}:x")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    decisions.handle_answer(dids[0], {"opt": ["1"]})
    assert launches == [] and TAG in _tags(conn, iid)
    assert _logs(conn, iid)[0].startswith("[결정 재개 대기] 보류 중")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 1)
    assert tracker.get(conn, iid)["state"] == "open"
    assert len(launches) == 1 and TAG not in _tags(conn, iid)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert len(launches) == 1


def test_t05_release_still_counts_when_the_resume_crashes(conn, monkeypatch):
    iid, dids = _ready(conn)
    tracker.mark_decision_notified(conn, dids[0], at=_ago(PAST))
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    _answer(conn, dids[0])

    def _boom(*a, **kw):
        raise RuntimeError("재개 사고")
    monkeypatch.setattr(batch, "resume_on_decision", _boom)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 1)
    assert tracker.get(conn, iid)["state"] == "open"


def test_t06_human_hold_is_left_alone(conn, launches):
    iid, dids = _ready(conn, state="hold")
    decisions.handle_answer(dids[0], {"opt": ["1"]})
    assert _logs(conn, iid)[0].startswith(
        "[결정 재개 안 함] 사람이 내린 보류다")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert tracker.get(conn, iid)["state"] == "hold"
    assert launches == [] and TAG in _tags(conn, iid)


def test_t07_auto_confirm_closing_the_last_decision_does_not_launch(
        conn, launches, sent):
    """발사는 안 한다 — 다만 **무음은 아니다**(이슈 #678 RC-B). 옛 판은 여기서
    `sent == []` 을 재며 그 침묵을 계약으로 굳히고 있었다: 자동 확정이 남은 일을
    0 으로 만든 판이 아무 기별 없이 열린 채 남는 경로가 정확히 이것이다."""
    iid = tracker.create(conn, "자동 확정", tags=TAG, size="M")
    tracker.add_session(conn, iid, "i1x1", bg_id="aaaa1111")
    did = tracker.add_decision(conn, iid, title="기본값 있음", body="b",
                               options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, did, at=_ago(PAST))
    assert batch.apply_decision_defaults() == 1
    assert launches == [] and TAG in _tags(conn, iid)
    assert [(k, kw["issue_id"]) for k, _t, kw in sent] == [
        ("decision_resume", iid)]
    assert _logs(conn, iid)[0].startswith(
        "[결정 재개 안 함] 마지막 결정이 60분 자동 확정으로 닫혔다")


def test_t08_auto_confirm_after_the_human_answer_blocks_the_release_launch(
        conn, launches):
    iid = tracker.create(conn, "섞인 출처", tags=TAG, size="M")
    tracker.add_session(conn, iid, "i1x1", bg_id="aaaa1111")
    a = tracker.add_decision(conn, iid, title="기본값 없음", body="b",
                             options=["가", "나"])
    b = tracker.add_decision(conn, iid, title="기본값 있음", body="b",
                             options=["가", "나"], default_opt=1)
    tracker.mark_decision_notified(conn, a, at=_ago(PAST))
    tracker.mark_decision_notified(conn, b, at=_ago(1))
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    decisions.handle_answer(a, {"opt": ["1"]})          # 사람 답, 1건 남음
    assert launches == []
    _push_notified(conn, b, PAST)
    assert batch.apply_decision_defaults() == 1         # 마지막은 자동 확정
    assert tracker.last_answer_source(conn, iid) == "default-auto"
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)      # 자동 확정이 부른 재개가 이미 풀었다
    assert _events(conn, iid, "decision_unblock") == 1
    assert launches == [] and TAG in _tags(conn, iid)


def test_t09_entry_answer_without_via_is_caught_by_the_live_guard(
        conn, monkeypatch, sent, _isolate_dispatch_run_claude):
    iid, dids = _ready(conn)
    _real_launch_env(monkeypatch, ("aaaa1111", "busy"))
    code, _body, _loc = decisions.handle_answer(dids[0], {"opt": ["1"]})
    assert code == 200
    assert _isolate_dispatch_run_claude == [] and TAG in _tags(conn, iid)
    assert _logs(conn, iid)[0].startswith("[결정 재개 실패] launch-blocked")


def test_t13_release_tick_launches_at_most_push_resume_max(conn, launches,
                                                          sent):
    held = []
    for k in range(batch.PUSH_RESUME_MAX + 1):
        iid, dids = _ready(conn, title=f"보류 {k}")
        tracker.mark_decision_notified(conn, dids[0], at=_ago(PAST))
        held.append((iid, dids[0]))
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (len(held), 0)
    for _iid, did in held:
        _answer(conn, did)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, len(held))
    assert len(launches) == batch.PUSH_RESUME_MAX
    kept = [iid for iid, _did in held if TAG in _tags(conn, iid)]
    assert len(kept) == 1
    assert _logs(conn, kept[0])[0].startswith(
        "[결정 재개 보류] 한 tick 발사 상한")
    capped = [kw["issue_id"] for kind, _t, kw in sent
              if kind == "decision_resume" and "상한" in kw["body"]]
    assert capped == kept


@pytest.mark.parametrize("state,auto", [("open", False), ("doing", False),
                                        ("hold", True)])
def test_t16_mark_doing_drops_the_marker_even_on_early_return(conn, state,
                                                             auto):
    iid = tracker.create(conn, "새 세션", state=state, tags=f"a,{TAG}", size="M")
    issues._mark_doing(conn, iid, auto=auto)
    assert _tags(conn, iid) == ["a"]


# ── 태스크 4: 엔드포인트와 CLI ─────────────────────────────────────────

def test_t17_on_off_and_idempotence(conn):
    iid = tracker.create(conn, "표식 켜기", size="M")
    tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"])
    assert decisions.handle_wait_decision(
        iid, {"on": ["1"], "by": ["session"], "back": ["detail"]}) == (
        200, "", f"/issues/{iid}")
    assert TAG in _tags(conn, iid)
    assert _logs(conn, iid)[0].startswith("[결정 재개 표식] 세션이 켰다")
    n = len(_logs(conn, iid))
    assert decisions.handle_wait_decision(iid, {"on": ["1"]}) == (
        200, "", "/decisions")
    assert len(_logs(conn, iid)) == n          # 이미 달렸다 — 로그를 안 늘린다
    assert decisions.handle_wait_decision(iid, {"on": ["0"]}) == (
        200, "", "/decisions")
    assert TAG not in _tags(conn, iid)
    assert _logs(conn, iid)[0] == "[결정 재개 표식] 껐다"
    n = len(_logs(conn, iid))
    assert decisions.handle_wait_decision(iid, {"on": ["0"]})[0] == 200
    assert len(_logs(conn, iid)) == n          # 없는 표식 끄기 — 로그 없음


def test_t17_rejects_bad_input(conn):
    iid = tracker.create(conn, "입력", size="M")
    assert decisions.handle_wait_decision(iid, {"on": ["yes"]})[0] == 400
    assert decisions.handle_wait_decision(iid, {})[0] == 400
    assert decisions.handle_wait_decision(999999, {"on": ["1"]})[0] == 404


def test_t17_refuses_without_open_decisions_or_on_done(conn):
    iid = tracker.create(conn, "결정 없음", size="M")
    code, body, loc = decisions.handle_wait_decision(iid, {"on": ["1"]})
    assert (code, loc) == (409, None) and body.startswith("열린 결정이 없다")
    assert TAG not in _tags(conn, iid)
    done = tracker.create(conn, "닫힘", state="done", size="M")
    tracker.add_decision(conn, done, title="t", body="b")
    assert decisions.handle_wait_decision(done, {"on": ["1"]})[0] == 409
    assert TAG not in _tags(conn, done)


def test_t17_answer_landing_right_after_the_tag_is_added_gets_409(
        conn, monkeypatch):
    """설계서 8.2 — 표식을 단 직후 마지막 결정에 답이 들어온 엇갈림."""
    iid = tracker.create(conn, "엇갈림", size="M")
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    real_add = tracker.add_issue_tag

    def _add_then_answer(c, i, tag):
        ok = real_add(c, i, tag)
        tracker.answer_decision(c, did, answer="1) 가", answer_opt=1, by="user")
        return ok
    monkeypatch.setattr(tracker, "add_issue_tag", _add_then_answer)
    code, body, loc = decisions.handle_wait_decision(iid, {"on": ["1"]})
    assert (code, loc) == (409, None)
    assert body.startswith("방금 마지막 결정에 답이 왔다")
    assert TAG not in _tags(conn, iid)
    assert not any("[결정 재개 표식]" in t for t in _logs(conn, iid))


def test_t18_route_needs_the_token_and_the_allowlist(conn, monkeypatch):
    import console
    from helpers import LiveConsole
    iid = tracker.create(conn, "라우트", body="본문 그대로", size="M")
    tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"])
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    assert console.parse_issue_path(f"/issues/{iid}/wait-decision") == (
        iid, "wait-decision")
    with LiveConsole() as c:
        code, _loc, _ = c.post(f"/issues/{iid}/wait-decision", {"on": "1"})
        assert code == 403 and TAG not in _tags(conn, iid)
        code, loc, _ = c.post(f"/issues/{iid}/wait-decision",
                              {"on": "1", "back": "detail"}, token="tok")
        assert (code, loc) == (302, f"/issues/{iid}")
    row = tracker.get(conn, iid)
    assert TAG in row["tags"].split(",")
    assert (row["title"], row["body"], row["state"]) == (
        "라우트", "본문 그대로", "open")


def _load_wait_cli():
    path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "bin", "issue-wait-decision")
    loader = importlib.machinery.SourceFileLoader("issue_wait_decision_cli",
                                                  path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_t19_cli_parser():
    cli = _load_wait_cli()
    assert cli.parse_args(["580"]) == cli.Args(580, False, "")
    assert cli.parse_args(["580", "--off"]) == cli.Args(580, True, "")
    assert cli.parse_args(["--off", "580"]) == cli.Args(580, True, "")
    assert cli.parse_args([]).err == cli.USAGE
    assert cli.parse_args(["580", "581"]).err == cli.USAGE
    assert cli.parse_args(["580", "--of"]).err == "모르는 옵션이다: --of"
    assert cli.parse_args(["#580"]).err == "이슈 번호가 아니다: '#580'"


def test_t19_cli_main_reads_302_as_success_and_409_as_failure(
        conn, monkeypatch, capsys):
    import console
    from helpers import LiveConsole
    cli = _load_wait_cli()
    iid = tracker.create(conn, "CLI", size="M")
    tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"])
    bare = tracker.create(conn, "결정 없음", size="M")
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    with LiveConsole() as c:
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        assert cli.main([str(iid)]) == 0
        out = capsys.readouterr().out
        assert f"표식을 달았다 #{iid}" in out
        # 턴 끝 분류기가 awaiting input 으로 세우는 단독 줄 안내(이슈 #1426)
        assert (f"`blocked: 관제소 결정 답 대기 — {c.base.rstrip('/')}/issues/{iid}`"
                in out), out
        assert "`result:` 줄로 끝내지 마라" in out
        assert TAG in _tags(conn, iid)
        assert _logs(conn, iid)[0].startswith("[결정 재개 표식] 세션이 켰다")
        assert cli.main([str(bare)]) == 1
        assert "실패: 409 열린 결정이 없다" in capsys.readouterr().err
        assert cli.main([str(iid), "--off"]) == 0
        assert TAG not in _tags(conn, iid)
    assert cli.main(["x"]) == 2


def test_t19_cli_main_reads_308_as_failure(monkeypatch, capsys):
    """평문 포트의 308 은 성공이 아니다(이슈 #732 A1) — 위 302/409 테스트와
    같은 계약, 콘솔 핸들러는 302 만 내므로 308 은 https 콘솔이 평문 포트로
    잘못 갔다는 신호다. `LiveConsole` 은 302 만 내 308 을 재현 못 하므로
    평문 스텁을 쓴다."""
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(308)
            self.send_header(
                "Location", "https://192.0.2.8:8097/issues/580/wait-decision")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cli = _load_wait_cli()
    try:
        monkeypatch.setenv(
            "WATCHDOG_OPS", f"http://127.0.0.1:{srv.server_address[1]}")
        monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
        rc = cli.main(["580"])
    finally:
        srv.shutdown()
        srv.server_close()
    assert rc == 1
    assert "실패: 308" in capsys.readouterr().err


# ── 접면 리뷰 수리(#580): C1①③·I1·M1 ───────────────────────────────────

def _events(conn, iid, kind):
    return conn.execute(
        "SELECT COUNT(*) c FROM session_event WHERE issue_id=? AND kind=?",
        (iid, kind)).fetchone()["c"]


def _merge_request(conn, issue_id, state, branch="i580-parent"):
    """`merge_request` 행 하나 — 기존 테스트(test_recent.py 등)의 모양을 따른다."""
    at = _ago(0)
    conn.execute(
        "INSERT INTO merge_request(issue_id,repo,branch,base,green,state,"
        "detail,created,updated) VALUES(?,?,?,'develop','초록',?,'',?,?)",
        (issue_id, "edge", branch, state, at, at))
    conn.commit()


def test_c1_decision_resume_waits_for_merge_axis(conn, launches):
    """C1① — 결정 재개가 다른 대기 축(wait:merge)이 함께 달려 있고 그
    머지가 아직 성사되지 않았으면 발사하지 않고 대기 로그만 남긴다(수리 2,
    N1 — 부모 없는 낡은 wait:merge 는 아래 test_n1_parentless_* 가 잰다)."""
    parent = tracker.create(conn, "부모", size="M")
    _merge_request(conn, parent, "waiting")
    iid, dids = _ready(conn, tags=f"{TAG},wait:merge", parent_id=parent)
    _answer(conn, dids[0])
    assert _resume(conn, iid) == (
        "waiting", "[결정 재개 대기] wait:merge 가 함께 달려 있다 — "
                   "머지 재개가 발사한다")
    assert launches == []
    assert TAG in _tags(conn, iid) and "wait:merge" in _tags(conn, iid)


def test_c1_hold_release_waits_for_push_axis(conn, launches):
    """C1① — 보류 해제 경로에서도 다른 대기 축(wait:push)이 함께 달려
    있으면 발사하지 않는다."""
    iid, dids = _ready(conn, tags=f"{TAG},wait:push")
    _answer(conn, dids[0])
    assert _resume(conn, iid, source="hold-release") == (
        "waiting", "[결정 재개 대기] wait:push 가 함께 달려 있다 — "
                   "push 재개가 발사한다")
    assert launches == []
    assert TAG in _tags(conn, iid) and "wait:push" in _tags(conn, iid)


def test_c1_merge_resume_does_not_revive_marker(conn, monkeypatch):
    """C1③ — 머지 재개(batch.resume_on_merge)가 발사 성공 뒤 이미 뗀
    wait:decision 을 스냅숏 태그 덮어쓰기로 되살리지 않는다."""
    parent = tracker.create(conn, "부모", size="M")
    child = tracker.create(conn, "자식", tags=f"{TAG},wait:merge",
                           parent_id=parent, size="M")

    def _stub(c, iid, last, **kw):
        # 실제 `_auto_launch` 성공 갈래의 `_mark_doing` 이 발사 직후 뗀다.
        tracker.claim_issue_tag(c, iid, TAG)
        return "launched · ab12cd34 (머지 재개)"
    monkeypatch.setattr(issues, "_auto_launch", _stub)
    n, _summary = batch.resume_on_merge(parent, "abc1234")
    assert n == 1
    tags = _tags(conn, child)
    assert TAG not in tags and "wait:merge" not in tags


def test_c1_push_resume_does_not_revive_marker(conn, monkeypatch, tmp_path):
    """C1③ — push 재개(batch.resume_on_push)가 발사 성공 뒤 이미 뗀
    wait:decision 을 스냅숏 태그 덮어쓰기로 되살리지 않는다."""
    monkeypatch.setattr(batch, "PUSH_STATE_PATH",
                        str(tmp_path / "push-state.json"))
    iid = tracker.create(conn, "재개 대상", tags=f"{TAG},wait:push,repo:edge", size="M")   # 저장소를 정한 대기(이슈 #20179 판 2)

    def _stub(c, i, last, **kw):
        tracker.claim_issue_tag(c, i, TAG)
        return "launched · ab12cd34 (push 재개)"
    monkeypatch.setattr(issues, "_auto_launch", _stub)
    batch.resume_on_push(tip="aaa1111")                 # 기준선
    n, _summary = batch.resume_on_push(tip="bbb2222")   # tip 변화 → 재개
    assert n == 1
    tags = _tags(conn, iid)
    assert TAG not in tags and "wait:push" not in tags


def test_i1_a_block_settled_without_the_answer_path_launches_next_tick(conn, launches):
    """I1 — 답 경로가 재개를 못 부른 채 막던 결정이 없어져도(답만 저장됐거나 남은 결정을 거뒀다) 푸는 tick 이 재개를
    판정한다."""
    iid, dids = _ready(conn)
    tracker.mark_decision_notified(conn, dids[0], at=_ago(PAST))
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    _answer(conn, dids[0])
    assert launches == []
    before = _events(conn, iid, "decision_unblock")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 1)
    assert len(launches) == 1
    assert _events(conn, iid, "decision_unblock") == before + 1
    assert TAG not in _tags(conn, iid)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert len(launches) == 1                        # 한 tick 더 — 발사는 그대로


def test_i1_an_unmarked_block_is_freed_without_a_launch(conn, launches):
    """I1 양 상태 — 표식이 없으면 푸는 사건만 남고 띄우지 않는다."""
    iid, dids = _ready(conn, tags="")
    tracker.mark_decision_notified(conn, dids[0], at=_ago(PAST))
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    _answer(conn, dids[0])
    before = _events(conn, iid, "decision_unblock")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 1)
    assert _events(conn, iid, "decision_unblock") == before + 1
    assert launches == []


def test_m1_followup_form_drops_marker(conn):
    """M1 — 상세 화면 후속 폼(issues.handle_followup)이 wait:decision
    표식을 자식에 넘기지 않는다. 일반 태그는 그대로 승계한다."""
    parent = tracker.create(conn, "부모", tags=f"관제소,{TAG}", size="M")
    code, _body, loc = issues.handle_followup(
        parent, {"title": ["잔여"], "token": ["t"]})
    assert code == 200
    new_id = int(loc.rsplit("/", 1)[1])
    tags = _tags(conn, new_id)
    assert TAG not in tags and "관제소" in tags


# ── 태스크 5: 토글 ────────────────────────────────────────────────────

def test_t20_toggle_renders_on_the_issue_card_and_follows_the_marker(conn):
    """스위치는 이슈 상세 결정 카드에 산다. 결정 화면 열림 보기는 목록만이라(이슈 #2403 판단 1·39) 스위치가 없고, 표식은
    줄의 세션 낱말(「답하면 세션이 이어 뜬다」)로만 읽힌다 — 대화 결정 카드의 스위치는 판 2(판단 18)."""
    iid = tracker.create(conn, "토글", size="M")
    tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"])
    action = f'action="/issues/{iid}/wait-decision"'
    page = decisions.render_page("tok", {})
    card = issues.decision_card("tok", iid, "/issues")
    assert action not in page and "답은 다음 회차가 읽는다" in page
    assert action in card and "답하면 이어 발사" in card
    assert '<input type="hidden" name="on" value="1">' in card
    assert '<input type="hidden" name="back" value="detail">' in card
    assert tracker.add_issue_tag(conn, iid, TAG)
    page = decisions.render_page("tok", {})
    card = issues.decision_card("tok", iid, "/issues")
    assert action not in page and "답하면 세션이 이어 뜬다" in page
    # 스위치 상태 글(이슈 #1326 결정 23)
    assert action in card and 'aria-checked="true"' in card and '<span class="swst on">켜짐</span>' in card
    assert '<input type="hidden" name="on" value="0">' in card


def test_t20_no_toggle_outside_the_open_view_or_without_open_decisions(conn):
    iid = tracker.create(conn, "보기", size="M")
    did = tracker.add_decision(conn, iid, title="t", body="b",
                               options=["가", "나"])
    assert "wait-decision" not in decisions.render_page("tok", {"f": ["all"]})
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
    assert issues.decision_card("tok", iid, "/issues") == ""
    assert "wait-decision" not in decisions.render_page("tok", {})


# ── 태스크 6: 문구 ────────────────────────────────────────────────────

def test_t21_followup_block_tells_stopping_sessions_to_mark():
    """멈추는 세션은 표식을 달고 `blocked:` 줄로 끝낸다 — 갈래 셋이 같은 「## 멈출 때」 절을 싣는다(이슈 #1674 — 종전엔
    갈래마다 세 벌). 표식 명령이 거절할 때 할 일은 꼬리가 아니라 그 거절문이 말한다(아래 시험)."""
    import prompt_pieces   # 세션이 받는 꼴 — 기계 자리표시는 실행기가 채운다(이슈 #1153)
    branches = {
        "next_pan": issues.followup_block(7, 30, True, next_pan=8),
        "scope": issues.followup_block(7, 30, True, scope="- 안: x"),
        "default": issues.followup_block(7, 30, False),
    }
    branches = {k: prompt_pieces.fill_machine(v) for k, v in branches.items()}
    for name, text in branches.items():
        assert text.count("## 멈출 때") == 1, name
        assert "bin/issue-wait-decision 7`" in text, name
        assert "폴링하는 동안에는 달지 마라" in text, name
        # 이슈 #1426 — 주소는 관제소가 아는 값이라 채워서 싣는다(이슈 #1674)
        assert f"`blocked: 관제소 결정 답 대기 — {issues.OPS_SVC_BASE}/issues/7`" in text, name
        assert "<이슈 URL>" not in text, name
        assert "열린 결정이 없다" not in text, name     # 거절문 몫 — 꼬리에 두 번 적지 않는다
    assert "--no-launch" in branches["scope"]
    assert "--no-launch" in branches["default"]
    plan = issues.followup_block(7, 30, True, perm_mode="plan")
    assert "issue-wait-decision" not in plan


def test_t21_wait_decision_refusals_tell_the_session_to_go_on(conn):
    """꼬리에서 옮겨 온 지시(이슈 #1674) — 표식 명령의 두 거절문이 「멈추지 말고 답을 읽고 이어가라」를 말한다."""
    iid = tracker.create(conn, "결정 없음", size="S")
    code, msg, _ = decisions.handle_wait_decision(iid, {"on": ["1"]})
    assert code == 409 and f"issue-decisions {iid} " in msg and "이어가라" in msg
    # 답 읽기를 `--pending` 으로 시키지 않는다(이슈 #2006) — `--pending` 은 답한 결정을 숨겨 「답이 없다」로 읽힌다.
    assert "숨긴다" in msg


# ── 접면 리뷰 재리뷰 수리(#580 수리 2): N1·N3 ────────────────────────────
# `_merge_request` 헬퍼는 위 C1① 테스트 옆(_events 다음)에 있다.

def test_n1_landed_parent_merge_does_not_block_resume(conn, launches):
    """N1 수리 — 부모의 머지 요청이 이미 성사됐으면(대기 중 요청 없음)
    낡은 wait:merge 는 결정 재개를 막지 않는다."""
    parent = tracker.create(conn, "부모", size="M")
    _merge_request(conn, parent, "merged")
    iid, dids = _ready(conn, tags=f"{TAG},wait:merge", parent_id=parent)
    _answer(conn, dids[0])
    status, _line = _resume(conn, iid)
    assert status == "launched"
    assert not any("wait:merge 가 함께" in l for l in _logs(conn, iid))
    assert len(launches) == 1


def test_n1_pending_parent_merge_still_waits(conn, launches):
    """N1 양 상태 — 부모의 머지 요청이 아직 대기 중(`tracker.MERGE_OPEN_
    STATES`)이면 여전히 머지 재개를 기다린다."""
    parent = tracker.create(conn, "부모", size="M")
    _merge_request(conn, parent, "waiting")
    iid, dids = _ready(conn, tags=f"{TAG},wait:merge", parent_id=parent)
    _answer(conn, dids[0])
    assert _resume(conn, iid) == (
        "waiting", "[결정 재개 대기] wait:merge 가 함께 달려 있다 — "
                   "머지 재개가 발사한다")
    assert launches == []


def test_n1_parentless_merge_tag_does_not_block_resume(conn, launches):
    """N1 — 부모 없는 이슈의 wait:merge 는 깨울 이벤트가 영영 안 오는
    낡은 태그다 — 결정 재개를 막지 않는다."""
    iid, dids = _ready(conn, tags=f"{TAG},wait:merge")
    _answer(conn, dids[0])
    status, _line = _resume(conn, iid)
    assert status == "launched"
    assert len(launches) == 1


def test_decision_resume_waits_for_own_merge(conn, launches):
    """이슈 #1779 D2-3 ② — 부모가 없어도 자기 머지 대기(`issue-followup --wait-merge` 가 같은 이슈에 단
    `wait:merge` + `self_merge_wait` 사건)면 낡은 태그가 아니다. 결정 답이 머지 전에 세션을 띄우지 않는다."""
    iid, dids = _ready(conn, tags=f"{TAG},wait:merge")
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=iid, bg_id="aaaa1111", detail="1")
    _answer(conn, dids[0])
    assert _resume(conn, iid) == (
        "waiting", "[결정 재개 대기] wait:merge 가 함께 달려 있다 — "
                   "머지 재개가 발사한다")
    assert launches == []


def test_n3_release_tick_is_idempotent_when_marker_stays_batch_release(
        conn, launches):
    """N3 — 푸는 tick 의 재개가
    no-opts 로 발사하지 못하면 알리고 표식을 뗀다(이슈 #1047). 그 뒤 tick 이
    같은 재개를 다시 시도하지 않는다."""
    iid, dids = _ready(conn, launch=False)
    tracker.mark_decision_notified(conn, dids[0], at=_ago(PAST))
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    _answer(conn, dids[0])
    assert launches == [] and TAG in _tags(conn, iid)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 1)
    assert tracker.get(conn, iid)["state"] == "open"
    assert TAG not in _tags(conn, iid)            # no-opts 도 표식을 뗀다(#1047)
    assert launches == []
    n_events = _events(conn, iid, "decision_unblock")
    n_logs = len(_logs(conn, iid))
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert _events(conn, iid, "decision_unblock") == n_events
    assert len(_logs(conn, iid)) == n_logs
    assert launches == []


def test_n3_release_tick_is_idempotent_when_marker_stays_human_release(
        conn, launches):
    """N3 — 사람이 옛 기계 보류를 먼저 푼 갈래(수리 C)에서도 재개가 no-opts 로
    발사하지 못하면 표식을 떼고, 그 뒤 tick 이 다시 시도하지 않는다."""
    iid, dids = _ready(conn, launch=False, state="hold")
    tracker.add_event(conn, "decision_block", issue_id=iid, detail=f"{dids[0]}:x")
    _answer(conn, dids[0])
    assert launches == []
    assert tracker.update(conn, iid, state="open")   # 사람/CLI 가 먼저 푼다
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 1)
    assert TAG not in _tags(conn, iid)             # no-opts 도 표식을 뗀다(#1047)
    assert launches == []
    n_events = _events(conn, iid, "decision_unblock")
    n_logs = len(_logs(conn, iid))
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert _events(conn, iid, "decision_unblock") == n_events
    assert len(_logs(conn, iid)) == n_logs
    assert launches == []


# ── 최종 리뷰 I-1: 결정 재개 기록 행이 발사 프롬프트 로그 창을 메운다 ─────

def test_i1_logs_block_skips_decision_resume_rows(conn):
    """`[결정 재개` 로 시작하는 행은 창을 채우지 않는다 — 인계 본문
    (`[잔여 본문]`)이 밀려나면 안 된다(최종 리뷰 I-1)."""
    iid = tracker.create(conn, "로그 창", size="M")
    tracker.add_log(conn, iid, "[잔여 본문] 인계 본문 표식")
    resume_texts = (
        ["[결정 재개 대기] 남은 결정 4건 — 모두 답하면 발사한다"] * 4
        + ["[결정 재개 표식] 켰다 — 사람이 마지막 결정에 답하면 이 이슈 "
           "세션을 이어 발사한다"] * 3
        + ["[결정 재개] 마지막 결정에 사람이 답했다 — 세션 자동 발사"] * 3)
    assert len(resume_texts) == 10
    for text in resume_texts:
        tracker.add_log(conn, iid, text)
    block = issues._logs_block(iid)
    assert "인계 본문 표식" in block
    assert issues.DECISION_RESUME_LOG_PREFIX not in block
    assert "(외 10건 — 이슈 페이지 참조)" in block


def test_i1_resume_flow_keeps_continue_body_in_prompt_window(conn, launches):
    """리뷰 §I-1 흐름 재현 — `[잔여 본문]` 을 먼저 남기고 결정을 물은 뒤
    표식을 달고 사람이 답 경로로 차례로 답하면 마지막 답이 발사를 당긴다.

    k=5(controller 실측, 2026-09-15). 이 재현은 `_ready` 와 같이
    `tracker.add_decision` 으로 결정을 만들어 `[결정 필요]` 로그 행이 없다
    — 결정마다 남는 것은 `decisions.handle_answer` 의 `[결정]` 행과
    `batch.resume_on_decision` 의 재개 로그(비마지막 `[결정 재개 대기]`,
    마지막 `[결정 재개]`) 뿐이다. BASE 로 잰 창(최근이 위, `entries[:10]`):
    k=4 는 표식 1행 + (2행×4) = 9행이 잔여 본문 위에 쌓여 위치 10 — 창
    안(초록). k=5 는 표식 1행 + (2행×5) = 11행이 쌓여 위치 12 — 창 밖
    (BASE 에서 이 테스트가 실패하는 지점). 리뷰(§I-1)가 어림한 "4건부터
    빠진다"는 세션이 CLI(`[결정 필요]` 로그 행 동반)로 결정을 묻는 실운영
    경로를 가정한 값이라 한 건 차이가 난다 — 이 테스트는 인계 본문 밀림
    자체를 재는 것이 목적이라 정확한 임계값 일치는 요구하지 않는다."""
    K = 5
    iid = tracker.create(conn, "재개 흐름", size="M")
    tracker.add_log(conn, iid, f"{issues.CONTINUE_BODY_TAG} 인계-본문-식별-i1")
    tracker.add_session(conn, iid, "i1x1", bg_id="aaaa1111", skip_perms=1,
                        notify=1)
    dids = [tracker.add_decision(conn, iid, title=f"결정 {k}", body="본문",
                                 options=["가", "나"]) for k in range(K)]
    code, _body, _loc = decisions.handle_wait_decision(iid, {"on": ["1"]})
    assert code == 200
    for did in dids:
        code, _body, _loc = decisions.handle_answer(did, {"opt": ["1"]})
        assert code == 200
    assert [c["iid"] for c in launches] == [iid]
    assert "인계-본문-식별-i1" in issues._logs_block(iid)


def test_i1_logs_block_without_resume_rows_unchanged(conn):
    """`[결정 재개` 행이 없으면 BASE 와 수리 뒤 창 출력이 같다 — 기존
    소비자(`[결정]` 류 일반 로그)는 이 수리로 안 건드린다."""
    iid = tracker.create(conn, "일반 로그만", size="M")
    for i in range(12):
        tracker.add_log(conn, iid, f"[결정] 결정 {i} → 1) 가")
    block = issues._logs_block(iid)
    shown = [ln for ln in block.splitlines() if ln.startswith("- ")]
    assert len(shown) == issues.PROMPT_LOG_MAX
    assert "(외 2건 — 이슈 페이지 참조)" in block


# ── 보관 축(이슈 #712, 머지 전 리뷰 C1) ────────────────────────────────

def _archive(conn, iid, days=30):
    import datetime as _d
    until = (_d.date.today() + _d.timedelta(days=days)).isoformat()
    assert tracker.archive(conn, iid, until)
    return until


def test_archived_issue_does_not_resume_on_decision(conn, launches):
    """보관 중이면 결정에 답해도 세션이 안 뜬다.

    이 경로는 `_auto_launch` 를 부르는 자리 중 하나이고(자리 목록은
    `tracker.launch_queue` 주석), 보관을 안 보면 사람이 「다음 달
    까지 안 본다」고 치운 이슈가 결정 하나 답하는 순간 돈다. 보관 건의 열린
    결정은 결정 대기 큐에 그대로 서므로 답할 기회가 실제로 있다."""
    iid, dids = _ready(conn)
    until = _archive(conn, iid)
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert status == "skipped"
    assert launches == []
    assert until in line and "보관" in line
    assert "관제소에서 발사해라" not in line   # 실제로는 큐가 집는다(재리뷰 실측)


def test_archived_resume_keeps_the_marker_so_it_can_run_later(conn, launches):
    """표식을 떼면 안 된다 — 이 시점엔 열린 결정이 0건이라 **다시 발화할
    이벤트가 없다**. 떼면 기한이 차 돌아와도 아무도 안 쏜다."""
    iid, dids = _ready(conn)
    _archive(conn, iid)
    _answer(conn, dids[0])
    _resume(conn, iid)
    assert TAG in _tags(conn, iid)


def test_i20412_archived_issue_pushes_the_answer_to_its_live_session(conn, launches, sent, posts):
    """보관 중이어도 산 세션이 있으면 사람 답을 그 세션에 넣는다(이슈 #20412, 실측 #1763) — 「사람 답은
    표식과 상관없이 산 세션에 넣는다」(#2098) 계약. 넣었으면 표식을 떼고 새 세션은 띄우지 않는다."""
    iid, dids = _ready(conn)
    _archive(conn, iid)
    _commit_row(conn, iid)
    sock = _live()
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert status == "delivered" and launches == []
    assert [s for s, _t in posts] == [sock]
    assert line.startswith(f"[결정 재개] 답을 산 세션 {SID[:8]}(쉬는 중)에 전달했다")
    assert "보관 중이라 새 세션은 띄우지 않는다" in line
    assert TAG not in _tags(conn, iid)


def test_i20412_archived_issue_without_live_session_keeps_the_old_line(conn, launches, posts):
    """양 상태 — 산 세션이 없으면 종전 「보관 중」 줄 그대로, 표식도 그대로다."""
    iid, dids = _ready(conn)
    until = _archive(conn, iid)
    _answer(conn, dids[0])
    status, line = _resume(conn, iid)
    assert status == "skipped" and launches == [] and posts == []
    assert line.startswith(f"[결정 재개 안 함] {until} 까지 보관 중이다 — 표식은 그대로 둔다")
    assert TAG in _tags(conn, iid)


def test_unarchived_issue_still_resumes(conn, launches):
    """음성 대조군 — 게이트를 넓게 잡아 정상 발사를 죽이지 않았는지."""
    iid, dids = _ready(conn)
    _answer(conn, dids[0])
    status, _line = _resume(conn, iid)
    assert status == "launched"
    assert [c["iid"] for c in launches] == [iid]


def test_returned_issue_resumes_again(conn, launches):
    """기한이 지나 돌아온 이슈는 종전대로 돈다 — 보관은 영구 차단이 아니다."""
    import datetime as _d
    iid, dids = _ready(conn)
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?",
                 ((_d.date.today() - _d.timedelta(days=1)).isoformat(), iid))
    conn.commit()
    _answer(conn, dids[0])
    status, _line = _resume(conn, iid)
    assert status == "launched"
    assert [c["iid"] for c in launches] == [iid]


# ── 대리기록 답과 표식(이슈 #883) ──────────────────────────────────────
# #863 — 세션이 사용자의 대화 답을 `issue-answer --via-session` 으로 옮겨 적어 마지막 열린
# 결정이 닫혔는데, 결정 재개가 (옳게) 세션을 안 띄우면서 표식도 안 떼어 이슈가 이미 닫힌 결정을
# 계속 기다린다고 말했다. 조정자가 `issue-wait-decision --off` 를 손으로 쳐야 했다.

VIA = "user-via-session"
VIA_LINE = "[결정 재개 안 함] 마지막 답이 세션 경로(user-via-session)로 들어왔다"
VIA_DROPPED = VIA_LINE + " — 대리기록한 세션이 답을 읽었다, 표식을 뗐다"


def test_i883_via_session_answer_to_the_last_decision_drops_the_marker(
        conn, launches, sent):
    """마지막 열린 결정이 대리기록 답으로 닫히면 표식을 뗀다. 발사는 여전히 안 하고(상태
    `skipped`) 알림도 없다. 떼는 것은 표식 하나뿐이다 — 다른 태그는 그대로다."""
    iid, dids = _ready(conn, tags=f"a,{TAG},b")
    _answer(conn, dids[0], by=VIA)
    assert _resume(conn, iid, by=VIA) == ("skipped", VIA_DROPPED)
    assert _tags(conn, iid) == ["a", "b"]
    assert launches == [] and sent == []
    assert _logs(conn, iid) == [VIA_DROPPED]


def test_i883_via_session_answer_keeps_the_marker_while_a_decision_is_open(
        conn, launches, sent):
    """열린 결정이 하나라도 남으면 표식은 그대로다 — 마지막이 닫히는 답에서야 뗀다. 남은
    결정이 있는 답은 `left` 갈래가 출처를 보기 전에 거른다(표식을 안 건드린다)."""
    iid, dids = _ready(conn, n_decisions=2)
    _answer(conn, dids[0], by=VIA)
    assert _resume(conn, iid, by=VIA) == ("waiting", "")
    assert TAG in _tags(conn, iid) and _logs(conn, iid) == []
    _answer(conn, dids[1], by=VIA)
    assert _resume(conn, iid, by=VIA) == ("skipped", VIA_DROPPED)
    assert TAG not in _tags(conn, iid)
    assert launches == [] and sent == []


def test_i883_human_answer_to_the_last_decision_still_relaunches(conn,
                                                                 launches):
    """양 상태 짝 — 위와 같은 판에서 마지막 답이 사람 답이면 종전대로 발사하고 표식은 발사
    직전 선점이 뗀다. 대리기록 판과 갈리는 것은 발사 하나뿐이다."""
    iid, dids = _ready(conn, tags=f"a,{TAG},b")
    _answer(conn, dids[0], by="user")
    assert _resume(conn, iid, by="user") == (
        "launched", "[결정 재개] 마지막 결정에 사람이 답했다 — 세션 자동 발사"
                    "(옵션 출처: 이 이슈 발사분)")
    assert [(c["iid"], c["why"]) for c in launches] == [(iid, "결정 답 재개")]
    assert _tags(conn, iid) == ["a", "b"]


@pytest.mark.parametrize("axis", ["wait:push", "wait:merge"])
def test_i883_other_wait_axis_still_decides_before_the_provenance(
        conn, launches, axis):
    """판정 순서는 그대로다(done → 남은 결정 → push·머지 대기 → 출처). 다른 대기 축이 함께
    달려 있으면 출처를 보기 전에 대기로 접어 표식을 안 뗀다 — 그 재개가 발사하며
    `_mark_doing` 이 뗀다."""
    parent = None
    if axis == "wait:merge":
        parent = tracker.create(conn, "부모", size="M")
        _merge_request(conn, parent, "waiting")
    iid, dids = _ready(conn, tags=f"{TAG},{axis}", parent_id=parent)
    _answer(conn, dids[0], by=VIA)
    status, line = _resume(conn, iid, by=VIA)
    assert status == "waiting"
    assert line.startswith(f"[결정 재개 대기] {axis} 가 함께 달려 있다")
    assert launches == [] and _tags(conn, iid) == [TAG, axis]


def test_i883_marker_taken_by_another_path_is_not_logged_as_dropped(
        conn, launches, monkeypatch):
    """선점 결과를 그대로 말한다 — 읽은 뒤 다른 경로가 먼저 표식을 떼었으면 우리가 뗐다고
    적지 않는다(`claim_issue_tag` 가 거짓이다). 이 판이 닿는 경합: 마지막 두 결정에 대리기록
    답이 겹치거나 `issue-wait-decision --off` 와 겹친다."""
    iid, dids = _ready(conn)
    _answer(conn, dids[0], by=VIA)
    snapshot = tracker.get(conn, iid)               # 표식이 아직 있을 때 읽은 판
    assert tracker.claim_issue_tag(conn, iid, TAG)  # 다른 경로가 먼저 뗀다
    real_get = tracker.get
    monkeypatch.setattr(tracker, "get", lambda c, i: dict(snapshot)
                        if i == iid else real_get(c, i))
    assert _resume(conn, iid, by=VIA) == ("skipped", VIA_LINE)
    assert launches == [] and TAG not in (real_get(conn, iid)["tags"] or "")


def test_i883_via_session_answer_on_an_archived_issue_drops_the_marker(
        conn, launches):
    """보관 이슈도 같다 — 출처 갈래가 보관 갈래보다 앞이다. 사람 답은 표식을 남겨 기한이 차면
    쏠 길을 열어 두지만(`test_archived_resume_keeps_the_marker_so_it_can_run_later`), 대리기록
    답은 읽은 세션이 이미 있어 나중에 쏠 것이 없다."""
    iid, dids = _ready(conn)
    _archive(conn, iid)
    _answer(conn, dids[0], by=VIA)
    assert _resume(conn, iid, by=VIA) == ("skipped", VIA_DROPPED)
    assert TAG not in _tags(conn, iid) and launches == []


def test_i883_via_session_answer_on_a_blocked_issue_drops_the_marker_at_the_answer(
        conn, launches):
    """막힌 이슈도 같다 — 표식은 답에서 떨어지고, 다음 tick 은 조용히 지나간다(발사도, 두 번째 「안 함」 로그도 없다)."""
    iid, dids = _ready(conn)
    tracker.mark_decision_notified(conn, dids[0], at=_ago(PAST))
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    decisions.handle_answer(dids[0], {"opt": ["1"], "via": ["session"]})
    assert TAG not in _tags(conn, iid) and launches == []
    assert _events(conn, iid, "decision_unblock") == 1
    assert [t for t in _logs(conn, iid) if t.startswith("[결정 재개")] == [
        VIA_DROPPED]
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert tracker.get(conn, iid)["state"] == "open" and launches == []
    assert [t for t in _logs(conn, iid) if t.startswith("[결정 재개")] == [
        VIA_DROPPED]


@pytest.mark.parametrize("source", ["answer", "hold-release"])
@pytest.mark.parametrize("by,said", [("", "출처 없음"), ("backfill", "backfill")],
                         ids=["no-source", "backfill"])
def test_i883_an_unsourced_or_backfilled_last_answer_keeps_the_marker(
        conn, launches, sent, by, said, source):
    """표식을 떼는 출처는 대리기록(`user-via-session`) 하나뿐이다. 출처가 없는 답(`answered_by` 가 빈 옛 행)과 옛 로그에서
    옮겨 온 답(`backfill`)은 사용자가 대화로 한 답이라는 보증이 없어 표식을 그대로 두고 발사도 안 한다 — 보류 해제 tick
    (`source="hold-release"`)이 이 출처를 `tracker.last_answer_source` 로 읽어 넘기는 길도 같다. 같은 「세션 경로」 머리를
    쓰는 다른 두 출처(`session-default`·`session-decided`)는 위 `test_i678_session_path_answers_stay_silent` 가 잰다."""
    iid, dids = _ready(conn, tags=f"a,{TAG},b")
    _answer(conn, dids[0], by=by)
    assert tracker.last_answer_source(conn, iid) == by
    assert _resume(conn, iid, by=by, source=source) == (
        "skipped", f"[결정 재개 안 함] 마지막 답이 세션 경로({said})로 들어왔다")
    assert _tags(conn, iid) == ["a", TAG, "b"] and launches == [] and sent == []


def _load_answer_cli():
    path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "bin", "issue-answer")
    loader = importlib.machinery.SourceFileLoader("issue_answer_cli_883", path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_i883_the_real_cli_path_reaches_the_resume_as_user_via_session(
        conn, launches, monkeypatch, capsys):
    """끝에서 끝 — `bin/issue-answer --via-session` → 콘솔 `POST /decisions/<id>/answer` →
    `decisions.handle_answer` → `batch.resume_on_decision` 이 실제로 `by="user-via-session"`·
    `source="answer"` 로 도착해 표식이 떨어진다. 위 함수 단위 테스트는 `by` 를 손으로 넘기므로
    이 사슬이 끊겨도(출처 이름이 바뀌거나 CLI 가 `via` 를 안 실어도) 초록이다."""
    import console
    from helpers import LiveConsole
    cli = _load_answer_cli()
    iid, dids = _ready(conn, tags=f"a,{TAG}")
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    calls = []
    real_resume = batch.resume_on_decision

    def _spy(c, i, **kw):
        calls.append((i, kw.get("by"), kw.get("source")))
        return real_resume(c, i, **kw)
    monkeypatch.setattr(batch, "resume_on_decision", _spy)
    with LiveConsole() as c:
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        cli.main(["issue-answer", f"{iid}.1", "1", "--via-session",
                  "권장대로 가자"])
    assert capsys.readouterr().out.startswith(f"answered {iid}.1")
    assert calls == [(iid, VIA, "answer")]
    assert tracker.get_decision(conn, dids[0])["answered_by"] == VIA
    assert _tags(conn, iid) == ["a"] and launches == []
    assert VIA_DROPPED in _logs(conn, iid)


def test_i1481_decision_answer_launches_no_launch_issue(conn, launches):
    """`--no-launch` 로 멈춘 판(표식 `hold:no-launch`)도 사람의 결정 답이 방아쇠면 지나간다(이슈 #1481)."""
    iid, dids = _ready(conn, tags=f"{TAG},{tracker.NO_LAUNCH_TAG}")
    _answer(conn, dids[0])
    status, _line = _resume(conn, iid)
    assert status == "launched"
    assert len(launches) == 1 and launches[0]["by"] == "answer"
