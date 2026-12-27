"""이 PC 가 관제소 PC 인가(이슈 #20676 판 2, 설계서 11.4절).

PC 마다 `<상태 뿌리>/owner.json` 하나가 「지금 주인이 누구인가」와 번호를 든다. 관제소를 옮기거나 되돌릴 때마다 번호가 1 는다.

- **파일이 없으면 이 PC 가 주인이다**(번호 0). 한 PC 구성과 다른 사람의 관제소는 아무것도 할 것이 없다.
- **파일이 있는데 못 읽으면 주인이 아니다.** 「모른다」를 「주인이다」로 읽으면 작업자 PC 가 제 DB 에 조용히 쓴다.
- `here` 를 따로 적는다. 호스트 이름을 견주면 이름이 헷갈리게 붙은 PC 에서 틀린다.

표준 라이브러리와 `wdhome` 만 싣는다 — DB 를 열 때마다 지나는 길이다(`dbdoor.side`)."""
import collections
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
import re
import socket
import sys
import tempfile

import wdhome

NAME = "owner.json"
PC_NAME = "pc-name"         # `run/` 아래. 이 작업자 PC 의 이름 — 다리가 이을 때 적는다
PERMIT = "work-permit"      # `run/` 아래. 작업자 PC 의 짝이 새로 적는 작업 허가(`pcagent._Permit`)
EXIT_NOT_OWNER = 3

# here: 이 PC 가 관제소 PC 인가 · gen: 번호 · owner: 주인의 이름(없으면 빈 글) · error: 파일이 있는데 못 읽은 까닭(없으면 빈 글)
Owner = collections.namedtuple("Owner", "here gen owner error")
_ALONE = Owner(True, 0, "", "")
_PC = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")      # `pcs._NAME_RE` 의 꼴

_cache = {}         # 경로 → (파일 지문, Owner). 파일이 그대로면 stat 한 번으로 답한다


def path(root=None):
    """`root`(기본은 지금 상태 뿌리)의 주인 파일 자리."""
    return os.path.join(root, NAME) if root else wdhome.path(NAME)


def _bad(why):
    return Owner(False, 0, "", why)


def _parse(p):
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except OSError as e:
        return _bad(f"{p} 를 못 읽었다({e.strerror or type(e).__name__})")
    except (ValueError, RecursionError):
        return _bad(f"{p} 가 깨졌다(JSON 이 아니다)")
    if not isinstance(d, dict) or type(d.get("here")) is not bool or type(d.get("gen")) is not int or d["gen"] < 0 \
            or not isinstance(d.get("owner"), str):
        return _bad(f"{p} 의 꼴이 다르다(here·gen·owner 가 있어야 한다)")
    return Owner(d["here"], d["gen"], d["owner"], "")


def state(root=None):
    """지금의 주인. 던지지 않는다 — 못 읽은 것은 `here=False` 와 `error` 로 말한다."""
    p = path(root)
    try:
        st = os.stat(p)
    except FileNotFoundError:
        # 가리키는 곳이 없는 링크도 이 오류다. 파일을 놓으려던 자리이니 「없다」로 읽지 않는다.
        return _bad(f"{p} 가 가리키는 파일이 없다") if os.path.islink(p) else _ALONE
    except OSError as e:
        return _bad(f"{p} 를 못 읽었다({e.strerror or type(e).__name__})")
    mark = (st.st_mtime_ns, st.st_ctime_ns, st.st_ino, st.st_size)
    hit = _cache.get(p)
    if hit is None or hit[0] != mark:
        got = _parse(p)
        if got.error:               # 권한이나 일시 오류는 파일 지문을 안 바꾸고 풀린다 — 다음 번에 다시 읽는다
            return got
        hit = _cache[p] = (mark, got)
    return hit[1]


def worker():
    """이 PC 가 관제소 PC 가 아닌가(모르는 것도 참이다) — 콘솔에 다리로 가야 하는 쪽이다. 시험이 운영의 뿌리를 보면 거짓이다: 작업자 PC 에서
    돌린 시험이 그 PC 의 다리로 운영 콘솔을 부르지 않게."""
    return not state().here and not (wdhome.in_pytest() and wdhome.is_default())


def pc_name():
    """관제소가 이 작업자 PC 를 부르는 이름(`run/pc-name`). DB 의 `pc` 칸이 이 이름이면 이 PC 의 세션이다. 관제소 PC 면 파일이 남아 있어도 빈
    글이고, 관제소 PC 인지 모르거나 이름을 아직 못 받았거나 꼴이 아니어도 빈 글이다."""
    if not worker() or state().error:
        return ""
    try:
        with open(wdhome.path("run", PC_NAME), encoding="utf-8") as f:
            name = f.read(64).strip()
    except (OSError, ValueError):
        return ""
    return name if _PC.fullmatch(name) else ""


def mine():
    """작업자의 주인 파일에 적을 이 관제소 `(번호, 이름)`. 파일이 없는 관제소의 이름은 호스트 이름이다 — 화면의 PC 이름은 사람이 바꾼다. 같은 PC 의
    다른 벌(이슈 #20204)은 뒤에 상태 뿌리의 폴더 이름과 뿌리의 지문이 붙는다: 이름이 같으면 두 벌이 한 작업자를 말없이 뺏는다."""
    o = state()
    if o.owner or wdhome.is_default():
        return o.gen, o.owner or socket.gethostname()
    root = os.path.realpath(wdhome.root())
    word = re.sub(r"[^A-Za-z0-9_-]+", "", os.path.basename(root)) or "wd"
    return o.gen, f"{socket.gethostname()}/{word}-{hashlib.sha256(root.encode()).hexdigest()[:6]}"


def write(here, gen, owner, root=None):
    """주인 파일을 바꿔 끼운다 → 새 `Owner`. 관제소 PC 가 되면 작업 허가도 지운다. 지금보다 작은 번호와 못 읽는 파일 위에는 안 쓴다(`ValueError`).

    같은 번호는 받는다 — 관제소의 번호가 아직 0 일 때 작업자에 처음 놓는 파일도 0 이다."""
    if type(here) is not bool or type(gen) is not int or gen < 0 or not isinstance(owner, str):
        raise ValueError(f"주인 파일에 못 적을 값이다: here={here!r} gen={gen!r} owner={owner!r}")
    p = path(root)
    d = os.path.dirname(p)
    os.makedirs(d, exist_ok=True)
    lock = os.open(p + ".lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)        # 읽고 견주고 쓰는 사이에 더 큰 번호가 들어오지 않게 한다
        now = state(root)
        if now.error:
            raise ValueError(f"지금 주인 파일을 못 읽어 덮어쓰지 않는다 — {now.error}")
        if gen < now.gen:
            raise ValueError(f"번호 {gen} 은 지금 번호 {now.gen} 보다 작다 — 옛 관제소의 말이다")
        row = {"gen": gen, "here": here, "owner": owner,
               "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
        fd, tmp = tempfile.mkstemp(prefix=NAME + ".", dir=d)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(row, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, p)
        except BaseException:
            os.unlink(tmp)
            raise
        if here:            # 관제소 PC 에는 허가를 새로 적을 이가 없다 — 남으면 9분 뒤 이 PC 의 배경 세션이 모두 선다
            with contextlib.suppress(FileNotFoundError):
                os.unlink(os.path.join(d, "run", PERMIT))
    finally:
        os.close(lock)
    return state(root)


def why_not(o):
    """주인이 아닌 까닭 한 줄."""
    if o.error:
        return f"관제소 PC 인지 알 수 없다: {o.error}"
    return f"이 PC 는 관제소 PC 가 아니다(관제소는 {o.owner or '다른 PC'}, 번호 {o.gen})"


def require(what):
    """이 PC 가 관제소 PC 가 아니면 한 줄 말하고 종료 코드 3 으로 끝낸다. 관제소 PC 에서만 도는 프로그램이 처음에 부른다. 작업자가 있는 관제소면
    부팅마다 한 번, 그새 관제소가 옮겨 갔는지 작업자들에 묻는다(`ownerask`)."""
    o = state()
    if o.here and os.path.exists(wdhome.path("run", "links-want.json")):
        import ownerask     # 함수 안 — 작업자가 없으면 안 싣는다
        ownerask.at_boot()
        o = state()
    if not o.here:
        print(f"[{what}] {why_not(o)} — 여기서는 돌지 않는다", file=sys.stderr)
        raise SystemExit(EXIT_NOT_OWNER)
