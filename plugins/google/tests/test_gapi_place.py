"""구글 도구의 자리(판 F, 이슈 #1021) — gapi 디렉터리, 옛 자리 심링크, 콘솔 호출자, 유닛.

경로는 모두 이 파일 기준이다(`~` 금지). 스크립트를 실행하거나 구글 API 를 부르지 않는다 —
소스와 파일 시스템만 본다. 옛 심링크로 import 하는 시험만 자식 프로세스(시스템 python3)다.
"""
import ast
import os
import subprocess
import sys

import pytest

TESTS = os.path.dirname(os.path.abspath(__file__))
GOOGLE = os.path.dirname(TESTS)                       # plugins/google
GAPI = os.path.join(GOOGLE, "gapi")
WD = os.path.dirname(os.path.dirname(GOOGLE))         # 관제소 디렉터리
from helpers import claude_home_root, needs_claude_home  # noqa: E402
TOOLS = str(claude_home_root() / "tools")             # claude-home 의 tools(옛 자리가 산다)

# 옛 자리 → gapi 의 파일. 옛 자리 심링크였고 전환(이슈 #2294 판 A 2단계)에서 지웠다 — 없음을 잰다.
OLD_PLACES = {
    os.path.join("gmail", n + ".py"): n + ".py"
    for n in ("gcal_core", "gpaths")
}
OLD_PLACES[os.path.join("lib", "html2text.py")] = "html2text.py"
# 진입 스크립트 셋은 심링크가 아니라 대리 파일이다(이슈 #2294 판 A, spec 3.5 ㄱ) — claude-home 이 관제소 트리를
# `wdtree` 규칙으로만 찾게, 세 줄짜리 파일이 `wdfacade.load("<트리 안 상대경로>", globals())` 로 진짜 파일을 싣는다.
OLD_PROXIES = {os.path.join("gmail", n + ".py"): n + ".py" for n in ("gmail", "gcal", "gchat")}

SCRIPTS_WITH_SECRETS = ("gmail.py", "gcal.py", "gchat.py")
# 옛 자리(`tools/gmail`, `tools/lib`)는 claude-home 의 관제소 트리 밖이다 — 작업 체크아웃 밖 사본(공개 레포)에서는 옛
# 자리를 재는 셋을 건너뛰고, 작업 체크아웃에서 없으면 빨강이다(4단계 판 A · 이슈 #2294 판 A, 루트 conftest `_needs_places`).
_needs_old_places = needs_claude_home("tools", "gmail")
CALLERS = ("assist.py", "calsync.py", "chat.py", "mail_drafts.py", "weekly_report.py")


@_needs_old_places
def test_old_symlinks_are_gone():
    """옛 자리 심링크(라이브러리 둘·`html2text`)는 전환에서 지웠다(이슈 #2294 판 A 2단계) — 되살아나면 claude-home 이
    지운 관제소 자리를 가리킨다. 부르는 진입 스크립트 셋만 대리 파일로 남는다(아래)."""
    for old in OLD_PLACES:
        assert not os.path.lexists(os.path.join(TOOLS, old)), f"{old} 옛 심링크가 되살아났다"


@_needs_old_places
def test_old_entry_scripts_are_proxies_to_gapi():
    import re
    for old, name in OLD_PROXIES.items():
        path = os.path.join(TOOLS, old)
        assert os.path.isfile(path) and not os.path.islink(path), f"{old} 는 대리 파일이어야 한다"
        m = re.search(r'wdfacade\.load\("([^"]+)", globals\(\)\)', open(path, encoding="utf-8").read())
        assert m, f"{old} 가 wdfacade.load 로 진짜 파일을 싣지 않는다"
        assert os.path.realpath(os.path.join(WD, m.group(1))) == os.path.realpath(os.path.join(GAPI, name)), old


def test_google_gapi_dir_holds_the_scripts(monkeypatch):
    """기본값은 제 위치 옆 `gapi/` 다(판 G — `google_gapi` 가 플러그인 디렉터리로 와서 `<제 위치>/gapi`)."""
    import importlib
    import google_gapi
    assert os.path.realpath(google_gapi.GAPI_DIR) == os.path.realpath(GAPI)
    for name in ("gcal.py", "gmail.py", "gchat.py"):
        assert os.path.isfile(os.path.join(google_gapi.GAPI_DIR, name)), name
    try:
        with monkeypatch.context() as mp:
            mp.delenv("WATCHDOG_GOOGLE_GAPI", raising=False)
            mod = importlib.reload(google_gapi)
            assert os.path.dirname(os.path.abspath(mod.__file__)) == GOOGLE
            assert mod.GAPI_DIR == os.path.join(GOOGLE, "gapi")
    finally:
        importlib.reload(google_gapi)


@_needs_old_places
def test_old_symlink_script_imports_its_gapi_siblings(tmp_path):
    """`python3 ~/.claude/tools/gmail/gmail.py` 꼴 호출이 산다 — 대리 파일이 진짜 파일의 디렉터리를 sys.path 맨
    앞에 두므로 형제 모듈(`gpaths`)이 gapi 에서 찾아진다. 트리는 이 체크아웃의 관제소로 고정한다(`WATCHDOG_TREE`).
    `--help` 만 본다(메일 안 건드림)."""
    env = dict(os.environ, HOME=str(tmp_path), WATCHDOG_TREE=WD)
    p = subprocess.run([sys.executable, os.path.join(TOOLS, "gmail", "gmail.py"), "--help"],
                       capture_output=True, text=True, env=env, timeout=30)
    assert p.returncode == 0, p.stderr


def test_scripts_do_not_build_secret_paths_from_script_dir():
    """비밀값·토큰은 배포 사본(gapi 사본)에 없다 — 스크립트 위치로 그 경로를 만들면 안 된다."""
    for name in SCRIPTS_WITH_SECRETS:
        src = open(os.path.join(GAPI, name), encoding="utf-8").read()
        assert "BASE_DIR" not in src, f"{name}: 스크립트 상대 BASE_DIR 이 남았다 — gpaths 를 써라"
        assert "import gpaths" in src, f"{name}: gpaths 를 안 쓴다"
        for secret in ("gcal_credentials.json", "_token.json\")", "config.json\")"):
            for line in src.splitlines():
                if secret in line and "__file__" in line:
                    raise AssertionError(f"{name}: 스크립트 위치로 비밀값 경로를 만든다 — {line.strip()}")


def test_callers_use_google_gapi():
    """google 플러그인의 구글 호출자 다섯은 `google_gapi` 로 자리를 받는다 — `~/.claude/tools/gmail` 고정 없음."""
    for name in CALLERS:
        # 판 G 이사 커밋 셋이 호출자 다섯을 모두 플러그인으로 옮겼다
        assert not os.path.exists(os.path.join(WD, name)), f"{name}: 최상위에 남았다"
        src = open(os.path.join(GOOGLE, name), encoding="utf-8").read()
        assert "tools/gmail" not in src, f"{name}: 옛 자리 고정이 남았다"
        assert "ESQ_GMAIL_DIR" not in src.replace("옛 `ESQ_GMAIL_DIR`", ""), name
        imported = {a.name for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import) for a in n.names}
        assert "google_gapi" in imported, f"{name}: google_gapi 를 import 하지 않는다"


# ── venv 와 유닛(Task 3) ─────────────────────────────────────────────────────

def test_requirements_are_pinned():
    with open(os.path.join(GAPI, "requirements.txt"), encoding="utf-8") as f:
        reqs = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    assert reqs, "고정 목록이 비었다"
    loose = [r for r in reqs if "==" not in r]
    assert not loose, f"판을 고정하지 않은 줄: {loose} — venv 재현이 머신마다 갈린다"
    names = {r.split("==")[0].lower().replace("_", "-") for r in reqs}
    assert {"google-api-python-client", "google-auth-oauthlib", "google-auth"} <= names


def test_setup_venv_is_strict_bash():
    path = os.path.join(GOOGLE, "bin", "setup-venv")
    assert os.access(path, os.X_OK), "setup-venv 에 실행 권한이 없다"
    src = open(path, encoding="utf-8").read()
    assert src.startswith("#!/usr/bin/env bash\n")
    assert "set -euo pipefail" in src
    assert "WATCHDOG_GOOGLE_VENV" in src and "requirements.txt" in src
    subprocess.run(["bash", "-n", path], check=True, timeout=30)


def test_default_python_matches_setup_venv_place(monkeypatch):
    """콘솔(`google_gapi.GOOGLE_PY`)의 기본 실행기가 setup-venv 가 만드는 자리와 같다."""
    import importlib
    import google_gapi
    try:
        with monkeypatch.context() as mp:
            mp.delenv("WATCHDOG_GOOGLE_PY", raising=False)
            mod = importlib.reload(google_gapi)
            assert mod.GOOGLE_PY == os.path.expanduser("~/.watchdog/google/venv/bin/python")
    finally:
        importlib.reload(google_gapi)
    src = open(os.path.join(GOOGLE, "bin", "setup-venv"), encoding="utf-8").read()
    assert '${WATCHDOG_GOOGLE_VENV:-${WATCHDOG_HOME:-$HOME/.watchdog}/google/venv}' in src
