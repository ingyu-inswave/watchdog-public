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


def test_feel_constants_come_from_esqfeel_when_present():
    """손맛 값은 `esqFeel.K` 가 있으면 그것을 읽는다 — 상수 두 벌이 갈라지지 않게."""
    pre = "window.esqFeel={K:{slop:12, swipe:0.4, flingV:200, flingMin:80, dur:250, spring:{stiffness:1}, eat:300}};"
    got = _many(["S.T.slop", "S.T.swipe", "S.T.flingV", "S.T.flingMin", "S.T.dur", "S.T.eat",
                 "P.lock(9,2,20,32)", "P.release('pointerup',160,390,0)", "P.release('pointerup',79,390,500)"], pre=pre)
    assert got == [12, 0.4, 200, 80, 250, 300, None, "pop", "revert"]


def test_need_counts_depth_home_and_guard():
    got = _many(["P.need(1,true,false)", "P.need(3,true,false)", "P.need(1,false,false)", "P.need(1,true,true)",
                 "P.need(2,true,true)", "P.need(3,false,true)"])
    assert got == [0, 2, 1, 1, 1, 3]


def test_ladder_order():
    """위에서부터 첫 맞는 줄 — 겹침 닫기 → 이 탭 아래 단계 → 집 탭 첫 단계 → 집 첫 단계 지킴 칸 알림 → 앱 밖. 겹침이 늘 먼저다."""
    got = _many(["P.ladder({overlay:true, depth:3, onHome:false, guard:true})",
                 "P.ladder({overlay:false, depth:2, onHome:true, guard:true})",
                 "P.ladder({overlay:false, depth:1, onHome:false, guard:true})",
                 "P.ladder({overlay:false, depth:1, onHome:true, guard:true})",
                 "P.ladder({overlay:false, depth:1, onHome:true, guard:false})",
                 "P.ladder({overlay:true, depth:1, onHome:true, guard:false})"])
    assert got == ["overlay", "pop", "home", "hint", "leave", "overlay"]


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


def test_entry_tab_and_menu():
    got = _many(["P.entryTab(['/decisions','/issues/5'], TABS)", "P.entryTab(['/issues','/issues/5','/issues/5/report/1'], TABS)",
                 "P.entryTab(['/sessions','/ai/s/x'], TABS)", "P.entryTab([], TABS)",
                 "P.entryTab(['/merge'], [['/merge','머지','i'],['/issues','이슈','i']])"])
    assert got == ["/decisions", "/issues", "menu", "menu", "/merge"]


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


def test_deep_builds_missing_tab_and_drops_clean_menu():
    """더미가 없는 탭은 사슬 그대로 선다. 「메뉴」 칸은 다른 탭으로 가면 걷는다(판단 19) — 쓰던 글이 있으면 남긴다(판단 45)."""
    got = _run(_DEEP + r"""
var s2={cur:'menu', stacks:{'/issues':[E('a','/issues')], menu:[E('m','/sessions'), E('m2','/ai/s/x')]}};
var r=P.deep(s2, '/merge', [E('g','/merge'), E('h','/merge/12/gate')], dirtyOf({}));
var k=P.deep(s2, '/merge', [E('g','/merge')], dirtyOf({m2:1}));
var mm=P.deep(s2, 'menu', [E('s','/code'), E('t','/code/r')], dirtyOf({}));
out([ids(r.stacks['/merge']), r.stacks.menu, ids(r.drop), ids(r.stacks['/issues']),
     ids(k.stacks.menu), ids(k.drop), ids(mm.stacks.menu), ids(mm.drop)]);
""")
    assert got == [["g", "h"], None, ["m", "m2"], ["a"],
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
    keys = ["{esqSheet:1}", "{fab:1}", "{sw:1}", "{tm:1}", "{rsv:1}", "{ss:0}"]
    got = _many([f"P.overlayState({k})" for k in keys] + ["P.overlayState({wdStage:2})", "P.overlayState(null)",
                                                           "P.overlayState(undefined)", "P.overlayState({})"])
    assert got == [True] * 6 + [False] * 4


def test_slot_traverse_counts_as_one_back():
    """칸 안 글 보내기 뒤 OS 뒤로(이 계획이 정한 것 12) — 껍데기가 낸 것이 아닌 칸 문서의 traverse 는 OS 뒤로 한 번이다."""
    got = _many(["P.traverseIsBack('traverse',false)", "P.traverseIsBack('traverse',true)", "P.traverseIsBack('push',false)",
                 "P.traverseIsBack('replace',false)", "P.traverseIsBack('reload',false)"])
    assert got == [True, False, False, False, False]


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
             "/ai/s/ab12cd34", "/code/edge/main/blob/a.py", "/search", "/nowhere/x", "/show/k1/proto.html", "/offsite/x"]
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
                 "P.paneBack({depth:1,onHome:true,guard:true,hist:0})"])
    assert got == ["step", "step", "quiet", "hint", "hint"]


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
             "/ai/s/ab12cd34", "/code/edge/main/blob/a.py", "/search", "/nowhere/x", "/show/k1/proto.html"])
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
    """메뉴 고침(판단 41) — 하단 탭에서 빠진 탭의 더미는 걷되 쓰던 글 칸은 「메뉴」 칸 위로 옮긴다. 지금 탭이 빠졌으면 옮긴 칸이 있을 때
    「메뉴」, 없으면 집 탭. 남은 탭은 그대로. 받은 더미는 고치지 않는다."""
    got = _run(_DEEP + r"""
var s={cur:'/merge', stacks:{'/issues':[E('a','/issues')], '/merge':[E('g','/merge'), E('h','/merge/3')], '/inbox':[E('n','/inbox')],
       menu:[E('m','/sessions')]}};
var snap2=JSON.stringify(s);
var r=P.retab(s, ['/issues','/decisions'], '/issues', dirtyOf({h:1}));
var q=P.retab(s, ['/issues','/decisions'], '/issues', dirtyOf({}));
var same=P.retab(s, ['/issues','/merge','/inbox'], '/issues', dirtyOf({}));
var noMenu=P.retab({cur:'/issues', stacks:{'/issues':[E('a','/issues')], '/inbox':[E('n','/inbox'), E('n2','/inbox/2')]}}, ['/issues'], '/issues', dirtyOf({n2:1}));
out([r.cur, ids(r.stacks.menu), ids(r.drop), r.stacks['/merge'], ids(r.stacks['/issues']),
     q.cur, ids(q.stacks.menu), ids(q.drop),
     same.cur, ids(same.drop), ids(same.stacks['/merge']),
     noMenu.cur, ids(noMenu.stacks.menu), ids(noMenu.drop),
     JSON.stringify(s)===snap2]);
""")
    assert got == ["menu", ["m", "h"], ["g", "n"], None, ["a"],
                   "/issues", ["m"], ["g", "h", "n"],
                   "/merge", [], ["g", "h"],
                   "/issues", ["n2"], ["n"],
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


def test_retab_says_when_the_landing_tab_has_no_stack():
    """메뉴 고침이 지금 탭을 걷고 옮길 쓰던 글이 없으면 집 탭으로 간다 — 집 탭 더미가 한 번도 지어지지 않았으면 `fresh` 로 알린다(리뷰
    Important 3: 그대로 `arrive` 하면 보이는 칸까지 걷고 빈 화면). DOM 쪽 `arrive` 는 그때 `fadeTo` 로 첫 칸을 짓는다."""
    got = _run(_DEEP + r"""
var s={cur:'/merge', stacks:{'/merge':[E('g','/merge'), E('h','/merge/3')]}};
var r=P.retab(s, ['/issues','/decisions'], '/issues', dirtyOf({}));
var k=P.retab({cur:'/merge', stacks:{'/merge':[E('g','/merge')], '/issues':[E('a','/issues')]}}, ['/issues'], '/issues', dirtyOf({}));
var m=P.retab(s, ['/issues'], '/issues', dirtyOf({h:1}));
out([r.cur, r.fresh, ids(r.drop), k.fresh, m.cur, m.fresh]);
""")
    assert got == ["/issues", True, ["g", "h"], False, "menu", False]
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
    """가짜 칸 창 — `fresh.js` 의 순수 판정(`wdFresh.pure`)만 싣는다(`_wdFresh` 를 먼저 세워 DOM 부분 앞에서 멈춘다)."""
    return ("var pw={_wdFresh:true};\n(function(window){\n" + str(ui.FRESH_JS) + "\n})(pw);\n"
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
_TRAIL = r"""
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
    got = _run(r"""
var w={top:1, backs:0}, gos=0;
var tr=P.trail({top:function(){ return w.top; }, later:function(f, ms){ setTimeout(f, ms); },
                go:function(n){ gos++; }}, 50, 400);                 /* 칸 iframe 기록만 넘는다 — 위층은 안 움직이고 popstate 없음 */
tr.settle(1, 1, 1, null).then(function(){
  setTimeout(function(){ w.top=0; if(!tr.pop())w.backs++; }, 60);   /* 받을 몫 기한(400) 안의 사용자 OS 뒤로 */
  setTimeout(function(){ out({top:w.top, backs:w.backs, gos:gos, busy:tr.busy()}); }, 600);
});
""")
    assert got == {"top": 0, "backs": 1, "gos": 1, "busy": False}, got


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
