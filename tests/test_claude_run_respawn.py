"""세션 저장 옵션(`state.json` 의 `respawnFlags`) 읽고 고치기 — 이슈 #20061. 고치는 칸은 `--model`·`--effort` 뿐이고, 못 읽으면
아무것도 바꾸지 않는다(fail closed). 잡 폴더는 conftest `_isolate_jobs_dir` 가 임시로 돌린다."""
import json
import os

import pytest

import claude_run
import sessionchat_data as sd

BG = sd.BG


def _path():
    return os.path.join(claude_run.jobs_dir(), BG, "state.json")


def _write(obj):
    """모양이 깨진 state.json 도 쓴다(정상 모양은 `sd.respawn_state`)."""
    os.makedirs(os.path.dirname(_path()), exist_ok=True)
    with open(_path(), "w", encoding="utf-8") as f:
        json.dump(obj, f)


def _state():
    with open(_path(), encoding="utf-8") as f:
        return json.load(f)


def _flags():
    return _state()["respawnFlags"]


def test_reads_model_and_effort_in_both_forms():
    sd.respawn_state(["--bg", "--name", "x", "--model", "opus", "--effort=high"])
    assert claude_run.respawn_opts(BG) == {"model": "opus", "effort": "high"}


def test_missing_pair_reads_as_none():
    sd.respawn_state(["--bg", "--name", "x"])
    assert claude_run.respawn_opts(BG) == {"model": None, "effort": None}


def test_dangling_flag_without_value_reads_as_none():
    sd.respawn_state(["--bg", "--model"])
    assert claude_run.respawn_opts(BG) == {"model": None, "effort": None}


def test_flag_followed_by_another_flag_is_not_a_value():
    sd.respawn_state(["--model", "--bg"])
    assert claude_run.respawn_opts(BG) == {"model": None, "effort": None}
    assert claude_run.set_respawn_opts(BG, "opus", None) is True
    assert _flags() == ["--model", "opus", "--bg"]


@pytest.mark.parametrize("obj", [None, {"respawnFlags": "--model opus"}, {"respawnFlags": [1, 2]}, {"name": "x"}, []])
def test_unreadable_flags_fail_closed(obj):
    if obj is not None:
        _write(obj)
    before = open(_path(), encoding="utf-8").read() if obj is not None else None
    assert claude_run.respawn_opts(BG) is None
    assert claude_run.set_respawn_opts(BG, "sonnet", "high") is False
    assert (open(_path(), encoding="utf-8").read() if obj is not None else None) == before


def test_set_replaces_in_place_and_keeps_everything_else():
    sd.respawn_state(["--bg", "--name", "x", "--model", "opus", "--effort", "high", "--dangerously-skip-permissions"])
    _write({"name": "keep", "respawnFlags": _flags()})
    assert claude_run.set_respawn_opts(BG, "sonnet", "medium") is True
    assert _flags() == ["--bg", "--name", "x", "--model", "sonnet", "--effort", "medium", "--dangerously-skip-permissions"]
    assert _state()["name"] == "keep"


def test_set_keeps_the_equals_form_and_appends_what_is_missing():
    sd.respawn_state(["--model=opus", "--bg"])
    assert claude_run.set_respawn_opts(BG, "fable", "max") is True
    assert _flags() == ["--model=fable", "--bg", "--effort", "max"]


def test_set_appends_both_when_the_session_was_launched_without_them():
    sd.respawn_state(["--bg", "--name", "x"])
    assert claude_run.set_respawn_opts(BG, "sonnet", "low") is True
    assert _flags() == ["--bg", "--name", "x", "--model", "sonnet", "--effort", "low"]


def test_set_drops_duplicate_occurrences_of_the_same_flag():
    sd.respawn_state(["--model", "opus", "--bg", "--model=fable", "--effort", "low", "--effort", "max"])
    assert claude_run.set_respawn_opts(BG, "sonnet", "high") is True
    assert _flags() == ["--model", "sonnet", "--bg", "--effort", "high"]


def test_none_removes_the_pair():
    sd.respawn_state(["--bg", "--model", "opus", "--effort=high"])
    assert claude_run.set_respawn_opts(BG, None, None) is True
    assert _flags() == ["--bg"]


def test_values_outside_the_lists_raise_before_writing():
    sd.respawn_state(["--bg"])
    with pytest.raises(ValueError):
        claude_run.set_respawn_opts(BG, "gpt", "high")
    with pytest.raises(ValueError):
        claude_run.set_respawn_opts(BG, "opus", "ultra")
    assert _flags() == ["--bg"]


def test_bad_id_is_refused():
    assert claude_run.respawn_opts("../x") is None
    assert claude_run.set_respawn_opts("../x", "opus", "high") is False
