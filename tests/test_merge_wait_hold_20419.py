"""이슈 #20419 — `merge-request --wait` 를 건 이슈에 `hold:no-launch` 가 있어도 산 세션은 착지 깨우기 글을 받는다.

12-11 #20223 실측: 02:53 `--wait` 로 #20190 의 큐 2618 을 기다렸다(안내는 「산 세션이면 그 세션에 글, 없으면 새 세션」).
2618 은 실패했고 #20190 이 같은 브랜치를 큐 2649 로 다시 올려 10:08 착지했다. 머지 재개는 이 이슈를 발사 문의 「사람이 띄울
판이다」로 빼고 `[머지 재개 보류] … 깨우지 않는다(태그 유지)` 만 남겼다 — 세션 46e3f14f 는 살아 쉬는 중이었는데 글도 받지
못했다. 12-12 에는 이미 착지한 2649 를 보지 못한 `[머지 대기 대상 실패] 큐 2618 … 다시 올려 착지해야 깬다` 가 섰다. 사흘 멈췄다.

고친 뒤: ① 새 세션만 막는 발사 문 까닭(사람이 띄울 판·결정 차단·보관, `launchgate.NEW_ONLY`)에 걸린 머지 대기자는 산 세션이
있으면 깨우기 글을 받는다. 사람 보류·앞날 예약은 그 세션에게도 지금 할 일이 없다는 뜻이라 종전대로 깨우지 않는다. ② `--wait`
등록 때 발사 문에 막혀 있으면 응답과 로그에 경고 한 줄이 선다. ③ 같은 (저장소, 브랜치)로 다시 올린 요청이 이미 착지했으면
대상 실패를 알리지 않는다. 양 상태로 잰다 — 산 세션 있음·없음·전달 실패, 지나가는 까닭·막는 까닭, 재등록 착지·다른 브랜치 착지."""
import pytest

import batch
import dispatch
import issues
import merge_predict
import merge_queue
import notify
import peersock
import sessguard
import tracker

BG = "46e3f14f"
SHA = "a1b2c3d4e5f60718"


@pytest.fixture
def notes(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append(
        {"kind": kind, "title": title, "body": kw.get("body", "")}) or True)
    return sent


@pytest.fixture
def registry(monkeypatch):
    rows = []
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: list(rows))
    return rows


@pytest.fixture
def launches(monkeypatch, registry):
    """발사 대역 — 진짜 문처럼 발사 문(`launchgate.block`)에 막히면 보류 줄, 산 세션이 있으면 `launch-blocked` 다."""
    import launchgate
    seen = []

    def _launch(conn, iid, last, **k):
        seen.append(iid)
        why = launchgate.block(conn, tracker.get(conn, iid), by=k.get("by", "event"))
        if why:
            return launchgate.held_line(why)
        if sessguard.live_bound(conn, iid, registry):
            return "launch-blocked: 이 이슈에 산 세션이 있다"
        return "launched · zzzz9999 (머지 재개)"
    monkeypatch.setattr(issues, "_auto_launch", _launch)
    return seen


@pytest.fixture
def chats(monkeypatch):
    sent = []
    monkeypatch.setattr(dispatch, "post_chat", lambda sock, text, **k: sent.append((sock, text)) or "ok")
    return sent


def _live(registry, monkeypatch):
    registry.append({"sid": f"sid-{BG}", "bg": BG, "pid": 1, "status": "idle", "status_at": 0, "sock": f"/tmp/{BG}.sock"})
    monkeypatch.setattr(batch, "_decision_live_session",
                        lambda c, i, only=None: {"bg": BG, "sid": f"sid-{BG}", "sock": f"/tmp/{BG}.sock", "status": "idle"})


def _req(conn, iid, branch, state="approved"):
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo="edge")
    tracker.merge_req_mark(conn, rid, state, "")
    return rid


def _wait(conn, monkeypatch, me, rival, rid, branch):
    """진짜 `--wait` 길 — 충돌 예측 결과만 대역이다. (코드, 글)."""
    pred = {"status": "queue_conflict", "files": ["f"], "skipped": [], "stacked": 1, "elapsed": 0.1, "note": "",
            "rivals": [{"rid": rid, "issue_id": rival, "branch": branch, "files": ["f"]}]}
    monkeypatch.setattr(merge_predict, "for_request", lambda *a, **k: ("headsha", pred))
    monkeypatch.setattr(merge_predict, "branch_state", lambda *a, **k: ("present", "headsha"))
    return merge_queue.handle_request_api(me, "mine", "초록", repo="edge", mode="wait")


def _pair(conn, *, tags=tracker.NO_LAUNCH_TAG, state="doing"):
    """#20190(상대)와 #20223(대기자) — 대기자에는 `--wait` 를 건 세션이 붙어 있고 `hold:no-launch` 를 문다."""
    rival = tracker.create(conn, "상대 판", size="M")
    me = tracker.create(conn, "기다리는 판", size="M", tags=tags)
    conn.execute("UPDATE issue SET state=? WHERE id=?", (state, me))
    conn.commit()
    tracker.add_session(conn, me, "t", bg_id=BG, claude_sid=f"sid-{BG}", origin="launch")
    return rival, me


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _hand(conn, iid, rid, branch):
    """진 요청의 수리가 사람에게 넘어갔다는 줄 — 그때에야 대기자에게 알린다(이슈 #20837)."""
    tracker.add_log(conn, iid, f"[머지 수리 넘김] {branch} (큐 {rid}) — 다시 띄우지 못했다")


def _re_raise_and_land(conn, rival, first, branch="i20190-p1"):
    """#20223 의 순서 — 기다리던 요청이 실패하고 같은 브랜치로 다시 올린 요청이 착지한다."""
    tracker.merge_req_mark(conn, first, "failed", "")
    second = _req(conn, rival, branch)
    tracker.merge_req_mark(conn, second, "merged", "")
    return second, batch.resume_on_merge(rival, SHA, branch=branch, conn=conn, rid=second)


# ── ① 착지 깨우기 ─────────────────────────────────────────────────────

def test_20223_live_session_gets_wake_through_no_launch(conn, monkeypatch, registry, launches, chats, notes):
    """#20223 재현 — 고치기 전에는 `[머지 재개 보류] … 사람이 띄울 판이다` 만 남고 산 세션은 글을 못 받았다."""
    rival, me = _pair(conn)
    _live(registry, monkeypatch)
    first = _req(conn, rival, "i20190-p1")
    code, _text = _wait(conn, monkeypatch, me, rival, first, "i20190-p1")
    assert code == 200

    _second, r = _re_raise_and_land(conn, rival, first)

    assert launches == [], "산 세션에 글을 넣으니 새 세션은 띄우지 않는다"
    assert len(chats) == 1 and chats[0][0] == f"/tmp/{BG}.sock"
    assert f"#{rival} 의 머지가 착지했다" in chats[0][1]
    assert r.delivered == 1 and r[0] == 0
    assert "wait:merge" not in _tags(conn, me), "깨웠으니 대기를 푼다"
    assert tracker.NO_LAUNCH_TAG in _tags(conn, me), "사람의 표식은 그대로 둔다"
    line = next(t for t in _logs(conn, me) if t.startswith("[머지 재개]"))
    assert f"산 세션 {BG} 에 깨우기 글을 전했다" in line and "사람이 띄울 판이다" in line and "새 세션만 막는다" in line
    assert not any(t.startswith("[머지 재개 보류]") for t in _logs(conn, me))


def test_no_live_session_stays_held_with_tag(conn, monkeypatch, registry, launches, chats, notes):
    """산 세션이 없으면 종전대로 — 새 세션은 사람이 띄울 차례로 남는다(`hold:no-launch` 를 넘어 띄우지 않는다)."""
    rival, me = _pair(conn)
    first = _req(conn, rival, "i20190-p1")
    assert _wait(conn, monkeypatch, me, rival, first, "i20190-p1")[0] == 200

    _re_raise_and_land(conn, rival, first)

    assert launches == [] and chats == []
    assert "wait:merge" in _tags(conn, me)
    assert any(t.startswith("[머지 재개 보류]") and "사람이 띄울 판이다" in t for t in _logs(conn, me))


def test_decision_block_also_passes_to_live_session(conn, monkeypatch, registry, launches, chats, notes):
    """결정 차단도 새 세션만 막는다 — 산 세션에는 전한다."""
    rival, me = _pair(conn, tags="wait:merge", state="open")         # 결정 차단은 열림에만 선다(`launchgate.decision_blocked`)
    tracker.add_decision(conn, me, title="고를 것", body="본문", options=["가", "나"])
    tracker.add_event(conn, "decision_block", issue_id=me)
    assert tracker.add_dep(conn, me, rival, allow_done=True) is None
    _live(registry, monkeypatch)
    batch.resume_on_merge(rival, SHA, conn=conn)
    assert launches == [] and len(chats) == 1
    assert any(t.startswith("[머지 재개]") and "기한 넘긴 결정이 발사를 막고 있다" in t for t in _logs(conn, me))


def test_human_hold_blocks_live_delivery_too(conn, monkeypatch, registry, launches, chats, notes):
    """사람 보류는 산 세션 전달도 막는다 — 그 세션에게도 지금 할 일이 없다는 뜻이다."""
    rival, me = _pair(conn, tags="wait:merge", state="hold")
    assert tracker.add_dep(conn, me, rival, allow_done=True) is None
    _live(registry, monkeypatch)
    batch.resume_on_merge(rival, SHA, conn=conn)
    assert launches == [] and chats == []
    assert "wait:merge" in _tags(conn, me)
    assert any(t.startswith("[머지 재개 보류]") and "사람이 보류했다" in t for t in _logs(conn, me))


def test_gated_live_delivery_failure_keeps_tag(conn, monkeypatch, registry, launches, chats, notes):
    """전달이 실패하면 태그를 두고 보류 줄에 그 사실을 붙인다 — 깨운 것으로 적지 않는다."""
    rival, me = _pair(conn, tags=f"{tracker.NO_LAUNCH_TAG},wait:merge")
    assert tracker.add_dep(conn, me, rival, allow_done=True) is None
    _live(registry, monkeypatch)

    def _boom(sock, text, **k):
        raise peersock.PeerError("연결 거절")
    monkeypatch.setattr(dispatch, "post_chat", _boom)
    r = batch.resume_on_merge(rival, SHA, conn=conn)
    assert launches == [] and r.delivered == 0
    assert "wait:merge" in _tags(conn, me)
    line = next(t for t in _logs(conn, me) if t.startswith("[머지 재개 보류]"))
    assert "사람이 띄울 판이다" in line and f"산 세션 {BG} 전달 실패: 연결 거절" in line
    assert not any(t.startswith("[머지 재개]") for t in _logs(conn, me))


def _fail_once(conn, monkeypatch, registry):
    """막힌 대기자의 산 세션 전달이 한 번 실패한 뒤 소켓이 돌아온 상태 — (상대, 대기자, 그 뒤 보낸 글 목록)."""
    rival, me = _pair(conn, tags=f"{tracker.NO_LAUNCH_TAG},wait:merge")
    assert tracker.add_dep(conn, me, rival, allow_done=True) is None
    _live(registry, monkeypatch)

    def _boom(sock, text, **k):
        raise peersock.PeerError("연결 거절")
    monkeypatch.setattr(dispatch, "post_chat", _boom)
    batch.resume_on_merge(rival, SHA, conn=conn)
    sent = []
    monkeypatch.setattr(dispatch, "post_chat", lambda sock, text, **k: sent.append(text) or "ok")
    return rival, me, sent


def test_gated_failed_delivery_notifies_and_is_retried(conn, monkeypatch, registry, launches, notes):
    """못 전한 글은 알림 한 통을 내고 머지 워커 tick 이 다시 전한다 — 안 그러면 #20223 처럼 조용히 선다."""
    _rival, me, sent = _fail_once(conn, monkeypatch, registry)
    assert [n for n in notes if n["title"].startswith("머지 재개 못 전함")]
    assert batch.retry_missed_wakes(conn)["delivered"] == 1
    assert len(sent) == 1 and launches == []
    assert "wait:merge" not in _tags(conn, me) and tracker.NO_LAUNCH_TAG in _tags(conn, me)
    assert batch.retry_missed_wakes(conn)["delivered"] == 0 and len(sent) == 1


def test_gated_retry_never_launches_when_session_is_gone(conn, monkeypatch, registry, launches, notes):
    """다시 밀 때 산 세션이 사라졌으면 새 세션을 띄우지 않고 로그도 쌓지 않는다 — `hold:no-launch` 는 새 세션을 막는다."""
    _rival, me, sent = _fail_once(conn, monkeypatch, registry)
    registry.clear()
    before = _logs(conn, me)
    for _ in range(3):
        out = batch.retry_missed_wakes(conn)
        assert out["launched"] == out["failed"] == 0
    assert launches == [] and sent == [] and _logs(conn, me) == before
    assert "wait:merge" in _tags(conn, me)


def test_gated_waiter_with_other_open_dep_is_not_woken_early(conn, monkeypatch, registry, launches, chats, notes):
    """다른 미완 선행이 남았으면 막힌 대기자도 아직 깨우지 않는다 — 태그까지 떼면 그 선행이 착지할 때 못 깬다(독립 확인 2회차)."""
    rival, me = _pair(conn, tags=f"{tracker.NO_LAUNCH_TAG},wait:merge")
    other = tracker.create(conn, "나중에 걸린 선행", size="S")
    for dep in (rival, other):
        assert tracker.add_dep(conn, me, dep, allow_done=True) is None
    _live(registry, monkeypatch)
    batch.resume_on_merge(rival, SHA, conn=conn)
    assert chats == [] and "wait:merge" in _tags(conn, me)
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (rival,))
    conn.commit()
    batch.resume_on_merge(other, SHA, conn=conn)
    assert len(chats) == 1 and launches == [] and "wait:merge" not in _tags(conn, me)


def test_archived_gated_waiter_live_session_gets_wake(conn, monkeypatch, registry, launches, chats, notes):
    """보관도 새 세션만 막는다 — 산 세션이 있으면 전한다."""
    rival, me = _pair(conn, tags="wait:merge")
    assert tracker.add_dep(conn, me, rival, allow_done=True) is None
    assert tracker.archive(conn, me, "2999-01-01")
    _live(registry, monkeypatch)
    batch.resume_on_merge(rival, SHA, conn=conn)
    assert len(chats) == 1 and launches == [] and "wait:merge" not in _tags(conn, me)


def test_archived_gated_waiter_without_session_stays_silent(conn, monkeypatch, registry, launches, chats, notes):
    """산 세션이 없는 보관 이슈는 종전대로 줄도 알림도 없이 둔다(이슈 #712)."""
    rival, me = _pair(conn, tags="wait:merge")
    assert tracker.add_dep(conn, me, rival, allow_done=True) is None
    assert tracker.archive(conn, me, "2999-01-01")
    before = _logs(conn, me)
    batch.resume_on_merge(rival, SHA, conn=conn)
    assert launches == [] and chats == [] and _logs(conn, me) == before
    assert "wait:merge" in _tags(conn, me)


# ── ② 등록 때 경고 ────────────────────────────────────────────────────

def test_wait_on_no_launch_issue_warns(conn, monkeypatch, registry, launches, notes):
    rival, me = _pair(conn)
    first = _req(conn, rival, "i20190-p1")
    code, text = _wait(conn, monkeypatch, me, rival, first, "i20190-p1")
    assert code == 200
    assert "사람이 띄울 판이다" in text and "산 세션이 있으면 글을 넣지만, 없으면 새 세션을 띄우지 않는다" in text
    assert any(t.startswith("[머지 대기 주의]") and "사람이 띄울 판이다" in t for t in _logs(conn, me))


def test_wait_on_held_issue_warns_no_live_delivery(conn, monkeypatch, registry, launches, notes):
    rival, me = _pair(conn, tags="", state="hold")
    first = _req(conn, rival, "i20190-p1")
    code, text = _wait(conn, monkeypatch, me, rival, first, "i20190-p1")
    assert code == 200
    assert "사람이 보류했다" in text and "산 세션에 글을 넣지 않고 새 세션도 띄우지 않는다" in text


def test_wait_on_plain_issue_has_no_warning(conn, monkeypatch, registry, launches, notes):
    rival, me = _pair(conn, tags="")
    first = _req(conn, rival, "i20190-p1")
    code, text = _wait(conn, monkeypatch, me, rival, first, "i20190-p1")
    assert code == 200 and "주의" not in text
    assert not any(t.startswith("[머지 대기 주의]") for t in _logs(conn, me))


# ── ③ 이미 착지한 대상의 실패 안내 ─────────────────────────────────────

def test_20223_no_stale_failure_notice_after_same_branch_landed(conn, monkeypatch, registry, launches, notes):
    """#20223 재현 — 고치기 전에는 착지한 2649 를 못 보고 `[머지 대기 대상 실패] 큐 2618 …` 을 냈다."""
    rival, me = _pair(conn)
    first = _req(conn, rival, "i20190-p1")
    assert _wait(conn, monkeypatch, me, rival, first, "i20190-p1")[0] == 200
    _re_raise_and_land(conn, rival, first)       # 산 세션이 없어 태그가 남는다 — 실측과 같은 자리
    _hand(conn, rival, first, "i20190-p1")       # 앞 요청의 수리가 넘어갔어도 착지가 앞선다
    assert "wait:merge" in _tags(conn, me)
    notes.clear()

    assert batch.notice_failed_merge_waits(conn) == {"waiters": 0, "requests": 0}
    assert notes == []
    assert not any(t.startswith(batch.MERGE_WAIT_FAIL_TAG) for t in _logs(conn, me))


def test_failure_notice_stays_when_only_another_branch_landed(conn, monkeypatch, registry, launches, notes):
    """다른 브랜치가 착지한 것은 기다리던 요청의 재등록이 아니다 — 종전대로 알린다."""
    rival, me = _pair(conn)
    first = _req(conn, rival, "i20190-p1")
    assert _wait(conn, monkeypatch, me, rival, first, "i20190-p1")[0] == 200
    tracker.merge_req_mark(conn, first, "failed", "")
    _req(conn, rival, "i20190-other", state="merged")
    _hand(conn, rival, first, "i20190-p1")

    assert batch.notice_failed_merge_waits(conn) == {"waiters": 1, "requests": 1}
    assert any(t.startswith(batch.MERGE_WAIT_FAIL_TAG) and f"큐 {first}" in t for t in _logs(conn, me))
