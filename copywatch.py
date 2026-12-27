#!/usr/bin/env python3
"""copywatch — 사본 PC 에서 관제소가 사라졌는지 보고 폰에 알린다(이슈 #20676 판 8).

    copywatch.py --check                 # 타이머가 5분마다 부른다. 사라졌으면 한 번 알리고, 돌아오면 풀렸다고 한 번 알린다
    console-copy --watch on|off|status   # 타이머를 깔고 걷고 지금을 본다(사본 PC 에서 친다)

관제소가 죽으면 관제소의 알림도 함께 죽는다. 그래서 여기는 관제소의 모듈과 DB 를 안 쓴다: 이 파일과 곁의 `console-copy`, 사본에 놓인 비밀값,
Python 3.11 만으로 돈다. 사본이 `LATE_SEC` 넘게 안 왔고 **그리고** 관제소가 어느 자리로도 답하지 않을 때만 사라진 것이다.
사본만 늦은 것은 관제소가 스스로 알린다. 보내기에 지면 적지 않으므로 다음 회차가 다시 보낸다."""
import http.client
import importlib.machinery
import importlib.util
import json
import os
import pwd
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request

LATE_SEC = 15 * 60
DOOR_SEC = 8
UNIT = "watchdog-copywatch"
TAG = "console-gone"
PUSH = "/api/v2/messaging/web-push/send"
SAYS = {"hub": "이 PC 가 관제소다 — 볼 것이 없다", "fresh": "사본이 제때 온다", "late": "사본은 늦었지만 관제소는 답한다 — 알리지 않는다",
        "gone": "사본이 안 오고 관제소도 답하지 않는다", "blind": "사본이 안 오고, 관제소의 주소를 몰라 답하는지 못 봤다"}


def _own(path):
    """시험이 이 사용자의 진짜 홈에 쓰려 하면 던진다."""
    if os.environ.get("PYTEST_CURRENT_TEST") and os.path.realpath(path).startswith(os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir) + "/"):
        raise RuntimeError(f"시험 안에서 이 PC 의 홈({path})에 쓰려 했다")
    return path


def _home(*parts):
    return os.path.join(os.path.expanduser("~"), *parts)


def _wd(*parts):
    return os.path.join(os.environ.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog"), *parts)


def _state_path():
    return _own(_home(".local", "share", "watchdog-pc", "copywatch.json"))


def _json(path):
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def site(root):
    """사본에 놓인 사이트 설정. 그 PC 만의 값(`site.local.toml`)을 덮는다. 못 읽으면 빈 사전."""
    def over(a, b):
        return {**a, **{k: over(a[k], v) if isinstance(v, dict) and isinstance(a.get(k), dict) else v for k, v in b.items()}}
    out = {}
    for n in ("site.toml", "site.local.toml"):
        try:
            with open(os.path.join(root, "secrets", n), "rb") as f:
                out = over(out, tomllib.load(f))
        except (OSError, ValueError):
            continue
    return out


# ── 재기 ────────────────────────────────────────────────────────────────────

def doors(conf):
    """관제소를 두드려 볼 자리들 — 다리의 소켓, 직접 주소, 앞문의 주소."""
    c, out = conf.get("console") or {}, []
    sock = _wd("run", "console.sock")
    if os.path.exists(sock):
        out.append(("unix", sock))
    port = c.get("port") or 8097
    if c.get("bind") and c["bind"] not in ("127.0.0.1", "::1", "localhost", "0.0.0.0", "::"):
        out.append(("tcp", c["bind"], port))
    u = urllib.parse.urlsplit(str(c.get("redirect") or ""))
    if u.hostname:
        out.append(("tcp", u.hostname, u.port or 443))
    return out


class _Conn(http.client.HTTPSConnection):
    def __init__(self, door, tls):
        ctx = ssl._create_unverified_context()          # 누구인지가 아니라 답하는지를 본다. 보내는 비밀도 없다
        super().__init__("localhost" if door[0] == "unix" else door[1], None if door[0] == "unix" else door[2], timeout=DOOR_SEC, context=ctx)
        self.door, self.tls = door, tls

    def connect(self):
        if self.door[0] == "unix":
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.settimeout(DOOR_SEC)
            self.sock.connect(self.door[1])
        else:
            self.sock = socket.create_connection(self.door[1:], DOOR_SEC)
        if self.tls:
            self.sock = self._context.wrap_socket(self.sock, server_hostname=None)


def answers(door):
    """HTTP 로 무엇이든 답하나. 붙기만 하고 말이 없는 것은 답이 아니다."""
    for tls in (True, False):
        conn = _Conn(door, tls)
        try:
            conn.request("GET", "/")
            conn.getresponse()
            return True
        except (OSError, http.client.HTTPException):
            continue
        finally:
            conn.close()
    return False


def judge(root, now=None):
    """`(꼴, 사본이 마지막으로 온 때나 None)`. 꼴은 `SAYS` 의 이름이다."""
    if _json(_wd("owner.json")).get("here") is True:
        return "hub", None
    now, at = time.time() if now is None else now, _json(os.path.join(root, "manifest.json")).get("at")
    at = at if isinstance(at, (int, float)) else None
    if at is not None and now - at <= LATE_SEC:
        return "fresh", at
    where = doors(site(root))
    return ("late" if any(map(answers, where)) else "gone" if where else "blind"), at


# ── 알리기 ──────────────────────────────────────────────────────────────────

class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_a, **_k):
        return None                                     # 토큰 머리가 다른 호스트로 넘어가지 않게


def push(root, title, body):
    """웹 푸시 한 건 → 못 보낸 까닭, 보냈으면 빈 글. 까닭에 주소와 토큰을 안 싣는다."""
    c = (site(root).get("plugins") or {}).get("webpush") or {}
    if lost := [k for k in ("server", "edge_app_id", "web_app_id") if not c.get(k)]:
        return f"사본의 사이트 설정에 웹 푸시의 {', '.join(lost)} 이 없다"
    try:
        with open(os.path.join(root, "secrets", "webpush-token"), encoding="utf-8") as f:
            token = f.read().strip()
    except OSError:
        token = ""
    if not token:
        return "사본에 웹 푸시 토큰이 없다"
    data = {"edgeAppId": c["edge_app_id"], "webAppId": c["web_app_id"], "ttl": 86400, "urgency": "high", "notification": {"title": title, "body": body, "tag": TAG}}
    try:
        req = urllib.request.Request(str(c["server"]).rstrip("/") + PUSH, json.dumps(data, ensure_ascii=False).encode(), method="POST",
                                     headers={"X-ESQ-Api-Token": token, "Content-Type": "application/json", "Accept": "application/json"})
        with urllib.request.build_opener(_Stay()).open(req, timeout=10) as r:
            return "" if 200 <= r.status < 300 else f"상태 {r.status}"
    except urllib.error.HTTPError as e:
        return f"상태 {e.code}"
    except (OSError, http.client.HTTPException, ValueError) as e:
        return f"보내지 못했다({type(e).__name__})"


def _kit():
    """되살리는 프로그램 — 사본에서는 곁의 `console-copy`, 저장소에서는 `consolecopy_restore`."""
    here = os.path.dirname(os.path.realpath(__file__))
    path = next(p for p in (os.path.join(here, n) for n in ("console-copy", "consolecopy_restore.py")) if os.path.isfile(p))
    loader = importlib.machinery.SourceFileLoader("_copy_kit", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("_copy_kit", loader))
    loader.exec_module(mod)
    return mod


def folder(root):
    """`bin/console-move` 를 칠 관제소 폴더. 이 PC 에 놓인 코드가 있으면 그것, 없으면 사본의 커밋에서 푼다. 못 풀면 빈 글."""
    code = _home(".local", "share", "watchdog-pc", "code")
    if all(os.path.isfile(os.path.join(code, n)) for n in ("fromcopy.py", "bin/console-move")):
        return code
    kit = _kit()
    try:
        return kit.unpack(root, _own(_home(".local", "share", "watchdog-pc", "from-copy")))
    except (kit.Refused, OSError):
        return ""


def _when(at):
    return time.strftime("%m-%d %H:%M", time.localtime(at)) if at else "모름"


def check(root, now=None):
    """한 회차 → `(꼴, 한 줄)`. 사라진 것은 한 번, 풀린 것도 한 번 알린다."""
    now = time.time() if now is None else now
    case, at = judge(root, now)
    st, gone = _json(_state_path()), case in ("gone", "blind")
    told, why = st.get("told"), ""
    if gone and not told:
        where = folder(root)
        how = (f"이 PC({socket.gethostname()})에서 사본으로 켠다: cd {where} && python3 bin/console-move --from-copy" if where
               else f"이 PC({socket.gethostname()})의 사본에서 관제소 코드를 못 풀었다. console-copy --list 로 사본을 본다. 명령은 관제소 디렉터리의 bin/console-move --from-copy 다")
        why = push(root, "관제소가 답하지 않는다", f"{SAYS[case]}. 마지막 사본 {_when(at)}. {how}")
        told = None if why else now
    elif told and not gone:
        why = "" if case == "hub" else push(root, "관제소가 다시 답한다" if case == "late" else "관제소의 사본이 다시 온다", f"{_when(told)} 에 알린 것이 풀렸다. {SAYS[case]}.")
        told = told if why else None
    _write(_state_path(), json.dumps({"told": told, "case": case, "at": now, "why": why}, ensure_ascii=False))
    return case, SAYS[case] + (f" · 알림을 못 보냈다: {why}" if why else "")


# ── 타이머 ──────────────────────────────────────────────────────────────────

def _systemctl(*args):
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise RuntimeError("시험 안에서 이 PC 의 systemd 를 부르려 했다")
    env = {"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", **os.environ, "LC_ALL": "C"}
    p = subprocess.run(["systemctl", "--user", *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, env=env)
    return p.returncode, (p.stdout or p.stderr).strip()


def _unit(kind):
    return _own(_home(".config", "systemd", "user", f"{UNIT}.{kind}"))


def watch(root, word):
    """`on` · `off` · `status` → 종료코드."""
    if word == "on":
        me = os.path.join(os.path.realpath(root), "bin", "copywatch.py")
        if not os.path.isfile(me):
            print("사본에 copywatch.py 가 없다 — 관제소가 사본을 한 번 더 보낸 뒤 다시 한다", file=sys.stderr)
            return 2
        if set(me) & set(' "\'\\%$'):
            print(f"유닛에 적을 수 없는 자리다: {me}", file=sys.stderr)
            return 2
        _write(_unit("service"), f"[Unit]\nDescription=관제소가 사라졌는지 본다\n\n[Service]\nType=oneshot\nExecStart={sys.executable} {me} --check\n")
        _write(_unit("timer"), "[Unit]\nDescription=관제소가 사라졌는지 5분마다 본다\n\n[Timer]\nOnCalendar=*:0/5\nAccuracySec=30\n\n[Install]\nWantedBy=timers.target\n")
        for args in (("daemon-reload",), ("enable", "--now", f"{UNIT}.timer")):
            rc, said = _systemctl(*args)
            if rc:
                print(f"못 했다: systemctl --user {' '.join(args)} — {said[-200:]}", file=sys.stderr)
                return 1
        print(f"깔았다: {UNIT}.timer — 5분마다 본다")
    elif word == "off":
        if os.path.exists(_unit("timer")):
            rc, said = _systemctl("disable", "--now", f"{UNIT}.timer")
            if rc:
                print(f"못 했다: {said[-200:]}", file=sys.stderr)
                return 1
        for p in (_unit("timer"), _unit("service"), _state_path()):
            if os.path.exists(p):
                os.unlink(p)
        _systemctl("daemon-reload")
        print("걷었다")
        return 0
    on = os.path.exists(_unit("timer")) and _systemctl("is-active", f"{UNIT}.timer")[1] == "active"
    case, at = judge(root)
    st = _json(_state_path())
    print(f"감시: {'켜짐' if on else '꺼짐'} · 마지막 사본 {_when(at)} · {SAYS[case]}")
    if st:
        print(f"마지막 회차 {_when(st.get('at'))}" + (f" · {_when(st['told'])} 에 알렸다" if st.get("told") else "") + (f" · 알림을 못 보냈다: {st['why']}" if st.get("why") else ""))
    return 0 if on else 1


def main(argv):
    if argv != ["--check"]:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    print(check(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))[1])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
