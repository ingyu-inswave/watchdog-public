"""자동 발사 가드 교체(이슈 #841 spec 9.2 자동 발사·머지 수리 줄, 9.3 이어가기)."""
import os
import sqlite3

import pytest

import dispatch
import issues
import merge_worker
import sessguard
import tracker
from helpers import write_session

SID_A = "aaaaaaaa-1111-4222-8333-944455556666"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def alive(monkeypatch):
    table = {}
    monkeypatch.setattr(sessguard, "proc_start", table.get)
    return table


def _issue_with_session(conn, alive, status="idle", owned=True):
    iid = tracker.create(conn, "판", size="M")
    if owned:
        tracker.add_session(conn, iid, "lbl", SID_A, "aaaaaaaa")      # 관제소 발사분
    else:
        tracker.attach_session(conn, iid, "aaaaaaaa", {"sid": SID_A}, origin="attach")
    write_session(sessguard.root(), SID_A, pid=11, status=status)
    alive[11] = "100"
    return iid


def test_idle_owned_session_is_stopped_then_launched(conn, alive, monkeypatch,
                                                     _isolate_dispatch_run_claude):
    iid = _issue_with_session(conn, alive)
    stopped = []

    def stop(bg):
        stopped.append(bg)
        alive.pop(11, None)
        return True, "stopped"
    monkeypatch.setattr(dispatch, "stop_session", stop)
    line = issues._auto_launch(conn, iid, {})
    assert line.startswith("launched") and stopped == ["aaaaaaaa"]


def test_human_idle_session_blocks(conn, alive):
    iid = _issue_with_session(conn, alive, owned=False)
    line = issues._auto_launch(conn, iid, {})
    assert line.startswith("launch-blocked") and "aaaaaaaa(쉬는 중)" in line
    assert any(r["text"].startswith("[재발사 차단]") for r in tracker.logs(conn, iid))


def test_busy_session_blocks(conn, alive):
    iid = _issue_with_session(conn, alive, status="busy")
    assert issues._auto_launch(conn, iid, {}).startswith("launch-blocked")


def test_unreadable_registry_blocks(conn, monkeypatch, tmp_path):
    iid = tracker.create(conn, "판", size="M")
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))  # 폴더 아님 = 못 읽음(없음은 빈 목록, #20089)
    line = issues._auto_launch(conn, iid, {})
    assert line.startswith("launch-blocked") and "레지스트리" in line


def test_continue_skips_the_caller_and_leaves_a_lease(conn, alive, _isolate_dispatch_run_claude):
    iid = _issue_with_session(conn, alive, status="busy")   # 부른 세션 자신은 일하는 중이다
    line = issues._auto_launch(conn, iid, {}, caller="aaaaaaaa", lease_kind="continue")
    assert line.startswith("launched"), line
    assert [(x["kind"], x["old_bg"], x["new_bg"]) for x in tracker.leases_open(conn, iid)] \
        == [("continue", "aaaaaaaa", "deadbeef")]


def test_launched_line_keeps_the_launch_reason(conn, alive, monkeypatch,
                                               _isolate_dispatch_run_claude):
    """반환 줄의 사유는 호출자가 준 `why` 다 — 정지 후 발사든 그냥 발사든. 가드 결과를
    `why` 라는 지역 이름으로 받으면 인자를 덮어 「launched · … ()」·「(stopped)」가 된다."""
    plain = tracker.create(conn, "판", size="M")
    assert issues._auto_launch(conn, plain, {}, why="push 재개") \
        == "launched · deadbeef (push 재개)"
    iid = _issue_with_session(conn, alive)

    def stop(bg):
        alive.pop(11, None)
        return True, "stopped"
    monkeypatch.setattr(dispatch, "stop_session", stop)
    assert issues._auto_launch(conn, iid, {}, why="push 재개") \
        == "launched · deadbeef (push 재개)"


def test_continue_never_stops_another_session(conn, alive, monkeypatch,
                                              _isolate_dispatch_run_claude):
    """이어가기(caller 있음)는 아무도 정지하지 않는다 — 인계는 호출자만 살아 있을 때 허용한다
    (spec 9.3). 호출자 말고 쉬는 관제소 세션이 있어도 거절이고, 잠금도 안 남는다."""
    iid = _issue_with_session(conn, alive, status="idle")
    monkeypatch.setattr(dispatch, "stop_session",
                        lambda bg: pytest.fail("정지하면 안 된다"))
    line = issues._auto_launch(conn, iid, {}, caller="bbbbbbbb", lease_kind="continue")
    assert line.startswith("launch-blocked") and "aaaaaaaa(쉬는 중)" in line
    assert _isolate_dispatch_run_claude == [] and tracker.leases_open(conn, iid) == []


def test_lease_kind_without_a_caller_leaves_no_lease(conn, _isolate_dispatch_run_claude):
    """기다릴 옛 세대가 없으면(caller 가 비면) 잠금도 없다 — 빈 old_bg 잠금은 지킬 것이 없고
    다음 정리가 곧바로 닫을 뿐이다."""
    iid = tracker.create(conn, "판", size="M")
    line = issues._auto_launch(conn, iid, {}, lease_kind="continue")
    assert line.startswith("launched"), line
    assert tracker.leases_open(conn, iid) == []


def test_lease_record_failure_is_reported_but_the_launch_stands(
        conn, alive, monkeypatch, _isolate_dispatch_run_claude):
    """띄운 뒤 잠금 기록이 터지면 발사는 사실이다 — launched 로 돌려주되 사람이 옛 세대 정지를
    손으로 확인하라고 말한다(`launch-failed` 로 돌려주면 호출자가 재발사해 두 세션이 겹친다)."""
    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(sessguard, "open_lease", boom)
    iid = _issue_with_session(conn, alive, status="busy")
    line = issues._auto_launch(conn, iid, {}, caller="aaaaaaaa", lease_kind="continue")
    assert line.startswith("launched · deadbeef") and "인계 잠금 기록 실패" in line
    assert len(_isolate_dispatch_run_claude) == 1


def _repair_env(monkeypatch, tmp_path, notes):
    monkeypatch.setattr(merge_worker, "_spec", lambda row: {"path": str(tmp_path)})
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda path, branch: str(tmp_path))
    monkeypatch.setattr(merge_worker, "_notify", lambda row, title, body, **_kw: notes.append(body))
    monkeypatch.setattr(merge_worker, "repair_prompt", lambda row, verdict, detail: "고쳐라")


def test_repair_launch_records_a_repair_row(conn, alive, monkeypatch, tmp_path,
                                            _isolate_dispatch_run_claude):
    iid = tracker.create(conn, "판", size="M")
    _repair_env(monkeypatch, tmp_path, [])
    merge_worker.launch_repair({"id": 3, "issue_id": iid, "branch": "b"}, "conflict", "충돌")
    assert [(r["origin"], r["bg_id"]) for r in tracker.sessions_for(conn, iid)] \
        == [("repair", "deadbeef")]


def test_repair_launch_is_held_back_by_a_busy_session(conn, alive, monkeypatch, tmp_path,
                                                      _isolate_dispatch_run_claude):
    iid = _issue_with_session(conn, alive, status="busy")
    notes = []
    _repair_env(monkeypatch, tmp_path, notes)
    merge_worker.launch_repair({"id": 3, "issue_id": iid, "branch": "b"}, "conflict", "충돌")
    assert _isolate_dispatch_run_claude == []
    assert "수리 세션 미발사" in notes[0]
    assert any(r["text"].startswith("[머지 수리 보류]") for r in tracker.logs(conn, iid))


def test_repair_launch_stops_an_idle_owned_session_first(conn, alive, monkeypatch, tmp_path,
                                                         _isolate_dispatch_run_claude):
    """머지 수리는 자동 발사와 같다(spec 9.2) — 쉬는 관제소 세션은 정지를 확인한 뒤 띄운다."""
    iid = _issue_with_session(conn, alive, status="idle")
    stopped = []

    def stop(bg):
        stopped.append(bg)
        alive.pop(11, None)
        return True, "stopped"
    monkeypatch.setattr(dispatch, "stop_session", stop)
    _repair_env(monkeypatch, tmp_path, [])
    merge_worker.launch_repair({"id": 3, "issue_id": iid, "branch": "b"}, "conflict", "충돌")
    assert stopped == ["aaaaaaaa"] and len(_isolate_dispatch_run_claude) == 1
    assert {(r["origin"], r["bg_id"]) for r in tracker.sessions_for(conn, iid)} \
        == {("launch", "aaaaaaaa"), ("repair", "deadbeef")}


def test_repair_launch_is_held_back_when_the_registry_is_unreadable(
        conn, monkeypatch, tmp_path, _isolate_dispatch_run_claude):
    """레지스트리를 못 읽으면 수리 세션도 안 띄운다(fail-closed, spec 13)."""
    iid = tracker.create(conn, "판", size="M")
    notes = []
    _repair_env(monkeypatch, tmp_path, notes)
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))  # 폴더 아님 = 못 읽음(없음은 빈 목록, #20089)
    merge_worker.launch_repair({"id": 3, "issue_id": iid, "branch": "b"}, "conflict", "충돌")
    assert _isolate_dispatch_run_claude == []
    assert "수리 세션 미발사" in notes[0] and "레지스트리" in notes[0]
    assert any(r["text"].startswith("[머지 수리 보류]") for r in tracker.logs(conn, iid))


def test_repair_launch_does_not_start_when_the_guard_cannot_be_asked(
        conn, monkeypatch, tmp_path, _isolate_dispatch_run_claude):
    """가드를 못 물으면(연결 실패 등) 띄우지 않고 한 번 알린다 — 예외는 process 로 새지 않는다."""
    iid = tracker.create(conn, "판", size="M")
    notes = []
    _repair_env(monkeypatch, tmp_path, notes)

    def boom():
        raise sqlite3.OperationalError("db 잠김")
    monkeypatch.setattr(merge_worker.tracker, "connect", boom)
    merge_worker.launch_repair({"id": 3, "issue_id": iid, "branch": "b"}, "conflict", "충돌")
    assert _isolate_dispatch_run_claude == []
    assert len(notes) == 1 and "가드 확인 실패(OperationalError)" in notes[0]


def test_repair_row_failure_after_launch_is_reported_not_raised(
        conn, monkeypatch, tmp_path, _isolate_dispatch_run_claude):
    """띄운 뒤 `repair` 행 기록이 터져도 예외는 새지 않고 사람에게 알린다(뒷정리 실패 갈래)."""
    iid = tracker.create(conn, "판", size="M")
    notes = []
    _repair_env(monkeypatch, tmp_path, notes)

    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "add_session", boom)
    merge_worker.launch_repair({"id": 3, "issue_id": iid, "branch": "b"}, "conflict", "충돌")
    assert len(_isolate_dispatch_run_claude) == 1
    assert len(notes) == 1 and "뒷정리 기록에 실패" in notes[0]


def test_repair_launch_without_a_readable_bg_records_no_row(conn, monkeypatch, tmp_path):
    """bg id 를 못 읽으면(옛 wrapper 등) 묶을 키가 없어 행을 안 남긴다 — 이슈 로그는 남는다."""
    iid = tracker.create(conn, "판", size="M")
    _repair_env(monkeypatch, tmp_path, [])
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **kw: ("lbl", 0, "이상한 출력"))
    merge_worker.launch_repair({"id": 3, "issue_id": iid, "branch": "b"}, "conflict", "충돌")
    assert tracker.sessions_for(conn, iid) == []
    assert any("id 못 읽음" in r["text"] for r in tracker.logs(conn, iid))


def test_repair_launch_closes_the_connections_it_opens(conn, monkeypatch, tmp_path,
                                                      _isolate_dispatch_run_claude):
    """가드가 연 연결과 뒷정리가 연 연결을 모두 닫는다 — 머지 워커는 오래 사는 프로세스라
    수리 때마다 연결이 하나씩 새면 쌓인다."""
    iid = tracker.create(conn, "판", size="M")
    _repair_env(monkeypatch, tmp_path, [])
    sessguard.has_far()                          # 다른 PC 의 세션이 있나는 프로세스마다 한 번 묻고 기억한다(이슈 #20676)
    opened, real = [], tracker.connect

    def spy():
        c = real()
        opened.append(c)
        return c
    monkeypatch.setattr(merge_worker.tracker, "connect", spy)
    merge_worker.launch_repair({"id": 3, "issue_id": iid, "branch": "b"}, "conflict", "충돌")
    assert len(opened) == 3                      # 발사 앞 가드 하나 + 띄우기 잠금 안의 재확인 하나(이슈 #20910) + 발사 뒤 기록 하나
    for c in opened:
        with pytest.raises(sqlite3.ProgrammingError):
            c.execute("SELECT 1")                # 닫힌 연결은 못 쓴다
