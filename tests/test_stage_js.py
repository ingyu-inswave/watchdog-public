"""web/stage.js(이슈 #20200 판 2 작업 4) — 폰 단계 껍데기의 순수 판정 `window.wdStageShell.pure`.
node 위에 `window` 하나만 두고 `ui.PANE_JS + ui.STAGEBACK_JS + ui.STAGE_JS`(껍데기 자산과 같은 차례)를 싣는다 — 싣는 때에 DOM 을
만지지 않아야 한다. 단계 지도는 껍데기 몸의 JSON 에서 오므로(작업 5·6) 여기서는 가짜 `info(url) -> {level, parent, tab}` 를 넘긴다.
node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess
from urllib.parse import quote

import pytest

import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — stage.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


# 가짜 단계 지도 — 탭 뿌리 넷, 탭 밖 메뉴 화면 둘, 칸 밖 `/show/…`. tab 은 그 화면 사슬의 뿌리가 탭 뿌리면 그것, 아니면 'menu'
_INFO = r"""
var TABS=['/issues','/decisions','/merge','/inbox'];
function info(u){
  var p=String(u).split(/[?#]/)[0];
  if(/^\/show\//.test(p))return {level:0, parent:'', tab:''};
  var roots={'/issues':1,'/decisions':1,'/merge':1,'/inbox':1,'/sessions':1,'/code':1};
  if(roots[p])return {level:1, parent:'', tab:TABS.indexOf(p)>=0?p:'menu'};
  var m=/^\/issues\/(\d+)(\/talk)?$/.exec(p);
  if(m)return {level:2, parent:'/issues', tab:'/issues'};
  m=/^\/issues\/(\d+)\/.+$/.exec(p);
  if(m)return {level:3, parent:'/issues/'+m[1], tab:'/issues'};
  if(/^\/code\/.+/.test(p))return {level:2, parent:'/code', tab:'menu'};
  if(/^\/ai\/s\//.test(p))return {level:2, parent:'/sessions', tab:'menu'};
  return {level:2, parent:'/issues', tab:'/issues'};
}
"""


def _run(body, base="", pre=""):
    """`pre`(가짜 전역) → pane.js → stageback.js → stage.js → `body`. body 는 `out(값)` 으로 답을 낸다."""
    return _node("var window = {};\n" + f"window.WD_BASE = {json.dumps(base)};\n" + pre + "\n"
                 + str(ui.PANE_JS) + "\n;\n" + str(ui.STAGEBACK_JS) + "\n;\n" + str(ui.STAGE_JS)
                 + "\nvar S = window.wdStageShell, P = S.pure;\nfunction out(v){ console.log(JSON.stringify(v)); }\n"
                 + _INFO + body)


def _many(exprs, pre=""):
    return _run("out([" + ",".join(exprs) + "]);", pre=pre)


def test_stage_loads_without_dom():
    names = _run("out(Object.keys(P));")
    assert {"need", "ladder", "route", "entryTab", "deep", "pickRest", "lock", "release", "retap", "overlayState",
            "traverseIsBack", "pushNow", "loadState", "revive", "histMode", "topAddr", "slotHref"} <= set(names)
    # 머리 상수 — 손맛 값은 여기 하나(esqFeel.K 가 없으면 같은 기본값)
    t = _run("out(S.T);")
    assert t["band"] == 32 and t["slop"] == 8 and t["swipe"] == 0.5 and t["flingV"] == 120 and t["flingMin"] == 60
    assert t["dur"] == 300 and t["fade"] == 150 and t["cap"] == 8 and t["hist"] == "tap"
    assert t["slow"] == 3000 and t["lost"] == 20000 and t["recede"] == 0.3 and t["dim"] == 0.24
    assert t["inEase"] == "cubic-bezier(0.05,0.7,0.1,1)" and t["outEase"] == "cubic-bezier(0.2,0,0,1)"


def test_pinch_free_when_front_is_not_app_document():
    """맨 칸 문서가 앱 문서(`wdView` 있음)가 아니면 껍데기가 `vz-pinch` 를 떼도록 참(#20420 ②) — 리포트·`/show`·아직 안 실린 칸."""
    got = _many(["P.pinchFree({wdView:{}})", "P.pinchFree({})", "P.pinchFree(null)",
                 "P.pinchFree({get wdView(){ throw new Error('다른 출처'); }})"])
    assert got == [False, True, True, True]


def test_head_of_reads_the_marks():
    """칸 문서 `<body>` → 머리 사실(#20420 ③④) — 제목·부제·면 줄과 표지 둘(`data-stage-more`·`data-stage-body` 가 "1" 일 때만 참),
    그 문서 안의 뒤로가 서는 곳의 이름(`data-stage-inner`, 이슈 #20806)."""
    pre = r"""
function B(a){ return {getAttribute:function(k){ return k in a ? a[k] : null; }}; }
"""
    got = _many(["P.headOf(B({'data-stage-title':'제목','data-stage-sub':'#3','data-faces':'[[\"정보\",\"/issues/3\",0]]',"
                 "'data-stage-more':'1','data-stage-body':'1','data-stage-step':'{\"n\":2,\"of\":5,\"prev\":true,\"next\":false}'}))",
                 "P.headOf(B({'data-stage-title':'t','data-faces':'깨짐','data-stage-more':'0','data-stage-inner':'#7 둘레','data-stage-step':'깨짐','data-stage-parent':'[\"/issues/7\",\"#7 정보\"]'}))",
                 "P.headOf(null)"], pre=pre)
    assert got[0] == {"t": "제목", "s": "#3", "faces": [["정보", "/issues/3", 0]], "more": True, "body": True, "back": "", "up": None, "step": {"n": 2, "of": 5, "prev": True, "next": False}}
    assert got[1] == {"t": "t", "s": "", "faces": [], "more": False, "body": False, "back": "#7 둘레", "up": ["/issues/7", "#7 정보"], "step": None}
    assert got[2] is None


def test_the_step_below_takes_the_name_the_page_gave_its_parent_until_it_has_its_own():
    """주소로 바로 연 폰은 아래 단계를 아직 안 실었다(이슈 #20806) — 화면이 말한 부모가 그 칸이면 그 이름, 제 이름이 있으면 그것."""
    got = _many(["P.nameOf({url:'/issues/7', name:''}, ['/issues/7','#7 정보'])",
                 "P.nameOf({url:'/issues/7', name:'제 이름'}, ['/issues/7','#7 정보'])",
                 "P.nameOf({url:'/issues/3', name:''}, ['/issues/7','#7 정보'])",
                 "P.nameOf({url:'/issues/7', name:''}, null)", "P.nameOf(undefined, null)"])
    assert got == ["#7 정보", "제 이름", "", "", ""]


def test_call_slot_reaches_the_front_window_api():
    """머리 ⋮·제목 누름은 맨 칸 창의 API 를 부른다(#20420 ③④) — 칸이 없거나·API 가 없거나·읽다 던지면(다른 출처) false."""
    got = _many(["(function(){ var n=0, w={wdTalkMore:{toggle:function(){ n++; }}}; return [P.callSlot(w,'wdTalkMore','toggle'), n]; })()",
                 "P.callSlot(null,'wdTalkBody','open')",
                 "P.callSlot({},'wdTalkBody','open')",
                 "P.callSlot({wdTalkBody:{open:1}},'wdTalkBody','open')",
                 "P.callSlot({get wdTalkBody(){ throw new Error('다른 출처'); }},'wdTalkBody','open')"])
    assert got == [[True, 1], False, False, False, False]


def test_face_key_and_sum_text():
    """면 옆 수와 단계 1 요약 줄의 판정(계획 작업 9) — 면 주소의 목록 탭 열쇠, 둘째 단계부터는 요약 줄이 없다(머리가 부제를 든다)."""
    got = _many(["P.faceKey('/issues?t=work')", "P.faceKey('/w/c/a/issues?repo=x&t=mine#s')", "P.faceKey('/field')", "P.faceKey('/x?at=work')",
                 "P.faceKey(null)", "P.sumText(1,' 내 차례 7 ·\\n 대기 2 ')", "P.sumText(2,'#3 · 진행 중')", "P.sumText(1,null)"])
    assert got == ["work", "mine", "", "", "", "내 차례 7 · 대기 2", "", ""]


def test_the_face_strip_marks_the_hidden_sides_and_brings_the_lit_tab_in():
    """면 줄이 넘치면(이슈 #20806) 더 밀 수 있는 쪽을 알리고, 켜진 탭이 밖이면 가운데로 오는 만큼 민다. 다 들면 아무것도 안 한다."""
    got = _many(["P.stripOver(0, 390, 390)", "P.stripOver(0, 390, 468)", "P.stripOver(40, 390, 468)", "P.stripOver(77.5, 390, 468)",
                 "P.stripShift({left:0, right:390, width:390}, {left:388, right:452, width:64})", "P.stripShift({left:0, right:390, width:390}, {left:-30, right:20, width:50})",
                 "P.stripShift({left:0, right:390, width:390}, {left:100, right:160, width:60})"])
    assert got == ["", "r", "lr", "l", 225, -200, 0]


def test_counts_are_copied_from_the_front_slot():
    """메뉴 숫자·탭 수·구획 수 줄은 맨 칸 문서에서 베낀다(결정 20351.1) — 껍데기가 따로 묻지 않고, 머리를 다시 그릴 때·메뉴를 갈아 끼울 때·
    칸의 그 원소가 바뀔 때 맞춘다(그리기 실측은 라이브 장면 `counts`)."""
    js = str(ui.STAGE_JS)
    def fn(name):
        i = js.index(f"function {name}(")
        return js[i:js.index("\n  }\n", i)]
    assert "cntSync();" in fn("drawHead") and "cntSync();" in fn("remenu") and "cntSync();" in fn("watchCnt")
    assert "watchCnt(w);" in fn("landed")
    assert "menu-counts" not in js                                              # 묻는 것은 칸 문서의 menucnt.js 하나다


def test_feel_constants_come_from_esqfeel_when_present():
    """손맛 값은 `esqFeel.K` 가 있으면 그것을 읽는다 — 상수 두 벌이 갈라지지 않게."""
    pre = "window.esqFeel={K:{slop:12, swipe:0.4, flingV:200, flingMin:80, dur:250, spring:{stiffness:1}, eat:300}};"
    got = _many(["S.T.slop", "S.T.swipe", "S.T.flingV", "S.T.flingMin", "S.T.dur", "S.T.eat",
                 "P.lock(9,2,20,32)", "P.release('pointerup',160,390,0)", "P.release('pointerup',79,390,500)"], pre=pre)
    assert got == [12, 0.4, 200, 80, 250, 300, None, "pop", "revert"]


def test_need_counts_depth_below_and_guard():
    """이 탭의 깊이−1 에 그 아래로 남은 단계 수(`below`)를 더한다. 지킴 칸은 아래로 아무것도 없는 첫 단계에서만 1."""
    got = _many(["P.need(1,0,false)", "P.need(3,0,false)", "P.need(1,1,false)", "P.need(1,0,true)",
                 "P.need(2,0,true)", "P.need(3,1,true)", "P.need(1,4,true)"])
    assert got == [0, 2, 1, 1, 1, 3, 4]


def test_ladder_order():
    """위에서부터 첫 맞는 줄 — 겹침 닫기 → 이 탭 아래 단계 → 앞에 보던 탭 → 집 탭 첫 단계 → 지킴 칸 알림 → 앱 밖. 겹침이 늘 먼저다.
    집 첫 단계여도 앞에 보던 탭이 있으면 알림이 아니라 그 탭이다(이슈 #20682)."""
    got = _many(["P.ladder({overlay:true, depth:3, prev:true, onHome:false, guard:true})",
                 "P.ladder({overlay:false, depth:2, prev:true, onHome:true, guard:true})",
                 "P.ladder({overlay:false, depth:1, prev:true, onHome:false, guard:true})",
                 "P.ladder({overlay:false, depth:1, prev:true, onHome:true, guard:true})",
                 "P.ladder({overlay:false, depth:1, prev:false, onHome:false, guard:true})",
                 "P.ladder({overlay:false, depth:1, prev:false, onHome:true, guard:true})",
                 "P.ladder({overlay:false, depth:1, prev:false, onHome:true, guard:false})",
                 "P.ladder({overlay:true, depth:1, prev:false, onHome:true, guard:false})"])
    assert got == ["overlay", "pop", "prev", "prev", "home", "hint", "leave", "overlay"]


def test_owes_a_step_only_when_the_history_is_short():
    """통화 중에 누른 알림의 단계는 누름이 없어 기록 칸을 못 쌓는다(이슈 #20871) — 그때만 껍데기가 폰의 뒤로를 맡는다. 더 갈 곳이 없는 자리는 지킴 칸이 모자라도 앱 밖이다."""
    assert _many(["P.owes(0, 1, false)", "P.owes(1, 3, false)", "P.owes(1, 1, false)", "P.owes(2, 1, false)", "P.owes(0, 1, true)"]) == [True, True, False, False, False]


def test_menu_keys():
    """「메뉴」 칸은 뿌리 경로마다 하나다 — 열쇠는 `menu:<경로>`(판 3 앞에 적어 둔 더미의 `menu` 도 메뉴 칸으로 친다)."""
    got = _many(["P.isMenu('menu')", "P.isMenu('menu:/infra')", "P.isMenu('/menu')", "P.isMenu('/issues')", "P.isMenu('')", "P.isMenu(null)",
                 "P.menuKey('/infra?t=1#x')", "P.rootOf('menu:/infra')", "P.rootOf('/issues')"])
    assert got == [True, True, False, False, False, False, "menu:/infra", "/infra", "/issues"]


def test_visit_keeps_each_tab_once_and_newest_last():
    """본 차례 — 갈 탭과 떠난 탭을 빼고 떠난 탭을 맨 뒤에. 받은 차례는 고치지 않는다."""
    got = _run("""
var o=['/issues','/merge','/decisions'], snap=JSON.stringify(o);
out([P.visit([], '/issues', '/merge'), P.visit(o, 'menu:/infra', '/merge'), P.visit(o, '/issues', '/decisions'), P.visit(null, '/issues', '/merge'),
     JSON.stringify(o)===snap]);
""")
    assert got == [["/issues"], ["/issues", "/decisions", "menu:/infra"], ["/merge", "/issues"], ["/issues"], True]


def test_below_counts_what_is_left_under_this_tab():
    """이 탭 첫 단계 아래로 남은 단계 수 — 차례의 더미 깊이 합 + 맨 밑(차례의 맨 앞, 비었으면 지금 탭)이 집이 아니면 집 첫 단계 하나.
    더미가 없는 탭은 안 센다(맨 밑으로도 안 친다)."""
    got = _run("""
var s={'/issues':[1,2], '/merge':[1], 'menu:/infra':[1,2,3], '/gone':[], '/none':null}, H='/issues';
out([P.below([], s, '/issues', H), P.below([], s, '/merge', H), P.below(['/issues'], s, '/merge', H),
     P.below(['/issues','menu:/infra'], s, '/merge', H), P.below(['/merge','/issues'], s, 'menu:/infra', H),
     P.below(['/merge'], s, '/issues', H), P.below(['/gone','/issues'], s, '/merge', H), P.below(['/none'], s, '/issues', H)]);
""")
    assert got == [0, 1, 2, 5, 4, 2, 2, 0]


def test_search_that_comes_back_counts_one_more_step():
    """검색에서 고른 결과로 떠난 칸(`again`)과 되살린 검색이 서 있는 칸(`held`)은 이력 칸을 하나씩 더 쌓아 둔다 — 뒤로 온 때는 누름이 없어
    못 쌓는다. 맨 칸의 `again` 은 뒤로로 드러난 것이 아니라 안 센다. 되살린 검색이 서 있으면 지킴 칸은 안 센다."""
    got = _run("""
var A={again:{q:'x'}}, B={held:{s:{}}}, N={}, H='/issues';
function b(order, s, cur){ return P.below(order, s, cur, H); }
out([b([], {'/issues':[A, N]}, '/issues'), b([], {'/issues':[A]}, '/issues'), b([], {'/issues':[B]}, '/issues'), b([], {'/issues':[A, B]}, '/issues'),
     b(['/issues'], {'/issues':[A], '/merge':[N]}, '/merge'), b(['/issues'], {'/issues':[A, N, B], '/merge':[N]}, '/merge'),
     P.need(1, b([], {'/issues':[B]}, '/issues'), true), P.need(2, b([], {'/issues':[A, N]}, '/issues'), true),
     P.ladder({held:true, depth:3, prev:true}), P.paneBack({depth:1, onHome:true, guard:true, hist:1, held:true})]);
""")
    assert got == [1, 0, 1, 2, 2, 5, 1, 2, "overlay", "step"]


# 뒤로 한 번이 가는 곳 — 실제 기록 흉내. 기록 줄 J(칸마다 위층 번호)와 자리 at 을 두고 껍데기의 앞으로 가는 이동(열기·탭·메뉴)과 뒤로를
# 순수 판정으로 그대로 밟는다. 앞으로 갈 때는 누름이 있어 모자란 칸을 쌓고, 뒤로는 기록이 먼저 한 칸 물러난 뒤 화면이 따라간다(누름이 없어 못
# 쌓는다). 걸음마다 쌓은 칸 수가 `need` 와 같아야 한다
_WALK = r"""
var H='/issues', cur, stacks, order, guard, hist, bad, log, tip;
function st(){ return stacks[cur]; }
function below(){ return P.below(order, stacks, cur, H); }
function need(){ return P.need(st().length, below(), guard); }
function end(){ return cur===H&&st().length===1&&below()===0; }
function top(){ return st()[st().length-1]; }
function at(){ return top().u||top(); }
function begin(tab, chain){ cur=tab; stacks={}; stacks[tab]=chain.slice(); order=[]; guard=false; hist=0; bad=[]; log=[]; tip=0; }
function tap(f){ if(end())guard=true; hist=Math.max(hist, need()); f(); hist=need(); }        /* 앞으로 — 누름 안이라 모자라면 쌓고 넘치면 껍데기 go 가 걷는다 */
function go(tab){ if(tab===cur)return; order=P.visit(order, cur, tab); cur=tab; if(!stacks[tab]||!stacks[tab].length)stacks[tab]=[P.rootOf(tab)]; top().again=0; }
function pick(f){ var s=st(); s[s.length-1]={u:at(), again:1}; f(); }      /* 검색 창에서 결과를 고른다 — f 는 그 결과로 가는 이동 */
function tab(t){ tap(function(){ go(t); }); }
function open(u){ tap(function(){ st().push(u); }); }
function menu(u){ tap(function(){ if(P.isMenu(cur)){ st().push(u); return; } var k=P.menuKey(u); if(k!==cur)stacks[k]=[u]; order=P.visit(order, cur, k); cur=k; }); }
function back(){
  var prev=order.length?order[order.length-1]:null, how=P.ladder({held:!!top().held, depth:st().length, prev:prev!=null, onHome:cur===H, guard:guard});
  if(how==='leave'){ log.push('앱 밖'); return; }
  hist--;
  if(top().held){ top().held=0; log.push('검색 닫힘'); if(end())guard=false; if(hist!==need())bad.push([log.length, hist, need()]); return; }
  if(how==='hint'){ guard=false; log.push('알림'); }
  else{
    if(how==='pop')st().pop();
    else if(how==='prev'){ order=order.slice(0, -1); cur=prev; }
    else{ cur=H; stacks[H]=(stacks[H]||[H]).slice(0, 1); }
    if(top().again){ if(how!=='home')top().held=1; top().again=0; }
    if(end())guard=false;
    log.push((top().held?'검색 · ':'')+at());
  }
  if(hist!==need())bad.push([log.length, hist, need()]);
}
"""


@pytest.mark.parametrize("steps,want", [
    # 이슈 → 머지 큐 → 결정
    ("begin(H,[H]); tab('/merge'); tab('/decisions'); back(); back(); back();", ["/merge", "/issues", "앱 밖"]),
    # 이슈 상세 → 대시보드(메뉴)
    ("begin(H,[H]); open('/issues/7'); menu('/infra'); back(); back(); back();", ["/issues/7", "/issues", "앱 밖"]),
    # 대시보드 → 배치 — 메뉴 화면 위에 쌓인다
    ("begin(H,[H]); menu('/infra'); menu('/batch'); back(); back();", ["/infra", "/issues"]),
    # 대시보드에서 시작 → 이슈 탭 → 머지 큐 메뉴
    ("begin('menu:/infra',['/infra']); tab(H); menu('/mq'); back(); back(); back(); back();", ["/issues", "/infra", "/issues", "앱 밖"]),
    # 메뉴 화면 → 하단 탭 → 다른 메뉴 화면
    ("begin(H,[H]); menu('/infra'); tab('/decisions'); menu('/batch'); back(); back(); back();", ["/decisions", "/infra", "/issues"]),
    # 오간 탭은 한 번만 — 이슈 상세 → 결정 상세 → 이슈(보던 상세) → 결정(보던 상세)
    ("begin(H,[H]); open('/issues/7'); tab('/decisions'); open('/decisions/x'); tab(H); tab('/decisions'); back(); back(); back(); back();",
     ["/decisions", "/issues/7", "/issues", "앱 밖"]),
    # 지킴 칸 — 집 첫 단계에서 한 번 누른 뒤 알림, 그다음이 앱 밖
    ("begin(H,[H]); tap(function(){}); back(); back();", ["알림", "앱 밖"]),
    # 검색에서 고른 결과 — 뒤로 한 번에 검색이 되살고, 한 번 더에 닫힌다. 되살린 검색에서 또 골라도 같다
    ("begin(H,[H]); pick(function(){ open('/issues/7'); }); back(); back(); back();", ["검색 · /issues", "검색 닫힘", "앱 밖"]),
    ("begin(H,[H]); pick(function(){ open('/issues/7'); }); back(); pick(function(){ open('/issues/8'); }); back(); back(); back();",
     ["검색 · /issues", "검색 · /issues", "검색 닫힘", "앱 밖"]),
    # 결과가 다른 탭이거나 메뉴 화면이다
    ("begin(H,[H]); open('/issues/7'); pick(function(){ tab('/merge'); }); back(); back(); back();", ["검색 · /issues/7", "검색 닫힘", "/issues"]),
    ("begin(H,[H]); pick(function(){ menu('/infra'); }); menu('/batch'); back(); back(); back();", ["/infra", "검색 · /issues", "검색 닫힘"]),
    # 탭을 눌러 드러난 칸은 되살리지 않는다
    ("begin(H,[H]); pick(function(){ tab('/merge'); }); tab(H); back(); back();", ["/merge", "/issues"]),
    # 깊은 진입(결정 상세로 바로) — 첫 단계, 집, 앱 밖
    ("begin('/decisions',['/decisions','/decisions/x']); tap(function(){}); back(); back(); back();", ["/decisions", "/issues", "앱 밖"]),
])
def test_back_walks_what_was_seen_with_real_history(steps, want):
    got = _run(_WALK + steps + "out([log, bad]);")
    assert got == [want, []]


def test_random_walks_keep_the_count():
    """탭·메뉴·열기·뒤로를 마구 섞어도 걸음마다 쌓은 칸 수가 `need` 와 같고, 뒤로만 누르면 끝내 앱 밖이다."""
    got = _run(_WALK + r"""
var seed=7, miss=[], stuck=0, r, n, i, T=['/issues','/decisions','/merge'], M=['/infra','/batch','/code'];
function rnd(k){ seed=(seed*1103515245+12345)%2147483648; return Math.floor(seed/65536)%k; }
for(r=0;r<200;r++){
  if(rnd(2))begin(H, [H]); else begin('menu:/infra', ['/infra']);
  tap(function(){});
  for(i=0;i<30;i++){
    n=rnd(6);
    if(n===5)pick(function(){ if(rnd(2))open('/issues/'+rnd(9)); else menu(M[rnd(3)]); });
    else if(n===0)tab(T[rnd(3)]); else if(n===1)menu(M[rnd(3)]); else if(n===2)open('/issues/'+rnd(9));
    else if(P.ladder({depth:st().length, prev:!!order.length, onHome:cur===H, guard:guard})!=='leave')back();
  }
  for(i=0;i<99&&log[log.length-1]!=='앱 밖';i++)back();
  if(log[log.length-1]!=='앱 밖')stuck++;
  miss=miss.concat(bad);
}
out([miss.slice(0, 3), stuck]);
""")
    assert got == [[], 0]


def test_route_rules():
    rows = [
        # (from, to, nav, 기대)
        ("/issues", {"url": "/issues/5"}, "push", {"act": "push"}),                       # 단계 2 링크
        ("/issues/5/report/3", {"url": "/issues/9"}, "push", {"act": "push"}),            # 리포트 안 다른 이슈
        ("/issues/5", {"url": "/issues/5/report/3"}, "push", {"act": "push"}),            # 상세의 리포트 카드 — 단계 3(형제 면 아님)
        ("/code/r/main", {"url": "/code/r/main/src"}, "push", {"act": "push"}),           # /code 마디 누름
        ("/issues/5", {"url": "/decisions"}, "push", {"act": "tab", "tab": "/decisions"}),
        ("/issues/5", {"url": "/sessions"}, "push", {"act": "menu"}),                     # 탭 밖 메뉴 화면
        ("/issues/5", {"url": "/issues/5/talk"}, "push", {"act": "replace"}),             # 같은 이슈 형제 면
        ("/issues?f=open", {"url": "/issues?f=all"}, "push", {"act": "replace"}),         # 같은 경로, 질의만 다름
        ("/code/r", {"url": "/code/r/x"}, "replace", {"act": "replace"}),                 # 화면 스크립트 location.replace
        ("/issues/5", {"url": "/issues/5"}, "form", {"act": "land"}),
        ("/issues/5", {"url": "/issues/5"}, "reload", {"act": "land"}),
        ("/issues/5", {"url": "/show/k/a.html"}, "push", {"act": "out"}),                 # 칸 밖 문서
        ("/issues/5", {"url": "/issues/9", "other": True}, "push", {"act": "out"}),       # 다른 출처
        ("/issues/5", {"url": "/issues/9"}, "blank", {"act": "out"}),                     # target=_blank
    ]
    got = _many([f"P.route({json.dumps(f)}, {json.dumps(t)}, {json.dumps(n)}, info)" for f, t, n, _ in rows])
    assert got == [want for *_, want in rows]
    # 같은 경로의 조각만 다름도 칸 안 replace. 문자열 꼴 to 도 받는다
    assert _run("out([P.route('/issues/5', '/issues/5#d4', 'push', info), P.route({url:'/issues'}, '/inbox', 'push', info)]);") == \
        [{"act": "replace"}, {"act": "tab", "tab": "/inbox"}]


def test_new_window_link_that_stays_in_the_app():
    """새 창 링크·`window.open` 가운데 새 단계로 열 것(이슈 #20682) — 관제소 화면이면 참. 다른 출처, 원본·내려받기, 칸에 못 서는 문서, 지도가
    모르는 주소, 보조 글쇠, 이름 붙은 창은 그대로 새 창이다. 지도와 원본 목록은 껍데기가 읽는 실제 것이다."""
    import stageshell
    rows = [
        ({"url": "/issues/5/report/3"}, True), ({"url": "/issues/5/report/3", "target": "_BLANK"}, True),
        ({"url": "/issues/9?x=1#d2"}, True), ({"url": "/decisions"}, True), ({"url": "/code/edge/main/blob/a.py#L3"}, True),
        ({"url": "/docs/console/guide-map.html"}, True), ({"url": "/merge/40/gate"}, True),
        ({"url": "/issues/5/report/3?dl=1"}, False), ({"url": "/issues/5/report/3?a=1&dl=1#x"}, False),
        ({"url": "/issues/5/report/3", "download": True}, False), ({"url": "/issues/5/report/3", "mod": True}, False),
        ({"url": "/issues/5/report/3", "other": True}, False), ({"url": "/issues/5/report/3", "target": "wd-talk-5"}, False),
        ({"url": "/issues/9", "features": "noopener,noreferrer"}, True), ({"url": "/issues/9", "features": "popup,width=560"}, False),
        ({"url": "/issues/5/file/9"}, False), ({"url": "/issues/5/file/9/img"}, False),
        ({"url": "/issues/5/report/3/a/m.html"}, False), ({"url": "/code/edge/main/preview/a.html"}, False),
        ({"url": "/code/edge/main/raw/a.png"}, False), ({"url": "/merge/40/log"}, False), ({"url": "/show/k1/p.html"}, False),
        ({"url": "/o/remote-view/e"}, False), ({"url": "/f/x/a.txt"}, False), ({"url": "/nowhere"}, False), ({}, False),
    ]
    m = stageshell.stage_map()
    got = _run(f"var M={json.dumps(m)}, I=P.mapInfo(M);out({json.dumps([o for o, _ in rows])}"
               ".map(function(o){ return P.inApp(Object.assign({target:'_blank'}, o), I, M.raw); }));")
    assert [(o, g) for (o, _), g in zip(rows, got)] == rows
    assert _run(f"var M={json.dumps(m)}, I=P.mapInfo(M);out([null, ''].map(function(t){{ "
                "return P.inApp({url:'/issues/9', target:t}, I, M.raw); }));") == [True, True]      # `window.open(주소)`


def test_popover_owes_one_history_entry():
    """칸 문서의 네이티브 popover(이슈 #20682) — 떴는데 칸이 없으면 쌓고, 닫혔는데 칸이 남았으면 걷고, 뒤로로 칸이 걷혔으면 닫는다. 브라우저의 뒤로 뒤에
    누름이 없으면 안 쌓는다(쌓으면 다음 뒤로가 관제소를 떠난다). 제 칸을 쌓은 다른 겹침이 위에 있으면 손대지 않는다."""
    rows = [
        ({"open": True}, "push"), ({"open": True, "pv": True}, ""), ({"pv": True}, "back"), ({}, ""),
        ({"open": True, "cold": True}, ""), ({"pv": True, "cold": True}, "back"),
        ({"open": True, "pop": True}, "hide"), ({"open": True, "pop": True, "pv": True}, ""), ({"pop": True}, ""),
        ({"open": True, "over": True}, ""), ({"open": True, "over": True, "pop": True}, ""),
    ]
    got = _many([f"P.popoverStep({json.dumps(o)})" for o, _ in rows])
    assert [(o, g) for (o, _), g in zip(rows, got)] == rows


def test_entry_tab_and_menu():
    got = _many(["P.entryTab(['/decisions','/issues/5'], TABS)", "P.entryTab(['/issues','/issues/5','/issues/5/report/1'], TABS)",
                 "P.entryTab(['/sessions','/ai/s/x'], TABS)", "P.entryTab([], TABS)",
                 "P.entryTab(['/merge'], [['/merge','머지','i'],['/issues','이슈','i']])"])
    assert got == ["/decisions", "/issues", "menu:/sessions", "menu", "/merge"]


_DEEP = r"""
function E(id, url){ return {id:id, url:url}; }
var st={cur:'/decisions', stacks:{
  '/issues':[E('a','/issues'), E('b','/issues/3'), E('c','/issues/3/report/1')],
  '/decisions':[E('d','/decisions'), E('e','/issues/7')]}};
var snap=JSON.stringify(st);
var chain=[E('n0','/issues'), E('n1','/issues/5/talk')];
function ids(s){ return s?s.map(function(x){ return x.id; }):s; }
function dirtyOf(set){ return function(e){ return !!set[e.id]; }; }
"""


def test_deep_keeps_dirty_and_other_tabs():
    """쓰는 중 알림(판단 45) — 그 탭만 첫 단계 위를 걷고 사슬을 쌓는다. 다른 탭 더미와 그 쓰던 글(e)은 그대로, 걷을 칸에 쓰던 글이 있으면
    걷지 않고 그 위에 쌓는다. 첫 단계만 쓰던 글이면 첫 단계는 어차피 남으니 1. 받은 상태는 고치지 않는다."""
    got = _run(_DEEP + r"""
var none=P.deep(st, '/issues', chain, dirtyOf({e:1}));
var above=P.deep(st, '/issues', chain, dirtyOf({b:1, e:1}));
var first=P.deep(st, '/issues', chain, dirtyOf({a:1}));
out([none.keep, ids(none.stacks['/issues']), ids(none.drop), none.cur, ids(none.stacks['/decisions']),
     none.stacks['/decisions'][1]===st.stacks['/decisions'][1],
     above.keep, ids(above.stacks['/issues']), ids(above.drop),
     first.keep, ids(first.stacks['/issues']),
     JSON.stringify(st)===snap]);
""")
    assert got == [1, ["a", "n1"], ["b", "c"], "/issues", ["d", "e"], True,
                   3, ["a", "b", "c", "n1"], [],
                   1, ["a", "n1"],
                   True]


def test_deep_builds_missing_tab_and_keeps_menu():
    """더미가 없는 탭은 사슬 그대로 선다. 「메뉴」 칸도 다른 탭으로 가면 남는다 — 뒤로가 돌아올 자리다(이슈 #20682, 판단 19 를 바꿨다)."""
    got = _run(_DEEP + r"""
var s2={cur:'menu', stacks:{'/issues':[E('a','/issues')], menu:[E('m','/sessions'), E('m2','/ai/s/x')]}};
var r=P.deep(s2, '/merge', [E('g','/merge'), E('h','/merge/12/gate')], dirtyOf({}));
var k=P.deep(s2, '/merge', [E('g','/merge')], dirtyOf({m2:1}));
var mm=P.deep(s2, 'menu', [E('s','/code'), E('t','/code/r')], dirtyOf({}));
out([ids(r.stacks['/merge']), ids(r.stacks.menu), ids(r.drop), ids(r.stacks['/issues']),
     ids(k.stacks.menu), ids(k.drop), ids(mm.stacks.menu), ids(mm.drop)]);
""")
    assert got == [["g", "h"], ["m", "m2"], [], ["a"],
                   ["m", "m2"], [], ["s", "t"], ["m", "m2"]]


def test_pick_rest_skips_top_and_dirty():
    """살아 있는 칸이 상한을 넘으면 지금 탭 맨 위가 아니고 쓰던 글이 없는 칸 가운데 가장 오래 안 본 것(판단 50). 쉬는 칸은 세지 않는다."""
    got = _run(r"""
function E(id, saw, rest){ return {id:id, saw:saw, rest:rest||null}; }
var stacks={'/issues':[E('i0',5), E('i1',1), E('i2',9)], '/decisions':[E('d0',2), E('d1',3)], menu:[E('m0',4), E('m1',6), E('m2',7)],
            '/merge':[E('g0',8)]};
var dirty=function(e){ return e.id==='i1'; };
var nine=P.pickRest(stacks, '/issues', 8, dirty);
var lowFirst=P.pickRest({'/issues':[E('a',9), E('b',8)], '/merge':[E('c',0)]}, '/merge', 2, function(){ return false; });
stacks['/merge'][0].rest={anchor:null};
var eight=P.pickRest(stacks, '/issues', 8, dirty);
out([nine, lowFirst, eight, P.pickRest({}, '/issues', 8, null)]);
""")
    assert got == ["d0", "a", None, None]


def test_pick_rest_prefers_covered_panes_over_other_tab_tops():
    """쉴 칸(판단 50, 결정 20200.4 「숨은 탭도 늘 받는다」) — 같은 더미의 덮인 아래 칸을 먼저 쉬게 한다. 다른 탭의 맨 칸은 변경을
    받아 돌아오면 바로 최신이어야 하니 덮인 아래 칸이 하나도 없을 때만(그 가운데 가장 오래 안 본 것) 쉰다. 쓰던 글 칸은 둘 다 아니다."""
    got = _run(r"""
function E(id, saw, rest){ return {id:id, saw:saw, rest:rest||null}; }
var no=function(){ return false; };
var a=P.pickRest({'/issues':[E('i0',1)], '/merge':[E('g0',2), E('g1',50)], '/inbox':[E('n0',3)]}, '/merge', 3, no);
var b=P.pickRest({'/issues':[E('i0',9)], '/merge':[E('g0',2)], '/inbox':[E('n0',5)]}, '/merge', 2, no);
var c=P.pickRest({'/issues':[E('i0',1), E('i1',9)], '/merge':[E('g0',2)], '/inbox':[E('n0',0)]}, '/merge', 3, function(e){ return e.id==='i0'; });
var d=P.pickRest({'/issues':[E('i0',1, {anchor:null}), E('i1',9)], '/merge':[E('g0',2), E('g1',3)], '/inbox':[E('n0',0)]}, '/merge', 3, no);
out([a, b, c, d]);
""")
    # a: 덮인 아래 칸 i0? 아니다 — i0 은 /issues 의 맨 칸. 덮인 것은 g0 하나 → g0
    # b: 덮인 아래 칸이 없다 → 다른 탭 맨 칸 가운데 가장 오래 안 본 n0
    # c: 덮인 i0 은 쓰던 글 → 다른 탭 맨 칸 n0
    # d: 쉬는 칸은 세지도 고르지도 않는다 — 덮인 g0(지금 탭의 아래 칸)
    assert got == ["g0", "n0", "n0", "g0"]


def test_lock_and_release():
    got = _many(["P.lock(9,2,20,32)", "P.lock(9,2,40,32)", "P.lock(3,2,10,32)", "P.lock(-9,2,10,32)", "P.lock(4,9,10,32)",
                 "P.release('pointerup',195,390,0)", "P.release('pointerup',194,390,0)",
                 "P.release('pointerup',61,390,120)", "P.release('pointerup',59,390,500)"])
    assert got == ["back", "none", None, "none", "none", "pop", "revert", "pop", "revert"]


def test_cancel_always_reverts():
    """한 손짓 = 한 단계(판단 54) — OS 가 손짓을 가져가면(pointercancel) 넘김을 판정하지 않는다. 걷으면 OS 뒤로와 겹쳐 두 단계가 빠진다."""
    got = _many(["P.release('pointercancel',390,390,999)", "P.release('pointercancel',0,390,0)",
                 "P.release('pointercancel',200,390,0)"])
    assert got == ["revert", "revert", "revert"]


def test_retap():
    got = _many(["P.retap(3,false)", "P.retap(2,true)", "P.retap(1,true)", "P.retap(1,false)"])
    assert got == ["first", "first", "top", "sheet"]


def test_overlay_state_keys():
    """제 이력 칸을 쌓는 겹침(판단 52)의 열쇠 여섯 — `noteover.js` 는 칸 안에서 안 쌓는다. 껍데기 칸(`wdStage`)은 겹침이 아니다."""
    keys = ["{esqSheet:1}", "{fab:1}", "{sw:1}", "{tm:1}", "{rsv:1}", "{ss:0}", "{sheet:1}", "{pick:1}"]
    got = _many([f"P.overlayState({k})" for k in keys] + ["P.overlayState({wdStage:2})", "P.overlayState(null)",
                                                           "P.overlayState(undefined)", "P.overlayState({})"])
    assert got == [True] * 8 + [False] * 4


def test_open_layer_ignores_closed_sheet_entry():
    """「겹침이 열려 있다」는 지금 열린 겹침만이다(판 3 정한 것 1) — 맨 칸 `history.state` 가 겹침 표지여도 그 겹침의 DOM 이
    닫혀 있으면(`'act'` 로 닫힌 시트가 남긴 칸·`{fab:2}`) 아니다. 껍데기 칸(`wdStage`)과 빈 상태는 늘 아니다."""
    # 닫히는 중인 ＋ 의 칸(`{fab:1}`)만 — 칸을 눌러 닫은 `{fab:2}` 와 다른 겹침은 아니다(이슈 #20679)
    assert _many([f"P.fabLeaving({s})" for s in ("{fab:1}", "{fab:2}", "{esqSheet:1}", "null", "undefined")]) == [True, False, False, False, False]
    got = _many(["P.layerOpen({esqSheet:1}, function(){ return false; })",
                 "P.layerOpen({esqSheet:1}, function(s){ return s===P.OPEN_SEL.esqSheet; })",
                 "P.layerOpen({esqSheet:1, n:2}, function(s){ return s===P.OPEN_SEL.esqSheet; })",
                 "P.layerOpen({fab:2}, function(){ return false; })",
                 "P.layerOpen({fab:1}, function(s){ return s===P.OPEN_SEL.esqSheet; })",
                 "P.layerOpen({ss:2}, function(s){ return s===P.OPEN_SEL.ss; })",
                 "P.layerOpen(null, function(){ return true; })",
                 "P.layerOpen({wdStage:2}, function(){ return true; })",
                 "P.layerOpen({sheet:1}, function(s){ return s===P.OPEN_SEL.sheet; })",
                 "P.layerOpen({sheet:1}, function(){ return false; })",
                 "P.layerOpen({pick:1}, function(s){ return s===P.OPEN_SEL.pick; })",
                 "P.layerOpen({iw:1}, function(s){ return s===P.OPEN_SEL.iw; })",
                 "P.layerOpen({iw:1}, function(){ return false; })",
                 "P.layerOpen({ask:1}, function(s){ return s===P.OPEN_SEL.ask; })",
                 "P.layerOpen({ask:1}, function(){ return false; })",
                 "P.layerOpen({bk:2}, function(s){ return s===P.OPEN_SEL.bk; })",
                 "P.layerOpen({bk:1}, function(){ return false; })",
                 "P.layerOpen({pv:1}, function(s){ return s===':popover-open'; })"])
    assert got == [False, True, True, False, False, True, False, False, True, False, True, True, False, True, False, True, False, True]


def test_open_sel_covers_every_overlay():
    """열림 선택자 표의 열쇠는 제 이력 칸을 쌓는 겹침 열쇠(`OVERLAY_KEYS`)와 같고, 값은 모두 빈 글이 아니다."""
    import re
    src = str(ui.STAGE_JS)
    keys = json.loads(re.search(r"var OVERLAY_KEYS=(\[[^\]]*\])", src).group(1).replace("'", '"'))
    got = _run("out({keys:Object.keys(P.OPEN_SEL).sort(), vals:Object.keys(P.OPEN_SEL).map(function(k){ return P.OPEN_SEL[k]; })});")
    assert got["keys"] == sorted(keys)
    assert all(isinstance(v, str) and v.strip() for v in got["vals"])


def test_overlay_keys_cover_every_pushed_layer():
    """칸 문서가 제 기록 칸으로 쌓는 겹침 열쇠(`pushState({열쇠:…})`·secwin.js 의 `push: {열쇠: …}`)는 모두 `OVERLAY_KEYS` 에 있다 —
    #20243 판 2 의 조수 창 시트(`{sheet:1}`·`{pick:1}`)가 표에 없어 껍데기가 그 시트를 겹침으로 못 보던 것의 그물."""
    import re
    src = str(ui.STAGE_JS)
    keys = set(json.loads(re.search(r"var OVERLAY_KEYS=(\[[^\]]*\])", src).group(1).replace("'", '"')))
    from pathlib import Path
    web = Path(__file__).resolve().parent.parent / "web"
    pushed = {}
    for f in sorted(web.glob("*.js")):
        if f.name in ("stage.js", "desk.js"):          # 셸 문서의 위층 기록이다 — 폰 껍데기의 칸 문서에는 실리지 않는다
            continue
        if f.name == "share.js":                       # `/app/share` 만 싣는다 — 껍데기가 안 싸는 문서다(이슈 #20652, `test_share_js.py` 가 그것을 잰다)
            continue
        for m in re.finditer(r"(?:pushState\(\s*|push:\s*)\{\s*([A-Za-z_]\w*)\s*:", f.read_text(encoding="utf-8")):
            pushed.setdefault(m.group(1), f.name)
    assert pushed, "기록 칸을 쌓는 겹침을 하나도 못 찾았다 — 정규식이 낡았다"
    missing = {k: v for k, v in pushed.items() if k not in keys}
    assert not missing, f"OVERLAY_KEYS·OPEN_SEL 에 없는 겹침 열쇠: {missing}"


def test_slot_traverse_counts_as_one_back():
    """칸 안 글 보내기 뒤 OS 뒤로(이 계획이 정한 것 12) — 껍데기가 낸 것이 아닌 칸 문서의 traverse 는 OS 뒤로 한 번이다."""
    got = _many(["P.traverseIsBack('traverse',false)", "P.traverseIsBack('traverse',true)", "P.traverseIsBack('push',false)",
                 "P.traverseIsBack('replace',false)", "P.traverseIsBack('reload',false)"])
    assert got == [True, False, False, False, False]


def test_pane_rewind_right_after_a_top_pop_is_not_another_back():
    """보기를 바꾼 칸(이슈 #20703) — 위층 popstate 뒤에 온 칸의 되감기는 거기 딸려 온 것이다. 칸이 제 기록 칸(폼 제출)을
    들고 있으면 사람의 뒤로일 수 있어 1초 안만, 없으면 느린 답을 기다려 20초까지다. 표시가 없으면 사람의 뒤로다."""
    got = _many(["P.dragged(1000,1000,0)", "P.dragged(1000,9000,0)", "P.dragged(1000,21001,0)", "P.dragged(1000,2000,1)", "P.dragged(1000,2001,1)",
                 "P.dragged(0,500,0)", "P.dragged(undefined,500,0)", "P.dragged(1000,900,0)"])
    assert got == [True, True, False, True, False, False, False, False]


def test_rewound_pane_goes_back_to_what_was_shown():
    """위층 뒤로에 딸려 옛 보기로 되감긴 문서(이슈 #20703) — 칸이 보던 주소와 자리로 떠난다. 그 사이 다른 보기를 골랐으면 그것이고, 되감겨 선 문서가
    아니거나 표시가 없으면 손대지 않는다. 조각만 다르면 같은 문서라 가리지 않는다."""
    js = str(ui.STAGE_JS)
    assert "sweep();\n    if(TR.pop())return;" in js                                     # 껍데기가 낸 go 의 popstate 에도 표시한다
    nav = _fn_src(js, "function navigate(")
    assert nav.index("P.dragged(e.swept") < nav.index("P.traverseIsBack(")                # 뒤로 한 번으로 세기 전에 가른다
    got = _run(_fn_src(js, "function slotNorm(") + _fn_src(js, "function stand(") + _fn_src(js, "function restand(") + r"""
var WP={pure:{anchorOf:function(d, y){ return {y:y}; }}}, went=[];
function win(e){ return e.w; }
function pass(e, url, how){ went.push([url, how]); }
function doc(url, nav){ return {location:{href:url}, scrollY:700, navigation:{activation:nav?{navigationType:nav}:null}, document:{documentElement:{style:{}}}}; }
function go(url, hash, here, nav, o){
  var e={url:url, hash:hash, w:doc('/x')}, w=doc(here, nav), r;
  went=[]; o=o||{};
  if(!o.bare)stand(e);
  if(o.pick)e.url=o.pick;
  r=restand(e, w);
  return [r, went, e.place||null, !!w.__wdStageLeaving, w.document.documentElement.style.visibility||'', e.stand];
}
out([go('/issues?view=made', '', '/issues?wdstage=1', 'traverse'),
     go('/issues?view=made', '', '/issues?wdstage=1', 'traverse', {pick:'/issues?t=done'}),
     go('/issues', '', '/issues?wdstage=1', 'traverse'),
     go('/code/a', '#L9', '/code/a?wdstage=1#L2', 'traverse'),
     go('/issues?view=made', '', '/issues?t=done&wdstage=1', 'replace'),
     go('/issues?view=made', '', '/issues?wdstage=1', 'traverse', {bare:true})]);
""")
    y = {"y": 700}
    assert got == [[True, [["/issues?view=made", "back"]], y, True, "hidden", None],
                   [True, [["/issues?t=done", "back"]], y, True, "hidden", None],
                   [False, [], y, False, "", None],
                   [False, [["/code/a#L9", "back"]], y, False, "", None],
                   [False, [], None, False, "", None],
                   [False, [], None, False, "", None]]


def test_history_waits_until_the_pane_has_gone_back():
    """칸 안 기록을 거스른 OS 뒤로(이슈 #20682) — 칸이 서기 전에 낸 go 는 그 칸의 늦은 착지가 뒤집는다. 걷힌 칸과 20초 넘은 칸은 안 기다린다."""
    got = _many(["P.parted({goal:0},100)", "P.parted({goal:null},100)", "P.parted({},100)", "P.parted({goal:0,dropped:true},100)",
                 "P.parted({goal:0},20000)"])
    assert got == [False, True, True, True, True]


def test_tap_mode_pushes_only_inside_activation():
    """이력 칸 갈래(14절) — tap 은 누름(사용자 활성) 안에서만 쌓는다. 누름 없이 쌓은 칸은 Chrome 뒤로가 건너뛴다(작업 1 실측)."""
    got = _many(["P.pushNow('tap',false)", "P.pushNow('tap',true)", "P.pushNow('eager',false)", "P.pushNow('eager',true)"])
    assert got == [False, True, True, True]


def test_load_state():
    got = _many(["P.loadState(3000,0)", "P.loadState(20000,0)", "P.loadState(100,502)", "P.loadState(100,404)",
                 "P.loadState(2999,0)", "P.loadState(25000,500)"])
    assert got == ["slow", "lost", "fail", "loading", "loading", "fail"]


def test_revive_only_when_top_matches():
    """다시 읽기(판단 39) — 적어 둔 더미의 지금 탭 맨 위가 주소와 같을 때만 되살린다."""
    got = _run(r"""
var saved={v:1, cur:'/issues', stacks:{'/issues':[{url:'/issues'},{url:'/issues/5'}], '/merge':[{url:'/merge'}]}};
out([P.revive(saved, '/issues/5')===saved, P.revive(saved, '/issues'), P.revive({v:2, cur:'/issues', stacks:saved.stacks}, '/issues/5'),
     P.revive(null, '/issues/5'), P.revive({v:1, cur:'/inbox', stacks:saved.stacks}, '/issues/5'),
     P.revive({v:1, cur:'/issues', stacks:{'/issues':[]}}, '/issues/5'), P.revive('x', '/issues/5')]);
""")
    assert got == [True, None, None, None, None, None, None]


def test_hist_mode_falls_back():
    got = _many(["P.histMode('tap')", "P.histMode('eager')", "P.histMode(null)", "P.histMode('soon')", "P.histMode('')"])
    assert got == ["tap", "eager", "tap", "tap", "tap"]
    assert _run("out(P.histMode(null));", pre="window.esqFeel={K:{}};") == "tap"


def test_addresses_keep_prefix_and_marker():
    got = _many(["P.topAddr('/issues/12?x=1', '#d4', '/w/a')", "P.topAddr('/issues/12', '', '/w/a')",
                 "P.topAddr('/issues/12', 'd4', '')", "P.topAddr('/issues/12?stage=1', '', '')",
                 "P.slotHref('/issues/12', '/w/a')", "P.slotHref('/issues/12?x=1#d4', '')",
                 "P.slotHref('/issues/12?wdstage=1', '')"])
    assert got == ["/w/a/issues/12?x=1&stage=1#d4", "/w/a/issues/12?stage=1", "/issues/12?stage=1#d4", "/issues/12?stage=1",
                   "/w/a/issues/12?wdstage=1", "/issues/12?x=1&wdstage=1#d4", "/issues/12?wdstage=1"]


# ── 작업 6 — 칸 갈고리의 판정과 단계 지도 해석 ────────────────────────────────

def test_fresh_ask_is_answered_by_the_shell():
    """칸 문서의 변경 긴 대기(`GET …/fresh?since=`)는 껍데기가 맡는다 — 칸의 fetch 감싸개가 304 로 답한다. 재는 줄(`?move=`)과
    다른 메서드는 그대로 나간다."""
    got = _many(["P.isFreshAsk('GET','/w/fresh?since=3&boot=b')", "P.isFreshAsk('get','/fresh?since=0')",
                 "P.isFreshAsk('GET','https://h/w/fresh?since=3&boot=b&wait=1')", "P.isFreshAsk('GET','/w/fresh?move=page%3Aissue')",
                 "P.isFreshAsk('POST','/w/fresh?since=3')", "P.isFreshAsk('GET','/issues?since=3')", "P.isFreshAsk('GET','')"])
    assert got == [True, True, True, False, False, False, False]


def test_history_back_in_slot_goes_to_shell_unless_overlay():
    """칸 문서가 부르는 history.back() — 칸 안 겹침 칸(시트·검색 창·같은 문서 push)이 있으면 브라우저 뒤로(그 칸을 닫는다),
    없으면 껍데기 뒤로 한 단계."""
    got = _many(["P.slotBack(1)", "P.slotBack(3)", "P.slotBack(0)", "P.slotBack(null)", "P.slotBack(undefined)"])
    assert got == ["native", "native", "shell", "shell", "shell"]


def test_canon_strips_markers_keeps_query_order():
    """더미에 적는 앱 주소 — 접두·출처를 떼고 표지 질의(`wdstage`·`stage`·`stagehist`)만 뺀다. 나머지 질의는 글자 그대로,
    조각은 따로(`revive` 가 글자 그대로 견준다)."""
    got = _many(["P.canon('/w/a/issues/5?wdstage=1', '/w/a')", "P.canon('https://h/issues/5?b=2&wdstage=1&a=1#d4', '')",
                 "P.canon('/issues?stage=1&stagehist=eager&q=%20x', '')", "P.canon('/w/a', '/w/a')",
                 "P.canon('/issues/5?wdstage=1#dec3', '').length", "P.hashOf('/issues/5?wdstage=1#dec3')", "P.hashOf('/issues/5')"])
    assert got == ["/issues/5", "/issues/5?b=2&a=1", "/issues?q=%20x", "/", 9, "#dec3", ""]


def test_map_info_follows_stages_of():
    """껍데기 몸 `data-stage-map` 의 해석(`P.mapInfo(map)`)이 서버 `stages.of`·`stages.chain` 과 같은 단계·부모·탭을 낸다 —
    탭은 그 화면 사슬의 뿌리가 하단 탭 뿌리면 그 뿌리, 아니면 'menu'(작업 4 의 route 가 그 뜻으로 읽는다)."""
    import desk
    import stages
    import stageshell
    menu = desk.menu_rows()
    m = stageshell.stage_map()
    tabs = set(m["tabs"])
    probe = ([p for p, _l, _i in menu] + ["/", "/issues/12", "/issues/12/talk", "/issues/12/report/3", "/merge/40/gate",
             "/ai/s/ab12cd34", "/code/edge/main/blob/a.py", "/search", "/river", "/skyline", "/nowhere/x", "/show/k1/proto.html", "/offsite/x"]
             + [p + "/child" for p, _l, _i in menu if p != "/"])
    got = _run("var I=P.mapInfo(" + json.dumps(m) + ");out(" + json.dumps(probe) + ".map(function(p){ return I(p+'?q=1#f'); }));")
    for path, g in zip(probe, got):
        st = stages.of(path, menu)
        chain = stages.chain(path, menu)
        want = "" if not st.level else (chain[0] if chain[0] in tabs else "menu")
        assert (g["level"], g["parent"], g["tab"]) == (st.level, st.parent, want), path


# ── 작업 6 고침 1회차 — 칸 몫 기록 칸의 무리 셈·집 첫 단계 칸 거스름·내려받기 ──────────────

def test_rewind_counts_pane_entries_above_the_target():
    """이력 칸 맞추기(리뷰 Important 1) — 칸 몫 기록 칸 하나하나를 그 칸이 생길 때의 위층 번호(무리 g)와 차례(q)로 적는다.
    go(-k) 는 껍데기 칸 수(hist−t)에 t 보다 위 무리의 칸 몫 칸을 모두 더한다(숨은 탭 칸 것 포함). 무리 t 의 산 칸 몫 칸은 남기고(지금
    보이는 제출 결과를 되감지 않는다), 걷은 칸 몫(dead)이 무리 t 에 있으면 그 가운데 가장 아래 것부터 위를 모두 넘는다. t 아래 무리에 묻힌
    걷은 칸 몫은 그 아래로 갈 때까지 세지 않는다."""
    got = _many([
        # 증상 1 — 탭 T2 의 B 에서 제출(무리 2), 집 탭으로: 지킴 칸이면 1, 없으면 0 까지
        "P.rewind([{g:2,q:1}],2,1)", "P.rewind([{g:2,q:1}],2,0)",
        "P.rewind([],2,1)",
        # 무리 t 의 산 칸 몫은 남긴다 · 위층이 이미 맞으면 되감지 않는다
        "P.rewind([{g:1,q:1}],2,1)", "P.rewind([{g:1,q:1},{g:1,q:2}],1,1)",
        # 걷은 칸 몫(두 번 제출 뒤 뒤로 단추 — 지킴 칸 재사용) · 산 칸 위의 걷은 칸 · 걷은 칸 위의 산 칸
        "P.rewind([{g:1,q:1,dead:true},{g:1,q:2,dead:true}],1,1)",
        "P.rewind([{g:1,q:1},{g:1,q:2,dead:true}],1,1)", "P.rewind([{g:1,q:1,dead:true},{g:1,q:2}],1,1)",
        # 묻힌 걷은 칸 몫은 t 아래 무리면 세지 않는다 · 모자라면 걷지 않는다(채우기는 fill 몫)
        "P.rewind([{g:0,q:1,dead:true}],2,1)", "P.rewind([{g:0,q:1,dead:true}],2,0)", "P.rewind([{g:0,q:1}],0,1)",
    ])
    assert got == [
        {"k": 2, "t": 1, "cut": None}, {"k": 3, "t": 0, "cut": None},
        {"k": 1, "t": 1, "cut": None},
        {"k": 1, "t": 1, "cut": None}, {"k": 0, "t": 1, "cut": None},
        {"k": 2, "t": 1, "cut": 1},
        {"k": 1, "t": 1, "cut": 2}, {"k": 2, "t": 1, "cut": 1},
        {"k": 1, "t": 1, "cut": None}, {"k": 3, "t": 0, "cut": 1}, {"k": 0, "t": 0, "cut": None},
    ]


def test_a_reload_rewinds_the_entries_the_old_pane_left():
    """다시 읽으면 칸 iframe 은 새것인데 앞 iframe 이 쌓은 기록 칸은 남는다 — 되살린 표가 그 수만큼 물러서게 한다. 새로 연 껍데기(번호 없음)는 되살리지 않는다."""
    got = _many(["(function(){ var l=P.orphans([{g:1,q:1},{g:2,q:2},{g:2,q:3,dead:true},{g:3,q:4}],2); return [l, P.rewind(l,2,2).k, P.rewind(l,2,1).k]; })()",
                 "P.orphans([{g:0,q:1}],undefined)", "P.orphans(undefined,2)", "P.rewind(P.orphans([],2),2,2).k"])
    assert got[0] == [[{"g": 1, "q": 1, "dead": True}, {"g": 2, "q": 2, "dead": True}, {"g": 2, "q": 3, "dead": True}], 2, 4]
    assert got[1:] == [[], [], 0]


def test_rewind_stays_keeps_marks_below_the_cut():
    """go 뒤 남는 칸 몫 — t 아래 무리, 그리고 무리 t 에서 cut 아래 차례. 줄어든 산 칸은 되감긴 것이라 적어 둔 주소로 다시 싣는다."""
    got = _run(r"""
var ms=[{g:0,q:1},{g:1,q:2},{g:1,q:3,dead:true},{g:1,q:4},{g:2,q:5}], r=P.rewind(ms,2,1);
out([r, ms.filter(function(m){ return P.stays(m, r); }).map(function(m){ return m.q; }),
     [{g:1,q:9}].filter(function(m){ return P.stays(m, P.rewind([{g:1,q:9}],2,1)); }).length]);
""")
    assert got == [{"k": 1 + 3, "t": 1, "cut": 3}, [1, 2], 1]


def test_pane_back_at_home_root_with_guard_is_quiet():
    """칸 창의 OS 뒤로(껍데기가 안 낸 traverse, 리뷰 Important 1 둘째 증상) — 집 첫 단계에서 지킴 칸이 남아 있으면 칸 안 되감기로만
    받는다(알림 없음 — 알림은 다음 뒤로가 지킴 칸을 걷을 때 한 번). 지킴 칸이 없으면 알림, 그 밖은 사다리 한 칸."""
    got = _many(["P.paneBack({depth:2,onHome:true,guard:true,hist:1})", "P.paneBack({depth:1,onHome:false,guard:false,hist:1})",
                 "P.paneBack({depth:1,onHome:true,guard:true,hist:1})", "P.paneBack({depth:1,onHome:true,guard:false,hist:0})",
                 "P.paneBack({depth:1,onHome:true,guard:true,hist:0})",
                 "P.paneBack({depth:1,prev:true,onHome:true,guard:true,hist:1})"])
    assert got == ["step", "step", "quiet", "hint", "hint", "step"]


def test_download_links_are_not_stage_moves():
    """칸 문서의 navigate 가운데 껍데기가 손대지 않는 것(리뷰 Important 2) — 값 없는 `<a download>` 는 downloadRequest 가 빈 글이라
    참거짓으로 보면 단계 이동으로 잡힌다. null/undefined 가 아니면 내려받기다."""
    def ev(drop=(), **kw):
        d = {"navigationType": "push", "destination": {"sameDocument": False}, "cancelable": True, "downloadRequest": None}
        d.update(kw)
        for k in drop:
            d.pop(k)
        return "P.leaveAlone(" + json.dumps(d) + ")"
    got = _many([ev(downloadRequest=""), ev(downloadRequest="a.txt"), ev(), ev(drop=("downloadRequest",)),
                 ev(navigationType="reload"), ev(destination={"sameDocument": True}), ev(hashChange=True),
                 ev(formData={}), ev(cancelable=False)])
    assert got == [True, True, False, False, True, True, True, True, True]
    assert "P.leaveAlone(ev)" in str(ui.STAGE_JS)


# ── 작업 6 고침 2회차 — 같은 문서 기록 칸 되감기 뒤 goal·want 가 남지 않게 ──────────────

def test_repass_only_follows_want_in_a_traversed_document():
    """되감긴 칸 다시 싣기(재리뷰 Important) — `want` 는 껍데기 go 로 되감겨 선 문서(activation 'traverse')에서만 따른다.
    replace·push 로 선 문서(면 바꿈 등 사용자의 이동)는 옛 주소로 되돌리지 않는다. 같은 주소·새 제출(수가 남긴 칸보다 큼)·
    같은 문서의 두 번째 섬(again)도 따르지 않는다."""
    def st(**kw):
        d = {"want": "/merge/5", "again": False, "index": 0, "kept": 0, "here": "/merge/5?face=talk", "nav": "traverse"}
        d.update(kw)
        return "P.repass(" + json.dumps(d) + ")"
    got = _many([st(), st(nav="replace"), st(nav="push"), st(nav=None), st(want=None), st(here="/merge/5"),
                 st(index=1), st(again=True)])
    assert got == [True, False, False, False, False, False, False, False]


def test_same_document_traverse_settles_the_cut():
    """같은 문서 기록 칸(검색 창·시트·#L)을 껍데기 go 가 되감으면 새 문서가 서지 않는다 — 칸 창의 같은 문서 traverse 가 끝나면
    goal·want 를 비운다(남으면 tally 가 낡은 goal 을 읽어 새 칸을 안 세고, 다음 landed 가 사용자의 이동을 옛 주소로 되돌린다)."""
    got = _many(["P.cutSettles('traverse')", "P.cutSettles('push')", "P.cutSettles('replace')", "P.cutSettles(undefined)"])
    assert got == [True, False, False, False]
    js = str(ui.STAGE_JS)
    assert "moved(e, w, nt)" in js and "P.cutSettles(nt)" in js and "P.repass(" in js


# ── 작업 7 — 깊은 진입·알림·메뉴 고침의 순수 판정, 작업 4 리뷰 고침 ──────────────────────────

def test_deep_other_root_with_draft_keeps_root_under_chain():
    """더미 뿌리가 사슬 뿌리와 다르고 쓰던 글이 있어 더미를 남길 때 — 사슬은 길이와 상관없이 뿌리부터 통째로 그 위에 쌓인다
    (작업 4 리뷰 ①: 사슬이 둘 이상이면 뿌리가 빠지고 하나면 남았다). 쓰던 글이 없으면 사슬로 갈아 끼운다."""
    got = _run(_DEEP + r"""
var s={cur:'/issues', stacks:{'/issues':[E('a','/issues')], menu:[E('m','/sessions'), E('m2','/ai/s/x')]}};
var two=P.deep(s, 'menu', [E('s','/code'), E('t','/code/r')], dirtyOf({m2:1}));
var one=P.deep(s, 'menu', [E('s','/code')], dirtyOf({m2:1}));
var clean=P.deep(s, 'menu', [E('s','/code'), E('t','/code/r')], dirtyOf({}));
out([ids(two.stacks.menu), two.keep, ids(two.drop), ids(one.stacks.menu), one.keep, ids(clean.stacks.menu), ids(clean.drop)]);
""")
    assert got == [["m", "m2", "s", "t"], 2, [], ["m", "m2", "s"], 2, ["s", "t"], ["m", "m2"]]


def test_deep_empty_chain_leaves_state_alone():
    """빈 사슬은 탭을 비우지 않는다(작업 4 리뷰 ②) — 더미·지금 탭·「메뉴」 칸이 모두 그대로, 걷을 것 없음."""
    got = _run(_DEEP + r"""
var r=P.deep(st, '/issues', [], dirtyOf({}));
var m=P.deep({cur:'menu', stacks:{menu:[E('m','/sessions')]}}, '/issues', null, dirtyOf({}));
out([ids(r.stacks['/issues']), ids(r.stacks['/decisions']), r.cur, ids(r.drop), ids(m.stacks.menu), m.cur, r.stacks!==st.stacks]);
""")
    assert got == [["a", "b", "c"], ["d", "e"], "/decisions", [], ["m"], "menu", True]


def test_entry_chain_takes_decision_parent_from_hash():
    """깊은 진입 사슬의 조각 갈래(판단 34·44) — 결정 목록에서 연 이슈(`#dec…`·`#d<번호>`)는 부모가 결정 목록이다. 그 밖은 서버 사슬 그대로."""
    got = _many(["P.entryChain(['/issues','/issues/5'], '#dec3')", "P.entryChain(['/issues','/issues/5/talk'], '#d12')",
                 "P.entryChain(['/issues','/issues/5'], '#L4')", "P.entryChain(['/issues','/issues/5'], '')",
                 "P.entryChain(['/issues','/issues/5','/issues/5/report/3'], '#dec3')", "P.entryChain([], '#dec3')",
                 "P.entryChain(['/issues'], '#dec3')"])
    assert got == [["/decisions", "/issues/5"], ["/decisions", "/issues/5/talk"], ["/issues", "/issues/5"], ["/issues", "/issues/5"],
                   ["/issues", "/issues/5", "/issues/5/report/3"], [], ["/issues"]]


def test_chain_of_matches_server_chain():
    """알림 주소의 사슬(`P.chainOf(url, info)`)이 서버 `stages.chain` 과 같다 — 껍데기가 떠 있을 때 알림은 서버 왕복 없이 사슬을 짓는다."""
    import desk
    import stages
    import stageshell
    menu = desk.menu_rows()
    m = stageshell.stage_map()
    probe = ([p for p, _l, _i in menu] + ["/issues/12", "/issues/12/talk", "/issues/12/report/3", "/merge/40/gate",
             "/ai/s/ab12cd34", "/code/edge/main/blob/a.py", "/search", "/river", "/skyline", "/nowhere/x", "/show/k1/proto.html"])
    got = _run("var I=P.mapInfo(" + json.dumps(m) + ");out(" + json.dumps(probe) + ".map(function(p){ return P.chainOf(p+'?q=1#f', I); }));")
    for path, g in zip(probe, got):
        assert g == list(stages.chain(path, menu)), path


def test_over_app_keeps_same_origin_inside_prefix():
    """`wd-over` 주소(판단 45) — 같은 출처·접두 안만 받아 앱 주소(질의·조각 유지, 표지 뗌)로. 다른 출처·접두 밖·못 읽는 주소는 ''."""
    here = "'https://h.example/w/a/issues?stage=1'"
    got = _many([f"P.overApp('https://h.example/w/a/issues/5/talk?x=1#dec3', {here}, '/w/a')",
                 f"P.overApp('/w/a/decisions', {here}, '/w/a')", f"P.overApp('https://evil.example/w/a/issues/5', {here}, '/w/a')",
                 f"P.overApp('https://h.example/w/ab/issues/5', {here}, '/w/a')", f"P.overApp('https://h.example/issues/5', {here}, '/w/a')",
                 f"P.overApp('/issues/5?wdstage=1', 'https://h.example/issues', '')", f"P.overApp('http://[bad', {here}, '/w/a')",
                 f"P.overApp('', {here}, '/w/a')"])
    assert got == ["/issues/5/talk?x=1#dec3", "/decisions", "", "", "", "/issues/5", "", "/issues"]


def test_retab_moves_drafts_of_removed_tabs_onto_menu():
    """메뉴 고침(판단 41) — 하단 탭에서 빠진 탭의 더미는 걷되 쓰던 글 칸은 그 탭 경로의 「메뉴」 칸(`menu:<경로>`)으로 옮긴다. 지금 탭이 빠졌으면
    제 쓰던 글이 옮겨 간 칸, 없으면 집 탭. 본 차례(order)도 함께 간다 — 옮긴 탭은 새 열쇠로, 걷힌 탭은 뺀다. 남은 탭은 그대로. 받은 더미는
    고치지 않는다."""
    got = _run(_DEEP + r"""
var s={cur:'/merge', order:['/inbox','/issues','menu:/sessions'], stacks:{'/issues':[E('a','/issues')], '/merge':[E('g','/merge'), E('h','/merge/3')],
       '/inbox':[E('n','/inbox')], 'menu:/sessions':[E('m','/sessions')]}};
var snap2=JSON.stringify(s);
var r=P.retab(s, ['/issues','/decisions'], '/issues', dirtyOf({h:1}));
var q=P.retab(s, ['/issues','/decisions'], '/issues', dirtyOf({}));
var same=P.retab(s, ['/issues','/merge','/inbox'], '/issues', dirtyOf({}));
var noMenu=P.retab({cur:'/issues', order:['/inbox'], stacks:{'/issues':[E('a','/issues')], '/inbox':[E('n','/inbox'), E('n2','/inbox/2')]}}, ['/issues'], '/issues', dirtyOf({n2:1}));
out([r.cur, ids(r.stacks['menu:/merge']), ids(r.drop), r.stacks['/merge'], ids(r.stacks['/issues']), r.order,
     q.cur, ids(q.stacks['menu:/sessions']), ids(q.drop),
     same.cur, ids(same.drop), ids(same.stacks['/merge']), same.order,
     noMenu.cur, ids(noMenu.stacks['menu:/inbox']), ids(noMenu.drop), noMenu.order,
     JSON.stringify(s)===snap2]);
""")
    assert got == ["menu:/merge", ["h"], ["g", "n"], None, ["a"], ["/issues", "menu:/sessions"],
                   "/issues", ["m"], ["g", "h", "n"],
                   "/merge", [], ["g", "h"], ["/inbox", "/issues", "menu:/sessions"],
                   "/issues", ["n2"], ["n"], ["menu:/inbox"],
                   True]


def test_about_blank_moves_are_left_alone():
    """못 불러온 칸을 비우는 `about:blank`(판단 53)는 껍데기 이동이 아니다 — 가로채면 다른 출처로 보고 새 창을 연다."""
    ev = ('{"navigationType":"replace","destination":{"sameDocument":false,"url":"about:blank"},"cancelable":true,'
          '"downloadRequest":null}')
    ok = ev.replace("about:blank", "https://h/issues")
    assert _many([f"P.leaveAlone({ev})", f"P.leaveAlone({ok})"]) == [True, False]


def test_rewind_after_hidden_tab_pop_keeps_shell_count_with_real_history():
    """다른 탭의 단계를 걷는 `S.popTo(탭≠지금)`(작업 6 리뷰 — 걷은 칸 몫이 껍데기 칸 아래에 묻힌다) — 합쳐진 기록을 흉내 낸 줄에서
    걷은 칸 몫(lost)과 산 칸 몫으로 sync 를 되풀이해도 go 뒤 자리가 늘 껍데기 칸 t 바로 위(남는 칸 몫 수만큼)에 선다."""
    got = _run(r"""
/* 합쳐진 기록 — {s:번호} 껍데기 칸, {p:칸, g, q} 칸 몫 칸. at 은 지금 자리 */
var J, at, seq, hist, lost, live;
function reset(){ J=[{s:0}]; at=0; seq=0; hist=0; lost=[]; live={}; }
function shell(){ J.length=at+1; hist++; J.push({s:hist}); at++; }
function submit(pane){ J.length=at+1; var m={p:pane, g:hist, q:++seq}; J.push(m); at++; (live[pane]=live[pane]||[]).push(m); }
function bury(pane){ (live[pane]||[]).forEach(function(m){ lost.push({p:m.p, g:m.g, q:m.q, dead:true}); }); delete live[pane]; }
/* sync(n) 한 번 — go 뒤 자리가 껍데기 칸 t 바로 위(남는 칸 몫 수만큼)인가 */
function sync(n){
  var all=lost.slice(), k, r, want, above=0;
  for(k in live)all=all.concat(live[k]);
  r=P.rewind(all, hist, n);
  at-=r.k; hist=r.t;
  lost=lost.filter(function(m){ return P.stays(m, r); });
  for(k in live)live[k]=live[k].filter(function(m){ return P.stays(m, r); });
  all.forEach(function(m){ if(P.stays(m, r)&&m.g===r.t)above++; });
  for(want=0;want<J.length&&J[want].s!==r.t;want++);
  return at===want+above;
}
var ok=[];
/* ① 탭 B 깊이 2 에서 제출 → 탭 C 깊이 2(껍데기 칸 그대로)에서 제출 → 숨은 B 를 popTo('B',0) → 같은 무리의 걷은 칸 몫 위를 넘는다 */
reset();
shell(); shell(); submit('B2'); ok.push(sync(2));
submit('C2'); bury('B2'); ok.push(sync(2)); ok.push(sync(1)); ok.push(sync(0));
/* ② 탭 B 깊이 2 에서 제출 → 탭 C 깊이 3(칸을 하나 더 쌓아 B 의 칸 몫이 껍데기 칸 아래에 묻힌다) → C 에서 제출 → 숨은 B 를 걷음 →
   깊이 3 그대로(되감지 않는다) → 2 → 1 → 0 */
reset();
shell(); shell(); submit('B2'); ok.push(sync(2)); shell(); submit('C3'); bury('B2');
var still=P.rewind(lost.concat(live.C3), hist, 3).k;
ok.push(sync(3)); ok.push(sync(2)); ok.push(sync(1)); ok.push(sync(0));
out([ok, still, hist, at]);
""")
    assert got == [[True] * 9, 0, 0, 0]


def test_shell_wires_gesture_entry_notice_and_menu_parts():
    """작업 7 의 DOM 갈래가 순수 판정에 이어져 있다(실제 동작은 작업 9 라이브 장면) — 끌기 놓음은 `release(ev.type, …)`(pointercancel 은
    늘 되돌림), 깊은 진입은 `entryChain`·`entryTab`, 알림은 `wd-over` 듣개와 `wd-seen`, 칸 상한은 `pickRest`, 다시 읽기는 pagehide 의
    `save(true)`, 메뉴 고침은 `data-menu-ver` 와 `retab` 뒤 탭 불빛 다시 칠하기, 못 불러옴 글은 시제품 그대로."""
    js = str(ui.STAGE_JS)
    for part in ("P.release(ev.type, g.d, g.w, v)", "P.entryChain(chain.length?chain:[pathOnly(target)], hash)",
                 "P.entryTab(chain, TABS)", "d.type!=='wd-over'", "postMessage({type:'wd-seen'})",
                 "navigator.serviceWorker.addEventListener('message', onMessage)", "P.pickRest(shadow, cur, T.cap,",
                 "window.addEventListener('pagehide', function(){ save(true); })", "data-menu-ver", "P.retab(",
                 "setPointerCapture", "eatTill=Date.now()+T.eat", "P.loadState(", "'아직 불러오는 중 — 3초가 지났다'",
                 "'이 화면을 불러오지 못했다'", "'20초 동안 답이 없었다'", "다시 불러오기", "location.replace('about:blank')"):
        assert part in js, part
    i = js.index("function remenu(")
    assert "drawTabs();" in js[i:js.index("\n  }\n", i)]        # 갈아 끼운 탭(접힌 nav 「검색」 포함)에 불빛을 다시 칠한다
    for word in ("단계 2", "껍데기", "'칸"):                       # 화면 글에 설계 낱말이 없다(상자 글은 위에서 잰 것뿐)
        assert all(word not in line for line in js.splitlines() if "textContent=" in line), word


# ── 작업 7 고침 1회차 ──────────────────────────────────────────────────────────

def test_menu_fetch_url_carries_the_marker():
    """메뉴 고침의 fetch 주소 — 지금 껍데기 주소(`stage=1`)에 `stagemenu=1` 을 붙이고 조각은 뗀다(서버 문이 그 표지만 fetch 를 받는다)."""
    got = _many(["P.menuHref('https://h/w/a/issues/5?x=1&stage=1#dec3')", "P.menuHref('https://h/issues?stage=1')",
                 "P.menuHref('https://h/issues?stage=1&stagemenu=1')"])
    assert got == ["https://h/w/a/issues/5?x=1&stage=1&stagemenu=1", "https://h/issues?stage=1&stagemenu=1",
                   "https://h/issues?stage=1&stagemenu=1"]
    assert "fetch(P.menuHref(location.href)" in str(ui.STAGE_JS)


def test_menu_check_fetches_once_and_refreshes_living_slots():
    """살려 둔 칸의 메뉴 줄(이슈 #20514) — 새 판을 든 칸이 서면 한 번 받아 옛 칸마다 `esqSheet.remenu` 로 줄을 갈고 새 판을 적는다. 그 뒤 다시
    보여도 또 받지 않는다. 받는 사이 또 저장했으면 한 번 더 받는다. 못 받은 판은 칸이 설 때마다 되풀이하지 않고 옛 칸이 보일 때 다시 받는다.
    줄을 못 가는 칸(문서 꼴이 갈렸다)은 가려져 있고 쓰던 글이 없을 때만 쉰다."""
    got = _run(r"""
var MENU_VER='v1', menuBusy=false, menuMiss='', menuMore='', drag=null, location={href:'https://h/issues?stage=1'}, asks=[], rests=[], served='v2';
function doc(v){ var b={v:v}; return {body:{getAttribute:function(){ return b.v; }, setAttribute:function(k, x){ b.v=x; }}}; }
function slot(id, v, ok, opt){ opt=opt||{}; var e={id:id, el:{classList:{contains:function(){ return !opt.top; }}}, draft:opt.draft, loading:!!opt.loading, n:0};
  e.w={__wdStageLanded:1, document:doc(v), esqSheet:{remenu:function(){ e.n++; return ok; }}}; return e; }
var all=[], win=function(e){ return e.w; }, each=function(fn){ all.forEach(fn); };
function keepsDraft(e){ return !!e.draft; }
function rest(e){ rests.push(e.id); }
function remenu(d){ if(!d)return false; MENU_VER=d; menuSlots({}, {}); return true; }
function DOMParser(){} DOMParser.prototype.parseFromString=function(t){ return t; };
function fetch(){ var t=served; asks.push(t); return Promise.resolve({ok:!!t, text:function(){ return t; }}); }
function tick(){ return new Promise(function(r){ setTimeout(r, 5); }); }
function navFree(){ return Promise.resolve(); }      /* 하단 줄을 누르고 있지 않다 */
""" + "".join(_fn(n) for n in ("menuVerOf", "menuCheck", "menuRetry", "menuAsk", "menuSlots")) + r"""
var old=slot('old', 'v1', true), flip=slot('flip', 'v1', false), wr=slot('wr', 'v1', false, {draft:1}), ld=slot('ld', 'v1', true, {loading:1}), me=slot('me', 'v2', true, {top:1});
all=[old, flip, wr, ld, me];
var o={};
menuCheck(me.w);
tick().then(function(){
  o.first=[asks.length, old.n, menuVerOf(old.w), menuVerOf(wr.w), ld.n, me.n, rests.slice()];
  all=[old, me];
  menuRetry(old.w); menuCheck(old.w); menuCheck(me.w);
  o.quiet=[asks.length, old.n];
  served='v4'; menuCheck({document:doc('v3')}); menuCheck({document:doc('v4')});     /* 첫 저장을 받는 사이 둘째 저장 — 서버는 이미 마지막 것을 준다 */
  return tick();
}).then(function(){
  o.twice=[asks.length, MENU_VER, menuVerOf(old.w)];
  served=''; menuCheck({document:doc('v5')});
  return tick();
}).then(function(){
  menuCheck({document:doc('v5')}); menuRetry({document:doc('v5')});
  o.miss=[asks.length, MENU_VER, menuMiss];
  served='v5'; menuRetry(old.w);
  return tick();
}).then(function(){ o.again=[asks.length, MENU_VER, menuMiss, menuVerOf(old.w)]; out(o); });
""")
    assert got == {"first": [1, 1, "v2", "v1", 0, 0, ["flip"]], "quiet": [1, 1], "twice": [2, "v4", "v4"],
                   "miss": [3, "v4", "v5"], "again": [4, "v5", "", "v5"]}, got
    assert "menuRetry(w);" in _fn("shown") and "menuSlots(dr, src);" in _fn("remenu")


def test_retab_says_when_the_landing_tab_has_no_stack():
    """메뉴 고침이 지금 탭을 걷고 옮길 쓰던 글이 없으면 집 탭으로 간다 — 집 탭 더미가 한 번도 지어지지 않았으면 그 탭 더미가 없다(리뷰
    Important 3: 그대로 걷기만 하면 보이는 칸까지 걷고 빈 화면). DOM 쪽 `arrive` 가 맨 칸 없음으로 보고 `fadeTo` 로 첫 칸을 짓는다 — 따로
    `fresh` 값을 두지 않는다(판 2 남은 Minor: arrive 가 안 쓰는 죽은 값이었다)."""
    got = _run(_DEEP + r"""
var s={cur:'/merge', stacks:{'/merge':[E('g','/merge'), E('h','/merge/3')]}};
var r=P.retab(s, ['/issues','/decisions'], '/issues', dirtyOf({}));
var k=P.retab({cur:'/merge', stacks:{'/merge':[E('g','/merge')], '/issues':[E('a','/issues')]}}, ['/issues'], '/issues', dirtyOf({}));
var m=P.retab(s, ['/issues'], '/issues', dirtyOf({h:1}));
var has=function(x){ return !!(x.stacks[x.cur]&&x.stacks[x.cur].length); };
out([r.cur, has(r), ids(r.drop), has(k), m.cur, has(m), Object.keys(r).sort()]);
""")
    assert got == ["/issues", False, ["g", "h"], True, "menu:/merge", True, ["cur", "drop", "order", "stacks"]]
    js = str(ui.STAGE_JS)
    i = js.index("function arrive(")
    assert "if(!top)return fadeTo(cur, null, r.drop, from);" in js[i:js.index("\n  }\n", i)]


def test_stage_drag_claims_the_band_for_the_pane_swipe():
    """한 손짓 = 한 단계(판단 54, 리뷰 Important 2) — 단계 끌기 띠(32px)가 swipe.js 가장자리(20px)보다 넓어 20~32px 끌기가 단계 뒤로와
    행 밀기·면 넘기기를 함께 냈다. 끌기 후보가 된 누름에 단계 끌기가 표지(`wdStageEdge`)를 달고(칸 창 캡처 단계 — swipe.js 의 문서 듣개보다
    먼저), swipe.js 는 그 표지가 있으면 손짓을 받지 않는다."""
    js = str(ui.STAGE_JS)
    i = js.index("function dragDown(")
    body = js[i:js.index("\n  }\n", i)]
    assert "ev.wdStageEdge=true;" in body and body.index("if(p.x>T.band)return;") < body.index("ev.wdStageEdge=true;")



def test_stale_drag_is_dropped_by_a_new_primary_pointer():
    """남은 끌기(최종 리뷰 Important 1) — 띠 안 누름 뒤 맨 칸 문서가 바뀌면 pointerup 이 죽은 문서로 가 dragEnd 가 안 불린다. 새 첫 손가락의
    pointerdown 이 오면 그 끌기를 버린다(잡기 전·끌던 칸 걷힘·다른 손가락). 둘째 손가락(isPrimary:false)은 진행 중인 끌기를 건드리지 않는다."""
    got = _many(["P.staleDrag(null,{isPrimary:true,pointerId:1})",
                 "P.staleDrag({id:1,on:false,top:{}},{isPrimary:true,pointerId:2})",
                 "P.staleDrag({id:1,on:false,top:{}},{isPrimary:true,pointerId:1})",
                 "P.staleDrag({id:1,on:true,top:{dropped:true}},{isPrimary:true,pointerId:1})",
                 "P.staleDrag({id:1,on:true,top:{}},{isPrimary:true,pointerId:2})",
                 "P.staleDrag({id:1,on:true,top:{}},{isPrimary:false,pointerId:2})",
                 "P.staleDrag({id:1,on:false,top:{}},{isPrimary:false,pointerId:2})",
                 "P.staleDrag({id:1,on:true,top:{}},{isPrimary:true,pointerId:1})"])
    assert got == [False, True, True, True, True, False, False, False]


def test_drag_down_drops_the_stale_drag_before_its_guard():
    """dragDown 은 남은 끌기를 버린 뒤에 `if(drag||…)return` 을 본다 — 거꾸로면 떼기를 놓친 끌기 하나가 가장자리 끌기를 영구히 죽인다.
    끌던 칸 문서가 바뀌거나 걷히는 길(drop·pass·rest·fail)도 그 끌기를 버리고, 칸 상한은 잡은 끌기 동안만 멈춘다."""
    js = str(ui.STAGE_JS)

    def body(name):
        i = js.index(f"function {name}(")
        return js[i:js.index("\n  }\n", i)]
    d = body("dragDown")
    assert d.index("if(P.staleDrag(drag, ev))dragDrop();") < d.index("if(drag||inflight")
    for name in ("drop", "pass", "rest", "fail"):
        assert "unDrag(e);" in body(name), name
    assert "if(drag&&drag.on)return;" in body("cap")


def test_covered_pane_same_document_back_is_one_os_back():
    """덮인 칸의 남은 시트 칸(최종 리뷰 Important 2) — 시트 「이슈 열기」는 시트를 'act' 로 닫아 제 기록 칸을 남기고, 새 단계가 그 칸 위에
    선다. OS 뒤로는 그 칸만 거스르고(같은 문서 traverse) 위층 popstate 가 없어 껍데기가 이것을 OS 뒤로 한 번으로 받는다.
    껍데기 go 가 되감는 중·맨 칸 자신(시트 닫기)·앞으로·다른 이동은 아니다."""
    got = _many(["P.coveredBack('traverse',true,true,false,1,0)",
                 "P.coveredBack('traverse',true,true,false,null,null)",
                 "P.coveredBack('traverse',true,true,true,1,0)",
                 "P.coveredBack('traverse',true,false,false,1,0)",
                 "P.coveredBack('traverse',false,true,false,1,0)",
                 "P.coveredBack('traverse',true,true,false,0,1)",
                 "P.coveredBack('push',true,true,false,1,0)"])
    assert got == [True, True, False, False, False, False, False]

# ── 작업 8 — 칸 안 변경 받기와 재는 줄 ─────────────────────────────────────────────

def _pane_with_fresh():
    """가짜 칸 창 — `fresh.js` 의 순수 판정(`wdFresh.pure`)과 그것이 부르는 `keep.js` 만 싣는다(`_wdFresh` 를 먼저 세워 DOM 부분 앞에서 멈춘다)."""
    return ("var pw={_wdFresh:true,addEventListener:function(){},location:{pathname:'/',search:''}};\n(function(window,document){\n" + str(ui.KEEP_JS) + "\n" + str(ui.FRESH_JS) + "\n})(pw,{readyState:'loading',referrer:'',addEventListener:function(){},querySelectorAll:function(){return [];}});\n"
            "var sent=[]; globalThis.fetch=function(u){ sent.push(u); return {catch:function(){}}; };\n")


def test_marks_use_the_slot_page():
    """재는 줄은 칸 창의 `wdFresh.pure` 로 짓고 page 는 칸 주소(질의 뗀 앱 경로)다 — 껍데기 문서에는 `fresh.js` 가 없다."""
    for base in ("", "/w/c/a"):
        got = _run(_pane_with_fresh() + r"""
S.tellMove(pw, '/issues/5?tab=x', 'stage-back', 42, null);
S.tellMove(pw, '/issues', 'stage-tab', 7.4, undefined);
S.tellMove(pw, '/issues/5/talk', 'stage-open', 310.6, 88.2);
out(sent);
""", base=base)
        want = ["page:issue,how:stage-back,bf:0,paint:42,ttfb:-", "page:issues,how:stage-tab,bf:0,paint:7,ttfb:-",
                "page:talk,how:stage-open,bf:0,paint:311,ttfb:88"]
        assert got == [base + "/fresh?move=" + quote(m, safe="") for m in want]


def test_tell_move_adds_live():
    """살아 있는 칸 수가 재는 줄 꼬리 `,live:N`(0..99)으로 붙는다 — 없으면(판 2 꼴) 꼬리가 없다. 칸 창의 `wdFresh.pure.moveMark` 가 짓는다."""
    got = _run(_pane_with_fresh() + r"""
S.tellMove(pw, '/issues/5', 'stage-open', 310.6, 88.2, 5);
S.tellMove(pw, '/issues', 'stage-back', 42, null, 0);
S.tellMove(pw, '/issues', 'stage-tab', 7, null, 150);
S.tellMove(pw, '/issues', 'stage-tab', 7, null);
out(sent);
""")
    want = ["page:issue,how:stage-open,bf:0,paint:311,ttfb:88,live:5", "page:issues,how:stage-back,bf:0,paint:42,ttfb:-,live:0",
            "page:issues,how:stage-tab,bf:0,paint:7,ttfb:-", "page:issues,how:stage-tab,bf:0,paint:7,ttfb:-"]
    assert got == ["/fresh?move=" + quote(m, safe="") for m in want]


def test_lost_line_is_pure_and_bounded():
    """앱 버려짐 줄(`stage-lost`)은 껍데기가 칸 창 없이 짓는다 — page:other, 그림·첫바이트 `-`, live 는 버려지기 전 마지막 값(0..99, 못 읽으면 꼬리 없음)."""
    got = _many(["P.lostLine('6')", "P.lostLine(0)", "P.lostLine(99)", "P.lostLine('100')", "P.lostLine('x')", "P.lostLine(null)", "P.lostLine('-3')"])
    base = "page:other,how:stage-lost,bf:0,paint:-,ttfb:-"
    assert got == [base + ",live:6", base + ",live:0", base + ",live:99", base, base, base, base]
    assert _many(["S.LIVE_KEY"]) == ["wd.stage.live"]


def _fn_src(js, head):
    """`head`(`function name(`)로 시작하는 함수 글을 중괄호 짝으로 잘라 낸다 — DOM 부분은 통째로는 못 싣는다(껍데기 문서가 없다)."""
    i = js.index(head)
    j = js.index("{", i)
    depth = 0
    for k in range(j, len(js)):
        depth += (js[k] == "{") - (js[k] == "}")
        if depth == 0:
            return js[i:k + 1]
    raise AssertionError(head)


def test_shell_writes_live_and_reports_lost():
    """DOM 갈래 이음 — 버려지기 전 마지막 값은 살아 있는 칸 수여야 한다(판 3 정한 것 9). 적는 자리는 `cap`(센 뒤·쉬게 한 뒤)·`drop`(걷은 뒤)·
    껍데기가 뒤로 갈 때(`noteLive`) 셋이고, `start()` 가 제일 먼저 wasDiscarded 를 읽어 stage-lost 를 한 번 보낸다. 쓰는 자리는 함수 글을 잘라
    가짜 더미 위에서 돌려 값으로 잰다."""
    js = str(ui.STAGE_JS)
    assert "document.wasDiscarded" in js and "S.tellLost(" in js
    assert js.index("document.wasDiscarded") < js.index("if(!cookieOn()||!phoneNow())")
    assert js.index("document.addEventListener('visibilitychange', noteLive)") < js.index("document.addEventListener('visibilitychange', leaveStale)")
    assert "var n, id, hit, k, shadow, map, live;" in js and "live=liveN();" in js        # cap 의 세기는 liveN 하나
    src = "\n".join(_fn_src(js, h) for h in ("function liveN(", "function keepLive(", "function noteLive(", "function drop("))
    got = _node("""
var stacks={a:[{frame:1},{frame:1},{frame:1}], b:[{frame:1},{frame:null}], c:null}, own=Object.prototype.hasOwnProperty;
function each(fn){ var k,i; for(k in stacks)if(own.call(stacks,k)&&stacks[k])for(i=0;i<stacks[k].length;i++)fn(stacks[k][i],k,i); }
var store={}, S={LIVE_KEY:'wd.stage.live'}, document={visibilityState:'visible'}, sessionStorage={setItem:function(k,v){ store[k]=v; }};
function unDrag(){} function bury(){} function unwatch(){}
""" + src + """
var seen=[];
noteLive(); seen.push(store[S.LIVE_KEY]);                       // 보이는 동안은 안 적는다
drop(stacks.a[0]); seen.push(store[S.LIVE_KEY]);                // 걷으면 4 -> 3
drop(stacks.a[1]); drop(stacks.a[1]); seen.push(store[S.LIVE_KEY]);   // 같은 칸을 또 걷어도 그대로 2
stacks.a[2].frame=null; seen.push(store[S.LIVE_KEY]);           // 다른 길(쉬게 함 등)로 준 것은 아직 안 적혔다
document.visibilityState='hidden'; noteLive(); seen.push(store[S.LIVE_KEY]);   // 뒤로 갈 때 맞춘다 -> 1
console.log(JSON.stringify(seen));
""")
    assert got == [None, "3", "2", "2", "1"]


def test_paint_since_crosses_window_clocks():
    """누름은 한 창의 시계, 첫 그림은 칸 창의 시계 — 둘 다 timeOrigin 으로 펴서 뺀다. 값이 없거나 거꾸로면 null(줄에는 `-`)."""
    got = _many(["P.since(1000, 900, 150)", "P.since(1000.5, 1000, 42.25)", "P.since(1000, 900, null)",
                 "P.since(null, 900, 150)", "P.since(1000, null, 150)", "P.since(1000, 900, 50)"])
    assert got == [50, 41.75, None, None, None, None]


def test_hidden_tab_tops_receive_and_covered_panes_get_news():
    """숨은 칸(이 계획이 정한 것 13, 결정 20200.4 「숨은 탭도 늘 받는다」) — 더미마다 맨 칸은 변경을 받고(`check`, 지금 탭이든 다른 탭이든),
    덮인 아래 칸은 「바뀜」 표시만(`news`) 단 뒤 드러날 때 받는다. 화면이 안 보는 변경은 둘 다 아무것도 안 한다."""
    got = _run(_DEEP + r"""
var r=P.roles(st.stacks), only={'/issues':[E('x','/issues')], menu:null};
out([r, P.roles(only), P.feedAct(r.c, true), P.feedAct(r.e, true), P.feedAct(r.a, true), P.feedAct(r.b, true),
     P.feedAct(r.a, false), P.feedAct(r.c, false)]);
""")
    assert got[0] == {"a": "under", "b": "under", "c": "top", "d": "under", "e": "top"}
    assert got[1] == {"x": "top"}
    assert got[2:] == ["check", "check", "news", "news", None, None]


def test_only_the_shown_pane_is_unveiled():
    """가림(고침 1회차, controller 판정) — 보이는 칸은 지금 탭 맨 칸 하나뿐이다. 다른 탭 맨 칸도 덮인 아래 칸도 가린 문서다(화면의
    스스로 묻기가 탭 수만큼 연결을 쥐지 않게). 받기 몫(`roles`)과는 따로다 — 다른 탭 맨 칸은 가려도 'top' 이라 변경을 받는다."""
    got = _run(_DEEP + r"""
var v=P.veil(st.stacks, st.cur), r=P.roles(st.stacks);
out([v, P.veil(st.stacks, '/issues'), P.veil({'/issues':[E('x','/issues')], menu:null}, '/issues'), P.veil(st.stacks, 'menu'),
     P.feedAct(r.c, true)]);
""")
    assert got[0] == {"a": True, "b": True, "c": True, "d": True, "e": False}
    assert got[1] == {"a": True, "b": True, "c": False, "d": True, "e": True}
    assert got[2] == {"x": False}
    assert got[3] == {"a": True, "b": True, "c": True, "d": True, "e": True}      # 지금 탭 더미가 없으면 모두 가린다
    assert got[4] == "check"                                                      # 가린 다른 탭 맨 칸도 받는다
    js = str(ui.STAGE_JS)
    i = js.index("function turnAll(")
    assert "P.veil(stacks, cur)" in js[i:js.index("\n  }\n", i)]


_CLOAK_PRE = r"""
function Doc(){ this.native=false; }
Object.defineProperty(Doc.prototype, 'hidden', {configurable:true, get:function(){ return this.native; }});
var doc=new Doc(), L=[], under=false;
var w={Document:Doc, document:doc, addEventListener:function(k, f, c){ L.push([k, f, c]); }};
"""


def test_cloak_follows_the_shell_signal_not_document_hidden():
    """숨은 칸 문서의 `document.hidden` 은 위층을 따라 거짓이다(iframe 은 `visibility` 로 가려도 보이는 문서) — 그래서 화면의 멈춤·다시
    잇기(`perf.js`·`sessionchat.js`·`mq.js` 틱 등)는 껍데기가 주는 표지로 판다: 칸 문서의 `hidden`·`visibilityState` 를 덮어 껍데기 값
    (보이는 칸이 아님 — `veil`)이나 원래 값(앱 창이 가려짐·문서가 떠남) 가운데 하나라도 참이면 가려졌다. 앱 창이 가려지고 돌아올 때 브라우저가 쏘는
    visibilitychange 는 덮인 칸에는 안 들린다(내내 가려져 있었다)."""
    got = _run(_CLOAK_PRE + r"""
S.cloak(w, function(){ return under; });
var r=[doc.hidden, doc.visibilityState];
under=true; r.push(doc.hidden, doc.visibilityState);
under=false; doc.native=true; r.push(doc.hidden, doc.visibilityState);
doc.native=false;
var stopped=0, ev=function(t){ return {isTrusted:t, stopImmediatePropagation:function(){ stopped++; }}; };
var vc=L.filter(function(x){ return x[0]==='visibilitychange'; })[0];
under=true; vc[1](ev(true)); vc[1](ev(false)); under=false; vc[1](ev(true));
out([r, stopped, vc[2]]);
""")
    assert got == [[False, "visible", True, "hidden", True, "hidden"], 1, True]


def test_shell_wires_changes_and_marks():
    """작업 8 의 DOM 갈래가 순수 판정에 이어져 있다(실제 동작은 작업 9 라이브 장면) — 껍데기 긴 대기는 `/fresh?since=&boot=&wait=1`,
    칸에 나누기는 `roles`·`feedAct` 와 칸 창의 `wdFresh.pure.wants`, 드러난 칸의 「바뀜」은 `F.check('tab')`, 칸 문서의 가림은 `S.cloak`,
    재는 줄 셋은 `S.tellMove`."""
    js = str(ui.STAGE_JS)
    for part in ("'/fresh?since='+encodeURIComponent(fseq)+'&boot='+encodeURIComponent(fboot)+(wait?'&wait=1':'')",
                 "P.roles(stacks)", "P.feedAct(", "F.pure.wants(F.pure.words(", "check('tab')",
                 "S.cloak(w, function(){ return !!e.dk; })", "timed('stage-open', t0)", "timed('stage-back',", "timed('stage-tab',",
                 "S.tellMove(w, e.url, m.how,"):
        assert part in js, part


# ── 위층 go 맞추기(작업 9 고침 1회차) — 버려진 go·늦은 go·바로 온 go ──
# 가짜 위층 기록: 첫 go(n) 을 ① 바로(5ms) ② 늦게(GO_WAIT 700ms 의 1.5초 비율 — wait 50ms 에 110ms) ③ 버림(안 옮김), 그 뒤 go 는 바로. 옮겨지면 popstate 처럼 pop() 을
# 부르고, 껍데기 몫이 아니면(pop() 거짓) 위층 onPop 이 사용자 OS 뒤로로 치는 자리라 `backs` 를 센다. 0 아래로 가면 앱 밖(`left`).
# 끝에 위층 번호가 껍데기 hist 와 같고 사용자 뒤로로 친 popstate 가 0번이어야 한다. adopt 는 집 첫 단계 지킴 칸 받아들이기(DOM 부분 몫 흉내).
# 때는 가상 시계로 잰다 — 진짜 시계로는 늦은 go(110·120ms)와 다시 낸 go(100ms 남짓)의 사이가 10~20ms 라, 바쁜 기계에서 차례가 바뀌어 졌다.
# 예약을 때 순서로 하나씩 돌리고 사이마다 진짜 `setImmediate` 로 Promise 이음을 비운다. `Date.now` 도 같은 시계다.
_CLOCK = r"""
var setTimeout=(function(real){
  var now=0, n=0, q=[], on=false;
  Date.now=function(){ return now; };
  function turn(){
    if(!q.length){ on=false; return; }
    q.sort(function(a, b){ return a.at-b.at||a.n-b.n; });
    var t=q.shift(); now=t.at; t.f(); real(turn);
  }
  return function(f, ms){ q.push({at:now+(ms||0), n:n++, f:f}); if(!on){ on=true; real(turn); } };
})(setImmediate);
"""
_TRAIL = _CLOCK + r"""
function world(kind, top0, adoptable){
  var w={top:top0, backs:0, left:false, hist:null, gos:0};
  var H={top:function(){ return w.top; }, later:function(f, ms){ setTimeout(f, ms); },
         go:function(n){ var apply=function(){ w.top+=n; if(w.top<0)w.left=true; if(!w.tr.pop())w.backs++; }, first=!w.gos++;
           if(!first||kind==='immediate')setTimeout(apply, 5); else if(kind==='delayed')setTimeout(apply, 110); }};
  w.tr=P.trail(H, 50, 400);
  w.adopt=function(){ if(!adoptable)return false; w.hist=w.top; return true; };
  return w;
}
function run(kind, top0, target, adoptable){
  return new Promise(function(done){
    var w=world(kind, top0, adoptable);
    w.hist=target;
    w.tr.settle(top0-target, target, top0, w.adopt).then(function(){
      setTimeout(function(){ done({kind:kind, top:w.top, hist:w.hist, backs:w.backs, left:w.left, busy:w.tr.busy()}); }, 600);
    });
  });
}
"""


@pytest.mark.parametrize("kind", ["immediate", "delayed", "dropped"])
def test_trail_go_lands_on_hist_without_user_back(kind):
    """깊이 3 → 2(위층 2 → 1) 와 집 첫 단계 원래 제출 뒤(위층 1 → 0, 지킴 칸 받아들이기 가능) 두 자리에서 go 가 바로·늦게·버려져도
    끝에 위층 번호 == hist 이고 사용자 뒤로로 친 popstate 0 · 앱 밖 아님 · 기다리는 go 없음."""
    got = _run(_TRAIL + f"Promise.all([run({json.dumps(kind)}, 2, 1, false), run({json.dumps(kind)}, 1, 0, true)]).then(out);")
    for r in got:
        assert (r["top"], r["backs"], r["left"], r["busy"]) == (r["hist"], 0, False, False), got


def test_trail_pane_only_go_leaves_no_expected_popstate():
    """칸 몫 기록 칸만 넘는 go(위층 번호가 그대로 — 숨은 탭 popTo·쉬는 칸의 걷은 몫, `settle(k, t, t)`)는 위층 popstate 를 낳지 않는다.
    그 뒤 받을 몫(GO_LATE) 안에 사용자가 OS 뒤로를 내면 그것은 사용자 뒤로다 — 먹히거나 앞으로 되돌려지면 안 된다(재리뷰 1회차 Important)."""
    got = _run(_CLOCK + r"""
var w={top:1, backs:0}, gos=0;
var tr=P.trail({top:function(){ return w.top; }, later:function(f, ms){ setTimeout(f, ms); },
                go:function(n){ gos++; }}, 50, 400);                 /* 칸 iframe 기록만 넘는다 — 위층은 안 움직이고 popstate 없음 */
tr.settle(1, 1, 1, null).then(function(){
  setTimeout(function(){ w.top=0; if(!tr.pop())w.backs++; }, 60);   /* 받을 몫 기한(400) 안의 사용자 OS 뒤로 */
  setTimeout(function(){ out({top:w.top, backs:w.backs, gos:gos, busy:tr.busy()}); }, 600);
});
""")
    assert got == {"top": 0, "backs": 1, "gos": 1, "busy": False}, got


def test_how_marks():
    """칸 다시 세우기 알림(판 3 정한 것 3) — 껍데기가 칸마다 든 표지(`e.how`)를 `wdStage.how(win)`(= `S.how`)으로 칸 문서에 답한다.
    DOM 없는 꾸러미에서는 정의만 있고 모르는 창은 null. 표지는 새 칸·칸 안 이동 'open', 쉬던 칸 깨우기(`ensure` 의 rest) 'wake',
    못 불러옴·느림의 다시 불러오기 'reload', 뒤로로 드러난 칸과 껍데기 go 가 되감은 칸의 다시 싣기 'back'. 읽는 쪽은
    `talkview.INFO_GO_JS`(test_desk_issues_20090)·`flow_view._TAB_FIT_JS`(test_flow_view), 실측은 장면 `wakeinfo`·`itab`."""
    got = _many(["typeof S.how", "typeof window.wdStage.how", "window.wdStage.how===S.how", "S.how({})", "S.how(null)"])
    assert got == ["function", "function", True, None, None]
    js = str(ui.STAGE_JS)
    for part in ("how:'open'", "if(e.rest)e.how=P.wakeHow(e.rest);", "e.how='reload';", "e.how=how||'open';", "pass(e, want, 'back')",
                 "if(target.el)target.how='back';", "howOf=function(w){ var e=byWin(w); return e&&e.how||null; };"):
        assert part in js, part


def test_sec_copy():
    """껍데기 조수 단추 표지 베끼기(판 3 정한 것 4) — 순수 `P.secCopy(src)` 가 맨 칸 `.secbtn` 에서 읽은 {dot, cnt, sx} 를 같은 값으로
    낸다(점·펼침은 참거짓, 수는 글 — 감춘 수는 ''). 맨 칸 단추가 없으면(안 실림) 모두 끈다. DOM 갈래 `secSync` 는 칸이 드러날 때
    (`turnAll` 뒤)·변경 받기(`feed`) 뒤·조수 단추 누름 뒤 300ms 에 부른다 — 실측은 장면 `secbtn`."""
    got = _many(["P.secCopy({dot:true, cnt:'3', sx:false})", "P.secCopy({dot:false, cnt:'', sx:true})",
                 "P.secCopy({dot:1, cnt:12, sx:0})", "P.secCopy({dot:false, cnt:'99+', sx:false})",
                 "P.secCopy(null)", "P.secCopy({})"])
    assert got == [{"dot": True, "cnt": "3", "sx": False}, {"dot": False, "cnt": "", "sx": True},
                   {"dot": True, "cnt": "12", "sx": False}, {"dot": False, "cnt": "99+", "sx": False},
                   {"dot": False, "cnt": "", "sx": False}, {"dot": False, "cnt": "", "sx": False}], got
    js = str(ui.STAGE_JS)
    for part in ("function secSync(", "P.secCopy(", "setTimeout(secSync, 300)"):
        assert part in js, part
    i = js.index("function turnAll(")
    assert "secSync();" in js[i:js.index("\n  }\n", i)]
    i = js.index("function hear(")
    assert "secSync();" in js[i:js.index("\n  }\n", i)]                        # 변경 받기(feed) 뒤 한 번


def test_chain_panes_never_shown_wake_as_open():
    """깊은 진입 사슬이 지어 둔 아래 단계(한 번도 안 실린 칸)는 세울 때 'open' 이다 — 사람이 본 적 없는 화면이라 정보 면 넘기기·탭 맞춤이
    새로 연 것으로 친다(판 2 와 같다). 실렸다가 상한으로 쉰 칸만 'wake'. 「안 실림」 표지(rest.fresh)는 사슬 칸이 달고(`entries`),
    다시 읽기 되살림에도 이어진다(`save`·`restore`). 실측은 장면 `deep`."""
    got = _many(["P.wakeHow({anchor:null, fresh:true})", "P.wakeHow({anchor:null})", "P.wakeHow({anchor:{y:3}, fresh:false})",
                 "P.wakeHow(null)"])
    assert got == ["open", "wake", "wake", "wake"]
    js = str(ui.STAGE_JS)
    for part in ("e.rest={anchor:null, fresh:true};", "if(e.rest&&e.rest.fresh)o.fresh=1;", "e.rest={anchor:x.anchor||null, fresh:!!x.fresh};",
                 "e.rest={anchor:a};"):
        assert part in js, part


def test_kbd_judgment():
    """자판 판정(판 3 정한 것 6) — 껍데기 높이가 가장 큰 높이보다 120px(`T.kbd`) **넘게** 줄면 자판이 떴다(`P.kbdOpen`). 가장 큰 높이는
    폭(`innerWidth`)이 같은 동안만 키우고, 폭이 바뀌면(화면 돌리기) 그 높이로 새로 잡는다(`P.kbdMax`) — 가로→세로로 높이가 바뀌어도
    자판으로 잘못 읽지 않는다(Review Focus 4). 판정은 `wdStage.kbd()`(= `S.kbd`)로 칸 문서에 답하고, DOM 없는 꾸러미에서는 거짓이다.
    DOM 갈래는 껍데기 `resize` 에서 `body.sg-kbd` 를 달고 뗀다 — 실측은 장면 `kbd`."""
    got = _many(["P.kbdOpen(500, 800)", "P.kbdOpen(700, 800)", "P.kbdOpen(680, 800)", "P.kbdOpen(679, 800)", "S.T.kbd"])
    assert got == [True, False, False, True, 120], got
    # 가장 큰 높이 — 같은 폭이면 키우기만, 폭이 바뀌면 새로
    got = _run(r"""
var s=null, seq=[];
function step(w, h){ s=P.kbdMax(s, w, h); seq.push([s.max, P.kbdOpen(h, s.max)]); }
step(390, 760);      /* 처음 */
step(390, 420);      /* 자판 */
step(390, 760);      /* 자판 닫힘 */
step(844, 340);      /* 가로로 돌림 — 폭이 바뀌어 새로 잡는다(자판 아님) */
step(844, 200);      /* 가로에서 자판 */
step(390, 760);      /* 세로로 돌림 — 새로 */
step(390, 780);      /* 주소 줄이 접혀 커짐 — 키운다 */
out(seq);
""")
    assert got == [[760, False], [760, True], [760, False], [340, False], [340, True], [760, False], [780, False]], got
    got = _many(["typeof S.kbd", "typeof window.wdStage.kbd", "window.wdStage.kbd===S.kbd", "S.kbd()"])
    assert got == ["function", "function", True, False]
    js = str(ui.STAGE_JS)
    i = js.index("function kbdSync(")
    part = js[i:js.index("\n  }\n", i)]
    for bit in ("P.kbdMax(", "P.kbdOpen(", "'sg-kbd'"):
        assert bit in part, bit
    assert "if(!open&&wid===kbdSt.w)" in part and "wdFind.done()" in part     # 폭이 같을 때 내려간 것만 찾기를 끝낸다(이슈 #20619)
    assert "window.addEventListener('resize', kbdSync)" in js


def test_here_panel_is_read_from_the_top_pane():
    """여기서 묻기 판(이슈 #20628) — 칸 문서는 `wdStage.here()` 로 알리기만 하고 껍데기가 맨 칸 문서의 표지(`html.here-on`)를 다시 읽는다. 알림에
    켬·끔을 실으면 판이 열린 채 칸이 걷히거나 바뀔 때 끔이 오지 않아 하단 줄이 안 돌아온다. 자판 표지는 건드리지 않는다. 실측은 `herask.mjs`."""
    got = _many(["typeof S.here", "window.wdStage.here===S.here", "S.here()===undefined"])
    assert got == ["function", True, True], got
    js = str(ui.STAGE_JS)

    def part(name):
        i = js.index(f"function {name}(")
        return js[i:js.index("\n  }\n", i)]
    body = part("hereSync")
    assert "topOf(cur)" in body and "'here-on'" in body and "'sg-here'" in body and "sg-kbd" not in body, body
    assert "sg-here" not in part("kbdSync")
    for name in ("drawHead", "watch", "fail"):          # 맨 칸이 바뀜 · 새 문서를 싣기 시작함 · 못 불러옴
        assert "hereSync()" in part(name), name
    i = js.index("S.adopt=function(")
    assert "hereSync()" in js[i:js.index("\n  };\n", i)]


def test_stale_leave_waits_for_clean():
    """기동 바뀜 다시 싣기(판 3 정한 것 8) — `hear()` 가 기동 바뀜을 들으면 `stale` 만 달고, 껍데기 `visibilitychange` 가 `hidden` 일 때
    `P.mayLeave` 가 참이면 지금 탭 맨 칸의 껍데기 주소(`P.shellHref`)로 다시 싣는다. 쓰던 글·싣는 중·보내는 중 칸이 하나라도 있으면 떠나지
    않고 다음 `hidden` 에 다시 본다(Review Focus 5). 칸 안을 누른 직후(`touched` — 껍데기나 칸 창의 `navigator.userActivation.isActive`)의
    hidden 도 떠나지 않는다 — 파일·카메라 고르기 창이 앱을 가린 것일 수 있다(최종 리뷰 1, 홈·OS 뒤로 손짓은 활성을 주지 않는다). 실측은 장면 `boot`."""
    base = {"stale": 1, "hidden": 1}
    rows = [base, dict(base, writing=1), dict(base, loading=1), dict(base, sending=1), dict(base, stale=0),
            dict(base, hidden=0), {"stale": 0, "hidden": 0}, dict(base, writing=0, loading=0, sending=0), {},
            dict(base, touched=1), dict(base, touched=0)]
    got = _many([f"P.mayLeave({json.dumps(r)})" for r in rows])
    assert got == [True, False, False, False, False, False, False, True, False, False, True], got
    # 껍데기 주소 — 판 2 의 위층 주소 짓기(topAddr)와 같다
    got = _many(["P.shellHref('/issues/12?x=1#d4', '/w/a')", "P.shellHref('/issues/12', '')",
                 "P.shellHref('/issues/12?stage=1', '')", "P.topAddr('/issues/12?x=1', '#d4', '/w/a')"])
    assert got == ["/w/a/issues/12?x=1&stage=1#d4", "/issues/12?stage=1", "/issues/12?stage=1", got[0]], got
    js = str(ui.STAGE_JS)
    i = js.index("function hear(")
    assert "stale=true" in js[i:js.index("\n  }\n", i)]
    i = js.index("function leaveStale(")
    part = js[i:js.index("\n  }\n", i)]
    for bit in ("P.mayLeave(", "P.shellHref(", "keepsDraft(", "e.loading", "touched:", "active()", "userActivation"):
        assert bit in part, bit
    assert "document.addEventListener('visibilitychange', leaveStale)" in js


def test_meter_expires():
    """첫 그림을 기다리는 재는 줄에 시한(판 2 남은 Minor) — 칸 문서가 끝내 첫 그림을 안 알리면 `e.meter` 가 남아, 뒤에 같은 칸에 선 다른
    문서의 첫 그림이 옛 누름 시각으로 엉뚱한 `stage-back` 줄을 냈다. 누름(`t0`)부터 `T.lost`(20초)를 넘은 meter 는 버린다(`P.meterLive`)."""
    got = _many(["S.T.lost", "P.meterLive({how:'stage-back', t0:1000}, 1000+S.T.lost)",
                 "P.meterLive({how:'stage-back', t0:1000}, 1001+S.T.lost)", "P.meterLive({how:'stage-open', t0:1000}, 999)",
                 "P.meterLive(null, 0)", "P.meterLive({how:'stage-tab'}, 0)"])
    assert got == [20000, True, False, True, False, False], got
    js = str(ui.STAGE_JS)
    i = js.index("function opened(")
    part = js[i:js.index("\n  }\n", i)]
    assert "P.meterLive(m, Date.now())" in part, part


def _fn(name):
    """stage.js 의 DOM 갈래 함수 하나의 글(머리 `function name(` 부터 두 칸 들여 쓴 닫는 괄호까지)."""
    js = str(ui.STAGE_JS)
    i = js.index(f"function {name}(")
    return js[i:js.index("\n  }\n", i) + 4]


def _line(name):
    """stage.js 의 한 줄짜리 함수 하나."""
    js = str(ui.STAGE_JS)
    i = js.index(f"function {name}(")
    return js[i:js.index("\n", i) + 1]


def test_the_back_button_takes_the_name_of_the_step_below_when_it_lands():
    """주소로 바로 연 화면(리포트, 문서, 코드)의 뒤로 단추는 아래 칸이 실리기 전에는 서버가 적은 이름을, 실린 뒤에는 그 칸의 이름을 말한다(이슈 #20824).
    아래 칸이 실릴 때 고치는 것은 뒤로 단추뿐이다 — 머리를 통째로 다시 그리면 누르던 면 줄의 링크가 새것으로 바뀐다."""
    got = _run(r"""
var P=S.pure, TABS=['/issues'], NAMES={'/issues':'이슈', menu:'메뉴'}, cur, stacks, nextNo=1, out=[];
function el(){ return {textContent:'', hidden:true, at:{}, setAttribute:function(k, v){ this.at[k]=v; }}; }
var backEl=el(), blEl=el();
function st(){ return stacks[cur]; }
function topOf(k){ var s=stacks[k]||[]; return s[s.length-1]; }
function base(){ return ''; }
function ownBack(){ return false; }
""" + "".join(_line(n) for n in ("tabName", "stepName")) + "".join(_fn(n) for n in ("mk", "entries", "drawBack")) + r"""
function say(){ return [blEl.textContent, backEl.at['aria-label'], backEl.at.href]; }
function open(chain, tab, low){ cur=tab; stacks={}; stacks[tab]=entries(chain, chain[chain.length-1], low); drawBack(); return say(); }
out.push(open(['/issues','/issues/7','/issues/7/report/1'], '/issues', '#7 정보'));
out.push(open(['/docs','/docs/a.md'], 'menu:/docs', '문서'));
out.push(open(['/issues','/issues/7/talk'], '/issues', '이슈'));
out.push(open(['/issues','/issues/7','/issues/7/report/1'], '/issues', ''));
stacks['/issues'][1].name='#7 정보'; drawBack(); out.push(say());
console.log(JSON.stringify(out));
""")
    assert got == [["#7 정보", "뒤로 — #7 정보", "/issues/7"], ["문서", "뒤로 — 문서", "/docs"], ["이슈", "뒤로 — 이슈", "/issues"],
                   ["이슈", "뒤로 — 이슈", "/issues/7"], ["#7 정보", "뒤로 — #7 정보", "/issues/7"]]
    assert "if(e===st()[st().length-2])drawBack();" in _fn("landed")
    assert "if(d>1){\n      drawBack();" in _fn("drawHead")


def test_the_step_below_is_loaded_even_when_the_front_page_finished_first():
    """알림으로 연 화면은 들어오는 움직임이 끝난 뒤에 아래 칸 싣기를 건다 — 첫 그림을 안 알리는 문서(리포트)가 그 전에 다 실렸어도 아래 칸을
    싣는다(이슈 #20824). 아직 싣는 중이면 기다린다(새 iframe 의 빈 문서도 `complete` 다)."""
    got = _run(r"""
var cur='/issues', stacks, loaded, log=[];
function setTimeout(f){ f(); }
function win(e){ return e.w; }
function ensure(e){ loaded=e.url; }
""" + _line("later") + _fn("parentAfter") + r"""
function go(paint, loading, state){
  var par={url:'/issues/7', rest:{}}, top={url:'/issues/7/report/1', paint:paint, loading:loading, fail:false, w:{document:{readyState:state}}};
  stacks={'/issues':[par, top]}; loaded=null; parentAfter('/issues'); var now=loaded; later(top); return [now, loaded];
}
out([go(null,false,'complete'), go(12,false,'interactive'), go(null,true,'complete'), go(null,false,'interactive')]);
""")
    assert got == [["/issues/7"] * 2, ["/issues/7"] * 2, [None, "/issues/7"], [None, "/issues/7"]]


def test_feed_clears_news_on_check():
    """다른 탭에서 걷혀 맨 칸이 된 옛 아래 칸은 「바뀜」(`news`)을 단 채 맨 칸이 된다. 그 칸이 맨 칸으로 변경을 받으면(`F.check('tab')`)
    「바뀜」도 받은 것이라 `news` 를 걷는다(판 2 남은 Minor — 남으면 드러날 때 한 번 더 받는다). 덮인 칸은 그대로 「바뀜」만 단다."""
    got = _run(r"""
function win(e){ return e._w; }
""" + _fn("feed") + r"""
function pane(news){
  var w={__wdStageLanded:1, document:{body:{getAttribute:function(){ return 'issue'; }}}, calls:0};
  w.wdFresh={pure:{words:function(){ return ['issue']; }, wants:function(){ return true; }}, check:function(){ w.calls++; }};
  return {_w:w, seq:0, news:news, loading:false, fail:false, dropped:false};
}
var a=pane(true), b=pane(false);
feed(a, {seq:5}, 'top');
feed(b, {seq:5}, 'under');
out([a.news, a._w.calls, a.seq, b.news, b._w.calls, b.seq]);
""")
    assert got == [False, 1, 5, True, 0, 5], got


def test_trail_keeps_want_until_reached():
    """위층 go 맞추기의 바란 번호(`want`)는 위층이 거기 닿을 때까지 둔다(판 2 남은 Minor) — 늦은 첫 go 와 다시 낸 go 가 둘 다 와서 넘친 만큼
    앞으로 바로잡는 go 가 다시 버려지면, 받을 몫이 먹은 다음 popstate 뒤에 한 번 더 바로잡는다. 닿으면 비운다(뒤의 popstate 를 앞으로
    되돌리지 않는다)."""
    got = _run(_CLOCK + r"""
var w={top:3, backs:0, gos:[]}, n=0;
var tr=P.trail({top:function(){ return w.top; }, later:function(f, ms){ setTimeout(f, ms); },
                go:function(k){ n++; w.gos.push(k);
                  if(n===1)setTimeout(function(){ w.top+=k; if(!tr.pop())w.backs++; }, 120);      /* 첫 go(-1) — 늦게 온다 */
                  else if(n===2)setTimeout(function(){ w.top+=k; if(!tr.pop())w.backs++; }, 5);  /* 다시 낸 go(-1) — 바로 */
                  else if(n===3){}                                                                 /* 앞으로 바로잡는 go(+1) — 버려진다 */
                  else setTimeout(function(){ w.top+=k; if(!tr.pop())w.backs++; }, 5); }}, 50, 400);
tr.settle(1, 2, 3, null).then(function(){
  setTimeout(function(){ w.top-=1; if(!tr.pop())w.backs++; }, 250);   /* 받을 몫 기한 안의 popstate(버려진 바로잡기의 몫이 먹는다) */
  setTimeout(function(){ w.top-=1; if(!tr.pop())w.backs++; }, 700);   /* 닿은 뒤 기한 밖 사용자 뒤로 — 그대로 사용자 뒤로 */
  setTimeout(function(){ out({top:w.top, gos:w.gos, backs:w.backs, busy:tr.busy()}); }, 900);
});
""")
    assert got == {"top": 1, "gos": [-1, -1, 1, 2], "backs": 1, "busy": False}, got


def test_repass_leaves_the_rest_to_the_new_document():
    """되감은 칸 다시 싣기(`landed` 의 `pass(e, want, 'back')`) 뒤 떠나는 문서의 load 가 막대·시계·스크롤 자리를 덮지 않는다(판 2 남은
    Minor) — 다른 문서로 가면 `landed` 가 참을 돌려주고 떠나는 문서에 표지 `__wdStageLeaving` 을 단다. `loadedFrame` 은 그때 그친다
    (막대·시계는 pass 가 새로 잡았고 place·meter·after 는 새 문서 몫). 조각만 다르면(같은 문서 이동) 지금 그대로 마무리한다."""
    land, loaded = _fn("landed"), _fn("loadedFrame")
    assert "if(w.__wdStageLeaving)return true;" in land
    i = land.index("pass(e, want, 'back');")
    tail = land[i:land.index("}", i)]
    assert "w.__wdStageLeaving=1;" in tail and "return true;" in tail, tail
    assert loaded.index("if(landed(e, w))return;") < loaded.index("putPlace(e);") < loaded.index("later(e);"), loaded


def test_repass_fragment_only_finishes_landing():
    """되감은 칸 다시 싣기가 조각만 다른 주소면(`P.canon(want)===P.canon(href)`) 같은 문서 이동이라 DOMContentLoaded 가 다시 오지 않는다
    (최종 리뷰 3). `pass` 가 단 `e.loading` 을 그 자리에서 풀고 이 문서로 마무리한다 — 남으면 `leaveStale` 이 싣는 중으로 읽어 떠나지 않고,
    `watch` 의 못 불러옴 시계(`T.lost`)가 멀쩡한 칸을 「못 불러옴」으로 바꾼다. 다른 문서로 가면 그대로 떠나는 문서 표지(참)."""
    got = _run(r"""
var calls=[], cur='home';
function win(e){ return e._w; }
function hook(){} function paneIndex(){ return 0; } function statusOf(){ return 200; }
function slotNorm(u){ return P.canon(u)+P.hashOf(u); }
function fail(e, k){ calls.push('fail:'+k); } function settled(){ calls.push('settled'); } function readHead(){} function tally(){}
function catchUp(){ calls.push('catchUp'); } function secSync(){} function topOf(){ return null; } function shown(){} function save(){ calls.push('save'); }
function st(){ return []; }
function menuCheck(){} function cap(){} function viewLanded(){} function reopen(){} function viewLeaving(){ return false; }
function pass(e, url, how){ e.how=how; e.url=P.canon(url); e.hash=P.hashOf(url); e.loading=true; e._w.location.href='https://h'+P.slotHref(url, ''); }
""" + _fn("landed") + r"""
function pane(href, want){
  var w={location:{href:href}, navigation:{activation:{navigationType:'traverse'}}, __wdStageAdopted:1, addEventListener:function(){}};
  return {_w:w, want:want, marks:[], loading:true, fail:false, dropped:false, el:null, past:[]};
}
var a=pane('https://h/issues/12?wdstage=1#d1', '/issues/12#d4'), ra=landed(a, a._w), ca=calls.slice();
calls=[];
var b=pane('https://h/issues/12?wdstage=1#d1', '/issues/13'), rb=landed(b, b._w);
out({ra:!!ra, loading:a.loading, url:a.url, hash:a.hash, how:a.how, leaving:!!a._w.__wdStageLeaving, calls:ca,
     rb:rb, bLoading:b.loading, bLeaving:!!b._w.__wdStageLeaving, bCalls:calls});
""")
    assert got == {"ra": False, "loading": False, "url": "/issues/12", "hash": "#d4", "how": "back", "leaving": False,
                   "calls": ["settled", "catchUp", "save"],
                   "rb": True, "bLoading": True, "bLeaving": True, "bCalls": []}, got


def test_view_taps_while_loading_keep_the_last_one():
    """켜진 하단 칸을 다시 눌러 보기를 바꾸는 동안(이슈 #20564) — 또 누르면 옮긴 칸에서 다음을 센다. 새 문서가 실리는 도중이라 보기 줄이 없으면 적어 두었다가
    그 문서가 선 대로 누른다. 앞 문서의 늦은 load 는 떠나는 중으로 읽는다. 막 들어온 탭의 둘째 누름은 먹기만 하고, 설정이 「맨 위로만」이거나 줄이 없으면 맨 위로다."""
    import pathlib as _p
    views = (_p.Path(__file__).resolve().parent.parent / "web" / "navviews.js").read_text(encoding="utf-8")
    got = _run("var doc0=global.document; delete global.document;\n" + views + "\nglobal.document=doc0;\n" + r"""
var FOLDED=true, cur='/issues', pv=null, enterAt=0, mode='view', log=[], E={loading:false}, W1={__wdStageLanded:1, document:{n:1}, i:0};
var navEl={getAttribute:function(){ return mode; }}, V=window.wdNavViews;
V.bar=function(w){ return w.none?null:{i:w.i, names:['가','나','다'], chips:[1,1,1]}; }; V.seen=function(w){ return !w.down; };
V.press=function(w, i){ w.i=i; log.push(i); }; V.buzz=function(){};
var W=W1; function win(){ return W; } function topOf(){ return E; } function drawViews(){} function kv(n, d){ return d; }
""" + "".join(_fn(n) + "\n" for n in ("entered", "viewBar", "viewOf", "viewNext", "viewGo", "viewLeaving", "viewLanded")) + r"""
var r={};
r.two=[viewNext(E, W), viewNext(E, W)]; r.log2=log.slice(); r.pv2=pv.i; r.leaving=viewLeaving(E, W1);
W={document:{n:2}, i:2};                                   /* 새 문서 — 아직 안 섰다 */
r.late=viewNext(E, W); r.dots=viewOf(E).i; r.logLate=log.slice();
W.__wdStageLanded=1; viewLanded(E); r.landed=log.slice(); r.still=!!pv;
W={__wdStageLanded:1, document:{n:3}, i:0}; viewLanded(E); r.done=pv;
mode='top'; r.top=viewNext(E, W); mode='view'; W.down=true; r.down=viewNext(E, W); W.down=false; W.none=true; r.none=viewNext(E, W); W.none=false;
entered(); r.early=viewNext(E, W); r.end=log.slice();
out(r);
""")
    assert got == {"two": [True, True], "log2": [1, 2], "pv2": 2, "leaving": True, "late": True, "dots": 0, "logLate": [1, 2], "landed": [1, 2, 0], "still": True,
                   "done": None, "top": False, "down": False, "none": False, "early": True, "end": [1, 2, 0]}, got


def test_relay_rest_rewrites_only_panes_without_a_frame():
    """사외 길에서 범위를 바꾸면 창이 없는 칸(쉬는 칸·아직 안 세운 깊은 진입 칸)이 깰 주소를 셸이 갈아 둔다(이슈 #20179 판 6 작업 3 리뷰 I-3,
    stagescope.js `idle` → `S.restUrls`). 산 칸(창이 있다)은 그 칸 문서가 따라가니 건드리지 않는다. 바뀐 칸 수를 낸다 — 0 이면 더미를 안 적는다."""
    got = _run(r"""
    var st = {issues: [{url: '/issues', frame: {}}, {url: '/issues/5?repo=edge', frame: null, rest: {anchor: null}}],
              merge: [{url: '/merge?repo=edge', frame: null, rest: {anchor: 'x'}}], decisions: null};
    var n = P.relayRest(st, function(u){ return u.replace('repo=edge', 'repo=none'); });
    var same = P.relayRest(st, function(u){ return u; });
    out({n: n, same: same, urls: [st.issues[0].url, st.issues[1].url, st.merge[0].url]});
    """)
    assert got == {"n": 2, "same": 0, "urls": ["/issues", "/issues/5?repo=none", "/merge?repo=none"]}


def test_second_finger_drops_edge_drag():
    """두 손가락은 글자 크기 몫이다(이슈 #20394 판 2) — 단계 가장자리 끌기 중 둘째 손가락이 닿으면 끌기를 버린다(뒤로 가지 않는다).
    뿌리 `vz-pinch` 가 브라우저 확대를 꺼 pointercancel 이 끌기를 끊어 주지 않는다."""
    import ui
    js = ui._web("stage.js")
    down = js[js.index("function dragDown(ev, e){"):js.index("function dragMove(ev){")]
    assert "if(ev.isPrimary===false){ if(drag)dragDrop(); return; }" in down
    assert down.index("if(ev.isPrimary===false)") < down.index("if(drag||inflight||")


def test_back_restores_and_closes_the_search():
    """뒤로로 드러난 칸의 검색 창을 기록 칸 없이 다시 열고(`_sw.again`), 다음 뒤로는 그 창만 닫는다(`_sw.off`). 쉬던 칸은 실린 뒤에 연다.
    아직 안 뜬 창을 닫느라 뒤로 한 번을 헛돌리지 않는다. 사람이 닫으면(`unfound`) 덤 칸을 걷고, 집 첫 단계면 그 칸이 지킴 칸이 된다."""
    fns = "".join(_fn(n) for n in ("heldTop", "refind", "reopen", "shut", "unfind", "atEnd", "back"))
    got = _run(r"""
var HOME='/i', cur='/i', order=[], stacks, guard, calls, r=[];
function st(){ return stacks[cur]; } function topOf(t){ var s=stacks[t]; return s[s.length-1]; } function prevTab(){ return null; }
function win(e){ return e._w; } function say(){ calls.push('hint'); } function hint(){} function drop(){} function sync(){ calls.push('sync'); } function run(f){ f(); }
function popTo(t, n, how){ stacks[t].splice(n+1); refind(topOf(t)); return Promise.resolve(); }
""" + fns + r"""
function pane(live){ return {_w:live?{__wdStageLanded:1, _sw:{again:function(s){ calls.push('again:'+s.q); return true; }, off:function(){ calls.push('off'); }}}:null, again:{q:'가'}, held:null}; }
function reset(live){ calls=[]; guard=true; stacks={'/i':[pane(live), {}]}; }
function snap(){ r.push([calls.join(), guard, !!topOf(cur).held, st().length]); calls=[]; }
reset(true);
back('os').then(function(){ snap(); return back('os'); }).then(function(){ snap(); reset(false); return back('os'); })
.then(function(){ snap(); var e=topOf(cur); e._w=pane(true)._w; reopen(e); reopen(e); snap(); guard=false; unfind(e); snap(); reset(false); return back('os'); })
.then(function(){ return back('os'); }).then(function(){ snap(); out(r); });
""")
    assert got == [["again:가", True, True, 1], ["off,hint", False, False, 1],
                   ["", True, True, 1], ["again:가", True, True, 1], ["sync", True, False, 1],
                   ["hint", False, False, 1]]


def test_one_back_that_drops_two_slots_steps_back_until_they_match():
    """누름이 쌓은 칸까지 뒤로 한 번에 두 칸이 내려오면(이슈 #20682 안드로이드 실측) 쌓인 칸과 need 가 맞을 때까지 화면도 물러선다 —
    한 단계만 물러서면 다음 뒤로가 관제소를 떠난다. 한 칸만 내려왔으면 칸이 모자라도 한 단계만, 두 칸이어도 맞으면 거기서 멈춘다."""
    fns = "".join(_fn(n) for n in ("heldTop", "refind", "reopen", "shut", "atEnd", "back", "needNow", "onPop")) + "\nfunction secStep(){ return false; }"
    got = _run(r"""
var HOME='/issues', cur, order, stacks, guard, hist, cold=false, floor=null, said, synced, r=[], last;
var history={state:null}, TR={pop:function(){ return false; }};
function st(){ return stacks[cur]; } function topOf(t){ var s=stacks[t]; return s[s.length-1]; }
function prevTab(){ return order.length?order[order.length-1]:null; } function under(){ return P.below(order, stacks, cur, HOME); }
function lent(){ return false; } function win(){ return null; } function say(){ said++; } function hint(){} function drop(){} function readdress(){}
function sweep(){} function timed(){} function clockOf(){} function sync(){ synced++; } function run(f){ last=f(); return last; }
function popTo(t, n){ stacks[t].splice(n+1); refind(topOf(t)); return Promise.resolve(); } function fadeTo(){ return Promise.resolve(); }
""" + fns + r"""
function go(o){
  cur=o.cur||HOME; order=o.order||[]; stacks=o.stacks; guard=true; hist=o.was; said=0; synced=0; last=null; history.state={wdStage:o.at};
  onPop({});
  return Promise.resolve(last).then(function(){ r.push([cur, st().length, !!topOf(cur).held, hist, needNow(), said, synced]); });
}
function two(){ return {'/issues':[{}, {}], '/decisions':[{}]}; }
go({cur:'/decisions', order:['/issues'], stacks:two(), was:2, at:0})
.then(function(){ return go({cur:'/decisions', order:['/issues'], stacks:two(), was:2, at:1}); })
.then(function(){ return go({cur:'/decisions', order:['/issues'], stacks:two(), was:1, at:0}); })
.then(function(){ return go({stacks:{'/issues':[{}, {again:{q:'가'}}, {}, {}]}, was:4, at:2}); })
.then(function(){ return go({stacks:{'/issues':[{}, {}]}, was:3, at:0}); })
.then(function(){ out(r); });
""")
    assert got == [["/issues", 1, False, 0, 0, 1, 1],       # 두 칸 — 목록까지, 알림 한 번
                   ["/issues", 2, False, 1, 1, 0, 1],       # 한 칸 — 이슈
                   ["/issues", 2, False, 0, 1, 0, 1],       # 앞서 모자랐던 칸은 뒤로 한 번에 몰아 물러서지 않는다
                   ["/issues", 2, True, 2, 2, 0, 1],        # 검색으로 돌아온 칸도 한 칸으로 센다
                   ["/issues", 1, False, 0, 0, 1, 1]]       # 화면이 먼저 맞으면 멈춘다


def test_a_press_lays_the_missing_slots_under_the_push_it_makes():
    """화면이 손가락을 떼는 때나 키를 누른 때 스스로 칸을 쌓으면(「이슈 둘레」의 옮겨 가기, 이슈 #20806) 껍데기의 모자란 칸은 그 칸 밑에 놓인다 —
    위에 놓이면 뒤로 한 번이 화면의 칸 대신 껍데기의 칸을 걷는다. 누름이 아닌 쌓기(타이머), Esc, 가려진 칸, 겹침이 열린 때는 이 길로 안 쌓는다."""
    got = _run(r"""
var cur='/issues', stacks, guard, hist, cold, floor=null, mode='tap', started=true, inflight=0, going=0, pressing=null, layer=0, joint, r=[], timers=[];
var location={pathname:'/', search:'', hash:'', href:'', origin:'https://a.test'};
var history={pushState:function(s){ joint.push('껍데기'+s.wdStage); }};
function setTimeout(f){ timers.push(f); } function tasks(){ timers.splice(0).forEach(function(f){ f(); }); }
function st(){ return stacks[cur]; } function topOf(t){ var s=stacks[t]; return s&&s[s.length-1]; } function under(){ return 0; }
function lent(){ return false; } function win(e){ return e?e.w:null; } function openLayer(){ return layer; } function fabGoing(){ return false; }
function active(){ return true; } function atEnd(){ return st().length===1; } function addr(){ return '/'; } function clockOf(){ return 0; } function base(){ return ''; }
""" + "".join(_fn(n) for n in ("needNow", "fill", "tapped", "pressIn", "navigate")) + r"""
function lift(){}
function pane(){
  var on={}, e={w:{location:location, addEventListener:function(t, f){ on[t]=f; }}};
  pressIn(e.w);
  e.press=function(t, then, key){ on[t]({type:t, key:key}); then(); };
  e.push=function(){
    navigate(e, e.w, {navigationType:'push', destination:{sameDocument:true, url:'https://a.test/issues/2/around'}, cancelable:true});
    joint.push('화면');
  };
  return e;
}
function go(o, f){
  var top=pane(), below=pane();
  stacks={'/issues':o.one?[top]:[below, pane(), top]}; guard=!o.one; hist=0; cold=!!o.cold; layer=o.layer||0; joint=[];
  f(top, below); tasks(); r.push(joint.join(' '));
}
go({cold:true}, function(e){ e.press('pointerup', e.push); tasks(); tapped(); });      /* 뒤이은 click 은 더 안 쌓는다 */
go({}, function(e){ e.press('keydown', e.push, 'Enter'); });
go({one:true}, function(e){ e.press('pointerup', e.push); });                          /* 집 첫 단계의 지킴 칸 */
go({}, function(e){ e.push(); });
go({}, function(e){ e.press('pointerup', function(){}); tasks(); e.push(); });
go({}, function(e){ e.press('keydown', e.push, 'Escape'); });
go({}, function(e, below){ below.press('pointerup', below.push); });
go({layer:1}, function(e){ e.press('pointerup', e.push); });
out(r);
""")
    assert got == ["껍데기1 껍데기2 화면", "껍데기1 껍데기2 화면", "껍데기1 화면", "화면", "화면", "화면", "화면", "화면"]


def test_top_mark_reads_the_joint_order():
    """칸 문서의 지금 기록 칸이 합쳐진 기록의 맨 위인가(이슈 #20835) — 위층 번호가 같아도 다른 칸의 것이 나중에 쌓였으면 맨 위가 아니다."""
    m = "{g:3, q:7}"
    got = _many([f"(function(){{ var m={m}; return P.topMark(m, {marks.replace('M', 'm')}, {top}); }})()" for marks, top in (
        ("[M]", 3), ("[{g:1, q:2}, M, {g:3, q:5}]", 3), ("[M]", 4), ("[M, {g:3, q:8}]", 3), ("[M, {g:4, q:1}]", 4), ("[]", 3))])
    assert got == [True, True, False, False, False, True]


def test_view_pick_without_history_move_still_stands_the_guard_slot():
    """고르개로 보기만 바꾼 손짓(`S.viewPick`, 이력 칸을 맞출 일 없음)도 집 첫 단계면 지킴 칸을 세운다 — 안 그러면 새로 연 앱의 첫 손짓이
    이것일 때 뒤로 한 번에 앱이 닫힌다(이슈 #20564 리뷰). 다만 `sync()` 는 부르지 않는다(보기만 바꾸고 맞출 칸이 없는 길에 0.7초 먹힘이 돌아온다)."""
    js = str(ui.STAGE_JS)
    body = _fn_src(js, "S.viewPick=function(")
    i = body.index("if(!moves){")
    stay = body[i:body.index("}", body.index("return null;", i))]
    assert "if(atEnd())guard=true;" in stay and "fill(false);" in stay and "sync()" not in stay
    assert stay.index("guard=true") < stay.index("fill(false)") < stay.index("return null")


def test_list_end_button_walk_back_stands_the_guard_slot():
    """끝 단추로 목록에 물러나(`popTo`) 집 첫 단계에 닿으면 지킴 칸을 세우고 맞춘다 — 집 화면이 `/field`·`/talk` 인 사람이 목록으로 물러난 뒤
    뒤로 한 번에 앱이 닫히던 것(이슈 #20564 리뷰). 같은 `then` 끝은 칸 안 이동의 다른 길(`toTab`·`'first'`·끌기)과 같은 꼴이다."""
    js = str(ui.STAGE_JS)
    body = _fn_src(js, "function listGo(")
    assert "popTo(cur, i, 'btn').then(function(){ if(atEnd())guard=true; return sync(); })" in body
    assert "popTo(cur, i, 'btn').then(sync)" not in body


# 셸이 듣기 전의 변경(이슈 #20669) — 서버가 방금 지어 둔 옛 화면을 먼저 내면 칸 문서의 번호가 껍데기보다 뒤진다. 네 자리: 껍데기보다 옛 문서 ·
# 같은 번호 문서 · 기동이 다른 문서 · 물음이 오는 사이 다른 문서로 바뀐 칸
_MISSED = r"""
var asked=[], fed=[], reply={status:200, json:function(){ return {seq:9, boot:'b1', kinds:['issues'], iids:[7]}; }};
function base(){ return ''; } function fetch(u){ asked.push(u); return Promise.resolve(reply); }
function mk(seq, boot){
  var b={getAttribute:function(k){ return k==='data-fresh-seq'?String(seq):k==='data-fresh-boot'?boot:'issues'; }};
  return {id:'t'+seq+boot, _w:{document:{body:b}}, seq:0, began:0, t0:0, news:false};
}
function win(t){ return t._w; } function feed(t, ev){ fed.push([t.id, ev.seq, ev.kinds, ev.iids]); } function draw(){}
"""


def _missed_case(pre, names, js, floor):
    fns = "\n".join(_fn_src(js, f"function {n}(") for n in names)
    call = "catchUp(t, t._w)"
    return _node(_MISSED + pre + fns + f"""
function go(t){{ tabs.push(t); {call}; }}
var tabs=[], old=mk(3,'b1'), same=mk(5,'b1'), other=mk(3,'b0'), gone=mk(4,'b1');
{floor}=5;
go(old); go(same); go(other); go(gone); gone._w={{document:{{body:{{}}}}}};
setTimeout(function(){{ console.log(JSON.stringify({{asked:asked, fed:fed}})); }}, 20);
""")


_MISSED_WANT = {"asked": ["/fresh?since=3&boot=b1", "/fresh?since=4&boot=b1"], "fed": [["t3b1", 9, ["issues"], [7]]]}


def test_stage_asks_once_for_changes_before_it_listened():
    """폰 단계 껍데기 — 껍데기가 듣기 전 번호의 문서만 그 번호로 한 번 묻고 그 칸에만 나눈다(이슈 #20669). 그새 문서가 바뀐 칸에는 안 나눈다."""
    got = _missed_case("var P={roles:function(){ return {}; }}, stacks={}, heard=[], fboot='b1', ffloor=0;\n",
                       ("catchUp", "missed"), str(ui.STAGE_JS), "ffloor")
    assert got == _MISSED_WANT, got


def test_desk_asks_once_for_changes_before_it_listened():
    """한 창 여러 칸의 셸도 같다(이슈 #20669). 걷힌 칸에도 안 나눈다(`tabs` 에 없다)."""
    got = _missed_case("var heard=[], bootId='b1', floor=0;\n", ("catchUp", "missed"), str(ui.DESK_JS), "floor")
    assert got == _MISSED_WANT, got


def test_shells_floor_follows_dropped_changes():
    """들은 변경이 넘쳐 버려지면 그 번호까지는 들은 것이 아니다 — 바닥이 따라 올라야 그보다 옛 문서가 다시 묻는다(이슈 #20669)."""
    assert "if(heard.length>HEARD_MAX)ffloor=heard.shift().seq;" in _fn_src(str(ui.STAGE_JS), "function hear(")
    assert "if(heard.length>HEARD_MAX)floor=heard.shift().seq;" in _fn_src(str(ui.DESK_JS), "function share(")
    for js, line in ((str(ui.STAGE_JS), "ffloor=+fseq||0;"), (str(ui.DESK_JS), "floor=+seq||0;")):
        assert line in js, line


def test_moving_slots_are_their_own_layer_until_they_rest():
    """밀려 들어오는 칸과 그 밑의 칸은 움직이는 동안만 따로 한 층이다(이슈 #20861) — 없으면 화면 밖에서 시작한 칸의 작은 글자가 선 뒤에도 안 그려지고
    (메모 화면의 ＋ 가 빈 네모), 안 걷으면 쌓인 칸마다 층이 남는다. 진짜 그림은 `tests/live/thoughts.mjs --only plus` 가 센다."""
    got = _run(r"""
var T={recede:0.25, dim:0.3}, r=[];
function mover(el){ return {set:function(v){ el.style.transform=v; }}; }
function el(){ return {inert:false, style:{setProperty:function(){}, removeProperty:function(){}}, classList:{add:function(){}, remove:function(){}}, setAttribute:function(){}}; }
""" + _fn("place") + "".join(_fn(n).split("\n")[0] + "\n" for n in ("unset", "off")) + r"""
var a=el(), b=el();
place(a, b, 390, 390); r.push(a.style.willChange, b.style.willChange);
unset(a); off(b); r.push(a.style.willChange, b.style.willChange);
place(a, null, 0, 390); r.push(a.style.willChange); place(null, b, 0, 390); r.push(b.style.willChange);
out(r);
""")
    assert got == ["transform", "transform", "", "", "transform", "transform"]
