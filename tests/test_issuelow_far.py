"""다른 PC 의 이슈를 낮추고 되돌린다(이슈 #20676 판 6) — 들은 것만 기록에 남고, 닿지 않으면 줄이 잠긴다. 관제소 쪽은 진짜 거울과 가짜 `errand.call`,
작업자 쪽은 `test_issuelow` 의 가짜 /proc 과 cgroup 이다."""
import pytest

import errand
import flow_view
import issuelow as lo
import issues
import tracker
from test_issuelow import BASE, World, _stat
from test_mirror_screens import FREE, LOST, NEAR, Link, scene  # noqa: F401

MOVED = {"ok": True, "moved": 2, "skipped": 0, "msg": "프로세스 2개를 낮은 CPU 칸으로 옮겼다"}
SECOND = "ffffffff-1111-4222-8333-944455556666"


@pytest.fixture
def sent(monkeypatch):
    got = []

    def call(pc, name, args, **_kw):
        got.append((pc, args["op"], args["n"], args["sids"]))
        if isinstance(call.answer, Exception):
            raise call.answer
        return call.answer
    call.answer = dict(MOVED)
    monkeypatch.setattr(errand, "call", call)
    monkeypatch.setattr(lo, "_LATER", {})
    return got, call


def logs(conn, iid):
    return [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,)) if r["text"].startswith(("[낮추기]", "[되돌리기]"))]


def test_far_issue_is_lowered_on_its_pc_and_only_heard_work_is_logged(scene, sent):  # noqa: F811
    got, call = sent
    n = scene.issue("near", NEAR, "가까운 이슈", pc="w1")
    scene.far()
    Link("w1")
    assert issues.handle_lower(n, {"back": ["flow"]})[0] == 200
    assert got == [("w1", "lower", n, [NEAR[:8]])] and lo.lowered() == set() and lo.far_lowered() == {n: ["w1"]}
    assert logs(scene.conn, n) == [f"[낮추기] w1: {MOVED['msg']}"]
    call.answer = errand.Refused("refused", "w1: 이 머신에서는 낮출 수 없다")
    code, body, _loc = issues.handle_restore(n, {})
    assert code == 400 and "이 머신에서는 낮출 수 없다" in body and "스스로 다시 되돌린다" in body and lo.far_lowered() == {n: ["w1"]} and len(logs(scene.conn, n)) == 1
    call.answer = dict(MOVED, msg="되돌렸다")
    assert issues.handle_restore(n, {})[0] == 200 and lo.far_lowered() == {}
    assert logs(scene.conn, n)[-1] == "[되돌리기] w1: 되돌렸다"


def test_unreachable_pc_is_not_asked_nothing_is_logged_and_the_line_is_locked(scene, sent):  # noqa: F811
    n = scene.issue("lost", LOST, "먼 이슈", pc="w2")
    scene.far()
    code, body, _loc = issues.handle_lower(n, {})
    assert code == 400 and "w2 가" in body and sent[0] == [] and logs(scene.conn, n) == [] and lo.far_lowered() == {}
    row = {"iid": n, "issue": {"state": "doing"}, "free": False, "session": {"live": True}, "pc": "w2"}
    for r, key in ((row, "lower"), (dict(row, low=True, low_pcs=["w2"]), "restore")):
        (k, html), = flow_view._low_lines(r, n, "doing", "t", "")
        assert k == key and "disabled" in html and "w2 가 3분째 닿지 않는다" in html and "<form" not in html
    (k, html), = flow_view._low_lines(dict(row, session={"live": False}, sess_n=1), n, "doing", "t", "")
    assert k == "lower" and "<form" in html and "disabled" not in html           # 끝난 세션의 PC 는 막지 않는다


def test_unknown_answer_is_not_logged_as_done_but_can_be_undone(scene, sent):  # noqa: F811
    got, call = sent
    n = scene.issue("near", NEAR, "가까운 이슈", pc="w1")
    scene.far()
    Link("w1")
    call.answer = errand.Unsure("issue_low", 20, "끊겼다")
    code, body, _loc = issues.handle_lower(n, {})
    assert code == 400 and "됐는지 모른다" in body and "낮췄는지 모른다" in body and "아무것도 바꾸지 않았다" not in body
    assert logs(scene.conn, n) == ["[낮추기] w1: 보냈는데 됐는지 모른다"]
    assert lo.far_lowered() == {n: ["w1"]}
    call.answer = dict(MOVED)
    lo.far_keep()
    lo.far_keep()
    assert len(got) == 2 and "maybe" not in lo.far_load()["w1"][str(n)]
    assert logs(scene.conn, n)[1:] == [f"[낮추기] w1: {MOVED['msg']}"]


def test_unknown_lowering_the_pc_later_refuses_is_settled_as_not_lowered(scene, sent):  # noqa: F811
    got, call = sent
    n = scene.issue("near", NEAR, "가까운 이슈", pc="w1")
    scene.far()
    Link("w1")
    lo._far_note("w1", n, {"at": "", "sids": [NEAR[:8]], "maybe": True})
    call.answer = errand.Refused("busy", "w1: 바쁘다")          # 이번 부탁만 거절됐다 — 앞의 것은 여전히 모른다
    lo.far_keep()
    assert lo.far_lowered() == {n: ["w1"]} and logs(scene.conn, n) == []
    call.answer = {"ok": False, "moved": 0, "skipped": 0, "msg": lo.NO_SYSTEMD}
    lo.far_keep()
    assert len(got) == 1                       # 안 들어준 PC 는 `FAR_RETRY_S` 뒤에 다시 묻는다
    lo._LATER.clear()
    lo.far_keep()
    assert lo.far_lowered() == {} and logs(scene.conn, n) == [f"[낮추기] 낮추지 못한 곳 — w1: {lo.NO_SYSTEMD}"]


def test_log_keeps_not_lowered_and_unknown_apart():
    said = [(True, "관제소 PC: 셋"), (False, "w2: 닿지 않는다"), (None, "w1: 모른다")]
    assert lo._said("lower", said) == "관제소 PC: 셋 · 낮추지 못한 곳 — w2: 닿지 않는다 · 됐는지 모르는 곳 — w1: 모른다"
    assert lo._said("restore", said[::2]) == "관제소 PC: 셋 · 됐는지 모르는 곳 — w1: 모른다"
    assert [lo._said("lower", [x]) for x in said] == [t for _ok, t in said]


def test_split_issue_asks_every_pc_and_names_the_one_that_did_not_hear(scene, sent, monkeypatch):  # noqa: F811
    monkeypatch.setattr(lo, "lower", lambda n: dict(MOVED, msg="셋"))
    n = scene.issue("near", NEAR, "나뉜 이슈", pc="w1")
    tracker.add_session(scene.conn, n, "둘째", claude_sid=SECOND, bg_id=SECOND[:8])
    scene.here(SECOND, pid=12)
    scene.far()
    assert issues.handle_lower(n, {})[0] == 200
    said, = logs(scene.conn, n)
    assert said.startswith("[낮추기] 관제소 PC: 셋 · 낮추지 못한 곳 — w1") and sent[0] == []


def test_keeper_restores_a_closed_issue_and_lowers_a_new_session(scene, sent):  # noqa: F811
    got, _call = sent
    n = scene.issue("near", NEAR, "가까운 이슈", pc="w1")
    scene.far()
    Link("w1")
    tracker.add_session(scene.conn, n, "끝난 세션", claude_sid="99999999", bg_id="99999999", pc="w1")
    lo._far_note("w1", n, {"at": "", "sids": ["99999999"]})
    lo.far_keep()
    assert got[-1] == ("w1", "lower", n, ["99999999", NEAR[:8]])
    lo.far_keep()
    assert len(got) == 1
    lo.far_keep(issue_state=lambda _n: "done")
    assert got[-1][:3] == ("w1", "restore", n) and lo.far_lowered() == {} and "이슈가 닫혀" in logs(scene.conn, n)[-1]


@pytest.fixture
def local(monkeypatch):
    """이 PC 의 낮추기 — cgroup 없이 상태 파일만 쓴다."""
    def low(n):
        lo.save({**lo.load(), str(n): {"at": "", "by": "user", "orig": {}}})
        return dict(MOVED, msg="여기")

    def back(n):
        lo.save({k: v for k, v in lo.load().items() if k != str(n)})
        return dict(MOVED, msg="여기 되돌렸다")
    monkeypatch.setattr(lo, "lower", low)
    monkeypatch.setattr(lo, "restore", back)


def test_session_started_later_on_another_pc_is_lowered_there(scene, sent, local):  # noqa: F811
    """관제소에서 낮춘 이슈의 다음 회차가 w1 에 뜬 때 — 거기서도 낮추고 한 번 적는다. 안 낮춘 이슈는 안 건드린다."""
    got, _call = sent
    n = tracker.create(scene.conn, "아직 안 뜬 이슈", size="M")
    tracker.update(scene.conn, n, state="doing")
    scene.far()
    Link("w1")
    assert issues.handle_lower(n, {})[0] == 200 and got == [] and lo.lowered() == {n}
    lo.far_keep()
    assert got == []
    tracker.add_session(scene.conn, n, "다음 회차", claude_sid=NEAR, bg_id=NEAR[:8], pc="w1")
    tracker.create(scene.conn, "안 낮춘 이슈", size="M")
    lo.far_keep()
    lo.far_keep()
    assert got == [("w1", "lower", n, [NEAR[:8]])] and logs(scene.conn, n)[1:] == [f"[낮추기] w1: {MOVED['msg']}"]
    assert issues.handle_restore(n, {})[0] == 200 and lo.lowered() == set() and lo.far_lowered() == {}
    lo.far_keep()
    assert len(got) == 2                        # 되돌린 뒤에는 산 세션이 있어도 다시 안 낮춘다


def test_session_started_later_here_is_lowered_here(scene, sent, local):  # noqa: F811
    n = scene.issue("near", NEAR, "가까운 이슈", pc="w1")
    scene.far()
    Link("w1")
    assert issues.handle_lower(n, {})[0] == 200 and lo.lowered() == set()
    tracker.add_session(scene.conn, n, "다음 회차", claude_sid=SECOND, bg_id=SECOND[:8])
    scene.here(SECOND, pid=12)
    lo.far_keep()
    lo.far_keep()
    assert lo.lowered() == {n} and logs(scene.conn, n)[1:] == ["[낮추기] 관제소 PC: 여기"] and len(sent[0]) == 1


def test_pc_that_will_not_lower_a_later_session_is_logged_once(scene, sent, local):  # noqa: F811
    got, call = sent
    n = scene.issue("near", NEAR, "가까운 이슈", pc="w1")
    scene.far()
    Link("w1")
    lo.lower(n)
    call.answer = {"ok": False, "moved": 0, "skipped": 0, "msg": lo.NO_SYSTEMD}
    for _ in range(3):
        lo.far_keep()
        lo._LATER.update(dict.fromkeys(lo._LATER, 0))
    assert len(got) == 3 and logs(scene.conn, n) == [f"[낮추기] 낮추지 못한 곳 — w1: {lo.NO_SYSTEMD}"] and lo.far_lowered() == {}


def test_restore_the_pc_did_not_hear_is_sent_again_and_never_lowered(scene, sent, local):  # noqa: F811
    got, call = sent
    n = scene.issue("near", NEAR, "가까운 이슈", pc="w1")
    scene.far()
    Link("w1")
    lo.lower(n)
    lo._far_note("w1", n, {"at": "", "sids": [], "maybe": True})
    call.answer = errand.Unsure("issue_low", 20, "끊겼다")
    assert issues.handle_restore(n, {})[0] == 200 and lo.far_lowered() == {n: ["w1"]}
    call.answer = dict(MOVED, msg="되돌렸다")
    lo.far_keep()
    lo.far_keep()
    assert [op for _pc, op, _n, _sids in got] == ["restore", "restore"] and lo.far_lowered() == {} and lo.lowered() == set()
    assert logs(scene.conn, n) == ["[되돌리기] 관제소 PC: 여기 되돌렸다 · 됐는지 모르는 곳 — w1: 보냈는데 됐는지 모른다", "[되돌리기] w1: 되돌렸다"]


def test_an_issue_lowered_while_the_keeper_reads_states_is_not_restored(scene, sent):  # noqa: F811
    """상태를 읽는 사이에 사람이 낮춘 이슈는 「지워진 이슈」가 아니다."""
    got, _call = sent
    n = scene.issue("near", NEAR, "가까운 이슈", pc="w1")
    scene.far()
    Link("w1")
    lo._far_note("w1", n, {"at": "", "sids": [NEAR[:8]]})

    def state_of(_k):
        lo._far_note("w1", n + 100, {"at": "", "sids": []})
        return "doing"
    lo.far_keep(issue_state=state_of)
    assert [g for g in got if g[1] == "restore"] == [] and set(lo.far_lowered()) == {n, n + 100}


def test_a_restore_that_is_never_heard_is_given_up_and_logged(scene, sent, local):  # noqa: F811
    got, call = sent
    n = scene.issue("near", NEAR, "가까운 이슈", pc="w1")
    scene.far()
    Link("w1")
    lo._far_note("w1", n, {"at": "", "sids": [], "restoring": True})
    call.answer = errand.Unsure("issue_low", 20, "끊겼다")
    for _ in range(lo.FAR_RESTORE_TRIES + 3):
        lo.far_keep()
        lo._LATER.update(dict.fromkeys(lo._LATER, 0))
    assert len(got) == lo.FAR_RESTORE_TRIES and lo.far_lowered() == {}
    assert len(logs(scene.conn, n)) == 1 and "그만 보낸다" in logs(scene.conn, n)[0]


def test_a_restore_the_pc_says_it_cannot_do_settles_an_unknown_lowering(scene, sent, local):  # noqa: F811
    _got, call = sent
    n = scene.issue("near", NEAR, "가까운 이슈", pc="w1")
    scene.far()
    Link("w1")
    lo._far_note("w1", n, {"at": "", "sids": [], "maybe": True})
    call.answer = {"ok": False, "moved": 0, "skipped": 0, "msg": lo.NO_SYSTEMD}
    lo.far_send("restore", n, "w1", [])
    assert lo.far_lowered() == {}


def test_the_far_keeper_thread_stands_only_when_there_is_another_pc(scene, monkeypatch):  # noqa: F811
    ran = []
    monkeypatch.setattr(lo, "_loop", lambda *rounds: ran.append(rounds))
    monkeypatch.setattr(lo, "_THREAD", None)
    monkeypatch.setattr(lo, "_FAR_THREAD", None)
    lo.start_thread().join(5)
    lo._far_up()
    assert ran == [(lo.keep_once, lo._far_up)] and lo._FAR_THREAD is None
    scene.far()
    lo._far_up()
    lo._FAR_THREAD.join(5)
    assert ran[-1] == (lo.far_keep,)


def test_one_pc_reads_no_far_file(scene, monkeypatch):  # noqa: F811
    monkeypatch.setattr(lo, "far_load", lambda: pytest.fail("읽었다"))
    assert lo.far_lowered() == {}
    lo.far_keep()


def test_worker_lowers_by_the_sids_it_was_told(tmp_path, monkeypatch):
    w = World(tmp_path)
    be = w.backend()
    envs = {10: {"CLAUDE_JOB_DIR": "/srv/jobs/aaaaaaaa"}, 11: {"CLAUDE_JOB_DIR": "/srv/jobs/bbbbbbbb"}}
    monkeypatch.setattr(lo.issueload, "read_proc", lambda root, pid: (envs.get(pid, {}), "", "sh", pid in envs, "sh", ""))
    monkeypatch.setattr(lo, "all_procs", lambda root="/proc": [(10, 110), (11, 111)])
    monkeypatch.setattr(lo, "own_line", lambda root="/proc", pid=None: {1})
    monkeypatch.setattr(lo, "_start", lambda root, pid: pid + 100)
    monkeypatch.setattr(lo, "_issue_state", lambda n: pytest.fail("작업자가 DB 를 물었다"))
    _stat(w.proc, 10, 110)
    _stat(w.proc, 11, 111)
    before = w.where(11)
    got = lo.far_do("lower", 7, ["aaaaaaaa"], backend=be)
    assert got["ok"] and got["moved"] == 1 and w.where(10) == f"{BASE}/wdlow.slice/wdlow-i7.scope" and w.where(11) == before
    assert lo.keep_far_once(backend=be) == {"moved": {}, "evicted": {}, "restored": []}
    assert lo.far_do("restore", 7, [], backend=be)["ok"] and lo.lowered() == set()


def test_errand_takes_only_an_operation_an_issue_and_session_numbers():
    check = errand.TABLE["issue_low"].check
    good = {"op": "lower", "n": 5, "sids": ["aaaaaaaa"]}
    assert check(good) is good
    for bad in ({"op": "kill"}, {"n": 0}, {"sids": ["../x"]}, {"sids": ["aaaaaaaa"] * 65}, {"cmd": "x"}):
        with pytest.raises(errand.Refused):
            check({**good, **bad})


def test_only_a_worker_child_keeps_the_lowered_issues(monkeypatch):
    """자기 다리의 자식은 콘솔과 한 상태 파일을 쓴다 — 거기서도 지키면 `sids` 가 없는 관제소의 칸을 남의 것으로 보고 푼다."""
    ran = []
    monkeypatch.setattr(lo, "_loop", lambda *rounds: ran.append(rounds))
    assert lo.start_far_thread("loopback") is None and ran == []
    lo.start_far_thread("w1").join(5)
    assert ran == [(lo.keep_far_once,)]


def test_only_sessions_whose_main_issue_it_is_are_lowered(scene, sent):  # noqa: F811
    """관제소 PC 의 매기기(`primary_issue`)와 같다 — 물려 둔 둘째 이슈를 낮춘다고 그 세션이 느려지지 않고, 제 이슈의 둘째 세션과 끝난 세션이 남긴
    프로세스는 낮춰진다."""
    got, _call = sent
    main, lost = scene.issue("near", NEAR, "주 이슈", pc="w1"), "99999999-1111-4222-8333-944455556666"
    other = tracker.create(scene.conn, "물린 이슈", size="M")
    tracker.attach_session(scene.conn, other, NEAR[:8], {"sid": NEAR, "created": "2026-12-25T00:00:00"}, pc="w1")
    scene.far()
    Link("w1")
    assert lo.far_spots(scene.conn, other) == {} and lo.far_spots(scene.conn, main) == {"w1": [NEAR[:8]]}
    for sid in (FREE, lost):
        tracker.add_session(scene.conn, main, "또 한 세션", claude_sid=sid, bg_id=sid[:8], pc="w1")
    assert issues.handle_lower(main, {})[0] == 200
    assert got == [("w1", "lower", main, sorted([NEAR[:8], FREE[:8], lost[:8]]))]


def test_live_sessions_are_told_before_ended_ones(scene, monkeypatch):  # noqa: F811
    monkeypatch.setattr(lo, "SIDS_MAX", 2)
    n = scene.issue("near", NEAR, "이슈", pc="w1")
    for bg in ("11111111", "22222222", "33333333", "다른-구동기"):
        tracker.add_session(scene.conn, n, "끝난 세션", claude_sid=bg, bg_id=bg, pc="w1")
    assert lo._told(scene.conn, n, [NEAR[:8]]) == ["33333333", NEAR[:8]]
