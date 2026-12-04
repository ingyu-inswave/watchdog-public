"""사람별 최근 기록·클릭·frecency·보존(이슈 #1409 T6, 설계 4.4·4.7·9.3, 계획 결정 7·8).

고른 횟수 문턱은 UX 판단 `threshold-1409/decisions.md` 결정 1~13 과 그 6.1 문장(B17)이다. 시각은 늘 주입한다 —
고정 날짜를 박지 않고 지금 시각에서 잰 상대 시각만 쓴다(달력이 그 날에 닿아 빨강이 되는 일을 막는다).
"""
import json
import math
import socket
import sqlite3
import subprocess
import time

import pytest

import auth
import config
import console
import people
import searchrecent
import searchstream
import tracker
from helpers import LiveConsole

DAY = 86400.0
NOW = time.time()
TOKEN = "searchrecent-token"


def _row(key, kind="file", title=None, href=None):
    return {"key": key, "kind": kind, "title": title or key, "href": href or "/code/edge/develop/blob/" + key}


def _open(user, key, q, sid, at, act="open", kind="file", rank=0):
    searchrecent.record_open(user, _row(key, kind=kind), q, rank, sid=sid, act=act, now=at)


def _count(table, where="1=1", args=()):
    c = tracker.connect()
    try:
        return c.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", args).fetchone()[0]
    finally:
        c.close()


# ── 쓰기: 한 거래, 사람 열 ─────────────────────────────────────────────────────

def test_open_writes_three_tables_in_one_tx():
    _open(None, "a.java", "Abc", "w1", NOW)
    assert (_count("search_open"), _count("search_query"), _count("search_click")) == (1, 1, 1)
    # 셋째 표 쓰기가 실패하면 앞 두 표도 남지 않는다
    c = tracker.connect()
    c.execute("CREATE TRIGGER boom BEFORE INSERT ON search_click BEGIN SELECT RAISE(ABORT, 'boom'); END")
    c.commit()
    c.close()
    with pytest.raises(sqlite3.DatabaseError):
        _open(None, "b.java", "bee", "w2", NOW + 1)
    assert (_count("search_open"), _count("search_query"), _count("search_click")) == (1, 1, 1)


def test_copy_is_a_click_only():
    """경로 복사(act=copy)는 클릭 기록에만 남는다 — 연 것도, 결과를 연 질의도 아니다(UX 결정 11·19)."""
    _open(None, "a.java", "abc", "w1", NOW, act="copy")
    assert (_count("search_open"), _count("search_query"), _count("search_click")) == (0, 0, 1)
    c = tracker.connect()
    assert tuple(c.execute("SELECT act, sid, q FROM search_click").fetchone()) == ("copy", "w1", "abc")
    c.close()


def test_bad_act_and_href_are_refused():
    with pytest.raises(ValueError):
        _open(None, "a", "q", "w", NOW, act="hover")
    with pytest.raises(ValueError):
        searchrecent.record_open(None, {"key": "x", "kind": "file", "title": "x", "href": "javascript:alert(1)"},
                                 "q", 0, sid="w", now=NOW)
    with pytest.raises(ValueError):
        searchrecent.record_open(None, {"key": "", "kind": "file", "title": "x", "href": "/x"}, "q", 0, sid="w",
                                 now=NOW)


def test_personal_mode_user_id_null():
    assert config.is_team() is False
    _open(auth.acting_user(), "a.java", "abc", "w1", NOW)
    c = tracker.connect()
    for t in ("search_open", "search_query", "search_click"):
        assert [tuple(r) for r in c.execute(f"SELECT user_id FROM {t}")] == [(None,)], t
    c.close()


def test_team_rows_are_per_person():
    """팀 모드의 남의 기록은 0행이다(9.3 팀 범위의 최근 몫, UX 판단 결정 12)."""
    for w in ("w1", "w2", "w3"):
        _open(1, "mine.java", "mine", w, NOW - 3 * DAY)
    assert [r["key"] for r in searchrecent.recent(1, now=NOW)] == ["mine.java"]
    assert searchrecent.recent(2, now=NOW) == []
    assert searchrecent.recent_queries(2, now=NOW) == []
    assert searchrecent.picks_snapshot(2, now=NOW) == []
    assert searchrecent.mru_for(2, ["mine.java"], now=NOW) == {}
    assert searchrecent.picked_for(2, "mine", ["mine.java"], now=NOW) == {}
    assert searchrecent.picked_for(1, "mine", ["mine.java"], now=NOW) == {"mine.java": 3}
    # 개인 모드의 사람 없는 행(NULL)도 사람 1 에게 안 보인다
    _open(None, "nobody.java", "nob", "w9", NOW)
    assert [r["key"] for r in searchrecent.recent(1, now=NOW)] == ["mine.java"]


# ── 보존 기간(9.3) ─────────────────────────────────────────────────────────────

def test_retention_500_90d_50_180d():
    c = tracker.connect()
    rows_open, rows_q, rows_click = [], [], []
    for user in (None, 7):
        # 연 것: 90일 넘은 것 3, 그 안쪽 503 → 최근 500 만
        for i in range(3):
            rows_open.append((user, f"old{i}", NOW - 91 * DAY - i))
        for i in range(503):
            rows_open.append((user, f"k{i}", NOW - i))
        # 찾은 말 55 → 50
        for i in range(55):
            rows_q.append((user, f"q{i}", NOW - i))
        # 클릭: 180일 넘은 것 4, 안쪽 6
        for i in range(4):
            rows_click.append((user, f"c{i}", NOW - 181 * DAY - i))
        for i in range(6):
            rows_click.append((user, f"d{i}", NOW - 179 * DAY + i))
    c.executemany("INSERT INTO search_open(user_id, key, at) VALUES(?,?,?)", rows_open)
    c.executemany("INSERT INTO search_query(user_id, q, at) VALUES(?,?,?)", rows_q)
    c.executemany("INSERT INTO search_click(user_id, key, at) VALUES(?,?,?)", rows_click)
    c.commit()
    c.close()

    searchrecent.sweep(NOW)

    for user in (None, 7):
        w, a = "user_id IS ?", (user,)
        assert _count("search_open", w, a) == searchrecent.OPEN_KEEP == 500
        assert _count("search_open", w + " AND key LIKE 'old%'", a) == 0
        assert _count("search_open", w + " AND key IN ('k0', 'k499')", a) == 2
        assert _count("search_open", w + " AND key IN ('k500', 'k502')", a) == 0
        assert _count("search_query", w, a) == searchrecent.QUERY_KEEP == 50
        assert _count("search_query", w + " AND q IN ('q50', 'q54')", a) == 0
        assert _count("search_click", w, a) == 6
    # 90일 경계: 넘은 것만 간다(건수 상한에 안 걸리는 다른 사람으로 잰다)
    c = tracker.connect()
    c.execute("INSERT INTO search_open(user_id, key, at) VALUES(99, 'edge-in', ?)", (NOW - 90 * DAY + 60,))
    c.commit()
    c.close()
    searchrecent.sweep(NOW)
    assert _count("search_open", "key='edge-in'") == 1
    searchrecent.sweep(NOW + 120)
    assert _count("search_open", "key='edge-in'") == 0


# ── 최근 목록·찾은 말 ──────────────────────────────────────────────────────────

def test_recent_is_latest_first_and_one_row_per_key():
    _open(None, "a", "aa", "w1", NOW - 30)
    _open(None, "b", "bb", "w2", NOW - 20)
    _open(None, "a", "aa", "w3", NOW - 10)
    got = searchrecent.recent(None, now=NOW)
    assert [r["key"] for r in got] == ["a", "b"]
    assert set(got[0]) >= {"key", "kind", "title", "href", "at"}
    assert searchrecent.recent_queries(None, now=NOW) == ["aa", "bb"]


def test_seed_from_code_recent_personal_only(monkeypatch):
    """개인 모드는 옛 `code_recent`·`code_query_recent` 를 씨앗으로 합쳐 읽는다. 팀 모드는 읽지 않는다(사람 열이
    없다 — 9.3 팀 범위의 씨앗 몫)."""
    c = tracker.connect()
    c.execute("INSERT INTO code_recent(repo, path, at) VALUES('edge', 'src/Old.java', ?)",
              (time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(NOW - 5 * DAY)),))
    c.execute("INSERT INTO code_query_recent(repo, ref, q, opts, ts) VALUES('edge', 'develop', 'OldQuery', '{}', ?)",
              (int(NOW - 5 * DAY),))
    c.commit()
    c.close()
    _open(None, "f:edge:src/New.java", "new", "w1", NOW - DAY)
    got = searchrecent.recent(None, now=NOW)
    assert [r["key"] for r in got] == ["f:edge:src/New.java", "f:edge:src/Old.java"]
    assert got[1]["href"] == "/code/edge/develop/blob/src/Old.java"
    assert searchrecent.recent_queries(None, now=NOW) == ["new", "OldQuery"]
    assert searchrecent.mru_for(None, ["f:edge:src/Old.java"], now=NOW)["f:edge:src/Old.java"] > 0

    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert searchrecent.recent(3, now=NOW) == []
    assert searchrecent.recent_queries(3, now=NOW) == []
    assert searchrecent.mru_for(3, ["f:edge:src/Old.java"], now=NOW) == {}


# ── mru(최근성 + frecency) ──────────────────────────────────────────────────────

def test_mru_is_recency_plus_frecency():
    _open(None, "x", "x1", "w1", NOW - 14 * DAY)
    _open(None, "x", "x2", "w2", NOW)
    got = searchrecent.mru_for(None, ["x", "none"], now=NOW)
    want = (searchrecent.W_R * 1.0
            + searchrecent.W_F * (math.exp(-14 / searchrecent.FRECENCY_TAU_DAYS) + 1.0))
    assert got == {"x": pytest.approx(want)}
    # 30일 전에 한 번만 연 것은 최근성 절반
    _open(None, "y", "y1", "w3", NOW - 30 * DAY)
    y = searchrecent.mru_for(None, ["y"], now=NOW)["y"]
    assert y == pytest.approx(0.5 + math.exp(-30 / 14))
    # 복사는 frecency 에 안 든다
    _open(None, "z", "z1", "w4", NOW, act="copy")
    assert searchrecent.mru_for(None, ["z"], now=NOW) == {}


# ── 고른 횟수 문턱(UX 판단 6.1, B17) ──────────────────────────────────────────────

def _window(sid, at):
    """창 하나를 연다 — 그 순간의 사본을 한 번 읽는다(결정 8). 창 안에서는 다시 읽지 않는다."""
    return searchrecent.picks_snapshot(None, now=at)


def test_picked_min_is_the_ux_threshold():
    assert searchrecent.PICKED_MIN == 3
    assert searchrecent.PICK_DAYS == 14 and searchrecent.PREFIX_MIN == 2


def test_two_windows_do_not_promote():
    t = NOW - 2 * DAY
    for i in range(searchrecent.PICKED_MIN - 1):
        snap = _window(f"w{i}", t + i * 3600)
        _open(None, "X", "합격선", f"w{i}", t + i * 3600 + 5)
    snap = _window("next", t + DAY)
    assert searchrecent.promoted(snap, "합격선") is None
    assert searchrecent.picked_counts(snap, "합격선") == {"X": searchrecent.PICKED_MIN - 1}


def test_three_windows_promote_from_the_next_window():
    t = NOW - 2 * DAY
    for i in range(searchrecent.PICKED_MIN):
        _open(None, "X", "합격선", f"w{i}", t + i * 3600)
    snap = _window("next", t + DAY)
    assert searchrecent.promoted(snap, "합격선") == "X"
    # 2자 이상 앞머리도 같다, 1자는 아니다
    assert searchrecent.promoted(snap, "합격") == "X"
    assert searchrecent.promoted(snap, "합") is None
    # 다른 말은 아니다
    assert searchrecent.promoted(snap, "회의") is None
    row = snap[0]
    assert set(row) >= {"q", "key", "kind", "title", "href", "sids", "last"}


def test_inside_the_third_window_nothing_reshuffles():
    t = NOW - 2 * DAY
    for i in range(searchrecent.PICKED_MIN - 1):
        _open(None, "X", "합격선", f"w{i}", t + i * 3600)
    third = _window("w3", t + 10 * 3600)            # 셋째 창이 열릴 때 읽은 사본
    _open(None, "X", "합격선", "w3", t + 10 * 3600 + 5)
    assert searchrecent.promoted(third, "합격선") is None   # 같은 창 안 — 사본은 그대로라 안 선다
    assert searchrecent.promoted(_window("w4", t + 11 * 3600), "합격선") == "X"


def test_same_window_counts_once_and_copy_or_jump_do_not_count():
    t = NOW - DAY
    for _ in range(5):
        _open(None, "X", "abc", "w1", t, act="newtab")
    _open(None, "X", "abc", "w2", t + 1, act="copy")
    _open(None, "X", "abc", "w3", t + 2, kind="jump")
    snap = _window("next", t + 3600)
    assert searchrecent.picked_counts(snap, "abc") == {"X": 1}
    assert searchrecent.promoted(snap, "abc") is None


def test_one_other_pick_releases():
    t = NOW - 3 * DAY
    for i in range(searchrecent.PICKED_MIN):
        _open(None, "X", "합격선", f"w{i}", t + i * 3600)
    fourth = _window("w4", t + DAY)
    assert searchrecent.promoted(fourth, "합격선") == "X"
    _open(None, "Y", "합격선 회의", "w4", t + DAY + 5)       # 같은 말로 시작하는 더 긴 말로 다른 것을 연다
    assert searchrecent.promoted(fourth, "합격선") == "X"  # 그 창 안에서는 그대로
    fifth = _window("w5", t + DAY + 3600)
    assert searchrecent.promoted(fifth, "합격선") is None   # 다음 창부터 X 는 제 등급 자리
    # 바로 가기 행에서 연 것은 풀지 않는다(UX 판단 결정 10)
    _open(None, "X", "합격선", "w5", t + DAY + 3600 + 5)
    _open(None, "#12", "합격선", "w6", t + DAY + 7200, kind="jump")
    assert searchrecent.promoted(_window("w7", t + DAY + 7300), "합격선") == "X"


@pytest.mark.parametrize("age_days, promoted", [(14 - 1 / 24, True), (14 + 1 / 24, False)])
def test_fourteen_day_boundary(age_days, promoted):
    """가장 오래된 셋째 고름이 14일 직전이면 서고, 직후면 그 고름이 빠져 둘이라 안 선다."""
    open_at = NOW
    _open(None, "X", "abc", "old", open_at - age_days * DAY)
    _open(None, "X", "abc", "w2", open_at - DAY)
    _open(None, "X", "abc", "w3", open_at - 3600)
    got = searchrecent.promoted(_window("next", open_at), "abc")
    assert (got == "X") is promoted


def test_picked_for_reads_the_db_with_the_same_rule():
    for i in range(3):
        _open(None, "X", "sseemitter", f"w{i}", NOW - i * DAY)
    _open(None, "Y", "sse", "w9", NOW - 20 * DAY)
    assert searchrecent.picked_for(None, "sse", ["X", "Y", "Z"], now=NOW) == {"X": 3}


# ── 흘려보내기: 질의 시작 때 한 번 읽는다(UX 결정 59) ──────────────────────────────

def test_mru_and_picked_read_once_per_query(monkeypatch):
    for i in range(3):
        _open(None, "a", "foobar", f"w{i}", NOW - i * 3600)
    calls = []
    real = searchrecent.query_marks

    def spy(user_id, q, **kw):
        calls.append((user_id, q))
        return real(user_id, q, **kw)
    monkeypatch.setattr(searchrecent, "query_marks", spy)

    def rows(*keys):
        return lambda ctx: ([searchstream.row(kind="file", key=k, title=k) for k in keys], None, None)
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", tuple(
        searchstream.Contributor(n, 1000, False, rows("a", "b")) for n in ("jump", "text", "code")))
    monkeypatch.setattr(searchstream, "select", lambda query, tab, drop=(), scope=None: {"jump", "text", "code"})
    lines = [json.loads(b) for b in searchstream.response("foo")]
    assert len(lines) == 3 and calls == [(None, "foo")]
    for ch in lines:
        got = {it["key"]: (it["mru"], it["picked"]) for it in ch["items"]}
        assert got["a"][0] > 0 and got["a"][1] == 3
        assert got["b"] == (0.0, 0)


# ── POST /search/open ───────────────────────────────────────────────────────────

def _form(**kw):
    base = {"key": "f:edge:a/B.java", "kind": "file", "title": "B.java", "href": "/code/edge/develop/blob/a/B.java",
            "q": "B", "rank": "2", "sid": "w1", "act": "open"}
    base.update(kw)
    return base


def test_open_endpoint_needs_token_and_is_post_only(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as lc:
        assert lc.get("/search/open")[0] == 404
        assert lc.get("/search/open?" + "&".join(f"{k}={v}" for k, v in _form(token=TOKEN).items()))[0] == 404
        status, _loc, _body = lc.post("/search/open", _form(), token="wrong")
        assert status == 403
        assert _count("search_click") == 0
        status, _loc, body = lc.post("/search/open", _form(), token=TOKEN)
        assert status == 200 and json.loads(body) == {"ok": True}
        status, _loc, _body = lc.post("/search/open", _form(act="hover"), token=TOKEN)
        assert status == 400
        # sendBeacon(FormData) 는 multipart 로 온다
        b = "beaconboundary"
        parts = "".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                        for k, v in _form(token=TOKEN, sid="w2").items())
        status, _h, _body = lc.request("POST", "/search/open",
                                       {"Content-Type": f"multipart/form-data; boundary={b}"},
                                       (parts + f"--{b}--\r\n").encode())
        assert status == 200
    c = tracker.connect()
    got = c.execute("SELECT user_id, sid, q, key, kind, act, rank FROM search_click ORDER BY id").fetchall()
    c.close()
    assert [tuple(r) for r in got] == [(None, "w1", "b", "f:edge:a/B.java", "file", "open", 2),
                                       (None, "w2", "b", "f:edge:a/B.java", "file", "open", 2)]


@pytest.fixture
def team_console(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)

    def _no_proc(*a, **kw):
        raise OSError("자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    tracker.connect().close()
    with lc:
        yield lc


def test_team_open_endpoint_records_the_logged_in_person(team_console):
    c = tracker.connect()
    uid = people.add(c, "alice", role="member")
    cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
    c.close()
    import urllib.parse
    body = urllib.parse.urlencode(_form(token=csrf)).encode()
    hdr = {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"{auth.COOKIE}={cookie}"}
    assert team_console.request("POST", "/search/open", hdr, body)[0] == 200
    # 로그인 없이는 게이트가 막는다
    assert team_console.request("POST", "/search/open", {"Content-Type": hdr["Content-Type"]}, body)[0] == 401
    c = tracker.connect()
    for t in ("search_open", "search_query", "search_click"):
        assert [tuple(r) for r in c.execute(f"SELECT user_id FROM {t}")] == [(uid,)], t
    c.close()
