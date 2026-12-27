"""다른 PC 의 이슈별 CPU(이슈 #20676 판 6) — 화면은 창구를 안 기다리고, 못 읽은 PC 의 이슈는 「모름」이다."""
import os
import threading

import pytest

import farside
import issueload as il
import sessguard
import tracker
from test_mirror_screens import LOST, NEAR, Link, scene  # noqa: F401


def base():
    return {"state": "ready", "at": 1, "issues": {}, "low": []}


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def far(monkeypatch):
    asked, clock = [], Clock()

    def ask(pc):
        asked.append(pc)
        if isinstance(far.answer, Exception):
            raise far.answer
        return far.answer

    class Now(threading.Thread):
        def start(self):
            self.run()
    far = il.Far(ask, clock)
    far.asked, far.clock = asked, clock
    monkeypatch.setattr(il.threading, "Thread", Now)
    return far


def test_far_sessions_become_their_issue_and_lost_pc_is_unknown(scene, far):  # noqa: F811
    near, lost = scene.issue("near", NEAR, "가까운", pc="w1"), scene.issue("lost", LOST, "먼", pc="w2")
    scene.far()
    Link("w1")
    far.answer = {"state": "ready", "issues": {f"s:{NEAR[:8]}": {"cpu": 1.5, "gate": 0.0, "n": 3}, str(near): {"cpu": 0.5, "gate": 0.5, "n": 1},
                                               "s:ffffffff": {"cpu": 9.0, "gate": 0.0, "n": 1}}}
    far.add(base(), il.Attr())
    here = {**base(), "issues": {str(near): {"cpu": 0.4, "gate": 0.0, "n": 1}}}
    got = far.add(here, il.Attr())
    assert got["issues"] == {str(near): {"cpu": 2.4, "gate": 0.5, "n": 5, "pcs": {"w1": 2.0}}} and got["unknown"] == {str(lost): "w2"}
    assert far.asked == ["w1"]


def test_silent_window_turns_unknown_after_the_last_value_is_old(scene, far):  # noqa: F811
    near = scene.issue("near", NEAR, "가까운", pc="w1")
    scene.far()
    Link("w1")
    far.answer = {"state": "ready", "issues": {f"s:{NEAR[:8]}": {"cpu": 1.5, "gate": 0.0, "n": 3}}}
    far.view("w1")
    far.answer = farside.Away("끊겼다")
    for _ in range(4):
        far.clock.now += 5
        assert far.add(base(), il.Attr())["issues"][str(near)]["cpu"] == 1.5
    far.clock.now += 5
    got = far.add(base(), il.Attr())
    assert got["issues"] == {} and got["unknown"] == {str(near): "w1"}
    assert len(far.asked) == 6


def test_old_value_is_not_shown_again_when_the_list_reopens(scene, far):  # noqa: F811
    """목록을 닫았다 한참 뒤에 열면 첫 답이 오기 전까지는 재는 중이다 — 옛 값도 「모름」도 아니다."""
    scene.issue("near", NEAR, "가까운", pc="w1")
    scene.far()
    Link("w1")
    far.answer = {"state": "ready", "issues": {f"s:{NEAR[:8]}": {"cpu": 1.5, "gate": 0.0, "n": 3}}}
    far.view("w1")
    assert far.view("w1")[0] is far.answer
    far.answer = farside.Away("끊겼다")
    far.clock.now += 3600
    got = far.add(base(), il.Attr())
    assert got["issues"] == {} and got["unknown"] == {}
    far.clock.now += 5
    assert far.add(base(), il.Attr())["issues"] == {}


def test_pc_whose_live_list_was_never_read_is_unknown_by_the_session_records(scene, far, monkeypatch):  # noqa: F811
    """산 목록이 깨졌거나 거울을 못 훑어도 빈칸이 아니라 「모름」이다."""
    import mirror
    lost = scene.issue("lost", LOST, "먼", pc="w2")
    _w1, w2 = scene.far()
    os.unlink(os.path.join(mirror.root(), "w2", "live.json"))
    assert mirror.live("w2").rows is None
    assert far.add(base(), il.Attr())["unknown"] == {str(lost): "w2"}

    def broken():
        raise mirror.Unreadable(5, "입출력 오류", "mirror")
    monkeypatch.setattr(mirror, "pcs", broken)
    assert far.add(base(), il.Attr())["unknown"] == {str(lost): "w2"}
    tracker.update(scene.conn, lost, state="done")
    scene.conn.execute("UPDATE issue SET done_at='2020-01-01T00:00:00' WHERE id=?", (lost,))
    scene.conn.commit()
    monkeypatch.setattr(sessguard, "_MAYBE", {})
    assert far.add(base(), il.Attr())["unknown"] == {}              # 오래전에 닫힌 이슈는 모름이 아니다


def test_one_pc_answer_is_untouched(scene, far):  # noqa: F811
    got = base()
    assert far.add(got) is got and "unknown" not in got and far.asked == []


def test_worker_groups_by_session_without_a_database(monkeypatch):
    import boxstat
    import tracker
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 열었다"))
    monkeypatch.setattr(boxstat, "start_thread", lambda: None)
    monkeypatch.setattr(il, "read_proc", lambda root, pid: ({"CLAUDE_JOB_DIR": "/srv/jobs/12345678"}, "", "sh", True, "sh", ""))
    row = boxstat.Proc(*[{"pid": 7, "start": 1, "cpu": 150.0, "rss": 1}.get(f, "sh") for f in boxstat.Proc._fields])

    class S:
        def procs_wanted(self):
            self.asked = True

        def view(self):
            return {"procs": {"state": "ready"}}

        def proc_table(self):
            return {"at": 1, "rows": (row,)}
    s = S()
    assert il.far_reply(s)["issues"] == {"s:12345678": {"cpu": 1.5, "gate": 0.0, "n": 1}} and s.asked


def test_a_worktree_and_a_session_on_one_worker_are_told_together(monkeypatch):
    """번호와 `s:<id8>` 이 한 답에 섞인다 — 차례를 못 정해 지면 그 PC 의 이슈가 모두 「모름」이 된다."""
    monkeypatch.setattr(il, "by_issue", lambda *_a: {"s:12345678": {"cpu": 1.0}, 7: {"cpu": 2.0}, 3: {"cpu": 0.5}})

    class S:
        view = staticmethod(lambda: {"procs": {"state": "ready"}})
        proc_table = staticmethod(lambda: {"at": 1, "rows": ()})
        procs_wanted = staticmethod(lambda: None)
    assert list(il.far_reply(S())["issues"]) == ["3", "7", "s:12345678"]
    assert farside.VERBS["load"].keys == ()
