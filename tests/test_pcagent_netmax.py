"""최대 속도(`pcagent.py`, 이슈 #20768) — `tc`·`ip` 를 흉내 낸 커널로 잰다. 진짜 커널은 `tests/live/netmax_ns.py` 가 잰다.

가짜 커널은 바꾸는 명령마다 「필터가 가리키는 가상 장치가 켜져 있다」를 본다 — 깨지면 그 PC 가 네트워크에서 끊긴다."""
import itertools
import json
import os

import pytest

import pcagent

IN, OUT = pcagent.NET_MAX_IN, pcagent.NET_MAX_OUT
MUTATE = {"add", "del", "set", "replace"}


class Killed(BaseException):
    """명령 사이에서 고리가 죽었다."""


class Link:                                              # 같은 이름으로 다시 만들어도 다른 장치다 — 견주기는 `is` 여야 한다
    def __init__(self, kind, up, real):
        self.kind, self.up, self.real = kind, up, real


class Net:
    def __init__(self, *real):
        self.links = {x: Link(kind=None, up=True, real=True) for x in ("lo",) + real}
        self.links["lo"].real = False
        self.hooks, self.filters, self.cake, self.calls = {}, {}, {}, []
        self.fail = self.broken = None
        self.guard = True

    def devs(self):
        return sorted(x for x, v in self.links.items() if v.real)

    def cut(self):
        """패킷이 버려지는 장치 — 필터가 없거나 꺼진 장치를 가리킨다."""
        return sorted({dev for (dev, _side), rows in self.filters.items() for r in rows
                       if r["to"] is not None and not (r["to"] in self.links.values() and r["to"].up)})

    def run(self, argv, timeout=None):
        assert timeout and all(isinstance(x, str) for x in argv)
        if self.broken and self.broken(argv):
            return 1, "", "읽지 못한다"
        if not MUTATE & set(argv[:4]):
            return self.read(argv)
        self.calls.append(" ".join(argv))
        how = self.fail(len(self.calls) - 1, self.calls[-1]) if self.fail else None
        if how == "no":
            return 2, "", "RTNETLINK answers: 가짜 실패"
        err = self.change(list(argv))
        assert not (self.guard and self.cut()), ("끊겼다", self.calls)
        if how == "late":                                # 시한에 걸렸지만 커널은 이미 했다
            return 124, "", "timeout"
        if how == "kill":
            raise Killed
        return (2, "", err) if err else (0, "", "")

    def name(self, link):
        return next((k for k, v in self.links.items() if v is link), "*")

    def read(self, a):
        if a == ["ip", "-j", "-d", "link", "show"]:
            return 0, json.dumps([{"ifname": k, "flags": ["UP"] if v.up else [], **({"linkinfo": {"info_kind": v.kind}} if v.kind else {})}
                                  for k, v in self.links.items()]), ""
        if a == ["tc", "-j", "qdisc", "show"]:
            rows = [{"kind": k, "handle": "ffff:", "dev": d, "parent": "ffff:fff1", "options": {}} for d, k in self.hooks.items()]
            rows += [{"kind": "fq_codel", "dev": d, "root": True, "options": {}} for d in self.devs()]
            rows += [{"kind": "cake", "dev": d, "root": True, "options": {"bandwidth": r, "diffserv": "besteffort", "ingress": i}}
                     for d, (r, i) in self.cake.items()]
            return 0, json.dumps(rows), ""
        assert a[:5] == ["tc", "-j", "filter", "show", "dev"] and len(a) == 7, a
        if a[5] not in self.links:
            return 1, "", 'Cannot find device "%s"' % a[5]
        out = []
        for r in self.filters.get((a[5], a[6]), []):
            head = {"protocol": "all", "pref": r["pref"], "kind": r["kind"], "chain": 0}
            act = {"order": 1, "kind": "mirred", "mirred_action": "redirect", "to_dev": self.name(r["to"])}
            out += [head, dict(head, options={"handle": 1, "actions": [act] if r["to"] is not None else []})]
        return 0, json.dumps(out), ""

    def change(self, a):
        if a[:3] == ["ip", "link", "add"]:
            assert a[4:] == ["type", "ifb"]
            if a[3] in self.links:
                return "File exists"
            self.links[a[3]] = Link(kind="ifb", up=False, real=False)
        elif a[:3] == ["ip", "link", "set"]:
            if a[3] not in self.links:
                return "Cannot find device"
            if a[4:] == ["up"]:
                self.links[a[3]].up = True
            else:
                assert a[4:] == ["addrgenmode", "none"] and not self.links[a[3]].up     # 켠 뒤면 주소가 이미 섰다
        elif a[:3] == ["ip", "link", "del"]:
            if not self.links.pop(a[3], None):
                return "Cannot find device"
            self.cake.pop(a[3], None)
        elif a[:4] == ["tc", "qdisc", "replace", "dev"]:
            assert a[5:8] == ["root", "cake", "bandwidth"] and a[9] == "besteffort" and a[4] in (IN, OUT)
            assert a[10:] == (["ingress"] if a[4] == IN else [])
            self.cake[a[4]] = (int(a[8][:-4]) * 125000, a[4] == IN)
        elif a[:4] == ["tc", "qdisc", "add", "dev"]:
            assert a[5:] == ["clsact"]
            if a[4] not in self.links or a[4] in self.hooks:
                return "Exclusivity flag on, cannot modify."
            self.hooks[a[4]] = "clsact"
        elif a[:4] == ["tc", "qdisc", "del", "dev"]:
            assert a[5:] == ["clsact"]
            if not self.hooks.pop(a[4], None):
                return "Cannot find specified qdisc"
            self.filters = {k: v for k, v in self.filters.items() if k[0] != a[4]}
        elif a[:4] == ["tc", "filter", "add", "dev"]:
            assert a[6:14] == ["pref", "20768", "matchall", "action", "mirred", "egress", "redirect", "dev"]
            if self.hooks.get(a[4]) != "clsact" or a[14] not in self.links:
                return "Cannot find device"
            self.filters.setdefault((a[4], a[5]), []).append({"pref": 20768, "kind": "matchall", "to": self.links[a[14]]})
        elif a[:4] == ["tc", "filter", "del", "dev"]:
            assert a[6:] == ["pref", "20768"]
            rows = self.filters.get((a[4], a[5]), [])
            if not any(r["pref"] == 20768 for r in rows):
                return "Cannot find specified filter chain."
            self.filters[a[4], a[5]] = [r for r in rows if r["pref"] != 20768]
        else:
            raise AssertionError(a)
        return None

    def foreign(self, dev, side="ingress"):
        self.hooks[dev] = "clsact"
        self.filters.setdefault((dev, side), []).append({"pref": 49152, "kind": "bpf", "to": None})

    def pull(self, dev):
        del self.links[dev]
        self.hooks.pop(dev, None)
        self.filters = {k: v for k, v in self.filters.items() if k[0] != dev}

    def fix(self, mbps):
        self.calls = []
        return pcagent.net_max_fix(self.run, self.devs, mbps)

    def held(self, mbps, *devs):
        """정한 값이 이 장치들에만 온전히 걸렸나."""
        return self.cake == {IN: (mbps * 125000, True), OUT: (mbps * 125000, False)} \
            and {k: [r["to"] for r in v if r["to"]] for k, v in self.filters.items() if any(r["to"] for r in v)} \
            == {(d, s): [self.links[x]] for d in devs for s, x in (("ingress", IN), ("egress", OUT))}

    def clean(self):
        return not self.cake and IN not in self.links and OUT not in self.links and not any(r["to"] for v in self.filters.values() for r in v)


OK = {"why": "", "what": ""}


def test_first_time_puts_filters_last():
    net = Net("eth0", "wlan0")
    assert net.fix(20) == dict(OK, on=20) and net.held(20, "eth0", "wlan0")
    first = next(i for i, x in enumerate(net.calls) if "filter add" in x)
    assert all("filter add" in x or "clsact" in x for x in net.calls[first:])
    assert net.calls[:4] == ["ip link add wdcap-in type ifb", "ip link set wdcap-in addrgenmode none", "ip link set wdcap-in up",
                             "tc qdisc replace dev wdcap-in root cake bandwidth 20mbit besteffort ingress"]
    assert "tc filter add dev eth0 egress pref 20768 matchall action mirred egress redirect dev wdcap-out" in net.calls


def test_already_right_calls_nothing():
    net = Net("eth0")
    net.fix(20)
    assert net.fix(20) == dict(OK, on=20) and net.calls == []
    idle = Net("eth0")
    assert idle.fix(0) == dict(OK, on=0) and idle.calls == []


def test_new_value_changes_only_cake():
    net = Net("eth0")
    net.fix(20)
    assert net.fix(60) == dict(OK, on=60) and net.held(60, "eth0")
    assert net.calls == ["tc qdisc replace dev wdcap-in root cake bandwidth 60mbit besteffort ingress",
                         "tc qdisc replace dev wdcap-out root cake bandwidth 60mbit besteffort"]


def test_new_device_gets_only_its_own():
    net = Net("eth0")
    net.fix(20)
    net.links["usb0"] = Link(kind=None, up=True, real=True)
    assert net.fix(20) == dict(OK, on=20) and net.held(20, "eth0", "usb0")
    assert len(net.calls) == 3 and all(" usb0 " in x for x in net.calls)


def test_clearing_takes_filters_first_and_leaves_nothing():
    net = Net("eth0", "wlan0")
    net.fix(20)
    assert net.fix(0) == dict(OK, on=0) and net.clean() and net.hooks == {}
    assert [x for x in net.calls if x.startswith("ip link")] == net.calls[-2:] == ["ip link del wdcap-in", "ip link del wdcap-out"]


@pytest.mark.parametrize("mark", ["ingress", "filter", "egress-filter"])
def test_a_device_someone_else_uses_is_left_alone(mark):
    net = Net("eth0", "wlan0")
    if mark == "ingress":
        net.hooks["eth0"] = "ingress"
    else:
        net.foreign("eth0", "ingress" if mark == "filter" else "egress")
    hooks, theirs = dict(net.hooks), {k: list(v) for k, v in net.filters.items()}
    got = net.fix(20)
    assert got == {"on": 0, "why": "other", "what": "eth0"} and net.held(20, "wlan0")       # 한 장치가 새니 걸렸다고 하지 않는다
    assert not any(" eth0 " in x for x in net.calls)
    assert net.fix(20) == got and net.calls == []
    net.fix(0)
    assert net.clean() and net.hooks == hooks and {k: v for k, v in net.filters.items() if v} == theirs


def test_steps_aside_when_someone_else_comes_later():
    net = Net("eth0", "wlan0")
    net.fix(20)
    net.foreign("eth0")
    assert net.fix(20)["what"] == "eth0" and net.held(20, "wlan0") and len(net.calls) == 2
    assert net.fix(20)["what"] == "eth0" and net.calls == []


def test_an_empty_clsact_is_used():
    net = Net("eth0")
    net.hooks["eth0"] = "clsact"
    assert net.fix(20)["on"] == 20 and not any("clsact" in x for x in net.calls)


def test_ifb_gone_or_down_is_the_first_thing_repaired():
    net = Net("eth0", "wlan0")
    net.fix(20)
    net.guard = False
    net.links[OUT].up = False
    assert net.cut() == ["eth0", "wlan0"]
    assert net.fix(20) == dict(OK, on=20) and net.calls == ["ip link set wdcap-out addrgenmode none", "ip link set wdcap-out up"]
    del net.links[IN], net.cake[IN]
    assert net.cut() == ["eth0", "wlan0"]
    assert net.fix(20) == dict(OK, on=20) and net.held(20, "eth0", "wlan0")
    # 없는 장치를 가리키는 필터부터 뗀다 — 새로 만드는 것보다 먼저
    assert net.calls[:2] == ["tc filter del dev %s ingress pref 20768" % x for x in ("eth0", "wlan0")]
    del net.links[IN], net.links[OUT]
    net.cake.clear()
    assert net.fix(0) == dict(OK, on=0) and net.clean() and not net.cut()


def _starts():
    def old(net):
        net.fix(20)

    def half(net):                                       # 앞 회차가 필터 하나만 달고 죽었다
        net.fail = lambda i, x: "kill" if "filter add" in x else None
        with pytest.raises(Killed):
            net.fix(20)
        net.fail = None

    def grown(net):
        net.fix(20)
        net.links["usb0"] = Link(kind=None, up=True, real=True)

    def shared(net):
        net.fix(20)
        net.foreign("wlan0")
    return [lambda net: None, old, half, grown, shared]


@pytest.mark.parametrize("start,mbps,how", itertools.product(range(5), (0, 60), ("no", "late", "kill")))
def test_any_step_may_fail_and_the_pc_stays_reachable(start, mbps, how):
    """명령 하나하나에서 지거나 죽어 본다. 끊김은 가짜 커널이 명령마다 본다."""
    for at in range(40):
        net = Net("eth0", "wlan0")
        _starts()[start](net)
        net.fail = lambda i, x, at=at: how if i == at else None
        try:
            got = net.fix(mbps)
        except Killed:
            got = None
        if len(net.calls) <= at:
            assert at or not mbps
            break
        net.fail = None
        assert not net.cut()
        if got and got["why"] == "error":
            assert got["on"] == 0 or not net.clean()
            if mbps:
                assert net.clean() and set(net.hooks) <= ({"wlan0"} if start == 4 else set()), (at, net.calls)
        if at % 2:                                       # 유닛의 뒤처리가 돈 때와 못 돈 때
            pcagent.net_max_clear(net.run, net.devs)
            assert net.clean()
        got = net.fix(mbps)
        left = [x for x in net.devs() if not (start == 4 and x == "wlan0")]
        assert net.held(60, *left) if mbps else net.clean()
        assert got["why"] == ("other" if start == 4 and mbps else "")
    else:
        raise AssertionError("끝나지 않는다")


def test_filter_that_will_not_go_keeps_the_ifb_up():
    net = Net("eth0", "wlan0")
    net.fix(20)
    net.fail = lambda i, x: "no" if "eth0" in x and " del " in x else None
    got = net.fix(0)
    assert got["why"] == "error" and "eth0" in got["what"] and got["on"] == 20
    assert net.links[IN].up and net.links[OUT].up and net.cake and not any("ip link del" in x for x in net.calls)
    assert not net.filters.get(("wlan0", "ingress"))
    net.fail = lambda i, x: "no" if "filter del" in x else None       # 필터는 안 떨어져도 자리째 걷힌다
    assert net.fix(0) == dict(OK, on=0) and net.clean() and net.hooks == {}


def test_missing_module_leaves_no_trace():
    for word in ("type ifb", "cake", "clsact", "filter add"):
        net = Net("eth0")
        net.fail = lambda i, x, word=word: "no" if word in x and " del " not in x else None
        got = net.fix(20)
        assert got["on"] == 0 and got["why"] == "error" and word in got["what"], word
        assert net.clean() and net.hooks == {}


def test_no_ipv6_kernel_is_fine():
    net = Net("eth0")
    net.fail = lambda i, x: "no" if "addrgenmode" in x else None
    assert net.fix(20) == dict(OK, on=20)


def test_unreadable_state_changes_nothing():
    net = Net("eth0")
    net.fix(20)
    net.broken = lambda a: a[0] == "tc"
    got = net.fix(60)
    assert got["why"] == "error" and got["on"] == 0 and net.calls == []
    # 한 장치의 필터만 못 읽을 때 걷기 — 우리 표지의 것은 떼어 보고, 떼었는지 모르니 가상 장치를 둔다
    net.broken = lambda a: "filter" in a and "show" in a
    got = net.fix(0)
    assert got["why"] == "error" and not any(net.filters.values()) and net.links[IN].up


def test_device_pulled_midway_is_not_a_failure():
    net = Net("eth0", "usb0")
    net.fail = lambda i, x: (net.pull("usb0") if "usb0" in net.links and "filter add dev usb0" in x else None) and None
    assert net.fix(20) == dict(OK, on=20) and net.held(20, "eth0")


def test_another_device_with_our_name_and_no_device_at_all():
    net = Net("eth0")
    net.links[IN] = Link(kind="dummy", up=True, real=False)
    assert "다른 장치" in net.fix(20)["what"] and net.calls == []
    assert net.fix(0)["why"] == "" and IN in net.links
    assert "실물" in Net().fix(20)["what"]


# ── 값 파일 ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,want", [
    ("20 box/wd-a1\n", (20, "box/wd-a1")), ("100000 a\n", (100000, "a")), ("20\n", (20, "")), ("20 a b\n", (20, "")), ("20 $(x)\n", (20, "")),
    ("0 a\n", (0, "")), ("100001 a\n", (0, "")), ("020 a\n", (0, "")), ("-1 a\n", (0, "")), ("20.5 a\n", (0, "")), ("스물 a\n", (0, "")),
    ("٢٠ a\n", (0, "")), ("", (0, "")), ("20 " + "a" * 198, (0, ""))])
def test_value_file(tmp_path, text, want):
    path = tmp_path / "net-max"
    path.write_text(text)
    assert pcagent.net_max_read(str(path)) == want


def test_value_file_must_be_a_plain_file(tmp_path):
    real = tmp_path / "real"
    real.write_text("20 a\n")
    (tmp_path / "link").symlink_to(real)
    os.mkfifo(tmp_path / "fifo")                         # 막히면 여기서 멎는다
    for name in ("link", "fifo", "none", "."):
        assert pcagent.net_max_read(str(tmp_path / name)) == (0, "")


def test_put_keeps_anothers_value(tmp_path):
    root = str(tmp_path)
    put = pcagent.net_max_put
    assert put(root, 0, "a") == {"ok": True, "set": 0, "by": ""}
    assert put(root, 20, "a") == {"ok": True, "set": 20, "by": "a"}
    assert (tmp_path / "state" / "net-max").read_text() == "20 a\n"
    assert put(root, 0, "b") == {"ok": True, "set": 20, "by": "a"}
    assert put(root, 30, "b") == {"ok": True, "set": 30, "by": "b"}
    assert put(root, 0, "b") == {"ok": True, "set": 0, "by": ""}
    (tmp_path / "state" / "net-max").write_text("깨짐")
    assert put(root, 0, "a")["set"] == 0 and not (tmp_path / "state" / "net-max").exists()
    for bad in ((-1, "a"), (100001, "a"), (True, "a"), ("20", "a"), (20, ""), (20, "a b"), (20, "a\n"), (20, "a" * 121)):
        with pytest.raises(pcagent.Refusal):
            put(root, *bad)


def test_ssh_takes_only_the_value(monkeypatch, tmp_path, capsys):
    assert pcagent.parse_ssh("net-max 20 box/wd-a1") == ("net-max", ["20", "box/wd-a1"])
    for bad in ("net-max", "net-max 20", "net-max 100001 a", "net-max 020 a", "net-max x a", "net-max 20 'a b'", "net-max 20 a b",
                "net-max-install", "net-max-remove", "_net-max-loop 1000", "_net-max-clear"):
        with pytest.raises(pcagent.Refusal):
            pcagent.parse_ssh(bad)
    monkeypatch.setattr(pcagent, "ROOT", str(tmp_path))
    assert pcagent.main(["x"], {"SSH_ORIGINAL_COMMAND": "net-max 20 a"}) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "set": 20, "by": "a"}
    assert pcagent.main(["x", "_net-max-loop", "1;2"], {}) == 1


# ── 고리와 상태 ───────────────────────────────────────────────────────────

@pytest.fixture
def place(tmp_path, monkeypatch):
    """유닛이 쓰는 자리를 모두 임시 폴더로. 진짜 `/etc`·`/run`·`/usr/local` 에 닿지 않는다."""
    for name in ("BIN", "UNIT", "STATE"):
        monkeypatch.setattr(pcagent, "NET_MAX_" + name, str(tmp_path / "sys" / name.lower()))
    monkeypatch.setattr(pcagent, "ROOT", str(tmp_path / "home/.local/share/watchdog-pc"))
    return tmp_path


def _loop(net, place, acts, **kw):
    """고리를 `acts` 만큼 돌린다 — 회차 사이마다 하나씩 부른다. `clock` 은 5초씩 간다."""
    now, acts, said = [100.0], list(acts), []

    def sleep(sec):
        now[0] += sec
        said.append((len(net.calls), json.loads(open(pcagent.NET_MAX_STATE).read())))
        net.calls = []
        act = acts.pop(0)
        if act:
            act()
    alive = lambda: all(x in net.links and net.links[x].up for x in (IN, OUT))
    pcagent.net_max_loop(kw.get("home") or (lambda: str(place / "home")), run=net.run, devs=net.devs, alive=alive, clock=lambda: now[0], sleep=sleep, rounds=len(acts))
    return said


def test_loop_follows_value_devices_and_ifb(place, capsys):
    net = Net("eth0")
    put = lambda n: lambda: pcagent.net_max_put(pcagent.ROOT, n, "a")

    def plug():
        net.links["usb0"] = Link(kind=None, up=True, real=True)

    def lose():
        net.guard = False
        net.links[IN].up = False
    said = _loop(net, place, [put(20), plug, None, lose, put(0), None, None])
    assert [x["on"] for _n, x in said] == [0, 20, 20, 20, 20, 0, 0]
    assert [bool(n) for n, _x in said] == [False, True, True, False, True, True, False]      # 다음 5초에 바로 따라간다
    assert said[-1][1] == {"on": 0, "why": "", "what": "", "ver": 1, "at": 125.0} and net.clean()
    assert os.stat(pcagent.NET_MAX_STATE).st_mode & 0o777 == 0o644
    assert len(capsys.readouterr().out.splitlines()) == 3                                   # 달라질 때만 일지에 남긴다


def test_loop_refreshes_every_30s_and_survives_errors(place):
    net = Net("eth0")
    said = _loop(net, place, [None] * 8)
    assert [x["at"] for _n, x in said] == [100.0] * 6 + [130.0] * 2
    names = iter([KeyError("uid"), str(place / "home")])

    def home():
        got = next(names)
        if isinstance(got, Exception):
            raise got
        return got
    said = _loop(net, place, [None, None], home=home)
    assert said[0][1]["why"] == "error" and "KeyError" in said[0][1]["what"] and said[1][1]["why"] == ""


def test_row_reads_what_the_unit_said(place):
    row = lambda now=100.0: pcagent.net_max_row(pcagent.ROOT, now)
    pcagent.net_max_put(pcagent.ROOT, 20, "a")
    base = {"set": 20, "by": "a", "unit": True, "ver": 0, "on": 0, "why": "stopped", "what": ""}
    said = {"on": 20, "why": "other", "what": "eth0", "ver": 1, "at": 90.0}

    def write(got):
        pcagent._write_atomic(pcagent.NET_MAX_STATE, json.dumps(got).encode())
    write(said)
    assert row() == dict(base, unit=False, why="none")                                       # 유닛이 없으면 남은 글을 안 믿는다
    pcagent._write_atomic(pcagent.NET_MAX_UNIT, b"")
    assert row() == dict(base, on=20, why="other", what="eth0", ver=1)
    assert row(181.0) == base and row(80.0) == base                                          # 묵었거나 앞날이다
    for bad in (dict(said, on="20"), dict(said, on=True), dict(said, at="x"), dict(said, what=None), [], {}):
        write(bad)
        assert row() == base
    os.unlink(pcagent.NET_MAX_STATE)
    assert row() == base and pcagent.stat(root=pcagent.ROOT)["net_max"] == base


def test_sysfs_readers(tmp_path):
    top = tmp_path / "class" / "net"
    for name, flags in (("eth0", "0x1003"), ("br0", "0x1003"), (IN, "0x1083"), (OUT, "0x82")):
        (top / name).mkdir(parents=True)
        (top / name / "flags").write_text(flags + "\n")
    (top / "eth0" / "device").mkdir()
    assert pcagent._nm_devs(str(tmp_path)) == ["eth0"]
    assert pcagent._nm_alive(str(tmp_path)) is False
    (top / OUT / "flags").write_text("0x83\n")
    assert pcagent._nm_alive(str(tmp_path)) is True and pcagent._nm_alive(str(tmp_path / "none")) is False


# ── 깔기와 걷기 ───────────────────────────────────────────────────────────

def test_unit_text_carries_no_path_of_the_user():
    text = pcagent.net_max_unit_text(1000)
    for line in ("ExecStart=/usr/bin/python3 -I /usr/local/sbin/watchdog-netmax _net-max-loop 1000",
                 "ExecStopPost=/usr/bin/python3 -I /usr/local/sbin/watchdog-netmax _net-max-clear", "Restart=always",
                 "ExecStartPre=-+modprobe ifb numifbs=0", "CapabilityBoundingSet=CAP_NET_ADMIN CAP_DAC_READ_SEARCH", "NoNewPrivileges=yes",
                 "ProtectSystem=strict", "ProtectHome=read-only", "RuntimeDirectory=watchdog-netmax", "RuntimeDirectoryMode=0755",
                 "WantedBy=multi-user.target"):
        assert line in text.splitlines()
    assert "/home" not in text and text.endswith("\n")


class Host:
    """`systemctl`·`modprobe` 의 대역. 유닛을 띄우면 첫 상태를 남긴다."""

    def __init__(self, bad="", speaks=True):
        self.calls, self.bad, self.speaks = [], bad, speaks

    def run(self, argv, timeout=None):
        line = " ".join(argv)
        self.calls.append(line)
        if self.bad and self.bad in line:
            return 1, "", "가짜 까닭"
        if "restart" in line and self.speaks:
            pcagent._write_atomic(pcagent.NET_MAX_STATE, json.dumps({"on": 0, "why": "", "what": "", "ver": 1, "at": pcagent._boottime()}).encode())
        return 0, "[]" if "-j" in argv else "", ""


@pytest.fixture
def root_user(monkeypatch, place):
    monkeypatch.setattr(pcagent.os, "geteuid", lambda: 0)
    return place


def _install(host, env=None, which=lambda x: "/usr/sbin/" + x):
    return pcagent.net_max_install({"SUDO_UID": str(os.getuid())} if env is None else env, run=host.run, which=which, sleep=lambda s: None)


def test_install_twice_is_the_same(root_user):
    for _ in range(2):
        host = Host()
        assert _install(host) == {"ok": True, "uid": os.getuid(), "ver": 1, "on": 0, "why": "", "what": ""}
        assert host.calls[-3:] == ["systemctl daemon-reload", "systemctl enable unit", "systemctl restart unit"]
        assert open(pcagent.NET_MAX_BIN, "rb").read() == open(pcagent.__file__, "rb").read()
        assert os.stat(pcagent.NET_MAX_BIN).st_mode & 0o777 == 0o755 and os.stat(pcagent.NET_MAX_UNIT).st_mode & 0o777 == 0o644
        assert "_net-max-loop %d\n" % os.getuid() in open(pcagent.NET_MAX_UNIT).read()
    _install(Host(), env={})                             # sudo 로 온 것이 아니면 파일의 주인
    assert "_net-max-loop %d\n" % os.stat(pcagent.__file__).st_uid in open(pcagent.NET_MAX_UNIT).read()


def test_unit_belongs_to_the_owner_of_the_program(monkeypatch):
    mine = os.stat(pcagent.__file__).st_uid
    for env in ({}, {"SUDO_UID": "0"}, {"SUDO_UID": "4294967290"}):         # 다른 관리자 계정으로 쳐도 관제소가 들어오는 계정의 값 파일을 본다
        assert pcagent._net_max_owner(env) == mine
    monkeypatch.setattr(pcagent.os, "stat", lambda p: type("S", (), {"st_uid": 0}))
    assert pcagent._net_max_owner({"SUDO_UID": str(mine)}) == mine and pcagent._net_max_owner({}) == 0
    with pytest.raises(pcagent.Refusal):
        pcagent._net_max_owner({"SUDO_UID": "4294967290"})


@pytest.mark.parametrize("bad", ["modprobe ifb", "sch_cake", "version", "which"])
def test_install_puts_nothing_when_it_cannot_work(root_user, bad):
    host = Host(bad)
    with pytest.raises(pcagent.Refusal) as exc:
        _install(host, which=(lambda x: None if x == "tc" else x) if bad == "which" else (lambda x: x))
    assert ("tc" if bad == "which" else "가짜 까닭") in exc.value.reason
    assert not os.path.exists(pcagent.NET_MAX_BIN) and not os.path.exists(pcagent.NET_MAX_UNIT) and not any("systemctl" in x for x in host.calls)


def test_install_says_when_the_unit_is_silent(root_user):
    with pytest.raises(pcagent.Refusal) as exc:
        _install(Host(speaks=False))
    assert "journalctl" in exc.value.reason


def test_only_root_installs_and_removes(place, monkeypatch, capsys):
    monkeypatch.setattr(pcagent.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(pcagent, "default_runner", lambda *a, **k: pytest.fail("명령을 불렀다"))
    for verb in ("net-max-install", "net-max-remove"):
        assert pcagent.main(["x", verb], {}) == 1
        assert "sudo python3" in json.loads(capsys.readouterr().out)["reason"]


def test_remove_stops_then_clears_then_deletes(root_user):
    _install(Host())
    net = Net("eth0")
    net.fix(20)
    order = []

    def run(argv, timeout=None):
        if argv[0] == "systemctl":
            order.append(" ".join(argv))
            return 0, "", ""
        order.extend(["tc"] if MUTATE & set(argv[:4]) else [])
        return net.run(argv, timeout)
    net.fail = lambda i, x: "no" if " del " in x else None
    with pytest.raises(pcagent.Refusal):                 # 못 걷으면 다시 칠 파일을 남긴다
        pcagent.net_max_remove(run=run, devs=net.devs)
    assert os.path.exists(pcagent.NET_MAX_BIN) and net.links[IN].up
    net.fail, order[:] = None, []
    assert pcagent.net_max_remove(run=run, devs=net.devs) == {"ok": True, "removed": [pcagent.NET_MAX_UNIT, pcagent.NET_MAX_BIN]}
    assert order[0] == "systemctl disable --now unit" and order[-1] == "systemctl daemon-reload" and "tc" in order and net.clean()
    assert not os.path.exists(pcagent.NET_MAX_BIN) and not os.path.exists(pcagent.NET_MAX_UNIT)
    order.clear()
    assert pcagent.net_max_remove(run=run, devs=net.devs) == {"ok": True, "removed": []} and order == []


@pytest.mark.parametrize("before,want", [(0, 20), (20, 0)])
def test_clear_after_any_stop_leaves_the_first_shape(before, want):
    for at in range(40):
        net = Net("eth0", "wlan0")
        net.fix(before)
        net.fail = lambda i, x, at=at: "kill" if i == at else None
        try:
            net.fix(want)
            assert at > 5
            break
        except Killed:
            net.fail = None
        pcagent.net_max_clear(net.run, net.devs)
        assert net.clean() and net.hooks == {}, at
