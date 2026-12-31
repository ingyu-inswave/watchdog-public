"""현황 성능 탭(`perf_view.py`, 이슈 #20163) — 값 JSON 꼴·상태 셋·질의 묶기·프로세스 표·명령줄 가림·탭 줄·뼈대·라우트."""
import json
import re
import time

import pytest

import boxstat
import defaults
import helpers
import pcperf
import pcs
import perf_view as pv
import relayproto
import statusbar

GB = 1024 ** 3
AT = 1796796674.0
P = boxstat.Proc


def _view(**over):
    """`boxstat.Sampler.view()` 꼴 한 회차 — 표본 셋이 쌓인 기계."""
    v = {"at": AT, "cores": 4, "cpu": 50.0, "core_pct": [40.0, 60.0, 50.0, 50.0], "cpu_hist": [None, 40.0, 60.0, 50.0],
         "load": (2.5, 2.0, 1.5), "temp": {"now": 60.0, "high": 80.0},
         "mem": {"used": 30 * GB, "total": 64 * GB, "free": 34 * GB, "swap_used": 2 * GB, "swap_total": 8 * GB,
                 "cache": 30 * GB, "memfree": 4 * GB},
         "disk": [{"path": "/", "pct": 62, "used": 600 * GB, "size": 1000 * GB, "avail": 380 * GB}],
         "net": [{"dev": "eno1", "rx": 2048.0, "tx": 1024.0, "rx_hist": [None, 2048.0], "tx_hist": [None, 1024.0]}],
         "procs": {"state": "ready", "by_cpu": []},
         "t_hist": [AT - 15, AT - 10, AT - 5, AT], "temp_hist": [58.0, 59.0, 60.0, 60.0], "mem_hist": [None, 1, 2, 30 * GB],
         "psi": {"cpu": 0.2, "memory": 0.0, "io": 0.16}, "tasks": {"running": 5, "blocked": 0},
         "swaps": [{"name": "/dev/zram0", "kind": "zram", "size": 8 * GB, "used": 2 * GB, "prio": 100, "hist": [2 * GB],
                    "zram": {"orig": 2 * GB, "compr": GB, "mem_used": GB}}],
         "swap_io": {"in": 0.0, "out": 0.0, "hist": [[0.0, 0.0]]},
         "disk_io": [{"path": "/", "dev": "nvme0n1", "kind": "NVMe SSD", "temp": 49.85, "r": 100.0, "w": 50.0, "busy": 3.0,
                      "hist": [None, 150.0]}],
         "topo": {"kind": "hybrid", "p": [0, 1], "e": [2, 3], "p_cores": 1, "threads": 2}}
    v.update(over)
    return v


class Box:
    """가짜 수집기 — `view`·`proc_table`·`cmdline`·`procs_wanted` 만. `cmdline` 을 부른 (pid, 시작 틱) 을 적는다."""
    gap = boxstat.GAP_S

    def __init__(self, rows=(), view=None, at=AT):
        self.v = view or _view()
        self.rows = tuple(rows)
        self.at = at
        self.read = []
        self.asked = self.gpu_asked = 0

    def view(self):
        return self.v

    def proc_table(self):
        return {"at": self.at if self.rows else None, "count": len(self.rows), "rows": self.rows}

    def cmdline(self, pid, start):
        self.read.append((pid, start))
        return f"/bin/{pid} --x"

    def procs_wanted(self):
        self.asked += 1

    def gpu_wanted(self):
        self.gpu_asked += 1


ROWS = (P(10, 1, "java", 30.0, 3 * GB), P(11, 1, "tmux", 20.0, GB), P(12, 1, "java", 5.0, 5 * GB))


def _reply(box=None, query=None, *, bad=None, now=AT + 1):
    """등록한 PC 가 없는 관제소의 답 — 이 머신 한 줄이다."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(boxstat, "SAMPLER", box or Box(ROWS))
        return pv.reply(pv.seats([], now)[0], pv.seats([], now), query or {}, bad=bad, now=now)


# ── 값 JSON ─────────────────────────────────────────────────────────────────

def test_reply_shape_has_every_top_key():
    got = _reply(bad=1)
    assert set(got) == {"at", "state", "t", "limits", "checks_bad", "cpu", "psi", "wait", "mem", "swap", "disks", "net", "gpu", "procs",
                        "pc", "now", "lost", "pcs"}
    assert got["pc"] == got["pcs"][0]["name"] and got["now"] == AT + 1
    assert got["state"] == "ok" and got["checks_bad"] == 1 and got["t"] == [AT - 15, AT - 10, AT - 5, AT]
    assert got["limits"] == {"cpu": 90, "load": 1, "mem": 90, "disk": [85, 95], "psi": 10, "temp": [0, 10]}
    assert set(got["cpu"]) == {"now", "hist", "avg", "max", "cores", "ncpu", "topo", "load", "tasks", "temp"}
    assert got["cpu"]["avg"] == 50 and got["cpu"]["max"] == 60 and got["cpu"]["ncpu"] == 4
    assert got["cpu"]["temp"] == {"now": 60.0, "high": 80.0, "hist": [58.0, 59.0, 60.0, 60.0]}
    assert got["mem"] == {"total": 64 * GB, "used": 30 * GB, "cache": 30 * GB, "free": 4 * GB, "avail": 34 * GB,
                          "hist": [None, 1, 2, 30 * GB]}
    assert set(got["swap"]) == {"total", "used", "in", "out", "hist", "devs"} and got["swap"]["devs"][0]["kind"] == "zram"
    assert got["disks"] == [{"path": "/", "pct": 62, "size": 1000 * GB, "used": 600 * GB, "avail": 380 * GB, "dev": "nvme0n1",
                             "kind": "NVMe SSD", "temp": 49.85, "r": 100.0, "w": 50.0, "busy": 3.0, "hist": [None, 150.0]}]
    assert got["net"][0]["dev"] == "eno1"
    assert set(got["procs"]) == {"state", "count", "at", "view", "sort", "sum_cpu", "rest", "more", "rows"}
    json.dumps(got)                             # JSON 으로 나간다 — 튜플·namedtuple 이 남아도 dumps 는 되지만 꼴이 목록이어야 한다
    assert isinstance(got["cpu"]["load"], list)


def test_data_state_start_and_fail():
    one = Box(view=_view(cpu_hist=[None, None, 12.0]))
    assert _reply(one)["state"] == "start"
    assert _reply(Box(view=_view(at=None, cpu=None, mem=None, disk=None, load=None, temp=None)))["state"] == "start"
    assert _reply(now=AT + boxstat.GAP_S + 1)["state"] == "fail"
    assert _reply(now=AT + boxstat.GAP_S)["state"] == "ok"


def test_start_reply_survives_empty_values():
    """막 뜬 수집기 — 값이 None 인 칸이 있어도 꼴은 선다."""
    box = Box(view=_view(at=None, cpu=None, mem=None, disk=None, load=None, temp=None, cpu_hist=[], t_hist=[], psi=None,
                         tasks=None, swaps=[], disk_io=[], net=[], topo=None, procs={"state": "off", "by_cpu": []}))
    got = _reply(box)
    assert got["state"] == "start" and got["mem"] is None and got["disks"] == [] and got["cpu"]["avg"] is None
    assert got["cpu"]["temp"] is None and got["wait"] == "" and got["procs"]["rows"] == [] and got["procs"]["state"] == "off"


def test_query_is_clamped():
    assert pv.parse_query({"n": ["999"], "view": ["x"], "sort": ["rss"]}) == {"view": "name", "sort": "rss", "n": 14, "open": ""}
    assert pv.parse_query({"n": ["3"], "view": ["one"], "open": ["n:" + "a" * 400]})["open"] == "n:" + "a" * 298
    assert pv.parse_query({"n": ["0"]})["n"] == 14 and pv.parse_query({"n": ["40"]})["n"] == 40
    assert pv.parse_query({"view": ["issue"]})["view"] == "issue"
    assert pv.parse_query({"n": ["x"], "sort": ["zz"]}) == {"view": "name", "sort": "cpu", "n": 14, "open": ""}
    got = _reply(query={"n": ["999"], "view": ["x"], "sort": ["rss"]})["procs"]
    assert (got["view"], got["sort"]) == ("name", "rss")


# ── 프로세스 표 ─────────────────────────────────────────────────────────────

def _cmd(log):
    def read(pid, start):
        log.append(pid)
        return f"/usr/bin/{pid}"
    return read


def test_table_name_view_groups_and_picks_busiest():
    log = []
    got = pv.table({"at": AT, "count": 3, "rows": ROWS}, view="name", sort="cpu", n=14, open_key="", cmd=_cmd(log))
    first = got["rows"][0]
    assert first["key"] == "n:java" and first["n"] == 2 and first["pid"] is None and first["comm"] == "java"
    assert first["cpu"] == 35.0 and first["rss"] == 8 * GB and first["cmd"] == "/usr/bin/10"
    assert "members" not in first and [r["key"] for r in got["rows"]] == ["n:java", "n:tmux"]
    assert got["sum_cpu"] == 55.0 and got["more"] == 0 and got["count"] == 3 and got["at"] == AT


def test_table_one_view_sorts_by_rss():
    got = pv.table({"at": AT, "count": 3, "rows": ROWS}, view="one", sort="rss", n=14, open_key="", cmd=_cmd([]))
    assert [r["key"] for r in got["rows"]] == ["p:12", "p:10", "p:11"]
    assert got["rows"][0] == {"key": "p:12", "name": "java", "n": 1, "pid": 12, "cpu": 5.0, "rss": 5 * GB,
                              "cmd": "/usr/bin/12", "comm": "java"}


def test_table_ties_break_on_other_key_then_name():
    rows = (P(1, 1, "b", 10.0, GB), P(2, 1, "a", 10.0, GB), P(3, 1, "c", 10.0, 2 * GB))
    got = pv.table({"at": AT, "count": 3, "rows": rows}, view="one", sort="cpu", n=14, open_key="", cmd=_cmd([]))
    assert [r["name"] for r in got["rows"]] == ["c", "a", "b"]


def test_table_reads_cmd_only_for_shown_rows():
    rows = tuple(P(100 + i, 1, f"w{i}", 50.0 - i, GB) for i in range(5)) + tuple(P(200 + i, 1, "py", 1.0 + i, GB) for i in range(7))
    log = []
    got = pv.table({"at": AT, "count": len(rows), "rows": rows}, view="name", sort="cpu", n=3, open_key="n:py", cmd=_cmd(log))
    assert [r["key"] for r in got["rows"]] == ["n:w0", "n:w1", "n:w2"] and got["more"] == 3
    assert sorted(log) == [100, 101, 102]           # 펼친 묶음이 앞 n 줄 밖이면 그 줄이 없으니 읽지 않는다
    log2 = []
    got = pv.table({"at": AT, "count": len(rows), "rows": rows}, view="name", sort="cpu", n=14, open_key="n:py", cmd=_cmd(log2))
    py = next(r for r in got["rows"] if r["key"] == "n:py")
    assert [m["pid"] for m in py["members"]] == [206, 205, 204, 203, 202] and py["members_more"] == 2
    assert py["members"][0] == {"pid": 206, "cpu": 7.0, "rss": GB, "cmd": "/usr/bin/206"}
    assert all("members" not in r for r in got["rows"] if r["key"] != "n:py")
    assert sorted(log2) == sorted([100, 101, 102, 103, 104, 206, 206, 205, 204, 203, 202])


def test_table_gone_process_reads_as_empty_cmd():
    got = pv.table({"at": AT, "count": 1, "rows": ROWS[:1]}, view="one", sort="cpu", n=14, open_key="", cmd=lambda pid, start: None)
    assert got["rows"][0]["cmd"] == ""


def test_procs_not_ready_keeps_state_and_no_rows():
    box = Box(view=_view(procs={"state": "measuring", "by_cpu": []}))
    got = _reply(box)["procs"]
    assert got["state"] == "measuring" and got["rows"] == [] and box.read == []


def test_data_rows_carry_masked_cmd(tmp_path):
    """실제 `Sampler.cmdline` 을 가짜 `/proc` 로 — 값 JSON 의 명령줄이 서버에서 가린 값이다."""
    d = tmp_path / "77"
    d.mkdir()
    (d / "cmdline").write_bytes(b"/usr/bin/app\0--token=abc123\0--x\0")
    (d / "stat").write_text("77 (app) S 1 1 1 0 -1 4194304 10 0 0 0 9 1 500 500 20 0 4 0 5 123456 7"
                            " 18446744073709551615 1 1 0 0 0\n")
    real = boxstat.Sampler(proc=str(tmp_path), sys=str(tmp_path))

    class Masked(Box):
        def cmdline(self, pid, start):
            return real.cmdline(pid, start)
    got = _reply(Masked((P(77, 5, "app", 10.0, GB),)), {"view": ["one"]})
    assert got["procs"]["rows"][0]["cmd"] == "/usr/bin/app --token=‹가림› --x"
    assert "abc123" not in json.dumps(got, ensure_ascii=False)


def test_rest_only_when_two_tenths_core():
    # cpu.now 50% × 4코어 = 200, 표 합 55 → 남는 145
    assert _reply()["procs"]["rest"] == 145.0
    rows = (P(1, 1, "a", 180.1, GB),)
    assert _reply(Box(rows))["procs"]["rest"] is None                         # 19.9
    assert _reply(Box((P(1, 1, "a", 180.0, GB),)))["procs"]["rest"] == 20.0
    assert _reply(Box(ROWS), {"view": ["one"]})["procs"]["rest"] is None       # 프로세스별에는 없다


# ── 이슈별 보기(이슈 #20268) ────────────────────────────────────────────────

class FakeAttr:
    """`issueload.Attr` 대역 — pid → `((종류, 값), 본체인가)`."""

    def __init__(self, table):
        self.table = table

    def key(self, pid, start):
        return self.table[pid], False


IROWS = (P(1, 1, "java", 150.0, GB), P(2, 1, "node", 30.0, 2 * GB), P(3, 1, "gradle", 80.0, 3 * GB), P(4, 1, "sh", 10.0, 50),
         P(5, 1, "x", 5.0, 5), P(6, 1, "y", 40.0, 9), P(7, 1, "z", 20.0, 1), P(8, 1, "w", 60.0, 1), P(9, 1, "node", 1.0, 1))
ITABLE = {1: ("issue", 7), 2: ("issue", 7), 3: ("gate", 7), 4: ("free", None), 5: ("other", None), 6: ("gate", None),
          7: ("shared", "gradle"), 8: ("issue", 9), 9: ("issue", 9)}


def _issue_table(open_key="", n=14, sort="cpu", title_read=None, cmd=None):
    got = []
    tr = title_read or (lambda ids: got.append(list(ids)) or {7: "느린 이슈", 9: ""})
    out = pv.table({"at": AT, "count": len(IROWS), "rows": IROWS}, view="issue", sort=sort, n=n, open_key=open_key,
                   cmd=cmd or _cmd([]), attr=FakeAttr(ITABLE), title_read=tr)
    return out, got


@pytest.fixture(autouse=True)
def _no_title_cache():
    pv._TITLES.clear()
    yield
    pv._TITLES.clear()


def test_issue_view_groups_and_labels_every_kind():
    got, _ = _issue_table()
    by = {r["key"]: r for r in got["rows"]}
    assert set(by) == {"i:7", "i:9", "g:7", "g:", "f:", "s:gradle", "o:"}
    assert [r["key"] for r in got["rows"]][0] == "i:7"                      # cpu 180
    assert by["i:7"]["name"] == "#7 느린 이슈" and by["i:7"]["kind"] == "issue" and by["i:7"]["iid"] == 7
    assert by["i:9"]["name"] == "#9"                                        # 제목이 비면 번호만
    assert by["g:7"]["name"] == "머지 게이트 #7" and by["g:7"]["kind"] == "gate" and by["g:7"]["iid"] == 7
    assert by["g:"]["name"] == "머지 게이트" and by["g:"]["iid"] is None
    assert by["f:"]["name"] == "이슈 없는 세션" and by["f:"]["iid"] is None
    assert by["s:gradle"]["name"] == "공유 — gradle 데몬" and by["o:"]["name"] == "그 밖" and by["o:"]["kind"] == "other"
    r = by["i:7"]
    assert (r["n"], r["cpu"], r["rss"], r["pid"]) == (2, 180.0, 3 * GB, None)
    assert r["cmd"] == "/usr/bin/1" and r["comm"] == "java"                 # 대표 = 그 이슈에서 가장 바쁜 프로세스
    assert "members" not in r and got["view"] == "issue" and got["sum_cpu"] == sum(p.cpu for p in IROWS)


def test_issue_view_labels_the_kotlin_daemon_as_shared():
    rows = (P(1, 1, "java", 50.0, GB),)
    out = pv.table({"at": AT, "count": 1, "rows": rows}, view="issue", sort="cpu", n=14, open_key="", cmd=_cmd([]),
                   attr=FakeAttr({1: ("shared", "kotlin")}), title_read=lambda ids: {})
    assert [(r["key"], r["name"]) for r in out["rows"]] == [("s:kotlin", "공유 — kotlin 데몬")]


def test_issue_view_open_key_members():
    got, _ = _issue_table(open_key="i:7")
    r = next(x for x in got["rows"] if x["key"] == "i:7")
    assert [m["pid"] for m in r["members"]] == [1, 2] and r["members_more"] == 0
    assert all("members" not in x for x in got["rows"] if x["key"] != "i:7")


def test_issue_view_reads_titles_only_for_shown_issue_rows():
    got, asked = _issue_table(n=2)
    assert [r["key"] for r in got["rows"]] == ["i:7", "g:7"] and got["more"] == 5
    assert asked == [[7]]                                                  # 게이트·밖 줄은 제목을 묻지 않는다


def test_issue_titles_cache_and_db_failure(monkeypatch):
    seen = []
    def read(ids):
        seen.append(list(ids))
        return {n: f"t{n}" for n in ids}
    now = [100.0]
    clock = lambda: now[0]                                                 # noqa: E731
    assert pv.issue_titles([3, 4], read=read, clock=clock) == {3: "t3", 4: "t4"}
    assert pv.issue_titles([3, 5], read=read, clock=clock) == {3: "t3", 5: "t5"} and seen[-1] == [5]
    now[0] += pv.TITLE_TTL_S + 1
    pv.issue_titles([3], read=read, clock=clock)
    assert seen[-1] == [3]
    assert pv.issue_titles([], read=read, clock=clock) == {}
    # 못 읽으면 번호만 — 줄이 죽지 않는다. 읽지 못한 값은 캐시하지 않는다
    pv._TITLES.clear()
    got, _ = _issue_table(title_read=lambda ids: {})
    assert {r["key"]: r["name"] for r in got["rows"]}["i:7"] == "#7"


def test_db_titles_survive_tracker_failure(monkeypatch):
    import sqlite3
    import tracker
    def boom():
        raise sqlite3.OperationalError("locked")
    monkeypatch.setattr(tracker, "connect", boom)
    assert pv._db_titles([7]) == {}


def test_issue_view_reply_has_no_rest_line(monkeypatch):
    import issueload
    monkeypatch.setattr(issueload, "ATTR", FakeAttr(ITABLE))
    monkeypatch.setattr(pv, "_db_titles", lambda ids: {7: "T"})
    got = _reply(Box(IROWS), {"view": ["issue"]})["procs"]
    assert got["view"] == "issue" and got["rest"] is None and got["rows"][0]["name"] == "#7 T"
    assert _reply(Box(ROWS), {"view": ["name"]})["procs"]["rest"] == 145.0       # 이름별은 그대로


# ── 기다림·탭 줄·뼈대 ───────────────────────────────────────────────────────

def test_wait_level_uses_limits():
    assert pv.wait_level({"cpu": 9.6}) == ""
    assert pv.wait_level({"cpu": 0.1, "memory": None, "io": 10.0}) == "warn"
    assert pv.wait_level(None) == "" and pv.wait_level({"cpu": None, "memory": None, "io": None}) == ""
    assert _reply(Box(view=_view(psi={"cpu": 13.4, "memory": 0.0, "io": 0.6})))["wait"] == "warn"


def test_tabs_marks_and_links():
    h = pv.tabs("perf", bad=1, warn="warn", sub="5초마다")
    # `<nav>` 가 아니다 — 셸의 `body > nav` 는 폰 하단 탭 하나다(shell.css `nav{position:fixed}`, sheet.js 의 `body > nav` 질의)
    assert h.startswith('<div class="itabs" role="navigation" aria-label="현황 보기">') and "<nav" not in h
    links = re.findall(r'<a [^>]*href="([^"]*)"[^>]*>', h)
    assert links == ["/infra", "/infra/pc", "/infra/check"]                       # 성능 · PC · 점검 차례(사용자 답 20163.4, 설계서 #20228 2.5)
    perf, pc, check = re.findall(r"<a .*?</a>", h)
    assert 'aria-current="page"' in perf and 'aria-current' not in check and 'aria-current' not in pc
    assert '<i class="mk wr" aria-hidden="true"></i>' in perf
    assert '<i class="mk dg" aria-hidden="true"></i><span class="tc">1</span>' in check
    assert 'class="mk' not in pc and 'aria-label="PC"' in pc
    assert '<span class="tsub">5초마다</span>' in h
    calm = pv.tabs("check", bad=0, warn="", sub="30초")
    perf, pc, check = re.findall(r"<a .*?</a>", calm)
    assert 'class="mk' not in calm and 'aria-current="page"' in check and "aria-current" not in perf
    assert 'class="mk' not in pv.tabs("perf", bad=None, warn="", sub="")
    # PC 탭 표지 — 늘 켜 둔 PC 가 닿지 않으면 위험 표지와 수(`pc_view.trouble`), 풍선 글은 상태 낱말 「닿지 않음」(K5)
    perf, pc, check = re.findall(r"<a .*?</a>", pv.tabs("pc", bad=None, warn="", sub="", pc_bad={"down": 2, "fix": 0}))
    assert 'aria-current="page"' in pc and '<i class="mk dg" aria-hidden="true"></i><span class="tc">2</span>' in pc
    assert 'aria-label="PC — 닿지 않음 2대"' in pc and 'class="mk' not in perf + check


def test_pc_badge_names_both_kinds():
    _perf, pc, _check = re.findall(r"<a .*?</a>", pv.tabs("pc", bad=None, warn="", sub="", pc_bad={"down": 1, "fix": 2}))
    assert '<span class="tc">3</span>' in pc and 'aria-label="PC — 닿지 않음 1대 · 손볼 것 2대"' in pc
    _perf, pc, _check = re.findall(r"<a .*?</a>", pv.tabs("pc", bad=None, warn="", sub="", pc_bad={"down": 0, "fix": 1}))
    assert 'aria-label="PC — 손볼 것 1대"' in pc and "닿지 않음" not in pc
    assert 'class="mk' not in pv.tabs("pc", bad=None, warn="", sub="", pc_bad={"down": 0, "fix": 0})


def test_page_carries_pc_badge():
    """P6 — 성능 탭도 PC 탭 표지를 단다(점검 탭은 `console._infra_page` 가 같은 값을 싣는다)."""
    def pc_tab(h):
        return re.search(r'<a class="tab" href="/infra/pc"[^>]*>.*?</a>', h).group(0)
    tab = pc_tab(pv.render_page(bad=None, warn="", pc_bad={"down": 2, "fix": 0}))
    assert '<span class="tc">2</span>' in tab and "닿지 않음 2대" in tab
    assert 'class="mk' not in pc_tab(pv.render_page(bad=None, warn=""))
    import console
    tab = pc_tab(console._infra_page([], [], pc_bad={"down": 1, "fix": 0}))
    assert '<span class="tc">1</span>' in tab and "닿지 않음 1대" in tab
    assert 'class="mk' not in pc_tab(console._infra_page([], []))


def test_tabs_escape_sub():
    assert "<b>" not in pv.tabs("perf", bad=None, warn="", sub="<b>")


def test_page_has_no_refresh_and_no_send_key():
    h = pv.render_page(bad=2, warn="")
    assert "wd-refresh" not in h and 'data-src="/infra/perf/data"' in h and 'data-tick="5000"' in h and "data-perf" in h
    assert "<h1>현황</h1>" in h and '<span class="tc">2</span>' in h
    assert re.search(r'<button[^>]*class="topsend[^"]*"[^>]*data-nokey', h)
    # `m` 은 이 탭의 메모리 순 키라 마킹 토글에서 뗀다(ui.page `markkey=False`) — 다른 화면의 토글은 그대로다
    assert re.search(r'<button[^>]*class="topmark[^"]*"[^>]*data-nokey', h)
    import ui
    assert not re.search(r'<button[^>]*class="topmark[^"]*"[^>]*data-nokey', ui.page("t", "<p>b</p>"))


def test_limits_psi_is_a_screen_threshold():
    assert statusbar.judge("psi", 10) == "warn" and statusbar.judge("psi", 9) == ""


# ── 라우트 ──────────────────────────────────────────────────────────────────

@pytest.fixture
def box(monkeypatch):
    b = Box(ROWS)
    monkeypatch.setattr(boxstat, "SAMPLER", b)
    return b


def test_route_perf_tab_is_infra(box, monkeypatch):
    import console
    monkeypatch.setattr(console, "_load_snapshot", lambda: {"ts": AT, "checks": [{"name": "a", "ok": False}, {"name": "b", "ok": True}]})
    with helpers.LiveConsole() as c:
        code, body = c.get(pv.PATH)
        assert code == 200 and "<h1>현황</h1>" in body and "data-perf" in body and '<span class="tc">1</span>' in body
        assert '<a class="chip on" href="/infra" aria-current="page">현황</a>' in body          # 메뉴 「현황」이 켜진다
        code, loc, _b = c.get_raw(pv.OLD_PATH + "?view=one")
        assert code == 302 and loc == "/infra?view=one"
        code, loc, _b = c.get_raw(pv.OLD_PATH)
        assert code == 302 and loc == "/infra"


def test_route_check_tab_is_the_dashboard(box, monkeypatch):
    import console
    monkeypatch.setattr(console, "fetch_relay_status", lambda: [])
    with helpers.LiveConsole() as c:
        code, body = c.get(pv.CHECK_PATH)
    assert code == 200 and 'data-infra-fold="screens"' in body and "data-perf" not in body and 'name="wd-refresh"' in body


def test_route_data_answers_json(box, tmp_path, monkeypatch):
    import urllib.request

    import console
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    monkeypatch.setattr(console, "_load_snapshot", lambda: None)
    with helpers.LiveConsole() as c:
        with urllib.request.urlopen(c.base + pv.DATA_PATH + "?view=one", timeout=10) as r:
            assert r.status == 200 and r.headers["Cache-Control"] == "no-store"
            assert r.headers["Content-Type"] == "application/json; charset=utf-8"
            got = json.load(r)
        c.get("/fresh")
        helpers.log_lines(str(log), 1)
    assert got["procs"]["view"] == "one" and got["checks_bad"] is None and box.asked == 1
    assert "/infra/perf/data" not in log.read_text()                       # 5초마다라 감사 줄을 남기지 않는다


@pytest.mark.parametrize("who", [{relayproto.H_TICKET: "0123456789abcdef" * 2},
                                 {relayproto.H_TICKET: "0123456789abcdef" * 2, relayproto.H_GUEST: "1"},
                                 {relayproto.H_GUEST: "1"}], ids=["표", "손님의 표", "표 없는 손님"])
def test_route_data_is_closed_to_tickets_and_guests(relay_srv, box, who):
    code, headers, body = helpers.relay_request(relay_srv, "GET", pv.DATA_PATH, who)
    assert code == 404 and body == b"" and "application/json" not in headers.get("content-type", "")
    assert box.asked == 0


# ── 등록 PC 견주기(이슈 #20559) ────────────────────────────────────────────────────

HERE = {"name": "here", "ssh": "local", "slots": 4, "reasons": [], "reach": True, "on_mode": "always", "kind": "ok", "at": AT, "last_ok_at": AT, "runs": [],
        "sample": {"version": 5, "nproc": 99, "load": [9.0, 9.0, 9.0], "mem_total": 1, "mem_avail": 1, "psi_cpu10": 99.0,
                   "psi_mem10": 0.0, "home_size": 1000 * GB, "home_free": 380 * GB}}
SAMPLE = {"version": 5, "nproc": 8, "load": [0.5, 0.4, 0.3], "mem_total": 16 * GB, "mem_avail": 12 * GB, "psi_cpu10": 1.0,
          "psi_mem10": 2.0, "home_size": 500 * GB, "home_free": 100 * GB}


def _far(name="lg", **over):
    return {"name": name, "ssh": f"user@{name}.example", "slots": 1, "reasons": [], "reach": over.get("kind", "ok") == "ok", "on_mode": "always", "kind": "ok", "at": AT, "last_ok_at": AT - 3,
            "runs": [], "sample": dict(SAMPLE), **over}


class FarBox(Box):
    """다른 PC 의 수집기 대역 — `gap` 과 실행 id 를 더 안다."""
    gap = pcperf.GAP_S

    def run_of(self, pid, start):
        return "r261219-010203-abcdef" if pid == 11 else ""


class Pcs:
    """`pcs.SAMPLER` 대역 — 무엇을 지켜보라고 했나 적는다."""

    def __init__(self, **boxes):
        self.boxes, self.watched = boxes, []

    def remote(self, name):
        return self.boxes.get(name)

    def watch(self, name, procs):
        self.watched.append((name, procs))

    def dry(self, name):
        return name in getattr(self, "dried", ())


@pytest.fixture
def pool(box, monkeypatch):
    """`pool(보드, **수집기)` → 대역 `pcs.SAMPLER`."""
    def make(board, procs="same", **boxes):
        s = Pcs(**boxes)
        monkeypatch.setattr(pcs, "SAMPLER", s)
        monkeypatch.setattr(pcs, "current_board", lambda now=None: [dict(p) for p in board])
        monkeypatch.setattr(pcs, "_setting", lambda key: {"pc.procs": procs}[key])
        return s
    return make


def _ask(pc="", now=AT + 1, **q):
    return pv.answer({**({"pc": [pc]} if pc else {}), **{k: [v] for k, v in q.items()}}, bad=0, now=now)


def _by(got):
    return {r["name"]: r for r in got["pcs"]}


def test_rows_follow_the_registry_and_this_machine_reads_boxstat(box, pool):
    """이 머신 줄은 30초 PC 표본(부하 9, 기다림 99)이 아니라 아래 판과 같은 수집기 값이다."""
    pool([_far("x1"), HERE, _far("lg")], x1=FarBox(view=_view(cpu=12.0)), lg=FarBox(view=_view(cpu=88.0)))
    got = _ask()
    assert [r["name"] for r in got["pcs"]] == ["x1", "here", "lg"] and got["pc"] == "here"
    r = _by(got)["here"]
    assert set(r) == {"name", "local", "state", "alert", "lost", "off", "dry", "ncpu", "cpu", "hist", "mem", "mem_hist", "load", "psi", "runs", "last", "home"}
    assert (r["local"], r["state"], r["cpu"], r["ncpu"], r["last"]) == (True, "ok", got["cpu"]["now"], 4, AT)
    assert r["load"] == got["cpu"]["load"] == [2.5, 2.0, 1.5] and r["psi"] == got["psi"] and r["hist"] == got["cpu"]["hist"]
    assert r["mem"] == {"used": got["mem"]["used"], "total": got["mem"]["total"]} and r["home"] == [1000 * GB, 380 * GB]
    x = _by(got)["x1"]
    assert (x["local"], x["state"], x["cpu"], x["mem_hist"]) == (False, "ok", 12.0, [None, 1, 2, 30 * GB])
    json.dumps(got, allow_nan=False)


def test_unregistered_machine_comes_first_under_its_host_name(box, pool, monkeypatch):
    import os
    host = os.uname().nodename
    pool([])
    got = _ask()
    assert [(r["name"], r["local"], r["state"], r["home"]) for r in got["pcs"]] == [(host, True, "ok", None)] and got["pc"] == host
    pool([_far("lg")], lg=FarBox())
    assert [r["name"] for r in _ask()["pcs"]] == [host, "lg"]
    pool([_far(host)], **{host: FarBox()})                      # 그 이름을 다른 PC 가 쓴다 — 두 줄이 한 이름이 되면 못 고른다
    got = _ask()
    assert len(_by(got)) == 2 and got["pc"] != host and _ask(host)["pc"] == host


def test_a_pc_taken_out_of_use_is_not_an_alarm(box, pool):
    """빼 둔 PC 가 꺼져도 PC 탭은 위험색을 안 쓴다 — 성능 탭도 같은 판정(`pcs.alerting`)을 읽는다."""
    off = [{"code": "off", "text": "빼 둠"}, {"code": "down", "text": "닿지 않음"}]
    pool([HERE, _far("out", kind="conn", sample=None, reasons=off), _far("dead", kind="conn", sample=None, reasons=off[1:])],
         out=FarBox(), dead=FarBox())
    got = _by(_ask())
    assert (got["out"]["state"], got["out"]["alert"], got["out"]["off"]) == ("down", False, True)
    assert (got["dead"]["state"], got["dead"]["alert"], got["dead"]["off"]) == ("down", True, False)


def test_row_states(box, pool):
    old = dict(SAMPLE, version=4)
    pool([HERE, _far("ok"), _far("one"), _far("new", kind=None, sample=None, at=None, last_ok_at=None), _far("old", sample=old),
          _far("down", kind="conn", sample=None), _far("auth", kind="auth", sample=None, on_mode="sometimes"), _far("stale")],
         ok=FarBox(), one=FarBox(view=_view(cpu=None, cpu_hist=[None])), old=FarBox(), down=FarBox(), auth=pcperf.RemoteSampler(),
         new=pcperf.RemoteSampler(), stale=FarBox(view=_view(at=AT - 200)))
    got = _by(_ask())
    assert {n: r["state"] for n, r in got.items()} == {"here": "ok", "ok": "ok", "one": "wait", "new": "wait", "old": "old",
                                                       "down": "down", "auth": "down", "stale": "wait"}
    assert got["down"]["alert"] and not got["auth"]["alert"]
    d = got["down"]                                             # 끊기기 전 그래프와 마지막 닿음만 — 묵은 값을 지금 값으로 안 낸다
    assert d["cpu"] is d["mem"] is d["load"] is d["psi"] is d["home"] is None and d["hist"] == [None, 40.0, 60.0, 50.0]
    assert d["last"] == AT                                      # 빠른 회차가 온 회차보다 나중에 닿았다
    o = got["old"]                                              # 판 4 는 표본으로 낸다
    assert o["cpu"] is None and o["hist"] == [] and o["ncpu"] == 8 and o["load"] == [0.5, 0.4, 0.3]
    assert o["mem"] == {"used": 4 * GB, "total": 16 * GB} and o["psi"] == {"cpu": 1.0, "memory": 2.0, "io": None}
    assert got["one"]["mem"]["total"] == 64 * GB                # 첫 표본에서 메모리·부하는 먼저 선다
    assert got["stale"]["cpu"] is None and got["stale"]["mem"]["total"] == 16 * GB
    assert got["new"]["mem"] is None and got["new"]["ncpu"] is None and got["new"]["last"] is None


def test_every_state_can_be_picked(box, pool):
    pool([HERE, _far("new", kind=None, sample=None, at=None, last_ok_at=None), _far("old", sample=dict(SAMPLE, version=4)),
          _far("down", kind="conn", sample=None)], old=pcperf.RemoteSampler(), down=FarBox())
    for name in ("new", "old", "down"):
        got = _ask(name)
        assert got["pc"] == name and got["state"] != "fail"
        json.dumps(got, allow_nan=False)
    # 오래 꺼진 PC 를 골라도 「수집기가 답이 없다」 띠가 안 선다 — 멎은 것은 수집기가 아니다
    assert _ask("down", now=AT + 9000)["state"] == "ok"
    # 온 회차가 멎었다 — 닿던 PC 의 값이 통째로 묵는다
    assert _ask("old", now=AT + 9000)["state"] == "fail"


def test_picking_a_remote_pc_shows_its_panels_and_leaves_this_machine_alone(box, pool):
    far = FarBox((P(10, 1, "node", 70.0, GB),), _view(cpu=77.0))
    s = pool([HERE, _far("lg")], lg=far)
    got = _ask("lg", view="one")
    assert got["pc"] == "lg" and got["cpu"]["now"] == 77.0 and got["procs"]["rows"][0]["name"] == "node"
    assert s.watched == [("lg", True)] and box.asked == 0 and far.asked == 0 and box.read == []
    assert far.read == [(10, 1)]                                # 이 머신의 pid 10 을 읽지 않는다
    got = _ask()
    assert s.watched[-1] == (None, False) and box.asked == 1 and got["procs"]["rows"][0]["name"] == "java"


def test_remote_gap_is_ninety_seconds(box, pool):
    pool([HERE, _far("lg")], lg=FarBox())
    assert _ask("lg", now=AT + 60)["state"] == "ok" and _ask(now=AT + 60)["state"] == "fail"


def test_unknown_pc_falls_back_to_this_machine(box, pool):
    s = pool([HERE, _far("lg")], lg=FarBox())
    assert _ask("gone")["pc"] == "here" and s.watched == [(None, False)] and box.asked == 1


def test_setting_off_hides_processes_without_asking(box, pool):
    far = FarBox(ROWS)                                          # 설정을 막 바꿨다 — 앞 표가 남아 있어도 안 낸다
    s = pool([HERE, _far("lg")], procs="off", lg=far)
    got = _ask("lg")
    assert s.watched == [("lg", False)] and far.read == []
    assert got["procs"]["state"] == "hidden" and got["procs"]["rows"] == [] and got["procs"]["count"] == 0
    assert _ask()["procs"]["state"] == "ready"                  # 이 머신의 표는 그대로다


GPU = {"cards": [{"id": "0000:01:00.0", "name": "NVIDIA RTX", "util": 40.0, "why": "", "hist": [40.0]}],
       "apps": [{"pid": 7, "gpu": "0000:01:00.0", "mem": GB, "name": "python3"}], "apps_more": 2, "apps_why": "느리다"}


def test_gpu_follows_the_picked_pc(box, pool):
    """GPU 가 없는 이 머신은 None 이고, 고른 PC 만 묻는다."""
    pool([HERE, _far("lg")], lg=FarBox(ROWS, _view(gpu=GPU)))
    assert _ask("lg")["gpu"] == GPU and box.gpu_asked == 0
    assert _ask()["gpu"] is None and box.gpu_asked == 1


def test_setting_off_hides_the_gpu_processes_too(box, pool):
    pool([HERE, _far("lg")], procs="off", lg=FarBox(ROWS, _view(gpu=GPU)))
    got = _ask("lg")["gpu"]
    assert got["cards"] == GPU["cards"] and got["apps"] is None and got["apps_more"] == 0


def test_an_unreached_pc_has_no_gpu_value(box, pool):
    pool([HERE, _far("lg", kind="conn")], lg=FarBox(ROWS, _view(gpu=GPU)))
    assert _ask("lg")["gpu"] is None


def test_remote_table_waits_as_measuring(box, pool):
    pool([HERE, _far("lg")], lg=FarBox(view=_view(procs={"state": "off", "by_cpu": []})))
    assert _ask("lg")["procs"]["state"] == "measuring"


def test_remote_issue_view_groups_by_the_run_that_was_sent(box, pool, monkeypatch):
    monkeypatch.setattr(pv, "_db_titles", lambda ids: {})

    class Never:
        def key(self, pid, start):
            raise AssertionError("이 머신의 프로세스를 들여다봤다")
    monkeypatch.setattr(pv.issueload, "ATTR", Never())
    run = {"run_id": "r261219-010203-abcdef", "issue_id": 20559, "repo": "edge", "kind": "gate", "label": "머지",
           "started": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(AT - 600))}
    pool([HERE, _far("lg", runs=[run])], lg=FarBox(ROWS))
    got = _ask("lg", view="issue")
    assert {r["key"] for r in got["procs"]["rows"]} == {"i:20559", "o:"}
    assert _by(got)["lg"]["runs"] == [{"repo": "edge", "kind": "gate", "issue_id": 20559, "label": "머지", "mins": 10}]


def test_wait_counts_every_pc(box, pool):
    hot = {"cpu": 30.0, "memory": 0.0, "io": 0.0}
    pool([HERE, _far("lg")], lg=FarBox(view=_view(psi=hot)))
    assert _ask()["wait"] == "warn" and pv.warn([HERE, _far("lg")], AT) == "warn"
    pool([HERE, _far("lg", kind="conn", sample=None)], lg=FarBox(view=_view(psi=hot)))
    assert _ask()["wait"] == "" and pv.warn(None, AT) == ""     # 안 닿는 PC 의 묵은 기다림은 안 센다


def test_unreadable_registry_still_shows_this_machine(box, pool, monkeypatch):
    pool([HERE])

    def boom(now=None):
        raise RuntimeError("db")
    monkeypatch.setattr(pcs, "current_board", boom)
    got = _ask("lg")
    assert len(got["pcs"]) == 1 and got["pcs"][0]["local"] and got["state"] == "ok"
    assert got["lost"] is True                  # 한 줄뿐인 답을 「걷힌 이름」으로 읽지 않게


def test_a_pc_that_never_gives_values_says_so(box, pool):
    s = pool([HERE, _far("lg"), _far("x1")], lg=FarBox(view=_view(cpu=None, cpu_hist=[None])), x1=FarBox())
    s.dried = ("lg", "x1")
    got = _by(_ask())
    assert (got["lg"]["state"], got["lg"]["dry"], got["x1"]["dry"]) == ("wait", True, False) and _ask()["lost"] is False


def test_unreadable_setting_hides(box, pool, monkeypatch):
    """볼지 모르면 안 본다 — 사람이 끈 것을 DB 가 막혔다고 켜지 않는다."""
    s = pool([HERE, _far("lg")], lg=FarBox(ROWS))

    def boom(key):
        raise RuntimeError("db")
    monkeypatch.setattr(pcs, "_setting", boom)
    assert _ask("lg")["procs"]["state"] == "hidden" and s.watched == [("lg", False)]


def test_setting_spec():
    sp = defaults.spec("pc.procs")
    assert (sp.group, sp.default, [v for v, _l in sp.options]) == ("pcperf", "same", ["same", "off"])
    gids = [g for g, _t in defaults.GROUPS]
    assert gids[gids.index("pcpick") + 1] == "pcperf"


def test_phone_acts_one_per_pc_only_when_there_are_two():
    import ui
    assert pv.acts([HERE]) == () and pv.acts(None) == ()
    got = pv.acts([_far("lg"), HERE])
    assert [(n, t) for _k, n, _i, t in got] == [("lg 성능", "pc-lg"), ("here 성능", "pc-here")]
    assert len(pv.acts([_far("lg")])) == 2                      # 등록 안 한 이 머신도 한 줄이다
    many = [HERE] + [_far(f"build-server-{i:02d}") for i in range(12)]
    got = pv.acts(many)
    assert len(got) == ui.ACTS_MAX and len({n for _k, n, _i, _t in got}) == len(got)     # 긴 이름도 서로 갈린다
    h = pv.render_page(bad=None, warn="", acts=got)
    assert 'data-fab-pact="pc-here"' in h and "data-fab-pact" not in pv.render_page(bad=None, warn="")


def test_route_passes_the_picked_pc(box, pool, monkeypatch):
    import urllib.request

    import console
    s = pool([HERE, _far("lg")], lg=FarBox(view=_view(cpu=77.0, at=time.time())))
    monkeypatch.setattr(console, "_load_snapshot", lambda: None)
    with helpers.LiveConsole() as c:
        with urllib.request.urlopen(c.base + pv.DATA_PATH + "?pc=lg", timeout=10) as r:
            got = json.load(r)
        _code, page = c.get(pv.PATH + "?pc=lg")
    assert got["pc"] == "lg" and got["cpu"]["now"] == 77.0 and s.watched == [("lg", True)]
    assert 'data-fab-pact="pc-lg"' in page
