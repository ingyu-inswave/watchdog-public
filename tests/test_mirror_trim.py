"""거울의 크기(이슈 #20676 판 4) — 정리(`mirror.trim`)와 받기 멈춤."""
import json
import os
import shutil
import time

import pytest

import consolecopy
import feeder
import mirror
import showreg
from test_all_plugins_off import _off_env, _run
from test_feeder import rel, w      # noqa: F401 — `w` 는 feeder 와 `Sink` 를 잇는 픽스처
from test_mirror import Worker, age_by, row

DAY = 86400
REAL_DISK_FREE = mirror._disk_free          # 루트 conftest 가 덮기 앞의 것


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    d = tmp_path / "wd"
    monkeypatch.setenv("WATCHDOG_HOME", str(d))
    monkeypatch.setattr(mirror, "SPARE_BYTES", 0)
    return d


def place(pc, f, size=1000, days=30):
    """거울에 그 나이의 파일 하나."""
    p = os.path.join(mirror.root(), pc, f)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as fh:
        fh.write(b"x" * size)
    t = time.time() - days * DAY
    os.utime(p, (t, t))
    return p


def rec(pc, sid, **kw):
    return place(pc, f"projects/-p/{sid}.jsonl", **kw)


def used(pc):
    return mirror._size(os.path.join(mirror.root(), pc))


def left(pc):
    d = os.path.join(mirror.root(), pc, "projects", "-p")
    return sorted(n[:-6] for n in os.listdir(d) if n.endswith(".jsonl")) if os.path.isdir(d) else []


def limit(monkeypatch, n):
    monkeypatch.setattr(mirror, "LIMIT_BYTES", n)


# ── 정리 ──

def test_넘치면_끝난_지_14일이_지난_것을_오래된_것부터_지운다(monkeypatch):
    w1 = Worker()
    w1.live(row("live", bg="livebg"))
    for sid, days in (("old", 30), ("mid", 20), ("live", 40), ("new", 13)):
        rec("w1", sid, days=days)
    limit(monkeypatch, used("w1") - 1)
    got = mirror.trim()
    assert [x[:2] for x in got.removed] == [("w1", "old")] and left("w1") == ["live", "mid", "new"]
    limit(monkeypatch, 1)
    mirror.trim()
    assert left("w1") == ["live", "new"]           # 산 것과 14일 안의 것은 넘쳐도 남는다


def test_안_넘치면_안_지운다(monkeypatch):
    Worker().live()
    rec("w1", "old", days=300)
    limit(monkeypatch, used("w1"))
    assert mirror.trim().removed == [] and left("w1") == ["old"]


def test_산_잡의_번호로_적힌_세션도_남는다(monkeypatch):
    Worker().live(row("other", bg="abcdefgh"))
    rec("w1", "abcdefgh-1111")
    limit(monkeypatch, 1)
    mirror.trim()
    assert left("w1") == ["abcdefgh-1111"]


def test_세션의_파일은_함께_지우고_하나라도_새것이면_통째로_남는다(monkeypatch):
    Worker().live()
    gone = [rec("w1", "old"), place("w1", "projects/-p/old/subagents/a.jsonl"), place("w1", "facts/old.json"),
            place("w1", "tasks/-p/old/tasks/1.output"), place("w1", "statusline/old.json")]
    kept = [rec("w1", "part"), place("w1", "projects/-p/part/subagents/a.jsonl", days=1)]
    limit(monkeypatch, 1)
    mirror.trim()
    assert not any(map(os.path.exists, gone)) and all(map(os.path.exists, kept))
    assert not os.path.exists(os.path.join(mirror.root(), "w1", "projects", "-p", "old"))
    assert os.path.exists(os.path.join(mirror.root(), "w1", "live.json"))


def test_지운_기록은_거울의_색인에서도_빠진다(monkeypatch):
    Worker().live()
    rec("w1", "old")
    assert mirror.sids() == {"old"}
    limit(monkeypatch, 1)
    mirror.trim()
    assert mirror.sids() == set() and mirror.transcript("old") is None


def job(pc, bg, days=30, raw=None, **state):
    p = place(pc, f"jobs/{bg}/state.json", days=days)
    t = os.stat(p).st_mtime
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(raw if raw is not None else json.dumps(state))
    os.utime(p, (t, t))


def test_답을_기다리는_잡과_상태를_못_읽은_잡의_세션은_남는다(monkeypatch):
    Worker().live()
    for sid in ("aaaaaaaa-1", "bbbbbbbb-1", "moved-on", "cccccccc-1", "dddddddd-1"):
        rec("w1", sid)
    job("w1", "aaaaaaaa", state="blocked", sessionId="aaaaaaaa-1")
    job("w1", "bbbbbbbb", raw="{반쯤")
    job("w1", "eeeeeeee", state="blocked", sessionId="moved-on")        # 잡이 딴 번호의 세션을 잇는다
    job("w1", "cccccccc", state="done", sessionId="cccccccc-1")
    job("w1", "dddddddd", state="done", sessionId="dddddddd-1", days=2)  # 잡은 그새 바뀌었다
    limit(monkeypatch, 1)
    mirror.trim()
    assert left("w1") == ["aaaaaaaa-1", "bbbbbbbb-1", "dddddddd-1", "moved-on"]


@pytest.mark.parametrize("how", ["묵음", "없음"])
def test_끊긴_PC_는_안_지우고_까닭을_낸다(monkeypatch, how):
    w1, w2 = Worker(), Worker("w2")
    w2.live()
    if how == "묵음":
        w1.live()
        age_by(w1, 60)
    rec("w1", "old")
    proof = place("w1", "proof/5/a.png")
    rec("w2", "old")
    limit(monkeypatch, 1)
    got = mirror.trim()
    assert left("w1") == ["old"] and os.path.exists(proof) and left("w2") == []
    assert list(got.skipped) == ["w1"] and got.skipped["w1"]


def test_디스크가_모자라면_PC_를_가리지_않고_오래된_것부터(monkeypatch):
    for pc in ("w1", "loopback"):
        Worker(pc).live()
    rec("w1", "a", days=40)
    rec("loopback", "b", days=30)
    rec("w1", "c", days=20)
    monkeypatch.setattr(mirror, "_disk_free", lambda: (100_000 - 1500, 1_000_000))      # 1500 바이트를 비워야 한다
    got = mirror.trim()
    assert [x[:2] for x in got.removed] == [("w1", "a"), ("loopback", "b")] and left("w1") == ["c"]


# ── 끝난 이슈의 증거와 임시 자리 ──

def test_끝난_이슈의_폴더를_세션_기록보다_먼저_지운다(monkeypatch):
    Worker().live()
    rec("w1", "old", days=60)
    proof, scratch = place("w1", "proof/5-main/a.png", size=20_000), place("w1", "scratch/i5/deep/b.py")
    limit(monkeypatch, 10_000)
    got = mirror.trim()
    assert [x[:2] for x in got.removed] == [("w1", "#5")] and left("w1") == ["old"]
    assert not os.path.exists(proof) and not os.path.exists(scratch)
    assert os.listdir(os.path.join(mirror.root(), "w1", "proof")) == os.listdir(os.path.join(mirror.root(), "w1", "scratch")) == []


def test_도는_이슈와_새_파일이_있는_이슈는_통째로_남고_오래된_이슈부터_지운다(monkeypatch):
    Worker().live(row("s5", name="#5 2회 일"))
    live = place("w1", "proof/5/a", days=90)
    part = [place("w1", "proof/6-main/a", days=90), place("w1", "scratch/i6/b", days=1)]
    mid, old = place("w1", "scratch/i7/a", days=30), place("w1", "proof/8/a", days=40)
    limit(monkeypatch, used("w1") - 1)
    assert [x[1] for x in mirror.trim().removed] == ["#8"] and os.path.exists(mid)
    limit(monkeypatch, 1)
    assert [x[1] for x in mirror.trim().removed] == ["#7"]
    assert all(map(os.path.exists, [live, *part])) and not os.path.exists(old)


@pytest.mark.parametrize("extra, kept", [
    ({"name": ""}, True), ({}, True),                           # 어느 이슈인지 모른다
    ({"name": "", "spare": True}, False), ({"name": "조수"}, False),
])
def test_어느_이슈인지_모르는_산_행이_있으면_이슈_폴더를_안_지운다(monkeypatch, extra, kept):
    Worker().live(row("s1", **extra))
    proof = place("w1", "proof/5/a")
    rec("w1", "old")
    limit(monkeypatch, 1)
    mirror.trim()
    assert os.path.exists(proof) is kept and left("w1") == []


def test_이슈를_읽는_규칙이_feeder_와_같다(tmp_path, monkeypatch):
    assert mirror._ISSUE.pattern == feeder._ISSUE.pattern
    for d in ("p/5", "p/6-main", "p/x", "p/7x", "c/i8", "c/i9-a", "c/10"):
        (tmp_path / d).mkdir(parents=True)
    monkeypatch.setattr(showreg, "PROOF_ROOT", str(tmp_path / "p"))
    monkeypatch.setattr(consolecopy, "scratch_root", lambda: str(tmp_path / "c"))
    ours = {(kind, d) for kind, top in (("proof", "p"), ("scratch", "c")) for d in os.listdir(tmp_path / top)
            if mirror._ISSUE_DIRS[kind].fullmatch(d)}
    assert ours == {(kind, d) for _n, kind, d in consolecopy._issue_dirs()}


def test_지운_이슈가_다시_돌면_feeder_가_다_다시_보낸다(w, monkeypatch):      # noqa: F811
    files = {"proof/5-main/a.png": w.tmp / "proof" / "5-main" / "a.png", "scratch/i5/b.py": w.tmp / "cache" / "i5" / "b.py"}
    t = time.time() - 20 * DAY
    for p in files.values():
        p.parent.mkdir(parents=True)
        p.write_bytes(b"evidence")
        os.utime(p, (t, t))
    w.session("aaaaaaaa-1", 11, name="#5 일")
    w.feeder(loopback=False)
    w.run(5)
    assert [w.got(f) for f in files] == [b"evidence"] * 2
    w.end(11)
    for _ in range(3):              # 끝난 세션을 더 보는 시간과 이슈를 다시 훑는 때를 넘긴다
        w.t += feeder.KEEP_MAX_SEC
        w.run(5)
    limit(monkeypatch, 1)
    assert "#5" in [x[1] for x in mirror.trim().removed]
    assert [w.got(f) for f in files] == [None] * 2
    limit(monkeypatch, 1 << 30)
    w.session("bbbbbbbb-1", 12, name="#5 다시")
    w.t += feeder.ISSUE_SEC + 1
    w.run(10)
    assert [w.got(f) for f in files] == [b"evidence"] * 2


# ── 하루 한 번 ──

def test_거울이_없으면_아무것도_안_만든다(home):
    home.mkdir()
    assert mirror.daily_trim() is None and os.listdir(home) == []


def test_하루에_한_번만_돈다(monkeypatch):
    Worker().live()
    limit(monkeypatch, 1)
    now = time.time()
    assert mirror.daily_trim(now) is not None
    rec("w1", "old")
    assert mirror.daily_trim(now + 3600) is None and left("w1") == ["old"]
    Worker().live()
    assert [x[1] for x in mirror.daily_trim(now + DAY + 1).removed] == ["old"]


def test_정리가_던지면_한_시간_뒤에_다시_하고_tick_마다_하지는_않는다(monkeypatch):
    Worker().live()
    calls = []

    def boom(now):
        calls.append(now)
        raise OSError("못 읽음")

    monkeypatch.setattr(mirror, "trim", boom)
    now = time.time()
    with pytest.raises(OSError):
        mirror.daily_trim(now)
    assert mirror.daily_trim(now + 600) is None
    with pytest.raises(OSError):
        mirror.daily_trim(now + mirror.RETRY_SEC + 1)
    assert len(calls) == 2


def test_정리하는_새에_받기를_멈추면_다음_차례에_또_한다(monkeypatch):
    Worker().live()
    monkeypatch.setattr(mirror, "trim", lambda now: os.unlink(os.path.join(mirror.root(), ".trimmed")) or "돌았다")
    now = time.time()
    assert mirror.daily_trim(now) == mirror.daily_trim(now + 600) == "돌았다"


def test_훑는_새에_없어진_폴더는_넘긴다(monkeypatch):
    place("w1", "jobs/aaaaaaaa/state.json")
    place("w1", "jobs/bbbbbbbb/state.json")
    real = os.scandir

    def vanishing(path="."):
        if str(path).endswith(os.path.join("jobs", "aaaaaaaa")):
            shutil.rmtree(path)                 # `_keep_jobs` 가 걷었다
        return real(path)

    monkeypatch.setattr(os, "scandir", vanishing)
    got = [parts[0] for parts, _p, _st in mirror._files(os.path.join(mirror.root(), "w1", "jobs"))]
    assert got == ["bbbbbbbb"]


def test_배치_tick_이_거울_정리까지_간다(tmp_path):
    env = _off_env(tmp_path)
    d = os.path.join(env["WATCHDOG_HOME"], "mirror")
    os.makedirs(d)
    p = _run(["batch.py", "2026-10-15T08:00:00"], env)
    assert p.returncode == 0, p.stderr[-2000:]
    assert os.path.exists(os.path.join(d, ".trimmed")), p.stderr[-2000:]


def test_디스크의_남은_몫은_거울이_없어도_읽는다(home):
    home.mkdir()
    free, total = REAL_DISK_FREE()
    assert 0 < free <= total


# ── 받기 멈춤 ──

T = "projects/-p/s1.jsonl"


def told(w1):
    """`ack` 를 뺀 답."""
    return [m for m in w1.said if m["feed"] != "ack"]


@pytest.mark.parametrize("pc", ["w1", "loopback"])
def test_한도에_차면_기록을_안_받고_까닭을_말하며_자리가_나면_다시_받는다(monkeypatch, pc):
    monkeypatch.setattr(mirror, "ROOM_FULL_SEC", 0)
    monkeypatch.setattr(mirror, "RESUME_BYTES", 8)
    w1 = Worker(pc)
    w1.live()
    limit(monkeypatch, used(pc) + 10)
    w1.add(T, b"12345")
    assert told(w1) == [] and w1.sink.why == ""
    w1.add(T, b"6789012345", at=5)
    [said] = told(w1)
    assert (said["feed"], said["size"]) == ("at", 5) and "거울" in said["why"] and w1.read(T) == b"12345"
    assert w1.sink.why == said["why"] and w1.sink.stopped == "" and w1.sink.errors == 0
    w1.said.clear()
    w1.live()                                           # 산 목록은 계속 선다 — 모르는 PC 가 아니다
    assert not mirror.live(pc).lost and w1.sink.why
    w1.put("jobs/aaaaaaaa/state.json", b"{}")           # 작은 상태 파일은 받는다
    assert w1.read("jobs/aaaaaaaa/state.json") == b"{}" and told(w1) == []
    limit(monkeypatch, 1 << 30)
    w1.live()
    assert w1.sink.why == ""                            # 저절로 풀린다
    w1.add(T, b"6789012345", at=5)
    assert told(w1) == [] and w1.read(T) == b"123456789012345"


def test_멈춘_동안은_다시_잴_때까지_그대로다(monkeypatch):
    w1 = Worker()
    w1.live()
    limit(monkeypatch, 1)
    w1.add(T, b"12345")
    limit(monkeypatch, 1 << 30)
    w1.live()
    w1.add(T, b"12345")
    assert len(told(w1)) == 2 and w1.sink.why


def test_통째로_보낸_큰_파일은_조각마다_같은_까닭이다(monkeypatch):
    w1 = Worker()
    w1.live()
    limit(monkeypatch, used("w1") + 4)
    w1.put(T, b"abcd", size=8)
    w1.put(T, b"efgh", at=4, size=8)
    assert [m["why"] for m in told(w1)] == [w1.sink.why] * 2 and w1.sink.errors == 0
    assert not os.path.exists(w1.path("projects"))


def test_디스크_남은_몫이_10퍼센트_아래로는_안_받는다(monkeypatch):
    monkeypatch.setattr(mirror, "_disk_free", lambda: (105, 1000))
    w1 = Worker()
    w1.live()
    w1.add(T, b"1234")
    assert told(w1) == []
    w1.add(T, b"123456", at=4)
    assert "디스크" in w1.sink.why and w1.read(T) == b"1234"


def test_받기를_멈추면_다음_차례에_정리한다(monkeypatch):
    w1 = Worker()
    w1.live()
    now = time.time()
    mirror.daily_trim(now)
    rec("w1", "old", size=5000)
    limit(monkeypatch, 5000)
    w1.add(T, b"12345")
    assert w1.sink.why
    assert [x[1] for x in mirror.daily_trim(now + 600).removed] == ["old"]


# ── 지운 것을 다시 안 보낸다 ──

def test_지키는_기간이_feeder_가_다시_보내는_기간과_같다():
    assert mirror.KEEP_SEC == feeder.SWEEP_DAYS * DAY


def test_지운_기록을_feeder_가_다시_안_보낸다(w, monkeypatch):      # noqa: F811
    old, new = w.rec("aaaaaaaa-old", b"old\n"), w.rec("bbbbbbbb-new", b"new\n")
    state = w.job("aaaaaaaa-old", state="done")
    w.feeder(loopback=False)
    w.run(5)
    assert (w.got(rel("aaaaaaaa-old")), w.got(rel("bbbbbbbb-new"))) == (b"old\n", b"new\n")
    t = time.time() - 20 * DAY
    for p in (old, state, w.wire.sink._base() + "/" + rel("aaaaaaaa-old"), w.wire.sink._base() + "/jobs/aaaaaaaa/state.json"):
        os.utime(p, (t, t))
    facts = w.wire.sink._base() + "/facts/aaaaaaaa-old.json"
    if os.path.exists(facts):
        os.utime(facts, (t, t))
    limit(monkeypatch, 1)
    assert [x[1] for x in mirror.trim().removed] == ["aaaaaaaa-old"]
    limit(monkeypatch, 1 << 30)
    w.again(loopback=False)
    w.run(10)
    assert w.got(rel("aaaaaaaa-old")) is None and w.got(rel("bbbbbbbb-new")) == b"new\n"
    assert not [h for h, _ in w.wire.log if h["feed"] in ("add", "put") and "aaaaaaaa-old" in h["f"]]
