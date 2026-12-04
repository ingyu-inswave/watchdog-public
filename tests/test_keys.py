"""이슈 #349 — 단축키 층(g 코드·목록 커서·폼 키·/keys). 스펙
specs/2026-09-05-console-keys-design.md 4절이 계약이다. 키가 실제로 먹는지는
tests/live/keys.mjs 가 잰다 — 여기는 문자열·렌더·저장 계약만."""
import json
import os
import re
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import hotkeys   # noqa: E402
import tracker   # noqa: E402
import ui        # noqa: E402
from helpers import (inline_assets, js_function_decls, module_sources,  # noqa: E402
                     web_js_files)


# ---- T1 · 표·검증 ------------------------------------------------------------

def test_screens_follow_drawer_order_and_skip_search():
    paths = [p for p, _l, _g in hotkeys.screens()]
    assert paths[0] == "/"
    head = len(ui.SUBNAV.get("/", ("/",)))     # google 이 「지금」 그룹에 오늘을 더하면 둘(이슈 #1214)
    assert paths[head:head + len(ui.SUBNAV["/issues"])] == [
        p for p, _l, _ic in ui.SUBNAV["/issues"]]
    assert "/search" not in paths
    assert paths[-1] == "/keys"
    assert len(paths) == len(set(paths))


def test_factory_covers_every_screen_with_a_unique_allowed_char():
    fac = hotkeys.factory()
    for p, label, _g in hotkeys.screens():
        assert fac[p], f"글자 없는 화면: {p} {label}"
        assert hotkeys.HK_RE.match(fac[p]), (p, fac[p])
    assert len(set(fac.values())) == len(fac)
    assert "g" not in fac.values()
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
    m["/issues"] = m["/calendar"]
    errs = dict(hotkeys.validate(m))
    assert set(errs) == {"/issues", "/calendar"}
    assert "달력" in errs["/issues"] and "이슈" in errs["/calendar"]


def test_validate_flags_missing_screen_and_ignores_unknown_paths():
    m = hotkeys.factory()
    del m["/plan"]
    m["/nowhere"] = "z"
    errs = dict(hotkeys.validate(m))
    assert errs == {"/plan": "미배정"}


def test_form_name_maps_slashes():
    assert hotkeys.form_name("/") == "hk_"
    assert hotkeys.form_name("/issues") == "hk_issues"
    assert hotkeys.form_name("/infra/claude") == "hk_infra_claude"


# ---- T2 · 적재·저장·캐시 -----------------------------------------------------

@pytest.fixture(autouse=True)
def _reset_hotkey_cache():
    """ui 의 프로세스 캐시는 전역이다 — 테스트가 바꾼 값을 되돌린다."""
    yield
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
    assert m["/calendar"] == hotkeys.factory()["/calendar"]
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
    m["/issues"] = m["/calendar"]
    with pytest.raises(ValueError) as ei:
        hotkeys.save(conn, m, True)
    assert set(dict(ei.value.args[0])) == {"/issues", "/calendar"}
    assert tracker.setting_get(conn, hotkeys.KEY_MAP, "") == ""
    assert tracker.setting_get(conn, hotkeys.KEY_ON, "") == ""
    assert ui.hotkeys() == hotkeys.factory()
    conn.close()


def test_save_writes_two_rows_in_screen_order_and_warms_cache():
    conn = tracker.connect()
    m = hotkeys.factory()
    # "z" 는 이슈 #596 부터 /chat 의 공장값이라 겹친다 — 아직 아무 화면도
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


def _plugin_off(monkeypatch, path="/chat"):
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
    m["/chat"] = "8"
    hotkeys.save(conn, m, on)
    full = _plugin_off(monkeypatch)
    off, on = hotkeys.load(conn)
    assert "/chat" not in off
    hotkeys.save(conn, off, False)                 # 켬·끔만 바꾸려는 저장도 같다
    assert json.loads(tracker.setting_get(conn, hotkeys.KEY_MAP, ""))["/chat"] == "8"
    monkeypatch.setattr(hotkeys, "slots", full)
    back, on = hotkeys.load(conn)
    assert back["/chat"] == "8" and on is False
    assert list(back) == [p for p, _l, _g in hotkeys.slots()]
    conn.close()


def test_reenabled_screen_whose_letter_was_taken_meanwhile_is_unassigned(monkeypatch):
    """#2171 — 꺼진 동안 다른 칸이 그 글자를 가져갔으면 다시 켜진 화면이 미배정이다(새 칸의 「선점됐으면 미배정」).
    같은 글자가 두 칸에 서지 않고, 그 칸은 빈 채로 다시 저장된다(#1434)."""
    conn = tracker.connect()
    m, on = hotkeys.load(conn)
    m["/chat"] = "8"
    hotkeys.save(conn, m, on)
    full = _plugin_off(monkeypatch)
    off, on = hotkeys.load(conn)
    off["/issues"] = "8"
    hotkeys.save(conn, off, on)
    monkeypatch.setattr(hotkeys, "slots", full)
    back, on = hotkeys.load(conn)
    assert back["/issues"] == "8" and back["/chat"] == ""
    assert _no_duplicate_letters(back)
    keep = frozenset(p for p, ch in back.items() if ch == "")
    hotkeys.save(conn, back, on, keep_empty=keep)
    assert hotkeys.load(conn)[0]["/chat"] == ""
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
        assert f'href="{p}" data-hk="{ui.HOTKEY_DEFAULTS[p]}"' in html, p
    ui.set_hotkeys({"/issues": "z"}, True)
    html = ui.drawer("/")
    assert 'href="/issues" data-hk="z"' in html
    assert 'href="/calendar" data-hk' not in html       # 캐시에 없는 경로는 배지 없음


def test_page_loads_keys_js_last_only_when_on():
    html = inline_assets(ui.page("t", "<p>b</p>"))
    assert "window._hk" in html
    assert html.rindex("<script>") == html.rindex("<script>" + ui.KEYS_JS)
    ui.set_hotkeys(hotkeys.factory(), False)
    # 끔 갈래도 자산을 펼쳐서 본다 — 안 펼치면 keys.js 가 **무조건** 실리는
    # 변이도 초록이다(참조만 늘고 본문 글자는 어차피 페이지에 없으니).
    html = inline_assets(ui.page("t", "<p>b</p>"))
    assert "window._hk" not in html
    # data-hk **속성값**(a.ditem 이 실제로 다는 것)만 검사한다 — 정적 CSS
    # 선택자 `a.ditem[data-hk]::after`(T4, 이슈 #349)는 hotkeys 켬/끔과
    # 무관하게 항상 실려 있고, 속성이 없으면 아무 것도 안 그린다.
    assert 'data-hk="' not in html


def test_keys_js_contract_strings():
    js = ui.KEYS_JS
    for needle in ("isComposing", "e.code", "[contenteditable]", "requestSubmit",
                   "form.quickdone", "details.rowmenu", "#new", "'/search'",
                   # ? 는 /keys 로 바로 가지 않고 이 화면의 키 겹침을 띄운다(#1077) —
                   # 전체 목록으로 가는 길은 그 겹침 안 링크다.
                   'href="\'+WDB+\'/keys"', "showHelp", "hk-g", "preventScroll", "input.edittog",
                   "input[name=q]", "input[name=title]", "a.ditem[data-hk=",
                   "e.repeat", "defaultPrevented", "offsetParent",
                   # 결정 행 단축키(이슈 #404 R14) — j/k 가 링크 없는 .drow
                   # 를 잡고, d/u/1~9 가 그 행 안의 폼을 이 선택자들로 찾는다.
                   ".row.drow", "form.def", "form.rev", "button[name=opt]"):
        assert needle in js, needle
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
            "('button[name=opt][value=\"'+c+'\"]:not(.sq)'))used('num');break;") in js   # 답이 나갔을 때만 센다(#2346)


def test_keys_js_two_pane_rules():
    """2단 화면(작업 흐름, 이슈 #1082 — 계획서 #1055 §3.4·§5.4 태스크 7). 실제로 먹는지는 tests/live 하네스가 잰다."""
    js = ui.KEYS_JS
    # ← → : 목록 항목의 → 는 패널(첫 결정 행 먼저), 패널 안 ← 는 고른 행. 숨은 패널이면 손대지 않는다.
    assert "if(paneOf(it))return across(rs,i,k);" in js
    assert "side==='list'?other.querySelector('.drow'):other.querySelector('.sel')" in js
    assert "if(!other||!shown(other))return false;" in js
    # j/k ↑↓ 는 제 자리 안에서만
    # (#1179 — 고른 행에서 출발한 ↓ 가 더 갈 데 없으면 그 행에 포커스만 준다)
    assert "if(j<0||j>=rs.length||(pn&&paneOf(rs[j].row)!==pn)){if(!held)focusRow(rs,i);return;}" in js
    # 겹침 도움말과 Esc
    assert "out.push(['← →','목록과 상세'])" in js
    assert "var back=document.querySelector('[data-pane=list] .sel');" in js


def test_flow_js_contract_strings():
    """작업 흐름 화면 스크립트(이슈 #1082 태스크 7·8) — 1180px 경계, 조각 주소, 갱신 가드, 포커스 복원, 답하기 가로채기."""
    js = ui.FLOW_JS.based("/watchdog")                # 접두를 품은 판(개인 모드 글자는 `WDB +` 가 없다 — R28)
    for needle in ("matchMedia('(min-width:1180px)')", "WDB + '/issues/' + encodeURIComponent(id) + '/panel'",
                   "frag(WDB + '/issues/flow')", "frag(WDB + '/merge/strip')", "document.visibilityState !== 'visible'",
                   "}, 30000);", "}, 150);", "window._focusKeep.key(old)", "window._focusKeep.restore(node, fk)",
                   "window._focusKeep.save(r)", "a[href$=\"#idec\"]", "details.rowmenu[open]",
                   "[data-pane=list] details[open]", "node.matches('[data-pane=list]')",
                   "node.matches('[data-slot=merge-strip]')", "setAttribute('data-two', '')",
                   "window.addEventListener('keydown'", "}, true);"):
        assert needle in js, needle
    assert "http-equiv" not in js and "location.reload" not in js
    assert "wf-" not in js                     # 자리는 data 속성으로만 찾는다(클래스 이름은 flow_view 몫)


def test_data_hk_is_unique_to_keys_js():
    # #780 부터 keys.js 는 남의 표식도 읽는다(data-reorder·data-rows) — 여기서 재는 것은
    # data-hk 가 keys.js 만의 것인가다.
    assert "data-hk" in set(re.findall(r"data-[a-z]+", ui.KEYS_JS))
    others = set()
    for name in GLOBAL_JS:
        others |= set(re.findall(r"data-[a-z]+", GLOBAL_JS_TEXT[name]))
    for f in module_sources():
        if os.path.basename(f) != "ui.py":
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
    assert "body.hk-g a.ditem[data-hk]::after{content:attr(data-hk)" in block
    # 이슈 #414 — 켜진 행은 바탕이 --accent 라 --muted 회색 글자가 1.04:1 로
    # 묻혔다. 여기서 지키는 것은 갈래의 **자리**뿐이고, 대비를 실제로 재는
    # 정본 그물은 `tests/live/layout.mjs` 의 [14] 다(문자열로는 못 잡는다).
    assert "body.hk-g a.ditem.on[data-hk]::after{color:var(--accent-ink)" in block
    assert css.count("body.hk-g") == block.count("body.hk-g")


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
              "<kbd>Ctrl</kbd>+<kbd>Enter</kbd>", "<kbd>n</kbd>", "<kbd>/</kbd>",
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
    rows = [(k, d) for k, d in keys_page.FIXED if d.startswith("코드 화면에서 커서 낱말의")]
    assert [k for k, _d in rows] == ["<kbd>d</kbd>", "<kbd>r</kbd>", "<kbd>i</kbd>", "<kbd>u</kbd>"]
    assert any(k.startswith("<kbd>Ctrl</kbd>+클릭") and "정의" in d for k, d in keys_page.FIXED)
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
    assert "미배정" in html


def test_save_full_form_semantics():
    # "z" 는 이슈 #596 부터 /chat, "j" 는 #1015 부터 바로가기의 공장값이라 겹친다 — "7".
    code, body, loc = keys_page.handle_save(_full(hk_issues="7", hk_enabled=""))
    assert (code, body, loc) == (200, "", "/keys")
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
    dup = hotkeys.factory()["/calendar"]
    code, body, loc = keys_page.handle_save(_full(hk_issues=dup))
    assert (code, loc) == (400, "")
    assert "겹친다" in body
    assert f'name="hk_issues" value="{dup}"' in body
    assert 'class="row bad"' in body
    assert ui.hotkeys() == hotkeys.factory()


def test_partial_post_changes_only_sent_fields():
    # "z" 는 이슈 #596 부터 /chat, "j" 는 #1015 부터 바로가기의 공장값이라 겹친다 — "7".
    code, _b, loc = keys_page.handle_save(_f(token="T", hk_issues="7"))
    assert (code, loc) == (200, "/keys")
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
    assert (code, loc) == (200, "/keys")
    m, on = hotkeys.load(conn)
    assert on is False and m["/plan"] == ""
    code, _b, loc = keys_page.handle_save(_full(hk_issues=m["/issues"], hk_plan=""))
    assert (code, loc) == (200, "/keys")
    assert hotkeys.load(conn) == (m, True)
    conn.close()


def test_save_still_rejects_a_slot_the_person_cleared():
    """사람이 지운 칸(저장 직전 표에 글자가 있던 칸)은 종전대로 미배정 거절이다(D6)."""
    conn = tracker.connect()
    m = _store_with_new_slot_unassigned(conn)
    code, body, loc = keys_page.handle_save(_full(hk_issues=m["/issues"], hk_plan="", hk_calendar=""))
    assert (code, loc) == (400, "")
    assert "달력: 미배정" in body and "일정: 미배정" not in body
    conn.close()


def test_reset_restores_factory_letters():
    keys_page.handle_save(_f(token="T", hk_issues="7"))
    form = _full(reset="1")
    for p, _l, _g in hotkeys.screens():
        form[hotkeys.form_name(p)] = [""]
    code, _b, loc = keys_page.handle_save(form)
    assert (code, loc) == (200, "/keys")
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
    # "z" 는 이슈 #596 부터 /chat, "j" 는 #1015 부터 바로가기의 공장값이라 겹친다 — "7".
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as live:
        code, html = live.get("/keys")
        assert code == 200 and 'name="hk_issues"' in html
        code, _loc, _b = live.post("/keys/save", {"hk_issues": "7"}, token="nope")
        assert code == 403
        code, loc, _b = live.post("/keys/save", {"hk_issues": "7"}, token="tok")
        assert (code, loc) == (302, "/keys")
        code, html = live.get("/")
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
    saved["ext:ledger"] = "8"            # x 는 #1015 부터 사이트 대장 바로가기의 공장값
    saved["/issues"] = "x"
    assert hotkeys.validate(saved) == []
    assert "/dev" not in ui.HOTKEY_DEFAULTS
