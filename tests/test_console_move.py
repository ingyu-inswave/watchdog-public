"""이슈 #20676 판 8 — 관제소를 옮기는 명령. 임시 폴더 둘이 두 PC 이고 `seat.py` 는 진짜다. 어디서 지거나 죽어도 처음으로 돌아오나, 모르는 것을 짐작하지 않나."""
import contextlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import types

import pytest

import config
import console_move as cm
import front
import hold
import homefiles
import hubturn
import owner
import pcagent
import pclink
import seat
import tracker
import wdhome
from tests.test_seat import PUB, SECRET, SLIM, WD, Boom, Pc, base  # noqa: F401 — `base` 는 픽스처다

UNITS = ["batch.timer", "console.service", "watchdog.timer"]


class Two:
    """두 PC 를 오가는 손. `cut` 은 `(verb, 때) -> None` 이고 그 동사의 앞("before")과 뒤("after")에 불린다."""
    def __init__(self, old, new, mp):
        self.old, self.new, self.mp, self.t, self.log = old, new, mp, 1000.0, []
        self.cut = lambda verb, when: None

    def now(self):
        return time.time() + self.t - 1000

    def clock(self):
        return self.t

    def sleep(self, sec):
        self.t += sec

    def dial(self, _host, _port):
        return True

    @contextlib.contextmanager
    def at(self, pc):
        back = next(p for p in (self.old, self.new) if p.top == os.environ["HOME"])
        pc.on()
        try:
            yield
        finally:
            back.on()

    def verb(self, pc, script, words, data):
        verb = words[-1]
        self.log.append((pc.name, verb))
        self.cut(verb, "before")
        with self.at(pc):
            ask = json.loads(data or "{}")
            if script == "seat.py":
                got = seat.call(verb, ask)
            else:
                got = {"ok": True, **cm.FAR[verb](ask)}
        self.cut(verb, "after")
        return (0 if got["ok"] else 1), json.dumps(got, ensure_ascii=False) + "\n", ""

    def near(self, script, words, data=None, sec=60):
        here = next(p for p in (self.old, self.new) if p.top == os.environ["HOME"])
        return self.verb(here, script, words, data)

    def far_pc(self, target):
        return {"me@w1": self.new, "me@tw": self.old}[target]

    def ssh(self, target, command, data=None, sec=60):
        pc = self.far_pc(target)
        try:
            if m := re.fullmatch(r"python3 \S+/(seat|console_move)\.py (?:--far )?(\S+)", command):
                return self.verb(pc, m[1] + ".py", [m[2]], data)
        except ConnectionError:
            return 255, "", "Connection closed"
        if "sha256sum" in command:              # 진짜 파일을 재면 도는 사이 누가 고친 것까지 잰다
            return 0, "".join(f"같은판  {n}\n" for n in cm.SAME), ""
        p = subprocess.run(["bash", "-c", command], cwd=pc.top, env={**os.environ, "HOME": pc.top}, capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    def rsync(self, args, sec=3600):
        self.log.append(("", "rsync"))
        self.cut("rsync", "before")
        to = args[-1]
        target, _, rel = to.partition(":")
        p = subprocess.run(["rsync", "--modify-window=-1", *args[:-1], os.path.join(self.far_pc(target).top, rel)], capture_output=True, text=True)
        self.cut("rsync", "after")
        return p.returncode, p.stdout, p.stderr

    def run(self, argv, data=None, sec=60, env=None):
        if argv[:2] == ["ssh", "-G"]:
            return 0, f"user me\nhostname {argv[-1].rpartition('@')[2]}\nport 22\n", ""
        if argv[-1] == "owner":                 # 관제소 열쇠로 두드린다
            return 0, '{"ok": false}\n', ""
        return 0, "", ""


@pytest.fixture
def two(tmp_path, monkeypatch, base):  # noqa: F811
    monkeypatch.delenv("WATCHDOG_SITE", raising=False)
    monkeypatch.setenv("SSH_CONNECTION", "tw 1 w1 22")
    monkeypatch.setattr(config, "DEPLOY_DIR", "~/deploy")
    monkeypatch.setattr(config, "SERVE_PYTHON", "")
    monkeypatch.setattr(config, "plugin_path", lambda env=None: [])
    monkeypatch.setattr(config, "CONSOLE_BIND", "192.0.2.8")
    monkeypatch.setattr(config, "CONSOLE_REDIRECT", None)
    monkeypatch.setattr(config, "OPS_SVC_BASE", "https://192.0.2.8:8097")
    monkeypatch.setattr(owner, "pc_name", lambda: "tw" if os.environ["HOME"].endswith("/tw") else "w1")
    for name, do in (("settle", lambda follow_table: ""), ("_linked", lambda: ["tw"])):
        monkeypatch.setattr(pclink, name, do)
    monkeypatch.setattr(front, "here", lambda bind: os.environ["HOME"].endswith("/tw"))
    monkeypatch.setattr(front, "proxyd", lambda: "/usr/lib/x")
    monkeypatch.setattr(front, "placed", lambda d=None: None)
    monkeypatch.setattr(front, "drop", lambda **k: [])
    monkeypatch.setitem(seat.VERBS, "smoke", lambda ask: {"screens": []})
    monkeypatch.setattr(seat, "_site_reads", lambda tls: None)
    monkeypatch.setitem(cm.FAR, "linked", lambda ask: {"rows": 2})
    monkeypatch.setattr(seat, "_run", lambda argv: "yes" if argv[0] == "loginctl" else "running" if argv[0] == "systemctl" else "me")
    monkeypatch.setattr(cm.Trip, "open", lambda self, url: None)
    monkeypatch.setattr(cm, "_gen_of", lambda t: None)
    monkeypatch.setattr(cm, "_host_lines", lambda ssh, others: ["tw ssh-ed25519 AAAA"])
    monkeypatch.setattr("pcready.state", lambda n: {"ok": True, "why": "", "front": [], "back": []})
    monkeypatch.setattr("consolecopy.repos", lambda: [])
    monkeypatch.setattr("teamapi.token_file", lambda *a: "")
    for n, rel in (("TLS_CERT", "tls/console.crt"), ("TLS_KEY", "tls/console.key"), ("FIREBASE_KEY", "firebase-key.json")):
        monkeypatch.setattr(config, n, str(tmp_path / "tw" / ".watchdog" / rel))
    monkeypatch.setattr(hold, "busy", lambda conn: [])
    monkeypatch.setattr(hold, "grip", lambda wait=0: types.SimpleNamespace(close=lambda: None, hush=lambda: None))
    monkeypatch.setattr(tracker, "connect", lambda path=None, *a, _r=tracker.connect, **k: _r(path or wdhome.path("tracker.db"), *a, **k))
    placed = []
    monkeypatch.setattr(front, "place", lambda *a, **k: placed.append((os.path.basename(os.environ["HOME"]), a)) or [])
    new, old = Pc(tmp_path / "w1", monkeypatch), Pc(tmp_path / "tw", monkeypatch)
    new.name, old.name = "w1", "tw"
    w = ".watchdog/"
    name = owner.mine()[1]
    shutil.copyfile(base, old.put(w + "tracker.db"))
    for rel, text in (("site.toml", '[paths]\ndeploy_dir = "~/deploy"\n[console]\nbind = "192.0.2.8"\n'), ("token", SECRET), ("files/a", "첨부"), ("reports/1/1.html", "리포트"),
                      ("tls/console.crt", "c"), ("tls/console.key", "k"), ("run/links-want.json", "{}")):
        old.put(w + rel, text)
    old.put(".ssh/id_watchdog_pc", "PRIVATE " + SECRET)
    old.put(".ssh/id_watchdog_pc.pub", PUB)
    for pc in (old, new):
        pc.put(".ssh/authorized_keys", "ssh-rsa BBBB 사람\n")
        pc.put(".claude/.credentials.json", "{}")
    for f in ("console.py", "pclink.py", "dbdoor.py", "pcagent.py"):
        old.put("deploy/" + f)
    for u in homefiles.UNITS:
        old.put(".config/systemd/user/" + u, "옛 유닛 " + u)
    old.enabled, old.active = set(UNITS), set(UNITS)
    new.put(w + "tracker.db", SLIM, 0o400)
    new.put(w + "site.toml", pcagent.CODE_SITE_HEAD + "\n")
    new.put(w + "token", "worker")
    new.put(".local/share/watchdog-pc/pcagent.py", "옛 짝")
    new.put(w + "run/link-gen", "0")
    owner.write(False, 0, name, new.root)
    hands = Two(old, new, monkeypatch)
    hands.placed = placed
    monkeypatch.setattr(cm, "hands", hands)
    monkeypatch.setattr(cm.pccode, "_digest", lambda path: "같은판")
    return hands


def table(pc):
    with contextlib.closing(sqlite3.connect(f"file:{pc.root}/tracker.db?immutable=1", uri=True)) as c:
        return sorted(line for line in c.iterdump() if "sqlite_stat" not in line)


def shape(pc):
    """견줄 것 — 미리 보낸 코드와 받은 자리와 명령의 장부는 남아도 된다."""
    skip = re.compile(r"deploy/|deploy$|\.watchdog/move/|\.watchdog/(run/link-gen|tracker\.db)|\.watchdog/was-|\.ssh/known_hosts")
    return {k: v for k, v in pc.tree().items() if not skip.match(k)}


def picture(h):
    with h.at(h.old):
        return shape(h.old), shape(h.new), table(h.old), set(h.old.enabled), set(h.old.active), open(h.new.root + "/tracker.db", "rb").read()


def go(*argv):
    return cm.main(list(argv))


def intact(h, before):
    with h.at(h.old):
        assert owner.state().here and not hold.why()
    with h.at(h.new):
        assert not owner.state().here and not h.new.active
    for a, b in zip(picture(h), before):
        assert a == b


def test_the_whole_move_and_what_is_left_on_both_sides(two, capsys):
    rows = table(two.old)
    assert go("w1") == 2 and "아직 아무것도" in capsys.readouterr().out and cm.ledger() is None and two.old.active == set(UNITS)
    assert go("w1", "--yes", "w1") == 0, capsys.readouterr()
    book = cm.ledger()
    assert book["end"] == "done" and [s["name"] for s in book["steps"]] == ["prepare", "hold", "stop", "yield", "send", "sit", "link", "go"]
    assert all(s["done_at"] for s in book["steps"]) and SECRET not in json.dumps(book)
    assert not owner.state().here and not hold.why() and not two.old.active and table(two.old if False else types.SimpleNamespace(root=two.old.root + f"/was-console/{book['gen']}")) == rows
    assert ("tw", ("192.0.2.8", config.CONSOLE_PORT)) in two.placed
    with two.at(two.new):
        assert owner.state()[:2] == (True, book["gen"]) and not hold.why() and "console.service" in two.new.active and "batch.timer" in two.new.active
        assert json.load(open(two.new.root + "/move/state.json"))["end"] == "done"
        with contextlib.closing(tracker.connect()) as c:
            assert hubturn.hub_name(c) == "w1" and json.loads(tracker.setting_get(c, "move.last"))["from"] == "tw"
        assert open(two.new.root + "/token").read() == SECRET and "tw ssh-ed25519 AAAA" in open(two.new.top + "/.ssh/known_hosts").read()
    assert not any(SECRET in str(x) for x in two.log)
    assert go("--undo") == 0 and "다 옮겼다" in capsys.readouterr().out


VERBS = ["quiet", "rsync:last", "yield", "sit", "start", "smoke", "linked", "yield:last"]


def nth(h, spec, act, when):
    """`act` 를 그 동사에서 한 번. `:last` 는 끈 뒤에 온 것(보내기)이나 둘째(앞문)다."""
    verb, _, late = spec.partition(":")
    seen, done = [0], []

    def cut(v, w):
        if v != verb or w != when or done:
            return
        seen[0] += 1
        if late and (verb == "rsync" and ("tw", "quiet") not in h.log or verb == "yield" and seen[0] < 2):
            return
        done.append(1)
        act()
    h.cut = cut
    return done


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("spec", VERBS)
def test_a_failure_at_any_step_returns_to_the_start(two, spec, when, capsys):
    before = picture(two)

    def fail():
        raise cm.Stop("시험이 지게 했다")
    done = nth(two, spec, fail, when)
    assert go("w1", "--yes", "w1") == 1 and done
    assert "되돌렸다" in capsys.readouterr().err and cm.ledger()["end"] == "undone" and "시험이 지게" in cm.ledger()["why"]
    intact(two, before)


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("spec", ["let-in", *VERBS])
def test_a_command_that_died_is_undone_by_undo_and_twice_is_once(two, spec, when, capsys):
    before = picture(two)

    def die():
        raise Boom
    done = nth(two, spec, die, when)
    with pytest.raises(Boom):
        go("w1", "--yes", "w1")
    assert done and cm.ledger()["end"] == "" and "끝나지 않은" in (go("w1", "--yes", "w1"), capsys.readouterr().err)[1]
    two.cut = lambda *a: None
    assert go("--undo") == 0, capsys.readouterr()
    intact(two, before)
    gen = owner.state().gen
    assert go("--undo") == 0 and owner.state().gen == gen
    capsys.readouterr()
    assert go("w1", "--yes", "w1") == 0, capsys.readouterr().err                  # 다시 옮길 수 있다


@pytest.mark.parametrize("when", ["before", "after"])
def test_dying_in_the_last_step_is_finished_forward(two, when, capsys):
    done = nth(two, "go", lambda: (_ for _ in ()).throw(Boom()), when)
    with pytest.raises(Boom):
        go("w1", "--yes", "w1")
    two.cut = lambda *a: None
    assert done and go("--undo") == 0 and "앞으로 마쳤다" in capsys.readouterr().out
    assert cm.ledger()["end"] == "done" and not owner.state().here and not hold.why()
    with two.at(two.new):
        assert owner.state().here and not hold.why()


@pytest.mark.parametrize("when", ["before", "after"])
def test_a_lost_line_in_sit_asks_the_facts_before_going_on(two, when, capsys):
    def lose():
        raise ConnectionError
    done = nth(two, "sit", lose, when)
    assert go("w1", "--yes", "w1") == 0 and done
    far = [v for pc, v in two.log if pc == "w1"]
    first = far.index("sit")
    assert far[first:first + 3] == ["sit", "facts", "sit"] and "했는지 모른다" in capsys.readouterr().out


def test_a_new_seat_that_never_answers_again_is_not_assumed_down(two, capsys):
    before = picture(two)

    def cut(verb, when):
        if ("w1", "sit") in two.log and two.log[-1][0] == "w1":
            raise ConnectionError
    two.cut = cut
    assert go("w1", "--yes", "w1") == 1
    assert cm.ledger()["end"] == "failed" and not owner.state().here and not two.old.active     # 옛 자리를 짐작으로 안 켰다
    assert "--undo --lost" in capsys.readouterr().err
    assert go("--undo") == 1 and not owner.state().here and "--undo --lost" in capsys.readouterr().err
    assert go("--undo", "--lost") == 0 and owner.state().here and two.old.active == set(UNITS)
    two.cut = lambda *a: None
    owed = open(two.old.root + "/move/state.json").read()
    assert go("w1", "--yes", "w1") == 1 and "w1 이 꺼진 채 되돌린" in capsys.readouterr().err and open(two.old.root + "/move/state.json").read() == owed    # 장부를 덮으면 그 PC 를 못 푼다
    assert go("--undo") == 0 and "다시 작업자로" in capsys.readouterr().out
    intact(two, before)


def test_what_is_written_until_the_old_seat_steps_down_goes_along(two, capsys):
    """콘솔이 꺼진 뒤에도 이 PC 의 프로그램은 주인이 바뀌기 앞까지 DB 와 첨부를 쓴다."""
    def write():
        with contextlib.closing(tracker.connect()) as c:
            tracker.setting_set(c, "late", "늦게 쓴 것")
        two.old.put(".watchdog/files/late", "늦은 첨부")
        two.old.put(".watchdog/search/late", "늦은 색인")
    assert nth(two, "yield", write, "before") == [] and go("w1", "--yes", "w1") == 0, capsys.readouterr().err
    with two.at(two.new), contextlib.closing(tracker.connect()) as c:
        assert tracker.setting_get(c, "late") == "늦게 쓴 것"
        assert open(two.new.root + "/files/late").read() == "늦은 첨부" and open(two.new.root + "/search/late").read() == "늦은 색인"
        assert open(two.new.root + "/token").read() == SECRET and "PRIVATE" in open(two.new.top + "/.ssh/id_watchdog_pc").read()


def test_a_send_that_fails_after_stepping_down_gives_the_old_db_back(two, monkeypatch):
    """내려놓은 뒤에 뜨니, 뜨다 져도 옛 DB 는 그대로 돌아온다."""
    before, copy, sat = picture(two), cm._copy_db, []

    def broken(src, dst):
        copy(src, dst)
        if "was-console" in src:
            sat.append(owner.state().here)
            raise cm.Stop("뜨다 졌다")
    monkeypatch.setattr(cm, "_copy_db", broken)
    assert go("w1", "--yes", "w1") == 1 and sat == [False] and "뜨다 졌다" in cm.ledger()["why"]
    intact(two, before)
    assert not [f for _d, _s, fs in os.walk(two.old.root + "/was-console") for f in fs]


@pytest.mark.parametrize("lost", [False, True])
def test_what_the_new_console_took_before_the_undo_is_kept_and_told(two, lost, capsys):
    def write():
        with two.at(two.new):
            with contextlib.closing(tracker.connect()) as c:
                tracker.setting_set(c, "phone", "폰에서 쓴 것")
            two.new.put(".watchdog/files/photo", "사진")
        raise cm.Stop("직접 주소가 안 열린다")
    before = picture(two)
    nth(two, "linked", write, "before")
    if lost:                                    # 되돌린 답이 끊겼다
        fail = two.cut

        def cut(verb, when):
            fail(verb, when)
            if (verb, when) == ("rise", "after") and [v for _p, v in two.log].count("rise") == 1:
                raise ConnectionError
        two.cut = cut
    assert go("w1", "--yes", "w1") == 1
    kept, out = cm.ledger()["kept"], capsys.readouterr()
    assert kept["at"] in out.out and "w1 의 콘솔이" in out.out and "tw 에 없" in out.out
    with contextlib.closing(sqlite3.connect(kept["at"] + "/db/tracker.db")) as c:
        assert c.execute("SELECT value FROM setting WHERE key='phone'").fetchone() == ("폰에서 쓴 것",)
    intact(two, before)
    assert go("--status") == 0 and kept["at"] in capsys.readouterr().out
    two.cut = lambda *a: None
    assert go("w1", "--yes", "w1") == 0 and open(kept["at"] + "/home" "/files/photo").read() == "사진"           # 다음 옮기기가 안 지운다


def test_nothing_is_told_when_the_new_console_never_ran(two, capsys):
    nth(two, "start", lambda: (_ for _ in ()).throw(cm.Stop("졌다")), "before")
    assert go("w1", "--yes", "w1") == 1 and "콘솔이" not in capsys.readouterr().out.split("되돌린다")[-1]


def test_an_owed_pc_that_left_the_table_does_not_block_the_next_move(two, capsys):
    cm._put("state.json", {"id": "x", "from": "tw", "to": "gone", "steps": [], "end": "undone", "owed": True})
    assert go("w1", "--yes", "w1") == 0, capsys.readouterr().err


def test_other_pcs_stop_hearing_of_the_deploy_when_the_console_stops(two):
    """맥박은 콘솔이 꺼질 때 멈춘다 — 내려놓은 DB 를 20초마다 열려다 지지 않고, 새 자리의 머지가 「배포 중」으로 안 쉰다."""
    seen = []
    two.mp.setattr(hold, "grip", lambda wait=0: types.SimpleNamespace(close=lambda: seen.append("close"), hush=lambda: seen.append([v for p, v in two.log if p == "tw"][-1])))
    assert go("w1", "--yes", "w1") == 0 and seen == ["quiet", "close"]


def deployed_while_waiting(two, do):
    """멈추고 기다리는 동안 끝난 배포."""
    two.mp.setattr(hold, "grip", lambda wait=0: do() or types.SimpleNamespace(close=lambda: None, hush=lambda: None))


def test_a_deploy_that_ended_while_waiting_reaches_the_new_pc(two, capsys):
    two.new.put("deploy/console.py", "그 PC 에 있던 것")
    unit = ["옛 틀"]
    two.mp.setattr(seat, "unit_texts", lambda over=None: {u: unit[0] for u in homefiles.UNITS})

    def deploy():
        two.old.put("deploy/console.py", "새 판")
        two.old.put("deploy/fresh.py", "새 파일")
        unit[0] = "새 틀"
    deployed_while_waiting(two, deploy)
    assert go("w1", "--yes", "w1") == 0, capsys.readouterr().err
    top = two.new.top
    assert open(top + "/deploy/console.py").read() == "새 판" and open(top + "/deploy/fresh.py").read() == "새 파일"
    assert open(top + "/.config/systemd/user/console.service").read() == "새 틀"
    assert open(f"{two.new.root}/move/over/{cm.ledger()['id']}/0/console.py").read() == "그 PC 에 있던 것"        # 두 번 보내도 비켜 둔 것은 남는다


@pytest.mark.parametrize("where", ["이 명령의 트리", "배포 사본", "새 PC"])
def test_a_deploy_that_changed_the_moving_code_itself_stops_the_move(two, where, capsys):
    """도는 명령은 옛 글을 싣고 있고 부르는 `seat.py` 는 새것이다. 섞어서 옮기지 않는다."""
    before, now, ssh = picture(two), [""], two.ssh
    two.mp.setattr(cm.pccode, "_digest", lambda p: "새판" if os.path.basename(p) == "seat.py" and now[0] == ("배포 사본" if "/deploy/" in p else "이 명령의 트리") else "같은판")

    def say(target, command, data=None, sec=60):
        rc, out, err = ssh(target, command, data, sec)
        return rc, out.replace("같은판  seat.py", "새판  seat.py") if "sha256sum" in command and now[0] == "새 PC" else out, err
    two.ssh = say
    deployed_while_waiting(two, lambda: now.__setitem__(0, where))
    assert go("w1", "--yes", "w1") == 1 and ("tw", "quiet") not in two.log
    assert "seat.py" in cm.ledger()["why"] and "다시 친다" in cm.ledger()["why"]
    intact(two, before)


def test_a_new_pc_that_went_silent_while_waiting_does_not_hold_the_console_forever(two, capsys):
    before, down = picture(two), []

    def cut(verb, _when):
        if down and two.log[-1][0] == "w1":
            raise ConnectionError
    two.cut = cut
    deployed_while_waiting(two, lambda: down.append(1))
    t = two.t
    assert go("w1", "--yes", "w1") == 1 and "답이 없다" in cm.ledger()["why"] and two.t - t < cm.LIMIT_SEC
    down.clear()
    intact(two, before)


def test_ten_minutes_is_the_limit(two, capsys):
    before = picture(two)
    two.mp.setitem(cm.FAR, "linked", lambda ask: {"rows": None, "why": "tw 로 가는 다리가 뜨기를 기다린다"})
    assert go("w1", "--yes", "w1") == 1 and cm.ledger()["why"] == "한도를 넘겼다 — tw 로 가는 다리가 뜨기를 기다린다"
    assert cm.LIMIT_SEC == 600 and two.t - 1000 < cm.LIMIT_SEC + cm.BACK_SEC + 60
    intact(two, before)


def test_what_never_calms_down_is_let_go_before_the_console_stops(two):
    two.mp.setattr(hold, "busy", lambda conn: ["머지 1건"])
    before = picture(two)
    assert go("w1", "--yes", "w1") == 1 and "머지 1건" in cm.ledger()["why"] and ("tw", "quiet") not in two.log
    intact(two, before)


def test_back_brings_what_was_written_meanwhile(two, capsys):
    assert go("w1", "--yes", "w1") == 0
    two.new.on()
    with contextlib.closing(tracker.connect()) as c:
        tracker.setting_set(c, "x", "옮긴 동안 쓴 것")
        c.commit()
    two.new.put(".watchdog/files/b", "새 첨부")
    for n in ("TLS_CERT", "TLS_KEY", "FIREBASE_KEY"):
        two.mp.setattr(config, n, getattr(config, n).replace("/tw/", "/w1/"))
    two.mp.setattr(config, "CONSOLE_BIND", "127.0.0.1")
    two.mp.setattr(config, "CONSOLE_REDIRECT", "https://192.0.2.8:8097")
    assert go("--back", "--yes", "tw") == 0, capsys.readouterr()
    two.old.on()
    assert owner.state().here and open(two.old.root + "/files/b").read() == "새 첨부" and not os.path.exists(two.old.root + "/site.local.toml")
    with contextlib.closing(tracker.connect()) as c:
        assert tracker.setting_get(c, "x") == "옮긴 동안 쓴 것" and hubturn.hub_name(c) == "tw"


def test_a_missing_thing_blocks_before_anything_is_sent(two, capsys):
    os.unlink(two.new.top + "/.claude/.credentials.json")
    two.mp.setattr(cm, "speed", lambda trip: {"why": "안 잼"})
    assert go("--check", "w1") == 1
    got = json.load(open(two.old.root + "/move/check-w1.json"))
    assert not got["ok"] and "busy" not in got and next(i for i in got["items"] if i["key"] == "login")["level"] == "block"
    assert go("w1", "--yes", "w1") == 1 and cm.ledger() is None and ("", "rsync") not in two.log


# 명령 폴더가 든 원본이 배포 사본과 다른 폴더인 관제소(이슈 #20911)

def apart(h, cli_bin="~/git/wd/bin"):
    """원본이 따로인 관제소. 새 PC 가 답할 것은 `h.src` 에 있고 배포한 것은 `h.ours` 다."""
    h.old.put(".watchdog/site.toml", f'[paths]\ndeploy_dir = "~/deploy"\ncli_bin = "{cli_bin}"\n[console]\nbind = "192.0.2.8"\n')
    h.ours = {"bin/a": "1", "bin/b": "1"}
    h.src = {"why": "", "files": dict(h.ours)}
    h.asked = []
    h.mp.setattr(cm.pccode, "sent", lambda: h.ours)
    h.mp.setattr(cm, "speed", lambda trip: {"why": "안 잼"})
    h.mp.setitem(cm.FAR, "source", lambda ask: h.asked.append(ask["src"]) or h.src)


def item(h, key="source"):
    return next((i for i in json.load(open(h.old.root + "/move/check-w1.json"))["items"] if i["key"] == key), None)


def test_a_new_pc_without_the_source_is_blocked_before_anything_is_sent(two, capsys, _far=cm.FAR["source"]):
    apart(two)
    two.mp.setitem(cm.FAR, "source", _far)
    two.old.put("deploy/DEPLOYED_FROM", json.dumps({"sha": "ab" * 20, "at": "", "dirty": False}))
    assert go("--check", "w1") == 1
    got = item(two)
    assert got["level"] == "block" and "w1 의 ~/git/wd 로는" in got["text"] and two.new.top + "/git/wd/bin" in got["text"] and "abababab" in got["fix"]
    assert "✘ 명령의 원본(bin)" in capsys.readouterr().out
    assert go("w1", "--yes", "w1") == 1 and cm.ledger() is None and ("", "rsync") not in two.log and ("tw", "quiet") not in two.log


@pytest.mark.parametrize("cli_bin", ["~/deploy/bin", "~/deploy/bin/", ""])
def test_a_source_inside_the_deploy_copy_goes_with_it_and_is_not_asked(two, cli_bin, capsys):
    apart(two, cli_bin)
    assert go("--check", "w1") == 0 and item(two) is None
    assert go("w1", "--yes", "w1") == 0 and not two.asked


def test_a_source_of_another_version_is_told_and_the_move_goes_on(two, capsys):
    apart(two)
    assert go("--check", "w1") == 0 and item(two)["level"] == "ok" and two.asked == ["~/git/wd"]
    two.src = {"why": "", "files": {"bin/a": "2", "bin/c": "1"}}
    assert go("--check", "w1") == 0
    assert item(two)["level"] == "warn" and "(bin/a, bin/b, bin/c)" in item(two)["text"]
    assert go("w1", "--yes", "w1") == 0 and "주의: w1 의 ~/git/wd" in capsys.readouterr().out


def test_a_source_that_vanished_while_waiting_stops_before_the_console_does(two, capsys):
    apart(two)
    before = picture(two)
    two.mp.setattr(hold, "grip", lambda wait=0: two.src.update(why="No such file") or types.SimpleNamespace(close=lambda: None, hush=lambda: None))
    assert go("w1", "--yes", "w1") == 1 and "No such file" in cm.ledger()["why"] and ("tw", "quiet") not in two.log
    intact(two, before)


def test_an_older_worker_code_is_not_asked_about_the_source(two, capsys):
    apart(two)
    two.mp.setattr(cm.pccode, "_digest", lambda path: "새판")
    assert go("--check", "w1") == 1 and item(two)["level"] == "unknown" and not two.asked
    apart(two, "~/deploy/bin")
    assert go("--check", "w1") == 1 and item(two) is None


def test_the_link_step_says_once_what_it_waits_for(two, capsys):
    whys = ["다리를 기다린다", "코드를 기다린다 — 못 묶었다", "코드를 기다린다 — 못 묶었다", "다리를 기다린다"]
    two.mp.setitem(cm.FAR, "linked", lambda ask: {"rows": None, "why": whys.pop(0)} if whys else {"rows": 3, "why": ""})
    assert go("w1", "--yes", "w1") == 0
    out = capsys.readouterr().out
    assert out.count("못 묶었다") == 1 and out.count("다리를 기다린다") == 1 and "산 세션 3개" in next(s["note"] for s in cm.ledger()["steps"] if s["name"] == "link")


@pytest.mark.parametrize("row, said", [
    (None, "다리가 뜨기를"), ({"alive": False, "code": {"why": "옛말"}}, "다리가 뜨기를"),
    ({"state": "잇는 중", "why": "열쇠를 안 받는다"}, "이어지기를 기다린다 — 열쇠를 안 받는다"),
    ({"code": {"now": "prepare", "why": "[pccode] 못 묶었다(No such file)"}}, "코드를 놓기를 기다린다 — 못 묶었다(No such file)"),
    ({"code": {"now": "put", "why": ""}}, "새 코드를 보내는 중"), ({"code": {"now": "", "why": ""}}, "산 세션 목록을")])
def test_what_the_link_step_waits_for_is_read_from_the_bridge(monkeypatch, row, said):
    monkeypatch.setattr(pclink, "links", lambda: [{"name": "w2", "alive": True}] + ([{"name": "tw", "alive": True, "state": pclink.LINKED, "why": "", **row}] if row else []))
    assert said in cm._waiting("tw")


@pytest.mark.parametrize("name", ["seat.py", "hold.py", "owner.py", "front.py", "quarantine.py"])
def test_one_older_file_that_runs_on_the_new_seat_blocks(two, name, capsys):
    two.mp.setattr(cm.pccode, "_digest", lambda path: "새판" if os.path.basename(path) == name else "같은판")
    assert go("w1", "--yes", "w1") == 1 and f"판이 다르다({name})" in capsys.readouterr().out and cm.ledger() is None


def test_back_on_a_console_started_from_a_copy_wants_join_first(two, capsys):
    cm._put("copy.json", {"from": "w1", "to": "tw", "end": "done"})
    owner.write(True, 9, owner.mine()[1], two.new.root)
    assert go("--back", "--yes", "w1") == 1 and "--join" in capsys.readouterr().err and cm.ledger() is None


def test_join_makes_a_stepped_down_hub_a_worker(two, capsys):
    assert "관제소 PC 가 아니" not in (go("--status"), capsys.readouterr().out)[1]
    owner.write(False, 4, owner.mine()[1])
    assert go("--join") == 0 and os.path.exists(two.old.root + "/was-console/4/tracker.db") and go("--join") == 0


def test_real_commands_are_refused_in_a_test():
    with pytest.raises(wdhome.LiveStateInTest):
        cm.Hands().ssh("me@w1", "true")


def test_speed_is_told_as_how_many_times_faster_the_new_pc_is(two):
    def bench(ms):
        return json.dumps({"screens": {"issues": {"ms": ms, "times": [ms], "cold": ms, "n": 1}}, "load": {"before": 0, "after": 0}, "sec": 1})
    ran, ssh = [], two.ssh
    two.run = lambda argv, data=None, sec=60, env=None: ran.append(argv) or (0, bench(900), "")
    two.ssh = lambda target, command, data=None, sec=60: (0, bench(300), "") if "movebench.py" in command else ssh(target, command, data, sec)
    got = cm.speed(cm.Trip({"from": "tw", "to": "w1", "ssh": "me@w1"}))
    assert got["verdict"] == "faster" and got["all"] == 3.0 and got["screens"]["issues"] == {"here": 900, "there": 300, "times": 3.0}
    assert ran and not any(f.endswith("x.db") for pc in (two.old, two.new) for f in pc.tree())       # 사본이 안 남는다


def test_the_deploy_lock_is_asked_once_with_the_whole_limit(two, capsys):
    asked, before = [], picture(two)
    two.mp.setattr(hold, "grip", lambda wait=0: asked.append((wait, "끝나기를 기다린다" in capsys.readouterr().out)))
    assert go("w1", "--yes", "w1") == 1
    assert asked == [(cm.WAIT_SEC, True)] and "분을 기다려도" in cm.ledger()["why"] and ("tw", "quiet") not in two.log
    intact(two, before)


def test_starting_from_the_copy_is_handed_over_with_its_own_words(monkeypatch):
    import fromcopy
    got = []
    monkeypatch.setattr(fromcopy, "main", lambda argv: got.append(argv) or 0)
    assert go("--from-copy", "--copy", "x") == go("--go") == 0 and got == [["--from-copy", "--copy", "x"], ["--go"]]


def test_a_file_rewritten_within_the_same_second_is_sent_again(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    hands = cm.Hands()
    hands.run = lambda argv, data=None, sec=60, env=None: subprocess.run(argv, capture_output=True, text=True)
    for text, ns in (("one1", 100_000_000), ("two2", 900_000_000)):
        (a / "f").write_text(text)
        os.utime(a / "f", ns=(0, 1_790_000_000 * 10**9 + ns))
        assert hands.rsync(["-a", f"{a}/", f"{b}/"]).returncode == 0
    assert (b / "f").read_text() == "two2"


def crash(two, spec, when):
    done = nth(two, spec, lambda: (_ for _ in ()).throw(Boom()), when)
    with pytest.raises(Boom):
        go("w1", "--yes", "w1")
    assert done
    two.cut = lambda *a: None


def test_lost_is_refused_while_the_new_pc_answers(two, capsys):
    before = picture(two)
    crash(two, "smoke", "after")
    assert go("--undo", "--lost") == 1 and "살아서 답한다" in capsys.readouterr().err and not owner.state().here and not two.old.active
    assert go("--undo") == 0
    intact(two, before)


@pytest.mark.parametrize("when", ["before", "after"])
def test_a_new_pc_that_dies_in_the_last_step_gives_the_console_back(two, when, capsys):
    crash(two, "go", when)

    def cut(verb, _when):
        if two.log[-1][0] == "w1":
            raise ConnectionError
    two.cut = cut
    assert go("--undo") == 1 and "--undo --lost" in capsys.readouterr().err and not owner.state().here      # 앞으로도 못 가고, 갈 길을 말한다
    t = two.t
    assert go("--undo", "--lost") == 0, capsys.readouterr().err
    assert owner.state().here and two.old.active == set(UNITS) and not hold.why() and two.t - t < 30 and "--join" in capsys.readouterr().out


def test_undo_leaves_no_secret_on_the_new_pc_but_keeps_the_big_data(two):
    for spec in ("yield", "smoke"):             # 앉기 앞, 앉은 뒤
        crash(two, spec, "before")
        assert go("--undo") == 0
        room = os.path.join(two.new.root, "move", "in")
        left = [os.path.join(d, f) for d, _s, fs in os.walk(room) for f in fs]
        assert left and not any(SECRET.encode() in open(p, "rb").read() for p in left)
        assert os.path.exists((two.new.root + f"/was-seat/{cm.ledger()['sat']}" if spec == "smoke" else room) + "/home" "/files/a")
        assert not os.path.exists(room + "/home" "/tls") and not os.path.exists(room + "/out")


def test_join_opens_the_direct_address_again_and_so_does_a_second_time(two, capsys):
    owner.write(False, 4, owner.mine()[1])
    want = ("tw", ("192.0.2.8", config.CONSOLE_PORT))
    assert go("--join") == 0 and two.placed == [want]
    assert go("--join") == 0 and two.placed == [want, want]
    two.mp.setattr(front, "place", lambda *a, **k: (_ for _ in ()).throw(front.Failed("자리가 없다")))
    assert go("--join") == 0 and "못 열었다" in capsys.readouterr().out and not owner.state().here


@pytest.mark.parametrize("there, fix", [(("me", "w2", "22"), "me@192.0.2.2 로"), (("you", "192.0.2.2", "22"), "me@192.0.2.2 로"), (("me", "192.0.2.2", "22"), "")])
def test_a_worker_whose_alias_resolves_elsewhere_blocks_with_the_real_place(two, monkeypatch, capsys, there, fix):
    with contextlib.closing(tracker.connect()) as c:
        c.execute("UPDATE pc SET ssh='w2', jobs='session' WHERE name='w2'")
        c.commit()
    monkeypatch.setattr(cm, "_where", lambda t: ["me", "tw", "22"] if t != "w2" else list(there) if os.environ["HOME"].endswith("/w1") else ["me", "192.0.2.2", "22"])
    assert go("--check", "w1") == (1 if fix else 0)
    assert (fix in capsys.readouterr().out) if fix else True


LATE = """
import sqlite3, sys, os, time
c = sqlite3.connect(sys.argv[1])
c.execute("SELECT count(*) FROM setting").fetchone()
open(sys.argv[2], "w").close()
while not os.path.exists(sys.argv[3]):
    time.sleep(0.02)
c.execute("INSERT INTO setting(key, value, updated) VALUES('late', '늦게 쓴 것', '2026-12-27')")
c.commit()
c.close()
"""


@pytest.mark.parametrize("undo", [False, True])
def test_a_write_by_a_program_that_opened_the_db_just_before_the_hand_over_survives(two, tmp_path, undo, capsys):
    """나를 것을 센 뒤, 주인이 바뀌기 앞에 연 프로그램. SQLite 는 이름이 바뀐 DB 에 체크포인트를 안 해서 쓴 것이 옛 자리의 `-wal` 에만 있다."""
    opened, moved, kids = tmp_path / "opened", tmp_path / "moved", []
    with contextlib.closing(sqlite3.connect(two.old.root + "/tracker.db")) as c:
        c.execute("PRAGMA journal_mode=WAL")
    let_in, apply = seat.let_in, seat._apply

    def late(ask=None):
        if seat._book("yield") and not kids:
            kids.append(subprocess.Popen([sys.executable, "-c", LATE, two.old.root + "/tracker.db", str(opened), str(moved)]))
            while not opened.exists():
                time.sleep(0.02)
        return let_in(ask)

    def applied(ops, odd):
        apply(ops, odd)
        moved.touch()
    two.mp.setattr(seat, "let_in", late)
    two.mp.setattr(seat, "_apply", applied)
    if undo:
        nth(two, "sit", lambda: (_ for _ in ()).throw(cm.Stop("졌다")), "before")
    assert go("w1", "--yes", "w1") == (1 if undo else 0), capsys.readouterr().err
    assert kids and kids[0].wait(10) == 0
    pc = two.old if undo else two.new
    with contextlib.closing(sqlite3.connect(pc.root + "/tracker.db")) as c:
        assert c.execute("SELECT value FROM setting WHERE key='late'").fetchone() == ("늦게 쓴 것",)
    if not undo:
        assert not [n for n in os.listdir(two.old.root) if n.startswith("tracker.db-")]


def test_a_new_pc_that_died_in_the_last_step_and_joined_can_be_moved_to_again(two, capsys):
    crash(two, "go", "before")

    def cut(verb, _when):
        if two.log[-1][0] == "w1":
            raise ConnectionError
    two.cut = cut
    assert go("--undo", "--lost") == 0
    two.cut = lambda *a: None
    with two.at(two.new):                       # 돌아와서 스스로 물러났다(ownerask)
        two.new.active.clear()
        owner.write(False, owner.state().gen + 1, owner.mine()[1])
        assert go("--join") == 0, capsys.readouterr().err
        assert not seat._book("sit") and not os.path.exists(two.new.root + "/move/in") and not hold.why()
    two.t = 1000.0
    assert go("w1", "--yes", "w1") == 0, capsys.readouterr().err


def test_join_is_refused_on_a_seat_half_taken(two, capsys):
    crash(two, "sit", "after")
    with two.at(two.new):
        seat._write("sit", {**seat._book("sit"), "done": False})
        owner.write(False, owner.state().gen, owner.mine()[1])
        assert go("--join") == 1 and "앉다 만" in capsys.readouterr().err


def test_an_empty_deploy_folder_left_by_a_broken_sending_does_not_block(two, capsys):
    os.makedirs(two.new.top + "/deploy", exist_ok=True)
    assert not os.listdir(two.new.top + "/deploy")
    assert go("w1", "--yes", "w1") == 0, capsys.readouterr().err
