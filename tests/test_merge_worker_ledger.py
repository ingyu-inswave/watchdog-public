"""머지 워커가 EdgeSquare 트리 단위 게이트 기록을 쓴다(이슈 #1527 Task C3, 설계 4.4·5장).

그물의 축: ① `gate_ledger` 저장소만 기록 CLI(`<게이트 워크트리>/bin/gate-ledger`)를 부르고, 그때는 브랜치가 base 를
담아도 M 에서 기록을 본다 ② skip 은 게이트 없이 머지하고 증적은 plan 의 evidence 그대로다 ③ run 은 게이트를 돌고
green·red·infra 로 닫으며 도는 동안 beat 한다 ④ 남의 실행은 기다리고, 예산이 다하면 `대기:` 로 approved 에 되돌린다
(보류 계수에 넣지 않는다) ⑤ CLI 가 없거나 깨졌으면 옛 규칙이다(브랜치가 base 를 담으면 건너뛴다).

기록 CLI 는 임시 저장소 develop 에 커밋한 가짜 스크립트다(`FAKE_LEDGER`). 동작은 `FAKE_LEDGER_DIR` 의 파일이 정한다 —
plan 의 n 번째 응답(`plan.<n>`, 없으면 `plan.default`), plan 종료코드(`plan-rc`). 모든 호출의 argv 는 `log` 에 한 줄씩,
finish 의 출력 파일은 `finish-out.<n>` 으로 남긴다.
"""
import itertools
import json
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import config  # noqa: E402
import gatelog  # noqa: E402
import merge_worker  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import (  # noqa: E402,F401 — fixture·헬퍼 재사용
    GREEN_OUT, _sh, claude_repo, conn, repo, spec_of,
)
from test_merge_worker_remote import HEADER, _infra_out, _remote, rr  # noqa: E402,F401 — 원격 게이트 가짜

FAKE_LEDGER = r"""#!/bin/sh
d="$FAKE_LEDGER_DIR"
echo "$*" >> "$d/log"
verb="$1"; shift
case "$verb" in
plan)
  n=$(( $(cat "$d/plan-count" 2>/dev/null || echo 0) + 1 ))
  echo "$n" > "$d/plan-count"
  f="$d/plan.$n"; [ -f "$f" ] || f="$d/plan.default"
  t=$(git rev-parse 'HEAD^{tree}' 2>/dev/null)
  [ -f "$f" ] && sed "s/@MTREE@/$t/g" "$f"
  exit "$(cat "$d/plan-rc" 2>/dev/null || echo 0)"
  ;;
beat)
  echo '{"ok": true}'
  ;;
finish)
  n=$(( $(cat "$d/finish-count" 2>/dev/null || echo 0) + 1 ))
  echo "$n" > "$d/finish-count"
  while [ $# -gt 0 ]; do
    if [ "$1" = "--output-file" ]; then cp "$2" "$d/finish-out.$n"; shift; fi
    shift
  done
  echo '{"ok": true, "state": "green"}'
  ;;
esac
"""

KEY = "k" * 64
TOKEN = "t0ken"
MTREE = "@MTREE@"     # 가짜 CLI 가 plan 응답에서 게이트 워크트리(M)의 트리로 바꾼다 — 워커가 skip 을 대조한다(I1)
EVIDENCE = "게이트 기록 재사용 — 2026-11-06T10:00 머지 큐 12 (트리 abcdef1234)"
RUN = {"action": "run", "key": KEY, "token": TOKEN}
SKIP = {"action": "skip", "why": "same-tree", "evidence": EVIDENCE,
        "record": {"state": "green", "owner": "merge:12", "where": "머지 큐 12", "tree": MTREE,
                   "marks": ["  test task : 실행됨", "  jsTest task : 실행됨", "  warInitBuild : 실행됨"]}}
WAIT = {"action": "wait", "key": KEY,
        "record": {"state": "running", "owner": "로컬 esq-test /w/x(pid 7)", "where": "타워 로컬"}}
RED_OUT = GREEN_OUT.replace("종료코드  : 0", "종료코드  : 1")


@pytest.fixture
def led(tmp_path, monkeypatch):
    d = tmp_path / "ledger"
    d.mkdir()
    monkeypatch.setenv("FAKE_LEDGER_DIR", str(d))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "gate_ledger", True)
    monkeypatch.setattr(merge_worker, "LEDGER_POLL_SEC", 0)
    return d


def _commit_cli(repo, on_feature_too=False):
    """가짜 기록 CLI 를 develop 에 커밋한다(게이트 워크트리가 M 에서 얻는다). on_feature_too 면 feature 가
    develop 을 담게 develop 을 feature 로 머지한다(base_is_merged 가 참인 상태)."""
    cli = repo / "bin" / "gate-ledger"
    cli.parent.mkdir(exist_ok=True)
    cli.write_text(FAKE_LEDGER)
    cli.chmod(0o755)
    _sh(repo, "checkout", "develop")
    _sh(repo, "add", "bin/gate-ledger")
    _sh(repo, "commit", "-m", "가짜 gate-ledger")
    if on_feature_too:
        _sh(repo, "checkout", "feature")
        _sh(repo, "merge", "--no-ff", "develop", "-m", "develop 담기")
        _sh(repo, "checkout", "develop")


def _plans(d, *plans, default=None):
    for i, p in enumerate(plans, 1):
        (d / f"plan.{i}").write_text(p if isinstance(p, str) else json.dumps(p, ensure_ascii=False) + "\n")
    if default is not None:
        (d / "plan.default").write_text(json.dumps(default, ensure_ascii=False) + "\n")


def _log(d):
    p = d / "log"
    return p.read_text().splitlines() if p.exists() else []


def _gate(monkeypatch, out=GREEN_OUT, rc=0, action=None):
    calls = []

    def fake_run(cmd, *args, **kwargs):
        calls.append(kwargs)
        if action is not None:
            action(kwargs)
        return subprocess.CompletedProcess(cmd, rc, stdout=out, stderr="")

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    return calls


def _approved_row(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    return rid


def _side_effects(monkeypatch):
    notes, launched = [], []
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, msg, **kw: notes.append((title, msg)))
    monkeypatch.setattr(merge_worker, "launch_repair", lambda *a, **kw: launched.append(a))
    return notes, launched


def _finishes(d):
    return [ln for ln in _log(d) if ln.startswith("finish ")]


# ── 생략 ───────────────────────────────────────────────────────────────────

def test_ledger_skip_merges_without_gate(repo, conn, led, monkeypatch):
    _commit_cli(repo)
    _plans(led, SKIP)
    gate = _gate(monkeypatch)
    notes, launched = _side_effects(monkeypatch)
    rid = _approved_row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "ok", summary
    assert gate == [], "기록 초록이면 게이트를 돌지 않는다"
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "merged"
    iid = row["issue_id"]
    texts = [e["text"] for e in tracker.logs(conn, iid)]
    done = [t for t in texts if t.startswith("[머지 완료]")]
    assert len(done) == 1 and "게이트 기록 재사용" in done[0], texts
    assert done[0].count("게이트 기록 재사용") == 1, "evidence 를 그대로 쓴다 — 접두를 두 번 붙이지 않는다(R5)"
    assert EVIDENCE in done[0]
    log = gatelog.read(rid) or ""
    assert EVIDENCE in log
    for mark in config.MERGE_REPOS["edge"]["gate_marks"]:
        assert mark not in log, "기록의 판정 줄을 게이트 로그에 옮겨 적지 않는다"
    plan = [ln for ln in _log(led) if ln.startswith("plan ")]
    assert len(plan) == 1
    assert f"--owner merge:{rid} --where 머지 큐 {rid} --base " in plan[0]
    assert plan[0].endswith("--rerun-red --")
    assert _finishes(led) == [], "생략은 기록을 쓰지 않는다"
    assert launched == []


def test_ledger_skip_run_gate_returns_m(repo, led, monkeypatch):
    _commit_cli(repo)
    _plans(led, SKIP)
    _gate(monkeypatch)
    base_tip = _sh(repo, "rev-parse", "develop")
    ok, summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop", 5)
    assert ok is True and summary == EVIDENCE
    assert set(gated) == {"merge", "base", "branch", "skip"} and gated["skip"] == "same-tree"
    assert gated["base"] == base_tip and gated["branch"] == _sh(repo, "rev-parse", "feature")
    plan = [ln for ln in _log(led) if ln.startswith("plan ")][0]
    assert f"--base {base_tip}" in plan


def test_ledger_skip_evidence_is_plained(repo, led, monkeypatch):
    """CLI 가 판정 문자열이 든 evidence 를 내도 증적에서는 깨진다 — 증적이 초록 게이트처럼 읽히지 않게."""
    _commit_cli(repo)
    _plans(led, dict(SKIP, evidence="게이트 기록 재사용 — test task : 실행됨\n둘째 줄"))
    _gate(monkeypatch)
    ok, summary, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 6)
    assert ok is True
    assert "test task : 실행됨" not in summary and "\n" not in summary
    assert summary.startswith("게이트 기록 재사용")


# ── skip 독립 대조(최종 리뷰 I1) — CLI 는 머지하려는 브랜치의 판이라 그 skip 을 워커가 다시 잰다 ──────────

def _skip_with(**record):
    return dict(SKIP, record=dict(SKIP["record"], **record))


def test_ledger_skip_matching_record_still_skips(repo, led, monkeypatch, capsys):
    """대조가 맞으면 여전히 생략한다 — 늘 도는 쪽으로 되돌아가지 않았다."""
    _commit_cli(repo)
    _plans(led, SKIP)
    gate = _gate(monkeypatch)
    ok, summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop", 7)
    assert ok is True and summary == EVIDENCE and gate == []
    assert gated["skip"] == "same-tree"
    assert "믿지 않는다" not in capsys.readouterr().err


@pytest.mark.parametrize("bad, why", [
    (_skip_with(tree="0" * 40), "트리"),
    (_skip_with(tree=None), "트리"),
    (_skip_with(marks=["  test task : 실행됨", "  jsTest task : 실행됨"]), "판정 줄 1개"),
    (_skip_with(marks=[]), "판정 줄 3개"),
    (_skip_with(state="red"), "green 이 아니다"),
    (_skip_with(state="running"), "green 이 아니다"),
    (dict(SKIP, record="green"), "dict 가 아니다"),
    (dict(SKIP, why="whatever"), "모르는 생략 근거"),
], ids=["tree-differs", "tree-missing", "one-mark-missing", "marks-empty", "state-red", "state-running",
        "record-not-dict", "unknown-why"])
def test_ledger_skip_mismatch_runs_gate(repo, led, monkeypatch, capsys, bad, why):
    """skip 의 기록이 워커가 잰 것과 어긋나면 게이트를 돈다 — 기록 없이(claim 이 없으니 finish 도 없다)."""
    _commit_cli(repo)
    _plans(led, bad)
    gate = _gate(monkeypatch)
    ok, summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop", 8)
    assert ok is True and len(gate) == 1, "믿지 못한 skip 은 게이트를 돈다"
    assert not summary.startswith(merge_worker.LEDGER_REUSE_HEAD)
    assert "skip" not in gated
    assert _finishes(led) == []
    err = capsys.readouterr().err
    assert "게이트 기록 skip 을 믿지 않는다(큐 8)" in err and why in err, err


def test_ledger_skip_mismatch_on_base_merged_branch_runs_gate(repo, conn, led, monkeypatch):
    """브랜치가 base 를 담았어도 믿지 못한 skip 은 옛 생략(`("old",)`)이 아니라 게이트로 간다."""
    _commit_cli(repo, on_feature_too=True)
    assert merge_worker.base_is_merged(str(repo), "develop", "feature")
    _plans(led, _skip_with(tree="0" * 40))
    gate = _gate(monkeypatch)
    _side_effects(monkeypatch)
    rid = _approved_row(conn)
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "ok", summary
    assert len(gate) == 1, "옛 규칙으로 흘러 무게이트 머지되면 안 된다"
    texts = [e["text"] for e in tracker.logs(conn, tracker.merge_req(conn, rid)["issue_id"])]
    assert not any("게이트 기록 재사용" in t for t in texts), texts


def _allow_skip(sha, tree):
    return dict(SKIP, why="allow:" + sha[:10], record=dict(SKIP["record"], tree=tree),
                evidence=EVIDENCE + " · 허용 목록 diff 1개 from " + sha[:10])


def test_ledger_allow_skip_matching_record_skips(repo, led, monkeypatch):
    _commit_cli(repo)
    base_tip = _sh(repo, "rev-parse", "develop")
    _plans(led, _allow_skip(base_tip, _sh(repo, "rev-parse", "develop^{tree}")))
    gate = _gate(monkeypatch)
    ok, summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop", 9)
    assert ok is True and gate == [] and summary.startswith(merge_worker.LEDGER_REUSE_HEAD)
    assert gated["skip"] == "allow"


def test_ledger_allow_skip_tree_differs_runs_gate(repo, led, monkeypatch, capsys):
    """허용 목록 근원의 트리가 아니라 M 의 트리를 담은 기록이면 믿지 않는다."""
    _commit_cli(repo)
    base_tip = _sh(repo, "rev-parse", "develop")
    _plans(led, _allow_skip(base_tip, MTREE))
    gate = _gate(monkeypatch)
    ok, _s, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 10)
    assert ok is True and len(gate) == 1
    assert "트리" in capsys.readouterr().err


def test_ledger_allow_skip_source_not_base_ancestor_runs_gate(repo, led, monkeypatch, capsys):
    """근원 sha 가 base 끝의 조상이 아니면(여기선 브랜치 끝) 트리가 맞아도 믿지 않는다."""
    _commit_cli(repo)
    tip = _sh(repo, "rev-parse", "feature")
    _plans(led, _allow_skip(tip, _sh(repo, "rev-parse", "feature^{tree}")))
    gate = _gate(monkeypatch)
    ok, _s, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 11)
    assert ok is True and len(gate) == 1
    assert "조상이 아니다" in capsys.readouterr().err


# ── 실행과 기록 ─────────────────────────────────────────────────────────────

def test_ledger_run_records_green(repo, conn, led, monkeypatch):
    _commit_cli(repo)
    _plans(led, RUN)
    gate = _gate(monkeypatch)
    _side_effects(monkeypatch)
    rid = _approved_row(conn)
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "ok", summary
    assert len(gate) == 1
    fin = _finishes(led)
    assert len(fin) == 1 and fin[0].startswith(f"finish {KEY} {TOKEN} --state green"), fin
    assert f"--where 머지 큐 {rid}" in fin[0]
    out = (led / "finish-out.1").read_text()
    for mark in config.MERGE_REPOS["edge"]["gate_marks"]:
        assert mark in out


def test_ledger_run_records_red_and_infra(repo, conn, led, monkeypatch):
    _commit_cli(repo)
    _plans(led, RUN, RUN, RUN, RUN)
    _side_effects(monkeypatch)
    # 빨강 — gate_verdict 가 판정했다
    _gate(monkeypatch, out=RED_OUT, rc=1)
    ok, summary, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is False and summary == "게이트 종료코드 1"
    # 인프라 — 시한 초과
    def timeout(_kw):
        raise subprocess.TimeoutExpired(["bin/esq-test"], 1, output="반쯤", stderr="")
    _gate(monkeypatch, action=timeout)
    ok, summary, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 2)
    assert ok is False and "타임아웃" in summary
    # 인프라 — 게이트 명령을 못 돌렸다(빨강으로 접히지만 결과가 아니다)
    def oserr(_kw):
        raise FileNotFoundError("bin/esq-test")
    _gate(monkeypatch, action=oserr)
    ok, summary, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 3)
    assert ok is False and summary.startswith("게이트 명령을 못 돌렸다")
    # 인프라 — 예외가 새도 finally 에서 닫는다
    def boom(_kw):
        raise RuntimeError("워커 버그")
    _gate(monkeypatch, action=boom)
    with pytest.raises(RuntimeError):
        merge_worker.run_gate(spec_of(), "feature", "develop", 4)
    states = [ln.split("--state ")[1].split()[0] for ln in _finishes(led)]
    assert states == ["red", "infra", "infra", "infra"], _finishes(led)
    assert "test task" in (led / "finish-out.1").read_text(), "빨강도 출력을 넘긴다(요약을 기록이 뽑는다)"


def test_ledger_green_after_branch_moved_still_records_green(repo, led, monkeypatch):
    """게이트 초록 뒤 브랜치가 움직여 보류가 되어도 그 트리는 초록이었다 — 기록은 green 이다."""
    _commit_cli(repo)
    _plans(led, RUN)

    def move(_kw):
        late = _sh(repo, "commit-tree", "feature^{tree}", "-p", "feature", "-m", "늦은 커밋")
        _sh(repo, "update-ref", "refs/heads/feature", late)
    _gate(monkeypatch, action=move)
    ok, summary, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 9)
    assert ok is False and summary.startswith("보류: 게이트 도중 브랜치가 움직였다")
    assert "--state green" in _finishes(led)[0]


def test_beater_beats_during_local_gate(repo, led, monkeypatch):
    _commit_cli(repo)
    _plans(led, RUN)
    monkeypatch.setattr(merge_worker, "LEDGER_BEAT_SEC", 0.05)
    beats_during = []

    def slow(_kw):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            if sum(1 for ln in _log(led) if ln.startswith("beat ")) >= 2:
                break
            time.sleep(0.02)
        beats_during.append(sum(1 for ln in _log(led) if ln.startswith("beat ")))
    _gate(monkeypatch, action=slow)
    ok, _s, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 8)
    assert ok is True
    assert beats_during[0] >= 2, _log(led)
    assert all(ln == f"beat {KEY} {TOKEN}" for ln in _log(led) if ln.startswith("beat "))
    # 끝난 뒤에는 멈춘다
    after = sum(1 for ln in _log(led) if ln.startswith("beat "))
    time.sleep(0.3)
    assert sum(1 for ln in _log(led) if ln.startswith("beat ")) <= after + 1
    assert not any(t.name == "gate-ledger-beat" and t.is_alive() for t in threading.enumerate())


def test_beater_event_stops_thread(tmp_path, monkeypatch):
    monkeypatch.setattr(merge_worker, "LEDGER_BEAT_SEC", 0.01)
    calls = []
    monkeypatch.setattr(merge_worker, "_ledger_call",
                        lambda temp, args, timeout=60: calls.append(args) or {"ok": True})
    stop = merge_worker._ledger_beater(str(tmp_path), KEY, TOKEN)
    time.sleep(0.1)
    stop.set()
    time.sleep(0.05)
    n = len(calls)
    time.sleep(0.1)
    assert n >= 2 and len(calls) == n
    assert calls[0] == ["beat", KEY, TOKEN]


# ── 기다림 ─────────────────────────────────────────────────────────────────

def test_ledger_wait_then_skip(repo, conn, led, monkeypatch):
    _commit_cli(repo)
    _plans(led, WAIT, WAIT, SKIP)
    gate = _gate(monkeypatch)
    _side_effects(monkeypatch)
    monkeypatch.setattr(merge_worker, "_clock", itertools.count(0, 1).__next__)
    rid = _approved_row(conn)
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "ok", summary
    assert gate == []
    assert sum(1 for ln in _log(led) if ln.startswith("plan ")) == 3


def test_ledger_wait_budget_exhausted_is_wait_not_hold(repo, conn, led, monkeypatch):
    _commit_cli(repo)
    _plans(led, default=WAIT)
    gate = _gate(monkeypatch)
    notes, launched = _side_effects(monkeypatch)
    budget = merge_worker.gate_budget(spec_of())
    # 부를 때마다 예산의 절반씩 간다 — 세 번째 확인에서 예산이 다한다
    monkeypatch.setattr(merge_worker, "_clock", itertools.count(0, budget // 2 + 1).__next__)
    rid = _approved_row(conn)
    seen = []
    for _ in range(4):
        _ok, summary, verdict = merge_worker.process(rid)
        row = tracker.merge_req(conn, rid)
        seen.append((verdict, row["state"], row["detail"]))
    for verdict, state, detail in seen:
        assert (verdict, state) == ("held", "approved"), seen
        assert detail.startswith("대기:") and "보류(" not in detail, detail
        assert "로컬 esq-test /w/x(pid 7)" in detail
    assert len({d for _v, _s, d in seen}) == 1, "같은 문안이다(알림 중복 억제의 전제)"
    assert [t for t, _m in notes] == ["머지 대기"], "같은 문안이면 다시 알리지 않는다"
    assert gate == [] and launched == []
    assert not tracker.setting_get(conn, merge_worker.halt_key("edge"), "")


def test_ledger_wait_then_run_without_share_is_wait(repo, led, monkeypatch):
    _commit_cli(repo)
    _plans(led, WAIT, RUN)
    gate = _gate(monkeypatch)
    budget = merge_worker.gate_budget(spec_of())
    share = merge_worker.remote_local_share(spec_of())
    # 첫 확인 뒤 남은 예산이 몫보다 작아진다
    monkeypatch.setattr(merge_worker, "_clock",
                        itertools.chain([0, 0], itertools.repeat(budget - share + 5)).__next__)
    ok, summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop", 3)
    assert ok is False and summary.startswith("대기: 남의 실행 뒤 예산 부족"), summary
    assert gated is None and gate == []
    fin = _finishes(led)
    assert len(fin) == 1 and "--state infra" in fin[0], "잡은 claim 은 놓는다 — 남이 300초 기다리지 않게"


def test_ledger_wait_then_run_with_share_runs_with_remaining(repo, led, monkeypatch):
    _commit_cli(repo)
    _plans(led, WAIT, RUN)
    gate = _gate(monkeypatch)
    budget = merge_worker.gate_budget(spec_of())
    share = merge_worker.remote_local_share(spec_of())
    back = budget - share - 100
    monkeypatch.setattr(merge_worker, "_clock",
                        itertools.chain([0, 0], itertools.repeat(back)).__next__)
    ok, summary, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 3)
    assert ok is True, summary
    assert len(gate) == 1 and gate[0]["timeout"] == budget - back, "기다린 시간은 예산에서 빠진다"
    assert "--state green" in _finishes(led)[0]


def test_ledger_wait_then_worker_timeout_holds(repo, led, monkeypatch):
    """남의 실행을 기다리고 난 로컬 게이트는 몫에 여유가 몇 초뿐이라 워커 시한에 먼저 걸릴 수 있다 — 빨강이 아니라 보류다(이슈 #2596)."""
    _commit_cli(repo)
    _plans(led, WAIT, RUN)

    def late(kw):
        raise subprocess.TimeoutExpired("bin/esq-test", kw["timeout"])
    _gate(monkeypatch, action=late)
    ok, summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop", 3)
    assert ok is False and summary.startswith("보류: 같은 트리의 다른 실행을 기다린 뒤") and gated is None, summary
    assert "--state infra" in _finishes(led)[0]


# ── 옛 규칙으로 물러남 ───────────────────────────────────────────────────────

def test_ledger_cli_missing_falls_back(repo, conn, led, monkeypatch):
    """임시 워크트리에 CLI 가 없다(EdgeSquare 머지 전) — 옛 규칙. 브랜치가 base 를 담으면 게이트를 건너뛴다."""
    gate = _gate(monkeypatch)
    _side_effects(monkeypatch)
    rid = _approved_row(conn)
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "ok", summary
    assert gate == [] and _log(led) == []
    assert tracker.merge_req(conn, rid)["state"] == "merged"


def test_ledger_cli_missing_base_moved_runs_gate(repo, conn, led, monkeypatch):
    _sh(repo, "checkout", "develop")
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", "."); _sh(repo, "commit", "-m", "base moves")
    gate = _gate(monkeypatch)
    _side_effects(monkeypatch)
    rid = _approved_row(conn)
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "ok", summary
    assert len(gate) == 1


@pytest.mark.parametrize("out,rc", [
    ("not json\n", 0),
    (json.dumps(RUN) + "\n", 1),
    ("[1, 2]\n", 0),
    (json.dumps({"action": "run"}) + "\n", 0),               # key·token 빠짐
    (json.dumps({"action": "skip", "evidence": "다른 글"}) + "\n", 0),
    (json.dumps({"action": "teleport"}) + "\n", 0),
])
def test_ledger_cli_garbage_falls_back(repo, conn, led, monkeypatch, out, rc):
    _commit_cli(repo, on_feature_too=True)
    _plans(led, out)
    (led / "plan-rc").write_text(str(rc))
    gate = _gate(monkeypatch)
    _side_effects(monkeypatch)
    rid = _approved_row(conn)
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "ok", summary
    assert gate == [], "브랜치가 base 를 담았으니 옛 규칙대로 건너뛴다"
    assert _finishes(led) == []
    assert tracker.merge_req(conn, rid)["state"] == "merged"


def test_ledger_off_runs_gate_unrecorded(repo, led, monkeypatch):
    """CLI 가 돌아 off·run-unrecorded 라고 답하면 기록 없이 게이트를 돈다."""
    _commit_cli(repo)
    _plans(led, {"action": "off", "why": "스냅샷 폴백: x"},
           {"action": "run-unrecorded", "why": "y"})
    gate = _gate(monkeypatch)
    for rid in (1, 2):
        ok, _s, _g = merge_worker.run_gate(spec_of(), "feature", "develop", rid)
        assert ok is True
    assert len(gate) == 2 and _finishes(led) == []


def test_base_merged_but_no_record_runs_gate(repo, conn, led, monkeypatch):
    _commit_cli(repo, on_feature_too=True)
    assert merge_worker.base_is_merged(str(repo), "develop", "feature")
    _plans(led, RUN)
    gate = _gate(monkeypatch)
    _side_effects(monkeypatch)
    rid = _approved_row(conn)
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "ok", summary
    assert len(gate) == 1, "기록이 없으면 브랜치가 base 를 담았어도 돈다"
    assert "--state green" in _finishes(led)[0]


def test_claude_repo_untouched(claude_repo, conn, tmp_path, monkeypatch):
    d = tmp_path / "ledger"
    d.mkdir()
    monkeypatch.setenv("FAKE_LEDGER_DIR", str(d))
    cli = claude_repo / "bin" / "gate-ledger"
    cli.parent.mkdir(exist_ok=True)
    cli.write_text(FAKE_LEDGER)
    cli.chmod(0o755)
    _sh(claude_repo, "checkout", "main")
    _sh(claude_repo, "add", "bin/gate-ledger")
    _sh(claude_repo, "commit", "-m", "가짜 gate-ledger")
    _plans(d, SKIP)
    assert not config.MERGE_REPOS["claude"].get("gate_ledger")
    gate = _gate(monkeypatch, out="[claude-test] 판정 : RED\n", rc=1)
    _side_effects(monkeypatch)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록", repo="claude")
    tracker.merge_req_mark(conn, rid, "approved", "")
    merge_worker.process(rid)
    assert _log(d) == [], "gate_ledger 가 없는 저장소는 plan 을 부르지 않는다"
    assert len(gate) == 1


# ── 작은 부품 ───────────────────────────────────────────────────────────────

def test_gate_env_has_ledger_off():
    assert merge_worker._gate_env()["ESQ_GATE_LEDGER"] == "off"


def test_ledger_call_none_cases(tmp_path):
    t = tmp_path / "w"
    (t / "bin").mkdir(parents=True)
    assert merge_worker._ledger_call(str(t), ["plan"]) is None          # 없다
    cli = t / "bin" / "gate-ledger"
    cli.write_text("#!/bin/sh\necho '{\"ok\": true}'\n")
    assert merge_worker._ledger_call(str(t), ["beat"]) is None          # 실행 권한 없음
    cli.chmod(0o755)
    assert merge_worker._ledger_call(str(t), ["beat"]) == {"ok": True}
    cli.write_text("#!/bin/sh\nsleep 5\n")
    assert merge_worker._ledger_call(str(t), ["beat"], timeout=0.2) is None


# ── 리뷰 1회차(rc 124·보류 계수·원격 갈래) ───────────────────────────────────────

def test_ledger_rc124_gate_is_infra_not_red(repo, led, monkeypatch):
    """edge 게이트는 `bin/esq-test --timeout 1800` 이라 스스로 시한에 끊기면 124 로 끝나고 출력에 그 종료코드가 남는다.
    결과가 아니니 요약은 보류이고 기록은 infra(지움)다(이슈 #2596). 1 의 빨강은 그대로 red 다."""
    _commit_cli(repo)
    _plans(led, RUN, RUN)
    _gate(monkeypatch, out=GREEN_OUT.replace("종료코드  : 0", "종료코드  : 124"), rc=124)
    ok, summary, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 1)
    assert ok is False and summary == merge_worker.GATE_LATE_HOLD
    _gate(monkeypatch, out=RED_OUT, rc=1)
    ok, summary, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 2)
    assert ok is False and summary == "게이트 종료코드 1"
    states = [ln.split("--state ")[1].split()[0] for ln in _finishes(led)]
    assert states == ["infra", "red"], _finishes(led)


def _gate_sequence(monkeypatch, summaries):
    it = iter(summaries)
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None, **kw: (False, next(it)))


WAIT_TEXT = "대기: 같은 트리를 merge:9 가 돌리는 중 — 게이트 예산(3390초)을 다 기다렸다, 다음 차례에 다시 본다"


def test_wait_keeps_hold_count(repo, conn, led, monkeypatch):
    """보류 → 대기 → 보류 는 2/3 이다 — 대기는 계수를 늘리지도 지우지도 않는다."""
    _gate_sequence(monkeypatch, ["보류: X", WAIT_TEXT, "보류: X"])
    _side_effects(monkeypatch)
    rid = _approved_row(conn)
    details = []
    for _ in range(3):
        merge_worker.process(rid)
        details.append(tracker.merge_req(conn, rid)["detail"])
    assert details[0] == "보류(1/3): X"
    assert details[1].startswith("대기:") and "보류(" not in details[1], details[1]
    assert details[2] == "보류(2/3): X", details


def test_alternating_hold_and_wait_reaches_hold_limit(repo, conn, led, monkeypatch):
    _gate_sequence(monkeypatch, ["보류: X", WAIT_TEXT, "보류: X", WAIT_TEXT, "보류: X"])
    notes, launched = _side_effects(monkeypatch)
    rid = _approved_row(conn)
    seen = []
    for _ in range(5):
        _ok, _s, verdict = merge_worker.process(rid)
        row = tracker.merge_req(conn, rid)
        seen.append((verdict, row["state"], row["detail"]))
    assert [v for v, _st, _d in seen] == ["held", "held", "held", "held", "contention"], seen
    assert seen[3][2].startswith("대기:") and "보류(" not in seen[3][2]
    assert seen[4][1] == "failed" and seen[4][2].startswith(merge_worker._HOLDS_PREFIX)
    assert launched == []


def test_wait_kept_holds_tail_roundtrip():
    assert merge_worker._next_hold(f"{WAIT_TEXT} · 보류 2/3 유지", "보류: y") == (3, "y", None)
    assert merge_worker._next_hold(WAIT_TEXT, "보류: y") == (1, "y", None)
    assert merge_worker._wait_kept_holds("처리 중 · 보류 2/3 유지") == 0, "대기 detail 만 꼬리를 읽는다"


def test_ledger_remote_green_records_green(rr, repo, led, monkeypatch):
    _commit_cli(repo)
    _plans(led, RUN)
    _remote(rr, HEADER + GREEN_OUT, 0)
    local = _gate(monkeypatch)
    ok, summary, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 21)
    assert ok is True, summary
    assert local == [], "원격이 답했으면 로컬은 돌지 않는다"
    fin = _finishes(led)
    assert len(fin) == 1 and fin[0].startswith(f"finish {KEY} {TOKEN} --state green"), fin
    assert fin[0].endswith("--where 머지 큐 21 · 원격")
    out = (led / "finish-out.1").read_text()
    for mark in config.MERGE_REPOS["edge"]["gate_marks"]:
        assert mark in out


def test_ledger_remote_infra_then_local_fallback_single_finish(rr, repo, led, monkeypatch):
    _commit_cli(repo)
    _plans(led, RUN, RUN)
    _remote(rr, HEADER + _infra_out("143 에 닿지 않음"), 69)
    local = _gate(monkeypatch, out=RED_OUT, rc=1)
    ok, summary, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 22)
    assert ok is False and "로컬 폴백 게이트" in summary, summary
    assert len(local) == 1
    fin = _finishes(led)
    assert len(fin) == 1 and "--state red" in fin[0] and fin[0].endswith("--where 머지 큐 22 · 타워 로컬"), fin
    out = (led / "finish-out.1").read_text()
    assert "REMOTE-RUN 인프라 실패" not in out, "판정한 로컬 출력만 넘긴다 — 원격 사유 머리는 섞지 않는다"
    # 폴백 로컬이 초록이면 green 하나
    _remote(rr, HEADER + _infra_out("143 에 닿지 않음"), 69)
    _gate(monkeypatch)
    ok, summary, _g = merge_worker.run_gate(spec_of(), "feature", "develop", 23)
    assert ok is True, summary
    fin = _finishes(led)
    assert len(fin) == 2 and "--state green" in fin[1]
