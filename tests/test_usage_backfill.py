"""`bin/usage-backfill` — 대화 기록이 지워진 옛 회차를 `old` 표에 한 번 채운다(이슈 #20436 판 2 작업 5).

가짜 색인 행(제공자 대역)만 쓴다. 진짜 mangru·`~/.agmon`·`~/.watchdog` 는 읽지 않는다."""
import fcntl
import importlib.machinery
import importlib.util
import os
import sqlite3

import pytest

import config
import tracker
import usagescan

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S1 = "11111111-aaaa-4bbb-8ccc-000000000001"
S2 = "22222222-aaaa-4bbb-8ccc-000000000002"
S3 = "33333333-aaaa-4bbb-8ccc-000000000003"
S4 = "44444444-aaaa-4bbb-8ccc-000000000004"
S5 = "55555555-aaaa-4bbb-8ccc-000000000005"


def _mod():
    p = os.path.join(HERE, "bin", "usage-backfill")
    spec = importlib.util.spec_from_loader(
        "usage_backfill", importlib.machinery.SourceFileLoader("usage_backfill", p))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def mrow(**kw):
    d = {"model": "claude-opus-5-5", "last_activity_at": "2026-10-12T00:30:00.000Z",
         "estimated_cost_usd": 1.5, "sub_cost_usd": 0.5, "cost_basis": "ccusage",
         "input_tokens": 10, "cache_creation_tokens": 20, "cache_read_tokens": 30, "output_tokens": 40,
         "sub_input_tokens": 1, "sub_cache_creation_tokens": 2, "sub_cache_read_tokens": 3, "sub_output_tokens": 4}
    d.update(kw)
    return d


@pytest.fixture
def world(tmp_path):
    """이슈 하나에 회차 다섯(S1~S4 와 sid 빈 수리 행). 쓰는 DB 는 루트 conftest 가 임시로 돌린다."""
    tdb = str(tmp_path / "tracker.db")
    c = tracker.connect(tdb)
    iid = tracker.create(c, "채우기", size="M")
    for sid, bg, created in ((S1, S1[:8], "2026-10-12T09:00:00"), (S2, S2[:8], "2026-10-13T09:00:00"),
                             (S3, S3[:8], "2026-10-14T09:00:00"), (S4, S4[:8], "2026-10-15T09:00:00"),
                             ("", "99999999", "2026-10-16T09:00:00")):
        c.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin, attached_at)"
                  " VALUES (?,?,?,?,?,?,?)", (iid, f"i{iid}", sid, created, bg, "launch", ""))
    c.commit()
    c.close()
    return tdb


def run(world, provider, *flags):
    m = _mod()
    asked = []

    def prov(sids):
        asked.append(list(sids))
        return provider(sids)
    rc = m.main(["--tracker", world, *flags], provider=prov)
    return rc, asked


def olds():
    c = sqlite3.connect(config.USAGE_DB_PATH)
    c.row_factory = sqlite3.Row
    try:
        return {r["sid"]: dict(r) for r in c.execute("SELECT * FROM old")}
    finally:
        c.close()


def test_채운다_끝난_시각은_한국_시간(world, capsys):
    prov = lambda sids: {S1: mrow(), S2: mrow(estimated_cost_usd=2.0)}  # noqa: E731
    rc, _ = run(world, prov)
    assert rc == 0
    rows = olds()
    assert set(rows) == {S1, S2}
    r = rows[S1]
    assert r["at"] == "2026-10-12T09:30:00"
    assert (r["main_usd"], r["sub_usd"], r["basis"], r["model"]) == (1.5, 0.5, "ccusage", "claude-opus-5-5")
    assert r["main_tok"] == "[10, 20, 30, 40]" and r["sub_tok"] == "[1, 2, 3, 4]"
    out = capsys.readouterr().out
    assert "물은 회차 5" in out and "채운 회차 2" in out and "색인에 행 없음 2" in out and "세션 id 없음 1" in out


def test_이미_센_세션은_안_묻는다(world):
    c = usagescan.connect()
    c.execute("INSERT INTO file(path, sid, role, role_v, size, mtime_ns, off, head) VALUES ('/x', ?, 'main', 1, 0, 0, 0, '')", (S1,))
    c.close()
    _, asked = run(world, lambda s: {})
    assert S1 not in asked[0] and S2 in asked[0]


def test_대화_기록이_아직_있는_세션은_안_묻는다(world, tmp_path):
    d = tmp_path / "projects" / "-x"
    d.mkdir(parents=True)
    (d / f"{S2}.jsonl").write_text("{}\n")
    _, asked = run(world, lambda s: {})
    assert S2 not in asked[0] and S1 in asked[0]


def test_두_번_돌려도_같다(world):
    prov = lambda sids: {S1: mrow(), S3: mrow(estimated_cost_usd=3.0)}  # noqa: E731
    run(world, prov)
    first = olds()
    run(world, prov)
    assert olds() == first and len(first) == 2


def test_토큰이_있는데_0달러거나_단가_모르면_None(world):
    prov = lambda sids: {  # noqa: E731
        S1: mrow(estimated_cost_usd=0, sub_cost_usd=0.5),
        S2: mrow(cost_unpriced_models=["claude-x"]),
        S3: mrow(estimated_cost_usd=0, input_tokens=0, cache_creation_tokens=0, cache_read_tokens=0, output_tokens=0,
                 sub_cost_usd=0, sub_input_tokens=0, sub_cache_creation_tokens=0, sub_cache_read_tokens=0,
                 sub_output_tokens=1)}
    run(world, prov)
    rows = olds()
    assert rows[S1]["main_usd"] is None and rows[S1]["sub_usd"] == 0.5
    assert rows[S2]["main_usd"] is None and rows[S2]["sub_usd"] is None
    assert rows[S3]["main_usd"] == 0 and rows[S3]["sub_usd"] is None


def test_하위_합_칸이_없으면_sub_usd_None(world):
    m = mrow()
    for k in [k for k in m if k.startswith("sub_")]:
        del m[k]
    run(world, lambda s: {S1: m})
    r = olds()[S1]
    assert r["sub_usd"] is None and r["sub_tok"] == "[0, 0, 0, 0]" and r["main_usd"] == 1.5


def test_토큰이_하나도_없으면_건너뛴다(world, capsys):
    z = mrow(estimated_cost_usd=0, sub_cost_usd=0, **{k: 0 for k in mrow() if k.endswith("_tokens")})
    run(world, lambda s: {S1: z})
    assert olds() == {}
    assert "토큰 없음 1" in capsys.readouterr().out


def test_마지막_활동이_없으면_회차_시작(world):
    run(world, lambda s: {S1: mrow(last_activity_at=None)})
    assert olds()[S1]["at"] == "2026-10-12T09:00:00"


def test_dry_run_은_안_쓴다(world, capsys):
    rc, _ = run(world, lambda s: {S1: mrow()}, "--dry-run")
    assert rc == 0 and not os.path.exists(config.USAGE_DB_PATH)
    out = capsys.readouterr().out
    assert "쓰지 않음" in out and "채운 회차 1" in out


def test_남이_잠금을_쥐면_한_줄_찍고_0(world, capsys):
    held = usagescan._try_lock()
    try:
        rc, asked = run(world, lambda s: {S1: mrow()})
    finally:
        fcntl.flock(held, fcntl.LOCK_UN)
        held.close()
    assert rc == 0 and asked == [] and not os.path.exists(config.USAGE_DB_PATH)
    assert "이미 도는 회차" in capsys.readouterr().out


def test_개인_묶음이_없으면_한_줄_찍고_0(world, capsys, monkeypatch):
    m = _mod()
    monkeypatch.setattr(m, "MANGRU", "")
    assert m.main(["--tracker", world]) == 0
    assert "mangru 가 없어" in capsys.readouterr().out
