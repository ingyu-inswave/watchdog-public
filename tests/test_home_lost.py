"""넘겨받은 집에 없는 착지와, 집이 거듭 옮겨질 때(이슈 #20676 판 7) — 잃은 것은 번호로 알리고, 어디서 끊겨도 요청은 한 번만 들어간다."""
import datetime as dt
import io
import json
import sqlite3
import time
import urllib.parse

import pytest

import batch
import config
import dispatch
import errand
import gather
import merge_worker
import mergehome
import owner
import pclink
import quarantine
import repohome
import repos
import tracker
from test_far_merge import q, w2  # noqa: F401 — 픽스처
from test_farside import commit, git
from test_gather import PC, lab  # noqa: F401 — 픽스처
from test_home_adopt import STEPS, Died, _landings, ask, dead, killed  # noqa: F401 — 픽스처
from test_home_source import home  # noqa: F401 — 픽스처
from test_merge_worker import conn, repo  # noqa: F401 — 픽스처


@pytest.fixture
def two(dead, q, lab, w2, monkeypatch):  # noqa: F811
    """집을 다른 작업자 `w2` 로 옮기고(`to_w2`) 거기서 돌리고(`drain`) 그것도 죽인다(`die`)."""
    far2, hub_call = lab.root / "far2", errand.call

    def rows():
        me = owner.pc_name()
        at = far2 if me == "w2" else lab.far if me == PC else lab.hub
        return [({"key": "edge", "base": "main", "enabled": 1, "home": repos.get(q.conn, "edge")["home"]}, {"local_path": str(at)})]

    def call(pc, name, args, **kw):
        if pc == PC:
            return hub_call(pc, name, args, **kw)
        return {"why": gather.follow_base(str(far2), "main", args["sha"])}

    def request(name, path, *, data=None, timeout=15, **_kw):
        with dead.at(""):
            code, obj = mergehome.handle_api(path.removeprefix("api/gather/"), urllib.parse.parse_qs(urllib.parse.urlencode(data)), "w2")
        assert code == 200, obj
        return io.BytesIO(json.dumps(obj).encode())

    def to_w2():
        q.conn.execute("INSERT OR REPLACE INTO pc(name, ssh, jobs, rank, created, updated) VALUES ('w2','me@w2','session',2,'','')")
        q.conn.commit()
        dead.fit = ("w2",)
        git(far2, "remote", "set-url", "origin", str(dead.origin))
        for k in ("name", "email"):
            git(far2, "config", f"user.{k}", "t@t")
        with dead.at(""):
            assert dead.move() == "w2", dead.said
            gather.pull("edge", "w2")

    def drain():
        with dead.at("w2") as mp:
            mp.setitem(config.MERGE_REPOS["edge"], "path", str(far2))
            out = merge_worker.drain(repo="edge")
        with dead.at(""):
            gather.pull("edge", "w2")
        return out

    def die():
        link = {**dead.link, "name": "w2", "state": "끊김"}
        monkeypatch.setattr(pclink, "links", lambda: [dead.link, link])
        dead.fit = ()
        with dead.at(""):
            repohome.tend(q.conn, {"w2": {"lost": True, "age": 1500, "hub": False, "on": "always", "hand": False, "pc_choice": "", "lent": False, "link": link}}, time.time())
        config.repos_reload()
        assert repos.get(q.conn, "edge")["home"] == "", dead.said
    monkeypatch.setattr(config, "_registry_rows", rows)
    monkeypatch.setattr(errand, "call", call)
    monkeypatch.setattr(config, "cli_request", request)
    dead.to_w2, dead.w2_drain, dead.w2_die, dead.far2 = to_w2, drain, die, far2
    return dead


def keys(q):  # noqa: F811
    return [r[0] for r in q.conn.execute("SELECT key FROM setting WHERE key LIKE 'merge.unpushed.%' OR key LIKE 'repo.home_taken.%' OR key LIKE 'repo.home_found.%'")]


# ── 집이 거듭 옮겨진다 ──────────────────────────────────────────────────────

@pytest.mark.parametrize("dies", [False, True])
@pytest.mark.parametrize("step", STEPS)
def test_it_lands_once_when_a_worker_takes_over_and_when_that_one_dies_too(two, q, lab, monkeypatch, step, dies):  # noqa: F811
    """새 집이 작업자다. `dies` 면 그것이 첫 일을 하기 앞에 죽어 관제소 PC 가 이어받는다."""
    rid, sha = ask(q, lab)
    killed(two, q, lab, monkeypatch, step)
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2027-01-01T00:00:00")
    two.to_w2()
    if dies:
        two.w2_die()
    drain, top = (two.hub, lab.hub) if dies else (two.w2_drain, two.far2)
    if step in ("before", "gate"):
        drain()
        assert q.req(rid)["state"] == "approved"
    two.carried(rid, step in ("gate", "after"))
    if not dies:                                       # 관제소의 브랜치가 `w2` 로 간다 — 옛 집에서 받아 둔 이름과 안 겹치게
        for kind in ("shown", "moving"):
            git(lab.hub, "update-ref", "-d", f"refs/pc/{PC}/{kind}/x")
    for _ in range(3):
        out = drain()
        assert "error" not in out and "uncertain_error" not in out and "push_error" not in out, out
    assert q.req(rid)["state"] == "merged", (q.req(rid), q.logs())
    assert two.times(sha, top) == 1 and _landings(two.origin, sha) == 1
    assert two.tip(top) == two.tip(two.origin) and not keys(q)


def test_the_mark_of_the_next_home_is_not_erased(dead, q, lab, monkeypatch):  # noqa: F811
    """새 집이 원격을 받는 사이에 집이 또 옮겨졌다. 다음 새 집은 원격과 견준 뒤에 올려야 한다."""
    ask(q, lab)
    dead.die()
    assert dead.move() == ""
    mark, git_ = json.dumps({"from": ["w9"], "to": "w3", "at": time.time(), "base": "x"}), merge_worker._git

    def late(path, *args, **kw):
        got = git_(path, *args, **kw)
        if args[:1] == ("fetch",):
            q.conn.execute("UPDATE repo SET home='w3' WHERE key='edge'")
            q.conn.execute("UPDATE setting SET value=? WHERE key=?", (mark, merge_worker.TAKEN + "edge"))
            q.conn.commit()
        return got
    with monkeypatch.context() as mp, dead.at(""):
        mp.setattr(merge_worker, "_git", late)
        assert "바뀌었다" in merge_worker._take_over(q.conn, "edge")
        mp.setattr(merge_worker, "_look_over", lambda *a: ("못 받았다", None))
        assert "못 받았다" in merge_worker._take_over(q.conn, "edge")
    assert q.conn.execute("SELECT value FROM setting WHERE key=?", (merge_worker.TAKEN + "edge",)).fetchone()[0] == mark


def test_the_new_home_still_compares_after_the_dead_pc_was_removed(dead, q, lab):  # noqa: F811
    """등록과 거울이 없어져 「다른 PC 가 없는 관제소」가 됐다. 5분 점검이 안 도니 잃은 것도 여기서 알린다."""
    rid, _sha = ask(q, lab)
    killed_after_row(dead)
    assert dead.move() == ""
    dead.said.clear()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(mergehome, "_others", lambda: False)
        dead.hub()
    assert not keys(q) and [t for t, _b in dead.said] == ["edge 의 머지 1건을 잃었다"] and f"큐 {rid}" in dead.said[0][1]


# ── 잃은 착지 ───────────────────────────────────────────────────────────────

def killed_after_row(dead):  # noqa: F811
    """머지됨을 적은 뒤, 밀기 앞에 죽었다. 관제소는 못 받았다."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(merge_worker, "run_push", lambda spec: (_ for _ in ()).throw(Died()))
        with pytest.raises(Died):
            dead.drain()
    dead.die()


def lost(dead):  # noqa: F811
    return [b for t, b in dead.said if "잃었다" in t]


@pytest.mark.parametrize("pushes", [True, False])
def test_a_landing_of_days_ago_is_told_too(dead, q, lab, pushes):  # noqa: F811
    """사람이 며칠 뒤에 「옮긴다」를 골랐다. `pushes` 가 거짓이면 머지 뒤에 바로 안 미는 저장소라 밀 것의 행이 없다."""
    rid, _sha = ask(q, lab)
    killed_after_row(dead)
    old = (dt.datetime.now() - dt.timedelta(days=9)).isoformat(timespec="seconds")
    q.conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (old, rid))
    q.conn.execute("UPDATE work SET created=?, updated=?", (old, old))
    if not pushes:
        q.conn.execute("DELETE FROM setting WHERE key LIKE 'merge.unpushed.%'")
    q.conn.commit()
    assert dead.move() == ""
    dead.hub()
    dead.move()
    dead.move()
    assert len(lost(dead)) == 1 and f"큐 {rid}" in lost(dead)[0] and not keys(q)


def test_a_landing_lost_two_homes_ago_is_told(two, q, lab):  # noqa: F811
    rid, _sha = ask(q, lab)
    killed_after_row(two)
    q.conn.execute("DELETE FROM setting WHERE key LIKE 'merge.unpushed.%'")
    q.conn.commit()
    two.to_w2()
    two.w2_die()
    two.hub()
    two.move()
    assert len(lost(two)) == 1 and f"큐 {rid}" in lost(two)[0] and f"w2 · {PC}" in lost(two)[0]


@pytest.mark.parametrize("again", [False, True])
def test_the_rewound_home_names_the_landings_only_it_had(dead, q, lab, again):  # noqa: F811
    """`again` 은 알림을 보고 그 브랜치를 다시 등록해 이미 들어간 것이다."""
    rid, sha = ask(q, lab)
    killed_after_row(dead)
    assert dead.move() == ""
    dead.hub()
    if again:
        git(lab.hub, "merge", "-q", "--no-ff", "--no-edit", f"refs/pc/{PC}/heads/x")
        assert dead.times(sha) == 1
    dead.back()
    quarantine.remove(PC, [])
    with dead.at(""):
        dead.move()
    text = next(b for t, b in dead.said if t == "돌아온 집을 맞췄다")
    assert (f"큐 {rid}" in text) == (not again) == ("볼 것이 없다" not in text), text
    assert dead.tip() == dead.tip(lab.hub)


@pytest.mark.parametrize("waiting", [False, True])
def test_a_landing_registered_again_is_not_told_lost(dead, q, lab, waiting):  # noqa: F811
    """다시 등록해 들어간 뒤에 옛 PC 가 또 집이었다가 끊겼다. `waiting` 은 옛 착지의 밀 것의 행이 남은 것이다."""
    rid, _sha = ask(q, lab)
    killed_after_row(dead)
    assert dead.move() == ""
    dead.hub()
    dead.move()
    assert len(lost(dead)) == 1
    git(lab.hub, "merge", "-q", "--no-ff", "--no-edit", f"refs/pc/{PC}/heads/x")
    dead.said.clear()
    rows = [(merge_worker.TAKEN + "edge", json.dumps({"from": [PC], "to": "", "at": time.time(), "base": ""}), tracker._now())]
    if waiting:
        rows.append((f"{merge_worker.UNPUSHED}{rid}", json.dumps({"repo": "edge", "home": PC}), tracker._now()))
    q.conn.executemany(tracker._SETTING_PUT, rows)
    q.conn.commit()
    dead.hub()
    assert not lost(dead) and not keys(q)


# ── 알림과 점검 ─────────────────────────────────────────────────────────────

def test_the_move_is_told_even_if_it_died_right_after_writing(dead, q, monkeypatch):  # noqa: F811
    dead.die()
    reload = config.repos_reload

    def boom():
        reload()
        raise Died
    with monkeypatch.context() as mp, dead.at(""):
        mp.setattr(config, "repos_reload", boom)
        with pytest.raises(Died):
            dead.move()
    assert repos.get(q.conn, "edge")["home"] == "" and not dead.said
    with dead.at(""):
        dead.move()
        dead.move()
    assert [t for t, _b in dead.said] == ["저장소의 집을 옮겼다"]


def test_a_mark_the_new_home_erased_while_telling_stays_erased(dead, q, monkeypatch):  # noqa: F811
    dead.die()
    dead.move()
    said = []

    def alert(title, *a, **k):
        said.append(title)
        dead.hub()
    monkeypatch.setattr(repohome, "_alert", alert)
    repohome.tend(q.conn, {}, time.time() + 1000)
    assert said == ["edge 의 머지가 섰다"] and not keys(q)


def test_the_check_does_not_wake_for_a_home_that_is_still_gone(dead, q):  # noqa: F811
    dead.die()
    with dead.at(""):
        dead.move()
    dead.hub()
    assert not repohome.busy_with(q.conn, {PC: {"lost": True}})
    assert repohome.busy_with(q.conn, {PC: {"lost": False}}) and repohome.busy_with(q.conn, {}), "돌아왔거나 등록에서 빠졌다"


def test_a_push_session_of_the_dead_home_is_stopped_when_it_returns(dead, q, monkeypatch):  # noqa: F811
    row = {"id": "aaaa1111", "sid": "aaaa1111-2222", "pc": PC, "lost": True, "state": "working"}
    config.MERGE_REPOS["edge"]["push"] = {"how": "batch", "job": "x"}
    monkeypatch.setattr(dispatch, "agents", lambda: [row, {**row, "id": "cccc3333", "sid": "cccc3333-1"}])
    monkeypatch.setattr(batch, "catalog_job_id", lambda job: 1)
    monkeypatch.setattr(batch, "_launch_unsure", lambda jid: "")
    monkeypatch.setattr(batch, "push_session_state", lambda jid, agents: (next((a["id"] for a in agents()), ""), ""))
    dead.die()
    add = quarantine.add
    with monkeypatch.context() as mp, dead.at(""):
        mp.setattr(quarantine, "add", lambda *a, **k: (add(*a, **k), dead.back()))
        assert dead.move() == PC and not quarantine.names(), "돌아왔으면 줄도 거둔다"
    dead.die()
    with dead.at(""):
        assert dead.move() == "", dead.said
    assert [s["bg"] for s in quarantine.read(PC)["sids"]] == ["aaaa1111"]


@pytest.mark.parametrize("had", [[], [{"sid": "z", "bg": "z", "issue": 3}]])
def test_a_move_that_could_not_be_written_takes_the_push_session_back(dead, q, monkeypatch, had):  # noqa: F811
    row = {"id": "aaaa1111", "sid": "aaaa1111-2222", "pc": PC, "lost": True, "state": "working"}
    config.MERGE_REPOS["edge"]["push"] = {"how": "batch", "job": "x"}
    monkeypatch.setattr(dispatch, "agents", lambda: [row])
    monkeypatch.setattr(batch, "catalog_job_id", lambda job: 1)
    monkeypatch.setattr(batch, "push_session_state", lambda jid, agents: (next((a["id"] for a in agents()), ""), ""))
    if had:
        quarantine.add(PC, had, target="me@w1")
    dead.die()
    with monkeypatch.context() as mp, dead.at(""):
        mp.setattr(repos, "set_home", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
        assert dead.move() == PC
    assert [s["bg"] for s in (quarantine.read(PC) or {}).get("sids", ())] == [s["bg"] for s in had]


def test_an_alert_that_failed_once_is_told_on_the_next_pass(dead, q, lab, monkeypatch):  # noqa: F811
    """다른 PC 가 다 빠진 관제소에는 5분 점검이 없다. 못 알려도 머지는 간다."""
    rid, _sha = ask(q, lab)
    killed_after_row(dead)
    assert dead.move() == ""
    dead.said.clear()
    monkeypatch.setattr(mergehome, "_others", lambda: False)
    with monkeypatch.context() as mp:
        mp.setattr(repohome, "_alert", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("알림이 졌다")))
        dead.hub()
    assert not dead.said and keys(q)
    dead.hub()
    assert [t for t, _b in dead.said] == ["edge 의 머지 1건을 잃었다"] and f"큐 {rid}" in dead.said[0][1] and not keys(q)


@pytest.mark.parametrize("together", [False, True])
def test_the_lost_alert_says_what_the_returned_pc_will_do(dead, q, lab, monkeypatch, together):  # noqa: F811
    rid, _sha = ask(q, lab)
    if together:
        monkeypatch.setattr(gather, "shared", lambda repo: ["x"])
    q.conn.execute(tracker._SETTING_PUT, (merge_worker.FOUND + "edge", json.dumps({"from": [PC], "to": "", "at": 0, "apart": None, "lost": [rid]}), tracker._now()))
    q.conn.commit()
    repohome.tell_found(q.conn)
    assert ("합친다" in lost(dead)[0]) == together == ("따로 남기고" not in lost(dead)[0])


# ── 모든 PC 가 함께 쓰는 저장소 ─────────────────────────────────────────────

def test_a_shared_repo_is_joined_and_never_rewound(dead, q, lab, monkeypatch):  # noqa: F811
    dead.die()
    with dead.at(""):
        assert dead.move() == ""
    dead.hub()
    mine = commit(lab.far, "그 PC 의 설정", name="own-setting")
    dead.back()
    quarantine.remove(PC, [])
    dead.said.clear()
    led = []
    monkeypatch.setattr(gather, "shared", lambda repo: ["true"])
    monkeypatch.setattr(gather, "lead", lambda key, pc, **kw: led.append(pc) or "")
    with dead.at(""):
        dead.move()
    assert led == [PC] and dead.tip() == mine and not dead.said and not lab.refs(f"refs/pc/{PC}/left/")
    assert not repohome.busy_with(q.conn, {PC: {"lost": False}})


@pytest.mark.parametrize("ahead", [False, True])
def test_a_shared_repo_moves_to_a_home_that_holds_more(dead, q, lab, monkeypatch, ahead):  # noqa: F811
    """합치는 관제소 PC 는 보통 옛 집보다 앞서 있다. `ahead` 가 거짓이면 받아 둔 것을 아직 안 합쳤다."""
    end = commit(lab.far, "옛 집의 것", name="theirs")
    with dead.at(""):
        gather.pull("edge", PC)
    if not ahead:
        git(lab.hub, "reset", "-q", "--hard", lab.first)
    own = commit(lab.hub, "관제소만의 것", name="own")
    monkeypatch.setattr(gather, "shared", lambda repo: ["true"])
    monkeypatch.setattr(gather, "_join", lambda repo, cmd, sha, there, here, sec: git(lab.hub, "merge", "-q", "--no-edit", sha) and "" or "")
    dead.die()
    with dead.at(""):
        assert dead.move() == "", dead.said
    for one in (end, own):
        git(lab.hub, "merge-base", "--is-ancestor", one, "main")
