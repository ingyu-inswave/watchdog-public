"""web/stageback.js(이슈 #20200 판 1 작업 2) — 뒤로 단추의 순수 판정(`window.wdStage.pure`)과 들어온 길 가르기(`go`).
node 위 최소 가짜 창(`window` 하나)으로 싣는다(test_desk_js.py 와 같은 방식). node 가 없으면 건너뛴다."""
import json
import shutil
import subprocess

import pytest

import ui


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — stageback.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _run(body, base=""):
    """가짜 창 위에 stageback.js 를 싣고 `body`(마지막 줄이 console.log(JSON))를 돈다."""
    pre = "var window = {};\n" + f"window.WD_BASE = {json.dumps(base)};\n"
    return _node(pre + str(ui.STAGEBACK_JS) + "\nvar S = window.wdStage, P = S.pure;\n" + body)


def _call(expr, base=""):
    return _run("console.log(JSON.stringify(" + expr + "));", base)


# ── 순수 판정 ─────────────────────────────────────────────────────────────────

def test_rel_strips_origin_and_base():
    """출처·접두를 떼고 조각을 버린다. 다른 출처면 빈 글 — 사외 길 접두가 섞이면 이름 표 열쇠가 어긋난다."""
    got = _call("[P.rel('https://h/watchdog/c/a/issues/1?x=1#d2','https://h','/watchdog/c/a'),"
                " P.rel('https://x/watchdog/c/a/issues/1','https://h','/watchdog/c/a'),"
                " P.rel('https://h/watchdog/c/a','https://h','/watchdog/c/a'),"
                " P.rel('https://h/watchdog/c/ab/issues','https://h','/watchdog/c/a'),"
                " P.rel('https://h/issues/5#info','https://h',''),"
                " P.rel('/watchdog/c/a/merge?x=1','https://h','/watchdog/c/a')]")
    assert got == ["/issues/1?x=1", "", "/", "/watchdog/c/ab/issues", "/issues/5", "/merge?x=1"]


def test_hash_parent_is_decisions():
    """결정 목록에서 연 이슈 문서(`#dec…`·`#d<번호>`) — 바로 들어왔으면 부모는 결정(판단 34)."""
    got = _call("[P.hashParent('/issues/12','#dec3'), P.hashParent('/issues/12/talk','#d40'),"
                " P.hashParent('/issues','#dec'), P.hashParent('/issues/12','#info'),"
                " P.hashParent('/issues/12/report/3','#dec'), P.hashParent('/issues/12/talk','#d4x')]")
    assert got == [["/decisions", "결정"], ["/decisions", "결정"], None, None, None, None]


def test_remember_caps_oldest():
    """넣은 차례를 지키고 상한을 넘으면 가장 옛것을 버린다. 같은 열쇠는 새것으로 맨 뒤에 다시 선다."""
    got = _run("var m = {}; for (var i = 1; i <= 51; i++) m = P.remember(m, '/k' + i, 'n' + i, 50);\n"
               "var r = P.remember({'/a':'1','/b':'2'}, '/a', '3', 50);\n"
               "console.log(JSON.stringify([Object.keys(m).length, '/k1' in m, Object.keys(m)[0], m['/k51'],"
               " Object.keys(r), r['/a']]));")
    assert got == [50, False, "/k2", "n51", ["/b", "/a"], "3"]


def test_name_for_falls_back():
    got = _call("[P.nameFor({'/issues':'이슈'},'/issues','x'), P.nameFor({'/issues':'이슈'},'/merge','머지 큐'),"
                " P.nameFor(null,'/merge','머지 큐'), P.nameFor({}, '/x', '')]")
    assert got == ["이슈", "머지 큐", "머지 큐", ""]


# ── 들어온 길 가르기 ─────────────────────────────────────────────────────────

_FAKE = r"""
var calls = {back: 0, replace: [], prevented: 0, shut: 0};
window.location = {origin: 'https://h', href: 'https://h/watchdog/c/a/issues/12', replace: function(u){ calls.replace.push(u); }};
window.history = {length: %(hlen)d, back: function(){ calls.back++; }};
window.document = {referrer: %(ref)s};
var ev = {preventDefault: function(){ calls.prevented++; }};
var el = {href: '/watchdog/c/a/issues'};
"""


def test_name_survives_a_changed_query():
    """검색 화면은 실린 뒤 주소의 질의를 바꾼다 — 경로가 같으면 그 이름이다."""
    assert _call("[P.nameFor({'/search?q=a':'검색'},'/search?q=a&tab=all','x'), P.nameFor({'/search?q=a':'검색'},'/issues?q=a','x')]") == ["검색", "x"]


def _go(hlen, ref, extra=""):
    return _run(_FAKE % {"hlen": hlen, "ref": json.dumps(ref)} + extra
                + "S.go(ev, el);\nconsole.log(JSON.stringify(calls));", base="/watchdog/c/a")


def test_direct_entry_replaces_to_parent():
    """알림으로 설치 앱에 바로 들어옴 — history.back() 은 앱을 닫는다. 부모로 바꿔 간다."""
    got = _go(1, "")
    assert got == {"back": 0, "replace": ["/watchdog/c/a/issues"], "prevented": 1, "shut": 0}


def test_same_origin_goes_back():
    got = _go(3, "https://h/watchdog/c/a/issues?view=made")
    assert got == {"back": 1, "replace": [], "prevented": 1, "shut": 0}


def test_the_button_closes_what_is_up_first():
    """제 기록 칸을 쌓은 겹침(조수 창, ＋ 판, 메뉴 시트)이 떠 있으면 단추는 그것부터 닫는다 — 바로 들어온 화면이어도 부모로 안 간다(이슈 #20835).
    칸만 남고 이미 닫혔거나 겹침의 칸이 아니면 전처럼 부모로 간다."""
    def at(state, up):
        return _go(2, "", f"window.history.state={state}; window.document.querySelector=function(s){{ return s==={up} ? {{}} : null; }};\n")
    for state, key in (("{sheet:1,n:3}", "sheet"), ("{fab:1}", "fab"), ("{esqSheet:1}", "esqSheet"), ("{bk:2}", "bk")):
        got = at(state, f"S.pure.LAYERS.{key}")
        assert got["back"] == 1 and got["replace"] == [], key
    for state, up in (("{sheet:1}", "null"), ("null", "S.pure.LAYERS.sheet"), ("{other:1}", "S.pure.LAYERS.sheet")):
        assert at(state, up)["replace"] == ["/watchdog/c/a/issues"], state


def test_other_origin_or_single_entry_replaces():
    """다른 출처에서 왔거나, 같은 출처여도 기록이 한 칸뿐이면 앞 화면이 없다."""
    assert _go(3, "https://other/x")["replace"] == ["/watchdog/c/a/issues"]
    assert _go(1, "https://h/watchdog/c/a/issues")["back"] == 0


def test_inside_note_over_shuts_the_sheet():
    """알림 판 안이면 판을 닫고 끝 — iframe 의 뒤로 가기는 밑의 보던 화면을 떠나게 한다."""
    extra = "window.parent = {esqNoteOver: {shut: function(w){ calls.shut++; return w === window; }}};\n"
    got = _go(3, "https://h/watchdog/c/a/issues", extra)
    assert got == {"back": 0, "replace": [], "prevented": 1, "shut": 1}
    # 판이 그 창을 모르면(false) 평소대로 간다
    extra = "window.parent = {esqNoteOver: {shut: function(){ calls.shut++; return false; }}};\n"
    assert _go(3, "https://h/watchdog/c/a/issues", extra)["back"] == 1


# ── 셸 번들 자리 ─────────────────────────────────────────────────────────────

def test_bundled_just_before_fresh():
    parts = ui.SHELL_JS_PARTS
    assert parts[-1] == ui.FRESH_JS and parts[-2] == ui.STAGEBACK_JS and parts[-3] == ui.FINDPRESS_JS      # 「검색」 칸의 두 단계 누름(#20619)
    assert parts[-4] == ui.PHONESLOT_JS and parts[-5] == ui.NAVVIEWS_JS and parts[-6] == ui.NAVPICK_JS and parts[-7] == ui.SECWIN_JS          # 고르개와 칸으로 보기 바꾸기(#20564), 폰 하단 끝 단추(#20544)는 조수 창 뒤다
    # 창 틀이 읽는 새 이슈 창 속 주소(#20485 판 2)가 창 틀 바로 앞에 끼고, 그 앞이 조수 누름 규칙이다
    assert parts[-8] == ui.NEWISSUE_URL_PART and parts[-9] == ui.SECRETARY_JS


def test_talk_back_uses_the_shared_part():
    """대화 면 「‹」 처리기는 맨 앞에서 공용 부품에 넘긴다(알림 판 검사도 `go` 가 한다)."""
    src = str(ui.SESSIONCHAT_JS)
    at = src.index("if (bar.back) bar.back.addEventListener('click', function(e){")
    head = src[at:at + 200]
    assert "if (win.wdStage) { win.wdStage.go(e, bar.back); return; }" in head


# ── 실릴 때 이름·주소 고치기(가짜 문서) ───────────────────────────────────────

_DOC = r"""
function El(attrs, bl){ this.a = attrs; this.bl = bl; }
El.prototype.getAttribute = function(k){ return k in this.a ? this.a[k] : null; };
El.prototype.setAttribute = function(k, v){ this.a[k] = String(v); };
El.prototype.querySelector = function(s){ return s === '.stg-bl' ? this.bl : null; };
var store = {}, seen = [];
/* 한 화면 싣기 — 창·문서는 새로, sessionStorage(store)는 이어진다. 서버가 그린 부모는 두 면 다 `/issues`·「이슈」 */
var wins = [];
function visit(v){
  if (v.via != null) {
    /* 넘기기(faceGo) — 넘기는 면(앞서 실린 창, bfcache 로 되살아난 창이면 그 옛 창)이 옮기기 직전 swap 을 적는다 */
    var cur = window; window = wins[v.via]; window.wdStage.swap('/watchdog/c/a' + v.path); window = cur;
  }
  var bl = {textContent: '이슈'};
  var body = new El({'data-stage': '2', 'data-parent': '/issues', 'data-stage-name': v.name});
  var shellBack = new El({href: '/watchdog/c/a/issues', 'aria-label': '뒤로 — 이슈'}, bl);
  var talkBack = new El({href: '/watchdog/c/a/issues', 'aria-label': '뒤로', title: '뒤로'}, null);
  window = {WD_BASE: '/watchdog/c/a'};
  window.sessionStorage = {getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, x){ store[k] = x; },
    removeItem: function(k){ delete store[k]; }};
  window.location = {origin: 'https://h', href: 'https://h/watchdog/c/a' + v.path + (v.hash || ''), hash: v.hash || '', replace: function(){}};
  window.history = {length: v.hlen, back: function(){}};
  window.document = {referrer: v.ref ? 'https://h/watchdog/c/a' + v.ref : '', title: 't', addEventListener: function(){},
    querySelector: function(s){ return s === '[data-stage]' ? body : s === 'a.stg-back .stg-bl' ? bl : null; },
    querySelectorAll: function(s){ return s === '[data-stage-back]' ? [shellBack, talkBack] : []; }};
  eval(SRC);
  wins.push(window);
  if (v.go) window.wdStage.go(null, {href: 'https://h/watchdog/c/a' + v.go});   /* 실린 뒤 뒤로 단추를 누른다 */
  seen.push({href: shellBack.a.href, talkHref: talkBack.a.href, label: bl.textContent, aria: shellBack.a['aria-label'],
             talkTitle: talkBack.a.title});
}
"""


def _visit(*steps):
    """화면을 차례로 싣는다 — 각 걸음 (경로, 조각, history.length, referrer 앱 경로 또는 "", 이 화면 이름[, 넘긴 걸음]).
    여섯째 값이 있으면 그 걸음(0부터)에 실린 창이 이 면으로 넘긴 것이다 — 옮기기 직전에 그 창이 `wdStage.swap` 을 적는다
    (bfcache 로 되살아난 면이면 앞선 옛 걸음을 준다). 걸음마다 단추 모습과 끝 store."""
    vs = [{"path": st[0], "hash": st[1], "hlen": st[2], "ref": st[3], "name": st[4], "via": st[5] if len(st) > 5 else None}
          for st in steps]
    js = ("var window;\nvar SRC = " + json.dumps(str(ui.STAGEBACK_JS)) + ";\n" + _DOC
          + "".join(f"visit({json.dumps(v, ensure_ascii=False)});\n" for v in vs)
          + "var st = {}; for (var k in store) st[k] = JSON.parse(store[k]);\nconsole.log(JSON.stringify({seen: seen, store: st}));")
    return _node(js)


INFO, TALK = "/issues/12", "/issues/12/talk"


def _restaged(first, *ats, shell=False):
    """한 화면을 싣고 `restage` 를 차례로 부른 뒤마다 단추 모습, 누르면 하는 일, 문서의 이름들을 읽는다. first 는 `_visit` 의 한 걸음."""
    v = {"path": first[0], "hash": "", "hlen": first[1], "ref": first[2], "name": first[3], "via": None}
    js = ("var window;\nvar SRC = " + json.dumps(str(ui.STAGEBACK_JS)) + ";\n" + _DOC + f"visit({json.dumps(v, ensure_ascii=False)});\n"
          + """var calls = [], out = [], S = window.wdStage, d = window.document, b = new El({'data-stage-name': '', 'data-stage-title': ''}), backs = d.querySelectorAll('[data-stage-back]');
El.prototype.hasAttribute = function(k){ return k in this.a; };
d.body = b;
window.history.back = function(){ calls.push('back'); };
window.location.replace = function(u){ calls.push('replace ' + u); };
window.wdBack = {leave: function(f){ calls.push('leave'); f(); }};
window.parent = SHELL ? {wdStage: {reread: function(w){ calls.push(w === window ? 'reread' : '?'); }}} : window;
ATS.forEach(function(at){ calls = []; S.restage(at); S.go(null, {href: backs[0].a.href}); out.push({label: backs[0].bl.textContent, href: backs[0].a.href, calls: calls, body: b.a}); b.a = Object.assign({}, b.a); });
console.log(JSON.stringify(out));""".replace("SHELL", json.dumps(shell)).replace("ATS", json.dumps(ats, ensure_ascii=False)))
    return _node(js)


def _around(iid, back=""):
    return {"name": f"#{iid} 둘레", "sub": f"제목 {iid}", "back": back, "parent": [f"/issues/{iid}", f"#{iid} 정보"]}


AROUND = "/issues/12/around"


def test_restage_names_the_step_inside_the_document_and_goes_there():
    """문서를 안 바꾸고 옮겨 다니는 화면(이슈 #20806) — 안에 물러설 칸이 있으면 그 이름이고 누르면 뜬 것을 닫고 한 칸 물러선다. 없으면 들어온 곳."""
    went, home = _restaged((AROUND, 3, INFO, "#12 둘레"), _around(20, "#12 둘레"), _around(12))
    assert (went["label"], went["calls"]) == ("#12 둘레", ["leave", "back"])
    assert (home["label"], home["calls"]) == ("#12 정보", ["back"])
    assert went["body"] == {"data-stage-name": "#20 둘레", "data-stage-title": "#20 둘레", "data-stage-sub": "제목 20", "data-stage-inner": "#12 둘레",
                            "data-stage-parent": '["/issues/20","#20 정보"]'}
    assert home["body"]["data-stage-inner"] == ""


def test_restage_after_direct_entry_follows_the_issue_on_screen():
    """바로 들어왔으면 부모는 지금 보는 이슈의 정보다 — 단추 이름과 가는 곳이 함께 바뀐다."""
    (got,) = _restaged((AROUND, 1, "", "#12 둘레"), _around(20))
    assert (got["label"], got["calls"]) == ("#20 정보", ["replace /watchdog/c/a/issues/20"])


def test_restage_tells_the_phone_shell_to_read_the_head_again():
    (got,) = _restaged((AROUND, 3, INFO, "#12 둘레"), _around(20, "#12 둘레"), shell=True)
    assert got["calls"][0] == "reread"


def test_an_issue_opened_from_a_moved_picture_names_that_picture():
    """이름 표에는 처음 연 번호만 있다 — 옮긴 가운데에서 연 이슈의 뒤로는 주소로 이름을 짓는다."""
    r = _visit((AROUND, "", 2, INFO, "#12 둘레"), ("/issues/20", "", 4, "/issues/20/around", "#20 정보"))
    assert r["seen"][1]["label"] == "#20 둘레" and "/issues/20/around" not in r["store"]["wd.stage.names"]


def test_load_direct_hash_entry_points_to_decisions_with_prefix():
    """바로 들어온 `/issues/12/talk#d40` — 두 단추 다 접두 단 결정 주소·이름으로. 이 화면 이름은 접두 뗀 열쇠로 적힌다."""
    r = _visit((TALK, "#d40", 1, "", "#12 대화"))
    (b,) = r["seen"]
    assert b["href"] == b["talkHref"] == "/watchdog/c/a/decisions"
    assert b["label"] == "결정" and b["aria"] == b["talkTitle"] == "뒤로 — 결정"
    assert r["store"]["wd.stage.names"] == {TALK: "#12 대화"}


def test_load_from_previous_screen_uses_its_remembered_name():
    """같은 출처 앞 화면(`/merge`)이 적어 둔 이름을 단다 — 주소는 그대로(누르면 history.back)."""
    r = _visit(("/merge", "", 2, "/issues", "머지 큐"), (INFO, "", 3, "/merge", "#12 정보"))
    b = r["seen"][1]
    assert b["href"] == "/watchdog/c/a/issues" and b["label"] == "머지 큐" and b["talkTitle"] == "뒤로 — 머지 큐"
    assert list(r["store"]["wd.stage.names"]) == ["/merge", INFO]


def test_load_direct_without_hash_keeps_server_parent():
    """바로 들어왔고 결정 조각도 없으면 서버가 그린 부모 그대로 — 대화 면 「‹」에도 그 이름이 선다."""
    b = _visit((TALK, "", 1, "", "#12 대화"))["seen"][0]
    assert b["href"] == b["talkHref"] == "/watchdog/c/a/issues" and b["label"] == "이슈" and b["aria"] == "뒤로 — 이슈"


# ── 면 넘기기(location.replace — referrer 는 형제 면, history.back 은 그 앞 화면) ─────────────

def test_group_and_sibling():
    got = _call("[P.group('/issues/12'), P.group('/issues/12/talk?x=1'), P.group('/issues/12/report/3'), P.group('/issues'),"
                " P.sibling('/issues/12/talk','/issues/12'), P.sibling('/issues/12','/issues/12/talk?x=1'),"
                " P.sibling('/issues/12','/issues/12'), P.sibling('/issues/12/talk','/issues/13'),"
                " P.sibling('/issues/12/talk','/merge'), P.sibling('/merge','/merge/3')]")
    assert got == ["/issues/12", "/issues/12", "", "", True, True, False, False, False, False]


def test_swipe_after_same_origin_entry_keeps_the_came_from_name():
    """`/merge` → 정보 면 → (넘기기) 대화 면 — 대화 면 referrer 는 정보 면이지만 history.back() 은 `/merge` 로 간다. 이름도 「머지 큐」.
    넘기는 면이 제 「들어온 곳」을 swap 으로 넘기고, 받은 면이 그것을 쓰고 지운다."""
    r = _visit(("/merge", "", 2, "/issues", "머지 큐"), (INFO, "", 3, "/merge", "#12 정보"), (TALK, "", 3, INFO, "#12 대화", 1),
               (INFO, "", 3, TALK, "#12 정보", 2))
    assert [b["label"] for b in r["seen"][1:]] == ["머지 큐", "머지 큐", "머지 큐"]
    assert r["seen"][2]["talkTitle"] == "뒤로 — 머지 큐" and r["seen"][2]["href"] == "/watchdog/c/a/issues"
    assert "wd.stage.swap" not in r["store"] and "wd.stage.came" not in r["store"]


def test_swipe_after_direct_decision_entry_keeps_decisions():
    """알림으로 `/issues/12#dec3` 에 바로 들어와 대화 면으로 넘김 — 조각은 사라져도 부모는 결정 그대로(replace 로 갈 곳)."""
    r = _visit((INFO, "#dec3", 1, "", "#12 정보"), (TALK, "", 1, INFO, "#12 대화", 0), (INFO, "", 1, TALK, "#12 정보", 1))
    for b in r["seen"]:
        assert b["href"] == b["talkHref"] == "/watchdog/c/a/decisions" and b["label"] == "결정"


def test_swipe_with_nothing_stored_keeps_the_server_name():
    """swap 없이 형제 면에서 왔다(다른 탭에서 연 면 등) — 앞 화면이 있으면(`history.length` 2) push 라 그 형제 면 「#12 정보」,
    바로 들어왔으면(1) 서버 값."""
    b = _visit((TALK, "", 2, INFO, "#12 대화"))["seen"][0]
    assert b["label"] == "#12 정보" and b["href"] == "/watchdog/c/a/issues" and b["talkTitle"] == "뒤로 — #12 정보"
    b = _visit((TALK, "", 1, INFO, "#12 대화"))["seen"][0]
    assert b["label"] == "이슈" and b["href"] == "/watchdog/c/a/issues" and b["talkTitle"] == "뒤로 — 이슈"


def test_came_via_table():
    """들어온 곳 판정 — 형제 면에서 왔고 swap 이 이 주소면 swap 의 것, swap 이 없거나 다른 주소면 앞 화면이 있을 때 push(형제 면),
    그 밖은 referrer(앞 화면이 있을 때만)와 제 조각."""
    got = _call("[P.cameVia('/issues/12/talk', '/issues/12', {to:'/issues/12/talk', ref:'/merge', hash:''}, 3, ''),"
                " P.cameVia('/issues/12/talk', '/issues/12', {to:'/issues/12/talk', ref:'', hash:'#dec3'}, 1, ''),"
                " P.cameVia('/issues/12/talk', '/issues/12', {to:'/issues/13/talk', ref:'/merge', hash:''}, 3, ''),"
                " P.cameVia('/issues/12/talk', '/issues/12', null, 2, ''),"
                " P.cameVia('/issues/12/talk', '/issues/12', null, 1, ''),"
                " P.cameVia('/issues/12/talk', '', null, 1, '#d40'),"
                " P.cameVia('/issues/12', '/merge?x=1', null, 3, '#info'),"
                " P.cameVia('/issues/12/talk', '/merge', {to:'/issues/12/talk', ref:'/x', hash:'#d1'}, 3, '')]")
    assert got == [{"ref": "/merge", "hash": ""}, {"ref": "", "hash": "#dec3"}, {"ref": "/issues/12", "hash": ""},
                   {"ref": "/issues/12", "hash": ""}, {"ref": "", "hash": ""}, {"ref": "", "hash": "#d40"},
                   {"ref": "/merge?x=1", "hash": "#info"}, {"ref": "/merge", "hash": ""}]


def test_push_via_face_chip_names_the_sibling_face():
    """`/merge` → 정보 면 → (면 칩·「대화로」 push) 대화 면 — history.back() 은 정보 면으로 가니 이름은 「#12 정보」."""
    r = _visit(("/merge", "", 2, "/issues", "머지 큐"), (INFO, "", 3, "/merge", "#12 정보"), (TALK, "", 4, INFO, "#12 대화"))
    b = r["seen"][2]
    assert b["label"] == "#12 정보" and b["talkTitle"] == "뒤로 — #12 정보" and b["href"] == "/watchdog/c/a/issues"


def test_swipe_after_face_push_names_the_face_below():
    """`/merge` → 정보 → (면 칩 push) 대화 → (넘기기) 정보 — 넘긴 정보 면의 뒤로는 push 앞의 정보 면이다(판 1 은 「머지 큐」로 어긋났다)."""
    r = _visit(("/merge", "", 2, "/issues", "머지 큐"), (INFO, "", 3, "/merge", "#12 정보"), (TALK, "", 4, INFO, "#12 대화"),
               (INFO, "", 4, TALK, "#12 정보", 2))
    b = r["seen"][3]
    assert b["label"] == "#12 정보" and b["talkTitle"] == "뒤로 — #12 정보" and b["href"] == "/watchdog/c/a/issues"


def test_swipe_from_bfcache_restored_info_keeps_its_ref():
    """`/merge` → 정보 → (push) 대화 → 뒤로(bfcache 로 되살아난 정보 — 다시 싣지 않는다) → (넘기기) 대화 — 되살아난 정보 면의
    들어온 곳은 첫 실림의 `/merge` 그대로라 넘긴 대화 면은 「머지 큐」(판 1 은 기록 길이가 늘어 「#12 정보」로 어긋났다)."""
    r = _visit(("/merge", "", 2, "/issues", "머지 큐"), (INFO, "", 3, "/merge", "#12 정보"), (TALK, "", 4, INFO, "#12 대화"),
               (TALK, "", 4, INFO, "#12 대화", 1))
    b = r["seen"][3]
    assert b["label"] == "머지 큐" and b["talkTitle"] == "뒤로 — 머지 큐" and b["href"] == "/watchdog/c/a/issues"


def test_push_after_back_names_the_face():
    """대화 → 뒤로(정보 면 다시 실림 — referrer 는 첫 실림의 `/merge`) → (push) 대화 — 판 1 은 다시 실린 정보 면이 적은 길이와
    같아 넘기기로 읽어 「머지 큐」였다. push 라 「#12 정보」."""
    r = _visit(("/merge", "", 2, "/issues", "머지 큐"), (INFO, "", 3, "/merge", "#12 정보"), (TALK, "", 4, INFO, "#12 대화"),
               (INFO, "", 4, "/merge", "#12 정보"), (TALK, "", 4, INFO, "#12 대화"))
    assert r["seen"][3]["label"] == "머지 큐"
    b = r["seen"][4]
    assert b["label"] == "#12 정보" and b["talkTitle"] == "뒤로 — #12 정보"


def test_swap_writer_records_where_this_face_came_from():
    """`wdStage.swap(href)` — 접두·조각을 뗀 갈 곳과 이 면의 들어온 곳(S.ref·S.hash)을 sessionStorage `wd.stage.swap` 에 적는다."""
    got = _run("var st = {};\nwindow.location = {origin: 'https://h', href: 'https://h/watchdog/c/a/issues/12#info', hash: '#info'};\n"
               "window.sessionStorage = {getItem: function(k){ return k in st ? st[k] : null; }, setItem: function(k, x){ st[k] = x; },"
               " removeItem: function(k){ delete st[k]; }};\n"
               "S.ref = '/merge'; S.hash = '#d40'; S.swap('/watchdog/c/a/issues/12/talk#x');\n"
               "console.log(st['wd.stage.swap']);", base="/watchdog/c/a")
    assert got == {"to": "/issues/12/talk", "ref": "/merge", "hash": "#d40"}


def test_push_after_direct_decision_entry_goes_back_to_the_face():
    """결정에서 바로 들어온 정보 면(기록 1칸)에서 push 로 대화 면 — 앞 화면이 생겼으니 결정 주소로 바꾸지 않고 형제 면 이름."""
    r = _visit((INFO, "#dec3", 1, "", "#12 정보"), (TALK, "", 2, INFO, "#12 대화"))
    b = r["seen"][1]
    assert b["label"] == "#12 정보" and b["href"] == b["talkHref"] == "/watchdog/c/a/issues"


def _info_go(ref, hlen, base="/watchdog/c/a"):
    """정보 면의 대화로 넘기기(`talkview.INFO_GO_JS`)를 가짜 창 위에서 돌린다 → (replace 한 주소들, 적힌 swap)."""
    import talkview
    src = talkview.INFO_GO_JS[len("<script>"):-len("</script>")]
    pre = (f"var window = {{WD_BASE: {json.dumps(base)}}}, st = {{}}, went = [];\n"
           "var sessionStorage = {getItem: function(k){ return k in st ? st[k] : null; }, setItem: function(k, x){ st[k] = x; }};\n"
           f"var location = {{hash: '', search: '', origin: 'https://h', pathname: {json.dumps(base + '/issues/12')},"
           " replace: function(u){ went.push(u); }};\n"
           f"var history = {{length: {int(hlen)}}};\n"
           "var performance = {getEntriesByType: function(){ return [{type: 'navigate'}]; }};\n"
           f"var document = {{referrer: {json.dumps(ref)}, querySelector: function(){{ return {{}}; }}}};\n")
    return _node(pre + src + "\nconsole.log(JSON.stringify([went, st['wd.stage.swap'] ? JSON.parse(st['wd.stage.swap']) : null]));")


def test_info_go_hands_its_entry_to_the_talk_face():
    """산 세션이 있어 정보 면이 대화 면으로 넘어간다(replace) — 넘기기 직전 정보 면의 들어온 곳을 swap 으로 넘긴다."""
    went, sw = _info_go("https://h/watchdog/c/a/merge?x=1", 3)
    assert went == ["/watchdog/c/a/issues/12/talk"]
    assert sw == {"to": "/issues/12/talk", "ref": "/merge?x=1", "hash": ""}
    assert _info_go("", 1)[1] == {"to": "/issues/12/talk", "ref": "", "hash": ""}                 # 바로 들어옴
    assert _info_go("https://h/watchdog/c/a/merge", 1)[1]["ref"] == ""                            # 기록 한 칸 — 앞 화면이 없다
    assert _info_go("https://other/x", 3)[1]["ref"] == ""                                         # 다른 출처
    assert _info_go("https://h/watchdog/c/a", 3)[1]["ref"] == "/"
    assert _info_go("https://h/merge", 3, base="")[1] == {"to": "/issues/12/talk", "ref": "/merge", "hash": ""}


def test_face_go_hands_the_swap_before_replacing():
    src = str(ui.SWIPE_JS)
    assert ("function faceGo(href){leave();try{if(window.wdStage&&wdStage.swap)wdStage.swap(href);}catch(x){}location.replace(href);}"
            in src)


# ── 다시 실린 면(새로 고침·뒤로 가기 — referrer 는 그대로인데 swap 은 지워졌다, 이슈 #20722) ─────────────

def _again(*steps, nav=True):
    """`_visit` 과 같은 걸음에 기록 칸 열쇠와 이동 꼴을 더한다 — 각 걸음 (칸, 이동 꼴, 경로, 조각, history.length, referrer, 이름[, 넘긴 걸음, 누른 뒤로 단추의 주소]).
    `nav` 가 거짓이면 Navigation API 가 없는 브라우저다. 걸음을 떠날 때 그 창의 `pagehide` 가 돈다."""
    js = ("var window;\nvar SRC = " + json.dumps(str(ui.STAGEBACK_JS)) + ";\n" + _DOC
          .replace("window = {WD_BASE: '/watchdog/c/a'};",
                   "if (window && window.hide) window.hide();\n  window = {WD_BASE: '/watchdog/c/a', addEventListener: function(k, f){ if (k === 'pagehide') this.hide = f; },"
                   " performance: {getEntriesByType: function(){ return [{type: v.type}]; }}};\n"
                   "  if (v.key) window.navigation = {currentEntry: {key: v.key}};"))
    for st in steps:
        v = {"key": st[0] if nav else None, "type": st[1], "path": st[2], "hash": st[3], "hlen": st[4], "ref": st[5], "name": st[6],
             "via": st[7] if len(st) > 7 else None, "go": st[8] if len(st) > 8 else None}
        js += f"visit({json.dumps(v, ensure_ascii=False)});\n"
    return [b["label"] for b in _node(js + "console.log(JSON.stringify(seen));")]


_IN = (("a", "navigate", "/merge", "", 2, "/issues", "머지 큐"), ("b", "navigate", INFO, "", 3, "/merge", "#12 정보"))


@pytest.mark.parametrize("nav", [True, False])
def test_reload_after_a_face_swap_keeps_the_name(nav):
    """`/merge` → 정보 → (넘기기) 대화 → 새로 고침 두 번 → (넘기기) 정보 → 새로 고침 — 실제 뒤로는 늘 `/merge` 다."""
    got = _again(*_IN, ("b", "navigate", TALK, "", 3, INFO, "#12 대화", 1), ("b", "reload", TALK, "", 3, INFO, "#12 대화"),
                 ("b", "reload", TALK, "", 3, INFO, "#12 대화"), ("b", "navigate", INFO, "", 3, TALK, "#12 정보", 4),
                 ("b", "reload", INFO, "", 3, TALK, "#12 정보"), nav=nav)
    assert got[1:] == ["머지 큐"] * 6


@pytest.mark.parametrize("nav", [True, False])
def test_reload_after_a_face_push_still_names_the_face(nav):
    """링크로 기록을 쌓고 온 대화 면은 새로 고쳐도 형제 면을 말한다."""
    assert _again(*_IN, ("c", "navigate", TALK, "", 4, INFO, "#12 대화"), ("c", "reload", TALK, "", 4, INFO, "#12 대화"),
                  nav=nav)[2:] == ["#12 정보"] * 2


def test_back_to_a_swapped_face_keeps_the_name():
    """넘긴 대화 면에서 다른 화면으로 갔다 뒤로 — 다시 실려도 `/merge`. 다른 칸에 쌓은 같은 대화 면은 제 칸의 것(정보 면)을 말한다."""
    got = _again(*_IN, ("b", "navigate", TALK, "", 3, INFO, "#12 대화", 1), ("c", "navigate", INFO, "", 4, TALK, "#12 정보"),
                 ("d", "navigate", TALK, "", 5, INFO, "#12 대화"), ("b", "back_forward", TALK, "", 5, INFO, "#12 대화"),
                 ("d", "back_forward", TALK, "", 5, INFO, "#12 대화"))
    assert got[2:] == ["머지 큐", "#12 대화", "#12 정보", "머지 큐", "#12 정보"]


def test_path_key_is_read_only_on_reload():
    """Navigation API 가 없으면 칸을 못 가린다 — 새로 고침이 아니면 적어 둔 것을 쓰지 않는다(push 로 온 대화 면이 「머지 큐」가 되면 안 된다)."""
    got = _again(*_IN, ("b", "navigate", TALK, "", 3, INFO, "#12 대화", 1), ("c", "navigate", "/merge", "", 4, TALK, "머지 큐"),
                 ("d", "navigate", INFO, "", 5, "/merge", "#12 정보"), ("e", "navigate", TALK, "", 6, INFO, "#12 대화"), nav=False)
    assert got[-1] == "#12 정보"


def test_reload_after_direct_decision_entry_keeps_decisions():
    """알림으로 바로 든 `#dec3` → 넘긴 대화 면을 새로 고쳐도 부모는 결정이다."""
    assert _again(("a", "navigate", INFO, "#dec3", 1, "", "#12 정보"), ("a", "navigate", TALK, "", 1, INFO, "#12 대화", 0),
                  ("a", "reload", TALK, "", 1, INFO, "#12 대화")) == ["결정"] * 3


def test_go_follows_the_named_place():
    """누름은 단추가 말한 곳(S.ref)을 따른다 — 바로 들어와 넘긴 면은 referrer 가 형제 면이고 앞으로 칸이 있어도 부모로 바꿔 간다."""
    ref = "https://h/watchdog/c/a/issues/12"
    assert _go(3, ref, "S.ref = '';\n") == {"back": 0, "replace": ["/watchdog/c/a/issues"], "prevented": 1, "shut": 0}
    assert _go(3, ref, "S.ref = '/merge';\n")["back"] == 1


# ── 부모로 바꿔 간 면(이슈 #20806) — referrer 는 바뀌어 없어진 화면이다 ─────────

# 그림을 주소로 바로 열고(밑에는 남의 기록 한 칸) 「‹ #12 정보」를 누른다
_PIC = ("a", "navigate", AROUND, "", 2, "", "#12 둘레", None, INFO)


@pytest.mark.parametrize("nav", [True, False])
def test_a_parent_reached_by_replace_is_as_if_entered_directly(nav):
    """바꿔 간 정보 면의 뒤로는 서버가 그린 부모다 — referrer 를 앞 화면으로 읽으면 history.back() 이 콘솔 밖으로 나간다. 새로 고쳐도 같다."""
    got = _again(_PIC, ("a", "navigate", INFO, "", 2, AROUND, "#12 정보"), ("a", "reload", INFO, "", 2, AROUND, "#12 정보"), nav=nav)
    assert got[1:] == ["이슈", "이슈"]


@pytest.mark.parametrize("nav", [True, False])
def test_the_hand_over_to_a_parent_does_not_outlive_the_next_page(nav):
    """바꿔 가기가 닿지 않았으면(망 끊김 등) 나중에 링크로 온 같은 정보 면은 제 앞 화면(그림)을 말한다 — 다른 화면이 먼저 실려도 그렇다."""
    assert _again(_PIC, ("b", "navigate", INFO, "", 3, AROUND, "#12 정보"), nav=nav)[-1] == "#12 둘레"
    assert _again(_PIC, ("c", "navigate", "/merge", "", 3, AROUND, "머지 큐"), ("d", "navigate", INFO, "", 2, AROUND, "#12 정보"),
                  nav=nav)[-1] == "#12 둘레"
