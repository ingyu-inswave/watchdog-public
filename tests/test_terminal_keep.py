"""사람 터미널에 켜져 있는 세션은 관제소가 끄지 않는다(이슈 #20544 판 2) — 끄는 길마다 같은 막이를 시험한다.

지키는 것: 등록부에 `kind=interactive` 로 산 세션은 `claude stop` 도 신호도 받지 않고, 거절은 화면에 한 문장으로 남는다 ·
백그라운드 세션은 전처럼 꺼진다 · 등록부를 못 읽으면 끄지 않는다(터미널인지 모른다)."""
import json
import re

import pytest

import dispatch
import forcerelay
import issues
import sessguard
import sessionacts
import sessionchat_data as sd
import sessionctl
import tracker
from helpers import _REAL_STOP_SESSION
from test_sessionacts import BUSY, FLAGS, OPEN, PICKS, _act, _Env, _jobs, _model

TERM = dict(sd.reg(status="idle"), kind="interactive")
BGROW = dict(sd.reg(status="idle"), kind="bg")


@pytest.fixture
def real_stop(monkeypatch):
    """conftest 가 막은 `dispatch.stop_session` 의 몸통을 되살리고, `claude stop` 을 부르는 자리(`subprocess.run`)를 센다."""
    monkeypatch.setattr(dispatch, "stop_session", _REAL_STOP_SESSION)
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        return type("R", (), {"stdout": f"stopped {argv[-1]}", "stderr": "", "returncode": 0})()
    monkeypatch.setattr(dispatch.subprocess, "run", run)
    return calls


def _registry(monkeypatch, rows):
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: list(rows))


# ── 판정 ───────────────────────────────────────────────────────────────────────

def test_in_terminal_and_terminal_bg_read_the_registry_kind(monkeypatch):
    assert sessguard.in_terminal(TERM) and not sessguard.in_terminal(BGROW) and not sessguard.in_terminal(None)
    assert not sessguard.in_terminal({}) and not sessguard.in_terminal({"kind": ""})
    _registry(monkeypatch, [TERM])
    assert sessguard.terminal_bg(sd.BG) and sessguard.terminal_bg(sd.SID[:8])      # bg id 로도 sid 앞 8자로도 찾는다
    assert not sessguard.terminal_bg("ffffffff")
    _registry(monkeypatch, [BGROW])
    assert not sessguard.terminal_bg(sd.BG)


def test_terminal_bg_lets_a_registry_failure_through(monkeypatch):
    def broken(*a, **k):
        raise sessguard.RegistryError("읽을 수 없다")
    monkeypatch.setattr(sessguard, "registry_rows", broken)
    with pytest.raises(sessguard.RegistryError):
        sessguard.terminal_bg(sd.BG)


# ── 마지막 막이 `dispatch._stop_now` — 정리·넘기기·정지 후 발사·배치가 모두 지난다 ───────────

def test_stop_now_refuses_a_terminal_session_without_calling_claude(monkeypatch, real_stop):
    _registry(monkeypatch, [TERM])
    assert dispatch.stop_session(sd.BG) == (False, dispatch.TERMINAL_KEEP)
    assert real_stop == []                          # `claude stop` 이 불리지 않았다


def test_stop_now_still_stops_a_background_session(monkeypatch, real_stop):
    """사람 터미널 막이가 보통 백그라운드 세션까지 막으면 안 된다 — 전처럼 `claude stop <id>` 가 간다."""
    _registry(monkeypatch, [BGROW])
    ok, out = dispatch.stop_session(sd.BG)
    assert ok and real_stop and real_stop[0][-2:] == ["stop", sd.BG] and out.startswith("stopped")


def test_stop_now_does_not_stop_when_the_registry_cannot_be_read(monkeypatch, real_stop):
    def broken(*a, **k):
        raise sessguard.RegistryError("등록부 폴더가 없다")
    monkeypatch.setattr(sessguard, "registry_rows", broken)
    ok, out = dispatch.stop_session(sd.BG)
    assert not ok and "등록부를 못 읽어 끄지 않았다" in out and real_stop == []


def test_stop_confirm_does_not_stop_a_terminal_session_it_once_owned(monkeypatch, real_stop):
    """관제소가 띄웠던 세션을 사람이 터미널에서 다시 열었다 — 「정지 후 발사」·인계가 부르는 `stop_confirm` 이 그 세션에 `claude stop` 을 보내지 않고 이유를 낸다."""
    _registry(monkeypatch, [TERM])
    ok, why = sessguard.stop_confirm(sd.BG, registry=lambda: [TERM], wait_s=0, sleep=lambda s: None)
    assert not ok and dispatch.TERMINAL_KEEP in why and real_stop == []


# ── 이슈 대화 면의 끄기 ───────────────────────────────────────────────────────────

def test_kill_refuses_a_terminal_session_with_a_sentence(conn):
    iid = sd.issue_with_session(conn)
    called = []
    code, obj = sessionctl.kill(conn, iid, sd.SID, sd.BG, reg_row=TERM, rows=[], held=[], stop_session=called.append)
    assert (code, obj) == (409, {"error": dispatch.TERMINAL_KEEP, "terminal": True}) and called == []
    assert tracker.session_ctls(conn, sd.SID) == []         # 끄는 중 행도 안 남는다


def test_kill_still_kills_a_background_session(conn):
    iid = sd.issue_with_session(conn)
    called = []
    code, obj = sessionctl.kill(conn, iid, sd.SID, sd.BG, reg_row=BGROW, rows=[], held=[],
                                stop_session=lambda bg: (called.append(bg), (True, "stopped"))[1])
    assert code == 200 and obj["ok"] and called == [sd.BG]


def test_stop_without_a_gate_in_a_terminal_is_refused_not_offered_a_kill(conn, monkeypatch):
    """멈춤 문이 없을 때의 다음 길은 끄기 확인이다 — 터미널 세션은 그 길 대신 한 문장을 받는다. 문이 있으면 표식으로 턴만 세운다."""
    iid = sd.issue_with_session(conn)
    monkeypatch.setattr(sessionctl, "has_gate", lambda sid, here=False, pc="": False)
    reg = dict(TERM, status="busy")
    assert sessionctl.stop(conn, iid, sd.SID, reg_row=reg, rows=[], path="") == (409, {"error": sessionctl.TERMINAL_NOSTOP})
    assert sessionctl.stop(conn, iid, sd.SID, reg_row=dict(BGROW, status="busy"), rows=[], path="")[1] == {"ok": False, "nogate": True}
    assert tracker.session_ctls(conn, sd.SID) == []


def test_stop_with_a_gate_in_a_terminal_only_stops_the_turn(conn, monkeypatch, tmp_path):
    iid = sd.issue_with_session(conn)
    monkeypatch.setattr(sessionctl, "has_gate", lambda sid, here=False, pc="": True)
    monkeypatch.setenv("WATCHDOG_SESSION_CTL", str(tmp_path))
    code, obj = sessionctl.stop(conn, iid, sd.SID, reg_row=dict(TERM, status="busy"), rows=[], path="")
    assert code == 200 and obj["ok"] and sessionctl.marker(sd.SID) is not None


def test_panel_kill_kill_answer_and_model_leave_a_terminal_session_alone(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, OPEN)
    p = _jobs()
    env = _Env(tmp_path)
    reg = [dict(TERM, status="busy")]
    code, obj = _act(env, conn, iid, "kill", {}, registry=reg)
    assert (code, obj["error"]) == (409, dispatch.TERMINAL_KEEP)
    code, obj = _act(env, conn, iid, "kill-answer", {"picks": PICKS}, registry=reg)
    assert (code, obj["error"]) == (409, dispatch.TERMINAL_KEEP)
    for how in ("swap", "cut"):
        code, obj = _act(env, conn, iid, "model", {"how": how, "model": "sonnet", "effort": "high", "was": ""}, registry=reg)
        assert code == 409 and obj["terminal"] is True and obj["error"] == sessionacts.TERMINAL
    assert env.stops == [] and env.gone == [] and env.posts == [] and env.resumes == []
    with open(p, encoding="utf-8") as f:
        assert json.load(f)["respawnFlags"] == FLAGS             # 저장 옵션도 안 바뀐다


def test_model_refuses_even_with_saved_options(conn, tmp_path, monkeypatch):
    """저장 옵션이 있는 세션이라도 지금 터미널에 켜져 있으면 모델을 바꾸려고 끌 수 없다(옵션이 없을 때의 거절과 같은 답)."""
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, BUSY)
    _jobs()
    env = _Env(tmp_path)
    code, obj = _act(env, conn, iid, "model", {"how": "cut", "model": "sonnet", "effort": "low", "was": ""},
                     registry=[dict(TERM, status="busy")])
    assert (code, obj) == (409, {"error": sessionacts.TERMINAL, "terminal": True}) and env.stops == []
    # 같은 요청이 백그라운드 세션에는 전처럼 끈다
    code, obj = _model(env, conn, iid, "cut", status="busy")
    assert env.stops == [sd.BG]


# ── 이슈 화면의 끄기 폼 `POST /issues/<id>/session/kill` ───────────────────────────────

def test_issue_session_kill_form_refuses_a_terminal_session(conn, monkeypatch):
    iid = sd.issue_with_session(conn)
    _registry(monkeypatch, [TERM])
    stopped = []
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: stopped.append(bg) or (True, "stopped"))
    code, html, _loc = issues.handle_session_kill(iid, {"bg_id": [sd.BG]})
    text = re.sub(r"<[^>]+>", " ", html)
    assert code == 409 and dispatch.TERMINAL_KEEP in text and "터미널" in text and stopped == []
    _registry(monkeypatch, [BGROW])
    issues.handle_session_kill(iid, {"bg_id": [sd.BG]})
    assert stopped == [sd.BG]


# ── 새 세션으로 넘어가기 ──────────────────────────────────────────────────────────

def _live(row):
    return [{"bg": row["bg"], "sid": row["sid"], "status": row["status"], "busy": False, "cwd": "", "sock": "",
             "kind": row.get("kind") or ""}]


def test_relay_now_refuses_a_session_the_console_once_started_but_a_human_reopened(conn, monkeypatch):
    iid = sd.issue_with_session(conn)
    issue = tracker.get(conn, iid)
    owned = {sd.BG}                                         # 관제소가 띄운 적이 있다
    kw = dict(owned=owned, waking=lambda sid: False, registry=lambda: [TERM])
    got = forcerelay.refusal(conn, iid, issue, _live(TERM), **kw)
    assert got is not None and got[0] == 409 and got[1]["code"] == "human"
    assert forcerelay.refusal(conn, iid, issue, _live(BGROW), **dict(kw, registry=lambda: [BGROW])) is None


def test_force_relay_does_not_terminate_a_process_a_human_opened_after_the_confirm(monkeypatch):
    """확인 칸을 지난 뒤에 사람이 터미널에서 열었다 — `claude stop` 이 안 들어 프로세스를 끝낼 차례에도 신호를 안 보낸다."""
    killed = []
    deps = forcerelay.Deps(stop=lambda bg: (False, "안 멈춤"), registry=lambda: [dict(TERM, proc_start="9")], sleep=lambda s: None,
                           clock=iter(range(0, 1000, 100)).__next__, kill=lambda pid, sig: killed.append((pid, sig)),
                           read_start=lambda pid: "9")
    states = []
    why = forcerelay._stop_one(sd.BG, deps, states.append)
    assert killed == [] and "사람 터미널에 켜져 있어 프로세스를 끝내지 않았다" in why


def test_the_stop_work_issue_close_and_handoff_queue_ends_failed_not_stopped(monkeypatch, real_stop):
    """`bin/issue-close` 의 정리 예약과 이어달리기 정지는 `stop` 일(`_h_stop`)로 가서 같은 막이를 지난다 — 일은 실패로 끝나고 세션은 산다."""
    _registry(monkeypatch, [TERM])
    got, state, extra = dispatch._h_stop({"bg_id": sd.BG})
    assert got == (False, dispatch.TERMINAL_KEEP) and state == "failed" and extra["stopped"] is False and real_stop == []
    _registry(monkeypatch, [BGROW])
    got, state, _extra = dispatch._h_stop({"bg_id": sd.BG})
    assert state == "done" and real_stop
