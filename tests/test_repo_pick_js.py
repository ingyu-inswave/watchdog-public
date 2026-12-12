"""web/repopick.js(이슈 #20028 판 2) — 누르면 저장하고, 되면 다시 그린 뒤 되돌리기를 내고, 안 되면 앞 값으로 돌린다.

`tests/test_repos_js.py` 와 같은 방식이다: node 에 최소 가짜 DOM 을 두고 스크립트를 실어 문서에 건 듣개를 부른다."""
import json
import shutil
import subprocess

import pytest

import ui

DOM = r"""
var H={},calls=[],says=[],holds=[],gone=[],swaps=0,fresh=[],reply=null;
function cls(){var s={};return {add:function(c){s[c]=1},remove:function(c){delete s[c]},has:function(c){return !!s[c]}}}
var H2={},moved=null,refetched=[],els={};
function part(name,v,frag){return {v:v,getAttribute:function(){return name},hasAttribute:function(k){return k===frag},replaceWith:function(n){swaps++;this.v=n.v;}}}
var parts=[part('tail','옛'),part('promote','그대로')];
var document={addEventListener:function(k,f){(H[k]=H[k]||[]).push(f)},documentElement:{classList:cls()},
  querySelectorAll:function(){return parts},importNode:function(n){return n},querySelector:function(){return moved},
  getElementById:function(i){return els[i]||null}};
var location={pathname:'/issues/7',search:'',hash:'',replace:function(h){gone.push(h)}};
var window={nxToast:function(t,u,x,y,ms){says.push(t);window.undo=u||null;window.ms=ms},addEventListener:function(k,f){H2[k]=f},
  nxRefetch:function(n){refetched.push(n.v)},wdFresh:{hold:function(ms){holds.push(ms)}},URLSearchParams:URLSearchParams};
var wdFresh=window.wdFresh,nxRefetch=window.nxRefetch;
function DOMParser(){this.parseFromString=function(){return {querySelectorAll:function(){return fresh}}}}
function FormData(f){var r=f.radios.filter(function(x){return x.checked})[0];return [['token','T'],['key',r.value]]}
function fetch(u,o){
  if(o.method!=='POST')return Promise.resolve({ok:true,text:function(){return Promise.resolve('')}});
  calls.push([u,String(o.body),o.headers.Accept]);
  return reply===null?Promise.reject(new Error('끊김')):Promise.resolve({json:function(){return Promise.resolve(reply)}});
}
window.fetch=fetch;
function radio(v,on){return {type:'radio',value:v,checked:on,defaultChecked:on}}
var sheet={matches:function(s){return s===':target'}};
var form={radios:[radio('aa',true),radio('bb',false)],at:{action:'/issues/7/repo'},classList:cls(),querySelectorAll:function(){return this.radios},
  getAttribute:function(k){return this.at[k]||null},setAttribute:function(k,v){this.at[k]=v},removeAttribute:function(k){delete this.at[k]},
  closest:function(s){return s==='form[data-repo-pick]'?this:sheet}};
form.radios.forEach(function(r){r.closest=function(){return form}});
function fire(k,e){(H[k]||[]).forEach(function(f){f(e)})}
function choose(i){form.radios.forEach(function(r,n){r.checked=n===i});fire('change',{target:form.radios[i]})}
function on(){return form.radios.filter(function(r){return r.checked})[0].value}
var tick=function(){return new Promise(function(r){setTimeout(r,20)})};
"""


def run(steps, before=""):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — repopick.js 동작 검사를 건너뛴다")
    js = DOM + before + str(ui.REPOPICK_JS) + "\n(async function(){var o={};" + steps + "\nconsole.log(JSON.stringify(o));process.exit(0);})();"
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


OK = "reply={ok:true,changed:true,prev:'aa',key:'bb',toast:'바꿨다'};fresh=[part('tail','새')];"


def test_누르면_저장하고_시트를_닫고_다시_그린_뒤_되돌리기를_낸다():
    o = run(OK + """
        choose(1);o.busy=form.at['aria-busy'];choose(1);await tick();
        o.calls=calls.slice();o.gone=gone;o.parts=parts.map(function(p){return p.v});o.says=says.slice();o.holds=holds.slice();
        o.busy2=form.at['aria-busy']||'';
        reply={ok:true,changed:true,prev:'bb',key:'aa',toast:'되돌렸다'};window.undo();await tick();
        o.back=calls[1];o.said=says[1];o.undoAgain=window.undo;o.end=holds[holds.length-1];
    """)
    assert o["calls"] == [["/issues/7/repo", "token=T&key=bb", "application/json"]]      # 보내는 동안의 누름은 한 번 더 안 간다
    assert (o["busy"], o["busy2"], o["gone"], o["parts"], o["says"]) == ("true", "", ["#_"], ["새", "그대로"], ["바꿨다"])
    assert o["holds"] == [30000, 10000]                                                  # 되돌리기가 서 있는 동안 스스로 새로 고치지 않는다
    assert o["back"] == ["/issues/7/repo", "token=T&key=aa&undo=1", "application/json"]
    assert (o["said"], o["undoAgain"], o["end"]) == ("되돌렸다", None, 0)


def test_앞_값이_태그_없음이면_빈_키로_되돌린다():
    o = run("reply={ok:true,changed:true,prev:'',key:'bb',toast:'x'};choose(1);await tick();window.undo();await tick();o.b=calls[1][1];")
    assert o["b"] == "token=T&key=&undo=1"


@pytest.mark.parametrize("reply,said", [("{ok:false,toast:'거절 까닭'}", "거절 까닭"), ("null", "저장소를 바꾸지 못했다. 다시 고른다")])
def test_안_되면_앞_값으로_돌리고_까닭을_말한다(reply, said):
    o = run(f"reply={reply};choose(1);await tick();o.on=on();o.says=says;o.gone=gone;o.swaps=swaps;o.undo=window.undo;o.hold=holds[1];")
    assert o == {"on": "aa", "says": [said], "gone": [], "swaps": 0, "undo": None, "hold": 0}


def test_되면_다음_실패가_옛_값으로_안_돌아간다():
    o = run(OK + "choose(1);await tick();reply=null;choose(0);await tick();o.on=on();")
    assert o["on"] == "bb"


def test_화살표로_옮기는_동안은_보내지_않고_단추가_보낸다():
    o = run(OK + """
        fire('keydown',{key:'ArrowDown'});choose(1);await tick();o.n=calls.length;o.keyed=form.classList.has('rk-keyed');
        var stopped=0;fire('submit',{target:form,preventDefault:function(){stopped++}});await tick();
        o.sent=calls.length;o.stopped=stopped;o.keyed2=form.classList.has('rk-keyed');
        fire('keydown',{key:'ArrowUp'});fire('pointerdown',{});choose(0);await tick();o.touch=calls.length;
    """)
    assert o == {"n": 0, "keyed": True, "sent": 1, "stopped": 1, "keyed2": False, "touch": 2}


def test_바뀐_것이_없으면_조용히_닫는다():
    o = run("reply={ok:true,changed:false,prev:'bb',key:'bb',toast:''};choose(1);await tick();o.s=says;o.g=gone;o.w=swaps;")
    assert o == {"s": [], "g": ["#_"], "w": 0}


def test_늦게_받는_조각이_든_자리는_바꾼_뒤_다시_받는다():
    o = run(OK + "fresh=[part('tail','머리 줄','data-frag')];choose(1);await tick();o.r=[refetched,parts[0].v];")
    assert o["r"] == [["머리 줄"], "머리 줄"]


def test_확인_중으로_온_머리_줄은_저장소_칸만_바꾸고_다_지어지면_받는다():
    """저장이 세션 목록 캐시를 지운다 — 그대로 바꾸면 있던 띄우기 단추가 「확인 중」에 사라진다."""
    o = run(OK + """
        var was={replaceWith:function(x){this.now=x}};parts[0].querySelector=function(){return was};
        fresh=[part('tail','확인 중','data-refetch')];fresh[0].querySelector=function(){return '새 칸'};
        choose(1);await tick();o.o=[was.now,parts[0].v,refetched];
    """)
    assert o["o"] == ["새 칸", "옛", ["옛"]]


CONFIRM = """var cform={at:{action:'/issues/7/repo','data-repo-confirm':'1'},classList:cls(),querySelectorAll:function(){return []},
  getAttribute:function(k){return k in this.at?this.at[k]:null},setAttribute:function(k,v){this.at[k]=v},removeAttribute:function(k){delete this.at[k]},
  closest:function(s){return s==='form[data-repo-pick]'?this:sheet}};
var _fd=FormData;FormData=function(f){return f===cform?[['token','T'],['confirm','1']]:_fd(f)};"""


def test_맞다는_저장하고_시트를_안_닫고_다시_그린_뒤_되돌리기_없이_알린다():
    """꼬리표와 제목이 어긋난다는 줄의 「맞다」(`form[data-repo-confirm]`) — 저장소는 그대로라 되돌리기가 없고, 어긋남 줄만 지우려 자리를 다시
    그린다. 시트는 닫지 않는다(그 줄이 시트 밖 머리 줄에도 선다). 서버 몫(`confirm=1`)은 tests/test_repo_pick.py 가 잰다(이슈 #20332)."""
    o = run("""reply={ok:true,changed:false,prev:'aa',key:'aa',confirmed:true,toast:'꼬리표가 맞다고 적었다'};fresh=[part('tail','새')];
        var stopped=0;fire('submit',{target:cform,preventDefault:function(){stopped++}});o.busy=cform.at['aria-busy'];await tick();
        o.calls=calls;o.gone=gone;o.parts=parts.map(function(p){return p.v});o.says=says;o.undo=window.undo;o.holds=holds;
        o.stopped=stopped;o.busy2=cform.at['aria-busy']||'';""", CONFIRM)
    assert o["calls"] == [["/issues/7/repo", "token=T&confirm=1", "application/json"]]
    assert (o["stopped"], o["busy"], o["busy2"]) == (1, "true", "")
    assert (o["gone"], o["parts"], o["says"], o["undo"], o["holds"]) == ([], ["새", "그대로"], ["꼬리표가 맞다고 적었다"], None, [30000, 0])


@pytest.mark.parametrize("reply", ["{ok:false,toast:'모르는 이슈다'}", "null"])
def test_맞다가_안_되면_다시_그리지_않고_까닭을_말한다(reply):
    o = run(f"reply={reply};fire('submit',{{target:cform,preventDefault:function(){{}}}});await tick();o.o=[swaps,says.length,gone,window.undo||null];",
            CONFIRM)
    assert o["o"] == [0, 1, [], None]


MOVED = """moved={at:%s,getAttribute:function(k){return k in this.at?this.at[k]:null},remove:function(){this.gone=1}};"""


def test_다른_화면이_바꾸고_보냈으면_같은_알림을_낸다():
    at = {"data-rk-moved": "바꿨다", "data-undo": "", "data-token": "T", "data-action": "/issues/7/repo"}
    o = run("o.says=says.slice();o.holds=holds.slice();o.gone=moved.gone;window.undo();await tick();o.b=calls[0];", MOVED % json.dumps(at))
    assert o == {"says": ["바꿨다"], "holds": [10000], "gone": 1, "b": ["/issues/7/repo", "token=T&key=&undo=1", "application/json"]}


def test_바꾸고_띄운_알림은_되돌리기_없이_4초다():
    o = run("o.o=[says,holds,window.undo,window.ms];", MOVED % json.dumps({"data-rk-moved": "바꾸고 세션을 띄웠다"}))
    assert o["o"] == [["바꾸고 세션을 띄웠다"], [], None, 4000]


SIDE = """var row={open:false,scrollIntoView:function(){}},pickd={focus:function(){this.on=1}};
window.matchMedia=function(){return {matches:%s}};var matchMedia=window.matchMedia,cleaned=[],history={replaceState:function(a,b,u){cleaned.push(u)}};els={'irepo-row':{closest:function(){return row},querySelector:function(){return pickd}}};location.hash='%s';"""


@pytest.mark.parametrize("wide,hash_,opened", [("true", "#irepo", True), ("false", "#irepo", False), ("true", "", False)])
def test_넓은_화면은_시트_주소로_와도_설정_칸의_줄을_편다(wide, hash_, opened):
    o = run("o.o=[row.open,!!pickd.on,cleaned];", SIDE % (wide, hash_))
    assert o["o"] == [opened, opened, ["/issues/7"] if opened else []]


def test_바꾸기는_주소를_안_바꾸고_줄을_편다():
    o = run("var a={closest:function(){return {}}},n=0;fire('click',{target:a,preventDefault:function(){n++}});o.o=[row.open,n];",
            SIDE % ("true", ""))
    assert o["o"] == [True, 1]


def test_다시_그리기는_저장소_값이_보이는_자리만_바꾼다():
    """설정의 다른 줄도 같은 표지를 단다(이슈 #2309) — 저장소를 고르다 거기 친 값을 지우지 않는다. 이름을 대면 그 자리만이다."""
    o = run(OK + """
        parts.push(part('prio','친 값'));fresh=[part('tail','새'),part('prio','서버 값')];
        choose(1);await tick();o.pick=parts.map(function(p){return p.v});
        fresh=[part('tail','또'),part('prio','서버 값')];
        o.ok=await window.wdParts.redraw(['prio']);o.named=parts.map(function(p){return p.v});
        fetch=function(){return Promise.reject(new Error('끊김'))};o.lost=await window.wdParts.redraw(['prio']);
    """)
    assert o == {"pick": ["새", "그대로", "친 값"], "ok": True, "named": ["새", "그대로", "서버 값"], "lost": False}


LAUNCH = """var label={textContent:'저장소를 고르면 띄운다'},cl=cls();cl.add('rk-lock');
var btn={disabled:true,classList:cl,at:{'data-pick-lock':'','data-label':'1회차 띄우기'},
  querySelector:function(s){return s==='.rk-lt'?label:null},getAttribute:function(k){return k in this.at?this.at[k]:null},
  removeAttribute:function(k){delete this.at[k]}};
var lform={querySelector:function(s){return s==='button[data-pick-lock]'&&'data-pick-lock' in btn.at?btn:null}};
function lradio(inBox,owner){return {type:'radio',value:'bb',form:owner,closest:function(s){return s==='[data-launch-pick]'&&inBox?{}:null}}}
"""


def test_띄우기_판의_라디오를_고르면_잠긴_단추가_풀리고_글이_돌아온다():
    """저장은 하지 않는다 — 띄우기 제출이 서버에서 꼬리표를 붙인다. 풀린 뒤 다시 골라도 아무 일이 없다."""
    o = run("fire('change',{target:lradio(true,lform)});await tick();"
            "o.o=[btn.disabled,cl.has('rk-lock'),'data-pick-lock' in btn.at,label.textContent,calls.length];"
            "fire('change',{target:lradio(true,lform)});o.again=label.textContent;", LAUNCH)
    assert o["o"] == [False, False, False, "1회차 띄우기", 0] and o["again"] == "1회차 띄우기"


@pytest.mark.parametrize("inBox,owner", [(False, "lform"), (True, "null")])
def test_띄우기_판_밖의_라디오나_폼_없는_라디오는_단추를_안_푼다(inBox, owner):
    o = run(f"fire('change',{{target:lradio({str(inBox).lower()},{owner})}});o.o=[btn.disabled,label.textContent];", LAUNCH)
    assert o["o"] == [True, "저장소를 고르면 띄운다"]
