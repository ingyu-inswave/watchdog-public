"""web/menucnt.js(이슈 #20115 설계 3.2 「브라우저」·3.3) — 무엇을 그릴까, 언제 다시 물을까, 엇갈린 답 가운데 어느 쪽인가.

순수 판정은 `wdMenuCnt.pure` 로, 묻기와 그리기는 node 위의 작은 가짜 문서와 손으로 돌리는 시계로 잰다. 꼴과 시트는 진짜
브라우저(Playwright)로 `ui.page` 쪽을 열어 잰다 — 없으면 그 시험만 건너뛴다."""
import json
import os
import re
import shutil
import subprocess

import pytest

import config
import ui
from helpers import inline_assets
from test_fresh_js import _node

NOW = 1_800_000_000_000

# 가짜 문서 — `kids(nav)`·`kids(drawer)` 는 [주소, 클래스, 글]. 시계는 `run(초)` 로 돌린다. 답은 `say` 가 정한다
_DOM = r"""
var T = %d, Q = [], tid = 0, calls = [], store = {}, L = {}, S = {vis: 'visible', focus: true};
Date.now = function(){ return T; };
setTimeout = function(f, ms){ Q.push({id: ++tid, at: T + (ms || 0), f: f}); return tid; };
clearTimeout = function(id){ Q = Q.filter(function(q){ return q.id !== id; }); };
function on(k, f){ (L[k] = L[k] || []).push(f); }
function fire(k, e){ (L[k] || []).forEach(function(f){ f(e || {}); }); }
var flush = function(){ return new Promise(function(r){ setImmediate(r); }); };
async function run(sec){
  var end = T + sec * 1000; await flush();
  for (;;) {
    var n = Q.filter(function(q){ return q.at <= end; }).sort(function(a, b){ return a.at - b.at; })[0];
    if (!n) break;
    Q.splice(Q.indexOf(n), 1); T = Math.max(T, n.at); n.f(); await flush();
  }
  T = end; await flush();
}
function El(cls, href, text){
  var e = {className: cls || '', children: [], attrs: {}, textContent: text || '', href: href};
  e.classList = {contains: function(c){ return (' ' + e.className + ' ').indexOf(' ' + c + ' ') >= 0; }};
  e.getAttribute = function(k){ return k === 'href' ? (href || null) : k in e.attrs ? e.attrs[k] : null; };
  e.setAttribute = function(k, v){ e.attrs[k] = String(v); };
  e.appendChild = function(c){ e.children.push(c); return c; };
  e.removeChild = function(c){ e.children.splice(e.children.indexOf(c), 1); return c; };
  return e;
}
function row(x){ return El(x[1], x[0], x[2]); }
function box(rows){ var b = El(); b.children = rows.map(row); return b; }
var html = El(), nav = null, drawer = null, sheet = [];
var document = {documentElement: html, body: El(), readyState: 'complete', createElement: function(){ return El(); },
  addEventListener: on, hasFocus: function(){ return S.focus; },
  querySelector: function(q){ return q.indexOf('nav') >= 0 ? nav : q === 'aside.drawer' ? drawer : null; },
  querySelectorAll: function(){ return sheet; }};
Object.defineProperty(document, 'visibilityState', {get: function(){ return S.vis; }});
var localStorage = {getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, v){ store[k] = String(v); }};
var window = {addEventListener: on};
/* 답 — 객체는 JSON 200, 글은 그대로 200, 수는 그 상태 코드, null 은 끊김, 'hang' 은 답 없음 */
var say = {at: 1, n: {}};
function fetch(u){
  calls.push([u, T]);
  var v = say;
  if (v === 'hang') return new Promise(function(){});
  if (v === null) return Promise.reject(new TypeError('Failed to fetch'));
  if (typeof v === 'number') return Promise.resolve({ok: false, status: v, text: function(){ return Promise.resolve(''); }});
  return Promise.resolve({ok: true, status: 200, text: function(){ return Promise.resolve(typeof v === 'string' ? v : JSON.stringify(v)); }});
}
window.fetch = fetch;
/* 칸에 선 것 — 「보이는 글|읽는 글」, 없으면 '' */
function seen(e){
  var m = e.children.filter(function(c){ return c.classList.contains('mcnt'); });
  if (m.length > 1) throw new Error('숫자가 둘이다');
  return m.length ? m[0].children[0].textContent + '|' + m[0].children[1].textContent.trim() : '';
}
function all(b){ var o = {}; b.children.forEach(function(e){ o[e.textContent] = seen(e); }); return o; }
var TABS = [['/issues', '', '이슈'], ['/decisions', '', '결정'], ['/', '', '지금'], ['/merge', '', '머지 큐'], ['/search', 'nsearch', '검색'], [null, 'nmenu', '메뉴']];
var RAIL = [['/issues', 'ditem', '이슈'], ['/decisions', 'ditem', '결정'], ['/', 'ditem', '지금'], ['/merge', 'ditem', '머지 큐'],
            [null, 'dtools', '도구 모두'], ['/plan', 'ditem sub tfold', '일정']];
nav = box(TABS); drawer = box(RAIL);
""" % NOW


def _pure(expr):
    return _node(_DOM + "S.vis = 'hidden';\n" + str(ui.MENUCNT_JS) + "\nvar P = window.wdMenuCnt.pure;\nconsole.log(JSON.stringify(" + expr + "));")


def _flow(body, setup=""):
    """`setup` 뒤에 스크립트를 싣고 `body`(async, `out` 을 채운다)를 돌린다."""
    return _node(_DOM + setup + "\n" + str(ui.MENUCNT_JS) + "\n(async function(){ var M = window.wdMenuCnt, out = {};\n" + body
                 + "\nconsole.log(JSON.stringify(out)); process.exit(0); })().catch(function(e){ console.error(e); process.exit(1); });")


# ── 순수 판정 ────────────────────────────────────────────────────────────────

def test_label_for_every_kind_of_number():
    got = _pure("[0, 1, 14, 99, 100, 128, null].map(function(v){ return P.label(v, '답할 결정'); })")
    assert got[0] is None
    assert got[1] == {"t": "1", "say": "답할 결정 1건", "cls": "mcnt"}
    assert got[2] == {"t": "14", "say": "답할 결정 14건", "cls": "mcnt w2"}
    assert got[3]["t"] == "99"
    assert (got[4]["t"], got[4]["say"]) == ("99+", "답할 결정 100건")
    assert got[5] == {"t": "99+", "say": "답할 결정 128건", "cls": "mcnt w3"}
    assert got[6] == {"t": "?", "say": "개수를 못 셌다", "cls": "mcnt unk"}
    assert _pure("P.label(3, '')")["say"] == "3건"                     # 「메뉴 3건」


def test_parse_takes_only_the_answer_shape():
    ok = '{"at": 5.5, "n": {"/issues": 5, "/merge": null, "/other": 9}}'
    assert _pure(f"P.parse({json.dumps(ok)})") == {"at": 5.5, "n": {"/issues": 5, "/merge": None}}
    for bad in ("<!doctype html><title>로그인</title>", "", "null", "[]", '{"n": {}}', '{"at": 1}', '{"at": "1", "n": {}}'):
        assert _pure(f"P.parse({json.dumps(bad)})") is None, bad
    assert _pure("""P.parse('{"at": 1, "n": {"/issues": "3", "/merge": -1}}')""") == {"at": 1, "n": {}}


def test_shown_question_mark_rules():
    held = '{at: 1, t: 0, n: {"/issues": 3, "/merge": null}}'
    assert _pure(f"P.shown({held}, null, '/issues')") == 3
    assert _pure(f"P.shown({held}, null, '/merge')") is None
    assert _pure(f"P.shown({held}, null, '/decisions') === undefined") is True        # 아직 모른다 — 그린 것을 둔다
    assert _pure(f"P.shown({held}, 59999, '/issues')") == 3                            # 실패가 60초 안이면 앞 값
    assert _pure(f"P.shown({held}, 60000, '/issues')") is None
    assert _pure(f"P.shown({held}, 0, '/decisions')") is None                          # 든 값이 없으면 첫 실패에 바로
    assert _pure("P.shown(null, 0, '/issues')") is None


def test_later_server_time_wins_and_missing_keys_stay():
    held = f'{{at: 10, t: {NOW}, n: {{"/issues": 3, "/merge": 1}}}}'
    assert _pure(f'P.merge({held}, {{at: 9, n: {{"/issues": 8}}}}, {NOW + 1000})')["n"] == {"/issues": 3, "/merge": 1}
    assert _pure(f'P.merge({held}, {{at: 11, n: {{"/issues": 8}}}}, {NOW + 1000})') == {
        "at": 11, "t": NOW + 1000, "n": {"/issues": 8, "/merge": 1}}
    # 서버 시계가 뒤로 갔어도 60초 넘게 붙들리지 않는다
    assert _pure(f'P.merge({held}, {{at: 9, n: {{"/issues": 8}}}}, {NOW + 60000})')["n"]["/issues"] == 8


def test_saved_answer_is_good_for_60s():
    raw = json.dumps({"at": 1, "t": NOW, "n": {"/issues": 3}})
    assert _pure(f"P.saved({json.dumps(raw)}, {NOW + 59999})")["n"] == {"/issues": 3}
    for now in (NOW + 60000, NOW - 1):
        assert _pure(f"P.saved({json.dumps(raw)}, {now})") is None
    assert _pure(f"P.saved('깨짐', {NOW})") is None


def test_speaking_for_hidden_entries():
    def speak(paths, **n):
        vals = json.dumps({"/" + k: v for k, v in n.items()})
        return _pure(f"(function(v){{ var r = P.speak({json.dumps(paths)}, function(p){{ return v[p]; }});"
                     f" return r === undefined ? 'wait' : r; }})({vals})")
    both, three = ["/decisions", "/merge"], ["/issues", "/decisions", "/merge"]
    assert speak([]) == 0
    assert speak(both, decisions=2, merge=1) == 3                       # 이슈가 없으면 합
    assert speak(three, issues=4, decisions=2, merge=1) == 4            # 이슈가 안에 있으면 이슈 수
    assert speak(both, decisions=2, merge=None) is None                 # 하나라도 못 셌으면 「?」
    assert speak(three, issues=0, decisions=0, merge=None) is None
    assert speak(both, decisions=2) == "wait"                           # 모자란 합을 그리지 않는다


def test_gap_and_path():
    assert _pure("[P.gap(true, true), P.gap(true, false), P.gap(false, true), P.gap(false, false)]") == [5000, 30000, -1, -1]
    assert _pure("""[P.pathOf('/issues', ''), P.pathOf('/issues?view=list', ''), P.pathOf('/issues/3', ''), P.pathOf('/plan', ''),
                     P.pathOf(null, ''), P.pathOf('/constructor', ''), P.pathOf('/wd/c/a/merge', '/wd/c/a'), P.pathOf('/merge', '/wd/c/a')]""") == [
        "/issues", "/issues", "", "", "", "", "/merge", ""]


# ── 묻고 그리기 ───────────────────────────────────────────────────────────────

def test_first_answer_is_drawn_everywhere():
    r = _flow("await run(0); out.calls = calls; out.nav = all(nav); out.rail = all(drawer); out.sheet = sheet.map(seen);",
              setup="say = {at: 7, n: {'/issues': 14, '/decisions': 0, '/merge': null}};"
                    "sheet = [row(['/issues', 'sgi', '이슈']), row(['/plan', 'sgi', '일정'])];")
    assert r["calls"] == [["/menu-counts", NOW]]
    assert r["nav"] == {"이슈": "14|내 차례 14건", "결정": "", "지금": "", "머지 큐": "?|개수를 못 셌다", "검색": "", "메뉴": ""}
    assert r["rail"] == {"이슈": "14|내 차례 14건", "결정": "", "지금": "", "머지 큐": "?|개수를 못 셌다", "도구 모두": "", "일정": ""}
    assert r["sheet"] == ["14|내 차례 14건", ""]


def test_prefixed_console_asks_and_matches_under_its_prefix():
    r = _flow("await run(0); out.u = calls[0][0]; out.nav = all(nav); out.keys = Object.keys(store);",
              setup="window.WD_BASE = '/wd/c/a'; say = {at: 7, n: {'/merge': 2}};"
                    "nav = box([['/wd/c/a/merge', '', '머지 큐'], ['/merge', '', '남의 것']]);")
    assert r["u"] == "/wd/c/a/menu-counts"
    assert r["nav"] == {"머지 큐": "2|손댈 것 2건", "남의 것": ""}
    assert r["keys"] == ["wd.menucnt/wd/c/a"]


def test_zero_removes_and_missing_key_keeps_what_is_drawn():
    r = _flow("""await run(0); out.a = all(nav);
say = {at: 8, n: {'/decisions': 0}}; await run(5); out.b = all(nav);""",
              setup="say = {at: 7, n: {'/issues': 3, '/decisions': 1}};")
    assert (r["a"]["이슈"], r["a"]["결정"]) == ("3|내 차례 3건", "1|답할 결정 1건")
    assert (r["b"]["이슈"], r["b"]["결정"]) == ("3|내 차례 3건", "")


@pytest.mark.parametrize("bad", ["null", "502", "'<!doctype html><title>로그인</title>'"])
def test_first_ask_failing_with_nothing_held_is_a_question_mark_at_once(bad):
    r = _flow("await run(0); out.nav = all(nav);", setup=f"say = {bad};")
    assert {k: v[:1] for k, v in r["nav"].items()} == {"이슈": "?", "결정": "?", "지금": "", "머지 큐": "?", "검색": "", "메뉴": ""}


def test_failure_keeps_the_number_for_60s_then_question_mark_then_recovers():
    r = _flow("""await run(0); say = null;
await run(64); out.before = all(nav)['이슈'];            // 첫 실패는 5초째 — 60초째 실패는 65초
await run(1.5); out.after = all(nav)['이슈']; out.saved = JSON.parse(store['wd.menucnt']).n;
say = {at: 9, n: {'/issues': 4}}; await run(5); out.back = all(nav)['이슈'];
say = null; await run(6); out.again = all(nav)['이슈'];""", setup="say = {at: 7, n: {'/issues': 3}};")
    assert r["before"] == "3|내 차례 3건" and r["after"] == "?|개수를 못 셌다"
    assert r["saved"] == {"/issues": 3}                                  # 실패는 저장한 답을 건드리지 않는다
    assert r["back"] == "4|내 차례 4건" == r["again"]                     # 성공하면 첫 실패 때를 잊는다


def test_hanging_ask_counts_as_a_failure_after_10s():
    r = _flow("await run(9); out.a = all(nav)['이슈']; await run(2); out.b = all(nav)['이슈']; out.n = calls.length;", setup="say = 'hang';")
    assert r["a"] == "" and r["b"] == "?|개수를 못 셌다" and r["n"] == 2


def test_older_answer_loses_even_when_it_arrives_later():
    r = _flow("await run(0); say = {at: 6, n: {'/issues': 9}}; await run(5); out.nav = all(nav)['이슈']; out.n = calls.length;",
              setup="say = {at: 7, n: {'/issues': 3}};")
    assert r["n"] == 2 and r["nav"] == "3|내 차례 3건"


def test_saved_answer_is_drawn_before_the_reply_but_not_after_60s():
    def first(age):
        return _flow("out.nav = all(nav)['이슈']; out.n = calls.length;",
                     setup=f"say = 'hang'; store['wd.menucnt'] = JSON.stringify({{at: 5, t: {NOW} - {age}, n: {{'/issues': 3}}}});")
    assert first(59_000) == {"nav": "3|내 차례 3건", "n": 1}
    assert first(60_000) == {"nav": "", "n": 1}


def test_focus_visibility_and_return_decide_when_to_ask():
    r = _flow("""await run(0); await run(20); out.focused = calls.length;        // 0·5·10·15·20초
S.focus = false; fire('blur'); calls.length = 0; await run(61); out.away = calls.length;
S.vis = 'hidden'; fire('visibilitychange'); calls.length = 0; M.ask(true); fire('focus'); await run(300); out.hidden = calls.length;
S.vis = 'visible'; S.focus = true; fire('visibilitychange'); fire('focus'); out.back = calls.length;
await run(1); calls.length = 0; fire('pagehide', {persisted: true}); fire('pageshow', {persisted: true}); out.bf = calls.length;
fire('pageshow', {persisted: false}); out.bf2 = calls.length;""", setup="say = {at: 7, n: {'/issues': 3}};")
    assert r == {"focused": 5, "away": 2, "hidden": 0, "back": 1, "bf": 1, "bf2": 1}


def test_window_loaded_hidden_waits_until_seen():
    r = _flow("await run(60); out.a = calls.length; S.vis = 'visible'; fire('visibilitychange'); out.b = calls.length;", setup="S.vis = 'hidden';")
    assert r == {"a": 0, "b": 1}


def test_cut_off_ask_is_not_a_failure():
    """가려지며 끊긴 묻기를 실패로 세면 폰을 켤 때마다 「?」가 번쩍인다."""
    r = _flow("""say = 'hang'; S.vis = 'hidden'; fire('visibilitychange'); await run(600);
S.vis = 'visible'; fire('visibilitychange'); out.a = all(nav)['이슈'];
say = {at: 9, n: {'/issues': 1}}; await run(11); out.b = all(nav)['이슈'];""",
              setup=f"say = 'hang'; store['wd.menucnt'] = JSON.stringify({{at: 5, t: {NOW}, n: {{'/issues': 3}}}});")
    assert r == {"a": "3|내 차례 3건", "b": "1|내 차례 1건"}


def test_answer_saved_in_this_window_asks_right_away_even_mid_flight():
    r = _flow("""await run(2); calls.length = 0; M.ask(true); M.ask(true); out.sync = calls.length;
say = {at: 8, n: {'/decisions': 1}}; await run(0); out.n = calls.map(function(c){ return c[1] - T; }); out.nav = all(nav)['결정'];""",
              setup="say = {at: 7, n: {'/decisions': 2}};")
    assert r["sync"] == 1 and r["n"] == [0, 0]                           # 묻는 중이면 끝나고 한 번 더
    assert r["nav"] == "1|답할 결정 1건"


def test_pend_done_asks_and_question_card_answers_ask():
    done = str(ui.FRESH_JS).split("F.pendDone=function(did){", 1)[1].split("\n  };", 1)[0]
    assert "if(window.wdMenuCnt)window.wdMenuCnt.ask(true);" in done
    run = str(ui.SESSIONCHAT_JS).split("function run(name, data, b, done){", 1)[1].split("\n  }\n", 1)[0]
    assert "(name === 'card' || name === 'kill-answer') && window.wdMenuCnt) window.wdMenuCnt.ask(true);" in run


def test_hidden_time_is_not_failing_time():
    """한 번 실패한 뒤 가려져 있던 시간은 「60초 이어 실패」에 안 든다. 이미 선 「?」는 돌아와 또 실패해도 옛 수로 안 돌아간다."""
    hide = "S.vis = 'hidden'; fire('visibilitychange'); await run(600); S.vis = 'visible'; fire('visibilitychange'); await run(0);"
    r = _flow("await run(0); say = null; await run(5);" + hide + "out.back = all(nav)['이슈']; await run(30); out.mid = all(nav)['이슈'];"
              "await run(35); out.unk = all(nav)['이슈'];" + hide + "out.kept = all(nav)['이슈'];"
              "say = {at: 9, n: {'/issues': 4}}; await run(5); out.ok = all(nav)['이슈'];",
              setup="say = {at: 5, n: {'/issues': 3}};")
    assert r["back"] == r["mid"] and r["back"].endswith("건")
    assert r["unk"] == r["kept"] == "?|개수를 못 셌다"
    assert r["ok"] == "4|내 차례 4건"


def test_folded_tools_and_menu_speak_for_hidden_entries():
    setup = """nav = box([['/', '', '지금'], ['/plan', '', '일정'], [null, 'nmenu', '메뉴']]);
drawer = box([['/', 'ditem', '지금'], ['/plan', 'ditem', '일정'], [null, 'dtools', '도구 모두'],
              ['/issues', 'ditem sub tfold%s', '이슈'], ['/decisions', 'ditem sub tfold', '결정'], ['/merge', 'ditem sub tfold', '머지 큐']]);
say = {at: 7, n: {'/issues': 4, '/decisions': 2, '/merge': 1}};"""
    body = "await run(0); out.menu = all(nav)['메뉴']; out.rail = all(drawer);"
    r = _flow(body, setup=setup % "")
    assert r["menu"] == "4|4건" == r["rail"]["도구 모두"]
    assert (r["rail"]["이슈"], r["rail"]["결정"]) == ("4|내 차례 4건", "2|답할 결정 2건")
    # 이슈 화면을 보고 있으면 그 줄은 닫혀도 남는다 — 나머지의 합을 말한다
    assert _flow(body, setup=setup % " on")["rail"]["도구 모두"] == "3|3건"
    r = _flow("await run(0); say = {at: 8, n: {'/merge': null}}; await run(5);" + body[len("await run(0);"):], setup=setup % " on")
    assert r["rail"]["도구 모두"] == "?|개수를 못 셌다"


def test_default_menu_work_tab_shows_the_issue_number():
    r = _flow("await run(0); out.nav = all(nav);",
              setup="say = {at: 7, n: {'/issues': 3, '/decisions': 2, '/merge': 1}};"
                    "nav = box([['/', '', '지금'], ['/issues', 'on', '작업'], ['/docs', '', '기록']]);")
    assert r["nav"] == {"지금": "", "작업": "3|내 차례 3건", "기록": ""}
    # 기본 메뉴의 「작업」 탭은 이슈 화면으로 간다(결정 9)
    assert dict((lb, p) for p, lb, _i in ui.NAV)["작업"] == ui.group_root("/issues") == "/issues"


def test_unchanged_number_is_not_redrawn():
    r = _flow("await run(0); var m = nav.children[0].children[0]; say = {at: 8, n: {'/issues': 3}}; await run(5); out.same = nav.children[0].children[0] === m;",
              setup="say = {at: 7, n: {'/issues': 3}};")
    assert r["same"] is True


def test_tooltip_text_only_on_the_folded_rail():
    r = _flow("""await run(0); var d = drawer.children; out.open = M.tip(d[1]); html.className = 'mine navfold';
out.tips = [M.tip(d[0]), M.tip(d[1]), M.tip(d[2]), M.tip(d[3]), M.tip(d[4])];""", setup="say = {at: 7, n: {'/issues': 0, '/decisions': 3, '/merge': null}};")
    assert r["open"] == ""
    assert r["tips"] == ["", " · 답할 결정 3건", "", " · 개수를 못 셌다", ""]
    assert "data-tip" not in re.sub(r"/\*.*?\*/", "", str(ui.MENUCNT_JS), flags=re.S)          # 달면 keyName 이 이름으로 읽는다


# ── 셸에 실리는 자리 ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("keys_on", [True, False])
@pytest.mark.parametrize("mine", [(), ("/issues", "/decisions")])
def test_script_follows_the_drawer_and_html_has_no_number(monkeypatch, keys_on, mine):
    """태그는 드로어 바로 뒤다 — 단축키를 껐어도, 내 메뉴를 골랐어도. 크롬 없는 쪽(패널)에는 드로어가 없어 안 실린다."""
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    monkeypatch.setattr(ui, "hotkeys_on", lambda: keys_on)
    ui.set_mine(mine)
    tag = f'<script src="{ui.addr(ui.MENUCNT_JS_URL)}"></script>'
    html = ui.page("이슈", "<p>x</p>", active="/issues")
    assert html.count(tag) == 1 and "</aside>" + tag in html
    assert 'class="mcnt' not in html and "menu-counts" not in html
    assert tag not in ui.page("이슈", "<p>x</p>", active="/issues", chrome=False)
    assert ui.drawer("").endswith(tag)


def test_no_live_region_and_no_motion():
    js = re.sub(r"/\*.*?\*/", "", str(ui.MENUCNT_JS), flags=re.S)
    assert "aria-live" not in js and "role" not in js and "animate" not in js
    for css in (ui.CSS, ui.TEAM_CSS):
        for m in re.finditer(r"[^{}]*\.mcnt[^{}]*\{([^}]*)\}", css):
            assert "transition" not in m.group(1) and "animation" not in m.group(1), m.group(0)


# ── 진짜 브라우저 ─────────────────────────────────────────────────────────────

PW = os.environ.get("PLAYWRIGHT_MODULE") or os.path.expanduser("~/git/EdgeSquare/tests/e2e/node_modules/playwright")
needs_browser = pytest.mark.skipif(not (os.path.isdir(PW) and shutil.which("node")), reason="Playwright·node 없음")

_LIVE = r"""
import { chromium } from '__PW__';
import fs from 'fs';
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), ORIGIN = 'https://wd.test', out = {};
let N = { '/issues': 3, '/decisions': 14, '/merge': 128 }, at = 1;
const b = await chromium.launch();
async function open(name, opts){
  const ctx = await b.newContext(opts);
  await ctx.route('**/*', (route) => { const u = new URL(route.request().url());
    if (u.pathname === '/menu-counts') return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ at: ++at, n: N }) });
    if (u.pathname === '/inbox') return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', body: P[name] });
    return route.fulfill({ status: 200, contentType: 'text/html', body: '<p>x</p>' }); });
  const page = await ctx.newPage(); await page.goto(ORIGIN + '/inbox');
  await page.waitForSelector('.mcnt', { state: 'attached' });
  return { ctx, page };
}
/* 숫자 칸 하나 — 글, 자리, 아이콘을 가린 비율, 자르는 상자 밖으로 나간 폭 */
const look = (page, sel) => page.$$eval(sel, (els) => els.map((el) => {
  const m = el.querySelector(':scope > .mcnt'), vis = m && getComputedStyle(m).display !== 'none' && m.getBoundingClientRect().width > 0;
  if (!vis) return { href: el.getAttribute('href') || el.className, t: '' };
  const r = m.getBoundingClientRect(), c = el.getBoundingClientRect(), i = el.querySelector('.msr').getBoundingClientRect();
  const clip = (el.closest('aside.drawer') || el).getBoundingClientRect(), cs = getComputedStyle(m);
  const ov = Math.max(0, Math.min(r.right, i.right) - Math.max(r.left, i.left)) * Math.max(0, Math.min(r.bottom, i.bottom) - Math.max(r.top, i.top));
  return { href: el.getAttribute('href') || el.className, t: m.firstChild.textContent, w: r.width, h: r.height, right: c.right - r.right, dx: r.left - (i.left + i.width / 2),
           cut: Math.max(0, r.right - clip.right, clip.left - r.left, clip.top - r.top), over: ov / (i.width * i.height), bg: cs.backgroundColor, pe: cs.pointerEvents };
}));
const PHONE = { viewport: { width: 360, height: 780 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 };
try {
  { const { ctx, page } = await open('mine', PHONE);
    out.tabs = await look(page, 'body > nav > *');
    await page.tap('body > nav .nmenu'); await page.waitForFunction(() => document.querySelector('.sheet.on') && !document.querySelector('.sheet').getAnimations().length);
    out.sheet = (await look(page, '.sheet a.sgi')).filter((x) => x.t);
    out.sheetOther = await page.$$eval('.sheet a:not(.sgi):not(.sli) .mcnt', (x) => x.length);
    N = { '/issues': 3, '/decisions': 1, '/merge': 2 };
    await page.evaluate(() => wdMenuCnt.ask(true)); await page.waitForFunction(() => document.querySelector('.sheet a.sgi > .mcnt').firstChild.textContent === '2');
    out.sheetLater = (await look(page, '.sheet a.sgi')).filter((x) => x.t).map((x) => x.t);
    await ctx.close(); }
  N = { '/issues': 3, '/decisions': 14, '/merge': 128 };
  { const { ctx, page } = await open('mine', { viewport: { width: 1280, height: 800 } });
    out.rail = await look(page, 'aside.drawer > a.ditem:not(.tfold), aside.drawer > .dtools');
    await page.click('.dfold'); out.fold = await look(page, 'aside.drawer > a.ditem:not(.tfold), aside.drawer > .dtools');
    await page.hover('aside.drawer a[href="/decisions"]'); out.tip = await page.$eval('.tipbox', (x) => x.hidden ? '' : x.textContent);
    out.name = await page.evaluate(() => window._keyActs.keyName(document.querySelector('aside.drawer a[href="/decisions"]'), true));
    out.aria = await page.locator('aside.drawer a[href="/decisions"]').ariaSnapshot();
    await ctx.close(); }
  { const { ctx, page } = await open('tools', { viewport: { width: 1280, height: 800 } });
    const t = async () => (await look(page, '.dtools'))[0]; out.tools = [await t()];
    await page.click('.dtools'); out.tools.push(await t());
    await page.click('.dfold'); out.tools.push(await t()); await ctx.close(); }
  { const { ctx, page } = await open('personal', { viewport: { width: 1000, height: 800 } });
    out.wide = await look(page, 'body > nav > a'); await ctx.close(); }
  { const { ctx, page } = await open('nokeys', { viewport: { width: 1280, height: 800 } });
    out.nokeys = (await look(page, 'aside.drawer > a.ditem')).filter((x) => x.t); await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(config, "BASE_PATH", "")
        for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
            mp.setattr(ui, name, getattr(ui, name))
        mp.setattr(ui, "hotkeys_on", lambda: True)
        ui.set_mine(())
        pages = {"personal": ui.page("인박스", "<p>x</p>", active="/issues")}
        ui.set_mine(("/issues", "/decisions", "/", "/infra", "/merge"))         # 머지 큐는 다섯째 — 폰에서는 「메뉴」 안
        pages["mine"] = ui.page("인박스", "<p>x</p>", active="/issues")
        ui.set_mine(("/", "/issues"))
        pages["tools"] = ui.page("인박스", "<p>x</p>", active="/inbox")            # 결정·머지 큐는 「도구 모두」 안
        mp.setattr(ui, "hotkeys_on", lambda: False)
        ui.set_mine(("/issues", "/decisions", "/", "/infra", "/merge"))
        pages["nokeys"] = ui.page("인박스", "<p>x</p>", active="/inbox")
        pages = {k: inline_assets(v) for k, v in pages.items()}
    finally:
        mp.undo()
    d = tmp_path_factory.mktemp("menucnt")
    (d / "pages.json").write_text(json.dumps(pages), encoding="utf-8")
    (d / "run.mjs").write_text(_LIVE.replace("__PW__", os.path.join(PW, "index.mjs")), encoding="utf-8")
    p = subprocess.run(["node", str(d / "run.mjs"), str(d / "pages.json")], capture_output=True, text=True, timeout=180)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _by(rows):
    return {x["href"]: x for x in rows}


@needs_browser
def test_phone_tabs_and_sheet_in_a_browser(live):
    tabs = _by(live["tabs"])
    assert (tabs["/issues"]["t"], tabs["/decisions"]["t"], tabs["nmenu"]["t"]) == ("3", "14", "99+")
    for x in live["tabs"]:
        if x["t"]:
            assert x["cut"] == 0 and x["h"] == 16 and x["over"] < 0.3 and x["pe"] == "none", x
    assert [(x["href"], x["t"]) for x in live["sheet"]] == [("/merge", "99+")]
    assert live["sheetOther"] == 0                                        # 「최근」 칩·대화 줄에는 없다
    assert live["sheetLater"] == ["2"]                                    # 시트를 연 채 바뀐다


@needs_browser
def test_rail_in_a_browser(live):
    rail, fold = _by(live["rail"]), _by(live["fold"])
    assert {k: v["t"] for k, v in rail.items() if v["t"]} == {"/issues": "3", "/decisions": "14", "/merge": "99+"} == {
        k: v["t"] for k, v in fold.items() if v["t"]}
    assert len({round(rail[p]["right"], 1) for p in ("/issues", "/decisions", "/merge")}) == 1      # 세로로 줄이 맞는다
    assert rail["/issues"]["bg"] != rail["/decisions"]["bg"]              # 켜진 줄은 뒤집는다
    for p in ("/issues", "/decisions", "/merge"):
        assert fold[p]["cut"] == 0 and round(fold[p]["right"], 1) == -4 and fold[p]["over"] < 0.2, fold[p]
    assert live["tip"].startswith("결정 · 답할 결정 14건") and live["name"] == "결정"
    assert "결정 답할 결정 14건" in live["aria"]


@needs_browser
def test_closed_tools_speak_and_open_tools_do_not(live):
    shut, opened, fold = live["tools"]
    assert (shut["t"], opened["t"], fold["t"]) == ("99+", "", "99+")                # 14 + 128. 접힌 레일은 펼침 기억과 상관없이 닫힌 꼴이다
    assert fold["cut"] == 0 and round(fold["right"], 1) == -4


@needs_browser
def test_wide_tabs_keep_the_number_beside_the_icon_and_no_keys_still_count(live):
    work = _by(live["wide"])["/issues"]
    assert work["t"] == "3" and 0 < work["dx"] < 20
    assert [x["t"] for x in live["nokeys"]] == ["3", "14", "99+"]
