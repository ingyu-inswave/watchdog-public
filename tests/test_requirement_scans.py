"""요건 줄 6단계(이슈 #1556) — 열린 이슈를 일감으로 훑는 곳에서 요건을 뺀다.

요건(`issue.is_req=1`)은 사용자가 전달했다고 판단할 때까지 열려 있는 것이 정상이다. 그래서 ① 오래 열렸다고 경고하지
않고 ② 판정·분류·재고 큐에 넣지 않고 ③ 일감처럼 자동 발사·추천하지 않는다. 목록·검색·단순 개수는 그대로 보인다.
요건에 달린 이슈(`req_id`)는 보통 이슈라 어느 쪽도 영향이 없다 — 각 시험이 달린 이슈는 그대로 나오는지도 잰다."""
import datetime as dt

import pytest

import console  # noqa: F401 — 콘솔 import 가 플러그인 디렉터리(google)를 sys.path 에 얹는다
import batch
import briefing
import delegate_model
import hold_review
import issue_triage
import issues
import now_model
import plan
import requirement
import steward
import tracker
from helpers import new_issue

OLD = "2025-01-01T00:00:00"


@pytest.fixture(autouse=True)
def _clean_src():
    tracker.clear_src()
    yield
    tracker.clear_src()


@pytest.fixture
def pair(conn):
    """같은 모양의 요건 하나와 거기 달린 이슈 하나 — (요건 id, 달린 이슈 id)."""
    req = new_issue(conn, "요건 하나", is_req=1, size="M")
    att = new_issue(conn, "달린 이슈", size="M")
    requirement.attach(conn, att, req)      # 부모 없이 단다 — 열린 부모가 있으면 「지금」 모집단에서 빠진다
    assert tracker.get(conn, att)["req_id"] == req
    return req, att


def _age(conn, *ids, at=OLD):
    for i in ids:
        conn.execute("UPDATE issue SET updated=?, created=? WHERE id=?", (at, at, i))
    conn.commit()


def _ids(rows):
    return [r["id"] for r in rows]


# ── 정체 경고 ───────────────────────────────────────────────────────────

def test_requirement_not_stale(conn, pair):
    req, att = pair
    _age(conn, req, att)
    assert tracker.is_stale(tracker.get(conn, att), day="2026-11-08") is True
    assert tracker.is_stale(tracker.get(conn, req), day="2026-11-08") is False


def test_requirement_not_in_briefing_stale(conn, pair):
    req, att = pair
    _age(conn, req, att)
    got = _ids(briefing._issues_stale_rows(conn, dt.date(2026, 11, 8)))
    assert att in got and req not in got


def test_requirement_not_in_scan_page(conn, pair):
    """진단 탭은 병합·정체 일괄 처리 버튼을 단 「지금 결정하라」 자리다."""
    req, att = pair
    _age(conn, req, att)
    html = plan.render_scan(conn, "tok")
    assert "달린 이슈" in html
    assert "요건 하나" not in html


# ── 판정·분류·재고 큐 ───────────────────────────────────────────────────

def test_requirement_not_in_triage(conn, pair):
    req, att = pair
    got = _ids(issue_triage.candidates(conn))
    assert att in got and req not in got


def test_requirement_not_in_briefing_untriaged(conn, pair):
    req, att = pair
    got = _ids(briefing._untriaged_new_rows(conn, "1970-01-01T00:00:00", "2999-01-01T00:00:00"))
    assert att in got and req not in got


def test_requirement_not_in_looks_done(conn, pair):
    """「이미 끝난 정황」은 닫을 후보를 사람에게 내미는 판정 자리다."""
    req, att = pair
    _age(conn, req, att)
    out = briefing._looks_done(conn, "2026-11-08T00:00:00")
    assert att in _ids(out["no_trace"]) and req not in _ids(out["no_trace"])


def test_requirement_not_in_steward(conn, pair):
    req, att = pair
    got = _ids(steward.candidates(conn))
    assert att in got and req not in got


def test_requirement_not_in_hold_review(conn):
    req = new_issue(conn, "보류 요건", is_req=1, size="M", state="hold")
    att = new_issue(conn, "보류 이슈", size="M", state="hold")
    _age(conn, req, att)
    got = [row["id"] for row, _days, _at in hold_review.candidates(conn)]
    assert att in got and req not in got


# ── 지금 화면 ───────────────────────────────────────────────────────────

def test_requirement_not_in_now(conn, pair):
    req, att = pair
    got = _ids(delegate_model.population(conn))
    assert att in got and req not in got


def test_requirement_not_a_next_pan(conn):
    """「끝나면 →」 사슬과 닫기의 다음 판 이어발사가 같은 자리에서 요건을 건너뛴다."""
    head = new_issue(conn, "앞 판", size="S")
    req = new_issue(conn, "자식 요건", is_req=1, size="S", parent_id=head)
    assert issues._next_open_pan(conn, head) is None
    assert now_model.next_pans(conn, head) == []
    nxt = new_issue(conn, "자식 일반", size="S", parent_id=head)
    assert issues._next_open_pan(conn, head)["id"] == nxt
    assert [p["id"] for p in now_model.next_pans(conn, head)] == [nxt]


# ── 자동 발사·재개 ──────────────────────────────────────────────────────

def test_requirement_not_in_launch_queues(conn):
    req = new_issue(conn, "위임 요건", is_req=1, size="M", owner="claude")
    att = new_issue(conn, "위임 이슈", size="M", owner="claude")
    assert att in _ids(tracker.claude_queue(conn)) and req not in _ids(tracker.claude_queue(conn))
    assert att in _ids(tracker.launch_queue(conn)) and req not in _ids(tracker.launch_queue(conn))


def test_requirement_not_in_wait_waiters(conn):
    """wait: 태그로 이벤트를 기다리는 길은 깨우는 순간 세션을 띄운다 — 요건은 깨우지 않되, push·merge 축은 보류
    목록(`batch.REQ_HOLD_WHY`)에 남겨 로그에 보이게 한다(조용히 빼지 않는다, 최종 리뷰 I-2)."""
    spawn = {issues.SPAWN_TAG, tracker.WAIT_SLOT_TAG}
    tags_push = batch.WAIT_PUSH_TAG
    r_push = new_issue(conn, "push 요건", is_req=1, size="S", tags=tags_push)
    a_push = new_issue(conn, "push 이슈", size="S", tags=tags_push)
    ready, held = batch.push_waiters(conn)
    assert a_push in _ids(ready) and r_push not in _ids(ready) and a_push not in _ids(held)
    assert [h["hold_why"] for h in held if h["id"] == r_push] == [batch.REQ_HOLD_WHY]

    head = new_issue(conn, "앞 판", size="S")
    r_merge = new_issue(conn, "merge 요건", is_req=1, size="S", parent_id=head, tags=batch.WAIT_MERGE_TAG)
    a_merge = new_issue(conn, "merge 이슈", size="S", parent_id=head, tags=batch.WAIT_MERGE_TAG)
    ready, held = batch.merge_waiters(conn, head)
    assert a_merge in _ids(ready) and r_merge not in _ids(ready) and a_merge not in _ids(held)
    assert [h["hold_why"] for h in held if h["id"] == r_merge] == [batch.REQ_HOLD_WHY]

    tags_slot = ",".join(sorted(spawn))
    r_slot = new_issue(conn, "slot 요건", is_req=1, size="S", tags=tags_slot)
    a_slot = new_issue(conn, "slot 이슈", size="S", tags=tags_slot)
    got = _ids(batch.slot_waiters(conn))
    assert a_slot in got and r_slot not in got


def test_promoted_waiter_is_held_not_dropped(conn):
    """일하던 이슈를 요건으로 올리면 남은 `wait:push`·`wait:merge` 가 깨우는 목록에서 보류 목록으로 옮겨 간다 —
    태그가 남은 채 어느 목록에도 없으면 재개 의사가 기록 없이 사라진다(최종 리뷰 I-2)."""
    head = new_issue(conn, "앞 판", size="S")
    i = new_issue(conn, "일하던 이슈", size="M", parent_id=head,
                  tags=f"{batch.WAIT_PUSH_TAG},{batch.WAIT_MERGE_TAG}")
    new_issue(conn, "후속", size="S", parent_id=i)
    assert i in _ids(batch.push_waiters(conn)[0]) and i in _ids(batch.merge_waiters(conn, head)[0])
    requirement.promote(conn, i)
    for ready, held in (batch.push_waiters(conn), batch.merge_waiters(conn, head)):
        assert i not in _ids(ready)
        assert [h["hold_why"] for h in held if h["id"] == i] == [batch.REQ_HOLD_WHY]
    assert batch.WAIT_PUSH_TAG in tracker.get(conn, i)["tags"].split(",")


def _merged(conn, iid, state="merged", sha="266b4aa969"):
    """머지 큐 행 하나를 그 상태로 바로 박는다 — 워커를 돌리지 않고 「자기 머지 기록」만 세운다."""
    now = tracker._now()
    conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated)"
                 " VALUES(?,?,?,?,?,?,?,?,?)",
                 (iid, "edge", f"i{iid}-x", "develop", "게이트 초록", state,
                  f"{sha} 머지" if state == "merged" else "게이트 종료코드 1", now, now))
    conn.commit()


def test_requirement_with_own_merge_wakes(conn):
    """요건 이슈 자신이 판을 머지했으면 일감이다(이슈 #2225) — #2183·#2125 는 운영 확인 회차를 `wait:push` 로
    걸었는데 요건이라 push 마다 보류 줄만 쌓였다. 머지 기록이 있으면 push·merge 두 축 모두 깨우는 목록에 든다."""
    r_push = new_issue(conn, "판을 머지한 요건", is_req=1, size="M", tags=batch.WAIT_PUSH_TAG)
    _merged(conn, r_push)
    ready, held = batch.push_waiters(conn)
    assert r_push in _ids(ready) and r_push not in _ids(held)

    head = new_issue(conn, "앞 판", size="S")
    r_merge = new_issue(conn, "판을 머지한 요건", is_req=1, size="M", parent_id=head, tags=batch.WAIT_MERGE_TAG)
    _merged(conn, r_merge, sha="9a816bd57f")
    ready, held = batch.merge_waiters(conn, head)
    assert r_merge in _ids(ready) and r_merge not in _ids(held)


def test_requirement_with_only_failed_merge_still_held(conn):
    """머지 기록은 착지한 것만 센다 — 게이트에서 진 요청(`failed`)만 있는 요건은 일을 끝낸 적이 없으니 종전대로 보류다."""
    r = new_issue(conn, "게이트만 진 요건", is_req=1, size="M", tags=batch.WAIT_PUSH_TAG)
    _merged(conn, r, state="failed")
    ready, held = batch.push_waiters(conn)
    assert r not in _ids(ready)
    assert [h["hold_why"] for h in held if h["id"] == r] == [batch.REQ_HOLD_WHY]


def test_requirement_with_own_merge_keeps_other_holds(conn):
    """자기 머지 기록은 「요건이라」 보류만 푼다 — hold 판·띄우지 말라고 넘긴 판은 보통 이슈처럼 그대로 보류다."""
    held_state = new_issue(conn, "hold 요건", is_req=1, size="M", tags=batch.WAIT_PUSH_TAG)
    no_launch = new_issue(conn, "띄움 막은 요건", is_req=1, size="M",
                          tags=f"{batch.WAIT_PUSH_TAG},{tracker.NO_LAUNCH_TAG}")
    for i in (held_state, no_launch):
        _merged(conn, i)
    conn.execute("UPDATE issue SET state='hold' WHERE id=?", (held_state,))
    conn.commit()
    ready, held = batch.push_waiters(conn)
    why = {h["id"]: h["hold_why"] for h in held}
    assert held_state not in _ids(ready) and why[held_state] == "hold 판이라"
    assert no_launch not in _ids(ready) and why[no_launch] == "띄우지 말라고 넘긴 판이라"


def test_resume_on_push_logs_new_hold_reason(conn, monkeypatch):
    """보류 줄은 풀리는 조건을 말한다 — 「요건이라」만 적으면 무엇이 풀어 주는지 안 보인다(이슈 #2225)."""
    r = new_issue(conn, "머지 없는 요건", is_req=1, size="M", tags=batch.WAIT_PUSH_TAG)
    monkeypatch.setattr(batch, "_push_prev", lambda c, repo: ("a" * 40, True))
    monkeypatch.setattr(tracker, "repo_push_set", lambda *a, **k: None)
    monkeypatch.setattr(batch.repos, "repo_key_for", lambda c, i: "edge")
    batch.resume_on_push(repo="edge", tip="b" * 40)
    logs = [t for (t,) in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (r,))]
    assert any(t.startswith("[push 재개 보류]") and "요건이고 자기 머지 기록이 없어 깨우지 않는다" in t
               for t in logs), logs


def test_promote_log_says_requirement_leaves_queues(conn):
    i = new_issue(conn, "올릴 이슈", size="M")
    requirement.promote(conn, i)
    last = conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id DESC LIMIT 1", (i,)).fetchone()[0]
    assert last.startswith("[요건] 요건으로 올림") and last.endswith("발사 큐·일정 예측에서 빠진다")


def test_requirement_not_in_owner_propose(conn):
    """「클로드 위임 제안 받기」는 미정 목록 전체를 once 세션에 싣는다 — 요건뿐이면 보낼 것이 없다."""
    new_issue(conn, "미정 요건", is_req=1, size="M")
    code, html, _ = issues.handle_owner_propose_launch({})
    assert code == 200 and "제안할 이슈가 없다" in html


def test_requirement_row_has_no_verdict_form_or_idle_pill(conn, pair):
    """`/issues` 와 `/` 의 행은 owner='' 면 「미판정」 칩과 판정 칸(「안 함」 미리 찍힘), 「N일 멈춤」 알약을 단다 —
    요건은 어느 것도 달지 않는다. 달린 이슈는 종전 그대로다."""
    req, att = pair
    _age(conn, req, att)
    conn.execute("DELETE FROM issue_log")       # 멈춤 일수는 마지막 로그 기준 — 달 때 남은 로그를 치운다
    conn.commit()
    rows = [tracker.get(conn, req), tracker.get(conn, att)]
    idle = tracker.idle_days_map(conn, [req, att])
    assert idle[req] >= tracker.IDLE_DROP_DAYS
    html = issues.issue_rows(rows, "tok", "/issues", idle=idle)

    def row(iid):
        i = html.index(f'data-key="issue-{iid}"')
        j = html.find('data-key="issue-', i + 1)
        return html[i:j if j > 0 else len(html)]

    r, a = row(req), row(att)
    assert f"/issues/{req}/verdict" not in r and "일 멈춤" not in r and "미판정" not in r
    assert "열림" in r and "요건 하나" in r
    assert f"/issues/{att}/verdict" in a and "일 멈춤" in a and "미판정" in a


def test_requirement_not_in_plan_forecast(conn, pair):
    """일정 예측 큐·미지정 절 모두 — 요건의 일은 달린 이슈에 있어 세면 용량을 두 번 쓴다."""
    req, att = pair
    off_req = new_issue(conn, "일정제외 요건", is_req=1, size="M")
    off_att = new_issue(conn, "일정제외 이슈", size="M")
    conn.execute("UPDATE issue SET sched='off' WHERE id IN (?,?)", (off_req, off_att))
    conn.commit()
    _done, queue, off = tracker.plan_rows(conn, "1970-01-01T00:00:00")
    assert att in _ids(queue) and req not in _ids(queue)
    assert off_att in _ids(off) and off_req not in _ids(off)


# ── 빼지 않는 곳 ────────────────────────────────────────────────────────

def test_requirement_still_in_lists_and_counts(conn, pair):
    req, att = pair
    assert {req, att} <= set(_ids(tracker.list_issues(conn, state="open")))
    assert req in _ids(tracker.list_issues(conn, q="요건 하나"))
    assert tracker.backlog_count(conn) == 2


def test_requirement_not_auto_closed(conn, pair):
    """달린 이슈가 다 닫혀도 요건은 저절로 닫히지 않는다 — 닫는 것은 사용자가 전달을 판단한 때다."""
    req, att = pair
    assert tracker.update(conn, att, state="done", end_kind="완료")
    assert tracker.get(conn, att)["state"] == "done"
    assert tracker.get(conn, req)["state"] == "open"
    assert tracker.get(conn, req)["end_kind"] in ("", None)
