"""등록 PC 의 이름이 안 풀릴 때 마지막으로 닿은 주소로 가는 길(이슈 #20797).

공유기나 무선망이 이름 방송(mDNS)을 안 넘기면 켜져 있는 PC 의 이름이 안 풀리고, 관제소는 그 PC 가 죽은 줄 안다. 그래서 닿을 때마다 주소를
장부(`pc-addr.json`)에 적어 두고, 이름이 안 풀리는 동안만 그 주소로 간다.

- 자리는 하나다: 관제소의 ssh 는 모두 `config.PC_SSH_BIN` 이고 그것이 `bin/pc-ssh` 다. 감싸개는 `plan` 이 준 옵션을 앞에 더해 진짜 `ssh` 가 된다.
- **이름이 먼저다.** 풀리면 아무것도 안 더한다. 안 풀리는 동안에도 `AGAIN_S` 마다 한 번은 다시 물어, 새 주소로 풀리면 그리로 간다.
- **주소는 믿지 않는다.** 그 주소를 다른 기기가 받았을 수 있다. 호스트 키를 원래 이름(별칭)으로 대조하고 `StrictHostKeyChecking=yes` 를 박는다. 다르면
  `mark_other` 가 적고 `OTHER_S` 동안 그 주소를 안 쓴다.
- 주소를 적는 것은 `met` 하나다: PC 의 답이 온 뒤에, 이름이 풀린 주소 가운데 그 PC 가 제 것이라고 답한 것만 적는다.
- 거쳐 가는 길(ProxyJump·ProxyCommand)은 안 건드린다 — 이름을 푸는 것이 다른 PC 다.
- 어떤 실패도 그냥 `ssh` 로 떨어진다. 장부가 깨져도 앞에 되던 것은 된다.

표준 라이브러리와 `wdhome` 만 쓴다 — ssh 를 부를 때마다 뜨는 프로세스라 가벼워야 한다."""
import contextlib
import fcntl
import ipaddress
import json
import os
import socket
import subprocess
import threading
import time

import wdhome

FILE = "pc-addr.json"
RESOLVE_S = 3.0             # 갈 주소를 아는 동안 이름을 기다리는 초 — mDNS 는 없는 이름에 5초를 쓴다
AGAIN_S = 60.0              # 안 풀리는 이름을 다시 묻는 간격
OTHER_S = 600.0             # 다른 기기가 앉은 주소를 다시 두드리기까지(`pcs.BACKOFF_S` 와 같은 까닭)
SAME_S = 30.0               # 다른 기기를 본 뒤 이 안에 끝난 부르기는 그 앞에 그 주소로 떠난 것이다
FRESH_S = 600.0             # 같은 주소로 닿은 때를 다시 적는 간격 — 30초 표본마다 쓰지 않는다
CONF_S = 10
_ARG = frozenset("BbcDEeFIiJLlmOoPpQRSWw")       # 값을 받는 ssh 옵션
_ASK = frozenset("GQV")                          # 잇지 않는 부르기 — 있는 그대로 답해야 한다
_FAMILY = {"inet": socket.AF_INET, "inet6": socket.AF_INET6}


class NoName(Exception):
    """이름이 안 풀리고 갈 주소도 없다."""


def path():
    return os.environ.get("WATCHDOG_PC_ADDR") or wdhome.path(FILE)


def key_of(target):
    """ssh 대상 → 장부의 열쇠. 사용자는 뗀다(같은 기계다)."""
    t = target.removeprefix("ssh://").split("/", 1)[0] if target.startswith("ssh://") else target
    t = t.rpartition("@")[2]
    return t.split(":", 1)[0] if target.startswith("ssh://") else t


def _read():
    try:
        with open(path(), encoding="utf-8") as f:
            book = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in book.items() if isinstance(v, dict)} if isinstance(book, dict) else {}


def _change(key, fn):
    """장부의 한 줄을 잠그고 고친다. `fn(줄)` 이 고칠 칸들을 주고, 바뀐 것이 없으면 안 쓴다."""
    at = wdhome.own_in_test(path())
    with open(at + ".lock", "a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        book = _read()
        old = book.get(key, {})
        new = {**old, **fn(old)}
        if new == old:
            return
        book[key] = new
        tmp = f"{at}.tmp{os.getpid()}.{threading.get_ident()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(book, f, ensure_ascii=False)
        os.replace(tmp, at)


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def _literal(host):
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    return True


def _good(addr):
    """ssh 옵션에 그대로 넣어도 되는 주소인가 — 장부의 글은 옵션이 된다. `%` 가 든 주소(링크 로컬)는 ssh 가 자리표시자로 읽는다."""
    return isinstance(addr, str) and "%" not in addr and _literal(addr)


def _other(row, now):
    return 0 <= now - _num(row.get("other")) < OTHER_S


def look(target, now=None):
    """이름이 지금 안 풀리면 `{"host", "addr": 마지막으로 닿은 주소(모르면 ""), "at": 그때, "since": 언제부터, "other": 그 주소에 다른 기기가 있나}`.
    이름이 풀리거나 본 적이 없으면 None 이다. 던지지 않는다."""
    row = _read().get(key_of(target))
    if not row or not _num(row.get("miss")):
        return None
    now = time.time() if now is None else now
    addr = row["addr"] if _good(row.get("addr")) else ""
    return {"host": str(row.get("host") or ""), "addr": addr, "at": _num(row.get("at")), "since": _num(row["miss"]), "other": bool(addr) and _other(row, now)}


def met(target, addrs, now=None):
    """그 PC 의 답이 왔다 — `addrs` 는 PC 가 제 것이라고 답한 주소들이다. 마지막으로 닿은 주소를 적는다. 던지지 않는다."""
    key, now = key_of(target), time.time() if now is None else now
    addrs = [a for a in addrs if isinstance(a, str)] if isinstance(addrs, (list, tuple)) else []

    def put(row):
        if _num(row.get("miss")) and (not _good(row.get("addr")) or _other(row, now)):
            return {"asked": 0}                         # 갈 주소가 없었는데 닿았다 — `ssh` 가 이름을 풀었다. 다음 부르기가 바로 다시 묻는다
        seen = [a for a in ([row["addr"]] if _num(row.get("miss")) else row.get("seen") or []) if _good(a)]
        got = [a for a in seen if a in addrs] or (seen if len(seen) == 1 else [])      # 하나뿐이면 주소를 바꿔 넘기는 망이어도 그리로 닿은 것이다
        if not got or row.get("addr") == got[0] and not _num(row.get("other")) and now - _num(row.get("at")) < FRESH_S:
            return {}
        return {"addr": got[0], "at": int(now), "other": 0}
    with contextlib.suppress(OSError):
        row = _read().get(key)
        if row and {**row, **put(row)} != row:
            _change(key, put)


def mark_other(target, now=None):
    """호스트 키가 달랐다 → 마지막 주소로 간 것이었으면 적고 참. 이름으로 간 것이면 거짓이다(사람이 볼 일이다). 방금 적힌 것이면 함께 떠난 다른
    부르기도 그 주소로 간 것이라 참이다."""
    now = time.time() if now is None else now
    way = look(target, now)
    if not way or not way["addr"]:
        return False
    if way["other"]:
        return now - _num(_read().get(key_of(target), {}).get("other")) < SAME_S
    with contextlib.suppress(OSError):
        _change(key_of(target), lambda row: {"other": int(now)})
    return True


def dest(argv):
    """ssh 인자에서 대상 — 없거나 잇지 않는 부르기면 빈 글."""
    args = iter(argv)
    for a in args:
        if a == "--":
            return next(args, "")
        if not a.startswith("-") or a == "-":
            return a
        for i, c in enumerate(a[1:], 2):
            if c in _ASK:
                return ""
            if c in _ARG:
                if i == len(a):
                    next(args, "")
                break
    return ""


def _conf(ssh, argv):
    """`ssh -G` 가 말하는 이 부르기의 설정 `{낱말: 값}`."""
    p = subprocess.run([ssh, "-G", *argv], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=CONF_S)
    out = {}
    for ln in p.stdout.decode("utf-8", "replace").splitlines() if p.returncode == 0 else ():
        word, _, value = ln.partition(" ")
        out.setdefault(word.lower(), value.strip())
    return out


def resolve(host, family=0, wait=None):
    """이름의 주소들, 안 풀리면 []. `wait` 초를 넘기면 안 풀린 것으로 친다(묻던 스레드는 두고 간다)."""
    got = []

    def ask():
        with contextlib.suppress(OSError, UnicodeError):
            got.extend(dict.fromkeys(r[4][0] for r in socket.getaddrinfo(host, None, family, socket.SOCK_STREAM)))
    if wait is None:
        ask()
        return got
    t = threading.Thread(target=ask, daemon=True)
    t.start()
    t.join(wait)
    return list(got)


def plan(argv, ssh="ssh", now=None):
    """이 부르기의 앞에 더할 ssh 옵션들. 이름이 안 풀리고 갈 주소도 없으면 `NoName` 이다."""
    target = dest(argv)
    if not target:
        return []
    conf, now = _conf(ssh, argv), time.time() if now is None else now
    host, key = conf.get("hostname") or "", key_of(target)
    if not host or any(conf.get(k, "none") != "none" for k in ("proxycommand", "proxyjump")):
        return []
    row = _read().get(key, {})
    if _literal(host):
        _note(key, row, {"host": host, "seen": [host], "miss": 0})
        return []
    addr = row["addr"] if _good(row.get("addr")) and not _other(row, now) else ""
    missing = _num(row.get("miss")) if row.get("host") == host else 0
    if missing:
        if 0 <= now - _num(row.get("asked")) < AGAIN_S:
            return _go(addr, host, conf) if addr else []
        _note(key, row, {"asked": int(now)})            # 묻는 동안 다른 부르기는 기다리지 않고 주소로 간다
    got = resolve(host, _FAMILY.get(conf.get("addressfamily"), 0), RESOLVE_S if addr else None)
    if got:
        _note(key, row, {"host": host, "seen": got, "miss": 0})
        return []
    _note(key, row, {"host": host, "miss": missing or int(now), "asked": int(now)})
    if not addr:
        raise NoName(host)
    return _go(addr, host, conf)


def _note(key, row, new):
    """`row`(읽어 둔 줄)와 다를 때만 장부를 고친다. 못 적어도 갈 길은 간다."""
    if any(row.get(k) != v for k, v in new.items()):
        with contextlib.suppress(OSError):
            _change(key, lambda _row: new)


def _go(addr, host, conf):
    port = conf.get("port") or "22"
    name = conf.get("hostkeyalias") or (host if port == "22" else f"[{host}]:{port}")       # ssh 가 known_hosts 에서 찾던 그 이름이다
    return ["-o", f"HostName={addr}", "-o", f"HostKeyAlias={name}", "-o", "StrictHostKeyChecking=yes"]
