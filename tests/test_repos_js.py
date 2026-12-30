"""web/repos.js 의 판정 함수(이슈 #20028 판 1 작업 3) — 주소 조각 열쇠, 답을 받을 판 고르기, 접이 이름, 답의 성패, 알림 글.

`tests/test_mq_js.py` 와 같은 방식이다: node 에 최소 가짜를 두고 스크립트를 실어 `window.esqRepos` 를 부른다."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import ui

ui_web = Path(ui.__file__).resolve().parent / "web"


def call(expr, pre=""):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — repos.js 동작 검사를 건너뛴다")
    js = ("var noop=function(){};var document={addEventListener:noop,readyState:'loading',querySelectorAll:function(){return []}};"
          "var location={hash:''};var window={addEventListener:noop};" + str(ui.REPOS_JS) + "\nvar R=window.esqRepos;" + pre
          + "\nconsole.log(JSON.stringify(" + expr + "));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_주소_조각에서_열_행을_읽는다():
    got = call("['#repo-edge','repo-a-b2','#repo-%65dge','#unpicked','#repo-unpicked','#repo-','#unpicked2','','#repo-a\"]','#repo-%E0%A4%A',"
               "'#lane-edge'].map(R.hashRow)")
    assert got == ["repo-edge", "repo-a-b2", "repo-edge", "unpicked", "repo-unpicked", "", "", "", "", "", ""]


VIEWS = """
function k(key){return {key:key,querySelector:function(){return key===null?null:{getAttribute:function(){return key}}}}}
function doc(list){return {querySelectorAll:function(sel){doc.sel=sel;return list}}}
"""


def test_끝난_답은_그_저장소를_보이는_판만_바꾼다():
    """점검하는 사이 다른 행을 열었으면(판에는 `bb`) `aa` 의 답은 아무 판도 안 바꾼다. 안 고른 이슈 판(폼 없음)도 마찬가지다."""
    got = call("[[k('aa')],[k('bb')],[k(null)],[],[k('bb'),k('aa')]].map(function(l){return R.views(doc(l),'aa').map(function(v){return v.key})})",
               VIEWS)
    assert got == [["aa"], [], [], [], ["aa"]]


def test_닫힌_판과_시트는_아예_안_본다():
    """닫힌 판은 `hidden`, 닫힌 시트는 `.on` 이 없을 뿐 글이 남아 있다 — 고르개가 그 둘을 빼야 끝난 답이 닫힌 것을 손대지 않는다."""
    sel = call("(R.views(doc([]),'aa'),doc.sel)", VIEWS).split(",")
    assert sel == [".rp-panel:not([hidden]) .rs-k", ".sheet.on .rs-k"]
    js = re.sub(r"/\*.*?\*/", "", str(ui.REPOS_JS), flags=re.S)
    checks = js[js.index("var on={}"):js.index("var req=null")]                        # 점검 — 끝난 답이 판을 여는 일은 없다
    assert "function checkAll" in checks and "esqRowPanel" not in checks and "esqSheet" not in checks


def test_접이_이름은_수가_바뀌어도_같다():
    got = call("[R.foldName('사람 없이 도는 일 5'),R.foldName('사람 없이 도는 일 12 '),R.foldName('검사 결과 원문','선언이 깨졌다'),R.foldName(null)]")
    assert got == ["사람 없이 도는 일", "사람 없이 도는 일", "선언이 깨졌다|검사 결과 원문", ""]


def test_답의_성패():
    cases = [{"ok": True, "key": "aa", "list": "<x>", "net": True, "toast": "됐다"},
             {"ok": True, "key": "aa", "list": "<x>", "net": False, "toast": "못 닿음"},
             {"ok": False, "key": "aa", "list": "<x>", "toast": "처음 점검하지 못했다"},
             {"ok": True, "key": "bb", "list": "<x>", "toast": ""}, {"ok": False}, None]
    got = call(f"{json.dumps(cases)}.map(function(d){{return R.outcome(d,'aa')}})")
    assert [(g["ok"], g["net"], g["say"]) for g in got] == [
        (True, True, "됐다"), (True, False, "못 닿음"), (False, True, "처음 점검하지 못했다"),
        (False, True, "점검하지 못했다"), (False, True, "점검하지 못했다"), (False, True, "점검하지 못했다")]


def test_모두_점검의_알림은_하나다():
    a, far, bad = ({"name": "가", "ok": True, "net": True}, {"name": "나", "ok": True, "net": False},
                   {"name": "다", "ok": False, "net": True})
    got = call(f"{json.dumps([[a, a], [a, far, bad], [bad], []])}.map(R.tally)")
    assert got == ["2곳 점검했다", "2곳 점검했다. GitHub 에 못 닿은 1곳은 받아 둔 선언으로 봤다. 다 점검하지 못했다",
                   "다 점검하지 못했다", ""]


# ── 걸음(판 3) ────────────────────────────────────────────────────────

DONE, STEP, REFUSED = {"ok": True, "row": "repo-aa", "list": "<x>"}, {"ok": True, "step": "<s>"}, {"ok": False, "step": "<s>", "error": "까닭"}


def verdicts(cases):
    got = call(f"{json.dumps(cases)}.map(function(c){{return R.verdict(c[0],c[1],c[2])}})")
    return [(g["act"], g["why"]) for g in got]


def test_걸음의_답은_보낸_때_보이던_것이_그대로일_때만_받는다():
    assert verdicts([[STEP, False, True], [REFUSED, True, True], [{"ok": False, "error": "막힘"}, False, True]]) == [
        ("step", ""), ("step", ""), ("tell", "막힘")]
    assert verdicts([[STEP, False, False], [{"ok": False, "error": "막힘"}, False, False], [None, False, False]]) == [("", "")] * 3


def test_쓰기의_답은_떠난_뒤에도_버리지_않는다():
    """이미 일어난 일이라 목록은 새로 하고, 안 됐으면 알림으로 말한다."""
    assert verdicts([[DONE, True, True], [DONE, True, False], [REFUSED, True, False]]) == [("done", ""), ("done", ""), ("say", "까닭")]
    assert verdicts([[{**STEP, "ok": True}, True, False]]) == [("", "")]           # 시작하고 떠났다 — 안 된 것이 아니다


def test_끊기면_읽기와_쓰기를_다르게_말한다():
    assert verdicts([[None, False, True], [None, True, True], [None, True, False], [{}, True, True]]) == [
        ("tell", "연결이 끊겼다. 다시 누른다"), ("tell", "연결이 끊겨 됐는지 모른다. 화면을 새로 열어 확인한다"),
        ("say", "연결이 끊겨 됐는지 모른다. 화면을 새로 열어 확인한다"), ("tell", "하지 못했다. 다시 누른다")]


def test_쓰는_길을_안다():
    import repos_steps
    got = call(f"{json.dumps([*repos_steps.PATHS, '/wd/c/abc/repos/add', '/repos/check', ''])}.map(R.writes)")
    assert got == [False, False, True, True, True, False, True, False, True, False, True, True, False, True, False, True, False, False]


def test_확인_칸은_목록_끝이_바닥_칸_위로_보여야_열린다():
    assert call("[[700,650],[659,650],[658,650],[100,650]].map(function(a){return R.ended(a[0],a[1])})") == [False, False, True, True]


# ── 프로젝트 기본(판 4) ───────────────────────────────────────────────

PICK = r"""
var H={},calls=[],reply=null,tick=function(){return new Promise(function(r){setTimeout(r,20)})};
function cls(){var s={};return {add:function(c){s[c]=1},remove:function(c){delete s[c]},has:function(c){return !!s[c]},
  toggle:function(c,v){if(v)s[c]=1;else delete s[c]}}}
function FormData(f){return [['project','p1'],['key',f.radios.filter(function(r){return r.checked})[0].value]]}
function fetch(u,o){calls.push([u,String(o.body)]);
  return reply===null?Promise.reject(new Error('끊김')):Promise.resolve({json:function(){return Promise.resolve(reply)}})}
function radio(v,on){return {type:'radio',value:v,checked:on,defaultChecked:on,closest:function(s){return s==='form[data-repo-now]'?form:null}}}
var said={textContent:'',scrollIntoView:function(){}},save={disabled:false,focus:function(){},hasAttribute:function(){return false}};
var step={matches:function(){return true},querySelector:function(){return said},querySelectorAll:function(){return [save]}};
var form={now:true,at:{action:'/repos/default'},radios:[radio('aa',true),radio('bb',false)],classList:cls(),
  matches:function(s){return s==='form[data-repo-go]'||this.now&&s==='form[data-repo-now]'},
  getAttribute:function(k){return this.at[k]},setAttribute:function(k,v){this.at[k]=v},
  reset:function(){this.radios.forEach(function(r){r.checked=r.defaultChecked})},
  querySelector:function(s){return s==='[data-repo-say]'?said:save},closest:function(s){return s==='.rs-k'?step:null}};
var document={addEventListener:function(k,f){(H[k]=H[k]||[]).push(f)},readyState:'loading',querySelectorAll:function(){return []},
  querySelector:function(){return {querySelector:function(){return step}}}};
var location={hash:''},window={addEventListener:function(){},fetch:fetch,esqRowPanel:{}},esqRowPanel=window.esqRowPanel;
function fire(k,e){(H[k]||[]).forEach(function(f){f(e)})}
function choose(i){form.radios.forEach(function(r,n){r.checked=n===i});fire('change',{target:form.radios[i]})}
function on(){return form.radios.filter(function(r){return r.checked})[0].value}
"""


def pick(steps):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — repos.js 동작 검사를 건너뛴다")
    js = PICK + str(ui.REPOS_JS) + "\n(async function(){var o={};" + steps + "\nconsole.log(JSON.stringify(o));process.exit(0);})();"
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_고르는_걸음은_누르면_바로_보내고_화살표는_보내지_않는다():
    o = pick("""
        fire('keydown',{key:'ArrowDown',target:form.radios[0]});choose(1);await tick();o.moved=calls.length;o.keyed=form.classList.has('rk-keyed');
        var n=0;fire('submit',{target:form,preventDefault:function(){n++}});o.sent=calls.slice();o.stopped=n;await tick();
        fire('pointerdown',{});choose(1);o.busy=[form.at['aria-busy'],save.disabled];o.tap=calls.length;choose(0);o.twice=calls.length;
    """)
    assert (o["moved"], o["keyed"], o["stopped"]) == (0, True, 1)
    assert o["sent"] == [["/repos/default", "project=p1&key=bb"]]                  # 단추나 Enter
    assert (o["tap"], o["twice"], o["busy"]) == (2, 2, ["true", True])               # 보내는 동안의 누름은 한 번 더 안 간다


def test_고르기가_안_되면_앞_값으로_돌아가_같은_행을_다시_누를_수_있다():
    """고른 라디오를 다시 누르면 `change` 가 안 난다 — 앞 값으로 돌려야 다시 보낼 수 있다."""
    o = pick("""
        choose(1);await tick();o.cut=[on(),said.textContent,form.classList.has('rk-keyed')];
        reply={ok:false,error:'까닭'};fire('keydown',{key:'ArrowDown',target:form.radios[0]});choose(1);
        fire('submit',{target:form,preventDefault:function(){}});await tick();o.no=[on(),said.textContent,form.classList.has('rk-keyed')];
    """)
    assert o == {"cut": ["aa", "연결이 끊겨 됐는지 모른다. 화면을 새로 열어 확인한다", False], "no": ["aa", "까닭", False]}


def test_다른_걸음의_폼은_실패해도_적은_값을_지키고_값이_바뀌어도_안_보낸다():
    o = pick("""
        form.now=false;form.radios[1].checked=true;form.radios[0].checked=false;
        fire('submit',{target:form,preventDefault:function(){}});await tick();o.on=on();
        fire('change',{target:{type:'checkbox',closest:function(){return null}}});o.n=calls.length;
    """)
    assert o == {"on": "bb", "n": 1}


@pytest.mark.parametrize("url,want", [
    ("http://h/repos?new=edge&for=decl#new", "/repos"), ("http://h/c/me/repos?new=edge", "/c/me/repos"),
    ("http://h/issues?new=1&for=2", "/issues?new=1&for=2")])
def test_최근_화면은_채운_새_이슈_판을_기억하지_않는다(url, want):
    """주소에서 글이 다시 나오므로 칩이 쿼리까지 기억하면 맡긴 일을 또 맡긴다. 다른 화면의 쿼리는 그대로다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — recent.js 동작 검사를 건너뛴다")
    js = ("var box={};var localStorage={getItem:function(k){return box[k]||null},setItem:function(k,v){box[k]=v}};"
          "var top={querySelector:function(){return {textContent:'저장소'}},getAttribute:function(){return ''},appendChild:function(){}};"
          "var document={querySelector:function(){return top}};"
          f"var window={{}},location=new URL({json.dumps(url)});(function(){{" + (ui_web / "recent.js").read_text(encoding="utf-8")
          + "})();console.log(JSON.parse(box['wd.recent'])[0].p);")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip() == want


def test_채운_판은_담긴_뒤_주소의_쿼리를_뗀다():
    """새 이슈 창(이슈 #20485 판 2) — 채운 링크는 쪽을 옮기지 않아 주소에 채울 이름이 없다. 담은 뒤에는 보던 화면이 아직 저장소 화면일 때만
    답의 `home` 으로 다시 받고, 셸 칸이면 이 창의 알림 하나만 서게 `added` 를 뗀다. 브라우저 동작은 사본 콘솔에서 밟는다."""
    js = (ui_web / "newissue.js").read_text(encoding="utf-8")
    fin = js[js.index("function finish("):js.index("function launched(")]
    assert "/\\/repos$/.test(w.location.pathname)" in fin
    assert "home.replace(/([?&])added=\\d+&?/, '$1')" in fin and "w.location.replace(B + to)" in fin
