"""linestate — 원장과 PC 판에서 무거운 시험 줄의 모습을 읽는다(이슈 #2669). 원장은 시험이 임시 DB 에 심는다."""
import datetime
import json
import re
import sqlite3
import time
import types

import pytest

import config
import linepump
import linestate
import lineseat
import linewords
import merge_queue
import merge_worker
import pcrun
import pcs
import tracker
from test_linepump import KINDS, LG, LG_DOWN, NOW, TOWER, World, _pc

X1 = _pc("x1", takes=False, codes=("off",))


@pytest.fixture
def w(monkeypatch, tmp_path):
    for repo in ("demo", "two", "three"):
        spec = {**config.MERGE_REPOS["edge"], "path": str(tmp_path), "pcrun": {"kinds": KINDS}, "label": repo.title(), "gate_bundle": False}
        monkeypatch.setitem(config.MERGE_REPOS, repo, spec)
    monkeypatch.setitem(config.MERGE_REPOS, "pack", {**config.MERGE_REPOS["demo"], "gate_bundle": True})
    c = tracker.connect()
    yield World(c)
    c.close()


def read(w, now=NOW, board=(TOWER, LG)):
    return linestate.read(w.conn, now=now, board=list(board))


def sql(w, text, *args):
    w.conn.execute(text, args)
    w.conn.commit()


def issue(w, title):
    iid = w.conn.execute("INSERT INTO issue(title,created,updated) VALUES(?,'','')", (title,)).lastrowid
    w.conn.commit()
    return iid


def state(w, mr, value):
    sql(w, "UPDATE merge_request SET state=? WHERE id=?", value, mr)


def packed(w, n):
    """묶는 저장소의 기다리는 요청 `n` 개 — 브랜치가 저마다 다르다(같은 브랜치는 함께 안 묶인다)."""
    for i in range(n):
        _, mr = w.merge(repo="pack")
        sql(w, "UPDATE merge_request SET branch=? WHERE id=?", f"b{i}", mr)


def board_on(w, mr, front):
    """앞장 요청 `front` 의 게이트에 `mr` 을 태운다 — `merge_worker._board` 가 적는 글 그대로다."""
    assert tracker.merge_req_claim(w.conn, mr, f"처리 중 — 큐 {front} 과 한 묶음이다")


def lead(w, pc="lg", *, repo="demo", riders=0, now=NOW, **kw):
    """도는 앞장 하나와 태운 요청 `riders` 개 → `(앞 자리 id, [요청 번호…])`. 태운 요청의 자리는 `queued` 로 남는다."""
    seats = [w.merge(repo=repo, now=now, **kw) for _ in range(riders + 1)]
    rid = seats[0][0]
    pcs.run_update(w.conn, rid, now=now, pc=pc, state="running")
    state(w, seats[0][1], "running")
    for _, mr in seats[1:]:
        board_on(w, mr, seats[0][1])
    if riders:
        lineseat.note(w.conn, rid, "묶음 — 큐 " + merge_worker._queue_ids(mr for _, mr in seats[1:]), now=now)
    return rid, [mr for _, mr in seats]


def tie(w, front, issue_id=None, now=NOW):
    rid = w.attached(now=now)
    sql(w, "UPDATE pc_run SET rides=?, called=0, pc='', issue_id=? WHERE id=?", front, issue_id, rid)
    return rid


def test_the_line_shape(w):
    w.merge()
    L = read(w)
    assert (L["now"], L["halted"], L["stuck"], L["hot_wait"], L["bundle"], L["skip_ahead"]) == (NOW, 0, None, 1200, 4, True)
    assert L["after_merge"] == "batch"
    assert [p["name"] for p in L["pcs"]] == ["tower", "lg"] and linestate.LAST_OK["at"] == NOW
    (r,) = L["waiting"]
    assert (r["key"], r["no"], r["repo_label"], r["cls"], r["can"], r["cands"]) == ("ln-mq1", 1, "Demo", "merge", ["tower", "lg"], ["tower", "lg"])
    assert (r["reqs"], r["issue_ids"]) == ([{"id": 1, "issue_id": 1, "title": ""}], [1])


def test_riders_join_the_leader(w):
    lead(w, riders=2)
    L = read(w)
    assert [q["id"] for q in L["running"][0]["reqs"]] == [1, 2, 3] and L["waiting"] == []
    assert (L["running"][0]["key"], L["running"][0]["state"]) == ("ln-mq1", "run")
    assert linewords.who(L["running"][0]) == "Demo 머지 3건 함께"


def test_the_note_of_the_last_boarding_counts(w):
    rid, _ = lead(w, riders=2)
    lineseat.note(w.conn, rid, "묶음 — 큐 " + merge_worker._queue_ids([3]), now=NOW)
    lineseat.note(w.conn, rid, linepump.TOLD, now=NOW)
    assert [q["id"] for q in read(w)["running"][0]["reqs"]] == [1, 3]


def test_a_merged_rider_stays_while_the_leader_finishes(w):
    lead(w, riders=1)
    landed(w, 2, 1)
    L = read(w)
    assert [q["id"] for q in L["running"][0]["reqs"]] == [1, 2] and L["waiting"] == []


def landed(w, mr, front):
    """묶음이 올라가 `mr` 의 끝맺기가 끝났다 — `merge_worker._finish_bundle` 은 묶음의 앞장을 먼저 적는다."""
    tracker.merge_req_set_bundle(w.conn, mr, bundle=front)
    state(w, mr, "merged")


@pytest.mark.parametrize("now_is", ["running", "merged"])
def test_a_request_that_got_off_is_not_aboard_the_same_seat(w, now_is):
    """태운 채 PC 가 거절해 같은 자리로 돌아간 앞장에는 앞 판의 글이 남는다. 그새 내려 자리 없이 혼자 돌거나 머지된 요청은 함께 돌지 않는다."""
    rid, _ = lead(w, riders=1)
    lineseat.back(w.conn, rid, "lg needs(memory)", now=NOW)
    for mr in (1, 2):
        state(w, mr, "approved")
    sql(w, "DELETE FROM pc_run WHERE waiter='merge:2'")
    sql(w, "UPDATE pc_run SET pc='lg', called=? WHERE id=?", int(NOW), rid)
    assert "묶음 — 큐 2" in w.conn.execute("SELECT note FROM pc_run WHERE id=?", (rid,)).fetchone()[0]
    assert tracker.merge_req_claim(w.conn, 2, "처리 중")
    state(w, 2, now_is)
    (r,) = read(w)["running"]
    assert (r["state"], [q["id"] for q in r["reqs"]]) == ("called", [1])
    assert linewords.who(r) == "Demo 머지"


def test_the_worker_writes_what_aboard_reads(w, monkeypatch):
    """태운 요청의 글은 `merge_worker._board` 가 짓는다 — 그 글이 바뀌면 여기서 안다."""
    monkeypatch.setattr(merge_worker, "_pull", lambda r, wait: ("", ""))
    monkeypatch.setattr(merge_worker, "precheck", lambda r: ("", ""))
    monkeypatch.setattr(merge_worker, "_halt_reason", lambda conn, repo: "")
    packed(w, 2)
    rid = w.conn.execute("SELECT id FROM pc_run WHERE waiter='merge:1'").fetchone()[0]
    pcs.run_update(w.conn, rid, now=NOW, pc="lg", state="running")
    state(w, 1, "running")
    row = tracker.merge_req(w.conn, 1)
    seat = types.SimpleNamespace(rid=rid, riders=[])
    merge_worker._board(w.conn, row, "", seat)
    assert [r.row["id"] for r in seat.riders] == [2]
    assert [q["id"] for q in read(w)["running"][0]["reqs"]] == [1, 2]


def test_finishing_bundle_is_not_waiting(w):
    rid, _ = lead(w, riders=2)
    state(w, 1, "merged")
    lineseat.end(w.conn, rid, "done", now=NOW, rc=0)
    L = read(w)
    assert L["running"] == [] and L["waiting"] == []


def test_unbundled_request_keeps_its_place(w):
    lead(w, riders=2)
    w.merge()                                           # 요청 4 — approved
    assert [(r["key"], r["no"]) for r in read(w)["waiting"]] == [("ln-mq4", 1)]


def test_tied_session_adds_a_rider(w):
    front = w.running("lg")
    a, b = tie(w, front, issue_id=7), tie(w, front, issue_id=8)
    L = read(w)
    assert L["running"][0]["riders"] == 2 and all(r["id"] not in (a, b) for r in L["waiting"])
    assert L["running"][0]["issue_ids"] == [7, 8]
    assert set(L["running"][0]["titles"]) == {7, 8}
    assert linewords.issue_words(8, L)["work"] is True


def test_called_row_is_starting(w):
    rid, _ = w.merge()
    w.tick()
    L = read(w)
    r = L["running"][0]
    assert (r["id"], r["state"], r["called"], r["started"]) == (rid, "called", int(NOW), 0)
    assert L["waiting"] == []


def test_nameless_run_is_on_this_machine(w):
    w.running("")
    r = read(w)["running"][0]
    assert r["pc"] == "tower" and r["started"] == NOW


def test_pump_stopped_keeps_the_rows(w):
    w.merge(now=NOW - 400)
    w.merge(repo="two", now=NOW - 300)
    L = read(w)
    assert L["halted"] == NOW - 400 and len(L["waiting"]) == 2
    assert linewords.why(L["waiting"][0], L)["code"] == "halted"


def test_a_short_silence_is_not_halted(w):
    w.merge(now=NOW - 60)
    assert read(w)["halted"] == 0


def test_no_seat_means_not_halted(w):
    w.attached(now=NOW - 90)                            # `pc-run` 은 제가 소식을 잇는다 — 펌프의 자리가 아니다
    assert read(w)["halted"] == 0
    assert read(w, now=NOW + 300)["waiting"] == []      # 묵은 `pc-run` 행은 펌프가 멈춰도 안 살린다


def test_ride_points_to_the_first_mate(w):
    packed(w, 3)
    assert [r["ride"] for r in read(w)["waiting"]] == [0, 1, 1]


def test_ride_starts_a_new_group_after_four(w):
    packed(w, 6)
    assert [r["ride"] for r in read(w)["waiting"]] == [0, 1, 1, 1, 0, 5]


def test_no_ride_without_gate_bundle(w):
    for _ in range(3):
        w.merge()
    assert [r["ride"] for r in read(w)["waiting"]] == [0, 0, 0]


@pytest.mark.parametrize("bad", ["{", "{}", "[1]"])
def test_bad_line_json_keeps_the_row(w, bad):
    w.merge(repo="nowhere")                             # 모르는 저장소
    sql(w, "UPDATE pc_run SET line=?, issue_id=NULL, label='', waiter='x'", bad)
    L = read(w)
    r = L["waiting"][0]
    assert r["repo_label"] == "nowhere" and r["issue_ids"] == [] and r["can"] == []
    assert linewords.why(r, L)["code"] == "none" and linewords.head(L) == "기다림 1"


def test_a_missing_request_still_has_one_entry(w):
    rid, mr = w.merge(issue=5)
    sql(w, "DELETE FROM merge_request")
    r = read(w)["waiting"][0]
    assert r["reqs"] == [{"id": mr, "issue_id": 5, "title": ""}] and r["issue_ids"] == [5]


def test_the_title_is_the_issues(w):
    a = issue(w, "첫 이슈")
    w.merge(issue=a)
    r = read(w)["waiting"][0]
    assert r["title"] == "첫 이슈" and r["reqs"][0]["title"] == "첫 이슈"


def test_a_withdrawn_request_is_not_waiting(w):
    _, mr = w.merge()
    state(w, mr, "failed")
    assert read(w)["waiting"] == []


def test_cands_keep_a_pc_that_is_off(w):
    w.attached(board=[])
    w.merge(tower=False, kind="far")
    L = read(w, board=[TOWER, LG_DOWN, X1])
    assert [r["cands"] for r in L["waiting"]] == [["lg", "x1"], ["tower", "lg", "x1"]]
    assert [r["can"] for r in L["waiting"]] == [[], ["tower"]]


def test_cands_of_a_pc_run_row_that_is_off_the_remote_keeps_it_out(w):
    rid = w.attached(board=[])
    sql(w, "UPDATE pc_run SET line=?, note=? WHERE id=?", json.dumps({"tower": True, "remote": False, "skip": []}),
        "원격 안 감 — 이 머신의 차례만 받는다(--only-here)", rid)
    assert read(w)["waiting"][0]["cands"] == ["tower"]


def test_cands_of_a_pc_run_row_with_no_open_remote_keeps_the_remote(w):
    rid = w.attached(board=[])
    sql(w, "UPDATE pc_run SET line=? WHERE id=?", json.dumps({"tower": True, "remote": False, "skip": []}), rid)
    assert read(w, board=[TOWER, LG_DOWN])["waiting"][0]["cands"] == ["tower", "lg"]


def test_ledger_marks_become_row_fields(w):
    rid, _ = w.merge(tower=False, kind="far")
    line = {"tower": True, "remote": False, "skip": ["lg"], "gone": NOW - pcrun.DOWN_GRACE_S, "none": NOW - 5, "alone": False,
            "seat": {"tower": False, "remote": True},
            "refused": {"lg": NOW - 10, "x1": NOW - pcrun.TIGHT_RETRY_S}}
    sql(w, "UPDATE pc_run SET line=?, called=?, pc='lg' WHERE id=?", json.dumps(line), NOW - 200, rid)
    r = read(w, board=[TOWER, LG_DOWN])["waiting"][0]
    assert (r["gone"], r["none"], r["alone"], r["late"], r["refused"]) == (NOW - pcrun.DOWN_GRACE_S, NOW - 5, False, True, {"lg": NOW - 10})
    assert r["fallback"] is True and r["cands"] == ["lg"] and r["can"] == ["tower"]


def test_stuck_front_is_on_the_line(w):
    rid, _ = w.merge(came=NOW - linepump.STUCK_S - 60, tower=False, kind="far")
    L = read(w, board=[_pc("tower", local=True), _pc("lg", takes=False, codes=("down",))])
    assert L["stuck"] == rid
    assert linepump.stuck(w.conn, NOW, [TOWER, LG_DOWN], "batch", 1200)["row"]["id"] == rid


def test_stuck_ignores_the_told_mark(w):
    rid, _ = w.merge(came=NOW - linepump.STUCK_S - 60, tower=False, kind="far")
    lineseat.note(w.conn, rid, linepump.TOLD, now=NOW)
    assert read(w, board=[TOWER, LG_DOWN])["stuck"] == rid


def test_join_off_blanks_same(w):
    rid = w.attached(board=[])
    sql(w, "UPDATE pc_run SET same='abc' WHERE id=?", rid)
    assert read(w)["waiting"][0]["same"] == "abc"
    tracker.setting_set(w.conn, "line.join", "0")
    assert read(w)["waiting"][0]["same"] == ""


def test_reads_only(w):
    w.merge(came=NOW - linepump.STUCK_S - 60, tower=False, kind="far")
    lead(w, repo="two", riders=1)
    before = w.conn.total_changes
    L = read(w, board=[TOWER, LG_DOWN])
    linestate.mine(w.conn, L, 1, NOW)
    linestate.ended(w.conn, 1, NOW)
    assert w.conn.total_changes == before


def test_titles_in_one_query(w):
    for n in range(12):
        w.merge(issue=issue(w, f"이슈 {n}"), repo=("demo", "two", "three", "pack")[n % 4])
    seen = []
    w.conn.set_trace_callback(seen.append)
    read(w)
    w.conn.set_trace_callback(None)
    assert len([s for s in seen if "FROM issue WHERE" in s]) == 1


def test_safe_returns_none_and_says_why(w, capsys, monkeypatch):
    monkeypatch.setattr(pcs, "line_speed", lambda *_a: 1 / 0)
    assert linestate.safe(w.conn, now=NOW, board=[TOWER]) is None
    assert "ZeroDivisionError" in capsys.readouterr().err


def test_mine_prefers_the_address(w):
    assert linestate.mine(w.conn, read(w), 1, NOW, asked=7) == 7


def test_mine_is_the_latest_seen_in_line(w):
    a, b, c, d = (issue(w, t) for t in "abcd")
    w.merge(issue=a)
    w.merge(issue=b, repo="two")
    w.merge(issue=c, repo="three")
    L = read(w)
    tracker.seen_set(w.conn, a, 1, pcs._stamp(NOW - 600))
    tracker.seen_set(w.conn, b, 1, pcs._stamp(NOW - 60))
    tracker.seen_set(w.conn, d, 1, pcs._stamp(NOW - 1))           # 줄에 없다
    tracker.seen_set(w.conn, c, 2, pcs._stamp(NOW - 1))           # 남이 본 것
    assert linestate.mine(w.conn, L, 1, NOW) == b
    assert linestate.mine(w.conn, L, 1, NOW + 1800) == 0
    assert linestate.mine(w.conn, L, None, NOW) == 0 and linestate.mine(w.conn, None, 1, NOW) == 0


def test_mine_is_not_seen_31_minutes_ago(w):
    a = issue(w, "a")
    w.merge(issue=a)
    tracker.seen_set(w.conn, a, 1, pcs._stamp(NOW - 31 * 60))
    assert linestate.mine(w.conn, read(w), 1, NOW) == 0


def _ran(w, iid, rc, *, at=NOW, state_="done"):
    rid = w.running("lg", now=at - 60)
    sql(w, "UPDATE pc_run SET issue_id=?, rc=?, state=?, ended=? WHERE id=?", iid, rc, state_, pcs._stamp(at), rid)
    return rid


@pytest.mark.parametrize("rc, word", [(0, "초록"), (1, "빨강"), (124, "판정 없음"), (None, "판정 없음")])
def test_ended_words(w, rc, word):
    _ran(w, 5, rc)
    assert linestate.ended(w.conn, 5, NOW) == {"at": NOW, "word": word}


def test_ended_is_the_last_one_within_a_day(w):
    _ran(w, 5, 1, at=NOW - 3600)
    _ran(w, 5, 0, at=NOW - 600)
    assert linestate.ended(w.conn, 5, NOW) == {"at": NOW - 600, "word": "초록"}
    assert linestate.ended(w.conn, 5, NOW + 86400) is None and linestate.ended(w.conn, 6, NOW) is None


def test_ended_ignores_a_seat_that_never_ran(w):
    rid, _ = w.merge(issue=5)
    lineseat.drop(w.conn, rid, "거뒀다", now=NOW)
    assert linestate.ended(w.conn, 5, NOW) is None


def test_ended_reads_the_leader(w):
    front = _ran(w, 4, 1)
    tied = w.attached(board=[])
    sql(w, "UPDATE pc_run SET issue_id=5, rides=?, state='done', ended=? WHERE id=?", front, pcs._stamp(NOW), tied)
    assert linestate.ended(w.conn, 5, NOW) == {"at": NOW, "word": "빨강"}


def test_ended_reads_the_bundle_leader(w):
    rid, mrs = lead(w, riders=1, now=NOW - 60)
    sql(w, "UPDATE merge_request SET issue_id=5 WHERE id=?", mrs[1])
    lineseat.end(w.conn, rid, "done", now=NOW, rc=0)
    assert linestate.ended(w.conn, 5, NOW) == {"at": NOW, "word": "초록"}


def test_after_merge_is_the_setting(w):
    tracker.setting_set(w.conn, "line.after_merge", "came")
    assert read(w)["after_merge"] == "came"


def _asked_here(w, note, *, remote=False, running=False):
    rid = w.attached(board=[])
    sql(w, "UPDATE pc_run SET line=?, note=? WHERE id=?", json.dumps({"tower": True, "remote": remote, "skip": []}), note, rid)
    if running:
        pcs.run_update(w.conn, rid, now=NOW, pc="tower", state="running")
    return rid


@pytest.mark.parametrize("running", [False, True])
def test_here_only_is_the_callers_word(w, running):
    _asked_here(w, "원격 안 감 — 이 머신의 차례만 받는다(--only-here)", running=running)
    assert read(w)["running" if running else "waiting"][0]["here_only"] is True


@pytest.mark.parametrize("note", ["", "원격 안 감 — 스냅숏을 못 싣는다 — sha 없음", "원격 안 감 — 원격을 꺼 뒀다(pcrun-off 표지)"])
def test_here_only_is_not_a_passing_state(w, note):
    """받는 다른 PC 가 지금 없거나, 원격을 잠깐 껐거나, 이번 실행의 스냅숏이 안 실린 것은 종류나 부른 쪽의 말이 아니다."""
    _asked_here(w, note, running=True)
    assert read(w, board=[TOWER, LG_DOWN])["running"][0]["here_only"] is False


def test_here_only_of_a_seat_is_its_own_word(w):
    w.job("publish", remote=False)
    w.job(key="k", remote=True)
    assert [r["here_only"] for r in read(w, board=[TOWER, LG_DOWN])["waiting"]] == [True, False]


@pytest.mark.parametrize("bad", ["", "{"])
def test_here_only_is_false_without_a_readable_line(w, bad):
    rid = w.running("tower")
    sql(w, "UPDATE pc_run SET line=? WHERE id=?", bad, rid)
    assert read(w)["running"][0]["here_only"] is False


def test_a_riders_issue_says_the_gate_runs(w):
    _, mrs = lead(w, riders=1)
    sql(w, "UPDATE merge_request SET issue_id=5 WHERE id=?", mrs[1])
    sql(w, "UPDATE pc_run SET beat=?", NOW + 540)          # 도는 자리와 펌프가 소식을 잇고 있다
    L = read(w, now=NOW + 540)
    assert linewords.issue_words(5, L)["text"].startswith("lg 에서 게이트 도는 중 · 9분째")


def test_ended_counts_a_cut_off_run(w):
    """Ctrl-C 로 끊긴 `pc-run` 시험도 끝난 시험이다 — 판정은 없다. 돌지 않고 거둔 것은 아니다."""
    _ran(w, 5, 0, at=NOW - 600)
    _ran(w, 5, None, at=NOW, state_="cancelled")
    assert linestate.ended(w.conn, 5, NOW) == {"at": NOW, "word": "판정 없음"}
    never = w.attached(board=[])
    sql(w, "UPDATE pc_run SET issue_id=6, state='cancelled', started='', ended=? WHERE id=?", pcs._stamp(NOW), never)
    assert linestate.ended(w.conn, 6, NOW) is None


def test_ended_ignores_a_withdrawn_seat_that_had_started(w):
    rid = _ran(w, 5, None, state_="cancelled")
    sql(w, "UPDATE pc_run SET waiter='merge:1' WHERE id=?", rid)
    assert linestate.ended(w.conn, 5, NOW) is None


def _pcrun_note(monkeypatch, tmp_path, case):
    """`pcrun` 이 실제로 원장에 적는 「원격 안 감」 글 — 손으로 옮겨 적지 않고 적는 함수를 부른다."""
    notes = []
    spec, site = {"sync": [], "env": {}}, lambda _key, default=None: default
    run = types.SimpleNamespace(spec=spec, repo="demo", site=site, remote_off="", snap=None, top=str(tmp_path), notes=[],
                                o=types.SimpleNamespace(only_here=case == "only_here", ref_late=False),
                                say=lambda *_a: None, ledger=lambda **kw: notes.append(kw["note"]))
    run.note = lambda text: pcrun._Run.note(run, text)
    run.remote_blocker = lambda: pcrun._Run.remote_blocker(run)
    marker = tmp_path / "pcrun-off"
    monkeypatch.setattr(config, "PCRUN_OFF", str(marker))
    if case == "off":
        marker.write_text("")
    if case == "snapshot":
        monkeypatch.setattr(pcrun.pcsnap, "make", lambda _top: {"sha": None, "fallback": "인덱스가 잠겼다"})
        assert pcrun._Run.ensure_snapshot(run) is False
    else:
        pcrun._Run.block_remote(run)
    (note,) = notes
    return note


@pytest.mark.parametrize("case, here_only", [("only_here", True), ("off", False), ("snapshot", False)])
def test_pcrun_notes_are_read_as_written(w, monkeypatch, tmp_path, case, here_only):
    rid = w.attached(board=[])
    sql(w, "UPDATE pc_run SET line=?, note=? WHERE id=?", json.dumps({"tower": True, "remote": False, "skip": []}),
        _pcrun_note(monkeypatch, tmp_path, case), rid)
    (r,) = read(w)["waiting"]
    assert (r["here_only"], r["cands"]) == (here_only, ["tower"])


def test_ride_reads_only_the_failures_that_decide_solo(w, monkeypatch):
    """실패 내력 전체를 4초마다 읽지 않는다 — 혼자 돌 까닭을 가르는 것은 같은 저장소의 혼자 진 요청뿐이다."""
    packed(w, 3)
    olds = {}
    for name, repo, solo in (("plain", "pack", False), ("elsewhere", "demo", True), ("solo", "pack", True)):
        _, mr = w.merge(repo=repo, state="failed")
        sql(w, "UPDATE merge_request SET pack=? WHERE id=?", str(mr) if solo else "", mr)
        olds[name] = mr
    seen = []
    real = linestate.mergebundle.riders
    monkeypatch.setattr(linestate.mergebundle, "riders", lambda lead_, rows, *a: seen.extend(rows) or real(lead_, rows, *a))
    read(w)
    assert {q["id"] for q in seen if q["state"] == "failed"} == {olds["solo"]}


def test_a_solo_failure_of_the_branch_keeps_the_request_alone(w):
    _, old = w.merge(repo="pack", state="failed")
    sql(w, "UPDATE merge_request SET pack=?, branch='b1' WHERE id=?", str(old), old)
    packed(w, 3)                                   # b0·b1·b2 — b1 은 앞에서 혼자 졌다
    assert [r["ride"] for r in read(w)["waiting"]] == [0, 0, 1]


# ── 표본 스레드가 없는 프로세스(미리 짓기) ────────────────────────────────────


def saved(w, monkeypatch, tmp_path, *, ts=NOW, sample=None):
    """tower·lg 를 등록하고 콘솔이 적은 `pcs.json` 을 심는다(도는 일은 파일에 없다). 이 프로세스의 표본 스레드는 비어 있다."""
    path = str(tmp_path / "pcs.json")
    monkeypatch.setattr(config, "PCS_STATE_PATH", path)
    for name, ssh in (("tower", "local"), ("lg", "u@lg")):
        pcs.add(w.conn, {"name": name, "ssh": ssh, "slots": 3, "jobs": "run", "session_slots": 0, "on_mode": "always", "rank": 1,
                         "only_on_power": 0, "only_on_net": "", "wd_dir": ""}, NOW)
    st = {"kind": "ok", "err": "", "at": ts, "last_ok_at": ts, "sample": sample or {"version": pcs.LINE_AGENT_MIN}}
    pcs.write_state(path, pcs.board(pcs.rows(w.conn), {"tower": st, "lg": st}, ts), ts)


def test_a_process_without_a_sampler_reads_the_saved_samples(w, monkeypatch, tmp_path):
    saved(w, monkeypatch, tmp_path, ts=NOW - 60)
    w.merge()
    w.running("lg")
    L = linestate.read(w.conn, now=NOW)
    assert {p["name"]: [x["code"] for x in p["reasons"]] for p in L["pcs"]} == {"tower": [], "lg": []}
    assert {p["name"]: (p["busy"], p["free"]) for p in L["pcs"]} == {"tower": (0, 1), "lg": (1, 0)}     # 비었나는 지금 원장에서 센다
    assert L["waiting"][0]["can"] and linewords.why(L["waiting"][0], L)["code"] != "unseen"


def test_a_pc_set_to_take_no_heavy_tests_is_never_a_candidate(w):
    w.merge(), w.running("tower")
    L = read(w, board=(TOWER, {**LG, "slots": 0}))
    row = L["waiting"][0]
    assert "lg" not in row["cands"] and "lg" not in row["can"]
    assert dict(linewords.why(row, L)["pcs"])["lg"] == "이 시험은 안 돈다"


@pytest.mark.parametrize("ts", [NOW - pcs.STATE_FRESH_S - 1, "어제"])
def test_stale_saved_samples_are_not_read(w, monkeypatch, tmp_path, ts):
    saved(w, monkeypatch, tmp_path)
    data = pcs.read_state()
    with open(config.PCS_STATE_PATH, "w", encoding="utf-8") as f:
        json.dump({"ts": ts, "pcs": data["pcs"]}, f)
    w.merge()
    L = linestate.read(w.conn, now=NOW)
    assert all([x["code"] for x in p["reasons"]] == ["unseen"] for p in L["pcs"])


def test_the_sampler_of_this_process_beats_the_file(w, monkeypatch, tmp_path):
    saved(w, monkeypatch, tmp_path)
    off = {"kind": "conn", "err": "x", "at": NOW, "last_ok_at": NOW, "sample": None}
    monkeypatch.setattr(pcs.SAMPLER, "view", lambda: {"tower": off, "lg": off})
    w.merge()
    assert all([x["code"] for x in p["reasons"]] == ["down"] for p in linestate.read(w.conn, now=NOW)["pcs"])


# ── 현황 PC 탭 몫(`for_page`) ─────────────────────────────────────────────────


@pytest.mark.parametrize("broken", ["connect", "setting"])
def test_for_page_says_unread_when_it_cannot_read(w, monkeypatch, broken):
    import defaults

    def boom(*a, **k):
        raise sqlite3.OperationalError("locked")
    monkeypatch.setattr(*((tracker, "connect") if broken == "connect" else (defaults, "get")), boom)
    assert linestate.for_page([TOWER]) == {"unread": True}


# ── 세 화면이 한 원장에서 같은 차례와 수를 말한다 ──────────────────────────


def test_block_table_and_pc_cards_agree_on_turns_and_counts(w, monkeypatch, tmp_path):
    import line_view
    import merge_queue
    import merge_rows
    import pc_view
    front, _ = lead(w, "lg", riders=1)                       # 도는 묶음 둘
    w.running("tower")
    for _ in range(2):
        w.merge()
    w.merge(repo="two")
    for n in range(2):
        w.job(key=f"batch-gate {n}", now=NOW + n)
    for _ in range(3):
        w.attached(now=NOW + 5)
    saved(w, monkeypatch, tmp_path)                          # 카드는 등록부에서 지은 판을 그린다
    L = linestate.read(w.conn, now=NOW)
    waiting = L["waiting"]
    assert len(L["running"]) == 2 and len(waiting) >= 6

    # 블록 — 머리의 수와 행의 번호
    block = line_view.block_html(L, now=NOW)
    assert f"도는 중 2 · 기다림 {len(waiting)}" in block
    turns = {m[1]: int(m[0]) for m in re.findall(r'data-at="(\d+)".*?<span class="ln-t[^"]*" title="([^"]*)"', block)}
    assert sorted(int(n) for n in re.findall(r'data-at="(\d+)"', block)) == [r["no"] for r in waiting] and turns

    # PC 카드 — PC 마다 그 PC 로 갈 수 있는 기다림의 수와 앞 셋의 번호
    page = pc_view.render_page(L["pcs"], bad=0, warn=0, now=NOW, token="T", line=L)
    for p in L["pcs"]:
        card = re.search(rf'<section class="card pc-card[^"]*" data-pc-name="{p["name"]}".*?</section>', page, re.S)[0]
        mine = [r for r in waiting if p["name"] in r["can"]]
        assert f"기다림 {len(mine)}건" in card
        assert [int(n) for n in re.findall(r"<b>(\d+)번째</b>", card)] == [r["no"] for r in mine][:3]

    # 저장소별 머지 표 — 대기(불린 것과 태운 것 빼고)와 배치 게이트의 번호
    facts = merge_queue.queue_facts(w.conn, datetime.datetime.fromtimestamp(NOW), line=L)
    facts["lanex"] = {"lane": {k: {"gate": {"runs": []}} for k in ("demo", "two")}}
    lanes = {ln["key"]: ln for ln in merge_rows.lane_rows(facts)}
    for key in ("demo", "two"):
        merges = [r for r in waiting if r["cls"] == "merge" and r["repo"] == key]
        assert lanes[key]["q"] == len(merges), key
    gates = [str(r["no"]) for r in waiting if r["cls"] == "batch"]
    assert lanes["demo"]["cells"]["batch"] == f"줄 {'·'.join(gates)}번째" and lanes["demo"]["word"] == "도는 중"


# ── 자리 없는 승인 요청(Ruling S) · 펌프 멈춤(Ruling T) · 못 가는 PC · 깨진 칸 ──

def asked(w, *, repo="demo", detail="", ago=240, bump=0):
    """등록만 되고 아직 자리가 없는 승인된 요청 → 요청 번호."""
    made = datetime.datetime.fromtimestamp(NOW - ago).isoformat(timespec="seconds")
    mr = w.conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,state,detail,created,updated,bump) "
                        "VALUES(5,?,'late','main','approved',?,?,?,?)", (repo, detail, made, made, bump)).lastrowid
    w.conn.commit()
    return mr


def test_a_request_without_a_seat_waits_behind_the_running_gate(w):
    lead(w)
    mr = asked(w)
    L = read(w)
    (r,) = L["waiting"]
    assert (r["key"], r["no"], r["cls"], r["came"], r["issue_ids"]) == (f"ln-mq{mr}", 1, "merge", int(NOW - 240), [5])
    assert linewords.why(r, L)["text"] == "같은 저장소 앞 요청을 기다림"
    assert w.conn.execute("SELECT COUNT(*) FROM pc_run").fetchone()[0] == 1


@pytest.mark.parametrize("remote", [False, True])
def test_the_number_does_not_move_when_the_worker_stands_the_seat(w, monkeypatch, tmp_path, remote):
    if remote:
        client = tmp_path / merge_worker.PCRUN_CLIENT
        client.parent.mkdir(parents=True)
        client.write_text("")
        client.chmod(0o755)
        monkeypatch.setattr(config, "PCRUN_OFF", str(tmp_path / "off"))
    lead(w)
    w.merge(repo="two", came=int(NOW - 300))
    first, pulled = asked(w), asked(w, bump=1, ago=60)
    w.merge(repo="three", came=int(NOW - 240))

    def seen():
        return [{k: r[k] for k in ("key", "no", "came", "cls", "kind", "label", "can", "cands", "here_only", "ride")} for r in read(w)["waiting"]]
    before = seen()
    assert before[0]["key"] == f"ln-mq{pulled}"
    spec = config.merge_repo("demo")
    monkeypatch.setattr(time, "time", lambda: NOW)
    for mr in (pulled, first):
        merge_worker._line_stand(spec, mr, merge_worker._remote_enabled(spec, spec["path"]))
    assert w.conn.execute("SELECT COUNT(*) FROM pc_run WHERE waiter=?", (f"merge:{first}",)).fetchone()[0] == 1
    assert {r["key"]: r for r in seen()} == {r["key"]: r for r in before}


def test_requests_that_the_worker_would_not_stand_stay_out(w, monkeypatch):
    monkeypatch.setitem(config.MERGE_REPOS, "quick", {**config.MERGE_REPOS["demo"], "quick": {"cmd": ["x"]}})
    tracker.setting_set(w.conn, merge_worker.halt_key("two"), "게이트 red")
    asked(w, repo="quick")
    asked(w, repo="two")
    asked(w, detail="보류(1/3): 까닭")
    asked(w, detail=merge_worker.LINE_WAIT + " · 보류 2/3 유지")
    sql(w, "UPDATE merge_request SET state='waiting' WHERE id=?", asked(w))
    assert read(w)["waiting"] == []
    back = asked(w, detail=merge_worker.LINE_WAIT)
    assert [r["key"] for r in read(w)["waiting"]] == [f"ln-mq{back}"]


def test_seatless_requests_are_read_in_one_query(w):
    said = []
    asked(w)
    w.conn.set_trace_callback(said.append)
    read(w)
    one, said[:] = len(said), []
    for _ in range(5):
        asked(w)
    said.clear()
    read(w)
    w.conn.set_trace_callback(None)
    assert len(said) == one


def test_a_seat_stood_after_the_pump_stopped_does_not_hide_it(w):
    w.merge(now=NOW - 400)
    w.merge(repo="two", now=NOW)
    L = read(w)
    assert L["halted"] == NOW - 400 and len(L["waiting"]) == 2


def test_a_skipped_pc_is_no_candidate_unless_it_refused(w):
    rid, _ = w.merge(tower=False)
    line = {"tower": False, "remote": False, "skip": ["lg"], "gone": 0, "seat": {"tower": False, "remote": True}}
    sql(w, "UPDATE pc_run SET line=? WHERE id=?", json.dumps(line), rid)
    assert read(w)["waiting"][0]["cands"] == []
    sql(w, "UPDATE pc_run SET line=? WHERE id=?", json.dumps({**line, "refused": {"lg": NOW - 5}}), rid)
    r = read(w)["waiting"][0]
    assert (r["cands"], list(r["refused"])) == (["lg"], ["lg"])


@pytest.mark.parametrize("bad", [{"skip": None}, {"skip": 3}, {"refused": {"lg": "방금"}}, {"refused": []}, {"gone": "어제"}, {"none": []}])
def test_a_malformed_cell_costs_only_that_row(w, bad):
    rid, _ = w.merge()
    w.merge(repo="two")
    sql(w, "UPDATE pc_run SET line=? WHERE id=?", json.dumps({"tower": True, "remote": True, "skip": [], "gone": 0, **bad}), rid)
    L = read(w)
    assert [r["no"] for r in L["waiting"]] == [1, 2]
    assert all(linewords.why(r, L)["text"] for r in L["waiting"])


# ── 재검토(R1~R3, R5) ───────────────────────────────────────────────────────


def test_a_skip_without_a_seat_may_be_a_passing_refusal(w):
    """`pc-run` 의 붙은 행은 `seat` 이 없다 — `skip` 에는 방금 메모리가 모자라 거절한 PC 도 들어 있어 「안 돈다」의 근거가 못 된다."""
    rid = w.attached()
    sql(w, "UPDATE pc_run SET called=0, pc='', line=? WHERE id=?", json.dumps({"tower": True, "remote": True, "skip": ["lg"]}), rid)
    L = read(w)
    (r,) = L["waiting"]
    said = linewords.why(r, L)
    assert r["cands"] == ["tower", "lg"] and "안 돈다" not in str(said) and "에서만" not in str(said), said


@pytest.mark.parametrize("bad", [["lg"], "lg", 3, {"lg": "방금"}])
def test_a_malformed_refusal_on_an_old_front_row_costs_only_that_row(w, bad):
    rid, _ = w.merge(came=int(NOW) - linepump.STUCK_S - 60)
    w.merge(repo="two")
    sql(w, "UPDATE pc_run SET line=? WHERE id=?", json.dumps({"tower": True, "remote": True, "skip": [], "gone": 0, "refused": bad}), rid)
    L = read(w)
    assert [r["no"] for r in L["waiting"]] == [1, 2] and all(linewords.why(r, L)["text"] for r in L["waiting"])
    assert linepump.stuck(w.conn, NOW, [TOWER, LG], L["after_merge"], L["hot_wait"])["refused"] == {}


@pytest.mark.parametrize("how", ["worker", "deploy"])
def test_no_seatless_row_while_the_post_merge_work_runs(w, monkeypatch, how):
    """머지 뒤 작업 동안은 워커가 다음 자리를 안 세운다 — 「곧 시작」이라 할 수 없다."""
    if how == "worker":
        monkeypatch.setattr(merge_queue, "worker_lanes", lambda *a: {"demo"})
    else:
        monkeypatch.setattr(merge_queue, "_deploying", lambda: True)
        monkeypatch.setattr(merge_worker, "deploy_spec", lambda spec: {"cmd": ["x"]})
    mr = asked(w)
    assert read(w)["waiting"] == []
    lead(w)                                             # 게이트가 도는 동안은 머지 뒤 작업이 아니다
    assert [r["key"] for r in read(w)["waiting"]] == [f"ln-mq{mr}"]


def test_a_called_seat_is_not_post_merge_work(w, monkeypatch):
    """불린 자리가 있으면 워커가 떠 있어도 머지 뒤 작업이 아니다 — 저장소별 머지 표도 「시작하는 중」이 먼저다."""
    monkeypatch.setattr(merge_queue, "worker_lanes", lambda *a: {"demo"})
    w.merge()
    w.tick()
    mr = asked(w)
    assert [r["key"] for r in read(w)["waiting"]] == [f"ln-mq{mr}"]


def test_a_seatless_request_is_numbered_by_when_it_came(w):
    """다른 저장소의 자리 있는 요청과는 온 때 차례다."""
    _, early = w.merge(repo="two", came=int(NOW - 300))
    mine = asked(w, ago=240)
    _, late = w.merge(repo="three", came=int(NOW - 100))
    assert [(r["no"], r["key"]) for r in read(w)["waiting"]] == [(1, f"ln-mq{early}"), (2, f"ln-mq{mine}"), (3, f"ln-mq{late}")]


def test_a_seatless_request_that_failed_once_is_numbered_by_when_it_came_back(w):
    mine = asked(w, ago=240)
    _, late = w.merge(repo="three", came=int(NOW - 100))
    at = datetime.datetime.fromtimestamp(NOW - 50).isoformat(timespec="seconds")
    tracker.merge_req_set_again(w.conn, mine, json.dumps({"tests": [], "at": at}))
    assert [r["key"] for r in read(w)["waiting"]] == [f"ln-mq{late}", f"ln-mq{mine}"]
