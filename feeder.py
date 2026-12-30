"""feeder — 작업자 PC 의 세션 파일을 관제소 PC 로 올려 보낸다(이슈 #20676 판 3, 설계서 5.1절). 받는 쪽은 `mirror.Sink` 다.

`python3 feeder.py --pc <이름> [--loopback]` 은 `pcagent link` 가 자식으로 띄운다. 표준 출력으로 말을 내고 표준 입력에서 답을 받으며,
표준 입력이 닫히거나 표준 출력이 끊기면 끝난다. 원본은 읽기만 한다.

- **한 번에 말 하나만 짓는다.** 앞의 말이 관에 다 들어간 뒤에야 다음 말을 고르므로, 산 목록은 늘 바로 다음 차례에 선다.
- **차례**는 산 목록, 사실, 작은 파일, 견줄 물음, 세션마다 돌아가며 기록 한 조각, 못 본 사이 끝난 세션, 그리고 이것들이 없을 때만 지난
  기록과 증거다. 한 걸음은 `STEP_SEC` 에서 끊어 산 목록이 밀리지 않는다.
- **끝난 세션의 마지막 모습도 올린다.** 이을 때와 `ENDED_SEC` 마다 바뀐 잡을 거울과 견주어, 다르면 끝난 세션으로 한 번 태운다.
- **세션 하나가 던지면 그 세션만 쉰다.** 쉬는 시간은 거듭될수록 는다.
- **거울은 원본 한 벌의 앞부분이다.** 조각마다 파일 번호와 바로 앞 바이트를 다시 보고, 어긋나면 처음부터 `put` 으로 보낸다.
- **「모른다」를 「없다」로 보내지 않는다.** 등록부나 프로세스 하나라도 못 읽은 차례에는 산 목록을 안 보낸다.
- **산 목록을 내는 고리는 트래커 DB 를 열지 않는다.** 도는 이슈는 산 세션의 이름(`#<이슈> …`)에서 읽는다.
- **산 목록의 머리에 폴더 둘을 싣는다**(`repos` 이 PC 에 있는 등록 저장소, `trust` 그 가운데 Claude 가 신뢰하는 것). 관제소가 여기서 띄울 수
  있나를 그것으로 정한다. 옆 스레드(`Places`)가 재고, 못 읽은 칸은 안 싣는다. loopback 은 안 잰다.
- **커밋 안 한 변경은 옆 스레드(`Wip`)가 뜬다**(`wipsnap`). 이 고리는 산 세션의 폴더를 넘기고 요약(`wip`)을 받아 보낼 뿐이라
  git 이 오래 걸려도 안 밀린다. loopback 은 안 뜬다 — 관제소 PC 의 10분 사본 배치가 이미 뜬다.
- **저장소마다 ref 의 지문과 워크트리 목록을 `trees.json` 으로 올린다**(`Trees`, 판 5). 관제소의 모음(`gather.Follow`)이 지문이 바뀐 저장소만 받는다. 옆
  스레드가 재고 바뀌었을 때만 보낸다. loopback 은 안 잰다.
"""
import argparse
import collections
import contextlib
import datetime
import errno
import hashlib
import json
import os
import re
import select
import stat
import sys
import threading
import time

import bgtasks
import claude_run
import claudedirs
import codeinbox
import gatelog
import gather
import mirror
import sessfacts
import sessguard
import sessionctl
import transcript
import wdhome
import workledger

WINDOW = 512 * 1024             # 보낸 뒤 답을 못 받은 바이트의 한도. 산 목록과 사실은 안 따진다
BACK_WINDOW = 128 * 1024        # 지난 기록과 증거의 한도 — 산 세션의 줄이 그 뒤에 덜 선다
PIECE = 64 * 1024
EDGE = mirror.TAIL_LEN
LIVE_SEC, LIVE_REPEAT_SEC = 1.0, 3.0
REC_SEC, SLOW_SEC, QUIET_SEC = 0.2, 0.5, 300    # 하위 기록이 QUIET_SEC 넘게 조용하면 SLOW_SEC 마다 본다
SMALL_SEC, META_SEC = 1.0, 5.0  # 하위 기록의 이름표는 한 번 쓰이고 안 바뀐다
TASK_SEC = 2.0
TASK_MAX = 5 << 20              # 넘으면 끝의 절반만 남기고 다시 세운다 — 넘을 때마다 5MB 를 다시 안 보내게
TASK_DIR_SEC = 60
GATE_SEC, GATE_MAX = 1.0, gatelog.SEND   # 머지 게이트의 로그 — 가장 최근에 바뀐 것만 본다
ROUND_SEC, ROUND_SAY_SEC, ROUND_FULL_SEC = 5, 30, 3600     # 배치 게이트의 회차 보기 · 다 올렸다고 다시 말하기 · 묵은 회차까지 다시 보기
ROUND_HOT, ROUND_LOGS, ROUND_STEP = 3, 30, 32   # 늘 보는 최근 회차 · 빨간 레인의 로그까지 올리는 회차(`ci_check._RESOLVE_WINDOW`) · 한 번에 새로 보는 회차
_REQUIRED = re.compile(r"^REQUIRED_LANES=\(([^)]*)\)", re.M)      # 저장소의 `bin/batch-gate` — push 를 막는 레인
ROUND_LEDGER = "batch-sync-pushed-first.log"    # 저장소의 git 폴더에 있는 원장 — 회차와 함께 간다
PLACES_SEC = 20
TREES_SEC, TREES_FULL_SEC, TREES_BAD_SEC = 2, 60, 10    # git 없이 지문 보기 · 그래도 git 으로 한 번 · 못 읽은 뒤
RACY_SEC = 0.05                 # 이보다 갓 바뀐 폴더는 같은 시각에 또 바뀔 수 있다
KEEP_SEC, KEEP_MAX_SEC = 600, 1800      # 끝난 세션을 더 보는 시간, 덜 보냈어도 놓는 시간
FACT_SEC, SCAN_SEC = 1.0, 10.0
FACT_REST = 2                   # 사실을 뽑은 시간의 이 곱만큼 쉰다 — 바쁜 세션이 많아도 코어의 셋 중 하나까지
SWEEP_SEC, SWEEP_DAYS = 3600, 14
TOUCH_SEC = 0.1                 # 방금 바뀐 수정 시각을 믿기까지 — 쓰기 하나는 시각을 먼저, 크기를 몇 ms 뒤에 바꾼다
ISSUE_SEC = 600
ASK_MAX, ASK_WAIT_SEC = 32, 30
PAUSE_SEC, PAUSE_MAX_SEC = 5, 60        # 저쪽이 못 적었을 때 쉬는 시간. 거듭되면 두 배씩
BACK_TRIES = 3
FILE_MAX = 20 << 20            # 통째로 보내는 파일 하나 — `consolecopy.FILE_MAX` 와 같다
STEP_SEC = 0.2                  # 한 걸음의 몫 — 산 목록은 걸음 사이에 잰다
CHECK = 1 << 20                 # 다시 견줄 때 한 번에 읽는 몫
ASIDE_SEC = 0.05                # 옆 스레드의 훑기를 한 번에 기다리는 시간
REST_SEC, REST_MAX_SEC = 5, 300 # 던진 일을 쉬는 시간. 거듭되면 두 배씩
ENDED_SEC = 2.0
FRESH_SEC = 3600                # 거울에 없는 끝난 세션을 loopback 이 싣는 나이 — 더 묵은 것은 제 파일로 읽힌다
DAY_SEC = 86400                 # 거울에 없고 잡도 없는 끝난 세션을 작업자가 싣는 나이
PAST_ASKS, PAST_MAX = 8, 8      # 나란히 견주는 끝난 세션, 나란히 올리는 끝난 세션
OWED_MAX = 4                    # 그 가운데 다 못 올리고 놓았던 것 — 늘 지는 것이 자리를 다 차지하지 않게
SKIPPED = ".mirror-skipped.json"        # 안 올린 증거의 이름 — 이슈의 임시 자리에 선다
WIP_SEC, WIP_FULL = 90, 5       # 떠 두기의 사이(변경이 2분 안에 서게), 그 가운데 몇 번에 한 번 무시 파일까지
WIP_PRUNE_SEC = 3600            # 없어진 워크트리의 ref 를 걷는 사이
WIP_TRIES = 3                   # 처음 것과 끝난 것의 마지막이 졌을 때 모두 해 보는 수
WIP_STOP_SEC = 0.3              # 끝날 때 git 을 끊고 기다리는 시간 — 다리는 1초 뒤 죽인다(`pcagent.LINK_FEED_STOP_S`)
WIP_WHY_MAX, WIP_ERRORS = 160, 20       # 요약에 싣는 까닭의 길이와 수

_SID = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]{0,127}")
_ISSUE = re.compile(r"#([0-9]+)\b")
_CWD = re.compile(rb'"cwd":\s?("(?:[^"\\]|\\.)*")')      # 기록 줄의 폴더 — 글 안의 것은 따옴표가 `\"` 라 안 걸린다
_OPEN = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_GONE = (errno.ENOENT, errno.ENOTDIR)


def _sha(data):
    return hashlib.sha256(data).hexdigest() if data else ""


def _lstat(path):
    """보통 파일의 stat, 없거나 보통 파일이 아니면 None. 그 밖의 못 읽음은 `OSError`."""
    try:
        st = os.lstat(path)
    except OSError as e:
        if e.errno in _GONE:
            return None
        raise
    return st if stat.S_ISREG(st.st_mode) else None


def _same_time(a, b):
    """두 수정 시각(ns)이 같은가. 저쪽 파일시스템이 초까지만 적으면 초로 견준다."""
    return a == b or a % 10 ** 9 == 0 and a // 10 ** 9 == b // 10 ** 9


def _boot():
    try:
        with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as f:
            return f.read().strip()
    except OSError:
        return ""


def statusline_path(sid):
    """상태 줄 입력 파일 — `sessionchat._statusline_dir` 과 같은 자리다(그 모듈은 화면까지 싣는다). ssh 로 뜬 프로세스에는
    `XDG_RUNTIME_DIR` 이 없을 수 있어 그때는 세션이 쓰는 기본 자리를 본다."""
    d = os.environ.get("WATCHDOG_STATUSLINE_DIR") or os.environ.get("XDG_RUNTIME_DIR")
    if not d:
        d = f"/run/user/{os.getuid()}"
        d = d if os.path.isdir(d) else "/tmp"
    return os.path.join(d, f"claude-statusline-input-{sid}.json")


class _File:
    """거울로 가는 파일 하나.

    `state` — `new` 물어야 한다 · `asked` 답을 기다린다 · `ok` 보내도 된다 · `wait` 저쪽과 어긋나 앞서 보낸 것이 다 처리되기를 기다린다."""

    def __init__(self, path, rel):
        self.path, self.rel = path, rel
        self.state, self.queued = "new", False      # queued: 물음이나 보낼 줄에 서 있다
        self.asked_at = 0.0
        self.mark = 0                               # `wait` 을 풀 `ack`
        self.hold = self.pause = 0.0
        self.fails = 0

    def busy(self):
        """보낼 것이나 두고 볼 것이 남았나."""
        return self.queued or self.state != "ok" or self.more()

    def halt(self, now, why, mark):
        """저쪽이 이 파일을 못 받았다."""
        if why:
            if not (self.state == "wait" and now < self.hold):          # 이미 보낸 조각마다 같은 답이 온다
                again = self.pause and now - self.hold < self.pause + ASK_WAIT_SEC
                self.pause = min(PAUSE_MAX_SEC, self.pause * 2) if again else PAUSE_SEC
                self.hold = now + self.pause
                self.fails += 1
        if self.state != "wait":
            self.state, self.mark = "wait", mark


class _Rec(_File):
    """뒤에 붙는 파일(기록, 작업 출력). 거울은 원본의 `[base, base + off)` 다 — `base` 는 `cap` 이 있을 때만 0 이 아니다."""

    def __init__(self, path, rel, cap=0):
        super().__init__(path, rel)
        self.cap = cap
        self.base = self.off = self.size = 0
        self.edge = b""             # `off` 바로 앞의 바이트
        self.folder = b"", ""       # (읽어 본 `edge`, 거기 마지막으로 적힌 폴더)
        self.id = None              # (장치, 파일 번호)
        self.mtime = self.touched = 0
        self.touched_at = 0.0
        self.put = False            # 처음부터 다시 보내는 중
        self.put_size = None        # 그 크기. 아직 못 정했으면 None
        self.made = False           # 거울에 파일이 섰다
        self.gone = False
        self.gen = 0                # 다시 보내기 시작할 때마다 는다
        self.moved = 0.0            # 마지막으로 바뀐 때
        self.still = None           # 다 보낸 때의 (수정 시각, 크기, 파일 번호) — 이대로면 볼 것이 없다
        self.owner = None           # _Sess
        self.sum = None             # 따라잡을 때까지 보낸 몫 [시작, 해시, 첫 조각의 수정 시각]
        self.check = None           # 그 몫을 원본과 다시 견준다 [위치, 끝, 해시, 맞아야 할 값, 견주기 시작한 때의 수정 시각]

    def asleep(self):
        """다 보낸 그대로인가 — 조용한 하위 기록 수천 개를 자주 보는 값을 줄인다."""
        if self.still is None or self.state != "ok":
            return False
        try:
            st = os.lstat(self.path)
        except OSError:
            return False
        return (st.st_mtime_ns, st.st_size, st.st_ino) == self.still

    def look(self, now):
        """재 본다. 보낼 것이 있으면 참."""
        self.still = None
        try:
            st = _lstat(self.path)
        except OSError:
            return False            # 못 읽었다 — 다음에 다시
        self.gone = st is None
        if self.gone:
            return False
        size = st.st_size - self.base
        if size != self.size or (st.st_dev, st.st_ino) != self.id:
            self.moved = now
        self.size = size
        if self.state != "ok":
            return False
        if self.put or not self.made or (st.st_dev, st.st_ino) != self.id or size != self.off:
            return True
        if st.st_mtime_ns == self.mtime:
            self.touched = 0
            if not self.check:
                self.still = st.st_mtime_ns, st.st_size, st.st_ino
        elif self.touched != st.st_mtime_ns:        # 크기는 그대로인데 다시 쓰였다. 덧붙이는 중에도 한순간 이래서 조금 뒤 다시 보고 정한다
            self.touched, self.touched_at = st.st_mtime_ns, now
        elif now - self.touched_at >= TOUCH_SEC:
            self.restart()
            return True
        return False

    def whole(self):
        """거울이 원본의 마지막으로 잰 크기까지 왔나."""
        return (self.state == "ok" and self.made and not self.put and not self.gone and self.off == self.size
                and not self.check)

    def restart(self):
        self.put, self.put_size, self.touched = True, None, 0
        self.sum = self.check = self.still = None
        self.gen += 1

    def _begin(self, fd, st):
        """다시 보낼 한 벌을 정한다."""
        self.base = 0
        if self.cap and st.st_size > self.cap:
            self.base = st.st_size - self.cap // 2
            self.base += os.pread(fd, EDGE, self.base).find(b"\n") + 1
        self.id, self.off, self.edge = (st.st_dev, st.st_ino), 0, b""
        self.put_size = st.st_size - self.base

    def _read(self, fd, st, n):
        """`off` 부터 `n` 바이트. 아까 보낸 그 벌이 아니면 None."""
        k, at = len(self.edge), self.base + self.off
        if (st.st_dev, st.st_ino) != self.id or st.st_size < at:
            return None
        raw = os.pread(fd, k + n, at - k)
        # 뒤에 한 번 더 본다 — 읽는 사이에 다시 쓰였으면 앞은 옛것이고 뒤는 새것일 수 있다
        if len(raw) != k + n or raw[:k] != self.edge or os.pread(fd, k, at - k) != self.edge or os.fstat(fd).st_size < at + n:
            return None
        return raw[k:]

    def same(self):
        """원본이 지금도 보낸 그 벌인가."""
        try:
            fd = os.open(self.path, _OPEN)
        except OSError:
            return False
        try:
            return self._read(fd, os.fstat(fd), 0) is not None
        finally:
            os.close(fd)

    def piece(self):
        """다음 조각 → `(말, 바이트)`, 지금은 없으면 None."""
        try:
            fd = os.open(self.path, _OPEN)
        except OSError as e:
            self.gone = e.errno in _GONE
            return None
        try:
            for _ in range(2):
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode):
                    return None
                if self.cap and not self.put and st.st_size - self.base > self.cap:
                    self.restart()
                if self.put and self.put_size is None:
                    self._begin(fd, st)
                end = self.put_size if self.put else st.st_size - self.base
                data = self._read(fd, st, max(0, min(PIECE, end - self.off)))
                if data is not None:
                    return self._frame(st, data)
                self.restart()
        except OSError:
            pass
        finally:
            os.close(fd)
        return None

    def _frame(self, st, data):
        self.size, self.mtime = st.st_size - self.base, st.st_mtime_ns
        if not data and self.made and not self.put:
            return None
        head = {"feed": "put" if self.put else "add", "f": self.rel, "at": self.off, "mtime": st.st_mtime_ns}
        if self.put:
            head["size"] = self.put_size
        if self.sum is None:
            self.sum = [self.off, hashlib.sha256(), st.st_mtime_ns]
        self.sum[1].update(data)
        self.off += len(data)
        self.edge = (self.edge + data)[-EDGE:]
        self.made = True
        if self.put and self.off == self.put_size:
            self.put, self.put_size = False, None
        if not self.put and self.off >= self.size:          # 따라잡았다
            at, h, first = self.sum
            self.sum = None
            if first != st.st_mtime_ns:                     # 보내는 사이에 바뀌었다 — 뒤만 자란 것인지 모른다
                self.check = [at, self.off, hashlib.sha256(), h.digest(), None]
        return head, data

    def verify(self):
        """보낸 몫이 지금 원본에 그대로 있나 한 조각 견준다. 다르면 처음부터 다시 보낸다."""
        at, end, h, want, _ = self.check
        try:
            fd = os.open(self.path, _OPEN)
        except OSError as e:
            self.gone, self.check = e.errno in _GONE, None
            return
        try:
            st = os.fstat(fd)
            if self.check[4] is None:
                self.check[4] = st.st_mtime_ns
            data = os.pread(fd, min(CHECK, end - at), self.base + at) if (st.st_dev, st.st_ino) == self.id else b""
        except OSError:
            data = b""
        finally:
            os.close(fd)
        h.update(data)
        self.check[0] = at + len(data)
        if not data or self.check[0] == end and h.digest() != want:
            self.restart()
        elif self.check[0] == end:
            self.mtime, self.check = self.check[4], None    # 견주는 사이에 또 바뀌었으면 `look` 이 본다

    def more(self):
        return self.state == "ok" and not self.gone and (self.put or self.off < self.size or self.check is not None)

    def busy(self):
        return super().busy() or bool(self.touched)

    def cwd(self):
        """기록의 마지막 줄이 적은 폴더, 모르면 빈 글. 새로 읽지 않고 보낸 끝 바이트에서 본다 — 끝까지 따라잡았을 때만 새것이다."""
        seen, folder = self.folder
        if seen is not self.edge and self.made and not self.put and self.off >= self.size:
            found = _CWD.findall(self.edge)
            if found:
                try:
                    folder = json.loads(found[-1])
                except ValueError:
                    pass
            self.folder = self.edge, folder
        return folder

    def heard(self, size, tail, mtime=None):
        """물음의 답 — 이어 보낼지 처음부터 보낼지 정한다. 다 맞으면 거짓(보낼 것이 없다)."""
        self.state = "ok"
        self.put, self.put_size, self.base, self.touched = False, None, 0, 0
        self.sum = self.check = self.still = None
        try:
            fd = os.open(self.path, _OPEN)
        except OSError as e:
            self.gone, self.state = e.errno in _GONE, "new"
            return False
        try:
            st = os.fstat(fd)
            self.size, self.mtime, self.id = st.st_size, st.st_mtime_ns, (st.st_dev, st.st_ino)
            k = min(size, EDGE)
            edge = os.pread(fd, k, size - k) if size <= st.st_size else b""
            self.off, self.edge, self.made = size, edge, size > 0
            rewritten = size == st.st_size and size and mtime is not None and not _same_time(mtime, st.st_mtime_ns)
            if len(edge) != k or _sha(edge) != tail or rewritten or self.cap and st.st_size > self.cap:
                self.restart()
            elif not size and time.time() - st.st_mtime > SWEEP_DAYS * 86400:
                self.put = True     # 묵은 것은 다음에 이을 때 안 견줄 수 있다 — 다 서거나 아예 안 서게
        except OSError:
            self.restart()
        finally:
            os.close(fd)
        return self.put or not self.made or self.off < self.size


class _Whole(_File):
    """통째로 바꿔 끼우는 파일. 보내기 시작할 때 다 읽어 두어 보내는 사이에 바뀌어도 한 벌이 간다."""

    def __init__(self, path, rel, *, ask=False, still=False):
        super().__init__(path, rel)
        self.state = "new" if ask else "ok"
        self.lately = not ask       # 산 세션의 것 — 제자리에 덮어쓰는 중일 수 있다
        self.still = still          # 내용이 같으면 다시 안 보낸다
        self.stamp = None           # 보낸 벌의 (수정 시각, 크기, 파일 번호)
        self.first = True           # 앞의 feeder 가 남긴 것이 거울에 있을 수 있다
        self.torn = self.last = None
        self.snap = None            # (바이트, 도장, 보낸 곳)
        self.away = False           # 없어졌다고 알릴 것
        self.owed = True            # 아직 다 못 보냈다 — 거절되면 다음에 볼 때까지도

    @staticmethod
    def _stamp(st):
        return st.st_mtime_ns, st.st_size, st.st_ino

    def asleep(self):
        """보낸 그대로인가, 또는 없다고 알린 뒤 여전히 없나."""
        if self.state != "ok" or self.first or self.away or self.snap:
            return False
        try:
            st = os.lstat(self.path)
        except OSError as e:
            return e.errno in _GONE and self.stamp is None
        return (st.st_mtime_ns, st.st_size, st.st_ino) == self.stamp

    def look(self, now):
        if self.state != "ok" or now < self.hold:
            return False
        try:
            st = _lstat(self.path)
        except OSError:
            return False
        if st is None:
            self.away = self.owed = self.first or self.stamp is not None
            return self.away
        self.away = False
        self.owed = st.st_size <= FILE_MAX and (self.snap is not None or self._stamp(st) != self.stamp)
        return self.owed

    def _load(self):
        fd = os.open(self.path, _OPEN)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size > FILE_MAX:
                return None
            with open(fd, "rb", closefd=False) as f:
                data = f.read(st.st_size + 1)
            stamp = self._stamp(st)
            if len(data) != st.st_size or self._stamp(os.fstat(fd)) != stamp:
                return None                     # 쓰는 중이다
        finally:
            os.close(fd)
        if self.lately and self.rel.endswith(".json") and self.torn != stamp:
            try:
                json.loads(data)
            except (ValueError, RecursionError):
                self.torn = stamp               # 다음에도 그대로면 원래 그런 파일이다
                return None
        return data, stamp

    def piece(self):
        if self.away:
            self.away = self.first = self.owed = False
            self.stamp = self.snap = self.last = None
            return {"feed": "drop", "f": self.rel}, None
        if self.snap is None:
            try:
                got = self._load()
            except OSError:
                got = None
            if got is None:
                return None
            data, stamp = got
            if self.still:
                digest = _sha(data)
                if digest == self.last:
                    self.stamp, self.owed = stamp, False
                    return None
                self.last = digest
            self.snap = [data, stamp, 0]
        data, stamp, at = self.snap
        part = data[at:at + PIECE]
        head = {"feed": "put", "f": self.rel, "at": at, "size": len(data), "mtime": stamp[0]}
        self.snap[2] = at + len(part)
        self.first = False
        if self.snap[2] >= len(data):
            self.stamp, self.snap, self.owed = stamp, None, False
        return head, part

    def more(self):
        return self.state == "ok" and self.snap is not None

    def busy(self):
        return super().busy() or self.owed

    def halt(self, now, why, mark):
        super().halt(now, why, mark)
        self.stamp = self.snap = self.last = None
        self.owed = True

    def heard(self, size, tail, mtime=None):
        self.state = "ok"
        try:
            got = self._load()
        except OSError as e:
            got, self.away = None, size > 0 and e.errno in _GONE
        if got is None:
            return True
        data, stamp = got
        if len(data) == size and _sha(data[-EDGE:]) == tail and size and (mtime is None or _same_time(mtime, stamp[0])):
            self.stamp, self.owed = stamp, False
            return False
        self.snap = [data, stamp, 0]
        return True


class _Pin(_Whole):
    """쥐여 준 벌만 보내는 파일. 그 벌이 가리키는 것이 먼저 가야 하는 파일에 쓴다."""

    data = seen = None              # (바이트, 도장) — 보낼 벌, 원본에서 읽어 둔 벌

    def _load(self):
        return self.data


class _Note(_Whole):
    """원본에 없는 파일. 바이트를 들고 있다."""

    def __init__(self, data, rel):
        super().__init__("", rel, ask=True)
        self.data = data

    def _load(self):
        return self.data, (0, len(self.data), 0)

    def heard(self, size, tail, mtime=None):
        return super().heard(size, tail)


class _Probe(_File):
    """거울이 이 자리를 어디까지 가졌나 묻기만 한다. `cap` 은 `_Rec` 의 것이다."""

    size = tail = mtime = None

    def __init__(self, path, rel, cap=0):
        super().__init__(path, rel)
        self.cap = cap

    def heard(self, size, tail, mtime=None):
        self.state, self.size, self.tail, self.mtime = "ok", size, tail, mtime
        return False

    def held(self):
        """거울에 파일이 있나. 빈 파일은 시각으로만 안다 — 꽉 찬 디스크나 죽은 다리가 세우기만 한 것일 수 있다."""
        return bool(self.size) or self.mtime is not None

    def current(self):
        """거울의 것이 원본과 같은가. 답이 없으면 아니다."""
        if self.state != "ok":
            return False
        try:
            fd = os.open(self.path, _OPEN)
        except OSError as e:
            return e.errno in _GONE and not self.held()
        try:
            st = os.fstat(fd)
            k = min(self.size, EDGE)
            base = st.st_size - self.size if self.cap and st.st_size > self.cap else 0      # 거울은 끝의 몫만 가졌다
            return (st.st_size == base + self.size and self.held() and (not base or 0 < self.size <= self.cap)
                    and (self.mtime is None or _same_time(self.mtime, st.st_mtime_ns))
                    and _sha(os.pread(fd, k, st.st_size - k)) == self.tail)
        except OSError:
            return False
        finally:
            os.close(fd)


class _Past:
    """못 본 사이에 끝났을 수 있는 세션 하나 — 거울의 것과 견주어 다르면 태운다. 잡 상태, 기록, 사실이 맞으면 나머지 파일(`sides`)도
    견준다: 그 셋이 선 뒤 나머지가 덜 간 채 끊겼을 수 있다."""

    def __init__(self, old, sid, row, path, job):
        self.old, self.sid, self.row, self.path = old, sid, row, path
        self.stale = self.sides = None
        self.job = _Probe(job, f"jobs/{row['bg']}/state.json") if job else None
        self.main = self.facts = None
        if path:
            self.main = _Probe(path, f"projects/{os.path.basename(os.path.dirname(path))}/{sid}.jsonl")
            self.facts = _Probe("", f"facts/{sid}.json")
        self.probes = [p for p in (self.job, self.main, self.facts) if p]

    def answered(self):
        return all(p.state == "ok" or p.fails >= BACK_TRIES for p in self.probes)

    def unsure(self):
        return any(p.state != "ok" for p in self.probes)

    def current(self):
        if not all(p.current() for p in (self.job, self.main, *(self.sides or ())) if p):
            return False
        if not self.facts:
            return True
        f = self.facts
        return bool(f.size) and (f.mtime is None or self.main.mtime is not None and _same_time(f.mtime, self.main.mtime))

    def held(self):
        return any(p.held() for p in self.probes)


class _Sess:
    """산 세션 하나, 또는 끝난 지 얼마 안 된 세션."""

    def __init__(self, sid):
        self.sid, self.row, self.ended = sid, {}, None
        self.main = None
        self.find_at, self.find_gap = 0.0, 1.0      # 프로젝트 폴더를 다 훑어 찾는 것의 쉼
        self.subs, self.sub_mark = {}, None         # 이름 → 파일
        self.recs = []                              # 그 가운데 기록
        self.meta_at = 0.0
        self.small = {}                             # 자리 → _Whole
        self.tasks, self.task_marks = {}, {}        # 경로 → _Rec, 폴더 → 수정 시각
        self.wants, self.in_ring = collections.deque(), False
        self.facts = None                           # 마지막으로 뽑은 것
        self.ready = None                           # (사실, 기록의 gen) — 아직 못 보냈다
        self.fact_at = self.scan_at = 0.0           # 다음에 뽑아도 되는 때
        self.scan_owed = self.final = False
        self.told = False                           # `facts` 가 갔다
        self.bgs = set()                            # 이 세션 번호를 단 딴 잡
        self.past = False                           # 못 본 사이 끝난 것 — 다 올리면 곧바로 놓는다
        self.looks, self.tasked, self.mark = 0, False, None     # past: 작은 파일을 본 수, 작업 출력을 보았나, 이만큼 `ack` 되면 놓는다
        self.rests = {}                             # 던진 일 → (쉬는 시간, 다시 할 때)

    def files(self):
        return [x for x in (self.main, *self.subs.values(), *self.small.values(), *self.tasks.values()) if x]


class Feeder:
    """`out` 은 `send(말, 바이트 또는 None)` 과 `room()`(앞의 말이 다 나갔나)을 가진 것이다. 한 스레드에서만 부른다.

    `step(now)` 의 `now` 는 단조 시계이고 `clock` 은 파일 시각과 견줄 벽시계다."""

    def __init__(self, pc, out, *, loopback=False, clock=time.time, read_start=None, wip=None, places=None, trees=None):
        self.pc, self.out, self.loopback, self.clock = pc, out, loopback, clock
        self.places, self.trees = places, trees
        self.wip = wip
        self.read_start = read_start or sessguard.proc_start
        self.now = 0.0
        self.sent = self.acked = 0
        self.restarts = 0                           # 처음부터 다시 보낸 기록의 수
        self.boot = _boot()
        self.sessions, self.files = {}, {}          # 세션 번호 → _Sess, 자리 → 파일
        self.rows, self.live_due, self.live_at, self.live_last = None, False, None, None
        self.named = {}                             # 등록부 파일 이름 → 마지막으로 읽힌 행
        self.jobs = {}                              # bg → (도장, tempo, job_state)
        self.ring = collections.deque()             # 보낼 기록이 있는 세션
        self.late = collections.deque()             # 그 가운데 못 본 사이 끝난 것
        self.smalls = collections.deque()
        self.asks, self.asking, self.waiting = collections.deque(), {}, []
        self.probe_asks = collections.deque()       # 끝난 세션의 물음 — 많을 수 있어 산 세션의 것 뒤에 선다
        self.blind, self.said = False, 0.0          # 산 목록을 못 낸다, 마지막으로 말한 때
        self.due = dict.fromkeys(("live", "rec", "slow", "small", "task", "taskdir", "ended", "gate", "rounds", "allrounds"), 0.0)
        self.fact_free = 0.0
        self.tmp = {}                               # 세션 번호 → [작업 출력 폴더]
        self.back = None                            # 지금 메우는 파일
        self.back_hold = 0.0
        self.back_mark = None                       # 다 보냈다 — 이만큼 `ack` 되면 거절 없이 선 것이다
        self.job_seen = None                        # bg → 마지막으로 본 state.json 의 도장
        self.job_scan = None                        # 도는 훑기
        self.job_names = self.job_told = None       # 지금 있는 잡 전부(못 훑었으면 None), 마지막으로 말한 것
        self.olds = collections.deque()             # 견줄 끝난 세션 (state.json 의 시각, bg, 세션 번호, 경로)
        self.kin = {}                               # bg → 그 이름으로 시작하는 세션의 기록 [(시각, "", 세션 번호, 경로)]. 처음 훑을 때
        self.owed = collections.deque()             # 다 못 올리고 놓은 세션 (번호, 행, 딴 잡, 기록 자리)
        self.past_hold = 0.0
        self.pasts, self.probes = [], {}            # 견주는 것, 자리 → _Probe
        self.gate = _Sess("")                       # 머지 게이트 로그의 주인 — 산 세션처럼 제 차례를 받는다
        self.round = _Sess("")                      # 배치 게이트 회차의 주인
        self.round_done, self.round_mark = set(), {}        # 다 선 회차, 이름 → 이만큼 `ack` 되면 선 것이다
        self.round_reds = {}                        # 회차 → (요약의 도장, 빨간 레인의 로그 이름)
        self.round_told, self.round_say = (None, 0.0), None         # 마지막으로 말한 (이름, 때), 지금 할 말
        self.where = {}                             # 처음 훑을 때 본 세션 번호 → 기록 자리
        self.lanes = [] if loopback else [[self._sweep, SWEEP_SEC, None, 0.0], [self._issues, ISSUE_SEC, None, 0.0]]
        self.known = {}                             # 이슈 → {자리: 보낸 벌의 도장}
        self.copy = None
        if not loopback:
            import consolecopy                      # 문서 사본의 고르기와 한도를 그대로 쓴다. 60MB 라 loopback 은 안 싣는다
            import fileview                         # 비밀값 이름 — 화면이 안 보여 주는 것은 안 보낸다
            import wipsnap                          # 비밀값 이름 — git 에 안 담는 것
            self.copy, names = consolecopy, fileview.secret_names()
            self.secret = lambda n: wipsnap._secret(n) or fileview.is_secret(n, None, paths=(), names=names)

    # ── 받기 ──

    def hear(self, msg, now=None):
        """관제소의 말 하나. 모르는 말은 넘긴다."""
        now = self.now if now is None else now
        feed = msg.get("feed")
        if feed == "ack" and type(msg.get("n")) is int:
            self.acked = max(self.acked, min(msg["n"], self.sent))
            return
        if feed != "at" or not isinstance(msg.get("f"), str):
            return
        f = msg["f"]
        x = self.asking.get(f) or (self.back if self.back and self.back.rel == f else self.files.get(f))
        size, tail, why, mtime = msg.get("size"), msg.get("tail"), msg.get("why"), msg.get("mtime")
        if f == mirror.TREES and why and self.trees:
            self.trees.again()
            return
        if x is None and why and f.startswith("facts/"):
            s = self.sessions.get(f[6:-5])
            if s:                                   # 사실을 못 적었다 — 쉬었다 다시 뽑는다
                s.told, s.fact_at = False, now + PAUSE_SEC
            return
        if x is None or type(size) is not int or size < 0:
            return
        if isinstance(x, _Probe) and why:
            return                                  # 앞서 보낸 것의 답이다
        self.asking.pop(f, None)
        if x.state == "asked" and not why:
            gen = getattr(x, "gen", 0)
            try:
                want = x.heard(size, tail, mtime if type(mtime) is int else None)
            except Exception as e:                  # noqa: BLE001 — 파일 하나의 탈이다
                self._halt(x, now, _fault(x.rel, e))
                return
            self.restarts += getattr(x, "gen", 0) - gen
            if x is self.back:
                self.back, self.back_mark = x if want else None, None
            elif want:
                self._line(x)
            return
        self._halt(x, now, why)

    def _halt(self, x, now, why):
        if x.state != "wait":
            self.waiting.append(x)
        x.halt(now, why, self.sent)
        if x is self.back:
            self.back_hold, self.back_mark = x.hold, None

    # ── 한 걸음 ──

    def step(self, now):
        """볼 것을 보고 보낼 수 있는 만큼 보낸다 → 다음에 부를 때까지의 초."""
        self.now = now
        self._look(now)
        end = time.monotonic() + STEP_SEC
        busy = False
        while self.out.room():
            if not (self._first(now) or self._second(now) or self._past(now) or self._behind(now)):
                break
            if time.monotonic() >= end:             # 산 목록을 다시 잴 틈을 준다
                busy = True
                break
        else:
            return self._rest(now)
        if self._draw_facts(now) or busy:
            return 0.0
        return self._rest(now)

    def _try(self, s, what, now, fn, *args):
        """세션 하나의 일. 던지면 그 세션의 그 일만 쉰다."""
        gap, until = s.rests.get(what, (0, 0.0))
        if now < until:
            return None
        try:
            got = fn(*args)
        except Exception as e:                      # noqa: BLE001 — 무엇이 던져도 딴 세션과 산 목록은 간다
            gap = min(REST_MAX_SEC, gap * 2 or REST_SEC)
            s.rests[what] = gap, now + gap
            _fault(f"{s.sid} {what}", e)
            return None
        s.rests.pop(what, None)
        return got

    def _rest(self, now):
        at = min(self.due["live"], self.due["small"], self.due["rec"] if self.sessions else self.due["live"])
        return max(0.0, at - now)

    def _tick(self, name, now, every):
        if now < self.due[name]:
            return False
        self.due[name] = now + every
        return True

    def _look(self, now):
        if self._tick("live", now, LIVE_SEC):
            self._look_live(now)
        if self._tick("taskdir", now, TASK_DIR_SEC):
            self._look_tmp()
        if self._tick("rec", now, REC_SEC):
            slow = self._tick("slow", now, SLOW_SEC)
            for s in self.sessions.values():
                self._try(s, "기록", now, self._look_recs, s, now, slow)
                if slow:
                    self._try(s, "하위 기록", now, self._look_subs, s, now)
            self._release(now)
        if self._tick("small", now, SMALL_SEC):
            for s in list(self.sessions.values()):
                self._try(s, "작은 파일", now, self._look_small, s, now)
                self._retire(s, now)
        if self._tick("task", now, TASK_SEC):
            for s in self.sessions.values():
                self._try(s, "작업 출력", now, self._look_tasks, s, now)
        if not self.loopback and self._tick("gate", now, GATE_SEC):
            self._try(self.gate, "게이트 로그", now, self._look_gate, now)
        if not self.loopback and self._tick("rounds", now, ROUND_SEC):
            self._try(self.round, "배치 게이트 회차", now, self._look_rounds, now)

    # ── 산 목록 ──

    def _registry(self):
        """등록부의 행, 하나라도 모르면 None."""
        unsure = []

        def start(pid):
            got = self.read_start(pid)
            if got == "":
                unsure.append(pid)
            return got
        broken = []
        try:
            rows = sessguard._claude_rows(start, broken)
        except sessguard.RegistryError:
            return None
        by_pid = {r["pid"]: r for r in rows}
        for name in broken:                         # 쓰는 중인 파일일 수 있다 — 빼면 「끝났다」로 읽힌다
            m = re.fullmatch(r"([0-9]+)\.json", name)
            if not m or int(m[1]) in by_pid or not os.path.lexists(os.path.join(sessguard.root(), name)):
                continue
            pid = int(m[1])
            at, old = start(pid), self.named.get(pid)
            if at is None:
                continue
            if old is None or at != old["proc_start"]:
                return None
            rows.append(old)
            by_pid[pid] = old
        if unsure:
            return None
        self.named = by_pid
        return rows

    def _job(self, bg):
        """잡 상태 → `(tempo, state)`. 파일이 없으면 빈 글, 한 번도 못 읽었으면 None."""
        path = _job_file(bg, "state.json")
        hit = self.jobs.get(bg)
        try:
            st = _lstat(path) if path else None
            if st is None:
                self.jobs.pop(bg, None)
                return "", ""
            mark = (st.st_mtime_ns, st.st_size, st.st_ino)
            if hit and hit[0] == mark:
                return hit[1:]
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            hit = self.jobs[bg] = (mark, str(d.get("tempo") or ""), str(d.get("state") or ""))
        except (OSError, ValueError, AttributeError, RecursionError):
            pass
        return hit[1:] if hit else (None, None)

    def _look_live(self, now):
        rows = self._registry()
        self.blind = rows is None
        if rows is None:
            self.live_due = False                   # 묵은 것을 지금 것이라고 보내지 않는다
            return
        out = []
        for r in rows:
            tempo, state = self._job(r["bg"])
            try:
                ok = bool(r["sock"]) and stat.S_ISSOCK(os.stat(r["sock"]).st_mode)
            except OSError as e:
                ok = False if e.errno in _GONE else None
            except ValueError:                      # 파일일 수 없는 이름
                ok = False
            out.append(dict(r, sock_ok=ok, tempo=tempo, job_state=state))
        self.rows = out
        self.live_due = (out, self._at()) != self.live_last or self.live_at is None or now - self.live_at >= LIVE_REPEAT_SEC - 0.1
        bgs = {r["bg"] for r in rows}
        for bg in [b for b in self.jobs if b not in bgs]:
            del self.jobs[bg]
        alive = set()
        for r in rows:
            sid = r["sid"]
            if not _SID.fullmatch(sid):
                continue
            alive.add(sid)
            s = self.sessions.get(sid)
            if s is None:
                s = self.sessions[sid] = _Sess(sid)
            if not s.row or s.ended is not None or s.row["bg"] != r["bg"]:
                s.row = r
                self._small_of(s)
            s.row, s.ended, s.final, s.past, s.mark = r, None, False, False, None
        for sid, s in self.sessions.items():
            if sid not in alive and s.ended is None:
                s.ended, s.final = now, True
        if self.wip:
            self.wip.see({r["sid"]: self._claim(r) for r in rows})

    def _claim(self, row):
        """산 세션이 일하는 곳 → `(폴더들, 도는 이슈 또는 None)`. 폴더는 등록부의 것과 기록(하위 기록까지)의 마지막 줄이 적은 것이다
        — 세션은 메인 체크아웃에 선 채 워크트리에서 일하곤 한다."""
        folders = {row["cwd"]}
        s = self.sessions.get(row["sid"])
        if s:
            folders.update(x.cwd() for x in (s.main, *s.recs) if x)
        m = _ISSUE.match(row.get("name") or "")
        return frozenset(folders - {""}), int(m[1]) if m else None

    # ── 볼 파일 ──

    def _track(self, x):
        """이 자리의 파일을 맡는다 — 지난 기록을 메우던 것이면 그것을 이어받는다."""
        mine = self.files.get(x.rel)
        if type(mine) is type(x):                   # 두 세션이 같은 잡을 쓴다
            return mine
        if self.back and self.back.rel == x.rel and type(self.back) is type(x):
            x, self.back, self.back_mark = self.back, None, None
        self.files[x.rel] = x
        if x.state == "new":
            asked = self.asking.get(x.rel)
            if isinstance(asked, _Probe):           # 벌써 물어 둔 답을 받는다
                x.state, x.asked_at, asked.fails = "asked", asked.asked_at, BACK_TRIES
                self.asking[x.rel] = x
            elif not asked:
                self._ask(x)
        return x

    def _ask(self, x):
        if not x.queued:
            x.queued = True
            (self.probe_asks if isinstance(x, _Probe) else self.asks).append(x)

    def _line(self, x):
        """보낼 줄에 세운다."""
        if x.queued or self.files.get(x.rel) is not x:
            return
        x.queued = True
        if isinstance(x, _Whole):
            self.smalls.append(x)
            return
        s = x.owner
        s.wants.append(x)
        if not s.in_ring:
            s.in_ring = True
            (self.late if s.past else self.ring).append(s)

    def _look_at(self, x, now):
        gen = getattr(x, "gen", 0)
        if x.look(now):
            self._line(x)
        elif x.state == "new" and x.rel not in self.asking and not getattr(x, "gone", False):
            self._ask(x)
        self.restarts += getattr(x, "gen", 0) - gen

    def _find(self, s, now):
        if s.row.get("spare"):
            return
        sid = s.sid
        path = _direct(sid, s.row.get("cwd"))
        if not path:
            if now < s.find_at:
                return
            path = transcript.path_here(sid)     # 프로젝트 폴더 전부를 훑으므로 못 찾으면 뜸하게
            if not path:
                s.find_at, s.find_gap = now + s.find_gap, min(30.0, s.find_gap * 2)
                return
        s.find_at, s.find_gap = 0.0, 1.0
        self._main(s, path)

    def _main(self, s, path):
        sid = s.sid
        rel = f"projects/{os.path.basename(os.path.dirname(path))}/{sid}.jsonl"
        if s.main and s.main.rel == rel:
            return
        for x in (s.main, *s.subs.values()):        # 프로젝트 폴더가 옮겨졌다
            if x:
                self.files.pop(x.rel, None)
        s.subs, s.recs = {}, []
        s.main = self._track(_Rec(path, rel))
        s.main.owner = s
        s.sub_mark = s.ready = None

    def _look_recs(self, s, now, slow):
        if s.main is None or s.main.gone:
            self._find(s, now)
        if s.main and not s.main.asleep():
            self._look_at(s.main, now)
        for x in s.recs:
            if (slow or now - x.moved < QUIET_SEC) and not x.asleep():
                self._look_at(x, now)

    def _look_subs(self, s, now):
        if not s.main:
            return
        d = os.path.join(s.main.path[:-6], "subagents")
        try:
            mark = os.stat(d).st_mtime_ns
            if mark != s.sub_mark:
                top = s.main.rel[:-6] + "/subagents/"
                for n in _sub_names(d):
                    if n not in s.subs:
                        x = self._track((_Rec if n.endswith(".jsonl") else _Whole)(os.path.join(d, n), top + n))
                        x.owner, x.moved = s, now
                        s.subs[n] = x
                        if isinstance(x, _Rec):
                            s.recs.append(x)
                s.sub_mark = self._sure(mark)
                s.meta_at = 0.0
        except OSError:
            pass
        if now >= s.meta_at:
            s.meta_at = now + META_SEC
            for x in s.subs.values():
                if isinstance(x, _Whole) and not x.asleep():
                    self._look_at(x, now)

    def _small_of(self, s):
        sid = s.sid
        want = {f"statusline/{sid}.json": statusline_path(sid),
                f"code-inbox/where/{sid}.json": os.path.join(codeinbox.root(), "where", sid + ".json"),
                **{f"session-ctl/{sid}/{n}": os.path.join(sessionctl.root(), sid, n) for n in ("cap", "stop")}}
        for bg in {s.row["bg"], *s.bgs}:
            for n in ("state.json", "timeline.jsonl"):
                path = _job_file(bg, n)
                if path:
                    want[f"jobs/{bg}/{n}"] = path
        for rel, path in want.items():
            x = s.small.get(rel)
            if x is None:
                x = s.small[rel] = self._track(_Whole(path, rel, still=rel.startswith("statusline/")))
            x.path = path

    def _look_small(self, s, now):
        if s.ended is not None:
            self._small_of(s)
        for x in s.small.values():
            if not x.asleep():
                self._look_at(x, now)
        s.looks += 1

    def _sure(self, mark):
        """훑은 폴더의 수정 시각, 방금 바뀐 것이면 None — 그 시각은 몇 ms 단위라 훑은 바로 뒤에 선 파일이 안 바꿀 수 있다."""
        return None if abs(self.clock() - mark / 1e9) < TOUCH_SEC else mark

    def _look_tmp(self):
        """세션마다의 작업 출력 폴더. 워크트리로 옮긴 세션은 프로젝트 이름이 기록의 것과 달라 다 훑어야 안다."""
        tmp = {}
        try:
            with os.scandir(bgtasks.TMP_ROOT) as projects:
                for p in projects:
                    if p.is_dir(follow_symlinks=False):
                        for sid in os.listdir(p.path):
                            if sid in self.sessions:
                                tmp.setdefault(sid, set()).add(p.name)
        except OSError:
            return
        self.tmp = tmp

    def _look_tasks(self, s, now):
        names = set(self.tmp.get(s.sid, ()))
        if s.main:
            names.add(os.path.basename(os.path.dirname(s.main.path)))
        if s.row.get("cwd"):
            names.add(claudedirs.project_slug(s.row["cwd"]))
        for name in names:
            d = os.path.join(bgtasks.TMP_ROOT, name, s.sid, "tasks")
            try:
                mark = os.lstat(d).st_mtime_ns
                if mark == s.task_marks.get(name):
                    continue
                found = _outputs(d)
            except OSError as e:
                if e.errno not in _GONE or name not in s.task_marks:
                    continue
                mark, found = None, set()
            for path in [p for p in s.tasks if os.path.dirname(p) == d and os.path.basename(p) not in found]:
                self._drop(s.tasks.pop(path))       # 지워진 것 — 거울의 것은 둔다
            for n in found:
                path = os.path.join(d, n)
                if path not in s.tasks:
                    x = s.tasks[path] = self._track(_Rec(path, f"tasks/{name}/{s.sid}/tasks/{n}", TASK_MAX))
                    x.owner = s
            s.task_marks[name] = mark and self._sure(mark)
        for x in s.tasks.values():
            self._look_at(x, now)
        s.tasked = True

    def _look_gate(self, now):
        """머지 게이트의 로그(`gatelog`). 화면이 읽는 자리가 바이트 번호라 자르지 않는다. 여기서 지워진 것은 거울에 남고 관제소가 제 수로 지운다."""
        found = []
        try:
            with os.scandir(gatelog.DIR) as it:
                for e in it:
                    if e.name.endswith(".log") and e.name[:-4].isdecimal():
                        with contextlib.suppress(OSError):
                            found.append((e.stat(follow_symlinks=False).st_mtime_ns, e.path))
        except OSError as e:
            if e.errno not in _GONE:
                return
        keep, tasks = {p for _at, p in sorted(found)[-GATE_MAX:]}, self.gate.tasks
        for path in [p for p in tasks if p not in keep]:
            self._drop(tasks.pop(path))
        for path in keep:
            if path not in tasks:
                x = tasks[path] = self._track(_Rec(path, f"{gatelog.KIND}/{os.path.basename(path)}"))
                x.owner = self.gate
            if not tasks[path].asleep():
                self._look_at(tasks[path], now)

    def _look_rounds(self, now):
        """배치 게이트의 회차(`mirror.ROUNDS`). 요약은 모두, 재사용 기록과 빨간 요구 레인의 로그는 최근 것만 올린다. 볼 때마다 여는 것은 최근 몇
        회차와 아직 안 선 것뿐이다. `last.json` 은 그것이 가리키는 회차가 다 선 뒤에 간다 — 먼저 가면 관제소가 앞뒤가 안 맞는 판정을 한다. 다
        섰으면 있는 회차의 이름을 말한다. 관제소는 그 말로 지워진 회차를 치우고 언제 것인지 안다. 폴더를 못 읽으면 아무 말도 안 한다."""
        state = os.environ.get("ESQ_STATE_DIR")
        top = os.path.join(state, mirror.ROUNDS) if state else wdhome.path("batch-gate")
        try:
            names = sorted((n for n in os.listdir(top) if n.startswith("20")), reverse=True)
        except OSError as e:
            if e.errno in _GONE:
                return
            raise
        if self._tick("allrounds", now, ROUND_FULL_SEC):
            self.round_done.clear()
        self.round_done &= set(names)
        for n in set(self.round_reds) - set(names):
            self._let_round(n)
        logs = names[:ROUND_LOGS]
        last, to = self._last_round(os.path.join(top, "last.json"))
        hot = [n for n in names if n in names[:ROUND_HOT] or n == to]
        stood = {n: self._one_round(top, n, n in logs, now) for n in hot}
        rest = [n for n in names if n not in self.round_done and n not in stood]
        for n in rest[:ROUND_STEP]:
            if self._one_round(top, n, n in logs, now):
                self.round_done.add(n)
                self._let_round(n)
        sides = [self._round_file(os.path.join(top, "last-green.json"), "last-green.json", now)]
        repos = self.trees.repos if self.trees else {}
        ledger = next((p for p in (os.path.join(r, ".git", ROUND_LEDGER) for r in (repos or {}).values()) if os.path.lexists(p)), "")
        if ledger:
            sides.append(self._round_file(ledger, "pushed-first.log", now))
        ready = self._stood("", sides) and stood.get(to, True)
        if ready and last is not None:
            if last.data is None or not last.asleep():
                last.data = last.seen
                self._look_at(last, now)
            if self._stood("last", [last]) and all(stood.values()) and not set(names) - self.round_done - set(hot) and repos is not None:
                said = {"keep": names, "logs": logs}
                if self.round_told[0] != said or now - self.round_told[1] >= ROUND_SAY_SEC:
                    self.round_told, self.round_say = (said, now), json.dumps(said).encode()

    def _last_round(self, path):
        """→ `(last.json 의 파일, 그것이 가리키는 회차)`. 쓰는 중이라 못 읽었으면 파일이 None 이다."""
        x = self.files.get(f"{mirror.ROUNDS}/last.json") or self._track(_Pin(path, f"{mirror.ROUNDS}/last.json", ask=True))
        try:
            got = _Whole._load(x)
            out = json.loads(got[0]).get("out") if got else None
        except FileNotFoundError:
            x.seen = None
            return x, ""
        except (ValueError, AttributeError):
            return None, ""
        if got is None:
            return None, ""
        x.seen = got
        return x, os.path.basename(out.rstrip("/")) if isinstance(out, str) else ""

    def _round_file(self, path, rel, now):
        """있는 파일 하나를 맡아 본다. 없고 맡은 적도 없으면 None."""
        rel = f"{mirror.ROUNDS}/{rel}"
        x = self.files.get(rel)
        if x is None:
            if not os.path.lexists(path):
                return None
            x = self._track(_Whole(path, rel, ask=True))
            x.lately = True                         # 방금 끝난 회차의 것 — 쓰다 만 벌을 안 보낸다
        if not x.asleep():
            self._look_at(x, now)
        return x

    def _one_round(self, top, n, logs, now):
        """회차 하나를 본다 → 다 섰나."""
        d = os.path.join(top, n)
        xs = [self._round_file(os.path.join(d, "summary.json"), f"{n}/summary.json", now)]
        if logs:
            names = ["reuse.json", "reuse-broken.txt", *self._red_logs(os.path.join(d, "summary.json"), n)]
            xs += [self._round_file(os.path.join(d, f), f"{n}/{f}", now) for f in names]
        else:
            self.round_reds.setdefault(n, (None, ()))
        return self._stood(n, xs)

    def _required(self):
        """push 를 막는 레인 — 저장소의 `bin/batch-gate` 에서 읽는다. 못 읽으면 빈 것이고, 그러면 빨간 레인을 다 올린다."""
        out = set()
        for repo in ((self.trees.repos if self.trees else None) or {}).values():
            with contextlib.suppress(OSError, ValueError):
                with open(os.path.join(repo, "bin", "batch-gate"), encoding="utf-8") as f:
                    out.update(x for line in _REQUIRED.findall(f.read()) for x in line.split())
        return frozenset(out)

    def _red_logs(self, path, n):
        """요약에서 빨간 요구 레인의 로그 이름. 회차 폴더에 바로 든 것만이다. 참고 레인은 거의 회차마다 빨갛고 판정이 안 읽어 뺀다."""
        try:
            st, need = os.stat(path), self._required()
            mark = st.st_mtime_ns, st.st_size, st.st_ino, need
            if self.round_reds.get(n, (None,))[0] != mark:
                with open(path, encoding="utf-8") as f:
                    lanes = json.load(f).get("lanes") or []
                got = [os.path.split(x.get("log") or "") for x in lanes if x.get("status") not in ("pass", "excluded")
                       and (not need or x.get("key") in need)]
                self.round_reds[n] = mark, tuple(f for at, f in got if f and os.path.basename(at) == n)
        except (OSError, ValueError, AttributeError, TypeError):
            self.round_reds[n] = None, ()
        return self.round_reds[n][1]

    def _stood(self, name, xs):
        """이 파일들이 다 거울에 섰나."""
        if any(x.busy() for x in xs if x):
            self.round_mark.pop(name, None)
            return False
        return self.acked >= self.round_mark.setdefault(name, self.sent)

    def _let_round(self, n):
        """회차 하나를 놓는다."""
        self.round_reds.pop(n, None)
        self.round_mark.pop(n, None)
        for rel in [r for r in self.files if r.startswith(f"{mirror.ROUNDS}/{n}/")]:
            self._drop(self.files[rel])

    def _drop(self, x):
        """이 파일을 놓는다."""
        if self.files.get(x.rel) is x:
            del self.files[x.rel]
        if self.asking.get(x.rel) is x:
            del self.asking[x.rel]

    def _settled(self, s):
        """못 본 사이 끝난 세션의 것이 다 거울에 섰나."""
        if s.looks < 2 or not s.tasked or s.wants or s.ready or any(x.busy() for x in s.files() if not self._gone(x)):
            s.mark = None
            return False
        rec = s.main
        if rec and not rec.gone and (not rec.whole() or not s.told or s.final or s.facts["stamp"] != [rec.mtime, rec.off]):
            s.mark = None
            return False
        if s.mark is None:
            s.mark = self.sent
        return self.acked >= s.mark

    @staticmethod
    def _gone(x):
        return getattr(x, "gone", False)

    def _retire(self, s, now):
        if s.ended is None or now - s.ended < KEEP_SEC and not s.past:
            return
        stood = self._settled(s)
        if not stood and (now - s.ended < KEEP_SEC or now - s.ended < KEEP_MAX_SEC and (
                s.mark is not None or s.wants or s.ready or s.main and s.main.more())):
            return
        if not stood:                               # 저쪽이 못 적는 채다 — 자리를 내주고 다시 태운다
            self.owed.append((s.sid, s.row, s.bgs, s.main and s.main.path))
        others = [o.small for o in self.sessions.values() if o is not s]
        for x in s.files():
            if not any(o.get(x.rel) is x for o in others):
                self._drop(x)
        s.wants.clear()
        del self.sessions[s.sid]

    def _release(self, now):
        """어긋났던 파일을 다시 묻고, 답이 안 오는 물음을 다시 건다."""
        still = []
        for x in self.waiting:
            if self.acked < x.mark or now < x.hold:
                still.append(x)
                continue
            x.state = "new"
            if isinstance(x, _Whole) and self.files.get(x.rel) is x:
                x.state = "ok"                      # 작은 파일은 묻지 않고 다시 보낸다
            elif x is not self.back:
                if self.files.get(x.rel) is x:
                    self._ask(x)
        self.waiting = still
        for rel, x in list(self.asking.items()):
            if now - x.asked_at >= ASK_WAIT_SEC:
                del self.asking[rel]
                x.state = "new"
                x.fails += 1
                if x is not self.back:
                    self._ask(x)

    # ── 보내기 ──

    def _send(self, head, data):
        self.said = self.now
        if data is not None:
            head["len"] = len(data)
            self.sent += len(data)
        self.out.send(head, data)

    def _fits(self, window=WINDOW):
        return self.sent - self.acked + PIECE <= window

    def _at(self):
        return self.places.got if self.places else {}

    def _first(self, now):
        """한도를 안 따지는 것 — 산 목록, 떠 둔 것의 요약, 다 뽑아 둔 사실."""
        if self.live_due:
            at = self._at()
            self.live_due, self.live_at, self.live_last = False, now, (self.rows, at)
            self._send({"feed": "live"}, json.dumps({"rows": self.rows, "boot": self.boot, **at}).encode())
            return True
        if self.blind and now - self.said >= LIVE_REPEAT_SEC:       # 말이 없으면 짝이 죽은 줄 알고 다시 띄운다
            self._send({"feed": "ask", "f": "facts/-.json"}, None)
            return True
        report = self.wip and self.wip.take()
        if report:
            self._send({"feed": "wip"}, report)
            return True
        trees = self.trees and self.trees.take()
        if trees:
            self._send({"feed": "put", "f": mirror.TREES, "at": 0, "size": len(trees), "mtime": int(self.clock() * 1e9)}, trees)
            return True
        if self.round_say:
            said, self.round_say = self.round_say, None
            self._send({"feed": "drop", "f": mirror.ROUNDS + "/*"}, said)
            return True
        return any(s.ready and self._send_facts(s) for s in self.sessions.values())

    def _second(self, now):
        fits = self._fits()
        while self.smalls and fits:
            x = self.smalls.popleft()
            x.queued = False
            if x.state != "ok" or self.files.get(x.rel) is not x:
                continue
            got = self._piece(x, now)
            if x.more():
                self._line(x)
            if got:
                self._send(*got)
                return True
        while (self.asks or self.probe_asks) and len(self.asking) < ASK_MAX:
            x = (self.asks or self.probe_asks).popleft()
            x.queued = False
            home = self.probes if isinstance(x, _Probe) else self.files
            if x.state == "new" and home.get(x.rel) is x and not self._gone(x):
                self._send_ask(x, now)
                return True
        return fits and self._serve(self.ring, now)

    def _serve(self, ring, now):
        """세션마다 돌아가며 기록 한 조각."""
        while ring:
            s = ring.popleft()
            s.in_ring = False
            x = s.wants.popleft() if s.wants else None
            got = checked = None
            if x:
                x.queued = False
                if x.state == "ok" and self.files.get(x.rel) is x:
                    checked = x.check is not None
                    got = self._piece(x, now)
                    if (got or checked) and x.more():
                        self._line(x)
            if s.wants and not s.in_ring:
                s.in_ring = True
                (self.late if s.past else self.ring).append(s)
            if got:
                self._send(*got)
            if got or checked:
                return True
        return False

    def _piece(self, x, now):
        """다음 조각. 다시 견줄 몫이 있으면 그것을 하고 None."""
        gen = getattr(x, "gen", 0)
        try:
            if getattr(x, "check", None):
                x.verify()
                return None
            return x.piece()
        except Exception as e:                      # noqa: BLE001 — 파일 하나의 탈이다
            self._halt(x, now, _fault(x.rel, e))
            return None
        finally:
            self.restarts += getattr(x, "gen", 0) - gen

    def _send_ask(self, x, now):
        x.state, x.asked_at = "asked", now
        self.asking[x.rel] = x
        self._send({"feed": "ask", "f": x.rel}, None)

    # ── 사실 ──

    def _draw_facts(self, now):
        """사실을 하나 뽑는다. 한 걸음에 하나라 그 사이마다 산 목록이 나간다. 뽑았으면 참."""
        if now < self.fact_free:
            return False
        ripe = [s for s in self.sessions.values() if now >= s.rests.get("사실", (0, 0.0))[1] and self._ripe(s, now)]
        if not ripe:
            return False
        s = min(ripe, key=lambda s: (s.past, s.fact_at))
        rec = s.main
        scan = s.facts is None or s.final or now >= s.scan_at
        t0 = time.thread_time()
        got = self._try(s, "사실", now, _facts, rec.path, s.facts, scan)
        self.fact_free = now + (1 + FACT_REST) * (time.thread_time() - t0)      # `now` 은 뽑기 앞의 시각이다
        s.fact_at = now + FACT_SEC
        if got is None:
            s.fact_at = now + PAUSE_SEC
            return False
        got, data = got
        s.facts, s.ready, s.told = got, (got, rec.gen, data, scan), False
        s.scan_owed = not scan
        if scan:
            s.scan_at, s.final = now + SCAN_SEC, False
        self._look_at(rec, now)                     # 뽑는 사이에 는 몫이 있으면 그것부터 간다
        return True

    def _ripe(self, s, now):
        rec = s.main
        if s.ready or rec is None or now < s.fact_at or not rec.whole():
            return False
        return (not s.told or s.facts["stamp"] != [rec.mtime, rec.off] or s.scan_owed and now >= s.scan_at
                or s.final and now - s.ended >= FACT_SEC)

    def _send_facts(self, s):
        """그 크기까지의 기록이 다 갔고 원본이 그대로일 때만 보낸다."""
        got, gen, data, scan = s.ready
        rec = s.main
        if rec is None or rec.gen != gen or rec.state != "ok" or rec.gone:
            s.ready = None
            return False
        if rec.off < got["stamp"][1]:
            return False
        s.ready = None
        if not rec.same():
            return False
        # 시각은 다 뽑은 사실에만 단다 — 다시 이은 뒤 기록의 것과 견주어 다시 뽑을지 정한다
        self._send({"feed": "facts", "sid": s.sid, **({"mtime": got["stamp"][0]} if scan else {})}, data)
        s.told = True
        return True

    # ── 못 본 사이 끝난 세션 ──

    def _past(self, now):
        """끊긴 사이나 두 번 보는 사이에 끝난 세션을 한 몫 나아간다. 할 일이 없거나 기다려야 하면 거짓."""
        if now < self.past_hold:
            return False
        try:
            return self._catch_up(now)
        except Exception as e:                      # noqa: BLE001 — 산 세션과 산 목록은 간다
            _fault("끝난 세션", e)
            self.job_scan, self.past_hold = None, now + REST_SEC
            return False

    def _catch_up(self, now):
        if self.job_scan is None and self._tick("ended", now, ENDED_SEC):
            self.job_scan = self._scan_jobs(self.job_seen is None)
        if self.job_scan is not None:
            try:
                next(self.job_scan)
            except StopIteration:
                self.job_scan = None
                self._tell_jobs()
            return True
        for p in self.pasts:
            if p.answered() and self._judge(p, now):
                return True
        if self.olds and len(self.pasts) < PAST_ASKS and self._probe(self.olds.popleft()):
            return True
        if self.owed and sum(x.past for x in self.sessions.values()) < OWED_MAX:
            sid, row, bgs, path = self.owed.popleft()
            s = self.sessions.get(sid)
            if s is None:
                self._burn(sid, row, path, now, bgs)
            for bg in {row["bg"], *bgs} if s else ():
                self._more(s, bg)
            return True
        return self._fits(BACK_WINDOW) and self._serve(self.late, now)

    def _tell_jobs(self):
        """남은 잡의 이름을 말해 거울이 나머지를 치우게 한다. 바뀐 때만."""
        if self.job_names is None or self.job_names == self.job_told:
            return
        self.job_told = self.job_names
        # 훑은 뒤에 서서 벌써 보낸 것도 있다
        sent = {x.rel.split("/")[1] for x in self.files.values() if x.rel.startswith("jobs/") and (x.stamp or x.snap)}
        self._send({"feed": "drop", "f": "jobs/*"}, json.dumps({"keep": sorted(self.job_names | sent)}).encode())

    def _scan_jobs(self, first):
        """바뀐 잡을 줄에 세운다. 처음에는 `SWEEP_DAYS` 의 것 전부와 잡이 없는 기록도 본다. 답을 기다리는(`blocked`) 잡은 아무리 묵어도 센다 —
        `claude agents` 가 계속 낸다. 몫마다 멈춘다."""
        since, seen, found, names = self.clock() - SWEEP_DAYS * 86400, {}, [], set()
        old = self.job_seen or {}
        self.job_names = None
        try:
            with os.scandir(claude_run.jobs_dir()) as it:
                for n, e in enumerate(it):
                    if n % 50 == 49:
                        yield
                    if not claude_run.BG_ID_RE.match(e.name):
                        continue
                    path = os.path.join(e.path, "state.json")
                    try:
                        st = _lstat(path)
                    except OSError:
                        names.add(e.name)           # 못 읽은 것은 없는 것이 아니다
                        continue
                    if st is None:
                        continue
                    names.add(e.name)
                    seen[e.name] = stamp = st.st_mtime_ns, st.st_size
                    if old.get(e.name) == stamp:
                        continue
                    if st.st_mtime < since:
                        yield
                        if not _blocked(path):
                            continue
                    found.append((st.st_mtime, e.name, "", path))
            self.job_names = names
        except OSError:
            seen = {**old, **seen}
        self.job_seen = seen
        if first:
            jobs = {bg for _at, bg, _sid, _path in found}
            for p in _entries(transcript.projects_root()):
                yield
                for n, e in enumerate(_entries(p.path)):
                    if n % 50 == 49:
                        yield
                    sid = e.name[:-6]
                    try:
                        if e.name.endswith(".jsonl") and _SID.fullmatch(sid) and e.is_file(follow_symlinks=False):
                            at = e.stat(follow_symlinks=False).st_mtime
                            if at >= since:
                                self.where[sid] = e.path
                                if sid[:8] in jobs:         # 잡이 딴 번호로 옮겨 갔거나 견주기 전에 없어질 수 있다
                                    self.kin.setdefault(sid[:8], []).append((at, "", sid, e.path))
                                else:
                                    found.append((at, "", sid, e.path))
                    except OSError:
                        continue
        found.sort(reverse=True)
        self.olds.extend(found)

    def _probe(self, old):
        """끝난 세션일 수 있는 것 하나를 거울과 견주기 시작한다."""
        at, bg, sid, path = old
        row = {"sid": sid, "bg": bg, "cwd": "", "name": ""}
        if bg:
            try:
                with open(os.open(_job_file(bg, "state.json"), _OPEN), encoding="utf-8") as f:
                    d = json.load(f)
                sid = row["sid"] = d["sessionId"]
                if not _SID.fullmatch(sid):
                    return True
                self.olds.extend(k for k in self.kin.pop(bg, ()) if k[2] != sid)
            except (OSError, ValueError, TypeError, KeyError, RecursionError) as e:
                if isinstance(e, FileNotFoundError):
                    self.olds.extend(self.kin.pop(bg, ()))
                self.job_seen.pop(bg, None)         # 쓰는 중일 수 있다 — 다음 훑기에 다시
                return True
            row["cwd"] = d.get("cwd") if isinstance(d.get("cwd"), str) else ""
            if self.clock() - at < KEEP_SEC and isinstance(d.get("name"), str):
                row["name"] = d["name"]             # 묵은 이슈의 증거까지 싣지 않는다
            path = self.where.get(sid)
            path = path if path and os.path.isfile(path) else _direct(sid, row["cwd"]) or transcript.path_here(sid)
        s = self.sessions.get(sid)
        if s:
            self._more(s, bg)
            return True
        p = _Past(old, sid, row, path, _job_file(bg, "state.json"))
        if any(x.rel in self.probes or x.rel in self.asking or self.back and self.back.rel == x.rel for x in p.probes):
            self.olds.append(old)                   # 같은 자리를 딴 데서 보는 중이다
            return False
        self.pasts.append(p)
        for x in p.probes:
            self.probes[x.rel] = x
            self._ask(x)
        return True

    def _judge(self, p, now):
        """거울과 견준 답을 보고 태우거나 놓는다. 자리가 없어 못 태우면 거짓."""
        s = self.sessions.get(p.sid)
        if p.stale is None and s is None:
            wanted = p.held() or self._new(p)
            if not wanted and p.unsure():           # 답을 못 들었다 — 거울에 없는 것이 아니다
                self._free(p)
                self.olds.append(p.old)
                return True
            if wanted and p.sides is None and p.current() and self._sides(p):
                return True
            p.stale = wanted and not p.current()
        if s is None and p.stale:
            if sum(x.past for x in self.sessions.values()) >= PAST_MAX:
                return False
            self._free(p)
            self._burn(p.sid, p.row, p.path, now)
            return True
        if s is not None:
            self._more(s, p.row["bg"])
        self._free(p)
        return True

    def _new(self, p):
        """거울에 없어도 싣는 것인가. loopback 은 거울에 없는 것을 제 파일로 읽는다. 잡이 없는 세션은 `claude -p` 가 많아 요즘 것만
        싣는다 — 묵은 것의 기록은 훑기가 올린다."""
        age = self.clock() - p.old[0]
        if self.loopback:
            return bool(p.row["bg"]) and age < FRESH_SEC
        return bool(p.row["bg"]) or age < DAY_SEC

    def _sides(self, p):
        """나머지 파일을 묻는다. 물을 것이 없으면 거짓. 작업자의 하위 기록은 훑기가 안 보는 묵은 것만 묻는다."""
        found, since = [], self.clock() - SWEEP_DAYS * 86400
        timeline = _job_file(p.row["bg"], "timeline.jsonl")
        if timeline and not (os.path.isfile(timeline) and os.path.getsize(timeline) > FILE_MAX):
            found.append(_Probe(timeline, f"jobs/{p.row['bg']}/timeline.jsonl"))
        try:
            d = os.path.join(p.path[:-6], "subagents") if p.path else ""
            for n in _sub_names(d) if d else ():
                path = os.path.join(d, n)
                st = _lstat(path) or _lstat(path[:-10] + ".jsonl")
                if st and (self.loopback or st.st_mtime < since) and (n.endswith(".jsonl") or st.st_size <= FILE_MAX):
                    found.append(_Probe(path, f"{p.main.rel[:-6]}/subagents/{n}"))
        except OSError:
            pass
        for name in self._tmp_names(p.sid):
            d = os.path.join(bgtasks.TMP_ROOT, name, p.sid, "tasks")
            try:
                found += [_Probe(os.path.join(d, n), f"tasks/{name}/{p.sid}/tasks/{n}", TASK_MAX) for n in _outputs(d)]
            except OSError:
                pass
        # 딴 데서 보는 중인 자리는 거기서 올린다
        p.sides = [x for x in found if not (x.rel in self.probes or x.rel in self.asking or x.rel in self.files
                                            or self.back and self.back.rel == x.rel)]
        p.probes += p.sides
        for x in p.sides:
            self.probes[x.rel] = x
            self._ask(x)
        return bool(p.sides)

    @staticmethod
    def _tmp_names(sid):
        """이 세션의 작업 출력이 있는 프로젝트 이름들."""
        return {e.name for e in _entries(bgtasks.TMP_ROOT) if os.path.isdir(os.path.join(e.path, sid))}

    def _burn(self, sid, row, path, now, bgs=()):
        """끝난 세션의 파일을 다 맡는다."""
        s = self.sessions[sid] = _Sess(sid)
        s.row, s.ended, s.final, s.past, s.bgs = row, now, True, True, set(bgs)
        self.tmp[sid] = self._tmp_names(sid)        # 다음 `_look_tmp` 앞에 다 섰다고 놓지 않게
        self._small_of(s)
        if path:
            self._main(s, path)

    def _more(self, s, bg):
        """벌써 보는 세션의 딴 잡도 맡는다."""
        if bg and bg != s.row["bg"]:
            s.bgs.add(bg)
            s.looks = 0
            self._small_of(s)

    def _free(self, p):
        self.pasts.remove(p)
        for x in p.probes:
            if self.probes.get(x.rel) is x:
                del self.probes[x.rel]
            if self.asking.get(x.rel) is x:
                del self.asking[x.rel]

    # ── 산 세션의 몫이 없을 때 ──

    def _behind(self, now):
        """지난 기록이나 증거를 한 몫 나아간다. 할 일이 없거나 기다려야 하면 거짓."""
        if self.ring or self.smalls or now < self.back_hold:
            return False
        x = self.back
        if x is None:
            return self._next_back(now)
        if x.state in ("asked", "wait"):
            return False
        if x.fails >= BACK_TRIES:
            self.back = self.back_mark = None
            return True
        if self.back_mark is not None:
            if self.acked < self.back_mark:         # 거절은 `ack` 보다 먼저 온다
                return False
            self.back = self.back_mark = None
            return True
        if x.state == "new":
            if x.rel in self.asking:
                return False
            self._send_ask(x, now)
            return True
        if not self._fits(BACK_WINDOW):
            return False
        checked = getattr(x, "check", None) is not None
        got = self._piece(x, now)
        if got:
            self._send(*got)
        if x.state != "ok":
            return True                             # 던져서 쉰다
        if not got and not checked:
            self.back = None
        elif not x.more():
            self.back_mark = self.sent
        return True

    def _next_back(self, now):
        for lane in list(self.lanes):
            make, every, gen, at = lane
            if gen is None:
                if now < at:
                    continue
                gen, lane[2], lane[3] = make(), None, now + every
                lane[2] = gen
            try:
                x = next(gen)
            except StopIteration:
                lane[2] = None
                continue
            except Exception as e:                  # noqa: BLE001 — 다음 차례에 처음부터 다시 훑는다
                lane[2] = None
                _fault(make.__name__, e)
                continue
            if x is WAIT:
                continue
            self.lanes.append(self.lanes.pop(self.lanes.index(lane)))       # 번갈아
            if x is not None and x.rel not in self.files:
                self.back, self.back_mark = x, None
            return True
        return False

    def _sweep(self):
        """지난 `SWEEP_DAYS` 의 기록 전부, 새것부터. 폴더 하나마다 None 을 낸다."""
        found, since = [], self.clock() - SWEEP_DAYS * 86400

        def take(d, rel, ends):
            """폴더 하나의 것을 담으며 세션 폴더를 낸다. 많이 보았으면 None 을 낸다."""
            names, recs = set(), []
            for n, e in enumerate(_entries(d)):
                if n % 100 == 99:
                    yield None
                try:
                    if e.name.endswith(ends) and e.is_file(follow_symlinks=False):
                        names.add(e.name)
                        at = e.stat(follow_symlinks=False).st_mtime
                        if at >= since:
                            found.append((at, e.path, f"{rel}/{e.name}"))
                            if ends[1:] and e.name.endswith(".jsonl"):
                                recs.append((at, e.name[:-6] + ".meta.json"))
                    elif not ends[1:] and _SID.fullmatch(e.name) and e.is_dir(follow_symlinks=False):
                        yield e
                except OSError:
                    continue                        # 그새 사라졌다
            # 이름표가 지워진 하위 기록 — 거울의 것을 치운다
            found.extend((at, os.path.join(d, n), f"{rel}/{n}") for at, n in recs if n not in names)
        root = transcript.projects_root()
        for p in [e.name for e in _entries(root) if e.is_dir()]:
            for e in take(os.path.join(root, p), f"projects/{p}", (".jsonl",)):
                yield None
                if e:
                    yield from (None for _ in take(os.path.join(e.path, "subagents"), f"projects/{p}/{e.name}/subagents",
                                                   (".jsonl", ".json")))
            yield None
        found.sort(reverse=True)
        for _at, path, rel in found:
            yield _Rec(path, rel) if rel.endswith(".jsonl") else _Whole(path, rel, ask=True)

    def _issues(self):
        """도는 이슈의 증거와 임시 자리. 고르기와 한도는 `consolecopy` 의 것이다."""
        cc = self.copy
        nums = {int(m[1]) for s in self.sessions.values() if (m := _ISSUE.match(s.row.get("name") or ""))}
        for n in [n for n in self.known if n not in nums]:
            del self.known[n]
        tops = {"proof": cc.showreg.PROOF_ROOT, "scratch": cc.scratch_root()}
        dirs = yield from _aside(cc._issue_dirs)
        for n in sorted(nums):
            files, skipped = yield from _aside(cc._issue_files, [(kind, d) for i, kind, d in dirs if i == n])
            known, here = self.known.setdefault(n, {}), set()
            for kind, subs in files.items():
                for sub in subs:
                    yield None
                    rel, path = f"{kind}/{sub}", os.path.join(tops[kind], sub)
                    hidden = self._hidden(sub)
                    if hidden:
                        skipped.append({"path": f"{kind}/{hidden}", "size": 0, "why": "비밀값 이름"})
                        continue
                    here.add(rel)
                    try:
                        mirror._target(rel)
                        st = _lstat(path)
                    except (OSError, ValueError):
                        continue
                    if st is None or known.get(rel) == _Whole._stamp(st):       # 링크는 거울에 안 세운다
                        continue
                    x = _Whole(path, rel, ask=rel not in known)
                    x.lately = False
                    yield x
                    if x.stamp:
                        known[rel] = x.stamp
            if skipped:
                rows = {r["path"]: r for r in skipped}                  # 폴더째 뺀 것은 한 줄이다
                data = json.dumps({"v": 1, "skipped": list(rows.values())}, ensure_ascii=False).encode()
                rel = f"scratch/i{n}/{SKIPPED}"
                here.add(rel)
                if known.get(rel) != _sha(data):
                    yield (x := _Note(data, rel))
                    if x.stamp:
                        known[rel] = _sha(data)
            for rel in [r for r in known if r not in here]:
                kind, sub = rel.split("/", 1)
                if not os.path.lexists(os.path.join(tops[kind], sub)):
                    del known[rel]
                    self._send({"feed": "drop", "f": rel}, None)
                    yield None

    def _hidden(self, sub):
        """비밀값 이름인 칸까지의 자리(폴더면 `/` 로 끝난다), 아니면 빈 글. 이슈 폴더의 이름은 안 본다."""
        parts = sub.split("/")
        for i in range(1, len(parts)):
            if self.secret(parts[i]):
                return "/".join(parts[:i + 1]) + ("/" if i + 1 < len(parts) else "")
        return ""


def _registered():
    """작은 사본에 든 등록 저장소의 `(경로, base 브랜치나 None)`. 못 읽었으면 None."""
    try:
        import tracker
        conn = tracker.connect_ro(busy=1)
        try:
            return [tuple(r) for r in conn.execute(
                "SELECT DISTINCT e.local_path, r.base FROM executor_repo e LEFT JOIN repo r ON r.key = e.repo_key"
                " WHERE e.local_path != '' ORDER BY 1")]
        finally:
            conn.close()
    except Exception as e:                          # noqa: BLE001 — 사본이 아직 없거나 문이 닫혔다
        _fault("등록 저장소", e)
        return None


class Places:
    """여기서 세션을 띄울 수 있는 폴더 — `got` 이 산 목록의 머리에 실릴 `{"repos": [...], "trust": [...]}` 이고 못 읽은 칸은 없다. 폴더는 등록 표에
    적힌 글자 그대로다. 등록 표와 `.claude.json` 은 옆 스레드만 읽는다.

    등록 표는 관제소의 문으로 읽어 기계가 밀리면 제때 안 온다. 그때는 앞에서 읽은 표(`rows`)로 폴더와 신뢰만 새로 잰다 — 비워 보내면 다음에
    잴 때까지 관제소가 이 PC 에 아무것도 못 띄운다. 띄울 저장소는 관제소가 제 등록 표로 정하니 표가 조금 묵어도 없는 저장소가 뜨지 않는다."""

    def __init__(self, registered=_registered):
        self.registered, self.rows, self.got = registered, None, {}

    def look(self):
        import repos
        rows = self.registered()
        self.rows = self.rows if rows is None else rows
        if self.rows is None:
            return {}
        here = sorted({path for path, _base in self.rows if os.path.isdir(os.path.expanduser(path))})[:mirror.PLACES_MAX]
        known = repos.trusts(None)
        return {"repos": here, **({} if known is None else {"trust": [p for p in here if repos.trusted_by(known, p)]})}

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                self.got = self.look()
            except Exception as e:                      # noqa: BLE001 — 모르는 채로 둔다
                self.got = {}
                _fault("폴더 재기", e)
            time.sleep(PLACES_SEC)


class _Tree:
    """저장소 하나의 마지막으로 읽은 것."""

    def __init__(self):
        self.marks, self.due, self.row, self.why = None, 0.0, None, ""


class Trees:
    """등록 저장소마다 ref 의 지문(`tips`)과 워크트리 목록. `start` 가 스레드 하나를 띄우고 산 목록 고리는 `take` 와 `again` 만 부른다.

    `TREES_SEC` 마다 git 없이 파일의 시각만 본다. ref 를 적으면 옆에 `.lock` 이 섰다 사라져 그 폴더의 시각이 바뀐다. 시각이 바뀌었거나
    `TREES_FULL_SEC` 이 지났을 때만 git 을 부른다. 못 읽은 저장소는 앞의 것을 두고, 처음부터 못 읽었으면 `lost` 에 까닭을 적는다."""

    def __init__(self, pc, *, clock=time.monotonic):
        self.pc, self.clock = pc, clock
        self.repos, self.repos_due = None, 0.0      # 키 → 자리
        self.all = {}                               # 키 → _Tree
        self.cond = threading.Lock()
        self.body = self.last = self.data = None    # 마지막으로 만든 것 · 보낸 적 있는 글 · 아직 안 보낸 글
        self.again_at = None

    def take(self):
        with self.cond:
            if self.again_at is not None and self.clock() >= self.again_at:
                self.data, self.again_at = self.data or self.last, None
            out, self.data = self.data, None
            self.last = out or self.last
        return out

    def again(self):
        """저쪽이 못 적었다. 쉬었다 다시 보낸다."""
        with self.cond:
            self.again_at = self.clock() + PAUSE_SEC

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                self.turn()
            except Exception as e:                  # noqa: BLE001 — 다음 차례에 다시 본다
                _fault("워크트리 목록", e)
            time.sleep(TREES_SEC)

    def turn(self):
        now = self.clock()
        if now >= self.repos_due:
            self.repos_due = now + PLACES_SEC
            with contextlib.suppress(gather.Failed):        # 작은 사본이 아직 없다 — 앞의 것을 쓴다
                self.repos = {k: r.path for k, r in gather.rows().items() if r.enabled and r.path}
        if self.repos is None:
            return
        here = {k: p for k, p in self.repos.items() if os.path.isdir(p)}
        self.all = {k: self.all.get(k) or _Tree() for k in here}
        for key, path in here.items():
            self._look(self.all[key], path, now)
        body = {"repos": {k: t.row for k, t in self.all.items() if t.row}, "lost": {k: t.why for k, t in self.all.items() if not t.row}}
        if body != self.body:
            self.body = body
            with self.cond:
                self.data = json.dumps({"at": _now(), **body}).encode()

    def _look(self, t, path, now):
        try:
            marks, fresh = self._marks(path)
            if now < t.due and (t.why or marks == t.marks):
                return
            t.row, t.why, t.due = self._read(path), "", now + TREES_FULL_SEC
            t.marks = None if fresh else marks      # 읽기 앞에서 잰 것이라 읽는 사이의 변화는 다음 차례에 걸린다
        except (OSError, gather.Failed) as e:
            if t.marks is not None or now >= t.due:
                _fault(f"워크트리 목록 {path}", e)
            t.marks, t.due, t.why = None, now + TREES_BAD_SEC, _why(e) or type(e).__name__

    def _marks(self, path):
        """→ `(파일과 폴더의 도장들, 방금 바뀌었나)`."""
        top = os.path.join(path, ".git")
        if not os.path.isdir(top):                  # 워크트리 자리이거나 bare 다
            top = gather._common(path)
        got, newest = [], 0

        def stamp(p):
            nonlocal newest
            try:
                st = os.stat(p)
            except (FileNotFoundError, NotADirectoryError):
                got.append(None)
                return False
            newest = max(newest, st.st_mtime_ns)
            got.append((st.st_mtime_ns, st.st_size, st.st_ino))
            return True
        for n in ("packed-refs", "HEAD", "reftable/tables.list"):
            stamp(os.path.join(top, n))
        left = [os.path.join(top, "refs", *d) for d in (("heads",), ("handoff",), ("wip", self.pc), ("remotes", "origin"))]
        while left:
            d = left.pop()
            if stamp(d):
                with contextlib.suppress(FileNotFoundError), os.scandir(d) as it:
                    left += sorted(e.path for e in it if e.is_dir(follow_symlinks=False))
        trees = os.path.join(top, "worktrees")
        if stamp(trees):
            for n in sorted(os.listdir(trees)):
                stamp(os.path.join(trees, n, "HEAD"))
                stamp(os.path.join(trees, n, "gitdir"))
        return got, newest >= time.time_ns() - RACY_SEC * 1e9

    def _read(self, path):
        refs = gather._git(path, "for-each-ref", "--format=%(objectname) %(refname)", "refs/heads", "refs/handoff", f"refs/wip/{self.pc}",
                           "refs/remotes/origin")
        rows = []
        for i, block in enumerate(gather._git(path, "worktree", "list", "--porcelain", "-z").split("\0\0")):
            cells = dict(x.partition(" ")[::2] for x in block.split("\0") if x)
            at = cells.get("worktree", "")
            if "bare" in cells or not at or at != at.strip() or "\n" in at:    # 빈칸으로 끝나거나 줄바꿈이 든 자리는 `codeopen` 도 못 읽는다
                continue
            head = cells.get("HEAD", "")
            rows.append({"path": at, "branch": cells.get("branch", "").removeprefix("refs/heads/"), "head": head if head.strip("0") else "",
                         "main": i == 0})
        heads = sorted({r["head"] for r in rows if r["head"]})
        when = dict(x.split()[::-1] for x in gather._git(path, "rev-list", "--no-walk", "--timestamp", *heads).splitlines()) if heads else {}
        for r in rows:
            r["ts"] = int(when.get(r["head"], 0))
        said = refs + json.dumps([[r["path"], r["branch"]] for r in rows])
        return {"tips": hashlib.sha256(said.encode("utf-8", "surrogateescape")).hexdigest(), "trees": rows}


def _why(e):
    return " ".join(str(e).split())[:WIP_WHY_MAX]


class Wip:
    """커밋 안 한 변경 떠 두기. `start` 가 스레드 하나를 띄운다. 산 목록 고리는 `see` 와 `take` 만 부르고, git 과 DB 는 스레드의
    `turn` 만 만진다. 스레드가 하나라 차례는 겹치지 않는다.

    처음에는 등록 저장소와 산 세션이 있는 저장소의 모든 워크트리를, 그 뒤에는 `WIP_SEC` 마다 산 세션의 워크트리를 뜬다
    (`WIP_FULL` 번에 한 번 무시 파일까지). 산 세션의 워크트리는 `see` 가 준 폴더가 든 것과, 아는 저장소에서 폴더 이름이 도는 이슈의
    것(`workledger.issue_of_folder`)이다. 한 번 선 폴더는 세션이 끝날 때까지 함께 뜨고, 끝난 세션과 이슈의 것은 곧바로 한 번 더 뜬다.
    없어진 워크트리의 ref 는 `WIP_PRUNE_SEC` 마다 10분 사본 배치와 같은 `wipsnap.prune` 으로 걷는다."""

    def __init__(self, pc, *, clock=time.monotonic, registered=_registered):
        import wipsnap
        self.w, self.pc, self.clock, self.registered = wipsnap, pc, clock, registered
        self.born = clock()
        self.cond = threading.Condition()
        self.live, self.news = None, False      # 산 {세션: (섰던 폴더들, 이슈)}
        self.left, self.done = set(), set()     # 끝난 세션의 폴더, 도는 세션이 없어진 이슈
        self.report = None                      # 아직 안 보낸 요약
        self.stopping, self.thread = False, None
        self.due, self.rounds, self.full_at = self.born, 0, None
        self.prune_due = self.born
        self.repos = {}                         # 아는 저장소(공용 git 폴더) → base 브랜치나 None
        self.scan, self.scanned = set(), set()  # 다 뜨기로 한 저장소, 그 몫을 쌓은 것
        self.backlog = collections.deque()      # 처음 한 번의 남은 몫 (저장소, 워크트리들)
        self.read = False                       # 작은 사본을 읽었나
        self.owed = {}                          # 다 못 선 (저장소, 워크트리) → 남은 번
        self.state, self.notes = {}, {}         # 워크트리 → {kept, error, partial, skipped}, 못 한 일 → 까닭

    # ── 산 목록 고리 ──

    def see(self, live):
        """산 세션 전부 `{세션: (폴더들, 도는 이슈 또는 None)}`."""
        with self.cond:
            was = self.live or {}
            now = {sid: (was[sid][0] | folders if sid in was else folders, issue) for sid, (folders, issue) in live.items()}
            left = {d for sid, (folders, _n) in was.items() if sid not in now for d in folders}
            done = {n for _f, n in was.values() if n} - {n for _f, n in now.values()}
            first, self.live = self.live is None, now
            self.left |= left
            self.done |= done
            if first or left or done:
                self.news = True
                self.cond.notify()

    def take(self):
        with self.cond:
            out, self.report = self.report, None
        return out

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        with self.cond:
            self.stopping = True
            self.cond.notify()
        self.w.halt(WIP_STOP_SEC)
        if self.thread:
            self.thread.join(WIP_STOP_SEC)

    # ── 스레드 ──

    def _run(self):
        self.w.sweep_temp()
        while not self.stopping:
            try:
                wait = self.turn()
            except Exception as e:                  # noqa: BLE001 — 스레드가 죽으면 다시는 안 뜬다
                _fault("떠 두기", e)
                wait = WIP_SEC
            with self.cond:
                if wait > 0 and not self.news and not self.stopping:
                    self.cond.wait(wait)

    def turn(self):
        """일 한 덩이 → 다음 덩이까지 쉴 초. 끝난 것, 때가 된 산 워크트리, 처음 한 번의 남은 몫 한 덩이 순이다. 때가 되면 앞서
        다 못 선 것부터 다시 뜬다."""
        now = self.clock()
        with self.cond:
            self.news = False
            if self.live is None and now - self.born < WIP_SEC:       # 첫 산 목록을 기다린다
                return self.born + WIP_SEC - now
            live = list((self.live or {}).values())
            left, self.left = self.left, set()
            done, self.done = self.done, set()
        due, did = now >= self.due, bool(left or done)
        if due and self.owed:
            self._retry()
        if left or done:
            self._round(self._located(left), done, True, must=True)
        if due:
            self.due, did = now + WIP_SEC, True
            full = self.rounds % WIP_FULL == 0
            self.rounds += 1
            located = self._located(set().union(*(folders for folders, _n in live)))
            self._know(located)
            self._round(located, {n for _f, n in live if n}, full, must=self.rounds == 1)
            if full:
                self.full_at = _now()
        if self.rounds and now >= self.prune_due:
            self.prune_due = now + WIP_PRUNE_SEC
            self._prune()
        self._queue()
        if self.backlog:
            self._must(*self.backlog.popleft())
            did = True
        if did:
            self._publish()
        return 0.0 if self.backlog else max(0.0, self.due - self.clock())

    def _located(self, folders):
        """폴더들 가운데 워크트리 안인 것 → `[(공용 git 폴더, 워크트리 뿌리)]`."""
        out = set()
        for path in folders:
            try:
                got = self.w.locate(path)
            except self.w.WipError as e:
                self.notes[path] = _why(e)
                continue
            self.notes.pop(path, None)
            if got:
                out.add(got)
        return sorted(out)

    def _know(self, located):
        """저장소를 익힌다. 등록 저장소와 첫 차례의 산 세션 저장소는 모든 워크트리를 한 번 뜬다. 작은 사본은 읽힐 때까지 다시 본다."""
        for common, _top in located:
            self.repos.setdefault(common, None)
            if self.rounds == 1:
                self.scan.add(common)
        if self.read:
            return
        got = self.registered()
        if got is None:
            self.notes["등록 저장소"] = "작은 사본에서 못 읽었다"
            return
        self.read = True
        self.notes.pop("등록 저장소", None)
        for path, base in got:
            for common, _top in self._located([os.path.expanduser(path)]):
                self.repos[common] = base or self.repos.get(common)
                self.scan.add(common)

    def _worktrees(self, repo):
        """워크트리 실경로들. 저장소를 못 읽으면 까닭을 적고 None."""
        try:
            got = [os.path.realpath(p) for p in self.w.worktree_paths(repo)]
        except self.w.WipError as e:
            self.notes[repo] = _why(e)
            return None
        self.notes.pop(repo, None)
        return got

    def _queue(self):
        """다 뜨기로 한 저장소의 아직 안 본 워크트리를 덩이로 쌓는다."""
        for repo in sorted(self.scan - self.scanned):
            got = self._worktrees(repo)
            if got is None:                     # 다음 차례에 다시
                continue
            self.scanned.add(repo)
            todo = [p for p in got if p not in self.state]
            n = self.w.AT_ONCE
            self.backlog.extend((repo, set(todo[i:i + n])) for i in range(0, len(todo), n))

    def _round(self, located, issues, full, *, must=False):
        repos = {}
        for common, top in located:
            repos.setdefault(common, set()).add(top)
        for common in self.repos if issues else ():
            for path in self._worktrees(common) or ():
                if workledger.issue_of_folder(path) in issues:
                    repos.setdefault(common, set()).add(path)
        for common, paths in repos.items():
            if must:
                self._must(common, paths)
            else:
                self._snap(common, paths, full)

    def _prune(self):
        for repo, base in self.repos.items():
            if self.stopping:
                return
            try:
                self.w.prune(repo, self.pc, base)
            except self.w.WipError as e:
                self.notes[repo] = _why(e)

    def _must(self, repo, paths):
        """한 번은 무시 파일까지 서야 하는 것 — 처음 훑기와 끝난 것의 마지막. 다 못 서면 빚으로 적는다."""
        for path in self._snap(repo, paths, True):
            self.owed[repo, path] = WIP_TRIES - 1

    def _retry(self):
        for (repo, path), left in list(self.owed.items()):
            if self._snap(repo, {path}, True) and left > 1:
                self.owed[repo, path] = left - 1
            else:
                del self.owed[repo, path]

    def _snap(self, repo, paths, full):
        """뜬다 → 다 못 선 워크트리들. 무시 파일까지 뜨다 진 것은 무시 파일을 빼고 한 번 더 뜬다 — 서브모듈이 든 워크트리는
        `wtloss` 가 늘 거절하는데 추적 파일의 변경은 서야 한다."""
        if self.stopping:
            return set()
        try:
            now = int(time.time())                  # 뜨기 시작한 때
            rows = self.w.snapshot_repo(repo, self.pc, only=paths, ignored=full)
            why = {r["path"]: r["error"] for r in rows if r["error"]} if full else {}
            again = {r["path"]: r for r in self.w.snapshot_repo(repo, self.pc, only=set(why), ignored=False)
                     if not r["error"]} if why else {}
        except Exception as e:                      # noqa: BLE001 — 저장소 하나가 져도 나머지를 뜬다
            self.notes[repo] = _why(e)
            return set(paths)
        self.notes.pop(repo, None)
        short = set()
        for r in rows:
            part = why[r["path"]] if r["path"] in again else ""
            r = again.get(r["path"], r)
            key = os.path.realpath(r["path"])
            old = self.state.get(key) or {"kept": False, "partial": "", "skipped": 0}
            if r["error"] or part:
                short.add(key)
            if r["error"]:                          # 옛 ref 는 그대로 서 있다
                self.state[key] = dict(old, error=_why(r["error"]))
                continue
            whole = full and not part
            skipped = len(r["skipped"])             # 무시 파일을 안 훑은 차례의 수는 적게 나온다
            self.state[key] = {"kept": bool(r["commit"]), "error": "", "at": now,
                               "partial": "" if whole else _why(part) or old["partial"],
                               "skipped": skipped if whole else max(skipped, old["skipped"])}
        return short

    def _publish(self):
        """요약 — 때와 수와 짧은 까닭, 워크트리마다 마지막으로 뜬 때(`looked`: 관제소는 이것이 없는 워크트리를 「깨끗하다」로 안 읽는다). 파일 내용은 안 싣는다."""
        for path in [p for p in self.state if not os.path.isdir(p)]:
            del self.state[path]
        for path in [p for p in self.notes if os.path.isabs(p) and not os.path.exists(p)]:
            del self.notes[path]
        errors = [{"path": p, "why": s["error"]} for p, s in sorted(self.state.items()) if s.get("error")]
        errors += [{"path": p, "why": why} for p, why in sorted(self.notes.items())]
        partial = [{"path": p, "why": s["partial"]} for p, s in sorted(self.state.items()) if s.get("partial")]
        report = {"v": 1, "at": _now(), "full_at": self.full_at, "seen": len(self.state), "partial": partial[:WIP_ERRORS],
                  "kept": sum(s["kept"] for s in self.state.values()), "failed": len(errors), "errors": errors[:WIP_ERRORS],
                  "skipped": sum(s["skipped"] for s in self.state.values()), "looked": {p: s["at"] for p, s in self.state.items() if s.get("at")}}
        with self.cond:
            self.report = json.dumps(report).encode()


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _places_for(loopback):
    return None if loopback else Places()


def _trees_for(pc, loopback):
    return None if loopback else Trees(pc)


def _wip_for(pc, loopback):
    return None if loopback else Wip(pc)


WAIT = object()                 # 옆 스레드를 기다린다 — 이번 걸음에는 더 할 것이 없다


def _aside(fn, *args):
    """오래 걸릴 수 있는 훑기를 옆 스레드에서 돌리고 그동안 `WAIT` 을 낸다 → 그 답. 원본을 읽기만 하는 것에 쓴다."""
    got = []

    def run():
        try:
            got.append((fn(*args), None))
        except Exception as e:                      # noqa: BLE001 — 부른 쪽에서 던진다
            got.append((None, e))
    t = threading.Thread(target=run, daemon=True)
    t.start()
    while True:
        t.join(ASIDE_SEC)
        if not t.is_alive():
            break
        yield WAIT
    out, err = got[0]
    if err:
        raise err
    return out


def _entries(d):
    """폴더의 `DirEntry` 들. 못 읽으면 거기서 끝난다."""
    try:
        with os.scandir(d) as it:
            yield from it
    except OSError:
        return


def _sub_names(d):
    """하위 기록과 이름표. 이름표는 없어도 든다 — 끊긴 사이에 지워졌으면 거울의 것을 치운다."""
    with os.scandir(d) as it:
        names = {e.name for e in it if e.is_file(follow_symlinks=False) and e.name.endswith((".jsonl", ".json"))}
    return sorted(names | {n[:-6] + ".meta.json" for n in names if n.endswith(".jsonl")})


def _outputs(d):
    with os.scandir(d) as it:
        return {e.name for e in it if e.name.endswith(".output") and e.is_file(follow_symlinks=False)}


def _job_file(bg, name):
    """잡 파일의 자리. 보관 자리는 안 본다 — 옮겨진 잡은 `claude agents` 에 없으니 거울에서도 치운다."""
    return os.path.join(claude_run.jobs_dir(), bg, name) if claude_run.BG_ID_RE.match(bg or "") else None


def _blocked(path):
    try:
        with open(os.open(path, _OPEN), encoding="utf-8") as f:
            return json.load(f).get("state") == "blocked"
    except (OSError, ValueError, AttributeError, RecursionError):
        return False


def _direct(sid, cwd):
    """폴더 이름으로 바로 아는 기록 자리, 없으면 None."""
    path = os.path.join(transcript.projects_root(), claudedirs.project_slug(cwd or ""), sid + ".jsonl")
    return path if os.path.isfile(path) else None


def _facts(path, prev, scan):
    """→ `(사실, 보낼 바이트)`, 못 읽었으면 None."""
    got = sessfacts.compute(path, prev, scan=scan)
    return got and (got, json.dumps(got).encode())


def _fault(what, e):
    """던진 것을 표준 오류에 한 줄 적는다 — 기록의 글은 안 적는다."""
    tb = e.__traceback__
    while tb and tb.tb_next:
        tb = tb.tb_next
    at = f"{os.path.basename(tb.tb_frame.f_code.co_filename)}:{tb.tb_lineno}" if tb else "?"
    print(f"feeder: {what}: {type(e).__name__} ({at})", file=sys.stderr, flush=True)
    return type(e).__name__


class _Pipe:
    """표준 출력. 안 막히게 쓴다 — 관이 차면 남은 몫을 들고 있고 그동안 `room()` 이 거짓이다."""

    def __init__(self, fd):
        self.fd, self.rest = fd, b""
        os.set_blocking(fd, False)

    def room(self):
        return not self.rest

    def send(self, head, data):
        self.rest = b"".join((self.rest, json.dumps(head).encode(), b"\n", data or b""))
        self.flush()

    def flush(self):
        while self.rest:
            try:
                n = os.write(self.fd, self.rest)
            except BlockingIOError:
                return
            self.rest = self.rest[n:]


def run(feeder, pipe, fd):
    """`fd` 가 닫힐 때까지 돈다."""
    buf = b""
    poll = select.poll()
    poll.register(fd, select.POLLIN)
    poll.register(pipe.fd, 0)
    while True:
        wait = feeder.step(time.monotonic())
        poll.modify(pipe.fd, 0 if pipe.room() else select.POLLOUT)
        for got, ev in poll.poll(max(0, int(wait * 1000 + 0.999))):
            if got == pipe.fd:
                if ev & (select.POLLERR | select.POLLHUP | select.POLLNVAL):
                    return
                pipe.flush()
                continue
            data = os.read(fd, 1 << 16)
            if not data:
                return
            *lines, buf = (buf + data).split(b"\n")
            for line in lines:
                try:
                    msg = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(msg, dict):
                    feeder.hear(msg, time.monotonic())


def main(argv=None):
    ap = argparse.ArgumentParser(description="세션 파일을 관제소 PC 로 올려 보낸다 — `pcagent link` 가 띄운다")
    ap.add_argument("--pc", required=True)
    ap.add_argument("--loopback", action="store_true", help="이 PC 가 관제소 PC 다 — 지난 기록과 증거는 안 보낸다")
    a = ap.parse_args(argv)
    out = os.dup(1)
    os.dup2(2, 1)                   # 딴 모듈의 print 가 말 사이에 끼지 않게
    pipe = _Pipe(out)
    wip, places, trees = _wip_for(a.pc, a.loopback), _places_for(a.loopback), _trees_for(a.pc, a.loopback)
    try:
        feeder = Feeder(a.pc, pipe, loopback=a.loopback, wip=wip, places=places, trees=trees)
        if places:
            places.start()
        if trees:
            trees.start()
        if wip:
            wip.start()
        run(feeder, pipe, 0)
    except BrokenPipeError:
        pass
    finally:
        if wip:
            wip.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
