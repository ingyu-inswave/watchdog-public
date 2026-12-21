"""내 메뉴 저장 모듈(이슈 #1647 설계 6.2·6.3) — `menu.mine` 적재는 관대하고, 저장은 엄격하며(하나라도 걸리면 한 행도
안 쓴다), 기동 데우기는 DB 실패를 삼킨다. 팀 모드는 읽지도 쓰지도 않는다."""
import inspect
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import console
import mymenu
import people
import tracker
import ui

# 꺼진 플러그인 화면 대역 — 시험 프로세스에서 어느 플러그인이 켜졌든 모집단 밖이다.
OFF = "/zz-off"


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(ui, "_MINE", ui._MINE)
    monkeypatch.setattr(mymenu, "_PREV", None)
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _restore_mine(monkeypatch):
    """`conn` 을 안 쓰는 시험도 캐시를 되돌린다 — `set_mine` 이 manifest 도 다시 지으니 그 둘까지(안 되돌리면 같은
    일꾼에서 뒤에 도는 `test_pwa` 가 고른 상태 manifest 를 읽는다)."""
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))


def test_load_is_lenient(conn):
    assert mymenu.load(conn) == list(mymenu.DEFAULT_MENU)            # 행 없음 — 기본 메뉴(이슈 #20203, 사이트 설정 없음)
    for raw in ("{", '{"a": 1}', '"/"', "3"):                        # 깨진 JSON·배열 아님
        tracker.setting_set(conn, mymenu.KEY, raw)
        assert mymenu.load(conn) == []
    tracker.setting_set(conn, mymenu.KEY, json.dumps(["/docs", 3, "/docs", OFF, None, "/issues"]))
    assert mymenu.load(conn) == ["/docs", OFF, "/issues"]           # 문자열 아닌 칸 버림·겹침은 앞 것·모르는 경로 남김


def test_load_drops_retired_root(conn):
    """옛 「지금」(`/`)은 이슈 화면으로 합쳐 메뉴에서 빠졌다(#20145 판 2) — 저장값에 남아 있어도 읽을 때 버린다
    (모르는 경로처럼 남기면 「플러그인 꺼짐」 행으로 선다). 첫 화면 저장값 `/` 도 빈 값이다."""
    tracker.setting_set(conn, mymenu.KEY, json.dumps(["/", "/merge"]))
    assert mymenu.load(conn) == ["/merge"]
    tracker.setting_set(conn, mymenu.HOME_KEY, "/")
    assert mymenu.load_home(conn) == ""


@pytest.mark.parametrize("bad", [["/search"], ["ext:code"], ["https://x.example/a"], ["//evil"], ["/issues", "/issues"],
                                 [""], [3], ["/never-seen"], "/issues"])
def test_save_is_strict_and_writes_nothing(conn, bad):
    tracker.setting_set(conn, mymenu.KEY, json.dumps(["/plan"]))
    ui.set_mine(("/plan",))
    with pytest.raises(ValueError):
        mymenu.save(conn, bad)
    assert tracker.setting_get(conn, mymenu.KEY) == json.dumps(["/plan"])
    assert ui._MINE == ("/plan",) and mymenu._PREV is None


def test_search_is_refused_even_when_the_stored_value_holds_it(conn):
    # 저장값에 든 경로는 「모르는 화면」 갈래를 지나므로 /search 거절은 제 갈래가 맡는다(리뷰 Minor).
    tracker.setting_set(conn, mymenu.KEY, json.dumps(["/search", "/plan"]))
    with pytest.raises(ValueError, match="/search"):
        mymenu.save(conn, ["/search", "/plan"])
    assert json.loads(tracker.setting_get(conn, mymenu.KEY)) == ["/search", "/plan"]


def test_db_write_failure_keeps_previous_value_and_cache(conn, monkeypatch):
    # 쓰기가 실패하면 직전 저장값(판 3 토스트 「되돌리기」가 읽는다)과 캐시가 그대로다(리뷰 Minor).
    mymenu.save(conn, ["/issues"])
    mymenu.save(conn, ["/plan"])
    before = (mymenu._PREV, ui._MINE)

    def boom(*_a, **_k):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(people, "pref_set", boom)
    with pytest.raises(sqlite3.Error):
        mymenu.save(conn, ["/merge"])
    assert (mymenu._PREV, ui._MINE) == before == (["/issues"], ("/plan",))


def test_save_accepts_empty_list(conn):
    tracker.setting_set(conn, mymenu.KEY, json.dumps(["/plan"]))
    assert mymenu.save(conn, []) == []
    assert json.loads(tracker.setting_get(conn, mymenu.KEY)) == [] and ui._MINE == ()


def test_unknown_path_is_accepted_only_from_current_or_previous_value(conn):
    tracker.setting_set(conn, mymenu.KEY, json.dumps(["/issues", OFF]))
    assert mymenu.save(conn, ["/issues", OFF]) == ["/issues", OFF]   # 지금 저장값에 든 모르는 경로
    mymenu.save(conn, ["/issues"])                                   # 뺀다 — 직전 저장값이 [/issues, OFF]
    assert mymenu._PREV == ["/issues", OFF]
    assert mymenu.save(conn, ["/issues", OFF]) == ["/issues", OFF]   # 직전 저장값에 든 모르는 경로(되돌리기)
    mymenu.save(conn, ["/issues"])
    mymenu.save(conn, ["/issues"])                                   # 이제 지금·직전 어디에도 OFF 가 없다
    with pytest.raises(ValueError):
        mymenu.save(conn, ["/issues", OFF])


def test_save_swaps_the_cache(conn):
    mymenu.save(conn, ["/issues", "/plan"])
    assert ui._MINE == ("/issues", "/plan")


def test_warm_reads_the_row_and_swallows_db_errors(conn, monkeypatch):
    tracker.setting_set(conn, mymenu.KEY, json.dumps(["/merge", OFF]))
    assert mymenu.warm(conn) is True and ui._MINE == ("/merge", OFF)
    ui.set_mine(())

    def boom():
        raise sqlite3.OperationalError("db gone")
    monkeypatch.setattr(tracker, "connect", boom)
    assert mymenu.warm() is False and ui._MINE == ()


def test_set_mine_keeps_strings_once_in_order():
    ui.set_mine(["/issues", 3, "/plan", "/issues"])
    assert ui._MINE == ("/issues", "/plan")


def test_console_main_warms_my_menu_after_plugins():
    src = inspect.getsource(console.main)
    assert "mymenu.warm()" in src and src.index("hotkeys.warm()") < src.index("mymenu.warm()")


def test_saved_requests_screen_drops_out_everywhere(conn, monkeypatch):
    """내 요청 화면(`/requests`)은 이슈 목록으로 합쳤다(#20558) — 내 메뉴·「도구 모두」·첫 화면·단축키에 저장돼 있어도 메뉴가 안 깨지고,
    「플러그인 꺼짐」 행으로도 서지 않는다. 남은 값을 그대로 둔 채 다시 저장해도 받는다."""
    import hotkeys
    monkeypatch.setattr(ui, "_HK", ui._HK)                        # 저장이 캐시를 갈아 끼운다 — 시험 뒤 되돌린다
    tracker.setting_set(conn, mymenu.KEY, json.dumps(["/issues", "/requests", "/merge"]))
    tracker.setting_set(conn, mymenu.HOME_KEY, "/requests")
    tracker.setting_set(conn, mymenu.TOOLS_KEY, json.dumps({"order": [["/issues", ["/decisions", "/requests", "/code"]]], "hide": ["/requests"]}))
    tracker.setting_set(conn, hotkeys.KEY_MAP, json.dumps({"/requests": "1", "/issues": "i"}))
    assert mymenu.load(conn) == ["/issues", "/merge"] and mymenu.load_home(conn) == ""
    assert mymenu.load_tools(conn) == ([("/issues", ["/decisions", "/code"])], [], {}, [])
    mapping, _on = hotkeys.load(conn)
    assert "/requests" not in mapping and "1" not in mapping.values() and mapping["/issues"] == "i"
    hotkeys.save(conn, mapping, True, keep_empty=[p for p, ch in mapping.items() if not ch])
