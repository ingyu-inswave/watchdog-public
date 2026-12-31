"""PC 쪽 프로그램(`pcagent.py`, 이슈 #20228 판 2) — 가짜 `/proc`·`/sys` 를 `tmp_path` 에 지어 잰다.

시험 자료의 주소는 문서용 대역(192.0.2.0/24·198.51.100.0/24·203.0.113.0/24)만 쓴다(발행 게이트)."""
import ast
import json
import os
import pathlib
import sys

import pytest

import pcagent

FIB = """Main:
  +-- 0.0.0.0/0 3 0 5
     |-- 127.0.0.1
        /32 host LOCAL
     |-- 198.51.100.0
        /24 link UNICAST
     |-- 198.51.100.231
        /32 host LOCAL
     |-- 203.0.113.9
        /32 host LOCAL
     |-- 192.0.2.10
        /32 host LOCAL
     |-- 192.0.2.255
        /32 link BROADCAST
Local:
     |-- 198.51.100.231
        /32 host LOCAL
     |-- 192.0.2.9
        /32 host LOCAL
"""
ADDRS = ["192.0.2.9", "192.0.2.10", "198.51.100.231", "203.0.113.9"]    # 낱말 순서가 아니라 숫자 순서


def test_parsers():
    assert pcagent.parse_loadavg("1.50 2.25 3.00 4/1234 5678\n") == [1.5, 2.25, 3.0]
    assert pcagent.parse_meminfo("MemTotal: 1000 kB\nMemFree: 100 kB\nMemAvailable: 400 kB\n") == {"total": 1024000, "avail": 409600}
    assert pcagent.parse_pressure("some avg10=13.40 avg60=1.89 avg300=4.70 total=1\nfull avg10=0 avg60=0 avg300=0 total=0\n") == {"avg10": 13.4, "avg60": 1.89}
    assert pcagent.local_ipv4(FIB) == ADDRS                                   # 루프백·망 주소·방송 주소는 빠지고, 겹침은 하나로


def _supply(root, name, typ, online):
    d = root / "class" / "power_supply" / name
    d.mkdir(parents=True)
    (d / "type").write_text(typ + "\n")
    if online is not None:
        (d / "online").write_text(f"{online}\n")


def test_mains_online_reads_mains_only(tmp_path):
    assert pcagent.mains_online(str(tmp_path)) is None                       # 전원 장치가 없는 데스크톱
    _supply(tmp_path, "hidpp_battery_5", "Battery", None)                     # 무선 마우스 배터리는 안 센다
    assert pcagent.mains_online(str(tmp_path)) is None
    _supply(tmp_path, "AC", "Mains", 0)
    assert pcagent.mains_online(str(tmp_path)) is False
    _supply(tmp_path, "ucsi-source-psy-USBC000:001", "Mains", 1)
    assert pcagent.mains_online(str(tmp_path)) is True


def test_accepting_defaults_open_and_close_writes_false(tmp_path):
    assert pcagent.accepting(str(tmp_path)) is True
    pcagent.set_accepting(str(tmp_path), False)
    assert (tmp_path / "state" / "accepting").read_text().strip() == "false" and pcagent.accepting(str(tmp_path)) is False
    pcagent.set_accepting(str(tmp_path), True)
    assert pcagent.accepting(str(tmp_path)) is True


def test_stat_shape_and_missing_psi(tmp_path):
    proc, sys_ = tmp_path / "proc", tmp_path / "sys"
    (proc / "net").mkdir(parents=True)
    sys_.mkdir()
    (proc / "loadavg").write_text("0.10 0.20 0.30 1/2 3\n")
    (proc / "meminfo").write_text("MemTotal: 2000 kB\nMemAvailable: 500 kB\n")
    (proc / "net" / "fib_trie").write_text(FIB)
    got = pcagent.stat(proc=str(proc), sys=str(sys_), home=str(tmp_path), root=str(tmp_path / "r"), now=5.0)
    assert got["ok"] is True and got["version"] == pcagent.AGENT_VERSION and got["at"] == 5.0
    assert got["load"] == [0.1, 0.2, 0.3] and got["mem"] == {"total": 2048000, "avail": 512000}
    assert got["psi"] == {"cpu": None, "memory": None} and got["mains"] is None and got["accepting"] is True
    assert got["addrs"] == ADDRS and got["home"]["free"] > 0 and got["home"]["path"] == str(tmp_path)
    assert isinstance(got["python"], str) and got["python"].count(".") == 2 and got["host"] and got["nproc"]
    json.dumps(got)                                                           # 한 줄 JSON 으로 나간다


def test_stat_folds_only_the_unreadable_cell(tmp_path):
    """`/proc` 이 통째로 없어도 죽지 않고 그 칸들만 None 이다."""
    got = pcagent.stat(proc=str(tmp_path / "nope"), sys=str(tmp_path / "nope"), home=str(tmp_path), root=str(tmp_path), now=1.0)
    assert got["load"] is None and got["mem"] is None and got["addrs"] is None and got["mains"] is None
    assert got["psi"] == {"cpu": None, "memory": None} and got["home"] is not None and got["ok"] is True


def test_stat_reads_psi_when_present(tmp_path):
    proc = tmp_path / "proc"
    (proc / "pressure").mkdir(parents=True)
    (proc / "pressure" / "cpu").write_text("some avg10=1.00 avg60=2.00 avg300=3.00 total=1\n")
    got = pcagent.stat(proc=str(proc), sys=str(tmp_path / "sys"), home=str(tmp_path), root=str(tmp_path), now=1.0)
    assert got["psi"] == {"cpu": {"avg10": 1.0, "avg60": 2.0}, "memory": None}


def test_probe_reports_without_reading_the_token(tmp_path, monkeypatch):
    tok = tmp_path / ".config" / "watchdog" / "claude-token"
    tok.parent.mkdir(parents=True)
    tok.write_text("SECRET-VALUE")
    os.chmod(tok, 0o644)
    monkeypatch.setattr(pcagent, "TOKEN_PATH", str(tok))
    seen = []
    got = pcagent.probe(url="https://console.example:8097", env={"ANTHROPIC_API_KEY": "x"}, home=str(tmp_path),
                        opener=lambda req, timeout, context: seen.append(req.full_url) or b'{"up": false}')
    assert got["token"] == {"exists": True, "mode": "0644"} and got["api_key_env"] is True
    assert "SECRET-VALUE" not in json.dumps(got) and got["console"] == {"ok": True, "err": ""}
    assert seen == ["https://console.example:8097/relay/up"] and got["python_ok"] is True


def test_probe_without_url_token_or_console_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(pcagent, "TOKEN_PATH", str(tmp_path / "none"))
    got = pcagent.probe(env={}, home=str(tmp_path))
    assert got["console"] is None and got["token"] == {"exists": False, "mode": ""} and got["api_key_env"] is False

    def boom(req, timeout, context):
        raise OSError("refused")
    got = pcagent.probe(url="https://console.example/", env={}, home=str(tmp_path), opener=boom)
    assert got["console"]["ok"] is False and "refused" in got["console"]["err"]


def test_probe_reports_the_user_manager_bus(tmp_path):
    bus = tmp_path / "bus"
    assert pcagent.probe(env={}, home=str(tmp_path), bus=str(bus))["user_manager"] is False
    bus.write_text("")
    assert pcagent.probe(env={}, home=str(tmp_path), bus=str(bus))["user_manager"] is True


def test_probe_finds_claude_in_home_local_bin(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert pcagent.probe(env={}, home=str(tmp_path))["claude"] == ""
    exe = tmp_path / ".local" / "bin" / "claude"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/sh\n")
    os.chmod(exe, 0o755)
    assert pcagent.probe(env={}, home=str(tmp_path))["claude"] == str(exe)


def test_main_ssh_allows_only_ssh_verbs(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pcagent, "ROOT", str(tmp_path))
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "close"}) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and out["code"] == "bad-request" and pcagent.accepting(str(tmp_path)) is True
    assert pcagent.main(["pcagent", "close"], {}) == 0 and pcagent.accepting(str(tmp_path)) is False
    capsys.readouterr()
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "version"}) == 0
    assert json.loads(capsys.readouterr().out)["version"] == pcagent.AGENT_VERSION
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "probe https://x;rm"}) == 1


@pytest.mark.parametrize("env, argv", [
    ({"SSH_ORIGINAL_COMMAND": ""}, ["pcagent"]),                  # 동사 없는 ssh
    ({"SSH_ORIGINAL_COMMAND": "stat extra"}, ["pcagent"]),        # 남는 인자
    ({"SSH_ORIGINAL_COMMAND": "open"}, ["pcagent"]),
    ({"SSH_ORIGINAL_COMMAND": "version 'unbalanced"}, ["pcagent"]),
    ({"SSH_ORIGINAL_COMMAND": "probe http://console.example"}, ["pcagent"]),   # https 만
    ({}, ["pcagent", "nope"]),
    ({}, ["pcagent", "open", "x"]),
    ({}, ["pcagent"]),
])
def test_main_rejects_bad_requests(tmp_path, monkeypatch, capsys, env, argv):
    monkeypatch.setattr(pcagent, "ROOT", str(tmp_path))
    assert pcagent.main(argv, env) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and out["code"] == "bad-request" and out["reason"]
    assert not (tmp_path / "state").exists()


def test_main_probe_accepts_https_url_and_error_is_rc2(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pcagent, "ROOT", str(tmp_path))
    monkeypatch.setattr(pcagent, "probe", lambda **kw: {"ok": True, "url": kw["url"]})
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "probe https://console.example:8097/x"}) == 0
    assert json.loads(capsys.readouterr().out)["url"] == "https://console.example:8097/x"

    def boom(**kw):
        raise RuntimeError("x")
    monkeypatch.setattr(pcagent, "stat", boom)
    assert pcagent.main(["pcagent", "stat"], {}) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and out["code"] == "error"


def test_agent_is_one_stdlib_file_in_old_syntax():
    src = pathlib.Path(pcagent.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src, feature_version=(3, 8))
    mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert mods <= set(sys.stdlib_module_names), mods - set(sys.stdlib_module_names)


def test_agent_defers_annotations_so_old_python_can_import_it():
    """낡은 파이썬 PC 에서도 import 가 되어야 `probe` 가 「3.11 이상 필요」를 알린다 — 첫 문장이 미래 import 다."""
    tree = ast.parse(pathlib.Path(pcagent.__file__).read_text(encoding="utf-8"))
    body = tree.body
    start = 1 if isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) else 0
    first = body[start]
    assert isinstance(first, ast.ImportFrom) and first.module == "__future__"
    assert [a.name for a in first.names] == ["annotations"]


def test_main_results_writes_bytes_or_a_refusal_on_stderr(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pcagent, "ROOT", str(tmp_path))
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "results r261211-101010-abcdef"}) == 1
    got = capsys.readouterr()
    assert got.out == "" and json.loads(got.err)["code"] == "bad-request"
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "results bad"}) == 1                      # id 모양


# ── perf 동사(판 5) — 콘솔이 이 머신과 같은 셈을 하도록 /proc·/sys 글을 그대로 싣는다 ─────────────────

def _w(root, rel, text):
    p = pathlib.Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text) if isinstance(text, str) else p.write_bytes(text)


def _fake_machine(tmp_path):
    proc, sys_ = tmp_path / "proc", tmp_path / "sys"
    _w(proc, "stat", "cpu  1 2 3 4 5 6 7 8 9 10\ncpu0 1 2 3 4 5 6 7 8 9 10\nintr 99 1 2 3\nctxt 5\n"
       "procs_running 2\nprocs_blocked 0\n")
    _w(proc, "meminfo", "MemTotal: 2000 kB\nMemAvailable: 500 kB\n")
    _w(proc, "loadavg", "0.10 0.20 0.30 1/2 3\n")
    _w(proc, "vmstat", "nr_free_pages 5\npswpin 7\npswpout 8\npgfault 9\n")
    _w(proc, "swaps", "Filename Type Size Used Priority\n/dev/zram0 partition 100 1 100\n")
    _w(proc, "diskstats", "   8  0 sda 1 2 3 4 5 6 7 8 9 10 11\n   7  0 loop0 1 2 3 4 5 6 7 8 9 10 11\n")
    _w(proc, "mounts", "proc /proc proc rw 0 0\n/dev/sda1 / ext4 rw 0 0\n/dev/loop3 /snap/x squashfs ro 0 0\n")
    _w(proc, "net/dev", "Inter-| Receive\n face |bytes\n  eno1: 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16\n")
    for k in ("cpu", "memory", "io"):
        _w(proc, f"pressure/{k}", "some avg10=0.00 avg60=0.00 avg300=0.00 total=0\n")
    _w(sys_, "devices/system/cpu/cpu0/topology/core_id", "0\n")
    _w(sys_, "devices/system/cpu/cpu1/topology/core_id", "1\n")
    _w(sys_, "devices/cpu_core/cpus", "0-1\n")
    _w(sys_, "class/hwmon/hwmon0/name", "coretemp\n")
    _w(sys_, "class/hwmon/hwmon0/temp1_label", "Package id 0\n")
    _w(sys_, "class/hwmon/hwmon0/temp1_input", "41000\n")
    _w(sys_, "class/hwmon/hwmon0/temp1_max", "100000\n")
    _w(sys_, "class/hwmon/hwmon1/name", "iwlwifi\n")
    _w(sys_, "class/hwmon/hwmon1/temp1_input", "30000\n")
    _w(sys_, "block/sda/queue/rotational", "0\n")
    _w(sys_, "block/loop0/queue/rotational", "0\n")
    _w(sys_, "block/zram0/mm_stat", "10 5 6 0 0 0 0 0\n")
    _w(sys_, "block/sda/device/hwmon3/temp1_input", "35000\n")
    _w(sys_, "class/block/sda1/partition", "1\n")
    os.makedirs(sys_ / "class/net/eno1/device")
    os.makedirs(sys_ / "class/net/wg0")
    return proc, sys_


def _perf(tmp_path, **kw):
    proc, sys_ = _fake_machine(tmp_path)
    got = pcagent.perf(proc=str(proc), sys=str(sys_), home=str(tmp_path), root=str(tmp_path / "r"), now=5.0, **kw)
    return got, pcagent_unpack(got)


def pcagent_unpack(got):
    import base64
    import zlib
    return json.loads(zlib.decompress(base64.b64decode(got["z"])))


def test_perf_carries_stat_fields_and_a_compressed_dictionary(tmp_path):
    got, z = _perf(tmp_path)
    assert got["ok"] is True and got["version"] == pcagent.AGENT_VERSION and got["at"] == 5.0
    assert got["load"] == [0.1, 0.2, 0.3] and isinstance(got["mono"], float)
    assert got["page"] == os.sysconf("SC_PAGE_SIZE") and got["hz"] == os.sysconf("SC_CLK_TCK")
    assert set(z) == {"files", "dirs", "real", "exists", "vfs"}          # `procs` 를 안 물으면 칸이 없다


def test_perf_keys_are_always_the_proc_and_sys_paths_and_only_wanted_lines(tmp_path):
    _, z = _perf(tmp_path)
    f = z["files"]
    assert all(k.startswith(("/proc/", "/sys/")) for k in f), [k for k in f if not k.startswith(("/proc/", "/sys/"))]
    assert f["/proc/stat"].splitlines() == ["cpu  1 2 3 4 5 6 7 8 9 10", "cpu0 1 2 3 4 5 6 7 8 9 10",
                                            "procs_running 2", "procs_blocked 0"]      # `intr` 줄이 크다
    assert f["/proc/vmstat"].splitlines() == ["pswpin 7", "pswpout 8"]
    assert "loop0" not in f["/proc/diskstats"] and "sda" in f["/proc/diskstats"]
    assert f["/proc/mounts"].splitlines() == ["/dev/sda1 / ext4 rw 0 0"]             # `/dev/` 줄만, loop 뺌
    for k in ("meminfo", "loadavg", "swaps", "net/dev", "pressure/cpu", "pressure/memory", "pressure/io"):
        assert "/proc/" + k in f
    assert f["/sys/devices/cpu_core/cpus"] == "0-1\n" and "/sys/devices/cpu_atom/cpus" not in f
    assert "/sys/devices/system/cpu/cpu1/topology/core_id" in f


def test_perf_reads_only_coretemp_hwmon_and_skips_loop_blocks(tmp_path):
    _, z = _perf(tmp_path)
    f = z["files"]
    assert f["/sys/class/hwmon/hwmon0/name"] == "coretemp\n" and f["/sys/class/hwmon/hwmon1/name"] == "iwlwifi\n"
    assert set(k for k in f if k.startswith("/sys/class/hwmon/hwmon0/")) == {
        "/sys/class/hwmon/hwmon0/name", "/sys/class/hwmon/hwmon0/temp1_label", "/sys/class/hwmon/hwmon0/temp1_input",
        "/sys/class/hwmon/hwmon0/temp1_max"}
    assert not any(k.startswith("/sys/class/hwmon/hwmon1/") and not k.endswith("/name") for k in f)   # 다른 센서는 안 읽는다
    assert not any("loop" in k for k in f)
    assert f["/sys/block/sda/queue/rotational"] == "0\n" and f["/sys/block/sda/device/hwmon3/temp1_input"] == "35000\n"
    assert f["/sys/block/zram0/mm_stat"].startswith("10 5 6")
    assert z["dirs"]["/sys/class/hwmon"] == ["hwmon0", "hwmon1"]
    assert z["dirs"]["/sys/devices/system/cpu"] == ["cpu0", "cpu1"]


def test_perf_lists_what_the_console_needs_to_decide_without_the_files(tmp_path):
    _, z = _perf(tmp_path)
    assert "/sys/class/net/eno1/device" in z["exists"] and "/sys/class/net/wg0/device" not in z["exists"]
    assert "/sys/class/block/sda1/partition" in z["exists"]
    assert z["vfs"]["/"][:4] and len(z["vfs"]["/"]) == 5
    assert set(z["vfs"]) == {"/"}                                           # 가상·loop 마운트는 안 싣는다


def _fake_proc(proc, pid, comm, *, utime=5, stime=2, start=900, rss=30, cmd=b"", cgroup=""):
    tail = " ".join(["S", "1", "1", "1", "0", "0", "0", "0", "0", "0", "0", str(utime), str(stime),
                     "0", "0", "20", "0", "1", "0", str(start), "1000", str(rss)])
    _w(proc, f"{pid}/stat", f"{pid} ({comm}) {tail} 0 0\n")
    _w(proc, f"{pid}/cmdline", cmd)
    _w(proc, f"{pid}/cgroup", cgroup)


def test_perf_procs_rows_parse_like_the_consoles_own_scan(tmp_path):
    import boxstat
    proc, _ = _fake_machine(tmp_path)
    rid = "r261219-101500-a1b2c3"
    _fake_proc(proc, 11, "plain", cmd=b"/usr/bin/x\0--flag\0v\0")
    _fake_proc(proc, 12, "we (ird) name", utime=9, stime=1, start=777, rss=44, cmd=b"a b\0c" + b"x" * 9000,
               cgroup=f"0::/user.slice/watchdog-pc-{rid}.service\n")
    _fake_proc(proc, 13, "kthread", cmd=b"")
    (proc / "self").mkdir()                                              # 숫자가 아닌 칸은 건너뛴다
    got = pcagent.perf(procs=True, proc=str(proc), sys=str(tmp_path / "sys"), home=str(tmp_path), root=str(tmp_path / "r"))
    rows = {r[0]: r for r in pcagent_unpack(got)["procs"]}
    assert set(rows) == {11, 12, 13}
    for pid, r in rows.items():
        name, ticks, rss, start = boxstat.proc_stat((proc / str(pid) / "stat").read_bytes())
        assert (r[2], r[3], r[4], r[1]) == (name, ticks, rss, start)    # 같은 해석 — 이름·쓴 틱·rss 쪽·시작 틱
    assert rows[12][2] == "we (ird) name" and rows[12][3] == 10 and rows[12][1] == 777
    assert rows[11][5] == "/usr/bin/x --flag v" and rows[11][6] == ""
    assert len(rows[12][5]) == 8000 and rows[12][6] == rid
    assert rows[13][5] == ""


def test_perf_procs_skip_vanished_and_unreadable_without_failing(tmp_path):
    proc, _ = _fake_machine(tmp_path)
    _fake_proc(proc, 21, "ok", cmd=b"ok")
    (proc / "22").mkdir()                                                # stat 이 없다 — 스캔 사이에 끝났다
    _w(proc, "23/stat", "garbage")                                       # 깨진 글
    got = pcagent.perf(procs=True, proc=str(proc), sys=str(tmp_path / "sys"), home=str(tmp_path), root=str(tmp_path / "r"))
    assert [r[0] for r in pcagent_unpack(got)["procs"]] == [21]


def test_perf_on_an_empty_machine_still_answers(tmp_path):
    got = pcagent.perf(procs=True, proc=str(tmp_path / "p"), sys=str(tmp_path / "s"), home=str(tmp_path),
                       root=str(tmp_path / "r"))
    z = pcagent_unpack(got)
    assert got["ok"] is True and z["files"] == {} and z["procs"] == []


def test_perf_verb_takes_only_its_words(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pcagent, "ROOT", str(tmp_path))
    assert pcagent.parse_ssh("perf") == ("perf", []) and pcagent.parse_ssh("perf procs") == ("perf", ["procs"])
    assert pcagent.parse_ssh("perf procs gpu") == ("perf", ["procs", "gpu"]) and pcagent.parse_ssh("perf gpu-nosmi") == ("perf", ["gpu-nosmi"])
    for bad in ("perf x", "perf gpu procs", "perf gpu gpu", "perf procs extra", "perf 'procs;ls'"):
        with pytest.raises(pcagent.Refusal):
            pcagent.parse_ssh(bad)
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "perf x"}) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "bad-request"
    assert pcagent.main(["pcagent", "perf", "x"], {}) == 1               # 사람이 쳐도 같다
    capsys.readouterr()
    assert pcagent.main(["pcagent"], {"SSH_ORIGINAL_COMMAND": "perf"}) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["version"] == pcagent.AGENT_VERSION and "z" in out and "procs" not in out


def test_perf_is_listed_in_the_head_table():
    assert "perf [procs]" in pcagent.__doc__
