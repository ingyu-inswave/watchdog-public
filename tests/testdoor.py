"""전체 시험을 DB 문으로(이슈 #20676 판 2) — `WATCHDOG_TEST_DOOR=1` 이면 루트 `conftest.py` 가 이 모듈을 쓴다.

pytest 프로세스(xdist 워커)마다 진짜 문(`dbdoor.py serve`) 하나를 자식으로 띄우고 `WATCHDOG_DB_DOOR` 로 알린다. 그 뒤로 시험 몸과 시험이
띄운 자식의 `tracker.connect` 가 모두 소켓을 지난다. 변수를 안 세운 판은 이 모듈을 싣지도 않는다.

파일을 바로 다뤄야 하는 시험은 `door_direct.txt` 에 까닭과 함께 적고, 그 시험만 문을 끄고 돈다. **문의 결함을 거기 적어 넘기지 않는다.**"""
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import dbdoor

HERE = os.path.dirname(os.path.abspath(__file__))
WD = os.path.dirname(HERE)
ENV = "WATCHDOG_TEST_DOOR"
LIST = os.path.join(HERE, "door_direct.txt")
SEP = " — "
LOG_ENV = "WATCHDOG_TEST_DOOR_LOG"      # 문의 stderr 와 프로세스마다의 셈(`dbdoor.stats`)을 남길 폴더 — 없으면 stderr 로만 나온다
START_SEC = 60          # 바쁜 기계에서 파이썬이 뜨는 시간까지

_proc = None
_sock = ""
_direct = None
_now = ""               # 지금 도는 시험(문을 끄고 도는 시험이면 빈 글)
_around = {}            # 문을 지나야 하는 시험인데 `tracker.connect` 가 파일로 연 것 — 시험 이름 → 번수


def parse(text):
    """`<nodeid 나 파일> — <까닭>` 줄들 → {이름: 까닭}. `#` 줄과 빈 줄은 건너뛰고, 꼴이 다르거나 두 번 적으면 `ValueError` 다."""
    out = {}
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, why = line.partition(SEP)
        name, why = name.strip(), why.strip()
        if not sep or not name or not why:
            raise ValueError(f"{n}째 줄: `<nodeid 나 파일>{SEP}<까닭>` 꼴이 아니다 — {line}")
        if name in out:
            raise ValueError(f"{n}째 줄: 두 번 적었다 — {name}")
        out[name] = why
    return out


def direct():
    global _direct
    if _direct is None:
        with open(LIST, encoding="utf-8") as f:
            _direct = parse(f.read())
    return _direct


def goes_direct(nodeid, names):
    """이 시험이 목록에 드나 — 파일째, 클래스째, 시험 하나(파라미터를 빼고 적으면 그 시험의 모든 파라미터)."""
    bare = nodeid.partition("[")[0]
    parts = bare.split("::")
    return nodeid in names or any("::".join(parts[:i]) in names for i in range(1, len(parts) + 1))


def _watch(event, args):
    """감사 훅: 문을 지나는 시험에서 `tracker` 가 파일을 바로 열면 센다. `LOG_ENV` 를 준 판에서만 건다."""
    if event == "sqlite3.connect" and _now:
        f = sys._getframe(1)
        if os.path.basename(f.f_code.co_filename) == "tracker.py":
            _around[_now] = _around.get(_now, 0) + 1


def _stop(owner):
    if _proc is None or os.getpid() != owner:       # fork 한 자식의 끝이 부모의 문을 끄지 않게
        return
    _proc.kill()
    _proc.wait()
    _proc.stdin.close()
    if os.environ.get(LOG_ENV):             # 문을 정말 지났나와 그 값을 세는 자리
        with open(os.path.join(os.environ[LOG_ENV], "stats.jsonl"), "a") as f:
            f.write(json.dumps({"pid": owner, "door": _proc.pid, **dbdoor.stats(), "around": _around}, ensure_ascii=False) + "\n")
    shutil.rmtree(os.path.dirname(_sock), ignore_errors=True)


def _start():
    """문을 띄우고 소켓 자리를 돌려준다. 유닉스 소켓의 이름은 107바이트까지라 긴 TMPDIR 이면 `/tmp` 를 쓴다."""
    global _proc, _sock
    base = tempfile.gettempdir()
    d = tempfile.mkdtemp(prefix="wdtd-", dir=base if len(os.fsencode(base)) < 80 else "/tmp")
    _sock = os.path.join(d, "s")
    env = {**os.environ, "PYTEST_CURRENT_TEST": "door"}
    env.pop(dbdoor.TEST_ENV, None)
    log = os.environ.get(LOG_ENV)
    if log:
        sys.addaudithook(_watch)
    err = open(os.path.join(log, f"door-{os.getpid()}.log"), "a") if log else None
    _proc = subprocess.Popen([sys.executable, os.path.join(WD, "dbdoor.py"), "serve", "--sock", _sock, "--any-path", "--until-eof"],
                             cwd=WD, env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err, start_new_session=True)
    if err is not None:
        err.close()
    atexit.register(_stop, os.getpid())
    until = time.monotonic() + START_SEC
    while not os.path.exists(_sock):
        if _proc.poll() is not None or time.monotonic() > until:
            raise RuntimeError(f"시험의 DB 문이 안 떴다(종료 코드 {_proc.poll()})")
        time.sleep(0.02)


def enter(nodeid):
    """시험 하나를 돌기 앞. 문이 죽었으면 까닭을 돌려준다 — 남은 시험이 저마다 1분씩 두드리다 지지 않게 pytest 를 세운다."""
    global _now
    if goes_direct(nodeid, direct()):
        os.environ.pop(dbdoor.TEST_ENV, None)
        return ""
    if _proc is None:
        _start()
    if _proc.poll() is not None:
        return f"시험의 DB 문이 죽었다(종료 코드 {_proc.returncode}) — {nodeid} 앞에서"
    os.environ[dbdoor.TEST_ENV], _now = _sock, nodeid
    return ""


def leave():
    global _now
    _now = ""
    os.environ.pop(dbdoor.TEST_ENV, None)
