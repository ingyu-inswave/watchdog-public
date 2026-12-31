"""머지 진행 기록(이슈 #1328 D1·D2·D5) — 워커가 네 시각과 단계 사건을 남기고, 도는 동안 게이트 로그에 덧붙인다.

그물의 축: ① 옛 DB 에 두 표가 생긴다(옛 행은 그대로) ② 진짜 `_run_gate_cmd` 로 가짜 게이트를 돌리는 동안 로그 파일·
단계 사건·평문 `/merge/<id>/log`(부분 표지)가 보이고, 끝나면 최종 파일이 stdout+stderr 이음으로 덮이며 단계 위치가 최종
파일 기준이다 ③ 시각은 집음 → 게이트 시작 → 게이트 끝 → 끝남 순이고 게이트 시간은 명령이 걸린 만큼이다
④ 건너뜀·빨강·시한 초과·원격(끝에 한꺼번에) 갈래.
"""
import json
import os
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import config  # noqa: E402
import defaults  # noqa: E402
import gatelog  # noqa: E402
import helpers  # noqa: E402
import merge_progress  # noqa: E402
import merge_queue  # noqa: E402
import merge_worker  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402
from test_merge_worker import _sh, conn, use_repo  # noqa: E402,F401


@pytest.fixture(autouse=True)
def _seat(monkeypatch):
    """요청은 이 머신에서 차례를 받았다 — 줄에 서는 몫은 `test_merge_worker_line.py` 가 잰다."""
    helpers.take_seat(monkeypatch)

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "gate-logs")

FAKE_CLAUDE_TEST = r'''#!/usr/bin/env python3
# 가짜 claude-test — 레인 줄을 claude-test 꼴로 찍는다. flush 를 일부러 안 한다(워커의 PYTHONUNBUFFERED 를 잰다).
import os, sys, time
print("[claude-test] pubgate : 실행됨 · 고객사 0 in 0.05s")
print("[claude-test] 짧은점검 : 실행됨 · 2 passed in 0.05s")
print("[claude-test] pytest : 실행됨 · 3 passed in 0.10s")
print("\x1b[33m색 줄\x1b[39m")
go = os.environ.get("GATE_GO")
end = time.time() + 30
while go and not os.path.exists(go) and time.time() < end:
    time.sleep(0.05)
print("[claude-test] plugin-edgesquare : 실행됨 · 1 passed in 0.01s")
print("[claude-test] plugin-personal : 실행됨 · 1 passed in 0.01s")
print("[claude-test] plugin-hooks : 실행됨 · 1/1 파일 rc=0")
print("[claude-test] diff-report : 실행됨 · 1 passed in 0.01s")
print("[claude-test] off-plugins : 건너뜀 · 표식 든 플러그인이 없다")
print("[claude-test] door : 실행됨 · 1 passed in 0.01s")
print("[claude-test] 판정 : 초록")
print("stderr 끝 줄", file=sys.stderr)
'''


@pytest.fixture
def claude_gate(tmp_path, monkeypatch):
    """main + feature 인 claude 대역 저장소 — main 에 가짜 `bin/claude-test` 를 심어 게이트가 실제로 돈다."""
    r = tmp_path / "claude-home"
    r.mkdir()
    _sh(r, "init", "-b", "main")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "checkout", "-b", "feature")
    (r / "b.txt").write_text("feature\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "feature work")
    _sh(r, "checkout", "main")
    (r / "bin").mkdir()
    gate = r / "bin" / "claude-test"
    gate.write_text(FAKE_CLAUDE_TEST)
    gate.chmod(gate.stat().st_mode | stat.S_IXUSR)
    _sh(r, "add", "."); _sh(r, "commit", "-m", "gate")     # base 가 움직였다 — 게이트가 돈다
    use_repo(monkeypatch, r, key="claude")
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "gate", ["bin/claude-test"])
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "gate_cwd", "")
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "gate_marks", ("판정 : 초록",))
    monkeypatch.delitem(config.MERGE_REPOS["claude"], "remote", raising=False)
    monkeypatch.setattr(merge_worker, "launch_repair", lambda *a, **kw: None)
    monkeypatch.setattr(merge_worker, "GATE_POLL_SEC", 0.05)
    return r


def _row(conn, repo="claude"):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록", repo=repo)
    tracker.merge_req_mark(conn, rid, "approved", "")
    return iid, rid


def _fresh():
    c = tracker.connect()
    return c


def _stages(rid):
    c = _fresh()
    try:
        return {s["name"]: s for s in tracker.merge_stages_map(c, [rid]).get(rid, [])}
    finally:
        c.close()


def _prog(rid):
    c = _fresh()
    try:
        return tracker.merge_progress_map(c, [rid]).get(rid)
    finally:
        c.close()


def _until(pred, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError("기다린 상태가 오지 않았다")


def test_old_db_gets_the_two_tables_and_keeps_rows(tmp_path, monkeypatch):
    path = str(tmp_path / "old.db")
    c = tracker.connect(path)
    rid = tracker.merge_req_create(c, 1, "i1-a", "초록", repo="edge")
    c.execute("DROP TABLE merge_progress")
    c.execute("DROP TABLE merge_stage")
    c.commit()
    c.close()
    raw = sqlite3.connect(path)
    names = {r[0] for r in raw.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    raw.close()
    assert "merge_progress" not in names, "전제 — 옛 DB 꼴"
    c = tracker.connect(path)
    try:
        assert tracker.merge_req(c, rid)["branch"] == "i1-a"
        assert tracker.merge_progress_map(c, [rid]) == {}, "옛 요청은 진행 행이 없다"
        tracker.merge_progress_reset(c, rid, "2026-10-27T10:00:00")
        tracker.merge_stage_put(c, rid, "준비", seq=0, started_at="2026-10-27T10:00:00", result="run")
        assert tracker.merge_progress_map(c, [rid])[rid]["picked_at"] == "2026-10-27T10:00:00"
        with pytest.raises(ValueError):
            tracker.merge_stage_put(c, rid, "준비", result="weird")
        with pytest.raises(ValueError):
            tracker.merge_progress_set(c, rid, nope=1)
    finally:
        c.close()


def test_live_gate_appends_records_stages_and_marks_plain_log_partial(conn, claude_gate, tmp_path, monkeypatch):
    go = tmp_path / "go"
    monkeypatch.setenv("GATE_GO", str(go))
    iid, rid = _row(conn)
    res = []
    t = threading.Thread(target=lambda: res.append(merge_worker.process(rid)), daemon=True)
    t.start()
    try:
        # ── 도는 중 ──
        _until(lambda: gatelog.exists(rid) and "pytest : 실행됨" in (gatelog.read(rid) or ""))
        assert "판정" not in gatelog.read(rid), "아직 끝 줄은 안 왔다 — 받은 부분만 있다"
        st = _until(lambda: (lambda s: s if s.get("plugin-edgesquare", {}).get("result") == "run" else None)(
            _stages(rid)))
        assert st["준비"]["result"] == "done" and st["준비"]["started_at"] and st["준비"]["ended_at"]
        assert st["pytest"]["result"] == "done"
        assert st["짧은점검"]["result"] == "done"
        assert st["pubgate"]["lane"] == 1 and st["pubgate"]["result"] == "done"
        p = _prog(rid)
        assert p["picked_at"] and p["gate_start_at"] and p["gate_end_at"] is None and p["finished_at"] is None
        assert (p["gate_where"], p["gate_profile"]) == ("local", "claude")
        c = _fresh()
        try:
            b = merge_progress.band(c, rid)
        finally:
            c.close()
        assert b["state"] == "running" and b["word"] == "게이트 도는 중"
        assert b["current"]["name"] == "plugin-edgesquare" and (b["idx"], b["total"]) == (4, 10)
        assert b["deadline_at"] is not None and b["gate_href"] == f"/merge/{rid}/gate" and "log_href" not in b
        # 평문 주소는 받은 부분 + 도는 중 표지
        import console
        monkeypatch.setattr(console, "_read_token", lambda: "tok")
        with LiveConsole() as lc:
            req = urllib.request.Request(lc.base + f"/merge/{rid}/log", headers={"X-Watchdog-Token": "tok"})
            with urllib.request.urlopen(req, timeout=10) as r:
                body = r.read().decode()
                assert r.headers.get(merge_queue.GATE_RUNNING_HEADER) == "1"
        assert "pytest : 실행됨" in body and "판정" not in body
    finally:
        go.write_text("go")
        t.join(30)
    assert res and res[0][2] == "ok", res
    # ── 끝난 뒤 ──
    text = gatelog.read(rid)
    assert text.endswith("[claude-test] 판정 : 초록\nstderr 끝 줄\n"), "최종 파일은 stdout+stderr 이음(정본)"
    raw = text.encode()
    st = _stages(rid)
    names = [n for n, s in sorted(st.items(), key=lambda kv: kv[1]["seq"]) if not s["lane"]]
    assert names == ["준비", "짧은점검", "pytest", "plugin-edgesquare", "plugin-personal", "plugin-hooks", "diff-report",
                     "off-plugins", "door", "올리기"]
    assert all(s["result"] == "done" for s in st.values()), st
    assert st["plugin-personal"]["log_offset"] == raw.index("[claude-test] plugin-personal".encode())
    p = _prog(rid)
    assert p["verdict_offset"] == raw.index("[claude-test] 판정".encode())
    assert p["gate_ok"] == 1 and p["gate_end_at"] and p["finished_at"]
    assert p["picked_at"] <= p["gate_start_at"] <= p["gate_end_at"] <= p["finished_at"]
    assert st["올리기"]["started_at"] == p["gate_end_at"] and st["올리기"]["ended_at"] == p["finished_at"]
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as lc:
        req = urllib.request.Request(lc.base + f"/merge/{rid}/log", headers={"X-Watchdog-Token": "tok"})
        with urllib.request.urlopen(req, timeout=10) as r:
            assert r.headers.get(merge_queue.GATE_RUNNING_HEADER) is None, "끝난 뒤엔 표지가 없다"
            assert r.read().decode() == text


class _Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def _fake_cmd(monkeypatch, clock, out, rc=0, took=100, raise_timeout=False):
    def fake(argv, cwd, env, timeout):
        clock.t += took
        if raise_timeout:
            raise subprocess.TimeoutExpired(argv, timeout, output=out, stderr="")
        return subprocess.CompletedProcess(argv, rc, stdout=out, stderr="")
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", fake)


def _read(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


# 짧은 점검 줄(이슈 #20121) — 픽스처 로그는 그 전에 받은 원문이라 앞에 붙인다.
PRE = "[claude-test] 짧은점검 : 실행됨 · 307 passed in 30.00s\n"


def test_red_precheck_shows_the_rest_as_not_run(conn, claude_gate, monkeypatch):
    """짧은 점검이 지면 나머지 단계는 「안 함」이고 실패 단계·진 시험이 머지 화면에 선다."""
    _fake_cmd(monkeypatch, _Clock(time.time()),
              "[claude-test] pubgate : 실행됨 · 고객사 0 in 40.00s\n"
              "[claude-test] 짧은점검 : 실패 · rc=1 · 1 failed, 306 passed in 30.00s\n"
              "[claude-test] 짧은점검 진 테스트 · FAILED tests/test_keys.py::t - x\n"
              "[claude-test] 멈춤 · 짧은 점검이 져서 나머지 시험은 돌지 않았다\n"
              "[claude-test] 판정 : RED\n", rc=1, took=50)
    defaults.put(conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "gate_red"
    c = _fresh()
    try:
        b = merge_progress.band(c, rid)
    finally:
        c.close()
    assert b["fail"]["stage"] == "짧은점검" and b["fail"]["line"] == "FAILED tests/test_keys.py::t - x"
    assert {s["name"]: s["state"] for s in b["stages"]} == {
        "준비": "done", "짧은점검": "fail", "pytest": "close", "plugin-edgesquare": "close", "plugin-personal": "close",
        "plugin-hooks": "close", "diff-report": "close",
        "off-plugins": "close", "door": "close", "올리기": "close"}


def test_times_follow_pick_gate_finish_with_a_fixed_clock(conn, claude_gate, monkeypatch):
    clock = _Clock(time.mktime((2026, 10, 27, 19, 41, 0, 0, 0, -1)))
    monkeypatch.setattr(merge_worker, "_wall", clock)
    _fake_cmd(monkeypatch, clock, PRE + _read("claude-green-flaky.log"), took=160)
    iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok"
    p = _prog(rid)
    assert (p["picked_at"], p["gate_start_at"], p["gate_end_at"], p["finished_at"]) == (
        "2026-10-27T19:41:00", "2026-10-27T19:41:00", "2026-10-27T19:43:40", "2026-10-27T19:43:40")
    st = _stages(rid)
    # 가짜 명령은 줄을 흘리지 않았다 — 첫 번호 단계만 시작 시각을 알고, 나머지는 위치·결과만(정직한 근사)
    pre = st["짧은점검"]
    assert pre["started_at"] == "2026-10-27T19:41:00" and pre["ended_at"] == "2026-10-27T19:43:40"
    assert st["plugin-hooks"]["started_at"] is None and st["plugin-hooks"]["result"] == "done"
    assert st["plugin-hooks"]["log_offset"] == gatelog.read(rid).encode().index("[claude-test] plugin-hooks".encode())


def test_skipped_gate_is_flagged(conn, claude_gate):
    _sh(claude_gate, "checkout", "feature")
    _sh(claude_gate, "merge", "main", "-m", "take main")     # 브랜치가 main 끝을 이미 담는다
    _sh(claude_gate, "checkout", "main")
    iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok"
    p = _prog(rid)
    assert p["gate_skipped"] == 1 and p["gate_start_at"] is None and p["finished_at"]
    st = _stages(rid)
    assert st["준비"]["result"] == "done" and st["올리기"]["result"] == "done"
    c = _fresh()
    try:
        b = merge_progress.band(c, rid)
    finally:
        c.close()
    assert b["skipped"] and b["word"] == "머지됨" and b["gate_sec"] is None and b["total_sec"] is not None


def test_red_gate_records_failed_stage_and_first_line(conn, claude_gate, monkeypatch):
    _fake_cmd(monkeypatch, _Clock(time.time()), PRE + _read("claude-red.log"), rc=1)
    defaults.put(conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "gate_red"
    p = _prog(rid)
    assert p["gate_ok"] == 0 and p["finished_at"]
    st = _stages(rid)
    assert st["pytest"]["result"] == "fail" and st["plugin-edgesquare"]["result"] == "done"
    assert "올리기" not in st
    c = _fresh()
    try:
        b = merge_progress.band(c, rid)
    finally:
        c.close()
    assert b["word"] == "머지 실패" and b["fail"]["stage"] == "pytest" and b["fail"]["kind"] == "빨강"
    assert b["fail"]["line"] == "FAILED tests/test_personal_literals.py::test_publish_tree_has_no_personal_literal"
    up = next(s for s in b["stages"] if s["name"] == "올리기")
    assert up["state"] == "close", "실패로 안 한 단계는 「안 함」(결정 36)"
    assert b["idx"] == 3


@pytest.mark.parametrize("argv", [["bin/claude-test"], ["bin/claude-test", "--only", "precheck"]])
def test_a_red_lane_alone_shows_the_precheck_stage(conn, claude_gate, monkeypatch, argv):
    """발행 게이트만 졌을 때 머지 화면이 「단계 모름」이었다(이슈 #20121 판 3) — 실패 단계는 짧은점검이고 첫 실패 줄은 그
    레인의 줄이다."""
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "gate", argv)
    text = ("[claude-test] pubgate : 실패 · 비밀 0 · 리터럴 0 · 고객사 1 in 30.00s\n"
            "[claude-test] pubgate 적중 · customer · a.py:3\n"
            "[claude-test] 개인점검 : 실행됨 · 114 passed in 5.00s\n"
            "[claude-test] 짧은점검 : 실행됨 · 307 passed in 20.00s\n"
            "[claude-test] 판정 : RED\n")
    _fake_cmd(monkeypatch, _Clock(time.time()), text, rc=1)
    defaults.put(conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "gate_red"
    c = _fresh()
    try:
        b = merge_progress.band(c, rid)
        brief = merge_progress.fail_briefs(c, [dict(tracker.merge_req(c, rid))])[rid]
    finally:
        c.close()
    assert b["fail"]["stage"] == brief["stage"] == "짧은점검"
    assert b["fail"]["line"].startswith("[claude-test] pubgate : 실패 · ")


def test_timeout_is_recorded_as_timeout(conn, claude_gate, monkeypatch):
    _fake_cmd(monkeypatch, _Clock(time.time()), PRE + "[claude-test] pytest : 실행됨 · 1 passed in 1s\n",
              raise_timeout=True)
    defaults.put(conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강이 다음 일을 부르는 것이 주제다(#20837)
    iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "gate_red"
    p = _prog(rid)
    assert p["gate_timeout"] == 1 and p["gate_ok"] == 0
    st = _stages(rid)
    assert st["plugin-edgesquare"]["result"] == "fail", "시한에 걸린 도는 단계는 실패"
    c = _fresh()
    try:
        b = merge_progress.band(c, rid)
    finally:
        c.close()
    assert b["fail"]["kind"] == "시한 초과" and b["fail"]["stage"] == "plugin-edgesquare"


def test_remote_gate_parses_stages_after_the_fact(conn, claude_gate, monkeypatch):
    helpers.take_seat(monkeypatch, "lg", here=False)
    monkeypatch.setattr(merge_worker, "_remote_enabled", lambda spec, temp: True)
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "remote", {"client": "x", "args": []})
    seen = {}

    def client(argv, cwd, t0, budget=None, env=None):
        c = _fresh()
        try:
            seen["mid"] = tracker.merge_progress_map(c, [rid])[rid]
        finally:
            c.close()
        return _read("claude-green-flaky.log"), 0
    monkeypatch.setattr(merge_worker, "_run_remote_client", client)
    iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok"
    assert seen["mid"]["gate_where"] == "remote" and seen["mid"]["gate_end_at"] is None
    st = _stages(rid)
    assert st["pytest"]["result"] == "done" and st["pytest"]["started_at"] is None, "원격은 시각을 모른다"
    assert st["diff-report"]["log_offset"] is not None
    assert _prog(rid)["gate_where"] == "remote"


def test_gate_env_streams_python_gates():
    assert merge_worker._gate_env()["PYTHONUNBUFFERED"] == "1"


def test_run_gate_cmd_keeps_stdout_and_stderr_apart_and_times_out(tmp_path):
    script = tmp_path / "g.py"
    script.write_text("import sys,time\nprint('a')\nprint('b', file=sys.stderr)\nprint('c')\n")
    g = merge_worker._run_gate_cmd([sys.executable, str(script)], cwd=str(tmp_path), env=dict(os.environ),
                                   timeout=10)
    assert (g.returncode, g.stdout, g.stderr) == (0, "a\nc\n", "b\n")
    slow = tmp_path / "s.py"
    slow.write_text("import time\nprint('x', flush=True)\ntime.sleep(30)\n")
    t0 = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired) as e:
        merge_worker._run_gate_cmd([sys.executable, str(slow)], cwd=str(tmp_path), env=dict(os.environ), timeout=1)
    assert time.monotonic() - t0 < 10
    assert e.value.output == "x\n"


def test_broken_stage_parser_never_changes_the_merge(conn, claude_gate, tmp_path, monkeypatch, capsys):
    """기록은 머지를 바꾸지 않는다 — 파서가 줄마다 던져도 게이트 출력·판정·머지는 그대로다."""
    import gate_stages

    def boom(self, *a, **k):
        raise RuntimeError("파서 고장")
    monkeypatch.setattr(gate_stages.StageParser, "feed", boom)
    (tmp_path / "go").write_text("go")
    monkeypatch.setenv("GATE_GO", str(tmp_path / "go"))
    iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok"
    assert gatelog.read(rid).endswith("[claude-test] 판정 : 초록\nstderr 끝 줄\n")
    assert "진행 기록을 멈춘다" in capsys.readouterr().err
