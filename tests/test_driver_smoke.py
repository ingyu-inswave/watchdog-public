"""구동기 길의 알맹이만 — 짧은 점검 몫(이슈 #20632). 길마다의 갈래는 `test_driver_route.py` 가 잰다(전체 시험 몫).

셋을 본다: 플러그인이 없으면 `work` 페이로드가 그대로인지, 가짜 구동기로 띄우고 글을 넣고 끝내면 Claude 몫에 안 닿는지,
`OFF_BY_DEFAULT` 가 든 구동기 플러그인은 사람이 켜기 전에는 안 실리고 저절로 Claude 로도 안 넘어가는지."""
import os
import subprocess
import sys

import pytest

import claude_run
import defaults
import dispatch
import driver
import helpers
import peersock
import plugin_registry
import tracker
import work


@pytest.fixture(autouse=True)
def _no_claude(monkeypatch):
    """공개 함수는 진짜를 되돌리고(루트 conftest 가 덮었다) Claude 쪽이 바깥에 닿는 자리는 막는다."""
    monkeypatch.setattr(dispatch, "run_claude", helpers._REAL_RUN_CLAUDE)
    monkeypatch.setattr(dispatch, "resume_claude", helpers._REAL_RESUME_CLAUDE)
    monkeypatch.setattr(dispatch, "stop_session", helpers._REAL_STOP_SESSION)

    def boom(*a, **k):
        raise AssertionError(f"Claude 몫에 닿았다: {a}")
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(peersock, "post", boom)


def _turn_api_on():
    conn = tracker.connect()
    try:
        defaults.put(conn, "driver.on", "api")
    finally:
        conn.close()


def test_payload_without_plugin_is_unchanged(monkeypatch):
    seen = []
    canned = {"launch": ("n", 0, "ok"), "resume": (True, "woke"), "stop": (True, "stopped"), "chat": None}
    monkeypatch.setattr(work, "run", lambda kind, payload, **k: seen.append((kind, payload)) or canned[kind])
    dispatch.run_claude("안녕", "i1x1", cwd="/tmp", model="opus", effort="max", issue_id=None)
    dispatch.resume_claude("0a1b2c3d-0000-4000-8000-000000000000", "이어서", "/tmp")
    dispatch.stop_session("abcd1234")
    dispatch.post_chat("/tmp/claude.sock", "글")
    assert seen == [
        ("launch", {"prompt": "안녕", "seq": "i1x1", "cwd": "/tmp", "model": "opus", "once": False, "display": "",
                    "effort": "max", "skip_perms": False, "perm_mode": None}),
        ("resume", {"session_id": "0a1b2c3d-0000-4000-8000-000000000000", "prompt": "이어서", "cwd": "/tmp"}),
        ("stop", {"bg_id": "abcd1234"}),
        ("chat", {"sock": "/tmp/claude.sock", "text": "글", "timeout": peersock.TIMEOUT_S})]


def test_launch_send_stop_stay_with_the_driver(monkeypatch, tmp_path):
    fake = helpers.fake_driver(monkeypatch, tmp_path)
    _turn_api_on()
    monkeypatch.setattr(dispatch, "_stop_now", lambda b: pytest.fail(f"Claude 를 끄려 했다: {b}"))
    _label, rc, out = dispatch.run_claude("안녕", "i1x1", cwd="/tmp", issue_id=None)
    assert rc == 0, out
    row, = fake.live()
    assert row["bg"] == claude_run.parse_bg_id(out)
    dispatch.post_chat(row["sock"], "api 로")
    with open(fake.rows(row["sid"]), encoding="utf-8") as f:
        assert "받았다: api 로" in f.read()
    assert dispatch.stop_session(row["bg"])[0] is True
    assert fake.live() == []


def test_marked_driver_plugin_is_not_loaded_until_asked(monkeypatch):
    for name, value in (("_HEADLESS", {}), ("_APPLIED", set()), ("HEADLESS_FAILED", {}), ("LAST_RESULTS", []),
                        ("_ALL_RAN", False)):
        monkeypatch.setattr(plugin_registry, name, value)
    monkeypatch.setattr(driver, "_ready", False)
    monkeypatch.setattr(driver, "_failed", None)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", str(helpers.FAKE_DRIVER_ROOT))
    monkeypatch.delenv("WATCHDOG_PLUGINS", raising=False)
    found, want = plugin_registry._find_enabled(os.environ, None, None, [])
    assert "fakedrv" in found and "fakedrv" not in want
    _turn_api_on()
    monkeypatch.setattr(work, "run", lambda *a, **k: pytest.fail("일이 나갔다"))
    _label, rc, out = dispatch.run_claude("안녕", "i1x1", cwd="/tmp", issue_id=None)
    assert rc == 2 and out.startswith("refused: 구동기 「API」"), out
    assert driver._TABLE == {}
