"""머지 워커의 원격 게이트(이슈 #803) — 예산 셋, 보류 갈래와 3회 경합, 비교 교체, 원격 호스트 차단 가드.

그물의 축: ① 원격 클라이언트의 0·1·2 는 게이트 그대로이고 그 밖은 빨강이 아니다 — 남은
예산으로 로컬 한 번을 돌거나 보류한다 ② 게이트 예산을 넘긴 클라이언트는 그룹째 SIGTERM,
유예 뒤 SIGKILL 로 거두고 보류로 남긴다(큐를 세우지 않는다) ③ 초록의 브랜치 전진은 게이트
워크트리를 만든 끝과의 비교 교체라, 게이트 도중 들어온 커밋을 떨어뜨리지 않는다 ④ 보류는
detail 의 `보류(k/3):` 로 세고 세 번째는 경합이다 ⑤ 이 스위트는 설정에 든 실제 원격 호스트에 닿지 못한다.

원격 클라이언트는 게이트 워크트리에 커밋된 가짜 스크립트다(`FAKE_CLIENT`). 동작은
`FAKE_RR_DIR` 의 파일이 정한다 — 출력(out), 종료코드(rc), 브랜치 옮기기(move-branch),
멈춤(hang), SIGTERM 무시(ignore-term).
"""
import fcntl
import itertools
import os
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402
from helpers import claude_home_root, needs_claude_home  # noqa: E402

import config  # noqa: E402
import gatelog  # noqa: E402
import merge_worker  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import (  # noqa: E402,F401 — fixture·헬퍼 재사용
    CLAUDE_GREEN, GREEN_OUT, _sh, _slow_hook, claude_repo, conn, repo, spec_of,
)

FAKE_CLIENT = """#!/bin/sh
# 가짜 remote-run — 동작은 FAKE_RR_DIR 의 파일이 정한다
d="$FAKE_RR_DIR"
echo "$@" > "$d/argv"
echo $$ > "$d/pid"
[ -f "$d/move-branch" ] && git -C "$FAKE_RR_REPO" update-ref refs/heads/feature "$(cat "$d/move-branch")"
[ -f "$d/ignore-term" ] && trap '' TERM
[ -f "$d/hang" ] && { sleep 60 & echo $! > "$d/sleep-pid"; wait; }
cat "$d/out" 2>/dev/null
exit "$(cat "$d/rc" 2>/dev/null || echo 0)"
"""

# 가짜 esq-test — 시한 검사용. 실제 esq-test 의 `timeout … gradle` 자리에 sleep 자식을 둔다.
# 그 자식은 TERM 을 무시하고 stdout 파이프를 쥔 채 남으므로, bash 만 죽이는 구현에선 산다.
FAKE_GATE = """#!/bin/sh
d="$FAKE_RR_DIR"
echo $$ > "$d/gate-pid"
echo "gradle 도는 중"
sh -c 'trap "" TERM; echo $$ > "$1/gate-sleep-pid"; exec sleep 60' x "$d" &
wait
"""

HEADER = "REMOTE-RUN id=r260930-101010-abcdef sha=1234567890 tree=0987654321 kind=esq-test\n"
# gate_verdict 가 GREEN_OUT 에 내는 요약 — 폴백이 아닌 경로는 이 글이 바이트 그대로다.
GREEN_SUMMARY = ("게이트 초록(종료코드 0 · test task : 실행됨 · jsTest task : 실행됨 · "
                 "warInitBuild : 실행됨)")
RED_OUT = GREEN_OUT.replace("종료코드  : 0", "종료코드  : 1")
# 로컬 폴백 표지(`_fallback_note`) — 단골 사유로
FB = "로컬 폴백 게이트(원격 인프라 실패: 143 에 닿지 않음)"


def _infra_out(reason):
    """제출 뒤 69 의 출력 모양(EdgeSquare `tools/remote-run/lines.py`) — 끝 줄 바로 앞에 결과
    디렉터리 본문 줄이 있다."""
    return ("REMOTE-RUN 결과 디렉터리: /tmp/remote-run-state/runs/r260930-101010-abcdef\n"
            f"REMOTE-RUN 인프라 실패 — {reason}. 빨강이 아니다. 다시 부르면 새로 제출한다 "
            "(exit 69)\n")


@pytest.fixture
def rr(repo, tmp_path, monkeypatch):
    """원격이 켜진 상태. develop 에 가짜 클라이언트를 커밋해 base 를 전진시키고(게이트
    워크트리가 선병합으로 클라이언트를 얻는다), 타워 설정을 있는 tmp 파일로 둔다."""
    d = tmp_path / "rr"
    d.mkdir()
    client = repo / "bin" / "remote-run"
    client.parent.mkdir()
    client.write_text(FAKE_CLIENT)
    client.chmod(0o755)
    _sh(repo, "add", ".")
    _sh(repo, "commit", "-m", "가짜 remote-run")
    conf = tmp_path / "remote-run-config.json"
    conf.write_text("{}\n")
    monkeypatch.setattr(merge_worker, "REMOTE_RUN_CONFIG", str(conf))
    monkeypatch.setattr(merge_worker, "REMOTE_RUN_OFF", str(tmp_path / "remote-run-off"))
    monkeypatch.setattr(merge_worker, "REMOTE_RUN_SEM_A",
                        str(tmp_path / "remote-run-state" / "local-a.lock"))
    monkeypatch.setenv("FAKE_RR_DIR", str(d))
    monkeypatch.setenv("FAKE_RR_REPO", str(repo))
    return d


def _remote(d, out="", rc=0, **flags):
    """가짜 클라이언트의 다음 동작. flags 의 이름은 파일 이름이다(`_` 는 `-`)."""
    (d / "out").write_text(out)
    (d / "rc").write_text(str(rc))
    for name, value in flags.items():
        (d / name.replace("_", "-")).write_text(value)


def _fake_local_gate(monkeypatch, out=GREEN_OUT, rc=0, action=None):
    """로컬 게이트(`bin/esq-test`) 호출만 가로챈다(`_run_gate_cmd`) — git 과 원격
    클라이언트는 실물이다. 받은 kwargs(env·timeout)를 기록한다. action 은 돌려주기 전에
    부른다(예외도 낸다)."""
    calls = []

    def fake_run(cmd, *args, **kwargs):
        assert cmd in (["bin/esq-test"], ["bin/claude-test"]), cmd
        calls.append(kwargs)
        if action is not None:
            action(kwargs)
        return subprocess.CompletedProcess(cmd, rc, stdout=out, stderr="")

    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    return calls


def _fake_gate(repo):
    """진짜로 도는 가짜 `bin/esq-test` 를 develop 에 커밋한다(게이트 워크트리가 선병합으로 얻는다)."""
    gate = repo / "bin" / "esq-test"
    gate.parent.mkdir(exist_ok=True)
    gate.write_text(FAKE_GATE)
    gate.chmod(0o755)
    _sh(repo, "checkout", "develop")
    _sh(repo, "add", "bin/esq-test")
    _sh(repo, "commit", "-m", "가짜 esq-test")


def _advance_base(repo):
    _sh(repo, "checkout", "develop")
    (repo / "c.txt").write_text("base 전진\n")
    _sh(repo, "add", ".")
    _sh(repo, "commit", "-m", "base moves")


def _late_commit(repo):
    """feature 위의 새 커밋 — ref 는 옮기지 않는다(게이트 도중 들어올 커밋)."""
    return _sh(repo, "commit-tree", "feature^{tree}", "-p", "feature",
               "-m", "게이트 도중 들어온 커밋")


def _gone(pid):
    """죽었나 — /proc 에 없거나 거둬지기 전의 좀비다."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            stat = f.read()
    except FileNotFoundError:
        return True
    return stat.rsplit(")", 1)[1].split()[0] in ("Z", "X")


def _wait_gone(pids, within=2.0):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if all(_gone(p) for p in pids):
            return True
        time.sleep(0.05)
    return all(_gone(p) for p in pids)


def _reap_strays(d):
    """구현이 틀려 가짜 클라이언트가 남았으면 테스트가 치운다(60초짜리 sleep 을 남기지 않게).
    pid 가 재사용됐을 수 있으니 명령줄이 가짜의 것일 때만 죽인다."""
    for name, mark in (("pid", b"remote-run"), ("sleep-pid", b"sleep\x0060"),
                       ("gate-pid", b"esq-test"), ("gate-sleep-pid", b"sleep\x0060")):
        try:
            pid = int((d / name).read_text())
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                if mark not in f.read():
                    continue
            os.kill(pid, signal.SIGKILL)
        except (OSError, ValueError):
            pass


def _approved_row(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    return rid


def _side_effects(monkeypatch):
    notes, launched = [], []
    # 완료 통보 자리는 `kind="merge"` 를 명시한다(이슈 #1231) — 대역도 그 인자를 받는다
    monkeypatch.setattr(merge_worker, "_notify",
                        lambda row, title, msg, **kw: notes.append((title, msg)))
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda *a, **kw: launched.append(a))
    return notes, launched


# ── 순수 부분 ─────────────────────────────────────────────────────────────

def test_remote_reason_strips_infra_line():
    out = ("REMOTE-RUN id=r1 …\n"
           "REMOTE-RUN 인프라 실패 — 143 에 닿지 않음. 빨강이 아니다. 다시 부르면 새로 제출한다 (exit 69)\n")
    assert merge_worker._remote_reason(out, 69) == "143 에 닿지 않음"
    assert merge_worker._remote_reason("", 137) == "클라이언트 종료코드 137"
    assert merge_worker._remote_reason("Traceback…\nKeyError: x\n", 1) == "KeyError: x"
    # 제출 뒤 69 는 끝 줄 바로 앞에 결과 디렉터리 본문 줄이 있다. 사유는 끝 줄에서만
    # 뗀다(실행마다 달라지는 경로가 사유에 섞이면 보류 알림을 묶지 못한다).
    submitted = HEADER + _infra_out("마감 720초에 닿아 취소했다")
    assert merge_worker._remote_reason(submitted, 69) == "마감 720초에 닿아 취소했다"
    assert len(merge_worker._remote_reason("가" * 500, 69)) == 200


def test_after_remote_failure_budget_boundary():
    assert merge_worker._after_remote_failure(450) == ("hold", None)
    assert merge_worker._after_remote_failure(451) == ("local", 1)
    assert merge_worker._after_remote_failure(1150) == ("local", 700)


def test_next_hold_counts_consecutive():
    assert merge_worker._next_hold("", "보류: x") == (1, "x", None)
    assert merge_worker._next_hold("처리 중", "보류: x") == (1, "x", None)
    assert merge_worker._next_hold("보류(1/3): x", "보류: x") == (2, "x", "x")
    assert merge_worker._next_hold("보류(2/3): a", "보류: b") == (3, "b", "a")


def _remote_deadline():
    """edge spec 이 원격 클라이언트에 주는 `--deadline` 초."""
    args = config.MERGE_REPOS["edge"]["remote"]["args"]
    return int(args[args.index("--deadline") + 1])


def test_remote_deadline_is_gate_budget_minus_local_share():
    """예산은 셋으로 쓴다(spec 9.2, P72) — 원격 마감 + 여유 + 로컬 한 번의 몫 = 게이트 예산.
    여유는 마감에 닿은 클라이언트가 cancel(10초 시한)을 보내고 끝나는 데 드는 시간과, 워커의
    t0 보다 늦은 클라이언트의 t0 몫이다. 여유 없이 둘을 딱 맞추면 마감 갈래의 남은 예산이 늘
    로컬 몫 아래라 로컬이 한 번도 서지 않고 세 번 보류 뒤 경합이 된다. 셋 중 하나만 바뀌어도
    이 관계가 깨진다. 이 식은 몫도 예산도 선언하지 않은 가짜 claude 행 꼴(마감 720, 몫 450,
    예산 1200)을 지킨다. 실제 edge 선언(1800 + 30 + 1560 = 3390)의 식은 EdgeSquare 쪽 테스트(E7)가 지킨다."""
    spec = spec_of("claude")
    remote = spec["remote"]
    assert remote["client"] == "tools/laptop-run/bin/laptop-run"
    args = remote["args"]
    assert args[:4] == ["claude-test", "--priority", "merge", "--wait"]
    deadline = int(args[args.index("--deadline") + 1])
    assert "local_share" not in remote and "gate_timeout" not in spec
    assert deadline + merge_worker.REMOTE_DEADLINE_MARGIN_SEC + (
        merge_worker.remote_local_share(spec)) == merge_worker.gate_budget(spec) == (
        merge_worker.GATE_TIMEOUT_SEC)
    # 여유를 0 으로 줄여도 위 관계는 선다(750 + 0 + 450). 그래서 여유 값 자체도 박는다
    assert merge_worker.REMOTE_DEADLINE_MARGIN_SEC == 30


def test_remote_local_share_per_repo_value():
    """선언한 저장소는 그 몫, 선언 없으면 옛 전역 450 — 전역을 올리면 claude-home 의 게이트가 늘 보류다."""
    assert merge_worker.REMOTE_LOCAL_SHARE_SEC == 450
    assert merge_worker.remote_local_share({"remote": {"local_share": 1560}}) == 1560
    assert merge_worker.remote_local_share({"remote": {}}) == 450
    assert merge_worker.remote_local_share({}) == 450
    assert merge_worker.remote_local_share(None) == 450
    assert merge_worker.remote_local_share(spec_of("edge")) == 1560
    assert merge_worker.remote_local_share(spec_of("claude")) == 450
    # 가짜 edge 행이 실제 선언의 식을 본떴는지(마감 + 여유 + 몫 = 예산)
    edge = spec_of("edge")
    args = edge["remote"]["args"]
    assert int(args[args.index("--deadline") + 1]) + merge_worker.REMOTE_DEADLINE_MARGIN_SEC + 1560 == (
        merge_worker.gate_budget(edge)) == 3390


@pytest.mark.parametrize("back, action", [(1811, "local"), (1830, "hold"), (1840, "hold")])
def test_local_share_per_repo(rr, monkeypatch, back, action):
    """edge 행(몫 1560, 예산 3390): 원격이 마감 뒤 `back` 초에 돌아와 남은 예산이 1560 을 넘으면 로컬 한 번,
    1560 이하면 보류다. 경계는 남은 1560 → 보류(`<=`). claude 행의 450 몫이었다면 모두 로컬이다(남은 1500 이상)."""
    reason = "마감 1800초에 닿아 취소했다"
    _remote(rr, _infra_out(reason), 69)
    local = _fake_local_gate(monkeypatch)
    monkeypatch.setattr(merge_worker, "_clock",
                        itertools.chain([0, 0], itertools.repeat(back)).__next__)
    caps = []
    real_acquire = merge_worker._acquire_sem_a
    monkeypatch.setattr(merge_worker, "_acquire_sem_a",
                        lambda cap, path=None: caps.append(cap) or real_acquire(cap, path))
    ok, summary, _gated = merge_worker.run_gate(spec_of("edge"), "feature", "develop", 31)
    remaining = 3390 - back
    if action == "local":
        assert remaining > 1560
        assert ok is True and "로컬 폴백 게이트" in summary, summary
        assert caps == [remaining - 1560] and len(local) == 1 and local[0]["timeout"] == remaining
    else:
        assert remaining <= 1560
        assert ok is False and summary.startswith("보류:"), summary
        assert caps == [] and local == []
        assert f"남은 {remaining}초" in summary


# ── 원격 경로 ─────────────────────────────────────────────────────────────

def test_remote_green_passes_through_and_logs_header(rr, repo, monkeypatch):
    before = _sh(repo, "rev-parse", "feature")
    _remote(rr, HEADER + GREEN_OUT, 0)
    local = _fake_local_gate(monkeypatch)
    ok, summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop", 7)
    assert (ok, summary) == (True, GREEN_SUMMARY), "폴백이 아닌 초록 요약은 옛 그대로다"
    assert gatelog.read(7).splitlines()[0].startswith("REMOTE-RUN id="), \
        "원격 출력이 원문 그대로 gatelog 가 된다 — 첫 줄이 원격 헤더다"
    assert (rr / "argv").read_text().strip() == (
        "esq-test --priority merge --wait --deadline 1800 --label merge #7 feature")
    assert local == [], "원격이 답했으면 로컬 게이트는 돌지 않는다"
    # 이슈 #1137 — 브랜치 ref 는 그대로고, 게이트한 것은 base 위의 최종 머지 커밋 M 이다
    assert _sh(repo, "rev-parse", "feature") == before, "초록이어도 브랜치 ref 는 그대로다"
    assert gated["branch"] == before
    assert _sh(repo, "rev-parse", f'{gated["merge"]}^1') == gated["base"]


def test_remote_red_is_gate_red(rr, monkeypatch):
    _remote(rr, HEADER + GREEN_OUT.replace("종료코드  : 0", "종료코드  : 1"), 1)
    local = _fake_local_gate(monkeypatch)
    assert merge_worker.run_gate(spec_of(), "feature", "develop", 8) == (
        False, "게이트 종료코드 1", None)
    assert local == [], "원격 빨강은 빨강이다 — 로컬로 다시 돌려 초록을 찾지 않는다"


def test_remote_rc2_passes_through_as_gate_text(rr, monkeypatch):
    """클라이언트의 2(esq-test 의 판정 밖 종료)도 0·1 처럼 게이트 텍스트 그대로다 — 인프라
    실패가 아니므로 로컬로 가지 않는다."""
    _remote(rr, HEADER + RED_OUT, 2)
    local = _fake_local_gate(monkeypatch)
    assert merge_worker.run_gate(spec_of(), "feature", "develop", 21) == (
        False, "게이트 종료코드 2", None)
    assert local == []
    assert gatelog.read(21).startswith("REMOTE-RUN id="), "원격 출력이 gatelog 다"


def test_client_not_launchable_is_infra_not_red(rr, repo, monkeypatch):
    """클라이언트가 실행 파일인데 띄울 수 없으면(깨진 인터프리터) 69 다 — 빨강이 아니라
    로컬 한 번이고, 사유 줄은 워커가 만든다."""
    client = repo / "bin" / "remote-run"
    client.write_text("#!/nonexistent/sh\nexit 0\n")
    _sh(repo, "add", "bin/remote-run")
    _sh(repo, "commit", "-m", "깨진 인터프리터")
    local = _fake_local_gate(monkeypatch)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 22)
    head = ("머지 워커: 원격 클라이언트를 띄우지 못했다 — FileNotFoundError: "
            "[Errno 2] No such file or directory")
    assert ok is True
    assert summary.startswith(f"{GREEN_SUMMARY} — 로컬 폴백 게이트(원격 인프라 실패: {head}"), summary
    assert summary.endswith(")"), summary
    assert gatelog.read(22).startswith(f"REMOTE-RUN 인프라 실패 — {head}")
    assert len(local) == 1


def test_non_utf8_client_output_is_replaced_not_crash(rr, monkeypatch):
    """143 에서 받은 로그 본문이 그대로 지나가므로 UTF-8 이 아닌 바이트가 섞일 수 있다 —
    대체 문자로 읽고 판정한다(예외로 새면 행이 보류가 아니라 크래시다)."""
    (rr / "out").write_bytes(HEADER.encode() + b"\xff\xfe \xea\xb9\xa8\xec\xa7\x84 \xed\x95\x9c\xea\xb8\x80\n"
                            + GREEN_OUT.encode())
    (rr / "rc").write_text("0")
    local = _fake_local_gate(monkeypatch)
    assert merge_worker.run_gate(spec_of(), "feature", "develop", 23)[:2] == (True, GREEN_SUMMARY)
    assert "\ufffd\ufffd 깨진 한글\n" in gatelog.read(23)
    assert local == []


def test_semaphore_hold_keeps_the_remote_output_in_gatelog(rr, monkeypatch):
    """세마포어를 못 잡은 보류도 원격 출력을 gatelog 에 남긴다 — 사람이 왜 보류됐는지 읽을
    자리다."""
    _remote(rr, HEADER + _infra_out("143 거절: busy"), 69)
    _fake_local_gate(monkeypatch)
    sem = merge_worker.REMOTE_RUN_SEM_A
    os.makedirs(os.path.dirname(sem), exist_ok=True)
    holder = open(sem, "a")
    fcntl.flock(holder.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    # _clock: t0·원격 시한·남은 예산·세마포어 시한은 0, 첫 재시도 검사부터 시한을 넘긴다
    monkeypatch.setattr(merge_worker, "_clock",
                        itertools.chain([0, 0, 0, 0], itertools.repeat(10 ** 6)).__next__)
    try:
        ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 24)
    finally:
        holder.close()
    assert (ok, summary) == (False, "보류: 로컬 세마포어를 못 잡았다 — 143 거절: busy")
    assert gatelog.read(24) == HEADER + _infra_out("143 거절: busy")


@pytest.mark.parametrize("reason", [
    "143 에 닿지 않음",
    "원격 실행 유실(vanished)",
    "143 거절: busy",
    "원격 실행 유실(oom-kill)",
    "헤더 대조 실패: sha",
])
def test_infra_cases_fall_back_local_not_red(rr, repo, conn, monkeypatch, reason):
    _remote(rr, HEADER + _infra_out(reason), 69)
    local = _fake_local_gate(monkeypatch)
    notes, launched = _side_effects(monkeypatch)
    rid = _approved_row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "ok", summary          # gate_red(큐 정지)도 보류도 아니다
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "merged"
    assert gatelog.read(rid).startswith(f"REMOTE-RUN 인프라 실패 — {reason}\n")
    assert len(local) == 1 and local[0]["env"]["ESQ_TEST_LOCAL"] == "1"
    assert launched == [] and notes == []
    # 로컬 폴백이 판정했다는 사실과 원격 사유가 머지 큐에 남는다. 행의 merged detail
    # (sha)과 머지 커밋 메시지는 그대로다.
    sha = _sh(repo, "rev-parse", "--short", "develop")
    assert row["detail"] == sha
    assert _sh(repo, "log", "-1", "--format=%s", "develop") == (
        f"[#{row['issue_id']}] 머지: feature — 관제소 머지 큐(초록: 초록)")
    line = next(e["text"] for e in tracker.logs(conn, row["issue_id"])
                if e["text"].startswith("[머지 완료]"))
    assert line == (f"[머지 완료] feature → develop 게이트한 머지 커밋으로 fast-forward ({sha})"
                    " — push 는 배치 규칙대로"
                    f" · 로컬 폴백 게이트(원격 인프라 실패: {reason})")


def test_fallback_green_summary_carries_the_fallback(rr, monkeypatch):
    _remote(rr, HEADER + _infra_out("143 에 닿지 않음"), 69)
    _fake_local_gate(monkeypatch)
    assert merge_worker.run_gate(spec_of(), "feature", "develop", 16)[:2] == (
        True, f"{GREEN_SUMMARY} — 로컬 폴백 게이트(원격 인프라 실패: 143 에 닿지 않음)")


def test_fallback_red_names_the_fallback_in_detail_log_and_prompt(rr, conn, monkeypatch):
    """빨강 요약이 폴백 사실과 원격 사유를 싣고, 지금의 배선 그대로 failed detail·
    `[머지 실패]` 줄·수리 프롬프트로 간다. 머리가 `충돌:`·`경합:`·`보류:` 가 아니라
    갈래는 여전히 gate_red 다."""
    _remote(rr, HEADER + _infra_out("143 에 닿지 않음"), 69)
    _fake_local_gate(monkeypatch, out=RED_OUT, rc=1)
    _notes, launched = _side_effects(monkeypatch)
    rid = _approved_row(conn)
    iid = tracker.merge_req(conn, rid)["issue_id"]
    expected = "게이트 종료코드 1 — 로컬 폴백 게이트(원격 인프라 실패: 143 에 닿지 않음)"
    assert merge_worker.process(rid) == (False, expected, "gate_red")
    assert tracker.merge_req(conn, rid)["detail"] == expected
    assert f"[머지 실패] feature — {expected}" in [e["text"] for e in tracker.logs(conn, iid)]
    [(row, verdict, detail)] = launched
    assert (verdict, detail) == ("gate_red", expected)
    assert expected in merge_worker.repair_prompt(row, verdict, detail)


def test_fallback_note_rides_the_timeout_landed_merge_line_too(repo, conn, monkeypatch):
    """`[머지 완료]` 를 내는 자리는 둘이다 — merge 명령이 post-merge 훅에서 타임아웃했지만
    커밋은 남은 갈래도 폴백 사실을 싣는다."""
    _advance_base(repo)
    monkeypatch.setattr(
        merge_worker, "run_gate",
        lambda spec, b, base, _rid=None, _msg=None: (
            True, "게이트 초록(종료코드 0) — 로컬 폴백 게이트(원격 인프라 실패: 143 에 닿지 않음)"))
    monkeypatch.setattr(merge_worker, "GIT_TIMEOUT_SEC", 2)
    _slow_hook(repo, "post-merge")
    _side_effects(monkeypatch)
    rid = _approved_row(conn)
    iid = tracker.merge_req(conn, rid)["issue_id"]
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "ok", summary
    line = next(e["text"] for e in tracker.logs(conn, iid)
                if e["text"].startswith("[머지 완료]"))
    assert "타임아웃했지만 커밋은 남았다" in line
    assert line.endswith(" · 로컬 폴백 게이트(원격 인프라 실패: 143 에 닿지 않음)"), line


def test_fallback_red_log_line_keeps_the_closing_paren(rr, conn, monkeypatch):
    """긴 원격 사유의 폴백 red 는 150자를 넘긴다 — `[머지 실패]` 줄이 표지의 닫는 괄호까지
    싣는다(7.1, 상한 400 은 controller 결정)."""
    reason = "143 거절: " + "x" * 160
    _remote(rr, HEADER + _infra_out(reason), 69)
    _fake_local_gate(monkeypatch, out=RED_OUT, rc=1)
    _side_effects(monkeypatch)
    rid = _approved_row(conn)
    iid = tracker.merge_req(conn, rid)["issue_id"]
    assert merge_worker.process(rid)[2] == "gate_red"
    line = next(e["text"] for e in tracker.logs(conn, iid) if e["text"].startswith("[머지 실패]"))
    expected = f"[머지 실패] feature — 게이트 종료코드 1 — 로컬 폴백 게이트(원격 인프라 실패: {reason})"
    assert len(expected) > 150 and line == expected, line


@pytest.mark.parametrize("failure", ["경합", "타임아웃"])
def test_fallback_note_survives_on_the_failed_row_after_green(repo, conn, monkeypatch, failure):
    """초록 폴백 뒤 실제 머지가 경합·타임아웃(커밋 없음)으로 실패하면 표지는 그 failed 행과
    `[머지 실패]` 줄에 남는다(8.1) — 재시도는 base 가 이미 머지돼 게이트를 건너뛰므로 거기서
    잃으면 어디에도 없다."""
    _advance_base(repo)
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (
                            True, f"게이트 초록(종료코드 0) — {FB}"))
    if failure == "경합":
        result = (1, "", "fatal: Unable to create '.git/index.lock': File exists.")
    else:
        result = (124, "", "git merge 가 60초 안에 안 끝났다(timeout)")
    monkeypatch.setattr(merge_worker, "_git_merge_retrying_index_lock",
                        lambda *a, **kw: result)
    _side_effects(monkeypatch)
    rid = _approved_row(conn)
    iid = tracker.merge_req(conn, rid)["issue_id"]
    _ok, _summary, verdict = merge_worker.process(rid)
    assert verdict == ("contention" if failure == "경합" else "conflict")
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "failed"
    assert row["detail"].endswith(f" — {FB}"), row["detail"]
    line = next(e["text"] for e in tracker.logs(conn, iid) if e["text"].startswith("[머지 실패]"))
    assert line.endswith(f" — {FB}"), line
    assert line.count(FB) == 1, line


@pytest.mark.parametrize("path", ["원격 판정", "원격 꺼짐"])
def test_non_fallback_green_merge_line_is_unchanged(rr, repo, conn, monkeypatch, path):
    if path == "원격 판정":
        _remote(rr, HEADER + GREEN_OUT, 0)
    else:
        os.remove(merge_worker.REMOTE_RUN_CONFIG)
    _fake_local_gate(monkeypatch)
    _side_effects(monkeypatch)
    rid = _approved_row(conn)
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "ok", summary
    row = tracker.merge_req(conn, rid)
    line = next(e["text"] for e in tracker.logs(conn, row["issue_id"])
                if e["text"].startswith("[머지 완료]"))
    assert line == (f"[머지 완료] feature → develop 게이트한 머지 커밋으로 fast-forward "
                    f"({row['detail']}) — push 는 배치 규칙대로")


@pytest.mark.parametrize("path", ["원격 판정", "원격 꺼짐"])
def test_non_fallback_red_detail_and_log_are_unchanged(rr, conn, monkeypatch, path):
    if path == "원격 판정":
        _remote(rr, HEADER + RED_OUT, 1)
        _fake_local_gate(monkeypatch)
    else:
        os.remove(merge_worker.REMOTE_RUN_CONFIG)
        _fake_local_gate(monkeypatch, out=RED_OUT, rc=1)
    _notes, launched = _side_effects(monkeypatch)
    rid = _approved_row(conn)
    iid = tracker.merge_req(conn, rid)["issue_id"]
    assert merge_worker.process(rid) == (False, "게이트 종료코드 1", "gate_red")
    assert tracker.merge_req(conn, rid)["detail"] == "게이트 종료코드 1"
    assert "[머지 실패] feature — 게이트 종료코드 1" in [
        e["text"] for e in tracker.logs(conn, iid)]
    assert [a[2] for a in launched] == ["게이트 종료코드 1"]


def test_fallback_judges_only_local_output(rr, monkeypatch):
    """사유 줄은 gatelog 머리에만 붙는다 — 원격이 판정 문자열이 든 줄로 끝났어도 로컬
    출력에 그 줄이 없으면 초록이 아니다(끝 줄이 원격 로그 본문이면 사유에 그대로 실린다)."""
    _remote(rr, "  warInitBuild : 실행됨 (appId overlay 가 classpath 에 실렸다)\n", 137)
    no_init = GREEN_OUT.replace(
        "warInitBuild : 실행됨 (appId overlay 가 classpath 에 실렸다)",
        "warInitBuild : 안 돌았다")
    _fake_local_gate(monkeypatch, out=no_init)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 9)
    assert ok is False and "warInitBuild" in summary, summary


def test_no_local_budget_holds(rr, monkeypatch):
    _remote(rr, HEADER + _infra_out("143 에 닿지 않음"), 69)
    local = _fake_local_gate(monkeypatch)
    # _clock 은 세 번 불린다: t0, 원격 기다림 시한, 원격 뒤 남은 예산
    monkeypatch.setattr(merge_worker, "_clock", iter([0, 0, 1950]).__next__)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 10)
    assert ok is False
    assert summary == ("보류: 원격 게이트 인프라 실패, 로컬 한 번 몫의 예산이 없다"
                       "(남은 1440초) — 143 에 닿지 않음")
    assert local == []
    assert "REMOTE-RUN 인프라 실패 — 143 에 닿지 않음" in gatelog.read(10), \
        "보류도 원격 출력을 남긴다 — 사람이 왜 보류됐는지 읽을 자리다"


def test_deadline_reached_remote_still_gets_one_local_run(rr, monkeypatch):
    """P72 — 원격이 마감에 닿아 69 로 끝나도 로컬 한 번의 몫이 남는다. 클라이언트는 마감 뒤
    cancel 을 10초 시한으로 보내고 끝나는 데 1초쯤 더 들어, 워커의 시계로 t0 + 마감 + 11초
    (1800 + 11 = 1811)에 돌아온다. 남은 예산 1579초가 로컬 몫 1560초보다 크니 보류가 아니라
    로컬 한 번이고, 세마포어 대기 상한은 남은 − 1560 = 19초다. 마감을 1830 으로 되돌리면 남은
    예산이 1560초라 보류가 된다(이 테스트가 깨진다)."""
    reason = f"마감 {_remote_deadline()}초에 닿아 취소했다"
    _remote(rr, _infra_out(reason), 69)
    local = _fake_local_gate(monkeypatch)
    back = _remote_deadline() + 10 + 1
    # _clock 은 t0 과 원격 기다림 시한에 0, 원격이 끝난 뒤(남은 예산, 세마포어 시한, 로컬 시한)엔
    # 클라이언트가 돌아온 시각이다
    monkeypatch.setattr(merge_worker, "_clock",
                        itertools.chain([0, 0], itertools.repeat(back)).__next__)
    caps = []
    real_acquire = merge_worker._acquire_sem_a
    monkeypatch.setattr(merge_worker, "_acquire_sem_a",
                        lambda cap, path=None: caps.append(cap) or real_acquire(cap, path))
    spec = spec_of()
    ok, summary, _gated = merge_worker.run_gate(spec, "feature", "develop", 17)
    assert (ok, summary) == (
        True, f"{GREEN_SUMMARY} — 로컬 폴백 게이트(원격 인프라 실패: {reason})")
    remaining = merge_worker.gate_budget(spec) - back
    assert (back, remaining) == (1811, 1579)
    assert caps == [remaining - merge_worker.remote_local_share(spec)] == [19]
    assert len(local) == 1 and local[0]["timeout"] == remaining
    assert local[0]["env"]["ESQ_TEST_LOCAL"] == "1"


def test_semaphore_wait_cap_holds(rr, monkeypatch):
    _remote(rr, HEADER + _infra_out("143 에 닿지 않음"), 69)
    local = _fake_local_gate(monkeypatch)
    sem = merge_worker.REMOTE_RUN_SEM_A
    os.makedirs(os.path.dirname(sem), exist_ok=True)
    holder = open(sem, "a")                  # batch 의 로컬 실행이 a 를 쥐고 있다
    fcntl.flock(holder.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    naps = []
    monkeypatch.setattr(merge_worker, "_clock", itertools.count().__next__)
    monkeypatch.setattr(merge_worker.time, "sleep", naps.append)
    try:
        ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 11)
    finally:
        holder.close()
    assert ok is False
    assert summary == "보류: 로컬 세마포어를 못 잡았다 — 143 에 닿지 않음"
    assert local == []
    # 대기 상한은 (남은 예산 − 그 저장소의 로컬 몫)이다. _clock 이 부를 때마다 1씩 가서 남은 예산은
    # 3390 − 2 = 3388, 상한은 1828. 1초마다 잡아 보고 그만큼에서 멈춘다.
    cap = merge_worker.gate_budget(spec_of()) - 2 - merge_worker.remote_local_share(spec_of())
    assert cap == 1828
    ones = [s for s in naps if s == 1]
    assert cap - 3 <= len(ones) <= cap, len(ones)


def test_claude_local_fallback_takes_its_own_semaphore(rr, tmp_path, monkeypatch):
    """claude 모양 spec(config/off/sem 키)은 로컬 폴백 세마포어를 `remote["sem"]` 에서 잡는다 —
    edge 의 REMOTE_RUN_SEM_A 를 쥔 쪽(batch)이 claude 머지를 막지 않는다(spec 5.2)."""
    _remote(rr, HEADER + _infra_out("노트북에 닿지 않음"), 69)
    sem = tmp_path / "lr-state" / "local-merge.lock"
    spec = dict(spec_of(), remote={
        "client": "bin/remote-run", "args": [], "config": merge_worker.REMOTE_RUN_CONFIG,
        "off": merge_worker.REMOTE_RUN_OFF, "sem": str(sem)})
    monkeypatch.setattr(merge_worker, "_clock", itertools.count().__next__)
    monkeypatch.setattr(merge_worker.time, "sleep", lambda s: None)

    def hold(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        f = open(path, "a")
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f

    local = _fake_local_gate(monkeypatch)
    f = hold(str(sem))                     # claude 머지의 자기 세마포어를 쥔다 → 보류
    try:
        ok, summary, _gated = merge_worker.run_gate(spec, "feature", "develop", 31)
    finally:
        f.close()
    assert ok is False and summary == "보류: 로컬 세마포어를 못 잡았다 — 노트북에 닿지 않음"
    assert local == []
    f = hold(merge_worker.REMOTE_RUN_SEM_A)    # edge 쪽 a 를 쥐어도 claude 는 로컬 한 번이 돈다
    try:
        _remote(rr, HEADER + _infra_out("노트북에 닿지 않음"), 69)
        ok, summary, _gated = merge_worker.run_gate(spec, "feature", "develop", 32)
    finally:
        f.close()
    assert len(local) == 1 and ok is True, (ok, summary)


def test_semaphore_file_unopenable_holds_not_crash(rr, monkeypatch):
    """세마포어 파일을 못 열면(디렉터리 자리에 파일이 있다 등) 보류다 — OSError 가
    process 를 뚫고 나가면 drain 이 그 행을 「워커 예상 못 한 오류」 로 내린다(6.5)."""
    _remote(rr, HEADER + _infra_out("143 에 닿지 않음"), 69)
    local = _fake_local_gate(monkeypatch)
    blocker = rr / "not-a-dir"
    blocker.write_text("")
    monkeypatch.setattr(merge_worker, "REMOTE_RUN_SEM_A", str(blocker / "local-a.lock"))
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 20)
    assert ok is False
    assert summary.startswith("보류: 로컬 세마포어 파일을 못 열었다("), summary
    assert summary.endswith(") — 143 에 닿지 않음"), summary
    assert local == []
    assert "REMOTE-RUN 인프라 실패 — 143 에 닿지 않음" in gatelog.read(20)


def test_local_fallback_timeout_holds(rr, repo, monkeypatch):
    """원격 실패 뒤 로컬 한 번이 남은 예산을 넘기면 보류다. 게이트는 진짜로 돈다 — bash 아래
    sleep 자식(실제론 `timeout … gradle`)이 TERM 을 무시하고 파이프를 쥐고 있어도 그룹째
    거둔 뒤에야 돌아오고, 그 뒤에 세마포어를 놓는다(이슈 #823 6.1). 옛 `subprocess.run(
    timeout=)` 은 bash 만 죽여 그 자식이 산 채로 남았고 세마포어는 이미 놓여 있었다."""
    _fake_gate(repo)
    _remote(rr, HEADER + _infra_out("143 에 닿지 않음"), 69)
    monkeypatch.setattr(merge_worker, "REMOTE_KILL_GRACE_SEC", 1)
    # _clock: t0·원격 시한·남은 예산·세마포어 시한은 0, 로컬 시한 계산부터 3388 → 로컬 2초
    monkeypatch.setattr(merge_worker, "_clock",
                        itertools.chain([0, 0, 0, 0], itertools.repeat(3388)).__next__)
    try:
        ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 12)
        pids = [int((rr / name).read_text()) for name in ("gate-pid", "gate-sleep-pid")]
        assert (ok, summary) == (
            False, "보류: 원격 실패 뒤 로컬 게이트가 남은 예산 안에 끝나지 않았다 — 143 에 닿지 않음")
        assert all(_gone(p) for p in pids), \
            "돌아온 시점에 게이트의 프로세스 그룹이 남아 있다 — 세마포어를 놓기 전에 거둬야 한다"
        assert gatelog.read(12) == "REMOTE-RUN 인프라 실패 — 143 에 닿지 않음\ngradle 도는 중\n"
        with open(merge_worker.REMOTE_RUN_SEM_A, "a") as f:     # 세마포어는 놓였다
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        _reap_strays(rr)


def test_local_gate_timeout_reaps_the_process_group(rr, repo, monkeypatch):
    """원격이 꺼진 로컬 경로의 시한도 같은 거둠이다 — 요약은 옛 게이트 타임아웃 그대로."""
    _fake_gate(repo)
    os.remove(merge_worker.REMOTE_RUN_CONFIG)
    monkeypatch.setattr(merge_worker, "REMOTE_KILL_GRACE_SEC", 1)
    try:
        ok, summary, _gated = merge_worker.run_gate(
            dict(spec_of(), gate_timeout=2), "feature", "develop", 19)
        pids = [int((rr / name).read_text()) for name in ("gate-pid", "gate-sleep-pid")]
        assert (ok, summary) == (False, "게이트 타임아웃(2초)")
        assert all(_gone(p) for p in pids), "게이트의 프로세스 그룹이 남아 있다"
        assert gatelog.read(19) == "gradle 도는 중\n"
        assert not (rr / "argv").exists(), "원격 클라이언트가 불렸다"
    finally:
        _reap_strays(rr)


def test_hanging_client_is_killed_and_held(rr, monkeypatch):
    """Review Focus 5 — 클라이언트가 SIGTERM 을 무시하고 멈춰 있으면 그룹째 SIGKILL 로
    거둔다. 가짜 클라이언트와 그 sleep 자식이 모두 죽고, 행은 보류다(빨강도 큐 정지도 없다)."""
    _remote(rr, "", 0, hang="1", ignore_term="1")
    local = _fake_local_gate(monkeypatch)
    monkeypatch.setattr(merge_worker, "REMOTE_KILL_GRACE_SEC", 1)
    start = time.monotonic()
    try:
        ok, summary, _gated = merge_worker.run_gate(
            dict(spec_of(), gate_timeout=2), "feature", "develop", 13)
        took = time.monotonic() - start
        pids = [int((rr / name).read_text()) for name in ("pid", "sleep-pid")]
        assert ok is False and summary.startswith("보류:"), summary
        bound = 2 + merge_worker.REMOTE_KILL_GRACE_SEC + 4
        assert took < bound, (took, bound)
        assert "SIGKILL" in summary, "SIGTERM 을 무시한 클라이언트는 유예 뒤 SIGKILL 이다"
        assert "남은 -" not in summary, f"유예 뒤엔 남은 예산이 음수로 찍힌다: {summary}"
        assert _wait_gone(pids), "가짜 클라이언트나 그 sleep 자식이 살아 있다"
        assert local == [], "로컬 한 번 몫의 예산이 없으면 로컬로 가지 않는다"
        assert "SIGKILL" in gatelog.read(13)
    finally:
        _reap_strays(rr)


def test_client_that_honours_sigterm_is_not_killed(rr, monkeypatch):
    """양 상태 — SIGTERM 을 받고 끝나는 클라이언트(실제 클라이언트는 여기서 원격 실행을
    취소한다)는 SIGKILL 까지 가지 않는다."""
    _remote(rr, "", 0, hang="1")
    _fake_local_gate(monkeypatch)
    monkeypatch.setattr(merge_worker, "REMOTE_KILL_GRACE_SEC", 5)
    try:
        ok, summary, _gated = merge_worker.run_gate(
            dict(spec_of(), gate_timeout=2), "feature", "develop", 14)
        pids = [int((rr / name).read_text()) for name in ("pid", "sleep-pid")]
        assert ok is False and summary.startswith("보류:"), summary
        assert "SIGTERM" in summary and "SIGKILL" not in summary, summary
        assert _wait_gone(pids)
    finally:
        _reap_strays(rr)


# ── 비교 교체 ─────────────────────────────────────────────────────────────

def test_branch_moved_during_gate_is_held_and_commit_kept(rr, repo, monkeypatch):
    late = _late_commit(repo)
    _remote(rr, HEADER + GREEN_OUT, 0, move_branch=late)
    _fake_local_gate(monkeypatch)
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop", 15)
    assert (ok, summary) == (False, "보류: 게이트 도중 브랜치가 움직였다")
    assert _sh(repo, "rev-parse", "feature") == late, "게이트 도중 들어온 커밋을 떨어뜨렸다"


def test_branch_moved_on_local_path_too(repo, monkeypatch):
    """원격이 꺼진 경로(conftest 기본값: 타워 설정 없음)도 비교 교체다."""
    _advance_base(repo)
    late = _late_commit(repo)
    local = _fake_local_gate(
        monkeypatch,
        action=lambda kw: _sh(repo, "update-ref", "refs/heads/feature", late))
    ok, summary, _gated = merge_worker.run_gate(spec_of(), "feature", "develop")
    assert (ok, summary) == (False, "보류: 게이트 도중 브랜치가 움직였다")
    assert _sh(repo, "rev-parse", "feature") == late
    assert len(local) == 1


def test_branch_ref_lock_does_not_matter_because_ref_is_not_written(repo, monkeypatch):
    """양 상태(이슈 #1137) — 예전 초록은 브랜치 ref 를 비교 교체로 밀어 그 ref 의 lock 에
    걸리면 「브랜치 전진에 실패했다」 였다. 이제 ref 를 쓰지 않으므로 lock 이 있어도 초록이다."""
    _advance_base(repo)
    before = _sh(repo, "rev-parse", "feature")
    lock = repo / ".git" / "refs" / "heads" / "feature.lock"
    lock.write_text("")                      # 다른 git 이 그 ref 를 쥐고 있다
    _fake_local_gate(monkeypatch)
    try:
        ok, summary, gated = merge_worker.run_gate(spec_of(), "feature", "develop")
    finally:
        lock.unlink()
    assert ok is True, summary
    assert gated["branch"] == before
    assert _sh(repo, "rev-parse", "feature") == before


def test_branch_moved_during_fallback_gate_keeps_the_note(rr, repo, monkeypatch):
    """초록 뒤의 보류·실패도 폴백 표지를 잃지 않는다(8.2). `보류:` 가 앞이라 갈래는 그대로다."""
    late = _late_commit(repo)
    _remote(rr, HEADER + _infra_out("143 에 닿지 않음"), 69)
    _fake_local_gate(monkeypatch,
                     action=lambda kw: _sh(repo, "update-ref", "refs/heads/feature", late))
    assert merge_worker.run_gate(spec_of(), "feature", "develop", 25) == (
        False, f"보류: 게이트 도중 브랜치가 움직였다 — {FB}", None)


def test_sha_read_failure_after_fallback_keeps_the_note(rr, repo, monkeypatch):
    _remote(rr, HEADER + _infra_out("143 에 닿지 않음"), 69)
    _fake_local_gate(monkeypatch)
    real_run = subprocess.run
    heads = []

    def fake_run(cmd, *args, **kwargs):
        # 게이트 워크트리의 `rev-parse HEAD` 는 초록 뒤 M 읽기 한 번뿐이다(이슈 #1137 — 두 끝은
        # 게이트 전에 `refs/heads/…` 로 읽는다)
        if cmd[3:] == ["rev-parse", "HEAD"] and heads.append(cmd) is None and len(heads) == 1:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="fatal: 못 읽음\n")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(merge_worker.subprocess, "run", fake_run)
    assert merge_worker.run_gate(spec_of(), "feature", "develop", 27) == (
        False, f"게이트는 초록인데 머지 커밋 SHA 를 못 읽었다: fatal: 못 읽음 — {FB}", None)


# ── 원격이 꺼지는 조건 ─────────────────────────────────────────────────────

@pytest.mark.parametrize("off", [
    "spec 에 remote 없음",
    "클라이언트 파일 없음",
    "클라이언트 실행 권한 없음",
    "설정 없음",
    "off 있음",
])
def test_remote_off_conditions_use_local_path(rr, repo, monkeypatch, off):
    spec = spec_of()
    if off == "spec 에 remote 없음":
        del spec["remote"]
    elif off == "클라이언트 파일 없음":
        _sh(repo, "rm", "-q", "bin/remote-run")
        _sh(repo, "commit", "-m", "클라이언트 뺌")
    elif off == "클라이언트 실행 권한 없음":
        (repo / "bin" / "remote-run").chmod(0o644)
        _sh(repo, "add", "bin/remote-run")
        _sh(repo, "commit", "-m", "실행 권한 뺌")
    elif off == "설정 없음":
        os.remove(merge_worker.REMOTE_RUN_CONFIG)
    else:
        with open(merge_worker.REMOTE_RUN_OFF, "w"):
            pass
    local = _fake_local_gate(monkeypatch)
    ok, summary, _gated = merge_worker.run_gate(spec, "feature", "develop")
    assert (ok, summary) == (True, GREEN_SUMMARY), "원격이 꺼진 경로의 요약은 옛 그대로다"
    assert not (rr / "argv").exists(), "원격 클라이언트가 불렸다"
    assert len(local) == 1 and local[0]["env"]["ESQ_TEST_LOCAL"] == "1", \
        "세션 안에서 워커를 손으로 돌려도 esq-test 가 위임하지 않게 한다"


# ── process · drain — 보류 갈래와 3회 경합 ─────────────────────────────────

def test_three_holds_become_contention_and_notify_dedup(repo, conn, monkeypatch):
    _advance_base(repo)
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (False, "보류: X"))
    notes, launched = _side_effects(monkeypatch)
    rid = _approved_row(conn)
    iid = tracker.merge_req(conn, rid)["issue_id"]
    seen = []
    for _ in range(3):
        _ok, _summary, verdict = merge_worker.process(rid)
        row = tracker.merge_req(conn, rid)
        seen.append((verdict, row["state"], row["detail"]))
    assert seen == [
        ("held", "approved", "보류(1/3): X"),
        ("held", "approved", "보류(2/3): X"),
        ("contention", "failed", "경합: 게이트가 3회 연속 보류됐다 — X"),
    ]
    assert [title for title, _msg in notes] == ["머지 보류", "머지 경합"]
    assert launched == [], "경합은 수리할 것이 없다"
    assert not tracker.setting_get(conn, merge_worker.halt_key("edge"), ""), \
        "보류와 경합은 큐를 세우지 않는다"
    # 이슈 로그는 진짜 원인을 말한다. index.lock 경합의 괄호 설명을 붙이면 사람이
    # 없는 git 겹침을 찾는다.
    texts = [entry["text"] for entry in tracker.logs(conn, iid)]
    assert ("[머지 실패] feature — 경합(게이트 3회 연속 보류(원격 인프라 실패, 게이트 도중·뒤 "
            "브랜치 이동 또는 fast-forward 직전 base 이동), 충돌도 게이트 red 도 아님) — 재등록하라: "
            "경합: 게이트가 3회 연속 보류됐다 — X") in texts, texts
    assert not any("다른 git 프로세스" in t for t in texts), texts


def test_three_holds_on_local_path_too(claude_repo, conn, monkeypatch):
    """원격이 꺼진 로컬 게이트 경로(claude 도 노트북 설정이 없거나 꺼져 있으면 여기다)에서도 게이트 도중 브랜치가 움직이면
    보류이고 세 번째는 경합이다 — 요약과 이슈 로그가 「원격」 을 말하면 거짓이다(6.3)."""
    _sh(claude_repo, "checkout", "main")
    (claude_repo / "c.txt").write_text("base 전진\n")
    _sh(claude_repo, "add", ".")
    _sh(claude_repo, "commit", "-m", "base moves")
    _sh(claude_repo, "checkout", "feature")
    _sh(claude_repo, "checkout", "main")

    def move_branch(_kw):
        # 게이트가 도는 동안 feature 에 새 커밋이 들어온다(ref 도 옮긴다)
        late = _sh(claude_repo, "commit-tree", "feature^{tree}", "-p", "feature",
                   "-m", "게이트 도중 들어온 커밋")
        _sh(claude_repo, "update-ref", "refs/heads/feature", late)

    _fake_local_gate(monkeypatch, out=CLAUDE_GREEN, action=move_branch)
    notes, launched = _side_effects(monkeypatch)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록", repo="claude")
    tracker.merge_req_mark(conn, rid, "approved", "")
    seen = []
    for _ in range(3):
        _ok, _summary, verdict = merge_worker.process(rid)
        row = tracker.merge_req(conn, rid)
        seen.append((verdict, row["state"], row["detail"]))
    assert seen == [
        ("held", "approved", "보류(1/3): 게이트 도중 브랜치가 움직였다"),
        ("held", "approved", "보류(2/3): 게이트 도중 브랜치가 움직였다"),
        ("contention", "failed", "경합: 게이트가 3회 연속 보류됐다 — 게이트 도중 브랜치가 움직였다"),
    ]
    assert [title for title, _msg in notes] == ["머지 보류", "머지 경합"]
    assert launched == []
    texts = [entry["text"] for entry in tracker.logs(conn, iid)]
    assert ("[머지 실패] feature — 경합(게이트 3회 연속 보류(원격 인프라 실패, 게이트 도중·뒤 "
            "브랜치 이동 또는 fast-forward 직전 base 이동), 충돌도 게이트 red 도 아님) — 재등록하라: "
            "경합: 게이트가 3회 연속 보류됐다 — 게이트 도중 브랜치가 움직였다") in texts, texts
    assert not any("원격 게이트" in t for t in texts), texts


def test_git_contention_log_keeps_its_wording(repo, conn, monkeypatch):
    """양 상태 — index.lock 같은 git 경합의 이슈 로그는 옛 문구 그대로다."""
    _advance_base(repo)
    summary = "경합: 선병합 실패 — abort 했다: index.lock: File exists"
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (False, summary))
    _side_effects(monkeypatch)
    rid = _approved_row(conn)
    iid = tracker.merge_req(conn, rid)["issue_id"]
    _ok, _summary, verdict = merge_worker.process(rid)
    assert verdict == "contention"
    texts = [entry["text"] for entry in tracker.logs(conn, iid)]
    assert ("[머지 실패] feature — 경합(다른 git 프로세스와 겹침, 충돌 아님) — 재등록하라: "
            f"{summary}") in texts, texts


def test_hold_reason_change_notifies_again(repo, conn, monkeypatch):
    _advance_base(repo)
    summaries = iter(["보류: X", "보류: Y"])
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (False, next(summaries)))
    notes, _launched = _side_effects(monkeypatch)
    rid = _approved_row(conn)
    merge_worker.process(rid)
    merge_worker.process(rid)
    assert notes == [("머지 보류", "보류(1/3): X"), ("머지 보류", "보류(2/3): Y")]


def test_holds_count_across_drain_passes(repo, conn, monkeypatch):
    """운영 경로 — drain 의 claim 이 detail 을 「처리 중」 으로 덮으므로 횟수는 claim 전에
    읽은 값(prev_detail)으로 센다. 안 그러면 보류가 영원히 1/3 이다."""
    _advance_base(repo)
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (False, "보류: X"))
    _side_effects(monkeypatch)
    rid = _approved_row(conn)
    seen = []
    for _ in range(3):
        out = merge_worker.drain(repo="edge")
        row = tracker.merge_req(conn, rid)
        seen.append((out["held"], out["failed"], row["state"], row["detail"]))
        assert out["stopped"] is False
    assert seen == [
        (1, 0, "approved", "보류(1/3): X"),
        (1, 0, "approved", "보류(2/3): X"),
        (0, 1, "failed", "경합: 게이트가 3회 연속 보류됐다 — X"),
    ]


# ── 수리 세션 프롬프트 ────────────────────────────────────────────────────

_REMOTE_NOTE = ("`bin/esq-test` 는 세션에서 부르면 원격 기기로 위임된다 — 종료코드 75 는 아직 "
                "도는 중이라는 뜻이니 같은 명령을 다시 불러라.")
_VERDICTS = ("conflict", "gate_red", "contention")


def test_repair_prompt_tells_edge_sessions_to_call_again_on_75(conn, monkeypatch):
    """edge 의 게이트는 세션에서 부르면 원격 기기로 위임되고, 아직 도는 실행은 75 로 끝난다.
    그 뜻을 모르는 수리 세션은 75 를 빨강으로 읽는다. remote 키가 더하는 것은 그 한
    문단뿐이다 — 키를 빼면 프롬프트가 한 글자도 다르지 않다."""
    iid = tracker.create(conn, "이슈", size="M")
    row = tracker.merge_req(conn, tracker.merge_req_create(conn, iid, "feature", "초록"))
    with_note = {v: merge_worker.repair_prompt(row, v, "상세") for v in _VERDICTS}
    monkeypatch.delitem(config.MERGE_REPOS["edge"], "remote")
    plain = {v: merge_worker.repair_prompt(row, v, "상세") for v in _VERDICTS}
    for v in _VERDICTS:
        assert with_note[v].count(_REMOTE_NOTE) == 1, v
        assert with_note[v].replace(_REMOTE_NOTE + "\n\n", "", 1) == plain[v], v
        assert "원격 기기로 위임" not in plain[v] and "종료코드 75" not in plain[v], v


def test_repair_prompt_claude_note_follows_its_remote_key(conn, monkeypatch):
    """양 상태 — claude 행의 remote(노트북, #1026)가 있으면 claude 의 게이트 명령으로 같은 안내가
    붙고 143 은 말하지 않는다. 키를 빼면 안내가 없다."""
    iid = tracker.create(conn, "이슈", size="M")
    row = tracker.merge_req(conn, tracker.merge_req_create(
        conn, iid, "feature", "초록", repo="claude"))
    gate_cmd = merge_worker._gate_cmd(config.MERGE_REPOS["claude"])
    note = (f"`{gate_cmd}` 는 세션에서 부르면 원격 기기로 위임된다 — 종료코드 75 는 아직 "
            "도는 중이라는 뜻이니 같은 명령을 다시 불러라.")
    with_note = {v: merge_worker.repair_prompt(row, v, "상세") for v in _VERDICTS}
    monkeypatch.delitem(config.MERGE_REPOS["claude"], "remote")
    plain = {v: merge_worker.repair_prompt(row, v, "상세") for v in _VERDICTS}
    for v in _VERDICTS:
        # 프롬프트는 실행 중인 체크아웃의 절대경로(`config.CLI_BIN`)를 싣는다 — 워크트리 이름에 143 이
        # 들면(`i1434-…`) 거짓 빨강이 난다(#1437). 경로를 걷어 낸 나머지에서 장비 이름을 찾는다.
        assert with_note[v].count(note) == 1, v
        assert "143" not in with_note[v].replace(config.CLI_BIN, ""), v
        assert with_note[v].replace(note + "\n\n", "", 1) == plain[v], v
        assert "원격 기기로 위임" not in plain[v] and "종료코드 75" not in plain[v], v


# ── 원격 호스트 차단 가드(conftest `_isolate_remote_run`) ─────────────────────

def _conftest_hosts(home, attr="_REAL_REMOTE_HOSTS", **extra):
    """자식에서 HOME 을 `home` 으로 두고 루트 conftest 를 실은 뒤의 호스트 한 벌(`attr`, 정렬)."""
    import json
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("PYTEST_", "WATCHDOG_PLUGIN", "WATCHDOG_TEST_PLUGIN"))
           and k != "LAPTOP_RUN_CONFIG_DIR"}
    env["HOME"] = str(home)
    # 사용자 site(`~/.local`)는 HOME 에서 짓는다 — HOME 만 바꾸면 거기 깔린 pytest 를 자식이 못 싣는다
    # (노트북 게이트 실측). 부모의 사용자 site 를 그대로 물려준다.
    import site
    env.setdefault("PYTHONUSERBASE", site.getuserbase())
    env.update(extra)
    code = ("import json, conftest\n"
            f"print(json.dumps(sorted(conftest.{attr})))\n")
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True,
                       timeout=120, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_remote_guard_blocks_configured_hosts(tmp_path, monkeypatch):
    """선례 #178 — 테스트가 실제 원격 서버에 실행기를 띄웠다. 가드는 주소 글자 대신 덮기 전의 진짜
    설정(remote-run 의 `hosts`, 노트북 laptop-run 의 `host`)에서 읽은 호스트와, 트리 안 플러그인이
    `TEAM_LITERALS` 로 선언한 팀 서버 호스트를 막는다(이슈 #1054). 호스트는 토큰 경계에서만 잡는다.
    가드가 빠져도 이 테스트 자신이 어디에도 닿지 않게 PATH 의 ssh 를 가짜로 둔다."""
    import json

    import helpers
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "ssh").write_text("#!/bin/sh\nexit 0\n")
    (fake_bin / "ssh").chmod(0o755)
    monkeypatch.setenv("PATH", str(fake_bin))

    # ① 설정 읽기 — 목록 꼴, 옛 단일 꼴, 노트북 설정. 없는 파일·깨진 파일은 건너뛴다.
    rr = tmp_path / "remote-run.json"
    rr.write_text(json.dumps({"hosts": [{"host": "192.0.2.43", "user": "u"},
                                        {"host": "192.0.2.42", "user": "u"}]}))
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps({"host": "192.0.2.41", "user": "u"}))
    lp = tmp_path / "laptop-run.json"
    lp.write_text(json.dumps({"host": "192.0.2.99", "user": "u"}))
    broken = tmp_path / "broken.json"
    broken.write_text("{깨짐")
    hosts = helpers.remote_guard_hosts(str(rr), [str(lp), str(broken), str(tmp_path / "none.json")])
    assert hosts == {"192.0.2.43", "192.0.2.42", "192.0.2.99"}
    assert helpers.remote_guard_hosts(str(legacy)) == {"192.0.2.41"}
    assert helpers.remote_guard_hosts(str(tmp_path / "none.json"), [str(broken)]) == frozenset()

    # ② 가드 — 설정에 든 호스트는 막고(리스트·문자열 argv 모두), 양 상태로 나머지는 지나간다.
    guarded = helpers.guard_popen(subprocess.Popen, hosts)
    for argv in (["ssh", "u@192.0.2.43", "version"], ["ssh", "-T", "u@192.0.2.99", "true"],
                 "ssh u@192.0.2.42 true"):
        with pytest.raises(AssertionError, match="실제 원격 호스트"):
            guarded(argv)
    p = guarded(["ssh", "u@192.0.2.7", "true"])
    assert p.wait() == 0
    # 막을 주소가 없으면 감싸지 않는다 — 받은 Popen 을 그대로 돌려준다.
    real = object()
    assert helpers.guard_popen(real, frozenset()) is real

    # ②-b 경계 — 호스트 글자가 다른 낱말·경로 안에 들어 있으면 막지 않는다(양 상태).
    edge = helpers.guard_popen(subprocess.Popen, {"dev", "192.0.2.43"})
    for argv in (["ssh", "u@dev", "true"], ["ssh", "dev:22"], ["git", "fetch", "ssh://dev/r.git"],
                 "ssh dev true", ["ssh", "-o", "HostName=dev", "x"], ["ssh", "192.0.2.43"]):
        with pytest.raises(AssertionError, match="실제 원격 호스트"):
            edge(argv)
    for argv in (["ssh", "-F", "/dev/null", "u@192.0.2.7"], ["ssh", "develop"], ["ssh", "u@devbox"],
                 ["ssh", "u@192.0.2.430"], ["ssh", "u@192.0.2.4"], ["ssh", "nodev", "/x/dev"]):
        assert edge(argv).wait() == 0, argv

    # ②-c 팀 서버 호스트 — 플러그인 `TEAM_LITERALS` 중 호스트 꼴만(URL 은 호스트를 꺼내고, 메일·
    #      캘린더 ID 같은 `@` 값과 공백 든 값은 뺀다). 읽는 것은 개인 리터럴 그물의 AST 리더다.
    wd = tmp_path / "wd"
    (wd / "plugins" / "teamy").mkdir(parents=True)
    (wd / "plugins" / "teamy" / "plugin.py").write_text(
        'TEAM_LITERALS = frozenset({"192.0.2.50", "build.corp.invalid", "https://192.0.2.51:8443/x",'
        ' "cal@example.com", "not a host"})\n', encoding="utf-8")
    assert helpers.team_guard_hosts(str(wd)) == {"192.0.2.50", "build.corp.invalid", "192.0.2.51"}

    # ③ 이 스위트의 Popen 자리에는 그 가드가 conftest 가 읽은 호스트를 쥐고 꽂혀 있다
    #    (subprocess.run 도 이 자리를 지난다). conftest 는 import 하지 않고 실린 모듈을 본다.
    #    막을 호스트가 하나도 없으면(사용자 설정도 팀 리터럴도 없는 머신 — CI 러너) 가드는
    #    감싸지 않으니(② 끝 줄) 그 자리에는 진짜 Popen 이 그대로 있다.
    import inspect
    root_conftest = sys.modules["conftest"]
    assert root_conftest._TEAM_HOSTS == helpers.team_guard_hosts()
    assert root_conftest._GUARD_HOSTS == root_conftest._REAL_REMOTE_HOSTS | root_conftest._TEAM_HOSTS
    if root_conftest._GUARD_HOSTS:
        assert subprocess.Popen.__qualname__ == "guard_popen.<locals>.guarded"
        assert set(inspect.getclosurevars(subprocess.Popen).nonlocals["hosts"]) \
            == set(root_conftest._GUARD_HOSTS)
    else:
        assert subprocess.Popen.__qualname__ != "guard_popen.<locals>.guarded"

    # ④ 루트 conftest 는 진짜 설정 자리(HOME 아래 remote-run, laptop-run)에서 호스트를 읽는다.
    home = tmp_path / "home"
    (home / ".config" / "remote-run").mkdir(parents=True)
    (home / ".config" / "laptop-run").mkdir(parents=True)
    assert _conftest_hosts(home) == []
    (home / ".config" / "remote-run" / "config.json").write_text(rr.read_text())
    (home / ".config" / "laptop-run" / "config.json").write_text(lp.read_text())
    assert _conftest_hosts(home) == ["192.0.2.42", "192.0.2.43", "192.0.2.99"]
    # 노트북 호스트 한 벌(`_REAL_LAPTOP_HOSTS`)은 laptop-run 설정에서만 온다.
    assert _conftest_hosts(home, "_REAL_LAPTOP_HOSTS") == ["192.0.2.99"]
    # laptop-run 설정 디렉터리를 env 로 옮긴 머신도 그 자리의 호스트를 막는다.
    alt = tmp_path / "alt-laptop"
    alt.mkdir()
    (alt / "config.json").write_text(json.dumps({"host": "192.0.2.77", "user": "u"}))
    assert "192.0.2.77" in _conftest_hosts(home, LAPTOP_RUN_CONFIG_DIR=str(alt))


def test_suite_never_sees_the_towers_remote_run_config():
    """conftest 가 타워의 실제 자리 셋을 없는 자리로 돌린다 — 타워에 설정이 생긴 뒤에도
    이 스위트의 머지 게이트가 원격으로 새지 않는다."""
    real = {"REMOTE_RUN_CONFIG": "~/.config/remote-run/config.json",
            "REMOTE_RUN_OFF": "~/.config/remote-run/off",
            "REMOTE_RUN_SEM_A": "~/.local/state/remote-run/local-a.lock"}
    for name, path in real.items():
        value = getattr(merge_worker, name)
        assert value != os.path.expanduser(path), name
        assert not os.path.exists(value), (name, value)


def test_local_gate_env_drops_console_plugin_vars(monkeypatch):
    """게이트 자식은 콘솔의 플러그인 설정을 물려받지 않는다(판 B 머지 전 리뷰 Critical) — 배포 뒤
    콘솔의 `WATCHDOG_PLUGIN_PATH` 는 tests/ 없는 배포 사본이라, 받으면 브랜치 대신 배포본을 잰다.
    워커 자신의 환경과 다른 `WATCHDOG_*`(트래커 DB 등)는 그대로다."""
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", "/deployed/watchdog-personal")
    monkeypatch.setenv("WATCHDOG_PLUGINS", "webpush")
    monkeypatch.setenv("WATCHDOG_RELAY_SSH", "localhost")
    local = _fake_local_gate(monkeypatch)
    merge_worker._local_gate(spec_of("claude"), ".", None)
    assert len(local) == 1
    env = local[0]["env"]
    assert "WATCHDOG_PLUGIN_PATH" not in env and "WATCHDOG_PLUGINS" not in env, env
    assert env["ESQ_TEST_LOCAL"] == "1" and env["WATCHDOG_RELAY_SSH"] == "localhost"
    assert os.environ["WATCHDOG_PLUGIN_PATH"] == "/deployed/watchdog-personal"


# ── claude 의 원격(이슈 #1026) — spec 키를 읽는다, 없으면 edge 는 옛 상수 ───────────

def test_remote_place_prefers_spec_key(tmp_path):
    remote = {"config": str(tmp_path / "c.json")}
    assert merge_worker._remote_place(remote, "config", "/x") == str(tmp_path / "c.json")
    assert merge_worker._remote_place({}, "config", "/x") == "/x"
    assert merge_worker._remote_place({"config": "~/a"}, "config", "/x") == os.path.expanduser("~/a")


def test_remote_enabled_reads_spec_keys(tmp_path):
    gate_root = tmp_path / "g"
    client = gate_root / "tools" / "laptop-run" / "bin" / "laptop-run"
    client.parent.mkdir(parents=True)
    client.write_text("#!/bin/sh\n")
    client.chmod(0o755)
    conf = tmp_path / "lr" / "config.json"
    conf.parent.mkdir()
    spec = {"remote": {"client": "tools/laptop-run/bin/laptop-run", "args": [],
                       "config": str(conf), "off": str(tmp_path / "lr" / "off"),
                       "sem": str(tmp_path / "lr" / "local-merge.lock")}}
    assert merge_worker._remote_enabled(spec, str(gate_root)) is False   # 설정이 없다
    conf.write_text("{}")
    assert merge_worker._remote_enabled(spec, str(gate_root)) is True
    (tmp_path / "lr" / "off").write_text("")
    assert merge_worker._remote_enabled(spec, str(gate_root)) is False


def test_remote_without_keys_still_uses_remote_run_constants(tmp_path, monkeypatch):
    """edge 행(키 없음)의 동작은 바뀌지 않는다 — 양 상태."""
    gate_root = tmp_path / "g"
    client = gate_root / "bin" / "remote-run"
    client.parent.mkdir(parents=True)
    client.write_text("#!/bin/sh\n")
    client.chmod(0o755)
    spec = {"remote": {"client": "bin/remote-run", "args": []}}
    assert merge_worker._remote_enabled(spec, str(gate_root)) is False   # conftest: 없는 자리
    conf = tmp_path / "rr.json"
    conf.write_text("{}")
    monkeypatch.setattr(merge_worker, "REMOTE_RUN_CONFIG", str(conf))
    assert merge_worker._remote_enabled(spec, str(gate_root)) is True


def test_acquire_sem_takes_the_given_path(tmp_path):
    f = merge_worker._acquire_sem_a(1, str(tmp_path / "s" / "local-merge.lock"))
    assert f is not None and os.path.exists(tmp_path / "s" / "local-merge.lock")
    f.close()
    assert not os.path.exists(merge_worker.REMOTE_RUN_SEM_A)          # 옛 자리는 안 건드렸다


def test_claude_spec_has_laptop_run_remote():
    import config
    r = config.MERGE_REPOS["claude"]["remote"]
    assert r["client"] == "tools/laptop-run/bin/laptop-run"
    assert r["args"] == ["claude-test", "--priority", "merge", "--wait", "--deadline", "720"]
    assert set(r) == {"client", "args", "config", "off", "sem"}


def test_local_gate_env_forbids_delegation(monkeypatch):
    """로컬 게이트 자식은 esq-test 의 143 위임을 타지 않는다(Review Focus 1). claude-test 의 노트북 위임은 걷혔으므로
    (이슈 #2294 판 A 작업 4) 그것을 막던 `CLAUDE_TEST_LOCAL` 은 더 두지 않는다."""
    monkeypatch.delenv("CLAUDE_TEST_LOCAL", raising=False)
    env = merge_worker._gate_env()
    assert env["ESQ_TEST_LOCAL"] == "1" and "CLAUDE_TEST_LOCAL" not in env


def test_suite_never_sees_the_towers_laptop_run_config():
    import config
    r = config.MERGE_REPOS["claude"]["remote"]
    for key in ("config", "off", "sem"):
        p = merge_worker._remote_place(r, key, "/unused")
        assert not p.startswith(os.path.expanduser("~/.config/laptop-run")), key
        assert not p.startswith(os.path.expanduser("~/.local/state/laptop-run")), key


@needs_claude_home("tools", "laptop-run", "lines.py")   # claude-home 도구 — 없는 사본은 건너뛴다(4단계 판 A · #2294 판 A)
def test_laptop_run_infra_line_is_what_merge_worker_reads():
    """클라이언트의 인프라 줄(lines.infra)과 머지 워커의 사유 읽기(_remote_reason)를 묶는 그물.
    laptop-run 쪽 test_lines 는 정규식을 복사해 쓰므로 머지 워커가 바뀌어도 초록이다."""
    import importlib.util
    p = str(claude_home_root() / "tools" / "laptop-run" / "lines.py")
    spec = importlib.util.spec_from_file_location("laptop_run_lines", p)
    lines = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lines)
    assert merge_worker._remote_reason(lines.infra("x") + "\n", 69) == "x"
    assert lines.INFRA_PREFIX in merge_worker._INFRA_PREFIXES


# ── 관제소 머지 게이트의 전체 시험을 등록 PC 로(`bin/pc-run`, 이슈 #20228 판 3) ─────────────────────

@pytest.fixture
def pr(repo, tmp_path, monkeypatch):
    """`rr` 과 같되 가짜 클라이언트 자리가 `bin/pc-run` 이고 remote-run 설정 파일이 없다(gate_cwd 가 빈 edge 행을 빌린다)."""
    d = tmp_path / "pr"
    d.mkdir()
    client = repo / "bin" / "pc-run"
    client.parent.mkdir(exist_ok=True)
    client.write_text(FAKE_CLIENT)
    client.chmod(0o755)
    _sh(repo, "add", ".")
    _sh(repo, "commit", "-m", "가짜 pc-run")
    monkeypatch.setenv("FAKE_RR_DIR", str(d))
    monkeypatch.setenv("FAKE_RR_REPO", str(repo))
    return d


def _pr_spec():
    return dict(spec_of(), gate=["bin/esq-test", "--here"],
                remote={"client": "bin/pc-run", "args": ["claude-test", "--priority", "merge", "--wait", "--deadline", "1800"],
                        "local_share": 1560})


def _fake_here_gate(monkeypatch):
    """`_fake_local_gate` 는 `--here` 없는 명령만 받는다 — 이 갈래의 로컬 한 번은 선언 명령 그대로(`--here` 포함)다."""
    calls = []

    def fake_run(cmd, *args, **kwargs):
        assert cmd == ["bin/esq-test", "--here"], cmd
        calls.append(kwargs)
        return subprocess.CompletedProcess(cmd, 0, stdout=GREEN_OUT, stderr="")
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake_run)
    return calls


def test_pcrun_is_enabled_without_a_remote_run_config(pr, monkeypatch):
    assert not os.path.exists(merge_worker.REMOTE_RUN_CONFIG)
    _remote(pr, GREEN_OUT, 0)
    _fake_here_gate(monkeypatch)
    ok, _summary, _g = merge_worker.run_gate(_pr_spec(), "feature", "develop", 41)
    assert ok is True
    argv = (pr / "argv").read_text().split()
    assert argv[:2] == ["claude-test", "--priority"] and argv[-2:] == ["--", "--here"]
    assert "merge #41 feature" in (pr / "argv").read_text()


def test_pcrun_off_switch_uses_the_local_gate(pr, monkeypatch):
    open(config.PCRUN_OFF, "w").close()
    local = _fake_here_gate(monkeypatch)
    ok, _s, _g = merge_worker.run_gate(_pr_spec(), "feature", "develop", 42)
    assert ok is True and len(local) == 1 and not (pr / "argv").exists()


def test_pcrun_infra_line_folds_to_one_local_run_on_the_tower_merge_place(pr, monkeypatch):
    _remote(pr, "PC-RUN 인프라 실패 — PC 자리 없음 — pc-b closed. 빨강이 아니다. (exit 69)\n", 69)
    local = _fake_here_gate(monkeypatch)
    paths = []
    real = merge_worker._acquire_sem_a
    monkeypatch.setattr(merge_worker, "_acquire_sem_a", lambda cap, path=None: paths.append(path) or real(cap, path))
    ok, summary, _g = merge_worker.run_gate(_pr_spec(), "feature", "develop", 43)
    assert ok is True and len(local) == 1
    assert summary.endswith("로컬 폴백 게이트(원격 인프라 실패: PC 자리 없음 — pc-b closed)")
    assert gatelog.read(43).startswith("PC-RUN 인프라 실패 — PC 자리 없음"), "pc-run 갈래의 폴백 머리는 PC-RUN 이다"
    import pcrun
    assert paths == [pcrun.slot_path("M")]


def test_pcrun_judges_only_the_last_attempt_after_a_resend(pr, monkeypatch):
    """앞 시도(PC 를 빼고 다시 보냈다)의 출력이 다음 시도와 이어 붙어 한 게이트 출력으로 판정되면, 앞 시도의 마크가 뒤 시도의
    「안 돌았다」를 가리고(부분 문자열 판정) 앞 시도의 진 이름이 base 다시 돌기·flaky 에 섞인다. 판정은 마지막 표지 뒤만, 로그는 전부."""
    import pcrun
    from test_merge_worker import SKIPPED_OUT
    _remote(pr, GREEN_OUT + pcrun.RESEND_LINE + "\n" + SKIPPED_OUT, 0)
    _fake_here_gate(monkeypatch)
    ok, summary, _g = merge_worker.run_gate(_pr_spec(), "feature", "develop", 44)
    assert ok is False and "test task" in summary, summary
    log = gatelog.read(44)
    assert log.count("esq-test 요약") == 2 and pcrun.RESEND_LINE in log, "로그는 두 시도를 다 든다"


def test_pcrun_last_attempt_splits_on_the_last_marker_only():
    import pcrun
    m = pcrun.RESEND_LINE
    assert pcrun.last_attempt("a\nb\n") == "a\nb\n"
    assert pcrun.last_attempt(f"a\n{m}\nb\n{m}\nc\n") == "c\n"
    assert pcrun.last_attempt(f"a\n{m}\n") == ""
    assert pcrun.last_attempt(f"a\nx{m}\nb\n") == f"a\nx{m}\nb\n", "줄 머리가 아니면 표지가 아니다"
    assert pcrun.plain(m) == m and " : " not in m, "표지는 게이트 마크를 못 만든다"


def test_quick_copy_drops_remote_and_full_copies_keep_it():
    spec = {**_pr_spec(), "quick": {"cmd": ["bin/claude-test", "--only", "precheck"], "marks": ("m",), "timeout": 60,
                                    "full_paths": ("x",), "full_grep": "X"}}
    assert "remote" not in merge_worker._gate_copy(spec, ["a"], ("m",), 60, late_holds=True, remote=False)
    assert merge_worker._gate_copy(spec, ["a"], ("m",), 60)["remote"]["client"] == "bin/pc-run"


def test_pcrun_infra_line_is_what_merge_worker_reads():
    """`bin/pc-run` 의 인프라 끝 줄(`pcrun.infra_line`)과 머지 워커의 사유 읽기(`_remote_reason`)를 묶는 그물."""
    import pcrun
    assert merge_worker._remote_reason(pcrun.infra_line("PC 자리 없음") + "\n", 69) == "PC 자리 없음"
