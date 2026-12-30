"""자주 여는 화면 미리 짓기 — 콘솔 쪽 저장소·판정·짓기 프로세스 관리(이슈 #20060 판 3 작업 5, 설계 2.4).

콘솔은 파이썬 프로세스 하나라 같은 안에서 미리 지으면 화면 요청과 CPU 를 다툰다. 그래서 그리기는 짓기 프로세스
(`prebuild_worker.py`) 하나가 맡고, 이 모듈은 콘솔 안에서 그 결과를 들고 「그대로 낼까, 내고 다시 지을까, 지어야 하나」를
가른다. 프로젝트 모듈을 import 하지 않는다 — 콘솔에 닿는 일(ctx 짓기, 직접 그리기, 캐시 갱신 걸기)은 모두 부르는 쪽이
함수로 넣는다(`Manager` 의 손잡이). 그래서 시험이 가짜 짓기 프로세스·가짜 시계로 잰다.

- 판정(`decide`) — 열쇠 `(앱 경로, 사외 접두 | None, 꼴, 범위)`(꼴은 크롬 켬·패널·칸, 범위는 보는 저장소)의 지어 둔 것(`Entry`)과 지금 값을 견준다.
  - `build`: 없다, 또는 번호(`state`)를 모르거나 아래 「먼저 내기」 말고 다르다 — 옛 것을 내지 않는다. 답하기·상태 바꾸기 뒤 첫 GET 이 여기로 온다.
    세션 목록을 지을 때는 들고 있었는데 지금 비었으면(띄우기·끄기 직후 `invalidate_agents`) 이것도 `build` 다 — 지금 라우트는
    그때 기다려 새로 묻는다.
  - `serve_rebuild`: **먼저 내기**(이슈 #20669) — 다른 것이 DB 번호와 신선도 번호뿐이고 지은 지 `first` 초(설정 `prebuild.first_s`)가 안 됐다.
    또는 DB 는 같은데 세션 목록 캐시 시각이 다르다(무효화 세대는 콘솔이 `state` 에 넣어 `build` 로 간다), 60초가
    지났다, 읽은 캐시의 신선 기한이 지났다, 지을 때 갱신을 못 건 낡은 캐시가 있었다 — 지어 둔 것을 내고 뒤에서 다시 짓는다(지금도 세션 상태는 10초 캐시의 옛 값을 먼저 낸다).
  - `serve`: 모두 맞다.
  지은 지 `HARD_AGE_S`(10분)가 넘은 것은 DB 가 같아도 `build` 다 — 다시 짓기는 사람이 10분 안에 연 때만 돌아, 쉬다 돌아온 첫
  화면이 묵은 상대 시각·감시 스냅숏으로 서지 않게(설계 2.4 의 표에 더한 것).
  `state` 는 부르는 쪽이 짓는다(`State`) — 콘솔은 DB 번호 `changes.dv_key()`, 캐시 무효화 회차 `cache.epoch()`, 토큰·셸 값 지문,
  화면 신선도 번호 `changes.stamp()`, 상세·`/merge` 는 세션 목록 무효화 세대, 상세는 그 이슈의 것의 지문이다. 겹침(`Flights`)도 이 값으로 붙는다.
- 먼저 내기가 옛 상태를 세우지 않게 막는 것(이슈 #20669) — DB 에 오는 쓰기의 열에 일곱은 화면과 상관없는 심박이라, 번호만 보고 버리면
  지어 둔 것이 거의 못 나간다. 그래서 번호만 다르면 내되 셋을 지킨다.
  1. **사람이 누른 뒤에는 새로 짓는다** — 콘솔이 브라우저의 POST 앞뒤로 `press_begin`·`press_end` 를 부르고, 둘 다 누름 세대(`_press`)를
     올린다. 판은 짓기 프로세스를 부르기 직전의 세대를 들고(`Entry.press`), 지금 세대와 같고 처리 중인 누름이 없을 때만 먼저 나간다. 시각이
     아니라 세대라 시계가 뒤로 가도, 저장 전의 DB 를 읽은 판이 저장 뒤에 나가지 않는다.
  2. **상세는 그 이슈의 것이 바뀌면 새로 짓는다** — `State.own` 이 다르면 `build` 다(콘솔 `_pb_own`).
  3. **같은 옛 판을 같은 신선도 번호에 두 번 내지 않는다**(`_claim`) — 화면이 스스로 다시 받을 때 같은 옛 판을 받는 고리를 끊는다.
  스스로 고치는 길이 없는 화면은 `State.first` 를 거짓으로 준다(기술지원 창).
- 저장소(`Store`) — 본문 24건·합 16MB, 넘치면 가장 오래 안 낸 것부터 버린다. 메모리에만 둔다(쓰기 토큰이 실린 화면이다).
- 겹침(`Flights`) — 같은 열쇠·같은 DB 번호를 겹쳐 지으면 한 번만 짓고 나눠 준다. 다른 번호로 짓는 중이면 기다려 받아도 못
  쓰니 따로 짓는다. 요청이 뒤에서 다시 짓기(낮은 차례)에 붙으면 자기 차례 한도(`GATE_WAIT_S`)만 기다리고 직접 그린다 — 낮은
  차례는 요청 짓기가 줄을 서면 끝없이 밀린다.
- 차례(`Gate`) — 짓기 프로세스는 하나다. 요청이 낸 짓기가 뒤에서 다시 짓기보다 먼저 들어간다.
- 화면이 아닌 부탁(`Manager.ask`, 이슈 #20115) — 메뉴의 이슈 수처럼 본문을 안 짓는 셈 하나를 같은 프로세스에 낮은 차례로 맡긴다.
- 짓기 프로세스(`Proc`) — 첫 틀의 지문이 콘솔 것과 다르면 짓기를 끈다(배포 도중 다른 판이 떴다). 답이 `CALL_TIMEOUT_S` 안에
  없거나 죽으면 죽이고 그 요청은 직접 그린다. 다시 띄우기는 관리 스레드가 하고, 잇달아 죽으면 1·2·4…60초 쉰다. 짓기마다
  `/proc/<pid>/statm` 의 RSS 가 `RSS_LIMIT` 를 넘으면 다시 띄운다 — 첫 번은 바로, 잇달아 넘으면 1·2·4…초 쉬고,
  `RSS_RESTART_MAX` 번 잇달으면 끈다. 짓기 수·짓는 시간·프로세스 CPU 를 센다(`Manager.stats`).
  `ok: false`(miss 아님)로 실패한 열쇠는 `FAIL_SKIP_S` 동안 짓기 프로세스에 보내지 않는다(요청마다 짓기 + 직접 그리기를 치르지 않게).
- 다시 짓기(`Manager.run`) — 감시기의 「DB 바뀜」(`on_change`)을 묶어(먼저 내기를 켰으면 `first` 의 3분의 1, 껐거나 사람이 막 눌렀으면 `COALESCE_S`), 최근 `RECENT_S` 안에 사람이 대상 화면을
  연(쪽 이동 — `nav`) 때만 짓는다. 열어 둔 탭의 조각 다시 받기는 「연 때」로 치지 않는다(종일 열린 탭이 종일 짓게 하지 않게).
  대상은 그 사이 요청된 열쇠(조각 포함, 토큰 머리 요청 제외)다. `DETAIL_CAP` 을 0 보다 크게 하면 상세에 최근 본 다섯 + 손댈
  이슈(열린 결정·도는 세션, `extra` 손잡이)를 합 `DETAIL_CAP` 까지 덧붙인다 — 기본은 끈다. 다시 짓기는 낡은 캐시 갱신을 걸지
  않는다(지금도 사람이 볼 때만 건다).
- 오래 안 연 목록(`_keep_tick`, 이슈 #20853) — 위의 다시 짓기는 사람이 10분 안에 연 때만 돈다. 그래서 쉬다 돌아온 첫 목록과 배포 뒤 첫 목록은 새로
  짓기를 기다렸다. 최근 `KEEP_FOR_S` 안에 연 이슈 목록 열쇠 `KEEP_MAX` 개는 안 여는 동안에도 `keep()`(설정 `prebuild.keep_s`)의 절반마다 짓고, 지은 지
  `keep()` 안이면 번호가 달라도 먼저 낸다. 목록은 선 뒤 스스로 고치는 화면이라 된다 — 상세와 머지 화면은 하지 않는다. 먼저 내기의 규칙 셋과 `HARD_AGE_S`
  는 그대로다. 그 사이 사람이 눌렀거나 캐시를 지웠으면(그 판은 못 나간다) `KEEP_LOOK_S` 안에 다시 짓는다. 열쇠는 부르는 쪽이 파일에 남겨(`keep_save`) 콘솔이
  다시 떠도 잇는다. 짓기 프로세스가 다시 뜨면 가장 최근 열쇠를 한 번 지어 데운다 — 뜬 뒤 첫 짓기는 두세 배 걸린다.
"""
import collections
import json
import os
import select
import struct
import subprocess
import sys
import sysconfig
import threading
import time
import traceback

MAX_ITEMS = 24
MAX_BYTES = 16 << 20
MAX_AGE_S = 60.0              # 지은 지 이만큼 지나면 내고 다시 짓는다
HARD_AGE_S = 600.0            # 이만큼 지난 것은 내지 않고 짓는다 — 사람이 쉬는 동안(다시 짓기도 쉰다) 묵은 화면을 돌아온 첫 눈에 내지 않게
CALL_TIMEOUT_S = 10.0         # 짓기 프로세스 답 기한 — 넘으면 죽이고 그 요청은 직접 그린다
START_TIMEOUT_S = 60.0        # 첫 틀(지문) 기한 — 콘솔 모듈을 싣는 시간(빈 기계 1초 안팎)을 넉넉히
GATE_WAIT_S = 1.0             # 요청이 짓기 프로세스 차례를 기다리는 한도 — 다른 짓기가 오래 걸리면 직접 그린다
ASK_WAIT_S = 3.0              # 화면이 아닌 부탁이 차례를 기다리는 한도 — 화면 짓기가 이어지면 물러서고 다음에 다시 온다
# GIL 을 뺀 파이썬은 같은 화면을 짓고도 약 1.2배를 쓴다(178MB → 215MB, 이슈 #20670) — 한도를 그대로 두면 하루에 189번 다시 떴다
# 푼 캐시 파일을 쥐는 몫(`cache.KEEP_MAX`, 이슈 #20673) 40MB 를 더했다 — 화면 90번을 이어 지으면 가운데 값이 249MB 에서 280MB 로 는다
# 목록과 상세를 번갈아 이어 지으면 250~420MB 를 오르내린다(12-30, 이슈 #20853) — 쌓이는 객체가 아니라 할당기가 쥔 몫이다. 352MB 로는 하루 38번 다시 떴고 그때마다
# 다음 짓기가 두세 배 걸렸다
def rss_limit():
    return (448 if sysconfig.get_config_var("Py_GIL_DISABLED") else 290) << 20


RSS_LIMIT = rss_limit()
RECENT_S = 600.0              # 사람이 대상 화면을 연 지 이 안이어야 뒤에서 다시 짓는다
COALESCE_S = 1.0              # 「DB 바뀜」을 묶는 시간 — 먼저 내기를 껐을 때와 사람이 누른 뒤
FIRST_WAVES = 3               # 먼저 내기를 켰으면 그 시간을 이만큼 나눈 간격으로 다시 짓는다(60초면 20초) — 판이 낼 수 있는 나이를 넘기 전에 새것이 선다
KEEP_MAX = 3                  # 안 여는 동안에도 지어 두는 목록 열쇠 — 데스크톱·폰·사외 길이면 셋이다
KEEP_FOR_S = 3 * 86400.0      # 연 지 이만큼 지난 열쇠는 그만 짓는다
KEEP_LOOK_S = 30.0            # 지어 둔 목록이 아직 나갈 수 있는 판인지 보는 간격 — 못 짓는 열쇠를 다시 해 보는 간격이기도 하다
KEEP_SAVE_S = 3600.0          # 같은 열쇠의 연 때를 다시 적는 간격
DETAIL_CAP = 0                # 다시 짓는 상세 열쇠 합 — 0(기본)이면 최근 `RECENT_S` 안에 요청된 열쇠만 짓는다. 늘리면 최근 본
                              # 상세(나이 무관)·손댈 이슈를 덧붙인다 — 계획의 CPU 예산(「최근 요청된 열쇠만이 기본」) 밖이라 기본은 끈다
DETAIL_RECENT = 5             # 최근 본 상세(나이 무관) 몇 개를 늘 짓나
AFTER_WAIT_S = 30.0           # 낡은 캐시 갱신이 끝나기를 기다려 다시 짓는 한도
WARM_GAP_S = 60.0             # 수집 함수를 모르는 캐시를 콘솔이 직접 그려 데우는 간격(열쇠마다)
BACKOFF_MAX_S = 60.0
RSS_RESTART_MAX = 5           # RSS 상한으로 잇달아 이만큼 다시 띄우면 끈다(띄우자마자 넘는 판 — 띄우기·짓기·죽이기 고리를 멈춘다)
FAIL_SKIP_S = 60.0            # `ok: false`(miss 아님)로 실패한 열쇠는 이만큼 짓기 프로세스에 보내지 않고 직접 그린다
STATS_LOG_S = 600.0
MAX_FRAME = 64 << 20

SERVE, SERVE_REBUILD, BUILD = "serve", "serve_rebuild", "build"

_LEN = struct.Struct(">I")


# ── 판정 ──────────────────────────────────────────────────────────────────────────────────────────

class State(collections.namedtuple("State", "dv epoch sig stamp gen fails own first")):
    """지어 둔 것이 지금 것인지 견주는 번호 묶음(콘솔 `_pb_state` 가 짓는다). `dv` DB 번호, `epoch` 캐시 무효화 회차, `sig` 토큰·셸·등록 판
    지문, `stamp` 화면 신선도 번호, `gen` 세션 목록 무효화 세대, `fails` 갱신이 실패 중인 캐시, `own` 그 화면만의 값(상세는 그 이슈의 것의
    지문, `/field` 는 오늘), `first` 먼저 내도 되는 화면인가."""
    __slots__ = ()

    def only_moved(self, other):
        """`other` 와 다른 것이 DB 번호와 신선도 번호뿐이고, 먼저 내도 되는 화면인가."""
        return self.first and isinstance(other, State) and self._replace(dv=None, stamp=None) == other._replace(dv=None, stamp=None)


class Entry:
    """지어 둔 본문 하나. `due` 는 읽은 캐시 이름 → 신선 기한(시계 값), `stale` 은 지을 때 이미 낡아 갱신을 못 건 이름, `press` 는 짓기
    직전의 누름 세대, `shown` 은 뒤진 채 먼저 낸 마지막 신선도 번호(`Manager._claim` 이 잠금 안에서 고친다)."""
    __slots__ = ("code", "body", "size", "state", "agents", "built_at", "due", "stale", "press", "shown")

    def __init__(self, code, body, state, agents, built_at, *, due=None, stale=(), press=0):
        self.code, self.body, self.state, self.agents, self.built_at = code, body, state, agents, built_at
        self.size = len(body.encode("utf-8")) if isinstance(body, str) else len(body)
        self.due = dict(due or {})
        self.stale = tuple(stale)
        self.press, self.shown = press, None

    def expired(self, now):
        """지금 낡은 캐시 이름 — 지을 때 낡았던 것과 신선 기한이 지난 것."""
        return set(self.stale) | {n for n, t in self.due.items() if t <= now}


def decide(entry, state, agents_gen, now, *, max_age=MAX_AGE_S, hard_age=HARD_AGE_S, first=0.0, press=None):
    """`serve` / `serve_rebuild` / `build`(모듈 머리말 「판정」). `state` 는 부르는 쪽의 번호 묶음(콘솔은 `State`, None 이면 모른다),
    `agents_gen` 은 세션 목록 세대(None 이면 비었다 — 세션 목록을 안 읽는 화면은 늘 같은 값을 준다). `first` 는 먼저 내기 시간(초, 0 이면
    끔), `press` 는 지금 누름 세대(None 이면 처리 중인 누름이 있거나 모른다 — 먼저 내지 않는다)."""
    if entry is None or state is None or now - entry.built_at >= hard_age:
        return BUILD
    if entry.agents is not None and agents_gen is None:
        return BUILD
    if entry.state != state:
        if (0 <= now - entry.built_at < first and press is not None and entry.press == press
                and isinstance(state, State) and state.only_moved(entry.state)):
            return SERVE_REBUILD
        return BUILD
    if (entry.agents != agents_gen or not 0 <= now - entry.built_at < max_age
            or entry.stale or any(t <= now for t in entry.due.values())):
        return SERVE_REBUILD
    return SERVE


# ── 저장소 ────────────────────────────────────────────────────────────────────────────────────────

class Store:
    """열쇠 → `Entry`. 차례는 「마지막으로 낸 때」다 — 새 열쇠는 맨 뒤에 들고, 있는 열쇠를 다시 지으면 자리를 지킨다(뒤에서
    다시 짓기가 안 보는 화면을 살려 두지 않게). 넘치면 맨 앞부터 버린다. 상한보다 큰 본문 하나는 두지 않는다."""

    def __init__(self, max_items=MAX_ITEMS, max_bytes=MAX_BYTES):
        self.max_items, self.max_bytes = max_items, max_bytes
        self._d = collections.OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            return self._d.get(key)

    def touch(self, key):
        """낸 열쇠를 맨 뒤로."""
        with self._lock:
            if key in self._d:
                self._d.move_to_end(key)

    def put(self, key, entry):
        """두었으면 True. 상한보다 큰 본문은 두지 않고 그 열쇠의 옛 것도 지운다(옛 것을 남기면 낡은 본문이 산다)."""
        with self._lock:
            old = self._d.pop(key, None) if entry.size > self.max_bytes else None
            if old is not None:
                self._bytes -= old.size
            if entry.size > self.max_bytes:
                return False
            if key in self._d:
                self._bytes -= self._d[key].size
                self._d[key] = entry            # 자리는 그대로
            else:
                self._d[key] = entry
            self._bytes += entry.size
            while len(self._d) > self.max_items or self._bytes > self.max_bytes:
                _k, gone = self._d.popitem(last=False)
                self._bytes -= gone.size
            return key in self._d

    def drop(self, key):
        with self._lock:
            gone = self._d.pop(key, None)
            if gone is not None:
                self._bytes -= gone.size

    def clear(self):
        with self._lock:
            self._d.clear()
            self._bytes = 0

    def keys(self):
        with self._lock:
            return list(self._d)

    def __len__(self):
        with self._lock:
            return len(self._d)

    @property
    def nbytes(self):
        with self._lock:
            return self._bytes


# ── 겹침·차례 ─────────────────────────────────────────────────────────────────────────────────────

class _Flight:
    __slots__ = ("state", "done", "result", "hi")

    def __init__(self, state, hi=True):
        self.state, self.done, self.result, self.hi = state, threading.Event(), None, hi


class Flights:
    """열쇠마다 짓는 중인 것 하나. 같은 `state` 로 겹친 부름은 그 결과를 기다려 받는다."""

    def __init__(self):
        self._lock = threading.Lock()
        self._f = {}

    def run(self, key, state, fn, timeout=None, *, hi=True, lo_wait=None):
        """`hi` 는 부르는 쪽 차례(요청 = 참). 요청이 낮은 차례 짓기에 붙으면 `lo_wait` 만 기다린다(None 이면 `timeout`)."""
        with self._lock:
            f = self._f.get(key)
            if f is not None and f.state == state:
                lead, mine = False, f
            elif f is None:
                lead, mine = True, _Flight(state, hi)
                self._f[key] = mine
            else:
                lead, mine = True, None         # 다른 번호로 짓는 중 — 따로 짓는다(자리는 그 짓기 몫으로 둔다)
        if not lead:
            if hi and not mine.hi and lo_wait is not None:
                timeout = lo_wait if timeout is None else min(timeout, lo_wait)
            return mine.result if mine.done.wait(timeout) else None
        result = None
        try:
            result = fn()
            return result
        finally:
            if mine is not None:
                mine.result = result
                with self._lock:
                    if self._f.get(key) is mine:
                        del self._f[key]
                mine.done.set()


class Gate:
    """짓기 프로세스 차례 — 한 번에 하나. 요청 몫(`hi`)이 기다리는 동안 뒤 몫은 들어가지 못한다."""

    def __init__(self):
        self._cv = threading.Condition()
        self._busy = False
        self._hi = 0

    def acquire(self, hi, timeout=None):
        with self._cv:
            if hi:
                self._hi += 1
                try:
                    ok = self._cv.wait_for(lambda: not self._busy, timeout)
                finally:
                    self._hi -= 1
            else:
                ok = self._cv.wait_for(lambda: not self._busy and not self._hi, timeout)
            if ok:
                self._busy = True
            return ok

    def release(self):
        with self._cv:
            self._busy = False
            self._cv.notify_all()


# ── 짓기 프로세스 ─────────────────────────────────────────────────────────────────────────────────

def proc_rss(pid):
    """RSS 바이트(`/proc/<pid>/statm` 둘째 칸) — 못 읽으면 None."""
    try:
        with open(f"/proc/{pid}/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return None


def proc_cpu(pid):
    """누적 CPU 초(`/proc/<pid>/stat` 의 utime+stime) — 못 읽으면 None."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            tail = f.read().rpartition(")")[2].split()
        return (int(tail[11]) + int(tail[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None


class Proc:
    """짓기 프로세스 하나와 틀 주고받기. `call` 은 `Gate` 를 쥔 쪽만 부른다. `start` 는 관리 스레드만 부른다.

    `spawn()` 은 Popen 꼴(`stdin`·`stdout` 파이프, `pid`, `poll`, `kill`, `wait`)을 돌려준다 — 시험이 가짜를 넣는다."""

    def __init__(self, spawn, fp, *, timeout=CALL_TIMEOUT_S, start_timeout=START_TIMEOUT_S, rss_limit=RSS_LIMIT,
                 rss=proc_rss, cpu=proc_cpu, log=None, max_frame=MAX_FRAME):
        self._spawn, self.fp = spawn, fp
        self.timeout, self.start_timeout, self.rss_limit = timeout, start_timeout, rss_limit
        self._rss, self._cpu = rss, cpu
        self._log = log or (lambda msg: print(f"[prebuild] {msg}", file=sys.stderr, flush=True))
        self.max_frame = max_frame
        self.p = None
        self.disabled = None            # 끈 사유 — 지문이 다르다
        self._fails = 0
        self._rss_run = 0               # RSS 상한으로 잇달아 다시 띄운 수(상한 안의 짓기가 끼면 0)
        self._next_at = 0.0             # monotonic — 이 뒤에 다시 띄운다
        self._lock = threading.Lock()
        self.stats = {"spawns": 0, "timeouts": 0, "deaths": 0, "rss_restarts": 0, "cpu_gone_s": 0.0, "rss": None}

    # 상태
    def ready(self):
        p = self.p
        return p is not None and p.poll() is None and self.disabled is None

    def due(self, mono=None):
        """다시 띄울 때가 됐나(관리 스레드가 본다)."""
        mono = time.monotonic() if mono is None else mono
        return self.disabled is None and not self.ready() and mono >= self._next_at

    def cpu_s(self):
        """지금 프로세스와 앞서 죽인 프로세스들의 누적 CPU 초."""
        p = self.p
        now = self._cpu(p.pid) if p is not None else None
        return self.stats["cpu_gone_s"] + (now or 0.0)

    # 띄우기·죽이기
    def start(self):
        """띄우고 첫 틀(지문)을 견준다. 다르면 끈다(다시 띄우지 않는다). 띄우기·첫 틀 실패는 쉬었다 다시."""
        with self._lock:
            if self.disabled is not None or self.ready():
                return self.ready()
            if self.p is not None:
                self._reap(backoff=True)
            try:
                p = self._spawn()
            except OSError as e:
                self._log(f"짓기 프로세스를 못 띄웠다: {e}")
                self._backoff()
                return False
            self.stats["spawns"] += 1
            # 첫 틀을 받기 전에는 `self.p` 에 두지 않는다 — 그동안 `ready()` 가 거짓이라 요청은 기다리지 않고 직접 그린다
            try:
                first = self._read(p, time.monotonic() + self.start_timeout)
            except (TimeoutError, EOFError, ValueError, OSError) as e:
                self._log(f"짓기 프로세스 첫 틀을 못 받았다: {type(e).__name__}: {e}")
                self.p = p
                self._reap(backoff=True)
                return False
            got = first.get("fp") if isinstance(first, dict) else None
            self.p = p
            if got != self.fp:
                self.disabled = f"지문이 다르다 — 콘솔 {self.fp!r}, 짓기 {got!r}"
                self._log(f"미리 짓기를 끈다: {self.disabled}")
                self._reap(backoff=False)
                return False
            return True

    def _backoff(self):
        self._fails += 1
        self._next_at = time.monotonic() + min(BACKOFF_MAX_S, 2.0 ** (self._fails - 1))

    def _reap(self, *, backoff):
        """지금 프로세스를 죽이고 거둔다. CPU 는 죽이기 전에 재 둔다(/proc 가 사라진다)."""
        p, self.p = self.p, None
        if p is None:
            return
        cpu = self._cpu(p.pid)
        if cpu:
            self.stats["cpu_gone_s"] += cpu
        try:
            if p.poll() is None:
                p.kill()
            p.wait(5)
        except Exception:  # noqa: BLE001 — 거두기 실패는 다시 띄우기를 막지 않는다
            pass
        for f in (getattr(p, "stdin", None), getattr(p, "stdout", None)):
            try:
                if f is not None:
                    f.close()
            except OSError:
                pass
        if backoff:
            self._backoff()
        else:
            self._next_at = 0.0

    def close(self):
        with self._lock:
            self._reap(backoff=False)

    # 주고받기
    def call(self, obj):
        """요청 하나 → 답 dict, 실패면 None(부르는 쪽이 직접 그린다). 시간 초과·죽음은 프로세스를 거둔다(관리 스레드가 다시 띄운다).
        답의 지문이 다르면 끈다. 짓기 뒤 RSS 가 상한을 넘으면 거둔다(다음 띄우기는 쉬지 않는다)."""
        with self._lock:
            if not self.ready():
                return None
            p = self.p
            try:
                data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                p.stdin.write(_LEN.pack(len(data)) + data)
                p.stdin.flush()
                reply = self._read(p, time.monotonic() + self.timeout)
            except TimeoutError:
                self.stats["timeouts"] += 1
                self._log(f"짓기 프로세스가 {self.timeout:g}초 안에 답하지 않았다 — 거두고 다시 띄운다")
                self._reap(backoff=True)        # 잇달아 걸리면 쉬었다 띄운다 — 걸릴 때마다 요청 하나가 기한만큼 기다린다
                return None
            except (EOFError, ValueError, OSError) as e:
                self.stats["deaths"] += 1
                self._log(f"짓기 프로세스와 주고받기 실패: {type(e).__name__}: {e}")
                self._reap(backoff=True)
                return None
            self._fails = 0
            if not isinstance(reply, dict):
                return None
            if reply.get("fp") != self.fp:
                self.disabled = f"답의 지문이 다르다 — 콘솔 {self.fp!r}, 짓기 {reply.get('fp')!r}"
                self._log(f"미리 짓기를 끈다: {self.disabled}")
                self._reap(backoff=False)
                return None
            rss = self._rss(p.pid)
            self.stats["rss"] = rss
            if rss is not None and rss > self.rss_limit:
                self.stats["rss_restarts"] += 1
                self._rss_run += 1
                if self._rss_run >= RSS_RESTART_MAX:
                    self.disabled = f"RSS 상한({self.rss_limit >> 20}MB)을 {self._rss_run}번 잇달아 넘었다"
                    self._log(f"미리 짓기를 끈다: {self.disabled}")
                    self._reap(backoff=False)
                    return reply
                self._log(f"짓기 프로세스 RSS {rss >> 20}MB — 다시 띄운다")
                self._reap(backoff=False)       # 첫 번은 바로, 잇달으면 1·2·4…초 쉬었다(띄우기·짓기·죽이기 고리를 늦춘다)
                if self._rss_run > 1:
                    self._next_at = time.monotonic() + min(BACKOFF_MAX_S, 2.0 ** (self._rss_run - 2))
            elif rss is not None:
                self._rss_run = 0
            return reply

    def _read(self, p, deadline):
        head = self._read_n(p, _LEN.size, deadline)
        (n,) = _LEN.unpack(head)
        if n > self.max_frame:
            raise ValueError(f"틀이 너무 크다: {n}")
        return json.loads(self._read_n(p, n, deadline))

    @staticmethod
    def _read_n(p, n, deadline):
        fd = p.stdout.fileno()
        buf = bytearray()
        while len(buf) < n:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("기한 지남")
            r, _w, _x = select.select([fd], [], [], left)
            if not r:
                raise TimeoutError("기한 지남")
            chunk = os.read(fd, n - len(buf))
            if not chunk:
                raise EOFError("짓기 프로세스가 닫았다")
            buf += chunk
        return bytes(buf)


def spawner(argv, *, cwd=None, env=None):
    """`Proc` 의 `spawn` — 표준입출력은 파이프, 표준오류는 콘솔 것을 물려받는다(저널에 같이 남는다)."""
    def spawn():
        return subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=cwd, env=env, close_fds=True)
    return spawn


# ── 관리 ──────────────────────────────────────────────────────────────────────────────────────────

class Manager:
    """저장소·판정·짓기 프로세스를 묶는다. 손잡이(모두 부르는 쪽이 넣는다):

    - `snapshot(key)` → (ctx, state, agents_gen) — 요청 밖 지금 값(뒤에서 다시 짓기 몫).
    - `direct(key, ctx)` → (code, body) — 콘솔이 직접 그린다(예외는 그대로 올린다).
    - `ready(key, ctx)` → 그 ctx 로 지어도 되나(상세·`/merge` 는 세션 목록이 있어야 한다).
    - `kick(names)` → 갱신을 건 뒤 수집 함수를 몰라 못 건 이름들.
    - `busy(names)` → 그 이름들 가운데 갱신 중인 것이 있나.
    - `warm(key, done)` → 콘솔이 요청 밖에서 그 화면을 한 번 그려 캐시 갱신을 걸게 한다(수집 함수를 모를 때). 끝나면 `done()`.
    - `kind(key)` → 갈래 이름(`detail` 이면 상세).
    - `extra()` → 손댈 이슈 번호들(열린 결정·도는 세션) — 상세 열쇠로 지어 둔다.
    - `detail_key(iid, like)` → 그 이슈 상세 열쇠(`like` 는 최근 상세 열쇠 — 접두·꼴을 빌린다, 없으면 None).
    - `first()` → 먼저 내기 시간(초, 0 이면 끔). 요청마다·관리 스레드 바퀴마다 부르니 가벼워야 한다.
    - `keep()` → 오래 안 연 목록을 먼저 낼 나이(초, 0 이면 끔). 먼저 내기가 꺼졌으면 이것도 꺼진 것이다. `kept` 는 앞 콘솔이 남긴 `[(열쇠, 연 때)…]`,
      `keep_save([(열쇠, 연 때)…])` 는 그것을 적는다.
    """

    def __init__(self, proc, *, snapshot, direct, ready, kick=None, busy=None, warm=None, kind=None, extra=None,
                 detail_key=None, store=None, clock=time.time, log=None, coalesce=COALESCE_S, recent=RECENT_S,
                 detail_cap=DETAIL_CAP, gate_wait=GATE_WAIT_S, first=None, keep=None, kept=(), keep_save=None):
        self.proc = proc
        self.snapshot, self.direct, self.ready = snapshot, direct, ready
        self.kick = kick or (lambda names: [])
        self.busy = busy or (lambda names: False)
        self.warm = warm
        self.kind = kind or (lambda key: None)
        self.extra = extra or (lambda: [])
        self.detail_key = detail_key
        self.store = store if store is not None else Store()
        self.clock = clock
        self._log = log or (lambda msg: print(f"[prebuild] {msg}", file=sys.stderr, flush=True))
        self.coalesce, self.recent, self.detail_cap, self.gate_wait = coalesce, recent, detail_cap, gate_wait
        self._gap = coalesce            # 지금 묶는 시간 — 관리 스레드가 바퀴마다 다시 잰다
        self.first = first or (lambda: 0.0)
        self.keep = keep or (lambda: 0.0)
        self._keep_save = keep_save or (lambda rows: None)
        self._kept = collections.OrderedDict(sorted(kept, key=lambda x: x[1])[-KEEP_MAX:])     # 목록 열쇠 → 연 때(오래된 것부터), `_cv` 로 지킨다
        self._kept_saved = dict(self._kept)
        self._keep_look = {}            # 목록 열쇠 → 다음에 볼 때(관리 스레드만)
        self._cold = False              # 짓기 프로세스가 막 (다시) 떴다 — 관리 스레드만
        self.flights, self.gate = Flights(), Gate()
        self.off = None
        self._plock = threading.Lock()  # 누름 세대와 판의 `shown` — 요청 스레드들이 함께 읽고 쓴다
        self._press = 0                 # 누름 세대 — 누름이 시작하고 끝날 때마다 오른다
        self._pressing = 0              # 처리 중인 누름 수
        self._cv = threading.Condition()
        self._dirty = None              # 「DB 바뀜」 첫 시각(묶는 중)
        self._hurry = None              # 사람이 누른 것이 끝난 첫 시각 — 지어 둔 것이 모두 못 나가게 됐으니 `coalesce` 뒤에 짓는다
        self._seen = collections.OrderedDict()    # 열쇠 → 사람이 마지막으로 연 시각(오래된 것부터)
        self._q = collections.OrderedDict()       # 열쇠 → [이 뒤에(시계), 기다릴 캐시 이름, 처음 넣은 때]
        self._warmed = {}
        self._nav_at = None             # 사람이 마지막으로 대상 화면을 연(쪽 이동) 때
        self._thread = None
        self._n = collections.Counter()   # 재는 값 — 요청 스레드·관리 스레드가 함께 올린다(`_inc`, `_nlock`)
        self._nlock = threading.Lock()
        self._build_s = 0.0
        self._failed = {}               # 열쇠 → `ok: false` 로 실패한 시계 값(`FAIL_SKIP_S` 동안 짓지 않는다)
        self._logged_at = clock()

    # 요청 쪽
    def get(self, key, ctx, state, agents_gen, *, human=True, nav=True):
        """요청 하나의 (code, body). `human` 은 토큰 머리 없는 요청(대상 열쇠로 적는다), `nav` 는 쪽 이동(다시 짓기를 깨운다).
        직접 그리기의 예외는 그대로 올린다(라우트가 실패 화면으로 접는다)."""
        now = self.clock()
        if human:
            self._touch(key, now)
            if nav:
                self._nav_at = now
                self._keep_note(key, now)
        if self.off is not None or self.proc.disabled is not None:
            self._disable(self.proc.disabled or self.off)
            self._inc("direct")
            return self.direct(key, ctx)
        entry = self.store.get(key)
        # 먼저 내기는 쪽 이동에만 — 머지 화면의 30초 갱신처럼 화면이 스스로 다시 받는 것(fetch)에 옛 판을 내면 늘 한 박자 늦은 것을 받는다
        d = decide(entry, state, agents_gen, now, first=self._first_of(key) if nav else 0.0, press=self._press_now())
        moved = d != BUILD and entry.state != state
        if moved and not self._claim(entry, state):
            d = BUILD
        if d != BUILD:
            self._inc(d)
            if moved:
                self._inc("first")
            self.store.touch(key)
            self._after_serve(key, entry, now, rebuild=d == SERVE_REBUILD, human=human)
            return entry.code, entry.body
        if state is None or not self.proc.ready() or not self.ready(key, ctx) or self._failing(key, now):
            self._inc("direct")
            return self.direct(key, ctx)
        entry = self.flights.run(key, state, lambda: self._build(key, ctx, state, agents_gen, now, hi=True),
                                 timeout=self.proc.timeout + self.gate_wait, hi=True, lo_wait=self.gate_wait)
        if entry is None:
            self._inc("direct")
            return self.direct(key, ctx)
        self._inc("build_req")
        self._after_serve(key, entry, now, rebuild=False, human=human)
        return entry.code, entry.body

    # 오래 안 연 목록
    def _keep_s(self):
        """오래 안 연 목록을 먼저 낼 나이(초) — 먼저 내기를 껐으면 0."""
        return min(float(self.keep()), HARD_AGE_S) if self.first() > 0 else 0.0

    def _first_of(self, key):
        first = self.first()
        return max(first, self._keep_s()) if first > 0 and self.kind(key) == "issues" else first

    def _keep_note(self, key, now):
        """사람이 목록을 열었다 — 지어 둘 열쇠로 적고, 새 열쇠거나 적은 지 오래면 파일에도 남긴다."""
        if self.kind(key) != "issues":
            return
        with self._cv:
            self._kept.pop(key, None)
            self._kept[key] = now
            while len(self._kept) > KEEP_MAX:
                self._kept.popitem(last=False)
            if set(self._kept) == set(self._kept_saved) and now - self._kept_saved[key] < KEEP_SAVE_S:
                return
            self._kept_saved = dict(self._kept)
            rows = list(self._kept.items())
        try:
            self._keep_save(rows)
        except Exception:  # noqa: BLE001 — 못 적어도 화면은 나간다. 콘솔이 다시 뜬 뒤 첫 목록만 기다린다
            traceback.print_exc()

    def _keep_tick(self, now):
        """지어 둔 목록이 나갈 수 있는 판인지 보고 아니면 짓는다. 하나 지었으면 True."""
        keep = self._keep_s()
        if keep <= 0:
            return False
        with self._cv:
            for k in [k for k, t in self._kept.items() if now - t >= KEEP_FOR_S]:
                del self._kept[k]
            keys = list(reversed(self._kept))
        self._cold = self._cold and bool(keys)
        for k in [k for k in self._keep_look if k not in keys]:
            del self._keep_look[k]
        for key in keys:
            cold = self._cold and key == keys[0]
            if not cold and now < self._keep_look.get(key, 0.0):
                continue
            self._keep_look[key] = now + KEEP_LOOK_S
            if cold:
                self._cold = False
            ctx, state, agents_gen = self.snapshot(key)
            had = self.store.get(key)
            if not cold and had is not None and now - had.built_at < keep / 2 and self._press_now() in (None, had.press) \
                    and decide(had, state, agents_gen, now, first=keep, press=had.press) != BUILD:
                continue
            if state is None or not self.ready(key, ctx) or self._failing(key, now):
                continue
            if self.flights.run(key, state, lambda: self._build(key, ctx, state, agents_gen, now, hi=False), hi=False) is not None:
                self._inc("build_keep")
            elif self.warm is not None and now - self._warmed.get(key, -keep) >= keep:      # 없는 캐시가 있다 — 콘솔이 한 번 그려 모은다
                self._warmed[key] = now
                self._inc("warm")
                self.warm(key, lambda: None)
            return True
        return False

    # 누름(사람이 브라우저로 보낸 쓰기)
    def press_begin(self):
        """사람이 누른 쓰기를 받았다. 이때부터 먼저 지은 판은 먼저 내지 않는다. 짝 `press_end` 를 꼭 부른다."""
        with self._plock:
            self._press += 1
            self._pressing += 1

    def press_end(self):
        """그 쓰기가 끝났다(실패해도 부른다) — 처리하는 사이에 짓기 시작한 판도 먼저 내지 않게 세대를 또 올리고, 다시 짓기를 앞당긴다."""
        with self._plock:
            self._press += 1
            self._pressing -= 1
        with self._cv:
            if self._hurry is None:
                self._hurry = self.clock()
            self._cv.notify_all()

    def _press_now(self):
        """지금 누름 세대 — 처리 중인 누름이 있으면 None."""
        with self._plock:
            return None if self._pressing else self._press

    def _claim(self, entry, state):
        """번호가 뒤진 판을 먼저 내도 되나 — 신선도 번호가 뒤졌으면 그 번호에 한 번만 된다(스스로 다시 받는 화면이 같은 옛 판을 또 받지
        않게). 되면 그 번호를 판에 적는다."""
        if entry.state.stamp == state.stamp:
            return True
        with self._plock:
            if entry.shown == state.stamp:
                return False
            entry.shown = state.stamp
            return True

    def _inc(self, name, *, took=None):
        with self._nlock:
            self._n[name] += 1
            if took is not None:
                self._build_s += took

    def _failing(self, key, now):
        """`ok: false` 로 실패한 지 `FAIL_SKIP_S` 안인 열쇠인가."""
        t = self._failed.get(key)
        if t is None:
            return False
        if 0 <= now - t < FAIL_SKIP_S:
            return True
        self._failed.pop(key, None)
        return False

    def _touch(self, key, now):
        with self._cv:
            self._seen.pop(key, None)
            self._seen[key] = now
            # 오래된 열쇠는 버린다 — 최근 본 상세 `DETAIL_RECENT` 개는 나이와 무관하게 남긴다
            details = [k for k in self._seen if self.kind(k) == "detail"]
            keep = set(details[-DETAIL_RECENT:])
            for k in [k for k, t in self._seen.items() if now - t >= self.recent and k not in keep]:
                del self._seen[k]

    def _after_serve(self, key, entry, now, *, rebuild, human):
        """사람에게 낸 본문의 낡은 캐시는 지금 라우트처럼 갱신을 걸고, 갱신이 끝난 뒤 다시 짓는다."""
        names = entry.expired(now) if human else set()
        if names:
            unknown = self.kick(sorted(names))
            if unknown and self.warm is not None and now - self._warmed.get(key, -WARM_GAP_S) >= WARM_GAP_S:
                self._warmed[key] = now
                self._inc("warm")
                self.warm(key, lambda: self.enqueue(key, after=names))
                return
            self.enqueue(key, after=names)
        elif rebuild:
            self.enqueue(key)

    def _build(self, key, ctx, state, agents_gen, made_at, *, hi):
        """짓기 프로세스로 짓고 두었으면 `Entry`, 못 지었으면 None."""
        if not self.gate.acquire(hi, self.gate_wait if hi else None):
            self._inc("gate_busy")
            return None
        try:
            t0 = time.monotonic()
            press = self._press_now()       # DB 를 읽기 직전 — 뒤에 끝난 누름의 쓰기를 못 본 판인지 이 값으로 가른다
            reply = self.proc.call({"key": list(key), "ctx": ctx})
            took = time.monotonic() - t0
        finally:
            self.gate.release()
        self._inc("builds", took=took)
        if reply is None:
            self._inc("fail")
            return None
        if not reply.get("ok"):
            if reply.get("miss"):
                self._inc("miss")
            else:
                self._inc("fail")
                self._failed[key] = self.clock()
            return None
        due = {n: made_at + float(s) for n, s in (reply.get("fresh") or {}).items()}
        entry = Entry(reply["code"], reply["body"], state, agents_gen, made_at, due=due, stale=reply.get("stale") or (),
                      press=press)
        cur = self.store.get(key)
        if entry.code == 200 and (cur is None or cur.built_at <= made_at):
            self.store.put(key, entry)          # 늦게 끝난 옛 짓기가 더 새로 지은 것을 덮지 않게
        return entry

    def ask(self, obj):
        """화면이 아닌 부탁 하나(`{"op": …}`) → 답 dict. 낮은 차례라 화면 짓기가 기다리면 들어가지 못한다. 꺼졌거나 아직 안 떴으면
        None — 부르는 쪽이 콘솔 안에서 한다. 차례를 못 잡았거나(`ASK_WAIT_S`) 프로세스가 답하지 못하면 `TimeoutError`."""
        if self.off is not None or not self.proc.ready():
            return None
        if not self.gate.acquire(False, ASK_WAIT_S):
            self._inc("ask_busy")
            raise TimeoutError("짓기 프로세스가 화면을 짓느라 바쁘다")
        try:
            reply = self.proc.call(obj)
        finally:
            self.gate.release()
        self._inc("asks")
        if reply is None:
            raise TimeoutError("짓기 프로세스가 답하지 않았다")
        return reply

    def _disable(self, why):
        if self.off is None and why:
            self.off = why
            self.store.clear()
            self._log(f"꺼짐 — {why}")

    # 다시 짓기
    def on_change(self, _dv_key=None):
        """감시기 콜백(요청 스레드일 수 있다) — 표시만 한다."""
        with self._cv:
            if self._dirty is None:
                self._dirty = self.clock()
            self._cv.notify_all()

    def _wave_at(self):
        """묶인 「DB 바뀜」을 다시 짓기로 풀 때(시계 값), 묶인 것이 없으면 None. `_cv` 를 쥐고 부르고, `first()` 는 DB 를 읽을 수 있어
        부르는 쪽이 먼저 재서 `_gap` 에 둔다."""
        ats = ([] if self._dirty is None else [self._dirty + self._gap]) + ([] if self._hurry is None else [self._hurry + self.coalesce])
        return min(ats) if ats else None

    def enqueue(self, key, *, after=(), first=None):
        with self._cv:
            now = self.clock()
            got = self._q.get(key)
            names = set(after) | (got[1] if got else set())
            self._q[key] = [now if not got else min(got[0], now), names, got[2] if got else (first or now)]
            self._cv.notify_all()

    def targets(self, now):
        """다시 지을 열쇠 — 사람이 최근 연 열쇠(최근 것부터)와 상세 덧붙이기. 최근 연 것이 없으면 [].

        상세는 최근 연 것 → 최근 본 `DETAIL_RECENT` 개(나이 무관) → 손댈 이슈(`extra`) 차례로 합 `detail_cap` 까지.
        `detail_cap` 이 0 이면 최근 연 열쇠만 짓는다(덧붙이지 않는다)."""
        with self._cv:
            seen = list(reversed(self._seen.items()))          # 최근 것부터
        recent = [k for k, t in seen if now - t < self.recent]
        if not recent or self._nav_at is None or now - self._nav_at >= self.recent:
            return []
        out = [k for k in recent if self.kind(k) != "detail"]
        details = [k for k in recent if self.kind(k) == "detail"]
        if self.detail_cap <= 0:
            return out + details
        details = details[:self.detail_cap]
        viewed = [k for k, _t in seen if self.kind(k) == "detail"]

        def add(k):
            if k is not None and k not in details and len(details) < self.detail_cap:
                details.append(k)
        for k in viewed[:DETAIL_RECENT]:
            add(k)
        if self.detail_key is not None and len(details) < self.detail_cap:
            try:
                iids = list(self.extra())
            except Exception:  # noqa: BLE001 — 덧붙이기를 못 찾아도 요청된 열쇠는 짓는다
                traceback.print_exc()
                iids = []
            like = viewed[0] if viewed else None
            for iid in iids:
                add(self.detail_key(iid, like))
        return out + details

    def _pop(self, now):
        with self._cv:
            for key, (at, names, first) in self._q.items():
                if at <= now:
                    del self._q[key]
                    return key, names, first
        return None

    def _rebuild(self, key, names, first):
        now = self.clock()
        if names and self.busy(sorted(names)) and now - first < AFTER_WAIT_S:
            with self._cv:                                  # 갱신이 끝나기를 기다린다 — 0.5초 뒤 다시 본다
                if key not in self._q:
                    self._q[key] = [now + 0.5, set(names), first]
            return
        if self._failing(key, now):
            self._inc("bg_skip")
            return
        ctx, state, agents_gen = self.snapshot(key)
        if state is None or not self.ready(key, ctx):
            self._inc("bg_skip")
            return
        had = self.store.get(key)
        if decide(had, state, agents_gen, now) == SERVE and had.press == self._press_now():
            return                                          # 그 사이 요청이 새로 지었다(누름 사이에 지은 판은 다음 쓰기 뒤에 못 나가니 다시 짓는다)
        if self.flights.run(key, state, lambda: self._build(key, ctx, state, agents_gen, now, hi=False),
                            hi=False) is not None:
            self._inc("build_bg")

    def tick(self, wait=True):
        """관리 스레드 한 바퀴 — 다시 띄우기, 묶음 끝난 「DB 바뀜」을 대상 열쇠로, 줄에서 하나 짓기. 할 일이 없으면 기다린다."""
        if self.off is None and self.proc.due():
            self.proc.start()
            self._cold = True
        if self.off is None and self.proc.disabled is not None:
            self._disable(self.proc.disabled)               # 첫 틀 지문·답 지문·RSS 잇단 넘김 — 어디서 껐든 저장소를 비운다
        if self.off is not None:
            if wait:
                with self._cv:
                    self._cv.wait(5.0)
            return
        first = self.first()
        # 관리 스레드만 읽고 쓴다. 누름을 처리하는 동안(큰 파일 올리기 등)은 아무 판도 먼저 못 나가니 전처럼 자주 짓는다
        self._gap = self.coalesce if self._press_now() is None else max(self.coalesce, first / FIRST_WAVES)
        now = self.clock()
        fire = False
        with self._cv:
            at = self._wave_at()
            if at is not None and now >= at:
                self._dirty = self._hurry = None
                fire = True
        if fire:
            keys = self.targets(now)
            self._inc("waves" if keys else "waves_idle")
            for k in keys:
                self.enqueue(k)
        item = self._pop(self.clock()) if self.proc.ready() else None
        if item is not None:
            self._rebuild(*item)
            return
        if self.proc.ready() and self._keep_tick(now):
            return
        self._maybe_log(now)
        if wait:
            ready = self.proc.ready()
            with self._cv:
                if ready:
                    left = [1.0] + [at - now for at, _n, _f in self._q.values()]
                else:
                    # 짓기 프로세스가 없으면 줄을 못 꺼낸다 — 줄 기한(지난 것은 음수)으로 깨면 0.01초마다 돈다. 다시 띄울 때까지 잔다
                    nxt = getattr(self.proc, "_next_at", 0.0) - time.monotonic()
                    left = [nxt if nxt > 0 else 0.5]
                at = self._wave_at()
                if at is not None:
                    left.append(at - now)
                self._cv.wait(max(0.01, min(left)))

    def run(self):
        while True:
            try:
                self.tick()
            except Exception:  # noqa: BLE001 — 관리 스레드는 죽지 않는다
                traceback.print_exc()
                time.sleep(1.0)

    def start(self):
        self._thread = threading.Thread(target=self.run, name="prebuild", daemon=True)
        self._thread.start()
        return self._thread

    # 재기
    def stats(self):
        """재는 값 — 판정 수(serve·serve_rebuild·build_req·build_bg·build_keep·direct·miss·fail·gate_busy·warm, serve_rebuild 가운데 먼저 낸 것 first), 화면이 아닌
        부탁(asks·ask_busy), 짓기 수·누적 초, 짓기 프로세스 CPU·RSS·띄운 수·시간 초과·죽음·RSS 다시 띄우기, 저장소 건수·바이트, 꺼진 사유."""
        with self._nlock:
            out, build_s = dict(self._n), self._build_s
        out.update(builds=out.get("builds", 0), build_s=round(build_s, 3), worker_cpu_s=round(self.proc.cpu_s(), 3),
                   store_n=len(self.store), store_bytes=self.store.nbytes, off=self.off)
        out.update({f"proc_{k}": v for k, v in self.proc.stats.items()})
        return out

    def _maybe_log(self, now):
        if now - self._logged_at >= STATS_LOG_S and self._n:
            self._logged_at = now
            self._log("재기 " + json.dumps(self.stats(), ensure_ascii=False, sort_keys=True))
