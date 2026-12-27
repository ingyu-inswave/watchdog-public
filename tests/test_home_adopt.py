"""집인 PC 가 죽으면 집을 옮긴다(이슈 #20676 판 7) — 머지의 어느 걸음에서 죽었든 요청은 한 번만 들어가고, 돌아온 옛 집의 기준 브랜치가 둘로 안 갈라진다.

저장소 셋(관제소, 집이던 작업자, 원격)과 git, 창구의 서버, DB 가 진짜다. 다리의 상태만 글로 준다."""
import json
import time

import pytest

import config
import errand
import gather
import maincheck
import merge_queue
import merge_worker
import pclink
import pcmove
import pcready
import quarantine
import repohome
import repos
import sessguard
import tracker
from test_far_merge import q, w2, work as branch  # noqa: F401 — 픽스처
from test_far_merge_ref import _sh
from test_farside import commit, git
from test_gather import HEADS, PC, lab  # noqa: F401 — 픽스처
from test_home_source import home  # noqa: F401 — 픽스처
from test_merge_worker import conn, repo  # noqa: F401 — 픽스처

OLD = f"refs/pc/{PC}/heads/main"


class Died(BaseException):
    """그 자리에서 전원이 나갔다."""


@pytest.fixture
def dead(home, q, lab, monkeypatch):  # noqa: F811
    """집 `w1` 을 죽이고(`die`) 옮기고(`move`) 되살린다(`back`)."""
    dead, said = home, []
    dead.said = said
    dead.link = {"name": PC, "alive": True, "state": pclink.LINKED, "holds": True, "met": "m1", "back": "b1", "permit": "x", "why": ""}
    dead.age = 25 * 60
    monkeypatch.setattr(pclink, "links", lambda: [dead.link])
    monkeypatch.setattr(pclink, "permit_age", lambda link: dead.age)
    monkeypatch.setattr(repohome, "_alert", lambda title, body, gist, kind="blocked": said.append((title, body)))
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda key=None: True)
    monkeypatch.setattr(sessguard, "away_why", lambda pc: "끊김" if pc == PC and dead.link["state"] != pclink.LINKED else "")
    monkeypatch.setattr(pcready, "takes", lambda pc, key: (pc in dead.fit, "모자라다"))
    dead.fit = ()
    if not q.conn.execute("SELECT 1 FROM pc WHERE name=?", (PC,)).fetchone():
        q.conn.execute("INSERT INTO pc(name, ssh, jobs, rank, created, updated) VALUES (?,?,'session',1,'','')", (PC, "me@w1"))
    q.conn.execute("UPDATE pc SET ssh='me@w1', jobs='session' WHERE name=?", (PC,))
    q.conn.commit()

    def rows():
        lab.home = repos.get(q.conn, "edge")["home"]
        return [({"key": "edge", "base": "main", "enabled": 1, "home": lab.home}, {"local_path": str(lab.far if config.MERGE_REPOS["edge"]["path"] == str(lab.far) else lab.hub)})]
    monkeypatch.setattr(config, "_registry_rows", rows)

    def reload():
        config.MERGE_REPOS["edge"]["home"] = repos.get(q.conn, "edge")["home"]
    monkeypatch.setattr(config, "repos_reload", reload)

    def call(pc, name, args, **kw):
        assert (pc, name) == (PC, "base")
        with home.at(PC):
            return errand._base(args)[1]
    monkeypatch.setattr(errand, "call", call)
    monkeypatch.setattr(errand.farside, "repo_path", lambda key: str(lab.far))

    def die():
        q.cut()
        dead.link.update(state="끊김")

    def facts(**more):
        lost = dead.link["state"] != pclink.LINKED
        return {PC: {"lost": lost, "age": dead.age, "hub": False, "on": "always", "hand": False, "pc_choice": "", "lent": False, "link": dead.link, **more}}

    def move(**more):
        got = facts(**more)
        if repohome.busy_with(q.conn, got):
            repohome.tend(q.conn, got, time.time())
        reload()
        return repos.get(q.conn, "edge")["home"]

    def back():
        q.join()
        dead.link.update(state=pclink.LINKED, back="b2")

    def hub():
        with home.at(""):
            return merge_worker.drain(repo="edge")

    def carried(rid, row_too=False, branches=("x",)):
        """이슈도 관제소 PC 로 옮겨 갔다 — 요청의 `pc` 는 옮기는 쪽이 먼저 고쳤거나(`row_too`) 아직이다."""
        tracker.pc_move_set(q.conn, PC, q.iid, to_pc="", done_at="2026-12-26T01:00:00", more=json.dumps({"branches": list(branches)}))
        q.conn.execute("INSERT INTO issue_session(issue_id, tmux, bg_id, pc, created, moved_at, moved_to) VALUES (?,'','aaaa1111',?,'2026-12-26T00:00:00','2026-12-26T01:00:00','')", (q.iid, PC))
        if row_too:
            q.conn.execute("UPDATE merge_request SET pc='' WHERE id=? AND state='approved'", (rid,))
        q.conn.commit()
    (lab.mirror / PC).mkdir(parents=True, exist_ok=True)
    with home.at(""):
        gather.pull("edge", PC)
    dead.die, dead.move, dead.back, dead.hub, dead.carried = die, move, back, hub, carried
    dead.times = lambda sha, at=None: _landings(at or lab.hub, sha)
    return dead


def _landings(top, sha):
    """그 커밋이 기준 브랜치의 첫 줄기에 들어온 횟수."""
    return sum(sha in line.split()[1:] or line.split()[0] == sha for line in _sh(top, "rev-list", "--first-parent", "--parents", "main").splitlines()
               if sha in line.split()[2:] or line.split()[0] == sha)


def ask(q, lab, name="x"):  # noqa: F811
    _at, sha = branch(lab, name, name)
    commit(lab.far, f"앞 {name}", name=f"ahead-{name}")
    gather.pull("edge", PC)
    return q.ask(name), sha


# ── 걸음마다 죽는다 ─────────────────────────────────────────────────────────

STEPS = ["gate", "before", "after", "after-heard", "row", "pushed", "pushed-heard", "done"]


def killed(dead, q, lab, monkeypatch, step):  # noqa: F811
    """집을 그 걸음에서 죽인다. `-heard` 는 관제소가 그 끝을 받은 뒤 죽은 것이다. 안 받은 채 올리기만 한 것은 옛 집에만 있어 새 집이 다시 한다."""
    ff, push, mark = merge_worker._git_merge_retrying_index_lock, merge_worker.run_push, merge_worker._mark

    def heard():
        with dead.at(""):
            gather.pull("edge", PC)

    def end():
        dead.die()
        raise Died

    def merge(path, *args, **kw):
        if path != str(lab.far):                        # 게이트의 임시 워크트리
            return ff(path, *args, **kw)
        if step == "before":
            end()
        got = ff(path, *args, **kw)
        if step == "after-heard":
            heard()
        if step in ("after", "after-heard"):
            end()
        return got

    def marked(c, i, state, *a, **k):
        got = mark(c, i, state, *a, **k)
        if state == "merged" and step == "row":
            heard()
            end()
        return got

    def pushes(spec):
        got = push(spec)
        assert got[0] == 0
        if step in ("pushed", "pushed-heard"):
            if step == "pushed-heard":
                heard()
            end()
        return got
    if step == "gate":
        q.todo = [end]
    with monkeypatch.context() as mp:
        mp.setattr(merge_worker, "_git_merge_retrying_index_lock", merge)
        mp.setattr(merge_worker, "_mark", marked)
        mp.setattr(merge_worker, "run_push", pushes)
        if step == "done":
            dead.drain()
            heard()
            dead.die()
        else:
            with pytest.raises(Died):
                dead.drain()
    q.todo = []


@pytest.mark.parametrize("step", STEPS)
def test_a_request_lands_exactly_once_wherever_the_home_died(dead, q, lab, monkeypatch, step):  # noqa: F811
    rid, sha = ask(q, lab)
    killed(dead, q, lab, monkeypatch, step)
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2027-01-01T00:00:00")     # 다시 만든 머지 커밋이 같은 초의 것이면 옛것과 글자까지 같다
    assert dead.move() == "", dead.said
    if step in ("before", "gate"):
        dead.hub()                                      # 옮기기 앞에 집었다 — 못 받아 기다린다
        assert q.req(rid)["state"] == "approved"
    dead.carried(rid, step in ("gate", "after"))
    for _ in range(3):
        out = dead.hub()
        assert "error" not in out and "uncertain_error" not in out and "push_error" not in out, out
    assert q.req(rid)["state"] == "merged", (q.req(rid), q.logs())
    assert dead.times(sha) == 1 and _landings(dead.origin, sha) == 1, "새 집과 원격에 한 번"
    assert dead.tip(lab.hub) == _sh(dead.origin, "rev-parse", "main").strip()
    assert not q.conn.execute("SELECT key FROM setting WHERE key LIKE 'merge.unpushed.%' OR key LIKE 'repo.home_taken.%' OR key LIKE 'repo.home_found.%'").fetchall()
    # 옛 집이 돌아온다. 격리가 끝나기 앞에는 안 건드린다
    was = dead.tip()
    dead.back()
    with dead.at(""):
        dead.move()
        assert dead.tip() == was and quarantine.holding(PC, "me@w1") == [PC]
        assert quarantine.remove(PC, [])
        dead.move()
    assert dead.tip() == dead.tip(lab.hub) and not q.conn.execute("SELECT 1 FROM setting WHERE key LIKE 'repo.home_left.%'").fetchone(), dead.said
    if step == "after":
        kept = [r for r in lab.refs(f"refs/pc/{PC}/left/").values()]
        assert kept == [was] and any("되감고" in b for _t, b in dead.said)
    else:
        assert not lab.refs(f"refs/pc/{PC}/left/")
    assert not dead.drain().get("merged"), "옛 집은 이제 집이 아니다"


def test_a_landing_nobody_received_is_told_with_its_number(dead, q, lab, monkeypatch):  # noqa: F811
    """머지됨을 적은 뒤 관제소가 받기 앞, 밀기 앞에 죽었다."""
    rid, sha = ask(q, lab)
    monkeypatch.setattr(merge_worker, "run_push", lambda spec: (_ for _ in ()).throw(Died()))
    with pytest.raises(Died):
        dead.drain()
    dead.die()
    assert q.req(rid)["state"] == "merged" and dead.move() == ""
    dead.hub()
    dead.move()
    dead.move()
    lost = [b for t, b in dead.said if "잃었다" in t]
    assert len(lost) == 1 and f"큐 {rid}" in lost[0] and dead.times(sha) == 0
    assert any(t.startswith("[머지 잃음]") for t in q.logs()) and not merge_worker.unpushed(q.conn, "edge")


def test_apart_from_the_remote_is_told_and_never_merged(dead, q, lab):  # noqa: F811
    rid, _sha = ask(q, lab)
    other = dead.origin.parent / "mate"
    git(lab.far, "push", "-q", "origin", f"{lab.first}:refs/heads/main")
    git(lab.root, "clone", "-q", str(dead.origin), str(other))
    theirs = commit(other, "팀원", name="mate")
    git(other, "push", "-q", "origin", "HEAD:main")
    dead.die()
    want = lab.ref(OLD)
    q.conn.execute("UPDATE merge_request SET state='cancelled' WHERE id=?", (rid,))
    q.conn.commit()
    assert dead.move() == "" and dead.hub()["merged"] == 0
    dead.move()
    dead.move()
    assert dead.tip(lab.hub) == want and _sh(dead.origin, "rev-parse", "main").strip() == theirs
    assert [t for t, _b in dead.said if "갈라졌다" in t] == ["edge 의 기준 브랜치가 갈라졌다"]


def test_nothing_lands_until_the_remote_answered(dead, q, lab, monkeypatch):  # noqa: F811
    rid, sha = ask(q, lab)
    dead.die()
    dead.carried(rid)
    assert dead.move() == ""
    dead.origin.rename(dead.origin.with_name("gone"))
    out = dead.hub()
    assert "넘겨받았는데" in out["skipped"] and q.req(rid)["state"] == "approved" and merge_worker.unpushed_lanes(q.conn) == ["edge"]
    repohome.tend(q.conn, {}, time.time() + 1000)
    repohome.tend(q.conn, {}, time.time() + 2000)
    assert [t for t, _b in dead.said].count("edge 의 머지가 섰다") == 1
    dead.origin.with_name("gone").rename(dead.origin)
    assert dead.hub()["merged"] == 1 and dead.times(sha) == 1 and merge_worker.unpushed_lanes(q.conn) == []


# ── 옮기나 ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("more, why", [({"age": 60}, ""), ({"hub": True}, ""), ({"pc_choice": "wait"}, ""), ({"age": "unknown"}, ""),
                                       ({"on": "sometimes"}, "가끔"), ({"age": None, "hand": True}, "사람이 고르게")])
def test_it_stays_when_the_issues_would_stay(dead, q, more, why):  # noqa: F811
    dead.die()
    with dead.at(""):
        assert dead.move(**more) == PC and dead.move(**more) == PC
    assert len(dead.said) == bool(why) and all(why in b for _t, b in dead.said)
    assert not quarantine.names() and not merge_worker.unpushed_lanes(q.conn)


def test_a_person_moves_the_home_of_a_pc_that_has_no_permit(dead, q):  # noqa: F811
    dead.die()
    dead.age = None
    tracker.pc_move_set(q.conn, PC, 0, choice="seen", by="나", at="2026-12-26T00:00:00", lost_at=pcmove._tie(dead.link))
    q.conn.commit()
    with dead.at(""):
        assert dead.move(hand=True, pc_choice="seen") == ""


def test_nobody_can_take_it_is_said_once_per_outage(dead, q, lab):  # noqa: F811
    dead.die()
    (lab.hub / "a").write_text("손댄 것") if (lab.hub / "a").exists() else git(lab.hub, "checkout", "-q", "--detach")
    with dead.at(""):
        assert dead.move() == PC and dead.move() == PC
    assert len(dead.said) == 1 and "받을 PC 가 없다" in dead.said[0][1] and not quarantine.names()
    dead.link["back"] = "b9"
    with dead.at(""):
        dead.move()
    assert len(dead.said) == 2


def test_back_at_the_last_moment_stops_it(dead, q, monkeypatch):  # noqa: F811
    """격리 파일을 적는 사이에 돌아왔다."""
    dead.die()
    add = quarantine.add

    def late(pc, sids, **kw):
        add(pc, sids, **kw)
        dead.back()
    monkeypatch.setattr(quarantine, "add", late)
    with dead.at(""):
        assert dead.move() == PC
    assert not quarantine.names() and not dead.said


def test_what_the_old_home_only_has_is_not_rewound_over_dirt(dead, q, lab):  # noqa: F811
    dead.die()
    with dead.at(""):
        assert dead.move() == ""
    out = dead.hub()
    assert "skipped" not in out, out
    extra = commit(lab.far, "옛 집만의 것", name="extra")
    (lab.far / "extra").write_text("커밋 안 한 것")
    dead.back()
    quarantine.remove(PC, [])
    dead.said.clear()
    with dead.at(""):
        for _ in range(4):
            dead.move()
        assert dead.tip() == extra and (lab.far / "extra").read_text() == "커밋 안 한 것"
        assert [t for t, _b in dead.said] == ["돌아온 집을 못 맞췄다"]
        assert list(lab.refs(f"refs/pc/{PC}/left/").values()) == [extra]
        git(lab.far, "checkout", "-q", "extra")
        dead.move()
    assert dead.tip() == dead.tip(lab.hub) and len(dead.said) == 2


def test_the_hub_measures_the_end_it_received(dead, q, lab, monkeypatch):  # noqa: F811
    end = commit(lab.far, "집의 착지", name="landed")
    with dead.at(""):
        assert maincheck._elsewhere(str(lab.hub)) == "" and dead.tip(lab.hub) == end
        commit(lab.far, "또", name="again")
        dead.die()
        assert maincheck._elsewhere(str(lab.hub)) == "", "끊긴 집은 마지막으로 받은 끝을 잰다"
        commit(lab.hub, "여기만의 것", name="own")
        assert "못 따라갔다" in maincheck._elsewhere(str(lab.hub))
    config.MERGE_REPOS["edge"]["home"] = ""
    with dead.at("w2"):
        assert "관제소 PC 가 잰다" in maincheck._elsewhere(str(lab.far))


def test_a_push_session_left_on_the_dead_home_does_not_hold_it(monkeypatch):
    import batch
    import dispatch
    row = {"id": "aaaa1111", "pc": PC, "lost": True, "state": "working"}
    monkeypatch.setattr(dispatch, "agents", lambda: [row])
    monkeypatch.setattr(batch, "catalog_job_id", lambda job: 1)
    monkeypatch.setattr(batch, "_launch_unsure", lambda jid: "")
    monkeypatch.setattr(batch, "push_session_state", lambda jid, agents: (next((a["id"] for a in agents()), ""), ""))
    spec = {"push": {"how": "batch", "job": "x"}}
    assert repohome._pushing("edge", spec) and not repohome._pushing("edge", spec, PC) and repohome._pushing("edge", spec, "w2")


def test_another_worker_takes_it_before_the_hub(dead, q, lab, w2, monkeypatch):  # noqa: F811
    """뒤처진 새 집을 관제소가 받아 둔 끝까지 당긴 뒤에 옮긴다."""
    end = commit(lab.far, "집의 착지", name="landed")
    with dead.at(""):
        gather.pull("edge", PC)
    dead.die()
    far2 = lab.root / "far2"

    def call(pc, name, args, **kw):
        assert (pc, name) == ("w2", "base")
        return {"why": gather.follow_base(str(far2), "main", args["sha"])}
    monkeypatch.setattr(errand, "call", call)
    q.conn.execute("INSERT OR REPLACE INTO pc(name, ssh, jobs, rank, created, updated) VALUES ('w2','me@w2','session',2,'','')")
    q.conn.commit()
    dead.fit = ("w2",)
    git(far2, "remote", "set-url", "origin", str(dead.origin))
    with dead.at(""):
        assert dead.move() == "w2", dead.said
    assert lab.ref(HEADS + "main", far2) == end and [t for t, _b in dead.said] == ["저장소의 집을 옮겼다"]


def test_a_quarantine_with_nothing_to_stop_opens_after_one_fresh_list(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    quarantine.add(PC, [], target="me@w1")
    lists = [None, []]
    monkeypatch.setattr(quarantine, "_fresh", lambda *a: lists.pop(0))
    assert quarantine.holding(PC) == [PC] and "산 목록이 안 와" in quarantine.clear(PC, "me@w1", None)
    assert quarantine.clear(PC, "me@w1", None) == "" and not quarantine.names()
