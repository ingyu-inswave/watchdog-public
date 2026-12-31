"""web/typing.js(이슈 #20877 설계 4절) — 글 쓰는 중 신호를 node 위 가짜 DOM 으로 잰다. node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui


def _node(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — typing.js 동작 검사를 건너뛴다")
    js = "var SRC = " + json.dumps(str(ui.TYPING_JS)) + ";\n" + _HARNESS + body + "\nconsole.log(JSON.stringify(out));"
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_HARNESS = r"""
var now = 1000000, sent = [], heard = [], out;
Date.now = function(){ return now; };
var fetch = function(url, o){ sent.push([url, o]); return Promise.resolve(); };
var document = {addEventListener: function(t, f, capture){ heard.push([t, f, capture]); }};
var window = {};
function load(){ new Function('window', 'document', 'fetch', SRC)(window, document, function(u, o){ return fetch(u, o); }); }
function type(el){ heard.forEach(function(h){ if (h[0] === 'input') h[1]({target: el}); }); }
function ta(){ return {tagName: 'TEXTAREA', value: '비밀 글'}; }
load();
"""


def test_at_most_one_request_every_twenty_seconds():
    assert _node("type(ta()); now += 5000; type(ta()); out = sent.length;") == 1
    assert _node("type(ta()); now += 21000; type(ta()); out = sent.length;") == 2
    assert _node("type(ta()); now += 19999; type(ta()); var a = sent.length; now += 1; type(ta()); out = [a, sent.length];") == [1, 2]
    assert _node("type(ta()); now -= 3600000; type(ta()); out = sent.length;") == 2        # 시계가 뒤로 가도 멎지 않는다


def test_request_carries_the_prefix_and_no_text():
    r = _node("window.WD_BASE = '/w'; type(ta()); out = sent;")
    assert r == [["/w/fresh?typing=1", {"cache": "no-store", "credentials": "same-origin"}]]
    assert _node("window.wdTyping(); out = sent[0][0];") == "/fresh?typing=1"


@pytest.mark.parametrize("el,n", [
    ('{tagName: "TEXTAREA"}', 1), ('{tagName: "INPUT", type: "text"}', 1), ('{tagName: "INPUT"}', 1),
    ('{tagName: "INPUT", type: "search"}', 1), ('{tagName: "INPUT", type: "number"}', 1),
    ('{tagName: "DIV", isContentEditable: true}', 1),
    ('{tagName: "INPUT", type: "checkbox"}', 0), ('{tagName: "INPUT", type: "radio"}', 0),
    ('{tagName: "INPUT", type: "range"}', 0), ('{tagName: "INPUT", type: "file"}', 0),
    ('{tagName: "INPUT", type: "color"}', 0), ('{tagName: "SELECT"}', 0), ('{tagName: "DIV"}', 0),
])
def test_only_fields_that_take_text_count(el, n):
    assert _node(f"type({el}); out = sent.length;") == n


def test_listens_in_the_capture_phase_and_only_once_when_loaded_twice():
    assert _node("load(); type(ta()); out = [heard.length, heard[0][0], heard[0][2], sent.length];") == [1, "input", True, 1]


def test_a_failing_fetch_is_swallowed():
    assert _node("fetch = function(){ return Promise.reject(new Error('net')); }; type(ta()); out = 'ok';") == "ok"
    assert _node("fetch = function(){ throw new Error('no'); }; type(ta()); window.wdTyping(); out = 'ok';") == "ok"
