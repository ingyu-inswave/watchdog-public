"""「방금 처리」·오늘 끝남 거르기의 JS(이슈 #2349 Task 7) — `web/now.js` 의 순수 함수 `nwDone.pick` 과 `web/recent_done.js`
의 지금 자리 갈래(`data-rp="1"`)를 node 위에서 가짜 DOM 으로 돌린다. node 가 없으면 동작 시험은 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui

_STUB = r"""
global.window = global;
global.matchMedia = function(){ return {matches: false}; };
global.document = {readyState: 'complete', addEventListener: function(){}, querySelector: function(){ return null; },
                   querySelectorAll: function(){ return []; }, documentElement: {}};
"""


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_pick_skips_todo_issues_and_caps():
    got = _node(_STUB + ui.NOW_JS + "\nconsole.log(JSON.stringify([nwDone.pick([5,6,7,8,9,10],[6,9],3),"
                "nwDone.pick([1,2],[],5), nwDone.pick([],[1],5)]));")
    assert got == [[0, 2, 3], [0, 1], []]


def test_pick_caps_only_usable_rows():
    """끝남 뒤 단계(#2415 판단 8) — 다섯 상한은 쓸 수 있음(`ok`)·셀 단계 없음(`none`) 행만 센다. 못 쓰는 행은 늘 남기되
    손댈 것에 선 이슈는 뺀다."""
    done = [{"iid": 1, "cs": "ok"}, {"iid": 2, "cs": "wait"}, {"iid": 3, "cs": "ok"}, {"iid": 4, "cs": "none"},
            {"iid": 5, "cs": "fail"}, {"iid": 6, "cs": "fail"}]
    got = _node(_STUB + ui.NOW_JS + f"\nconsole.log(JSON.stringify(nwDone.pick({json.dumps(done)},[6],2)));")
    assert got == [0, 1, 2, 4]


def test_recent_done_now_slot_branch():
    s = ui.RECENT_DONE_JS
    for needle in ("data-rp", "'/reopen'", "undo", "'답함'", "'봤음'", "rp-row rp-1", "rp-acts", "'방금 처리'",
                   "nw-sect", "'/seen'", "'now'"):
        assert needle in s, needle
    # 맡길 거리 갈래는 그대로
    for needle in ("'/unarchive'", "l.slice(0,5)", "function add(iid,kind,extra)"):
        assert needle in s, needle


_DOM = r"""
function El(tag){ this.tagName = tag.toUpperCase(); this.children = []; this.attrs = {}; this.hidden = false;
  this._t = ''; this.className = ''; }
El.prototype.appendChild = function(c){ this.children.push(c); return c; };
El.prototype.setAttribute = function(k, v){ this.attrs[k] = String(v); };
El.prototype.getAttribute = function(k){ return k in this.attrs ? this.attrs[k] : null; };
El.prototype.hasAttribute = function(k){ return k in this.attrs; };
Object.defineProperty(El.prototype, 'textContent', {get: function(){
  return this._t + this.children.map(function(c){ return c.textContent; }).join(''); },
  set: function(v){ this._t = String(v); this.children = []; }});
function dump(e){ if (e.nodeType === 3) return e.textContent;
  var a = Object.keys(e.attrs).map(function(k){ return ' ' + k + '="' + e.attrs[k] + '"'; }).join('');
  ['className','method','action','type','name','value','href'].forEach(function(k){
    if (e[k]) a += ' ' + k + '=' + e[k]; });
  return '<' + e.tagName + a + (e.hidden ? ' HIDDEN' : '') + '>' + e._t + e.children.map(dump).join('') + '</' + e.tagName + '>'; }
var box = new El('div');
box.attrs = {'data-issues': '/issues/', 'data-back': '/', 'data-rp': '1'};
var tok = {value: 'TK'};
var store = {'dlg-recent': JSON.stringify([
  {iid: 7, kind: 'answer', at: Date.UTC(2026, 11, 4, 1, 2), dids: [41, 42]},
  {iid: 8, kind: 'seen', at: Date.UTC(2026, 11, 4, 1, 3), prev: '2026-12-01T00:00:00'},
  {iid: 9, kind: 'give', at: Date.UTC(2026, 11, 4, 1, 4)}])};
global.window = global;
global.sessionStorage = {getItem: function(k){ return store[k] || null; }, setItem: function(k, v){ store[k] = v; }};
global.document = {readyState: 'complete', addEventListener: function(){},
  createElement: function(t){ return new El(t); },
  createTextNode: function(t){ return {nodeType: 3, textContent: t}; },
  querySelector: function(s){ if (s === '.dlg-recent') return box; if (s === 'form input[name=token]') return tok; return null; }};
global.addEventListener = function(){};
"""


def _dump():
    return _node(_DOM + ui.RECENT_DONE_JS + "\nconsole.log(JSON.stringify(dump(box)));")


def test_now_slot_draws_one_line_rows_with_panel_lines():
    got = _dump()
    assert "방금 처리" in got and got.count("rp-row rp-1") == 3 and "<H3" not in got
    assert "답함 #7" in got and "봤음 #8" in got and "맡김 #9" in got
    # 결정 다시 열기 — 결정마다 한 줄, back=now·토큰
    assert got.count("action=/decisions/") == 2 and "/decisions/41/reopen" in got and "/decisions/42/reopen" in got
    assert "결정 다시 열기 — 답을 되돌린다" in got and "name=back value=now" in got and "value=TK" in got
    # 안 봄으로 — undo=1·prev
    assert "action=/issues/8/seen" in got and "name=undo value=1" in got and "value=2026-12-01T00:00:00" in got
    assert "안 봄으로" in got and "href=/issues/9/talk" in got
    # 판 줄은 숨은 .rp-acts 안 — 행마다 하나
    assert got.count("className=rp-acts HIDDEN") == 3


def test_delegate_slot_keeps_button_lines():
    got = _node(_DOM.replace("'data-rp': '1'", "'x': '1'") + ui.RECENT_DONE_JS
                + "\nconsole.log(JSON.stringify(dump(box)));")
    assert "<H3" in got and "rp-row" not in got and "className=ln" in got
