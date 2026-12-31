"""「지금 업데이트」(이슈 #20311, 설계서 #20253 판 4 8절 「나」의 시험) — op `update-now`·실행 기록·실행기 몸통(`updaterun`).

배포가 돌면 409 · `confirm=1` 없으면 400 · 성공하면 303 으로 `/update` · 실행기가 콘솔 cgroup 밖에서 뜬다(argv 꼴·`--setenv`) ·
떨어진 HEAD 면 띄우지 않는다 · 확인이 rc 기록 뒤에만 판정한다 · 실행 기록 단계 차례와 10번 보존 · 실패 뒤 「그대로다」/「중간에 멈췄다」.
진짜 systemd-run·배포·install 은 돌지 않는다 — 실행기는 가짜 executor 로, 상태 폴더·배포 자리는 임시 자리로 돌린다."""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import time

import pytest

import config
import console
import deploymark
import dispatch
import merge_worker
import ops
import ui
import updateinfo
import updaterun

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
A_FROM, A_TO = "a" * 40, "b" * 40


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    """상태 폴더·배포 자리·배포 락 자리를 임시로 — 라이브 `~/.watchdog` 에 닿지 않는다."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wdhome"))
    monkeypatch.setenv("WATCHDOG_SITE", str(tmp_path / "site.toml"))
    dst = tmp_path / "deploy"
    dst.mkdir()
    monkeypatch.setattr(config, "DEPLOY_DIR", str(dst))
    monkeypatch.setattr(merge_worker, "LOCK_DIR", str(tmp_path / "locks"))
    deploymark.reset_for_tests()
    yield dst
    deploymark.reset_for_tests()


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _git_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    _sh(path, "init", "-q", "-b", "main")
    _sh(path, "config", "user.email", "t@t")
    _sh(path, "config", "user.name", "t")
    (path / "f").write_text("1", encoding="utf-8")
    _sh(path, "add", "f")
    _sh(path, "commit", "-q", "-m", "c1")
    return path


def _mark(dst, sha):
    (dst / "DEPLOYED_FROM").write_text(json.dumps({"sha": sha, "at": "2026-12-11T10:00:00+09:00", "dirty": False}),
                                       encoding="utf-8")


def _release(d, n):
    (d / "release.json").write_text(json.dumps({"number": n, "compat": 1, "source": "c" * 40, "published": "2026-12-10"}),
                                    encoding="utf-8")


def _install_json(tmp_path, src, n):
    home = tmp_path / "wdhome"
    home.mkdir(exist_ok=True)
    (home / "install.json").write_text(json.dumps({"src": str(src), "release": f"1.{n}", "at": "x"}), encoding="utf-8")


class _Lock:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


def _spy_updates(monkeypatch):
    """`updaterun.update` 를 감싸 쓴 칸과 그때의 기록을 차례로 남긴다."""
    seen = []
    real = updaterun.update

    def spy(run_id, **fields):
        rec = real(run_id, **fields)
        seen.append((dict(fields), dict(rec)))
        return rec
    monkeypatch.setattr(updaterun, "update", spy)
    return seen


# ── op 계약: 400 · 409 · 303 ────────────────────────────────────────────

@pytest.fixture
def _tok(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "T")


def test_update_now_is_a_hard_core_op_with_precheck_back_and_go():
    op = ops.get("update-now", {})
    assert op["tier"] == "hard" and callable(op["call"]) and callable(op["precheck"])
    assert op["back"] == "/update" and op["go"] == "/update"
    assert ops.tier_of("update-now") == "hard"


def test_ops_check_validates_precheck_and_go():
    with pytest.raises(ValueError, match="precheck"):
        ops.check({"x-a": {"tier": "hard", "call": lambda: ("", 0), "precheck": "글"}})
    with pytest.raises(ValueError, match="go"):
        ops.check({"x-b": {"tier": "hard", "call": lambda: ("", 0), "go": "https://evil.example/"}})
    ops.check({"x-c": {"tier": "hard", "call": lambda: ("", 0), "precheck": lambda: "", "go": "/update"}})


def test_handle_op_without_confirm_is_400_and_does_not_run(_tok, monkeypatch):
    ran = []
    monkeypatch.setattr(updaterun, "start", lambda: ran.append("start") or ("ok", 0))
    monkeypatch.setattr(updaterun, "precheck", lambda: ran.append("precheck") or "")
    code, _body = console.handle_op("T", "update-now", {}, False)
    assert code == 400 and ran == []


def test_handle_op_with_deploy_running_is_409_and_does_not_run(_tok, monkeypatch):
    ran = []
    monkeypatch.setattr(updaterun, "start", lambda: ran.append("start") or ("ok", 0))
    monkeypatch.setattr(merge_worker, "deploy_running", lambda: True)
    code, body = console.handle_op("T", "update-now", {}, True)
    assert code == 409 and ran == []
    assert "배포가 돌고 있다" in body and f'href="{ui.url("/update")}"' in body


def test_handle_op_precheck_reason_and_raise_are_409(_tok, monkeypatch):
    ran = []
    monkeypatch.setattr(updaterun, "start", lambda: ran.append("start") or ("ok", 0))
    monkeypatch.setattr(updaterun, "precheck", lambda: "업데이트가 이미 돌고 있다")
    code, body = console.handle_op("T", "update-now", {}, True)
    assert code == 409 and "업데이트가 이미 돌고 있다" in body

    def boom():
        raise RuntimeError("못 읽었다")
    monkeypatch.setattr(updaterun, "precheck", boom)
    code, body = console.handle_op("T", "update-now", {}, True)
    assert code == 409 and "실행 전 검사 실패: 못 읽었다" in body
    assert ran == []


def test_handle_op_precheck_ok_runs_and_answers_303_to_update(_tok, monkeypatch):
    ran = []
    monkeypatch.setattr(updaterun, "precheck", lambda: "")
    monkeypatch.setattr(updaterun, "start", lambda: ran.append("start") or ("띄웠다", 0))
    code, loc = console.handle_op("T", "update-now", {}, True)
    assert (code, loc) == (303, ui.url("/update")) and ran == ["start"]
    # 실패는 종전 200 「실패」 화면이고 까닭을 싣는다
    monkeypatch.setattr(updaterun, "start", lambda: ("업데이트가 이미 돌고 있다", 1))
    code, body = console.handle_op("T", "update-now", {}, True)
    assert code == 200 and "실패" in body and "업데이트가 이미 돌고 있다" in body


def test_dispatch_precheck_without_spec_is_empty():
    assert dispatch.precheck({"name": "x"}) == ""
    assert dispatch.precheck({"precheck": lambda: None}) == ""


# ── 실행기 argv ─────────────────────────────────────────────────────────

def test_spawn_argv_runs_outside_console_cgroup_with_watchdog_env_only():
    env = {"WATCHDOG_HOME": "/x", "WATCHDOG_A": "1", "HOME": "/h", "PATH": "/usr/bin", "XDG_RUNTIME_DIR": "/run/user/1"}
    argv = updaterun.spawn_argv("20261211-101010", "public", "/src/bin/update-run", env)
    assert argv[:5] == ["systemd-run", "--user", "--collect", "--unit=watchdog-update-20261211-101010", "--quiet"]
    setenv = [a for a in argv if a.startswith("--setenv=")]
    # 이름순 관제소 환경 + PATH(유닛은 user manager 의 PATH 를 받는다 — 설치 명령이 콘솔과 같은 python3·claude 를 찾게, 리뷰 Important 1)
    assert setenv == ["--setenv=WATCHDOG_A=1", "--setenv=WATCHDOG_HOME=/x", "--setenv=PATH=/usr/bin"]
    assert not [a for a in setenv if a.startswith(("--setenv=HOME=", "--setenv=XDG_"))]
    assert argv[-6:] == [sys.executable, "/src/bin/update-run", "--run", "20261211-101010", "--kind", "public"]
    assert argv[-7] == "--"
    with pytest.raises(ValueError):
        updaterun.spawn_argv("../x", "public", "/src/bin/update-run", env)


def test_systemd_ok_needs_systemd_run_and_user_bus(tmp_path):
    (tmp_path / "bus").write_text("")
    assert updaterun.systemd_ok(which=lambda n: "/usr/bin/" + n, runtime_dir=str(tmp_path))
    assert not updaterun.systemd_ok(which=lambda n: None, runtime_dir=str(tmp_path))
    assert not updaterun.systemd_ok(which=lambda n: "/usr/bin/" + n, runtime_dir=str(tmp_path / "none"))


def test_runner_path_author_is_merge_repo_public_is_clone(monkeypatch):
    monkeypatch.setattr(updateinfo, "repo_path", lambda: "/repo")
    monkeypatch.setattr(updateinfo, "install_src", lambda: "/clone")
    assert updaterun.runner_path("author") == "/repo/bin/update-run"
    assert updaterun.runner_path("public") == "/clone/bin/update-run"
    assert updaterun.runner_path("unknown") == ""


# ── 떨어진 HEAD ─────────────────────────────────────────────────────────

def test_public_pinned_detached_head_refuses_and_start_does_not_spawn(_iso, tmp_path, monkeypatch):
    src = _git_repo(tmp_path / "clone")
    assert updaterun.public_pinned(str(src)) == ""
    _sh(src, "tag", "r5")
    _sh(src, "checkout", "-q", "--detach", "r5")
    assert updaterun.public_pinned(str(src)) == "r5"
    _release(_iso, 5)
    _install_json(tmp_path, src, 5)
    (src / "bin").mkdir()
    (src / "bin" / "update-run").write_text("#!/bin/sh\n")
    monkeypatch.setattr(updaterun, "systemd_ok", lambda: True)
    monkeypatch.setattr(updaterun, "_lock_held", lambda: False)

    def no_spawn(*a, **k):
        raise AssertionError("떨어진 HEAD 에서 실행기를 띄웠다")
    monkeypatch.setattr(updaterun, "spawn_argv", no_spawn)
    monkeypatch.setattr(updaterun, "new_run", no_spawn)
    why = updaterun.precheck()
    assert why == "이 설치는 r5 에 고정돼 있다 — 고정을 풀려면 명령으로"
    assert updaterun.start() == (why, 1)
    assert updaterun.latest() is None                                  # 기록도 만들지 않았다
    # 태그 없는 떨어진 HEAD
    (src / "f").write_text("2", encoding="utf-8")
    _sh(src, "commit", "-q", "-am", "c2")
    assert updaterun.public_pinned(str(src)) == "떨어진 HEAD"


def test_precheck_reasons_in_order(_iso, monkeypatch):
    monkeypatch.setattr(updaterun, "_lock_held", lambda: False)
    monkeypatch.setattr(updaterun, "systemd_ok", lambda: True)
    assert updaterun.precheck() == "이 관제소의 버전을 모른다"
    _mark(_iso, A_FROM)
    monkeypatch.setattr(updateinfo, "repo_path", lambda: "")
    assert updaterun.precheck() == "머지 저장소 자리를 모른다"
    monkeypatch.setattr(updateinfo, "repo_path", lambda: "/nowhere")
    assert updaterun.precheck().startswith("실행기가 없다")
    monkeypatch.setattr(updaterun, "systemd_ok", lambda: False)
    assert "systemd 사용자 유닛이 없어" in updaterun.precheck()
    monkeypatch.setattr(updaterun, "_lock_held", lambda: True)
    assert updaterun.precheck() == "배포가 돌고 있다 — 끝난 뒤 다시 누른다"
    updaterun.new_run("author", "aaaaaaaa", "bbbbbbbb", 1)
    assert updaterun.precheck() == "업데이트가 이미 돌고 있다"


def test_start_records_then_spawns_and_spawn_failure_closes_record(_iso, monkeypatch):
    monkeypatch.setattr(updaterun, "precheck", lambda: "")
    monkeypatch.setattr(updateinfo, "branch", lambda dst=None: {"kind": "author", "team": False, "deploy_dir": str(_iso)})
    monkeypatch.setattr(updaterun, "targets", lambda kind: ("aaaaaaaa", "bbbbbbbb", 3, A_FROM, A_TO))
    monkeypatch.setattr(updateinfo, "repo_path", lambda: "/repo")
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        rec = updaterun.latest()
        assert rec and rec["state"] == "running" and rec["step"] == 1          # 띄우기 전에 기록이 있다
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(updaterun.subprocess, "run", fake_run)
    assert updaterun.start() == ("업데이트를 띄웠다 — 진행은 업데이트 화면에서", 0)
    rec = updaterun.latest()
    assert calls[0][3] == f"--unit=watchdog-update-{rec['id']}" and calls[0][-1] == "author"
    assert (rec["from"], rec["to"], rec["issues"], rec["from_full"], rec["to_full"]) == ("aaaaaaaa", "bbbbbbbb", 3, A_FROM, A_TO)
    os.unlink(updaterun.json_path(rec["id"]))

    monkeypatch.setattr(updaterun.subprocess, "run",
                        lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "x\nFailed to connect to bus\n"))
    msg, rc = updaterun.start()
    rec = updaterun.latest()
    assert rc == 1 and "Failed to connect to bus" in msg
    assert rec["state"] == "failed" and rec["ended"] and rec["why"] == msg and rec["still"] == "same"


def test_targets_public_counts_issues_only_when_notes_cover(_iso, tmp_path, monkeypatch):
    _release(_iso, 5)
    d = tmp_path / "wdhome" / "update"
    d.mkdir(parents=True)
    notes = [{"rel": 7, "merges": [{"issue": 1}, {"issue": 2}]}, {"rel": 6, "merges": [{"issue": 2}, {"issue": 3}]}]
    (d / "check.json").write_text(json.dumps({"latest": 7, "notes": notes, "at": "", "error": "", "ok_at": ""}))
    assert updaterun.targets("public") == ("r5", "r7", 3, 5, 7)
    (d / "check.json").write_text(json.dumps({"latest": 8, "notes": notes, "at": "", "error": "", "ok_at": ""}))
    assert updaterun.targets("public")[2] is None                     # r8 기록이 없다 — 못 센다


# ── 실행 기록 ───────────────────────────────────────────────────────────

def test_record_ids_sort_by_time_and_new_run_is_exclusive():
    t = time.mktime((2026, 12, 11, 10, 0, 0, 0, 0, -1))
    rec = updaterun.new_run("author", "a", "b", 0, now=t)
    assert rec["id"] == "20261211-100000" and rec["state"] == "running" and rec["step"] == 1 and rec["rc"] is None
    with pytest.raises(FileExistsError):
        updaterun.new_run("author", "a", "b", 0, now=t)
    updaterun.new_run("author", "a", "b", 0, now=t + 61)
    assert updaterun.latest()["id"] == "20261211-100101"
    assert updaterun.update("20261211-100000", step=2)["step"] == 2
    assert not [n for n in os.listdir(updaterun.run_dir()) if n.endswith(".tmp")]


def test_prune_keeps_ten_newest_pairs():
    t = time.mktime((2026, 12, 11, 10, 0, 0, 0, 0, -1))
    ids = []
    for i in range(12):
        rec = updaterun.new_run("author", "a", "b", 0, now=t + i)
        open(updaterun.log_path(rec["id"]), "w").write("x\n")
        ids.append(rec["id"])
    updaterun.prune()
    names = sorted(os.listdir(updaterun.run_dir()))
    assert names == sorted([f"run-{i}.json" for i in ids[2:]] + [f"run-{i}.log" for i in ids[2:]])


# ── 저절로 깔기가 쓰는 기록 칸과 읽기(이슈 #20877) ─────────────────────

def _spawnable(dst, monkeypatch):
    """`start` 가 검사를 지나 실행기를 띄우는 데까지 가는 자리 — 진짜 systemd-run 은 돌지 않는다."""
    monkeypatch.setattr(updaterun, "precheck", lambda: "")
    monkeypatch.setattr(updateinfo, "branch", lambda dst_=None: {"kind": "author", "team": False, "deploy_dir": str(dst)})
    monkeypatch.setattr(updaterun, "targets", lambda kind: ("aaaaaaaa", "bbbbbbbb", 3, A_FROM, A_TO))
    monkeypatch.setattr(updateinfo, "repo_path", lambda: "/repo")
    monkeypatch.setattr(updaterun.subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "", ""))


def test_start_by_auto_is_recorded(_iso, monkeypatch):
    _spawnable(_iso, monkeypatch)
    assert updaterun.start(by=updaterun.AUTO)[1] == 0
    rec = updaterun.latest()
    assert rec["by"] == "auto"
    os.unlink(updaterun.json_path(rec["id"]))            # 같은 초의 둘째 기록은 「이미 돌고 있다」가 된다
    assert updaterun.start()[1] == 0
    assert "by" not in updaterun.latest()                # 사람이 누른 것에는 칸이 없다


def _ended(state, age, **fields):
    rec = updaterun.new_run("author", "a", "b", 0, now=time.time() - age)
    return updaterun.update(rec["id"], state=state, ended="x", **fields)


def test_lock_loss_marks_cause(_author, _iso):
    run_id, _repo = _author
    fake, calls = _exec([], 0)
    rec = updaterun.run_steps(run_id, "author", executor=fake, lock=lambda: None, stamp=lambda: None, dst=str(_iso))
    assert (rec["state"], rec["cause"], rec["why"]) == ("failed", updaterun.LOCK, "다른 배포가 돌고 있다") and calls == []
    assert updaterun.read(run_id)["cause"] == "lock"


def test_last_failed_skips_lock_records(monkeypatch):
    monkeypatch.setattr(updaterun, "_lock_held", lambda: False)
    _ended("failed", 900, cause=updaterun.LOCK)
    assert updaterun._last_failed() is False                       # 잠금 기록만
    _ended("failed", 800)
    _ended("failed", 700, cause=updaterun.LOCK)
    assert updaterun._last_failed() is True                        # 실패 뒤의 잠금 기록 — 「다시 시도」가 살아 있다
    _ended("done", 600)
    _ended("failed", 500, cause=updaterun.LOCK)
    assert updaterun._last_failed() is False


def test_history_newest_first_without_running(monkeypatch):
    monkeypatch.setattr(updaterun, "_lock_held", lambda: True)
    assert updaterun.history() == []
    now = time.time()
    dead = updaterun.new_run("author", "a", "b", 0, now=now - 900)       # 끝을 못 적고 죽었다 — 뒤에 새 기록이 있다
    done = _ended("done", 800)
    failed = _ended("failed", 700)
    updaterun.new_run("author", "a", "b", 0, now=now)                    # 도는 중
    got = updaterun.history()
    assert [r["id"] for r in got] == [failed["id"], done["id"], dead["id"]]
    assert (got[-1]["state"], got[-1]["why"]) == ("failed", updaterun.DEAD_WHY)
    assert [r["id"] for r in updaterun.history(1)] == [failed["id"]]


def test_history_reads_dead_newest_record_as_failure(monkeypatch):
    monkeypatch.setattr(updaterun, "_lock_held", lambda: False)
    rec = updaterun.new_run("author", "a", "b", 0, now=time.time() - updaterun.START_GRACE_S - 5)
    assert [(r["id"], r["state"]) for r in updaterun.history()] == [(rec["id"], "failed")]


def test_fixed_why_says_pinned_and_ignores_the_deploy_lock(_iso, tmp_path, monkeypatch):
    src = _git_repo(tmp_path / "clone")
    _release(_iso, 10)
    _install_json(tmp_path, src, 10)
    (src / "bin").mkdir()
    (src / "bin" / "update-run").write_text("#!/bin/sh\n")
    monkeypatch.setattr(updaterun, "systemd_ok", lambda: True)
    monkeypatch.setattr(updaterun, "_lock_held", lambda: True)
    assert updaterun.fixed_why() == ""
    assert updaterun.precheck() == "배포가 돌고 있다 — 끝난 뒤 다시 누른다"
    _sh(src, "tag", "r10")
    _sh(src, "checkout", "-q", "--detach", "r10")
    assert updaterun.fixed_why() == "이 설치는 r10 에 고정돼 있다 — 고정을 풀려면 명령으로"


def test_running_young_ended_and_old_records():
    now = time.time()
    rec = updaterun.new_run("author", "a", "b", 0, now=now)
    assert updaterun.running(lock_held=False, now=now + 10)                # 어린 기록 — 락을 아직 못 쥐었어도 도는 중
    assert not updaterun.running(lock_held=False, now=now + updaterun.START_GRACE_S + 5)   # 오래됐고 락도 풀렸다
    assert updaterun.running(lock_held=True, now=now + 600)                # 락을 쥐고 있다
    # 유닛 상한을 넘긴 기록 — 그 뒤의 락은 다른 배포의 것이다(죽은 실행기의 기록을 진행으로 그리지 않는다, 리뷰 Important 2)
    assert not updaterun.running(lock_held=True, now=now + updaterun.STALE_S + 1)
    assert updaterun.auto_deploying(lock_held=True, now=now + updaterun.STALE_S + 1)
    updaterun.update(rec["id"], state="done", ended="x")
    assert not updaterun.running(lock_held=True, now=now + 10)


def test_settled_reads_dead_runner_record_as_partial_failure_without_writing():
    now = time.time()
    rec = updaterun.new_run("author", "a", "b", 0, now=now)
    assert updaterun.settled(rec, lock_held=False, now=now + 10) is rec          # 아직 도는 중 — 그대로
    dead = updaterun.settled(rec, lock_held=False, now=now + updaterun.START_GRACE_S + 5)
    assert (dead["state"], dead["still"], dead["why"], dead["ended"]) == ("failed", "partial", updaterun.DEAD_WHY, rec["started"])
    assert updaterun.read(rec["id"])["state"] == "running"                         # 읽는 길은 파일을 쓰지 않는다
    stale = updaterun.settled(rec, lock_held=True, now=now + updaterun.STALE_S + 1)
    assert stale["state"] == "failed"
    done = updaterun.update(rec["id"], state="done", ended="x")
    assert updaterun.settled(done, lock_held=False, now=now + 9999) is done
    assert updaterun.settled(None) is None


def test_prune_takes_old_tmp_files_only():
    updaterun.new_run("author", "a", "b", 0)
    d = updaterun.run_dir()
    old, young = os.path.join(d, ".run-x.1.2.tmp"), os.path.join(d, ".run-y.1.2.tmp")
    for p in (old, young):
        open(p, "w").close()
    os.utime(old, (time.time() - 7200, time.time() - 7200))
    updaterun.prune()
    assert not os.path.exists(old) and os.path.exists(young)


def test_auto_deploying_is_lock_without_our_running_record():
    assert updaterun.auto_deploying(lock_held=True)
    assert not updaterun.auto_deploying(lock_held=False)
    updaterun.new_run("author", "a", "b", 0)
    assert not updaterun.auto_deploying(lock_held=True)


def test_reply_and_log_tail(monkeypatch):
    monkeypatch.setattr(updaterun, "_lock_held", lambda: False)
    assert updaterun.reply(with_log=True) == {"run": None, "running": False, "auto": False, "log": []}
    rec = updaterun.new_run("author", "a", "b", 0)
    with open(updaterun.log_path(rec["id"]), "w", encoding="utf-8") as f:
        f.write("".join(f"줄 {i}\n" for i in range(50)))
    got = updaterun.reply(with_log=True)
    assert got["run"]["id"] == rec["id"] and got["running"] and not got["auto"]
    assert len(got["log"]) == updaterun.LOG_TAIL and got["log"][-1] == "줄 49"
    assert "log" not in updaterun.reply()


def test_last_error_line_picks_last_stderr_of_last_command():
    text = "\n".join(["$ git pull", "! From x", "= rc 0", "$ bin/deploy-console", "copy", "! 경고 하나", "! 실패: 헬스 게이트",
                      "", "= rc 1"])
    assert updaterun.last_error_line(text) == "실패: 헬스 게이트"
    assert updaterun.last_error_line("$ x\nok\n= rc 1") == ""
    assert updaterun.last_error_line("") == ""


# ── 판정 ────────────────────────────────────────────────────────────────

def test_judge_needs_rc_and_compares_with_target(_iso):
    with pytest.raises(ValueError):
        updaterun.judge({"kind": "author", "rc": None, "to_full": A_TO}, str(_iso))
    _mark(_iso, A_FROM)
    assert updaterun.judge({"kind": "author", "rc": 1, "to_full": A_TO}, str(_iso)) == ("failed", "")
    assert updaterun.judge({"kind": "author", "rc": 0, "to_full": A_TO}, str(_iso)) == ("failed", "다시 잰 버전이 목표와 다르다")
    _mark(_iso, A_TO)
    assert updaterun.judge({"kind": "author", "rc": 0, "to_full": A_TO}, str(_iso)) == ("done", "")
    _release(_iso, 7)
    assert updaterun.judge({"kind": "public", "rc": 0, "to_full": 7}, str(_iso)) == ("done", "")


def test_still_after_fail_author_same_and_partial(_iso):
    _mark(_iso, A_FROM)
    assert updaterun.still_after_fail("author", str(_iso), A_FROM) == "same"
    (_iso / "DEPLOYED_FROM.pending").write_text("")
    assert updaterun.still_after_fail("author", str(_iso), A_FROM) == "partial"
    os.unlink(_iso / "DEPLOYED_FROM.pending")
    _mark(_iso, A_TO)
    assert updaterun.still_after_fail("author", str(_iso), A_FROM) == "partial"


def test_still_after_fail_public_same_and_partial(_iso, tmp_path):
    _install_json(tmp_path, tmp_path / "clone", 5)
    _release(_iso, 5)
    assert updaterun.still_after_fail("public", str(_iso), 5) == "same"
    _release(_iso, 6)                                                 # 사본이 바뀌었는데 install.json 은 옛 번호
    assert updaterun.still_after_fail("public", str(_iso), 5) == "partial"
    os.unlink(tmp_path / "wdhome" / "install.json")
    _release(_iso, 5)
    assert updaterun.still_after_fail("public", str(_iso), 5) == "partial"   # 못 쟀으면 안심을 주지 않는다


# ── 실행기 몸통(가짜 executor) ──────────────────────────────────────────

@pytest.fixture
def _author(_iso, tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _mark(_iso, A_FROM)
    monkeypatch.setattr(updateinfo, "repo_path", lambda: str(repo))
    monkeypatch.setattr(updaterun, "_main_head", lambda r: A_TO)
    rec = updaterun.new_run("author", A_FROM[:8], "", 2, frm_full=A_FROM, to_full=None)
    return rec["id"], repo


def _exec(lines, rc, after=None):
    calls = []

    def fake(argv, cwd, timeout, on_line):
        calls.append((argv, cwd))
        for stream, ln in lines:
            on_line(stream, ln)
        if after:
            after()
        return rc
    return fake, calls


def test_run_steps_author_order_with_marker_and_rc_before_judge(_author, _iso, monkeypatch):
    run_id, repo = _author
    seen = _spy_updates(monkeypatch)
    stamps, lock = [], _Lock()
    fake, calls = _exec([("out", "복사"), ("out", "UPDATE-STEP restart"), ("out", "헬스 확인")], 0,
                        after=lambda: _mark(_iso, A_TO))
    rec = updaterun.run_steps(run_id, "author", executor=fake, lock=lambda: lock, stamp=lambda: stamps.append(1),
                              dst=str(_iso))
    assert calls == [([str(repo / "bin" / "deploy-console")], str(repo))]
    assert [f["step"] for f, _r in seen if "step" in f] == [2, 3, 4]
    i_rc = next(i for i, (f, _r) in enumerate(seen) if "rc" in f)
    i_state = next(i for i, (f, _r) in enumerate(seen) if "state" in f)
    assert i_rc < i_state and seen[i_rc][1]["state"] == "running"          # rc 를 적을 때는 아직 판정 전
    assert rec["state"] == "done" and rec["rc"] == 0 and rec["ended"] and rec["to"] == A_TO[:8] and rec["to_full"] == A_TO
    assert stamps == [1] and lock.closed
    log = open(updaterun.log_path(run_id), encoding="utf-8").read()
    assert "UPDATE-STEP restart" in log and log.index("# 단계 2") < log.index("# 단계 4")


def test_run_steps_without_marker_goes_from_install_to_check(_author, _iso, monkeypatch):
    run_id, _repo = _author
    seen = _spy_updates(monkeypatch)
    fake, _calls = _exec([("out", "복사")], 0, after=lambda: _mark(_iso, A_TO))
    rec = updaterun.run_steps(run_id, "author", executor=fake, lock=_Lock, stamp=lambda: None, dst=str(_iso))
    assert [f["step"] for f, _r in seen if "step" in f] == [2, 4] and rec["state"] == "done"


def test_run_steps_failure_takes_last_stderr_and_still(_author, _iso, monkeypatch):
    run_id, _repo = _author
    stamps = []
    fake, _calls = _exec([("out", "복사"), ("err", "경고"), ("err", "실패: 헬스 게이트")], 1)
    rec = updaterun.run_steps(run_id, "author", executor=fake, lock=_Lock, stamp=lambda: stamps.append(1), dst=str(_iso))
    # 설치 명령이 rc ≠ 0 이면 멈춘 단계는 설치(2)다 — 확인(4)으로 옮기지 않는다(판단 12, 시안 「설치 단계에서 멈췄다」)
    assert (rec["state"], rec["rc"], rec["step"], rec["why"], rec["still"]) == ("failed", 1, 2, "실패: 헬스 게이트", "same")
    assert stamps == []


def test_run_steps_partial_when_pending_mark_left(_author, _iso):
    run_id, _repo = _author
    fake, _calls = _exec([("out", "UPDATE-STEP restart")], 1,
                         after=lambda: (_iso / "DEPLOYED_FROM.pending").write_text(""))
    rec = updaterun.run_steps(run_id, "author", executor=fake, lock=_Lock, stamp=lambda: None, dst=str(_iso))
    # 표식을 본 뒤 rc ≠ 0 — 멈춘 단계는 다시 켜기(3)다
    assert rec["state"] == "failed" and rec["step"] == 3 and rec["rc"] == 1 and rec["still"] == "partial" and rec["why"] == ""


def test_run_steps_rc0_but_version_differs_fails(_author, _iso):
    run_id, _repo = _author
    fake, _calls = _exec([], 0)
    rec = updaterun.run_steps(run_id, "author", executor=fake, lock=_Lock, stamp=lambda: None, dst=str(_iso))
    assert rec["state"] == "failed" and rec["why"] == "다시 잰 버전이 목표와 다르다" and rec["still"] == "same"


def test_run_steps_lock_busy_and_exception_never_leave_running(_author, _iso):
    run_id, _repo = _author
    fake, calls = _exec([], 0)
    rec = updaterun.run_steps(run_id, "author", executor=fake, lock=lambda: None, stamp=lambda: None, dst=str(_iso))
    assert (rec["state"], rec["step"], rec["why"]) == ("failed", 1, "다른 배포가 돌고 있다") and calls == []
    assert rec["ended"]

    def boom(*a):
        raise OSError("못 띄웠다")
    updaterun.update(run_id, state="running", ended="", why="")
    rec = updaterun.run_steps(run_id, "author", executor=boom, lock=_Lock, stamp=lambda: None, dst=str(_iso))
    assert rec["state"] == "failed" and "못 띄웠다" in rec["why"] and rec["ended"]


def test_run_steps_public_pulls_then_installs_and_judges_new_number(_iso, tmp_path, monkeypatch):
    src = _git_repo(tmp_path / "clone")
    _release(_iso, 5)
    _install_json(tmp_path, src, 5)
    rec = updaterun.new_run("public", "r5", "r6", None, frm_full=5, to_full=6)
    fake_calls = []

    def fake(argv, cwd, timeout, on_line):
        fake_calls.append(argv)
        if argv[:2] == ["git", "-C"]:
            on_line("err", "From origin")
            _release(src, 7)                               # 받는 새 클론 나무 — 목표는 받은 뒤 다시 잰다
            return 0
        on_line("out", "UPDATE-STEP restart")
        _release(_iso, 7)
        return 0
    rec = updaterun.run_steps(rec["id"], "public", executor=fake, lock=_Lock, stamp=lambda: None, dst=str(_iso))
    assert fake_calls == [["git", "-C", str(src), "pull", "--ff-only"], [str(src / "bin" / "install"), "--update"]]
    assert rec["state"] == "done" and rec["to"] == "r7" and rec["to_full"] == 7


def _tag_release(src, n):
    _release(src, n)
    _sh(src, "add", "release.json")
    _sh(src, "commit", "-q", "-m", f"관제소 발행 r{n} — watchdog {'c' * 8}")
    _sh(src, "tag", f"r{n}")


def test_run_steps_public_success_raises_check_latest_to_received(_iso, tmp_path):
    """#20428 — 확인 기록이 r6 인데 받는 사이 r7 이 나왔다: 끝나면 check.json 최신은 받은 번호 이상, 확인 창 목표는 planned 로 남는다."""
    src = _git_repo(tmp_path / "clone")
    _tag_release(src, 5)
    _release(_iso, 5)
    _install_json(tmp_path, src, 5)
    old = "2026-12-15T08:00:00+09:00"
    updateinfo._write_check({"latest": 6, "notes": None, "at": old, "error": "", "ok_at": old})
    rec = updaterun.new_run("public", "r5", "r6", 1, frm_full=5, to_full=6)

    def fake(argv, cwd, timeout, on_line):
        if argv[:2] == ["git", "-C"]:
            _tag_release(src, 6)
            _tag_release(src, 7)                           # 확인 뒤 새 발행 — 받는 것은 r7
            return 0
        _release(_iso, 7)
        return 0
    rec = updaterun.run_steps(rec["id"], "public", executor=fake, lock=_Lock, stamp=lambda: None, dst=str(_iso))
    chk = updateinfo.read_check()
    assert rec["state"] == "done" and rec["to_full"] == 7 and rec["planned"] == "r6"
    assert chk["latest"] >= rec["to_full"] and chk["at"] != old and chk["error"] == ""
    assert rec["issues"] is None                           # 받은 범위 기록을 못 읽었다 — 확인 창의 1건을 그대로 두지 않는다


def test_run_steps_public_same_target_keeps_issues_and_no_planned(_iso, tmp_path):
    src = _git_repo(tmp_path / "clone")
    _release(_iso, 5)
    _install_json(tmp_path, src, 5)
    rec = updaterun.new_run("public", "r5", "r6", 3, frm_full=5, to_full=6)

    def fake(argv, cwd, timeout, on_line):
        if argv[:2] == ["git", "-C"]:
            _release(src, 6)
            return 0
        _release(_iso, 6)
        return 0
    rec = updaterun.run_steps(rec["id"], "public", executor=fake, lock=_Lock, stamp=lambda: None, dst=str(_iso))
    assert rec["state"] == "done" and "planned" not in rec and rec["issues"] == 3
    assert updateinfo.read_check()["latest"] == 6          # 태그가 없어도 받은 번호까지는 올린다


def test_run_steps_public_pull_failure_is_step1_same(_iso, tmp_path):
    src = _git_repo(tmp_path / "clone")
    _release(_iso, 5)
    _install_json(tmp_path, src, 5)
    rec = updaterun.new_run("public", "r5", "r6", None, frm_full=5, to_full=6)
    fake, calls = _exec([("err", "fatal: Not possible to fast-forward, aborting.")], 128)
    rec = updaterun.run_steps(rec["id"], "public", executor=fake, lock=_Lock, stamp=lambda: None, dst=str(_iso))
    assert (rec["state"], rec["step"], rec["rc"], rec["still"]) == ("failed", 1, 128, "same")
    assert rec["why"] == "fatal: Not possible to fast-forward, aborting." and len(calls) == 1


def test_execute_streams_both_streams_and_times_out():
    got = []
    rc = updaterun.execute([sys.executable, "-c", "import sys; print('a'); print('b', file=sys.stderr); sys.exit(3)"],
                           None, 30, lambda s, ln: got.append((s, ln)))
    assert rc == 3 and sorted(got) == [("err", "b"), ("out", "a")]
    got.clear()
    rc = updaterun.execute([sys.executable, "-c", "import time; time.sleep(30)"], None, 1, lambda s, ln: got.append((s, ln)))
    assert rc == 124 and got and got[-1][0] == "err"


# ── bin/update-run ──────────────────────────────────────────────────────

def _load_cli():
    path = os.path.join(WD, "bin", "update-run")
    loader = importlib.machinery.SourceFileLoader("update_run_cli", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("update_run_cli", loader))
    loader.exec_module(mod)
    return mod


def test_cli_maps_record_state_to_rc(monkeypatch):
    cli = _load_cli()
    assert os.access(os.path.join(WD, "bin", "update-run"), os.X_OK)
    monkeypatch.setattr(updaterun, "run_steps", lambda run_id, kind: {"state": "done"})
    assert cli.main(["--run", "20261211-100000", "--kind", "author"]) == 0
    monkeypatch.setattr(updaterun, "run_steps", lambda run_id, kind: {"state": "failed"})
    assert cli.main(["--run", "20261211-100000", "--kind", "public"]) == 1
    with pytest.raises(SystemExit) as e:
        cli.main(["--run", "x", "--kind", "other"])
    assert e.value.code == 2


# ── 팀 갈래(이슈 #20574) — 받기는 팀 버전 맞추기, 설치에 번호를 알린다 ──────────────────────

_GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def _g(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env={**env, **_GIT_ENV}, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


class _Repos:
    """작업 저장소 → 로컬 bare origin → 클론. 발행 r1·r2 가 있고 클론은 r1 태그 위의 떨어진 HEAD 다(팀 클론의 꼴)."""

    def __init__(self, tmp):
        self.work, self.origin, self.clone = tmp / "work", tmp / "origin.git", tmp / "clone"
        self.work.mkdir()
        _g(self.work, "init", "-q", "-b", "main")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True, capture_output=True)
        _g(self.work, "remote", "add", "origin", str(self.origin))
        self.sha = {}
        self.publish(1)
        self.publish(2)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.clone)], check=True, capture_output=True)
        _g(self.clone, "checkout", "-q", "--detach", "r1")
        (self.clone / "bin").mkdir()
        (self.clone / "bin" / "update-run").write_text("#!/bin/sh\n")           # 추적 안 하는 파일 — 깨끗한 클론이다

    def publish(self, n, *, number=None):
        (self.work / "release.json").write_text(json.dumps({"number": n if number is None else number, "compat": 1}))
        _g(self.work, "add", "-A")
        _g(self.work, "commit", "-q", "--allow-empty", "-m", f"관제소 발행 r{n}")
        _g(self.work, "tag", "-a", f"r{n}", "-m", f"r{n}")
        _g(self.work, "push", "-q", "origin", "main", f"refs/tags/r{n}")
        self.sha[n] = _g(self.work, "rev-parse", "HEAD")
        return self.sha[n]

    def head(self):
        return _g(self.clone, "rev-parse", "HEAD")


@pytest.fixture
def team(_iso, tmp_path, monkeypatch):
    """r1 을 깐 팀 관제소 — 배포 사본(r1), 설치 기록(`channel` team), 로컬 origin 의 클론, `teamapi.call` 대역(`box["answer"]`)."""
    import teamapi
    repos = _Repos(tmp_path)
    _release(_iso, 1)
    home = tmp_path / "wdhome"
    home.mkdir(exist_ok=True)
    (home / "install.json").write_text(json.dumps({"src": str(repos.clone), "release": "1.1", "channel": "team", "at": "x"}),
                                       encoding="utf-8")
    box = {"answer": None, "calls": 0}

    def call(method, path, **kw):
        box["calls"] += 1
        if isinstance(box["answer"], Exception):
            raise box["answer"]
        return box["answer"]
    monkeypatch.setattr(teamapi, "call", call)
    monkeypatch.setattr(updaterun, "_link_state", lambda: "ok")
    monkeypatch.setattr(updaterun, "systemd_ok", lambda: True)
    monkeypatch.setattr(updaterun, "_lock_held", lambda: False)
    box["repos"] = repos
    return box


def _says(release, commit=None, own=None):
    return (200, {"login": "alice", "install": {"release": release, "commit": commit, "own": own or release}},
            {"x-watchdog-server-version": f"1.{release}"})


def _new_team_run(*, retry=False, to=("r2", 2), frm=("r1", 1), now=None):
    return updaterun.new_run("public", frm[0], to[0], None, frm_full=frm[1], to_full=to[1], channel="team", retry=retry, now=now)


def _failed_before():
    rec = updaterun.new_run("public", "r1", "r2", None, frm_full=1, to_full=2, now=time.time() - 100)
    updaterun.update(rec["id"], state="failed", ended="2026-12-21T10:00:00+09:00", why="x")


def test_team_precheck_lets_a_takeable_version_through_and_ignores_the_pinned_head(team):
    repos = team["repos"]
    assert updaterun.public_pinned(str(repos.clone)) == "r1"               # 팀 클론은 늘 태그 위에 서 있다
    team["answer"] = _says(2, repos.sha[2])
    updateinfo.check_now(wait=True)
    assert updaterun.precheck() == ""                                      # 공개 갈래였다면 「r1 에 고정」으로 막혔다


def test_fixed_why_ignores_the_team_pinned_head(team):
    _says(2)
    assert updaterun.fixed_why() == ""


@pytest.mark.parametrize("answer, why", [
    ((401, {"error": "bad_token"}, {}), "팀 연결이 끊겼다 — 포털에서 설치 명령을 새로 받는다"),
    ((200, {"login": "a", "install": None}, {"x-watchdog-server-version": "1.0"}), "팀 버전을 아직 모른다"),
])
def test_team_precheck_token_and_unknown(team, answer, why):
    team["answer"] = answer
    updateinfo.check_now(wait=True)
    assert updaterun.precheck().startswith(why)


def test_team_precheck_cannot_take_says_why_in_one_sentence(team):
    repos = team["repos"]
    team["answer"] = _says(2, "f" * 40)                                    # 서버가 말한 커밋이 공개 저장소의 r2 와 다르다
    updateinfo.check_now(wait=True)
    why = updaterun.precheck()
    assert "팀 버전 r2 을 받지 않는다" in why and "\n" not in why
    team["answer"] = _says(2, repos.sha[2])
    _g(repos.clone, "remote", "set-url", "origin", str(repos.origin) + ".gone")
    updateinfo.check_now(wait=True)
    why = updaterun.precheck()
    assert why.startswith("팀 버전 r2 을 아직 받을 수 없다") and "다시 친다" not in why


def test_team_precheck_same_passes_only_on_retry_and_ahead_never(team, _iso):
    repos = team["repos"]
    team["answer"] = _says(1, repos.sha[1])
    updateinfo.check_now(wait=True)
    assert updaterun.precheck() == "이 관제소가 이미 팀 버전 r1 이다 — 받을 것이 없다"
    _failed_before()
    assert updaterun.precheck() == ""                                      # 앞 기록이 실패 — 같은 버전을 다시 깐다
    _release(_iso, 3)                                                      # 이 관제소가 팀 버전보다 새것
    assert updaterun.precheck() == "이 관제소 r3 이 팀 버전 r1 보다 새것이라 낮추지 않는다"


def test_team_precheck_blocked_link_is_judged_again_without_the_link(team, monkeypatch):
    repos = team["repos"]
    team["answer"] = _says(2, repos.sha[2])
    updateinfo.check_now(wait=True)
    monkeypatch.setattr(updaterun, "_link_state", lambda: "blocked")
    assert updaterun.precheck() == ""                                      # 막힘을 푸는 길이 이 업데이트다
    team["answer"] = _says(2, "f" * 40)
    updateinfo.check_now(wait=True)
    assert "받지 않는다" in updaterun.precheck()


def test_start_records_channel_and_retry(team, monkeypatch):
    repos = team["repos"]
    team["answer"] = _says(2, repos.sha[2])
    updateinfo.check_now(wait=True)
    monkeypatch.setattr(updaterun.subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "", ""))
    assert updaterun.start()[1] == 0
    rec = updaterun.latest()
    assert (rec["kind"], rec["channel"], rec["retry"], rec["to"], rec["to_full"]) == ("public", "team", False, "r2", 2)
    updaterun.update(rec["id"], state="failed", ended="2026-12-21T10:00:00+09:00", why="x")
    time.sleep(1.1)                                                        # 기록 id 는 초 단위다
    assert updaterun.start()[1] == 0
    assert updaterun.latest()["retry"] is True
    assert updaterun.latest()["id"] != rec["id"]


def test_start_records_empty_channel_for_author_and_public_for_public(_iso, monkeypatch):
    monkeypatch.setattr(updaterun, "precheck", lambda: "")
    monkeypatch.setattr(updaterun, "targets", lambda kind: ("a", "b", None, None, None))
    monkeypatch.setattr(updaterun.subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "", ""))
    for kind, channel in (("author", ""), ("public", "public")):
        monkeypatch.setattr(updateinfo, "branch", lambda dst=None, k=kind, c=channel: {"kind": k, "channel": c, "deploy_dir": ""})
        monkeypatch.setattr(updateinfo, "repo_path", lambda: "/repo")
        monkeypatch.setattr(updateinfo, "install_src", lambda: "/clone")
        assert updaterun.start()[1] == 0
        rec = updaterun.latest()
        assert (rec["kind"], rec["channel"], rec["retry"]) == (kind, channel, False)
        os.unlink(updaterun.json_path(rec["id"]))


def _team_run(team, _iso, rec, installed_to=None, lines=()):
    """팀 갈래의 실행기 한 번 → `(기록, 설치 명령 호출들, 설치 때 클론의 HEAD)`. 가짜 설치는 `installed_to` 로 배포 사본의 번호를 바꾼다."""
    repos, seen = team["repos"], []

    def fake(argv, cwd, timeout, on_line):
        seen.append((argv, cwd, repos.head()))
        for ln in lines:
            on_line("out", ln)
        if installed_to is not None:
            _release(_iso, installed_to)
        return 0
    out = updaterun.run_steps(rec["id"], "public", executor=fake, lock=_Lock, stamp=lambda: None, dst=str(_iso))
    return out, seen


def test_team_run_moves_the_clone_then_installs_with_the_taken_number(team, _iso):
    repos = team["repos"]
    team["answer"] = _says(2, repos.sha[2])
    out, seen = _team_run(team, _iso, _new_team_run(), installed_to=2, lines=["UPDATE-STEP restart"])
    assert out["state"] == "done" and out["to"] == "r2" and out["to_full"] == 2 and "planned" not in out
    assert [(a, c) for a, c, _h in seen] == [(["env", "WD_UPDATE_TAKEN=2", str(repos.clone / "bin" / "install"), "--update"],
                                              str(repos.clone))]
    assert seen[0][2] == repos.sha[2] and repos.head() == repos.sha[2]       # 설치가 돌 때 클론은 이미 팀 버전 위다
    log = "\n".join(updaterun.log_tail(out["id"]))
    assert "$ git" not in log                                                # 공개 갈래의 git pull 은 없다
    assert f"클론 전: {repos.sha[1]}" in log and f"클론 후: r2 {repos.sha[2]}" in log


def test_team_run_takes_the_new_version_not_the_confirmed_one(team, _iso):
    """확인 창이 r2 를 보였는데 받기에서 다시 물으니 r3 다 — 새로 물은 것을 받고 확인 창의 목표는 planned 로 남는다."""
    repos = team["repos"]
    team["answer"] = _says(3, repos.publish(3))
    out, seen = _team_run(team, _iso, _new_team_run(), installed_to=3)
    assert out["state"] == "done" and (out["to"], out["to_full"], out["planned"]) == ("r3", 3, "r2")
    assert seen[0][0][1] == "WD_UPDATE_TAKEN=3" and repos.head() == repos.sha[3]


@pytest.mark.parametrize("make_answer, why, cause", [
    (lambda r: (401, {"error": "bad_token"}, {}), "팀 연결이 끊겼다", ""),
    (lambda r: (0, {"message": "timed out"}, {}), "팀 서버에 닿지 못했다 — 팀 서버가 제때 답하지 않았다", ""),
    (lambda r: (200, {"login": "a", "install": None}, {"x-watchdog-server-version": "1.0"}), "팀 서버가 팀 버전을 말하지 않았다", ""),
    (lambda r: _says(2, "f" * 40), "팀 버전 r2 을 받지 않는다", "mismatch"),
    (lambda r: _says(7, "a" * 40), "팀 버전 r7 을 받을 수 없다 — 공개 저장소에 그 발행이 없다", ""),
])
def test_team_run_failures_leave_the_clone_and_install_untouched(team, _iso, make_answer, why, cause):
    repos = team["repos"]
    team["answer"] = make_answer(repos)
    out, seen = _team_run(team, _iso, _new_team_run())
    assert seen == [] and out["state"] == "failed" and out["step"] == 1 and out["why"].startswith(why), out
    assert out.get("cause", "") == cause and out["still"] == "same"
    assert repos.head() == repos.sha[1] and "다시 친다" not in out["why"]


def test_team_run_cannot_reach_the_public_repo_is_a_failure_with_the_reason(team, _iso):
    repos = team["repos"]
    team["answer"] = _says(2, repos.sha[2])
    _g(repos.clone, "remote", "set-url", "origin", str(repos.origin) + ".gone")
    out, seen = _team_run(team, _iso, _new_team_run())
    assert seen == [] and out["state"] == "failed" and out["why"].startswith("팀 버전 r2 을 아직 받을 수 없다")
    assert repos.head() == repos.sha[1]


def test_team_run_never_lowers_and_same_version_needs_retry(team, _iso):
    repos = team["repos"]
    _release(_iso, 2)
    team["answer"] = _says(1, repos.sha[1])
    out, seen = _team_run(team, _iso, _new_team_run(frm=("r2", 2), to=("r1", 1), retry=True))
    assert seen == [] and out["why"] == "깔려 있는 r2 이 팀 버전 r1 보다 새것이라 낮추지 않는다"     # 다시 시도여도 낮추지 않는다
    _release(_iso, 1)
    out, seen = _team_run(team, _iso, _new_team_run(frm=("r1", 1), to=("r1", 1), now=time.time() + 5))
    assert seen == [] and out["why"] == "이 관제소가 이미 팀 버전 r1 이다 — 받을 것이 없다"
    out, seen = _team_run(team, _iso, _new_team_run(frm=("r1", 1), to=("r1", 1), retry=True, now=time.time() + 10), installed_to=1)
    assert len(seen) == 1 and seen[0][0][1] == "WD_UPDATE_TAKEN=1" and out["state"] == "done"      # 다시 시도 — 이어 간다


def test_team_run_retry_of_the_same_version_still_compares_the_commit(team, _iso):
    """같은 버전을 다시 깔 때는 확인이 견주지 않는다 — `take` 가 받은 서버 커밋이 하나뿐인 대조다."""
    _release(_iso, 1)
    team["answer"] = _says(1, "f" * 40)
    out, seen = _team_run(team, _iso, _new_team_run(frm=("r1", 1), to=("r1", 1), retry=True))
    assert seen == [] and out["state"] == "failed" and out["cause"] == "mismatch"


def test_team_run_move_failures_roll_back_and_say_retry(team, _iso):
    repos = team["repos"]
    # 고친 파일이 있는 클론은 옮기지 않는다
    (repos.clone / "release.json").write_text("{}")
    team["answer"] = _says(2, repos.sha[2])
    out, seen = _team_run(team, _iso, _new_team_run())
    assert seen == [] and out["state"] == "failed" and "고친 파일이 있어" in out["why"]
    assert "같은 명령을 다시 친다" not in out["why"] and out["why"].endswith("다시 시도한다") and out.get("cause", "") == ""
    _g(repos.clone, "checkout", "-q", "--", "release.json")
    # 태그의 release.json 번호가 어긋나면 옮겼다가 옛 자리로 되돌린다
    sha3 = repos.publish(3, number=9)
    team["answer"] = _says(3, sha3)
    out, seen = _team_run(team, _iso, _new_team_run(now=time.time() + 5))
    assert seen == [] and out["state"] == "failed" and "되돌렸다" in out["why"] and "다시 시도한다" in out["why"]
    assert repos.head() == repos.sha[1] and updaterun.public_pinned(str(repos.clone)) == "r1"


def test_team_run_stale_check_is_not_taken_for_a_fresh_answer(team, _iso, monkeypatch):
    """다른 확인이 잠금을 쥐고 60초를 넘기면 `check_now` 가 저장값을 낸다 — 시각으로 가려 받지 않는다."""
    repos = team["repos"]
    old = updateinfo.read_check()
    monkeypatch.setattr(updateinfo, "check_now", lambda now=None, wait=False: {
        **old, "latest": 2, "at": "2020-01-01T00:00:00+09:00", "team": {"server": "ok", "take": "ok", "commit": repos.sha[2]}})
    out, seen = _team_run(team, _iso, _new_team_run())
    assert seen == [] and out["state"] == "failed" and "새로 묻지 못했다" in out["why"] and repos.head() == repos.sha[1]
    assert team["calls"] == 0


def test_public_channel_run_still_pulls(_iso, tmp_path):
    """채널 칸이 없거나 public 인 기록은 지금처럼 git pull 한다(옛 기록·공개 설치)."""
    src = _git_repo(tmp_path / "clone")
    _release(_iso, 5)
    _install_json(tmp_path, src, 5)
    for extra in ({}, {"channel": "public"}):
        rec = updaterun.new_run("public", "r5", "r6", None, frm_full=5, to_full=6, now=time.time() + len(extra) * 5, **extra)
        fake, calls = _exec([], 128)
        out = updaterun.run_steps(rec["id"], "public", executor=fake, lock=_Lock, stamp=lambda: None, dst=str(_iso))
        assert calls[0][0][:4] == ["git", "-C", str(src), "pull"] and out["step"] == 1


def test_auto_run_on_a_branch_without_the_release_stops_before_installing(_iso, tmp_path):
    """클론이 다른 가지를 따르면 pull 은 0 인데 새 발행이 안 온다 — 저절로 띄운 것이 「끝남」이 되면 밤마다 되풀이한다."""
    pub = _git_repo(tmp_path / "pub")
    _tag_release(pub, 5)
    _sh(pub, "branch", "mine")
    _tag_release(pub, 7)
    src = tmp_path / "clone"
    _sh(tmp_path, "clone", "-q", "--branch", "mine", str(pub), str(src))
    _release(_iso, 5)
    _install_json(tmp_path, src, 5)
    ran = []

    def fake(argv, cwd, timeout, on_line):
        ran.append(argv)
        return updaterun.execute(argv, cwd, timeout, on_line) if argv[0] == "git" else 0
    t = time.time()
    rec = updaterun.new_run("public", "r5", "r7", None, frm_full=5, to_full=7, by=updaterun.AUTO, now=t)
    out = updaterun.run_steps(rec["id"], "public", executor=fake, lock=_Lock, stamp=lambda: None, dst=str(_iso))
    assert (out["state"], out["step"], out["still"]) == ("failed", 1, "same") and [a[0] for a in ran] == ["git"]
    assert out["why"] == "클론에 r7 이 없다 — 받은 것이 r5 다" and (out["to"], out["to_full"]) == ("r7", 7)      # 목표가 남아야 그 버전을 막는다
    hand = updaterun.new_run("public", "r5", "r7", None, frm_full=5, to_full=7, now=t + 5)
    out = updaterun.run_steps(hand["id"], "public", executor=fake, lock=_Lock, stamp=lambda: None, dst=str(_iso))
    assert out["state"] == "done" and out["to"] == "r5"             # 사람이 같은 버전을 다시 까는 길은 그대로다


# ── 팀 서버가 안 닿아도 마지막으로 안 팀 버전을 받을 수 있다(결정 2, 장면 `srvoff-new`) ─────────────

_DOWN = (0, {"message": "timed out"}, {})


def _known_then_down(team, release, commit):
    """서버가 한 번 팀 버전을 말한 뒤(저장) 끊긴다 — 다음 확인은 down 이고 앞 값(번호·커밋)을 지킨다."""
    team["answer"] = _says(release, commit)
    updateinfo.check_now(wait=True)
    team["answer"] = _DOWN


def test_team_run_server_down_but_last_known_newer_version_is_taken(team, _iso):
    repos = team["repos"]
    _known_then_down(team, 2, repos.sha[2])
    assert updaterun.precheck() == ""                                      # 장면 srvoff-new — 누를 수 있다
    out, seen = _team_run(team, _iso, _new_team_run(), installed_to=2, lines=["UPDATE-STEP restart"])
    assert out["state"] == "done" and out["to_full"] == 2
    assert [a for a, _c, _h in seen] == [["env", "WD_UPDATE_TAKEN=2", str(repos.clone / "bin" / "install"), "--update"]]
    assert seen[0][2] == repos.sha[2] and repos.head() == repos.sha[2]
    log = "\n".join(updaterun.log_tail(out["id"]))
    assert "팀 서버에 닿지 못했다" in log and "마지막으로 안 팀 버전 r2" in log


def test_team_run_server_down_and_version_never_known_fails_with_the_server_reason(team, _iso):
    team["answer"] = _DOWN
    out, seen = _team_run(team, _iso, _new_team_run())
    assert seen == [] and out["state"] == "failed" and out["why"] == "팀 서버에 닿지 못했다 — 팀 서버가 제때 답하지 않았다"
    assert out["still"] == "same" and team["repos"].head() == team["repos"].sha[1]


def test_team_run_server_down_same_version_goes_on_only_on_retry(team, _iso):
    repos = team["repos"]
    _known_then_down(team, 1, repos.sha[1])
    out, seen = _team_run(team, _iso, _new_team_run(frm=("r1", 1), to=("r1", 1)))
    assert seen == [] and out["why"] == "이 관제소가 이미 팀 버전 r1 이다 — 받을 것이 없다"
    out, seen = _team_run(team, _iso, _new_team_run(frm=("r1", 1), to=("r1", 1), retry=True, now=time.time() + 5), installed_to=1)
    assert out["state"] == "done" and len(seen) == 1 and seen[0][0][1] == "WD_UPDATE_TAKEN=1"


def test_team_run_server_down_never_lowers(team, _iso):
    repos = team["repos"]
    _known_then_down(team, 1, repos.sha[1])
    _release(_iso, 2)
    out, seen = _team_run(team, _iso, _new_team_run(frm=("r2", 2), to=("r1", 1), retry=True))
    assert seen == [] and out["why"] == "깔려 있는 r2 이 팀 버전 r1 보다 새것이라 낮추지 않는다"


def test_team_run_server_down_with_mismatching_stored_commit_fails_as_mismatch(team, _iso):
    repos = team["repos"]
    _known_then_down(team, 2, "f" * 40)                                    # 앞서 서버가 말한 커밋이 공개 저장소의 r2 와 다르다
    out, seen = _team_run(team, _iso, _new_team_run())
    assert seen == [] and out["state"] == "failed" and out["cause"] == "mismatch" and "팀 버전 r2 을 받지 않는다" in out["why"]
    assert repos.head() == repos.sha[1]


def test_team_run_server_down_and_public_repo_down_still_fails(team, _iso):
    repos = team["repos"]
    _known_then_down(team, 2, repos.sha[2])
    _g(repos.clone, "remote", "set-url", "origin", str(repos.origin) + ".gone")
    out, seen = _team_run(team, _iso, _new_team_run())
    assert seen == [] and out["state"] == "failed" and out["why"].startswith("팀 버전 r2 을 아직 받을 수 없다")


def test_team_run_token_stays_a_failure_even_with_a_known_version(team, _iso):
    repos = team["repos"]
    _known_then_down(team, 2, repos.sha[2])
    team["answer"] = (401, {"error": "bad_token"}, {})
    out, seen = _team_run(team, _iso, _new_team_run())
    assert seen == [] and out["why"].startswith("팀 연결이 끊겼다") and repos.head() == repos.sha[1]


def test_link_state_reads_the_real_tracker_setting(tmp_path, monkeypatch):
    """`_link_state` 는 어떤 오류든 ""로 삼키므로, 진짜 임시 트래커 DB 에서 읽어 값이 나오는지 한 번 잰다."""
    import teamver
    import tracker
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t" / "tracker.db"))
    os.makedirs(tmp_path / "t")
    assert updaterun._link_state() == ""                                   # 설정이 없다
    c = tracker.connect()
    try:
        tracker.setting_set(c, teamver.KEY, json.dumps({"state": "blocked", "server": "5.2"}))
    finally:
        c.close()
    assert updaterun._link_state() == "blocked"
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "no" / "such" / "tracker.db"))
    assert updaterun._link_state() == ""                                   # 못 열면 비운다
