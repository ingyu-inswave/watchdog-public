"""이슈 #20676 판 8 — 사본으로 관제소를 켜기. 진짜 `consolecopy` 가 보낸 사본에서 관제소를 세운다. systemd 와 다리는 대역이다."""
import contextlib
import json
import os
import shutil
import subprocess
import time

import pytest

import config
import console_move
import consolecopy as cc
import copywatch
import fromcopy
import front
import hold
import hubturn
import merge_worker
import mirror
import owner
import pcagent
import pclink
import pcs
import seat
import sessguard
import tracker
from helpers import git_commit, git_tester as git
from test_consolecopy import TARGET, put, w  # noqa: F401 — `w` 는 픽스처다

pytestmark = pytest.mark.skipif(not shutil.which("rsync"), reason="rsync 없음")
SITE = '[tls]\ncert = "~/.watchdog/tls/box.crt"\nkey = "~/.watchdog/tls/box.key"\n[console]\nbind = "192.0.2.8"\n[paths]\ndeploy_dir = "~/console-app"\ncli_bin = "~/git/app/bin"\n[plugins.webpush]\nserver = "http://127.0.0.1:1"\n'


class Boom(BaseException):
    """여기서 죽었다."""


class New:
    """사본 PC(lg). 부른 것과 그때 멈춤이 걸려 있었는지를 적는다."""
    def __init__(self, top, w, mp):
        self.home, self.root, self.w, self.mp = top, top / ".watchdog", w, mp
        self.calls, self.up, self.die, self.live, self.here = [], [], None, {}, {}

    def call(self, code, words, ask):
        name = words[-1]
        if name in ("start", "smoke", "sessions", "merges", "resume", "go"):
            assert hold.why() and owner.state().here, name
        if self.die == (name, "before"):
            raise Boom
        got = {"ok": True, **fromcopy.CHILD[name](ask)} if words[0] == "fromcopy.py" else seat.call(name, ask)
        self.calls.append(name)
        if not got["ok"]:
            raise fromcopy.Refused(got["why"])
        if self.die == (name, "after"):
            raise Boom
        return got

    def ssh(self, target):
        """새 자리의 `ssh -G`. `here` 에 없는 이름은 그 글자 그대로 풀린다."""
        user, _at, host = target.rpartition("@")
        return {"user": user or "me", "hostname": host.lower(), "port": "22", **self.here.get(host, {})}

    def run(self, *more):
        return fromcopy.main(["--from-copy", "--copy", str(self.w.pc.copy), *more])

    def book(self):
        return json.loads((self.root / "move" / "copy.json").read_text())

    def conn(self):
        return contextlib.closing(tracker.connect(str(self.root / "tracker.db")))


@pytest.fixture
def new(w, tmp_path, monkeypatch):  # noqa: F811
    for n in ("console.py", "pclink.py", "dbdoor.py", "pcagent.py", "bin/deploy-console"):
        put(w.repo / n, "x = 1\n")
    git(w.repo, "add", "-A")
    git_commit(w.repo, "관제소의 코드")
    git(w.repo, "branch", "side")
    put(w.wd / "site.toml", SITE)
    put(w.wd / "app-console-id", "app-1")
    put(w.wd / "timers-off.json", "[]")
    w.issues = [w.issue() for _ in range(3)]
    with contextlib.closing(w.conn()) as c:
        t = "2026-12-20T10:00:00"
        c.execute("DELETE FROM pc")
        for name, ssh, jobs in (("tower", "local", "session"), ("lg", TARGET, "session"), ("w2", "me@w2", "session")):
            c.execute("INSERT INTO pc(name, ssh, jobs, session_slots, created, updated) VALUES (?,?,?,2,?,?)", (name, ssh, jobs, t, t))
        c.commit()
    w.set_pc("lg")
    for k, v in (("reach", lambda conn: "me@192.0.2.8"), ("units", lambda: {"batch.timer": {"enabled": True}, "talk-index.timer": {"enabled": False}}),
                 ("_code_commit", lambda: git(w.repo, "rev-parse", "HEAD").strip())):
        monkeypatch.setattr(cc, k, v)
    with contextlib.closing(w.conn()) as c:
        cc.place_secrets(c, "lg", TARGET, now=time.time(), only_changed=False)
    ok, line = w.send(time.time() - 600)
    assert ok, line
    n = New(tmp_path / "new", w, monkeypatch)
    (n.root / "run").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(n.home))
    monkeypatch.setenv("WATCHDOG_HOME", str(n.root))
    monkeypatch.setenv("WATCHDOG_SITE", str(n.root / "site.toml"))
    monkeypatch.setattr(config, "PC_SSH_KEY", str(n.home / ".ssh" / "id_pc"))
    monkeypatch.setattr(config, "TOKEN_PATH", str(n.root / "token"))
    monkeypatch.setattr(tracker, "DB_PATH", str(n.root / "tracker.db"))
    monkeypatch.setattr(seat, "_systemctl", lambda a: n.up.append(a) or (0, {"is-active": "inactive", "is-enabled": "disabled"}.get(a[0], "")))
    monkeypatch.setattr(pclink, "settle", lambda **k: "")
    monkeypatch.setattr(pclink, "_linked", lambda: [])
    monkeypatch.setitem(seat.VERBS, "smoke", lambda ask: {"screens": []})
    monkeypatch.setattr(front, "here", lambda bind: False)
    monkeypatch.setattr(copywatch, "answers", lambda door: False)
    monkeypatch.setattr(fromcopy, "call", n.call)
    monkeypatch.setattr(fromcopy, "unit_texts", lambda code, site: {u: "[Unit]\n" for u in seat.homefiles.UNITS})
    monkeypatch.setattr(fromcopy, "_ssh", n.ssh)
    monkeypatch.setattr(fromcopy, "POLL_SEC", 0)
    monkeypatch.setattr(sessguard, "registry_rows", lambda: [])
    monkeypatch.setattr(mirror, "live", lambda pc: n.live.get(pc) or mirror.Live(pc, None, None, True, ""))
    owner.write(False, 4, m_owner(w), root=str(n.root))
    return n


def m_owner(w):  # noqa: F811
    return w.manifest()["owner"]["name"]


def heard(*rows):
    return mirror.Live("w2", [dict(mirror.ROW_CELLS, **r) for r in rows], 0, False, "b")


def tree(top):
    return sorted(os.path.relpath(os.path.join(d, f), top) for d, _s, fs in os.walk(top) for f in fs)


def test_the_console_stands_up_from_a_real_copy(new, capsys):
    a, b, _c = new.w.issues
    new.live["w2"] = heard({"sid": "s-1", "bg": "aaaa1111", "name": f"#{a} 이슈"}, {"sid": "s-2", "bg": "bbbb2222", "name": "이름 없는 대화"})
    with contextlib.closing(tracker.connect(os.path.join(new.w.pc.copy, "db/cur/tracker.db"))) as c:
        before = dict(c.execute("SELECT name, seq FROM sqlite_sequence"))
    assert new.run() == 0, capsys.readouterr().err
    said, r = capsys.readouterr().out, new.root
    assert owner.state().here and owner.state().gen == 5 and not hold.why()
    book = new.book()
    assert [s["name"] for s in book["steps"]] == list(fromcopy.STEPS) and book["end"] == "done" and (book["from"], book["to"], book["waiting"]) == ("tower", "lg", [])
    assert (r / "app-console-id").read_text() == "app-1" and (r / "files" / "1" / "첨부.txt").exists() and (r / "timers-off.json").exists()
    assert (r / "token").stat().st_mode & 0o777 == 0o600 and (new.home / ".ssh" / "id_pc").exists()
    local = (r / "site.local.toml").read_text()
    assert 'bind = "127.0.0.1"' in local and 'redirect = "https://192.0.2.8:8097"' in local and "device_prefix" in local
    assert (new.home / "console-app" / "console.py").exists() and json.loads((new.home / "console-app" / "DEPLOYED_FROM").read_text())["sha"] == book_sha(new)
    repo = new.home / "git" / "app"
    assert git(repo, "branch", "--format=%(refname:short)").split() == ["main"] and git(repo, "rev-parse", "refs/pc/tower/heads/side")
    assert (new.home / ".local/share/watchdog-pc/pcagent.py").read_bytes() == open(pcagent.__file__, "rb").read()
    with new.conn() as c:
        assert {x["name"]: x["ssh"] for x in pcs.rows(c)} == {"tower": "me@192.0.2.8", "lg": "local", "w2": "me@w2"}
        row = c.execute("SELECT * FROM issue_session WHERE issue_id=? AND bg_id='aaaa1111'", (a,)).fetchone()
        assert row["pc"] == "w2"
        after = dict(c.execute("SELECT name, seq FROM sqlite_sequence"))
        assert after["issue"] >= before["issue"] + 1000 and tracker.create(c, "새 이슈", size="S") > before["issue"] + 1000
    assert "이름 없는 대화: 이름에 이슈 번호가 없다" in said and "--join" in said
    assert ["start", "batch.timer"] in new.up and not any("talk-index.timer" in x for x in new.up if x[0] in ("start", "enable"))
    assert new.run() == 1 and "벌써 관제소다" in capsys.readouterr().err


def book_sha(new):
    return new.w.manifest()["code"]


@pytest.mark.parametrize("breaks, why", [
    (lambda c: (c / "manifest.json").unlink(), "요약"),
    (lambda c: (c / "db/cur/tracker.db").write_bytes((c / "db/cur/tracker.db").read_bytes()[:70000]), "DB tracker.db 이 깨졌다"),
    (lambda c: shutil.rmtree(c / "state" / "files"), "상태 files"),
    (lambda c: (c / "secrets" / "tls.key").unlink(), "비밀값 tls.key"),
    (lambda c: shutil.rmtree(c / "repo" / "app.git"), "코드 커밋"),
])
def test_a_half_copy_is_refused_before_anything_is_written(new, capsys, breaks, why):
    breaks(new.w.pc.copy)
    before = tree(new.home)
    assert new.run() == 1 and why in capsys.readouterr().err
    assert [f for f in tree(new.home) if f not in before] == [".watchdog/move/copy.lock"] and not owner.state().here and not new.calls


def test_a_console_that_answers_is_not_doubled(new, monkeypatch, capsys):
    monkeypatch.setattr(copywatch, "answers", lambda door: True)
    assert new.run() == 1 and "192.0.2.8 에서 답한다" in capsys.readouterr().err and not new.calls


@pytest.mark.parametrize("how", ["reached", "unregistered", "go"])
def test_an_unreachable_worker_is_waited_for_by_name(new, capsys, how):
    turns = []

    def nap(_sec):
        turns.append(new.book()["waiting"])
        assert hold.why() and len(turns) < 3
        if how == "reached":
            new.live["w2"] = heard()
        elif how == "unregistered":
            with new.conn() as c:
                c.execute("DELETE FROM pc WHERE name='w2'")
                c.commit()
        else:
            assert fromcopy.main(["--go"]) == 0
    new.mp.setattr(fromcopy, "_sleep", nap)
    assert new.run() == 0
    out = capsys.readouterr().out
    assert [x["pc"] for x in turns[0]] == ["w2"] and "기다린다: w2" in out and "tower —" not in out
    assert new.book()["end"] == "done" and ("안 기다린 PC: w2" in out) is (how == "go")


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("name", ["stage", "sit", "start", "smoke", "sessions", "merges", "go"])
def test_a_killed_command_is_carried_on(new, name, when):
    new.live["w2"] = heard({"sid": "s-1", "bg": "aaaa1111", "name": f"#{new.w.issues[0]} 이슈"})
    new.die = (name, when)
    with pytest.raises(Boom):
        new.run()
    assert bool(hold.why()) is (name != "stage")
    new.die = None
    assert new.run() == 0 and not hold.why() and owner.state().gen == 5 and new.book()["end"] == "done"
    with new.conn() as c:
        assert c.execute("SELECT COUNT(*) FROM issue_session WHERE bg_id='aaaa1111'").fetchone()[0] == 1
        top = c.execute("SELECT seq FROM sqlite_sequence WHERE name='issue'").fetchone()[0]
    assert top < 2500                                   # 한 번만 건너뛰었다


def test_a_running_merge_is_measured_against_git(new, monkeypatch):
    new.live["w2"] = heard()
    assert new.run() == 0
    woke = []
    monkeypatch.setattr(merge_worker, "_measure_git", lambda path, base, branch, **k: {"in": ("merged", "abc"), "out": ("failed", ""), "odd": ("unknown:x", "")}[branch])
    monkeypatch.setattr(merge_worker, "_late_merged", lambda conn, row, sha, *a, **k: tracker.merge_req_mark(conn, row["id"], "merged", sha))
    monkeypatch.setattr(merge_worker, "acquire_lock", lambda key: contextlib.nullcontext())
    monkeypatch.setattr(merge_worker, "_resume_waiters", lambda conn, row, sha: woke.append((row["id"], sha)))
    monkeypatch.setattr(config, "merge_repo", lambda key: {"path": "/srv/x", "base": "main"})
    ids = {}
    with new.conn() as c:
        need = [r["name"] for r in c.execute("PRAGMA table_info(repo)") if r["notnull"] and r["dflt_value"] is None]
        for key, home in (("app", ""), ("far", "tower")):
            cells = {**dict.fromkeys(need, "2026-12-20T10:00:00"), "key": key, "home": home}
            c.execute(f"INSERT INTO repo({', '.join(cells)}) VALUES ({', '.join('?' * len(cells))})", tuple(cells.values()))
        for branch, key in (("in", "app"), ("out", "app"), ("odd", "app"), ("away", "far")):
            ids[branch] = merged_id(tracker.merge_req_create(c, new.w.issues[0], branch, "abc", base="main", repo=key))
            c.execute("UPDATE merge_request SET state='running' WHERE id=?", (ids[branch],))
        c.commit()
    got = fromcopy.step_merges({})
    assert got["landed"] == [ids["in"]] and got["back"] == [ids["out"]] and len(got["unknown"]) == len(got["away"]) == 1 and "tower" in got["away"][0]
    fromcopy.step_resume({"landed": got["landed"]})
    assert woke == [(ids["in"], "abc")]
    with new.conn() as c:
        assert [tracker.merge_req(c, ids[b])["state"] for b in ("in", "out", "odd", "away")] == ["merged", "approved", "running", "running"]


def merged_id(got):
    """`merge_req_create` 의 답에서 번호만."""
    return got if isinstance(got, int) else got["id"] if not isinstance(got, tuple) else got[0]


def die(new, name, when="before"):
    new.die = (name, when)
    with pytest.raises(Boom):
        new.run()
    new.die = None


@pytest.mark.parametrize("name, when", [("stage", "before"), ("sit", "before")])
def test_the_old_console_that_came_back_is_not_doubled_by_carrying_on(new, monkeypatch, capsys, name, when):
    die(new, name, when)
    monkeypatch.setattr(copywatch, "answers", lambda door: True)
    assert new.run() == 1 and "답한다" in capsys.readouterr().err
    assert not owner.state().here and not hold.why() and "sit" not in new.calls


def test_the_old_console_that_comes_back_while_things_are_laid_stops_the_seat(new, monkeypatch, capsys):
    said = iter([False, True])
    monkeypatch.setattr(copywatch, "answers", lambda door: next(said))
    assert new.run() == 1 and "답한다" in capsys.readouterr().err and new.calls == ["stage"] and not hold.why()


def test_a_seated_pc_does_not_ask_since_its_own_console_answers(new, monkeypatch):
    new.live["w2"] = heard()
    die(new, "sit", "after")
    monkeypatch.setattr(copywatch, "answers", lambda door: True)
    assert new.run() == 0 and new.book()["end"] == "done"


@pytest.mark.parametrize("sock", [False, True])
def test_no_address_to_knock_on_is_not_dead(new, monkeypatch, capsys, sock):
    conf = new.w.pc.copy / "secrets" / "site.toml"
    conf.chmod(0o600)
    conf.write_text(SITE.replace('bind = "192.0.2.8"', 'bind = "127.0.0.1"'))
    if sock:                                            # 다리가 끊긴 뒤에도 남는 소켓
        (new.root / "run" / "console.sock").write_text("")
    new.live["w2"] = heard()
    assert new.run() == 1
    assert f"bin/console-move --from-copy --copy {new.w.pc.copy} --dead tower" in capsys.readouterr().err and not new.calls and not new.root.joinpath("move/copy.json").exists()
    assert new.run("--dead", "lg") == 1 and "앞의 관제소는 tower" in capsys.readouterr().err
    assert new.run("--dead", "tower") == 0


def test_a_console_that_answers_is_not_overruled_by_the_word_dead(new, monkeypatch):
    monkeypatch.setattr(copywatch, "answers", lambda door: True)
    assert new.run("--dead", "tower") == 1 and not new.calls


def test_a_newer_copy_starts_over_instead_of_the_stale_one(new):
    new.live["w2"] = heard()
    die(new, "sit")
    with contextlib.closing(tracker.connect(os.path.join(new.w.pc.copy, "db/cur/tracker.db"))) as c:
        late = tracker.create(c, "그 뒤의 이슈", size="S")
        c.commit()
        c.execute("PRAGMA journal_mode=DELETE")
    m = new.w.pc.copy / "manifest.json"
    m.write_text(json.dumps({**json.loads(m.read_text()), "at": time.time() - 60}))
    assert new.run() == 0
    with new.conn() as c:
        assert tracker.get(c, late)["title"] == "그 뒤의 이슈"


OWNED = ("owner.json", "site.toml", "token", "tracker.db", "site.local.toml")


@pytest.mark.parametrize("name, when", [("stage", "before"), ("sit", "before"), ("sit", "after"), ("start", "before"), ("smoke", "after"), ("merges", "after")])
def test_giving_up_leaves_the_worker_as_it_was(new, name, when, capsys):
    new.live["w2"] = heard()
    (new.root / "token").write_text("worker")
    was = {n: (new.root / n).read_bytes() if (new.root / n).exists() else None for n in OWNED}
    die(new, name, when)
    assert console_move.main(["--undo"]) == 0, capsys.readouterr().err
    now = {n: (new.root / n).read_bytes() if (new.root / n).exists() else None for n in OWNED}
    assert json.loads(now.pop("owner.json"))["gen"] == json.loads(was.pop("owner.json"))["gen"] == 4 and now == was
    assert not hold.why() and not owner.state().here and sorted(os.listdir(new.root / "move")) == ["copy.lock", "move.lock", *(["seat.lock"] if new.calls else [])]
    assert console_move.main(["--undo"]) == 1 and "옮긴 적이 없다" in capsys.readouterr().err
    assert new.run() == 0 and new.book()["end"] == "done"


def test_giving_up_half_a_seat(new, monkeypatch, capsys):
    monkeypatch.setattr(seat, "_site_reads", lambda tls: (_ for _ in ()).throw(Boom()))
    with pytest.raises(Boom):
        new.run()
    assert seat._book("sit") and not owner.state().here
    monkeypatch.setattr(copywatch, "answers", lambda door: True)
    assert new.run() == 1 and hold.why() and "--undo" in capsys.readouterr().err
    assert console_move.main(["--undo"]) == 0 and owner.state().gen == 4 and not hold.why() and not (new.root / "move" / "in").exists() and not (new.root / "token").exists()


def test_giving_up_is_refused_once_it_can_only_go_forward(new, capsys):
    new.live["w2"] = heard()
    die(new, "go", "after")
    assert console_move.main(["--undo"]) == 1 and "앞으로만" in capsys.readouterr().err and owner.state().here
    assert new.run() == 0


def test_giving_up_is_refused_when_another_pc_already_follows_the_new_number(new, capsys):
    die(new, "sessions")
    (new.root / "run" / "link-w2.json").write_text(json.dumps({"name": "w2", "met": "ab12"}))
    assert console_move.main(["--undo"]) == 1 and "w2" in capsys.readouterr().err and owner.state().here


# ── 안 기다린 작업자의 세션(`late`) ─────────────────────────────────────────

def passed_over(new):
    """w2 를 안 기다리고 켠 관제소 → w2 에서 돌던 이슈의 번호."""
    new.mp.setattr(fromcopy, "_sleep", lambda _sec: fromcopy.main(["--go"]))
    assert new.run() == 0 and new.book()["passed"] == ["w2"]
    return new.w.issues[0]


def back(new, iid, *, age=0, lost=False, born=None):
    row = dict(mirror.ROW_CELLS, sid="s-1", bg="aaaa1111", name=f"#{iid} 1회 이슈", started_at=born)
    new.live["w2"] = mirror.Live("w2", [row], age, lost, "b")


def tend(new):
    with new.conn() as c:
        fromcopy.late(c)
        return [tuple(r) for r in c.execute("SELECT issue_id, pc FROM issue_session WHERE bg_id='aaaa1111'")]


def test_a_worker_that_was_passed_over_has_its_sessions_tied_once_when_it_comes_back(new, capsys):
    iid = passed_over(new)
    assert "둘이 된다" in capsys.readouterr().out
    assert tend(new) == [] and new.book()["passed"] == ["w2"]
    back(new, iid, age=3600)                            # 켜기 앞에 온 목록
    assert tend(new) == []
    back(new, iid, lost=True)
    assert tend(new) == [] and new.book()["passed"] == ["w2"]
    back(new, iid, born=int((time.time() - 900) * 1000))
    assert tend(new) == [(iid, "w2")] and new.book()["passed"] == [] and f"#{iid}" in capsys.readouterr().err
    new.mp.setattr(hubturn, "adopt", lambda *a, **k: pytest.fail("또 불렀다"))
    assert tend(new) == [(iid, "w2")]


def test_a_passed_over_worker_that_was_taken_off_the_table_is_forgotten(new):
    passed_over(new)
    with new.conn() as c:
        c.execute("DELETE FROM pc WHERE name='w2'")
        c.commit()
    assert tend(new) == [] and new.book()["passed"] == []


@pytest.mark.parametrize("born", [True, False], ids=["선 때를 안다", "모른다"])
def test_the_session_found_late_does_not_decide_where_the_next_round_goes(new, born):
    iid = passed_over(new)
    with new.conn() as c:
        tracker.add_session(c, iid, "t", "s-9", "99999999", pc="w3", auto_next=1)
    back(new, iid, born=int((time.time() - 900) * 1000) if born else None)
    assert tend(new) == [(iid, "w2")]
    far = [dict(sessguard._cells({"sid": "s-9", "bg": "99999999"}), pc="w3", lost=False)]
    with new.conn() as c:
        assert [s["bg_id"] for s in tracker.sessions_for(c, iid)] == ["99999999", "aaaa1111"]
        assert sessguard._ran(c, iid, far) == "w3" and tracker.last_launch_session(c, iid)["bg_id"] == "99999999"


def test_the_five_minute_check_reads_the_ledger_only_where_there_is_another_pc(new, monkeypatch):
    seen = []
    monkeypatch.setattr(fromcopy, "late", lambda conn: seen.append(conn))
    monkeypatch.setattr(pclink.wdhome, "is_default", lambda: False)
    monkeypatch.setattr(pclink, "_linked", dict)
    monkeypatch.setattr(pclink, "ensure", lambda *a, **k: None)
    monkeypatch.setattr(pcs, "read_state", lambda *a: {"pcs": [{"name": "lg", "ssh": "local", "jobs": "session"}]})
    stats, real = [], os.path.exists
    monkeypatch.setattr(os.path, "exists", lambda p: stats.append(str(p)) or real(p))
    pclink.tend(lambda: pytest.fail("한 PC 인데 DB 를 열었다"))
    assert not seen and not [p for p in stats if "copy.json" in p]
    monkeypatch.setattr(pcs, "read_state", lambda *a: {"pcs": [{"name": "w2", "ssh": "me@w2", "jobs": "session"}]})
    (new.root / "move").mkdir(exist_ok=True)
    monkeypatch.setattr(tracker, "DB_PATH", str(new.w.wd / "tracker.db"))
    pclink.tend(tracker.connect)
    assert not seen                                     # 사본으로 켠 적이 없다
    (new.root / "move" / "copy.json").write_text("{}")
    pclink.tend(tracker.connect)
    assert len(seen) == 1


# ── 놓기 앞에 재는 것 ───────────────────────────────────────────────────────

def test_a_disk_without_room_is_refused_with_the_numbers_before_anything_is_placed(new, monkeypatch, capsys):
    before, asked = tree(new.home), []
    monkeypatch.setattr(fromcopy, "_free", lambda path: asked.append(path) or 1 << 30)
    assert new.run() == 1
    err = capsys.readouterr().err
    assert "디스크가 모자란다" in err and "1.0GB 비었고" in err and "GB 가 든다" in err
    assert asked and [f for f in tree(new.home) if f not in before] == [".watchdog/move/copy.lock"] and not new.calls and not hold.why()


def test_the_room_counts_what_is_laid_twice_and_not_the_repos_already_here(new, monkeypatch):
    copy = fromcopy.cr.Copy(str(new.w.pc.copy))
    binds = {}
    bare = fromcopy._need(copy, "", binds)
    db = os.path.join(new.w.pc.copy, "db/cur/tracker.db")
    with open(db, "ab") as f:
        f.truncate(os.path.getsize(db) + (50 << 20))
    assert fromcopy._need(copy, "", binds) - bare == 3 * (50 << 20)
    (new.w.pc.copy / "state" / "files" / "큰것").write_bytes(b"x" * (3 << 20))
    grown = fromcopy._need(copy, "", binds)
    assert grown - bare == 3 * (50 << 20) + (3 << 20)
    here = new.home / "git" / "app"
    here.mkdir(parents=True)
    git(here, "init", "-q")
    assert fromcopy._need(copy, "", binds) < grown


def test_a_broken_repo_in_the_copy_does_not_stop_the_measuring(new):
    (new.w.pc.copy / "repo" / "bad.git").mkdir()
    (new.w.pc.copy / "repo" / "bad.git" / "HEAD").write_text("?")
    assert fromcopy._need(fromcopy.cr.Copy(str(new.w.pc.copy)), "", {}) > 0


# ── 죽은 PC 의 ssh 별칭 ─────────────────────────────────────────────────────

def aliased(new, target, said):
    """작업자 w2 의 ssh 대상은 `target` 이고, 죽은 PC 에서 `said` 로 풀렸다."""
    new.live["w2"] = heard()
    with contextlib.closing(tracker.connect(os.path.join(new.w.pc.copy, "db/cur/tracker.db"))) as c:
        c.execute("UPDATE pc SET ssh=? WHERE name='w2'", (target,))
        c.commit()
        c.execute("PRAGMA journal_mode=DELETE")
    m = new.w.pc.copy / "manifest.json"
    m.write_text(json.dumps({**json.loads(m.read_text()), "ssh": {"w2": {"host": "192.0.2.9", "user": "dev", "port": "22", "odd": "", **said}} if said is not None else {}}))


def ssh_of(new):
    with new.conn() as c:
        return pcs.get(c, "w2")["ssh"]


def test_an_alias_of_the_dead_pc_is_replaced_by_what_it_meant_there(new, capsys):
    aliased(new, "deskbox", {})
    assert new.run() == 0
    assert ssh_of(new) == "dev@192.0.2.9"
    out = capsys.readouterr().out
    assert "deskbox" in out and "dev@192.0.2.9" in out


@pytest.mark.parametrize("target, said, here", [
    ("deskbox", {}, {"deskbox": {"hostname": "192.0.2.9", "user": "dev"}}),         # 여기서도 같게 풀린다
    ("dev@192.0.2.9", {}, {}),
    ("deskbox", None, {}),                                                         # 옛 코드가 보낸 사본
], ids=["같은 별칭", "주소", "요약에 없다"])
def test_a_target_that_means_the_same_here_is_left_alone(new, capsys, target, said, here):
    aliased(new, target, said)
    new.here = here
    assert new.run() == 0 and ssh_of(new) == target and "ssh 대상" not in capsys.readouterr().out


def test_the_user_the_dead_pc_logged_in_as_is_kept(new):
    aliased(new, "192.0.2.9", {})
    assert new.run() == 0 and ssh_of(new) == "dev@192.0.2.9"


@pytest.mark.parametrize("said, here, words", [
    ({"port": "2222"}, {}, "포트 2222"),
    ({"odd": "proxy"}, {}, "다른 PC 를 거쳐"),
    ({"odd": "hostkeyalias"}, {}, "HostKeyAlias"),
    ({}, {"deskbox": {"hostname": "198.51.100.1"}}, "198.51.100.1"),                         # 여기 설정에는 다른 자리다
], ids=["포트", "프록시", "키 이름", "딴 자리"])
def test_what_cannot_be_written_as_a_target_is_said_and_not_guessed(new, capsys, said, here, words):
    aliased(new, "deskbox", said)
    new.here = here
    assert new.run() == 0 and ssh_of(new) == "deskbox"
    line = next(x for x in capsys.readouterr().out.splitlines() if "ssh 대상" in x)
    assert "w2" in line and words in line and "~/.ssh/config" in line
