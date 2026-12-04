"""팀 콘솔 P5 Task 6 — 일 내주기 규칙(개인 락·팀 락·게이트 자리)과 머지 계열 일곱의 갈 곳(이슈 #1161).

하위 설계 4 의 7.1(받는 실행기)·7.2(내주는 규칙과 두 락)·7.3(임대와 확인 불가). 팀 락 일은 큐에 미리 쌓지 않는다 —
머지 실행기가 비었을 때 `work.lease` 가 `team_queue.next_team_work` 로 골라 같은 트랜잭션에서 넣고 내준다.
개인 모드는 `work.run` 이 같은 프로세스에서 처리기를 부르므로 `lease` 를 거치지 않는다(`tests/test_merge_local.py`).
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import auth  # noqa: E402
import config  # noqa: E402
import console  # noqa: E402
import executor  # noqa: E402
import executor_api  # noqa: E402
import people  # noqa: E402
import repos  # noqa: E402
import team_queue  # noqa: E402
import tracker  # noqa: E402
import work  # noqa: E402

MANIFEST = """\
schema = 1

[repo]
base = "develop"

[gate]
cmd = ["bin/t"]

[submit]
gate = ["bin/submit-gate"]
marks = ["판정 : 초록"]
"""


@pytest.fixture
def c(monkeypatch):
    """팀 모드 콘솔 DB. 기록 몫·확인 불가 몫 등록은 이 시험 안에서만 산다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(work, "_RECORDS", dict(work._RECORDS))
    monkeypatch.setattr(work, "_HANDLERS", dict(work._HANDLERS))
    monkeypatch.setattr(work, "_UNCERTAIN", dict(work._UNCERTAIN))
    team_queue.register_records()
    conn = tracker.connect()
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def notes(monkeypatch):
    calls = []
    monkeypatch.setattr(team_queue, "_notify",
                        lambda conn, event, sub, **kw: calls.append((event, sub["id"] if sub else None, kw)))
    monkeypatch.setattr(team_queue, "launch_submission_repair", lambda conn, sid: None)
    return calls


def _executor(c, login, *, unattended=False, max_parallel=None):
    uid = people.add(c, login, role="member")
    eid, _tok = people.executor_new(c, uid, "pc")
    if unattended:
        c.execute("UPDATE executor SET unattended=1 WHERE id=?", (eid,))
    if max_parallel is not None:
        c.execute("UPDATE executor SET hello=? WHERE id=?", (json.dumps({"gate_max_parallel": max_parallel}), eid))
    c.commit()
    return uid, eid


def _world(c):
    """제출자 둘(alice·bob)과 공용 실행기(hub — 머지 실행기 기본값), 저장소 r1."""
    a = _executor(c, "alice")
    b = _executor(c, "bob")
    _h, hub = _executor(c, "hub", unattended=True)
    repos.add(c, "r1", github="o/r1", base="develop")
    for eid in (a[1], b[1], hub):
        repos.bind(c, "r1", eid, "/w/r1")
        repos.store_probe(c, eid, "r1", {"sha": "1" * 40, "text": MANIFEST})
    return {"a": a, "b": b, "hub": hub}


def _receive(c, who, head="a" * 40):
    uid, eid = who
    return team_queue.receive(c, executor_id=eid, user_id=uid, repo="r1", base="develop", head_sha=head,
                              src_origin_sha="b" * 40, commits=1, requests=[], trigger="manual",
                              bundle_name="s.bundle")


def _put(c, kind, eid, payload=None):
    return work.enqueue(c, kind, payload or {"k": kind}, executor_id=eid)


def _ids(rows):
    return [r["id"] for r in rows]


def _merge_rows(c, eid):
    return c.execute("SELECT id, kind, state FROM work WHERE executor_id=? AND kind IN ('merge_prepare',"
                     "'merge_land','merge_after') ORDER BY id", (eid,)).fetchall()


# ── 우선순위 ────────────────────────────────────────────────────────────────

def test_merge_kinds_priority_one():
    assert set(work.MERGE_KINDS) == {"merge_local", "submit", "merge_prepare", "gate", "merge_land",
                                     "merge_after", "submit_after"}
    assert {work.PRIORITY[k] for k in work.MERGE_KINDS} == {1}


# ── 개인 락 ─────────────────────────────────────────────────────────────────

def test_personal_lock_one_per_executor(c):
    _ua, ea = _executor(c, "alice")
    _ub, eb = _executor(c, "bob")
    m = _put(c, "merge_local", ea)
    s = _put(c, "submit", ea)
    sa = _put(c, "submit_after", ea)
    stop = _put(c, "stop", ea, {"sid": "x"})
    other = _put(c, "submit", eb)
    # 개인 락 셋 가운데 하나만 — 락 밖의 일(stop)은 같이 나간다.
    assert _ids(work.lease(c, ea, free=0, gate_free=1)) == [stop, m]
    assert _ids(work.lease(c, ea, free=0, gate_free=1)) == []
    # 다른 실행기의 개인 락은 따로다.
    assert _ids(work.lease(c, eb, free=0)) == [other]
    work.report(c, ea, m, "started", {})
    assert _ids(work.lease(c, ea, free=0, gate_free=1)) == []
    work.report(c, ea, m, "done", {})
    assert _ids(work.lease(c, ea, free=0, gate_free=1)) == [s]
    work.report(c, ea, s, "done", {})
    assert _ids(work.lease(c, ea, free=0, gate_free=1)) == [sa]


def test_personal_lock_counts_uncertain(c):
    _ua, ea = _executor(c, "alice")
    m = _put(c, "merge_local", ea)
    s = _put(c, "submit", ea)
    assert _ids(work.lease(c, ea, free=0, gate_free=1)) == [m]
    work.report(c, ea, m, "uncertain", {})
    # 확인 불가인 머지가 남아 있는 동안 그 개인 큐에는 다음 일을 내주지 않는다(7.3).
    assert _ids(work.lease(c, ea, free=0, gate_free=1)) == []
    assert work.cancel(c, m, by="1")
    assert _ids(work.lease(c, ea, free=0, gate_free=1)) == [s]


def test_requeue_later_waits_not_before(c):
    """「끝나지 않음」(preflight F4) — 같은 일을 `not_before` 를 붙여 다시 넣는다. 실패로 치지 않는다. `submit` 의
    기록 몫(`team_queue.record_submit`, Task 8)이 `work.requeue_later` 를 부른다 — 행은 하나만 더 생긴다."""
    _ua, ea = _executor(c, "alice")
    s = _put(c, "submit", ea, {"repo": "r1", "base": "develop", "trigger": "schedule"})
    work.lease(c, ea, free=0)
    work.report(c, ea, s, "done", {"not_done": "개인 락을 다른 프로세스가 쥐고 있다"})
    [nid] = [r[0] for r in c.execute("SELECT id FROM work WHERE kind='submit' AND id<>?", (s,))]
    row = work._get(c, nid)
    assert (row["kind"], row["executor_id"], row["payload"], row["state"], row["priority"]) == \
        ("submit", ea, {"repo": "r1", "base": "develop", "trigger": "schedule"}, "queued", 1)
    assert row["not_before"] > work._now(work.NOT_DONE_RETRY_SEC - 5)
    assert _ids(work.lease(c, ea, free=0)) == []
    assert _ids(work.lease(c, ea, free=0, now=work._now(work.NOT_DONE_RETRY_SEC + 1))) == [nid]


# ── 팀 락 ───────────────────────────────────────────────────────────────────

def test_team_lock_one_per_merge_executor(c, notes):
    w = _world(c)
    s1 = _receive(c, w["a"])
    s2 = _receive(c, w["b"])
    got = work.lease(c, w["hub"], free=0, gate_free=1)
    assert [(r["kind"], r["payload"]["submission"]) for r in got] == [("merge_prepare", s1)]
    first = got[0]
    # 같은 트랜잭션에서 내준 표시가 붙었다(T4a) — 사람이 시킨 일이 아니라 주인은 클로드 행.
    assert tracker.sub_get(c, s1)["work_id"] == first["id"]
    assert first["priority"] == 1 and first["requested_by"] == str(people.claude_user(c)["id"])
    # 그 머지 실행기에 팀 락 일이 도는 동안 다음 팀 일을 고르지도 내주지도 않는다.
    assert work.lease(c, w["hub"], free=0, gate_free=1) == []
    work.report(c, w["hub"], first["id"], "started", {})
    assert work.lease(c, w["hub"], free=0, gate_free=1) == []
    assert len(_merge_rows(c, w["hub"])) == 1
    # 준비가 끝나면(게이트는 제출자 실행기로 간다) 다음 준비가 나간다.
    work.report(c, w["hub"], first["id"], "done", {"prepared": True, "m_sha": "c" * 40})
    got = work.lease(c, w["hub"], free=0, gate_free=1)
    assert [(r["kind"], r["payload"]["submission"]) for r in got] == [("merge_prepare", s2)]
    # 미리 쌓인 팀 락 일도 락을 넘지 못한다.
    after = _put(c, "merge_after", w["hub"], {"repo": "r1", "base": "develop", "landed": []})
    assert work.lease(c, w["hub"], free=0, gate_free=1) == []
    work.report(c, w["hub"], got[0]["id"], "done", {"prepared": True, "m_sha": "d" * 40})
    assert _ids(work.lease(c, w["hub"], free=0, gate_free=1)) == [after]


def test_team_not_done_waits_before_reissuing(c, notes):
    """팀 락 일의 「끝나지 않음」은 제출 단계만 되돌리고(행을 다시 넣지 않는다) `NOT_DONE_RETRY_SEC` 뒤에 다시 고른다."""
    w = _world(c)
    s1 = _receive(c, w["a"])
    (first,) = work.lease(c, w["hub"], free=0)
    work.report(c, w["hub"], first["id"], "done", {"not_done": "팀 락을 다른 프로세스가 쥐고 있다"})
    assert tracker.sub_get(c, s1)["work_id"] is None
    assert work.lease(c, w["hub"], free=0) == []
    assert len(_merge_rows(c, w["hub"])) == 1
    again = work.lease(c, w["hub"], free=0, now=work._now(work.NOT_DONE_RETRY_SEC + 1))
    assert [(r["kind"], r["payload"]["submission"]) for r in again] == [("merge_prepare", s1)]
    assert again[0]["id"] != first["id"]


def test_merge_after_uncertain_notifies_and_releases_team_lock(c, notes):
    """머지 뒤 작업 확인 불가(T5c) — 다시 돌리지 않고 알린다. 팀 락은 쥐지 않아 그 머지 실행기는 다음 팀 일을 받는다."""
    w = _world(c)
    after = _put(c, "merge_after", w["hub"], {"repo": "r1", "base": "develop", "landed": []})
    assert _ids(work.lease(c, w["hub"], free=0)) == [after]
    work.report(c, w["hub"], after, "uncertain", {})
    assert [n[0] for n in notes] == ["after_failed"] and notes[0][2]["why"] == "uncertain"
    s1 = _receive(c, w["a"])
    got = work.lease(c, w["hub"], free=0)
    assert [(r["kind"], r["payload"]["submission"]) for r in got] == [("merge_prepare", s1)]
    assert [r[0] for r in _merge_rows(c, w["hub"]) if r[2] == "uncertain"] == [after]


def test_team_pick_failure_does_not_block_other_work(c, monkeypatch, capsys):
    """팀 일 고르기가 터져도 그 몫만 되돌리고(넣은 행·표시 0) 그 실행기의 다른 일은 나간다."""
    w = _world(c)
    s1 = _receive(c, w["a"])
    stop = _put(c, "stop", w["hub"], {"sid": "x"})

    def boom(conn, kind, payload, wid):
        raise RuntimeError("표시 실패")
    monkeypatch.setattr(team_queue, "note_issued", boom)
    assert _ids(work.lease(c, w["hub"], free=0)) == [stop]
    assert _merge_rows(c, w["hub"]) == [] and tracker.sub_get(c, s1)["work_id"] is None
    assert "팀 일 고르기 실패" in capsys.readouterr().err


ON_MERGE = """
[[on.merge]]
key = "deploy"
action = "command"
run = ["bin/deploy"]
"""


def test_merge_after_not_done_reissues_same_landings(c, notes):
    """머지 뒤 작업이 「끝나지 않음」이면(팀 락 flock) 훅을 잃지 않는다 — 내줄 때 옮긴 착지 표시를 되돌려, 기다림 뒤
    같은 착지로 `merge_after` 가 다시 나간다. 실패 알림은 없다."""
    w = _world(c)
    for eid in (w["a"][1], w["b"][1], w["hub"]):
        repos.store_probe(c, eid, "r1", {"sha": "2" * 40, "text": MANIFEST + ON_MERGE})
    s1 = _receive(c, w["a"])
    land = _put(c, "merge_land", w["hub"], {"submission": s1})
    c.execute("UPDATE work SET state='done', result='{}' WHERE id=?", (land,))
    tracker.sub_set(c, s1, state="landed", landed_sha="e" * 40, work_id=land)
    (after,) = work.lease(c, w["hub"], free=0)
    assert (after["kind"], after["payload"]["landed"]) == ("merge_after", [s1])
    assert team_queue._after_cursor(c, "r1") == land
    work.report(c, w["hub"], after["id"], "done", {"not_done": "팀 락을 다른 프로세스가 쥐고 있다"})
    assert team_queue._after_cursor(c, "r1") == land - 1
    assert work.lease(c, w["hub"], free=0) == []                        # 기다림
    again = work.lease(c, w["hub"], free=0, now=work._now(work.NOT_DONE_RETRY_SEC + 1))
    assert [(r["kind"], r["payload"]["landed"]) for r in again] == [("merge_after", [s1])]
    assert again[0]["id"] != after["id"] and notes == []


def test_personal_requeued_merge_local_leased_by_builtin_executor(monkeypatch):
    """개인 모드의 내장 실행기 고리(`run_queued`)는 머지 셋을 걸지 않는다 — 「끝나지 않음」으로 다시 넣은 `merge_local`
    은 `gate_free` 없이, 앞서 확인 불가로 남은 같은 종류가 있어도 때가 되면 지금처럼 돈다."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(work, "_HANDLERS", {})
    monkeypatch.setattr(work, "_RECORDS", {})
    ran = []
    work.register("merge_local", lambda p: ran.append(p) or (None, "done", {"merged": True}))
    conn = tracker.connect()
    try:
        old = work.enqueue(conn, "merge_local", {"request": 1}, executor_id=work.LOCAL_EXECUTOR)
        conn.execute("UPDATE work SET state='uncertain' WHERE id=?", (old,))
        conn.commit()
        first = work.enqueue(conn, "merge_local", {"request": 2}, executor_id=work.LOCAL_EXECUTOR)
        conn.execute("UPDATE work SET state='done', result=? WHERE id=?",
                     (json.dumps({"not_done": "개인 락"}), first))
        conn.commit()
        nid = work.requeue_later(conn, work._get(conn, first))
        assert work.run_queued(conn) == []                              # not_before 전
        assert work.run_queued(conn, now=work._now(work.NOT_DONE_RETRY_SEC + 1)) == [nid]
        assert ran == [{"request": 2}] and work._get(conn, nid)["state"] == "done"
    finally:
        conn.close()


def test_personal_mode_lease_never_issues_team_work(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")

    def boom(*a, **kw):
        raise AssertionError("개인 모드에서 팀 일을 고르면 안 된다")
    monkeypatch.setattr(team_queue, "next_team_work", boom)
    conn = tracker.connect()
    try:
        w = _world(conn)
        _receive(conn, w["a"])
        assert work.lease(conn, w["hub"], free=0, gate_free=1) == []
        assert work.lease(conn, work.LOCAL_EXECUTOR, free=0, delayed_only=True) == []
        assert _merge_rows(conn, w["hub"]) == []
    finally:
        conn.close()


# ── 게이트 자리 ──────────────────────────────────────────────────────────────

def test_gate_respects_gate_free_and_max_parallel(c):
    _ua, ea = _executor(c, "alice", max_parallel=2)
    g = [_put(c, "gate", ea, {"deadline": 60}) for _ in range(3)]
    assert work.lease(c, ea, free=5) == []                              # gate_free 를 안 주면 0
    assert _ids(work.lease(c, ea, free=0, gate_free=1)) == [g[0]]
    assert _ids(work.lease(c, ea, free=0, gate_free=5)) == [g[1]]       # 상한 2 — 도는 것 1 + 하나
    assert _ids(work.lease(c, ea, free=0, gate_free=5)) == []
    m = _put(c, "merge_local", ea)
    assert _ids(work.lease(c, ea, free=0, gate_free=5)) == []           # merge_local 도 같은 자리를 쓴다
    work.report(c, ea, g[0], "done", {})
    assert _ids(work.lease(c, ea, free=0, gate_free=1)) == [g[2]]
    work.report(c, ea, g[1], "done", {})
    assert _ids(work.lease(c, ea, free=0, gate_free=1)) == [m]
    # hello 를 모르는 실행기는 상한 1.
    _ub, eb = _executor(c, "bob")
    h = [_put(c, "gate", eb, {"deadline": 60}) for _ in range(2)]
    assert _ids(work.lease(c, eb, free=0, gate_free=3)) == [h[0]]
    assert work.gate_max_parallel(c, eb) == 1


def test_gate_does_not_use_launch_free(c):
    _ua, ea = _executor(c, "alice")
    launch = _put(c, "launch", ea, {"prompt": "hi"})
    gate = _put(c, "gate", ea, {"deadline": 60})
    launch2 = _put(c, "launch", ea, {"prompt": "hi"})
    # 발사 자리 하나 — 게이트는 그 자리를 쓰지 않으니 발사 하나와 게이트가 함께 나간다.
    assert sorted(_ids(work.lease(c, ea, free=1, gate_free=1))) == sorted([launch, gate])
    # 발사 자리가 없어도 게이트 자리가 있으면 게이트는 나간다.
    gate2 = _put(c, "gate", ea, {"deadline": 60})
    work.report(c, ea, gate, "done", {})
    assert _ids(work.lease(c, ea, free=0, gate_free=1)) == [gate2]
    assert work._get(c, launch2)["state"] == "queued"


# ── 갈 곳 ───────────────────────────────────────────────────────────────────

def test_route_merge_executor_default_public(c):
    _ua, ea = _executor(c, "alice")
    _ub, eb = _executor(c, "bob")
    _h, hub = _executor(c, "hub", unattended=True)
    repos.add(c, "r1", github="o/r1", base="develop")
    row = lambda: [r for r in repos.rows(c) if r["key"] == "r1"][0]  # noqa: E731
    for kind in ("merge_prepare", "merge_land", "merge_after"):
        assert work.route(c, kind, repo="r1") == hub, kind
        # 화면에서 고른 실행기·사람은 보지 않는다 — 머지 실행기는 저장소가 정한다.
        assert work.route(c, kind, repo="r1", chosen=ea,
                          principal=auth.Principal(1, "member", "cookie")) == hub, kind
    assert team_queue.merge_executor_of(c, row()) == hub
    c.execute("UPDATE repo SET merge_executor=? WHERE key='r1'", (eb,))
    c.commit()
    assert work.route(c, "merge_land", repo="r1") == eb == team_queue.merge_executor_of(c, row())
    people.executor_revoke(c, eb, by=1)
    assert work.route(c, "merge_land", repo="r1") == hub == team_queue.merge_executor_of(c, row())
    c.execute("UPDATE executor SET unattended=0 WHERE id=?", (hub,))
    c.commit()
    with pytest.raises(LookupError):
        work.route(c, "merge_prepare", repo="r1")


def test_route_gate_to_submitter(c):
    w = _world(c)
    sid = _receive(c, w["a"])
    ea, eb = w["a"][1], w["b"][1]
    for kind in ("gate", "submit_after"):
        assert work.route(c, kind, submission=sid) == ea, kind
        assert work.route(c, kind, submission=sid, chosen=eb) == ea, kind
    assert work.route(c, "submit", executor=eb) == eb
    now = work._now()
    rid = c.execute("INSERT INTO merge_request(issue_id, repo, branch, base, executor, created, updated)"
                    " VALUES (5, 'r1', 'b', 'develop', ?, ?, ?)", (eb, now, now)).lastrowid
    c.commit()
    assert work.route(c, "merge_local", request=rid) == eb
    for kind, kw in (("gate", {"submission": 999}), ("submit_after", {}), ("submit", {"executor": "nope"}),
                     ("merge_local", {"request": 999})):
        with pytest.raises(LookupError):
            work.route(c, kind, **kw)


# ── 실행기 쪽: 임대 길이·게이트 자리·hello ─────────────────────────────────────

def test_lease_sec_per_kind():
    ls = executor._lease_sec
    for kind in ("submit", "merge_prepare", "merge_land", "submit_after"):
        assert ls(kind, {}) == 600, kind
    assert ls("gate", {"deadline": 5400}) == 6000
    # 개인 큐 게이트 기한은 저장소 선언 시한이다 — 값은 픽스처(`helpers.FAKE_MERGE_REPOS` edge 의 `gate_timeout`)가
    # 정하니 거기서 읽는다(이슈 #1527: 3390 = 원격 마감 1800 + 여유 30 + 로컬 몫 1560).
    import merge_worker
    budget = merge_worker.gate_budget(config.MERGE_REPOS["edge"])
    assert budget == 3390
    assert ls("merge_local", {"request": 1}) == budget + 600
    assert ls("merge_after", {"repo": "r1", "landed": [1]}) == 600
    assert executor.merge_after_lease_sec([120, 300]) == 1020
    assert ls("command", {"timeout": 30}) == 150
    assert ls("launch", {}) is None


def test_daemon_gate_free_and_hello(monkeypatch, tmp_path):
    monkeypatch.setattr(executor, "docker_ok", lambda timeout=5: False)
    j = executor.Journal(str(tmp_path / "journal.jsonl"))
    d = executor.Daemon({"max_sessions": 1, "gate": {"where": "local", "max_parallel": 3}}, client=object(), journal=j)
    assert d.hello_body()["gate_max_parallel"] == 3
    assert d.gate_free() == 3
    j.start(1, "gate")
    j.start(2, "launch")
    d.inflight[3] = "merge_local"
    d.inflight[1] = "gate"                  # 장부와 작업 스레드에 함께 있는 일은 한 번만 센다
    assert d.gate_free() == 1
    plain = executor.Daemon({"max_sessions": 1}, client=object(), journal=object())
    assert plain.hello_body()["gate_max_parallel"] == 1


def test_client_poll_sends_gate_free_only_when_positive():
    seen = []

    class Fake:
        def _call(self, method, path, body=None, timeout=None):
            seen.append(path)
            return {"work": []}
    executor.Client.poll(Fake(), 2)
    executor.Client.poll(Fake(), 0, 3)
    assert seen == ["/api/executor/work?free=2", "/api/executor/work?free=0&gate_free=3"]


def test_hello_stores_gate_max_parallel(c):
    _ua, ea = _executor(c, "alice")
    executor_api.hello(ea, {"proto": 1, "gate_max_parallel": 4})
    assert work.gate_max_parallel(c, ea) == 4
    with pytest.raises(executor_api.ApiError):
        executor_api.hello(ea, {"proto": 1, "gate_max_parallel": "4"})


def test_poll_without_gate_free_is_zero(c, monkeypatch):
    monkeypatch.setattr(executor_api, "HOLD_SEC", 0.05)
    uid, ea = _executor(c, "alice")
    gate = _put(c, "gate", ea, {"deadline": 60})
    p = auth.Principal(uid, "member", "executor", executor_id=ea)
    path = "/api/executor/work"
    assert executor_api.handle("GET", path, {"free": ["1"]}, b"", p) == (200, {"work": []})
    code, obj = executor_api.handle("GET", path, {"free": ["1"], "gate_free": ["x"]}, b"", p)
    assert code == 400
    code, obj = executor_api.handle("GET", path, {"free": ["0"], "gate_free": ["1"]}, b"", p)
    assert code == 200 and [w["id"] for w in obj["work"]] == [gate]


# ── 콘솔 기동 ───────────────────────────────────────────────────────────────

def test_team_console_registers_team_queue_at_startup(monkeypatch):
    monkeypatch.setattr(work, "_RECORDS", {})
    monkeypatch.setattr(work, "_HANDLERS", {})
    monkeypatch.setattr(work, "_UNCERTAIN", {})
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    assert console._team_queue_records() is False
    assert work._RECORDS == {} and work._UNCERTAIN == {}
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert console._team_queue_records() is True
    assert {"merge_prepare", "gate", "merge_land", "merge_after"} <= set(work._RECORDS)
    assert {"merge_prepare", "gate", "merge_land", "merge_after"} <= set(work._UNCERTAIN)
