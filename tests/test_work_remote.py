"""팀 콘솔 P4(이슈 #1159) Task 3 — `work` 의 원격 임대·보고·넣기·취소·실행기 고르기·주인 정하기.

팀 모드에서는 콘솔이 일을 쌓고(`enqueue`) 실행기가 끌어가(`lease`) 결과를 보고한다(`report`).
개인 모드 `run` 은 처리기 뒤 같은 자리에서 기록 몫(`record`)을 부른다.
"""
import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import auth  # noqa: E402
import work  # noqa: E402

A, B = "exec-a", "exec-b"
T0 = "2026-10-20T10:00:00"


@pytest.fixture(autouse=True)
def _clean_registry(monkeypatch):
    """처리기·기록 몫 등록부는 모듈 전역이다 — 테스트끼리 새지 않게 비운 사본으로 갈아 끼운다."""
    monkeypatch.setattr(work, "_HANDLERS", {})
    monkeypatch.setattr(work, "_RECORDS", {})


def _put(conn, kind, *, executor_id=A, created=T0, **kw):
    """`created` 를 고정해 넣는다 — 같은 초에 넣은 행의 순서를 시험이 정한다."""
    wid = work.enqueue(conn, kind, {"k": kind}, executor_id=executor_id, **kw)
    conn.execute("UPDATE work SET created=? WHERE id=?", (created, wid))
    conn.commit()
    return wid


def _state(conn, wid):
    return conn.execute("SELECT state FROM work WHERE id=?", (wid,)).fetchone()[0]


def _row(conn, wid):
    return dict(conn.execute("SELECT * FROM work WHERE id=?", (wid,)).fetchone())


# ── 넣기·임대 ────────────────────────────────────────────────────────────────

def test_enqueue_inserts_queued_and_wakes(conn, monkeypatch):
    woke = []
    real = work.WAKE.notify_all

    def spy():
        woke.append(1)
        real()

    monkeypatch.setattr(work.WAKE, "notify_all", spy)
    wid = work.enqueue(conn, "chat", {"text": "안녕"}, executor_id=A, issue_id=5,
                       requested_by="3", not_before="2026-10-20T10:02:00")
    r = _row(conn, wid)
    assert r["state"] == "queued" and r["executor_id"] == A and r["kind"] == "chat"
    assert json.loads(r["payload"]) == {"text": "안녕"}
    assert (r["issue_id"], r["requested_by"], r["priority"]) == (5, "3", work.PRIORITY["chat"])
    assert r["not_before"] == "2026-10-20T10:02:00" and r["lease_until"] is None
    assert woke == [1]


def test_enqueue_unknown_kind_refused(conn):
    with pytest.raises(work.Refused):
        work.enqueue(conn, "nope", {}, executor_id=A)


def test_lease_orders_by_priority_then_created(conn):
    ids = {}
    for prio, created in ((2, "2026-10-20T09:00:00"), (1, "2026-10-20T09:00:01"),
                          (0, "2026-10-20T09:00:02")):
        ids[prio] = _put(conn, "command", priority=prio, created=created)
    # 같은 우선순위끼리는 먼저 넣은 것이 먼저다.
    late = _put(conn, "command", priority=0, created="2026-10-20T09:00:03")
    got = work.lease(conn, A, free=0, now=T0)
    assert [g["id"] for g in got] == [ids[0], late, ids[1], ids[2]]
    assert got[0]["payload"] == {"k": "command"}          # 실행기에 건넬 사전으로 풀려 있다
    for g in got:
        r = _row(conn, g["id"])
        assert r["state"] == "leased" and r["lease_until"] == "2026-10-20T10:01:00"
        assert g["state"] == "leased" and g["lease_until"] == r["lease_until"]


def test_lease_respects_free_for_launch_kinds(conn):
    launches = [_put(conn, "launch", created=f"2026-10-20T09:00:0{i}") for i in range(3)]
    chat = _put(conn, "chat", created="2026-10-20T09:00:09")
    got = [g["id"] for g in work.lease(conn, A, free=1, now=T0)]
    assert sorted(got) == sorted([launches[0], chat])
    # 남은 발사 둘은 queued 그대로 — 다음 빈자리에 나간다.
    assert [_state(conn, w) for w in launches] == ["leased", "queued", "queued"]
    assert [g["id"] for g in work.lease(conn, A, free=5, now=T0)] == launches[1:]


def test_lease_free_counts_resume_and_session(conn):
    ids = [_put(conn, k, created=f"2026-10-20T09:00:0{i}")
           for i, k in enumerate(("resume", "session", "launch"))]
    assert [g["id"] for g in work.lease(conn, A, free=2, now=T0)] == ids[:2]


def test_lease_only_own_executor(conn):
    mine = _put(conn, "chat")
    _put(conn, "chat", executor_id=B)
    assert [g["id"] for g in work.lease(conn, A, free=1, now=T0)] == [mine]


def test_leased_never_reissued(conn):
    wid = _put(conn, "launch")
    assert [g["id"] for g in work.lease(conn, A, free=1, now=T0)] == [wid]
    assert work.lease(conn, A, free=1, now=T0) == []
    # 임대가 만료되도록 결과가 없으면 uncertain — 그래도 다시 내주지 않는다(at-most-once).
    changed = work.expire(conn, executor_id=A, now="2026-10-20T10:05:00")
    assert [c["id"] for c in changed] == [wid]
    assert _state(conn, wid) == "uncertain"
    assert work.lease(conn, A, free=1, now="2026-10-20T10:06:00") == []


def test_not_before_holds(conn):
    wid = _put(conn, "stop", not_before="2026-10-20T10:02:00")
    assert work.lease(conn, A, free=1, now=T0) == []
    assert _state(conn, wid) == "queued"
    assert [g["id"] for g in work.lease(conn, A, free=1, now="2026-10-20T10:02:00")] == [wid]


def test_lease_ignores_cancelled(conn):
    wid = _put(conn, "chat")
    assert work.cancel(conn, wid, by="3") is True
    assert work.lease(conn, A, free=1, now=T0) == []


# ── 보고 ─────────────────────────────────────────────────────────────────────

def _leased(conn, kind="launch", executor_id=A):
    wid = _put(conn, kind, executor_id=executor_id)
    work.lease(conn, executor_id, free=9, now=T0)
    return wid


def _counting_record(kind="launch"):
    calls = []

    def record(c, row, state, result):
        calls.append((row["id"], row["kind"], row["payload"], state, result))

    work.register(kind, lambda p: (None, "done", {}), record=record)
    return calls


def test_report_other_executor_rejected(conn):
    wid = _leased(conn)
    with pytest.raises(PermissionError):
        work.report(conn, B, wid, "done", {})
    assert _state(conn, wid) == "leased"


def test_report_unknown_work(conn):
    with pytest.raises(LookupError):
        work.report(conn, A, 999999, "done", {})


def test_report_unknown_state(conn):
    wid = _leased(conn)
    with pytest.raises(ValueError):
        work.report(conn, A, wid, "queued", {})


def test_report_started_extends_lease(conn, monkeypatch):
    monkeypatch.setattr(work, "_now", lambda offset_sec=0: {0: T0, 60: "2026-10-20T10:01:00",
                                                            900: "2026-10-20T10:15:00"}[offset_sec])
    wid = _leased(conn)
    r = work.report(conn, A, wid, "started", {})
    assert r["state"] == "started" and r["lease_until"] == "2026-10-20T10:01:00"
    r = work.report(conn, A, wid, "started", {}, lease_sec=900)
    assert r["lease_until"] == "2026-10-20T10:15:00"


def test_report_done_runs_record_once(conn):
    calls = _counting_record()
    wid = _leased(conn)
    work.report(conn, A, wid, "started", {})
    r1 = work.report(conn, A, wid, "done", {"bg_id": "abcd1234"})
    r2 = work.report(conn, A, wid, "done", {"bg_id": "abcd1234"})
    assert r1["state"] == r2["state"] == "done"
    assert json.loads(_row(conn, wid)["result"]) == {"bg_id": "abcd1234"}
    assert calls == [(wid, "launch", {"k": "launch"}, "done", {"bg_id": "abcd1234"})]


def test_report_failed_and_refused_run_record(conn):
    calls = _counting_record()
    w1, w2 = _leased(conn), _leased(conn)
    assert work.report(conn, A, w1, "failed", {"error": "x"})["state"] == "failed"
    assert work.report(conn, A, w2, "refused", {"reason": "kind-not-in-this-executor"})["state"] \
        == "refused"
    assert [(c[0], c[3]) for c in calls] == [(w1, "failed"), (w2, "refused")]


def test_report_other_end_state_on_finished_is_noop(conn):
    calls = _counting_record()
    wid = _leased(conn)
    work.report(conn, A, wid, "done", {"a": 1})
    r = work.report(conn, A, wid, "failed", {"error": "늦게 온 다른 끝"})
    assert r["state"] == "done"
    assert json.loads(_row(conn, wid)["result"]) == {"a": 1}
    assert len(calls) == 1


def test_report_on_uncertain_settles(conn):
    calls = _counting_record()
    wid = _leased(conn)
    work.expire(conn, executor_id=A, now="2026-10-20T10:05:00")
    r = work.report(conn, A, wid, "done", {"bg_id": "abcd1234"})
    assert r["state"] == "done"
    res = json.loads(_row(conn, wid)["result"])
    assert res["settled"] == "journal" and res["bg_id"] == "abcd1234"
    # 정산도 결과가 콘솔 DB 에 닿는 길이다 — 기록 몫이 한 번 돈다(같은 보고가 다시 와도 한 번).
    work.report(conn, A, wid, "done", {"bg_id": "abcd1234"})
    assert [(c[0], c[3]) for c in calls] == [(wid, "done")]


def test_report_refused_on_uncertain_settles(conn):
    wid = _leased(conn)
    work.expire(conn, executor_id=A, now="2026-10-20T10:05:00")
    r = work.report(conn, A, wid, "refused", {"reason": "live-session"})
    assert r["state"] == "refused"
    assert json.loads(_row(conn, wid)["result"])["settled"] == "journal"


def test_report_after_unsure_cancel_settles_and_records(conn):
    """「확인 불가 풀기」(uncertain → cancelled, 하위 설계 2 의 3.4) 뒤에 실행기가 돌아와 실제 결과를 보고하면 그
    결과로 푼다 — 기록 몫이 돌아 세션이 이슈에 보이고(그 이슈에 세션 둘 — 산 세션 가드가 잡는다), 맥박 답의
    `cancel` 에 실리지 않아 실행기 장부가 그 세션을 잃지 않는다. 내준 적 없는 일(queued 에서 취소)에 온 결과는
    여전히 무시한다."""
    calls = _counting_record()
    wid = _leased(conn)
    work.expire(conn, executor_id=A, now="2026-10-20T10:05:00")
    assert work.cancel(conn, wid, by="3") is True
    r = work.report(conn, A, wid, "done", {"bg_id": "abcd1234"})
    assert r["state"] == "done"
    assert json.loads(_row(conn, wid)["result"]) == {"bg_id": "abcd1234", "settled": "journal",
                                                     "cancelled_by": "3"}
    work.report(conn, A, wid, "done", {"bg_id": "abcd1234"})
    assert [(c[0], c[3]) for c in calls] == [(wid, "done")]
    # 시작만 적힌 장부 줄(uncertain)은 취소를 뒤집지 않는다 — 결과를 모른다.
    w2 = _leased(conn)
    work.expire(conn, executor_id=A, now="2026-10-20T10:05:00")
    work.cancel(conn, w2, by="3")
    assert work.report(conn, A, w2, "uncertain", {})["state"] == "cancelled"
    # 내준 적 없는 일은 실행기가 결과를 가질 수 없다.
    w3 = _put(conn, "launch")
    work.cancel(conn, w3, by="3")
    assert work.report(conn, A, w3, "done", {"bg_id": "eeee1111"})["state"] == "cancelled"
    assert len(calls) == 1


def test_report_uncertain_moves_open_rows_without_record(conn):
    """재접속한 실행기의 장부에 「시작」만 있는 일(F4) — leased·started 면 uncertain 으로 내리고 기록은 없다."""
    calls = _counting_record()
    w1, w2 = _leased(conn), _leased(conn)
    work.report(conn, A, w2, "started", {})
    assert work.report(conn, A, w1, "uncertain", {})["state"] == "uncertain"
    assert work.report(conn, A, w2, "uncertain", {})["state"] == "uncertain"
    assert [_state(conn, w1), _state(conn, w2)] == ["uncertain", "uncertain"]
    assert calls == []
    # 이미 끝난 일에 온 uncertain 은 아무것도 바꾸지 않는다.
    w3 = _leased(conn)
    work.report(conn, A, w3, "done", {})
    assert work.report(conn, A, w3, "uncertain", {})["state"] == "done"
    assert work.lease(conn, A, free=9, now=T0) == []


def test_report_record_failure_swallowed(conn, capsys):
    def boom(c, row, state, result):
        raise RuntimeError("기록 실패")

    work.register("launch", lambda p: (None, "done", {}), record=boom)
    wid = _leased(conn)
    assert work.report(conn, A, wid, "done", {})["state"] == "done"
    assert "기록 실패" in capsys.readouterr().err
    assert _state(conn, wid) == "done"


def test_settle_accepts_refused(conn):
    wid = _leased(conn)
    work.expire(conn, executor_id=A, now="2026-10-20T10:05:00")
    assert work.settle(conn, wid, "refused", {"reason": "x"}, how="journal") is True
    assert _state(conn, wid) == "refused"


# ── 취소 ─────────────────────────────────────────────────────────────────────

def test_cancel_only_queued_and_uncertain(conn):
    q = _put(conn, "chat")
    assert work.cancel(conn, q, by="3") is True
    assert _state(conn, q) == "cancelled"
    assert json.loads(_row(conn, q)["result"]) == {"cancelled_by": "3"}
    lz = _leased(conn)
    assert work.cancel(conn, lz, by="3") is False
    assert _state(conn, lz) == "leased"
    work.expire(conn, executor_id=A, now="2026-10-20T10:05:00")
    assert work.cancel(conn, lz, by="admin") is True
    assert _state(conn, lz) == "cancelled"
    assert work.cancel(conn, lz, by="admin") is False


# ── 개인 모드 run 의 기록 몫 ──────────────────────────────────────────────────

def test_personal_run_calls_record(conn):
    seen = []

    def record(c, row, state, result):
        # 처리기 뒤에 돈다 — 행은 이미 끝 상태로 적혀 있다.
        seen.append((row["id"], row["kind"], row["executor_id"], row["payload"], row["issue_id"],
                     state, result, _state(c, row["id"])))

    work.register("launch", lambda p: ("launched x", "done", {"bg_id": "abcd1234"}), record=record)
    assert work.run("launch", {"prompt": "p"}, issue_id=7, requested_by="3") == "launched x"
    wid = conn.execute("SELECT id FROM work").fetchone()[0]
    assert seen == [(wid, "launch", "local", {"prompt": "p"}, 7, "done", {"bg_id": "abcd1234"},
                     "done")]


def test_personal_run_records_refused(conn):
    seen = []

    def handler(p):
        raise work.Refused("자리표시 남음")

    work.register("launch", handler, record=lambda c, row, s, r: seen.append((s, r)))
    with pytest.raises(work.Refused):
        work.run("launch", {})
    assert seen == [("refused", {"reason": "자리표시 남음"})]


def test_personal_run_without_record_unchanged(conn):
    work.register("launch", lambda p: ("v", "done", {}))
    assert work.run("launch", {}) == "v"
    assert _state(conn, conn.execute("SELECT id FROM work").fetchone()[0]) == "done"


def test_register_record_none_clears_old_omitted_keeps(conn):
    """처리기만 다시 등록하면(실행기 데몬의 `partial` 재등록) 기록 몫은 남고, `record=None` 이면 지운다."""
    seen = []
    work.register("launch", lambda p: ("v", "done", {}), record=lambda *a: seen.append(a))
    work.register("launch", lambda p: ("v", "done", {}))
    work.run("launch", {})
    assert len(seen) == 1
    work.register("launch", lambda p: ("v", "done", {}), record=None)
    work.run("launch", {})
    assert len(seen) == 1


def test_record_runs_when_ledger_dead(conn, monkeypatch, capsys):
    def dead_insert(self, *a, **kw):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(work._Ledger, "_insert", dead_insert)
    seen = []

    def record(c, row, state, result):
        # 장부가 죽어도 기록 몫은 제 접속으로 돈다 — 그 접속으로 DB 를 쓸 수 있어야 한다.
        c.execute("INSERT INTO bg_launch(bg_id, at, via) VALUES ('abcd1234', 't', 'launch')")
        c.commit()
        seen.append((row["id"], state, result))

    work.register("launch", lambda p: ("launched", "done", {"bg_id": "abcd1234"}), record=record)
    assert work.run("launch", {}) == "launched"
    assert seen == [(None, "done", {"bg_id": "abcd1234"})]
    assert [tuple(r) for r in conn.execute("SELECT bg_id FROM bg_launch")] == [("abcd1234",)]
    assert conn.execute("SELECT COUNT(*) FROM work").fetchone()[0] == 0
    assert "기록 실패" in capsys.readouterr().err


def test_personal_record_failure_swallowed(conn, capsys):
    def boom(c, row, state, result):
        raise RuntimeError("터짐")

    work.register("launch", lambda p: ("v", "done", {}), record=boom)
    assert work.run("launch", {}) == "v"
    assert "터짐" in capsys.readouterr().err


# ── 실행기 고르기(하위 설계 2 의 3.5) ──────────────────────────────────────────

def _user(conn, kind="person", login="", default=""):
    cur = conn.execute("INSERT INTO user(kind, github_login, name, role, default_executor, created)"
                       " VALUES (?, ?, ?, 'member', ?, ?)", (kind, login, login or kind, default, T0))
    conn.commit()
    return cur.lastrowid


def _executor(conn, eid, uid, *, unattended=0, revoked=""):
    conn.execute("INSERT INTO executor(id, user_id, name, unattended, created, revoked_at)"
                 " VALUES (?, ?, ?, ?, ?, ?)", (eid, uid, eid, unattended, T0, revoked))
    conn.commit()


@pytest.fixture
def team(conn):
    """사람 둘(alice 는 실행기 둘, bob 은 하나)과 공용 실행기, 저장소 둘(하나만 maint_executor 지정)."""
    alice = _user(conn, login="alice")
    bob = _user(conn, login="bob")
    claude = conn.execute("SELECT id FROM user WHERE kind='claude'").fetchone()[0]
    _executor(conn, "alice-tower", alice)
    _executor(conn, "alice-laptop", alice)
    _executor(conn, "bob-tower", bob)
    _executor(conn, "shared-old", claude, unattended=1, revoked=T0)   # 폐기된 공용은 건너뛴다
    _executor(conn, "shared", claude, unattended=1)
    conn.execute("UPDATE user SET default_executor='alice-tower' WHERE id=?", (alice,))
    conn.execute("INSERT INTO repo(key, base, maint_executor, created, updated)"
                 " VALUES ('rk1', 'main', 'bob-tower', ?, ?)", (T0, T0))
    conn.execute("INSERT INTO repo(key, base, created, updated) VALUES ('rk2', 'main', ?, ?)", (T0, T0))
    # 이슈 41 의 앞 세션은 alice-laptop 에서 떴다.
    conn.execute("INSERT INTO issue_session(issue_id, tmux, created, bg_id, executor_id)"
                 " VALUES (41, 't', ?, 'aaaa1111', 'alice-tower')", (T0,))
    conn.execute("INSERT INTO issue_session(issue_id, tmux, created, bg_id, executor_id)"
                 " VALUES (41, 't', ?, 'bbbb2222', 'alice-laptop')", (T0,))
    conn.commit()
    return {"alice": auth.Principal(alice, "member", "cookie"),
            "bob": auth.Principal(bob, "member", "cookie"),
            "alice_session": auth.Principal(alice, "member", "session", executor_id="alice-laptop"),
            "bob_session": auth.Principal(bob, "member", "session", executor_id="alice-laptop"),
            "service": auth.Principal(claude, "member", "service"),
            "claude": claude, "alice_id": alice, "bob_id": bob}


@pytest.mark.parametrize("case, kw, want", [
    # ① 화면에서 누른 발사 — 고른 실행기, 안 고르면 누른 사람의 기본 실행기.
    ("screen-chosen", dict(kind="launch", issue_id=9, principal="alice", chosen="alice-laptop"),
     "alice-laptop"),
    ("screen-default", dict(kind="launch", issue_id=9, principal="alice"), "alice-tower"),
    # ② CLI 로 친 발사 — 세션 토큰이면 그 세션의 실행기, 사람이면 기본 실행기.
    ("cli-session", dict(kind="launch", issue_id=9, principal="alice_session"), "alice-laptop"),
    ("cli-person", dict(kind="launch", principal="alice"), "alice-tower"),
    # ③ 자동 이어발사·wait:* 재개·이어달리기 — 그 이슈의 앞 세션을 띄운 실행기.
    ("continue-launch", dict(kind="launch", issue_id=41), "alice-laptop"),
    ("continue-resume", dict(kind="resume", issue_id=41), "alice-laptop"),
    # 사람이 시킨 재개는 그 사람 실행기일 때만 앞 세션 실행기로(남의 것은 아래 거절 시험).
    ("pressed-resume-own", dict(kind="resume", issue_id=41, principal="alice"), "alice-laptop"),
    ("continue-stop", dict(kind="stop", issue_id=41), "alice-laptop"),
    # 새 프로세스를 안 띄우는 일은 누가 눌러도 앞 세션 실행기로.
    ("pressed-stop-other", dict(kind="stop", issue_id=41, principal="bob"), "alice-laptop"),
    ("pressed-chat-other", dict(kind="chat", issue_id=41, principal="bob"), "alice-laptop"),
    # 서비스 토큰(콘솔 머신 상주 데몬)은 사람 없음 — 자동 이어발사처럼 앞 세션 실행기로.
    ("service-continue", dict(kind="launch", issue_id=41, principal="service"), "alice-laptop"),
    # ④ 유지관리·배치 session·oneshot·plugin_job — 저장소의 maint_executor, 없으면 공용 실행기.
    ("maint-repo", dict(kind="command", repo="rk1"), "bob-tower"),
    ("maint-shared", dict(kind="command", repo="rk2"), "shared"),
    ("batch-session", dict(kind="session", repo="rk1", principal="alice"), "bob-tower"),
    ("oneshot", dict(kind="oneshot"), "shared"),
    ("plugin_job", dict(kind="plugin_job", repo="rk2"), "shared"),
])
def test_route_table(conn, team, case, kw, want):
    if isinstance(kw.get("principal"), str):
        kw["principal"] = team[kw["principal"]]
    kind = kw.pop("kind")
    assert work.route(conn, kind, **kw) == want, case


def test_route_continue_falls_back_to_last_launch_work(conn, team):
    """세션 행이 아직 없으면(발사가 막 나갔다) 그 이슈의 마지막 launch 일이 간 실행기."""
    work.enqueue(conn, "launch", {}, executor_id="bob-tower", issue_id=77)
    assert work.route(conn, "launch", issue_id=77) == "bob-tower"


@pytest.mark.parametrize("kind, who", [("resume", "bob"), ("resume", "bob_session"),
                                       ("launch", "bob_session")])
def test_route_human_launch_to_other_executor_refused(conn, team, kind, who):
    """사람이 시킨 재개·발사는 앞 세션 실행기(또는 세션의 실행기)가 남의 것이면 거절한다 — 관리자도 남의
    실행기로는 발사하지 못한다(상위 설계 5절). 다른 길로 떨어지지 않는다."""
    with pytest.raises(PermissionError, match="남의 실행기"):
        work.route(conn, kind, issue_id=41, principal=team[who])


@pytest.mark.parametrize("team_mode, want", [(True, "bob-tower"), (False, "local")])
def test_route_team_mode_local_session_is_no_previous(conn, team, monkeypatch, team_mode, want):
    """팀 모드의 세션 행 `executor_id='local'`(지금 add_session 이 적는 값)은 앞 실행기가 아니다 —
    다음 단계(그 이슈의 마지막 launch 일)로 내려간다. 개인 모드에서는 local 이 곧 그 실행기다."""
    import config
    monkeypatch.setattr(config, "CONSOLE_MODE", "team" if team_mode else "personal")
    conn.execute("INSERT INTO issue_session(issue_id, tmux, created, bg_id, executor_id)"
                 " VALUES (88, 't', ?, 'cccc3333', 'local')", (T0,))
    conn.commit()
    work.enqueue(conn, "launch", {}, executor_id="bob-tower", issue_id=88)
    assert work.route(conn, "launch", issue_id=88) == want
    assert work.route(conn, "stop", issue_id=88) == want


def test_route_team_mode_only_local_falls_through(conn, team, monkeypatch):
    """팀 모드에서 앞 실행기가 local 뿐이면 없는 것 — 사람이면 그 사람 기본 실행기, 없으면 LookupError."""
    import config
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    conn.execute("INSERT INTO issue_session(issue_id, tmux, created, bg_id, executor_id)"
                 " VALUES (89, 't', ?, 'dddd4444', 'local')", (T0,))
    conn.commit()
    assert work.route(conn, "resume", issue_id=89, principal=team["alice"]) == "alice-tower"
    with pytest.raises(LookupError):
        work.route(conn, "launch", issue_id=89)


@pytest.mark.parametrize("chosen", ["bob-tower", "shared-old", "no-such"])
def test_route_chosen_not_usable_rejected(conn, team, chosen):
    with pytest.raises(PermissionError):
        work.route(conn, "launch", principal=team["alice"], chosen=chosen)


def test_route_nothing_found(conn, team):
    conn.execute("UPDATE executor SET unattended=0")
    conn.commit()
    with pytest.raises(LookupError):
        work.route(conn, "command", repo="rk2")
    with pytest.raises(LookupError):
        work.route(conn, "launch", issue_id=9)                          # 사람도, 앞 세션도 없다
    with pytest.raises(LookupError):
        work.route(conn, "launch", principal=team["bob"])               # bob 은 기본 실행기가 없다


# ── 일의 주인(하위 설계 2 의 3.6) ───────────────────────────────────────────────

@pytest.mark.parametrize("case, kind, kw, who", [
    # 사람이 누른 일은 그 사람(세션 토큰도 시킨 사람).
    ("pressed", "launch", dict(issue_id=41, principal="alice"), "alice_id"),
    ("session-token", "launch", dict(issue_id=41, principal="alice_session"), "alice_id"),
    # 서비스 토큰은 사람 없음 — 이어지는 일이면 앞 launch 의 사람.
    ("service", "launch", dict(issue_id=41, principal="service"), "bob_id"),
    # 자동 이어발사·wait:* 재개·이어달리기 — 그 이슈의 마지막 launch 일의 requested_by.
    ("continue", "launch", dict(issue_id=41), "bob_id"),
    ("continue-resume", "resume", dict(issue_id=41), "bob_id"),
    # 배치 session·유지관리 command·oneshot·plugin_job — 사람 표의 claude 행.
    ("batch-session", "session", dict(issue_id=41), "claude"),
    ("maint", "command", {}, "claude"),
    ("oneshot", "oneshot", {}, "claude"),
    ("plugin_job", "plugin_job", {}, "claude"),
])
def test_owner_of_table(conn, team, case, kind, kw, who):
    work.enqueue(conn, "launch", {}, executor_id="alice-tower", issue_id=41,
                 requested_by=str(team["alice_id"]))
    work.enqueue(conn, "launch", {}, executor_id="alice-tower", issue_id=41,
                 requested_by=str(team["bob_id"]))
    work.enqueue(conn, "chat", {}, executor_id="alice-tower", issue_id=41, requested_by="999")
    if isinstance(kw.get("principal"), str):
        kw["principal"] = team[kw["principal"]]
    assert work.owner_of(conn, kind, **kw) == str(team[who]), case


def test_owner_of_continue_without_launch_is_claude(conn, team):
    assert work.owner_of(conn, "launch", issue_id=12345) == str(team["claude"])
