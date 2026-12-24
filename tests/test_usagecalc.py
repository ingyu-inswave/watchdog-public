"""usagecalc — 센 토큰에 단가를 곱하고 이슈에 잇는 읽기 쪽(이슈 #20436 판 2 작업 4).

사용량 DB 와 이슈 DB 는 임시 것만 쓴다. 진짜 `~/.claude/projects` 와 `~/.watchdog` 는 읽지 않는다."""
import json
import math
import sqlite3

import pytest

import migrate
import plugin_registry
import sessionlist
import tracker
import usagecalc as uc
import usagerole
import usagescan

SINCE, UNTIL = "2026-12-01", "2026-12-15"
OPUS, SONNET, ODD = "claude-opus-5-5", "claude-sonnet-5-5", "gpt-9"
M = 1_000_000


@pytest.fixture
def u(tmp_path):
    c = usagescan.connect(str(tmp_path / "usage.db"))
    c.execute("INSERT INTO meta(k, v) VALUES ('scanned_at', '2026-12-14T23:50:00')")
    yield c
    c.close()


def sid_of(bg):
    return bg + "-1111-4222-8333-444444444444"


def use(u, bg, *, agent="", role=None, entry="cli", hour="2026-12-10T09", model=OPUS, effort="high", band=0, fast=0,
        n=1, inp=0, cw5=0, cw1h=0, cr=0, out=M):
    """한 파일(주 세션 또는 하위)에 칸 하나. 같은 파일이면 칸만 더한다. out 100만이면 opus 20달러, sonnet 10달러다."""
    path = f"p/{sid_of(bg)}" + (f"/subagents/{agent}" if agent else "") + ".jsonl"
    u.execute("INSERT OR IGNORE INTO file(path, sid, agent, role, role_v, entry, size, mtime_ns, off, head)"
              " VALUES (?,?,?,?,1,?,0,0,0,'')",
              (path, sid_of(bg), agent, role or (usagerole.IMPL if agent else usagerole.MAIN), entry))
    fid = u.execute("SELECT id FROM file WHERE path=?", (path,)).fetchone()[0]
    u.execute("INSERT INTO use VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
              (fid, hour, model, effort, band, fast, n, inp, cw5, cw1h, cr, out))


def sess(conn, iid, bg, created="2026-12-10T09:00:00", origin="launch", attached_at="", launch_by=""):
    conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, created, bg_id, origin, attached_at, launch_by)"
                 " VALUES (?,?,?,?,?,?,?,?)", (iid, f"i{iid}", sid_of(bg), created, bg, origin, attached_at, launch_by))
    conn.commit()


def batch(conn, bg, key="edge-push", at="2026-12-10T07:30:00"):
    conn.execute("INSERT OR IGNORE INTO batch_job(key, name, created, updated) VALUES (?,?,'','')", (key, key))
    jid = conn.execute("SELECT id FROM batch_job WHERE key=?", (key,)).fetchone()[0]
    conn.execute("INSERT INTO batch_run(job_id, at, detail) VALUES (?,?,?)", (jid, at, f"세션 {bg} 발사"))
    conn.commit()


def issue(conn, title, tags="", created="2026-11-01T09:00:00"):
    iid = tracker.create(conn, title, size="S", tags=tags)
    conn.execute("UPDATE issue SET created=? WHERE id=?", (created, iid))
    conn.commit()
    return iid


def got(u, conn, since=SINCE, until=UNTIL):
    cs = uc.cells(u, since, until)
    return cs, uc.owners(conn, cs)


# ── 칸과 단가 ────────────────────────────────────────────

def test_칸은_기간_안만_펴고_단가를_곱한다(u):
    use(u, "a0000001", hour="2026-11-30T23")
    use(u, "a0000001", hour="2026-12-01T00", inp=M, cw5=M, cw1h=M, cr=M, out=M, n=3)
    use(u, "a0000001", hour="2026-12-14T23", fast=1)
    use(u, "a0000001", hour="2026-12-15T00")
    first, second = sorted(uc.cells(u, SINCE, UNTIL), key=lambda c: c.hour)
    assert (first.hour, first.n, first.tok) == ("2026-12-01T00", 3, (3 * M, M, M))
    assert first.parts == pytest.approx((17.0, 0.2, 20.0)) and first.usd == pytest.approx(37.2)
    assert (first.sid, first.agent, first.role, first.family, first.effort) == (
        sid_of("a0000001"), "", "주 세션", "opus", "high")
    assert second.usd == pytest.approx(40.0)                       # 빠른 모드는 두 배


def test_기간_끝은_시간까지_받고_그_시간은_안_든다(u):
    for h in ("09", "10", "11"):
        use(u, "a0000001", hour="2026-12-10T" + h)
    assert [c.hour[-2:] for c in uc.cells(u, "2026-12-10T10:30:00", "2026-12-10T11:00:00")] == ["10"]


def test_맥락_10만을_넘은_haiku_는_비싼_단가다(u):
    use(u, "a0000001", model="claude-haiku-5-5", band=0)
    use(u, "a0000001", model="claude-haiku-5-5", band=1)
    low, high = sorted(uc.cells(u, SINCE, UNTIL), key=lambda c: c.band)
    assert high.usd == pytest.approx(low.usd * 5)


def test_effort_를_모르면_모름(u):
    use(u, "a0000001", effort="")
    assert uc.cells(u, SINCE, UNTIL)[0].effort == "모름"


# ── 합 ──────────────────────────────────────────────────

def test_단가_모르는_모델이_섞이면_아는_몫과_적어도(u):
    use(u, "a0000001", n=2)
    use(u, "a0000001", agent="x", model=ODD, inp=5, out=7, n=1)
    s = uc.add(uc.cells(u, SINCE, UNTIL))
    assert s.usd == pytest.approx(20.0) and s.at_least is True
    assert (s.unpriced_tok, tuple(s.unpriced_models)) == (12, (ODD,))
    assert (s.n, s.sessions, s.agents, s.tok) == (3, 1, 1, (5, 0, M + 7))


def test_모두_모르면_금액은_None(u):
    use(u, "a0000001", model=ODD)
    s = uc.add(uc.cells(u, SINCE, UNTIL))
    assert s.usd is None and s.parts is None and s.at_least is True


def test_빈_합은_0이고_못_센_회차가_있으면_적어도():
    s = uc.add([])
    assert (s.usd, s.at_least, s.missing) == (0.0, False, 0)
    s = uc.add([], missing=2)
    assert (s.usd, s.at_least, s.missing) == (None, True, 2)         # 센 것이 없는데 0 달러로 내지 않는다


# ── 옛 회차 ─────────────────────────────────────────────

def old_row(bg, at="2026-12-05T10:20:30", **kw):
    return dict(dict(sid=sid_of(bg), at=at, model=OPUS, main_usd=3.0, sub_usd=1.5, main_tok=[1, 2, 3, 4],
                     sub_tok=[0, 5, 6, 7], basis="mangru"), **kw)


def test_옛_행은_칸_둘로_펴고_역할과_effort_는_모름(u):
    usagescan.import_old(u, [old_row("b0000001"), old_row("b0000002", at="2026-11-30T10:00:00")])
    main, sub = uc.cells(u, SINCE, UNTIL)
    assert (main.usd, main.tok, sub.usd, sub.tok) == (3.0, (3, 3, 4), 1.5, (5, 6, 7))
    for c in (main, sub):
        assert (c.role, c.effort, c.band, c.old, c.parts, c.hour) == ("모름", "모름", None, True, None, "2026-12-05T10")
    s = uc.add([main, sub])
    assert (s.usd, s.at_least, s.sessions, s.agents) == (4.5, False, 1, 0)


def test_옛_행의_하위_금액을_모르면_0이_아니라_적어도(u):
    usagescan.import_old(u, [old_row("b0000001", sub_usd=None, sub_tok=[0, 0, 0, 0])])
    s = uc.add(uc.cells(u, SINCE, UNTIL))
    assert (s.usd, s.at_least, s.unpriced_tok) == (3.0, True, 0)


def test_대화_기록을_센_세션의_옛_행은_두_번_세지_않는다(u):
    use(u, "b0000001")
    usagescan.import_old(u, [old_row("b0000001")])
    assert [c.old for c in uc.cells(u, SINCE, UNTIL)] == [False]


# ── 이슈에 잇기 ─────────────────────────────────────────

def test_두_이슈에_걸린_세션은_먼저_붙은_하나에만(u, conn):
    a, b = issue(conn, "띄운 일", "repo:edge"), issue(conn, "붙인 일")
    sess(conn, b, "c0000001", origin="attach", attached_at="2026-12-10T10:00:00")
    sess(conn, a, "c0000001", launch_by="own")
    use(u, "c0000001")
    use(u, "c0000001", agent="x")                                   # 하위는 부모 이슈로
    cs, ow = got(u, conn)
    assert ow == {sid_of("c0000001"): uc.Owner(a, "띄운 일", "edge", "자동으로 이어짐", False)}
    assert [(x.iid, x.rounds, x.total.usd) for x in uc.issue_uses(cs, ow, [])] == [(a, 1, pytest.approx(40.0))]


def test_배치_덧붙임_행은_건너뛴다(u, conn):
    old, made = issue(conn, "전부터 있던 일"), issue(conn, "배치가 만든 일", created="2026-12-10T07:40:00")
    sess(conn, old, "c0000002", origin="commit", attached_at="2026-12-10T07:31:00")
    sess(conn, made, "c0000002", origin="commit", attached_at="2026-12-10T07:45:00")
    sess(conn, old, "c0000003", origin="commit", attached_at="2026-12-10T07:31:00")
    batch(conn, "c0000002")
    batch(conn, "c0000003")
    use(u, "c0000002")
    use(u, "c0000003")
    _cs, ow = got(u, conn)
    assert ow[sid_of("c0000002")].iid == made
    assert ow[sid_of("c0000003")] == uc.Owner(None, "", "이슈 없음", "예약 배치", False)


def test_한꺼번에_읽어도_주_이슈는_primary_issue_와_같다(u, conn):
    """owners 의 지름길(행이 한 이슈에만 걸린 세션은 DB 를 다시 안 묻는다)이 `primary_issue` 와 갈리지 않는다."""
    a, b = issue(conn, "하나"), issue(conn, "둘")
    late = issue(conn, "배치가 만든 일", created="2026-12-10T08:00:00")
    sess(conn, a, "d0000001")
    sess(conn, a, "d0000002", origin="attach", attached_at="2026-12-10T09:30:00")
    sess(conn, b, "d0000002", origin="commit", attached_at="2026-12-10T09:20:00")
    sess(conn, a, "d0000003", origin="commit", attached_at="1")
    sess(conn, late, "d0000003", origin="commit", attached_at="2")
    batch(conn, "d0000003")
    sess(conn, b, "d0000004", origin="commit")
    batch(conn, "d0000004", key="edge-push-repair")
    sess(conn, a, "d0000005", origin="commit")
    batch(conn, "d0000005")
    old, new = issue(conn, "옛 번호"), issue(conn, "새 번호")       # 팀으로 올려 봉한 번호
    sess(conn, old, "d0000006")
    sess(conn, new, "d0000006", origin="promote", attached_at="2026-12-10T14:00:00")
    conn.execute(migrate.MAP_SCHEMA)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, data, at) VALUES (?,?,?,'{}','')",
                 (migrate.SEAL_KIND, old, new))
    sess(conn, old, "d0000007")                                     # 새 번호에 행이 없으면 옛 번호 그대로
    idea = tracker.create(conn, "조각", kind="idea")
    sess(conn, idea, "d0000008")
    conn.commit()
    bgs = [f"d000000{i}" for i in range(1, 10)]
    for bg in bgs:
        use(u, bg)
    _cs, ow = got(u, conn)
    want = {bg: sessionlist.primary_issue(conn, bg) for bg in bgs}
    assert {bg: ow[sid_of(bg)].iid for bg in bgs} == want
    assert list(want.values()) == [a, b, late, b, None, new, old, None, None]


OLD_AT, NEW_AT = "2026-12-08T12:54:59", "2026-12-08T12:55:00"


@pytest.mark.parametrize("row,via,by_batch,want", [
    (dict(origin="repair"), "", False, "머지 수리와 배치"),
    (dict(origin="launch", launch_by="own"), "batch-issue-steward", False, "머지 수리와 배치"),
    (dict(origin="commit"), "", True, "머지 수리와 배치"),
    (dict(origin="launch", launch_by="answer"), "", False, "결정에 답해 이어짐"),
    (dict(origin="promote", launch_by="answer"), "", False, "결정에 답해 이어짐"),
    (dict(origin="launch", launch_by="event"), "", False, "세션이 연 이슈"),
    (dict(origin="launch", launch_by="own"), "", False, "자동으로 이어짐"),
    (dict(origin="launch", launch_by="date"), "", False, "자동으로 이어짐"),
    (dict(origin="launch", launch_by="queue"), "", False, "자동으로 이어짐"),
    (dict(origin="inherit", created=OLD_AT), "handoff-relay", False, "자동으로 이어짐"),
    (dict(origin="launch", created=OLD_AT), "", False, "모름"),
    (dict(origin="promote", created=OLD_AT), "", False, "모름"),
    (dict(origin="launch", created=NEW_AT), "", False, "사람이 띄움"),
    (dict(origin="promote", created=NEW_AT), "", False, "사람이 띄움"),
    (dict(origin="launch", launch_by="hand"), "", False, "사람이 띄움"),
    (dict(origin="attach", created=OLD_AT), "", False, "사람이 띄움"),
    (dict(origin="commit"), "", False, "사람이 띄움"),
    (None, "batch-x", False, "예약 배치"),
    (None, "", True, "예약 배치"),
    (None, "", False, "사람이 띄운 세션"),
])
def test_띄운_쪽(u, conn, row, via, by_batch, want):
    if row is not None:
        sess(conn, issue(conn, "일"), "e0000001", **row)
    if via:
        tracker.bg_launch_add(conn, "e0000001", via)
    if by_batch:
        batch(conn, "e0000001", key="edge-push-repair")
    use(u, "e0000001")
    _cs, ow = got(u, conn)
    assert ow[sid_of("e0000001")].who == want


def test_이슈_없는_sdk_cli_는_짧은_자동_호출(u, conn):
    use(u, "e0000001", entry="sdk-cli")
    _cs, ow = got(u, conn)
    assert ow[sid_of("e0000001")] == uc.Owner(None, "", "이슈 없음", "짧은 자동 호출", False)


def test_저장소_태그가_없으면_표시_없음(u, conn):
    sess(conn, issue(conn, "일", "급함"), "e0000001")
    sess(conn, issue(conn, "일", "repo:none"), "e0000002")
    use(u, "e0000001")
    use(u, "e0000002")
    _cs, ow = got(u, conn)
    assert [ow[sid_of(b)].repo for b in ("e0000001", "e0000002")] == ["저장소 표시 없음", "저장소 없음"]


# ── 이슈 합 ─────────────────────────────────────────────

def test_수리_몫은_따로_서고_회차에_안_든다(u, conn):
    a, b = issue(conn, "큰 일"), issue(conn, "작은 일")
    sess(conn, a, "f0000001")
    sess(conn, a, "f0000002", origin="inherit")
    sess(conn, a, "f0000003", origin="repair")
    sess(conn, b, "f0000004")
    for bg in ("f0000001", "f0000002", "f0000004"):
        use(u, bg)
    use(u, "f0000003", model=SONNET)
    use(u, "f0000005")                                              # 이슈 없는 세션은 이 목록에 안 든다
    cs, ow = got(u, conn)
    big, small = uc.issue_uses(cs, ow, [])
    assert (big.iid, big.rounds, small.iid) == (a, 2, b)
    assert (big.total.usd, big.rounds_sum.usd, big.repair_sum.usd) == pytest.approx((50.0, 40.0, 10.0))
    assert big.total.at_least is False and not big.rounds_sum.at_least and not big.repair_sum.at_least


def test_못_센_회차와_단가_모름은_그_이슈만_적어도(u, conn):
    a, b, c = issue(conn, "하나"), issue(conn, "둘"), issue(conn, "셋")
    for iid, bg in ((a, "f0000001"), (b, "f0000002")):
        sess(conn, iid, bg)
        use(u, bg)
    cs, ow = got(u, conn)
    miss = [uc.Missing(a, "f0000009", "2026-12-10T09:00:00", "셈 전"),
            uc.Missing(c, "f0000008", "2026-12-10T09:00:00", "이 PC 에 기록 없음")]
    by_iid = {x.iid: x for x in uc.issue_uses(cs, ow, miss)}
    assert [(by_iid[i].total.at_least, by_iid[i].total.missing) for i in (a, b, c)] == [(True, 1), (False, 0), (True, 1)]
    assert by_iid[c].rounds == 0                                    # 센 것이 하나도 없는 이슈도 빠지지 않는다
    assert by_iid[c].total.usd is None                              # 못 센 회차만 있는 이슈는 0 달러가 아니다
    assert by_iid[a].rounds_sum.at_least and by_iid[a].rounds_sum.missing == 1 and by_iid[a].repair_sum.missing == 0


def test_못_센_수리_회차는_수리_몫에_적어도가_선다(u, conn):
    a = issue(conn, "수리 못 셈")
    sess(conn, a, "f0000001")
    use(u, "f0000001")
    cs, ow = got(u, conn)
    miss = [uc.Missing(a, "f0000009", "2026-12-10T09:00:00", "셈 전", True)]
    x = uc.issue_uses(cs, ow, miss)[0]
    assert (x.rounds_sum.at_least, x.repair_sum.at_least, x.repair_sum.missing, x.total.missing) == (False, True, 1, 1)


def test_글에서_회차_몫과_수리_몫에도_이상이_붙는다(u, conn):
    a = issue(conn, "수리 못 셈")
    sess(conn, a, "f0000001")
    use(u, "f0000001")
    miss = [uc.Missing(a, "f0000009", "2026-12-10T09:00:00", "셈 전", True)]
    cs, ow = got(u, conn)
    x = uc._plain(uc.issue_uses(cs, ow, miss)[0])
    line = uc._issue_line(x)
    assert "회차 몫 환산 20.00달러," in line and "머지 수리 못 셌다" in line
    miss = [uc.Missing(a, "f0000009", "2026-12-10T09:00:00", "셈 전")]
    line = uc._issue_line(uc._plain(uc.issue_uses(cs, ow, miss)[0]))
    assert "회차 몫 환산 20.00달러 이상," in line and "머지 수리 환산 0.00달러)" in line


# ── 못 센 회차 ──────────────────────────────────────────

def test_못_센_회차_두_까닭(u, conn, tmp_path):
    a, b = issue(conn, "하나"), issue(conn, "둘")
    root = tmp_path / "projects"
    (root / "p").mkdir(parents=True)
    (root / "p" / (sid_of("a1000001") + ".jsonl")).write_text("{}\n")
    sess(conn, a, "a1000001")                                       # 기록은 있는데 아직 안 셌다
    sess(conn, a, "a1000002", created="2026-12-14T23:55:00")        # 마지막으로 센 뒤에 떴다
    sess(conn, a, "a1000003", origin="repair")                      # 기록이 없다
    sess(conn, b, "a1000003", origin="attach", attached_at="2026-12-10T10:00:00")
    sess(conn, a, "a1000004")                                       # 셌다
    use(u, "a1000004")
    sess(conn, a, "a1000005")                                       # 옛 합계가 있다
    usagescan.import_old(u, [old_row("a1000005")])
    sess(conn, a, "a1000006", created="2026-11-30T23:59:59")        # 기간 밖
    sess(conn, a, "a1000007", created="2026-12-15T00:00:00")
    rows = uc.missing(u, conn, SINCE, UNTIL, root=str(root))
    assert {m.bg: (m.iid, m.why) for m in rows} == {
        "a1000001": (a, "셈 전"), "a1000002": (a, "셈 전"), "a1000003": (a, "이 PC 에 기록 없음")}
    assert len(rows) == 3


def test_실제_금액_줄이_말하는_세션만_못_센_회차에서_뺀다(u, conn, tmp_path, monkeypatch, capsys):
    """API 모델로 띄운 세션은 Claude 기록이 없는 게 정상이다(이슈 #20686). 다만 부른 기록이 없어 실제 금액 줄에도 안 드는
    세션은 그대로 남긴다 — 두 자리에서 모두 사라지지 않게."""
    a = issue(conn, "하나")
    for bg in ("a1000001", "a1000002", "a1000003", "a1000004"):
        sess(conn, a, bg)
    for bg in ("a1000001", "a1000002", "a1000004"):
        tracker.bg_launch_add(conn, bg, driver="api")
    use(u, "a1000004")                                                 # 센 세션
    asked = []

    def told(conn, bgs):
        asked.append(sorted(bgs))
        return {"a1000001"}

    def left(*fns):
        monkeypatch.setitem(plugin_registry.FRAGMENTS, "usage.told", [("apirun", f) for f in fns])
        return sorted(m.bg for m in uc.missing(u, conn, SINCE, UNTIL, root=str(tmp_path)))

    every = ["a1000001", "a1000002", "a1000003"]
    assert left() == every
    assert left(told) == ["a1000002", "a1000003"]
    assert asked == [every]                                            # 못 센 것으로 고른 회차만 묻는다
    assert left(lambda **kw: "a1000001", lambda **kw: None, lambda **kw: 1 / 0) == every     # 집합이 아니거나 실패한 답은 버린다
    assert left(lambda **kw: "a1000001", told, lambda **kw: {"a1000003"}) == ["a1000002"]


# ── 축 ─────────────────────────────────────────────────

def test_어느_축으로_나눠도_합이_전체와_같다(u, conn):
    a, b = issue(conn, "하나", "repo:edge"), issue(conn, "둘")
    sess(conn, a, "a2000001", launch_by="answer")
    sess(conn, b, "a2000002", origin="repair")
    use(u, "a2000001", out=123_457, band=2)
    use(u, "a2000001", agent="x", role=usagerole.TASK_REVIEW, model=SONNET, effort="medium", out=77_777, cr=999)
    use(u, "a2000002", out=3_331, effort="", hour="2026-12-11T01", band=3)
    use(u, "a2000003", out=19, entry="sdk-cli", band=1)
    use(u, "a2000004", model=ODD, out=11)
    usagescan.import_old(u, [old_row("a2000005", main_usd=0.1, sub_usd=0.7)])
    cs, ow = got(u, conn)
    whole = uc.add(cs)
    keys = uc.axes(ow)
    assert set(keys) == {"역할", "모델", "effort", "저장소", "띄운 쪽", "맥락 길이", "날짜"}
    for name, key in keys.items():
        groups = uc.by(cs, key)
        assert all(isinstance(k, str) and k for k in groups), name
        sums = [uc.add(v) for v in groups.values()]
        assert math.fsum(s.usd or 0 for s in sums) == pytest.approx(whole.usd, abs=1e-9), name
        assert sum(s.n for s in sums) == whole.n and sum(s.unpriced_tok for s in sums) == whole.unpriced_tok
    assert "모름" in uc.by(cs, keys["맥락 길이"])


# ── 같은 일 비교 ────────────────────────────────────────

@pytest.mark.parametrize("count,few", [(19, True), (20, False)])
def test_스무_건_밑이면_적다(u, conn, count, few):
    for i in range(count):
        use(u, "a3000001", agent=f"x{i}", out=(i + 1) * 100_000, n=i + 1)
    cs, ow = got(u, conn)
    (unit,) = uc.same_work(cs, ow)
    assert (unit.role, unit.family, unit.effort, unit.count, unit.few) == ("구현", "opus", "high", count, few)
    assert unit.median == pytest.approx((count + 1) / 2 * 2.0) and unit.median_n == (count + 1) / 2
    assert unit.q1 < unit.median < unit.q3
    assert unit.total == pytest.approx(sum(range(1, count + 1)) * 2.0)


def test_같은_일의_한_건은_파일_하나다(u, conn):
    sess(conn, issue(conn, "일"), "a3000001")
    use(u, "a3000001", out=M)                                       # opus 20달러
    use(u, "a3000001", model=SONNET, effort="low", out=M)           # 같은 파일의 sonnet 10달러 — 금액 큰 쪽이 이름이다
    use(u, "a3000002")                                              # 이슈 없는 주 세션은 안 든다
    use(u, "a3000001", agent="x", model=ODD)                        # 단가 모름은 뺀다
    use(u, "a3000001", agent="y", role=usagerole.CHECK)
    use(u, "a3000001", agent="y", model=ODD, role=usagerole.CHECK)  # 일부만 아는 파일도 뺀다(값이 모자란다)
    usagescan.import_old(u, [old_row("a3000003")])
    cs, ow = got(u, conn)
    (unit,) = uc.same_work(cs, ow)
    assert (unit.role, unit.family, unit.effort, unit.count) == ("이슈 주 세션", "opus", "high", 1)
    assert (unit.median, unit.q1, unit.q3, unit.median_n) == pytest.approx((30.0, 30.0, 30.0, 2))


# ── 리포트와 명령 ───────────────────────────────────────

@pytest.fixture
def cli(u, conn, monkeypatch, tmp_path):
    monkeypatch.setattr(uc.config, "USAGE_DB_PATH", str(tmp_path / "usage.db"))
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "none"))
    a = issue(conn, "큰 일", "repo:edge")
    sess(conn, a, "a4000001")
    sess(conn, a, "a4000002")
    use(u, "a4000001", hour="2026-12-14T23")
    use(u, "a4000001", agent="x", hour="2026-12-14T23")
    use(u, "a4000003", hour="2026-12-14T23", entry="sdk-cli")
    return a


def test_명령은_글로_찍는다(cli, capsys):
    assert uc.main(["--since", "2026-12-01", "--until", "2026-12-15", "--issue", str(cli), "--issue", "999999"]) == 0
    out = capsys.readouterr().out
    for word in ("구독이라 실제 청구액이 아니다", "2026-12-14T23:50:00", "환산 60.00달러 이상", "환산 40.00달러 이상", "역할",
                 "띄운 쪽", "맥락 길이", "회차 몫", "머지 수리", "이슈 없이", "짧은 자동 호출", "못 센 회차 1", "이 PC 에 기록 없음",
                 "같은 일 비교", f"#{cli}", "#999999"):
        assert word in out, word
    assert all("환산" in ln for ln in out.splitlines() if "달러" in ln)


def test_json_은_글자와_수로만_낸다(cli, capsys):
    assert uc.main(["--since", "2026-12-01", "--until", "2026-12-15", "--issue", str(cli), "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["total"]["usd"] == pytest.approx(60.0) and d["total"]["missing"] == 1
    assert d["issues"][0]["iid"] == cli and d["issues"][0]["total"]["at_least"] is True
    assert d["picked"][0]["iid"] == cli


def test_끝_날짜는_안_들고_기본은_최근_7일(cli, capsys, monkeypatch):
    uc.main(["--until", "2026-12-14", "--json"])
    d = json.loads(capsys.readouterr().out)
    assert (d["since"], d["until"], d["total"]["usd"]) == ("2026-12-07T00", "2026-12-14T00", None)   # 센 것 없이 못 센 회차만
    monkeypatch.setattr(uc, "_today", lambda: uc.dt.date(2026, 12, 14))
    uc.main(["--json"])
    d = json.loads(capsys.readouterr().out)
    assert (d["since"], d["until"], d["total"]["usd"]) == ("2026-12-08T00", "2026-12-15T00", pytest.approx(60.0))


@pytest.mark.parametrize("argv", [["--since", "어제"], ["--issue", "x"], ["--nope"], ["--since"],
                                  ["--since", "2026-12-15", "--until", "2026-12-15"]])
def test_모르는_인자는_2(cli, argv, capsys):
    assert uc.main(argv) == 2


def test_사용량_DB_가_없으면_1(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(uc.config, "USAGE_DB_PATH", str(tmp_path / "none.db"))
    assert uc.main([]) == 1
    assert "아직 세지 않았다" in capsys.readouterr().out
    assert not (tmp_path / "none.db").exists()


def test_이슈_DB_가_없으면_1이고_만들지_않는다(cli, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "none-tracker.db"))
    assert uc.main([]) == 1
    assert "이슈 DB" in capsys.readouterr().err and not (tmp_path / "none-tracker.db").exists()


def test_이슈_DB_는_읽기_전용으로_연다(conn):
    c = uc._open_tracker()
    with pytest.raises(sqlite3.OperationalError):
        c.execute("DELETE FROM issue")
    c.close()


# ── 세션 거르개 ──────────────────────────────────────────

def test_세션을_주면_그_세션의_칸만_편다(u):
    use(u, "a0000001")
    use(u, "a0000001", agent="x")
    use(u, "a0000002")
    usagescan.import_old(u, [old_row("b0000001"), old_row("b0000002")])
    both = {sid_of("a0000001"), sid_of("b0000001")}
    got_cells = uc.cells(u, SINCE, UNTIL, sids=both)
    assert {c.sid for c in got_cells} == both and len(got_cells) == 4         # 주·하위·옛 주·옛 하위
    assert uc.cells(u, SINCE, UNTIL, sids=[]) == []
    assert len(uc.cells(u, SINCE, UNTIL)) == 7


def test_센_때를_읽는다(u):
    assert uc.scanned_at(u) == "2026-12-14T23:50:00"


def test_칸의_raw_는_토큰_넷_캐시_쓰기는_5분과_1시간의_합(u):
    use(u, "a0000001", inp=1, cw5=2, cw1h=3, cr=4, out=5)
    (c,) = uc.cells(u, SINCE, UNTIL)
    assert c.raw == (1, 5, 4, 5)


def test_옛_행의_raw_는_옛_합계_넷_그대로(u):
    usagescan.import_old(u, [old_row("b0000001")])
    main, sub = uc.cells(u, SINCE, UNTIL)
    assert main.raw == (1, 2, 3, 4) and sub.raw == (0, 5, 6, 7)
