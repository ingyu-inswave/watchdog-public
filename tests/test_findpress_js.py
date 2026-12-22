"""폰 하단 「검색」 칸의 두 단계 누름(이슈 #20619, `web/findpress.js`) — DOM 없는 판정 `pure` 와, 칸을 고르는 차례가 `f` 키
(`web/keys.js` `focusFind`)와 같은지를 node 로 잰다. 누름과 자판은 라이브 장면 `tests/live/find-press.mjs` 가 본다."""
import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
JS = ROOT / "web" / "findpress.js"
KEYS = ROOT / "web" / "keys.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node 없음")


def _run(script):
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


# 설계 search-decisions.md 3절의 열 줄. `BASE` 는 어느 줄에도 안 걸린 폰 화면이고, 줄마다 그 줄의 조건과 **뒤 줄 조건 전부**를 켠다 —
# 위에서부터 처음 맞는 줄 하나만 하는지를 함께 잰다
BASE = dict(phone=True, mod=False, ready=True, page=False, open=False, mode="screen", own=False, covered=False, field=False, talk=False)
ROWS = [
    ({"phone": False}, "keep"), ({"mod": True}, "keep"), ({"ready": False}, "keep"), ({"page": True}, "page"),
    ({"open": True}, "window"), ({"mode": "all"}, "all"), ({"own": True}, "second"), ({"covered": True}, "all"),
    ({"field": True}, "first"), ({"talk": True}, "talk"), ({}, "all"),
]


def test_pure_follows_the_ten_rows_in_order():
    cases = []
    for i, (cond, _) in enumerate(ROWS):
        s = dict(BASE)
        for later, _w in reversed(ROWS[i:]):
            s.update(later)
        s.update(cond)
        cases.append(s)
    got = _run("global.window={};require(%s);console.log(JSON.stringify(%s.map(window.wdFind.pure)))"
               % (json.dumps(str(JS)), json.dumps(cases)))
    assert got == [want for _, want in ROWS]


def test_field_picks_the_same_box_as_the_f_key():
    """보이는 칸의 모든 짝에서 `wdFind.field()` 와 `focusFind` 가 같은 칸을 고른다 — 두 벌이 갈리면 결정 1이 깨진다."""
    keys = KEYS.read_text(encoding="utf-8")
    i = keys.index("function focusFind(){")
    fn = keys[i:keys.index("\n  }\n", i) + 4]
    got = _run(r"""
var boxes, order=['[data-wd-filter]:not([data-wd-nokey])','#codef','[data-wd-find]'], focused=null;
global.window={};
global.document=window.document={
  querySelectorAll:function(q){ var i=order.indexOf(q); if(i<0)throw new Error('모르는 선택자 '+q); return boxes[i]; },
  getElementById:function(id){ return id==='codef'?boxes[1][0]||null:null; },
  querySelector:function(){ return null; }
};
require(%s);
var vis=function(e){ return !!e&&e.offsetParent!==null; };
%s
var out=[];
/* 칸 다섯 — 거르기 둘, #codef 하나, 찾기 둘. 보이는 것의 모든 조합 */
for(var m=0;m<32;m++){
  var mk=function(n){ return {n:n, offsetParent:m>>n&1?{}:null, focus:function(){ focused=this.n; }}; };
  boxes=[[mk(0),mk(1)],[mk(2)],[mk(3),mk(4)]];
  focused=null; focusFind();
  var f=window.wdFind.field();
  out.push([focused, f?f.n:null]);
}
console.log(JSON.stringify(out));
""" % (json.dumps(str(JS)), fn))
    assert len(got) == 32 and all(a == b for a, b in got), got
    assert {a for a, _ in got} == {None, 0, 1, 2, 3, 4}


def test_both_documents_load_it():
    """셸 번들(화면 문서)과 단계 껍데기 문서가 함께 싣는다."""
    import stageshell
    import ui
    assert ui.FINDPRESS_JS in ui.SHELL_JS_PARTS
    src = pathlib.Path(stageshell.__file__).read_text(encoding="utf-8")
    assert "ui.FINDPRESS_JS_URL" in src
