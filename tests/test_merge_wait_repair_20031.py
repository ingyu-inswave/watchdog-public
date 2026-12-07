"""이슈 #20031 — 수리 세션(`issue_session` 의 `claude_sid` 가 빈 행)도 산 세션 전달을 받고, 못 전한 깨우기는 tick 이 다시 민다.

12-07 #20024 실측: 수리 세션 28c1e258 이 `--wait` 로 기다리던 머지가 착지했는데 「그 세션의 소켓을 못 찾았다」로 끝나고 대기가
남았다. 머지 워커는 수리 행을 `claude_sid` 없이 남기고, 받을 소켓을 고르는 `_decision_live_session` 은 그 칸이 찬 행만 봤다.

소켓 찾기는 대역이 아니다 — CLI 레지스트리 파일을 쓰고 전달(`dispatch.post_chat`)·발사(`issues._auto_launch`)만 대역이다."""
import json
import os

import pytest

import batch
import dispatch
import issues
import merge_worker
import notify
import peersock
import sessguard
import tracker

BG, OTHER = "28c1e258", "fe3eac81"
SHA = "1521d0e1234567"


def _sid(bg):
    return f"{bg}-1111-4222-8333-444444444444"


def _reg(bg, sid=None, status="idle"):
    """CLI 레지스트리에 산 세션 한 행 — pid 는 이 시험 프로세스라 살아 있는 것으로 읽힌다."""
    d = os.environ["WATCHDOG_CLAUDE_SESSIONS"]
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{bg}.json"), "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "sessionId": sid or _sid(bg), "jobId": bg,
                   "messagingSocketPath": f"/run/t/{bg}.sock", "status": status}, f)


def _gone(bg):
    os.remove(os.path.join(os.environ["WATCHDOG_CLAUDE_SESSIONS"], f"{bg}.json"))


@pytest.fixture
def notes(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append((kind, title)) or True)
    return sent


@pytest.fixture
def launches(monkeypatch):
    seen = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda conn, iid, last, **k: seen.append(iid) or "launched · zzzz9999 (머지 재개)")
    return seen


@pytest.fixture
def chats(monkeypatch):
    """전달 대역 — `chats.down` 이면 소켓이 거절한다."""
    class Chats(list):
        down = False
    sent = Chats()

    def _post(sock, text, **k):
        if sent.down:
            raise peersock.PeerError("연결 거절")
        sent.append((sock, text))
    monkeypatch.setattr(dispatch, "post_chat", _post)
    return sent


def _pair(conn):
    """상대 이슈와 `--wait` 대기자 — 대기자에는 머지 워커가 남기는 꼴 그대로의 수리 행이 있다."""
    rival = tracker.create(conn, "상대 판", size="M")
    waiter = tracker.create(conn, "기다리는 판", size="M", tags="wait:merge")
    assert tracker.add_dep(conn, waiter, rival, allow_done=True) is None
    tracker.add_session(conn, waiter, "merge-1-x", "", BG, skip_perms=1, origin="repair")
    return rival, waiter


def _waits(conn, iid):
    return "wait:merge" in (tracker.get(conn, iid)["tags"] or "").split(",")


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


# ── 받을 세션 고르기 ────────────────────────────────────────────────

def test_repair_session_without_sid_gets_the_wake(conn, launches, chats, notes):
    """12-07 #20024 재현 — 고치기 전에는 「그 세션의 소켓을 못 찾았다」로 끝났다."""
    rival, waiter = _pair(conn)
    _reg(BG)
    r = batch.resume_on_merge(rival, SHA, conn=conn)
    assert [s for s, _t in chats] == [f"/run/t/{BG}.sock"]
    assert r.delivered == 1 and launches == [] and not _waits(conn, waiter)


def test_live_session_resolves_by_bg(conn):
    _rival, waiter = _pair(conn)
    assert batch._decision_live_session(conn, waiter) is None          # 등록부가 없다
    _reg(BG, status="busy")
    assert batch._decision_live_session(conn, waiter) == {
        "bg": BG, "sid": _sid(BG), "sock": f"/run/t/{BG}.sock", "status": "busy"}


def test_stale_sid_falls_back_to_bg(conn):
    """행의 sid 가 지금 세션 id 와 달라도 bg 가 같으면 산 세션이다 — `sessguard.live_bound` 와 같은 규칙."""
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "t", _sid("00000000"), BG)
    _reg(BG)
    assert batch._decision_live_session(conn, iid)["sid"] == _sid(BG)


@pytest.mark.parametrize("later", [True, False], ids=["moved-later", "other-earlier"])
def test_sidless_session_that_moved_is_not_chosen(conn, later):
    """이 이슈 뒤에 다른 이슈에 붙은 세션은 빈 sid 행이어도 고르지 않는다. 먼저 붙었던 것이면 고른다."""
    _rival, waiter = _pair(conn)
    other = tracker.create(conn, "다른 판", size="M")
    tracker.attach_session(conn, other, BG, {"name": "t", "sid": _sid(BG)}, origin="commit")
    at = "2099-01-01T00:00:00" if later else "2000-01-01T00:00:00"
    conn.execute("UPDATE issue_session SET attached_at=? WHERE issue_id=?", (at, other))
    conn.commit()
    _reg(BG)
    assert (batch._decision_live_session(conn, waiter) is None) is later


def test_same_issue_wake_skips_idle_repair_for_the_working_session(conn, launches, chats, notes):
    """착지 깨우기는 넘긴 세션(수리)을 빼고 고른다 — 쉬는 수리 세션이 더 새 행이어도 일하는 세션이 글을 받는다."""
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "t", _sid(OTHER), OTHER)
    tracker.add_session(conn, iid, "merge-1-x", "", BG, skip_perms=1, origin="repair")
    _reg(BG)
    _reg(OTHER, status="busy")
    outcome, _line = batch._wake_same_issue(conn, iid, "머리", why="t", by="own")
    assert outcome == "delivered" and [s for s, _t in chats] == [f"/run/t/{OTHER}.sock"]


def test_decision_answer_reaches_repair_session(conn, chats, notes):
    """결정 답 전달도 같은 조회를 쓴다."""
    _rival, waiter = _pair(conn)
    _reg(BG)
    status, _line = batch._push_answer_to_live(conn, waiter, lambda t: t, tail="t")
    assert status == "delivered" and [s for s, _t in chats] == [f"/run/t/{BG}.sock"]


# ── 못 전한 깨우기 다시 밀기 ─────────────────────────────────────────

def _missed(conn, chats):
    rival, waiter = _pair(conn)
    _reg(BG)
    chats.down = True
    batch.resume_on_merge(rival, SHA, branch="i-rival", conn=conn)
    assert _waits(conn, waiter)
    return rival, waiter


def test_failed_delivery_alerts_on_the_waiter(conn, launches, chats, notes):
    _rival, waiter = _missed(conn, chats)
    assert [t for _k, t in notes if t.startswith(f"머지 재개 못 전함: #{waiter} ")]


def test_retry_is_quiet_while_still_failing_then_delivers(conn, launches, chats, notes):
    _rival, waiter = _missed(conn, chats)
    logs, sent = _logs(conn, waiter), len(notes)
    assert batch.retry_missed_wakes(conn)["waiting"] == 1
    assert _logs(conn, waiter) == logs and len(notes) == sent          # 5분마다 줄·알림이 쌓이지 않는다
    chats.down = False
    assert batch.retry_missed_wakes(conn)["delivered"] == 1
    assert len(chats) == 1 and not _waits(conn, waiter) and launches == []
    assert batch.retry_missed_wakes(conn) == {"delivered": 0, "launched": 0, "failed": 0, "waiting": 0}


def test_retry_launches_once_the_session_is_gone(conn, launches, chats, notes):
    _rival, waiter = _missed(conn, chats)
    _gone(BG)
    assert batch.retry_missed_wakes(conn)["launched"] == 1
    assert launches == [waiter] and not _waits(conn, waiter)


def test_retry_launch_failure_is_not_repeated(conn, chats, notes, monkeypatch):
    _rival, waiter = _missed(conn, chats)
    _gone(BG)
    tries = []
    monkeypatch.setattr(issues, "_auto_launch", lambda c, i, last, **k: tries.append(i) or "launch-failed: x")
    assert batch.retry_missed_wakes(conn)["failed"] == 1
    batch.retry_missed_wakes(conn)
    assert tries == [waiter] and _waits(conn, waiter)
    assert "launch-failed: x" in _logs(conn, waiter)[0]


def test_held_text_is_not_sent_twice(conn, launches, chats, notes, monkeypatch):
    """승인 창에 걸린 글은 세션이 이미 쥐고 있다 — 살아 있는 동안 다시 넣지 않고, 사라지면 띄운다."""
    rival, waiter = _pair(conn)
    _reg(BG)
    posts = []
    monkeypatch.setattr(batch, "_post_live", lambda live, text: posts.append(live["bg"]) or True)
    batch.resume_on_merge(rival, SHA, conn=conn)
    assert batch.retry_missed_wakes(conn)["waiting"] == 1 and posts == [BG]
    _gone(BG)
    assert batch.retry_missed_wakes(conn)["launched"] == 1 and launches == [waiter]


@pytest.mark.parametrize("moved", ["merge-request", "session", "hold", "new-wait"])
def test_retry_leaves_issue_someone_already_moved(conn, launches, chats, notes, moved):
    rival, waiter = _missed(conn, chats)
    chats.down = False
    if moved == "merge-request":
        tracker.merge_req_create(conn, waiter, "i-waiter", "초록")
    elif moved == "session":
        conn.execute("UPDATE session_event SET at='2000-01-01T00:00:00' WHERE kind=?", (batch.MISSED_WAKE_EV,))
        tracker.add_session(conn, waiter, "t", _sid(OTHER), OTHER)
    elif moved == "hold":
        tracker.update(conn, waiter, state="hold")
    else:
        tracker.add_event(conn, issues.CONFLICT_WAIT_EV, issue_id=waiter, detail="999")
    batch.retry_missed_wakes(conn)
    assert chats == [] and launches == []


def test_unreadable_registry_waits_for_next_tick(conn, launches, chats, notes, monkeypatch):
    _rival, waiter = _missed(conn, chats)

    def _broken(*a, **k):
        raise sessguard.RegistryError("폴더를 못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", _broken)
    assert batch.retry_missed_wakes(conn)["waiting"] == 1
    assert launches == [] and _waits(conn, waiter)


def test_tick_runs_the_retry(conn, monkeypatch, capsys):
    monkeypatch.setattr(merge_worker, "deploy_running", lambda: False)
    for name in ("sweep_leftover_worktrees", "sweep_held_repairs"):
        monkeypatch.setattr(merge_worker, name, lambda c: {})
    monkeypatch.setattr(merge_worker, "sweep_stray_procs", lambda: {})
    monkeypatch.setattr(merge_worker.worktree_archive, "prune", lambda: 0)
    monkeypatch.setattr(batch, "retry_missed_wakes", lambda c: {"delivered": 7})
    assert merge_worker.main(["--tick"]) == 0
    assert "'missed_wakes': {'delivered': 7}" in capsys.readouterr().out
