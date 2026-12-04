"""팀 콘솔 P3(이슈 #1157) Task 1 — 콘솔 모드·경로 접두 설정과 팀 허용 플러그인.

그물의 축: ① 기본은 개인 모드다 ② 모르는 모드·꼴이 어긋난 base_path 는 시작을 거절한다 ③ 팀 모드의
`enabled_names` 는 허용 플러그인(`edgesquare`)과의 교집합이고 빠진 이름은 사유가 남는다 ④ 개인 모드는
그대로다 ⑤ 쿠키 Secure 기본은 모드가 정한다."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402
import plugin_registry  # noqa: E402


def test_default_mode_is_personal():
    assert config.CONSOLE_MODE == "personal"
    assert config.is_team() is False
    assert config.BASE_PATH == ""
    assert config.COOKIE_SECURE is False


def test_is_team_reads_at_call_time(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert config.is_team() is True


def test_validate_accepts_both_modes_and_good_base_path(monkeypatch):
    for mode in ("personal", "team"):
        for base in ("", "/watchdog", "/a/b"):
            monkeypatch.setattr(config, "CONSOLE_MODE", mode)
            monkeypatch.setattr(config, "BASE_PATH", base)
            config.validate_console()


def test_validate_rejects_unknown_mode(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "crew")
    with pytest.raises(SystemExit):
        config.validate_console()


@pytest.mark.parametrize("bad", ["/watchdog/", "watchdog", "/", "//x", "/a b", "/a?b"])
def test_validate_rejects_malformed_base_path(monkeypatch, bad):
    monkeypatch.setattr(config, "BASE_PATH", bad)
    with pytest.raises(SystemExit):
        config.validate_console()


def test_team_enabled_names_intersects_with_team_plugins(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    got = plugin_registry.enabled_names({}, ["edgesquare", "google", "ntfy"], [])
    assert got == ["edgesquare"]
    got = plugin_registry.enabled_names({"WATCHDOG_PLUGINS": "edgesquare,google"}, None, [])
    assert got == ["edgesquare"]
    got = plugin_registry.enabled_names({}, None, ["edgesquare", "meetings"])
    assert got == ["edgesquare"]


def test_team_drop_is_recorded_with_reason(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    plugin_registry.enabled_names({}, ["edgesquare", "google", "ntfy"], [])
    failed = plugin_registry.HEADLESS_FAILED
    assert set(failed) == {("google", "team"), ("ntfy", "team")}
    assert "팀 모드에서 허용 안 함" in failed[("google", "team")]
    import state_backup  # 「켰는데 깨짐」 백업 퇴화에는 안 섞인다
    assert state_backup.plugin_failures() == {}


def test_personal_enabled_names_unchanged(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    got = plugin_registry.enabled_names({}, ["edgesquare", "google", "ntfy"], [])
    assert got == ["edgesquare", "google", "ntfy"]
    assert not any(k == "team" for _n, k in plugin_registry.HEADLESS_FAILED)


def test_github_login_defaults():
    assert set(config.GITHUB_LOGIN) == {"client_id", "secret_file"}
    assert config.GITHUB_LOGIN["secret_file"].endswith(os.path.join(".watchdog", "github-login-secret"))
