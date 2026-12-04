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
