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
  e.classList = {contains: function(c){ return (' ' + e.className + ' ').indexOf(' ' + c + ' ') >= 0; },
    toggle: function(c, on){ var has = this.contains(c); if (on && !has) e.className = (e.className + ' ' + c).trim(); if (!on && has) e.className = e.className.split(' ').filter(function(x){ return x !== c; }).join(' '); }};
  e.getAttribute = function(k){ return k === 'href' ? (href || null) : k in e.attrs ? e.attrs[k] : null; };
  e.setAttribute = function(k, v){ e.attrs[k] = String(v); };
  e.appendChild = function(c){ e.children.push(c); return c; };
  e.removeChild = function(c){ e.children.splice(e.children.indexOf(c), 1); return c; };
  return e;
}
function row(x){ return El(x[1], x[0], x[2]); }
function box(rows){ var b = El(); b.children = rows.map(row); return b; }
var html = El(), nav = null, drawer = null, sheet = [];
var document = {documentElement: html, body: El(), readyState: 'complete', createElement: function(){ return El(); }, getElementById: function(i){ return i === 'pc' && window.onTalk ? El() : null; },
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


def test_parse_takes_the_problem_count_and_drops_bad_shapes():
    """답의 `b`({경로: 문제 수}, 작업 1·#20145 판 3) — 1 이상의 정수만, 하나도 없으면 키째 뺀다(옛 답·옛 저장값과 같은 꼴)."""
    ok = '{"at": 1, "n": {"/issues": 3}, "b": {"/issues": 1, "/other": 4}}'
    assert _pure(f"P.parse({json.dumps(ok)})") == {"at": 1, "n": {"/issues": 3}, "b": {"/issues": 1}}
    for bad in ('"b": 1', '"b": null', '"b": []', '"b": {"/issues": "1"}', '"b": {"/issues": 0}', '"b": {"/issues": -1}',
                '"b": {"/issues": 1.5}', '"b": {}'):
        got = _pure("P.parse(" + json.dumps('{"at": 1, "n": {"/issues": 3}, ' + bad + "}") + ")")
        assert got == {"at": 1, "n": {"/issues": 3}}, bad
    raw = json.dumps({"at": 1, "t": NOW, "n": {"/issues": 3}, "b": {"/issues": 2}})
    assert _pure(f"P.saved({json.dumps(raw)}, {NOW})")["b"] == {"/issues": 2}
    old = json.dumps({"at": 1, "t": NOW, "n": {"/issues": 3}})                          # b 가 없던 때 저장한 값
    assert _pure(f"P.saved({json.dumps(old)}, {NOW})") == {"at": 1, "t": NOW, "n": {"/issues": 3}}


def test_parse_takes_the_scope_fields_and_drops_bad_shapes():
    """판 4 작업 3 의 칸 — `by`(경로 → {범위: 수} | null), `s`(기억한 범위 키, 전체면 null), `bby`(경로 → {범위: 문제 수}), `halt`(선 줄 키).
    없거나 꼴이 틀린 칸은 키째 빠진다 — 옛 답·옛 저장값과 같은 꼴. 「안 정함」 키는 빈 글이라 `s: ""` 도 산다."""
    ok = {"at": 1, "n": {"/issues": 3, "/decisions": 2, "/merge": None},
          "by": {"/issues": {"aa": 2, "": 1}, "/decisions": {"bb": 2, "x": -1, "y": "2"}, "/merge": None, "/other": {"aa": 1}},
          "s": "aa", "bby": {"/issues": {"aa": 1, "bb": 0}, "/other": {"aa": 1}}, "halt": ["edge", 3, "claude"]}
    assert _pure(f"P.parse({json.dumps(json.dumps(ok))})") == {
        "at": 1, "n": {"/issues": 3, "/decisions": 2, "/merge": None},
        "by": {"/issues": {"aa": 2, "": 1}, "/decisions": {"bb": 2}, "/merge": None}, "s": "aa", "bby": {"/issues": {"aa": 1}},
        "halt": ["edge", "claude"]}
    assert _pure("P.parse(" + json.dumps(json.dumps({"at": 1, "n": {}, "s": ""})) + ")") == {"at": 1, "n": {}, "s": ""}
    for bad in ({"s": None}, {"s": 3}, {"by": 1}, {"by": []}, {"bby": {}}, {"bby": {"/issues": {"aa": 0}}}, {"halt": None}, {"halt": "edge"}):
        assert _pure("P.parse(" + json.dumps(json.dumps({"at": 1, "n": {}, **bad})) + ")") == {"at": 1, "n": {}}, bad
    raw = json.dumps({**ok, "t": NOW})
    got = _pure(f"P.saved({json.dumps(raw)}, {NOW})")
    assert (got["s"], got["halt"], got["bby"], got["by"]["/issues"]) == ("aa", ["edge", "claude"], {"/issues": {"aa": 1}}, {"aa": 2, "": 1})


def test_merge_carries_the_scope_fields():
    """`by`·`bby` 는 그 칸의 수를 따라가고(`b` 처럼), `halt` 는 답 하나의 값이라 새 답에 있으면 새 답, 없으면(머지 칸을 못 셌다) 든 것이다.
    `s` 는 늘 새 답의 것이다 — 서버는 답마다 싣고 전체면 null(parse 가 뺀다)이라, 든 값을 두면 전체로 바꾼 창이 옛 범위를 그린다."""
    held = f'{{at: 10, t: {NOW}, n: {{"/issues": 3, "/merge": 1}}, by: {{"/issues": {{"aa": 3}}, "/merge": {{"edge": 1}}}}, s: "aa", halt: ["edge"], bby: {{"/issues": {{"aa": 1}}}}}}'
    got = _pure(f'P.merge({held}, {{at: 11, n: {{"/issues": 2}}, by: {{"/issues": {{"bb": 2}}}}, s: "", halt: []}}, {NOW + 1000})')
    assert got == {"at": 11, "t": NOW + 1000, "n": {"/issues": 2, "/merge": 1}, "by": {"/issues": {"bb": 2}, "/merge": {"edge": 1}},
                   "s": "", "halt": []}
    got = _pure(f'P.merge({held}, {{at: 11, n: {{"/merge": 0}}}}, {NOW + 1000})')
    assert (got["halt"], got["bby"], got["by"]) == (["edge"], {"/issues": {"aa": 1}}, {"/issues": {"aa": 3}}) and "s" not in got
    # 전체로 돌아간 답(`s` 가 null 이라 parse 가 뺐다)이 와도 든 범위가 남지 않는다
    got = _pure(f'P.merge({held}, P.parse(\'{{"at": 11, "n": {{"/issues": 3}}, "s": null}}\'), {NOW + 1000})')
    assert "s" not in got and got["n"]["/issues"] == 3
    # 든 값이 이기는 때(서버 시각이 늦은 든 값)는 든 값 통째다
    assert _pure(f'P.merge({held}, {{at: 9, n: {{"/issues": 8}}, s: "bb"}}, {NOW + 1000})')["s"] == "aa"


def test_shown_number_follows_the_remembered_scope():
    """배지 — 기억한 범위(`s`)가 없으면 `n`, 있으면 `by[경로][s]`(없으면 0). 못 셈(null)은 그대로 「?」이고 문제 표지도 그 범위 몫이다."""
    held = ('{at: 1, t: 0, n: {"/issues": 5, "/decisions": 2, "/merge": null}, by: {"/issues": {"aa": 3, "bb": 2}, "/decisions": {"bb": 2}, '
            '"/merge": null}, s: "aa", bby: {"/issues": {"bb": 1}}}')
    assert _pure(f"[P.shown({held}, null, '/issues'), P.shown({held}, null, '/decisions'), P.shown({held}, null, '/merge')]") == [3, 0, None]
    assert _pure(f"(function(h){{ delete h.s; return P.shown(h, null, '/issues'); }})({held})") == 5
    assert _pure(f"[P.badOf({held}, '/issues'), P.badOf(Object.assign({held}, {{s: 'bb'}}), '/issues')]") == [0, 1]
    assert _pure("P.badOf({at: 1, n: {'/issues': 3}, b: {'/issues': 2}}, '/issues')") == 2          # 전체면 `b`
    assert _pure(f"P.shown(Object.assign({held}, {{s: ''}}), null, '/issues')") == 0                # 「안 정함」 범위
    # 범위를 골랐는데 그 칸의 `by` 가 없다(꼴이 틀려 parse 가 뺐다) — 전체 수를 범위 몫으로 그리지 않고 그린 것을 둔다(작업 3 리뷰 Minor 3)
    assert _pure(f"(function(h){{ delete h.by['/issues']; return P.shown(h, null, '/issues') === undefined; }})({held})") is True


def test_todos_number_ignores_the_scope():
    """할 일 화면은 보는 저장소를 따르지 않는다(이슈 #20787) — 범위를 골라도 화면과 같은 전체 수고, 다른 칸은 그 범위 몫이다."""
    held = '{at:1,t:1,s:"edge",n:{"/todos":14,"/issues":5},by:{"/todos":{edge:4,none:10},"/issues":{edge:2,none:3}}}'
    assert _pure(f"[P.shown({held}, null, '/todos'), P.shown({held}, null, '/issues')]") == [14, 2]


def test_other_count_is_issues_and_decisions_outside_the_scope():
    """「다른 저장소 n」(판단 64) — 이슈·결정 두 칸의 `n - by[경로][s]` 합. 전체면 0, 못 센 칸이 있으면 null, 아직 모르면 undefined."""
    held = ('{at: 1, t: 0, n: {"/issues": 5, "/decisions": 3, "/merge": 4}, by: {"/issues": {"aa": 3, "bb": 2}, "/decisions": {"bb": 2, "aa": 1}, '
            '"/merge": {"aa": 4}}, s: "aa"}')
    assert _pure(f"P.other({held})") == 4
    assert _pure(f"(function(h){{ delete h.s; return P.other(h); }})({held})") == 0
    assert _pure(f"P.other(Object.assign({held}, {{n: {{'/issues': null, '/decisions': 3}}}}))") is None
    assert _pure(f"P.other(Object.assign({held}, {{n: {{'/issues': 5}}}})) === undefined") is True
    assert _pure("P.other(null) === undefined") is True
    assert _pure(f"(function(h){{ delete h.by['/decisions']; return P.other(h) === undefined; }})({held})") is True   # 범위 몫을 모른다


def test_scoped_answer_draws_the_scope_share():
    say = ("say = {at: 7, n: {'/issues': 5, '/decisions': 2, '/merge': 1}, b: {'/issues': 2}, "
           "by: {'/issues': {'aa': 3, 'bb': 2}, '/decisions': {'bb': 2}, '/merge': {'edge': 1}}, bby: {'/issues': {'bb': 2}}, s: 'aa', halt: ['edge']};")
    r = _flow("await run(0); out.nav = all(nav); out.saved = JSON.parse(store['wd.menucnt']);", setup=say)
    assert r["nav"]["이슈"] == "3|내 차례 3건" and r["nav"]["결정"] == "" and r["nav"]["머지 큐"] == ""
    assert r["saved"]["s"] == "aa" and r["saved"]["halt"] == ["edge"]


def test_label_carries_the_problem_mark_only_on_a_counted_number():
    got = _pure("[P.label(1, '내 차례', 1), P.label(14, '내 차례', 2), P.label(1, '내 차례', 0), P.label(1, '내 차례'), "
                "P.label(0, '내 차례', 1), P.label(null, '내 차례', 1), P.label(128, '', 3)]")
    assert got[0] == {"t": "1", "say": "내 차례 1건 · 문제 1", "cls": "mcnt bad", "bad": 1}
    assert got[1] == {"t": "14", "say": "내 차례 14건 · 문제 2", "cls": "mcnt w2 bad", "bad": 2}
    assert got[2] == got[3] == {"t": "1", "say": "내 차례 1건", "cls": "mcnt"}            # 문제 0 이면 지금 꼴 그대로
    assert got[4] is None                                                              # 0 이면 수도 표지도 안 그린다
    assert got[5] == {"t": "?", "say": "개수를 못 셌다", "cls": "mcnt unk"}               # 못 센 칸에는 안 단다
    assert (got[6]["t"], got[6]["say"]) == ("99+", "128건 · 문제 3")


def test_merge_keeps_the_problem_count_with_its_number():
    held = f'{{at: 10, t: {NOW}, n: {{"/issues": 3, "/merge": 1}}, b: {{"/issues": 2}}}}'
    # 새 답이 수를 주면 문제 수도 그 답을 따른다 — b 가 없으면 문제가 풀린 것이다
    assert _pure(f'P.merge({held}, {{at: 11, n: {{"/issues": 3}}}}, {NOW + 1000})') == {
        "at": 11, "t": NOW + 1000, "n": {"/issues": 3, "/merge": 1}}
    assert _pure(f'P.merge({held}, {{at: 11, n: {{"/issues": 5}}, b: {{"/issues": 1}}}}, {NOW + 1000})')["b"] == {"/issues": 1}
    # 새 답에 그 칸이 없으면 든 것을 둔다
    assert _pure(f'P.merge({held}, {{at: 11, n: {{"/merge": 0}}}}, {NOW + 1000})')["b"] == {"/issues": 2}
    assert _pure(f'P.merge(null, {{at: 11, n: {{"/issues": 5}}, b: {{"/issues": 1}}}}, {NOW})')["b"] == {"/issues": 1}


def test_speaking_for_hidden_entries_carries_the_problem_mark():
    def bad(paths, **b):
        return _pure(f"P.speakBad({json.dumps(paths)}, function(p){{ return ({json.dumps({'/' + k: v for k, v in b.items()})})[p]; }})")
    assert bad(["/issues", "/merge"], issues=2) == 2
    assert bad(["/issues", "/merge"]) == 0
    assert bad([]) == 0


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
    assert speak(both, decisions=2, merge=1) == 3
    assert speak(three, issues=4, decisions=2, merge=1) == 7            # 세 칸은 겹치지 않는다(이슈 #20141)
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


_SLOTS = """function doc(solo, rows){ var h = El(), n = rows ? box(rows) : null; h.hasAttribute = function(k){ return k === 'data-wd-solo' && solo; };
  return {documentElement: h, nav: n, chips: [], querySelector: function(q){ return q.indexOf('nav') >= 0 ? n : null; }, querySelectorAll: function(){ return this.chips; }}; }
var slots = [], whole = document.querySelectorAll;
document.querySelectorAll = function(q){ return q === '#desk-app iframe' ? slots : whole(q); };
"""


def test_solo_shell_draws_the_bar_inside_every_living_slot():
    """칸 하나 꼴 셸(이슈 #20445 판 2)은 하단 탭 줄이 칸 문서에 있다 — 숫자 엔진은 셸에만 있으므로 셸이 칸마다 그린다. 못 읽는 칸(연결 오류
    쪽)이 끼어도 나머지를 그린다. 서브탭 줄의 「기술지원」 칩도 같다."""
    setup = _SLOTS + """nav = null; window.wdDesk = {solo: true}; var a = doc(true, TABS), b = doc(true, TABS); a.chips = [row(['/field', 'chip', '기술지원'])];
slots = [{contentDocument: a}, {get contentDocument(){ throw new Error('다른 출처'); }}, {contentDocument: null}, {contentDocument: b}];
say = {at: 7, n: {'/issues': 14, '/decisions': 2, '/field': 1}};"""
    r = _flow("await run(0); out.a = all(a.nav); out.b = all(b.nav); out.chip = seen(a.chips[0]); out.rail = all(drawer);"
              "say = {at: 8, n: {'/issues': 13}}; await run(5); out.again = all(b.nav)['이슈'];", setup=setup)
    assert r["a"] == r["b"] == {"이슈": "14|내 차례 14건", "결정": "2|답할 결정 2건", "지금": "", "머지 큐": "", "검색": "", "메뉴": ""}
    assert r["chip"] == "1|손댈 창 1건" and r["rail"]["이슈"] == "14|내 차례 14건"
    assert r["again"] == "13|내 차례 13건"


def test_slot_that_lands_later_is_drawn_when_it_asks():
    """뒤에 실린 칸은 묻기를 기다리지 않는다 — 칸 문서가 `paint` 를 부르면(`web/slot.js`) 든 값을 바로 받는다."""
    r = _flow("await run(0); slots = [{contentDocument: a}]; M.paint(); out.a = all(a.nav)['이슈']; out.calls = calls.length;",
              setup=_SLOTS + "nav = null; window.wdDesk = {solo: true}; var a = doc(true, TABS); say = {at: 7, n: {'/issues': 14}};")
    assert (r["a"], r["calls"]) == ("14|내 차례 14건", 1)


def test_tabbed_shell_leaves_its_slots_alone():
    r = _flow("await run(0); out.a = seen(a.chips[0]);",
              setup=_SLOTS + "window.wdDesk = {solo: false}; var a = doc(false); a.chips = [row(['/field', 'chip', '기술지원'])];"
                    "slots = [{contentDocument: a}]; say = {at: 7, n: {'/field': 1}};")
    assert r["a"] == ""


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
    assert r["menu"] == "7|7건" == r["rail"]["도구 모두"]
    assert (r["rail"]["이슈"], r["rail"]["결정"]) == ("4|내 차례 4건", "2|답할 결정 2건")
    # 이슈 화면을 보고 있으면 그 줄은 닫혀도 남는다 — 나머지의 합을 말한다
    assert _flow(body, setup=setup % " on")["rail"]["도구 모두"] == "3|3건"
    r = _flow("await run(0); say = {at: 8, n: {'/merge': null}}; await run(5);" + body[len("await run(0);"):], setup=setup % " on")
    assert r["rail"]["도구 모두"] == "?|개수를 못 셌다"


def test_default_menu_work_tab_speaks_for_its_hidden_cells():
    r = _flow("await run(0); out.nav = all(nav);",
              setup="say = {at: 7, n: {'/issues': 3, '/decisions': 2, '/merge': 1}};"
                    "nav = box([['/', '', '지금'], ['/issues', 'on', '업무'], ['/docs', '', '기록']]);")
    assert r["nav"] == {"지금": "", "업무": "6|6건", "기록": ""}
    # 기본 메뉴의 「업무」 탭은 이슈 화면으로 간다(결정 9)
    assert dict((lb, p) for p, lb, _i in ui.NAV)["업무"] == ui.group_root("/issues") == "/issues"


def test_issue_cell_shows_the_problem_mark_and_zero_is_the_old_look():
    setup = "say = {at: 7, n: {'/issues': 1, '/decisions': 2}, b: {'/issues': 1}};"
    r = _flow("""await run(0); out.nav = all(nav); out.rail = all(drawer);
var m = nav.children[0].children.filter(function(c){ return c.classList.contains('mcnt'); })[0];
out.cls = m.className; out.icon = m.children.slice(2).map(function(c){ return [c.className, c.textContent, c.attrs['aria-hidden']]; });
var d = drawer.children[1].children[0]; out.deccls = d.className; out.decKids = d.children.length;""", setup=setup)
    assert r["nav"]["이슈"] == r["rail"]["이슈"] == "1|내 차례 1건 · 문제 1"
    assert r["nav"]["결정"] == "2|답할 결정 2건"                                  # 문제 표지는 이슈 칸에만
    assert r["cls"] == "mcnt bad" and r["icon"] == [["msr msr--fill", "warning", "true"]]
    assert (r["deccls"], r["decKids"]) == ("mcnt", 2)
    # 문제 0 이면 지금 꼴 그대로 — 경고 글자가 없다
    r = _flow("await run(0); var m = nav.children[0].children[0]; out.cls = m.className; out.kids = m.children.length; out.nav = all(nav);",
              setup="say = {at: 7, n: {'/issues': 1}};")
    assert (r["cls"], r["kids"], r["nav"]["이슈"]) == ("mcnt", 2, "1|내 차례 1건")
    # 문제가 풀리면 표지만 떨어지고 수는 그대로다
    r = _flow("await run(0); say = {at: 8, n: {'/issues': 1}}; await run(5); out.nav = all(nav);", setup=setup)
    assert r["nav"]["이슈"] == "1|내 차례 1건"


def test_old_saved_value_without_problem_count_still_draws():
    raw = json.dumps({"at": 7, "t": NOW, "n": {"/issues": 4}})
    r = _flow("out.first = all(nav)['이슈']; await run(0); out.saved = JSON.parse(store['wd.menucnt']);",
              setup=f"store['wd.menucnt'] = {json.dumps(raw)}; say = 'hang';")
    assert r["first"] == "4|내 차례 4건"
    r = _flow("out.first = all(nav)['이슈']; await run(0); out.saved = JSON.parse(store['wd.menucnt']);",
              setup=f"store['wd.menucnt'] = {json.dumps(raw)}; say = {{at: 8, n: {{'/issues': 4}}, b: {{'/issues': 1}}}};")
    assert r["first"] == "4|내 차례 4건" and r["saved"]["b"] == {"/issues": 1}


def test_problem_mark_follows_the_speaker_for_hidden_cells():
    # 닫힌 「도구 모두」·「메뉴」: 든 칸 가운데 이슈 칸이 문제면 같은 표지(8.2 끝 줄)
    setup = """nav = box([['/', '', '지금'], ['/plan', '', '일정'], [null, 'nmenu', '메뉴']]);
drawer = box([['/', 'ditem', '지금'], [null, 'dtools', '도구 모두'],
              ['/issues', 'ditem sub tfold', '이슈'], ['/decisions', 'ditem sub tfold', '결정']]);
say = {at: 7, n: {'/issues': 4, '/decisions': 2}, b: {'/issues': 1}};"""
    r = _flow("await run(0); out.menu = all(nav)['메뉴']; out.rail = all(drawer);", setup=setup)
    assert r["menu"] == "6|6건 · 문제 1" == r["rail"]["도구 모두"]
    # 문제가 이슈 칸에 없으면 표지도 없다
    r = _flow("await run(0); out.menu = all(nav)['메뉴'];", setup=setup.replace(", b: {'/issues': 1}", ""))
    assert r["menu"] == "6|6건"
    # 기본 메뉴의 「업무」 탭이 결정·머지 큐 칸을 함께 말할 때도 같다
    r = _flow("await run(0); out.nav = all(nav);",
              setup="say = {at: 7, n: {'/issues': 3, '/decisions': 2, '/merge': 1}, b: {'/issues': 1}};"
                    "nav = box([['/', '', '지금'], ['/issues', 'on', '업무'], ['/docs', '', '기록']]);")
    assert r["nav"]["업무"] == "6|6건 · 문제 1"
    # 못 센 칸이 하나라도 있으면 「?」 — 표지는 안 단다
    r = _flow("await run(0); out.nav = all(nav);",
              setup="say = {at: 7, n: {'/issues': 3, '/decisions': null}, b: {'/issues': 1}};"
                    "nav = box([['/', '', '지금'], ['/issues', 'on', '업무'], ['/docs', '', '기록']]);")
    assert r["nav"]["업무"] == "?|개수를 못 셌다"


def test_field_cell_takes_its_count_and_problem_mark():
    """서브탭 「기술지원」(`/field`, 이슈 #20243 판단 5) — 답의 `/field` 칸을 받아 「손댈 창 n건 · 문제 m」으로 그린다. 레일·시트 칸과
    서브탭 줄의 그 칩에 서고, 서브탭 줄의 다른 칩(이슈·결정·머지 큐)에는 안 단다 — 그 수는 하단 탭·레일이 말한다."""
    assert _pure("""P.parse('{"at": 1, "n": {"/field": 2}, "b": {"/field": 1}}')""") == {"at": 1, "n": {"/field": 2}, "b": {"/field": 1}}
    assert _pure("P.pathOf('/field', '')") == "/field"
    setup = """drawer = box([['/issues', 'ditem', '이슈'], ['/field', 'ditem sub', '기술지원'], ['/decisions', 'ditem sub', '결정']]);
sheet = [row(['/field', 'sgi', '기술지원']), row(['/field', 'chip', '기술지원']), row(['/issues', 'chip on', '이슈']),
         row(['/decisions', 'chip', '결정'])];
say = {at: 7, n: {'/issues': 3, '/decisions': 1, '/field': 2}, b: {'/field': 1}};"""
    r = _flow("await run(0); out.rail = all(drawer); out.sheet = sheet.map(seen);"
              "var m = sheet[1].children[0]; out.cls = m.className; out.icon = m.children[2].textContent;", setup=setup)
    assert r["rail"]["기술지원"] == "2|손댈 창 2건 · 문제 1" and r["rail"]["이슈"] == "3|내 차례 3건"
    assert r["sheet"] == ["2|손댈 창 2건 · 문제 1", "2|손댈 창 2건 · 문제 1", "", ""]
    assert (r["cls"], r["icon"]) == ("mcnt bad", "warning")
    # 0 이면 칩에서도 걷힌다
    r = _flow("await run(0); say = {at: 8, n: {'/field': 0}}; await run(5); out.sheet = sheet.map(seen);", setup=setup)
    assert r["sheet"] == ["", "", "", ""]


def test_unchanged_number_is_not_redrawn():
    r = _flow("await run(0); var m = nav.children[0].children[0]; say = {at: 8, n: {'/issues': 3}}; await run(5); out.same = nav.children[0].children[0] === m;",
              setup="say = {at: 7, n: {'/issues': 3}};")
    assert r["same"] is True


def test_tooltip_text_only_on_the_folded_rail():
    r = _flow("""await run(0); var d = drawer.children; out.open = M.tip(d[1]); html.className = 'mine navfold';
out.tips = [M.tip(d[0]), M.tip(d[1]), M.tip(d[2]), M.tip(d[3]), M.tip(d[4])];""", setup="say = {at: 7, n: {'/issues': 0, '/decisions': 3, '/merge': null}};")
    assert r["open"] == ""
    assert r["tips"] == ["", " · 답할 결정 3건", "", " · 개수를 못 셌다", ""]
    code = re.sub(r"/\*.*?\*/", "", str(ui.MENUCNT_JS), flags=re.S)
    # 메뉴 칸에 달면 keyName 이 이름으로 읽는다 — `data-tip` 은 보는 저장소 고르개의 툴팁 함수(`scopeTip`, 이슈 #20485 4-2) 안에서만 쓴다
    outside = code.replace(code[code.index("function scopeTip"):code.index("function paintScope")], "")
    assert "data-tip" not in outside and "data-tip" in code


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
    # 드로어 끝은 메뉴 숫자, 그 뒤 보는 저장소 스크립트(이슈 #20179 판 4 작업 7)
    assert ui.drawer("").endswith(tag + f'<script src="{ui.addr(ui.SCOPE_JS_URL)}"></script>')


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
/* 서버는 이슈 칸을 세면 서브탭 「기술지원」(`/field`, 이슈 #20243) 칸도 늘 함께 낸다 — 0 이어도 낸다(없으면 「메뉴」의 합이 기다린다). 대화(`/talk`, 이슈 #20544)도 센 칸이라 같다 */
let N = { '/issues': 3, '/decisions': 14, '/merge': 128, '/field': 0, '/talk': 0 }, B = {}, at = 1;
const b = await chromium.launch();
async function open(name, opts){
  const ctx = await b.newContext(opts);
  await ctx.route('**/*', (route) => { const u = new URL(route.request().url());
    if (u.pathname === '/menu-counts') return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ at: ++at, n: N, b: B }) });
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
    N = { '/issues': 3, '/decisions': 1, '/merge': 2, '/field': 0, '/talk': 0 };
    await page.evaluate(() => wdMenuCnt.ask(true)); await page.waitForFunction(() => document.querySelector('.sheet a.sgi > .mcnt').firstChild.textContent === '2');
    out.sheetLater = (await look(page, '.sheet a.sgi')).filter((x) => x.t).map((x) => x.t);
    await ctx.close(); }
  N = { '/issues': 3, '/decisions': 14, '/merge': 128, '/field': 0, '/talk': 0 };
  { const { ctx, page } = await open('mine', { viewport: { width: 1280, height: 800 } });
    out.rail = await look(page, 'aside.drawer > a.ditem:not(.tfold), aside.drawer > .ritem > a.ditem, aside.drawer > .dtools');
    await page.click('.dfold'); out.fold = await look(page, 'aside.drawer > a.ditem:not(.tfold), aside.drawer > .ritem > a.ditem, aside.drawer > .dtools');
    await page.hover('aside.drawer a[href="/decisions"]'); out.tip = await page.$eval('.tipbox', (x) => x.hidden ? '' : x.textContent);
    out.name = await page.evaluate(() => window._keyActs.keyName(document.querySelector('aside.drawer a[href="/decisions"]'), true));
    out.aria = await page.locator('aside.drawer a[href="/decisions"]').ariaSnapshot();
    await ctx.close(); }
  { const { ctx, page } = await open('tools', { viewport: { width: 1280, height: 800 } });
    const t = async () => (await look(page, '.dtools'))[0]; out.tools = [await t()];
    await page.click('.dtools'); out.tools.push(await t());
    await page.click('.dfold'); out.tools.push(await t()); await ctx.close(); }
  /* 문제 표지 — 알약이 넓어져도 안 잘리고 아이콘 위로 덜 올라온다. 한 자리·두 자리·「99+」 */
  out.bad = [];
  for (const n of [3, 14, 128]) {
    N = { '/issues': n, '/decisions': 0, '/merge': 0, '/field': 0, '/talk': 0 }; B = { '/issues': 1 };
    { const { ctx, page } = await open('mine', PHONE);
      const x = (await look(page, 'body > nav > a')).find((y) => y.href === '/issues');
      x.ic = await page.$eval('body > nav > a[href="/issues"] > .mcnt > .msr', (e) => { const c = getComputedStyle(e), r = e.getBoundingClientRect();
        return { color: c.color, bg: c.backgroundColor, w: r.width, left: r.left, numLeft: e.parentNode.firstChild.getBoundingClientRect().left, txt: e.textContent }; });
      out.bad.push(x); await ctx.close(); }
  }
  /* 경고 글자의 크기·색이 레일·시트의 `.msr` 규칙에 안 밀린다 — 접힌 레일(20px)·켜진 줄·「도구 모두」, 폰 시트의 지금 화면 칸(--accent-ink) */
  const glyph = (page, sel) => page.$eval(sel, (e) => { const c = getComputedStyle(e), r = e.getBoundingClientRect(), p = e.parentNode.getBoundingClientRect();
    return { size: c.fontSize, color: c.color, w: r.width, h: r.height, inside: r.left >= p.left - 0.5 && r.right <= p.right + 0.5, numLeft: e.parentNode.firstChild.getBoundingClientRect().left, right: r.right }; });
  N = { '/issues': 3, '/decisions': 1, '/merge': 0, '/field': 0, '/talk': 0 }; B = { '/issues': 1 };
  { const { ctx, page } = await open('mine', { viewport: { width: 1280, height: 800 } });
    out.glyph = { open: await glyph(page, 'aside.drawer a.ditem[href="/issues"] > .mcnt > .msr') };
    await page.click('.dfold'); out.glyph.fold = await glyph(page, 'aside.drawer a.ditem[href="/issues"] > .mcnt > .msr'); await ctx.close(); }
  N = { '/issues': 3, '/decisions': 1, '/merge': 0, '/field': 0, '/talk': 0 }; B = { '/issues': 1 };
  { const { ctx, page } = await open('tools', { viewport: { width: 1280, height: 800 } });
    /* 이 페이지는 이슈 칸이 「도구 모두」 밖이라 문제가 안 선다 — 같은 꼴의 알약을 손으로 달아 team.css 의 `.dtools .msr` 규칙과 겨룬다 */
    await page.evaluate(() => { const t = document.querySelector('aside.drawer > .dtools'), m = document.createElement('span'), i = document.createElement('i');
      m.className = 'mcnt bad'; i.className = 'msr msr--fill'; i.setAttribute('aria-hidden', 'true'); i.textContent = 'warning';
      const n = document.createElement('span'); n.textContent = '3'; m.append(n, i); t.append(m); });
    out.glyph.tools = await glyph(page, 'aside.drawer > .dtools > .mcnt.bad > .msr'); await page.click('.dfold');
    out.glyph.toolsFold = await glyph(page, 'aside.drawer > .dtools > .mcnt.bad > .msr'); await ctx.close(); }
  { const { ctx, page } = await open('sheeton', PHONE);
    await page.tap('body > nav .nmenu'); await page.waitForFunction(() => document.querySelector('.sheet.on') && !document.querySelector('.sheet').getAnimations().length);
    out.glyph.sheetOn = await page.$$eval('.sheet .sgi.on > .mcnt.bad, .sheet .sli.on > .mcnt.bad', (x) => x.length);
    if (out.glyph.sheetOn) out.glyph.sheet = await glyph(page, '.sheet .sgi.on > .mcnt.bad > .msr, .sheet .sli.on > .mcnt.bad > .msr');
    await ctx.close(); }
  N = { '/issues': 3, '/decisions': 14, '/merge': 128, '/field': 0, '/talk': 0 }; B = {};
  { const { ctx, page } = await open('personal', { viewport: { width: 1000, height: 800 } });
    out.wide = await look(page, 'body > nav > a'); await ctx.close(); }
  { const { ctx, page } = await open('nokeys', { viewport: { width: 1280, height: 800 } });
    out.nokeys = (await look(page, 'aside.drawer > a.ditem, aside.drawer > .ritem > a.ditem')).filter((x) => x.t); await ctx.close(); }
  /* 사용자 관제소의 내 메뉴(「이슈」 첫 단, 「기술지원」 없음) 위 기술지원 화면 — 드로어 첫 단 「이슈」 뒤 자동 자리(이슈 #20243 판단 5)와
     서브탭 줄(`data-subnav`)의 「기술지원」 칩에 수와 경고, 폰 줄의 오른쪽 흐림(판단 57) */
  N = { '/issues': 3, '/decisions': 1, '/merge': 0, '/field': 2, '/talk': 0 }; B = { '/field': 1 };
  const chip = (page) => page.$eval('body > .top + .chips[data-subnav] > a.chip[href="/field"]', (e) => {
    const m = e.querySelector(':scope > .mcnt'), row = e.parentNode, cs = getComputedStyle(row);
    return { t: m ? m.firstChild.textContent : '', cls: m ? m.className : '', say: m ? m.getAttribute('data-say') : '',
             mask: cs.webkitMaskImage || cs.maskImage, pr: cs.paddingRight }; });
  { const { ctx, page } = await open('live', PHONE);
    out.live = { chip: await chip(page) };
    await page.tap('body > nav .nmenu'); await page.waitForFunction(() => document.querySelector('.sheet.on') && !document.querySelector('.sheet').getAnimations().length);
    out.live.sheet = await page.$$eval('.sheet a.sgi', (els) => els.map((e) => { const m = e.querySelector(':scope > .mcnt');
      return [e.getAttribute('href'), m ? m.firstChild.textContent : '', m ? m.className : '']; }));
    await ctx.close(); }
  { const { ctx, page } = await open('live', { viewport: { width: 1280, height: 800 } });
    out.live.wide = await chip(page);
    out.live.rail = await page.$$eval('aside.drawer > a.ditem:not(.tfold), aside.drawer > .ritem > a.ditem', (els) => els.map((e) => { const m = e.querySelector(':scope > .mcnt');
      return [e.getAttribute('href'), m ? m.firstChild.textContent : '', m ? m.className : '']; }));
    await ctx.close(); }
} finally { await b.close(); }
console.log(JSON.stringify(out));
"""


# 사용자 관제소의 실제 내 메뉴(라이브 `setting.menu.mine`) — 시험 자식에 없는 플러그인 화면은 그릴 때 건너뛴다
LIVE_MINE = ("/issues", "/decisions", "/merge", "/infra/claude", "/assist", "/settings", "/infra", "/dashboard", "/db",
             "/gitbench", "/meetings", "/docs")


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
        ui.set_mine(("/issues", "/decisions", "/docs", "/infra", "/merge"))         # 머지 큐는 다섯째 — 폰에서는 「메뉴」 안
        pages["mine"] = ui.page("인박스", "<p>x</p>", active="/issues")
        ui.set_mine(("/docs", "/issues"))       # 「지금」(`/`)은 메뉴에서 빠졌다(#20145 판 2) — 세지 않는 칸 「문서」
        pages["tools"] = ui.page("인박스", "<p>x</p>", active="/inbox")            # 결정·머지 큐는 「도구 모두」 안
        ui.set_mine(("/docs", "/infra", "/decisions", "/merge", "/issues"))         # 이슈가 다섯째 — 폰 시트의 칸이고 지금 화면이다
        pages["sheeton"] = ui.page("인박스", "<p>x</p>", active="/issues")
        mp.setattr(ui, "hotkeys_on", lambda: False)
        ui.set_mine(("/issues", "/decisions", "/docs", "/infra", "/merge"))
        pages["nokeys"] = ui.page("인박스", "<p>x</p>", active="/inbox")
        mp.setattr(ui, "hotkeys_on", lambda: True)
        ui.set_mine(LIVE_MINE)
        pages["live"] = ui.page("기술지원", "<p>x</p>", active="/field")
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
    assert work["t"] == "99+" and -10 < work["dx"] < 20                  # 기본 메뉴는 「업무」가 3 + 14 + 128 을 함께 말한다
    assert [x["t"] for x in live["nokeys"]] == ["3", "14", "99+"]


@needs_browser
def test_field_count_shows_in_a_personal_menu_in_a_browser(live):
    """사용자 관제소의 내 메뉴(「이슈」 첫 단, 「기술지원」 없음)에서도 기술지원 수가 보인다(이슈 #20243 판단 5·57, 판 3 리뷰 Important 1) —
    데스크톱 레일과 폰 메뉴 시트의 「이슈」 바로 뒤 「기술지원」 칸, 기술지원 화면 서브탭 줄의 그 칩. 폰 줄은 오른쪽 32px 를 흐린다."""
    lv = live["live"]
    for c in (lv["chip"], lv["wide"]):
        assert (c["t"], c["cls"], c["say"]) == ("2", "mcnt bad", "손댈 창 2건 · 문제 1"), c
    assert "linear-gradient" in lv["chip"]["mask"] and lv["chip"]["pr"] == "32px"
    assert lv["wide"]["mask"] in ("none", "")                                       # 데스크톱 줄은 흐리지 않는다
    rail = [h for h, _t, _c in lv["rail"]]
    # 「이슈」 뒤 둘째는 대화(이슈 #20544), 셋째가 기술지원이다
    assert rail[:3] == ["/issues", "/talk", "/field"] and ["/field", "2", "mcnt bad"] in lv["rail"]
    sheet = {h: (t, c) for h, t, c in lv["sheet"]}
    assert sheet.get("/field") == ("2", "mcnt bad"), lv["sheet"]


def test_every_ask_tells_the_window():
    """물을 때마다 `window` 에 `wd:ask` 하나 — 조수 단추(web/secretary.js)가 같은 때 묻는다. 묻는 중이라 건너뛴 때와 가려진 창은 안 낸다."""
    r = _flow("""await run(0); out.load = ev.slice(); await run(10); out.ten = ev.length;
M.ask(); M.ask(); out.mid = ev.length; S.vis = 'hidden'; fire('visibilitychange'); M.ask(); await run(30); out.hidden = ev.length;""",
              setup="var ev = []; window.dispatchEvent = function(e){ ev.push(e.type); }; say = 'hang';")
    assert r["load"] == ["wd:ask"] and r["ten"] == 2 and r["mid"] == 2 and r["hidden"] == 2


@needs_browser
def test_problem_mark_fits_the_phone_tab_and_sits_before_the_number(live):
    """폰 하단 탭(49px 칸) — 경고 글자가 든 알약도 안 잘리고, 글자가 수 앞에 서며, 빨강은 호박 위가 아니라 표면색 동그라미 위에 선다."""
    assert [x["t"] for x in live["bad"]] == ["3", "14", "99+"]
    for x in live["bad"]:
        assert x["cut"] == 0 and x["h"] == 16 and x["over"] < 0.4, x          # 아이콘 위로 덜 올라온다(실측 0.24~0.37)
        assert x["ic"]["txt"] == "warning" and x["ic"]["w"] == 12 and x["ic"]["left"] < x["ic"]["numLeft"], x
        assert x["ic"]["color"] != x["ic"]["bg"] and x["ic"]["bg"] != "rgba(0, 0, 0, 0)", x


@needs_browser
def test_problem_glyph_keeps_its_size_and_colour_on_rail_and_sheet(live):
    """12px 동그라미 안의 경고 글자는 접힌 레일(20px `.msr` 규칙)·켜진 레일 줄·「도구 모두」·시트의 지금 화면 칸(`.on .msr` 색)에서도 12px `--danger` 다."""
    g = live["glyph"]
    assert g["sheetOn"] >= 1, "시트에 켜진 칸이 없어 이 시험이 아무것도 못 잰다"
    for k in ("open", "fold", "tools", "toolsFold", "sheet"):
        assert g[k]["size"] == "12px" and g[k]["w"] == 12 and g[k]["h"] == 12, (k, g[k])
        assert g[k]["color"] == "rgb(179, 38, 30)", (k, g[k])                         # --danger(밝은 테마)
        assert g[k]["inside"] and g[k]["right"] <= g[k]["numLeft"] + 0.5, (k, g[k])   # 알약 안이고 수를 안 덮는다


# ── 보는 저장소 자리(이슈 #20179 판 4 작업 7 — 판단 9·78·80·83) ──────────────────────────────────────

def test_parse_and_merge_carry_the_scope_names():
    got = _pure("[P.parse(JSON.stringify({at: 1, n: {}, nm: {aa: 'AA', bb: 3, '': '안 정함'}})).nm, "
                "P.merge({at: 1, n: {}, t: 0, nm: {aa: 'AA'}}, {at: 2, n: {}}, 0).nm, P.parse(JSON.stringify({at: 1, n: {}})).nm === undefined]")
    assert got == [{"aa": "AA", "": "안 정함"}, {"aa": "AA"}, True]


def test_others_name_the_problems_and_halted_lanes_outside_the_scope():
    """「다른 저장소 n」 자리의 값 — 수는 `other`, 빨간 줄은 다른 범위의 문제(이슈 칸 `bby`)와 선 줄(`halt`)이다. 차례는 `nm` 차례(서버가 등록
    차례로 싣는다), 문제 먼저. 고른 범위의 것은 빠진다. 전체면 그리지 않는다(null), 묻기가 60초 넘게 실패하면 수는 「?」(null)다."""
    held = ('{at: 1, t: 0, n: {"/issues": 5, "/decisions": 3}, by: {"/issues": {"aa": 3, "bb": 2}, "/decisions": {"aa": 1, "cc": 2}}, '
            'bby: {"/issues": {"bb": 2, "aa": 1, "dd": 1}}, halt: ["cc", "aa"], nm: {cc: "CC", bb: "BB", aa: "AA"}, s: "aa"}')
    got = _pure(f"[P.others({held}, null), P.others({held}, 61000), P.others(Object.assign({held}, {{s: undefined}}), null), "
                f"P.reds(Object.assign({held}, {{s: 'cc'}}))]")
    assert got[0] == {"n": 4, "red": ["BB 문제 2", "dd 문제 1", "CC 줄 정지"]}
    assert got[1]["n"] is None and got[1]["red"] == got[0]["red"]
    assert got[2] is None
    assert got[3] == ["BB 문제 2", "AA 문제 1", "dd 문제 1", "AA 줄 정지"]


# ── 대화 칸(이슈 #20544 판단 14) ─────────────────────────────────────────────

def test_talk_count_and_fresh_ride_the_reply():
    """`/talk` 칸의 수와 범위별 수는 다른 칸처럼 읽고, `fresh`(안 본 새 답이 선 범위 키들)는 글 아닌 것을 버리고 읽는다."""
    ok = json.dumps({"at": 1, "n": {"/talk": 2}, "by": {"/talk": {"aa": 2}}, "fresh": {"/talk": ["aa", 7, "none"], "/issues": ["x"]}})
    got = _pure(f"P.parse({json.dumps(ok)})")
    assert got["n"] == {"/talk": 2} and got["by"] == {"/talk": {"aa": 2}} and got["fresh"] == {"/talk": ["aa", "none"]}
    assert "fresh" not in _pure("""P.parse('{"at": 1, "n": {"/talk": 0}}')""")
    assert _pure("""P.parse('{"at": 1, "n": {"/talk": 0}, "fresh": {"/talk": "aa"}}')""") == {"at": 1, "n": {"/talk": 0}}
    assert _pure("P.pathOf('/talk', '')") == "/talk" and _pure("P.pathOf('/wd/talk', '/wd')") == "/talk"


def test_fresh_of_follows_the_remembered_scope():
    held = '{at: 1, n: {"/talk": 0}, fresh: {"/talk": ["aa"]}%s}'
    assert _pure(f"P.freshOf({held % ''}, '/talk')") is True                       # 전체 — 어느 범위든
    aa, bb = held % ', s: "aa"', held % ', s: "bb"'
    assert _pure(f"P.freshOf({aa}, '/talk')") is True
    assert _pure(f"P.freshOf({bb}, '/talk')") is False                            # 다른 저장소의 새 답은 이 메뉴가 말하지 않는다
    assert _pure("P.freshOf({at: 1, n: {}}, '/talk')") is False
    assert _pure(f"P.freshOf({held % ''}, '/issues')") is False


def test_fresh_survives_a_reply_that_did_not_count_talk_but_not_one_that_did():
    held = f'{{at: 10, t: {NOW}, n: {{"/talk": 1}}, fresh: {{"/talk": ["aa"]}}}}'
    assert _pure(f'P.merge({held}, {{at: 11, n: {{"/issues": 2}}}}, {NOW + 1000})')["fresh"] == {"/talk": ["aa"]}
    assert "fresh" not in _pure(f'P.merge({held}, {{at: 11, n: {{"/talk": 1}}}}, {NOW + 1000})')       # 센 답에 없으면 새 답이 없다
    assert _pure(f'P.merge({held}, {{at: 11, n: {{"/talk": 1}}, fresh: {{"/talk": ["bb"]}}}}, {NOW + 1000})')["fresh"] == {"/talk": ["bb"]}


def test_talk_item_fills_its_icon_and_reads_new_reply_only_off_the_talk_screen():
    """다른 화면에서는 대화 칸 아이콘이 채워지고(`msr--fill`) 읽는 글 「새 답」이 서며, 수는 그대로다. 대화 화면 안에서는 칠하지 않는다."""
    rail = "drawer = box([['/issues', 'ditem', '이슈'], ['/talk', 'ditem', '대화'], ['/field', 'ditem', '기술지원']]);"
    setup = rail + "say = {at: 7, n: {'/issues': 1, '/talk': 3, '/field': 0}, fresh: {'/talk': ['aa']}}; "
    body = """await run(0);
var t = drawer.children[1]; t.children.unshift(El('msr', null, 'chat_bubble'));    /* 아이콘은 칸의 첫 자식이다 */
await M.paint();
out.on = [t.children[0].className, t.children.map(function(c){ return c.className; })];
say = {at: 8, n: {'/issues': 1, '/talk': 3, '/field': 0}}; await run(5);
out.off = [t.children[0].className, t.children.map(function(c){ return c.className; })];
window.onTalk = true; say = {at: 9, n: {'/issues': 1, '/talk': 3, '/field': 0}, fresh: {'/talk': ['aa']}}; await run(5);
out.onTalkScreen = t.children[0].className;
/* 탭 셸 — 레일은 셸 문서에 있어 `#pc` 가 없고, 앞 칸이 /talk 이면 레일 줄이 `on` 이다(web/desk.js rail) */
window.onTalk = false; t.className = 'ditem on'; say = {at: 10, n: {'/issues': 1, '/talk': 3, '/field': 0}, fresh: {'/talk': ['aa']}}; await run(5);
out.tabsFront = [t.children[0].className, t.children.map(function(c){ return c.className; })];
t.className = 'ditem'; await M.paint();
out.tabsAway = t.children[0].className;"""
    got = _flow(body, setup=setup)
    assert got["on"][0] == "msr msr--fill" and "mnew srlive" in got["on"][1] and any(c.startswith("mcnt") for c in got["on"][1])
    assert got["off"][0] == "msr" and "mnew srlive" not in got["off"][1]
    assert got["onTalkScreen"] == "msr"
    assert got["tabsFront"][0] == "msr" and "mnew srlive" not in got["tabsFront"][1]       # 탭 셸에서 /talk 가 앞이면 칠하지 않는다
    assert got["tabsAway"] == "msr msr--fill"


# ── ＋ 단추의 부하(이슈 #20679 설계 6.1) ────────────────────────────────────────────────────────────────

_LOAD = {"box": "타워", "cores": 24, "l": [51.6, 38.4, 29.3], "lv": "warn", "o": []}


def test_load_rides_the_reply_and_the_saved_value_and_leaves_with_the_next_one():
    r = _flow("""out.first = M.load(); await run(0); out.got = M.load(); out.kept = JSON.parse(store['wd.menucnt']).load;
      say = {at: 2, n: {}}; await run(5); out.gone = M.load(); out.stored = 'load' in JSON.parse(store['wd.menucnt']);""",
              setup="say = %s; S.vis = 'visible';" % json.dumps({"at": 1, "n": {}, "load": _LOAD}))
    assert r["first"] == {"v": None, "t": None, "lost": None}
    assert r["got"] == {"v": _LOAD, "t": NOW, "lost": None} and r["kept"] == _LOAD
    assert r["gone"] == {"v": None, "t": NOW + 5000, "lost": None} and r["stored"] is False


def test_load_is_in_the_first_paint_from_the_saved_value_and_reports_the_failing_time():
    saved = json.dumps(json.dumps({"at": 1, "n": {}, "t": NOW - 1000, "load": _LOAD}))
    r = _flow("""out.saved = M.load(); await run(70); out.failed = M.load();""",
              setup="store['wd.menucnt'] = %s; say = null;" % saved)
    assert r["saved"] == {"v": _LOAD, "t": NOW - 1000, "lost": None}
    assert r["failed"]["t"] == NOW - 1000 and r["failed"]["lost"] >= 60000


def test_paint_hands_over_to_the_fab_painter():
    r = _flow("""await run(0); out.n = n; out.seen = seenV;""",
              setup="say = %s; var n = 0, seenV = null; window.wdFabLoad = {paint: function(){ n++; "
                    "if (window.wdMenuCnt) seenV = window.wdMenuCnt.load().v; }};" % json.dumps({"at": 1, "n": {}, "load": _LOAD}))
    assert r["n"] >= 2 and r["seen"] == _LOAD


def test_load_that_is_not_an_object_is_dropped():
    r = _pure("[P.parse('{\"at\":1,\"n\":{},\"load\":3}'), P.parse('{\"at\":1,\"n\":{},\"load\":[1]}')]")
    assert r == [{"at": 1, "n": {}}, {"at": 1, "n": {}}]
