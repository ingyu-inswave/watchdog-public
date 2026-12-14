"""이슈 #2360 — `merge-request --wait` 로 기다리는 이슈는 기다린 그 머지 요청에만 깬다.

12-04 #2294 실측: 큐 2106(#2357, 저장소 watchdog)을 기다리던 세션이 #2350 의 다른 저장소 머지(큐 2107)에 깼다.
머지 재개가 이슈 번호(선행)만 봤고, 선행은 `--wait` 를 걸 때마다 쌓인다. 깨우며 `wait:merge` 를 떼어 진짜 대기도 풀렸다.

고친 뒤: `--wait` 가 기다린 요청 번호를 사건 `conflict_merge_wait` 로 남기고, 그 요청이 열려 있는 동안 다른 착지는 태그를
둔 채 지나친다. 양 상태로 잰다 — 거르는 쪽(다른 이슈·다른 저장소·같은 이슈 다른 브랜치·번호 모르는 남의 착지)과 깨우는
쪽(그 요청·재등록·이미 끝난 요청·사건 없는 옛 대기). 발사·알림은 대역이다."""
import pytest

import batch
import issues
import merge_predict
import merge_queue
import merge_worker
import notify
import now_model
import sessguard
import tracker

SHA = "b3e301c1234567"


@pytest.fixture
def notes(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append(kind) or True)
    return sent


@pytest.fixture
def launches(monkeypatch, notes):
    seen = []
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda conn, iid, last, **k: seen.append(iid) or "launched · zzzz9999 (머지 재개)")
    return seen


def _req(conn, iid, branch, repo="edge", state="approved"):
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo=repo)
    tracker.merge_req_mark(conn, rid, state, "")
    return rid


def _wait(conn, monkeypatch, me, rival, rid, branch):
    """진짜 `--wait` 길 — 충돌 예측 결과만 대역이다."""
    pred = {"status": "queue_conflict", "files": ["f"], "skipped": [], "stacked": 1, "elapsed": 0.1, "note": "",
            "rivals": [{"rid": rid, "issue_id": rival, "branch": branch, "files": ["f"]}]}
    monkeypatch.setattr(merge_predict, "for_request", lambda *a, **k: ("headsha", pred))
    monkeypatch.setattr(merge_predict, "branch_state", lambda *a, **k: ("present", "headsha"))
    code, text = merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")
    assert code == 200 and text.startswith("대기 걸었다"), text


@pytest.fixture
def scene(conn, monkeypatch, launches):
    """#2294 꼴 — 앞서 `old` 를 기다렸다 깬 이슈가 지금은 `rival` 의 요청을 기다린다. `old` 선행은 깰 때 지워지고(이슈
    #20271) `rival` 만 확정 선행으로 남는다 — 고치기 전에는 둘 다 남아 `old` 의 아무 착지에나 깼다."""
    old, rival, me = (tracker.create(conn, t, size="M") for t in ("앞서 기다린 이슈", "지금 기다리는 이슈", "대기자"))
    first = _req(conn, old, "old-a")
    _wait(conn, monkeypatch, me, old, first, "old-a")
    tracker.merge_req_mark(conn, first, "merged", "")
    batch.resume_on_merge(old, SHA, branch="old-a", conn=conn, rid=first)
    assert launches == [me]
    launches.clear()
    conn.execute("UPDATE issue SET state='done' WHERE id IN (?,?)", (old, rival))   # 세션은 등록 직후 닫는다
    conn.commit()
    rid = _req(conn, rival, "rival-a")
    _wait(conn, monkeypatch, me, rival, rid, "rival-a")
    return {"old": old, "rival": rival, "me": me, "rid": rid}


def _waiting(conn, iid):
    return batch.WAIT_MERGE_TAG in (tracker.get(conn, iid)["tags"] or "").split(",")


def _texts(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _land(conn, iid, rid, branch):
    tracker.merge_req_mark(conn, rid, "merged", "")
    return batch.resume_on_merge(iid, SHA, branch=branch, conn=conn, rid=rid)


def test_wait_records_the_awaited_request(conn, scene):
    last = conn.execute("SELECT kind, detail FROM session_event WHERE issue_id=? ORDER BY id DESC LIMIT 1",
                        (scene["me"],)).fetchone()
    assert (last["kind"], last["detail"]) == ("conflict_merge_wait", str(scene["rid"]))
    assert issues.awaited_open_request(conn, scene["me"])["id"] == scene["rid"]


@pytest.mark.parametrize("who,repo", [("old", "claude"), ("old", "edge"), ("rival", "claude"), ("rival", "edge")])
def test_other_landing_keeps_the_wait_then_the_awaited_one_wakes(conn, scene, launches, notes, who, repo):
    """#2294 재현과 그 뒤 — 다른 착지는 태그를 두고 지나치고, 기다린 요청이 착지하면 깨운다."""
    me = scene["me"]
    notes.clear()
    other = _req(conn, scene[who], "other-b", repo=repo)
    r = _land(conn, scene[who], other, "other-b")
    assert launches == [] and _waiting(conn, me)
    assert tuple(r) == (0, ""), "깨울 일이 없었던 것이라 요약·알림이 없다"
    assert notes == []
    mine = [t for t in _texts(conn, me) if t.startswith("[머지 대기 유지]")]
    if who == "old":
        # 이슈 #20271 — 앞 대기가 건 `old` 선행은 깰 때 지워져 `old` 착지의 후보가 아니다(유지 줄도 없다)
        assert mine == [] and scene["old"] not in [d["id"] for d in tracker.deps_of(conn, me)]
    else:
        assert len(mine) == 1
        assert f"#{scene[who]} other-b 머지 완료({SHA[:7]})" in mine[0]
        assert f"큐 {scene['rid']}(#{scene['rival']} rival-a)" in mine[0]

    r = _land(conn, scene["rival"], scene["rid"], "rival-a")
    assert launches == [me] and r[0] == 1 and not _waiting(conn, me)


def test_merged_issue_log_has_no_failure_line(conn, scene, launches):
    """워커 줄 — 다른 요청을 기다리는 대기자만 있으면 머지된 이슈에 `[머지 재개 실패]` 를 남기지 않는다."""
    other = _req(conn, scene["old"], "other-b", state="merged")
    before = _texts(conn, scene["old"])
    merge_worker._resume_waiters(conn, tracker.merge_req(conn, other), SHA)
    assert launches == []
    assert _texts(conn, scene["old"]) == before


@pytest.mark.parametrize("state", ["failed", "canceled", "merged"])
def test_finished_awaited_request_no_longer_filters(conn, scene, launches, state):
    """기다린 요청이 끝났으면 거르지 않는다 — 실패 뒤 재등록(새 번호)이나 앞 착지에서 못 깨운 대기자가 영영 서지 않게."""
    tracker.merge_req_mark(conn, scene["rid"], state, "")
    again = _req(conn, scene["rival"], "rival-fixed")
    _land(conn, scene["rival"], again, "rival-fixed")
    assert launches == [scene["me"]]


@pytest.mark.parametrize("who,woken", [("old", False), ("rival", True)])
def test_landing_without_request_number_is_judged_by_issue(conn, scene, launches, who, woken):
    """번호를 모르는 착지(팀 받기가 전하는 남의 PC 머지)는 기다린 요청의 이슈인지로 가른다."""
    batch.resume_on_merge(scene[who], SHA, branch="x", conn=conn, wake_self=False)
    assert (launches == [scene["me"]]) is woken and _waiting(conn, scene["me"]) is not woken


def test_wait_without_recorded_request_wakes_as_before(conn, launches):
    """사건이 없는 대기(`issue-new --dep … --tags wait:merge`, 고치기 전에 건 `--wait`)는 선행 이슈의 머지에 깬다."""
    dep = tracker.create(conn, "선행", size="M")
    me = tracker.create(conn, "후행", size="M", tags="wait:merge")
    assert tracker.add_dep(conn, me, dep) is None
    _land(conn, dep, _req(conn, dep, "d"), "d")
    assert launches == [me]


def test_last_wait_wins_between_self_and_conflict(conn, scene, launches):
    """자기 머지 대기가 깸 사건 없이 풀린 뒤 `--wait` 를 걸면 마지막 대기가 이긴다 — 옛 자기 대기로 읽혀 안 깨면 안 된다."""
    me = scene["me"]
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=me, detail="1")
    assert issues.self_merge_waiting(conn, me) and issues.awaited_open_request(conn, me) is None
    tracker.add_event(conn, issues.CONFLICT_WAIT_EV, issue_id=me, detail=str(scene["rid"]))
    assert not issues.self_merge_waiting(conn, me)
    _land(conn, scene["rival"], scene["rid"], "rival-a")
    assert launches == [me]


def test_next_pans_shows_the_waiter_only_under_the_awaited_issue(conn, scene):
    """화면의 「머지되면 자동 이어 실행」도 같은 잣대다 — 앞서 기다렸던 이슈 밑에는 서지 않는다."""
    assert [p["id"] for p in now_model.next_pans(conn, scene["rival"])] == [scene["me"]]
    assert now_model.next_pans(conn, scene["old"]) == []
