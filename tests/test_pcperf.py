"""다른 PC 의 성능 값(`pcperf.py`, 이슈 #20559) — 가짜 `/proc`·`/sys`(`test_boxstat.Box`)의 글을 그대로 사전으로 떠서 먹인다."""
import base64
import collections
import gc
import json
import os
import sys
import threading
import zlib

import pytest

import boxstat
import pcperf
import retention
from test_boxstat import T0, Box, _net, _stat

W0 = 1_800_000_000.0        # 5초 칸의 첫머리
VFS = {"/": [1000, 4096, 400, 300, 1], "/mnt/hp": [9000, 512, 100, 100, 2], "/mnt/twin": [9000, 512, 100, 100, 2]}


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path)


def _files(box):
    """가짜 기계의 파일을 모두 글로 — 열쇠는 늘 `/proc/…`·`/sys/…`."""
    out = {}
    for root, at in ((box.proc, "/proc"), (box.sys, "/sys")):
        for d, _, names in os.walk(root):
            for n in names:
                p = os.path.join(d, n)
                out[at + p[len(str(root)):]] = open(p, encoding="utf-8").read()
    return out


def _snap(box, **over):
    link = box.sys / "class" / "block"
    parts = [p for p in link.iterdir()] if link.exists() else []
    net = box.sys / "class" / "net"
    return {"files": _files(box),
            "dirs": {"/sys/class/hwmon": os.listdir(box.sys / "class" / "hwmon")},
            "real": {f"/sys/class/block/{p.name}": "/sys" + os.path.realpath(p)[len(os.path.realpath(box.sys)):] for p in parts},
            "exists": [f"/sys/class/net/{d.name}/device" for d in net.iterdir() if (d / "device").exists()]
            + [f"/sys/class/block/{p.name}/partition" for p in parts if (p / "partition").exists()],
            "vfs": VFS, **over}


def _z(obj):
    return base64.b64encode(zlib.compress(obj if isinstance(obj, bytes) else json.dumps(obj).encode())).decode()


def _reply(snap, mono=T0, **over):
    return {"ok": True, "version": 5, "mono": mono, "hz": 100, "page": 4096, "z": _z(snap), **over}


def _feed(r, box, sec, **snap):
    r.feed(_reply(_snap(box, **snap), T0 + sec), W0 + sec)


def _proc(pid, name="java", ticks=100, rss=1, cmd="", run="", start=1):
    return [pid, start, name, ticks, rss, cmd, run]


@pytest.fixture
def r():
    return pcperf.RemoteSampler()


# ── 같은 셈 ─────────────────────────────────────────────────────────────────────

def test_same_text_gives_the_same_view_as_the_local_sampler(box, r, monkeypatch):
    """이 머신과 같은 글을 먹이면 값이 같다 — 셈이 두 벌로 갈리지 않는다. 쪽 크기와 HZ 는 그 PC 의 것이다(콘솔 쪽 상수를 어긋나게 둔다)."""
    monkeypatch.setattr(retention, "df_rows", lambda paths: retention.df_table(
        paths, lambda p: VFS[p][4], lambda p: (p, tuple(VFS[p][:4]))))
    monkeypatch.setattr(boxstat, "HZ", 250)
    monkeypatch.setattr(boxstat, "PAGE", 16384)
    local = boxstat.Sampler(proc=str(box.proc), sys=str(box.sys), clock=lambda: box.now, wall=lambda: box.wall)
    monkeypatch.setattr(boxstat, "HZ", 7)
    monkeypatch.setattr(boxstat, "PAGE", 1)
    box.put("mounts", "/dev/nvme0n1p2 / ext4 rw 0 0\n/dev/sda4 /mnt/hp ext4 rw 0 0\n/dev/sda4 /mnt/twin ext4 rw 0 0\n"
                      "/dev/nvme0n1p1 /boot/efi vfat rw 0 0\n")
    box.block("nvme0n1", temp=49850)
    box.block("nvme0n1p2", parent="nvme0n1")
    box.block("sda", rotational=1)
    box.block("sda4", parent="sda")
    box.topo(p="0-1", e="2", core_ids=[0, 0, 1])
    box.hwmon(0, "nvme", temp1_label="Package id 0", temp1_input=11000)
    box.hwmon(5, "coretemp", temp1_label="Core 0", temp1_input=40000, temp2_label="Package id 0", temp2_input=61500, temp2_max=80000)
    box.zram(0, 3000, 1000, 1200)
    box.swaps([("/dev/zram0", "partition", 100, 10, 100), ("/swap64.img", "file", 400, 0, -1)])
    box.pressure(cpu=13.4, mem=0, io=2.5)
    box.dev("eno1")
    box.dev("wg0", real=False)
    for i in range(3):
        box.put("stat", _stat((75 * i, 25 * i, 0), (0, 100 * i, 0)) + "procs_running 7\nprocs_blocked 1\n")
        box.put("net/dev", _net(eno1=(1000 * i, 10 * i), wg0=(9 * i, 9)))
        box.vmstat(100 * i, 10 * i)
        box.diskstats({"nvme0n1": (10 * i, 30 * i, 2500 * i), "sda": (0, i, 0)})
        box.ps(1, "java", 1000 * i, rss=10, start=5)
        box.ps(2, "tmux: server", 10 * i, rss=20, start=6)
        box.now, box.wall = T0 + 5 * i, W0 + 5 * i
        local.procs_wanted()
        local.tick(box.now)
        procs = [_proc(1, ticks=1000 * i, rss=10, start=5), _proc(2, "tmux: server", 10 * i, 20, start=6)]
        r.feed(_reply(_snap(box, procs=procs), box.now, hz=250, page=16384), box.wall)
    a, b = local.view(), r.view()
    assert a == b and a["procs"]["state"] == "ready" and a["cpu"] == 37.5 and a["temp"]["now"] == 61.5
    assert [d["path"] for d in a["disk"]] == ["/", "/mnt/hp"] and [d["dev"] for d in b["disk_io"]] == ["nvme0n1", "sda"]
    assert b["disk_io"][0]["temp"] == 49.85 and b["disk_io"][1]["kind"] == "HDD" and b["swaps"][0]["zram"]["orig"] == 3000
    assert local.proc_table() == r.proc_table() and r.proc_table()["rows"][0] == boxstat.Proc(1, 5, "java", 80.0, 10 * 16384)
    json.dumps(b)


def test_before_the_first_feed_it_looks_like_a_new_sampler(r):
    assert r.view() == boxstat.Sampler().view() and r.gap == 90.0
    assert r.proc_table() == {"at": None, "count": 0, "rows": ()} and r.cmdline(1, 1) is None and r.run_of(1, 1) == ""


# ── 5초 칸 ──────────────────────────────────────────────────────────────────────

def _hists(v):
    return [v["t_hist"], v["cpu_hist"], v["mem_hist"], v["temp_hist"], v["swap_io"]["hist"]]


def test_thirty_seconds_fill_six_cells(box, r):
    box.dev("eno1")
    box.swaps([("/swap.img", "file", 400, 1, -1)])
    box.vmstat(0, 0)
    for i in (0, 1):
        box.put("stat", _stat((50 * i, 50 * i, 0)))
        box.put("net/dev", _net(eno1=(3000 * i, 300 * i)))
        _feed(r, box, 30 * i)
    v = r.view()
    assert v["cpu_hist"] == [None] + [50.0] * 6 and v["t_hist"] == [W0 + 5 * i for i in range(7)]
    assert v["net"][0]["rx_hist"] == [None] + [100.0] * 6 and v["swaps"][0]["hist"] == [1024] * 7
    assert v["swap_io"]["hist"] == [[None, None]] + [[0.0, 0.0]] * 6
    assert {len(h) for h in _hists(v)} == {7}


def test_same_cell_replaces_the_last_value(box, r):
    _feed(r, box, 0)
    for sec, busy in ((5, 50), (6.5, 125), (9.9, 125)):
        box.put("stat", _stat((busy, 2 * busy, 0)))
        box.put("meminfo", f"MemTotal: 1000 kB\nMemAvailable: {int(sec)} kB\n")
        _feed(r, box, sec)
    v = r.view()
    assert {len(h) for h in _hists(v)} == {2} and v["t_hist"] == [W0, W0 + 5] and v["at"] == W0 + 9.9
    assert v["cpu_hist"] == [None, None] and v["mem_hist"][-1] == 991 * 1024        # 마지막 사이에는 틱이 안 늘었다


def test_long_silence_is_blank_cells(box, r):
    """90초를 넘게 비면 그 사이는 빈칸이고, 짝을 담는 고리는 짝으로 빈다 — 그리는 쪽이 칸마다 둘을 읽는다."""
    for sec in (0, 100):
        _feed(r, box, sec)
    v = r.view()
    used = 600 * 1024
    assert v["mem_hist"] == [used] + [None] * 19 + [used] and v["cpu_hist"] == [None] * 21
    assert v["swap_io"]["hist"] == [[None, None]] * 21 and v["t_hist"][-1] == W0 + 100
    _feed(r, box, 190)                                              # 90초는 잇는다
    assert r.view()["mem_hist"][-19:] == [used] * 19


def test_silence_longer_than_the_ring_and_a_suspended_pc(box, r):
    """절전한 PC 는 단조 시계가 안 가서 사이가 짧아 보인다 — 벽시계로 빈 동안은 잇지 않는다."""
    _feed(r, box, 0)
    r.feed(_reply(_snap(box), T0 + 10), W0 + 4000)
    v = r.view()
    assert len(v["t_hist"]) == 96 and v["t_hist"][0] == W0 + 4000 - 95 * 5 and v["mem_hist"] == [None] * 95 + [600 * 1024]


def test_reboot_leaves_blanks_then_goes_on(box, r):
    box.dev("eno1")
    for wall, mono, n in ((0, 5000, 900), (30, 5030, 1000), (60, 20, 10), (90, 50, 110)):
        box.put("stat", _stat((n, n, 0)))
        box.put("net/dev", _net(eno1=(n * 30, 0)))
        r.feed(_reply(_snap(box, procs=[_proc(1, ticks=n)]), mono), W0 + wall)
        if wall == 60:
            assert r.view()["procs"]["state"] == "measuring" and r.view()["mem_hist"][-6:] == [None] * 5 + [600 * 1024]
    v = r.view()
    assert v["cpu_hist"] == [None] + [50.0] * 6 + [None] * 6 + [50.0] * 6
    assert v["net"][0]["rx_hist"] == [None] + [100.0] * 6 + [None] * 6 + [100.0] * 6 and v["procs"]["state"] == "ready"


def test_counter_reset_without_reboot_is_blank(box, r):
    box.dev("eno1")
    for sec, n in ((0, 900), (30, 10), (60, 3010)):
        box.put("net/dev", _net(eno1=(n, n)))
        _feed(r, box, sec)
    assert r.view()["net"][0]["rx_hist"] == [None] * 7 + [100.0] * 6


def test_device_that_appears_later_starts_its_own_ring(box, r):
    """없던 동안을 채우지 않는다 — 그리는 쪽이 오른쪽 끝에 맞춘다."""
    _feed(r, box, 0)
    box.swaps([("/swap.img", "file", 400, 1, -1)])
    _feed(r, box, 30)
    assert r.view()["swaps"][0]["hist"] == [1024]
    _feed(r, box, 60)
    assert r.view()["swaps"][0]["hist"] == [1024] * 7


def test_console_clock_set_back_still_moves_on(box, r):
    for mono, wall in ((0, 1000), (30, 10), (60, 40)):
        r.feed(_reply(_snap(box), T0 + mono), W0 + wall)
    assert r.view()["t_hist"] == [W0 + 1000] + [W0 + 10 + 5 * i for i in range(7)]


# ── 프로세스 ────────────────────────────────────────────────────────────────────

def test_sample_without_procs_drops_the_table_and_the_base(box, r):
    _feed(r, box, 0, procs=[_proc(1, ticks=100, cmd="java -x")])
    assert r.view()["procs"] == {"state": "measuring", "by_cpu": []}
    _feed(r, box, 5, procs=[_proc(1, ticks=600, cmd="java -x")])
    assert r.view()["procs"]["by_cpu"] == [{"name": "java", "n": 1, "cpu": 100.0, "rss": 4096}]
    _feed(r, box, 10)
    assert r.view()["procs"] == {"state": "off", "by_cpu": []} and r.proc_table()["rows"] == () and r.cmdline(1, 1) is None
    _feed(r, box, 15, procs=[_proc(1, ticks=900)])
    assert r.view()["procs"]["state"] == "measuring"


def _held(obj):
    """객체가 (모듈·함수·형은 빼고) 붙들고 있는 글 모두."""
    seen, todo, out = set(), [obj], []
    while todo:
        o = todo.pop()
        if id(o) in seen or isinstance(o, (type, type(os), type(_held))):
            continue
        seen.add(id(o))
        if isinstance(o, (str, bytes)):
            out.append(o if isinstance(o, str) else o.decode("utf-8", "replace"))
        todo.extend(gc.get_referents(o))
    return out


def test_command_lines_are_masked_and_the_raw_text_is_not_kept(box, r):
    raw = "app --tok" + "en=hunter2xyz --x"
    for sec in (0, 5):
        _feed(r, box, sec, procs=[_proc(1, ticks=100 + sec, cmd=raw), _proc(2, cmd="")])
    assert r.cmdline(1, 1) == "app --tok" + "en=‹가림› --x" and r.cmdline(2, 1) == ""
    assert r.cmdline(1, 2) is None and r.cmdline(3, 1) is None
    held = _held(r)
    assert any("‹가림›" in t for t in held) and not any("hunter2xyz" in t for t in held)


def test_command_line_follows_exec(box, r):
    """fork 직후를 떴다가 exec 하면 pid 와 시작 틱은 그대로인데 명령줄만 바뀐다."""
    for sec, cmd in ((0, "bash -c x"), (5, "java Main")):
        _feed(r, box, sec, procs=[_proc(1, cmd=cmd)])
    assert r.cmdline(1, 1) == "java Main"


def test_masking_is_not_repeated_for_the_same_text(box, r, monkeypatch):
    _feed(r, box, 0, procs=[_proc(1, cmd="java Main")])
    monkeypatch.setattr(boxstat, "mask_cmdline", lambda t: pytest.fail("같은 글을 다시 가렸다"))
    _feed(r, box, 5, procs=[_proc(1, cmd="java Main")])
    assert r.cmdline(1, 1) == "java Main"


def test_half_of_a_cut_secret_never_shows(box, r):
    """앞의 긴 비밀값이 가려져 줄면 8000자에서 잘린 끝이 화면의 2000자 안으로 들어온다 — 40자 아래로 잘린 토큰은 가리기에 안 걸린다."""
    half = "a1b2c3d4e5" * 2
    raw = "app --tok" + "en=" + "x" * (8000 - 40) + " --y z "
    raw += (half * 9)[:8000 - len(raw)]
    assert len(raw) == 8000
    _feed(r, box, 0, procs=[_proc(1, cmd=raw), _proc(2, cmd="ab " * 1000), _proc(3, cmd="q" * 8000)])
    assert r.cmdline(1, 1) == "app --tok" + "en=‹가림› --y z…"
    assert len(r.cmdline(2, 1)) == 2001 and r.cmdline(3, 1) == "…"


def test_run_attr_names_the_issue_of_a_run(box, r):
    import issueload
    run = "r261219-101500-abc123"
    _feed(r, box, 0, procs=[_proc(1, run=run), _proc(2, run="r261219-101500-ffffff"), _proc(3)])
    _feed(r, box, 5, procs=[_proc(1, ticks=600, run=run), _proc(2, run="r261219-101500-ffffff"), _proc(3)])
    assert r.run_of(1, 1) == run and r.run_of(3, 1) == ""
    attr = pcperf.RunAttr([{"run_id": run, "issue_id": 42}, {"run_id": "", "issue_id": 7},
                           {"run_id": "r261219-101500-ffffff", "issue_id": None}], r.run_of)
    got = issueload.groups(r.proc_table()["rows"], attr)
    assert [(g["key"], g["iid"], g["n"]) for g in got] == [("i:42", 42, 1), ("o:", None, 2)]


# ── 어긋난 답 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", [
    {"z": None}, {"z": "한글"}, {"z": "!!!!"}, {"z": base64.b64encode(b"not zlib").decode()},
    {"z": base64.b64encode(zlib.compress(b"{}" * 99)[:-6]).decode()}, {"z": _z(b"{")}, {"z": _z(b"\xff")}, {"z": _z(b"[]")},
    {"z": _z(b"[" * 200000)}, {"z": _z({})}, {"z": _z({"files": []})}, {"z": _z({"files": {}, "vfs": 3})},
    {"z": _z({"files": {}, "exists": {}})}, {"z": _z({"files": {}, "procs": {}})},
    {"mono": None}, {"mono": "1"}, {"mono": True}, {"mono": float("nan")}, {"mono": float("inf")},
    {"hz": 0}, {"hz": "100"}, {"hz": None}, {"page": 0}, {"page": 1 << 80}, {"page": 4096.5}])
def test_broken_reply_is_a_value_error_and_changes_nothing(box, r, bad):
    _feed(r, box, 0, procs=[_proc(1, cmd="java")])
    was = r.view()
    with pytest.raises(ValueError):
        r.feed({**_reply(_snap(box), T0 + 5), **bad}, W0 + 5)
    assert r.view() == was and r.cmdline(1, 1) == "java"


@pytest.mark.parametrize("reply", [None, [], "x"])
def test_reply_that_is_not_a_dict(r, reply):
    with pytest.raises(ValueError):
        r.feed(reply, W0)


def test_bomb_stops_at_the_cap(r, monkeypatch):
    monkeypatch.setattr(pcperf, "Z_MAX", 1000)
    with pytest.raises(ValueError, match="크다"):
        r.feed(_reply(b" " * 50_000_000), W0)
    pad = json.dumps({"files": {}}).encode()
    r.feed(_reply(pad + b" " * (1000 - len(pad))), W0)               # 꼭 상한이면 받는다
    assert r.view()["at"] == W0


def test_odd_entries_are_skipped_one_by_one(box, r):
    files = {**_files(box), "/proc/loadavg": 3, "/proc/vmstat": "x" * (pcperf.FILE_MAX + 1), "/proc/mounts": "/dev/a / ext4\n/dev/b /b ext4\n"}
    snap = {"files": files, "dirs": {"/sys/class/hwmon": 4, "/sys/devices/system/cpu": [1, None, "cpu0"]}, "real": {"/a": 1},
            "exists": [[], None, "/x"], "vfs": {"/": [1, 2], "/b": [10, 1, 5, 5, 3]},
            "procs": [3, [1], _proc("1"), _proc(1, ticks=-1), _proc(1, ticks=True), _proc(1, name=None), _proc(1, cmd=3),
                      _proc(1, run=None), _proc(1, rss=1 << 70), _proc(7, "ok\ud800", cmd="a\ud800b")]}
    for sec in (0, 5):
        r.feed(_reply(snap, T0 + sec), W0 + sec)
    v = r.view()
    assert v["load"] is None and v["mem"]["used"] == 600 * 1024 and [d["path"] for d in v["disk"]] == ["/b"]
    assert [p.pid for p in r.proc_table()["rows"]] == [7]
    json.dumps([v, r.cmdline(7, 1)], ensure_ascii=False).encode()    # 짝 없는 서로게이트는 답을 보낼 때 넘어진다


@pytest.mark.parametrize("name, text", [("loadavg", "nan inf 1 1/1 1\n"), ("pressure/cpu", "some avg10=1e999 avg60=0\n"),
                                        ("vmstat", "pswpin 0\npswpout " + "9" * 400 + "\n")])
def test_impossible_numbers_never_reach_the_screen(box, r, name, text):
    """커널이 안 쓰는 수는 답 한 벌을 통째로 JSON 이 아니게 만든다 — 그 PC 는 처음부터 다시 잰다."""
    box.pressure(cpu=1)
    box.vmstat(0, 0)
    _feed(r, box, 0)
    box.put(name, text)
    with pytest.raises(ValueError):
        _feed(r, box, 5)
    assert r.view() == boxstat.Sampler().view()
    box.put(name, "pswpin 0\npswpout 0\n")
    _feed(r, box, 10)
    assert r.view()["mem_hist"] == [600 * 1024]


def test_empty_machine_is_all_none(r):
    for sec in (0, 30):
        r.feed(_reply({"files": {}}, T0 + sec), W0 + sec)
    v = r.view()
    assert [v[k] for k in ("cores", "cpu", "load", "temp", "mem", "disk", "psi")] == [None] * 7 and v["cpu_hist"] == [None] * 7


def test_hardware_facts_are_read_again_each_sample(box, r):
    """재부팅하면 hwmon 번호와 sda·sdb 가 자리를 바꾼다 — 받은 글을 읽는 데는 값이 안 들어 들고 있지 않는다."""
    box.put("mounts", "/dev/sda / ext4 rw 0 0\n")
    box.block("sda", rotational=1, temp=30000)
    _feed(r, box, 0)
    (box.sys / "block/sda/queue/rotational").write_text("0\n")
    (box.sys / "block/sda/device/hwmon1/temp1_input").write_text("31000\n")
    box.topo(core_ids=[0, 1])
    _feed(r, box, 5)
    v = r.view()
    assert (v["disk_io"][0]["kind"], v["disk_io"][0]["temp"], v["topo"]["cores"]) == ("SSD", 31.0, 2)


def test_readers_see_one_sample_while_feeding(box, r):
    """수집 스레드가 먹이는 동안 요청 스레드가 읽는다."""
    box.dev("eno1")
    errs, done = [], threading.Event()

    def read():
        try:
            while not done.is_set():
                v = r.view()
                json.dumps(v)
                assert len({len(h) for h in _hists(v)}) == 1 and (v["at"] is None or v["mem_hist"][-1])
                for p in r.proc_table()["rows"]:
                    assert r.cmdline(p.pid, p.start) in ("java", None)
        except BaseException as e:  # noqa: BLE001 — 스레드의 실패를 시험으로 옮긴다
            errs.append(e)

    replies = [_reply(_snap(box, **({"procs": [_proc(1, ticks=i, cmd="java")]} if i % 5 else {})), T0 + 7 * i) for i in range(150)]
    was = sys.getswitchinterval()
    sys.setswitchinterval(1e-5)                                      # 두 스레드를 잘게 번갈아 돌린다
    try:
        th = threading.Thread(target=read, daemon=True)
        th.start()
        for i, reply in enumerate(replies):
            r.feed(reply, W0 + 7 * i)
        done.set()
        th.join(30)
    finally:
        sys.setswitchinterval(was)
    assert errs == [] and not th.is_alive()


def test_snapfs_glob_stays_within_one_segment():
    fs = pcperf.SnapFS({"files": {"/sys/block/a/device/hwmon1/temp1_input": "1", "/sys/block/a/device/hwmon/hwmon2/temp1_input": "2",
                                  "/sys/block/b[1]/device/hwmon3/temp1_input": "3"}})
    assert fs.glob("/sys/block/a/device/hwmon*/temp1_input") == ["/sys/block/a/device/hwmon1/temp1_input"]
    assert fs.glob("/sys/block/a/device/hwmon/hwmon*/temp1_input") == ["/sys/block/a/device/hwmon/hwmon2/temp1_input"]
    assert fs.glob("/sys/block/b[[]1]/device/hwmon*/temp1_input") == ["/sys/block/b[1]/device/hwmon3/temp1_input"]
    assert collections.Counter(fs.listdir("/sys/block")) == {"a": 1, "b[1]": 1}
    for call in (fs.listdir, fs.read):
        with pytest.raises(OSError):
            call("/sys/none")


# ── GPU(이슈 #20864) ────────────────────────────────────────────────────────────

GPU = {"cards": [{"addr": "0000:03:00.0", "vendor": "amd", "driver": "amdgpu", "files": {"gpu_busy_percent": "40"}}]}


def test_gpu_from_another_pc_fills_the_same_card(box, r):
    """물은 표본만 값을 들이고, 같은 5초 칸에 안 물은 표본이 와도 방금 잰 흐름을 안 비운다."""
    r.gpu_wanted()
    _feed(r, box, 0, gpu=GPU)
    _feed(r, box, 5, gpu=GPU)
    [c] = r.view()["gpu"]["cards"]
    assert (c["util"], c["hist"]) == (40.0, [40.0, 40.0])
    _feed(r, box, 6)
    assert r.view()["gpu"]["cards"][0]["hist"] == [40.0, 40.0]
    _feed(r, box, 10)
    assert r.view()["gpu"]["cards"][0]["hist"] == [40.0, 40.0, None]


def test_a_pc_that_never_sends_gpu_has_no_gpu_panel(box, r):
    r.gpu_wanted()
    _feed(r, box, 0)
    assert r.view()["gpu"] is None and r.gpu_word() == "gpu"        # 옛 판이다 — 없는 것으로 적어 두지 않는다
    _feed(r, box, 5, gpu=None)
    assert r.view()["gpu"] is None and r.gpu_word() == ""


@pytest.mark.parametrize("junk", [5, [], {"cards": "x"}, {"cards": [{"addr": "\ud800", "vendor": "nvidia"}], "smi": {"rc": 1, "out": "\ud800"}}])
def test_junk_gpu_does_not_cost_the_other_values(box, r, junk):
    _feed(r, box, 0, gpu=junk)
    _feed(r, box, 5, gpu=junk)
    assert r.view()["at"] == W0 + 5
