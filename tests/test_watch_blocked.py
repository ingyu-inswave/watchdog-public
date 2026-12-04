"""check_agents(blocked 갈래) — 수집·스냅샷·알림 오케스트레이션(가짜 I/O)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tick


def test_check_agents_blocked_notifies_and_saves(tmp_path):
    sp = tmp_path / "agents-state.json"
    sp.write_text(json.dumps({"a1b2c3d4": "working"}))
    sent = []
    tick.check_agents(
        agents_fn=lambda: [{"id": "a1b2c3d4", "state": "blocked"}],
        state_path=str(sp),
        notify_fn=lambda ids: [{"bg_id": "a1b2c3d4", "issue_id": 7,
                                "title": "작업"}],
        emit_fn=lambda **kw: sent.append(kw) or True)
    assert len(sent) == 1 and "#7" in sent[0]["title"]
    assert json.loads(sp.read_text()) == {"a1b2c3d4": "blocked"}


def test_check_agents_blocked_no_optin_no_publish(tmp_path):
    sp = tmp_path / "agents-state.json"
    sent = []
    tick.check_agents(
        agents_fn=lambda: [{"id": "a1b2c3d4", "state": "blocked"}],
        state_path=str(sp),
        notify_fn=lambda ids: [],
        emit_fn=lambda **kw: sent.append(kw) or True)
    assert sent == [] and json.loads(sp.read_text())  # 스냅샷은 저장


def test_check_agents_blocked_collect_failure_keeps_snapshot(tmp_path):
    sp = tmp_path / "agents-state.json"
    sp.write_text(json.dumps({"a1b2c3d4": "working"}))

    def boom():
        raise RuntimeError("ssh down")
    tick.check_agents(agents_fn=boom, state_path=str(sp),
                        notify_fn=lambda ids: [], emit_fn=lambda p: True)
    # 실패 주기는 스냅샷 미갱신 — 복귀 주기에 전이를 오탐하지 않는다(스펙 D)
    assert json.loads(sp.read_text()) == {"a1b2c3d4": "working"}


def test_check_agents_blocked_notify_failure_still_saves_snapshot(tmp_path):
    """알림/발행 실패는 삼켜지되(스펙 D의 발행 실패 로그만) 이번 주기 수집 결과는
    스냅샷에 남아야 한다 — 여기서 스냅샷을 놓치면 다음 주기가 이번 blocked 를 다시
    '신규 등장'으로 오인해 알림을 중복 발사한다."""
    sp = tmp_path / "agents-state.json"
    sp.write_text(json.dumps({"a1b2c3d4": "working"}))

    def notify_boom(ids):
        raise RuntimeError("db down")
    tick.check_agents(
        agents_fn=lambda: [{"id": "a1b2c3d4", "state": "blocked"}],
        state_path=str(sp), notify_fn=notify_boom,
        emit_fn=lambda p: True)
    assert json.loads(sp.read_text()) == {"a1b2c3d4": "blocked"}


def test_check_agents_rewrites_unchanged_map_on_every_successful_query(tmp_path):
    """맵 파일의 mtime 이 「마지막 성공 조회 시각」이다 — 해소된 알림 거두기(`retract._handover`, 이슈 #2355)가 그 값으로
    맵이 새것인지 가른다. 그래서 같은 맵이어도 성공 조회마다 다시 쓰고, 실패한 회차는 건드리지 않는다."""
    sp = tmp_path / "agents-state.json"
    sp.write_text(json.dumps({"a1b2c3d4": "working"}))
    os.utime(sp, (1_000_000, 1_000_000))
    tick.check_agents(agents_fn=lambda: [{"id": "a1b2c3d4", "state": "working"}], state_path=str(sp),
                      notify_fn=lambda ids: [], emit_fn=lambda **kw: True)
    assert os.stat(sp).st_mtime > 1_000_000
    os.utime(sp, (1_000_000, 1_000_000))

    def boom():
        raise RuntimeError("ssh down")
    tick.check_agents(agents_fn=boom, state_path=str(sp), notify_fn=lambda ids: [], emit_fn=lambda **kw: True)
    assert os.stat(sp).st_mtime == 1_000_000
