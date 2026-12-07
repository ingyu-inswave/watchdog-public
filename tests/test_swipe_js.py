"""공통 밀기 엔진 `web/swipe.js`(이슈 #1229 Task 1) — 글자 단언.

밀기의 실행 결과(문턱·튕김·세로 포기·조각 갈아 끼움 취소·폰 문맥 마우스)는 `tests/live/gestures.mjs` 가 브라우저에서 잰다.
여기는 손맛 값이 한 곳에 있고, 쓰는 쪽보다 엔진이 먼저 실리며, 리포트 행이 엔진을 쓰는지를 잰다.
"""
import os
import re

import delegate_view
from helpers import media_block
import now_view
import ui

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _css():
    with open(os.path.join(HERE, "web", "shell.css"), encoding="utf-8") as f:
        return f.read()


def test_feel_constants_live_in_swipe_js():
    """손맛 값 표(결정 30~33) 그대로 + 길게 누르기 500ms(새 값)."""
    m = re.search(r"var T=\{([^}]*)\};", ui.SWIPE_JS)
    assert m, "swipe.js 에 T 정의가 없다"
    t = m.group(1)
    for kv in ("swipe:0.5", "flingV:120", "flingMin:60", "undo:10000", "dur:300", "slop:8", "edge:20",
               "buzz:10", "hold:500", "pull:80"):
        assert kv in t.split(","), kv
    assert "EASE='cubic-bezier(0.2,0,0,1)'" in ui.SWIPE_JS
    assert "EASE_IN='cubic-bezier(0.05,0.7,0.1,1)'" in ui.SWIPE_JS
    assert "PHONE='(max-width:1179px) and (pointer:coarse)'" in ui.SWIPE_JS


def test_next_js_has_no_own_constants():
    """상수는 한 곳 — next.js 는 `esqSwipe` 에서 읽는다."""
    assert "var T={" not in ui.NEXT_JS and "{swipe:" not in ui.NEXT_JS
    assert "(pointer:coarse)" not in ui.NEXT_JS and "cubic-bezier" not in ui.NEXT_JS
    assert "var S=window.esqSwipe,T=S.T" in ui.NEXT_JS


def test_engine_api_and_pointer_events():
    for name in ("T:T", "PHONE:PHONE", "phone:phone", "still:still", "dur:dur", "buzz:buzz", "EASE:EASE",
                 "EASE_IN:EASE_IN", "bind:bind"):
        assert name in ui.SWIPE_JS, name
    for ev in ("pointerdown", "pointermove", "pointerup", "pointercancel"):
        assert f"addEventListener('{ev}'" in ui.SWIPE_JS, ev
    assert "touchstart" not in ui.SWIPE_JS and "touchmove" not in ui.SWIPE_JS
    # 시작 조건: 주 포인터 · 폰 판정 · 왼쪽 가장자리 비움 / 밀던 행이 문서에서 떨어지면 버린다
    assert "e.isPrimary" in ui.SWIPE_JS and "phone()" in ui.SWIPE_JS and "e.clientX<T.edge" in ui.SWIPE_JS
    assert "!sw.row.isConnected" in ui.SWIPE_JS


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
        # 지금 쪽(#2349 Task 8)은 엔진과 next.js 사이에 행·판(rowpanel)·결정 판(decpanel)이 선다 — 엔진이 여전히 먼저다.
        # f-string 이 줄을 넘어 이어지는 자리(`"` 줄바꿈 들여쓰기 `f"`)는 한 글로 붙여 센다
        joined = re.sub(r'"\s*\n\s*f"', "", text)
        paired += joined.count("<script>{ui.SWIPE_JS}</script><script>{ui.ROWPANEL_JS}</script>"
                               "<script>{ui.DECSEND_JS}</script><script>{ui.DECPANEL_JS}</script><script>{ui.NEXT_JS}</script>")
    assert loads >= 2 and paired == loads
    h = now_view.render_page("T")
    assert h.index(ui.SWIPE_JS) < h.index(ui.NEXT_JS)


def test_band_css_generalised():
    css = _css()
    assert ".nx-sw" not in css
    for sel in (".sw-bg{", ".sw-bg.sw-l{", ".sw-bg.sw-r{", ".sw-bg.sw-go.ready{", ".sw-bg.sw-put.ready{",
                ".sw-bg.sw-open.ready{"):
        assert sel in css, sel
    rule = ("html:not(.sw-zoom) [data-swipe-l],html:not(.sw-zoom) [data-swipe-r]"
            "{touch-action:pan-y;touch-action:pan-y pinch-zoom}")
    # 엔진은 폰 판정에서만 민다 — 행의 touch-action 도 그 블록 안에만 있다(최종 리뷰 Minor: 밖에 있으면 데스크톱 터치 화면의 가로 이동을 막는다)
    assert css.count(rule) == 1 and rule in media_block(css, "@media (max-width:1179px) and (pointer:coarse){")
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
    assert "var mine=toastEl&&toastEl===p.el;" in js and "if(mine)toast(p.o.sentText||'이미 보냈다');" in js
    assert "t.className='toast nx-toast'" in js                     # 요건 카드·봤음과 같은 알림 하나


def test_engine_resolve_throw_kills_gesture_and_band_fits_row():
    js = ui.SWIPE_JS
    assert "try{sw.act=sw.b.resolve(sw.row,sw.dir);}catch(x){sw.act=null;}" in js
    assert "bg.style.left=row.offsetLeft+'px';bg.style.width=row.offsetWidth+'px'" in js


def test_engine_undo_restores_pre_swipe_style():
    """되돌리기는 밀기 전 style 글로 돌린다(밀려 나간 translateX(±100%)·transition·높이를 남기지 않는다)."""
    js = ui.SWIPE_JS
    assert "orig.set(sw.row,sw.row.getAttribute('style'))" in js
    assert "function setCss(row,css){if(!css)row.removeAttribute('style');else row.setAttribute('style',css);}" in js
    assert js.count("settle(s.row)") == 2 and "setCss(row,css);" in js     # 제자리로 돌아와도·되돌려도 밀기 전 글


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


def test_now_page_has_hidden_recent_row_under_next_card():
    """「지금」 손댈 것 자리 바로 아래, 돌고 있음 조각 앞에 「방금 처리」 자리 — 조각 밖이라 다시 받아도 산다."""
    h = now_view.render_page("T")
    i_nx, i_cards = h.index('data-frag="/now/next"'), h.index('data-frag="/now/cards"')
    i_rc = h.index('class="dlg-recent"')
    assert i_nx < i_rc < i_cards
    tag = h[h.rindex("<", 0, i_rc):h.index(">", i_rc)]
    assert " hidden" in tag and 'data-issues="/issues/"' in tag
    # 맡길 거리와 같은 글에 지금 자리 표식(`data-rp="1"`, #2349) 하나를 더했다 — 두 자리가 어긋나지 않게
    assert delegate_view.recent_slot("/").replace(' aria-live', ' data-rp="1" aria-live') in h
    assert "data-rp" not in delegate_view.recent_slot(delegate_view.PATH)        # 맡길 거리 자리는 단추 줄 그대로


def test_recent_row_css_and_number_pulse():
    css = _css()
    for sel in (".dlg-recent{", ".dlg-recent .ln{", ".sw-num{display:inline-block}"):
        assert sel in css, sel


def _path(loc):
    import urllib.parse
    return urllib.parse.urlsplit(loc).path


def test_deferred_success_returns_to_the_swiped_page_and_refusals_do_not(monkeypatch):
    """엔진의 성공 판정(리다이렉트가 민 그 화면 경로로 돌아왔다)이 다섯 동작의 서버 손잡이와 맞나 — 성공은 모두 그 화면
    (「지금」 `/`, 맡길 거리 `/delegate`)으로, 거절은 리다이렉트가 아니거나 `/issues/N` 으로 간다."""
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
    # 대기로(「지금」 멈춤 왼쪽) — 폼 back=/ → `/`
    assert _path(issues.handle_state(iid, {"state": ["open"], "back": ["/"]})[2]) == "/"
    # 보관(「지금」 끊긴 회차 왼쪽) — back=/ → `/`, 나중에(맡길 거리 왼쪽) — back=/delegate → `/delegate`
    day = issues._archive_default()
    assert _path(issues.handle_archive(iid, {"until": [day], "back": ["/"]})[2]) == "/"
    assert _path(issues.handle_archive(iid, {"until": [day], "back": [delegate_view.PATH]})[2]) == "/delegate"
    # 보관 거절(없는 이슈)은 리다이렉트가 아니다
    code, _body, loc = issues.handle_archive(999999, {"until": [day], "back": ["/"]})
    assert code == 404 and not loc
    # 다시 띄우기(back=now) — 성공은 `/`
    assert flow.back_loc({"back": ["now"]}) == "/"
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


def test_recent_done_is_one_shared_script_loaded_first():
    """「방금 처리」 목록·그림은 web/recent_done.js 한 곳(`window.esqRecent`) — 두 화면 스크립트는 `add` 만 부르고, 엔진은 모른다."""
    js = ui.RECENT_DONE_JS
    for needle in ("KEY='dlg-recent'", "window.esqRecent={add:add,draw:draw}", "'/unarchive'", "'/talk'",
                   "l.slice(0,5)", "form input[name=token]", ".dlg-recent form[data-at]"):
        assert needle in js, needle
    assert "window.esqRecent.add(iid,kind,extra)" in ui.NEXT_JS          # 셋째 인자(봤음의 prev — #2349)
    assert "window.esqRecent.add(iid,kind)" in ui.DELEGATE_JS
    for other in (ui.NEXT_JS, ui.DELEGATE_JS):
        assert "dlg-recent'" not in other and "sessionStorage" not in other.split("function recentAdd")[1][:200]
        assert "function drawRecent" not in other and "/unarchive" not in other
    assert "dlg-recent" not in ui.SWIPE_JS and "esqRecent" not in ui.SWIPE_JS      # 엔진은 이슈 뜻을 모른다
    h = now_view.render_page("T")
    assert (f"<script>{ui.RECENT_DONE_JS}</script><script>{ui.SWIPE_JS}</script><script>{ui.ROWPANEL_JS}</script>"
            f"<script>{ui.DECSEND_JS}</script><script>{ui.DECPANEL_JS}</script><script>{ui.NEXT_JS}</script>") in h


def test_sheet_exports_detail_api_without_touching_the_menu_sheet():
    """상세 시트 API(Task 4) — `window.esqSheet = {open, swap, close, isOpen}`. 메뉴 시트는 그대로 두고 상세 표식(`sdet`)일 때만
    58%·92% 단계, 시트 안 좌우 넘김 문턱 시트 폭 30%, 아래로 25%·튕김 닫기, Esc 가 붙는다."""
    js = ui.SHEET_JS
    assert "window.esqSheet={open:openDetail,swap:swapDetail,close:closeSheet,isOpen:isOpen,owned:owned};" in js
    assert "sheet.offsetWidth*0.3" in js and "h*0.25" in js and "dy<-24" in js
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


def test_engine_pages_the_now_group_chips_and_hints_once_per_session():
    """「지금」 서브탭 넘기기(Task 5) — `[data-subnav="/"]` 줄의 켜진 칩 앞·뒤로만(다른 묶음은 안 켠다), 끝 칩 쪽은 1/3,
    화면 폭 50%·튕김이면 dur() 뒤 `location.assign`. 왼쪽 20px·그 방향 표식 행·입력·시트·토스트는 비운다.
    힌트는 세션당 한 번(`sw-hint`)이고 동작 줄이기면 건너뛴다."""
    js = ui.SWIPE_JS
    for needle in ("PAGED=['/']", "'[data-subnav=\"'+PAGED[0]+'\"]'", "a.chip[href]", "pg.dx/3", "window.innerWidth*T.swipe",
                   "location.assign(p.href)", "e.clientX<T.edge", "closest('[data-swipe-'+pg.dir+']')", ".sheet,.sheetscrim,.toast",
                   "ssGet('sw-hint')", "ssSet('sw-hint','1')", "if(still()||!phone()||ssGet('sw-hint'))return;", "hint:hint"):
        assert needle in js, needle
    assert "html.sw-page body{touch-action:pan-y;touch-action:pan-y pinch-zoom}" in _css()


def test_detail_sheet_only_on_the_now_page_and_rows_do_one_thing():
    """고침 1회차 — 상세 시트는 「지금」 화면(`[data-own-ptr]`)에서만 건다(next.js 를 함께 싣는 이슈 상세에는 없다).
    돌고 있음 행 탭은 상세 시트 하나 — now.js 의 ⋯ 메뉴 펼침은 폰 판정이고 시트가 있으면 비킨다(delegate.js 와 같은 가드).
    메뉴 시트를 열 때 남은 상세 상태를 지운다."""
    js = ui.NEXT_JS
    assert "var NOW_PAGE=!!document.querySelector('[data-own-ptr]');" in js
    assert "S.detail(" not in js                  # 행 → 판 부품(web/rowpanel.js)이 `.rp-row` 전부에 건다(#2349)
    assert "if(NOW_PAGE)S.hint(" in js
    # 돌고 있음 행도 공용 행 → 판이라(#2349 Task 7·8) now.js 의 ⋯ 메뉴 펼침은 지웠다 — 행 탭이 두 일을 할 자리가 없다
    assert ".nw-row" not in ui.NOW_JS and "details.rowmenu" not in ui.NOW_JS
    assert ui.SHEET_JS.count("det = null; hold = null;") >= 2
    import issues
    assert "data-own-ptr" not in issues.__dict__.get("__file__", "") and "data-own-ptr" not in open(issues.__file__, encoding="utf-8").read()


# ── 최종 브랜치 리뷰(I1~I5·Minor) — 행동은 tests/live/gestures.mjs 가 잰다(⑯~⑲), 여기는 글자 그물 ──────────────────────

def _page_down_listener(js):
    """화면 넘기기의 pointerdown 처리 본문 — `pg` 를 만드는 그 처리 하나."""
    i = js.index("pg={pid:e.pointerId")
    return js[js.rindex("document.addEventListener('pointerdown'", 0, i):i]


def test_paging_skips_the_search_window_dialogs_and_owned_drags():
    """I1 — 검색 창(web/searchwin.js 의 `.sw-layer`·`#sw-sheet`, 본문에 붙는 fixed 층)은 제 가로 넘김(종류 탭)을 쓴다.
    넘기기는 그 층·대화 상자·`html.sw-open` 동안·시트가 아는 끌기 자리(`esqSheet.owned`)에서 시작하지 않는다."""
    js = ui.SWIPE_JS
    skip = js[js.index("PG_SKIP="):js.index("var pg=null")]
    for sel in (".sw-layer", ".sw-sheet", ".sw-sheet-scrim", "[role=dialog]", "dialog", "[aria-modal=true]"):
        assert sel in skip, sel
    down = _page_down_listener(js)
    assert "classList.contains('sw-open'))return;" in down
    assert "t.closest(PG_SKIP)||owned(t)||hscroll(t)" in down
    assert "esqSheet.owned(t)" in js and "owned:owned};" in ui.SHEET_JS


def test_second_pointer_puts_the_paged_body_back():
    """I2 — 넘기던 중 둘째 손가락의 pointerdown 이 `pg` 를 그냥 버리면 본문이 밀린 채 굳는다. 첫 줄에서 제자리로 돌린다."""
    down = _page_down_listener(ui.SWIPE_JS)
    assert "if(pg&&pg.on){var p0=pg;pg=null;pageBack(p0);}else pg=null;" in down
    assert down.index("pageBack(p0)") < down.index("if(!e.isPrimary")
    assert not re.search(r"\{\s*pg=null;", down)   # 옛 첫 줄(돌려놓지 않고 버림)


def test_pending_action_is_sent_before_our_own_navigation():
    """I4 — 떠나는 중(pagehide)의 beacon 은 잃을 수 있다. 우리가 일으키는 이동(화면 넘기기·링크 누름·폼 제출)은 문서가 살아
    있을 때 보낸다. fetch 길(타이머·바로)은 keepalive 다 — 「지금 보내기」 직후 떠나면 보통 fetch 는 연결을 맺다 거둬진다. 리다이렉트를
    끝까지 따라 「저장됨」에 닿는 것은 실제 콘솔에서 쟀다(이슈 #20024)."""
    js = ui.SWIPE_JS
    assert "body:q.data,redirect:'follow',keepalive:!q.plain&&small(q.data)}).then(" in js   # 보내자마자 떠나도 잃지 않는다(이슈 #20024)
    assert "setTimeout(function(){leave();location.assign(p.href);},dur());" in js
    assert "window.addEventListener('click',function(e){\n    if((!pend&&!going.length)||e.defaultPrevented" in js
    assert "if(leaves(e.target.closest('a[href]'),e))leave();" in js
    assert "window.addEventListener('submit',function(e){\n    if((!pend&&!going.length)||e.defaultPrevented)return;" in js


def test_zoomed_viewport_does_not_page_and_releases_touch_action():
    """I5 — 확대한 동안 가로 손짓은 확대된 화면을 옮기는 몫이다. 넘기기를 시작하지 않고, `sw-page` 표식(body touch-action)을
    visualViewport resize 때마다 확대 여부로 다시 붙이거나 뗀다. 행동은 gestures.mjs ⑲ 가 잰다(CDP
    `Emulation.setPageScaleFactor` 2 — 진짜 두 손가락 확대는 아니다), 여기는 글자 그물."""
    js = ui.SWIPE_JS
    assert "function zoomed(){var v=window.visualViewport;return !!(v&&v.scale>1.01);}" in js
    assert "||zoomed())return;" in _page_down_listener(js)
    assert "h.toggle('sw-page',PAGED_HERE&&!z)" in js
    assert "visualViewport.addEventListener('resize',pageMark)" in js
    assert "classList.add('sw-page')" not in js


def test_bfcache_return_restores_the_pre_paging_style():
    """Minor — bfcache 로 돌아오면 밀려 나간 본문을 넘기기 전 style 글로 되돌린다(`transition:none` 이 남지 않게)."""
    js = ui.SWIPE_JS
    show = js[js.index("window.addEventListener('pageshow'"):]
    show = show[:show.index("});") + 3]
    assert "setCss(el,p.css[i])" in show and "transition='none'" not in show
    assert "lastPage=p;" in js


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
    pop = js[js.index("window.addEventListener('popstate'"):]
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
    for needle in ("S.bind('.nw-todo'", '.rp-row[data-swipe-l="seen"]', "window.nxRefetch=refetch",
                   "'.nw-todo [data-more],.nw-c [data-more]'", ".rp-row[data-kind=\"'+k+'\"][hidden]", "form.closest('.rp-row')",
                   "recentAdd(iid,'seen',{prev:prev})", "document.querySelector('.nw-todo[data-src]')",
                   "form.closest('.nw-todo')||form.closest('.nx-line')", "matches('form[data-seen]')"):
        assert needle in js, needle
    assert "S.detail('.nx'" not in js and ".nx-row" not in js and "'.nx'" not in js
