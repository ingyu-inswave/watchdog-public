"""타워 수집기(이슈 #20109) — 데스크톱 상태 표시줄이 읽는 이 기계의 CPU·메모리(스왑)·온도·디스크·네트워크 값.

디스크는 이 머신에 붙은 디스크마다 한 줄이다(`retention.disk_mounts` 와 `/`, 이슈 #20163).

콘솔 안 데몬 스레드(`box-stat`)가 `TICK_S` 마다 총량을 재어 최근 `KEEP` 개(8분)를 메모리에 든다. 읽는 쪽은
`SAMPLER.view()` 하나고 사본을 준다. 총량 한 번은 1ms 안쪽이라 늘 재지만, 프로세스 훑기는 900개에 20ms 안팎이라
**누가 물을 때만**(`procs_wanted`) 한다 — 마지막 물음 뒤 `PROC_KEEP_S` 초 동안이다.

- 사용률과 속도는 앞 표본과의 차다. 그래서 첫 표본과, 앞 표본이 `GAP_S` 보다 먼 표본은 None 이다.
- 사이는 단조 시계로 잰다 — 벽시계는 시각 맞춤에 튀고 절전 동안에도 간다. 벽시계는 `view()["at"]` 하나뿐이다.
- 못 읽은 값만 None 이다. `/proc` 이 없는 기계에서도 스레드는 돈다.
- 값은 콘솔 프로세스 메모리에만 있다. 짓기 프로세스(`prebuild_worker`)가 그리는 화면에서 부르면 늘 빈 값이다.

성능 탭(이슈 #20163)이 더 읽는 것 — 기다림(PSI)·실행/막힌 태스크 수·swap 장치별·swap 읽기·쓰기·디스크 입출력·CPU
짜임(`view()`), 프로세스별 표(`proc_table()`), 가린 명령줄(`cmdline()`). 새 파일도 회차마다 한 번씩만 읽는다.

GPU(이슈 #20864)는 성능 탭이 물을 때만(`gpu_wanted`) 잰다. 모으기는 `pcagent.gpu_raw`, 해석과 쉬는 규칙은 `gpustat` 몫이다.
"""
import collections
import copy
import glob
import os
import re
import threading
import time
import traceback

import gpustat
import pcagent
import retention

TICK_S = 5.0
KEEP = 96
PROC_KEEP_S = 15.0
PROC_MIN_S = 1.0        # 훑기 사이가 이보다 짧으면 틱(10ms) 몇 개로 순위가 튄다
TOP = 5
# 앞 표본이 이보다 멀면(콘솔이 오래 멈췄다 돎) 차를 내지 않고 바탕만 새로 잡는다.
GAP_S = 30.0
HZ = os.sysconf("SC_CLK_TCK")
PAGE = os.sysconf("SC_PAGE_SIZE")
SECTOR = 512            # `/proc/diskstats` 의 섹터는 장치와 상관없이 늘 512바이트다
DISK_TEMP_S = 30.0      # 디스크 온도는 이만큼마다 한 번 읽는다(`Sampler._disk_temp`)
CMD_MAX = 2000          # 명령줄은 이 글자 수에서 자르고 「…」
CMD_KEEP = 2048         # 들고 있는 명령줄이 이보다 많으면 비운다
MASK = "‹가림›"
_BAD = (OSError, ValueError, LookupError)
Proc = collections.namedtuple("Proc", "pid start name cpu rss")     # cpu 는 코어 하나 = 100, rss 는 바이트
_NO_TABLE = {"at": None, "count": 0, "rows": ()}


def cpu_ticks(text):
    """`/proc/stat` → `{"all": (busy, total), "cores": [(busy, total), …]}`. `iowait` 은 쉰 시간이다."""
    rows = []
    for ln in text.splitlines():
        if not ln.startswith("cpu"):
            break
        v = [int(x) for x in ln.split()[1:9]]        # 뒤의 guest 두 칸은 user·nice 에 이미 들어 있다
        total = sum(v)
        rows.append((total - v[3] - v[4], total))
    return {"all": rows[0], "cores": rows[1:]}


def mem(text):
    """`/proc/meminfo` → 바이트. 남은 것은 `MemAvailable`(비울 수 있는 캐시를 넣은 값)이다. 스왑은 `SwapTotal`·`SwapFree` 이고
    줄이 없으면(스왑을 못 쓰는 커널) 0 이다 — zram 도 스왑으로 센다(`free` 와 같다).

    `cache` 는 비울 수 있는 캐시(`MemAvailable − MemFree`, 0 아래면 0), `memfree` 는 아무도 안 쓰는 빈 곳이다 — 성능 탭의
    구성 막대(사용 · 비울 수 있는 캐시 · 빈 곳) 몫(이슈 #20163). `MemFree` 줄이 없으면 그 둘만 None 이다."""
    kv = dict(ln.split(":", 1) for ln in text.splitlines() if ":" in ln)
    total, free = (int(kv[k].split()[0]) * 1024 for k in ("MemTotal", "MemAvailable"))
    swap, swap_free = (int(kv.get(k, "0").split()[0]) * 1024 for k in ("SwapTotal", "SwapFree"))
    memfree = int(kv["MemFree"].split()[0]) * 1024 if "MemFree" in kv else None
    return {"used": total - free, "total": total, "free": free, "swap_used": swap - swap_free, "swap_total": swap,
            "cache": None if memfree is None else max(0, free - memfree), "memfree": memfree}


def load(text):
    l1, l5, l15 = (float(x) for x in text.split()[:3])
    return l1, l5, l15


def net(text):
    """`/proc/net/dev` → `{장치: (받은 바이트, 보낸 바이트)}`. 큰 수는 콜론에 붙어 나온다."""
    out = {}
    for ln in text.splitlines()[2:]:
        dev, _, nums = ln.rpartition(":")
        v = nums.split()
        out[dev.strip()] = int(v[0]), int(v[8])
    return out


def proc_stat(raw):
    """`/proc/<pid>/stat` 바이트 → (이름, 쓴 틱, rss 쪽, 시작 틱). 이름에 괄호·공백이 들 수 있어 마지막 `)` 에서 자른다."""
    end = raw.rindex(b")")
    v = raw[end + 1:].split(None, 22)
    return raw[raw.index(b"(") + 1:end].decode("utf-8", "replace"), int(v[11]) + int(v[12]), int(v[21]), int(v[19])


def pressure(text, avg="avg10"):
    """`/proc/pressure/<자원>` → 첫 줄 `some` 의 `avg10`(기본)·`avg60` — 최근 10초·60초 가운데 무언가가 그 자원을 기다린 시간의 %."""
    head = text.split("\n", 1)[0].split()
    if not head or head[0] != "some":
        raise ValueError(f"PSI 첫 줄이 아니다: {head[:1]}")
    return float(dict(kv.split("=", 1) for kv in head[1:])[avg])


def procs_counts(text):
    """`/proc/stat` → (지금 도는 태스크, 입출력에 막힌 태스크)."""
    kv = dict(ln.split(None, 1) for ln in text.splitlines() if ln.startswith("procs_"))
    return int(kv["procs_running"]), int(kv["procs_blocked"])


def swaps(text):
    """`/proc/swaps` → 장치마다 `{"name","kind","size","used","prio"}`(바이트), 우선순위 큰 것부터.

    `kind` 는 이름이 `zram` 으로 시작하면 `"zram"`, 아니면 Type 칸(`file`·`partition`)이다. 이름의 공백은 `\\040` 으로 나온다."""
    out = []
    for ln in text.splitlines()[1:]:
        if not ln.strip():
            continue
        name, typ, size, used, prio = ln.rsplit(None, 4)
        name = name.strip().replace("\\040", " ")
        out.append({"name": name, "kind": "zram" if os.path.basename(name).startswith("zram") else typ,
                    "size": int(size) * 1024, "used": int(used) * 1024, "prio": int(prio)})
    return sorted(out, key=lambda r: (-r["prio"], r["name"]))


def zram_stat(text):
    """`/sys/block/zramN/mm_stat` → 압축 전 바이트·압축 뒤 바이트·실제로 쓴 메모리."""
    v = text.split()
    return {"orig": int(v[0]), "compr": int(v[1]), "mem_used": int(v[2])}


def vmstat_swap(text):
    """`/proc/vmstat` → (swap 에서 읽은 쪽 수, swap 에 쓴 쪽 수) — 켜진 뒤 누적."""
    kv = dict(ln.split(None, 1) for ln in text.splitlines() if ln.startswith("pswp"))
    return int(kv["pswpin"]), int(kv["pswpout"])


def diskstats(text):
    """`/proc/diskstats` → `{이름: (읽은 섹터, 쓴 섹터, io_ticks ms)}` — 이름 뒤 2·6·9칸(0부터), 켜진 뒤 누적."""
    out = {}
    for ln in text.splitlines():
        v = ln.split()
        if len(v) >= 13:
            out[v[2]] = int(v[5]), int(v[9]), int(v[12])
    return out


def cpu_list(text):
    """`0-3,8,10-11` 꼴 CPU 목록 → 번호 목록."""
    out = []
    for part in text.strip().split(","):
        if part:
            a, _, b = part.partition("-")
            out.extend(range(int(a), int(b or a) + 1))
    return out


def mount_devs(text):
    """`/proc/mounts` → `{마운트 지점: 장치 basename}` — `/dev/` 장치만. 같은 자리에 겹쳐 올렸으면 나중 것이다."""
    out = {}
    for ln in text.splitlines():
        v = ln.split()
        if len(v) >= 2 and v[0].startswith("/dev/"):
            out[v[1].replace("\\040", " ")] = os.path.basename(v[0])
    return out


# 명령줄 가리기(이슈 #20163 J12) — 화면 JSON 이 화면 보내기·사외 길로 나가도 비밀값이 안 새게 넉넉히 가린다.
_AUTH = re.compile(r"""(?i)(authorization:\s*)[^"']*""")                       # 머리 값은 따옴표·줄 끝까지
_URL_USER = re.compile(r"(\w+://)[^/\s@]+@")                                    # `://` 뒤 `@` 앞의 사용자·비밀번호
# 이름에 비밀 낱말이 든 인자의 값(`=`·`:` 뒤 또는 다음 낱말). 낱말 머리에서만 시작해 긴 명령줄에서도 한 번 훑기다.
_SECRET = re.compile(r"""(?i)((?<![\w.-])[\w.-]*?(?:token|secret|passw(?:or)?d|pwd|key(?![a-z])|bearer|cookie|credential)"""
                     r"""[\w.-]*(?:\s*[=:]\s*|\s+))("[^"]*"|'[^']*'|\S+)""")
# 이름 없이 자리로 비밀번호를 받는 흔한 꼴(리뷰 실측) — curl 의 사용자 칸(이름 뒤 쌍점 다음 값), sshpass 의 p 칸, mysql 계열에 붙여 쓴 p 칸.
_USER_PW = re.compile(r"(?<!\S)(-u\s*|--user(?:=|\s+))(\S+:)(\S+)")
_SSHPASS = re.compile(r"(\bsshpass\s+-p\s*)(\S+)")
_MYSQL = re.compile(r"(?:^|/|\s)(?:mysql|mysqldump|mysqladmin|mariadb)(?:-dump)?(?:\s|$)")
_DASH_P = re.compile(r"(?<!\S)(-p)(\S+)")
_JWT = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+")
_LONG = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{40,}(?![A-Za-z0-9_-])")    # 40자 넘는 낱말 — 아래 `_random` 이 거른다
# 글자와 숫자가 맞붙은 자리(`a1`·`9f`). 무작위 토큰(hex·base62)은 40자에 10곳 넘게 바뀌고, 사람이 지은 식별자·pytest 노드 id·
# 모듈 경로는 `_`·`-` 로 낱말을 가르니 맞붙는 곳이 거의 없다(`sha256_…` 은 1곳).
_FLIP = re.compile(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])")
LONG_FLIPS = 4


def _random(word):
    """40자 넘는 낱말이 토큰으로 보이나 — 글자↔숫자 맞붙음이 `LONG_FLIPS` 곳 이상."""
    return len(_FLIP.findall(word)) >= LONG_FLIPS


def mask_cmdline(text):
    """명령줄의 비밀값을 「‹가림›」으로 — 머리 값 · URL 사용자 정보 · 비밀 이름 인자 · JWT · 40자 넘는 무작위 낱말 순.
    마지막 규칙은 길이만 보면 긴 pytest 노드 id(`tests/x.py::test_long_name`)·식별자까지 가렸다(사본 하네스 실측) — 글자와 숫자가
    자주 맞붙어 바뀌는 낱말만 토큰으로 친다(`_random`)."""
    text = _AUTH.sub(lambda m: m.group(1) + MASK, text)
    text = _URL_USER.sub(lambda m: m.group(1) + MASK + "@", text)
    text = _SECRET.sub(lambda m: m.group(1) + MASK, text)
    text = _USER_PW.sub(lambda m: m.group(1) + m.group(2) + MASK, text)
    text = _SSHPASS.sub(lambda m: m.group(1) + MASK, text)
    if _MYSQL.search(text):
        text = _DASH_P.sub(lambda m: m.group(1) + MASK, text)
    text = _JWT.sub(MASK, text)
    return _LONG.sub(lambda m: MASK if _random(m.group(0)) else m.group(0), text)


def shown_cmdline(text):
    """명령줄 글 → 화면에 나갈 글. 자르기 전에 가린다 — 자른 끝에 걸린 긴 토큰이 40자 아래로 짧아져 가리기를 빠져나가지 않게."""
    text = mask_cmdline(text.strip())
    return text[:CMD_MAX] + "…" if len(text) > CMD_MAX else text


def _pct(was, cur):
    """두 (busy, total) 사이의 사용률. 커널의 `iowait` 은 줄기도 해서 0~100 으로 묶는다."""
    total = cur[1] - was[1]
    return min(100.0, max(0.0, (cur[0] - was[0]) * 100 / total)) if total > 0 else None


class OsFS:
    """수집기가 파일에 닿는 자리 모두 — 이 머신의 것이다. 다른 PC 는 받은 글로 같은 메서드를 낸다(`pcperf.SnapFS`, 이슈 #20559).
    셈은 `Sampler` 한 벌이고 갈리는 것은 이 자리뿐이다."""
    listdir = staticmethod(os.listdir)
    exists = staticmethod(os.path.exists)
    real = staticmethod(os.path.realpath)
    glob = staticmethod(glob.glob)

    @staticmethod
    def read(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()

    @staticmethod
    def read_bytes(path):
        with open(path, "rb", 0) as f:
            return f.read()

    @staticmethod
    def disk_rows(mounts):
        """`mounts`(`/proc/mounts` 꼴 파일)의 디스크와 `/` 마다 한 줄(`retention.df_rows`)."""
        return retention.df_rows(["/", *retention.disk_mounts(mounts)])


def _try(fn, *a):
    try:
        return fn(*a)
    except _BAD:
        return None


class Sampler:
    """`tick`·`walk` 는 수집 스레드 하나만 부른다. `view`·`procs_wanted`·`proc_table`·`cmdline` 은 아무 요청 스레드나 부른다.

    `now` 는 `clock`(단조 시계)의 값이다 — 고리(`_loop`)도 같은 `clock` 을 쓴다.

    `pcperf.RemoteSampler` 가 바꾸는 자리 — `_fs`·`gap`·`hz`·`page`(기계마다 다르다)와 `_push`·`_asking`·`_scan`·`cmdline`."""

    def __init__(self, *, proc="/proc", sys="/sys", clock=time.monotonic, wall=time.time, fs=None):
        self._proc, self._sys, self.clock, self._wall = proc, sys, clock, wall
        self._fs = fs or OsFS()
        self.gap, self.hz, self.page = GAP_S, HZ, PAGE
        self.wake = threading.Event()
        self._lock = threading.Lock()       # `_asked`·`_procs`·`_table`·`_cmd` 몫 — 두 쪽이 함께 쓴다
        self._reset()

    def _reset(self):
        """아무것도 안 잰 처음으로."""
        self._at = self._cpu = self._net = None     # 앞 표본
        self._vm = self._ds = None          # 앞 표본 — swap 쪽 수, diskstats
        self._cpu_hist = collections.deque(maxlen=KEEP)
        self._t_hist, self._temp_hist, self._mem_hist, self._swap_io_hist = (
            collections.deque(maxlen=KEEP) for _ in range(4))
        self._net_hist = {}                 # 장치 → (rx 고리, tx 고리)
        self._swap_hist = {}                # swap 장치 이름 → used 고리
        self._disk_hist = {}                # 마운트 지점 → 읽기+쓰기 고리
        self._blk = {}                      # 장치 이름 → (부모 디스크, 종류, 온도 파일 | None) — 처음 한 번 찾는다
        self._dtemp = {}                    # 디스크 온도 파일 → (읽은 단조 시각, °C)
        self._topo = None                   # CPU 짜임 — 첫 회차에 한 번 읽는다
        self._temp_at = None                # 찾아 둔 센서 파일의 앞머리 `…/hwmonN/tempM`
        self._asked = None
        self._base = None                   # 앞 훑기 (시각, {(pid, 시작 틱): 쓴 틱})
        self._procs = {"state": "off", "by_cpu": []}
        self._table = _NO_TABLE             # 프로세스별 표 — 훑기마다 통째로 갈아 끼운다
        self._cmd = {}                      # (pid, 시작 틱) → 가린 명령줄 | None
        self._gpu = gpustat.Track(shown_cmdline)
        self._gpu_hist = {}                 # GPU 주소 → 사용률 고리
        # 회차마다 통째로 갈아 끼우고 고치지 않는다 — 읽는 쪽이 잠금 없이 한 회차의 값을 본다
        self._totals = {"at": None, "cores": None, "cpu": None, "core_pct": [], "cpu_hist": [], "load": None,
                        "temp": None, "mem": None, "disk": None, "net": [],
                        "t_hist": [], "temp_hist": [], "mem_hist": [], "psi": None, "psi60": None, "tasks": None, "swaps": [],
                        "swap_io": {"in": None, "out": None, "hist": []}, "disk_io": [], "topo": None, "gpu": None}

    def view(self):
        out = copy.deepcopy(self._totals)
        with self._lock:
            out["procs"] = copy.deepcopy(self._procs)
        return out

    def proc_table(self):
        """프로세스별 표 `{"at": 벽시계 | None, "count", "rows": (Proc, …)}` — cpu 큰 순. 튜플은 고치지 않아 복사 없이 준다.
        훑기가 꺼졌거나 아직 첫 바탕만 잡았으면 빈 표다(`procs_wanted` 를 먼저 부른다)."""
        with self._lock:
            return dict(self._table)

    def cmdline(self, pid, start):
        """`pid` 의 가린 명령줄 — NUL 은 공백, 2000자 넘으면 자르고 「…」. 커널 스레드는 `""`.

        다 읽은 뒤 `/proc/<pid>/stat` 의 시작 틱이 `start` 와 같은지 본다 — 다르거나 못 읽으면(끝났거나 pid 가 다시 쓰였다)
        남의 명령줄 대신 None 이다. 결과는 `(pid, start)` 로 들고 다시 읽지 않는다."""
        key = (pid, start)
        with self._lock:
            if key in self._cmd:
                return self._cmd[key]
        text = None
        try:
            raw = self._fs.read_bytes(f"{self._proc}/{pid}/cmdline")
            same = proc_stat(self._fs.read_bytes(f"{self._proc}/{pid}/stat"))[3] == start
        except _BAD:
            same = False
        if same:
            text = shown_cmdline(raw.replace(b"\0", b" ").decode("utf-8", "replace"))
        with self._lock:
            if len(self._cmd) >= CMD_KEEP:
                self._cmd.clear()
            self._cmd[key] = text
        return text

    def procs_wanted(self):
        """타워 판이 물었다 — `PROC_KEEP_S` 동안 프로세스를 훑는다. 꺼져 있었으면 스레드를 깨워 바로 첫 훑기를 한다."""
        with self._lock:
            self._asked = self.clock()
            if self._procs["state"] != "off":
                return
            self._procs = {"state": "measuring", "by_cpu": []}
        self.wake.set()

    def gpu_wanted(self):
        """성능 탭이 물었다 — `gpustat.ASK_S` 동안 GPU 를 잰다. 처음이면 깨워 바로 잰다. 상태 표시줄의 물음(`procs_wanted`)은
        늘 살아 있어서 따로 둔다 — 함께 쓰면 `nvidia-smi` 가 하루 내내 5초마다 뜬다."""
        now = self.clock()
        new = not self._gpu.asking(now)
        self._gpu.want(now)
        if new:
            self.wake.set()

    def gpu_word(self):
        """이번에 GPU 를 물을 말(`gpustat.Track.word`) — 다른 PC 를 부르는 쪽(`pcs`)이 `perf` 뒤에 붙인다."""
        return self._gpu.word(self.clock())

    def _gpu_read(self):
        """GPU 를 한 번 잰다 → 쟀나."""
        word = self.gpu_word()
        if not word:
            self._gpu.rest(self.clock())
            return False
        raw = pcagent.gpu_raw(sys_=self._sys, apps=word == "gpu", smi=word != "gpu-nosmi")
        self._gpu.take(raw, self.clock())
        return True

    def _gpu_now(self):
        """화면 몫 `{"cards": [카드 줄 + "hist"], "apps": [앞 다섯] | None, "apps_more", "apps_why"}` — GPU 가 없거나 안 쟀으면 None."""
        g = self._gpu
        if not g.cards:
            return None
        return {"cards": [{**c, "hist": list(self._gpu_hist.get(c["id"], ()))} for c in g.cards],
                "apps": None if g.apps is None else g.apps[:gpustat.APPS_MAX], "apps_more": max(0, len(g.apps or ()) - gpustat.APPS_MAX), "apps_why": g.apps_why}

    def gpu_first(self):
        """막 물었으면 다음 회차를 안 기다리고 한 번 잰다 — 고리는 회차만 민다. 수집 스레드가 부른다."""
        if not self._gpu.seen and self._gpu_read():
            self._totals = {**self._totals, "gpu": self._gpu_now()}

    def _gpu_tick(self):
        """한 회차의 GPU — 재고 사용률 고리를 민다. 안 잰 회차는 빈칸이다."""
        read = self._gpu_read()
        now = {c["id"]: c["util"] for c in self._gpu.cards} if read else {}
        if read:
            self._gpu_hist = {k: h for k, h in self._gpu_hist.items() if k in now}
            for k in now:
                self._gpu_hist.setdefault(k, collections.deque(maxlen=KEEP))
        for k, h in list(self._gpu_hist.items()):
            self._gpu_push(h, now.get(k), read)
            if not read and all(v is None for v in h):
                del self._gpu_hist[k]
        return self._gpu_now()

    def _gpu_push(self, ring, value, read):
        self._push(ring, value)

    def _text(self, *parts):
        return self._fs.read(os.path.join(*parts))

    def _push(self, ring, value, blank=None):
        """고리에 이번 값을 넣는 유일한 자리 — 이 머신은 한 회차에 한 칸이다. `blank` 는 그 고리의 빈칸 꼴이다."""
        ring.append(value)

    def _since(self, now):
        """앞 표본부터의 초 — 없거나 `gap` 보다 멀거나 시계가 안 나아갔으면 None(차를 내지 않는다)."""
        dt = None if self._at is None else now - self._at
        return dt if dt is not None and 0 < dt <= self.gap else None

    def tick(self, now):
        """한 회차 — 총량을 재고, 물음이 살아 있으면 프로세스도 훑는다."""
        dt = self._since(now)
        stat = _try(self._text, self._proc, "stat")     # 글 하나로 CPU 틱과 태스크 수를 둘 다 읽는다
        cpu = None if stat is None else _try(cpu_ticks, stat)
        tasks = None if stat is None else _try(procs_counts, stat)
        pct, cores = self._cpu_pct(cpu, dt)
        self._push(self._cpu_hist, pct)
        at, temp, m = self._wall(), self._temp(), _try(lambda: mem(self._text(self._proc, "meminfo")))
        self._push(self._t_hist, at)
        self._push(self._temp_hist, temp and temp["now"])
        self._push(self._mem_hist, m and m["used"])
        if self._topo is None:
            self._topo = self._read_topo()
        texts = {k: _try(self._text, self._proc, "pressure", k) for k in ("cpu", "memory", "io")}     # 자원마다 한 번만 읽는다
        psi = {k: None if t is None else _try(pressure, t) for k, t in texts.items()}
        psi60 = {k: None if texts[k] is None else _try(pressure, texts[k], "avg60") for k in ("cpu", "memory")}
        disk = _try(lambda: self._fs.disk_rows(os.path.join(self._proc, "mounts")) or None)
        self._totals = {
            "at": at, "cores": len(cores) or None, "cpu": pct, "core_pct": cores, "cpu_hist": list(self._cpu_hist),
            "load": _try(lambda: load(self._text(self._proc, "loadavg"))), "temp": temp, "mem": m, "disk": disk,
            "net": self._net_rows(dt),
            "t_hist": list(self._t_hist), "temp_hist": list(self._temp_hist), "mem_hist": list(self._mem_hist),
            "psi": psi if any(v is not None for v in psi.values()) else None,
            "psi60": psi60 if any(v is not None for v in psi60.values()) else None,
            "tasks": None if tasks is None else {"running": tasks[0], "blocked": tasks[1]},
            "swaps": self._swap_rows(), "swap_io": self._swap_io(dt), "disk_io": self._disk_io(disk, dt, now),
            "topo": copy.deepcopy(self._topo), "gpu": self._totals["gpu"]}
        self._at, self._cpu = now, cpu
        self.walk(now)
        self._totals = {**self._totals, "gpu": self._gpu_tick()}      # 맨 끝이다 — 기다린 초가 `now` 로 셈하는 값에 섞이지 않게

    def _swap_rows(self):
        """swap 장치마다 지금 값 + used 8분 고리, zram 장치는 `mm_stat` 도. 사라진 장치의 고리는 버린다.
        `/proc/swaps` 를 이번만 못 읽었으면 빈 목록이고 고리는 둔다."""
        rows = _try(lambda: swaps(self._text(self._proc, "swaps")))
        if rows is None:
            return []
        hist = {}
        for r in rows:
            h = hist[r["name"]] = self._swap_hist.get(r["name"]) or collections.deque(maxlen=KEEP)
            self._push(h, r["used"])
            r["hist"] = list(h)
            r["zram"] = (_try(lambda: zram_stat(self._text(self._sys, "block", os.path.basename(r["name"]), "mm_stat")))
                         if r["kind"] == "zram" else None)
        self._swap_hist = hist
        return rows

    def _swap_io(self, dt):
        """swap 읽기·쓰기 속도(바이트/초) — `pswpin`·`pswpout` 쪽 수의 차 × 쪽 크기 ÷ 사이. 줄었으면 이 표본은 버린다."""
        was, cur = self._vm, _try(lambda: vmstat_swap(self._text(self._proc, "vmstat")))
        rates = None, None
        if dt and was and cur and cur[0] >= was[0] and cur[1] >= was[1]:
            rates = (cur[0] - was[0]) * self.page / dt, (cur[1] - was[1]) * self.page / dt
        self._vm = cur
        self._push(self._swap_io_hist, rates, (None, None))
        return {"in": rates[0], "out": rates[1], "hist": [list(x) for x in self._swap_io_hist]}

    def _disk_io(self, disk, dt, now):
        """`disk` 행(마운트)마다 하나, 같은 순서 — 그 마운트가 앉은 디스크(파티션이면 부모)의 읽기·쓰기 속도·바쁨·온도."""
        was, cur = self._ds or {}, _try(lambda: diskstats(self._text(self._proc, "diskstats")))
        devs = _try(lambda: mount_devs(self._text(self._proc, "mounts"))) or {}
        hist, rows = {}, []
        for d in disk or ():
            part = devs.get(d["path"])
            dev, kind, temp_at = self._block(part) if part else (None, "", None)
            a, b = was.get(dev), (cur or {}).get(dev)
            r = w = busy = None
            if dt and a and b and all(y >= x for x, y in zip(a, b)):
                r, w = (b[0] - a[0]) * SECTOR / dt, (b[1] - a[1]) * SECTOR / dt
                busy = min(100.0, max(0.0, (b[2] - a[2]) * 100 / (dt * 1000)))
            h = hist[d["path"]] = self._disk_hist.get(d["path"]) or collections.deque(maxlen=KEEP)
            self._push(h, None if r is None else r + w)
            rows.append({"path": d["path"], "dev": dev, "kind": kind, "temp": self._disk_temp(part, temp_at, now),
                         "r": r, "w": w, "busy": busy, "hist": list(h)})
        self._ds, self._disk_hist = cur, hist
        return rows

    def _disk_temp(self, part, temp_at, now):
        """디스크 온도(°C) — `DISK_TEMP_S` 마다 한 번만 읽고 그 사이는 앞 값이다. NVMe 온도 읽기는 장치에 명령을 보내
        한 번에 3ms 가까이 든다(타워 실측) — 회차마다 읽으면 회차 비용이 다섯 배가 된다."""
        if not temp_at:
            return None
        was = self._dtemp.get(temp_at)
        if was and 0 <= now - was[0] < DISK_TEMP_S:
            return was[1]
        temp = _try(lambda: int(self._text(temp_at)) / 1000)
        if temp is None:                    # 드라이버를 다시 실으면 hwmon 번호가 바뀐다 — 다음 회차에 다시 찾는다
            self._blk.pop(part, None)
            self._dtemp.pop(temp_at, None)
        else:
            self._dtemp[temp_at] = now, temp
        return temp

    def _block(self, name):
        """장치 이름 → (부모 디스크, 종류, 온도 파일 | None). 파티션(`/sys/class/block/<이름>/partition`)이면 링크가
        가리키는 자리의 부모가 디스크다. 종류는 `nvme*` 이면 NVMe SSD, 아니면 `queue/rotational` 의 1·0, 못 읽으면 빈 글."""
        got = self._blk.get(name)
        if got is None:
            link = os.path.join(self._sys, "class/block", name)
            disk = name
            if self._fs.exists(os.path.join(link, "partition")):
                disk = os.path.basename(os.path.dirname(self._fs.real(link)))
            if disk.startswith("nvme"):
                kind = "NVMe SSD"
            else:
                kind = {"1": "HDD", "0": "SSD"}.get((_try(self._text, self._sys, "block", disk, "queue/rotational") or "").strip(), "")
            dev = glob.escape(os.path.join(self._sys, "block", disk, "device"))
            temps = (sorted(self._fs.glob(f"{dev}/hwmon*/temp1_input"))
                     + sorted(self._fs.glob(f"{dev}/hwmon/hwmon*/temp1_input")))
            got = self._blk[name] = (disk, kind, temps[0] if temps else None)
        return got

    def _read_topo(self):
        """CPU 짜임. `cpu_core`·`cpu_atom` 둘 다 있으면 하이브리드(P/E), 아니면 「코어 M개 × T스레드」.
        코어 수는 `topology/core_id` 의 서로 다른 값 수다. 못 읽으면 코어·스레드가 None 이다."""
        root = os.path.join(self._sys, "devices/system/cpu")
        ids = {}
        for d in _try(self._fs.listdir, root) or ():
            if d.startswith("cpu") and d[3:].isdigit():
                c = _try(lambda: int(self._text(root, d, "topology/core_id")))   # noqa: B023 — 그 자리에서 부른다
                if c is not None:
                    ids[int(d[3:])] = c
        p = _try(lambda: cpu_list(self._text(self._sys, "devices/cpu_core/cpus")))
        e = _try(lambda: cpu_list(self._text(self._sys, "devices/cpu_atom/cpus")))
        if p and e:
            pc = len({ids[i] for i in p if i in ids}) or None
            return {"kind": "hybrid", "p": p, "e": e, "p_cores": pc, "threads": len(p) // pc if pc else None}
        cores = len(set(ids.values())) or None
        return {"kind": "plain", "cores": cores, "threads": len(ids) // cores if cores else None}

    def _cpu_pct(self, cur, dt):
        if cur is None:
            return None, []
        was, n = self._cpu, len(cur["cores"])
        if was is None or dt is None:
            return None, [None] * n
        same = len(was["cores"]) == n       # 코어를 켜고 끄면 자리가 밀린다
        return (_pct(was["all"], cur["all"]),
                [_pct(a, b) for a, b in zip(was["cores"], cur["cores"])] if same else [None] * n)

    def net_counts(self):
        """이번 표본에서 읽은 실물 장치의 누적 `{장치: (받은 바이트, 보낸 바이트)}`, 못 읽었으면 None. `tick` 을 부른 스레드가 읽는다."""
        return dict(self._net) if self._net else None

    def _net_rows(self, dt):
        """실물 장치(`/sys/class/net/<dev>/device` 가 있는 것)만 — `wg0`·`docker0`·`veth*` 를 더하면 같은 바이트를 두 번 센다."""
        was, cur = self._net or {}, _try(lambda: net(self._text(self._proc, "net/dev")))
        if cur is None:
            devs = list(self._net_hist)     # 이번만 못 읽었다 — 알던 장치를 빈 값으로 잇는다
        else:
            cur = {d: v for d, v in cur.items() if self._fs.exists(os.path.join(self._sys, "class/net", d, "device"))}
            devs = list(cur)
        hist, rows = {}, []
        for d in devs:
            a, b = was.get(d), (cur or {}).get(d)
            rates = None, None
            if dt and a and b and b[0] >= a[0] and b[1] >= a[1]:    # 줄었으면 장치가 다시 섰다 — 이 표본은 버린다
                rates = (b[0] - a[0]) / dt, (b[1] - a[1]) / dt
            hist[d] = self._net_hist.get(d) or (collections.deque(maxlen=KEEP), collections.deque(maxlen=KEEP))
            for h, r in zip(hist[d], rates):
                self._push(h, r)
            rows.append({"dev": d, "rx": rates[0], "tx": rates[1],
                         "rx_hist": list(hist[d][0]), "tx_hist": list(hist[d][1])})
        self._net, self._net_hist = cur, hist
        # 8분 합으로 세운다 — 이번 회차 속도로 세우면 비슷한 두 장치가 회차마다 자리를 바꾼다
        return sorted(rows, key=lambda r: (-sum(x or 0 for x in r["rx_hist"] + r["tx_hist"]), r["dev"]))

    def _temp(self):
        milli = lambda tail: int(self._text(self._temp_at + tail)) / 1000    # noqa: E731
        for _ in range(2):                  # 찾아 둔 자리에서 못 읽으면 한 번 다시 찾는다(드라이버를 다시 실으면 번호가 바뀐다)
            if self._temp_at is None:
                self._temp_at = _try(self._find_temp)
            if self._temp_at is None:
                return None
            now = _try(milli, "_input")
            if now is not None:
                return {"now": now, "high": _try(milli, "_max")}
            self._temp_at = None
        return None

    def _find_temp(self):
        """`coretemp` 의 `Package id 0` 자리. hwmon 번호는 부팅마다 바뀌어 이름으로 찾는다."""
        root = os.path.join(self._sys, "class/hwmon")
        for d in sorted(self._fs.listdir(root)):
            if (_try(self._text, root, d, "name") or "").strip() != "coretemp":
                continue
            for f in sorted(self._fs.listdir(os.path.join(root, d))):
                if f.endswith("_label") and (_try(self._text, root, d, f) or "").strip() == "Package id 0":
                    return os.path.join(root, d, f.removesuffix("_label"))
        return None

    def _asking(self, now):
        """프로세스를 훑을까 — `_lock` 을 쥔 채 부른다."""
        return self._asked is not None and now - self._asked < PROC_KEEP_S

    def _scan(self):
        """지금 프로세스 — `{(pid, 시작 틱): 쓴 틱}`, `{같은 열쇠: (이름, rss 쪽)}`."""
        ticks, names = {}, {}
        read = self._fs.read_bytes
        for pid in _try(self._fs.listdir, self._proc) or ():
            if not pid.isdigit():
                continue
            try:
                name, used, rss, start = proc_stat(read(f"{self._proc}/{pid}/stat"))
            except _BAD:                    # 목록을 뜬 뒤에 끝난 프로세스
                continue
            ticks[int(pid), start] = used
            names[int(pid), start] = name, rss
        return ticks, names

    def walk(self, now):
        """물음이 살아 있으면 프로세스를 한 번 훑는다. 아니면 바탕과 순위를 버린다."""
        with self._lock:
            if not self._asking(now):
                self._base, self._procs, self._table = None, {"state": "off", "by_cpu": []}, _NO_TABLE
                return
        dt = None if self._base is None else now - self._base[0]
        if dt is not None and 0 <= dt < PROC_MIN_S:
            return
        ticks, names = self._scan()
        top = rows = None
        if ticks and dt is not None and 0 < dt <= self.gap:
            top, rows = self._rank(ticks, names, dt)
        self._base = (now, ticks) if ticks else None
        table = _NO_TABLE if rows is None else {"at": self._wall(), "count": len(rows), "rows": rows}
        with self._lock:
            self._procs = {"state": "measuring" if top is None else "ready", "by_cpu": top or []}
            self._table = table

    def _rank(self, ticks, names, dt):
        """(이름으로 묶어 CPU 를 많이 쓴 `TOP` 개, 프로세스별 `Proc` 튜플 — cpu 큰 순). CPU 는 코어 하나가 100% 다."""
        was = self._base[1]
        newest = max(start for _, start in was)
        by, procs = {}, []
        for key, used in ticks.items():
            # 앞 훑기에 없던 것은 그 뒤에 태어났으면 쓴 틱이 모두 이 사이의 것이다. 더 오래됐으면 앞에서 못 읽은 것이라 안 센다.
            d = max(0, used - was.get(key, 0 if key[1] >= newest else used))
            name, rss = names[key]
            r = by.setdefault(name, [0, 0, 0])
            r[0] += 1
            r[1] += d
            r[2] += rss
            procs.append(Proc(key[0], key[1], name, d * 100 / self.hz / dt, rss * self.page))
        rows = [{"name": k, "n": n, "cpu": t * 100 / self.hz / dt, "rss": rss * self.page} for k, (n, t, rss) in by.items()]
        top = sorted(rows, key=lambda r: (-r["cpu"], -r["rss"], r["name"]))[:TOP]
        return top, tuple(sorted(procs, key=lambda p: (-p.cpu, -p.rss, p.pid)))


SAMPLER = Sampler()     # 스레드를 안 띄운 프로세스(시험·도구·짓기)에서는 빈 값에 머문다


def _loop(s):
    """`TICK_S` 마다 한 회차. 그 사이에 깨우면 프로세스만 훑는다 — 총량 고리의 간격을 지킨다."""
    due = s.clock()
    while True:
        try:
            now = s.clock()
            if now >= due:
                due = now + TICK_S
                s.tick(now)
            else:
                s.walk(now)
                s.gpu_first()
        except Exception:  # noqa: BLE001 — 수집기는 죽지 않는다. 다음 회차가 다시 잰다
            traceback.print_exc()
        s.wake.wait(max(0.0, due - s.clock()))
        s.wake.clear()


_THREAD = None


def start_thread():
    """콘솔이 뜰 때 부른다(`console._box_stat`) — 데몬 스레드 `box-stat`. 다시 불러도 도는 것 하나다."""
    global _THREAD
    if _THREAD is None or not _THREAD.is_alive():
        _THREAD = threading.Thread(target=_loop, args=(SAMPLER,), name="box-stat", daemon=True)
        _THREAD.start()
    return _THREAD
