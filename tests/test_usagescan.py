"""usagescan — 대화 기록을 이어 읽어 usage.db 에 시간 칸 합계로 쌓는다(이슈 #20436 판 2).

작은 가짜 기록만 쓴다. 진짜 `~/.claude/projects` 와 `~/.watchdog` 는 읽지 않는다(루트 conftest 가 DB 자리를 임시로 돌린다)."""
import json
import os
import shutil
import sqlite3

import pytest

import transcript
import usagerole
import usagescan

SAMPLE = "비밀 발사문 견본 글 ZEBRA-QUOKKA-7731"


def line(rid, ts, model="claude-opus-5-5", inp=1, cw=0, cw1h=0, cr=0, out=1, effort="high",
         fast=False, mid=None, **extra):
    """assistant 한 줄(content 블록 하나)."""
    usage = {"input_tokens": inp, "cache_creation_input_tokens": cw, "cache_read_input_tokens": cr,
             "output_tokens": out, "cache_creation": {"ephemeral_1h_input_tokens": cw1h}}
    if fast:
        usage["speed"] = "fast"
    d = {"type": "assistant", "timestamp": ts, "entrypoint": "sdk-cli",
         "message": {"id": mid or ("msg_" + str(rid)), "model": model, "usage": usage, "content": []}}
    if rid is not None:
        d["requestId"] = rid
    if effort:
        d["effort"] = effort
    d.update(extra)
    return json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n"


def prompt_line(text=SAMPLE):
    return json.dumps({"type": "user", "entrypoint": "sdk-cli",
                       "message": {"role": "user", "content": text}}, ensure_ascii=False,
                      separators=(",", ":")) + "\n"


def write(root, rel, text, mtime=None):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


@pytest.fixture
def env(tmp_path):
    root = tmp_path / "projects"
    root.mkdir()
    conn = usagescan.connect(str(tmp_path / "u.db"))
    return root, conn


def sums(conn):
    """use 표의 합 — (요청 수, 입력, 캐시 쓰기 5분, 1시간, 읽기, 출력)."""
    return tuple(conn.execute("SELECT COALESCE(SUM(n),0), COALESCE(SUM(inp),0), COALESCE(SUM(cw5),0),"
                              " COALESCE(SUM(cw1h),0), COALESCE(SUM(cr),0), COALESCE(SUM(out),0) FROM use").fetchone())


def cells(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT hour, model, effort, band, fast, n, inp, cw5, cw1h, cr, out FROM use ORDER BY hour, model, band, fast")]


def test_같은_요청_세_줄은_한_번_마지막_값(env):
    root, conn = env
    text = (line("r1", "2026-12-01T01:00:00.000Z", inp=5, out=1) + line("r1", "2026-12-01T01:00:01.000Z", inp=5, out=7)
            + line("r1", "2026-12-01T01:00:02.000Z", inp=5, out=30))
    write(root, "p/s1.jsonl", text)
    got = usagescan.scan_once(conn, str(root))
    assert got["requests"] == 1
    assert sums(conn) == (1, 5, 0, 0, 0, 30)


def test_message_id_만_있는_줄도_센다_둘_다_없으면_안_센다(env):
    root, conn = env
    text = line(None, "2026-12-01T01:00:00.000Z", mid="msg_a", out=3)
    d = json.loads(line("x", "2026-12-01T01:00:00.000Z"))
    del d["requestId"]
    del d["message"]["id"]
    write(root, "p/s1.jsonl", text + json.dumps(d, separators=(",", ":")) + "\n")
    usagescan.scan_once(conn, str(root))
    assert sums(conn)[0] == 1 and sums(conn)[5] == 3


def test_synthetic_모델은_안_센다(env):
    root, conn = env
    write(root, "p/s1.jsonl", line("r1", "2026-12-01T01:00:00.000Z", model="<synthetic>")
          + line("r2", "2026-12-01T01:00:00.000Z"))
    usagescan.scan_once(conn, str(root))
    assert sums(conn)[0] == 1


def test_시간_칸은_한국_시간이다(env):
    root, conn = env
    write(root, "p/s1.jsonl", line("r1", "2026-12-01T15:30:00.000Z"))
    usagescan.scan_once(conn, str(root))
    assert cells(conn)[0][0] == "2026-12-02T00"
    assert conn.execute("SELECT first_at FROM file").fetchone()[0] == "2026-12-02T00:30:00"


def test_맥락_칸_경계():
    assert usagescan.band(100_000) == 0
    assert usagescan.band(100_001) == 1
    assert usagescan.band(200_000) == 1
    assert usagescan.band(200_001) == 2
    assert usagescan.band(400_000) == 2
    assert usagescan.band(400_001) == 3


def test_맥락은_입력_캐시쓰기_캐시읽기의_합이다(env):
    root, conn = env
    write(root, "p/s1.jsonl", line("r1", "2026-12-01T01:00:00.000Z", inp=50_000, cw=20_000, cw1h=10_000, cr=30_001))
    usagescan.scan_once(conn, str(root))
    c = cells(conn)[0]
    assert c[3] == 1 and (c[7], c[8]) == (10_000, 10_000)     # cw5 = 쓰기 - 1시간, 합 100,001 → band 1
    f = conn.execute("SELECT first_ctx, max_ctx, n FROM file").fetchone()
    assert tuple(f) == (100_001, 100_001, 1)


def test_빠른_모드와_노력_칸(env):
    root, conn = env
    write(root, "p/s1.jsonl", line("r1", "2026-12-01T01:00:00.000Z", fast=True, effort="")
          + line("r2", "2026-12-01T01:00:00.000Z"))
    usagescan.scan_once(conn, str(root))
    got = sorted((c[2], c[4]) for c in cells(conn))
    assert got == [("", 1), ("high", 0)]


def test_하위_파일은_부모가_sid_이고_역할은_meta_종류를_따른다(env):
    root, conn = env
    write(root, "p/parent1.jsonl", prompt_line("hi") + line("r1", "2026-12-01T01:00:00.000Z"))
    write(root, "p/parent1/subagents/agent-ab12.jsonl", prompt_line("go") + line("r2", "2026-12-01T01:00:00.000Z"))
    write(root, "p/parent1/subagents/agent-ab12.meta.json", json.dumps({"agentType": "watchdog:code-reviewer"}))
    usagescan.scan_once(conn, str(root))
    main = conn.execute("SELECT * FROM file WHERE path = 'p/parent1.jsonl'").fetchone()
    sub = conn.execute("SELECT * FROM file WHERE agent != ''").fetchone()
    assert (main["sid"], main["agent"], main["role"]) == ("parent1", "", usagerole.MAIN)
    assert (sub["sid"], sub["agent"], sub["agent_type"]) == ("parent1", "agent-ab12", "watchdog:code-reviewer")
    assert sub["role"] == usagerole.MERGE_REVIEW and sub["role_v"] == usagerole.ROLE_V
    assert main["entry"] == "sdk-cli"


def test_general_purpose_역할은_첫_발사문을_따른다(env):
    root, conn = env
    write(root, "p/x/subagents/agent-1.jsonl", prompt_line("Implement the task described below.") + line("r", "2026-12-01T01:00:00.000Z"))
    write(root, "p/x/subagents/agent-1.meta.json", json.dumps({"agentType": "general-purpose"}))
    usagescan.scan_once(conn, str(root))
    assert conn.execute("SELECT role FROM file").fetchone()[0] == usagerole.IMPL


def test_두_파일에_같은_요청이_있으면_먼저_읽은_파일에만(env):
    root, conn = env
    write(root, "p/old.jsonl", line("same", "2026-12-01T01:00:00.000Z", out=4), mtime=1_000_000)
    write(root, "p/new.jsonl", line("same", "2026-12-01T01:00:00.000Z", out=4) + line("own", "2026-12-01T01:00:00.000Z"),
          mtime=2_000_000)
    usagescan.scan_once(conn, str(root))
    per = dict(conn.execute("SELECT path, n FROM file").fetchall())
    assert per == {"p/old.jsonl": 1, "p/new.jsonl": 1}
    assert sums(conn)[0] == 2


def test_이어_읽기는_다시_읽기와_같다_모든_바이트_자리(env, tmp_path):
    """요청이 잘린 자리에 걸친 경우, 쓰다 만 줄, 같은 요청이 두 번에 걸친 경우가 여기서 걸린다."""
    root, _ = env
    text = (prompt_line("go")
            + line("r1", "2026-12-01T01:00:00.000Z", inp=3, out=1)
            + line("r1", "2026-12-01T01:00:01.000Z", inp=3, out=9)
            + "{ 깨진 줄\n"
            + line("r2", "2026-12-01T15:10:00.000Z", model="claude-sonnet-5-5", cw=40, cw1h=15, cr=7, out=2)
            + line("r2", "2026-12-01T15:10:09.000Z", model="claude-sonnet-5-5", cw=40, cw1h=15, cr=7, out=5)
            + line("r3", "2026-12-01T16:00:00.000Z", inp=150_000, out=11, fast=True))
    data = text.encode("utf-8")
    whole = usagescan.connect(str(tmp_path / "whole.db"))
    write(root, "p/s1.jsonl", text)
    usagescan.scan_once(whole, str(root))
    want = (cells(whole), sums(whole))
    assert want[1][0] == 3

    root2 = tmp_path / "split"
    for cut in range(len(data) + 1):
        conn = usagescan.connect(":memory:")
        p = root2 / "p" / "s1.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data[:cut])
        os.utime(p, (1_000_000, 1_000_000))
        usagescan.scan_once(conn, str(root2))
        p.write_bytes(data)
        os.utime(p, (1_000_001, 1_000_001))
        usagescan.scan_once(conn, str(root2))
        assert (cells(conn), sums(conn)) == want, "자른 자리 %d" % cut
        assert conn.execute("SELECT n FROM file").fetchone()[0] == 3
        conn.close()


def test_세_번에_나눠_읽어도_같다(env, tmp_path):
    root, _ = env
    text = "".join(line("r%d" % i, "2026-12-01T0%d:00:00.000Z" % (i % 9), out=i) + line("r%d" % i, "2026-12-01T0%d:00:01.000Z" % (i % 9), out=i + 1)
                   for i in range(12))
    data = text.encode()
    whole = usagescan.connect(str(tmp_path / "w.db"))
    write(root, "p/s.jsonl", text)
    usagescan.scan_once(whole, str(root))
    root2 = tmp_path / "r2"
    p = root2 / "p" / "s.jsonl"
    p.parent.mkdir(parents=True)
    conn = usagescan.connect(str(tmp_path / "x.db"))
    for i, cut in enumerate((len(data) // 3, 2 * len(data) // 3 + 5, len(data))):
        p.write_bytes(data[:cut])
        os.utime(p, (1_000_000 + i, 1_000_000 + i))
        usagescan.scan_once(conn, str(root2))
    assert (cells(conn), sums(conn)) == (cells(whole), sums(whole))


def test_파일이_사라진_뒤에도_합은_그대로(env):
    root, conn = env
    p = write(root, "p/s1.jsonl", line("r1", "2026-12-01T01:00:00.000Z", out=8))
    usagescan.scan_once(conn, str(root))
    before = (cells(conn), sums(conn))
    p.unlink()
    got = usagescan.scan_once(conn, str(root))
    assert got["files"] == 0 and (cells(conn), sums(conn)) == before


def test_파일이_다른_글로_바뀌면_새_글의_합만_남는다(env):
    root, conn = env
    write(root, "p/s1.jsonl", prompt_line("a") + line("r1", "2026-12-01T01:00:00.000Z", out=8) + line("r2", "2026-12-01T01:00:00.000Z", out=2),
          mtime=1_000_000)
    usagescan.scan_once(conn, str(root))
    # 앞부분이 달라진 글(더 길다)
    write(root, "p/s1.jsonl", prompt_line("b") + line("q1", "2026-12-01T05:00:00.000Z", out=100)
          + line("q2", "2026-12-01T05:00:00.000Z", out=1) + line("q3", "2026-12-01T05:00:00.000Z", out=1), mtime=1_000_500)
    usagescan.scan_once(conn, str(root))
    assert sums(conn) == (3, 3, 0, 0, 0, 102)
    assert conn.execute("SELECT COUNT(*) FROM seen").fetchone()[0] == 3
    assert conn.execute("SELECT n FROM file").fetchone()[0] == 3
    # 줄어든 글
    write(root, "p/s1.jsonl", line("z", "2026-12-01T05:00:00.000Z", out=4), mtime=1_001_000)
    usagescan.scan_once(conn, str(root))
    assert sums(conn) == (1, 1, 0, 0, 0, 4)


def test_바뀐_것이_없으면_읽지_않는다(env):
    root, conn = env
    write(root, "p/a.jsonl", line("r1", "2026-12-01T01:00:00.000Z"))
    write(root, "p/b.jsonl", line("r2", "2026-12-01T01:00:00.000Z"))
    first = usagescan.scan_once(conn, str(root))
    assert first["read"] == 2 and first["files"] == 2 and first["requests"] == 2
    second = usagescan.scan_once(conn, str(root))
    assert second["read"] == 0 and second["requests"] == 0 and second["errors"] == 0 and second["partial"] == 0
    assert conn.execute("SELECT v FROM meta WHERE k='partial'").fetchone()[0] == "0"


def test_파일_하나가_예외를_내도_나머지는_센다(env, monkeypatch, capsys):
    root, conn = env
    write(root, "p/a.jsonl", line("r1", "2026-12-01T01:00:00.000Z"), mtime=1_000_000)
    write(root, "p/bad.jsonl", line("r2", "2026-12-01T01:00:00.000Z"), mtime=1_000_001)
    write(root, "p/c.jsonl", line("r3", "2026-12-01T01:00:00.000Z"), mtime=1_000_002)
    real = usagescan.scan_file

    def flaky(path, offset=0, **kw):
        if path.endswith("bad.jsonl"):
            raise ValueError("터졌다")
        return real(path, offset, **kw)

    monkeypatch.setattr(usagescan, "scan_file", flaky)
    got = usagescan.scan_once(conn, str(root))
    assert got["errors"] == 1 and sums(conn)[0] == 2
    assert "bad.jsonl" in capsys.readouterr().err
    # 못 읽은 파일은 다음 회차에 다시 읽는다
    monkeypatch.setattr(usagescan, "scan_file", real)
    got = usagescan.scan_once(conn, str(root))
    assert got["errors"] == 0 and got["read"] == 1 and sums(conn)[0] == 3


def test_DB_어디에도_발사문_글이_없다(env):
    root, conn = env
    write(root, "p/s1.jsonl", prompt_line() + line("r1", "2026-12-01T01:00:00.000Z"))
    write(root, "p/s1/subagents/agent-1.jsonl", prompt_line() + line("r2", "2026-12-01T01:00:00.000Z"))
    write(root, "p/s1/subagents/agent-1.meta.json", json.dumps({"agentType": "general-purpose"}))
    usagescan.scan_once(conn, str(root))
    for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        for row in conn.execute("SELECT * FROM %s" % table).fetchall():
            for v in row:
                assert "ZEBRA" not in str(v) and "QUOKKA" not in str(v), table
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    with open(path, "rb") as f:
        assert b"ZEBRA-QUOKKA" not in f.read()


def test_역할_판이_낮은_파일은_앞부분을_다시_읽어_고친다(env):
    root, conn = env
    write(root, "p/s/subagents/agent-1.jsonl", prompt_line("Implement the thing.") + line("r", "2026-12-01T01:00:00.000Z"))
    write(root, "p/s/subagents/agent-1.meta.json", json.dumps({"agentType": "general-purpose"}))
    usagescan.scan_once(conn, str(root))
    conn.execute("UPDATE file SET role = '그 밖 일꾼', role_v = 0")
    got = usagescan.scan_once(conn, str(root))
    row = conn.execute("SELECT role, role_v, n FROM file").fetchone()
    assert got["read"] == 1 and tuple(row) == (usagerole.IMPL, usagerole.ROLE_V, 1)
    assert sums(conn)[0] == 1                                   # 요청을 두 번 세지 않는다


def test_발사문이_아직_없는_하위_파일은_역할을_확정하지_않는다(env):
    root, conn = env
    write(root, "p/s/subagents/agent-1.jsonl", "")
    write(root, "p/s/subagents/agent-1.meta.json", json.dumps({"agentType": "general-purpose"}))
    usagescan.scan_once(conn, str(root))
    assert conn.execute("SELECT role_v FROM file").fetchone()[0] == 0
    assert usagescan.scan_once(conn, str(root))["read"] == 1          # 다음 회차에 다시 본다
    write(root, "p/s/subagents/agent-1.jsonl", prompt_line("Implement it.") + line("r", "2026-12-01T01:00:00.000Z"), mtime=1_000_000)
    usagescan.scan_once(conn, str(root))
    assert tuple(conn.execute("SELECT role, role_v FROM file").fetchone()) == (usagerole.IMPL, usagerole.ROLE_V)


def test_뒤에_붙은_글만_읽고_이어_센다(env):
    root, conn = env
    a = line("r1", "2026-12-01T01:00:00.000Z", out=2)
    b = line("r2", "2026-12-01T01:00:00.000Z", out=3)
    p = write(root, "p/s.jsonl", a, mtime=1_000_000)
    usagescan.scan_once(conn, str(root))
    p.write_text(a + b, encoding="utf-8")
    os.utime(p, (1_000_100, 1_000_100))
    got = usagescan.scan_once(conn, str(root))
    assert got["requests"] == 1 and sums(conn) == (2, 2, 0, 0, 0, 5)


def test_이어_읽은_첫_요청이_꼬리와_같으면_칸이_바뀌어도_옛_값을_뺀다(env):
    root, conn = env
    a = line("r1", "2026-12-01T01:00:00.000Z", out=2)
    p = write(root, "p/s.jsonl", a, mtime=1_000_000)
    usagescan.scan_once(conn, str(root))
    # 같은 요청의 새 줄 — 시간 칸과 맥락 칸이 달라졌다
    p.write_text(a + line("r1", "2026-12-01T03:00:00.000Z", inp=150_000, out=9), encoding="utf-8")
    os.utime(p, (1_000_100, 1_000_100))
    usagescan.scan_once(conn, str(root))
    got = cells(conn)
    assert len(got) == 1 and got[0][0] == "2026-12-01T12" and got[0][3] == 1 and got[0][10] == 9
    assert conn.execute("SELECT n FROM file").fetchone()[0] == 1


def test_Pool_갈래도_같은_합(env, monkeypatch):
    root, conn = env
    for i in range(6):
        write(root, "p/s%d.jsonl" % i, line("r%d" % i, "2026-12-01T01:00:00.000Z", out=i + 1), mtime=1_000_000 + i)
    monkeypatch.setattr(usagescan, "POOL_MIN_BYTES", 0)
    got = usagescan.scan_once(conn, str(root), workers=2)
    assert got["read"] == 6 and sums(conn) == (6, 6, 0, 0, 0, 21)


def test_일꾼이_죽어도_시간_제한에서_멈추고_다음_회차가_잇는다(env, tmp_path, monkeypatch, capsys):
    """Pool 일꾼이 SIGKILL 로 죽으면 그 결과는 영영 안 온다 — 기다림에 시간 제한이 있어야 한다."""
    import multiprocessing
    import signal
    import time
    root, conn = env
    for i in range(12):
        write(root, "p/s%02d.jsonl" % i, line("r%d" % i, "2026-12-01T01:00:00.000Z", out=i + 1), mtime=1_000_000 + i)
    real = usagescan._work

    def killer(task):
        if task[0].endswith("s05.jsonl"):
            os.kill(os.getpid(), signal.SIGKILL)
        return real(task)
    killer.__module__, killer.__qualname__ = "usagescan", "_work"   # fork 일꾼이 같은 이름으로 찾게
    with monkeypatch.context() as mp:
        mp.setattr(usagescan, "_work", killer)
        mp.setattr(usagescan, "POOL_MIN_BYTES", 0)
        fork = multiprocessing.get_context("fork")
        mp.setattr(usagescan.multiprocessing, "get_context", lambda _n: fork)
        t0 = time.monotonic()
        got = usagescan.scan_once(conn, str(root), workers=2, max_sec=2)
        assert time.monotonic() - t0 < 15
        assert got["partial"] == 1 and got["read"] < 12
        assert "usagescan" in capsys.readouterr().err
    got = usagescan.scan_once(conn, str(root), workers=1)
    assert got["partial"] == 0
    fresh = usagescan.connect(str(tmp_path / "fresh.db"))
    usagescan.scan_once(fresh, str(root), workers=1)
    assert sums(conn) == sums(fresh) == (12, 12, 0, 0, 0, 78) and cells(conn) == cells(fresh)


def test_시간_제한을_넘으면_부분으로_멈추고_다음_회차가_잇는다(env):
    root, conn = env
    for i in range(4):
        write(root, "p/s%d.jsonl" % i, line("r%d" % i, "2026-12-01T01:00:00.000Z"), mtime=1_000_000 + i)
    got = usagescan.scan_once(conn, str(root), max_sec=-1)
    assert got["partial"] == 1 and got["read"] < 4
    got = usagescan.scan_once(conn, str(root))
    assert got["partial"] == 0 and sums(conn)[0] == 4


def test_옛_회차_합계_넣기(env):
    _, conn = env
    rows = [{"sid": "s1", "at": "2026-11-01T10:00:00", "model": "opus", "main_usd": 1.5, "sub_usd": 0.5,
             "main_tok": [1, 2, 3, 4], "sub_tok": [0, 0, 0, 0], "basis": "ccusage"}]
    assert usagescan.import_old(conn, rows) == 1
    rows[0]["main_usd"] = 2.0
    assert usagescan.import_old(conn, rows) == 1
    got = conn.execute("SELECT main_usd, main_tok FROM old").fetchall()
    assert len(got) == 1 and got[0][0] == 2.0 and json.loads(got[0][1]) == [1, 2, 3, 4]


def test_open_ro_는_없으면_None_이고_있으면_읽는다(tmp_path):
    assert usagescan.open_ro(str(tmp_path / "none.db")) is None
    p = str(tmp_path / "x.db")
    usagescan.connect(p).close()
    ro = usagescan.open_ro(p)
    assert ro.execute("SELECT v FROM meta WHERE k='schema'").fetchone()[0] == "1"
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("INSERT INTO meta VALUES ('a','b')")


def test_connect_기본_자리는_설정의_USAGE_DB_PATH(tmp_path, monkeypatch):
    import config
    target = tmp_path / "sub" / "usage.db"
    monkeypatch.setattr(config, "USAGE_DB_PATH", str(target))
    usagescan.connect().close()
    assert target.exists()


# ── 다른 PC 의 거울(이슈 #20676) ──────────────────────────

REL = "-home-a-proj/s1.jsonl"
THREE = (line("r1", "2026-12-01T01:00:00.000Z", inp=1) + line("r2", "2026-12-01T01:01:00.000Z", inp=10)
         + line("r3", "2026-12-01T01:02:00.000Z", inp=100))


@pytest.fixture
def far(tmp_path, monkeypatch):
    """이 PC 의 기록 뿌리와 다른 PC 의 거울 → `(이 PC, 거울 뿌리 만들기, conn)`."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))
    here = tmp_path / "projects"
    here.mkdir()
    monkeypatch.setattr(transcript, "projects_root", lambda: str(here))

    def mirrored(pc="w1"):
        d = tmp_path / "wd" / "mirror" / pc / "projects"
        d.mkdir(parents=True, exist_ok=True)
        return d

    return here, mirrored, usagescan.connect(str(tmp_path / "u.db"))


def inp(conn):
    return sums(conn)[:2]


def test_원본이_없어진_세션의_수는_더_짧은_거울이_갈아_끼우지_않는다(far):
    here, mirrored, conn = far
    p = write(here, REL, THREE)
    usagescan.scan_once(conn)
    p.unlink()
    write(mirrored(), REL, line("r1", "2026-12-01T01:00:00.000Z", inp=1))
    usagescan.scan_once(conn)
    usagescan.scan_once(conn)
    assert inp(conn) == (3, 111)


def far_rows(conn):
    return [r["pc"] for r in conn.execute("SELECT pc FROM far")]


def test_앞이_다른_거울은_옛_수를_두고_못_센_것만_더한다(far):
    here, mirrored, conn = far
    p = write(here, REL, THREE)
    usagescan.scan_once(conn)
    p.unlink()
    write(mirrored(), REL, "".join(line("x%d" % i, "2026-12-01T02:00:00.000Z", inp=7) for i in range(9))
          + line("r2", "2026-12-01T01:01:00.000Z", inp=10))           # 겹친 요청은 다시 안 센다
    usagescan.scan_once(conn)
    usagescan.scan_once(conn)
    assert inp(conn) == (12, 174) and far_rows(conn) == []


def test_이어진_거울은_늘어난_몫만_더하고_그_뒤에도_이_PC_의_것이다(far):
    here, mirrored, conn = far
    p = write(here, REL, THREE)
    usagescan.scan_once(conn)
    p.unlink()
    q = write(mirrored(), REL, THREE + line("r4", "2026-12-01T01:03:00.000Z", inp=1000))
    usagescan.scan_once(conn)
    assert inp(conn) == (4, 1111) and far_rows(conn) == []
    q.write_text("".join(line("x%d" % i, "2026-12-01T02:00:00.000Z", inp=7) for i in range(9)), encoding="utf-8")
    usagescan.scan_once(conn)
    assert inp(conn) == (13, 1174)


def test_그_PC_에서_센_것은_그_PC_가_고쳐_쓰면_다시_센다(far):
    here, mirrored, conn = far
    q = write(mirrored(), REL, THREE)
    usagescan.scan_once(conn)
    q.write_text("".join(line("x%d" % i, "2026-12-01T02:00:00.000Z", inp=7) for i in range(9)), encoding="utf-8")
    usagescan.scan_once(conn)
    assert inp(conn) == (9, 63)


def test_다시_받는_중인_짧은_거울은_수를_줄이지_않는다(far):
    here, mirrored, conn = far
    q = write(mirrored(), REL, THREE)
    usagescan.scan_once(conn)
    q.write_text(line("r1", "2026-12-01T01:00:00.000Z", inp=1), encoding="utf-8")
    usagescan.scan_once(conn)
    assert inp(conn) == (3, 111)


def test_다른_PC_에서_센_것은_또_다른_PC_의_다른_것이_갈아_끼우지_않는다(far):
    """앞이 다르면 못 센 것만 더하고, 그 뒤로 그 행은 방금 읽은 PC 의 것이다."""
    here, mirrored, conn = far
    q = write(mirrored("w1"), REL, THREE)
    usagescan.scan_once(conn)
    q.unlink()
    write(mirrored("w2"), REL, "".join(line("x%d" % i, "2026-12-01T02:00:00.000Z", inp=7) for i in range(9)))
    usagescan.scan_once(conn)
    assert inp(conn) == (12, 174) and far_rows(conn) == ["w2"]


def test_원본이_돌아오면_이_PC_의_것으로_센다(far):
    here, mirrored, conn = far
    q = write(mirrored(), REL, THREE)
    usagescan.scan_once(conn)
    q.unlink()
    p = write(here, REL, "".join(line("x%d" % i, "2026-12-01T02:00:00.000Z", inp=7) for i in range(9)))
    usagescan.scan_once(conn)
    assert inp(conn) == (9, 63) and far_rows(conn) == []
    p.unlink()
    write(mirrored(), REL, THREE)                   # 더 짧은 것은 안 읽는다
    usagescan.scan_once(conn)
    assert inp(conn) == (9, 63) and far_rows(conn) == []


def test_이어_읽은_PC_가_그_행의_PC_다(far):
    here, mirrored, conn = far
    q = write(mirrored("w1"), REL, THREE)
    usagescan.scan_once(conn)
    q.unlink()
    q = write(mirrored("w2"), REL, THREE + line("r4", "2026-12-01T01:03:00.000Z", inp=1000))
    usagescan.scan_once(conn)
    assert inp(conn) == (4, 1111) and far_rows(conn) == ["w2"]
    q.write_text("".join(line("x%d" % i, "2026-12-01T02:00:00.000Z", inp=7) for i in range(20)), encoding="utf-8")
    usagescan.scan_once(conn)
    assert inp(conn) == (20, 140)


def test_거울이_다_없어진_뒤_이_PC_가_다시_세면_옛_표시를_지운다(far, tmp_path):
    here, mirrored, conn = far
    write(mirrored(), REL, THREE)
    usagescan.scan_once(conn)
    shutil.rmtree(tmp_path / "wd" / "mirror")
    write(here, REL, "".join(line("x%d" % i, "2026-12-01T02:00:00.000Z", inp=7) for i in range(9)))
    usagescan.scan_once(conn)
    assert inp(conn) == (9, 63) and far_rows(conn) == []


def test_제_거울_loopback_은_훑지_않아_원본이_없어져도_그대로다(far):
    here, mirrored, conn = far
    p = write(here, REL, THREE)
    usagescan.scan_once(conn)
    p.unlink()
    write(mirrored("loopback"), REL, line("r1", "2026-12-01T01:00:00.000Z", inp=1))
    usagescan.scan_once(conn)
    assert inp(conn) == (3, 111)


def test_거울이_없으면_표가_늘지_않는다(far):
    here, _mirrored, conn = far
    write(here, REL, THREE)
    usagescan.scan_once(conn)
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='far'").fetchone()
