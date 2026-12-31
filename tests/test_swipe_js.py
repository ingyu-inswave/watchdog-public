"""공통 밀기 엔진 `web/swipe.js`(이슈 #1229 Task 1) — 글자 단언.

밀기의 실행 결과(문턱·튕김·세로 포기·조각 갈아 끼움 취소·폰 문맥 마우스)는 `tests/live/gestures.mjs` 가 브라우저에서 잰다.
여기는 손맛 값이 한 곳에 있고, 쓰는 쪽보다 엔진이 먼저 실리며, 리포트 행이 엔진을 쓰는지를 잰다.
"""
import json
import os
import re

import delegate_view
from helpers import media_block
import ui
from test_swipe_defer_js import _run as _swipe

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _css():
    with open(os.path.join(HERE, "web", "shell.css"), encoding="utf-8") as f:
        return f.read()


def test_swipe_reads_feel_k():
    """손맛 값은 `esqFeel.K` 한 곳이다(이슈 #20186) — 엔진 머리의 `T` 표는 지웠고 `esqSwipe.T` 는 그 별칭으로 남는다(next.js 등
    바깥 쓰는 쪽 호환). 폰 판정·움직임 줄이기·진동도 `esqFeel` 의 것을 내놓는다."""
    js = ui.SWIPE_JS
    assert "var T=" not in js and "{swipe:" not in js
    assert "var EF=window.esqFeel,T=EF.K;" in js
    assert "phone=EF.phone,still=EF.still,buzz=EF.buzz" in js
    assert "function dur(){return still()?0:T.dur;}" in js
    assert "T:T," in js                                              # 별칭 — esqSwipe.T === esqFeel.K
    assert "EASE='cubic-bezier(0.2,0,0,1)'" in js
    assert "EASE_IN='cubic-bezier(0.05,0.7,0.1,1)'" in js
    assert "PHONE='(max-width:1179px) and (pointer:coarse)'" in js
    assert "matchMedia" not in js and "navigator.vibrate" not in js   # 판정·진동은 feel.js 한 곳


def test_swipe_alias_is_feel_k_in_node():
    r = _swipe("var S = boot(SRC); return {same: S.T === W.win.esqFeel.K, swipe: S.T.swipe, hold: S.T.hold, "
               "phone: S.phone === W.win.esqFeel.phone};")
    assert r == {"same": True, "swipe": 0.5, "hold": 500, "phone": True}


def test_next_js_has_no_own_constants():
    """상수는 한 곳 — next.js 는 엔진(`esqSwipe`)을 쓰고 손맛 값은 `esqFeel.K` 에서 읽는다(이슈 #20186 Task 2)."""
    assert "var T={" not in ui.NEXT_JS and "{swipe:" not in ui.NEXT_JS
    assert "(pointer:coarse)" not in ui.NEXT_JS and "cubic-bezier" not in ui.NEXT_JS
    assert "var S=window.esqSwipe," in ui.NEXT_JS


def test_engine_api_and_pointer_events():
    for name in ("T:T", "PHONE:PHONE", "phone:phone", "still:still", "dur:dur", "buzz:buzz", "EASE:EASE",
                 "EASE_IN:EASE_IN", "bind:bind", "clamp:clamp"):
        assert name in ui.SWIPE_JS, name
    # 막힌 쪽 멈춤(이슈 #20161 — `resolve` 가 `{stop:n}` 이면 n px 까지만 따라오고 놓아도 실행하지 않는다) — 한계는 묶을 때 drag 에 준다
    assert "!act.stop&&" in ui.SWIPE_JS and "min:L?(L.stop>0?-L.stop:null):0,max:R?(R.stop>0?R.stop:null):0" in ui.SWIPE_JS
    for ev in ("pointerdown", "pointermove", "pointerup", "pointercancel"):
        assert f"addEventListener('{ev}'" in ui.SWIPE_JS, ev
    assert "touchstart" not in ui.SWIPE_JS and "touchmove" not in ui.SWIPE_JS
    # 시작 조건: 주 포인터 · 폰 판정 · 왼쪽 가장자리 비움 / 밀던 행이 문서에서 떨어지면 버린다
    assert "e.isPrimary" in ui.SWIPE_JS and "phone()" in ui.SWIPE_JS and "e.clientX<T.edge" in ui.SWIPE_JS
    assert "if(!s.row.isConnected){abort(s);return;}" in ui.SWIPE_JS


def test_report_row_uses_engine_with_direction_marker_only():
    """리포트 행이 첫 사용처 — 서버 표식 `data-swipe-l` 만 읽는다. 옛 표식 `data-swipe="…"` 는 읽지도 쓰지도 않는다."""
    assert "S.bind('.nw-todo','.rp-row[data-swipe-l],.rp-row[data-swipe-r]'," in ui.NEXT_JS   # 손댈 것 절(#2349)
    assert "row.getAttribute(dir==='l'?'data-swipe-l':'data-swipe-r')" in ui.NEXT_JS and "if(name==='seen')" in ui.NEXT_JS
    assert "cls:'go',run:function(){seen(f);}" in ui.NEXT_JS
    # 옛 엔진(터치 이벤트로 행을 끌던 ③-1)과 옛 표식 읽기는 남지 않는다
    assert "nx-sw" not in ui.NEXT_JS and 'data-swipe="' not in ui.NEXT_JS and "getAttribute('data-swipe')" not in ui.NEXT_JS


def test_swipe_js_loads_before_next_js():
    """ui.py 정의 순서와, NEXT_JS 를 싣는 모든 화면에서 바로 앞에 SWIPE_JS — 빠지면 next.js 가 읽자마자 터진다."""
    with open(os.path.join(HERE, "ui.py"), encoding="utf-8") as f:
        src = f.read()
    assert 0 <= src.index('SWIPE_JS = _web("swipe.js")') < src.index('NEXT_JS = _web("next.js")')
    assert src.index('SWIPE_JS = _web("swipe.js")') < src.index('DELEGATE_JS = _web("delegate.js")')
    loads, paired = 0, 0
    for fn in sorted(os.listdir(HERE)):
        if not fn.endswith(".py"):
            continue
        with open(os.path.join(HERE, fn), encoding="utf-8") as f:
            text = f.read()
        loads += text.count("{ui.NEXT_JS}</script>")
        paired += text.count("<script>{ui.SWIPE_JS}</script><script>{ui.NEXT_JS}</script>")
    # 싣는 화면은 이슈 상세 하나다 — 옛 「지금」 쪽(엔진과 next.js 사이에 rowpanel·decpanel)은 #20145 판 2 로 걷었다
    assert loads >= 1 and paired == loads


def test_band_css_generalised():
    css = _css()
    assert ".nx-sw" not in css
    for sel in (".sw-bg{", ".sw-bg.sw-l{", ".sw-bg.sw-r{", ".sw-bg.sw-go.ready{", ".sw-bg.sw-put.ready{",
                ".sw-bg.sw-open.ready{"):
        assert sel in css, sel
    # 「내가 할 일」 행(web/minememo.js `S.bind`)은 data-swipe-l·r 없이 묶여 같은 값을 따로 받는다 — 빠지면 실제 손가락 밀기를
    # 브라우저가 가져가 pointercancel 로 끝난다(이슈 #20152 판 1 독립 확인, 마우스 하네스는 못 잡았다)
    rule = ("html:not(.sw-zoom) [data-swipe-l],html:not(.sw-zoom) [data-swipe-r],\n"
            "  html:not(.sw-zoom) [data-mine-board] [data-nav-item][data-mine-iid]"
            "{touch-action:pan-y;touch-action:pan-y pinch-zoom}")
    # 엔진은 폰 판정에서만 민다 — 행의 touch-action 도 그 블록 안에만 있다(최종 리뷰 Minor: 밖에 있으면 데스크톱 터치 화면의 가로 이동을 막는다)
    # 같은 머리의 블록이 여럿일 수 있다(#20485 판 2 가 마킹 그림 블록을 앞에 더했다) — 그 머리의 블록 가운데 하나 안에 있으면 된다
    head = "@media (max-width:1179px) and (pointer:coarse){"
    blocks = [media_block(css[m.start():], head) for m in re.finditer(re.escape(head), css)]
    assert css.count(rule) == 1 and any(rule in b for b in blocks)
    assert "bg.className='sw-bg sw-'+dir+' sw-'+(act.cls||'go')" in ui.SWIPE_JS


# ── Task 3: 지연 실행·되돌리기·「방금 처리」 줄 ─────────────────────────────────────

def test_engine_defer_api_and_leave_beacon():
    """`defer` 는 엔진 몫 — 10초 타이머, 앞 것은 바로 보냄, 화면을 떠나면 sendBeacon, 실패하면 되살림 토스트."""
    for name in ("toast:toast", "fold:fold", "defer:defer", "pending:function()"):
        assert name in ui.SWIPE_JS, name
    js = ui.SWIPE_JS
    assert "setTimeout(function(){send(p,'timer');},T.undo)" in js
    assert "if(pend)send(pend,'now')" in js                         # Review Focus 2 — 앞 것은 둘째 밀기 순간 보낸다
    assert "if(pend&&toastEl&&toastEl===pend.el)send(pend,'now')" in js   # 다른 알림(봤음·요건 카드)이 토스트를 걷어도 보낸다
    assert "navigator.sendBeacon(q.action,q.data)" in js and "p.posts.forEach(beam);" in js   # 여러 POST(#2349)도 beacon 은 모두
    assert "addEventListener('visibilitychange'" in js and "addEventListener('pagehide',function(){leave(true);})" in js
    assert "new URLSearchParams(new FormData(form))" in js and "redirect:'follow'" in js
    assert "'보내지 못했다 — 행을 되살렸다'" in js and "'서버가 받지 않았다 — 행을 되살렸다'" in js
    # 성공 = PRG 리다이렉트가 민 그 화면(경로)으로 돌아왔다(다시 띄우기 거절도 302 다 — 아래 서버 대조 시험)
    assert "home(new URL(r.url,location.href).pathname)===home(location.pathname)" in js and "if(!r.redirected)return false;" in js
    assert "if(!backHere(r)){" in js and "if(k||!p.o.why){fail(p,k,k?PART:NOTOOK);return;}" in js      # 거절 — `why` 를 준 쪽만 까닭을 말한다(#20028)
    assert "look=" not in js.split("var pend=null;")[1]                   # 거절 표시 글자에 기대지 않는다
    # beacon 으로 보낸 뒤 되돌리기 토스트를 남기지 않는다(돌아와 누른 되돌리기가 아무것도 안 하는 거짓말)
    assert "var mine=toastEl&&toastEl===p.el;" in js and "if(mine){toast(p.o.sentText||'이미 보냈다');p.el=toastEl;}" in js
    assert "t.className='toast nx-toast'" in js                     # 요건 카드·봤음과 같은 알림 하나


def test_engine_resolve_throw_kills_gesture_and_band_fits_row():
    js = ui.SWIPE_JS
    # 누를 때 두 쪽을 한 번씩 묻는다(묶을 한계) — 쓰는 쪽이 터지면 그쪽은 없는 밀기다
    assert "function want(b,row,dir){try{return b.resolve(row,dir)||null;}catch(x){return null;}}" in js
    assert "L=want(hit.b,row,'l'),R=want(hit.b,row,'r');if(!L&&!R)return;" in js
    assert "bg.style.left=row.offsetLeft+'px';bg.style.width=row.offsetWidth+'px'" in js


def test_engine_undo_restores_pre_swipe_style():
    """되돌리기는 밀기 전 style 글로 돌린다(밀려 나간 translateX(±100%)·transition·높이를 남기지 않는다)."""
    js = ui.SWIPE_JS
    # 밀기 전 글은 묶기 **전에** 떠 둔다 — Motion drag() 는 묶는 순간 행 style 에 touch-action·user-select 를 적는다
    assert "css:row.getAttribute('style')};" in js and js.index("css:row.getAttribute('style')};") < js.index("s.unbind=EF.drag(row,")
    assert "if(!orig.has(row))orig.set(row,s.css);" in js
    assert "function setCss(row,css){if(!css)row.removeAttribute('style');else row.setAttribute('style',css);}" in js
    assert "if(ok)clear(row,true);" in js and "setCss(row,css);" in js     # 제자리로 돌아와도·되돌려도 밀기 전 글


def test_next_js_uses_engine_toast_and_defers_stall_actions():
    js = ui.NEXT_JS
    assert "var toast=S.toast" in js and "window.nxToast=toast" in js
    assert "function toast(" not in js                              # 토스트는 엔진 한 곳
    assert "S.bind('.nw-todo','.rp-row[data-swipe-l],.rp-row[data-swipe-r]'," in js
    for name in ("resume:", "archive:"):
        assert name in js, name
    assert "park:" not in js and "label:'다시 띄우기'" in js         # 멈춤 행은 보관과 다시 띄우기뿐이다(이슈 #20018)
    assert "S.defer(f," in js
    # 봤음은 바로 적는다(결정 28) — 지연 경로에 들지 않는다
    assert "cls:'go',run:function(){seen(f);}" in js
    assert "seen:" not in js.split("var STALL=")[1].split("};")[0]


def test_recent_row_css_and_number_pulse():
    css = _css()
    for sel in (".dlg-recent{", ".dlg-recent .ln{", ".sw-num{display:inline-block}"):
        assert sel in css, sel


def _path(loc):
    import urllib.parse
    return urllib.parse.urlsplit(loc).path


def test_deferred_success_returns_to_the_swiped_page_and_refusals_do_not(monkeypatch):
    """엔진의 성공 판정(리다이렉트가 민 그 화면 경로로 돌아왔다)이 다섯 동작의 서버 손잡이와 맞나 — 성공은 모두 그 화면
    (이슈 화면 `/issues`, 맡길 거리 `/delegate`)으로, 거절은 리다이렉트가 아니거나 `/issues/N` 으로 간다. 옛 「지금」 `/` 는 늘 302 라
    밀기 화면이 아니다(이슈 #20235)."""
    import flow
    import issues
    import sessionlist
    import tracker
    c = tracker.connect()
    try:
        iid = tracker.create(c, "밀기 대조", size="S")
        tracker.update(c, iid, state="doing")
    finally:
        c.close()
    # 대기로 — 폼 back=/issues → `/issues`
    assert _path(issues.handle_state(iid, {"state": ["open"], "back": ["/issues"]})[2]) == "/issues"
    # 보관 — back=/issues → `/issues`, 나중에(맡길 거리 왼쪽) — back=/delegate → `/delegate`
    day = issues._archive_default()
    assert _path(issues.handle_archive(iid, {"until": [day], "back": ["/issues"]})[2]) == "/issues"
    assert _path(issues.handle_archive(iid, {"until": [day], "back": [delegate_view.PATH]})[2]) == "/delegate"
    # 보관 거절(없는 이슈)은 리다이렉트가 아니다
    code, _body, loc = issues.handle_archive(999999, {"until": [day], "back": ["/issues"]})
    assert code == 404 and not loc
    # 다시 띄우기(back=now) — 성공은 `/issues`(「지금」을 이슈로 합쳤다, #20145 판 2)
    assert flow.back_loc({"back": ["now"]}) == "/issues"
    # 다시 띄우기 거절·띄우기 실패 — `look=` 가 있든(regerr·notnext·live·pf) 없든(anchor=True: 정지 뒤 새 경고·띄우기 실패) 모두
    # 이슈 머리 줄 `/issues/N` 이다. 성공 띄우기 표시(`launched=`)도 이 손잡이는 쓰지 않지만 `/` 가 아님을 함께 둔다
    for kw in ({"look": "regerr"}, {"look": "notnext"}, {"look": "live"}, {"look": "pf"}, {"anchor": True},
               {"launched": "5e0a1229"}):
        assert _path(issues._launch_loc(iid, "/issues", **kw)) == f"/issues/{iid}", kw
    # sessionlist.handle_launch 의 거절 둘을 진짜로 — 등록부 오류(look=regerr)와 띄우기 실패(anchor=True)
    import sessguard
    c = tracker.connect()
    try:
        tracker.add_session(c, iid, "swipe-contract", claude_sid="", bg_id="5e0a1229")
    finally:
        c.close()

    def boom():
        raise sessguard.RegistryError("x")
    monkeypatch.setattr(sessguard, "registry_rows", boom)
    _c, _m, loc = sessionlist.handle_launch({"iid": [str(iid)], "s": ["5e0a1229"], "back": ["now"]})
    assert _path(loc) == f"/issues/{iid}" and "look=regerr" in loc
    # 띄우기 실패 — `_quick_launch` 가 돌려준 `look=` 없는 머리 줄 주소(anchor=True)를 손잡이가 그대로 넘긴다
    import types
    monkeypatch.setattr(sessguard, "registry_rows", lambda: [])
    monkeypatch.setattr(sessionlist, "verdict", lambda sig: next(iter(sessionlist.NEXT_ROUND)))
    monkeypatch.setattr(issues, "_quick_launch", lambda *a, **k: (
        502, issues._launch_loc(iid, "/issues", anchor=True), types.SimpleNamespace(kind="fail")))
    _c, _m, loc = sessionlist.handle_launch({"iid": [str(iid)], "s": ["5e0a1229"], "back": ["now"]})
    assert _path(loc) == f"/issues/{iid}" and "look=" not in loc and loc.endswith("#launch")
    # 맡기기 — 성공 `/delegate?gave=N`, 거절(발사 손잡이가 화면을 낸다)은 리다이렉트가 아니다
    monkeypatch.setattr(delegate_view, "_population_now", lambda conn: ({iid},))
    monkeypatch.setattr(delegate_view, "_reach_fail", lambda body: None)
    monkeypatch.setattr(issues, "handle_session_launch", lambda i, f: (200, "", f"/issues/{i}"))
    assert _path(delegate_view.handle_give(iid, {"token": ["T"]})[2]) == "/delegate"
    monkeypatch.setattr(issues, "handle_session_launch", lambda i, f: (409, "<p>거절</p>", ""))
    code, _body, loc = delegate_view.handle_give(iid, {"token": ["T"]})
    assert code == 409 and not loc
    # 다른 목록의 ⋯ 「맡기기」(이슈 #20619)는 JSON 으로 받는다 — 거절 글은 10초 뒤 알림에 혼자 서므로 어느 이슈인지 번호가 앞에 선다
    code, body, loc = delegate_view.handle_give(iid, {"token": ["T"], "fmt": ["json"]})
    got = json.loads(body)
    assert code == 409 and not loc and got["ok"] is False and got["error"].startswith(f"#{iid} ")
    monkeypatch.setattr(issues, "handle_session_launch", lambda i, f: (200, "", f"/issues/{i}"))
    code, body, loc = delegate_view.handle_give(iid, {"token": ["T"], "fmt": ["json"]})
    assert code == 200 and not loc and json.loads(body) == {"ok": True, "said": "세션을 띄웠다"}


def test_recent_done_is_one_shared_script_loaded_first():
    """「방금 처리」 목록·그림은 web/recent_done.js 한 곳(`window.esqRecent`) — 두 화면 스크립트는 `add` 만 부르고, 엔진은 모른다."""
    js = ui.RECENT_DONE_JS
    for needle in ("KEY='dlg-recent'", "window.esqRecent={add:add,drop:drop,draw:draw}", "'/unarchive'", "'/talk'",
                   "l.slice(0,5)", "form input[name=token]", ".dlg-recent form[data-at]"):
        assert needle in js, needle
    assert "window.esqRecent.add(iid,kind,extra)" in ui.NEXT_JS          # 셋째 인자(봤음의 prev — #2349)
    assert "window.esqRecent.add(iid,kind)" in ui.DELEGATE_JS
    for other in (ui.NEXT_JS, ui.DELEGATE_JS):
        assert "dlg-recent'" not in other and "sessionStorage" not in other.split("function recentAdd")[1][:200]
        assert "function drawRecent" not in other and "/unarchive" not in other
    assert "dlg-recent" not in ui.SWIPE_JS and "esqRecent" not in ui.SWIPE_JS      # 엔진은 이슈 뜻을 모른다


def test_sheet_exports_detail_api_without_touching_the_menu_sheet():
    """상세 시트 API(Task 4) — `window.esqSheet = {open, swap, close, isOpen}`(+ `reread` — 폰 끝 단추가 메뉴 줄을 바꾼 뒤 시트가 다시 읽게, 이슈 #20544, + `remenu` — 살려 둔 칸의 메뉴 줄을 새로 간다, 이슈 #20514). 메뉴 시트는 그대로 두고 상세 표식(`sdet`)일 때만
    58%·92% 단계, 시트 안 좌우 넘김 문턱 시트 폭 30%, 아래로 25%·튕김 닫기, Esc 가 붙는다."""
    js = ui.SHEET_JS
    assert ("window.esqSheet={reread:readMenu,remenu:remenu,open:openDetail,swap:swapDetail,step:stepIn,close:closeSheet,isOpen:isOpen,owned:owned,"
            "menu:openMenu,here:openHere};") in js      # menu·here — 폰 단계 껍데기의 하단 「메뉴」·켜진 탭 다시 누름(이슈 #20200 판 2)
    assert "sheet.offsetWidth*0.3" in js and "* esqFeel.K.close" in js and "dy < -esqFeel.K.full" in js
    assert "e.key==='Escape'" in js and "if(!det)return" in js
    css = _css()
    assert ".sheet.sdet{" in css and "height:58vh" in css and ".sheet.sdet.full{height:92vh" in css
    assert "cubic-bezier(0.05,0.7,0.1,1)" in css.split(".sheet.sdet{")[1].split("}")[0]


def test_engine_tap_and_long_press_open_the_detail_sheet():
    """탭(8px 안에서 뗌)·길게 누르기(T.hold 동안 8px 안) → 상세 시트. 화면 스크립트는 행 고르는 법만 알려 준다(`detail`)."""
    js = ui.SWIPE_JS
    assert "detail:detail" in js and "T.hold" in js and "esqSheet" in js
    assert "'a,button,form,summary,input,select,textarea,label,details'" in js   # 탭은 단추·링크·폼·summary 밖에서만
    assert "S.detail(" not in ui.NEXT_JS          # 지금 손댈 것 행도 공용 행 → 판 부품이 건다(#2349) — 옛 `.nx`·`.nw-c` 두 줄은 없다
    # 맡길 거리·할 일·비서 행은 공용 행 → 판 부품(이슈 #2308)이 한 번에 알린다 — 주 동작은 맨 아래 채운 단추, 나머지는 글 줄
    assert ("S.detail('body','.rp-row',{title:'.rp-t',meta:'.rp-tail',extra:'.rp-info',acts:'',menu:UNITS,"
            "\n                                            primary:'[data-rp-primary]',lines:true,") in ui.ROWPANEL_JS
    assert "S.detail(" not in ui.DELEGATE_JS and "S.detail(" not in ui.TODOS_JS
    assert "c.primary&&el.matches(c.primary)" in js and "foot.className='sd-foot'" in js


def test_engine_hints_once_per_session_and_pages_only_issue_faces():
    """첫 행 힌트는 세션당 한 번(`sw-hint`)이고 동작 줄이기면 건너뛴다. 「지금」 묶음 서브탭 줄은 그 묶음과 함께 걷혔고(#20145 판 2)
    화면 넘기기는 이슈 정보·대화 면(`nav.faces[data-iid]`, 이슈 #20111)이 쓴다 — 칩 줄이 없으면 `neighbour` 가 면을 읽는다.
    넘기기가 켜진 화면의 body touch-action(`html.sw-page body`)도 그래서 남는다."""
    js = ui.SWIPE_JS
    for needle in ("ssGet('sw-hint')", "ssSet('sw-hint','1')", "if(still()||!phone()||ssGet('sw-hint'))return;", "hint:hint"):
        assert needle in js, needle
    assert "var row=chipRow();if(!row)return faceNext(dir);" in js and "function faceNext(dir){" in js
    assert "html.sw-page body{touch-action:pan-y;touch-action:pan-y pinch-zoom}" in _css()


def test_no_own_pull_marker_and_rows_do_one_thing():
    """「지금」 화면의 당기기 주인 표식(`[data-own-ptr]`)과 첫 행 힌트는 그 쪽과 함께 걷었다(#20145 판 2) — next.js·sheet.js 에
    남은 갈래가 없다. 메뉴 시트를 열 때 남은 상세 상태를 지운다."""
    js = ui.NEXT_JS
    assert "S.detail(" not in js                  # 행 → 판 부품(web/rowpanel.js)이 `.rp-row` 전부에 건다(#2349)
    assert "querySelector('[data-own-ptr]')" not in js and "S.hint(" not in js
    assert "querySelector('[data-own-ptr]')" not in ui.SHEET_JS
    assert ui.SHEET_JS.count("det = null; hold = null;") >= 2


# ── 최종 브랜치 리뷰(I1~I5·Minor) — 행동은 tests/live/gestures.mjs 가 잰다(⑯~⑲), 여기는 글자 그물 ──────────────────────

def test_pending_action_is_sent_before_our_own_navigation():
    """I4 — 떠나는 중(pagehide)의 beacon 은 잃을 수 있다. 우리가 일으키는 이동(화면 넘기기·링크 누름·폼 제출)은 문서가 살아
    있을 때 보낸다. fetch 길(타이머·바로)은 keepalive 다 — 「지금 보내기」 직후 떠나면 보통 fetch 는 연결을 맺다 거둬진다. 리다이렉트를
    끝까지 따라 「저장됨」에 닿는 것은 실제 콘솔에서 쟀다(이슈 #20024)."""
    js = ui.SWIPE_JS
    # 보내자마자 떠나도 잃지 않는다(이슈 #20024) — 선택은 #20293 판 2 의 JSON 답 모드가 머리를 얹으려 변수 `o2` 로 뺐다
    assert "var o2={method:'POST',credentials:'same-origin',body:q.data,redirect:'follow',keepalive:!q.plain&&small(q.data)};" in js
    assert "fetch(q.action,o2).then(" in js
    assert "})).then(function(){if(p.face)faceGo(p.href);else{leave();location.assign(p.href);}});" in js     # 넘어가는 스프링 끝에
    assert "window.addEventListener('click',function(e){\n    if((!pend&&!going.length)||e.defaultPrevented" in js
    assert "if(leaves(e.target.closest('a[href]'),e))leave();" in js
    assert "window.addEventListener('submit',function(e){\n    if((!pend&&!going.length)||e.defaultPrevented)return;" in js


def test_zoomed_viewport_marks_sw_zoom_on_resize():
    """I5 — 확대한 동안 가로 손짓은 확대된 화면을 옮기는 몫이다. `sw-zoom` 표식(행 touch-action 떼기)을 visualViewport
    resize 때마다 확대 여부로 다시 붙이거나 뗀다. 행동은 gestures.mjs ⑲r 가 잰다, 여기는 글자 그물."""
    js = ui.SWIPE_JS
    assert "function zoomed(){var v=window.visualViewport;return !!(v&&v.scale>1.01);}" in js
    assert "visualViewport.addEventListener('resize',pageMark)" in js


def test_rows_leave_pinch_and_zoomed_pan_to_the_browser():
    """행 위에서 시작한 두 손가락 확대는 브라우저 몫이고(`pinch-zoom`), 확대한 동안은 행 밀기를 시작하지 않으며
    행의 touch-action 도 뗀다(`sw-zoom`) — 넘기기의 I5 와 같은 규칙을 행에도. 옛 `.nx-row` 의 `pan-y` 가 남으면
    확대한 동안 다음 할 일 행 위의 가로 이동이 막힌다."""
    js = ui.SWIPE_JS
    css = _css()
    assert "if(zoomed())return;" in js.split("document.addEventListener('pointerdown'")[1]
    assert "h.toggle('sw-zoom',z)" in js
    assert "touch-action:pan-y}\n.nx-row[hidden]" not in css
    nx = [r for r in css.split("}") if r.split("{")[0].strip() == ".nx-row"]
    assert nx and all("touch-action" not in r for r in nx), nx


# ── 결정 판 92%·넘김 멈춤·여러 POST 유예·남은 초 토스트·뒤로 가기(이슈 #2349 Task 2) ─────────────────────

def test_detail_sheet_full_from_row_mark():
    js = ui.SWIPE_JS
    assert "full:!!(d.c.full&&row.matches(d.c.full))" in js                       # 표식 행은 92% 로 연다
    assert "'.sheet [data-dirty]'" in js                                           # 고른 것을 바꿨으면 시트 안 넘김 없음
    assert "S.close('act')" in js                                                  # 동작 때문에 닫혔다고 시트에 알린다


def test_defer_posts_and_countdown():
    js = ui.SWIPE_JS
    assert "o.posts||[{action:form.action" in js and "p.posts" in js
    assert "'{s}'" in js or "/\\{s\\}/" in js
    assert "250" in js


def test_sheet_back_button_closes_detail():
    js = ui.SHEET_JS
    assert "history.pushState({esqSheet:1}" in js and "'popstate'" in js
    assert "how==='act'" in js and "stale" in js
    assert re.search(r"function swapDetail\(html, ?opts\)", js)
    # 시트 위에 쌓인 남의 칸(폰 검색 창 `{sw:1}`)이 걷혀 시트 칸에 내려앉은 뒤로 가기는 시트를 닫지 않는다(#20007 판 3)
    # 그 앞의 `onLow()` 줄은 시트의 칸이 이미 걷힌 때라 따로다(#20863). 동작은 test_sheet_stale_js 가 잰다
    pop = js[js.index("window.addEventListener('popstate'"):]
    pop = pop[pop.index("if (hist && isOpen()) {"):].split("\n", 1)[0]
    assert pop.index("history.state.esqSheet) return;") < pop.index("closeSheet('pop')")


def test_sheet_swap_detail_drops_full_for_plain_detail():
    """리뷰 Minor — 넘김으로 바꿔 낀 상세가 92% 행(결정)이 아니면 `full` 을 뗀다(결정 → 보통 행으로 넘겨도 92% 로 남던 것)."""
    js = ui.SHEET_JS
    body = js[js.index("function swapDetail("):js.index("window.addEventListener('popstate'")]
    assert "if (f) sheet.classList.add('full'); else if (rowFull) sheet.classList.remove('full');" in body
    assert "rowFull = f;" in body
    # 재리뷰 — 사람이 끌어 올린 92%(행 표식 없이 켠 full)는 넘겨도 남는다: openDetail 이 행 표식 여부를 기억한다
    assert "sheet.classList.toggle('full', !!opts.full); rowFull = !!opts.full;" in js
    assert "sheet.classList.toggle('full'" not in body


def test_next_js_targets_the_now_todo_section():
    """#2349 Task 6 — 지금 선택자는 손댈 것 절(`.nw-todo`)의 공용 행. 더 보기·봤음·밀기·힌트·다시 받기가 새 꼴을 걷고, 이슈 상세
    머리 한 줄(`.nx-line`)의 봤음 처리는 그대로다."""
    js = ui.NEXT_JS
    for needle in ("S.bind('.nw-todo'", "window.nxRefetch=refetch",
                   "'.nw-todo [data-more],.nw-c [data-more]'", ".rp-row[data-kind=\"'+k+'\"][hidden]", "form.closest('.rp-row')",
                   "recentAdd(iid,'seen',{prev:prev})", "document.querySelector('.nw-todo[data-src]')",
                   "form.closest('.nw-todo')||form.closest('.nx-line')", "matches('form[data-seen]')"):
        assert needle in js, needle
    assert "S.detail('.nx'" not in js and ".nx-row" not in js and "'.nx'" not in js


# ── 당겨서 새로고침 두 벌(이슈 #20186 Task 2) — 80px 문턱 신호와 놓은 뒤 스프링, 판정은 그대로 ─────────────────────

def _pull_sheet():
    """셸 당기기의 세 자리 — 표시·판정 도우미, 터치 이어받기, 손을 뗀 자리(endAll)."""
    js = ui.SHEET_JS
    a = js[js.index("  var pd = null, ptrEl"):js.index("  function ptrFire(){")]
    b = js[js.index("  function ptrTouch(){"):js.index("  function mine(state, id)")]
    c = js[js.index("  function endAll(e){"):js.index("  function cancel(e){")]
    return a, b, c


def test_pull_uses_feel_cross_at_80():
    """셸 당기기는 문턱 신호를 `esqFeel.cross(` 로 내고, 문턱은 `esqFeel.K.pull` 한 곳에서 읽는다 — 당기기 자리에 맨숫자 80 이 없다.
    판정은 손가락 거리가 문턱을 「넘으면」 — 신호와 판정이 같은 식(`ptrOver`)을 본다. 「지금」 화면 띠(next.js)는 그 쪽과 함께
    걷었다(#20145 판 2) — next.js 에는 당기기도 `esqSwipe.T` 읽기도 없다."""
    assert "nx-ptr" not in ui.NEXT_JS and "function plMove(" not in ui.NEXT_JS
    assert not re.search(r"\bT\.", ui.NEXT_JS) and "T=S.T" not in ui.NEXT_JS
    a, b, c = _pull_sheet()
    assert "function ptrOver(d){ return d > esqFeel.K.pull; }" in a
    assert "esqFeel.cross(ptrEl, ptrOver(dy));" in a
    assert "Math.min(1, dy / esqFeel.K.pull)" in a
    for part in (a, b, c):
        assert not re.search(r"\b80\b", part)
    assert "if (pd && pd.touch) { if (ptrOver(pd.d)) ptrFire(); else ptrReset(); pd = null; }" in b
    assert "if (mine(pd, id)) { if (ptrOver(pd.d)) ptrFire(); else ptrReset(); pd = null; }" in c


def test_pull_release_springs():
    """놓은 뒤 접힘은 CSS `transition` 이 아니라 `esqFeel.glide`(수 하나를 스프링으로 — 움직임 줄이기·Motion 없음이면 바로)다.
    셸 동그라미는 표시 거리를 0 까지 굴린 뒤 inline 꼴을 지운다. 새 당기기가 되감기 도중에 오면 되감기를 멈춘다."""
    a, _, _ = _pull_sheet()
    reset = a[a.index("  function ptrReset(){"):]
    assert "esqFeel.glide(from, 0, ptrDraw)" in reset and "transition" not in a
    assert "if (ptrBack) { ptrBack.stop(); ptrBack = null; }" in a[a.index("  function ptrSet(dy){"):]
    # 되넘음 신호(진동 5ms)는 손가락이 문턱 아래로 돌아올 때만 — 걷기·발동은 표식을 조용히 뗀다
    assert "ptrEl.classList.remove('spin', 'crossed');" in reset


def test_pull_crossed_starts_the_icon_spinning():
    """80px 를 넘는 순간 아이콘이 돌기 시작한다(설계 2.3) — 셸 동그라미, 움직임 줄이기면 돌지 않고 색·크기만. 「지금」 띠 꼴은
    그 쪽과 함께 걷었다(#20145 판 2)."""
    css = _css()
    assert ".ptr.crossed .msr{animation:ptrspin .8s linear infinite}" in css and ".nx-ptr" not in css
    assert "@keyframes ptrspin" in css
    assert re.search(r"@media \(prefers-reduced-motion:reduce\)\{[^{}]*\.ptr\.crossed \.msr\{animation:none\}", css)


# ── 이슈 #20186 Task 8 — 행 밀기 판정을 Motion drag(`esqFeel.drag`)로 ───────────────────────────────────────────
# 누를 때 묶고 손짓 끝에 푼다 · 놓은 속도로 튕김 · 다시 잡기 · 문턱 신호 · 길게 누르기 진행 · 토스트 들고 남.
# node 대역은 Motion 이 없어 `esqFeel` 의 대체 경로(포인터 표본)로 돈다 — Motion 경로는 사본 콘솔 하네스가 잰다.

_ROW = r"""
W.phone = true;
W.hook = function(win){ var EF = win.esqFeel, d = EF.drag; W.binds = [];
  EF.drag = function(el, o){ var b = {el: el, o: o, undone: 0}; W.binds.push(b); var u = d(el, o); return function(){ b.undone++; u(); }; }; };
var S = boot(SRC), root = W.body, row = new El('DIV');
row.isConnected = true; root.appendChild(row);
row.closest = function(sel){ return sel === '.r' ? row : sel === 'body' ? root : null; };
row.contains = function(x){ return x === row; };
row.getBoundingClientRect = function(){ return {width: 300}; };
W.ran = 0;
S.bind('body', '.r', function(r, dir){ return dir === 'l' ? {label: '봤음', icon: 'done', cls: 'go', run: function(){ W.ran++; }} : null; });
function ev(x, y, o){ var e = {isPrimary: true, pointerId: 1, pointerType: 'touch', button: 0, clientX: x, clientY: y, target: row};
  for (var k in (o || {})) e[k] = o[k]; return e; }
/* 진짜 DOM 차례 — 문서 잡기 단계(엔진) 다음 행(대체 경로 drag 의 귀) */
function fire(type, e){ (W.doc.listeners[type] || []).forEach(function(f){ f(e); }); (row.listeners[type] || []).slice().forEach(function(f){ f(e); }); }
function bands(){ return root.children.filter(function(c){ return /sw-bg/.test(c.className || ''); }).length; }
function F(){ return W.win.esqFeel.follow(row, 'x'); }
"""


def test_swipe_binds_drag_on_press_and_unbinds_at_end():
    """문서 잡기 단계 pointerdown 에서 `esqFeel.drag(행,{axis:'x'})` 를 한 번 묶고(막힌 쪽 한계 0), 손짓 끝(pointerup·pointercancel —
    끌기 없는 누름도)의 다음 틱에 푼다. 끝을 못 받은 채 다음 누름이 오면 앞 묶음을 먼저 걷는다(묶음이 쌓이지 않는다)."""
    r = _swipe(_ROW + """
      fire('pointerdown', ev(100, 10));
      var b0 = W.binds[0], first = {n: W.binds.length, axis: b0.o.axis, min: b0.o.min, max: b0.o.max, ghost: !!b0.o.follow && b0.o.follow !== F()};
      fire('pointerup', ev(100, 10)); var sync = b0.undone; W.advance(0); var tick = b0.undone;
      fire('pointerdown', ev(100, 10)); fire('pointercancel', ev(100, 10)); W.advance(0); var cancel = W.binds[1].undone;
      fire('pointerdown', ev(100, 10)); fire('pointerdown', ev(100, 10));
      var stacked = W.binds.map(function(b){ return b.undone; });
      return {first: first, sync: sync, tick: tick, cancel: cancel, stacked: stacked};""")
    assert r["first"] == {"n": 1, "axis": "x", "min": None, "max": 0, "ghost": True}   # Motion 은 그림자 값을 끈다(①c)
    assert r["sync"] == 0 and r["tick"] == 1          # 걷기는 다음 틱 — 대체 경로 onEnd 가 행의 pointerup 을 받은 뒤
    assert r["cancel"] == 1
    assert r["stacked"] == [1, 1, 1, 0]               # 셋째 누름의 묶음은 넷째 누름이 묶기 전에 걷었다


def test_swipe_edge_checked_before_binding():
    """왼쪽 가장자리 20px(`K.edge`) 안의 누름은 묶지 않는다(OS 뒤로 가기 몫) — 묶은 뒤에 거르면 Motion 은 이미 끌기를 받는다."""
    js = ui.SWIPE_JS
    down = js[js.index("/* ── 행 밀기"):js.index("s.unbind=EF.drag(row,")]
    for g in ("if(!e.isPrimary){if(sw)sw.dead=true;return;}", "if(!phone()||(e.pointerType==='mouse'&&e.button!==0))return;", "if(e.clientX<T.edge)return;",
              "esqSheet.isOpen())return;", "if(zoomed())return;", "if(owned(e.target))return;"):
        assert g in down, g
    r = _swipe(_ROW + """
      fire('pointerdown', ev(10, 10)); var edge = W.binds.length; fire('pointerup', ev(10, 10));
      W.phone = false; fire('pointerdown', ev(100, 10)); var desk = W.binds.length; fire('pointerup', ev(100, 10));
      W.phone = true; fire('pointerdown', ev(100, 10, {pointerType: 'mouse', button: 2})); var right = W.binds.length;
      return [edge, desk, right];""")
    assert r == [0, 0, 0]


def test_swipe_yields_to_the_stage_edge_claim():
    """폰 단계 껍데기의 가장자리 끌기가 표지(`wdStageEdge`)를 단 누름은 행 밀기를 묶지 않는다(이슈 #20200 판 2 — 한 손짓 = 한 단계).
    표지 없는 누름(껍데기 끔·단계 1)은 20px 밖이면 종전대로 묶는다."""
    r = _swipe(_ROW + """
      fire('pointerdown', ev(25, 10, {wdStageEdge: true})); var claimed = W.binds.length; fire('pointerup', ev(25, 10));
      fire('pointerdown', ev(25, 10)); var off = W.binds.length; fire('pointerup', ev(25, 10));
      return [claimed, off];""")
    assert r == [0, 1]


def test_swipe_unbinds_on_detach():
    """끄는 중 조각이 행을 다시 그려 행이 문서에서 떨어지면 그 자리에서 묶음을 걷고 띠를 치운다 — 실행·요청 없음."""
    r = _swipe(_ROW + """
      fire('pointerdown', ev(150, 10)); fire('pointermove', ev(120, 11)); fire('pointermove', ev(100, 11));
      var on = {bands: bands(), x: F().get()};
      row.isConnected = false; fire('pointermove', ev(90, 11));
      var gone = {undone: W.binds[0].undone, bands: bands()};
      fire('pointerup', ev(90, 11)); W.advance(2000);
      return {on: on, gone: gone, ran: W.ran, undone: W.binds[0].undone};""")
    assert r["on"] == {"bands": 1, "x": -50}
    assert r["gone"] == {"undone": 1, "bands": 0}      # 다음 틱을 기다리지 않는다
    assert r["ran"] == 0 and r["undone"] == 1


def test_swipe_direction_waits_for_8px_and_vertical_kills():
    """방향은 엔진의 8px 판정이다(대체 경로 drag 는 축 잠금이 없다) — 8px 전에는 행이 안 움직이고, 처음 8px 가 세로면 그 손짓은
    끝까지 행을 움직이지 않으며(행 transform 을 한 번도 쓰지 않는다 — Motion 은 문서 밖 그림자 값을 끈다) 띠도 실행도 없다."""
    r = _swipe(_ROW + """
      fire('pointerdown', ev(150, 10)); fire('pointermove', ev(145, 10)); var early = F().get();
      fire('pointermove', ev(140, 10)); var late = F().get(); fire('pointerup', ev(140, 10)); W.advance(2000); await flush();
      var cleared = bands();
      row.style = {}; fire('pointerdown', ev(150, 10)); fire('pointermove', ev(147, 20)); fire('pointermove', ev(20, 22));
      var vert = {x: F().get(), bands: bands(), wrote: row.style.transform || ''}; fire('pointerup', ev(20, 22)); W.advance(2000); await flush();
      return {early: early, late: late, cleared: cleared, vert: vert, ran: W.ran};""")
    assert r == {"early": 0, "late": -10, "cleared": 0, "vert": {"x": 0, "bands": 0, "wrote": ""}, "ran": 0}


def test_swipe_commit_runs_after_spring_and_tap_after_release_settles():
    """문턱(행 폭 50%) 넘어 놓으면 진동 뒤 밀려 나간 스프링 끝에 `run` 한 번. 문턱 아래로 천천히 놓으면 제자리 끝에 띠를 걷고
    밀기 전 style 글로 — 되돌아가는 도중의 탭(끌기 없음)도 행을 도중에 세워 두지 않는다(Motion 경로 -165px 사고의 그물 —
    Motion 경로는 사본 콘솔 M3 가 잰다)."""
    r = _swipe(_ROW + """
      fire('pointerdown', ev(250, 10)); fire('pointermove', ev(200, 10)); fire('pointermove', ev(140, 10)); W.advance(150);
      fire('pointermove', ev(135, 10)); W.advance(150); fire('pointermove', ev(130, 10)); W.advance(150);
      fire('pointerup', ev(130, 10)); W.advance(0); await flush();
      var mid = {ran: W.ran, bands: bands()};
      W.advance(100); fire('pointerdown', ev(250, 10)); fire('pointerup', ev(250, 10)); W.advance(0); await flush();
      W.advance(1000); await flush();
      var back = {ran: W.ran, bands: bands(), x: F().get(), style: row.getAttribute('style')};
      W.vib = [];
      fire('pointerdown', ev(250, 10)); fire('pointermove', ev(150, 10)); fire('pointermove', ev(60, 10)); W.advance(150);
      fire('pointermove', ev(50, 10)); W.advance(150); fire('pointerup', ev(50, 10)); W.advance(0); await flush();
      var out = {ran: W.ran, vib: W.vib.slice()}; W.advance(1000); await flush();
      return {mid: mid, back: back, out: out, done: {ran: W.ran, bands: bands(), x: F().get()}};""")
    assert r["mid"] == {"ran": 0, "bands": 1}                          # 120px(40%) 천천히 — 제자리로 가는 중
    assert r["back"] == {"ran": 0, "bands": 0, "x": 0, "style": None}  # 끝에 띠를 걷고 밀기 전 style 글(없음)로
    assert r["out"]["ran"] == 0 and r["out"]["vib"][-1] == 10          # 실행은 밀려 나간 스프링 끝, 놓을 때 진동
    assert r["done"] == {"ran": 1, "bands": 0, "x": -300}


def test_second_finger_kills_row_swipe_without_running():
    """두 손가락은 글자 크기 몫이다(이슈 #20394 판 2) — 뿌리 `vz-pinch` 가 브라우저 확대를 꺼 브라우저가 pointercancel 로 손짓을 가져가
    주지 않으니, 밀던 행에 둘째 손가락이 닿으면 실행 없이 제자리로 간다. 같은 손짓을 둘째 손가락 없이 하면 실행된다(대조)."""
    r = _swipe(_ROW + """
      fire('pointerdown', ev(250, 10)); fire('pointermove', ev(150, 10)); fire('pointermove', ev(60, 10)); W.advance(150);
      fire('pointerdown', ev(260, 40, {isPrimary: false, pointerId: 2}));
      fire('pointermove', ev(50, 10)); W.advance(150); fire('pointerup', ev(50, 10)); W.advance(0); await flush();
      W.advance(1000); await flush();
      var two = {ran: W.ran, bands: bands(), x: F().get()};
      fire('pointerdown', ev(250, 10)); fire('pointermove', ev(150, 10)); fire('pointermove', ev(60, 10)); W.advance(150);
      fire('pointermove', ev(50, 10)); W.advance(150); fire('pointerup', ev(50, 10)); W.advance(0); await flush();
      W.advance(1000); await flush();
      return {two: two, one: W.ran};""")
    assert r["two"] == {"ran": 0, "bands": 0, "x": 0}
    assert r["one"] == 1


def test_swipe_fling_uses_release_velocity():
    """튕김은 놓는 순간 속도(`onEnd` 의 v — Motion `info.velocity`, 대체 경로는 최근 100ms 표본)다 — 누른 때부터의 평균이 아니다.
    속도는 민 쪽과 같은 부호여야 한다."""
    js = ui.SWIPE_JS
    assert "Date.now()-s.t" not in js and "Date.now()-p.t" not in js and ",t:Date.now()" not in js
    assert "(a>=s.w*T.swipe||(pos*v>0&&Math.abs(v)>=T.flingV&&a>=T.flingMin))" in js
    assert "(p.dx*v>0&&Math.abs(v)>=T.flingV&&d>=T.flingMin)" in js   # 화면 넘기기(이슈 면)도 놓는 순간 속도
    assert "onEnd:function(off,v){" in js
    r = _swipe(_ROW + """
      fire('pointerdown', ev(250, 10)); fire('pointermove', ev(240, 10)); fire('pointermove', ev(170, 10));
      W.advance(300); fire('pointermove', ev(170, 10)); W.advance(150); fire('pointerup', ev(170, 10)); W.advance(1000); await flush();
      var slow = W.ran;
      fire('pointerdown', ev(250, 10)); fire('pointermove', ev(240, 10)); W.advance(30); fire('pointermove', ev(200, 10));
      W.advance(30); fire('pointermove', ev(170, 10)); fire('pointerup', ev(170, 10)); W.advance(1000); await flush();
      return {fast: W.ran - slow, slow: slow};""")
    assert r == {"fast": 1, "slow": 0}                                 # 80px(27%) — 빨리 놓으면 튕김, 멈췄다 놓으면 제자리


def test_swipe_regrab_and_crossing_signal():
    """다시 잡기는 같은 행의 `follow` 하나(WeakMap)라 그 자리에서 이어진다 — 띠는 앞 손짓 것을 그대로 쓴다. 되돌아가는 행을
    누르면(끌기 전) 손가락 밑에 잡는다. 문턱을 넘나들 때 띠에 `esqFeel.cross`(넘을 때 진동 10·되넘을 때 5, `crossed`) — 놓은 뒤
    지울 때는 진동 없이 뗀다."""
    js = ui.SWIPE_JS
    assert "if(r){F.stop();s.caught=true;}" in js
    assert "EF.cross(s.bg,on);" in js and "classList.remove('ready','crossed')" in js
    assert "if(r&&r.out)return;" in js                                 # 밀려 나가는 중인 행은 실행을 기다린다 — 다시 묶지 않는다
    r = _swipe(_ROW + """
      W.vib = [];
      function bg(){ return root.children.filter(function(c){ return /sw-bg/.test(c.className || ''); })[0]; }
      fire('pointerdown', ev(250, 10)); fire('pointermove', ev(200, 10)); fire('pointermove', ev(90, 10));
      var cross = {on: bg().classList.contains('crossed'), ready: bg().classList.contains('ready'), vib: W.vib.slice()};
      fire('pointermove', ev(200, 10));
      var back = {on: bg().classList.contains('crossed'), vib: W.vib.slice()};
      W.advance(200); fire('pointerup', ev(200, 10)); W.advance(0); await flush();
      var first = bg(), vib = W.vib.length;
      W.advance(100); fire('pointerdown', ev(250, 10)); fire('pointermove', ev(240, 10)); fire('pointermove', ev(230, 10));
      var regrab = {bands: bands(), same: bg() === first, x: F().get()};
      fire('pointerup', ev(230, 10)); W.advance(2000); await flush();
      return {cross: cross, back: back, vibAfterRelease: W.vib.length - vib, regrab: regrab, end: {x: F().get(), bands: bands()}};""")
    assert r["cross"] == {"on": True, "ready": True, "vib": [10]}
    assert r["back"] == {"on": False, "vib": [10, 5]}
    assert r["vibAfterRelease"] == 0
    assert r["regrab"] == {"bands": 1, "same": True, "x": -20}
    assert r["end"] == {"x": 0, "bands": 0}


def test_swipe_long_press_shows_hold_progress():
    """행 길게 누르기 — 지금 타이머(`K.hold`)가 발동하고 `esqFeel.hold(행)` 진행을 함께 시작한다. 8px 넘음·놓음·취소에
    `cancel()`(되감기), 발동하면 `end()`."""
    js = ui.SWIPE_JS
    down = js[js.index("var me={row:hit.row"):js.index("tp=me;")]
    assert "me.H=EF.hold(hit.row);" in down and "H.end();" in down and "},T.hold);" in down
    assert js.count("unhold(tp)") >= 3                                  # 움직임·놓음·clearTp(새 누름·취소)


def test_toast_enters_and_leaves():
    """되돌리기 토스트는 `esqFeel.enter` 로 들어오고, 시간이 다 되거나 되돌리면 `leave` 끝에 지운다. 새 토스트가 옛 것을 걷을
    때는 기다리지 않고 바로 지운다."""
    js = ui.SWIPE_JS
    assert "document.body.appendChild(t);toastEl=t;EF.enter(t);" in js
    assert "EF.leave(t).then(function(){t.remove();" in js
    r = _swipe("""
      var S = boot(SRC); S.toast('하나', function(){}); var one = W.toastEl();
      S.toast('둘'); var swapped = W.body.children.length;
      W.advance(10000); var still = W.body.children.length; await flush();
      return {swapped: swapped, still: still, after: W.body.children.length, one: one.parentNode === null};""")
    assert r == {"swapped": 1, "still": 1, "after": 0, "one": True}
