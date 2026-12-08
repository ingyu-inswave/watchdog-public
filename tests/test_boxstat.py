"""타워 수집기(`boxstat.py`, 이슈 #20109) — 가짜 `/proc`·`/sys` 를 `tmp_path` 에 지어 잰다. 시각은 0 근처의 작은 수를 준다."""
import json
import sys
import threading
import time

import pytest

import boxstat
import helpers
import retention

GB = 1 << 30
T0 = 1000.0


def _cpu(name, busy, idle, iowait=0):
    # user nice system idle iowait irq softirq steal guest guest_nice — guest 는 user 에 이미 들어 있다
    return f"{name} {busy} 0 0 {idle} {iowait} 0 0 0 {busy} 0"


def _stat(*cores):
    """`cores` = [(busy, idle, iowait)] → `/proc/stat` 글. 합 줄은 코어의 합이다."""
    total = [sum(c[i] for c in cores) for i in range(3)]
    return "\n".join([_cpu("cpu ", *total), *(_cpu(f"cpu{i}", *c) for i, c in enumerate(cores)),
                      "intr 1 2 3", "ctxt 99"]) + "\n"


def _net(**devs):
    head = ("Inter-|   Receive                            |  Transmit\n"
            " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls\n")
    return head + "".join(f"{d:>6}:{rx} 7 0 0 0 0 0 0 {tx} 8 0 0 0 0 0 0\n" for d, (rx, tx) in devs.items())


def _pstat(pid, name, ticks, rss, start):
    # 14 utime · 15 stime · 22 starttime · 24 rss(쪽)
    return (f"{pid} ({name}) S 1 1 1 0 -1 4194304 10 0 0 0 {ticks - 1} 1 500 500 20 0 4 0 {start} 123456 {rss}"
            " 18446744073709551615 1 1 0 0 0\n")


class Box:
    """가짜 기계 — `proc`·`sys` 뿌리와 거기 쓰는 손잡이."""

    def __init__(self, root):
        self.proc, self.sys = root / "proc", root / "sys"
        (self.proc / "net").mkdir(parents=True)
        (self.sys / "class" / "net").mkdir(parents=True)
        (self.sys / "class" / "hwmon").mkdir()
        self.now = T0                                        # 단조 시계
        self.wall = 5e6                                      # 벽시계 — `at` 에만 쓴다
        self.put("stat", _stat((0, 0, 0), (0, 0, 0)))
        self.put("loadavg", "1.50 2.25 3.00 4/1234 5678\n")
        self.put("meminfo", "MemTotal: 1000 kB\nMemFree: 100 kB\nMemAvailable: 400 kB\nBuffers: 1 kB\n")
        self.put("net/dev", _net())

    def put(self, name, text):
        (self.proc / name).write_text(text, encoding="utf-8")

    def drop(self, name):
        (self.proc / name).unlink()

    def dev(self, name, real=True):
        d = self.sys / "class" / "net" / name
        d.mkdir()
        if real:
            (d / "device").mkdir()

    def hwmon(self, n, name, **files):
        d = self.sys / "class" / "hwmon" / f"hwmon{n}"
        d.mkdir()
        (d / "name").write_text(name + "\n")
        for k, v in files.items():
            (d / k).write_text(f"{v}\n")
        return d

    def ps(self, pid, name, ticks, rss=1, start=1):
        (self.proc / str(pid)).mkdir(exist_ok=True)
        self.put(f"{pid}/stat", _pstat(pid, name, ticks, rss, start))

    def gone(self, pid):
        (self.proc / str(pid) / "stat").unlink()
        (self.proc / str(pid)).rmdir()


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setattr(boxstat, "HZ", 100)
    monkeypatch.setattr(boxstat, "PAGE", 4096)
    return Box(tmp_path)


@pytest.fixture
def s(box):
    return boxstat.Sampler(proc=str(box.proc), sys=str(box.sys), clock=lambda: box.now, wall=lambda: box.wall)


# ── 읽기 함수 ───────────────────────────────────────────────────────────────────

def test_cpu_ticks_counts_iowait_as_idle_and_guest_once():
    got = boxstat.cpu_ticks("cpu  10 20 30 400 50 6 7 8 10 20\ncpu0 1 2 3 40 5 0 0 0 1 2\nintr 5\n")
    assert got == {"all": (81, 531), "cores": [(6, 51)]}


def test_mem_free_is_memavailable():
    assert boxstat.mem("MemTotal: 1000 kB\nMemFree: 1 kB\nMemAvailable: 400 kB\nHugePages_Total: 0\n") == {
        "used": 600 * 1024, "total": 1000 * 1024, "free": 400 * 1024}


def test_load_and_net_text():
    assert boxstat.load("1.50 2.25 3.00 4/1234 5678\n") == (1.5, 2.25, 3.0)
    assert boxstat.net(_net(lo=(5, 5), eno1=(123, 456))) == {"lo": (5, 5), "eno1": (123, 456)}


@pytest.mark.parametrize("name", ["java", "tmux: server", "(sd-pam)", "a) S 1 (b", "한글"])
def test_proc_stat_reads_names_with_parens_and_spaces(name):
    assert boxstat.proc_stat(_pstat(42, name, 300, 17, 9000).encode()) == (name, 300, 17, 9000)


# ── 총량 ────────────────────────────────────────────────────────────────────────

def test_view_before_any_tick(s):
    v = s.view()
    assert v == {"at": None, "cores": None, "cpu": None, "core_pct": [], "cpu_hist": [], "load": None, "temp": None,
                 "mem": None, "disk": None, "net": [], "procs": {"state": "off", "by_cpu": []}}


def test_first_tick_has_totals_but_no_rates(box, s, monkeypatch):
    row = {"path": "/", "pct": 50, "used": GB, "size": 2 * GB, "avail": GB}
    asked = []
    monkeypatch.setattr(retention, "df_rows", lambda paths: asked.append(paths) or [row])
    s.tick(T0)
    v = s.view()
    assert (v["at"], v["cores"], v["cpu"], v["core_pct"], v["cpu_hist"]) == (box.wall, 2, None, [None, None], [None])
    assert v["load"] == (1.5, 2.25, 3.0) and v["mem"]["used"] == 600 * 1024
    assert v["disk"] == row and asked == [["/"]]


def test_cpu_pct_is_the_delta_between_samples(box, s):
    box.put("stat", _stat((100, 900, 0), (0, 1000, 0)))
    s.tick(T0)
    box.put("stat", _stat((175, 915, 10), (0, 1100, 0)))     # 코어 0 은 75/100(iowait 10 은 쉰 것), 코어 1 은 0/100
    s.tick(T0 + 5)
    v = s.view()
    assert v["core_pct"] == [75.0, 0.0] and v["cpu"] == 37.5 and v["cpu_hist"] == [None, 37.5]


def test_cpu_pct_stays_in_range_when_iowait_goes_back(box, s):
    box.put("stat", _stat((0, 0, 50)))
    s.tick(T0)
    box.put("stat", _stat((100, 0, 40)))                     # 커널의 iowait 은 줄기도 한다
    s.tick(T0 + 5)
    assert s.view()["cpu"] == 100.0


def test_core_count_change_drops_core_rates_only(box, s):
    s.tick(T0)
    box.put("stat", _stat((50, 50, 0)))
    s.tick(T0 + 5)
    v = s.view()
    assert v["cores"] == 1 and v["core_pct"] == [None] and v["cpu"] == 50.0


def test_history_keeps_the_last_96_oldest_first(box, s):
    busy = idle = 0
    for i in range(100):
        busy, idle = busy + i, idle + 100 - i
        box.put("stat", _stat((busy, idle, 0)))
        s.tick(T0 + 5 * i)
    h = s.view()["cpu_hist"]
    assert len(h) == 96 and h == [float(i) for i in range(4, 100)]


# ── 네트워크 ────────────────────────────────────────────────────────────────────

def test_net_rates_use_elapsed_time_and_real_devices_only(box, s):
    for d in ("eno1", "wlan0"):
        box.dev(d)
    for d in ("lo", "wg0", "docker0"):
        box.dev(d, real=False)
    box.put("net/dev", _net(lo=(0, 0), eno1=(1000, 0), wlan0=(0, 0), wg0=(0, 0), docker0=(0, 0)))
    s.tick(T0)
    assert [(n["dev"], n["rx"], n["tx"]) for n in s.view()["net"]] == [("eno1", None, None), ("wlan0", None, None)]
    box.put("net/dev", _net(lo=(9, 9), eno1=(1800, 80), wlan0=(8000, 800), wg0=(9, 9), docker0=(9, 9)))
    s.tick(T0 + 8)                                           # 5초가 아니라 실제로 지난 8초로 나눈다
    assert s.view()["net"] == [
        {"dev": "wlan0", "rx": 1000.0, "tx": 100.0, "rx_hist": [None, 1000.0], "tx_hist": [None, 100.0]},
        {"dev": "eno1", "rx": 100.0, "tx": 10.0, "rx_hist": [None, 100.0], "tx_hist": [None, 10.0]}]


def test_net_order_is_by_the_eight_minutes_not_this_sample(box, s):
    """비슷한 두 장치가 회차마다 자리를 바꾸면 판의 장치 줄이 5초마다 뒤집힌다."""
    for d in ("eno1", "wlan0"):
        box.dev(d)
    rx, seen = {"eno1": 0, "wlan0": 0}, []
    for i, (a, b) in enumerate([(0, 0), (50000, 1000), (10, 900), (900, 10), (10, 900)]):
        rx["eno1"] += a
        rx["wlan0"] += b
        box.put("net/dev", _net(**{d: (n, 0) for d, n in rx.items()}))
        s.tick(T0 + 5 * i)
        seen.append([n["dev"] for n in s.view()["net"]])
    assert seen == [["eno1", "wlan0"]] * 5


def test_net_device_reset_drops_only_that_sample(box, s):
    box.dev("eno1")
    box.dev("wlan0")
    for i, (a, b) in enumerate([((5000, 5000), (0, 0)), ((10, 6000), (50, 50)), ((60, 6050), (100, 100))]):
        box.put("net/dev", _net(eno1=a, wlan0=b))
        s.tick(T0 + 5 * i)
    by = {n["dev"]: n for n in s.view()["net"]}
    assert by["eno1"]["rx_hist"] == [None, None, 10.0] and by["eno1"]["tx_hist"] == [None, None, 10.0]
    assert by["wlan0"]["rx_hist"] == [None, 10.0, 10.0]


def test_net_device_that_left_is_gone(box, s):
    box.dev("eno1")
    box.dev("usb0")
    box.put("net/dev", _net(eno1=(0, 0), usb0=(0, 0)))
    s.tick(T0)
    box.put("net/dev", _net(eno1=(5, 5)))
    s.tick(T0 + 5)
    assert [n["dev"] for n in s.view()["net"]] == ["eno1"]


@pytest.mark.parametrize("gap", [3600, 0])
def test_absurd_gap_makes_no_rate(box, s, gap):
    """콘솔이 오래 멈췄다 돌면 그 표본은 바탕만 잡고, 다음 표본부터 다시 낸다."""
    box.dev("eno1")
    for at, n in ((T0, 0), (T0 + gap, 1000), (T0 + gap + 5, 1500)):
        box.put("stat", _stat((n, n, 0)))
        box.put("net/dev", _net(eno1=(n, n)))
        s.tick(at)
    v = s.view()
    assert v["cpu_hist"] == [None, None, 50.0] and v["net"][0]["rx_hist"] == [None, None, 100.0]


def test_wall_clock_step_back_changes_only_at(box, s):
    """시각 맞춤이 사이에 벽시계를 3초 뒤로 돌려도 속도·프로세스 CPU·묻는 창은 단조 시계의 5초로 센다."""
    box.dev("eno1")
    box.put("net/dev", _net(eno1=(0, 0)))
    box.ps(1, "java", 100)
    s.procs_wanted()
    s.tick(T0)
    box.wall -= 3
    box.now = T0 + 5
    box.put("net/dev", _net(eno1=(500, 50)))
    box.put("stat", _stat((50, 50, 0), (0, 100, 0)))
    box.ps(1, "java", 600)
    s.tick(T0 + 5)
    v = s.view()
    assert v["at"] == box.wall and v["cpu"] == 25.0 and (v["net"][0]["rx"], v["net"][0]["tx"]) == (100.0, 10.0)
    assert v["procs"]["state"] == "ready" and v["procs"]["by_cpu"][0]["cpu"] == 100.0


def test_process_rank_needs_a_base_within_the_gap(box, s):
    box.ps(1, "java", 100)
    _ask(box, s, T0)
    s.walk(T0)
    box.ps(1, "java", 600)
    _ask(box, s, T0 + 31)                                    # 멈춘 사이에 물음은 새로 왔다
    s.walk(T0 + 31)
    assert s.view()["procs"] == {"state": "measuring", "by_cpu": []}


# ── 온도 ────────────────────────────────────────────────────────────────────────

def test_temp_is_the_package_input_found_by_name(box, s):
    box.hwmon(0, "nvme", temp1_label="Package id 0", temp1_input=11000)
    d = box.hwmon(5, "coretemp", temp1_label="Core 0", temp1_input=40000, temp1_max=1000,
                  temp2_label="Package id 0", temp2_input=61500, temp2_max=80000)
    s.tick(T0)
    assert s.view()["temp"] == {"now": 61.5, "high": 80.0}
    d.rename(d.with_name("hwmon3"))                          # 번호가 바뀌어도 이름으로 다시 찾는다
    s.tick(T0 + 5)
    assert s.view()["temp"] == {"now": 61.5, "high": 80.0}


def test_temp_without_sensor_or_threshold(box, s):
    s.tick(T0)
    assert s.view()["temp"] is None
    box.hwmon(1, "coretemp", temp1_label="Package id 0", temp1_input=50000)
    s.tick(T0 + 5)
    assert s.view()["temp"] == {"now": 50.0, "high": None}


# ── 프로세스 ────────────────────────────────────────────────────────────────────

def _ask(box, s, at):
    box.now = at
    s.procs_wanted()


def test_procs_are_not_walked_until_asked(box, s, monkeypatch):
    monkeypatch.setattr(boxstat, "proc_stat", lambda raw: pytest.fail("묻지 않았는데 훑었다"))
    box.ps(1, "init", 10)
    s.tick(T0)
    assert s.view()["procs"] == {"state": "off", "by_cpu": []}


def test_procs_group_by_name_after_a_first_measuring_walk(box, s):
    box.ps(1, "java", 1000, rss=10)
    box.ps(2, "java", 500, rss=20)
    box.ps(3, "tmux: server", 100, rss=5)
    _ask(box, s, T0)
    assert s.view()["procs"] == {"state": "measuring", "by_cpu": []}
    s.tick(T0)
    assert s.view()["procs"] == {"state": "measuring", "by_cpu": []}
    box.ps(1, "java", 2000, rss=10)                          # 10초에 1000틱 = 10 CPU초 = 코어 하나
    box.ps(2, "java", 1000, rss=20)
    box.ps(3, "tmux: server", 110, rss=5)
    s.tick(T0 + 10)
    assert s.view()["procs"] == {"state": "ready", "by_cpu": [
        {"name": "java", "n": 2, "cpu": 150.0, "rss": 30 * 4096},
        {"name": "tmux: server", "n": 1, "cpu": 1.0, "rss": 5 * 4096}]}


def test_procs_show_at_most_five(box, s):
    for i in range(1, 9):
        box.ps(i, f"p{i}", 10)
    _ask(box, s, T0)
    s.tick(T0)
    for i in range(1, 9):
        box.ps(i, f"p{i}", 10 + i * 10)
    s.tick(T0 + 5)
    assert [r["name"] for r in s.view()["procs"]["by_cpu"]] == ["p8", "p7", "p6", "p5", "p4"]


def test_procs_reused_pid_new_and_gone(box, s):
    box.ps(1, "old", 90000, start=10)
    box.ps(2, "gone", 500)
    _ask(box, s, T0)
    s.tick(T0)
    box.ps(1, "fresh", 50, start=99)                         # 같은 pid, 다른 프로세스 — 앞 것과 빼면 음수가 된다
    box.gone(2)
    box.ps(3, "born", 25, start=99)                          # 훑기 사이에 태어났다 — 쓴 틱이 모두 이 사이의 것이다
    (box.proc / "4").mkdir()                                 # 목록에는 있는데 읽기 전에 죽었다
    box.ps(5, "missed", 70000, start=5)                      # 앞 훑기보다 오래됐는데 거기 없었다(못 읽었다) — 평생 쓴 틱을 안 싣는다
    s.tick(T0 + 5)
    got = {r["name"]: r["cpu"] for r in s.view()["procs"]["by_cpu"]}
    assert got == {"fresh": 10.0, "born": 5.0, "missed": 0.0}


def test_procs_stop_15s_after_the_last_ask(box, s):
    box.ps(1, "java", 10)
    _ask(box, s, T0)
    for at in (T0, T0 + 5, T0 + 10, T0 + 14):
        s.tick(at)
    assert s.view()["procs"]["state"] == "ready"
    s.tick(T0 + 15)
    assert s.view()["procs"] == {"state": "off", "by_cpu": []}
    _ask(box, s, T0 + 100)                                   # 다시 물으면 옛 바탕이 아니라 처음부터 잰다
    s.tick(T0 + 100)
    assert s.view()["procs"]["state"] == "measuring"


def test_procs_walks_too_close_keep_the_base(box, s):
    """깨워서 훑은 직후 제 차례가 오면 사이가 너무 짧다 — 바탕을 두고 다음 차례에 낸다."""
    box.ps(1, "java", 100)
    _ask(box, s, T0)
    s.walk(T0)
    box.ps(1, "java", 110)
    s.tick(T0 + 0.1)
    assert s.view()["procs"]["state"] == "measuring"
    box.ps(1, "java", 600)
    s.tick(T0 + 5)
    assert s.view()["procs"]["by_cpu"][0]["cpu"] == 100.0


# ── 못 읽을 때 ──────────────────────────────────────────────────────────────────

def test_missing_proc_gives_none_not_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(retention, "df_rows", lambda paths: [])
    s = boxstat.Sampler(proc=str(tmp_path / "no"), sys=str(tmp_path / "no"), clock=lambda: T0, wall=lambda: 7.0)
    s.procs_wanted()
    s.tick(T0)
    s.tick(T0 + 5)
    v = s.view()
    assert [v[k] for k in ("cores", "cpu", "load", "temp", "mem", "disk")] == [None] * 6
    assert v["at"] == 7.0 and v["core_pct"] == [] and v["net"] == [] and v["cpu_hist"] == [None, None]
    assert v["procs"] == {"state": "measuring", "by_cpu": []}


def test_one_broken_value_leaves_the_others(box, s):
    box.dev("eno1")
    box.put("net/dev", _net(eno1=(0, 0)))
    s.tick(T0)
    box.put("meminfo", "MemTotal: 1000 kB\n")                # MemAvailable 이 없다
    box.put("loadavg", "깨진 글")
    box.drop("net/dev")
    box.put("stat", _stat((50, 50, 0), (0, 100, 0)))
    s.tick(T0 + 5)
    v = s.view()
    assert v["mem"] is None and v["load"] is None and v["cpu"] == 25.0
    assert v["net"] == [{"dev": "eno1", "rx": None, "tx": None, "rx_hist": [None, None], "tx_hist": [None, None]}]


@pytest.mark.parametrize("err", [OSError("statvfs"), ValueError("깨진 값")])
def test_disk_error_leaves_the_others(box, s, monkeypatch, err):
    def boom(paths):
        raise err
    s.tick(T0)
    monkeypatch.setattr(retention, "df_rows", boom)
    box.put("stat", _stat((50, 50, 0), (0, 100, 0)))
    s.tick(T0 + 5)
    v = s.view()
    assert v["disk"] is None and v["cpu"] == 25.0 and v["mem"]["used"] == 600 * 1024


# ── 읽는 쪽과 스레드 ────────────────────────────────────────────────────────────

def test_view_is_a_copy_and_json_ready(box, s):
    box.dev("eno1")
    box.put("net/dev", _net(eno1=(0, 0)))
    s.tick(T0)
    v = s.view()
    json.dumps(v)
    v["cpu_hist"].append(1)
    v["mem"]["used"] = 0
    v["net"][0]["rx_hist"].append(1)
    v["procs"]["by_cpu"].append(1)
    w = s.view()
    assert w["cpu_hist"] == [None] and w["mem"]["used"] and w["net"][0]["rx_hist"] == [None]
    assert w["procs"]["by_cpu"] == []


class _Stop(BaseException):
    """고리를 끝내는 시험 몫 — 고리는 `Exception` 을 삼킨다."""


def test_loop_walks_promptly_when_asked_and_survives_errors():
    """총량은 5초 차례에만, 깨우면 프로세스만 훑는다. 회차가 넘어져도 고리는 돈다."""
    t, did = [0.0], []

    class Wake:
        steps = iter([2.0, 3.0, 5.0])                        # 2초에 누가 물어 깨웠고, 나머지는 차례가 찼다

        def wait(self, timeout):
            try:
                step = next(self.steps)
            except StopIteration:
                raise _Stop from None
            assert 0 <= step <= timeout
            t[0] += step

        def clear(self):
            pass

    class Fake:
        wake = Wake()

        def clock(self):                                     # 차례도 회차의 `now` 도 수집기의 시계 하나다
            return T0 + t[0]

        def tick(self, now):
            did.append(("tick", now))
            raise RuntimeError("회차가 넘어졌다")

        def walk(self, now):
            did.append(("walk", now))

    with pytest.raises(_Stop):
        boxstat._loop(Fake())
    assert did == [("tick", T0), ("walk", T0 + 2), ("tick", T0 + 5), ("tick", T0 + 10)]


def test_default_clocks_are_monotonic_and_wall():
    s = boxstat.Sampler()
    assert s.clock is time.monotonic and s._wall is time.time


def test_readers_and_the_sampler_thread_do_not_trip(box, s):
    """한 스레드가 재는 동안 다른 스레드가 묻고 읽는다 — 어느 쪽도 안 넘어지고, 읽은 것은 늘 한 회차의 값이다."""
    box.dev("eno1")
    for i in range(1, 4):
        box.ps(i, f"p{i}", 100)
    enough = {"재기": threading.Event(), "읽기": threading.Event()}     # 저마다 제 몫을 채우고도 상대가 채울 때까지 돈다
    errs, count = [], {"재기": 0, "읽기": 0}

    def sampler():
        n = count["재기"]
        box.now += 20 if n % 5 == 0 else 5                   # 가끔 묻는 창이 닫혀 off 로도 간다
        box.put("stat", _stat((n, n, 0), (0, 2 * n, 0)))
        box.put("net/dev", _net(eno1=(n, n)))
        (s.walk if n % 3 == 0 else s.tick)(box.now)

    def reader():
        s.procs_wanted()
        v = s.view()
        json.dumps(v)
        assert v["procs"]["state"] in ("off", "measuring", "ready")
        assert v["procs"]["state"] == "ready" or v["procs"]["by_cpu"] == []
        assert v["at"] is None or v["cpu_hist"][-1] == v["cpu"]

    def run(who, fn, least):
        try:
            while not errs and not all(e.is_set() for e in enough.values()):
                count[who] += 1
                fn()
                if count[who] >= least:
                    enough[who].set()
        except BaseException as e:  # noqa: BLE001 — 스레드의 실패를 시험으로 옮긴다
            errs.append(e)

    was = sys.getswitchinterval()
    sys.setswitchinterval(1e-5)                              # 두 스레드를 잘게 번갈아 돌린다
    try:
        ths = [threading.Thread(target=run, args=a, daemon=True)
               for a in (("재기", sampler, 200), ("읽기", reader, 300))]
        for th in ths:
            th.start()
        for th in ths:
            th.join(30)
    finally:
        sys.setswitchinterval(was)
    assert errs == [] and not any(th.is_alive() for th in ths)
    assert count["재기"] >= 200 and count["읽기"] >= 300


def test_asking_wakes_the_thread_only_when_off(box, s):
    assert not s.wake.is_set()
    _ask(box, s, T0)
    assert s.wake.is_set()
    s.wake.clear()
    _ask(box, s, T0 + 1)
    assert not s.wake.is_set()


def test_start_thread_is_a_named_daemon_on_the_singleton(monkeypatch):
    got, ran = [], threading.Event()
    monkeypatch.setattr(boxstat, "_loop", lambda s: (got.append(s), ran.set()))
    th = boxstat.start_thread()
    th.join(5)
    assert th.name == "box-stat" and th.daemon and ran.is_set() and got == [boxstat.SAMPLER]


def test_start_thread_twice_is_one_thread(monkeypatch):
    """수집기는 스레드 하나만 만진다 — 둘이 재면 앞 표본을 서로 덮는다."""
    stop = threading.Event()
    monkeypatch.setattr(boxstat, "_THREAD", None)
    monkeypatch.setattr(boxstat, "_loop", lambda s: stop.wait(5))
    a, b = boxstat.start_thread(), boxstat.start_thread()
    stop.set()
    a.join(5)
    assert a is b


def test_console_main_starts_the_sampler(monkeypatch, _no_console_threads):
    from test_indexer import _run_main
    _run_main(monkeypatch)
    assert "box-stat" in _no_console_threads
    monkeypatch.setattr(boxstat, "start_thread", lambda: "th")
    assert helpers._REAL_BOX_STAT() == "th"                  # autouse `_no_console_threads` 가 덮은 진짜
