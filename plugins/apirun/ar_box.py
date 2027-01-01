"""상자(이슈 #20637, 설계서 `specs/2026-12-22-inhouse-llm-20627-design.md` 5.3) — 세션 하나가 보는 세계를 만든다.

상자 안의 모델은 믿지 않는다. 경계는 bwrap 이고, 바깥(관제소)은 상자가 쓴 것을 따라가지 않는다.

상자 안에 보이는 것
- `$HOME`: 그 세션의 빈 집(쓰기). OpenCode 의 저장소가 여기 쌓인다.
- 원래 저장소 경로: 따로 뜬 클론(쓰기). 저장소가 아닌 폴더에서 띄웠으면 `/work` 의 빈 폴더다.
- `/run/wd`: 바깥이 쓰고 상자는 읽기만 하는 폴더. 중계 소켓, OpenCode 설정, 플러그인(`oc_plugin/`), 세션에 실을 글(`ar_rules`), 세션이 시킨
  일꾼의 새 커밋(`side/`), 일꾼에게 준 파일(`put_files`), 세션이 청한 독립 확인의 결과(`proof/`, `ar_proof`)가 있다.
  집이 아니라 여기 두는 까닭은 상자가 고치거나 링크를 심을 수 없는 자리라서다.
- 관제소 코드: 맨 위 항목 가운데 점으로 시작하는 것과 링크를 뺀 것. 읽기 전용. 자리는 제 경로이고, 그 경로가 세션의 저장소와 같거나
  그 안이면 클론이 이기고 코드는 `/run/wd-console` 에 선다. `PATH` 와 스킬, 막이 스크립트는 늘 이 읽기 전용 쪽을 가리킨다.
  제자리를 얹지 않고 띄울 때마다 이 상자의 폴더에 뜬 사본을 얹는다(`_copy_code`). 배포는 `bin/` 같은 폴더를 새것으로 갈고 옛것을
  지우므로, 제자리를 얹으면 배포 한 번에 도는 상자의 `issue-*` 가 모두 사라진다. 배포가 바꾼 것은 다음에 띄울 때 보인다.
- `/usr`, 인증서, 글자판 없는 몇 파일(`_etc`), 읽기 전용 OpenCode 실행 파일.

바깥이 지키는 것
- 클론을 작업 폴더나 `GIT_DIR` 로 삼아 `git` 을 부르지 않는다. 클론의 `.git/config` 는 상자가 쓴다(`core.fsmonitor` 가 명령을 부른다).
  브랜치를 가져올 때 클론을 읽는 쪽(`git upload-pack`)은 그 클론만 읽기 전용으로 보이는 작은 상자 안에서 돈다. `.git` 자리에 다른
  저장소를 가리키는 글이나 링크를 심어도 그 안에서는 아무것도 없다.
- 이어받는 세션(`Heir`, 이슈 #20643)의 커밋은 다른 상자가 쓴 것이다. 새 클론의 파일을 펴는 `git` 도 그 클론만 보이는 작은 상자 안에서
  돈다(`_set_out`). 집의 git 설정에 있는 거름 명령이 그 파일들에 걸리지 않는다.
- 이어받는 세션에 옮기는 증거(`_bring_proof`, 이슈 #20852)도 앞 상자가 쓴 것이다. 폴더를 하나씩 열며 링크를 따라가지 않고, 보통 파일의 내용만
  새 상자의 집에 베낀다. 상자 밖의 증거 자리에는 아무것도 쓰지 않는다.
- 상자의 집에 얹을 자리(중첩된 마운트 지점)는 링크를 따라가지 않고 만든다(`_mkdirs`). bwrap 은 있는 링크를 따라간다.
- 시스템 콜 거름(`ar_inside.seccomp_program`)을 bwrap 에 `--seccomp` 로 준다. 그래야 상자의 1번 프로세스(bwrap)까지 걸린다. 1번이 거름
  밖이면 `ptrace` 를 안 막는 머신에서 상자가 1번에 붙어 막힌 호출을 시킨다. 클론을 읽는 작은 상자도 같다. 거기서도 클론의 설정이
  명령을 부른다.
- bwrap 앞에 `env -i` 를 둔다. `--clearenv` 는 띄울 명령의 환경만 비우고, bwrap 자신의 환경은 `/proc/1/environ` 으로 읽힌다.

막지 않는 것: 메모리와 프로세스 수(`scope` 의 유닛이 막는다), 디스크 크기, 상자 안의 프로세스끼리. 모델은 `OPENCODE_PASSWORD` 를
읽을 수 있고 제 OpenCode 서버에 스스로 권한을 답할 수 있다. 권한 묻기는 막이가 아니라 확인이다.

감독이 지킬 것: `argv` 를 띄울 때 `pass_fds=(listen_fd, wall_fd)` 만 넘긴다(bwrap 은 `wall_fd` 는 읽고 닫지만 다른 번호는 상자로 물려준다). `--die-with-parent` 는
띄운 **스레드**가 끝나도 죽이므로 끝까지 사는 스레드에서 띄운다. 곱게 끝내려면 표준입력을 파이프로 주고 그것을 닫는다(`ar_inside`).
"""
import contextlib
import functools
import grp
import hashlib
import itertools
import json
import os
import platform
import pwd
import re
import secrets
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections import namedtuple

import ar_conf
import ar_inside
import ar_rules
import claude_run
import config
import driver
import wdhome

Box = namedtuple("Box", "sid home work run repo base note")
# 이어받을 것(이슈 #20643). until 은 클론을 마칠 단조 시각이다. handoff 가 None 이면 인계문을 안 놓는다. proof 는 증거를 옮겨 올 (앞 상자의 집, 이슈 번호)다
Heir = namedtuple("Heir", "repo branch head handoff until proof", defaults=(None,))

NEUTRAL = "/work"                       # 저장소가 없을 때의 작업 폴더
RUN = "/run/wd"
OPENCODE = "/run/wd-opencode/opencode"
INSIDE = "/run/wd-inside/ar_inside.py"
CONSOLE_ALT = "/run/wd-console"
CTX = "ctx.json"                        # 맥락의 크기. 감독이 재어 `/run/wd` 에 적고 상자 안의 `ctx` 가 읽는다
NAME = "name"                           # 세션의 이름. 상자 안의 `handoff-relay` 가 몇째 세대인지 읽는다
HANDOFF = "HANDOFF.md"
PROOF = ".cache/session-proof"          # 상자의 집 안에서 `proof dir` 이 만드는 증거 자리의 뿌리
PROOF_BYTES, PROOF_ITEMS, PROOF_DEEP = 200 << 20, 2000, 12      # 이어받는 상자에 옮기는 증거의 상한(크기, 파일과 폴더의 수, 깊이)
PROOF_LOST = (f"앞 상자의 증거 가운데 못 옮긴 것이 있다(링크, 못 읽는 파일, 합쳐 {PROOF_BYTES >> 20}MB 나 {PROOF_ITEMS}개를 넘는 것은 옮기지 않는다). "
              "증거 폴더를 열어 보고 없는 것만 다시 찍는다")
SIDE, BUNDLES = "side", 4               # 세션이 시킨 일꾼의 새 커밋(`bundle`)을 두는 폴더의 이름과 남겨 두는 수
RELAY_URL = "http://127.0.0.1:4097"
CONFIG = "opencode.json"
OC_PLUGIN = "oc_plugin"                 # 플러그인 폴더의 이름. 이 폴더에도, `/run/wd` 에도 같은 이름이다
PROVIDER = "wd"
ENV_OK = ("OPENCODE_PASSWORD", "LANG", "TZ")    # 부르는 쪽이 줄 수 있는 이름. 키나 토큰이 섞여 들 길을 이름으로 막는다
DENY_TOOLS = ("question", "webfetch", "websearch")
MAX_REFS = 50
MEMORY_MAX, TASKS_MAX = "8G", 2048      # 한 세션의 유닛 하나(감독과 상자, 또는 클론)의 상한. 넘으면 그 세션만 죽는다
_OUT_MAX = 4 << 20
_SID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_SHA_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_ETC = ("/etc/ssl/certs", "/etc/ssl/openssl.cnf", "/etc/pki/tls/certs", "/etc/ca-certificates", "/etc/alternatives", "/etc/ld.so.cache",
        "/etc/localtime")
# 이 자리들 자체나 그 위에는 저장소를 얹지 않는다. 얹으면 앞서 놓은 것이 가려진다.
_RESERVED = ("/usr", "/etc", "/proc", "/dev", "/tmp", "/run", "/bin", "/sbin", "/lib", "/lib64")
_SYSTEM = ("/usr", "/etc", "/proc", "/dev", "/bin", "/sbin", "/lib", "/lib64", "/run/wd", "/run/wd-opencode", "/run/wd-inside", CONSOLE_ALT)


class BoxError(Exception):
    """상자를 못 만들었거나 브랜치를 못 가져왔다. 글이 곧 까닭이다. `updated` 는 그래도 가져온 것이고, `stuck` 은 못 가져온 것의
    {브랜치: (갈래, 까닭)} 이다. 클론을 읽기도 전에 졌으면 `stuck` 이 None 이다."""

    def __init__(self, text, updated=(), stuck=None):
        super().__init__(text)
        self.updated, self.stuck = list(updated), stuck


# ---------------------------------------------------------------- 경로

def _under(p, top):
    """p 가 top 이거나 그 아래인가."""
    return p == top or p.startswith(top.rstrip("/") + "/")


def _home():
    h = os.path.realpath(os.path.expanduser("~"))
    if h == "/" or any(_under(r, h) for r in _RESERVED):
        raise BoxError(f"집 폴더가 {h} 라 상자를 만들 수 없다")
    return h


def _code_root():
    return os.path.dirname(os.path.realpath(wdhome.__file__))


def _code_at(repo, home):
    """상자 안에서 관제소 코드가 설 자리."""
    code = _code_root()
    if repo and _under(code, repo) or any(_under(x, code) for x in _RESERVED + (home,)):
        return CONSOLE_ALT
    return code


def _dir(sid):
    if not isinstance(sid, str) or not _SID_RE.fullmatch(sid):
        raise BoxError(f"세션 id 꼴이 아니다 — {sid!r}")
    return ar_conf.root("box", sid)


def _open_dir(name, parent=None):
    return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)


def _open_under(base, rel):
    """상자가 쓰던 폴더 `base` 안의 폴더 `rel`. 가는 길의 링크는 따라가지 않고 `OSError` 다."""
    fd = _open_dir(base)
    for part in rel.split("/"):
        try:
            nxt = _open_dir(part, fd)
        finally:
            os.close(fd)
        fd = nxt
    return fd


def _mkdirs(base, rel):
    """상자가 쓰던 폴더 `base` 안에 `rel` 을 진짜 폴더로 만든다. 가는 길에 링크나 파일, 못 여는 폴더가 있으면 옆으로 치운다."""
    os.chmod(base, 0o700)
    fd = _open_dir(base)
    try:
        for part in [x for x in rel.split("/") if x]:
            try:
                os.mkdir(part, 0o755, dir_fd=fd)
            except FileExistsError:
                pass
            try:
                nxt = _open_dir(part, fd)
            except OSError:
                os.rename(part, f"{part[:200]}.wd-moved-{os.urandom(4).hex()}", src_dir_fd=fd, dst_dir_fd=fd)
                os.mkdir(part, 0o755, dir_fd=fd)
                nxt = _open_dir(part, fd)
            os.close(fd)
            fd = nxt
    finally:
        os.close(fd)


def _write(path, text):
    """바깥만 쓰는 폴더에 바꿔 끼운다."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


# ---------------------------------------------------------------- 명령 돌리기

def scope(sid, what=""):
    """부른 유닛(콘솔, 머지 워커)에서 떼어 내는 앞머리 — 메모리와 프로세스 수를 그 유닛이 아니라 제 유닛에 문다. 사용자 systemd 가 없으면 빈
    목록이고 상한도 없다. `systemd-run --scope` 는 명령으로 바뀌어 pid 와 프로세스 무리가 그대로다."""
    if not claude_run.systemd_user_ok():
        return []
    return ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit=watchdog-api-{sid[:8]}-{what}{secrets.token_hex(3)}",
            "--description=watchdog-api", f"--property=MemoryMax={MEMORY_MAX}", f"--property=TasksMax={TASKS_MAX}", "--"]


# 제 유닛에서 도는 명령은 부른 쪽이 죽어도 남는다. 표준입력(부른 쪽만 쥔 파이프)이 닫히면 제 무리를 통째로 죽인다.
_TIED = """import os, signal, subprocess, sys, threading
def watch():
    os.read(0, 1)
    os.killpg(0, signal.SIGKILL)
p = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL)
threading.Thread(target=watch, daemon=True).start()
sys.exit(p.wait())
"""

def _git_env():
    """바깥에서 부르는 git 의 환경. 부른 쪽의 `GIT_*` 는 하나도 넘기지 않는다."""
    env = {k: os.environ[k] for k in ("PATH", "HOME", "XDG_CONFIG_HOME") if os.environ.get(k)}
    env.setdefault("PATH", "/usr/bin:/bin")
    env.update(LC_ALL="C.UTF-8", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_LFS_SKIP_SMUDGE="1", GIT_NO_LAZY_FETCH="1")
    return env


def _run(cmd, *, timeout, env=None, cwd="/", tied=False, fds=()):
    """(rc, 표준출력, 표준에러 끝). 시한을 넘기거나 표준출력이 상한을 넘으면 무리째 죽이고 `BoxError`. `tied` 면 표준입력이 파이프이고
    이 프로세스가 죽으면 닫힌다(`_TIED`)."""
    with tempfile.TemporaryFile() as err:
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE if tied else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err, env=env, cwd=cwd,
                                 pass_fds=fds, start_new_session=True)
        except OSError as e:
            raise BoxError(f"{os.path.basename(cmd[0])} 를 못 띄웠다 — {e.strerror}") from None
        late = []

        def kill():
            late.append(1)
            _killpg(p)
        t = threading.Timer(timeout, kill)
        t.start()
        try:
            out = p.stdout.read(_OUT_MAX + 1)
            if len(out) > _OUT_MAX:
                _killpg(p)
            p.wait()
        finally:
            t.cancel()
            if p.poll() is None:
                _killpg(p)
                p.wait()
            p.stdout.close()
            if tied:
                p.stdin.close()
        if late:
            raise BoxError(f"{timeout}초 안에 끝나지 않았다 — {os.path.basename(cmd[0])}")
        if len(out) > _OUT_MAX:
            raise BoxError("답이 너무 길다")
        end = err.seek(0, os.SEEK_END)
        err.seek(max(0, end - 2000))
        return p.returncode, out.decode("utf-8", "replace"), err.read().decode("utf-8", "replace").strip()


def _killpg(p):
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _git(args, *, timeout=30, cwd="/", apart="", fds=()):
    """`apart` 에 세션 id 를 주면 제 유닛에서 돈다(`scope`)."""
    cmd = ["git", "-c", "core.hooksPath=/dev/null", *args]
    if not apart:
        return _run(cmd, timeout=timeout, env=_git_env(), cwd=cwd, fds=fds)
    # `systemd-run` 은 사용자 매니저를 찾으려고 부른 쪽의 환경을 쓴다. git 에는 넘기지 않는다
    clean = ["/usr/bin/env", "-i", *(f"{k}={v}" for k, v in _git_env().items())]
    return _run([*scope(apart, "clone-"), *clean, sys.executable, "-I", "-S", "-c", _TIED, *cmd], timeout=timeout, cwd=cwd, tied=True)


# ---------------------------------------------------------------- bwrap

@contextlib.contextmanager
def wall():
    """거름 글을 담은 파일 번호. bwrap 이 끝까지 읽고 닫으므로 상자 하나에 하나씩 쓴다. 되풀이해 쓰면 빈 글이 되고 bwrap 이 안 뜬다."""
    prog = ar_inside.seccomp_program(platform.machine())
    if prog is None:
        raise BoxError(ar_inside.NO_FILTER.format(platform.machine()))
    fd = os.memfd_create("wall")
    try:
        os.write(fd, prog)
        os.lseek(fd, 0, os.SEEK_SET)
        yield fd
    finally:
        os.close(fd)


def _system():
    """어느 상자에나 놓는 것 — `/usr` 과 거기로 가는 이름들. 커널 열쇠의 목록은 이름공간을 안 가려 호스트의 것이 보이므로 덮는다."""
    out = ["--ro-bind", "/usr", "/usr"]
    for d in ("/bin", "/sbin", "/lib", "/lib32", "/lib64"):
        if os.path.islink(d):
            out += ["--symlink", os.readlink(d), d]
        elif os.path.isdir(d):
            out += ["--ro-bind", d, d]
    out += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    for p in ("/proc/keys", "/proc/key-users"):
        if os.path.exists(p):
            out += ["--ro-bind", "/dev/null", p]
    return out


@functools.lru_cache(maxsize=1)
def _walls():
    """(bwrap 앞머리, 까닭). 이 머신에서 한 번 띄워 보고 정한다. 옛 bwrap 에는 `--disable-userns` 가 없다."""
    if ar_inside.seccomp_program(platform.machine()) is None:
        return (), ar_inside.NO_FILTER.format(platform.machine())
    exe = shutil.which("bwrap")
    if not exe:
        return (), "bwrap 이 없다. bubblewrap 꾸러미를 깐다"
    if not os.access("/usr/bin/python3", os.X_OK):
        return (), "/usr/bin/python3 이 없다"
    head = ["/usr/bin/env", "-i", exe, "--unshare-all", "--unshare-user"]
    tail = ["--die-with-parent", "--new-session", "--cap-drop", "ALL", "--hostname", "box", "--clearenv"]
    why = ""
    for more in (["--disable-userns"], []):
        walls = head + more + tail
        try:
            with wall() as fd:
                rc, _, err = _run([*walls, "--seccomp", str(fd), *_system(), "--", "/usr/bin/python3", "-I", "-c", ""], timeout=20, fds=(fd,))
        except BoxError as e:
            rc, err = 1, str(e)
        if rc == 0:
            return tuple(walls), ""
        why = err or f"rc={rc}"
    return (), f"bwrap 으로 이름공간을 못 만든다 — {why[-300:]}"


def why_not():
    """이 머신에서 상자를 못 쓰는 까닭. 쓸 수 있으면 빈 글. 못 쓴다는 답은 담아 두지 않는다 — 고치면 다시 켜지 않아도 된다."""
    why = _walls()[1]
    if why:
        _walls.cache_clear()
    return why


def _base(wall_fd):
    if why := why_not():
        raise BoxError(why)
    return [*_walls()[0], "--seccomp", str(int(wall_fd)), *_system()]


# ---------------------------------------------------------------- 만들기

def _repo_of(cwd):
    """(저장소 맨 위, 저장소로 안 치는 까닭)."""
    if not os.path.isdir(cwd):
        return "", f"폴더가 없다 — {cwd}"
    real = os.path.realpath(cwd)
    if _under(real, os.path.realpath(ar_conf.root())):
        return "", "관제소의 상태 폴더 안이다"
    rc, out, _ = _git(["rev-parse", "--show-toplevel"], cwd=real)
    top = out.strip("\n")
    if rc or not top.startswith("/"):
        return "", "git 저장소가 아니다"
    top = os.path.realpath(top)
    if any(_under(r, top) for r in _RESERVED + (_home(),)):
        return "", f"저장소의 맨 위가 {top} 라 통째로 넣지 않는다"
    if any(_under(top, r) for r in _SYSTEM):
        return "", f"시스템 폴더 안의 저장소다 — {top}"
    return top, ""


_USUAL_BASE = ("main", "master", "develop")     # 원본에 `origin/HEAD` 가 없을 때 기준 브랜치로 보는 이름


def _base_name(repo):
    """원본 저장소의 기준 브랜치 이름 — `origin/HEAD` 가 가리키는 것, 없으면 관례 이름 가운데 원본에 하나뿐인 것. 모르면 빈 글."""
    rc, out, _ = _git(["symbolic-ref", "-q", "refs/remotes/origin/HEAD"], cwd=repo)
    name = out.strip().removeprefix("refs/remotes/origin/") if rc == 0 else ""
    if name and _branch_ok(name) and _git(["rev-parse", "--verify", "-q", f"refs/heads/{name}"], cwd=repo)[0] == 0:
        return name
    rc, out, _ = _git(["for-each-ref", "--format=%(refname:lstrip=2)", *(f"refs/heads/{b}" for b in _USUAL_BASE)], cwd=repo)
    there = [b for b in out.split() if b in _USUAL_BASE]
    return there[0] if rc == 0 and len(there) == 1 else ""


def _base_ref(work, name):
    """기준 브랜치를 로컬 이름으로도 세운다(`origin/<기준>` 과 같은 커밋). 세션이 그 브랜치에서 떴으면 클론이 이미 그 이름으로 섰다."""
    if not name or not _branch_ok(name):
        return
    at = os.path.join(work, ".git", "refs", "heads", *name.split("/"))
    if os.path.lexists(at):
        return
    # 원본이 아니라 클론에서 읽는다 — 그사이 원본의 기준 브랜치가 나아갔으면 그 커밋은 이 클론에 없다
    rc, out, _ = _git(["rev-parse", "--verify", "-q", f"refs/remotes/origin/{name}"], cwd=work)
    if rc:
        return
    os.makedirs(os.path.dirname(at), exist_ok=True)
    _write(at, out.strip() + "\n")


def _exclude(work):
    """상자의 `HANDOFF.md` 가 작업 트리를 더럽히지 않게 `.git/info/exclude` 에 둔다. 추적하는 파일에는 git 이 이 줄을 안 건다."""
    info = os.path.join(work, ".git", "info")
    os.makedirs(info, exist_ok=True)                    # `--template=` 로 뜬 클론에는 이 폴더가 없다
    _write(os.path.join(info, "exclude"), f"/{HANDOFF}\n")


def _clone(sid, repo, work, base, heir=None, until=0.0):
    """따로 뜬 클론. 브랜치와 꼬리표에서 닿는 객체만 받는다(`--no-local`).

    객체 폴더를 파일째 베끼면 빠르지만(이 저장소에서 6초와 23초), 세션마다 닿지 않는 객체까지 들고 간다(1,027MB 와 643MB). 닿지 않는
    객체에는 커밋에서 뺀 비밀값이 남아 있을 수 있다. 객체를 다른 저장소에서 빌려 쓰는 원본도 이 길이면 온전하다. 하드링크로 뜨면 상자가
    원본의 객체 파일을 고칠 수 있다.

    닿는 객체를 다시 꾸리느라 git 이 메모리를 크게 쓴다(이 저장소에서 1GB 남짓). 콘솔의 유닛에 물리지 않게 제 유닛에서 돌린다.

    `heir` 면 파일은 펴지 않는다. 다른 상자가 쓴 커밋이라 작은 상자 안에서 편다(`_set_out`). `until`(단조 시각)을 주면 그때까지만 한다."""
    rc, _, err = _git(["-c", "init.defaultRefFormat=files", "clone", "-q", "--no-local", "--template=", "--origin", "origin", "--no-recurse-submodules",
                       *(["--no-checkout"] if heir else []), "--", repo, work], timeout=min(600, _left(until)) if until else 600, apart=sid)
    if rc:
        raise BoxError(f"클론하지 못했다 — {err[-500:]}")
    if not heir and base and _git(["symbolic-ref", "-q", "HEAD"], cwd=repo)[0]:
        # 브랜치 없이 선 원본이면 git 은 같은 커밋의 브랜치를 짐작해 고른다. 원본과 같게 되돌린다.
        _write(os.path.join(work, ".git", "HEAD"), base + "\n")
    conf = os.path.join(work, ".git", "config")         # 상자가 아직 안 떴으니 방금 git 이 쓴 그 파일이다
    rc, out, _ = _git(["config", "-f", conf, "--name-only", "--get-regexp", r"^(remote|branch)\."])
    for sec in sorted({x.rpartition(".")[0] for x in out.splitlines()}):
        # `refs/remotes/origin/*` 는 남긴다 — 원본의 다른 브랜치와 견주는 데 쓰고, 주소는 어디에도 없다.
        _git(["config", "-f", conf, "--remove-section", sec])
    for k in ("user.name", "user.email"):
        rc, out, _ = _git(["config", "--get", k], cwd=repo)
        if rc == 0 and out.strip():
            _git(["config", "-f", conf, k, out.strip("\n")])


def _left(until):
    left = int(until - time.monotonic())
    if left < 1:
        raise BoxError("클론하는 데 쓸 시간이 다 됐다")
    return left


# 이어받는 클론의 첫 손질. 로컬 브랜치를 모두 지우고(원본이 서 있던 브랜치다. 두면 이 상자의 것으로 가져온다) 받은 커밋에 그 이름의
# 브랜치 하나만 세운다. 지우기 앞에 HEAD 를 커밋에 둬야 `a` 와 `a/b` 처럼 겹치는 이름도 선다.
_SET_OUT = r"""set -e
cd "$1"
git update-ref --no-deref HEAD "$3"
git for-each-ref --format='delete %(refname)' refs/heads | git update-ref --no-deref --stdin
git -c core.hooksPath=/dev/null checkout -q -f -B "$2" "$3" --
if [ -n "$4" ] && [ "$4" != "$2" ] && [ -z "$(git for-each-ref --format='%(refname)' "refs/heads/$4/*")" ]; then
  git update-ref "refs/heads/$4" "refs/remotes/origin/$4"
fi
"""


def _set_out(box_work, heir, base_name=""):
    """받은 커밋을 그 이름의 브랜치로 펴고 인계문을 놓는다. 상자가 아직 안 떴고, 펴는 git 은 이 클론만 보이는 작은 상자 안에서 돈다."""
    with wall() as fd:
        rc, _, err = _run([*_reader(box_work, fd, write=True), "/bin/sh", "-c", _SET_OUT, "sh", box_work, heir.branch, heir.head, base_name],
                          timeout=_left(heir.until), fds=(fd,))
    if rc:
        raise BoxError(f"원래 저장소에서 받은 클론을 {heir.head[:12]} 에 못 세웠다. 그사이 그 커밋이 저장소에서 빠졌을 수 있다 — {err[-300:]}")
    _exclude(box_work)
    if heir.handoff is None:
        return
    _write(_handed_path(box_work), heir.handoff)
    at = os.path.join(box_work, HANDOFF)
    if os.path.lexists(at):
        try:
            with open(os.open(at, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC), encoding="utf-8", newline="") as f:
                same = f.read(len(heir.handoff) + 1) == heir.handoff
        except (OSError, UnicodeDecodeError):
            same = False
        if not same:
            raise BoxError(f"이 브랜치는 {HANDOFF} 를 커밋에 담고 있고 그 글이 건넨 인계문과 다르다. 추적을 풀거나 같은 글로 커밋하고 다시 넘긴다")
        return
    _write(at, heir.handoff)


class _Carry:
    """폴더 하나를 상한 안에서 베낀다. 두 쪽 모두 연 폴더의 번호로만 다뤄, 앞 상자가 도중에 이름을 링크로 바꿔도 그 폴더 밖을 읽지 않는다."""

    def __init__(self, until):
        self.room, self.items, self.until, self.lost = PROOF_BYTES, PROOF_ITEMS, until, False

    def folder(self, src, dst, deep=1):
        with os.scandir(src) as it:
            names = [e.name for e in itertools.islice(it, self.items + 1)]
        for n in sorted(names, key=lambda n: (n != "before", n)):       # 전 상태는 다시 못 찍는다. 먼저 옮긴다
            if self.items < 1 or time.monotonic() > self.until:
                self.lost = True
                return
            self.items -= 1
            try:
                self.one(n, src, dst, deep)
            except OSError:
                self.lost = True

    def one(self, name, src, dst, deep):
        # O_NONBLOCK 은 이름 있는 파이프에서 멎지 않게 한다
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=src)
        try:
            st = os.fstat(fd)
            if stat.S_ISDIR(st.st_mode) and deep < PROOF_DEEP:
                os.mkdir(name, 0o755, dir_fd=dst)
                to = _open_dir(name, dst)
                try:
                    self.folder(fd, to, deep + 1)
                finally:
                    os.close(to)
            elif stat.S_ISREG(st.st_mode) and st.st_size <= self.room:
                self.file(name, fd, dst, st)
            else:
                self.lost = True
        finally:
            os.close(fd)

    def file(self, name, fd, dst, st):
        self.room -= st.st_size
        out = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600 | st.st_mode & 0o755, dir_fd=dst)
        try:
            with open(out, "wb") as f:
                left = st.st_size               # 베끼는 사이에 자란 것은 안 읽는다
                while left and (b := os.read(fd, min(left, 1 << 20))):
                    f.write(b)
                    left -= len(b)
                f.flush()
                os.utime(f.fileno(), ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError:
            os.unlink(name, dir_fd=dst)         # 반만 온 증거는 두지 않는다
            raise


def _bring_proof(home, heir):
    """앞 상자가 이 이슈와 이 브랜치로 찍은 증거 폴더를 새 상자의 집에 옮긴다 → 못 옮긴 것이 있으면 그 말. 다른 이슈나 다른 브랜치의 것은 안 옮긴다.
    증거가 없거나 못 옮겨도 세션은 뜬다."""
    old, iid = heir.proof
    at = f"{PROOF}/{int(iid)}-{heir.branch.replace('/', '-').strip('-')}"       # `diff-report/proof.py` 의 `proof_dir` 과 같은 이름
    carry = _Carry(heir.until)
    try:
        src = _open_under(old, at)
    except FileNotFoundError:
        return ""
    except OSError:
        return PROOF_LOST
    try:
        _mkdirs(home, at)
        dst = _open_under(home, at)
        try:
            carry.folder(src, dst)
        finally:
            os.close(dst)
    except OSError:
        carry.lost = True
    finally:
        os.close(src)
    return PROOF_LOST if carry.lost else ""


def standing(box):
    """클론이 서 있는 (브랜치, 커밋). 커밋이 있는 브랜치 위가 아니면 `BoxError`."""
    rc, out, err = _git_from(box.work, ["ls-remote", "--symref"], "HEAD", timeout=60)
    if rc:
        raise BoxError(f"클론을 못 읽었다 — {err[-500:]}")
    got = {ref: what for what, _, ref in (ln.partition("\t") for ln in out.splitlines()) if ref == "HEAD" and not what.startswith("ref: ")}
    at = next((ln[len("ref: refs/heads/"):-len("\tHEAD")] for ln in out.splitlines() if ln.startswith("ref: refs/heads/") and ln.endswith("\tHEAD")), "")
    if not at or "HEAD" not in got:
        raise BoxError("클론이 커밋 있는 브랜치 위에 서 있지 않다. `git switch -c <이름>` 으로 브랜치를 만들어 커밋하고 다시 부른다")
    return at, got["HEAD"]


def bundle(box, name, base, branches):
    """원래 저장소의 `branches` 에서 `base` 뒤의 커밋을 `/run/wd/side/<name>.bundle` 로 싼다 → 상자 안에서의 경로, 새 커밋이 없으면 빈 글.
    오래된 것은 `BUNDLES` 개만 남기고 지운다."""
    d, what = os.path.join(box.run, SIDE), [*(f"refs/heads/{b}" for b in branches), f"^{base}"]
    rc, out, err = _git(["rev-list", "--count", *what, "--"], cwd=box.repo)
    if rc == 0 and out.strip() == "0":
        return ""
    if rc == 0:
        os.makedirs(d, 0o700, exist_ok=True)
        rc, _, err = _git(["bundle", "create", "-q", os.path.join(d, f"{name}.bundle"), *what], cwd=box.repo, timeout=300)
    if rc:
        raise BoxError(f"새 커밋의 꾸러미를 못 만들었다 — {err[-300:]}")
    for p in sorted((e.path for e in os.scandir(d)), key=os.path.getmtime, reverse=True)[BUNDLES:]:
        os.unlink(p)
    return f"{RUN}/{SIDE}/{name}.bundle"


def not_brought(box, branch, head, again="다시 저장하고 넘긴다"):
    """상자가 말한 브랜치와 커밋이 원래 저장소에 섰나 → 아니면 까닭, 섰으면 빈 글. 새 커밋이 없는 브랜치는 가져오지 않으므로
    (`fetch_back`), 이름이 없으면 그 커밋이 원래 저장소의 브랜치에 이미 들어 있어야 한다."""
    if not box.repo:
        return "저장소 없이 띄운 세션이라 넘길 브랜치가 없다"
    if not _branch_ok(branch) or not _SHA_RE.fullmatch(head):
        return "브랜치 이름이나 커밋 번호의 꼴이 아니다"
    name = f"api/{box.sid[:8]}/{branch}"
    have = _ours(box.repo, f"refs/heads/{name}").get("")
    if have == head or not have and _merged(box.repo, head):
        return ""
    there = f"원래 저장소의 {name} 은 {have[:12]} 이다" if have else f"원래 저장소에 {name} 이 없다"
    return f"상자가 말한 커밋은 {head[:12]} 인데 {there}. 그사이 커밋했으면 {again}"


def from_base(cwd, branch, head, until):
    """`cwd` 의 저장소에 이미 있는 커밋 `head` 에서 `branch` 로 시작할 것(`Heir`). 거기 없으면 `BoxError`."""
    repo, why = _repo_of(os.path.expanduser(cwd or "~"))
    if not repo:
        raise BoxError(f"시작할 커밋을 찾을 저장소가 없다 — {why}")
    if not _branch_ok(branch) or not _SHA_RE.fullmatch(head):
        raise BoxError("브랜치 이름이나 커밋 번호의 꼴이 아니다")
    if _git(["cat-file", "-e", head + "^{commit}"], cwd=repo)[0]:
        raise BoxError(f"시작할 커밋 {head[:12]} 이 원래 저장소에 없다")
    return Heir(repo, branch, head, None, until)


def _etc(d, home):
    """상자 안의 사용자 이름과 localhost. 이 머신의 사용자 표는 넣지 않는다."""
    os.mkdir(d, 0o700)
    uid, gid = os.getuid(), os.getgid()
    try:
        user = pwd.getpwuid(uid).pw_name
    except KeyError:
        user = "box"
    try:
        group = grp.getgrgid(gid).gr_name
    except KeyError:
        group = "box"
    _write(os.path.join(d, "passwd"), f"{user}:x:{uid}:{gid}::{home}:/bin/bash\n")
    _write(os.path.join(d, "group"), f"{group}:x:{gid}:\n")
    _write(os.path.join(d, "hosts"), "127.0.0.1 localhost box\n")


def prepare(sid, cwd, heir=None, until=0.0):
    """상자의 폴더를 만들고 `cwd` 의 저장소를 클론한다. 저장소를 못 쓰면 빈 작업 폴더이고 `note` 에 까닭이 있다. `heir`(`Heir`)를 주면 그
    커밋의 그 브랜치에서 인계문과 앞 상자의 증거를 갖고 시작한다. 그때는 빈 폴더로 물러서지 않고 진다. `until` 은 클론을 마칠 단조 시각이다."""
    d, home = _dir(sid), _home()
    if os.path.exists(os.path.join(d, "box.json")):
        raise BoxError(f"이미 있는 상자다 — {sid}")
    if os.path.lexists(d):
        shutil.rmtree(d)        # 만들다 죽은 것. 상자는 `box.json` 이 있어야 뜨므로 아직 아무도 안 썼다
    for p in (ar_conf.root(), ar_conf.root("box"), d):
        os.makedirs(p, 0o700, exist_ok=True)
        os.chmod(p, 0o700)
    try:
        box = _fill(sid, d, home, os.path.expanduser(cwd or "~"), heir, until)
        _write(_fetched_path(box), "{}")        # 이 파일이 있으면 `api/<id8>/` 의 브랜치가 모두 여기서 센 것이다
        _write(os.path.join(d, "box.json"), json.dumps(box._asdict(), ensure_ascii=False))
        return box
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        raise


def _fill(sid, d, home, cwd, heir=None, until=0.0):
    paths = {k: os.path.join(d, k) for k in ("home", "work", "run")}
    for p in paths.values():
        os.mkdir(p, 0o700)
    _etc(os.path.join(d, "etc"), home)
    repo, why = _repo_of(cwd)
    if heir:
        if repo != heir.repo:
            raise BoxError(f"옛 세션의 저장소가 그 자리에 없다 — {heir.repo}{' (' + why + ')' if why else ''}")
        base_name = _base_name(repo)
        _clone(sid, repo, paths["work"], heir.head, heir, heir.until)
        _set_out(paths["work"], heir, base_name)
        return Box(sid, repo=repo, base=heir.head, note=_bring_proof(paths["home"], heir) if heir.proof else "", **paths)
    if not repo:
        return Box(sid, repo="", base="", note=f"{why}. 빈 작업 폴더({NEUTRAL})에서 시작한다", **paths)
    rc, out, _ = _git(["rev-parse", "--verify", "-q", "HEAD^{commit}"], cwd=repo)
    base = out.strip() if rc == 0 else ""
    _clone(sid, repo, paths["work"], base, until=until)
    _base_ref(paths["work"], _base_name(repo))
    _exclude(paths["work"])
    note = ""
    try:
        rc, out, _ = _git(["status", "--porcelain", "--untracked-files=normal"], cwd=repo, timeout=20)
        n = len(out.splitlines()) if rc == 0 else 0
        note = f"커밋하지 않은 것 {n}개는 상자에 없다" if n else ""
    except BoxError:
        pass
    return Box(sid, repo=repo, base=base, note=note, **paths)


def load(sid):
    """이미 만든 상자. 다시 클론하지 않는다."""
    d = _dir(sid)
    try:
        with open(os.path.join(d, "box.json"), encoding="utf-8") as f:
            m = json.load(f)
        return Box(sid, os.path.join(d, "home"), os.path.join(d, "work"), os.path.join(d, "run"), m["repo"], m["base"], m["note"])
    except FileNotFoundError:
        raise BoxError(f"상자가 없다 — {sid}") from None
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise BoxError(f"상자 기록을 못 읽었다 — {sid} ({type(e).__name__})") from None


def workdir(box, cwd=""):
    """상자 안의 작업 폴더. `cwd` 가 저장소 안의 폴더이고 클론에도 있으면 그 폴더다."""
    if not box.repo:
        return NEUTRAL
    real = os.path.realpath(os.path.expanduser(cwd)) if cwd else box.repo
    if not _under(real, box.repo):
        return box.repo
    try:
        os.close(_open_under(box.work, os.path.relpath(real, box.repo)))
    except OSError:
        return box.repo
    return real


# ---------------------------------------------------------------- OpenCode 설정

def _model_entry(model_name, place):
    model = {"name": model_name}
    if place.context:
        model["limit"] = {"context": place.context}
    if "in" in place.price and "out" in place.price:
        model["cost"] = {"input": place.price["in"], "output": place.price["out"]}
        if "cached" in place.price:
            model["cost"]["cache"] = {"read": place.price["cached"]}
    return model


def opencode_config(box, model_name, place, helper=None):
    """OpenCode 설정. 모델은 중계만 부른다. 곳의 주소와 키는 들지 않는다. 스킬과 막이는 상자 안의 관제소 코드에서 읽는다. `helper`(`<곳>/<모델>`, 곳)를
    주면 하위 일꾼은 그 모델로 돈다."""
    plug = _code_at(box.repo, _home()) + "/claude-plugin"
    models = {n: _model_entry(n, p) for n, p in ((model_name, place), *((helper,) if helper else ()))}
    return {
        "$schema": "https://opencode.ai/config.json",
        "model": f"{PROVIDER}/{model_name}",
        "update": "disable",
        "share": "disabled",
        "websearch": False,
        "permissions": [{"action": t, "resource": "*", "effect": "deny"} for t in DENY_TOOLS],
        "policies": [{"action": "provider.use", "resource": "*", "effect": "deny"},
                     {"action": "provider.use", "resource": PROVIDER, "effect": "allow"}],
        "providers": {PROVIDER: {"name": "관제소", "package": "@opencode/ai/providers/openai-compatible",
                                 "settings": {"baseURL": RELAY_URL + "/v1", "apiKey": "box"}, "models": models}},
        "skills": [plug + "/skills"],
        "agents": ar_rules.agents(f"{PROVIDER}/{helper[0]}" if helper else ""),
        "plugins": [{"package": f"{RUN}/{OC_PLUGIN}",
                     "options": {"dir": RUN, "guard": plug + "/hooks/worktree-archive-guard.py", "env": _guard_env(box.repo)}}],
    }


def _guard_env(repo):
    """막이가 지킬 저장소. 상자에는 사이트 설정이 없어 막이가 스스로는 하나도 못 찾고, 그러면 조용히 통과시킨다. 막이의 목록은 `:` 와
    `=` 로 나누므로 그 글자가 든 경로는 못 싣는다. 그때는 빈 목록을 준다. 막이는 빈 목록을 「못 읽었다」로 보고 모든 저장소를 지킨다."""
    return {"CLAUDE_WT_REPOS": "" if set(":=") & set(repo) else repo} if repo else {}


def write_config(box, conf):
    """설정과 플러그인을 `/run/wd` 에 둔다. 띄우기 전마다 부른다."""
    _write(os.path.join(box.run, CONFIG), json.dumps(conf, ensure_ascii=False, indent=1))
    os.makedirs(os.path.join(box.run, OC_PLUGIN), 0o700, exist_ok=True)
    with open(os.path.join(ar_conf.HERE, OC_PLUGIN, "index.js"), encoding="utf-8") as f:
        _write(os.path.join(box.run, OC_PLUGIN, "index.js"), f.read())


def write_text(box, name, text):
    """세션에 실을 글을 `/run/wd/<name>` 에 둔다 → 새로 썼나. 같은 글이면 그대로 둔다."""
    p = os.path.join(box.run, name)
    with contextlib.suppress(OSError, UnicodeDecodeError), open(p, encoding="utf-8") as f:
        if f.read() == text:
            return False
    _write(p, text)
    return True


def put_files(box, folder):
    """`folder` 바로 아래 파일들의 사본을 상자의 `driver.WORK_FILES` 에 둔다. 폴더를 얹지 않고 베낀다 — 상자가 사는 동안 바깥이 지우거나 옮겨도 되고,
    그 폴더의 이웃이 안 보인다. 링크와 하위 폴더는 뺀다. 못 베끼면 `BoxError`."""
    to = os.path.join(box.run, os.path.relpath(driver.WORK_FILES, RUN))
    try:
        os.mkdir(to, 0o700)
        with os.scandir(folder) as it:
            for e in it:
                if e.is_file(follow_symlinks=False):
                    shutil.copyfile(e.path, os.path.join(to, e.name), follow_symlinks=False)
    except OSError as e:
        raise BoxError(f"첨부를 상자에 못 넣었다 — {e.strerror or e}") from e


# ---------------------------------------------------------------- 띄우기

def _env_args(box, home, code, env):
    bad = sorted(set(env) - set(ENV_OK))
    if bad:
        raise BoxError(f"상자에 넣지 않는 환경 이름이다 — {', '.join(bad)}")
    if not env.get("OPENCODE_PASSWORD"):
        raise BoxError("OPENCODE_PASSWORD 가 없다")
    e = {"LANG": "C.UTF-8", **env, "HOME": home, "PATH": f"{os.path.dirname(OPENCODE)}:{code}/bin:{code}/claude-plugin/bin:/usr/bin:/bin",
         "CLAUDE_CODE_SESSION_ID": box.sid, "WATCHDOG_OPS": RELAY_URL, "WATCHDOG_TOKEN": "box", "OPENCODE_CONFIG": f"{RUN}/{CONFIG}",
         "WATCHDOG_CTX_FILE": f"{RUN}/{CTX}", "WATCHDOG_NAME_FILE": f"{RUN}/{NAME}",
         "WATCHDOG_DRIVER": "api",      # `handoff-relay` 가 이것으로 상자 안임을 안다. 경계가 아니라 길 고르기다
         "WATCHDOG_CLONE": box.repo,    # `side-run` 이 제 클론에서 불렀는지 본다. 저장소가 없으면 빈 글이다
         "WATCHDOG_LINK": config.OPS_SVC_BASE.rstrip("/"),      # `issue-*` 가 찍는 링크의 앞부분. 부르는 주소는 중계다
         "OPENCODE_DISABLE_MODELS_FETCH": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    return [x for k, v in e.items() for x in ("--setenv", k, v)]


CODE = "code"                           # 이 상자가 쓰는 관제소 코드의 사본. 띄울 때 새로 뜨고 끝나면 지운다
CODE_SKIP = ("specs", "evidence", "tests")      # 저장소에만 있고 배포 사본에는 없는 큰 폴더. 상자 안의 명령은 쓰지 않는다


def _copy_code(d):
    """관제소 코드를 `<d>/code` 에 새로 뜬다 → 그 자리. 맨 위 항목 가운데 점으로 시작하는 것(`.git` 등), 링크, 상태 폴더가 든 것은 뺀다.
    고친 때를 함께 옮긴다. 안 옮기면 `__pycache__` 가 묵은 것이 되어 명령마다 다시 컴파일한다."""
    code, state, to = _code_root(), os.path.realpath(wdhome.root()), os.path.join(d, CODE)
    for left in range(2, -1, -1):
        shutil.rmtree(to, ignore_errors=True)
        try:
            os.mkdir(to, 0o700)
            with os.scandir(code) as it:
                for e in it:
                    if e.name.startswith(".") or e.name in CODE_SKIP or e.is_symlink() or _under(state, e.path):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        shutil.copytree(e.path, os.path.join(to, e.name), symlinks=True)
                    elif e.is_file(follow_symlinks=False):
                        shutil.copy2(e.path, os.path.join(to, e.name), follow_symlinks=False)
            return to
        except OSError as e:            # 배포가 폴더를 갈아 끼우는 사이였을 수 있다(`shutil.Error` 도 `OSError` 다)
            if not left:
                raise BoxError(f"관제소 코드를 상자에 못 옮겼다 — {str(e)[:300]}") from e
            time.sleep(1)


def drop_code(box):
    """끝난 상자의 코드 사본을 지운다. 이어 띄우면 다시 뜬다."""
    shutil.rmtree(os.path.join(os.path.dirname(box.home), CODE), ignore_errors=True)


def _code_mounts(at, d):
    """관제소 코드의 사본을 항목마다 얹는다. 통째로 얹으면 그 안에 저장소가 설 자리를 만들 수 없다."""
    code = _copy_code(d)
    return ["--tmpfs", at, *(x for n in sorted(os.listdir(code)) for x in ("--ro-bind", os.path.join(code, n), f"{at}/{n}"))]


def argv(box, *, listen_fd, wall_fd, env):
    """상자를 띄우는 명령 전부. `env` 에는 `OPENCODE_PASSWORD` 가 꼭 있고 `LANG`, `TZ` 를 더할 수 있다.
    `wall_fd` 는 `wall()` 이 준 것이고 띄울 때 함께 물려준다.

    비밀번호는 이 머신의 `ps` 에 보인다. 그것이 지키는 포트는 상자 안에만 있고 바깥에서 닿는 소켓은 0700 폴더에 있다."""
    home = _home()
    code = _code_at(box.repo, home)
    at = box.repo or NEUTRAL
    d = os.path.dirname(box.home)
    # 집 안에 얹히는 자리는 집이 상자의 것이라 미리 진짜 폴더로 만들어 둔다. 코드 자리 안의 저장소는 새 tmpfs 위라 괜찮다.
    for p in {code, at}:
        if _under(p, home) and not (p == at and p != code and _under(at, code)):
            _mkdirs(box.home, os.path.relpath(p, home))
    literal = os.path.expanduser("~").rstrip("/")
    out = _base(wall_fd)
    for p in _ETC:
        if os.path.exists(p):
            out += ["--ro-bind", os.path.realpath(p), p]
    for n in ("passwd", "group", "hosts"):
        out += ["--ro-bind", os.path.join(d, "etc", n), f"/etc/{n}"]
    out += ["--bind", box.home, home]
    if literal != home and not _under(literal, home):
        out += ["--symlink", home, literal]
    out += _code_mounts(code, d)
    out += ["--bind", box.work, at, "--remount-ro", code]
    out += ["--ro-bind", box.run, RUN, "--ro-bind", ar_conf.opencode_bin(), OPENCODE,
            "--ro-bind", os.path.join(ar_conf.HERE, "ar_inside.py"), INSIDE]
    out += _env_args(box, home, code, env)
    return out + ["--chdir", at, "--", "/usr/bin/python3", "-I", INSIDE, str(int(listen_fd)), OPENCODE, "serve", "--port", "4096"]


# ---------------------------------------------------------------- 상자 안에 도는 것

# OpenCode 2.6.7 이 모델의 셸 도구에만 붙이는 환경변수. 프로세스의 자리로는 못 가른다 — OpenCode 도 도우미를 띄워 둔다(`probe.py` 가 본다)
SHELL_MARK = b"OPENCODE_SESSION_ID="


def commands(pid):
    """상자에서 도는 모델의 명령들 {pid: 글} — 겹쳐 띄운 것은 맨 위 하나. `pid` 는 상자를 띄운 프로세스다. 글은 상자가 지은 것이다."""
    got, todo = {}, [pid]
    while todo:
        p = todo.pop()
        with contextlib.suppress(OSError), open(f"/proc/{p}/environ", "rb") as env, open(f"/proc/{p}/cmdline", "rb") as cmd:
            if b"\0" + SHELL_MARK in b"\0" + env.read(1 << 20):
                args = cmd.read(4096).decode("utf-8", "replace").rstrip("\0").split("\0")
                if args != [""]:
                    got[p] = " ".join((args[2] if args[1:2] == ["-c"] and len(args) > 2 else " ".join(args)).split())[:100]
                continue
        with contextlib.suppress(OSError):
            for t in os.listdir(f"/proc/{p}/task"):
                with contextlib.suppress(OSError), open(f"/proc/{p}/task/{t}/children", encoding="ascii") as f:
                    todo += map(int, f.read().split())
    return got


# ---------------------------------------------------------------- 브랜치 가져오기

def _branch_ok(name):
    """`git check-ref-format` 의 규칙에 맞는 브랜치 이름인가. 이름은 상자가 지은 글이라 git 에 넘기기 전에 본다."""
    return bool(name) and len(name) <= 200 and not (
        re.search(r"[\x00-\x20\x7f~^:?*\[\\]|\.\.|@\{|//", name) or name[0] in "-/" or name[-1] in "/." or name == "@"
        or any(p.startswith(".") or p.endswith(".lock") for p in name.split("/")))


def _reader(work, wall_fd, write=False):
    """클론을 읽는 명령을 가두는 앞머리. 그 클론만 보이고 읽기 전용이다. `write` 는 상자가 뜨기 전에 파일을 펼 때만 준다."""
    return [*_base(wall_fd), "--bind" if write else "--ro-bind", work, work, "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", "/nonexistent",
            "--setenv", "GIT_CONFIG_GLOBAL", "/dev/null", "--setenv", "GIT_CONFIG_NOSYSTEM", "1", "--setenv", "GIT_OPTIONAL_LOCKS", "0",
            "--setenv", "GIT_NO_LAZY_FETCH", "1", "--setenv", "GIT_PROTOCOL", "version=2", "--chdir", "/", "--"]


def _git_from(work, args, *rest, timeout, cwd="/"):
    """클론을 읽는 git(`ls-remote`·`fetch`). 클론을 여는 쪽은 작은 상자 안에서 돈다. git 은 물려받은 파일 번호를 자식에게 넘긴다."""
    with wall() as fd:
        pack = shlex.join([*_reader(work, fd), "git-upload-pack"])
        return _git(["-c", "protocol.allow=never", "-c", "protocol.file.allow=always", *args, f"--upload-pack={pack}", work, *rest],
                    timeout=timeout, cwd=cwd, fds=(fd,))


def _heads(work):
    """({브랜치: sha}, {인계문을 저장한 브랜치: sha}, HEAD 의 sha, {원격 추적 브랜치: sha})."""
    rc, out, err = _git_from(work, ["ls-remote"], "HEAD", "refs/heads/*", "refs/handoff/*", "refs/remotes/origin/*", timeout=60)
    if rc:
        raise BoxError(f"클론을 못 읽었다 — {err[-500:]}")
    heads, hands, remotes, head = {}, {}, {}, ""
    for ln in out.splitlines():
        sha, _, ref = ln.partition("\t")
        if not _SHA_RE.fullmatch(sha):
            continue
        if ref == "HEAD":
            head = sha
        elif ref.startswith("refs/heads/") and _branch_ok(ref[11:]) and len(heads) < MAX_REFS:
            heads[ref[11:]] = sha
        elif ref.startswith("refs/handoff/") and _branch_ok(ref[13:]) and len(hands) < MAX_REFS:
            hands[ref[13:]] = sha
        elif ref.startswith("refs/remotes/origin/") and ref != "refs/remotes/origin/HEAD" and _branch_ok(ref[20:]) and len(remotes) < MAX_REFS:
            remotes[ref[20:]] = sha
    return heads, hands, head, remotes


# 가져올 것의 이름 — 브랜치는 그 이름 그대로이고, 저장한 인계문(`handoff-relay save` 가 쓰는 `refs/handoff/<브랜치>`)은 앞에 `:` 가 붙는다.
# `:` 은 브랜치 이름에 못 쓰는 글자라 둘이 겹치지 않는다. 장부(`fetched.json`)도 이 이름으로 적는다.
HAND = ":"


def _dest(box, n):
    """가져온 것이 원래 저장소에 서는 ref."""
    kind, name = ("handoff", n[1:]) if n[:1] == HAND else ("heads", n)
    return f"refs/{kind}/api/{box.sid[:8]}/{name}"


def _brought(box):
    """{이름: sha} — 이 상자에서 가져와 원래 저장소에 지금 서 있는 것."""
    return {**_ours(box.repo, _dest(box, "")), **{HAND + n: s for n, s in _ours(box.repo, _dest(box, HAND)).items()}}


def _ours(repo, top):
    rc, out, err = _git(["for-each-ref", "--format=%(objectname) %(refname)", top], cwd=repo)
    if rc:
        raise BoxError(f"원래 저장소를 못 읽었다 — {err[-300:]}")
    return {r[len(top):]: s for s, _, r in (x.partition(" ") for x in out.splitlines())}


# 마지막으로 가져온 자리 — `box/<sid>/fetched.json` 의 `got`({브랜치: sha})과 `try`(가져오기 직전에 적은 것). 상자에는 `home`·`work`·`run`
# 만 얹혀 이 파일이 안 보인다. 원래 저장소의 브랜치가 이 자리에 그대로 있어야 바깥이 고쳐 써도 되는 것이다. 다르면 사람이 고쳤거나 지운 것이다.

def _handed_path(work):
    """건네받은 인계문의 사본 — 상자가 못 보는 자리다. 상자의 것이 그대로면 잃을 것이 아니다(`leftover`)."""
    return os.path.join(os.path.dirname(work), "handed.md")


def _same_note(box, note):
    """git 이름이 `note` 인 글이 건네받은 인계문 그대로거나 원래 저장소에 있나."""
    try:
        with open(_handed_path(box.work), "rb") as f:
            raw = f.read()
    except OSError:
        raw = None
    if raw is not None and note == hashlib.new("sha1" if len(note) == 40 else "sha256", b"blob %d\0" % len(raw) + raw).hexdigest():
        return True
    return _git(["cat-file", "-e", note], cwd=box.repo)[0] == 0


def _fetched_path(box):
    return os.path.join(os.path.dirname(box.home), "fetched.json")


def _fetched(box):
    """(`got`, `try`). 없거나 깨졌으면 (None, {}) — 무엇을 가져왔는지 모르는 상자다."""
    try:
        with open(_fetched_path(box), encoding="utf-8") as f:
            m = json.load(f)
        return dict(m.get("got") or {}), dict(m.get("try") or {})
    except (OSError, ValueError, AttributeError, TypeError):
        return None, {}


def _merged(repo, sha):
    """그 커밋이 원래 저장소의 어느 브랜치에든 이미 들어 있나."""
    rc, out, _ = _git(["for-each-ref", "--count=1", "--format=x", f"--contains={sha}", "refs/heads", "refs/tags", "refs/remotes"], cwd=repo)
    return rc == 0 and bool(out.strip())


def fetch_back(box):
    """클론의 브랜치를 원래 저장소의 `refs/heads/api/<id8>/` 로 가져온다. 바뀐 브랜치의 짧은 이름을 준다. 새것이 없으면 빈 목록이다.

    저장한 인계문(`refs/handoff/<브랜치>`)도 같은 길로 `refs/handoff/api/<id8>/<브랜치>` 에 가져온다. 돌려주는 이름에는 넣지 않는다.
    못 가져온 것은 브랜치와 같이 말한다.

    브랜치 없이 커밋했으면 `api/<id8>/detached` 다. 일부만 가져왔으면 `BoxError.updated` 에 가져온 것이 있다.

    사람이 그 브랜치에 커밋했으면 덮지 않는다. 가져오는 사이에 한 커밋도 같다(`_move`). 상자가 그 뒤 나아갔으면 `BoxError` 로 말하고,
    사람이 그 브랜치의 이름을 바꾸거나 지우면 다음에 가져온다. 사람이 지운 브랜치는 상자에 새 커밋이 생겼을 때만 다시 만든다."""
    if not box.repo:
        return []
    if not os.path.isdir(box.repo):
        raise BoxError(f"원래 저장소가 없다 — {box.repo}")
    heads, hands, head, remotes = _heads(box.work)
    seen = {**heads, **{HAND + n: s for n, s in hands.items()}}
    if head and head not in heads.values() and "detached" not in heads:
        seen["detached"] = head
    old = _brought(box)
    was, tried = _fetched(box)
    got = {**(was or {}), **{n: s for n, s in tried.items() if old.get(n) == s}}
    want, bad = {}, {}              # want: {브랜치: (sha, 고쳐 써도 되나)}, bad: {브랜치: (갈래, 까닭)}
    for n, sha in sorted(seen.items()):
        have, mine = old.get(n), got.get(n)
        if sha == have:
            got[n] = sha
        elif sha == mine or not have and (sha == box.base or sha == remotes.get(n) and _merged(box.repo, sha)):
            pass                    # 전에 가져왔거나, 떠 올 때 그대로다(기준 브랜치 로컬 이름도 여기다). `origin/*` 는 상자가 옮길 수 있어 원본에 묻는다
        elif have and have == mine:
            want[n] = sha, True
        elif not have and mine is None and was is not None:
            want[n] = sha, False                            # 상자가 새로 만든 브랜치
        elif _merged(box.repo, sha):
            got[n] = sha
        elif have and (mine or n[0] == HAND):   # 인계문의 ref 는 뒤로 가도 git 이 안 막는다. 모르는 자리면 덮지 않는다
            bad[n] = HELD_HAND if n[0] == HAND else HELD
        else:                       # 지운 뒤 나아갔거나 전에 가져온 자리를 모른다. 앞으로만 옮긴다
            want[n] = sha, False

    def note(**more):
        text = json.dumps({"got": got, **more}, ensure_ascii=False)
        with contextlib.suppress(FileNotFoundError), open(_fetched_path(box), encoding="utf-8") as f:
            if f.read() == text:
                return
        _write(_fetched_path(box), text)

    def bring(names):
        """커밋만 가져온다. 이름은 아직 안 바꾼다."""
        rc, _, err = _git_from(box.work, ["-c", "protocol.version=2", "-c", "fetch.fsckObjects=true", "-c", "transfer.fsckObjects=true", "fetch",
                                          "--no-tags", "--no-prune", "--no-write-fetch-head", "--no-recurse-submodules", "--no-auto-maintenance"],
                               *sorted({want[n][0] for n in names}), timeout=300, cwd=box.repo)
        return "" if rc == 0 else err[-300:] or f"rc={rc}"

    updated = []
    if want:
        # 이름을 바꾸는 git 은 이 프로세스가 죽어도 끝까지 돈다. 먼저 적어 두지 않으면 다음에 그 자리를 사람의 커밋으로 본다
        note(**{"try": {n: v[0] for n, v in want.items()}})
        if bring(want):             # 하나가 걸리면(깨진 객체) 나머지까지 지지 않게 하나씩 다시 한다
            bad.update({n: ("other", why) for n in sorted(want) if (why := bring([n]))})
        for n in sorted(set(want) - set(bad)):
            sha, force = want[n]
            if n[0] == HAND and _git(["cat-file", "-t", sha], cwd=box.repo)[1].strip() != "commit":     # 브랜치와 달리 아무 객체나 가리킬 수 있다
                bad[n] = "other", "저장한 인계문이 아니다(커밋이 아니다)"
            elif why := _move(box.repo, _dest(box, n), sha, old.get(n), force):
                bad[n] = HELD_HAND if n[0] == HAND and why == HELD else why
            elif _ours(box.repo, _dest(box, n)).get("") == sha:
                got[n] = sha
                if n[0] != HAND:
                    updated.append(_dest(box, n)[11:])
    note()
    if bad:
        stuck = {_dest(box, n).removeprefix("refs/heads/"): v for n, v in sorted(bad.items())}
        raise BoxError("브랜치를 못 가져왔다 — " + " / ".join(f"{n}: {why}" for n, (_, why) in stuck.items()), updated, stuck)
    return updated


HELD = "held", ("상자 밖에서 고친 브랜치라 덮지 않았다. 상자의 새 커밋은 상자에만 있다. 그 브랜치의 이름을 바꾸거나(git branch -m) 지우면 다음 턴이 끝날 때 "
                "가져온다")
HELD_HAND = "held", ("상자 밖에서 바뀐 인계문이라 덮지 않았다. 상자의 새 인계문은 상자에만 있다. 그 ref 를 지우면(git update-ref -d) 다음 턴이 끝날 때 "
                     "가져온다")
OPEN = "open", "원래 저장소에서 체크아웃돼 있어 옮기지 않았다. 상자의 새 커밋은 상자에만 있다. 다른 브랜치로 옮겨 가면 다음 턴이 끝날 때 가져온다"


def _move(repo, ref, sha, have, force):
    """원래 저장소의 브랜치를 `have`(없던 것이면 None)에서 `sha` 로 바꾼다. 못 바꿨으면 (갈래, 까닭). 그사이 지워졌으면 두고 None 이다.

    바꾸기는 `update-ref` 로 한다. 읽은 값 그대로일 때만 바꾸므로, 가져오는 사이에 사람이 한 커밋을 덮지 않는다. 다만 체크아웃된 브랜치인지,
    앞으로만 가는지는 안 보므로 그 둘은 바로 앞에서 `git fetch` 의 연습(`--dry-run`)에 맡긴다."""
    rc, _, err = _git(["-c", "protocol.version=2", "-c", "protocol.file.allow=always", "fetch", "--dry-run", "--no-tags", "--no-prune",
                       "--no-write-fetch-head", "--no-recurse-submodules", "--no-auto-maintenance", ".", f"{'+' * force}{sha}:{ref}"], cwd=repo, timeout=60)
    if rc:
        return HELD if "(non-fast-forward)" in err else OPEN if "refusing to fetch into" in err else ("other", err[-300:] or f"rc={rc}")
    rc, _, err = _git(["update-ref", "--no-deref", "-m", "apirun: 상자에서 가져옴", ref, sha, have or "0" * len(sha)], cwd=repo)
    if rc == 0:
        return None
    now = _ours(repo, ref).get("")
    return ("other", err[-300:] or f"rc={rc}") if now == have else HELD if now else None


# ---------------------------------------------------------------- 치우기

# 클론을 읽는 작은 상자 안에서 돈다. 딸린 작업 폴더와 하위 모듈은 `.git` 안의 등록만 본다. 작업 폴더는 상자의 집에도 둘 수 있고 거기는
# 이 상자에 안 보인다. OpenCode 는 저장소 상태를 제 집에 담으므로 여기에는 모델이 만든 것만 있다.
_LOOK = r"""import json, os, re
def names(p):
    try: return os.listdir(p)
    except FileNotFoundError: return []
def tell(what, p="", left=()):
    print(json.dumps([what, os.fsencode(p).decode("utf-8", "replace"), sorted(left)]))
    raise SystemExit
if names(".git/worktrees"): tell("tree")
if names(".git/modules"): tell("repo", ".git/modules")
for n in ("rebase-merge", "rebase-apply", "sequencer", "MERGE_HEAD", "MERGE_AUTOSTASH", "CHERRY_PICK_HEAD", "REVERT_HEAD"):
    if os.path.lexists(".git/" + n): tell("half", n)
blind = []
for top, dirs, files in os.walk(".", onerror=blind.append):
    if top == ".": dirs.remove(".git")
    elif ".git" in dirs or ".git" in files or {"objects", "refs"} <= set(dirs) and "HEAD" in files: tell("repo", top[2:])
if blind: tell("blind", blind[0].filename or "")
if os.path.lexists(".git/reftable"): tell("blind", ".git/reftable")
try: log = open(".git/logs/HEAD", "rb").read()
except FileNotFoundError: log = b""
left = re.findall(rb"\tcheckout: moving from ([0-9a-f]{40}|[0-9a-f]{64}) to ", log)
left += re.findall(rb"^[0-9a-f]+ ([0-9a-f]+) .*\n\Z", log, re.M)    # 커밋 없는 브랜치(--orphan)로 옮기면 떠났다는 줄이 없다
tell("", left={m.decode() for m in left})
"""


def _hidden(box):
    """(`git status` 가 말하지 않는 것 가운데 잃을 것, 없으면 빈 글 — 딸린 작업 폴더, 안에 든 다른 저장소, 하다 만 머지나 다시 얹기 ·
    브랜치 없이 있다가 떠난 커밋들)."""
    with wall() as fd:
        rc, out, _ = _run([*_reader(box.work, fd), "/usr/bin/env", "-C", box.work, "/usr/bin/python3", "-I", "-c", _LOOK], timeout=60, fds=(fd,))
    try:
        what, where, left = json.loads(out)
        where = " ".join(where.split())[:80]
        if rc == 0:
            return {"": "", "tree": "딸린 작업 폴더(git worktree)가 있다", "half": f"하다 만 git 작업이 있다({where})",
                    "repo": f"안에 다른 git 저장소가 있다 — {where}", "blind": f"못 여는 자리가 있어 다 못 봤다 — {where}"}[what], left
    except (ValueError, KeyError, AttributeError, TypeError):
        pass
    raise BoxError("클론의 폴더를 못 읽었다")


def _in_clone(box, *args):
    with wall() as fd:
        rc, out, _ = _run([*_reader(box.work, fd), "git", "-C", box.work, *args], timeout=60, fds=(fd,))
    if rc:
        raise BoxError("클론의 기록을 못 읽었다")
    return out.splitlines()


def _loose(box, left, taken):
    """어느 브랜치에도 없고 원래 저장소에도 없는 것, 없으면 빈 글 — 꼬리표나 메모(notes)에만 걸린 것과, 브랜치 없이 커밋하고 떠난 것.
    `left` 는 떠난 커밋들, `taken` 은 이미 가져온 커밋이다. 고쳐 쓰거나 되감아 버린 커밋은 안 센다. 모델이 버린 것이고,
    그것까지 세면 평범한 상자가 안 치워진다."""
    # 떠 둔 변경과 다른 PC 의 브랜치 사본(#20676)은 때가 되면 지워진다. 거기에만 있는 것은 저장소에 있는 것이 아니다.
    theirs = {s for r, s in _ours(box.repo, "refs/").items() if not r.startswith(("wip/", "pc/"))}
    odd, tips = {}, {}
    for ln in _in_clone(box, "for-each-ref", "--format=%(objectname) %(objecttype) %(*objectname) %(refname)"):
        sha, kind, inner, ref = ln.split(" ", 3)
        if ref.startswith(("refs/heads/", "refs/remotes/")) or sha in theirs:
            continue
        if kind == "commit" or kind == "tag" and inner:
            tips.setdefault(inner or sha, ref)
        else:
            odd[sha] = ref
    if odd:
        return f"원래 저장소에 없는 {next(iter(odd.values()))[:80]} 이 있다"
    tips = {sha: ref for sha, ref in ({sha: "" for sha in left} | tips).items() if sha != box.base and sha not in taken}
    if not tips:
        return ""
    if len(tips) > 5000:
        return "꼬리표나 떠난 자리가 너무 많아 다 못 봤다"
    alone = tips.keys() & set(_in_clone(box, "rev-list", "--ignore-missing", *tips, "--not", "--branches", "--"))
    for sha in sorted(alone):
        if not _merged(box.repo, sha):
            return f"{tips[sha][:80]} 의 커밋이 어느 브랜치에도 없다" if tips[sha] else "브랜치 없이 한 커밋을 못 가져왔다"
    return ""


def leftover(box):
    """이 상자를 지우면 잃을 것, 없으면 빈 글. 못 알아냈으면 그것도 잃을 것으로 친다. 상자가 떠 있지 않을 때 부른다.

    브랜치와 저장한 인계문마다 가져온 커밋이어야 하고(가져온 뒤 사람이 고치거나 지운 것은 가져온 것이다), 치워 둔 것(stash)과 커밋하지 않은 것, 클론에만
    있는 커밋이나 저장소(`_loose`·`_hidden`)가 없어야 한다. `git status` 에서 가린 인계문은 그 글이 원래 저장소에 있어야 한다. `.gitignore` 에 든 파일과 상자의 집에 둔 것은 안 센다."""
    if not box.repo:
        return "저장소 없는 작업 폴더에 파일이 있다" if os.listdir(box.work) else ""
    if not os.path.isdir(box.repo):
        return f"원래 저장소가 없다 — {box.repo}"
    try:
        with wall() as fd:
            rc, out, _ = _run([*_reader(box.work, fd), "git", "-C", box.work, "status", "--porcelain", "--untracked-files=normal"],
                              timeout=60, fds=(fd,))
        if rc:
            return "클론의 상태를 못 읽었다"
        if out.strip():
            return f"커밋하지 않은 것이 {len(out.splitlines())}개 있다"
        rc, out, _ = _git_from(box.work, ["ls-remote"], "HEAD", "refs/heads/*", "refs/stash", "refs/remotes/origin/*", timeout=60)
        if rc:
            return "클론의 브랜치를 못 읽었다"
        ours = _brought(box)
    except BoxError as e:
        return str(e)
    pairs = [ln.partition("\t")[::2] for ln in out.splitlines()]
    remotes = {ref[20:]: sha for sha, ref in pairs if ref.startswith("refs/remotes/origin/") and ref[20:] != "HEAD"}
    # `HEAD` 는 `refs/remotes/origin/HEAD` 에도 맞는다. 원본의 브랜치이고, 이어받은 상자에서는 떠 온 자리(base)와 다르다. 인계문은 `_loose` 가 본다
    refs = [(sha, ref) for sha, ref in pairs if not ref.startswith(("refs/remotes/", "refs/handoff/"))]
    heads = {ref[11:]: sha for sha, ref in refs if ref.startswith("refs/heads/")}
    got = _fetched(box)[0] or {}
    for sha, ref in refs:
        if ref == "refs/stash":
            return "치워 둔 것(stash)이 있다"
        if ref == "HEAD":
            if sha != box.base and sha not in heads.values() and sha not in (ours.get("detached"), got.get("detached")):
                return "브랜치 없이 한 커밋을 못 가져왔다"
        elif sha != box.base and sha not in (ours.get(ref[11:]), got.get(ref[11:])) and \
                not (sha == remotes.get(ref[11:]) and _merged(box.repo, sha)):
            return f"브랜치 {ref[11:][:80]} 를 못 가져왔다"
    try:
        why, left = _hidden(box)
        why = why or _loose(box, left, {ours.get("detached"), got.get("detached"), *(s for n, s in got.items() if n[0] == HAND)})
        if not why and _in_clone(box, "status", "--porcelain", "--ignored", "--", HANDOFF) == [f"!! {HANDOFF}"]:
            (note,) = _in_clone(box, "hash-object", "--no-filters", "--", HANDOFF)
            if not _same_note(box, note):
                why = f"저장하지 않은 {HANDOFF} 가 있다"
        return why
    except BoxError as e:
        return str(e)


def _erase(top):
    """`top` 을 통째로 지운다. 상자가 권한을 뺐거나 경로가 4,096바이트를 넘게 겹친 폴더도 지우고, 링크는 따라가지 않는다.

    안의 폴더를 하나씩 `top` 바로 아래로 옮긴 뒤 비운다. 그래서 깊이와 상관없이 경로는 짧고 파일 번호는 넷이면 된다. 폴더를 옮기려면
    그 폴더에 쓸 수 있어야 해(`..` 가 바뀐다) 권한부터 푼다. 도중에 죽으면 옮긴 것이 `top` 아래에 남아 다음 부름이 마저 지운다."""
    os.chmod(top, 0o700)
    at = _open_dir(top)
    try:
        todo = [""]
        while todo:
            name = todo.pop()
            fd = _open_dir(name, at) if name else at
            try:
                with os.scandir(fd) as it:
                    items = [(e.name, e.is_dir(follow_symlinks=False)) for e in it]
                for n, is_dir in items:
                    if not is_dir:
                        os.unlink(n, dir_fd=fd)
                        continue
                    here = os.open(n, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
                    try:
                        os.chmod(f"/proc/self/fd/{here}", 0o700)
                    finally:
                        os.close(here)
                    new = f".gone-{secrets.token_hex(12)}"
                    os.rename(n, new, src_dir_fd=fd, dst_dir_fd=at)
                    todo.append(new)
            finally:
                if fd != at:
                    os.close(fd)
            if name:
                os.rmdir(name, dir_fd=at)
    finally:
        os.close(at)
    os.rmdir(top)


def exists(sid):
    """띄울 수 있는 상자가 있나. 만들다 죽었거나 지우다 만 것은 폴더만 남는다(`remains`)."""
    return os.path.isfile(os.path.join(_dir(sid), "box.json"))


def remains(sid):
    return os.path.isdir(_dir(sid))


def discard(sid):
    """상자를 통째로 지운다. 상자가 떠 있지 않을 때 부른다. 표식부터 지워, 지우다 죽어도 반쪽 상자를 다시 띄우지 않는다."""
    d = _dir(sid)
    if not os.path.isdir(d):
        return
    try:
        os.unlink(os.path.join(d, "box.json"))
    except FileNotFoundError:
        pass
    _erase(d)
