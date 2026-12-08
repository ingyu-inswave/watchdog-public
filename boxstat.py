"""타워 수집기(이슈 #20109) — 데스크톱 상태 표시줄이 읽는 이 기계의 CPU·메모리·온도·디스크·네트워크 값.

콘솔 안 데몬 스레드(`box-stat`)가 `TICK_S` 마다 총량을 재어 최근 `KEEP` 개(8분)를 메모리에 든다. 읽는 쪽은
`SAMPLER.view()` 하나고 사본을 준다. 총량 한 번은 1ms 안쪽이라 늘 재지만, 프로세스 훑기는 900개에 20ms 안팎이라
**누가 물을 때만**(`procs_wanted`) 한다 — 마지막 물음 뒤 `PROC_KEEP_S` 초 동안이다.

- 사용률과 속도는 앞 표본과의 차다. 그래서 첫 표본과, 앞 표본이 `GAP_S` 보다 먼 표본은 None 이다.
- 사이는 단조 시계로 잰다 — 벽시계는 시각 맞춤에 튀고 절전 동안에도 간다. 벽시계는 `view()["at"]` 하나뿐이다.
- 못 읽은 값만 None 이다. `/proc` 이 없는 기계에서도 스레드는 돈다.
- 값은 콘솔 프로세스 메모리에만 있다. 짓기 프로세스(`prebuild_worker`)가 그리는 화면에서 부르면 늘 빈 값이다.
"""
import collections
import copy
import os
import threading
import time
import traceback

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
_BAD = (OSError, ValueError, LookupError)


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
    """`/proc/meminfo` → 바이트. 남은 것은 `MemAvailable`(비울 수 있는 캐시를 넣은 값)이다."""
    kv = dict(ln.split(":", 1) for ln in text.splitlines() if ":" in ln)
    total, free = (int(kv[k].split()[0]) * 1024 for k in ("MemTotal", "MemAvailable"))
    return {"used": total - free, "total": total, "free": free}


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


def _pct(was, cur):
    """두 (busy, total) 사이의 사용률. 커널의 `iowait` 은 줄기도 해서 0~100 으로 묶는다."""
    total = cur[1] - was[1]
    return min(100.0, max(0.0, (cur[0] - was[0]) * 100 / total)) if total > 0 else None


def _read(*parts):
    with open(os.path.join(*parts), encoding="utf-8", errors="replace") as f:
        return f.read()


def _try(fn, *a):
    try:
        return fn(*a)
    except _BAD:
        return None


class Sampler:
    """`tick`·`walk` 는 수집 스레드 하나만 부른다. `view`·`procs_wanted` 는 아무 요청 스레드나 부른다.

    `now` 는 `clock`(단조 시계)의 값이다 — 고리(`_loop`)도 같은 `clock` 을 쓴다."""

    def __init__(self, *, proc="/proc", sys="/sys", clock=time.monotonic, wall=time.time):
        self._proc, self._sys, self.clock, self._wall = proc, sys, clock, wall
        self.wake = threading.Event()
        self._lock = threading.Lock()       # `_asked`·`_procs` 몫 — 두 쪽이 함께 쓴다
        self._at = self._cpu = self._net = None     # 앞 표본
        self._cpu_hist = collections.deque(maxlen=KEEP)
        self._net_hist = {}                 # 장치 → (rx 고리, tx 고리)
        self._temp_at = None                # 찾아 둔 센서 파일의 앞머리 `…/hwmonN/tempM`
        self._asked = None
        self._base = None                   # 앞 훑기 (시각, {(pid, 시작 틱): 쓴 틱})
        self._procs = {"state": "off", "by_cpu": []}
        # 회차마다 통째로 갈아 끼우고 고치지 않는다 — 읽는 쪽이 잠금 없이 한 회차의 값을 본다
        self._totals = {"at": None, "cores": None, "cpu": None, "core_pct": [], "cpu_hist": [], "load": None,
                        "temp": None, "mem": None, "disk": None, "net": []}

    def view(self):
        out = copy.deepcopy(self._totals)
        with self._lock:
            out["procs"] = copy.deepcopy(self._procs)
        return out

    def procs_wanted(self):
        """타워 판이 물었다 — `PROC_KEEP_S` 동안 프로세스를 훑는다. 꺼져 있었으면 스레드를 깨워 바로 첫 훑기를 한다."""
        with self._lock:
            self._asked = self.clock()
            if self._procs["state"] != "off":
                return
            self._procs = {"state": "measuring", "by_cpu": []}
        self.wake.set()

    def tick(self, now):
        """한 회차 — 총량을 재고, 물음이 살아 있으면 프로세스도 훑는다."""
        dt = None if self._at is None else now - self._at
        if dt is not None and not 0 < dt <= GAP_S:
            dt = None
        cpu = _try(lambda: cpu_ticks(_read(self._proc, "stat")))
        pct, cores = self._cpu_pct(cpu, dt)
        self._cpu_hist.append(pct)
        self._totals = {
            "at": self._wall(), "cores": len(cores) or None, "cpu": pct, "core_pct": cores, "cpu_hist": list(self._cpu_hist),
            "load": _try(lambda: load(_read(self._proc, "loadavg"))), "temp": self._temp(),
            "mem": _try(lambda: mem(_read(self._proc, "meminfo"))), "disk": _try(lambda: retention.df_rows(["/"])[0]),
            "net": self._net_rows(dt)}
        self._at, self._cpu = now, cpu
        self.walk(now)

    def _cpu_pct(self, cur, dt):
        if cur is None:
            return None, []
        was, n = self._cpu, len(cur["cores"])
        if was is None or dt is None:
            return None, [None] * n
        same = len(was["cores"]) == n       # 코어를 켜고 끄면 자리가 밀린다
        return (_pct(was["all"], cur["all"]),
                [_pct(a, b) for a, b in zip(was["cores"], cur["cores"])] if same else [None] * n)

    def _net_rows(self, dt):
        """실물 장치(`/sys/class/net/<dev>/device` 가 있는 것)만 — `wg0`·`docker0`·`veth*` 를 더하면 같은 바이트를 두 번 센다."""
        was, cur = self._net or {}, _try(lambda: net(_read(self._proc, "net/dev")))
        if cur is None:
            devs = list(self._net_hist)     # 이번만 못 읽었다 — 알던 장치를 빈 값으로 잇는다
        else:
            cur = {d: v for d, v in cur.items() if os.path.exists(os.path.join(self._sys, "class/net", d, "device"))}
            devs = list(cur)
        hist, rows = {}, []
        for d in devs:
            a, b = was.get(d), (cur or {}).get(d)
            rates = None, None
            if dt and a and b and b[0] >= a[0] and b[1] >= a[1]:    # 줄었으면 장치가 다시 섰다 — 이 표본은 버린다
                rates = (b[0] - a[0]) / dt, (b[1] - a[1]) / dt
            hist[d] = self._net_hist.get(d) or (collections.deque(maxlen=KEEP), collections.deque(maxlen=KEEP))
            for h, r in zip(hist[d], rates):
                h.append(r)
            rows.append({"dev": d, "rx": rates[0], "tx": rates[1],
                         "rx_hist": list(hist[d][0]), "tx_hist": list(hist[d][1])})
        self._net, self._net_hist = cur, hist
        # 8분 합으로 세운다 — 이번 회차 속도로 세우면 비슷한 두 장치가 회차마다 자리를 바꾼다
        return sorted(rows, key=lambda r: (-sum(x or 0 for x in r["rx_hist"] + r["tx_hist"]), r["dev"]))

    def _temp(self):
        milli = lambda tail: int(_read(self._temp_at + tail)) / 1000    # noqa: E731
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
        for d in sorted(os.listdir(root)):
            if (_try(_read, root, d, "name") or "").strip() != "coretemp":
                continue
            for f in sorted(os.listdir(os.path.join(root, d))):
                if f.endswith("_label") and (_try(_read, root, d, f) or "").strip() == "Package id 0":
                    return os.path.join(root, d, f.removesuffix("_label"))
        return None

    def walk(self, now):
        """물음이 살아 있으면 프로세스를 한 번 훑는다. 아니면 바탕과 순위를 버린다."""
        with self._lock:
            if self._asked is None or now - self._asked >= PROC_KEEP_S:
                self._base, self._procs = None, {"state": "off", "by_cpu": []}
                return
        dt = None if self._base is None else now - self._base[0]
        if dt is not None and 0 <= dt < PROC_MIN_S:
            return
        ticks, names = {}, {}
        for pid in _try(os.listdir, self._proc) or ():
            if not pid.isdigit():
                continue
            try:
                with open(f"{self._proc}/{pid}/stat", "rb", 0) as f:
                    name, used, rss, start = proc_stat(f.read())
            except _BAD:                    # 목록을 뜬 뒤에 끝난 프로세스
                continue
            ticks[int(pid), start] = used
            names[int(pid), start] = name, rss
        rows = None
        if ticks and dt is not None and 0 < dt <= GAP_S:
            rows = self._rank(ticks, names, dt)
        self._base = (now, ticks) if ticks else None
        with self._lock:
            self._procs = {"state": "measuring" if rows is None else "ready", "by_cpu": rows or []}

    def _rank(self, ticks, names, dt):
        """이름으로 묶어 CPU 를 많이 쓴 `TOP` 개. CPU 는 코어 하나가 100% 다."""
        was = self._base[1]
        newest = max(start for _, start in was)
        by = {}
        for key, used in ticks.items():
            # 앞 훑기에 없던 것은 그 뒤에 태어났으면 쓴 틱이 모두 이 사이의 것이다. 더 오래됐으면 앞에서 못 읽은 것이라 안 센다.
            d = used - was.get(key, 0 if key[1] >= newest else used)
            name, rss = names[key]
            r = by.setdefault(name, [0, 0, 0])
            r[0] += 1
            r[1] += max(0, d)
            r[2] += rss
        rows = [{"name": k, "n": n, "cpu": t * 100 / HZ / dt, "rss": rss * PAGE} for k, (n, t, rss) in by.items()]
        return sorted(rows, key=lambda r: (-r["cpu"], -r["rss"], r["name"]))[:TOP]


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
