import pytest

import claude_run
import tracker
import tick


def test_ended_transitions_basic():
    prev = {"aaa": "running", "bbb": "blocked"}
    cur = {"aaa": "running"}
    assert claude_run.ended_transitions(prev, cur) == ["bbb"]


def test_ended_transitions_empty_current_is_ignored():
    """에이전트 데몬 재시작이면 목록이 한 주기 빈다 — 전원 종료 오탐은 알림 폭탄."""
    prev = {"aaa": "running", "bbb": "running"}
    assert claude_run.ended_transitions(prev, {}) == []


def test_ended_transitions_from_empty_prev():
    """첫 주기(prev 없음)엔 종료가 있을 수 없다."""
    assert claude_run.ended_transitions({}, {"aaa": "running"}) == []


def test_check_agents_saves_snapshot_once(tmp_path, monkeypatch):
    """전이 2종을 한 번에 뽑고 저장은 1회 — 두 검사가 따로 쓰면 전이가 유실된다."""
    path = str(tmp_path / "agents.json")
    saves = []
    real_save = tick.state.save
    monkeypatch.setattr(tick.state, "save",
                        lambda p, d: saves.append(d) or real_save(p, d))
    emitted = []

    tick.check_agents(lambda: [{"id": "aaa", "state": "running"}], path,
                      lambda ids: [], emit_fn=lambda **kw: emitted.append(kw))
    tick.check_agents(lambda: [{"id": "aaa", "state": "blocked"}], path,
                      lambda ids: [{"bg_id": "aaa", "issue_id": 1,
                                    "title": "t"}] if ids else [],
                      emit_fn=lambda **kw: emitted.append(kw))
    assert len(saves) == 2          # tick 당 1회
    assert [e["kind"] for e in emitted] == ["blocked"]


def test_check_agents_emits_session_end(tmp_path):
    path = str(tmp_path / "agents.json")
    emitted = []
    tick.check_agents(lambda: [{"id": "aaa", "state": "running"}], path,
                      lambda ids: [], emit_fn=lambda **kw: emitted.append(kw))
    tick.check_agents(lambda: [{"id": "zzz", "state": "running"}], path,
                      lambda ids: [{"bg_id": "aaa", "issue_id": 7,
                                    "title": "일곱"}] if ids else [],
                      emit_fn=lambda **kw: emitted.append(kw))
    ends = [e for e in emitted if e["kind"] == "session_end"]
    assert len(ends) == 1 and ends[0]["issue_id"] == 7


def test_check_agents_collect_failure_keeps_snapshot(tmp_path):
    """수집 실패는 스냅샷을 갱신하지 않는다 — 복귀 주기의 전이 오탐 방지."""
    path = str(tmp_path / "agents.json")
    tick.check_agents(lambda: [{"id": "aaa", "state": "running"}], path,
                      lambda ids: [], emit_fn=lambda **kw: None)
    before = open(path, encoding="utf-8").read()

    def boom():
        raise RuntimeError("ssh 끊김")
    emitted = []
    tick.check_agents(boom, path, lambda ids: [],
                      emit_fn=lambda **kw: emitted.append(kw))
    assert emitted == []
    assert open(path, encoding="utf-8").read() == before


def test_check_agents_skips_end_when_issue_just_closed(tmp_path, monkeypatch):
    """이슈가 방금 닫혔으면 완주 알림이 대신 갔다 — 종료 알림을 겹쳐 내지 않는다."""
    path = str(tmp_path / "agents.json")
    monkeypatch.setattr(tick, "_superseded_by_close",
                        lambda iid, now=None: True)
    tick.check_agents(lambda: [{"id": "aaa", "state": "running"}], path,
                      lambda ids: [], emit_fn=lambda **kw: None)
    emitted = []
    tick.check_agents(lambda: [{"id": "zzz", "state": "running"}], path,
                      lambda ids: [{"bg_id": "aaa", "issue_id": 7,
                                    "title": "일곱"}] if ids else [],
                      emit_fn=lambda **kw: emitted.append(kw))
    # 보내지는 않되 **원장엔 사유를 남긴다** — 그냥 건너뛰면 "왜 종료
    # 알림이 안 왔나"의 답이 아무 데도 없다(독립 리뷰 I3).
    assert [e["kind"] for e in emitted] == ["session_end"]
    assert emitted[0]["suppress"] == "superseded"


def test_recently_closed_window():
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "닫힌 이슈", size="M")
        tracker.update(conn, iid, state="done")
        assert tracker.recently_closed(conn, iid, "2000-01-01T00:00:00") is True
        assert tracker.recently_closed(conn, iid, "2999-01-01T00:00:00") is False
    finally:
        conn.close()


def test_recently_closed_false_for_open_issue():
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "열린 이슈", size="M")
        assert tracker.recently_closed(conn, iid, "2000-01-01T00:00:00") is False
    finally:
        conn.close()


# ── 조용시간 해제 digest ─────────────────────────────────────────────────

def _quiet_rows(conn, n, gate="quiet"):
    for i in range(n):
        conn.execute(
            "INSERT INTO notification(at,kind,title,gate) VALUES(?,?,?,?)",
            (f"2026-08-21T0{i}:00:00", "batch", f"밤 {i}", gate))
    conn.commit()


def test_quiet_release_digest_counts_suppressed():
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.quiet_last", "1")
        _quiet_rows(conn, 3)
        emitted = []
        tick.check_quiet_release(conn, now="2026-08-21T08:00:00",
                                 emit_fn=lambda **kw: emitted.append(kw))
        assert len(emitted) == 1 and "3" in emitted[0]["title"]
        assert tracker.setting_get(conn, "notify.quiet_last") == "0"
    finally:
        conn.close()


def test_quiet_release_silent_when_nothing_suppressed():
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.quiet_last", "1")
        emitted = []
        tick.check_quiet_release(conn, now="2026-08-21T08:00:00",
                                 emit_fn=lambda **kw: emitted.append(kw))
        assert emitted == []            # 무해당 무발송
        assert tracker.setting_get(conn, "notify.quiet_last") == "0"
    finally:
        conn.close()


def test_quiet_release_does_not_fire_twice():
    """전이가 아니면 안 낸다 — 매 tick 내면 아침 내내 같은 알림이 반복된다."""
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.quiet_last", "0")
        _quiet_rows(conn, 1)
        emitted = []
        tick.check_quiet_release(conn, now="2026-08-21T08:00:00",
                                 emit_fn=lambda **kw: emitted.append(kw))
        assert emitted == []
    finally:
        conn.close()


def test_quiet_release_marks_entry_into_quiet():
    """조용시간에 들어갈 때는 알림 없이 표식만 남긴다(나올 때 digest 를 내려면)."""
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "notify.quiet_last", "0")
        emitted = []
        tick.check_quiet_release(conn, now="2026-08-21T23:00:00",
                                 emit_fn=lambda **kw: emitted.append(kw))
        assert emitted == []
        assert tracker.setting_get(conn, "notify.quiet_last") == "1"
    finally:
        conn.close()


# ── 세션 막힘·종료 알림의 종류 성질(이슈 #1231) ───────────────────────────────

def test_check_agents_blocked_is_prio_4(tmp_path):
    """세션 막힘은 사람이 답해야 풀리는 요구라 결정과 같은 중요도다."""
    path = str(tmp_path / "agents.json")
    emitted = []
    tick.check_agents(lambda: [{"id": "aaa", "state": "running"}], path,
                      lambda ids: [], emit_fn=lambda **kw: emitted.append(kw) or True)
    tick.check_agents(lambda: [{"id": "aaa", "state": "blocked"}], path,
                      lambda ids: [{"bg_id": "aaa", "issue_id": 1, "title": "t"}] if ids else [],
                      emit_fn=lambda **kw: emitted.append(kw) or True)
    assert [(e["kind"], e["prio"]) for e in emitted] == [("blocked", 4)]


def _end_once(tmp_path):
    path = str(tmp_path / "agents.json")
    tick.check_agents(lambda: [{"id": "aaa", "state": "running"}], path, lambda ids: [])
    tick.check_agents(lambda: [{"id": "zzz", "state": "running"}], path,
                      lambda ids: [{"bg_id": "aaa", "issue_id": 7, "title": "일곱"}] if ids else [])


def test_session_end_held_is_not_logged_as_failure(tmp_path, monkeypatch, capsys):
    """세션 종료는 통지라 폰 보류(`notice`)가 정상이다 — 그걸 「발행 실패」로 찍으면 매 종료마다 가짜 실패 줄이 쌓인다."""
    monkeypatch.setattr(tick, "_superseded_by_close", lambda iid, now=None: False)
    calls = []
    monkeypatch.setattr(tick.notify, "emit_detail",
                        lambda kind, title, **kw: calls.append(kind) or (False, "notice"))
    _end_once(tmp_path)
    assert calls == ["session_end"]
    assert "종료 알림 발행 실패" not in capsys.readouterr().err


def test_session_end_real_failure_is_still_logged(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tick, "_superseded_by_close", lambda iid, now=None: False)
    monkeypatch.setattr(tick.notify, "emit_detail", lambda kind, title, **kw: (False, ""))
    _end_once(tmp_path)
    assert "종료 알림 발행 실패: aaa" in capsys.readouterr().err


def _block_once(tmp_path):
    path = str(tmp_path / "agents.json")
    tick.check_agents(lambda: [{"id": "aaa", "state": "running"}], path, lambda ids: [])
    tick.check_agents(lambda: [{"id": "aaa", "state": "blocked"}], path,
                      lambda ids: [{"bg_id": "aaa", "issue_id": 7, "title": "일곱"}] if ids else [])


@pytest.mark.parametrize("gate", ["quiet", "dedup", "mute"])
def test_blocked_gated_is_not_logged_as_failure(tmp_path, monkeypatch, capsys, gate):
    """세션 막힘도 종료처럼 사유를 본다(최종 리뷰 M4) — 조용시간·dedup 에 막힌 것을 「발행 실패」로 찍으면
    밤마다 가짜 실패 줄이 쌓인다."""
    calls = []
    monkeypatch.setattr(tick.notify, "emit_detail",
                        lambda kind, title, **kw: calls.append((kind, kw.get("prio"))) or (False, gate))
    _block_once(tmp_path)
    assert calls == [("blocked", 4)]
    assert "blocked 알림 발행 실패" not in capsys.readouterr().err


def test_blocked_real_failure_is_still_logged(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tick.notify, "emit_detail", lambda kind, title, **kw: (False, ""))
    _block_once(tmp_path)
    assert "blocked 알림 발행 실패: aaa" in capsys.readouterr().err
