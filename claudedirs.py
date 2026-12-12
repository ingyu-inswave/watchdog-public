"""계정 문맥(이슈 #1163) — 무인 계정 풀에서 세션을 읽고 다루는 코드가 어느 Claude 계정
디렉터리(`CLAUDE_CONFIG_DIR`)를 보는지 이 스레드에 매다는 자리다.

문맥이 없으면(개인 모드) 아무것도 바뀌지 않는다 — 루트 함수마다 지금 기본값(`~/.claude/...`)을
그대로 쓰고 발사 argv 에도 env 가 붙지 않는다. 그래서 이 모듈은 홈 경로를 따로 들지 않는다.
관제소 저장소 설정 `config.CLAUDE_HOME_PATH`(claude-home 체크아웃 자리)와는 다른 것이다.

루트 함수의 우선순위는 「시험용 env(`WATCHDOG_CLAUDE_*`) → 계정 문맥 `sub()` → 지금 기본값」이다.

이 모듈은 다른 관제소 모듈을 import 하지 않는다 — 루트 함수를 가진 모듈들이 모두 이 위에 얹힌다."""
import contextlib
import os
import re
import threading

# 계정 디렉터리는 ssh/`eval` 셸 경계를 넘어 `CLAUDE_CONFIG_DIR=<dir>` 한 낱말로 실린다 —
# 공백·`;`·`$()` 가 섞이면 뒤 슬롯이 밀리거나 명령이 끼어든다. `claude_run.RESUME_CWD_RE` 와 같은 글자.
SAFE_DIR_RE = re.compile(r"\A/[A-Za-z0-9._@+/-]+\Z")

_local = threading.local()


def current():
    """이 스레드의 계정 디렉터리. 문맥 밖이면 None."""
    return getattr(_local, "dir", None)


@contextlib.contextmanager
def account(config_dir):
    """`with account(dir):` 안에서 이 스레드의 계정 디렉터리를 `dir` 로 한다. None 이면 아무것도
    안 바꾼다(바깥 문맥이 있으면 그대로 이어진다). `SAFE_DIR_RE` 밖 값은 ValueError."""
    if config_dir is None:
        yield
        return
    if not isinstance(config_dir, str) or not SAFE_DIR_RE.match(config_dir):
        raise ValueError(f"계정 디렉터리가 안전한 절대경로 꼴이 아니다: {config_dir!r}")
    prev = current()
    _local.dir = config_dir
    try:
        yield
    finally:
        _local.dir = prev


def sub(name):
    """문맥이 있으면 `<current>/<name>`, 없으면 None."""
    d = current()
    return f"{d}/{name}" if d else None


def env_prefix():
    """발사 argv 에서 `SSH` 다음·명령 바로 앞에 끼울 env 할당. 문맥이 없으면 빈 목록."""
    d = current()
    return [f"CLAUDE_CONFIG_DIR={d}"] if d else []


def project_slug(path):
    """저장소 절대경로 → Claude 프로젝트 디렉터리 이름(영숫자 밖 글자를 `-` 로, `~` 는 홈으로 편다)."""
    return re.sub(r"[^A-Za-z0-9]", "-", os.path.expanduser(path))
