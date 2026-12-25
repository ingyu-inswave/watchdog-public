"""멈춤 문(이슈 #2112 판 2, 설계 5.7) — `session-stop-gate.sh`·`session-stop.py`·SessionStart 의 cap.

표식이 없으면 셸이 파이썬 없이 0 으로 끝난다. 표식이 있으면 어느 턴이든 deny + `continue:false` 를 내고 표식을
남긴다. 표식 offset 뒤에 사람이 친 글로 연 턴(훅 `prompt_id` 의 user 행, `origin.kind=human`)만 문이 표식을 지운다.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys

import pytest

import sessionctl
import transcript_data as td
from transcript_data import T

BASH = shutil.which("bash")                 # env 의 PATH 를 비워도 bash 자체는 찾게
WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(WD, "claude-plugin", "hooks")
SID = td.SID


def _gate(tmp_path, data, marker=None, extra_env=None):
    root = tmp_path / "ctl"
    if marker is not None:
        (root / SID).mkdir(parents=True, exist_ok=True)
        (root / SID / "stop").write_text(marker)
    env = dict(os.environ, WATCHDOG_SESSION_CTL=str(root), CLAUDE_CODE_SESSION_ID=SID, **(extra_env or {}))
    p = subprocess.run([BASH, os.path.join(HOOKS, "session-stop-gate.sh")], input=json.dumps(data), env=env,
                       capture_output=True, text=True, timeout=20)
    assert p.returncode == 0, p.stderr
    return (json.loads(p.stdout) if p.stdout.strip() else None), root / SID / "stop"


def test_no_marker_is_silent_without_python(tmp_path):
    out, _ = _gate(tmp_path, {"prompt_id": "p1"}, extra_env={"PATH": "/nonexistent"})   # python3 를 못 찾아도 0
    assert out is None


def test_no_marker_never_starts_python(tmp_path):
    """표식이 없으면 PATH 에 python3 가 있어도 띄우지 않는다 — 모든 도구 호출의 비용이 파일 확인 하나다."""
    pbin = tmp_path / "pbin"
    pbin.mkdir()
    (pbin / "dirname").symlink_to(shutil.which("dirname"))
    ran = tmp_path / "python-ran"
    (pbin / "python3").write_text(f"#!{BASH}\n: > {ran}\n")
    (pbin / "python3").chmod(0o755)
    out, _ = _gate(tmp_path, {"prompt_id": "p1"}, extra_env={"PATH": str(pbin)})
    assert out is None and not ran.exists()
    out, _ = _gate(tmp_path, {"prompt_id": "p1"}, "7 p1 0\n", extra_env={"PATH": str(pbin)})
    assert ran.exists()                          # 표식이 있으면 띄운다 — 이 시험의 가짜 python3 가 살아 있다는 증거


def test_gate_denies_every_turn_until_a_later_human_turn(tmp_path):
    tp = tmp_path / "t.jsonl"
    tp.write_text(td.lines([td.turn_user("일", "p1", ts=T(0))]))
    off = tp.stat().st_size
    for pid in ("p1", "p2-task-notification", "p1"):                         # 본 턴·배경 알림 턴·병렬 호출
        out, marker = _gate(tmp_path, {"prompt_id": pid, "transcript_path": str(tp)}, f"7 p1 {off}\n")
        hs = out["hookSpecificOutput"]
        assert out["continue"] is False and out["stopReason"].startswith("[관제소 멈춤 7]")
        assert hs["permissionDecision"] == "deny" and marker.exists()
    with open(tp, "a") as f:
        f.write(td.lines([td.turn_user("터미널에서 친 글", "p3", pi=2, ts=T(5))]))
    out, marker = _gate(tmp_path, {"prompt_id": "p3", "transcript_path": str(tp)}, f"7 p1 {off}\n")
    assert out is None and not marker.exists()


def test_human_turn_before_the_marker_does_not_release(tmp_path):
    tp = tmp_path / "t.jsonl"
    tp.write_text(td.lines([td.turn_user("앞서 친 글", "p0", ts=T(0))]))
    out, marker = _gate(tmp_path, {"prompt_id": "p0", "transcript_path": str(tp)}, f"7 p1 {tp.stat().st_size}\n")
    assert out["continue"] is False and marker.exists()


def test_turns_not_typed_by_a_human_do_not_release(tmp_path):
    """표식 뒤에 연 턴이어도 사람이 친 글이 아니면(배경 작업 알림·다른 세션 글·도구 결과) 막는다 — 실측 7 의 샘."""
    tp = tmp_path / "t.jsonl"
    tp.write_text(td.lines([td.turn_user("일", "p1", ts=T(0))]))
    off = tp.stat().st_size
    with open(tp, "a") as f:
        f.write(td.lines([td.turn_user("<task-notification>x", "p2", pi=2, kind="task-notification", ts=T(2)),
                          td.peer_turn("다른 세션 글", "p4", ts=T(3)),
                          dict(td.tool_result(), promptId="p5", origin={"kind": "human"}),
                          td.turn_user("다른 턴의 사람 글", "p6", pi=3, ts=T(4))]))       # 훅의 턴이 아니면 풀지 않는다
    for pid in ("p2", "p4", "p5", ""):
        out, marker = _gate(tmp_path, {"prompt_id": pid, "transcript_path": str(tp)}, f"7 p1 {off}\n")
        assert out["continue"] is False and marker.exists(), pid


def test_broken_marker_still_denies(tmp_path):
    """깨진 표식도 사람이 멈춤을 원했다 — 요청 id 를 「?」 로 막고, offset 을 모르니 풀지도 않는다."""
    tp = tmp_path / "t.jsonl"
    tp.write_text(td.lines([td.turn_user("터미널 글", "p3", ts=T(0))]))
    out, marker = _gate(tmp_path, {"prompt_id": "p3", "transcript_path": str(tp)}, "garbage\n")
    assert out["stopReason"].startswith("[관제소 멈춤 ?]") and marker.exists()
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def _cap(tmp_path, args):
    """`args`(명령에 붙는 글)로 SessionStart 훅을 돌린 뒤의 cap."""
    env = dict(os.environ, WATCHDOG_SESSION_CTL=str(tmp_path / "ctl"), CLAUDE_CODE_SESSION_ID=SID, WATCHDOG_TREE=WD,
               WATCHDOG_OPS="http://127.0.0.1:9", WATCHDOG_TOKEN="t")        # issue-attach 가 라이브 콘솔에 닿지 않게
    subprocess.run([sys.executable, os.path.join(HOOKS, "session-issue-context.py"), *args], env=env, input="{}",
                   capture_output=True, text=True, timeout=20)
    return (tmp_path / "ctl" / SID / "cap").read_text()


@pytest.mark.parametrize("args, cap", [([], "1\n"), (["2"], "2\n"), (["x"], "1\n"), ([""], "1\n"), (["-2"], "1\n"), (["2\n"], "1\n"), (["２"], "1\n")])
def test_session_start_writes_cap(tmp_path, monkeypatch, args, cap):
    """판 번호는 `hooks.json` 의 인자다 — 앞서 뜬 세션은 제 옛 등록대로 인자 없이 부르고 1 을 적는다."""
    assert _cap(tmp_path, args) == cap
    monkeypatch.setenv("WATCHDOG_SESSION_CTL", str(tmp_path / "ctl"))
    assert sessionctl.has_gate(SID)             # 멈춤이 듣는 가장 낮은 판은 1 그대로다


def test_registered_version_travels_with_the_gate_timeout(tmp_path):
    """cap 2 는 「시한이 사흘이라 허가를 기다릴 수 있다」는 말이다 — 둘은 같은 `hooks.json` 에 함께 있어야 한다."""
    with open(os.path.join(HOOKS, "hooks.json"), encoding="utf-8") as f:
        hooks = json.load(f)["hooks"]
    ctx, = [h for g in hooks["SessionStart"] for h in g["hooks"] if "session-issue-context.py" in h["command"]]
    gate, = [h for g in hooks["PreToolUse"] for h in g["hooks"] if "session-stop-gate.sh" in h["command"]]
    args = shlex.split(ctx["command"])[2:]
    assert (args, gate["timeout"]) == (["2"], 259200) and _cap(tmp_path, args) == "2\n"
