"""거울 — 받아 적기와 읽기(이슈 #20676 판 3)."""
import hashlib
import json
import os
import stat
import subprocess
import sys
import time

import pytest

import mirror

NS = 1_700_000_000_123_456_789
T = "projects/-home-x/s1.jsonl"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    d = tmp_path / "wd"
    d.mkdir()
    monkeypatch.setenv("WATCHDOG_HOME", str(d))
    return d


class Worker:
    """한 PC 의 `Sink` 와 거기서 돌아온 말."""

    def __init__(self, pc="w1"):
        self.pc, self.said = pc, []
        self.sink = mirror.Sink(pc, self.said.append)

    def take(self, feed, data=b"", **head):
        if data or feed in ("live", "add", "put", "facts", "wip"):
            head["len"] = len(data)
        self.sink.take({"feed": feed, **head}, data)

    def add(self, f, data, at=0, mtime=NS):
        self.take("add", data, f=f, at=at, mtime=mtime)

    def put(self, f, data, at=0, size=None, mtime=NS):
        self.take("put", data, f=f, at=at, size=len(data) if size is None else size, mtime=mtime)

    def live(self, *rows, boot="b1", **extra):
        self.take("live", json.dumps({"rows": list(rows), "boot": boot, **extra}).encode())

    def path(self, *parts):
        return os.path.join(mirror.root(), self.pc, *parts)

    def read(self, f):
        with open(self.path(f), "rb") as fh:
            return fh.read()


def row(sid, bg="", **more):
    return {"sid": sid, "bg": bg, **more}


def age_by(w, sec):
    t = time.time() - sec
    os.utime(w.path("live.json"), (t, t))


def assert_refused(w, feed, f, size):
    """거절한 `add`·`put` 은 지금 크기와 까닭을 답하고, `ask`·`drop` 은 답이 없다."""
    if feed in ("add", "put") and isinstance(f, str) and len(f) <= 1024:
        [said] = w.said
        assert said["why"] and (said["feed"], said["f"], said["size"]) == ("at", f, size), said
    else:
        assert w.said == []


def files_under(d):
    return [os.path.join(b, n) for b, dirs, names in os.walk(d) for n in dirs + names]


# ── 받아 적기 ──────────────────────────────────────────────────────────────

def test_덧붙이기는_제자리에_쓰고_수정_시각이_ns_까지_같다():
    w = Worker()
    w.add(T, b"one\n")
    ino = os.stat(w.path(T)).st_ino
    w.add(T, b"two\nhal", at=4, mtime=NS + 7)          # 반쯤 쓰인 줄도 그대로
    st = os.stat(w.path(T))
    assert (w.read(T), st.st_ino, st.st_mtime_ns) == (b"one\ntwo\nhal", ino, NS + 7)
    assert w.said == [] and w.sink.errors == 0


def test_자리와_폴더의_권한():
    w = Worker()
    w.add(T, b"x")
    w.put("jobs/b1/state.json", b"{}")
    w.live(row("s1"))
    for p in files_under(mirror.root()) + [mirror.root()]:
        st = os.stat(p)
        assert stat.S_IMODE(st.st_mode) == (0o700 if stat.S_ISDIR(st.st_mode) else 0o600), p


@pytest.mark.parametrize("at", [0, 3, 5, 100])
def test_위치가_틀리면_안_적고_at_으로_답한다(at):
    w = Worker()
    w.add(T, b"abcd")
    w.add(T, b"zz", at=at, mtime=NS + 1)
    assert w.read(T) == b"abcd" and os.stat(w.path(T)).st_mtime_ns == NS
    assert w.said == [{"feed": "at", "f": T, "size": 4, "tail": hashlib.sha256(b"abcd").hexdigest(), "mtime": NS}]


def test_없는_파일의_위치가_틀리면_아무것도_안_만든다():
    w = Worker()
    w.add(T, b"zz", at=9)
    assert w.said == [{"feed": "at", "f": T, "size": 0, "tail": ""}]
    assert not os.path.exists(mirror.root())


def test_ask_는_끝_4096바이트의_지문을_준다():
    w = Worker()
    w.take("ask", f=T)
    body = bytes(range(256)) * 40
    w.add(T, body)
    w.take("ask", f=T)
    assert w.said == [{"feed": "at", "f": T, "size": 0, "tail": ""},
                      {"feed": "at", "f": T, "size": len(body), "tail": hashlib.sha256(body[-4096:]).hexdigest(), "mtime": NS}]


def test_put_은_마지막_조각_전까지_옛_내용이_보인다():
    w = Worker()
    f = "jobs/b1/state.json"
    w.put(f, b"old")
    w.put(f, b"new-", size=8)
    w.put("statusline/s1.json", b"other")              # 사이에 딴 파일
    assert w.read(f) == b"old"
    w.put(f, b"body", at=4, size=8, mtime=NS + 3)
    assert w.read(f) == b"new-body" and os.stat(w.path(f)).st_mtime_ns == NS + 3
    assert sorted(os.listdir(w.path("jobs", "b1"))) == ["state.json"] and w.sink.errors == 0


def test_put_은_빈_파일도_세운다():
    w = Worker()
    w.put("code-inbox/where/s1.json", b"")
    assert w.read("code-inbox/where/s1.json") == b""


def test_put_이_0_에서_다시_시작하면_앞의_것을_버린다():
    w = Worker()
    f = "jobs/b1/state.json"
    w.put(f, b"aaaa", size=8)
    w.put(f, b"bb", size=4)
    w.put(f, b"cc", at=2, size=4)
    assert w.read(f) == b"bbcc" and os.listdir(w.path("jobs", "b1")) == ["state.json"]


@pytest.mark.parametrize("at,size", [(2, 8), (4, 6)])
def test_put_의_조각이_어긋나면_버린다(at, size):
    w = Worker()
    f = "jobs/b1/state.json"
    w.put(f, b"old")
    w.put(f, b"aaaa", size=size)
    w.put(f, b"bbbb", at=at, size=size)
    assert w.read(f) == b"old" and w.sink.errors == 1
    [said] = w.said
    assert (said["f"], said["size"], said["tail"]) == (f, 3, hashlib.sha256(b"old").hexdigest()) and said["why"]
    assert os.listdir(w.path("jobs", "b1")) == ["state.json"]


def test_drop_은_지우고_없어도_조용하다():
    w = Worker()
    w.put("session-ctl/s1/stop", b"")
    w.take("drop", f="session-ctl/s1/stop")
    w.take("drop", f="session-ctl/s1/stop")
    assert not os.path.exists(w.path("session-ctl/s1/stop")) and w.sink.errors == 0


def test_죽은_프로세스가_남긴_임시_파일은_새_Sink_가_치운다():
    w = Worker()
    w.put("jobs/b1/state.json", b"aaaa", size=8)
    assert len(os.listdir(w.path("jobs", "b1"))) == 1
    Worker()
    assert os.listdir(w.path("jobs", "b1")) == []


# ── 거울 밖 ────────────────────────────────────────────────────────────────

BAD = ["../x", "/x", "projects/../../x", "projects/a/..", "projects//x", "projects/x/", "", "projects/./x",
       "projects/a\0b", "projects/" + "a/" * 520 + "x", "live.json", "other/x", "projects", "projects/" + "n" * 300,
       "projects/.mirror-tmp.1", "projects/\ud800", 7, None]


@pytest.mark.parametrize("f", BAD)
@pytest.mark.parametrize("feed", ["add", "put", "ask", "drop"])
def test_거울_밖과_틀린_자리는_그_말만_버린다(home, feed, f):
    w = Worker()
    w.add(T, b"keep")
    before = sorted(files_under(home.parent))
    w.take(feed, b"x" if feed in ("add", "put") else b"", f=f, at=0, size=1, mtime=NS)
    assert w.sink.errors == 1
    assert_refused(w, feed, f, 4 if f == T else 0)
    assert sorted(p for p in files_under(home.parent) if os.path.isfile(p)) == \
        [p for p in before if os.path.isfile(p)]
    w.add(T, b"!", at=4)                                # 다음 말은 그대로 된다
    assert w.read(T) == b"keep!"


@pytest.mark.parametrize("where", ["dir", "file", "pc"])
@pytest.mark.parametrize("feed", ["add", "put", "ask", "drop"])
def test_가는_길의_심링크는_거절한다(tmp_path, feed, where):
    out = tmp_path / "out"
    (out / "projects" / "p").mkdir(parents=True)
    (out / "projects" / "p" / "s.jsonl").write_bytes(b"mine")
    os.makedirs(mirror.root())
    pcdir = os.path.join(mirror.root(), "w1")
    if where == "pc":
        os.symlink(out, pcdir)
    else:
        os.makedirs(os.path.join(pcdir, "projects"))
        if where == "dir":
            os.symlink(out / "projects" / "p", os.path.join(pcdir, "projects", "p"))
        else:
            os.mkdir(os.path.join(pcdir, "projects", "p"))
            os.symlink(out / "projects" / "p" / "s.jsonl", os.path.join(pcdir, "projects", "p", "s.jsonl"))
    w = Worker()
    w.take(feed, b"x" if feed in ("add", "put") else b"", f="projects/p/s.jsonl", at=0, size=1, mtime=NS)
    assert w.sink.errors == 1
    assert_refused(w, feed, "projects/p/s.jsonl", 0)
    assert (out / "projects" / "p" / "s.jsonl").read_bytes() == b"mine"
    assert os.listdir(out / "projects" / "p") == ["s.jsonl"]


@pytest.mark.parametrize("pc", ["", "..", "a/b", "W1", "-a", "a" * 25])
def test_틀린_PC_이름(pc):
    with pytest.raises(ValueError):
        mirror.Sink(pc, print)


@pytest.mark.parametrize("head", [{"at": -1}, {"at": "0"}, {"at": True}, {"mtime": "x"}, {"mtime": 10 ** 30}])
def test_틀린_칸은_던지지_않는다(head):
    w = Worker()
    w.take("add", b"x", **{"f": T, "at": 0, "mtime": NS, **head})
    assert w.sink.errors == 1 and not os.path.exists(mirror.root())


def test_사실과_wip():
    w = Worker()
    w.take("facts", b'{"v":1}', sid="s1")
    w.take("wip", b'{"a":2}')
    assert mirror.facts("w1", "s1") == {"v": 1} and json.loads(w.read("wip.json")) == {"a": 2}
    w.take("facts", b"{", sid="s1")
    w.take("facts", b"{}", sid="../s")
    w.take("wip", b"[1]")
    assert w.sink.errors == 3 and mirror.facts("w1", "s1") == {"v": 1}
    assert mirror.facts("w1", "none") is None and mirror.facts("..", "s1") is None


def test_ack_는_64KB_마다와_조용해질_때():
    w = Worker()
    chunk = b"a" * 40_000
    w.add(T, chunk)
    assert w.said == []
    w.add(T, chunk, at=40_000)
    assert w.said == [{"feed": "ack", "n": 80_000}]
    w.add("../x", b"abc")                              # 버린 바이트도 센다 — 안 세면 보내는 쪽 창이 안 풀린다
    w.sink.flush()
    w.sink.flush()
    assert [m["feed"] for m in w.said[1:]] == ["at", "ack"] and w.said[2]["n"] == 80_003
    w.live()
    n = w.said[-1]["n"]
    assert n == w.sink.bytes > 80_003 and len(w.said) == 4


def full_disk(*a, **k):
    raise OSError(28, os.strerror(28))


@pytest.mark.parametrize("later", ["add", "put", "facts", "wip", "live", "beat"])
def test_못_적은_까닭은_산_목록이_적힐_때_지운다(monkeypatch, later):
    """작은 쓰기는 꽉 찬 디스크에서도 남은 블록에 들어가 될 수 있다."""
    w = Worker()
    if later == "beat":
        w.live()
    with monkeypatch.context() as m:
        m.setattr(os, "pwrite", full_disk)
        w.add(T, b"x")
        assert "No space" in w.sink.why and w.sink.errors == 1
    {"add": lambda: w.add("projects/-home-x/s2.jsonl", b"x"), "put": lambda: w.put("jobs/b/state.json", b"x"),
     "facts": lambda: w.take("facts", b"{}", sid="s1"), "wip": lambda: w.take("wip", b"{}"),
     "live": w.live, "beat": w.live}[later]()
    assert (w.sink.why == "") is (later in ("live", "beat"))
    w.live()
    assert w.sink.why == ""


@pytest.mark.parametrize("small", [False, True])
def test_디스크가_찬_동안은_산_목록을_들은_것으로_안_친다(monkeypatch, small):
    """바뀌지 않은 산 목록은 새 바이트 없이도 도장이 찍힌다. 그러면 기록이 뒤처지는데 아는 PC 로 남고 까닭도 깜박인다."""
    w = Worker()
    w.live()
    old = time.time() - mirror.LOST_SEC - 1
    os.utime(w.path("live.json"), (old, old))
    real = os.pwrite
    with monkeypatch.context() as m:
        m.setattr(os, "pwrite", lambda fd, data, at: real(fd, data, at) if small and len(data) < 4096 else full_disk())
        w.add(T, b"x" * 5000)
        for rows in (1, 1, 2):
            w.live(*[{"sid": f"s{i}"} for i in range(rows - 1)])
            assert "No space" in w.sink.why
        assert list(mirror.lost()) == ["w1"]
        assert not [n for n in os.listdir(w.path()) if n.startswith(".mirror-tmp")]
    w.live()
    assert w.sink.why == "" and mirror.lost() == {}
    assert not [n for n in os.listdir(w.path()) if n.startswith(".mirror-tmp")]


def test_down_의_까닭은_다음_산_목록에_지운다():
    w = Worker()
    w.take("down", why="코드가 없다")
    assert w.sink.why == "코드가 없다"
    w.live()
    assert w.sink.why == ""


def test_모르는_말은_넘긴다():
    w = Worker()
    w.take("새것", b"abc")
    w.sink.take({"pulse": 1}, b"")
    assert w.sink.errors == 0 and not os.path.exists(mirror.root())


def test_못_적은_사실에도_까닭을_말한다(monkeypatch):
    w = Worker()
    w.take("facts", b"{}", sid="s1")
    with monkeypatch.context() as m:
        m.setattr(os, "pwrite", full_disk)
        w.take("facts", b'{"a":1}', sid="s1")
    assert (w.said[-1]["f"], w.said[-1]["size"], w.said[-1]["why"]) == ("facts/s1.json", 2, "No space left on device")
    n = len(w.said)
    w.take("facts", b"{}", sid="../s")
    assert len(w.said) == n


def test_남은_잡의_이름을_받아_나머지를_치운다():
    w = Worker()
    for bg in ("b1", "b2"):
        for n in ("state.json", "timeline.jsonl"):
            w.put(f"jobs/{bg}/{n}", b"{}")
    os.symlink("/etc", w.path("jobs", "b3"))
    w.take("drop", b"[1]", f="jobs/*")
    w.take("drop", b"{}", f="jobs/*")
    w.take("drop", f="jobs/*")
    assert os.path.exists(w.path("jobs", "b2", "state.json")) and w.sink.errors == 3        # 모르는 것을 「없다」로 읽지 않는다
    w.take("drop", b'{"keep": ["b1"]}', f="jobs/*")
    assert os.listdir(w.path("jobs", "b1")) and not os.path.exists(w.path("jobs", "b2")) and os.path.exists("/etc/passwd")
    w.take("drop", b'{"keep": []}', f="projects/*")
    w.take("drop", b'{"keep": []}', f="jobs/*")
    assert os.listdir(w.path("jobs")) == ["b3"] and os.path.islink(w.path("jobs", "b3"))


def test_사실은_받은_시각을_달고_선다():
    """feeder 가 다시 이은 뒤 이 사실이 지금 기록의 것인지 이 시각으로 안다."""
    w = Worker()
    w.take("facts", b"{}", sid="s1", mtime=NS)
    w.take("ask", f="facts/s1.json")
    assert w.said[-1]["mtime"] == NS
    w.take("facts", b"{}", sid="s1")
    w.take("ask", f="facts/s1.json")
    assert w.said[-1]["mtime"] != NS
    w.take("facts", b'{"a":1}', sid="s1", mtime="x")
    assert mirror.facts("w1", "s1") == {} and w.sink.errors == 1


# ── 산 목록 ────────────────────────────────────────────────────────────────

def test_산_목록():
    w = Worker()
    w.live(row("s1", "b1", tempo="t"), "junk", 3, at=12345)
    got = mirror.live("w1")
    assert (got.pc, got.rows, got.lost, got.boot) == ("w1", [row("s1", "b1", tempo="t")], False, "b1")
    assert 0 <= got.age < 5
    saved = json.loads(w.read("live.json"))
    assert saved["v"] == 1 and saved["pc"] == "w1" and abs(saved["at"] - time.time()) < 5
    got.rows[0]["pc"] = "w1"                           # 받은 쪽이 고쳐도 기억은 그대로
    assert "pc" not in mirror.live("w1").rows[0]


def test_틀린_행은_그_행만_틀린_칸은_그_칸만_버리고_까닭이_선다():
    w = Worker()
    w.live(row("s1", "b1", name="가\n나", cwd="/w/\ud800", pid="7", more=[1], tempo="t"), row("a/b"), {"pid": 3}, row("s2", big=10**40))
    assert mirror.live("w1").rows == [row("s1", "b1", name="가�나", cwd="", tempo="t"), row("s2", big=None)]
    assert w.sink.why == "산 행 s1 의 칸이 틀렸다: name, cwd, pid, more" and (w.sink.stopped, w.sink.errors) == ("", 0)
    w.live(row("s1", "b1"))
    assert w.sink.why == ""


def test_너무_긴_산_목록은_통째로_안_받아_모르는_PC_가_된다():
    w = Worker()
    w.live(row("s1"))
    age_by(w, 60)
    w.live(*[row(f"s{i}") for i in range(mirror.ROWS_MAX + 1)])
    got = mirror.live("w1")
    assert got.lost and got.rows == [row("s1")] and w.sink.errors == 1 and "산 목록을 못 받았다" in w.sink.why


def test_틀린_사실은_안_적고_까닭은_다음_사실이나_세션이_끝날_때까지_선다(monkeypatch):
    monkeypatch.setattr(mirror, "FACTS_MAX", 100)
    w = Worker()
    w.live(row("s1"), row("s2"))
    for bad in ({"scan": 5}, {"lines": True}, {"x": "가" * 100}):
        w.take("facts", json.dumps(bad).encode(), sid="s1")
        assert mirror.facts("w1", "s1") is None and w.said[-1]["why"] and w.sink.why.startswith("세션 s1 의 사실을 못 받았다")
    w.live(row("s1"), row("s2"))
    assert w.sink.why
    w.take("facts", b'{"scan": null}', sid="s1")
    assert w.sink.why == ""
    w.take("facts", b"[]", sid="s2")
    assert w.sink.why
    w.live(row("s1"))
    assert w.sink.why == ""


def test_안_바뀐_산_목록은_수정_시각만_옮긴다():
    w = Worker()
    w.live(row("s1"))
    age_by(w, 8)
    before = os.stat(w.path("live.json"))
    w.live(row("s1"))
    after = os.stat(w.path("live.json"))
    assert after.st_ino == before.st_ino and after.st_mtime - before.st_mtime > 7
    w.live(row("s1"), boot="b2")
    assert mirror.live("w1").boot == "b2"
    os.unlink(w.path("live.json"))
    w.live(row("s1"), boot="b2")
    assert mirror.live("w1").rows == [row("s1")]


@pytest.mark.parametrize("sec,lost", [(8, False), (11, True), (-60, True)])
def test_나이(sec, lost):
    w = Worker()
    w.live(row("s1"))
    age_by(w, sec)
    got = mirror.live("w1")
    assert got.lost is lost and got.rows == [row("s1")] and abs(got.age - sec) < 2
    assert list(mirror.lost()) == (["w1"] if lost else [])
    if lost:
        assert abs(mirror.lost()["w1"] - (time.time() - sec)) < 2


def test_작업자가_말한_시각은_판정에_안_든다():
    w = Worker()
    w.live(row("s1", at=0, mtime=0), at=time.time() - 9999, mtime=1)
    assert mirror.live("w1").lost is False


def test_깨진_산_목록():
    w = Worker()
    w.live(row("s1"))
    assert mirror.live("w1").lost is False
    with open(w.path("live.json"), "w") as f:
        f.write('{"rows": [')
    got = mirror.live("w1")
    assert got.lost is True and got.rows == [row("s1")] and got.boot == "b1"
    mirror._live.clear()
    got = mirror.live("w1")
    assert got.lost is True and got.rows is None and "w1" in mirror.lost()


@pytest.mark.parametrize("data", [b"{", b"[]", b'{"rows":3}', b'{"boot":"b"}'])
def test_틀린_산_목록은_안_적는다(data):
    w = Worker()
    w.take("live", data)
    assert w.sink.errors == 1 and mirror.pcs() == []


def test_없는_산_목록():
    assert mirror.live("w1") == ("w1", None, None, True, "")
    assert mirror.live("../x").rows is None


# ── 읽기 ───────────────────────────────────────────────────────────────────

def test_거울이_없으면_아무것도_안_생기고_stat_한_번이다(home, monkeypatch):
    calls = []
    real = os.stat
    with monkeypatch.context() as m:
        m.setattr(os, "stat", lambda p, *a, **k: calls.append(p) or real(p, *a, **k))
        m.setattr(os, "scandir", lambda *a: pytest.fail("폴더를 훑었다"))
        assert mirror.pcs() == [] and calls == [mirror.root()]
    Worker()
    assert mirror.lost() == {} and mirror.walk_roots() == [] and mirror.sids() == frozenset()
    assert mirror.transcript("s1") is None and mirror.find("statusline", "s1.json") is None
    assert mirror.facts("w1", "s1") is None and mirror.pc_of("s1", "b1") == ""
    mirror.forget("w1")
    assert files_under(home) == []


def test_pcs_는_꼴이_맞는_폴더_전부를_이름_순(tmp_path):
    Worker("w2").live()
    Worker("loopback").live()
    Worker("w1").add(T, b"x")                          # 산 목록이 아직 없다 — 모르는 PC
    os.symlink(os.path.join(mirror.root(), "w2"), os.path.join(mirror.root(), "w3"))
    os.makedirs(os.path.join(mirror.root(), "Bad"))
    open(os.path.join(mirror.root(), "w4"), "w").close()
    assert mirror.pcs() == ["loopback", "w1", "w2"]
    assert mirror.lost() == {"w1": 0.0}
    assert mirror.live("w1") == ("w1", None, None, True, "")


def test_기록_찾기():
    w = Worker()
    w.live(row("s1"))
    assert mirror.transcript("s1") is None and mirror.sids() == frozenset()
    w.add(T, b"x")
    w.add("projects/-home-x/s1/subagents/a.jsonl", b"y")
    assert mirror.transcript("s1") == ("w1", w.path(T)) and mirror.sids() == {"s1"}
    w.add("projects/-home-x/s2.jsonl", b"z")           # 이미 있는 프로젝트의 새 세션
    w.put("projects/-home-x/s3.jsonl", b"z")
    assert mirror.transcript("s2") == ("w1", w.path("projects/-home-x/s2.jsonl"))
    assert mirror.sids() == {"s1", "s2", "s3"}
    assert mirror.transcript("../s1") is None and mirror.transcript("") is None


def test_찾은_기록은_폴더를_다시_안_훑는다(monkeypatch):
    w = Worker()
    w.live(row("s1"))
    w.add(T, b"x")
    assert mirror.transcript("s1")
    real = os.scandir

    def watch(p="."):
        assert "projects" not in str(p), "기록 폴더를 다시 훑었다"
        return real(p)
    monkeypatch.setattr(os, "scandir", watch)
    assert mirror.transcript("s1") == ("w1", w.path(T)) and mirror.transcript("nope") is None


def test_같은_세션_번호는_산_행_다음에_큰_파일_그다음_이름():
    a, b = Worker("w1"), Worker("w2")
    a.live()
    b.live()
    a.add(T, b"a", mtime=NS + 10)                      # mtime 은 안 본다
    b.add(T, b"bb", mtime=NS)
    assert mirror.transcript("s1")[0] == "w2" and mirror.pc_of("s1") == "w2"       # 큰 파일
    a.add(T, b"a", at=1)
    assert mirror.transcript("s1")[0] == "w1"          # 같으면 이름
    a.add(T, b"a", at=2)
    b.live(row("s1"))
    assert mirror.transcript("s1")[0] == "w2" and mirror.pc_of("s1") == "w2"       # 산 행
    a.live(row("s1"))
    assert mirror.transcript("s1")[0] == "w1" and mirror.pc_of("s1") == "w1"       # 둘 다면 큰 파일
    b.add(T, b"bbbb", at=2)
    assert mirror.transcript("s1")[0] == "w2" and mirror.pc_of("s1") == "w2"
    age_by(b, 60)
    assert mirror.transcript("s1")[0] == "w1" and mirror.pc_of("s1") == "w1"       # 모르는 PC 의 행은 뒤
    a.live()
    assert mirror.transcript("s1")[0] == "w2"          # 마지막 값에 있는 쪽


def test_find_는_산_PC_다음에_큰_파일_그다음_이름():
    a, b = Worker("w1"), Worker("w2")
    a.live()
    b.live()
    a.put("statusline/s1.json", b"a", mtime=NS + 9)
    b.put("statusline/s1.json", b"bb", mtime=NS - 5)
    assert mirror.find("statusline", "s1.json") == ("w2", b.path("statusline/s1.json"))
    a.put("statusline/s1.json", b"aa", mtime=NS - 9)
    assert mirror.find("statusline", "s1.json") == ("w1", a.path("statusline/s1.json"))
    age_by(a, 60)
    assert mirror.find("statusline", "s1.json") == ("w2", b.path("statusline/s1.json"))
    b.put("jobs/b9/state.json", b"{}")
    assert mirror.find("jobs", "b9") == ("w2", b.path("jobs/b9"))
    for bad in (("statusline", "../live.json"), ("statusline", "none"), ("nokind", "x"), ("jobs",), ("jobs", "")):
        assert mirror.find(*bad) is None, bad


def test_walk_roots_와_pc_of():
    lb, w = Worker("loopback"), Worker("w1")
    lb.live(row("s0", "b0"))
    w.live(row("s1", "b1"))
    lb.add("projects/p/s0.jsonl", b"x")
    w.add("projects/p/old.jsonl", b"x")
    assert mirror.walk_roots() == [w.path("projects")]
    assert mirror.transcript("s0") == ("loopback", lb.path("projects/p/s0.jsonl")) and "s0" in mirror.sids()
    assert [mirror.pc_of("s1"), mirror.pc_of(bg="b1"), mirror.pc_of("old")] == ["w1", "w1", "w1"]
    assert [mirror.pc_of("s0"), mirror.pc_of(bg="b0"), mirror.pc_of("zz"), mirror.pc_of()] == ["", "", "", ""]
    w.put("jobs/b7/state.json", b"{}")
    assert mirror.pc_of(bg="b7") == "w1"


def test_forget():
    w = Worker()
    w.live(row("s1"))
    w.add(T, b"x")
    assert mirror.transcript("s1")
    mirror.forget("w1")
    assert mirror.pcs() == [] and mirror.transcript("s1") is None and mirror.sids() == frozenset()
    for bad in ("..", "a/b", "", "W1"):
        with pytest.raises(ValueError):
            mirror.forget(bad)


def test_forget_은_심링크를_안_지운다(tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "f").write_text("x")
    os.makedirs(mirror.root())
    os.symlink(tmp_path / "out", os.path.join(mirror.root(), "w1"))
    with pytest.raises(ValueError):
        mirror.forget("w1")
    assert (tmp_path / "out" / "f").exists()


def test_miss(home, monkeypatch):
    mirror.miss("등록부")
    mirror.miss("기록")
    p = home / "run" / "mirror-miss.jsonl"
    assert [json.loads(x)["what"] for x in p.read_text().splitlines()] == ["등록부", "기록"]
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    monkeypatch.setattr(mirror, "MISS_MAX", 10)
    mirror.miss("셋")
    assert len(p.read_text().splitlines()) == 1 and (home / "run" / "mirror-miss.jsonl.1").exists()


def test_무거운_모듈을_싣지_않는다():
    top = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = ("import sys, mirror; print([m for m in ('pcs', 'tracker', 'sqlite3', 'config') if m in sys.modules])")
    assert subprocess.run([sys.executable, "-c", code], cwd=top, capture_output=True, text=True,
                          check=True).stdout.strip() == "[]"


# ── 리뷰가 짚은 것 ──────────────────────────────────────────────────────────

NEW = "projects/-home-x/s2.jsonl"


def seeded():
    """`projects` 를 한 번 훑어 둔 거울."""
    w = Worker()
    w.live()
    w.add(T, b"x")
    assert mirror.sids() == {"s1"}
    return w


@pytest.mark.parametrize("op", ["pwrite", "utime"])
def test_새_기록을_적다가_지면_적힌_것만_보인다(monkeypatch, op):
    """한 바이트도 못 적은 파일은 없는 것이다 — 남기면 「모른다」가 「빈 대화」로 읽힌다."""
    w = seeded()
    real = getattr(os, op)

    def fail(target, *a, **k):
        if isinstance(target, int):
            raise OSError(28, "No space")
        return real(target, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(os, op, fail)
        w.add(NEW, b"abc")
    assert w.said[-1]["size"] == (3 if op == "utime" else 0)
    assert mirror.transcript("s2") == (("w1", w.path(NEW)) if op == "utime" else None)
    assert os.path.exists(w.path(NEW)) == (op == "utime")
    w.add(NEW, b"abc", at=w.said[-1]["size"]) if op == "pwrite" else None
    assert mirror.transcript("s2") and w.read(NEW) == b"abc"


def test_빈_채로_있던_기록은_덧붙이다_져도_둔다(monkeypatch):
    w = seeded()
    w.add(NEW, b"")
    with monkeypatch.context() as m:
        m.setattr(os, "pwrite", lambda *a: full_disk())
        w.add(NEW, b"abc")
    assert w.read(NEW) == b""


def test_큰_파일이_안_들면_작은_것이_들어도_모르는_PC_다(monkeypatch):
    """거의 찬 디스크에는 64KB 가 든다. 큰 다시 보내기만 지는데 까닭을 지우면 묵은 기록이 지금 것으로 읽힌다."""
    w = seeded()
    real, room = os.pwrite, [300_000]
    monkeypatch.setattr(os, "pwrite", lambda fd, data, at: full_disk() if at + len(data) > room[0] else real(fd, data, at))
    monkeypatch.setattr(os, "fstatvfs", lambda fd: type("V", (), {"f_bavail": room[0] // 4096, "f_frsize": 4096}))
    w.put(T, b"x" * 200_000, size=400_000)
    w.put(T, b"x" * 200_000, at=200_000, size=400_000)
    old = time.time() - mirror.LOST_SEC - 1
    os.utime(w.path("live.json"), (old, old))
    for rows in ((), (), (row("a"),)):
        w.live(*rows)
        assert "No space" in w.sink.why and list(mirror.lost()) == ["w1"]
    room[0] = 500_000
    w.live()
    assert w.sink.why == "" and mirror.lost() == {}


@pytest.mark.parametrize("how", ["jobs/*", "하나"])
def test_치우다_지면_다음_산_목록에_다시_치운다(monkeypatch, how):
    w = seeded()
    f = "jobs/aaaaaaaa/state.json"
    w.put(f, b"{}")
    real = os.unlink
    with monkeypatch.context() as m:
        m.setattr(os, "unlink", lambda p, **k: (_ for _ in ()).throw(OSError(5, "I/O")) if p == "state.json" else real(p, **k))
        w.take("drop", json.dumps({"keep": []}).encode(), f="jobs/*") if how == "jobs/*" else w.take("drop", f=f)
        w.live()
        assert os.path.exists(w.path(f))
    w.live()
    assert not os.path.exists(w.path(f))


def test_치우다_진_자리에_새것이_오면_안_치운다(monkeypatch):
    w = seeded()
    f = "jobs/aaaaaaaa/state.json"
    w.put(f, b"{}")
    with monkeypatch.context() as m:
        m.setattr(os, "unlink", lambda p, **k: (_ for _ in ()).throw(OSError(5, "I/O")))
        w.take("drop", f=f)
    w.put(f, b"[]")
    w.live()
    assert w.read(f) == b"[]"


def test_없어진_잡의_빈_폴더를_안_남긴다():
    w = seeded()
    for bg in ("aaaaaaaa", "bbbbbbbb"):
        w.put(f"jobs/{bg}/state.json", b"{}")
    w.take("drop", json.dumps({"keep": ["bbbbbbbb"]}).encode(), f="jobs/*")
    assert os.listdir(w.path("jobs")) == ["bbbbbbbb"] and w.sink.errors == 0


def test_새_Sink_는_죽은_다리가_남긴_기록을_보이게_한다():
    w = seeded()
    st = os.stat(w.path("projects"))
    with open(w.path(NEW), "wb"):                      # 만들자마자 죽었다 — 수정 시각을 못 옮겼다
        pass
    os.utime(w.path("projects"), ns=(st.st_atime_ns, st.st_mtime_ns))
    assert mirror.transcript("s2") is None
    Worker()
    assert mirror.transcript("s2") == ("w1", w.path(NEW))


def fail_scandir(*a):
    raise OSError(24, "Too many open files")


def test_거울을_못_훑으면_없다가_아니라_모른다(monkeypatch):
    w = seeded()
    w.live(row("s1", "b1"))
    with monkeypatch.context() as m:
        m.setattr(os, "scandir", fail_scandir)
        for call in (mirror.pcs, mirror.lost, lambda: mirror.pc_of("s1", "b1")):
            with pytest.raises(mirror.Unreadable) as e:
                call()
            assert isinstance(e.value, OSError) and e.value.errno == 24
        assert (mirror.transcript("s1"), mirror.sids(), mirror.walk_roots(), mirror.find("jobs", "b1")) \
            == (None, frozenset(), [], None)


def test_거울_자리가_폴더가_아니어도_모른다(home):
    (home / "mirror").write_text("x")
    with pytest.raises(mirror.Unreadable):
        mirror.pcs()


@pytest.mark.skipif(os.geteuid() == 0, reason="root 는 권한에 안 걸린다")
def test_못_읽는_PC_폴더는_모르는_PC_다():
    w, other = Worker("w1"), Worker("w2")
    w.live(row("s1"))
    other.live()
    heard = os.stat(w.path("live.json")).st_mtime
    assert mirror.live("w1").lost is False
    os.chmod(w.path(), 0)
    try:
        got = mirror.live("w1")
        assert got.lost is True and got.rows == [row("s1")]
        assert mirror.pcs() == ["w1", "w2"] and list(mirror.lost()) == ["w1"]
        assert abs(mirror.lost()["w1"] - heard) < 1 and mirror.pc_of("s1") == "w1"
        mirror._live.clear()
        assert mirror.live("w1") == ("w1", None, None, True, "") and mirror.lost() == {"w1": 0.0}
    finally:
        os.chmod(w.path(), 0o700)


def deep(n=100_000):
    return b'{"rows":[{"sid":"s","x":' + b"[" * n + b"]" * n + b'}],"boot":"b"}'


@pytest.mark.parametrize("data", [deep(), deep(900), deep(5000), None, "글", b"\xff"])
def test_take_는_어떤_말에도_던지지_않는다(monkeypatch, data):
    w = Worker()
    for feed in ("live", "facts", "wip", "add", "put"):
        w.sink.take({"feed": feed, "sid": "s", "f": T, "at": 0, "size": 9, "mtime": NS}, data)
    for head in (None, 3, [], {"feed": []}, {"feed": "add", "f": []}):
        w.sink.take(head, b"")


def test_너무_깊은_행은_오류로_센다(monkeypatch):
    w = Worker()

    def boom(*a, **k):
        raise RecursionError("too deep")
    monkeypatch.setattr(mirror.json, "dumps", boom)
    w.take("live", b'{"rows":[],"boot":"b"}')
    assert w.sink.errors == 1


@pytest.mark.parametrize("feed", ["add", "put"])
def test_못_적으면_작업자에게_까닭과_지금_크기를_말한다(monkeypatch, feed):
    w = Worker()
    w.add(T, b"abcd")
    with monkeypatch.context() as m:
        m.setattr(os, "pwrite", full_disk)
        w.take(feed, b"zz", f=T, at=4 if feed == "add" else 0, size=2, mtime=NS)
    assert w.said == [{"feed": "at", "f": T, "size": 4, "tail": hashlib.sha256(b"abcd").hexdigest(),
                       "why": "No space left on device"}]
    assert w.read(T) == b"abcd" and os.listdir(w.path("projects", "-home-x")) == ["s1.jsonl"]


def test_trees_는_폴더_없이_바로_선다():
    w = Worker()
    w.put("trees.json", b'{"repos":')
    w.put("trees.json", b'{"repos": {}}')
    assert w.read("trees.json") == b'{"repos": {}}' and w.said == []
    w.put("live.json", b"{}")                       # 그 이름 하나뿐이다
    assert w.said[0]["why"] and not os.path.exists(w.path("live.json"))


@pytest.mark.parametrize("f", ["jobs/b/state.json", "statusline/s.json", "facts/s.json", "code-inbox/where/s.json"])
def test_add_는_projects_와_tasks_만_받는다(f):
    w = Worker()
    w.add(f, b"x")
    assert w.sink.errors == 1 and not os.path.exists(w.path(f))
    assert_refused(w, "add", f, 0)


def test_tasks_에는_덧붙인다():
    w = Worker()
    w.add("tasks/p/s/tasks/1.output", b"x")
    assert w.read("tasks/p/s/tasks/1.output") == b"x" and w.sink.errors == 0


@pytest.mark.parametrize("call", [
    lambda: mirror.pcs(), lambda: mirror.live("w1"), lambda: mirror.lost(), lambda: mirror.find("jobs", "b1"),
    lambda: mirror.transcript("s1"), lambda: mirror.sids(), lambda: mirror.facts("w1", "s1"),
    lambda: mirror.walk_roots(), lambda: mirror.pc_of("s1", "b1"), lambda: mirror.pc_of("s1"),
    lambda: mirror.pc_of(bg="b1")],
    ids=["pcs", "live", "lost", "find", "transcript", "sids", "facts", "walk_roots", "pc_of", "pc_of_sid", "pc_of_bg"])
def test_거울이_없으면_읽는_함수마다_파일_시스템을_한_번만_묻는다(monkeypatch, call):
    import builtins
    calls = []

    def counted(real):
        return lambda *a, **k: calls.append(a[0]) or real(*a, **k)
    with monkeypatch.context() as m:
        for mod, name in ((os, "stat"), (os, "lstat"), (os, "scandir"), (os, "open"), (builtins, "open")):
            m.setattr(mod, name, counted(getattr(mod, name)))
        call()
    assert len(calls) == 1, calls


@pytest.mark.parametrize("times", [2, 99])
def test_forget_은_ENOTEMPTY_를_몇_번_다시_해_보고_올린다(monkeypatch, times):
    seeded()
    tries, real = [], mirror.shutil.rmtree

    def busy(d):
        tries.append(d)
        if len(tries) <= times:
            raise OSError(39, "Directory not empty")
        real(d)
    monkeypatch.setattr(mirror.shutil, "rmtree", busy)
    if times < mirror.FORGET_TRIES:
        mirror.forget("w1")
        assert mirror.pcs() == [] and len(tries) == times + 1
    else:
        with pytest.raises(OSError):
            mirror.forget("w1")
        assert len(tries) == mirror.FORGET_TRIES and mirror.lost() == {"w1": 0.0}
