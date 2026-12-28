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


_FILE_HARNESS = r"""
var pick = new El(), open = new El(), why = new El(), say = new El();
pick.getAttribute = function(){ return '8192'; };
pick.click = noop;
why.querySelector = function(){ return say; };
why.hidden = true;
ids['sec-file'] = pick; ids['sec-why'] = why;
var picked = open;
form.querySelector = function(q){ return q === '[data-sec-eye]' ? eye : q === '[data-sec-pick]' ? picked : box; };
"""


def _pick(data, after=""):
    """파일 하나(`data` 바이트)를 고른 뒤의 칸들. `after` 는 읽기가 끝나기 전에 돌릴 글이다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — secret.js 동작 검사를 건너뛴다")
    src = (_HARNESS.replace("var window = {addEventListener: noop};",
                            "var shown; var window = {addEventListener: function(n, f){ if (n === 'pageshow') shown = f; }};")
           + _FILE_HARNESS + str(ui.SECRET_JS) + f"""
var bytes = Uint8Array.from({json.dumps(list(data))});
one.value = 'FAKE-typed'; pick.value = 'C:/fakepath/key';
pick.files = [{{size: bytes.length, arrayBuffer: function(){{ return Promise.resolve(bytes.buffer); }}}}];
pick.handlers.change();
{after}
setTimeout(function(){{ console.log(JSON.stringify({{one: one.value, many: many.value, lines: box.checked, off: one.disabled,
  picked: pick.value, why: why.hidden ? '' : say.textContent}})); }}, 20);
""")
    p = subprocess.run([node, "-"], input=src, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


@pytest.mark.parametrize("data", [b"FAKE-a\nFAKE-b\n", b"FAKE-one\n", "FAKE-한글".encode(), b"F" * 8192,
                                  b"F" * 4095 + b"\r\n" + b"F" * 4095 + b"\r\n"])
def test_picked_text_file_fills_the_many_field(data):
    """크기는 서버(`secretstore.clean`)처럼 줄바꿈을 맞춘 뒤의 UTF-8 바이트로 잰다."""
    got = _pick(data)
    assert got == {"one": "", "many": data.decode(), "lines": True, "off": True, "picked": "", "why": ""}


@pytest.mark.parametrize("data,why", [(b"F" * 8193, "8192바이트"), ("가".encode() * 2731, "8192바이트"), (b"F" * 100000, "8192바이트"),
                                      (b"FAKE\0key", "글 파일이 아니라"), (b"\xfe\xedFAKE-bin", "글 파일이 아니라"), (b"", "빈 파일")])
def test_refused_file_leaves_the_fields(data, why):
    got = _pick(data)
    assert why in got.pop("why")
    assert got == {"one": "FAKE-typed", "many": "", "lines": False, "off": False, "picked": ""}


def test_read_that_ends_after_the_screen_was_wiped_fills_nothing():
    got = _pick(b"FAKE-a\nFAKE-b\n", after="shown({persisted: true});")
    assert got["one"] == "" and got["many"] == "" and got["why"] == ""


def _steps(body):
    """파일 읽기를 손으로 끝내며 `body` 를 차례로 돌리고 그것이 돌려준 값을 받는다. `file(글)` 의 `done()` 을 부를 때까지 읽는 중이다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — secret.js 동작 검사를 건너뛴다")
    src = _HARNESS + _FILE_HARNESS + str(ui.SECRET_JS) + """
function file(text){ var bytes = new TextEncoder().encode(text), f = {size: bytes.length};
  f.arrayBuffer = function(){ return new Promise(function(res, rej){ f.done = function(){ res(bytes.buffer); }; f.fail = rej; }); };
  return f; }
function choose(f){ pick.files = [f]; pick.handlers.change(); return f; }
function sends(){ var sent = true; form.handlers.submit({preventDefault: function(){ sent = false; }}); return sent; }
function tick(){ return new Promise(function(res){ setTimeout(res, 5); }); }
function shown(){ return why.hidden ? '' : say.textContent; }
""" + f"(async function(){{ {body} }})().then(function(got){{ console.log(JSON.stringify(got)); }});"
    p = subprocess.run([node, "-"], input=src, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


@pytest.mark.parametrize("end", ["f.done()", "f.fail()"])
def test_submit_waits_until_the_file_is_read_or_refused(end):
    assert _steps(f"""one.value = 'FAKE-typed'; var before = sends(), f = choose(file('FAKE-a')), during = sends();
        {end}; await tick(); return [before, during, sends()];""") == [True, False, True]


def test_second_file_picked_while_the_first_is_still_reading():
    """늦게 끝난 앞 파일은 버리고, 뒤 파일이 끝날 때까지 보내지 않는다."""
    assert _steps("""var a = choose(file('FAKE-first')), b = choose(file('FAKE-second'));
        a.done(); await tick(); var mid = [many.value, sends()];
        b.done(); await tick(); return mid.concat([many.value, sends()]);""") == ["", False, "FAKE-second", True]


def test_too_big_second_pick_ends_the_wait_for_the_first():
    got = _steps("""one.value = 'FAKE-typed'; var a = choose(file('FAKE-first')); choose(file('F'.repeat(20000)));
        var sent = sends(); a.done(); await tick(); return [sent, one.value, many.value, shown()];""")
    assert got[:3] == [True, "FAKE-typed", ""] and "8192바이트" in got[3]


@pytest.mark.parametrize("act", [
    "one.handlers.input()", "many.handlers.input()", "box.checked = true; box.handlers.change()",
    "one.handlers.paste({clipboardData: {getData: function(){ return 'FAKE-a\\nFAKE-b'; }}, preventDefault: noop})"])
def test_refusal_line_goes_away_once_the_field_is_touched(act):
    got = _steps(f"""choose(file('')).done(); await tick(); var was = shown(); {act}; return [was, shown()];""")
    assert "빈 파일" in got[0] and got[1] == ""
