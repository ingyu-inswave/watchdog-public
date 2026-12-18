"""`menu.names` 저장값(이슈 #20485 판 3 4-5 판 A, 결정 20485.20) — 적재는 관대, 저장은 엄격, 되돌리기."""
import json

import pytest

import console  # noqa: F401
import mymenu
import mymenu_page
import people
import tracker
import ui

MINE = ["/issues", "/decisions", "/merge", "/infra", "/batch"]


@pytest.fixture
def conn(monkeypatch):
    for n in ("_MINE", "_HOME", "_TOOLS", "_NAMES", "_TABS", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, n, getattr(ui, n))
    monkeypatch.setattr(ui, "TAB_LABELS", dict(ui.TAB_LABELS))
    for n, v in (("_PREV", None), ("_PREV_HOME", ""), ("_PREV_TOOLS", mymenu.KEEP), ("_PREV_NAMES", mymenu.KEEP)):
        monkeypatch.setattr(mymenu, n, v)
    c = tracker.connect()
    yield c
    c.close()


def _save(conn, name=None, tab=None, mine=MINE):
    return mymenu.save(conn, list(mine), names={"name": name or {}, "tab": tab or {}})


def _row(conn):
    return people.pref_get(conn, mymenu.NAMES_KEY, None, None)


def test_norm_name():
    assert mymenu.norm_name("  배치\u3000  작업 ") == "배치 작업"
    assert mymenu.norm_name("\u1112\u1161\u11ab") == "한"             # 풀어 쓴 한글(NFD) → NFC
    for bad in ("a\nb", "a\u2028b", "a\x07b"):
        with pytest.raises(ValueError, match="줄바꿈·제어 글자"):
            mymenu.norm_name(bad)


@pytest.mark.parametrize("raw, want", [("{", ({}, {})), ("[]", ({}, {})), ('{"name": 3}', ({}, {})),
                                       ('{"name": {"/a": 3, "/b": "비"}, "tab": ["x"]}', ({"/b": "비"}, {}))])
def test_load_names_is_lenient(conn, raw, want):
    people.pref_set(conn, mymenu.NAMES_KEY, None, raw)
    assert mymenu.load_names(conn) == want


def test_save_writes_row_and_cache(conn):
    _save(conn, {"/batch": "배치 작업", "/decisions": " 결정할  것 "}, {"/merge": "머지"})
    assert json.loads(_row(conn)) == {"name": {"/batch": "배치 작업", "/decisions": "결정할 것"}, "tab": {"/merge": "머지"}}
    assert ui.screen_name("/batch", "배치") == "배치 작업" and ui.tab_name("/merge", "머지 큐") == "머지"


def test_factory_values_are_not_stored(conn):
    _save(conn, {"/batch": "배치"}, {"/merge": "머지 큐"})
    assert _row(conn) is None


@pytest.mark.parametrize("name, tab, why", [
    ({"/batch": "가" * 13}, {}, "12자까지"),
    ({"/batch": "대시보드"}, {}, "이미 메뉴에 있다"),
    ({"/batch": "Abc", "/retention": "aBC"}, {}, "이미 메뉴에 있다"),
    ({"/batch": "검색"}, {}, "이미 메뉴에 있다"),
    ({}, {"/merge": "머지큐다섯"}, "4자까지"),
    ({}, {"/merge": "결정"}, "이미 메뉴에 있다"),
    ({"/batch": "머지"}, {"/merge": "머지"}, "이미 메뉴에 있다"),
    ({"/zz-off": "꺼짐"}, {}, "모르는 화면"),
    ({"/batch": "a\nb"}, {}, "줄바꿈"),
])
def test_save_refuses_and_writes_nothing(conn, name, tab, why):
    with pytest.raises(ValueError, match=why):
        _save(conn, name, tab)
    assert _row(conn) is None and people.pref_get(conn, mymenu.KEY, None, None) is None


def test_short_name_outside_first_four_is_kept(conn):
    """결정 20485.23 — 앞 넷 밖 화면의 짧은 이름도 받아 남긴다(하단 탭에는 안 선다), 앞 넷에 들면 선다."""
    _save(conn, {}, {"/plan": "일"})
    assert json.loads(_row(conn))["tab"] == {"/plan": "일"}
    assert ui.tab_name("/plan", "계획") == "일" and "/plan" not in mymenu.tab_slots(MINE)
    assert '>일<' not in ui.nav("/issues")
    _save(conn, {}, {"/plan": "일"}, mine=["/plan", *MINE])
    assert "/plan" in mymenu.tab_slots(["/plan", *MINE]) and '>일<' in ui.nav("/issues")


def test_factory_short_name_counts_only_without_my_name(conn):
    ui.TAB_LABELS["/infra"] = "상태"
    with pytest.raises(ValueError, match="이미 메뉴에 있다"):
        _save(conn, {"/batch": "상태"})
    _save(conn, {"/batch": "상태", "/infra": "현황판"})       # 내 이름이 공장 짧은 이름을 이긴다(판단 6·67)
    assert json.loads(_row(conn))["name"]["/batch"] == "상태"


def test_off_plugin_name_survives_a_save(conn):
    people.pref_set(conn, mymenu.NAMES_KEY, None, json.dumps({"name": {"/zz-off": "꺼진 것"}, "tab": {}}))
    _save(conn, {"/zz-off": "꺼진 것", "/batch": "배치 작업"})
    assert json.loads(_row(conn))["name"] == {"/zz-off": "꺼진 것", "/batch": "배치 작업"}


def test_prev_names_and_toast(conn):
    _save(conn, {"/batch": "배치 작업"})
    first = _row(conn)
    _save(conn, {"/batch": "배치 일"})
    assert mymenu._PREV_NAMES == first
    toast = mymenu_page._toast({"saved": ["1"]})
    assert 'data-prev-names="' in toast and "배치 작업" in toast
    mymenu.save(conn, list(MINE), names=None)
    assert _row(conn) is None and mymenu._PREV_NAMES == json.dumps(
        {"name": {"/batch": "배치 일"}, "tab": {}}, ensure_ascii=False)


def test_clashes_after_a_factory_change():
    assert mymenu.clashes({"/batch": "결정"}, {}, MINE) == [("결정", "/batch", "/decisions")]
    assert mymenu.clashes({}, {}, MINE) == []


def test_handle_save_names_field(conn, monkeypatch):
    form = {"token": ["T"], "n": ["0"], "names": [json.dumps({"name": {"/batch": "배치 작업"}, "tab": {}})]}
    assert mymenu_page.handle_save(form) == (200, "ok")
    assert mymenu_page.handle_save({**form, "names": ["{"]}) == (400, "이름 꼴이 깨졌다")
    assert mymenu_page.handle_save({**form, "names": [""]}) == (200, "ok") and _row(conn) is None


def test_stale_tab_order_save_keeps_names_and_later_name_save_wins(conn):
    """탭 둘을 열어 두고 한쪽이 이름을 바꿨다 — 낡은 쪽이 차례만 저장하면(`names` 칸 없음) 이름이 남고, 이름까지 고쳐 보내면
    나중 저장이 이긴다(결정 20485.24)."""
    ui.set_mine(MINE)
    _save(conn, {"/batch": "배치 작업"})
    first = _row(conn)
    mine = list(reversed(MINE))
    base = {"token": ["T"], "n": [str(len(mine))], "p": mine}
    assert mymenu_page.handle_save(base) == (200, "ok") and _row(conn) == first
    late = {**base, "names": [json.dumps({"name": {"/infra": "현황판"}, "tab": {}})]}
    assert mymenu_page.handle_save(late) == (200, "ok") and json.loads(_row(conn))["name"] == {"/infra": "현황판"}


def test_order_only_save_still_weighs_saved_short_names(conn):
    """`names` 칸 없는 저장도 남은 짧은 이름을 새 차례로 잰다 — 앞 넷이 바뀌어 새로 생긴 겹침은 거절한다. 전부터 있던 겹침은 막지 않는다."""
    _save(conn, {}, {"/plan": "결정"})
    mymenu.save(conn, list(MINE))
    with pytest.raises(ValueError, match="이미 메뉴에 있다"):
        mymenu.save(conn, ["/plan", *MINE])
    assert mymenu.load(conn) == MINE
    people.pref_set(conn, mymenu.NAMES_KEY, None, json.dumps({"name": {"/batch": "결정"}, "tab": {}}))
    assert mymenu.save(conn, MINE[1:]) == MINE[1:]
