"""팀 콘솔 P2(이슈 #1155) Task 7 — `on.merge`: 머지 한 바퀴 뒤 저장소 작업(하위 설계 3 의 8.2·8.3).

그물의 축: ① 순서는 배포 → push → 훅이고 셋 다 그 저장소 워커 락 안이다 ② 훅 실패는 알림 한 건과 이슈 로그 한 줄이고
큐를 세우지 않는다 ③ 꺼진 행·머지가 없는 저장소·선언에 없는 작업은 돌지 않는다 ④ `lock = true` 훅은 락을 다시
잡으려 하지 않고 이미 쥔 머지 락 안에서 돈다 ⑤ 막힌 저장소(선언을 못 씀)는 훅을 안 돌리고 건너뜀 한 줄만 남긴다.

저장소는 임시 bare 원격 + 클론에 선언을 커밋해 등록한다(`tests/test_repo_jobs.py` 의 도우미). 머지 자체는
`merge_worker.process` 대역이 맡는다 — 여기서 재는 것은 머지 뒤다. `LOCK_PATH`·DB 는 루트 conftest 가 임시로 돌린다."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import batch  # noqa: E402
import merge_worker  # noqa: E402
import notify  # noqa: E402
import tracker  # noqa: E402
from test_repo_jobs import _job, _manifest, _push_change, _register  # noqa: E402


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _hook(key="after-merge", run='["sh", "-c", "echo ran >> hook.txt"]', extra=""):
    return f"""\
    [[on.merge]]
    key = "{key}"
    action = "command"
    run = {run}
    {extra}
    """


def _approve(conn, branch, repo):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "초록", repo=repo)
    assert rid is not None
    tracker.merge_req_mark(conn, rid, "approved", "")
    return iid, rid


def _stub_ok_process(monkeypatch):
    def fake_process(rid, **_kw):
        c = tracker.connect()
        try:
            tracker.merge_req_mark(c, rid, "merged", "x")
        finally:
            c.close()
        return True, "요약", "ok"
    monkeypatch.setattr(merge_worker, "process", fake_process)


def _enable(conn, key):
    tracker.batch_set_enabled(conn, _job(conn, key)["id"], True)


def _runs(conn, key):
    jid = _job(conn, key)["id"]
    return [dict(r) for r in conn.execute(
        "SELECT ok, detail FROM batch_run WHERE job_id=? ORDER BY id", (jid,))]


def _emits(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append((kind, title, kw)) or True)
    return sent


# ------------------------------------------------------------------ ① 순서·락

def test_merge_hook_runs_after_deploy_and_push(conn, monkeypatch, tmp_path):
    """claude 대역 행은 배포·push 깃발이 둘 다 켜져 있다 — 훅은 그 둘 뒤에, 락을 쥔 채 저장소당 한 번 돈다."""
    _approve(conn, "i1155-a", "claude")
    _approve(conn, "i1155-b", "claude")
    _stub_ok_process(monkeypatch)
    order = []
    monkeypatch.setattr(merge_worker, "run_deploy", lambda spec: order.append("deploy") or (0, "완료"))
    monkeypatch.setattr(merge_worker, "run_push", lambda spec: order.append("push") or (0, "ok"))
    seen = {}

    def fake_hooks(c, repo, rows):
        order.append("hook")
        seen.update(repo=repo, issues=[r["issue_id"] for r in rows], free=merge_worker.acquire_lock(repo))
        return [f"{repo}: 훅 대역"]

    monkeypatch.setattr(batch, "run_merge_hooks", fake_hooks)
    out = merge_worker.drain(repo="claude")
    assert out["merged"] == 2
    assert order == ["deploy", "push", "hook"]
    assert seen["repo"] == "claude" and len(seen["issues"]) == 2, "머지된 행 전부를 한 번에 넘긴다"
    assert seen["free"] is None, "훅은 워커 락 안에서 돈다"
    assert out["hooks"] == {"claude": ["claude: 훅 대역"]}


def test_merge_hooks_collect_repos_without_deploy_or_push_flags(conn, monkeypatch, tmp_path):
    """배포·push 깃발이 없는 저장소의 머지도 훅 대상이다 — 옛 `merged_rows` 는 깃발 있는 저장소만 모았다."""
    _register(conn, tmp_path, _manifest(_hook()))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")   # 탐침 — 등록 저장소가 머지 목록에 든다
    _approve(conn, "i1155-c", "rk")
    _stub_ok_process(monkeypatch)
    calls = []
    monkeypatch.setattr(batch, "run_merge_hooks",
                        lambda c, repo, rows: calls.append((repo, len(rows))) or [])
    monkeypatch.setattr(merge_worker, "run_deploy", lambda spec: pytest.fail("깃발 없는 저장소를 배포했다"))
    monkeypatch.setattr(merge_worker, "run_push", lambda spec: pytest.fail("깃발 없는 저장소를 밀었다"))
    out = merge_worker.drain(repo="rk")
    assert out["merged"] == 1 and calls == [("rk", 1)]
    assert "hooks" not in out, "줄이 없으면 보고에 칸을 만들지 않는다"


def test_hook_error_does_not_eat_merge_report(conn, monkeypatch, tmp_path):
    _approve(conn, "i1155-d", "claude")
    _stub_ok_process(monkeypatch)
    monkeypatch.setattr(merge_worker, "run_deploy", lambda spec: (0, ""))
    monkeypatch.setattr(merge_worker, "run_push", lambda spec: (0, ""))

    def boom(c, repo, rows):
        raise RuntimeError("예상 못 한 것")

    monkeypatch.setattr(batch, "run_merge_hooks", boom)
    out = merge_worker.drain(repo="claude")
    assert out["merged"] == 1 and out["stopped"] is False
    assert "RuntimeError" in out["hook_error"]


def test_one_repo_hook_error_does_not_skip_later_repos(conn, monkeypatch, tmp_path):
    """앞 저장소의 훅이 예외로 끝나도 뒤 저장소의 훅은 돈다 — 접은 예외는 보고와 그 저장소 이슈 로그에 남는다."""
    ciid, _ = _approve(conn, "i1155-e", "claude")
    eiid, _ = _approve(conn, "i1155-f", "edge")
    _stub_ok_process(monkeypatch)
    monkeypatch.setattr(merge_worker, "run_deploy", lambda spec: (0, ""))
    monkeypatch.setattr(merge_worker, "run_push", lambda spec: (0, ""))
    called = []

    def hooks(c, repo, rows):
        called.append(repo)
        if repo == "claude":
            raise RuntimeError("앞 저장소가 터졌다")
        return [f"{repo}: 돌았다"]

    monkeypatch.setattr(batch, "run_merge_hooks", hooks)
    # 한 패스는 한 저장소다(이슈 #1538) — 저장소 둘의 머지를 한 번에 받는 `_hooks_after_drain` 자체를 잰다.
    for key in ("claude", "edge"):
        assert merge_worker.drain(repo=key)["merged"] == 1
    called.clear()
    rows = {k: [r for r in tracker.merge_reqs(conn, state="merged") if r["repo"] == k] for k in ("claude", "edge")}
    out = {}
    merge_worker._hooks_after_drain(conn, rows, out)
    assert called == ["claude", "edge"], "앞 저장소의 예외가 뒤 저장소의 훅을 건너뛰지 않는다"
    assert out["hooks"] == {"edge": ["edge: 돌았다"]}
    assert out["hook_error"].startswith("claude: RuntimeError: 앞 저장소가 터졌다")
    logs = [e["text"] for e in tracker.logs(conn, ciid)]
    assert any(t.startswith("[머지 훅 실패] claude — ") for t in logs), logs
    assert not any("[머지 훅 실패]" in e["text"] for e in tracker.logs(conn, eiid))


def test_lock_hook_runs_while_merge_lock_held(conn, monkeypatch, tmp_path):
    """`lock = true` 인 `on.merge` 명령은 락을 다시 잡으려 하지 않는다 — 머지 훅은 이미 워커 락 안이라 잡으려 하면
    늘 못 잡는다. 이 프로세스 안의 `command` 일로 돌고(분리 실행 `run_repo_job` 을 안 탄다), 락을 잡는 호출은
    drain 자신의 한 번뿐이다."""
    clone = _register(conn, tmp_path, _manifest(_hook(extra="lock = true")))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    _enable(conn, "repo.rk.after-merge")
    _approve(conn, "i1155-e", "rk")
    _stub_ok_process(monkeypatch)
    real = merge_worker.acquire_lock
    taken = []
    monkeypatch.setattr(merge_worker, "acquire_lock", lambda repo: taken.append(1) or real(repo))
    monkeypatch.setattr(batch, "run_repo_job", lambda *a, **k: pytest.fail("머지 훅이 분리 실행 길을 탔다"))
    monkeypatch.setattr(batch, "_spawn_repo_job", lambda *a, **k: pytest.fail("머지 훅이 분리 유닛을 띄웠다"))
    sent = _emits(monkeypatch)
    out = merge_worker.drain(repo="rk")
    assert out["merged"] == 1
    assert (clone / "hook.txt").read_text() == "ran\n", "락 쥔 채로 명령이 돌았다"
    assert taken == [1], "락을 잡는 것은 drain 한 번뿐이다"
    assert [r["ok"] for r in _runs(conn, "repo.rk.after-merge")] == [1]
    assert sent == []
    rows = [dict(r) for r in conn.execute("SELECT kind, state FROM work WHERE kind='command'")]
    assert rows == [{"kind": "command", "state": "done"}]


# ------------------------------------------------------------------ ② 실패는 알리고 큐는 돈다

def test_merge_hook_failure_notifies_without_halt(conn, monkeypatch, tmp_path):
    _register(conn, tmp_path, _manifest(_hook(run='["sh", "-c", "echo 깨졌다; exit 1"]')))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    _enable(conn, "repo.rk.after-merge")
    i1, _ = _approve(conn, "i1155-f", "rk")
    i2, _ = _approve(conn, "i1155-g", "rk")
    _stub_ok_process(monkeypatch)
    sent = _emits(monkeypatch)
    out = merge_worker.drain(repo="rk")
    assert out["merged"] == 2 and out.get("failed", 0) == 0
    assert out["stopped"] is False and "hook_error" not in out
    assert merge_worker._halt_reason(conn, "rk") == "", "훅 실패로 큐를 세우면 안 된다"
    assert [(k, t) for k, t, _kw in sent] == [("batch", "머지 훅 실패")], "알림은 한 건이다"
    body = sent[0][2]["body"]
    assert f"#{i1}" in body and f"#{i2}" in body and "종료 1" in body
    for iid in (i1, i2):
        lines = [r["text"] for r in tracker.logs(conn, iid)]
        assert any(t.startswith("[머지 훅 실패] after-merge — 종료 1") for t in lines), lines
    (run,) = _runs(conn, "repo.rk.after-merge")
    assert run["ok"] == 0 and "깨졌다" in run["detail"]
    assert out["hooks"]["rk"] and "실패" in out["hooks"]["rk"][0]
    # 다음 drain 이 같은 저장소 요청을 처리한다(정지 키 없음).
    _approve(conn, "i1155-h", "rk")
    again = merge_worker.drain(repo="rk")
    assert again["merged"] == 1 and again["stopped"] is False


def test_merge_hook_failure_log_keeps_reason_after_long_output(conn, monkeypatch, tmp_path):
    """긴 출력 끝의 실패 이유가 이슈 로그 한 줄(300자)과 알림 본문에 남는다 — 앞에서 자르면 진행 줄만 남았다(이슈 #2379,
    공개 레포 발행 실패 로그가 「원본 · 버전 · 번호 · 트리 · 게이트」에서 끊겼다)."""
    script = 'for i in 1 2 3 4 5 6; do echo "[publish] 진행 줄 $i 가나다라마바사아자차카타파하 가나다라마바사"; done; ' \
             'echo "[publish] 판정 · 빨강 — 아무것도 쓰지 않았다 · 이유: pytest core tests/test_x.py::test_y"; exit 1'
    _register(conn, tmp_path, _manifest(_hook(run=f'["sh", "-c", {json.dumps(script, ensure_ascii=False)}]')))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    _enable(conn, "repo.rk.after-merge")
    iid, _ = _approve(conn, "i2379-a", "rk")
    _stub_ok_process(monkeypatch)
    sent = _emits(monkeypatch)
    merge_worker.drain(repo="rk")
    (line,) = [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith("[머지 훅 실패]")]
    assert len(line) <= 300 and line.startswith("[머지 훅 실패] after-merge — 종료 1 — …"), line
    assert line.endswith("이유: pytest core tests/test_x.py::test_y"), line
    assert "이유: pytest core tests/test_x.py::test_y" in sent[0][2]["body"]


def test_merge_hook_success_is_quiet(conn, monkeypatch, tmp_path):
    clone = _register(conn, tmp_path, _manifest(_hook()))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    _enable(conn, "repo.rk.after-merge")
    iid, _ = _approve(conn, "i1155-i", "rk")
    _stub_ok_process(monkeypatch)
    sent = _emits(monkeypatch)
    out = merge_worker.drain(repo="rk")
    assert (clone / "hook.txt").read_text() == "ran\n"
    assert sent == []
    assert not any(r["text"].startswith("[머지 훅") for r in tracker.logs(conn, iid))
    assert [r["ok"] for r in _runs(conn, "repo.rk.after-merge")] == [1]
    assert out["hooks"]["rk"] == ["repo.rk.after-merge: 성공 — 종료 0"]


# ------------------------------------------------------------------ ③ 돌지 않는 것

def test_disabled_hook_not_run(conn, monkeypatch, tmp_path):
    """동기화가 만든 행은 꺼진 채다 — 사람이 켜기 전엔 머지 뒤에도 안 돈다."""
    clone = _register(conn, tmp_path, _manifest(_hook()))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    assert _job(conn, "repo.rk.after-merge")["enabled"] == 0
    _approve(conn, "i1155-j", "rk")
    _stub_ok_process(monkeypatch)
    out = merge_worker.drain(repo="rk")
    assert out["merged"] == 1
    assert not (clone / "hook.txt").exists()
    assert _runs(conn, "repo.rk.after-merge") == []
    assert "hooks" not in out


def test_hooks_only_for_repos_with_merges(conn, monkeypatch, tmp_path):
    a = _register(conn, tmp_path, _manifest(_hook()), key="ra")
    b = _register(conn, tmp_path, _manifest(_hook()), key="rb")
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    _enable(conn, "repo.ra.after-merge")
    _enable(conn, "repo.rb.after-merge")
    _approve(conn, "i1155-k", "ra")
    _stub_ok_process(monkeypatch)
    out = merge_worker.drain(repo="ra")
    assert out["merged"] == 1
    assert (a / "hook.txt").exists()
    assert not (b / "hook.txt").exists(), "머지가 없는 저장소의 훅이 돌았다"
    assert list(out["hooks"]) == ["ra"]
    assert _runs(conn, "repo.rb.after-merge") == []


def test_only_merge_trigger_rows_run(conn, monkeypatch, tmp_path):
    """같은 저장소의 주기 행은 머지 뒤에 돌지 않는다."""
    clone = _register(conn, tmp_path, _manifest(_hook(), """\
        [[jobs]]
        key = "nightly"
        action = "command"
        run = ["sh", "-c", "echo nightly >> nightly.txt"]
        when = [{ at = "02:00" }]
        """))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    _enable(conn, "repo.rk.after-merge")
    _enable(conn, "repo.rk.nightly")
    _approve(conn, "i1155-l", "rk")
    _stub_ok_process(monkeypatch)
    merge_worker.drain(repo="rk")
    assert (clone / "hook.txt").exists() and not (clone / "nightly.txt").exists()


def test_hook_missing_from_manifest_is_skipped_quietly(conn, monkeypatch, tmp_path):
    """켜진 행인데 선언에서 사라진 작업 — 다음 동기화가 끈다. 그 사이의 머지는 건너뜀 한 줄이고 알림도 실패 이력도 없다."""
    clone = _register(conn, tmp_path, _manifest(_hook()))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    _enable(conn, "repo.rk.after-merge")
    _push_change(clone, _manifest())
    sent = _emits(monkeypatch)
    rows = [{"issue_id": tracker.create(conn, "이슈", size="M")}]
    lines = batch.run_merge_hooks(conn, "rk", rows)
    assert lines == ["repo.rk.after-merge: 건너뛰었다 — 선언에 없는 작업이다"]
    assert sent == [] and _runs(conn, "repo.rk.after-merge") == []


# ------------------------------------------------------------------ ⑤ 막힌 저장소

def test_blocked_repo_skips_hooks_with_a_line(conn, monkeypatch, tmp_path):
    """선언이 깨진 저장소(R6)는 훅을 안 돌린다 — 실패로 세면 그 저장소 머지마다 알림이 난다. 건너뜀 한 줄만 남긴다.
    선언을 고치면 다시 돈다(양 상태)."""
    clone = _register(conn, tmp_path, _manifest(_hook()))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    _enable(conn, "repo.rk.after-merge")
    _push_change(clone, "schema = 1\n[[[깨진")
    _approve(conn, "i1155-m", "rk")
    _stub_ok_process(monkeypatch)
    sent = _emits(monkeypatch)
    out = merge_worker.drain(repo="rk")
    assert out["merged"] == 1 and "hook_error" not in out
    (line,) = out["hooks"]["rk"]
    assert line.startswith("rk: 선언을 쓸 수 없어 머지 뒤 작업을 건너뛰었다")
    assert not (clone / "hook.txt").exists()
    assert sent == [] and _runs(conn, "repo.rk.after-merge") == []
    # 고치면 돈다.
    _push_change(clone, _manifest(_hook()))
    batch.sync_repo_jobs(conn, "2026-10-16T02:00:00")   # 탐침 — 막힘이 풀린 판정이 머지 목록에 든다
    _approve(conn, "i1155-n", "rk")
    out = merge_worker.drain(repo="rk")
    assert (clone / "hook.txt").read_text() == "ran\n"
    assert out["hooks"]["rk"] == ["repo.rk.after-merge: 성공 — 종료 0"]


# ------------------------------------------------------------------ session·plugin 갈래

def test_session_hook_launches_in_repo_path(conn, monkeypatch, tmp_path):
    clone = _register(conn, tmp_path, _manifest("""\
        [[on.merge]]
        key = "review"
        action = "session"
        prompt = "머지된 것을 훑어라"
        """))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    _enable(conn, "repo.rk.review")
    iid, _ = _approve(conn, "i1155-o", "rk")
    _stub_ok_process(monkeypatch)
    seen = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda payload, **kw: seen.append((payload, kw)) or ("l", 0, "backgrounded · abcdef12 · x"))
    out = merge_worker.drain(repo="rk")
    (payload, kw), = seen
    first = payload.splitlines()[0]
    assert first == f"rk 에 머지 1건(#{iid})이 들어갔다 — 머지 뒤 작업이다."
    assert payload.endswith("머지된 것을 훑어라") and kw["cwd"] == str(clone)
    (run,) = _runs(conn, "repo.rk.review")
    assert run["ok"] == 1 and "abcdef12" in run["detail"]
    # 세션 작업은 띄운 것까지만 안다 — 「성공」이 아니라 「발사함」(이슈 #2006)
    assert out["hooks"]["rk"][0].startswith("repo.rk.review: 발사함")


def test_session_hook_folded_by_its_gate_says_skipped(conn, monkeypatch, tmp_path):
    """게이트가 접은 세션 훅(`_launch` 가 ok=None)은 초록 행이고 그 줄의 낱말은 「건너뜀」이다(이슈 #20223 r3 판단 65)."""
    _register(conn, tmp_path, _manifest("""\
        [[on.merge]]
        key = "review"
        action = "session"
        prompt = "머지된 것을 훑어라"
        """))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    _enable(conn, "repo.rk.review")
    monkeypatch.setattr(batch, "_launch", lambda *a, **k: (None, "게이트 — 발사 안 함: 볼 것 없음", True))
    lines = batch.run_merge_hooks(conn, "rk", [{"issue_id": tracker.create(conn, "이슈", size="M")}])
    assert lines == ["repo.rk.review: 건너뜀 — 게이트 — 발사 안 함: 볼 것 없음"] and "안 띄움" not in lines[0]
    (run,) = _runs(conn, "repo.rk.review")
    assert run["ok"] == 1


# ------------------------------------------------------------------ ⑥ 락 밖 분리 실행(`detach = true`, 이슈 #2380)

DETACH = 'detach = true'


def _detach_repo(conn, tmp_path, run='["sh", "-c", "echo ran >> hook.txt"]'):
    """`detach = true` 머지 훅 저장소를 등록·동기화하고 행을 켠다 → (클론, 행 id)."""
    clone = _register(conn, tmp_path, _manifest(_hook(run=run, extra=DETACH)))
    batch.sync_repo_jobs(conn, "2026-10-16T01:00:00")
    _enable(conn, "repo.rk.after-merge")
    return clone, _job(conn, "repo.rk.after-merge")["id"]


def _spawns(monkeypatch):
    """`_spawn_repo_job` 대역 — 띄운 순간 저장소 머지 락이 비었는지까지 적는다."""
    seen = []

    def fake(job, slot, sched_id, tip="", **kw):
        free = merge_worker.acquire_lock(job["repo_key"])
        seen.append({"key": job["key"], "slot": slot, "sched": sched_id, "issues": list(kw.get("issues") or ()),
                     "timeout": kw.get("timeout"), "lock_free": free is not None})
        if free is not None:
            free.close()
        return True

    monkeypatch.setattr(batch, "_spawn_repo_job", fake)
    return seen


def _hold_run_lock(jid):
    held = merge_worker._try_flock(batch._merge_hook_lock_path(jid))
    assert held is not None
    return held


def test_detach_hook_runs_outside_merge_lock(conn, monkeypatch, tmp_path):
    """`detach = true` 훅은 락 안에서 돌지 않는다 — 락 안에서는 대기만 세우고, drain 이 락을 놓은 뒤 분리 유닛으로
    한 번 띄운다. 띄우는 순간 저장소 머지 락은 비어 있다(다음 머지가 25분을 기다리지 않는다)."""
    clone, jid = _detach_repo(conn, tmp_path)
    iid, _ = _approve(conn, "i2380-a", "rk")
    _stub_ok_process(monkeypatch)
    real_run = batch.work.run

    def no_command(kind, *a, **k):
        if kind == "command":
            pytest.fail("락 안에서 명령을 돌렸다")
        return real_run(kind, *a, **k)

    monkeypatch.setattr(batch.work, "run", no_command)
    spawned = _spawns(monkeypatch)
    sent = _emits(monkeypatch)
    out = merge_worker.drain(repo="rk")
    assert out["merged"] == 1 and "hook_error" not in out
    assert out["hooks"]["rk"] == ["repo.rk.after-merge: 대기 — 머지 줄 락 밖에서 돈다"]
    assert spawned == [{"key": "repo.rk.after-merge", "slot": "", "sched": None, "issues": [iid],
                        "timeout": 600, "lock_free": True}]
    assert not (clone / "hook.txt").exists()
    j = _job(conn, "repo.rk.after-merge")
    assert j["hook_due"] is None and j["hook_issues"] == "", "띄우며 대기를 비웠다"
    assert _runs(conn, "repo.rk.after-merge") == [], "이력은 자식이 적는다"
    assert sent == []


def test_detach_arms_coalesce_while_run_in_progress(conn, monkeypatch, tmp_path):
    """앞 실행이 도는 동안(작업 실행 락이 잡힘) 들어온 머지 여럿은 대기 하나로 묶인다 — 이슈 번호를 합친다. 앞 실행이
    끝나면 tick 길(`_fire_merge_hook`)이 한 번만 띄운다."""
    _clone, jid = _detach_repo(conn, tmp_path)
    _stub_ok_process(monkeypatch)
    spawned = _spawns(monkeypatch)
    held = _hold_run_lock(jid)
    try:
        i1, _ = _approve(conn, "i2380-b", "rk")
        assert merge_worker.drain(repo="rk")["merged"] == 1
        i2, _ = _approve(conn, "i2380-c", "rk")
        assert merge_worker.drain(repo="rk")["merged"] == 1
        assert spawned == [], "앞 실행이 도는 동안은 띄우지 않는다"
        j = _job(conn, "repo.rk.after-merge")
        assert j["hook_due"] and j["hook_issues"] == f"{i1},{i2}"
        assert batch._fire_merge_hook(conn, j) == (None, "앞 실행이 돌고 있다")
    finally:
        held.close()
    ok, _detail = batch._fire_merge_hook(conn, _job(conn, "repo.rk.after-merge"))
    assert ok is True
    assert [s["issues"] for s in spawned] == [[i1, i2]], "묶인 대기는 한 번에 돈다"
    assert _job(conn, "repo.rk.after-merge")["hook_due"] is None
    # 대기가 비었으면 다시 안 띄운다.
    assert batch.fire_merge_hooks("rk") == []
    assert len(spawned) == 1


def test_detach_child_defers_when_previous_run_holds_lock(conn, monkeypatch, tmp_path):
    """겹쳐 돌지 않는다 — 자식이 작업 실행 락을 못 잡으면 명령을 안 돌리고 대기를 되살리고 미룸을 적는다."""
    clone, jid = _detach_repo(conn, tmp_path)
    iid = tracker.create(conn, "이슈", size="M")
    sent = _emits(monkeypatch)
    held = _hold_run_lock(jid)
    try:
        ok, detail = batch.run_repo_job(jid, "", issues=[iid])
    finally:
        held.close()
    assert ok is None and "앞 실행" in detail
    assert not (clone / "hook.txt").exists()
    j = _job(conn, "repo.rk.after-merge")
    assert j["hook_due"] and j["hook_issues"] == str(iid), "대기를 되살렸다"
    (run,) = _runs(conn, "repo.rk.after-merge")
    assert run["ok"] == 1 and "미뤘다" in run["detail"]
    assert conn.execute("SELECT COUNT(*) FROM work WHERE kind='command'").fetchone()[0] == 0
    assert sent == []


def test_detach_child_success_is_quiet(conn, monkeypatch, tmp_path):
    clone, jid = _detach_repo(conn, tmp_path)
    iid = tracker.create(conn, "이슈", size="M")
    sent = _emits(monkeypatch)
    ok, detail = batch.run_repo_job(jid, "", issues=[iid])
    assert ok is True, detail
    assert (clone / "hook.txt").read_text() == "ran\n"
    assert [r["ok"] for r in _runs(conn, "repo.rk.after-merge")] == [1]
    assert sent == []
    assert not any(r["text"].startswith("[머지 훅") for r in tracker.logs(conn, iid))
    held = _hold_run_lock(jid)       # 끝나면 작업 실행 락을 놓았다
    held.close()
    row = conn.execute("SELECT requested_by, state FROM work WHERE kind='command'").fetchone()
    assert (row["requested_by"], row["state"]) == ("merge-hook:repo.rk.after-merge", "done")


def test_detach_child_failure_reports_like_inline_hook(conn, monkeypatch, tmp_path):
    """분리 실행의 실패도 락 안 훅과 같은 신호다 — 「머지 훅 실패」 알림 한 건(「배치 실패」는 없다), 이슈마다 로그 한 줄."""
    _clone, jid = _detach_repo(conn, tmp_path, run='["sh", "-c", "echo 깨졌다; exit 1"]')
    i1 = tracker.create(conn, "이슈", size="M")
    i2 = tracker.create(conn, "이슈", size="M")
    sent = _emits(monkeypatch)
    ok, detail = batch.run_repo_job(jid, "", issues=[i1, i2])
    assert ok is False and "깨졌다" in detail
    assert [(k, t) for k, t, _kw in sent] == [("batch", "머지 훅 실패")]
    body = sent[0][2]["body"]
    assert "rk" in body and f"#{i1}" in body and f"#{i2}" in body and "종료 1" in body
    for iid in (i1, i2):
        lines = [r["text"] for r in tracker.logs(conn, iid)]
        assert any(t.startswith("[머지 훅 실패] after-merge — 종료 1") for t in lines), lines
    (run,) = _runs(conn, "repo.rk.after-merge")
    assert run["ok"] == 0 and "깨졌다" in run["detail"]


def test_run_due_fires_armed_merge_hook(conn, monkeypatch, tmp_path):
    """tick 이 남은 대기를 줍는다 — 앞 실행이 도는 동안은 대기를 그대로 두고, 끝나면 한 번 띄운다."""
    _clone, jid = _detach_repo(conn, tmp_path)
    iid = tracker.create(conn, "이슈", size="M")
    assert batch.run_merge_hooks(conn, "rk", [{"issue_id": iid}]) == [
        "repo.rk.after-merge: 대기 — 머지 줄 락 밖에서 돈다"]
    spawned = _spawns(monkeypatch)
    sent = _emits(monkeypatch)
    held = _hold_run_lock(jid)
    try:
        assert batch.run_due("2099-01-01T00:00:00") == (0, 0)
    finally:
        held.close()
    assert spawned == [] and _job(conn, "repo.rk.after-merge")["hook_due"], "대기를 남겼다"
    assert batch.run_due("2099-01-01T00:10:00") == (1, 0)
    assert [s["issues"] for s in spawned] == [[iid]]
    assert _job(conn, "repo.rk.after-merge")["hook_due"] is None
    assert sent == []


def test_spawn_repo_job_passes_issues(monkeypatch):
    """묶인 이슈 번호는 `--issues 1,2` 로 자식에게 간다 — 없으면 인자를 안 붙인다(옛 argv 그대로)."""
    from test_repo_jobs import _REAL_SPAWN_REPO_JOB
    seen = []

    class _Done:
        returncode = 0
        stdout = stderr = ""

    monkeypatch.setattr(batch.subprocess, "run", lambda argv, **kw: seen.append(argv) or _Done())
    job = {"id": 9, "key": "repo.rk.after-merge"}
    assert _REAL_SPAWN_REPO_JOB(job, "", None, timeout=3600, issues=[12, 34]) is True
    assert _REAL_SPAWN_REPO_JOB(job, "", None) is True
    with_ids, without = (a[a.index("--") + 1:] for a in seen)
    assert with_ids[2:] == ["--repo-job", "9", "--slot", "", "--issues", "12,34"]
    assert without[2:] == ["--repo-job", "9", "--slot", ""]


def test_detach_spawn_failure_reports_once(conn, monkeypatch, tmp_path):
    """분리 유닛을 못 띄우면 실패 이력과 「머지 훅 실패」 알림 한 건 — 대기는 되살리지 않는다(tick 마다 같은 실패가 난다)."""
    _clone, _jid = _detach_repo(conn, tmp_path)
    iid = tracker.create(conn, "이슈", size="M")
    batch.run_merge_hooks(conn, "rk", [{"issue_id": iid}])
    monkeypatch.setattr(batch, "_spawn_repo_job", lambda *a, **k: False)
    sent = _emits(monkeypatch)
    ok, _detail = batch._fire_merge_hook(conn, _job(conn, "repo.rk.after-merge"))
    assert ok is False
    assert [(k, t) for k, t, _kw in sent] == [("batch", "머지 훅 실패")]
    (run,) = _runs(conn, "repo.rk.after-merge")
    assert run["ok"] == 0
    assert _job(conn, "repo.rk.after-merge")["hook_due"] is None


def test_detach_child_fires_coalesced_arm_after_run(conn, monkeypatch, tmp_path):
    """앞 실행이 도는 동안 묶인 대기는 그 실행이 실행 락을 놓자마자 뜬다 — tick(최대 10분)을 기다리지 않는다(리뷰 반영)."""
    clone, jid = _detach_repo(conn, tmp_path)
    i1 = tracker.create(conn, "이슈", size="M")
    i2 = tracker.create(conn, "이슈", size="M")
    assert batch._arm_merge_hook(conn, jid, [i2], tracker._now())
    seen = _spawns(monkeypatch)
    ok, detail = batch.run_repo_job(jid, "", issues=[i1])
    assert ok is True, detail
    assert (clone / "hook.txt").read_text() == "ran\n"
    assert [s["issues"] for s in seen] == [[i2]], "묶인 대기가 한 번 떴다"
    assert not batch.tracker.batch_job(conn, jid)["hook_due"]


def test_manual_merge_run_without_issues_keeps_batch_signal(conn, monkeypatch, tmp_path):
    """묶인 이슈 없이 손으로 돌린 머지 뒤 작업은 종전 갈래다 — 실패 알림은 「배치 실패」, 요청자는 batch: 다
    (팀 모드에서도 종전처럼 실행기 갈래를 탄다 — 락 밖 발사만 이 머신에 묶는다)."""
    _clone, jid = _detach_repo(conn, tmp_path, run='["sh", "-c", "echo 깨졌다; exit 1"]')
    sent = _emits(monkeypatch)
    ok, _detail = batch.run_repo_job(jid, "")
    assert ok is False
    assert [(k, t) for k, t, _kw in sent] == [("batch", "배치 실패")]
    row = conn.execute("SELECT requested_by FROM work WHERE kind='command'").fetchone()
    assert row["requested_by"] == "batch:repo.rk.after-merge"


def test_fire_drops_arm_when_detach_removed(conn, monkeypatch, tmp_path):
    """대기가 선 뒤 선언에서 `detach` 가 빠지면 분리 실행으로 띄우지 않는다 — 이제 락 안 작업이다(리뷰 반영)."""
    clone, jid = _detach_repo(conn, tmp_path)
    iid = tracker.create(conn, "이슈", size="M")
    assert batch._arm_merge_hook(conn, jid, [iid], tracker._now())
    _push_change(clone, _manifest(_hook()))
    batch.sync_repo_jobs(conn, "2026-10-16T02:00:00")
    seen = _spawns(monkeypatch)
    ok, detail = batch._fire_merge_hook(conn, tracker.batch_job(conn, jid))
    assert ok is None and "detach" in detail
    assert seen == [] and not tracker.batch_job(conn, jid)["hook_due"]
