"""web/pane.js — 두 셸(데스크톱 칸 셸 `desk.js`, 폰 단계 셸 `stage.js`)이 같이 쓰는 칸 판정·갈고리(이슈 #20200 판 2 작업 2).
node 위에 `window` 하나만 두고 `ui.PANE_JS` 만 싣는다 — 싣는 때에 DOM·브라우저 전역을 만지지 않아야 한다. 갈고리는 가짜 창으로 잰다.
node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — pane.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _run(body, base="", pre=""):
    """`pre`(가짜 전역 — 같은 글 안의 var 라 pane.js 가 그것을 본다) → pane.js → `body`. body 는 `out(값)` 으로 답을 낸다."""
    return _node("var window = {};\n" + f"window.WD_BASE = {json.dumps(base)};\n" + pre + "\n" + str(ui.PANE_JS)
                 + "\nvar WP = window.wdPane, P = WP.pure;\nfunction out(v){ console.log(JSON.stringify(v)); }\n" + body)


def test_pane_loads_without_dom():
    names = _run("out(Object.keys(P));")
    assert {"rel", "pathOf", "keyOf", "apart", "labelOf", "anchorOf", "anchorEl", "unwindCore"} <= set(names)
    assert _run("out([typeof WP.hookHistory, typeof WP.hookPush, typeof WP.writing, typeof WP.paintOf, typeof WP.tell]);") == ["function"] * 5


def test_pure_parts_keep_desk_meaning():
    """옮긴 판정은 desk 에서와 같은 값을 낸다 — 접두 떼기·열쇠·격리 주소·탭 이름."""
    got = _run("out([P.rel('https://h/wd/issues/5?x=1'), P.pathOf('/wd/issues/5#a'), P.keyOf('/issues/5/talk', []), P.keyOf('/', []),"
               " P.keyOf('/infra/claude/x', [['/infra/claude','클로드','i']]), P.apart('/wd/show/k/p.html'), P.labelOf('/secretary/7', []),"
               " P.labelOf('/infra', [['/infra','현황','i']])]);", base="/wd")
    assert got == ["/issues/5?x=1", "/issues/5", "issue", "/issues", "/infra/claude", True, "#7", "현황"]


def test_unwind_core_pairs_moved_push():
    """주소가 바뀐 같은 문서 push 는 past 와 back 에 짝으로 서지만 한 단계다(desk `unwind`) — past 의 떠난 주소가 back 끝과 같으면 둘을 함께 걷는다.
    창이 없으면(쉬는 칸·못 연 칸) past 는 못 되돌리고 back 끝 주소로 간다."""
    past = [{"href": "https://h/b", "moved": True}]
    live = _run(f"out(P.unwindCore({json.dumps(past)}, ['/a','/b'], 1, true, P.rel));")
    assert live["took"] == 1 and live["back"] == ["/a"] and live["p"]["href"] == "https://h/b" and live["u"] is None
    assert live["past"] == []
    dead = _run(f"out(P.unwindCore({json.dumps(past)}, ['/a','/b'], 1, false, P.rel));")
    assert dead["took"] == 1 and dead["p"] is None and dead["u"] == "/b" and dead["back"] == ["/a"] and dead["past"] == past
    # 안 바뀐 push(겹침 시트·조각)는 back 을 건드리지 않는다. 모자라면 took 이 n 보다 작다. 받은 배열은 고치지 않는다
    still = _run("var pa=[{href:'https://h/b', moved:false}], bk=['/a','/b'];"
                 "var r=P.unwindCore(pa, bk, 5, true, P.rel); out([r.took, r.back, r.u, pa.length, bk.length]);")
    assert still == [3, [], "/a", 1, 2]


_FAKE_HISTORY = r"""
var nat=[], steps=[], ret, doc1={};
var H={back:function(){ nat.push('back'); }, go:function(n){ nat.push('go'+n); }};
var w={document:doc1, history:H};
WP.hookHistory(w, function(n){ steps.push(n); return ret; }, function(){ return 7; });
function tick(fn){ setTimeout(fn, 0); }
"""


def test_hook_history_routes_back_to_step():
    """back() 은 한 틱 뒤 step(1), go(-n) 은 step(n), go(n≥0) 은 원래 것, length 는 depth(). step 이 정확히 false 를 내면 원래 back·go 로
    넘긴다(덮개 층이 열린 채 OS 뒤로 — 작업 뒤의 몫). 문서가 바뀌었으면 step 을 안 부른다."""
    got = _run(_FAKE_HISTORY + r"""
var log={};
H.back(); log.sync=steps.slice();
tick(function(){
  log.back=steps.slice();
  H.go(-2); H.go(1); log.fwd=nat.slice(); log.len=H.length;
  tick(function(){
    log.go=steps.slice(); log.nat1=nat.slice();
    ret=false; H.back(); H.go(-3);
    tick(function(){
      log.fell=nat.slice();
      ret=undefined; steps.length=0; nat.length=0; w.document={}; H.back(); H.go(-1);
      tick(function(){
        log.swapped=[steps.slice(), nat.slice()];
        Object.defineProperty(w, 'document', {get:function(){ throw new Error('SecurityError'); }}); H.back();
        tick(function(){ log.sandbox=[steps.slice(), nat.slice()]; out(log); });
      });
    });
  });
});
""")
    assert got["sync"] == [] and got["back"] == [1]
    assert got["fwd"] == ["go1"] and got["len"] == 7
    assert got["go"] == [1, 2] and got["nat1"] == ["go1"]
    assert got["fell"] == ["go1", "back", "go-3"]
    assert got["swapped"] == [[], []]
    assert got["sandbox"] == [[], []]           # 못 읽는 문서로 갔으면 던지지 않고 아무것도 안 한다(이슈 #20439)


_FAKE_FOLD = r"""
var on={}, native=[], st={n:0}, at='https://h/a', pushes=[], moves=[];
function fire(k, e){ (on[k]||[]).forEach(function(f){ f(e); }); }
/* 한 이동 — navigate 를 쏘고, 막지 않았으면 주소를 옮기고 currententrychange 를 쏜다(브라우저 차례) */
function nav(ty, url, hash, set){
  var no=false;
  fire('navigate', {navigationType:ty, hashChange:hash, cancelable:true, destination:{url:url, sameDocument:true}, preventDefault:function(){ no=true; }});
  if(no)return;
  native.push(ty); at=url; if(set)set();
  fire('currententrychange', {navigationType:ty});
}
var H={get state(){ return st; },
  pushState:function(s, _, u){ nav('push', u||at, false, function(){ st=s; }); },
  replaceState:function(s, _, u){ nav('replace', u||at, false, function(){ st=s; }); }};
var L={get href(){ return at; }, replace:function(u){ nav('replace', u, true, function(){ st=null; }); }};
var w={history:H, location:L, scrollX:0, scrollY:40, navigation:{addEventListener:function(k, f){ (on[k]=on[k]||[]).push(f); }}};
function hook(fold){ WP.hookPush(w, function(p){ pushes.push(p); }, function(ty){ moves.push(ty); }, null, fold); }
"""


def test_hook_push_fold_keeps_frame_history_flat():
    """fold(데스크톱 「탭으로」) — pushState 와 조각 이동은 칸 창에 바꿔 적기로 남고, 부르는 쪽은 push 로 듣는다(떠난 자리 하나씩). 진짜 replaceState 는
    replace 그대로다. fold 가 없으면(폰 셸·칸 하나 꼴) 브라우저의 push 그대로다(이슈 #20682)."""
    body = """hook(%s);
H.pushState({ov:1}, '');
H.pushState({ov:2}, '', 'https://h/a?x=1');
nav('push', 'https://h/a?x=1#q', true, function(){ st=null; });
H.replaceState({r:1}, '');
out({native:native, moves:moves, at:at, left:pushes.map(function(p){ return [p.href, p.state, p.y]; })});"""
    left = [["https://h/a", {"n": 0}, 40], ["https://h/a", {"ov": 1}, 40], ["https://h/a?x=1", {"ov": 2}, 40]]
    got = _run(_FAKE_FOLD + body % "true")
    assert got["native"] == ["replace"] * 4
    assert got["moves"] == ["push", "push", "push", "replace"] and got["at"] == "https://h/a?x=1#q"
    assert got["left"] == left
    plain = _run(_FAKE_FOLD + body % "false")
    assert plain["native"] == plain["moves"] == ["push", "push", "push", "replace"] and plain["left"] == got["left"]


def test_hook_push_reports_same_document_push_and_moves():
    """같은 문서 push 는 떠나는 자리(주소·상태·스크롤)를 navigate 때 적어 currententrychange 때 onPush 로 — 주소가 바뀌었는지(moved)는 norm 으로
    견준다. currententrychange 는 무엇이든 onMove(navigationType)."""
    got = _run(r"""
var ls={}, pushes=[], moves=[];
var w={location:{href:'https://h/a'}, history:{state:{s:1}}, scrollX:3, scrollY:4,
       navigation:{addEventListener:function(n, f){ ls[n]=f; }}};
WP.hookPush(w, function(p){ pushes.push(p); }, function(ty){ moves.push(ty); });
ls.navigate({navigationType:'push', destination:{sameDocument:true}}); w.location.href='https://h/a#x';
ls.currententrychange({navigationType:'push'});
ls.navigate({navigationType:'push', destination:{sameDocument:true}});
ls.currententrychange({navigationType:'push'});
ls.navigate({navigationType:'push', destination:{sameDocument:false}});
ls.currententrychange({navigationType:'push'});
ls.currententrychange({navigationType:'replace'});
var ls2={}, p2=[];
var w2={location:{href:'https://h/a?wdslot=1'}, history:{state:null}, scrollX:0, scrollY:0, navigation:{addEventListener:function(n, f){ ls2[n]=f; }}};
WP.hookPush(w2, function(p){ p2.push(p.moved); }, function(){}, function(u){ return u.replace(/\?wdslot=1$/, ''); });
ls2.navigate({navigationType:'push', destination:{sameDocument:true}}); w2.location.href='https://h/a';
ls2.currententrychange({navigationType:'push'});
WP.hookPush({}, function(){}, function(){});
out([pushes, moves, p2]);
""")
    pushes, moves, p2 = got
    assert pushes == [{"href": "https://h/a", "state": {"s": 1}, "x": 3, "y": 4, "moved": True},
                      {"href": "https://h/a#x", "state": {"s": 1}, "x": 3, "y": 4, "moved": False}]
    assert moves == ["push", "push", "push", "replace"]
    assert p2 == [False]


_FAKE_WIN = r"""
function win(o){
  o=o||{};
  var w={wdFresh:{pure:{dirty:function(el){ return !!el.d; }}},
         document:{querySelectorAll:function(){ return o.els||[]; }},
         Event:function(type, opt){ this.type=type; this.cancelable=opt.cancelable; this.defaultPrevented=false; },
         dispatchEvent:function(e){ if(o.stop&&e.type==='beforeunload'&&e.cancelable)e.defaultPrevented=true; return true; }};
  if(o.hold!==undefined)w.wdScreenSend={hold:function(){ return o.hold; }};
  return w;
}
function el(d, ignored){ return {d:d, closest:function(s){ return ignored&&s==='[data-fresh-ignore]'?{}:null; }}; }
"""


def test_writing_sees_inputs_send_hold_and_unload():
    got = _run(_FAKE_WIN + r"""
out([WP.writing(win({els:[el(false), el(true)]})), WP.writing(win({els:[el(true, true)]})),
     WP.writing(win({hold:true})), WP.writing(win({hold:false})), WP.writing(win({stop:true})),
     WP.writing(win({})), WP.writing({}),
     WP.typing(win({els:[el(true)]})), WP.blocked(win({stop:true})), WP.blocked(win({els:[el(true)]}))]);
""")
    assert got == [True, False, True, False, True, False, False, True, True, False]


def test_typing_skips_what_this_device_keeps():
    """기기에 남겨 둔 칸(web/keep.js `held`)은 떠나도 되는 칸이다 — 남기지 못한 칸이 하나라도 있으면 그대로 묻는다."""
    got = _run(_FAKE_WIN + r"""
var a=el(true), c=el(true);
function keep(held, els){ var w=win({els:els}); w.wdKeep={held:held}; return [WP.typing(w), WP.writing(w)]; }
out([keep(function(){ return true; }, [a]), keep(function(x){ return x===a; }, [a, c]), keep(function(){ return false; }, [a])]);
""")
    assert got == [[False, False], [True, True], [True, True]]


def test_typing_mild_skips_filter_boxes_and_get_form_inputs_only():
    """칸 하나 꼴 셸이 「떠나면 잃는 글」을 물을 때(mild)는 거르기 칸과 GET 폼 입력을 뺀다(이슈 #20445 판 2 리뷰 I-1).
    그냥 재면(쉬게 할지 가르는 판정) 그대로 센다. POST 폼 입력은 이름 있는 거르기 칸이어도·textarea 는 GET 폼 안이어도 글이다."""
    got = _run(_FAKE_WIN + r"""
function inp(d, o){ var e=el(d); o=o||{}; e.tagName=o.tag||'INPUT'; e.form=o.form===undefined?null:o.form; e.name=o.name||''; e.hasAttribute=function(a){ return !!o.filter&&a==='data-wd-filter'; }; return e; }
var G={method:'get'}, P={method:'post'}, N={method:''};
function both(els){ var w=win({els:els}); return [WP.typing(w), WP.typing(w, true)]; }
out([
  both([inp(true, {filter:true})]),                              // 폼 밖 거르기 칸
  both([inp(true, {filter:true, form:N})]),                      // method 없는 폼 안 거르기 칸
  both([inp(true, {form:G})]),                                   // GET 폼의 체크 상자·검색 칸
  both([inp(true, {form:P})]),                                   // POST 폼 입력
  both([inp(true, {filter:true, form:P, name:'x'})]),            // POST 폼 안의 이름 있는 거르기 칸은 글
  both([inp(true, {filter:true, form:P})]),                      // 이름이 없으면 안 보내는 칸 — 글이 아니다(단축키 화면)
  both([inp(true, {tag:'TEXTAREA', form:G})]),                   // GET 폼 안 textarea
  both([inp(true)]),                                             // 폼 밖 일반 입력
  both([inp(true, {filter:true}), inp(true, {form:P})]),         // 거르기 칸과 진짜 글이 같이
  both([inp(false, {filter:true})]),
  WP.writing(win({els:[inp(true, {filter:true})]}))
]);
""")
    assert got == [[True, False], [True, False], [True, False], [True, True], [True, True], [True, False], [True, True],
                   [True, True], [True, True], [False, False], True]


def test_typing_filter_skips_only_the_filter_box():
    """탭 꼴 셸의 「쓰는 중」·떠남 물음(이슈 #20485) — 필터 칸에 친 글만 빼고 나머지는 그대로 센다(GET 폼의 검색 칸·POST 폼으로 보내는 칸·진짜 글)."""
    got = _run(_FAKE_WIN + r"""
function inp(d, o){ var e=el(d); e.tagName='INPUT'; e.form=o.form||null; e.name=o.name||''; e.hasAttribute=function(a){ return !!o.filter&&a==='data-wd-filter'; }; return e; }
var G={method:'get'}, P={method:'post'};
out([[inp(true, {filter:true})], [inp(true, {filter:true, form:G})], [inp(true, {form:G})], [inp(true, {filter:true, form:P})], [inp(true, {filter:true, form:P, name:'x'})], [inp(true, {})],
     [inp(true, {filter:true}), inp(true, {form:P})]].map(function(els){ return WP.typing(win({els:els}), 'filter'); }));
""")
    assert got == [False, False, True, False, True, True, True]


def test_typing_mild_keeps_the_issue_window_text():
    got = _run(_FAKE_WIN + r"""
var w=win({els:[]}); w.wdIssueWin={isOpen:function(){ return true; }, dirty:function(){ return true; }};
out([WP.typing(w), WP.typing(w, true)]);
""")
    assert got == [True, True]


_FAKE_TIMER = r"""
var timers=[];
var setTimeout=function(fn, ms){ timers.push({fn:fn, ms:ms}); };
function runAll(){ var n=0; while(timers.length){ timers.shift().fn(); n++; } return n; }
function pwin(fcp){
  return {document:{}, performance:{getEntriesByName:function(n){ return n==='first-contentful-paint'?fcp:[]; },
                                    getEntriesByType:function(t){ return t==='navigation'?[{responseStart:42}]:[]; }}};
}
"""


def test_paint_of_waits_for_first_paint_then_gives_up():
    """0.5초마다 10번 첫 그림을 본다 — 있으면 cb(그 시각, 첫 바이트), 끝내 없으면 cb(null, 첫 바이트). 문서가 바뀌면 부르지 않는다.
    셸이 못 읽는 문서(sandbox)로 가서 `w.document` 읽기가 던져도 오류 없이 그만둔다(이슈 #20439 — 라이브 desk 14 화면 오류)."""
    got = _run(r"""
var seen=[], fcp=[], w=pwin(fcp);
WP.paintOf(w, function(f, t){ seen.push(['a', f, t]); });
var gap=timers.length&&timers[0].ms;
fcp.push({startTime:123}); runAll();
var w2=pwin([]); WP.paintOf(w2, function(f, t){ seen.push(['b', f, t]); });
var polls=runAll();
var w3=pwin([]); WP.paintOf(w3, function(){ seen.push(['c']); }); w3.document={}; runAll();
var w4=pwin([]), err=null; WP.paintOf(w4, function(){ seen.push(['e']); });
Object.defineProperty(w4, 'document', {get:function(){ throw new Error('SecurityError'); }});
try{ runAll(); }catch(x){ err=x.message; }
seen.push(['err', err]);
WP.paintOf(pwin([{startTime:9}]), function(f, t){ seen.push(['d', f, t, timers.length]); });
out([gap, seen, polls]);
""", pre=_FAKE_TIMER)
    gap, seen, polls = got
    assert gap == 500
    assert seen == [["a", 123, 42], ["b", None, 42], ["err", None], ["d", 9, 42, 0]]
    assert polls == 10


def test_tell_sends_the_move_line_from_the_slot_window():
    """재는 줄은 칸 창의 `wdFresh.pure` 로 낱말을 짓고 셸이 `GET <WD_BASE>/fresh?move=` 로 보낸다(keepalive). 관제소 화면이 아니면 조용히 넘긴다."""
    got = _run(r"""
var w={wdFresh:{pure:{movePage:function(p, b){ return 'PG:'+p+':'+b; },
                      moveMark:function(page, how, bf, paint, ttfb){ return [page, how, bf, paint, ttfb].join('|'); }}}};
WP.tell(w, '/issues/5', 'slot-open', 123, 42);
WP.tell(null, '/issues/5', 'slot', 1, null);
WP.tell({}, '/issues/5', 'slot', 1, null);
out(got);
""", base="/wd", pre="var got=[];\nvar fetch=function(u, o){ got.push([u, o]); return {catch:function(){}}; };")
    assert got == [["/wd/fresh?move=" + "PG%3A%2Fissues%2F5%3A%7Cslot-open%7Cfalse%7C123%7C42",
                     {"cache": "no-store", "credentials": "same-origin", "keepalive": True}]]


# ── 칸 사이 보는 저장소(이슈 #20179 판 6 작업 3, r1 판단 53) ─────────────────

_FAKE_PANES = r"""
var calls=[];
function pane(name, o){
  o=o||{};
  var ls=[], w={name:name, document:{addEventListener:function(k, f){ if(k==='wd:scope')ls.push(f); }}};
  if(!o.bare)w.wdScope={follow:function(word, nm){ calls.push([name, word, nm]); if(o.boom)throw new Error('x'); }};
  w.fire=function(d){ ls.forEach(function(f){ f({detail:d}); }); };
  w.ls=ls;
  return w;
}
"""


def test_scope_follow_fans_out_to_the_other_panes_and_the_shell():
    """한 칸에서 고르면 다른 산 칸마다 `wdScope.follow(낱말, 이름)` — 고른 칸은 건너뛴다. 셸 문서(`window`)는 `wdScope.mirror` 로 이름·사외 길
    주소·숫자만 맞춘다(셸에는 다시 받을 목록이 없다). 고르개가 없는 칸·던지는 칸이 있어도 나머지는 따라간다. 따라가게 부른 칸 수를 낸다.
    셸이 `scopeShell` 셋째로 건 idle(word)(창 없는 쉬는 칸 몫)도 부른다."""
    got = _run(_FAKE_PANES + r"""
var a=pane('a'), b=pane('b', {boom:true}), c=pane('c'), d=pane('d', {bare:true});
window.wdScope={mirror:function(word, nm){ calls.push(['shell', word, nm]); }};
var n=WP.scopeFollow([a, b, null, c, d], a, 'watchdog', '관제소');
var n2=WP.scopeFollow([a, c], null, 'all', '전체');
delete window.wdScope;
var n3=WP.scopeFollow([a], c, 'edge', 'EdgeSquare');
WP.scopeShell(function(){ return []; }, function(){ return 1; }, function(word){ calls.push(['idle', word]); });
WP.scopeFollow([], null, 'none', '저장소 없음');
out([n, n2, n3, calls]);
""")
    n, n2, n3, calls = got
    assert n == 2 and n2 == 2 and n3 == 1
    assert calls == [["b", "watchdog", "관제소"], ["c", "watchdog", "관제소"], ["shell", "watchdog", "관제소"],
                     ["a", "all", "전체"], ["c", "all", "전체"], ["shell", "all", "전체"],
                     ["a", "edge", "EdgeSquare"], ["idle", "none"]]


def test_hook_scope_takes_only_the_panes_own_pick():
    """칸 문서의 `wd:scope` 가운데 그 칸이 고른 것(`by: 'pick'`)만 다른 칸에 퍼뜨린다 — 따라간 칸의 알림(`by: 'follow'`)·낱말 없는 것은
    다시 퍼뜨리지 않는다(되먹임이 없다). 칸 창 목록은 셸이 건 `scopeShell(wins, count)` 의 wins 로 그때 읽는다. 한 문서에 두 번 걸어도 한 번이다."""
    got = _run(_FAKE_PANES + r"""
var a=pane('a'), b=pane('b'), c=pane('c'), list=[a, b];
WP.scopeShell(function(){ return list; }, function(){ return 3; });
WP.hookScope(a); WP.hookScope(a); WP.hookScope(b); WP.hookScope(null); WP.hookScope({});
a.fire({word:'edge', name:'EdgeSquare', by:'follow'}); a.fire({word:'', by:'pick'}); a.fire(null);
var quiet=calls.length;
list.push(c);
a.fire({word:'edge', name:'EdgeSquare', by:'pick'});
out([quiet, a.ls.length, calls, WP.paneCount()]);
""")
    quiet, hooked, calls, count = got
    assert quiet == 0 and hooked == 1 and count == 3
    assert calls == [["b", "edge", "EdgeSquare"], ["c", "edge", "EdgeSquare"]]


def test_both_shells_use_the_one_fan_out():
    """데스크톱 셸(`desk.js`)과 폰 단계 껍데기(`stagescope.js`)가 같은 함수를 쓴다 — 칸 창 목록을 걸고(`scopeShell`) 칸 문서마다 듣는다
    (`hookScope`). 폰 껍데기의 옛 따라가기(맨 칸 낱말 지켜보기 `others`)는 걷혔다."""
    desk, stage = str(ui.DESK_JS), str(ui.STAGESCOPE_JS)
    for src in (desk, stage):
        assert "scopeShell(" in src and "hookScope(" in src
    assert "function others(" not in stage and "wdScope.follow(" not in stage
    assert "wdScope.follow(" not in desk
