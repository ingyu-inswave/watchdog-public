"""한 이슈의 띄우기 둘이 겹칠 때(이슈 #20676 판 7) — 관제소 PC 에 띄우는 중인 것도 가드가 보고, 가드를 함께 지난 둘은 잠금이 가른다."""
import threading
import time

import pytest

import batch
import dispatch
import farwait
import issues
import pcmove
import sessguard
import tracker
import work
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, told, two, wd  # noqa: F401
from test_pcmove_facts import worker_known  # noqa: F401
from test_pcmove_fixed import die, scene  # noqa: F401
from test_pcmove_go import lab, leaving  # noqa: F401
from test_pcmove_mark import cut, lost  # noqa: F401

OPTS = {"model": "-", "effort": "-", "ctx_max": 40, "notify": 0, "skip_perms": 0, "perm_mode": "", "mode": "do"}


@pytest.fixture
def hub(monkeypatch):
    """발사 명령만 대역이다 — 도는 동안 진짜와 같은 `work` 행이 서 있고, 놓아 줄 때까지 끝나지 않는다."""
    class Hub:
        runs, inside, go = [], threading.Event(), threading.Event()

    h = Hub()
    h.runs, h.asked = [], []
    monkeypatch.setattr(issues, "_resolve_sid", lambda bg: "")

    def run(prompt, *a, **k):
        h.runs.append(chr(99 + len(h.runs)) * 8)
        h.asked.append((prompt, k.get("pc", "")))
        me = h.runs[-1]
        n = launch_row(k["issue_id"], "started")
        h.inside.set()
        h.go.wait(20)
        launch_row(k["issue_id"], "done", n=n, id8=me)
        return "n", 0, f"backgrounded · {me} · 이름"
    monkeypatch.setattr(dispatch, "run_claude", run)
    yield h
    h.go.set()


def launch_row(iid, state, *, n=None, id8="", ago=0, lease=60, payload="{}"):
    """`work` 의 관제소 PC 띄우기 행을 세우거나(`n` 없음) 고친다."""
    c = tracker.connect()
    try:
        with c:
            if n is not None:
                c.execute("UPDATE work SET state=?, result=?, updated=? WHERE id=?", (state, work._json({"rc": 0, "id8": id8}), work._now(-ago), n))
                return n
            return c.execute("INSERT INTO work(kind,issue_id,payload,state,created,updated,result,executor_id,lease_until) VALUES('launch',?,?,?,?,?,?,'local',?)",
                             (iid, payload, state, work._now(-ago), work._now(-ago), work._json({"rc": 0, "id8": id8}), work._now(lease))).lastrowid
    finally:
        c.close()


def moved(conn, iid, to, monkeypatch):
    leaving(conn, "")
    die(monkeypatch, "w1", far_row(A, status="busy"))
    now = tracker._now()
    pcmove.mark(conn, iid, "w1", to, now)
    farwait.moved(conn, iid, "w1", to, f"{to or '관제소 PC'} 에 뜨기를 기다린다", now, pcmove._round_of(conn, iid, "w1 에서 옮겨 온 이슈의 다음 회차"))
    conn.commit()


def person(iid, out):
    c = tracker.connect()
    try:
        out.append(issues._launch_once(c, iid, tracker.get(c, iid), {**OPTS, "pc": ""}, "사람 발사문"))
    finally:
        c.close()


def mover(iid, out):
    c = tracker.connect()
    try:
        pcmove._start_round(c, iid)
    finally:
        c.close()


def overlap(hub, first, second, iid):
    """`first` 가 띄우는 동안 `second` 를 끝까지 돌린다 → `first`·`second` 의 답."""
    outs = [], []
    t = threading.Thread(target=first, args=(iid, outs[0]))
    t.start()
    assert hub.inside.wait(20)
    u = threading.Thread(target=second, args=(iid, outs[1]))
    u.start()
    u.join(3)
    hub.go.set()
    t.join(20)
    u.join(20)
    return outs


@pytest.mark.parametrize("to", ["", "w2"])
def test_the_moved_round_waits_for_a_launch_running_on_the_hub(scene, conn, lost, two, hub, monkeypatch, to):  # noqa: F811
    moved(conn, lost, to, monkeypatch)
    (got,), _ = overlap(hub, person, mover, lost)
    assert got.bg and hub.runs == [got.bg]
    assert batch.resume_on_pc_first() is not None and hub.runs == [got.bg]


def test_a_person_waits_for_the_moved_round_starting_on_the_hub(scene, conn, lost, two, hub, monkeypatch):  # noqa: F811
    moved(conn, lost, "", monkeypatch)
    _, (got,) = overlap(hub, mover, person, lost)
    assert len(hub.runs) == 1 and not got.bg and sessguard.waits(got.reason)


def started(conn, iid, **k):
    return sessguard.check_start(conn, iid, there=None, **k)


def test_what_the_hub_launch_row_says(scene, conn, lost, two, monkeypatch):  # noqa: F811
    """도는 중이거나 회차가 아직 없는 것만 막는다. 떠서 곧 끝난 것, 진 것, 임대가 끝난 것은 지나간다."""
    moved(conn, lost, "", monkeypatch)
    n = launch_row(lost, "started")
    v = started(conn, lost)
    assert not v.ok and v.reason == "관제소 PC 에 띄우는 중이라 기다린다" and not started(conn, lost, pick="w2").ok
    assert not sessguard.launch_places(conn, [lost])[lost][1].why == "" and sessguard.launch_places(conn, [new(conn)]) is not None
    launch_row(lost, "done", n=n, id8="c" * 8)
    v = started(conn, lost)
    assert not v.ok and "회차로 적을 때까지" in v.reason and sessguard.waits(v.reason)
    assert started(conn, lost, caller="c" * 8).ok                  # 방금 뜬 세션 자신이 부른 것
    launch_row(lost, "done", n=n, id8="c" * 8, ago=61)
    assert started(conn, lost).ok
    launch_row(lost, "done", n=n, id8="c" * 8)
    tracker.add_session(conn, lost, "n", "", "c" * 8)
    assert "산 목록에 보일 때까지" in started(conn, lost).reason        # 회차가 섰고 아직 산 목록에 없다
    launch_row(lost, "done", n=n, id8="c" * 8, ago=16)
    assert started(conn, lost).ok                                   # 그 뒤에도 없으면 떠서 끝났다
    for state, ok in (("uncertain", False), ("failed", True), ("refused", True)):
        launch_row(lost, state, n=n)
        conn.execute("UPDATE issue_session SET created=? WHERE bg_id=?", (work._now(-100), "c" * 8))
        conn.commit()
        assert started(conn, lost).ok is ok, state
    conn.execute("DELETE FROM work")
    conn.commit()
    launch_row(lost, "started", lease=-1)
    assert started(conn, lost).ok


@pytest.mark.parametrize("asking", [False, True])
def test_without_another_pc_the_guard_asks_nothing_new(conn, monkeypatch, asking):  # noqa: F811
    iid = new(conn)
    launch_row(iid, "started")
    monkeypatch.setattr(sessguard, "has_far", lambda: False)
    monkeypatch.setattr(sessguard, "_far_in", lambda rows: False)
    monkeypatch.setattr(sessguard, "_asking", lambda: asking)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(sessguard, "hub_launches", lambda *a: pytest.fail("물었다"))
    seen = []
    conn.set_trace_callback(seen.append)
    assert started(conn, iid).ok
    conn.set_trace_callback(None)
    assert sum(" work " in q for q in seen) == (3 if asking else 0)


# ── 가드를 함께 지난 둘 ─────────────────────────────────────────────────────

def test_a_launch_that_started_after_the_persons_guard(scene, conn, lost, two, hub, monkeypatch):  # noqa: F811
    """사람 쪽의 가드가 지나간 뒤, 발사문을 짓는 사이에 옮긴 회차가 떴다."""
    moved(conn, lost, "", monkeypatch)
    real, hub_done = issues._session_display, []

    def slow(c, iid, title):
        if threading.current_thread().name == "person" and not hub_done:
            hub_done.append(1)
            hub.go.set()
            mover(iid, None)
        return real(c, iid, title)
    monkeypatch.setattr(issues, "_session_display", slow)
    out = []
    t = threading.Thread(target=person, args=(lost, out), name="person")
    t.start()
    t.join(20)
    assert len(hub.runs) == 1 and out[0].kind == "taken" and sessguard.waits(out[0].reason)


def test_only_one_of_two_goes_in(scene, conn, lost, two, monkeypatch):  # noqa: F811
    """일 기록이 서기 앞의 틈은 잠금이 가른다. 다른 이슈는 안 막고, 끝나면 풀린다."""
    ok = sessguard.Verdict(True)
    alone = lambda iid, run: sessguard.launch_alone(conn, iid, run, again=lambda: ok)  # noqa: E731
    other = new(conn)
    got = alone(lost, lambda: (alone(lost, lambda: "둘째"), alone(other, lambda: "다른 이슈")))
    assert got[0] == "" and got[1][1] == ("", "다른 이슈")
    assert got[1][0][1] is None and sessguard.waits(got[1][0][0])
    with pytest.raises(ValueError):
        alone(lost, lambda: int("x"))
    assert alone(lost, lambda: 1) == ("", 1)


def test_without_another_pc_launching_asks_a_handful(conn, monkeypatch):  # noqa: F811
    """다른 PC 가 없어도 잠그고 다시 묻는다(이슈 #20910). 물음은 띄우기 한 번에 몇 개뿐이고, 그 이슈의 옛 띄우기는 안 센다."""
    monkeypatch.setattr(sessguard, "has_far", lambda: False)
    launch_row(1, "done", ago=3600)
    seen = []
    conn.set_trace_callback(seen.append)
    mark = sessguard.launch_mark(conn, 1)
    assert sessguard.launch_alone(conn, 1, lambda: "떴다", again=lambda: pytest.fail("물었다"), mark=mark) == ("", "떴다")
    conn.set_trace_callback(None)
    assert mark and len(seen) <= 8, seen
    no = sessguard.Verdict(False, "까닭")
    assert sessguard.launch_alone(conn, 1, lambda: "떴다", again=lambda: no, always=True, mark=mark) == ("까닭", None)


@pytest.mark.parametrize("who,to", [(person, ""), (mover, ""), (mover, "w2")])
def test_the_prompt_is_written_for_the_place(scene, conn, lost, two, hub, monkeypatch, who, to):  # noqa: F811
    moved(conn, lost, to, monkeypatch)
    monkeypatch.setattr(pcmove, "note_at", lambda row, prompt, pc: f"[{row['id']} 자리 {pc or '관제소'}]" + prompt)
    hub.go.set()
    who(lost, [])
    (prompt, pc), = hub.asked
    assert pc == to and f"[{lost} 자리 {to or '관제소'}]" in prompt


@pytest.mark.parametrize("far", [True, False])
def test_a_merge_repair_does_not_start_beside_another_launch(scene, conn, lost, two, monkeypatch, tmp_path, far):  # noqa: F811
    """가드를 함께 지난 수리와 다른 띄우기 — 먼저 선 것이 있으면 수리는 보류 줄을 남기고, 그 줄은 tick 이 줍는 꼴이다.
    다른 PC 가 없으면 알림은 없다: 이 이슈의 세션이 방금 떴다(이슈 #20910)."""
    import merge_worker
    iid, ran, notes = new(conn), [], []
    row = {"id": 7, "issue_id": iid, "branch": "b7", "repo": "proj", "pc": ""}
    monkeypatch.setattr(sessguard, "has_far", lambda *a: far)
    monkeypatch.setattr(merge_worker, "_spec", lambda r: {"path": str(tmp_path)})
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a, **k: str(tmp_path))
    monkeypatch.setattr(merge_worker.mergehome, "base_here", lambda key: ("", ""))
    monkeypatch.setattr(merge_worker, "repair_prompt", lambda *a, **k: "고쳐라")
    monkeypatch.setattr(merge_worker, "repair_display", lambda r: "수리")
    monkeypatch.setattr(merge_worker, "_notify", lambda r, title, body, **k: notes.append(body))

    def cleared(c, n, **k):
        launch_row(n, "started")            # 가드의 답과 띄우기 사이에 다른 자리가 띄웠다
        return True, ""
    monkeypatch.setattr(sessguard, "clear_for_launch", cleared)
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **k: ran.append(1) or ("n", 1, "여기까지"))
    merge_worker.launch_repair(row, "conflict", "충돌")
    held = [m for x in tracker.logs(conn, iid) if (m := merge_worker._HELD_RE.match(x["text"]))]
    assert (ran, len(held), len(notes)) == ([], 1, 1 if far else 0), notes
