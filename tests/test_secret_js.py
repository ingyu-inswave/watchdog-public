"""web/secret.js 의 붙여넣기·끌어 놓기(이슈 #20726) — 한 줄 칸은 줄바꿈을 조용히 버려 열쇠 파일이 깨진 채 저장된다. node 위에 칸 둘과
체크 상자만 흉내 낸 가짜 DOM 을 두고 스크립트를 싣는다. node 가 없으면 건너뛴다. 값은 `FAKE-` 로 시작하는 가짜다."""
import json
import shutil
import subprocess

import pytest

import ui

_HARNESS = r"""
var noop = function(){};
function El(){ var h = this.handlers = {}; this.value = ''; this.checked = this.disabled = this.hidden = false; this.type = 'password';
  this.selectionStart = this.selectionEnd = 0; this.classList = {toggle: noop};
  this.addEventListener = function(n, f){ h[n] = f; }; this.setAttribute = noop; this.getAttribute = function(){ return 'false'; };
  this.focus = noop; }
var one = new El(), many = new El(), eye = new El(), box = new El(), form = new El();
form.querySelector = function(q){ return q === '[data-sec-eye]' ? eye : box; };
form.querySelectorAll = function(){ return []; };
var ids = {'sec-put': form, 'sec-one': one, 'sec-many': many};
var document = {getElementById: function(i){ return ids[i] || null; }};
var window = {addEventListener: noop};
"""


def _give(how, text, before="", sel=None):
    """한 줄 칸에 `before` 를 둔 채 `text` 를 붙이거나 놓는다 → 그 뒤의 칸들. 브라우저 몫(기본 동작)은 흉내 내지 않는다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — secret.js 동작 검사를 건너뛴다")
    start, end = sel or (len(before), len(before))
    src = _HARNESS + str(ui.SECRET_JS) + f"""
one.value = {json.dumps(before)}; one.selectionStart = {start}; one.selectionEnd = {end};
var stopped = false, data = {{getData: function(){{ return {json.dumps(text)}; }}}};
one.handlers[{json.dumps(how)}]({{clipboardData: data, dataTransfer: data, preventDefault: function(){{ stopped = true; }}}});
console.log(JSON.stringify({{one: one.value, many: many.value, lines: box.checked, stopped: stopped, off: one.disabled}}));
"""
    p = subprocess.run([node, "-"], input=src, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


@pytest.mark.parametrize("how", ["paste", "drop"])
@pytest.mark.parametrize("text", ["FAKE-a\nFAKE-b\n", "FAKE-a\r\nFAKE-b", "FAKE-a\rFAKE-b"])
def test_text_with_lines_moves_to_the_many_field(how, text):
    assert _give(how, text) == {"one": "", "many": text, "lines": True, "stopped": True, "off": True}


@pytest.mark.parametrize("how", ["paste", "drop"])
@pytest.mark.parametrize("text", ["FAKE-a", "FAKE-a\n", "FAKE-a\r\n\n", ""])
def test_one_line_is_left_to_the_browser(how, text):
    assert _give(how, text) == {"one": "", "many": "", "lines": False, "stopped": False, "off": False}


def test_typed_part_is_kept_around_the_pasted_text():
    got = _give("paste", "FAKE-a\nFAKE-b", before="12345", sel=(1, 4))
    assert got["many"] == "1FAKE-a\nFAKE-b5" and got["one"] == ""
