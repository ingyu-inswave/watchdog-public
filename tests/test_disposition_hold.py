"""#1963 판 2 Task 3 — 띄움 막기(설계 6.3).

「등록만」으로 만든 이슈(표식 `hold:no-launch`·`위임대기`)는 다음 위임 처분 요약 뒤에 풀릴 때까지 어느 자동 길로도
뜨지 않고, 세션 CLI(`issue-launch`)의 손 발사도 서버가 거절한다. 사람(web)이 손으로 띄우면 두 표식이 떨어지고
`[위임 되돌림]` 줄 하나가 남는다. 이슈 정리자는 그 이슈를 후보로 안 보고, 목록의 판정 칸은 그 행에 선다."""
import pytest

import disposition
import issues
import steward
import tracker
from helpers import new_issue

REVERT = "[위임 되돌림] 보류 중에 사람이 손으로 띄웠다"


@pytest.fixture(autouse=True)
def _clean_src():
    tracker.clear_src()
    yield
    tracker.clear_src()


@pytest.fixture
def held_issue(conn):
    """「등록만」이 만든 꼴 — 담당 비움, 두 표식."""
    return new_issue(conn, "위임으로 등록된 판", size="S", owner="",
                     tags=f"proj,{tracker.NO_LAUNCH_TAG},{disposition.HOLD_TAG}")


@pytest.fixture
def fake_run(monkeypatch):
    calls = []

    def run(prompt, seq, *a, **kw):
        calls.append(prompt)
        return (f"lbl-{seq}", 0, "backgrounded · 0a1b2c34 · x")
    monkeypatch.setattr(issues.dispatch, "run_claude", run)
    monkeypatch.setattr(issues.dispatch, "agents", lambda: [])
    return calls


def _tags(conn, iid):
    return [t for t in (tracker.get(conn, iid)["tags"] or "").split(",") if t]


def _reverts(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith(disposition.REVERT_HEAD)]


def test_revert_head_and_tag_constant():
    assert disposition.REVERT_HEAD == "[위임 되돌림]"
    assert disposition.HOLD_TAG == tracker.DISPOSE_HOLD_TAG == "위임대기"


def test_cli_manual_launch_of_held_issue_is_refused(conn, held_issue, fake_run):
    tracker.set_src("cli", "issue-launch", "abcd1234")
    code, body, loc = issues.handle_session_launch(held_issue, {"skip_perms": ["1"], "pf_force": ["1"]})
    assert code == 409 and loc == ""
    assert "위임 처분 요약" in body and "사람이 이슈 화면에서 띄우면 풀린다" in body
    row = tracker.get(conn, held_issue)
    assert row["state"] == "open" and fake_run == []
    assert {tracker.NO_LAUNCH_TAG, disposition.HOLD_TAG} <= set(_tags(conn, held_issue))
    assert _reverts(conn, held_issue) == []


def test_session_caller_through_console_post_is_refused(conn, held_issue, fake_run, monkeypatch):
    """세션이 `bin/console post` 로 부르면 출처는 web 이지만 호출자 표식이 세션이다 — 같은 거절."""
    monkeypatch.setattr(issues.auth, "session_caller", lambda: True)
    tracker.set_src("web", "POST /issues/1/session")
    code, _body, loc = issues.handle_session_launch(held_issue, {"pf_force": ["1"]})
    assert code == 409 and loc == "" and fake_run == []
    assert disposition.HOLD_TAG in _tags(conn, held_issue)


def test_cli_launch_of_plain_no_launch_issue_is_not_refused_here(conn, fake_run):
    """`위임대기` 가 없는 `hold:no-launch` 판(이슈 #1481)은 지금대로 손 발사 길을 탄다."""
    iid = new_issue(conn, "손으로 띄울 판", tags=tracker.NO_LAUNCH_TAG)
    tracker.set_src("cli", "issue-launch", "abcd1234")
    code, _body, loc = issues.handle_session_launch(iid, {"pf_force": ["1"]})
    assert loc and len(fake_run) == 1


def test_web_manual_launch_releases_and_logs_revert(conn, held_issue, fake_run):
    tracker.set_src("web", "POST /issues/1/session")
    code, _body, loc = issues.handle_session_launch(held_issue, {"token": ["t"], "pf_force": ["1"]})
    assert loc and len(fake_run) == 1
    assert _tags(conn, held_issue) == ["proj"]
    assert _reverts(conn, held_issue) == [REVERT]


def test_non_web_launch_drops_tag_without_revert_line(conn, held_issue, fake_run):
    """사람 손이 아닌 발사(결정 답 재개 등 배치 출처)는 표식만 떼고 되돌림으로 세지 않는다."""
    tracker.set_src("batch", "t")
    out = issues._auto_launch(conn, held_issue, {}, manual=True)
    assert out.startswith("launched")
    assert disposition.HOLD_TAG not in _tags(conn, held_issue)
    assert _reverts(conn, held_issue) == []


def test_steward_skips_held_issue(conn, held_issue):
    assert held_issue not in [r["id"] for r in steward._candidate_rows(conn)]
    assert not steward.is_candidate(conn, held_issue)


def test_steward_still_sees_plain_issue(conn):
    """대조 — 같은 꼴에서 `위임대기` 만 빼면 후보다(거름이 다른 조건에 걸려 헛도는지)."""
    iid = new_issue(conn, "보통 재고", size="S", owner="", tags="proj")
    assert iid in [r["id"] for r in steward._candidate_rows(conn)]


def test_held_issue_row_is_judgeable(conn, held_issue):
    row = conn.execute("SELECT * FROM issue_task WHERE id=?", (held_issue,)).fetchone()
    assert tracker.triage_chip(row, [], []) == ("untriaged", "위임 처분 요약 대기")
    html = issues.render_issues_page("tok", tag=disposition.HOLD_TAG)
    assert f'action="/issues/{held_issue}/verdict">' in html


def test_held_issue_with_owner_is_not_untriaged(conn):
    """담당이 정해진 위임대기 판은 판정 칸을 다시 세우지 않는다 — 1-2 갈래 그대로."""
    iid = new_issue(conn, "판정된 위임 판", owner="me",
                    tags=f"{tracker.NO_LAUNCH_TAG},{disposition.HOLD_TAG}")
    row = conn.execute("SELECT * FROM issue_task WHERE id=?", (iid,)).fetchone()
    assert tracker.triage_chip(row, [], []) == ("mine", "사람이 띄울 판")


def test_judge_claude_on_held_row_logs_revert(conn, held_issue, fake_run, monkeypatch):
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    tracker.set_src("web", "판정 칸")
    issues.handle_row_verdict(held_issue, {"verdict": ["claude"]})
    assert len(fake_run) == 1
    assert _tags(conn, held_issue) == ["proj"]
    assert _reverts(conn, held_issue) == [REVERT]


def test_judge_claude_without_room_still_releases_once(conn, held_issue, fake_run, monkeypatch):
    """자리가 없어 대기열에 남아도 사람의 판정이 되돌림이다 — 뒤의 배치 발사가 줄을 다시 쓰지 않는다."""
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 99)
    tracker.set_src("web", "판정 칸")
    issues.handle_row_verdict(held_issue, {"verdict": ["claude"]})
    assert fake_run == []
    assert _tags(conn, held_issue) == ["proj"]
    assert _reverts(conn, held_issue) == [REVERT]
    tracker.set_src("batch", "tick")
    assert issues._auto_launch(conn, held_issue, None).startswith("launched")
    assert _reverts(conn, held_issue) == [REVERT]


def test_auto_launch_refuses_held_issue(conn, held_issue, fake_run):
    assert issues._auto_launch(conn, held_issue, {}).startswith("launch-skipped")
    assert fake_run == []


# ── 리뷰 반영 I1 — 세션 손 띄움 구멍(판정 칸·issue set·issue-followup) ──────────────


def _session_hand(kind, monkeypatch):
    """세션 손 두 갈래 — CLI 출처(`issue-*`), 또는 web 출처에 세션 호출 표식(`bin/console post`)."""
    if kind == "cli":
        tracker.set_src("cli", "issue-x", "abcd1234")
    else:
        monkeypatch.setattr(issues.auth, "session_caller", lambda: True)
        tracker.set_src("web", "POST /issues/1/verdict")


@pytest.mark.parametrize("hand", ["cli", "console-post"])
def test_session_caller_verdict_on_held_issue_is_refused(conn, held_issue, fake_run, monkeypatch, hand):
    """판정 칸 「클로드」는 사람 손의 되돌림이다 — 세션이 같은 라우트를 부르면 아무것도 쓰기 전에 409 다."""
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    _session_hand(hand, monkeypatch)
    code, body, _loc = issues.handle_row_verdict(held_issue, {"verdict": ["claude"]})
    assert code == 409 and "위임 처분 요약" in body
    row = tracker.get(conn, held_issue)
    assert row["owner"] == "" and row["state"] == "open" and fake_run == []
    assert {tracker.NO_LAUNCH_TAG, disposition.HOLD_TAG} <= set(_tags(conn, held_issue))
    assert _reverts(conn, held_issue) == []


@pytest.mark.parametrize("hand", ["cli", "console-post"])
def test_non_person_set_cannot_drop_hold_tag(conn, held_issue, monkeypatch, hand):
    """`issue set --tags` 로 `위임대기` 를 떼면 띄움 막기를 비껴간다 — 사람(web·세션 호출 아님)이 아니면 409·무변경."""
    _session_hand(hand, monkeypatch)
    before = tracker.get(conn, held_issue)
    code, text = issues.handle_api_update(held_issue, {"tags": ["proj"], "prio": ["P1"]})
    assert code == 409 and disposition.HOLD_TAG in text
    after = tracker.get(conn, held_issue)
    assert after["tags"] == before["tags"] and after["prio"] == before["prio"]


def test_non_person_set_keeping_hold_tag_still_works(conn, held_issue):
    """`위임대기` 를 남기는 갱신·`hold:no-launch` 만 단 판의 태그 갱신은 지금대로다."""
    tracker.set_src("cli", "issue-set", "abcd1234")
    code, _ = issues.handle_api_update(held_issue, {"tags": [f"proj,x,{disposition.HOLD_TAG}"]})
    assert code == 200 and disposition.HOLD_TAG in _tags(conn, held_issue)
    plain = new_issue(conn, "띄우지 말라는 판", tags=f"proj,{tracker.NO_LAUNCH_TAG}")
    code, _ = issues.handle_api_update(plain, {"tags": ["proj"]})
    assert code == 200 and _tags(conn, plain) == ["proj"]


def test_person_set_can_drop_hold_tag(conn, held_issue):
    tracker.set_src("web", "POST /api/issues/1")
    code, _ = issues.handle_api_update(held_issue, {"tags": ["proj"]})
    assert code == 200 and _tags(conn, held_issue) == ["proj"]


@pytest.mark.parametrize("scoped", [False, True])
def test_session_followup_on_held_issue_is_refused(conn, held_issue, fake_run, scoped):
    """`issue-followup <위임대기 이슈>` — 합격선이 있으면 그 이슈의 다음 회차를, 없으면 `위임대기` 를 물려받은 자식을
    곧바로 띄웠다. 세션 손이면 아무것도 만들기 전에 409 다."""
    if scoped:
        tracker.update(conn, held_issue, body=issues.apply_scope("", "- 한 줄"))
    tracker.set_src("cli", "issue-followup", "abcd1234")
    n_before = conn.execute("SELECT COUNT(*) FROM issue_task").fetchone()[0]
    logs_before = len(tracker.logs(conn, held_issue))
    code, text = issues.handle_handoff_api(held_issue, "잔여", "상세", bg="abcd1234")
    assert code == 409 and "위임 처분 요약" in text
    assert conn.execute("SELECT COUNT(*) FROM issue_task").fetchone()[0] == n_before
    assert len(tracker.logs(conn, held_issue)) == logs_before and fake_run == []
    assert {tracker.NO_LAUNCH_TAG, disposition.HOLD_TAG} <= set(_tags(conn, held_issue))


def test_child_tag_chain_drops_hold_tag():
    """자식(분할·발사·이어달리기)은 위임대기를 물려받지 않는다 — 요약 없이 보류만 남는 꼴을 막는다."""
    kept = issues._strip_wait(f"proj,{tracker.NO_LAUNCH_TAG},{disposition.HOLD_TAG}").split(",")
    assert disposition.HOLD_TAG not in kept and "proj" in kept
