"""errand — 관제소 PC 가 시킨 일(부탁)을 작업자 PC 에서 돌린다(이슈 #20676 판 4, 설계서 3.3·5.4절).

`python3 errand.py serve --pc <이름>` 은 `pcagent link` 가 자식으로 띄우고, 관제소 쪽은 `call`·`ask_what` 만 안다. 둘 사이의 다리는 `pclink` 다.

- **번호 하나는 많아야 한 번 돈다.** 장부(`Book`)의 새 파일이 디스크에 닿은 뒤에만 `got` 을 말하고 몸통을 부른다. 파일이 이미 있으면 안 한다.
  답이 안 적힌 장부(`started`)는 하다가 죽은 것이라 아무도 다시 하지 않는다. 저절로 다시 하는 자리는 어디에도 없다.
- **「안 했다」는 약속이다.** `what` 에 `none` 이라고 답하기 전에 그 번호를 장부에 막아 둔다. 다리나 옛 자식 안에 남아 있던 `do` 가 뒤늦게 와도
  안 돈다 — 관제소는 그 답을 듣고 같은 일을 새 번호로 다시 시킬 수 있다.
- **몸통은 DB 를 안 연다.** 관제소의 DB 는 이 PC 의 세션을 「w1 의 것」으로 적고 있어, 물으면 제 세션을 남의 것으로 읽는다. 「어느 PC 인가」를
  묻는 층은 관제소의 처리기이고, 몸통은 그 아래를 `here` 로 부른다.
- **받은 값은 어디에도 안 남긴다.** 로그는 번호, 이름, 상태, 걸린 때뿐이고 까닭의 글에도 값을 안 싣는다. 몸통이 찍는 글은 버린다.

답의 상태와 코드. `code` 가 있으면 `reason` 도 있다.

    done                        했다. 답은 처리기의 결과 사전과 같다
    failed, `code` 없음         몸통이 「안 됐다」고 답했다(rc 2, 멈추지 않음). 답은 `done` 과 같은 꼴이다 → `call` 이 그대로 돌려준다
    refused + name·version·args·late·asked·closing·thread·book·busy·refused·registry·socket·link·digest·occupied
                                몸통이 일을 안 했다 → `Refused`. busy 는 이으려던 세션이 이미 도는 것이다
    failed + error              해 보았고 안 된 것을 안다(소켓에 못 붙었다, 프로세스가 안 떴다) → `Refused`
    failed + unsure             했을 수도 있다(시한이 지났다, 뜻밖의 예외) → `Unsure`

**다리의 몫**(`pclink`·`pcagent`). `run/ask/<PC>.sock` 의 이음 하나가 부탁 하나다. 말의 꼴은 `pcagent._Frames` 다.

1. 부르는 쪽의 말을 끝까지 받은 뒤에만 나른다. 반만 오고 끊긴 말은 버린다 — 부르는 쪽은 그것을 「안 했다」로 읽는다.
2. 이어지지 않았거나 이번 자식의 `up` 을 아직 못 들었으면 `{"errand":"end","id",…,"state":"refused","len"}` + `{"code":"away","reason"}` 로 답하고
   끊는다. `what` 에도 같다. 듣는 소켓이 아예 없어도 부르는 쪽은 같은 뜻으로 읽는다.
   `up` 의 `far` 는 창구(`farside`)를 못 놓은 까닭이다. 빈 글이면 놓았다 — 이 자식이 소켓을 쥐고 있고 서버는 따로 도는 프로세스다.
3. `do`·`what` 을 말과 바이트 그대로 자식의 표준 입력으로 보내고, 자식이 낸 `got`·`end`·`is` 를 번호로 찾아 그 번호를 기다리는 **모든** 이음에
   그대로 돌려준다. 기다리는 이음을 먼저 적고 나서 보낸다. 기다리는 이음이 없는 답은 버린다. `end` 나 `is` 를 주면 그 이음은 끝이다.
4. `do` 의 첫 바이트가 짝 쪽으로 나간 뒤에 다리나 자식이 끊기면(새 `up` 이 오는 것도 자식이 바뀐 것이다) 답 없이 이음을 닫거나 `failed` + `unsure` 로
   답한다. 나가기 전이면 2 의 `away` 다. 다시 보내지 않는다.
5. 부르는 쪽이 먼저 끊어도 이미 나간 `do` 는 거두지 않는다.
6. 자식을 걷을 때는 표준 입력만 닫고 `DRAIN_SEC` 넘게 기다린 뒤에 죽인다. 그동안 돌던 것이 장부에 답을 적는다. 새 자식은 그 전에 띄워도 된다 —
   장부는 둘이 함께 써도 한 번이다. 자식의 표준 오류는 로그로 받아도 된다(값이 없다).
7. 듣는 자리의 줄(`listen`)은 128 로 둔다 — 줄이 차면 부르는 쪽은 바로 `away` 로 읽는다. 말 하나는 `FRAME_MAX` 까지다. 자식이 내는 말은 `ANSWER_MAX` 를 안 넘는다.
"""
import argparse
import base64
import contextlib
import datetime
import fcntl
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import uuid
from typing import Callable, NamedTuple

import farside
import mirror
import pcagent
import wdhome
import work

VERSION = 1                     # 값의 꼴이 바뀌면 올린다
AT_ONCE = 8
DRAIN_SEC = 30                  # 표준 입력이 닫힌 뒤 돌던 것을 기다리는 시간
KEEP_SEC = 3 * 86400
SWEEP_SEC = 3600                # 이어진 지 이만큼 지나서부터 — 오래 끊겼던 PC 의 장부는 관제소가 먼저 물어야 한다
PIECE_MAX = 16 << 20            # `put` 한 조각
VALUE_MAX = PIECE_MAX * 4 // 3 + (1 << 20)      # 값의 JSON — 조각은 base64 로 실린다
FRAME_MAX = VALUE_MAX
ANSWER_MAX = 1 << 20
ASK_SEC = 10
TREES_MAX = 20                  # 머지 뒤 정리 한 부탁의 워크트리
TREES_SEC = 90                  # 그 부탁이 새 워크트리를 시작하는 시간 — 시한 안에 답해야 한 것까지는 남는다
RULES_MAX = 2000                # 한 발사의 허용 규칙 — 첨부마다 많아야 둘이다
LEDGER_MAX = 256 << 10          # 원장 파일 하나(`merge_worker.LEDGER_COPY_MAX_BYTES` 와 같다)
LEDGERS_MAX = ANSWER_MAX - (64 << 10)       # 한 답에 싣는 원장의 합

STATES = ("started", "done", "refused", "failed")
ASKED = "관제소가 먼저 물어 「안 했다」고 답한 번호다 — 하지 않는다"
LATE = "앞의 부탁이 밀려 시한이 지났다 — 하지 않았다"

_ID = re.compile(r"[0-9a-f]{32}")
_PC = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")            # `pcs.NAME_RE` 의 꼴
_CODE = re.compile(r"code-([0-9A-Za-z]+)")


class Refused(work.Refused):
    """안 했다는 것을 안다. `code` 는 까닭의 이름이다."""

    def __init__(self, code, reason):
        super().__init__(reason)
        self.code, self.reason = code, reason


class Unsure(subprocess.TimeoutExpired):
    """했는지 모른다 — `work.run` 이 `uncertain` 으로 적는다. 저절로 다시 하지 않는다."""

    def __init__(self, name, timeout, reason):
        super().__init__(f"부탁 {name}", timeout)
        self.reason = reason

    def __str__(self):
        return self.reason


class _Undone(Exception):
    """해 보았고 안 된 것을 안다(`failed` + `error`)."""


class Errand(NamedTuple):
    """`fn(값) -> ("done"|"failed", 답)`, `check(값) -> 값`(꼴이 아니거나 모르는 칸이 있으면 `Refused`), `timeout` 은 부르는 쪽이 기다리는 초다.
    작업자는 차례를 기다리다 이 시간을 넘긴 부탁을 버린다."""
    fn: Callable
    check: Callable
    timeout: float


# ── 장부 ────────────────────────────────────────────────────────────────────

class Book:
    """`run/errands/<번호>.json` — 부탁마다 하나이고 이름, 상태, 때, 답만 적는다. 여러 프로세스가 함께 써도 번호 하나는 한 번만 시작된다."""

    def __init__(self, root):
        self.root = root

    def _path(self, id):
        if not isinstance(id, str) or not _ID.fullmatch(id):
            raise ValueError("부탁의 번호가 아니다")
        return os.path.join(self.root, f"{id}.json")

    def _sync(self):
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _new(self, path, page):
        """`page` 를 새 파일에 적는다. 이미 있으면 거짓이고, 못 적으면 파일을 걷고 `OSError` 다."""
        os.makedirs(wdhome.own_in_test(self.root), mode=0o700, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
        except FileExistsError:
            return False
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(page, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            self._sync()
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(path)
            raise
        return True

    def begin(self, id, name):
        """이 번호를 시작한다 → 내가 시작했나. 거짓이면 이미 했거나 막힌 번호다. 디스크에 닿은 뒤에 돌아온다."""
        return self._new(self._path(id), {"name": name, "state": "started", "at": time.time()})

    def bar(self, id):
        """안 한 번호를 막는다 → 내가 막았나. 뒤에 온 `begin` 은 거짓이고 `look` 은 `none` 이다."""
        return self._new(self._path(id), {"name": "", "state": "none", "at": time.time()})

    def end(self, id, state, result):
        path = wdhome.own_in_test(self._path(id))
        with open(path, encoding="utf-8") as f:
            page = json.load(f)
        page.update(state=state, at=time.time(), result=result)
        tmp = f"{path}.{os.getpid()}.tmp"
        try:
            with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_CLOEXEC, 0o600), "w", encoding="utf-8") as f:
                json.dump(page, f, ensure_ascii=False, default=str)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        self._sync()

    def look(self, id):
        """`(상태, 답)`. 장부가 없거나 막아 둔 번호면 `none`, 있는데 못 읽으면 `started` 다 — 만들고 적기 전에 죽었을 수 있다."""
        try:
            with open(self._path(id), encoding="utf-8") as f:
                page = json.load(f)
        except FileNotFoundError:
            return "none", {}
        except (OSError, ValueError):
            page = None
        state = page.get("state") if isinstance(page, dict) else None
        if state == "none":
            return "none", {}
        if state not in STATES:
            return "started", {}
        result = page.get("result")
        return state, result if isinstance(result, dict) else {}

    def sweep(self, now):
        try:
            with os.scandir(wdhome.own_in_test(self.root)) as it:
                old = [e.path for e in it if now - e.stat(follow_symlinks=False).st_mtime > KEEP_SEC]
        except OSError:
            return
        for path in old:
            with contextlib.suppress(OSError):
                os.unlink(path)


# ── 값의 꼴 ─────────────────────────────────────────────────────────────────

def _text(v):
    return isinstance(v, str)


def _flag(v):
    return isinstance(v, bool)


def _number(lo, hi=1 << 53):
    return lambda v: isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _like(pattern):
    rx = re.compile(pattern)
    return lambda v: isinstance(v, str) and rx.fullmatch(v) is not None


def _maybe(ok):
    return lambda v: v is None or ok(v)


def _one_of(name):
    """`claude_run` 의 목록 하나 — 부를 때 읽는다."""
    def ok(v):
        import claude_run
        return isinstance(v, str) and v in getattr(claude_run, name)
    return ok


def _only(_opt=(), **cells):
    """칸마다의 판정으로 `check` 를 짓는다. 모르는 칸이 있거나, `_opt` 밖의 칸이 빠졌거나, 꼴이 틀리면 거절이다. 까닭에는 칸 이름만 싣는다."""
    def check(args):
        if not isinstance(args, dict):
            raise Refused("args", "값이 사전이 아니다")
        if any(k not in cells for k in args):
            raise Refused("args", "모르는 칸이 있다")
        for k, ok in cells.items():
            if k not in args and k in _opt:
                continue
            if k not in args or not ok(args[k]):
                raise Refused("args", f"「{k}」 칸이 없거나 꼴이 틀리다")
        return args
    return check


def _rows(_opt=(), **cells):
    """칸이 같은 사전의 목록 — 하나라도 꼴이 틀리면 거절이다. `_opt` 는 빠져도 되는 칸이다."""
    one = _only(_opt, **cells)
    return lambda v: isinstance(v, list) and 0 < len(v) <= TREES_MAX and all(one(x) is x for x in v)


def _by_op(**kinds):
    """`op` 마다 칸이 다른 부탁."""
    def check(args):
        op = args.get("op") if isinstance(args, dict) else None
        if not isinstance(op, str) or op not in kinds:
            raise Refused("args", "모르는 동작이다")
        return kinds[op](args)
    return check


_BG = _like(r"[0-9a-f]{8}")
_SID = _like(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_OP = _like(r"[a-z_]+")
_LEDGER_PATH = _like(r"\.superpowers/sdd/(?!\.\.?/)[^/\x00]+/progress\.md")


def _ledger_paths(v):
    return isinstance(v, list) and all(map(_LEDGER_PATH, v))


# 발사 argv 는 셸이 한 번 더 푼다(`claude_run._SHELL`) — 셸이 뜻을 두는 글자와 빈칸이 든 폴더와 이름은 안 받는다
_CWD = _like(r"~|~?(/[^/\s\x00-\x1f;&|<>$`\"'\\()*?\[\]{}!#~]+)+/?")
_SEQ = _like(r"[0-9A-Za-z][0-9A-Za-z_.:-]{0,127}")
_REPO = _like(farside._REPO.pattern)
_SHA = _like(r"[0-9a-f]{40}|[0-9a-f]{64}")
# https·ssh·scp 꼴과 절대경로. `ext::sh -c …` 처럼 git 이 명령으로 돌리는 주소와 `-` 로 시작하는 이름은 안 받는다
_ORIGIN = _like(r"|https://[^\s\x00-\x1f\x7f/-][^\s\x00-\x1f\x7f]*"
                r"|ssh://([A-Za-z0-9_][\w.-]*@)?[A-Za-z0-9\[][^\s\x00-\x1f\x7f]*"
                r"|([A-Za-z0-9_][\w.-]*@)?[A-Za-z0-9][A-Za-z0-9._-]*:(?!:|//)[^\s\x00-\x1f\x7f-][^\s\x00-\x1f\x7f]*"
                r"|/[^\s\x00-\x1f\x7f]+")
_KEY = _like(r"[0-9a-f]{32}")
_BRANCH = _like(r"(?!-)[^\s\x00-\x1f\x7f~^:?*\[\\]{1,255}")
_ACCT = _like(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_HASH = _like(r"[0-9a-f]{16}")
_ATTACHED = _like(r"[0-9]{1,18}/(small/)?[0-9]{1,18}")


def _kept_path(v):
    """이슈의 증거나 임시 자리 안의 파일인가 — `proof/<번호>…/…`·`scratch/i<번호>/…`, 거울의 갈래 그대로다. 뿌리는 이 PC 가 정한다(`_room`)."""
    try:
        kind, name, *rest = mirror._target(v)
        return bool(rest) and mirror._ISSUE_DIRS[kind].fullmatch(name) is not None
    except (ValueError, KeyError):
        return False


def _when(v):
    return type(v) in (int, float) and 0 <= v < 1 << 53


def _hashes(v):
    return isinstance(v, list) and len(v) <= 1000 and all(map(_HASH, v))


def _seq(v):
    return _number(0)(v) or _SEQ(v)


def _form(v):
    return isinstance(v, dict) and all(isinstance(k, str) and isinstance(x, list) and x and all(map(_text, x)) for k, x in v.items())


def _launch_check(args):
    _LAUNCH(args)
    if args["perm_mode"] and args["skip_perms"]:
        raise Refused("args", "perm_mode 와 skip_perms 는 함께 줄 수 없다")
    if "allow" in args and not args["once"]:
        raise Refused("args", "허용 규칙은 한 번짜리에만 싣는다")
    if "shut" in args and ("allow" not in args or args["skip_perms"] or args["perm_mode"]):
        raise Refused("args", "가두는 발사는 허용 규칙을 준 한 번짜리뿐이고 권한 모드를 따로 받지 않는다")
    return args


def _rules(v):
    """다른 PC 의 경로가 안 든 허용 규칙의 목록인가(`prompt_pieces.far_rules`)."""
    import prompt_pieces
    return isinstance(v, list) and len(v) <= RULES_MAX and prompt_pieces.far_rules(v)


def _dirs(v):
    """가둔 세션에 열 폴더의 목록인가(`prompt_pieces.far_dirs`)."""
    import prompt_pieces
    return isinstance(v, list) and len(v) <= 4 and prompt_pieces.far_dirs(v)


_LAUNCH = _only(("ctx_max", "allow", "shut"), prompt=_text, seq=_seq, cwd=_CWD, model=_maybe(_one_of("MODELS")), once=_flag, display=_text,
                effort=_maybe(_one_of("EFFORT_LEVELS")), skip_perms=_flag, perm_mode=_maybe(_one_of("PERM_MODES")),
                ctx_max=_number(1, 100), allow=_rules, shut=_dirs)


# ── 몸통 ────────────────────────────────────────────────────────────────────
# 자식만 부른다. 관제소 모듈은 함수 안에서 싣는다 — `dispatch` 가 이 모듈을 싣는다. 답의 칸은 `dispatch` 의 처리기가 내는 결과와 같다.

def _fill(text):
    """발사문과 대화 글의 기계 자리표시를 이 PC 의 값으로 채운다 — 관제소는 채우지 않은 글을 보낸다."""
    import prompt_pieces
    try:
        return prompt_pieces.fill_machine(text)
    except ValueError:
        raise Refused("refused", "채우지 않은 자리표시가 있다") from None


@contextlib.contextmanager
def _spawning():
    """프로세스를 못 띄운 것만 「안 됐다」로 가른다. `Popen` 이 못 띄우면 그 예외에 프로그램 이름이 있다 — 그 밖의 `OSError` 는 뜬 뒤의 것일 수 있다."""
    try:
        yield
    except OSError as e:
        if e.filename is None:
            raise
        raise _Undone(f"프로세스를 못 띄웠다 — {e.strerror}") from None


@contextlib.contextmanager
def _writing(what):
    """마지막 걸음이 이름 바꾸기 하나인 쓰기 — 던졌으면 안 된 것이다."""
    try:
        yield
    except OSError as e:
        raise _Undone(f"{what} — {e.strerror or type(e).__name__}") from None


def _launch(a):
    import driver
    import config
    import prompt_pieces
    kw = {**a, "prompt": _fill(a["prompt"]), **({"allow": prompt_pieces.fill_rules(a["allow"])} if a.get("allow") else {}),
          **({"shut": [_fill(d) for d in a["shut"]]} if a.get("shut") else {})}
    if os.path.expanduser(a["cwd"]) == config.NEUTRAL_DIR:
        with _writing("중립 작업 폴더를 못 만들었다"):
            os.makedirs(config.NEUTRAL_DIR, exist_ok=True)
    with _spawning():
        label, rc, out, id8 = driver.get(driver.CLAUDE).start(**kw)
    return "done" if rc == 0 else "failed", {"rc": rc, "out": out, "id8": id8, "via": label}


def _row(sid):
    """그 세션이 이 PC 에서 돌면 등록부의 행, 아니면 None. 못 읽는 등록부 파일이 산 프로세스의 것이면 그 세션일 수 있어 `RegistryError` 다."""
    import sessguard
    broken = []
    for r in sessguard._claude_rows(broken=broken):
        if sid == r["sid"] or sid[:8] == r["bg"]:
            return r
    _unread(broken)
    return None


def _unread(broken):
    """못 읽은 등록부 파일 가운데 산 프로세스의 것이 있으면 `RegistryError` — 그것이 어느 세션인지 몰라 「없다」고 말할 수 없다."""
    import sessguard
    for name in broken:
        pid = name.partition(".")[0]
        if not pid.isdecimal() or sessguard.proc_start(int(pid)) is not None:
            raise sessguard.RegistryError(f"{name} 이 깨졌다")


def _resume(a):
    """산 세션에 `--resume` 을 쓰면 아무도 기록하지 않는 사본이 뜬다(이슈 #746). 관제소는 거울로 봐서 방금 뜬 세션을 모를 수 있다."""
    import dispatch
    prompt = _fill(a["prompt"])
    if _row(a["session_id"]):
        raise Refused("busy", "그 세션은 이미 돌고 있어 또 띄우지 않았다")
    with _spawning():
        ok, out, woke, stray = dispatch._resume_now(a["session_id"], prompt, a["cwd"], here=True)
    return "done" if ok else "failed", {"ok": ok, "out": out, "id8": woke, "stray": stray}


def _stop(a):
    import dispatch
    with _spawning():
        stopped, out = dispatch._stop_now(a["bg_id"], here=True)
    return "done" if stopped else "failed", {"stopped": stopped, "out": out}


def _chat(a):
    import peersock
    import sessguard
    text = _fill(a["text"])
    if not a["sock"] or a["sock"] not in {r["sock"] for r in sessguard._claude_rows()}:
        raise Refused("socket", "이 PC 의 산 세션 가운데 그 소켓을 듣는 것이 없다")
    peersock.post(a["sock"], text, timeout=a.get("timeout", peersock.TIMEOUT_S))
    return "done", {}


def _code_mail(a):
    import codeinbox
    with _writing("우편을 못 넣었다"):
        return "done", {"mid": codeinbox.post(a["sid"], a["full"], a["short"], a["meta"])}


TURN_SEC = 1                # 쉰다는 세션이 방금 받은 글로 일을 시작하기를 기다리는 상한. 등록부는 턴의 첫 줄보다 0.02~0.23초 늦다(`sentact.FRESH_S`)


def _resting(sid):
    """그 세션을 멈출 일이 없는 까닭(`sessionctl.idle_why`), 일하는 중이면 None. 쉰다고 하면 `TURN_SEC` 까지 다시 본다 — 글을 보내자마자 누른 멈춤이다."""
    import sessguard
    import sessionctl
    until = time.monotonic() + TURN_SEC
    while True:
        left = until - time.monotonic()
        try:
            late = sessionctl.idle_why(_row(sid))
            if not late or late["late"] != "idle" or left <= 0:
                return late
        except sessguard.RegistryError:         # 상태를 바꿔 쓰는 중일 수 있다
            if left <= 0:
                raise
        time.sleep(0.05)


def _mark(a):
    """멈춤 표식. `put` 은 이미 선 표식이 있으면 그대로 두고, `id` 는 지금 선 표식의 요청 번호다. 세션이 이 PC 에서
    일하는 중이 아니면 안 놓고 까닭을 `late` 에 싣는다(`_resting`). `drop` 의 `only` 는 그 번호일 때만 지운다."""
    import sessionctl
    import transcript
    sid = a["sid"]
    now = sessionctl.marker(sid, here=True)
    if a["op"] == "drop":
        ok = now is not None and a.get("only", now["id"]) == now["id"]
        with _writing("표식을 못 지웠다"):
            return "done", {"ok": ok and sessionctl.drop_marker(sid), "id": now and now["id"]}
    if now is not None:
        return "done", {"ok": True, "id": now["id"]}
    if late := _resting(sid):
        return "done", {"ok": False, "id": None, **late}
    try:                        # 셋째 칸은 이 PC 의 기록에서 잰다 — 거울은 늦어, 작게 재면 훅이 멈추기 앞의 글을 보고 멈춤을 푼다
        offset = os.path.getsize(transcript.path_here(sid) or "")
    except OSError:
        offset = 0
    with _writing("표식을 못 놓았다"):
        sessionctl.put_marker(sid, a["rid"], a["turn"], offset)
    return "done", {"ok": True, "id": a["rid"]}


def _job(a):
    import claude_run
    rest = [a[k] for k in ("issue_no", "model", "effort") if k in a]
    ok = getattr(claude_run, a["op"])(a["bg_id"], *rest, here=True)
    return "done" if ok else "failed", {"ok": ok}


def _kill(a):
    import forcerelay
    import sessguard
    gone = forcerelay.terminate(a["pid"], a["start"], kill=forcerelay._kill, read_start=sessguard.proc_start, sleep=time.sleep,
                                clock=time.monotonic)
    return "done" if gone else "failed", {"gone": gone}


SAYS = 4                    # 함께 도는 짧은 호출. 몇 분을 쥐므로 `AT_ONCE` 를 다 채우면 띄우기와 보내기가 밀린다
SAY_WAIT = 20               # 짧은 호출이 차례를 기다리는 상한 — 부르는 쪽은 시한에 이것과 답이 오가는 때를 얹어 기다린다(`say`)
SAY_SEC = 600
_SAYING = threading.BoundedSemaphore(SAYS)


def _say_check(args):
    import claude_run
    a = _only(what=_like("summary|triage|names"), model=_one_of("SHORT_MODELS"), effort=_text, prompt=_text, limit=_number(1, SAY_SEC))(args)
    try:
        claude_run.effort_args(a["effort"])
    except ValueError:
        raise Refused("args", "「effort」 칸이 없거나 꼴이 틀리다") from None
    return a


def _say(a):
    """글을 넣고 글을 받는 짧은 호출(`claude -p`). 인자와 지시문은 `what` 이 고른 이 PC 의 모듈이 짓는다. 시한을 넘긴 것은 `rc` 가 None 이다."""
    import issue_summary
    import issue_triage
    import issuemap_names
    build = {"summary": issue_summary.build_argv, "triage": issue_triage.build_argv, "names": issuemap_names.build_argv}[a["what"]]
    if not _SAYING.acquire(blocking=False):
        raise Refused("busy", "그 PC 에서 짧은 호출이 이미 여럿 돈다")
    try:
        argv = build(a["model"], a["effort"])
        with _spawning():
            rc, out, err = issue_summary._run(argv, a["prompt"], a["limit"])
    except subprocess.TimeoutExpired as e:
        rc, out, err = None, "", e.stderr.decode("utf-8", "replace") if isinstance(e.stderr, bytes) else e.stderr or ""
    finally:
        _SAYING.release()
    return "done", {"rc": rc, "out": out, "err": err[-4000:]}


def say(pcs, what, model, effort, prompt, limit, why=""):
    """짧은 호출 하나를 `pcs` 의 차례로 맡긴다 → `(rc, 출력, 표준 오류)`(`rc` 가 None 이면 시한 초과). 안 했다는 것을 아는 PC 만 넘긴다. 됐는지 모르거나 어느 PC 도 안
    했으면 `rc` 255(ssh 가 못 이은 것과 같다)와 까닭이다. 까닭은
    `claude` 가 제 실패를 말하는 자리(`result`)에 싣는다 — 읽는 쪽이 첫 줄에 보인다."""
    why = why or "세션을 받는 PC 가 없다"
    for pc in pcs:
        try:
            got = call(pc, "say", {"what": what, "model": model, "effort": effort, "prompt": prompt, "limit": limit}, timeout=limit + SAY_WAIT + ASK_SEC)
            return got["rc"], got["out"], got["err"]
        except Refused as e:
            why = str(e)
        except Unsure as e:
            why = str(e)
            break
    return 255, json.dumps({"result": why}, ensure_ascii=False), ""


def _digest(fd):
    os.lseek(fd, 0, os.SEEK_SET)
    h = hashlib.sha256()
    while data := os.read(fd, 1 << 20):
        h.update(data)
    return h.hexdigest()


def _into(dirs, path):
    """`dirs` 의 첨부 폴더에서 `path` 의 폴더를 한 칸씩 만들며 연다 → 파일 이름. 링크면 거절이다. 연 폴더는 `dirs` 에 쌓여 부르는 쪽이 닫는다."""
    *folders, name = path.split("/")
    try:
        for f in folders:
            with contextlib.suppress(FileExistsError):
                os.mkdir(f, 0o700, dir_fd=dirs[-1])
            if stat.S_ISLNK(os.stat(f, dir_fd=dirs[-1], follow_symlinks=False).st_mode):
                raise Refused("link", "첨부의 자리에 링크가 있다")
            dirs.append(os.open(f, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dirs[-1]))
        return name
    except NotADirectoryError:
        raise Refused("link", "첨부의 자리가 폴더가 아니다") from None


def _room(path):
    """`put` 의 자리 → `(뿌리, 그 아래의 자리, 파일 하나의 한도, 이슈의 폴더인가)`."""
    import issue_file
    kind, _, rel = path.partition("/")
    if kind not in mirror._ISSUE_DIRS:
        return issue_file.FILES_DIR, path, issue_file.MAX_FILE_BYTES, False
    import consolecopy
    import showreg
    return showreg.PROOF_ROOT if kind == "proof" else consolecopy.scratch_root(), rel, consolecopy.FILE_MAX, True


def _plain(name, at):
    """그 자리의 보통 파일의 크기, 없으면 None. 링크거나 딴것이면 거절이다."""
    try:
        st = os.stat(name, dir_fd=at, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode):
        raise Refused("link", "첨부의 자리에 보통 파일이 아닌 것이 있다")
    return st.st_size


def _put(a):
    """첨부 한 조각 → `{"done": 다 놓였나, "at": 받아 둔 바이트}`, 다 놓였으면 `file`(이 PC 의 경로)도. `data` 를 비워 보내면 묻기만 한다. `off` 가
    받아 둔 끝과 다르면 안 적고 그 끝을 답한다. 같은 크기와 지문의 파일이 이미 있으면 바로 `done` 이다. 다 오면 지문을 보고 이름을 바꾼다.
    받는 조각은 잠그고 쓴다 — 청소(`_sweep_parts`)가 쓰는 중인 것을 안 지운다.

    옮긴 이슈의 증거와 임시 자리(`_kept_path`)도 받는다. 거기 다른 파일이 이미 있으면 덮지 않고 `occupied` 로 거절하고, 받는 조각은 뿌리 바로 아래에
    둔다 — 이슈의 폴더는 커서 청소가 훑지 않는다."""
    root, rel, most, keep = _room(a["path"])
    try:
        data = base64.b64decode(a["data"], validate=True)
    except ValueError:
        raise Refused("args", "「data」 칸이 base64 가 아니다") from None
    size, sha = a["size"], a["sha256"]
    if len(data) > PIECE_MAX or a["off"] + len(data) > size or size > most:
        raise Refused("args", "조각이나 파일이 너무 크다")
    with _writing("첨부를 못 놓았다"):
        os.makedirs(root, mode=0o700, exist_ok=True)
        dirs = [os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)]
        done = {"done": True, "at": size, "file": os.path.abspath(os.path.join(root, rel))}
        fd = -1
        try:
            name = _into(dirs, rel)
            at = dirs[-1]
            there = _plain(name, at)
            if there == size:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=at)
                if _digest(fd) == sha:
                    return "done", done
                os.close(fd)
                fd = -1
            if keep and there is not None:
                raise Refused("occupied", "그 자리에 다른 파일이 이미 있다")
            part, to = f".{name}.{sha[:16]}.part", at
            if keep:
                part, at = f".wd-put.{hashlib.sha256(a['path'].encode()).hexdigest()[:16]}.{sha[:16]}.part", dirs[0]
            have = _plain(part, at) or 0
            if not data and have < size:
                return "done", {"done": False, "at": have}
            fd = os.open(part, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=at)
            fcntl.flock(fd, fcntl.LOCK_EX)
            held = os.fstat(fd)
            # 잠금을 기다리는 사이 청소가 지웠거나 다른 자식이 다 받아 이름을 바꿨으면 이 파일은 조각이 아니다 — 안 쓰고 처음부터 묻게 한다
            if _plain(part, at) is None or os.stat(part, dir_fd=at, follow_symlinks=False).st_ino != held.st_ino:
                return "done", {"done": False, "at": 0}
            have = held.st_size
            if data and a["off"] in (0, have):
                if a["off"] == 0:
                    os.ftruncate(fd, 0)
                os.lseek(fd, a["off"], os.SEEK_SET)
                view = memoryview(data)
                while view:
                    view = view[os.write(fd, view):]
                have = a["off"] + len(data)
            if have < size:
                return "done", {"done": False, "at": have}
            if have > size or _digest(fd) != sha:
                os.unlink(part, dir_fd=at)
                raise Refused("digest", "받은 첨부의 지문이 다르다")
            os.fsync(fd)
            if keep:
                try:
                    os.link(part, name, src_dir_fd=at, dst_dir_fd=to, follow_symlinks=False)
                except FileExistsError:
                    raise Refused("occupied", "그 자리에 다른 파일이 이미 있다") from None
                with contextlib.suppress(OSError):      # 이미 놓였다 — 남은 조각은 청소가 지운다
                    os.unlink(part, dir_fd=at)
            else:
                os.replace(part, name, src_dir_fd=at, dst_dir_fd=to)
            try:
                os.fsync(to)
            except OSError as e:        # 파일은 놓였다 — 「안 됐다」(`_writing`)로 접히면 안 된다
                raise RuntimeError("놓은 뒤의 폴더 fsync 가 졌다") from e
            return "done", done
        finally:
            for x in (fd, *dirs):
                if x >= 0:
                    os.close(x)


@contextlib.contextmanager
def _looking():
    """저장소를 보다가 진 것 — 바꾸기 전에 멈춘 것이라 거절이다."""
    try:
        yield
    except farside.Trouble as e:
        raise Refused("refused", e.why) from None


def _base(a):
    """받아 둔 커밋으로 이 PC 의 기준 브랜치를 따라가게 한다. 못 따라간 것도 `done` 이고 `why` 가 그 까닭이다 — 띄우기는 그대로 간다.
    `back` 은 집이던 이 PC 의 끝이다. 여기가 이제 집이 아니고 머지도 안 돌 때, 끝이 바로 그것이면 되감는다."""
    import gather
    with _looking():
        top, repo = farside.repo_path(a["repo"]), gather.rows()[a["repo"]]
        if not a.get("back"):
            return "done", {"why": gather.follow_base(top, repo.base or "main", a["sha"])}
        import merge_worker
        import owner
        import pccode
        if repo.home == owner.pc_name():
            return "done", {"why": "이 PC 가 아직 저를 집으로 안다"}
        if (lock := merge_worker.acquire_lock(a["repo"])) is None:
            return "done", {"why": "이 PC 에서 옛 머지가 아직 돈다"}
        with lock, pccode.no_deploy(make=False) as free:
            return "done", {"why": gather.follow_base(top, repo.base or "main", a["sha"], a["back"]) if free else "이 PC 에서 배포가 돈다"}


def _sync(a):
    """모든 PC 가 함께 쓰는 저장소를 받아 둔 커밋과 합친다(`gather.join`). 명령은 이 PC 의 선언에서 읽는다 — 부탁에는 안 실린다. 못 합친 것도
    `done` 이고 `why` 가 그 까닭이다."""
    import gather
    with _looking():
        farside.repo_path(a["repo"])
        return "done", {"why": gather.join(a["repo"], a["sha"])}


def _repo_new(a):
    """등록 저장소의 자리에 빈 저장소를 놓는다. 커밋은 관제소가 창구로 보내고 `base` 가 편다. 이미 저장소면 그대로 둔다(`made` 가 거짓)."""
    import gather
    with _looking():
        repo = gather.rows().get(a["repo"])
    if not repo or not repo.enabled or not os.path.isabs(repo.path):
        raise Refused("refused", "이 PC 의 작은 사본에 등록 안 된 저장소다")
    top = os.path.normpath(repo.path)
    if any(os.path.lexists(os.path.join(top, x)) for x in (".git", "HEAD")):
        return "done", {"path": top, "made": False}
    # 곁에서 다 짓고 이름만 바꾼다 — 도중에 죽어도 원격 없는 저장소가 「이미 있다」로 읽히지 않는다
    new = f"{top}.new-{uuid.uuid4().hex[:8]}"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        with _writing("저장소의 자리를 못 만들었다"):
            if os.path.lexists(top) and (os.path.islink(top) or not os.path.isdir(top) or os.listdir(top)):
                raise Refused("refused", f"그 PC 의 {top} 에 저장소가 아닌 것이 있다 — 비우거나 옮긴 뒤 다시 한다")
            os.makedirs(new)
            for args in (("init", "-q", "-b", repo.base or "main"), *([("remote", "add", "origin", a["origin"])] if a["origin"] else [])):
                p = subprocess.run(["git", *args], cwd=new, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                                   timeout=20)
                if p.returncode:
                    raise _Undone(f"git {args[0]} 가 졌다({p.returncode})")
            os.rename(new, top)
    except subprocess.TimeoutExpired:
        raise _Undone("git 이 20초 안에 안 끝났다") from None
    finally:
        shutil.rmtree(new, ignore_errors=True)
    return "done", {"path": top, "made": True}


def _wt_make(a):
    """옮겨 온 이슈의 워크트리를 짓는다(`pcmove.lay`). 커밋은 관제소가 창구로 먼저 보내 두었다. 자리에 다른 것이 있으면 `occupied` 로 거절한다."""
    import pcmove
    try:
        return "done", pcmove.lay(**a)
    except farside.Failed as e:
        if e.code not in ("occupied", "refused", "busy"):
            raise _Undone(e.why) from None          # 곁에서 짓다 져 제자리에는 아무것도 없다
        raise Refused(e.code, e.why) from None
    except farside.Trouble as e:
        raise Refused("refused", e.why) from None


def _show_add(a):
    """보여 줄 것을 이 PC 에서 재어 열쇠를 적거나(`add`) 거둔다(`drop`)."""
    import showhost
    import showreg
    if a["op"] == "drop":
        return "done", {"gone": showhost.drop(a["key"])}
    try:
        return "done", showhost.add(a["key"], a["target"], a["old"], a["workdir"])
    except showreg.Refused as e:
        raise Refused("refused", str(e)) from None


def _each(trees, one):
    """워크트리마다 `one` — 하나가 져도 나머지는 간다. 시간을 다 쓰면 남은 것은 손대지 않고 그렇다고 답한다."""
    out, end = [], time.monotonic() + TREES_SEC
    for t in trees:
        if time.monotonic() >= end:
            out.append({"why": "앞의 워크트리에 시간을 다 써서 못 봤다"})
            continue
        try:
            out.append(one(t))
        except farside.Trouble as e:
            out.append({"why": e.why})
        except Exception as e:  # noqa: BLE001 — 모르면 남긴다
            out.append({"why": f"하다가 멈췄다({_where(e)})"})
    return "done", {"trees": out}


def _tree_of(t):
    """머지한 브랜치가 펴진 워크트리 → (저장소, 자리). 없으면 `Gone`, 지울 수 없는 자리면 `Failed`."""
    import codeopen
    top = farside.repo_path(t["repo"])
    have = codeopen._porcelain(top)
    if not have:                    # 저장소가 있으면 본체 한 줄은 늘 있다
        raise farside.Failed("워크트리 목록을 못 읽었다")
    at = [path for path, branch in have if branch == t["branch"]]
    if len(at) > 1:
        raise farside.Failed(f"그 브랜치가 워크트리 {len(at)}곳에 펴져 있다")
    if not at or not os.path.isdir(at[0]):
        raise farside.Gone("그 브랜치의 워크트리가 없다")
    if at[0] == have[0][0]:
        raise farside.Failed("그 브랜치가 본체에 펴져 있다")
    return top, at[0]


def _ledgers(at, room):
    """작업 원장 → `([[경로, 글], …], [못 실은 경로, …])`. `room` 은 이 답에 남은 바이트 하나짜리 목록이고, 못 실은 것은 크거나 못 읽은 것이다."""
    import wtread
    got, left = [], []
    for path in sorted(glob.glob(os.path.join(glob.escape(at), *wtread.SDD_GLOB))):
        rel = os.path.relpath(path, at)
        try:
            data, st = wtread.read_in(at, rel, 0, LEDGER_MAX + 1)
            text = data.decode("utf-8", "replace") if stat.S_ISREG(st.st_mode) and len(data) <= LEDGER_MAX else None
        except (OSError, farside.Trouble):
            text = None
        size = 0 if text is None else len(_json([rel, text]))
        if text is None or size > room[0]:
            left.append(rel)
        else:
            room[0] -= size
            got.append([rel, text])
    return got, left


def _runs_in(at):
    """이 PC 의 산 세션 가운데 `at` 밑에서 도는 것의 번호 — 등록부를 못 읽으면 `sessguard.RegistryError` 다."""
    import sessguard
    real, broken = os.path.realpath(at) + "/", []
    rows = sessguard._claude_rows(broken=broken)
    here = [r["bg"] or r["sid"][:8] for r in rows if r["cwd"] and f"{os.path.realpath(r['cwd'])}/".startswith(real)]
    _unread(broken)
    return here


def _wt_keep(a):
    """머지 뒤 정리의 첫 걸음 — 원장을 읽고 백업한다. 지우는 것은 없다(오래된 백업만 걷는다). 답은 워크트리마다 `{path, head, backup, dirty, ledgers,
    left}`, 없으면 `{"gone"}`, 못 했으면 `{"why"}` 다. 못 실은 원장은 백업에 함께 담는다."""
    import sessguard
    import worktree_archive as wa
    wa.prune()
    room = [LEDGERS_MAX]

    def one(t):
        try:
            top, at = _tree_of(t)
        except farside.Gone as e:
            return {"gone": e.why}
        rc, head, _err = wa._git(at, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
        if rc or not head:
            raise farside.Failed("워크트리의 HEAD 를 못 읽었다")
        ledgers, left = _ledgers(at, room)
        dirty = wa.dirty_reason(at) or ""
        can = [x for x in left if os.path.isfile(os.path.join(at, x)) and not os.path.islink(os.path.join(at, x))]
        # 앞서 뜬 것은 못 실은 원장이 그대로 들었을 때만 다시 쓴다. 손댄 것이 있으면 깨끗할 때 뜬 것은 안 쓴다
        out = wa.find_archive(t["branch"], head, lambda p: (not dirty or wa.holds_work(p)) and wa.holds_files(p, at, can))
        if not out:
            # 못 지울 것이 뻔하면(관제소가 `held` 라 했거나 거기서 세션이 돈다) 못 실은 원장이 바뀌었다고 새로 뜨지 않는다 — 훑을 때마다 백업이 는다.
            # 앞의 것을 말해도 둘째 걸음이 원장을 다시 대 보고 안 지운다
            out = can and wa.find_archive(t["branch"], head)
            if out and not t.get("held"):
                try:
                    out = out if _runs_in(at) else None
                except sessguard.RegistryError:
                    pass                        # 모르면 지우지도 못한다
        out = out or wa.archive(top, at, t["branch"], head, t["base"], t["merged"] if head == t["tip"] else "", t["issue"] or None,
                                ignored=can)
        return {"path": at, "head": head, "backup": out, "at": wa.archived_at(out), "dirty": dirty, "ledgers": ledgers, "left": left}
    return _each(a["trees"], one)


def _wt_drop(a):
    """둘째 걸음 — 첫 걸음이 본 것 그대로일 때만 지우고 남은 프로세스를 거둔다. 자리, HEAD, 백업, dev 슬롯, 손댄 것, 거기서 도는 세션 가운데 하나라도 어긋나거나
    못 읽으면 남긴다. `work` 면 손댄 것이 있어도 백업이 그것을 모두 그대로 들었으면 지운다(착지 바로 뒤, 관제소의 워크트리와 같다). 답은 워크트리마다 `{"removed", "procs"}`·`{"gone"}`·`{"why"}` 다."""
    import sessguard
    import worktree_archive as wa
    import worktree_procs

    def one(t):
        try:
            top, at = _tree_of(t)
        except farside.Gone as e:
            return {"gone": e.why}
        if at != t["path"]:
            return {"why": f"워크트리의 자리가 {at} 로 바뀌었다"}
        backup = wa.find_archive(t["branch"], t["sha"], lambda p: wa.holds_files(p, at, t["left"]))
        if not backup:
            return {"why": f'원장 {", ".join(t["left"])[:200]} 이 백업에 그대로 들어 있지 않다(못 읽거나 그 뒤에 바뀌었다)'
                           if wa.find_archive(t["branch"], t["sha"]) else "백업이 없다"}
        why = wa.safe_to_remove(top, at, t["branch"], "", slots=t["slots"], tip=t["sha"])
        if why:
            return {"why": why}
        why = wa.dirty_reason(at)
        if why and not (t["work"] and wa.holds_now(backup, at)):
            return {"why": why}
        try:
            here = _runs_in(at)
        except sessguard.RegistryError as e:
            return {"why": f"세션 등록부를 못 읽었다({str(e)[:100]})"}
        if here:
            return {"why": f"산 세션 {', '.join(here)} 이 거기서 돈다"}
        rc, _o, err = wa._git(top, "worktree", "remove", "--force", at)
        if rc:
            return {"why": f"제거 실패 — {err[:150]}"}
        try:
            line = worktree_procs.summary_line(worktree_procs.sweep(under=at))
        except Exception as e:  # noqa: BLE001 — 지운 것은 이미 지웠다
            line = f"남은 프로세스를 못 거뒀다({_where(e)})"
        return {"removed": True, "procs": line}
    return _each(a["trees"], one)


def _at_home(a, do):
    """이 PC 가 집인 저장소에서 머지 쪽 일 하나 — 집이 아니거나 저장소가 없으면 거절이다."""
    import mergehome
    with _looking():
        return getattr(mergehome, do)(a["repo"])


def _merge_spawn(a):
    """그 저장소의 머지 워커를 띄운다. 이미 돌면 새것이 곧 나간다."""
    if not _at_home(a, "do_spawn"):
        raise _Undone("머지 워커가 안 떴다")
    return "done", {}


def _repo_job(a):
    """이 PC 가 집인 저장소의 선언 작업 하나를 떨어진 유닛으로 띄운다. 명령은 부탁에 안 실린다 — 뜬 것이 선언에서 읽는다."""
    import batch
    import mergehome
    with _looking():
        mergehome._mine(a["repo"])
    if not batch._spawn_repo_job({"id": a["job"], "key": a["key"]}, a.get("slot", ""), a.get("sched"), a.get("tip", ""), prev=a.get("prev"),
                                 timeout=a["timeout"], seat=a.get("seat", ""), step=a.get("step", ""), far=a.get("far", "")):
        raise _Undone("저장소 작업이 안 떴다")
    return "done", {}


def _git_push(a):
    return "done", _at_home(a, "do_push")


def _git_fetch(a):
    return "done", _at_home(a, "do_fetch")


def _remote_view(a):
    """원격 보기 워크트리의 걸음 하나 — 이 PC 가 그 저장소의 집일 때만이다."""
    import remoteview
    with _looking():
        return "done", remoteview.do(a)


COPY_OFF_MARK = "관제소의 사본\n"      # 이 글인 원격 끄기 표지만 지운다 — 사람이 그 PC 에 만든 것은 남는다
COPY_BRAKE_MAX = 4096


def _brake(v):
    """빈 글(관제소에 없다)이거나 JSON 사전의 글."""
    if not isinstance(v, str) or len(v) > COPY_BRAKE_MAX:
        return False
    try:
        return not v or isinstance(json.loads(v), dict)
    except ValueError:
        return False


def _copies(a):
    """다리가 놓는 작은 사본 둘 — subagent 브레이크의 값(훅이 읽는다)과 원격 끄기 표지(`pc-run` 과 머지 워커가 본다).
    자리는 여기서 정한다. 받는 것은 글 하나와 있나 없나뿐이다."""
    import config
    brake = wdhome.path("subagent-brake.json")
    if a["brake"]:
        tmp = f"{brake}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(a["brake"])
        os.replace(tmp, brake)
    else:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(brake)
    if a["pcrun_off"]:
        tmp = f"{config.PCRUN_OFF}.{os.getpid()}.tmp"           # 다 적은 뒤에 이름을 건다 — 빈 표지는 사람 것으로 읽혀 안 지워진다
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(COPY_OFF_MARK)
        with contextlib.suppress(FileExistsError):
            os.link(tmp, config.PCRUN_OFF)
        os.unlink(tmp)
    else:
        with contextlib.suppress(FileNotFoundError):
            with open(config.PCRUN_OFF, "rb") as f:
                ours = f.read(64) == COPY_OFF_MARK.encode()
            if ours:
                os.unlink(config.PCRUN_OFF)
    return "done", {}


def _bgs(v):
    import issuelow
    return isinstance(v, list) and len(v) <= issuelow.SIDS_MAX and all(_BG(x) for x in v)


def _issue_low(a):
    """이슈 하나의 이 PC 프로세스를 낮추거나 되돌린다 — `sids` 는 그 이슈의 세션들이다. 되풀이해도 같다."""
    import issuelow
    got = issuelow.far_do(a["op"], a["n"], a["sids"])
    return "done" if got["ok"] else "failed", got


def _job_run(a):
    """작업자마다 도는 배치의 몸통 하나를 떨어진 유닛으로 띄운다 — 끝을 안 기다린다. 도는 것은 이 PC 에 등록된 잡뿐이다."""
    import farjobs
    try:
        farjobs.start(a["job"], a["id"], a["carry"])
    except farjobs.No as e:
        if e.code == "error":
            raise _Undone(str(e)) from None
        raise Refused(e.code, str(e)) from None
    return "done", {}


def _job_ids(v):
    import farjobs
    return isinstance(v, list) and 0 < len(v) <= farjobs.IDS_MAX and all(isinstance(x, str) and _ID.fullmatch(x) for x in v)


def _job_result(a):
    import farjobs
    return "done", {"results": farjobs.results(a["ids"])}


def _clean_op(**more):
    """`retention_clean` 의 칸. 경로나 이름은 안 받는다 — 지울 것은 이 PC 가 쓴 목록에만 있다."""
    import retention_clean as rc
    return _only(op=_OP, key=_like(rc.retention.KEY_RE.pattern), known=lambda v: isinstance(v, dict), given=lambda v: isinstance(v, dict), **more)


def _clean_check(args):
    import retention_clean as rc

    def skips(v):
        return isinstance(v, list) and len(set(map(str, v))) == len(v) and all(_number(0, rc.CLEAN_LIST_MAX - 1)(x) for x in v)
    return _by_op(plan=_clean_op(next_at=lambda v: type(v) in (int, float) and 0 <= v < 1 << 53),
                  apply=_clean_op(list=_like(rc.LIST_ID_RE.pattern), skip=skips))(args)


def _clean(a):
    """이 PC 의 보관 자리 하나를 재거나, 재어 둔 목록으로 지운다 — 떨어진 유닛을 띄우고 바로 돌아온다. 끝은 창구(`retention_clean`)로 읽는다."""
    import retention_far
    try:
        return "done", retention_far.do(a)
    except retention_far.No as e:
        raise Refused("refused", str(e)) from None


def _plugin_do(name):
    """플러그인이 돌리는 부탁 — 몸통은 `reg.far_do(<이름>, …)` 가 넣은 함수이고 값의 뜻도 거기서 본다. 이 파일은 어느 플러그인인지 모른다."""
    def run(a):
        import plugin_registry
        do, why = plugin_registry.far_do(name)
        if do is None:
            raise Refused("refused", f"그 PC 에서 이 일을 하는 플러그인을 못 실었다({why})" if why else "그 PC 에서 이 일을 하는 플러그인이 꺼져 있다")
        return "done", do(a)
    return run


TABLE = {
    "launch": Errand(_launch, _launch_check, 30),
    "resume": Errand(_resume, _only(session_id=_SID, prompt=_text, cwd=_like(r"/[A-Za-z0-9._@+/-]+")), 30),
    "say": Errand(_say, _say_check, SAY_WAIT),
    "stop": Errand(_stop, _only(bg_id=_BG), 20),
    "chat": Errand(_chat, _only(("timeout",), sock=_text, text=_text,
                                timeout=lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v <= 8), 10),
    "code_mail": Errand(_code_mail, _only(sid=_SID, full=_text, short=_text, meta=lambda v: isinstance(v, dict)), 10),
    "mark": Errand(_mark, _by_op(put=_only(op=_OP, sid=_SID, rid=_number(0), turn=_like(r"[0-9A-Za-z_-]{0,128}")),
                                 drop=_only(("only",), op=_OP, sid=_SID, only=_maybe(_number(0)))), 10),
    "job": Errand(_job, _by_op(unarchive=_only(op=_OP, bg_id=_BG),
                               rename_session=_only(op=_OP, bg_id=_BG, issue_no=_number(1)),
                               set_respawn_opts=_only(op=_OP, bg_id=_BG, model=_maybe(_one_of("MODELS")),
                                                      effort=_maybe(_one_of("EFFORT_LEVELS")))), 10),
    "kill": Errand(_kill, _only(pid=_number(2, 1 << 22), start=_like(r"[0-9]{1,20}")), 15),
    "put": Errand(_put, _only(path=lambda v: _ATTACHED(v) or _kept_path(v), off=_number(0), size=_number(0), sha256=_like(r"[0-9a-f]{64}"), data=_text), 60),
    "base": Errand(_base, _only(("back",), repo=_REPO, sha=_SHA, back=_SHA), 60),
    "sync": Errand(_sync, _only(repo=_REPO, sha=_SHA), 20),
    "repo_new": Errand(_repo_new, _only(repo=_REPO, origin=_ORIGIN), 60),
    "show_add": Errand(_show_add, _by_op(add=_only(op=_OP, key=_KEY, target=_text, old=_like(r"|[0-9a-f]{32}"), workdir=_text),
                                         drop=_only(op=_OP, key=_KEY)), 15),
    "wt_make": Errand(_wt_make, _only(repo=_REPO, branch=lambda v: v == "" or _BRANCH(v), path=_like(r"(?!/)[^\x00-\x1f\x7f]+"), head=_SHA,
                                      wip=lambda v: v == "" or _SHA(v)), 120),
    "wt_keep": Errand(_wt_keep, _only(trees=_rows(("held",), held=_flag, repo=_REPO, branch=_BRANCH, base=_BRANCH, merged=_like(r"|[0-9a-f]{7,64}"),
                                                  tip=_like(r"|[0-9a-f]{40}|[0-9a-f]{64}"), issue=_number(0))), 120),
    "wt_drop": Errand(_wt_drop, _only(trees=_rows(repo=_REPO, branch=_BRANCH, path=_like(r"/[^\x00-\x1f\x7f]+"), sha=_SHA, slots=_flag, work=_flag, left=_ledger_paths)), 120),
    "merge_spawn": Errand(_merge_spawn, _only(repo=_REPO), 15),
    "repo_job": Errand(_repo_job, _only(("slot", "sched", "tip", "prev", "seat", "step", "far"), repo=_REPO, job=_number(1), key=_text, timeout=_number(1),
                                        slot=_text, sched=_number(1), tip=_text, prev=_text, seat=_like(r"[0-9]+:[a-z0-9-]*"), step=_like(r"[a-z-]*"),
                                        far=_like(_ID.pattern)), 15),
    "git_push": Errand(_git_push, _only(repo=_REPO), 200),
    "git_fetch": Errand(_git_fetch, _only(repo=_REPO), 200),
    "remote_view": Errand(_remote_view, _only(("sha", "branch", "n", "base", "here"), repo=_REPO, act=_like(r"[a-z]+"), sha=_SHA, branch=_text, n=_number(1),
                                              base=_flag, here=_flag), 120),
    "issue_low": Errand(_issue_low, _only(op=_like("lower|restore"), n=_number(1), sids=_bgs), 20),
    "copies": Errand(_copies, _only(brake=_brake, pcrun_off=_flag), 10),
    "job_run": Errand(_job_run, _only(job=_like(r"[a-z][a-z0-9-]*"), id=_like(_ID.pattern), carry=lambda v: isinstance(v, dict)), 15),
    "job_result": Errand(_job_result, _only(ids=_job_ids), 10),
    # 보관 자리를 손으로 비우기. 받는 것은 잰 자리의 키, 이 PC 가 쓴 목록의 id, 뺀 줄 번호, 관제소만 아는 기준이다
    "retention_clean": Errand(_clean, _clean_check, 45),
    # 이 PC 의 계정(이슈 #20676). 로그인의 바이트는 안 싣는다 — 이 PC 에 이미 놓인 묶음 가운데서 이름으로 고른다
    "acct": Errand(_plugin_do("acct"), _by_op(who=_only(op=_OP), clear=_only(op=_OP), switch=_only(("auto",), op=_OP, name=_ACCT, approve=_flag, at=_when, shared=_hashes, auto=_flag)), 60),
    "bench": Errand(_plugin_do("bench"), _only(("recorded",), act=_like(r"[a-z][a-z-]*"), key=_text, form=_form, recorded=_flag), 200),
}


def _outcome(errand, args):
    """몸통을 부르고 `(상태, 답)` 으로 접는다 — 갈래는 `work.run` 과 같고, 했는지 모르는 것만 `unsure` 로 따로 낸다. 무엇이 잘못돼도 던지지 않는다."""
    import driver
    import peersock
    import sessguard

    def no(state, code, reason):
        return state, {"code": code, "reason": reason}
    try:
        return errand.fn(args)
    except Refused as e:
        return no("refused", e.code, e.reason)
    except (work.Refused, driver.Refused) as e:
        return no("refused", "refused", str(e))
    except (sessguard.RegistryError, peersock.RegistryError) as e:
        return no("refused", "registry", f"세션 등록부를 못 읽어 하지 않았다 — {e}")
    except _Undone as e:
        return no("failed", "error", str(e))
    except subprocess.TimeoutExpired as e:
        return no("failed", "unsure", f"{e.timeout:g}초 안에 안 끝났다. 됐는지 모른다")
    except (driver.Unsure, peersock.Unsure):
        return no("failed", "unsure", "보냈는데 들어갔는지 모른다")
    except peersock.PeerError as e:
        return no("failed", "error", f"세션 소켓에 못 넣었다 — {getattr(e.__cause__, 'strerror', None) or type(e).__name__}")
    except Exception as e:  # noqa: BLE001 — 어디까지 했는지 모른다
        return no("failed", "unsure", f"하다가 멈췄다({_where(e)}). 됐는지 모른다")


def _where(e):
    """예외의 종류와 자리 — 글에는 받은 값이 들 수 있어 안 싣는다."""
    tb = e.__traceback__
    while tb and tb.tb_next:
        tb = tb.tb_next
    return type(e).__name__ + (f", {os.path.basename(tb.tb_frame.f_code.co_filename)}:{tb.tb_lineno}" if tb else "")


# ── 자식 ────────────────────────────────────────────────────────────────────

def _keys(name, a):
    """이 부탁이 건드리는 것들 — 하나라도 겹치는 앞의 부탁이 끝나야 시작한다. 새로 띄우기는 아무와도 안 겹친다."""
    a = a if isinstance(a, dict) else {}
    if name in ("chat", "kill"):
        import sessguard
        cell, mine = ("sock", a.get("sock")) if name == "chat" else ("pid", a.get("pid"))
        try:
            r = next((r for r in sessguard._claude_rows() if r[cell] == mine), None)
        except sessguard.RegistryError:
            r = None
        return {f"{cell}:{mine}"} | ({r["bg"], r["sid"][:8]} if r else set())
    if name == "job_run":
        return {f"job:{a.get('job')}"}
    if name == "repo_job":
        return {f"repo-job:{a.get('job')}"}
    if name == "put":
        return {f"put:{a.get('path')}"}
    if name in ("copies", "issue_low", "acct", "retention_clean"):
        return {name}
    if name == "show_add":
        return {f"show:{v}" for v in (a.get("key"), a.get("old")) if v}
    if name in ("base", "repo_new"):
        return {f"repo:{a.get('repo')}"}
    if name in ("git_push", "git_fetch"):
        return {f"push:{a.get('repo')}"}
    if name == "wt_make":
        return {f"wt:{a.get('repo')}"}
    if name in ("wt_keep", "wt_drop"):          # 띄우기 앞의 `base` 는 안 기다리게 이름을 가른다
        return {f"wt:{t.get('repo')}" for t in a.get("trees") or () if isinstance(t, dict)} if isinstance(a.get("trees"), list) else set()
    return {str(v)[:8] for v in (a.get("session_id"), a.get("sid"), a.get("bg_id")) if v}


def _for_book(name, a, result):
    """장부에 적을 답. 이름(`display`) 없이 띄우면 이름 자리의 발사 라벨 `subexec-<seq>-<발사문 앞 글>` 에 받은 값이 들어, 발사문 조각을 뗀다.
    출력이 잘려 라벨이 중간에 끊긴 것도 같이 떼진다."""
    if name == "say":                       # 답은 사람의 글이다 — 다시 묻는 곳이 없어 장부에 안 둔다
        return {k: v for k, v in result.items() if k not in ("out", "err")}
    if name != "launch" or a.get("display"):
        return result
    seq = str(a.get("seq"))
    cut = re.compile(rf"(subexec-{re.escape(seq)})-[a-z0-9-]*")
    return {k: cut.sub(r"\1", v) if isinstance(v, str) else v for k, v in result.items()}


class _Task:
    def __init__(self, id, name, args, keys, at):
        self.id, self.name, self.args, self.keys, self.at = id, name, args, keys, at
        self.told = False               # 답이 나가기 시작했다 — 이 뒤에 온 같은 번호는 장부가 답한다


class _Server:
    """받은 말을 장부와 몸통으로 잇는다. `send(머리, 답)` 은 여러 스레드가 부르고 던지지 않아야 한다."""

    def __init__(self, book, send, log, clock=time.monotonic):
        self.book, self.send, self.log, self.clock = book, send, log, clock
        self.lock = threading.Condition()
        self.waiting, self.running, self.closed = [], [], False

    def hear(self, head, tail):
        kind, id = head.get("errand"), head.get("id")
        if kind not in ("do", "what"):
            return
        if not isinstance(id, str) or not _ID.fullmatch(id):
            self.log("번호가 아닌 말을 버렸다")
        elif kind == "do":
            self._do(id, head, tail)
        else:
            self._what(id)

    def _refuse(self, id, name, code, reason):
        self.send({"errand": "end", "id": id, "state": "refused"}, {"code": code, "reason": reason})
        self.log(f"{id} {name} refused {code}")

    def _what(self, id):
        try:
            self.book.bar(id)                       # 진 것이면 이미 있는 장부다
            state, result = self.book.look(id)
        except OSError as e:                        # 못 막았으면 「안 했다」고 약속할 수 없다
            self.log(f"{id} what 장부를 못 썼다({e.strerror})")
            state, result = self.book.look(id)
            state = "started" if state == "none" else state
        self.send({"errand": "is", "id": id, "state": state}, result)

    def _before(self, id):
        """이미 적힌 번호의 답 — 끝난 것이면 그 답, 막힌 것이면 거절, 하다 죽은 것이면 `is started`. 처음 보는 번호면 거짓이다."""
        state, result = self.book.look(id)
        if state == "none":
            return False
        self.send({"errand": "is" if state == "started" else "end", "id": id, "state": state}, result)
        return True

    def _do(self, id, head, tail):
        with self.lock:
            if any(t.id == id and not t.told for t in self.waiting + self.running):
                return                              # 곧 나갈 답 하나가 이 번호를 기다리는 모두의 것이다
        if self._before(id):
            return
        name = head.get("name")
        known = isinstance(name, str) and name in TABLE
        shown = name if known else "?"
        if head.get("v") != VERSION:
            return self._refuse(id, shown, "version", "관제소와 이 PC 의 부탁의 판이 다르다")
        if not known:
            return self._refuse(id, shown, "name", "이 PC 가 모르는 부탁이다")
        try:
            args = TABLE[name].check(json.loads(tail.decode("utf-8")))
            keys = _keys(name, args)
        except Refused as e:
            return self._refuse(id, name, e.code, e.reason)
        except Exception as e:  # noqa: BLE001 — 값 하나가 고리를 멈추지 않는다
            return self._refuse(id, name, "args", f"값을 못 읽었다({type(e).__name__})")
        with self.lock:
            self.waiting.append(_Task(id, name, args, keys, self.clock()))
        self._pump()

    def _pump(self):
        """차례가 된 것을 띄운다 — 앞에 선 것(도는 것과 기다리는 것)과 겹치지 않고 자리가 있을 때."""
        lost = []
        with self.lock:
            busy = set().union(*(t.keys for t in self.running))
            for t in list(self.waiting):
                if len(self.running) >= AT_ONCE or self.closed:
                    break
                if not t.keys & busy:
                    self.waiting.remove(t)
                    self.running.append(t)
                    try:
                        threading.Thread(target=self._run, args=(t,), name=f"errand-{t.name}", daemon=True).start()
                    except RuntimeError:
                        self.running.remove(t)
                        lost.append(t)
                        continue
                busy |= t.keys
        for t in lost:
            self._refuse(t.id, t.name, "thread", "스레드를 못 띄워 하지 않았다")

    def _run(self, t):
        try:
            self._one(t)
        except Exception as e:  # noqa: BLE001 — 표준 오류가 비어 여기서 안 적으면 까닭이 안 남는다
            self.log(f"{t.id} {t.name} 멈췄다({_where(e)})")
        finally:
            with self.lock:
                self.running.remove(t)
                self.lock.notify_all()
            self._pump()

    def _one(self, t):
        errand, at = TABLE[t.name], self.clock()
        if at - t.at > errand.timeout:
            t.told = True
            return self._refuse(t.id, t.name, "late", LATE)
        try:
            mine = self.book.begin(t.id, t.name)
        except OSError as e:
            t.told = True
            return self._refuse(t.id, t.name, "book", f"장부를 못 써 하지 않았다 — {e.strerror}")
        if not mine:                                # 기다리는 사이 막혔거나, 다른 자식이 같은 번호를 집었다
            t.told = True
            if not self._before(t.id):
                self._refuse(t.id, t.name, "asked", ASKED)
            return None
        self.send({"errand": "got", "id": t.id}, None)
        state, result = _outcome(errand, t.args)
        try:
            self.book.end(t.id, state, _for_book(t.name, t.args, result))
        except (OSError, ValueError) as e:          # 답은 안다 — 장부에는 「하다가 말았다」로 남는다
            self.log(f"{t.id} {t.name} 답을 장부에 못 적었다({type(e).__name__})")
        t.told = True
        self.send({"errand": "end", "id": t.id, "state": state}, result)
        self.log(f"{t.id} {t.name} {state} {result.get('code') or '-'} {self.clock() - at:.1f}초")
        return None

    def close(self):
        """더 받지 않는다. 시작하지 않은 것은 장부에 없으니 안 한 것이다."""
        with self.lock:
            self.closed, left, self.waiting = True, self.waiting, []
        for t in left:
            self._refuse(t.id, t.name, "closing", "끝나는 중이라 하지 않았다")

    def drain(self, sec):
        with self.lock:
            return self.lock.wait_for(lambda: not self.running and not self.waiting, sec)


class _Out:
    """표준 출력 하나를 여러 스레드가 나눠 쓴다. 끊기면 조용히 버린다 — 답은 장부에 있다."""

    def __init__(self, fd):
        self.fd, self.lock, self.dead = fd, threading.Lock(), False

    def send(self, head, body=None):
        data = _json(body) if body is not None else b""
        if len(data) > ANSWER_MAX:
            data = _json({"code": "unsure", "reason": "답이 너무 길다. 됐는지 모른다"})
            head = {**head, "state": "failed"}
        view = memoryview(_json({**head, **({"len": len(data)} if data else {})}) + b"\n" + data)
        with self.lock:
            try:
                while view and not self.dead:
                    view = view[os.write(self.fd, view):]
            except OSError:
                self.dead = True


def _json(value):
    return json.dumps(value, ensure_ascii=False, default=str).encode("utf-8", "replace")


def _mark_of(path):
    """이 코드의 지문 — 제 파일의 진짜 폴더가 `code-<지문>` 일 때만이고, 아니면 빈 글(관제소 자신의 코드)이다."""
    m = _CODE.fullmatch(os.path.basename(os.path.dirname(os.path.realpath(path))))
    return m.group(1) if m else ""


CODE_SEEN = "errand-code"       # `run/` 아래 — 앞에 뜬 자식의 코드 지문


def _new_code(path=__file__):
    """새 코드로 뜬 자식이면 이 PC 의 배포 세대를 올린다 — 도는 머지 워커가 옛 코드를 놓는다(`merge_worker._deploy_moved`, 이슈 #20676).
    관제소의 코드는 지문이 없어(`_mark_of`) 아무것도 안 한다."""
    mark = _mark_of(path)
    if not mark:
        return
    seen = wdhome.own_in_test(wdhome.path("run", CODE_SEEN))
    with contextlib.suppress(OSError, ValueError), open(seen, encoding="utf-8") as f:
        if f.read().strip() == mark:
            return
    import merge_worker
    was = merge_worker.deploy_stamp()
    merge_worker._touch_deploy_stamp()      # 쓰기 실패를 삼킨다
    if merge_worker.deploy_stamp() == was:  # 지문을 안 적어 둬 다음 자식이 다시 올린다
        raise OSError("배포 표식을 못 썼다")
    with contextlib.suppress(OSError):
        os.makedirs(os.path.dirname(seen), exist_ok=True)
        with open(seen, "w", encoding="utf-8") as f:
            f.write(mark + "\n")


LATE_SEC = 60


def _late_relays(log=lambda line: None):
    """이 PC 가 못 적은 이어달리기 기록(`relaylate`)을 `up` 앞에서 보낸다. `up` 전에는 관제소가 이 PC 를 닿지 않는 것으로 봐 그 이슈에 새 세션을 못
    띄운다 — 먼저 `up` 하면 새 세대가 묶이기 앞에 셋째가 뜬다. 콘솔이 아직 안 떴을 수 있어 `LATE_SEC` 까지 다시 하고, 그래도 안 되면 훅에 맡긴다."""
    import relaylate
    if relaylate.waiting():
        rc = None
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            rc = subprocess.run([*relaylate.command(), "--wait", str(LATE_SEC)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=LATE_SEC + 20).returncode
        if rc != 0:
            log(f"못 적은 이어달리기 기록이 남았다 — {LATE_SEC}초 동안 관제소에 못 보냈다(`relay.log`)")


def serve(pc):
    # 말이 오가는 둘을 따로 쥐고(자식 프로세스에 안 물려간다) 0 은 비우고 1 은 2 로 돌린다. 몸통이 띄운 프로세스가 다음 말을 읽거나 말 사이에
    # 찍지 못하게. 파이썬 쪽의 글은 버린다 — 몸통의 로그에는 받은 값이 들 수 있다.
    came, out, err = os.dup(0), _Out(os.dup(1)), os.dup(2)
    null = os.open(os.devnull, os.O_RDWR)
    os.dup2(null, 0)
    os.dup2(2, 1)
    import dispatch, driver, forcerelay, issue_file, owner, sessionctl  # noqa: E401, F401 — 몸통이 부를 것을 `up` 앞에 다 싣는다
    sys.stdout = sys.stderr = open(null, "w", encoding="utf-8")

    def log(line):
        with contextlib.suppress(OSError):
            os.write(err, f"[errand {pc}] {line}\n".encode())
    server = _Server(Book(wdhome.path("run", "errands")), out.send, log)
    frames = pcagent._Frames(cap=FRAME_MAX)
    threading.Thread(target=_sweeping, args=(server.book,), name="errand-sweep", daemon=True).start()
    if far := farside.keep(log):
        log(far)
    try:
        _new_code()
    except Exception as e:  # noqa: BLE001 — 표식 하나 때문에 부탁을 못 받으면 안 된다
        log(f"배포 세대를 못 올렸다({_where(e)})")
    _late_relays(log)
    import issuelow
    issuelow.start_far_thread(pc)
    # `owner` 는 창구의 `ping` 과 같은 이 PC 의 주인 — 창구가 늦거나 안 떠도 다리가 누구의 작업자인지 듣는다(`pclink.Link.called`)
    out.send({"errand": "up", "code": _mark_of(__file__), "far": far, "owner": list(owner.state())})
    try:
        while data := os.read(came, 1 << 16):
            for head, tail in frames.feed(data):
                server.hear(head, tail)
    except pcagent.Refusal:
        log("말의 꼴이 틀려 끝낸다")
        return 1
    except Exception as e:  # noqa: BLE001 — 표준 오류를 돌려 두어 여기서 안 적으면 까닭이 안 남는다
        log(f"멈췄다({_where(e)})")
        return 1
    finally:
        server.close()
        if not server.drain(DRAIN_SEC):
            log(f"{DRAIN_SEC}초 안에 안 끝난 부탁을 두고 나간다")
    return 0


_PART = re.compile(r"\.[0-9]{1,18}\.[0-9a-f]{16}\.part")
_KEEP_PART = re.compile(r"\.wd-put\.[0-9a-f]{16}\.[0-9a-f]{16}\.part")


def _sweep_parts(now):
    """받다가 만 첨부 조각(`_put` 의 이름) 가운데 `KEEP_SEC` 넘게 안 자란 것을 지운다. 쓰는 중인 것(잠긴 것)과 링크 너머, 그 밖의 파일은 안 건드린다."""
    import consolecopy
    import issue_file
    import showreg

    def inside(path):
        with contextlib.suppress(OSError), os.scandir(path) as entries:
            yield from list(entries)

    def old(path, name):
        for e in inside(path):
            if not (name.fullmatch(e.name) and e.is_file(follow_symlinks=False)):
                continue
            with contextlib.suppress(OSError):
                fd = os.open(e.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    if os.fstat(fd).st_mtime < now - KEEP_SEC:
                        os.unlink(e.path)
                finally:
                    os.close(fd)
    for d in inside(issue_file.FILES_DIR):
        if not (d.name.isdigit() and d.is_dir(follow_symlinks=False)):
            continue
        small = [s for s in inside(d.path) if s.name == issue_file.SMALL_DIR and s.is_dir(follow_symlinks=False)]
        for folder in (d, *small):
            old(folder.path, _PART)
    for top in (showreg.PROOF_ROOT, consolecopy.scratch_root()):
        old(top, _KEEP_PART)


def _sweeping(book):
    while True:
        time.sleep(SWEEP_SEC)
        book.sweep(time.time())
        _sweep_parts(time.time())


# ── 관제소 쪽 ───────────────────────────────────────────────────────────────

def call(pc, name, args, *, id="", timeout=None):
    """부탁 하나를 `pc` 에 보내고 답을 받는다 → 처리기의 결과 사전. 안 했으면 `Refused`, 했는지 모르면 `Unsure` 다. 다시 보내지 않는다.

    `id` 는 부르는 쪽이 미리 적어 둔 32자 16진 번호다 — `Unsure` 뒤에 `ask_what` 으로 물을 수 있다. `timeout` 이 없으면 `TABLE` 의 시한이다."""
    if name not in TABLE:
        raise Refused("name", "모르는 부탁이다")
    if id and not _ID.fullmatch(id):
        raise ValueError("부탁의 번호가 아니다")
    id, limit = id or uuid.uuid4().hex, TABLE[name].timeout if timeout is None else timeout
    try:
        body = json.dumps(args, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        raise Refused("args", "부탁의 글을 UTF-8 로 못 바꾼다") from None
    if len(body) > VALUE_MAX:
        raise Refused("args", "부탁의 값이 너무 크다")
    kind, state, result = _talk(pc, {"errand": "do", "id": id, "name": name, "v": VERSION, "len": len(body)}, body, limit, name)
    code, reason = result.get("code"), str(result.get("reason") or "")
    if state == "done" or state == "failed" and not code:
        return result
    if kind == "end" and (state == "refused" or state == "failed" and code == "error"):
        raise Refused(str(code), f"{pc}: {reason}")
    raise Unsure(name, limit, f"{pc}: {reason or '하다가 멈춘 부탁이다. 됐는지 모른다'}")


def ask_what(pc, id):
    """`pc` 의 장부에서 그 번호를 찾는다 → `(none·started·done·refused·failed, 답)`. `none` 이면 그 번호는 앞으로도 안 돈다.
    `failed` 는 `code` 까지 본다(`unsure` 는 됐는지 모르는 것이다). 못 물었으면(닿지 않는다, 끊겼다, 모르는 답) `Unsure` 만 던진다 — 모르는
    채라 `work.Refused`(안 했다)로 잡히면 안 된다. 장부의 답은 `call` 이 받은 것과 한 곳이 다르다: 이름 없이 띄운 것의 `via`·`out` 에는
    발사문 조각이 없다(`_for_book`)."""
    if not _ID.fullmatch(id):
        raise ValueError("부탁의 번호가 아니다")
    try:
        kind, state, result = _talk(pc, {"errand": "what", "id": id}, b"", ASK_SEC, "what")
    except Refused as e:
        raise Unsure("what", ASK_SEC, e.reason) from None
    if kind == "end":
        raise Unsure("what", ASK_SEC, f"{pc}: {result.get('reason') or '답하지 않는다'}")
    if state != "none" and state not in STATES:
        raise Unsure("what", ASK_SEC, f"{pc}: 모르는 답이다")
    return state, result


BIND_SEC = 60           # 떴다는 답을 받은 쪽이 회차를 적을 시간. 넘으면 적기 전에 죽은 것으로 본다 — DB 를 기다리는 상한은 15초다
MAYBE_SEC = 600         # 그 PC 도 모르는 것을 더 기다리는 시간
KINDS = ("launch", "session", "oneshot", "resume", "stop", "chat", "code_mail")
_LOCK = "errand-settle.lock"


def _mark_used():
    """부탁을 보낸 적이 있다는 표시 — 정산의 잠금 파일을 놓아 둔다(`used`). 못 놓으면 `OSError` 다."""
    if not used():
        path = wdhome.own_in_test(wdhome.path("run", _LOCK))
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_CLOEXEC, 0o600))


def used():
    """이 관제소가 부탁을 보낸 적이 있나. 자기 다리를 끄고 다른 PC 를 다 지운 뒤에도 끝을 모르는 행이 남아 있을 수 있다. stat 하나다."""
    return os.path.exists(wdhome.path("run", _LOCK))


def settle(conn, *, bind, tell, undone=lambda r, pc, why: None):
    """했는지 모르는 채 남은 부탁(`work` 의 `uncertain`)을 그 PC 에 물어 끝낸다 → 한 일의 줄. 5분 점검이 부른다. 다시 하지는 않는다.

    `none`·`refused`·`failed`+`error` 는 안 된 것을 안다(띄우기였으면 `undone(행, PC, 글)`). `done` 이면 처리기가 끝난 때와 같이 기록 몫을 부르고, 띄우기였으면 `bind(행, 결과)` 로 이슈에
    붙인다. 띄우기는 답이 `none` 이거나 세션 번호를 못 들었거나 그 PC 도 모르면 산 목록에서 그 세션을 찾는다(`_seen`, 이름이 같은 부탁이 겹쳐 누구 것인지 못 가리면 못 찾은 것이다). 그래도 모르면(`started`,
    `failed`+`unsure`, 사흘 넘은 번호의 `none`) `MAYBE_SEC` 를 더 보고 `failed` 로 적고 `tell(행, PC, 글)` 을 부른다. 산 목록을 못 읽었으면 끝내지 않는다.

    닿지 않으면 그대로 둔다. 다시 물을 길이 없는 것(등록에서 지운 PC, 꺼 둔 자기 다리)은 산 목록만 보고 같은 식으로 끝낸다. 답이 없는 PC 에는 한
    차례에 한 번만 묻는다.

    떴다는 답은 받았는데 부른 쪽이 회차를 적기 전에 죽은 띄우기(`tracker.loose_launches`)도 끝낸다. 세션 번호를 아니 묻지 않고 붙인다 — 그 PC 가 닿지
    않아도 된다. 번호가 없으면 떴는지 모르는 것과 같다.

    끝을 적는 것이 맨 뒤다(「모른다」의 알림도 그 앞이다) — 하다가 죽으면 다음 점검이 처음부터 다시 하고, 앞의 것은 모두 두 번 해도 한 번이다. 도는 것은 하나뿐이다(파일 잠금).
    다른 PC 도 자기 다리도 없고 부탁을 보낸 적도 없으면 SQL 도 파일도 없다."""
    import dispatch
    import mirror
    if not used() and not any(pc != mirror.LOOP for pc in mirror.pcs()) and not dispatch._loop():
        return []
    import tracker
    work.reopen(conn, tracker.loose_launches(conn, work._now(-BIND_SEC)))
    since = work._now(-KEEP_SEC)
    rows = work.unsure_asks(conn, KINDS, since)
    if not rows:
        return []
    said, mute = [], set()
    with open(wdhome.own_in_test(wdhome.path("run", _LOCK)), "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return []
        for r in rows:
            try:
                if line := _settle_one(conn, r, bind, tell, undone, mute):
                    said.append(line)
            except Exception as e:                              # noqa: BLE001 — 한 행이 나머지를 막지 않는다. 행은 그대로라 다음에 다시 한다
                with contextlib.suppress(Exception):
                    conn.rollback()
                print(f"[errand] 정산 실패({r['kind']} #{r['id']}): {_where(e)}", file=sys.stderr, flush=True)
    return said


def _no_road(conn, pc):
    """`pc` 에 물을 수 없는 까닭 → `(까닭, 다시는 못 묻나)`, 물을 수 있으면 `("", False)`."""
    import dispatch
    import mirror
    import pcs
    import sessguard
    if pc == mirror.LOOP:
        if not sessguard._looped():
            return "자기 다리를 꺼서 물어볼 수 없다", True
        return ("", False) if dispatch._loop() else ("자기 다리가 이어지지 않았다", False)
    why = sessguard.away_why(pc)
    return ("등록에서 지운 PC 라 물어볼 수 없다", True) if why and pcs.get(conn, pc) is None else (why, False)


def _settle_one(conn, r, bind, tell, undone, mute):
    """`mute` 는 이번 차례에 답하지 않은 PC 들이다 — 행마다 `ASK_SEC` 씩 기다리지 않게 여기 더하고 건너뛴다."""
    import dispatch
    import mirror
    import sessguard
    if not conn.execute("SELECT 1 FROM work WHERE id=? AND state='uncertain'", (r["id"],)).fetchone():
        return ""                                               # 잠금을 기다리는 사이 앞의 정산이 끝냈다
    p = r["payload"]
    pc = p.get("pc") or _pc_of(r["kind"], p)
    if not pc:
        return ""
    had = work._result_of(r)
    known = r["kind"] in ("launch", "session") and bool(had.get("id8"))
    no, gone = ("", False) if known else _no_road(conn, pc)
    if not known and (pc in mute or no and not gone):
        return ""
    state, got = ("done", had) if known else ("", {})
    if not known and not gone:
        try:
            state, got = ask_what(pc, dispatch.ask_of(r["id"], p))
        except Unsure:
            mute.add(pc)
            return ""
    name, launch = sessguard.pc_label(pc), r["kind"] in ("launch", "session")
    # 장부에 없다고 안 한 것이 아닌 일 — 그 PC 의 장부가 이미 지웠을 수 있거나, 그 PC 가 관제소일 때 부탁 없이 스스로 한 것이다(`hubturn._own_launch`)
    old = r["created"] < work._now(3600 - KEEP_SEC) or bool(p.get("turned"))
    end = state if state in ("done", "refused") or state == "failed" and got.get("code") != "unsure" else None
    unclear = False
    if launch and (end is None or end == "done" and not got.get("id8")):
        try:
            bg = _seen(conn, r, pc)
        except sessguard.RegistryError:
            return ""                                           # 안 보이는 것이 아니라 못 본 것이다
        unclear, end = bg is None, "done" if bg else None
        if bg:
            got = {"via": p.get("display") or "", **got, "rc": 0, "out": f"backgrounded · {bg}", "id8": bg}
    if end is None and state == "none" and not old:
        end, got = "failed", {"reason": f"{name}: 하지 않았다"}
    if end is None:
        if r["updated"] > work._now(-MAYBE_SEC):
            return ""
        if unclear:
            no = "이름이 같은 세션이 보이는데 어느 것인지 못 가린다"
        return _never_known(conn, r, pc, tell, no or got.get("reason") or (
            "떴다는데 세션 번호가 없다" if state == "done" else ("관제소를 옮기기 앞에 스스로 하던 것이라 기록이 없다" if p.get("turned") else "그 PC 의 기록이 지워졌다") if state == "none" else "하다가 멈췄다"))
    if r["kind"] != "chat" and end in ("done", "failed"):
        got = {**got, **({"pc": pc} if pc != mirror.LOOP else {})}
    conn.commit()
    work._call_record(conn, r, end, got)
    if end == "done" and launch:
        bind(r, got)
        if r["issue_id"] and pc != mirror.LOOP:
            import tracker              # 함수 안 — 작업자의 자식은 DB 를 안 연다
            tracker.moved_late(conn, r["issue_id"], pc, str(got.get("id8") or ""), r["created"])
    elif launch and end in ("failed", "refused"):
        undone(r, pc, "" if state == "none" else got.get("error") or got.get("reason") or got.get("out") or "")
    if r["kind"] in ("chat", "resume"):
        import sessionchat          # 함수 안 — sessionchat 이 이 모듈을 싣는다
        sessionchat.settled(conn, p, end == "done", name,           # 작업자의 이어 띄우기는 진 까닭을 `out` 에 낸다
                            "" if state == "none" else got.get("error") or got.get("reason") or end == "failed" and got.get("out") or "")
    work.settle(conn, r["id"], end, got, how="ask")
    return f"{r['kind']} #{r['id']} — {name}: {end}"


def _never_known(conn, r, pc, tell, because):
    import sessguard
    name = sessguard.pc_label(pc)
    why = f"{name} 에 시킨 일을 했는지 모른다 — {because}"
    tell(r, pc, why)        # 끝보다 먼저다 — 적다가 지면(DB 잠김) 행이 남아 다음 점검이 다시 알린다. 두 번 와도 알림은 `dedup` 으로 한 번이다
    if r["kind"] in ("chat", "resume"):
        import sessionchat          # 함수 안 — sessionchat 이 이 모듈을 싣는다
        sessionchat.never_settled(conn, r["payload"], name)
    work.settle(conn, r["id"], "failed", {"error": why, "unknown": True}, how="ask")     # `unknown` 은 `_rivals` 가 읽는다
    return f"{r['kind']} #{r['id']} — {name}: 모른다"


def _pc_of(kind, p):
    """값에 PC 가 안 적힌 행의 PC — 늦춘 정지는 끌 때 정해지고, 적을 때 못 읽은 것도 있다. 모르면 빈 글이다."""
    import peersock
    import sessguard
    if kind == "chat":
        return peersock.split(p.get("sock") or "")[0]
    try:
        return sessguard.elsewhere(p.get("session_id") or p.get("sid") or "", p.get("bg_id") or "")
    except sessguard.RegistryError:
        return ""


def _seen(conn, r, pc):
    """띄우기 행 `r` 이 준 이름을 단 산 세션의 번호, 없으면 빈 글, 있는데 누구 것인지 못 가리면 None. 띄우기 앞에 이미 있던 것(`tie.before`,
    `dispatch._namesakes`)과 다른 이슈에 묶인 것, 다른 부탁이 제 것이라 밝힌 것은 뺀다 — 일반 대화의 이름은 제목뿐이라 겹친다. 여럿이면 그 PC 가
    가장 늦게 섰다고 한 것이다. 관제소의 시각과는 안 견준다: 그 PC 의 시계가 틀리면 도는 세션을 두고 이슈를 풀게 된다. 산 목록을 못 읽으면
    `RegistryError` 다.

    같은 세션을 가져갈 수 있는 부탁이 또 있으면(`_rivals`) 이 이슈에 벌써 묶였거나 첫 글이 이 부탁의 발사문만과 맞는 것만 고른다. 추측하지 않는다."""
    import mirror
    import sessguard
    p = r["payload"]
    if not p.get("display"):
        return ""
    at, before = "" if pc == mirror.LOOP else pc, (p.get("tie") or {}).get("before") or ()
    got = [x for x in sessguard.registry_rows() if x["bg"] and x["name"] == p["display"] and x.get("pc", "") == at and x["bg"] not in before]
    if not got:
        return ""
    taken, rivals = _rivals(conn, r, at)
    marks = ",".join("?" * len(sessguard.BOUND_ORIGINS))
    free = []
    for x in sorted(got, key=lambda x: -x["started_at"]):
        ids = {i for (i,) in map(tuple, conn.execute(f"SELECT issue_id FROM issue_session WHERE bg_id=? AND origin IN ({marks})",
                                                     (x["bg"], *sessguard.BOUND_ORIGINS)))}
        if x["bg"] in taken or ids and r["issue_id"] not in ids:
            continue
        if ids or not rivals:
            return x["bg"]
        free.append(x)
    for x in free:
        could = [o for o in rivals if x["bg"] not in ((o.get("tie") or {}).get("before") or ())]
        if could:
            said = _first_said(x["sid"])
            if not _says(said, p) or any(_says(said, o) for o in could):
                continue
        return x["bg"]
    return None if free else ""


def _rivals(conn, r, at):
    """`r` 과 같은 이름으로 같은 PC 에 띄운 다른 부탁 → `(제 것이라 밝혀진 세션 번호들, 아직 제 세션을 못 찾은 부탁의 값들)`. 같은 이슈의 못 찾은
    부탁은 뺀다 — 누구 것이든 그 이슈의 세션이다. 끝난 것(`done`, 「모른다」)은 `r` 보다 `MAYBE_SEC` 앞까지만 본다: 더 앞의 세션은 `r` 을 띄울 때
    이미 있었다."""
    import mirror
    since = (datetime.datetime.fromisoformat(r["created"]) - datetime.timedelta(seconds=MAYBE_SEC)).isoformat(timespec="seconds")
    taken, rivals = set(), []
    for iid, state, payload, result in map(tuple, conn.execute(
            "SELECT issue_id,state,payload,result FROM work WHERE id<>? AND executor_id=? AND kind IN ('launch','session')"
            " AND (state IN ('leased','started','uncertain') OR state IN ('done','failed') AND created>=?)",
            (r["id"], work.LOCAL_EXECUTOR, since))):
        try:
            p, res = json.loads(payload), json.loads(result or "{}")
        except (TypeError, ValueError):
            continue
        if p.get("display") != r["payload"]["display"] or ("" if p.get("pc") == mirror.LOOP else p.get("pc") or "") != at:
            continue
        if state == "done" or res.get("id8"):
            taken.add(res.get("id8"))
        elif (state != "failed" or res.get("unknown")) and not (r["issue_id"] and iid == r["issue_id"]):
            rivals.append(p)
    return taken, rivals


def _first_said(sid):
    """세션 기록의 첫 사람 글. 못 읽었거나 아직 안 왔으면 빈 글이다."""
    import transcript
    path, seen = transcript.path_sure(sid), 0
    try:
        with open(path or "", "rb") as f:
            for line in f:
                seen += len(line)
                if seen > transcript.FIRST_CTX_BYTES:
                    break
                for row in transcript._rows([line]):
                    if row.get("type") != "user" or row.get("isMeta"):
                        continue
                    body = transcript._content(row)
                    if isinstance(body, list):
                        body = "".join(str(b.get("text") or "") for b in body if isinstance(b, dict) and b.get("type") == "text")
                    return body if isinstance(body, str) else ""
    except OSError:
        pass
    return ""


def _says(said, p):
    """첫 글 `said` 가 부탁의 값 `p` 의 발사문인가. 작업자가 제 값으로 채운 자리표시 자리에는 아무 글이나 온다."""
    import prompt_pieces
    lits = [prompt_pieces._ESCAPED_RE.sub(lambda m: "{" + m.group(1) + "}", x)
            for x in prompt_pieces._MACHINE_RE.split(p.get("prompt") or "")[::2]]
    said, lits[0] = said.strip(), lits[0].lstrip()
    lits[-1] = lits[-1].rstrip()
    if not said or not any(lits):
        return False
    if len(lits) == 1:
        return said == lits[0]
    if not said.startswith(lits[0]):
        return False
    end = len(lits[0])
    for x in lits[1:-1]:
        end = said.find(x, end)
        if end < 0:
            return False
        end += len(x)
    return said.endswith(lits[-1]) and len(said) - len(lits[-1]) >= end


def _talk(pc, head, body, limit, name):
    """다리와 말 하나를 주고받는다 → `(end·is, 상태, 답)`. 말이 다 나가지 않았으면 `Refused`, 나간 뒤에 답을 못 들으면 `Unsure`."""
    if not _PC.fullmatch(pc):
        raise Refused("away", "PC 의 이름이 아니다")
    end = time.monotonic() + limit

    def left():
        sec = end - time.monotonic()
        if sec <= 0:
            raise TimeoutError
        return sec
    with socket.socket(socket.AF_UNIX) as s:
        sent = False
        try:
            s.settimeout(left())
            s.connect(wdhome.path("run", "ask", f"{pc}.sock"))
            try:
                s.sendall(json.dumps(head).encode() + b"\n" + body)
                sent = True
            except TimeoutError:
                raise
            except OSError:             # 다 안 나갔다 — 다리가 거절을 적어 두고 닫았을 수 있어 답은 들어 본다
                pass
            frames = pcagent._Frames(cap=ANSWER_MAX)
            while True:
                s.settimeout(left())
                data = s.recv(1 << 16)
                if not data:
                    break
                for got, tail in frames.feed(data):
                    if got.get("id") == head["id"] and got.get("errand") in ("end", "is"):
                        result = json.loads(tail.decode("utf-8")) if tail else {}
                        return got["errand"], got.get("state"), result if isinstance(result, dict) else {}
        except TimeoutError:
            if sent:
                raise Unsure(name, limit, f"{pc}: {limit:g}초 안에 답이 없다. 됐는지 모른다") from None
        except (OSError, ValueError, pcagent.Refusal):
            pass
    if sent:
        raise Unsure(name, limit, f"{pc}: 보낸 뒤에 끊겼다. 됐는지 모른다")
    raise Refused("away", f"{pc}: 지금 닿지 않아 보내지 않았다")


def main(argv=None):
    ap = argparse.ArgumentParser(description="관제소 PC 가 시킨 일을 이 PC 에서 돌린다 — `pcagent link` 가 띄운다")
    ap.add_argument("do", choices=["serve"])
    ap.add_argument("--pc", required=True)
    a = ap.parse_args(argv)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    return serve(a.pc)


if __name__ == "__main__":
    sys.exit(main())
