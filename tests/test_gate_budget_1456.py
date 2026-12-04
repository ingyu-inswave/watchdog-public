"""저장소별 게이트 시한 — 선언 `[gate] timeout`(이슈 #1456).

edge 게이트가 13~15분이 되어 바쁜 날 시한(esq-test 900초)에 걸려 큐가 섰다. esq-test 의 시한을 올리면
워커의 1200초가 먼저 걸리므로 워커 시한도 저장소마다 정할 수 있어야 한다. 그물의 축: ① 선언이 키를
받고 틀린 값은 거절한다 ② spec 에 실린다 ③ 로컬 게이트·임대·화면이 그 값을 쓴다 ④ 키가 없는 저장소는
옛 상수 그대로다(양 상태) ⑤ 수리 프롬프트가 없는 `bin/merge-request` 대신 관제소 CLI 를 가리킨다.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import config  # noqa: E402
import executor  # noqa: E402
import merge_worker  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import conn  # noqa: E402,F401 — fixture 재사용

BASE = """schema = 1
[repo]
label = "X"
base = "develop"
[gate]
cmd = ["bin/esq-test", "--timeout", "1500"]
"""


def _manifest(extra=""):
    return BASE + extra


def test_manifest_accepts_gate_timeout():
    m, err = repos.validate_manifest(_manifest("timeout = 1680\n"), base="develop")
    assert err == "" and m["gate"]["timeout"] == 1680


def test_manifest_rejects_bad_gate_timeout():
    for bad in ("0", "-5", '"1680"', "true", "12.5"):
        m, err = repos.validate_manifest(_manifest(f"timeout = {bad}\n"), base="develop")
        assert m is None and "gate.timeout" in err, (bad, err)


def _spec(extra=""):
    repo_row = {"enabled": 1, "base": "develop", "label": "X", "github": ""}
    er_row = {"local_path": "/x", "manifest_ok": 1, "manifest_text": _manifest(extra)}
    spec, why = repos.spec_of(repo_row, er_row, {})
    assert why == "", why
    return spec


def test_spec_carries_gate_timeout_only_when_declared():
    assert _spec("timeout = 1680\n")["gate_timeout"] == 1680
    assert "gate_timeout" not in _spec()


def test_gate_budget_falls_back_to_constant():
    assert merge_worker.gate_budget({"gate_timeout": 1680}) == 1680
    assert merge_worker.gate_budget({}) == merge_worker.GATE_TIMEOUT_SEC
    assert merge_worker.gate_budget(None) == merge_worker.GATE_TIMEOUT_SEC
    assert merge_worker.gate_budget({"gate_timeout": True}) == merge_worker.GATE_TIMEOUT_SEC


def _capture_gate(monkeypatch):
    seen = []

    def fake(cmd, *a, **kw):
        seen.append(kw["timeout"])
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake)
    return seen


def test_local_gate_uses_declared_budget(monkeypatch):
    seen = _capture_gate(monkeypatch)
    merge_worker._local_gate({"gate": ["bin/esq-test"], "gate_marks": (), "gate_timeout": 1680}, ".", None)
    merge_worker._local_gate({"gate": ["bin/esq-test"], "gate_marks": ()}, ".", None)
    assert seen == [1680, merge_worker.GATE_TIMEOUT_SEC]


def test_local_gate_timeout_message_names_the_budget(monkeypatch):
    def boom(cmd, *a, **kw):
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", boom)
    ok, summary, _ = merge_worker._local_gate(
        {"gate": ["bin/esq-test"], "gate_marks": (), "gate_timeout": 1680}, ".", None)
    assert not ok and summary == "게이트 타임아웃(1680초)"


def test_lease_follows_repo_budget(monkeypatch):
    monkeypatch.setattr(config, "MERGE_REPOS", {"edge": {"gate_timeout": 1680}, "claude": {}})
    assert merge_worker.merge_local_lease_sec("edge") == 1680 + 600
    assert merge_worker.merge_local_lease_sec("claude") == merge_worker.MERGE_LOCAL_LEASE_SEC
    assert merge_worker.merge_local_lease_sec("nope") == merge_worker.MERGE_LOCAL_LEASE_SEC
    assert executor._lease_sec("merge_local", {"repo": "edge"}) == 2280


def test_repair_prompt_points_at_console_cli(conn):  # noqa: F811
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    p = merge_worker.repair_prompt(tracker.merge_req(conn, rid), "gate_red", "x")
    assert f"`{config.CLI_BIN}/merge-request {iid} feature --green" in p
    assert "`bin/merge-request" not in p


def test_remote_client_stops_at_given_budget(monkeypatch):
    """원격 클라이언트는 넘겨받은 예산에서 끊고, 끝 줄이 그 예산을 말한다 — 없으면 옛 상수(양 상태)."""
    monkeypatch.setattr(merge_worker, "REMOTE_KILL_GRACE_SEC", 1)
    for budget, word in ((1680, "1680"), (None, str(merge_worker.GATE_TIMEOUT_SEC))):
        full = budget or merge_worker.GATE_TIMEOUT_SEC
        t0 = merge_worker._clock() - (full - 1)            # 남은 예산 1초
        text, rc = merge_worker._run_remote_client(["sleep", "30"], ".", t0, budget)
        assert rc == 69 and f"게이트 예산({word}초)" in text


def test_remote_gate_passes_and_spends_the_declared_budget(monkeypatch):
    """`_remote_gate` 는 클라이언트에 선언 예산을 넘기고, 인프라 실패 뒤 남은 예산도 같은 값에서 뺀다."""
    now = [1000.0]
    monkeypatch.setattr(merge_worker, "_clock", lambda: now[0])
    seen = {}

    def client(argv, cwd, t0, budget=None):
        seen["budget"] = budget
        now[0] += 1000                                      # 클라이언트가 1000초를 쓰고 인프라로 실패
        return "REMOTE-RUN 인프라 실패\n", 69

    def after(remaining, *a, **kw):
        seen["remaining"] = remaining
        return "hold", 0

    monkeypatch.setattr(merge_worker, "_run_remote_client", client)
    monkeypatch.setattr(merge_worker, "_after_remote_failure", after)
    monkeypatch.setattr(merge_worker, "_save_gate_log", lambda *a, **kw: None)
    spec = {"gate": ["bin/esq-test"], "gate_marks": (), "gate_timeout": 1680,
            "remote": {"client": "bin/remote-run", "args": []}}
    ok, summary, _ = merge_worker._remote_gate(spec, "/tmp", ".", "b", 1, 1000.0)
    assert seen == {"budget": 1680, "remaining": 680} and not ok and summary.startswith("보류")


def test_drain_wall_matches_systemd_unit():
    """패스 상한 상수는 유닛의 TimeoutStartSec 와 같은 값이어야 한다 — 한쪽만 바뀌면 상한이 거짓말이 된다."""
    unit = open(os.path.join(os.path.dirname(__file__), "..", "systemd", "merge-worker.service.in"),
                encoding="utf-8").read()
    assert "TimeoutStartSec=90min" in unit and merge_worker.DRAIN_WALL_SEC == 90 * 60


def _drain_rows(conn, monkeypatch, tmp_path, n, per_gate_sec):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    now = [0.0]
    monkeypatch.setattr(merge_worker, "_clock", lambda: now[0])
    monkeypatch.setattr(merge_worker, "repo_gate_budget", lambda key: 1680)
    iid = tracker.create(conn, "이슈", size="M")
    rids = [tracker.merge_req_create(conn, iid, f"b{i}", "초록") for i in range(n)]
    for r in rids:
        tracker.merge_req_mark(conn, r, "approved", "")
    seen = []

    def fake_process(rid, **_kw):
        seen.append(rid)
        now[0] += per_gate_sec
        tracker.merge_req_mark(tracker.connect(), rid, "merged", "abc")
        return True, "머지", "ok"

    monkeypatch.setattr(merge_worker, "process", fake_process)
    return rids, seen


def test_drain_defers_rows_that_would_cross_the_unit_limit(conn, monkeypatch, tmp_path):  # noqa: F811
    """게이트가 시한(28분)까지 가면 2건 뒤 남은 벽시계(34분)가 시한+여유(33분)는 넘어 3건째도 서고,
    3건 뒤(84분 경과)는 모자라 4건째는 다음 tick 으로 — systemd 90분에 끊기지 않는다. 뒤 행은 approved 그대로."""
    rids, seen = _drain_rows(conn, monkeypatch, tmp_path, 5, 1680)
    out = merge_worker.drain(repo="edge")
    assert seen == rids[:3] and out["deferred"] == rids[3]
    assert [tracker.merge_req(conn, r)["state"] for r in rids[3:]] == ["approved"] * 2


def test_drain_keeps_going_when_gates_are_quick(conn, monkeypatch, tmp_path):  # noqa: F811
    """양 상태 — 게이트가 빠르면(5분) 상한에 안 닿아 전부 민다."""
    rids, seen = _drain_rows(conn, monkeypatch, tmp_path, 5, 300)
    out = merge_worker.drain(repo="edge")
    assert seen == rids and "deferred" not in out
