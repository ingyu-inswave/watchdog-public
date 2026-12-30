"""web/issuewin.js(이슈 #20445 판 1) — 이슈 창·따로 창·폰 넘김 자리. DOM 없는 판정은 `wdIssueWin.pure` 에 모았고 node 로 잰다
(`tests/test_secwin_js.py` 의 실행 꼴)."""
import json
import re

import pytest

import ui
from test_secwin_js import _DOM, _node


def _pure(expr):
    return _node(_DOM + ui.ISSUEWIN_JS + "\nvar P = window.wdIssueWin.pure;\nconsole.log(JSON.stringify(" + expr + "));")


SKIP = ("[{key:'bg-ab12',href:'/sessions/ab12/talk'},{key:'fold-3',href:''},{key:'kid-77',href:null},{key:'halt-x',href:'/merge'},"
        "{key:'issue-5',href:'/issues/5/talk'},{key:'bg-cd34',href:'/issues/5/report/1'}]")


ITEMS = ("[{key:'issue-1745',href:'/issues/1745/talk#s-ab'},{key:'issue-2481',href:'/issues/2481#info'},{key:'halt-x',href:'/merge'},"
         "{key:'issue-2481',href:'/issues/2481'},{key:'issue-2484',href:'/wd/issues/2484'},{key:'issue-9',href:'/issues/9/report/3'}]")


def test_order_face_step_label():
    r = _pure("(function(){var o=P.orderOf(" + ITEMS + ");return {o:o,"
              "f:[P.faceOf('/issues/2505/talk#s-d1'),P.faceOf('/issues/2481?x=1'),P.faceOf('/issues/9/report/3')],"
              "s:[P.stepOf(o,'1745',1),P.stepOf(o,'1745',-1),P.stepOf(o,'2484',1),P.stepOf(o,'777',1,'2481')],"
              "l:[P.label(o,'2481'),P.label(o,'777')]};})()")
    assert r["o"] == [{"iid": "1745", "key": "issue-1745"}, {"iid": "2481", "key": "issue-2481"}, {"iid": "2484", "key": "issue-2484"}]
    assert r["f"] == [{"iid": "2505", "face": "talk"}, {"iid": "2481", "face": "info"}, None]
    assert r["s"] == [{"iid": "2481", "edge": False}, {"iid": None, "edge": True}, {"iid": None, "edge": True},
                      {"iid": "2484", "edge": False}]                     # 목록 밖에서는 마지막에 본 목록 이슈부터 잇는다
    assert r["l"] == ["목록 2 / 3", "목록 밖"]


def test_picture_is_a_face_of_the_window():
    """이슈 둘레(이슈 #20806)는 이슈 창 안에 서는 셋째 면이다 — 맨 위 창으로 넘기지 않고, 주소(`#iw=`)에 적혀 새로 읽어도 돌아온다.
    다음 이슈로 넘길 때와 목록에서 다른 이슈를 열 때는 그림이 아니라 정보 면이다(`carry`)."""
    r = _pure("{f: [P.faceOf('/issues/9/around#c=1,2,1&t=5'), P.faceOf('/wd/issues/9/around?wdiw=1'), P.faceOf('/issues/9/around.json')],"
              " u: [P.paneUrl('/wd', '9', 'around'), P.outside('https://wd.test/issues/9/around?wdiw=1#t=5')],"
              " h: [P.hashOf('9', 'around'), P.readHash('#iw=9/around'), P.readHash('#iw=9/report')],"
              " c: [P.carry('around'), P.carry('talk'), P.carry('info')]}")
    assert r["f"] == [{"iid": "9", "face": "around"}, {"iid": "9", "face": "around"}, None]
    assert r["u"] == ["/wd/issues/9/around?wdiw=1", None]
    assert r["h"] == ["#iw=9/around", {"iid": "9", "face": "around"}, None]
    assert r["c"] == ["info", "talk", "info"]


def test_trail_of_the_frame_is_kept_for_a_reload():
    """그림은 한 문서가 가운데를 옮기고 이슈 화면은 제 것만 보인다. 뒤로 갔다가 새로 가면 앞쪽은 잊고, 놓친 칸이 있으면 되살리지 않는다.
    첫 칸에 서면 적기는 거기서 새로 시작한다."""
    r = _pure("{d: ['/issues/9/around?wdiw=1#t=5', '/issues/8/around', '/issues/9?wdiw=1#info', '/issues/9/talk', '/merge'].map(P.docOf),"
              " t: [P.trailPut([], 0, 'a'), P.trailPut(['a', 'b', 'c'], 1, 'x'), P.trailPut(['a'], 1, 'b'), P.trailPut(['a'], 2, 'c'), P.trailPut(['a'], -1, 'c'), P.trailPut(null, 0, 'a')]}")
    assert r["d"] == ["around", "around", "9/info", "9/talk", ""]
    assert r["t"] == [["a"], ["a", "x"], ["a", "b"], None, None, ["a"]]


def test_order_skips_rows_without_issue_link():
    # 행 열쇠는 issue- 말고도 bg-·kid-·halt-·fold- 가 있다(web/keys.js panelRow, web/flow.js:377) — /issues/<n> 주 링크가 없는 행은 건너뛴다
    assert _pure("P.orderOf(" + SKIP + ")") == [{"iid": "5", "key": "issue-5"}]


def test_order_takes_the_seat_of_the_line_that_was_opened():
    """같은 이슈가 끝남 줄과 접이에 두 번 서면(이슈 #20762) 차례의 자리는 연 줄이다 — 이웃이 보던 묶음 안의 이웃이 된다. 연 줄을 모르면 먼저 선 자리다."""
    rows = "[{key:'issue-9',href:'/issues/9'},{key:'issue-5',href:'/issues/5'},{key:'pins-9',href:'/issues/9/talk'},{key:'issue-7',href:'/issues/7'}]"
    r = _pure(f"[P.orderOf({rows}),P.orderOf({rows},'pins-9'),P.orderOf({rows},'issue-5'),P.orderOf({rows},'없음')]")
    assert [[x["key"] for x in o] for o in r] == [["issue-9", "issue-5", "issue-7"], ["issue-5", "pins-9", "issue-7"],
                                                  ["issue-9", "issue-5", "issue-7"], ["issue-9", "issue-5", "issue-7"]]


def test_pane_fit_values():
    # 레일(--rail)은 1180px 부터만 선다(web/shell.css:1989-1994) — 1180~1279 216, 1280 240, 1600 252, 그 밑 마우스 창은 0
    r = _pure("[P.paneFit(1280,56,320),P.paneFit(1440,240,320),P.paneFit(1920,252,400),P.paneFit(1280,240,0),"
              "P.paneFit(1180,216,0),P.paneFit(1100,0,0),P.paneFit(390,0,0)]")
    assert [(x["w"], x["fold"], x["cover"]) for x in r] == [(584, False, False), (560, False, False), (948, False, False),
                                                           (720, False, False), (644, False, False), (780, False, False),
                                                           (390, False, True)]


def test_drafts_ask_hash_url_fetch_bar():
    r = _pure("(function(){var o=P.orderOf(" + ITEMS + ");return {"
              "d:[P.draftAdd(['1:info','2:talk','3:talk','4:info','5:info'],'6:talk'),P.draftAdd(['1:info','2:talk'],'1:info')],"
              "c:[P.chip(['2505:talk','20436:talk','2510:talk']),P.chip([])],a:P.askText(['2505:talk','20436:talk']),"
              "h:[P.hashOf('2481','talk'),P.readHash('#iw=2481/talk'),P.readHash('#sel=issue-1')],"
              "u:[P.paneUrl('/wd','2481','info'),P.paneUrl('','2505','talk')],"
              "n:[P.nextToFetch(o,'1745',1,{},1000),P.nextToFetch(o,'1745',1,{'2481':0},1000),"
              "P.nextToFetch(o,'1745',1,{'2481':0},61000),P.nextToFetch(o,'2484',1,{},0)],"
              "b:[P.barOf({list:'/issues?q=x',order:o},'2481'),P.barOf(null,'2481'),P.barOf({list:'/issues',order:o},'5')]};})()")
    assert r["d"] == [{"list": ["1:info", "2:talk", "3:talk", "4:info", "5:info", "6:talk"], "ask": "1:info"},
                      {"list": ["2:talk", "1:info"], "ask": None}]
    assert r["c"] == ["쓰던 글 #2505 외 2", ""]
    assert r["a"] == {"title": "쓰던 글이 있는 이슈가 2건 있다", "body": "다른 화면으로 가면 #2505, #20436 에 쓰던 글이 사라진다."}
    assert r["h"] == ["#iw=2481/talk", {"iid": "2481", "face": "talk"}, None]
    assert r["u"] == ["/wd/issues/2481?wdiw=1#info", "/issues/2505/talk?wdiw=1"]
    assert r["n"] == ["2481", None, "2481", None]
    assert r["b"] == [{"list": "/issues?q=x", "n": 2, "of": 3, "prev": "1745", "next": "2484"},
                      {"list": "/issues", "n": 0, "of": 0, "prev": None, "next": None},
                      {"list": "/issues", "n": 0, "of": 0, "prev": None, "next": None}]


def test_post_answer_face():
    # POST 답 문서 주소는 이슈 화면이 아니다 — 이슈는 주소에서, 면은 보낸 화면에서 읽는다
    r = _node(_DOM + ui.ISSUEWIN_JS + "\nvar P = window.wdIssueWin.pure;\nconsole.log(JSON.stringify("
              "[P.postFace('/issues/3/session?wdiw=1','https://h/issues/3/talk?wdiw=1'),P.postFace('/issues/3/session','https://h/issues/4/talk'),"
              "P.postFace('/wd/issues/3/session',''),P.postFace('/merge','https://h/issues/3')]));")
    assert r == [{"iid": "3", "face": "talk"}, {"iid": "3", "face": "info"}, {"iid": "3", "face": "info"}, None]


def test_secwin_fit_with_reserved_body():
    r = _node(_DOM + ui.SECWIN_JS + "\nvar P = window.wdSecWin.pure;\nconsole.log(JSON.stringify("
              "[P.fit(1280,240,400,{minBody:880}),P.fit(1440,240,400,{minBody:880})]));")
    assert r == [{"w": 320, "fold": True, "narrow": False}, {"w": 320, "fold": False, "narrow": False}]


def test_own_asset_not_shell_bundle():
    # 셸 번들에 넣으면 폰·사외 길 모든 화면 바이트가 바뀐다(ui.py 2790 주석) — 따로 등록한 자산이다
    assert ui.ISSUEWIN_JS not in ui.SHELL_JS_PARTS and ui.ISSUEWIN_CSS not in ui.SHELL_CSS
    tags = ui.issuewin_tags()
    assert ui.addr(ui.ISSUEWIN_JS_URL) in tags and ui.addr(ui.ISSUEWIN_CSS_URL) in tags and " defer" in tags


def _src():
    return ui.ISSUEWIN_JS


def test_pane_is_not_a_blocking_dialog():
    # 이슈 창은 막는 창이 아니다(작업 4) — 목록과 조수 창을 그대로 쓴다
    s = _src()
    assert "showModal" not in s and "inert" not in s and "<dialog" not in s
    assert "'iw-pane'" in s


def test_history_push_once_rest_replace():
    # 열 때 기록 한 칸, 넘기기와 면 바꾸기는 바꿔 쓴다 — 뒤로 가기 한 번이면 창이 닫힌다(설계 「닫기와 복원」). 나머지 하나(w.)는 새로 고친 판에
    # 지나온 칸을 다시 쌓는 자리다(이슈 #20806)
    s = _src()
    assert s.count("history.pushState") - s.count("w.history.pushState") == 1 and s.count("w.history.pushState") == 1
    assert "history.replaceState" in s and "history.back()" in s


def test_intercept_conditions_in_source():
    # 가로채기는 detail 0 인 목록 주 링크와 동작 판 data-pl 누름뿐, 칸 문서·폰 판정에서는 비킨다
    s = _src()
    assert "e.detail === 0" in s and "a[data-nav-main]" in s and "a[data-pl=talk]" in s and "a[data-pl=info]" in s
    assert "classList.contains('slot')" in s and "(max-width:1179px) and (pointer:coarse)" in s
    assert "data-open-in" in s


def test_motion_from_feel_only():
    # 움직임 시간은 web/feel.js esqFeel.K 에서만 읽는다 — 숫자를 박지 않는다
    s = _src()
    assert "esqFeel" in s and "K.leave" in s and "160" not in s
    assert "160" not in ui.ISSUEWIN_CSS


def test_frame_never_adds_history_and_blank_on_close():
    # iframe 은 기록 칸을 쌓지 않게 location.replace 로 옮기고, 닫으면 about:blank(닫힌 판은 열람을 적지 않는다)
    s = _src()
    assert "contentWindow.location.replace(" in s and "about:blank" in s


def test_no_function_is_declared_twice():
    # 같은 이름의 함수 선언 둘은 문법 오류 없이 뒤엣것이 이긴다 — 폰 몫을 더하다 이슈 창 여는 함수를 덮은 적이 있다(이슈 #20651)
    names = re.findall(r"^  function (\w+)\(", _src(), re.M)
    assert len(names) == len(set(names)), sorted({n for n in names if names.count(n) > 1})


def test_api_surface_keeps_pure():
    r = _pure("Object.keys(window.wdIssueWin).sort()")
    assert r == ["close", "dirty", "focusPane", "follow", "fromSec", "inWindow", "isOpen", "leave", "next", "open", "prev", "pure", "step"]
    assert _pure("[window.wdIssueWin.dirty()]") == [False]
    assert _pure("[window.wdIssueWin.isOpen(), window.wdIssueWin.step(1)]") == [False, False]


# ── 작업 5 — 쓰던 글·미리 받기·판 안 링크 ──────────────────────────────────────────────────────

def test_prefetch_only_secure_info_one():
    # 미리 받기는 안전한 주소에서만(머리 없는 fetch 는 열람을 적는다, next_action.human_get) 정보 면 한 건만 받는다
    s = _src()
    seg = s[s.index("function prefetch"):]
    seg = seg[:seg.index("\n  }\n") + 4]
    assert "isSecureContext" in s[s.index("function fetchSoon"):s.index("function prefetch")]
    assert "P.paneUrl(base(), iid, 'info')" in seg and "'talk'" not in seg
    assert "credentials: 'same-origin'" in seg and "AbortController" in seg and "r.text()" in seg
    assert "nextToFetch(S.order, S.iid, S.dir, S.got, Date.now(), S.last)" in seg


def test_dirty_skips_talk_box_and_no_beforeunload():
    # 대화 글 칸 초안은 talk:draft:<이슈> 에 남으니 묻지 않는다. 새로 고침·탭 닫기는 판 1 도 묻지 않는다
    s = _src()
    assert "#sessionchat textarea" in s and "wdFresh" in s and "beforeunload" not in s
    assert "쓰던 글이 있다" in s and "에 쓰던 글이 사라진다." in s and "글을 버리고 " in s


# panel.js 를 node 가짜 창에서 돈다 — `search` 는 문서 주소의 쿼리. 링크 누름·폼 제출은 document capture 처리기를 바로 부른다
def _panel(search, expr, base="", path="/issues/5"):
    js = ("var L = {}, made = [];\n"
          "var location = {href: 'https://wd.test" + path + "' + " + repr(search) + " + '#info', origin: 'https://wd.test', pathname: '" + path + "',"
          " search: " + repr(search) + ", hash: '#info'};\n"
          "var WL = {}, calls = [];\n"
          "location.replace = function(u){ calls.push(['replace', u]); }; location.assign = function(u){ calls.push(['assign', u]); };\n"
          "var host = {isOpen: function(){ return true; }, close: function(h){ calls.push(['close', h]); }, leave: function(u){ calls.push(['leave', u]); }};\n"
          "var window = {WD_BASE: " + repr(base) + ", parent: {wdIssueWin: host}, addEventListener: function(k, f){ (WL[k] = WL[k] || []).push(f); }};\n"
          "var document = {addEventListener: function(k, f){ (L[k] = L[k] || []).push(f); },"
          " createElement: function(){ var i = {}; made.push(i); return i; }};\n"
          "function form(method, action){ var A = {method: method, action: action}, kids = [];"
          " return {tagName: 'FORM', kids: kids, getAttribute: function(k){ return k in A ? A[k] : null; }, setAttribute: function(k, v){ A[k] = v; },"
          " querySelector: function(){ return null; }, appendChild: function(x){ kids.push(x); }}; }\n"
          "function link(h, cls, tgt){ var A = {href: h}; var a = {target: tgt || '', getAttribute: function(k){ return A[k] || null; }, setAttribute: function(k, v){ A[k] = v; },"
          " matches: function(q){ return !!cls && q.indexOf(cls) >= 0; }}; a.closest = function(){ return a; }; return a; }\n"
          + ui.PANEL_JS +
          "\nfunction click(h){ var a = link(h); L.click[0]({target: a}); return a.getAttribute('href'); }\n"
          "function press(h, cls, tgt){ var a = link(h, cls, tgt), ev = {target: a, defaultPrevented: false, button: 0,"
          " preventDefault: function(){ ev.defaultPrevented = true; }}; L.click[0](ev); (WL.click || []).forEach(function(f){ f(ev); });"
          " return ev.defaultPrevented; }\n"
          "function submit(m, act){ var f = form(m, act); L.submit[0]({target: f}); return {action: f.getAttribute('action'),"
          " kids: f.kids.map(function(x){ return x.name + '=' + x.value; })}; }\n"
          "var R = " + expr + ";\nsetTimeout(function(){ console.log(JSON.stringify(R)); }, 5);")
    return _node(js)


def test_panel_off_in_marker_doc():
    # 표지 문서(`?wdiw=1`) — 이슈 경로는 표지를 이어 같은 틀에서, 그 밖은 표지 없이 바깥으로. chrome=0 은 어디에도 안 붙는다
    r = _panel("?wdiw=1", "[window.__off('/issues/7'), window.__off('/issues/7/talk#s-1'), window.__off('/merge'),"
                          " window.__off('/merge?wdiw=1'), window.__off('/issues/7/report/3'), window.__off('https://x.test/issues/7')]")
    assert r == ["/issues/7?wdiw=1", "/issues/7/talk?wdiw=1#s-1", "/merge", "/merge", "/issues/7/report/3", "https://x.test/issues/7"]
    assert _panel("?wdiw=1", "[window.__off('/wd/issues/7'), window.__off('/wd/merge')]", base="/wd") == ["/wd/issues/7?wdiw=1", "/wd/merge"]


def test_panel_links_and_forms_in_marker_doc():
    # 네 길(링크 누름·GET 폼·POST 폼 action·__off) 어디서도 chrome=0 을 싣지 않는다. POST 는 302 착지가 표지를 잇게 늘 표지를 단다
    r = _panel("?wdiw=1", "{l: [click('/issues/8'), click('/merge'), click('#s-1')], g: submit('get', '/issues/5'),"
                          " p: [submit('post', '/issues/5/state'), submit('post', null)]}")
    assert r["l"] == ["/issues/8?wdiw=1", "/merge", "#s-1"]
    assert r["g"] == {"action": "/issues/5", "kids": ["wdiw=1"]}
    assert [x["action"] for x in r["p"]] == ["/issues/5/state?wdiw=1", "/issues/5?wdiw=1"]
    assert "chrome" not in str(r)


def test_panel_off_chrome0_doc_unchanged():
    # 대조군 — 표지 없는 `chrome=0` 문서(따로 창·알림 판)는 지금처럼 chrome=0 을 잇는다
    r = _panel("?chrome=0", "{o: [window.__off('/issues/7'), window.__off('/merge')], l: click('/merge'), g: submit('get', '/x'),"
                            " p: submit('post', '/issues/5/state')}")
    assert r == {"o": ["/issues/7?chrome=0", "/merge?chrome=0"], "l": "/merge?chrome=0", "g": {"action": "/x", "kids": ["chrome=0"]},
                 "p": {"action": "/issues/5/state?chrome=0", "kids": []}}


def test_panel_in_pane_links_replace_or_hand_to_parent():
    # 판 안(부모에 열린 wdIssueWin) — 이슈 경로·조각 링크는 location.replace(기록 칸 없음), 바깥은 부모 leave, tk-win 은 새 창 두고 판 닫기
    r = _panel("?wdiw=1", "{p: [press('/issues/8'), press('#s-2'), press('/merge'), press('/issues/5/talk', 'tk-win', 'wd-talk-5')],"
                          " c: calls}")
    assert r["p"] == [True, True, True, False]
    assert r["c"] == [["replace", "/issues/8?wdiw=1"], ["replace", "#s-2"], ["leave", "/merge"], ["close", "win"]]
    # 그림(이슈 #20806)과 이슈 사이만 칸을 쌓는다 — 뒤로 한 번이 방금 보던 그림이나 이슈다
    r = _panel("?wdiw=1", "{p: [press('/issues/5/around'), press('/issues/8/talk')], c: calls}")
    assert r == {"p": [True, True], "c": [["assign", "/issues/5/around?wdiw=1"], ["replace", "/issues/8/talk?wdiw=1"]]}
    r = _panel("?wdiw=1", "{p: [press('/issues/8'), press('/merge')], c: calls}", path="/issues/5/around")
    assert r == {"p": [True, True], "c": [["assign", "/issues/8?wdiw=1"], ["leave", "/merge"]]}
    # 표지 없는 chrome=0 문서는 bubble 처리기를 달지 않는다 — 지금처럼 기본 이동
    assert _panel("?chrome=0", "{p: press('/merge'), c: calls}") == {"p": False, "c": []}


def test_outside_and_draft_at_pure():
    r = _pure("{o: [P.outside('https://wd.test/issues/7?wdiw=1#info'), P.outside('https://wd.test/wd/issues/7/talk?wdiw=1'),"
              " P.outside('https://wd.test/merge?wdiw=1'), P.outside('https://wd.test/search?q=a&wdiw=1#r'),"
              " P.outside('https://wd.test/issues/7/report/3?wdiw=1'), P.outside('about:blank')],"
              " d: [P.draftAt(null), P.draftAt(''), P.draftAt(JSON.stringify({t: ' ', at: 5})), P.draftAt(JSON.stringify({t: 'x', at: 5})),"
              " P.draftAt(JSON.stringify({t: '', at: 7, f: [{id: 1}]})), P.draftAt('123'), P.draftAt('맨 글'), P.draftAt('  ')]}")
    assert r["o"] == [None, None, "/merge", "/search?q=a#r", "/issues/7/report/3", None]
    assert r["d"] == [None, None, None, 5, 7, 0, 0, None]


def test_landed_hands_outside_doc_to_top_and_backout_waits_for_refetch():
    # 판 안 스크립트 이동(__off)·GET 폼·이슈 밖 POST 착지가 판에 다른 화면을 세우면 맨 위 창으로 넘긴다. × 의 뒤로 걷기는 판 문서가
    # 앞 문서를 다시 받는 동안 끊지 않게 FAIL_MS 까지 기다린다 — 1초에 끊으면 주소가 #iw= 에 남는다
    s = _src()
    land = s[s.index("function landed"):s.index("function away")]
    assert "P.outside(href)" in land and "away(out)" in land
    assert "W.top.location.assign(out)" in s
    back = s[s.index("function backOut"):s.index("function rewind")]
    assert "history.back()" in back and "FAIL_MS)" in back and "1000" not in back


def test_marker_key_pure():
    # 표지 문서의 키 한 번 — Esc 만 단축키 끔·g 대기에도 받고(뜻 판정은 takeEsc), j·k·← 는 키 층이 사는 문서의 맨 키만
    base = "{ch: '', key: '', hk: true}"
    r = _pure("(function(){var m=function(o){return P.markerKey(Object.assign(" + base + ", o));};"
              "return {j: m({ch: 'j', key: 'j'}), k: m({ch: 'k', key: 'k'}), left: m({key: 'ArrowLeft'}), esc: m({key: 'Escape'}),"
              " escOff: m({key: 'Escape', hk: false}), escG: m({key: 'Escape', hkg: true}),"
              " jOff: m({ch: 'j', hk: false}), leftOff: m({key: 'ArrowLeft', hk: false}),"
              " jEdit: m({ch: 'j', edit: true}), leftEdit: m({key: 'ArrowLeft', edit: true}), jG: m({ch: 'j', hkg: true}),"
              " jTaken: m({ch: 'j', prevented: true}), leftTaken: m({key: 'ArrowLeft', prevented: true}),"
              " jCtrl: m({ch: 'j', ctrl: true}), jShift: m({ch: 'j', shift: true}), jRep: m({ch: 'j', repeat: true}),"
              " jModal: m({ch: 'j', modal: true}), escCtrl: m({key: 'Escape', ctrl: true}), escModal: m({key: 'Escape', modal: true}), escIme: m({key: 'Escape', composing: true}),"
              " leftRadio: m({key: 'ArrowLeft', radio: true}), jRadio: m({ch: 'j', key: 'j', radio: true}), escRadio: m({key: 'Escape', radio: true}),"
              " x: m({ch: 'x', key: 'x'}), none: P.markerKey(null)};})()")
    assert r == {"j": "next", "k": "prev", "left": "close", "esc": "esc", "escOff": "esc", "escG": "esc",
                 "jOff": None, "leftOff": None, "jEdit": None, "leftEdit": None, "jG": None, "jTaken": None, "leftTaken": None,
                 "escModal": None, "jCtrl": None, "jShift": None, "jRep": None, "jModal": None, "escCtrl": None, "escIme": None, "x": None, "none": None,
                 "leftRadio": None, "jRadio": "next", "escRadio": "esc"}


def _marker(search, hk=True, parent_open=True, expr="calls"):
    # 표지 문서(`?wdiw=1`)의 키 처리기를 가짜 창에 달아 눌러 본다. 부모는 열린 이슈 창 대역, 키 바탕(`_kb0`)은 글자·Esc 만 흉내 낸다
    js = ("var calls = [], WL = {}, cls = [];\n"
          "var host = {isOpen: function(){ return " + ("true" if parent_open else "false") + "; },"
          " step: function(d){ calls.push(['step', d]); }, close: function(h){ calls.push(['close', h]); }};\n"
          "var location = {href: 'https://wd.test/issues/5' + " + repr(search) + ", origin: 'https://wd.test', pathname: '/issues/5',"
          " search: " + repr(search) + ", hash: ''};\n"
          "var body = {classList: {contains: function(c){ return c === 'iwin'; }}};\n"
          "var document = {body: body, documentElement: {classList: {add: function(c){ cls.push(c); }, contains: function(){ return false; }},"
          " style: {getPropertyValue: function(){ return ''; }}}, readyState: 'complete', addEventListener: function(){},"
          " querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }};\n"
          "var window = {" + ("_hk: 1, " if hk else "") + "parent: host, addEventListener: function(k, f){ (WL[k] = WL[k] || []).push(f); },"
          " _kb0: {ch: function(e){ return e.ch || ''; }, isEdit: function(t){ return !!(t && t.edit); },"
          " takeEsc: function(e){ if(e.key !== 'Escape' || e.defaultPrevented) return false; e.defaultPrevented = true; return true; }}};\n"
          "window.parent = {wdIssueWin: host};\n"
          + ui.ISSUEWIN_JS +
          "\nfunction press(o){ var ev = Object.assign({defaultPrevented: false, target: {}}, o); ev.preventDefault = function(){ ev.defaultPrevented = true; };"
          " (WL.keydown || []).forEach(function(f){ f(ev); }); return ev.defaultPrevented; }\n"
          "var R = " + expr + ";\nconsole.log(JSON.stringify(R));")
    return _node(js)


def test_marker_doc_keys_go_to_parent_window():
    # 표지 문서: html.iw-doc 을 달고(주소 wdiw=1), j·k 는 부모 이슈 창 step 으로, Esc 는 takeEsc 를 거쳐 close('esc'), ← 는 close('key')
    r = _marker("?wdiw=1", expr="(function(){var p=[press({ch:'j',key:'j'}),press({ch:'k',key:'k'}),press({key:'ArrowLeft'}),press({key:'Escape'}),"
                                "press({ch:'j',key:'j',target:{edit:true}}),press({key:'ArrowLeft',target:{edit:true}}),"
                                "press({key:'Escape',defaultPrevented:true}),press({ch:'x',key:'x'})];return {cls:cls,p:p,c:calls};})()")
    assert r["cls"] == ["iw-doc"]
    assert r["p"] == [True, True, True, True, False, False, True, False]            # 글 칸 안 j·← 는 지나 보낸다, 앞이 먹은 Esc 는 비킨다
    assert r["c"] == [["step", 1], ["step", -1], ["close", "key"], ["close", "esc"]]
    # 라디오 위 ← 는 라디오 묶음의 것이다(이슈 #20794) — 창을 닫지 않고 키도 먹지 않는다. j·Esc 는 라디오 위에서도 제 일을 한다
    r = _marker("?wdiw=1", expr="(function(){var t={type:'radio'};var p=[press({key:'ArrowLeft',target:t}),press({ch:'j',key:'j',target:t}),"
                                "press({key:'Escape',target:t})];return {p:p,c:calls};})()")
    assert r == {"p": [False, True, True], "c": [["step", 1], ["close", "esc"]]}
    # 단축키를 끈 문서는 Esc 만 받는다
    r = _marker("?wdiw=1", hk=False, expr="(function(){var p=[press({ch:'j',key:'j'}),press({key:'ArrowLeft'}),press({key:'Escape'})];return {p:p,c:calls};})()")
    assert r == {"p": [False, False, True], "c": [["close", "esc"]]}
    # 부모 창이 닫혀 있으면(이슈 창 없음) 아무것도 안 한다 — 표지 없는 문서는 클래스도 처리기도 없다
    assert _marker("?wdiw=1", parent_open=False, expr="(function(){return {p: press({ch:'j',key:'j'}), c: calls};})()") == {"p": False, "c": []}
    assert _marker("", expr="(function(){return {cls: cls, n: (WL.keydown || []).length};})()") == {"cls": [], "n": 0}


def test_keys_layer_hands_issue_window_keys_over():
    # 목록 문서 j·k 는 창이 열렸으면 step, 표지 문서에서는 건너뛴다. 목록 행 ← 는 열린 창을 닫고 표지 문서의 talkBack 은 거짓이다
    k = ui.KEYS_JS
    layer = k[k.index("case 'j':case 'k':"):k.index("case 'x':")]
    assert "classList.contains('iw-doc'))break;" in layer and "iw.step(c==='j'?1:-1)" in layer and "move(c==='j'?1:-1)" in layer
    assert layer.index("iw-doc") < layer.index("iw.step") < layer.index("move(")
    across = k[k.index("function across("):k.index("function across(") + 700]
    assert "k==='ArrowLeft'" in across and "iw.close('key')" in across and across.index("iw.close('key')") < across.index("k!=='ArrowRight'")
    tb = k[k.index("function talkBack(){"):]
    assert tb.index("iw-doc") < tb.index("var root=") and "return false" in tb[:tb.index("var root=")]


def _listdoc(expr, dialog=False):
    # 목록 문서(표지 없음)의 키 처리기를 가짜 창에 달아 눌러 본다 — 이슈 창이 열렸는지는 공개 API `isOpen` 을 시험이 바꿔 정한다(판 DOM 은 짓지 않는다)
    js = ("var calls = [], WL = {}, openNow = false;\n"
          "var location = {href: 'https://wd.test/issues', origin: 'https://wd.test', pathname: '/issues', search: '', hash: ''};\n"
          "var root = {classList: {add: function(){}, remove: function(){}, contains: function(){ return false; }},"
          " style: {getPropertyValue: function(){ return ''; }}};\n"
          "var body = {classList: {contains: function(){ return false; }}};\n"
          "var document = {body: body, documentElement: root, readyState: 'complete', addEventListener: function(){},"
          " querySelector: function(q){ return " + ("{}" if dialog else "null") + "; }, querySelectorAll: function(){ return []; }};\n"
          "var window = {addEventListener: function(k, f){ (WL[k] = WL[k] || []).push(f); }, matchMedia: function(){ return {matches: false}; },"
          " sessionStorage: {getItem: function(){ return null; }}, history: {}, innerHeight: 800,"
          " _kb0: {takeEsc: function(e){ if(e.key !== 'Escape' || e.defaultPrevented) return false; e.defaultPrevented = true; return true; }}};\n"
          + ui.ISSUEWIN_JS +
          "\nwindow.wdIssueWin.isOpen = function(){ return openNow; };"
          " window.wdIssueWin.close = function(h){ calls.push(['close', h]); };\n"
          "function press(o){ var ev = Object.assign({defaultPrevented: false}, o); ev.preventDefault = function(){ ev.defaultPrevented = true; };"
          " (WL.keydown || []).forEach(function(f){ f(ev); }); return ev.defaultPrevented; }\n"
          "var R = " + expr + ";\nconsole.log(JSON.stringify(R));")
    return _node(js)


def test_list_doc_esc_closes_open_pane_only_when_nothing_nearer_took_it():
    # 창이 열린 목록 문서: Esc 가 앞 층에 안 먹혔을 때만 close('esc'). 닫혀 있거나 대화 상자가 떠 있거나 이미 먹힌 Esc·수정자·반복·다른 키는 아무 일 없다
    r = _listdoc("(function(){var out = {n: (WL.keydown || []).length};"
                 "openNow = true; out.open = press({key: 'Escape'});"
                 " press({key: 'Escape', defaultPrevented: true}); press({key: 'Escape', ctrlKey: true}); press({key: 'Escape', repeat: true});"
                 " press({key: 'Escape', isComposing: true}); press({key: 'j'});"
                 "openNow = false; press({key: 'Escape'}); out.calls = calls; return out;})()")
    assert r == {"n": 1, "open": True, "calls": [["close", "esc"]]}
    assert _listdoc("(function(){ openNow = true; press({key: 'Escape'}); return calls; })()", dialog=True) == []


def test_esc_after_leaving_sec_compose_moves_focus_into_pane_instead_of_closing():
    # 조수 창 글 칸에서 Esc 로 나온 뒤(secwin.blurOut 이 fromSec 을 부른다) 다음 Esc 한 번은 초점만 이슈 창으로 — 닫지 않는다. 그다음 Esc 는 닫는다.
    # 그 사이 다른 키·누름이 있었으면 보통대로 닫는다. 표시가 없으면 지금처럼 닫는다
    r = _listdoc("(function(){ var w = window.wdIssueWin; w.focusPane = function(){ calls.push(['focus']); }; openNow = true;"
                 " w.fromSec(); press({key: 'Escape'}); press({key: 'Escape'});"
                 " w.fromSec(); press({key: 'x'}); press({key: 'Escape'});"
                 " press({key: 'Escape', defaultPrevented: true});"
                 " return calls; })()")
    assert r == [["focus"], ["close", "esc"], ["close", "esc"]]
    s = _src()
    close = s[s.index("function close(how)"):s.index("function leave(")]
    assert "S.back = false" in close
    # 표시는 글 칸 Esc 길(escOut)에서만 단다 — 닫을 때 떨어지는 blurOut 은 표시를 달지 않는다
    sw = ui.SECWIN_JS
    assert "iw.fromSec()" in sw[sw.index("function escOut"):sw.index("function blurOut")] and "fromSec" not in sw[sw.index("function blurOut"):sw.index("function follow")]
    sc = ui.SESSIONCHAT_JS
    assert "w.escOut()" in sc[sc.index("if (secwin && ta && ta.addEventListener)"):]


def test_sec_return_mark_is_cleared_by_pointerdown_blur_and_other_keys():
    # 표시가 선 뒤 이 문서의 누름·창 초점 잃음(판·조수 창 iframe 안으로 들어갔다)·Esc 아닌 키가 있으면 다음 Esc 는 보통대로 창을 닫는다
    for clear in ("pointerdown", "blur"):
        r = _listdoc("(function(){ var w = window.wdIssueWin; w.focusPane = function(){ calls.push(['focus']); }; openNow = true;"
                     " w.fromSec(); (WL['" + clear + "'] || []).forEach(function(f){ f({}); }); press({key: 'Escape'});"
                     " return {n: (WL['" + clear + "'] || []).length, calls: calls}; })()")
        assert r["n"] >= 1 and r["calls"] == [["close", "esc"]], clear          # 수는 안 본다 — 목록 굴림을 보는 처리기(`onRoll`)도 누름을 듣는다


def test_ask_band_takes_esc_and_left_before_the_pane_closes():
    # 쓰던 글 묻는 줄이 떠 있으면 Esc·← 는 줄만 걷는다(돌아가기). × 단추·뒤로 가기 등 다른 닫기는 그대로 묻는다
    r = _pure("{a: [P.askFirst('esc', true), P.askFirst('key', true), P.askFirst('x', true), P.askFirst('pop', true), P.askFirst('phone', true)],"
              " b: [P.askFirst('esc', false), P.askFirst('key', null), P.askFirst('esc', undefined)]}")
    assert r == {"a": [True, True, False, False, False], "b": [False, False, False]}
    s = _src()
    close = s[s.index("function close(how)"):s.index("function leave(")]
    assert "P.askFirst(how" in close and "keep()" in close                  # close 가 그 판정을 쓰고 묻는 줄을 걷는다(pop·x 갈래는 아래 그대로)



def test_keys_layer_left_close_is_wired_after_arrow():
    # 행이 아닌 곳의 ← 는 arrow 가 거짓일 때만 paneLeft 가 닫는다 — 부품·행 메뉴·표지 문서를 거르는 막이를 지닌다(공백에 기대지 않고 이름으로만 본다)
    k = ui.KEYS_JS
    pl = k[k.index("function paneLeft"):k.index("function talkBack")]
    assert all(x in pl for x in ("iw-doc", "ARROW_OWN", "TB_OWN", "rowmenu[open]", "close('key')"))
    use = k[k.index("if(arrow(e.key))"):]
    assert "paneLeft()" in use[:use.index("return;")]


# ── 작업 7 — 따로 창 ──────────────────────────────────────────────────────────────────────

def test_window_branch_source_net():
    # 따로 창 갈래: 창 이름 'wd-iw' 하나, 넘기기는 location.replace, opener 는 try 안에서만 읽는다. wdPopout.open 은 부르지 않는다(같은 화면
    # 판정이 해시를 안 봐 다른 이슈를 같은 화면으로 본다)
    s = _src()
    assert "WIN_NAME = 'wd-iw'" in s and "W.open('', WIN_NAME, winFeatures())" in s
    assert "wdPopout.open(" not in s and "pop.features()" in s
    hop = s[s.index("function hop("):s.index("function tall(")]
    assert "location.replace(P.paneUrl(base(), iid, face))" in hop
    assert s.count("W.opener") == 1 and "window.opener" not in s
    tell = s[s.index("function tellOpener("):s.index("function remember(")]
    assert tell.index("try {") < tell.index("W.opener") < tell.index("catch (e)")
    assert "o.location.origin === location.origin" in tell and "!o.closed" in tell


_STUB = r"""
var FOC = [], INS = [];
function Stub(tag){
  var kids = {}, attrs = {}, cl = {};
  var e = {tagName: tag, textContent: '', title: '', hidden: /ask/.test(tag), offsetHeight: 48, L: {}, firstChild: null,
    style: {setProperty: function(k, v){ e.style[k] = v; }, getPropertyValue: function(k){ return e.style[k] || ''; }, removeProperty: function(){}},
    classList: {add: function(c){ cl[c] = 1; }, remove: function(c){ delete cl[c]; }, contains: function(c){ return !!cl[c]; }, toggle: function(){}},
    setAttribute: function(k, v){ attrs[k] = String(v); }, getAttribute: function(k){ return k in attrs ? attrs[k] : null; },
    removeAttribute: function(k){ delete attrs[k]; }, querySelector: function(q){ return kids[q] || (kids[q] = Stub(q)); },
    querySelectorAll: function(){ return []; }, appendChild: function(){}, contains: function(){ return false; },
    addEventListener: function(k, f){ (e.L[k] = e.L[k] || []).push(f); }, focus: function(){ FOC.push(tag); },
    insertBefore: function(n){ INS.push(n); }, getBoundingClientRect: function(){ return {top: 10, bottom: 40}; }};
  return e;
}
function Store(o){ return {getItem: function(k){ return k in o ? o[k] : null; }, setItem: function(k, v){ o[k] = String(v); }}; }
"""


def _solo(path, expr, opener="good", ls=None, ss=None, top=True, dirty=False):
    # 따로 창 안 문서(최상위·`?wdiw=1`)를 가짜 창에서 띄운다. `ls` 는 목록이 적은 차례(`wd.iw.win`), `ss` 는 그 창의 탭 저장소
    op = {"good": "{closed: false, location: {origin: 'https://wd.test'}, wdIssueWin: {follow: function(i){ FOLLOW.push(i); }}}",
          "cross": "{closed: false, get location(){ throw new Error('cross-origin'); }, wdIssueWin: {follow: function(i){ FOLLOW.push(i); }}}",
          "closed": "{closed: true, location: {origin: 'https://wd.test'}, wdIssueWin: {follow: function(i){ FOLLOW.push(i); }}}",
          "none": "null"}[opener]
    path, _, hash = path.partition("#")
    js = (_STUB + "var WL = {}, REPL = [], FOLLOW = [], CLOSED = 0;\n"
          "var LS = " + json.dumps(ls or {}) + ", SS = " + json.dumps(ss or {}) + ";\n"
          "var location = {href: 'https://wd.test' + " + json.dumps(path + ("#" + hash if hash else "")) + ", origin: 'https://wd.test',"
          " pathname: " + json.dumps(path.split("?")[0]) + ", search: " + json.dumps("?" + path.split("?")[1]) + ", hash: " + json.dumps("#" + hash if hash else "") + ","
          " replace: function(u){ REPL.push(u); }};\n"
          "var body = Stub('body'); body.classList.add('nochrome'); body.classList.add('iwin');\n"
          "var INPUT = {dirty: " + ("true" if dirty else "false") + ", closest: function(){ return null; }, matches: function(){ return false; },"
          " focus: function(){ FOC.push('input'); }};\n"
          "var document = {body: body, documentElement: Stub('html'), readyState: 'complete', addEventListener: function(){}, title: '이슈 #12',"
          " createElement: Stub, querySelector: function(){ return null; },"
          " querySelectorAll: function(q){ return q === 'input, textarea, select' ? [INPUT] : []; }};\n"
          "var window = {_hk: 1, addEventListener: function(k, f){ (WL[k] = WL[k] || []).push(f); }, matchMedia: function(){ return {matches: false}; },"
          " localStorage: Store(LS), sessionStorage: Store(SS), isSecureContext: false, close: function(){ CLOSED++; }, opener: " + op + ","
          " wdFresh: {pure: {dirty: function(el){ return !!el.dirty; }}},"
          " _kb0: {ch: function(e){ return e.ch || ''; }, isEdit: function(){ return false; },"
          " takeEsc: function(e){ if(e.key !== 'Escape' || e.defaultPrevented) return false; e.defaultPrevented = true; return true; }}};\n"
          "window.document = document; window.top = " + ("window" if top else "{}") + "; window.parent = " + ("window" if top else "window.top") + ";\n"
          + ui.ISSUEWIN_JS +
          "\nvar HEAD = INS[0];\n"
          "function press(o){ var ev = Object.assign({defaultPrevented: false, target: {}}, o); ev.preventDefault = function(){ ev.defaultPrevented = true; };"
          " (WL.keydown || []).forEach(function(f){ f(ev); }); return ev.defaultPrevented; }\n"
          "function tap(k){ HEAD.L.click.forEach(function(f){ f({target: {closest: function(){ return {getAttribute: function(){ return k; }}; }}}); }); }\n"
          "var R = " + expr + ";\nconsole.log(JSON.stringify(R));")
    return _node(js)


_ORDER = {"wd.iw.win": json.dumps({"list": "/issues", "order": [{"iid": "11", "key": "issue-11"}, {"iid": "12", "key": "issue-12"},
                                                                 {"iid": "13", "key": "issue-13"}], "at": 1})}


def test_window_doc_draws_head_and_steps_with_replace():
    # 최상위 표지 문서: 맨 위에 머리 줄(차례는 wd.iw.win), j·k 는 location.replace 로 면을 이어 넘기고 opener 목록 행을 따라 옮긴다
    r = _solo("/issues/12/talk?wdiw=1", "(function(){var p = [press({ch: 'j', key: 'j'}), press({ch: 'k', key: 'k'})];"
              " return {n: INS.length, cls: HEAD.className, lab: HEAD.querySelector('.iw-n').textContent, id: HEAD.querySelector('.iw-id').textContent,"
              " title: document.title, win: window.wdIssueWin.inWindow(), open: window.wdIssueWin.isOpen(), p: p, repl: REPL, follow: FOLLOW,"
              " ss: JSON.parse(SS['wd.iw.solo']), hh: document.documentElement.style['--iw-hh']};})()", ls=_ORDER)
    assert r["n"] == 1 and r["cls"] == "iw-whead" and r["lab"] == "목록 2 / 3" and r["id"] == "#12"
    assert r["title"] == "이슈 #12"                                   # 문서 제목은 이슈 화면 제 것
    assert r["win"] is True and r["open"] is True and r["p"] == [True, True]
    assert r["repl"] == ["/issues/13/talk?wdiw=1", "/issues/11/talk?wdiw=1"]     # 대화 면을 잇는다
    assert r["follow"] == ["12", "13", "11"]                          # 뜰 때 한 번, 넘길 때마다
    assert r["ss"] == {"last": "11", "dir": -1} and r["hh"] == "48px"
    # 정보 면은 #info 를 단다. 목록 밖 이슈는 그 창이 마지막에 본 목록 이슈부터 잇는다
    r = _solo("/issues/99?wdiw=1#info", "(function(){press({ch: 'j', key: 'j'}); return {lab: HEAD.querySelector('.iw-n').textContent, repl: REPL};})()",
              ls=_ORDER, ss={"wd.iw.solo": json.dumps({"last": "12", "dir": 1})})
    assert r == {"lab": "목록 밖", "repl": ["/issues/13?wdiw=1#info"]}


def test_window_doc_close_and_opener_fallbacks():
    # Esc·× 는 창째 닫고(목록 행 표시를 걷게 opener 에 빈 값), opener 가 없거나 닫혔거나 다른 출처면 건너뛴다 — 넘기기는 그대로
    r = _solo("/issues/12?wdiw=1#info", "(function(){press({key: 'Escape'}); tap('close'); return {c: CLOSED, f: FOLLOW};})()", ls=_ORDER)
    assert r == {"c": 2, "f": ["12", "", ""]}
    for op in ("cross", "closed", "none"):
        r = _solo("/issues/12?wdiw=1#info", "(function(){press({ch: 'j', key: 'j'}); return {r: REPL, f: FOLLOW};})()", opener=op, ls=_ORDER)
        assert r == {"r": ["/issues/13?wdiw=1#info"], "f": []}, op
    # 끝에서는 넘기지 않는다. 차례가 없으면(막힌 저장소) 「목록 밖」이고 넘기기도 없다
    assert _solo("/issues/13?wdiw=1#info", "(function(){press({ch: 'j', key: 'j'}); return REPL;})()", ls=_ORDER) == []
    assert _solo("/issues/12?wdiw=1#info", "(function(){press({ch: 'j', key: 'j'}); return [HEAD.querySelector('.iw-n').textContent, REPL];})()") == ["목록 밖", []]


def test_window_doc_asks_before_losing_typed_text():
    # 쓰던 글이 있으면 닫기·넘기기 앞에 판과 같은 글로 묻는다 — 「글을 버리고 닫기」를 눌러야 닫힌다. 묻는 동안 Esc 는 줄만 걷는다
    r = _solo("/issues/12?wdiw=1#info", "(function(){var A = HEAD.querySelector('.iw-ask'), out = {};"
              " tap('close'); out.ask1 = [A.hidden, CLOSED, A.querySelector('[data-iw=drop]').textContent, A.querySelector('.iw-ab').textContent];"
              " press({key: 'Escape'}); out.esc = [A.hidden, CLOSED];"
              " press({ch: 'j', key: 'j'}); out.step = [A.hidden, REPL.length, A.querySelector('[data-iw=drop]').textContent];"
              " tap('drop'); out.drop = [A.hidden, REPL]; tap('close'); tap('drop'); out.closed = CLOSED; return out;})()", ls=_ORDER, dirty=True)
    assert r["ask1"] == [False, 0, "글을 버리고 닫기", "닫으면 #12 에 쓰던 글이 사라진다."]
    assert r["esc"] == [True, 0]
    assert r["step"] == [False, 0, "글을 버리고 넘기기"]
    assert r["drop"] == [True, ["/issues/13?wdiw=1#info"]]
    assert r["closed"] == 1


def test_marker_doc_in_pane_draws_no_window_head():
    # 판 안(최상위가 아님) 표지 문서와 이슈 화면 밖 표지 문서에는 따로 창 머리가 없다
    assert _solo("/issues/12?wdiw=1#info", "[INS.length, window.wdIssueWin.inWindow()]", ls=_ORDER, top=False) == [0, False]
    assert _solo("/inbox?wdiw=1", "[INS.length, window.wdIssueWin.inWindow()]", ls=_ORDER) == [0, False]


def _listwin(expr, mode="window", blocked=False, existing=None):
    # 목록 문서(설정 따로 창)의 누름을 가짜 창에서 — 행 셋(11·12·13), 주 링크 합성 누름(detail 0). `existing` 은 그 이름 창이 이미 든 문서
    neww = ("null" if blocked else
            "{location: {href: 'about:blank', replace: function(u){ NEWW.to = u; }}, focus: function(){ NEWW.f++; }, f: 0}" if existing is None else
            "{location: {href: " + json.dumps(existing) + ", replace: function(u){ NEWW.to = u; }}, focus: function(){ NEWW.f++; }, f: 0,"
            " wdIssueWin: {inWindow: function(){ return true; }, open: function(i, f){ NEWW.api = [i, f]; }}}")
    js = (_STUB + "var WL = {}, OPENS = [], LS = {}, SS = {};\n"
          "var NEWW = " + neww + ";\n"
          "var location = {href: 'https://wd.test/issues', origin: 'https://wd.test', pathname: '/issues', search: '', hash: ''};\n"
          "function Row(n){ var r = Stub('row'); r.setAttribute('data-key', 'issue-' + n);"
          " r.matches = function(){ return false; }; var a = {getAttribute: function(){ return '/issues/' + n; }};"
          " r.querySelector = function(){ return a; }; return r; }\n"
          "var ROWS = [Row(11), Row(12), Row(13)];\n"
          "var LIST = Stub('list'); LIST.setAttribute('data-open-in', " + json.dumps(mode) + "); LIST.contains = function(){ return true; };"
          " LIST.querySelector = function(q){ return ROWS[+(/issue-(\\d+)/.exec(q) || [0, 11])[1] - 11] || null; };\n"
          "var document = {body: Stub('body'), documentElement: Stub('html'), readyState: 'complete', addEventListener: function(){}, title: '이슈',"
          " createElement: Stub, querySelector: function(q){ return q === '[data-pane=list]' ? LIST : null; }, querySelectorAll: function(){ return []; }};\n"
          "var window = {addEventListener: function(k, f){ (WL[k] = WL[k] || []).push(f); }, matchMedia: function(){ return {matches: false}; },"
          " localStorage: Store(LS), sessionStorage: Store(SS), innerHeight: 800, history: {},"
          " wdPopout: {features: function(){ return 'popup,width=1280,height=900'; }},"
          " open: function(u, n, f){ OPENS.push([u, n, f]); return NEWW; },"
          " _kb0: {rows: function(){ return ROWS.map(function(r){ return {row: r}; }); }}};\n"
          "window.top = window;\n"
          + ui.ISSUEWIN_JS +
          "\nfunction click(href){ var A = {target: '', getAttribute: function(){ return href; }, matches: function(q){ return q === 'a[data-nav-main]'; },"
          " closest: function(){ return null; }};"
          " var ev = {detail: 0, button: 0, defaultPrevented: false, target: {closest: function(q){ return q === 'a[href]' ? A : null; }}};"
          " ev.preventDefault = function(){ ev.defaultPrevented = true; }; (WL.click || []).forEach(function(f){ f(ev); }); return ev.defaultPrevented; }\n"
          "var R = " + expr + ";\nconsole.log(JSON.stringify(R));")
    return _node(js)


def test_list_doc_opens_one_named_window():
    # 따로 창: 차례를 기기 저장소에 적고 이름 'wd-iw' 창 하나를 「따로 창 크기」로 잡아 이슈를 싣고 앞으로 가져온다. 목록 행 표시를 단다
    r = _listwin("(function(){var p = click('/issues/12'); return {p: p, opens: OPENS, to: NEWW.to, f: NEWW.f, ls: JSON.parse(LS['wd.iw.win']),"
                 " cur: ROWS[1].classList.contains('iw-cur'), open: window.wdIssueWin.isOpen(), ss: SS};})()")
    assert r["p"] is True and r["opens"] == [["", "wd-iw", "popup,width=1280,height=900"]]
    assert r["to"] == "https://wd.test/issues/12?wdiw=1#info" and r["f"] == 1
    assert r["ls"]["list"] == "/issues" and [o["iid"] for o in r["ls"]["order"]] == ["11", "12", "13"] and r["ls"]["at"] > 0
    assert r["cur"] is True and r["open"] is False and r["ss"] == {}     # 이슈 창은 열리지 않고 탭 저장소(wd.iw.order)도 안 쓴다
    # 이미 이슈를 든 창이면 그 창 제 open 에 맡긴다(쓰던 글을 그 창이 묻고 location.replace 로 옮긴다)
    r = _listwin("(function(){click('/issues/13'); return {to: NEWW.to || null, api: NEWW.api, f: NEWW.f, cur: ROWS[2].classList.contains('iw-cur')};})()",
                 existing="https://wd.test/issues/12?wdiw=1#info")
    assert r == {"to": None, "api": ["13", "info"], "f": 1, "cur": False}   # 행 표시는 그 창이 실제로 옮겨 갈 때 그 창이 옮긴다


def test_list_doc_window_blocked_falls_back_to_page_and_page_mode_untouched():
    # 막혔으면(null) 누름을 막지 않는다 — 링크 기본 동작(화면째). 「화면째」는 창을 잡지도 저장소에 쓰지도 않는다
    assert _listwin("(function(){return [click('/issues/12'), OPENS.length];})()", blocked=True) == [False, 1]
    assert _listwin("(function(){return [click('/issues/12'), OPENS.length, Object.keys(LS).length];})()", mode="page") == [False, 0, 0]



# ── 폰 넘김 자리(작업 8, 자리는 이슈 #20651) ──

def test_phone_step_source_net():
    # 아이콘 둘과 이름표, 폰 판정 글, 넘기기는 location.replace. 폰 차례 적기는 capture 단계 click 처리기이고 그 갈래에 preventDefault 가 없다
    s = _src()
    bar = s[s.index("/* ── 폰 넘김 자리(작업 8"):s.index("W.wdIssueWin = {")]
    for t in ("'이전 이슈'", "'다음 이슈'", "'arrow_upward'", "'arrow_downward'", "location.replace(", "phone()", "data-stage-step"):
        assert t in bar, t
    assert "(max-width:1179px) and (pointer:coarse)" in s
    assert "W.addEventListener('click', onPhoneClick, true)" in s and "W.addEventListener('pointerup', onPhoneUp, true)" in s
    rec = s[s.index("function onPhoneClick("):s.index("function onPhoneUp(")]
    up = s[s.index("function onPhoneUp("):s.index("function bar(")]
    assert "preventDefault" not in rec and "preventDefault" not in up and "stopPropagation" not in rec + up
    assert "a[data-nav-main]" in rec and ".sheet.sdet" in rec and "[data-swipe-go]" in up
    # 바닥 줄과 그 높이를 더하던 규칙은 어느 자산에도 남지 않는다 — 누름 도중 줄이 돌아와 「보내기」가 빗나가던 일(이슈 #20635)도 그 줄의 것이었다
    for css in (ui.ISSUEWIN_CSS, ui.ASKCARD_CSS, ui.SHELL_CSS, ui.STAGE_CSS, s):
        assert not re.search(r"iw-barred|iw-kb|iw-bar\b", css)
    assert "@media (max-width:1179px) and (pointer:coarse)" in ui.ISSUEWIN_CSS


def _phonelist(expr, mode="pane", search="", ss=None):
    # 폰 목록 문서 — 행 셋(11·12·13). 누름은 진짜 탭(detail 1). `sheet` 이면 길게 누르기 시트 안 링크, `swipe` 는 밀어 가기 행의 손 떼기
    js = (_STUB + "var WL = {}, OPENS = [], LS = {}, SS = " + json.dumps(ss or {}) + ";\n"
          "var location = {href: 'https://wd.test/issues" + search + "', origin: 'https://wd.test', pathname: '/issues', search: " + json.dumps(search) + ", hash: ''};\n"
          "function Row(n){ var r = Stub('row'); r.setAttribute('data-key', 'issue-' + n);"
          " r.matches = function(){ return false; }; var a = {getAttribute: function(){ return '/issues/' + n; }};"
          " r.querySelector = function(){ return a; }; return r; }\n"
          "var ROWS = [Row(11), Row(12), Row(13)];\n"
          "var LIST = Stub('list'); LIST.setAttribute('data-open-in', " + json.dumps(mode) + ");"
          " LIST.contains = function(x){ return !x || !x.out; };\n"
          "var SSTORE = Store(SS); SSTORE.removeItem = function(k){ delete SS[k]; };\n"
          "var document = {body: Stub('body'), documentElement: Stub('html'), readyState: 'complete', addEventListener: function(){}, title: '이슈',"
          " createElement: Stub, querySelector: function(q){ return q === '[data-pane=list]' ? LIST : null; }, querySelectorAll: function(){ return []; }};\n"
          "var window = {addEventListener: function(k, f){ (WL[k] = WL[k] || []).push(f); }, matchMedia: function(){ return {matches: true}; },"
          " localStorage: Store(LS), sessionStorage: SSTORE, innerHeight: 800, history: {},"
          " open: function(u, n, f){ OPENS.push([u, n, f]); return null; },"
          " _kb0: {rows: function(){ return ROWS.map(function(r){ return {row: r}; }); }}};\n"
          "window.top = window;\n"
          + ui.ISSUEWIN_JS +
          "\nfunction click(href, where){ var A = {target: '', out: where === 'sheet', getAttribute: function(){ return href; },"
          " matches: function(q){ return where !== 'sheet' && q === 'a[data-nav-main]'; },"
          " closest: function(q){ return where === 'sheet' && q === '.sheet.sdet' ? {} : null; }};"
          " var ev = {detail: 1, button: 0, defaultPrevented: false, target: {closest: function(q){ return q === 'a[href]' ? A : null; }}};"
          " ev.preventDefault = function(){ ev.defaultPrevented = true; }; (WL.click || []).forEach(function(f){ f(ev); }); return ev.defaultPrevented; }\n"
          "function lift(swipe){ var R0 = {}; (WL.pointerup || []).forEach(function(f){ f({target: {closest: function(q){ return swipe && q === '[data-swipe-go]' ? R0 : null; }}}); }); }\n"
          "function order(){ var s = SS['wd.iw.order']; return s ? JSON.parse(s) : null; }\n"
          "var R = " + expr + ";\nconsole.log(JSON.stringify(R));")
    return _node(js)


def test_phone_list_records_order_without_taking_the_press():
    # 폰 목록(이슈 창·따로 창): 진짜 탭으로 주 링크를 누르면 차례만 적고 누름은 그대로 링크 몫이다 — 창도 판도 열지 않는다
    for mode in ("pane", "window"):
        r = _phonelist("(function(){var p = click('/issues/12'); var o = order();"
                       " return {p: p, opens: OPENS.length, open: window.wdIssueWin.isOpen(), list: o.list, ids: o.order.map(function(x){ return x.iid; }), ls: LS};})()",
                       mode=mode)
        assert r == {"p": False, "opens": 0, "open": False, "list": "/issues", "ids": ["11", "12", "13"], "ls": {}}, mode
    # 길게 누르기 시트 안 이슈 링크, 밀어 가기 행의 손 떼기도 적는다. 이슈 밖 링크·밀기 아닌 손 떼기는 안 적는다
    assert _phonelist("(function(){click('/issues/13', 'sheet'); return order().order.length;})()") == 3
    assert _phonelist("(function(){lift(true); return order().order.length;})()") == 3
    assert _phonelist("(function(){click('/inbox'); lift(false); return order();})()") is None
    # 목록에서 새로 열면 앞서 넘긴 표시는 지운다(이슈 #20658) — 이슈로 안 가는 누름은 그대로 둔다
    assert _phonelist("(click('/inbox'), [SS['wd.iw.hop'], (click('/issues/12'), 'wd.iw.hop' in SS)])", ss={"wd.iw.hop": "11>12"}) == ["11>12", False]
    # 단계 칸 문서의 목록 주소는 칸 표지를 뗀다 — 넘긴 뒤 머리 뒤로 단추가 그 주소로 간다
    assert _phonelist("order() || (click('/issues/12'), order().list)", search="?wdstage=1&q=x") == "/issues?q=x"


_PHONE_ORDER = {"wd.iw.order": json.dumps({"list": "/issues?q=x", "order": [{"iid": "11", "key": "issue-11"}, {"iid": "12", "key": "issue-12"},
                                                                          {"iid": "13", "key": "issue-13"}], "at": 1})}


def _phonedoc(path, expr, ss=None, dirty=False, phone=True, body_cls=(), referrer="", came=None):
    # `came` 은 stageback 이 세우는 들어온 곳(`wdStage.ref`)
    # 폰 이슈 화면 문서(표지 없음) — 몸 끝에 붙는 묻는 줄을 `APP` 에, 머리(`HOST`)에 붙는 넘김 자리를 `STEP` 에 모은다. `HQ` 는 그 머리를 고른 선택자다
    path, _, hash = path.partition("#")
    js = (_STUB + "var WL = {}, DL = {}, REPL = [], ASSIGN = [], APP = [];\n"
          "var SS = " + json.dumps(ss or {}) + ";\n"
          "var location = {href: 'https://wd.test' + " + json.dumps(path + ("#" + hash if hash else "")) + ", origin: 'https://wd.test',"
          " pathname: " + json.dumps(path.split("?")[0]) + ", search: '', hash: " + json.dumps("#" + hash if hash else "") + ","
          " replace: function(u){ REPL.push(u); }, assign: function(u){ ASSIGN.push(u); }};\n"
          "var STEP = [], HQ = [], HOST = Stub('host'); HOST.appendChild = function(n){ STEP.push(n); };\n"
          "var body = Stub('body'); body.appendChild = function(n){ APP.push(n); };"
          + "".join("body.classList.add(%s);" % json.dumps(c) for c in body_cls) + "\n"
          "var INPUT = {dirty: " + ("true" if dirty else "false") + ", closest: function(){ return null; }, matches: function(){ return false; },"
          " focus: function(){ FOC.push('input'); }};\n"
          "var BACK = Stub('back'); BACK.setAttribute('href', '/issues'); BACK.setAttribute('aria-label', '뒤로 — #12 정보');"
          " BACK.querySelector('.stg-bl').textContent = '#12 정보';\n"
          "var document = {body: body, documentElement: Stub('html'), readyState: 'complete', addEventListener: function(k, f){ (DL[k] = DL[k] || []).push(f); },"
          " title: '이슈 #12', referrer: " + json.dumps(referrer) + ", createElement: Stub, querySelector: function(q){ if (!/faces|[.]hd/.test(q)) return null; HQ.push(q); return HOST; },"
          " querySelectorAll: function(q){ return q === 'input, textarea, select' ? [INPUT] : q === '[data-stage-back]' ? [BACK] : []; }};\n"
          "var window = {addEventListener: function(k, f){ (WL[k] = WL[k] || []).push(f); }, matchMedia: function(){ return {matches: " + ("true" if phone else "false") + "}; },"
          " localStorage: Store({}), sessionStorage: Store(SS), isSecureContext: true, fetch: function(){ throw new Error('no prefetch on phone'); },"
          " wdFresh: {pure: {dirty: function(el){ return !!el.dirty; }}}};\n"
          "window.document = document; window.top = window; window.parent = window;\n"
          + ("" if came is None else "window.wdStage = {ref: %s};\n" % json.dumps(came))
          + ui.ISSUEWIN_JS +
          "\nvar DOCK = APP[0], H = STEP[0] ? STEP[0].innerHTML : '';\n"
          "function tap(k){ (STEP[0] && (k === 'prev' || k === 'next') ? STEP[0] : DOCK).L.click.forEach(function(f){"
          " f({target: {closest: function(){ return {getAttribute: function(){ return k; }}; }}}); }); }\n"
          "var R = " + expr + ";\nconsole.log(JSON.stringify(R));")
    return _node(js)


def test_phone_issue_doc_draws_step_at_the_end_of_the_face_row():
    # 정보 면은 「정보·대화」 줄 끝, 그 줄이 없는 대화 면은 머리 끝에 n / N · 이전 · 다음. 「목록」은 머리 뒤로 단추 몫이라 없다
    r = _phonedoc("/issues/12#info", "(function(){tap('next'); tap('prev'); return {dock: DOCK.className, n: STEP.length, cls: STEP[0].className, at: HQ, repl: REPL, assign: ASSIGN};})()",
                  ss=_PHONE_ORDER)
    assert r == {"dock": "iw-dock", "n": 1, "cls": "iw-step", "at": [".id-hrow>nav.faces"], "repl": ["/issues/13#info", "/issues/11#info"], "assign": []}
    h = _phonedoc("/issues/12#info", "H", ss=_PHONE_ORDER)
    assert "2 / 3" in h and 'aria-label="이전 이슈"' in h and 'aria-label="다음 이슈"' in h and "arrow_upward" in h and "arrow_downward" in h
    assert "목록</" not in h and "arrow_back" not in h and "aria-disabled" not in h
    # 대화 면은 대화 면으로 넘긴다
    assert _phonedoc("/issues/12/talk", "(tap('next'), [HQ, REPL])", ss=_PHONE_ORDER) == [["#sessionchat.talk>.hd"], ["/issues/13/talk"]]


def test_phone_stage_cell_hands_the_step_to_the_shell():
    """이슈 #20651 — 단계 칸은 면 줄이 껍데기에 있어 사실만 몸에 달고 아무것도 그리지 않는다. 껍데기는 `wdIssueWin.prev`·`next` 를 부른다."""
    r = _phonedoc("/issues/11/talk", "(function(){var a = JSON.parse(document.body.getAttribute('data-stage-step')); window.wdIssueWin.prev(); var b = REPL.slice();"
                  " window.wdIssueWin.next(); return [a, STEP.length, b, REPL];})()", ss=_PHONE_ORDER, body_cls=("stage",))
    assert r == [{"n": 1, "of": 3, "prev": False, "next": True}, 0, [], ["/issues/12/talk"]]


def test_phone_issue_doc_without_order_shows_nothing():
    # 차례가 없거나(알림·링크로 들어옴) 목록 밖 이슈면 아무것도 안 서고 껍데기에도 말하지 않는다. 부른 것도 아무 일이 없다
    for path in ("/issues/99#info", "/issues/99/talk"):
        for ss in (None, _PHONE_ORDER):
            for cls in ((), ("stage",)):
                r = _phonedoc(path, "(window.wdIssueWin.next(), [APP.length, STEP.length, document.body.getAttribute('data-stage-step') || null, REPL])", ss=ss, body_cls=cls)
                assert r == [0, 0, None, []], (path, ss, cls)


def test_phone_issue_doc_edges():
    # 첫 이슈면 「이전」이 꺼져 눌러도 안 간다
    r = _phonedoc("/issues/11#info", "(function(){tap('prev'); return [REPL, /data-iw=\"prev\"[^>]*aria-disabled=\"true\"/.test(H), /data-iw=\"next\"[^>]*aria-disabled/.test(H)];})()", ss=_PHONE_ORDER)
    assert r == [[], True, False]


def test_phone_issue_doc_asks_before_losing_text():
    # 쓰던 글이 있으면 넘기기 앞에 판과 같은 글로 묻는다 — 「글을 버리고 넘기기」를 눌러야 간다. 바닥에 서는 것은 이 줄뿐이다
    expr = ("(function(){var A = DOCK.querySelector('.iw-ask'), out = {}; %s;"
            " out.ask = [A.hidden, REPL.length, A.querySelector('[data-iw=drop]').textContent, A.querySelector('.iw-ab').textContent];"
            " tap('keep'); out.keep = [A.hidden, REPL.length, FOC.slice()]; %s; tap('drop'); out.drop = [A.hidden, REPL]; return out;})()")
    for step, cls in (("tap('next')", ()), ("window.wdIssueWin.next()", ("stage",))):
        r = _phonedoc("/issues/12#info", expr % (step, step), ss=_PHONE_ORDER, dirty=True, body_cls=cls)
        assert r["ask"] == [False, 0, "글을 버리고 넘기기", "넘기면 #12 에 쓰던 글이 사라진다."]
        assert r["keep"][:2] == [True, 0] and r["keep"][2][-1] == "input"
        assert r["drop"] == [True, ["/issues/13#info"]]
    assert ".iw-dock,.iw-step{display:none}" in ui.ISSUEWIN_CSS and ".iw-dock:has(>.iw-ask:not([hidden])){display:block" in ui.ISSUEWIN_CSS


def test_phone_bar_only_on_phone_issue_docs():
    # 폰이 아니면 넘김 자리가 없다. 칸 문서(「탭으로」)·표지 문서에도 없다
    assert _phonedoc("/issues/12#info", "APP.length", ss=_PHONE_ORDER, phone=False) == 0
    assert _phonedoc("/issues/12#info", "APP.length", ss=_PHONE_ORDER, body_cls=("slot",)) == 0
    # 크롬 끈 문서(`chrome=0` — 알림 판 iframe·새 창 대화)에는 없다
    assert _phonedoc("/issues/12?chrome=0#info", "APP.length", ss=_PHONE_ORDER, body_cls=("nochrome",)) == 0
    # 단계 칸 문서(`body.stage`)에는 선다
    assert _phonedoc("/issues/12#info", "APP.length", ss=_PHONE_ORDER, body_cls=("stage",)) == 1


def test_phone_bar_hop_relabels_header_back_to_the_list():
    # 이전·다음으로 넘기면 「넘기는 이슈>갈 이슈」를 wd.iw.hop 에 적는다
    assert _phonedoc("/issues/12#info", "(tap('next'), SS['wd.iw.hop'])", ss=_PHONE_ORDER) == "12>13"
    # 넘어온 문서(앞 이슈가 referrer, hop 이 이 이슈)는 머리 뒤로 단추를 목록 이름·주소로 다시 칠한다 — 이름은 wd.stage.names, 없으면 「목록」
    look = "[BACK.querySelector('.stg-bl').textContent, BACK.getAttribute('aria-label'), BACK.getAttribute('title'), BACK.getAttribute('href')]"
    ss = dict(_PHONE_ORDER, **{"wd.iw.hop": "12>13", "wd.stage.names": json.dumps({"/issues?q=x": "이슈"})})
    assert _phonedoc("/issues/13#info", look, ss=ss, referrer="https://wd.test/issues/12") == ["이슈", "뒤로 — 이슈", "뒤로 — 이슈", "/issues?q=x"]
    ss = dict(_PHONE_ORDER, **{"wd.iw.hop": "12>13"})
    assert _phonedoc("/issues/13#info", look, ss=ss, referrer="https://wd.test/issues/12")[:2] == ["목록", "뒤로 — 목록"]
    # 목록에서 들어왔거나(referrer 가 이슈 아님)·hop 이 다른 이슈·같은 이슈 다른 면이면 stageback 이 단 그대로 둔다
    keep = ["#12 정보", "뒤로 — #12 정보", None, "/issues"]
    assert _phonedoc("/issues/13#info", look, ss=ss, referrer="https://wd.test/issues?q=x") == keep
    assert _phonedoc("/issues/13#info", look, ss=dict(_PHONE_ORDER, **{"wd.iw.hop": "12>11"}), referrer="https://wd.test/issues/12") == keep
    assert _phonedoc("/issues/13/talk", look, ss=ss, referrer="https://wd.test/issues/13") == keep


def test_phone_hop_keeps_the_list_label_after_switching_face():
    """이슈 #20658 — 면 바꾸기는 replace 라 넘어온 뒤 면을 바꿔도 뒤로 가기는 목록이다. 앞 화면은 stageback 이 물려받은 `wdStage.ref` 로 본다."""
    look = "[BACK.querySelector('.stg-bl').textContent, BACK.getAttribute('aria-label'), BACK.getAttribute('title'), BACK.getAttribute('href')]"
    ss = dict(_PHONE_ORDER, **{"wd.iw.hop": "12>13", "wd.stage.names": json.dumps({"/issues?q=x": "이슈"})})
    listed, keep = ["이슈", "뒤로 — 이슈", "뒤로 — 이슈", "/issues?q=x"], ["#12 정보", "뒤로 — #12 정보", None, "/issues"]
    for path, ref in (("/issues/13/talk", "/issues/13"), ("/issues/13#info", "/issues/13/talk")):
        assert _phonedoc(path, look, ss=ss, referrer="https://wd.test" + ref, came="/issues/12") == listed
        # 기록을 쌓고 온 형제 면이면 뒤로 가기가 그 면이라 stageback 이 단 그대로 둔다
        assert _phonedoc(path, look, ss=ss, referrer="https://wd.test" + ref, came=ref) == keep
    # 넘긴 적이 없으면(다른 이슈의 링크로 들어와 면을 바꿨다) 그 이슈가 앞 화면이다
    assert _phonedoc("/issues/13/talk", look, ss=dict(ss, **{"wd.iw.hop": "12>11"}), referrer="https://wd.test/issues/13", came="/issues/12") == keep
    # 넘겼던 이슈라도 다른 이슈의 링크로 다시 들어왔으면 그 이슈가 앞 화면이다
    assert _phonedoc("/issues/13#info", look, ss=ss, referrer="https://wd.test/issues/11", came="/issues/11") == keep


# ── 판 2 작업 4 — 칸 하나 꼴 셸(「한 화면씩」)의 칸 문서에서 이슈 창이 선다 ──────────────────────────────────

def _paned(expr, solo=True, sec=None, vw=1280, slot=True):
    # 칸 문서(`body.slot`)의 목록 — 부모 창은 셸(`wdDesk`·`wdSecWin`). 조수 창은 `SEC`(열림·폭)로 흉내 내고 `reserve` 부른 값을 RES 에 적는다.
    # 칸의 `--rail` 은 일부러 240 으로 둔다 — solo 의 폭 셈이 그것도, 칸 문서 제 `wdSecWin` 도 안 본다는 것을 잰다
    js = (_STUB + "var WL = {}, DL = {}, RES = [], PUSH = [], FRONT = 't1', VW = " + str(vw) + ";\n"
          "var SEC = " + json.dumps(sec or {"on": False, "w": 0}) + ";\n"
          "function Sec(){ return {isOpen: function(){ return SEC.on; }, width: function(){ return SEC.on ? SEC.w : 0; }, reserve: function(n){ RES.push(n); }}; }\n"
          "var location = {href: 'https://wd.test/issues?wdslot=1', origin: 'https://wd.test', pathname: '/issues', search: '?wdslot=1', hash: ''};\n"
          "var history = {state: null, scrollRestoration: 'auto', pushState: function(s, t, u){ history.state = s; PUSH.push(u); },"
          " replaceState: function(s){ history.state = s; }, back: function(){ PUSH.push('back'); }};\n"
          "function Row(n){ var r = Stub('row'); r.setAttribute('data-key', 'issue-' + n); r.matches = function(){ return false; };"
          " var a = {getAttribute: function(){ return '/issues/' + n; }}; r.querySelector = function(q){ return /nav-main/.test(q) ? a : null; }; return r; }\n"
          "var ROWS = [Row(11), Row(12)], LIST = Stub('list'); LIST.setAttribute('data-open-in', 'pane'); LIST.contains = function(){ return true; };"
          " LIST.querySelector = function(q){ var m = /issue-(\\d+)/.exec(q); return m ? ROWS[m[1] - 11] : null; };\n"
          "var HTML = Stub('html'), BODY = Stub('body'); Object.defineProperty(HTML, 'clientWidth', {get: function(){ return VW; }});\n"
          + ("BODY.classList.add('slot');\n" if slot else "") +
          "var document = {body: BODY, documentElement: HTML, readyState: 'complete', title: '이슈', hidden: false, activeElement: null,"
          " addEventListener: function(k, f){ (DL[k] = DL[k] || []).push(f); }, createElement: function(t){ var e = Stub(t); e.lastChild = Stub('last'); e.classList.toggle = function(c, v){ e.classList[v ? 'add' : 'remove'](c); }; return e; },"
          " querySelector: function(q){ return q === '[data-pane=list]' ? LIST : null; }, querySelectorAll: function(){ return []; }};\n"
          "HTML.classList.toggle = function(c, v){ HTML.classList[v ? 'add' : 'remove'](c); };\n"
          "var requestAnimationFrame = function(f){ f(); return 1; }, cancelAnimationFrame = function(){}, setTimeout = function(){ return 1; }, clearTimeout = function(){};\n"
          "var UP = {}, SHELL = {document: {documentElement: {style: {setProperty: function(k, v){ UP[k] = v; }, removeProperty: function(k){ delete UP[k]; }}}}, wdDesk: {solo: " + json.dumps(solo) + ", front: function(){ return FRONT; }}, wdSecWin: Sec()};\n"
          "var window = {addEventListener: function(k, f){ (WL[k] = WL[k] || []).push(f); }, matchMedia: function(){ return {matches: false}; },"
          " getComputedStyle: function(){ return {getPropertyValue: function(){ return '240px'; }}; }, sessionStorage: Store({}), localStorage: Store({}),"
          " innerHeight: 800, scrollY: 0, scrollTo: function(){}, parent: SHELL, frameElement: {getAttribute: function(){ return 't1'; }},"
          " _kb0: {rows: function(){ return ROWS.map(function(r){ return {row: r}; }); }, focusRow: function(){}}};\n"
          "window.top = SHELL;\n"
          + ui.ISSUEWIN_JS +
          "\nvar IW = window.wdIssueWin;\n"
          "function fire(m, k){ (m[k] || []).forEach(function(f){ f({isTrusted: false}); }); }\n"
          "function box(){ return [HTML.style['--iw-w'], HTML.style['--iw-r']]; }\n"
          "var R = " + expr + ";\nconsole.log(JSON.stringify(R));")
    return _node(js)


def test_solo_pane_list_opens_the_issue_window_and_tabs_pane_still_stands_aside():
    # solo 칸에서만 선다 — 「탭으로」의 칸·셸 없이 연 칸 주소는 배선도 열기도 없다
    r = _paned("[IW.open('11', 'info'), IW.isOpen(), PUSH, HTML.classList.contains('iw-open'), (WL.click || []).length > 0]")
    assert r == [True, True, ["/issues?wdslot=1#iw=11/info"], True, True]
    assert _paned("[IW.open('11', 'info'), IW.isOpen(), (WL.click || []).length]", solo=False) == [False, False, 0]
    assert _paned("(window.parent = window, [IW.open('11', 'info'), IW.isOpen()])") == [False, False]


def test_solo_width_takes_the_pane_width_without_rail_or_secretary():
    # 칸 폭에서 레일과 조수 창은 이미 빠졌다 — 판 1 설계 「1280 에서 접기」 표의 (창 폭 - 레일 - 조수 창) 칸에서 같은 폭이 나온다. 레일 접기는 셸 몫이다
    for vw, sec, w in ((1920 - 252 - 400, 400, 948), (1440 - 240 - 320, 320, 560), (1280 - 56 - 320, 320, 584), (1280 - 240, 0, 720),
                       (1180 - 216, 0, 644), (1100, 0, 780)):
        r = _paned("(IW.open('11', 'info'), [box(), HTML.classList.contains('navfold'), HTML.classList.contains('iw-cover'), RES])",
                   sec={"on": sec > 0, "w": sec}, vw=vw)
        assert r == [[str(w) + "px", "0px"], False, False, [880] if sec else []], vw


def test_solo_width_follows_the_pane_resize_and_close_gives_the_room_back():
    # 조수 창을 열거나 끌면 칸의 폭이 바뀐다 — `resize` 로 다시 잰다. 닫으면 셸의 조수 창에 자리를 돌려준다
    r = _paned("(IW.open('11', 'info'), SEC.on = true, SEC.w = 320, VW = 904, fire(WL, 'resize'), [box(), RES.slice(), (IW.close('x'), RES)])", vw=1040)
    assert r == [["584px", "0px"], [880], [880, 0]]


def test_solo_hidden_pane_holds_no_room_in_the_secretary_window():
    # 이슈 창을 연 채 다른 화면으로 갔다 — 칸은 살아 있지만 가려졌으니 조수 창에 잡아 둔 자리를 놓고, 돌아오면 다시 잡는다. 가려진 동안의
    # 폭 변화는 앞 화면의 조수 창을 건드리지 않는다
    r = _paned("(IW.open('11', 'info'), FRONT = 't2', document.hidden = true, fire(DL, 'visibilitychange'), fire(WL, 'resize'),"
               " RES.push('back'), FRONT = 't1', document.hidden = false, fire(DL, 'visibilitychange'), RES)",
               sec={"on": True, "w": 320}, vw=904)
    assert r == [880, 0, "back", 880]


def test_solo_pane_document_leaving_gives_the_room_back():
    assert _paned("(IW.open('11', 'info'), fire(WL, 'pagehide'), RES)", sec={"on": True, "w": 320}, vw=904) == [880, 0]


def test_desk_counts_typed_text_inside_the_issue_window():
    # 셸은 쓰던 글이 있는 칸을 쉬게 하지 않는다 — 판 안 문서의 글 칸은 칸 문서의 입력란이 아니라 `wdIssueWin.dirty` 로 묻는다
    js = ("var window = {addEventListener: function(){}}, document = {addEventListener: function(){}}, location = {href: 'https://wd.test/', origin: 'https://wd.test'};\n"
          + ui.PANE_JS +
          "\nfunction W(open, dirty){ return {wdFresh: {pure: {dirty: function(){ return false; }}}, document: {querySelectorAll: function(){ return []; }},"
          " wdIssueWin: {isOpen: function(){ return open; }, dirty: function(){ return dirty; }}}; }\n"
          "var T = window.wdPane.typing, plain = W(false, false); delete plain.wdIssueWin;\n"
          "console.log(JSON.stringify([T(W(true, true)), T(W(true, false)), T(W(false, true)), T(plain)]));")
    assert _node(js) == [True, False, False, False]


def test_secretary_compose_esc_marks_the_issue_window_of_the_front_pane():
    # 셸의 조수 창은 이슈 창을 제 문서가 아니라 앞 칸에서 찾는다(칸 하나 꼴일 때만)
    def run(solo):
        js = _DOM.replace("El('slot')", "El('desk')") + (
            "var C = [], F = {focus: function(){ C.push('frame'); }, contentWindow: {focus: function(){ C.push('pane'); },"
            " wdIssueWin: {isOpen: function(){ return true; }, fromSec: function(){ C.push('mark'); }}}};\n"
            "document.getElementById = function(id){ return id === 'desk-f-t1' ? F : null; };\n"
            "window.wdDesk = {solo: " + json.dumps(solo) + ", front: function(){ return 't1'; }};\n"
            + ui.SECWIN_JS + "\nwindow.wdSecWin.escOut();\nconsole.log(JSON.stringify(C));")
        return _node(js)
    assert run(True) == ["frame", "pane", "mark"]
    assert run(False) == ["frame", "pane"]


def test_solo_tells_the_shell_its_width_so_the_quick_button_steps_aside():
    # 빠른 액션(＋)은 셸 문서에 있다 — 앞 칸의 이슈 창 폭을 셸 뿌리 `--iw-w` 에 적어 `desk.css` 가 그만큼 비킨다. 닫힘·가려짐·목록을 덮는 꼴에는 없다
    r = _paned("(IW.open('11', 'info'), [UP['--iw-w'], (FRONT = 't2', document.hidden = true, fire(DL, 'visibilitychange'), fire(WL, 'resize'), UP['--iw-w'] || ''),"
               " (FRONT = 't1', document.hidden = false, fire(DL, 'visibilitychange'), UP['--iw-w']), (VW = 780, fire(WL, 'resize'), UP['--iw-w'] || ''),"
               " (VW = 1100, fire(WL, 'resize'), IW.close('x'), UP['--iw-w'] || '')])", vw=1100)
    assert r == ["780px", "", "780px", "", ""]
    css = ui._web("desk.css")
    assert "html[style*=\"--iw-w\"] body.desk[data-desk-solo] #desk-app :is(.fab,.fabtog){right:calc(var(--iw-w) + var(--secw,0px) + 8px)}" in css
    # 목록을 다 덮으면 비킬 자리가 없다 — 그동안 감춘다(이슈 #20485 4-4, 폭 800 에서 ＋ 가 보내기 옆 단추를 덮었다)
    r = _paned("(IW.open('11', 'info'), [UP['--iw-cover'] || '', (VW = 780, fire(WL, 'resize'), UP['--iw-cover'] || ''),"
               " (VW = 1100, fire(WL, 'resize'), UP['--iw-cover'] || ''), (VW = 780, fire(WL, 'resize'), IW.close('x'), UP['--iw-cover'] || '')])", vw=1100)
    assert r == ["", "1", "", ""]
    assert "html[style*=\"--iw-cover\"] body.desk[data-desk-solo] #desk-app :is(.fab,.fabtog){display:none}" in css
    assert "html.iw-open.iw-cover body :is(.fab,.fabtog){display:none}" in ui._web("issuewin.css")


def test_solo_window_ends_above_the_bottom_tabs():
    # 레일 없는 창 폭의 칸 문서(표지 `data-wd-menu`, web/slot.js)는 하단 탭 줄을 든다 — 이슈 창은 셸 없는 화면처럼 그 위에서 끝난다
    css = ui.ISSUEWIN_CSS
    rule = "html[data-wd-solo][data-wd-menu] body.slot>.iw-pane{bottom:calc(53px + var(--sab))}"
    assert rule in css and css.index(rule) < css.index("/* 여는 움직임")


# 판 iframe 의 가짜 — `load(w)` 는 그 문서가 선 것, `stand(w, 주소, 칸)` 은 그 안에서 기록 칸을 옮긴 것이다. `kept()` 는 새로 고침을 위해 적어 둔 칸
_FRAMED = r"""
var PANE, KEEP = {};
BODY.appendChild = function(n){ PANE = n; };
window.sessionStorage = {getItem: function(k){ return k in KEEP ? KEEP[k] : null; }, setItem: function(k, v){ KEEP[k] = String(v); }, removeItem: function(k){ delete KEEP[k]; }};
function Frame(at, index){
  var L = {}, listen = function(k, f){ L[k] = L[k] || []; if (L[k].indexOf(f) < 0) L[k].push(f); };
  return {L: L, location: {href: 'https://wd.test' + at, replace: function(){}, reload: function(){}},
    history: {state: null, replaceState: function(){}, pushState: function(){}}, navigation: {currentEntry: {index: index}, addEventListener: listen},
    document: {body: {classList: {contains: function(){ return false; }}}, querySelectorAll: function(){ return []; }},
    addEventListener: listen, performance: {getEntriesByType: function(){ return []; }}};
}
function load(w){ var f = PANE.querySelector('.iw-frame'); f.contentWindow = w; f.L.load[0](); }
function stand(w, at, index){ w.location.href = 'https://wd.test' + at; w.navigation.currentEntry.index = index; fire(w.L, 'currententrychange'); }
function kept(){ var t = JSON.parse(KEEP['wd.iw.at'] || 'null'); return t && t.at && t.at.map(function(x){ return x.u.replace('https://wd.test', ''); }); }
"""


def _framed(body):
    return _paned("(function(){" + _FRAMED + body + "})()")


@pytest.mark.parametrize("moves", [0, 60])
def test_closing_steps_back_over_every_entry_the_window_piled_up_and_still_stops(moves):
    """그림은 가운데를 옮길 때마다 칸을 쌓는다 — 멈추는 셈이 고정이면 `#iw=` 가 남아 새로 고침이 창을 다시 연다."""
    backs = _framed("IW.open('11', 'info'); var w = Frame('/issues/11/around', 3); load(w);"
                    f" for (var i = 1; i <= {moves}; i++) stand(w, '/issues/' + (100 + i) + '/around', 3 + i);"
                    " IW.close('x'); for (var k = 0; k < 300; k++) fire(w.L, 'popstate');"     # 창 칸이 끝내 안 걷힌다
                    " return PUSH.filter(function(x){ return x === 'back'; }).length;")
    assert moves < backs < 200


def test_a_picture_that_moved_before_its_load_starts_the_record_afresh_at_the_first_entry():
    """`load` 전에 그림이 칸을 쌓으면 적기가 둘째 칸에서 시작한다 — 첫 칸으로 물러서면 거기서 새로 적는다(안 그러면 창을 다시 열 때까지 못 되살린다)."""
    r = _framed("IW.open('11', 'info'); var w = Frame('/issues/20/around', 4); load(w);"
                " stand(w, '/issues/11/around', 3); var a = kept(); stand(w, '/issues/20/around', 4); return [a, kept()];")
    assert r == [["/issues/11/around"], ["/issues/11/around", "/issues/20/around"]]


def test_opening_anew_forgets_the_old_record_and_restoring_keeps_it():
    """「크게 보기」나 메뉴로 떠나면 적어 둔 칸이 남는다 — 새로 연 창이 서기 전에 새로 고치면 그 수만큼 물러서 목록 밖으로 나간다."""
    old = "KEEP['wd.iw.at'] = JSON.stringify({row: '12', at: [{u: 'https://wd.test/issues/11/info', s: null}, {u: 'https://wd.test/issues/11/info', s: null}]});"
    assert _framed(old + " IW.open('11', 'info'); return kept();") is None
    r = _framed(old + " location.hash = '#iw=11/info'; history.state = {iw: 1}; WL.popstate[0]({state: history.state}); return [IW.isOpen(), kept()];")
    assert r == [True, ["/issues/11/info", "/issues/11/info"]]

