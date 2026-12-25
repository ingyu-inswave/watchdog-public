"""동작 판과 폰 시트의 속(이슈 #20145 1회차 4.3절) — 줄의 차례와 조건(`flow_view.panel_lines`), 맨 아래 채운 단추
(`flow_view.panel_primary`), 흐름 꼴 결정 판(`decision_panel.render(flow=True)`). 판을 여닫고 단추를 바꿔 세우는 것은 web/flow.js 이고
`tests/test_flow_panel_js.py` 가 브라우저로 잰다."""
import re

import pytest
from helpers import LiveConsole, new_issue
from test_flow_page import NOW, _closed, _fact, _issue, _req, _round_end, _rows, _sess
from test_flow_turn import _t, _turn

import decision_panel
import flow
import flow_view as fv
import issues
import sessionlist as sl
import tracker
import ui

CODE = [("코드", "/code/edge/feat-x/changes", "difference"), ("code-server", "/o/i9", "edit"), ("관전", "/live/i9", "remove_red_eye")]


def _keys(row, **kw):
    return [k for k, _h in fv.panel_lines(row, token="T", **kw)]


def _line(row, key, **kw):
    return dict(fv.panel_lines(row, token="T", **kw))[key]


def _names(html):
    """줄의 글 — 아이콘 글자와 오른쪽 덧글을 뺀다."""
    html = re.sub(r'<span class="msr[^>]*>[a-z_0-9]+</span>|<small>.*?</small>|<select.*?</select>', "", html)
    return [re.sub(r"<[^>]+>", "", x).strip() for x in re.findall(r"<(?:a|button|summary)\b[^>]*>(.*?)</(?:a|button|summary)>", html, re.S)]


def _pri(row):
    return fv.panel_primary(row, token="T")


def _run_row(**kw):
    (r,) = _rows([_issue(5, "doing", **kw)], sess=[_sess(5, "work", "working")], sessions={5: (2, "aaaaaaaa")})
    return dict(r, shortcuts=CODE)


# ── 줄의 차례와 조건 ─────────────────────────────────────────────────────────

def test_running_row_lines_in_order_and_talk_is_the_filled_button():
    r = _run_row()
    assert _keys(r) == ["info", "code", "lower", "pin", "asker", "next", "recheck", "archive", "state", "edit", "log", "done"]
    key, html = _pri(r)
    assert key == "talk" and _names(html) == ["대화 열기"] and 'href="/issues/5/talk#s-aaaaaaaa"' in html
    assert _names(_line(r, "info")) == ["정보 열기"] and 'href="/issues/5#info"' in _line(r, "info")
    assert _names(_line(r, "code")) == ["브랜치 코드", "code-server", "관전"]
    assert _names(_line(r, "done")) == ["완료로 — 이슈를 닫는다"] and ui.hidden("state", "done") in _line(r, "done")


def test_phone_sheet_drops_only_the_log_line():
    r = _run_row()
    assert _keys(r, phone=True) == [k for k in _keys(r) if k != "log"]


def test_never_launched_issue_fills_info_and_offers_launch_in_the_info_face():
    (r,) = _rows([_issue(5)])
    assert _pri(r)[0] == "info" and _names(_pri(r)[1]) == ["정보 열기"]
    assert _keys(r) == ["launch", "pin", "asker", "next", "recheck", "archive", "state", "edit", "log", "done"]
    assert _names(_line(r, "launch")) == ["띄우기"] and 'href="/issues/5#launch"' in _line(r, "launch")


def test_done_issue_keeps_reports_and_followups_but_not_done_next_archive():
    rows = _rows([_closed(1), _issue(2)], followups={1: [(2, "부모 연결")]},
                 ffacts={1: _fact(1, "done", rep_n=3, sess_n=2), 2: _fact(2, title="후속 <i>제목</i>")})
    r = next(x for x in rows if x["iid"] == 1)
    assert _pri(r)[0] == "info"
    assert _keys(r) == ["talk", "rep", "fu-2", "pin", "asker", "state", "edit", "log"]
    assert 'href="/issues/1/report/93"' in _line(r, "rep") and "3개 중 최신" in _line(r, "rep")
    assert _names(_line(r, "fu-2")) == ["후속 #2 띄우러 가기"] and "후속 &lt;i&gt;제목" in _line(r, "fu-2")
    (bare,) = _rows([_closed(1)], ffacts={1: _fact(1, "done")})
    assert _keys(bare) == ["pin", "asker", "state", "edit", "log"]            # 리포트도 세션도 없으면 그 줄이 없다
    assert re.findall(r'<option value="(\w+)"', _line(bare, "state")) == ["open", "doing", "hold"]


@pytest.mark.parametrize("kind, first", [("resv", "예약 변경"), ("wait", "예약 취소")])
def test_reserved_row_has_its_window_lines_first_in_the_session_group(kind, first):
    (r,) = _rows([_t(5, _turn(kind, "예약 10-20", day="2026-10-20"))], sessions={5: (1, "aaaaaaaa")})
    assert r["bucket"] == "resv"
    ks = _keys(dict(r, shortcuts=CODE))
    assert ks[:3] == ["info", "resv", "code"] and "launch" not in ks
    assert _names(_line(r, "resv")) == [first, "지금 띄우기"]


def test_relaunch_posts_the_round_and_is_gone_while_a_session_lives():
    (r,) = _rows([_issue(5, "doing")], sess=[_round_end(5)], sessions={5: (1, "d0ne0001")})
    form = _line(r, "launch")
    assert _names(form) == ["다시 띄우기"] and 'action="/sessions/launch"' in form and ui.hidden("s", "d0ne0001") in form
    assert "launch" not in _keys(_run_row())


def test_merge_lines_follow_the_request():
    rows = _rows([_issue(1), _issue(2), _issue(3), _issue(4)],
                 merges=[_req(7, 1, "waiting"), _req(8, 2, "failed"), _req(9, 3, "running")])
    by = {r["iid"]: r for r in rows}
    ok = _line(by[1], "merge")
    assert _names(ok) == ["머지 승인"] and 'action="/merge/7/approve"' in ok and "onsubmit=" in ok and ui.hidden("back", flow.BACK) in ok
    bad = _line(by[2], "merge")
    assert _names(bad) == ["머지 재시도", "게이트 로그"] and 'action="/merge/8/retry"' in bad and 'href="/merge/8/gate"' in bad
    assert _names(_line(by[3], "merge")) == ["게이트 로그"]
    assert "merge" not in _keys(by[4])


def test_queue_repair_row_links_to_its_queue_row_in_panel_and_sheet():
    """머지가 실패했고 그 요청의 수리 세션이 일하는 이슈 행(이슈 #20277)은 판과 폰 시트에 `/merge#mq<큐 번호>` 로 가는 줄이 서고, 꼬리 까닭은
    「머지 큐 수리 중」이다. 게이트 로그·재시도 줄은 그대로다. 수리 세션이 없는 실패 행에는 줄이 없다."""
    rep = dict(_sess(2, "work", "working", bg="bbbbbbbb"), origin="repair", label="merge-8-feat-x")
    rows = _rows([_issue(2), _issue(3)], sess=[rep, _sess(3, "work", "working", bg="cccccccc")],
                 merges=[_req(8, 2, "failed"), _req(9, 3, "failed")])
    by = {r["iid"]: r for r in rows}
    for phone in (False, True):
        line = _line(by[2], "mqrepair", phone=phone)
        assert _names(line) == ["머지 큐 수리 보기"] and 'href="/merge#mq8"' in line
        assert "mqrepair" not in _keys(by[3], phone=phone)
        assert _names(_line(by[2], "merge", phone=phone)) == ["머지 재시도", "게이트 로그"]
    assert fv.tail_text(by[2]) == "머지 큐 수리 중" and fv.tail_text(by[3]).startswith("머지 실패")
    sheet = fv.row_html(by[2], token="T", now=NOW)
    assert 'data-pl="mqrepair"' in sheet and 'href="/merge#mq8"' in sheet            # 폰 시트(행의 숨은 덩이)에도 선다
    assert fv.LINE_GROUP["mqrepair"] == fv.LINE_GROUP["merge"]


def test_permission_row_offers_the_approval_screen():
    r = _run_row()
    r = dict(r, action=dict(r["action"], kind="perm", href="/perm/k1"))
    assert _keys(r)[:2] == ["info", "perm"] and _pri(r)[0] == "talk"
    assert _names(_line(r, "perm")) == [sl.PERM_LABEL] and 'href="/perm/k1"' in _line(r, "perm")


def test_issueless_background_session_has_stop_and_the_session_list():
    (r,) = _rows([], sess=[dict(_sess(None, "work", "working", bg="dddddddd"), stop=True)])
    assert _keys(r) == ["stop"]
    key, html = _pri(r)
    assert key == "sess" and 'href="/sessions?s=dddddddd"' in html
    (plain,) = _rows([], sess=[_sess(None, "work", "working", bg="dddddddd")])
    assert _keys(plain) == []                                      # 사람이 띄운 세션은 화면에서 끄지 않는다


# ── 값을 고르는 줄 ───────────────────────────────────────────────────────────

def test_state_line_offers_the_other_states_and_names_unholding():
    (r,) = _rows([_issue(5, "hold")])
    st = _line(r, "state")
    assert re.findall(r'<option value="(\w+)">([^<]+)</option>', st) == [("open", "보류 풀기"), ("doing", "진행")]
    assert 'action="/issues/5/state"' in st and _names(st) == ["바꾸기"]
    assert "next" not in _keys(r)                                  # 보류는 서버가 「다음으로」를 안 받는다
    (o,) = _rows([_issue(5)])
    assert re.findall(r'<option value="(\w+)"', _line(o, "state")) == ["doing", "hold"]


def test_archive_line_picks_a_day_and_an_archived_issue_gets_one_undo_line():
    (r,) = _rows([_issue(5)])
    arch = _line(r, "archive")
    assert arch.count("<option") == 5 and arch.count(" selected") == 1 and _names(arch) == ["넣기"]
    (a,) = _rows([_issue(5, archived_until="2999-01-01")])
    assert _names(_line(a, "archive")) == ["보관 해제"] and 'action="/issues/5/unarchive"' in _line(a, "archive")


def test_edit_line_shows_the_stored_values():
    (r,) = _rows([_issue(5, "doing", prio="high", size="M", due="2026-12-20")])
    assert "<small>진행 · 높음 · 크기 M · 마감 12-20</small>" in _line(r, "edit") and 'href="/issues/5#ival"' in _line(r, "edit")
    (bare,) = _rows([_issue(5, prio="normal")])
    assert "<small>열림 · 보통 · 크기 미지정</small>" in _line(bare, "edit")


def test_pin_line_says_what_it_does():
    (r,) = _rows([_issue(5, pinned=1)])
    assert _names(_line(r, "pin")) == ["고정 해제"] and ui.hidden("on", "0") in _line(r, "pin")


def _rep_row(unseen):
    """리포트 셋이 달린 닫힌 #1 — `unseen` 은 `_attach_unseen` 이 다는 값(안 본 이슈 번호 목록)."""
    (r,) = _rows([_closed(1)], ffacts={1: _fact(1, "done", rep_n=3, sess_n=2)})
    return dict(r, unseen=unseen)


def test_seen_line_for_unseen_row():
    """안 본 리포트가 있는 행 — 리포트 줄 바로 뒤에 「봤음」(같은 묶음), 첫 안 본 이슈로 보내고 흐름으로 돌아온다(1회차 4.2·4.3절).
    그 뒤에 숨긴 「안 봄으로」도 선다 — 사슬에서 앞 구성원을 본 뒤 다음 구성원의 「봤음」이 서도 앞 구성원을 되돌릴 자리다(리뷰 1회차)."""
    r = _rep_row([1])
    ks = _keys(r)
    assert ks[ks.index("rep"):ks.index("rep") + 3] == ["rep", "seen", "unseen"]
    assert " hidden data-wf-off>" in _line(r, "unseen").split("<input", 1)[0]
    (team,) = _rows([_closed(1)], ffacts={1: _fact(1, "done")})
    assert [k for k in _keys(dict(team, unseen=[1])) if k in ("rep", "seen", "unseen")] == ["seen", "unseen"]   # 리포트 줄이 없어도
    html = _line(r, "seen")
    assert html.startswith('<form data-pl="seen" action="/issues/1/seen" method="post">') and " hidden" not in html.split(">", 1)[0]
    assert _names(html) == ["봤음"] and ui.icon("visibility") in html and ui.hidden("back", flow.BACK) in html
    assert fv.LINE_GROUP["seen"] == fv.LINE_GROUP["rep"] == fv.LINE_GROUP["unseen"]
    assert 'action="/issues/7/seen"' in _line(_rep_row([7, 9]), "seen")      # 사슬 — 첫 안 본 구성원


def test_hidden_unseen_line_for_seen_row():
    """리포트는 있고 안 본 것이 없는 행 — 숨긴 「안 봄으로」(`undo=1`, 빈 `prev`). 그 탭에서 「봤음」을 누른 적이 있을 때만 web/flow.js 가 편다."""
    r = _rep_row([])
    ks = _keys(r)
    assert ks[ks.index("rep"):ks.index("rep") + 2] == ["rep", "unseen"] and "seen" not in ks and ks.count("unseen") == 1
    html = _line(r, "unseen")
    assert html.startswith('<form data-pl="unseen" action="/issues/1/seen" method="post" hidden data-wf-off>')
    assert _names(html) == ["안 봄으로"] and ui.icon("undo") in html
    assert ui.hidden("undo", "1") in html and ui.hidden("prev", "") in html and ui.hidden("back", flow.BACK) in html
    (bare,) = _rows([_closed(1)], ffacts={1: _fact(1, "done")})
    assert [k for k in _keys(dict(bare, unseen=[])) if k in ("rep", "seen", "unseen")] == ["unseen"]   # 리포트가 없어도 숨은 채 선다
    (plain,) = _rows([_closed(1)], ffacts={1: _fact(1, "done", rep_n=3, sess_n=2)})
    assert "unseen" not in plain and not {"seen", "unseen"} & set(_keys(plain))   # 판정을 안 단 행에도 없다


def test_chain_row_without_own_report_keeps_hidden_unseen_after_seen():
    """머지 전 리뷰 — 사슬 A(리포트 있음, 닫힘)→B(리포트 없음, 행 대표)에서 A 를 「봤음」 하면 다시 받은 판의 `unseen` 은 비고 B 에는 리포트
    줄이 없다. 그래도 숨은 「안 봄으로」가 서야 web/flow.js 가 그 탭의 `wd:seen:<행>` 기록으로 펴서 A 를 되돌린다."""
    before = dict(_rows([_issue(12)])[0], unseen=[11])
    after = dict(_rows([_issue(12)])[0], unseen=[])
    assert [k for k in _keys(before) if k in ("seen", "unseen")] == ["seen", "unseen"]
    assert [k for k in _keys(after) if k in ("rep", "seen", "unseen")] == ["unseen"]
    assert " hidden data-wf-off>" in _line(after, "unseen").split("<input", 1)[0]
    assert [k for k in fv._seen_lines(dict(after, team={"id": 1}), "T", "", has_rep=False)] == []   # 팀 행에는 없다


def test_phone_sheet_keeps_seen_line():
    """판단 39 가 폰 시트에서 빼는 것은 「기록 쓰기」뿐이다 — 「봤음」·「안 봄으로」는 시트에도 같은 차례로 선다."""
    for unseen, key in (([1], "seen"), ([], "unseen")):
        r = _rep_row(unseen)
        assert _keys(r, phone=True) == [k for k in _keys(r) if k != "log"] and key in _keys(r, phone=True)
        _attrs, sheet = fv._sheet(r, token="T", now=NOW)
        assert f'<form data-pl="{key}" action="/issues/1/seen"' in sheet


def test_unseen_css_hides_the_line_even_in_the_sheet_clone():
    """폰 시트 엔진은 복제본의 `hidden` 을 뗀다(web/swipe.js `k.hidden=false`) — 숨김은 `data-wf-off` 표식이 쥔다."""
    import pathlib
    from helpers import css_rule
    css = (pathlib.Path(fv.__file__).resolve().parent / "web" / "shell.css").read_text(encoding="utf-8")
    assert "display:none" in css_rule(css, ':is(.wf-ls,.sd-acts) [data-pl="unseen"][data-wf-off]')


def test_log_line_is_folded_and_says_it_does_not_reach_the_session():
    live, idle = _line(_run_row(), "log"), _line(_rows([_issue(5)])[0], "log")
    assert re.match(r"<details [^>]*data-wf-fold", live) and " open" not in live.split(">", 1)[0]
    assert "<small>세션에는 안 간다</small>" in live and "도는 세션에는 안 간다. 말하려면 대화" in live
    assert "세션에는 안 간다" not in idle and "data-wd-compose" in idle


# ── 결정 ─────────────────────────────────────────────────────────────────────

def _ask(conn, iid, text="A 로 갈까 B 로 갈까 — 1) A 2) B"):
    text = f"{tracker.DECISION_PREFIX} {text}"
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, text), text)
    conn.commit()
    return [int(d["id"]) for d in tracker.decisions(conn, iid, state="open")][-1]


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    c = tracker.connect()
    yield c
    c.close()


def _row(conn, iid):
    return fv._attach_boards(conn, [flow.one(conn, iid, now=NOW, exc=True)])[0]


def _chain(conn):
    """닫힌 앞 판 a 가 열린 뒤 판 b 의 행에 접힌 사슬. 맨 앞의 처음 이슈는 일이 안 끝나 제 행으로 떨어져 나간다(이슈 #20657) — a 는 가운데다."""
    root, a, b = new_issue(conn, "처음"), new_issue(conn, "앞 판"), new_issue(conn, "뒤 판")
    for up, down in ((root, a), (a, b)):
        conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (up, down))
    conn.execute("UPDATE issue SET state='done', done_at=? WHERE id IN (?,?)", ("2026-10-14T10:00:00", root, a))
    conn.commit()
    return a, b


def test_open_decision_takes_the_filled_button_and_talk_leads_the_lines(conn):
    iid = new_issue(conn, "결정 든 이슈")
    conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, created) VALUES (?,?,?,?)", (iid, "t", "abcdef12", "2026-10-14T09:00:00"))
    _ask(conn, iid)
    r = _row(conn, iid)
    assert _pri(r) == ("answer", decision_panel.go(iid, tracker.decisions(conn, iid, state="open")))
    assert _keys(r)[:2] == ["talk", "info"]


def test_filled_answer_stays_inside_its_decision_root_and_the_foot_is_empty(conn):
    """채운 「답하기」는 결정 뿌리 안에 남는다 — 밖으로 옮기면 web/decpanel.js 가 누름을 버린다(`rootOf`). 자리만 CSS 가 바닥에 붙인다."""
    iid = new_issue(conn, "결정 든 이슈")
    _ask(conn, iid)
    _code, h = fv.render_panel("T", iid, now=NOW)
    assert re.search(rf'<div class="wf-panel" data-panel="{iid}" data-pri="answer">', h)
    sect = re.search(r'<section class="wf-dec" data-dp-root[^>]*>(.*?)</section>', h, re.S).group(1)
    assert re.search(r'<div class="wf-dgo pri"><button [^>]*data-dp-go', sect)
    assert h.endswith('<div class="wf-pf" data-wf-foot></div></div>')


def test_only_the_asked_issue_of_a_chain_fills_its_answer_button(conn):
    a, b = _chain(conn)
    _ask(conn, a)
    _ask(conn, b)
    _code, h = fv.render_panel("T", b, now=NOW)
    got = re.findall(r'data-dp-root data-ask-iid="(\d+)".*?<div class="(wf-dgo[^"]*)">', h, re.S)
    assert got == [(str(b), "wf-dgo pri"), (str(a), "wf-dgo")]      # 채운 단추의 결정이 맨 위다


def test_a_later_issue_with_only_parked_decisions_does_not_take_the_row(conn):
    """사슬의 뒤 이슈에 밀어 둔 결정만 있으면 행의 결정 표지도, 폰 시트의 판도, 채운 단추도 답할 결정을 품은 앞 이슈 것이다."""
    a, b = _chain(conn)
    _ask(conn, a)
    tracker.defer_decision(conn, _ask(conn, b), True)
    conn.commit()
    r = _row(conn, b)
    assert r["iid"] == b and r["ask_iid"] == a and r["board"]["issue"]["id"] == a
    h = fv.row_html(r, token="T")
    assert f' data-ask-iid="{a}"' in h and f' data-ask-iid="{b}"' not in h
    assert f'data-dkey="dec-{a}"' in _pri(r)[1]


def test_parked_only_decision_is_one_folded_line_and_the_row_target_stays_filled(conn):
    iid = new_issue(conn, "미룬 이슈")
    tracker.defer_decision(conn, _ask(conn, iid), True)
    conn.commit()
    r = _row(conn, iid)
    assert _pri(r)[0] == "info"
    _code, h = fv.render_panel("T", iid, now=NOW)
    fold = re.search(r'<details class="dp-dfr"([^>]*)><summary[^>]*>(.*?)</summary>(.*?)</details>', h, re.S)
    assert fold and "data-wf-fold" in fold.group(1) and " open" not in fold.group(1)
    assert "밀어 둔 결정 — A 로 갈까 B 로 갈까" in fold.group(2) and "펴기" in fold.group(2)
    assert "data-dp-root" in fold.group(3)
    # 펴면 「답하기」가 채운 단추가 되니 밀려난 「정보 열기」가 설 줄을 숨겨 싣는다
    assert re.search(r'<a data-pl="info" data-wf-alt[^>]*href="/issues/%d#info"' % iid, h)
    sheet = fv.row_html(r, token="T")
    assert '<details class="dp-dfr"' in sheet and 'data-wf-dgo' in sheet and "data-dp-root" in sheet


# ── 흐름 꼴 결정 판 ──────────────────────────────────────────────────────────

def _board(conn, iid, **kw):
    rows = tracker.decisions(conn, iid, state="open")
    return decision_panel.render("T", tracker.get(conn, iid), rows, prior={}, **kw)


def test_one_decision_gets_its_title_and_question_only_in_the_flow_look(conn):
    iid = new_issue(conn, "하나")
    _ask(conn, iid, "어느 쪽으로 갈까 — 배경 글 — 1) A 2) B")
    h = _board(conn, iid, flow=True)
    assert '<legend class="dp-dt">결정 — 어느 쪽으로 갈까</legend>' in h and "배경 글" in h
    assert "dp-ask" not in h                                       # 짧은 물음은 자르지 않는다
    assert 'class="dp-dt"' not in _board(conn, iid)                # 흐름 꼴이 아닌 판(옛 「지금」 꼴)은 그대로다


def test_long_question_is_clipped_with_a_show_all_handle(conn):
    iid = new_issue(conn, "긴 물음")
    _ask(conn, iid, "어느 쪽 — " + "가나다라마바사아자차" * 20 + " — 1) A 2) B")
    h = _board(conn, iid, flow=True)
    assert re.search(r'<div class="dp-what dp-clip">.*?</div><details class="dp-ask" data-wf-fold="ask-\d+"><summary><span class="on">물음 전부 보기</span>', h, re.S)
    assert "dp-ask" not in _board(conn, iid)


def test_parked_decision_beside_an_open_one_folds_in_the_flow_look(conn):
    iid = new_issue(conn, "둘")
    first = _ask(conn, iid, "첫 물음 — 1) A 2) B")
    second = _ask(conn, iid, "둘째 물음 — 1) A 2) B")
    tracker.defer_decision(conn, second, True)
    conn.commit()
    h = _board(conn, iid, flow=True)
    assert re.search(rf'<details class="dp-dfr" data-wf-fold="dp-{second}">.*?밀어 둔 결정 — 둘째 물음.*?<fieldset class="dp-d" data-did="{second}"', h, re.S)
    assert h.index(f'data-did="{first}"') < h.index("dp-dfr")


# ── 판 머리와 읽기 ───────────────────────────────────────────────────────────

def test_head_says_sessions_rounds_and_what_follows(conn):
    a, b = new_issue(conn, "앞"), new_issue(conn, "뒤")
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (a,))
    conn.execute("INSERT INTO issue_dep(issue_id, dep_id, proposed, created) VALUES (?,?,0,?)", (b, a, "2026-10-14T09:00:00"))
    conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, created) VALUES (?,?,?,?)", (a, "t", "abcdef12", "2026-10-14T09:00:00"))
    conn.commit()
    _code, h = fv.render_panel("T", a, now=NOW)
    head = h[:h.index('<div class="wf-ls">')]
    assert "세션 1번 띄움" in head and f"끝나면 → 다음 #{b} · 사람" in head
    _code, h = fv.render_panel("T", b, now=NOW)
    assert "번 띄움" not in h and "끝나면 →" not in h                # 세션도 다음 판도 없다
    r = dict(_run_row(), mine="3.")
    assert fv._sess_line(r) == "세션 2번 띄움 · 1회차 · 나: 3."


def test_recent_records_are_read_only_and_stages_come_last(conn):
    iid = new_issue(conn, "기록")
    for n in range(6):
        tracker.add_log(conn, iid, f"기록 {n}")
    _code, h = fv.render_panel("T", iid, now=NOW)
    tail = h[h.index(">최근 기록<"):]
    assert "기록 5" in tail and "기록 0" not in tail and "editlog=" not in tail
    assert tail.index('class="tl"') < tail.index(">이 이슈의 단계<") < tail.index(">이번 회차가 한 일<") < tail.index('class="wf-big"')
    sheet = fv.row_html(_row(conn, iid), token="T")
    assert "최근 기록" not in sheet and "wf-big" not in sheet and "data-wd-compose" not in sheet


def test_diagnosis_slot_stands_on_stopped_due_and_reserved_rows_only():
    (stall,) = _rows([_issue(5, "doing")], sess=[_round_end(5)], sessions={5: (1, "d0ne0001")})
    (resv,) = _rows([_t(5, _turn("resv", "예약 10-20", day="2026-10-20"))])
    (close,) = _rows([_t(5, _turn("close", "닫을 차례"))])
    (wait,), (done,) = _rows([_issue(5)]), _rows([_closed(5)])
    slot = 'data-wf-diag="/issues/5/diag?on=flow"'
    assert [slot in fv.row_html(r, token="T") for r in (stall, resv, close, _run_row(), wait, done)] == [True, True, True, False, False, False]


def test_row_carries_one_menu_shell_and_no_hidden_action_box():
    """행이 싣는 것은 ⋯ 껍데기 하나(이슈 #20619)다 — 줄의 글과 폼은 쪽에 한 벌이라 행에 없다."""
    h = fv.row_html(_run_row(), token="T")
    assert 'class="wf-a"' not in h and h.count('class="rowmenu ra"') == 1 and 'role="menuitem"' not in h and h.count("data-nav-main") == 1 and h.count("data-nav-item") == 1


def test_diagnosis_fragment_returns_to_the_screen_that_opened_it(conn, monkeypatch):
    """조각의 폼과 예약 창 링크는 연 화면으로 돌아온다 — 이슈 목록은 `/issues` 다. 옛 「지금」 갈래 `now`(이슈 #20235 로 걷었다)나
    모르는 값은 `flow` 로 떨어지고 돌아올 곳도 `/issues` 다. 다시 받는 주소도 같은 화면이다."""
    import next_view
    iid = new_issue(conn, "멈춘 이슈")
    conn.execute("UPDATE issue SET state='doing' WHERE id=?", (iid,))
    conn.commit()
    monkeypatch.setattr(issues, "repo_facts", lambda c, row, rows=None: (None, []))
    for on, want, back, loc in (("flow", "flow", flow.BACK, "back=/issues"), ("now", "flow", flow.BACK, "back=/issues"), ("x", "flow", flow.BACK, "back=/issues")):
        h = next_view.render_diag_for(conn, iid, token="T", registry=([], ""), on=on)
        assert f'data-src="/issues/{iid}/diag?on={want}&amp;measure=1"' in h
        form = re.search(r"<form [^>]*data-launch.*?</form>", h, re.S).group(0)
        assert ui.hidden("back", back) in form and re.search(rf'data-resv href="[^"]*{loc}"', h)
    with LiveConsole() as c:
        s, body = c.get(f"/issues/{iid}/diag?on=flow")
    assert s == 200 and "diag?on=flow" in body
