"""상태 줄 머지 칸 수집기(이슈 #1862) — 고정 시각과 가짜 부하 읽기로 캐시 사전을 잰다.

그물의 축: ① 도는 요청의 재료는 `merge_progress.band()` 와 같은 값(시작·보통·단계) ② 게이트 몫 CPU 는 같은 실행의
두 수집 사이에서만 ③ pc-run 게이트는 PC 실행 원장에서 요청 번호로 도는 행의 PC 를 고른다 ④ 옛 remote-run 길(ssh 로 실행 관리자
`ls`)은 판 6 에서 걷었다 — 다른 원격 client 는 부하를 모른다 ⑤ 수집기는 DB 를 읽기 전용으로 열고, 잠겨 있으면 손대지 않고 끝난다.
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


def test_parsers_and_host_label():
    assert ms.parse_cpu_usec("usage_usec 42\nuser_usec 1") == 42
    assert ms.parse_cpu_usec("") is None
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


def test_probe_local_reads_gate_slice(tmp_path):
    stat = tmp_path / "cpu.stat"
    stat.write_text("usage_usec 777\nuser_usec 1\n")
    got = ms.probe_local(str(stat))
    assert (got["usec"], got["run"], got["ncpu"] > 0) == (777, ms.GATE_SLICE, True)
    assert ms.probe_local(str(tmp_path / "none"))["usec"] is None, "게이트가 한 번도 안 돈 장비"
    assert ms.gate_slice_stat(1000).endswith("/user" + "@1000.service/esqgate.slice/cpu.stat")


def test_remote_path_never_writes_db(conn, tmp_path, monkeypatch):
    """원격 칸을 모으는 길이 DB 에 쓰지 않는다(독립 리뷰 Critical) — 쓰기 연결과 탐침 spec 을 부르면 터지게 막고
    pc-run 갈래의 원장 읽기를 실제로 태운다. mtime 으로는 못 잰다(WAL 이면 본 파일이 안 바뀐다)."""
    import config
    import merge_worker
    pcs = _pcrun_setup(monkeypatch)
    rid, _ = _running(conn, 1792, T0, repo="edge")
    conn.execute("UPDATE merge_progress SET gate_where='remote' WHERE mr_id=?", (rid,))
    conn.commit()
    pcs.run_update(conn, pcs.run_begin(conn, repo="edge", kind="esq-test", caller="merge", label="merge #%d b" % rid,
                                      sha="a" * 40, issue_id=None, now=int(_epoch(T0))), pc="pc-b", state="running",
                   now=int(_epoch(T0)))
    asked = []

    def assembled(key, *, fresh=False):
        asked.append(fresh)
        return {"remote": {"client": "bin/pc-run", "args": []}}
    monkeypatch.setattr(config, "merge_repo", assembled)

    def boom(*a, **k):
        raise AssertionError("수집기가 쓰기 길을 불렀다")
    monkeypatch.setattr(tracker, "connect", boom)
    monkeypatch.setattr(merge_worker, "_spec", boom)
    monkeypatch.setattr(ms.time, "time", lambda: _epoch(T0) + 10)
    path = str(tmp_path / "c.json")
    assert ms.main([path]) == 0
    d = json.load(open(path))
    assert "error" not in d, d.get("error")
    assert asked and set(asked) == {False}, "조립 사본만 읽는다(fresh=True 탐침 없음)"
    assert d["running"][0]["host"] == "pc-b" and d["running"][0]["load_pct"] == 25


def test_non_pcrun_remote_has_no_load_probe(conn, monkeypatch):
    """pc-run 이 아닌 원격(걷은 remote-run·laptop-run)은 ssh 도 이름도 없다 — 부하를 모른다(판 6). 로컬 게이트는 그대로 잰다."""
    import config
    monkeypatch.setattr(config, "merge_repo", lambda key, *, fresh=False: {
        "remote": {"client": "tools/laptop-run/bin/laptop-run", "args": []}})
    assert ms._probe({"id": 1, "repo": "claude"}, {"where": "remote"}, conn) is None
    assert ms._probe({"id": 1, "repo": "claude"}, {"where": "remote"}, None) is None
    assert ms._probe({"id": 1, "repo": "claude"}, {"where": "local"}, conn)["run"] == ms.GATE_SLICE
    assert not hasattr(ms, "probe_remote") and not hasattr(ms, "hosts_of") and not hasattr(ms, "_remote_hosts")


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
    monkeypatch.setattr(ms, "_remote_client",
                        lambda row: ({"client": "bin/remote-run"}, "remote-run"))
    assert ms.remote_host_names("edge") == [], "걷은 remote-run 은 장비 이름도 설정 파일에서 읽지 않는다"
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
    row = {"id": 5, "repo": "claude"}
    assert ms._probe(row, {"where": "remote"}, object()) == {"host": "pc-b"} and seen == [5]
