"""관제소 상태 뿌리(이슈 #20204 판 1, 설계서 2.1).

한 리눅스 계정에 관제소를 여러 벌 깔 수 있게, 상태 파일(DB·토큰·site.toml·로그·색인 …)의 자리를 뿌리
하나에서 끌어낸다. 환경변수 `WATCHDOG_HOME` 이 비어 있지 않으면 그 절대경로, 없으면 `~/.watchdog` 이다 —
**기본값이 지금 자리라 기존 설치는 이행 없이 그대로다.**

- 값은 절대경로만 받는다(`check`). 부를 때마다 환경을 읽는다. 모듈 상수로 받은 값은 import 때 한 번 정해진다(지금과 같다).
- 낱개 환경변수(`WATCHDOG_TRACKER_DB`·`WATCHDOG_SITE`·`WATCHDOG_TOKEN_FILE` …)는 계약이라 그대로이고, 그
  기본값만 이 뿌리에서 끌어낸다.
- 트리 모듈을 싣지 않는 독립 스크립트(훅, 별도 인터프리터로 도는 플러그인 도구)는 같은 규칙을 한 줄
  폴백(`os.environ.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog")`)으로 둔다. 셸은
  `${WATCHDOG_HOME:-$HOME/.watchdog}`. 그 밖에 글자가 다시 생기면 `tests/test_wdhome_literals.py` 가 잡는다.

**표준 라이브러리만 쓰고 관제소 모듈을 import 하지 않는다**(`config.py` 가 경로로 싣는다 — `sitecfg` 와 같은 꼴).
"""
import os

ENV = "WATCHDOG_HOME"
# 펼치지 않은 기본 뿌리 — 안내 글과 운영 가드가 쓴다.
DEFAULT = "~/.watchdog"


def default_root():
    """`WATCHDOG_HOME` 과 상관없는 기본 뿌리(펼친 경로)."""
    return os.path.expanduser(DEFAULT)


def root():
    """지금 뿌리 — `WATCHDOG_HOME` 이 비어 있지 않으면 그 값, 아니면 기본 뿌리.

    **절대경로만 받는다**(`ValueError`). 셸과 훅의 한 줄 폴백은 값을 손대지 않고 쓰므로, `~` 나 상대경로를
    여기서만 펼치면 쓰는 쪽과 읽는 쪽이 다른 자리를 본다(멈춤 표식이 소리 없이 안 닿는다)."""
    v = os.environ.get(ENV, "")
    if v:
        return check(v)
    return default_root()


def check(v):
    """`WATCHDOG_HOME` 값 검사 — 절대경로면 그대로(끝 `/` 만 뗀다), 아니면 `ValueError`."""
    if not os.path.isabs(v):
        raise ValueError(f"WATCHDOG_HOME 은 절대경로여야 한다 — {v!r}")
    return v.rstrip("/") or "/"


def path(*parts):
    """뿌리 아래 경로. 인자가 없으면 뿌리 자체."""
    return os.path.join(root(), *parts)


def shown(*parts):
    """사람에게 보일 자리 글자 — 기본 뿌리면 `~/.watchdog/…`(지금 안내 글 그대로), 아니면 절대경로."""
    if is_default():
        return "/".join((DEFAULT,) + parts)
    return path(*parts)


def is_default():
    """지금 뿌리가 기본 뿌리인가(실경로로 견준다)."""
    return os.path.realpath(root()) == os.path.realpath(default_root())
