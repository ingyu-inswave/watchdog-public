"""창구 — 관제소 PC 가 작업자 PC 의 것을 읽는 길(이슈 #20676 판 5, 설계서 3.3·6절).

    관제소의 화면 → run/far/<PC>.sock =(창구의 ssh -L)=> 작업자의 run/far.sock ← `farside.py serve`

- **다시 물어도 되는 일만 이리로 온다.** 화면 읽기와 git 의 바이트다. 세상을 바꾸는 일은 많아야 한 번 도는 부탁(`errand.py`)으로 간다.
- **명령을 안 받는다.** 받는 것은 `VERBS` 의 동사와 거기 적은 칸뿐이다. 저장소는 등록 키로 받고 자리는 이 PC 가 제 작은 사본에서 찾는다.
- **「모른다」와 「없다」를 가른다.** 못 읽은 것은 `Away`(PC 나 창구가 안 닿는다), `Gone`(닿았고 그것이 없다), `Failed`(닿았고 읽다가 졌다) 셋이고 셋 다
  예외다. 빈 답으로 읽지 않는다.
- **DB 를 안 연다.** 이 PC 의 `tracker.db` 는 다리가 놓은 작은 읽기 사본이다.

**말.** 이음 하나에 한 번이다. 관제소가 JSON 한 줄을 보내고 작업자가 한 줄로 답한 뒤 바이트를 잇는다.

    → {"v":1,"do":"changes","repo":"edge","path":"/home/…"}
    ← {"ok":true,"len":L} 뒤에 L 바이트     또는 {"ok":true,"raw":true} 뒤에 끊길 때까지 양쪽으로
    ← {"ok":false,"code":"gone|refused|version|busy|failed","why":"…"}

**동사를 더하려면** `VERBS` 에 한 줄을 더한다. 몸통이 부르는 모듈은 몸통 안에서 싣고(이 파일은 다리와 콘솔도 싣는다) `pclink.ERRAND_CODE` 에도 적는다.

**서버의 살림.** 부탁의 자식(`errand.py serve`)이 듣는 소켓을 묶어 쥐고(`keep`) 서버를 제 자식 프로세스로 띄운다. 큰 읽기가 띄우기와 보내기를 늦추지
않게 프로세스가 따로다. 서버가 죽으면 다시 띄우고, 그동안 온 이음은 소켓의 줄에서 기다린다. 부모가 어떻게 끝나든 서버는 더 받지 않는다. 받아 둔 이음은
다리가 이어져 있으면 끝까지 보내고, 다리가 끝났으면 바로 끊는다.

**다리의 끝은 짝(`pcagent link`)의 끝이다.** 관제소 PC 가 말없이 사라지면 짝이 20초쯤에 알아채고 다리의 ssh 만 끝낸다. 창구의 ssh 는 따로라 그 `sshd` 는
모르고, 그 위의 git 과 잠금이 몇 시간씩 남는다. 그래서 서버가 짝의 프로세스를 지켜보다 그것이 끝나면 이음을 모두 끊고 그것을 나르던 `sshd` 까지 끝낸다.

**이름의 임자.** `run/far.sock` 은 살아 있는 자식 가운데 가장 늦게 뜬 것의 것이다. 자식마다 제 소켓을 `run/far.<뜬 때>.<pid>.sock` 에 두고 그 하드 링크를
`far.sock` 으로 놓는다. 살아 있는 동안 `WATCH_SEC` 마다 보고(`claim`), 이름이 제 것이 아닌데 나보다 늦게 뜬 산 자식이 없으면 다시 놓는다 — 늦게 다 실은
옛 자식은 못 가져가고, 임자 없는 이름은 산 자식이 되살린다. 바뀌는 것은 이름뿐이라 이미 받은 이음은 그대로 간다."""
import contextlib
import json
import os
import re
import select
import shlex
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Callable, NamedTuple

import farpipe
import pcagent
import wdhome

VERSION = farpipe.VERSION
READS, GITS, FLOWS = 16, 4, 64  # 동시에 도는 읽기, git, 흐르는 포트. 넘으면 기다리지 않고 `busy` 다
CONNS = 128                     # 머리를 아직 안 보낸 것까지 센 이음
HEAR_SEC = 10                   # 이은 뒤 머리를 다 보내기까지
SEND_SEC = 60                   # 부르는 쪽이 답을 안 읽는 것을 참는 시간
GIT_SEC = 2 * 3600              # git 하나의 상한. 멎은 부르는 쪽이 자리를 영영 쥐지 않게
DRAIN_SEC = 3600                # 부모가 끝난 뒤 받아 둔 이음을 기다리는 상한. 다리가 끝나면 그 전에 끊는다
CUT_SEC = 12                    # 끊은 이음의 몸통이 치우기를 기다리는 시간. `_watch` 가 git 을 끝내는 두 걸음보다 길다
BODY_MAX = 64 << 20             # `ask` 가 받는 몸통. 더 큰 것은 `raw` 로 흘린다
AGAIN_MIN_SEC, AGAIN_MAX_SEC, STEADY_SEC = 1, 60, 60    # 죽은 서버를 다시 띄우기까지 · 이만큼 살았으면 처음부터 센다
BACKLOG = 128
WATCH_SEC = 2                   # 이름이 제자리에 있나를 보는 사이
WHY_MAX = 500

_OWN = re.compile(r"far\.([0-9]+)\.([0-9]+)\.sock")    # 자식마다의 제 소켓 — 뜬 때(부팅 뒤 틱), pid
_PC = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")            # `pcs.NAME_RE` 의 꼴
_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,31}")    # `tracker.PROJECT_KEY_RE` 의 꼴
_PROTO = re.compile(r"version=[0-9]")


class Trouble(Exception):
    """못 읽었다. `why` 는 화면에 그대로 설 까닭이고 `code` 는 까닭의 이름이다."""
    code = "failed"

    def __init__(self, why, code=""):
        super().__init__(why)
        self.why, self.code = str(why), code or self.code


class Away(Trouble):
    """PC 나 창구가 안 닿는다. 마지막으로 떠 둔 것이 있으면 그것을 때와 함께 보인다."""
    code = "away"


class Gone(Trouble):
    """닿았고, 물은 것이 그 PC 에 없다."""
    code = "gone"


class Failed(Trouble):
    """닿았고 읽다가 졌다. `code` 는 refused(안 받는 물음)·version(두 PC 의 코드가 다르다)·busy(자리가 없다)·failed 다. `show` 는 `showreg.check_live` 의
    까닭(far·down·moved·console·unsure)과 lost(등록한 것이 지워졌다)도 쓴다."""


# ── 자리 ────────────────────────────────────────────────────────────────────

def worker_sock():
    return wdhome.path("run", "far.sock")


def hub_sock(pc):
    return wdhome.path("run", "far", f"{pc}.sock")


# ── 관제소 쪽 ───────────────────────────────────────────────────────────────

def _named(pc):
    if not isinstance(pc, str) or not _PC.fullmatch(pc):
        raise ValueError(f"창구로 물을 PC 의 이름이 아니다: {pc!r}")     # 빈 글(관제소 PC)이면 부르는 쪽이 제 길로 간다
    return pc


def away_why(pc):
    """다리가 적어 둔 상태에서 찾은, 창구가 안 닿는 까닭 한 줄."""
    from repo_state import josa     # 함수 안 — 작업자의 서버는 안 싣는다
    try:
        with open(wdhome.path("run", f"link-{_named(pc)}.json"), encoding="utf-8") as f:
            row = json.load(f)
        state, far = row.get("state"), row.get("far")
    except (OSError, ValueError, AttributeError):
        return josa(pc, "으로", "로") + " 가는 다리가 없다"
    if state != "이어짐":                                # `pclink.LINKED`
        return josa(pc, "이", "가") + " 닿지 않는다"        # ssh 의 까닭은 `pc-link status` 가 말한다
    if not isinstance(far, dict):
        return josa(pc, "으로", "로") + " 가는 다리가 창구를 안 나른다"
    return str(far.get("why") or f"{pc} 의 창구가 안 닿는다")


def _open(pc, do, args, timeout):
    """→ `(소켓, 답의 머리, 시한)`."""
    path, until = hub_sock(_named(pc)), time.monotonic() + timeout
    try:
        sock, row = farpipe.dial(path, {**args, "do": do}, until)
    except TimeoutError:
        raise Away(f"{pc} 의 창구가 {timeout:g}초 안에 답하지 않았다") from None
    except OSError:
        raise Away(away_why(pc)) from None
    except ValueError as e:
        raise Failed(f"{pc} 의 창구가 모르는 말로 답했다({e})") from None
    if row.get("ok") is True:
        return sock, row, until
    sock.close()
    why, code = str(row.get("why") or "까닭 없이 거절했다"), str(row.get("code") or "failed")
    raise Gone(why) if code == "gone" else Failed(why, code)


def ask(pc, do, args, *, timeout):
    """창구에 하나를 묻는다 → `(답의 머리, 몸통 바이트)`. 못 읽으면 `Away`·`Gone`·`Failed` 다. `timeout` 은 다 받을 때까지의 초다."""
    sock, row, until = _open(pc, do, args, timeout)
    with sock:
        size = row.get("len")
        if type(size) is not int or not 0 <= size <= BODY_MAX:
            raise Failed(f"{pc} 의 창구가 답의 크기를 틀리게 말했다")
        body = bytearray()
        try:
            while len(body) < size:
                sock.settimeout(farpipe.left(until))
                if not (data := sock.recv(min(size - len(body), 1 << 20))):
                    raise ConnectionError
                body += data
        except TimeoutError:
            raise Away(f"{pc} 의 창구가 {timeout:g}초 안에 다 보내지 못했다") from None
        except OSError:
            raise Away(f"{pc} 의 창구가 답하다가 끊겼다") from None
        return row, bytes(body)


def stream(pc, do, args, *, timeout=farpipe.DIAL_SEC):
    """창구에 이어 양쪽으로 흐르는 소켓을 받는다. `timeout` 은 답의 머리까지이고 그 뒤의 시한은 부르는 쪽이 건다. 닫는 것도 부르는 쪽이다."""
    sock, row, _until = _open(pc, do, args, timeout)
    if row.get("raw") is not True:
        sock.close()
        raise Failed(f"{pc} 의 창구가 {do} 를 흘려보내지 않는다")
    sock.settimeout(None)
    return sock


def git_env(pc):
    """`git fetch far:<저장소 키> …` 가 그 PC 의 저장소에 닿는 환경(통째). 사람과 기계의 git 설정과 자격은 안 읽는다 — `url.*.insteadOf` 하나가 주소를
    딴 데로 돌린다."""
    pipe = [sys.executable, "-IS", os.path.abspath(farpipe.__file__), os.path.abspath(hub_sock(_named(pc)))]
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            "GIT_SSH_COMMAND": shlex.join(pipe), "GIT_SSH_VARIANT": "ssh", "GIT_ALLOW_PROTOCOL": "ssh",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}


def git_fault(pc, stderr):
    """`git_env` 로 부른 git 이 졌을 때의 표준 오류 → `Away`·`Gone`·`Failed`. 창구를 지난 뒤 git 이 스스로 진 것은 그 마지막 줄을 든 `Failed` 다."""
    lines = [x.strip() for x in stderr.splitlines() if x.strip()]
    said = [x[6:].partition(": ")[::2] for x in lines if x.startswith("[far] ")]
    if not said:
        return Failed(lines[-1] if lines else "git 이 까닭 없이 졌다")
    code, why = said[-1]
    return Away(away_why(pc)) if code == "away" else Gone(why) if code == "gone" else Failed(why, code)


# ── 동사 ────────────────────────────────────────────────────────────────────

class Verb(NamedTuple):
    """`keys` 는 꼭 있어야 하는 칸, `maybe` 는 없어도 되는 칸이다. 그 밖의 칸이 있으면 거절한다. `check(값) -> 값` 은 값의 꼴을 보고 틀리면
    `Refused` 를 던진다. `body(값) -> (답의 칸, 바이트)`, `raw` 면 `body(값, _Conn)` 이고 할 수 있는 것을 확인한 뒤 `conn.start()` 로 흐름을 연다.
    `raw` 가 칸 이름이면 그 칸이 온 물음만 흐른다."""
    keys: tuple
    check: Callable
    body: Callable
    maybe: tuple = ()
    raw: bool | str = False
    big: bool = False           # 큰 바이트를 나른다 — 읽기와 자리를 나눠 쓰지 않는다


class Refused(Failed):
    """받지 않는 물음이다."""
    code = "refused"


def repo_path(key):
    """등록 키 → 이 PC 의 저장소 자리. 자리는 작은 사본에서 읽는다."""
    if not isinstance(key, str) or not _REPO.fullmatch(key):
        raise Refused("저장소의 키가 아니다")
    import config
    rows = config._registry_rows()
    if not rows:                                        # 빈 표도 아직 안 온 사본이다 — 저장소가 하나도 없는 관제소는 묻지 않는다
        raise Failed("이 PC 의 작은 사본을 못 읽어 저장소의 자리를 모른다")
    for repo, here in rows:
        if repo["key"] == key and repo["enabled"] and here and here["local_path"]:
            path = os.path.expanduser(here["local_path"])
            if any(os.path.exists(os.path.join(path, x)) for x in (".git", "HEAD")):
                return path
            raise Gone(f"이 PC 에 저장소 {key} 가 없다")
    raise Refused(f"등록 안 된 저장소다: {key}")


def _ping(_a):
    import owner            # 함수 안 — 이 PC 가 누구의 작업자인가를 다리가 여기서 듣는다(`pclink.Link._ours`)
    return {"pid": os.getpid(), "now": time.time(), "owner": list(owner.state())}, b""


def _ready(a):
    """이 PC 의 갖출 것 — 몸통은 `pcready.here` 이고 답은 바이트로 싣는다."""
    import pcready
    return {}, json.dumps(pcready.here("fresh" in a), ensure_ascii=False).encode()


def _ready_check(a):
    if a.get("fresh", True) is not True:
        raise Refused("ready 의 값이 다르다")
    return a


SERVICES = {"git-upload-pack": "upload-pack", "git-receive-pack": "receive-pack"}
# 저장소의 훅을 안 돌리고 이 한 벌만 돈다. `receive.hideRefs` 로 막으면 가진 커밋도 안 알려 줘 부르는 쪽이 통째로 다시 보낸다
_GUARD = """#!/bin/sh
while read -r old new ref; do
    case "$ref" in
        refs/pc/?*) ;;
        *) echo "refs/pc/ 밖은 받지 않는다: $ref" >&2; exit 1 ;;
    esac
done
"""


def _guard():
    """막이 훅 하나만 든 폴더. git 은 못 돌리는 훅을 말없이 건너뛰므로 부를 때마다 확인한다."""
    folder = wdhome.path("run", "far-hooks")
    path = os.path.join(folder, "pre-receive")
    with contextlib.suppress(FileExistsError):
        os.mkdir(folder, 0o700)
    with contextlib.suppress(OSError), open(path, encoding="utf-8") as f:
        if f.read() == _GUARD and os.access(path, os.X_OK):
            return folder
    fd, tmp = tempfile.mkstemp(prefix=".pre-receive.", dir=folder)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(_GUARD)
    os.chmod(tmp, 0o700)
    os.replace(tmp, path)
    if not os.access(path, os.X_OK):
        raise Failed(f"{folder} 의 훅을 못 돌려 받지 않는다")
    return folder


def _git_check(a):
    if not isinstance(a["service"], str) or a["service"] not in SERVICES:
        raise Refused("모르는 git 의 일이다")
    if not isinstance(a.get("proto", "version=2"), str) or not _PROTO.fullmatch(a.get("proto", "version=2")):
        raise Refused("모르는 git 의 판이다")
    return a


def _git(a, conn):
    top, service, more = repo_path(a["repo"]), SERVICES[a["service"]], []
    if service == "receive-pack":
        more = ["core.hooksPath=" + _guard(), "receive.autogc=false", "receive.denyDeletes=false", "receive.denyNonFastForwards=false"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if a.get("proto"):
        env["GIT_PROTOCOL"] = a["proto"]
    conn.start()
    with tempfile.TemporaryFile() as err:
        # 소켓을 git 에 그대로 준다 — 바이트가 이 프로세스를 안 지난다
        p = subprocess.Popen(["git", *(x for m in more for x in ("-c", m)), service, top], stdin=conn.sock, stdout=conn.sock, stderr=err,
                             env=env, start_new_session=True)
        if (rc := _watch(p, conn.sock, lambda: conn.log(f"git {service} {a['repo']} 가 {GIT_SEC}초를 넘겨 끝낸다"))) != 0:
            err.seek(0)
            said = err.read(1 << 16).decode("utf-8", "replace").split("\n")
            conn.log(f"git {service} {a['repo']} rc {rc} {next((x for x in reversed(said) if x.strip()), '')[:WHY_MAX]}")


def _watch(p, sock, late, sec=0):
    """git 이나 `claude` 가 끝나기를 `sec` 초(0 이면 `GIT_SEC`)까지 기다린다 → 종료 코드. 부르는 쪽이 끊었거나 너무 오래면 자손까지 끝내고 0 이다. 부르는 쪽이 제 쪽만 닫은 것은 「다 보냈다」라 두고 본다."""
    pid = os.pidfd_open(p.pid)
    try:
        poll = select.poll()
        poll.register(pid, select.POLLIN)
        poll.register(sock, 0)                          # `POLLHUP` 은 늘 온다
        seen = dict(poll.poll((sec or GIT_SEC) * 1000))
        if pid in seen:
            return p.wait()
        if not seen:
            late()
    finally:
        os.close(pid)
    for sig in (signal.SIGTERM, signal.SIGKILL):        # 먼저 부탁해 잠금 파일을 스스로 치우게 하고, 남은 자손까지 끝낸다
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, sig)
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(5)
    return 0


def _show_verb(name, *keys, maybe=(), raw=False):
    """등록해 둔 것과 저장소 밖 자리를 읽는 동사 — 몸통은 `showhost.do_<이름>` 이다."""
    def check(a):
        import showhost
        return getattr(showhost, f"check_{name}")(a)

    def body(*a):
        import showhost
        return getattr(showhost, f"do_{name}")(*a)
    return Verb(keys, check, body, maybe, raw=raw)


def _home(a, conn=None):
    """이 PC 의 저장소가 머지가 도는 자리가 될 만한가. `hold` 면 이음이 열려 있는 동안 머지 잠금을 쥔다 — 몸통은 `repohome` 이다."""
    import repohome
    if conn:
        return repohome.hold(a["repo"], conn)
    return repohome.look(a["repo"], "push" in a), b""


def _home_check(a):
    if not isinstance(a["repo"], str) or not _REPO.fullmatch(a["repo"]) or any(a.get(k, True) is not True for k in ("push", "hold")):
        raise Refused("home 의 값이 다르다")
    return a


def _load(_a):
    """이 PC 의 세션마다 CPU 와 프로세스 수 — 물을 때마다 프로세스 훑기를 살려 둔다."""
    import issueload
    return issueload.far_reply(), b""


def _retention(_a):
    """이 PC 의 보관 자리를 잰 기록(`retention` 의 측정 잡이 남긴다) 한 주 남짓 — 몸통은 `{"rounds": [...]}`. 파일이 없으면 빈 목록이고(아직 안 쟀다),
    있는데 못 읽으면 진다."""
    import config
    import retention
    try:
        size = os.stat(config.RETENTION_LOG_PATH).st_size
    except FileNotFoundError:
        size = 0
    except OSError as e:
        raise Failed(f"측정 기록을 못 읽었다({e.strerror})") from None
    rounds = retention.recent_rounds(retention.WEEK_SEC + retention.DAY) if size else []
    if size and not rounds:
        raise Failed("측정 기록을 못 읽었다")
    return {}, json.dumps({"rounds": rounds}, ensure_ascii=False).encode()


def _clean_look(a):
    """이 PC 의 보관 자리를 손으로 비우는 목록과 기록 — 몸통은 `retention_far` 다."""
    import retention_far
    return {}, retention_far.read(a)


def _clean_check(a):
    import retention_far
    return retention_far.check(a)


def _here_check(a):
    import herask_run
    return herask_run.far_check(a)


def _here(a, conn):
    """「여기서 묻기」의 `claude` 하나 — 글은 이음으로 받고 답은 나오는 대로 흘린다. 이음이 닫히면 끝낸다. 몸통은 `herask_run` 이다."""
    import herask_run
    herask_run.far_body(a, conn)


def _draft_check(a):
    import askdraft
    repo_path(a["repo"])
    return askdraft.far_check(a)


def _draft(a, conn):
    """답 초안 세션 하나 — 이 PC 의 저장소에 일하는 자리를 맞추고, 발사문과 첨부를 이음으로 받아 돌린다. 이음이 닫히면 끝낸다. 몸통은 `askdraft` 다."""
    import askdraft
    askdraft.far_body(a, conn)


def _tree_verb(name, *keys, maybe=()):
    """워크트리를 읽는 동사 — 몸통은 `wtread.do_<이름>` 이고 값의 꼴도 거기서 본다."""
    def body(a):
        import wtread
        return getattr(wtread, f"do_{name}")(a)
    return Verb(keys, lambda a: a, body, maybe)


def _plugin_verb(name, *keys, maybe=()):
    """플러그인이 답하는 동사 — 몸통은 `reg.far_read(<이름>, …)` 가 넣은 함수이고 값의 꼴도 거기서 본다. 이 파일은 어느 플러그인인지 모른다."""
    def body(a):
        import plugin_registry
        read, why = plugin_registry.far_read(name)
        if read is None:
            raise Failed(f"그 PC 에서 이것을 읽는 플러그인을 못 실었다({why})") if why else Refused("그 PC 에서 이것을 읽는 플러그인이 꺼져 있다")
        return read(a)
    return Verb(keys, lambda a: a, body, maybe)


VERBS = {
    "ping": Verb((), lambda a: a, _ping),
    "ready": Verb((), _ready_check, _ready, maybe=("fresh",)),
    "git": Verb(("service", "repo"), _git_check, _git, maybe=("proto",), raw=True, big=True),
    "probe": _tree_verb("probe", "repos"),
    "changes": _tree_verb("changes", "repo", "path", "view", maybe=("base",)),
    "diff": _tree_verb("diff", "repo", "path", "base", "files", maybe=("lines", "per", "work")),
    "file": _tree_verb("file", "repo", "path", "file", "at", "size"),
    "ledger": _tree_verb("ledger", maybe=("repo", "path", "repos")),
    "show": _show_verb("show", "key", maybe=("file", "at", "size", "port"), raw="port"),
    "place": _show_verb("place", "place", "file", "at", "size"),
    "home": Verb(("repo",), _home_check, _home, maybe=("push", "hold"), raw="hold"),
    "load": Verb((), lambda a: a, _load),
    "retention": Verb((), lambda a: a, _retention),
    "retention_clean": Verb((), _clean_check, _clean_look, maybe=("key", "list", "no", "recent")),
    "here": Verb(("what", "model", "effort", "sid", "resume", "size"), _here_check, _here, raw=True),
    "draft": Verb(("repo", "model", "effort"), _draft_check, _draft, raw=True),
    "bench": _plugin_verb("bench", "act", maybe=("key", "tail", "q", "recorded")),
}


# ── 작업자 쪽 ───────────────────────────────────────────────────────────────

class _Conn:
    """받은 이음 하나."""

    def __init__(self, sock, log):
        self.sock, self.log, self.begun = sock, log, False

    def start(self, **cells):
        """흐름을 연다. 이 뒤에 진 것은 끊는 것으로만 알릴 수 있다."""
        self.sock.settimeout(SEND_SEC)
        farpipe.send_head(self.sock, {"ok": True, "raw": True, **cells})
        self.sock.settimeout(None)
        self.begun = True

    def no(self, code, why):
        if not self.begun:
            with contextlib.suppress(OSError):
                self.sock.settimeout(HEAR_SEC)
                farpipe.send_head(self.sock, {"ok": False, "code": code, "why": " ".join(str(why).split())[:WHY_MAX]})


class _Server:
    """받은 이음을 스레드 하나씩에 맡긴다."""

    def __init__(self, ear, log):
        self.ear, self.log = ear, log
        self.lock, self.conns = threading.Condition(), set()
        self.sshds = {}                                 # 이음을 나른 우리 `sshd` 의 `{번호: 뜬 때}`
        self.reads, self.gits = threading.BoundedSemaphore(READS), threading.BoundedSemaphore(GITS)
        self.flows = threading.BoundedSemaphore(FLOWS)

    def take(self):
        """줄에 선 이음 하나를 받는다 → 받았나."""
        try:
            sock, _ = self.ear.accept()
        except OSError:
            return False
        self._from(sock)
        conn = _Conn(sock, self.log)
        with self.lock:
            full = len(self.conns) >= CONNS
            if not full:
                self.conns.add(conn)
        if not full:
            try:
                threading.Thread(target=self._run, args=(conn,), daemon=True).start()
                return True
            except RuntimeError:
                self._left(conn)
        sock.setblocking(False)
        with contextlib.suppress(OSError):
            farpipe.send_head(sock, {"ok": False, "code": "busy", "why": BUSY})
        sock.close()
        return True

    def _from(self, sock):
        pid = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]
        who = pcagent._who(pid)
        if who and who[0] in pcagent._SSHD and who[3] == os.getuid():
            self.sshds[pid] = who[2]

    def _left(self, conn):
        with self.lock:
            self.conns.discard(conn)
            self.lock.notify_all()

    def cut(self):
        """다리가 끝났다. 이음을 모두 끊고 그것을 나르던 `sshd` 를 끝낸다 — 저쪽이 말없이 사라졌으면 `sshd` 는 스스로 안 끝난다."""
        with self.lock:                                 # 닫기도 이 락 안이라 남의 것이 된 번호를 안 끊는다
            if self.conns:
                self.log(f"다리가 끝나 받아 둔 이음 {len(self.conns)}개를 끊는다")
            for conn in self.conns:
                with contextlib.suppress(OSError):
                    conn.sock.shutdown(socket.SHUT_RDWR)
        for who in self.sshds.items():
            pcagent.end_session(who)
        self.drain(CUT_SEC)

    def drain(self, sec):
        with self.lock:
            return self.lock.wait_for(lambda: not self.conns, sec)

    def _run(self, conn):
        try:
            self._one(conn)
        except Trouble as e:
            conn.no(e.code, e.why)
        except Exception as e:  # noqa: BLE001 — 이음 하나가 서버를 멈추지 않는다
            self.log(f"{type(e).__name__}: {e}")
            conn.no("failed", f"읽다가 졌다({e.strerror if isinstance(e, OSError) and e.strerror else type(e).__name__})")
        finally:
            with self.lock:
                conn.sock.close()
            self._left(conn)

    def _one(self, conn):
        try:
            row = farpipe.read_head(conn.sock, time.monotonic() + HEAR_SEC)
        except OSError:                                 # 말없이 닫았거나 다 안 보냈다
            return
        except ValueError:
            raise Refused("말의 꼴이 아니다") from None
        if row.pop("v", None) != VERSION:
            raise Failed("관제소와 이 PC 의 창구의 판이 다르다", "version")
        do = row.pop("do", None)
        verb = VERBS.get(do) if isinstance(do, str) else None
        if verb is None:
            raise Refused("이 PC 의 창구가 모르는 동사다")
        if odd := (row.keys() - {*verb.keys, *verb.maybe}) | (set(verb.keys) - row.keys()):
            raise Refused(f"{do} 의 칸이 다르다: {', '.join(sorted(odd))[:100]}")
        args = verb.check(row)
        raw = verb.raw in args if isinstance(verb.raw, str) else verb.raw
        seats = self.gits if verb.big else self.flows if raw else self.reads
        if not seats.acquire(blocking=False):
            raise Failed(BUSY, "busy")
        try:
            if raw:
                verb.body(args, conn)
                return
            head, data = verb.body(args)
            conn.sock.settimeout(SEND_SEC)
            farpipe.send_head(conn.sock, {**head, "ok": True, "len": len(data)})
            conn.begun = True
            view = memoryview(data)
            while view:                                 # `sendall` 의 시한은 전체에 걸린다 — 조각마다 잰다
                view = view[conn.sock.send(view[:1 << 20]):]
        finally:
            seats.release()


BUSY = "그 PC 의 창구에 자리가 없다 — 곧 다시 본다"


def _log(line):
    with contextlib.suppress(OSError):
        os.write(2, f"[far] {line}\n".encode("utf-8", "replace"))


def _over(link):
    """다리가 끝났나. `link` 는 짝 프로세스의 pidfd 다."""
    poll = select.poll()
    poll.register(link, select.POLLIN)
    return bool(poll.poll(0))


def serve(ear, tie, link, log=_log):
    """`ear` 로 온 것을 받는다. `tie` 는 부모가 반대쪽을 쥔 관이다 — 닫히면 더 받지 않고, 받아 둔 이음이 끝나면 돌아온다. `link` 는 짝의 pidfd 다 — 짝이
    끝나면 부모가 살아 있어도 모두 끊고 돌아온다."""
    ear.setblocking(False)
    server = _Server(ear, log)
    poll = select.poll()
    poll.register(ear, select.POLLIN)
    poll.register(tie, 0)
    poll.register(link, select.POLLIN)
    while not {tie, link} & dict(poll.poll()).keys():
        server.take()
    while not _over(link) and server.take():            # 이름은 새 자식에게 넘어갔어도 줄에 먼저 선 것은 여기 있다
        pass
    ear.close()
    until = time.monotonic() + DRAIN_SEC
    while not _over(link):
        if server.drain(1) or time.monotonic() >= until:
            return
    server.cut()


def _born(pid):
    """살아 있는 프로세스의 뜬 때(부팅 뒤 틱). 끝났거나 거두기만 남았으면 None."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            cells = f.read().rpartition(b")")[2].split()
        return None if cells[0] in (b"Z", b"X") else int(cells[19])
    except (OSError, ValueError, IndexError):
        return None


def _newer(own):
    """`own` 의 임자보다 늦게 뜬 산 자식이 있나. 보는 김에 끝난 자식의 소켓은 치운다."""
    folder, me = os.path.dirname(own), tuple(map(int, _OWN.fullmatch(os.path.basename(own)).groups()))
    newer = False
    for name in os.listdir(folder):
        if not (m := _OWN.fullmatch(name)):
            continue
        born, pid = int(m[1]), int(m[2])
        if _born(pid) != born:
            with contextlib.suppress(OSError):
                os.unlink(os.path.join(folder, name))
        elif (born, pid) > me:
            newer = True
    return newer


def claim(own):
    """`run/far.sock` 이 남의 것이거나 없는데 내가 가장 늦게 뜬 산 자식이면 `own` 을 그 이름으로 놓는다. 그 자리에 소켓이 아닌 것이 있으면 `OSError`."""
    path = worker_sock()
    with contextlib.suppress(FileNotFoundError):
        there = os.lstat(path)
        if not stat.S_ISSOCK(there.st_mode):
            raise OSError(f"{path} 에 소켓이 아닌 것이 있다")
        if os.path.samestat(there, os.lstat(own)):
            return
    if _newer(own):
        return
    link = own + ".new"
    with contextlib.suppress(FileNotFoundError):
        os.unlink(link)
    os.link(own, link)
    os.replace(link, path)


def own_sock():
    """이 프로세스의 소켓 자리."""
    pid = os.getpid()
    return wdhome.path("run", f"far.{_born(pid)}.{pid}.sock")


def place():
    """듣는 소켓을 `own_sock` 에 만들고 `claim` 한다 → 소켓."""
    own = own_sock()
    os.makedirs(os.path.dirname(own), mode=0o700, exist_ok=True)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(own)
    ear = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        ear.bind(own)
        os.chmod(own, 0o600)
        ear.listen(BACKLOG)
        claim(own)
    except BaseException:
        ear.close()
        with contextlib.suppress(OSError):
            os.unlink(own)
        raise
    return ear


def _watching(own, link):
    while not _over(link):
        time.sleep(WATCH_SEC)
        with contextlib.suppress(OSError):              # 안 닿는 것은 관제소가 두드려 상태에 적는다
            claim(own)


def keep(log=_log):
    """부탁의 자식이 부른다. 소켓을 놓고 서버를 띄워 두며 이름을 지킨다 → 못 한 까닭(됐으면 빈 글). 부모가 끝나면 관이 닫혀 서버도 끝난다. 이 자식을 띄운
    것이 다리의 짝이라, 그것이 끝나면 다리가 끝난 것이다."""
    try:
        link = os.pidfd_open(os.getppid())
        ear, own = place(), own_sock()
        tie, mine = os.pipe()
    except OSError as e:
        return f"창구를 못 놓았다: {e.strerror or e}"
    threading.Thread(target=_keeping, args=(ear, own, tie, mine, link, log), name="far-keep", daemon=True).start()
    threading.Thread(target=_watching, args=(own, link), name="far-name", daemon=True).start()
    return ""


def _keeping(ear, own, tie, _mine, link, log):
    argv = [sys.executable, os.path.abspath(__file__), "serve", str(ear.fileno()), str(tie), str(link)]
    gap = AGAIN_MIN_SEC
    while True:
        at, why = time.monotonic(), ""
        try:
            rc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, pass_fds=(ear.fileno(), tie, link)).wait()
            why = f"끝났다({rc})"
        except OSError as e:
            why = f"못 떴다({e.strerror})"
        if _over(link):                                 # 이 자식은 하던 부탁만 마저 한다. 이름은 다음 다리의 자식이 가져간다
            ear.close()
            with contextlib.suppress(OSError):
                os.unlink(own)
            return
        gap = AGAIN_MIN_SEC if time.monotonic() - at >= STEADY_SEC else gap
        log(f"창구의 서버가 {why} — {gap}초 뒤에 다시 띄운다")
        time.sleep(gap)
        gap = min(gap * 2, AGAIN_MAX_SEC)


def main(argv):
    if len(argv) != 5 or argv[1] != "serve":
        print("쓰는 법: farside.py serve <듣는 소켓의 번호> <관의 번호> <짝의 pidfd> — `errand.py serve` 가 띄운다", file=sys.stderr)
        return 2
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    serve(socket.socket(fileno=int(argv[2])), int(argv[3]), int(argv[4]))
    return 0


if __name__ == "__main__":
    sys.modules["farside"] = sys.modules[__name__]      # 몸통이 부르는 모듈이 `import farside` 로 받는 예외가 이 파일의 것이게
    sys.exit(main(sys.argv))
