"""팀 콘솔 P5(이슈 #1161) Task 2 — 실행기 설정의 `[gate]` 표: 기본값 위에 키마다 얹는다."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402

GATE_DEFAULT = {"where": "local", "max_parallel": 1, "remote": {"config": "", "sem": "", "off": ""}}


def _conf(text):
    return config.executor_conf("executor.toml", text=text)


def test_executor_gate_defaults():
    assert _conf('console = "https://h"\n')["gate"] == GATE_DEFAULT


def test_executor_python_default_and_override():
    """`python` 키(이슈 #1165) — 기본은 콘솔 `[console] python` 의 기본과 같고, 적으면 `~` 를 편다."""
    assert _conf("")["python"] == "/usr/bin/python3" == config.CONSOLE_PYTHON
    assert _conf('python = "/usr/bin/python3.11"\n')["python"] == "/usr/bin/python3.11"
    assert _conf('python = "~/.local/bin/python3"\n')["python"] == os.path.expanduser("~/.local/bin/python3")
    assert _conf('python = ""\n')["python"] == _conf('python = "  "\n')["python"] == "/usr/bin/python3"


def test_executor_gate_defaults_are_not_shared():
    a = _conf("")
    a["gate"]["remote"]["config"] = "x"
    a["gate"]["max_parallel"] = 9
    assert _conf("")["gate"] == GATE_DEFAULT


def test_executor_gate_partial_table_keeps_defaults():
    g = _conf('[gate]\nwhere = "remote"\n')["gate"]
    assert g == {**GATE_DEFAULT, "where": "remote"}
    g = _conf('[gate]\nmax_parallel = 3\n[gate.remote]\nconfig = "~/c.json"\n')["gate"]
    assert g["where"] == "local" and g["max_parallel"] == 3
    assert g["remote"] == {"config": os.path.expanduser("~/c.json"), "sem": "", "off": ""}


@pytest.mark.parametrize("body", [
    '[gate]\nwhere = "cloud"\n',
    '[gate]\nwhere = 1\n',
    '[gate]\nmax_parallel = 0\n',
    '[gate]\nmax_parallel = -2\n',
    '[gate]\nmax_parallel = "2"\n',
    '[gate]\nmax_parallel = true\n',
    '[gate]\nmax_parallel = 1.5\n',
    'gate = 3\n',
    '[gate]\nremote = 3\n',
    '[gate.remote]\nsem = 3\n',
])
def test_executor_gate_where_invalid(body):
    with pytest.raises(ValueError, match="executor.toml"):
        _conf(body)


def test_executor_gate_unknown_key_is_error():
    with pytest.raises(ValueError, match="gate.foo"):
        _conf("[gate]\nfoo = 1\n")
    with pytest.raises(ValueError, match="gate.remote.bar"):
        _conf("[gate.remote]\nbar = 1\n")
