"""상태 줄 머지 칸 수집기(이슈 #1862) — 고정 시각과 가짜 부하 읽기로 캐시 사전을 잰다.

그물의 축: ① 도는 요청의 재료는 `merge_progress.band()` 와 같은 값(시작·보통·단계) ② 게이트 몫 CPU 는 같은 실행의
두 수집 사이에서만 ③ remote-run `ls` 에서 머지 요청 번호로 실행을 고른다(번호 앞부분이 같은 요청과 헷갈리지 않는다)
④ 원격 명령에 박는 값은 꼴을 닫는다 ⑤ 수집기는 DB 를 읽기 전용으로 열고, 잠겨 있으면 손대지 않고 끝난다.
"""
import datetime as dt
import fcntl
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import statusline_merge as ms  # noqa: E402
import tracker  # noqa: E402
from test_merge_progress import T0, _history, _running  # noqa: E402


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _epoch(d):
    return d.timestamp()


def _fake_probe(usec, host="lg", run="r261116-212951-4cad0b"):
    return lambda row, b: {"host": host, "run": run, "load1": 6.0, "ncpu": 24, "usec": usec}


def test_collect_running_mirrors_band_and_load(conn):
    _history(conn, 5)                                   # 보통 152초
    rid, _ = _running(conn, 1789, T0, done=[("pytest", 85)], cur="plugin-edgesquare")
    now = _epoch(T0 + dt.timedelta(seconds=100))
    d = ms.collect(conn, now, None, _fake_probe(10_000_000))
    assert d["at"] == now and len(d["running"]) == 1
    it = d["running"][0]
    assert (it["rid"], it["issue"], it["repo"], it["where"]) == (rid, 1789, "claude", "local")
    assert it["start_epoch"] == _epoch(T0) and it["normal_sec"] == 152.0 and it["seed"] is False
    assert it["stage"] == "plugin-edgesquare"
    assert (it["host"], it["load_pct"]) == ("lg", 25), "loadavg 6 ÷ 24코어"
    assert it["gate_pct"] is None, "첫 수집은 비교할 값이 없다"

    later = ms.collect(conn, now + 10, d, _fake_probe(10_000_000 + 48_000_000))
    assert later["running"][0]["gate_pct"] == 20, "48 CPU초 ÷ (10초 × 24코어)"


def test_gate_pct_needs_same_run_and_forward_time():
    prev = {"host": "lg", "run": "r1", "usec": 0, "at": 100}
    cur = {"host": "lg", "run": "r1", "usec": 24_000_000, "ncpu": 24}
    assert ms.gate_pct(prev, cur, 110) == 10
    assert ms.gate_pct(dict(prev, run="r2"), cur, 110) is None, "다른 실행(보류 뒤 다시 돎)"
    assert ms.gate_pct(dict(prev, host="hp"), cur, 110) is None
    assert ms.gate_pct(prev, cur, 100.2) is None, "구간이 너무 짧다"
    assert ms.gate_pct(dict(prev, usec=30_000_000), cur, 110) is None, "카운터가 줄었다(새 유닛)"
    assert ms.gate_pct(prev, cur, 100 + ms.PREV_MAX_SEC + 1) is None, "몇 분 쉰 평균을 「지금」으로 내지 않는다"
    assert ms.gate_pct(prev, dict(cur, usec=None), 110) is None
    assert ms.gate_pct(None, cur, 110) is None


def test_no_running_is_empty(conn):
    _history(conn, 3)
    assert ms.collect(conn, 1.0e9, None, _fake_probe(1))["running"] == []


def test_probe_none_keeps_progress_without_load(conn):
    rid, _ = _running(conn, 1790, T0)
    it = ms.collect(conn, _epoch(T0) + 30, None, lambda row, b: None)["running"][0]
    assert it["rid"] == rid and "load_pct" not in it and "host" not in it
    assert it["normal_sec"] is not None, "기록이 모자라면 씨앗 값"
    assert it["seed"] is True


def test_find_merge_run_matches_request_number_exactly():
    listing = {"active": [
        {"id": "r261116-212000-aaaaaa", "state": "running", "label": "merge #15990 other"},
        {"id": "r261116-212000-bbbbbb", "state": "queued", "label": "merge #1599 i1789"},
        {"id": "r261116-212000-cccccc", "state": "running", "label": "i1789-session"},
        {"id": "r261116-212951-4cad0b", "state": "running", "label": "merge #1599 i1789-keep-entities"},
    ]}
    assert ms.find_merge_run(listing, 1599) == "r261116-212951-4cad0b"
    assert ms.find_merge_run(listing, 159) is None
    assert ms.find_merge_run({"active": [{"id": "../x", "state": "running", "label": "merge #7"}]}, 7) is None
    assert ms.find_merge_run(None, 1) is None
    assert ms.find_merge_run([1, 2], 1) is None and ms.find_merge_run({"active": "x"}, 1) is None
    assert ms.find_merge_run({"active": [None, 3]}, 1) is None
    nl = {"active": [{"id": "r261116-212951-4cad0b\n", "state": "running", "label": "merge #9"}]}
    assert ms.find_merge_run(nl, 9) is None, "끝 개행도 막는다(\\Z)"


def test_remote_probe_script_closes_shapes():
    s = ms.remote_probe_script("esq", "r261116-212951-4cad0b")
    assert "remote-run-r261116-212951-4cad0b.service/cpu.stat" in s and "id -u esq" in s
    assert s.endswith("exit 0"), "유닛이 사라져도 장비 부하는 살린다"
    for user, run in (("esq;rm", "r261116-212951-4cad0b"), ("esq", "r261116-212951-4cad0b; x"), ("", "r1")):
        with pytest.raises(ValueError):
            ms.remote_probe_script(user, run)


def test_probe_remote_calls_agent_then_plain_ssh(monkeypatch):
    host = {"name": "lg", "host": "esq-tower", "user": "esq", "key": "~/.ssh/id_remote_run", "ssh": ["ssh", "-F", "cfg"]}
    monkeypatch.setattr(ms, "_remote_hosts", lambda row: [host])
    calls = []

    def run(argv, timeout=None):
        calls.append(argv)
        if argv[-1] == "ls":
            return json.dumps({"ok": True, "active": [
                {"id": "r261116-212951-4cad0b", "state": "running", "label": "merge #1599 b"}]})
        return "2.00 1.0 0.5 1/600 1\n8\nusage_usec 123\nuser_usec 100\n"
    got = ms.probe_remote({"id": 1599, "repo": "edge"}, run=run)
    assert got == {"host": "lg", "run": "r261116-212951-4cad0b", "load1": 2.0, "ncpu": 8, "usec": 123}
    agent, plain = calls
    assert agent[:5] == ["ssh", "-F", "cfg", "-i", os.path.expanduser("~/.ssh/id_remote_run")]
    assert "esq@esq-tower" in agent and "ControlPath=none" in agent, "강제 명령 키 — 연결 공유를 끈다"
    assert plain[:3] == ["ssh", "-F", "cfg"], "두 호출이 같은 ssh 명령을 쓴다"
    assert "esq-tower" in plain and "-i" not in plain


def test_probe_remote_without_merge_run_is_none(monkeypatch):
    monkeypatch.setattr(ms, "_remote_hosts", lambda row: [
        {"name": "lg", "host": "esq-tower", "user": "esq", "key": "k", "ssh": ["ssh"]}])
    assert ms.probe_remote({"id": 1}, run=lambda argv, timeout=None: '{"active": []}') is None
    assert ms.probe_remote({"id": 1}, run=lambda argv, timeout=None: None) is None
    assert ms.probe_remote({"id": 1}, run=lambda argv, timeout=None: "트레이스백") is None


def test_parsers_and_host_label():
    assert ms.parse_cpu_usec("usage_usec 42\nuser_usec 1") == 42
    assert ms.parse_cpu_usec("") is None
    assert ms.parse_probe("0.5 0 0 1/1 1\n4\n") == {"load1": 0.5, "ncpu": 4, "usec": None}
    assert ms.parse_probe("x\n4") is None and ms.parse_probe("0.5\n0") is None and ms.parse_probe(None) is None
    assert ms.host_label("box-hp") == "hp" and ms.host_label("esq-tower.local") == "tower"
    assert ms.host_label("box") == "box"


def test_main_writes_cache_read_only_and_skips_when_locked(conn, tmp_path, monkeypatch):
    rid, _ = _running(conn, 1791, T0)
    monkeypatch.setattr(ms, "_probe", lambda row, b, conn=None: None)
    path = str(tmp_path / ms.CACHE_NAME)
    assert ms.main([path]) == 0
    d = json.load(open(path))
    assert [r["rid"] for r in d["running"]] == [rid] and "error" not in d

    with open(path + ".lock", "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.remove(path)
        assert ms.main([path]) == 0
        assert not os.path.exists(path), "잠겨 있으면 다른 수집기가 쓴다"


def test_hosts_of_reads_both_config_shapes():
    one = {"host": "esq-143", "user": "esq", "key": "k"}
    assert [h["host"] for h in ms.hosts_of(one)] == ["esq-143"], "옛 단일 호스트 꼴"
    many = {"ssh": ["ssh", "-F", "c"], "hosts": [one, {"host": "x"}, dict(one, host="esq-tower", ssh="bad")]}
    got = ms.hosts_of(many)
    assert [h["host"] for h in got] == ["esq-143"] and got[0]["ssh"] == ["ssh", "-F", "c"]
    assert ms.hosts_of([]) == [] and ms.hosts_of({"hosts": "x"}) == []


def test_probe_local_reads_gate_slice(tmp_path):
    stat = tmp_path / "cpu.stat"
    stat.write_text("usage_usec 777\nuser_usec 1\n")
    got = ms.probe_local(str(stat))
    assert (got["usec"], got["run"], got["ncpu"] > 0) == (777, ms.GATE_SLICE, True)
    assert ms.probe_local(str(tmp_path / "none"))["usec"] is None, "게이트가 한 번도 안 돈 장비"
    assert ms.gate_slice_stat(1000).endswith("/user" + "@1000.service/esqgate.slice/cpu.stat")


def test_remote_path_never_writes_db(conn, tmp_path, monkeypatch):
    """원격 칸을 모으는 길이 DB 에 쓰지 않는다(독립 리뷰 Critical) — 쓰기 연결과 탐침 spec 을 부르면 터지게 막고
    `_remote_hosts` 는 실제 것을 태운다. mtime 으로는 못 잰다(WAL 이면 본 파일이 안 바뀐다)."""
    import config
    import merge_worker
    rid, _ = _running(conn, 1792, T0, repo="edge")
    conn.execute("UPDATE merge_progress SET gate_where='remote' WHERE mr_id=?", (rid,))
    conn.commit()
    conf = tmp_path / "rr.json"
    conf.write_text(json.dumps({"hosts": [{"name": "lg", "host": "esq-tower", "user": "esq", "key": "k"}]}))
    asked = []

    def assembled(key, *, fresh=False):
        asked.append(fresh)
        return {"remote": {"client": "bin/remote-run", "args": [], "config": str(conf)}}
    monkeypatch.setattr(config, "merge_repo", assembled)

    def boom(*a, **k):
        raise AssertionError("수집기가 쓰기 길을 불렀다")
    monkeypatch.setattr(tracker, "connect", boom)
    monkeypatch.setattr(merge_worker, "_spec", boom)
    calls = []

    def run(argv, timeout=None):
        calls.append(argv[-1])
        if argv[-1] == "ls":
            return json.dumps({"active": [{"id": "r261116-212951-4cad0b", "state": "running",
                                           "label": "merge #%d b" % rid}]})
        return "1.0 0 0 1/1 1\n8\nusage_usec 5\n"
    monkeypatch.setattr(ms, "_run", run)
    path = str(tmp_path / "c.json")
    assert ms.main([path]) == 0
    d = json.load(open(path))
    assert "error" not in d, d.get("error")
    assert asked and set(asked) == {False}, "조립 사본만 읽는다(fresh=True 탐침 없음)"
    assert d["running"][0]["host"] == "lg" and d["running"][0]["load_pct"] == 12
    assert calls[0] == "ls"


def test_laptop_run_names_host_without_load(conn, monkeypatch):
    """laptop-run 게이트(#1874) — 실행을 찾을 `ls` 가 없어 부하는 모르고 장비 이름 `lt` 만 낸다. ssh 는 안 쏜다."""
    import config
    rid, _ = _running(conn, 1862, T0)
    it = ms.collect(conn, _epoch(T0) + 30, None, lambda row, b: {"host": "lt"})["running"][0]
    assert it["rid"] == rid and it["host"] == "lt"
    assert "load_pct" not in it and "gate_pct" not in it, "모르는 부하를 0 으로 채우지 않는다(상태 줄이 회색으로 보인다)"

    monkeypatch.setattr(config, "merge_repo", lambda key, *, fresh=False: {
        "remote": {"client": "tools/laptop-run/bin/laptop-run", "args": []}})

    def no_ssh(argv, timeout=None):
        raise AssertionError("laptop-run 길에서 ssh 를 쏘았다")
    assert ms.probe_remote({"id": 1, "repo": "claude"}, run=no_ssh) == {"host": ms.LAPTOP_HOST}
    monkeypatch.setattr(config, "merge_repo", lambda key, *, fresh=False: {"remote": {}})
    assert ms.probe_remote({"id": 1, "repo": "claude"}, run=no_ssh) is None, "원격 길이 없으면 이름도 모른다"



def test_read_cache_and_remote_host_names(tmp_path, monkeypatch):
    """관제소 화면이 읽는 둘(#2413 판 3) — 상태 줄 캐시 읽기, 원격 게이트 장비 이름."""
    p = tmp_path / "cache.json"
    p.write_text(json.dumps({"at": 1.0, "running": []}), encoding="utf-8")
    assert ms.read_cache(str(p)) == {"at": 1.0, "running": []}
    assert ms.read_cache(str(tmp_path / "none.json")) is None
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    assert ms.read_cache(str(bad)) is None
    lst = tmp_path / "list.json"
    lst.write_text("[1]", encoding="utf-8")
    assert ms.read_cache(str(lst)) is None
    cfg = tmp_path / "remote.json"
    cfg.write_text(json.dumps({"hosts": [{"name": "lg", "host": "h1", "user": "u", "key": "k"},
                                         {"host": "h2", "user": "u", "key": "k"}]}), encoding="utf-8")
    monkeypatch.setattr(ms, "_remote_client",
                        lambda row: ({"client": "bin/remote-run", "config": str(cfg)}, "remote-run"))
    assert ms.remote_host_names("edge") == ["lg", "h2"]
    monkeypatch.setattr(ms, "_remote_client", lambda row: ({"client": "bin/laptop-run"}, "laptop-run"))
    assert ms.remote_host_names("claude") == []


def _pcrun_setup(monkeypatch, local_ssh="local"):
    import config
    import pcs
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "remote", {"client": "bin/pc-run", "args": []})
    pcs.write_state(config.PCS_STATE_PATH, [
        {"name": "tw", "ssh": local_ssh, "sample": {"load": [1.0, 1, 1], "nproc": 4}},
        {"name": "pc-b", "ssh": "user@pc-a.example", "sample": {"load": [2.0, 1, 1], "nproc": 8}}], 1)
    return pcs


def test_pcrun_gate_reads_the_ledger_and_pcs_state(monkeypatch):
    pcs = _pcrun_setup(monkeypatch)
    c = tracker.connect()
    rid = pcs.run_begin(c, repo="claude", kind="claude-test", caller="merge", label="merge #5 feature", sha="a" * 40,
                        issue_id=None, now=1)
    pcs.run_update(c, rid, now=1000, pc="pc-b", state="running")
    assert ms.probe_pcrun(c, {"id": 5, "repo": "claude"}, now=1000) == {"host": "pc-b", "load1": 2.0, "ncpu": 8}
    assert ms.probe_pcrun(c, {"id": 6, "repo": "claude"}, now=1000) is None
    # 부른 쪽이 죽어 beat 가 묵은 행은 도는 것이 아니다
    assert ms.probe_pcrun(c, {"id": 5, "repo": "claude"}, now=1000 + pcs.RUN_STALE_S + 1) is None
    assert ms.remote_host_names("claude") == ["pc-b"]
    c.close()


def test_pcrun_probe_local_pc_and_missing_sample(monkeypatch):
    pcs = _pcrun_setup(monkeypatch)
    c = tracker.connect()
    for req, pc in ((7, "tw"), (8, "unknown-pc")):
        rid = pcs.run_begin(c, repo="claude", kind="claude-test", caller="merge", label="merge #%d x" % req,
                            sha="a" * 40, issue_id=None, now=1)
        pcs.run_update(c, rid, now=1, pc=pc, state="running")
    got = ms.probe_pcrun(c, {"id": 7, "repo": "claude"}, now=1)
    assert got["host"] == "tw" and got["run"] == ms.GATE_SLICE and got["ncpu"] >= 1      # 로컬 PC 는 로컬 게이트 slice 도 잰다
    assert ms.probe_pcrun(c, {"id": 8, "repo": "claude"}, now=1) == {"host": "unknown-pc"}      # 보드에 없으면 이름만
    c.close()


def test_pcrun_probe_with_no_cores_gives_the_name_only(monkeypatch):
    """표본의 코어 수가 0 이면 게이트 몫 % 의 분모가 0 이다 — 이름만 내야 캐시 쓰기가 ZeroDivisionError 로 깨지지 않는다."""
    import config
    pcs = _pcrun_setup(monkeypatch)
    pcs.write_state(config.PCS_STATE_PATH, [
        {"name": "pc-b", "ssh": "user@pc-a.example", "sample": {"load": [2.0, 1, 1], "nproc": 0}}], 1)
    c = tracker.connect()
    rid = pcs.run_begin(c, repo="claude", kind="claude-test", caller="merge", label="merge #9 x", sha="a" * 40,
                        issue_id=None, now=1)
    pcs.run_update(c, rid, now=1, pc="pc-b", state="running")
    assert ms.probe_pcrun(c, {"id": 9, "repo": "claude"}, now=1) == {"host": "pc-b"}
    c.close()


def test_probe_dispatches_pcrun_client(monkeypatch):
    _pcrun_setup(monkeypatch)
    seen = []
    monkeypatch.setattr(ms, "probe_pcrun", lambda conn, row: seen.append(row["id"]) or {"host": "pc-b"})
    monkeypatch.setattr(ms, "probe_remote", lambda row: pytest.fail("pc-run 은 remote-run 길을 안 탄다"))
    row = {"id": 5, "repo": "claude"}
    assert ms._probe(row, {"where": "remote"}, object()) == {"host": "pc-b"} and seen == [5]
