"""작은 읽기 사본(이슈 #20676 판 2) — 세 프로그램이 원본과 사본에서 같은 답을 내나, 읽지 않는 것이 새지 않나, 이 PC 의 진짜 DB 를
덮어쓰지 않나, 바뀌었을 때만 보내나, 짓기가 멎어도 다리가 이어져 있나."""
import contextlib
import datetime as dt
import importlib.util
import inspect
import json
import os
import random
import re
import signal
import sqlite3
import subprocess
import sys
import time

import pytest

import config
import defaults
import gate_stages as gs
import merge_progress
import merge_worker
import pcagent
import pclink
import repos
import slimdb
import statusline_merge
import tracker
from link_fake import WD, Far, wait
from registry_seed import manifest_text

NOW = 1766540000
SECRET = "비밀값-7f3a"
# 짧은 점검과 전체 시험이 갈리는 선언. 관제소의 진짜 선언(`.watchdog/`)은 발행본에 없어 읽지 않는다.
MANIFEST = manifest_text("main", extra="""timeout = 2400
all = ["bin/t", "--no-stop"]
rerun = ["bin/t", "--rerun"]
marks = ["pytest : 실행됨"]
[gate.quick]
cmd = ["bin/t", "--only", "precheck"]
marks = ["짧은점검 : 실행됨"]
timeout = 600
full_paths = ["merge_worker.py"]
full_grep = "CREATE TABLE"
""")


def at(sec):
    return dt.datetime.fromtimestamp(NOW + sec).strftime("%Y-%m-%dT%H:%M:%S")


def add(conn, table, **row):
    conn.execute(f"INSERT INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))


def merges(conn, rnd, repo, n, gate_from=0):
    """머지된 요청 `n` 개. `gate_from` 번째부터만 단계 기록이 있다."""
    for i in range(n):
        start, took = -100000 + i * 600, rnd.randint(100, 900)
        rid = conn.execute(
            "INSERT INTO merge_request(issue_id, repo, branch, base, state, detail, created, updated) VALUES(1,?,?,?,?,?,?,?)",
            (repo, f"b{i}", "main", rnd.choice(["merged"] * 5 + ["failed", "canceled"]), SECRET, at(start - 60), at(start + took))).lastrowid
        if rnd.random() < .1:
            continue
        add(conn, "merge_progress", mr_id=rid, picked_at=rnd.choice([at(start)] * 9 + [None]), gate_start_at=rnd.choice([at(start + 5)] * 9 + [""]),
            gate_end_at=at(start + took - 5), finished_at=at(start + took), gate_skipped=rnd.choice([0] * 5 + [1]),
            gate_ok=rnd.choice([1] * 7 + [0, None]), gate_timeout=rnd.choice([0] * 9 + [1]), gate_note=rnd.choice([""] * 5 + ["fallback"]),
            updated=at(0))
        names = [gs.PREP] + (["precheck", "pytest"] if i >= gate_from else []) + [gs.UPLOAD]
        for seq, name in enumerate(names):
            add(conn, "merge_stage", mr_id=rid, name=name, seq=seq, started_at=at(start + seq * 20),
                ended_at=at(start + seq * 20 + rnd.randint(1, 19)), result="done", log_offset=seq)
        if rnd.random() < .5:
            add(conn, "merge_stage", mr_id=rid, name="같이", seq=9, lane=1, started_at=at(start), ended_at=at(start + 9), result="done")


def source(path, seed=1):
    """진짜 표 정의에 여러 꼴의 행을 넣은 원본."""
    rnd = random.Random(seed)
    conn = tracker.connect(path)
    assert repos.validate_manifest(MANIFEST, base="main")[1] == ""
    for key, ok, text, err, on in (("zeta", 1, MANIFEST, "", 1), ("bad", 0, "x", "필수 키 없음: gate", 1), ("alpha", 1, MANIFEST, "", 1),
                                   ("off", 1, MANIFEST, "", 0)):
        add(conn, "repo", key=key, label="관제소", github=f"o/{key}", base="main", enabled=on, created=at(0), updated=at(0),
            home="lab" if key == "alpha" else "")
        add(conn, "executor_repo", executor_id="local", repo_key=key, local_path=f"/src/{key}", trusted=1, manifest_sha="a1", manifest_ok=ok,
            manifest_text=text, manifest_error=err, reported_at=at(0))
    add(conn, "executor_repo", executor_id="남의것", repo_key="zeta", local_path="/other")
    for i in range(1, 61):
        add(conn, "issue", id=i, title=f"제목 {SECRET}", body=SECRET, state=rnd.choice(["done", "open", "doing", "hold"]),
            kind=rnd.choice(["normal"] * 6 + ["idea", "chat"]), created=at(0), updated=at(0))
    for i in range(400):
        add(conn, "issue_session", issue_id=rnd.randint(1, 62), tmux=SECRET, created=at(i), bg_id=rnd.choice(["", f"{rnd.randint(0, 150):08x}"]),
            attached_at=rnd.choice(["", "", at(rnd.randint(0, 9))]), keep=int(rnd.random() < .05))
    merges(conn, rnd, "zeta", 330)
    merges(conn, rnd, "alpha", 120, gate_from=rnd.choice([0, 200, 118]))
    merges(conn, rnd, "bad", 4)
    for n, (state, repo) in enumerate([("running", "zeta"), ("running", "alpha"), ("running", ""), ("approved", "zeta"), ("waiting", "bad")]):
        rid = conn.execute("INSERT INTO merge_request(issue_id, repo, branch, base, state, detail, created, updated, bump) VALUES(?,?,?,?,?,?,?,?,?)",
                           (n + 2, repo, "live", "main", state, merge_worker.QUICK_WHAT + " 도는 중 " + SECRET * 5, at(-90), at(-80), n % 2)).lastrowid
        if state == "running":
            add(conn, "merge_progress", mr_id=rid, picked_at=at(-80), gate_start_at=at(-70), gate_where="remote" if n else "local", updated=at(0))
            add(conn, "merge_stage", mr_id=rid, name=gs.PREP, seq=0, started_at=at(-80), ended_at=at(-70), result="done")
            add(conn, "merge_stage", mr_id=rid, name="precheck", seq=1, started_at=at(-70), result="run")
            add(conn, "pc_run", pc=f"pc{n}", repo="zeta", kind="gate", caller="merge", label=f"merge #{rid} {SECRET}", state="running", queued=at(0),
                beat=NOW - n * 100)
    add(conn, "pc_run", pc="pc9", repo="zeta", kind="test", caller="session", label=SECRET, state="running", queued=at(0), beat=NOW)
    for k in slimdb.SETTINGS:
        if rnd.random() < .6:
            add(conn, "setting", key=k, value=rnd.choice(["opus", "sonnet", "high", "inherit", "엉뚱"]), updated=at(0))
        if rnd.random() < .4:
            add(conn, "setting", key=slimdb.OWN + k, value="1", updated=at(0))
        if rnd.random() < .6:
            add(conn, "setting", key=slimdb.TEAM + k, updated=at(0), value=rnd.choice(
                [json.dumps({"value": v, "mode": m, "seq": 3, "note": SECRET}) for v in ("opus", "low", 3) for m in ("lock", "default", "off")]
                + ["{" + SECRET, "[1]", "null"]))
    add(conn, "setting", key="telegram.token", value=SECRET, updated=at(0))
    add(conn, "setting", key="team.srv.cs.telegram.token", value=SECRET, updated=at(0))
    conn.commit()
    return conn


@pytest.fixture(params=range(4))
def two(request, tmp_path):
    """`(원본, 사본)` 의 경로."""
    a, b = str(tmp_path / "a.db"), str(tmp_path / "b.db")
    source(a, request.param).close()
    with open(b, "wb") as f:
        f.write(slimdb.read(a))
    os.chmod(b, 0o400)
    return a, b


@contextlib.contextmanager
def ro(path):
    with contextlib.closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        yield conn


# ── 같은 답 ───────────────────────────────────────────────────────────────

SCRIPT = os.path.expanduser("~/.claude/statusline-command.sh")


def test_statusline_queries(two):
    if not os.path.isfile(SCRIPT):
        pytest.skip(f"이 PC 에 상태 줄이 없다({SCRIPT})")
    with open(SCRIPT, encoding="utf-8") as f:
        found = re.findall(r'sqlite3 -readonly[^\n]*\\\n\s*"([^"]*)"', f.read())
    sqls = [q.strip() for text in found for q in text.replace("\\\n", " ").split(";") if q.strip()]
    assert len(sqls) == 3 and sum("$bg" in q for q in sqls) == 1, "상태 줄의 질의가 바뀌었다 — 사본이 담는 행도 맞나 보고 이 수를 고쳐라"
    with ro(two[0]) as a, ro(two[1]) as b:
        bgs = [r[0] for r in a.execute("SELECT DISTINCT bg_id FROM issue_session WHERE bg_id <> ''")] + ["없는것"]
        answers = 0
        for q in sqls:
            for bg in bgs if "$bg" in q else [""]:
                got = [tuple(r) for r in a.execute(q.replace("$bg", bg))]
                assert got == [tuple(r) for r in b.execute(q.replace("$bg", bg))], (q, bg)
                answers += len(got)
        assert answers > 50


def test_merge_collector(two, monkeypatch):
    monkeypatch.setattr(statusline_merge, "_pcs_board", lambda: [
        {"name": "pc1", "ssh": "x", "sample": {"load": [3.0], "nproc": 8}}, {"name": "pc2", "ssh": "y"}])
    monkeypatch.setattr(statusline_merge, "probe_local", lambda **k: {"host": "here", "run": "r", "load1": 1.0, "ncpu": 4, "usec": 5})
    monkeypatch.setattr(statusline_merge, "_is_pcrun", lambda client: True)
    monkeypatch.setattr(statusline_merge.time, "time", lambda: NOW)
    got = []
    for path in two:
        with ro(path) as conn:
            got.append(statusline_merge.collect(conn, NOW))
            for repo in ("zeta", "alpha", "bad"):
                got[-1][repo] = merge_progress.stage_plan(conn, repo), merge_progress.repo_normal(conn, repo)
    assert got[0] == got[1]
    assert len(got[0]["running"]) == 3 and got[0]["running"][-1]["normal_sec"] and {"pc1", "here"} <= {r.get("host") for r in got[0]["running"]}


def test_registry(two, monkeypatch):
    got = []
    for path in two:
        monkeypatch.setattr(tracker, "DB_PATH", path)
        rows = config._read_registry(False)
        assert rows == config._read_registry(True)
        got.append(([({k: v for k, v in r.items() if k not in ("created", "updated")}, {k: v for k, v in e.items() if k != "reported_at"})
                     for r, e in rows], config.repos(), config._first_registry_key(), config._registry_has("off")))
    assert got[0] == got[1]
    assert list(got[0][1]) == ["zeta", "alpha"] and got[0][2] == "zeta"
    assert got[0][1]["alpha"]["home"] == "lab" and "home" not in got[0][1]["zeta"]


def hook():
    spec = importlib.util.spec_from_file_location("subagent_model_hook", os.path.join(WD, "claude-plugin", "hooks", "subagent-model.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_subagent_model_hook(two):
    h = hook()
    a, b = map(h.read_settings, two)
    assert a == b and set(a) == set(slimdb.SETTINGS) and a != h.FACTORY


# ── 무엇을 담나 ───────────────────────────────────────────────────────────

def test_only_what_the_readers_ask_for(two):
    with open(two[1], "rb") as f:
        raw = f.read()
    assert SECRET.encode() not in raw           # 제목, 본문, 자세한 글, 라벨의 뒤, 다른 설정과 팀 값의 다른 칸
    with ro(two[1]) as conn:
        keys = {r[0] for r in conn.execute("SELECT key FROM setting")}
        assert keys and keys <= {p + k for k in slimdb.SETTINGS for p in ("", slimdb.TEAM, slimdb.OWN)}
        assert "telegram.token" not in keys and not [k for k in keys if "token" in k]
        assert {r[0] for r in conn.execute("SELECT executor_id FROM executor_repo")} == {config._LOCAL_EXECUTOR}
        n = conn.execute("SELECT COUNT(*) FROM merge_progress").fetchone()[0]
        assert 5 < n <= 3 * (slimdb.WINDOW + 1) + 3
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"


def test_old_sessions_stay_out_unless_they_can_be_alive(tmp_path, monkeypatch):
    monkeypatch.setattr(slimdb, "SESSIONS", 2)
    path = str(tmp_path / "a.db")
    conn = tracker.connect(path)
    for i, state in ((1, "done"), (2, "open")):
        add(conn, "issue", id=i, title="t", state=state, created="", updated="")
    for issue, bg, keep in ((1, "old", 0), (1, "kept", 1), (2, "open", 0), (1, "again", 0), (1, "new1", 0), (2, "again", 0)):
        add(conn, "issue_session", issue_id=issue, tmux="", created="", bg_id=bg, keep=keep)
    conn.commit()
    conn.close()
    out = sqlite3.connect(":memory:")
    out.deserialize(slimdb.read(path))
    assert [r[0] for r in out.execute("SELECT bg_id FROM issue_session ORDER BY id")] == ["kept", "open", "again", "new1", "again"]
    out.close()


def test_the_lists_follow_the_other_modules(tmp_path):
    """따로 든 값이 제 주인과 같은가. 등록 표는 `SELECT *` 로 읽으므로 새 칸이 생기면 담을지 정해야 한다."""
    assert (slimdb.SCAN, slimdb.PLAN_SCAN, slimdb.WINDOW, slimdb.LIVE) == (
        merge_progress._NORMAL_SCAN, merge_progress._PLAN_SCAN, merge_progress.NORMAL_WINDOW, merge_progress._LIVE)
    assert len(merge_worker.QUICK_WHAT) <= slimdb.DETAIL_HEAD and config._LOCAL_EXECUTOR == "local"
    assert set(slimdb.SETTINGS) == set(hook().FACTORY) and (slimdb.TEAM, slimdb.OWN) == (defaults.TEAM_PREFIX, defaults.OWN_PREFIX)
    assert slimdb.APP_ID.to_bytes(4, "big") == pcagent.SLIM_MARK
    conn, slim = tracker.connect(str(tmp_path / "a.db")), sqlite3.connect(":memory:")
    slim.executescript(slimdb._SCHEMA)
    for table, out in (("repo", {"created", "updated"}), ("executor_repo", {"reported_at"})):
        cols = [{r[1] for r in c.execute(f"PRAGMA table_info({table})")} for c in (conn, slim)]
        assert cols[0] - cols[1] == out and cols[1] <= cols[0], f"{table} 의 칸이 바뀌었다 — slimdb 에 담거나 여기에 뺀다고 적어라"
    assert conn.execute("PRAGMA application_id").fetchone()[0] == 0
    conn.close()
    slim.close()
    assert "created" not in inspect.getsource(repos.spec_of) and "reported_at" not in inspect.getsource(repos.spec_of)


def test_same_content_same_bytes(tmp_path):
    path = str(tmp_path / "a.db")
    conn = source(path)
    first = slimdb.read(path)
    code = f"import sys; sys.path.insert(0, {WD!r}); import slimdb; print(slimdb.digest(slimdb.read({path!r})))"
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert p.stdout.strip() == slimdb.digest(first), p.stderr
    conn.execute("UPDATE merge_progress SET updated = 'x', verdict_offset = 9")
    conn.execute("UPDATE executor_repo SET reported_at = 'x'")
    conn.execute("UPDATE issue SET title = 'x', body = 'y'")
    conn.execute("UPDATE setting SET value = 'x' WHERE key = 'telegram.token'")
    # 넣었다 지운 행과 다시 쓴 페이지도 안 보인다
    conn.execute("INSERT INTO merge_request(issue_id, repo, branch, state, created, updated) VALUES(1, 'zeta', 'b', 'waiting', '', '')")
    conn.execute("DELETE FROM merge_request WHERE branch = 'b'")
    conn.commit()
    conn.execute("VACUUM")
    assert slimdb.read(path) == first
    conn.execute("UPDATE merge_request SET state = 'approved' WHERE state = 'waiting'")
    conn.commit()
    assert slimdb.read(path) != first
    conn.close()


def test_one_snapshot_and_no_writes(tmp_path):
    """짓는 도중 다른 프로그램이 커밋해도 표끼리 어긋나지 않고, 원본은 그대로다."""
    path = str(tmp_path / "a.db")
    conn = source(path)
    want, before, seen = slimdb.read(path), conn.total_changes, []

    def meddle(sql):
        if not seen and "merge_request" in sql:
            seen.append(sql)
            conn.execute("DELETE FROM merge_stage")
            conn.execute("DELETE FROM pc_run")
            conn.commit()
    with ro(path) as r:
        r.set_trace_callback(meddle)
        assert slimdb.build(r) == want and seen and not r.in_transaction
    assert slimdb.read(path) != want and conn.total_changes > before
    conn.close()


def test_a_long_build_is_cut(tmp_path, monkeypatch):
    path = str(tmp_path / "a.db")
    source(path).close()
    monkeypatch.setattr(slimdb, "LIMIT_SEC", -1)
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        slimdb.read(path)


# ── 놓기 ──────────────────────────────────────────────────────────────────

def tiny(n=1):
    """작은 사본 하나. `n` 마다 내용이 다르다."""
    conn = tracker.connect(":memory:")
    add(conn, "setting", key="subagent.model_qa", value=str(n), updated="")
    conn.commit()
    try:
        return slimdb.build(conn)
    finally:
        conn.close()


@pytest.fixture
def pc(tmp_path):
    (tmp_path / "pc" / "run").mkdir(parents=True, mode=0o700)
    return tmp_path / "pc"


def put(pc, data, loopback=False):
    head = {"blob": "slim", "len": len(data), "sha256": slimdb.digest(data)}
    return pcagent._link_blob(str(pc / "run"), head, data, loopback)


def test_worker_gets_it_in_the_db_place_and_cannot_write(pc):
    db = pc / "tracker.db"
    for n in (1, 2):
        assert put(pc, tiny(n)) == {"blob": "slim", "ok": True}
        assert db.read_bytes() == tiny(n) and db.stat().st_mode & 0o777 == 0o400
    with contextlib.closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT value FROM setting").fetchall() == [("2",)]
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("DELETE FROM setting")
    assert sorted(p.name for p in pc.iterdir()) == ["run", "tracker.db"]


def test_loopback_never_touches_the_original(pc):
    source(str(pc / "tracker.db")).close()
    before = (pc / "tracker.db").read_bytes()
    assert put(pc, tiny(), loopback=True)["ok"]
    assert (pc / "tracker.db").read_bytes() == before and (pc / "run" / "slim.db").read_bytes() == tiny()


@pytest.mark.parametrize("what", ["real", "wal", "empty", "junk", "link", "folder"])
def test_a_db_that_is_not_slim_stays(pc, what):
    db, held = pc / "tracker.db", None
    if what in ("real", "wal"):
        held = source(str(db))
        if what == "real":
            held.close()
    elif what in ("empty", "junk"):
        db.write_bytes(b"" if what == "empty" else b"SQLite format 3\0" + b"x" * 200)
    elif what == "link":
        (pc / "away.db").write_bytes(tiny(1))
        db.symlink_to(pc / "away.db")
    else:
        db.mkdir()
    before = {p.name: p.read_bytes() for p in pc.iterdir() if p.is_file()}
    got = put(pc, tiny(2))
    assert got["ok"] is False and got["code"] == "not-slim" and str(db) in got["reason"]
    assert {p.name: p.read_bytes() for p in pc.iterdir() if p.is_file()} == before
    if held and what == "wal":
        held.close()


@pytest.mark.parametrize("tail", ["-wal", "-journal"])
@pytest.mark.parametrize("slim_there", [False, True])
def test_what_an_old_db_left_beside(pc, tail, slim_there):
    """본 파일만 치운 옛 DB 의 `-wal` 에는 거기에만 있는 커밋이 있을 수 있다. 사본 위에 얹혀 읽히기도 한다."""
    if slim_there:
        assert put(pc, tiny(1))["ok"]
    side = pc / ("tracker.db" + tail)
    side.write_bytes(b"x")
    got = put(pc, tiny(2))
    assert got["code"] == "old-wal" and side.read_bytes() == b"x"
    assert (pc / "tracker.db").exists() is slim_there and (not slim_there or (pc / "tracker.db").read_bytes() == tiny(1))
    side.write_bytes(b"")
    (pc / "tracker.db-shm").write_bytes(b"y" * 32768)
    assert put(pc, tiny(2))["ok"]
    assert sorted(p.name for p in pc.iterdir()) == ["run", "tracker.db"]


def test_only_slim_bytes_are_placed(pc):
    conn = tracker.connect(":memory:")
    for data in (b"", b"x" * 500, conn.serialize()):
        assert put(pc, data)["code"] == "bad-slim"
    conn.close()
    assert not (pc / "tracker.db").exists()


# ── 다리가 보내기 ─────────────────────────────────────────────────────────

class Pushed(pclink.Link):
    def __init__(self):
        super().__init__("t", "box")
        self.sent = []

    def push(self, name, data):
        self.sent.append(data)

    def save(self):
        pass


@pytest.fixture
def slim(monkeypatch):
    """`(다리, 한 차례 돌리기)`. 차례마다 스레드가 끝나기를 기다린다."""
    box = {"data": b"1"}

    def read(_path):
        if isinstance(box["data"], Exception):
            raise box["data"]
        return box["data"]
    monkeypatch.setattr(slimdb, "read", read)
    link, clock = Pushed(), [100.0]
    monkeypatch.setattr(pclink.time, "monotonic", lambda: clock[0])

    def go(data=None, sec=pclink.SLIM_SEC):
        box["data"] = data or box["data"]
        clock[0] += sec
        link.slim.turn(clock[0])
        if link.slim.thread:
            link.slim.thread.join(10)
            link.slim.turn(clock[0])
        return len(link.sent)
    return link, go


def test_pushes_only_what_changed(slim):
    link, go = slim
    assert go() == 1 and go(b"2") == 1              # 답이 올 때까지 둘째를 안 보낸다
    link.took("slim", True, "")
    assert link.slim.row["at"] and go() == 2 and link.sent[-1] == b"2"
    link.took("slim", True, "")
    assert [go(), go(), go()] == [2, 2, 2]
    assert go(b"3", sec=1) == 2                     # 아직 때가 아니다
    link.slim.fresh()
    assert go() == 3                                # 새 이음


def test_a_failed_build_is_told_and_tried_again(slim, capsys):
    link, go = slim
    boom = sqlite3.OperationalError("disk I/O error")
    assert go(boom) == 0 and go() == 0
    assert "disk I/O error" in link.slim.row["why"]
    assert capsys.readouterr().err.count("disk I/O error") == 1
    assert go(b"1") == 1
    link.took("slim", True, "")
    assert link.slim.row["why"] == ""


def test_a_refusal_is_tried_again_slowly(slim):
    link, go = slim
    go()
    link.took("slim", False, "not-slim")
    assert "not-slim" in link.slim.row["why"]
    assert go() == 1 and go(sec=pclink.REFUSED_SEC) == 2


@pytest.fixture
def far():
    f = Far()
    yield f
    f.close()


RUN = """
import sys, time
sys.path.insert(0, {wd!r})
import pclink, slimdb
pclink.PULSE_SEC, pclink.QUIET_SEC, pclink.RETRY_MIN_SEC, pclink.SLIM_SEC, pclink.SLIM_SLOW_SEC = 0.2, 2, 0.05, 0.2, 0.5
if {stall!r}:
    slimdb.read = lambda path: time.sleep(999)
sys.exit(pclink.main(["run", "--name", "t", "--target", "box", *{more!r}]))
"""


def bridge(far, loopback=False, stall=False):
    far.owner(far.home, True, 2)
    if not loopback:
        far.owner(far.far, False, 2)
    env = far.env(**({} if loopback else {"FAKE_FAR": far.far}))
    return far.spawn([sys.executable, "-c", RUN.format(wd=WD, stall=stall, more=["--loopback"] if loopback else [])], env=env)


def state(far):
    try:
        with open(os.path.join(far.home, "run", "link-t.json"), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"state": "", "slim": {}}


def same(path, want):
    try:
        with open(path, "rb") as f:
            return f.read() == want
    except FileNotFoundError:
        return False


def test_end_to_end_on_a_worker(far):
    src = os.path.join(far.home, "tracker.db")
    conn = source(src)
    p, there = bridge(far), os.path.join(far.far, "tracker.db")
    wait(lambda: same(there, slimdb.read(src)))
    ino = os.stat(there).st_ino
    time.sleep(1)
    assert os.stat(there).st_ino == ino             # 안 바뀌었으면 다시 안 놓는다
    conn.execute("UPDATE merge_request SET state = 'approved' WHERE state = 'waiting'")
    conn.commit()
    conn.close()
    wait(lambda: same(there, slimdb.read(src)))
    wait(lambda: state(far)["slim"].get("at"))
    os.kill(p.pid, signal.SIGTERM)
    assert p.wait(10) == 0 and os.path.exists(there)        # 다리가 끊겨도 세 프로그램은 돈다


def test_end_to_end_on_loopback_and_over_a_real_db(far):
    src = os.path.join(far.home, "tracker.db")
    source(src).close()
    bridge(far, loopback=True)
    wait(lambda: same(os.path.join(far.home, "run", "slim.db"), slimdb.read(src)))
    other = Far()
    try:
        source(os.path.join(other.home, "tracker.db")).close()
        old = os.path.join(other.far, "tracker.db")
        source(old, 2).close()
        with open(old, "rb") as f:
            before = f.read()
        bridge(other)
        wait(lambda: "옛 DB" in state(other)["slim"].get("why", ""))
        assert same(old, before) and state(other)["state"] == pclink.LINKED
    finally:
        other.close()


def test_a_stalled_build_keeps_the_link(far):
    source(os.path.join(far.home, "tracker.db")).close()
    p = bridge(far, stall=True)
    wait(lambda: "안 끝난다" in state(far)["slim"].get("why", ""))
    calls = len(far.calls())
    time.sleep(2 * 2)                               # 침묵의 상한(2초)의 곱절
    assert state(far)["state"] == pclink.LINKED and len(far.calls()) == calls
    os.kill(p.pid, signal.SIGTERM)
    assert p.wait(10) == 0
