"""GPU 값(이슈 #20864) — 모으기(`pcagent.gpu_raw`, 가짜 sysfs 와 가짜 `nvidia-smi`), 해석(`gpustat.parse`), 묻고 쉬는 규칙(`gpustat.Track`).
실물 GPU 로는 안 쟀다 — `--query-gpu` 의 칸 이름은 남이 올린 `--help-query-gpu` 출력에서 옮겼고, 프로세스 목록의 칸 이름과
CSV 의 `[N/A]`·`MiB` 꼴은 공식 문서에서 확인하지 못했다. 프로세스 쪽이 틀리면 그 목록만 안 보이고 카드의 값은 선다."""
import base64
import json
import os
import time
import zlib

import pytest

import boxstat
import gpustat
import pcagent

NV, NV2, AMD = "0000:01:00.0", "0000:02:00.0", "0000:03:00.0"
ROW = "00000000:01:00.0, GPU-aaa, 45 %, 1024 MiB, 24564 MiB, 61, NVIDIA GeForce RTX 4090\n"
ROW2 = "00000000:02:00.0, GPU-bbb, [N/A], 10 MiB, 24564 MiB, [Not Supported], NVIDIA RTX, A5000\n"
APPS = "4242, GPU-aaa, 900 MiB, /usr/bin/python3 --token sk-secret-value\n7, GPU-aaa, [N/A], /opt/a,b/app\n"
MB = 1 << 20


@pytest.fixture(autouse=True)
def _names(monkeypatch):
    monkeypatch.setattr(gpustat, "_NAMES", {("10de", "2684"): "GeForce RTX 4090", ("1002", "744c"): "Radeon RX 7900 XT"})


class Pci:
    """가짜 `/sys/bus/pci/devices` 와 가짜 `nvidia-smi`."""

    def __init__(self, root, monkeypatch):
        self.sys, self.bin, self.log = root / "sys", root / "bin", root / "smi.log"
        self.bin.mkdir(parents=True)
        monkeypatch.setenv("PATH", f"{self.bin}:/usr/bin:/bin")
        monkeypatch.setattr(pcagent, "_SMI_PLACES", ())
        monkeypatch.setattr(pcagent, "_SMI_STUCK", [])

    def card(self, addr, vendor, device="0x2684", cls="0x030000", driver="nvidia", rt="active", **files):
        d = self.sys / "bus/pci/devices" / addr
        (d / "power").mkdir(parents=True)
        for k, v in {"vendor": vendor, "device": device, "class": cls, "power/runtime_status": rt, **files}.items():
            (d / k).parent.mkdir(parents=True, exist_ok=True)
            (d / k).write_text(v + "\n")
        if driver:
            (self.sys / "drivers" / driver).mkdir(parents=True, exist_ok=True)
            (d / "driver").symlink_to(self.sys / "drivers" / driver)
        return d

    def smi(self, gpus=ROW, apps=APPS, rc=0, sleep=0, apps_sh=""):
        """부를 때마다 한 줄 적고 정한 글을 낸다."""
        p = self.bin / "nvidia-smi"
        (self.bin / "gpus").write_text(gpus)
        (self.bin / "apps").write_text(apps)
        p.write_text(f'#!/bin/sh\necho "$1" >> {self.log}\necho "$*" >> {self.log}.args\n' + (f"exec sleep {sleep}\n" if sleep else "")
                     + f'case "$1" in --query-gpu=*) cat {self.bin}/gpus;; *) {apps_sh or f"cat {self.bin}/apps"};; esac\nexit {rc}\n')
        p.chmod(0o755)

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def raw(self, **kw):
        return pcagent.gpu_raw(sys_=str(self.sys), dxg=str(self.sys / "dxg"), **kw)


@pytest.fixture
def pci(tmp_path, monkeypatch):
    return Pci(tmp_path, monkeypatch)


def _parse(raw):
    return gpustat.parse(json.loads(json.dumps(raw)), boxstat.shown_cmdline)       # 다른 PC 의 답은 JSON 을 거친다


# ── 모으기와 해석 ────────────────────────────────────────────────────────────────

def test_a_pc_without_a_gpu_calls_nothing(pci):
    """인텔 내장 그래픽과 화면 장치가 아닌 NVIDIA(소리 장치)는 안 센다. `nvidia-smi` 가 깔려 있어도 안 부른다."""
    pci.smi()
    pci.card("0000:00:02.0", "0x8086", driver="i915")
    pci.card("0000:01:00.1", "0x10de", cls="0x040300", driver="snd_hda_intel")
    assert pci.raw(apps=True) is None and pci.calls() == [] and _parse(None) == ([], None)


def test_nvidia_values_and_processes(pci):
    pci.smi()
    pci.card(NV, "0x10de")
    cards, apps = _parse(pci.raw(apps=True))
    assert cards == [{"id": NV, "vendor": "nvidia", "name": "NVIDIA GeForce RTX 4090", "util": 45.0, "used": 1024 * MB, "total": 24564 * MB,
                      "temp": 61.0, "asleep": False, "why": ""}]
    assert [(a["pid"], a["gpu"], a["mem"]) for a in apps] == [(4242, NV, 900 * MB), (7, NV, None)]
    assert "sk-secret" not in apps[0]["name"] and apps[0]["name"].startswith("/usr/bin/python3") and apps[1]["name"] == "/opt/a,b/app"
    assert len(pci.calls()) == 2


def test_without_apps_the_process_list_is_not_asked(pci):
    pci.smi()
    pci.card(NV, "0x10de")
    assert _parse(pci.raw())[1] is None and pci.calls() == [pcagent.SMI_GPUS]


def test_two_cards_and_a_field_the_card_does_not_have(pci):
    pci.smi(ROW2 + ROW)
    pci.card(NV, "0x10de")
    pci.card(NV2, "0x10de")
    one, two = _parse(pci.raw())[0]
    assert (one["id"], one["util"]) == (NV, 45.0)
    assert (two["id"], two["util"], two["temp"], two["name"], two["why"]) == (NV2, None, None, "NVIDIA RTX, A5000", "")


def test_a_card_missing_from_the_list_says_so(pci):
    pci.smi(ROW)
    pci.card(NV, "0x10de")
    pci.card(NV2, "0x10de")
    assert [c["why"] for c in _parse(pci.raw())[0]] == ["", "nvidia-smi 목록에 이 GPU 가 없다"]


@pytest.mark.parametrize("rc,out,want", [
    (9, "NVIDIA-SMI has failed", "드라이버가 올라와 있지 않다"), (15, "", "버스에서 빠졌"),
    (18, "\nFailed to initialize NVML: Driver/library version mismatch\n", "종료 코드 18 로 끝났다 — Failed to initialize NVML")])
def test_a_failing_driver_is_not_no_gpu(pci, rc, out, want):
    pci.smi(out, rc=rc)
    pci.card(NV, "0x10de")
    [c] = _parse(pci.raw(apps=True))[0]
    assert want in c["why"] and c["name"] == "NVIDIA GeForce RTX 4090" and c["util"] is None and len(pci.calls()) == 1


def test_no_nvidia_smi_on_a_pc_with_the_card(pci):
    pci.card(NV, "0x10de", driver="nouveau")
    [c] = _parse(pci.raw())[0]
    assert "nvidia-smi 가 없다" in c["why"]


def test_a_hung_nvidia_smi_is_cut_and_not_piled_up(pci, monkeypatch):
    monkeypatch.setattr(pcagent, "GPU_S", 0.3)
    pci.smi(sleep=30)
    pci.card(NV, "0x10de")
    t = time.monotonic()
    [c] = _parse(pci.raw(apps=True))[0]
    assert "안에 답하지 않았다" in c["why"] and time.monotonic() - t < 5

    class Stuck:
        def poll(self):
            return None
    pcagent._SMI_STUCK.append(Stuck())              # 죽여도 안 끝난 것이 남아 있으면 새로 안 부른다
    n = len(pci.calls())
    assert "안에 답하지 않았다" in _parse(pci.raw())[0][0]["why"] and len(pci.calls()) == n


def test_a_sleeping_card_is_not_woken(pci):
    pci.smi()
    pci.card(NV, "0x10de", rt="suspended")
    pci.card(AMD, "0x1002", "0x744c", driver="amdgpu", rt="suspended", gpu_busy_percent="3")
    raw = pci.raw(apps=True)
    assert pci.calls() == [] and "smi" not in raw and all("files" not in c for c in raw["cards"])
    assert [(c["asleep"], c["why"], c["util"]) for c in _parse(raw)[0]] == [(True, "", None)] * 2


def test_a_card_given_to_a_vm_is_not_this_pcs(pci):
    pci.smi()
    pci.card(NV, "0x10de", driver="vfio-pci")
    assert pci.raw() is None and pci.calls() == []


def test_amd_reads_sysfs_only(pci):
    pci.card(AMD, "0x1002", "0x744c", driver="amdgpu", gpu_busy_percent="87", mem_info_vram_used=str(5 * MB), mem_info_vram_total=str(20 * MB),
             **{"hwmon/hwmon3/temp1_input": "54000"})
    [c] = _parse(pci.raw(apps=True))[0]
    assert (c["name"], c["util"], c["used"], c["total"], c["temp"], c["why"]) == ("AMD Radeon RX 7900 XT", 87.0, 5 * MB, 20 * MB, 54.0, "")


@pytest.mark.parametrize("driver,want", [("", "올라와 있지 않다"), ("radeon", "radeon"), ("amdgpu", "값 파일을 못 읽었다")])
def test_amd_without_values_says_why(pci, driver, want):
    pci.card(AMD, "0x1002", "0x744c", driver=driver)
    assert want in _parse(pci.raw())[0][0]["why"]


def test_wsl_has_no_pci_card_but_has_nvidia_smi(pci):
    pci.smi()
    assert pci.raw() is None                        # `/dev/dxg` 가 없으면 남은 도구일 뿐이다
    pci.sys.mkdir()
    (pci.sys / "dxg").touch()
    [c] = _parse(pci.raw())[0]
    assert (c["name"], c["util"]) == ("NVIDIA GeForce RTX 4090", 45.0)
    pci.smi("", rc=9)
    assert "드라이버" in _parse(pci.raw())[0][0]["why"]


@pytest.mark.parametrize("raw", [
    7, [], {}, {"cards": 3}, {"cards": [3, {"addr": 1, "vendor": "nvidia"}, {"addr": "x", "vendor": "intel"}]},
    {"cards": [{"addr": NV, "vendor": "nvidia", "device": ["a"]}], "smi": {"rc": 0, "out": 5, "apps": 6}},
    {"cards": [{"addr": NV, "vendor": "nvidia"}], "smi": {"rc": "0", "out": "x"}},
    {"cards": [{"addr": NV, "vendor": "nvidia"}], "smi": {"rc": None, "err": ["x"]}},
    {"cards": [{"addr": NV, "vendor": "nvidia"}], "smi": {"rc": 0, "out": "", "apps_err": {"rc": None, "err": {"a": 1}}}},
    {"cards": [{"addr": NV, "vendor": "nvidia"}], "smi": {"rc": 0, "out": "", "apps_err": [1]}},
    {"cards": [{"addr": AMD, "vendor": "amd", "files": {"gpu_busy_percent": "9" * 400, "mem_info_vram_used": "-1", "temp1_input": []}}]},
    {"cards": [{"addr": NV + "\ud800", "vendor": "nvidia"}], "smi": {"rc": 0, "out": "a,b\n,,,,,,\n" + "\ud800" * 9, "apps": ",,,\n1\n"}}])
def test_junk_from_another_pc_never_raises(raw):
    t = _track()
    t.take(raw, 0)
    cards, _apps = gpustat.parse(raw, boxstat.shown_cmdline)
    json.dumps([t.cards, t.apps, t.apps_why], allow_nan=False, ensure_ascii=False).encode()
    json.dumps(cards, allow_nan=False, ensure_ascii=False).encode()
    assert all(c["util"] is None for c in cards)


def test_pci_name_reads_the_product_in_brackets(tmp_path):
    ids = tmp_path / "pci.ids"
    ids.write_text("# 머리\n1002  AMD\n\t2684  Wrong\n10de  NVIDIA\n\t2684  AD102 [GeForce RTX 4090]\n\t\t1043 1  Sub [x]\n\t2685  AD102GL\n8086  Intel\n")
    gpustat._NAMES.clear()
    assert [gpustat.pci_name("10de", d, (str(tmp_path / "no"), str(ids))) for d in ("2684", "2685", "9999")] == ["GeForce RTX 4090", "AD102GL", ""]


def test_only_the_awake_card_is_asked_when_another_sleeps(pci):
    pci.smi()
    pci.card(NV, "0x10de")
    pci.card(NV2, "0x10de", rt="suspended")
    one, two = _parse(pci.raw())[0]
    assert (one["util"], two["asleep"], two["why"]) == (45.0, True, "") and (pci.log.parent / "smi.log.args").read_text().strip().endswith("-i " + NV)


def test_a_failing_exit_code_keeps_the_cards_it_did_list(pci):
    """한 장이 버스에서 빠져도 답한 카드의 값은 산다."""
    pci.smi(rc=15)
    pci.card(NV, "0x10de")
    pci.card(NV2, "0x10de")
    raw = pci.raw()
    one, two = _parse(raw)[0]
    assert (one["util"], one["why"]) == (45.0, "") and "버스에서 빠졌" in two["why"]
    t = _track()
    t.want(0)
    t.take(raw, 0)
    assert t.word(0) == "gpu"                       # 값이 오는데 쉬면 묵은 값을 지금 값으로 보인다


@pytest.mark.parametrize("sh,secs,want", [("exec sleep 30", gpustat.SLOW_S, "안에 답하지 않았다"), ("exit 3", gpustat.BAD_S, "종료 코드 3")])
def test_a_failing_process_list_rests_alone_and_says_why(pci, monkeypatch, sh, secs, want):
    """프로세스 물음만 멈추면 카드 값은 그대로 두고 그 물음만 쉰다."""
    monkeypatch.setattr(pcagent, "GPU_S", 0.5)
    pci.smi(apps_sh=sh)
    pci.card(NV, "0x10de")
    t = _track()
    t.want(0)
    t.take(pci.raw(apps=True), 0)
    assert t.cards[0]["util"] == 45.0 and t.cards[0]["why"] == "" and t.apps is None and want in t.apps_why
    t.want(secs - 1)
    assert t.word(secs - 1) == "gpu-noapps"
    t.take(pci.raw(), secs - 1)
    assert want in t.apps_why and t.cards[0]["util"] == 45.0
    t.want(secs)
    assert t.word(secs) == "gpu"
    t.take({"cards": OK["cards"], "smi": {"rc": 0, "out": ROW, "apps": APPS}}, secs)
    assert t.apps_why == "" and len(t.apps) == 2 and t.word(secs) == "gpu"


# ── 언제 재나 ──────────────────────────────────────────────────────────────────

def _track():
    return gpustat.Track(boxstat.shown_cmdline)


OK = {"cards": [{"addr": NV, "vendor": "nvidia"}], "smi": {"rc": 0, "out": ROW}}


def test_track_asks_only_while_someone_looks():
    t = _track()
    assert t.word(0) == ""
    t.want(0)
    assert t.word(0) == t.word(gpustat.ASK_S - 1) == "gpu" and t.word(gpustat.ASK_S) == ""
    t.take(OK, 1)
    t.rest(5)
    assert t.cards
    t.rest(gpustat.ASK_S)
    assert t.cards == [] and not t.seen


def test_track_without_a_gpu_does_not_look_again():
    t = _track()
    t.want(0)
    t.take(None, 0)
    for now in (5, 300, gpustat.NONE_S - 1):
        t.want(now)
        assert t.word(now) == ""
    t.want(gpustat.NONE_S)
    assert t.word(gpustat.NONE_S) == "gpu"


@pytest.mark.parametrize("smi,secs", [({"rc": 9, "out": ""}, gpustat.BAD_S), ({"rc": None, "err": "timeout"}, gpustat.SLOW_S)])
def test_track_rests_a_failing_nvidia_smi_but_keeps_the_reason(smi, secs):
    """쉬는 동안에도 까닭이 남고 AMD 는 계속 잰다."""
    t = _track()
    amd = {"addr": AMD, "vendor": "amd", "driver": "amdgpu", "files": {"gpu_busy_percent": "5"}}
    t.want(0)
    t.take({"cards": [OK["cards"][0], amd], "smi": smi}, 0)
    why = t.cards[0]["why"]
    t.want(secs - 1)
    assert why and t.word(secs - 1) == "gpu-nosmi"
    t.take({"cards": [OK["cards"][0], {**amd, "files": {"gpu_busy_percent": "77"}}]}, secs - 1)
    assert t.cards[0]["why"] == why and t.cards[1]["util"] == 77.0
    assert t.word(secs) == "gpu"
    t.take(OK, secs)
    assert t.cards[0]["why"] == "" and t.word(secs) == "gpu"


# ── 수집기 ────────────────────────────────────────────────────────────────────

def _box(tmp_path, pci, now):
    (tmp_path / "proc").mkdir(exist_ok=True)
    return boxstat.Sampler(proc=str(tmp_path / "proc"), sys=str(pci.sys), clock=lambda: now[0], wall=lambda: now[0])


def test_sampler_measures_only_when_the_screen_asks(tmp_path, pci):
    pci.smi()
    pci.card(NV, "0x10de")
    now = [100.0]
    s = _box(tmp_path, pci, now)
    s.procs_wanted()                                # 상태 표시줄의 물음은 GPU 를 안 깨운다
    s.tick(now[0])
    assert s.view()["gpu"] is None and pci.calls() == []
    s.gpu_wanted()
    s.gpu_first()                                   # 다음 회차를 안 기다린다
    g = s.view()["gpu"]
    assert g["cards"][0]["util"] == 45.0 and g["cards"][0]["hist"] == [] and g["apps"][0]["pid"] == 4242 and g["apps_more"] == 0
    s.gpu_first()
    assert len(pci.calls()) == 2
    for _ in range(2):
        now[0] += 5
        s.tick(now[0])
    assert s.view()["gpu"]["cards"][0]["hist"] == [45.0, 45.0]
    now[0] += gpustat.ASK_S
    s.tick(now[0])
    n = len(pci.calls())
    assert s.view()["gpu"] is None and n == 6
    s.gpu_wanted()                                  # 다시 보면 앞의 흐름이 빈칸을 두고 이어진다
    now[0] += 5
    s.tick(now[0])
    assert s.view()["gpu"]["cards"][0]["hist"] == [45.0, 45.0, None, 45.0]


def test_sampler_on_a_pc_without_a_gpu_looks_once(tmp_path, pci, monkeypatch):
    now, looks = [100.0], []
    s = _box(tmp_path, pci, now)
    monkeypatch.setattr(pcagent, "gpu_raw", lambda **kw: looks.append(kw))
    for _ in range(20):
        s.gpu_wanted()
        s.tick(now[0])
        now[0] += 5
    assert len(looks) == 1 and s.view()["gpu"] is None


def test_perf_carries_gpu_only_when_asked(tmp_path, pci):
    pci.smi()
    pci.card(NV, "0x10de")

    def z(sys_=pci.sys, **kw):
        got = pcagent.perf(proc=str(tmp_path), sys=str(sys_), home=str(tmp_path), root=str(tmp_path), **kw)
        return json.loads(zlib.decompress(base64.b64decode(got["z"])))
    assert "gpu" not in z() and pci.calls() == []
    assert "apps" not in z(gpu="gpu")["gpu"]["smi"] and "apps" in z(gpu="gpu", procs=True)["gpu"]["smi"]
    n = len(pci.calls())
    assert "smi" not in z(gpu="gpu-nosmi")["gpu"] and len(pci.calls()) == n
    empty = z(tmp_path / "none", gpu="gpu")
    assert "gpu" in empty and empty["gpu"] is None


def test_waiting_for_the_gpu_does_not_stretch_the_other_values(tmp_path, pci, monkeypatch):
    """GPU 를 기다린 초가 다른 값의 시간 차에 섞이면 CPU % 가 틀린다(300% 나 36% 로 튀었다)."""
    order = []
    monkeypatch.setattr(pcagent, "gpu_raw", lambda **kw: order.append("gpu"))
    now = [100.0]
    s = _box(tmp_path, pci, now)
    monkeypatch.setattr(s, "_scan", lambda: order.append("procs") or ({}, {}))
    s.procs_wanted()
    s.gpu_wanted()
    s.tick(now[0])
    assert order == ["procs", "gpu"]
    clock = [50.0]
    monkeypatch.setattr(pcagent.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(pcagent, "gpu_raw", lambda **kw: clock.__setitem__(0, clock[0] + 3))
    got = pcagent.perf(proc=str(tmp_path), sys=str(pci.sys), home=str(tmp_path), root=str(tmp_path), gpu="gpu")
    assert got["mono"] == 50.0 and clock[0] == 53.0


@pytest.mark.skipif(not os.path.isdir("/sys/bus/pci/devices"), reason="sysfs 가 없다")
def test_this_machine_can_be_scanned():
    """진짜 `/sys` 로 — 예외 없이 끝나고 줄마다 꼴이 맞는다."""
    for c in pcagent.gpu_cards():
        assert c["vendor"] in ("nvidia", "amd") and c["addr"].count(":") == 2
