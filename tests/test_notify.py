import sqlite3

import pytest

import config
import notify
from helpers import _REAL_DISPATCH
from helpers import capture_notes
from helpers import notices_to_phone
import tracker


PREF = {"quiet_from": "22:00", "quiet_to": "07:30",
        "min_prio": 1, "mute_kinds": ()}


def test_quiet_wraps_midnight():
    start, end = 22 * 60, 7 * 60 + 30
    assert notify.in_quiet(23 * 60, start, end) is True
    assert notify.in_quiet(2 * 60, start, end) is True
    assert notify.in_quiet(12 * 60, start, end) is False


def test_quiet_boundaries_are_half_open():
    """시작 정각은 조용시간 안, 끝 정각은 밖 — 경계가 양쪽 다 안이면 하루가 겹친다."""
    start, end = 22 * 60, 7 * 60 + 30
    assert notify.in_quiet(start, start, end) is True
    assert notify.in_quiet(end, start, end) is False


def test_quiet_disabled_when_start_equals_end():
    """같은 값이면 '조용시간 없음'이다 — 24시간 창으로 읽으면 알림이 통째로 죽는다."""
    assert notify.in_quiet(3 * 60, 60, 60) is False


def test_gate_quiet_and_urgent_pierce():
    assert notify.gate_of("batch", 4, "23:00", PREF) == "quiet"
    assert notify.gate_of("batch", 5, "23:00", PREF) == ""
    assert notify.gate_of("batch", 4, "12:00", PREF) == ""


def test_gate_mute_and_minprio_are_not_pierced_by_urgent():
    """사람이 명시적으로 끈 것은 urgent 도 못 뚫는다(조용시간과 다른 축)."""
    muted = dict(PREF, mute_kinds=("batch",))
    assert notify.gate_of("batch", 5, "12:00", muted) == "mute"
    strict = dict(PREF, min_prio=4)
    assert notify.gate_of("batch", 3, "12:00", strict) == "minprio"


def test_gate_falls_back_on_broken_pref():
    """설정 오류가 알림을 통째로 끊으면 안 된다 — 기본값으로 떨어진다."""
    broken = {"quiet_from": "25:99", "quiet_to": "", "min_prio": "많이",
              "mute_kinds": ()}
    assert notify.gate_of("batch", 3, "12:00", broken) == ""


def test_emit_stores_and_sends(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()      # `batch`(중요도 3)는 기록 갈래 — 공장값 알림함만이면 안 나간다(#20415 판 2)
    conn = tracker.connect()
    try:
        assert notify.emit("batch", "배치 실패", body="x", url="/batch",
                           now="2026-08-21T12:00:00", conn=conn) is True
        row = conn.execute("SELECT * FROM notification").fetchone()
        assert row["kind"] == "batch" and row["gate"] == "" and row["sent"] == 1
        assert row["read_at"] is None
        assert len(sent) == 1
        # 꼴 손질(판 3) — 발송 note 의 제목·본문은 표준 꼴이고, 원장 행은 호출부가 준 그대로다
        assert row["title"] == "배치 실패" and row["body"] == "x"
        assert sent[0] == {"kind": "batch", "title": "기록 · 배치 실패", "body": "x\n→ 배치", "shaped": True,
                           "url": "/batch", "prio": 3, "tags": [], "seq": f"n{row['id']}",
                           "cls": "info", "slot": f"i{row['id']}",       # 갈래·표지(이슈 #20072)
                           "lane": "log", "mode": "quiet"}               # 관심사 갈래·받는 방식(#20415 판 2)
    finally:
        conn.close()


def test_emit_stores_blocked_alert_without_sending(monkeypatch):
    """막힌 알림도 원장엔 남는다 — '왜 안 왔나'의 답이 화면에 있어야 한다."""
    sent = capture_notes(monkeypatch)
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.mute_kinds", "batch")
        assert notify.emit("batch", "배치 실패", now="2026-08-21T12:00:00",
                           conn=conn) is False
        row = conn.execute("SELECT * FROM notification").fetchone()
        assert row["gate"] == "mute" and row["sent"] == 0
        assert sent == []
    finally:
        conn.close()


def test_emit_dedup_suppresses_second(monkeypatch):
    sent = capture_notes(monkeypatch)
    conn = tracker.connect()
    try:
        notify.emit("cal_soon", "회의", dedup="cal:abc", conn=conn)
        notify.emit("cal_soon", "회의", dedup="cal:abc", conn=conn)
        rows = conn.execute(
            "SELECT gate FROM notification ORDER BY id").fetchall()
        assert [r["gate"] for r in rows] == ["", "dedup"]
        assert len(sent) == 1
    finally:
        conn.close()


def test_emit_empty_dedup_key_is_not_checked(monkeypatch):
    capture_notes(monkeypatch)
    notices_to_phone()
    conn = tracker.connect()
    try:
        notify.emit("batch", "a", conn=conn)
        notify.emit("batch", "b", conn=conn)
        gates = [r["gate"] for r in conn.execute(
            "SELECT gate FROM notification ORDER BY id")]
        assert gates == ["", ""]
    finally:
        conn.close()


def test_emit_sends_even_when_ledger_write_fails(monkeypatch):
    """원장 때문에 알림이 끊기면 이 판은 개악이다 — 적재 실패해도 발송한다."""
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    monkeypatch.setattr(notify, "_store",
                        lambda *a, **kw: (_ for _ in ()).throw(
                            sqlite3.OperationalError("disk I/O error")))
    assert notify.emit("batch", "배치 실패") is True
    assert len(sent) == 1


def test_emit_never_raises(monkeypatch):
    def boom(note):
        raise RuntimeError("발송처 폭발")
    # 예외를 삼키는 자리는 `_dispatch` 자체다 — 실물을 되돌리고 발송처 표만 가짜로 바꾼다.
    monkeypatch.setattr(notify, "_dispatch", _REAL_DISPATCH)
    monkeypatch.setattr(notify, "_SINKS", {"boom": boom})
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "boom")
    assert notify.emit("batch", "배치 실패") is False


def test_unknown_kind_is_demoted_not_dropped(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()      # 주소·이슈 없는 `other` 는 기록 갈래다
    conn = tracker.connect()
    try:
        assert notify.emit("오타난종류", "제목", conn=conn) is True
        row = conn.execute("SELECT kind FROM notification").fetchone()
        assert row["kind"] == "other"
        assert len(sent) == 1
    finally:
        conn.close()


def test_prune_drops_old_rows_regardless_of_read_state():
    conn = tracker.connect()
    try:
        conn.execute(
            "INSERT INTO notification(at,kind,title) VALUES(?,?,?)",
            ("2026-01-01T00:00:00", "batch", "옛날"))
        conn.execute(
            "INSERT INTO notification(at,kind,title) VALUES(?,?,?)",
            ("2026-08-21T00:00:00", "batch", "최근"))
        conn.commit()
        assert notify.prune(conn, days=30, now="2026-08-21T12:00:00") == 1
        left = [r["title"] for r in conn.execute(
            "SELECT title FROM notification")]
        assert left == ["최근"]
    finally:
        conn.close()


def test_dedup_does_not_block_retry_after_send_failure(monkeypatch):
    """발송이 실패한 알림은 '이미 알렸다'가 아니다 — 다음 tick 이 다시 시도한다.

    ntfy 가 잠깐 죽은 사이의 알림이 dedup 에 걸려 통째로 사라지는 길을 막는다."""
    capture_notes(monkeypatch, ok=False)
    conn = tracker.connect()
    try:
        assert notify.emit("cal_soon", "회의", dedup="cal:z",
                           now="2026-08-21T12:00:00", conn=conn) is False
        capture_notes(monkeypatch)
        assert notify.emit("cal_soon", "회의", dedup="cal:z",
                           now="2026-08-21T12:05:00", conn=conn) is True
        gates = [r["gate"] for r in conn.execute(
            "SELECT gate FROM notification ORDER BY id")]
        assert gates == ["", ""]        # 둘 다 통과 — 두 번째가 dedup 이면 회귀
    finally:
        conn.close()


def test_dedup_counts_gated_rows(monkeypatch):
    """게이트에 막힌 행은 dedup 에 센다 — 사람이 그렇게 정한 것이라 재시도 대상이 아니다.

    `dedup_sent_only` 를 안 넘기는 모든 호출부의 기본 계약이다 — G1 I-2 의
    opt-in 은 이 기본을 안 바꾼다(아래 test_dedup_sent_only_ignores_gated_rows)."""
    capture_notes(monkeypatch)
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.mute_kinds", "cal_soon")
        notify.emit("cal_soon", "회의", dedup="cal:m",
                    now="2026-08-21T12:00:00", conn=conn)
        tracker.setting_set(conn, "notify.mute_kinds", "")
        notify.emit("cal_soon", "회의", dedup="cal:m",
                    now="2026-08-21T12:05:00", conn=conn)
        gates = [r["gate"] for r in conn.execute(
            "SELECT gate FROM notification ORDER BY id")]
        assert gates == ["mute", "dedup"]
    finally:
        conn.close()


def test_dedup_sent_only_ignores_gated_rows(monkeypatch):
    """`dedup_sent_only=True` 는 sent=1 행만 '이미 알렸다'로 센다 — 게이트에만
    막힌 이전 시도(뮤트든 조용시간이든)는 dedup 후보에서 빠진다(G1 I-2,
    briefing._cmd_publish 용 opt-in). 위 test_dedup_counts_gated_rows 와
    같은 시나리오를 opt-in 켜고 돌려 결과가 반대임을 보인다."""
    capture_notes(monkeypatch)
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.mute_kinds", "cal_soon")
        notify.emit_detail("cal_soon", "회의", dedup="cal:m",
                           now="2026-08-21T12:00:00", conn=conn,
                           dedup_sent_only=True)
        tracker.setting_set(conn, "notify.mute_kinds", "")
        sent, gate = notify.emit_detail("cal_soon", "회의", dedup="cal:m",
                                        now="2026-08-21T12:05:00", conn=conn,
                                        dedup_sent_only=True)
        assert (sent, gate) == (True, "")
        gates = [r["gate"] for r in conn.execute(
            "SELECT gate FROM notification ORDER BY id")]
        assert gates == ["mute", ""]
    finally:
        conn.close()


# ── 막힘 ≠ 실패 (독립 리뷰 I1·I2) ───────────────────────────────────────

def test_emit_detail_separates_gated_from_failed(monkeypatch):
    """호출부는 '사람이 껐다'와 'ntfy 가 죽었다'를 갈라야 한다.

    둘을 False 하나로 뭉개면 ① 재시도 루프가 조용시간마다 헛돌고
    ② 사용자가 끈 알림이 systemd 유닛 실패로 둔갑한다."""
    capture_notes(monkeypatch)
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.mute_kinds", "batch")
        sent, gate = notify.emit_detail("batch", "막힘",
                                        now="2026-08-21T12:00:00", conn=conn)
        assert (sent, gate) == (False, "mute")

        tracker.setting_set(conn, "notify.mute_kinds", "")
        notices_to_phone()
        capture_notes(monkeypatch, ok=False)
        sent, gate = notify.emit_detail("batch", "불통",
                                        now="2026-08-21T12:01:00", conn=conn)
        assert (sent, gate) == (False, "")      # 게이트는 통과, 발송이 실패
    finally:
        conn.close()


def test_emit_detail_reports_ok(monkeypatch):
    capture_notes(monkeypatch)
    notices_to_phone()
    assert notify.emit_detail("batch", "정상") == (True, "")


def test_suppress_stores_reason_instead_of_sending(monkeypatch):
    """겹침 억제도 원장에 남는다 — '왜 안 왔나'의 답이 화면에 있어야 한다."""
    sent = capture_notes(monkeypatch)
    conn = tracker.connect()
    try:
        assert notify.emit("session_end", "종료", suppress="superseded",
                           now="2026-08-21T12:00:00", conn=conn) is False
        row = conn.execute("SELECT gate,sent FROM notification").fetchone()
        assert row["gate"] == "superseded" and row["sent"] == 0
        assert sent == []
    finally:
        conn.close()


def test_gate_reason_beats_dedup_in_the_ledger(monkeypatch):
    """음소거한 종류의 두 번째 발생은 '중복'이 아니라 '음소거'로 남아야 한다 —
    사유가 뒤바뀌면 사람이 엉뚱한 설정을 고친다."""
    capture_notes(monkeypatch)
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.mute_kinds", "batch")
        notify.emit("batch", "1", dedup="d:1", now="2026-08-21T12:00:00",
                    conn=conn)
        notify.emit("batch", "2", dedup="d:1", now="2026-08-21T12:01:00",
                    conn=conn)
        gates = [r["gate"] for r in conn.execute(
            "SELECT gate FROM notification ORDER BY id")]
        assert gates == ["mute", "mute"]
    finally:
        conn.close()


# ── 통지 ≠ 요구: 배지는 '사람이 할 일'만 센다 (이슈 #534) ───────────────
#
# 2026-09-12 평가 실측: 읽힘률이 W33 68건·미확인 0% → W36 402건·미확인 99%
# 로 무너졌는데도 홈 배지는 "미확인 596건"을 내밀고 있었다 — **읽을 수 없는
# 양을 읽으라고 요구하는 배지**는 사람을 배지 전체에서 떠나보낸다.
# 2026-09-13 라이브 실측: 596 = 통지 292 + 요구 304, 그중 `merge` 혼자 188.
#
# #534 는 알림함과 배지만 갈랐고, #1231 이 폰 발송도 가른다(통지는 원장에만
# 남고 폰엔 안 간다 — 아래 「폰 발송 거르기」 절). 그래도 gate_of 는 갈래를
# 모른다 — 보류는 emit_detail 개인 갈래 한 자리이고, 아래 gate_of 그물이 그
# 경계의 파수꾼이다.

NOTICE_SET = ("merge", "session_end", "watch_ok", "chain_done",
              "push_resume", "merge_resume", "decision_resume",
              "acct_switch", "limit_wake")      # 계정 자동 전환·깨우기(이슈 #20275) — 알림 자체로 끝나는 통지


def test_the_notice_kinds_are_notices():
    for kind in NOTICE_SET:
        assert notify.is_notice(kind) is True, kind
    assert set(notify.NOTICE_KINDS) == set(NOTICE_SET)


def test_every_other_known_kind_is_a_demand():
    for kind in notify.KINDS:
        if kind in NOTICE_SET:
            continue
        assert notify.is_notice(kind) is False, kind


def test_unknown_kind_defaults_to_demand():
    """아무도 분류 안 한 종류는 **배지에 남는다**(fail-safe).

    모르는 것을 조용히 통지로 치우면, 새 kind 가 생긴 날 그 알림은 배지에도
    기본 목록에도 안 뜬다 — 사라진 줄도 모르는 소실이 이 판이 막으려는 것이다."""
    assert notify.is_notice("아직_없는_종류") is False
    assert notify.is_notice("") is False
    assert notify.is_notice(None) is False


def test_unread_count_counts_demands_only():
    conn = tracker.connect()
    try:
        notify.emit("merge", "머지 끝", now="2026-09-13T12:00:00", conn=conn)
        notify.emit("decision", "답이 필요", now="2026-09-13T12:01:00", conn=conn)
        assert notify.unread_count(conn) == 1
        assert notify.unread_count(conn, notice=True) == 1
    finally:
        conn.close()


def test_unknown_kind_still_lands_in_the_badge():
    """모르는 종류는 other 로 강등되고 other 는 요구다 — 배지에서 안 사라진다."""
    conn = tracker.connect()
    try:
        notify.emit("아직_없는_종류", "제목", now="2026-09-13T12:00:00", conn=conn)
        assert notify.unread_count(conn) == 1
    finally:
        conn.close()


def test_two_classes_partition_the_unread():
    """요구 + 통지 = 미확인 전체. 어느 쪽 SQL 이 한 종류를 흘리면 여기서 깨진다 —
    배지와 화면이 서로 다른 셈을 하면 "304건인데 목록엔 292건"이 된다."""
    conn = tracker.connect()
    try:
        for i, kind in enumerate(notify.KINDS):
            notify.emit(kind, kind, now=f"2026-09-13T12:{i:02d}:00", conn=conn)
        total = conn.execute("SELECT COUNT(*) n FROM notification"
                             " WHERE read_at IS NULL").fetchone()["n"]
        assert total == len(notify.KINDS)
        assert (notify.unread_count(conn)
                + notify.unread_count(conn, notice=True)) == total
    finally:
        conn.close()


def test_notice_rows_are_still_stored_but_kept_off_phone(monkeypatch):
    """**폰에 안 보낼 뿐 지우지 않는다.** 통지도 원장에 그대로 쌓이고(미확인으로)
    사유가 남는다 — 기록 갈래는 공장값 알림함만이라 `lane`, 계정 종류는 갈래 밖이라 옛 `notice`(#20415 판 2).
    지우면 낮 묶음이 셀 것도, 이 결정을 되돌릴 증거도 함께 사라진다."""
    sent = capture_notes(monkeypatch)
    conn = tracker.connect()
    try:
        for i, kind in enumerate(notify.NOTICE_KINDS):
            want = "notice" if kind in notify.ACCT_KINDS else "lane"
            assert notify.emit_detail(kind, f"{kind} 소식",
                                      now=f"2026-09-13T12:{i:02d}:00",
                                      conn=conn) == (False, want)
        rows = [dict(r) for r in conn.execute(
            "SELECT kind,gate,sent,read_at FROM notification ORDER BY id")]
        assert [r["kind"] for r in rows] == list(notify.NOTICE_KINDS)
        assert all(r["gate"] == ("notice" if r["kind"] in notify.ACCT_KINDS else "lane") and r["sent"] == 0
                   and r["read_at"] is None for r in rows)
        assert sent == []
    finally:
        conn.close()


def test_gate_of_is_blind_to_the_notice_class():
    """게이트는 **폰 발송** 축이다 — 갈래를 도입해도 한 줄도 안 바뀐다.

    "안 보내기"와 "다른 곳으로 보내기"를 섞으면, 알림함을 정리하려던 판이
    폰 알림을 조용히 죽인다."""
    for kind in notify.NOTICE_KINDS:
        assert notify.gate_of(kind, 4, "23:00", PREF) == "quiet"
        assert notify.gate_of(kind, 5, "23:00", PREF) == ""
        assert notify.gate_of(kind, 3, "12:00", PREF) == ""
        assert notify.gate_of(kind, 5, "12:00",
                              dict(PREF, mute_kinds=(kind,))) == "mute"
        assert notify.gate_of(kind, 3, "12:00",
                              dict(PREF, min_prio=4)) == "minprio"


def test_recent_splits_by_class():
    conn = tracker.connect()
    try:
        notify.emit("merge", "머지 끝", now="2026-09-13T12:00:00", conn=conn)
        notify.emit("decision", "답이 필요", now="2026-09-13T12:01:00", conn=conn)
        assert [r["kind"] for r in
                notify.recent(conn, notice=False)] == ["decision"]
        assert [r["kind"] for r in notify.recent(conn, notice=True)] == ["merge"]
        assert len(notify.recent(conn)) == 2      # 안 가리면 둘 다
    finally:
        conn.close()


def test_a_kind_nobody_classified_is_counted_by_the_badge_sql():
    """emit 의 other 강등을 건너뛴 행으로 **SQL 자체의 fail-safe** 를 잰다.

    요구를 `kind IN (요구목록)` 으로 적으면 목록 밖 종류가 배지에서도 통지
    묶음에서도 조용히 사라진다 — `NOT IN (통지목록)` 이어야 하는 이유다."""
    conn = tracker.connect()
    try:
        conn.execute("INSERT INTO notification(at,kind,title)"
                     " VALUES('2026-09-13T12:00:00','내일_생길_종류','제목')")
        conn.commit()
        assert notify.unread_count(conn) == 1
        assert notify.unread_count(conn, notice=True) == 0
        assert [r["kind"] for r in notify.recent(conn, notice=False)] \
            == ["내일_생길_종류"]
    finally:
        conn.close()


# ── 폰 발송 거르기 둘: 통지 보류·몰림 (이슈 #1231) ─────────────────────────
#
# 평일 폰 알림 ~141건 중 사람이 할 일이 남은 것은 ~32% 였다. 통지는 원장에만
# 남기고(`notice`), 같은 이슈 알림이 방금 닿았으면 10분 안의 다음 것은 안 울린다
# (`burst`). 둘 다 원장 행은 남는다 — "왜 안 왔나"의 답이 화면에 있어야 한다.

@pytest.fixture
def sent(monkeypatch):
    return capture_notes(monkeypatch)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def test_log_kind_is_inbox_only_by_default(conn, sent):
    """기록 갈래 공장값은 알림함만이다(#20415 판 2 — 옛 「통지는 낮 묶음 보류」 `notice` 를 갈음)."""
    ok, gate = notify.emit_detail("chain_done", "완주", now="2026-10-21T10:00:00", conn=conn)
    assert (ok, gate) == (False, "lane") and sent == []
    assert conn.execute("SELECT gate FROM notification").fetchone()[0] == "lane"


def test_notice_send_pref_restores_phone(conn, sent):
    tracker.setting_set(conn, "notify.phone_notice", "send")
    assert notify.emit_detail("merge", "머지", now="2026-10-21T10:00:00", conn=conn) == (True, "")
    assert len(sent) == 1


def test_resume_kinds_are_notices():
    for k in ("push_resume", "merge_resume", "decision_resume"):
        assert notify.is_notice(k)
    for k in ("dep_unblocked", "next_round", "spawn", "merge_fail", "notice_digest"):
        assert not notify.is_notice(k)


def test_new_kinds_are_known():
    """KINDS 에 없으면 other 로 강등돼 몰림 키(url)를 엉뚱하게 탄다."""
    assert "merge_fail" in notify.KINDS and "notice_digest" in notify.KINDS


def test_burst_same_issue_within_10min(conn, sent):
    a = notify.emit_detail("decision", "결정1", issue_id=7, prio=4, now="2026-10-21T10:00:00", conn=conn)
    b = notify.emit_detail("blocked", "막힘", issue_id=7, prio=4, now="2026-10-21T10:09:00", conn=conn)
    c = notify.emit_detail("decision", "결정2", issue_id=7, prio=4, now="2026-10-21T10:11:00", conn=conn)
    assert a == (True, "") and b == (True, "burst") and c == (True, "")
    assert len(sent) == 2
    assert [r[0] for r in conn.execute("SELECT gate FROM notification ORDER BY id")] \
        == ["", "burst", ""]


def test_burst_other_keys_on_url(conn, sent):
    notify.emit_detail("other", "리포트", url="https://x/r/1", now="2026-10-21T10:00:00", conn=conn)
    assert notify.emit_detail("other", "🔗 링크", url="https://x/r/1", now="2026-10-21T10:01:00", conn=conn) == (True, "burst")
    assert notify.emit_detail("other", "다른 것", url="https://x/r/2", now="2026-10-21T10:01:00", conn=conn) == (True, "")


def test_burst_needs_a_key(conn, sent):
    """이슈도 없고 other 도 아니면(또는 other 인데 주소가 없으면) 몰림 키가 없다 —
    빈 값끼리 묶으면 무관한 알림 둘이 서로를 삼킨다."""
    notices_to_phone()      # `batch`(3)·주소 없는 `other` 는 기록 갈래다
    notify.emit_detail("batch", "배치1", now="2026-10-21T10:00:00", conn=conn)
    assert notify.emit_detail("batch", "배치2", now="2026-10-21T10:01:00", conn=conn) == (True, "")
    notify.emit_detail("other", "주소 없음1", now="2026-10-21T10:00:00", conn=conn)
    assert notify.emit_detail("other", "주소 없음2", now="2026-10-21T10:01:00", conn=conn) == (True, "")


def test_burst_skips_watch_fail_and_urgent(conn, sent):
    notices_to_phone()      # `launch_blocked` 는 기록 갈래다
    notify.emit_detail("decision", "결정", issue_id=7, prio=4, now="2026-10-21T10:00:00", conn=conn)
    assert notify.emit_detail("launch_blocked", "급함", issue_id=7, prio=5, now="2026-10-21T10:01:00", conn=conn) == (True, "")
    notify.emit_detail("watch_fail", "wg", prio=4, url="https://x/infra", now="2026-10-21T10:00:00", conn=conn)
    assert notify.emit_detail("watch_fail", "disk", prio=4, url="https://x/infra", now="2026-10-21T10:01:00", conn=conn) == (True, "")


def test_burst_skips_notices_sent_by_pref(conn, sent):
    """통지를 폰에 보내기로 되돌려도 통지는 몰림에 안 건다."""
    tracker.setting_set(conn, "notify.phone_notice", "send")
    notify.emit_detail("decision", "결정", issue_id=7, prio=4, now="2026-10-21T10:00:00", conn=conn)
    assert notify.emit_detail("chain_done", "완주", issue_id=7, now="2026-10-21T10:01:00", conn=conn) == (True, "")


def test_burst_does_not_count_sent_notices(conn, sent):
    """통지를 폰에 보내기로 되돌렸을 때 먼저 닿은 통지가 같은 이슈의 요구를 삼키면 안 된다 —
    머지 완료 통보 뒤 10분 안의 결정 요청이 폰에 안 오게 된다."""
    tracker.setting_set(conn, "notify.phone_notice", "send")
    assert notify.emit_detail("merge", "머지 완료", issue_id=7, now="2026-10-21T10:00:00", conn=conn) == (True, "")
    assert notify.emit_detail("decision", "결정", issue_id=7, prio=4, now="2026-10-21T10:01:00", conn=conn) == (True, "")
    assert len(sent) == 2


def test_burst_does_not_swallow_a_higher_prio(conn, sent):
    """먼저 닿은 알림보다 중요도가 높은 것은 몰림에 안 묶는다(최종 리뷰 I2) — 발사 알림(3) 뒤 3분의 막힘(4)이
    삼켜지면 소리만 난 알림 하나로 사람이 답할 일을 놓친다."""
    notices_to_phone()      # `spawn` 은 기록 갈래다
    assert notify.emit_detail("spawn", "발사", issue_id=7, prio=3, now="2026-10-21T10:00:00", conn=conn) == (True, "")
    assert notify.emit_detail("blocked", "막힘", issue_id=7, prio=4, now="2026-10-21T10:03:00", conn=conn) == (True, "")
    assert len(sent) == 2


def test_burst_still_folds_equal_or_lower_prio(conn, sent):
    notices_to_phone()      # `launch_blocked`·`next_round` 는 기록 갈래다
    notify.emit_detail("decision", "결정1", issue_id=7, prio=4, now="2026-10-21T10:00:00", conn=conn)
    assert notify.emit_detail("decision", "결정2", issue_id=7, prio=4, now="2026-10-21T10:01:00", conn=conn) == (True, "burst")
    notify.emit_detail("launch_blocked", "차단", issue_id=8, prio=4, now="2026-10-21T10:00:00", conn=conn)
    assert notify.emit_detail("next_round", "다음 판", issue_id=8, prio=3, now="2026-10-21T10:02:00", conn=conn) == (True, "burst")
    assert len(sent) == 2


def test_burst_ignores_unsent_rows(conn, sent):
    notify.emit_detail("decision", "밤", issue_id=7, prio=4, now="2026-10-22T07:25:00", conn=conn)   # quiet(~07:30)
    assert notify.emit_detail("decision", "아침", issue_id=7, prio=4, now="2026-10-22T07:31:00", conn=conn) == (True, "")


def test_quiet_beats_burst(conn, sent):
    notify.emit_detail("decision", "1", issue_id=7, prio=4, now="2026-10-21T21:55:00", conn=conn)
    assert notify.emit_detail("decision", "2", issue_id=7, prio=4, now="2026-10-21T22:01:00", conn=conn) == (False, "quiet")


def test_load_pref_digest_at_parses_and_drops_bad(conn):
    tracker.setting_set(conn, "notify.digest_at", "18:00, 25:00,12:30,,x")
    assert notify.load_pref(conn)["digest_at"] == ("12:30", "18:00")
    tracker.setting_set(conn, "notify.phone_notice", "weird")
    assert notify.load_pref(conn)["phone_notice"] == "hold"


def test_load_pref_digest_at_default_and_empty(conn):
    """설정이 **없으면** 기본 두 칸, **빈 문자열이면** 묶음 끔(빈 튜플) — 둘을 같은
    `""` 로 뭉치면 끈 사람의 묶음이 기본값으로 되살아난다."""
    p = notify.load_pref(conn)
    assert p["digest_at"] == ("12:00", "18:00") and p["phone_notice"] == "hold"
    tracker.setting_set(conn, "notify.digest_at", "")
    assert notify.load_pref(conn)["digest_at"] == ()
    tracker.setting_set(conn, "notify.phone_notice", "send")
    assert notify.load_pref(conn)["phone_notice"] == "send"


def test_parse_digest_at_is_strict_hhmm():
    """설정 폼(Task 3)이 같은 파서로 정규화한다 — `9:5` 는 HH:MM 이 아니라 버린다."""
    assert notify.parse_digest_at("18:00,9:5,bad") == ("18:00",)
    assert notify.parse_digest_at(" 07:00 ,07:00,23:59,24:00") == ("07:00", "23:59")
    assert notify.parse_digest_at("") == ()


def test_acct_switch_failure_is_a_demand():
    """계정 자동 전환 실패·하루 상한은 **요구**다 — 통지(`acct_switch`)면 기본 설정에서 폰에도 배지에도 안 가, 사람이 자동
    전환이 도는 줄 알고 세션이 선다(이슈 #20275 최종 리뷰 I4)."""
    import notifications
    assert "acct_switch_fail" in notify.KINDS
    assert notify.is_notice("acct_switch_fail") is False
    assert notifications.KIND_LABEL["acct_switch_fail"] == "계정 전환 실패"
    assert notifications.KNOWN_PRIO["acct_switch_fail"] == 4


# ── 모든 note 에 주소(이슈 #20415 판 1) ───────────────────────────────────

BASE = config.OPS_SVC_BASE.rstrip("/")


def test_note_url_keeps_given():
    assert notify.note_url("other", "https://x/y", 7, 3) == ("https://x/y", False)


def test_note_url_issue_first():
    assert notify.note_url("watch_fail", "", 7, 12) == (f"{BASE}/issues/12", True)


def test_note_url_default_place():
    assert notify.note_url("watch_fail", "", 7, None) == (f"{BASE}/infra/check", False)
    assert notify.note_url("batch", "", 7, None) == (f"{BASE}/batch", False)


def test_note_url_falls_back_to_ledger_row():
    assert notify.note_url("other", "", 41, None) == (f"{BASE}/notifications#n41", False)


def test_note_url_no_row_no_issue():
    assert notify.note_url("notice_digest", "", None, None) == (f"{BASE}/notifications", False)


@pytest.mark.parametrize("kind", ["other", "batch", "watch_fail", "report_ask"])
def test_emitted_note_always_has_url(monkeypatch, kind):
    """주소·이슈 없이 낸 알림도 note 에 주소가 실린다 — 누르면 첫 화면이 열리지 않는다."""
    sent = capture_notes(monkeypatch)
    notices_to_phone()      # 주소 없는 `other`·`batch`(3)는 기록 갈래다
    notify.emit_detail(kind, "주소 없는 알림", prio=3, dedup="url-" + kind)
    assert sent, "발송처에 안 닿았다"
    url = sent[0]["url"]
    assert url.startswith(BASE) and url and not url.endswith(BASE + "/")
    assert "url_auto" not in sent[0]
