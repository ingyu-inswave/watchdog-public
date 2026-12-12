import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import state


def test_first_fail_is_transition():
    prev = {}
    ev = state.transition(prev, "wg_tunnel", ok=False, now=100)
    assert ev == "to_fail"
    assert prev["wg_tunnel"] == {"status": "fail", "since": 100}


def test_repeat_fail_is_no_event():
    prev = {"wg_tunnel": {"status": "fail", "since": 100}}
    ev = state.transition(prev, "wg_tunnel", ok=False, now=200)
    assert ev is None
    assert prev["wg_tunnel"]["since"] == 100  # since 유지


def test_recovery_is_transition():
    prev = {"wg_tunnel": {"status": "fail", "since": 100}}
    ev = state.transition(prev, "wg_tunnel", ok=True, now=300)
    assert ev == "to_ok"
    assert prev["wg_tunnel"] == {"status": "ok", "since": 300}


def test_first_ok_no_event():
    prev = {}
    assert state.transition(prev, "disk", ok=True, now=10) is None
    assert prev["disk"]["status"] == "ok"


def test_roundtrip_file(tmp_path):
    p = str(tmp_path / "s.json")
    state.save(p, {"a": {"status": "ok", "since": 1}})
    assert state.load(p) == {"a": {"status": "ok", "since": 1}}


def test_load_missing_returns_empty(tmp_path):
    assert state.load(str(tmp_path / "none.json")) == {}


def test_load_non_object_json_returns_empty(tmp_path):
    """#430 — JSON 이지만 객체가 아니면 못 읽는 JSON 과 같이 `{}`. 호출자는 전부
    `.get` 으로 읽어서, 그대로 넘기면 tick 마다 AttributeError 가 난다."""
    p = tmp_path / "s.json"
    for body in ('["a"]', "3", '"x"', "null"):
        p.write_text(body)
        assert state.load(str(p)) == {}, body


def test_confirm_needs_two_same_observations():
    st = {}
    assert state.confirm(st, "pc_up:a", False) is None
    assert state.confirm(st, "pc_up:a", False) is False
    assert state.confirm(st, "pc_up:a", True) is None          # 한 번 바뀐 관찰은 아직이다
    assert state.confirm(st, "pc_up:a", False) is None          # 엎치락뒤치락은 셈을 새로 연다
    assert state.confirm(st, "pc_up:a", False) is False
    state.forget(st, ["pc_up:a"])
    assert "pc_up:a" not in st["_streak"]


def test_forget_drops_transition_and_streak_cells():
    st = {"pc_up:a": {"status": "fail", "since": 1}, "keep": {"status": "ok", "since": 1}}
    state.confirm(st, "pc_up:a", False)
    state.confirm(st, "keep", True)
    state.forget(st, ["pc_up:a", "never-there"])
    assert "pc_up:a" not in st and "pc_up:a" not in st["_streak"]
    assert "keep" in st and "keep" in st["_streak"]
