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
