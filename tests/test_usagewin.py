"""usagewin — 화면이 읽는 셈(이슈 #20436 판 3 작업 2).

기간·견주기·계정 몫·회차 목록·캐시를 잰다. 사용량 DB 와 이슈 DB 는 임시 것만 쓰고 진짜 `~/.watchdog` 는 읽지 않는다.
가짜 DB 를 짓는 도우미는 `test_usagecalc` 의 것을 그대로 쓴다."""
import datetime as dt
import os
import sqlite3
import threading

import pytest

import acctroom
import config
import tracker
import usagecalc
import usagescan
import usagewin
from test_usagecalc import (M, ODD, OPUS, SONNET, batch, issue, old_row, sess, sid_of, u, use)  # noqa: F401 — 가짜 DB 도우미 재사용

KST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime(2026, 12, 15, 17, 26)
H = dt.timedelta(hours=1)


def epoch(when):
    return when.replace(tzinfo=KST).timestamp()


@pytest.fixture(autouse=True)
def _fresh_cache():
    usagewin.clear_cache()
    yield
    usagewin.clear_cache()


@pytest.fixture
def book(u, conn):
    return usagewin.Book(u, conn, NOW)


def make_issue(conn, bg, title="일", **kw):
    iid = issue(conn, title, "repo:claude")
    sess(conn, iid, bg, **kw)
    return iid


# ── 기간 ───────────────────────────────────────────────

def test_기간은_오늘을_넣은_N일의_0시부터_지금_시각_칸까지(book):
    since, until, before_since, before_until = usagewin.window(NOW, 7)
    assert (since, until) == ("2026-12-09T00", "2026-12-15T18")
    assert (before_since, before_until) == ("2026-12-02T00", "2026-12-08T18")


def test_0시_직후와_23시대의_경계():
    assert usagewin.window(dt.datetime(2026, 12, 15, 0, 5), 7)[:2] == ("2026-12-09T00", "2026-12-15T01")
    assert usagewin.window(dt.datetime(2026, 12, 15, 23, 59), 7)[:2] == ("2026-12-09T00", "2026-12-16T00")
    assert usagewin.window(dt.datetime(2026, 12, 31, 23, 10), 14)[:2] == ("2026-12-18T00", "2027-01-01T00")


def test_앞_기간은_똑같이_N일_앞이다():
    since, until, before_since, before_until = usagewin.window(NOW, 30)
    start = dt.datetime.fromisoformat(since + ":00")
    assert before_since == (start - dt.timedelta(days=30)).strftime("%Y-%m-%dT%H")
    assert before_until == (dt.datetime.fromisoformat(until + ":00") - dt.timedelta(days=30)).strftime("%Y-%m-%dT%H")


def test_처음부터는_앞_기간이_없다():
    since, until, before_since, before_until = usagewin.window(NOW, None)
    assert (since, until) == (usagewin.EVER, "2026-12-15T18")
    assert (before_since, before_until) == (None, None)


# ── 책 열기 ─────────────────────────────────────────────

def test_한_번도_안_모았으면_None(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "USAGE_DB_PATH", str(tmp_path / "none.db"))
    assert usagewin.open_book(NOW) is None


def test_이슈_DB_를_못_열면_sqlite_오류(u, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "USAGE_DB_PATH", str(u.execute("PRAGMA database_list").fetchone()[2]))
    monkeypatch.setattr(usagewin.tracker, "DB_PATH", str(tmp_path / "no-tracker.db"))
    with pytest.raises(sqlite3.Error):
        usagewin.open_book(NOW)


def test_열어서_읽고_with_를_나가면_닫힌다(u, conn, monkeypatch):
    monkeypatch.setattr(config, "USAGE_DB_PATH", u.execute("PRAGMA database_list").fetchone()[2])
    use(u, "a0000001", hour="2026-12-14T09")
    sess(conn, issue(conn, "일", "repo:claude"), "a0000001")
    with usagewin.open_book(NOW) as opened:
        assert opened.win(*usagewin.window(NOW, 7)[:2]).usd == pytest.approx(20.0)
    with pytest.raises(sqlite3.ProgrammingError):
        opened.usage.execute("SELECT 1")


def test_모으는_도중에도_읽는다(u, conn, monkeypatch):
    """모으기가 쓰기 트랜잭션을 연 채여도 화면은 잠금 없이 읽는다(WAL)."""
    path = u.execute("PRAGMA database_list").fetchone()[2]
    monkeypatch.setattr(config, "USAGE_DB_PATH", path)
    use(u, "a0000001", hour="2026-12-14T09")
    sess(conn, issue(conn, "일", "repo:claude"), "a0000001")
    writer = usagescan.connect(path)
    try:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("INSERT INTO meta(k, v) VALUES ('errors', '9') ON CONFLICT(k) DO UPDATE SET v = excluded.v")
        with usagewin.open_book(NOW) as opened:
            assert opened.win(*usagewin.window(NOW, 7)[:2]).usd == pytest.approx(20.0)
    finally:
        writer.execute("ROLLBACK")
        writer.close()


# ── 한 기간의 수 ─────────────────────────────────────────

def test_이슈_합과_이슈_없이_합이_전체와_같다(book, u, conn):
    a = make_issue(conn, "b0000001", "큰 일")
    use(u, "b0000001", hour="2026-12-14T09")
    use(u, "b0000001", agent="x", hour="2026-12-14T10", model=SONNET)
    use(u, "b0000002", hour="2026-12-14T09", entry="sdk-cli", n=3)
    win = book.win("2026-12-09T00", "2026-12-15T18")
    assert win.usd == pytest.approx(50.0)
    assert [x.iid for x in win.uses] == [a]
    assert win.uses[0].title == "큰 일"
    assert sum(c.usd for c in win.none) == pytest.approx(20.0)
    assert win.rounds == 1
    assert win.cut is False
    assert win.sum.agents == 1


def test_모르는_모델만_쓴_기간은_금액이_None_이고_이상이_선다(book, u, conn):
    make_issue(conn, "b0000001")
    use(u, "b0000001", hour="2026-12-14T09", model=ODD)
    win = book.win("2026-12-09T00", "2026-12-15T18")
    assert win.sum.usd is None and win.usd == 0 and win.cut is True


def test_빈_기간(book):
    win = book.win("2026-12-09T00", "2026-12-15T18")
    assert (win.usd, win.rounds, win.uses, win.none, win.cut, win.lossy()) == (0, 0, [], [], False, False)
    assert win.normal() is None


@pytest.mark.parametrize("counted, lost, lossy", [(9, 1, False), (8, 1, True), (90, 10, False), (89, 11, True), (0, 0, False)])
def test_못_센_회차가_10퍼센트를_넘으면_견주지_않는다(book, u, conn, counted, lost, lossy):
    iid = issue(conn, "일", "repo:claude")
    for i in range(counted):
        bg = f"c{i:07d}"
        sess(conn, iid, bg)
        use(u, bg, hour="2026-12-14T09")
    for i in range(lost):
        sess(conn, iid, f"d{i:07d}")                                  # 기록도 옛 합계도 없다
    win = book.win("2026-12-09T00", "2026-12-15T18")
    assert len(win.missing) == lost and win.rounds == counted
    assert win.lossy() is lossy


def fill(u, conn, count, *, big=0):
    """이슈 count 개, 이슈마다 한 회차. 이슈 k 의 회차 값은 k+1 곱하기 20달러."""
    for k in range(count):
        bg = f"e{k:07d}"
        make_issue(conn, bg, f"일 {k}")
        use(u, bg, hour="2026-12-14T09", out=M * (k + 1))


@pytest.mark.parametrize("count, shown", [(19, False), (20, True), (21, True)])
def test_보통_이슈는_스무_개부터(book, u, conn, count, shown):
    fill(u, conn, count)
    normal = book.win("2026-12-09T00", "2026-12-15T18").normal()
    assert (normal is not None) is shown


def test_보통_이슈는_다_센_이슈의_중앙값이고_못_센_이슈는_뺀다(book, u, conn):
    fill(u, conn, 20)                                                   # 20, 40, … 400 달러 → 중앙값 210
    iid = issue(conn, "단가 모름", "repo:claude")
    sess(conn, iid, "f0000001")
    use(u, "f0000001", hour="2026-12-14T09", model=ODD)
    normal = book.win("2026-12-09T00", "2026-12-15T18").normal()
    assert normal["n"] == 20 and normal["rounds"] == 1
    assert normal["usd"] == pytest.approx(210.0) and normal["per"] == pytest.approx(210.0)


def test_축은_이슈_없이_도_띄운_쪽으로_가른다(book, u, conn):
    make_issue(conn, "b0000001")
    use(u, "b0000001", hour="2026-12-14T09")
    use(u, "b0000002", hour="2026-12-14T09", entry="sdk-cli")
    batch(conn, "b0000003")
    use(u, "b0000003", hour="2026-12-14T09")
    use(u, "b0000004", hour="2026-12-14T09")
    win = book.win("2026-12-09T00", "2026-12-15T18")
    key = win.axis("누구 몫")
    assert {key(c) for c in win.cells} == {"주 세션"}
    key = win.axis("띄운 쪽")
    assert sorted(key(c) for c in win.none) == ["이슈 없이 · 사람이 띄운 세션", "이슈 없이 · 예약 배치", "이슈 없이 · 짧은 자동 호출"]
    assert win.axis("날짜")(win.cells[0]) == "2026-12-14"
    assert {win.axis("저장소")(c) for c in win.none} == {"이슈 없이"}


# ── 견주기 ──────────────────────────────────────────────

def two_periods(u, conn, before, now_):
    """앞 기간(12-02~08)과 이번 기간(12-09~15)에 이슈마다 (회차 수, 한 회차 요청 out 배수)를 만든다."""
    n = 0
    for hour, plan in (("2026-12-04T09", before), ("2026-12-12T09", now_)):
        for rounds, scale in plan:
            iid = issue(conn, f"일 {n}", "repo:claude")
            for r in range(rounds):
                bg = f"{n:03d}{r:05d}"
                sess(conn, iid, bg, created=hour + ":00:00")
                use(u, bg, hour=hour, out=M * scale)
            n += 1


def test_늘고_준_몫의_넷을_더하면_차이와_같다(book, u, conn):
    two_periods(u, conn, before=[(2, 1), (4, 1)], now_=[(3, 2), (5, 1), (1, 3)])
    this = book.win("2026-12-09T00", "2026-12-16T00")
    before = book.win("2026-12-02T00", "2026-12-09T00")
    parts = usagewin.change(before, this)
    assert [p[0] for p in parts] == ["n", "r", "v", "o"]
    assert sum(p[3] for p in parts) == pytest.approx(this.usd - before.usd)
    n, r, v, o = parts
    assert (n[1], n[2]) == (2, 3) and r[1] == pytest.approx(3.0) and r[2] == pytest.approx(3.0)
    assert v[1] == pytest.approx(20.0) and v[2] == pytest.approx(280.0 / 9)
    assert n[3] == pytest.approx(60.0) and r[3] == pytest.approx(0.0) and v[3] == pytest.approx(100.0) and o[3] == pytest.approx(0.0)


def test_회차_밖_몫도_넷_안에_든다(book, u, conn):
    two_periods(u, conn, before=[(2, 1)], now_=[(2, 1)])
    use(u, "z0000001", hour="2026-12-12T09", entry="sdk-cli")           # 이슈 없는 몫이 늘었다
    this = book.win("2026-12-09T00", "2026-12-16T00")
    before = book.win("2026-12-02T00", "2026-12-09T00")
    parts = usagewin.change(before, this)
    assert parts[3][3] == pytest.approx(20.0)
    assert sum(p[3] for p in parts) == pytest.approx(this.usd - before.usd)


def test_앞_기간에_센_회차가_없으면_견주지_않는다(book, u, conn):
    two_periods(u, conn, before=[], now_=[(2, 1)])
    this = book.win("2026-12-09T00", "2026-12-16T00")
    before = book.win("2026-12-02T00", "2026-12-09T00")
    assert usagewin.change(before, this) is None
    assert usagewin.change(this, before) is None


# ── 이슈 하나만 ──────────────────────────────────────────

def test_이슈_거르개의_합은_전체에서_그_이슈의_합과_같다(book, u, conn):
    a = make_issue(conn, "b0000001", "가")
    sess(conn, a, "b0000002", origin="repair")
    b = make_issue(conn, "b0000003", "나")
    sess(conn, a, "b0000009")                                           # 기록 없는 회차 — 못 센 몫
    use(u, "b0000001", hour="2026-12-10T09")
    use(u, "b0000001", agent="x", hour="2026-12-10T09", model=SONNET)
    use(u, "b0000002", hour="2026-12-11T09", model=SONNET)
    use(u, "b0000003", hour="2026-12-11T09")
    use(u, "b0000004", hour="2026-12-11T09")                            # 이슈 없는 세션
    whole = book.win("2026-12-01T00", "2026-12-16T00")
    only = book.win("2026-12-01T00", "2026-12-16T00", iid=a)
    want = next(x for x in whole.uses if x.iid == a)
    assert [x.iid for x in only.uses] == [a]
    assert only.sum.usd == pytest.approx(want.total.usd) and only.sum.missing == want.total.missing == 1
    assert only.uses[0].rounds_sum.usd == pytest.approx(want.rounds_sum.usd)
    assert only.uses[0].repair_sum.usd == pytest.approx(want.repair_sum.usd)
    assert only.none == [] and only.rounds == want.rounds
    assert len(only.missing) == 1 and only.missing[0].iid == a
    assert b not in {x.iid for x in only.uses}


def test_처음부터의_합은_기간_밖의_옛_칸도_든다(book, u, conn):
    a = make_issue(conn, "b0000001")
    use(u, "b0000001", hour="2026-10-01T09")
    use(u, "b0000001", hour="2026-12-14T09")
    assert book.win("2026-12-09T00", "2026-12-15T18", iid=a).usd == pytest.approx(20.0)
    assert book.win(usagewin.EVER, "2026-12-15T18", iid=a).usd == pytest.approx(40.0)


def test_다른_이슈가_주_이슈인_세션은_거르개에_안_든다(book, u, conn):
    a = make_issue(conn, "b0000001", "가")
    b = issue(conn, "나", "repo:claude")
    sess(conn, b, "b0000001", origin="attach", attached_at="2026-12-10T10:00:00")
    use(u, "b0000001", hour="2026-12-12T09")
    assert book.win("2026-12-01T00", "2026-12-16T00", iid=b).usd == 0
    assert book.win("2026-12-01T00", "2026-12-16T00", iid=a).usd == pytest.approx(20.0)


# ── report 와 같은 수 ────────────────────────────────────

def test_큰_수는_usagecalc_report_와_같다(book, u, conn):
    make_issue(conn, "b0000001", "가")
    sess(conn, issue(conn, "나", "repo:claude"), "b0000002", origin="repair")
    sess(conn, issue(conn, "다", "repo:claude"), "b0000005")            # 못 센 회차
    use(u, "b0000001", hour="2026-12-10T09")
    use(u, "b0000001", agent="x", hour="2026-12-10T09", model=ODD, inp=5, out=7)
    use(u, "b0000002", hour="2026-12-11T09")
    use(u, "b0000003", hour="2026-12-11T09", entry="sdk-cli")
    usagescan.import_old(u, [old_row("b0000004", at="2026-12-12T10:00:00")])
    win = book.win("2026-12-09T00", "2026-12-16T00")
    ref = usagecalc.report(u, conn, "2026-12-09T00", "2026-12-16T00")
    assert win.sum.usd == pytest.approx(ref["total"]["usd"])
    assert win.sum.at_least is ref["total"]["at_least"] and win.sum.missing == ref["total"]["missing"]
    assert [x.iid for x in win.uses] == [x["iid"] for x in ref["issues"]]
    assert [x.total.usd for x in win.uses] == pytest.approx([x["total"]["usd"] for x in ref["issues"]])
    assert win.sum.tok == tuple(ref["total"]["tok"])


# ── 캐시 ─────────────────────────────────────────────────

def test_같은_기간은_캐시에서_나오고_새로_센_뒤에는_새로_센다(book, u, conn):
    use(u, "b0000001", hour="2026-12-14T09")
    first = book.win("2026-12-09T00", "2026-12-15T18")
    assert book.win("2026-12-09T00", "2026-12-15T18") is first
    assert usagewin.Book(u, conn, NOW).win("2026-12-09T00", "2026-12-15T18") is first      # 책을 새로 열어도 같다
    use(u, "b0000001", hour="2026-12-14T10")
    u.execute("INSERT INTO meta(k, v) VALUES ('scanned_at', '2026-12-15T00:50:00') ON CONFLICT(k) DO UPDATE SET v = excluded.v")
    again = book.win("2026-12-09T00", "2026-12-15T18")
    assert again is not first and again.usd == pytest.approx(40.0)


def test_이슈_거르개와_이슈_없는_것은_다른_열쇠다(book, u, conn):
    a = make_issue(conn, "b0000001")
    use(u, "b0000001", hour="2026-12-14T09")
    assert book.win("2026-12-01T00", "2026-12-16T00") is not book.win("2026-12-01T00", "2026-12-16T00", iid=a)


def test_이슈_DB_쪽_변화는_60초_칸이_바뀌면_다시_센다(book, u, conn, monkeypatch):
    minute = [100]
    monkeypatch.setattr(usagewin, "_minute", lambda: minute[0])
    use(u, "b0000001", hour="2026-12-14T09")
    first = book.win("2026-12-09T00", "2026-12-15T18")
    assert first.uses == []
    sess(conn, issue(conn, "일", "repo:claude"), "b0000001")
    assert book.win("2026-12-09T00", "2026-12-15T18") is first          # 같은 칸 안
    minute[0] += 1
    assert [x.title for x in book.win("2026-12-09T00", "2026-12-15T18").uses] == ["일"]


def test_다른_DB_는_열쇠가_다르다(u, conn, tmp_path):
    other = usagescan.connect(str(tmp_path / "other.db"))
    other.execute("INSERT INTO meta(k, v) VALUES ('scanned_at', '2026-12-14T23:50:00')")
    use(u, "b0000001", hour="2026-12-14T09")
    a = usagewin.Book(u, conn, NOW).win("2026-12-09T00", "2026-12-15T18")
    b = usagewin.Book(other, conn, NOW).win("2026-12-09T00", "2026-12-15T18")
    other.close()
    assert a.usd == pytest.approx(20.0) and b.usd == 0


def test_캐시는_열둘만_두고_오래된_것부터_버린다(book, u):
    use(u, "b0000001", hour="2026-12-14T09")
    wins = [book.win(f"2026-12-{d:02d}T00", "2026-12-15T18") for d in range(1, 14)]      # 13개
    assert len(usagewin._CACHE) == usagewin.CACHE_MAX == 12
    assert book.win("2026-12-13T00", "2026-12-15T18") is wins[-1]
    assert book.win("2026-12-01T00", "2026-12-15T18") is not wins[0]


def test_여러_스레드가_함께_불러도_안전하다(u, conn, tmp_path, monkeypatch):
    path = u.execute("PRAGMA database_list").fetchone()[2]
    monkeypatch.setattr(config, "USAGE_DB_PATH", path)
    for k in range(5):
        make_issue(conn, f"b000000{k}", f"일 {k}")
        use(u, f"b000000{k}", hour="2026-12-14T09")
    results, errors = [], []

    def work(days):
        try:
            with usagewin.open_book(NOW) as opened:
                for _ in range(5):
                    results.append(opened.win(*usagewin.window(NOW, days)[:2]).usd)
        except Exception as e:  # noqa: BLE001 — 스레드 안 실패를 모아 한꺼번에 보인다
            errors.append(e)

    threads = [threading.Thread(target=work, args=(d,)) for d in (7, 14, 30, 7, 14, 30, 7, 14)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and len(results) == 40
    assert results == pytest.approx([100.0] * 40)
    assert len(usagewin._CACHE) <= usagewin.CACHE_MAX


# ── 계정 몫 ──────────────────────────────────────────────

def publish(rows, *, ts=None, switched_at=0):
    ts = epoch(NOW) - 60 if ts is None else ts
    acctroom.publish(rows, now=ts, switch_pct=95, next_name="", switched_at=switched_at)
    return ts


def acct(name, pct, reset, *, active=False):
    return {"name": name, "weekly_pct": pct, "resets_at": reset, "active": active}


def log(monkeypatch, entries):
    monkeypatch.setattr(acctroom, "switches", lambda: entries)


def at(text):
    return dt.datetime.fromisoformat(text)


def test_스냅숏이_없으면_None(book):
    assert book.accounts() is None


def test_스냅숏이_낡았으면_몇_분_낡았는지만(book, monkeypatch):
    log(monkeypatch, [])
    publish([acct("a", 10, "2026-12-18T00:00:00+09:00", active=True)], ts=epoch(NOW) - 3600)
    assert book.accounts() == {"stale": 60}
    publish([acct("a", 10, "2026-12-18T00:00:00+09:00", active=True)], ts=epoch(NOW) - acctroom.STALE_S + 10)
    assert "rows" in book.accounts()


def test_꼴이_깨진_스냅숏은_없는_것이다(book):
    with open(config.ACCT_ROOM_PATH, "w") as f:
        f.write("{깨짐")
    assert book.accounts() is None


def test_계정_몫은_시간_칸마다_더_오래_쥔_계정에_준다(book, u, conn, monkeypatch):
    first = make_issue(conn, "b0000001", "가")
    second = make_issue(conn, "b0000002", "나")
    use(u, "b0000001", hour="2026-12-11T09")                          # b 가 쥐고 있었다
    use(u, "b0000001", hour="2026-12-13T09")                          # a 가 쥐었다
    use(u, "b0000002", hour="2026-12-15T09", model=SONNET)
    use(u, "b0000009", hour="2026-12-15T10", entry="sdk-cli")         # 이슈 없는 몫도 계정 몫이다
    log(monkeypatch, [(at("2026-12-10T00:00:00"), "b"), (at("2026-12-12T10:00:00"), "a")])
    publish([acct("a", 40, "2026-12-18T00:00:00+09:00", active=True), acct("b", 100, "2026-12-17T00:00:00+09:00")])
    got = book.accounts()
    rows = {r["name"]: r for r in got["rows"]}
    assert [r["name"] for r in got["rows"]] == ["a", "b"]             # 활성이 먼저
    assert rows["a"]["usd"] == pytest.approx(20.0 + 10.0 + 20.0)
    assert rows["b"]["usd"] == pytest.approx(20.0)
    assert rows["a"]["top"] == [(first, pytest.approx(20.0)), (second, pytest.approx(10.0))]   # 이슈 없는 몫은 안 든다
    assert rows["a"]["blind"] is False and rows["b"]["blind"] is False
    assert rows["a"]["reset"] == at("2026-12-18T00:00:00") and rows["a"]["any"] is True


def test_창_중간에_바뀌면_시간_칸마다_따로_본다(book, u, conn, monkeypatch):
    make_issue(conn, "b0000001")
    use(u, "b0000001", hour="2026-12-12T09")                          # 9시 칸은 a 가 40분, b 가 20분
    log(monkeypatch, [(at("2026-12-10T00:00:00"), "b"), (at("2026-12-12T09:20:00"), "a")])
    publish([acct("a", 10, "2026-12-18T00:00:00+09:00", active=True), acct("b", 10, "2026-12-17T00:00:00+09:00")])
    rows = {r["name"]: r for r in book.accounts()["rows"]}
    assert (rows["a"]["usd"], rows["b"]["usd"]) == (pytest.approx(20.0), 0)


def test_첫_기록_앞의_칸은_아무도_안_가진다_모름(book, u, conn, monkeypatch):
    make_issue(conn, "b0000001")
    use(u, "b0000001", hour="2026-12-11T09")                          # 기록은 12-12 부터다
    use(u, "b0000001", hour="2026-12-13T09")
    log(monkeypatch, [(at("2026-12-12T00:00:00"), "a")])
    publish([acct("a", 10, "2026-12-18T00:00:00+09:00", active=True)])
    row = book.accounts()["rows"][0]
    assert row["usd"] == pytest.approx(20.0) and row["blind"] is True and row["known"] == at("2026-12-12T00:00:00")


def test_전환_기록이_없으면_스냅숏의_바꾼_때_하나로_시작한다(book, u, conn, monkeypatch):
    make_issue(conn, "b0000001")
    use(u, "b0000001", hour="2026-12-11T09")
    use(u, "b0000001", hour="2026-12-14T09")
    log(monkeypatch, [])
    publish([acct("a", 10, "2026-12-18T00:00:00+09:00", active=True)], switched_at=int(epoch(at("2026-12-13T00:00:00"))))
    row = book.accounts()["rows"][0]
    assert row["usd"] == pytest.approx(20.0) and row["blind"] is True and row["known"] == at("2026-12-13T00:00:00")


def test_기록도_바꾼_때도_없으면_아무_몫도_못_준다(book, u, conn, monkeypatch):
    make_issue(conn, "b0000001")
    use(u, "b0000001", hour="2026-12-14T09")
    log(monkeypatch, [])
    publish([acct("a", 10, "2026-12-18T00:00:00+09:00", active=True)])
    row = book.accounts()["rows"][0]
    assert row["usd"] == 0 and row["any"] is False and row["blind"] is True and row["known"] is None


def test_마지막_전환_뒤는_지금_시각_칸_끝까지로_본다(book, u, conn, monkeypatch):
    make_issue(conn, "b0000001")
    use(u, "b0000001", hour="2026-12-15T16")                          # 전환(16:50) 뒤 10분뿐이라 누구 몫인지 모른다
    use(u, "b0000001", hour="2026-12-15T17")                          # 지금 시각 칸 — 17시 26분 지금, 칸 끝까지 a 가 쥔다
    log(monkeypatch, [(at("2026-12-15T16:50:00"), "a")])
    publish([acct("a", 10, "2026-12-18T00:00:00+09:00", active=True)])
    row = book.accounts()["rows"][0]
    assert row["usd"] == pytest.approx(20.0) and row["blind"] is True


def test_퍼센트나_풀리는_때를_모르는_계정도_줄은_선다(book, u, conn, monkeypatch):
    make_issue(conn, "b0000001")
    use(u, "b0000001", hour="2026-12-14T09")
    log(monkeypatch, [(at("2026-12-01T00:00:00"), "a")])
    publish([acct("a", 10, "2026-12-18T00:00:00+09:00", active=True), acct("nopct", None, "2026-12-18T00:00:00+09:00"),
             acct("noreset", 10, None)])
    rows = {r["name"]: r for r in book.accounts()["rows"]}
    assert set(rows) == {"a", "nopct", "noreset"}
    assert rows["nopct"]["pct"] is None and rows["nopct"]["eta"] is None and rows["nopct"]["usd"] == 0
    assert rows["noreset"]["reset"] is None and rows["noreset"]["usd"] is None and rows["noreset"]["eta"] is None
    assert [r["name"] for r in book.accounts()["rows"]][-1] == "noreset"


def test_이미_풀린_계정은_값을_모른다(book, monkeypatch):
    log(monkeypatch, [])
    publish([acct("old", 90, "2026-12-15T10:00:00+09:00", active=True)])
    row = book.accounts()["rows"][0]
    assert row["passed"] is True and row["usd"] is None and row["eta"] is None


@pytest.mark.parametrize("pct, started_ago_h, eta_h, proj", [
    (60, 84, 56.0, None),            # 시간당 5/7 퍼센트 → 남은 40 은 56시간 뒤, 풀리기 앞
    (30, 84, None, 60.0),            # 이 속도면 풀리기 앞에 못 찬다 → 한 주 어림 60
    (60, 5.9, None, None),           # 창이 열린 지 6시간 밑이면 어림하지 않는다
    (60, 6, 4.0, None),              # 6시간부터
    (4, 84, None, None),             # 5% 밑
    (5, 84, None, 10.0),             # 5% 부터
    (100, 84, None, None),           # 이미 찼다
])
def test_한도_어림의_문턱(book, monkeypatch, pct, started_ago_h, eta_h, proj):
    """표본이 없으면 창 시작부터의 평균(이슈 #20436 문턱 그대로)."""
    log(monkeypatch, [])
    ts = epoch(NOW) - 60
    snap_at = dt.datetime.fromtimestamp(ts, KST).replace(tzinfo=None)
    start = snap_at - dt.timedelta(hours=started_ago_h)
    reset = (start + dt.timedelta(days=7)).replace(tzinfo=KST).isoformat()
    publish([acct("a", pct, reset, active=True)], ts=ts)
    row = book.accounts()["rows"][0]
    if eta_h is None:
        assert row["eta"] is None
    else:
        assert abs((row["eta"] - (snap_at + dt.timedelta(hours=eta_h))).total_seconds()) < 120
    if proj is None:
        assert row["proj"] is None
    else:
        assert row["proj"] == pytest.approx(proj, abs=0.5)


# ── 회차·비싼 하위·상태·설정 ──────────────────────────────

def test_회차_번호는_이슈_장부_차례이고_머지_수리도_한_차례를_쓴다(book, u, conn):
    a = issue(conn, "일", "repo:claude")
    sess(conn, a, "b0000001", created="2026-12-10T09:00:00")
    sess(conn, a, "b0000002", created="2026-12-11T09:00:00", origin="repair")
    sess(conn, a, "b0000003", created="2026-12-12T09:00:00", origin="inherit")
    for bg, tmux in (("b0000001", "#9 1회 처음 일"), ("b0000003", "#9 판2/5 3회 셋째 일")):
        conn.execute("UPDATE issue_session SET tmux=? WHERE bg_id=?", (tmux, bg))
    conn.commit()
    use(u, "b0000001", hour="2026-12-10T09")
    use(u, "b0000001", agent="x", hour="2026-12-10T09", model=SONNET)
    use(u, "b0000001", agent="y", hour="2026-12-10T09", model=SONNET)
    use(u, "b0000002", hour="2026-12-11T09")
    use(u, "b0000003", hour="2026-12-12T09", model=ODD)
    u.execute("UPDATE file SET max_ctx=250000 WHERE sid=?", (sid_of("b0000001"),))
    u.execute("UPDATE file SET max_ctx=90000 WHERE path LIKE '%/subagents/x.jsonl'")
    win = book.win("2026-12-01T00", "2026-12-16T00", iid=a)
    rows = book.rounds(a, win)
    assert [r["n"] for r in rows] == [1, 2, 3]
    first, repair, third = rows
    assert (first["title"], first["pan"], first["repair"]) == ("처음 일", "", False)
    assert first["usd"] == pytest.approx(40.0) and first["main"] == pytest.approx(20.0)
    assert first["subs"] == 2 and first["ctx"] == 250000 and first["blind"] is False
    assert repair["repair"] is True
    assert (third["title"], third["pan"], third["blind"]) == ("셋째 일", "판 2/5", True)
    assert third["at"] == "2026-12-12T09:00:00"


def test_합계만_남은_옛_회차는_하위_수를_지어내지_않는다(book, u, conn):
    a = make_issue(conn, "b0000001", "옛 일", created="2026-12-12T08:00:00")
    usagescan.import_old(u, [old_row("b0000001", at="2026-12-12T10:20:30")])        # 하위 합 1.5달러가 한 칸이고 파일이 없다
    row = book.rounds(a, book.win("2026-12-09T00", "2026-12-15T18"))[0]
    assert (row["subs"], row["usd"] - row["main"]) == (0, pytest.approx(1.5))


def test_비싼_하위_에이전트는_파일_하나가_한_건이다(book, u, conn):
    a = make_issue(conn, "b0000001")
    use(u, "b0000001", hour="2026-12-10T09")
    use(u, "b0000001", agent="x", hour="2026-12-10T09", model=SONNET, n=4)
    use(u, "b0000001", agent="x", hour="2026-12-10T10", model=SONNET, n=2)
    use(u, "b0000001", agent="y", hour="2026-12-10T09", model=OPUS, out=2 * M)
    u.execute("UPDATE file SET max_ctx=123 WHERE path LIKE '%/x.jsonl'")
    win = book.win("2026-12-01T00", "2026-12-16T00", iid=a)
    top, count = book.dear(a, win, k=1)
    assert count == 2 and len(top) == 1
    assert top[0][0] == pytest.approx(40.0) and top[0][2:4] == ("opus", "high")
    both, _ = book.dear(a, win)
    assert [round(x[0]) for x in both] == [40, 20]
    x = next(r for r in both if r[2] == "sonnet")
    assert x[4] == 6 and x[5] == 123


def test_이슈_상태(book, conn):
    a = issue(conn, "일", "repo:claude")
    assert book.state(a) == "open" and book.state(999) == ""


def test_설정은_defaults_의_지금_값과_글자와_이름을_낸다(book, conn, monkeypatch):
    import defaults
    spec = defaults.Spec("usage.period", "ui", "사용량 첫 기간", "설명", "select",
                         (("7", "최근 7일"), ("14", "최근 14일")), "7", None)
    monkeypatch.setattr(defaults, "_BY_KEY", {**defaults._BY_KEY, "usage.period": spec})
    assert book.setting("usage.period") == ("최근 7일", "사용량 첫 기간")
    tracker.setting_set(conn, "usage.period", "14")
    assert book.setting("usage.period") == ("최근 14일", "사용량 첫 기간")


def test_모으기_상태(book, u, tmp_path):
    state = book.scan_state()
    assert state == {"at": "2026-12-14T23:50:00", "errors": 0, "partial": False, "running": False}
    u.execute("INSERT INTO meta(k, v) VALUES ('errors', '3'), ('partial', '1')")
    state = book.scan_state()
    assert (state["errors"], state["partial"]) == (3, True)
    held = usagescan._try_lock()
    try:
        assert book.scan_state()["running"] is True
    finally:
        held.close()
    assert book.scan_state()["running"] is False


def test_센_적_없으면_때가_빈_글이고_잠금_파일을_만들지_않는다(u):
    u.execute("DELETE FROM meta WHERE k = 'scanned_at'")
    book = usagewin.Book(u, sqlite3.connect(":memory:"), NOW)
    assert not os.path.exists(usagescan.lock_path())
    state = book.scan_state()
    assert state["at"] == "" and state["running"] is False
    assert not os.path.exists(usagescan.lock_path())


def test_분이_지난_캐시_칸은_새로_넣을_때_지운다(book, u, monkeypatch):
    """열쇠에 분이 들어 1분 뒤엔 다시 안 맞는 칸이 상한까지 메모리만 쥐었다(#20436 리뷰)."""
    use(u, "b0000001", hour="2026-12-14T09")
    monkeypatch.setattr(usagewin, "_minute", lambda: 1)
    for d in (9, 10, 11):
        book.win(f"2026-12-{d:02d}T00", "2026-12-15T18")
    assert len(usagewin._CACHE) == 3
    monkeypatch.setattr(usagewin, "_minute", lambda: 2)
    book.win("2026-12-09T00", "2026-12-15T18")
    assert len(usagewin._CACHE) == 1


def _counting(monkeypatch, module, name):
    """`module.name` 이 몇 번 불렸는지 센다."""
    calls, real = [], getattr(module, name)
    monkeypatch.setattr(module, name, lambda *a, **kw: calls.append(a) or real(*a, **kw))
    return calls


def test_같은_분의_기간들은_이슈_세션_표와_기록_목록을_한_번만_읽는다(book, u, conn, monkeypatch):
    """기간마다 다시 읽어 분이 바뀐 뒤 첫 열기가 1초 걸렸다(#20543)."""
    minute = [1]
    monkeypatch.setattr(usagewin, "_minute", lambda: minute[0])
    make_issue(conn, "b0000001")
    make_issue(conn, "b0000002")                                       # 센 것이 없어 기록 목록을 찾는다
    use(u, "b0000001", hour="2026-12-14T09")
    tables = [_counting(monkeypatch, usagecalc, n) for n in ("_session_rows", "_batch_bgs")]
    files = _counting(monkeypatch, usagecalc.glob, "glob")
    wins = [book.win(f"2026-12-{d:02d}T00", "2026-12-15T18") for d in (1, 5, 9)]
    assert all(len(w.missing) == 1 and len(w.uses) == 2 for w in wins)
    assert [len(c) for c in tables] == [1, 1] and len(files) == 1
    minute[0] += 1
    book.win("2026-12-01T00", "2026-12-15T18")
    assert [len(c) for c in tables] == [2, 2] and len(files) == 2
    assert len(usagewin._SHARED) == 1                                  # 지난 분의 것은 버린다


def test_칸은_분이_바뀌어도_쥐고_사용량_DB_가_바뀌면_다시_읽는다(book, u, monkeypatch):
    """모으기 도중에는 `scanned_at` 이 그대로인 채 칸이 는다 — 파일 지문이라 그때도 묵은 칸을 안 낸다."""
    minute = [1]
    monkeypatch.setattr(usagewin, "_minute", lambda: minute[0])
    use(u, "b0000001", hour="2026-12-14T09")
    reads = _counting(monkeypatch, usagecalc, "cells")
    span = ("2026-12-09T00", "2026-12-15T18")
    assert book.win(*span).usd == pytest.approx(20.0)
    minute[0] += 1
    assert book.win(*span).usd == pytest.approx(20.0) and len(reads) == 1
    use(u, "b0000002", hour="2026-12-14T10")
    minute[0] += 1
    assert book.win(*span).usd == pytest.approx(40.0) and len(reads) == 2
    assert len(usagewin._CELLS) == 1


def test_나눠_쓴_기간의_셈이_따로_센_것과_같다(book, u, conn):
    a = make_issue(conn, "b0000001")
    sess(conn, issue(conn, "둘"), "b0000001", origin="commit")          # 주 이슈를 물어 정하는 세션
    sess(conn, a, "b0000002", origin="repair")
    batch(conn, "b0000003")
    make_issue(conn, "b0000004")                                       # 못 센 회차
    for k, hour in enumerate(("2026-12-02T09", "2026-12-10T09", "2026-12-14T09"), 1):
        use(u, f"b000000{k}", hour=hour)
    for span in (("2026-12-09T00", "2026-12-15T18"), ("2026-12-02T00", "2026-12-08T18"), ("2026-12-01T05", "2026-12-15T18")):
        got, alone = book.win(*span), usagewin.Win(u, conn, *span)
        assert (got.cells, got.own, got.missing, got.uses) == (alone.cells, alone.own, alone.missing, alone.uses)


# ── 계정 소진 예상: 지금 속도(pace)와 토큰 속도 ───────────────────

from test_pace import sample, write_log  # noqa: E402


def _pace_case(monkeypatch, reset_h, logs):
    log(monkeypatch, [])
    ts = epoch(NOW) - 60
    snap_at = dt.datetime.fromtimestamp(ts, KST).replace(tzinfo=None)
    publish([acct("a", 40, (snap_at + dt.timedelta(hours=reset_h)).replace(tzinfo=KST).isoformat(), active=True)], ts=ts)
    write_log([sample("a", ts + d, p) for d, p in logs])
    return snap_at


def test_표본이_있으면_지금_속도로_가득_찰_때를_어림한다(book, monkeypatch):
    snap_at = _pace_case(monkeypatch, 40, [(-6 * 3600, 28), (-3 * 3600, 34), (0, 40)])          # 시간당 2%p
    row = book.accounts()["rows"][0]
    assert abs((row["eta"] - (snap_at + dt.timedelta(hours=30))).total_seconds()) < 120 and row["proj"] is None


def test_풀리기_앞에_못_차면_풀릴_때의_퍼센트(book, monkeypatch):
    _pace_case(monkeypatch, 10, [(-6 * 3600, 28), (-3 * 3600, 34), (0, 40)])
    row = book.accounts()["rows"][0]
    assert row["eta"] is None and row["proj"] == pytest.approx(60, abs=0.5)


def test_그대로인_계정은_지금_퍼센트로_풀린다(book, monkeypatch):
    _pace_case(monkeypatch, 10, [(-4 * 3600, 40), (0, 40)])
    row = book.accounts()["rows"][0]
    assert row["eta"] is None and row["proj"] == 40


def test_표본이_짧으면_예전_평균으로_어림한다(book, monkeypatch):
    log(monkeypatch, [])
    ts = epoch(NOW) - 60
    snap_at = dt.datetime.fromtimestamp(ts, KST).replace(tzinfo=None)
    start = snap_at - dt.timedelta(hours=84)
    publish([acct("a", 60, (start + dt.timedelta(days=7)).replace(tzinfo=KST).isoformat(), active=True)], ts=ts)
    write_log([sample("a", ts - 1800, 59), sample("a", ts, 60)])                                   # 30분 — 못 잰다
    row = book.accounts()["rows"][0]
    assert abs((row["eta"] - (snap_at + dt.timedelta(hours=56))).total_seconds()) < 120


def test_토큰_속도는_마지막으로_센_칸까지_세_칸(book, u):
    u.execute("UPDATE meta SET v = '2026-12-15T16:50:00' WHERE k = 'scanned_at'")
    use(u, "b0000001", hour="2026-12-15T14", out=3 * M)
    use(u, "b0000002", hour="2026-12-15T13", out=9 * M)                                            # 창 밖
    got = book.token_speed()
    # 14:00~16:50 은 2시간 50분이다 — 마지막 칸(16시)은 50분까지만 셌다(판 1 리뷰 Minor ③)
    assert got.tok == pytest.approx(3_000_000 / (170 / 60)) and got.usd == pytest.approx(60 / (170 / 60))
    assert (got.first, got.until) == (dt.datetime(2026, 12, 15, 14), dt.datetime(2026, 12, 15, 16, 50))
    u.execute("DELETE FROM meta WHERE k = 'scanned_at'")
    assert book.token_speed() is None
