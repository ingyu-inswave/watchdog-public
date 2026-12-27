"""상태 자리 `gpaths`(판 F) — 정본 자리, 옛 자리 폴백, 환경변수 덮기.

경로는 이 파일 기준 `../gapi` 다. 실제 `~/.watchdog` 과 `~/.claude/tools/gmail` 을 보지 않게
`HOME` 과 `WATCHDOG_GOOGLE_DIR` 을 tmp 로 돌리고 모듈을 다시 싣는다(상수는 import 때 정해진다).
"""
import importlib
import os
import stat
import sys

import pytest

GAPI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi")
if GAPI not in sys.path:
    sys.path.insert(0, GAPI)
import gpaths  # noqa: E402


@pytest.fixture
def gp(tmp_path):
    home = tmp_path / "home"
    (home / ".claude" / "tools" / "gmail").mkdir(parents=True)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("HOME", str(home))
        mp.setenv("WATCHDOG_GOOGLE_DIR", str(tmp_path / "state"))
        for k in ("WATCHDOG_GOOGLE_CREDENTIALS", "WATCHDOG_GOOGLE_PY"):
            mp.delenv(k, raising=False)
        yield importlib.reload(gpaths)
    importlib.reload(gpaths)


def _touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").close()


def test_module_is_the_gapi_copy():
    assert os.path.dirname(os.path.abspath(gpaths.__file__)) == GAPI


def test_state_file_wins_over_legacy(gp):
    _touch(os.path.join(gp.STATE_DIR, "gcal_token.json"))
    _touch(os.path.join(gp.LEGACY_DIR, "gcal_token.json"))
    assert gp.state_path("gcal_token.json") == os.path.join(gp.STATE_DIR, "gcal_token.json")


def test_legacy_file_is_used_when_state_missing(gp):
    _touch(os.path.join(gp.LEGACY_DIR, "gchat_token.json"))
    assert gp.state_path("gchat_token.json") == os.path.join(gp.LEGACY_DIR, "gchat_token.json")


def test_state_path_when_neither_exists(gp):
    assert gp.state_path("gchat_token.json") == os.path.join(gp.STATE_DIR, "gchat_token.json")


def test_state_dir_default_is_watchdog_google(tmp_path, monkeypatch):
    try:
        with monkeypatch.context() as mp:
            mp.setenv("HOME", str(tmp_path))
            mp.delenv("WATCHDOG_GOOGLE_DIR", raising=False)
            mod = importlib.reload(gpaths)
            assert mod.STATE_DIR == str(tmp_path / ".watchdog" / "google")
            assert mod.LEGACY_DIR == str(tmp_path / ".claude" / "tools" / "gmail")
    finally:
        importlib.reload(gpaths)


def test_credentials_env_overrides(gp, monkeypatch, tmp_path):
    _touch(os.path.join(gp.STATE_DIR, "credentials.json"))
    monkeypatch.setenv("WATCHDOG_GOOGLE_CREDENTIALS", str(tmp_path / "x.json"))
    assert gp.credentials_path() == str(tmp_path / "x.json")


def test_credentials_falls_back_to_legacy_client_name(gp):
    _touch(os.path.join(gp.LEGACY_DIR, "gcal_credentials.json"))
    assert gp.credentials_path() == os.path.join(gp.LEGACY_DIR, "gcal_credentials.json")
    _touch(os.path.join(gp.STATE_DIR, "credentials.json"))
    assert gp.credentials_path() == os.path.join(gp.STATE_DIR, "credentials.json")


def test_ensure_parent_makes_private_dir(gp):
    path = gp.state_path("gcal_token.json")
    assert not os.path.isdir(gp.STATE_DIR)
    gp.ensure_parent(path)
    assert stat.S_IMODE(os.stat(gp.STATE_DIR).st_mode) == 0o700
    gp.ensure_parent(path)                       # 두 번째는 아무 일 없다


def test_python_prefers_env_then_state_venv_then_legacy(gp, monkeypatch):
    new = os.path.join(gp.STATE_DIR, "venv", "bin", "python")
    old = os.path.join(gp.LEGACY_DIR, ".venv", "bin", "python")
    assert gp.python() == new                    # 둘 다 없으면 setup-venv 가 만들 자리
    _touch(old)
    assert gp.python() == old
    _touch(new)
    assert gp.python() == new
    monkeypatch.setenv("WATCHDOG_GOOGLE_PY", "/opt/py")
    assert gp.python() == "/opt/py"
