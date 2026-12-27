"""지워진 워크트리 프로세스 거두기(이슈 #1635) — 가짜 /proc 트리로 판정을, 진짜 자식 하나로 거두기를 잰다."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import merge_worker  # noqa: E402
import worktree_procs as wp  # noqa: E402

WT = "/srv/u/git/Repo/.worktrees"


def _proc(root, pid, *, cwd, comm="node", ppid=1, argv=("node", "x.js"), start="100", rss=2048):
    d = root / str(pid)
    d.mkdir(parents=True)
    os.symlink(cwd, d / "cwd")  # readlink 이 글자 그대로 돌려준다 — 대상이 없어도 된다
    (d / "stat").write_text(f"{pid} ({comm}) S {ppid} " + " ".join(["0"] * 17) + f" {start} 0 0\n")
    (d / "status").write_text(f"Name:\t{comm}\nVmRSS:\t   {rss} kB\n")
    (d / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")


def _tree(tmp_path):
    root = tmp_path / "proc"
    _proc(root, 1, cwd="/", comm="systemd", ppid=0, argv=("/sbin/init",))
    _proc(root, 50, cwd="/", comm="systemd", ppid=1, argv=("/usr/lib/systemd/systemd", "--user"))
    _proc(root, 60, cwd="/", comm="MainThread", ppid=1, argv=("code-server",))
    _proc(root, 70, cwd="/srv/u", comm="claude", ppid=50, argv=("claude",))
    return root


def test_scan_picks_only_deleted_worktree_cwds(tmp_path):
    root = _tree(tmp_path)
    _proc(root, 100, cwd=f"{WT}/i1-a (deleted)")
    _proc(root, 101, cwd=f"{WT}/i2-b/build/docs (deleted)", comm="python3")   # 하위 폴더 cwd 도 그 워크트리다
    _proc(root, 102, cwd=f"{WT}/i3-live")                                     # 살아 있는 워크트리
    _proc(root, 103, cwd="/srv/u/old (deleted)")                              # 워크트리가 아니다
    _proc(root, 104, cwd="/srv/u/.claude/.claude/worktrees/i4-c/tools (deleted)")
    got = {p["pid"]: p["name"] for p in wp.scan(str(root))}
    assert got == {100: "i1-a", 101: "i2-b", 104: "i4-c"}
    assert wp.scan(str(root), under=f"{WT}/i2-b")[0]["pid"] == 101
    assert wp.scan(str(root), under=f"{WT}/i2") == []                          # 이름 앞부분만 같은 워크트리는 아니다


def test_a_deleted_folder_inside_a_live_worktree_is_not_a_leftover(tmp_path):
    """작업자의 몸통은 워크트리가 산 동안 남기고 없어지면 거둔다. 관제소 PC 의 훑기는 전처럼 바로 거둔다."""
    root, wt = _tree(tmp_path), tmp_path / ".worktrees" / "i9"
    wt.mkdir(parents=True)
    _proc(root, 100, cwd=f"{wt}/build (deleted)", ppid=1)
    assert wp.sweep(str(root), dry_run=True, spare_live=True)["reaped"] == []
    assert [p["pid"] for p in wp.sweep(str(root), dry_run=True)["reaped"]] == [100]
    assert [p["pid"] for p in wp.scan(str(root), under=str(wt))] == [100]
    wt.rmdir()
    assert [p["pid"] for p in wp.sweep(str(root), dry_run=True, spare_live=True)["reaped"]] == [100]


def test_classify_reaps_orphans_and_keeps_owned_sessions_and_outside_dirs(tmp_path):
    root = _tree(tmp_path)
    served = tmp_path / "served"
    served.mkdir()
    _proc(root, 100, cwd=f"{WT}/i1 (deleted)", ppid=1,
          argv=("node", f"{WT}/i1/tools/mark/adapters/docs-preview.js", "--port", "8131"))
    _proc(root, 101, cwd=f"{WT}/i2 (deleted)", ppid=50, comm="python3",
          argv=("/usr/bin/python3", "-m", "http.server", "8202"))                # 사용자 systemd 밑 고아
    _proc(root, 102, cwd=f"{WT}/i3 (deleted)", ppid=60, comm="bash", argv=("/usr/bin/bash",))  # 터미널 셸
    _proc(root, 103, cwd=f"{WT}/i4 (deleted)", ppid=50, comm="claude", argv=("claude",))      # 살아 있는 세션
    _proc(root, 104, cwd=f"{WT}/i5 (deleted)", ppid=1, comm="python3",
          argv=("python3", "-m", "http.server", "8120", "--directory", str(served)))
    _proc(root, 105, cwd=f"{WT}/i6 (deleted)", ppid=1, comm="bash",
          argv=("/bin/bash", "-c", "source /srv/u/no-such-snapshot.sh && while :; do sleep 15; done"))
    _proc(root, 106, cwd=f"{WT}/i6 (deleted)", ppid=105, comm="sleep", argv=("sleep", "15"))  # 거둘 부모의 자식
    _proc(root, 107, cwd=f"{WT}/i3 (deleted)", ppid=102, comm="sleep", argv=("sleep", "1"))   # 남길 부모의 자식
    reap, keep = wp.classify(wp.scan(str(root)))
    assert [p["pid"] for p in reap] == [100, 101, 105, 106]
    reasons = {p["pid"]: p["reason"] for p in keep}
    assert set(reasons) == {102, 103, 104, 107}
    assert reasons[102].startswith("주인이 있다(MainThread 60")
    assert reasons[103] == "Claude 세션이다"
    assert reasons[104] == f"바깥 디렉터리를 쓴다({served})"
    assert reasons[107] == "부모(102)를 남긴다"


def test_api_session_is_kept_like_a_claude_one(tmp_path):
    root = _tree(tmp_path)
    _proc(root, 100, cwd=f"{WT}/i4 (deleted)", ppid=1, comm="bwrap", argv=("bwrap", "--unshare-net", "python3"))
    _proc(root, 101, cwd=f"{WT}/i4 (deleted)", ppid=100, comm="opencode", argv=("opencode", "serve"))
    reap, keep = wp.classify(wp.scan(str(root)))
    assert reap == [] and [(p["pid"], p["reason"]) for p in keep] == [(n, "API 구동기의 세션이다") for n in (100, 101)]


def test_copy_console_from_deleted_worktree_is_reaped_despite_outside_dirs(tmp_path):
    """이슈 #20264 — 사본 콘솔의 바깥 디렉터리(잡 임시 폴더·증거판 캐시)는 살려 둘 까닭이 아니다.

    2026-12-11 실측 셋의 꼴: `python3 -c … console.main()`(증거판 사본), 시안 `copy.py` 와 그 자식
    `flow_copy_console.py`. `-m http.server --directory` 서빙은 종전대로 남는다."""
    root = _tree(tmp_path)
    state = tmp_path / "job" / "tmp" / "copy8193"
    state.mkdir(parents=True)
    cache = tmp_path / "proof" / "after-env" / "8233" / "cache"
    cache.mkdir(parents=True)
    _proc(root, 103, cwd=f"{WT}/i4 (deleted)", ppid=50, comm="claude", argv=("claude",))      # 세션이 아직 있는 워크트리
    _proc(root, 104, cwd=f"{WT}/i5 (deleted)", ppid=1, comm="python3",
          argv=("python3", "-m", "http.server", "8120", "--directory", str(state)))
    _proc(root, 110, cwd=f"{WT}/i7/tools/watchdog (deleted)", ppid=1, comm="python3",
          argv=("python3", "-c", f"import cache; cache.CACHE_DIR='{cache}'; import console; console.main()"))
    _proc(root, 111, cwd=f"{WT}/i8 (deleted)", ppid=1, comm="python3",
          argv=("python3", "specs/2026-12-08-x/work/copy.py", str(state), "8193"))
    _proc(root, 112, cwd=f"{WT}/i8 (deleted)", ppid=111, comm="python3",
          argv=("/usr/bin/python3", "-B", f"{WT}/i8/tests/live/flow_copy_console.py", "8193", f"{state}/tracker.db"))
    _proc(root, 113, cwd=f"{WT}/i4 (deleted)", ppid=1, comm="python3",
          argv=("python3", "-Bc", f"import console; console.main()  # {state}"))
    reap, keep = wp.classify(wp.scan(str(root)))
    assert [p["pid"] for p in reap] == [110, 111, 112]
    reasons = {p["pid"]: p["reason"] for p in keep}
    assert reasons[104] == f"바깥 디렉터리를 쓴다({state})"
    assert reasons[113] == f"그 워크트리에 세션이 아직 있다({state})"


def test_runs_worktree_code_reads_entry_point():
    wt = f"{WT}/i9"

    def p(*argv, cwd=wt):
        return {"argv": list(argv), "worktree": wt, "cwd": cwd}

    assert wp.runs_worktree_code(p("python3", "-B", "tests/live/flow_copy_console.py", "8193"))
    assert wp.runs_worktree_code(p("/usr/bin/python3", f"{wt}/x.py"))
    assert wp.runs_worktree_code(p("python3", "-c", "import console"))
    assert wp.runs_worktree_code(p("node", "tools/mark/adapters/docs-preview.js", cwd=f"{wt}/tools"))
    assert wp.runs_worktree_code(p(f"{wt}/bin/serve", "--port", "1"))
    assert wp.runs_worktree_code(p("python3", "-W", "ignore", "x.py"))
    assert not wp.runs_worktree_code(p("python3", "-m", "http.server", "--directory", "/srv/s"))
    assert not wp.runs_worktree_code(p("python3", "/srv/u/other/x.py"))
    assert not wp.runs_worktree_code(p("python3", "-B", "../i9-other/x.py"))   # 이름 앞부분만 같은 옆 워크트리
    assert not wp.runs_worktree_code(p("/usr/bin/bash", "-c", "cd /srv && make"))
    assert not wp.runs_worktree_code(p("python3"))


def test_summary_line_names_reaped_and_kept(tmp_path):
    root = _tree(tmp_path)
    _proc(root, 100, cwd=f"{WT}/i1 (deleted)", rss=4096)
    _proc(root, 102, cwd=f"{WT}/i1 (deleted)", ppid=60, comm="bash", argv=("bash",))
    res = wp.sweep(str(root), dry_run=True)
    line = wp.summary_line(res)
    assert line.startswith("거둠 1개(4MB · i1)")
    assert "남김 102 bash: 주인이 있다" in line
    assert wp.summary_line({"reaped": [], "kept": [], "reaped_kb": 0}) == ""


def test_reap_kills_live_child_and_skips_reused_pid(tmp_path):
    child = subprocess.Popen(["sleep", "60"])
    try:
        st = wp._stat_fields("/proc", child.pid)
        stale = {"pid": child.pid, "start": "1", "argv": [], "comm": "sleep"}   # 시작 시각이 다르다 = 다른 프로세스
        assert wp.reap([stale], proc="/proc", grace=0.2) == []
        assert child.poll() is None
        real = {"pid": child.pid, "start": st[2], "argv": [], "comm": "sleep"}
        assert wp.reap([real], proc="/proc", grace=2) == [child.pid]
        child.wait(timeout=5)
        assert child.returncode == -15
    finally:
        if child.poll() is None:
            child.kill()


def test_default_root_is_isolated_under_tests():
    assert wp.proc_root() != "/proc"           # conftest 가 돌린다 — 시험이 진짜 프로세스를 거두지 않는다
    assert wp.sweep() == {"reaped": [], "kept": [], "reaped_kb": 0}


def test_merge_removal_logs_reaped_procs(monkeypatch):
    logs = []
    monkeypatch.setattr(merge_worker, "_log", lambda conn, iid, text: logs.append((iid, text)))
    seen = {}

    def fake_sweep(under=None, **_k):
        seen["under"] = under
        return {"reaped": [{"pid": 9, "name": "i9", "rss_kb": 2048, "argv": [], "comm": "node"}],
                "kept": [], "reaped_kb": 2048}
    monkeypatch.setattr(wp, "sweep", fake_sweep)
    merge_worker._reap_worktree_procs(None, 7, "i9-x", "/r/.worktrees/i9-x")
    assert seen["under"] == "/r/.worktrees/i9-x"
    assert logs == [(7, "[워크트리 프로세스] i9-x — 거둠 1개(2MB · i9)")]

    logs.clear()
    monkeypatch.setattr(wp, "sweep", lambda **_k: {"reaped": [], "kept": [], "reaped_kb": 0})
    merge_worker._reap_worktree_procs(None, 7, "i9-x", "/r/.worktrees/i9-x")
    assert logs == []                          # 없으면 안 적는다

    def boom(**_k):
        raise RuntimeError("x")
    monkeypatch.setattr(wp, "sweep", boom)
    merge_worker._reap_worktree_procs(None, 7, "i9-x", "/r/.worktrees/i9-x")   # 던지지 않는다


def test_tick_reports_stray_procs(monkeypatch, capsys):
    monkeypatch.setattr(merge_worker, "sweep_stray_procs", lambda: {"reaped": 2, "reaped_mb": 5, "kept": []})
    monkeypatch.setattr(merge_worker, "sweep_leftover_worktrees", lambda conn: {})
    monkeypatch.setattr(merge_worker, "sweep_held_repairs", lambda conn: {})
    merge_worker.main(["--tick"])
    assert "'stray_procs': {'reaped': 2, 'reaped_mb': 5, 'kept': []}" in capsys.readouterr().out


def test_cli_lists_without_reaping(tmp_path):
    bin_ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "worktree-procs")
    p = subprocess.run([bin_], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0
    assert p.stdout.startswith("거둘 것 0개")


def test_batch_body_reaps_here_and_says_when_it_cannot_look(monkeypatch, tmp_path):
    """관제소 PC 와 작업자가 같은 몸통이다(이슈 #20676)."""
    import farjobs
    far = farjobs.job("stray-procs").far
    root = _tree(tmp_path)
    _proc(root, 80, cwd=f"{WT}/gone (deleted)", ppid=50)
    monkeypatch.setenv(wp.PROC_ENV, str(root))
    monkeypatch.setattr(wp, "reap", lambda procs, proc=None: [p["pid"] for p in procs])
    ok, line = far({})
    assert ok and line == wp.summary_line(wp.sweep()) and "거둠" in line
    monkeypatch.setenv(wp.PROC_ENV, str(tmp_path / "none"))
    ok, line = far({})
    assert not ok and "못 읽어" in line
