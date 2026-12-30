"""일반 대화(이슈 #20544)의 멈춤 규칙과 세션이 읽는 응답 — 설계서 4.3·4.2 끝.

- 정리자: 대화 세션은 턴이 끝나 `blocked` 여도(권한 요청이 없으면) 같은 15분 유예 뒤에 멈춘다. 이슈 세션의 `blocked` 는 그대로다.
- `/api/session/<id8>/issues` 는 행마다 `kind` 를 싣고, `bin/issue-attach` 는 대화 행 끝에 표식을 단다(훅이 읽는다).
훅 셋과 머지 큐 꼬리는 각자의 시험(`test_ask_card`, `plugin_hooks/test_session_issue_context`, `test_merge_queue`)에서 잰다."""
import importlib.machinery
import importlib.util
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import datetime as dt
import dispatch
import issues
import permask
import tracker

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T0 = "2026-12-18T13:00:00"
T_EARLY = "2026-12-18T13:10:00"
T_LATE = "2026-12-18T13:20:00"
CHAT, ISSUE, OTHER = "aaaaaaaa", "bbbbbbbb", "cccccccc"


def _agent(bg, state="blocked", pid="123", status="idle"):
    return {"id": bg, "sid": f"{bg}-x", "name": bg, "kind": "background", "cwd": "~", "state": state, "status": status, "pid": pid}


def _ask(conn, sid, *, question, ago=0, ttl_extra=0):
    """진짜 `perm_ask` 행 — 권한 요청(`question=False`)이나 질문 카드. `ago` 초 전에 열렸다(마감은 그 뒤 TTL)."""
    at = dt.datetime.now() - dt.timedelta(seconds=ago)
    fields = {"session_id": sid, "session_name": "x", "cwd": "/tmp", "watch": True,
              "tool_name": permask.ASK_TOOL if question else "Bash", "tool_input": {"command": "ls"}}
    if question:
        fields["can_answer"] = True
    rid = permask.open_request(conn, fields, now=at)[0]
    conn.execute("UPDATE perm_ask SET state='pending' WHERE id=? AND state='expired'", (rid,))   # 알림 대역이 없어 닫힌 행을 되살린다
    conn.commit()
    return rid


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def world(conn, tmp_path, monkeypatch):
    """대화 세션 하나(CHAT), 이슈 세션 하나(ISSUE), 번호 없는 세션 하나(OTHER) — 셋 다 관제소가 띄웠다."""
    monkeypatch.setattr(batch, "SWEEP_STATE_PATH", str(tmp_path / "sweep.json"))
    monkeypatch.setattr(batch, "SWEEP_KEEP_DIR", str(tmp_path / "keep"))
    monkeypatch.setattr(dispatch, "tmux_sessions", lambda: [])
    stops = []
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: (stops.append(bg), (True, "stopped"))[1])
    monkeypatch.setattr(tracker, "owned_bg_ids", lambda c, days=7: {CHAT, ISSUE, OTHER})
    chat = tracker.create(conn, "배포 얘기", kind="chat")
    tracker.add_session(conn, chat, "t", CHAT + "-x", CHAT)
    iss = tracker.create(conn, "보통 이슈", size="S")
    tracker.add_session(conn, iss, "t", ISSUE + "-x", ISSUE)
    w = type("W", (), {})()
    w.stops, w.chat, w.issue = stops, chat, iss
    w.agents = lambda rows: monkeypatch.setattr(dispatch, "agents", lambda: rows)
    w.perm = lambda sids: monkeypatch.setattr(permask, "pending_sids", lambda c, now=None: set(sids))
    return w


# ── 정리자 ──────────────────────────────────────────────────────────────

def test_blocked_chat_stops_after_the_same_grace(world):
    world.agents([_agent(CHAT)])
    batch.sweep_finished(T0)
    assert batch.sweep_finished(T_EARLY)[0] == 0 and world.stops == []
    assert batch.sweep_finished(T_LATE)[0] == 1 and world.stops == [CHAT]


def test_open_permission_ask_keeps_a_blocked_chat(world):
    world.perm([CHAT + "-x"])
    world.agents([_agent(CHAT)])
    batch.sweep_finished(T0)
    batch.sweep_finished(T_LATE)
    assert world.stops == []


@pytest.mark.parametrize("question", [False, True], ids=["permission", "question-card"])
def test_open_ask_row_keeps_a_blocked_chat_real_rows(world, conn, question):
    """진짜 행으로 — 권한 요청과 질문 카드(`can_answer=1`) 모두 열려 있는 동안 세션을 멈추지 않는다."""
    rid = _ask(conn, CHAT + "-x", question=question)
    assert conn.execute("SELECT state FROM perm_ask WHERE id=?", (rid,)).fetchone()[0] == "pending"
    world.agents([_agent(CHAT)])
    batch.sweep_finished(T0)
    batch.sweep_finished(T_LATE)
    assert world.stops == []


@pytest.mark.parametrize("question", [False, True], ids=["permission", "question-card"])
def test_expired_ask_row_no_longer_keeps_a_blocked_chat(world, conn, question):
    _ask(conn, CHAT + "-x", question=question, ago=permask.MAX_TTL_SEC + 60)           # 마감이 지났다
    assert permask.pending_sids(conn) == set()
    world.agents([_agent(CHAT)])
    batch.sweep_finished(T0)
    batch.sweep_finished(T_LATE)
    assert world.stops == [CHAT]


def test_pending_sids_reads_both_kinds_without_a_heartbeat(conn):
    _ask(conn, "s-perm", question=False)
    _ask(conn, "s-card", question=True)
    _ask(conn, "", question=True)
    conn.execute("UPDATE perm_ask SET seen_at=? WHERE session_id='s-perm'", ("2000-01-01T00:00:00",))   # 맥박은 끊겼다
    conn.commit()
    assert permask.pending_sids(conn) == {"s-perm", "s-card"}
    assert "s-card" not in permask.open_by_sid(conn)                    # 옛 함수는 질문 카드를 못 본다 — 정리자가 쓰면 안 되는 까닭


def test_chat_that_woke_before_the_stop_is_skipped(world, monkeypatch):
    """고른 뒤 멈추기 직전에 다시 읽는다 — 그 사이 글이 와서 일하는 중이면(또는 카드가 서면) 멈추지 않는다."""
    reads = iter([[_agent(CHAT)], [_agent(CHAT)]])      # 첫 tick, 둘째 tick 의 목록 — 멈추기 직전 읽기는 일하는 중이다
    last = [_agent(CHAT, state="working")]
    monkeypatch.setattr(dispatch, "agents", lambda: next(reads, last))
    batch.sweep_finished(T0)
    assert batch.sweep_finished(T_LATE)[0] == 0 and world.stops == []


def test_blocked_chat_busy_in_the_registry_is_not_stopped(world):
    """잡 상태는 글을 받고도 몇 초 늦게 바뀐다 — 등록부가 `busy` 라고 말하면 `blocked` 여도 안 끈다."""
    world.agents([_agent(CHAT, status="busy")])
    batch.sweep_finished(T0)
    batch.sweep_finished(T_LATE)
    assert world.stops == []


def test_chat_that_became_busy_before_the_stop_is_skipped(world, monkeypatch):
    """고른 뒤 멈추기 직전에 등록부가 `busy` 라고 말하면 잡 상태가 그대로여도 안 끈다."""
    reads = iter([[_agent(CHAT)], [_agent(CHAT)], [_agent(CHAT, status="busy")]])
    monkeypatch.setattr(dispatch, "agents", lambda: next(reads))
    batch.sweep_finished(T0)
    assert batch.sweep_finished(T_LATE)[0] == 0 and world.stops == []


def test_chat_that_got_a_card_before_the_stop_is_skipped(world, conn, monkeypatch):
    world.agents([_agent(CHAT)])
    batch.sweep_finished(T0)
    real = batch.sweep_targets

    def card_lands_after_the_pick(*a, **kw):
        out = real(*a, **kw)
        _ask(conn, CHAT + "-x", question=True)
        return out
    monkeypatch.setattr(batch, "sweep_targets", card_lands_after_the_pick)
    assert batch.sweep_finished(T_LATE)[0] == 0 and world.stops == []


def test_a_permission_ask_in_between_restarts_the_grace(world):
    world.agents([_agent(CHAT)])
    batch.sweep_finished(T0)
    world.perm([CHAT + "-x"])
    batch.sweep_finished(T_EARLY)
    world.perm([])
    batch.sweep_finished(T_LATE)           # 박제가 비었다가 다시 선 때부터 센다
    assert world.stops == []


def test_blocked_issue_session_is_never_swept_as_before(world):
    world.agents([_agent(ISSUE), _agent(OTHER)])
    batch.sweep_finished(T0)
    batch.sweep_finished(T_LATE)
    assert world.stops == []


def test_done_sessions_stop_as_before_and_working_chat_never(world):
    world.agents([_agent(ISSUE, state="done"), _agent(CHAT, state="working")])
    batch.sweep_finished(T0)
    batch.sweep_finished(T_LATE)
    assert world.stops == [ISSUE]


def test_chat_with_a_normal_issue_attached_by_commit_still_counts_as_chat(world, conn):
    tracker.attach_session(conn, world.issue, CHAT, {"sid": "", "name": "x", "started": "2026-12-18T12:00:00"}, origin="commit")
    world.agents([_agent(CHAT)])
    batch.sweep_finished(T0)
    batch.sweep_finished(T_LATE)
    assert world.stops == [CHAT]


def test_unreadable_permission_asks_stop_no_blocked_chat(world, monkeypatch):
    def boom(c, now=None):
        raise RuntimeError("읽지 못함")
    monkeypatch.setattr(permask, "pending_sids", boom)
    world.agents([_agent(CHAT), _agent(ISSUE, state="done")])
    batch.sweep_finished(T0)
    batch.sweep_finished(T_LATE)
    assert world.stops == [ISSUE]           # 모르면 대화를 끄지 않는다 — 이슈 몫은 그대로 돈다


def test_sweep_targets_is_pure_about_chat_and_perm():
    rows = [_agent(CHAT), _agent(OTHER)]
    out, seen = batch.sweep_targets({CHAT: T0}, rows, chat={CHAT}, now=T_LATE)
    assert out == [CHAT] and set(seen) == {CHAT}
    out, seen = batch.sweep_targets({CHAT: T0}, rows, chat={CHAT}, perm_sids={CHAT + "-x"}, now=T_LATE)
    assert out == [] and seen == {}
    assert batch.sweep_targets({CHAT: T0}, rows, now=T_LATE) == ([], {})


# ── 세션이 읽는 응답 ────────────────────────────────────────────────────

def test_session_issues_api_carries_the_kind(world):
    body = json.loads(issues.handle_session_issues_api(CHAT)[1])
    assert [(r["id"], r["kind"]) for r in body["issues"]] == [(world.chat, "chat")]
    body = json.loads(issues.handle_session_issues_api(ISSUE)[1])
    assert [r["kind"] for r in body["issues"]] == ["normal"]


def _cli():
    p = os.path.join(WD, "bin", "issue-attach")
    spec = importlib.util.spec_from_loader("issue_attach_20544", importlib.machinery.SourceFileLoader("issue_attach_20544", p))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_issue_attach_marks_only_chat_lines(monkeypatch, capsys):
    cli = _cli()
    rows = [{"id": 7, "state": "open", "title": "배포 얘기", "origin": "launch", "kind": "chat"},
            {"id": 8, "state": "open", "title": "보통", "origin": "attach", "kind": "normal"},
            {"id": 9, "state": "open", "title": "옛 응답", "origin": "attach"}]
    monkeypatch.setattr(cli, "linked_issues", lambda bg, src: ({"primary": 7, "issues": rows}, ""))
    monkeypatch.setattr(cli, "cli_token", lambda: ("tok", "http://x"))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", CHAT + "-1111-4222-8333-944455556666")
    assert cli.main([]) == 0
    assert capsys.readouterr().out.splitlines() == ["★ #7 [open] 배포 얘기 (launch) [대화]",
                                                    "  #8 [open] 보통 (attach)",
                                                    "  #9 [open] 옛 응답 (attach)"]


# ── 사람 터미널에 켜져 있는 세션(이슈 #20544 판 2) ──────────────────────────────────────

TERM = "dddddddd"


def _interactive_row(bg):
    return {"sid": bg + "-x", "bg": bg, "pid": 1, "proc_start": "1", "status": "idle", "status_at": 1, "started_at": 1, "waiting_for": "",
            "sock": "", "cwd": "~", "kind": "interactive", "spare": False, "name": ""}


def test_the_cli_list_drops_a_terminal_row_so_the_sweep_never_sees_it():
    """`claude agents --json` 은 대화형 행에 `id` 를 안 준다 — 목록을 읽는 쪽(`parse_agents`)이 그 행을 버리니 정리자 몫으로 오르지 않는다."""
    import claude_run
    raw = json.dumps([{"sessionId": "dddddddd-x", "kind": "interactive", "state": "done", "status": "idle"},
                      {"id": ISSUE, "sessionId": ISSUE + "-x", "kind": "background", "state": "done"}])
    assert [a["id"] for a in claude_run.parse_agents(raw)] == [ISSUE]


def test_a_terminal_session_that_reached_the_sweep_is_not_stopped(world, conn, monkeypatch):
    """목록이 어긋나 id 가 붙은 대화형 행이 들어와도(대비) 끄는 자리(`dispatch.stop_session`)가 거절한다 — 끈 수 0, 실패 1건."""
    import sessguard
    from helpers import _REAL_STOP_SESSION
    ran = []
    monkeypatch.setattr(dispatch, "stop_session", _REAL_STOP_SESSION)
    monkeypatch.setattr(dispatch.subprocess, "run", lambda argv, **kw: ran.append(argv))
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [_interactive_row(TERM)])
    monkeypatch.setattr(tracker, "owned_bg_ids", lambda c, days=7: {CHAT, ISSUE, OTHER, TERM})
    world.agents([_agent(TERM, state="done")])
    batch.sweep_finished(T0)
    n, line = batch.sweep_finished(T_LATE)
    assert n == 0 and ran == [] and dispatch.TERMINAL_KEEP in line


def test_background_rows_next_to_a_terminal_one_are_still_stopped(world, conn, monkeypatch):
    import sessguard
    from helpers import _REAL_STOP_SESSION
    ran = []
    monkeypatch.setattr(dispatch, "stop_session", _REAL_STOP_SESSION)
    monkeypatch.setattr(dispatch.subprocess, "run", lambda argv, **kw: (ran.append(argv[-1]), type(
        "R", (), {"stdout": f"stopped {argv[-1]}", "stderr": "", "returncode": 0})())[1])
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [_interactive_row(TERM)])
    monkeypatch.setattr(tracker, "owned_bg_ids", lambda c, days=7: {CHAT, ISSUE, OTHER, TERM})
    world.agents([_agent(TERM, state="done"), _agent(ISSUE, state="done")])
    batch.sweep_finished(T0)
    assert batch.sweep_finished(T_LATE)[0] == 1 and ran == [ISSUE]
