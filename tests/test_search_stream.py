"""`/search/stream` — 기여자 흘려보내기(이슈 #1382 T6, 설계 4.5).

조각 한 줄이 기여자 하나다(`{contrib, gen, asof, done, error, items}`). 기여자들은 한꺼번에 시작해 끝나는
순서대로 조각을 내고(B5), 저마다 마감이 있다. 같은 `cid` 의 더 새 `gen`·쓰기 실패·생성기 닫힘이 표식을
세워 rg 자식까지 멈춘다. 팀 모드는 주인만의 기여자를 등록하지 않는다(9.3 팀 범위의 본문 몫).
"""
import http.client
import json
import os
import socket
import threading
import time
import urllib.parse

import pytest

import codecache
import config
import indexer
import search
import searchq
import searchstream
import symbols
import talk
import textindex
import tracker
from helpers import LiveConsole, fake_sessions, index_docs, sync_index
from test_namesrc import corpus  # noqa: F401 — 대역 말뭉치 픽스처(이름 원천)

CHUNK_KEYS = {"contrib", "gen", "asof", "done", "error", "note", "items"}
ROW_KEYS = {"kind", "key", "title", "hl", "loc", "tail", "href", "ref", "line", "grade", "gap",
            "stale", "copies", "when", "mru", "picked", "copies_at", "phrase", "loose", "places", "doc",
            "src", "srcn"}


def _url(q, **kw):
    return "/search/stream?" + urllib.parse.urlencode({"q": q, **kw})


def _stream(lc, path, *, stop_after=None, timeout=10):
    """`(상태, [(도착 초, 조각)])` — 연결이 닫힐 때까지 줄마다 읽는다. `stop_after` 조각을 받으면 끊는다."""
    host, port = lc.base.split("//", 1)[1].split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=timeout)
    t0 = time.monotonic()
    conn.request("GET", path)
    sock = conn.sock                     # HTTP/1.0 응답이면 getresponse 뒤 연결이 소켓을 놓는다
    r = conn.getresponse()
    got = []
    if r.status != 200:
        r.read()
        conn.close()
        return r.status, got
    assert r.getheader("Content-Type").startswith("application/x-ndjson")
    while True:
        line = r.fp.readline()
        if not line:
            break
        got.append((time.monotonic() - t0, json.loads(line)))
        if stop_after is not None and len(got) >= stop_after:
            sock.shutdown(socket.SHUT_RDWR)
            r.close()
            break
    conn.close()
    return r.status, got


_REAL_CONTRIBUTORS = searchstream.CONTRIBUTORS


@pytest.fixture(autouse=True)
def _roomy_deadlines(monkeypatch):
    """진짜 기여자의 마감(20~250ms)을 넉넉히 편다 — 행의 칸을 보는 시험이 부하 걸린 기계에서 마감에 잘려
    흔들리지 않게(6번 중 2번 잘렸다). 마감 처리 자체는 가짜 기여자로 마감을 직접 주는 시험들이 본다."""
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        tuple(c._replace(deadline_ms=max(c.deadline_ms, 5000)) for c in searchstream.CONTRIBUTORS))


def _fake(name, fn, deadline_ms=1000):
    return searchstream.Contributor(name, deadline_ms, fn)


def _rows(*titles):
    return [searchstream.row(kind="fake", key=t, title=t) for t in titles]


# ── 계약 ───────────────────────────────────────────────────────────────────────

def test_stream_is_ndjson_one_chunk_per_contributor():
    c = tracker.connect()
    iid = tracker.create(c, "배치 트리거 붙이기", size="M")
    c.close()
    sync_index()
    with LiveConsole() as lc:
        status, got = _stream(lc, _url("배치", tab="all", cid="s1", gen=3))
    assert status == 200
    names = [ch["contrib"] for _t, ch in got]
    assert sorted(names) == sorted(c.name for c in searchstream.contributors())
    assert len(names) == len(set(names))
    text = next(ch for _t, ch in got if ch["contrib"] == "text")
    assert [it["href"] for it in text["items"]] == [f"/issues/{iid}"]


def test_chunk_and_row_keys_follow_the_contract():
    c = tracker.connect()
    tracker.create(c, "배치 트리거 붙이기", body="목요일 배치 세션 발사", size="M")
    c.close()
    sync_index()
    with LiveConsole() as lc:
        _s, got = _stream(lc, _url("배치", cid="s1", gen=7))
    for _t, ch in got:
        assert set(ch) == CHUNK_KEYS, ch
        assert ch["gen"] == 7 and ch["done"] is True
        for it in ch["items"]:
            assert set(it) == ROW_KEYS, it
            assert it["mru"] == 0 and it["picked"] == 0                         # 기록 없음(#1409 T6)
            # `gap` 은 이름 기여자 몫(#1409 T5) — 다른 기여자 행은 null
            assert (it["gap"] is None) == (ch["contrib"] != "name"), (ch["contrib"], it)
    text = next(ch for _t, ch in got if ch["contrib"] == "text")
    row = text["items"][0]
    assert row["kind"] == "issue" and row["title"].endswith("배치 트리거 붙이기")
    s, e = row["hl"][0]
    assert row["title"][s:e] == "배치"
    assert "배치" in row["loc"] and row["grade"] == 1 and row["copies"] == 1
    assert text["asof"]                                       # tracker 원천의 마지막 성공 시각


def test_empty_query_is_an_empty_200():
    with LiveConsole() as lc:
        status, got = _stream(lc, _url("  "))
    assert status == 200 and got == []


# ── 흘려보내기·마감 ──────────────────────────────────────────────────────────────

def test_slow_contributor_does_not_hold_back_others(monkeypatch):
    """대화가 1초 걸려도 다른 조각이 먼저 간다(B5 단위)."""
    def slow(ctx):
        time.sleep(1.0)
        return _rows("늦음"), None, None

    def fast(ctx):
        return _rows("빠름"), None, None

    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        (_fake("talk", slow, 3000), _fake("name", fast)))
    with LiveConsole() as lc:
        _s, got = _stream(lc, _url("abc"))
    assert [ch["contrib"] for _t, ch in got] == ["name", "talk"]
    # 벽시계 상한 대신 둘의 간격 — 부하가 HTTP 왕복을 늦춰도 빠른 조각은 늦은 조각보다 한참 먼저 온다
    assert got[1][0] - got[0][0] >= 0.5, got
    assert got[1][0] >= 0.9


def test_deadline_cuts_a_contributor_with_error(monkeypatch):
    """마감을 넘기면 그때까지 모은 행과 「마감 Nms 초과 — 일부만」 이다 — 멈추지 않는 기여자도(부르는
    쪽이 끊는다), 표식을 보고 스스로 멈추는 기여자도."""
    def stubborn(ctx):
        ctx.partial.extend(_rows("앞 행"))
        time.sleep(1.5)
        return _rows("앞 행", "늦은 행"), None, None

    def polite(ctx):
        ctx.partial.extend(_rows("모은 행"))
        assert ctx.stop.wait(5)
        return list(ctx.partial) + _rows("멈춘 뒤"), None, None   # 마감 표식을 받아 스스로 끝냈다

    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        (_fake("text", stubborn, 50), _fake("talk", polite, 80)))
    with LiveConsole() as lc:
        _s, got = _stream(lc, _url("abc"))
    by = {ch["contrib"]: (t, ch) for t, ch in got}
    t, ch = by["text"]
    assert ch["error"] == "마감 50ms 초과 — 일부만" and [i["title"] for i in ch["items"]] == ["앞 행"]
    assert t < 1.0, t                                         # 버티는 기여자(1.5초)를 기다리지 않았다
    t, ch = by["talk"]
    assert ch["error"] == "마감 80ms 초과 — 일부만" and [i["title"] for i in ch["items"]] == ["모은 행", "멈춘 뒤"]
    assert t < 1.0, t


def test_hard_deadline_partial_is_capped_at_limit(monkeypatch):
    """마감 뒤 부르는 쪽이 대신 내는 `ctx.partial` 도 행 상한(`LIMIT`)을 넘지 않는다."""
    def hoarder(ctx):
        ctx.partial.extend(_rows(*(f"행{i}" for i in range(searchstream.LIMIT + 20))))
        time.sleep(1.5)
        return [], None, None

    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (_fake("text", hoarder, 50),))
    with LiveConsole() as lc:
        _s, got = _stream(lc, _url("abc"))
    (_t, ch), = got
    assert ch["error"] == "마감 50ms 초과 — 일부만"
    assert [i["title"] for i in ch["items"]] == [f"행{i}" for i in range(searchstream.LIMIT)]


def test_one_contributor_error_stays_in_its_chunk(monkeypatch):
    def broken(ctx):
        raise RuntimeError("깨짐")

    def fine(ctx):
        return _rows("산 행"), "2026-10-30T00:00:00", None

    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (_fake("text", broken), _fake("name", fine)))
    with LiveConsole() as lc:
        _s, got = _stream(lc, _url("abc"))
    by = {ch["contrib"]: ch for _t, ch in got}
    assert "깨짐" in by["text"]["error"] and by["text"]["items"] == []
    assert by["name"]["error"] is None and [i["title"] for i in by["name"]["items"]] == ["산 행"]
    assert by["name"]["asof"] == "2026-10-30T00:00:00"


# ── 취소 ───────────────────────────────────────────────────────────────────────

def test_newer_gen_pushes_out_the_stream(monkeypatch):
    """시작 전에 밀려났으면 204, 시작한 뒤면 쓰기를 멈추고 연결을 닫는다(결정 4)."""
    search.cancel_begin("pushcid", 5)
    with LiveConsole() as lc:
        assert _stream(lc, _url("abc", cid="pushcid", gen=3))[0] == 204

    stopped = threading.Event()

    def waits(ctx):
        ctx.stop.wait(5)
        stopped.set()
        return _rows("나오면 안 됨"), None, None

    def fast(ctx):
        return _rows("먼저"), None, None

    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (_fake("text", waits, 5000), _fake("name", fast)))
    out = {}
    with LiveConsole() as lc:
        def older():
            t0 = time.monotonic()
            out["old"] = _stream(lc, _url("abc", cid="pushcid2", gen=1))
            out["old_s"] = time.monotonic() - t0
        th = threading.Thread(target=older)
        th.start()
        time.sleep(0.3)
        assert th.is_alive()
        search.cancel_begin("pushcid2", 2)                      # 같은 cid 의 더 새 요청
        th.join(5)
    status, got = out["old"]
    assert status == 200 and [ch["contrib"] for _t, ch in got] == ["name"]
    assert out["old_s"] < 1.0, out["old_s"]
    assert stopped.wait(1), "밀려난 요청의 기여자가 표식을 못 받았다"


def test_client_disconnect_sets_the_cancel_event(monkeypatch, tmp_path):
    """읽다 끊으면(쓰기 실패) 생성기가 닫히며 표식이 서고, 도는 rg 자식이 죽는다 — 기여자 마감(5초)보다
    훨씬 앞에서."""
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    procs, events = [], []
    real_popen = codecache.subprocess.Popen

    def _rec(*a, **kw):
        p = real_popen(*a, **kw)
        procs.append(p)
        return p

    monkeypatch.setattr(codecache.subprocess, "Popen", _rec)
    real_begin = search.cancel_begin
    monkeypatch.setattr(search, "cancel_begin",
                        lambda cid, gen: events.append(real_begin(cid, gen)) or events[-1])

    def rg(ctx):
        res = codecache.grep_dir(str(tmp_path), "needle", files=["pipe"], cancel=ctx.stop)
        return [], None, "취소" if res.cancelled else None

    def ticker(i):
        def fn(ctx):
            time.sleep(0.05 * i)
            return _rows(f"t{i}"), None, None
        return _fake(f"tick{i}", fn, 5000)

    ticks = tuple(ticker(i) for i in range(1, 40))
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (_fake("code", rg, 5000),) + ticks)
    monkeypatch.setattr(searchstream, "select", lambda query, tab, drop=(), scope=None: {c.name for c in searchstream.CONTRIBUTORS})
    with LiveConsole() as lc:
        _s, got = _stream(lc, _url("abc", cid="dropcid", gen=1), stop_after=1)
        t_drop = time.monotonic()
        assert got and procs, "rg 가 안 떴다 — 시험 전제가 깨졌다"
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and (procs[0].poll() is None or not events[0].is_set()):
            time.sleep(0.02)
    assert events[0].is_set(), "끊긴 요청의 표식이 안 섰다"
    assert procs[0].poll() is not None, "rg 자식이 살아 있다"
    assert time.monotonic() - t_drop < 3


# ── 접두·범위 ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("q,tab,want", [
    ("Foo", "all", {"jump", "name", "list", "text", "doc", "talk", "session", "code", "branch"}),
    ("#Foo", "all", {"jump", "name"}),
    # 이슈 #1435 D5: 대문자로 시작하는 `@` 는 화면 이름에 코드 본문(애너테이션)을 더한다 — 본문 색인(`text`)은 안 돈다.
    # 창의 칩은 이 꼴을 전체 탭으로 보낸다(`web/search.js` `prefix()`). 이름 탭으로 오면 이름만이다.
    ("@foo", "all", {"jump", "name"}),
    ("@Foo", "all", {"jump", "name", "code", "branch"}),
    ("@Scheduled", "all", {"jump", "name", "code", "branch"}),
    ("@Scheduled", "name", {"name"}),
    ("@Scheduled", "body", {"code", "branch"}),
    # 이슈 #1722 D10: 파일 탭(경로 접두 `/` 도 파일 탭이다)은 브랜치 기여자를 줄 없이 안 본 곳(`note`)만 내게 띄운다
    ("/Foo", "all", {"jump", "name", "branch"}),
    ("?Foo", "all", {"jump", "name", "text"}),
    ("~Foo", "all", {"jump", "talk", "session"}),
    (">설정", "all", {"jump", "name", "list"}),
    ('"new Foo("', "all", {"jump", "code", "text", "branch"}),
    ("Foo", "rec", {"name", "text"}),
    ("Foo", "body", {"text", "code", "branch"}),
    ("Foo", "name", {"name"}),
    ("Foo", "file", {"name", "branch"}),
    ("Foo", "act", {"name", "list"}),
    ("Foo", "talk", {"talk", "session"}),
    ("Foo", "doc", {"name", "doc"}),                 # 문서 제목은 이름 색인, 문서·절 행은 문서 기여자(이슈 #2203)
    ("#Foo", "rec", set()),
    # 옛 탭 이름은 새 이름으로 읽는다(UX 결정 42)
    ("Foo", "console", {"name", "text"}),
    ("Foo", "text", {"text", "code", "branch"}),
    ("Foo", "type", {"name"}),
])
def test_prefix_selects_contributors(q, tab, want):
    assert searchstream.select(searchq.parse(q), tab) == want


def test_prefix_reaches_the_route():
    with LiveConsole() as lc:
        _s, got = _stream(lc, _url("~아무거나"))
    assert sorted(ch["contrib"] for _t, ch in got) == ["jump", "session", "talk"]


def test_stale_symbol_rows_carry_ref_and_stale(corpus):
    """심볼 원천이 새 develop 을 아직 못 지었으면 이름 행은 옛 심볼 파일의 SHA 로 열리고 `stale`·`ref`·꼬리가 선다
    (#1409 T5 — 1단계의 symbol 기여자 몫을 이름 기여자가 잇는다)."""
    from test_namesrc import _git, _java, build_names
    build_names()
    old = corpus["develop"]
    p = corpus["edge"] / "webapp-manager/src/main/java/com/inswave/edgesquare/NewThing.java"
    p.write_text(_java("NewThing"), encoding="utf-8")
    _git(corpus["edge"], "add", "-A")
    _git(corpus["edge"], "commit", "-q", "-m", "new")
    sync_index(["names"])
    lines = [json.loads(b) for b in searchstream.response("#StartManagerSpringConfig")]
    name = next(ch for ch in lines if ch["contrib"] == "name")
    row = next(it for it in name["items"] if it["title"] == "StartManagerSpringConfig")
    assert row["stale"] is True and row["ref"] == old and row["line"] == 3
    assert row["href"].startswith(f"/code/edge/{old}/blob/") and old[:8] in row["tail"]
    assert row["kind"] == "type"


# ── 그물: 흘려보내기는 아무것도 짓지 않는다(설계 9.2) ─────────────────────────────

def test_stream_does_not_build_anything(monkeypatch, tmp_path):
    """`test_search_still_does_not_build_snapshot` 과 같은 기제 — 짓는 쪽을 기록 대역으로 막고, 같은 기제로
    부르는 쪽(`textindex.search`, latest-develop `grep_dir`)이 불렸음을 함께 잰다. 대비가 없으면 빈 목록은
    아무것도 뜻하지 않는다."""
    latest = tmp_path / "latest-develop"
    latest.mkdir()
    (latest / "a.txt").write_text("needle\n", encoding="utf-8")
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(latest))
    monkeypatch.setattr(search.gitlog, "resolve", lambda *a, **kw: "0" * 40)
    index_docs([dict(kind="issue", key="i:1", title="needle 이슈", label="#1 needle 이슈", href="/issues/1")])
    built = []
    for mod, name in ((codecache, "snapshot"), (codecache, "load"), (symbols, "build"), (symbols, "ensure"),
                      (indexer, "sync_once"), (indexer, "connect_rw"), (talk, "refresh")):
        monkeypatch.setattr(mod, name, lambda *a, _n=name, **kw: built.append(_n))
    asked, grepped = [], []
    real_search = textindex.search
    monkeypatch.setattr(textindex, "search",
                        lambda q, **kw: asked.append(tuple(kw["kinds"])) or real_search(q, **kw))
    real_grep = codecache.grep_dir
    monkeypatch.setattr(codecache, "grep_dir",
                        lambda root, q, **kw: grepped.append(root) or real_grep(root, q, **kw))
    with LiveConsole() as lc:
        _s, got = _stream(lc, _url("needle"))
    assert {ch["contrib"] for _t, ch in got} >= {"text", "code"}
    assert asked, "textindex.search 가 안 불렸다 — 대비가 안 선다"
    assert str(latest) in grepped, "latest-develop rg 가 안 불렸다 — 대비가 안 선다"
    assert built == [], built



def test_code_rows_put_source_before_docs(monkeypatch, tmp_path):
    """코드 본문 행은 경로 등급 차례다(이슈 #1435 설계 D1·D3) — 사전순이면 `docs/` 가 `m/src/main` 보다 앞선다."""
    latest = tmp_path / "latest-develop"
    for rel in ("docs/x.md", "m/src/main/X.java"):
        (latest / rel).parent.mkdir(parents=True, exist_ok=True)
        (latest / rel).write_text("class X { int ranktarget; }\n", encoding="utf-8")
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(latest))
    monkeypatch.setattr(search.gitlog, "resolve", lambda *a, **kw: "0" * 40)
    lines = [json.loads(b) for b in searchstream.response("ranktarget", "body")]
    code = next(ch for ch in lines if ch["contrib"] == "code")
    assert [it["tail"] for it in code["items"]] == ["m/src/main/X.java", "docs/x.md"]
    assert code["items"][0]["title"] == "…/src/main/X.java:1"

def test_annotation_query_finds_the_at_sign_in_code(monkeypatch, tmp_path):
    """`@Scheduled` 는 코드 본문에서 `@` 가 붙은 줄만 찾는다(이슈 #1435 D5) — 파서가 뗀 접두를 코드 갈래가 되붙인다.
    `@` 없는 `Scheduled` 만 든 문서는 안 나오고, 열 화면의 `q=` 도 `@Scheduled` 다."""
    latest = tmp_path / "latest-develop"
    for rel, body in (("m/src/main/Job.java", "class Job { @Scheduled(fixedDelay = 1) void run() {} }\n"),
                      ("docs/n.md", "Scheduled 잡 목록\n")):
        (latest / rel).parent.mkdir(parents=True, exist_ok=True)
        (latest / rel).write_text(body, encoding="utf-8")
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(latest))
    monkeypatch.setattr(search.gitlog, "resolve", lambda *a, **kw: "0" * 40)
    lines = [json.loads(b) for b in searchstream.response("@Scheduled", "all")]
    code = next(ch for ch in lines if ch["contrib"] == "code")
    assert [it["tail"] for it in code["items"]] == ["m/src/main/Job.java"]
    assert "q=%40Scheduled" in code["items"][0]["href"]


def test_contributor_deadlines():
    """기여자 마감(ms) — 계획 결정 9, symbol 은 1단계 이탈 90(결정 이력 32: 옛 심볼 파일 훑기 실측 p95 38ms 가
    20 에 늘 잘렸고, 빠른 줄 뒤에 뜨면 도착 p95 69ms). 바꾸면 실측(`tests/live/search_bench.py http`)의 실제 빠짐을 다시 재라.
    text·doc·talk 은 30 이었다 — 색인이 자라 사람이 친 말의 28%에서 본문 행이 빠져 100 으로 늘렸다(이슈 #20443)."""
    got = {c.name: c.deadline_ms for c in _REAL_CONTRIBUTORS}       # 넓히기 전 표
    # 2단계(#1409 계획 결정 5): name(20) 이 file(20)·symbol(90) 을 대신한다
    assert got == {"jump": 50, "name": 20, "list": 20, "text": 100, "doc": 100, "talk": 100, "session": 150, "code": 250,
                   "branch": 250}


def test_heavy_contributors_start_after_the_fast_lane(monkeypatch):
    """GIL 하나를 나눠 쓰므로 「한꺼번에 시작」 은 CPU 를 고르게 나누는 경주다 — 파이썬으로 도는 옛 심볼 훑기(실측
    CPU 27ms)가 같이 돌면 text·talk(CPU 7·16ms)가 마감 30ms 를 넘겼다(실측 85%). 빠른 줄(`FIRST`)이 끝나거나
    `FIRST_WAIT_MS` 가 지나야 나머지를 띄운다(계획 결정 이력 34)."""
    started = {}

    def mk(name, sleep):
        def fn(ctx):
            started[name] = time.monotonic()
            time.sleep(sleep)
            return _rows(name), None, None
        return fn

    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        (_fake("text", mk("text", 0.05)), _fake("talk", mk("talk", 0.08)),
                         _fake("session", mk("session", 0))))
    monkeypatch.setattr(searchstream, "FIRST_WAIT_MS", 2000)
    with LiveConsole() as lc:
        _s, got = _stream(lc, _url("abc"))
    assert sorted(ch["contrib"] for _t, ch in got) == ["session", "talk", "text"]
    assert started["session"] - max(started["text"], started["talk"]) >= 0.07   # 빠른 줄이 다 끝난 뒤


def test_name_and_jump_start_ahead_of_text_and_talk(monkeypatch):
    """#1409 결정 이력 52 — 마감이 가장 짧은 이름(20ms)이 text·talk 과 GIL 을 나누지 않게 머리(jump·name)를 먼저 띄운다.
    text·talk 은 머리가 끝나거나 `HEAD_WAIT_MS` 가 지나면 뜨고, 그 마감은 제가 뜬 때부터 센다(머리를 기다린 만큼 안 깎인다).
    머리가 없는 탭(본문)은 기다리지 않는다."""
    started, ended, deadline = {}, {}, {}

    def mk(name, sleep):
        def fn(ctx):
            started[name] = time.monotonic()
            deadline[name] = ctx.deadline
            time.sleep(sleep)
            ended[name] = time.monotonic()
            return _rows(name), None, None
        return fn

    # 이름은 제 손으로 끝나게 둔다(마감 1000ms). 마감 20ms 로 두면 `20 + GRACE_MS` 에 잘려 떠나는데, 그 시각과
    # 「뒤 갈래 시작 - 이름 시작」 을 벽시계 하한으로 대면 스레드가 뜨는 지연만큼 늘 모자랐다(#1499 실측 14/20 실패).
    # 그래서 시각 차가 아니라 사건 순서를 본다 — 이름이 돌려준 뒤에야 text·talk 이 시작한다.
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        (_fake("jump", mk("jump", 0.01)), _fake("name", mk("name", 0.06)),
                         _fake("text", mk("text", 0), 30), _fake("talk", mk("talk", 0), 30)))
    monkeypatch.setattr(searchstream, "HEAD_WAIT_MS", 2000)
    got = _chunks("abc")
    assert sorted(ch["contrib"] for ch in got) == ["jump", "name", "talk", "text"]
    assert min(started["text"], started["talk"]) >= ended["name"]                 # 이름이 끝난 뒤
    # 제 마감 30ms 가 제 시작부터 — 뜬 때(이름이 끝난 뒤)부터 세면 마감은 이름 끝 + 30ms 뒤고, 질의 시작부터 세면
    # 이름 끝(질의 시작 + 60ms)보다 앞이다. 스레드가 뜨는 지연에 안 걸리게 이름 끝을 기준으로 잰다.
    assert deadline["text"] - ended["name"] > 0.02 and deadline["talk"] - ended["name"] > 0.02
    # 머리를 오래 붙잡아도 HEAD_WAIT_MS 뒤엔 뜬다
    started.clear()
    monkeypatch.setattr(searchstream, "HEAD_WAIT_MS", 15)
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        (_fake("name", mk("name", 0.5), 1000), _fake("text", mk("text", 0), 30)))
    _chunks("abc")
    assert started["text"] - started["name"] < 0.3
    # 머리가 없는 탭은 그대로 한꺼번에
    started.clear()
    monkeypatch.setattr(searchstream, "HEAD_WAIT_MS", 2000)
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (_fake("text", mk("text", 0.2), 1000), _fake("talk", mk("talk", 0), 1000)))
    _chunks("abc")
    assert started["talk"] < ended["text"]                                          # text 를 기다리지 않았다


def test_fast_lane_waits_at_most_first_wait_ms(monkeypatch):
    """대화가 1초 걸려도 나머지는 `FIRST_WAIT_MS` 뒤에 뜬다(B5 — 늦은 갈래가 다른 갈래를 붙잡지 않는다)."""
    def slow(ctx):
        time.sleep(1.0)
        return _rows("늦음"), None, None

    def fast(ctx):
        return _rows("빠름"), None, None

    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (_fake("talk", slow, 3000), _fake("code", fast)))
    with LiveConsole() as lc:
        _s, got = _stream(lc, _url("abc"))
    assert [ch["contrib"] for _t, ch in got] == ["code", "talk"]
    assert got[1][0] - got[0][0] >= 0.5, got                  # 늦은 대화(1초)를 기다리지 않고 먼저 왔다


def test_talk_rows_reuse_session_metadata_for_a_short_while(monkeypatch):
    """대화 행의 세션 이름은 세션 제공자 `by_id` 에서 온다 — 개인 플러그인의 그 호출은 하위 에이전트 합을 매번 다
    훑어 한 번에 약 10ms 다(실측). 타자가 이어지는 동안 같은 세션을 다시 묻지 않게 `SESSION_MEMO_SEC` 동안 기억한다."""
    fake = fake_sessions(monkeypatch, rows=[{"session_id": "s1", "custom_title": "기억세션"}])
    index_docs([dict(kind=textindex.KIND_TALK, key="t:a", body="기억바늘 하나", label="기억바늘 하나",
                     meta={"sid": "s1"})])
    now = [1000.0]
    monkeypatch.setattr(searchstream, "_memo_clock", lambda: now[0])
    searchstream._SESSION_MEMO.clear()
    q = searchq.parse("기억바늘")
    for _ in range(2):
        ctx = searchstream._Ctx(q, "talk", False, searchstream._Shared(), time.monotonic() + 5)
        items, _asof, _err = searchstream._talk(ctx)
        assert [it["tail"] for it in items] == ["기억세션"]
    assert [c for c in fake.calls if c[0] == "by_id"] == [("by_id", ["s1"])]
    now[0] += searchstream.SESSION_MEMO_SEC + 1
    searchstream._talk(searchstream._Ctx(q, "talk", False, searchstream._Shared(), time.monotonic() + 5))
    assert len([c for c in fake.calls if c[0] == "by_id"]) == 2


def test_talk_names_come_from_the_light_method_when_the_provider_has_it(monkeypatch):
    """이름·링크만 필요한 자리다 — 제공자가 선택 메서드 `names_by_id` 를 가지면 하위 에이전트 합까지 세는 `by_id`
    (실측 CPU 58ms, 마감 30ms)를 부르지 않는다(이슈 #20443). 던지면 감싸개처럼 빈 값이고 행은 sid 앞자리로 남는다."""
    fake = fake_sessions(monkeypatch, rows=[{"session_id": "s1", "custom_title": "무거운길"}])
    index_docs([dict(kind=textindex.KIND_TALK, key="t:a", body="가벼운바늘 하나", label="가벼운바늘 하나",
                     meta={"sid": "s1"})])
    q = searchq.parse("가벼운바늘")

    def tails():
        searchstream._SESSION_MEMO.clear()
        ctx = searchstream._Ctx(q, "talk", False, searchstream._Shared(), time.monotonic() + 5)
        return [it["tail"] for it in searchstream._talk(ctx)[0]]
    fake.names_by_id = lambda ids: {"s1": {"session_id": "s1", "custom_title": "가벼운길"}}
    assert tails() == ["가벼운길"]
    fake.names_by_id = lambda ids: 1 / 0
    assert tails() == ["s1"]
    assert [c for c in fake.calls if c[0] == "by_id"] == []


def test_talk_keeps_found_rows_when_naming_sessions_outlives_the_deadline(monkeypatch):
    """색인이 이미 찾은 대화 행은 세션 이름을 읽다 마감을 넘겨도 버리지 않는다 — 이름 없이 sid 앞자리로 낸다
    (이슈 #20443: 라이브에서 대화 조각의 절반 넘게가 「마감 초과 · 0행」 이었다)."""
    fake = fake_sessions(monkeypatch, rows=[])
    index_docs([dict(kind=textindex.KIND_TALK, key="t:a", body="늦은바늘 하나", label="늦은바늘 하나",
                     meta={"sid": "abcdefgh-1"})])
    hold = threading.Event()
    fake.names_by_id = lambda ids: hold.wait(5) and {}
    searchstream._SESSION_MEMO.clear()
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (searchstream.Contributor("talk", 300, searchstream._talk),))
    try:
        got = _chunks("늦은바늘", "talk")
    finally:
        hold.set()
    assert [(c["contrib"], c["error"].startswith("마감"), [i["tail"] for i in c["items"]]) for c in got] == [
        ("talk", True, ["abcdefgh"])]


def test_text_keeps_found_rows_when_issue_words_outlive_the_deadline(monkeypatch):
    """상태 낱말을 읽다 마감을 넘겨도 색인이 찾은 행은 나간다 — 상태 낱말 칸만 빈다(이슈 #20443)."""
    index_docs([dict(kind=textindex.KIND_ISSUE, key="i:7", title="낱말바늘", body="", label="#7 낱말바늘",
                     meta={"state": "open"})])
    hold = threading.Event()
    monkeypatch.setattr(search, "issue_words", lambda hits: hold.wait(5) and {})
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (searchstream.Contributor("text", 300, searchstream._text),))
    try:
        got = _chunks("낱말바늘", "rec")
    finally:
        hold.set()
    assert [(c["contrib"], c["error"].startswith("마감"), [i["key"] for i in c["items"]]) for c in got] == [
        ("text", True, ["i:7"])]


def test_report_existence_check_uses_a_read_only_connection(monkeypatch):
    """검색 경로의 리포트 행 확인은 `tracker.connect()`(스키마·이관을 매번 돈다)를 부르지 않는다."""
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: (_ for _ in ()).throw(AssertionError("connect")))
    assert search._existing_reports([(1, 1)]) == set()


def test_highlight_offsets_stay_on_the_original_title_when_lower_changes_length():
    """`İ`.lower() 는 두 글자다 — 소문자 글에서 잰 자리를 그대로 쓰면 뒤 글자가 한 칸씩 밀린다(리뷰 지적 13)."""
    title = "İstanbul İİ 머지 큐"
    got = searchstream._hl(title, ["머지", "큐"])
    assert [title[a:b] for a, b in got] == ["머지", "큐"]
    got = searchstream._hl("İSTANBUL 지도", ["istanbul"])
    assert got == []                                          # 소문자 꼴이 `i̇stanbul` 이라 맞지 않는다(그대로)
    title = "Straße STRASSE"
    assert [title[a:b] for a, b in searchstream._hl(title, ["straße"])] == ["Straße"]
    assert searchstream._hl("ABC abc", ["bc"]) == [[1, 3]]


# ── 2단계 이름 기여자(#1409 T5) ────────────────────────────────────────────────

def _chunks(q, tab="all", **kw):
    return [json.loads(b) for b in searchstream.response(q, tab, **kw)]


def test_name_contributor_replaces_file_and_symbol(corpus):
    """계획 결정 5 — `file`·`symbol` 두 기여자 자리를 `name` 하나가 맡는다. 이름 행은 파일·코드 이름·이슈·화면을 한
    조각에 내고, 행마다 등급·빈틈·사본 칸이 선다(B1 의 서버 몫 — 한 순위 배열을 만들 칸이 다 있다)."""
    from test_namesrc import build_names
    names = [c.name for c in searchstream.CONTRIBUTORS]
    assert "file" not in names and "symbol" not in names and names[:2] == ["jump", "name"]
    assert searchstream.FIRST == {"jump", "name", "list", "text", "doc", "talk"}
    build_names()
    got = _chunks("StartManagerSpringConfig", cid="c1")
    name = next(ch for ch in got if ch["contrib"] == "name")
    kinds = {it["kind"] for it in name["items"]}
    assert "type" in kinds and "file" not in kinds, kinds        # .java 파일 행은 같은 경로의 타입 행으로 접힌다(결정 13)
    more = {it["kind"] for q in ("triage", "합격선", "emg_ts", "echo.interval")
            for ch in _chunks(q) if ch["contrib"] == "name" for it in ch["items"]}
    assert {"file", "issue", "table", "config"} <= more, more
    t = next(it for it in name["items"] if it["kind"] == "type")
    assert t["grade"] == 0 and t["gap"] == 0 and t["hl"] == [[0, len("StartManagerSpringConfig")]]
    assert name["asof"] and name["error"] is None and name["note"] is None
    assert not any(ch["contrib"] in ("file", "symbol") for ch in got)


def test_name_building_error_before_first_build():
    """첫 짓기 전이면 이름 기여자는 0행 + 「짓는 중」(계획 결정 1)."""
    got = _chunks("anything")
    name = next(ch for ch in got if ch["contrib"] == "name")
    assert name["items"] == [] and name["error"] == searchstream.NAME_BUILDING


def test_layout_note_rides_on_the_chunk(corpus):
    """자판 변환·오타 안내는 이름 조각의 `note` 칸에 실린다(계획 결정 10). 다른 조각의 `note` 는 null — 브랜치 조각과
    문서 조각만 늘 제 사정(`{"kind": "branch", …}`, 이슈 #1722 D7 · `{"kind": "doc", …}`, 이슈 #2203)을 싣는다."""
    from test_namesrc import build_names
    build_names()
    got = _chunks("ㅇㄷㅍ")
    name = next(ch for ch in got if ch["contrib"] == "name")
    assert name["note"] == {"kind": "layout", "from": "ㅇㄷㅍ", "to": "dev", "primary": True}
    assert all(ch["note"] is None for ch in got if ch["contrib"] not in ("name", "branch", "doc"))
    assert all(ch["note"]["kind"] == "branch" for ch in got if ch["contrib"] == "branch")
    typo = next(ch for ch in _chunks("StartMangerSpringConfig") if ch["contrib"] == "name")
    assert typo["note"]["kind"] == "typo" and typo["note"]["to"] == "StartManagerSpringConfig"


def test_url_paste_row(monkeypatch):
    """B24 주소 행(UX 결정 15) — 붙여 넣은 주소는 「이 주소 새 탭에서 열기」 바로 가기 행. 관제소 이슈 주소(콘솔
    포트)면 그 이슈 행도. 다른 포트의 `/issues/N`(남의 트래커)은 이슈 행을 내지 않는다. 주소가 아닌 글은 행이 없다."""
    c = tracker.connect()
    iid = tracker.create(c, "주소로 찾는 이슈", size="S")
    c.close()
    jump_rows = lambda q: next(ch for ch in _chunks(q) if ch["contrib"] == "jump")["items"]   # noqa: E731
    rows = jump_rows("http://192.0.2.43:28081/")
    assert [(r["kind"], r["title"], r["href"]) for r in rows] == [
        ("jump", searchstream.URL_TITLE, "http://192.0.2.43:28081/")]
    rows = jump_rows(f"https://192.0.2.8:{config.CONSOLE_PORT}/issues/{iid}")
    assert [r["href"] for r in rows] == [f"https://192.0.2.8:{config.CONSOLE_PORT}/issues/{iid}", f"/issues/{iid}"]
    assert rows[1]["title"].endswith("주소로 찾는 이슈")
    assert len(jump_rows(f"https://github.com/x/y/issues/{iid}")) == 1
    assert jump_rows("javascript:alert(1)") == [] and jump_rows("http ://x") == []


def test_record_vs_body_split():
    """계획 결정 4 — 본문 색인 행 가운데 제목에서 맞은 것(등급 0·1)은 기록 탭, 본문에서 맞은 것(2~4)은 본문 탭.
    전체 탭은 둘 다 낸다(화면이 `contrib`·`grade` 로 묶음을 가른다)."""
    index_docs([dict(kind="issue", key="i:1", title="갈래바늘 제목", label="#1 갈래바늘 제목", href="/issues/1"),
                dict(kind="issue", key="i:2", title="다른 이슈", body="본문 속 갈래바늘", label="#2", href="/issues/2")])
    by_tab = {}
    for tab in ("all", "rec", "body"):
        text = next(ch for ch in _chunks("갈래바늘", tab) if ch["contrib"] == "text")
        by_tab[tab] = {it["key"]: it["grade"] for it in text["items"]}
    assert set(by_tab["all"]) == {"i:1", "i:2"}
    assert list(by_tab["rec"]) == ["i:1"] and by_tab["rec"]["i:1"] <= 1
    assert list(by_tab["body"]) == ["i:2"] and by_tab["body"]["i:2"] >= 2


def test_new_tab_names_and_old_redirect_map():
    """UX 결정 7·42 — 새 창의 탭은 일곱(all·file·name·body·rec·talk·act), 옛 이름(text·console·type·symbol·screen)은
    새 이름으로 302 한다. 옛 `/search/hits` 와 지금 페이지는 옛 표(`search.TABS`)를 그대로 받는다."""
    assert [s for s, _l in search.WINDOW_TABS] == ["all", "file", "name", "body", "rec", "doc", "talk", "act"]
    assert search.OLD_TAB_REDIRECT == {"text": "body", "console": "rec", "type": "name", "symbol": "name",
                                       "screen": "name"}
    assert set(search.OLD_TAB_REDIRECT) == {s for s, _l in search.TABS} - {s for s, _l in search.WINDOW_TABS}
    assert search.old_tab_location("a b", "console") == "/search?q=a+b&tab=rec"
    assert search.old_tab_location("x", "name") is None and search.old_tab_location("x", "file") is None
    assert search.window_tab("symbol") == "name" and search.window_tab("nope") == "all"
    assert [s for s, _l in search.TABS] == ["all", "file", "type", "symbol", "screen", "text", "console", "talk"]


def test_old_hits_route_still_takes_old_tab_names():
    """옛 조각 `/search/hits` 는 옛 이름 그대로다 — 새 창 표를 더해도 깨지지 않는다."""
    c = tracker.connect()
    tracker.create(c, "옛조각바늘 이슈", size="S")
    c.close()
    sync_index(["tracker"])
    with LiveConsole() as lc:
        for tab in ("all", "console"):
            st, body = lc.get("/search/hits?" + urllib.parse.urlencode({"q": "옛조각바늘", "tab": tab}))
            assert st == 200 and "옛조각바늘 이슈" in body, tab


def test_name_deadline_20ms_cut_ratio_reported(monkeypatch):
    """이름 기여자 마감 20ms — 큰 대역 색인에서 마감이 오면 색인이 그때까지의 행으로 끊고(`cut`), 조각은
    「마감 20ms 초과」 error 를 단다(실측 하네스가 이 error 로 마감 걸린 비율을 센다)."""
    import nameindex
    items = [nameindex.Item(f"f:edge:d{i}/zq{i}x.txt", "file", "edge", f"zq{i}x.txt", f"d{i}/zq{i}x.txt",
                            f"d{i}/zq{i}x.txt", "/x", None, None, None, "") for i in range(60000)]
    ix = nameindex.NameIndex(items, asof="t")
    real = ix.search

    def slow(q, **kw):
        time.sleep(0.03)                                   # 마감(20ms)을 넘긴 뒤 들어간다
        return real(q, **kw)

    monkeypatch.setattr(ix, "search", slow)
    nameindex.publish(ix)
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        tuple(c for c in _REAL_CONTRIBUTORS if c.name == "name"))
    got = _chunks("zqx")
    name = got[0]
    assert name["contrib"] == "name"
    assert name["error"].startswith(searchstream.DEADLINE_ERROR.format(ms=20))
    res = real("zqx", deadline=time.monotonic() - 1)
    assert res.cut is True                                 # 색인 쪽 몫 — 마감이 지났으면 끊는다


def test_hard_deadline_name_chunk_says_building_before_first_publish(monkeypatch):
    """기동 직후 색인기가 짓는 동안 이름 기여자가 GIL 을 못 얻어 마감+틈을 넘기면 부르는 쪽이 대신 조각을 낸다 — 내건
    색인이 없으면 그 조각도 「짓는 중」 을 싣는다(화면 0건 원인, UX 결정 21). 내건 색인이 있으면 「마감」 만이다."""
    import nameindex

    def starved(ctx):
        time.sleep(0.3)
        return [], None, searchstream.NAME_BUILDING

    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (_fake("name", starved, 20),))
    (ch,) = _chunks("ㅇㄷㅍ")
    assert ch["error"] == f"{searchstream.DEADLINE_ERROR.format(ms=20)} · {searchstream.NAME_BUILDING}"
    nameindex.publish(nameindex.NameIndex([], asof="t"))
    (ch,) = _chunks("ㅇㄷㅍ")
    assert ch["error"] == searchstream.DEADLINE_ERROR.format(ms=20)


def test_name_prev_memo_is_kept_per_window(corpus, monkeypatch):
    """점진 좁히기(계획 T3) — 같은 창(cid)의 다음 글쇠는 직전 결과의 메모를 `prev` 로 넘긴다. 다른 창은 섞이지 않는다."""
    import nameindex
    from test_namesrc import build_names
    ix = build_names()
    seen = []
    real = ix.search
    monkeypatch.setattr(ix, "search", lambda q, **kw: seen.append((q, kw.get("prev"))) or real(q, **kw))
    for q, cid in (("Sta", "w1"), ("Star", "w1"), ("Star", "w2")):
        _chunks(q, cid=cid)
    assert seen[0][1] is None and seen[1][1] is not None and seen[2][1] is None
    assert seen[1][1].words == ("Sta",)


def test_name_prefix_kind_filter_reaches_rows_ranked_below_limit(monkeypatch):
    """`@`·`#` 접두 거르기는 색인 안에서 한다 — 상위 50 에서 자른 뒤 거르면 메서드 80개 아래의 화면이 사라졌다(#1409 리뷰
    재현: `@fooBar` → 0행). 반대 상태: `#fooBar` 는 메서드만, 접두 없는 질의는 메서드 50이 그대로."""
    import nameindex
    items = [nameindex.Item(key=f"s:edge:src/A{i}.java:1:fooBar{i:03d}", kind="name", sub="M", name=f"fooBar{i:03d}",
                            path=f"src/A{i}.java", href=f"/x/{i}") for i in range(80)]
    items.append(nameindex.Item(key="s:edge:ui/main.xml:1:fooBarScreenMain", kind="name", sub="screen",
                                name="fooBarScreenMain", path="ui/main.xml", href="/x/s"))
    nameindex.publish(nameindex.NameIndex(items, asof="t"))
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        tuple(c for c in searchstream.CONTRIBUTORS if c.name == "name"))   # 편 마감 그대로
    (ch,) = _chunks("@fooBar")
    assert [r["title"] for r in ch["items"]] == ["fooBarScreenMain"]
    (ch,) = _chunks("#fooBar")
    assert ch["items"] and {r["kind"] for r in ch["items"]} == {"method"}
    (ch,) = _chunks("fooBar")
    assert len(ch["items"]) == searchstream.LIMIT and "fooBarScreenMain" not in [r["title"] for r in ch["items"]]
