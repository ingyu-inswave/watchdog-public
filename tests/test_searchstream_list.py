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
