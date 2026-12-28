"""알림 반복 억제(이슈 #1321) — 같은 날 같은 제목 접기 · 재알림 간격 · push 재개 연속 실패 시 예약 끔."""
import pytest

import batch
import issues
import notifications
import notify
import tracker
from helpers import capture_notes, notices_to_phone


@pytest.fixture
def sent(monkeypatch):
    return capture_notes(monkeypatch)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _put(conn, at, title, kind="decision", **kw):
    return notify.emit_detail(kind, title, now=at, conn=conn, **kw)


# ── 접기 ────────────────────────────────────────────────────────────────


def test_fold_same_day_same_title_into_one_row(conn, sent):
    for m in range(3):
        _put(conn, f"2026-10-21T1{m}:00:00", "🧭 결정 필요: #7 판")
    _put(conn, "2026-10-21T13:00:00", "🧭 결정 필요: #8 다른 판")
    _put(conn, "2026-10-22T09:00:00", "🧭 결정 필요: #7 판")       # 다음 날은 따로 선다
    rows = notify.recent(conn, fold=True)
    assert [(r["title"], r["fold_n"]) for r in rows] == [
        ("🧭 결정 필요: #7 판", 1), ("🧭 결정 필요: #8 다른 판", 1), ("🧭 결정 필요: #7 판", 3)]
    # 대표 행은 가장 최근 것이다 — 시각이 마지막 발생을 말한다
    assert rows[2]["at"] == "2026-10-21T12:00:00"
    # 접지 않으면 종전 그대로 다섯 행
    assert len(notify.recent(conn)) == 5 and {r["fold_n"] for r in notify.recent(conn)} == {1}


def test_fold_limit_counts_folded_rows(conn, sent):
    """상한은 접은 뒤의 줄 수다 — 접기 전 행으로 자르면 한 페이지가 몇 줄로 줄어든다."""
    for m in range(5):
        _put(conn, f"2026-10-21T10:0{m}:00", "같은 것", kind="other")
    _put(conn, "2026-10-21T11:00:00", "다른 것", kind="other")
    rows = notify.recent(conn, fold=True, limit=2)
    assert [(r["title"], r["fold_n"]) for r in rows] == [("다른 것", 1), ("같은 것", 5)]


def test_fold_unread_and_mark_read_cover_the_whole_group(conn, sent):
    for m in range(3):
        _put(conn, f"2026-10-21T1{m}:00:00", "🧭 결정 필요: #7 판")
    assert notify.unread_count(conn) == 3 and notify.unread_count(conn, fold=True) == 1
    top = notify.recent(conn, fold=True)[0]
    assert top["is_read"] == 0
    # 한 행만 읽으면 줄은 여전히 미확인이다(종전 단건 읽음)
    notify.mark_read(conn, top["id"])
    assert notify.recent(conn, fold=True)[0]["is_read"] == 0
    assert notify.unread_count(conn, fold=True) == 1
    # 접힌 줄을 누르면 그날 같은 제목이 모두 읽힌다
    notify.mark_read(conn, top["id"], fold=True)
    assert notify.unread_count(conn) == 0 and notify.recent(conn, fold=True)[0]["is_read"] == 1


def test_page_shows_one_row_with_count_badge(conn, sent, monkeypatch):
    monkeypatch.setattr(notifications.auth, "acting_user", lambda: None)
    for m in range(4):
        _put(conn, f"2026-10-21T1{m}:00:00", "⛔ 프리플라이트 차단: #782 야간 봇", kind="launch_blocked",
             issue_id=782)
    html = notifications.render_page("t")
    # 접힌 한 줄 — 행 글은 폰 꼴(이슈 #20425)이라 원장 제목 대신 요지 「프리플라이트 차단: 야간 봇」이 한 번 선다
    assert html.count("프리플라이트 차단") == 1 and "⛔" not in html   # 제목 머리 이모지는 화면에서 뗀다(이슈 #2308 판 3)
    assert "×4" in html
    assert 'data-wd-readall data-n="1"' in html                 # 「모두 읽음」 수도 접은 줄 단위
    assert "답 필요·이상 0건" in html                              # 막힘 기록은 기록 갈래라 머리 수에 안 든다
    assert "결과·기록 1건 안 읽음" in html                        # 그래도 안 읽은 것이 있어 「모두 읽음」이 서니 머리 카드가 그 수를 말한다


def test_handle_read_marks_the_folded_group(conn, sent, monkeypatch):
    monkeypatch.setattr(notifications.auth, "acting_user", lambda: None)
    for m in range(3):
        _put(conn, f"2026-10-21T1{m}:00:00", "같은 것", kind="other", url="/issues/1")
    top = notify.recent(conn, fold=True)[0]
    notifications.handle_read({"id": [str(top["id"])]})
    assert notify.unread_count(conn) == 0


# ── 재알림 간격 ─────────────────────────────────────────────────────────


def test_backoff_spaces_same_title_1h_then_4h_then_rest_of_day(conn, sent):
    notices_to_phone()      # `launch_blocked` 는 기록 갈래 — 공장값 알림함만이면 간격을 못 잰다(#20415 판 2)
    t = "⛔ 프리플라이트 차단: #782 야간 봇"
    got = [_put(conn, at, t, kind="launch_blocked", prio=4)[1] for at in (
        "2026-10-14T09:00:00",   # 첫 번째 — 바로
        "2026-10-14T09:30:00",   # 30분 뒤 — 간격(60분) 안
        "2026-10-14T10:00:00",   # 60분 뒤 — 두 번째
        "2026-10-14T13:00:00",   # 3시간 뒤 — 간격(240분) 안
        "2026-10-14T14:00:00",   # 4시간 뒤 — 세 번째
        "2026-10-14T20:00:00",   # 그날은 더 안 보낸다
        "2026-10-15T09:00:00",   # 날이 바뀌면 다시 첫 번째
    )]
    assert got == ["", "backoff", "", "backoff", "", "backoff", ""]
    assert len(sent) == 4
    # 「알렸다」로 친다 — 결정 깨우기가 pushed 로 알림 시각을 찍어야 tick 마다 다시 안 보낸다
    assert _put(conn, "2026-10-15T09:10:00", t, kind="launch_blocked", prio=4) == (True, "backoff")


def test_backoff_only_counts_rows_that_reached_the_phone(conn, sent):
    """조용시간에 막힌 행까지 세면 아무것도 안 닿았는데 간격이 늘어 그날 끝내 안 온다."""
    notices_to_phone()      # `launch_blocked` 는 기록 갈래 — 공장값 알림함만이면 간격을 못 잰다(#20415 판 2)
    t = "⛔ 발사 차단: #9 판"
    assert _put(conn, "2026-10-14T23:00:00", t, kind="launch_blocked", prio=4)[1] == "quiet"
    assert _put(conn, "2026-10-14T21:00:00", t, kind="launch_blocked", prio=4)[1] == ""


def test_backoff_spares_other_kinds_and_urgent(conn, sent):
    notices_to_phone()      # `launch_blocked` 는 기록 갈래 — 공장값 알림함만이면 간격을 못 잰다(#20415 판 2)
    for at in ("2026-10-14T09:00:00", "2026-10-14T09:20:00"):
        assert _put(conn, at, "🔴 edgesquare_dev", kind="watch_fail", prio=4)[1] == ""
    for at in ("2026-10-14T10:00:00", "2026-10-14T10:20:00"):
        assert _put(conn, at, "⛔ 긴급", kind="launch_blocked", prio=5)[1] == ""


def test_backoff_lets_burst_win_first(conn, sent):
    """같은 이슈 10분 안은 종전대로 몰림이다 — 간격은 그 뒤에 잰다."""
    notices_to_phone()      # `launch_blocked` 는 기록 갈래 — 공장값 알림함만이면 간격을 못 잰다(#20415 판 2)
    t = "⛔ 발사 차단: #7 판"
    kw = {"kind": "launch_blocked", "issue_id": 7, "prio": 4}
    assert _put(conn, "2026-10-14T09:00:00", t, **kw)[1] == ""
    assert _put(conn, "2026-10-14T09:05:00", t, **kw)[1] == "burst"
    assert _put(conn, "2026-10-14T09:30:00", t, **kw)[1] == "backoff"


def _decision(conn, notified_at=None):
    """이슈 하나에 열린 결정 하나 — `notified_at` 을 주면 그때 폰에 간 것으로 찍는다."""
    iid = tracker.create(conn, "판", size="M")
    did = tracker.add_decision(conn, iid, title="갈림길", body="b")
    if notified_at:
        tracker.mark_decision_notified(conn, did, at=notified_at)
    return iid, did


def test_decision_backs_off_while_an_earlier_one_is_unanswered(conn, sent):
    """앞서 폰에 간 결정에 아직 답이 없으면 사람은 그 이슈를 보러 오지 않았다 — 같은 제목은 간격에 접는다(이슈 #1334)."""
    iid, _did = _decision(conn, notified_at="2026-10-14T09:00:00")
    t, kw = f"🧭 결정 필요: #{iid} 판", {"issue_id": iid, "prio": 4}
    assert _put(conn, "2026-10-14T09:00:00", t, **kw)[1] == ""
    assert _put(conn, "2026-10-14T09:30:00", t, **kw) == (True, "backoff")
    assert _put(conn, "2026-10-14T10:00:00", t, **kw)[1] == ""        # 60분이 지나면 다시 간다
    assert len(sent) == 2


def test_decision_is_sent_after_earlier_ones_are_answered(conn, sent):
    """앞 결정에 다 답하고 떠난 사람에게는 새 결정이 폰에 가야 한다 — 접으면 15분 예고에만 기댄다(#1321 리뷰 Important 1)."""
    iid, did = _decision(conn, notified_at="2026-10-14T09:00:00")
    t, kw = f"🧭 결정 필요: #{iid} 판", {"issue_id": iid, "prio": 4}
    assert _put(conn, "2026-10-14T09:00:00", t, **kw)[1] == ""
    tracker.answer_decision(conn, did, answer="1", answer_opt=1, by="user", at="2026-10-14T09:20:00")
    assert _put(conn, "2026-10-14T09:30:00", t, **kw) == (True, "")
    assert len(sent) == 2


def test_decision_never_notified_does_not_count_as_unseen(conn, sent):
    """조용시간에 막혀 폰에 안 간 결정(`notified_at` 빈 값)은 「안 본 결정」이 아니다 — 아무것도 안 닿았다."""
    iid, _did = _decision(conn)
    t, kw = f"🧭 결정 필요: #{iid} 판", {"issue_id": iid, "prio": 4}
    assert _put(conn, "2026-10-14T09:00:00", t, **kw)[1] == ""
    assert _put(conn, "2026-10-14T09:30:00", t, **kw) == (True, "")


def test_decision_warning_is_never_backed_off(conn, sent):
    """15분 전 확정 예고는 기한 직전 마지막 알림이다 — 안 본 결정이 있어도 간격에 안 접는다."""
    iid, _did = _decision(conn, notified_at="2026-10-14T09:00:00")
    t, kw = f"🧭 15분 뒤 기본값 확정: #{iid} 갈림길", {"issue_id": iid, "prio": 4, "backoff": False}
    assert _put(conn, "2026-10-14T09:45:00", t, **kw)[1] == ""
    assert _put(conn, "2026-10-14T10:20:00", t, **kw) == (True, "")


def test_decision_without_issue_is_not_backed_off(conn, sent):
    """이슈 없는 결정 알림(보류 재고 묶음)은 안 본 결정을 잴 자리가 없다 — 몰림·간격 둘 다 안 건다."""
    t = "🧭 보류 재고 2건 — 닫을지 다시 열지 묻는다"
    assert _put(conn, "2026-10-14T09:00:00", t, prio=3)[1] == ""
    assert _put(conn, "2026-10-14T09:30:00", t, prio=3) == (True, "")


# ── push 재개 연속 실패 시 예약 끔 ─────────────────────────────────────


def test_push_resume_turns_off_after_consecutive_failures(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "PUSH_STATE_PATH", str(tmp_path / "push-state.json"))
    notes = capture_notes(monkeypatch)
    notices_to_phone()      # `launch_blocked` 는 기록 갈래 — 공장값 알림함만이면 끔 알림 내용을 못 잰다(#20415 판 2)
    calls = []

    def blocked(c, i, last, **kw):
        # 실제 `_auto_launch` 처럼 같은 이슈의 차단 알림을 먼저 낸다 — 끔 알림이 그것에 몰려 먹히면 안 된다(리뷰 Important 2)
        calls.append(i)
        notify.emit("launch_blocked", f"⛔ 프리플라이트 차단: #{i} push 대기", issue_id=i, prio=4,
                    dedup=f"preflight_block:{i}:{tracker._now()[:10]}", dedup_sent_only=True)
        return "launch-blocked: 프리플라이트 실패 — 경로 없음 (자원 복구 후 발사는 관제소에서)"
    monkeypatch.setattr(issues, "_auto_launch", blocked)
    iid = tracker.create(conn, "push 대기", owner="claude", tags="wait:push,repo:edge", size="M")
    batch.resume_on_push(tip="t0")                                  # 기준선
    for k in range(1, batch.PUSH_FAIL_OFF):
        batch.resume_on_push(tip=f"t{k}")
        assert tracker.get(conn, iid)["tags"] == "wait:push,repo:edge"        # 아직 끄지 않는다
    _, summary = batch.resume_on_push(tip="tN")
    assert tracker.get(conn, iid)["tags"] == "repo:edge"                     # 예약을 껐다
    assert "예약 끔" in summary
    logs = [e["text"] for e in tracker.logs(conn, iid)]
    assert any(t.startswith("[push 재개 끔]") for t in logs)
    # 폰 알림은 꼴 손질을 받아 제목이 「이상 · #N 이슈 제목」, 요지가 호출부 gist 다 — 원장 행은 제목 그대로
    off = [n for n in notes if "push 재개가 연속" in n["body"] and "예약을 껐다" in n["body"]]
    assert len(off) == 1                                            # 앞 차단 알림에 몰려 먹히지 않고 폰에 갔다
    assert off[0]["title"].startswith("이상 · ")                    # 종류 기본은 기록이라 호출부 `lane="alert"` 가 올렸다
    row = conn.execute("SELECT kind, refs FROM notification WHERE title LIKE '%push 재개 예약을 껐다%'").fetchone()
    assert row["kind"] == "launch_blocked" and notify.row_lane(row, conn) == "alert"
    # 끈 뒤 push 는 더 시도하지 않는다
    batch.resume_on_push(tip="tM")
    assert len(calls) == batch.PUSH_FAIL_OFF


def test_push_fail_streak_resets_on_success_and_off(conn):
    iid = tracker.create(conn, "x", owner="claude", size="S")
    for t in ("[push 재개 실패] a", "[push 재개 실패] b", "[push 재개] ok", "[push 재개 실패] c", "다른 로그"):
        tracker.add_log(conn, iid, t)
    assert batch._push_fail_streak(conn, iid) == 1
    tracker.add_log(conn, iid, "[push 재개 끔] 껐다")
    assert batch._push_fail_streak(conn, iid) == 0
    tracker.add_log(conn, iid, "[push 재개 실패] d")
    tracker.add_log(conn, iid, "[push 재개 보류] hold")             # 보류는 셈을 끊지도 늘리지도 않는다
    assert batch._push_fail_streak(conn, iid) == 1


# ── 다시 보내기가 새 행을 안 쌓기(이슈 #20768) ─────────────────────────────


def _rows(conn):
    return [tuple(r) for r in conn.execute("SELECT title, sent, gate FROM notification ORDER BY id")]


def test_same_row_resends_a_failed_alert_on_its_own_row(conn, monkeypatch):
    kw = {"kind": "watch_fail", "prio": 5, "dedup": "pc:1", "same_row": True}
    down = capture_notes(monkeypatch, ok=False)
    assert _put(conn, "2026-10-21T10:00:00", "가", **kw) == _put(conn, "2026-10-21T10:05:00", "가", **kw) == (False, "")
    assert len(down) == 2 and _rows(conn) == [("가", 0, "")] and down[0]["seq"] == down[1]["seq"]
    up = capture_notes(monkeypatch)
    assert _put(conn, "2026-10-21T10:10:00", "가", **kw) == (True, "") and len(up) == 1 and _rows(conn) == [("가", 1, "")]
    assert conn.execute("SELECT send_error FROM notification").fetchone()[0] == ""         # 닿았으니 실패 사유가 안 남는다
    assert _put(conn, "2026-10-21T10:15:00", "가", **kw) == (False, "dedup") and len(up) == 1
    _put(conn, "2026-10-21T10:20:00", "나", **{**kw, "dedup": "pc:2"})
    assert _rows(conn)[-1] == ("나", 1, "")


def test_same_row_that_gets_gated_marks_the_failed_row(conn, monkeypatch):
    kw = {"kind": "watch_fail", "prio": 5, "dedup": "pc:1", "same_row": True}
    capture_notes(monkeypatch, ok=False)
    _put(conn, "2026-10-21T10:00:00", "가", **kw)
    assert _put(conn, "2026-10-21T10:05:00", "가", suppress="superseded", **kw)[0] is False
    assert _rows(conn) == [("가", 0, "superseded")]


def test_without_same_row_a_failed_alert_still_stacks_rows(conn, monkeypatch):
    capture_notes(monkeypatch, ok=False)
    for m in (0, 5):
        _put(conn, f"2026-10-21T10:0{m}:00", "가", kind="watch_fail", prio=5, dedup="pc:1")
    assert len(_rows(conn)) == 2
