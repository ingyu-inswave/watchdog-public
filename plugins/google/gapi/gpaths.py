"""구글 도구의 상태 자리(이슈 #1021 판 F) — 비밀값·토큰·캐시를 어디서 읽고 어디에 쓰나.

스크립트는 `plugins/google/gapi/` 에 살고 배포 사본(`<배포 자리>/plugins/google/gapi/`)에도
복사되지만, 비밀값은 저장소에도 배포 사본에도 없다. 그래서 경로를 스크립트 위치에서 만들지
않고 이 모듈 하나가 정한다.

- 정본 자리는 `WATCHDOG_GOOGLE_DIR`(기본 `~/.watchdog/google`)이다.
- 옛 자리 `~/.claude/tools/gmail` 은 폴백이다. 옮기기 전의 머신(노트북 등)이 그대로 돈다.
- 둘 다 없으면 정본 자리를 돌려준다 — 새 토큰이 생기는 곳이다(`ensure_parent` 로 0700).

표준 라이브러리만 쓴다. `gmail.py` 는 맨 `python3` 으로 돌고 이 모듈을 import 한다.
상수는 import 때 정해진다 — 테스트는 환경변수를 바꾼 뒤 `importlib.reload` 한다.
"""
import os

_WD_HOME = os.environ.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog")
STATE_DIR = os.environ.get("WATCHDOG_GOOGLE_DIR") or os.path.join(_WD_HOME, "google")
LEGACY_DIR = os.path.expanduser("~/.claude/tools/gmail")


def state_path(name, legacy=None):
    """읽을 자리 — 정본 자리에 있으면 그것, 없고 옛 자리에 있으면 옛것, 둘 다 없으면 정본 자리.

    `legacy` 는 옛 자리에서 이름이 달랐던 파일의 옛 이름이다(자격증명 `gcal_credentials.json`)."""
    new = os.path.join(STATE_DIR, name)
    if os.path.exists(new):
        return new
    old = os.path.join(LEGACY_DIR, legacy or name)
    if os.path.exists(old):
        return old
    return new


def credentials_path():
    """OAuth 클라이언트 파일 — `WATCHDOG_GOOGLE_CREDENTIALS` 가 먼저다."""
    return (os.environ.get("WATCHDOG_GOOGLE_CREDENTIALS")
            or state_path("credentials.json", "gcal_credentials.json"))


def ensure_parent(path):
    """쓰기 전에 부른다 — 디렉터리가 없으면 0700 으로 만든다(토큰이 처음 생기는 자리)."""
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d, mode=0o700, exist_ok=True)


def python():
    """구글 라이브러리가 있는 실행기 — `WATCHDOG_GOOGLE_PY`, 정본 자리의 venv, 옛 `.venv` 순.

    둘 다 없으면 정본 자리의 venv 경로를 돌려준다(`plugins/google/bin/setup-venv` 가 만드는 곳)."""
    env = os.environ.get("WATCHDOG_GOOGLE_PY")
    if env:
        return env
    new = os.path.join(STATE_DIR, "venv", "bin", "python")
    if os.path.exists(new):
        return new
    old = os.path.join(LEGACY_DIR, ".venv", "bin", "python")
    if os.path.exists(old):
        return old
    return new
