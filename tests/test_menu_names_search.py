"""바꾼 화면은 공장 이름으로도 찾힌다(판단 7·62, 이슈 #20485)."""
import pytest

import console  # noqa: F401
import namesrc
import palette
import tracker
import ui
from test_search_js import _node


@pytest.fixture
def named(monkeypatch):
    for n in ("_NAMES", "_TABS"):
        monkeypatch.setattr(ui, n, getattr(ui, n))
    ui.set_names({"/batch": "배치 작업"}, {})


def test_palette_screens_carry_the_factory_alias(named):
    c = tracker.connect()
    try:
        rows = {s["path"]: s for s in palette.items(c)["screens"]}
    finally:
        c.close()
    assert rows["/batch"]["name"] == "배치 작업" and rows["/batch"]["alias"] == "배치"
    assert "alias" not in rows["/plan"]


def test_namesrc_has_an_alias_item(named):
    items = {it.key: it for it in namesrc.screen_items()}
    assert items["a:/batch"].name == "배치 작업"
    assert items["a:/batch#공장"].name == "배치 → 배치 작업" and items["a:/batch#공장"].href == "/batch"


def test_layer0_finds_a_renamed_screen_by_its_factory_name():
    got = _node("""
      var l0 = {screens: [{path: '/batch', name: '배치 작업', alias: '배치', group: '시스템'}, {path: '/plan', name: '일정'}]};
      console.log(JSON.stringify([S.layer0Rows(l0, '배치', 'all', []).map(function(r){ return r.title; }),
                                  S.layer0Rows(l0, '작업', 'all', []).map(function(r){ return r.title; })]));""")
    assert got == [["배치 작업"], ["배치 작업"]]


def test_layer0_alias_miss_in_name_still_matches_and_keeps_title():
    """공장 이름이 내 이름 안에 들지 않아도(앞머리 일치라 우연히 걸리는 경우를 뺀다) 별칭으로 걸리고, 줄 제목은 내 이름이다."""
    got = _node("""
      var l0 = {screens: [{path: '/batch', name: '야간 일감', alias: '배치', group: '시스템'}, {path: '/plan', name: '일정'}]};
      console.log(JSON.stringify([S.layer0Rows(l0, '배치', 'all', []).map(function(r){ return r.title; }),
                                  S.layer0Rows(l0, '일감', 'all', []).map(function(r){ return r.title; }),
                                  S.layer0Rows(l0, '없는말', 'all', []).length]));""")
    assert got == [["야간 일감"], ["야간 일감"], 0]
