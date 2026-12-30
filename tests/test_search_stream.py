"""`/search/stream` — 기여자 흘려보내기(이슈 #1382 T6, 설계 4.5).

조각 한 줄이 기여자 하나다(`{contrib, gen, asof, done, error, items}`). 기여자들은 한꺼번에 시작해 끝나는
순서대로 조각을 내고(B5), 저마다 마감이 있다. 같은 `cid` 의 더 새 `gen`·쓰기 실패·생성기 닫힘이 표식을
세워 rg 자식까지 멈춘다. 팀 모드는 주인만의 기여자를 등록하지 않는다(9.3 팀 범위의 본문 몫).
"""
import http.client
import json
import os
import queue
import socket
import threading
import time
import urllib.parse

import pytest

import codecache
import config
import indexer
import nameindex
import search
import searchq
import searchscan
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
    """`(상태, [(도착 초, 조각)])` — 연결이 닫힐 때까지 줄마다 읽는다(빈 줄은 살아 있다는 표시, 끝 표시는 행이 없어 건너뛴다).
    `stop_after` 조각을 받으면 끊는다."""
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
        if not line.strip():
            continue
        ch = json.loads(line)
        if ch["contrib"] != searchstream.END_CONTRIB:
            got.append((time.monotonic() - t0, ch))
        if stop_after is not None and len(got) >= stop_after:
            sock.shutdown(socket.SHUT_RDWR)
            r.close()
            break
    conn.close()
    return r.status, got


_REAL_CONTRIBUTORS = searchstream.CONTRIBUTORS


@pytest.fixture(autouse=True)
def _roomy_soft(monkeypatch):
    """진짜 기여자의 먼저 보내는 때(20~250ms)를 넉넉히 편다 — 행의 칸을 보는 시험은 기여자마다 조각 하나를 본다. 부하
    걸린 기계에서 먼저 온 조각이 끼면 흔들린다. 그 동작 자체는 가짜 기여자로 때를 직접 주는 시험들이 본다."""
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        tuple(c._replace(soft_ms=max(c.soft_ms, 5000)) for c in searchstream.CONTRIBUTORS))


@pytest.fixture(autouse=True)
def _fresh_gens(monkeypatch):
    """낡은 요청 표식(`cid` → 가장 큰 `gen`)은 프로세스 전역이라, 같은 `cid` 를 더 큰 `gen` 으로 쓴 시험이 먼저 돌면 뒤 시험이
    204 를 받는다. xdist 의 `worksteal` 은 파일 안의 차례를 지키지 않는다(이슈 #20797, 큐 3526)."""
    monkeypatch.setattr(search, "_GENS", {})


def _fake(name, fn, soft_ms=1000):
    return searchstream.Contributor(name, soft_ms, fn)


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
    assert sorted(names) == sorted(c.name for c in searchstream.contributors() if c.name not in ("issue", "here"))   # 이슈 탭 전용, 이슈 목록에서 연 창 전용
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


# ── 흘려보내기·끝까지 찾기 ──────────────────────────────────────────────────────────────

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


def _lines(gen, end=False):
    """조각들 — 끝 표시는 `end` 를 줄 때만 든다."""
    got = [json.loads(x) for x in gen if x.strip()]
    return got if end else [c for c in got if c["contrib"] != searchstream.END_CONTRIB]


def test_a_finished_response_says_so(monkeypatch):
    """다 낸 응답은 끝 표시로 끝난다. 갈래가 져도 끝난 것이다. 밀려난 요청에는 없다 — 화면이 끊긴 것으로 읽는다."""
    def broken(ctx):
        raise RuntimeError("깨짐")

    monkeypatch.setattr(searchstream, "contributors", lambda: [
        searchstream.Contributor("text", 5000, broken), searchstream.Contributor("talk", 5000, lambda c: ([_r("a")], None, None))])
    got = _lines(searchstream.response("말", "all", gen=7), end=True)
    assert [c["contrib"] for c in got].count("end") == 1
    assert (got[-1]["contrib"], got[-1]["gen"], got[-1]["done"], got[-1]["items"]) == ("end", 7, True, [])
    cancel = threading.Event()
    cancel.set()
    assert _lines(searchstream.response("말", "all", cancel=cancel), end=True) == []


def _r(key, title=None):
    return searchstream.row(kind="log", key=key, title=title or key)


def _keys(ch):
    return [i["key"] for i in ch["items"]]


def test_slow_contributor_is_not_cut(monkeypatch):
    """먼저 보내는 때를 넘겨도 멈추지 않는다 — 모은 것을 `done: false` 로 먼저 내고, 끝나면 행 전부를 다시 낸다."""
    go = threading.Event()

    def slow(ctx):
        ctx.partial[:] = [_r("a", "먼저")]
        assert go.wait(5)
        assert not ctx.stop.is_set()
        return [_r("a", "먼저"), _r("b", "나중")], None, None
    monkeypatch.setattr(searchstream, "contributors", lambda: [searchstream.Contributor("text", 50, slow)])
    gen = searchstream.response("말", "all")
    early = json.loads(next(x for x in gen if x.strip()))
    go.set()                                                  # 먼저 온 조각을 받은 뒤에 끝낸다
    assert [(c["done"], _keys(c), c["error"]) for c in [early, *_lines(gen)]] == [
        (False, ["a"], None), (True, ["a", "b"], None)]


def test_no_partial_chunk_when_nothing_gathered(monkeypatch):
    """모은 행이 없으면 먼저 보낼 것도 없다 — 조각 하나. 먼저 보내는 때 전에 끝난 기여자도 하나다."""
    def slow(ctx):
        time.sleep(0.2)
        return [_r("a")], None, None

    def quick(ctx):
        ctx.partial.append(_r("q"))
        return [_r("q")], None, None

    monkeypatch.setattr(searchstream, "contributors", lambda: [
        searchstream.Contributor("text", 50, slow), searchstream.Contributor("talk", 1000, quick)])
    got = _lines(searchstream.response("말", "all"))
    assert sorted((c["contrib"], c["done"], _keys(c)) for c in got) == [("talk", True, ["q"]), ("text", True, ["a"])]


def test_beat_lines_while_waiting(monkeypatch):
    """끊긴 연결은 써 봐야 안다 — 기다리는 동안 빈 줄이 거듭 온다."""
    go = threading.Event()

    def slow(ctx):
        assert go.wait(5)
        return [_r("a")], None, None
    monkeypatch.setattr(searchstream, "BEAT_SEC", 0.05)
    monkeypatch.setattr(searchstream, "contributors", lambda: [searchstream.Contributor("text", 5000, slow)])
    gen = searchstream.response("말", "all")
    assert [next(gen) for _ in range(4)] == [b"\n"] * 4
    go.set()
    assert [c["contrib"] for c in _lines(gen)] == ["text"]


def _waiter(seen):
    """먼저 보낼 행 하나를 모으고 표식이 설 때까지 기다리는 기여자."""
    def fn(ctx):
        ctx.partial.append(_r("a"))
        if ctx.stop.wait(10):
            seen.set()
        return [_r("a")], None, None
    return fn


def test_closing_the_generator_stops_contributors(monkeypatch):
    """생성기를 닫으면(연결 끊김) 먼저 온 조각을 이미 낸 기여자에게도 표식이 선다."""
    seen = threading.Event()
    monkeypatch.setattr(searchstream, "contributors",
                        lambda: [searchstream.Contributor("text", 30, _waiter(seen))])
    gen = searchstream.response("말", "all")
    assert json.loads(next(x for x in gen if x.strip()))["done"] is False
    gen.close()
    assert seen.wait(1)


def test_cancel_after_the_early_chunk_stops_contributors(monkeypatch):
    """먼저 온 조각 뒤에 새 `gen` 이 오면(요청 표식) 더 쓰지 않고 그 기여자를 세운다."""
    seen, cancel = threading.Event(), threading.Event()
    monkeypatch.setattr(searchstream, "contributors",
                        lambda: [searchstream.Contributor("text", 30, _waiter(seen))])
    gen = searchstream.response("말", "all", cancel=cancel)
    assert json.loads(next(x for x in gen if x.strip()))["done"] is False
    cancel.set()
    assert _lines(gen) == []
    assert seen.wait(1)


def test_silent_disconnect_is_noticed_by_beat_lines(monkeypatch):
    """조각이 더 안 와도 끊긴 연결을 안다 — 빈 줄 쓰기가 실패해 생성기가 닫힌다."""
    seen = threading.Event()
    monkeypatch.setattr(searchstream, "BEAT_SEC", 0.05)
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (_fake("text", _waiter(seen), 30),))
    with LiveConsole() as lc:
        _s, got = _stream(lc, _url("abc"), stop_after=1)
        assert got[0][1]["done"] is False
        assert seen.wait(3), "끊긴 요청의 기여자가 표식을 못 받았다"


def test_rows_gathered_after_the_soft_time_still_come_early(monkeypatch):
    """먼저 보내는 때에 모은 행이 없던 갈래도 행이 생기는 대로 한 번 보낸다 — 원문 훑기는 첫 행이 늦다. 그 뒤 상한에 닿아도
    조각은 둘이다."""
    late, hold = threading.Event(), threading.Event()

    def slow(ctx):
        assert late.wait(5)
        ctx.partial[:] = [_r("a", "늦은 첫 행")]
        hold.wait(5)
        return list(ctx.partial), None, None

    monkeypatch.setattr(searchstream, "STOP_SEC", 2.0)
    monkeypatch.setattr(searchstream, "contributors", lambda: [searchstream.Contributor("text", 20, slow)])
    threading.Timer(0.3, late.set).start()
    got = _lines(searchstream.response("말", "all"))
    hold.set()
    assert [(c["done"], _keys(c), c["error"]) for c in got] == [
        (False, ["a"], None), (True, ["a"], searchstream.STOP_ERROR)]


def test_early_rows_are_sent_again_when_they_grow(monkeypatch):
    """오래 도는 갈래는 행이 는 만큼 다시 보낸다 — 첫 행 하나만 보인 채 끝을 기다리지 않는다. 안 늘었으면 다시 보내지 않는다."""
    def scan(ctx):
        ctx.partial[:] = [_r("a", "첫 행")]
        time.sleep(0.4)
        ctx.partial[:] = [_r("a", "첫 행"), _r("b", "둘째")]
        time.sleep(0.6)
        return list(ctx.partial), None, None

    monkeypatch.setattr(searchstream, "MORE_SEC", 0.05)
    monkeypatch.setattr(searchstream, "contributors", lambda: [searchstream.Contributor("text", 20, scan)])
    got = _lines(searchstream.response("말", "all"))
    assert [(c["done"], _keys(c)) for c in got] == [(False, ["a"]), (False, ["a", "b"]), (True, ["a", "b"])]


def test_stop_cap(monkeypatch):
    """안전 상한에 닿으면 그때까지 모은 행과 「2분까지만」 이다 — 표식을 보고 스스로 멈추는 기여자도, 표식을 못 보는
    기여자(부르는 쪽이 끊는다)도."""
    def stubborn(ctx):
        ctx.partial.append(_r("a", "앞 행"))
        time.sleep(1.5)
        return [_r("a", "앞 행"), _r("b", "늦은 행")], None, None

    def polite(ctx):
        ctx.partial.append(_r("m", "모은 행"))
        assert ctx.stop.wait(5)
        return list(ctx.partial) + [_r("n", "멈춘 뒤")], None, "덧붙은 오류"

    monkeypatch.setattr(searchstream, "STOP_SEC", 0.1)
    monkeypatch.setattr(searchstream, "contributors", lambda: [
        searchstream.Contributor("text", 5000, stubborn), searchstream.Contributor("talk", 5000, polite)])
    t0 = time.monotonic()
    got = {c["contrib"]: c for c in _lines(searchstream.response("말", "all"))}
    assert time.monotonic() - t0 < 1.0                                # 버티는 기여자(1.5초)를 기다리지 않았다
    assert searchstream.STOP_ERROR == "2분까지만 찾았다 — 일부만"
    assert (got["text"]["done"], _keys(got["text"]), got["text"]["error"]) == (True, ["a"], searchstream.STOP_ERROR)
    assert (got["talk"]["done"], _keys(got["talk"])) == (True, ["m", "n"])
    assert got["talk"]["error"] == f"{searchstream.STOP_ERROR} · 덧붙은 오류"


def test_stop_cap_gives_the_grace_even_when_the_loop_wakes_late(monkeypatch):
    """부르는 쪽이 상한보다 한참 늦게 깨도(부하) 표식을 세운 뒤 틈을 준다 — 상한 시각부터 재던 때는 세우자마자 잘랐다(이슈 #20670)."""
    real = queue.Queue

    class Late(real):
        def get(self, block=True, timeout=None):
            if self.empty():
                time.sleep(timeout or 0)
                if searchstream._clock() < late[0]:
                    time.sleep(0.2)                     # 상한을 틈보다 훨씬 넘겨 깬다
                    late[0] = 0
            return super().get(block, 0.02)

    def polite(ctx):
        ctx.partial.append(_r("m", "모은 행"))
        assert ctx.stop.wait(5)
        return list(ctx.partial) + [_r("n", "멈춘 뒤")], None, None

    late = [searchstream._clock() + 5]
    monkeypatch.setattr(searchstream.queue, "Queue", Late)
    monkeypatch.setattr(searchstream, "GRACE_MS", 150)
    monkeypatch.setattr(searchstream, "STOP_SEC", 0.05)
    monkeypatch.setattr(searchstream, "contributors", lambda: [searchstream.Contributor("talk", 5000, polite)])
    (ch,) = _lines(searchstream.response("말", "all"))
    assert (_keys(ch), ch["error"]) == (["m", "n"], searchstream.STOP_ERROR)


def test_stop_error_when_contributor_sees_the_cap_first():
    """색인은 상한(`ctx.deadline`)을 스스로 보고 멈춘다 — 기다리는 고리가 표식을 세우기 전에 돌아와도 「2분까지만」이 붙는다."""
    for left, want in ((-1, searchstream.STOP_ERROR), (60, None)):
        ctx = searchstream._Ctx(searchq.parse("말"), "all", False, None, time.monotonic() + left)
        out = queue.Queue()
        searchstream._run(searchstream.Contributor("text", 50, lambda c: (_rows("행"), None, None)), ctx, out)
        assert not ctx.timed_out and out.get_nowait()[3] == want


def test_stop_cap_partial_is_capped_at_limit(monkeypatch):
    """부르는 쪽이 대신 내는 `ctx.partial` 도 행 상한(`LIMIT`)을 넘지 않는다."""
    def hoarder(ctx):
        ctx.partial.extend(_rows(*(f"행{i}" for i in range(searchstream.LIMIT + 20))))
        time.sleep(1.5)
        return [], None, None

    monkeypatch.setattr(searchstream, "STOP_SEC", 0.1)
    monkeypatch.setattr(searchstream, "contributors", lambda: [searchstream.Contributor("text", 5000, hoarder)])
    (ch,) = _lines(searchstream.response("abc"))
    assert ch["error"] == searchstream.STOP_ERROR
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
    """읽다 끊으면(쓰기 실패) 생성기가 닫히며 표식이 서고, 도는 rg 자식이 죽는다 — 기여자가 끝나기를 기다리지
    않는다."""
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
    monkeypatch.setattr(searchstream, "select", lambda query, tab, drop=(), scope=None, buttons=False: {c.name for c in searchstream.CONTRIBUTORS})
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
    # 이슈 #20646: 정확히 찾기는 전체·이슈·기록·문서·대화 탭에 남는다 — 기록을 정확히 찾는 길이 그것뿐이다
    ('"new Foo("', "all", {"jump", "code", "text", "branch", "doc", "talk", "session"}),
    ('"new Foo("', "issue", {"jump", "issue"}),
    ('"new Foo("', "rec", {"text"}),
    ('"new Foo("', "doc", {"doc"}),
    ('"new Foo("', "talk", {"talk", "session"}),
    ('"new Foo("', "body", {"code", "branch"}),
    ("Foo", "issue", {"jump", "issue"}),
    ("#12", "issue", {"jump"}),                      # 번호는 바로 가기 행 하나
    ("Foo", "rec", {"name", "text"}),
    ("Foo", "body", {"code", "branch"}),             # 기록 본문은 이슈·기록 탭 몫이다(이슈 #20646)
    ("Foo", "name", {"name"}),
    ("Foo", "file", {"name", "branch"}),
    ("Foo", "act", {"name", "list"}),
    ("Foo", "talk", {"talk", "session"}),
    ("Foo", "doc", {"name", "doc"}),                 # 문서 제목은 이름 색인, 문서·절 행은 문서 기여자(이슈 #2203)
    ("#Foo", "rec", set()),
    # 옛 탭 이름은 새 이름으로 읽는다(UX 결정 42)
    ("Foo", "console", {"name", "text"}),
    ("Foo", "text", {"code", "branch"}),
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
    lines = _lines(searchstream.response("#StartManagerSpringConfig"))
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


def test_contributor_soft_times():
    """먼저 보내는 때(ms) — 이때까지 안 끝났으면 모은 것부터 낸다. 멈추는 때가 아니다(이슈 #20646). 첫 행이 늦지
    않게 하는 값이라 바꾸면 실측(`tests/live/search_bench.py http`)을 다시 재라."""
    got = {c.name: c.soft_ms for c in _REAL_CONTRIBUTORS}           # 넓히기 전 표
    assert got == {"jump": 50, "name": 20, "list": 20, "text": 100, "issue": 100, "here": 100, "doc": 100, "talk": 100, "session": 150, "code": 250,
                   "branch": 250}
    assert (searchstream.STOP_SEC, searchstream.BEAT_SEC) == (120, 0.5)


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
    """#1409 결정 이력 52 — 먼저 보내는 때가 가장 짧은 이름(20ms)이 text·talk 과 GIL 을 나누지 않게 머리(jump·name)를 먼저 띄운다.
    text·talk 은 머리가 끝나거나 `HEAD_WAIT_MS` 가 지나면 뜨고, 그 먼저 보내는 때는 제가 뜬 때부터 센다(머리를 기다린 만큼 안 깎인다).
    머리가 없는 탭(본문)은 기다리지 않는다."""
    started, ended, soft = {}, {}, {}

    def mk(name, sleep):
        def fn(ctx):
            started[name] = time.monotonic()
            soft[name] = ctx.soft
            time.sleep(sleep)
            ended[name] = time.monotonic()
            return _rows(name), None, None
        return fn

    # 이름은 제 손으로 끝나게 둔다. 시각 차를 벽시계 하한으로 대면 스레드가 뜨는 지연만큼 늘 모자랐다(#1499 실측 14/20
    # 실패). 그래서 시각 차가 아니라 사건 순서를 본다 — 이름이 돌려준 뒤에야 text·talk 이 시작한다.
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        (_fake("jump", mk("jump", 0.01)), _fake("name", mk("name", 0.06)),
                         _fake("text", mk("text", 0), 30), _fake("talk", mk("talk", 0), 30)))
    monkeypatch.setattr(searchstream, "HEAD_WAIT_MS", 2000)
    got = _chunks("abc")
    assert sorted(ch["contrib"] for ch in got) == ["jump", "name", "talk", "text"]
    assert min(started["text"], started["talk"]) >= ended["name"]                 # 이름이 끝난 뒤
    # 제 30ms 가 제 시작부터 — 뜬 때(이름이 끝난 뒤)부터 세면 이름 끝 + 30ms 뒤고, 질의 시작부터 세면 이름 끝(질의
    # 시작 + 60ms)보다 앞이다. 스레드가 뜨는 지연에 안 걸리게 이름 끝을 기준으로 잰다.
    assert soft["text"] - ended["name"] > 0.02 and soft["talk"] - ended["name"] > 0.02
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


def test_talk_sends_found_rows_while_sessions_are_still_being_named(monkeypatch):
    """색인이 이미 찾은 대화 행은 세션 이름을 읽는 동안 먼저 간다 — 이름 없이 sid 앞자리로(이슈 #20443). 끝 조각이
    이름을 단 행으로 갈음한다."""
    fake = fake_sessions(monkeypatch, rows=[])
    index_docs([dict(kind=textindex.KIND_TALK, key="t:a", body="늦은바늘 하나", label="늦은바늘 하나",
                     meta={"sid": "abcdefgh-1"})])
    hold = threading.Event()
    fake.names_by_id = lambda ids: (hold.wait(5), {})[1]
    searchstream._SESSION_MEMO.clear()
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (searchstream.Contributor("talk", 100, searchstream._talk),))
    gen = searchstream.response("늦은바늘", "talk")
    try:
        early = json.loads(next(x for x in gen if x.strip()))
    finally:
        hold.set()
    (last,) = _lines(gen)
    assert [(c["done"], c["error"], [i["tail"] for i in c["items"]]) for c in (early, last)] == [
        (False, None, ["abcdefgh"]), (True, None, ["abcdefgh"])]


def test_text_sends_found_rows_while_issue_words_are_still_being_read(monkeypatch):
    """상태 낱말을 읽는 동안 색인이 찾은 행이 먼저 간다 — 상태 낱말 칸만 비어 있다(이슈 #20443)."""
    index_docs([dict(kind=textindex.KIND_ISSUE, key="i:7", title="낱말바늘", body="", label="#7 낱말바늘",
                     meta={"state": "open"})])
    hold = threading.Event()
    monkeypatch.setattr(search, "issue_words", lambda hits: (hold.wait(5), {"i:7": "열림"})[1])
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (searchstream.Contributor("text", 100, searchstream._text),))
    gen = searchstream.response("낱말바늘", "all")
    try:
        early = json.loads(next(x for x in gen if x.strip()))
    finally:
        hold.set()
    (last,) = _lines(gen)
    assert [(c["done"], [(i["key"], i["tail"]) for i in c["items"]]) for c in (early, last)] == [
        (False, [("i:7", None)]), (True, [("i:7", "열림")])]
    assert early["error"] is None and searchstream.STOP_ERROR not in (last["error"] or "")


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
    return _lines(searchstream.response(q, tab, **kw))


def test_name_contributor_replaces_file_and_symbol(corpus):
    """계획 결정 5 — `file`·`symbol` 두 기여자 자리를 `name` 하나가 맡는다. 이름 행은 파일·코드 이름·이슈·화면을 한
    조각에 내고, 행마다 등급·빈틈·사본 칸이 선다(B1 의 서버 몫 — 한 순위 배열을 만들 칸이 다 있다)."""
    from test_namesrc import build_names
    names = [c.name for c in searchstream.CONTRIBUTORS]
    assert "file" not in names and "symbol" not in names and names[:2] == ["jump", "name"]
    assert searchstream.FIRST == {"jump", "name", "list", "text", "issue", "doc", "talk"}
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


def _text_grades(q, tab, **kw):
    text = next((ch for ch in _chunks(q, tab, **kw) if ch["contrib"] == "text"), None)
    return None if text is None else {it["key"]: it["grade"] for it in text["items"]}


def _split_docs():
    index_docs([dict(kind="issue", key="i:1", title="갈래바늘 제목", label="#1 갈래바늘 제목", href="/issues/1"),
                dict(kind="issue", key="i:2", title="다른 이슈", body="본문 속 갈래바늘", label="#2 다른 이슈", href="/issues/2"),
                dict(kind="log", key="l:9", body="기록 속 갈래바늘", label="#2 다른 이슈", href="/issues/2", meta={"iid": 2}),
                dict(kind="project", key="p:a", title="갈래바늘 프로젝트", label="갈래바늘 프로젝트", href="/projects/a"),
                dict(kind="project", key="p:b", title="딴 프로젝트", body="요지에 갈래바늘", label="딴 프로젝트", href="/projects/b")])


def test_record_tab_has_titles_and_bodies_without_issues():
    """이슈 #20646 — 기록 탭은 리포트·프로젝트·회의록의 제목과 본문이고 이슈·이슈 기록은 없다(이슈 탭 몫). 본문 탭은 본문 색인을
    묻지 않는다. 전체 탭은 그대로 모두 낸다."""
    _split_docs()
    assert set(_text_grades("갈래바늘", "all")) == {"i:1", "i:2", "l:9", "p:a", "p:b"}
    rec = _text_grades("갈래바늘", "rec")
    assert set(rec) == {"p:a", "p:b"} and rec["p:a"] <= 1 and rec["p:b"] == 2
    assert _text_grades("?갈래바늘", "all") == rec                      # 접두 `?` 는 기록 탭이다
    assert _text_grades("갈래바늘", "body") is None


def test_all_tab_drops_split_titles_by_issue_and_record_and_bodies_by_body():
    """전체 탭의 「이슈」「기록」은 제목 행을, 「본문」은 본문 행을 끈다 — 셋을 따로 끌 수 있고 하나만 남아도 그 행은 나온다."""
    _split_docs()
    got = {x: set(_text_grades("갈래바늘", "all", drop=x) or ())
           for x in ("issue", "rec", "body", "issue,rec", "issue,body", "rec,body", "issue,rec,body")}
    assert got == {"issue": {"i:2", "l:9", "p:a", "p:b"}, "rec": {"i:1", "i:2", "l:9", "p:b"}, "body": {"i:1", "p:a"},
                   "issue,rec": {"i:2", "l:9", "p:b"}, "issue,body": {"p:a"}, "rec,body": {"i:1"}, "issue,rec,body": set()}
    q = searchq.parse("갈래바늘")
    assert "text" in searchstream.select(q, "all", frozenset({"issue", "rec"}))
    assert "text" not in searchstream.select(q, "all", frozenset({"issue", "rec", "body"}))
    assert "name" in searchstream.select(q, "all", frozenset({"file", "name", "rec", "doc", "act"}))    # 이슈 제목은 이름 색인에도 있다


def test_split_index_reads_keep_grade_order_when_cut(monkeypatch):
    """한 갈래의 제목만 끄면 색인을 둘로 나눠 묻는다 — 이은 뒤 상한에서 자르므로 등급이 앞선 행이 먼저다."""
    index_docs([dict(kind="issue", key=f"i:{n}", title="딴 이슈", body="나눔바늘", label=f"#{n} 딴 이슈") for n in range(1, 6)]
               + [dict(kind="project", key="p:a", title="나눔바늘", label="나눔바늘")])
    monkeypatch.setattr(searchstream, "LIMIT", 3)
    text = next(ch for ch in _chunks("나눔바늘", drop="issue") if ch["contrib"] == "text")
    assert len(text["items"]) == 3 and text["items"][0]["key"] == "p:a"


def test_name_rows_follow_the_issue_and_record_split(corpus):
    """이름 색인의 이슈 제목도 같은 칸을 따른다 — 기록 탭에는 없고, 전체 탭에서 「이슈」를 끄면 빠지고 「기록」을 꺼도 남는다."""
    from test_namesrc import build_names
    build_names()

    def kinds(tab, **kw):
        ch = next((c for c in _chunks("합격선", tab, **kw) if c["contrib"] == "name"), None)
        return {it["kind"] for it in (ch or {"items": []})["items"]}

    assert "issue" in kinds("all") and "issue" in kinds("all", drop="rec")
    assert "issue" not in kinds("all", drop="issue") and "issue" not in kinds("rec")


# ── 이슈 탭(이슈 #20646) ───────────────────────────────────────────────────────

def _made(*titles):
    c = tracker.connect()
    try:
        return [tracker.create(c, t, size="S") for t in titles]
    finally:
        c.close()


def _issue_chunk(q, **kw):
    return next(ch for ch in _chunks(q, "issue", **kw) if ch["contrib"] == "issue")


def _log_doc(lid, iid, title, body, **kw):
    return dict(kind="log", key=f"l:{lid}", body=body, label=f"#{iid} {title}", href=f"/issues/{iid}", meta={"iid": iid}, **kw)


def test_issue_tab_folds_many_logs_into_one_row():
    """한 이슈의 기록 200개가 모두 맞아도 그 이슈는 한 줄이고, 기록 하나만 맞은 다른 이슈도 선다."""
    a, b = _made("말 많은 이슈", "말 적은 이슈")
    index_docs([_log_doc(1, b, "말 적은 이슈", "접힘바늘 하나", at="2026-01-01")]
               + [_log_doc(10 + n, a, "말 많은 이슈", f"접힘바늘 {n}", at="2026-02-01") for n in range(200)])
    rows = _issue_chunk("접힘바늘")["items"]
    assert sorted(r["key"] for r in rows) == sorted([f"i:{a}", f"i:{b}"])
    assert {r["kind"] for r in rows} == {"issue"} and all(r["grade"] >= searchstream.ISSUE_BODY for r in rows)
    r = next(r for r in rows if r["key"] == f"i:{b}")
    assert (r["title"], r["loc"], r["href"], r["tail"]) == ("말 적은 이슈", "기록 · 접힘바늘 하나", f"/issues/{b}", "열림")


def test_issue_tab_title_wins_and_done_issues_stay():
    """제목과 본문이 다 맞은 이슈는 제목 쪽 한 줄이다. 끝난 이슈도 나온다."""
    (a,) = _made("둘다바늘 제목")
    c = tracker.connect()
    b = tracker.create(c, "끝난 이슈", size="S", state="done")
    c.close()
    index_docs([dict(kind="issue", key=f"i:{a}", title="둘다바늘 제목", body="둘다바늘 본문", label=f"#{a} 둘다바늘 제목", meta={"state": "open"}),
                _log_doc(5, a, "둘다바늘 제목", "둘다바늘 기록"),
                dict(kind="issue", key=f"i:{b}", title="끝난 이슈", body="여기 둘다바늘", label=f"#{b} 끝난 이슈", meta={"state": "done"})])
    rows = _issue_chunk("둘다바늘")["items"]
    assert [(r["key"], r["grade"] < searchstream.ISSUE_BODY) for r in rows] == [(f"i:{a}", True), (f"i:{b}", False)]
    assert rows[0]["loc"] is None and rows[0]["hl"] == [[0, 4]] and rows[0]["tail"] == "열림"
    assert rows[1]["loc"].startswith("본문 · ") and rows[1]["tail"] == "완료"


def test_issue_tab_skips_issues_that_are_gone():
    """색인이 따라오기 전에 지운 이슈는 열 화면이 없다 — 줄을 세우지 않는다."""
    (a,) = _made("남은 이슈")
    index_docs([_log_doc(1, a, "남은 이슈", "지움바늘"), _log_doc(2, 99999, "(지워진 이슈)", "지움바늘")])
    assert [r["key"] for r in _issue_chunk("지움바늘")["items"]] == [f"i:{a}"]


def test_issue_tab_title_rows_do_not_push_out_body_rows(monkeypatch):
    """제목 맞음이 상한을 채워도 본문 묶음이 비지 않는다. 상한 밖 제목 맞음이 본문 쪽에 다시 서지도 않는다."""
    ids = _made(*[f"가득바늘 {n}" for n in range(5)], "본문만 맞는 이슈")
    index_docs([_log_doc(n, i, "가득바늘", "가득바늘") for n, i in enumerate(ids[:5], 1)] + [_log_doc(9, ids[5], "본문만 맞는 이슈", "가득바늘")])
    monkeypatch.setattr(searchstream, "LIMIT", 3)
    rows = _issue_chunk("가득바늘")["items"]
    assert [r["grade"] < searchstream.ISSUE_BODY for r in rows] == [True, True, True, False] and rows[3]["key"] == f"i:{ids[5]}"


def test_issue_tab_says_when_the_index_was_cut(monkeypatch):
    """색인이 상한에서 끊으면 접힌 이슈가 50 아래라도 「더 있다」 — 뒤쪽 기록에만 맞은 이슈가 소리 없이 빠지지 않게."""
    (a,) = _made("말 많은 이슈")
    index_docs([_log_doc(n, a, "말 많은 이슈", "상한바늘") for n in range(1, 6)])
    assert _issue_chunk("상한바늘")["error"] is None
    monkeypatch.setattr(searchstream, "ISSUE_HITS", 5)
    ch = _issue_chunk("상한바늘")
    assert len(ch["items"]) == 1 and search.INDEX_CUT_NOTICE in ch["error"]


def test_issue_tab_sends_titles_before_the_index_answers(monkeypatch):
    """제목은 찾는 대로 먼저 간다 — 본문 색인을 읽는 동안 빈 목록을 보이지 않는다."""
    (a,) = _made("먼저바늘")
    hold = threading.Event()
    real = textindex.search
    monkeypatch.setattr(textindex, "search", lambda *x, **k: (hold.wait(5), real(*x, **k))[1])
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (searchstream.Contributor("issue", 50, searchstream._issue),))
    gen = searchstream.response("먼저바늘", "issue")
    try:
        early = json.loads(next(x for x in gen if x.strip()))
    finally:
        hold.set()
    _lines(gen)
    assert early["done"] is False and [r["key"] for r in early["items"]] == [f"i:{a}"]


def test_issue_tab_asks_the_index_deep_enough(monkeypatch):
    seen = {}
    real = textindex.search
    monkeypatch.setattr(textindex, "search", lambda q, **k: (seen.update(k), real(q, **k))[1])
    _made("아무 이슈")
    _issue_chunk("깊이바늘")
    assert (seen["kinds"], seen["limit"], seen["body_k"]) == (("issue", "log"), 400, 2000)


def test_issue_number_is_a_jump_row_in_the_issue_tab():
    (a,) = _made("번호로 여는 이슈")
    (ch,) = _chunks(f"#{a}", "issue")
    assert ch["contrib"] == "jump" and ch["items"][0]["key"].startswith("jump:issue") and ch["items"][0]["href"] == f"/issues/{a}"


def test_exact_query_stays_in_all_and_issue_tabs():
    """정확히 `"…"` 는 붙은 구만 — 전체 탭과 이슈 탭에서 기록 행이 나온다. 낱말이 떨어진 글과 느슨한 제목 맞춤은 빠진다."""
    a, b, far, near = _made("기록 이슈", "흩어진 이슈", "묶음 메뉴 거꾸로", "큰 메뉴 묶음 손질")
    index_docs([_log_doc(1, a, "기록 이슈", "여기 메뉴 묶음 이야기"), _log_doc(2, b, "흩어진 이슈", "메뉴 하나와 묶음 하나")])
    text = next(ch for ch in _chunks('"메뉴 묶음"', "all") if ch["contrib"] == "text")
    assert [r["key"] for r in text["items"]] == ["l:1"]
    rows = _issue_chunk('"메뉴 묶음"')["items"]
    assert [(r["key"], r["grade"] < searchstream.ISSUE_BODY) for r in rows] == [(f"i:{near}", True), (f"i:{a}", False)]


def _name_issues(monkeypatch, *pairs):
    items = [nameindex.Item(f"i:{i}", "rec", "issue", title, "", f"#{i}", f"/issues/{i}") for i, title in pairs]
    monkeypatch.setattr(nameindex, "_CURRENT", nameindex.NameIndex(items))


def test_issue_tab_shows_titles_only_the_name_index_matches(monkeypatch):
    """초성·자판 변환은 이름 색인만 맞힌다 — 전체 탭에 나오는 그 이슈가 이슈 탭에도 선다. 둘 다 맞힌 이슈는 한 줄이고
    앞자리(nearfind)다. 제목 묶음에 선 이슈는 본문 묶음에 다시 서지 않는다."""
    both, named = _made("ㄱㅅㅊ 적어 둔 것", "통합 검색창 손질")
    _name_issues(monkeypatch, (both, "ㄱㅅㅊ 적어 둔 것"), (named, "통합 검색창 손질"))
    index_docs([_log_doc(1, named, "통합 검색창 손질", "ㄱㅅㅊ 이야기")])
    rows = _issue_chunk("ㄱㅅㅊ")["items"]
    assert [r["key"] for r in rows] == [f"i:{both}", f"i:{named}"]
    r = rows[1]
    assert rows[0]["grade"] < r["grade"] < searchstream.ISSUE_BODY
    assert (r["kind"], r["title"], r["href"], r["tail"]) == ("issue", "통합 검색창 손질", f"/issues/{named}", "열림")
    assert r["hl"] and r["title"][r["hl"][0][0]] == "검"


def test_issue_tab_name_matches_are_off_for_exact_and_buttons(monkeypatch):
    (a,) = _made("통합 검색창 손질")
    _name_issues(monkeypatch, (a, "통합 검색창 손질"))
    assert [r["key"] for r in _issue_chunk("ㄱㅅㅊ")["items"]] == [f"i:{a}"]
    assert _issue_chunk('"ㄱㅅㅊ"')["items"] == []
    assert _issue_chunk("ㄱㅅㅊ", opts=searchstream.parse_opts({"w": ["1"]}))["items"] == []


def test_issue_rows_is_a_pure_fold():
    """행 짓기는 인자만 본다(단추 훑기도 같이 쓴다) — 내 글로 맞은 제목은 그 글이 둘째 칸, `skip` 은 어느 쪽에도 안 선다,
    느슨하게 맞은 제목은 느슨한 글로 칠한다."""
    import nearfind
    import widefind
    near = nearfind.Near((nearfind.NearRow(3, "알림 설정", "진행", 1, widefind.SaidLine("알림이 늦다", "", "chat")),
                          nearfind.NearRow(4, "대화 창", "열림", 2, None)), "대화 창", ())
    hit = lambda kind, key, iid, grade, snip: textindex.Hit(kind, key, f"#{iid} 이슈 {iid}", f"/issues/{iid}", snip, "2026-01-02",   # noqa: E731
                                                            grade, 0.0, 1, {"iid": iid} if kind == "log" else {"state": "open"})
    hits = [hit("log", "l:1", 3, 2, "x"), hit("issue", "i:5", 5, 2, "다섯"), hit("log", "l:2", 5, 3, "뒤"), hit("log", "l:3", 6, 2, "여섯"),
            hit("log", "l:4", 7, 2, "일곱")]
    rows = searchstream.issue_rows(near, hits, {"i:3": "예약 12-13", "i:6": "완료"}, ["대화창"], skip={7})
    assert [(r["key"], r["title"], r["grade"], r["loc"], r["tail"], r["when"]) for r in rows] == [
        ("i:3", "알림 설정", 1, "내 글 · 알림이 늦다", "예약 12-13", None), ("i:4", "대화 창", 2, None, "열림", None),
        ("i:5", "이슈 5", 12, "본문 · 다섯", None, "2026-01-02"), ("i:6", "이슈 6", 12, "기록 · 여섯", "완료", "2026-01-02")]
    assert rows[1]["hl"] == [[0, 2], [3, 4]]


# ── 화면 안 — 지금 목록의 이슈(이슈 #20646) ────────────────────────────────────────

def _here_chunk(q, tab="page", **kw):
    """`here` 조각 하나 — 기여자가 자기 스레드에서 도는 진짜 길로 받는다."""
    (ch,) = [c for c in _chunks(q, tab, here="issues", **kw) if c["contrib"] == "here"]
    assert ch["error"] is None and ch["done"] is True
    return ch


def _list_count(q, asked=False):
    """이슈 목록(만든 순) 필터 칸이 그 글로 내는 수 — `web/issuefind.js` `count` 와 같은 셈(표의 전체 수 + 제목 층)."""
    import re

    import made_view
    code, html = made_view.render_rows({"view": ["made"], "q": [q], **({"asked": ["1"]} if asked else {})})
    assert code == 200, html
    near = re.search(r'data-xname="(\d+)"', html)
    return int(re.search(r'data-wd-total="(\d+)"', html).group(1)) + (int(near.group(1)) if near else 0)


@pytest.fixture
def here_world():
    """저장소 둘과 안 정한 이슈, 끝난 이슈, 내 글이 간 이슈, 이슈 둘짜리 일 하나. 보는 저장소는 시험이 `ui.set_scope` 로 심는다."""
    import datetime as dt

    import myreq_data as d
    import ui
    now = dt.datetime.now().replace(microsecond=0)
    ui.clear_scope()
    c = tracker.connect()
    w = {}
    try:
        for i in range(12):                                    # 번호가 두 자리로 올라가게 — 앞자리 맞춤이 일의 구성원을 우연히 걸지 않게
            tracker.create(c, f"채움 {i}", size="S")
        w["exact"] = tracker.create(c, "감사로그 쪽 넘김", size="S", tags="repo:edge")
        w["done"] = tracker.create(c, "감사 로그가 느리다", size="S", tags="repo:edge", state="done")
        w["other"] = tracker.create(c, "감사 로그 시험", size="S", tags="repo:claude")
        w["said"] = tracker.create(c, "표가 길다", size="S", tags="repo:edge")
        w["split"] = tracker.create(c, "검색 창에서 이슈 열기", size="S", tags="repo:edge", state="done")
        w["first"] = tracker.create(c, "일의 처음 너구리", size="S", tags="repo:edge", state="done")
        w["kid"] = tracker.create(c, "이어 생긴 너구리", size="S", tags="repo:edge", state="done", parent_id=w["first"])
        d.chat(c, w["said"], d.stamp(now, 30), d.SID, "c0000a1a1", "감사로그 표가 잘린다")
        d.chat(c, w["done"], d.stamp(now, 20), d.SID, "c0000b1b1", "이것도 봐 줘")
    finally:
        c.close()
    yield w
    ui.clear_scope()


@pytest.mark.parametrize("asked", [False, True])
@pytest.mark.parametrize("scope", [None, "edge", ""])
def test_here_counts_what_the_list_shows(here_world, scope, asked):
    """「화면 안」의 수는 끝 줄을 누른 뒤 목록이 말하는 수다 — 보는 저장소와 「내 요청」 칩으로 좁힌 채, 끝난 이슈·느슨한 맞음·내 글로
    맞은 것까지. 번호가 섞인 글은 목록처럼 그 일의 이슈가 모두 걸린다."""
    import ui
    ui.set_scope(scope, None)
    for q in ("감사로그", "감사로그를", "이슈검색", "너구리", f"너구리 {here_world['first']}", f"이슈검색 {here_world['first']}",
              '"감사 로그"', '"감사로그"', "없는말이다", "감사 ", "%"):
        ch = _here_chunk(q, asked=asked)
        assert ch["note"] == {"kind": "here", "n": _list_count(q, asked)}, q
        assert len(ch["items"]) == ch["note"]["n"], q


def test_here_count_holds_on_the_work_tab_too(here_world):
    """작업 탭(차례별)도 같은 이슈를 세운다 — 행과 제목 층의 이슈가 겹침 없이 `n` 건이다. 사슬로 접힌 행은 한 줄에 이슈 여럿이라
    칸 안 수(행 수)가 그만큼 작다."""
    import re

    import flow_view
    import ui
    ui.set_scope("edge", None)
    for q, folded in (("감사로그", 0), ("감사로그를", 0), ("이슈검색", 0), ("너구리", 1), ("없는말이다", 0)):
        for asked in (False, True):
            html = flow_view.render_list_fragment("T", q=q, asked=asked)
            rows = [ids.split() for ids in re.findall(r'data-ids="([^"]*)"', html)]
            n = _here_chunk(q, asked=asked)["note"]["n"]
            assert sum(map(len, rows)) == n and len(rows) == n - (folded if n else 0), (q, asked)


def test_here_narrows_by_repo_and_asked(here_world):
    """수만이 아니라 어느 이슈인가 — 다른 저장소 이슈는 빠지고, 칩이 켜지면 내 글이 간 이슈만 남는다."""
    import ui
    w = here_world
    keys = lambda **kw: {r["key"] for r in _here_chunk("감사로그", **kw)["items"]}      # noqa: E731
    want = lambda *ns: {f"i:{w[n]}" for n in ns}                                        # noqa: E731
    assert keys() == want("exact", "done", "other", "said")
    ui.set_scope("edge", None)
    assert keys() == want("exact", "done", "said")
    assert keys(asked=True) == want("done", "said")
    ui.set_scope("edge", "claude")                              # 잠시 보기가 이긴다
    assert keys() == want("other")


def test_here_rows_look_like_issue_tab_title_rows(here_world):
    w = here_world
    rows = {r["key"]: r for r in _here_chunk("감사로그")["items"]}
    tab = {r["key"]: r for r in _issue_chunk("감사로그")["items"]}
    assert rows == tab and set(rows[f"i:{w['done']}"]) == ROW_KEYS
    r = rows[f"i:{w['done']}"]
    assert (r["kind"], r["href"], r["tail"], r["grade"], r["hl"]) == ("issue", f"/issues/{w['done']}", "완료", 2, [])
    assert rows[f"i:{w['said']}"]["loc"] == "내 글 · 감사로그 표가 잘린다"


def test_here_follows_the_list_not_the_issue_tab(monkeypatch):
    """초성은 이름 색인만 맞히고 이슈 목록은 못 거른다 — 이슈 탭에는 서도 「화면 안」은 0 이다."""
    (a,) = _made("통합 검색창 손질")
    _name_issues(monkeypatch, (a, "통합 검색창 손질"))
    assert len(_issue_chunk("ㄱㅅㅊ")["items"]) == 1
    ch = _here_chunk("ㄱㅅㅊ")
    assert (ch["items"], ch["note"]["n"], _list_count("ㄱㅅㅊ")) == ([], 0, 0)


def test_here_sends_fifty_rows_and_the_whole_count():
    _made(*[f"가득바늘 {n}" for n in range(searchstream.LIMIT + 3)])
    ch = _here_chunk("가득바늘")
    assert (len(ch["items"]), ch["note"]["n"]) == (searchstream.LIMIT, searchstream.LIMIT + 3)


@pytest.mark.parametrize("q", ["1", "#1", "1 #2", "1.2", "r 3"])
def test_here_leaves_numbers_to_the_jump(q):
    """번호만 친 글은 바로 가기가 맡는다 — 단추가 켜져도 같다."""
    _made("1.2 판과 r 3 이야기", "#1 과 #2")
    for opts in (None, searchstream.parse_opts({"w": ["1"]})):
        ch = _here_chunk(q, opts=opts)
        assert (ch["items"], ch["note"]) == ([], {"kind": "here", "n": 0})


def test_page_tab_asks_only_the_list(here_world):
    """「화면 안」 탭은 `here` 만 띄우고 끝 표시로 끝난다. 모르는 `here` 값은 없는 것과 같다. 경로 칸은 이 탭에 닿지 않는다."""
    names = lambda *a, **kw: [c["contrib"] for c in _lines(searchstream.response(*a, **kw), end=True)]     # noqa: E731
    assert names("감사로그", "page", here="issues") == ["here", "end"]
    assert names("감사로그", "page", here="issues", opts=searchstream.parse_opts({"g": ["src/**"]})) == ["here", "end"]
    assert names("감사로그", "page") == names("감사로그", "page", here="sessions") == ["end"]
    scoped = names("감사로그", "all", here="issues", opts=searchstream.parse_opts({"g": ["src/**"]}))
    assert "here" not in scoped and scoped[-1] == "end"          # 이슈에는 경로가 없다


def test_here_does_not_touch_other_chunks(here_world):
    """`here` 를 실어도 다른 갈래의 행과 차례는 그대로다. 안 실으면 조각이 없다."""
    sync_index()
    pick = lambda chunks: {c["contrib"]: c["items"] for c in chunks if c["done"]}        # noqa: E731
    without = pick(_chunks("감사로그", "all"))
    with_ = pick(_chunks("감사로그", "all", here="issues"))
    assert "here" not in without and with_.pop("here")
    assert with_ == without
    assert "here" not in pick(_chunks("감사로그", "all", here="nope"))


def test_here_uses_raw_match_under_buttons(here_world, monkeypatch):
    """단추가 켜지면 제목 원문만 본다 — 느슨한 맞춤과 내 글이 빠지고, 보는 저장소와 칩은 그대로 좁힌다."""
    import ui
    w = here_world
    calls = []
    real = searchstream.linegrep.match
    monkeypatch.setattr(searchstream.linegrep, "match", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    opts = searchstream.parse_opts({"mode": ["re"]})
    ui.set_scope("edge", None)
    ch = _here_chunk("감사 ?로그", opts=opts)
    assert calls and [r["key"] for r in ch["items"]] == [f"i:{w['done']}", f"i:{w['exact']}"] and ch["note"]["n"] == 2
    assert ch["items"][0]["hl"] == [[0, 5]]
    assert [r["key"] for r in _here_chunk("감사 ?로그", opts=opts, asked=True)["items"]] == [f"i:{w['done']}"]
    bad = next(c for c in _chunks("감사(", "page", here="issues", opts=opts) if c["contrib"] == "here")
    assert bad["error"].startswith("정규식 오류: ") and bad["note"]["n"] == 0


def test_here_says_when_my_requests_cannot_be_read(here_world, monkeypatch):
    """칩이 켜졌는데 내 요청을 못 읽었으면 0건이라 하지 않는다 — 목록과 같은 말을 한다."""
    import flow_view
    import widefind

    def broken(conn):
        raise RuntimeError("깨짐")

    monkeypatch.setattr(widefind, "load_asked", broken)
    (ch,) = [c for c in _chunks("감사로그", "page", here="issues", asked=True) if c["contrib"] == "here"]
    assert (ch["items"], ch["note"], ch["error"]) == ([], {"kind": "here", "n": 0}, flow_view.ASKED_OFF)


def test_here_reads_the_repo_cookie_over_http(here_world):
    """보는 저장소는 요청 스레드에만 심긴다 — 콘솔을 거친 요청에서 쿠키·`repo=`·`asked` 가 기여자 스레드까지 닿는다."""
    import scope
    import urllib.request
    w = here_world

    def ask(cookie="", **kw):
        with LiveConsole() as lc:
            req = urllib.request.Request(lc.base + _url("감사로그", tab="page", here="issues", **kw),
                                         headers={"Cookie": f"{scope.cookie_name()}={cookie}"} if cookie else {})
            with urllib.request.urlopen(req, timeout=10) as r:
                got = [json.loads(x) for x in r.read().splitlines() if x.strip()]
        assert [c["contrib"] for c in got] == ["here", "end"]
        assert got[0]["note"]["n"] == len(got[0]["items"])
        return {r["key"] for r in got[0]["items"]}

    c = tracker.connect()
    free = tracker.create(c, "감사로그 안 정함", size="S")
    c.close()
    assert len(ask()) == 5 and ask("undecided") == {f"i:{free}"} == ask(repo="undecided")
    assert ask(asked="1") == {f"i:{w['done']}", f"i:{w['said']}"}


def test_new_tab_names_and_old_redirect_map():
    """UX 결정 7·42 — 새 창의 탭 표(「이슈」는 #20646), 옛 이름(text·console·type·symbol·screen)은
    새 이름으로 302 한다. 옛 `/search/hits` 와 지금 페이지는 옛 표(`search.TABS`)를 그대로 받는다."""
    assert [s for s, _l in search.WINDOW_TABS] == ["all", "issue", "file", "name", "body", "rec", "doc", "talk", "act"]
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


def test_name_is_not_cut_at_its_soft_time(monkeypatch):
    """이름 색인 훑기가 먼저 보내는 때(20ms)를 넘겨도 끊기지 않는다 — 끝 조각에 행과 오류 없음. 색인이 마감을 받으면
    스스로 끊는 것(`cut`)은 그대로다(안전 상한이 넘기는 마감)."""
    import nameindex
    items = [nameindex.Item(f"f:edge:d{i}/zq{i}x.txt", "file", "edge", f"zq{i}x.txt", f"d{i}/zq{i}x.txt",
                            f"d{i}/zq{i}x.txt", "/x", None, None, None, "") for i in range(60000)]
    ix = nameindex.NameIndex(items, asof="t")
    real = ix.search

    def slow(q, **kw):
        time.sleep(0.03)
        return real(q, **kw)

    monkeypatch.setattr(ix, "search", slow)
    nameindex.publish(ix)
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        tuple(c for c in _REAL_CONTRIBUTORS if c.name == "name"))
    name = _chunks("zq")[-1]                               # 부하가 걸리면 먼저 온 조각이 앞에 낀다
    assert (name["contrib"], name["done"], name["error"], len(name["items"])) == ("name", True, None,
                                                                                searchstream.LIMIT)
    res = real("zq", deadline=time.monotonic() - 1)
    assert res.cut is True                                 # 색인 쪽 몫 — 마감이 지났으면 끊는다


def test_stopped_name_chunk_says_building_before_first_publish(monkeypatch):
    """기동 직후 색인기가 짓는 동안 이름 기여자가 GIL 을 못 얻어 상한+틈을 넘기면 부르는 쪽이 대신 조각을 낸다 — 내건
    색인이 없으면 그 조각도 「짓는 중」 을 싣는다(화면 0건 원인, UX 결정 21). 내건 색인이 있으면 상한 글만이다."""
    import nameindex

    def starved(ctx):
        time.sleep(0.3)
        return [], None, searchstream.NAME_BUILDING

    monkeypatch.setattr(searchstream, "STOP_SEC", 0.02)
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", (_fake("name", starved, 20),))
    (ch,) = _chunks("ㅇㄷㅍ")
    assert ch["error"] == f"{searchstream.STOP_ERROR} · {searchstream.NAME_BUILDING}"
    nameindex.publish(nameindex.NameIndex([], asof="t"))
    (ch,) = _chunks("ㅇㄷㅍ")
    assert ch["error"] == searchstream.STOP_ERROR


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
                        tuple(c for c in searchstream.CONTRIBUTORS if c.name == "name"))   # 편 먼저 보내는 때 그대로
    (ch,) = _chunks("@fooBar")
    assert [r["title"] for r in ch["items"]] == ["fooBarScreenMain"]
    (ch,) = _chunks("#fooBar")
    assert ch["items"] and {r["kind"] for r in ch["items"]} == {"method"}
    (ch,) = _chunks("fooBar")
    assert len(ch["items"]) == searchstream.LIMIT and "fooBarScreenMain" not in [r["title"] for r in ch["items"]]


# ── 단추 셋(대소문자·낱말 단위·정규식)은 동작 탭 밖 모든 탭에 닿는다(이슈 #20646) ──

def _button_data(monkeypatch, tmp_path):
    """탭마다 대문자 `Needle` 행과 소문자 `needle` 행 하나씩."""
    index_docs([dict(kind="project", key=f"p:{w}", title=f"{w} 프로젝트", label=f"{w} 프로젝트") for w in ("Needle", "needle")]
               + [dict(kind="talk", key=f"t:{w}", body=f"대화 속 {w} 이야기", meta={"sid": f"{w}-sid"})
                  for w in ("Needle", "needle")]
               + [dict(kind=textindex.DOC_KIND_PREFIX + "ops", key=f"d:{w}", title=f"{w} 문서", label=f"{w} 문서",
                       meta={"word": "문서"}) for w in ("Needle", "needle")])
    ids = _made("Needle 이슈", "needle 이슈")
    items = [nameindex.Item(key=f"f:edge:src/{w}.py", kind="file", sub="edge", name=f"{w}.py", path=f"src/{w}.py")
             for w in ("Needle", "needle")]
    items += [nameindex.Item(key=f"s:edge:src/{w}.java:1:{w}Type", kind="name", sub="T", name=f"{w}Type",
                             path=f"src/{w}.java") for w in ("Needle", "needle")]
    items += [nameindex.Item(key=f"a:{w}", kind="act", name=f"{w} 화면", loc="/x") for w in ("Needle", "needle")]
    monkeypatch.setattr(nameindex, "_CURRENT", nameindex.NameIndex(items))
    fake_sessions(monkeypatch, rows=[{"session_id": f"{w}-sid", "title": f"{w} 세션"} for w in ("Needle", "needle")],
                  hits=["Needle-sid", "needle-sid"])
    (tmp_path / "up.txt").write_text("Needle 줄\n", encoding="utf-8")
    (tmp_path / "low.txt").write_text("needle 줄\n", encoding="utf-8")
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(tmp_path))
    monkeypatch.setattr(search.gitlog, "resolve", lambda *a, **kw: "0" * 40)
    return ids


def _found(tab, q, **opts):
    """`{(기여자, 종류, 제목 또는 발췌)}` — 그 요청의 모든 행."""
    chunks = _chunks(q, tab, opts=searchstream.parse_opts({k: [v] for k, v in opts.items()}))
    return {(ch["contrib"], it["kind"], f"{it['title']} {it['loc'] or ''}") for ch in chunks for it in ch["items"]}


def test_buttons_look_for_the_whole_text_with_its_line_tail(monkeypatch):
    """단추가 켜지면 글 끝의 `:숫자` 도 찾는 글이다 — 파서가 줄 번호로 떼면 `\\d\\d:05` 가 `\\d\\d` 로 줄어 엉뚱한 행이 선다. 앞의 0 도 그대로다."""
    ids = _made("알림이 12:05 에 온다", "알림이 12 번 온다", "port:8097 이 막힌다", "port 를 바꾼다")
    index_docs([dict(kind="log", key="l:1", title=f"#{ids[1]} 알림이 12 번 온다", body="기록 23:05 끝", label="", href="", meta={"iid": ids[1]}),
                dict(kind="log", key="l:2", title=f"#{ids[3]} port 를 바꾼다", body="port 8097 로", label="", href="", meta={"iid": ids[3]})])
    fake_sessions(monkeypatch, rows=[])

    def got(q, **o):
        return [i["key"] for i in _issue_chunk(q, opts=searchstream.parse_opts({k: [v] for k, v in o.items()}))["items"]]
    assert got(r"\d\d:05", mode="re") == [f"i:{ids[0]}", f"i:{ids[1]}"]
    assert got("port:8097", w="1") == [f"i:{ids[2]}"]
    here = _here_chunk("port:8097", opts=searchstream.parse_opts({"c": ["1"]}))
    assert [i["key"] for i in here["items"]] == [f"i:{ids[2]}"]
    q = searchstream.searchq.parse
    assert searchstream._literal_text(q("@Foo#L12")) == "Foo#L12" and searchstream._literal_text(q('"가:12"')) == "가:12"


def test_exact_talk_keeps_only_sessions_holding_the_phrase(monkeypatch):
    """정확히 `"…"` 는 세션 이름에도 글자 그대로다 — 제공자는 낱말로 찾는다. 따옴표가 없으면 지금처럼 느슨하다."""
    fake_sessions(monkeypatch, rows=[{"session_id": "a1", "custom_title": "머지 큐 세션"}, {"session_id": "b2", "custom_title": "큐를 먼저 보고 머지"}],
                  hits=["a1", "b2"])

    def got(q):
        return [i["title"] for c in _chunks(q, "talk") if c["contrib"] == "session" for i in c["items"]]
    assert got('"머지 큐"') == ["머지 큐 세션"] and len(got("머지 큐")) == 2


def _words(found):
    """행들의 제목·발췌(코드 줄은 발췌)에 든 낱말 꼴 → `{"Needle", "needle"}` 의 부분집합."""
    return {w for _c, _k, text in found for w in ("Needle", "needle") if w in (text or "")}


BUTTON_TABS = ("all", "issue", "file", "name", "rec", "body", "talk", "doc")


@pytest.mark.parametrize("tab", BUTTON_TABS)
def test_buttons_reach_every_tab(monkeypatch, tmp_path, tab):
    _button_data(monkeypatch, tmp_path)
    cs = _found(tab, "Needle", c="s")
    assert cs and _words(cs) == {"Needle"}, cs
    rx = _found(tab, "n[e]edle", mode="re")
    assert _words(rx) == {"Needle", "needle"}, rx


def test_buttons_drop_action_rows_from_the_all_tab(monkeypatch, tmp_path):
    _button_data(monkeypatch, tmp_path)
    assert "act" in {k for _c, k, _t in _found("all", "needle")}
    assert "act" not in {k for _c, k, _t in _found("all", "needle", w="1")}
    assert "act" in {k for _c, k, _t in _found("act", "needle", w="1")}            # 동작 탭은 단추가 닿지 않는다


@pytest.mark.parametrize("tab", BUTTON_TABS + ("act",))
def test_without_buttons_nothing_scans_raw_text(monkeypatch, tmp_path, tab):
    _button_data(monkeypatch, tmp_path)
    called = []
    monkeypatch.setattr(searchstream.searchscan, "scan", lambda *a, **k: called.append("scan"))
    monkeypatch.setattr(searchstream.linegrep, "match", lambda *a, **k: called.append("linegrep"))
    got = _chunks("needle", tab, opts=searchstream.parse_opts({"c": ["i"]}))
    assert not called and not any(ch["error"] and "Error" in ch["error"] for ch in got)


def test_broken_regex_says_the_same_thing_everywhere(monkeypatch, tmp_path):
    _button_data(monkeypatch, tmp_path)
    for tab in ("all", "issue", "rec", "talk", "doc"):
        chunks = _chunks("needle(", tab, opts=searchstream.parse_opts({"mode": ["re"]}))
        said = {p for ch in chunks for p in (ch["error"] or "").split(" · ") if "정규식" in p}
        assert len(said) == 1 and said.pop().startswith("정규식 오류: "), tab


def test_regex_only_rg_reads_says_so_for_that_kind(monkeypatch, tmp_path):
    _button_data(monkeypatch, tmp_path)
    chunks = _chunks(r"\p{L}eedle", "all", opts=searchstream.parse_opts({"mode": ["re"]}))
    err = {ch["contrib"]: ch["error"] for ch in chunks}
    assert searchscan.BAD_REGEX in err["text"] and not err["name"]
    assert next(ch for ch in chunks if ch["contrib"] == "name")["items"]


def test_name_rows_under_buttons_fold_and_grade(monkeypatch):
    items = [nameindex.Item(key="f:edge:src/Abc.java", kind="file", sub="edge", name="Abc.java", path="src/Abc.java"),
             nameindex.Item(key="s:edge:src/Abc.java:1:Abc", kind="name", sub="T", name="Abc", path="src/Abc.java"),
             nameindex.Item(key="f:edge:src/xAbc.py", kind="file", sub="edge", name="xAbc.py", path="src/xAbc.py"),
             nameindex.Item(key="f:edge:src/Abcd.py", kind="file", sub="edge", name="Abcd.py", path="src/Abcd.py")]
    monkeypatch.setattr(nameindex, "_CURRENT", nameindex.NameIndex(items))

    def rows(q):
        ch = next(c for c in _chunks(q, "all", opts=searchstream.parse_opts({"c": ["s"]})) if c["contrib"] == "name")
        return [(r["title"], r["grade"], r["hl"]) for r in ch["items"]]

    assert rows("Abc") == [("Abc", 0, [[0, 3]]), ("Abcd.py", 1, [[0, 3]]), ("xAbc.py", 4, [[1, 4]])]
    assert rows("c/xA") == [("xAbc.py", 4, [[0, 2]])]                      # 경로로 맞아도 칠하는 것은 이름 안


def test_exact_query_with_a_button_is_a_literal_phrase(monkeypatch):
    a, far = _made("기록 이슈", "흩어진 이슈")
    index_docs([_log_doc(1, a, "기록 이슈", "여기 메뉴 (묶음) 이야기"), _log_doc(2, far, "흩어진 이슈", "메뉴 하나와 (묶음) 하나")])
    opts = searchstream.parse_opts({"mode": ["re"]})
    assert [r["key"] for r in _issue_chunk('"메뉴 (묶음)"', opts=opts)["items"]] == [f"i:{a}"]


def test_buttons_on_body_rows_past_the_title_cap(monkeypatch):
    """단추가 켜진 전체 탭에서 「이슈」를 꺼도(제목 몫이 빠져도) 본문 맞음은 상한에 안 밀린다."""
    index_docs([dict(kind="issue", key=f"i:{n}", title="Cap바늘", label=f"#{n} Cap바늘") for n in range(5)]
               + [dict(kind="issue", key="i:9", title="딴 것", body="Cap바늘", label="#9 딴 것")])
    monkeypatch.setattr(searchstream, "LIMIT", 3)
    opts = searchstream.parse_opts({"c": ["s"]})
    text = next(ch for ch in _chunks("Cap", "all", drop="issue", opts=opts) if ch["contrib"] == "text")
    assert [r["key"] for r in text["items"]] == ["i:9"]


def test_session_names_are_not_matched_by_regex(monkeypatch, tmp_path):
    _button_data(monkeypatch, tmp_path)
    chunks = _chunks("needle", "talk", opts=searchstream.parse_opts({"mode": ["re"]}))
    assert next(ch for ch in chunks if ch["contrib"] == "session")["items"] == []


def _scan_children():
    out = []
    for pid in os.listdir("/proc"):
        try:
            with open(f"/proc/{pid}/stat", "rb") as f:
                ppid = int(f.read().rsplit(b")", 1)[1].split()[1])
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                if ppid == os.getpid() and b"searchscan.py" in f.read():
                    out.append(pid)
        except (OSError, ValueError, IndexError):
            continue
    return out


def test_closing_the_stream_kills_a_runaway_scan():
    """연결만 끊겨도(새 글쇠 없이) 따로 띄운 훑기 프로세스가 죽는다."""
    index_docs([dict(kind="project", key="p:a", title="a" * 60 + "!", label="x")])
    gen = searchstream.response("(a+)+$", "rec", opts=searchstream.parse_opts({"mode": ["re"]}))
    while next(gen).strip():                 # 빠른 조각들이 먼저 가고, 훑기가 도는 동안 빈 줄이 온다
        pass
    assert _scan_children()
    gen.close()
    end = time.monotonic() + 3
    while _scan_children() and time.monotonic() < end:
        time.sleep(0.05)
    assert not _scan_children()
