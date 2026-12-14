"""팀 콘솔 P2(이슈 #1155) Task 5 — 저장소 선언 작업(`[[jobs]]`·`[[on.merge]]`·`[[on.push]]`)을 배치 행으로.

`repo_jobs` 는 선언 작업 해석과 `command` 일 처리기, `batch` 는 행 동기화·발사·분리 실행을 맡는다.
저장소는 임시 bare 원격 + 클론에 선언을 커밋해 등록하고 묶는다(라이브 DB·체크아웃에 닿지 않는다 —
`tracker.DB_PATH`·`merge_worker.LOCK_PATH` 는 루트 conftest 가 임시로 돌린다)."""
import json
import os
import subprocess
import sys
import textwrap
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import batch  # noqa: E402
import config  # noqa: E402
import merge_worker  # noqa: E402
import repo_jobs  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402
import work  # noqa: E402

# conftest 의 autouse 스텁이 갈아 끼우기 전의 진짜 함수 — 테스트 모듈은 fixture 보다 먼저 import 된다.
_REAL_SPAWN_REPO_JOB = batch._spawn_repo_job

MINIMAL = textwrap.dedent("""\
    schema = 1

    [repo]
    base = "develop"

    [gate]
    cmd = ["bin/t"]
    """)


def _manifest(*tails):
    return MINIMAL + "".join("\n" + textwrap.dedent(t) for t in tails)


NIGHTLY = """\
    [[jobs]]
    key = "nightly"
    name = "야간"
    action = "command"
    run = ["sh", "-c", "echo ran > ran.txt"]
    when = [{ dow = "mon-fri", at = "02:00" }]
    """

AFTER_MERGE = """\
    [[on.merge]]
    key = "after-merge"
    action = "command"
    run = ["true"]
    """


# ------------------------------------------------------------------ git·등록 도우미

def _git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=t", "-c", "user.email=t@t",
         "-C", str(cwd), *args],
        check=True, capture_output=True, text=True)


def _register(conn, tmp_path, text, key="rk"):
    """bare 원격 + 클론에 선언을 커밋하고 저장소를 등록·묶는다. 클론 경로를 돌려준다."""
    origin = tmp_path / f"{key}-origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "develop", str(origin)], check=True)
    clone = tmp_path / f"{key}-clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, capture_output=True)
    _git(clone, "checkout", "-q", "-B", "develop")
    f = clone / repos.DEFAULT_MANIFEST
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    _git(clone, "add", repos.DEFAULT_MANIFEST)
    _git(clone, "commit", "-q", "-m", "manifest")
    _git(clone, "push", "-q", "-u", "origin", "develop")
    repos.add(conn, key, github="o/" + key, base="develop")
    repos.bind(conn, key, "local", str(clone))
    config.repos_reload()
    return clone


def _push_change(clone, text):
    (clone / repos.DEFAULT_MANIFEST).write_text(text, encoding="utf-8")
    _git(clone, "commit", "-q", "-am", "change")
    _git(clone, "push", "-q", "origin", "develop")


def _job(conn, key):
    return next((j for j in tracker.batch_jobs(conn) if j["key"] == key), None)


# ------------------------------------------------------------------ 순수 해석

def test_parse_dow_forms():
    assert repo_jobs.parse_dow("*") == "*"
    assert repo_jobs.parse_dow("daily") == "*"
    assert repo_jobs.parse_dow("weekday") == "0,1,2,3,4"
    assert repo_jobs.parse_dow("weekend") == "5,6"
    assert repo_jobs.parse_dow("mon-fri") == "0,1,2,3,4"
    assert repo_jobs.parse_dow("fri,mon-tue") == "0,1,4"
    assert repo_jobs.parse_dow("sun") == "6"
    assert repo_jobs.parse_dow("tue,tue") == "1"
    for bad in ("mon-", "xyz", "fri-mon", "", ",", "mon,,tue", "0,1", "Monday", None, 3):
        with pytest.raises(ValueError):
            repo_jobs.parse_dow(bad)


def test_job_key_round_trip():
    assert repo_jobs.job_key("rk", "nightly") == "repo.rk.nightly"
    assert repo_jobs.task_key_of("rk", "repo.rk.nightly") == "nightly"
    assert repo_jobs.task_key_of("rk", "repo.other.nightly") == ""
    assert repo_jobs.plugin_ref("zz.zz-check") == ("zz", "zz-check")


def test_tasks_of_triggers():
    text = _manifest(NIGHTLY, AFTER_MERGE, """\
        [[on.push]]
        key = "ci"
        action = "plugin"
        run = "zz.zz-check"

        [[on.push]]
        key = "ci-late"
        action = "session"
        prompt = "확인해라"
        after = 900
        timeout = 30
        """)
    m, err = repos.validate_manifest(text, base="develop")
    assert err == "", err
    tasks = repo_jobs.tasks_of(m)
    assert [(t.trigger, t.key) for t in tasks] == [
        ("schedule", "nightly"), ("merge", "after-merge"), ("push", "ci"), ("push", "ci-late")]
    nightly, merge, ci, late = tasks
    assert nightly.name == "야간" and nightly.action == "command"
    assert nightly.run == ["sh", "-c", "echo ran > ran.txt"]
    assert nightly.when == (("0,1,2,3,4", "02:00"),)
    assert nightly.timeout == 600 and nightly.lock is False and nightly.after is None
    assert merge.name == "after-merge"                    # 이름이 없으면 키
    assert ci.after is None                               # 빠진 after 는 채우지 않는다(결정 6)
    assert ci.run == "zz.zz-check" and ci.prompt == ""
    assert late.after == 900 and late.timeout == 30 and late.prompt == "확인해라"
    assert repo_jobs.find(m, "push", "ci") == ci
    assert repo_jobs.find(m, "schedule", "ci") is None    # 트리거가 다르면 없다


# ------------------------------------------------------------------ 행 동기화

def test_sync_creates_disabled_and_seeds_schedule(conn, tmp_path):
    _register(conn, tmp_path, _manifest(NIGHTLY, AFTER_MERGE))
    # 금요일 03:00 — 오늘 02:00 몫은 이미 지났다. 등록이 곧 발사가 되면 안 되므로 소진한 채 심는다.
    lines = batch.sync_repo_jobs(conn, "2026-10-16T03:00:00")
    assert len(lines) == 2, lines
    nightly = _job(conn, "repo.rk.nightly")
    merge = _job(conn, "repo.rk.after-merge")
    assert nightly["enabled"] == 0 and merge["enabled"] == 0
    assert (nightly["repo_key"], nightly["trigger"]) == ("rk", "schedule")
    assert (merge["repo_key"], merge["trigger"]) == ("rk", "merge")
    assert nightly["catalog_key"] == "" and nightly["name"] == "야간"
    scheds = tracker.batch_schedules(conn, nightly["id"])
    assert [(s["dow"], s["at"], s["last_run"]) for s in scheds] == [
        ("0,1,2,3,4", "02:00", "2026-10-16 02:00")]
    assert tracker.batch_schedules(conn, merge["id"]) == []
    # 두 번째 동기화는 아무것도 하지 않는다 — 스케줄은 화면 소유(결정 3).
    tracker.batch_sched_set(conn, scheds[0]["id"], "5,6", "04:00")
    assert batch.sync_repo_jobs(conn, "2026-10-16T05:00:00") == []
    assert [(s["dow"], s["at"]) for s in tracker.batch_schedules(conn, nightly["id"])] == [("5,6", "04:00")]
    assert len(tracker.batch_jobs_of_repo(conn, "rk")) == 2


def test_fork_repo_does_not_read_inherited_jobs(conn, tmp_path):
    """fork 는 fork 선언(`fork.toml`)만 읽는다 — 같은 클론의 원 저장소 선언 작업은 물려받지 않는다(설계서 2.6)."""
    clone = _register(conn, tmp_path, _manifest(NIGHTLY), key="up")    # 원 저장소 선언(repo.toml, NIGHTLY)
    fork_toml = ".watchdog/fork.toml"
    (clone / fork_toml).write_text(MINIMAL, encoding="utf-8")
    _git(clone, "add", fork_toml)
    _git(clone, "commit", "-q", "-m", "fork manifest")
    _git(clone, "push", "-q", "origin", "develop")
    repos.add(conn, "fk", github="o/fk", base="develop", manifest_path=fork_toml)
    repos.bind(conn, "fk", "local", str(clone))
    config.repos_reload()
    batch.sync_repo_jobs(conn, "2026-10-16T03:00:00")
    assert repos.manifest(conn, "fk") is not None  # fork.toml 을 읽어 검증했다 — 읽기 실패로 빈 목록이 되는 길을 막는다
    assert tracker.batch_jobs_of_repo(conn, "fk") == []
    # 양 상태: 기본 선언 자리를 읽는 `up` 에는 선다 — 위 빈 결과가 그물이 비어서가 아님을 보인다.
    assert _job(conn, "repo.up.nightly") is not None
    assert _job(conn, "repo.fk.nightly") is None


def test_sync_renames_a_row_to_its_declaration(conn, tmp_path):
    """이름은 선언 소유다(이슈 #20121). 사람이 정한 켜짐과 시각은 그대로다."""
    clone = _register(conn, tmp_path, _manifest(NIGHTLY))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    job = _job(conn, "repo.rk.nightly")
    tracker.batch_set_enabled(conn, job["id"], True)
    s, = tracker.batch_schedules(conn, job["id"])
    tracker.batch_sched_set(conn, s["id"], "5,6", "04:00")
    _push_change(clone, _manifest(NIGHTLY).replace('"야간"', '"새 이름"'))
    assert batch.sync_repo_jobs(conn, "2026-10-16T01:10:00") == ["repo.rk.nightly: 이름을 선언대로 바꿨다(야간 → 새 이름)"]
    after = _job(conn, "repo.rk.nightly")
    assert (after["id"], after["name"], after["enabled"]) == (job["id"], "새 이름", 1)
    assert [(x["dow"], x["at"]) for x in tracker.batch_schedules(conn, job["id"])] == [("5,6", "04:00")]
    assert batch.sync_repo_jobs(conn, "2026-10-16T01:20:00") == []


def test_sync_before_slot_leaves_today_open(conn, tmp_path):
    _register(conn, tmp_path, _manifest(NIGHTLY))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    s, = tracker.batch_schedules(conn, _job(conn, "repo.rk.nightly")["id"])
    assert s["last_run"] is None


def test_sync_disables_removed_task(conn, tmp_path):
    clone = _register(conn, tmp_path, _manifest(NIGHTLY, AFTER_MERGE))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    for k in ("repo.rk.nightly", "repo.rk.after-merge"):
        tracker.batch_set_enabled(conn, _job(conn, k)["id"], True)
    _push_change(clone, _manifest(NIGHTLY))
    lines = batch.sync_repo_jobs(conn, "2026-10-16T01:10:00")
    assert any("after-merge" in ln for ln in lines), lines
    assert _job(conn, "repo.rk.after-merge")["enabled"] == 0      # 행은 남고 꺼진다
    assert _job(conn, "repo.rk.nightly")["enabled"] == 1
    assert batch.sync_repo_jobs(conn, "2026-10-16T01:20:00") == []  # 이미 끈 행은 다시 말하지 않는다


def test_deleted_declared_row_comes_back_off_with_declared_times(conn, tmp_path):
    """「잡 삭제」로 지운 저장소 작업 행은 다음 동기화가 꺼진 채 선언 시각으로 다시 세운다 — 카드의 삭제 안내가 이 사실을 말한다
    (`batch.REPO_DELETE_NOTE`, 이슈 #20168). 사람이 바꾼 시각·켜짐은 돌아오지 않는다."""
    _register(conn, tmp_path, _manifest(NIGHTLY))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    job = _job(conn, "repo.rk.nightly")
    tracker.batch_set_enabled(conn, job["id"], True)
    s, = tracker.batch_schedules(conn, job["id"])
    tracker.batch_sched_set(conn, s["id"], "5,6", "04:00")
    assert batch.handle_delete(job["id"], {"token": ["t"], "confirm": ["1"]})[2] == "/batch"
    assert _job(conn, "repo.rk.nightly") is None
    assert batch.sync_repo_jobs(conn, "2026-10-16T01:10:00") == ["repo.rk.nightly: 꺼진 채 만들었다(schedule)"]
    back = _job(conn, "repo.rk.nightly")
    assert back["id"] != job["id"] and back["enabled"] == 0
    assert [(x["dow"], x["at"]) for x in tracker.batch_schedules(conn, back["id"])] == [("0,1,2,3,4", "02:00")]


def test_sync_leaves_rows_when_manifest_broken(conn, tmp_path):
    clone = _register(conn, tmp_path, _manifest(NIGHTLY, AFTER_MERGE))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    jid = _job(conn, "repo.rk.nightly")["id"]
    tracker.batch_set_enabled(conn, jid, True)
    _push_change(clone, MINIMAL + '\n[submit]\ngate = ["x"]\n')
    assert batch.sync_repo_jobs(conn, "2026-10-16T01:10:00") == []
    assert _job(conn, "repo.rk.nightly")["enabled"] == 1          # 지우지도 끄지도 않는다
    assert _job(conn, "repo.rk.after-merge") is not None
    # 발사 때 거절된다(R6) — 슬롯은 태우지 않는다.
    sched, = tracker.batch_schedules(conn, jid)
    ok, detail, consume = batch._launch(_job(conn, "repo.rk.nightly"), sched)
    assert ok is False and consume is False and "rk" in detail


def test_sync_skips_disabled_repo(conn, tmp_path):
    _register(conn, tmp_path, _manifest(NIGHTLY))
    repos.set_enabled(conn, "rk", False)
    assert batch.sync_repo_jobs(conn, "2026-10-16T01:00:00") == []
    assert tracker.batch_jobs_of_repo(conn, "rk") == []


# ------------------------------------------------------------------ 발사·분리 실행

def test_run_due_launches_repo_command_detached(conn, tmp_path, monkeypatch):
    clone = _register(conn, tmp_path, _manifest("""\
        [[jobs]]
        key = "nightly"
        action = "command"
        run = ["sh", "-c", "echo ran > ran.txt"]
        when = [{ at = "02:00" }]
        """))
    # 토요일 01:00 에 등록(오늘 몫은 아직 열려 있다) → 사람이 켠다 → 03:00 tick.
    batch.sync_repo_jobs(conn, "2026-10-17T01:00:00")
    job = _job(conn, "repo.rk.nightly")
    tracker.batch_set_enabled(conn, job["id"], True)
    sid = tracker.batch_schedules(conn, job["id"])[0]["id"]
    spawned = []
    monkeypatch.setattr(batch, "_spawn_repo_job",
                        lambda j, slot, sched_id, tip="", **kw: spawned.append(
                            (j["id"], slot, sched_id, tip, kw)) or True)
    launched, failed = batch.run_due("2026-10-17T03:00:00")
    assert (launched, failed) == (1, 0)
    assert spawned == [(job["id"], "2026-10-17 02:00", sid, "",
                        {"prev": None, "timeout": 600})]
    s, = tracker.batch_schedules(conn, job["id"])
    assert s["last_run"] == "2026-10-17 02:00"                      # 슬롯을 소진했다
    assert not (clone / "ran.txt").exists()                          # tick 안에서 명령을 돌리지 않았다
    run, = tracker.batch_runs(conn, job_id=job["id"])
    assert run["ok"] == 1 and "분리 실행" in run["detail"]
    # 꺼진 행은 차례여도 안 돈다.
    tracker.batch_set_enabled(conn, job["id"], False)
    tracker.batch_sched_mark(conn, sid, None)
    assert batch.run_due("2026-10-17T03:10:00") == (0, 0)
    assert len(spawned) == 1


def test_spawn_repo_job_argv(monkeypatch):
    seen = []

    class _Done:
        returncode = 0
        stdout = stderr = ""

    monkeypatch.setattr(batch.claude_run, "systemd_user_ok", lambda: True)
    monkeypatch.setattr(batch.subprocess, "run", lambda argv, **kw: seen.append(argv) or _Done())
    monkeypatch.setattr(batch.subprocess, "Popen",
                        lambda *a, **kw: pytest.fail("사용자 인스턴스가 있는데 떼어 띄웠다 — #705 창"))
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", "/tmp/x.db")
    monkeypatch.setenv("HOME_ONLY_VAR", "x")
    job = {"id": 7, "key": "repo.rk.nightly"}
    assert _REAL_SPAWN_REPO_JOB(job, "2026-10-17 02:00", 3, "abc", prev="2026-10-16 02:00",
                                timeout=3600) is True
    argv, = seen
    assert argv[:3] == ["systemd-run", "--user", "--collect"]
    assert "--property=RuntimeMaxSec=3720" in argv
    assert "--setenv=WATCHDOG_TRACKER_DB=/tmp/x.db" in argv
    assert not any("HOME_ONLY_VAR" in a for a in argv)
    tail = argv[argv.index("--") + 1:]
    assert tail[1].endswith("batch.py")
    assert tail[2:] == ["--repo-job", "7", "--slot", "2026-10-17 02:00", "--sched", "3",
                        "--prev", "2026-10-16 02:00", "--tip", "abc"]
    # 실패는 False(콘솔이 던지지 않는다)
    monkeypatch.setattr(batch.subprocess, "run",
                        lambda argv, **kw: (_ for _ in ()).throw(OSError("no systemd")))
    assert _REAL_SPAWN_REPO_JOB(job, "", None) is False


def test_spawn_repo_job_detaches_without_user_systemd(monkeypatch, tmp_path):
    """systemd 사용자 인스턴스가 없는 자리(`--no-systemd` — 컨테이너·WSL, 이슈 #20089)는 머지 일꾼과 같은 길
    (`merge_queue._spawn_detached`)로 떼어 띄운다 — `systemd-run --user` 를 부르면 늘 실패해 저장소 작업이 영영 안 돈다.
    argv 꼬리·작업 폴더는 유닛 길과 같고 출력은 저장소 작업 로그로 간다."""
    import merge_queue
    seen = []

    class _Proc:
        pid = 4243

    monkeypatch.setattr(batch.claude_run, "systemd_user_ok", lambda: False)
    monkeypatch.setattr(batch, "REPO_JOB_LOG_PATH", str(tmp_path / "wd" / "repo-job.log"))
    monkeypatch.setattr(batch.subprocess, "run",
                        lambda *a, **kw: pytest.fail("사용자 인스턴스가 없는데 systemd-run 을 불렀다"))
    monkeypatch.setattr(merge_queue.subprocess, "Popen", lambda a, **kw: seen.append((a, kw)) or _Proc())
    job = {"id": 7, "key": "repo.rk.nightly"}
    assert _REAL_SPAWN_REPO_JOB(job, "2026-10-17 02:00", 3, "abc", prev="2026-10-16 02:00",
                                timeout=3600, issues=(5,)) is True
    (argv, kw), = seen
    assert argv[0] == sys.executable and argv[1].endswith("batch.py")
    assert argv[2:] == ["--repo-job", "7", "--slot", "2026-10-17 02:00", "--sched", "3",
                        "--prev", "2026-10-16 02:00", "--tip", "abc", "--issues", "5"]
    assert kw["start_new_session"] is True
    assert kw["cwd"] == os.path.dirname(argv[1])
    assert kw["stdout"].name == str(tmp_path / "wd" / "repo-job.log")


def test_spawn_repo_job_detach_failure_is_false(monkeypatch, tmp_path, capsys):
    import merge_queue

    def boom(*_a, **_kw):
        raise OSError(12, "Cannot allocate memory")

    monkeypatch.setattr(batch.claude_run, "systemd_user_ok", lambda: False)
    monkeypatch.setattr(batch, "REPO_JOB_LOG_PATH", str(tmp_path / "repo-job.log"))
    monkeypatch.setattr(merge_queue.subprocess, "Popen", boom)
    assert _REAL_SPAWN_REPO_JOB({"id": 7, "key": "repo.rk.nightly"}, "", None) is False
    err = capsys.readouterr().err
    assert "Cannot allocate memory" in err and "repo.rk.nightly" in err


def test_run_repo_job_failure_notice_keeps_the_tail(conn, tmp_path, monkeypatch):
    """긴 출력의 실패 알림은 끝의 이유를 싣는다(이슈 #2379) — 공개 발행이 주기 작업이 되며 이 길로 온다(이슈 #20121)."""
    _register(conn, tmp_path, _manifest("""\
        [[jobs]]
        key = "boom"
        action = "command"
        run = ["sh", "-c", "for i in $(seq 60); do echo progress-line-$i; done; echo why-it-failed; exit 1"]
        """))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    emits = []
    monkeypatch.setattr(batch.notify, "emit", lambda *a, **kw: emits.append(kw))
    assert batch.run_repo_job(_job(conn, "repo.rk.boom")["id"], "")[0] is False
    body = emits[0]["body"]
    assert body.endswith("why-it-failed") and "종료 1" in body and len(body) <= 400


def test_run_repo_job_records_and_notifies(conn, tmp_path, monkeypatch):
    _register(conn, tmp_path, _manifest("""\
        [[jobs]]
        key = "boom"
        action = "command"
        run = ["sh", "-c", "echo boom-out; exit 1"]
        """))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    job = _job(conn, "repo.rk.boom")
    emits = []
    monkeypatch.setattr(batch.notify, "emit", lambda *a, **kw: emits.append((a, kw)))
    ok, detail = batch.run_repo_job(job["id"], "")
    assert ok is False and "boom-out" in detail
    run, = tracker.batch_runs(conn, job_id=job["id"])
    assert run["ok"] == 0 and "boom-out" in run["detail"] and "종료 1" in run["detail"]
    assert len(emits) == 1 and emits[0][0][:2] == ("batch", "배치 실패")
    rows = conn.execute("SELECT kind, state, payload FROM work WHERE kind='command'").fetchall()
    assert [(r["kind"], r["state"]) for r in rows] == [("command", "failed")]
    # 페이로드는 콘솔이 `origin/<base>` 커밋본 선언에서 꺼낸 명령을 싣는다(결정 1158.4 f3, 이슈 #1159) —
    # 실행기는 DB 없이 그 명령만 돈다. 커밋은 그 선언을 읽은 끝이다.
    payload = json.loads(rows[0]["payload"])
    assert payload == {"repo": "rk", "task": "boom", "trigger": "schedule",
                       "command": ["sh", "-c", "echo boom-out; exit 1"], "timeout": 600,
                       "commit": repos.manifest_sha(conn, "rk")}
    assert payload["commit"]


def test_run_repo_job_success_is_quiet(conn, tmp_path, monkeypatch):
    clone = _register(conn, tmp_path, _manifest(NIGHTLY))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    job = _job(conn, "repo.rk.nightly")
    emits = []
    monkeypatch.setattr(batch.notify, "emit", lambda *a, **kw: emits.append(a))
    monkeypatch.setenv("WATCHDOG_TOKEN", "secret-token")
    _push_change(clone, _manifest(NIGHTLY.replace("echo ran > ran.txt",
                                                  "echo tok=${WATCHDOG_TOKEN:-none} > ran.txt")))
    ok, _detail = batch.run_repo_job(job["id"], "")
    assert ok is True and emits == []
    assert (clone / "ran.txt").read_text().strip() == "tok=none"     # 토큰은 명령 환경에서 뺀다
    row = conn.execute("SELECT state FROM work WHERE kind='command'").fetchone()
    assert row["state"] == "done"


def test_repo_command_timeout(conn, tmp_path):
    _register(conn, tmp_path, _manifest("""\
        [[jobs]]
        key = "slow"
        action = "command"
        run = ["sleep", "5"]
        timeout = 1
        """))
    t0 = time.monotonic()
    ok, detail = work.run("command", repo_jobs.payload_for(conn, "rk", "slow", "schedule"),
                          lease_sec=121)
    assert time.monotonic() - t0 < 4
    assert ok is False and "제한 시간" in detail
    row = conn.execute("SELECT state, result FROM work WHERE kind='command'").fetchone()
    assert row["state"] == "failed" and "제한 시간" in row["result"]
    # 선언에 없는 작업은 일을 넣는 자리(`payload_for`)가 거절한다.
    with pytest.raises(work.Refused):
        repo_jobs.payload_for(conn, "rk", "nope", "schedule")


def test_lock_job_waits_when_merge_lock_held(conn, tmp_path):
    clone = _register(conn, tmp_path, _manifest("""\
        [[jobs]]
        key = "heavy"
        action = "command"
        run = ["sh", "-c", "touch ran.txt"]
        when = [{ at = "02:00" }]
        lock = true
        """))
    batch.sync_repo_jobs(conn, "2026-10-17T01:00:00")
    job = _job(conn, "repo.rk.heavy")
    sid = tracker.batch_schedules(conn, job["id"])[0]["id"]
    slot = "2026-10-17 02:00"
    assert tracker.batch_sched_claim(conn, sid, None, slot)          # tick 이 선점한 모양
    held = merge_worker.acquire_lock("rk")
    assert held is not None
    try:
        ok, detail = batch.run_repo_job(job["id"], slot, sid)
    finally:
        held.close()
    assert not (clone / "ran.txt").exists()                           # 명령이 안 돌았다
    assert tracker.batch_schedules(conn, job["id"])[0]["last_run"] is None   # 슬롯을 되돌렸다
    assert conn.execute("SELECT COUNT(*) FROM work WHERE kind='command'").fetchone()[0] == 0
    assert "락" in detail
    # 락이 풀리면 돈다(양 상태).
    assert tracker.batch_sched_claim(conn, sid, None, slot)
    ok, _detail = batch.run_repo_job(job["id"], slot, sid)
    assert ok is True and (clone / "ran.txt").exists()
    assert tracker.batch_schedules(conn, job["id"])[0]["last_run"] == slot


def test_plugin_action_uses_catalog_runner(conn, tmp_path, monkeypatch):
    _register(conn, tmp_path, _manifest("""\
        [[jobs]]
        key = "zzc"
        action = "plugin"
        run = "zz.zz-check"

        [[jobs]]
        key = "yyc"
        action = "plugin"
        run = "yy.zz-check"

        [[jobs]]
        key = "nocat"
        action = "plugin"
        run = "zz.no-such"
        """))
    calls = []
    monkeypatch.setitem(batch.CATALOG, "zz-check",
                        {"name": "zz 검사", "action": "command", "run": "zz", "plugin": "zz",
                         "trigger": "push", "after": 0})
    monkeypatch.setitem(batch.RUNNERS, "zz", lambda: calls.append(1) or (True, "zz ran"))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    sched = {"dow": "*", "at": "02:00"}
    assert batch._launch(_job(conn, "repo.rk.zzc"), sched) == (True, "zz ran", True)
    assert calls == [1]
    for k, ref in (("repo.rk.yyc", "yy.zz-check"), ("repo.rk.nocat", "zz.no-such")):
        ok, detail, consume = batch._launch(_job(conn, k), sched)
        assert (ok, consume) == (False, False) and detail == f"플러그인 러너를 못 찾았다: {ref}"
    assert calls == [1]


def test_session_action_launches_in_repo_path(conn, tmp_path, monkeypatch):
    clone = _register(conn, tmp_path, _manifest("""\
        [[jobs]]
        key = "ask"
        action = "session"
        prompt = "확인해라"
        """))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    seen = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, **kw: seen.append((payload, kw)) or ("l", 0, "launched abcdef12"))
    ok, detail, consume = batch._launch(_job(conn, "repo.rk.ask"), {"dow": "*", "at": "02:00"})
    assert ok is True and consume is True
    (payload, kw), = seen
    assert payload.endswith("확인해라") and kw["cwd"] == str(clone)
    assert kw["skip_perms"] is True and kw["kind"] == "session"


def test_task_missing_from_manifest_refused_at_launch(conn, tmp_path):
    clone = _register(conn, tmp_path, _manifest(NIGHTLY, AFTER_MERGE))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    _push_change(clone, _manifest(NIGHTLY))
    ok, detail, consume = batch._launch(_job(conn, "repo.rk.after-merge"), {"dow": "*", "at": "02:00"})
    assert (ok, detail, consume) == (False, "선언에 없는 작업이다", False)


# ------------------------------------------------------------------ 리뷰 반영(fix round 1)

_DAILY = """\
    [[jobs]]
    key = "nightly"
    action = "command"
    run = ["true"]
    when = [{ at = "02:00" }]
    """


def test_run_due_skips_rows_of_blocked_repos(conn, tmp_path, monkeypatch):
    """막힌 저장소(꺼진 등록·깨진 선언)의 켜진 주기 행은 차례여도 쏘지 않는다 — 쏘면 거절·슬롯 되돌림·실패 알림이
    자정까지 10분마다 되풀이된다. 같은 tick 의 정상 저장소 행은 돈다(양 상태)."""
    clones = {k: _register(conn, tmp_path, _manifest(_DAILY), key=k) for k in ("off", "bad", "ok")}
    batch.sync_repo_jobs(conn, "2026-10-17T01:00:00")
    for k in clones:
        tracker.batch_set_enabled(conn, _job(conn, f"repo.{k}.nightly")["id"], True)
    repos.set_enabled(conn, "off", False)
    _push_change(clones["bad"], MINIMAL + '\n[submit]\ngate = ["x"]\n')
    spawned, launched_keys, emits = [], [], []
    real_launch = batch._launch
    monkeypatch.setattr(batch, "_launch", lambda job, *a, **kw: launched_keys.append(job["key"])
                        or real_launch(job, *a, **kw))
    monkeypatch.setattr(batch, "_spawn_repo_job",
                        lambda j, *a, **kw: spawned.append(j["key"]) or True)
    monkeypatch.setattr(batch.notify, "emit", lambda *a, **kw: emits.append(a))
    for tick in ("2026-10-17T03:00:00", "2026-10-17T03:10:00"):
        batch.run_due(tick)
    assert launched_keys == ["repo.ok.nightly"] and spawned == ["repo.ok.nightly"]
    assert emits == []
    for k in ("off", "bad"):
        s, = tracker.batch_schedules(conn, _job(conn, f"repo.{k}.nightly")["id"])
        assert s["last_run"] is None and tracker.batch_runs(conn, job_id=s["job_id"]) == []
    # 선언을 고치면 다음 tick 에 돈다.
    _push_change(clones["bad"], _manifest(_DAILY))
    batch.run_due("2026-10-17T03:20:00")
    assert spawned == ["repo.ok.nightly", "repo.bad.nightly"]


def test_sync_corrects_trigger_drift(conn, tmp_path, monkeypatch):
    """작업이 절을 옮기면 행의 트리거를 선언대로 바로잡는다(작업 키는 절 사이에서도 하나다). 주기에서 떠난 행의
    스케줄은 그대로 두되 `run_due` 가 쏘지 않고, 주기로 돌아오면 다시 쏜다."""
    clone = _register(conn, tmp_path, _manifest(_DAILY))
    batch.sync_repo_jobs(conn, "2026-10-17T01:00:00")
    job = _job(conn, "repo.rk.nightly")
    tracker.batch_set_enabled(conn, job["id"], True)
    moved = MINIMAL + '\n[[on.merge]]\nkey = "nightly"\naction = "command"\nrun = ["true"]\n'
    _push_change(clone, moved)
    lines = batch.sync_repo_jobs(conn, "2026-10-17T01:10:00")
    assert lines == ["repo.rk.nightly: 트리거를 선언대로 바로잡았다(schedule → merge)"]
    job = _job(conn, "repo.rk.nightly")
    assert job["trigger"] == "merge" and job["enabled"] == 1
    assert len(tracker.batch_schedules(conn, job["id"])) == 1          # 스케줄은 화면 소유 — 그대로
    assert batch.sync_repo_jobs(conn, "2026-10-17T01:20:00") == []
    spawned = []
    monkeypatch.setattr(batch, "_spawn_repo_job", lambda j, *a, **kw: spawned.append(j["key"]) or True)
    batch.run_due("2026-10-17T03:00:00")
    assert spawned == []                                               # 머지 뒤 작업은 tick 이 쏘지 않는다
    # 주기로 돌아오면 트리거를 되돌리고(스케줄이 있으니 새로 심지 않는다) 다시 쏜다.
    _push_change(clone, _manifest(_DAILY))
    assert batch.sync_repo_jobs(conn, "2026-10-17T03:05:00") == [
        "repo.rk.nightly: 트리거를 선언대로 바로잡았다(merge → schedule)"]
    batch.run_due("2026-10-17T03:10:00")
    assert spawned == ["repo.rk.nightly"]


def test_sync_seeds_schedule_when_task_moves_into_jobs(conn, tmp_path):
    clone = _register(conn, tmp_path, _manifest(AFTER_MERGE))
    batch.sync_repo_jobs(conn, "2026-10-17T01:00:00")
    _push_change(clone, _manifest("""\
        [[jobs]]
        key = "after-merge"
        action = "command"
        run = ["true"]
        when = [{ dow = "weekend", at = "02:00" }]
        """))
    lines = batch.sync_repo_jobs(conn, "2026-10-17T03:00:00")
    assert lines == ["repo.rk.after-merge: 트리거를 선언대로 바로잡았다(merge → schedule) — 스케줄을 심었다"]
    job = _job(conn, "repo.rk.after-merge")
    assert job["trigger"] == "schedule"
    assert [(s["dow"], s["at"], s["last_run"]) for s in tracker.batch_schedules(conn, job["id"])] == [
        ("5,6", "02:00", "2026-10-17 02:00")]                           # 오늘 몫은 소진한 채


# ── 실패 줄은 꼬리를 남긴다(이슈 #2379) ───────────────────────────────────────

# 공개 레포 발행 실패(12-04 20:19) 꼴 — 진행 줄 다섯이 앞에 서고 실패 이유는 끝 두 줄에 있다.
_PUBLISH_RED = "종료 1 — " + "\n".join(
    [f"[publish] 진행 줄 {i} · " + "가" * 60 for i in range(5)]
    + ["FAILED tests/test_gestures_fixture.py::test_seed_now_lanes - FileNotFoundError",
       "[publish] 판정 · 빨강 — 아무것도 쓰지 않았다 · 이유: pytest core tests/test_gestures_fixture.py::test_seed_now_lanes"])


def test_brief_keeps_head_and_tail_not_the_progress_lines():
    import repo_jobs
    got = repo_jobs.brief(_PUBLISH_RED, 300)
    assert len(got) <= 300
    assert got.startswith("종료 1 — …")
    assert got.endswith("이유: pytest core tests/test_gestures_fixture.py::test_seed_now_lanes")
    assert "진행 줄 0" not in got
    assert not got.split("…", 1)[1].startswith("가"), "줄 중간에서 시작하지 않는다"
    assert repo_jobs.brief("종료 1 — 짧다", 300) == "종료 1 — 짧다"
    assert repo_jobs.brief("x" * 50, 10) == "…" + "x" * 9          # 머리가 없으면 꼬리만
    assert repo_jobs.brief("x" * 50, 0) == ""


def test_fail_line_fits_and_keeps_reason():
    import repo_jobs
    line = repo_jobs.fail_line("공개 레포 발행", _PUBLISH_RED)
    assert len(line) <= 300
    assert line.startswith("[머지 훅 실패] 공개 레포 발행 — 종료 1 — …")
    assert line.endswith("test_seed_now_lanes")
