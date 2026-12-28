"""보기 설정(이슈 #20317 판 1 작업 1) — 설정 키 셋, `view.state`·`root_attrs`, 문서 진입점이 뿌리 값과 머리 인라인을 싣는지,
머리 인라인(`view.boot_script`) 동작(node 가짜 DOM).

머리 인라인 가짜 DOM 은 이 파일 안에 둔다 — 뿌리 `<html>` 하나(속성·dataset·style)와 저장소·`matchMedia` 가짜뿐이다."""
import json
import os
import pathlib
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import console  # noqa: E402
import defaults  # noqa: E402
import desk  # noqa: E402
import people  # noqa: E402
import permask  # noqa: E402
import preview  # noqa: E402
import stageshell  # noqa: E402
import talkview  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
import view  # noqa: E402
from test_sessionchat_js import _node  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
TALK = {"talk_gap": 3, "talk_font": "pretendard"}          # 대화 줄 간격·글꼴 공장값(이슈 #20662) — 그 둘의 시험은 `test_talk_read_setting.py`


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        for k in view.KEYS:
            people.pref_clear(c, k, None)
        yield c
    finally:
        for k in view.KEYS:
            people.pref_clear(c, k, None)
        c.close()


@pytest.fixture()
def bound():
    """요청 하나에 보기 값을 묶었다가 지운다."""
    def bind(st):
        ui.bind_request_view(st)
    yield bind
    ui.clear_request_view()


# ── 설정 키 ───────────────────────────────────────────────────────────────────

def test_specs_three_keys():
    s = {x.key: x for x in defaults.SPECS}
    for k in ("view.fz_desk", "view.fz_phone"):
        assert s[k].group == "view" and s[k].kind == "select" and s[k].scope == "person"
        assert [v for v, _ in s[k].options] == ["8", "10", "12", "14", "16", "18", "20", "22", "24"]
        assert s[k].default == "14"
    assert [v for v, _ in s["view.theme"].options] == [v for v, _ in view.THEMES]
    assert s["view.theme"].default == "default" and s["view.theme"].scope == "person"
    assert ("view", "보기") in defaults.GROUPS
    assert [g for g, _t in defaults.GROUPS][:4] == ["desk", "ui", "search", "view"]
    assert set(view.KEYS) <= set(people.PERSON_KEYS)


def test_option_labels_are_percent():
    s = {x.key: x for x in defaults.SPECS}
    assert dict(s["view.fz_desk"].options)["8"] == "57%"
    assert dict(s["view.fz_desk"].options)["14"] == "100%"
    assert dict(s["view.fz_desk"].options)["24"] == "171%"
    assert s["view.fz_phone"].options == s["view.fz_desk"].options


def test_talk_themes_point_at_view():
    assert talkview.THEMES is view.THEMES
    assert len(view.THEMES) == 10 and view.THEMES[0][0] == "default"
    assert view.LIGHT <= {v for v, _ in view.THEMES}


# ── state ────────────────────────────────────────────────────────────────────

def test_state_unset_and_at(conn):
    st = view.state(conn, None)
    assert st == {"theme": "default", "fz_desk": 14, "fz_phone": 14, **TALK, "at": "", "unset": view.KEYS, "lock": (), "team_lock": (),
                  "raw": {"view.theme": "default", "view.fz_desk": "14", "view.fz_phone": "14",
                          "view.talk_gap": "3", "view.talk_font": "pretendard"}}
    people.pref_set(conn, "view.theme", None, "term-dark")
    st = view.state(conn, None)
    assert st["theme"] == "term-dark" and st["unset"] == view.KEYS[1:] and st["at"]


def test_state_at_is_latest_row(conn):
    conn.execute("INSERT INTO setting(key,value,updated) VALUES('view.fz_desk','16','2026-12-11T10:00:00')")
    conn.execute("INSERT INTO setting(key,value,updated) VALUES('view.fz_phone','12','2026-12-11T19:00:00')")
    conn.commit()
    st = view.state(conn, None)
    assert st["at"] == "2026-12-11T19:00:00" and st["fz_desk"] == 16 and st["fz_phone"] == 12
    assert st["unset"] == ("view.theme", "view.talk_gap", "view.talk_font")


def test_factory_value_saved_is_not_unset(conn):
    people.pref_set(conn, "view.fz_desk", None, "14")
    assert "view.fz_desk" not in view.state(conn, None)["unset"]


def test_bad_stored_value_falls_back(conn):
    tracker.setting_set(conn, "view.fz_desk", "13")
    tracker.setting_set(conn, "view.theme", "nope")
    st = view.state(conn, None)
    assert st["fz_desk"] == 14 and st["theme"] == "default"
    assert st["unset"] == view.KEYS[2:]


# ── 뿌리 속성 ────────────────────────────────────────────────────────────────

def test_root_attrs():
    a = view.root_attrs({"theme": "term-paper", "fz_desk": 16, "fz_phone": 12, "at": "2026-12-11T19:00:00", "unset": ()})
    assert a.startswith(" ")
    assert 'data-theme="term-paper"' in a and 'data-scheme="light"' in a
    assert 'data-fz-desk="16"' in a and 'data-fz-phone="12"' in a and 'data-view-unset=""' in a
    assert 'data-view-at="2026-12-11T19:00:00"' in a
    assert f'data-view-save="{ui.url("/settings/save")}"' in a
    d = view.root_attrs({"theme": "default", "fz_desk": 14, "fz_phone": 14, **TALK, "at": "", "unset": view.KEYS})
    assert 'data-theme="default"' in d and "data-scheme" not in d
    assert 'data-view-unset="view.theme view.fz_desk view.fz_phone view.talk_gap view.talk_font"' in d
    assert 'data-scheme="dark"' in view.root_attrs(dict(view.factory(), theme="term-hc"))


def test_root_attrs_unset_list_from_json():
    """미리 짓기 ctx 는 JSON 을 건너 `unset` 이 목록으로 온다."""
    st = json.loads(json.dumps(view.factory()))
    assert 'data-view-unset="view.theme view.fz_desk view.fz_phone view.talk_gap view.talk_font"' in view.root_attrs(st)


def test_root_attrs_save_carries_base(monkeypatch):
    monkeypatch.setattr(ui.config, "base_path", lambda: "/wd")
    assert 'data-view-save="/wd/settings/save"' in view.root_attrs(view.factory())


def test_request_view_defaults_without_binding():
    ui.clear_request_view()
    assert ui.request_view() == view.factory()


def test_request_view_lazy_loader_and_failure(bound):
    calls = []
    bound(lambda: calls.append(1) or dict(view.factory(), theme="term-cool"))
    assert ui.request_view()["theme"] == "term-cool" and ui.request_view()["theme"] == "term-cool"
    assert calls == [1]                                  # 한 요청에 한 번만 읽는다

    def boom():
        raise RuntimeError("db")
    bound(boom)
    assert ui.request_view() == view.factory()           # 못 읽어도 화면은 뜬다


def test_console_view_read_never_raises(monkeypatch):
    def boom():
        raise RuntimeError("db")
    monkeypatch.setattr(console.auth, "light_connect", boom)
    assert console._view_read() == view.factory()


# ── 문서 진입점 ──────────────────────────────────────────────────────────────

def _html_tag(doc):
    return re.search(r"<html[^>]*>", doc).group(0)


def test_page_root_carries_attrs(bound):
    bound({"theme": "term-dark", "fz_desk": 16, "fz_phone": 12, "at": "2026-12-11T19:00:00", "unset": ()})
    doc = ui.page("t", "<p>x</p>")
    tag = _html_tag(doc)
    assert 'data-theme="term-dark"' in tag and 'data-view-at="2026-12-11T19:00:00"' in tag
    assert 'data-scheme="dark"' in tag and 'data-fz-desk="16"' in tag
    assert doc.index(view.boot_script()) < doc.index('<link rel="stylesheet"')
    assert doc.index(view.boot_script()) > doc.index(tag)
    assert '<meta name="theme-color" content="#0d1117">' in doc
    assert 'media="(prefers-color-scheme' not in doc.split("<body")[0]


def test_page_default_keeps_two_theme_colors():
    ui.clear_request_view()
    doc = ui.page("t", "<p>x</p>")
    assert 'data-theme="default"' in _html_tag(doc)
    assert 'media="(prefers-color-scheme:light)"' in doc and 'media="(prefers-color-scheme:dark)"' in doc


def _carries(doc, theme="term-amber"):
    tag = _html_tag(doc)
    assert f'data-theme="{theme}"' in tag and "data-view-at=" in tag, tag
    assert view.boot_script() in doc
    i = doc.find('<link rel="stylesheet"')
    assert i < 0 or doc.index(view.boot_script()) < i


def test_other_entry_docs_carry_attrs(bound):
    bound(dict(view.factory(), theme="term-amber"))
    ui.set_chrome(True)
    d = desk.render_shell("/", stamp=("b", "3"))
    _carries(d)
    assert f'<meta name="theme-color" content="{view.SURFACE["term-amber"]}">' in d
    s = stageshell.render_shell("/issues", stamp=("b", "3"))
    _carries(s)
    assert f'<meta name="theme-color" content="{view.SURFACE["term-amber"]}">' in s
    _carries(console._offsite_hop("https://example.com/x", "/show/x"))


def test_isolated_docs_untouched(bound):
    bound(dict(view.factory(), theme="term-amber"))
    assert "data-theme" not in permask._doc("t", "<p>b</p>")
    assert "data-theme" not in preview.HOST_TMPL
    for mod in ("permask.py", "showroute.py", "preview.py"):
        src = (ROOT / mod).read_text(encoding="utf-8")
        assert "root_attrs" not in src and "boot_script" not in src, mod


def test_surface_matches_shell_palette():
    css = (ROOT / "web" / "shell.css").read_text(encoding="utf-8")
    assert set(view.SURFACE) == {v for v, _ in view.THEMES[1:]}
    for t, want in view.SURFACE.items():
        blocks = [b.split("}")[0] for b in css.split(f"[data-theme={t}]{{")[1:]]
        got = [m.group(1) for b in blocks for m in [re.search(r"--surface:(#[0-9a-fA-F]{3,6})\b", b)] if m]
        assert got and got[0].lower() == want, (t, got)


# ── 머리 인라인 동작(node 가짜 DOM) ──────────────────────────────────────────

_BOOT = r"""
var store = {}, mqL = [], dark = false, phone = false, throwStore = false, writes = 0;
var root = {attrs: {}, dataset: {}, st: {},
  getAttribute: function(k){ return k in this.attrs ? this.attrs[k] : null; },
  setAttribute: function(k, v){ this.attrs[k] = String(v); },
  removeAttribute: function(k){ delete this.attrs[k]; },
  style: {setProperty: function(k, v){ root.st[k] = v; }}};
var fDoc = {documentElement: root};
var fStore = {
  getItem: function(k){ if (throwStore) throw new Error('blocked'); return k in store ? store[k] : null; },
  setItem: function(k, v){ if (throwStore) throw new Error('blocked'); writes++; store[k] = String(v); }
};
function fMM(q){
  if (q.indexOf('prefers-color-scheme') >= 0)
    return {get matches(){ return dark; }, addEventListener: function(t, f){ mqL.push(f); }};
  return {matches: phone};
}
function run(attrs){
  for (var k in attrs) root.attrs[k] = attrs[k];
  new Function('document', 'localStorage', 'matchMedia', SRC)(fDoc, fStore, fMM);
}
function out(){ return {a: root.attrs, ds: root.dataset, st: root.st, store: store['wd.view'] ? JSON.parse(store['wd.view']) : null,
                       writes: writes, boot: root.wdViewBoot || null}; }
"""

SERVER = {"data-theme": "term-dark", "data-scheme": "dark", "data-fz-desk": "16", "data-fz-phone": "12",
          "data-view-at": "2026-12-11T19:00:00"}


def _boot(pre, attrs=None):
    src = re.fullmatch(r"<script>(.*)</script>", view.boot_script(), re.S).group(1)
    js = (f"var SRC = {json.dumps(src)};" + _BOOT + pre
          + f"; run({json.dumps(attrs if attrs is not None else SERVER)}); console.log(JSON.stringify(out()));")
    return _node(js)


def test_boot_server_wins_when_newer():
    """서버 값이 기기 사본이 맞춘 서버 시각(`srv`)보다 늦으면 서버 값으로 그리고 사본을 덮는다(다른 기기가 더 늦게 남긴 값)."""
    r = _boot("store['wd.view'] = JSON.stringify({theme:'term-hc', fz_desk:20, fz_phone:20, pending:[], at:'2026-12-11T18:00:00',"
              " srv:'2026-12-11T18:00:00'})")
    assert r["a"]["data-theme"] == "term-dark" and r["a"]["data-scheme"] == "dark"
    assert r["store"]["theme"] == "term-dark" and r["store"]["fz_desk"] == 16 and r["store"]["fz_phone"] == 12
    assert r["store"]["pending"] == [] and r["store"]["at"] == "2026-12-11T19:00:00" and r["store"]["srv"] == "2026-12-11T19:00:00"
    assert "viewPending" not in r["ds"] and r["ds"]["viewSrvTheme"] == "term-dark"


def test_boot_newer_device_copy_wins_without_pending():
    """옛 문서(HTTP 캐시로 다시 선 문서 — 서버 `at` 이 사본보다 이르다)는 남은 키가 없어도 사본이 이기고, 사본을 쓰지 않는다 — 쓰면
    다른 창에 `storage` 가 가서 옛 값으로 되돌린다. 옛 꼴(`pending:false`, `srv` 없음)은 `at` 을 맞춘 서버 시각으로 읽는다."""
    for copy in ("{theme:'term-hc', fz_desk:20, fz_phone:20, pending:[], at:'2026-12-11T20:00:00', srv:'2026-12-11T20:00:00'}",
                 "{theme:'term-hc', fz_desk:20, fz_phone:20, pending:false, at:'2026-12-11T20:00:00'}"):
        r = _boot(f"store['wd.view'] = JSON.stringify({copy})")
        assert r["a"]["data-theme"] == "term-hc" and r["st"]["--fz"] == "20px", copy
        assert r["writes"] == 0 and "viewPending" not in r["ds"], copy
        assert r["boot"]["v"] == {"theme": "term-hc", "fz_desk": 20, "fz_phone": 20, **TALK} and r["boot"]["P"] == []


def test_boot_empty_server_at_keeps_device_copy():
    """서버 `at` 이 빈 값(DB 를 못 읽었다·행이 없다)이면 비지 않은 기기 사본을 덮지 않는다."""
    r = _boot("store['wd.view'] = JSON.stringify({theme:'term-hc', fz_desk:20, fz_phone:20, pending:[], at:'2026-12-11T20:00:00',"
              " srv:'2026-12-11T20:00:00'})", {"data-theme": "default", "data-fz-desk": "14", "data-fz-phone": "14", "data-view-at": ""})
    assert r["a"]["data-theme"] == "term-hc" and r["writes"] == 0


def test_boot_pending_keys_only_win():
    """남은 키 목록 밖의 키는 서버 값을 따른다 — 그 사이 다른 기기가 바꾼 크기를 기기의 옛 값으로 되돌리지 않는다."""
    r = _boot("store['wd.view'] = JSON.stringify({theme:'term-hc', fz_desk:20, fz_phone:20, pending:['theme'], at:'2026-12-11T20:00:00',"
              " srv:'2026-12-11T18:00:00'})")
    assert r["a"]["data-theme"] == "term-hc" and r["st"]["--fz"] == "16px" and r["ds"]["viewPending"] == "1"
    assert r["store"] == {"theme": "term-hc", "fz_desk": 16, "fz_phone": 12, **TALK, "pending": ["theme"], "at": "2026-12-11T20:00:00",
                          "srv": "2026-12-11T19:00:00"}


def test_boot_pending_later_wins():
    r = _boot("store['wd.view'] = JSON.stringify({theme:'term-hc', fz_desk:20, fz_phone:22, pending:true, at:'2026-12-11T20:00:00'})")
    assert r["a"]["data-theme"] == "term-hc" and r["a"]["data-scheme"] == "dark"
    assert r["st"]["--fz"] == "20px" and r["ds"]["viewPending"] == "1"
    assert r["ds"]["viewSrvTheme"] == "term-dark"                                  # 덮이기 전 서버 테마 — view.js 가 견준다
    assert r["store"]["theme"] == "term-hc" and r["store"]["pending"] == ["theme", "fz_desk", "fz_phone"]  # 옛 꼴 true 는 세 키


def test_boot_pending_wins_when_server_has_no_rows():
    r = _boot("store['wd.view'] = JSON.stringify({theme:'term-paper', fz_desk:14, fz_phone:14, pending:true, at:'2026-12-11T08:00:00'})",
              {"data-theme": "default", "data-fz-desk": "14", "data-fz-phone": "14", "data-view-at": ""})
    assert r["a"]["data-theme"] == "term-paper" and r["a"]["data-scheme"] == "light" and r["ds"]["viewPending"] == "1"


def test_boot_pending_older_loses():
    r = _boot("store['wd.view'] = JSON.stringify({theme:'term-hc', fz_desk:20, fz_phone:20, pending:true, at:'2026-12-11T18:00:00'})")
    assert r["a"]["data-theme"] == "term-dark" and r["st"]["--fz"] == "16px"
    assert "viewPending" not in r["ds"]
    assert r["store"]["theme"] == "term-dark" and r["store"]["pending"] == []     # 서버 값이 더 늦게 남았다 — 남은 키는 진다
    assert r["store"]["at"] == "2026-12-11T19:00:00"


def test_boot_bad_device_values_fall_back_to_server():
    r = _boot("store['wd.view'] = JSON.stringify({theme:'nope', fz_desk:13, fz_phone:'x', pending:true, at:'2026-12-11T20:00:00'})")
    assert r["a"]["data-theme"] == "term-dark" and r["st"]["--fz"] == "16px"


def test_boot_default_sets_scheme_from_os():
    r = _node(f"var SRC = {json.dumps(re.fullmatch(r'<script>(.*)</script>', view.boot_script(), re.S).group(1))};" + _BOOT
              + "dark = true; run({'data-theme':'default','data-fz-desk':'14','data-fz-phone':'14','data-view-at':''});"
              "var a = root.attrs['data-scheme']; dark = false; mqL.forEach(function(f){ f(); });"
              "console.log(JSON.stringify([a, root.attrs['data-scheme'], mqL.length]));")
    assert r == ["dark", "light", 1]


def test_boot_term_scheme_ignores_os_change():
    r = _node(f"var SRC = {json.dumps(re.fullmatch(r'<script>(.*)</script>', view.boot_script(), re.S).group(1))};" + _BOOT
              + "dark = true; run({'data-theme':'term-light','data-fz-desk':'14','data-fz-phone':'14','data-view-at':''});"
              "dark = false; mqL.forEach(function(f){ f(); }); console.log(JSON.stringify(root.attrs['data-scheme']));")
    assert r == "light"


def test_boot_picks_fz_by_form():
    assert _boot("phone = true")["st"]["--fz"] == "12px"
    assert _boot("phone = false")["st"]["--fz"] == "16px"


def test_boot_script_names_scale_tokens():
    """판 2 — 인라인이 `--fz` 와 함께 곱 토큰 셋을 건다."""
    src = view.boot_script()
    assert "'--uz'" in src and "'--uzr'" in src and "'data-big'" in src and "'--fz'" in src


def test_boot_sets_scale_tokens_per_step():
    """`--uz`·`--uzr` = 고른 px ÷ 14(소수 여섯째 자리까지, 14 는 정확히 `1`), `data-big` 은 18px 이상에만. 꼴마다 그 꼴 값으로 셈한다."""
    want = {8: "0.571429", 10: "0.714286", 12: "0.857143", 14: "1", 16: "1.142857", 18: "1.285714", 20: "1.428571",
            22: "1.571429", 24: "1.714286"}
    for px, uz in want.items():
        for ph in (False, True):
            a = dict(SERVER, **{"data-fz-desk" if not ph else "data-fz-phone": str(px)})
            r = _boot(f"phone = {'true' if ph else 'false'}; root.attrs['data-big'] = ''", a)
            assert r["st"]["--fz"] == f"{px}px" and r["st"]["--uz"] == uz and r["st"]["--uzr"] == uz, (px, ph)
            assert ("data-big" in r["a"]) is (px >= view.BIG), (px, ph)


def test_boot_never_throws():
    r = _boot("throwStore = true; dark = true", {"data-theme": "default", "data-view-at": ""})
    assert r["a"]["data-scheme"] == "dark" and r["a"]["data-theme"] == "default" and r["st"]["--fz"] == "14px"


def test_boot_without_matchmedia():
    src = re.fullmatch(r"<script>(.*)</script>", view.boot_script(), re.S).group(1)
    r = _node(f"var SRC = {json.dumps(src)};" + _BOOT
              + "root.attrs['data-theme']='default'; new Function('document','localStorage','matchMedia', SRC)"
              "(fDoc, fStore, undefined); console.log(JSON.stringify([root.attrs['data-scheme'], root.st['--fz'], root.st['--uz']]));")
    assert r == ["light", "14px", "1"]                                     # 질의를 못 쓰면 데스크톱 꼴


# ── 팀 값(이슈 #20575) ────────────────────────────────────────────────────────

def _team(conn, key, value, mode, at="2026-12-20T10:00:00"):
    import json
    conn.execute("INSERT OR REPLACE INTO setting(key,value,updated) VALUES(?,?,?)",
                 (defaults.TEAM_PREFIX + key, json.dumps({"value": value, "mode": mode, "by": "a", "at": at, "seq": 1}), at))
    conn.commit()


def test_state_follows_team_default_and_is_not_unset(conn):
    _team(conn, "view.theme", "term-dark", "default")
    st = view.state(conn, None)
    assert st["theme"] == "term-dark" and st["raw"]["view.theme"] == "term-dark"
    assert "view.theme" not in st["unset"] and st["lock"] == () and st["at"] == "2026-12-20T10:00:00"


def test_state_my_row_beats_team_default_and_lock_beats_my_row(conn):
    _team(conn, "view.fz_desk", "16", "default")
    defaults.put(conn, "view.fz_desk", "12")
    assert view.state(conn, None)["fz_desk"] == 12
    _team(conn, "view.fz_desk", "18", "lock", at="2026-12-20T11:00:00")
    st = view.state(conn, None)
    assert st["fz_desk"] == 18 and st["lock"] == ("view.fz_desk",) and st["raw"]["view.fz_desk"] == "18"
    mine = conn.execute("SELECT updated FROM setting WHERE key='view.fz_desk'").fetchone()[0]
    assert st["at"] == max(mine, "2026-12-20T11:00:00")        # 내 행·사본 가운데 늦은 쪽


def test_state_released_copy_is_unset(conn):
    _team(conn, "view.fz_phone", "", "")             # 풀린 자리 표지 — 없는 것으로 읽힌다
    st = view.state(conn, None)
    assert "view.fz_phone" in st["unset"] and st["fz_phone"] == 14


def test_app_mark_goes_on_before_the_first_paint():
    """이슈 #20651 — 관제소 앱 안(맨 위 창 `wdNative.v === 1`)이면 머리 인라인이 뿌리에 `wd-app` 을 달아 안전 여백이 처음부터 0 이다. 다른 출처면 던지지 않는다."""
    boot = re.fullmatch(r"<script>(.*)</script>", view.boot_script(), re.S).group(1)
    for top, want in (("{wdNative:{v:1}}", 1), ("{}", 0), ("{wdNative:{v:2}}", 0), ("{get wdNative(){throw new Error('다른 출처')}}", 0)):
        js = ("var A={},C=[],d={getAttribute:function(k){return A[k]||null},setAttribute:function(k,v){A[k]=v},removeAttribute:function(){},dataset:{},"
              "classList:{add:function(c){C.push(c)}},style:{setProperty:function(){}}},document={documentElement:d},"
              "localStorage={getItem:function(){return null},setItem:function(){}},matchMedia=function(){return {matches:false}},top=%s;%s;"
              "console.log(JSON.stringify([C.filter(function(c){return c==='wd-app'}).length,!!A['data-theme']]))" % (top, boot))
        assert _node(js) == [want, True], top


def test_screens_read_the_safe_area_from_one_place():
    """이슈 #20651 — 앱은 안전 여백을 웹 화면 밖에서 비우니, 화면이 `env(safe-area-…)` 를 바로 쓰면 앱에서 빈 띠가 겹친다. 정의(shell.css `:root`) 한 곳만 쓰고
    나머지는 `var(--sab)`·`var(--sat)` 다. 팀 서버 포털(`server/`)은 앱의 웹 화면이 아니라 뺀다."""
    root = pathlib.Path(view.__file__).parent
    hits = [f"{p.relative_to(root)}:{n}" for g in ("web/*", "*.py", "plugins/**/*") for p in root.glob(g) if p.suffix in (".css", ".js", ".py")
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if "env(safe-area" in line]
    assert len(hits) == 1 and hits[0].startswith("web/shell.css:"), hits
    css = (root / "web/shell.css").read_text(encoding="utf-8")
    assert "--sab:env(safe-area-inset-bottom,0px); --sat:env(safe-area-inset-top,0px);" in css and "html.wd-app{--sab:0px;--sat:0px;--sal:0px;--sar:0px}" in css
