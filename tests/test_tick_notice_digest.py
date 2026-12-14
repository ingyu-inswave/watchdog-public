"""낮 묶음(이슈 #1231) — 폰에 안 보내고 쌓아 둔 통지를 정해진 낮 시각에 무음 1건으로.

`check_notice_digest` 는 tick 마다 불리지만 칸(설정 `notify.digest_at`)마다 한 번만 낸다. 조용시간에 쌓인
통지는 `gate='quiet'` 라 밤사이 묶음(`check_quiet_release`)과 이 묶음이 몫을 나눠 갖는다.

기록 갈래 공장값은 알림함만이라(이슈 #20415 판 2) 낮 묶음 재료가 아니다 — 낮 묶음 자체를 재는 시험은 사람이 기록 갈래를
낮 묶음으로 고른 상태(`notify.lane.log=digest`, 아래 `conn` 픽스처)에서 잰다. 공장값 시험은 `_factory` 를 쓴다."""
import pytest

import notify
import tick
import tracker


class _Emits(list):
    def append_kw(self, **kw):
        self.append(kw)


@pytest.fixture
def emits():
    return _Emits()


@pytest.fixture
def conn():
    c = tracker.connect()
    try:
        tracker.setting_set(c, "notify.lane.log", "digest")
        yield c
    finally:
        c.close()


def _to_phone(conn):
    """기록 갈래를 폰에 보내기로 되돌린다(낮 묶음 재료 없음) — 옛 `phone_notice=send` 가 뜻하던 상태."""
    tracker.setting_set(conn, "notify.lane.log", "quiet")
    tracker.setting_set(conn, "notify.phone_notice", "send")


def _held(conn, kind, n, at, gate="notice"):
    for i in range(n):
        conn.execute("INSERT INTO notification(at,kind,title,gate) VALUES(?,?,?,?)",
                     (at, kind, f"{kind} {i}", gate))
    conn.commit()


def test_digest_fires_at_slot_with_counts(conn, emits):
    _held(conn, "merge", 3, at="2026-10-21T11:00:00")
    _held(conn, "chain_done", 1, at="2026-10-21T11:30:00")
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert len(emits) == 1
    e = emits[0]
    assert e["kind"] == "notice_digest" and e["title"] == "통지 4건" and e["prio"] == 2
    assert e["body"] == "머지 3 · 완주 1"
    assert e["url"].endswith("/notifications") and e["tags"] == ["mailbox"]


def test_digest_body_keeps_top_four_kinds(conn, emits):
    for k, n in (("merge", 5), ("chain_done", 4), ("watch_ok", 3), ("session_end", 2), ("push_resume", 1)):
        _held(conn, k, n, at="2026-10-21T11:00:00")
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert emits[0]["title"] == "통지 15건"
    assert emits[0]["body"].count(" · ") == 3 and "push" not in emits[0]["body"]


def test_digest_quiet_before_first_slot(conn, emits):
    _held(conn, "merge", 1, at="2026-10-21T09:00:00")
    tick.check_notice_digest(conn, now="2026-10-21T11:59:00", emit_fn=emits.append_kw)
    assert emits == []


def test_digest_catches_up_once(conn, emits):
    _held(conn, "merge", 1, at="2026-10-21T17:00:00")
    for t in ("2026-10-21T19:10:00", "2026-10-21T19:15:00"):
        tick.check_notice_digest(conn, now=t, emit_fn=emits.append_kw)
    assert len(emits) == 1


def test_digest_counts_only_since_last(conn, emits):
    _held(conn, "merge", 2, at="2026-10-21T11:00:00")
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    _held(conn, "merge", 1, at="2026-10-21T13:00:00")
    tick.check_notice_digest(conn, now="2026-10-21T18:00:00", emit_fn=emits.append_kw)
    assert [e["title"] for e in emits] == ["통지 2건", "통지 1건"]


def test_digest_empty_slot_sends_nothing_but_advances_since(conn, emits):
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert emits == []
    assert tracker.setting_get(conn, "notify.digest_since") == "2026-10-21T12:00:00"
    assert tracker.setting_get(conn, "notify.digest_last") == "2026-10-21T12:00"


def test_digest_off_when_send_or_empty(conn, emits):
    _held(conn, "merge", 1, at="2026-10-21T11:00:00")
    tracker.setting_set(conn, "notify.digest_at", "")
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert emits == []
    tracker.setting_set(conn, "notify.digest_at", "12:00")
    _to_phone(conn)
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert emits == []


def test_digest_uses_custom_slots(conn, emits):
    tracker.setting_set(conn, "notify.digest_at", "09:30")
    _held(conn, "merge", 1, at="2026-10-21T08:00:00")
    tick.check_notice_digest(conn, now="2026-10-21T09:29:00", emit_fn=emits.append_kw)
    assert emits == []
    tick.check_notice_digest(conn, now="2026-10-21T09:30:00", emit_fn=emits.append_kw)
    assert len(emits) == 1


def test_digest_ignores_requirement_rows_and_sent_rows(conn, emits):
    _held(conn, "merge_fail", 2, at="2026-10-21T11:00:00", gate="")
    _held(conn, "merge", 1, at="2026-10-21T11:00:00", gate="")
    _held(conn, "merge", 1, at="2026-10-21T11:00:00")
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert emits[0]["title"] == "통지 1건"


# ── 밤사이 묶음과 몫 나누기 ────────────────────────────────────────────────

def test_night_notice_is_in_day_digest_not_in_quiet_digest(conn, emits):
    """조용시간에 선 통지(gate=quiet)는 밤사이 건수에 안 들고 다음 낮 묶음에 든다."""
    _held(conn, "chain_done", 1, at="2026-10-21T02:00:00", gate="quiet")
    _held(conn, "merge_fail", 2, at="2026-10-21T03:00:00", gate="quiet")
    tracker.setting_set(conn, "notify.quiet_last", "1")
    tick.check_quiet_release(conn, now="2026-10-21T08:00:00", emit_fn=emits.append_kw)
    assert [e["title"] for e in emits] == ["밤사이 2건"]
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert [e["title"] for e in emits] == ["밤사이 2건", "통지 1건"]
    assert emits[1]["body"] == "완주 1"


def test_quiet_digest_silent_when_night_rows_were_all_notices(conn, emits):
    _held(conn, "chain_done", 2, at="2026-10-21T02:00:00", gate="quiet")
    tracker.setting_set(conn, "notify.quiet_last", "1")
    tick.check_quiet_release(conn, now="2026-10-21T08:00:00", emit_fn=emits.append_kw)
    assert emits == []


def test_slot_and_notice_hold_partition_by_gate(conn, emits):
    """gate=notice(낮 보류)와 gate=quiet 인 통지가 한 묶음에 섞여 세인다."""
    _held(conn, "merge", 2, at="2026-10-21T10:00:00")
    _held(conn, "session_end", 1, at="2026-10-21T01:00:00", gate="quiet")
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert emits[0]["title"] == "통지 3건"


@pytest.mark.parametrize("key, value, phone", [("notify.lane.log", "quiet", True), ("notify.digest_at", "", False)])
def test_night_notice_counts_in_quiet_digest_when_day_digest_is_off(conn, emits, key, value, phone):
    """낮 묶음이 안 돌면(기록을 폰에 보내거나 묶음 끔) 밤에 선 통지를 셀 곳은 밤사이 묶음뿐이다(최종 리뷰 M5) —
    빼면 그 행은 어느 묶음에도 안 든다. 묶음 끔 줄은 `lane.log=digest` 를 그대로 둬 `digest_at` 만이 묶음을 끈다."""
    if phone:
        _to_phone(conn)
    tracker.setting_set(conn, key, value)
    _held(conn, "chain_done", 1, at="2026-10-21T02:00:00", gate="quiet")
    _held(conn, "merge_fail", 2, at="2026-10-21T03:00:00", gate="quiet")
    tracker.setting_set(conn, "notify.quiet_last", "1")
    tick.check_quiet_release(conn, now="2026-10-21T08:00:00", emit_fn=emits.append_kw)
    assert [e["title"] for e in emits] == ["밤사이 3건"]


def test_digest_off_advances_since_so_resuming_hold_skips_stale_rows(conn, emits):
    """묶음이 쉬는 동안에도 `digest_since` 는 따라간다 — 보류로 되돌린 첫 칸이 쉬던 동안의 행(밤사이 묶음이 이미
    센 밤 통지)을 다시 쓸어 담지 않게."""
    _to_phone(conn)
    _held(conn, "chain_done", 1, at="2026-10-21T02:00:00", gate="quiet")
    tick.check_notice_digest(conn, now="2026-10-21T10:00:00", emit_fn=emits.append_kw)
    assert emits == [] and tracker.setting_get(conn, "notify.digest_since") == "2026-10-21T10:00:00"
    tracker.setting_set(conn, "notify.lane.log", "digest")
    tracker.setting_set(conn, "notify.phone_notice", "hold")
    _held(conn, "merge", 1, at="2026-10-21T11:00:00")
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert [e["title"] for e in emits] == ["통지 1건"] and emits[0]["body"] == "머지 1"


# ── 종류별 받는 방식(이슈 #1236) — 낮 묶음은 받는 방식이 「낮 묶음」인 종류를 다 센다 ─────────

def test_digest_counts_a_demand_kind_set_to_digest_incl_night_rows(conn, emits):
    """요구 종류(`spawn`)를 낮 묶음으로 돌리면 낮 보류 행도, 조용시간에 선 행도 낮 묶음에 든다 — 제목은 요구가 섞였으니
    「통지」가 아니라 「알림」이다."""
    tracker.setting_set(conn, "notify.deliver", "spawn=digest")
    _held(conn, "spawn", 2, at="2026-10-21T10:00:00")
    _held(conn, "spawn", 1, at="2026-10-21T02:00:00", gate="quiet")
    _held(conn, "merge", 1, at="2026-10-21T10:30:00")
    _held(conn, "merge_fail", 1, at="2026-10-21T02:00:00", gate="quiet")     # 이상 갈래는 낮 묶음이 아니다 — 안 센다
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert len(emits) == 1
    assert emits[0]["title"] == "알림 4건" and emits[0]["body"] == "판 밖 발사 3 · 머지 1"


def test_digest_runs_for_an_explicit_digest_kind_even_when_notices_are_sent(conn, emits):
    """기록 갈래를 폰에 보내도록 골라도 사람이 낮 묶음으로 고른 종류가 있으면 묶음은 돈다."""
    _to_phone(conn)
    tracker.setting_set(conn, "notify.deliver", "spawn=digest")
    _held(conn, "spawn", 1, at="2026-10-21T10:00:00")
    _held(conn, "chain_done", 1, at="2026-10-21T02:00:00", gate="quiet")   # 통지가 이제 폰에 간다 — 밤사이 몫
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert [(e["title"], e["body"]) for e in emits] == [("알림 1건", "판 밖 발사 1")]


def test_digest_where_leaves_out_kinds_overridden_away_from_digest(conn, emits):
    """기록 갈래가 낮 묶음이어도 사람이 종류에 소리를 골랐으면(덮어쓰기가 갈래보다 이긴다) 그 종류의 밤 행은 묶음 재료가 아니다."""
    tracker.setting_set(conn, "notify.deliver", ",".join(f"{k}=sound" for k in notify.NOTICE_KINDS))
    _held(conn, "merge", 1, at="2026-10-21T02:00:00", gate="quiet")
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert emits == [] and tracker.setting_get(conn, "notify.digest_since") == "2026-10-21T12:00:00"


def test_quiet_release_leaves_digest_kinds_to_the_day_digest(conn, emits):
    """밤사이 묶음은 낮 묶음이 도는 동안 낮 묶음 종류를 안 센다 — 통지라도 배너로 고른 종류는 밤사이 몫이다."""
    tracker.setting_set(conn, "notify.deliver", "spawn=digest,chain_done=banner")
    _held(conn, "spawn", 2, at="2026-10-21T02:00:00", gate="quiet")
    _held(conn, "merge", 1, at="2026-10-21T02:00:00", gate="quiet")
    _held(conn, "chain_done", 1, at="2026-10-21T02:00:00", gate="quiet")
    _held(conn, "merge_fail", 3, at="2026-10-21T03:00:00", gate="quiet")
    tracker.setting_set(conn, "notify.quiet_last", "1")
    tick.check_quiet_release(conn, now="2026-10-21T08:00:00", emit_fn=emits.append_kw)
    assert [e["title"] for e in emits] == ["밤사이 4건"]               # merge_fail 3 + chain_done 1


def test_quiet_release_counts_everything_when_day_digest_is_off(conn, emits):
    tracker.setting_set(conn, "notify.deliver", "spawn=digest")
    tracker.setting_set(conn, "notify.digest_at", "")
    _held(conn, "spawn", 2, at="2026-10-21T02:00:00", gate="quiet")
    _held(conn, "merge", 1, at="2026-10-21T02:00:00", gate="quiet")
    tracker.setting_set(conn, "notify.quiet_last", "1")
    tick.check_quiet_release(conn, now="2026-10-21T08:00:00", emit_fn=emits.append_kw)
    assert [e["title"] for e in emits] == ["밤사이 3건"]


# ── 요약이 묶은 갈래를 따른다(이슈 #20415 판 2) ────────────────────────────────────────────────────────

def test_digest_summary_follows_bundled_lane(conn, emits, monkeypatch):
    """결과 갈래를 낮 묶음으로 받게 하면 요약은 결과 갈래고, 결과 갈래 공장값(조용히) 방식으로 나간다 — 알림함만이 되지 않는다."""
    from helpers import capture_notes
    tracker.setting_set(conn, "notify.lane.log", "quiet")
    tracker.setting_set(conn, "notify.deliver", "report_done=digest")
    _held(conn, "report_done", 1, at="2026-10-21T11:00:00")
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert emits[-1]["kind"] == "notice_digest" and emits[-1]["lane"] == "result"
    sent = capture_notes(monkeypatch)
    tracker.setting_set(conn, "notify.digest_last", "")
    tracker.setting_set(conn, "notify.digest_since", "2026-10-21T00:00:00")
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00",
                             emit_fn=lambda **kw: notify.emit(now="2026-10-21T12:00:00", conn=conn, **kw))
    assert sent[-1]["lane"] == "result" and sent[-1]["mode"] == "quiet"


def test_digest_summary_takes_frontmost_lane(conn, emits):
    tracker.setting_set(conn, "notify.lane.result", "digest")
    _held(conn, "spawn", 1, at="2026-10-21T01:00:00", gate="quiet")        # 기록
    _held(conn, "report_done", 1, at="2026-10-21T01:30:00", gate="quiet")  # 결과
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert emits[-1]["title"] == "알림 2건" and emits[-1]["lane"] == "result"


def test_digest_summary_lane_for_todo_only_is_result(conn, emits, monkeypatch):
    monkeypatch.setattr(tick, "_todo_digest_line", lambda c, at: (2, "리포트 할 일 2건"))
    tick.check_notice_digest(conn, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
    assert emits[-1]["url"].endswith("/todos") and emits[-1]["lane"] == "result"


def test_quiet_release_skips_inbox_lane_rows(conn, emits):
    """밤사이 묶음은 `gate='quiet'` 행만 센다 — 알림함만 행(gate 'lane')은 세지 않고, 답 필요 행의 갈래가 요약을 따른다.
    (이 시험이 지키는 것은 요약 갈래다. `gate='lane'` 을 거르는 것은 `gate='quiet'` 조건 자체의 몫이다.)"""
    tracker.setting_set(conn, "notify.lane.log", "inbox")
    tracker.setting_set(conn, "notify.quiet_last", "1")
    _held(conn, "session_end", 2, at="2026-10-21T02:00:00", gate="lane")
    _held(conn, "decision", 1, at="2026-10-21T03:00:00", gate="quiet")
    tick.check_quiet_release(conn, now="2026-10-21T08:00:00", emit_fn=emits.append_kw)
    assert [e["title"] for e in emits] == ["밤사이 1건"] and emits[0]["lane"] == "ask"


def test_quiet_release_lane_is_frontmost_of_counted_rows(conn, emits):
    tracker.setting_set(conn, "notify.lane.log", "quiet")
    tracker.setting_set(conn, "notify.quiet_last", "1")
    _held(conn, "merge", 1, at="2026-10-21T02:00:00", gate="quiet")           # 기록
    _held(conn, "merge_fail", 1, at="2026-10-21T02:10:00", gate="quiet")      # 이상
    tick.check_quiet_release(conn, now="2026-10-21T08:00:00", emit_fn=emits.append_kw)
    assert emits[0]["title"] == "밤사이 2건" and emits[0]["lane"] == "alert"


def test_no_digest_material_under_factory(emits):
    """공장값(덮어쓰기 없음)에서 기록 갈래 행만 쌓이면(gate 'lane') 묶을 재료가 아니다 — 안 내고 `digest_since` 만 옮긴다."""
    c = tracker.connect()
    try:
        _held(c, "session_end", 2, at="2026-10-21T11:00:00", gate="lane")
        _held(c, "spawn", 1, at="2026-10-21T11:10:00", gate="lane")
        tick.check_notice_digest(c, now="2026-10-21T12:00:00", emit_fn=emits.append_kw)
        assert emits == [] and tracker.setting_get(c, "notify.digest_since") == "2026-10-21T12:00:00"
    finally:
        c.close()
