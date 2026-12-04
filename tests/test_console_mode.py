"""콘솔 시작 검사 — 경로 접두와 없어진 팀 모드(이슈 #1157 → #2294).

그물의 축: ① 기본은 접두 없음·`Secure` 없는 쿠키다 ② 꼴이 어긋난 base_path 는 시작을 거절한다 ③ 사이트 설정이
`[console] mode = "team"`(또는 `personal` 밖의 값)이면 시작을 거절하고, 무엇을 할지(서버 모듈은 `watchdog-server`, 그 줄을
지운다) 말한다 ④ `personal` 이나 키 없음은 그대로 뜬다. 거절은 진짜 프로세스로도 잰다 — 포트를 열기 전에 끝나야 한다."""
import os
import subprocess
import sys

import pytest

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, WD)

import config  # noqa: E402


def _site(tmp_path, monkeypatch, text):
    p = tmp_path / "site.toml"
    p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))       # 캐시는 경로가 바뀌면 다시 읽는다(`sitecfg._data`)
    return p


def test_defaults():
    assert config.BASE_PATH == ""
    assert config.COOKIE_SECURE is False
    assert config.team_mode_problem() == ""


def test_validate_accepts_good_base_path(monkeypatch):
    for base in ("", "/watchdog", "/a/b"):
        monkeypatch.setattr(config, "BASE_PATH", base)
        config.validate_console()


@pytest.mark.parametrize("bad", ["/watchdog/", "watchdog", "/", "//x", "/a b", "/a?b"])
def test_validate_rejects_malformed_base_path(monkeypatch, bad):
    monkeypatch.setattr(config, "BASE_PATH", bad)
    with pytest.raises(SystemExit):
        config.validate_console()


@pytest.mark.parametrize("mode", ["team", "crew"])
def test_validate_refuses_a_team_site(tmp_path, monkeypatch, mode):
    p = _site(tmp_path, monkeypatch, f'[console]\nmode = "{mode}"\n')
    with pytest.raises(SystemExit) as e:
        config.validate_console()
    msg = str(e.value)
    assert "팀 모드는 없어졌다" in msg and "watchdog-server" in msg
    assert str(p) in msg and f"mode = {mode!r}" in msg            # 어느 파일의 어느 줄을 지울지 말한다


@pytest.mark.parametrize("text", ['[console]\nmode = "personal"\n', '[console]\nbase_path = ""\n', ""])
def test_validate_accepts_personal_or_no_mode(tmp_path, monkeypatch, text):
    _site(tmp_path, monkeypatch, text)
    assert config.team_mode_problem() == ""
    config.validate_console()


def test_github_login_defaults():
    assert set(config.GITHUB_LOGIN) == {"client_id", "secret_file"}
    assert config.GITHUB_LOGIN["secret_file"].endswith(os.path.join(".watchdog", "github-login-secret"))


def _run_console(tmp_path, site_text):
    site = tmp_path / "site.toml"
    site.write_text(site_text, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update(WATCHDOG_SITE=str(site), OPS_SVC_HOST="127.0.0.1", OPS_SVC_PORT="8298",
               HOME=str(tmp_path))                                  # HOME 을 비워 토큰이 없다
    return subprocess.run([sys.executable, os.path.join(WD, "console.py")], cwd=WD, env=env,
                          capture_output=True, text=True, timeout=60)


def test_console_process_refuses_a_team_site(tmp_path):
    """진짜 프로세스로 — 팀 사이트면 토큰 단계 전에 거절하고 0 이 아닌 값으로 끝난다."""
    r = _run_console(tmp_path, '[console]\nmode = "team"\n')
    assert r.returncode != 0
    assert "팀 모드는 없어졌다" in r.stderr and "watchdog-server" in r.stderr, r.stderr[-400:]
    assert "토큰 미설정" not in r.stderr


def test_console_process_passes_the_check_on_a_personal_site(tmp_path):
    """반대편 — `personal` 은 시작 검사를 지난다(토큰이 없어 그 뒤 단계에서 멈춘다)."""
    r = _run_console(tmp_path, '[console]\nmode = "personal"\n')
    assert r.returncode != 0
    assert "팀 모드" not in r.stderr and "토큰 미설정" in r.stderr, r.stderr[-400:]
