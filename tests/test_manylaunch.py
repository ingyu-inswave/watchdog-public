"""여럿 띄우기 `manylaunch`(이슈 #20897 판 2, 설계 4.5) — 몇이 지금 뜨나, 나머지는 누가 띄우나, 둘이 되지 않나.

`start` 의 시험은 진짜 `issues.launch_new` 를 태우고 `dispatch.run_claude` 만 대역이다. 선점한 이슈를 발사가 「이미 누가
잡았다」로 읽는지는 대역으로는 알 수 없다."""
import pytest

import batch
import dispatch
import issues
import launchgate
import manylaunch
import preflight
import sessguard
import team_fixture
import tracker
from manylaunch import Seats

WEB = ("web", "새 이슈 판")


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    tracker.set_src(*WEB)
    yield
    tracker.clear_src()


class Runs:
    """`run_claude` 대역 — 뜬 차례(`ids`), 번호마다의 (rc, 출력)이나 예외(`bad`), 뜨는 순간에 부를 것(`during`)."""
    def __init__(self):
        self.ids, self.bad, self.during = [], {}, None

    def __call__(self, prompt, seq, *a, issue_id=None, **k):
        self.ids.append(issue_id)
        if self.during:
            self.during(issue_id)
        got = self.bad.get(issue_id, (0, f"backgrounded · {len(self.ids):08x} · x"))
        if isinstance(got, Exception):
            raise got
        return (f"lbl-{seq}", *got)


@pytest.fixture
def runs(monkeypatch):
    r = Runs()
    monkeypatch.setattr(dispatch, "run_claude", r)
    return r


def _issue(conn, n=1, tags="repo:edge", **kw):
    return tracker.create(conn, f"할 일 {n}", size="S", tags=tags, **kw)


def _many(conn, n, **kw):
    return [_issue(conn, i, **kw) for i in range(n)]


def _face(conn, iid):
    row = tracker.get(conn, iid)
    return row["state"], row["owner"]


def _start(conn, iids, first=None):
    told = []
    manylaunch.start(conn, iids, len(iids) if first is None else first, lambda *a: told.append(a))
    return told


def _words(told):
    return {iid: word for iid, word, _why in told}


def _queue(conn):
    return [r["id"] for r in tracker.launch_queue(conn, limit=None)]


# ── 잡아 두고 띄우다 죽었다 ────────────────────────────────────────────────

def _claim(conn, n=1):
    """잡아 두고(진행, 담당 클로드) 세션 없이 죽은 이슈들."""
    iids = _many(conn, n)
    for iid in iids:
        tracker.update(conn, iid, state="doing", owner="claude")
    return iids


def _again(conn, iids, mine):
    told, took = [], []
    manylaunch.start(conn, iids, len(iids), lambda *a: told.append(a), took=took.append, mine=mine)
    return told, took


def _ledger(conn, iid, state):
    conn.execute("INSERT INTO work (kind, state, payload, issue_id, created, updated, executor_id) VALUES ('launch', ?, '{}', ?, '2027-01-02T09:00:00',"
                 " '2027-01-02T09:00:00', 'local')", (state, iid))
    conn.commit()


@pytest.mark.parametrize("n", [1, 2])
def test_띄우기_앞에서_죽은_것은_제_것일_때만_다시_띄운다(conn, runs, n):
    iids = _claim(conn, n)
    told, took = _again(conn, iids, ())
    assert told == [(iid, "fail", manylaunch.TAKEN) for iid in iids] and runs.ids == took == []
    told, took = _again(conn, iids, set(iids))
    assert _words(told) == dict.fromkeys(iids, "live") and runs.ids == took == iids
    assert _words(_again(conn, iids, set(iids))[0]) == dict.fromkeys(iids, "live") and runs.ids == iids


@pytest.mark.parametrize("claimed", [False, True])
def test_형편을_보는_사이_다른_데서_뜬_것은_또_안_띄운다(conn, runs, monkeypatch, claimed):
    """새 이슈 창이 만들고 띄우는 이슈를 묶음도 제 건으로 안다."""
    iid, = _claim(conn) if claimed else _many(conn, 1)
    real = manylaunch._ready

    def ready(*a):
        got = real(*a)
        assert issues.launch_new(conn, iid).launched
        return got
    monkeypatch.setattr(manylaunch, "_ready", ready)
    assert _words(_again(conn, [iid], {iid} if claimed else ())[0]) == {iid: "live"} and runs.ids == [iid]


@pytest.mark.parametrize("state, again", [("started", False), ("uncertain", False), ("done", False), ("refused", True), ("failed", True)])
def test_띄우라고_했는지는_일_표가_말한다(conn, runs, state, again):
    iid, = _claim(conn)
    _ledger(conn, iid, state)
    told, _took = _again(conn, [iid], {iid})
    assert told == [(iid, "live", "") if again else (iid, "fail", manylaunch.UNKNOWN)] and bool(runs.ids) is again


@pytest.mark.parametrize("rows, again", [([{"name": "#{} 1회 할 일", "bg": "aaaaaaaa"}], False), ([{"name": "#{}9 1회 할 일", "bg": "aaaaaaaa"}], True), (None, False)])
def test_일_표를_못_적고_뜬_세션은_이름으로_본다(conn, runs, monkeypatch, rows, again):
    iid, = _claim(conn)

    def registry(*a, **k):
        if rows is None:
            raise sessguard.RegistryError("x")
        return [{**r, "name": r["name"].format(iid), "sid": "", "pid": 0, "kind": "bg"} for r in rows]
    real = manylaunch._dead
    monkeypatch.setattr(sessguard, "registry_rows", registry)
    assert real(conn, iid) is again


# ── split ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("state, free, n, first, want", [
    ("ok", 3, 7, 7, (3, 4, 0)),
    ("ok", 10, 3, 3, (3, 0, 0)),
    ("ok", 0, 2, 2, (0, 2, 0)),
    ("stop", 2, 5, 5, (2, 3, 0)),
    ("off", 0, 5, 5, (0, 0, 5)),
    ("unknown", None, 5, 5, (0, 5, 0)),
    ("acct", 0, 5, 5, (0, 5, 0)),
    ("slot", 0, 5, 5, (0, 5, 0)),
    ("acct", 0, 1, 1, (1, 0, 0)),
    ("off", 0, 1, 1, (1, 0, 0)),
    ("ok", 0, 1, 7, (0, 1, 0)),            # 안 된 하나만 다시 — 처음이 여럿이면 앞줄을 앞지르지 않는다
])
def test_split(state, free, n, first, want):
    assert manylaunch.split(Seats(state, free, ""), n, first) == want


# ── seats ──────────────────────────────────────────────────────────────────

def test_seats_빈자리는_상한에서_산_것과_앞줄을_뺀_수다(conn):
    tracker.setting_set(conn, "launch.queue_cap", "3")
    assert manylaunch.seats(conn, 0) == Seats("ok", 3, "")
    _many(conn, 2, owner="claude")
    assert manylaunch.seats(conn, 0).free == 1
    assert manylaunch.seats(conn, 1).free == 0
    assert manylaunch.seats(conn, 9).free == 0


def test_seats_띄울_것_자신은_앞줄로_안_센다(conn):
    tracker.setting_set(conn, "launch.queue_cap", "3")
    mine = _many(conn, 2, owner="claude")
    assert manylaunch.seats(conn, 0, but=mine).free == 3


def test_seats_단계가_낮거나_멈춤이어도_사람_손은_기준만큼이다(conn):
    tracker.setting_set(conn, "launch.queue_cap", "3")
    tracker.setting_set(conn, "launch.pace", "low")
    assert manylaunch.seats(conn, 0) == Seats("ok", 3, "")
    tracker.setting_set(conn, "launch.pace", "stop")
    assert manylaunch.seats(conn, 1) == Seats("stop", 2, "")


def test_seats_꺼졌거나_모른다(conn, monkeypatch):
    assert manylaunch.seats(conn, None) == Seats("unknown", None, "")
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda c: None)
    assert manylaunch.seats(conn).state == "unknown"
    tracker.setting_set(conn, "launch.queue_cap", "0")
    assert manylaunch.seats(conn, None) == Seats("off", 0, "")


def test_seats_계정_여유와_API_자리(conn, monkeypatch):
    monkeypatch.setattr(launchgate, "acct_block", lambda c, by, **k: f"{launchgate.ACCT_HEAD}(a 주간 98%, 기준 97%)")
    monkeypatch.setattr(launchgate, "room_state", lambda c, **k: launchgate.Room("full", 98, "a", 97, "2027-01-04T09:00:00"))
    assert manylaunch.seats(conn, 0) == Seats("acct", 0, "2027-01-04T09:00:00")
    monkeypatch.setattr(launchgate, "acct_block", lambda c, by, **k: launchgate.driver.FULL_HEAD)
    assert manylaunch.seats(conn, 0) == Seats("slot", 0, "")


# ── start ──────────────────────────────────────────────────────────────────

def test_자리만큼_뜨고_나머지는_대기열에_선다(conn, runs):
    tracker.setting_set(conn, "launch.queue_cap", "2")
    ids = _many(conn, 4)
    told = _start(conn, ids)
    assert runs.ids == ids[:2]
    assert told == [(ids[0], "live", ""), (ids[1], "live", ""), (ids[2], "wait", ""), (ids[3], "wait", "")]
    assert [_face(conn, i) for i in ids] == [("doing", "claude")] * 2 + [("open", "claude")] * 2
    assert _queue(conn) == ids[2:]


def test_선점한_이슈도_뜨고_뜨는_사이_tick_은_못_집는다(conn, runs):
    """(a)·(b) — 발사가 도는 순간 진짜 tick 을 돌린다."""
    ids, seen = _many(conn, 2), []

    def tick(iid):
        runs.during = None
        seen.append((iid, _face(conn, iid), _queue(conn), batch.fill_launch_queue()))
    runs.during = tick
    told = _start(conn, ids)
    assert seen == [(ids[0], ("doing", "claude"), [], (0, ""))]
    assert runs.ids == ids and _words(told) == {i: "live" for i in ids}
    assert all(len(tracker.sessions_for(conn, i)) == 1 for i in ids)


def test_둘째가_지면_거기서_멈추고_남은_것은_대기열에_선다(conn, runs):
    ids = _many(conn, 3) + [_issue(conn, 9)]
    runs.bad[ids[1]] = (1, "ssh 가 끊겼다")
    tracker.setting_set(conn, "launch.queue_cap", "4")
    told = _start(conn, ids)
    assert runs.ids == ids[:2]
    assert _words(told) == {ids[0]: "live", ids[1]: "fail", ids[2]: "wait", ids[3]: "wait"}
    assert told[1][2]                                                   # 왜 졌는지 말한다
    assert [_face(conn, i) for i in ids[1:]] == [("open", "claude")] * 3


def test_진_이슈는_열림으로_돌아가_다음_tick_이_띄운다(conn, runs):
    """(c)"""
    ids = _many(conn, 2)
    runs.bad[ids[0]] = (1, "ssh 가 끊겼다")
    _start(conn, ids)
    row = tracker.get(conn, ids[0])
    assert (row["state"], row["owner"], row["started_at"]) == ("open", "claude", None)
    runs.bad.clear()
    runs.ids.clear()
    assert batch.fill_launch_queue()[0] == 2
    assert sorted(runs.ids) == sorted(ids)


@pytest.mark.parametrize("bad", [(0, "번호 없는 출력"), TimeoutError("20초")])
def test_떴는지_모르면_진행으로_두어_tick_이_또_띄우지_않는다(conn, runs, bad):
    ids = _many(conn, 2)
    runs.bad[ids[0]] = bad
    told = _start(conn, ids)
    assert _words(told) == {ids[0]: "fail", ids[1]: "wait"}
    assert _face(conn, ids[0]) == ("doing", "claude") and ids[0] not in _queue(conn)


def test_발사가_예외로_끝나도_풀고_다음을_세운다(conn, monkeypatch):
    ids = _many(conn, 2)

    def boom(conn, iid, **k):
        raise RuntimeError("녹음 글이 섞일 수 있다")
    monkeypatch.setattr(issues, "launch_new", boom)
    told = _start(conn, ids)
    assert _words(told) == {ids[0]: "fail", ids[1]: "wait"}
    assert "RuntimeError" in told[0][2] and "녹음" not in told[0][2]
    assert _face(conn, ids[0]) == ("open", "claude")


def test_API_자리를_기다리면_실패가_아니다(conn, monkeypatch):
    ids = _many(conn, 2)
    monkeypatch.setattr(issues, "launch_new", lambda conn, iid, **k: issues.NewLaunch(False, "/", "자리가 나면", waiting=True))
    told = _start(conn, ids)
    assert told == [(ids[0], "wait", "자리가 나면"), (ids[1], "wait", "")]
    assert _face(conn, ids[0]) == ("open", "claude")


def test_하나면_형편을_안_보고_그냥_띄운다(conn, runs, monkeypatch):
    monkeypatch.setattr(manylaunch, "seats", lambda *a, **k: pytest.fail("한 건은 형편을 안 본다"))
    iid = _issue(conn)
    assert _start(conn, [iid]) == [(iid, "live", "")]
    assert runs.ids == [iid]


def test_저장소가_없으면_담당을_비우고_안_띄운다(conn, runs):
    bare, ok = _issue(conn, 1, tags="", owner="claude"), _issue(conn, 2)
    told = _start(conn, [bare, ok])
    assert _words(told) == {bare: "norepo", ok: "live"}
    assert _face(conn, bare) == ("open", "") and bare not in _queue(conn)
    assert runs.ids == [ok]


@pytest.mark.parametrize("state, word, face", [("off", "none", ("open", "")), ("acct", "acct", ("open", "claude")),
                                                ("slot", "wait", ("open", "claude")), ("unknown", "wait", ("open", "claude"))])
def test_못_뜨는_형편이면_아무것도_안_띄운다(conn, runs, monkeypatch, state, word, face):
    monkeypatch.setattr(manylaunch, "seats", lambda *a, **k: Seats(state, 0, ""))
    ids = _many(conn, 2)
    assert _words(_start(conn, ids)) == {i: word for i in ids}
    assert [_face(conn, i) for i in ids] == [face] * 2 and runs.ids == []


def test_멈춤이면_나머지는_단계를_풀_때까지다(conn, runs):
    tracker.setting_set(conn, "launch.queue_cap", "1")
    tracker.setting_set(conn, "launch.pace", "stop")
    ids = _many(conn, 2)
    assert _words(_start(conn, ids)) == {ids[0]: "live", ids[1]: "stop"}


def test_이미_뜬_것은_다시_안_띄우고_자리도_안_쓴다(conn, runs):
    ids = _many(conn, 2)
    assert _words(_start(conn, ids[:1])) == {ids[0]: "live"}
    runs.ids.clear()
    assert _words(_start(conn, ids, first=2)) == {ids[0]: "live", ids[1]: "live"}
    assert runs.ids == ids[1:]


def test_대기열이_안_받는_이슈를_기다린다고_말하지_않는다(conn, runs):
    tracker.setting_set(conn, "launch.queue_cap", "1")
    ids = [_issue(conn, 1), _issue(conn, 2, tags=f"repo:edge,{tracker.NO_LAUNCH_TAG}")]
    told = _start(conn, ids)
    assert told[1][:2] == (ids[1], "none") and told[1][2]


def test_팀_이슈는_담당이_내가_된다(conn, runs, monkeypatch):
    team_fixture.joined(conn)
    monkeypatch.setattr(tracker, "team_auto_here", lambda c, iid: True)
    ids = [150, 151]
    for iid in ids:
        team_fixture.team_issue(conn, iid, size="S", tags="repo:edge", assignee="")
    tracker.setting_set(conn, "launch.queue_cap", "1")
    assert _words(_start(conn, ids)) == {150: "live", 151: "wait"}
    assert [tracker.get(conn, i)["assignee"] for i in ids] == ["alice", "alice"]
    assert _queue(conn) == [151]
