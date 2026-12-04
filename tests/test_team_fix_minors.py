"""팀 콘솔 P4 머지 전 고침의 작은 것들(이슈 #1159) — 최종 리뷰 Minor 둘과 Task 14 리뷰 Minor.

- 살려 둠(`keep-session`)을 세션 토큰으로 부르면 제 세션(`principal.id8`)만.
- 콘솔 재기동으로 내장 실행기의 늦춘 `stop` 이 `leased` 에 남으면 다음 고리가 다시 집는다.
- 실행기 장부·마지막 맥박·데몬 잠금 자리는 뿌리 conftest 가 시험마다 임시 경로로 돌린다.
- 팀 모드 사람 발사의 「갈 실행기 없음」 거절 꼬리 안내, 고정 실행기 위 유지관리 종류의 사람 검사(누가 고정했나).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import dispatch
import executor
import issues
import people
import repos
import sessowner
import sesstoken
import tracker
import work


@pytest.fixture(autouse=True)
def _clear_auth():
    yield
    auth.clear()


@pytest.fixture
def team(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    tracker.connect().close()


@pytest.fixture
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _executor(conn, login, name, *, default=True):
    uid = people.add(conn, login, role="member")
    eid, _tok = people.executor_new(conn, uid, name)
    if default:
        conn.execute("UPDATE user SET default_executor=? WHERE id=?", (eid, uid))
        conn.commit()
    return uid, eid


# ── 살려 둠은 제 세션만(최종 리뷰 Minor 1) ────────────────────────────────────

def test_keep_session_with_session_token_binds_to_its_own_id8(team, conn):
    uid, eid = _executor(conn, "alice", "a")
    iid = tracker.create(conn, "형제", size="M")
    for b in ("aaaaaaaa", "bbbbbbbb"):
        tracker.add_session(conn, iid, "t", "", b, executor_id=eid)
        sessowner.claim(conn, b, eid)   # 기록 몫이 하는 귀속(R2-C1)
    stop_b = dispatch.schedule_stop(conn, "bbbbbbbb", issue_id=iid, executor_id=eid)
    auth.bind(auth.Principal(uid, "member", "session", executor_id=eid, issue_id=iid, id8="aaaaaaaa"))
    code, obj = issues.handle_keep_session_api(iid, "bbbbbbbb")
    assert code == 403 and "제 세션" in obj["error"]
    assert [s["keep"] for s in tracker.sessions_for(conn, iid) if s["bg_id"] == "bbbbbbbb"] == [0]
    assert conn.execute("SELECT state FROM work WHERE id=?", (stop_b,)).fetchone()[0] == "queued"
    code, obj = issues.handle_keep_session_api(iid, "aaaaaaaa")
    assert code == 200 and obj["kept"] == "aaaaaaaa"
    auth.bind(auth.Principal(uid, "member", "cookie"))                      # 사람은 지금처럼 이슈 소속만
    code, obj = issues.handle_keep_session_api(iid, "bbbbbbbb")
    assert code == 200 and obj["cancelled"] == [stop_b]


# ── 콘솔 재기동 뒤 늦춘 멈춤(최종 리뷰 Minor 2) ───────────────────────────────

def test_local_delayed_stop_left_leased_by_restart_is_picked_up_again(conn, monkeypatch):
    calls = []
    monkeypatch.setattr(dispatch, "_stop_now", lambda bg: (calls.append(bg), (True, "stopped"))[1])
    wid = dispatch.schedule_stop(conn, "aaaaaaaa")
    t1 = work._now(121)
    # 고리가 집은 뒤 처리기를 부르기 전에 콘솔이 죽었다 — 행은 `leased` 로 남는다
    assert [r["id"] for r in work.lease(conn, "local", free=0, now=t1, delayed_only=True)] == [wid]
    assert work.run_queued(conn, now=work._now(150)) == [] and calls == []      # 임대 안 — 아직 건드리지 않는다
    assert work.run_queued(conn, now=work._now(200)) == [wid]                   # 임대가 지났다 — 다시 집는다
    assert calls == ["aaaaaaaa"]
    assert conn.execute("SELECT state FROM work WHERE id=?", (wid,)).fetchone()[0] == "done"


def test_requeue_leaves_run_ledger_rows_and_other_kinds(conn):
    """`run` 의 장부 행(`not_before` 없음)과 `stop` 밖 종류는 임대가 지나도 되돌리지 않는다(at-most-once 그대로)."""
    a = work.enqueue(conn, "stop", {"bg_id": "bbbbbbbb"}, executor_id="local")
    b = work.enqueue(conn, "chat", {"sock": "/s", "text": "x", "timeout": 1}, executor_id="local",
                     not_before=work._now(-10))
    conn.execute("UPDATE work SET state='leased', lease_until=? WHERE id IN (?, ?)", (work._now(-5), a, b))
    conn.commit()
    work.run_queued(conn)
    states = dict(conn.execute("SELECT id, state FROM work WHERE id IN (?, ?)", (a, b)).fetchall())
    assert states == {a: "leased", b: "leased"}


# ── 실행기 장부 자리 격리(Task 14 M6) ────────────────────────────────────────

def test_executor_journal_paths_are_isolated_without_any_fixture(tmp_path):
    real = os.path.expanduser("~/.watchdog/executor")
    for path in (executor.JOURNAL, executor.LAST_BEAT, executor.lock_path(executor.JOURNAL)):
        assert not path.startswith(real + os.sep)
        assert path.startswith(str(tmp_path) + os.sep)


# ── 「갈 실행기 없음」 꼬리 안내(Task 14 M5) ──────────────────────────────────

def test_team_no_executor_refusal_hint_mentions_default_executor(team, conn):
    """기본 실행기가 없는 사람의 발사 — 거절 글이 빠진 것(내 실행기 없음)을 말하고 고칠 자리 `/setup` 을 가리킨다
    (이슈 #1267 T2). 개인 모드 글자는 그대로다."""
    uid = people.add(conn, "alice", role="member")
    iid = tracker.create(conn, "실행기 없음", size="M")
    auth.bind(auth.Principal(uid, "member", "cookie"))
    code, html, loc = issues.handle_session_launch(iid, {"pf_force": ["1"]})
    assert code == 409 and not loc and "발사를 거절했다" in html
    assert "내 실행기가 없다" in html and "/setup" in html
    assert conn.execute("SELECT COUNT(*) FROM work WHERE kind='launch'").fetchone()[0] == 0
    assert issues._NO_PLACE_HINT == "세션은 뜨지 않았다 — 저장소를 등록한 뒤 다시 발사해라"


# ── 고정 실행기 위 유지관리 종류(Task 14 M1) ─────────────────────────────────

def test_launch_place_has_no_executor_parameter():
    import inspect
    assert "executor" not in inspect.signature(dispatch.launch_place).parameters


def test_pinned_maintenance_kind_skips_person_check_only_on_route_pick(team, conn):
    """유지관리 종류를 `route` ② 가 고를 실행기(공용)에 고정하면 사람 검사를 건너뛰고(지금 그대로), 사람이 고른 남의
    실행기에 `session` 을 고정하면 사람 검사를 한다 — 누가 고정했는지를 본다."""
    ua, ea = _executor(conn, "alice", "a")
    _ub, eb = _executor(conn, "bob", "b")
    shared_uid = people.add(conn, "bot", role="member")
    es, _t = people.executor_new(conn, shared_uid, "shared")
    conn.execute("UPDATE executor SET unattended=1 WHERE id=?", (es,))
    conn.commit()
    me = auth.Principal(ua, "member", "cookie")
    assert dispatch._pick_executor(conn, "session", None, me, es) == es        # ② 의 실행기
    with pytest.raises(PermissionError):
        dispatch._pick_executor(conn, "session", None, me, eb)                 # 남의 실행기 고정
    assert dispatch._pick_executor(conn, "session", None, me, ea) == ea        # 제 실행기는 된다
    assert dispatch._pick_executor(conn, "oneshot", None, me, eb) == eb        # 발사 셋 밖은 원래 사람을 안 본다
