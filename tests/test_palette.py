"""Ctrl+K 팔레트(이슈 #780 spec 3b·3c) — 서버 계약(`/palette/items`)과 스크립트의 글자
계약(keys 에셋에 이어 붙는 순서, keys.js 가 내보내는 대응표, palette.js 의 계약 글자)을
잰다. 화면 동작은 tests/live/keyboard-only.mjs 흐름 11 이 잰다."""
import datetime
import json
import os
import re
import sqlite3
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import hotkeys  # noqa: E402
import jump  # noqa: E402
import palette  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole, inline_assets  # noqa: E402


def _seed():
    c = tracker.connect()
    ids = {s: tracker.create(c, f"{s} 일", size="S", state=s)
           for s in ("open", "doing", "hold", "done")}
    tracker.reorder(c, [ids["hold"], ids["open"], ids["doing"]])
    c.commit()
    c.close()
    return ids


def _force_archive(conn, iid, until):
    """검증을 건너뛰고 칸에 직접 박는다(tests/test_archive.py 의 `_force_archive`
    와 같은 관용구) — 경계(오늘·과거)는 `archive()` 가 정당하게 거절하므로
    '이미 보관 중인 행'을 만들 다른 길이 없다."""
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?", (until, iid))
    conn.commit()


def test_archived_issue_excluded_sibling_kept():
    """보관 중인 이슈는 뺀다 — 이슈 화면이 이미 가리는 것과 같은 절
    (`archive_visible`), 같은 모집단(spec D5, task-2-brief.md 문단 3)."""
    c = tracker.connect()
    kept = tracker.create(c, "안 보관 이슈", size="S", state="open")
    archived = tracker.create(c, "보관 이슈", size="S", state="open")
    tomorrow = (datetime.date.fromisoformat(tracker.today_str())
                + datetime.timedelta(days=1)).isoformat()
    _force_archive(c, archived, tomorrow)
    try:
        got = palette.items(c)
    finally:
        c.close()
    ids = [i["id"] for i in got["issues"]]
    assert kept in ids
    assert archived not in ids


def test_items_shape_order_and_states(monkeypatch):
    monkeypatch.setattr(ui, "_HK", {"map": dict(ui.HOTKEY_DEFAULTS), "on": True})
    ids = _seed()
    c = tracker.connect()
    try:
        got = palette.items(c)
    finally:
        c.close()
    assert [s["path"] for s in got["screens"]] == [p for p, _l, _g in hotkeys.screens()]
    first = got["screens"][0]
    assert set(first) == {"path", "name", "group", "key"}
    assert first["key"] == ui.HOTKEY_DEFAULTS.get(first["path"], "")
    assert [i["id"] for i in got["issues"]] == [ids["hold"], ids["open"], ids["doing"]]
    assert all(set(i) == {"id", "title", "state"} for i in got["issues"])
    assert ids["done"] not in [i["id"] for i in got["issues"]]


def test_unassigned_screen_key_is_empty(monkeypatch):
    m = dict(ui.HOTKEY_DEFAULTS)
    m["/issues"] = ""
    monkeypatch.setattr(ui, "_HK", {"map": m, "on": True})
    c = tracker.connect()
    try:
        got = palette.items(c)
    finally:
        c.close()
    assert next(s for s in got["screens"] if s["path"] == "/issues")["key"] == ""


def test_route_without_token_json_headers_and_no_writes():
    _seed()
    watch = sqlite3.connect(tracker.DB_PATH)
    v0 = watch.execute("PRAGMA data_version").fetchone()[0]
    with LiveConsole() as lc:
        with urllib.request.urlopen(lc.base + "/palette/items", timeout=10) as r:
            assert r.status == 200
            assert r.headers["Content-Type"] == "application/json; charset=utf-8"
            assert r.headers["Cache-Control"] == "no-store"
            assert r.headers["X-Content-Type-Options"] == "nosniff"
            body = json.loads(r.read().decode("utf-8"))
    assert isinstance(body, dict) and set(body) == {"screens", "issues", "jump"}
    # 다른 연결이 커밋하면 data_version 이 오른다(계획 작성 때 실측: 읽기만 한 연결은 그대로).
    assert watch.execute("PRAGMA data_version").fetchone()[0] == v0
    watch.close()


def test_keys_off_keeps_the_palette_without_the_keys_script():
    """#349 의 끔 계약(test_keys.py)과 같은 자리 — 끄면 키 자산은 없지만 Ctrl+K(palette.js)는 셸 번들이라 남는다(#2345 판단 28)."""
    ui.set_hotkeys(ui.HOTKEY_DEFAULTS, False)
    try:
        html = inline_assets(ui.page("t", "<p>b</p>"))
        assert "window._hk" not in html and "window._palette={collect:" in html
    finally:
        ui.set_hotkeys(ui.HOTKEY_DEFAULTS, True)


def test_palette_rides_the_shell_bundle_after_the_key_base():
    """palette.js 는 셸 번들에서 키 바탕(kbdbase.js — `window._kb0`) 뒤, 켬이면 키 자산(keys.js)보다 앞에 선다 — 단추 키 글자
    (`_keyActs.keyFor`)는 누를 때 읽으므로 순서에 기대지 않는다."""
    assert ui.PALETTE_JS in ui.SHELL_JS_PARTS and ui.PALETTE_JS not in ui.shell_asset(ui.KEYS_JS_URL[len("/assets/"):])[0].decode()
    ui.set_hotkeys(ui.HOTKEY_DEFAULTS, True)
    html = inline_assets(ui.page("t", "<p>b</p>"))
    assert html.index("window._kb0=") < html.index("window._palette={collect:") < html.index("window._hk")


_WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")


def _web_js(name):
    with open(os.path.join(_WEB, name), encoding="utf-8") as f:
        return f.read()


# 옛 팔레트(#780) 조건 → 검색 창의 새 자리(이슈 #1409 T11, UX 결정 3·14절 「팔레트 합치기는 조건을 하나씩 옮긴다」).
# (옛 조건 이름, 파일, 그 자리의 글자). 옛 팔레트 창 자체(showModal·자기 목록 받기·localStorage 최근)는 창이 대신한다 —
# 자료는 0층(`/search/layer0`), 최근은 사람별 서버 기록(계획 결정 8)이다.
MOVED = (
    ("Ctrl+K 판정은 keys.js ch() 그대로(T12-k)", "palette.js", "ka.ch(e)==='k'"),
    ("Ctrl+K 는 문서 캡처 단계", "palette.js", "},true);"),
    ("Ctrl+K 는 창의 「동작」으로 연다(결정 3)", "palette.js", "sw.open('act')"),
    ("e.code·KeyK 를 쓰지 않는다", "palette.js", None),
    ("동작 꼬리 키 글자는 keys.js 의 대응표를 읽는다(켬일 때만)", "palette.js", "window._keyActs"),
    ("행 판정은 ka.rowOf(T12-b)", "palette.js", "ka.rowOf("),
    ("행 대표 링크는 ka.linkOf(리뷰 Minor 8)", "palette.js", "ka.linkOf("),
    ("보임 판정 getClientRects + checkVisibility(T12-o)", "palette.js", "getClientRects"),
    ("visibility:hidden 도 거른다(Minor 7)", "palette.js", "visibilityProperty:true"),
    ("위험 동작 표시 .stop,.danger", "palette.js", ".stop,.danger"),
    ("confirm( 폼도 위험", "palette.js", "confirm\\("),
    ("닫힌 행 메뉴 경계 disabled 를 모으기 전에 맞춘다(Minor 9)", "palette.js", "window._reorder.sync("),
    ("같은 이름·목적지는 앞의 것(Minor 4)", "palette.js", "if(seen[k])return;seen[k]=1;"),
    ("동작은 마우스로 누를 때와 똑같이 누른다 — submit() 금지", "palette.js", "el.click();"),
    ("검색 창·시트 안 단추는 「이 화면」에서 뺀다", "palette.js", ".sw-layer,.sw-sheet,[data-swpage]"),
    ("입력은 combobox", "searchwin.js", "role=\"combobox\""),
    ("활성 행은 aria-activedescendant", "searchwin.js", "aria-activedescendant"),
    ("자료 전 빈 「동작」에는 고른 행이 없다(F-3)", "searchwin.js", "if (!q && tab === 'act' && !L0 && !l0failed && !st.moved) st.sel = -1;"),
    ("고른 행이 없을 때 ↓ 첫 행·↑ 끝 행(F-3)", "searchwin.js", "st.sel < 0 ? (a.d > 0 ? 0 : n - 1)"),
    ("옮긴 뒤에만 고른 행을 지킨다(T12-h')", "searchwin.js", "var selKey = st.moved &&"),
    ("자료를 못 받으면 말한다", "searchwin.js", "'화면·이슈 목록을 못 받았다'"),
    ("「\"…\" 전체 검색」 → 동작 끝 행 「전체에서 찾기」(11절)", "searchwin.js", "전체에서 찾기"),
    ("빈 입력 화면 묶음: 이 행 → 이 화면 → 화면", "searchwin.js", "[['이 행',"),
    ("팀 빈 입력 화면은 첫 단계만(#1346 결정 7)", "searchwin.js", "if (empty && team && !s.first) return;"),
    ("새 이슈는 n 의 동작(ka.newIssue)", "searchwin.js", "ka.newIssue"),
    ("키 글자는 ka.hint 에서(T12-e)", "searchwin.js", "(ka.hint || {}).newIssue"),
    ("이 행·이 화면 동작의 키 글자(옛 오른쪽 kbd)를 행 위치 칸에(#1409 결정 이력 58)", "searchwin.js",
     "bits.concat(r.tail ? [r.tail] : [])"),
    ("서버 행이 0층 행을 대신해도 키 글자·실행 손잡이는 남는다(결정 이력 58)", "searchwin.js",
     "keep[it.key] = {_hk: h._hk, _kb: h._kb, _run: h._run, _act: h._act};"),
    ("번호 문법은 서버 원문(data.jump)", "search.js", "l0.jump"),
    ("번호 문법은 new RegExp(…, 'i') — 깨진 원문은 건너뛴다", "search.js", "try { re = new RegExp(pats[i].re, 'i'); } catch (_) { continue; }"),
    ("번호 행은 /go?q= 로", "search.js", "'/go?q=' + encodeURIComponent(t)"),
    ("#N 빠른 길은 자료 없이도(3l)", "search.js", "var mi = /^#(\\d{1,9})$/.exec(t);"),
    ("# 바로 뒤가 숫자일 때만 번호(Minor 1)", "search.js", "if (/^#\\d/.test(s)) return null;"),
    ("? 도움말 → 빈 입력 접두 안내(717.23·r709 류는 jump 가 받는다)", "searchwin.js", "접두로 종류를 고른다"),
)


def test_palette_conditions_moved():
    """옛 팔레트 조건이 하나도 빠지지 않고 새 자리에 있다(이슈 #1409 T11). 글자 핀이다 — 동작은 node 키 흐름
    (`tests/test_search_js.py`)과 사본 콘솔 캡처가 잰다."""
    files = {n: _web_js(n) for n in ("palette.js", "searchwin.js", "search.js")}
    missing = [(name, f, needle) for name, f, needle in MOVED if needle and needle not in files[f]]
    assert not missing, missing
    pal = files["palette.js"]
    assert "e.code" not in pal and "KeyK" not in pal
    assert re.search(r"\.submit\(\)", pal) is None
    assert "showModal" not in pal and "dialog" not in pal          # 옛 창은 걷었다


def test_palette_js_reads_the_key_table_and_never_its_own_letters():
    """판정 T12-b·e·o — 행 판정·키 글자·보임 판정의 출처. 동작 재료는 keys.js 가 내보낸 값을 읽기만 한다(spec D8)."""
    js = _web_js("palette.js")
    assert "ka.rowOf(" in js and "rowSel" not in js                      # T12-b
    assert re.search(r"hint\s*:\s*'", js) is None                       # T12-e: 키 글자 리터럴 0
    assert "'g '" not in js and "'g '" not in _web_js("searchwin.js")
    assert "checkVisibility" in js                                        # T12-o
    assert "ka.linkOf(" in js and ".row-name a[href]" not in js


def test_keys_js_exports_the_palette_table():
    """`window._keyActs` — 동작 재료(palette.js)·검색 창이 읽는 대응표. 키 글자는 case 문의 글자와 같아야 한다
    (판정 T12-e: 글자를 두 곳에 두되 이 테스트가 같음을 붙든다)."""
    js = ui.KEYS_JS
    assert "window._keyActs={" in js
    for needle in ("rowOf:rowHolding", "linkOf:linkOf", "ch:ch", "newIssue:newIssue", "keyFor:keyFor"):
        assert needle in js, needle
    # 단추 ↔ 키 쌍은 키 표 하나의 `acts`(#2345 판단 18·45)로 옮겼다 — keys.js 는 그 표를 `keyFor` 로 읽는다(쌍 글자 0).
    import keytable
    for pair in (("form.quickdone button", "x"), ("details.rowmenu>summary", "."),
                 ('.pane.view label[for^="edittog"]', "e")):
        assert pair + ("",) in keytable.ACTS, pair
    assert "keys:[[" not in js
    assert "ka.keyFor(" in _web_js("palette.js")
    assert "rowSel" not in js
    m = re.search(r"hint:\{newIssue:'(.)',search:'(.)',go:'(.)'\}", js)
    assert m, "hint 표가 없다"
    n, slash, g = m.groups()
    assert f"case '{n}':e.preventDefault();newIssue();break;" in js
    assert f"case '{slash}':e.preventDefault();if(!focusSearch())openSearch();break;" in js
    assert f"case '{g}':e.preventDefault();arm();break;" in js


def test_palette_css():
    """옛 팔레트 창 규칙은 걷었다 — 고른 행은 검색 창의 띠(accent 왼쪽 선 + 파생 토큰 바탕)다(UX 5절)."""
    from helpers import css_rule
    assert "dialog.palette" not in ui.CSS and ".pal-o" not in ui.CSS
    sel = css_rule(ui.CSS, ".sw-row[aria-selected=true]")
    assert "var(--sel-bg)" in sel and "var(--accent)" in sel


def test_keys_js_row_holding_shares_the_walk_decision():
    """판정 T12-b — `rows()` 와 「el 을 품은 목록 행」이 같은 판정 함수(rowEntry)를 쓴다.
    따로 적으면 j/k 가 안 걷는 자식(추가 폼·접기 summary)을 팔레트가 행으로 셀 수 있다."""
    js = ui.KBDBASE_JS   # 행 모집단은 늘 실리는 키 바탕으로 옮겼다(#2345 판단 28) — keys.js 는 _kb0 로 받는다
    assert "rowHolding=K0.rowHolding" in ui.KEYS_JS
    assert "var ROWSEL='.rows .row, a.row, .row.drow, [data-rows] > *, .tilegrid > *, [data-nav-item]';" in js
    assert js.count("rowEntry(") >= 3          # 선언 하나 + rows() + rowHolding()
    body = js[js.index("function rowHolding("):]
    body = body[:body.index("\n  }\n")]
    assert "rowEntry(" in body and "ROWSEL" in body


def test_items_carry_the_jump_grammar():
    c = tracker.connect()
    try:
        got = palette.items(c)
    finally:
        c.close()
    assert got["jump"] == jump.palette_patterns()


# ── 0층 데이터(이슈 #1409 T9 — 계획 결정 9·15, 설계 9.3 팀 범위의 0층 몫, UX 결정 19·33) ──────────────

DAY = 86400.0


def _open(user, key, q, sid, at, kind="file"):
    import searchrecent
    searchrecent.record_open(user, {"key": key, "kind": kind, "title": key.rsplit(":", 1)[-1],
                                    "href": "/code/edge/develop/blob/" + key.rsplit(":", 1)[-1]},
                             q, 0, sid=sid, now=at)


def _seed_owner_only_sources(now):
    """주인 쪽 원천 — 옛 `code_recent`(claude-home 저장소 포함)·`code_query_recent`·사람 없는 연 기록(개인 모드
    NULL 행, 홈 폴더 자리 `x:` 와 claude-home `f:claude:`). 팀 0층에 하나도 나오면 안 된다."""
    import time as _t
    c = tracker.connect()
    for repo, path in (("claude", "tools/watchdog/console.py"), ("edge", "src/OwnerOld.java")):
        c.execute("INSERT INTO code_recent(repo, path, at) VALUES(?,?,?)",
                  (repo, path, _t.strftime("%Y-%m-%dT%H:%M:%S", _t.localtime(now - 2 * DAY))))
    c.execute("INSERT INTO code_query_recent(repo, ref, q, opts, ts) VALUES('claude','main','ownerq','{}',?)",
              (int(now - 2 * DAY),))
    c.commit()
    c.close()
    for i, key in enumerate(("x:documents:secret.xlsx", "f:claude:tools/watchdog/ui.py", "f:edge:src/Owner.java")):
        for w in ("o1", "o2", "o3"):
            _open(None, key, "own", w, now - DAY + i)


def test_layer0_has_recent_and_queries_of_this_person():
    """0층 = 팔레트 데이터(화면·열린 이슈·jump) + 그 사람의 최근 연 것 50·최근 찾은 말 5·고름 사본(UX 판단
    threshold-1409 결정 8 — 창이 열릴 때 한 번 읽는다)."""
    import time as _t
    import searchrecent
    now = _t.time()
    ids = _seed()
    for i in range(55):
        _open(None, f"f:edge:src/F{i}.java", f"말{i % 7}", f"w{i}", now - 1000 + i)
    c = tracker.connect()
    try:
        got = palette.layer0(c, None, now=now)
    finally:
        c.close()
    assert set(got) == {"screens", "issues", "jump", "recent", "queries", "picks"}
    base_c = tracker.connect()
    try:
        assert {k: got[k] for k in ("screens", "issues", "jump")} == palette.items(base_c)
    finally:
        base_c.close()
    assert [i["id"] for i in got["issues"]] == [ids["hold"], ids["open"], ids["doing"]]
    assert len(got["recent"]) == palette.LAYER0_RECENT == 50
    assert got["recent"][0]["key"] == "f:edge:src/F54.java"              # 최근 순
    assert set(got["recent"][0]) == {"key", "kind", "title", "href", "q", "at"}
    assert got["queries"] == searchrecent.recent_queries(None, palette.LAYER0_QUERIES, now=now)
    assert len(got["queries"]) == palette.LAYER0_QUERIES == 5
    assert got["picks"] == searchrecent.picks_snapshot(None, now=now)
    assert got["picks"] and set(got["picks"][0]) == {"q", "key", "kind", "title", "href", "sids", "last"}
    json.dumps(got, ensure_ascii=False)                                  # 그대로 JSON 이 된다


def test_team_layer0_has_only_this_persons_recent(monkeypatch):
    """9.3 팀 범위(0층 몫) — 팀 콘솔에서 사람 A 의 0층에는 A 의 연 것·찾은 말·고름만 있다. 남(B)의 기록,
    주인의 사람 없는 기록(홈 폴더 자리 `x:`·claude-home `f:claude:`), 옛 `code_recent`·`code_query_recent` 씨앗은
    0행이다. 대비로 개인 모드는 그 씨앗과 사람 없는 기록을 낸다(빈 목록이 아무것도 뜻하지 않는 일을 막는다)."""
    import time as _t
    now = _t.time()
    _seed_owner_only_sources(now)
    for w in ("b1", "b2", "b3"):
        _open(2, "f:edge:src/Bob.java", "bob", w, now - 50)
    for w in ("a1", "a2", "a3"):
        _open(1, "f:edge:src/Alice.java", "alice", w, now - 10)
    c = tracker.connect()
    try:
        personal = palette.layer0(c, None, now=now)
    finally:
        c.close()
    pkeys = {r["key"] for r in personal["recent"]}
    assert {"x:documents:secret.xlsx", "f:claude:tools/watchdog/ui.py", "f:claude:tools/watchdog/console.py"} <= pkeys
    assert "ownerq" in personal["queries"]

    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    c = tracker.connect()
    try:
        got = palette.layer0(c, 1, now=now)
        nobody = palette.layer0(c, 3, now=now)
    finally:
        c.close()
    assert [r["key"] for r in got["recent"]] == ["f:edge:src/Alice.java"]
    assert got["queries"] == ["alice"]
    assert [(p["q"], p["key"], len(p["sids"])) for p in got["picks"]] == [("alice", "f:edge:src/Alice.java", 3)]
    blob = json.dumps(got, ensure_ascii=False)
    for leak in ("x:documents", "f:claude:", "secret.xlsx", "Bob.java", "Owner", "ownerq"):
        assert leak not in blob, leak
    assert (nobody["recent"], nobody["queries"], nobody["picks"]) == ([], [], [])


def test_layer0_screens_follow_mode(monkeypatch):
    """화면 목록은 모드를 따른다 — 개인은 `hotkeys.screens()`, 팀은 `ui.fold_screens()`(첫 단계 표시 `first`)."""
    monkeypatch.setattr(ui, "_HK", {"map": dict(ui.HOTKEY_DEFAULTS), "on": True})
    c = tracker.connect()
    try:
        personal = palette.layer0(c, None)
        # 개인 모드의 모집단은 모드를 바꾸기 전에 잰다 — 개인 전용 화면(`ui.PERSONAL_ONLY`, 이슈 #1478)은 팀 모드
        # 모집단에서 빠진다
        personal_screens = [p for p, _l, _g in hotkeys.screens()]
        monkeypatch.setattr(config, "CONSOLE_MODE", "team")
        team = palette.layer0(c, 1)
    finally:
        c.close()
    assert [s["path"] for s in personal["screens"]] == personal_screens
    assert [s["path"] for s in team["screens"]] == [p for p, _l, _g, _f in ui.fold_screens()]
    assert any(s.get("first") for s in team["screens"])
    assert "/todos" in personal_screens and all(s["path"] != "/todos" for s in team["screens"])


def test_layer0_route_no_store_json_and_no_writes():
    """`GET /search/layer0` — 그 사람 몫이라 캐시 금지(`no-store`), JSON, 읽기만(data_version 그대로)."""
    import time as _t
    _open(None, "f:edge:src/R.java", "rr", "w1", _t.time() - 5)
    watch = sqlite3.connect(tracker.DB_PATH)
    v0 = watch.execute("PRAGMA data_version").fetchone()[0]
    with LiveConsole() as lc:
        with urllib.request.urlopen(lc.base + "/search/layer0", timeout=10) as r:
            assert r.status == 200
            assert r.headers["Content-Type"] == "application/json; charset=utf-8"
            assert r.headers["Cache-Control"] == "no-store"
            assert r.headers["X-Content-Type-Options"] == "nosniff"
            body = json.loads(r.read().decode("utf-8"))
    assert set(body) == {"screens", "issues", "jump", "recent", "queries", "picks"}
    assert [x["key"] for x in body["recent"]] == ["f:edge:src/R.java"]
    assert watch.execute("PRAGMA data_version").fetchone()[0] == v0
    watch.close()


def test_team_layer0_route_is_the_logged_in_persons(monkeypatch):
    """팀 콘솔의 라우트 — 로그인한 사람 몫만, 로그인 없이는 게이트가 막는다."""
    import socket
    import subprocess
    import time as _t

    import auth
    import console
    import people
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: "layer0-token")

    def _no_proc(*a, **kw):
        raise OSError("자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    c = tracker.connect()
    alice = people.add(c, "alice", role="member")
    bob = people.add(c, "bob", role="member")
    cookie, _csrf = auth.login_start(c, alice, ip="127.0.0.1", ua="t")
    c.close()
    now = _t.time()
    _open(alice, "f:edge:src/Alice.java", "alice", "a1", now - 10)
    _open(bob, "f:edge:src/Bob.java", "bob", "b1", now - 5)
    _open(None, "x:documents:secret.xlsx", "own", "o1", now - 1)
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    with lc:
        st, hdr, text = lc.request("GET", "/search/layer0", {"Cookie": f"{auth.COOKIE}={cookie}"})
        anon = lc.request("GET", "/search/layer0")[0]
    assert st == 200 and hdr["cache-control"] == "no-store"
    body = json.loads(text)
    assert [r["key"] for r in body["recent"]] == ["f:edge:src/Alice.java"]
    assert body["queries"] == ["alice"]
    assert anon in (302, 303, 401), anon


class _BIt:
    def __init__(self, key, href, places=()):
        self.key, self.href, self.places = key, href, places


class _BIx:
    """`nameindex` 색인의 `item(key)` 만 흉내 낸다."""
    def __init__(self, items):
        self.items = {it.key: it for it in items}

    def item(self, key):
        return self.items.get(key)


_BPLACES = ({"label": "for-x", "kind": "branch", "href": "/code/edge/abc/blob/a/New.java"},)


def test_branch_recent_takes_bf_key_places_and_place_href():
    """#1722 B28·B3 — 코드 화면 방문 기록 씨앗(`f:edge:<경로>`, develop 주소)이 develop 에 없는 브랜치 새 파일이면 `bf:`
    열쇠·대표 자리 주소·자리 목록으로 선다(칩 없는 develop 행으로 서버 `bf:` 행과 겹치던 독립 확인 1회차 2·3번). 창에서
    연 `bf:` 행은 연 주소를 지키고 자리 목록만 단다. develop 파일·색인에 없는 경로·파일 아닌 행은 그대로, 바꾼 뒤
    겹친 열쇠는 앞(최근) 것 하나. 색인이 없으면 손대지 않는다."""
    ix = _BIx([_BIt("bf:a/New.java", "/code/edge/abc/blob/a/New.java", _BPLACES),
               _BIt("bf:a/Opened.java", "/code/edge/abc/blob/a/Opened.java", _BPLACES),
               _BIt("f:edge:a/Dev.java", "/code/edge/develop/blob/a/Dev.java")])
    rows = [{"key": "f:edge:a/New.java", "kind": "file", "title": "New.java",
             "href": "/code/edge/develop/blob/a/New.java", "q": "", "at": 9.0},
            {"key": "bf:a/Opened.java", "kind": "file", "title": "Opened.java",
             "href": "/code/edge/def/blob/a/Opened.java", "q": "x", "at": 8.0},
            {"key": "f:edge:a/Dev.java", "kind": "file", "title": "Dev.java",
             "href": "/code/edge/develop/blob/a/Dev.java", "q": "", "at": 7.0},
            {"key": "f:edge:a/Gone.java", "kind": "file", "title": "Gone.java",
             "href": "/code/edge/develop/blob/a/Gone.java", "q": "", "at": 6.0},
            {"key": "bf:a/New.java", "kind": "file", "title": "New.java",
             "href": "/code/edge/zzz/blob/a/New.java", "q": "n", "at": 5.0},
            {"key": "i:7", "kind": "issue", "title": "x", "href": "/issues/7", "q": "", "at": 4.0}]
    got = palette._branch_recent(rows, ix)
    assert [r["key"] for r in got] == ["bf:a/New.java", "bf:a/Opened.java", "f:edge:a/Dev.java",
                                       "f:edge:a/Gone.java", "i:7"]
    assert got[0]["href"] == "/code/edge/abc/blob/a/New.java" and got[0]["places"] == list(_BPLACES)
    assert got[1]["href"] == "/code/edge/def/blob/a/Opened.java" and got[1]["places"] == list(_BPLACES)
    assert all("places" not in r for r in got[2:]) and got[2:] == [rows[2], rows[3], rows[5]]
    assert rows[0]["key"] == "f:edge:a/New.java"                         # 받은 행은 고치지 않는다
    assert palette._branch_recent(rows, None) is rows


def test_layer0_recent_carries_branch_places(monkeypatch):
    """0층이 이름 색인을 읽어 최근 `bf:` 행에 자리 목록을 단다 — 창이 서버 행 없이도 칩을 그리고 JSON 이 된다."""
    import time as _t
    now = _t.time()
    _seed()
    _open(None, "bf:a/Opened.java", "Opened", "w1", now - 5)
    monkeypatch.setattr(palette.nameindex, "current",
                        lambda: _BIx([_BIt("bf:a/Opened.java", "/code/edge/abc/blob/a/Opened.java", _BPLACES)]))
    c = tracker.connect()
    try:
        got = palette.layer0(c, None, now=now)
    finally:
        c.close()
    top = got["recent"][0]
    assert top["key"] == "bf:a/Opened.java" and top["places"] == list(_BPLACES)
    assert top["href"] == "/code/edge/develop/blob/a/Opened.java"         # 창에서 연 주소(B28)는 그대로
    json.dumps(got, ensure_ascii=False)
