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
import fcntl
import os
import sys

ENV = "WATCHDOG_HOME"
# 펼치지 않은 기본 뿌리 — 안내 글과 운영 가드가 쓴다.
DEFAULT = "~/.watchdog"
# 여는 자리마다의 잠금 — 운영 콘솔의 따로 깐 파이썬은 `fcntl` 에 이 이름이 없다(이슈 #20916). 수는 리눅스의 모든 기계에서 같다.
OFD_SETLK = getattr(fcntl, "F_OFD_SETLK", 37)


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


# ------------------------------------------------- 시험 속 운영 자리 막이(이슈 #20411)
#
# 시험 격리는 루트 `conftest.py` 가 `WATCHDOG_TRACKER_DB`·토큰 자리를 tmp 로 돌려서 한다. 그 파일을 빼고 돌리면
# (`-c /dev/null`, 다른 저장소 디렉터리에서 `PYTHONPATH` 로 싣기) 기본값인 운영 자리에 그대로 쓴다 — 12-08 운영 DB
# 에 사용자·토큰이, 12-12 「배치 게이트 빨강」 이슈 20건이 그렇게 생겼다. 메모리 규칙으로는 안 막혀서 쓰는 자리에서 막는다.
# 운영 자리는 계정의 실제 홈(`pwd` 의 홈 디렉터리)의 `~/.watchdog`·`~/.watchdog-server` 다. `$HOME` 과 `WATCHDOG_HOME` 은
# 넣지 않는다 — 시험이 가짜 홈·tmp 뿌리로 돌리는 자리라 넣으면 멀쩡한 시험이 걸린다(서버 경계 시험이 HOME=tmp 로 서버를 띄운다).
# 막이 자체를 재는 시험만 `WATCHDOG_TEST_LIVE_HOME` 으로 가짜 「실제 홈」을 더한다.
LIVE_HOME_TEST_ENV = "WATCHDOG_TEST_LIVE_HOME"


class LiveStateInTest(RuntimeError):
    """시험(pytest) 안에서 운영 상태 파일에 닿으려 했다."""


_READS = ("show", "status", "cat", "list-units", "list-unit-files", "list-timers", "list-jobs")


def in_pytest():
    """지금 pytest 안인가 — 시험 몸(`PYTEST_CURRENT_TEST`, 자식 프로세스에도 물려간다)이나 pytest 가 실린 프로세스."""
    return bool(os.environ.get("PYTEST_CURRENT_TEST")) or "_pytest" in sys.modules


def _live_homes():
    homes = set()
    try:
        import pwd
        homes.add(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError):
        homes.add(os.path.expanduser("~"))   # 계정 표가 없는 자리(컨테이너 등)는 HOME 이 실제 홈이다
    if os.environ.get(LIVE_HOME_TEST_ENV):
        homes.add(os.environ[LIVE_HOME_TEST_ENV])
    return homes


def _live_files(name):
    return {os.path.realpath(os.path.join(h, d, name)) for h in _live_homes() for d in (".watchdog", ".watchdog-server")}


def own_in_test(p):
    """→ `p` 그대로. pytest 안에서 `p` 가 운영 뿌리(`~/.watchdog`)의 아래거나 사람의 `~/.claude`·`~/.claude.json` 이면 `LiveStateInTest` 를 던진다. 파일의 이름은 안 가린다."""
    if in_pytest():
        real = os.path.realpath(p)
        for h in _live_homes():
            if real.startswith((os.path.realpath(os.path.join(h, ".watchdog")) + os.sep, os.path.realpath(os.path.join(h, ".claude")))):
                raise LiveStateInTest(f"시험 안에서 운영 자리({p})에 닿으려 했다 — HOME 과 WATCHDOG_HOME 을 임시 폴더로 돌려라")
    return p


def own_units_in_test(argv):
    """→ `argv` 그대로. pytest 안(자식 프로세스까지)에서 진짜 `systemctl` 로 유닛을 바꾸려 하면 `LiveStateInTest` 를 던진다. 시험은 PATH 앞에 가짜를 둔다.
    뿌리를 임시로 돌려도 사용자 systemd 는 하나라, 유닛의 이름이 같으면 운영의 콘솔이 멈춘다(이슈 #20676)."""
    if in_pytest() and argv[0] == "systemctl" and not any(a in _READS or a.startswith("is-") for a in argv[1:]):
        import shutil
        if (shutil.which("systemctl") or "").startswith(("/usr/bin/", "/bin/")):
            raise LiveStateInTest(f"시험 안에서 이 PC 의 진짜 유닛을 바꾸려 했다({' '.join(argv)[:200]})")
    return argv


def refuse_live_in_test(p, what):
    """pytest 안에서 `p` 가 운영 상태 파일이면 `LiveStateInTest` 를 던진다 — 열거나 읽기 전에 부른다."""
    if not p or not in_pytest():
        return
    real = os.path.realpath(p)
    if real in _live_files(os.path.basename(real)):
        raise LiveStateInTest(
            f"시험 안에서 운영 {what}({p})에 닿으려 했다 — 루트 conftest.py 와 함께 돌려라"
            f"(관제소 디렉터리에서 python3 -m pytest <시험 경로>). 이슈 #20411")
