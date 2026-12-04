"""기본값 없는 결정이 기한을 넘기면 그 이슈를 보류로 내린다(이슈 #534).

`batch.apply_decision_defaults` 와 **같은 기한의 다른 갈래**다 — 기본값이 있으면
확정되고, 없으면 이슈가 보류(`hold`)로 간다. 그물의 축은 넷이다:

① **내리는가** — `open` 만 내린다. `doing`(세션이 돌고 있다)·`done` 은 안 건드린다.
② **되돌리는가** — 막던 결정이 정리되면 **같은 잡**이 다음 tick 에서 다시 연다.
③ **남의 보류를 안 건드리는가** — `decision_block` 이벤트가 우리 보류와 사람
   보류를 가른다. 그 마커가 없으면 손대지 않는다.
④ **발사가 실제로 멎는가** — `hold` 는 `tracker.claude_queue` 밖이다. 이 판의
   목적 그 자체라 큐로 직접 잰다.

**양 상태로 잰다.** 내림을 증명하는 테스트마다 그 상태에서 풀림을 증명하는 짝을
둔다 — 한 방향만 잰 수리가 이 저장소에서 반대 방향 회귀를 만든 적이 있다
(공리 1, reviewer cross-check 양 상태 매트릭스).
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import issues
from helpers import capture_notes
import tracker


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _issue(conn, title="테스트 이슈", state="open", owner=""):
    """`owner="claude"` 호출은 이미 확정된 위임을 흉내 낸다(사람이 이미
    본 뒤 이 상태로 만들어 놨다는 픽스처) — owner 게이트(이슈 #703)는
    출처가 web 이 아니면 그 값을 제안으로 접으므로, 여기서 web 을 심어야
    이 파일의 큐·보류 전이 테스트가 원래 뜻대로 owner='claude' 행을 받는다."""
    tracker.set_src("web", "test_decision_hold 기본값")
    try:
        return tracker.create(conn, title, state=state, owner=owner, size="M")
    finally:
        tracker.clear_src()


def _ago(minutes):
    """지금부터 `minutes`분 전. **절대 날짜를 안 박는다** — 달력이 도달하면
    게이트가 빨개진다(`tests/test_decisions.py` 의 같은 헬퍼와 한 계약)."""
    return (datetime.datetime.now()
            - datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")


PAST = batch.DECISION_AUTO_MINUTES + 1     # 기한을 갓 넘긴 시각
SILENT = (lambda *a, **k: (True, ""))      # 알림을 안 재는 테스트용 emit


def _dec(conn, iid, *, title="결정", default_opt=None, ago=PAST):
    """결정 1건 + (ago 를 주면) 사람에게 닿은 시각 박제."""
    did = tracker.add_decision(conn, iid, title=title, body="본문",
                               options=["가", "나"], default_opt=default_opt)
    if ago is not None:
        tracker.mark_decision_notified(conn, did, at=_ago(ago))
    return did


def _push_notified(conn, did, minutes):
    """이미 찍힌 `notified_at` 을 뒤로 민다 — `mark_decision_notified` 는 첫
    도달 전용(`notified_at IS NULL`)이라 raw UPDATE 로 한다."""
    conn.execute("UPDATE issue_decision SET notified_at=? WHERE id=?",
                 (_ago(minutes), did))
    conn.commit()


def _events(conn, iid, kind):
    return conn.execute(
        "SELECT COUNT(*) c FROM session_event WHERE issue_id=? AND kind=?",
        (iid, kind)).fetchone()["c"]


# ── ① 내린다 / 그 상태에서 푼다 ─────────────────────────────────────────

def test_past_deadline_no_default_holds_the_open_issue(conn):
    iid = _issue(conn)
    _dec(conn, iid)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    assert tracker.get(conn, iid)["state"] == "hold"


def test_answering_releases_the_hold_on_the_next_tick(conn):
    """짝 — 내린 그 상태에서 답이 오면 같은 잡이 되돌린다."""
    iid = _issue(conn)
    did = _dec(conn, iid)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    tracker.answer_decision(conn, did, answer="가) 가", answer_opt=1, by="user")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 1)
    assert tracker.get(conn, iid)["state"] == "open"


def test_a_held_issue_stays_held_while_the_decision_is_open(conn):
    """두 번째 tick 이 자기가 내린 보류를 스스로 풀면 안 된다."""
    iid = _issue(conn)
    _dec(conn, iid)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert tracker.get(conn, iid)["state"] == "hold"


def test_block_and_release_leave_a_trail(conn):
    iid = _issue(conn)
    did = _dec(conn, iid, title="무엇으로 갈까")
    batch.hold_undecided_issues(emit_fn=SILENT)
    assert _events(conn, iid, "decision_block") == 1
    assert any("[발사 차단]" in r["text"] for r in tracker.logs(conn, iid))
    tracker.answer_decision(conn, did, answer="가) 가", answer_opt=1, by="user")
    batch.hold_undecided_issues(emit_fn=SILENT)
    assert _events(conn, iid, "decision_unblock") == 1
    assert any("[발사 차단 해제]" in r["text"] for r in tracker.logs(conn, iid))


# ── ② 기한은 하나다 — 손잡이를 새로 만들지 않았다 ───────────────────────

def test_hold_waits_for_the_same_deadline_as_the_default_path(conn):
    """`DECISION_AUTO_MINUTES` 하나로 두 결과가 갈린다 — 두 번째 손잡이는 없다."""
    iid = _issue(conn)
    did = _dec(conn, iid, ago=batch.DECISION_AUTO_MINUTES - 1)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert tracker.get(conn, iid)["state"] == "open"
    _push_notified(conn, did, batch.DECISION_AUTO_MINUTES + 1)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    assert tracker.get(conn, iid)["state"] == "hold"


def test_a_decision_with_a_default_is_not_this_jobs_business(conn):
    """기본값이 있으면 확정 잡의 몫이다 — 이 잡은 이슈를 안 건드린다."""
    iid = _issue(conn)
    did = _dec(conn, iid, default_opt=1)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert tracker.get(conn, iid)["state"] == "open"
    assert batch.apply_decision_defaults() == 1          # 저쪽이 확정한다
    assert tracker.get_decision(conn, did)["answered_by"] == "default-auto"
    assert tracker.get(conn, iid)["state"] == "open"     # 확정 뒤에도 열림


def test_the_default_path_is_unchanged_on_a_held_issue(conn):
    """보류가 걸려 있어도 기본값 확정은 그대로 돈다 — 두 잡은 서로를 안 막는다."""
    iid = _issue(conn)
    plain = _dec(conn, iid, title="기본값 없음")
    with_default = _dec(conn, iid, title="기본값 있음", default_opt=2)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    assert batch.apply_decision_defaults() == 1
    assert tracker.get_decision(conn, with_default)["answer_opt"] == 2
    assert tracker.get(conn, iid)["state"] == "hold"     # plain 이 아직 막는다
    tracker.answer_decision(conn, plain, answer="가) 가", answer_opt=1,
                            by="user")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 1)
    assert tracker.get(conn, iid)["state"] == "open"


def test_a_decision_that_never_reached_anyone_never_holds(conn):
    """알림이 사람에게 닿지 않았으면 기한이 시작조차 안 한다.

    2026-09-08 백필 16건이 그대로 이 갈래다 — `decisions.backfill` 은
    `notified_at` 을 **일부러 안 박고**(`test_backfill_never_sets_notified_at`),
    `wake_quiet_decisions` 도 백필 행은 안 깨운다. 옛 이슈 무더기가 보류로
    쏟아지는 일이 이 한 줄로 막힌다."""
    iid = _issue(conn)
    did = _dec(conn, iid, ago=None)
    assert tracker.get_decision(conn, did)["notified_at"] in (None, "")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert tracker.get(conn, iid)["state"] == "open"
    # 짝 — 실제로 닿은 순간부터 기한이 선다.
    tracker.mark_decision_notified(conn, did, at=_ago(PAST))
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    assert tracker.get(conn, iid)["state"] == "hold"


# ── ③ doing·done·사람 보류는 안 건드린다 ────────────────────────────────

def test_a_doing_issue_is_not_held_but_is_picked_up_when_it_returns(conn):
    """세션이 도는 중엔 손대지 않는다. 그 세션이 끝나 `open` 으로 돌아오면
    다음 tick 이 집는다 — 이 두 줄이 한 짝이다."""
    iid = _issue(conn)
    _dec(conn, iid)
    tracker.update(conn, iid, state="doing")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert tracker.get(conn, iid)["state"] == "doing"
    tracker.update(conn, iid, state="open")              # 세션이 끝났다
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    assert tracker.get(conn, iid)["state"] == "hold"


def test_a_done_issue_is_not_held_but_a_reopened_one_is(conn):
    iid = _issue(conn, state="done")
    _dec(conn, iid)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert tracker.get(conn, iid)["state"] == "done"
    tracker.update(conn, iid, state="open")              # 사람이 되열었다
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    assert tracker.get(conn, iid)["state"] == "hold"


def test_a_human_set_hold_is_never_auto_released(conn):
    """사람이 직접 내린 보류엔 `decision_block` 마커가 없다 — 그래서 안 푼다.
    마커가 존재하는 이유 전부가 이 한 줄이다."""
    iid = _issue(conn)
    tracker.update(conn, iid, state="hold")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert tracker.get(conn, iid)["state"] == "hold"


def test_a_human_hold_after_our_release_is_not_auto_released(conn):
    """내렸다 푼 이슈를 사람이 다시 보류로 내리면 그 보류는 사람 것이다.

    마커를 "`decision_block` 이벤트가 있나"로만 보면 옛 차단 기록이 남아 있어
    사람 보류가 조용히 풀린다 — 마지막 마커가 `block` 인지 `unblock` 인지로
    갈라야 한다."""
    iid = _issue(conn)
    did = _dec(conn, iid)
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    tracker.answer_decision(conn, did, answer="가) 가", answer_opt=1, by="user")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 1)
    tracker.update(conn, iid, state="hold")              # 이번엔 사람이 내렸다
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert tracker.get(conn, iid)["state"] == "hold"


def test_a_human_hold_with_an_open_decision_is_left_alone(conn):
    """사람 보류 위에 기한 넘긴 결정이 얹혀도 우리 마커를 찍지 않는다 —
    찍으면 그 뒤 답이 왔을 때 사람 보류를 우리가 푼다."""
    iid = _issue(conn)
    did = _dec(conn, iid)
    tracker.update(conn, iid, state="hold")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert _events(conn, iid, "decision_block") == 0
    tracker.answer_decision(conn, did, answer="가) 가", answer_opt=1, by="user")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert tracker.get(conn, iid)["state"] == "hold"


def test_a_deleted_issue_does_not_crash_the_job(conn):
    """고아 결정 행(이슈 행만 사라진 상태)에서도 tick 이 죽지 않는다 —
    `__main__` 의 포괄 except 가 삼키면 이 잡이 영구히 멎는다."""
    iid = _issue(conn)
    _dec(conn, iid)
    conn.execute("DELETE FROM issue WHERE id=?", (iid,))
    conn.commit()
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)


# ── ④ 여러 결정 / 발사가 실제로 멎는가 ──────────────────────────────────

def test_two_decisions_release_only_when_both_are_settled(conn):
    iid = _issue(conn)
    first = _dec(conn, iid, title="첫째")
    second = _dec(conn, iid, title="둘째")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (1, 0)
    tracker.answer_decision(conn, first, answer="가) 가", answer_opt=1,
                            by="user")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 0)
    assert tracker.get(conn, iid)["state"] == "hold"     # 둘째가 아직 막는다
    tracker.answer_decision(conn, second, answer="나) 나", answer_opt=2,
                            by="user")
    assert batch.hold_undecided_issues(emit_fn=SILENT) == (0, 1)
    assert tracker.get(conn, iid)["state"] == "open"


def test_a_held_issue_leaves_the_claude_queue_and_comes_back(conn):
    """이 판의 목적 그 자체 — 보류 이슈는 자동 발사 큐 밖이다
    (`tracker.claude_queue` 는 `state='open'` 만 본다)."""
    iid = _issue(conn, owner="claude")
    did = _dec(conn, iid)
    assert iid in [r["id"] for r in tracker.claude_queue(conn)]
    batch.hold_undecided_issues(emit_fn=SILENT)
    assert iid not in [r["id"] for r in tracker.claude_queue(conn)]
    tracker.answer_decision(conn, did, answer="가) 가", answer_opt=1, by="user")
    batch.hold_undecided_issues(emit_fn=SILENT)
    assert iid in [r["id"] for r in tracker.claude_queue(conn)]


def test_a_held_issue_is_not_woken_by_a_push(conn, tmp_path, monkeypatch):
    """큐 축과 **같은 약속을 push 축에서도**(독립 리뷰 F1). 머지 축
    (`resume_on_merge`)·사슬 축(`issues._auto_launch` 의 `state=="open"` 가드)은
    이미 "hold 면 깨우지 않는다" 로 룰링돼 있었는데, push 축만
    `state<>'done'` 이라 보류를 그대로 담았다. 깨우면 **사람이 답하지 않은
    결정 위에서 작업이 이어지고**, 발사 성공이 `wait:push` 태그까지 소모해
    재개 의사 자체가 증발한다.

    양 상태를 한 테스트가 다 잰다 — 보류 중엔 안 깨우고(태그·로그는 남고),
    결정이 답해져 `open` 으로 돌아오면 **다음** push 가 집는다."""
    monkeypatch.setattr(batch, "PUSH_STATE_PATH",
                        str(tmp_path / "push-state.json"))
    capture_notes(monkeypatch)
    launched = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, i, last, **kw: launched.append(i)
                        or "launched · ab12cd34 (push 재개)")

    iid = tracker.create(conn, "push 대기", owner="claude", tags="wait:push", size="M")
    did = _dec(conn, iid)
    # 태그가 **없는** 보류 이슈 — 분리가 태그 필터보다 앞서면 이 이슈가 무관한
    # 로그·요약 오염을 받는다(재리뷰 I2). 로그 오염은 손으로 되돌리기 어렵다.
    other = tracker.create(conn, "무관한 보류", owner="claude", size="M")
    _dec(conn, other)
    batch.hold_undecided_issues(emit_fn=SILENT)
    assert tracker.get(conn, iid)["state"] == "hold"
    assert tracker.get(conn, other)["state"] == "hold"

    batch.resume_on_push(tip="aaa1111")                     # 기준선
    n, summary = batch.resume_on_push(tip="bbb2222")        # push 도착
    assert n == 0 and launched == []                        # 안 깨운다
    assert tracker.get(conn, iid)["tags"] == "wait:push"    # 태그를 안 소모한다
    assert f"#{iid} hold" in summary                        # 조용히 빠지지 않는다
    assert f"#{other}" not in summary                       # 태그 없는 놈은 무관
    assert not [e for e in tracker.logs(conn, other)
                if e["text"].startswith("[push 재개")]
    assert any(t.startswith("[push 재개 보류]")
               for t in [e["text"] for e in tracker.logs(conn, iid)])

    # 반대 상태 — 결정이 답해지면 다음 push 가 집는다
    tracker.answer_decision(conn, did, answer="가) 가", answer_opt=1, by="user")
    batch.hold_undecided_issues(emit_fn=SILENT)
    assert tracker.get(conn, iid)["state"] == "open"
    n, _ = batch.resume_on_push(tip="ccc3333")
    assert n == 1 and launched == [iid]
    assert tracker.get(conn, iid)["tags"] == ""             # 그제서야 태그를 뗀다


def test_held_rows_do_not_eat_the_launch_cap(conn, tmp_path, monkeypatch):
    """상한은 **발사 억제**가 목적이다(`resume_on_push` 독스트링 완화책 ③) —
    발사하지 않는 행이 슬롯을 먹으면 정상 열린 이슈가 굶는다(재리뷰 I3).
    그리고 `over` 에 보류가 섞이면 요약 한 줄이 자기모순을 말한다: 같은 줄이
    `#4` 를 발사했다고 하고 곧바로 `#4` 는 수동 발사가 필요하다고 한다 —
    그걸 본 사람은 이미 도는 세션을 손으로 또 띄운다."""
    monkeypatch.setattr(batch, "PUSH_STATE_PATH",
                        str(tmp_path / "push-state.json"))
    monkeypatch.setattr(batch, "PUSH_RESUME_MAX", 3)
    capture_notes(monkeypatch)
    launched = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, i, last, **kw: launched.append(i)
                        or "launched · ab12cd34 (push 재개)")

    held = [tracker.create(conn, f"보류{k}", owner="claude", tags="wait:push", size="M")
            for k in range(2)]
    for h in held:
        _dec(conn, h)
    batch.hold_undecided_issues(emit_fn=SILENT)
    opened = [tracker.create(conn, f"열림{k}", owner="claude", tags="wait:push", size="M")
              for k in range(4)]

    batch.resume_on_push(tip="aaa1111")                     # 기준선
    n, summary = batch.resume_on_push(tip="bbb2222")
    assert n == 3 and launched == opened[:3]        # 보류가 슬롯을 안 먹는다
    # 초과 줄은 **통째로** 박는다. `" 는"` 접미사는 마지막 id 에만 붙어서,
    # 부분 문자열로 재면 발사된 행이 초과 줄에 섞여도 안 걸린다(실측: 그 그물을
    # `over = (held + waiting)[PUSH_RESUME_MAX:]` 변이가 통과했다). 같은 한 줄이
    # `#N` 을 발사했다고 하고 곧바로 `#N` 은 수동 발사가 필요하다고 말하면,
    # 그걸 본 사람은 이미 도는 세션을 손으로 또 띄운다.
    over = [l for l in summary.split(" · ") if l.startswith("상한")]
    assert over == [f"상한 3건 초과 — #{opened[3]} 는 태그 유지, 수동 발사 필요"]


def test_a_held_issue_does_not_relay_to_the_next_generation(conn, monkeypatch):
    """**자동 발사 자리 ⑥**(목록은 `tracker.launch_queue` 주석) — 인계(합격선
    안 이어달리기)도 보류를 넘지 않는다(재리뷰).

    큐·머지·닫기 다음 판·push 넷을 다 막아도 `_handoff_continue` 가 뚫려 있으면, 세션이
    도는 중에 이슈가 보류로 내려간 뒤 그 세션이 인계하는 순간 다음 회차가 뜬다.
    `_mark_doing(auto=True)` 는 hold 를 안 덮으니 상태는 보류로 남아 **화면은
    "보류"인데 세션은 도는** 자기모순이 난다. 실측 2026-09-13: 세션이 붙었는데
    상태가 `doing` 이 아닌(= 보류 잡이 내릴 수 있는) 열린 이슈가 라이브에 5건."""
    launched = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, i, last, **kw: launched.append(i)
                        or "launched · ab12cd34 (합격선 안 이어달리기)")
    iid = tracker.create(conn, "이어달리기 대상", owner="claude", size="M")
    tracker.add_session(conn, iid, "sess-1", "sid-1", "bg-1", auto_next=1)
    did = _dec(conn, iid)
    batch.hold_undecided_issues(emit_fn=SILENT)
    assert tracker.get(conn, iid)["state"] == "hold"

    code, out = issues._handoff_continue(conn, iid, "잔여", "본문",
                                         launch="1", do_push=False, bg="")
    assert code == 200 and launched == []            # 다음 회차가 안 뜬다
    assert "보류(hold)" in out
    assert tracker.get(conn, iid)["state"] == "hold"  # 상태도 그대로

    # 반대 상태 — 결정이 답해지면 같은 호출이 발사한다
    tracker.answer_decision(conn, did, answer="가) 가", answer_opt=1, by="user")
    batch.hold_undecided_issues(emit_fn=SILENT)
    code, out = issues._handoff_continue(conn, iid, "잔여2", "본문",
                                         launch="1", do_push=False, bg="")
    assert code == 200 and launched == [iid]


# ── 알림 ────────────────────────────────────────────────────────────────

def test_the_block_notification_fires_once_per_block(conn):
    sent = []

    def fake_emit(kind, title, **kw):
        sent.append((kind, title, kw))
        return (True, "")

    iid = _issue(conn)
    did = _dec(conn, iid, title="무엇으로 갈까")
    batch.hold_undecided_issues(emit_fn=fake_emit)
    batch.hold_undecided_issues(emit_fn=fake_emit)       # 다음 tick
    assert len(sent) == 1
    kind, title, kw = sent[0]
    assert kind == "launch_blocked"
    assert f"#{iid}" in title
    assert f"d={did}" in kw["url"]                       # 그 결정으로 데려간다
    assert kw["dedup"].startswith("decision_block:")
    assert str(did) in kw["dedup"]
    assert kw["issue_id"] == iid


def test_two_blocking_decisions_ring_the_phone_once(conn):
    """이슈 하나가 한 번 내려가면 알림도 한 번이다 — 결정 수만큼 울리면
    이 판이 없애려던 소음이 그대로 돌아온다."""
    sent = []
    iid = _issue(conn)
    _dec(conn, iid, title="첫째")
    _dec(conn, iid, title="둘째")
    batch.hold_undecided_issues(
        emit_fn=lambda *a, **k: (sent.append(1), (True, ""))[1])
    assert len(sent) == 1


def test_a_gated_notification_does_not_undo_the_hold(conn):
    """조용시간에 막혀도 보류는 선다 — 알림은 통지고, 보류가 본 동작이다."""
    iid = _issue(conn)
    _dec(conn, iid)
    assert batch.hold_undecided_issues(
        emit_fn=lambda *a, **k: (False, "quiet")) == (1, 0)
    assert tracker.get(conn, iid)["state"] == "hold"


# ── 배선 ────────────────────────────────────────────────────────────────

def test_the_batch_tick_calls_the_job():
    """`__main__` 에 안 걸리면 이 잡은 영원히 안 돈다(import 로는 그 블록이
    안 돈다 — 원본을 읽어서 잰다)."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "batch.py"), encoding="utf-8").read()
    main = src.split('if __name__ == "__main__":', 1)[1]
    assert "hold_undecided_issues(_now_arg)" in main
