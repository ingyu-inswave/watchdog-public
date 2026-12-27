"""앞문(이슈 #20676 판 8) — 관제소를 옮긴 뒤에도 같은 직접 주소가 열리게, 그 주소를 가진 PC 가 온 연결을 다리의 소켓으로 넘긴다.

    브라우저 → <직접 주소>:<콘솔 포트> · :8100 ← watchdog-front*.socket → systemd-socket-proxyd → run/console.sock · run/preview.sock =(다리)= 콘솔

- 넘기는 것은 바이트다. 인증서는 콘솔의 것이고, 이 PC 는 화면도 토큰도 안 본다.
- **묶는 주소는 받은 그대로 하나다.** 콘솔의 화면에는 쓰기 토큰이 실리고 지키는 것은 「닿을 수 있느냐」뿐이라, 모든 주소에 묶으면 곧 전권 개방이다.
- 다리가 끊기면 소켓이 없거나 안 받아 proxyd 가 온 연결을 곧바로 닫는다. 다리가 바꿔 끼운 소켓은 연결마다 새로 찾는다.
- 부팅 때 WireGuard 의 주소보다 먼저 떠도 되게 `FreeBind=` 를 준다. 이 PC 에 없는 주소는 놓기 앞에 거른다.
- 유닛의 글이 `systemd/*.in` 이 아니라 여기 있는 까닭: 배포 사본과 작업자의 코드에는 그 폴더가 없고, 거기 두면 모든 관제소에 깔린다.

놓고 걷는 것은 `place` 와 `drop` 만 한다. 켜고 끄는 유닛은 아래 이름 넷뿐이고, 머리 줄이 우리 것이 아닌 파일은 덮지도 지우지도 않는다."""
import contextlib
import errno
import glob
import ipaddress
import os
import re
import socket
import subprocess
import tempfile

import config
import wdhome

UNIT_DIR = os.path.join("~", ".config", "systemd", "user")
HEAD = "# 관제소의 앞문이다(front.py). 고쳐도 다음에 놓을 때 덮인다."
PROXYD = ("/usr/lib/systemd/systemd-socket-proxyd", "/lib/systemd/systemd-socket-proxyd")
DOORS = (("watchdog-front", "console.sock", "콘솔"), ("watchdog-front-preview", "preview.sock", "화면 미리보기"))      # (유닛 줄기, 다리의 소켓, 이름)
MAX_CONNS = 1024                # 창마다 여러 연결이 붙어 있다. 넘기기 하나가 파일 여섯을 쥔다
FILES = 16384

SOCKET = """{head}
[Unit]
Description=관제소 앞문 — {word}
[Socket]
ListenStream={at}
FreeBind=true
NoDelay=true
KeepAlive=true
[Install]
WantedBy=sockets.target
"""
SERVICE = """{head}
[Unit]
Description=관제소 앞문 — {word}(다리의 소켓으로 넘긴다)
Requires={stem}.socket
After={stem}.socket
[Service]
LimitNOFILE={files}
ExecStart={proxyd} --connections-max={conns} {sock}
"""


class Failed(Exception):
    """못 놓았거나 못 걷었다 — 까닭 한 줄."""


def _systemctl(args):
    if wdhome.in_pytest():
        raise wdhome.LiveStateInTest("시험 안에서 이 PC 의 systemd 를 부르려 했다 — `systemctl` 대역을 준다")
    p = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=60)
    return p.returncode, (p.stdout + p.stderr).strip()


def _stem(base):
    return config.unit_name(base + ".service")[:-len(".service")]


def names():
    """놓는 유닛 넷의 이름(이름 있는 벌이면 접미가 붙는다)."""
    return [_stem(base) + ext for base, _sock, _word in DOORS for ext in (".socket", ".service")]


def proxyd():
    """넘기는 프로그램의 자리, 없으면 빈 글."""
    return next((p for p in PROXYD if os.access(p, os.X_OK)), "")


def address(bind):
    """묶을 주소를 고른 글로 — 주소 하나가 아니거나 모든 주소면 `Failed`."""
    text = str(bind or "").strip()
    text = text[1:-1] if text[:1] == "[" and text[-1:] == "]" else text
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        raise Failed(f"앞문이 묶을 주소가 주소 글자가 아니다 — {bind!r}") from None
    real = getattr(ip, "ipv4_mapped", None) or ip
    if real.is_unspecified or real.is_loopback or real.is_multicast or real is not ip or "%" in text:
        raise Failed(f"앞문은 직접 주소 하나에만 묶는다 — {bind!r} 는 안 된다")
    return str(ip)


def here(bind):
    """그 주소가 이 PC 의 것인가."""
    ip = address(bind)
    with contextlib.closing(socket.socket(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM)) as s:
        try:
            s.bind((ip, 0))
        except OSError as e:
            if e.errno == errno.EADDRNOTAVAIL:
                return False
            raise Failed(f"{ip} 이 이 PC 의 주소인지 못 쟀다 — {e.strerror}") from e
    return True


def texts(bind, port=None):
    """`{유닛 이름: 글}`. `port` 는 콘솔의 직접 주소의 포트다(기본은 이 PC 의 설정이 아는 콘솔 포트). 미리보기는 늘 `config.PREVIEW_PORT` 다."""
    ip, port, prog = address(bind), config.CONSOLE_PORT if port is None else port, proxyd()
    if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536 or port == config.PREVIEW_PORT:
        raise Failed(f"앞문의 포트가 이상하다 — {port!r}")
    if not prog:
        raise Failed(f"systemd-socket-proxyd 가 없다({PROXYD[0]}) — systemd 꾸러미에 든다. 데비안 계열은 systemd, 레드햇 계열은 systemd 다")
    out = {}
    for (base, sock, word), p in zip(DOORS, (port, config.PREVIEW_PORT)):
        path = wdhome.path("run", sock)
        if re.search(r"[\s\"'\\$;]", path):
            raise Failed(f"상태 폴더의 이름을 유닛에 적을 수 없다 — {path}")
        cell = {"head": HEAD, "word": word, "stem": _stem(base), "at": f"[{ip}]:{p}" if ":" in ip else f"{ip}:{p}", "files": FILES, "conns": MAX_CONNS,
                "proxyd": prog, "sock": path.replace("%", "%%")}
        out[_stem(base) + ".socket"], out[_stem(base) + ".service"] = SOCKET.format(**cell), SERVICE.format(**cell)
    return out


def _dir(unit_dir):
    d = os.path.expanduser(unit_dir or UNIT_DIR)
    if wdhome.in_pytest() and os.path.realpath(d) in [os.path.realpath(h + UNIT_DIR[1:]) for h in wdhome._live_homes()]:
        raise wdhome.LiveStateInTest(f"시험 안에서 이 PC 의 유닛 폴더({d})에 닿으려 했다")
    return d


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def _ours(path):
    """우리가 놓은 파일인가 — 없으면 None."""
    if not os.path.lexists(path):
        return None
    return os.path.isfile(path) and not os.path.islink(path) and _read(path).startswith(HEAD + "\n")


def _strangers(d):
    return [n for n in names() if _ours(os.path.join(d, n)) is False]


def placed(unit_dir=None):
    """놓여 있는 앞문의 자리 `(주소, 콘솔 포트)`, 없으면 None. 파일만 읽는다."""
    path = os.path.join(_dir(unit_dir), names()[0])
    m = re.search(r"^ListenStream=(?:\[(.+)\]|([^:\n]+)):(\d+)$", _read(path), re.M) if _ours(path) else None
    return (m[1] or m[2], int(m[3])) if m else None


def place(bind, port=None, *, unit_dir=None, systemctl=None):
    """앞문을 놓고 켠다 → 한 일의 목록(이미 그대로 켜져 있으면 빈 목록). 못 하면 놓던 것을 걷고 `Failed`. 부팅 뒤에도 서려면 그 사용자의 linger 가
    켜져 있어야 한다(`seat.py facts` 가 본다)."""
    ctl, d = systemctl or _systemctl, _dir(unit_dir)
    want = texts(bind, port)
    if not here(bind):
        raise Failed(f"이 PC 에 {address(bind)} 이 없다 — 앞문은 그 주소를 가진 PC 에 놓는다(WireGuard 가 내려가 있으면 먼저 올린다)")
    if strange := _strangers(d):
        raise Failed(f"{d} 에 같은 이름의 다른 유닛이 있다 — {', '.join(strange)}. 덮지 않는다")
    socks = [n for n in want if n.endswith(".socket")]
    if all(_read(os.path.join(d, n)) == t for n, t in want.items()):
        if all(ctl(["is-active", n])[1] == "active" and ctl(["is-enabled", n])[1] == "enabled" for n in socks):
            return []
    done = drop(unit_dir=unit_dir, systemctl=ctl)       # 묶인 소켓은 글만 바꿔서는 안 옮겨 간다
    try:
        os.makedirs(d, exist_ok=True)
        for n, text in want.items():
            fd, tmp = tempfile.mkstemp(prefix=f".{n}.", dir=d)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            os.chmod(tmp, 0o644)
            os.replace(tmp, os.path.join(d, n))
            done.append(f"썼다 {n}")
        for args in (["daemon-reload"], ["enable", "--now", *socks]):
            rc, said = ctl(args)
            if rc:
                raise Failed(f"systemctl --user {' '.join(args)} 가 졌다(rc={rc}) — {said[-300:]}")
        if dead := [n for n in socks if ctl(["is-active", n])[1] != "active"]:
            raise Failed(f"켰는데 안 듣는다 — {', '.join(dead)}. systemctl --user status {dead[0]} 로 본다")
    except (Failed, OSError, subprocess.SubprocessError) as e:
        why = str(e)
        try:
            drop(unit_dir=unit_dir, systemctl=ctl)
        except Failed as left:
            why += f". 걷다가도 졌다: {left}"
        raise Failed(why) from e
    return [*done, f"켰다 {', '.join(socks)}"]


def drop(*, unit_dir=None, systemctl=None):
    """앞문을 끄고 걷는다 → 한 일의 목록(없었으면 빈 목록이고 systemd 도 안 부른다). 남의 같은 이름 유닛은 안 건드린다. 아직 듣고 있으면 `Failed`."""
    ctl, d = systemctl or _systemctl, _dir(unit_dir)
    mine = [n for n in names() if _ours(os.path.join(d, n))]
    links = [p for n in names() if _ours(os.path.join(d, n)) is not False for p in glob.glob(os.path.join(glob.escape(d), "*.wants", n))]
    if not mine and not links:
        return []
    try:
        for n in sorted(mine, key=lambda n: n.endswith(".service")):       # 소켓부터 — 서비스를 먼저 끄면 온 연결이 다시 띄운다
            ctl(["disable", "--now", n] if n.endswith(".socket") else ["stop", n])
        for path in [*links, *(os.path.join(d, n) for n in mine)]:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(path)
        ctl(["daemon-reload"])
        ctl(["reset-failed", *mine])                   # 실패로 남은 이름까지 — 없으면 0 이 아닌데 그대로 됐다
        live = [n for n in mine if ctl(["is-active", n])[1] in ("active", "activating", "reloading", "deactivating")]
    except (OSError, subprocess.SubprocessError) as e:
        raise Failed(f"앞문을 못 걷었다 — {e}") from e
    if live:
        raise Failed(f"앞문이 아직 돈다 — {', '.join(live)}")
    return [f"걷었다 {n}" for n in mine]
