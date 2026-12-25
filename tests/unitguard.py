"""시험 속 진짜 systemd 유닛 막이(이슈 #20710) — 루트 `conftest.py` 가 싣자마자 `install()` 을 부른다.

`systemd-run` 으로 뜬 유닛은 시험 환경 밖이다. tmp 로 돌린 DB·토큰 자리도 `wdhome.LiveStateInTest` 막이도 그 자식에는 닿지 않아, 배치
발사를 부른 시험이 운영 `~/.watchdog` 에 쓰는 일을 작업 트리 코드로 띄운다(12-24 실측). 발사 함수마다 대역을 두는 것은 새 발사 자리가
잊으면 뚫리므로, 부르는 명령 하나를 두 겹으로 막는다.

1. 이 프로세스 — `subprocess.Popen` 이 진짜 `systemd-run` 을 띄우려 하면 `LiveStateInTest` 를 던지고 부른 자리를 적는다.
2. 자식 프로세스와 셸 — PATH 맨 앞에 가짜 `systemd-run` 을 둔다. 받은 인자와 부모 명령을 적고 97 로 끝난다.

발사 자리는 대개 `except Exception` 으로 실패를 접어 시험이 초록으로 지나간다. 그래서 두 겹 다 기록을 남기고, conftest 의 훅이
시험 끝에 기록을 보고 그 시험을 지게 한다. 시험이 `subprocess.run` 을 대역으로 바꿨거나 제 가짜 `systemd-run` 을 PATH 앞에
두었으면 이 막이에 닿지 않는다. 진짜 유닛이 꼭 필요한 시험은 `@pytest.mark.real_systemd("<까닭>")` 를 단다.

닿지 않는 자리: 환경을 새로 짜서 PATH 를 갈아 끼운 자식이 셸이나 스크립트 안에서 부르는 `systemd-run`. `systemctl` 은 보지 않는다."""
import atexit
import os
import shutil
import subprocess
import tempfile
import traceback

import wdhome

NAME = "systemd-run"
DIR_ENV = "WATCHDOG_TEST_UNITGUARD"             # 막이 폴더 — 자식 pytest 가 물려받은 겹을 걷고 제 것을 세운다
OPEN_ENV = "WATCHDOG_TEST_REAL_SYSTEMD"         # 1 이면 연다 — `real_systemd` 표식을 단 시험 동안만 선다
HERE = os.path.dirname(os.path.abspath(__file__))
WD = os.path.dirname(HERE)
RC = 97
_FRAMES = 4
_SKIP = (os.path.abspath(__file__), os.path.join(HERE, "helpers.py"))      # 대역 겹(`helpers.guard_popen`)은 부른 자리가 아니다

_dir = ""
_real = ""
_popen_init = subprocess.Popen.__init__

_SHIM = """#!/bin/sh
# 시험 속 가짜 systemd-run (tests/unitguard.py, 이슈 #20710)
real='{real}'
PATH="$PATH:/usr/bin:/bin"
if [ "${open_env}" = 1 ] && [ -n "$real" ]; then exec "$real" "$@"; fi
{{
  printf '%s\\t' "${{PYTEST_CURRENT_TEST:-}}"
  printf '자식 프로세스: %s\\t' "$(tr '\\0\\n\\t' '   ' < /proc/$PPID/cmdline 2>/dev/null | cut -c1-300)"
  printf '%s ' {name} "$@" | tr '\\n\\t' '  '
  printf '\\n'
}} >> '{log}'
echo "시험 안에서 진짜 systemd 유닛을 띄우려 했다 — tests/unitguard.py 가 막았다(이슈 #20710)" >&2
exit {rc}
"""


def _log():
    return os.path.join(_dir, "calls")


def install():
    """막이를 세운다(프로세스에 한 번). 물려받은 PATH 겹은 걷고, 진짜 `systemd-run` 이 없는 기계에서는 PATH 를 그대로 둔다."""
    global _dir, _real
    if _dir:
        return
    os.environ.pop(OPEN_ENV, None)
    old = os.environ.pop(DIR_ENV, "")
    dirs = [d for d in os.environ.get("PATH", os.defpath).split(os.pathsep) if not old or d != os.path.join(old, "bin")]
    _real = shutil.which(NAME, path=os.pathsep.join(dirs)) or ""
    _dir = tempfile.mkdtemp(prefix="watchdog-test-unitguard-")
    atexit.register(_drop, os.getpid(), _dir)
    if _real:
        b = os.path.join(_dir, "bin")
        os.mkdir(b)
        p = os.path.join(b, NAME)
        with open(p, "w", encoding="utf-8") as f:
            f.write(_SHIM.format(real=_real, open_env=OPEN_ENV, name=NAME, log=_log(), rc=RC))
        os.chmod(p, 0o755)
        dirs.insert(0, b)
        os.environ[DIR_ENV] = _dir
    os.environ["PATH"] = os.pathsep.join(dirs)
    subprocess.Popen.__init__ = _guarded_init


def _drop(owner, d):
    if os.getpid() == owner:
        shutil.rmtree(d, ignore_errors=True)


def _is_real(args, env):
    """이 `Popen` 이 진짜(또는 PATH 겹의) `systemd-run` 을 띄우나. 시험이 만든 대역 파일이면 아니다."""
    if not _real or isinstance(args, (str, bytes, os.PathLike)) or not args:
        return False                            # 글 하나로 준 명령은 PATH 겹이 받는다
    try:
        cmd = os.fsdecode(args[0])
    except TypeError:
        return False
    if os.path.basename(cmd) != NAME:
        return False
    at = cmd if os.path.dirname(cmd) else shutil.which(cmd, path=(env if env is not None else os.environ).get("PATH"))
    if not at:
        return False
    return os.path.realpath(at) in (os.path.realpath(_real), os.path.realpath(os.path.join(_dir, "bin", NAME)))


def _where():
    """부른 자리 — 이 저장소 파일의 안쪽 몇 칸(`batch.py:2231 _spawn_repo_job`), 시험 쪽에서 발사 쪽으로."""
    out = []
    for f in traceback.extract_stack():
        path = f.filename
        if path.startswith(WD + os.sep) and path not in _SKIP:
            out.append(f"{os.path.relpath(path, WD)}:{f.lineno} {f.name}")
    return " → ".join(out[-_FRAMES:]) or "저장소 밖"


def _guarded_init(self, args, *a, **kw):
    if os.environ.get(OPEN_ENV) != "1" and _is_real(args, kw.get("env")):
        self.returncode = None                  # 짓다 만 객체다 — `Popen.__del__` 이 읽는 두 값만 채운다
        self._child_created = False
        row = [os.environ.get("PYTEST_CURRENT_TEST", ""), _where(), " ".join(os.fsdecode(x) for x in args)]
        with open(_log(), "a", encoding="utf-8") as f:
            f.write("\t".join(" ".join(x.split()) for x in row) + "\n")
        raise wdhome.LiveStateInTest(message([row]))
    _popen_init(self, args, *a, **kw)


def take():
    """쌓인 기록을 꺼내고 비운다 — [[시험, 부른 자리, 명령], …]."""
    try:
        with open(_log(), encoding="utf-8", errors="replace") as f:
            rows = [(line.rstrip("\n").split("\t") + ["", ""])[:3] for line in f if line.strip()]
        os.unlink(_log())
    except FileNotFoundError:
        return []
    return rows


def open_for(mark):
    """`real_systemd` 표식이 있으면 열고 없으면 닫는다. 까닭 없는 표식은 `ValueError` 다."""
    os.environ.pop(OPEN_ENV, None)
    if mark is None:
        return
    if not (mark.args and str(mark.args[0]).strip()):
        raise ValueError('real_systemd 표식에는 까닭을 적는다 — @pytest.mark.real_systemd("<까닭>")')
    os.environ[OPEN_ENV] = "1"


def message(rows):
    out = ["시험 안에서 진짜 systemd 유닛을 띄우려 했다(이슈 #20710) — 유닛은 시험 환경 밖이라 운영 상태에 닿는다."]
    for test, where, cmd in rows:
        out += [f"  시험: {test or '모름'}", f"  부른 자리: {where}", f"  명령: {cmd[:400]}"]
    out.append("발사 함수나 그 모듈의 subprocess 를 대역으로 바꿔라. 진짜 유닛이 꼭 필요한 시험이면 "
               '@pytest.mark.real_systemd("<까닭>") 를 달아라.')
    return "\n".join(out)
