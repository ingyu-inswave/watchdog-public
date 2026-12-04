"""첫 화면 「지금」 그림(이슈 #1214, 판 1 Task 4) — 카드 셋, 멈춤 행 동작, 「끝나면 →」 사슬 줄, 결정·머지 한 줄과
경고, 쪽 골격, 경로 접두(Review Focus 5)."""
import config
import now_view
import sessionlist
from test_flow import NOW


def _m(**kw):
    base = {"ask": [], "stall": [], "run": [], "free": [], "sess": "ok", "note": "", "at": NOW}
    base.update(kw); return base


def _stall_row(iid, stall, *, bg8, stall_min, stall_src="round"):
    return {"iid": iid, "title": f"이슈 {iid}", "free": False, "now": "stall", "stall": stall, "bg8": bg8,
            "stall_min": stall_min, "stall_src": stall_src, "stall_at": "2026-10-02T09:00:00",
            "member_ids": [iid], "bucket": "me" if stall == "cut" else "wait",
            "action": {"kind": "relaunch" if stall == "cut" else "launch", "label": "띄우기", "iid": iid,
                       "bg": bg8, "rid": None, "report": None, "report_iid": None, "dec_iid": None}}


def test_cards_fragment_is_only_the_run_card():
    # 답 기다림·멈춤은 다음 할 일 카드의 갈래로 옮겼다(이슈 #1327 결정 3·4) — 이 조각은 돌고 있음만 그린다
    h = now_view.render_cards(_m(ask=[{"iid": 1}], stall=[{"iid": 2}]), token="T")
    assert "nw-ask" not in h and "nw-stop" not in h and "nw-run" in h and "도는 세션이 없다" in h
    assert h.startswith('<div class="nw-c" data-src="/now/cards"')


def test_pending_shows_one_line_and_refetch():
    h = now_view.render_cards(_m(sess="pending", note=sessionlist.PENDING), token="T")
    assert 'data-refetch="/now/cards"' in h and "모으는 중" in h and "nw-stop" not in h


def test_failed_has_no_refetch():
    h = now_view.render_cards(_m(sess="failed", note=sessionlist.pending_failed(2, "x")), token="T")
    assert "data-refetch" not in h and sessionlist.PENDING_FAIL_TITLE in h


def test_chain_line_compresses_over_five():
    pans = [{"id": 1160 + i, "title": f"[{8 + i}/14] 판 {i}", "auto": True} for i in range(6)]
    h = now_view.chain_html(pans)
    assert h.count('class="s"') == 6 and ">#1161<" in h and "판 0" in h and "판 5" in h and "판 2" not in h
    assert "머지되면 자동 이어 실행" in h and "다음 #1160 외 5판" in h


def test_chain_tail_human_and_last():
    h = now_view.chain_html([{"id": 1150, "title": "[7/7] P5", "auto": False}])
    assert "사람이 띄워야 함" in h and "마지막 판" in h


def test_chain_empty():
    assert now_view.chain_html([]) == ""


def test_side_empty_line():
    assert "비어 있음" in now_view.render_side({"decisions": 0, "merges": 0, "push": 0, "push_err": "", "problems": []})


def test_side_counts_and_unknown_push():
    h = now_view.render_side({"decisions": 2, "merges": 1, "push": None, "push_err": "", "problems": [("슬롯 응답 없음 — 타워 슬롯 2", "/infra")]})
    assert "머지 대기 1" in h and "push 확인 중" in h and 'class="nw-warn"' in h and "비어 있음" not in h
    # 「결정 대기 N」은 걷었다(이슈 #1327 결정 12) — 카드 이름은 「머지·push」
    assert "결정 대기" not in h and "머지·push" in h and "결정·머지" not in h and "account_tree" in h


def test_side_open_decisions_alone_is_empty():
    assert "비어 있음" in now_view.render_side({"decisions": 3, "merges": 0, "push": 0, "push_err": "", "problems": []})


def test_page_and_forms_carry_base_path(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    page = now_view.render_page("T")
    assert 'data-frag="/watchdog/now/cards"' in page and 'data-frag="/watchdog/now/next"' in page


def test_page_skeleton_and_icons():
    h = now_view.render_page("T", added=7)
    assert "<title>관제소 · 지금</title>" in h and 'data-frag="/now/cards"' in h and 'action="/issues/new"' in h
    assert 'name="back" value="/"' in h and "#7 담김" in h and "nw-chips" not in h       # 조각 자리 비면 칩 줄 없음
    # 다음 할 일이 왼쪽 단 맨 위, 그 아래 돌고 있음(이슈 #1327 결정 3)
    assert h.index('data-frag="/now/next"') < h.index('data-frag="/now/cards"')


def test_page_has_no_filled_buttons_outside_empty_state():
    # 「담기」도 테두리 단추다(이슈 #1327 결정 11) — 채운 단추는 빈 상태의 「맡길 거리 고르기」뿐
    h = now_view.render_page("T")
    body = h[h.index('class="nw-grid"'):]
    assert not [c for c in __import__("re").findall(r'class="(btn(?: [^"]*)?)"', body) if "ghost" not in c]


def test_page_toast_after_merge_actions():
    assert "머지 큐에 다시 올렸다" in now_view.render_page("T", nx="retry")
    assert "실패한 머지 요청을 내렸다" in now_view.render_page("T", nx="dismiss")
    assert 'class="toast"' not in now_view.render_page("T", nx="<b>")


def test_page_has_delegate_card_slot_between_cards_and_tokens():     # 맡길 거리 카드 자리(이슈 #1228 D14)
    h = now_view.render_page("T")
    assert 'data-frag="/delegate/card"' in h and h.index('class="nw-l') < h.index('class="nw-dlg') < h.index('class="nw-r')


# ── 눈 확인 라운드 1(시안 ①·proto 대조) ─────────────────────────────────────────

def _run_row(iid, *, kind="work", bg="abcd1234"):
    return {"iid": iid, "title": f"아주 긴 제목 {iid} " * 6, "free": False, "now": "run", "kind": kind, "bg8": bg[:8],
            "n": 1, "gen": 1, "sstatus": "조용함 18분째" if kind == "quiet" else "일하는 중", "cost": "$1.0", "run": "5분째",
            "member_ids": [iid], "bucket": "run", "next": [],
            "action": {"kind": "terminal", "label": "터미널", "iid": iid, "bg": bg, "rid": None, "report": None,
                       "report_iid": None, "dec_iid": None}}


def test_pending_line_is_quiet_not_alert():
    h = now_view.render_cards(_m(sess="pending", note=""), token="T")
    assert h.count("모으는 중") == 1 and "alert" not in h


def test_quiet_dot_does_not_borrow_global_q_class():
    h = now_view.render_cards(_m(run=[_run_row(1149, kind="quiet")]), token="T")
    assert 'class="dot still"' in h and 'class="dot q"' not in h
    css = open(now_view.__file__.replace("now_view.py", "web/shell.css"), encoding="utf-8").read()
    assert ".nw-row .dot.still{" in css


def test_stall_age_and_stamps_do_not_break():
    h = now_view._stall_meta(_stall_row(890, "cut", bg8="abcd1234", stall_min=11 * 1440))
    assert '<span class="nw-nb"><b class="bad">11일째 멈춤</b></span>' in h
    assert '<span class="nw-nb">마지막 세션 ' in h
    h = now_view.render_cards(_m(run=[_run_row(1149, kind="quiet")]), token="T")
    assert '<span class="nw-nb">조용함 18분째</span>' in h


def test_run_row_primary_is_talk_and_terminal_in_menu():
    h = now_view.render_cards(_m(run=[_run_row(1214)]), token="T", ttyd_base="https://tty.example")
    a = h[h.index('class="nw-a"'):]
    menu = a[a.index('class="rmenu"'):]
    before_menu = a[:a.index('<details class="rowmenu"')]
    assert "data-nav-main" in before_menu and "대화 보기" in before_menu and "터미널" not in before_menu
    assert 'class="btn sm ghost nx-b" data-nav-main' in before_menu       # 테두리 단추(이슈 #1327 결정 11)
    assert "터미널" in menu and "대화 보기" not in menu and "data-nav-main" not in menu


def test_run_row_talk_goes_to_the_talk_face_round():
    """「대화 보기」는 이슈 대화 면(이슈 #2245) — bg 를 알면 그 회차 자리(`#s-<bg8>`), 모르면 면만."""
    h = now_view.render_cards(_m(run=[_run_row(1214)]), token="T")
    assert 'href="/issues/1214/talk#s-abcd1234"' in h and "#sessionchat" not in h
    h = now_view.render_cards(_m(run=[_run_row(1214, bg="")]), token="T")
    assert 'href="/issues/1214/talk"' in h


def test_row_title_has_full_title_attribute():
    r = _run_row(1214)
    h = now_view.render_cards(_m(run=[r]), token="T")
    assert f'title="#1214 {r["title"].strip()}"' in h or f'title="#1214 {r["title"]}"' in h


def test_cards_fragment_passes_team_viewer(monkeypatch):
    """팀 모드의 지금 카드는 로그인한 사람 몫만 — 차례별 보기와 같은 `flow_view._viewer()` 를 싣는다(머지 전 리뷰 Important 1)."""
    import flow_view
    import now_model
    seen = {}

    def fake_build(conn, *, now=None, viewer=None):
        seen["viewer"] = viewer
        return _m()
    monkeypatch.setattr(now_model, "build", fake_build)
    monkeypatch.setattr(flow_view, "_viewer", lambda: {"viewer": 11})
    now_view.render_cards_fragment("T")
    assert seen == {"viewer": 11}
    monkeypatch.setattr(flow_view, "_viewer", lambda: {})
    now_view.render_cards_fragment("T")
    assert seen == {"viewer": None}


def test_free_session_href_escapes_bg8():
    import next_action as na
    import next_view as nv
    hit = {"kind": "ask", "iid": None, "title": "", "free": True, "bg": 'ab"<x', "bg8": 'ab"<x', "act": "reply",
           "word": "세션 물음", "wait_min": 1, "q": "", "also": []}
    d = na.decide([hit])
    d["iid"] = None
    h = nv.row_html(d, token="T")
    assert 'ab"<x' not in h and "ab&quot;&lt;x" in h


def test_first_row_border_selector_matches_markup():
    css = open(now_view.__file__.replace("now_view.py", "web/shell.css"), encoding="utf-8").read()
    assert ".nw-row:first-of-type" not in css and ".card-head+.nw-row{border-top:0}" in css


def test_now_page_owns_pull_to_refresh_so_sheet_does_not_reload():
    """폰 「지금」 당기기가 두 번 돌던 결함(리뷰) — sheet.js 의 전체 reload 가 next.js 의 조각 다시 읽기를 이겨
    할 일 입력 값이 날아갔다(결정 20). 화면 뿌리의 표식 하나를 두 스크립트가 같이 본다."""
    import os
    import re
    import ui
    h = now_view.render_page("T")
    assert h.count(" data-own-ptr>") == 1 and '<div class="nw-grid" data-own-ptr>' in h
    # sheet.js — 표식이 있으면 ptr 대기 손짓을 시작하지 않는다(다른 화면은 그대로)
    m = re.search(r"\} else if \((.*?)\) \{\s*(?:/\*.*?\*/\s*)?pend = \{ kind: 'ptr'", ui.SHEET_JS, re.S)
    assert m and "!document.querySelector('[data-own-ptr]')" in m.group(1)
    # next.js — 같은 표식으로 제 당기기를 켠다(표식이 빠지면 둘이 함께 넘어간다)
    assert "function nowPage(){return !!document.querySelector('[data-own-ptr]');}" in ui.NEXT_JS
    # 표식을 내는 화면은 「지금」 하나다
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    owners = [f for f in os.listdir(here) if f.endswith(".py")
              and "data-own-ptr" in open(os.path.join(here, f), encoding="utf-8").read()]
    assert owners == ["now_view.py"]


def test_run_row_has_no_swipe_marks():
    """돌고 있음 행은 밀기를 두지 않는다(이슈 #1229 방향 표)."""
    h = now_view.render_cards(_m(run=[_run_row(1214)]), token="T", ttyd_base="https://tty.example")
    assert "data-swipe" not in h and "data-sw=" not in h


def test_subnav_row_names_its_group_for_screen_paging():
    """「지금」 서브탭 넘기기(이슈 #1229 Task 5) — 서브탭 칩 줄에 그 묶음 경로 `data-subnav`. 넘기기는 `"/"` 줄만 걷는다
    (web/swipe.js). 다른 묶음 줄은 제 경로라 넘기기가 켜지지 않는다."""
    import ui
    assert ui.subnav("/").startswith('<div class="chips" data-subnav="/">')
    assert ui.subnav("/issues").startswith('<div class="chips" data-subnav="/issues">')
    # 지금 화면은 첫 행 힌트를 다음 할 일의 밀 수 있는 행에 건다
    assert "S.hint('.nx .nx-row[data-swipe-r],.nx .nx-row[data-swipe-l]')" in ui.NEXT_JS
