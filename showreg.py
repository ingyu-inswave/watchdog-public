"""세션이 보여 줄 것의 등록부 — `show` 표와 허용 자리 검사(이슈 #20059 판 2, 설계 4.2).

`watchdog show <폴더 | HTML·md 파일 | 주소>` 가 여기서 열쇠를 받고, 콘솔의 `/show/<열쇠>/` 가 열쇠로 대상을 찾는다.
이 모듈이 **어떤 폴더·파일을 관제소 주소로 내놓아도 되는가**의 경계다.

허용 자리는 넷이다 — (가) 등록된 저장소와 그 워크트리 아래, (나) 잡 작업 폴더 `JOBS_ROOT/<잡>/<하위>`(끝난 잡이
옮겨지는 `JOBS_ARCHIVE_ROOT` 도), (다) 증거 자리 `PROOF_ROOT/<자리>` 아래, (라) 리포트 서빙 자리 `SERVED_ROOT` 와 그 아래.
경로는 `/` 부터 조각마다 `lstat` 으로 걸으며 잰다. 허용 자리 뿌리에 닿기 **전**의 링크는 풀고(`~/.claude` 가 다른 디스크를
가리켜도 된다), 닿은 **뒤**의 링크·비밀 이름(`fileview.is_secret`)·`.git` 조각은 거절한다. 링크를 풀어 뿌리 가운데로 뛰어든
경로는 뿌리를 지나지 않았으니 「허용한 자리 밖」이다. 자리가 겹치면(워크트리가 저장소 안, 잡 자리가 `~/.claude` 체크아웃 안)
가장 깊이 닿은 뿌리를 잰다. 잡 자리·증거 자리의 뿌리 자체(`JOBS_ROOT`·`PROOF_ROOT`)는 체크아웃 안에 있어도 자리 밖으로
끊는다 — `~/.claude` 가 체크아웃이라 그대로 두면 모든 잡 폴더가 한 번에 열린다.

열쇠는 임의 값 128비트(16진 32자)다. 같은 대상이면 있던 열쇠를 돌려주고, 30일 동안 안 연 행은 지운다.
모듈 값(`JOBS_ROOT` 등)은 부를 때 읽는다 — 시험이 갈아 끼운다. 잡 자리 둘은 계정 문맥(`claudedirs.account`)이 있으면
그 설정 자리 아래 `jobs`·`jobs-archive` 이고(이슈 #20357, `claude_run.jobs_dir` 와 같은 순서), 없을 때 모듈 값이다.
"""
import collections
import datetime
import glob
import http.client
import ipaddress
import os
import re
import secrets
import socket
import sqlite3
import ssl
import stat
import sys
import threading
import time
import urllib.parse

import claudedirs
import codeopen
import config
import fileview
import relayproto
import showkept
import teamapi
import tracker
import wdhome

JOBS_ROOT = os.path.expanduser("~/.claude/jobs")
JOBS_ARCHIVE_ROOT = os.path.expanduser("~/.claude/jobs-archive")


def _job_roots():
    """(잡 자리, 끝난 잡 자리) 실제 경로 — 계정 문맥 `claudedirs.sub` 가 먼저, 없으면 모듈 값."""
    return (os.path.realpath(claudedirs.sub("jobs") or JOBS_ROOT),
            os.path.realpath(claudedirs.sub("jobs-archive") or JOBS_ARCHIVE_ROOT))
# `diff-report/proof.py` 의 PROOF_ROOT 와 같은 값이다(같은 환경변수가 앞선다).
PROOF_ROOT = os.environ.get("SESSION_PROOF_ROOT") or os.path.join(os.path.expanduser("~"), ".cache", "session-proof")
SERVED_ROOT = wdhome.path("diff-report", "served")
PURGE_DAYS = 30
KEY_RE = re.compile(r"[0-9a-f]{32}")
FILE_EXTS = (".html", ".htm", ".md", ".markdown")       # md 는 `showroute` 가 렌더해 낸다(이슈 #20180)
TOUCH_GAP_SEC = 60
SHARE_PATH_MAX = 300        # 포털이 받는 첫 경로의 길이 — `server/share.py` 의 PATH_MAX 와 같은 값(서버 모듈을 싣지 않는다)
SHARE_NAME_MAX = 40
CACHE_SEC = 10
_CACHE_MAX = 1024           # 넘으면 지난 항목을 쓸어 낸다 — 없는 열쇠 찌르기로 캐시가 끝없이 자라지 않게

_cache = {}                 # 열쇠 → (만료 monotonic, 행 dict 또는 None)
_live = {}                  # 열쇠 → (만료 monotonic, `check_live` 까닭) — `check_live_cached`
_probed = {}                # 열쇠 → 관제소가 아니라고 다시 잰 리슨 pid — `check_live` 가 한 pid 를 두 번 묻지 않게
_cache_lock = threading.Lock()

_FMT = "%Y-%m-%dT%H:%M:%S"
_PLACES = "등록된 저장소·워크트리, 잡 작업 폴더(claude 설정 자리의 jobs/<잡>/ 아래), 증거 자리, 리포트 서빙 자리 아래만 받는다"


class Refused(Exception):
    """등록을 거절한다 — 메시지가 사람에게 보일 한국어 까닭이다."""


# ── 허용 자리 ───────────────────────────────────────────────────────────────

def checkout_roots():
    """등록된 저장소(`config.MERGE_REPOS`)마다 그 실제 경로와 워크트리 경로들(실제 경로) — 등록 순, 겹침 없이."""
    out = []
    for spec in list(config.MERGE_REPOS.values()):
        path = (spec or {}).get("path")
        if not path:
            continue
        path = os.path.expanduser(path)
        for p in [path] + [wt for wt, _branch in codeopen._porcelain(path)]:
            real = os.path.realpath(p)
            if real not in out:
                out.append(real)
    return out


def _walk(path):
    """`path` 를 `/` 부터 걸어 (실제 경로, 자리 종류, 뿌리 아래 조각 [(실제 경로, lstat, 링크인가)]) → 거절이면 `Refused`.
    자리 종류는 checkout·job·proof·served, 어느 자리에도 닿지 않았으면 None."""
    if not isinstance(path, str) or not path or "\0" in path or not os.path.isabs(path):
        raise Refused(f"절대 경로가 아니다: {path!r}")
    checkouts = set(checkout_roots())
    jobs = set(_job_roots())
    proof = os.path.realpath(PROOF_ROOT)
    served = os.path.realpath(SERVED_ROOT)
    cur, area, trail = "/", None, []
    for part in os.path.normpath(path).split("/"):
        if not part:
            continue
        nxt = os.path.join(cur, part)
        try:
            st = os.lstat(nxt)
        except OSError:
            raise Refused(f"없는 경로다: {path}") from None
        link = stat.S_ISLNK(st.st_mode)
        cur = os.path.realpath(nxt) if link else nxt
        if cur in checkouts:
            area, trail = "checkout", []
        elif os.path.dirname(cur) in jobs:
            area, trail = "job", []
        elif os.path.dirname(cur) == proof:
            area, trail = "proof", []
        elif cur == served:
            area, trail = "served", []
        elif cur in jobs or cur == proof:
            area, trail = None, []           # 잡 자리·증거 자리 뿌리 — 체크아웃 안이어도 여기서 끊는다
        elif area:
            trail.append((nxt, st, link))
    if area is None:
        if cur in jobs or cur == proof:
            raise Refused(f"뿌리는 열지 않는다: {path} — 그 아래 폴더를 준다")
        raise Refused(f"허용한 자리 밖이다: {path} — {_PLACES}")
    paths, names = fileview._secret_paths(), fileview.secret_names()
    for i, (p, st, link) in enumerate(trail):
        if link:
            raise Refused(f"심링크가 낀 경로는 받지 않는다: {p}")
        if os.path.basename(p) == ".git":
            raise Refused(f".git 아래는 받지 않는다: {path}")
        if fileview.is_secret(p, st, paths=paths, names=names, top=i == 0):
            raise Refused(f"비밀 자리로 보이는 이름이라 받지 않는다: {p}")
    return cur, area, trail


def check_folder(path):
    """보여 줄 폴더 → 실제 경로. 체크아웃 뿌리·잡 뿌리·홈 자체는 거절(그 아래만)."""
    real, area, trail = _walk(path)
    if real == os.path.realpath(os.path.expanduser("~")) or (not trail and area in ("checkout", "job")):
        raise Refused(f"뿌리는 열지 않는다: {path} — 그 아래 폴더를 준다")
    if not stat.S_ISDIR(os.lstat(real).st_mode):
        raise Refused(f"폴더가 아니다: {path}")
    return real


def check_file(path):
    """보여 줄 HTML·md 파일 → 실제 경로. 허용 뿌리 바로 아래 파일도 받는다. 확장자는 `FILE_EXTS` 만."""
    real, _area, trail = _walk(path)
    if not trail or not stat.S_ISREG(os.lstat(real).st_mode):
        raise Refused(f"파일이 아니다: {path}")
    if not real.lower().endswith(FILE_EXTS):
        raise Refused(f"HTML·md 파일(.html·.htm·.md·.markdown)만 받는다: {path}")
    return real


# ── 주소(포트) 대상 ──────────────────────────────────────────────────────────
# 이 머신에서 내 계정의 프로세스가 듣는 포트만 받고, 그 프로세스의 작업 폴더를 적어 둔다 — 문서를 열 때마다 대조해
# 다른 폴더의 프로그램이 포트를 물려받았으면 닫는다(설계 4.2 「주소」). 관제소·사본 콘솔·팀 포털은 포트 목록만으로
# 못 가르므로 등록할 때 한 번 물어 본다.

Listener = collections.namedtuple("Listener", "uid pid cwd")
CONSOLE_MARKER = b"data-fresh-boot="     # 콘솔·사본 콘솔의 모든 화면(404 포함) `<body>` 표지 — `ui.py` 신선도 속성
SERVER_NAME_PORTAL = "watchdog-server"   # 팀 포털 `server/app.py` 의 SERVER_NAME — 서버 모듈을 import 하지 않는다(경계)
PROBE_PATH = "/__show_probe__"
PROBE_SEC = 3
PROBE_READ = 64 * 1024
_TCP_LISTEN = "0A"


def _listen_lines(port):
    """`/proc/net/tcp`·`tcp6` 에서 LISTEN 이고 지역 포트가 `port` 인 줄 → [(uid, inode, 지역 주소)]."""
    out = []
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(name, encoding="ascii") as f:
                lines = f.read().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            cols = line.split()
            # sl local_address rem_address st tx:rx tr:when retrnsmt uid timeout inode …
            if len(cols) < 10 or cols[3] != _TCP_LISTEN:
                continue
            try:
                addr, _sep, hport = cols[1].partition(":")
                if int(hport, 16) == port:
                    out.append((int(cols[7]), cols[9], _proc_addr(addr)))
            except (IndexError, ValueError):
                continue
    return out


def _proc_addr(hexaddr):
    """`/proc/net/tcp*` 의 지역 주소 16진 글 → `ipaddress` 주소. 4바이트 낱말마다 호스트 바이트 차례(리틀 엔디언)다."""
    raw = bytes.fromhex(hexaddr)
    return ipaddress.ip_address(b"".join(raw[i:i + 4][::-1] for i in range(0, len(raw), 4)))


def _is_loopback(addr):
    return addr.is_loopback or bool(getattr(addr, "ipv4_mapped", None) and addr.ipv4_mapped.is_loopback)


def loopback_only(port):
    """`port` 에서 듣는 소켓이 있고 모두 루프백(127.x·::1)에만 묶였나 — 그러면 사내 링크(302)가 다른 기기에서 안 열린다."""
    lines = _listen_lines(port)
    return bool(lines) and all(_is_loopback(a) for _u, _i, a in lines)


def loopback_host(host):
    """`host` 가 루프백인가 — 주소 글이면 그 주소, 이름이면 풀린 주소(이 머신 것)가 모두 루프백(`localhost`, 머신 이름 →
    127.0.1.1). 사내 302 가 이 주소로 가면 VPN 폰·다른 PC 는 제 루프백으로 간다."""
    try:
        return _is_loopback(ipaddress.ip_address(host))
    except ValueError:
        pass
    if host.lower().rstrip(".") == "localhost" or host.lower().rstrip(".").endswith(".localhost"):
        return True
    addrs = local_addrs(host)
    return bool(addrs) and all(_is_loopback(ipaddress.ip_address(a.split("%", 1)[0])) for a in addrs)


def _socket_pid(uid, inode):
    """소켓 inode 를 쥔 프로세스 pid 또는 0 — `uid` 의 프로세스만 훑는다(남의 fd 는 어차피 못 읽는다)."""
    want = f"socket:[{inode}]"
    for proc in glob.glob("/proc/[0-9]*"):
        try:
            if os.stat(proc).st_uid != uid:
                continue
            fds = os.listdir(f"{proc}/fd")
        except OSError:
            continue
        for fd in fds:
            try:
                if os.readlink(f"{proc}/fd/{fd}") == want:
                    return int(os.path.basename(proc))
            except OSError:
                continue
    return 0


def listener(port):
    """`port` 에서 듣는 소켓의 (uid, pid, 작업 폴더) 또는 None. 내 계정 밖이라 pid 를 못 찾으면 `Listener(uid, 0, "")`."""
    lines = _listen_lines(port)
    if not lines:
        return None
    for uid, inode, _addr in lines:
        pid = _socket_pid(uid, inode)
        if pid:
            try:
                return Listener(uid, pid, os.readlink(f"/proc/{pid}/cwd"))
            except OSError:
                continue
    return Listener(lines[0][0], 0, "")


def local_addrs(host):
    """`host` 를 한 번 풀어 나온 주소(IP 글자) 목록 — **모두** 이 머신에서 bind 될 때만, 아니면(하나라도 바깥·실패·예외) 빈 목록.
    대리는 이 목록의 IP 로 직접 잇는다(`showproxy._connect`) — 잰 주소와 잇는 주소가 같아야 DNS 재바인딩이 끼지 못한다."""
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError, ValueError):
        return []
    out = []
    for family, _type, _proto, _canon, addr in infos:
        if family not in (socket.AF_INET, socket.AF_INET6):
            return []
        try:
            with socket.socket(family, socket.SOCK_STREAM) as s:
                s.bind((addr[0], 0) if family == socket.AF_INET else (addr[0], 0, *addr[2:]))
        except OSError:
            return []
        if addr[0] not in out:
            out.append(addr[0])
    return out


def local_host(host):
    """`host` 가 이 머신의 주소인가 — 풀린 주소가 하나 이상이고 **모두** 이 머신에서 bind 되어야 그렇다(`local_addrs`).
    하나라도 바깥이면 거절한다 — 등록 뒤 대리·302 가 이름을 다시 풀 때 바깥 주소(여러 A 레코드·DNS 재바인딩)로 갈 수 있다."""
    return bool(local_addrs(host))


def _origin_port(origin):
    try:
        p = urllib.parse.urlsplit(origin)
        return p.port or {"http": 80, "https": 443}.get(p.scheme)
    except ValueError:
        return None


def refused_ports():
    """열지 않는 포트 — 관제소(`CONSOLE_PORT`)와 사내 전용 origin(code-server·웹 터미널)의 포트, `PREVIEW_PORT` 는 뺀다
    (미리보기 서버는 보여 줄 대상이다). 웹 터미널 주소는 콘솔이 import 때 걸어 둔다 — 여기서 콘솔을 import 하지 않는다(고리)."""
    out = {config.CONSOLE_PORT}
    for o in config.internal_only_origins():
        port = _origin_port(o)
        if port:
            out.add(port)
    out.discard(config.PREVIEW_PORT)
    return out


def _probe_once(scheme, host, port):
    """`GET PROBE_PATH` 한 번 → (상태, 머리 dict(소문자), 본문 앞 `PROBE_READ`). 따라가지 않는다."""
    if scheme == "https":
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE           # 이 머신의 서버다 — 사설 인증서도 묻는다
        conn = http.client.HTTPSConnection(host, port, timeout=PROBE_SEC, context=ctx)
    else:
        conn = http.client.HTTPConnection(host, port, timeout=PROBE_SEC)
    try:
        conn.request("GET", PROBE_PATH, headers={"Accept-Encoding": "identity"})
        resp = conn.getresponse()
        heads = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, heads, resp.read(PROBE_READ)
    finally:
        conn.close()


UNSURE = "관제소인지 확인하지 못했다"


def probe_is_console(origin):
    """`origin` 의 서버가 관제소(사본 콘솔 포함)나 팀 포털인가 — 등록할 때, 그리고 리슨 pid 가 바뀌면(`check_live`) 묻는다.
    연결 거절은 False(듣는 서버가 있는지는 `listener` 몫). 평문이 308 로 이 머신·같은 포트의 `https://` 를 주면(관제소
    `tlsserve`) 그곳을 한 번 더 묻는다. **모르면 `Refused(UNSURE)`** — 시간 초과·TLS 오류·꼴 깨진 답·따라가지 못하는
    https 308(https 로만 듣는 사본 콘솔이 이렇게 보인다). False 로 두면 거르기가 열린 채 지나간다(판 2 Task 11)."""
    try:
        p = urllib.parse.urlsplit(origin)
        scheme, host, port = p.scheme, p.hostname, p.port
        if not host or not port:
            raise Refused(f"{UNSURE}: 주소 꼴이 아니다 {origin!r}")
        status, heads, body = _probe_once(scheme, host, port)
        loc = heads.get("location", "")
        if scheme == "http" and status == 308 and loc.lower().startswith("https://"):
            q = urllib.parse.urlsplit(loc)
            # 관제소 `tlsserve` 는 제 바인드 주소·같은 포트로 돌려보낸다 — 그 밖(다른 포트·이 머신 밖)은 따라가지 않는다
            if q.port != port or not q.hostname or not local_host(q.hostname):
                raise Refused(f"{UNSURE}: 평문 요청을 다른 곳의 https 로 돌려보낸다")
            status, heads, body = _probe_once("https", q.hostname or host, port)
    except ConnectionRefusedError:
        return False
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise Refused(f"{UNSURE}: {type(e).__name__}") from None
    # 문이 선 관제소는 화면 대신 401 이나 503 을 낸다(이슈 #20757) — 본문에 표지가 없으니 문의 머리로 안다. 문을 끄면 이 등록으로 화면이 샌다
    return heads.get("server", "").startswith(SERVER_NAME_PORTAL) or "x-watchdog-door" in heads or CONSOLE_MARKER in body


def _origin(url):
    """주소 → 등록하는 글자 `scheme://호스트(소문자):포트`. 꼴이 아니면 빈 글."""
    try:
        p = urllib.parse.urlsplit((url or "").strip())
        scheme, host, port = p.scheme.lower(), (p.hostname or "").lower(), p.port
    except ValueError:
        return ""
    if scheme not in ("http", "https") or not host or not port:
        return ""
    return f"{scheme}://[{host}]:{port}" if ":" in host else f"{scheme}://{host}:{port}"


def check_port(url):
    """주소 대상 → (target, workdir, pid). 먼저 걸린 것이 까닭이다. target 은 `scheme://호스트(소문자):포트`, pid 는 관제소가
    아니라고 잰 그 리슨 프로세스(`check_live` 가 바뀌었는지 본다)."""
    target = _origin(url)
    p = urllib.parse.urlsplit(target)
    host, port = p.hostname, p.port
    if not target:
        raise Refused(f"주소 꼴이 아니다: {url!r} — http(s)://호스트:포트/경로")
    if not local_host(host):
        raise Refused(f"이 머신의 주소가 아니다: {host}")
    if port in refused_ports():
        raise Refused("관제소·code-server·웹 터미널은 열지 않는다")
    who = listener(port)
    if who is None:
        raise Refused(f"{port} 에서 듣는 서버가 없다")
    if who.uid != os.getuid():
        raise Refused("내 계정의 프로세스가 아니다")
    if not who.cwd:
        # 작업 폴더가 비면 열 때의 대조(`check_live`)가 다른 프로그램을 못 가른다 — 받지 않는다
        raise Refused(f"{port} 를 쥔 프로세스의 작업 폴더를 읽지 못했다")
    if probe_is_console(target):
        raise Refused("관제소(사본 포함)·팀 포털은 열지 않는다")
    return target, who.cwd, who.pid


_SUB_RAW = re.compile(r'[^!-~]|["<>`]')        # 주소에 맨 글자로 못 두는 것 — 퍼센트 글자로 바꾼다(있던 `%` 는 그대로)


def url_sub(url):
    """등록 주소의 경로(앞 `/` 뗌)와 질의 — 포트 행의 `sub` 이자 `public_url(row, sub)` 에 주는 값. 한글·빈칸·제어 문자는
    브라우저처럼 퍼센트 글자로 바꾼다 — 화면의 `href`(`ui.addr` 는 제어 문자를 거절한다)와 포털(영문만 받는다)에 그대로 싣는다."""
    p = urllib.parse.urlsplit((url or "").strip())
    sub = p.path.lstrip("/")
    return _SUB_RAW.sub(lambda m: urllib.parse.quote(m.group(), safe="", errors="replace"),
                        f"{sub}?{p.query}" if p.query else sub)


def check_live(row, *, save=None):
    """지금 열어도 되나 — 빈 값이면 된다. 포트: 이름이 이 머신 밖을 가리킴 `far`(등록 뒤 DNS 가 바뀌었다), 듣는 서버 없음
    `down`, 남의 계정이거나 작업 폴더가 바뀜 `moved`, 리슨 pid 가 등록 때와 달라 다시 물었더니 관제소(사본 포함)·팀 포털
    `console`, 그 물음이 답을 못 받음 `unsure`(R-T11-3 — 같은 폴더에서 사본 콘솔을 같은 포트로 띄운 것을 거른다). 관제소가
    아닌 새 pid 는 기억해 다시 묻지 않는다 — 같은 폴더에서 다시 띄운 보통 앱은 열린다. 폴더·파일: 그 자리에 없음 `gone`.

    `save(열쇠, pid)` 는 다시 잰 pid 를 적는 자리다(없으면 표). 작업자 PC 는 DB 를 안 연다.

    다른 PC 의 행이면 그 PC 가 잰 까닭이고, 못 들었으면 `FAR_WHY` 의 낱말이다 — 이 PC 의 같은 경로와 포트는 안 본다."""
    if row.get("pc"):
        return _far_live(row)
    if row.get("kind") == "port":
        try:
            p = urllib.parse.urlsplit(row.get("target") or "")
            port, host = p.port, p.hostname
        except ValueError:
            port, host = None, None
        if not host or not local_host(host):
            return "far"
        who = listener(port) if port else None
        if who is None:
            return "down"
        if who.uid != os.getuid() or who.cwd != (row.get("workdir") or ""):
            return "moved"
        key = row.get("key") or ""
        with _cache_lock:
            known = _probed.get(key)
        if who.pid != (row.get("pid") or 0) and who.pid != known:
            try:
                if probe_is_console(row.get("target") or ""):
                    return "console"
            except Refused:
                return "unsure"
            with _cache_lock:
                _probed[key] = who.pid
            (save or _save_pid)(key, who.pid)
        return ""
    return "" if locate(row) is not None else "gone"


# 다른 PC 의 것을 못 연 까닭 — `check_live` 의 나머지 낱말은 그 PC 가 잰 것이다. `away` PC 나 창구가 안 닿는다(꺼졌는지 지워졌는지 모른다),
# `unkept` 그 PC 에 이 열쇠가 안 적혀 있다, `busy` 닿았는데 자리가 다 찼다, `unread` 닿았는데 못 읽었다.
FAR_WHY = ("away", "unkept", "busy", "unread")
_SEEN_WHY = ("", "far", "down", "moved", "console", "unsure", "gone")
FAR_LIVE_SEC = 2 * PROBE_SEC + 2      # 그 PC 가 새 프로그램이 관제소인지 물어보는 데 걸리는 만큼은 기다린다


def _far_live(row):
    import farside
    try:
        head, _body = farside.ask(row["pc"], "show", {"key": row["key"]}, timeout=FAR_LIVE_SEC)
    except farside.Trouble as e:
        return far_why(e)
    return head.get("why") if head.get("why") in _SEEN_WHY else "unread"


def far_why(e):
    """창구에서 온 `farside.Trouble` → 까닭 낱말."""
    if e.code in ("away", "busy", "far", "down", "moved", "console", "unsure"):
        return e.code
    return {"lost": "gone", "refused": "unkept"}.get(e.code, "unread")


def _save_pid(key, pid):
    """다시 잰 리슨 pid 를 행에 적는다 — 콘솔이 다시 떠도 같은 pid 를 또 묻지 않게. 못 적어도 열기는 그대로다."""
    try:
        conn = tracker.connect()
    except sqlite3.Error:
        return
    try:
        conn.execute("UPDATE show SET pid=? WHERE key=?", (pid, key))
        conn.commit()
    except sqlite3.Error:
        pass
    finally:
        conn.close()


def check_live_cached(row, *, fresh=False):
    """`check_live` 를 열쇠마다 `CACHE_SEC` 초 담아 둔다 — 대리는 요청마다 잰다(딸린 파일마다 `/proc` 을 훑지 않게).
    `fresh` 면 새로 재서 담는다(문서 요청). `forget` 이 지운다."""
    key = row.get("key") or ""
    now = time.monotonic()
    if not fresh:
        with _cache_lock:
            hit = _live.get(key)
        if hit and hit[0] > now:
            return hit[1]
    why = check_live(row)
    if why == "busy":                         # 곧 빈다 — 10초 동안 믿으면 쪽의 나머지 파일이 다 진다
        return why
    with _cache_lock:
        if len(_live) >= _CACHE_MAX:
            for k in [k for k, (exp, _w) in _live.items() if exp <= now]:
                del _live[k]
        _live[key] = (now + CACHE_SEC, why)
    return why


# ── 표 ──────────────────────────────────────────────────────────────────────

def _cutoff(now):
    t = datetime.datetime.fromisoformat(now) - datetime.timedelta(days=PURGE_DAYS)
    return t.strftime(_FMT)


def measure(target):
    """대상을 이 PC 에서 잰다 → `(kind, 유일한 글자, 작업 폴더, pid)`. 거절은 `Refused`. 작업자 PC 도 이 함수로 제 것을 잰다(`showhost.add`)."""
    if target.startswith(("http://", "https://")):
        return ("port", *check_port(target))
    if os.path.isdir(target):
        return "folder", check_folder(target), "", 0
    return "file", check_file(target), "", 0


def purge(conn, now):
    """`last_opened`(없으면 `created`)가 `PURGE_DAYS` 보다 오래된 행을 지운다 → 지운 수. 다른 PC 의 것이면 그 PC 의 열쇠도 거둔다. 내 링크가 쓰는 행은 안 열었어도
    남긴다 — 메뉴에 선 링크가 404 가 되지 않게(이슈 #20434). 이슈 기록이나 결과 리포트가 가리키는 행도 남긴다 — 지난 결정의 시안 주소가 닫히지
    않게(이슈 #20827)."""
    import mylinks              # 늦은 import — mylinks 가 이 모듈을 쓴다(고리)
    keep = sorted(mylinks.show_keys(conn) | _cited(conn, now))
    rows = conn.execute("DELETE FROM show WHERE COALESCE(NULLIF(last_opened,''), created) < ?"
                        f" AND key NOT IN ({','.join('?' * len(keep))}) RETURNING key, pc", (_cutoff(now), *keep)).fetchall()
    conn.commit()
    _take_back(rows)
    return len(rows)


_CITE_RE = re.compile(r"/show/([0-9a-f]{32})/")


def _cited(conn, now):
    """지울 때가 된 행 가운데 이슈 기록이나 그 이슈의 결과 리포트가 주소를 적은 열쇠. 지울 때가 된 행이 없으면 아무것도 안 읽는다."""
    import issue_report
    old = conn.execute("SELECT key, issue FROM show WHERE COALESCE(NULLIF(last_opened,''), created) < ?", (_cutoff(now),)).fetchall()
    if not old:
        return set()
    cited = {k for (text,) in conn.execute("SELECT text FROM issue_log WHERE text LIKE '%/show/%'") for k in _CITE_RE.findall(text)}
    by_issue = {}
    for r in old:
        if r["issue"] is not None and r["key"] not in cited:
            by_issue.setdefault(r["issue"], set()).add(r["key"])
    for iid, keys in by_issue.items():
        for rep in tracker.reports_for(conn, iid):
            try:
                with open(issue_report.path_for(iid, rep["id"]), encoding="utf-8", errors="replace") as f:
                    cited |= keys & set(_CITE_RE.findall(f.read()))
            except OSError:
                continue
    return cited


def _take_back(rows):
    """지운 행 가운데 다른 PC 의 열쇠를 그 PC 에서도 거두게 한다. 뒤에서 하고 져도 둔다 — 행이 없으면 관제소가 그 열쇠를 묻지 않는다."""
    far = [(r["pc"], r["key"]) for r in rows if r["pc"]]

    def run():
        import errand
        for pc, key in far:
            try:
                errand.call(pc, "show_add", {"op": "drop", "key": key})
            except (errand.Refused, errand.Unsure) as e:
                print(f"[show] {pc} 의 열쇠를 못 거뒀다: {e}", file=sys.stderr, flush=True)
    if far:
        threading.Thread(target=run, name="show-drop", daemon=True).start()


def worker_pc(conn, name):
    """등록된 작업자 PC 의 이름인가."""
    import mirror
    import pcs
    row = pcs.get(conn, name) if isinstance(name, str) and mirror._PC.fullmatch(name) else None
    return row is not None and row["ssh"] != "local"


def on_pc(conn, pc, origin):
    """작업자 `pc` 의 포트라고 볼 주소인가 — 「내 PC」라는 글자이거나, 그 PC 가 등록해 둔 것의 호스트다."""
    if not worker_pc(conn, pc):
        return False
    host = urllib.parse.urlsplit(origin).hostname
    return config.says_here(host) or any(urllib.parse.urlsplit(r["target"]).hostname == host for r in
                                         conn.execute("SELECT target FROM show WHERE pc=? AND kind='port'", (pc,)))


UNKNOWN_PC = "부른 명령이 어느 PC 에서 도는지 몰라 등록하지 않았다"


def caller_pc(conn, told, session=""):
    """등록하라고 부른 명령이 있는 PC — 이 PC(관제소)면 빈 글, 모르면 `Refused`. 경로와 포트가 두 PC 에서 같은 글자라, 짐작하면 남의 것이 열린다.

    `told` 는 명령이 댄 제 PC(`config.PC_HEADER` 머리)다: 작업자의 이름, 관제소 PC 면 `-`. 안 댔으면 다른 PC 가 있을 때만 부른 세션
    (`session`, 8자)이 어디 있나로 가린다 — `merge_queue.far_caller` 와 같은 차례다."""
    import dispatch
    import mirror
    import sessguard
    told, session = (told or "").strip(), (session or "").strip().lower()
    if told in (dispatch.CONSOLE_PC, mirror.LOOP):
        return ""
    if told:
        if not worker_pc(conn, told):
            raise Refused(f"{UNKNOWN_PC}(등록 안 된 PC: {told[:40]})")
        return told
    try:
        if not sessguard.has_far():
            return ""
        if pc := sessguard.elsewhere(bg=session):
            return pc
    except sessguard.RegistryError as e:
        raise Refused(f"{UNKNOWN_PC}({e})") from None
    if session and (sessguard.alive_here(bg=session) or dispatch._job_dir_exists(session)):
        return ""
    raise Refused(UNKNOWN_PC)


def _measure_far(conn, pc, target):
    """작업자 `pc` 가 제 것을 재고 열쇠를 적게 한다 → `showhost.add` 의 답과, 바뀐 옛 열쇠들. 표에 있는 대상이면 그 열쇠를 이어 쓰고, 그
    열쇠가 여는 것이 달라졌으면 옛 열쇠가 바뀐 것이 된다."""
    import errand
    guess = _origin(target) if target.startswith(("http://", "https://")) else os.path.normpath(target)
    key, gone = secrets.token_hex(16), []
    for _ in range(3):
        old = find_target(conn, guess, pc) or {"key": "", "workdir": ""}
        try:
            got = errand.call(pc, "show_add", {"op": "add", "key": key, "target": target, "old": old["key"],
                                               "workdir": old["workdir"]})
        except (errand.Refused, errand.Unsure) as e:
            raise Refused(str(e)) from None
        if got["replaced"]:
            gone.append(old["key"])
        there = find_target(conn, got["target"], pc)
        if there is None or there["key"] in (got["key"], old["key"]):
            break
        guess = got["target"]                # 링크를 푼 경로로 이미 있다(또는 막 생겼다) — 그 열쇠로 다시 적는다
    return got, gone


def get(conn, key):
    row = conn.execute("SELECT * FROM show WHERE key=?", (key,)).fetchone()
    return dict(row) if row else None


def find_target(conn, target, pc=""):
    """`pc`(''=관제소 PC)의 대상 글자(`scheme://호스트(소문자):포트` 또는 폴더·파일 경로)로 행 하나 또는 None(이슈 #20059 판 3). 지우기(`purge`)는
    하지 않는다 — 낡은 행은 다음 등록·목록이 지운다. `/offsite/<스킴>/…` 안내 화면과 결정 카드가 이미 등록된 대상인지 본다."""
    row = conn.execute("SELECT * FROM show WHERE pc=? AND target=?", (pc, target)).fetchone()
    return dict(row) if row else None


def register(conn, target, *, issue, title, session, now, pc=""):
    """대상을 등록한다 → (행, 이미 있었나). 같은 대상이면 있던 행(제목·이슈·포트의 첫 경로 `sub` 는 새 값이 있을 때만
    고친다). 열쇠가 바뀌어도 안 준 값은 옛 행에서 이어받는다. 다른 폴더의 프로그램이 물려받은 포트는 잇지 않는다.

    포트는 **같은 대상이고 지금 잰 작업 폴더도 같아야** 있던 행이다(R-T11-1). 폴더가 다르면 다른 프로그램이다 — 옛 행을 끄고
    (`off`, 옛 주소는 없는 주소 — 「물려받으면 닫힌다」) 새 열쇠로 넣고, 돌려주는 행에 `replaced`(옛 열쇠)를 붙인다. 옛 열쇠를 쓰던
    내 링크는 새 열쇠로 옮긴다(이슈 #20434).

    `pc` 는 대상이 있는 PC 다(이슈 #20676, ''=관제소 PC). 다른 PC 의 것은 그 PC 가 재고 열쇠를 적는다(`_measure_far`)."""
    purge(conn, now)
    target = (target or "").strip()
    key, replaced, was = "", [], {}
    if pc:
        got, replaced = _measure_far(conn, pc, target)
        key, kind, norm, workdir, pid = (got[k] for k in ("key", "kind", "target", "workdir", "pid"))
        for gone in replaced:
            row = get(conn, gone)
            if row and (row["kind"] != "port" or row["workdir"] == workdir):
                was = row
            off(conn, gone)
    else:
        kind, norm, workdir, pid = measure(target)
    sub = url_sub(target) if kind == "port" else ""
    title = (title or "").strip()
    old = conn.execute("SELECT key, workdir FROM show WHERE pc=? AND target=?", (pc, norm)).fetchone()
    if old is not None and kind == "port" and old["workdir"] != workdir:
        off(conn, old["key"])
        replaced.append(old["key"])
    cur = conn.execute(
        "INSERT INTO show(key, kind, target, workdir, title, issue, session, created, pid, sub, pc)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
        (key or secrets.token_hex(16), kind, norm, workdir, title or was.get("title") or "",
         was.get("issue") if issue is None else issue, session or "", now, pid, sub or was.get("sub") or "", pc))
    existing = cur.rowcount == 0
    if existing:
        sets, args = [], []
        if title:
            sets.append("title=?")
            args.append(title)
        if issue is not None:
            sets.append("issue=?")
            args.append(issue)
        if sub:
            sets.append("sub=?")
            args.append(sub)
        if kind == "port":
            sets.append("pid=?")              # 방금 관제소가 아니라고 잰 pid
            args.append(pid)
        if sets:
            conn.execute(f"UPDATE show SET {', '.join(sets)} WHERE pc=? AND target=?", (*args, pc, norm))
    conn.commit()
    row = find_target(conn, norm, pc)
    if row is None:
        raise Refused("등록하는 사이에 이 등록이 바뀌었다 — 다시 등록한다")
    if existing:
        forget(row["key"])
    if replaced:
        import mylinks          # 늦은 import(고리)
        try:
            for gone in replaced:
                mylinks.swap_key(conn, gone, row["key"])
        except sqlite3.Error as e:      # 옛 등록은 이미 바뀌고 커밋됐다 — 내 링크의 열쇠 갈이가 막혀도 등록은 성공이다
            print(f"[show] 내 링크의 등록 열쇠를 못 갈았다({e.__class__.__name__}): {e}", file=sys.stderr, flush=True)
        row["replaced"] = replaced[-1]
    return row, existing


INTERNAL_ONLY_MARK = "(사내 전용)"
_CARD_URL = re.compile(r"https?://[^\s<>\"'`]+")
_CARD_SEE = re.compile(r"^\s*볼\s*것\s*(?:\d{1,2})?\s*[:：]\s*(.*?)\s+https?://")
_CARD_TAIL = ".,;)」』"


def card_refusals(conn, text, *, issue, told="", session=""):
    """결정 카드 글 속 「이 머신 포트」 주소를 등록해 본다(설계 4.4) → 못 연 것마다 (주소, 까닭). 빈 목록이면 카드를 받는다.

    ` — ` 로 나뉜 한 칸(배경 칸·볼 것 칸)에 `(사내 전용)` 이 있으면 그 칸의 주소는 건너뛴다. 이미 등록됐고 지금도
    열리는 대상(`check_live` 가 빈 값)은 다시 등록하지 않는다. 행이 있어도 다른 폴더의 서버가 포트를 물려받았거나 꺼졌으면 `register` 로
    다시 잰다 — 물려받은 포트는 새 열쇠가 되고 꺼진 포트는 거절된다. 같은 origin 은 한 번만 잰다. 판정(`config.port_origin`) 밖의 주소(관제소, 바깥, 사내 전용 origin)는 보지 않는다 —
    사내 전용 origin 은 지금처럼 `/offsite/` 안내 화면 몫이다. 볼 것 칸이면 그 라벨을 등록 이름으로 준다.

    `told`·`session` 은 카드를 올린 명령의 PC 와 세션이다(`caller_pc`). 작업자가 올린 카드의 `localhost`·루프백 주소는 그 PC 의 포트이고,
    관제소 자신의 주소(루프백이어도)와 관제소 PC 의 주소로 적은 것은 누가 올렸든 관제소의 것이다."""
    out, seen, pc = [], set(), None
    for seg in (text or "").split(" — "):
        if INTERNAL_ONLY_MARK in seg:
            continue
        m = _CARD_SEE.match(seg)
        label = m.group(1).strip() if m else ""
        for u in _CARD_URL.findall(seg):
            u = u.rstrip(_CARD_TAIL)          # 글 속 주소가 「…html.」 처럼 문장부호로 끝나는 경우
            try:
                p = urllib.parse.urlsplit(u)
            except ValueError:
                continue
            origin, here = config.port_origin(p.scheme, p.netloc), config.says_here(p.hostname) and _origin(u)
            if here and (config.is_console(p.scheme, p.hostname, p.port) or here in config.internal_only_origins()):
                here = ""                     # 관제소가 스스로 내주는 주소다 — 작업자의 세션도 그대로 옮겨 적는다
            if not (origin or here) or (origin or here) in seen:
                continue
            seen.add(origin or here)
            try:
                if here and pc is None:
                    pc = caller_pc(conn, told, session)
                at = pc if here else ""
                if not at and not origin:
                    continue
                origin = here if at else origin
                row = find_target(conn, origin, at)
                if row is not None and not at and not check_live(row):
                    continue
                register(conn, u, issue=issue, title=label, session="", now=tracker._now(), pc=at)
            except Refused as e:
                out.append((u, str(e)))
    return out


def list_rows(conn, now):
    """지운 뒤 남은 행 — 만든 때 새것부터."""
    purge(conn, now)
    return [dict(r) for r in conn.execute("SELECT * FROM show ORDER BY created DESC, key")]


def off(conn, key):
    """등록을 끈다(행을 지운다) → 있었나. 대리가 쥔 쿠키·저장소 자리도 버린다(`showproxy.drop_key`)."""
    import showproxy            # 늦은 import — showproxy 가 이 모듈을 쓴다(고리)
    rows = conn.execute("DELETE FROM show WHERE key=? RETURNING key, pc", (key,)).fetchall()
    conn.commit()
    forget(key)
    showproxy.drop_key(key)
    _take_back(rows)
    return bool(rows)


def touch(conn, key, now):
    """문서를 열었다고 적는다 — 마지막 값과 `TOUCH_GAP_SEC` 안이면 쓰지 않는다(요청마다 쓰지 않게)."""
    row = conn.execute("SELECT last_opened FROM show WHERE key=?", (key,)).fetchone()
    if row is None:
        return
    last = row["last_opened"]
    if last:
        gap = datetime.datetime.fromisoformat(now) - datetime.datetime.fromisoformat(last)
        if abs(gap.total_seconds()) < TOUCH_GAP_SEC:
            return
    conn.execute("UPDATE show SET last_opened=? WHERE key=?", (now, key))
    conn.commit()


# ── 콘솔 요청 쪽 ─────────────────────────────────────────────────────────────

def lookup(key):
    """열쇠 → 행 또는 None. 콘솔 요청마다 부르므로 프로세스 캐시 `CACHE_SEC` 초(없는 열쇠도 담는다)."""
    if not isinstance(key, str) or not KEY_RE.fullmatch(key):
        return None
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] > now:
            return dict(hit[1]) if hit[1] else None
    conn = tracker.connect()
    try:
        row = get(conn, key)
    finally:
        conn.close()
    with _cache_lock:
        if len(_cache) >= _CACHE_MAX:
            for k in [k for k, (exp, _r) in _cache.items() if exp <= now]:
                del _cache[k]
        _cache[key] = (now + CACHE_SEC, row)
    return dict(row) if row else None


def forget(key):
    """캐시에서 열쇠를 지운다(행과 `check_live_cached` 둘 다) — 끄기·고치기 뒤 다음 요청이 표와 포트를 다시 읽게."""
    with _cache_lock:
        _cache.pop(key, None)
        _live.pop(key, None)
        _probed.pop(key, None)


def locate(row):
    """폴더·파일 행의 지금 실제 경로 또는 None. 그 자리에 없고 `JOBS_ROOT` 아래였으면 같은 상대 경로를
    `JOBS_ARCHIVE_ROOT` 아래에서 찾는다(끝난 잡이 옮겨진다). 아무 데도 없고 워크트리 아래였으면 커밋에서 되살린다(`showkept`, 이슈 #20827).
    링크로 바뀌었거나 종류가 다르면 없는 것이다."""
    want = stat.S_ISDIR if row.get("kind") == "folder" else stat.S_ISREG
    target = row.get("target") or ""
    cands = [target]
    jobs, archive = _job_roots()
    if target.startswith(jobs + os.sep):
        cands.append(os.path.join(archive, os.path.relpath(target, jobs)))
    there = False
    for p in cands:
        try:
            if want(os.lstat(p).st_mode):
                return p
            there = True
        except OSError:
            continue
    return None if there else showkept.find(row)


def _natural(name):
    """`2-x.png` 가 `10-x.png` 앞에 오게 — 숫자 마디는 수로 견준다."""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t.lower()) for t in re.split(r"(\d+)", name) if t]


def listing_entries(root, dpath):
    """폴더 하나의 보일 항목 → (폴더 이름들, [(파일 이름, 크기)]). 숨은 이름(`.` 로 시작 — `.git` 포함)·링크·비밀 이름은 뺀다
    (`fileview.is_secret`, 뿌리 바로 아래는 `top` 막이까지) — `resolve_under` 가 열지 않을 것은 목록에도 없다."""
    top = os.path.realpath(dpath) == os.path.realpath(root)
    paths, names = fileview._secret_paths(), fileview.secret_names()
    dirs, files = [], []
    try:
        with os.scandir(dpath) as it:
            entries = list(it)
    except OSError:
        entries = []
    for e in entries:
        if e.name.startswith("."):
            continue
        try:
            st = os.lstat(e.path)
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode) or fileview.is_secret(e.path, st, paths=paths, names=names, top=top):
            continue
        if stat.S_ISDIR(st.st_mode):
            dirs.append(e.name)
        elif stat.S_ISREG(st.st_mode):
            files.append((e.name, st.st_size))
    dirs.sort(key=_natural)
    files.sort(key=lambda f: _natural(f[0]))
    return dirs, files


def file_sibling(root, name):
    """파일 등록의 옆 파일 — html·md 가 상대 경로로 부르는 그림·css 를 그 파일이 든 폴더에서 찾는다(이슈 #20400). 폴더로
    등록할 수 없는 폴더(체크아웃·잡 뿌리, 홈)면 None — 저장소 뿌리의 파일 하나가 저장소 전체를 열지 않는다. 막이는 폴더 등록과
    같은 `resolve_under` 이고, 목록과 폴더 302 는 내지 않는다(빈 이름·끝 `/` 는 없는 파일)."""
    parts = name.split("/")
    if any(p.lower() == ".git" for p in parts):
        return None
    try:
        folder = os.path.dirname(root) if showkept.inside(root) else check_folder(os.path.dirname(root))
    except (Refused, OSError):
        return None
    code, path = fileview.resolve_under(folder, parts)
    return path if code == 200 else None


def resolve(row, name):
    """폴더·파일 행에서 열쇠 뒤의 경로 `name`(퍼센트를 푼 글)이 가리키는 것 → `(kind, 실제 경로, 뿌리, 조각)`. 콘솔(`showroute`)과 작업자의
    창구(`showhost`)가 같은 막이를 지난다. 탈출(`..`·링크·`.git`·비밀 이름)과 없는 것은 가르지 않는다 — 비밀은 있는지도 말하지 않는다.

    `file` 보통 파일, `list` index.html 없는 폴더(이슈 #20398), `move` 끝 `/` 없이 온 폴더, `none` 없는 파일, `lost` 등록한 것이 그 자리에 없다."""
    root = locate(row)
    if root is None:
        return "lost", None, None, []
    if os.path.realpath(root) != root:
        return "none", None, root, []        # 등록 뒤 위 폴더가 링크로 바뀌었다 — `locate` 는 마지막 조각만 잰다
    if row.get("kind") == "file":
        path = root if name == os.path.basename(root) else file_sibling(root, name)
        return "file" if path else "none", path, root, []
    parts = name.split("/")
    if any(p.lower() == ".git" for p in parts):
        return "none", None, root, []
    index = parts[-1] == ""
    if index:
        parts[-1] = "index.html"
    code, path = fileview.resolve_under(root, parts)
    if code == 200:
        return "file", path, root, parts
    parts = parts[:-1] if index else parts
    code, path = fileview.resolve_under(root, parts, folder=True)
    return ("none", None, root, []) if code != 200 else ("list" if index else "move", path, root, parts)


def first_sub(row, sub=None):
    """열쇠 뒤의 첫 경로 — 파일은 그 이름(옆 파일은 상대 경로로 열린다, 이슈 #20400), 포트는 `sub`(안 줬으면 행이 기억한 경로와 질의), 폴더는 빈 값.
    `sub` 의 None 은 「안 줬다」이고 빈 글은 「뿌리」다 — 방금 뿌리를 등록한 사람에게 옛 경로를 내지 않는다.

    앞부분을 벗어나는 경로(`..`·`%2e%2e`·역슬래시·`%2F`)는 뿌리로 바꾼다 — 브라우저가 풀면 콘솔의 다른 화면이 되고, 사외에서는
    문지기가 같은 검사로 막는 주소다."""
    if row.get("kind") == "file":
        return urllib.parse.quote(os.path.basename(row["target"]))
    sub = (row.get("sub") or "") if sub is None else sub
    prefix = f"/show/{row['key']}/"
    return sub if relayproto.under_prefix(prefix + sub, prefix) else ""


def app_path(row, sub=None):
    """콘솔 안 경로 `/show/<열쇠>/<첫 경로>` — `sub` 의 뜻은 `first_sub` 와 같다."""
    return f"/show/{row['key']}/{first_sub(row, sub)}"


def public_url(row, sub=None):
    """관제소 절대 주소 — 경로는 `app_path` 다."""
    return config.console_url(config.OPS_SVC_BASE, app_path(row, sub))


def show_name(row):
    """사람에게 보일 이름 — 제목, 비었으면 대상의 끝 마디. 안 보이는 글자를 빼고 빈칸을 접는다(포털의 `share.clean_name` 과 같다)."""
    for text in (row.get("title") or "", (row.get("target") or "").rstrip("/").rsplit("/", 1)[-1]):
        name = " ".join("".join(c for c in text if c.isprintable() or c.isspace()).split())
        if name:
            return name
    return "이름 없음"


def portal_share_url():
    """팀 서버 포털의 「보여 주는 중」 주소 — `[team] url` 이 http(s) 주소가 아니면 빈 값."""
    try:
        p = urllib.parse.urlsplit(teamapi.url())
        ok = p.scheme in ("http", "https") and bool(p.hostname)
    except ValueError:
        ok = False
    return teamapi.portal_url("/share") if ok else ""


def share_url(row, sub=None):
    """사람이 남에게 허용하는 포털 확인 화면의 주소(판 4) — 팀 서버가 없으면 빈 값. 이 주소를 여는 것만으로 켜지는 것은 없다.

    첫 경로는 `first_sub(row, sub)` 에서 질의를 뗀 것이다. 포털이 받는 꼴(`server/share.py` 의 `check_target` —
    영문, 300자, 앞부분을 안 벗어남)이 아니면 포트는 뿌리로 보내고, 파일은 첫 경로가 그 이름이라 다른 경로로 바꾸지 않고 빈 값이다."""
    portal = portal_share_url()
    if not portal:
        return ""
    path, prefix = first_sub(row, sub).partition("?")[0], f"/show/{row['key']}/"
    if len(path) > SHARE_PATH_MAX or not relayproto.under_prefix(prefix + path, prefix):
        if row.get("kind") == "file":
            return ""
        path = ""
    return portal + "?" + urllib.parse.urlencode(
        {"key": row["key"], "path": path, "name": show_name(row)[:SHARE_NAME_MAX].strip()})


# ── 등록 API(`POST /api/show/<동작>`, `bin/show` 가 부른다) ────────────────────────

def _form(form, name):
    """`parse_qs` 사전(값이 목록)의 첫 값. 값이 문자열인 사전도 받는다(테스트·내부 호출)."""
    v = (form or {}).get(name)
    if isinstance(v, (list, tuple)):
        v = v[0] if v else ""
    return "" if v is None else str(v).strip()


def _row_json(row, sub=None):
    """목록·등록 응답의 한 행. 등록은 방금 준 경로·질의(`sub`, 빈 글이면 뿌리)를, 목록(None)은 행이 기억한 첫 경로를 잇는다."""
    return {"key": row["key"], "kind": row["kind"], "target": row["target"], "title": row["title"],
            "issue": row["issue"], "created": row["created"], "last_opened": row["last_opened"],
            "url": public_url(row, sub), **({"pc": row["pc"]} if row["pc"] else {})}


def handle_api(action, form, session, told=""):
    """`POST /api/show/<동작>` → `(HTTP 코드, 사전)`. `register`(칸 `target`·`issue`·`title`)·`list`·`off`(칸 `key`).
    거절은 400 `{"error": 까닭}`, 없는 열쇠 끄기와 모르는 동작은 404. `session` 은 `X-Watchdog-Session` 머리(8자).
    `off` 는 행과 이 프로세스의 캐시(`forget`)만 지운다. 등록 응답의 `share_url` 은 포털 확인 화면 주소다(없으면 빈 값).
    `told` 는 부른 명령이 댄 제 PC(`config.PC_HEADER`)이고 등록에만 쓴다(`caller_pc`). 다른 PC 의 행에만 `pc` 칸이 있다.
    `warn` 은 등록은 됐지만 사람이 알 것 — 한 줄에 하나고 없으면 칸도 없다."""
    if action not in ("register", "list", "off"):
        return 404, {"error": f"모르는 동작: {action}"}
    conn = tracker.connect()
    try:
        now = tracker._now()
        if action == "list":
            return 200, {"rows": [_row_json(r) for r in list_rows(conn, now)]}
        if action == "off":
            key = _form(form, "key")
            if not off(conn, key):
                return 404, {"error": f"그런 열쇠가 없다: {key}"}
            return 200, {"ok": True}
        raw_issue = _form(form, "issue")
        if raw_issue and not (raw_issue.isascii() and raw_issue.isdecimal()):
            return 400, {"error": f"이슈 번호가 정수가 아니다: {raw_issue}"}
        given = _form(form, "target")
        try:
            row, existing = register(conn, given, issue=int(raw_issue) if raw_issue else None,
                                     title=_form(form, "title"), session=(session or "").strip()[:8], now=now,
                                     pc=caller_pc(conn, told, (session or "")[:8]))
        except Refused as e:
            return 400, {"error": str(e)}
        sub = url_sub(given) if row["kind"] == "port" else None
        out = _row_json(row, sub)
        res = {"key": out["key"], "kind": out["kind"], "target": out["target"], "url": out["url"],
               "existing": existing, "replaced": bool(row.get("replaced")), "share_url": share_url(row, sub)}
        warn = []
        if sub and not first_sub(row, sub):
            warn.append("준 경로는 관제소 주소로 낼 수 없는 꼴(`..`·`%2F`·역슬래시)이라 뿌리 주소를 냈다")
        port = urllib.parse.urlsplit(row["target"]).port if row["kind"] == "port" else None
        if port and not row["pc"] and loopback_only(port):
            warn.append(f"{port} 가 루프백(127.0.0.1·::1)에만 듣는다 — 사내 링크를 다른 기기(VPN 폰·다른 PC)에서 열려면 "
                        f"0.0.0.0 으로 띄운다(도메인 주소로는 관제소를 거쳐 그대로 열린다)")
        if warn:
            res["warn"] = "\n".join(warn)
        return 200, res
    finally:
        conn.close()
