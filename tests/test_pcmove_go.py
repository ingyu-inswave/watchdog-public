"""끊긴 PC 의 이슈를 옮기는 몸(이슈 #20676 판 7) — 고르기, 한 커밋의 표시, 다음 회차, 죽었다 잇기, 돌아온 뒤."""
import json
import os
import time

import pytest

import batch
import farwait
import issues
import mirror
import pclink
import pcmove
import pcpick
import quarantine
import selfcheck
import sessguard
import tracker
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, two, wd  # noqa: F401 — 픽스처
from test_pcmove_facts import cap, hold, worker_known  # noqa: F401
from test_pcmove_mark import cut, link, lost  # noqa: F401

GOT = {"head": "a" * 40, "wip": "b" * 40, "wip_at": 1_760_000_000, "was": "/srv/r/.claude/worktrees/i1", "path": "/srv/r2/.claude/worktrees/i1", "branch": "i1", "base": "a" * 40,
       "notes": ["마지막 말"], "others": [], "skipped": [{"path": "big.bin", "size": 9, "why": "크다"}], "kept_at": 1_760_000_100, "heard_at": 1_760_000_200}


class Lab:
    def __init__(self, conn):  # noqa: F811
        self.conn, self.carried, self.launched, self.cards, self.full, self.repos = conn, [], [], [], set(), {}

    def go(self):
        now = time.time()
        got = pcmove.facts(self.conn, now)
        pcmove.go(self.conn, {pc: {i: pcmove.verdict(x) for i, x in (f["issues"] or {}).items()} for pc, f in got.items() if f["lost"] is True}, now)


@pytest.fixture
def lab(conn, lost, ready, monkeypatch):  # noqa: F811
    """운반과 띄우기는 대역이고 나머지는 진짜다. w2 가 받는다."""
    s = Lab(conn)
    cap(A, 2)

    def carry(c, iid, src, to):
        s.carried.append((iid, src, to))
        if (e := s.repos.get(to)) is not None:
            raise pcmove.NotMoved(*e)
        return json.loads(json.dumps(GOT))

    def launch(c, iid, d, **kw):
        pc = sessguard.launch_pc(c, iid)
        s.launched.append((iid, pc))
        tracker.add_session(c, iid, "x", "", f"{iid:08x}", pc=pc, auto=True)
        return "launched · x"
    monkeypatch.setattr(pcmove, "carry", carry)
    monkeypatch.setattr(batch, "_launch_parked", launch)
    monkeypatch.setattr(batch, "_pc_still", lambda c, iid, held, room=True: (held.pc, "w2 에 자리가 없어" + sessguard.WAIT_TAIL) if held.pc in s.full else ("", ""))
    monkeypatch.setattr(pcpick.Facts, "_ask", lambda self, pc, key: self.late(pc) if pc else None)
    monkeypatch.setattr(selfcheck, "_publish", lambda ev, res, url=None, slot="": s.cards.append((slot, res["say"]["fail"], res["detail"])))
    return s


def leaving(conn, how="move"):  # noqa: F811
    with conn:
        conn.execute("UPDATE pc SET leaving=? WHERE name='w1'", (json.dumps({"how": how, "at": 1}) if how else "",))


def moves(conn, iid):  # noqa: F811
    return [dict(r) for r in conn.execute("SELECT * FROM pc_move WHERE issue_id=? ORDER BY id", (iid,))]


def test_the_issue_goes_on_elsewhere_once(lab, conn, lost):  # noqa: F811
    lab.go()
    lab.go()
    assert lab.carried == [(lost, "w1", "w2")] and lab.launched == [(lost, "w2")]
    (m,) = moves(conn, lost)
    assert (m["to_pc"], m["head"], m["wip"], bool(m["done_at"])) == ("w2", GOT["head"], GOT["wip"], True)
    assert any(x["bg"] == A[:8] for x in quarantine.read("w1")["sids"])
    assert lab.cards == [("wd.pc.w1", "w1 의 이슈 1개를 옮겼다", "1개는 w2 에서 이어 간다")]
    assert tracker.WAIT_PC_TAG not in tracker.get(conn, lost)["tags"]


def test_what_belongs_to_the_issue_moves_with_it(lab, conn, lost):  # noqa: F811
    lab.full = {"w2"}
    now = tracker._now()
    conn.execute("INSERT INTO launch_sched(issue_id, at, created, pc) VALUES (?,?,?,'w1')", (lost, now, now))
    for state in ("approved", "running"):
        conn.execute("INSERT INTO merge_request(issue_id, repo, branch, state, created, updated, pc) VALUES (?,?,?,?,?,?,'w1')", (lost, "r", "i1", state, now, now))
    conn.execute("INSERT INTO show(key, kind, target, workdir, issue, created, pid, pc) VALUES ('k','file',?,?,?,?,7,'w1')", (GOT["was"] + "/a.md", GOT["was"], lost, now))
    conn.execute("INSERT INTO perm_ask(key_hash, session_id, tool_name, tool_input, created_at, expires_at, state) VALUES ('h',?,'Bash','{}',?,?,'pending')", (A, now, now))
    conn.commit()
    lab.go()
    assert conn.execute("SELECT pc FROM launch_sched").fetchone()[0] == "w2"
    assert dict(conn.execute("SELECT state, pc FROM merge_request").fetchall()) == {"approved": "w2", "running": "w1"}
    assert tuple(conn.execute("SELECT pc, target, workdir, pid FROM show").fetchone()) == ("w2", GOT["path"] + "/a.md", GOT["path"], 0)
    assert conn.execute("SELECT state FROM perm_ask").fetchone()[0] == "expired"
    assert lab.launched == [] and farwait.read(conn, lost).round and farwait.read(conn, lost).pc == "w2"       # 자리를 기다린다
    assert "1개는 자리를 기다린다" in lab.cards[-1][2]


def test_an_issue_that_waited_only_changes_its_place(lab, conn, lost):  # noqa: F811
    cut("w1", far_row(A, status="idle"))
    tracker.add_issue_tag(conn, lost, tracker.WAIT_DECISION_TAG)
    lab.go()
    assert lab.carried and lab.launched == [] and farwait.read(conn, lost) is None and sessguard.launch_pc(conn, lost) == "w2"
    assert "답과 예약을 기다린다" in lab.cards[-1][2]


def test_an_answer_held_for_the_lost_pc_goes_to_the_new_one(lab, conn, lost):  # noqa: F811
    cut("w1", far_row(A, status="idle"))
    tracker.add_issue_tag(conn, lost, tracker.WAIT_DECISION_TAG)
    farwait.put(conn, lost, pc="w1", why="w1 이 닿지 않아" + sessguard.WAIT_TAIL, at=tracker._now(), dids=[5])
    lab.go()
    held = farwait.read(conn, lost)
    assert held.pc == "w2" and held.dids and held.round is None


@pytest.mark.parametrize("code,tries", [("occupied", 1), ("unsure", 1), ("busy", 1), ("away", 1), ("unheld", 1), ("unknown", 1)])
def test_a_place_that_did_not_take_it(lab, conn, lost, code, tries):  # noqa: F811
    lab.repos["w2"] = (code, "까닭")
    lab.go()
    lab.go()
    said = [r["text"] for r in tracker.logs(conn, lost) if r["text"].startswith("[PC 옮기기]")]
    later = code in pcmove.LATER
    assert len(lab.carried) == 2 * tries and len(said) == (0 if later else 1) and len(lab.cards) == len(said) and lab.launched == []
    x = pcmove.facts(conn, time.time())["w1"]["issues"][lost]
    assert pcmove.shown(x) == (pcmove.WAITING, "stuck") and "까닭" in pcmove.why_text("stuck", "w1", stuck=x["stuck"]["why"])
    lab.repos.clear()
    lab.go()
    assert lab.launched == [(lost, "w2")]


@pytest.mark.parametrize("at", ["carry", "file", "commit", "launch"])
def test_killed_after_a_step_the_next_check_finishes(lab, conn, lost, monkeypatch, at):  # noqa: F811
    class Dead(BaseException):
        pass

    def die(real, n=1):
        def f(*a, **k):
            real(*a, **k)
            raise Dead
        return f
    with monkeypatch.context() as m:
        where, name = {"carry": (pcmove, "carry"), "file": (quarantine, "add"), "commit": (tracker, "session_moved"), "launch": (batch, "resume_on_pc")}[at]
        m.setattr(where, name, die(getattr(where, name)))
        with pytest.raises(Dead):
            lab.go()
    conn.rollback()
    lab.go()
    for row in batch._held_rows(conn)[1]:            # 배치의 차례
        batch.resume_on_pc(conn, [row])
    assert lab.launched == [(lost, "w2")] and len(moves(conn, lost)) == 1


def test_the_target_died_before_the_round_started(lab, conn, lost, monkeypatch):  # noqa: F811
    """w1 → w2 로 옮긴 뒤 회차가 뜨기 앞에 w2 도 끊겼다. 원본은 w1 의 것이다 — w2 의 거울은 그 워크트리를 모를 수 있다."""
    lab.full = {"w2"}
    lab.go()
    assert lab.launched == []
    cut("w2")
    link("w2")
    conn.execute("INSERT INTO pc(name, ssh, jobs, on_mode, session_slots, created, updated) SELECT 'w3', 'w3', jobs, on_mode, session_slots, created, updated FROM pc WHERE name='w1'")
    conn.commit()
    pclink._put_want(pclink.wanted(conn))
    alive("w3")
    away = sessguard.away_why
    monkeypatch.setattr(sessguard, "away_why", lambda pc: "" if pc == "w3" else away(pc))
    lab.go()
    assert lab.carried[-1] == (lost, "w1", "w3") and lab.launched == [(lost, "w3")]
    assert [m["to_pc"] for m in moves(conn, lost)] == ["w2", "w3"]


def test_a_pc_that_answers_is_not_even_tried(lab, conn, lost):  # noqa: F811
    link(ago=600)
    lab.go()
    assert lab.carried == [] and moves(conn, lost) == []


def test_the_hub_slept(lab, conn, lost, monkeypatch):  # noqa: F811
    """관제소가 두 시간 꺼져 있었다 — 켜진 때부터 20분을 센다."""
    boot, up = pclink._clock()
    monkeypatch.setattr(pclink, "_clock", lambda: ("새 부팅", 300))
    link(ago=7200, permit_boot=boot, permit_up=up)
    lab.go()
    assert lab.carried == []
    monkeypatch.setattr(pclink, "_clock", lambda: ("새 부팅", 1201))
    lab.go()
    assert lab.launched == [(lost, "w2")]


def test_it_came_back_in_the_middle(lab, conn, lost, monkeypatch):  # noqa: F811
    """운반하는 사이 돌아왔다 — 아무것도 안 적는다."""
    real = pcmove.carry

    def carry(*a):
        got = real(*a)
        alive("w1", far_row(A))
        link(state=pclink.LINKED, ago=1, back="m9", met="m9")
        hold(monkeypatch)
        return got
    monkeypatch.setattr(pcmove, "carry", carry)
    lab.go()
    assert lab.carried and moves(conn, lost) == [] and lab.launched == [] and quarantine.read("w1") is None


def test_the_launch_text_tells_only_the_first_round(lab, conn, lost):  # noqa: F811
    row = tracker.get(conn, lost)
    assert issues.session_prompt(row) == issues._session_prompt(row)
    lab.full = {"w2"}
    lab.go()
    text = issues.session_prompt(row)
    assert text.startswith(issues._session_prompt(row)) and "## 옮겨 온 회차" in text
    for x in ("w1", GOT["path"], "커밋 안 한 채로", "마지막 말", "big.bin", "증거와 임시 파일은"):
        assert x in text
    lab.full = set()
    pcmove._start_round(conn, lost)
    assert lab.launched and issues.session_prompt(row) == issues._session_prompt(row)


def test_a_rebooted_pc_gets_the_round_again_once(lab, conn, lost, monkeypatch):  # noqa: F811
    hold(monkeypatch)
    link(state=pclink.LINKED, ago=1, back="m1", met="m1")

    def check(boot, *rows):
        alive("w1", *rows)
        p = os.path.join(mirror.root(), "w1", "live.json")
        d = json.load(open(p))
        json.dump({**d, "boot": boot}, open(p, "w"))
        pcmove.again(conn, pcmove.facts(conn, time.time()), time.time())
    check("b1", far_row(A))
    check("b1")                                     # 그냥 끝난 세션은 다시 안 띄운다
    assert lab.launched == []
    check("b1", far_row(A))
    check("b2")
    check("b2")
    assert lab.launched == [(lost, "w1")] and moves(conn, lost) == []


@pytest.mark.parametrize("days,n", [(1, 0), (3.1, 1)])
def test_a_session_cut_for_three_days_is_woken_once(lab, conn, lost, monkeypatch, days, n):  # noqa: F811
    said = []
    monkeypatch.setattr(batch, "_inject_live", lambda c, i, text, log, **k: said.append((i, text)) or ("delivered", ""))
    hold(monkeypatch)
    link(state=pclink.LINKED, ago=1, back="m1", met="m1")

    def check(at, status):
        alive("w1", far_row(A, status=status))
        p = os.path.join(mirror.root(), "w1", "live.json")
        d = json.load(open(p))
        json.dump({**d, "boot": "b1"}, open(p, "w"))
        pcmove.again(conn, pcmove.facts(conn, time.time()), at)
    now = time.time()
    check(now - days * 86400, "busy")
    check(now, "idle")
    check(now + 300, "idle")
    assert len(said) == n


@pytest.mark.parametrize("more,live", [([], ""), ([("r", "refs/pc/w1/heads/i1", "커밋 abc")], "delivered"), ([("r", "refs/pc/w1/heads/i1", "커밋 abc")], "")])
def test_what_the_old_place_did_after_the_move(lab, conn, lost, monkeypatch, more, live):  # noqa: F811
    import notify
    said, rang = [], []
    monkeypatch.setattr(batch, "_inject_live", lambda c, i, text, log, **k: said.append(text) or (live, ""))
    monkeypatch.setattr(notify, "emit", lambda *a, **k: rang.append(a))
    monkeypatch.setattr(pcmove, "_beyond", lambda c, m: more)
    monkeypatch.setattr(pcmove.gather, "push", lambda *a, **k: None)
    lab.go()
    hold(monkeypatch)
    alive("w1")
    link(state=pclink.LINKED, ago=1, back="m2", met="m2")
    pcmove.close_back(conn, pcmove.facts(conn, time.time()), time.time() - 60)
    with open(os.path.join(mirror.root(), "w1", "wip.json"), "w") as f:
        json.dump({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}, f)
    pcmove.settle_back(conn, time.time())
    assert said == [] and moves(conn, lost)[0]["result"] == ""          # 격리 파일이 아직 있다
    os.remove(quarantine.path("w1"))
    pcmove.settle_back(conn, time.time())
    pcmove.settle_back(conn, time.time())
    assert moves(conn, lost)[0]["result"] == ("told" if more else "same")
    assert len(said) == bool(more) and len(rang) == bool(more and not live) and all("refs/pc/w1/heads/i1" in t for t in said)



def many(conn, n):  # noqa: F811
    """w1 에서 돌던 이슈 n개. 세션 번호는 이슈마다 다르다."""
    out = {}
    for k in range(n):
        sid = f"{k:08x}-1111-4111-8111-111111111111"
        out[new(conn, sid, pc="w1")] = sid
        cap(sid, 2)
    conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
    conn.commit()
    return out


def test_nine_issues_and_it_comes_back_after_four(lab, conn, lost, monkeypatch):  # noqa: F811
    """옮긴 넷은 격리에 있고 나머지 다섯은 그 PC 에서 이어 간다. 하나씩 뜰 때마다 급한 것부터다."""
    ids = many(conn, 8)
    cut("w1", far_row(A), *(far_row(s) for s in ids.values()))
    urgent = max(ids)
    conn.execute("UPDATE issue SET prio='high' WHERE id=?", (urgent,))
    conn.commit()
    real = tracker.session_moved

    def fourth(*a, **k):
        real(*a, **k)
        if len(lab.carried) == 4:
            link(state=pclink.HELD, ago=1, met="m5", back="m0")
            hold(monkeypatch)
    monkeypatch.setattr(tracker, "session_moved", fourth)
    lab.go()
    assert len(lab.launched) == 4 and lab.launched[0][0] == urgent and len({i for i, _p in lab.launched}) == 4
    left = {lost, *ids} - {i for i, _p in lab.launched}
    assert all(sessguard.launch_pc(conn, i) == "w1" and not moves(conn, i) for i in left)
    assert len({x["issue"] for x in quarantine.read("w1")["sids"]}) == 4
    assert lab.cards[-1][1] == "w1 의 이슈 4개를 옮겼다"


def test_all_of_them_cut_with_the_hubs_net(lab, conn, lost, monkeypatch):  # noqa: F811
    """작업자가 모두 함께 끊겼고 GitHub 도 안 닿는다 — 관제소의 망이라 아무것도 안 옮긴다."""
    cut("w2")
    link("w2")
    monkeypatch.setattr(pcmove, "_github", lambda: False)
    pcmove.look(conn, time.time())
    lab.go()
    assert pcmove.found(pcmove.facts(conn, time.time()))["w1"][lost] == (pcmove.WAITING, "hub") and lab.carried == []


def test_moved_issues_that_did_not_start_count_as_seats(lab, conn, lost, monkeypatch):  # noqa: F811
    """옮겨 놓고 아직 안 뜬 이슈를 안 세면 아홉이 한 PC 로 몰린다."""
    lab.full = {"w2"}
    lab.go()
    seen = []
    monkeypatch.setattr(pcpick, "pick", lambda c, i, key, facts=None, **k: seen.append(facts.live("w2")[0]) or sessguard.Spot("w2"))
    pcmove._target(conn, lost, "aa", {"w1"})
    assert seen == [1]


def test_only_an_unsure_launch_is_there(lab, conn, lost, monkeypatch):  # noqa: F811
    """처음 띄우다 끊겨 회차의 행이 없는 이슈도 옮긴다. 떴으면 돌아왔을 때 이름으로 멈춘다."""
    iid = new(conn, B, pc="w1")
    conn.execute("DELETE FROM issue_session WHERE issue_id=?", (iid,))
    conn.commit()
    sent = [{"id": 9, "issue_id": iid, "kind": "launch", "state": "uncertain", "created": "2026-12-01T09:00:00", "payload": {"pc": "w1"}, "result": {}, "lease_until": "", "loose": 0}]
    monkeypatch.setattr(tracker, "errands_open", lambda c, i, just: [r for r in sent if i in (None, r["issue_id"])])
    lab.go()
    assert any(i == iid for i, _p in lab.launched) and (iid, "w1", "w2") not in lab.carried
    assert {"sid": "", "bg": "", "issue": iid} in [{k: x[k] for k in ("sid", "bg", "issue")} for x in quarantine.read("w1")["sids"]]


def test_leaving_moves_a_live_session_step_by_step(lab, conn, lost, monkeypatch):  # noqa: F811
    """이어진 PC: 멈추고, 사라진 것을 보고, 그 뒤에 두 번 뜬 것을 기다린 뒤에만 옮긴다. 멈춘 세션은 격리 파일에 선다."""
    import dispatch
    leaving(conn)
    stopped, pulled, snap = [], [], [time.time() - 100]
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: (stopped.append(bg), (True, ""))[1])
    monkeypatch.setattr(pcmove, "_snapped", lambda pc: snap[0])
    monkeypatch.setattr(pcmove, "_trees", lambda c, n, pc: ([("aa", "/srv/r", {})], []))
    monkeypatch.setattr(pcmove.gather, "pull", lambda key, pc: pulled.append(key))
    monkeypatch.setattr(sessguard, "away_why", lambda pc: "")
    link(state=pclink.LINKED, ago=1, back="m1", met="m1")
    hold(monkeypatch)
    alive("w1", far_row(A))
    assert "멈추는 중" in pcmove.leave_all(conn, "w1") and stopped == [A[:8]]
    alive("w1")
    base = time.time()
    for at in (0, 60, 60):
        snap[0] = base + at
        assert "기다린다" in pcmove.leave_all(conn, "w1") and lab.carried == []
    snap[0] += 60
    assert pcmove.leave_all(conn, "w1") == "" and pulled == ["aa"] and lab.launched == [(lost, "w2")]
    assert {x["bg"] for x in quarantine.read("w1")["sids"]} == {"", A[:8]} and moves(conn, lost)[0]["done_at"]


@pytest.mark.parametrize("asked", [False, True])
def test_what_a_person_asked_is_moved_on_their_word(lab, conn, lost, monkeypatch, asked):  # noqa: F811
    """「옮긴다」를 골랐으면 20분이 지난 뒤에도 그 말로 옮긴다."""
    if asked:
        assert pcmove.choose(conn, "w1", lost, "seen", by="나", now="t") == ""
    real, seen = pcmove._quiet, []
    monkeypatch.setattr(pcmove, "_quiet", lambda pc, link, said, sure: seen.append(sure) or real(pc, link, said, sure))
    lab.go()
    assert lab.launched == [(lost, "w2")] and set(seen) == {asked}


def test_killed_while_telling_does_not_tell_the_session_twice(lab, conn, lost, monkeypatch):  # noqa: F811
    import notify
    said, rang = [], []

    def inject(*a, **k):
        said.append(a)
        raise KeyboardInterrupt
    monkeypatch.setattr(batch, "_inject_live", inject)
    monkeypatch.setattr(notify, "emit", lambda *a, **k: rang.append(a))
    monkeypatch.setattr(pcmove.gather, "push", lambda *a, **k: None)
    lab.go()
    more = [("r", "refs/pc/w1/heads/i1", "커밋 abc")]
    with pytest.raises(KeyboardInterrupt):
        pcmove._tell_beyond(conn, moves(conn, lost)[0], more)
    pcmove._tell_beyond(conn, moves(conn, lost)[0], more)
    assert len(said) == 1 and len(rang) == 1 and moves(conn, lost)[0]["result"] == "told"


def test_the_five_minute_check_hands_the_long_step_over(lab, conn, lost, monkeypatch):  # noqa: F811
    """5분 점검은 옮기지 않고 맡기기만 한다. 두 프로세스가 함께 옮기지 않는다."""
    kicked = []
    monkeypatch.setattr(pcmove, "kick", lambda: kicked.append(1))
    pcmove.tend(tracker.connect, time.time())
    assert kicked == [1] and lab.carried == []
    with pcmove._alone():
        pcmove.run(tracker.connect)
        assert lab.carried == []
    pcmove.run(tracker.connect)
    assert lab.launched == [(lost, "w2")]
    pcmove.tend(tracker.connect, time.time())
    assert kicked == [1]
