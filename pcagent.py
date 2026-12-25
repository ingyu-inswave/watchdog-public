#!/usr/bin/env python3
"""PC 쪽 프로그램 — 관제소에 등록한 PC 에서 도는 작은 한 파일(이슈 #20228 판 2).

PC 에 이 파일 하나만 복사된다. 표준 라이브러리만 쓰고 관제소 모듈을 import 하지 않는다. 문법은 3.8 을 넘지
않고 첫 문장이 `from __future__ import annotations` 라서, 낡은 파이썬 PC 도 import 까지는 되어 `probe` 가
「3.11 이상이 필요하다」를 알린다(`python_ok`).

설치(PC 에서 한 번, 사람이)::

    install -D -m 0755 pcagent.py ~/.local/share/watchdog-pc/pcagent.py

ssh 키의 `command=` 로 이 파일을 묶어 두면 관제소는 아래 ssh 동사만 부른다(그 밖은 거절)::

    동사            ssh  사람   하는 일
    version         예   예     프로그램 판(`version`·`proto`)
    stat            예   예     한 번 읽은 PC 상태 — 부하·메모리·압력·홈 디스크·전원·주소·받는 중인지
    perf [procs]    예   예     stat 의 칸 전부 + 성능 셈에 쓸 /proc·/sys 글 원문(`z`) — 셈은 관제소가 한다. `procs` 면 프로세스 표도(판 5)
    probe [<url>]   예   예     이 PC 에서 일이 돌 수 있는지 — 파이썬·git·claude·토큰 파일 꼴·관제소 닿기·사용자 매니저
    open            아니  예   일을 받는다(받기 스위치 켬)
    close           아니  예   일을 안 받는다(받기 스위치 끔)
    submit <b64>    예  —      일 한 건을 받아 사용자 유닛으로 띄운다(base64url JSON, 판 3)
    poll·cancel <id>  예  —    실행 상태 / 멈추기
    log <id> [<위치>]  예  —   out.log 를 위치부터 원본 바이트로(JSON 없음)
    results <id>    예  —      끝난 실행의 캡처 자리(`<run>/out`)를 tar.gz 원본 바이트로(거절은 표준 오류에 JSON 한 줄)
    sync-has·sync-put <키> <이름> <sha256>  예  —  보낼 묶음을 이미 가졌나 / 표준 입력의 tar.gz 로 바꾼다
    seed-has <키>   예  —      받는 저장소의 `refs/pcrun/` 아래 커밋들(씨앗 먼저) — 관제소가 제게 있는 것이 없으면 push 하지 않는다
    git-receive-pack '.local/share/watchdog-pc/<키>.git'  예  —  저장소 밀어넣기(글자 그대로 한 꼴만)

관제소의 사본을 받는 동사(판 6, 이슈 #20676). 모두 `<PC 쪽 자리>/copy/`(0700) 안에만 쓴다::

    copy-begin      예  예     폴더를 만들고 디스크 여유와 지금 있는 벌을 답한다
    copy-rsync --server … . <자리>  예  —  rsync 의 받는 쪽(`--rsync-path=copy-rsync`). 옵션과 자리는 허용 목록이다(`rsync_plan`)
    git-receive-pack '.local/share/watchdog-pc/copy/repo/<키>.git'  예  —  사본 저장소 밀어넣기(글자 그대로 한 꼴만)
    copy-keep <YYYYmmdd-HHMMSS>  예  예  `db/cur` 를 `db/keep/<때>` 로 복사하고 옛 벌을 걷는다
    copy-put <이름>  예  예    표준 입력을 `secrets/<이름>`(0600)으로 바꿔 끼운다 — 답에 값을 싣지 않는다
    copy-done       예  예     표준 입력의 JSON 사전을 `manifest.json` 으로
    copy-tidy       예  예     사본 저장소 손질과 사흘 지난 `trash` 지우기를 유닛으로 떼어 띄운다

관제소 PC 의 다리가 부르는 동사(판 7, 이슈 #20676). 상태 뿌리의 `run/` 안에만 쓴다::

    link <번호> <이음> [loopback] [feed=<PC 이름>]  예  —  ssh 가 넘긴 소켓 `run/db.<이음>.sock` 을 `run/db.sock` 으로 가리키고, 맥박이
                    이어지는 동안 산다. `feed=` 가 있으면 관제소 코드의 `feeder.py` 를 자식으로 띄워 그 말을 나른다(`_Feed`)

`link` 는 이 PC 의 `owner.json` 을 스스로 읽는다. 아는 번호보다 작은 다리(되살아난 옛 관제소)와 주인이 아닌 줄 모르는 PC
(파일이 없거나 `here` 가 참)는 거절한다. 맥박이 `LINK_QUIET_S` 동안 없거나 표준 입력이 닫히면 제 링크를 걷고 ssh 세션(부모
`sshd`)을 끝낸다 — 관제소 PC 가 말없이 죽으면 sshd 는 모르고, 그 소켓에 붙은 프로그램이 답을 기다리며 걸린다. `loopback` 은
관제소 PC 가 자기에게 잇는 꼴이라 강제 명령(열쇠)으로는 받지 않는다. 오가는 말은 `_Frames` 에 적었다.

**사본의 막이가 지키는 것** — 쓰는 자리는 사본 폴더 안이다. 자리까지 가는 길에 심링크가 하나라도 있으면 거절하고, 옮기는
도중에 만나는 심링크 폴더는 rsync 가 따라가지 않고 진짜 폴더로 바꾼다(`-K` 를 안 받는다). 지우기는 `trash/<날짜>/` 로
옮기는 꼴만 받는다. **지키지 않는 것** — 사본에 든 심링크는 가리키는 글 그대로 놓이니 사본을 읽거나 되살리는 쪽이
따라가면 폴더 밖이 나온다. 받은 내용도 살피지 않는다. 열쇠를 쥔 쪽이 일부러 해치는 것도 이 막이로는 못 막는다(받기가 켜진
PC 에서는 `submit` 으로 명령을 돌릴 수 있는 열쇠다). `close` 는 일만 막고 사본은 계속 받는다.

**ssh 로는 open·close·_run·_maint·_copy-tidy 를 받지 않는다** — `_` 로 시작하는 것은 유닛 안에서만 돈다. 받을지 말지는 PC 앞의 사람이 정한다. 관제소가 원격으로 켜고 끌 수
있으면 사람이 닫아 둔 PC 에 일이 간다.

**`state/accepting` 파일이 없으면 받는다** — EdgeSquare 의 remote-run 은 파일이 없으면 안 받는 쪽이지만,
이 PC 는 등록으로 이미 사람이 허락했고 「안 받는다」는 사람이 `close` 로 남긴 표시일 때만 서야 하기 때문이다.

표준 출력에 JSON 한 줄. 모르는 동사·남는 인자는 `{"ok": false, "code": "bad-request"}` 와 rc 1,
예기치 못한 예외는 `code: "error"` 와 rc 2.
"""
from __future__ import annotations

import base64
import collections
import contextlib
import datetime
import fcntl
import glob
import hashlib
import importlib.util
import ipaddress
import json
import os
import re
import shlex
import select
import shutil
import signal
import socket
import ssl
import stat as stat_mod
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zlib

AGENT_VERSION = 9                                    # 9: `link` 의 `feed=`(거울, 이슈 #20676). 8: submit 의 `line`(한 줄의 실행, 이슈 #20701). 7: 관제소 PC 의 다리 `link`(이슈 #20676). 6: 관제소의 사본 받기 `copy-*`. 5: `perf` 동사(성능 탭). 4: `java>=M.N` needs 낱말, 유닛 환경 `WATCHDOG_PCRUN_PC_NAME`
PROTO = 1
PROTO_RUN = 1                                        # submit 요청 꼴의 판
MEM_FLOOR_MB = 2048
DISK_FLOOR = 10 << 30
# 실행의 임시 자리(TMPDIR) — `/tmp` 가 tmpfs 이고 여유가 `max(mem_mb, TMPFS_FLOOR)` 이상이면 그 아래 실행마다 한 자리를 둔다.
# 디스크 자리(`<run>/tmp`)는 전체 시험을 레인 시한 안에 못 마치게 했다(이슈 #20228 판 4 갈림길 4). `%d` 는 uid.
TMPFS_FLOOR = 4 << 30
TMP_PARENT = "/tmp/watchdog-pc-%d"
PRIORITIES = ("merge", "batch", "session")
NICE = {"merge": 5, "batch": 10, "session": 10}
ROOT = os.path.expanduser("~/.local/share/watchdog-pc")
# 라이브 하네스의 Playwright 설치 자리(계약) — `PLAYWRIGHT_MODULE` 이 있는 디렉터리를 가리키면 그쪽이 먼저다.
PW_DIR = os.path.join(ROOT, "node", "node_modules", "playwright")
TOKEN_PATH = "~/.config/watchdog/claude-token"
CA_PATH = "~/.config/watchdog/console-ca.pem"
RUN_REFS = "refs/pcrun/run/"
KEEP_REFS = "refs/pcrun/keep/"                       # 씨앗 — `_gc` 가 지우지 않아 다음 push 가 차이만 보낸다
LIVE_STATES = ("active", "activating", "deactivating", "reloading")
KEEP_ENDED_S = 3 * 86400                             # 끝난 실행을 남겨 두는 동안
GIT_TIMEOUT_S = 300                                  # 잠금을 쥔 채 부르는 git 의 시한
# 받는 저장소 손질(`_maint`) — 받을 때의 자동 repack 을 껐으니(`receive_pack_argv`) 하루에 한 번만 따로 돈다. 안전 상수다.
MAINT_EVERY_S = 86400
MAINT_STAMP = "pcrun-maint.stamp"                    # inbox 안 — mtime 이 마지막 손질을 띄운 때
MAINT_LOG = "pcrun-maint.log"
SEED_SHAS_MAX = 64                                   # `seed-has` 가 돌려주는 커밋 수 상한
RESULTS_MAX = 256 << 20                              # `results` 가 보내는 캡처 자리 일반 파일 합의 상한(안전 상수)

# 관제소의 사본(이슈 #20676) — 모두 안전 상수다.
COPY_ROOTS = ("state", "projects", "proof", "scratch", "db/cur", "bin")          # rsync 가 쓸 수 있는 자리
COPY_KEEP_NEWEST = 6
COPY_KEEP_DAYS = 3
COPY_TRASH_DAYS = 3
COPY_SECRET_MAX = 1 << 20
COPY_MANIFEST_MAX = 8 << 20
# 사본 저장소는 역사를 통째로 들어 inbox 보다 훨씬 크다. 작은 pack 의 합이 바탕의 절반을 넘는 날은 10GB 를 다시 싸는데,
# 입출력 idle 이라 시험이 도는 PC 에서는 초당 몇 MB 로 떨어질 수 있다. 3MB/s 로도 끝나는 한 시간으로 둔다. 잠금은 안 쥔다.
COPY_GIT_TIMEOUT_S = 3600
COPY_TIDY_UNIT = "watchdog-pc-copy-tidy"
COPY_CRUFT_EVERY_S = 7 * 86400
COPY_CRUFT_MARK = "watchdog-cruft"
# 닿지 않는 객체를 2주 남기고 지우는 것은 손질의 `repack --cruft`(한 주에 한 번)와 `prune` 이다. `--geometric` 은 느슨한 것까지 pack 에
# 넣어 `prune` 이 볼 것을 없애므로 `--cruft` 없이는 아무것도 안 지워진다. 여기서는 git 이 스스로 치우는 길을 끈다. bare 여도 HEAD 가
# 가리키는 브랜치의 삭제는 거절하는 것이 공장값이라 푼다.
COPY_GIT_CONF = (("receive.autogc", "false"), ("gc.auto", "0"), ("gc.pruneExpire", "2.weeks.ago"),
                 ("receive.denyDeleteCurrent", "ignore"), ("pack.threads", "2"))

# 다리(이슈 #20676) — 모두 안전 상수다. 앞의 둘은 `pclink` 의 `PULSE_SEC`·`QUIET_SEC` 과 같다(시험이 맞춘다).
LINK_PULSE_S = 5
LINK_QUIET_S = 20
LINK_SOCK_S = 5                                      # ssh 가 넘긴 소켓이 보이기를 기다리는 시간
LINK_LAST_S = 0.3
LINK_LINE_MAX = 1 << 16                              # 자리 이름 1,024자가 이스케이프로 열두 배까지 붇는다
LINK_BLOB_MAX = 64 << 20
LINK_FLUSH_S = 1                                     # 끝낼 때 마지막 줄이 나가기를 기다리는 시간 — 저쪽이 멎었으면 안 나간다
LINK_OUT_MAX = 256 << 10                             # 보낼 줄이 이보다 길면 feeder 의 말을 안 읽는다
LINK_FEED_MAX = 16 << 20                             # feeder 의 말 하나
LINK_FEED_TODO_MAX = 1 << 20                         # feeder 가 안 읽는 답이 이만큼 쌓이면 멎은 것이다
LINK_FEED_MIN_S, LINK_FEED_GAP_S = 1, 30             # 끝난 feeder 를 다시 띄우기까지. 거듭되면 두 배씩
LINK_FEED_WELL_S = 60                                # 이만큼 살았으면 처음 간격부터 다시 센다
LINK_FEED_QUIET_S = 30                               # 산 feeder 는 3초마다 말한다(`feeder.LIVE_REPEAT_SEC`)
LINK_FEED_STOP_S = 1
LINK_FEEDS = ("live", "ask", "add", "put", "drop", "facts", "wip")      # feeder 가 할 수 있는 말
# 다리가 보내는 덩어리의 이름 → 받는 함수 `fn(run, data, loopback)`. 여기 없는 이름은 바이트를 읽어 버리고 거절한다.
LINK_BLOBS = {}
SLIM_MARK = b"WDSL"                                  # 작은 사본의 표지(`slimdb.APP_ID`) — SQLite 머리의 application_id 자리

# 동사 → (최소, 최대) 인자 수. ssh 로 부르는 동사만 든다 — open·close·_run 은 사람과 유닛만.
VERB_ARGS = {"version": (0, 0), "stat": (0, 0), "perf": (0, 1), "probe": (0, 1), "submit": (1, 1), "poll": (1, 1), "cancel": (1, 1),
             "log": (1, 2), "results": (1, 1), "sync-has": (3, 3), "sync-put": (3, 3), "seed-has": (1, 1),
             "copy-begin": (0, 0), "copy-rsync": (4, 24), "copy-keep": (1, 1), "copy-put": (1, 1), "copy-done": (0, 0),
             "copy-tidy": (0, 0), "link": (2, 4)}
VERBS_SSH = tuple(VERB_ARGS)
VERBS_LOCAL = VERBS_SSH + ("open", "close", "_run", "_maint", "_copy-tidy")
_LOCAL_ARGS = {"open": (0, 0), "close": (0, 0), "_run": (1, 1), "_maint": (1, 1), "_copy-tidy": (0, 0)}

# 신뢰할 수 없는 입력을 거르는 식이라 모두 fullmatch 이고 숫자는 `[0-9]` 로 적는다(`\d` 는 다른 문자 체계의 숫자도 맞는다).
RUN_ID_RE = re.compile(r"r[0-9]{6}-[0-9]{6}-[0-9a-f]{6}")
REPO_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
NAME_RE = re.compile(r"[a-z0-9_]{1,32}")
HEX40_RE = re.compile(r"[0-9a-f]{40}")
HEX64_RE = re.compile(r"[0-9a-f]{64}")
ENV_KEY_RE = re.compile(r"[A-Z_][A-Z0-9_]{0,63}")
_KIND_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
_OFFSET_RE = re.compile(r"[0-9]{1,18}")
_NET_RE = re.compile(r"[0-9]{1,3}(\.[0-9]{1,3}){3}(/[0-9]{1,2})?")
_VERNEED_RE = re.compile(r"(python|node|playwright|java)>=([0-9]{1,3})\.([0-9]{1,3})")
_PCNAME_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")           # 등록 PC 이름(`pcs.NAME_RE` 와 같은 꼴) — 유닛 환경 `WATCHDOG_PCRUN_PC_NAME`
_JAVA_VER_RE = re.compile(r'version "([0-9]{1,3})(?:\.([0-9]{1,3}))?')
_VER2_RE = re.compile(r"([0-9]{1,6})\.([0-9]{1,6})([.+-][0-9A-Za-z.+-]{0,64})?")
_REV_RE = re.compile(r"[0-9]{1,10}")
_RECEIVE_RE = re.compile(r"git-receive-pack '\.local/share/watchdog-pc/([a-z0-9][a-z0-9-]{0,31})\.git'")
_COPY_RECEIVE_RE = re.compile(r"git-receive-pack '\.local/share/watchdog-pc/copy/repo/([a-z0-9][a-z0-9-]{0,31})\.git'")
_WHEN_RE = re.compile(r"[0-9]{8}-[0-9]{6}")
_DAY_RE = re.compile(r"[0-9]{8}")
_LINK_GEN_RE = re.compile(r"0|[1-9][0-9]{0,8}")
_LINK_NONCE_RE = re.compile(r"[0-9a-f]{8,16}")
_LINK_SOCK_RE = re.compile(r"db\.[0-9a-f]{8,16}\.sock")
_LINK_FEED_RE = re.compile(r"feed=([a-z0-9][a-z0-9-]{0,23})")         # 등록 PC 이름 — `mirror` 의 폴더 이름이 된다
_LINK_BLOB_RE = re.compile(r"[a-z0-9][a-z0-9.-]{0,31}")
_SECRET_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,99}")
# `-a`(파일 목록을 주면 r 이 빠지고 R 이 붙는다)와 `-b` 뿐이다. `e.` 뒤는 원격 셸이 아니라 보내는 쪽이 할 줄 아는 것의 글자다.
_RSYNC_FLAGS_RE = re.compile(r"-b?logDtpr?R?e\.[A-Za-z]{0,16}")
_RSYNC_NUM_RE = re.compile(r"--(timeout|bwlimit|max-size)=[0-9]{1,15}[kKmMgG]?")
_RSYNC_PLAIN = ("--stats", "--numeric-ids", "--delete", "--existing", "--ignore-existing")
RSYNC_PARTIAL = ".rsync-partial"
_RSYNC_TEMP_RE = re.compile(r"\..+\.[A-Za-z0-9]{6}")       # 끊긴 rsync 가 남긴 임시 파일

_URL_RE = re.compile(r"https://[A-Za-z0-9.\-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?")
_ADDR_RE = re.compile(r"\|--\s+(\d+\.\d+\.\d+\.\d+)\s*$")
_FOLDED = (OSError, ValueError, LookupError)         # 못 읽은 칸만 None 으로 접는다


def _python():
    return "%d.%d.%d" % tuple(sys.version_info[:3])


def _expand(path, home=None):
    """`~/` 로 시작하면 `home`(주면)이나 사용자 홈으로 푼다. 시험이 홈을 갈아 끼운다."""
    if home and path.startswith("~/"):
        return os.path.join(home, path[2:])
    return os.path.expanduser(path)


def _read(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _try(fn, *args):
    try:
        return fn(*args)
    except _FOLDED:
        return None


# ── 순수 해석 ────────────────────────────────────────────────────────────

def parse_loadavg(text):
    """`/proc/loadavg` → 1·5·15분 부하 셋."""
    parts = text.split()
    return [float(parts[0]), float(parts[1]), float(parts[2])]


def parse_meminfo(text):
    """`/proc/meminfo` → 전체와 쓸 수 있는 메모리(바이트)."""
    got = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        if key in ("MemTotal", "MemAvailable"):
            got[key] = int(rest.split()[0]) * 1024
    return {"total": got["MemTotal"], "avail": got["MemAvailable"]}


def parse_pressure(text):
    """`/proc/pressure/*` → 첫 줄 `some` 의 avg10·avg60."""
    for line in text.splitlines():
        parts = line.split()
        if parts and parts[0] == "some":
            kv = dict(p.split("=", 1) for p in parts[1:] if "=" in p)
            return {"avg10": float(kv["avg10"]), "avg60": float(kv["avg60"])}
    raise ValueError("some 줄이 없다")


def local_ipv4(fib_trie_text):
    """`/proc/net/fib_trie` → 이 PC 가 가진 IPv4 주소(`/32 host LOCAL` 앞 줄). 루프백은 뺀다. 정렬, 중복 없음."""
    found = set()
    last = None
    for line in fib_trie_text.splitlines():
        m = _ADDR_RE.search(line)
        if m:
            last = m.group(1)
        elif line.strip().startswith("/32 host LOCAL"):
            if last and not last.startswith("127."):
                found.add(last)
        elif "--" in line:
            last = None
    return sorted(found, key=lambda a: tuple(int(p) for p in a.split(".")))


def mains_online(sys_root):
    """전원 어댑터(`type` 이 Mains)가 꽂혀 있나. 하나라도 `online` 1 이면 True, 있는데 다 0 이면 False, 없으면 None.

    무선 마우스 같은 Battery 장치는 세지 않는다."""
    base = os.path.join(sys_root, "class", "power_supply")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return None
    seen = False
    for name in names:
        kind = _try(_read, os.path.join(base, name, "type"))
        if kind is None or kind.strip() != "Mains":
            continue
        seen = True
        online = _try(_read, os.path.join(base, name, "online"))
        if online is not None and online.strip() == "1":
            return True
    return False if seen else None


def _accepting_path(root):
    return os.path.join(root, "state", "accepting")


def accepting(root):
    """일을 받는 중인가. 파일이 없으면 받는다 — 글이 `false` 일 때만 안 받는다."""
    text = _try(_read, _accepting_path(root))
    return not (text is not None and text.strip().lower() == "false")


def set_accepting(root, on):
    path = _accepting_path(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write("true\n" if on else "false\n")
    os.replace(tmp, path)


# ── 신뢰 경계: ssh 로 들어온 글 풀기·요청 검증 ───────────────────────────────

class Refusal(Exception):
    """거절. `code` 는 관제소가 읽는 짧은 코드, `reason` 은 사람이 읽는 까닭."""

    def __init__(self, code, reason):
        Exception.__init__(self, "%s: %s" % (code, reason))
        self.code = code
        self.reason = reason


def _args_ok(verb, args, table):
    lo, hi = table[verb]
    if not lo <= len(args) <= hi:
        raise Refusal("bad-request", "인자 수가 맞지 않는다: " + verb)
    if verb in ("poll", "cancel", "log", "results", "_run") and not RUN_ID_RE.fullmatch(args[0]):
        raise Refusal("bad-request", "실행 id 모양이 아니다")
    if verb == "log" and len(args) == 2 and not _OFFSET_RE.fullmatch(args[1]):
        raise Refusal("bad-request", "log 의 위치는 숫자다")
    if verb.startswith("sync-") and not (REPO_RE.fullmatch(args[0]) and NAME_RE.fullmatch(args[1])
                                         and HEX64_RE.fullmatch(args[2])):
        raise Refusal("bad-request", "sync 인자 모양이 아니다")
    if verb in ("seed-has", "_maint") and not REPO_RE.fullmatch(args[0]):
        raise Refusal("bad-request", "저장소 키 모양이 아니다")
    if verb == "probe" and args and not _URL_RE.fullmatch(args[0]):
        raise Refusal("bad-request", "probe 인자는 https 주소 하나만 받는다")
    if verb == "perf" and args and args[0] != "procs":
        raise Refusal("bad-request", "perf 인자는 procs 하나만 받는다")
    if verb == "copy-rsync":
        rsync_plan(args)
    if verb == "copy-keep" and not (_WHEN_RE.fullmatch(args[0]) and _stamp_ok(args[0], "%Y%m%d-%H%M%S")):
        raise Refusal("bad-request", "때는 YYYYmmdd-HHMMSS 꼴이다")
    if verb == "copy-put" and not _SECRET_RE.fullmatch(args[0]):
        raise Refusal("bad-request", "비밀값 이름 모양이 아니다")
    if verb == "link":
        more = args[3:] if args[2:3] == ["loopback"] else args[2:]
        if not (_LINK_GEN_RE.fullmatch(args[0]) and _LINK_NONCE_RE.fullmatch(args[1])
                and (not more or len(more) == 1 and _LINK_FEED_RE.fullmatch(more[0]))):
            raise Refusal("bad-request", "link 인자는 번호와 이음 이름이다")


def parse_ssh(cmd):
    """ssh 로 들어온 명령 글 → (동사, 인자 목록). 어긋나면 `Refusal("bad-request")`.

    git 밀어넣기는 글자 그대로 한 꼴만 받는다 — 키는 `REPO_RE`, 경로 마디를 더하거나 줄이는 글은 거절."""
    if not isinstance(cmd, str):
        raise Refusal("bad-request", "명령이 글이 아니다")
    m = _RECEIVE_RE.fullmatch(cmd)
    if m:
        return "receive-pack", [m.group(1)]
    m = _COPY_RECEIVE_RE.fullmatch(cmd)
    if m:
        return "copy-receive", [m.group(1)]
    try:
        words = shlex.split(cmd)
    except ValueError:
        raise Refusal("bad-request", "명령을 풀 수 없다")
    if not words:
        raise Refusal("bad-request", "동사가 없다: " + " ".join(VERBS_SSH))
    verb, args = words[0], words[1:]
    if verb not in VERB_ARGS:
        raise Refusal("bad-request", "모르는 동사: " + verb)
    _args_ok(verb, args, VERB_ARGS)
    return verb, args


def _need(cond, reason):
    if not cond:
        raise Refusal("bad-request", reason)


def _is_int(v, lo, hi):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _is_text(v, limit):
    return isinstance(v, str) and len(v) <= limit and "\x00" not in v


def _net_ok(net):
    if not _NET_RE.fullmatch(net):
        return False
    try:
        ipaddress.IPv4Network(net, strict=False)
    except ValueError:
        return False
    return True


def validate_submit(req):
    """submit 요청 → 정규화한 사전. 어긋나면 `Refusal`(판이 다르면 `proto`, 그 밖은 `bad-request`). 모르는 키는 버린다."""
    if not isinstance(req, dict):
        raise Refusal("bad-request", "요청이 사전이 아니다")
    if req.get("proto") != PROTO_RUN or isinstance(req.get("proto"), bool):
        raise Refusal("proto", "요청 판이 다르다: %r" % (req.get("proto"),))

    def pick(key, rx):
        v = req.get(key)
        _need(isinstance(v, str) and rx.fullmatch(v), key + " 모양이 아니다")
        return v

    out = {"proto": PROTO_RUN, "id": pick("id", RUN_ID_RE), "repo": pick("repo", REPO_RE),
           "kind": pick("kind", _KIND_RE), "sha": pick("sha", HEX40_RE), "tree": pick("tree", HEX40_RE),
           "pc_name": pick("pc_name", _PCNAME_RE)}
    prio = req.get("priority")
    _need(isinstance(prio, str) and prio in PRIORITIES, "priority 가 아니다")
    out["priority"] = prio
    line = req.get("line", False)
    _need(isinstance(line, bool), "line 이 참거짓이 아니다")
    out["line"] = line

    cmd = req.get("cmd")
    _need(isinstance(cmd, list) and 1 <= len(cmd) <= 50 and all(_is_text(c, 1 << 16) for c in cmd), "cmd 모양이 아니다")
    _need(cmd[0] != "" and not cmd[0].startswith("/") and ".." not in cmd[0].split("/"), "cmd[0] 은 ..·절대 경로 없는 상대 경로")
    out["cmd"] = list(cmd)

    args = req.get("args")
    _need(isinstance(args, list) and len(args) <= 200 and all(_is_text(a, 4096) for a in args), "args 모양이 아니다")
    out["args"] = list(args)

    env = req.get("env")
    _need(isinstance(env, dict) and len(env) <= 40, "env 모양이 아니다")
    for k, v in env.items():
        _need(isinstance(k, str) and ENV_KEY_RE.fullmatch(k), "env 키 모양이 아니다")
        _need(_is_text(v, 4096) and "\n" not in v and "\r" not in v, "env 값 모양이 아니다")
    out["env"] = dict(env)

    _need(_is_int(req.get("mem_mb"), 256, 65536), "mem_mb 범위가 아니다")
    _need(_is_int(req.get("slots"), 1, 64), "slots 범위가 아니다")
    _need(_is_int(req.get("deadline_s"), 60, 14400), "deadline_s 범위가 아니다")
    out.update(mem_mb=req["mem_mb"], slots=req["slots"], deadline_s=req["deadline_s"])

    needs = req.get("needs")
    _need(isinstance(needs, list) and len(needs) <= 20 and all(_is_text(n, 200) for n in needs), "needs 모양이 아니다")
    out["needs"] = list(needs)
    sync = req.get("sync")
    _need(isinstance(sync, list) and len(sync) <= 20
          and all(isinstance(n, str) and NAME_RE.fullmatch(n) for n in sync), "sync 모양이 아니다")
    out["sync"] = list(sync)

    cond = req.get("cond")
    _need(isinstance(cond, dict) and isinstance(cond.get("power"), bool) and isinstance(cond.get("net"), str)
          and (cond["net"] == "" or _net_ok(cond["net"])), "cond 모양이 아니다")
    out["cond"] = {"power": cond["power"], "net": cond["net"]}
    label = req.get("label")
    _need(_is_text(label, 200), "label 모양이 아니다")
    out["label"] = label
    return out


# ── 입장(순수) ───────────────────────────────────────────────────────────

def _ver2(text):
    """판 글 `22.22.1` → 앞 두 마디 정수 튜플. 못 읽으면 None."""
    m = _VER2_RE.fullmatch(text) if isinstance(text, str) else None
    return (int(m.group(1)), int(m.group(2))) if m else None


def _is_live_need(need):
    m = _VERNEED_RE.fullmatch(need)
    return need == "playwright-chromium" or bool(m and m.group(1) not in ("python", "java"))


def java_tool(env=None, *, which=shutil.which, runner=None):
    """이 PC 의 java — `{"path", "version"}`, 없으면 None. `env` 에 `JAVA_HOME`(종류 선언이 주는 값)이 있으면 그 `bin/java` 만 보고(깨졌으면 None),
    없을 때만(점검 등) PATH 의 java 다. `version` 은 `java -version` 표준 오류의 큰 판을 `M.0` 꼴로 줄인 글이다
    (`"17.0.9"`→`17.0`, 옛 `"1.8.0_392"`→`8.0`). 못 읽으면 `version` 이 None 이다."""
    env = os.environ if env is None else env
    runner = runner or default_runner
    home = env.get("JAVA_HOME")
    if home:                                  # 종류가 JAVA_HOME 을 주면 그 java 만 본다 — 깨졌으면 PATH 로 돌리지 않고 없다고 한다
        path = os.path.join(home, "bin", "java") if isinstance(home, str) and home.startswith("/") else ""
        if not (path and os.path.isfile(path) and os.access(path, os.X_OK)):
            return None
    else:
        path = which("java")
    if not path:
        return None
    rc, out, err = runner([path, "-version"], timeout=10)
    if rc != 0:
        return None
    m = _JAVA_VER_RE.search(err or out)
    major = None
    if m:
        major = int(m.group(2) or 0) if m.group(1) == "1" and m.group(2) else int(m.group(1))
    return {"path": path, "version": "%d.0" % major if major is not None else None}


def needs_missing(needs, *, version=None, which=shutil.which, find_spec=None, tools=None, env=None, runner=None):
    """없는 요구만 모아 돌려준다. `python>=M.N` 은 인터프리터 판과, `node>=M.N`·`playwright>=M.N` 은 `tools`
    (`live_tools` 꼴)의 판과, `java>=M.N` 은 `tools["java"]`(`java_tool` 꼴, 없으면 `env` 의 `JAVA_HOME` 으로 한 번 잰다)와,
    `playwright-chromium` 은 headless shell 이 깔렸는지와 견준다 — 이 낱말들은 `which`·`find_spec` 으로 찾지 않는다.
    그 밖은 실행 파일(`which`)이나 모듈(`find_spec`)과 견준다. `tools` 가 없고 live 낱말이 있을 때만 `live_tools()` 를
    한 번 부른다."""
    ver = tuple(version) if version else tuple(sys.version_info[:2])
    spec = find_spec or importlib.util.find_spec
    if tools is None and any(_is_live_need(n) for n in needs):
        tools = live_tools()
    tools = dict(tools or {})
    for need in needs:
        m = _VERNEED_RE.fullmatch(need)
        if m and m.group(1) == "java" and "java" not in tools:
            tools["java"] = java_tool(env, which=which, runner=runner)
            break
    missing = []
    for need in needs:
        m = _VERNEED_RE.fullmatch(need)
        if m:
            want = (int(m.group(2)), int(m.group(3)))
            if m.group(1) == "python":
                have = ver >= want
            else:                                    # node·playwright·java — 모두 `tools[이름]["version"]`
                got = _ver2((tools.get(m.group(1)) or {}).get("version"))
                have = got is not None and got >= want
        elif need == "playwright-chromium":
            have = bool((tools.get("playwright") or {}).get("shell"))
        else:
            have = bool(which(need))
            if not have and "." not in need:         # 점 있는 이름은 find_spec 이 부모를 import 한다 — 안 부른다
                try:
                    have = spec(need) is not None
                except (ImportError, ValueError, AttributeError):
                    have = False
        if not have:
            missing.append(need)
    return missing


def admit(live, priority, slots, line=False):
    """도는 실행(`live`)에 견줘 지금 받을 수 있나. 못 받으면 `"busy"`. 머지 한 자리는 늘 비워 둔다.
    한 줄의 실행(`line`, 이슈 #20701)은 PC 를 통째로 쓴다 — 급도 자리 수도 안 보고, 도는 것이 있으면 거절한다.
    줄의 실행이 도는 PC 는 옛 방식 요청도 거절한다 — 줄을 켜고 끄는 사이에 둘이 겹치지 않게."""
    if line:
        return "busy" if live else None
    if any(r.get("line") for r in live):
        return "busy"
    if priority == "merge":
        if any(r.get("priority") == "merge" for r in live) or len(live) >= slots:
            return "busy"
        return None
    if sum(1 for r in live if r.get("priority") != "merge") >= slots - 1:
        return "busy"
    return None


def cond_refusal(cond, mains, addrs):
    """요청이 건 조건(전원·망)이 안 맞으면 거절 코드, 맞으면 None."""
    if cond.get("power") and mains is not True:
        return "power"
    net = cond.get("net")
    if net:
        try:
            nw = ipaddress.IPv4Network(net, strict=False)
            if not any(ipaddress.IPv4Address(a) in nw for a in addrs or []):
                return "net"
        except ValueError:
            return "net"
    return None


def unit_name(rid):
    return "watchdog-pc-" + rid


def unit_argv(rid, run_dir, req, env, agent_path, python):
    """실행 한 건을 띄우는 systemd-run 인자. `--collect` 는 붙이지 않는다 — 유닛의 실패가 곧 인프라 사고라는 한 뜻만 갖게 한다."""
    mem = req["mem_mb"]
    argv = ["systemd-run", "--user", "--unit=" + unit_name(rid), "--working-directory=" + run_dir,
            "--property=MemoryMax=%dM" % mem, "--property=MemoryHigh=%dM" % (mem * 9 // 10),
            "--property=Nice=%d" % NICE[req["priority"]], "--property=RuntimeMaxSec=%d" % req["deadline_s"],
            "--property=TimeoutStopSec=30",
            "--property=StandardOutput=append:%s/unit.log" % run_dir,
            "--property=StandardError=append:%s/unit.log" % run_dir,
            "--property=UnsetEnvironment=SSH_CONNECTION SSH_CLIENT SSH_ORIGINAL_COMMAND SSH_TTY"]
    argv += ["--setenv=%s=%s" % (k, env[k]) for k in sorted(env)]
    return argv + [python, agent_path, "_run", rid]


# ── 동사 ────────────────────────────────────────────────────────────────

def stat(*, proc="/proc", sys="/sys", home=None, root=None, now=None):
    """한 번 읽은 PC 상태. 못 읽은 칸만 None 이다(`ok` 는 늘 True — 이 프로그램이 답했다는 뜻)."""
    home = home or os.path.expanduser("~")
    root = root or ROOT
    home_disk = None
    try:
        sv = os.statvfs(home)
        home_disk = {"path": home, "free": sv.f_bavail * sv.f_frsize, "size": sv.f_blocks * sv.f_frsize}
    except OSError:
        pass
    return {
        "ok": True, "proto": PROTO, "version": AGENT_VERSION,
        "at": time.time() if now is None else now,
        "host": os.uname().nodename, "nproc": os.cpu_count(),
        "load": _try(lambda: parse_loadavg(_read(os.path.join(proc, "loadavg")))),
        "mem": _try(lambda: parse_meminfo(_read(os.path.join(proc, "meminfo")))),
        "psi": {k: _try(lambda k=k: parse_pressure(_read(os.path.join(proc, "pressure", k))))
                for k in ("cpu", "memory")},
        "home": home_disk,
        "mains": mains_online(sys),
        "addrs": _try(lambda: local_ipv4(_read(os.path.join(proc, "net", "fib_trie")))),
        "accepting": accepting(root),
        "python": _python(),
    }


# ── perf — 셈은 관제소가 한 벌로 한다. 여기서는 글만 싣는다 ──────────────────────────────────────

CMD_MAX = 8000                                       # 가리기·2000자 자르기는 콘솔 몫 — 자른 끝이 화면에 안 나온다
_CMD_READ = 32000                                    # 바이트 상한 — 한 프로세스가 답을 부풀리지 못하게
_RUN_CG_RE = re.compile(r"watchdog-pc-(r[0-9]{6}-[0-9]{6}-[0-9a-f]{6})")
_TEMP_FILE_RE = re.compile(r"temp[0-9]+_(label|input|max)")
_CPU_DIR_RE = re.compile(r"cpu[0-9]+")


def _proc_row(proc, pid):
    """`/proc/<pid>` 한 칸 → `[pid, 시작 틱, 이름, 쓴 틱, rss 쪽, 명령줄, 실행 id | ""]`. 스캔 사이에 끝났으면 None.

    `stat` 해석은 콘솔의 `boxstat.proc_stat` 과 같다 — 이름에 괄호·공백이 들 수 있어 마지막 `)` 에서 자른다."""
    base = os.path.join(proc, str(pid))
    try:
        with open(os.path.join(base, "stat"), "rb") as fh:
            raw = fh.read()
        end = raw.rindex(b")")
        v = raw[end + 1:].split(None, 22)
        name = raw[raw.index(b"(") + 1:end].decode("utf-8", "replace")
        ticks, rss, start = int(v[11]) + int(v[12]), int(v[21]), int(v[19])
    except (OSError, ValueError, IndexError):
        return None
    try:
        with open(os.path.join(base, "cmdline"), "rb") as fh:
            cmd = fh.read(_CMD_READ).replace(b"\0", b" ").decode("utf-8", "replace").strip()[:CMD_MAX]
    except (FileNotFoundError, ProcessLookupError):
        return None                                      # 읽는 사이에 끝났다
    except OSError:
        cmd = ""
    run = ""
    try:
        with open(os.path.join(base, "cgroup"), "r", encoding="utf-8", errors="replace") as fh:
            m = _RUN_CG_RE.search(fh.read(_CMD_READ))
        run = m.group(1) if m else ""
    except OSError:
        pass
    return [pid, start, name, ticks, rss, cmd, run]


def _lines(text, keep):
    return "".join(ln + "\n" for ln in text.splitlines() if keep(ln))


def _no_loop_disk(ln):
    f = ln.split()
    return len(f) > 2 and not f[2].startswith("loop")


def _dev_mount(ln):
    f = ln.split()
    return bool(f) and f[0].startswith("/dev/") and not os.path.basename(f[0]).startswith("loop")


def _perf_z(proc, sys_, procs):
    """성능 셈에 쓰는 글의 사전(JSON → zlib → base64 의 바탕). 못 읽은 것은 사전에 없다."""
    files, dirs, real, exists, vfs = {}, {}, {}, [], {}
    sys_real = os.path.realpath(sys_)

    def put(logical, actual, keep=None):
        text = _try(_read, actual)
        if text is not None:
            files[logical] = text if keep is None else _lines(text, keep)
        return text

    def logical_sys(path):
        path = os.path.realpath(path)
        return "/sys" + path[len(sys_real):] if path.startswith(sys_real) else path

    def sysf(rel, keep=None):
        return put("/sys/" + rel, os.path.join(sys_, rel), keep)

    put("/proc/stat", os.path.join(proc, "stat"), lambda ln: ln.startswith(("cpu", "procs_")))
    put("/proc/vmstat", os.path.join(proc, "vmstat"), lambda ln: ln.startswith(("pswpin", "pswpout")))
    put("/proc/diskstats", os.path.join(proc, "diskstats"), _no_loop_disk)
    put("/proc/mounts", os.path.join(proc, "mounts"), _dev_mount)
    mounts = files.get("/proc/mounts")                   # 걸러진 글 — 가상 마운트(`/proc`·`/sys`…)를 vfs 에 싣지 않는다
    for rel in ("meminfo", "loadavg", "swaps", "pressure/cpu", "pressure/memory", "pressure/io"):
        put("/proc/" + rel, os.path.join(proc, rel))
    netdev = put("/proc/net/dev", os.path.join(proc, "net", "dev"))

    for rel in ("devices/cpu_core/cpus", "devices/cpu_atom/cpus"):
        sysf(rel)
    cpus = _try(os.listdir, os.path.join(sys_, "devices/system/cpu"))
    if cpus is not None:
        dirs["/sys/devices/system/cpu"] = sorted(cpus)
        for d in sorted(cpus):
            if _CPU_DIR_RE.fullmatch(d):
                sysf("devices/system/cpu/%s/topology/core_id" % d)
    hw = _try(os.listdir, os.path.join(sys_, "class/hwmon"))
    if hw is not None:
        dirs["/sys/class/hwmon"] = sorted(hw)
        for d in sorted(hw):
            name = sysf("class/hwmon/%s/name" % d)
            if (name or "").strip() != "coretemp":       # 노트북의 다른 센서는 안 읽는다
                continue
            for f in sorted(_try(os.listdir, os.path.join(sys_, "class/hwmon", d)) or ()):
                if _TEMP_FILE_RE.fullmatch(f):
                    sysf("class/hwmon/%s/%s" % (d, f))

    for line in (netdev or "").splitlines()[2:]:        # 실물 장치만 세므로 장치마다 `device` 가 있는지만 알린다
        dev = line.split(":", 1)[0].strip()
        if dev and os.path.exists(os.path.join(sys_, "class/net", dev, "device")):
            exists.append("/sys/class/net/%s/device" % dev)

    names = []
    for ln in (files.get("/proc/diskstats") or "").splitlines():
        names.append(ln.split()[2])
    mount_points = ["/"]
    for ln in (mounts or "").splitlines():
        f = ln.split()
        if len(f) > 1:
            names.append(os.path.basename(os.path.realpath(f[0])))
            mount_points.append(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), f[1]))
    disks = set()
    for name in sorted(set(names)):
        if name.startswith("loop"):
            continue
        link = os.path.join(sys_, "class/block", name)
        disk = name
        if os.path.exists(os.path.join(link, "partition")):
            exists.append("/sys/class/block/%s/partition" % name)
            real["/sys/class/block/" + name] = logical_sys(link)
            disk = os.path.basename(os.path.dirname(real["/sys/class/block/" + name]))
        disks.add(disk)
    for disk in sorted(disks):
        sysf("block/%s/queue/rotational" % disk)
        dev = glob.escape(os.path.join(sys_, "block", disk, "device"))
        for hit in sorted(glob.glob(dev + "/hwmon*/temp1_input")) + sorted(glob.glob(dev + "/hwmon/hwmon*/temp1_input")):
            sysf(os.path.relpath(hit, sys_))
    for hit in sorted(glob.glob(glob.escape(os.path.join(sys_, "block")) + "/zram*/mm_stat")):
        sysf(os.path.relpath(hit, sys_))

    for mp in sorted(set(mount_points)):
        try:
            sv, st = os.statvfs(mp), os.stat(mp)
        except OSError:
            continue
        vfs[mp] = [sv.f_blocks, sv.f_frsize, sv.f_bfree, sv.f_bavail, st.st_dev]
    out = {"files": files, "dirs": dirs, "real": real, "exists": sorted(set(exists)), "vfs": vfs}
    if procs:
        rows = []
        for ent in _try(os.listdir, proc) or ():
            if ent.isdigit() and ent.isascii():
                row = _proc_row(proc, int(ent))
                if row is not None:
                    rows.append(row)
        out["procs"] = rows
    return out


def perf(*, procs=False, proc="/proc", sys="/sys", home=None, root=None, now=None):
    """`stat` 의 칸 전부 + `mono`(이 PC 의 단조 시계 — ssh 지연이 안 섞인 시각 차) + `page`·`hz` + `z`(글 사전, 압축).

    다른 PC 의 셈을 이 파일에 베끼지 않으려고 원문만 보낸다 — 온도 찾기·CPU 짜임은 콘솔의 한 곳에서 한다.
    뿌리(`proc`·`sys`)를 갈아 끼워도 답의 열쇠는 늘 `/proc/…`·`/sys/…` 다."""
    out = stat(proc=proc, sys=sys, home=home, root=root, now=now)
    z = _perf_z(proc, sys, procs)
    out["mono"] = time.monotonic()
    out["page"] = os.sysconf("SC_PAGE_SIZE")
    out["hz"] = os.sysconf("SC_CLK_TCK")
    raw = json.dumps(z, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    out["z"] = base64.b64encode(zlib.compress(raw, 6)).decode("ascii")
    return out


def _urlopen(req, timeout, context):
    return urllib.request.urlopen(req, timeout=timeout, context=context).read()


def _claude_path(home):
    found = shutil.which("claude")
    if found:
        return found
    local = os.path.join(home, ".local", "bin", "claude")
    return local if os.path.isfile(local) and os.access(local, os.X_OK) else ""


def _token_state(home):
    path = _expand(TOKEN_PATH, home)
    try:
        mode = os.stat(path).st_mode & 0o777           # 값은 읽지 않는다 — 꼴만 본다
    except OSError:
        return {"exists": False, "mode": ""}
    return {"exists": True, "mode": "%04o" % mode}


def _console_state(url, home, opener):
    ca = _expand(CA_PATH, home)
    try:
        ctx = ssl.create_default_context(cafile=ca) if os.path.isfile(ca) else ssl.create_default_context()
        req = urllib.request.Request(url.rstrip("/") + "/relay/up", method="GET")
        (opener or _urlopen)(req, 5, ctx)
        return {"ok": True, "err": ""}
    except Exception as exc:                            # 닿는지만 본다 — 어떤 실패든 글로 적는다
        return {"ok": False, "err": "%s: %s" % (type(exc).__name__, exc)}


def probe(*, url="", env=None, home=None, opener=None, bus=None):
    """이 PC 에서 일이 돌 수 있는지 — 파이썬·git·claude·토큰 파일 꼴·관제소 닿기·사용자 매니저.

    `user_manager` 는 사용자 매니저의 버스 소켓이 있는지다 — 없으면 ssh 로 띄운 유닛이 로그아웃과 함께 죽거나 안 뜬다."""
    env = os.environ if env is None else env
    home = home or os.path.expanduser("~")
    bus = bus or "/run/user/%d/bus" % os.getuid()
    return {
        "ok": True, "version": AGENT_VERSION, "python": _python(),
        "python_ok": sys.version_info >= (3, 11),
        "git": shutil.which("git") or "",
        "claude": _claude_path(home),
        "token": _token_state(home),
        "api_key_env": "ANTHROPIC_API_KEY" in env,
        "console": _console_state(url, home, opener) if url else None,
        "user_manager": os.path.exists(bus),
        "live": live_tools(env=env, home=home),
        "java": java_tool(env),
    }


# ── 실행 흐름: 자리·잠금·상태 파일 ───────────────────────────────────────
#
#   <root>/<키>.git                 관제소가 밀어 넣는 bare 저장소(inbox) — 실행마다 refs/pcrun/run/<id>, 씨앗 refs/pcrun/keep/*
#   <root>/repo/<키>                작업 저장소. 실행 워크트리는 여기서 뻗는다
#   <root>/runs/<id>/               state.json·out.log·end.json·unit.log·tmp/·wdhome/·wt/
#   <root>/sync/<키>/<이름>          관제소가 보낸 묶음(+ <이름>.sha256)
#   <root>/locks/dispatch           상태를 바꾸는 동사(submit·poll·cancel)가 한 줄로 선다
#   <root>/locks/repo-<키>          작업 저장소를 바꾸는 git(fetch·worktree)
#
# 잠금 차례는 dispatch → repo-<키> 하나뿐이다. 유닛 안의 `_run` 은 dispatch 를 잡지 않는다.

def default_runner(argv, timeout=60, input=None):
    """진짜 실행기 → `(rc, 표준 출력, 표준 오류)`. 시한을 넘기면 `(124, "", "timeout")`, 실행 파일이 없으면 127."""
    if isinstance(input, str):
        input = input.encode("utf-8")
    try:
        p = subprocess.run(argv, input=input, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except OSError as exc:
        return 127, "", "%s: %s" % (type(exc).__name__, exc)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


# ── 라이브 하네스 준비(이슈 #20228 판 4) ─────────────────────────────────
#
# 종류 live 가 PC 에서 돌려면 node·Playwright 모듈·Chromium headless shell 이 있어야 한다. 읽기만 한다.

def _json_dict(path):
    text = _try(_read, path)
    data = _try(json.loads, text) if text is not None else None
    return data if isinstance(data, dict) else None


def playwright_module(*, env=None, root=None):
    """Playwright 모듈 디렉터리 — `PLAYWRIGHT_MODULE`(디렉터리일 때) → `<root>/node/node_modules/playwright`. 없으면 `""`."""
    env = os.environ if env is None else env
    local = PW_DIR if root is None else os.path.join(root, "node", "node_modules", "playwright")
    for cand in (env.get("PLAYWRIGHT_MODULE") or "", local):
        if cand and os.path.isdir(cand):
            return cand
    return ""


def _browser_revs(mod):
    """`browsers.json` 의 headless shell·chromium revision. 모듈 옆 playwright-core 가 먼저, 없으면 모듈 안."""
    data = None
    for cand in (os.path.join(os.path.dirname(mod), "playwright-core", "browsers.json"),
                 os.path.join(mod, "node_modules", "playwright-core", "browsers.json")):
        if os.path.isfile(cand):
            data = _json_dict(cand)
            break
    revs = {"chromium-headless-shell": None, "chromium": None}
    items = (data or {}).get("browsers")
    for item in items if isinstance(items, list) else ():
        if isinstance(item, dict) and item.get("name") in revs:
            rev = item.get("revision")
            if isinstance(rev, str) and _REV_RE.fullmatch(rev):
                revs[item["name"]] = rev
    return revs["chromium-headless-shell"], revs["chromium"]


def live_tools(*, env=None, home=None, root=None, which=shutil.which, runner=default_runner):
    """라이브 하네스를 돌릴 준비 — node(자리·판), Playwright(자리·판·브라우저 revision 과 깔렸는지), openssl·시스템 Chrome 자리.

    못 읽은 칸은 None 이나 `""` 다. `chrome` 은 `channel: 'chrome'` 하네스가 쓰는 시스템 Chrome 이다."""
    env = os.environ if env is None else env
    home = home or os.path.expanduser("~")
    node = None
    node_path = which("node")
    if node_path:
        rc, out, _err = runner([node_path, "--version"], timeout=10)
        text = out.strip()
        text = text[1:] if text.startswith("v") else text
        node = {"path": node_path, "version": text if rc == 0 and _ver2(text) else None}
    pw = None
    mod = playwright_module(env=env, root=root)
    if mod:
        version = ((_json_dict(os.path.join(mod, "package.json")) or {}).get("version"))
        shell_rev, full_rev = _browser_revs(mod)
        cache = env.get("PLAYWRIGHT_BROWSERS_PATH") or os.path.join(home, ".cache", "ms-playwright")
        pw = {"path": mod, "version": version if isinstance(version, str) and _ver2(version) else None,
              "shell_rev": shell_rev,
              "shell": bool(shell_rev) and os.path.isdir(os.path.join(cache, "chromium_headless_shell-" + shell_rev)),
              "full_rev": full_rev,
              "full": bool(full_rev) and os.path.isdir(os.path.join(cache, "chromium-" + full_rev))}
    return {"node": node, "playwright": pw, "openssl": which("openssl") or "", "chrome": which("google-chrome") or ""}


def _inbox(root, repo):
    return os.path.join(os.path.abspath(root), repo + ".git")


def _work(root, repo):
    return os.path.join(os.path.abspath(root), "repo", repo)


def _run_dir(root, rid):
    return os.path.join(os.path.abspath(root), "runs", rid)


def _sync_dir(root, repo):
    return os.path.join(os.path.abspath(root), "sync", repo)


def _first_line(text):
    lines = (text or "").strip().splitlines()
    return lines[0] if lines else ""


def _write_atomic(path, data, mode=0o600):
    """같은 디렉터리 임시 파일에 쓰고 fsync 한 뒤 `os.replace` — 읽는 쪽은 반쯤 쓴 파일을 보지 않는다."""
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fchmod(fh.fileno(), mode)
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _write_json(path, obj):
    _write_atomic(path, (json.dumps(obj, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


@contextlib.contextmanager
def _locked(root, name):
    d = os.path.join(root, "locks")
    os.makedirs(d, exist_ok=True)
    fd = os.open(os.path.join(d, name), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _load(root, rid):
    st = _read_json(os.path.join(_run_dir(root, rid), "state.json"))
    return st if isinstance(st, dict) and st.get("id") == rid else None


def _save(root, st):
    _write_json(os.path.join(_run_dir(root, st["id"]), "state.json"), st)


def _all_states(root):
    try:
        names = sorted(os.listdir(os.path.join(root, "runs")))
    except OSError:
        return []
    found = []
    for name in names:
        if RUN_ID_RE.fullmatch(name):
            st = _load(root, name)
            if st is not None:
                found.append(st)
    return found


def _rejected(code, reason):
    return {"ok": False, "code": code, "reason": reason}


def _parse_show(text):
    got = {}
    for line in (text or "").splitlines():
        key, eq, val = line.partition("=")
        if eq:
            got[key.strip()] = val.strip()
    return got


def _close(root, st, state, now, rc=None, end_reason=None):
    st.update(state=state, rc=rc, end_reason=end_reason, ended=now)
    _save(root, st)
    _drop_tmp(st)


def _live(root, runner, now=None):
    """`running` 실행마다 유닛 상태를 읽어, 끝난 것은 닫고 아직 도는 것만 돌려준다(dispatch 잠금 안에서 부른다).

    유닛 상태를 못 읽으면(사용자 매니저가 바쁘거나 안 닿음) 도는 것으로 둔다 — 끝남으로 읽으면 도는 실행의 결과를
    버리고 그 자리를 남에게 준다. 다음 호출이 다시 본다."""
    now = time.time() if now is None else now
    live = []
    for st in _all_states(root):
        if st.get("state") != "running":
            continue
        unit = unit_name(st["id"])
        rc, out, _err = runner(["systemctl", "--user", "show", "-p", "ActiveState", "-p", "Result", unit])
        show = _parse_show(out) if rc == 0 else {}
        active = show.get("ActiveState")
        if not active or active in LIVE_STATES:
            live.append(st)
            continue
        end = _read_json(os.path.join(_run_dir(root, st["id"]), "end.json"))
        if isinstance(end, dict) and end.get("end_reason"):
            _close(root, st, "lost", now, end_reason=str(end["end_reason"]))
        elif isinstance(end, dict):
            _close(root, st, "done", now, rc=end.get("rc"))
        elif st.get("cancel_requested"):
            _close(root, st, "cancelled", now, end_reason="cancel-requested")
        else:
            _close(root, st, "lost", now, end_reason="unit-ended-without-result: %s/%s"
                   % (active, show.get("Result") or "-"))
        runner(["systemctl", "--user", "reset-failed", unit])          # 실패 무시 — 실패로 끝난 유닛만 남아 있다
    return live


def _gc(root, runner, now, agent_path=None, python=None):
    """끝난 지 `KEEP_ENDED_S` 넘은 실행 디렉터리와 그 ref 를 지운다(dispatch 잠금 안에서 부른다). 씨앗 ref(`KEEP_REFS`)는
    건드리지 않는다 — 그것마저 지우면 다음 push 가 저장소 전체를 다시 보낸다. 끝에 받는 저장소 손질을 띄운다(`_maint_due`)."""
    _maint_due(root, runner, now, agent_path or os.path.abspath(__file__), python or sys.executable)
    for st in _all_states(root):
        ended = st.get("ended")
        if st.get("state") == "running" or not isinstance(ended, (int, float)) or now - ended <= KEEP_ENDED_S:
            continue
        rid, repo = st["id"], st.get("repo")
        _drop_tmp(st)                                                  # 닫을 때 지웠어야 한다 — 남은 것만
        if isinstance(repo, str) and REPO_RE.fullmatch(repo):
            runner(["git", "-C", _inbox(root, repo), "update-ref", "-d", RUN_REFS + rid])
            work = _work(root, repo)
            if os.path.isdir(work):
                with _locked(root, "repo-" + repo):
                    runner(["git", "-C", work, "update-ref", "-d", RUN_REFS + rid])
                    shutil.rmtree(_run_dir(root, rid), ignore_errors=True)
                    runner(["git", "-C", work, "worktree", "prune"])
                continue
        shutil.rmtree(_run_dir(root, rid), ignore_errors=True)


def _inboxes(root):
    """`<root>/<키>.git` 의 저장소 키들(이름순)."""
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [n[:-4] for n in names if n.endswith(".git") and REPO_RE.fullmatch(n[:-4])
            and os.path.isdir(os.path.join(root, n))]


def maint_argv(root, repo, agent_path, python):
    """받는 저장소 손질 유닛(`watchdog-pc-maint-<키>`)의 systemd-run 인자. 이름이 하나라 이미 돌면 띄우기가 실패한다(겹치지
    않는다). 낮은 우선순위로 돌고 끝나면 거둔다."""
    log = os.path.join(_inbox(root, repo), MAINT_LOG)
    return ["systemd-run", "--user", "--unit=watchdog-pc-maint-" + repo, "--collect",
            "--property=Nice=19", "--property=IOSchedulingClass=idle",
            "--property=RuntimeMaxSec=%d" % (2 * GIT_TIMEOUT_S + 60),
            "--property=StandardOutput=append:" + log, "--property=StandardError=append:" + log,
            "--property=UnsetEnvironment=SSH_CONNECTION SSH_CLIENT SSH_ORIGINAL_COMMAND SSH_TTY",
            python, agent_path, "_maint", repo]


def _maint_due(root, runner, now, agent_path, python):
    """손질한 지 `MAINT_EVERY_S` 가 지난 inbox 마다 손질 유닛을 띄운다 — 돌기를 기다리지 않는다. dispatch 잠금을 쥔 채
    부르므로 repack 을 여기서 돌지 않는다(그동안 submit·poll 이 서고, 관제소의 ssh 시한이 먼저 끝난다). 띄우기 전에
    표지 mtime 을 `now` 로 바꾼다 — 띄우기가 실패해도 하루 한 번만 다시 해 본다. 실패는 무시한다."""
    for repo in _inboxes(root):
        stamp = os.path.join(_inbox(root, repo), MAINT_STAMP)
        try:
            if now - os.stat(stamp).st_mtime < MAINT_EVERY_S:
                continue
        except FileNotFoundError:
            pass
        except OSError:
            continue
        try:
            with open(stamp, "a"):
                pass
            os.utime(stamp, (now, now))
        except OSError:
            continue
        runner(maint_argv(root, repo, agent_path, python))


def maintain(root, repo, *, runner):
    """받는 저장소 손질(`_maint`, 유닛 안) — 작은 pack 과 느슨한 객체를 기하 repack 으로 묶고, 2주 지난 닿지 않는 느슨한
    객체를 지운다. `--geometric=2` 는 나머지 합의 두 배가 넘는 큰 바탕 pack 을 다시 싸지 않는다. ref 는 건드리지 않는다.
    git 마다 `GIT_TIMEOUT_S` 시한이고 실패는 한 줄 남기고 넘어간다. 늘 0."""
    inbox = _inbox(root, repo)
    if not os.path.isdir(inbox):
        return 0
    for argv in (["git", "-C", inbox, "repack", "-d", "-l", "--geometric=2", "-q"],
                 ["git", "-C", inbox, "prune", "--expire=2.weeks.ago"]):
        rc, _out, err = runner(argv, timeout=GIT_TIMEOUT_S)
        sys.stdout.write("pcagent _maint %s: %s rc=%d%s\n" % (repo, argv[3], rc,
                                                              (" — " + _first_line(err)) if rc else ""))
    sys.stdout.flush()
    return 0


def receive_pack_argv(root, repo):
    """관제소의 `git push` 를 받는 명령. inbox 가 없으면 bare 로 만든다.

    새 inbox 와 이미 있는 inbox 모두 `receive.autogc false` 로 둔다 — 받은 뒤 도는 자동 repack 이 500 MiB 넘는 pack 을
    다시 싸느라 push 를 시한 너머로 붙든다. 이미 그 값이면 쓰지 않는다(나란한 push 가 설정 파일 잠금을 다투지 않게).
    설정을 못 바꿔도 push 는 받는다."""
    if not REPO_RE.fullmatch(repo):
        raise Refusal("bad-request", "저장소 키 모양이 아니다")
    inbox = _inbox(root, repo)
    if not os.path.isdir(inbox):
        os.makedirs(os.path.dirname(inbox), exist_ok=True)
        subprocess.run(["git", "init", "--bare", "--quiet", inbox], check=True, capture_output=True)
        with contextlib.suppress(OSError):                # 새 inbox 는 하루 뒤에 처음 손질한다
            with open(os.path.join(inbox, MAINT_STAMP), "a"):
                pass
    got = subprocess.run(["git", "-C", inbox, "config", "--get", "receive.autogc"], capture_output=True)
    if got.stdout.strip() != b"false":
        subprocess.run(["git", "-C", inbox, "config", "receive.autogc", "false"], capture_output=True)
    return ["git", "receive-pack", inbox]


def tmpfs_free(path="/tmp", *, mounts="/proc/self/mounts", statvfs=os.statvfs):
    """`path` 가 tmpfs 마운트 자리면 그 여유 바이트, 아니면(또는 못 읽으면) None. 같은 자리에 여러 번 마운트됐으면
    마지막 줄이 보이는 쪽이다."""
    try:
        with open(mounts, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return None
    fstype = None
    for line in lines:
        cols = line.split()
        if len(cols) >= 3 and cols[1] == path:
            fstype = cols[2]
    if fstype != "tmpfs":
        return None
    try:
        sv = statvfs(path)
    except OSError:
        return None
    return sv.f_bavail * sv.f_frsize


_MEASURE = object()                                  # `tmp_place` 의 `free` 를 안 줬다 — 그때 잰다


def tmp_place(root, rid, mem_mb, *, free=_MEASURE, uid=None):
    """실행 `rid` 의 임시 자리. tmpfs 여유(`free`, 안 주면 `tmpfs_free()`)가 `max(mem_mb, TMPFS_FLOOR)` 이상이면
    `<TMP_PARENT>/<rid>`, 아니면 `<run>/tmp`. `free=None` 은 넉넉한 tmpfs 가 없다는 뜻이다.

    `/tmp` 는 남과 함께 쓰므로 부모 자리가 디렉터리이고 심링크가 아니고 주인이 그 uid 일 때만 쓴다 — 아니면 디스크로 물러난다."""
    disk = os.path.join(_run_dir(root, rid), "tmp")
    if free is _MEASURE:
        free = tmpfs_free()
    if free is None or free < max(mem_mb << 20, TMPFS_FLOOR):
        return disk
    uid = os.getuid() if uid is None else uid
    parent = TMP_PARENT % uid
    try:
        os.makedirs(parent, mode=0o700, exist_ok=True)
        info = os.lstat(parent)
    except OSError:
        return disk
    if not stat_mod.S_ISDIR(info.st_mode) or info.st_uid != uid:      # S_ISDIR 은 lstat 이라 심링크를 거른다
        return disk
    return os.path.join(parent, rid)


def _drop_tmp(st):
    """실행의 tmpfs 임시 자리를 지운다 — 메모리라 `KEEP_ENDED_S` 를 기다리지 않는다. 디스크 자리는 실행 디렉터리와 함께 간다."""
    tmp, rid = st.get("tmp"), st.get("id")
    if isinstance(tmp, str) and isinstance(rid, str) and RUN_ID_RE.fullmatch(rid) \
            and tmp == os.path.join(TMP_PARENT % os.getuid(), rid):
        shutil.rmtree(tmp, ignore_errors=True)


def run_env(root, req, environ, tmp=None):
    """유닛에 줄 환경. 요청 `env` 의 `sync:<이름>` 값은 받아 둔 묶음 경로로 바꾼다. 실행 자리 셋(`TMPDIR`·`WATCHDOG_HOME`·
    `WATCHDOG_PCRUN_OUT`)과 표지 셋은 요청이 덮지 못한다.
    `tmp` 는 `tmp_place` 가 고른 임시 자리다(안 주면 `<run>/tmp`). 표지 `WATCHDOG_PCRUN_INSIDE` 는 되보내기 막이라
    타워 쪽 `pcrun.run_local` 도 붙이고, `WATCHDOG_PCRUN_PC` 는 PC 에서 돈다는 뜻이라 여기만 붙인다(레인 시한 1800 이 이것을 본다 — 값은 참·거짓으로 읽히니 바꾸지 않는다).
    `WATCHDOG_PCRUN_PC_NAME` 은 이 PC 의 등록 이름이다(submit 요청 `pc_name`, 「실행 위치」 줄이 쓴다)."""
    rdir = _run_dir(root, req["id"])
    env = {"PATH": environ.get("PATH") or "/usr/local/bin:/usr/bin:/bin",
           "HOME": environ.get("HOME") or os.path.expanduser("~"),
           "LANG": environ.get("LANG") or "C.UTF-8", "PYTHONUNBUFFERED": "1"}
    for key, val in req.get("env", {}).items():
        if val.startswith("sync:") and NAME_RE.fullmatch(val[5:]):
            val = os.path.join(_sync_dir(root, req["repo"]), val[5:])
        env[key] = val
    env.update(TMPDIR=tmp or os.path.join(rdir, "tmp"), WATCHDOG_HOME=os.path.join(rdir, "wdhome"),
               WATCHDOG_PCRUN_INSIDE="1", WATCHDOG_PCRUN_PC="1", WATCHDOG_PCRUN_PC_NAME=req.get("pc_name") or "",
               WATCHDOG_PCRUN_OUT=os.path.join(rdir, "out"))
    return env


def _disk_free(path):
    sv = os.statvfs(path)
    return sv.f_bavail * sv.f_frsize


def _mem_avail_mb():
    try:
        return parse_meminfo(_read("/proc/meminfo"))["avail"] >> 20
    except _FOLDED:
        return None


def _view(st):
    return {"ok": True, "id": st["id"], "state": st.get("state"), "rc": st.get("rc"),
            "end_reason": st.get("end_reason"), "started": st.get("started")}


def submit(root, req, *, runner, now, stat_fn=stat, disk_free=None, mem_fn=None, agent_path=None, python=None):
    """일 한 건을 받아 유닛으로 띄운다. 값싼 검사와 흔한 거절이 먼저다. 거절은 상태 파일을 남기지 않는다."""
    try:
        req = validate_submit(req)
    except Refusal as exc:
        return _rejected(exc.code, exc.reason)
    rid, repo = req["id"], req["repo"]
    with _locked(root, "dispatch"):
        _gc(root, runner, now, agent_path, python)
        if _load(root, rid) is not None:                # 같은 id 를 다시 보내면 poll 처럼 답한다
            _live(root, runner, now)
            return _view(_load(root, rid))
        if not accepting(root):
            return _rejected("closed", "이 PC 는 일을 안 받는다(PC 앞에서 close)")
        st = stat_fn()
        code = cond_refusal(req["cond"], st.get("mains"), st.get("addrs"))
        if code:
            return _rejected(code, "전원에 안 꽂혔다" if code == "power" else "요청한 망에 없다: " + req["cond"]["net"])
        free = (disk_free or _disk_free)(os.path.expanduser("~"))
        if free < DISK_FLOOR:
            return _rejected("disk", "홈 디스크 여유가 %d GiB 다" % (free >> 30))
        missing = needs_missing(req["needs"], env=req["env"])
        if missing:
            return _rejected("needs", "없다: " + ", ".join(missing))
        if admit(_live(root, runner, now), req["priority"], req["slots"], req["line"]):
            return _rejected("busy", "빈 자리가 없다")
        avail = (mem_fn or _mem_avail_mb)()
        if avail is not None and avail - req["mem_mb"] < MEM_FLOOR_MB:
            return _rejected("memory", "쓸 수 있는 메모리가 %d MB 다" % avail)
        rc, out, _err = runner(["git", "-C", _inbox(root, repo), "rev-parse", "--verify", "--quiet",
                                RUN_REFS + rid + "^{commit}"])
        if rc != 0 or out.strip() != req["sha"]:
            return _rejected("bad-request", "push 가 먼저다: %s%s 가 요청 sha 를 가리키지 않는다" % (RUN_REFS, rid))
        for name in req["sync"]:
            if not os.path.exists(os.path.join(_sync_dir(root, repo), name)):
                return _rejected("bad-request", "sync 가 먼저다: " + name)

        rdir = _run_dir(root, rid)
        tmp = tmp_place(root, rid, req["mem_mb"])
        os.makedirs(tmp, mode=0o700, exist_ok=True)                   # `<run>/tmp` 를 고르면 이것이 그 자리를 만든다
        st = dict(req, state="running", started=now, rc=None, end_reason=None, cancel_requested=False, tmp=tmp)
        _save(root, st)
        os.makedirs(os.path.join(rdir, "wdhome"), exist_ok=True)
        os.makedirs(os.path.join(rdir, "out"), exist_ok=True)            # 캡처 자리 — 끝난 뒤 `results` 가 보낸다
        argv = unit_argv(rid, rdir, req, run_env(root, req, os.environ, tmp=tmp),
                         agent_path or os.path.abspath(__file__), python or sys.executable)
        rc, out, err = runner(argv)
        if rc != 0:
            _close(root, st, "lost", now, end_reason="launch-failed: " + (_first_line(err) or _first_line(out)
                                                                         or "rc %d" % rc))
            return _rejected("error", st["end_reason"])
        return {"ok": True, "id": rid, "state": "running"}


def poll(root, rid, *, runner):
    with _locked(root, "dispatch"):
        _live(root, runner)
        st = _load(root, rid)
    return _view(st) if st is not None else _rejected("bad-request", "모르는 실행: " + rid)


def cancel(root, rid, *, runner):
    """도는 실행이면 유닛에 stop 을 보내고 `cancel_requested` 를 적는다. 닫는 것은 다음 `_live` 다."""
    with _locked(root, "dispatch"):
        _live(root, runner)
        st = _load(root, rid)
        if st is None:
            return _rejected("bad-request", "모르는 실행: " + rid)
        if st.get("state") == "running":
            runner(["systemctl", "--user", "stop", "--no-block", unit_name(rid)])
            st["cancel_requested"] = True
            _save(root, st)
    return {"ok": True, "id": rid, "state": st.get("state")}


def log_bytes(root, rid, offset, out):
    """`out.log` 를 `offset` 부터 원본 바이트로 `out` 에 잇는다. 아직 없으면 아무것도 안 쓴다."""
    try:
        fh = open(os.path.join(_run_dir(root, rid), "out.log"), "rb")
    except FileNotFoundError:
        return None
    with fh:
        fh.seek(offset)
        shutil.copyfileobj(fh, out, 65536)
    out.flush()
    return None


def _out_size(top):
    total = 0
    for dirpath, _dirs, files in os.walk(top):
        for f in files:
            p = os.path.join(dirpath, f)
            if os.path.isfile(p) and not os.path.islink(p):
                total += os.path.getsize(p)
    return total


def _plain_only(info):
    return info if info.isfile() or info.isdir() else None


def results(root, rid, out):
    """끝난 실행의 캡처 자리 `<run>/out` 을 tar.gz 로 `out` 에 잇는다(구성원 이름 `out/…`, 일반 파일·디렉터리만).
    거절이면 아무것도 쓰지 않고 거절 사전을 돌려준다. 자리가 없으면 빈 묶음. 상태를 바꾸지 않아 잠금을 잡지 않는다 —
    끝난 실행의 `out/` 은 `_gc` 말고는 아무도 안 바꾼다."""
    st = _load(root, rid)
    if st is None:
        return _rejected("bad-request", "모르는 실행: " + rid)
    if st.get("state") == "running":
        return _rejected("bad-request", "아직 도는 실행이다: " + rid)
    top = os.path.join(_run_dir(root, rid), "out")
    plain = os.path.isdir(top) and not os.path.islink(top)
    size = _out_size(top) if plain else 0
    if size > RESULTS_MAX:
        return _rejected("too-big", "캡처 자리가 %d MiB 다(상한 %d MiB)" % (size >> 20, RESULTS_MAX >> 20))
    with tarfile.open(fileobj=out, mode="w|gz") as tf:
        if plain:
            tf.add(top, arcname="out", filter=_plain_only)
    out.flush()
    return None


def seed_has(root, repo, *, runner):
    """받는 저장소의 `refs/pcrun/` 아래 ref 가 가리키는 커밋들 -> `{"ok": True, "has": 씨앗 ref 가 있나, "shas": [...]}`.

    `shas` 는 씨앗(`KEEP_REFS`) 먼저, 그다음 실행 ref 를 이름 역순(새것 먼저)으로, 겹침 없이 `SEED_SHAS_MAX` 개까지다.
    push 는 받는 쪽이 알린 ref 가운데 보내는 쪽에 객체가 있는 것만 바탕으로 쓰므로, 관제소가 그 가운데 제게 있는 것이
    하나라도 있는지 본다 — 씨앗이 관제소에서 이미 지워진 커밋을 가리키면 push 는 다시 저장소 전체다. 저장소가 없으면 빈 목록."""
    inbox = _inbox(root, repo)
    if not os.path.isdir(inbox):
        return {"ok": True, "has": False, "shas": []}
    rc, out, err = runner(["git", "-C", inbox, "for-each-ref", "--format=%(refname) %(objectname)", "refs/pcrun/"])
    if rc != 0:
        return _rejected("error", "씨앗 ref 를 못 읽었다: " + (_first_line(err) or "rc %d" % rc))
    keep, run = [], []
    for line in out.splitlines():
        ref, _, sha = line.strip().partition(" ")
        if not (HEX40_RE.fullmatch(sha) or HEX64_RE.fullmatch(sha)):
            continue
        if ref.startswith(KEEP_REFS):
            keep.append(sha)
        elif ref.startswith(RUN_REFS):
            run.append((ref, sha))
    shas = []
    for sha in keep + [sha for _ref, sha in sorted(run, reverse=True)]:
        if sha not in shas:
            shas.append(sha)
    return {"ok": True, "has": bool(keep), "shas": shas[:SEED_SHAS_MAX]}


def sync_has(root, repo, name, digest):
    d = _sync_dir(root, repo)
    have = _try(_read, os.path.join(d, name + ".sha256"))
    same = have is not None and have.strip() == digest and os.path.exists(os.path.join(d, name))
    return {"ok": True, "same": same}


def _member_ok(info, name):
    parts = info.name.split("/")
    if info.name.startswith("/") or ".." in parts or "" in parts[:-1]:
        return False
    if not (info.name == name or info.name.startswith(name + "/")):
        return False
    return info.isfile() or info.isdir()


def unpack_members(tf, dest, name, *, allow_empty=False):
    """구성원을 하나씩 검사한 뒤 손으로 푼다 — 일반 파일·디렉터리만, 경로는 `<이름>` 아래만.
    `allow_empty` 가 참이면 빈 묶음도 받는다(`results` 의 캡처 자리가 비었을 때)."""
    members = tf.getmembers()
    bad = [m.name for m in members if not _member_ok(m, name)]
    if bad:
        raise Refusal("bad-request", "묶음에 받을 수 없는 구성원이 있다: " + bad[0][:200])
    if not members and not allow_empty:
        raise Refusal("bad-request", "묶음에 %s 가 없다" % name)
    for m in members:
        path = os.path.join(dest, *[p for p in m.name.split("/") if p])
        if m.isdir():
            os.makedirs(path, exist_ok=True)
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        src = tf.extractfile(m)
        with open(path, "wb") as fh:
            shutil.copyfileobj(src, fh, 65536)
        os.chmod(path, 0o755 if m.mode & 0o111 else 0o644)


def _remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.unlink(path)


def sync_put(root, repo, name, digest, stream):
    """tar.gz 묶음을 받아 `<root>/sync/<키>/<이름>` 을 통째로 바꾼다. 바이트의 sha256 이 `digest` 와 달라도,
    구성원 하나라도 어긋나도 옛 것을 그대로 둔다."""
    d = _sync_dir(root, repo)
    os.makedirs(d, exist_ok=True)
    stage = os.path.join(d, "." + name + ".new")
    with _locked(root, "sync-" + repo):
        fd, blob = tempfile.mkstemp(prefix="." + name + ".", suffix=".tgz", dir=d)
        try:
            h = hashlib.sha256()
            with os.fdopen(fd, "wb") as fh:
                while True:
                    chunk = stream.read(65536)
                    if not chunk:
                        break
                    h.update(chunk)
                    fh.write(chunk)
            if h.hexdigest() != digest:
                return _rejected("bad-request", "받은 바이트의 sha256 이 다르다")
            _remove(stage)
            os.makedirs(stage)
            try:
                with tarfile.open(blob, mode="r:gz") as tf:
                    unpack_members(tf, stage, name)
            except Refusal as exc:
                return _rejected(exc.code, exc.reason)
            except (tarfile.TarError, EOFError, OSError, zlib.error) as exc:
                return _rejected("bad-request", "묶음을 풀 수 없다: %s" % exc)
            target = os.path.join(d, name)
            _remove(os.path.join(d, name + ".sha256"))           # 바꾸는 사이에는 「받았다」로 안 읽힌다
            _remove(target)
            os.replace(os.path.join(stage, name), target)
            _write_atomic(os.path.join(d, name + ".sha256"), (digest + "\n").encode("ascii"))
            return {"ok": True, "same": True}
        finally:
            with contextlib.suppress(OSError):
                os.unlink(blob)
            shutil.rmtree(stage, ignore_errors=True)


def _execute(argv, cwd, log_path):
    """명령을 돌려 rc 를 준다. 표준 출력·오류는 `out.log` 에 잇는다. 신호로 죽으면 128 + 번호, 못 띄우면 셸처럼 127·126."""
    with open(log_path, "ab") as log:
        try:
            rc = subprocess.run(argv, cwd=cwd, env=dict(os.environ), stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT).returncode
        except OSError as exc:
            log.write(("pcagent: 명령을 못 띄웠다 — %s: %s\n" % (type(exc).__name__, exc)).encode("utf-8"))
            return 127 if isinstance(exc, FileNotFoundError) else 126
    return rc if rc >= 0 else 128 - rc


def run_unit(root, rid, *, runner):
    """유닛 안에서 실행 한 건을 돈다(`_run`). 늘 0 — 명령의 결과는 `end.json` 에 남긴다.

    작업 저장소를 바꾸는 git 은 `repo-<키>` 잠금 안에서, 명령은 잠금 밖에서. `[<wt>/<cmd[0]>, …]` 로 잇는다 —
    cmd[0] 을 PATH 로 찾지 않으니 늘 내려받은 트리 안의 파일이 돈다."""
    st = _load(root, rid)
    if st is None:
        sys.stderr.write("pcagent _run: 상태 파일이 없거나 읽히지 않는다: %s\n" % rid)
        return 0
    rdir, repo = _run_dir(root, rid), st["repo"]
    wt, work = os.path.join(rdir, "wt"), _work(root, repo)
    reason = None
    try:
        with _locked(root, "repo-" + repo):
            rc, err = 0, ""
            if not os.path.isdir(os.path.join(work, ".git")):
                os.makedirs(work, exist_ok=True)
                rc, _, err = runner(["git", "init", "--quiet", work], timeout=GIT_TIMEOUT_S)
            if rc == 0:
                # 씨앗도 함께 받는다 — 실행 ref 가 `_gc` 로 다 지워져도 작업 저장소의 객체가 ref 로 남는다(glob 은
                # 맞는 ref 가 없어도 git 이 받는다)
                rc, _, err = runner(["git", "-C", work, "fetch", "--no-tags", "--quiet", _inbox(root, repo),
                                     "+%s%s:%s%s" % (RUN_REFS, rid, RUN_REFS, rid),
                                     "+%s*:%s*" % (KEEP_REFS, KEEP_REFS)], timeout=GIT_TIMEOUT_S)
            if rc == 0:
                rc, _, err = runner(["git", "-C", work, "worktree", "add", "--quiet", "--detach", wt, st["sha"]],
                                    timeout=GIT_TIMEOUT_S)
        if rc != 0:
            reason = "prepare-failed: " + (_first_line(err) or "rc %d" % rc)
        else:
            rc, out, _ = runner(["git", "-C", wt, "rev-parse", "HEAD", "HEAD^{tree}"])
            if rc != 0 or out.split() != [st["sha"], st["tree"]]:
                reason = "tree-mismatch"
        if reason:
            end = {"rc": None, "end_reason": reason}
        else:
            argv = [os.path.join(wt, st["cmd"][0])] + list(st["cmd"][1:]) + list(st["args"])
            end = {"rc": _execute(argv, wt, os.path.join(rdir, "out.log")), "end_reason": None}
        _write_json(os.path.join(rdir, "end.json"), end)
    finally:
        _drop_tmp(st)
        if os.path.lexists(wt):
            with _locked(root, "repo-" + repo):
                runner(["git", "-C", work, "worktree", "remove", "--force", wt], timeout=GIT_TIMEOUT_S)
    return 0


# ── 관제소의 사본 받기(이슈 #20676) ──────────────────────────────────────

def _stamp_ok(text, fmt):
    try:
        datetime.datetime.strptime(text, fmt)
    except ValueError:
        return False
    return True


def _copy_rel(text):
    """rsync 의 자리 글 → (사본 폴더 아래 상대 경로, 폴더인가). `COPY_ROOTS` 밖이거나 위로 올라가는 글은 거절."""
    rel = text[:-1] if text.endswith("/") else text
    _need(not any(ord(c) < 32 or ord(c) == 127 for c in rel), "자리에 제어 문자가 있다")
    _need(not any(part in ("", ".", "..") for part in rel.split("/")), "자리는 사본 폴더 아래의 상대 경로다")
    _need(any(rel == top or rel.startswith(top + "/") for top in COPY_ROOTS), "사본이 받는 자리가 아니다")
    return rel, text.endswith("/") or rel in COPY_ROOTS


def rsync_plan(words):
    """`copy-rsync` 뒤의 낱말 → (rsync 에 그대로 넘길 옵션, 자리, 폴더인가, trash 날짜 또는 None). 모르는 것은 모두 거절한다.

    보내기(`--sender`)와 자리를 바꾸는 옵션(`--temp-dir`·`--link-dest`·`--log-file` 등)은 목록에 없어서 걸린다. 지우기는 `-b`·
    `--backup-dir` 과 한 벌일 때만 받는다. `--backup-dir` 은 자리에서 사본 폴더까지 올라가 `trash/<날짜>/<자리>` 로 내려오는
    한 꼴뿐이다 — rsync 가 상대 경로를 자리 기준으로 풀어서, 깊이가 다르면 `../` 수가 달라진다."""
    _need(len(words) >= 4 and words[0] == "--server" and words[-2] == ".", "rsync 받는 쪽 꼴이 아니다")
    _need(_RSYNC_FLAGS_RE.fullmatch(words[1]), "허락하지 않은 rsync 글자 옵션")
    rel, is_dir = _copy_rel(words[-1])
    flags, day, seen = [words[1]], None, set()
    rest = iter(words[2:-2])
    for word in rest:
        name = word.partition("=")[0]
        _need(name not in seen, "같은 rsync 옵션이 두 번 있다")
        seen.add(name)
        if word == "--partial-dir":
            _need(next(rest, "") == RSYNC_PARTIAL, "허락하지 않은 partial-dir")
            flags += [word, RSYNC_PARTIAL]
        elif word == "--backup-dir":
            value, up = next(rest, ""), "../" * (rel.count("/") + 1) + "trash/"
            day = value[len(up):len(up) + 8]
            _need(value == up + day + "/" + rel and _DAY_RE.fullmatch(day) and _stamp_ok(day, "%Y%m%d"),
                  "허락하지 않은 backup-dir")
        else:
            _need(word in _RSYNC_PLAIN or _RSYNC_NUM_RE.fullmatch(word), "허락하지 않은 rsync 옵션")
            flags.append(word)
    _need(words[1].startswith("-b") == ("--delete" in seen) == (day is not None), "지우기는 trash 로 옮기는 꼴만 받는다")
    _need(day is None or is_dir, "지우기의 자리는 폴더다")
    return flags, rel, is_dir, day


def _copy_dir(root, rel=""):
    """사본 폴더(또는 그 아래 `rel`)의 실경로. 없는 폴더는 0700 으로 만든다. `copy` 자체는 다른 디스크로 가는 심링크여도
    되지만 그 아래에서 심링크나 파일을 지나면 거절한다 — 그래야 낸 경로가 늘 사본 폴더 안이다."""
    top = os.path.join(os.path.abspath(root), "copy")
    if not os.path.isdir(top):
        os.makedirs(top, 0o700)
    cur = os.path.realpath(top)
    if stat_mod.S_IMODE(os.stat(cur).st_mode) != 0o700:
        os.chmod(cur, 0o700)
    for part in rel.split("/") if rel else ():
        cur = os.path.join(cur, part)
        try:
            os.mkdir(cur, 0o700)
        except FileExistsError:
            _need(stat_mod.S_ISDIR(os.lstat(cur).st_mode), "사본 자리로 가는 길에 폴더가 아닌 것이 있다")
    return cur


def _go_idle():
    """이 프로세스와 뒤이어 갈아 끼울 명령을 가장 낮은 우선순위로 — 사본이 이 PC 의 시험을 늦추지 않게."""
    with contextlib.suppress(OSError):
        os.nice(19)
    if shutil.which("ionice"):
        default_runner(["ionice", "-c3", "-p", str(os.getpid())], timeout=10)


def copy_rsync_argv(root, words):
    """받는 쪽 rsync 명령. 자리와 backup-dir 을 확인한 절대 경로로 바꿔 넣는다 — 상대 `../` 를 rsync 가 다시 풀지 않는다."""
    flags, rel, is_dir, day = rsync_plan(words)
    if is_dir:
        dest = _copy_dir(root, rel) + "/"
    else:
        head, _, leaf = rel.rpartition("/")
        dest = os.path.join(_copy_dir(root, head), leaf)
        _need(not os.path.islink(dest), "사본 자리가 심링크다")
    if day is not None:
        flags = flags + ["--backup-dir", _copy_dir(root, "trash/%s/%s" % (day, rel))]
    return ["rsync", "--server"] + flags + [".", dest]


def copy_receive_argv(root, repo):
    """사본 저장소의 `git push` 를 받는 명령. 없으면 bare 로 만든다(만들다 끊긴 것은 `git init` 이 이어 채운다)."""
    path = os.path.join(_copy_dir(root, "repo"), repo + ".git")
    _need(not os.path.islink(path), "사본 저장소 자리가 심링크다")
    if not os.path.isfile(os.path.join(path, "HEAD")):
        subprocess.run(["git", "init", "--bare", "--quiet", path], check=True, capture_output=True)
    for key, want in COPY_GIT_CONF:
        got = subprocess.run(["git", "-C", path, "config", "--local", "--get", key], capture_output=True)
        if got.stdout.decode("utf-8", "replace").strip() != want:
            subprocess.run(["git", "-C", path, "config", "--local", key, want], capture_output=True)
    return ["git", "receive-pack", path]


def _keeps(keep):
    return sorted(n for n in os.listdir(keep) if _WHEN_RE.fullmatch(n) and _stamp_ok(n, "%Y%m%d-%H%M%S"))


def copy_begin(root):
    top = _copy_dir(root)
    sv = os.statvfs(top)
    mtime = _try(os.stat, os.path.join(top, "manifest.json"))
    return {"ok": True, "free": sv.f_bavail * sv.f_frsize, "size": sv.f_blocks * sv.f_frsize,
            "keeps": _keeps(_copy_dir(root, "db/keep")), "manifest_at": mtime.st_mtime if mtime else None}


def keep_drop(names, made):
    """지울 벌의 이름. 새것 여섯과, `made` 의 날 앞 사흘의 하루마다 가장 새것을 남긴다. `made` 는 늘 남는다.

    `made` 보다 나중 이름은 시계가 어긋난 적이 있다는 뜻이다. 함께 세면 그것들이 새것 여섯을 차지해 진짜 새 벌이 곧바로
    지워지므로 따로 여섯까지만 둔다."""
    past = sorted((n for n in names if n <= made), reverse=True)
    later = sorted((n for n in names if n > made), reverse=True)
    stay = {made} | set(past[:COPY_KEEP_NEWEST]) | set(later[:COPY_KEEP_NEWEST])
    today = datetime.datetime.strptime(made[:8], "%Y%m%d")
    for back in range(1, COPY_KEEP_DAYS + 1):
        day = (today - datetime.timedelta(days=back)).strftime("%Y%m%d")
        stay.update([n for n in past if n.startswith(day)][:1])
    return sorted(set(names) - stay)


def _copy_files(src, dst):
    """`src` 의 일반 파일만 `dst` 로 복사하고 수를 낸다. rsync 가 남긴 반쪽(`.rsync-partial`, 임시 파일)은 뺀다."""
    count = 0
    for top, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d != RSYNC_PARTIAL]
        into = os.path.normpath(os.path.join(dst, os.path.relpath(top, src)))
        for name in files:
            path = os.path.join(top, name)
            if _RSYNC_TEMP_RE.fullmatch(name) or not stat_mod.S_ISREG(os.lstat(path).st_mode):
                continue
            os.makedirs(into, exist_ok=True)
            shutil.copy2(path, os.path.join(into, name))
            fd = os.open(os.path.join(into, name), os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            count += 1
    return count


def copy_keep(root, when):
    """`db/cur` 를 한 벌로 굳히고 옛 벌을 걷는다. 잇지(hardlink) 않고 복사한다 — 한 벌을 열어 쓰면 다른 벌까지 바뀐다."""
    cur, keep = _copy_dir(root, "db/cur"), _copy_dir(root, "db/keep")
    target, tmp = os.path.join(keep, when), os.path.join(keep, "." + when + ".tmp")
    with _locked(root, "copy-keep"):
        for name in os.listdir(keep):                    # 끊긴 회차가 남긴 반쪽
            if name.startswith(".") and name.endswith(".tmp") and _WHEN_RE.fullmatch(name[1:-4]):
                _remove(os.path.join(keep, name))
        if os.path.lexists(target):
            return _rejected("exists", "그 때의 벌이 이미 있다")
        try:
            if not _copy_files(cur, tmp):
                return _rejected("empty", "db/cur 에 파일이 없다")
            os.rename(tmp, target)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        dropped = keep_drop(_keeps(keep), when)
        for name in dropped:
            _remove(os.path.join(keep, name))
        return {"ok": True, "kept": _keeps(keep), "dropped": dropped}


def copy_put(root, name, stream):
    """비밀값 하나를 바꿔 끼운다. `mkstemp` 가 처음부터 0600 이라 넓게 열린 틈이 없다."""
    place = os.path.join(_copy_dir(root, "secrets"), name)
    os.chmod(os.path.dirname(place), 0o700)
    if os.path.lexists(place) and not stat_mod.S_ISREG(os.lstat(place).st_mode):
        return _rejected("bad-request", "그 이름은 일반 파일이 아니다")
    data = stream.read(COPY_SECRET_MAX + 1)
    if not data or len(data) > COPY_SECRET_MAX:
        return _rejected("bad-request", "비밀값이 비었거나 1 MiB 를 넘는다")
    _write_atomic(place, data)
    return {"ok": True, "name": name, "bytes": len(data)}


def copy_done(root, stream):
    top = _copy_dir(root)
    data = stream.read(COPY_MANIFEST_MAX + 1)
    if len(data) > COPY_MANIFEST_MAX:
        return _rejected("bad-request", "요약이 8 MiB 를 넘는다")
    try:
        whole = isinstance(json.loads(data.decode("utf-8")), dict)
    except (ValueError, RecursionError):
        whole = False
    if not whole:                                        # 보내다 끊긴 글도 여기서 걸린다
        return _rejected("bad-request", "요약은 JSON 사전 하나다")
    _write_atomic(os.path.join(top, "manifest.json"), data)
    return {"ok": True, "bytes": len(data)}


def _copy_repos(root):
    place = _copy_dir(root, "repo")
    return [os.path.join(place, n) for n in sorted(os.listdir(place))
            if n.endswith(".git") and REPO_RE.fullmatch(n[:-4]) and not os.path.islink(os.path.join(place, n))]


def copy_tidy_argv(root, agent_path, python):
    log = os.path.join(_copy_dir(root), "tidy.log")
    limit = COPY_GIT_TIMEOUT_S * (1 + 3 * len(_copy_repos(root)))              # 앞의 하나는 trash 몫
    return ["systemd-run", "--user", "--unit=" + COPY_TIDY_UNIT, "--collect",
            "--property=Nice=19", "--property=IOSchedulingClass=idle", "--property=RuntimeMaxSec=%d" % limit,
            "--property=StandardOutput=append:" + log, "--property=StandardError=append:" + log,
            "--property=UnsetEnvironment=SSH_CONNECTION SSH_CLIENT SSH_ORIGINAL_COMMAND SSH_TTY",
            python, agent_path, "_copy-tidy"]


def copy_tidy(root, *, runner, agent_path=None, python=None):
    """손질 유닛을 띄우고 바로 답한다. 이름이 하나라 앞의 것이 돌면 띄우기가 지는데, 그것은 실패가 아니다."""
    rc, _out, err = runner(copy_tidy_argv(root, agent_path or os.path.abspath(__file__), python or sys.executable))
    if rc == 0:
        return {"ok": True, "started": True}
    _rc, out, _err = runner(["systemctl", "--user", "show", "-p", "ActiveState", COPY_TIDY_UNIT])
    if out.strip().partition("=")[2] in LIVE_STATES:
        return {"ok": True, "started": False}
    return _rejected("launch", _first_line(err) or "systemd-run rc %d" % rc)


def old_trash(names, today):
    """지울 `trash` 날짜. 이름이 날짜 꼴이고 오늘과 날수 차가 사흘을 넘는 것만 — 밤 11시에 버린 것도 사흘을 채운다."""
    old = []
    for name in sorted(names):
        if _DAY_RE.fullmatch(name) and _stamp_ok(name, "%Y%m%d"):
            if (today - datetime.datetime.strptime(name, "%Y%m%d").date()).days > COPY_TRASH_DAYS:
                old.append(name)
    return old


def _cruft_due(path):
    """그 저장소를 통째로 다시 쌀 차례인가 — 한 주에 한 번. 처음 본 저장소는 표시만 하고 한 주 뒤로 미룬다(첫 사본 바로 뒤에 10GB 를
    다시 싸지 않게). 하기 전에 표시한다 — 시한을 넘기는 저장소가 날마다 다시 돌지 않게."""
    mark = os.path.join(path, COPY_CRUFT_MARK)
    try:
        due = abs(time.time() - os.stat(mark).st_mtime) >= COPY_CRUFT_EVERY_S
    except FileNotFoundError:
        due = False
    else:
        if not due:
            return False
    with open(mark, "w"):
        pass
    os.utime(mark)
    return due


def copy_tidy_run(root, *, runner, today=None):
    """유닛 안에서 도는 손질(`_copy-tidy`). 날마다 도는 git 두 명령의 까닭은 `maintain` 과 같다. 한 걸음이 져도 다음으로 간다. 늘 0."""
    trash = _copy_dir(root, "trash")
    for name in old_trash(os.listdir(trash), today or datetime.date.today()):
        path = os.path.join(trash, name)
        if os.path.islink(path) or not os.path.isdir(path):
            continue
        os.chmod(path, 0o700)
        for top, dirs, _files in os.walk(path):          # 쓰기 권한 없는 폴더도 그대로 옮겨 온다 — 안 풀면 못 지운다
            for d in dirs:
                if not os.path.islink(os.path.join(top, d)):
                    os.chmod(os.path.join(top, d), 0o700)
        shutil.rmtree(path, ignore_errors=True)
        sys.stdout.write("pcagent _copy-tidy: trash/%s %s\n" % (name, "남음" if os.path.isdir(path) else "지움"))
    for path in _copy_repos(root):
        pack = ["--cruft", "--cruft-expiration=2.weeks.ago"] if _cruft_due(path) else ["-l", "--geometric=2"]
        for argv in (["git", "-C", path, "repack", "-d", "-q", *pack],
                     ["git", "-C", path, "prune", "--expire=2.weeks.ago"]):
            rc, _out, err = runner(argv, timeout=COPY_GIT_TIMEOUT_S)
            sys.stdout.write("pcagent _copy-tidy %s: %s rc=%d%s\n" % (os.path.basename(path), argv[3], rc,
                                                                      (" — " + _first_line(err)) if rc else ""))
    sys.stdout.flush()
    return 0


# ── 다리(이슈 #20676) ────────────────────────────────────────────────────

class _Frames:
    """다리와 오가는 말. 한 줄이 JSON 사전 하나이고, 사전에 `len` 이 있으면 그 줄바꿈 바로 뒤에 그만큼의 바이트가 붙는다.

    관제소 PC → 이 PC::

        {"pulse": <번호>}                                         LINK_PULSE_S 마다
        {"blob": "<이름>", "len": <바이트>, "sha256": "<64자>"}   뒤에 바이트
        {"feed": "up", "n": <몇째>}                               그 feeder 의 말을 받기 시작했다. 이 뒤의 `feed` 부터 그 feeder 에게 준다
        {"feed": "at"·"ack", …}                                   `mirror.Sink` 의 답 — 그대로 feeder 에게

    이 PC → 관제소 PC(바이트는 `feed` 에만 붙는다)::

        {"ok": true, "link": 1, "gen": …, "version": …}           첫 줄 — 이어졌다. 못 받으면 {"ok": false, "code", "reason"}
        {"pulse": <번호>}                                         LINK_PULSE_S 마다(받은 맥박의 답이 아니라 제 맥박이다)
        {"blob": "<이름>", "ok": true}                            또는 {"blob", "ok": false, "code": unknown-blob·bad-digest·error}
                                                                  `slim` 은 not-slim·old-wal·bad-slim 도(`_blob_slim`)
        {"feed": "up", "n": <몇째>}                               feeder 를 새로 띄웠다 — 바이트의 합을 양쪽이 0 부터 센다
        {"feed": "down", "why": "<까닭>"}                         feeder 가 없거나 끝났다
        {"feed": "live"·"ask"·"add"·…, …}                         feeder 의 말 그대로(`LINK_FEEDS`)
        {"end": "<코드>", "reason": "<까닭>"}                     스스로 끝낼 때의 마지막 줄

    모르는 사전은 넘긴다(`len` 이 있으면 바이트까지 읽어 버린다) — 새 관제소가 새 말을 보태도 옛 PC 가 끊지 않는다.
    받은 바이트는 무엇이든 살아 있다는 뜻이라, 큰 덩어리가 오는 동안 맥박이 늦어도 끊지 않는다.

    `loose` 면 말이 아닌 줄을 넘긴다 — 관제소 PC 가 첫 줄을 받기 전까지 쓴다(로그인 셸이 찍은 글이 앞에 올 수 있다)."""

    def __init__(self, loose=False, cap=LINK_BLOB_MAX):
        self.buf, self.head, self.loose, self.cap = bytearray(), None, loose, cap

    def feed(self, data):
        """받은 바이트를 보태고, 다 온 말을 `(사전, 뒤의 바이트)` 로 하나씩 낸다. 꼴이 틀리면 `Refusal("bad-frame")`."""
        self.buf += data
        while True:
            if self.head is None:
                cut = self.buf.find(b"\n")
                if cut > LINK_LINE_MAX or (cut < 0 and len(self.buf) > LINK_LINE_MAX):
                    raise Refusal("bad-frame", "줄이 너무 길다")
                if cut < 0:
                    return
                try:
                    head = json.loads(bytes(self.buf[:cut]).decode("utf-8"))
                except (ValueError, RecursionError):
                    head = None
                if not isinstance(head, dict) or not ("len" not in head or _is_int(head["len"], 0, self.cap)):
                    if not self.loose:
                        raise Refusal("bad-frame", "말의 꼴이 아니다")
                    head = None
                del self.buf[:cut + 1]
                if head is None:
                    continue
                self.head = head
            size = self.head.get("len", 0)
            if len(self.buf) < size:
                return
            head, tail = self.head, bytes(self.buf[:size])
            del self.buf[:size]
            self.head = None
            yield head, tail


class _LinkEnd(BaseException):
    """끝내라는 신호를 받았다. 어디서 받든 걷는 자리까지 올라간다."""


def _state_root(env):
    return env.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog")


def _link_owner(root):
    """`owner.json` → `(here, gen)`. 없으면 None, 있는데 못 읽으면 거절이다(`owner.state` 와 같은 답 — 시험이 맞춘다)."""
    path = os.path.join(root, "owner.json")
    try:
        with open(path, encoding="utf-8") as fh:
            got = json.load(fh)
    except OSError as exc:
        if isinstance(exc, FileNotFoundError) and not os.path.islink(path):
            return None
        raise Refusal("bad-owner", "%s 를 못 읽었다(%s)" % (path, exc.strerror))
    except (ValueError, RecursionError):
        raise Refusal("bad-owner", "%s 가 깨졌다" % path)
    if not (isinstance(got, dict) and type(got.get("here")) is bool and type(got.get("gen")) is int and got["gen"] >= 0
            and isinstance(got.get("owner"), str)):
        raise Refusal("bad-owner", "%s 의 꼴이 다르다" % path)
    return got["here"], got["gen"]


def _link_seen(root):
    """이 PC 가 받아 본 가장 큰 번호. 주인 파일보다 큰 번호의 관제소가 이어진 적이 있으면 그 앞 번호는 옛 관제소다."""
    path = os.path.join(root, "run", "link-gen")
    try:
        with open(path, encoding="ascii") as fh:
            text = fh.read().strip()
    except FileNotFoundError:
        return 0
    except (OSError, ValueError) as exc:
        raise Refusal("bad-owner", "%s 를 못 읽었다(%s)" % (path, exc))
    if not _LINK_GEN_RE.fullmatch(text):
        raise Refusal("bad-owner", "%s 가 깨졌다" % path)
    return int(text)


def link_allowed(root, gen, loopback):
    """이 번호의 다리를 받아도 되나 — 안 되면 `Refusal`. 이을 때 한 번, 이어진 동안 맥박마다 본다."""
    got = _link_owner(root)
    if loopback:
        here, known = got or (True, 0)
        if not here:
            raise Refusal("not-owner", "이 PC 는 관제소 PC 가 아니다 — 자기에게 잇는 다리를 받지 않는다")
    else:
        if got is None:
            raise Refusal("no-owner", "이 PC 에 owner.json 이 없다 — 작업자로 등록하지 않은 PC 다")
        here, known = got
        if here:
            raise Refusal("is-owner", "이 PC 의 owner.json 은 자기가 관제소 PC 라고 한다")
        known = max(known, _link_seen(root))
    if known > gen:
        raise Refusal("stale-gen", "이 PC 가 아는 번호는 %d 이고 받은 번호는 %d 다 — 옛 관제소다" % (known, gen))


def _link_place(root):
    """`run/` 의 경로. 없으면 0700 으로 만든다. 상태 뿌리나 `run` 이 심링크면 거절한다 — 쓰는 자리가 늘 그 안이어야 한다."""
    run = os.path.join(root, "run")
    for path in (root, run):
        if path == run:
            with contextlib.suppress(FileExistsError):
                os.mkdir(run, 0o700)
        try:
            st = os.lstat(path)
        except OSError as exc:
            raise Refusal("bad-place", "%s 를 못 본다(%s)" % (path, exc.strerror))
        if not stat_mod.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
            raise Refusal("bad-place", "%s 가 이 사용자의 진짜 폴더가 아니다" % path)
    if stat_mod.S_IMODE(st.st_mode) != 0o700:
        os.chmod(run, 0o700)
    return run


@contextlib.contextmanager
def _link_lock(run):
    """링크를 바꾸는 동안 — 새 다리가 바꿔 끼운 것을 앞 다리가 제 것인 줄 알고 걷지 않게."""
    fd = os.open(os.path.join(run, "link.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _own_sock(path):
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat_mod.S_ISSOCK(st.st_mode) and st.st_uid == os.getuid()


def _dead_sock(path):
    with contextlib.closing(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)) as s:
        s.settimeout(1)
        try:
            s.connect(path)
        except ConnectionRefusedError:
            return True
        except OSError:
            return False
    return False


def _link_points(run):
    try:
        return os.readlink(os.path.join(run, "db.sock"))
    except OSError:
        return ""


def _link_take(run, mine, gen, loopback):
    """`db.sock` 을 이 이음의 소켓으로 바꿔 끼우고 앞의 소켓 파일을 치운다. ssh 가 끊겨도 받는 쪽에 소켓 파일은 남는다."""
    until = time.monotonic() + LINK_SOCK_S
    while not _own_sock(os.path.join(run, mine)):
        if time.monotonic() >= until:
            raise Refusal("no-socket", "ssh 가 넘긴 소켓이 없다(%s)" % mine)
        time.sleep(0.05)
    with _link_lock(run):
        old = _link_points(run)
        tmp = os.path.join(run, mine + ".new")
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        os.symlink(mine, tmp)
        os.replace(tmp, os.path.join(run, "db.sock"))
        if not loopback and gen > _link_seen(os.path.dirname(run)):
            _write_atomic(os.path.join(run, "link-gen"), b"%d\n" % gen)
        for name in os.listdir(run):
            path = os.path.join(run, name)
            if name != mine and _LINK_SOCK_RE.fullmatch(name) and _own_sock(path) and (name == old or _dead_sock(path)):
                with contextlib.suppress(OSError):
                    os.unlink(path)


def _link_leave(run, mine):
    """제 소켓 파일을 지우고, `db.sock` 이 아직 제 것이면 그것도 걷는다."""
    with _link_lock(run):
        if _link_points(run) == mine:
            os.unlink(os.path.join(run, "db.sock"))
        if _own_sock(os.path.join(run, mine)):
            os.unlink(os.path.join(run, mine))


def _who(pid):
    """`(이름, 부모, 뜬 때, 실효 uid)`. 끝난 프로세스면 None. uid 는 폴더 주인으로 못 본다 — sshd 의 /proc 폴더는 root 것이다."""
    try:
        head, _, rest = _read("/proc/%d/stat" % pid).rpartition(")")
        status = _read("/proc/%d/status" % pid)
        fields = rest.split()
        uid = int(next(ln for ln in status.splitlines() if ln.startswith("Uid:")).split()[2])
        return head.partition("(")[2], int(fields[1]), fields[19], uid
    except (OSError, ValueError, IndexError, StopIteration):
        return None


_SSHD = ("sshd", "sshd-session")
_SHELLS = ("sh", "bash", "dash", "zsh", "ksh", "fish", "env")


def ssh_session():
    """이 명령을 띄운 `sshd` 의 `(번호, 뜬 때)`. 사이에 명령을 푸는 셸만 있을 때이고, 같은 사용자의 것일 때다. 아니면 None."""
    pid = os.getppid()
    for _ in range(4):
        got = _who(pid)
        if got is None or got[3] != os.getuid():
            return None
        if got[0] in _SSHD:
            return pid, got[2]
        if got[0] not in _SHELLS:
            return None
        pid = got[1]
    return None


def end_session(who):
    """`ssh_session` 이 준 그 프로세스가 아직 그것이면 끝낸다. 넘겨받은 연결이 모두 닫혀, 답을 기다리던 프로그램이 풀린다."""
    if who is None:
        return
    pid, born = who
    for sig, wait in ((signal.SIGTERM, 2.0), (signal.SIGKILL, 0)):
        now = _who(pid)
        if now is None or now[2] != born or now[0] not in _SSHD:
            return
        with contextlib.suppress(OSError):
            os.kill(pid, sig)
        until = time.monotonic() + wait
        while time.monotonic() < until and _who(pid) is not None:
            time.sleep(0.05)


def _is_slim(head):
    return len(head) >= 100 and head[:16] == b"SQLite format 3\0" and head[68:72] == SLIM_MARK


def _slim_room(path):
    """`path` 에 작은 사본을 놓아도 되나 — 안 되면 `Refusal`. 작은 사본이 아닌 것은 이 PC 가 쓰던 진짜 DB 일 수 있어 덮어쓰지 않는다.
    남은 `-wal`·`-journal` 도 진짜 DB 의 것이다: 그 안에만 있는 커밋을 잃고, 놓은 사본 위에 SQLite 가 그것을 얹어 읽는다."""
    try:
        regular = stat_mod.S_ISREG(os.lstat(path).st_mode)
    except FileNotFoundError:
        regular = None
    if regular is not None:
        head = b""
        if regular:
            with open(path, "rb") as fh:
                head = fh.read(100)
        if not _is_slim(head):
            raise Refusal("not-slim", "%s 는 작은 사본이 아니다 — 이 PC 의 옛 DB 일 수 있어 덮어쓰지 않는다" % path)
    for tail in ("-wal", "-journal"):
        if os.path.lexists(path + tail) and os.lstat(path + tail).st_size:
            raise Refusal("old-wal", "%s 에 옛 DB 의 내용이 남았다 — 지우지 않는다" % (path + tail))
    for tail in ("-wal", "-journal", "-shm"):            # 빈 것과 `-shm` 에는 잃을 것이 없다
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path + tail)


def _blob_slim(run, data, loopback):
    """작은 읽기 사본(`slimdb`)을 바꿔 끼운다. 작업자에서는 DB 의 자리다. 관제소 PC 자신이면 그 자리가 원본이라 `run/slim.db` 에 놓는다."""
    if not _is_slim(data):
        raise Refusal("bad-slim", "받은 것이 작은 사본이 아니다")
    path = os.path.join(run, "slim.db") if loopback else os.path.join(os.path.dirname(run), "tracker.db")
    with _link_lock(run):
        _slim_room(path)
        _write_atomic(path, data, 0o400)


LINK_BLOBS["slim"] = _blob_slim


def _link_blob(run, head, data, loopback):
    """덩어리 하나를 받는다 → 답 사전."""
    name = head["blob"]
    if not isinstance(name, str) or not _LINK_BLOB_RE.fullmatch(name) or "len" not in head:
        raise Refusal("bad-frame", "덩어리의 이름이나 길이가 없다")
    code = ""
    if name not in LINK_BLOBS:
        code = "unknown-blob"
    elif hashlib.sha256(data).hexdigest() != head.get("sha256"):
        code = "bad-digest"
    else:
        try:
            LINK_BLOBS[name](run, data, loopback)
        except Refusal as exc:
            return {"blob": name, "ok": False, "code": exc.code, "reason": exc.reason}
        except Exception as exc:                         # 덩어리 하나를 못 놓았다고 DB 로 가는 길까지 끊지 않는다
            return {"blob": name, "ok": False, "code": "error", "reason": "%s: %s" % (type(exc).__name__, exc)}
    return {"blob": name, "ok": False, "code": code} if code else {"blob": name, "ok": True}


class _Out:
    """보낼 줄. 안 막히게 쓴다 — 관제소가 안 읽어도 고리가 돌고, 쌓인 바이트는 `size` 로 본다.

    `say` 의 줄(맥박, 답)은 `carry` 의 말(거울)을 앞지른다. 이미 나가기 시작한 말은 끝까지 간 뒤다."""

    def __init__(self, fd):
        self.fd, self.now, self.first, self.rest, self.size = fd, b"", collections.deque(), collections.deque(), 0
        os.set_blocking(fd, False)

    def say(self, row):
        self._put(self.first, (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8", "replace"))
        self.flush()

    def carry(self, raw):
        self._put(self.rest, raw)

    def _put(self, where, raw):
        where.append(raw)
        self.size += len(raw)

    def flush(self):
        while self.size:
            if not self.now:
                self.now = memoryview((self.first or self.rest).popleft())
            try:
                n = os.write(self.fd, self.now[:1 << 16])
            except BlockingIOError:
                return
            self.now, self.size = self.now[n:], self.size - n

    def forget(self):
        """아직 안 나가기 시작한 `carry` 의 말을 버린다."""
        self.size -= sum(map(len, self.rest))
        self.rest.clear()

    def last(self, row):
        self.forget()
        self.say(row)
        until = time.monotonic() + LINK_FLUSH_S
        while self.size and time.monotonic() < until:
            select.select([], [self.fd], [], max(0.0, until - time.monotonic()))
            self.flush()


def feed_code(root):
    """`feeder.py` 가 있는 폴더 — 제 곁(관제소의 코드로 도는 `loopback`), 그다음 `<PC 쪽 자리>/code`. 없으면 빈 글."""
    for d in (os.path.dirname(os.path.abspath(__file__)), os.path.join(root, "code")):
        if os.path.isfile(os.path.join(d, "feeder.py")):
            return d
    return ""


_ERR_PLACE_RE = re.compile(r'\s*File "(?:[^"\n]*/)?([A-Za-z0-9_.-]{1,64})", line ([0-9]{1,7})')
_ERR_NAME_RE = re.compile(r"((?:[A-Za-z0-9_]{1,40}\.){0,3}[A-Z][A-Za-z0-9_]{0,40}(?:Error|Exception|Interrupt|Exit))(?::.*)?")
_ERR_MODULE_RE = re.compile(r"ModuleNotFoundError: No module named '([A-Za-z0-9_.]{1,64})'")


def _err_brief(text):
    """표준 오류의 끝 → 오류의 이름과 자리만. 오류의 글에는 대화나 비밀값이 섞일 수 있어 싣지 않는다."""
    name = place = ""
    for ln in text.splitlines():
        at, what, mod = _ERR_PLACE_RE.match(ln), _ERR_NAME_RE.fullmatch(ln), _ERR_MODULE_RE.fullmatch(ln)
        if at:
            place = "%s:%s" % at.groups()
        elif mod:
            name = "ModuleNotFoundError " + mod.group(1)
        elif what and place:
            name = what.group(1)
    return ", ".join(x for x in (name, name and place) if x)


def _parent_tie():
    """→ `preexec_fn`: 부모가 `SIGKILL` 로 죽어도 함께 죽는다(PR_SET_PDEATHSIG). 표준 입력이 닫히는 것만으로는 멎은 자식이 남는다."""
    try:
        import ctypes
        libc = ctypes.CDLL(None)                         # 갈라진 뒤에 싣지 않게 미리
        libc.prctl
    except (ImportError, OSError, AttributeError):
        return None
    return lambda: libc.prctl(1, int(signal.SIGKILL), 0, 0, 0)


def _feed_raw(head, data):
    """feeder 의 말 하나 → 다리로 보낼 바이트. 관제소가 못 읽을 말이면 `Refusal` — 그대로 보내면 DB 문이 함께 쓰는 다리가 끊긴다."""
    if head.get("feed") not in LINK_FEEDS:
        raise Refusal("bad-frame", "모르는 말이다")
    if not all(v is None or isinstance(v, (str, float)) or isinstance(v, int) and abs(v) < 1 << 63 for v in head.values()):
        raise Refusal("bad-frame", "머리의 값이 글이나 수가 아니다")
    line = json.dumps(head).encode("ascii")
    if len(line) > LINK_LINE_MAX:                        # 받을 때는 UTF-8 이라 짧았어도 이스케이프로 붇는다
        raise Refusal("bad-frame", "줄이 너무 길다")
    return line + b"\n" + data


class _Feed:
    """거울을 올려 보내는 자식(`feeder.py`) 하나를 돌보고 그 말을 나른다. 자식이 죽거나 틀린 말을 해도 다리는 이어진다.

    자식을 새로 띄울 때마다 `up` 을 말하고, 관제소가 같은 번호로 되말하기 전의 답은 앞 자식의 것이라 버린다."""

    def __init__(self, pc, loopback, out):
        self.pc, self.loopback, self.out, self.tie = pc, loopback, out, _parent_tie()
        self.p, self.n, self.open, self.born = None, 0, False, 0.0
        self.due, self.gap = 0.0, LINK_FEED_MIN_S
        self.frames, self.todo, self.err = None, bytearray(), b""
        self.quiet, self.last, self.asked = 0.0, 0.0, False         # 말이 없던 초 · 앞 고리의 때 · 그 고리에서 자식의 말을 기다렸나

    def turn(self, now):
        """고리마다. 끝났거나 멎은 자식을 걷고 때가 됐으면 띄운다.

        조용한 시간은 자식의 말을 기다린 고리에서만, 고리마다 많아야 맥박 하나만큼 센다 — 관제소가 안 읽어 우리가 안 읽은 동안과 이 PC 가
        통째로 멎어 있던 동안은 자식 탓이 아니다."""
        if self.asked:
            self.quiet += min(now - self.last, LINK_PULSE_S)
        self.last, self.asked = now, False
        if self.p is not None and self.p.poll() is not None:
            self._over("")
        elif self.p is not None and self.quiet >= LINK_FEED_QUIET_S:
            self._over("가 %g초 동안 말이 없어 다시 띄운다" % LINK_FEED_QUIET_S)
        if self.p is None and now >= self.due:
            self._start(now)

    def _start(self, now):
        code = feed_code(ROOT)
        if not code:
            self._down("이 PC 에 관제소 코드(feeder.py)가 없다")
            return
        argv = [sys.executable, os.path.join(code, "feeder.py"), "--pc", self.pc] + (["--loopback"] if self.loopback else [])
        try:
            self.p = p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
                                          cwd=code, preexec_fn=self.tie)
        except (OSError, subprocess.SubprocessError) as exc:
            self._down("feeder 를 못 띄웠다: %s" % type(exc).__name__)
            return
        for f in (p.stdin, p.stdout, p.stderr):
            os.set_blocking(f.fileno(), False)
        self.n, self.open, self.born, self.quiet = self.n + 1, False, now, 0.0
        self.frames, self.todo, self.err = _Frames(cap=LINK_FEED_MAX), bytearray(), b""
        self.out.say({"feed": "up", "n": self.n})

    def _down(self, why):
        self.due = time.monotonic() + self.gap
        self.gap = min(self.gap * 2, LINK_FEED_GAP_S)
        self.out.say({"feed": "down", "why": why})

    def _over(self, why):
        """자식이 끝났거나 끝내야 한다. 안 나간 말은 버린다 — 새 자식의 말과 섞이면 바이트의 합이 어긋난다."""
        p = self.p
        with contextlib.suppress(OSError, ValueError):   # 까닭이 표준 출력보다 늦게 온다
            self.err = (self.err + (os.read(p.stderr.fileno(), 1 << 16) or b""))[-4096:]
        rc = self.stop()
        if time.monotonic() - self.born >= LINK_FEED_WELL_S:
            self.gap = LINK_FEED_MIN_S
        self.out.forget()
        brief = _err_brief(self.err.decode("utf-8", "replace"))
        self._down("feeder %s" % (why or "가 끝났다(종료 코드 %s%s)" % (rc, ", " + brief if brief else "")))

    def stop(self):
        """자식을 끝내고 걷는다 → 종료 코드. 관을 닫으면 스스로 끝나고, 안 끝나면 죽인다 — 원본을 읽기만 해 잃을 것이 없다."""
        p, self.p = self.p, None
        if p is None:
            return None
        for f in (p.stdin, p.stdout, p.stderr):
            with contextlib.suppress(OSError):
                f.close()
        try:
            return p.wait(LINK_FEED_STOP_S)
        except subprocess.TimeoutExpired:
            p.kill()
            return p.wait()

    def hear(self, head):
        """관제소의 `feed` 말 하나."""
        if self.p is None:
            return
        if head["feed"] == "up":
            self.open = head.get("n") == self.n
        elif self.open:
            self.todo += json.dumps(head).encode("ascii") + b"\n"
            self._give()
            if len(self.todo) > LINK_FEED_TODO_MAX:
                self._over("가 답을 안 읽어 다시 띄운다")

    def _give(self):
        try:
            while self.todo:
                del self.todo[:os.write(self.p.stdin.fileno(), self.todo[:1 << 16])]
        except BlockingIOError:
            pass
        except OSError:                                  # 끝나는 중이다 — 표준 출력이 닫히면 걷는다
            self.todo.clear()

    def watch(self):
        """→ `select` 에 더할 `(읽을 것, 쓸 것)`. 보낼 줄이 길면 자식의 말을 안 읽는다 — 자식이 관에서 기다린다."""
        if self.p is None:
            return [], []
        self.asked = self.out.size < LINK_OUT_MAX
        return ([self.p.stdout] if self.asked else []) + ([] if self.p.stderr.closed else [self.p.stderr]), \
            [self.p.stdin] if self.todo else []

    def move(self, ready, can):
        p = self.p
        if p is None:
            return
        if p.stdin in can:
            self._give()
        if p.stderr in ready:
            data = self._read(p.stderr)
            self.err = (self.err + (data or b""))[-4096:]
            if data == b"":
                p.stderr.close()
        if p.stdout in ready:
            data, self.quiet = self._read(p.stdout), 0.0
            if data == b"":
                self._over("")
                return
            try:
                for head, tail in self.frames.feed(data or b""):
                    self.out.carry(_feed_raw(head, tail))
            except Refusal as exc:
                self._over("의 말이 틀렸다(%s)" % exc.reason)

    @staticmethod
    def _read(f):
        """→ 바이트, 끝이면 `b""`, 아직 없으면 None."""
        try:
            return os.read(f.fileno(), 1 << 16)
        except BlockingIOError:
            return None


def _link_talk(root, run, gen, loopback, inp, out, feed):
    """이어진 동안의 고리. 끝낼 까닭이 생기면 `(코드, 까닭)` 을 돌려준다."""
    frames, heard, sent, count = _Frames(), time.monotonic(), 0.0, 0
    while True:
        now = time.monotonic()
        if now - heard >= LINK_QUIET_S:
            return "quiet", "관제소 PC 가 %g초 동안 말이 없다" % LINK_QUIET_S
        if now - sent >= LINK_PULSE_S:
            link_allowed(root, gen, loopback)            # 이어진 동안 더 큰 번호를 알게 되면 옛 다리를 놓는다
            sent, count = now, count + 1
            out.say({"pulse": count})
        until, reads, writes = min(sent + LINK_PULSE_S, heard + LINK_QUIET_S), [inp], []
        if feed:
            feed.turn(now)
            reads, writes = (a + b for a, b in zip((reads, writes), feed.watch()))
            until = until if feed.p else min(until, feed.due)
        if out.size:
            out.flush()
            writes = writes + ([out.fd] if out.size else [])
        ready, can, _ = select.select(reads, writes, [], max(0.0, until - now))
        if feed:
            feed.move(ready, can)
        if inp not in ready:
            continue
        data = os.read(inp, 1 << 16)
        if not data:
            return "eof", "관제소 PC 가 끊었다"
        heard = time.monotonic()
        for head, tail in frames.feed(data):
            if "blob" in head:
                link_allowed(root, gen, loopback)        # 그사이 관제소가 이 PC 로 왔으면 그 자리는 원본이다
                out.say(_link_blob(run, head, tail, loopback))
            elif feed and "feed" in head:
                feed.hear(head)


def link(root, gen, nonce, loopback, inp, out, feed=""):
    """다리를 받아 맥박이 이어지는 동안 산다 → 종료 코드. 못 받으면 `Refusal`(이때 ssh 가 넘긴 소켓 파일도 치운다).
    `feed` 는 이 PC 의 이름이다 — 있으면 거울을 올려 보내는 자식을 띄운다."""
    def stop(sig, _frame):
        raise _LinkEnd(sig)

    mine, session = "db.%s.sock" % nonce, ssh_session()
    try:
        link_allowed(root, gen, loopback)
        run = _link_place(root)
    except Refusal:                                      # 거절할 때마다 ssh 가 놓은 소켓 파일이 하나씩 쌓이지 않게
        left = os.path.join(root, "run", mine)
        if not os.path.islink(os.path.dirname(left)) and _own_sock(left):
            os.unlink(left)
        raise
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, stop)
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    linked, code, reason, line, child = False, "error", "", None, None
    try:
        _link_take(run, mine, gen, loopback)
        linked = True
        line = _Out(out)
        line.say({"ok": True, "link": 1, "gen": gen, "version": AGENT_VERSION})
        child = _Feed(feed, loopback, line) if feed else None
        code, reason = _link_talk(root, run, gen, loopback, inp, line, child)
    except Refusal as exc:
        if not linked:
            raise
        code, reason = exc.code, exc.reason
    except _LinkEnd:
        code, reason = "signal", "끝내라는 신호를 받았다"
    except OSError as exc:                               # 답할 곳이 없어졌거나 자리에 못 쓴다
        reason = "%s: %s" % (type(exc).__name__, exc)
    finally:
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sig, signal.SIG_IGN)           # 걷는 가운데 또 받으면 링크가 남는다
        with contextlib.suppress(OSError):
            _link_leave(run, mine)
        if child:
            child.stop()
    with contextlib.suppress(OSError):
        if line:
            line.last({"end": code, "reason": reason})
            time.sleep(LINK_LAST_S)                      # sshd 가 마지막 줄을 넘길 틈 — 곧바로 끝내면 까닭이 함께 사라진다
    end_session(session)
    return 0 if code == "eof" else 1


def b64_decode(text):
    """base64url 로 싼 JSON 을 푼다. 모양이 틀리면 ValueError(깊은 중첩의 RecursionError 도)."""
    if not isinstance(text, str) or not re.fullmatch(r"[A-Za-z0-9_\-]+={0,2}", text):
        raise ValueError("base64url 이 아니다")
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise ValueError("JSON 을 풀지 못했다: %s" % exc)


def _prepare_user_manager():
    """ssh 세션에 없으면 사용자 매니저 자리를 채운다 — 자식(systemd-run·systemctl)이 물려받는다."""
    uid = os.getuid()
    if not os.environ.get("XDG_RUNTIME_DIR"):
        os.environ["XDG_RUNTIME_DIR"] = "/run/user/%d" % uid
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/run/user/%d/bus" % uid


# ── 들어가는 곳 ──────────────────────────────────────────────────────────

def _refused(exc):
    return {"ok": False, "code": exc.code, "reason": exc.reason}, 1


def _parse(argv, env):
    if "SSH_ORIGINAL_COMMAND" in env:
        return parse_ssh(env["SSH_ORIGINAL_COMMAND"])
    words = list(argv[1:])
    if not words:
        raise Refusal("bad-request", "동사가 없다: " + " ".join(VERBS_LOCAL))
    verb, rest = words[0], words[1:]
    if verb not in VERBS_LOCAL:
        raise Refusal("bad-request", "모르는 동사: " + verb)
    _args_ok(verb, rest, dict(VERB_ARGS, **_LOCAL_ARGS))
    return verb, rest


def _answer(got):
    return got, (0 if got.get("ok") else 1)


def _do(verb, rest, env, stdin, stdout):
    """동사 하나 → `(답 사전, rc)`. 답 사전이 None 이면 표준 출력에 이미 바이트를 썼거나(log·results) 쓸 것이 없다(_run).
    `results` 의 거절은 표준 출력을 비워 두고 표준 오류에 JSON 한 줄을 쓴다."""
    if verb == "probe":
        return probe(url=rest[0] if rest else "", env=env), 0
    if verb == "version":
        return {"ok": True, "proto": PROTO, "version": AGENT_VERSION}, 0
    if verb == "stat":
        return stat(), 0
    if verb == "perf":
        return perf(procs=bool(rest)), 0
    if verb in ("open", "close"):
        set_accepting(ROOT, verb == "open")
        return {"ok": True, "accepting": accepting(ROOT)}, 0
    if verb == "log":
        log_bytes(ROOT, rest[0], int(rest[1]) if len(rest) > 1 else 0, stdout)
        return None, 0
    if verb == "sync-has":
        return _answer(sync_has(ROOT, *rest))
    if verb == "sync-put":
        return _answer(sync_put(ROOT, rest[0], rest[1], rest[2], stdin))
    if verb == "seed-has":
        return _answer(seed_has(ROOT, rest[0], runner=default_runner))
    if verb == "results":
        got = results(ROOT, rest[0], stdout)
        if got is not None:
            sys.stderr.write(json.dumps(got, ensure_ascii=False) + "\n")
            return None, 1
        return None, 0
    if verb == "copy-begin":
        return _answer(copy_begin(ROOT))
    if verb == "copy-keep":
        _go_idle()
        return _answer(copy_keep(ROOT, rest[0]))
    if verb == "copy-put":
        return _answer(copy_put(ROOT, rest[0], stdin))
    if verb == "copy-done":
        return _answer(copy_done(ROOT, stdin))
    if verb == "link":
        try:
            _need("SSH_CONNECTION" in env and "SSH_TTY" not in env, "link 는 관제소 PC 의 다리가 ssh 로 부른다")
            loopback, feed = "loopback" in rest, rest[-1][5:] if rest[-1].startswith("feed=") else ""
            _need(not loopback or "SSH_ORIGINAL_COMMAND" not in env, "loopback 은 열쇠로 묶인 길에서 받지 않는다")
            return None, link(_state_root(env), int(rest[0]), rest[1], loopback, stdin.fileno(), stdout.fileno(), feed)
        except Refusal as exc:
            return _refused(exc)
    _prepare_user_manager()                              # 아래는 systemctl·systemd-run 을 부른다
    if verb == "submit":
        try:
            req = b64_decode(rest[0])
        except ValueError as exc:
            return _refused(Refusal("bad-request", str(exc)))
        return _answer(submit(ROOT, req, runner=default_runner, now=time.time()))
    if verb == "poll":
        return _answer(poll(ROOT, rest[0], runner=default_runner))
    if verb == "cancel":
        return _answer(cancel(ROOT, rest[0], runner=default_runner))
    if verb == "_maint":
        return None, maintain(ROOT, rest[0], runner=default_runner)
    if verb == "copy-tidy":
        return _answer(copy_tidy(ROOT, runner=default_runner))
    if verb == "_copy-tidy":
        return None, copy_tidy_run(ROOT, runner=default_runner)
    return None, run_unit(ROOT, rest[0], runner=default_runner)          # _run


def _copy_exec(verb, rest):
    """표준 입출력을 rsync·git 에 그대로 넘긴다. 돌아오는 것은 못 띄웠을 때뿐이고 까닭은 표준 오류로 간다."""
    try:
        argv = copy_rsync_argv(ROOT, rest) if verb == "copy-rsync" else copy_receive_argv(ROOT, rest[0])
        _go_idle()
        os.execvp(argv[0], argv)
    except Refusal as exc:
        out, rc = _refused(exc)
    except (OSError, subprocess.SubprocessError) as exc:
        out, rc = {"ok": False, "code": "error", "reason": "%s: %s" % (type(exc).__name__, exc)}, 2
    sys.stderr.write(json.dumps(out, ensure_ascii=False) + "\n")
    return rc


def main(argv, env):
    try:
        verb, rest = _parse(argv, env)
    except Refusal as exc:
        out, rc = _refused(exc)
        # rsync 는 표준 출력을 규약으로 읽어 까닭을 못 보인다 — 표준 오류로 준다
        to = sys.stderr if env.get("SSH_ORIGINAL_COMMAND", "").startswith("copy-rsync") else sys.stdout
        to.write(json.dumps(out, ensure_ascii=False) + "\n")
        return rc
    if verb == "receive-pack":                           # 표준 입출력을 git 에 그대로 넘긴다
        git = receive_pack_argv(ROOT, rest[0])
        os.execvp(git[0], git)
    if verb in ("copy-rsync", "copy-receive"):
        return _copy_exec(verb, rest)
    try:
        out, rc = _do(verb, rest, env, sys.stdin.buffer, sys.stdout.buffer)
    except Exception as exc:
        out, rc = {"ok": False, "code": "error", "reason": "%s: %s" % (type(exc).__name__, exc)}, 2
        if verb in ("log", "results", "_run", "_maint", "_copy-tidy"):   # 바이트를 내는 동사·유닛 동사는 표준 출력에 JSON 을 붙이지 않는다
            sys.stderr.write(json.dumps(out, ensure_ascii=False) + "\n")
            return rc
    if out is not None:
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv, dict(os.environ)))
