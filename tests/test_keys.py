"""이슈 #349 — 단축키 층(g 코드·목록 커서·폼 키·/keys). 스펙
specs/2026-09-05-console-keys-design.md 4절이 계약이다. 키가 실제로 먹는지는
tests/live/keys.mjs 가 잰다 — 여기는 문자열·렌더·저장 계약만."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import hotkeys   # noqa: E402
import keytable  # noqa: E402
import tracker   # noqa: E402
import ui        # noqa: E402
from helpers import (inline_assets, js_function_decls, module_sources,  # noqa: E402
                     web_js_files)


# ---- T1 · 표·검증 ------------------------------------------------------------

def test_screens_follow_drawer_order_and_skip_search():
    paths = [p for p, _l, _g in hotkeys.screens()]
    assert paths[0] == "/issues"               # 「지금」(`/`)은 이슈로 합쳐 메뉴에서 빠졌다(#20145 판 2)
    want = [p for p, _l, _ic in ui.SUBNAV["/issues"]]
    assert paths[:len(want)] == want
    assert "/search" not in paths
    assert paths[-1] == "/keys"
    assert len(paths) == len(set(paths))


def test_freed_letters_are_not_reassigned():
    """메뉴에서 빠진 칸(프로젝트·최근 처리)의 글자 `a`·`o` 와 채팅 칸이 비서로 옮기며 놓은 `z` 는 다른 칸에 다시
    주지 않는다(이슈 #2348 판 2 판단 11). 「지금」이 놓은 `h` 도 그렇다(#20145 판 2 판단 22)."""
    assert not {"a", "o", "z", "h"} & set(hotkeys.factory().values())


def test_retired_letter_h_goes_to_issues():
    """판단 22 — 「지금」 칸이 빠져 `h` 를 가진 칸이 없어도 `g h` 는 이슈로 간다. 키 스크립트가 놓은 글자 표를
    `data-hk-old`(접두 붙은 주소)로 싣고 `keys.js` 의 `chord` 가 칸이 없을 때 읽는다(동작은 test_keys_retired_js)."""
    assert ui.HOTKEY_RETIRED == {"h": "/issues", "1": "/issues?asked=1"}      # `1` 은 내 요청 화면이 놓았다(#20558)
    assert "/requests" not in ui.HOTKEY_DEFAULTS and "1" not in ui.HOTKEY_DEFAULTS.values()
    assert "/" not in ui.HOTKEY_DEFAULTS and "h" not in ui.HOTKEY_DEFAULTS.values()
    html = ui.page("t", "<p>b</p>")
    tag = re.search(r'<script src="[^"]*keys[^"]*"[^>]*>', html).group(0)
    m = re.search(r'data-hk-old="([^"]+)"', tag)
    assert m and json.loads(m.group(1).replace("&quot;", '"')) == {"1": "/issues?asked=1", "h": "/issues", "9": "/secretary"}
    assert "hkOld()[c]" in ui.KEYS_JS and "data-hk-old" in ui.KEYS_JS


def test_secretary_is_g_9_in_the_tools_drawer():
    """조수(이슈 #20111 판 3, 시안 5절)는 `g 9` — 「도구 모두」의 「세션」 앞 줄이다."""
    assert hotkeys.factory()["/secretary"] == "9" and ui.hotkeys()["/secretary"] == "9"
    paths = [p for p, _l, _g in hotkeys.screens()]
    assert paths.index("/secretary") + 1 == paths.index("/sessions")


def test_g9_toggles_the_secretary_window():
    """`g 9`(이슈 #20243 판단 20) — 간 곳이 `/secretary` 면 chord 는 쪽을 옮기지 않고 조수 공용 스크립트의 걸쇠(`wdSec.claim`)에 넘긴다. 걸쇠는
    누름 하나(`press`)라 창을 여닫는다(tests/test_secretary_js.py `test_press_toggles_the_window`, 칸 안은 tests/test_desk_sec.py
    `test_g9_in_a_slot_toggles_the_shell_window`). 표 줄 이름은 드로어 이름 「조수」 그대로다(레일 글·메뉴 골든과 같은 이름)."""
    chord = ui.KEYS_JS.split("function chord(c,key){", 1)[1].split("\n  }\n", 1)[0]
    assert "else if(!(window.wdSec&&window.wdSec.claim(a.href)))go(a.href);" in chord
    claim = ui.SECRETARY_JS.split("function claim(href){", 1)[1].split("\n  }\n", 1)[0]
    assert "press('key');" in claim
    assert dict((p, label) for p, label, _g in hotkeys.screens())["/secretary"] == "조수"


def test_factory_covers_every_screen_with_a_unique_allowed_char():
    fac = hotkeys.factory()
    for p, label, _g in hotkeys.screens():
        if not fac[p] and ui.HOTKEY_DEFAULTS.get(p) == "":
            continue        # 글자 없이 등록한 플러그인 칸(`reg.menu(hotkey="")`, 이슈 #20183) — 공장값 표에서 빠진 화면만 잡는다
        assert fac[p], f"글자 없는 화면: {p} {label}"
        assert hotkeys.HK_RE.match(fac[p]), (p, fac[p])
    letters = [ch for ch in fac.values() if ch]      # 바로가기는 글자 없이 설 수 있다(reg.link 의 hotkey 생략)
    assert len(set(letters)) == len(letters)
    assert "g" not in letters
    assert hotkeys.validate(fac) == []


def test_keys_screen_is_last_in_system_subnav():
    # 아이콘 열은 안 본다 — 이 그물이 재는 것은 순서다(이슈 #522).
    assert ui.SUBNAV["/infra"][-1][:2] == ("/keys", "단축키")
    assert ui.SUBNAV["/infra"][-2][:2] == ("/settings", "설정")


@pytest.mark.parametrize("bad", ["", "G", "jj", "ㅈ", "g", "/", " ", "?"])
def test_validate_rejects_bad_chars(bad):
    m = hotkeys.factory()
    m["/issues"] = bad
    errs = hotkeys.validate(m)
    assert [p for p, _w in errs] == ["/issues"]


def test_validate_reports_both_sides_of_a_duplicate():
    m = hotkeys.factory()
    m["/issues"] = m["/decisions"]
    errs = dict(hotkeys.validate(m))
    assert set(errs) == {"/issues", "/decisions"}
    assert "결정" in errs["/issues"] and "이슈" in errs["/decisions"]


def test_validate_flags_missing_screen_and_ignores_unknown_paths():
    m = hotkeys.factory()
    del m["/plan"]
    m["/nowhere"] = "z"
    errs = dict(hotkeys.validate(m))
    assert errs == {"/plan": "미배정"}


def test_link_without_factory_letter_accepts_empty(monkeypatch):
    """글자 없이 등록한 바로가기(웹 푸시)가 있어도 공장값 표는 통과하고, 공장값이 있는 칸의 빈 글자는 그대로 거절이다."""
    monkeypatch.setattr(ui, "EXT_LINKS", ui.EXT_LINKS + [("nokey", "글자 없음", "/nokey")])
    fac = hotkeys.factory()
    assert fac["ext:nokey"] == "" and hotkeys.validate(fac) == []
    assert dict(hotkeys.validate({**fac, "/plan": ""})) == {"/plan": "미배정"}


def test_form_name_maps_slashes():
    assert hotkeys.form_name("/") == "hk_"
    assert hotkeys.form_name("/issues") == "hk_issues"
    assert hotkeys.form_name("/infra/claude") == "hk_infra_claude"


# ---- T2 · 적재·저장·캐시 -----------------------------------------------------

@pytest.fixture(autouse=True)
def _reset_hotkey_cache():
    """ui 의 프로세스 캐시는 전역이다 — 공장값에서 시작한다(콘솔이 기동 때 `hotkeys.warm` 으로 하는 일). 바꾼 값은 루트 conftest 의
    `_keep_setting_caches` 가 되돌린다."""
    ui.set_hotkeys(hotkeys.factory(), True)


def test_load_without_rows_is_factory_and_on():
    conn = tracker.connect()
    assert hotkeys.load(conn) == (hotkeys.factory(), True)
    conn.close()


def test_load_is_lenient_broken_json_unknown_paths_bad_chars():
    conn = tracker.connect()
    tracker.setting_set(conn, hotkeys.KEY_MAP, "{not json")
    assert hotkeys.load(conn)[0] == hotkeys.factory()
    tracker.setting_set(conn, hotkeys.KEY_MAP, json.dumps(
        {"/issues": "z", "/nowhere": "q", "/plan": "PP"}))
    m, _on = hotkeys.load(conn)
    assert m["/issues"] == "z"
    assert "/nowhere" not in m
    assert m["/plan"] == ""                       # 허용 밖 글자는 미배정으로 적재
    assert m["/decisions"] == hotkeys.factory()["/decisions"]
    conn.close()


def test_load_fills_new_screen_from_factory_unless_char_already_taken():
    conn = tracker.connect()
    stored = {p: c for p, c in hotkeys.factory().items() if p != "/keys"}
    stored["/issues"] = hotkeys.factory()["/keys"]   # 새 화면의 공장 글자를 선점
    tracker.setting_set(conn, hotkeys.KEY_MAP, json.dumps(stored))
    assert hotkeys.load(conn)[0]["/keys"] == ""
    stored["/issues"] = "i"
    tracker.setting_set(conn, hotkeys.KEY_MAP, json.dumps(stored))
    assert hotkeys.load(conn)[0]["/keys"] == hotkeys.factory()["/keys"]
    conn.close()


def test_enabled_flag_only_off_on_explicit_zero():
    conn = tracker.connect()
    assert hotkeys.load(conn)[1] is True
    tracker.setting_set(conn, hotkeys.KEY_ON, "0")
    assert hotkeys.load(conn)[1] is False
    tracker.setting_set(conn, hotkeys.KEY_ON, "1")
    assert hotkeys.load(conn)[1] is True
    conn.close()


def test_save_rejects_without_writing_a_row():
    conn = tracker.connect()
    m = hotkeys.factory()
    m["/issues"] = m["/decisions"]
    with pytest.raises(ValueError) as ei:
        hotkeys.save(conn, m, True)
    assert set(dict(ei.value.args[0])) == {"/issues", "/decisions"}
    assert tracker.setting_get(conn, hotkeys.KEY_MAP, "") == ""
    assert tracker.setting_get(conn, hotkeys.KEY_ON, "") == ""
    assert ui.hotkeys() == hotkeys.factory()
    conn.close()


def test_save_writes_two_rows_in_screen_order_and_warms_cache():
    conn = tracker.connect()
    m = hotkeys.factory()
    # "z" 는 #2348 판 2 로 풀렸다 — 다시 주지 않는다. 아직 아무 화면도
    # 안 쓰는 "7" 로 이 테스트의 임의 글자를 바꾼다(j 는 #1015 부터 바로가기).
    m["/issues"] = "7"
    tracker.setting_set(conn, hotkeys.KEY_MAP, json.dumps({"/nowhere": "q"}))   # 지금 칸 밖의 저장 글자
    hotkeys.save(conn, m, False)
    raw = tracker.setting_get(conn, hotkeys.KEY_MAP, "")
    # slots() 칸이 그 순서로 앞에, 모르는 경로는 뒤에(#2171)
    assert list(json.loads(raw)) == [p for p, _l, _g in hotkeys.slots()] + ["/nowhere"]
    assert json.loads(raw)["/nowhere"] == "q"
    assert json.loads(raw)["/issues"] == "7"
    assert tracker.setting_get(conn, hotkeys.KEY_ON, "") == "0"
    assert ui.hotkeys()["/issues"] == "7"
    assert ui.hotkeys_on() is False
    conn.close()


def _plugin_off(monkeypatch, path="/assist"):
    """플러그인이 꺼진 동안 — 그 화면이 slots() 에서 빠진다. 되돌린 slots 를 돌려준다."""
    full = hotkeys.slots
    assert path in [p for p, _l, _g in full()]
    monkeypatch.setattr(hotkeys, "slots", lambda: [s for s in full() if s[0] != path])
    return full


def _no_duplicate_letters(mapping):
    letters = [ch for ch in mapping.values() if ch]
    return len(letters) == len(set(letters))


def test_save_while_plugin_off_keeps_its_letter_and_reenable_restores_it(monkeypatch):
    """#2171 — 켬 → 고쳐 저장 → 끔 → 그대로 저장 → 다시 켬 이 고친 글자를 되찾는다."""
    conn = tracker.connect()
    m, on = hotkeys.load(conn)
    m["/assist"] = "8"
    hotkeys.save(conn, m, on)
    full = _plugin_off(monkeypatch)
    off, on = hotkeys.load(conn)
    assert "/assist" not in off
    hotkeys.save(conn, off, False)                 # 켬·끔만 바꾸려는 저장도 같다
    assert json.loads(tracker.setting_get(conn, hotkeys.KEY_MAP, ""))["/assist"] == "8"
    monkeypatch.setattr(hotkeys, "slots", full)
    back, on = hotkeys.load(conn)
    assert back["/assist"] == "8" and on is False
    assert list(back) == [p for p, _l, _g in hotkeys.slots()]
    conn.close()


def test_reenabled_screen_whose_letter_was_taken_meanwhile_is_unassigned(monkeypatch):
    """#2171 — 꺼진 동안 다른 칸이 그 글자를 가져갔으면 다시 켜진 화면이 미배정이다(새 칸의 「선점됐으면 미배정」).
    같은 글자가 두 칸에 서지 않고, 그 칸은 빈 채로 다시 저장된다(#1434)."""
    conn = tracker.connect()
    m, on = hotkeys.load(conn)
    m["/assist"] = "8"
    hotkeys.save(conn, m, on)
    full = _plugin_off(monkeypatch)
    off, on = hotkeys.load(conn)
    off["/issues"] = "8"
    hotkeys.save(conn, off, on)
    monkeypatch.setattr(hotkeys, "slots", full)
    back, on = hotkeys.load(conn)
    assert back["/issues"] == "8" and back["/assist"] == ""
    assert _no_duplicate_letters(back)
    keep = frozenset(p for p, ch in back.items() if ch == "")
    hotkeys.save(conn, back, on, keep_empty=keep)
    assert hotkeys.load(conn)[0]["/assist"] == ""
    conn.close()


def test_load_never_puts_one_stored_letter_on_two_slots():
    """저장 행에 같은 글자가 두 칸이면(손으로 고친 행 등) 저장 순서의 앞 칸만 갖는다(#2171)."""
    conn = tracker.connect()
    tracker.setting_set(conn, hotkeys.KEY_MAP, json.dumps({"/plan": "8", "/issues": "8"}))
    m, _on = hotkeys.load(conn)
    assert m["/plan"] == "8" and m["/issues"] == ""
    assert _no_duplicate_letters(m)
    conn.close()


def test_warm_swallows_db_failure_and_keeps_cache(monkeypatch):
    def boom(path=None):
        raise sqlite3.OperationalError("잠김")
    # 캐시를 먼저 공장값으로 둔다 — 첫 시험으로 돌면 캐시는 모듈 초기값(`ui.HOTKEY_DEFAULTS`)이라 공장값과
    # 다를 수 있다(-n 4 분배 실측)
    monkeypatch.setattr(ui, "_HK", {"map": hotkeys.factory(), "on": True, "promo": True})
    monkeypatch.setattr(tracker, "connect", boom)
    assert hotkeys.warm() is False
    assert ui.hotkeys() == hotkeys.factory()
    assert ui.hotkeys_on() is True


# ---- T3 · 셸 배선·KEYS_JS 계약 -------------------------------------------------

# 전역에 실리는 JS 블롭 — 손으로 적지 않고 **web/ 에서 파생한다**(이슈 #735 발견 8).
# 손 목록은 SHELL_JS_PARTS 와 어긋나 여섯(SCROLL_KEEP, SHEET, PANEL, BLOB, BLAME,
# SCREENPREV)이 아래 두 검사에서 빠져 있었다. #738 이 남은 JS 를 모두 web/ 로 옮겨
# ui.py 에 남은 인라인 블롭은 없다. BLOB_JS 는 즉시 실행 함수 넷이라 중복 이름
# 검사를 스코프 단위로 바꿨다(결정 735.1). keys.js 는 파생에서 뺀다 — data-hk 의
# 주인이라 아래 검사가 따로 센다(#780 이 KEYS_JS 를 web/ 로 옮겼다).
# 이름 → 본문. 본문은 `ui` 의 상수가 아니라 파일에서 읽는다 — 플러그인 `web/` 의 전 화면 스크립트
# (판 G 의 google `caldrag.js`)는 `ui` 에 이름이 없다.
GLOBAL_JS_TEXT = {p.stem.upper() + "_JS": p.read_text(encoding="utf-8") for p in web_js_files()
                  if p.name != "keys.js"}
GLOBAL_JS = tuple(GLOBAL_JS_TEXT)


def test_global_js_covers_the_six_that_fell_out():
    """발견 8 의 재발 방지 — 손 목록 시절 빠져 있던 여섯이 모두 파생 목록에 든다
    (#735 가 셋을, #738 이 BLOB·BLAME·SCREENPREV 를 web/ 로 옮겼다)."""
    assert {"SCROLL_KEEP_JS", "SHEET_JS", "PANEL_JS",
            "BLOB_JS", "BLAME_JS", "SCREENPREV_JS"} <= set(GLOBAL_JS)


def test_drawer_links_carry_data_hk_from_cache():
    html = ui.drawer("/")
    for p, _l, _g in hotkeys.screens():
        if ui.HOTKEY_DEFAULTS[p] == "":      # 글자 없이 등록한 플러그인 칸(이슈 #20183)은 배지 없이 선다
            assert f'href="{p}"' in html and f'href="{p}" data-hk' not in html, p
            continue
        assert f'href="{p}" data-hk="{ui.HOTKEY_DEFAULTS[p]}"' in html, p
    ui.set_hotkeys({"/issues": "z"}, True)
    html = ui.drawer("/")
    assert 'href="/issues" data-hk="z"' in html
    assert 'href="/decisions" data-hk' not in html       # 캐시에 없는 경로는 배지 없음


def test_page_loads_keys_js_last_only_when_on():
    html = inline_assets(ui.page("t", "<p>b</p>"))
    assert "window._hk" in html
    # 키 자산은 키 표 JSON(#2345 판단 18) 다음 keys.js 다 — 그 덩이가 여전히 마지막 스크립트다.
    assert html.rindex("<script>") == html.rindex("<script>window._WDKEYS=" + keytable.as_json() + ";\n;\n" + ui.KEYS_JS)
    ui.set_hotkeys(hotkeys.factory(), False)
    # 끔 갈래도 자산을 펼쳐서 본다 — 안 펼치면 keys.js 가 **무조건** 실리는
    # 변이도 초록이다(참조만 늘고 본문 글자는 어차피 페이지에 없으니).
    html = inline_assets(ui.page("t", "<p>b</p>"))
    assert "window._hk" not in html
    # data-hk **속성값**(a.ditem 이 실제로 다는 것)만 검사한다 — 정적 CSS
    # 선택자 `a.ditem[data-hk]::after`(T4, 이슈 #349)는 hotkeys 켬/끔과
    # 무관하게 항상 실려 있고, 속성이 없으면 아무 것도 안 그린다.
    assert 'data-hk="' not in html


def test_kbdbase_rides_the_shell_bundle_even_when_keys_are_off():
    # 판단 28(#2345) — Esc 복귀·거르기 칸 ↓/Enter 는 단축키를 꺼도 남는다: 키 자산이 아니라 셸 번들(kbdbase.js)에 산다.
    ui.set_hotkeys(hotkeys.factory(), False)
    try:
        html = inline_assets(ui.page("t", "<p>b</p>"))
        assert "window._kb0=" in html and "window._hk" not in html
    finally:
        ui.set_hotkeys(hotkeys.factory(), True)


def test_keys_js_contract_strings():
    js = ui.KEYS_JS
    for needle in ("isComposing", "requestSubmit",
                   "window.esqRowActs.done(r.row)", "details.rowmenu", "#new", "'/search'",
                   # ? 는 /keys 로 바로 가지 않고 이 화면의 키 겹침을 띄운다(#1077) —
                   # 전체 목록으로 가는 길은 그 겹침 안 링크다.
                   'href="\'+WDB+\'/keys"', "showHelp", "hk-g", "preventScroll", "input.edittog",
                   "input[name=q]", "input[name=title]", "a.ditem[data-hk=",
                   "e.repeat", "defaultPrevented", "offsetParent",
                   # 결정 행 단축키(이슈 #404 R14) — j/k 가 링크 없는 .drow
                   # 를 잡고, d/u/1~9 가 그 행 안의 폼을 이 선택자들로 찾는다.
                   "form.def", "form.rev", "button[name=opt]"):
        assert needle in js, needle
    # 글 칸 판정과 행 모집단(.row.drow 포함)은 늘 실리는 키 바탕으로 옮겼다(#2345 판단 28) — 같은 글자를 그쪽에서 잰다.
    # 키 글자 읽기(한글 자판은 e.code 물리 자리)도 그쪽이다 — 끔에서도 사는 Ctrl+K 가 같은 규칙으로 읽는다.
    for needle in ("[contenteditable]", ".row.drow", "e.code"):
        assert needle in ui.KBDBASE_JS, needle
    assert "var ch=K0.ch;" in js
    assert re.search(r"\.submit\(\)", js) is None      # 가드·confirm 우회 금지(스펙 3g)
    # g 연타는 대기 갱신(스펙 3c) — pend 분기 안에서 disarm() 전에 재무장해야
    # `g g x` 가 세 번째 키를 단일 글자 동작(quickdone 등)으로 흘리지 않는다.
    assert "if(c==='g'){e.preventDefault();arm();return;}" in js
    # 결정 키 case 줄 자체를 그물에 박는다(Ruling R16) — 위 루프의 부분
    # 문자열(form.def 등)만으로는 "그 selector 가 어딘가 있다"만 재서
    # `case 'd':` 를 통째로 지워도 그물이 초록이었다(2026-09-08 뮤테이션
    # 체크 실측). ui.KEYS_JS 에서 그대로 복사한 byte-exact 줄이다.
    assert ("case 'd':e.preventDefault();answerRow"
            "('form.def button[type=submit]');break;") in js
    assert ("case 'u':e.preventDefault();answerRow"
            "('form.rev button[type=submit]');break;") in js
    assert ("case '1':case '2':case '3':case '4':case '5':case '6':"
            "case '7':case '8':case '9':\n"
            "          e.preventDefault();if(answerRow"
            "('button[name=opt][value=\"'+c+'\"]:not(.sq)'))used('num');else fixGo(c);break;") in js   # 답을 골랐을 때만 센다(#2346)
    # 판단 32(#2345)·33(#20056) — 숫자 키로 친 답과 권장만 있는 결정의 d 는 바로 보내지 않는다: answerRow 는 그 단추(slow)를
    # 10초 유예(grace)에 넘기고, 보내기는 유예가 끝나거나 Enter 일 때 유예 쪽이 한다. 그 밖의 d·u 는 바로 보낸다.
    # 마우스 「이걸로 답」은 폼 그대로라 바로 간다. 실제로 갈리는지는 test_keys_layer_js 의 node 시험이 잰다.
    body = js[js.index("function answerRow("):]
    body = body[:body.index("\n  }\n")]
    assert "if(slow(bs[i]))grace(bs[i]);else submitForm(bs[i]);return true;" in body
    assert "pagehide" in js and "visibilitychange" in js


def test_keys_js_two_pane_rules():
    """작업 흐름의 목록과 동작 판(이슈 #1082 → #20145). → · . · r 이 판을 열고 들어가고 ← · Esc 가 나오는 것은
    test_flow_click_js 가 실제 브라우저로 잰다."""
    js = ui.KEYS_JS
    # 펼침 칸 있는 행의 펼침 할 일이 먼저, 없으면 지금처럼 목록↔판(이슈 #20284 고친 사실 1 — 동작은 test_flow_rel_js)
    assert "if(paneOf(it))return relKey(rs,i,k)||across(rs,i,k);" in js
    # 판을 여닫는 일은 flow.js 손잡이 하나로 — 키 층이 자리를 직접 열거나 숨기지 않는다
    assert "P.open(row," in js and "window._wfPanel.close(true)" in js
    # 작업 흐름 밖(손잡이가 없는 화면)에서는 종전 길로 흐른다
    assert "return !!P&&panelRow(row)" in js and "if(window._wfPanel&&window._wfPanel.isOpen())" in js
    # j/k ↑↓ 는 제 자리 안에서만
    # (#1179 — 고른 행에서 출발한 ↓ 가 더 갈 데 없으면 그 행에 포커스만 준다)
    assert "if(j<0||j>=rs.length||(pn&&paneOf(rs[j].row)!==pn)){if(!held)focusRow(rs,i);return;}" in js
    # 겹침 도움말(#2345 판단 18) — 판이 닫혀 있어도 → 와 r 이 그 판을 여는 키라 목록 화면이면 선다
    by = {r.keys: r.when for r in keytable.ROWS if r.when not in ("[data-perf]", "#sky-root", "dialog.ph-cmp[open]", "[data-th-list]")}   # 성능 탭 그래프 줄(#20163)·이슈 스카이라인 사건 옮김(#20328 판 3)·사진과 글 견주기(#20792)·아이디어의 묶기와 따로(#20897)는 따로
    for keys in (("←", "→"), ("r",)):
        assert "[data-pane=list]" in by[keys].split(", "), keys


def test_help_overlay_contract():
    """? 겹침(#2345 판단 17·18·20) — 키 표 하나(window._WDKEYS)에서 이 화면 키만 그린다. 옛 손 목록(helpRows)은 걷었다.
    클래스 이름 keyhelp 는 라이브 하네스 셋(keys.mjs·walk-keys.mjs·keyboard-only.mjs)이 찾는다."""
    js = ui.KEYS_JS
    for needle in ("dialog", "keyhelp", "이 화면 단축키", "전체 목록과 글자 바꾸기 — 단축키 화면", "data-wd-help",
                   "키·하는 일 필터", "단축키 필터", "hkclose", "filter_list", "expand_more",
                   "이 화면에서 되는 키만 — 다른 화면의 키는 필터 칸에 쳐서 찾는다", "에 맞는 키가 없다 — ", "전체 목록에서 찾기",
                   "window._WDKEYS"):
        assert needle in js, needle
    assert "helpRows" not in js
    assert "이 화면의 단축키" not in js and "전체 단축키와 바꾸기" not in js     # 옛 제목·링크 글(판단 43 「단축키」 하나로)
    # 글쇠가 아닌 이름 — 서버 key_html 과 같은 셋(keytable.SPECIAL)을 상자 없이 그린다
    m = re.search(r"var SPECIAL=(\[[^\]]*\]);", js)
    assert m and json.loads(m.group(1).replace("'", '"')) == list(keytable.SPECIAL)


def test_flow_js_contract_strings():
    """작업 흐름 화면 스크립트(이슈 #1082 태스크 7·8 → #20145) — 폰 판정, 조각 주소, 갱신 가드, 포커스 복원."""
    js = ui.FLOW_JS.based("/watchdog")                # 접두를 품은 판(개인 모드 글자는 `WDB +` 가 없다 — R28)
    for needle in ("matchMedia('(max-width:1179px) and (pointer:coarse)')", "WDB + '/issues/' + encodeURIComponent(id) + '/panel'",
                   "frag(WDB + '/issues/flow' + fq(q))", "document.visibilityState !== 'visible'",
                   "}, 30000);", "window._focusKeep.key(old)", "window._focusKeep.restore(node, fk)",
                   "window._focusKeep.save(r)", "details.rowmenu[open]", "<a data-wf-pri href=\"' + WDB + '/issues/'",
                   "[data-pane=list] details[open]", "node.matches('[data-pane=list]')",
                   "window._wfPanel = {open:", "'wd:entered'", "window.addEventListener('keydown'"):
        assert needle in js, needle
    assert "http-equiv" not in js and "location.reload" not in js
    # 판은 부를 때만 — 두 번 누름·폭 문턱·두 단·「고른 이슈가 없다」 안내는 걷었다(이슈 #20145)
    assert "dblclick" not in js and "min-width:1180px" not in js and "data-two" not in js and "data-nosel" not in js
    # 마우스를 올리기만 해서는 판을 바꾸지 않는다(이슈 #20090 — 150ms 머묾 고르기를 걷었다), 폭마다 행 주소를 돌리지도 않는다
    assert "mouseover" not in js and "data-go-info" not in js and "}, 150);" not in js
    assert "merge-strip" not in js and "/merge/strip" not in js          # 머지 띠는 이슈 화면에서 뺐다(이슈 #2344)
    # 자리는 data 속성으로만 찾는다(클래스 이름은 flow_view 몫) — 서버 조각이 없는 판(이슈 없는 세션·받기 실패)을 짓는 마크업만 이름을 적는다
    assert "wf-" not in re.sub(r'data-wf-[a-z]+|class="wf-[a-z0-9-]+"', "", js)


def test_data_hk_is_unique_to_keys_js():
    # #780 부터 keys.js 는 남의 표식도 읽는다(data-reorder·data-rows) — 여기서 재는 것은
    # data-hk 가 keys.js 만의 것인가다.
    assert "data-hk" in set(re.findall(r"data-[a-z]+", ui.KEYS_JS))
    others = set()
    for name in GLOBAL_JS:
        others |= set(re.findall(r"data-[a-z]+", GLOBAL_JS_TEXT[name]))
    for f in module_sources():
        # keytable.py 는 keys.js 가 읽는 키 표다(#2345 판단 18 — 툴팁 키 `a.ditem[data-hk]` → `g {hk}`) — 주인의 자료다
        if os.path.basename(f) not in ("ui.py", "keytable.py"):
            with open(f, encoding="utf-8") as fh:
                others |= set(re.findall(r"data-[a-z]+", fh.read()))
    for p in web_js_files():                  # ui.py 에서 옮긴 셸 스크립트(#735)
        if p.name == "keys.js":               # 주인 자신(#780 이 옮겼다)
            continue
        others |= set(re.findall(r"data-[a-z]+", p.read_text(encoding="utf-8")))
    assert "data-hk" not in others


def test_no_duplicate_function_names_within_a_js_blob():
    """함수 선언 이름이 한 스코프 안에서 겹치면 **나중 선언이 스코프
    전체를 덮어써**, 앞선 선언의 호출부가 전부 엉뚱한 함수를 부른다(JS
    함수 선언 호이스팅 — 타입 에러도 안 나고 문자열 그물도 못 잡는다).

    실측(2026-09-08, 이슈 #404 Task 9 라이브 게이트): `move()` 안의
    `go(rs,i)`(커서 이동, 이슈 #349) 호출이 이름이 겹친 `go(u)`(URL 이동,
    커밋 338931d7b)로 덮여 `i+d`(정수)가 버려지고 `location.href` 에 행
    배열이 배정돼 `[object Object],...` 로 내비게이션했다 — `j`/`k` 를 쓰는
    **모든** 화면이 깨져 있었다(main 에도 있던 결함). pytest 4천여 건이
    전부 초록인 채로 이 결함이 살아 있었다 — 문자열 계약은 "그 이름의
    함수가 있다"만 재지 "그 이름이 하나뿐이다"는 안 쟀다. 재발 방지 그물.

    **스코프 단위로 센다**(이슈 #738, 결정 735.1). 블롭 하나에 즉시 실행 함수가
    여럿이면(blob.js 는 넷) 서로 다른 스코프의 같은 이름은 결함이 아니다 — 블롭
    단위로 세면 그것을 겹침으로 센다. 걷기 도우미가 스스로 맞는지는 아래 변이
    테스트가 잰다."""
    for name in ("KEYS_JS",) + GLOBAL_JS:
        decls = js_function_decls(GLOBAL_JS_TEXT.get(name) or getattr(ui, name))
        dupes = sorted({n for n, sc in decls if decls.count((n, sc)) > 1})
        assert not dupes, f"{name} 안에서 함수 이름이 한 스코프에 겹친다: {dupes}"


def _dupes(js):
    decls = js_function_decls(js)
    return sorted({n for n, sc in decls if decls.count((n, sc)) > 1})


def test_scope_walk_catches_the_historical_go_collision():
    """2026-09-08 의 실제 결함 모양 — 한 즉시 실행 함수 안의 `go` 둘. 스코프
    단위로 바꾼 뒤에도 이것은 겹침이어야 한다."""
    js = ("(function(){\n  function go(rs,i){rs[i].focus();}\n"
          "  function move(d){go(rows(),i+d);}\n"
          "  function go(u){location.href=u;}\n})();\n")
    assert _dupes(js) == ["go"]


def test_scope_walk_separates_sibling_iifes_and_nested_functions():
    """blob.js 모양 — 형제 즉시 실행 함수의 같은 이름, 그리고 바깥 함수와 같은
    이름을 쓰는 안쪽 함수의 지역 선언은 겹침이 아니다."""
    js = ("(function(){ function apply(){} apply(); })();\n"
          "(function(){ function apply(m){ function apply(){} } })();\n")
    assert _dupes(js) == []


def test_scope_walk_is_not_fooled_by_braces_in_strings_comments_and_regex():
    """글자 속 괄호를 괄호로 세면 스코프 경계가 밀려, 같은 스코프의 겹침을 다른
    스코프로 오판한다(초록인 채 결함을 놓친다). 문자열·템플릿·주석·정규식 속
    `}` 뒤에서도 겹침을 잡아야 한다."""
    js = ("(function(){\n  function a(){return '}}';}\n"
          "  var t=`}${'{'}}`; /* } */ // }\n"
          "  var r=/[}]\\}/g;\n"
          "  function a(){}\n})();\n")
    assert _dupes(js) == ["a"]


def test_scope_walk_reads_division_after_postfix_increment():
    """`i++/2` 의 `/` 를 정규식으로 읽으면 같은 줄 다음 `/` 까지를 지워, 그 사이
    선언이 사라지고 겹침이 조용히 빠진다(리뷰 Minor)."""
    js = "var y=i++/2; function g(){} var z=q/3; function g(){}\n"
    assert _dupes(js) == ["g"]


def test_scope_walk_refuses_unbalanced_input():
    """걷기가 틀리면 초록 대신 멈춘다 — 조용히 틀린 스코프로 세면 그물이 빈다."""
    import pytest
    from helpers import JsScanError
    with pytest.raises(JsScanError):
        js_function_decls("(function(){ function a(){} ")
    # 끝 개행 없는 파일(web/navfold_boot.js 꼴)에서 정규식이 EOF 에 닿으면 끝까지
    # 지우고 초록을 내던 자리(리뷰 Minor)
    with pytest.raises(JsScanError):
        js_function_decls("var z={a:1}/2;function g(){}function g(){}")


# ---- T4 · CSS ----------------------------------------------------------------

from helpers import css_rule, media_block  # noqa: E402


def test_css_focus_ring_cursor_and_kbd():
    css = ui.CSS
    assert "outline:2px solid var(--accent)" in css_rule(css, ":focus-visible")
    assert "outline-offset:-2px" in css_rule(
        css, ".chip:focus-visible,a.ditem:focus-visible")
    assert "outline:2px solid var(--accent)" in css_rule(css, ".row:focus-within")
    assert "scroll-margin" in css_rule(css, ".row")
    assert "border-radius" in css_rule(css, "kbd")


def test_hotkey_input_width_outranks_the_generic_form_rule():
    """글자 한 칸 입력의 폭 규칙이 **캐스케이드에서 이긴다**(이슈 #395 C2).

    여기 있던 `assert "width" in css_rule(css, ".hkin input")` 는 규칙이
    *있는지*만 재서, 그 규칙이 공통 폼 규칙(`input[type=text]…{width:100%}`)과
    특이도 (0,1,1) 동률이라 **뒤에 선언된 쪽에 지고 있는데도** 초록이었다.
    실측 렌더 폭은 44px 이 아니라 268.4px 이었고, 그 넘침이 `/keys` 문서를
    폰 420(뷰포트 390)으로 밀어 하단 탭 마지막 칸을 화면 밖으로 냈다.

    그래서 재는 것을 바꾼다 — 선언의 존재가 아니라 **타입 칸이 붙어 있는지**
    (= 공통 규칙보다 특이도가 높은지)다. 다만 이건 여전히 문자열이다:
    **실효 폭을 재는 정본 그물은 `tests/live/layout.mjs` 의 [3]**(렌더된 폭
    44px)이고, 그쪽이 이 판의 변이에서 실제로 빨개지는 것을 확인했다."""
    css = ui.CSS
    assert "\n.hkin input[type=text]{" in css, "타입 칸이 빠지면 공통 규칙에 진다"
    assert "\n.hkin input{" not in css
    assert "width:44px" in css_rule(css, ".hkin input[type=text]")


def test_rail_badge_rule_lives_in_the_1180_block():
    """배지 선언은 **레일이 있는 폭 안에만** 산다 — 밖으로 새면 폰 드로어에도
    배지가 생긴다. 그 계약을 `count == 1` 상수로 적었더니 이슈 #414 가 `.on`
    갈래를 더하며 곧바로 어긋났다(규칙이 늘면 상수도 늘 뿐 계약은 그대로다).
    그래서 세는 것은 **블록 밖 잔량 0** 이다."""
    css = ui.CSS
    block = media_block(css, "@media (min-width:1180px){")
    # #2345 판단 3·30 — 「g i」 두 타를 상자 없는 흐린 12px 글자로 **늘** 그린다(g 를 누르는 동안은 진하게).
    assert "a.ditem[data-hk]::after{content:'g ' attr(data-hk);margin-left:auto;font-size:calc(12px * var(--uz, 1));" in block
    assert "body.hk-g a.ditem[data-hk]::after{color:var(--text);font-weight:600}" in block
    # 이슈 #414 — 켜진 행은 바탕이 --accent 라 --muted 회색 글자가 1.04:1 로
    # 묻혔다. 여기서 지키는 것은 갈래의 **자리**뿐이고, 대비를 실제로 재는
    # 정본 그물은 `tests/live/layout.mjs` 의 [14] 다(문자열로는 못 잡는다).
    # g 를 누르는 동안(위 --text 갈래, 특이도가 더 높다)에도 켜진 행은 뒤집힌 잉크다.
    assert ("a.ditem.on[data-hk]::after,body.hk-g a.ditem.on[data-hk]::after"
            "{color:var(--accent-ink)}") in block
    # 접힌 레일(56px)·표지 동안(body.hinting)은 숨긴다(판단 12·30).
    assert ("html.navfold a.ditem[data-hk]::after,body.hinting a.ditem[data-hk]::after"
            "{display:none}") in block
    # 블록 밖 잔량 0 — 밖으로 새면 폰 드로어에도 글자가 선다(판단 29).
    assert css.count("a.ditem[data-hk]::after") == block.count("a.ditem[data-hk]::after")
    assert css.count("a.ditem.on[data-hk]::after") == block.count("a.ditem.on[data-hk]::after")
    assert css.count("body.hk-g") == block.count("body.hk-g")
    # 옛 배지 꼴(글자 상자·g 때만)은 걷었다 — 상자는 한 번 누르는 키에만(판단 30).
    assert "content:attr(data-hk)" not in css


def _rail_foot_cases(monkeypatch):
    """(모드 이름, 드로어 HTML) — 드로어는 개인 모드 하나다(팀 모드는 #2294 판 B 가 걷었다)."""
    import config
    monkeypatch.setattr(config, "BASE_PATH", "")
    yield "personal", ui.drawer("/")


def test_rail_foot_on_and_off(monkeypatch):
    """레일 맨 아래 한 줄(#2345 판단 20·28·43) — 켬은 「이 화면 단축키 ?」(누르면 `?` 겹침, 스크립트 없으면 /keys),
    끔은 같은 자리가 「단축키 꺼짐 — 켜기」(단축키 화면으로) — 끄면 입구째 사라져 돌아갈 길이 없던 r1 을 고쳤다."""
    try:
        ui.set_hotkeys(hotkeys.factory(), True)
        for mode, html in _rail_foot_cases(monkeypatch):
            foot = html[html.index('<a class="drfoot'):]
            foot = foot[:foot.index("</a>")]
            assert "data-wd-help" in foot and "이 화면 단축키" in foot and "<kbd>?</kbd>" in foot, mode
            assert 'href="/keys"' in foot and "keyboard" in foot, mode
            assert html.index('<a class="drfoot') > html.rindex('class="ditem'), mode      # 레일 맨 아래
            # 레일은 바닥 묶음(단축키 줄 + 레일 접기, 이슈 #20179 판 4)에서 끝난다 — 그 뒤는 메뉴 숫자·보는 저장소 스크립트뿐이다(이슈 #20115)
            assert html.endswith(f'레일 펴기</span></button></div></aside><script src="{ui.MENUCNT_JS_URL}"></script>'
                                 f'<script src="{ui.SCOPE_JS_URL}"></script>'), mode
            assert html.index('<a class="drfoot') < html.index('<button class="dfold"'), mode   # 레일 접기는 단축키 줄 아래
        ui.set_hotkeys(hotkeys.factory(), False)
        for mode, html in _rail_foot_cases(monkeypatch):
            foot = html[html.index('<a class="drfoot off"'):]
            foot = foot[:foot.index("</a>")]
            assert "단축키 꺼짐 — 켜기" in foot and 'href="/keys"' in foot, mode
            assert "data-wd-help" not in html and "이 화면 단축키" not in html, mode
    finally:
        ui.set_hotkeys(hotkeys.factory(), True)


def test_rail_foot_is_not_a_ditem(monkeypatch):
    """글자 표·표지·폰 시트가 `a.ditem` 을 화면 칸으로 센다 — 바닥 줄이 그 모집단에 끼면 안 된다."""
    for mode, html in _rail_foot_cases(monkeypatch):
        tags = re.findall(r'<a class="drfoot[^"]*"', html)
        assert len(tags) == 1, mode
        assert "ditem" not in tags[0], mode
    css = ui.CSS
    block = media_block(css, "@media (min-width:1180px){")
    assert ".drfoot{display:none}" in css[:css.index("@media (min-width:1180px){")]   # 폰 드로어엔 없다
    # 바닥 묶음(`.drfeet` — 단축키 줄과 레일 접기)이 붙는다(이슈 #20179 판 4)
    assert "position:sticky;bottom:0" in block[block.index(".drfeet{"):]


# ---- T5 · /keys 화면·저장 --------------------------------------------------------

import keys_page  # noqa: E402


def _f(**kw):
    return {k: [v] for k, v in kw.items()}


def _full(**over):
    """전체 폼(표식 있음) — 모든 화면 칸을 공장값으로 채우고 over 로 덮는다."""
    fields = {hotkeys.form_name(p): c for p, c in hotkeys.factory().items()}
    fields.update(_form="keys", token="T", hk_enabled="1")
    fields.update(over)
    return {k: [v] for k, v in fields.items()}


def test_keys_page_renders_every_screen_input_and_fixed_table():
    html = keys_page.render_page("T")
    for p, label, _g in hotkeys.screens():
        assert (f'name="{hotkeys.form_name(p)}" value="{ui.HOTKEY_DEFAULTS[p]}"'
                in html), p
        assert f'aria-label="{label} 글자"' in html
    assert html.count('maxlength="1"') == len(hotkeys.slots())
    for k in ("<kbd>j</kbd>", "<kbd>x</kbd>", "<kbd>?</kbd>", "<kbd>Esc</kbd>",
              keytable.key_html(("Ctrl", "Enter")), "<kbd>n</kbd>", "<kbd>/</kbd>",
              "<kbd>e</kbd>", "<kbd>.</kbd>", "<kbd>Enter</kbd>", "<kbd>g</kbd>"):
        assert k in html, k
    assert 'name="_form"' in html and 'value="keys"' in html
    assert 'name="hk_enabled" value="1" checked' in html
    assert 'name="reset" value="1"' in html
    assert 'action="/keys/save"' in html
    assert "저장 안 됨" not in html


def test_keys_page_documents_decision_keys():
    """결정 행 단축키(이슈 #404 R14) — `/keys` 는 설명이자 설정이라, FIXED
    에 한 줄이라도 빠지면 사용자가 존재를 모르는 키가 된다."""
    html = keys_page.render_page("tok")
    assert "결정" in html
    for k in ("<kbd>1</kbd>", "<kbd>9</kbd>", "<kbd>d</kbd>", "<kbd>u</kbd>"):
        assert k in html, k


def test_keys_page_documents_trace_keys():
    """코드 추적(이슈 #749) — 네 글자와 Ctrl+클릭이 고정 표에 선다. d·u 는 결정 행 줄과
    따로 「코드 화면에서」 줄이다(e·Enter·Esc 와 같은 꼴)."""
    # 키 표 하나(#2345)에서는 줄 글이 「짧은 하는 일 — 옛 글」 꼴이라 옛 글은 머리가 아니라 「 — 」 뒤에 있다.
    rows = [(k, d) for k, d in keys_page.FIXED if " — 코드 화면에서 커서 낱말의" in d]
    assert [k for k, _d in rows] == ["<kbd>d</kbd>", "<kbd>r</kbd>", "<kbd>i</kbd>", "<kbd>u</kbd>"]
    assert any(k == keytable.key_html(("Ctrl", "클릭")) and "정의" in d for k, d in keys_page.FIXED)
    html = keys_page.render_page("tok")
    assert "커서 낱말의 사용처" in html and "Shift+우클릭은 브라우저 메뉴" in html


def test_keys_page_marks_unassigned():
    ui.set_hotkeys(hotkeys.factory(), True)
    conn = tracker.connect()
    stored = dict(hotkeys.factory())
    stored["/plan"] = ""
    tracker.setting_set(conn, hotkeys.KEY_MAP, json.dumps(stored))
    conn.close()
    html = keys_page.render_page("T")
    assert 'name="hk_plan" value=""' in html
    assert "글자 없음" in html          # 판단 48 — 「미배정」 대신 「글자 없음」(까닭이 있으면 공장값과 그 글자를 쓰는 칸)


def test_save_full_form_semantics():
    # "z" 는 #2348 판 2 로 풀렸다 — 다시 주지 않는다. "j" 는 #1015 부터 바로가기의 공장값이라 겹친다 — "7".
    code, body, loc = keys_page.handle_save(_full(hk_issues="7", hk_enabled=""))
    assert (code, body) == (200, "") and loc.startswith("/keys?saved=")   # 판단 42 — 저장한 뒤 한 줄의 쿼리
    conn = tracker.connect()
    m, on = hotkeys.load(conn)
    conn.close()
    assert m["/issues"] == "7" and on is False           # 체크 없음(빈 값) = 끔
    assert ui.hotkeys()["/issues"] == "7" and ui.hotkeys_on() is False


def test_save_full_form_missing_field_means_unassigned_and_is_rejected():
    form = _full()
    del form["hk_plan"]
    code, body, loc = keys_page.handle_save(form)
    assert (code, loc) == (400, "")
    assert "저장 안 됨" in body and "일정: 미배정" in body
    conn = tracker.connect()
    assert tracker.setting_get(conn, hotkeys.KEY_MAP, "") == ""
    conn.close()


def test_save_duplicate_rejected_keeps_submitted_values_in_form():
    dup = hotkeys.factory()["/decisions"]
    code, body, loc = keys_page.handle_save(_full(hk_issues=dup))
    assert (code, loc) == (400, "")
    assert "겹친다" in body
    assert f'name="hk_issues" value="{dup}"' in body
    assert 'class="row bad"' in body
    assert ui.hotkeys() == hotkeys.factory()


def test_partial_post_changes_only_sent_fields():
    # "z" 는 #2348 판 2 로 풀렸다 — 다시 주지 않는다. "j" 는 #1015 부터 바로가기의 공장값이라 겹친다 — "7".
    code, _b, loc = keys_page.handle_save(_f(token="T", hk_issues="7"))
    assert code == 200 and loc.startswith("/keys?saved=")               # 판단 42
    conn = tracker.connect()
    m, on = hotkeys.load(conn)
    assert m["/issues"] == "7" and m["/plan"] == hotkeys.factory()["/plan"]
    assert on is True                                     # 표식 없는 POST 는 스위치를 안 끈다
    keys_page.handle_save(_f(token="T", hk_enabled="0"))
    assert hotkeys.load(conn)[1] is False
    keys_page.handle_save(_f(token="T", hk_enabled="maybe"))
    assert hotkeys.load(conn)[1] is False                 # 명시값 아니면 무시
    conn.close()


def _store_with_new_slot_unassigned(conn):
    """새 칸(저장 뒤 늘어난 칸)의 공장값 글자를 사람이 다른 칸에 이미 써 둔 표 — 적재가 그 칸을 미배정("")으로 둔다.
    라이브에서는 플러그인 바로가기 「사이트 대장」의 공장값 x 를 사람이 세션 목록에 써 둔 꼴이다(#1434 실측)."""
    fac = hotkeys.factory()
    stored = {p: c for p, c in fac.items() if p != "/plan"}   # /plan 은 저장 뒤 늘어난 칸
    stored["/issues"] = fac["/plan"]                          # 그 공장값 글자를 사람이 이미 썼다
    tracker.setting_set(conn, hotkeys.KEY_MAP, json.dumps(stored))
    conn.commit()
    m, _on = hotkeys.load(conn)
    assert m["/plan"] == ""
    return m


def test_save_keeps_slot_left_unassigned_by_load():
    """#1434 — 적재가 비워 둔 칸 하나 때문에 어떤 저장도 400 이 되면 「화면이 늘어도 저장된 표가 안 깨진다」(명세 3f)가
    저장에서 깨진다. 그 칸은 빈 채로 저장된다 — 켬/끔 부분 POST 도, 그 칸을 빈 채로 둔 전체 폼도."""
    conn = tracker.connect()
    _store_with_new_slot_unassigned(conn)
    code, _b, loc = keys_page.handle_save(_f(token="T", hk_enabled="0"))
    assert code == 200 and loc.startswith("/keys?saved=")               # 판단 42
    m, on = hotkeys.load(conn)
    assert on is False and m["/plan"] == ""
    code, _b, loc = keys_page.handle_save(_full(hk_issues=m["/issues"], hk_plan=""))
    assert code == 200 and loc.startswith("/keys?saved=")               # 판단 42
    assert hotkeys.load(conn) == (m, True)
    conn.close()


def test_save_still_rejects_a_slot_the_person_cleared():
    """사람이 지운 칸(저장 직전 표에 글자가 있던 칸)은 종전대로 미배정 거절이다(D6)."""
    conn = tracker.connect()
    m = _store_with_new_slot_unassigned(conn)
    code, body, loc = keys_page.handle_save(_full(hk_issues=m["/issues"], hk_plan="", hk_decisions=""))
    assert (code, loc) == (400, "")
    assert "결정: 미배정" in body and "일정: 미배정" not in body
    conn.close()


def test_reset_restores_factory_letters():
    keys_page.handle_save(_f(token="T", hk_issues="7"))
    form = _full(reset="1")
    for p, _l, _g in hotkeys.screens():
        form[hotkeys.form_name(p)] = [""]
    code, _b, loc = keys_page.handle_save(form)
    assert code == 200 and loc.startswith("/keys?saved=")               # 판단 42
    conn = tracker.connect()
    assert hotkeys.load(conn) == (hotkeys.factory(), True)
    conn.close()


# ---- T6 · 콘솔 배선 -------------------------------------------------------------

import console        # noqa: E402
import settings_page  # noqa: E402
from helpers import LiveConsole  # noqa: E402


def test_routes_are_wired_in_source():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "console.py"), encoding="utf-8") as fh:
        src = fh.read()
    assert 'u.path == "/keys"' in src
    assert 'u.path == "/keys/save"' in src
    assert "hotkeys.warm()" in src.split("def main():")[1]


def test_live_routes_get_and_post(monkeypatch):
    # "z" 는 #2348 판 2 로 풀렸다 — 다시 주지 않는다. "j" 는 #1015 부터 바로가기의 공장값이라 겹친다 — "7".
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as live:
        code, html = live.get("/keys")
        assert code == 200 and 'name="hk_issues"' in html
        code, _loc, _b = live.post("/keys/save", {"hk_issues": "7"}, token="nope")
        assert code == 403
        code, loc, _b = live.post("/keys/save", {"hk_issues": "7"}, token="tok")
        assert code == 302 and loc.startswith("/keys?saved=")           # 판단 42
        code, html = live.get("/issues")         # `/` 는 첫 화면으로 302 한다(#20145 판 2)
        assert code == 200 and 'href="/issues" data-hk="7"' in html


def test_settings_links_to_keys():
    # href="/keys" 하나만 보면 전역 드로어 링크(SUBNAV, 모든 화면에 있다)로도
    # 공허 통과한다 — 카드 고유 마크업(제목·앵커 문구)까지 잡아야 카드 삭제를
    # 잡는다.
    html = settings_page.render_page("T")
    assert 'href="/keys"' in html
    assert 'card-title">단축키<' in html
    assert '단축키 설정으로' in html


def test_stale_dev_letter_in_saved_map_blocks_nothing():
    """/keys 에 저장해 둔 표(hk.map)에 걷힌 `/dev` 의 `x` 가 남아 있어도 검증이
    통과하고, 그 글자를 다른 화면에 줄 수 있어야 한다 — 검증은 화면 목록 밖의
    경로를 안 본다(#748)."""
    import hotkeys
    saved = dict(hotkeys.factory())
    saved["/dev"] = "x"
    assert hotkeys.validate(saved) == []
    saved["ext:ledger"] = "8"            # 저장된 표에 걷힌 바로가기 칸(사이트 대장, #20008 에 걷혔다)이 남은 꼴
    saved["/gitbench"] = "7"             # 공장값 `x` 는 Git 작업대(#20182)가 쥔다 — 걷힌 `/dev` 의 `x` 를 다른 화면에 주려고 비운다
    saved["/issues"] = "x"
    assert hotkeys.validate(saved) == []
    assert "/dev" not in ui.HOTKEY_DEFAULTS


# ---- #2345 Task 4 · 옮겨 가는 키(g 글자 표·상태 줄·Home/End·f·r)와 글 칸 표식 셋 ----------------------

def _compose_renders(token="T"):
    import flow_view
    import issues
    import talkview
    row = {"id": 1, "size": "M", "title": "t", "project": "", "kind": "", "state": "open"}
    return (("flow_view", flow_view._log_line(token, 1, False, "")),
            ("issues", issues._composer(token, row, "/issues")),
            ("talkview", talkview._form_html(token, 1, "s", "")))


def test_compose_markers_exactly_three():
    """판단 24·「구현자 몫」 — `r` 이 가는 글 칸 표식(`data-wd-compose`)은 지금 제품의 칸 셋에만: 작업 흐름 「댓글·결정」,
    이슈 상세 「댓글·결정 기록」, 대화 면 「세션에 보낼 글」. 새 칸에 붙이려면 이 그물을 같이 고친다."""
    hits = {}
    for path in module_sources():
        with open(path, encoding="utf-8") as f:
            # 마크업 속성으로 다는 자리만 센다 — 선택자(`[data-wd-compose]`, keytable)·설명 글(`` `data-wd-compose` ``)은 밖
            n = len(re.findall(r" data-wd-compose[ >]", f.read()))
        if n:
            hits[os.path.basename(path)] = n
    # 넷째는 새 이슈 판의 글 칸(이슈 #2344 판 3 — 계획 「키보드 판단 51 표식」). 판이 닫혀 있으면 숨은 칸이라 `r` 이 안 간다
    # 다섯째는 규칙 화면 맡기기 폼의 글 칸(이슈 #20293 판 2, 시안 decisions.md 11절) — 판·시트가 열려야 보이는 칸이다
    # 여섯째는 대화(`/talk`, 이슈 #20544)의 새 대화 칸 첫 글 칸이다 — 새 대화 칸은 늘 보이는 칸이라 `r` 이 거기로 간다
    assert hits == {"flow_view.py": 1, "issues.py": 1, "talkview.py": 1, "newissue.py": 1, "rules_page.py": 1, "plainpage.py": 1}, hits
    try:
        ui.set_hotkeys(hotkeys.factory(), True)
        for mode, html in _compose_renders():
            assert html.count("data-wd-compose") == 1, mode
            assert html.count('class="cmphint"') == 1, mode
            ta = html[html.index("<textarea"):]
            assert "data-wd-compose" in ta[:ta.index(">")], mode           # 표식은 textarea 에
            assert '<span class="ch-out"><kbd>r</kbd> 로 여기 쓰기</span>' in html, mode
            assert html.index("data-wd-compose") < html.index('class="cmphint"') < html.index("</form>"), mode
        hint = dict(_compose_renders())
        assert "<kbd>Ctrl</kbd><kbd>Enter</kbd> 기록 · <kbd>Esc</kbd> 칸에서 나가기" in hint["flow_view"]
        assert "<kbd>Ctrl</kbd><kbd>Enter</kbd> 기록 · <kbd>Esc</kbd> 접기" in hint["issues"]      # 상세의 Esc 는 「기록 쓰기」를 접는다(이슈 #20621)
        # 대화 면은 보내는 때·임시저장 키가 그 사이에 선다(이슈 #20289 판단 18)
        assert ("<kbd>Ctrl</kbd><kbd>Enter</kbd> 보내기 · <kbd>Ctrl</kbd><kbd>Shift</kbd><kbd>Enter</kbd> 보내는 때 · "
                "<kbd>Ctrl</kbd><kbd>S</kbd> 임시저장 · <kbd>Esc</kbd> 칸에서 나가기") in hint["talkview"]
        # 판단 25 — 작업 흐름 칸 설명 줄에는 Ctrl+Enter 가 없다(안내 줄에 있다)
        assert "<kbd>Ctrl</kbd>+<kbd>Enter</kbd>" not in hint["flow_view"]
        assert "다음에 뜨는 세션이 읽는다</span>" in hint["flow_view"]
        ui.set_hotkeys(hotkeys.factory(), False)
        for mode, html in _compose_renders():
            assert "ch-out" not in html and 'class="ch-in"' in html, mode     # 끔 — 「r 로 여기 쓰기」 없음(판단 28)
        # 끔 — Ctrl Enter 는 키 자산 몫이라 작업 흐름·이슈 상세는 Esc 만 적는다. 대화 면은 sessionchat.js 가 받아 그대로(#2345 리뷰)
        hint = dict(_compose_renders())
        assert '<span class="ch-in"><kbd>Esc</kbd> 칸에서 나가기</span>' in hint["flow_view"]
        assert '<span class="ch-in"><kbd>Esc</kbd> 접기</span>' in hint["issues"]
        # 대화 면은 보내는 때·임시저장 키가 그 사이에 선다(이슈 #20289 판단 18)
        assert ("<kbd>Ctrl</kbd><kbd>Enter</kbd> 보내기 · <kbd>Ctrl</kbd><kbd>Shift</kbd><kbd>Enter</kbd> 보내는 때 · "
                "<kbd>Ctrl</kbd><kbd>S</kbd> 임시저장 · <kbd>Esc</kbd> 칸에서 나가기") in hint["talkview"]
    finally:
        ui.set_hotkeys(hotkeys.factory(), True)


def test_compose_hint_css_shows_in_or_out_and_hides_on_touch():
    """판단 25·29 — 칸 밖이면 「r 로 여기 쓰기」, 쓰는 중이면 보내는 키와 Esc. 폰(pointer:coarse)에는 안내 줄이 없다."""
    flat = re.sub(r"\s+", "", ui.CSS)
    assert ".cmphint.ch-in{display:none}" in flat
    assert "form:focus-within.cmphint.ch-in{display:inline-flex}" in flat
    assert "form:focus-within.cmphint.ch-out{display:none}" in flat
    assert "@media(pointer:coarse){.cmphint{display:none}}" in flat


def _fn_body(js, name):
    i = js.index("function " + name + "(")
    depth, j = 0, js.index("{", i)
    for k in range(j, len(js)):
        depth += {"{": 1, "}": -1}.get(js[k], 0)
        if depth == 0:
            return js[j:k + 1]
    raise AssertionError(name)


def test_keys_js_new_keys_contract():
    """판단 4·9·22·24·34·38 — 실제로 먹는지는 tests/live/keys.mjs 가 잰다. 여기는 차례·조건 글자."""
    js = ui.KEYS_JS
    ff = _fn_body(js, "focusFind")
    assert ff.index("[data-wd-filter]") < ff.index("'codef'") < ff.index("[data-wd-find]")   # 판단 22 찾는 차례
    hm = js[js.index("e.key==='Home'"):]
    hm = hm[:hm.index("return;}")]
    assert "cur(" in hm and "e.key==='End'" in hm and "paneOf(" in hm                       # 판단 9 행 안에서만
    cr = js[js.index("case 'r':"):]
    cr = cr[:cr.index("break;")]
    assert ".code > .l" in cr                                                                  # 판단 34 코드 화면 r 은 흘린다
    arm = _fn_body(js, "arm")
    assert "400" in arm and "1500" in arm                                                      # 손맛 값 — 표 지연·g 대기
    assert "toCompose" in _fn_body(js, "compose") and "[data-wd-compose]" in _fn_body(js, "toCompose")
    # 판단 38 — g 다음 글자에 갈 화면이 없으면 상태 줄
    assert "status(missText(" in _fn_body(js, "chord")
    assert "'hkline'" in js and "'role','status'" in js
    # 판단 5·48 — 글자 표는 드로어 DOM 을 읽고 글자 없는 칸도 「글자 없음」으로 싣는다
    wt = _fn_body(js, "whichHtml")
    for needle in ("aside.drawer", "dsect", "data-edit", "/search", "_blank", "바로가기 — 새 탭", "글자 없음",
                   "다음 글자 — 화면 이동", "닫기", "내 메뉴"):
        assert needle in wt, needle


# ---- #2345 Task 7 · 툴팁 끝 키와 익히기 알림(hk.promo) ----------------------------------------------------

def test_promo_pref_roundtrip():
    """판단 16·49 — 익히기 알림은 켬이 기본이고, 끔은 단축키와 같은 길(`people.pref_*` 의 `hk.promo`, 개인 모드는 setting 한 행)."""
    conn = tracker.connect()
    assert tracker.setting_get(conn, hotkeys.KEY_PROMO, "") == ""
    assert hotkeys.load_promo(conn) is True
    hotkeys.save(conn, hotkeys.factory(), True, promo=False)
    assert tracker.setting_get(conn, hotkeys.KEY_PROMO, "") == "0"
    assert hotkeys.load_promo(conn) is False
    assert ui.hotkeys_promo() is False                      # 개인 모드 저장은 캐시를 갈아 끼운다(warm)
    hotkeys.save(conn, hotkeys.factory(), True)             # promo=None — 그 행을 건드리지 않는다
    assert hotkeys.load_promo(conn) is False
    hotkeys.save(conn, hotkeys.factory(), True, promo=True)
    assert hotkeys.load_promo(conn) is True and ui.hotkeys_promo() is True
    conn.close()


def test_partial_post_hk_promo_only():
    """판단 49 — 알림 줄의 「그만 보기」는 `hk_promo=0` 하나만 보내는 부분 POST 다. 글자·켬은 그대로."""
    keys_page.handle_save(_f(token="T", hk_issues="7"))
    code, _b, loc = keys_page.handle_save(_f(token="T", hk_promo="0"))
    assert code == 200 and loc.startswith("/keys?saved=")               # 판단 42
    conn = tracker.connect()
    m, on = hotkeys.load(conn)
    assert m["/issues"] == "7" and on is True
    assert hotkeys.load_promo(conn) is False
    keys_page.handle_save(_f(token="T", hk_promo="maybe"))
    assert hotkeys.load_promo(conn) is False                # 명시값 아니면 무시
    keys_page.handle_save(_f(token="T", hk_issues="8"))
    assert hotkeys.load_promo(conn) is False                # promo 를 안 실은 부분 POST 는 끔을 지킨다
    conn.close()


def test_full_form_without_promo_means_off():
    """전체 폼은 스위치 규칙 — 안 실린 `hk_promo` 는 끔, "1" 은 켬(settings_page 와 같다)."""
    conn = tracker.connect()
    assert keys_page.handle_save(_full())[2].startswith("/keys?saved=")    # 판단 42
    assert hotkeys.load_promo(conn) is False
    assert keys_page.handle_save(_full(hk_promo="1"))[2].startswith("/keys?saved=")
    assert hotkeys.load_promo(conn) is True
    conn.close()


def test_page_marks_promo_off_only_when_off():
    """켬이 기본이라 키 스크립트에는 끔일 때만 `data-promo="0"` 이 붙는다(골든 글자는 그대로)."""
    html = ui.page("t", "<p>b</p>")
    assert "data-promo" not in html
    ui.set_hotkeys(hotkeys.factory(), True, promo=False)
    html = ui.page("t", "<p>b</p>")
    assert re.search(r'<script src="[^"]+" data-promo="0"[^>]*></script>', html)
    ui.set_hotkeys(hotkeys.factory(), False, promo=False)
    assert "data-promo" not in ui.page("t", "<p>b</p>")     # 끔이면 키 스크립트째 없다


def test_promo_survives_plugin_register_and_request_binding():
    """화면·바로가기 등록(`register_*`)이 캐시를 다시 지을 때 promo 를 켬으로 되돌리지 않는다. 팀 모드 요청 덮기도 promo 를 싣는다."""
    ui.set_hotkeys(hotkeys.factory(), True, promo=False)
    ui.set_hotkeys({**ui.hotkeys()}, ui.hotkeys_on(), ui.hotkeys_promo())
    assert ui.hotkeys_promo() is False
    ui.bind_request_hotkeys(hotkeys.factory(), True, promo=True)
    try:
        assert ui.hotkeys_promo() is True
    finally:
        ui.clear_request_hotkeys()
    assert ui.hotkeys_promo() is False
    src = open(ui.__file__, encoding="utf-8").read()
    assert len(re.findall(r"set_hotkeys\(\{\*\*cur,[^\n]*\n\s*hotkeys_on\(\), hotkeys_promo\(\)\)", src)) == 2


def test_keys_js_promo_and_key_for_contract():
    """판단 14·16·45 — 툴팁 끝 키와 익히기 알림이 같은 대응표(`keyFor`)를 읽는다. 마우스로 누를 때만·하루 한 번·4초·그만 보기."""
    js = ui.KEYS_JS
    kf = _fn_body(js, "keyFor")
    assert "data-kbd" in kf and "acts" in kf and "{hk}" in kf and "{value}" in kf
    pr = js[js.index("wd.hkpromo"):]
    for needle in ("'mouse'", "e.detail>0", "localStorage", "4000", "data-promo", "'/keys/save'", "hk_promo=0",
                   ".topmark[data-token]", "redirect:'manual'", "그만 보기", "다음엔 키로 ", "keyboard"):
        assert needle in js, needle
    assert "try{" in pr
    tip = ui.TIP_JS
    for needle in ("(pointer:coarse)", "keyFor", "tipbox", "'role','tooltip'", "tipk", "aria-keyshortcuts"):
        assert needle in tip, needle


# ---- #2345 Task 8 · /keys 본문(판단 19·41·42·48·49, 합격선 (5)) -------------------------------------------

def _form_part(html):
    return html[html.index('<form method="post"'):html.index("</form>")]


def test_keys_page_has_filter_and_two_switches():
    """판단 19 — 맨 위 거르기 칸(f) 하나 · 켜고 끄기 둘 · 채운 단추는 「저장」 하나."""
    html = keys_page.render_page("T")
    body = _form_part(html)
    assert body.count("data-wd-filter") == 1
    # 공용 거르기 칸(이슈 #20007 판 3) — 안내 글 = 읽는 이름 「키·하는 일 거르기」, 센 것 「키」, 주소 q 를 채운다
    assert 'aria-keyshortcuts="f"' in body and 'aria-label="키·하는 일 필터"' in body
    assert 'placeholder="키·하는 일 필터"' in body and 'data-unit="키"' in body
    assert 'value="답"' in _form_part(keys_page.render_page("T", query={"q": ["답"]}))
    # 거르는 동안 접히는 카드 둘(켜고 끄기·고칠 수 있는 키)과 고정 키 카드 안 0건 줄
    assert body.count('<div class="card" data-wd-fhide>') == 2 and 'data-wd-fzero data-subj="키가"' in body
    assert 'name="hk_enabled" value="1" checked' in body
    assert 'name="hk_promo" value="1" checked' in body
    assert "같은 키는 하루 한 번" in body
    assert len(re.findall(r'class="btn pri"', body)) == 1
    # 저장(pri) + 공장값으로(ghost, 테두리) — 0건 줄의 검색 창 링크(a.btn.ghost, 숨은 채)는 폼 단추가 아니다
    assert len(re.findall(r'<button[^>]*class="btn[ "]', body)) == 2
    assert 'class="btn ghost" name="reset"' in body
    assert ui.KEYS_PAGE_JS in html                                            # 거르기 스크립트는 키 자산 밖(끔에서도 돈다)
    assert html.index(ui.FILTERBOX_JS) < html.index(ui.KEYS_PAGE_JS)          # 공용 모듈이 앞


def test_keys_page_filter_kbd_only_when_on():
    """칸 안 <kbd>f</kbd> 는 단축키 켬일 때만(판단 28 — 끄면 칸 안 f 도 꺼진다)."""
    on = _form_part(keys_page.render_page("T"))
    assert re.search(r'data-wd-filter[^>]*>.*?<kbd aria-hidden="true"[^>]*>f</kbd></div>', on)   # 칸 상자 끝(지우기 단추 뒤)
    ui.set_hotkeys(hotkeys.factory(), False)
    try:
        off = _form_part(keys_page.render_page("T"))
    finally:
        ui.set_hotkeys(hotkeys.factory(), True)
    assert ">f</kbd>" not in off.split("data-wd-filter")[1].split("</div>")[0]
    # 읽는 이의 키 알림도 같은 조건이다 — 끄면 f 가 먹지 않는다(#2345 리뷰)
    assert 'aria-keyshortcuts="f"' in on and 'aria-keyshortcuts="f"' not in off


def test_full_form_keeps_promo_switch():
    """Task 7 몫 닫기 — 폼에 「익히기 알림」 스위치가 있어 전체 폼 저장이 알림을 지킨다(안 실리면 끔, 실리면 켬)."""
    html = keys_page.render_page("T")
    assert 'name="hk_promo" value="1" checked' in html
    conn = tracker.connect()
    try:
        hotkeys.save(conn, hotkeys.factory(), True, promo=False)
        assert 'name="hk_promo" value="1">' in keys_page.render_page("T")     # 끔이면 체크 없음
    finally:
        conn.close()


def test_keys_page_my_menu_first():
    """판단 19 — 내 메뉴(첫 단계) 칸이 다른 칸보다 앞."""
    ui.set_mine(("/issues", "/decisions"))
    try:
        html = keys_page.render_page("T", errors=(), values=hotkeys.factory(), enabled=True)
    finally:
        ui.set_mine(())
    others = [html.index(f'name="{hotkeys.form_name(p)}"') for p, _l, _g in hotkeys.slots()
              if p not in ("/issues", "/decisions")]
    assert html.index('name="hk_issues"') < min(others) and html.index('name="hk_decisions"') < min(others)


def test_why_empty_names_the_holder():
    """판단 48 — 글자 없는 칸의 까닭은 공장값과 그 글자를 쓰는 칸. 날짜는 없다. 받침에 따라 이/가."""
    fac = hotkeys.factory()
    m = dict(fac)
    m["/plan"], m["/sessions"] = "", fac["/plan"]
    assert keys_page.why_empty("/plan", m) == f"글자 없음 — 공장값 「{fac['/plan']}」 를 세션이 쓴다"
    m["/sessions"], m["/issues"] = fac["/sessions"], fac["/plan"]
    assert keys_page.why_empty("/plan", m) == f"글자 없음 — 공장값 「{fac['/plan']}」 를 이슈가 쓴다"
    m["/issues"] = fac["/issues"]
    assert keys_page.why_empty("/plan", m) == "글자 없음"                    # 아무도 안 쓰면 까닭 없이
    assert keys_page.why_empty("/nope", m) == "글자 없음"                    # 공장값이 없으면 「글자 없음」만


def test_keys_page_draws_why_empty_beside_the_row():
    fac = hotkeys.factory()
    vals = dict(fac)
    vals["/plan"], vals["/sessions"] = "", fac["/plan"]
    html = keys_page.render_page("T", errors=(), values=vals, enabled=True)
    row = html[html.index('name="hk_plan"'):]
    row = row[:row.index('name="hk', 10)]
    assert "warning_amber" in row and f"글자 없음 — 공장값 「{fac['/plan']}」 를 세션이 쓴다" in row
    assert "2026-" not in row


def test_reject_text_for_duplicate():
    """판단 41 — 겹침 거절: 제목은 저장값이 그대로라고, 본문은 두 칸 이름과 글자, 겹친 칸으로 뛰는 링크."""
    m = hotkeys.factory()
    m["/issues"] = m["/plan"]
    errors = hotkeys.validate(m)
    label = {p: l for p, l, _g in hotkeys.slots()}
    title, body = keys_page.reject_text(errors, label, changed=("/issues",))
    c = m["/plan"]
    assert title == "저장 안 됨 — 저장된 글자는 그대로다"
    assert body.startswith(f"고친 칸 하나가 다른 칸과 겹친다: 이슈 「{c}」 와 일정 「{c}」. 표에 친 글자는 남겨 두었다.")
    assert '<a class="kjump" href="#hk_issues">겹친 칸으로</a>' in body
    # 고친 칸을 모르면 오류 차례의 첫 칸으로
    _t, body2 = keys_page.reject_text(errors, label)
    assert 'class="kjump" href="#' in body2
    # 겹침이 아닌 오류는 지금처럼 「이름: 까닭」
    _t, body3 = keys_page.reject_text([("/plan", "미배정")], label)
    assert body3 == "일정: 미배정"


def test_reject_page_marks_the_pair():
    dup = hotkeys.factory()["/decisions"]
    code, body, loc = keys_page.handle_save(_full(hk_issues=dup))
    assert (code, loc) == (400, "")
    assert "저장 안 됨 — 저장된 글자는 그대로다" in body
    assert '<a class="kjump" href="#hk_issues">겹친 칸으로</a>' in body       # 사람이 고친 칸이 이슈다
    assert 'id="hk_issues"' in body
    assert f"「{dup}」 가 결정과 겹친다" in body and f"「{dup}」 가 이슈와 겹친다" in body
    assert "report_problem" in body


def test_save_redirect_carries_saved_line():
    """판단 42 — 저장한 뒤 맨 위 한 줄. 302 쿼리가 시각·바뀐 칸 수·첫 바뀐 칸을 싣는다."""
    code, _b, loc = keys_page.handle_save(_full(hk_sessions="7"))
    assert code == 200 and loc.startswith("/keys?saved=")
    q = {k: [v] for k, v in (kv.split("=", 1) for kv in loc.split("?", 1)[1].split("&"))}
    assert q["n"] == ["1"] and q["chg"] == [f"hk_sessions:{hotkeys.factory()['/sessions']}:7"]
    assert re.fullmatch(r"\d\d:\d\d", q["saved"][0])
    assert keys_page.saved_line({"saved": ["11:02"], "n": ["1"], "chg": ["hk_sessions:x:."]}) == \
        "저장했다 — 11:02. 바뀐 칸 1 — 세션을 「x」 에서 「.」 로"
    assert keys_page.saved_line({"saved": ["11:02"], "n": ["0"]}) == "저장했다 — 11:02. 바뀐 칸 없음"
    assert keys_page.saved_line({}) == ""
    assert keys_page.saved_line({"saved": ["<b>"], "n": ["1"]}) == ""        # 꼴이 아니면 그리지 않는다
    _c, _b, loc2 = keys_page.handle_save(_f(token="T", hk_promo="0"))
    assert loc2.startswith("/keys?saved=") and "n=0" in loc2 and "chg=" not in loc2
    html = keys_page.render_page("T", query={"saved": ["11:02"], "n": ["1"], "chg": ["hk_sessions:x:."]})
    assert "check_circle" in html and "저장했다 — 11:02. 바뀐 칸 1 — 세션을 「x」 에서 「.」 로" in html
    assert "저장했다" not in keys_page.render_page("T")


def test_toast_url_clears_saved_query_on_keys():
    js = ui.TOAST_URL_JS
    assert "keys" in js and "'saved'" in js and "'chg'" in js and "'n'" in js


def test_keys_page_save_busy_label():
    """저장 중 — 제출 가드가 잠글 때 「저장하는 중」(progress_activity)·aria-busy."""
    js = ui.KEYS_PAGE_JS
    for needle in ("저장하는 중", "progress_activity", "aria-busy", "wasHtml", "defaultPrevented", "pageshow"):
        assert needle in js, needle


def test_keys_page_filter_script_contract():
    """거르기 — 고정 키 줄만 숨기고(접이는 치면 열린다) g 글자 칸은 그대로. 이슈 #20007 판 3 부터 칸 일은 공용 모듈
    (web/filterbox.js): 0건 줄은 `filter_zero("키가")`, Enter 는 `top` → false 라 폼을 보내지도 검색 창을 열지도 않는다
    (모듈이 Enter 의 기본 동작을 늘 막는다). **맞춤 규칙 바뀜** — 통째 글 하나 → 띄어 쓴 낱말 모두(`wdFilter.match`)."""
    js = ui.KEYS_PAGE_JS
    for needle in ("[data-wd-filter]", "W.mount(q,{apply:apply,top:function(){return false;}", "W.match(t,[],hay(p,head))",
                   "details", ".open=", "[data-wd-fzero]"):
        assert needle in js, needle
    assert "에 맞는 키가 없다" not in js and "createElement('p')" not in js   # 옛 0건 줄은 걷었다
    # 저장 오류 화면(POST /keys/save 응답)에선 주소에 q 를 안 싣는다 — 실으면 GET /keys/save?q=… 기록이 새로고침에 404
    assert "url:function(){return !/\\/keys\\/save$/.test(location.pathname);}" in js
    if shutil.which("node"):                                                    # 두 상태 — 저장 오류 화면만 막고 /keys 는 싣는다
        f = "function(){return !/\\/keys\\/save$/.test(location.pathname);}"
        out = subprocess.run(["node", "-e", "var u=" + f + ";var r=[];['/keys','/watchdog/keys/save','/keys/save']"
                              ".forEach(function(p){global.location={pathname:p};r.push(u());});console.log(JSON.stringify(r))"],
                             capture_output=True, text=True, check=True).stdout
        assert json.loads(out) == [True, False, False]
    fb = ui.FILTERBOX_JS
    i = fb.index("} else if (e.key === 'Enter') {")
    assert "e.preventDefault();" in fb[i:i + 80] and "if (h === false) return;" in fb
    assert "hkin" not in js and "hk_" not in js                              # g 글자 칸은 건드리지 않는다


def test_fixed_card_marks_new_for_30_days():
    """판단 44 — 「새」·「바뀜 — {chg}」 는 줄마다 시작 날(`since`)부터 30일만."""
    import datetime as dt
    since = dt.date.fromisoformat(keytable.SINCE)
    html = keys_page.render_page("T", today=since)
    assert "<em>새</em>" in html and "<em>바뀜 — 지금은 바로 보낸다</em>" in html
    last = dt.date.fromisoformat(max(r.since for r in keytable.all_rows()))
    html = keys_page.render_page("T", today=last + dt.timedelta(days=30))
    assert "<em>새</em>" not in html and "<em>바뀜" not in html


def test_fixed_card_groups_and_folds():
    """판단 19 — 고정 키는 묶음별, 접이 둘 「코드 화면에서만 — N개」·「검색 창 안에서만 — N개」. 줄은 글쇠 · d · 흐린 more."""
    html = keys_page.render_page("T")
    for g in keytable.GROUPS:
        assert f"<h3>{g}</h3>" in html, g
    for t, rows in keytable.FOLDS:
        assert f"<span>{t}</span> — {len(rows)}개" in html, t
    j = next(r for r in keytable.ROWS if r.keys == ("j", "k"))
    assert f"{ui.esc(j.d)}<small>{ui.esc(j.more)}</small>" in html
    # 「코드 화면에서만」 접이 안 줄은 머리의 「코드 화면에서」 를 되풀이하지 않는다
    fold = html[html.index("코드 화면에서만</span> — "):]
    fold = fold[:fold.index("</details>")]
    assert "<small>코드 화면에서 " not in fold and "<small>코드 화면의 " not in fold


def test_keys_page_kbd_spacing_rule():
    """키 칸의 글쇠는 잇댄 <kbd> 라 사이 간격 규칙이 있어야 붙지 않는다(Task 1 몫)."""
    assert 'form[action$="/keys/save"] kbd+kbd' in ui.CSS


# 합격선 (5) 일곱 물음 — (답의 출처, 그 줄에 있어야 할 글). 답은 판단 표와 지금 코드에서 옮겼다.
KEYS_NOTES = (
    ("숫자 키 대상 — 판단 32 · keys.js answerRow → rowOf(포커스를 품은 행)", "포커스가 있는 행"),
    ("r 뒤 보내기·Esc — 판단 24~26 · kbdbase.js back(포커스만 옮긴다)", "쓰던 글은 칸에 그대로 남는다"),
    ("글자 바꾸기 자리 — 판단 19", "「화면 이동 — g 다음 글자」"),
    ("저장 자리 — 판단 49 · hotkeys.save → people.pref_set", "사람 설정"),
    ("; 표지 글자 — 판단 11~13·33 · keys.js labels(HINT_SLOTS 40)", "두 글자"),
    ("f 표식 없음 — 판단 51 · keys.js focusFind", "아무 일도 하지 않는다"),
    ("칸 안 — keys.js keydown 의 editing(K0.isEdit)", "칸 안에서는"),
)


def test_keys_page_answers_the_recipient_questions():
    """합격선 (5) — 받는 사람 점검 물음 일곱을 /keys 안내 줄로 답한다. 줄마다 한 물음, 일곱 줄이 그려진다."""
    html = keys_page.render_page("T")
    assert len(keys_page.NOTES) == 7
    for line in keys_page.NOTES:
        assert line in html, line
    for _src, needle in KEYS_NOTES:
        assert sum(needle in ln for ln in keys_page.NOTES) == 1, needle
    joined = " ".join(keys_page.NOTES)
    assert "Ctrl Enter" in joined and "s a d f j k l e w c m p g h" in joined


def test_freed_calendar_letter_is_not_reassigned():
    """달력 칸을 걷으며 놓은 글자 `c`(#2348 판 3)는 다른 칸에 다시 주지 않는다."""
    assert "c" not in hotkeys.factory().values()


def test_batch_place_tab_strip_row():
    """배치 자리 탭 줄 키(이슈 #20223 판 1, r3 판단 48·몫 5) — ← → 는 옮기며 고르고 Home·End 는 끝. 탭 줄은 데스크톱에서만 서므로
    `?` 에도 데스크톱(`html.bt-js:not(.bt-phone)`)에서만 선다. 폰은 절 머리 줄(r2 몫 8)이 `html.bt-phone` 에서만 선다 — 기기 표지는
    web/batch.js 가 단다(키 표 `when` 은 선택자만 본다)."""
    tab = [r for r in keytable.ROWS if r.when == "html.bt-js:not(.bt-phone) [data-bt-tabs]"]
    assert len(tab) == 1
    r = tab[0]
    assert r.keys == ("←", "→", "Home", "End") and r.grp == "목록과 상세 칸"
    assert r.d == "(자리 탭 줄) 자리 바꾸기" and r.where == "배치"
    assert r.since == "2026-12-11" and not r.chg
    sec = [r for r in keytable.ROWS if r.when == "html.bt-phone [data-bt-sec]"]
    assert len(sec) == 1
    s = sec[0]
    assert s.keys == ("Tab", "Enter") and s.grp == "목록과 상세 칸" and s.where == "배치"
    assert s.d == "(자리 절 머리) 절 머리로 · 절 펴기·접기" and s.since == "2026-12-11" and not s.chg
    assert not [x for x in keytable.ROWS if x.when == "[data-bt-tabs]"]
    j = keytable.as_json()
    assert "html.bt-js:not(.bt-phone) [data-bt-tabs]" in j and "html.bt-phone [data-bt-sec]" in j
    assert "bt-phone" in ui.BATCH_JS


def test_fixed_rows_carry_row_key_and_root_at():
    """검색 창이 가리키는 키 줄(`keytable.row_keys`)이 줄마다 `data-kr` 로 서고, 주소 `at` 이 고정 키 카드 뿌리에 `data-kr-at` 로 선다
    (이슈 #20485 6-1 판단 31·58 — 화면 스크립트가 바로 그 줄에 착지한다)."""
    keys = keytable.row_keys()
    html = keys_page.render_page("t")
    assert html.count("<p data-kr=") == len(keys)
    for k, _r, _fold in keys:
        assert f'data-kr="{ui.esc(k)}"' in html, k
    assert 'data-kr-at=""' in html
    small = next(k for k, r, _f in keys if r.keys == ("-",) and r.d.startswith("글자 작게"))   # 「글자 작게」 줄의 열쇠
    got = keys_page.render_page("t", query={"q": ["글자"], "at": [small]})
    assert f'data-kr-at="{ui.esc(small)}"' in got
    long = keys_page.render_page("t", query={"at": ["가" * 500]})
    assert 'data-kr-at="' + "가" * 200 + '"' in long and "가" * 201 not in long
