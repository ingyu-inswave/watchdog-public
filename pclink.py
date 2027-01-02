"""다리(이슈 #20676 판 2, 설계서 3.4절) — 관제소 PC 가 작업자 PC 에 ssh 하나를 이어 두고 DB 문을 그 PC 에 놓아 준다.

작업자마다 프로세스 하나다. 길은 관제소 PC 가 건다. 작업자 쪽 짝은 `pcagent link` 이고 ssh 가 띄운다.

    작업자의 프로그램 → run/db.sock → run/db.<이음>.sock =(ssh -R)= run/door.sock ← 문(`dbdoor.py serve`)

- **이을 때마다 이름이 새것이다.** ssh 가 끊겨도 받는 쪽에 소켓 파일이 남아 같은 이름으로는 다시 못 묶는다. 짝이 `db.sock` 링크를
  새 이름으로 바꿔 끼운다.
- **훅과 `pc-run` 이 작업자에서 읽는 것 둘도 놓는다**(`_Copies`). subagent 브레이크의 값과 원격 끄기 표지를 부탁 `copies` 로, 바뀐 때와
  다시 이어진 때만 보낸다. 부탁을 켠 다른 PC 의 다리에만 있다.
- **맥박은 양쪽이 저마다 보낸다.** 한쪽이 `QUIET_SEC` 동안 아무것도 못 받으면 끊긴 것으로 보고 제 쪽을 닫는다. ssh 의 keepalive 는
  다리가 멎은 것(프로세스는 살았는데 안 도는 것)을 모른다. 오가는 말의 꼴은 `pcagent._Frames` 에 있다.
- **작은 읽기 사본도 이 길로 간다**(`slimdb`). `SLIM_SEC` 마다 스레드에서 짓고 바뀌었을 때만 보낸다. 못 지어도 다리는 이어져 있다.
- **거울도 이 길로 온다**(`feed`). 짝이 `feeder.py` 를 자식으로 띄워 그 말을 나르고, 받는 쪽은 `mirror.Sink` 다. 못 적어도 다리는
  이어 두고 까닭을 상태 파일의 `mirror` 칸에 적는다. 이 말을 모르는 옛 짝에게는 빼고 다시 잇는다.
- **작업자의 명령과 훅이 콘솔에 닿는 소켓도 이 ssh 가 넘긴다**(`run/console.sock`, 읽는 쪽은 `config.console_opener`). 그 PC 가 앞문이면 직접 주소의 연결도 이리로 온다(`front.py`, 미리보기는 `run/preview.sock`). 루프백 포트로 내놓으면
  그 PC 의 다른 사용자가 로그인 없는 화면을 연다. 부탁을 나르는 작업자에게만 넘기고 관제소 PC 자신에게는 안 넘긴다.
- **부탁도 이 길로 간다**(`errand`, 판 4). 이어진 동안 `run/ask/<이름>.sock` 을 듣고(`_Asks`), 받은 부탁을 짝의 자식 `errand.py` 에게 나르고 답을
  돌려준다. 말의 뜻과 다리의 몫은 `errand.py` 에 있다. 다리는 부탁의 값을 안 읽고 안 적는다.
- **창구는 이 프로세스의 다른 ssh 가 잇는다**(`farside`, 판 5). 부탁을 나르는 다리에만 `ssh -N -L` 하나를 더 띄워 `run/far/<이름>.sock` 을 그 PC 의
  `run/far.sock` 에 잇는다. 큰 읽기와 저장소 받기가 문과 맥박을 늦추지 않게 하려는 것이다. 지면 까닭을 상태의 `far` 칸에 적고 그것만 다시 띄운다. 이어진
  동안 스스로 두드려(`_Far`) 닿는지를 적는다.
- **작업자의 브랜치를 모으는 것도 이 프로세스다**(`gather.Follow`). 창구가 닿는 동안 거울의 `trees.json` 을 보고 지문이 바뀐 저장소만 스레드에서 받는다.
  저장소마다 받은 때와 못 받은 까닭을 상태의 `gather` 칸에 적는다. 이 PC 자신에게는 하지 않는다.
- **작업자에는 이 관제소와 같은 코드를 놓은 뒤에만 부탁을 보낸다**(`_Code`). 보내는 것은 이 다리와 다른 ssh 라 그동안에도 맥박과 문과 허가는 그대로다.
  이 PC 자신에게는 하지 않는다.
- **작업 허가도 이 길로 준다**(`Link._grant`). 부탁을 나르는 짝이 맥박마다 묻고, 답이 오면 물은 때를 제 PC 의 `run/work-permit` 에
  적는다. 이 PC 자신의 것은 재기만 한다.
- **나가는 말에는 차례가 있다**(`pcagent._Out`): 맥박과 허가, 부탁, 거울의 답, 덩어리. 말 하나가 나가기 시작하면 끝까지 간다.
- **허가 옆에 부팅 번호와 켜진 뒤 깨어 있던 초를 함께 적는다**(`permit_boot`·`permit_up`, 읽는 쪽은 `permit_age`). 이 PC 의 벽시계가 뛰어도 세는 것이 안 흔들린다.
- **곧은 길이 막히면 다른 작업자를 거친다**(`_keep`). `VIA_SEC` 넘게 못 이으면 이어져 있는 작업자를 하나씩 거쳐 본다(`ssh -W`). 이어지면 상태의 `via` 에 그
  이름이 서고 창구와 코드 보내기도 그 길로 간다. 곧은 길은 `VIA_LOOK_SEC` 마다 다른 ssh 로 보고, 통하면 나르던 것이 없을 때 바꿔 탄다.
- **거절은 끊김과 다르다.** 번호가 작거나 주인 파일이 없다는 답은 다시 두드려도 안 풀린다. 까닭을 적고 드물게 두드린다.

**유닛.** 파일을 깔지 않는다. `ensure()` 가 `systemd-run --user` 로 이름 붙은 임시 유닛을 띄우고, 5분 점검과 배치와 콘솔이 DB 를 열기
앞에서 부른다. 다리를 놓을 곳은 둘이다: 「세션까지」로 등록한 작업자마다 하나(`wanted`), 그리고 사이트 설정 `[pc] loopback` 이 켜졌으면 이 PC 자신.
문은 다리가 하나라도 있으면 뜬다. 둘 다 없고 띄운 적이 없으면 프로세스를 하나도 안 띄운다 — 띄운 적이 있나는 `run/units.json` 이 말한다.
작업자의 목록은 DB 에 있는데 `ensure()` 는 DB 를 열기 앞이라 `run/links-want.json` 에서 읽는다. 적는 것은 `follow()` 다(5분 점검과, 「PC」 카드를 저장한 콘솔이 띄우는 `pclink.py ensure --follow`).
이 PC 의 프로그램이 문을 지나는 것(`dbdoor.ON_MARK`)은 loopback 일 때만이다. 작업자의 다리만 있으면 파일로 연다. loopback 은 이렇게 다룬다:
켜면 이 PC 가 자기에게 다리를 놓고(설계서 11.2절), 거울은 `[pc] loopback_mirror`, 부탁은 `[pc] loopback_errand` 까지 켜야 붙고,
켜고 끌 때는 다리만 다시 띄운다.

보고 다루는 명령은 `bin/pc-link` 다."""
import argparse
import collections
import contextlib
import fcntl
import hashlib
import itertools
import json
import os
import re
import selectors
import shlex
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time

import dbdoor
import farpipe
import farside
import gather
import mirror
import owner
import pcagent
import quarantine
import sitecfg
import slimdb
import wdhome

PULSE_SEC, QUIET_SEC = 5, 20            # `pcagent.LINK_PULSE_S`·`LINK_QUIET_S` 와 같다
RETRY_MIN_SEC, RETRY_MAX_SEC = 1, 30
REFUSED_SEC = 60                        # 거절은 사람이 고쳐야 풀린다 — 드물게 두드린다
VIA_SEC, VIA_LOOK_SEC = 60, 600         # 곧은 길로 이만큼 못 이으면 다른 작업자를 거쳐 본다 · 거치는 동안 곧은 길을 다시 보는 사이
VIA_WAIT_SEC = 60                       # 곧은 길이 통한 뒤 나르던 것이 끝나기를 기다리는 시간. 넘으면 `VIA_LOOK_SEC` 뒤에 다시 본다
VIA_STAT_SEC = 20                       # 곧은 길을 보는 부르기 하나의 시한
PART_SEC = 20                           # 이어진 PC 의 이슈를 옮겨 격리로 다시 잇기 앞에, 나르던 것이 끝나기를 기다리는 시간. `pcmove.CLEAR_SEC` 안에 비우기까지 끝나야 한다
LET_GO_SEC = 25                         # `drop` 이 짝에게 마지막으로 이어 보는 시한
GRACE_SEC = 2                           # 놓을 때 짝이 링크를 걷기를 기다리는 시간
SLIM_SEC, SLIM_SLOW_SEC = 10, 30        # 작은 사본을 짓는 사이 · 이보다 오래 걸리면 상태에 적는다
COPIES_SEC = 10                         # 작은 사본 둘(`_Copies`)이 바뀌었나 보는 사이
MIRROR_SAVE_SEC = 5                     # 거울이 받은 바이트와 때를 상태에 적는 사이. 까닭은 곧바로 적는다
ERR_KEEP = 2000
ASK_FRAME_MAX = (16 << 20) * 4 // 3 + (1 << 20)         # `errand.FRAME_MAX`
ASK_ROOM = 48 << 20                     # 받아 둔 것과 짝이 아직 안 읽은 큰 부탁의 합. 넘으면 부르는 쪽의 관에 둔다
ASK_SMALL = 256 << 10                   # 이만한 것은 그 합을 안 따진다
ASK_HEAD_MAX = 4096
CODE_SEC = {"prepare": 120, "conf": 90, "put": 600, "plugin": 420}      # 코드를 놓는 걸음마다의 시한. 짝의 기다림(`pcagent.CODE_*_S`)보다 길다
CODE_GAP_SEC, CODE_GAP_MAX_SEC = 5, 600         # 진 걸음을 다시 하기까지. 이을 때마다 처음부터 세지 않는다 — 보내기가 다리를 끊는 회선에서 되풀이한다
CODE_LOOK_SEC = 0.2
CODE_SAME_SEC = 10                              # 배포 사본이 묶을 때의 것인지 다시 보기까지(`pccode.placed`)
CODE_SAY_MAX = 1 << 16
ASK_CALLERS, ASK_BACKLOG = 128, 128
ASK_READ_SEC, ASK_SEND_SEC = 60, 10     # 말을 다 보내기까지, 답을 다 읽기까지 기다리는 시간
FAR_SEC, FAR_BAD_SEC, FAR_WAIT_SEC = 15, 3, 5            # 창구를 두드리는 사이 · 안 될 때의 사이 · 답을 기다리는 시간
FAR_GAP_SEC, FAR_GAP_MAX_SEC, FAR_OPEN_SEC = 3, 60, 20   # 진 창구의 ssh 를 다시 띄우기까지 · 띄운 것이 자리를 놓기까지 기다리는 시간
FAR_SHUT = ("그 PC 의 sshd 가 창구로 넘기기를 거절했다 — ~/.ssh/authorized_keys 의 관제소 열쇠 줄에서 permitopen 을 빼라"
            '(command="…",restrict,port-forwarding,permitlisten="127.0.0.1:1"). sshd 는 새 이음부터 새 줄을 보니 고친 뒤 `bin/pc-link restart` 로 다리를 다시 잇는다')
_ASK_ID = re.compile(r"[0-9a-f]{32}")
_ASK_NAME = re.compile(r"[a-z_]{1,32}")
_CODE = re.compile(r"[0-9A-Za-z]{0,64}")                # 짝의 코드 지문. 빈 글은 「관제소 자신의 코드」다

# `pcs.SSH_OPTS` 의 뜻과 같다(그 모듈은 트래커까지 싣는다). 다중화를 끄는 것이 여기서는 꼭 필요하다 — 짝이 제 `sshd` 를 끝낼 때
# 같은 ssh 를 나눠 쓰던 남의 세션이 함께 끊긴다. 못 묶으면 끝나야 「이어짐」이 거짓이 아니다.
SSH_OPTS = ["-T", "-o", "ExitOnForwardFailure=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
            "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3", "-o", "ControlMaster=no", "-o", "ControlPath=none"]

LINKED, CUT, REFUSED, DIALING, OFF, HELD = "이어짐", "끊김", "거절", "잇는 중", "꺼짐", "격리"
LOOP = "loopback"
MARK = "units.json"
WANT = "links-want.json"                # `link-*.json` 이 아니어야 한다 — 그 꼴은 다리마다의 상태다(`links`, 배포)
FAILED = "links-failed.json"            # 떼어 띄운 맞추기(`_afresh`)가 마지막으로 진 까닭. `pc-link status` 가 보이고, 다음에 맞으면 지운다
EXIT_CHDIR = 200                # systemd 의 종료 코드: 작업 폴더로 못 들어갔다
UNIT_ENV = ("WATCHDOG_HOME", "WATCHDOG_SITE", "WATCHDOG_PLUGIN_PATH", "WATCHDOG_PLUGINS")
# 문과 다리가 싣는 파일 — 배포가 이것이 바뀌었을 때만 둘을 다시 띄운다. 표 정의는 `tracker.py` 다.
UNIT_CODE = ("dbdoor.py", "pclink.py", "pcagent.py", "pccode.py", "slimdb.py", "owner.py", "ownerask.py", "homefiles.py", "tracker.py", "wdhome.py", "sitecfg.py", "config.py", "quarantine.py")
# 거울이 보내는 것을 정하는 파일. 거울을 켰을 때만 보고, 바뀌면 다리만 다시 띄운다. 빠진 파일을 고치면 옛 feeder 의 사실을 새 콘솔이 모두
# 버린다(`sessfacts.ours`) — 답은 맞아 아무 데도 안 남는다. 그물은 `tests/test_pclink.py`
FEED_CODE = ("feeder.py", "mirror.py", "sessfacts.py", "transcript.py", "stuck.py", "claude-plugin/lib/asktext.py", "sessguard.py",
             "claude_run.py", "bgtasks.py", "claudedirs.py", "codeinbox.py", "sessionctl.py", "gather.py", "farside.py", "farpipe.py", "gatelog.py")
# 부탁의 자식과 창구의 서버가 바로 싣는 파일. 부탁을 켰을 때만 보고, 바뀌면 다리만 다시 띄운다
ERRAND_CODE = ("errand.py", "work.py", "dispatch.py", "driver.py", "claude_run.py", "sessionctl.py", "codeinbox.py", "peersock.py", "sessguard.py",
               "forcerelay.py", "issue_file.py", "transcript.py", "prompt_pieces.py", "mirror.py", "pcs.py", "relaylate.py", "farside.py", "farpipe.py",
               "wtread.py", "gather.py", "repos.py", "codeopen.py", "pathrule.py", "showhost.py", "showreg.py", "fileview.py", "repohome.py", "mergehome.py",
               "merge_worker.py", "worktree_archive.py", "worktree_procs.py", "plugin_registry.py", "remoteview.py", "farjobs.py", "issuelow.py", "issueload.py", "boxstat.py",
               "retention.py", "retention_clean.py", "retention_far.py", "batch.py", "pcready.py", "pcmove.py", "consolecopy_restore.py", "consolecopy.py",
               "issue_triage.py", "issue_summary.py", "issuemap_names.py", "herask_run.py", "askdraft.py",
               "claude-plugin/lib/permit.py", "claude-plugin/lib/wdtree.py")
DOOR_SOCK = "door.sock"
NOWHERE = "closed.sock"      # 격리 동안과 누구의 작업자인지 듣기 앞에 넘기는 자리. 아무도 안 만들어, 그 PC 의 프로그램이 붙으면 곧바로 끊긴다
LOOSEN_SEC = 60           # 작업 허가를 못 걷었으면 이만큼 뒤에 다시 걷어 본다. 그동안은 하던 대로 허가를 준다
NAME_SEC = 8                # 잇기 앞에 창구로 이름을 묻는 시한
NAME_LATE_SEC = 10          # 이은 뒤 이만큼 지나도 이름을 못 들으면 까닭을 상태에 적는다
NAME_HOLD_SEC = 120         # 창구가 붙는데 이름을 안 말할 때 잇기를 미루는 상한. 지나면 문을 막은 채 잇고 듣는다
PREVIEW_AGENT = 11           # 미리보기의 소켓을 아는 짝의 판
MUTE = False                # `Link._ask_name`: 창구에 붙었는데 이름을 못 들었다 — 「창구가 없다」(None)와 다르다
HOLD_GAP_SEC = 15           # 못 끝낸 격리를 다시 미는 간격
DRAIN_SEC = 3.0             # 걷기 앞에서 붙은 연결이 빠지기를 기다리는 시간. 콘솔이 뜨는 길에서도 불려 짧다
AFRESH_SEC = 180            # 새 프로세스의 `ensure` 하나의 시한. 배포가 `pc-link restart` 에 주는 것과 같다
_UP = ("active", "activating", "reloading", "refreshing")


def run_path(*parts):
    return wdhome.path("run", *parts)


def _make_run():
    os.makedirs(wdhome.own_in_test(run_path()), mode=0o700, exist_ok=True)


def _write_json(path, row):
    """읽는 쪽이 반쯤 쓴 파일을 안 보게 바꿔 끼운다."""
    wdhome.own_in_test(path)
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(row, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def _own_folder(folder):
    """소켓을 둘 폴더(0700)를 갖춘다. 이 사용자의 진짜 폴더가 아니면 `OSError`."""
    wdhome.own_in_test(folder)
    with contextlib.suppress(FileExistsError):
        os.mkdir(folder, 0o700)
    st = os.lstat(folder)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise OSError(f"{folder} 가 이 사용자의 진짜 폴더가 아니다")
    if stat.S_IMODE(st.st_mode) != 0o700:
        os.chmod(folder, 0o700)


def _oneline(said, most=300):
    """짝이 보낸 까닭 → 상태에 적을 한 줄."""
    return " ".join(str(said or "").encode("utf-8", "replace").decode().split())[:most]


def _clock(ahead=0):
    """→ `(이 PC 의 부팅 번호, 켜진 뒤 깨어 있던 초)`. 못 읽으면 `("", 0)` — 읽는 쪽이 벽시계로 센다. 잠든 시간을 빼는 까닭은 `permit_age` 에 있다."""
    try:
        return pcagent._boot_id(), int(time.clock_gettime(time.CLOCK_MONOTONIC)) + ahead
    except (OSError, ValueError, IndexError):
        return "", 0


class PermitUnread(ValueError):
    """마지막 허가의 때를 못 읽었다. 「준 적이 없다」도 「오래됐다」도 아니다."""


def permit_age(row):
    """다리의 상태(`links()` 의 하나) → 마지막 허가를 준 뒤 흐른 초. **준 적이 없으면 None, 못 읽었으면 `PermitUnread` 를 던진다** — 값으로 돌려주면
    그것을 「준 적이 없다」나 「방금」으로 읽는 자리가 생기고, 앞의 것은 도는 세션을 옮긴다.

    이 PC 가 켜진 뒤의 초를 넘지 않는다: 관제소 PC 가 꺼져 있던 동안은 작업자가 끊긴 것이 아니다. **잠든 동안도 안 센다**(`CLOCK_MONOTONIC`).
    `/proc/uptime` 과 `CLOCK_BOOTTIME` 은 그것도 세어, 잠들었다 깬 관제소가 다시 이어 보기도 전에 「20분이 지났다」고 읽는다. 작업자는 그동안에도 제
    시계로 세니 여기의 초는 흐른 시간보다 짧거나 같다. 그래서 여기가 20분이면 작업자의 허가(9분)는 이미 다했다. 틀려도 늦게 옮기는 쪽이다.

    부팅 번호가 같으면 이 초로 세어 벽시계가 뛰어도 안 흔들리고, 그 칸이 없는 옛 파일만 벽시계로 센다."""
    if row.get("unread"):
        raise PermitUnread("다리의 상태 파일을 못 읽었다")
    if not row.get("permit"):
        return None
    boot, up = _clock()
    if boot and row.get("permit_boot") and type(row.get("permit_up")) is int:
        return max(0, up - row["permit_up"]) if row["permit_boot"] == boot else up
    try:
        age = time.time() - time.mktime(time.strptime(str(row["permit"]), "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, OverflowError):
        raise PermitUnread(f"마지막 허가의 때를 못 읽는다: {_oneline(row['permit'], 60)}") from None
    return max(0, int(min(age, up) if boot else age))


def _now(ahead=0):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + ahead))


# ── 다리 하나 ─────────────────────────────────────────────────────────────

class _Stop(BaseException):
    """끝내라는 신호. `except Exception` 에 안 걸리고 끝까지 올라간다."""


class _End(Exception):
    """이음 하나가 끝났다. `code` 는 짝이 준 코드(없으면 빈 글), `refused` 면 다시 두드려도 안 풀린다."""

    def __init__(self, why, code="", refused=False):
        super().__init__(why)
        self.code, self.refused = code, refused


class _Slim:
    """작은 읽기 사본을 짓고 보낸다. 짓기는 스레드 하나다 — 디스크가 막혀 안 끝나도 맥박이 그 뒤에 안 선다. 잘 됐나와 까닭은 다리의
    상태 파일 `slim` 칸에 적는다."""

    def __init__(self, link):
        self.link, self.thread, self.began, self.got, self.row = link, None, 0.0, None, {}
        self.fresh()

    def fresh(self):
        """새 이음 — 짝이 무엇을 가졌는지 모르니 처음부터 보낸다."""
        self.sent, self.sending, self.due = "", "", 0.0

    def turn(self, now):
        """이어진 동안 고리마다 부른다. 답을 기다리는 동안은 새로 안 짓는다."""
        if self.thread is not None:
            if self.thread.is_alive():
                if now - self.began >= SLIM_SLOW_SEC:
                    self.tell(f"짓기가 {SLIM_SLOW_SEC:g}초 넘게 안 끝난다")
                return
            self.thread, (data, why) = None, self.got
            if why:
                self.tell(f"못 지었다({why})")
            elif slimdb.digest(data) == self.sent:
                self.tell("")
            else:
                self.sending = slimdb.digest(data)
                self.link.push("slim", data)
        elif now >= self.due and not self.sending:
            self.began, self.due = now, now + SLIM_SEC
            self.thread = threading.Thread(target=self._make, daemon=True)
            self.thread.start()

    def _make(self):
        try:
            self.got = slimdb.read(wdhome.path("tracker.db")), ""
        except Exception as e:  # noqa: BLE001 — 까닭은 상태에 적고 다음 차례에 다시 짓는다
            self.got = b"", f"{type(e).__name__}: {e}"

    def took(self, ok, why):
        if ok:
            self.sent, self.sending = self.sending, ""
            self.tell("", at=_now())
        else:                                           # 대개 사람이 치워야 풀린다(옛 DB 가 그 자리에 있다)
            self.sending, self.due = "", time.monotonic() + REFUSED_SEC
            self.tell(f"짝이 안 놓았다({why})")

    def tell(self, why, **more):
        row = {"at": "", **self.row, "why": why, **more}
        if row == self.row:
            return
        if why != self.row.get("why", ""):
            print(f"[다리 {self.link.name}] 작은 사본: {why or '다시 된다'}", file=sys.stderr, flush=True)
        self.row = row
        self.link.save()


class _Copies:
    """작업자의 훅과 `pc-run` 이 읽는 것 둘(`subagent-brake.json` 의 글, 원격 끄기 표지가 있나)을 부탁 `copies` 로 놓는다 — 바뀐 때와
    다시 이어진 때만. 부탁은 이 다리가 듣는 소켓으로 들어오니 스레드 하나에서 부른다(고리가 서면 자기 답을 못 듣는다)."""

    def __init__(self, link):
        self.link, self.why = link, ""
        self.fresh()

    def fresh(self):
        """새 이음 — 그 사이에 무엇이 바뀌었는지 모르니 다시 보낸다. 앞 이음의 스레드는 버린다."""
        self.thread, self.got, self.sent, self.due = None, [], None, 0.0

    def turn(self, now):
        """이어진 동안 고리마다 부른다. 답을 기다리는 동안은 새로 안 읽는다."""
        if self.thread is not None:
            if self.thread.is_alive():
                return
            self.thread, (value, why) = None, self.got.pop()
            if why:                             # 놓였는지 모른다 — 값이 앞의 것과 같아져도 다시 놓는다
                self.due, self.sent = now + REFUSED_SEC, None
            else:
                self.sent = value
            self.tell(why)
        elif now >= self.due and self.link.asks.up:
            self.due = now + COPIES_SEC
            try:
                value = self._read()
            except (OSError, UnicodeDecodeError) as e:      # 못 읽은 것을 「없다」로 보내지 않는다
                self.tell(f"못 읽었다({type(e).__name__}: {e})")
                return
            if value != self.sent:
                self.thread = threading.Thread(target=self._send, args=(value, self.got), daemon=True)
                self.thread.start()

    def _read(self):
        import config
        try:
            with open(wdhome.path("subagent-brake.json"), encoding="utf-8") as f:
                brake = f.read()
        except FileNotFoundError:
            brake = ""
        return {"brake": brake, "pcrun_off": os.path.exists(config.PCRUN_OFF)}

    def _send(self, value, got):
        try:
            import errand
            errand.call(self.link.name, "copies", value)
            got.append((value, ""))
        except Exception as e:  # noqa: BLE001 — 거절도 모름도 까닭을 적고 다음에 다시 놓는다(두 번 놓아도 같다)
            got.append((value, f"{type(e).__name__}: {e}"))

    def tell(self, why):
        if why != self.why:
            print(f"[다리 {self.link.name}] 훅이 읽는 사본: {why or '다시 된다'}", file=sys.stderr, flush=True)
        self.why = why


class _Mirror:
    """거울의 말을 `mirror.Sink` 에 넘기고, 지금을 다리의 상태 파일 `mirror` 칸에 적는다.

    `Sink` 는 짝이 feeder 를 새로 띄울 때마다 새것이다 — 바이트의 합을 양쪽이 0 부터 센다."""

    def __init__(self, link):
        self.link, self.sink, self.why, self.past = link, None, "", 0
        self.row, self.saved = {"live": "", "bytes": 0, "why": ""}, 0.0
        self.at = time.monotonic()                      # 산 목록이 마지막으로 선 때(없으면 기다리기 시작한 때)

    def fresh(self):
        """새 이음."""
        self.past, self.sink, self.at = self.row["bytes"], None, time.monotonic()

    def turn(self, now):
        """이어진 동안 고리마다 — 아무 말도 안 와도 까닭을 적는다 → 다음에 볼 때."""
        due = self.at + mirror.LOST_SEC
        if self.why or self.sink and self.sink.stopped:
            return float("inf")
        if now >= due:
            self.tell(f"산 목록이 {mirror.LOST_SEC:g}초 넘게 안 온다(마지막 {self.row['live'] or '없음'})")
            return float("inf")
        return due

    def heard(self, head, data):
        feed = head["feed"]
        if feed == "up":
            self.fresh()
            self.sink = mirror.Sink(self.link.name, self.link.answer)
            self.link.answer(head)                        # 짝은 이 되말 뒤의 답만 새 feeder 에게 준다
        elif feed == "down":
            self.tell(" ".join(str(head.get("why") or "까닭 없이 끝났다").split())[:300])
        elif self.sink:
            bad = self.sink.errors
            self.sink.take(head, data)
            if feed != "live" or self.sink.errors > bad and not self.sink.stopped:      # 꼴이 틀린 산 목록은 안 선다
                self.tell(self.why)
            elif self.sink.stopped:
                self.tell("")
            else:
                self.at = time.monotonic()
                self.tell("", live=_now())

    def flush(self):
        """받은 말을 다 넘겼다."""
        if self.sink:
            self.sink.flush()

    def tell(self, why, **more):
        """`why` 는 feeder 가 안 도는 까닭이고 다음 산 목록이 지운다. 없으면 못 적는 까닭(`Sink.why`)을 적는다."""
        self.why = why = why.encode("utf-8", "replace").decode()       # 짝이 준 글이다 — 못 적는 글자에 다리가 죽지 않게
        row = {**self.row, "bytes": self.past + (self.sink.bytes if self.sink else 0), "why": why or (self.sink.why if self.sink else ""), **more}
        turned, now = row["why"] != self.row["why"], time.monotonic()
        if turned:
            print(f"[다리 {self.link.name}] 거울: {row['why'] or '다시 된다'}", file=sys.stderr, flush=True)
        self.row = row
        if turned or now - self.saved >= MIRROR_SAVE_SEC:
            self.saved = now
            self.link.save()


class _Caller:
    """`run/ask/<이름>.sock` 에 이은 프로그램 하나 — 부탁 하나다."""

    def __init__(self, sock, now):
        self.sock, self.frames, self.out = sock, pcagent._Frames(cap=ASK_FRAME_MAX), bytearray()
        self.id, self.size, self.until = "", 0, now + ASK_READ_SEC      # `size` 는 `ASK_ROOM` 에서 잡아 둔 바이트
        self.asked = self.paused = self.done = False                    # 짝에게 보낼 줄에 섰다 · 자리를 기다린다 · 답을 다 줬다


class _Ask:
    """답을 기다리는 번호 하나. 같은 번호를 여럿이 물을 수 있다."""

    def __init__(self, name, at):
        self.name, self.at, self.size, self.callers, self.lines = name, at, 0, [], []


class _Asks:
    """부탁을 나른다. 부르는 쪽(`errand.call`)의 말을 짝에게 보내고 답을 번호로 찾아 돌려준다. 다리의 고리 하나가 모두 돌린다 — 막히는 일이 없다.

    - **「안 했다」는 한 바이트도 안 나간 것에만 답한다**(`_Out.recall`). 나간 뒤에 다리나 자식이 끊기면 답 없이 끊고, 부르는 쪽은 「모른다」로 읽는다.
    - **큰 부탁은 자리가 날 때만 받는다**(`ASK_ROOM`). 자리는 짝의 자식이 그것을 읽었다고 말할 때(`got` 이나 답) 난다.
    - 부르는 쪽이 먼저 끊어도 부탁은 거두지 않는다.

    받을 수 있나와 마지막 까닭은 다리의 상태 파일 `errand` 칸에 적는다. 까닭은 다시 받게 된 뒤에도 남는다."""

    def __init__(self, link):
        self.link, self.path = link, run_path("ask", f"{link.name}.sock")
        self.ear, self.up, self.no = None, False, ""         # `no` 는 지금 못 받는 까닭
        self.said, self.dead = None, ""                      # 산 자식이 말한 제 코드의 지문 · 없으면 왜 없나
        self.far = ""                                        # 그 자식이 창구를 못 놓은 까닭
        self.site = ""                                       # 그 자식이 읽고 뜬 사이트 설정의 지문
        self.calls, self.asks = {}, {}                       # 이은 차례대로의 `_Caller` · 번호 → `_Ask`
        self.row, self.saved = {"up": False, "code": "", "running": 0, "why": "", "at": ""}, 0.0

    # 듣기

    def open(self, no=""):
        """이어졌다. `no` 는 이 짝이 부탁을 모르는 까닭이다."""
        self.said, self.dead = None, no or "부탁을 돌릴 프로그램이 아직 안 떴다"
        self.gate(loud=bool(no))
        try:
            self._listen()
        except OSError as e:
            self.ear = None
            self.tell(why=f"부탁을 들을 자리를 못 놓았다: {e.strerror or e}")

    def gate(self, loud=False):
        """지금 부탁을 받나를 다시 정한다. 자식이 살아 있고 코드가 맞아야 받는다. `loud` 면 못 받는 까닭을 적는다 — 코드를 맞추는 중이라는 것은 이을 때마다
        있는 일이라 안 적는다. 이미 보낸 것의 답은 계속 듣는다."""
        code = self.link.code
        why = code.no(self.said, self.site) if code and (self.said is not None or code.behind()) else ""
        self.up = self.said is not None and not why
        self.no = "" if self.up else why or self.dead
        self.tell(up=self.up, **({"code": self.said} if self.up else {"why": self.no} if loud and not (why and code.busy()) else {}))

    def _listen(self):
        """앞의 다리가 남긴 소켓 파일은 바꿔 끼운다 — 같은 이름의 다리는 하나뿐이다(`Link._alone`). 우리 소켓이 아니면 안 건드린다."""
        folder = os.path.dirname(self.path)
        _own_folder(folder)
        if os.path.lexists(self.path) and not pcagent._own_sock(self.path):
            raise OSError(f"{self.path} 에 이 다리의 소켓이 아닌 것이 있다")
        # 다 갖춘 뒤에 이름을 바꾼다 — 아직 안 듣는 소켓이 보이지 않게. 끝 이름보다 짧으면 경로가 긴 PC 에서 묶기만 되고 아무도 못 붙는다
        new = os.path.join(folder, f".{self.link.name}.sock")
        with contextlib.suppress(FileNotFoundError):
            os.unlink(new)
        self.ear = ear = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            ear.bind(new)
            os.chmod(new, 0o600)
            ear.listen(ASK_BACKLOG)
            ear.setblocking(False)
            os.replace(new, self.path)
        except BaseException:
            ear.close()
            raise

    def cut(self):
        """이음이 끝났다. 기다리던 것에 모두 답하고 그만 듣는다."""
        self.said, self.dead = None, "다리가 끊겼다"
        self.up, self.no = False, self.dead
        self._lost()
        if self.ear:
            with contextlib.suppress(OSError):
                if pcagent._own_sock(self.path):
                    os.unlink(wdhome.own_in_test(self.path))
            self._accept(ASK_CALLERS + ASK_BACKLOG)
            if self.link.sel.get_map().get(self.ear):
                self.link.sel.unregister(self.ear)
            self.ear.close()
            self.ear = None
        for c in list(self.calls):
            if not c.done:
                self._hear(c)                                # 벌써 보내 놓은 것은 번호까지 읽어 「안 했다」고 답한다
            self._drop(c)
        self.tell(up=False, running=0)

    def turn(self, now):
        """이어진 동안 고리마다 → 다음에 볼 때."""
        for c in [c for c in self.calls if now >= c.until]:
            self._drop(c) if c.done or not c.id else self._refuse(c, "앞의 부탁이 밀려 보내지 못했다")
        for c in [c for c in self.calls if c.paused]:
            self._reserve(c)
        if self.ear and (len(self.calls) < ASK_CALLERS) != bool(self.link.sel.get_map().get(self.ear)):     # 자리가 다 찼으면 줄(`listen`)에 세워 둔다
            if len(self.calls) < ASK_CALLERS:
                self.link.sel.register(self.ear, selectors.EVENT_READ, self)
            else:
                self.link.sel.unregister(self.ear)
        if self.row["running"] != len(self.asks) and now - self.saved >= 1:
            self.tell(running=len(self.asks))
        late = self.saved + 1 if self.row["running"] != len(self.asks) else float("inf")
        return min((c.until for c in self.calls), default=late) if late == float("inf") else late

    def ready(self, who, mask):
        """`selectors` 가 깨웠다. `who` 는 등록할 때 준 것이다."""
        if who is self:
            self._accept(ASK_CALLERS - len(self.calls))
            return
        if who in self.calls and mask & selectors.EVENT_WRITE:
            self._send(who)
        if who in self.calls and mask & selectors.EVENT_READ and not who.done:
            self._hear(who)

    def _accept(self, n):
        for _ in range(n):
            try:
                sock, _addr = self.ear.accept()
            except OSError:                                  # 더 없다
                return
            sock.setblocking(False)
            c = _Caller(sock, time.monotonic())
            self.calls[c] = None
            self._watch(c)

    def _watch(self, c):
        """이 이음에서 볼 것을 맞춘다. 자리를 기다리는 동안은 안 읽는다. 답을 기다리는 동안 읽히는 것은 끊긴 것이다."""
        want = (0 if c.paused or c.done else selectors.EVENT_READ) | (selectors.EVENT_WRITE if c.out else 0)
        have = self.link.sel.get_map().get(c.sock)
        if not want:
            if have:
                self.link.sel.unregister(c.sock)
        elif not have:
            self.link.sel.register(c.sock, want, c)
        elif have.events != want:
            self.link.sel.modify(c.sock, want, c)

    # 부르는 쪽의 말

    def _hear(self, c):
        try:
            data = c.sock.recv(1 << 16)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data or c.asked:                              # 끊었거나, 한 이음에 부탁 하나라는 약속을 어겼다
            self._drop(c)
            return
        try:
            whole = next(c.frames.feed(data), None)
        except pcagent.Refusal:
            self._drop(c)
            return
        head, tail = whole or (c.frames.head, None)
        if head is None:
            return
        id = head.get("id")
        if head.get("errand") not in ("do", "what") or not isinstance(id, str) or not _ASK_ID.fullmatch(id) or len(json.dumps(head)) > ASK_HEAD_MAX:
            self._drop(c)
            return
        c.id = id
        if not self.up:
            self._refuse(c)
        elif whole:
            self._take(c, head, tail)
        elif head.get("len", 0) > ASK_SMALL and not c.size:
            self._reserve(c)

    def _reserve(self, c):
        """큰 부탁의 자리를 잡는다. 없으면 이 이음을 그만 읽는다 — 부르는 쪽이 제 관에서 기다린다. 먼저 온 것이 기다리면 함께 기다린다."""
        n, held = c.frames.head["len"], sum(x.size for x in self.calls) + sum(a.size for a in self.asks.values())
        ahead = any(x.paused for x in itertools.takewhile(lambda x: x is not c, self.calls))
        c.paused = ahead or bool(held) and held + n > ASK_ROOM
        if not c.paused:
            c.size = n
        self._watch(c)

    def _take(self, c, head, tail):
        a = self.asks.get(c.id)
        if a is None:
            name = head.get("name", head["errand"])
            a = self.asks[c.id] = _Ask(name if isinstance(name, str) and _ASK_NAME.fullmatch(name) else "?", time.monotonic())
        a.callers.append(c)                                  # 보내기 앞에 적는다
        a.size, c.size, c.asked, c.until = a.size + c.size, 0, True, float("inf")
        c.frames = None
        a.lines.append(self.link.out.put(pcagent.OUT_ASK, json.dumps(head).encode("ascii") + b"\n" + tail))

    # 짝의 말

    def heard(self, row, data):
        kind = row["errand"]
        if kind in ("up", "down"):                           # 자식이 바뀌었다 — 앞 자식에게 보낸 것의 답은 안 온다
            code = row.get("code", "")
            known = isinstance(code, str) and _CODE.fullmatch(code)
            self.said = code if kind == "up" and known else None
            self.site = site if isinstance(site := row.get("site"), str) else ""
            self.far = _oneline(row.get("far"))
            self.dead = "" if self.said is not None else "짝의 코드 지문을 못 읽어 부탁을 안 보낸다" if kind == "up" else _oneline(row.get("why") or "까닭 없이 끝났다")
            self._lost()
            self.tell(running=0)
            if kind == "down":
                self.link.dumb = True                        # 놓인 코드의 자식이 죽는다 — 이름을 들으려면 새 코드가 있어야 한다
            if self.link.code:
                self.link.code.tell(at=self.said or "")
                self.link.code.met(self.said)
            self.gate(loud=True)
            if kind == "up":                                 # 창구가 안 떠도 첫 줄로 듣는다. 칸이 없는 옛 코드면 새 코드가 간다
                self.link.called(_named({"ok": True, **row}))
            return
        a = self.asks.get(row.get("id")) if isinstance(row.get("id"), str) else None
        if a is None or kind not in ("got", "end", "is"):
            return
        a.size, last = 0, kind != "got"
        if last:
            del self.asks[row["id"]]
            state = row.get("state")
            print(f"[다리 {self.link.name}] 부탁 {row['id']} {a.name} {state if state in ('none', 'started', 'done', 'refused', 'failed') else '?'} "
                  f"{time.monotonic() - a.at:.1f}초", flush=True)
        for c in list(a.callers):
            self._answer(c, row, data, last)

    def _lost(self):
        """보낸 것의 답을 더는 못 듣는다. 이미 나가기 시작한 번호는 답 없이 끊고, 한 바이트도 안 나간 번호는 거두고 「안 했다」고 답한다."""
        asks, self.asks = self.asks, {}
        for a in asks.values():
            back = [self.link.out.recall(line) for line in a.lines]
            for c in list(a.callers):
                self._refuse(c) if all(back) else self._drop(c)

    # 답하기

    def _refuse(self, c, why=""):
        body = json.dumps({"code": "away", "reason": why or self.no}).encode("ascii")
        self._answer(c, {"errand": "end", "id": c.id, "state": "refused", "len": len(body)}, body, True)

    def _answer(self, c, row, data, last):
        c.out += json.dumps(row).encode("ascii") + b"\n" + data
        if last:
            c.done, c.paused, c.size, c.until = True, False, 0, time.monotonic() + ASK_SEND_SEC
        self._send(c)

    def _send(self, c):
        try:
            while c.out:
                del c.out[:c.sock.send(c.out[:1 << 16])]
        except BlockingIOError:
            pass
        except OSError:
            self._drop(c)
            return
        self._drop(c) if c.done and not c.out else self._watch(c)

    def _drop(self, c):
        if c not in self.calls:
            return
        del self.calls[c]
        if self.link.sel.get_map().get(c.sock):
            self.link.sel.unregister(c.sock)
        c.sock.close()
        if c.id in self.asks and c in self.asks[c.id].callers:
            self.asks[c.id].callers.remove(c)

    def tell(self, **cells):
        if cells.get("why"):
            cells["at"] = _now()
            if cells["why"] != self.row["why"]:
                print(f"[다리 {self.link.name}] 부탁: {cells['why']}", file=sys.stderr, flush=True)
        if (row := {**self.row, **cells}) != self.row:
            self.row, self.saved = row, time.monotonic()
            self.link.save()


def _with_parent():
    """→ `preexec_fn`: 다리가 어떤 신호로 죽든 함께 죽는다. `-N` 인 ssh 는 표준 입력을 안 읽어, 관이 닫혀 끝나는 다리의 ssh 와 달리 혼자 남는다."""
    me, tie = os.getpid(), pcagent._parent_tie()

    def go():
        if tie:
            tie()
        if os.getppid() != me:                           # 묶기 앞에서 벌써 죽었다
            os._exit(1)
    return go


class _Far:
    """창구의 관제소 쪽 끝. 제 ssh 를 하나 쥐고, 이어진 동안 `ping` 으로 닿는지를 재 상태의 `far` 칸에 적는다. 부탁의 자식이 듣는 소켓을 쥐고 있어, 그 자식이
    살았는데 말없이 끊기면 sshd 가 거절한 것이다.

    **다리의 ssh 에 얹지 않는다.** 저장소를 처음 받는 몇 분 동안 같은 ssh 의 작은 물음 하나가 5ms 에서 1초로 늘고(12-26 에 무선으로 쟀다), 그러면 그
    작업자의 DB 문이 걸음마다 1초씩 락을 쥔다. 이 ssh 는 다리가 이어지고 부탁의 자식이 뜬 뒤에 띄운다. 지면 이것만 점점 드물게 다시 띄우고, 다리와 함께
    끝낸다."""

    def __init__(self, link):
        self.link, self.path = link, farside.hub_sock(link.name)
        self.row = {"up": False, "why": "", "at": ""}
        self.no = ""                                         # 이번 이음에 창구가 없는 까닭
        self.p, self.err, self.at, self.live = None, b"", 0.0, False       # 창구의 ssh · 그 표준 오류의 끝 · 띄운 때 · 자리를 놓았나
        self.gap, self.again = FAR_GAP_SEC, 0.0              # 다시 띄우기까지 · 그때
        self.due, self.knock = 0.0, None                     # 다음에 두드릴 때 · 두드리는 중인 `(스레드, 답)`
        self.whose = None                                    # 마지막 두드리기가 들은 이름(`_named`)

    def open(self, no=""):
        """다리가 이어졌다."""
        self.no, self.gap, self.again = no, FAR_GAP_SEC, 0.0
        self.tell(False, no)

    def argv(self):
        return self.link.ssh_argv([], ["-N", "-o", "StreamLocalBindUnlink=yes", "-L", f"{self.path}:{farside.worker_sock()}"])

    def turn(self, now):
        """→ 다음에 볼 때. 두드리기는 스레드가 한다."""
        if self.no:
            return float("inf")
        if self.link.asks.said is None:                      # 서버를 띄우는 자식이 없다. 벌써 뜬 ssh 는 둔다 — 새 자식의 소켓에도 이어진다
            self.knock, self.due, self.again = None, 0.0, 0.0
            if self.row["up"] or self.row["why"]:
                self.tell(False, self.link.asks.dead)
            return float("inf")
        if self.p and (self.p.poll() is not None or not self.live and now >= self.at + FAR_OPEN_SEC):
            self._over(now)
        if not self.p and now >= self.again:
            self._start(now)
        if not self.p:
            return self.again
        if not self.live:
            if not pcagent._own_sock(self.path):
                return now + 0.2
            self.live, self.due = True, 0.0
        if self.knock and not self.knock[0].is_alive():
            up, why = self.knock[1][0]
            self.knock, self.due = None, now + (FAR_SEC if up or why == FAR_SHUT else FAR_BAD_SEC)     # sshd 의 거절은 이 이음에서 안 풀린다
            self.tell(up, why)
            if up:
                self.link.called(self.whose)
        if not self.knock and now >= self.due:
            got = []
            self.knock = threading.Thread(target=lambda: got.append(self._knock()), daemon=True), got
            self.knock[0].start()
        return now + 0.2 if self.knock else self.due

    def _start(self, now):
        """ssh 를 띄운다. 그 이름의 것을 무엇이든 지우고 묶으므로 우리 소켓인지 먼저 보고, 남은 것은 치워 둔다 — 파일이 다시 서면 새 ssh 가 묶은 것이다."""
        self.err, self.at = b"", now
        try:
            _own_folder(os.path.dirname(self.path))
            if os.path.lexists(self.path):
                if not pcagent._own_sock(self.path):
                    raise OSError(f"{self.path} 에 이 다리의 소켓이 아닌 것이 있다")
                os.unlink(self.path)
        except OSError as e:
            self._later(now, f"창구를 놓을 자리를 못 잡았다: {e.strerror or e}")
            return
        try:
            self.p = subprocess.Popen(self.argv(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, preexec_fn=_with_parent())
        except (OSError, subprocess.SubprocessError) as e:
            self._later(now, f"창구의 ssh 를 못 띄웠다: {e}")
            return
        os.set_blocking(self.p.stderr.fileno(), False)
        self.link.sel.register(self.p.stderr, selectors.EVENT_READ, self)

    def ready(self):
        """ssh 가 표준 오류에 적었거나 끝났다. 거절마다 한 줄을 적으므로 읽어 주지 않으면 관이 차 ssh 가 선다."""
        if not self._read():
            self.link.sel.unregister(self.p.stderr)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.p.wait(1)

    def _read(self):
        """→ 더 올 것이 있나."""
        try:
            data = os.read(self.p.stderr.fileno(), 1 << 16)
        except BlockingIOError:
            return True
        self.err = (self.err + data)[-ERR_KEEP:]
        return bool(data)

    def _over(self, now):
        """ssh 가 끝났거나 시한이 지나도록 자리를 못 놓았다."""
        rc, live = self.p.poll(), self.live
        self._drop()
        if now - self.at > FAR_GAP_MAX_SEC:                  # 오래 붙어 있었다
            self.gap = FAR_GAP_SEC
        said = [x.strip() for x in self.err.decode("utf-8", "replace").splitlines() if x.strip()]
        why = f"{FAR_OPEN_SEC}초 안에 안 이어진다" if rc is None else f"ssh 가 끝났다({' / '.join(said[-2:])[:300] or f'종료 코드 {rc}'})"
        self._later(now, f"창구의 {why}" if live else f"ssh 가 창구를 못 놓았다: {why}")

    def _later(self, now, why):
        self.again, self.gap = now + self.gap, min(self.gap * 2, FAR_GAP_MAX_SEC)
        self.tell(False, why)

    def _drop(self):
        """ssh 를 끝내고 소켓 파일을 치운다 — 부르는 쪽이 곧바로 「안 닿는다」로 읽는다."""
        p = self.p
        if p.poll() is None:
            p.kill()
            p.wait()
        self._read()
        with contextlib.suppress(KeyError):                  # `ready` 가 뺐거나 고리가 끝났다
            self.link.sel.unregister(p.stderr)
        with contextlib.suppress(OSError):
            if pcagent._own_sock(self.path):
                os.unlink(wdhome.own_in_test(self.path))
        self.p, self.live, self.knock = None, False, None    # 닫기 앞이다 — 사이에 신호가 오면 `run` 이 `cut` 을 한 번 더 부른다
        p.stderr.close()

    def _knock(self):
        """→ `(닿나, 안 닿는 까닭)`."""
        try:
            sock, row = farpipe.dial(self.path, {"do": "ping"}, time.monotonic() + FAR_WAIT_SEC)
            sock.close()
            self.whose = _named(row)
            return (True, "") if row.get("ok") is True or row.get("code") == "busy" else (False, f"창구가 거절했다: {row.get('why')}")
        except farpipe.Cut:
            return False, self.link.asks.far or FAR_SHUT
        except TimeoutError:
            return False, f"그 PC 의 창구가 {FAR_WAIT_SEC}초 안에 답하지 않는다"
        except Exception as e:  # noqa: BLE001 — 까닭은 상태에 선다
            return False, f"창구에 못 닿았다: {getattr(e, 'strerror', '') or e}"

    def cut(self):
        """다리가 끝났다."""
        if self.p:
            self._drop()
            self.tell(False, "다리가 끊겼다")

    def tell(self, up, why):
        if (up, why) != (self.row["up"], self.row["why"]):
            self.row = {"up": up, "why": why, "at": _now()}
            if self.link.linked:
                if up or why:
                    print(f"[다리 {self.link.name}] 창구: {why or '열렸다'}", flush=True)
                self.link.save()


def _named(row):
    """창구의 `ping` 이나 부탁 자식의 `up` 이 말한 `owner.state` 의 넷. 그 칸을 모르는 옛 코드면 `()`, 못 들었으면 None."""
    if row.get("ok") is not True:
        return None
    if "owner" not in row:
        return ()
    got = row["owner"]
    good = isinstance(got, list) and len(got) == 4 and type(got[0]) is bool and type(got[1]) is int and isinstance(got[2], str) and isinstance(got[3], str)
    return owner.Owner(*got) if good else None


def _theirs_at(name):
    return run_path(f"theirs-{name}.json")


def theirs(name, target):
    """이 작업자가 다른 관제소의 것이라 다리를 놓았으면 `{"owner", "gen"}`, 아니면 None. 사람이 다시 점검하거나(`again`) 그 PC 가 이 관제소의 이름을 말할
    때까지 남는다. ssh 자리나 이 관제소의 이름이 그때와 다르면 옛말이다."""
    try:
        with open(_theirs_at(name), encoding="utf-8") as f:
            got = json.load(f)
        if (got["target"], got["own"]) != (target, owner.mine()[1]):
            return None
        return {"owner": str(got["owner"]), "gen": int(got["gen"])}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, LookupError):
        return {"owner": "", "gen": 0}


def again(name):
    """사람이 다시 점검한다 — 다리가 다시 이름을 묻게 한다 → 놓아 둔 다리였나."""
    try:
        os.unlink(wdhome.own_in_test(_theirs_at(name)))
    except FileNotFoundError:
        return False
    return True


def _preview_at(at=None):
    """화면 미리보기가 듣는 자리 — 콘솔과 같은 주소의 `config.PREVIEW_PORT` 다(`preview.HOST`)."""
    import config
    return f"{_console_at(at).rpartition(':')[0]}:{config.PREVIEW_PORT}"


def _console_at(at=None):
    """콘솔이 듣는 자리(`주소:포트`). 거는 쪽이 이 PC 의 ssh 라 콘솔이 wg 주소에만 떠 있어도 닿고, 모든 주소에서 들으면 루프백으로 간다.
    ssh 는 이을 때 이 자리를 안 두드린다 — 콘솔이 꺼져 있어도 다리는 이어진다. 인증서는 부르는 쪽이 원래 주소로 확인한다. `at` 은 콘솔이 뜨며 적은 제
    자리다(`pccode.console_at`, 없으면 배포가 적은 것) — 다리의 유닛은 콘솔의 환경변수를 모른다."""
    import config
    bind, port = (at["bind"], at["port"]) if at else (config.CONSOLE_BIND, config.CONSOLE_PORT)
    host = str(bind or "").strip().strip("[]")
    host = {"": "127.0.0.1", "0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
    return f"{f'[{host}]' if ':' in host else host}:{port}"


class _Code:
    """작업자에 이 관제소와 같은 코드를 놓는다. 받는 쪽은 `pcagent.code_conf`·`code_put`·`code_plugin`, 보낼 것은 배포가 적은 `pccode.wanted` 다.

    걸음은 넷이고 앞엣것이 돼야 다음으로 간다: `prepare`(적은 것이 없거나 앞 배포의 것일 때만 묶음을 짓는다), `conf`(사이트 설정과 토큰), `put`(짝의 코드가 다를 때만),
    `plugin`. 이을 때마다, 그리고 배포가 보낼 것을, 또는 콘솔이 제 자리를 새로 적으면 `conf` 부터 다시 한다. 관제소의 토큰만 바뀌면 `conf` 만 한 번 더 한다(`_turned`). 걸음마다
    프로세스 하나이고 다리의 고리는 끝났나만 본다 — 멎은 것은 시한에 죽이고 점점 드물게 다시 한다. 미룸은 `put` 이 됐거나 다 끝났거나 보낼 것이 바뀌었을 때만
    처음으로 돌아간다 — 작은 걸음이 됐다고 돌리면 보내기가 다리를 끊는 회선에서 문과 거울이 5초마다 함께 끊긴다.

    - **부탁은 짝의 자식이 바라는 지문과 지금 놓인 사이트 설정의 지문을 말할 때만 연다**(`no`). 못 놓아도 문과 거울과 허가와 콘솔의 소켓은 이어 둔다.
    - 플러그인은 한 번도 등록된 적이 없을 때만 부탁을 막는다. 훅이 없는 세션은 관제소와 끊겨도 안 멈춘다. 갱신이 진 것은 적기만 한다.
    - 토큰은 이름 없는 메모리 파일로 ssh 의 표준 입력에만 준다. 인자와 로그와 상태 파일에는 어느 걸음인가와 짝이 준 까닭만 있다."""

    SAY = {"prepare": "보낼 묶음을 짓는 중", "conf": "사이트 설정을 맞추는 중", "put": "새 코드를 보내는 중", "plugin": "세션 쪽 플러그인을 맞추는 중"}

    def __init__(self, link):
        import pccode
        self.link, self.kit = link, pccode
        self.want = self.mark = None                         # 보낼 것 · 그것을 적은 때
        self.old, self.has, self.hooks = "", "", False       # 코드를 못 받는 짝이면 그 까닭 · 짝에 놓인 지문 · 플러그인을 등록해 봤나
        self.site, self.again, self.look = "", False, 0.0    # 짝에 놓인 사이트 설정의 지문 · 자식이 딴 코드라 이미 다시 놓아 봤나 · 배포 사본을 다시 볼 때
        self.conf = self.done = False
        self.token, self.peek = "", 0.0                      # 마지막으로 보낸(보내려던) 토큰의 지문 — 메모리에만 둔다 · 토큰 파일을 다시 볼 때
        self.p, self.step, self.at, self.until = None, "", 0.0, 0.0
        self.gap, self.due = CODE_GAP_SEC, 0.0
        self.row = {"at": "", "now": "", "why": "", "note": ""}

    # 부탁을 보내도 되나

    def behind(self):
        return bool(self.old or not self.want or self.has != self.want.code)

    def busy(self):
        return bool(self.row["now"] and not self.row["why"])

    def no(self, said, site):
        """`said`(산 자식이 말한 지문, 없으면 None)와 `site`(그 자식이 읽고 뜬 사이트 설정의 지문)에 부탁을 못 보내는 까닭. 보내도 되면 빈 글."""
        how = self.row["why"]
        if self.old:
            return self.old
        if not self.link.sure:
            return "누구의 작업자인지 아직 못 들었다" + (f" — {how}" if how else "")
        if self.behind() or said not in (None, self.want.code):
            return "코드가 다르다 — " + (how or f"{self.SAY.get(self.row['now'], '새 코드로 뜨는 중')}이다")
        if not self.conf:
            return "작업자의 사이트 설정을 아직 못 맞췄다" + (f" — {how}" if how else "")
        if said is not None and not (site and site == self.site):
            return ("작업자가 새 사이트 설정으로 뜨는 중이다" if site else
                    "작업자의 자식이 어느 사이트 설정으로 떴는지 모른다 — 짝의 pcagent.py 를 이 관제소의 것으로 바꿔야 한다")
        if not self.hooks:
            return "세션 쪽 플러그인이 등록되지 않아 세션을 맡기지 않는다" + (f" — {how}" if how else "")
        return ""

    def facts(self):
        """콘솔의 실제 자리. 콘솔도 배포도 적은 것이 없으면 None."""
        want = self.kit.wanted()
        return want.facts if want else self.kit.console_at()

    # 다리의 고리가 부른다

    def open(self, row):
        """이어졌다. `row` 는 짝의 첫 줄이다."""
        code = row.get("code")
        self.old = "" if isinstance(code, str) else (f"짝의 pcagent 가 판 {row.get('version')} 이라 부탁이나 관제소의 코드를 모른다 — 새것으로 "
                                                     "바꿔야 한다(관제소의 pcagent.py 를 그 PC 의 ~/.local/share/watchdog-pc/ 에 복사)")
        self.has, self.hooks = "" if self.old else code, row.get("plugin") is True
        self.tell(at="", why=self.old or (self.row["why"] if self.due > time.monotonic() else ""), note="")
        self._load()

    def cut(self):
        """이음이 끝났다. 하던 걸음을 버린다."""
        how = {}
        if self.p:
            if self.step == "put":                           # 보내기가 다리를 끊었을 수 있다
                how = {"why": f"새 코드를 보내는 중에 다리가 끊겼다 — {self.gap:g}초 뒤에 다시 보낸다"}
                self._later()
            self._end()
        self.has, self.conf, self.done = "", False, False
        self.tell(at="", now="", **how)

    def met(self, said):
        """자식이 새로 떠 제 코드를 말했다. 놓은 것과 다르면 늦게 온 앞 다리의 보내기가 링크를 되돌린 것일 수 있어 한 번만 다시 놓는다."""
        if said is None or not self.want or self.again or self.has != self.want.code or said == self.has:
            return
        self.has, self.again = said, True
        self.tell(now=self._next())

    def turn(self, now):
        """이어진 동안 고리마다 → 다음에 볼 때."""
        if self.old:
            return float("inf")
        if self.p and (self.p.poll() is not None or now >= self.until):
            self._over()
        if not self.p:
            if self._moved(now):
                self._load()
            elif self._turned(now):                          # 진 까닭으로 미루던 것이면 한 번 당기되 미루는 폭은 그대로다
                self.conf, self.due = False, 0.0
                self.link.asks.gate()
            if (step := self._next()) and now >= self.due:
                if step == "prepare" and self.kit.deploying():
                    self.due = now + CODE_SAME_SEC
                    self.tell(now="", why="관제소의 배포가 도는 중이라 끝난 뒤에 묶음을 짓는다")
                    self.link.asks.gate(loud=True)
                else:
                    self._go(step, now)
        return now + CODE_LOOK_SEC if self.p else min(self.look, self.peek, self.due if self._next() else float("inf"))

    def _moved(self, now):
        """보낼 것이 바뀌었나. 배포 사본은 가끔만 견주고, 배포가 도는 동안은 안 본다 — 끝에 `prepare` 가 새로 적거나, 지면 지운다."""
        if self.kit.stamp() != self.mark:
            return True
        if now < self.look:
            return False
        self.look = now + CODE_SAME_SEC
        return not self.kit.deploying() and self.kit.wanted() != self.want

    def _turned(self, now):
        """보낸 뒤로 관제소의 토큰이 바뀌었나. 보낼 것이 없거나 아직 `conf` 를 안 했으면 어차피 새 값이 간다. 못 읽은 것은 바뀐 것이 아니다."""
        if now < self.peek:
            return False
        self.peek = now + CODE_SAME_SEC
        mark = self.kit.token_print()
        if not mark or mark == self.token or not (self.want and self.link.sure):
            return False
        self.token = mark
        return True

    # 걸음

    def _load(self):
        sitecfg.reset_for_tests()                            # 다리는 배포보다 오래 살 수 있다 — 사이트 설정을 새로 읽는다
        mark, want = self.kit.stamp(), self.kit.wanted()
        if (mark, want) != (self.mark, self.want):           # 새로 보낼 것이다. 앞의 것이 진 까닭으로 미루지 않는다
            self.gap, self.due, self.again = CODE_GAP_SEC, 0.0, False
        self.want, self.mark, self.conf, self.done, self.look = want, mark, False, False, time.monotonic() + CODE_SAME_SEC
        if self.want and self.link.console and not self.link.dark() and _console_at(self.want.facts) != self.link.console:
            raise _End("콘솔의 자리가 바뀌어 다시 잇는다")
        self.link.asks.gate()

    def _next(self):
        """이름을 듣기 앞에는 이름을 말할 코드가 그 PC 에 없을 때만 코드를 놓는다. 사이트 설정과 토큰은 이 관제소의 작업자인 것을 들은 뒤에만 간다."""
        if not self.link.sure and self.has and not self.link.dumb:
            return ""
        if not self.want:
            return "prepare"
        if not self.link.sure:
            return "put" if self.has != self.want.code else ""
        return "conf" if not self.conf else "put" if self.has != self.want.code else "" if self.done else "plugin"

    def _go(self, step, now):
        words = {"put": ["code-put", str(self.link.gen), self.want.code if self.want else ""], "conf": ["code-conf", str(self.link.gen)],
                 "plugin": ["code-plugin", str(self.link.gen)]}
        argv = self.link.ssh_argv(words[step]) if step in words else [sys.executable, os.path.abspath(self.kit.__file__), "prepare"]
        self.step, self.at, self.until = step, now, now + CODE_SEC[step]
        self.tell(now=step)
        try:
            with contextlib.ExitStack() as last:
                feed = subprocess.DEVNULL
                if step == "put":
                    feed = last.enter_context(open(self.want.path, "rb"))
                elif step == "conf":
                    self.token = self.kit.token_print()      # 읽기 앞에서 — 그사이 바뀌면 한 번 더 간다
                    data = self.kit.handover(self.want.facts)
                    feed = last.enter_context(os.fdopen(os.memfd_create("conf"), "w+b"))        # 관에 쓰면 ssh 가 안 읽는 동안 다리가 선다
                    feed.write(data)
                    feed.seek(0)
                self.p = subprocess.Popen(argv, stdin=feed, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except self.kit.Failed as e:
            self._fail(str(e))
        except Exception as e:  # noqa: BLE001 — 깨진 사이트 설정 하나로 DB 로 가는 길까지 끊지 않는다. 글에는 값이 들 수 있어 이름만 적는다
            self.want = self.kit.wanted()                    # 묶음이 그사이 치워졌으면 다시 짓는다
            self._fail(f"{self.SAY[step]} 졌다: {getattr(e, 'strerror', None) or type(e).__name__}")
        else:
            for f in (self.p.stdout, self.p.stderr):
                os.set_blocking(f.fileno(), False)

    def _end(self):
        """도는 걸음을 끝낸다 → `(종료 코드, 표준 출력, 표준 오류)`. 시한을 넘긴 것이면 종료 코드가 None 이다."""
        p, self.p = self.p, None
        rc = p.poll()
        if rc is None:
            p.kill()
            p.wait()
        said = []
        for f in (p.stdout, p.stderr):
            with f:
                said.append((f.raw.read(CODE_SAY_MAX) or b"").decode("utf-8", "replace"))
        return rc, *said

    def _over(self):
        rc, out, err = self._end()
        step, took = self.step, time.monotonic() - self.at
        lines = [x.strip() for x in err.splitlines() if x.strip()]
        if rc is None:
            self._fail(f"{self.SAY[step]} {CODE_SEC[step]:g}초 안에 안 끝나 그만뒀다")
            return
        if step == "prepare":
            self._load()
            if rc or not self.want:
                self._fail(lines[-1] if lines else f"보낼 묶음을 못 지었다(종료 코드 {rc})")
            else:
                self._well(step, took)
            return
        row = {}
        for ln in out.splitlines():                          # 로그인 셸이 찍은 글이 앞에 올 수 있다
            with contextlib.suppress(ValueError, RecursionError):
                got = json.loads(ln)
                row = got if isinstance(got, dict) and "ok" in got else row
        good = row.get("ok") is True and (step != "put" or row.get("code") == self.want.code)
        if step == "plugin" and "registered" in row:
            self.hooks = row["registered"] is True
        if not good:
            self._fail(str(row.get("reason") or row.get("code") or "") if row else
                       f"{self.SAY[step]} ssh 가 끝났다({lines[-1] if lines else f'종료 코드 {rc}'})")
            return
        if step == "conf":
            self.conf, self.site = True, site if isinstance(site := row.get("site"), str) else ""
        elif step == "put":
            self.has, self.done = self.want.code, False
        else:
            self.done = True
        self._well(step, took, str(row.get("bin") or ""))

    def _well(self, step, took, note=""):
        self.due = 0.0
        if step in ("put", "plugin"):
            self.gap = CODE_GAP_SEC
        if step in ("prepare", "put"):
            print(f"[다리 {self.link.name}] 코드: {self.want.code[:8]} 을 {'지었다' if step == 'prepare' else '놓았다'}({took:.1f}초)", flush=True)
        self.tell(now=self._next(), why="", **({"note": _plain(note)} if step == "plugin" else {}))
        self.link.asks.gate(loud=True)

    def _later(self):
        self.due, self.gap = time.monotonic() + self.gap, min(self.gap * 2, CODE_GAP_MAX_SEC)

    def _fail(self, why):
        self._later()
        self.tell(now="", why=_plain(why) or "까닭 없이 졌다")
        self.link.asks.gate(loud=True)

    def tell(self, **cells):
        """`at` 은 산 자식이 말한 지문, `now` 는 남은 걸음(없으면 빈 글), `why` 는 못 맞춘 까닭, `note` 는 막지는 않는 것이다."""
        for k in ("why", "note"):
            if cells.get(k) and cells[k] != self.row[k]:
                print(f"[다리 {self.link.name}] 코드: {cells[k]}", file=sys.stderr, flush=True)
        if (row := {**self.row, **cells}) != self.row:
            self.row = row
            self.link.save()


def _plain(text):
    """짝이 준 글 → 한 줄."""
    return " ".join(str(text).encode("utf-8", "replace").decode().split())[:300]


class Link:
    """이름 하나의 다리. `run()` 은 끝내라는 신호를 받거나 이 PC 가 관제소 PC 가 아니게 될 때까지 돈다. `feed` 면 거울도 받고
    `errand` 면 부탁도 나른다 — 다리의 이름이 그 PC 이름이다."""

    def __init__(self, name, target, *, loopback=False, key="", ssh_config="", ssh="ssh", feed=False, errand=False):
        self.name, self.target, self.loopback = name, target, loopback
        self.key, self.ssh_config, self.ssh = key, ssh_config, ssh
        self.proc, self.linked, self.gen = None, False, 0
        self.out, self.sel, self.row = pcagent._Out(-1), None, {}
        self.slim = _Slim(self)
        self.mirror = _Mirror(self) if feed else None
        self.asks = _Asks(self) if errand else None
        self.far = _Far(self) if errand else None
        self.gather = None if loopback or not errand else gather.Follow(name, self.save)
        self.copies = None if loopback or not errand else _Copies(self)      # loopback 은 제 파일을 제게 놓는다
        self.code, self.console = None if loopback or not errand else _Code(self), ""      # `console` 은 이번 이음이 넘긴 콘솔의 자리
        self.permit = self.permit_why = ""              # 작업 허가를 마지막으로 준 때 · 짝이 못 적은 까닭
        self.permit_boot, self.permit_up = "", 0        # 그때 이 PC 의 부팅 번호 · 켜진 뒤 깨어 있던 초
        self.lent = False                               # 그 PC 에 허가 파일이 남아 있을 수 있다 — `_let_go` 가 걷은 것을 봐야 거짓이다
        self.met = self.back = ""                       # 그 PC 가 마지막으로 답한 때 · 격리 아닌 마지막 이음의 표지. 시계가 아니라 같은지로만 견준다(`pcmove._stale`)
        self.on = False                                 # 마지막으로 두드렸을 때 이어지지는 않았어도 답은 했다 — 켜져 있다
        self.hand, self.loosen = False, 0.0             # 그 PC 의 허가를 걷었고 안 준다(설정 `link.move`) · 못 걷었으면 다시 걷어 볼 때
        self.via = self.hop = ""                        # 거쳐 가는 작업자의 이름 · 그 ssh 자리. 빈 글이면 곧은 길이다
        self.kept = True                                # 지금이 파일에도 있나 — 마지막 `save` 의 답
        self.look, self.knock = 0.0, None               # 거치는 동안: 곧은 길을 다시 볼 때 · 보는 중인 `(스레드, 답)`
        self.parting = 0.0                              # 격리로 다시 잇기 앞에, 나르던 것이 끝나기를 언제까지 기다리나
        self.hold = 0.0                                 # 곧은 길이 통한 뒤, 나르던 것이 끝나기를 언제까지 기다리나
        self.plain = self.mute = False                  # 짝이 옛것이라 이번에는 거울 없이 · 부탁 없이 잇는다
        self.shut, self.guard = False, _Guard(self)      # 이번 이음이 격리인가(`quarantine`)
        self.asks_name = errand and not loopback
        self.sure = not self.asks_name                  # 이 관제소의 작업자라고 들었다. 아니면 문을 안 연다(`_ahead`·`called`)
        self.dumb, self.late = False, 0.0               # 그 PC 에 놓인 코드가 제 이름을 못 말한다 · 이름을 못 들은 까닭을 적을 때
        self.asked = -REFUSED_SEC                       # 옛 관제소인가를 마지막으로 물은 때
        self.unheard = 0.0                              # 잇기 앞의 창구가 붙기만 하고 이름을 안 말하기 시작한 때
        self.dim = False                                # 앞의 짝이 미리보기의 소켓을 몰랐다 — 안 치우니 다시 안 넘긴다
        self.aged = False                               # 앞의 짝이 부탁을 몰랐다 — 다시 물어볼 때 콘솔의 소켓은 안 넘긴다

    # 지금을 적기

    def tell(self, state, why=""):
        """`link-<이름>.json` 과 한 줄 기록. 같은 말은 다시 안 적는다(앞의 것이 파일에 못 들어갔으면 적는다) — `since` 가 그 상태가 된 때다."""
        if self.kept and (state, why, self.on) == (self.row.get("state"), self.row.get("why"), self.row.get("on", False)):
            return
        since = self.row["since"] if state == self.row.get("state") else _now()
        self.row = {"name": self.name, "target": self.target, "state": state, "why": why, "since": since, "gen": self.gen,
                    "pid": os.getpid(), "on": self.on, **({"via": self.via} if self.via and state in (LINKED, HELD) else {})}
        print(f"[다리 {self.name}] {state}{' — ' + why if why else ''}", flush=True)
        self.save()

    def save(self):
        """→ 적었나."""
        try:
            _write_json(run_path(f"link-{self.name}.json"),
                        {**self.row, "slim": self.slim.row, **({"mirror": self.mirror.row} if self.mirror else {}),
                         **({"errand": self.asks.row, "far": self.far.row} if self.asks else {}), **({"code": self.code.row} if self.code else {}),
                         **({"gather": self.gather.row} if self.gather else {}),
                         **{k: v for k, v in (("permit", self.permit), ("permit_why", self.permit_why), ("permit_boot", self.permit_boot),
                                              ("permit_up", self.permit_up), ("lent", self.lent), ("hand", self.hand), ("met", self.met), ("back", self.back),
                                              ("holds", self.asks is not None and not self.loopback)) if v}})
            self.kept = True
        except OSError as e:            # 디스크가 찼다고 DB 로 가는 길을 끊지 않는다
            print(f"[다리 {self.name}] 지금을 못 적었다: {e}", file=sys.stderr, flush=True)
            self.kept = False
        return self.kept

    def _awake(self):
        """이어지기 앞에 그 PC 가 답했다. 거절이든 틀린 말이든 켜져 있다는 증거라, 꺼진 것을 봤다는 말(`pcmove` 의 「옮긴다」)이 옛말이 되게 표지를 바꿔 **바로** 적는다."""
        if self.linked or self.on:
            return
        self.met, self.on = os.urandom(4).hex(), True
        self.row = {**self.row, "on": True}
        self.save()

    # 누구의 작업자인가. 짝은 번호만 보고 다리를 받고, 막다른 소켓으로 잇기만 해도 앞 다리의 소켓을 지운다. 그래서 잇기 앞에 창구로 묻고(다른 관제소의
    # 다리가 살아 있으면 거기서 듣는다), 못 들었으면 문을 막은 채 이어 코드를 놓고 듣는다. 이어진 뒤에는 부탁 자식의 첫 줄과 창구를 두드릴 때마다
    # 다시 듣는다 — 창구가 늦거나 안 떠도 우리 작업자는 자식의 첫 줄로 문이 열린다.

    def dark(self):
        """이번 이음에 문을 안 여나."""
        return self.shut or not self.sure

    def _ours(self, whose):
        """`_named` 의 답이 이 관제소의 이름인가. 모르면 거짓이고, 다른 관제소의 것이면 그 말을 남기고 `_End` 다."""
        if not whose or whose.error or whose.here:
            return False
        if whose.owner == owner.mine()[1]:
            return True
        _write_json(_theirs_at(self.name), {"owner": whose.owner, "gen": whose.gen, "target": self.target, "own": owner.mine()[1]})
        raise _End(f"다른 관제소 {whose.owner or '(이름을 안 적었다)'} 의 작업자다", "not-ours", refused=True)

    def called(self, whose):
        """이어진 동안 창구나 부탁 자식이 이름을 말했다."""
        if not self.asks_name:
            return
        self.dumb = self.dumb or whose == ()
        if self._ours(whose) and not self.sure:
            raise _End("이 관제소의 작업자다. 문을 열어 다시 잇는다", "named")

    def _ahead(self):
        """잇기 앞에 묻는다 → 이 관제소의 작업자라고 들었나. 다른 관제소의 것이라 놓은 다리면 사람이 다시 점검하거나 그 PC 의 말이 바뀔 때까지 여기서 쉰다."""
        while got := theirs(self.name, self.target):
            self.on = True
            self.tell(REFUSED, f"이 PC 는 다른 관제소 {got['owner'] or '(이름을 안 적었다)'}(번호 {got['gen']})의 작업자로 적혀 있어 다리를 놓았다. 「PC」 카드의 명령을 치거나 다시 점검하면 다시 잇는다")
            until = time.monotonic() + REFUSED_SEC
            while time.monotonic() < until and theirs(self.name, self.target):
                time.sleep(0.5)
            if not owner.state().here:
                return False
            if theirs(self.name, self.target) and self._ours(self._ask_name()):
                again(self.name)
                return True
        said, since, self.unheard = self._ask_name(), self.unheard, 0.0
        if self._ours(said):
            return True
        if said is MUTE:                                # 거기 창구를 쥔 것이 살아 있다. 「창구가 없다」로 읽고 이으면 남의 다리의 소켓을 지운다
            since = since or time.monotonic()
            if time.monotonic() - since >= NAME_HOLD_SEC:        # 우리 작업자를 영영 안 잇는 일이 없게 문을 막은 채 잇고 듣는다
                return False
            self.unheard = since
            raise _End("그 PC 의 창구가 바쁘거나 늦어 누구의 것인지 말하지 않는다. 다시 묻는다", "unnamed")
        if said is not None:                            # 우리 다리는 끊겨 있으니 남의 다리거나 방금 끊긴 것의 끝자락이다. 이으면 남의 것을 뺏을 수 있다
            raise _End("그 PC 에 살아 있는 다리가 있는데 누구의 것인지 말하지 않는다. 그것이 끝나면 잇는다", "unnamed")
        return False

    def _ask_name(self):
        """창구에 이름만 묻는다 → `_named` 의 답. 창구가 없거나 안 닿으면 None, 붙었는데 이름을 못 들었으면(바쁘다, 늦다, 거절) `MUTE`. 그 PC 에
        이어진 것을 안 건드린다."""
        path, until, p = farside.hub_sock(self.name) + ".n", time.monotonic() + NAME_SEC, None
        try:
            _own_folder(os.path.dirname(path))
            with contextlib.suppress(FileNotFoundError):
                os.unlink(wdhome.own_in_test(path))
            p = subprocess.Popen(self.ssh_argv([], ["-N", "-L", f"{path}:{farside.worker_sock()}"]), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, preexec_fn=_with_parent())
            while not pcagent._own_sock(path):
                if p.poll() is not None or time.monotonic() >= until:
                    return None
                time.sleep(0.02)
            try:
                sock, row = farpipe.dial(path, {"do": "ping"}, until)
            except (TimeoutError, ValueError):          # 붙었는데 말이 없거나 말이 깨졌다. 창구가 없으면 말없이 끊긴다(`Cut`)
                return MUTE
            sock.close()
            said = _named(row)
            return MUTE if said is None else said
        except (OSError, ValueError, subprocess.SubprocessError, farpipe.Cut):
            return None
        finally:
            if p:
                p.kill()
                p.wait()
            with contextlib.suppress(OSError):
                os.unlink(path)

    # 작업 허가

    def _grant(self, row):
        """짝의 물음에 답한다. 거울이 늦거나 콘솔이 꺼져 있어도 답한다 — 허가가 말하는 것은 이 PC 가 관제소이고 다리가 이어졌다는 것뿐이다.

        판 7 이 `permit` 부터 20분을 세어 그 작업자의 세션을 옮긴다. 그래서 작업자가 쥔 허가는 모두 여기 적힌 때보다 앞서야 한다: **적은 뒤에
        보내고, 못 적었으면 안 보낸다**(적기는 다음 물음에 다시 한다. 9분 동안 못 적으면 그 PC 의 세션이 선다). 보낸 뒤에 적으면 그 틈에 죽은
        다리가 관제소가 모르는 허가를 남긴다. 초 아래는 두 시계 모두 올려 적는다. 허가의 때는 짝이 물은 때라 늘 이보다 앞이다. 디스크에 내리기를 기다리지는
        않아, 전원이 나간 관제소의 것은 몇 초 이를 수 있다."""
        if self.parting and self._look_moved():
            return
        if type(row["permit"]) is not int or self.dark() or self._by_hand() or not self.permit and self._strange():
            return
        self._still()
        why = _oneline(row.get("why"))
        if why != self.permit_why:
            print(f"[다리 {self.name}] 작업 허가: {f'짝이 못 적었다({why})' if why else '다시 적는다'}", file=sys.stderr, flush=True)
        self._stamp()
        self.permit_why, self.lent = why, True
        saved = self.save()
        if not self._look_moved() and saved:                # 적은 뒤에 본다
            self._say({"permit": row["permit"]})

    def _look_moved(self, first=False):
        """격리 아닌 이음이 격리 파일을 본다. 있으면 이음을 끊고 격리로 다시 잇는다. **「이어짐」을 적은 뒤, 허가의 때를 적은 뒤, 그리고 맥박마다** 부른다: 옮기는 쪽
        (`pcmove.mark`)은 파일을 적은 뒤에 그 둘을 읽으니, 어느 차례로 겹쳐도 하나는 상대를 본다. 맥박의 것은 상태를 못 적었을 때(디스크가 찼다)의 그물이고, 허가를 안
        묻는 옛 짝과 「사람이 고른다」인 PC 에서도 돈다.

        이어져 있던 PC 면(「지금 옮긴다」) 나르던 부탁과 DB 연결이 끝나기를 `PART_SEC` 까지 기다린다 → 기다리는 중인가. 그동안 허가는 안 준다. 막 이어졌으면(`first`) 나르던 것이
        없어 바로 끊는다."""
        if self.shut or not self._closed():
            self.parting = 0.0
            return False
        now = time.monotonic()
        self.parting = self.parting or now + PART_SEC
        if first or now >= self.parting or not self._carries():
            raise _End("그 PC 의 이슈를 옮겼다. 격리로 다시 잇는다", "held")
        return True

    def _strange(self):
        """처음 허가를 주기 앞 — 이름과 ssh 자리를 둘 다 바꿔 다시 등록한 PC 는 `quarantine.holding` 이 못 알아본다. 거기서 옮긴 세션이 도는 것이 산 목록에 보이면 이 이름의
        격리 파일로 옮겨 적는다(격리로 다시 잇는다). 격리 파일이 있는데 산 목록이 아직 안 왔으면 참이다. 번호로만 견준다(이슈 0): 옮겨 간 새 세션도 이름의 이슈 번호는 같다."""
        if self.loopback or not (names := quarantine.names()) or self._closed():       # 제 파일은 `_grant` 가 본다
            return False
        got = mirror.live(self.name)
        if got.lost or got.rows is None:
            return True
        sids = []
        for name in names:
            with contextlib.suppress(quarantine.Unread):
                sids += [{**s, "issue": 0} for s in (quarantine.read(name) or {}).get("sids", ()) if s["sid"] or s["bg"]]
        on = set(quarantine.still(got.rows, sids))
        if mine := [s for s in sids if s["bg"] in on or s["sid"][:8] in on]:
            quarantine.add(self.name, mine, gen=self.gen, target=self.target)
            raise _End("다른 이름일 때 옮긴 세션이 있다. 격리로 다시 잇는다", "held")
        return False

    def _by_hand(self):
        """설정 `link.move` 가 「사람이 고른다」라 허가를 안 주나. 이은 채 답만 안 하면 그 PC 의 파일이 묵어 세션이 모두 서므로, 먼저 이음을 끊고 걷는다(`_let_loose`).
        「관제소가 조율한다」로 되돌리면 다음 답부터 다시 준다. 격리 중에는 여기 안 온다 — 파일이 비워진 뒤의 이음에서 바뀐다."""
        want = not self.loopback and _hand_of(self.name, self.hand)
        if want and not self.hand and time.monotonic() >= self.loosen:
            raise _End("설정이 「사람이 고른다」라 작업 허가를 걷는다", "loosen")
        self.hand = self.hand and want
        return self.hand

    def _let_loose(self):
        """그 PC 의 허가 파일을 지운다. 어디서 죽어도 다음 이음이 처음부터 다시 한다.

        **준 적이 있다는 기록부터 지운다.** 거꾸로면 파일만 지우고 죽은 뒤, 끊겨도 안 멈추는 세션을 「20분이 지났으니 멈췄다」고 옮긴다. 지운 뒤에 격리를 다시 보는 것은
        옮기는 쪽이 파일을 적고 이 때를 읽기 때문이다(`_grant`)."""
        self.loosen = time.monotonic() + LOOSEN_SEC
        if self._closed():
            return
        self.lent = self.lent or bool(self.permit)      # 못 걷은 채 끊겨도 「준 적이 없다」로 안 읽히게(`pcleave._never_leased`)
        self.permit = self.permit_why = self.permit_boot = ""
        self.permit_up = 0
        if not self.save() or self._closed():
            return
        why = _let_go(self.name, self.target, Link(self.name, self.target, key=self.key, ssh_config=self.ssh_config, ssh=self.ssh))
        if why:
            print(f"[다리 {self.name}] 작업 허가를 못 걷었다: {why}", file=sys.stderr, flush=True)
            return
        self.hand, self.lent = True, False
        self.save()

    def _closed(self):
        return not self.loopback and self.asks is not None and bool(quarantine.holding(self.name, self.target))

    def _stamp(self):
        self.permit, (self.permit_boot, self.permit_up) = _now(1), _clock(1)

    def _granted(self):
        """앞의 다리가 적은 때를 이어받는다. 있는데 못 읽으면 지금이다 — 「준 적이 없다」로 읽으면 아직 도는 세션을 옮긴다."""
        try:
            with open(run_path(f"link-{self.name}.json"), encoding="utf-8") as f:
                got = json.load(f)
                self.permit, self.permit_why = str(got.get("permit") or ""), str(got.get("permit_why") or "")
                self.lent = got.get("lent") is True or bool(self.permit)
                self.met, self.back = str(got.get("met") or ""), str(got.get("back") or "")
                self.hand = got.get("hand") is True and got.get("target") == self.target          # 다른 ssh 자리면 거기 옛 허가가 있을 수 있다
                if type(got.get("permit_up")) is int:
                    self.permit_boot, self.permit_up = str(got.get("permit_boot") or ""), got["permit_up"]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError):
            self._stamp()
            self.lent, self.met, self.back = True, os.urandom(4).hex(), ""      # 그사이 답했는지 모른다 — 꺼졌다는 말은 옛말로 친다

    def _still(self):
        """이 번호의 관제소가 아직 이 PC 인가. 아니면 `_End`."""
        o = owner.state()
        if not o.here or o.gen != self.gen:
            raise _End("이 PC 의 owner.json 이 바뀌었다")

    # ssh 하나

    def argv(self, nonce, bare=False):
        """ssh 의 argv. `bare` 면 소켓을 안 넘긴다 — 짝이 `run/` 을 만들고 거절의 까닭을 말하게 하려는 것이다. 격리면 두 소켓이 막다른 자리로 간다:
        짝은 소켓이 둘 다 와야 잇는다. 누구의 작업자인지 듣기 앞에도 그렇다. `errand=` 는 그대로다 — 빼면 짝이 허가 파일을 지워 멈춰 있던 세션이 모두 풀린다."""
        words = ["link", str(self.gen), nonce]
        if self.loopback:
            here = os.path.dirname(os.path.abspath(__file__))
            words = ["env", f"WATCHDOG_HOME={wdhome.root()}", sys.executable, os.path.join(here, "pcagent.py"), *words, LOOP]
        if self.mirror and not self.plain:
            words.append(f"feed={self.name}")
        if self.asks and not self.mute:
            words.append(f"errand={self.name}")
        a, self.console = [], ""
        if not bare:
            a += ["-R", f"{run_path(f'db.{nonce}.sock')}:{run_path(NOWHERE if self.dark() else 'door.sock')}"]      # 홈 자리는 모든 PC 가 같다(설계서 3.3절)
            if self.asks and not self.mute and not self.loopback and not self.aged:     # 옛 짝은 이 소켓을 안 치워 물어볼 때마다 파일이 하나씩 남는다
                facts = self.code.facts()
                self.console = run_path(NOWHERE) if self.dark() else _console_at(facts)
                if not self.dim:                        # 앞문의 8100. 콘솔의 것보다 먼저 — 짝은 콘솔의 것이 섰을 때 이것이 없으면 안 온다고 읽는다
                    a += ["-R", f"{run_path(f'preview.{nonce}.sock')}:{run_path(NOWHERE) if self.dark() else _preview_at(facts)}"]
                a += ["-R", f"{run_path(f'console.{nonce}.sock')}:{self.console}"]
        return self.ssh_argv(words, a)

    def ssh_argv(self, words, more=(), straight=False):
        """지금 길의 argv. `straight` 면 거치는 중이어도 곧은 길이다. 거치는 ssh 는 `-J` 대신 우리가 적는다 — `-J` 는 `-i` 와 `SSH_OPTS` 를 그
        ssh 에 안 넘겨 사람의 열쇠를 찾는다. 강제 명령은 세션에만 걸려 `-W` 에서는 안 돈다."""
        base = [self.ssh, *SSH_OPTS, *(["-F", self.ssh_config] if self.ssh_config else []),
                *(["-i", self.key, "-o", "IdentitiesOnly=yes"] if self.key else [])]
        hop = [] if straight or not self.hop else [
            "-o", f"ProxyCommand={shlex.join(x.replace('%', '%%') for x in base)} -W '[%h]:%p' -- {shlex.quote(self.hop)}"]
        return [*base, *hop, *more, "--", self.target, *([shlex.join(words)] if words else [])]

    def push(self, name, data):
        """덩어리 하나를 보낼 줄에 세운다. 답은 `took` 이 받는다. 짝이 그 이름을 모르면 거절한다(`pcagent.LINK_BLOBS`)."""
        head = {"blob": name, "len": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        self.out.put(pcagent.OUT_FILE, json.dumps(head).encode("ascii") + b"\n" + data)

    def took(self, name, ok, why):
        if name == "slim":
            self.slim.took(ok, why)
        elif not ok:
            print(f"[다리 {self.name}] 덩어리 {name} 을 안 받았다: {why}", file=sys.stderr, flush=True)

    def _say(self, row, level=pcagent.OUT_NOW):
        self.out.put(level, json.dumps(row).encode("ascii") + b"\n")

    def answer(self, row):
        """거울의 말. 모두 같은 줄에 세운다 — 짝은 `up` 의 되말 뒤에 온 답을 새 feeder 의 것으로 안다."""
        self._say(row, pcagent.OUT_LIVE)

    def once(self, bare=False):
        """ssh 하나를 띄워 끝날 때까지 산다. 늘 `_End` 로 끝난다."""
        self.linked, self.on, self.out = False, False, pcagent._Out(-1)
        self.slim.fresh()
        if self.copies:
            self.copies.fresh()
        if self.mirror:
            self.mirror.fresh()
        try:
            self.proc = p = subprocess.Popen(self.argv(os.urandom(4).hex(), bare), stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e:
            raise _End(f"ssh 를 못 띄웠다: {e}") from None
        self.out = pcagent._Out(p.stdin.fileno())
        quiet = False
        try:
            with selectors.DefaultSelector() as self.sel:
                sel = self.sel
                sel.register(p.stdout, selectors.EVENT_READ)
                sel.register(p.stderr, selectors.EVENT_READ)
                try:
                    self._talk(p, sel)
                except TimeoutError as e:
                    quiet = True
                    raise _End(str(e)) from None
                finally:
                    if self.asks:                       # ssh 를 끝내기(몇 초)를 부르는 쪽이 기다리지 않게 먼저
                        self.asks.cut()
                        self.far.cut()
                    if self.code:
                        self.code.cut()
        finally:
            self._hang_up(0 if quiet else GRACE_SEC)

    def _talk(self, p, sel):
        heard, sent, count, shut = time.monotonic(), 0.0, 0, False
        frames, err, writing, stale = pcagent._Frames(loose=True), b"", False, float("inf")
        while True:
            now = time.monotonic()
            if now - heard >= QUIET_SEC:
                raise TimeoutError(f"{QUIET_SEC:g}초 동안 답이 없다")
            if now - sent >= PULSE_SEC:
                self._still()
                if self.linked:
                    self._look_moved()
                sent, count = now, count + 1
                self._say({"pulse": count})
            if self.linked:
                if self.sure:
                    self.slim.turn(now)
                elif now >= self.late:
                    how = (self.code.row["why"] if self.code else "") or self.far.row["why"] or self.asks.dead or "그 PC 의 창구가 아직 말하지 않았다"
                    self.tell(HELD if self.shut else DIALING, f"누구의 작업자인지 아직 못 들어 문을 안 연다: {how}")
                if self.copies and self.sure:
                    self.copies.turn(now)
                stale = self.mirror.turn(now) if self.mirror and not self.plain else float("inf")
                stale = min(stale, self.asks.turn(now)) if self.asks else stale
                stale = min(stale, self.code.turn(now)) if self.code else stale
                stale = min(stale, self.far.turn(now)) if self.far else stale
                stale = min(stale, self.gather.turn(now, self.far.row["up"])) if self.gather and self.sure else stale
                stale = min(stale, self._straight(now)) if self.via else stale
                stale = min(stale, self.guard.turn(now)) if self.shut and self.sure else stale
                stale = min(stale, now + 1) if self.parting and self._look_moved() else stale
            if bool(self.out.size and not shut) != writing:
                writing = not writing
                (sel.register(p.stdin, selectors.EVENT_WRITE) if writing else sel.unregister(p.stdin))
            for key, mask in sel.select(max(0.0, min(sent + PULSE_SEC, heard + QUIET_SEC, stale, now + (1 if self.slim.thread else PULSE_SEC)) - now)):
                if key.data is not None:
                    self.far.ready() if key.data is self.far else self.asks.ready(key.data, mask)
                    continue
                if key.fileobj is p.stdin:
                    try:
                        self.out.flush()
                    except OSError:                     # 짝이 먼저 닫았다 — 까닭은 표준 출력과 오류에 온다. 안 나간 것은 줄에 둔다
                        shut = True
                    continue
                data = os.read(key.fileobj.fileno(), 1 << 16)
                if key.fileobj is p.stderr:
                    if not data:
                        sel.unregister(p.stderr)
                    err = (err + data)[-ERR_KEEP:]
                    continue
                if not data:
                    raise self._gone(p, err)
                heard = time.monotonic()
                self._awake()                           # 표준 출력은 그 PC 의 것뿐이다
                try:
                    for row, tail in frames.feed(data):
                        self._heard(row, tail)
                        frames.loose = not self.linked  # 이어진 뒤에 말이 어긋나면 어디까지가 말인지 모른다
                except pcagent.Refusal as e:
                    raise _End(f"짝의 말이 틀렸다({e.reason})") from None
                if self.mirror:
                    self.mirror.flush()

    def _heard(self, row, data):
        if "feed" in row:
            if self.mirror and self.linked:
                self.mirror.heard(row, data)
            return
        if "errand" in row:
            if self.asks and self.linked:
                self.asks.heard(row, data)
            return
        if "permit" in row:
            if self.asks and self.linked:
                self._grant(row)
            return
        why = f"{row.get('reason') or row.get('code') or row.get('end') or '까닭 없음'}"
        if "blob" in row:
            self.took(row["blob"], row.get("ok") is True, why)
        elif row.get("ok") is False:
            code = str(row.get("code") or "")
            raise _End(why, code, refused=code not in ("no-socket", "error"))
        elif "end" in row:
            code = str(row["end"])
            raise _End(why, code, refused=code in ("stale-gen", "is-owner", "no-owner", "not-owner", "bad-owner"))
        elif row.get("ok") is True and row.get("link") == 1:
            self.linked, self.on, self.dumb = True, not self.sure, False
            self.late = time.monotonic() + NAME_LATE_SEC
            self.aged = self.mute
            self.dim = not (isinstance(row.get("version"), int) and row["version"] >= PREVIEW_AGENT)
            if self.mute:                               # 이 짝의 세션은 허가를 안 본다 — 앞의 때부터 세면 도는 세션을 옮긴다
                self.permit = self.permit_why = self.permit_boot = ""
                self.permit_up = 0
            self.look, self.knock = time.monotonic() + VIA_LOOK_SEC, None
            self.guard.fresh()
            self.parting = 0.0
            self.met = os.urandom(4).hex()
            if self.shut:
                self.tell(HELD, "옮긴 세션을 멈추는 중이다")
            elif not self.sure:
                self.tell(DIALING, "누구의 작업자인지 묻는 중이다")
                self._look_moved(first=True)
            else:
                self.back = self.met
                self.tell(LINKED, f"{self.via} 경유로 이었다" if self.via else "")
                self._look_moved(first=True)
            if self.plain:
                self.mirror.tell(f"짝의 pcagent 가 판 {row.get('version')} 이라 거울을 모른다 — 새것으로 바꿔야 한다")
            if self.code:
                self.code.open(row)
            if self.asks:
                self.asks.open(f"짝의 pcagent 가 판 {row.get('version')} 이라 부탁을 모른다 — 새것으로 바꿔야 한다" if self.mute else "")
                self.far.open("그 PC 의 짝이 부탁을 모르는 옛것이라 창구가 없다" if self.mute else "")

    def _gone(self, p, err):
        """표준 출력이 닫혔다 → 까닭을 담은 `_End`."""
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(1)
        os.set_blocking(p.stderr.fileno(), False)
        with contextlib.suppress(OSError):              # 표준 오류가 나중에 온다 — 남은 것을 마저 읽는다
            err += os.read(p.stderr.fileno(), 1 << 16)
        text = [x for x in err.decode("utf-8", "replace").splitlines() if x.strip()]
        code = ("bind" if any("forwarding failed" in x and "stdio forwarding" not in x for x in text) else
                "auth" if any("Permission denied (" in x or "Host key verification failed" in x for x in text) else "")
        # ssh 의 제 실패는 255 다. 다른 번호는 거기서 돈 명령의 것이다. 열쇠가 안 맞는 기계는 그 주소를 받은 다른 PC 일 수 있고, 로그인 거절은 중간 기계의 것일 수 있는데
        # (`via` 든 사람의 ProxyJump 든) 그때는 우리 ssh 가 `UNKNOWN port 65535` 를 함께 찍는다
        if 0 <= (255 if p.poll() is None else p.poll()) < 255 or code == "bind" or not any("UNKNOWN port 65535" in x for x in text) and any("Permission denied (" in x or "Too many authentication failures" in x for x in text):
            self._awake()
        if self.via and any("administratively prohibited" in x for x in text):
            return _End("그 PC 의 sshd 가 넘기기를 거절했다 — ~/.ssh/authorized_keys 의 관제소 열쇠 줄에 port-forwarding 이 없거나 permitopen 이 있다")
        said = next((x for x in text if self.via and "open failed" in x), text[-1] if text else "")     # 거치는 ssh 의 까닭 뒤에 우리 ssh 의 「끊겼다」가 온다
        return _End(f"ssh 가 끝났다({said.strip()[:300] if text else f'종료 코드 {p.poll()}'})", code)

    def _hang_up(self, grace):
        """ssh 를 끝낸다. 표준 입력을 먼저 닫아 짝이 링크를 걷을 틈을 준다."""
        p, self.proc = self.proc, None
        if p is None:
            return
        try:
            with contextlib.suppress(OSError):
                p.stdin.close()
            for end, wait in ((None, grace if self.linked else 0), (p.terminate, 2), (p.kill, None)):
                if end:
                    end()
                try:
                    p.wait(wait)
                    break
                except subprocess.TimeoutExpired:
                    pass
        except _Stop:                                   # 신호는 한 번만 올라온다(`run` 이 뒤엣것을 막는다)
            p.kill()
            p.wait()
            raise
        finally:
            p.stdout.close()
            p.stderr.close()

    # 이어 두기

    def _alone(self):
        """같은 이름의 다리는 하나다. 둘이면 서로 링크를 뺏는다. 잠금은 프로세스가 끝날 때 풀린다. 기다린 사이에 `drop` 이 지운 파일이면 새로 연다 —
        지워진 것을 쥐고 있으면 `links()` 가 이 다리를 죽은 것으로 읽는다."""
        path = wdhome.own_in_test(run_path(f"link-{self.name}.lock"))
        while True:
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print(f"[다리 {self.name}] 같은 이름의 다리가 아직 돌거나 거두는 중이다 — 끝나기를 기다린다", file=sys.stderr, flush=True)
                fcntl.flock(fd, fcntl.LOCK_EX)
            if _in_place(fd, path):
                return fd
            os.close(fd)

    def run(self):
        """→ 종료 코드."""
        owner.require("다리")
        _make_run()

        def stop(sig, _frame):
            for s in (signal.SIGTERM, signal.SIGINT):
                signal.signal(s, signal.SIG_IGN)
            raise _Stop(sig)
        lock = None
        try:
            for s in (signal.SIGTERM, signal.SIGINT):
                signal.signal(s, stop)
            lock = self._alone()
            if self.asks:
                self._granted()
            return self._keep()
        except _Stop:
            self._hang_up(GRACE_SEC)
            if self.far:                                # 신호가 `once` 의 끝맺음 가운데 왔으면 남아 있다
                self.far.cut()
            if lock is not None:                        # 기다리던 다리가 산 다리의 지금을 덮어쓰지 않게
                self.tell(OFF, "끝내라는 신호를 받았다")
            return 0
        finally:
            if lock is not None:
                os.close(lock)

    def _keep(self):
        """이어 두고, 끊기면 다시 잇는다. 길은 곧은 것부터다. `VIA_SEC` 넘게 그 길이 안 통하면 바퀴마다 곧은 길을 보고, 이어져 있는 작업자를 쉬지
        않고 하나씩 거쳐 본다. 짝이 답한 것(거절과 「소켓이 없다」)은 길이 통한 것이라 길을 안 바꾼다."""
        gap, bare = RETRY_MIN_SEC, False
        known, left, tried, no = time.monotonic(), [], {}, ""       # 곧은 길이 통한 마지막 때 · 이번 바퀴에 거칠 것 · 거쳐서 안 된 까닭들 · 곧은 길이 안 되는 까닭
        while True:
            o = owner.state()
            if not o.here:
                self.tell(OFF, owner.why_not(o))
                return owner.EXIT_NOT_OWNER
            self.gen = o.gen
            if not self.row:
                self.tell(DIALING)
            self.shut = self._closed()
            if self.shut:                               # 격리는 언제나 `errand=` 와 함께 잇는다. 그새 새 짝이 됐으면 빼는 것이 허가 파일을 지운다
                self.plain = self.mute = False
            try:
                self.sure = self.sure or self._ahead()
                if not owner.state().here:              # 기다리는 사이에 관제소가 옮겨 갔다
                    continue
                self.once(bare)
            except _End as e:
                end = e
            # 스스로 끊고 곧바로 다시 잇는 것은 방금 들은 이름을 그대로 쓴다
            self.sure = not self.asks_name or end.code == "named" or self.sure and end.code in ("straight", "held", "cleared", "loosen")
            if end.code == "not-ours":
                continue
            if end.code in ("straight", "held", "cleared", "loosen", "named"):
                if end.code == "straight":
                    self._route()
                self.tell(DIALING, str(end))
                if end.code == "loosen":
                    self._let_loose()
                continue
            if bare and end.code == "no-socket":        # 짝이 `run/` 을 갖췄다 — 이제 소켓을 넘겨 본다
                bare = False
                continue
            if end.code == "bad-request" and self.asks and not self.mute and not self.shut:       # 모르는 낱말이 있는 옛 짝 — 새 낱말부터 하나씩 뺀다
                self.mute = True
                continue
            if end.code == "bad-request" and self.mirror and not self.plain and not self.shut:    # `feed=` 도 모른다 — DB 로 가는 길은 잇는다
                self.plain = True
                continue
            if self.linked or end.refused:              # 그사이 짝이 새것이 됐을 수 있다
                self.plain = self.mute = False
            if end.code in ("stale-gen", "is-owner", "unnamed") and not self.loopback and (end.code == "stale-gen" or time.monotonic() >= self.asked + REFUSED_SEC):
                import ownerask             # 함수 안 — 이 모듈을 거꾸로 싣는다
                self.asked = time.monotonic()
                self.tell(DIALING if end.code == "unnamed" else REFUSED, str(end))
                ownerask.heard(self.name, self.target)
            if not owner.state().here:                  # 짝이 먼저 알고 「거절」로 끝냈다 — 드물게 두드리는 쉼 없이 놓는다
                continue
            bare = end.code == "bind"
            if self.aged and end.code == "no-socket":   # 그사이 새 짝이 됐다 — 콘솔의 소켓을 기다린다
                self.aged = False
            way, why = self.via, str(end)
            if self.linked or end.code and not (way and end.code == "auth"):        # 이 길은 통한다
                left, tried = [], {}
                if not way:
                    known = time.monotonic()
                elif self.linked:
                    self._route()
            else:
                if way:
                    tried[way] = why
                else:
                    no, left = why, self._hops() if time.monotonic() - known >= VIA_SEC else []
                    tried = {pc: tried[pc] for pc, _at in left if pc in tried}
                why = no + "".join(f". {pc} 경유도 안 된다: {tried[pc]}" for pc in sorted(tried))
                self._route(*(left.pop(0) if left else ()))
            self.tell(REFUSED if end.refused else CUT, why)
            if self.via and self.via != way:            # 거칠 곳이 남았다
                continue
            if self.linked:
                gap = RETRY_MIN_SEC
            time.sleep(REFUSED_SEC if end.refused else gap)
            gap = min(gap * 2, RETRY_MAX_SEC)

    # 다른 작업자를 거치기

    def _route(self, via="", hop=""):
        self.via, self.hop = via, hop

    def _hops(self):
        """지금 곧은 길로 이어져 있는 다른 작업자들 `[(이름, ssh 자리)]`."""
        return [(r["name"], r["target"]) for r in links()
                if r["name"] not in (self.name, LOOP) and r["alive"] and r["state"] == LINKED and not r.get("via") and r.get("target")]

    def _straight(self, now):
        """거쳐서 이어진 동안 곧은 길을 본다 → 다음에 볼 때. 통하고 나르던 것이 없으면 `_End`. 그 PC 의 프로그램이 문으로
        이어 둔 DB 연결도 나르던 것이다: 끊으면 도는 트랜잭션을 잃는다."""
        if not self.knock:
            if now < self.look:
                return self.look
            got = []
            self.knock = threading.Thread(target=lambda: got.append(self._reaches()), daemon=True), got
            self.knock[0].start()
            self.hold = 0.0
        if self.knock[0].is_alive():
            return now + 0.5
        if self.knock[1] != [True]:
            self.look, self.knock = now + VIA_LOOK_SEC, None
            return self.look
        if self._carries():
            self.hold = self.hold or now + VIA_WAIT_SEC
            if now < self.hold:
                return now + 1
            self.look, self.knock = now + VIA_LOOK_SEC, None
            return self.look
        raise _End("곧은 길이 돌아와 바꿔 탄다", "straight")

    def _carries(self):
        """이 다리로 나르는 것이 있나 — 가는 중인 부탁, 코드, 받는 커밋, 그 PC 의 프로그램이 문에 이어 둔 연결. 못 센 것은 있는 것으로 친다."""
        return bool(self.asks and self.asks.asks or self.code and self.code.p or self.gather and any(g.get("busy") for g in self.gather.row.values())) or self._guests() != 0

    def _guests(self):
        """그 PC 의 프로그램이 이 다리로 문에 이어 둔 연결 수. ssh 가 문에 건 소켓을 센다(그 밖의 유닉스 소켓은 이은 뒤의 ssh 에 없다). 못 세면 None 이다."""
        if self.proc is None:
            return 0
        at, mine = f"/proc/{self.proc.pid}/fd", set()
        try:
            for fd in os.listdir(at):
                with contextlib.suppress(FileNotFoundError):
                    mine.add(os.readlink(os.path.join(at, fd)))
            return sum(not path and f"socket:[{ino}]" in mine for ino, path in _joined())
        except OSError:
            return None

    def _reaches(self):
        """곧은 길로 그 PC 의 `pcagent` 가 답하나."""
        try:
            return subprocess.run(self.ssh_argv(["stat"], straight=True), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=VIA_STAT_SEC, preexec_fn=_with_parent()).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False


class _Guard:
    """격리로 이은 동안 `quarantine.clear` 를 스레드에서 민다. 끝나면 이음을 끊어 보통으로 다시 잇게 한다. 못 끝내면 까닭을 상태에 적고 되풀이한다."""

    def __init__(self, link):
        self.link, self.job, self.due = link, None, 0.0

    def fresh(self):
        self.job, self.due = None, 0.0

    def turn(self, now):
        """→ 다음에 볼 때. 부탁의 길이 열리기 앞에는 안 민다."""
        if self.job:
            if self.job[0].is_alive():
                return now + 0.5
            (why,), self.job, self.due = self.job[1] or ["격리를 밀다 졌다"], None, now + HOLD_GAP_SEC
            if not why:
                raise _End("옮긴 세션이 모두 멈췄다", "cleared")
            self.link.tell(HELD, _oneline(why))
        if now < self.due:
            return self.due
        if not self.link.asks.up:
            if self.link.asks.no and not (self.link.code and self.link.code.busy()):
                self.link.tell(HELD, f"옮긴 세션을 멈출 길이 아직 없다: {_oneline(self.link.asks.no, 200)}")
            return now + 0.5
        got = []
        self.job = threading.Thread(target=lambda: got.append(self._push()), daemon=True), got
        self.job[0].start()
        return now + 0.5

    def _push(self):
        try:
            return quarantine.clear(self.link.name, self.link.target, self._stop)
        except Exception as e:  # noqa: BLE001 — 모르는 것은 「멈췄다」가 아니다
            return f"{type(e).__name__}: {e}"

    def _stop(self, bg):
        import errand               # 함수 안 — 격리 때만 쓴다
        try:
            got = errand.call(self.link.name, "stop", {"bg_id": bg})
        except (errand.Refused, errand.Unsure) as e:
            return _oneline(e, 120)
        return "" if got.get("stopped") else _oneline(got.get("out"), 120)


def _in_place(fd, path):
    """연 파일이 아직 그 자리의 것인가."""
    try:
        return os.path.samestat(os.fstat(fd), os.stat(path))
    except FileNotFoundError:
        return False


# ── 유닛 ──────────────────────────────────────────────────────────────────

def _tail():
    """기본 뿌리면 빈 글, 다른 벌이면 뿌리에서 끌어낸 꼬리."""
    return "" if wdhome.is_default() else "-" + hashlib.sha256(os.path.realpath(wdhome.root()).encode()).hexdigest()[:8]


def link_unit(name):
    """그 PC 로 가는 다리의 유닛 이름."""
    return f"watchdog-link-{name}{_tail()}"


def units():
    """`(문의 유닛 이름, loopback 다리의 유닛 이름, 띄워 둔 작업자 다리의 유닛 이름 …)`. 거꾸로 멈추면 다리가 문보다 먼저다(`bin/uninstall`)."""
    return f"watchdog-dbdoor{_tail()}", link_unit(LOOP), *map(link_unit, sorted(_linked()))


def loopback():
    return sitecfg.get("pc.loopback") is True


def loopback_mirror():
    return loopback() and sitecfg.get("pc.loopback_mirror") is True


def loopback_errand():
    return loopback() and sitecfg.get("pc.loopback_errand") is True


def _knows(code, word):
    """그 자리의 다리가 그 인자를 아나 — 옛 배포 사본의 다리는 모르는 인자에 끝나고, 그러면 DB 로 가는 길까지 끊긴다."""
    try:
        with open(os.path.join(code, "pclink.py"), encoding="utf-8") as f:
            return f'"{word}"' in f.read()
    except OSError:
        return False


def _feeding(code):
    return loopback_mirror() and _knows(code, "--feed")


def _erranding(code):
    return loopback_errand() and _knows(code, "--errand")


def _code_dir():
    """유닛이 돌 코드의 자리 — 배포 사본이다. 배포 사본이 없는 설치면 이 파일의 자리다. 배포 사본에 아직 다리가 없으면 `""`:
    워크트리에서 띄우면 그 워크트리가 지워질 때 함께 죽는다."""
    import config
    d = os.path.normpath(os.path.expanduser(config.DEPLOY_DIR)) if config.DEPLOY_DIR else ""
    if not d:
        return os.path.dirname(os.path.abspath(__file__))
    return d if all(os.path.isfile(os.path.join(d, f)) for f in ("pclink.py", "dbdoor.py", "pcagent.py")) else ""


def _call(argv, timeout=10):
    """→ `(rc, 표준출력, 한 줄 까닭)`. 시한이 짧은 까닭: 콘솔이 첫 화면을 내야 하는 시간(`servepy.BOOT_LIMIT_S`) 안에 여러 번 부른다."""
    env = dict(os.environ, LC_ALL="C")                  # 아래에서 까닭의 글을 읽는다
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    try:
        p = subprocess.run(wdhome.own_units_in_test(argv), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        return 255, "", f"{type(e).__name__}: {e}"
    return p.returncode, p.stdout, " ".join((p.stderr or p.stdout).split())[:300]


def unit_states():
    """`{유닛: systemd 의 한 낱말}`. 못 물으면 빈 사전."""
    names = units()
    _rc, out, _why = _call(["systemctl", "--user", "is-active", *names])
    got = out.split()
    return dict(zip(names, got)) if len(got) == len(names) else {}


def _start(name, code, pc="", target=""):
    """`pc` 는 작업자의 이름이다. 없으면 문이나 loopback 의 다리다."""
    import config
    door = name == units()[0]
    script = (["pclink.py", "run", "--name", pc, "--target", target, "--key", config.PC_SSH_KEY, "--feed", "--errand"] if pc else
              ["dbdoor.py", "serve"] if door else
              ["pclink.py", "run", "--name", LOOP, "--target", "localhost", "--loopback", *(["--feed"] if _feeding(code) else []),
               *(["--errand"] if _erranding(code) else [])])
    # 되살려도 못 도는 끝. 배포 사본이 없으면 코드의 자리가 워크트리일 수 있고, 그것이 지워지면 systemd 가 200(CHDIR)으로 끝없이 되살린다
    no_more = [owner.EXIT_NOT_OWNER, dbdoor.EXIT_GONE, *([] if config.DEPLOY_DIR else [EXIT_CHDIR])]
    argv = ["systemd-run", "--user", "--quiet", "--collect", f"--unit={name}",
            f"--description=관제소 {'DB 문' if door else f'다리({pc})' if pc else '다리(자기에게)'}", f"--working-directory={code}",
            # 다리만 신호를 받아야 짝이 링크를 걷을 틈이 있다. 되살리기에 상한을 두지 않는다 — 문이 없으면 배치와 머지가 모두 선다.
            "--property=Restart=always", "--property=RestartSec=2", "--property=StartLimitIntervalSec=0",
            f"--property=RestartPreventExitStatus={' '.join(map(str, no_more))}", "--property=KillMode=mixed",
            "--property=TimeoutStopSec=10", "--setenv=PYTHONUNBUFFERED=1", f"--setenv={dbdoor.UNIT_MARK}=1"]
    argv += [f"--setenv={k}={os.environ[k]}" for k in UNIT_ENV if os.environ.get(k) is not None]
    # 콘솔이 다른 파이썬으로 갈아타 있어도 `sys.executable` 은 배치와 5분 점검의 파이썬이다(`servepy.adopt`). 판이 다르면 문의 표
    # 지문이 어긋나 여는 프로그램마다 준비를 다시 한다.
    argv += ["--", sys.executable, os.path.join(code, script[0]), *script[1:]]
    for _ in range(5):
        rc, _out, why = _call(argv)
        if rc == 0 or "already" not in why:
            break
        if unit_states().get(name) in _UP:              # 그사이 다른 프로그램이 띄웠다
            return ""
        time.sleep(0.3)                                 # 방금 멈춘 유닛은 systemd 가 걷을 때까지 이름을 쥔다
    return "" if rc == 0 else f"유닛 {name} 을 못 띄웠다: {why or f'종료 코드 {rc}'}"


def _stop(name):
    """멈춘다. 5 는 그런 유닛이 없다는 답이다."""
    rc, _out, why = _call(["systemctl", "--user", "stop", name], 15)
    return "" if rc in (0, 5) else f"유닛 {name} 을 못 멈췄다: {why or f'종료 코드 {rc}'}"


def _joined():
    """이 PC 의 이어진 유닉스 소켓들 `[(inode, 자리)]`. 받은 쪽은 듣던 자리를 물려받고 건 쪽은 자리가 빈 글이다. 듣는 것은 안 든다."""
    with open("/proc/net/unix", encoding="utf-8", errors="replace") as f:
        rows = [ln.split(None, 7) for ln in f]
    return [(r[6], r[7].rstrip("\n") if len(r) == 8 else "") for r in rows if len(r) > 6 and r[5] == "03"]


def _guests():
    """지금 문에 붙어 있는 연결 수. 못 세면 0 — 걷기를 영영 미루지 않는다."""
    where = run_path(DOOR_SOCK)
    with contextlib.suppress(OSError):
        inos = {ino for ino, at in _joined() if at == where}
        return len(inos - _elsewhere(where, inos)) if inos else 0
    return 0


def _elsewhere(path, inos):
    """소켓들(`inos`) 가운데 이 PC 의 `path` 가 아닌 것. 소켓 표의 자리는 글자라, 마운트만 다른 가상 PC 시험이나 컨테이너의 문이 우리 것처럼 섞인다. 쥔 프로세스가
    보는 `path` 가 우리 파일인지로 가린다. 못 가린 것은 우리 것으로 친다."""
    import dbguard
    out, names = set(), {f"socket:[{ino}]": ino for ino in inos}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        held = {names[x] for x in names.keys() & dbguard._fd_links(pid)}
        if held and not dbguard._sees_ours(pid, path):
            out |= held
    return out


def _loop_guests():
    """지금 loopback 의 다리에 붙어 있는 연결 수. 이 PC 의 프로그램은 문이 아니라 그 다리의 `db.<이음>.sock` 에 붙는다. 문의 수에는 작업자의 연결이
    섞여 있다. `db.sock` 이 가리키는 이름 하나만 센다 — 이름은 이을 때마다 새것이라 가상 PC 시험의 것과 안 겹친다. 못 세면 0 이다(`_guests` 와 같다)."""
    with contextlib.suppress(OSError):
        where = run_path(os.readlink(run_path("db.sock")))
        return sum(at == where for _ino, at in _joined())
    return 0


def _drain(count):
    """붙어 있는 연결이 빠지기를 `DRAIN_SEC` 까지 기다린다 → 남은 수. 표지를 보고 막 붙으려던 것이 있어 0 은 이어서 두 번 봐야 0 이다."""
    end, clear = time.monotonic() + DRAIN_SEC, False
    while True:
        n = count()
        if not n and clear or n and time.monotonic() >= end:
            return n
        clear = not n
        time.sleep(0.1)


def _turn_off():
    """우리 유닛을 모두 멈추고 표지를 지운다. 다리를 먼저 멈춘다 — 짝이 링크를 걷고 나서 문이 닫힌다.

    새 접속을 파일로 돌린 뒤 붙어 있는 연결이 빠지기를 잠깐 기다리고, 안 빠지면 다음 점검에 미룬다. 배포는 머지 워커가 하니
    그대로 걷으면 그 워커와 게이트를 돌던 다른 저장소의 워커가 쥔 연결을 잃는다. 작업자의 다리는 기다림 앞에 멈춘다 — 그 PC 의 프로그램이
    쥔 연결은 다리의 것이라 다리가 있는 동안 안 빠진다."""
    door, link = units()[:2]
    with contextlib.suppress(FileNotFoundError):
        os.unlink(wdhome.own_in_test(run_path(dbdoor.ON_MARK)))
    if bad := _stop_links(set(_linked())):
        return bad
    if n := _drain(_guests):
        return f"문에 붙은 연결이 {n}개 남아 다음 점검 때 걷는다 — 새 접속은 이미 파일로 간다"
    bad = [w for w in (_stop(link), _stop(door)) if w]
    if bad:
        return "; ".join(bad)
    if why := _drop_mirror() or _drop_permit():
        return why
    with contextlib.suppress(FileNotFoundError):
        os.unlink(wdhome.own_in_test(run_path(MARK)))
    return ""


def down(wait=30):
    """이 관제소가 띄운 문과 다리를 모두 걷는다(loopback 까지) → 못 한 까닭. 관제소를 다른 PC 로 넘기기 앞에 부르고(`seat`), 주인을 내려놓은 뒤에는 걷을 길이 없다.
    사이트 설정과 놓을 다리의 목록은 그대로라, 넘기기를 그만두면 `ensure` 가 도로 놓는다. 붙은 연결이 빠지기를 `wait` 초까지 기다린다 — 다음 점검이 없어
    미룰 데가 없다."""
    if wdhome.in_pytest() and wdhome.is_default():
        return ""
    end = time.monotonic() + wait
    while True:
        with _units_lock(True):
            up = [u for u, s in unit_states().items() if s in _UP]
            if not up and not os.path.exists(run_path(MARK)) and not os.path.exists(run_path(dbdoor.ON_MARK)):
                return ""
            why = _turn_off()
            left = [] if why else [u for u, s in unit_states().items() if s in _UP]
        if not why and not left:
            return ""
        if time.monotonic() >= end:
            return why or f"멈췄는데 아직 돈다 — {', '.join(left)}"
        time.sleep(0.3)


def _stop_links(names):
    """작업자의 다리들을 멈추고 표지에서 뺀다 → 못 멈춘 까닭."""
    bad = []
    for name in sorted(names):
        if why := _stop(link_unit(name)):
            bad.append(why)
        else:
            _write_json(run_path(MARK), {**_marked(), "links": {k: v for k, v in _linked().items() if k != name}})
    return "; ".join(bad)


def _drop_permit():
    """loopback 의 작업 허가를 지운다. 이 PC 가 그사이 작업자가 됐으면 재기만 하던 것(`watch`)만 지운다 — 진짜 허가를 지우면 끊긴 세션이 이어
    간다. 부탁만 껐을 때는 다시 뜬 짝이 지운다."""
    path = wdhome.own_in_test(run_path(owner.PERMIT))
    try:
        if not owner.state().here:
            with open(path, encoding="utf-8", errors="replace") as f:
                if f.read().split()[2:] != ["watch"]:
                    return ""
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError as e:
        return f"작업 허가를 못 지웠다: {e}"
    return ""


def _turn_on(loop, want, again=False, refeed=False):
    """문, loopback 의 다리(`loop`), 작업자의 다리(`want`, `{이름: ssh 자리}`)가 떠 있게 하고 남는 다리를 멈춘다. `again` 이면 떠 있어도 새로
    띄운다 — `systemctl restart` 는 옛 명령줄을 되풀이해 새 배포의 인자를 모른다. loopback 의 거울이나 부탁을 켜거나 껐으면, 작업자의 ssh 자리가
    바뀌었으면, 그리고 `refeed` 인데 그 코드가 바뀌었으면 그 다리만 다시 띄운다. 작업자의 다리 때문에 문이나 loopback 의 다리를 다시 띄우지 않는다."""
    import claude_run
    if not claude_run.systemd_user_ok():
        return "systemd 사용자 인스턴스가 없어 DB 문과 다리를 못 띄운다 — " + (
            "site.toml 의 [pc] loopback 을 꺼라" if loop else "작업자 PC 에 세션을 맡길 수 없다")
    code = _code_dir()
    if not code:
        return "배포 사본에 다리 코드가 없다 — 배포한 뒤에 켜진다"
    door, link = units()[:2]
    had = os.path.exists(run_path(MARK))
    feed, kinds = _feed_print(code), ("feed", "errand")
    if again or not had:                                # 띄우기 앞에 적는다 — 띄우다 죽어도 끌 때 걷는다
        _make_run()
        was = _marked()
        loops = [link] if loop else was.get("units", [door, link] if had else [])[1:]
        _write_json(run_path(MARK), {"units": [door, *loops], "at": _now(), "code": _code_print(code), **{k: was.get(k, "") for k in kinds},
                                     **({"links": _linked()} if _linked() else {})})
    said = []
    if loop:
        was, new = _marked(), {"feed": feed, "errand": _code_print(code, ERRAND_CODE) if _erranding(code) else ""}
        old = {k: was.get(k, "") for k in kinds}
        if any(bool(old[k]) != bool(new[k]) or (again or refeed) and old[k] != new[k] for k in kinds):
            if why := _stop(link):                      # 표지를 그대로 둬 다음 점검이 다시 한다
                return why
            _write_json(run_path(MARK), {**was, **new})
        if link not in was.get("units", [link]):
            _write_json(run_path(MARK), {**_marked(), "units": [door, link]})
    elif link in _marked().get("units", [link]):        # loopback 만 껐다. 문은 작업자가 쓰니 둔다
        said.append(_loop_off(door, link))
    fresh = _fresh_links(code, want, again, refeed)
    states, bad = {} if again else unit_states(), []
    for name in (door, *([link] if loop else [])):
        if states.get(name) in _UP:
            continue
        bad.append((again and _stop(name)) or _start(name, code))
    why = "; ".join(w for w in bad if w)
    if loop and not why and not os.path.exists(run_path(dbdoor.ON_MARK)):
        with open(run_path(dbdoor.ON_MARK), "w", encoding="utf-8"):
            pass
    if loop and not why and not feed:
        why = _drop_mirror() or ("배포 사본의 다리가 거울을 모른다 — 배포한 뒤에 켜진다" if loopback_mirror() else "")
    if loop and not why and not new["errand"] and loopback_errand():
        why = "배포 사본의 다리가 부탁을 모른다 — 배포한 뒤에 켜진다"
    said += [why, _stop_links(set(_linked()) - set(want))]
    said += [_start_link(name, code, target, name in fresh) for name, target in sorted(want.items()) if name in fresh or states.get(link_unit(name)) not in _UP]
    return "; ".join(w for w in said if w)


def _loop_off(door, link):
    """작업자의 다리를 둔 채 loopback 만 걷는다 → 못 한 까닭. 문은 남아도 이 PC 의 연결은 loopback 의 다리를 지나므로, `_turn_off` 처럼 새 접속을 파일로
    돌린 뒤 그 연결이 빠지기를 기다리고 안 빠지면 다음 점검에 미룬다."""
    with contextlib.suppress(FileNotFoundError):
        os.unlink(wdhome.own_in_test(run_path(dbdoor.ON_MARK)))
    if n := _drain(_loop_guests):
        return f"loopback 의 다리에 붙은 연결이 {n}개 남아 다음 점검 때 걷는다 — 새 접속은 이미 파일로 간다"
    if why := _stop(link) or _drop_mirror() or _drop_permit():
        return why
    _write_json(run_path(MARK), {**_marked(), "units": [door], "feed": "", "errand": ""})
    return ""


def _worker_print(code):
    return _code_print(code, (*UNIT_CODE, *FEED_CODE, *ERRAND_CODE))


def _fresh_links(code, want, again, refeed):
    """새로 띄울 작업자 다리들의 이름 — 처음이거나, ssh 자리가 바뀌었거나, 다시 띄우라는 것. 처음인 것은 띄우기 앞에 표지에 적는다(띄우다 죽어도 끌 때
    걷고, `units` 가 이름을 안다)."""
    have, now = _linked(), _worker_print(code) if want and refeed else ""
    first = {n: {"target": t, "code": ""} for n, t in want.items() if n not in have}
    if first:
        _write_json(run_path(MARK), {**_marked(), "links": {**have, **first}})
    return {n for n, t in want.items() if again or n in first or have[n].get("target") != t or refeed and have[n].get("code") != now}


def _start_link(name, code, target, fresh):
    """작업자의 다리를 띄운다 → 못 한 까닭. `fresh` 면 떠 있던 것을 멈추고 띄운다."""
    unit = link_unit(name)
    why = (fresh and _stop(unit)) or _start(unit, code, name, target)
    if not why:
        _write_json(run_path(MARK), {**_marked(), "links": {**_linked(), name: {"target": target, "code": _worker_print(code)}}})
    return why


def _drop_mirror():
    """거울을 껐으면 받아 둔 것을 지운다. 다리를 멈췄거나 거울 없이 다시 띄운 뒤에 부른다."""
    if not os.path.lexists(os.path.join(mirror.root(), LOOP)):
        return ""
    try:
        mirror.forget(LOOP)
    except (OSError, ValueError) as e:
        return f"자기 거울을 못 지웠다: {e}"
    return ""


def _marked():
    """`units.json` 의 내용. 못 읽으면 빈 사전."""
    try:
        with open(run_path(MARK), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _linked():
    """띄워 둔 작업자의 다리들 `{이름: {"target", "code"}}`. 이름은 유닛과 파일의 이름이 되므로 꼴이 맞는 것만이다."""
    got = _marked().get("links")
    return {k: v for k, v in got.items() if _is_worker(k) and isinstance(v, dict)} if isinstance(got, dict) else {}


def _is_worker(name):
    """작업자의 다리에 쓸 수 있는 이름인가. `loopback` 은 이 PC 자신의 다리와 거울의 이름이라 안 된다."""
    return isinstance(name, str) and name != LOOP and bool(pcagent._LINK_FEED_RE.fullmatch("feed=" + name))


def wanted(conn):
    """다리가 있어야 할 작업자들 `[{"name", "target"}]` — 「세션까지」이고 이 PC 가 아닌 등록 행. 빼 둔 PC 도 든다: 새 발사만 안 받고 도는 세션은 남는다. 설정
    `link.move` 가 「사람이 고른다」면 `"hand": True` 가 더 있고, 도는 다리가 허가를 물을 때마다 이것을 본다(`_hand_of`)."""
    rows = [{"name": r[0], "target": r[1]} for r in conn.execute("SELECT name, ssh FROM pc WHERE jobs = 'session' AND ssh <> 'local' ORDER BY name")
            if _is_worker(r[0])]
    if rows:
        import defaults         # 함수 안 — 다리와 문은 안 쓴다
        if defaults.get(conn, "link.move") == "hand":
            rows = [{**r, "hand": True} for r in rows]
    return rows


def _hand_of(name, was):
    """적어 둔 목록에서 `name` 의 `hand`. 못 읽거나 그 이름이 없으면 `was` 다 — 모르는 것으로 바꾸지 않는다."""
    rows = _told()
    row = next((r for r in rows if isinstance(r, dict) and r.get("name") == name), None) if isinstance(rows, list) else None
    return was if row is None else row.get("hand") is True


def _want():
    """`follow` 가 적어 둔 `{이름: ssh 자리}`. 못 읽으면 지금 띄워 둔 그대로다 — 모르는 것을 「없다」로 읽어 도는 작업자를 끊지 않는다."""
    try:
        with open(run_path(WANT), encoding="utf-8") as f:
            return {r["name"]: r["target"] for r in json.load(f) if _is_worker(r["name"]) and isinstance(r["target"], str)}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError, KeyError):
        return {k: v["target"] for k, v in _linked().items() if isinstance(v.get("target"), str)}


def wants_any():
    """「세션까지」인 작업자가 등록돼 있을 수 있나 — 파일만 보고 SQL 이 없다. 참이면 표를 읽어 가른다. 방금 저장해 아직 안 적은 것(`wake`)과 적기 앞에 진 것도 든다."""
    return _woken.is_set() or _waking.locked() or os.path.exists(run_path(WANT)) or os.path.exists(run_path(FAILED))


def _put_want(rows):
    """적을 것이 없으면 파일도 없다 — 한 PC 구성에서는 있나만 보고 지나간다."""
    if rows:
        _make_run()
        _write_json(run_path(WANT), rows)
    else:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(wdhome.own_in_test(run_path(WANT)))


def _told():
    """`links-want.json` 의 글 그대로. 없으면 빈 목록, 못 읽으면 None."""
    try:
        with open(run_path(WANT), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        return None


def follow(conn):
    """등록 표에서 다리를 놓을 작업자를 읽어 `ensure` 가 볼 자리에 적는다 → 달라졌나. 유닛은 안 건드린다. 고칠 때는 잠금 안에서 다시 읽는다 — `drop` 과
    다른 프로세스의 `follow` 가 그사이 고친 것을 옛 목록으로 덮지 않게."""
    if _told() == wanted(conn):
        return False
    with _units_lock(True):
        rows = wanted(conn)
        if _told() == rows:
            return False
        _put_want(rows)
    return True


_waking, _woken = threading.Lock(), threading.Event()


def wake(conn):
    """등록 표를 고친 뒤에 부른다. 다리를 놓을 작업자가 달라졌으면 새 프로세스(`pclink.py ensure --follow`)가 맞춘다 — 화면은 안 기다린다. **던지지 않는다**:
    행은 이미 저장됐고, 못 맞춘 것은 5분 점검이 다시 한다.

    이 프로세스 안에서 맞추지 않는 까닭: 사이트 설정은 프로세스마다 한 번 읽힌다. 콘솔이 뜬 뒤에 loopback 을 켜거나 껐으면 콘솔은 옛 값으로 도는 문과
    다리를 멈추거나 꺼 둔 것을 도로 띄운다."""
    if wdhome.in_pytest() and wdhome.is_default():
        return
    try:
        if _told() != wanted(conn):
            _woken.set()
            threading.Thread(target=_wake, daemon=True).start()
    except Exception as e:  # noqa: BLE001
        print(f"[다리] 등록 표를 못 따라갔다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def _wake():
    """프로세스는 한 번에 하나다. 도는 사이에 또 저장했으면 끝난 뒤 한 번 더 돈다."""
    while _woken.is_set() and _waking.acquire(blocking=False):
        try:
            _woken.clear()
            _afresh("ensure", "--follow")
        finally:
            _waking.release()


def _afresh(*words):
    """이 파일의 `ensure` 를 새 프로세스로 돌리고 기다린다. 배포 사본에는 `bin/` 이 없어 `pc-link` 를 못 부른다. 떼어 띄운 것이라 진 까닭을 볼 사람이 없으니
    `FAILED` 에 남긴다."""
    try:
        p = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pclink.py"), *words], stdin=subprocess.DEVNULL,
                           stderr=subprocess.PIPE, start_new_session=True, timeout=AFRESH_SEC)
    except (OSError, subprocess.SubprocessError) as e:
        why = f"{type(e).__name__}: {e}"
    else:
        said = p.stderr.decode("utf-8", "replace").strip()
        if said:
            print(said, file=sys.stderr, flush=True)
        if not p.returncode:
            return
        why = (said.splitlines() or [""])[-1].removeprefix("[다리] ") or f"종료 코드 {p.returncode}"
    why = _oneline(why)
    print(f"[다리] {' '.join(words)} 를 못 마쳤다: {why}", file=sys.stderr, flush=True)
    with contextlib.suppress(OSError):
        _make_run()
        _write_json(run_path(FAILED), {"at": _now(), "why": why})


def _last_failed():
    """`FAILED` 의 `{"at", "why"}`. 없거나 못 읽으면 None."""
    try:
        with open(run_path(FAILED), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and got.get("why") else None


def tend(conn_fn):
    """5분 점검이 부른다. 등록 표와 다리가 어긋난 것을 맞춘다 — 저장한 콘솔이 다리를 맞추기 앞에 죽었거나, DB 를 되돌렸거나. 「세션까지」인 작업자가 있었던 적도
    지금도 없으면 DB 를 안 연다: 콘솔이 30초마다 적는 `pcs.json` 이 말한다. 사본으로 켤 때 안 기다린 작업자의 세션도 여기서 묶는다(`fromcopy.late`)."""
    if wdhome.in_pytest() and wdhome.is_default():
        return
    import pcs
    seen = (pcs.read_state() or {}).get("pcs")
    if not (os.path.exists(run_path(WANT)) or _linked() or any(
            isinstance(r, dict) and r.get("jobs") == "session" and r.get("ssh") != "local" for r in (seen if isinstance(seen, list) else ()))):
        return
    conn = conn_fn()
    try:
        moved = follow(conn)
        if os.path.exists(wdhome.path("move", "copy.json")):        # 사본으로 켠 관제소다 — 안 기다린 작업자의 세션이 남았을 수 있다
            import fromcopy
            try:
                fromcopy.late(conn)
            except Exception as e:  # noqa: BLE001 — 다리는 그래도 맞춘다
                print(f"[다리] 안 기다린 PC 의 세션을 못 묶었다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    finally:
        conn.close()
    if moved:
        ensure()


def drop(name, target="", *, by_hand=False):
    """작업자의 다리를 거두고 이 PC 와 그 PC 에 남긴 것을 지운다 → 못 지웠거나 지웠는지 모르는 것과 그 까닭. **빈 글만 「다 됐다」다.** 여러 번 불러도 된다.

    **등록 행이 「세션까지」가 아니게 된 뒤에, 그 PC 의 세션이 없을 때 부른다** — 행이 남아 있으면 다음 점검이 다리를 다시 놓고, 작업 허가를 지우면 거기서
    도는 세션은 끊겨도 안 멈춘다. `target` 은 등록할 때의 ssh 자리다. 안 주면 다리가 적어 둔 것을 쓰는데, 한 번 거두고 나면 그것도 없어 「모른다」고 답한다.
    되풀이해 부르려면 넘긴다.

    그 PC 에는 부탁 없는 `link` 를 한 번 잇는다. 짝이 그것을 보고 작업 허가와 콘솔의 소켓을 걷는다. 안 닿아도 이 PC 의 것은 지운다. 같은 PC 를 다른 이름의
    작업자가 쓰면 잇지 않는다: 허가와 소켓이 이제 그 이름의 것이라 뺏으면 그 다리는 이어진 채 못 쓰게 된다. 그 이름의 다리가 이어받으니 남은 일이 아니다.

    허가를 지웠는지 모르면 답에 그 파일의 자리(`owner.PERMIT`)가 든다. **그때는 되풀이해 불러도 저절로 안 끝날 수 있다.** 사람이 그 PC 에서 지웠다고 하면(또는
    그 PC 를 더 안 쓴다고 하면) `by_hand` 로 부른다: 그 PC 에 묻지도 잇지도 않고 나머지만 거둔다.

    끝날 때까지 그 이름의 잠금을 쥔다. 그사이 다시 등록되면 새 다리가 다 지운 뒤에 뜬다. 멈추는 것은 이 다리 하나라 이 프로세스가 읽어 둔 사이트 설정이 옛것이어도
    문과 loopback 의 다리를 안 건드린다. 마지막 다리였으면 새 프로세스가 문을 걷는다."""
    if not _is_worker(name):
        raise ValueError(f"작업자의 이름이 아니다: {name!r}")
    if wdhome.in_pytest() and wdhome.is_default():
        return ""
    row = next((r for r in links() if r["name"] == name), {})
    with _units_lock(True):
        want, have = _want(), _linked()
        target = target or str(row.get("target") or have.get(name, {}).get("target") or want.get(name) or "")
        if name in want:
            _put_want([{"name": n, "target": t, **({"hand": True} if _hand_of(n, False) else {})} for n, t in sorted(want.items()) if n != name])
        why = _stop_links({name}) if name in have else ""
    if why:
        return f"{name} 의 다리를 못 멈췄다: {why}"
    with _seat(name) as mine:
        if not mine:
            return f"{name} 의 다리를 못 멈췄다: 그 이름의 다리가 아직 돌거나 다른 프로그램이 거두는 중이다"
        if row.get("state") not in (None, OFF) and not row.get("unread"):       # 잠금을 쥔 동안 산 다리로 읽히지 않게
            with contextlib.suppress(OSError):
                _write_json(run_path(f"link-{name}.json"), {**{k: v for k, v in row.items() if k != "alive"}, "state": OFF, "why": "거두는 중이다", "since": _now()})
        left = _clear(name, target, by_hand)
    if not _linked() and os.path.exists(run_path(MARK)):
        _afresh("ensure")
    return "; ".join(left)


@contextlib.contextmanager
def _seat(name):
    """→ 잡았나. 그 이름의 다리가 쥐는 잠금이다. `links()` 도 다리가 살았나 보느라 잠깐씩 쥐므로 몇 번 본다."""
    path, held = wdhome.own_in_test(run_path(f"link-{name}.lock")), False
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        for _ in range(20):
            with contextlib.suppress(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held = _in_place(fd, path)
                break
            time.sleep(0.05)
        yield held
    finally:
        os.close(fd)


def _clear(name, target, cleared):
    """멈춘 다리가 남긴 것을 양쪽에서 지운다 → 못 지운 것들. 그 이름의 잠금을 쥐고 부른다. 잠금 파일을 맨 뒤에 지운다 — 지우면 새 다리가 곧바로 뜬다."""
    by_hand, left = f"그 PC 에서 rm -f {shlex.quote(run_path(owner.PERMIT))}", []
    if cleared or theirs(name, target):                 # 다른 관제소의 작업자면 이 관제소가 준 허가가 아니고, 이으면 그 다리를 뺏는다
        pass
    elif not target:
        left.append(f"{name} 이 어느 PC 인지 몰라 작업 허가를 지웠는지 모른다. 등록할 때의 ssh 자리를 넘겨 다시 부르거나 {by_hand}")
    else:
        same, unsure = _sharing(name, target)
        if unsure and not same:
            left.append(f"{name} 이 {', '.join(unsure)} 과 같은 PC 인지 몰라 작업 허가를 안 지웠다. 다른 PC 면 {by_hand}")
        elif not same and (why := _let_go(name, target)):
            left.append(f"{name} 에 작업 허가가 남았을 수 있다({why}). {by_hand}")
    try:
        mirror.forget(name)
    except (OSError, ValueError) as e:
        left.append(f"{name} 의 거울을 못 지웠다: {e}")
    for path in (run_path(f"link-{name}.json"), run_path("ask", f"{name}.sock"), farside.hub_sock(name), _theirs_at(name), run_path(f"link-{name}.lock")):
        try:
            os.unlink(wdhome.own_in_test(path))
        except FileNotFoundError:
            pass
        except OSError as e:
            left.append(f"{path} 를 못 지웠다: {e.strerror or e}")
    return left


def _sharing(name, target):
    """→ `(같은 PC 를 쓰는 다른 작업자들, 같은 PC 인지 모르는 다른 작업자들)`. ssh 자리의 글이 같으면 같은 PC 다. 글이 달라도(`me@w1` 과 `w1` 과 그 주소) 같은 PC 일
    수 있어 호스트 키로 후보를 추린다: 견줄 키가 있는데 다르면 다른 PC 다. 키가 같은 것은 이미지로 복제한 PC 일 수도 있어 두 PC 에 묻는다(`_one_pc`). 견줄
    키가 없으면 지금 이어져 있는 다리만 묻는다. 못 물었을 때 모르는 것으로 치는 것도 이어져 있는 다리만이다 — 안 이어진 것은 뺏길 것이 없고, 이어지면
    다 새로 놓는다."""
    live = {r["name"]: r.get("target") for r in links() if r["alive"] and r["state"] in (LINKED, HELD)}
    others = {**live, **{k: v.get("target") for k, v in _linked().items()}, **_want()}
    same, unsure, mine = [], [], None
    for other, there in sorted(others.items()):
        if other in (name, LOOP):
            continue
        if there == target:
            same.append(other)
            continue
        mine = _host_keys(target) if mine is None else mine
        theirs = _host_keys(there) if there else {}
        kinds = mine.keys() & theirs.keys()
        if not any(mine[k] & theirs[k] for k in kinds) if kinds else other not in live:
            continue
        got = _one_pc((name, target), (other, there)) if there else None
        if got:
            same.append(other)
        elif got is None and other in live:
            unsure.append(other)
    return same, unsure


def _one_pc(mine, other):
    """두 `(이름, ssh 자리)` 가 같은 PC 인가. 모르면 None. 이쪽, 저쪽, 다시 이쪽을 차례로 물어 저쪽의 켜진 뒤 초가 이쪽의 두 값 사이에 들면 같은 커널이다 —
    켜져 있는 두 PC 는 복제본이어도 켜진 때가 다르다. 커널을 나눠 쓰는 컨테이너는 이름이나 주소가 다르다. 부팅 번호를 안 묻는 까닭: 열쇠로 묶인
    PC 는 `pcagent` 의 동사만 받고, 그 번호를 답하는 동사가 없다."""
    first = _sight(*mine)
    mid = first and _sight(*other)
    last = mid and _sight(*mine)
    if not last or first[1] != last[1] or last[0] < first[0]:
        return None
    return first[0] <= mid[0] <= last[0] and mid[1] == first[1]


def _sight(name, target):
    """그 PC 에 물은 `(켜진 뒤 초, (이름, 주소들))`. 못 물었거나 `perf` 를 모르는 옛 짝이면 None. 곧은 길이 안 되면 이어져 있는 작업자를 거쳐 묻는다."""
    import config
    link = Link(name, target, key=config.PC_SSH_KEY, ssh=config.PC_SSH_BIN)
    for way in ((), *link._hops()):
        link._route(*way)
        try:
            p = subprocess.run(link.ssh_argv(["perf"]), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=VIA_STAT_SEC)
        except (OSError, subprocess.SubprocessError):
            continue
        for ln in p.stdout.splitlines():                # 로그인 셸이 찍은 글이 앞에 올 수 있다
            with contextlib.suppress(ValueError):
                got = json.loads(ln)
                if isinstance(got, dict) and "ok" in got:
                    return (got["mono"], (got.get("host"), tuple(got.get("addrs") or ()))) if isinstance(got.get("mono"), float) else None
    return None


def _host_keys(target):
    """그 ssh 자리의 호스트 키 `{종류: {키}}`. 이 PC 의 ssh 설정과 known_hosts 만 읽고 잇지 않는다. 모르면 빈 사전."""
    import config
    rc, out, _why = _call(Link("", target, key=config.PC_SSH_KEY, ssh=config.PC_SSH_BIN).ssh_argv([], ["-G"]))
    conf = {}
    for ln in out.splitlines() if rc == 0 else ():
        word, _, value = ln.partition(" ")
        conf.setdefault(word, value.strip())
    host, port = conf.get("hostname"), conf.get("port", "22")
    if not host:
        return {}
    names = [conf["hostkeyalias"]] if conf.get("hostkeyalias") else [host] if port == "22" else [f"[{host}]:{port}", host]
    files = [os.path.expanduser(f) for k in ("userknownhostsfile", "globalknownhostsfile") for f in conf.get(k, "").split()]
    for at in names:                                    # ssh 가 찾는 차례다
        got = {}
        for f in filter(os.path.isfile, files):
            for ln in _call(["ssh-keygen", "-F", at, "-f", f])[1].splitlines():
                w = ln.split()
                if len(w) > 2 and w[0][0] not in "#@":
                    got.setdefault(w[1], set()).add(w[2])
        if got:
            return got
    return {}


def _let_go(name, target, link=None):
    """부탁 없는 다리를 한 번 잇고 곧바로 놓는다 → 짝이 허가를 걷은 것을 못 봤으면 그 까닭. 곧은 길이 안 되면 이어져 있는 작업자를 하나씩 거쳐 본다."""
    import config
    o = owner.state()
    if not o.here:
        return owner.why_not(o)
    link, first = link or Link(name, target, key=config.PC_SSH_KEY, ssh=config.PC_SSH_BIN), ""
    link.gen, link.shut = o.gen, True                   # 허가를 걷으러 잇는 것이라 문은 안 연다
    for way in ((), *link._hops()):
        link._route(*way)
        try:                                            # 표준 입력이 곧바로 닫혀도 짝은 허가를 걷은 뒤에 그것을 보고 「eof」로 끝낸다. 종료 코드는 못 믿는다 — 짝이 제 sshd 를 끝낸다
            p = subprocess.run(link.argv(os.urandom(4).hex()), stdin=subprocess.DEVNULL, capture_output=True, timeout=LET_GO_SEC)
        except subprocess.TimeoutExpired:
            first = first or f"{LET_GO_SEC}초 안에 답이 없다"
            continue
        except OSError as e:
            return f"ssh 를 못 띄웠다: {e}"
        said = {}
        for ln in p.stdout.splitlines():
            with contextlib.suppress(ValueError):
                got = json.loads(ln)
                said = got if isinstance(got, dict) else said
        if said.get("end") == "eof" or said.get("code") in pcagent._NO_WORKER:      # 작업자가 아니게 된 PC 의 짝은 거절하며 걷는다
            return ""
        err = [x.strip() for x in p.stderr.decode("utf-8", "replace").splitlines() if x.strip()]
        why = _oneline(said.get("reason") or (err[-1] if err else f"종료 코드 {p.returncode}"))
        if said:                                        # 짝이 답했다 — 길의 탓이 아니다
            return why
        first = first or why
    return first


def _feed_print(code):
    """거울이 싣는 파일의 지문. 거울을 껐으면 빈 글이다 — 그 파일이 바뀌어도 아무것도 다시 안 띄운다."""
    return _code_print(code, FEED_CODE) if _feeding(code) else ""


def _code_print(code, names=UNIT_CODE):
    """문과 다리가 싣는 파일의 지문. 플러그인 표는 안 본다 — 새 표는 그것을 쓰는 여는 쪽이 깐다."""
    h = hashlib.sha256()
    for name in names:
        with contextlib.suppress(OSError), open(os.path.join(code, name), "rb") as f:
            h.update(name.encode() + b"\0" + f.read())
    return h.hexdigest()


def _same_code():
    """띄워 둔 문(과 loopback 의 다리)이 지금 배포 사본과 같은 코드인가. 작업자의 다리는 저마다 따로 본다(`_fresh_links`). 떠 있는지는 안 본다: 죽은 것은
    `_turn_on` 이 그것만 띄우고, systemd 가 답을 못 한 것을 「죽었다」로 읽으면 멀쩡한 문을 다시 띄운다."""
    was = _marked().get("code")
    return bool(was) and was == _code_print(_code_dir())


@contextlib.contextmanager
def _units_lock(wait):
    """→ 잡았나. 콘솔과 배치와 5분 점검이 같은 때에 띄우려 할 수 있다."""
    _make_run()
    fd = os.open(wdhome.own_in_test(run_path("units.lock")), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            yield True
        except BlockingIOError:
            yield False
    finally:
        os.close(fd)


def _forget_failed():
    with contextlib.suppress(OSError):                  # 읽기 전용 뿌리에서도 다리는 맞춰야 한다
        os.unlink(wdhome.own_in_test(run_path(FAILED)))


def _apply(wait, again=False, refeed=False):
    if wdhome.in_pytest() and wdhome.is_default():
        return ""                                       # 시험이 이 PC 의 진짜 유닛에 닿지 않게
    here = (loopback() or os.path.exists(run_path(WANT))) and owner.state().here
    if not (here and not again) and not os.path.exists(run_path(MARK)):
        _forget_failed()
        return ""                                       # 놓을 다리도 띄운 적도 없다 — 아무 프로세스도 안 띄운다
    with _units_lock(wait) as mine:
        if not mine:
            return ""
        loop, want = here and loopback(), _want() if here else {}
        why = _turn_on(loop, want, again, refeed) if loop or want else _turn_off() if os.path.exists(run_path(MARK)) else ""
        if not why:
            _forget_failed()
        return why


def settle(follow_table=False):
    """`ensure` 명령의 몸(`bin/pc-link` 와 `_afresh`) → 못 한 까닭. `follow_table` 이면 등록 표까지 따라간다. 맞추기가 먼저다 — loopback 이 켜졌으면 표를 읽는
    이 프로그램도 문으로 연다."""
    why = ensure(wait=follow_table)
    if follow_table:
        import tracker
        with contextlib.closing(tracker.connect()) as conn:
            moved = follow(conn)
        why = ensure(wait=True) if moved else why
    return why


def ensure(wait=False):
    """놓을 다리가 있으면 문과 다리의 유닛이 떠 있게 하고, 남는 것을 걷는다 → 못 한 까닭(됐으면 빈 글). **던지지 않는다.** 까닭은
    한 줄로 찍는다 — DB 를 여는 프로그램이 진입점에서 부르므로 무엇이 잘못돼도 그 프로그램은 돌아야 한다. `wait` 가 아니면 다른 프로그램이
    맞추는 동안 그냥 지나간다."""
    try:
        why = _apply(wait=wait)
    except Exception as e:  # noqa: BLE001
        why = f"{type(e).__name__}: {e}"
    if why:
        print(f"[다리] {why}", file=sys.stderr, flush=True)
    return why


def restart(if_changed=False):
    """띄워 둔 것이 있으면 모두 새 코드로 다시 띄운다(문 먼저) → 못 한 까닭. 띄운 적이 없으면 아무것도 안 한다.

    `if_changed` 면 문과 다리의 코드가 그대로일 때 두고 간다(거울이나 부탁의 코드만 바뀌었으면 다리들만). 배포가 이렇게 부른다 — 배포마다 도는 프로그램의 연결을 끊지 않는다."""
    if if_changed and (loopback() or os.path.exists(run_path(WANT))) and owner.state().here and os.path.exists(run_path(MARK)) and _same_code():
        return _apply(wait=True, refeed=True)
    return _apply(wait=True, again=True)


# ── 보기 ──────────────────────────────────────────────────────────────────

def _held(path):
    """그 잠금을 누가 쥐고 있나."""
    try:
        fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


def sees_moved(row):
    """`links()` 의 행 하나 — 그 다리에게 격리 파일이 보이나. 도는 다리가 옛 코드면 거짓이다(배포가 다리를 못 다시 띄웠다): 파일을 안 봐, 옮긴 세션을 그대로 받아들인다.
    죽은 다리는 다음에 뜰 때 지금의 코드다."""
    return not row["alive"] or bool(row.get("holds"))


def links():
    """다리마다 `link-<이름>.json` 의 내용과 `alive`(그 프로세스가 지금 있나). 죽은 다리의 「이어짐」은 옛말이다. 못 읽은 것에는 `unread` 가 선다."""
    out = []
    try:
        names = sorted(f for f in os.listdir(run_path()) if f.startswith("link-") and f.endswith(".json"))
    except OSError:
        return out
    for f in names:
        try:
            with open(run_path(f), encoding="utf-8") as fh:
                row = json.load(fh)
        except (OSError, ValueError):
            row = None
        row = row if isinstance(row, dict) else {"why": "상태 파일을 못 읽었다", "unread": True}
        row = {"name": f[5:-5], "state": "", "why": "", "since": "", **row, "alive": _held(run_path(f[:-5] + ".lock"))}
        m = row.get("mirror")
        if isinstance(m, dict) and not m.get("why") and row["alive"] and row["state"] == LINKED:
            got = mirror.live(f[5:-5])                  # 디스크가 차면 다리가 까닭을 이 파일에도 못 적는다
            if got.lost and got.age is not None:
                row["mirror"] = {**m, "why": f"산 목록이 {got.age:.0f}초째 안 온다"}
        out.append(row)
    return out


def _listening(name):
    with contextlib.closing(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)) as s:
        s.settimeout(2)
        try:
            s.connect(run_path(name))
            return True
        except OSError:
            return False


def status():
    """지금. `ok` 는 놓을 다리가 있으면 문과 그 다리들(loopback, `want` 의 작업자)이 다 되는 것, 없으면 걷을 것이 안 남은 것이다."""
    o, on = owner.state(), loopback()
    marked, want = os.path.exists(run_path(MARK)), sorted(_want()) if o.here else []
    got = {"loopback": on, "mirror": loopback_mirror(), "errand": loopback_errand(), "here": o.here, "gen": o.gen, "owner": o.owner, "error": o.error,
           "want": want, "units": {u: st for u, st in unit_states().items() if on or u != units()[1] or st in _UP} if marked else {},
           "door": _listening("door.sock"), "db": _listening("db.sock"), "links": links(), "failed": _last_failed()}
    up = {x["name"] for x in got["links"] if x["alive"] and x["state"] == LINKED}
    if o.here and (on or want):
        got["ok"] = got["door"] and (not on or got["db"] and LOOP in up) and set(want) <= up
    else:
        got["ok"] = not marked
    return got


# 문의 오류 글(`dbdoor._locked` 과 그 옆의 둘). SQLite 자신의 「database is locked」 뒤에는 쌍점이 없다.
DOOR_ERRORS = ("database is locked: ", "DB 문이 거절했다", "DB 문에 못 붙는다")
WAIT_MAX_SEC = 5                # 합격선: 머지 한 건이 문을 기다린 초의 합


def _rows(name, since):
    """`run/<name>.jsonl` 의 `since` 뒤 줄들. 깨진 줄은 넘긴다."""
    out = []
    try:
        with open(run_path(name + ".jsonl"), encoding="utf-8", errors="replace") as f:
            for ln in f:
                try:
                    row = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(row, dict) and str(row.get("at", "")) >= since:
                    out.append(row)
    except FileNotFoundError:
        pass
    return out


def _door_merges(since):
    """문의 오류 글이 남은 머지 요청들."""
    import tracker
    conn = tracker.connect_ro()
    try:
        like = " OR ".join("instr(r.detail, ?)" for _ in DOOR_ERRORS)
        return [dict(r) for r in conn.execute(
            "SELECT r.id, r.issue_id, r.repo, r.state, r.updated, substr(r.detail, 1, 300) AS detail, "
            "(SELECT group_concat(s.name, ', ') FROM merge_stage s WHERE s.mr_id = r.id AND s.result = 'fail') AS stage "
            f"FROM merge_request r WHERE r.updated >= ? AND ({like}) ORDER BY r.id", (since, *DOOR_ERRORS))]
    finally:
        conn.close()


def _slim_reader(prog, where):
    """파일을 바로 읽기로 한 프로그램인가 — 작업자 PC 에서는 그 자리에 작은 사본(`slimdb`)이 있다. 훅이 못 거르는 `/proc` 줄의 몫이다."""
    if prog.startswith("test_decisions.py::"):          # 운영의 결정 글을 읽기로만 훑는 시험 — 작업자 PC 에서는 말뭉치가 없어 건너뛴다
        return True
    if prog == "python3" and where.startswith("sshd-session:"):     # 노트북 대시보드의 수집기 — ssh 로 보낸 `python3 -u -` 라 이름이 없다
        return True
    return prog in ("statusline_merge.py", "subagent-model.py") or (where == "statusline-command.sh" and prog.startswith("sqlite"))


def report(since=""):
    """판 2 의 합격선 셋을 센다: 문 때문에 진 머지, 머지 요청마다 문을 기다린 초, 문을 안 지나고 DB 를 연 프로그램."""
    waits, per, lost = _rows("door-wait", since), collections.defaultdict(lambda: {"sec": 0.0, "stmts": 0}), collections.Counter()
    whole = collections.Counter()
    for r in waits:
        if "req" in r:                                  # 머지 워커가 요청 하나를 끝낼 때 적는 줄 — 프로세스 전체의 줄과 겹쳐 세지 않는다
            per[r["req"]]["sec"] += r.get("sec") or 0
            per[r["req"]]["stmts"] += r.get("stmts") or 0
            continue
        whole.update({k: r.get(k) or 0 for k in ("conns", "stmts", "reconnects", "lost")}, programs=1)
        if r.get("lost"):
            lost[r.get("prog", "")] += r["lost"]
    by = collections.Counter((r.get("prog", ""), r.get("where") or r.get("parent", "")) for r in _rows("door-bypass", since))
    txns = _rows("door-txn", since)
    top = max(per.items(), key=lambda kv: kv[1]["sec"], default=None)
    failed, error = [], ""
    try:
        failed = _door_merges(since)
    except (sqlite3.Error, OSError) as e:
        error = f"머지 요청을 못 읽었다: {e}"
    checks = {"door_failed": None if error else not failed, "wait": top is None or top[1]["sec"] <= WAIT_MAX_SEC, "bypass": all(_slim_reader(*k) for k in by)}
    return {"since": since, "first": min((str(r["at"]) for r in waits), default=""), "failed": failed, "error": error,
            "merges": len(per), "max_wait": {"req": top[0], "sec": round(top[1]["sec"], 3), "stmts": top[1]["stmts"]} if top else None,
            "bypass": [{"prog": p, "where": w, "n": n, "known": _slim_reader(p, w)} for (p, w), n in by.most_common()],
            "whole": dict(whole), "lost": dict(lost), "txn": dict(collections.Counter(r.get("how", "") for r in txns)),
            "links": links(), "checks": checks, "ok": all(checks.values()) and bool(per)}


def main(argv):
    """`python3 pclink.py run --name <이름> --target <ssh 자리> …` 다리 하나. 유닛이 부른다.
    `python3 pclink.py ensure [--follow]` 는 `pc-link ensure` 와 같다. 배포 사본의 콘솔이 부른다(`_afresh`)."""
    if argv[:1] == ["ensure"]:
        ap = argparse.ArgumentParser(prog="pclink.py ensure")
        ap.add_argument("--follow", action="store_true")
        a = ap.parse_args(argv[1:])
        owner.require("pclink.py ensure")
        return 1 if settle(a.follow) else 0
    import config
    ap = argparse.ArgumentParser(prog="pclink.py")
    ap.add_argument("what", choices=["run"])
    ap.add_argument("--name", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--loopback", action="store_true")
    ap.add_argument("--feed", action="store_true", help="그 PC 의 세션 파일을 거울로 받는다")
    ap.add_argument("--errand", action="store_true", help="그 PC 에 부탁을 나른다")
    ap.add_argument("--key", default="")
    ap.add_argument("--ssh-config", default="")
    a = ap.parse_args(argv)
    if not a.name.replace("-", "").replace("_", "").isalnum() or not a.name.isascii():
        ap.error("이름은 영문자와 숫자와 - _ 만 쓴다")
    if (a.feed or a.errand) and not pcagent._LINK_FEED_RE.fullmatch("feed=" + a.name):
        ap.error("거울을 받거나 부탁을 나르는 다리의 이름은 PC 이름의 꼴이다(소문자와 숫자와 -)")
    dbdoor.leave_when_gone(f"다리 {a.name}")
    dbdoor.beside("다리")                                # 작은 사본을 DB 파일에서 바로 짓는다
    return Link(a.name, a.target, loopback=a.loopback, key=a.key, ssh_config=a.ssh_config, ssh=config.PC_SSH_BIN, feed=a.feed,
                errand=a.errand).run()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
