"""검색 창 화면 목록 행(이슈 #20485 6-1 판단 31·33·34) — 순수 `list_rows`."""
import json
import time

import pytest

import findlist
import search
import searchstream
import ui


def _table(n):
    es = tuple(findlist.Entry(f"k{i}", f"모델 {i}", "설정 · 세션 발사 기본값", (f"모델 {i}", f"k{i}", "", "", "")) for i in range(n))
    return findlist.Table(0.0, {"settings": es}, None)


def test_rows_carry_src_counts_and_landing_href():
    rows = searchstream.list_rows("모델", _table(3))
    assert [r["key"] for r in rows] == ["l:settings:k0", "l:settings:k1", "l:settings:k2"]
    r = rows[0]
    assert r["kind"] == "act" and r["src"] == "settings" and r["srcn"] == 3
    assert r["href"] == "/settings?q=%EB%AA%A8%EB%8D%B8&at=k0" and r["loc"] == "설정 · 세션 발사 기본값"
    assert set(r) == set(searchstream.ROW_KEYS)
    assert r["hl"] == [[0, 2]] and r["grade"] == 0


def test_overflow_adds_see_all_row_per_source():
    rows = searchstream.list_rows("모델", _table(search.MAX_PER_KIND + 4))
    assert len(rows) == search.MAX_PER_KIND + 1
    last = rows[-1]
    assert last["key"] == "l:settings:all" and last["title"] == f"설정 {search.MAX_PER_KIND + 4}건 모두 보기"
    assert last["loc"] == "설정 화면에 「모델」 필터를 건 채 연다" and last["href"] == "/settings?q=%EB%AA%A8%EB%8D%B8"


def test_see_all_row_uses_my_screen_name(monkeypatch):
    monkeypatch.setattr(ui, "_NAMES", {"/settings": "내 설정"})
    assert searchstream.list_rows("모델", _table(1200))[-1]["loc"] == "내 설정 화면에 「모델」 필터를 건 채 연다"
    assert searchstream.list_rows("모델", _table(1200))[-1]["title"] == "설정 1,200건 모두 보기"


def test_at_and_query_are_fully_quoted():
    e = findlist.Entry("g+s@전역/a&b", "a&b 열기", "단축키 · g s · 전역", ("a&b 열기", "g s", "전역", "", ""))
    r = searchstream.list_rows("a&b", findlist.Table(0.0, {"keys": (e,)}, None))[0]
    assert r["key"] == "l:keys:g+s@전역/a&b"
    assert r["href"] == "/keys?q=a%26b&at=g%2Bs%40%EC%A0%84%EC%97%AD%2Fa%26b"


def test_list_is_fast_and_in_first_line():
    assert "list" in searchstream.FIRST and "list" in searchstream._TAB_CONTRIB["act"]
    assert any(c.name == "list" and c.soft_ms == 20 for c in searchstream.CONTRIBUTORS)


def _chunk(tab="act", q="모델"):
    got = [json.loads(b) for b in searchstream.response(q, tab) if b.strip()]
    return next((c for c in got if c["contrib"] == "list"), None)


def test_chunk_says_building_until_a_table_is_up():
    c = _chunk()
    assert c["items"] == [] and c["error"] == searchstream.LIST_BUILDING


def test_chunk_rows_stale_and_failed_notices():
    findlist.publish(_table(2))
    c = _chunk()
    assert [r["src"] for r in c["items"]] == ["settings"] * 2 and c["error"] is None and c["asof"] == 0.0
    findlist.mark_stale()
    c = _chunk("all")
    assert len(c["items"]) == 2 and c["error"] == searchstream.LIST_BUILDING
    at = time.mktime((2026, 12, 18, 9, 5, 0, 0, 0, -1))
    findlist.publish(_table(2)._replace(error="settings: 깨짐", built_at=at))
    c = _chunk()
    assert len(c["items"]) == 2 and c["error"] == searchstream.LIST_FAILED.format(at="12-18 09:05")


@pytest.mark.parametrize("q,tab", [("모델", "rec"), ("모델", "name"), ("~모델", "all"), ('"모델"', "all")])
def test_other_tabs_do_not_run_it(q, tab):
    assert _chunk(tab, q) is None


def test_saving_the_find_card_marks_the_table_stale():
    import defaults
    import settings_page
    findlist.publish(_table(1))
    settings_page.handle_save({defaults.form_name("launch.ctx_max"): [str(defaults.factory()["launch.ctx_max"])]})
    assert not findlist.stale()
    settings_page.handle_save({defaults.form_name("search.find.keys"): ["0"]})
    assert findlist.stale()


def test_screen_with_a_query_joins_with_ampersand_and_keeps_my_name(monkeypatch):
    """머지 요청은 「전부 보기」 쪽(`/merge?all=1`)으로 간다 — 이름은 물음표 앞 경로로 찾는다."""
    monkeypatch.setattr(ui, "_NAMES", {"/merge": "머지 줄"})
    es = tuple(findlist.Entry(str(i), f"feat {i}", "머지 큐", (f"feat {i}", "", "", "", "")) for i in range(search.MAX_PER_KIND + 1))
    rows = searchstream.list_rows("feat", findlist.Table(0.0, {"merge": es}, None))
    assert rows[0]["href"] == "/merge?all=1&q=feat&at=0"
    assert rows[-1]["href"] == "/merge?all=1&q=feat" and rows[-1]["loc"] == "머지 줄 화면에 「feat」 필터를 건 채 연다"
    assert rows[-1]["title"] == f"머지 큐 요청 {search.MAX_PER_KIND + 1}건 모두 보기"


def _customers(*names):
    es = tuple(findlist.Entry(str(i), n, "고객", (findlist.norm(n), "", "", "", "")) for i, n in enumerate(names, 1))
    return findlist.Table(0.0, {"customers": es}, None)


def test_customer_rows_open_the_customer_screen():
    row, = searchstream.list_rows("가온", _customers("가온물산"))
    assert (row["href"], row["loc"], row["src"], row["key"]) == ("/customers/1", "고객", "customers", "l:customers:1")
    last = searchstream.list_rows("가온", _customers(*[f"가온 {i}" for i in range(search.MAX_PER_KIND + 1)]))[-1]
    assert last["href"] == "/projects" and last["loc"] == "고객과 프로젝트 화면을 연다"


class _Ctx:
    def __init__(self, text):
        self.tab, self.query, self.partial = "all", type("Q", (), {"text": text})(), []
        self.stop = __import__("threading").Event()


def test_customer_rows_count_when_drawn(monkeypatch):
    import customer
    import customer_log
    import tracker
    conn = tracker.connect()
    try:
        cid = customer.save(conn, 0, "가온물산", [])
        tracker.create(conn, "가온물산 수량표", size="S")
    finally:
        conn.close()
    monkeypatch.setattr(findlist, "current", lambda: _customers("가온물산")._replace(
        entries={"customers": (findlist.Entry(str(cid), "가온물산", "고객", ("가온물산", "", "", "", "")),)}))
    monkeypatch.setattr(findlist, "stale", lambda: False)
    ctx = _Ctx("가온")
    rows, _at, error = searchstream._list(ctx)
    assert error is None and rows[0]["loc"] == "고객 · 안 끝났다 1"
    # 셈이 늦어도 행은 먼저 선다 — 먼저 낸 조각은 보조 글이 비어야 끝 조각이 채운다(`search.js` 의 `put`)
    assert [(r["href"], r["loc"]) for r in ctx.partial] == [(f"/customers/{cid}", None)]

    def boom(*a, **k):
        raise OSError("x")
    monkeypatch.setattr(customer_log, "overview", boom)
    searchstream._COUNTED.clear()
    assert searchstream._list(_Ctx("가온"))[0][0]["loc"] == "고객"


def test_customer_counts_are_kept_for_a_few_seconds_and_skipped_when_cancelled(monkeypatch):
    import customer_log
    import tracker
    tracker.connect().close()                                  # 셈은 읽기 전용으로 연다 — DB 가 있어야 한다
    calls, now = [], [100.0]

    def overview(conn, at, cids=None):
        calls.append(sorted(cids))
        return [{"id": i, "open": len(calls), "unknown": 0, "last": None, "fails": []} for i in cids]
    monkeypatch.setattr(customer_log, "overview", overview)
    monkeypatch.setattr(findlist, "current", lambda: _customers("가온물산", "가온운수"))
    monkeypatch.setattr(findlist, "stale", lambda: False)
    monkeypatch.setattr(searchstream, "_clock", lambda: now[0])
    searchstream._COUNTED.clear()

    cancelled = _Ctx("가온")
    cancelled.stop.set()
    assert [r["loc"] for r in searchstream._list(cancelled)[0]] == ["고객", "고객"] and calls == []

    def locs():
        return [r["loc"] for r in searchstream._list(_Ctx("가온"))[0]]
    assert locs() == locs() == ["고객 · 안 끝났다 1"] * 2 and calls == [[1, 2]]
    monkeypatch.setattr(findlist, "current", lambda: _customers("가온물산", "가온운수", "가온식품"))
    assert locs() == ["고객 · 안 끝났다 1"] * 2 + ["고객 · 안 끝났다 2"] and calls[-1] == [3]      # 새로 맞은 고객만 센다
    now[0] += searchstream.COUNT_KEEP_S + 1
    assert locs() == ["고객 · 안 끝났다 3"] * 3 and calls[-1] == [1, 2, 3]
