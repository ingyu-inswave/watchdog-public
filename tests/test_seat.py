"""이슈 #20676 판 8 — 관제소의 자리에 앉고 내리기. 두 번 해도 같은가, 어느 반걸음에서 죽어도 되돌리면 처음과 같은가, 점검에서 지면 아무것도 안 바뀌나."""
import contextlib
import http.server
import json
import os
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import threading

import pytest

import config
import front
import hold
import homefiles
import hubturn
import owner
import pcagent
import pclink
import pcs
import quarantine
import seat
import sitecfg
import tracker
import wdhome

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUB = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGtestkey hub@tw"
SECRET = "s3cr3t-token-value-0123456789abcdef"
SLIM = b"SQLite format 3\0" + b"\0" * 52 + pcagent.SLIM_MARK + b"\0" * 60


class Boom(BaseException):
    """여기서 죽었다."""


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    """관제소 PC `tw` 와 작업자 둘의 DB. `w2` 에는 옮긴 이슈가 남아 있다."""
    path = str(tmp_path_factory.mktemp("db") / "tracker.db")
    with contextlib.closing(tracker.connect(path)) as c:
        t = "2026-12-20T10:00:00"
        for name, ssh, jobs in (("tw", "local", "run"), ("w1", "me@w1", "session"), ("w2", "me@w2", "session")):
            c.execute("INSERT INTO pc(name, ssh, jobs, session_slots, created, updated) VALUES (?,?,?,2,?,?)", (name, ssh, jobs, t, t))
        need = [r["name"] for r in c.execute("PRAGMA table_info(pc_move)") if r["notnull"] and r["dflt_value"] is None and not r["pk"]]
        cells = {**dict.fromkeys(need, t), "issue_id": 7, "pc": "w2", "done_at": t}
        c.execute(f"INSERT INTO pc_move({', '.join(cells)}) VALUES ({', '.join('?' * len(cells))})", tuple(cells.values()))
        c.commit()
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return path


class Pc:
    """가짜 홈 하나와 그 systemd."""
    def __init__(self, top, mp):
        self.top, self.mp, self.root = str(top), mp, str(top / ".watchdog")
        self.enabled, self.active, self.calls, self.downs = set(), set(), [], 0
        os.makedirs(self.root + "/run", mode=0o700)
        self.on()

    def on(self):
        for k, v in (("HOME", self.top), ("WATCHDOG_HOME", self.root)):
            self.mp.setenv(k, v)
        self.mp.setattr(config, "PC_SSH_KEY", self.top + "/.ssh/id_watchdog_pc")
        self.mp.setattr(config, "TOKEN_PATH", self.root + "/token")
        self.mp.setattr(seat, "_systemctl", self.ctl)
        self.mp.setattr(pclink, "down", self.down)
        return self

    def down(self, wait=0):
        self.downs += 1
        return ""

    def ctl(self, args):
        self.calls.append(args)
        verb, names = args[0], [a for a in args[1:] if not a.startswith("--")]
        for n in names:
            if verb in ("enable", "disable"):
                (self.enabled.add if verb == "enable" else self.enabled.discard)(n)
            if verb == "start" or verb == "enable" and "--now" in args:
                self.active.add(n)
            if verb == "stop" or verb == "disable" and "--now" in args:
                self.active.discard(n)
        if verb == "is-enabled":
            return (0, "enabled") if names[0] in self.enabled else (1, "disabled")
        if verb == "is-active":
            return (0, "active") if names[0] in self.active else (3, "inactive")
        return 0, ""

    def put(self, rel, text="", mode=0o600):
        p = os.path.join(self.top, rel)
        os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
        with open(p, "wb") as f:
            f.write(text if isinstance(text, bytes) else text.encode())
        os.chmod(p, mode)
        return p

    def stock(self):
        """받은 것(DB 말고)을 외워 도로 놓는 함수 — 내려오면 `was-seat` 로 가거나 지워지고, 다시 옮길 때 다시 온다."""
        room = os.path.join(self.root, "move", "in")
        had = {p: open(p, "rb").read() for d, _s, fs in os.walk(room) for p in (os.path.join(d, f) for f in fs) if re.search(r"/in/(out/|home/(?!tracker\.db$))", p)}

        def again():
            for p, data in had.items():
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "wb") as f:
                    f.write(data)
                os.chmod(p, 0o600)
        assert had
        return again

    def tree(self):
        """홈 아래의 모든 것. 잠금, 주인 파일(번호는 는다), 앉았던 자리의 것은 뺀다."""
        out = {}
        for d, dirs, files in os.walk(self.top):
            for n in [*files, *(x for x in dirs if os.path.islink(os.path.join(d, x)) or not os.listdir(os.path.join(d, x)))]:
                p = os.path.join(d, n)
                rel = os.path.relpath(p, self.top)
                if n.endswith(".lock") or n == "owner.json" or rel.startswith(".watchdog/was-seat") or rel in (".watchdog/move", ".config/systemd/user", ".local/share"):
                    continue
                st = os.lstat(p)
                out[rel] = os.readlink(p) if stat.S_ISLNK(st.st_mode) else "dir" if stat.S_ISDIR(st.st_mode) else (stat.S_IMODE(st.st_mode), open(p, "rb").read())
        return out


def names_on(*extra):
    return ["batch.timer", "console.service", "watchdog.timer", *extra]


@pytest.fixture
def new(tmp_path, monkeypatch, base):
    """작업자 `w1` — 받을 것이 `move/in` 에 다 왔다."""
    monkeypatch.delenv("WATCHDOG_SITE", raising=False)
    pc = Pc(tmp_path / "new", monkeypatch)
    w = ".watchdog/"
    owner.write(False, 3, "tw-host")
    pc.put(w + "run/link-gen", "3")
    pc.put(w + "run/pc-name", "w1")
    pc.put(w + "run/moved-w9.json", "{}")                                   # 앞서 관제소이던 때의 것
    pc.put(w + "tracker.db", SLIM, 0o400)
    pc.put(w + "tracker.db-shm", b"shm")
    pc.put(w + "site.toml", pcagent.CODE_SITE_HEAD + "\n")
    pc.put(w + "token", "worker")
    pc.put(w + "files/a", "작업자의 사본")
    pc.put(w + "code-cache/x", "남는 것")
    pc.put(".config/systemd/user/batch.service", "앞의 유닛")
    pc.put(".config/systemd/user/mine.service", "남의 유닛")
    pc.put(".local/share/watchdog-pc/pcagent.py", "옛 짝")
    pc.put(".local/share/watchdog-pc/code/bin/watchdog", "x")
    pc.put(".ssh/authorized_keys", "ssh-rsa BBBB 사람\n")
    pc.put("src/bin/watchdog", "x")
    pc.put("src/bin/deploy-console", "x")
    os.makedirs(pc.top + "/.local/bin")
    os.symlink(pc.top + "/.local/share/watchdog-pc/code/bin/watchdog", pc.top + "/.local/bin/watchdog")
    for f in ("console.py", "pclink.py", "dbdoor.py", "pcagent.py"):
        pc.put("deploy/" + f)
    i = w + "move/in/"
    seat.stage({})
    shutil.copyfile(base, pc.put(i + "home/tracker.db"))
    for n, text in (("site.toml", '[paths]\ndeploy_dir = "~/deploy"\ncli_bin = "~/src/bin"\n[me]\nname = "나"\n'), ("token", SECRET), ("files/a", "관제소의 것"),
                    ("reports/1/1.html", "리포트"), ("tls/console.crt", "c"), ("tls/console.key", "k"), ("timers-off.json", '{"off": ["watchdog", "calsync"]}')):
        pc.put(i + "home/" + n, text)
    pc.put(i + "out/.ssh/id_watchdog_pc", "PRIVATE " + SECRET)
    for u in homefiles.UNITS:
        pc.put(i + "units/" + u, "새 유닛 " + u)
    for u in ("calsync.timer", "calsync.service"):
        pc.put(i + "units/" + u, "새 유닛 " + u)
    return pc


ASK = {"gen": 5, "owner": "tw-host", "turn": {"old": "tw", "new": "w1", "ssh_old": "me@tw", "sessions": False}, "on": names_on("calsync.timer"),
       "local": {"console": {"bind": "127.0.0.1", "redirect": "https://192.0.2.8:8097"}}}


def rows(path):
    with contextlib.closing(sqlite3.connect(f"file:{path}?immutable=1", uri=True)) as c:
        return dict(c.execute("SELECT name, ssh FROM pc"))


def test_sitting_places_everything_and_then_becomes_the_owner(new, monkeypatch):
    real, seen = owner.write, []
    monkeypatch.setattr(owner, "write", lambda *a, **k: seen.append(rows(new.root + "/tracker.db")) or real(*a, **k))
    got = seat.call("sit", ASK)
    assert got["ok"], got
    assert seen == [{"tw": "me@tw", "w1": "local", "w2": "me@w2"}]                 # DB 가 놓이고 뒤집힌 뒤에 주인이 된다
    assert owner.state()[:3] == (True, 5, "tw-host") and hold.why() == seat.HOLD_WHY
    w = new.root + "/"
    assert open(w + "files/a").read() == "관제소의 것" and open(w + "was-worker/5/files/a").read() == "작업자의 사본"
    assert open(w + "was-worker/5/tracker.db", "rb").read() == SLIM and not os.path.exists(w + "tracker.db-shm")
    assert os.path.exists(w + "code-cache/x") and os.path.exists(w + "was-worker/5/run/moved-w9.json")
    assert sitecfg.load(w + "site.toml")["console"] == ASK["local"]["console"]
    assert open(new.top + "/.ssh/id_watchdog_pc").read().endswith(SECRET) and stat.S_IMODE(os.stat(new.top + "/.ssh/id_watchdog_pc").st_mode) == 0o600
    assert open(new.top + "/.local/share/watchdog-pc/pcagent.py", "rb").read() == open(WD + "/pcagent.py", "rb").read()
    assert os.readlink(new.top + "/.local/bin/watchdog") == new.top + "/src/bin/watchdog"
    assert rows(w + "move/in/home" "/tracker.db")["tw"] == "local"                     # 보낸 것은 그대로다
    assert not new.enabled and not new.active and [c for c in new.calls if c[0] not in ("daemon-reload",)] == []       # 꺼진 채
    assert got["on"] == ["batch.timer", "watchdog.timer"]                          # 화면에서 끈 것은 빠진다. 엔진은 끌 수 없다
    assert got["moved"] == ["w2"] and quarantine.read("w2")["target"] == "me@w2" and quarantine.read("w2")["gen"] == 5
    assert SECRET not in json.dumps(got) and SECRET not in open(w + "move/sit.json").read()
    before = new.tree()
    assert seat.call("sit", ASK)["ok"] and new.tree() == before


def test_go_turns_on_only_what_was_on_and_keeps_the_screen_switches(new, monkeypatch):
    assert seat.call("sit", ASK)["ok"]
    monkeypatch.setattr(tracker, "connect", lambda *a, _r=tracker.connect: _r(new.root + "/tracker.db"))
    got = seat.call("go", {"last": {"from": "tw", "to": "w1"}})
    assert got == {"ok": True, "on": ["batch.timer", "watchdog.timer"]} and new.enabled == new.active == set(got["on"]) and not hold.why()
    with contextlib.closing(sqlite3.connect(new.root + "/tracker.db")) as c:
        assert json.loads(c.execute("SELECT value FROM setting WHERE key='move.last'").fetchone()[0]) == {"from": "tw", "to": "w1", "gen": 5}
    assert not os.path.exists(new.root + "/move/in")
    assert seat.call("go", {}) == {"ok": True, "already": True} and "되옮기기" in seat.call("rise", {"gen": 6})["why"]


def test_rising_after_a_run_keeps_what_was_written(new):
    before, again = new.tree(), new.stock()
    assert seat.call("sit", ASK)["ok"]
    with contextlib.closing(sqlite3.connect(new.root + "/tracker.db")) as c:
        c.execute("INSERT INTO setting(key, value, updated) VALUES ('x', '쓴 것', '')")
        c.commit()
    new.put(".watchdog/run/link-w2.json", "{}")
    for n in ("files/b", "reports/2/1.html", "google/token.json", "google/seen.txt", "usage.db"):
        new.put(".watchdog/" + n, "앉아서 온 것")
    seat._write("sit", {**seat._book("sit"), "started": 1000.0})
    new.active |= {"console.service"}
    new.enabled |= {"console.service"}
    assert "커야" in seat.call("rise", {"gen": 5})["why"]
    kept = {"kept": new.root + "/was-seat/5", "since": 1000.0}
    assert seat.call("rise", {"gen": 6}) == {"ok": True, "gen": 6, "used": True, **kept}
    was = new.root + "/was-seat/5/home/"
    assert [open(was + n).read() for n in ("files/a", "files/b", "reports/2/1.html", "google/seen.txt")] == ["관제소의 것", *["앉아서 온 것"] * 3]
    assert not {"token", "tls", "tracker.db"} & set(os.listdir(was)) and os.listdir(was + "google") == ["seen.txt"]
    assert not any(SECRET.encode() in open(os.path.join(d, f), "rb").read() for d, _s, fs in os.walk(new.root + "/was-seat") for f in fs)
    assert not os.path.exists(new.root + "/move/in/home" "/token") and not os.path.exists(new.root + "/move/in/out") and os.path.exists(new.root + "/move/in/home" "/tracker.db")
    again()
    assert new.tree() == before and not new.enabled and not new.active and new.downs == 1 and not hold.why()
    with contextlib.closing(sqlite3.connect(new.root + "/was-seat/5/db/tracker.db")) as c:
        assert c.execute("SELECT value FROM setting WHERE key='x'").fetchone() == ("쓴 것",)
    assert owner.state()[:3] == (False, 6, "tw-host") and os.path.exists(new.root + "/was-seat/5/run/link-w2.json")
    assert seat.call("rise", {"gen": 6}) == {"ok": True, "already": True}
    assert seat.call("rise", {"gen": 6, "sat": 5}) == {"ok": True, "already": True, **kept}                  # 앞 답이 끊겨 다시 물었다
    assert new.root + "/was-seat/5/home" "/files" in seat.call("stage", {})["link_dest"]["files"]               # 다음 번에 다시 안 보낸다
    again()
    assert new.tree() == before and seat.call("sit", {**ASK, "gen": 7})["ok"]                                # 다시 앉을 수 있다


def test_the_old_hubs_deploy_notice_does_not_come_along(new):
    with contextlib.closing(tracker.connect(new.root + "/move/in/home" "/tracker.db")) as c:
        tracker.deploy_say(c, "deploy-console:7", 1)
        c.commit()
        c.execute("PRAGMA journal_mode=DELETE")
    assert seat.call("sit", ASK)["ok"]
    with contextlib.closing(sqlite3.connect(new.root + "/tracker.db")) as c:
        assert c.execute("SELECT count(*) FROM deploy_state").fetchone() == (0,)


def test_two_seats_with_one_number_do_not_mix(new):
    """사본으로 켜기를 그만두면 번호가 되돌아가, 다시 켤 때 같은 번호로 앉는다."""
    again = new.stock()
    for text in ("하나", "둘"):
        assert seat.call("sit", ASK)["ok"]
        new.put(".watchdog/files/b", text)
        got = seat.call("rise", {"gen": 6, "unsaid": True})
        assert open(got["kept"] + "/home" "/files/b").read() == text and seat.call("rise", {"gen": 6, "sat": 5})["kept"] == got["kept"]
        again()
        heard = new.root + "/run/link-gen"
        if os.path.exists(heard):
            os.unlink(heard)
    assert got["kept"].endswith("/was-seat/5.2") and open(new.root + "/was-seat/5/home" "/files/b").read() == "하나"


SEAMS = ((seat, "_shift"), (seat, "_put"), (seat, "_relink"), (seat, "_systemctl"), (owner, "write"), (hold, "put"), (hold, "lift"), (quarantine, "add"),
         (sitecfg, "write_local"), (seat, "_close"), (front, "place"), (front, "drop"))


@contextlib.contextmanager
def dying(at, late):
    """바꾸는 부르기의 `at` 번째에서 죽는다. `late` 면 그것을 한 뒤에. → 죽었나를 담는 목록."""
    n, dead = [0], []
    with pytest.MonkeyPatch.context() as mp:
        for mod, name in SEAMS:
            def hit(*a, _do=getattr(mod, name), **k):
                n[0] += 1
                if n[0] == at and not late:
                    dead.append(1)
                    raise Boom
                got = _do(*a, **k)
                if n[0] == at:
                    dead.append(1)
                    raise Boom
                return got
            mp.setattr(mod, name, hit)
        yield dead


def crash_all(pc, do, undo, before, late):
    """`do` 를 반걸음마다 죽이고 `undo` 로 처음에 돌아오나. 되돌리다가도 한 번씩 죽는다 → 걸음 수."""
    at = 0
    while True:
        at += 1
        with dying(at, late) as dead:
            with contextlib.suppress(Boom):
                do(10 * at)
        if dead and at % 3 == 0:
            with dying(at // 3, late), contextlib.suppress(Boom):
                undo(10 * at + 5)
        undo(10 * at + 5)
        now = pc.tree()
        assert {k for k in now.keys() ^ before.keys()} == set() and now == before, f"{at}번째 걸음({'뒤' if late else '앞'})"
        if not dead:
            return at


@pytest.mark.parametrize("late", [False, True])
def test_dying_at_any_step_of_sitting_can_be_undone(new, late):
    before, again = new.tree(), new.stock()
    steps = crash_all(new, lambda g: seat.sit({**ASK, "gen": g}), lambda g: seat.rise({"gen": g}) and again(), before, late)
    assert steps > 40 and not owner.state().here and not hold.why()


def test_a_death_in_sitting_can_also_be_carried_on(new):
    for at in (3, 9, 17, 30, 38):
        with dying(at, False), contextlib.suppress(Boom):
            seat.sit(ASK)
    assert seat.call("sit", ASK)["ok"] and owner.state().here and rows(new.root + "/tracker.db")["w1"] == "local"


@pytest.mark.parametrize("breaks, why", [
    (lambda p: os.unlink(p.root + "/move/in/home" "/tracker.db"), "tracker.db 이 없"),
    (lambda p: p.put(".watchdog/move/in/home" "/tracker.db", SLIM), "작은 사본"),
    (lambda p: p.put(".watchdog/move/in/home" "/tracker.db", b"x" * 200), "SQLite"),
    (lambda p: p.put(".watchdog/move/in/home" "/tracker.db-wal", b"x"), "DB 곁의"),
    (lambda p: p.put(".watchdog/move/in/home" "/owner.json", "{}"), "owner.json"),
    (lambda p: p.put(".watchdog/move/in/home" "/token", ""), "token"),
    (lambda p: p.put(".watchdog/move/in/home" "/site.toml", f"[a\n{SECRET}"), "못 읽는다"),
    (lambda p: p.put(".watchdog/move/in/home" "/site.toml", pcagent.CODE_SITE_HEAD + "\n"), "가려 쓴"),
    (lambda p: os.unlink(p.root + "/move/in/units/batch.timer"), "batch.timer"),
    (lambda p: os.unlink(p.top + "/deploy/dbdoor.py"), "배포 사본"),
    (lambda p: p.put(".watchdog/run/link-gen", "9"), "커야"),
    (lambda p: p.put(".watchdog/run/link-gen", "뭐"), ""),
    (lambda p: p.put(".watchdog/move/in/out/.watchdog/run/x", "x"), "밖의 파일"),
])
def test_a_bad_input_is_refused_before_anything_moves(new, breaks, why):
    breaks(new)
    before = new.tree()
    got = seat.call("sit", ASK)
    assert not got["ok"] and why in got["why"] and SECRET not in got["why"]
    assert new.tree() == before and not owner.state().here and not new.calls


def test_another_hub_or_a_plain_pc_is_not_taken(new):
    assert "이름이 다르다" in seat.call("sit", {**ASK, "owner": "딴 관제소"})["why"]
    os.unlink(owner.path())
    assert "작업자가 아니다" in seat.call("sit", ASK)["why"]


def test_a_broken_db_leaves_the_pc_a_worker(new):
    before, again = new.tree(), new.stock()
    got = seat.call("sit", {**ASK, "turn": {**ASK["turn"], "old": "w2"}})
    assert not got["ok"] and "등록 표" in got["why"] and not owner.state().here
    assert seat.call("rise", {"gen": 6})["ok"] and again() is None and new.tree() == before


def test_starting_puts_the_door_and_the_links_before_the_console(new, monkeypatch):
    said = []
    monkeypatch.setattr(pclink, "settle", lambda follow_table: said.append((follow_table, set(new.active))) or "")
    assert "sit 이 먼저" in seat.call("start", {})["why"] and not said
    assert seat.call("sit", ASK)["ok"] and seat.call("start", {})["ok"]
    assert said == [(True, set())] and new.enabled == new.active == {"console.service"} and hold.why()
    monkeypatch.setattr(pclink, "settle", lambda follow_table: "문이 없다")
    assert "문이 없다" in seat.call("start", {})["why"]


def test_smoke_opens_three_screens_or_says_which_did_not(monkeypatch):
    lost = set()

    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(500 if self.path in lost else 200)
            self.end_headers()
            self.wfile.write(b"x" * 9)

        def log_message(self, *a):
            pass
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        monkeypatch.setattr(config, "OPS_SVC_BASE", f"http://127.0.0.1:{srv.server_port}")
        monkeypatch.setattr(config, "console_opener", lambda url, *a: None)
        got = seat.call("smoke", {"sec": 5})
        assert got["ok"], got
        assert [s["path"] for s in got["screens"]] == list(seat.SMOKE) and all(s["bytes"] == 9 for s in got["screens"])
        lost.add("/settings")
        assert "/settings" in seat.call("smoke", {"sec": 0.1})["why"]
        srv.shutdown()


# ── 넘기는 쪽 ───────────────────────────────────────────────────────────────

@pytest.fixture
def old(tmp_path, monkeypatch, base):
    monkeypatch.delenv("WATCHDOG_SITE", raising=False)
    pc, w = Pc(tmp_path / "old", monkeypatch), ".watchdog/"
    shutil.copyfile(base, pc.put(w + "tracker.db"))
    for n, text in (("site.toml", '[me]\nname = "나"\n'), ("site.local.toml", "[pc]\n"), ("token", SECRET), ("usage.db", "u"), ("files/a", "첨부"), ("reports/1/1.html", "리포트"),
                    ("agents-state.json", "{}"), ("search/x", "x"), ("app-console-id", "id"), ("session-ctl/x", "x"), ("남의것", "x"), ("run/links-want.json", "[]"),
                    ("run/moved-w2.json", "{}"), ("run/link-gen", "2"), ("run/pcrun-1", "x")):
        pc.put(w + n, text)
    pc.put(".ssh/id_watchdog_pc.pub", PUB + "\n")
    pc.put(".ssh/authorized_keys", "ssh-rsa BBBB 사람", 0o644)                        # 끝에 줄바꿈이 없다
    for u in homefiles.UNITS:
        pc.put(".config/systemd/user/" + u, u)
    for u in ("console-api.service", "batch-api.timer", "stt-ingest.timer"):
        pc.put(".config/systemd/user/" + u, u)
    pc.enabled |= {"console.service", "batch.timer", "console-api.service", "batch-api.timer", "stt-ingest.timer"}      # talk-index.timer 는 꺼 뒀다
    pc.active |= pc.enabled
    return pc


def test_yielding_makes_a_worker_and_leaves_what_comes_back(old):
    others = {"console-api.service", "batch-api.timer", "stt-ingest.timer"}
    got = seat.call("yield", {"gen": 5})
    assert got["ok"] and got["on"] == ["batch.timer", "console.service"] and got["left"] == ["남의것"], got
    assert owner.state()[:2] == (False, 5) and owner.state().owner.startswith(socket.gethostname())
    was = old.root + "/was-console/5/"
    assert sorted(os.listdir(was)) == ["agents-state.json", "app-console-id", "run", "search", "site.local.toml", "site.toml", "tracker.db"]
    assert sorted(os.listdir(was + "run")) == ["links-want.json", "moved-w2.json"]
    for n in ("usage.db", "files/a", "reports/1/1.html", "token", "session-ctl/x", "남의것", "run/link-gen", "run/pcrun-1"):
        assert os.path.exists(f"{old.root}/{n}"), n
    assert old.enabled == old.active == others and old.downs == 1
    touched = {a for c in old.calls for a in c[1:]}
    assert touched <= set(homefiles.UNITS) and not touched & others
    keys = open(old.top + "/.ssh/authorized_keys").read()
    assert keys.splitlines()[1:] == [pcs._key_line(PUB)]
    assert stat.S_IMODE(os.stat(old.top + "/.ssh/authorized_keys").st_mode) == 0o644 and keys.startswith("ssh-rsa BBBB 사람\ncommand=")
    pcagent._slim_room(old.root + "/tracker.db")                                    # 다리가 작은 사본을 놓을 수 있다
    before = old.tree()
    assert seat.call("yield", {"gen": 5})["ok"] and old.tree() == before


def test_unyield_brings_the_console_back_over_what_the_new_hub_placed(old):
    before = old.tree()
    assert seat.call("yield", {"gen": 5})["ok"]
    for n, data in (("tracker.db", SLIM), ("site.toml", pcagent.CODE_SITE_HEAD.encode()), ("run/link-gen", b"5")):
        old.put(".watchdog/" + n, data)                                             # 새 관제소의 다리가 놓았다
    assert "커야" in seat.call("unyield", {"gen": 5})["why"]
    got = seat.call("unyield", {"gen": 6})
    assert got["ok"] and owner.state()[:2] == (True, 6) and {"console.service", "batch.timer"} <= old.enabled & old.active
    assert "talk-index.timer" not in old.enabled | old.active
    assert open(old.root + "/was-worker/5/tracker.db", "rb").read() == SLIM
    old.put(".watchdog/run/link-gen", "2")
    assert {k: v for k, v in old.tree().items() if "was-worker" not in k} == before
    assert seat.call("unyield", {"gen": 6}) == {"ok": True, "already": True}


@pytest.mark.parametrize("late", [False, True])
def test_dying_at_any_step_of_yielding_can_be_undone(old, late):
    before, on = old.tree(), set(old.enabled)
    steps = crash_all(old, lambda g: seat.give({"gen": g}), lambda g: seat.unyield({"gen": g}), before, late)
    assert steps > 40 and owner.state().here and old.enabled == old.active == on


def test_quiet_alone_is_undone_and_survives_a_reboot(old):
    on = set(old.enabled)
    assert seat.call("quiet", {}) == {"ok": True, "on": ["batch.timer", "console.service"]}
    assert old.enabled == on and "console.service" not in old.active               # 켜짐은 남아 다시 켜지면 뜬다
    assert seat.call("quiet", {})["on"] == ["batch.timer", "console.service"]      # 두 번째도 처음의 것을 말한다
    assert seat.call("unyield", {"gen": 6})["ok"] and old.active == on and owner.state().gen == 0


def test_quiet_stops_the_terminal_shells_after_the_console(old, monkeypatch, capsys):
    """새 자리의 관제소는 이 PC 의 셸을 못 닫는다(이슈 #20898). 셸을 못 세어도 넘기기는 간다."""
    import termdoor
    real, said = seat._systemctl, []
    monkeypatch.setattr(seat, "_systemctl", lambda args: said.append(tuple(args)) or ((0, "") if "watchdog-term-" in args[-1] else real(args)))
    monkeypatch.setattr(termdoor, "units", lambda: ["watchdog-term-0123456789ab"])
    assert seat.call("quiet", {})["ok"]
    assert said.index(("stop", "console.service")) < said.index(("stop", "watchdog-term-0123456789ab"))
    assert seat.call("unyield", {"gen": 6})["ok"]

    def boom():
        raise OSError("소켓")
    monkeypatch.setattr(termdoor, "units", boom)
    assert seat.call("quiet", {})["ok"] and "터미널 셸을 못 닫았다" in capsys.readouterr().err


def test_undoing_quiet_also_takes_back_the_early_let_in(old):
    before = old.tree()
    assert seat.call("let-in", {})["ok"] and seat.call("quiet", {})["ok"] and seat.call("unyield", {"gen": 6})["ok"] and old.tree() == before


def test_an_open_db_or_an_odd_key_line_stops_the_yield_before_the_owner_changes(old, monkeypatch):
    monkeypatch.setattr(seat, "OPEN_SEC", 0.1)
    p = subprocess.Popen([sys.executable, "-c", "import sys; f = open(sys.argv[1]); print(1, flush=True); sys.stdin.read()", old.root + "/tracker.db"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        p.stdout.readline()
        got = seat.call("yield", {"gen": 5})
        assert "안 놓는다" in got["why"] and str(p.pid) in got["why"] and owner.state().here and os.path.exists(old.root + "/site.toml")
    finally:
        p.communicate()
    assert seat.call("unyield", {"gen": 6})["ok"]
    old.put(".ssh/authorized_keys", PUB + "\n")
    before = old.tree()
    assert "다른 꼴" in seat.call("yield", {"gen": 7})["why"] and old.tree() == before and "console.service" in old.active


def test_a_program_that_opened_the_db_just_before_is_waited_for_after_the_step_down(old, monkeypatch):
    """주인이 바뀌기 바로 앞에 연 것은 옮긴 자리의 DB 를 쥐고 있다. 놓기 앞에 뜨면 그것이 쓴 것이 빠진다."""
    monkeypatch.setattr(seat, "OPEN_SEC", 0)
    before = old.tree()
    monkeypatch.setattr(seat, "_openers", lambda path: ["triage(7)"] if "was-console" in path else [])
    got = seat.call("yield", {"gen": 5})
    assert "안 놓는다" in got["why"] and "triage(7)" in got["why"] and "마저" in seat.call("done", {})["why"]
    assert seat.call("unyield", {"gen": 6})["ok"] and old.tree() == before
    monkeypatch.setattr(seat, "_openers", lambda path: [])
    assert seat.call("yield", {"gen": 7})["ok"] and seat.call("done", {})["ok"]


def test_cargo_after_the_step_down_comes_from_both_places(old):
    want = {i["to"]: i["kind"] for i in seat.cargo()["items"]}
    assert seat.call("yield", {"gen": 5})["ok"]
    old.put(".watchdog/tracker.db", SLIM)
    got = seat.cargo(was=5)["items"]
    assert {i["to"]: i["kind"] for i in got} == want
    at = {i["to"]: i["from"] for i in got}
    assert at["home/tracker.db"] == old.root + "/was-console/5/tracker.db" and at["home/token"] == old.root + "/token" and at["home/usage.db"] == old.root + "/usage.db"


def test_a_hub_that_stepped_down_joins_as_a_worker(old):
    owner.write(False, 8, "tw-host")                                                # `ownerask` 가 물러나게 했다
    old.calls.clear()
    got = seat.call("yield", {"gen": 8})
    assert got["ok"] and os.path.exists(old.root + "/was-console/8/tracker.db") and not old.calls and owner.state()[:3] == (False, 8, "tw-host")
    old.put(".watchdog/tracker.db", SLIM)
    os.unlink(old.root + "/move/yield.json")
    assert seat.call("yield", {"gen": 8}) == {"ok": True, "already": True}


def test_letting_in_early_is_kept_by_the_yield_and_undone_once(old):
    before = old.tree()
    assert seat.call("let-in", {})["ok"] and seat.call("let-in", {})["ok"] and owner.state().here
    old.put(".ssh/authorized_keys", open(old.top + "/.ssh/authorized_keys").read() + "ssh-rsa CCCC 새 사람\n", 0o644)
    assert seat.call("yield", {"gen": 5})["ok"] and seat.call("unyield", {"gen": 6})["ok"]
    keys = open(old.top + "/.ssh/authorized_keys").read()
    assert keys == "ssh-rsa BBBB 사람\nssh-rsa CCCC 새 사람\n"
    old.put(".ssh/authorized_keys", "ssh-rsa BBBB 사람", 0o644)
    assert old.tree() == before


def test_the_hub_leaves_comes_back_and_leaves_again(old, base, tmp_path):
    """앞 번의 장부가 남아 다음 번을 막거나 옛 유닛 목록을 말하지 않는다."""
    hold.put("옮기는 중", "시험")
    assert "넘긴 적" in seat.call("done", {})["why"]
    assert seat.call("yield", {"gen": 5})["ok"] and seat.call("done", {})["ok"] and not hold.why()
    assert seat.call("done", {}) == {"ok": True, "already": True} and "--back" in seat.call("unyield", {"gen": 6})["why"]
    assert os.listdir(old.root + "/move") == ["seat.lock"] and os.path.exists(old.root + "/was-console/5/move/yield.json")
    i = old.root + "/move/in/"
    seat.stage({})
    shutil.copyfile(base, i + "home/tracker.db")
    with contextlib.closing(tracker.connect(i + "home/tracker.db")) as c:
        hubturn.turn(c, "tw", "w1", ssh_old="me@tw")
    for t in homefiles.DB_TAILS:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(i + "home/tracker.db" + t)
    for f in ("console.py", "pclink.py", "dbdoor.py", "pcagent.py"):
        old.put("deploy/" + f)
    old.put(".watchdog/move/in/home" "/site.toml", '[paths]\ndeploy_dir = "~/deploy"\n')
    old.put(".watchdog/move/in/home" "/token", SECRET)
    for u in homefiles.UNITS:
        old.put(".watchdog/move/in/units/" + u, "돌아온 " + u)
    got = seat.call("sit", {"gen": 6, "owner": owner.mine()[1], "turn": {"old": "w1", "new": "tw"}, "on": ["issue-remind.timer"]})
    assert got["ok"] and got["turned"]["back"] is True and rows(old.root + "/tracker.db") == rows(base), got
    assert seat.call("go", {})["on"] == ["issue-remind.timer"]
    got = seat.call("yield", {"gen": 7})
    assert got["ok"] and got["on"] == ["issue-remind.timer"] and owner.state()[:2] == (False, 7), got


# ── 재기와 부르는 꼴 ────────────────────────────────────────────────────────

def test_cargo_names_what_goes_and_what_is_unknown(old):
    got = seat.cargo()
    to = {i["to"]: i["kind"] for i in got["items"]}
    assert to["home/tracker.db"] == to["home/usage.db"] == "db" and to["home/files"] == "dir" and to["home/token"] == "file"
    assert not {"home/site.local.toml", "home/run", "home/owner.json", "home/session-ctl"} & set(to) and got["unknown"] == ["남의것"]


def test_cargo_with_the_db_adds_the_secrets_outside_the_state_folder(old, base):
    old.put(".ssh/id_watchdog_pc", "PRIVATE " + SECRET)
    with contextlib.closing(tracker.connect(base)) as c:
        to = {i["to"] for i in seat.cargo(c)["items"]}
    assert "out/.ssh/id_watchdog_pc" in to and "out/.ssh/known_hosts" not in to


def test_a_second_trip_links_the_unchanged(old):
    assert seat.call("yield", {"gen": 5})["ok"]
    got = seat.call("stage", {})
    assert got["link_dest"]["reports"] == [old.root + "/reports"] and got["link_dest"]["search"] == [old.root + "/was-console/5/search"]
    assert stat.S_IMODE(os.stat(got["in"]).st_mode) == 0o700


def test_facts_reads_and_changes_nothing(old):
    before = old.tree()
    got = seat.call("facts", {"paths": ["~/.ssh", "/없다"]})
    assert got["ok"] and got["owner"]["here"] and got["link_gen"] == 2 and got["key_line"] == "absent" and got["paths"] == {"~/.ssh": True, "/없다": False}
    assert got["units"]["batch.timer"] == {"enabled": True, "active": True} and old.tree() == before


def test_units_for_the_new_seat_are_only_the_ones_that_follow_the_hub():
    got = seat.unit_texts({"DEPLOY_DIR": "%h/딴자리"})
    assert set(homefiles.UNITS) <= set(got) and "%h/딴자리/console.py" in got["console.service"] and not any(n.startswith("stt-") for n in got)


def test_one_json_line_comes_out_and_secrets_do_not(old, tmp_path):
    env = {**os.environ, "HOME": old.top, "WATCHDOG_HOME": old.root, "WATCHDOG_PLUGIN_PATH": ""}

    def run(verb, text):
        p = subprocess.run([sys.executable, WD + "/seat.py", verb], input=text.encode(), env=env, capture_output=True, timeout=60)
        return p.returncode, p.stdout.decode()
    rc, out = run("sit", json.dumps({"gen": 9, "owner": SECRET}))
    assert rc == 1 and json.loads(out)["ok"] is False and out.count("\n") == 1 and SECRET not in out
    assert run("sit", "[" + SECRET)[0] == 1 and run("없는동사", "")[0] == 2


def test_the_real_home_is_refused_in_a_test(old, monkeypatch):
    monkeypatch.setenv(wdhome.LIVE_HOME_TEST_ENV, old.top)
    for verb, ask in (("yield", {"gen": 5}), ("quiet", {}), ("let-in", {}), ("stage", {})):
        with pytest.raises(wdhome.LiveStateInTest):
            seat.call(verb, ask)
    assert owner.state().here and not old.calls
