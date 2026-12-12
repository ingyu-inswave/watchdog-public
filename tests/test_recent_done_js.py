"""「방금 처리」 JS(이슈 #2349 Task 7) — `web/recent_done.js` 를 node 위에서 가짜 DOM 으로 돌린다. node 가 없으면 동작 시험은
건너뛴다. 「지금」 자리 갈래(`data-rp="1"`)와 오늘 끝남 거르기(`web/now.js` 의 `nwDone.pick`)는 「지금」 화면과 함께 걷었다
(#20145 판 2) — 남은 것은 맡길 거리 자리의 단추 줄이다."""
import json
import shutil
import subprocess

import pytest

import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_recent_done_keeps_only_the_delegate_slot():
    s = ui.RECENT_DONE_JS
    for gone in ("drawNow", "nowLines", "getAttribute('data-rp')", "'/reopen'", "rp-row rp-1", "nw-sect"):
        assert gone not in s, gone
    for needle in ("'/unarchive'", "l.slice(0,5)", "function add(iid,kind,extra)", "'방금 처리'"):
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
box.attrs = {'data-issues': '/issues/', 'data-back': '/'};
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


def test_delegate_slot_keeps_button_lines():
    got = _dump()
    assert "<H3" in got and "rp-row" not in got and got.count("className=ln") == 3
    assert "#7 답함" in got and "#8 봤음" in got and "href=/issues/9/talk" in got and "대화 보기" in got
