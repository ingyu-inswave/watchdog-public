"""팀 콘솔 P4(이슈 #1159) Task 7 — 처리기를 기계 몫과 기록 몫으로, `plugin_job`·`diff` 처리기.

기계 몫(처리기)은 실행기 머신에서 돌므로 콘솔 DB 를 열지 않는다. DB 에 남기는 일(발사 원장, 저장소 탐침 값,
세션 토큰 묶기)은 기록 몫(`work.register(record=)`)이 결과를 받은 콘솔 쪽에서 한다. 개인 모드는 같은 함수가
같은 순서로 돌아 남는 행이 전과 같다. 이 파일은 실 ssh·세션 발사를 타지 않는다 — `subprocess.run` 은
테스트마다 가짜로 막는다."""
import json
import os
import subprocess
import sys
import textwrap

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import batch  # noqa: E402
import codeinbox  # noqa: E402
import config  # noqa: E402
import dispatch  # noqa: E402
import livediff  # noqa: E402
import peersock  # noqa: E402
import plugin_registry  # noqa: E402
import repo_jobs  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402
import work  # noqa: E402
from helpers import _REAL_RESUME_CLAUDE, _REAL_RUN_CLAUDE  # noqa: E402

SID = "0f0e0d0c-1111-4222-8333-944455556666"
RESUME_CWD = "/srv/u/proj"

MANIFEST = textwrap.dedent("""\
    schema = 1

    [repo]
    base = "develop"

    [gate]
    cmd = ["bin/t"]

    [[jobs]]
    key = "nightly"
    action = "command"
    run = ["sh", "-c", "echo ran > ran.txt"]
    timeout = 45
    """)


class _R:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout, self.stderr, self.returncode = stdout, stderr, returncode


def _fake_run(monkeypatch, stdout="", stderr="", returncode=0):
    """`dispatch.subprocess.run` 을 정해진 출력으로 막는다. 받은 argv 목록을 돌려준다."""
    seen = []

    def fake(argv, **kw):
        seen.append(argv)
        return _R(stdout, stderr, returncode)
    monkeypatch.setattr(dispatch.subprocess, "run", fake)
    return seen


def _git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=t", "-c", "user.email=t@t",
         "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def _clone_with_manifest(tmp_path, text=MANIFEST, name="rk"):
    """bare 원격 + 클론, 선언을 원격 develop 에 커밋. 클론 경로."""
    origin = tmp_path / f"{name}-origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "develop", str(origin)], check=True)
    clone = tmp_path / f"{name}-clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, capture_output=True)
    _git(clone, "checkout", "-q", "-B", "develop")
    f = clone / repos.DEFAULT_MANIFEST
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    _git(clone, "add", repos.DEFAULT_MANIFEST)
    _git(clone, "commit", "-q", "-m", "manifest")
    _git(clone, "push", "-q", "-u", "origin", "develop")
    return clone


def _no_db(monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("기계 몫이 콘솔 DB 를 열었다")
    monkeypatch.setattr(tracker, "connect", boom)


def _bg_rows(conn):
    return [tuple(r) for r in conn.execute("SELECT bg_id, via FROM bg_launch ORDER BY bg_id")]


@pytest.fixture
def real_public(monkeypatch):
    monkeypatch.setattr(dispatch, "run_claude", _REAL_RUN_CLAUDE)
    monkeypatch.setattr(dispatch, "resume_claude", _REAL_RESUME_CLAUDE)


@pytest.fixture
def zz_plugin(monkeypatch):
    """핵심 표 사본에 가짜 플러그인 잡 하나(루트 conftest 가 테스트마다 표를 되돌린다)."""
    calls = []
    monkeypatch.setitem(batch.CATALOG, "zz-x", {"name": "zz", "action": "command", "run": "zz_run",
                                                "plugin": "zz", "trigger": "push", "after": 0})
    monkeypatch.setitem(batch.RUNNERS, "zz_run", lambda: calls.append(1) or (True, "zz 돌았다"))
    return calls


# ── 기계 몫은 DB 를 열지 않는다 ──────────────────────────────────────────────

def test_machine_handlers_open_no_db(tmp_path, monkeypatch, zz_plugin):
    clone = _clone_with_manifest(tmp_path)
    _no_db(monkeypatch)

    # `dispatch.subprocess` 는 전역 `subprocess` 다 — git 을 쓰는 몫을 먼저 재고 그다음 가짜로 막는다.
    measured, state, result = dispatch._h_repo_probe(
        {"repo_key": "rk", "local_path": str(clone), "base": "develop",
         "manifest_path": repos.DEFAULT_MANIFEST})
    assert state == "done" and result == measured
    assert measured["error"] == "" and measured["text"] == MANIFEST and measured["sha"]

    (ok, _tail), state, _r = repo_jobs.run_command(
        {"repo": "rk", "task": "nightly", "trigger": "schedule",
         "command": ["sh", "-c", "echo ran > ran.txt"], "timeout": 30, "commit": ""},
        resolve_path=lambda key: str(clone))
    assert ok and state == "done" and (clone / "ran.txt").exists()

    value, state, result = batch.run_plugin_job({"plugin": "zz", "job": "zz-x", "commit": "c0ffee"})
    assert value == (True, "zz 돌았다") and state == "done" and result["commit"] == "c0ffee"
    assert zz_plugin == [1]

    value, state, result = livediff.run_diff({"cwd": str(clone)})
    assert state == "done" and result == {"diff": "", "stat_only": False}

    _fake_run(monkeypatch, stdout="backgrounded · abcd1234 · subexec-3-hello\n")
    value, state, result = dispatch._h_launch(
        {"prompt": "hello", "seq": 3, "cwd": "~", "model": None, "once": False, "display": "",
         "effort": None, "skip_perms": False, "perm_mode": None})
    assert value[1] == 0 and state == "done"
    assert (result["id8"], result["via"]) == ("abcd1234", "subexec-3-hello")

    _fake_run(monkeypatch, stdout="woke session 0f0e0d0c with its saved options (…)")
    value, state, result = dispatch._h_resume({"session_id": SID, "prompt": "hi", "cwd": RESUME_CWD})
    assert value[0] is True and state == "done" and result["id8"] == "0f0e0d0c"

    _fake_run(monkeypatch, stdout="Stopped abcd1234")
    assert dispatch._h_stop({"bg_id": "abcd1234"})[1] == "done"

    posted = []
    monkeypatch.setattr(peersock, "post", lambda sock, text: posted.append(text))
    assert dispatch._h_chat({"sock": "/s", "text": "t", "timeout": peersock.TIMEOUT_S})[1] == "done"
    assert posted == ["t"]

    mid, state, _r = dispatch._h_code_mail({"sid": SID, "full": "전문", "short": "짧게", "meta": {}})
    assert state == "done" and mid


# ── 기록 몫: 개인 모드 원장이 전과 같다 ──────────────────────────────────────

def test_launch_records_bg_launch_same_as_before(conn, monkeypatch, real_public):
    """개인 모드 `run_claude`·`resume_claude` 뒤 `bg_launch` 행 — 기대 값은 글자로 적는다(F18).
    발사는 세션 이름이 `via`, 이어 띄우기는 `resume`, 옛 래퍼 사본이 띄운 고아는 `resume-stray`(F13)."""
    _fake_run(monkeypatch, stdout="backgrounded · abcd1234 · subexec-3-hello\n  claude agents\n")
    assert dispatch.run_claude("hello", 3)[:2] == ("subexec-3-hello", 0)
    assert _bg_rows(conn) == [("abcd1234", "subexec-3-hello")]

    _fake_run(monkeypatch, stdout="", stderr="boom", returncode=2)          # 실패한 발사는 안 남는다
    assert dispatch.run_claude("hello", 4)[1] == 2
    _fake_run(monkeypatch, stdout="once · 로그")                            # once 는 id 가 없다
    dispatch.run_claude("hello", 5, once=True)
    assert _bg_rows(conn) == [("abcd1234", "subexec-3-hello")]

    _fake_run(monkeypatch, stdout="woke session 0f0e0d0c with its saved options (…)")
    assert dispatch.resume_claude(SID, "hi", RESUME_CWD)[0] is True
    _fake_run(monkeypatch, stdout="backgrounded · aaaaaaaa · subexec-171-resume\n")
    ok, msg = dispatch.resume_claude(SID, "hi", RESUME_CWD)
    assert not ok and "aaaaaaaa" in msg
    _fake_run(monkeypatch, stdout="", stderr="no such session", returncode=1)
    assert dispatch.resume_claude(SID, "hi", RESUME_CWD)[0] is False
    assert _bg_rows(conn) == [("0f0e0d0c", "resume"), ("aaaaaaaa", "resume-stray"),
                              ("abcd1234", "subexec-3-hello")]
    # 개인 모드 세션 행·토큰은 건드리지 않는다.
    assert conn.execute("SELECT COUNT(*) FROM session_token").fetchone()[0] == 0


def test_personal_launch_leaves_issue_session_executor_blank(conn, monkeypatch, real_public):
    """개인 모드 세션 행의 실행기 칸은 빈 값 그대로다 — 토큰 묶기·실행기 적기는 원격 실행기의 일만 한다."""
    iid = tracker.create(conn, "개인 이슈", body="b", size="S")
    sess = tracker.add_session(conn, iid, "라벨", "", "abcd1234")
    _fake_run(monkeypatch, stdout="backgrounded · abcd1234 · x\n")
    assert dispatch.run_claude("hello", f"i{iid}x1")[1] == 0
    assert conn.execute("SELECT executor_id FROM issue_session WHERE id=?", (sess,)).fetchone()[0] == ""
    assert [r[0] for r in conn.execute("SELECT issue_id FROM work")] == [iid]


def test_records_skip_refused_and_failed(conn):
    """기록 몫은 거절·실패에도 불린다(`work` 의 계약) — 상태는 기록 몫이 스스로 본다."""
    launch = {"id": 1, "executor_id": "local", "kind": "launch", "payload": {}, "issue_id": None}
    dispatch._rec_launch(conn, launch, "refused", {"reason": "x"})
    dispatch._rec_launch(conn, launch, "failed", {"rc": 2, "out": "backgrounded · abcd1234 · x",
                                                  "id8": "abcd1234", "via": "n"})
    resume = dict(launch, kind="resume")
    dispatch._rec_resume(conn, resume, "refused", {"reason": "x"})
    dispatch._rec_resume(conn, resume, "failed", {"ok": False, "out": "", "id8": "0f0e0d0c",
                                                  "stray": ""})
    dispatch._rec_resume(conn, resume, "refused", {"reason": "x", "stray": "aaaaaaaa"})
    probe = {"id": 2, "executor_id": "local", "kind": "repo_probe",
             "payload": {"repo_key": "없음", "local_path": "/x"}, "issue_id": None}
    dispatch._rec_repo_probe(conn, probe, "failed", {"error": "boom"})       # 없는 저장소여도 조용
    assert _bg_rows(conn) == []


# ── repo_probe: 재기와 쓰기 ──────────────────────────────────────────────────

def test_repo_probe_record_stores_measured_for_its_executor(conn, tmp_path, monkeypatch):
    clone = _clone_with_manifest(tmp_path)
    repos.add(conn, "rk", github="o/rk", base="develop")
    repos.bind(conn, "rk", "ex-a", str(clone))
    reloads = []
    monkeypatch.setattr(config, "repos_reload", lambda: reloads.append(1))
    payload = repos.probe_payload(conn, "rk", "ex-a")
    assert payload == {"repo_key": "rk", "local_path": str(clone), "base": "develop",
                       "manifest_path": repos.DEFAULT_MANIFEST}
    wid = work.enqueue(conn, "repo_probe", payload, executor_id="ex-a")
    work.lease(conn, "ex-a", free=0)
    measured = dispatch._h_repo_probe(payload)[2]
    work.report(conn, "ex-a", wid, "done", measured)
    er = conn.execute("SELECT * FROM executor_repo WHERE executor_id='ex-a'").fetchone()
    assert er["manifest_ok"] == 1 and er["manifest_text"] == MANIFEST and er["manifest_sha"] == measured["sha"]
    assert reloads == [1]


def test_repo_probe_without_path_writes_nothing(conn, monkeypatch):
    """묶였지만 경로가 빈 저장소의 탐침은 재지 않고 「경로 없음」만 돌려준다 — 행에 쓰지 않는다(전과 같다)."""
    repos.add(conn, "rk", github="o/rk", base="develop")
    repos.bind(conn, "rk", "local", "")
    code, obj = repos.handle_api("check", {"key": ["rk"]})
    assert code == 200 and obj["manifest_error"] == repos.NO_PATH and obj["local_path"] == ""
    er = conn.execute("SELECT manifest_error, reported_at FROM executor_repo").fetchone()
    assert (er["manifest_error"], er["reported_at"]) == ("", "")


def test_measure_rereads_without_known_text_and_drops_sha_on_read_failure(tmp_path):
    clone = _clone_with_manifest(tmp_path)
    sha = _git(clone, "rev-parse", "origin/develop").stdout.strip()
    m = repos.measure(str(clone), "develop", repos.DEFAULT_MANIFEST, known_sha=sha, known_text="")
    assert (m["sha"], m["text"], m["error"]) == (sha, MANIFEST, "")
    m = repos.measure(str(clone), "develop", repos.DEFAULT_MANIFEST, known_sha=sha, known_text="옛 원문")
    assert m["text"] == "옛 원문"                                           # 같은 끝이면 다시 안 읽는다
    m = repos.measure(str(clone), "develop", ".watchdog/없음.toml")
    assert m["sha"] == "" and m["text"] == "" and "선언 파일이 없다" in m["error"]


# ── plugin_job ───────────────────────────────────────────────────────────────

PLUGIN = '''
import os


def run():
    open(os.environ["ZZPJ_MARK"], "w").write("ran")
    return True, "zzpj 돌았다"


def register(reg):
    reg.batch("zzpj-job", {"name": "zzpj", "action": "command", "run": "zzpj_run"}, run=run,
              trigger="push")
'''


def test_plugin_job_uses_plugins_dir(tmp_path, monkeypatch):
    root = tmp_path / "plugins"
    (root / "zzpj").mkdir(parents=True)
    (root / "zzpj" / "plugin.py").write_text(textwrap.dedent(PLUGIN), encoding="utf-8")
    mark = tmp_path / "mark"
    monkeypatch.setenv("ZZPJ_MARK", str(mark))
    monkeypatch.setenv("WATCHDOG_PLUGINS", "zzpj")
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(plugin_registry, "_HEADLESS", dict(plugin_registry._HEADLESS))
    monkeypatch.setattr(plugin_registry, "_APPLIED", set(plugin_registry._APPLIED))
    monkeypatch.delitem(sys.modules, "wdplugin_zzpj", raising=False)
    try:
        assert "zzpj-job" not in batch.CATALOG
        value, state, result = batch.run_plugin_job({"plugin": "zzpj", "job": "zzpj-job", "commit": "abc"},
                                                    plugins_dir=str(root))
    finally:
        sys.modules.pop("wdplugin_zzpj", None)
    assert value == (True, "zzpj 돌았다") and state == "done"
    assert result == {"ok": True, "detail": "zzpj 돌았다", "commit": "abc"}
    assert mark.read_text() == "ran"


def test_plugin_job_refuses_other_plugins_job(zz_plugin):
    with pytest.raises(work.Refused, match="플러그인 러너를 못 찾았다"):
        batch.run_plugin_job({"plugin": "yy", "job": "zz-x", "commit": ""})
    with pytest.raises(work.Refused, match="플러그인 러너를 못 찾았다"):
        batch.run_plugin_job({"plugin": "zz", "job": "없는잡", "commit": ""})
    assert zz_plugin == []


def test_personal_plugin_item_runs_through_work(conn, zz_plugin):
    """개인 모드: 플러그인 command 항목은 내장 실행기(`work.run("plugin_job")`)로 지금처럼 콘솔 머신에서 돈다."""
    assert batch._launch({"id": 1, "key": "zz-x", "catalog_key": "zz-x"}, {"at": "00:00"}) == \
        (True, "zz 돌았다", True)
    assert zz_plugin == [1]
    [r] = conn.execute("SELECT kind, state, executor_id, payload FROM work").fetchall()
    assert (r["kind"], r["state"], r["executor_id"]) == ("plugin_job", "done", "local")
    assert json.loads(r["payload"]) == {"plugin": "zz", "job": "zz-x", "commit": ""}


def test_missing_runner_does_not_consume_slot(conn, monkeypatch):
    """러너를 못 찾으면 아무것도 안 돌았으니 슬롯을 안 태운다 — 핵심 항목·플러그인 항목 둘 다(전과 같다)."""
    monkeypatch.setitem(batch.CATALOG, "core-x", {"name": "c", "action": "command", "run": "없는이름"})
    monkeypatch.setitem(batch.CATALOG, "zz-y", {"name": "z", "action": "command", "run": "없는이름",
                                                "plugin": "zz", "trigger": "push", "after": 0})
    for key in ("core-x", "zz-y"):
        assert batch._launch({"id": 1, "key": key, "catalog_key": key}, {"at": "00:00"}) == \
            (False, "카탈로그가 없는 실행 이름을 가리킨다: 없는이름", False)


# ── diff ─────────────────────────────────────────────────────────────────────

def test_diff_caps_at_512kb(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    _git(wt, "init", "-q")
    (wt / "a.txt").write_text("처음\n", encoding="utf-8")
    _git(wt, "add", "a.txt")
    _git(wt, "commit", "-q", "-m", "a")
    (wt / "a.txt").write_text("처음\n작은 변경\n", encoding="utf-8")
    _v, state, small = livediff.run_diff({"cwd": str(wt)})
    assert state == "done" and small["stat_only"] is False and "+작은 변경" in small["diff"]
    (wt / "a.txt").write_text("처음\n" + ("y" * 99 + "\n") * 6000, encoding="utf-8")
    _v, state, big = livediff.run_diff({"cwd": str(wt)})
    assert state == "done" and big["stat_only"] is True
    assert "a.txt" in big["diff"] and "|" in big["diff"] and len(big["diff"]) < 1000
    assert livediff.DIFF_JOB_MAX_BYTES == 512 * 1024


def test_diff_failure_and_bad_payload(tmp_path):
    _v, state, result = livediff.run_diff({"cwd": str(tmp_path / "없음")})
    assert state == "failed" and result["error"]
    with pytest.raises(work.Refused):
        livediff.run_diff({})


# ── command ──────────────────────────────────────────────────────────────────

def test_command_resolve_path_injected(tmp_path, monkeypatch):
    _no_db(monkeypatch)
    seen = []
    payload = {"repo": "rk", "task": "t", "trigger": "schedule",
               "command": ["sh", "-c", "pwd > where.txt"], "timeout": 10, "commit": "abc"}
    (ok, _tail), state, result = repo_jobs.run_command(
        payload, resolve_path=lambda key: seen.append(key) or str(tmp_path))
    assert ok and state == "done" and result["rc"] == 0
    assert seen == ["rk"] and (tmp_path / "where.txt").read_text().strip() == str(tmp_path)
    # 주입한 경로 찾기가 빈 값이면 고정 글로 거절한다 — 등록 표(`config.repo_problem`)를 읽지 않는다(m3).
    config.repos_reload()
    monkeypatch.setattr(config, "_registry_ro", lambda **kw: (_ for _ in ()).throw(
        AssertionError("기계 몫이 등록 DB 를 열었다")))
    with pytest.raises(work.Refused, match=r"저장소를 쓸 수 없다: rk — 이 실행기의 \[repos\] 에 없다"):
        repo_jobs.run_command(payload, resolve_path=lambda key: "")
    with pytest.raises(work.Refused, match="명령"):
        repo_jobs.run_command({"repo": "rk", "task": "t", "trigger": "schedule"},
                              resolve_path=lambda key: str(tmp_path))


def test_payload_for_reads_manifest_command(conn, tmp_path, monkeypatch):
    clone = _clone_with_manifest(tmp_path)
    repos.add(conn, "rk", github="o/rk", base="develop")
    repos.bind(conn, "rk", "local", str(clone))
    config.repos_reload()
    payload = repo_jobs.payload_for(conn, "rk", "nightly", "schedule")
    sha = _git(clone, "rev-parse", "origin/develop").stdout.strip()
    assert payload == {"repo": "rk", "task": "nightly", "trigger": "schedule",
                       "command": ["sh", "-c", "echo ran > ran.txt"], "timeout": 45, "commit": sha}
    with pytest.raises(work.Refused, match="선언에 없는 작업"):
        repo_jobs.payload_for(conn, "rk", "nope", "schedule")
    with pytest.raises(work.Refused, match="저장소를 쓸 수 없다"):
        repo_jobs.payload_for(conn, "없음", "nightly", "schedule")
    assert config.merge_repo("rk")["path"] == str(clone)                    # 등록 표 사본을 채워 둔다
    _no_db(monkeypatch)
    (ok, _tail), state, _r = repo_jobs.run_command(payload)
    assert ok and state == "done" and (clone / "ran.txt").exists()


def test_handlers_and_records_registered():
    for kind in ("launch", "session", "oneshot", "resume", "repo_probe", "command", "plugin_job", "diff"):
        assert kind in work._HANDLERS, kind
    assert work._RECORDS["launch"] is work._RECORDS["session"] is work._RECORDS["oneshot"] \
        is dispatch._rec_launch
    assert work._RECORDS["resume"] is dispatch._rec_resume
    assert work._RECORDS["repo_probe"] is dispatch._rec_repo_probe


# ── 개인 모드 배치 기록 ────────────────────────────────────────────────────

def _emits(monkeypatch):
    seen = []
    monkeypatch.setattr(batch.notify, "emit", lambda *a, **kw: seen.append((a, kw)))
    return seen


def _runs(conn, jid):
    return [(r["schedule_id"], r["slot"], r["ok"], r["detail"])
            for r in conn.execute("SELECT * FROM batch_run WHERE job_id=? ORDER BY id", (jid,))]


def test_personal_plugin_job_records_once(conn, monkeypatch):
    """개인 모드는 `_fire` 가 `_launch` 반환값으로 이미 적는다 — 기록 몫이 한 번 더 적지 않는다."""
    monkeypatch.setitem(batch.CATALOG, "zz-x", {"name": "zz", "action": "command", "run": "zz_run",
                                                "plugin": "zz", "trigger": "push", "after": 0})
    monkeypatch.setitem(batch.RUNNERS, "zz_run", lambda: (False, "zz 빨강"))
    jid = tracker.batch_job_create(conn, "zz-x", "zz-x", "zz 잡")
    emits = _emits(monkeypatch)
    assert batch.run_one(jid)[0] is False
    assert [r[2:] for r in _runs(conn, jid)] == [(0, "[수동] zz 빨강")]
    assert emits == []                                  # 수동 실행의 알림은 원래 없다(run_due 만 알린다)


def test_personal_command_not_recorded_twice(conn, tmp_path, monkeypatch):
    """개인 모드 저장소 command 는 `run_repo_job` 이 적는다 — 기록 몫(로컬 행)은 아무것도 안 한다."""
    clone = _clone_with_manifest(tmp_path)
    repos.add(conn, "rk", github="o/rk", base="develop")
    repos.bind(conn, "rk", "local", str(clone))
    config.repos_reload()
    jid = tracker.batch_job_create(conn, "repo.rk.nightly", "", "야간", repo_key="rk")
    assert batch.run_repo_job(jid, "")[0] is True
    assert [r[2:] for r in _runs(conn, jid)] == [(1, "종료 0")]
    p = json.loads(conn.execute("SELECT payload FROM work WHERE kind='command'").fetchone()[0])
    assert "batch_job" not in p                                             # 개인 모드 페이로드는 전과 같다


# ── 고침 회차 1: 리뷰 Minor ─────────────────────────────────────────────────


PLUGIN_HOOK = MANIFEST + textwrap.dedent("""
    [[jobs]]
    key = "zzh"
    action = "plugin"
    run = "zz.zz-x"
    """)


def test_repo_check_logs_when_record_fails(conn, tmp_path, monkeypatch, capsys):
    """m6 — `repo check` 의 기록 몫이 실패하면 응답은 옛 행이므로 stderr 한 줄로 알린다."""
    clone = _clone_with_manifest(tmp_path)
    repos.add(conn, "rk", github="o/rk", base="develop")
    repos.bind(conn, "rk", "local", str(clone))
    monkeypatch.setattr(work, "_RECORDS", dict(work._RECORDS, repo_probe=lambda *a: 1 / 0))
    code, obj = repos.handle_api("check", {"key": ["rk"]})
    assert code == 200 and obj["reported_at"] == ""
    err = capsys.readouterr().err
    assert "[repos] check rk: 이번 탐침이 기록되지 않았다" in err
    monkeypatch.setattr(work, "_RECORDS", dict(work._RECORDS, repo_probe=dispatch._rec_repo_probe))
    code, obj = repos.handle_api("check", {"key": ["rk"]})
    assert code == 200 and obj["manifest_ok"] == 1
    assert "[repos]" not in capsys.readouterr().err


def test_diff_stat_capped(tmp_path, monkeypatch):
    """m7 — `--stat` 으로 내려간 결과도 상한을 넘지 않는다(파일 수천 개짜리 diff)."""
    wt = tmp_path / "wt"
    wt.mkdir()
    _git(wt, "init", "-q")
    for i in range(60):
        (wt / f"f{i:03d}.txt").write_text("a\n", encoding="utf-8")
    _git(wt, "add", ".")
    _git(wt, "commit", "-q", "-m", "a")
    for i in range(60):
        (wt / f"f{i:03d}.txt").write_text("a\nb\n", encoding="utf-8")
    monkeypatch.setattr(livediff, "DIFF_JOB_MAX_BYTES", 400)
    _v, state, r = livediff.run_diff({"cwd": str(wt)})
    assert state == "done" and r["stat_only"] is True
    assert "f000.txt" in r["diff"] and len(r["diff"].encode()) <= 400
