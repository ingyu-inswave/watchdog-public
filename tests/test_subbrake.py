"""subagent 맥락 브레이크 설정 내보내기(이슈 #20341) — 공장값 = 계약 표, 저장 뒤 내보내기, 실패는 삼킨다.

루트 conftest 와 함께 돈다 — `tracker.DB_PATH` 와 `subbrake.FILE` 을 tmp 로 돌린다."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import defaults  # noqa: E402
import subbrake  # noqa: E402
import tracker  # noqa: E402

# 계획서 「Shared contract」 표 — claude-home 훅의 공장값 상수와 같아야 한다.
CONTRACT = {"cut": 250000, "step": 100000, "scope": "all", "read_rule": True, "ux_round": "new",
            "session_cut": 700000}       # 본 세션의 기본 상한(이슈 #20692) — launch.ctx_max 공장값 70%


def _read():
    with open(subbrake.path(), encoding="utf-8") as f:
        return json.load(f)


def test_factory_payload_equals_contract():
    conn = tracker.connect()
    try:
        assert subbrake.payload(conn) == CONTRACT
    finally:
        conn.close()
    assert subbrake.export() is True
    assert _read() == CONTRACT


def test_choices_equal_contract_values():
    assert defaults.choices("subagent.brake_cut") == ("0", "150000", "200000", "250000", "300000", "400000")
    assert defaults.choices("subagent.brake_step") == ("50000", "100000", "150000", "200000")
    assert defaults.choices("subagent.brake_scope") == ("all", "impl_ux")
    assert defaults.choices("subagent.ux_round") == ("new", "continue")
    # 보기 밖은 공장값으로 접는다(select — 훅의 계약 표 밖 수가 저장되지 않는다)
    assert defaults.coerce("subagent.brake_cut", "123456") == "250000"
    assert defaults.coerce("subagent.brake_cut", "0") == "0"
    assert not defaults.accepts("subagent.brake_step", "70000")
    assert defaults.coerce("subagent.read_rule", "0") is False


def test_export_writes_saved_values():
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "subagent.brake_cut", "0")
        tracker.setting_set(conn, "subagent.brake_step", "50000")
        tracker.setting_set(conn, "subagent.brake_scope", "impl_ux")
        tracker.setting_set(conn, "subagent.read_rule", "0")
        tracker.setting_set(conn, "subagent.ux_round", "continue")
        tracker.setting_set(conn, "launch.ctx_max", "40")
    finally:
        conn.close()
    assert subbrake.export() is True
    assert _read() == {"cut": 0, "step": 50000, "scope": "impl_ux", "read_rule": False,
                       "ux_round": "continue", "session_cut": 400000}
    assert not [n for n in os.listdir(os.path.dirname(subbrake.path())) if n.endswith(".tmp")]


def test_export_to_unwritable_dir_returns_false(tmp_path, monkeypatch):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    monkeypatch.setattr(subbrake, "FILE", str(blocker / "subagent-brake.json"))
    assert subbrake.export() is False


def test_path_is_under_state_root(tmp_path, monkeypatch):
    monkeypatch.setattr(subbrake, "FILE", None)
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    assert subbrake.path() == os.path.join(str(tmp_path), "subagent-brake.json")


def test_settings_save_exports():
    """설정 저장 길이 내보내기를 부른다 — 화면에서 바꾼 값이 다음 subagent 부터 훅에 닿는다."""
    import settings_page
    code, _b, loc = settings_page.handle_save({"token": ["T"], "subagent_brake_cut": ["400000"],
                                               "subagent_ux_round": ["continue"]})
    assert (code, loc) == (200, "/settings")
    got = _read()
    assert (got["cut"], got["ux_round"], got["step"]) == (400000, "continue", 100000)
