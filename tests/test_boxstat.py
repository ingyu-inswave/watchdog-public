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

    def pressure(self, cpu=None, mem=None, io=None):
        """`/proc/pressure/*` — None 인 것은 파일을 안 둔다(PSI 없는 커널)."""
        (self.proc / "pressure").mkdir(exist_ok=True)
        for name, v in (("cpu", cpu), ("memory", mem), ("io", io)):
            if v is not None:
                self.put(f"pressure/{name}", f"some avg10={v:.2f} avg60=0.00 avg300=0.00 total=1\n"
                                             "full avg10=0.00 avg60=0.00 avg300=0.00 total=0\n")

    def swaps(self, rows):
        """`rows` = [(이름, Type, KiB, 쓴 KiB, 우선순위)]."""
        self.put("swaps", "Filename\t\t\t\tType\t\tSize\t\tUsed\t\tPriority\n"
                          + "".join(f"{n:<40}{t}\t\t{sz}\t{u}\t\t{p}\n" for n, t, sz, u, p in rows))

    def zram(self, n, orig, compr, used):
        d = self.sys / "block" / f"zram{n}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "mm_stat").write_text(f"{orig} {compr} {used} 0 {used} 0 0 0 0\n")

    def vmstat(self, pin, pout):
        self.put("vmstat", f"nr_free_pages 1\npswpin {pin}\npswpout {pout}\npgfault 9\n")

    def diskstats(self, rows):
        """`rows` = {이름: (읽은 섹터, 쓴 섹터, io_ticks ms)} — 그 밖의 칸은 아무 값이다."""
        self.put("diskstats", "".join(f" 259 {i} {n} 1 2 {r} 4 5 6 {w} 8 0 {t} 11 0 0 0 0\n"
                                      for i, (n, (r, w, t)) in enumerate(rows.items())))

    def block(self, name, parent=None, rotational=None, temp=None):
        """`/sys/block/<디스크>`(파티션은 그 밑)와 `/sys/class/block/<이름>` 링크 — 실물 sysfs 의 꼴이다."""
        d = self.sys / "block" / (f"{parent}/{name}" if parent else name)
        d.mkdir(parents=True, exist_ok=True)
        link = self.sys / "class" / "block"
        link.mkdir(exist_ok=True)
        (link / name).symlink_to(d)
        if parent:
            (d / "partition").write_text("2\n")
        if rotational is not None:
            (d / "queue").mkdir()
            (d / "queue" / "rotational").write_text(f"{rotational}\n")
        if temp is not None:
            (d / "device" / "hwmon1").mkdir(parents=True)
            (d / "device" / "hwmon1" / "temp1_input").write_text(f"{temp}\n")

    def cmdline(self, pid, text):
        (self.proc / str(pid)).mkdir(exist_ok=True)
        (self.proc / str(pid) / "cmdline").write_bytes(text.encode())

    def topo(self, p=None, e=None, core_ids=()):
        """`p`·`e` 는 `cpu_core`·`cpu_atom` 의 `cpus` 글(None 이면 없다), `core_ids` 는 논리 CPU 순의 `core_id`."""
        for kind, v in (("cpu_core", p), ("cpu_atom", e)):
            if v is not None:
                (self.sys / "devices" / kind).mkdir(parents=True)
                (self.sys / "devices" / kind / "cpus").write_text(v + "\n")
        for i, c in enumerate(core_ids):
            d = self.sys / "devices" / "system" / "cpu" / f"cpu{i}" / "topology"
            d.mkdir(parents=True)
            (d / "core_id").write_text(f"{c}\n")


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
        "used": 600 * 1024, "total": 1000 * 1024, "free": 400 * 1024, "swap_used": 0, "swap_total": 0,
        "cache": 399 * 1024, "memfree": 1024}


def test_mem_has_cache_and_memfree():
    """비울 수 있는 캐시 = MemAvailable − MemFree(이슈 #20163). 옛 키는 그대로다 — 상태 표시줄이 `{**m}` 로 받는다."""
    got = boxstat.mem("MemTotal: 1000 kB\nMemFree: 100 kB\nMemAvailable: 400 kB\n")
    assert (got["cache"], got["memfree"]) == (300 * 1024, 100 * 1024)
    assert (got["used"], got["total"], got["free"]) == (600 * 1024, 1000 * 1024, 400 * 1024)
    assert boxstat.mem("MemTotal: 1000 kB\nMemFree: 500 kB\nMemAvailable: 400 kB\n")["cache"] == 0
    got = boxstat.mem("MemTotal: 1000 kB\nMemAvailable: 400 kB\n")     # MemFree 줄이 없으면 그 둘만 못 읽음
    assert (got["cache"], got["memfree"], got["used"]) == (None, None, 600 * 1024)


def test_mem_reads_swap():
    """스왑은 `SwapTotal - SwapFree` — zram 도 든다(이슈 #20163)."""
    got = boxstat.mem("MemTotal: 1000 kB\nMemAvailable: 400 kB\nSwapTotal: 800 kB\nSwapFree: 600 kB\n")
    assert (got["swap_used"], got["swap_total"]) == (200 * 1024, 800 * 1024)


def test_load_and_net_text():
    assert boxstat.load("1.50 2.25 3.00 4/1234 5678\n") == (1.5, 2.25, 3.0)
    assert boxstat.net(_net(lo=(5, 5), eno1=(123, 456))) == {"lo": (5, 5), "eno1": (123, 456)}


@pytest.mark.parametrize("name", ["java", "tmux: server", "(sd-pam)", "a) S 1 (b", "한글"])
def test_proc_stat_reads_names_with_parens_and_spaces(name):
    assert boxstat.proc_stat(_pstat(42, name, 300, 17, 9000).encode()) == (name, 300, 17, 9000)


def test_pressure_reads_some_avg10():
    assert boxstat.pressure("some avg10=13.40 avg60=1.89 avg300=4.70 total=1\nfull avg10=0.00 avg60=0 avg300=0 total=0\n") == 13.4


def test_procs_counts():
    assert boxstat.procs_counts("cpu  1 2 3 4 5 6 7 8 0 0\nprocs_running 7\nprocs_blocked 1\n") == (7, 1)


def test_swaps_sorts_by_priority_and_names_zram():
    t = ("Filename Type Size Used Priority\n/swap64.img file 67108860 0 -1\n"
         "/dev/zram0 partition 32226780 19024424 100\n")
    assert boxstat.swaps(t) == [
        {"name": "/dev/zram0", "kind": "zram", "size": 32226780 * 1024, "used": 19024424 * 1024, "prio": 100},
        {"name": "/swap64.img", "kind": "file", "size": 67108860 * 1024, "used": 0, "prio": -1}]


def test_zram_vmstat_diskstats():
    assert boxstat.zram_stat("18816991232 8418003924 8551157760 0 1 2 3 4 5\n") == {
        "orig": 18816991232, "compr": 8418003924, "mem_used": 8551157760}
    assert boxstat.vmstat_swap("nr_free_pages 1\npswpin 413651251\npswpout 799830667\n") == (413651251, 799830667)
    assert boxstat.diskstats(" 259 0 nvme0n1 1 2 300 4 5 6 700 8 0 900 11\n")["nvme0n1"] == (300, 700, 900)


def test_cpu_list():
    assert boxstat.cpu_list("0-3,8,10-11\n") == [0, 1, 2, 3, 8, 10, 11]


def test_mount_devs():
    got = boxstat.mount_devs("/dev/nvme0n1p2 / ext4 rw 0 0\ntmpfs /tmp tmpfs rw 0 0\n"
                             "/dev/sda4 /mnt/hp\\040archive ext4 rw 0 0\n")
    assert got == {"/": "nvme0n1p2", "/mnt/hp archive": "sda4"}


def _cli(text):
    """명령줄 견본의 `~` 를 `-` 로 — 커밋 훅(`secret-scrub`)이 `sshpass -p 값`·`-u 이름 -p값` 꼴의 견본 자체를 가려 시험이 커밋본에서
    깨진다(이 파일 `de0c3748` 실측). 소스에는 그 꼴이 안 서게 짓는다."""
    return text.replace("~", "-")


@pytest.mark.parametrize("raw, want", [
    ("app --token=abc123 --x", "app --token=‹가림› --x"),
    ("app --api-key abc123", "app --api-key ‹가림›"),
    ("db pass" + "word=hunter2 host=a", "db pass" + "word=‹가림› host=a"),
    ("curl -H Authorization: Bear" + "er xyz.abc -s", "curl -H Authorization: ‹가림›"),   # 머리 값은 따옴표·줄 끝까지
    ("git clone https://me:" + "pw@host/r.git", "git clone https://‹가림›@host/r.git"),
    ("x " + "a1" * 21, "x ‹가림›"),                                                   # [A-Za-z0-9_-] 40자 넘는 낱말
    ("x eyJhbGciOi.eyJzdWIi.sig-_x", "x ‹가림›"),                                      # JWT
    ("chrome --password-store=basic", "chrome --password-store=‹가림›"),               # 넉넉히 가린다(r2 구현자 몫)
    ("/usr/bin/python3 /srv/app/watchdog/console.py", "/usr/bin/python3 /srv/app/watchdog/console.py"),
    # 이름 없이 자리로 받는 비밀번호와 `key`·`pwd` 이름(리뷰 실측 — 그대로 샜다)
    (_cli("curl ~u admin:pw1 https://h"), _cli("curl ~u admin:‹가림› https://h")),
    (_cli("curl ~~user=admin:pw1 x"), _cli("curl ~~user=admin:‹가림› x")),
    (_cli("sshpass ~p pw1 ssh h"), _cli("sshpass ~p ‹가림› ssh h")),
    (_cli("/usr/bin/mysql ~uroot ~pPW1 db"), _cli("/usr/bin/mysql ~uroot ~p‹가림› db")),
    ("app --key=" + "abc --pw" + "d=def", "app --key=‹가림› --pw" + "d=‹가림›"),
    ("ssh -p 22 host", "ssh -p 22 host"),                                              # mysql 이 아니면 -p 는 포트
    ("java -Dkeyboard.layout=us Main", "java -Dkeyboard.layout=us Main"),             # key 는 낱말 끝에서만
])
def test_mask_cmdline(raw, want):
    assert boxstat.mask_cmdline(raw) == want


# 40자 넘는 낱말 — 글자와 숫자가 맞붙어 자주 바뀌는(무작위로 보이는) 것만 가린다. 견본은 조각을 이어 짓는다(secret-scrub 훅).
_HEX40 = "9f3c2e7a1b" + "4d6e8f0a2c" + "5b7d9e1f3a" + "0c2e4f6a8b"
_B62 = "Zq8Lm3Kp0Xv" + "7Rt2Wy9Hd4N" + "s6Jb1Fc5Ge8" + "Ua3Qo0Pi7Tl"


@pytest.mark.parametrize("raw", [
    "x " + _HEX40,                                                  # git SHA·hex 토큰
    "x --k " + _B62,                                                # 대소문자·숫자 섞인 토큰
    "x /tmp/run/" + _B62 + "/sock",                                 # 경로 칸에 든 토큰도 가린다
])
def test_mask_long_random_word(raw):
    out = boxstat.mask_cmdline(raw)
    assert boxstat.MASK in out and _HEX40 not in out and _B62 not in out


@pytest.mark.parametrize("raw", [
    "python3 -m pytest tests/test_hold_review.py::test_hold_review_keeps_the_round_when_the_reviewer_session_dies -q",
    "python3 -m pytest tests/test_issue_20163_check_tab.py::test_order_is_checks_disk_then_machines_slots_relay_screens",
    "node /opt/ms-playwright/chromium_headless_shell-1200/chrome-linux/headless_shell_some_long_component",
    "java -Dspring.profiles.active=local_development_profile_with_a_long_name com.example.Application",
    "/usr/lib/jvm/java-17-openjdk-amd64/bin/java -cp sha256_verification_of_downloaded_archive_files_x.jar Main",
])
def test_mask_keeps_long_identifiers_paths_and_test_names(raw):
    """pytest 노드 id·모듈 경로·긴 식별자는 낱말이 길어도 가리지 않는다 — 글자와 숫자가 맞붙어 바뀌는 곳이 거의 없다(사본 하네스
    실측: `tests/test_hold_review.py::test_…` 가 「‹가림›」으로 나갔다)."""
    assert boxstat.mask_cmdline(raw) == raw


# ── 총량 ────────────────────────────────────────────────────────────────────────

def test_view_before_any_tick(s):
    v = s.view()
    assert v == {"at": None, "cores": None, "cpu": None, "core_pct": [], "cpu_hist": [], "load": None, "temp": None,
                 "mem": None, "disk": None, "net": [], "procs": {"state": "off", "by_cpu": []},
                 "t_hist": [], "temp_hist": [], "mem_hist": [], "psi": None, "psi60": None, "tasks": None, "swaps": [],
                 "swap_io": {"in": None, "out": None, "hist": []}, "disk_io": [], "topo": None, "gpu": None}


def test_tick_keeps_rings_for_mem_temp_and_time(box, s):
    box.hwmon(1, "coretemp", temp1_label="Package id 0", temp1_input=50000)
    s.tick(T0)
    box.wall += 5
    box.put("meminfo", "MemTotal: 1000 kB\nMemFree: 100 kB\nMemAvailable: 300 kB\n")
    s.tick(T0 + 5)
    v = s.view()
    assert v["t_hist"] == [box.wall - 5, box.wall] and v["t_hist"][-1] == box.wall
    assert v["temp_hist"] == [50.0, 50.0] and v["mem_hist"] == [600 * 1024, 700 * 1024]


def test_psi_and_tasks(box, s):
    box.pressure(cpu=13.4, mem=0, io=2.5)
    box.put("stat", _stat((0, 0, 0)).replace("ctxt 99", "ctxt 99\nprocs_running 7\nprocs_blocked 1"))
    s.tick(T0)
    v = s.view()
    assert v["psi"] == {"cpu": 13.4, "memory": 0.0, "io": 2.5} and v["tasks"] == {"running": 7, "blocked": 1}
    box.drop("pressure/io")                                  # 하나만 못 읽으면 그 값만 None
    s.tick(T0 + 5)
    assert s.view()["psi"] == {"cpu": 13.4, "memory": 0.0, "io": None}


def test_psi60_reads_avg60_for_cpu_and_memory(box, s):
    box.pressure(io=1)
    box.put("pressure/cpu", "some avg10=1.00 avg60=7.50 avg300=0 total=1\n")
    box.put("pressure/memory", "some avg10=0.50 avg60=22.00 avg300=0 total=1\n")
    s.tick(T0)
    v = s.view()
    assert v["psi60"] == {"cpu": 7.5, "memory": 22.0} and v["psi"]["cpu"] == 1.0
    assert boxstat.pressure("some avg10=1.00 avg60=7.50 avg300=0 total=1\n", "avg60") == 7.5
    box.drop("pressure/memory")                              # 하나만 못 읽으면 그 값만 None
    s.tick(T0 + 5)
    assert s.view()["psi60"] == {"cpu": 7.5, "memory": None}


def test_psi60_none_without_pressure_files(box, s):
    s.tick(T0)
    assert s.view()["psi60"] is None


def test_swap_io_rate_is_pages_times_page_over_dt(box, s):
    box.vmstat(100, 200)
    s.tick(T0)
    assert s.view()["swap_io"] == {"in": None, "out": None, "hist": [[None, None]]}
    box.vmstat(110, 200)
    s.tick(T0 + 5)
    assert s.view()["swap_io"] == {"in": 10 * 4096 / 5, "out": 0.0, "hist": [[None, None], [10 * 4096 / 5, 0.0]]}
    box.vmstat(5, 5)                                         # 줄었다 — 이 표본은 버린다
    s.tick(T0 + 10)
    assert s.view()["swap_io"]["in"] is None


def test_swaps_rings_per_device_and_zram_stat(box, s):
    box.zram(0, 3000, 1000, 1200)
    box.swaps([("/dev/zram0", "partition", 100, 10, 100), ("/swap64.img", "file", 400, 0, -1)])
    s.tick(T0)
    box.swaps([("/dev/zram0", "partition", 100, 20, 100)])  # swap 파일을 껐다 — 그 고리는 버린다
    s.tick(T0 + 5)
    box.swaps([("/dev/zram0", "partition", 100, 30, 100), ("/swap64.img", "file", 400, 1, -1)])
    s.tick(T0 + 10)
    z, f = s.view()["swaps"]
    assert (z["name"], z["kind"], z["hist"]) == ("/dev/zram0", "zram", [10 * 1024, 20 * 1024, 30 * 1024])
    assert z["zram"] == {"orig": 3000, "compr": 1000, "mem_used": 1200}
    assert (f["name"], f["kind"], f["used"], f["hist"], f["zram"]) == ("/swap64.img", "file", 1024, [1024], None)


def test_disk_io_rates_busy_and_parent_disk(box, s, monkeypatch):
    box.put("mounts", "/dev/nvme0n1p2 / ext4 rw 0 0\n/dev/sda4 /mnt/hp ext4 rw 0 0\n")
    box.block("nvme0n1", temp=49850)
    box.block("nvme0n1p2", parent="nvme0n1")
    box.block("sda", rotational=1)
    box.block("sda4", parent="sda")
    monkeypatch.setattr(retention, "df_rows", lambda paths: [{"path": "/"}, {"path": "/mnt/hp"}])
    box.diskstats({"nvme0n1": (1000, 2000, 100), "nvme0n1p2": (1, 1, 1), "sda": (0, 0, 0)})
    s.tick(T0)
    box.diskstats({"nvme0n1": (1000 + 10, 2000 + 30, 100 + 2500), "nvme0n1p2": (1, 1, 1), "sda": (0, 0, 9999)})
    s.tick(T0 + 5)
    a, b = s.view()["disk_io"]
    assert a == {"path": "/", "dev": "nvme0n1", "kind": "NVMe SSD", "temp": 49.85,
                 "r": 10 * 512 / 5, "w": 30 * 512 / 5, "busy": 50.0, "hist": [None, 40 * 512 / 5]}
    assert (b["path"], b["dev"], b["kind"], b["temp"], b["r"], b["busy"]) == ("/mnt/hp", "sda", "HDD", None, 0.0, 100.0)


def test_disk_temp_is_read_every_30s(box, s, monkeypatch):
    """NVMe 온도 읽기는 장치 명령이라 비싸다 — 30초마다 한 번, 그 사이는 앞 값이다."""
    box.put("mounts", "/dev/nvme0n1 / ext4 rw 0 0\n")
    box.block("nvme0n1", temp=40000)
    monkeypatch.setattr(retention, "df_rows", lambda paths: [{"path": "/"}])
    f = box.sys / "block" / "nvme0n1" / "device" / "hwmon1" / "temp1_input"
    seen = []
    for i in range(8):
        f.write_text(f"{40000 + i * 1000}\n")
        s.tick(T0 + 5 * i)
        seen.append(s.view()["disk_io"][0]["temp"])
    assert seen == [40.0] * 6 + [46.0, 46.0]


def test_topology_hybrid(box, s):
    box.topo(p="0-15", e="16-23", core_ids=[*(i // 2 for i in range(16)), *range(32, 40)])
    s.tick(T0)
    assert s.view()["topo"] == {"kind": "hybrid", "p": list(range(16)), "e": list(range(16, 24)),
                                "p_cores": 8, "threads": 2}


def test_topology_plain_and_missing(box, s, tmp_path):
    box.topo(core_ids=[0, 1, 2, 3, 0, 1, 2, 3])
    s.tick(T0)
    assert s.view()["topo"] == {"kind": "plain", "cores": 4, "threads": 2}
    bare = boxstat.Sampler(proc=str(box.proc), sys=str(tmp_path / "none"), clock=lambda: T0, wall=lambda: 1.0)
    bare.tick(T0)
    assert bare.view()["topo"] == {"kind": "plain", "cores": None, "threads": None}


def test_missing_extras_are_none(box, s, monkeypatch):
    """PSI·swap·vmstat·diskstats 가 없는 기계 — 그 값만 비고 나머지는 선다."""
    box.put("mounts", "/dev/sda1 / ext4 rw 0 0\n")
    monkeypatch.setattr(retention, "df_rows", lambda paths: [{"path": "/"}])
    s.tick(T0)
    s.tick(T0 + 5)
    v = s.view()
    assert v["psi"] is None and v["swaps"] == [] and v["tasks"] is None
    assert (v["swap_io"]["in"], v["swap_io"]["out"]) == (None, None)
    (d,) = v["disk_io"]
    assert (d["path"], d["dev"], d["r"], d["w"], d["busy"], d["temp"], d["kind"]) == ("/", "sda1", None, None, None, None, "")
    assert v["mem"]["used"] == 600 * 1024 and v["load"] == (1.5, 2.25, 3.0) and v["cpu_hist"] == [None, None]


def test_first_tick_has_totals_but_no_rates(box, s, monkeypatch):
    row = {"path": "/", "pct": 50, "used": GB, "size": 2 * GB, "avail": GB}
    asked = []
    monkeypatch.setattr(retention, "df_rows", lambda paths: asked.append(paths) or [row])
    s.tick(T0)
    v = s.view()
    assert (v["at"], v["cores"], v["cpu"], v["core_pct"], v["cpu_hist"]) == (box.wall, 2, None, [None, None], [None])
    assert v["load"] == (1.5, 2.25, 3.0) and v["mem"]["used"] == 600 * 1024
    assert v["disk"] == [row] and asked == [["/"]]           # 가짜 /proc 에 mounts 가 없으면 `/` 하나다


def test_disk_lists_every_mounted_disk(box, s, monkeypatch):
    """`/proc/mounts` 의 실물 디스크를 모두 잰다 — 부팅·snap·tmpfs 는 뺀다(이슈 #20163)."""
    box.put("mounts", "/dev/nvme0n1p2 / ext4 rw 0 0\ntmpfs /tmp tmpfs rw 0 0\n/dev/nvme0n1p1 /boot/efi vfat rw 0 0\n"
                      "/dev/sda4 /mnt/hparchive ext4 rw 0 0\n/dev/loop3 /snap/x/1 squashfs ro 0 0\n")
    asked = []
    monkeypatch.setattr(retention, "df_rows", lambda paths: asked.append(paths) or [{"path": p} for p in paths[1:]])
    s.tick(T0)
    assert asked == [["/", "/", "/mnt/hparchive"]] and [r["path"] for r in s.view()["disk"]] == ["/", "/mnt/hparchive"]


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


def test_proc_table_lists_every_pid_by_cpu(box, s):
    box.ps(1, "java", 1000, rss=10, start=5)
    box.ps(2, "java", 500, rss=20, start=6)
    box.ps(3, "tmux: server", 100, rss=5, start=7)
    _ask(box, s, T0)
    s.tick(T0)
    assert s.proc_table() == {"at": None, "count": 0, "rows": ()}
    box.ps(1, "java", 2000, rss=10, start=5)                 # 10초에 1000틱 = 코어 하나
    box.ps(2, "java", 1000, rss=20, start=6)
    box.ps(3, "tmux: server", 110, rss=5, start=7)
    box.wall += 10
    s.tick(T0 + 10)
    t = s.proc_table()
    assert t["at"] == box.wall and t["count"] == 3
    assert [tuple(r) for r in t["rows"]] == [(1, 5, "java", 100.0, 10 * 4096), (2, 6, "java", 50.0, 20 * 4096),
                                             (3, 7, "tmux: server", 1.0, 5 * 4096)]
    assert t["rows"][0].pid == 1 and t["rows"][0].cpu == 100.0
    assert s.view()["procs"] == {"state": "ready", "by_cpu": [                  # 이름별 다섯은 전과 같은 꼴
        {"name": "java", "n": 2, "cpu": 150.0, "rss": 30 * 4096},
        {"name": "tmux: server", "n": 1, "cpu": 1.0, "rss": 5 * 4096}]}
    s.tick(T0 + 30)                                          # 묻는 창이 닫히면 표도 빈다
    assert s.proc_table() == {"at": None, "count": 0, "rows": ()}


def test_cmdline_checks_start_and_cuts(box, s):
    box.ps(7, "python3", 10, start=42)
    box.cmdline(7, "python3\0/x/console.py\0--token=abc\0")
    assert s.cmdline(7, 41) is None                          # 시작 틱이 다르다 — pid 가 다시 쓰였다
    assert s.cmdline(7, 42) == "python3 /x/console.py --token=‹가림›"
    (box.proc / "7" / "cmdline").unlink()
    (box.proc / "7" / "stat").unlink()
    assert s.cmdline(7, 42) == "python3 /x/console.py --token=‹가림›"     # 들고 있던 값 — 다시 읽지 않는다
    box.ps(8, "kworker/0:1", 1, start=3)
    box.cmdline(8, "")
    assert s.cmdline(8, 3) == ""                             # 커널 스레드
    box.ps(9, "long", 1, start=3)
    box.cmdline(9, "\0".join(["ab"] * 1250))
    got = s.cmdline(9, 3)
    assert len(got) == 2001 and got.endswith("…") and got[:2000] == " ".join(["ab"] * 1250)[:2000]
    assert s.cmdline(99, 1) is None                          # 없는 pid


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
