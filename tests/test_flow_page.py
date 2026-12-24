"""작업 흐름 목록과 쪽(이슈 #1082, spec 1055 §5.4 태스크 5·6) — 묶음, 행마다 동작 하나, `back=flow` 왕복(고정 값만),
접이 둘, 보기 칩, 맨 `/issues` 갈래."""
import datetime as dt
import re

import pytest
from helpers import LiveConsole, css_rule, media_block, new_issue

import auth
import decisions
import flow
import flow_view as fv
import issues
import merge_queue
import sessionlist as sl
import tracker
import ui

NOW = dt.datetime(2026, 10, 14, 15, 0, 0)
TODAY = "2026-10-14"
CSS = (fv.__file__.rsplit("/", 1)[0] + "/web/shell.css")


def _issue(iid, state="open", **kw):
    return {"id": iid, "title": kw.pop("title", f"이슈 {iid}"), "state": state, "_rep_state": state,
            "tags": kw.pop("tags", ""), "done_at": kw.pop("done_at", None), **kw}


def _sess(iid, group, kind, *, bg="aaaaaaaa", wait_min=3):
    return {"key": bg[:8], "bg": bg, "sid": "s", "iid": iid, "title": "잡", "n": 1, "gen": 1, "group": group,
            "kind": kind, "status": "일하는 중", "cost": "$1.0", "run": "1시간", "bar": [],
            "start": "2026-10-14T09:00:00", "ended_at": "", "live": True, "wait_min": wait_min,
            "steps": {"phases": [{"name": n, "state": "u", "steps": []} for n in tracker.STEPS]}}


def _req(rid, iid, state, branch="feat-x"):
    return {"id": rid, "issue_id": iid, "repo": "", "branch": branch, "base": "develop", "state": state,
            "created": "2026-10-14T14:00:00", "updated": "2026-10-14T14:30:00"}


def _rows(issues_, sess=(), merges=(), dcounts=None, **kw):
    return flow.rows(list(issues_), list(sess), list(merges), dcounts or {}, today=TODAY, now=NOW, **kw)


def _row_blocks(html):
    """`.wf-row` 하나씩(중첩 없음 — 행 안에 다른 행이 없다)."""
    starts = [m.start() for m in re.finditer(r'<div class="wf-row(?: done)?(?: d)?(?: has-fu)?(?: bad)?"', html)]
    return [html[s:(starts[i + 1] if i + 1 < len(starts) else len(html))] for i, s in enumerate(starts)]


# ── 묶음과 행 ───────────────────────────────────────────────────────────────

def test_buckets_in_order_empty_bucket_not_drawn_and_mean_is_tooltip():
    rows = _rows([_issue(1), _issue(2), _issue(3, "done", done_at=TODAY + "T09:00:00")],
                 sess=[_sess(1, "wait", "decision"), _sess(2, "work", "working", bg="bbbbbbbb")])
    h = fv.render_list(rows, token="TOK")
    hd = fv.render_list(rows, tab="done", token="TOK")                 # 최근 끝남은 셋째 탭 「끝남」에 선다(이슈 #20361)
    ids = re.findall(r'<section class="wf-b" id="wf-g-([a-z]+)"', h)
    assert ids == ["run", "me"] and re.findall(r'<section class="wf-b" id="wf-g-([a-z]+)"', hd) == ["done"]   # 대기 묶음은 비어 안 그린다
    for b, name, mean in flow.BUCKETS:                                 # 끝남 탭의 최근 끝남은 `flow.BUCKETS` 의 뜻 그대로다
        if b not in ("lim", "resv", "wait"):
            assert f'<h2 class="wf-g" title="{mean}">' in h + hd and name in h + hd
    assert h.startswith('<div class="wf-list lite" data-pane="list" aria-label="작업 목록" data-layout="state" data-foldmem="issues/work" data-foldbox="rows" data-tab="work" '
                        'data-tabcount=\'{"work":[1,0],"mine":[0,0],"done":[1,0]}\'>')
    assert "view=list" not in h                                 # 걷은 상태별 목록으로 가는 링크는 없다(이슈 #20619)


def test_every_row_is_nav_item_with_key_and_exactly_one_main_action():
    rows = _rows([_issue(1), _issue(2), _issue(3), _issue(4), _issue(5, "done", done_at=TODAY + "T09:00:00")],
                 sess=[_sess(1, "wait", "decision"), _sess(9, "work", "working", bg="cccccccc")],
                 merges=[_req(7, 2, "waiting"), _req(8, 3, "failed"), _req(9, 4, "running")],
                 reports={5: 42})
    rows += _rows([], sess=[dict(_sess(None, "work", "working", bg="dddddddd"))])
    h = fv.render_list(rows, token="TOK") + fv.render_list(rows, tab="done", token="TOK")    # 두 목록 탭 합쳐 모든 행(이슈 #20361)
    blocks = _row_blocks(h)
    keys = [re.match(r'<div class="wf-row(?: done)?(?: d)?(?: has-fu)?(?: bad)?" data-nav-item data-key="([^"]+)" data-ids="[^"]*" data-title="[^"]*"[^>]*>', b).group(1) for b in blocks]
    assert sorted(keys) == sorted(r["key"] for r in rows)
    for k, b in zip(keys, blocks):
        assert b.count("data-nav-main") == 1, k


def test_tail_front_word_is_warn_only_in_my_turn_bucket():
    rows = _rows([_issue(1), _issue(2)], sess=[_sess(1, "wait", "card"), _sess(2, "work", "working",
                                                                               bg="bbbbbbbb")])
    run, me = _row_blocks(fv.render_list(rows, token="T"))     # 진행 중이 내 차례 앞(이슈 #20361 7.2)
    assert '<span class="nw-k st-warn">' in me and "st-warn" not in run and "wf-st hot" not in me


def test_issueless_row_has_no_menu_and_no_issue_link():
    (r,) = _rows([], sess=[_sess(None, "work", "working")])
    h = fv.row_html(r, token="T")
    assert "rowmenu" not in h and 'href="/issues/' not in h and '<span class="free">이슈 없음</span>' in h


def test_titles_and_status_are_escaped():
    (r,) = _rows([_issue(1, title='<b x="1">')])
    h = fv.row_html(r, token="T")
    assert '<b x="1">' not in h and "&lt;b x=&quot;1&quot;&gt;" in h


# ── #2280 행 꼴(이슈 #2344 판 4) — 행 본문 링크 하나, Enter 대상, 꼬리 앞 낱말 색, 숨은 행 단추 ─────────────

def test_row_body_is_one_link_and_the_enter_target():
    """행 본문은 `a.wf-go` 하나가 앞자리 표지·단계 열·제목·꼬리를 감싸고, Enter(`data-nav-main`)는 그 링크다 — 결정 행이라 결정 카드(이슈 #20145).
    링크 뒤에는 형제인 ⋯(이슈 #20619)와 폰 시트의 숨은 재료뿐이다."""
    (r,) = _rows([_issue(3, title="긴 제목")], dcounts={3: 1})
    h = fv.row_html(r, token="T")
    go = re.search(r'<a class="wf-go" href="/issues/3/talk#dec" data-nav-main title="#3 긴 제목">(.*?)</a>(.*?)<div class="rp-acts" hidden>', h)
    assert go and re.fullmatch(r'<details class="rowmenu ra" data-ra="done pin resv all" data-iid="3"[^>]*><summary .*?</summary></details>', go.group(2)), h
    body = go.group(1)
    assert body.startswith('<span class="wf-ic"><span class="msr wf-mk m-me" role="img" aria-label="내 차례" title="내 차례">person</span></span>'
                           '<span class="wf-sg"></span>')       # 단계 재료 없이 지은 행은 빈 열로 제목 자리만 맞춘다
    assert "wf-ring" not in body
    assert '<span class="wf-t" data-lp-t data-wd-name><span class="id">#3</span> 긴 제목</span>' in body
    assert body.index('class="wf-sg"') < body.index('class="wf-t"') < body.index('class="wf-st"')
    assert "wf-cells" not in body                                   # 올리면 펴지던 아홉 칸은 걷었다(작업 6) — 판 끝에만 있다
    assert h.count("data-nav-main") == 1


def test_issueless_row_links_to_its_session():
    (r,) = _rows([], sess=[_sess(None, "work", "working", bg="abcd1234ffff")])
    h = fv.row_html(r, token="T")
    assert '<a class="wf-go" href="/sessions?s=abcd1234" data-nav-main' in h and h.count("data-nav-main") == 1


def test_row_link_carries_base_path(monkeypatch):
    import config
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    (r,) = _rows([_issue(4)])
    assert '<a class="wf-go" href="/wd/issues/4" data-nav-main' in fv.row_html(r, token="T")


def _tone(h):
    m = re.search(r'<span class="wf-st"[^>]*>(?:<span class="wf-mk2">.*?</span></span>)?'
                  r'<span class="wf-v[^"]*" data-v="why"><span class="nw-k st-([a-z]+)">([^<]*)</span>', h)
    return m and (m.group(1), m.group(2))


def test_tail_reason_takes_the_lead_mark_tone():
    """꼬리는 까닭 하나가 앞자리 표지의 색이다(이슈 #20145 r2 7절, #2280 판단 87 을 이었다) — 내 차례 warn · 밀어 둔 결정(기다림) mute ·
    일하는 중 ok · 끝남 mute · 빈 것 mute · 문제 bad. 구획 이름(「대기」 등 단계 낱말)은 꼬리에 안 선다 — 단계 열이 말한다."""
    rows = {r["key"]: r for r in _rows(
        [_issue(1), _issue(2), _issue(3), _issue(4, "done", done_at=TODAY + "T09:00:00"), _issue(5), _issue(6)],
        sess=[_sess(1, "wait", "card", bg="11111111"), _sess(3, "work", "working", bg="33333333")],
        merges=[_req(60, 6, "failed")], dcounts={2: 1}, pending={})}
    want = {"issue-1": ("warn", "질문 카드 3분"), "issue-2": ("mute", "밀어 둔 결정 1건"), "issue-3": ("ok", "일하는 중"),
            "issue-4": None, "issue-6": ("bad", "머지 실패 · EdgeSquare 큐 60")}
    for k, tw in want.items():
        h = fv.row_html(rows[k], token="T")
        assert _tone(h) == tw, (k, _tone(h))
        why = tw[1] if tw else "닫힘 6시간 전"
        if not tw:                                                        # 다 끝난 닫힌 행 — 닫힌 때는 까닭이 아니라 맨 뒤 값(이슈 #20284 S5)
            assert '<span class="wf-v m1" data-v="closed"><span class="vf">닫힘 6시간 전</span><span class="vm">6시간 전</span></span>' in h, k
        assert f'title="{why}"' in h, k
        assert ("st-bad" in h) == (k == "issue-6"), k                     # 위험 색은 문제 행에만
    assert '<span class="wf-st" data-lp-m title=""></span>' in fv.row_html(rows["issue-5"], token="T")   # 안 띄운 이슈 — 꼬리가 빈다


def test_failure_reason_names_queue_and_cause():
    """열린 머지 실패는 「머지 실패 · <저장소> 큐 N <까닭>」 한 덩이가 위험 색이다(r2 5절). 실패가 해소된 행은 문제가 아니다."""
    (r,) = _rows([_issue(7)], merges=[dict(_req(70, 7, "failed"), detail="게이트 종료코드 1 — x")])
    assert r["fail_rid"] == 70 and r["lead"] == "bad"
    assert fv.tail(r) == '<span class="nw-k st-bad">머지 실패 · EdgeSquare 큐 70 게이트 시험 실패</span>'
    (ok,) = _rows([_issue(7)], merges=[_req(70, 7, "failed"), _req(71, 7, "merged")])
    assert ok["lead"] != "bad" and "st-bad" not in fv.tail(ok)


def test_deferred_only_when_every_open_decision_is_deferred():
    """`deferred` 는 「답하기」 행의 열린 결정이 모두 밀어 둔 것일 때만 — 하나라도 안 밀어 둔 결정이 있으면 내 차례 색."""
    (all_def,) = _rows([_issue(1)], dcounts={1: 2}, pending={})
    (one_live,) = _rows([_issue(1)], dcounts={1: 2}, pending={1: 1})
    (no_info,) = _rows([_issue(1)], dcounts={1: 2})
    assert (all_def["deferred"], one_live["deferred"], no_info["deferred"]) == (True, False, False)
    assert fv.tail_tone(one_live) == "warn" and fv.tail_tone(all_def) == "mute"


def test_no_visible_buttons_in_the_row():
    """행에 보이는 누르는 것은 이슈마다 ⋯ 하나다(이슈 #20619) — 단추와 폼은 폰 시트의 숨은 재료(`.rp-acts[hidden]`) 안에만 있다. 이슈 번호 없는
    세션 행에는 ⋯ 도 없다. 데스크톱은 행을 한 번 누르면 판이 열린다(누름은 test_flow_click_js 가 잰다)."""
    h = fv.render_list(_mixed_rows(), token="T")
    for k, b in _by_key(h).items():
        vis = b.split('<div class="rp-acts" hidden>')[0]
        vis, n = re.subn(r'<details class="rowmenu ra[^"]*" data-ra=.*?</details>', "", vis)
        assert n == (1 if k.startswith("issue-") else 0), k
        assert not re.search(r"<(?:button|form|details|summary)\b|class=\"btn\b", vis), k
    assert "data-wf-dots" not in h and not hasattr(fv, "DOTS")
    css = open(CSS, encoding="utf-8").read()
    assert ".wf-dots" not in css and "--gut:40px" not in css


def test_row_heights_follow_the_three_shapes():
    """목록 폭 900px 이상 두 줄 48px 하나(이슈 #20284 판단 5) · 그 밑 두 줄 48·65(768 창) · 폰(1179↓·coarse) 좁은 꼴 64·75."""
    css = open(CSS, encoding="utf-8").read()
    go = css_rule(css, ".wf-go")
    # 높이는 글자 크기를 따른다 — `max(바닥, 오늘 높이 × --uz)`(이슈 #20317 판단 3), 100% 는 오늘 값 그대로
    assert "display:grid" in go and "min-height:max(var(--rowfloor, 24px), calc(48px * var(--uz, 1)))" in go and "row-gap:0" in go
    narrow = media_block(css[css.index(".wf-go{"):], "@container wflist (max-width:899px){")
    # 좁은 꼴은 둘째 줄 꼴(이슈 #20361 A3) — 폰도 같은 48, 줄 사이 틈 0(틈이 줄 사이로 새면 48 이 59 가 된다 — live 실측)
    assert re.search(r"\.wf-row:not\(\.mb-row\)>\.wf-go\{display:grid;grid-template-columns:14px auto minmax\(0,1fr\);[^}]*row-gap:0;"
                     r"[^}]*min-height:max\(var\(--rowfloor, 24px\), calc\(48px \* var\(--uz, 1\)\)\)", narrow)
    phone = media_block(css[css.index(".wf-go{"):], "@media (max-width:1179px) and (pointer:coarse){")
    phone_narrow = media_block(phone, "@container wflist (max-width:899px){")
    assert ".wf-row:not(.mb-row)>.wf-go{padding-left:16px;padding-right:16px}" in phone_narrow and "min-height" not in phone_narrow   # 폰은 좌우 여백만 16
    assert "left:52px" in phone and "border-radius:0" in phone           # 틀 없이 위아래 선만, 데스크톱 꼴 행 사이 선은 52px 부터
    assert ".wf-row+.wf-row::before{left:16px}" in phone_narrow           # 좁은 꼴은 여백 뒤부터
    assert ".wf-row.pin+.wf-row.pin::before" not in phone_narrow          # 고정 행도 펼침 칸이 오른쪽이라 선 자리가 같다(이슈 #20681)
    assert "border-radius:8px" in css_rule(css, ".wf-bl")                 # 데스크톱은 테두리 하나·모서리 8


def test_selected_row_is_second_surface_with_four_px_accent_bar():
    """고른 행 = `--surface-2` + 왼쪽 4px `--accent`(#2280 구현자 몫 「고른 행」, 판단 61) — `--sel-bg` 가 아니다."""
    rule = css_rule(open(CSS, encoding="utf-8").read(), ".wf-row.sel")
    assert "background:var(--surface-2)" in rule and "box-shadow:inset 4px 0 0 var(--accent)" in rule
    assert "--sel-bg" not in rule


# ── 행 동작 ─────────────────────────────────────────────────────────────────


def test_decision_card_has_the_answer_anchor():
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "결정 이슈")
        tracker.add_decision(conn, iid, title="고를 것", body="", options=("가", "나"))
    finally:
        conn.close()
    assert issues.decision_card("TOK", iid, "/issues").startswith('<div class="card dz" id="idec"')










def test_report_link_uses_the_member_that_owns_the_report():
    rep = _issue(5, "done", done_at=TODAY + "T09:00:00", _members=[{"id": 4, "state": "done", "done_at": TODAY + "T08:00:00"},
                             {"id": 5, "state": "done", "done_at": TODAY + "T09:00:00"}])
    (r,) = _rows([rep], reports={4: 77})
    assert 'href="/issues/4/report/77"' in dict(fv.panel_lines(r))["rep"]


# ── 접이 ────────────────────────────────────────────────────────────────────

def test_old_cut_rows_fold_at_the_end_of_my_turn():
    rows = _rows([_issue(1), _issue(2)],
                 sess=[_sess(1, "wait", "relaunch", wait_min=sl.OLD_RELAUNCH_MIN + 5),
                       _sess(2, "wait", "relaunch", bg="bbbbbbbb", wait_min=10)])
    h = fv.render_list(rows, token="T")
    i = h.index('<details class="fold-inline wf-fold" data-keep="wf-old" data-keep-tab="wf-old">')
    assert h.index('data-key="issue-2"') < i < h.index('data-key="issue-1"')
    assert '<summary data-nav-item data-key="fold-wf-old" tabindex="0">' in h and "오래 끊긴 회차 1건" in h


def test_wait_bucket_hands_the_rest_to_the_made_view():
    """대기는 앞 `issues.WAIT_FOLD_AFTER` 건 뒤를 접이 안 「n건 더」에 싣고(이슈 #20681), 「대기 n건 모두 — 만든 순 「대기」」 줄을 세운다
    (이슈 #2344 판단 40). 뒤 행도 실려 있어 화면 거르기가 서버를 기다리지 않고 켠다."""
    n = issues.WAIT_FOLD_AFTER
    rows = _rows([_issue(i) for i in range(1, n + 4)])
    h = fv.render_list(rows, token="T", wait_n=1234)
    assert 'data-keep="wf-wait"' not in h
    assert len(re.findall(r'class="wf-row(?: done)?(?: d)?(?: has-fu)?" data-nav-item', h)) == n + 3 and "<span>3건 더</span>" in h
    line = re.search(r'<a class="wf-guide" href="([^"]*)" data-keepq data-wmore>.*?</a>', h)
    assert line and line.group(1) == "/issues?view=made&amp;state=open"
    # n 은 구획 크기가 아니라 누른 뒤 서는 만든 순 「대기」 수다(구획에는 세션 없는 진행·보류도 든다) — 못 세면 수 없이
    assert "대기 1,234건 모두 — 만든 순 「대기」" in line.group(0) and f"대기 {n + 3}건" not in line.group(0)
    assert h.index('data-sf="new-more"') < line.start()       # 접이 뒤, 카드 끝에 선다
    assert "<span>대기 모두 — 만든 순 「대기」</span>" in fv.render_list(rows, token="T")


def test_wait_more_line_is_absent_when_few_rows():
    h = fv.render_list(_rows([_issue(1)]), token="T")
    assert "data-wmore" not in h and "-more\"" not in h


def test_no_fold_when_few_rows():
    assert "wf-fold" not in fv.render_list(_rows([_issue(1)]), token="T")


def test_empty_list_says_so():
    assert fv.EMPTY in fv.render_list([], token="T")


# ── back=flow ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,want", [("flow", "/issues"), ("", None), ("/issues", None), ("//evil.example", None),
                                      ("https://evil.example/", None), ("flow?x=1", None), ("FLOW", None),
                                      ("now", "/issues")])
def test_back_loc_takes_only_the_fixed_value(raw, want):
    assert flow.back_loc({"back": [raw]}) == want
    assert flow.back_loc(raw) == want
    assert flow.back_loc({}) is None


def test_decisions_back_returns_to_flow():
    assert decisions._back({"back": ["flow"]}, 3) == "/issues"
    assert decisions._back({"back": ["//evil"]}, 3) != "//evil"


def _waiting_req(branch="feat-flow"):
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "머지 이슈")
        rid = tracker.merge_req_create(conn, iid, branch, "초록")
        assert rid is not None
        conn.execute("UPDATE merge_request SET state='waiting' WHERE id=?", (rid,))
        conn.commit()
        return rid
    finally:
        conn.close()


def test_approve_with_back_flow_returns_to_issues_and_without_to_merge():
    rid = _waiting_req()
    assert merge_queue.handle_approve(rid, {"back": ["flow"], "token": ["x"]})[2] == "/issues"
    rid2 = _waiting_req("feat-flow-2")
    assert merge_queue.handle_approve(rid2, {"back": ["https://evil"]})[2] == "/merge"


def test_refused_transition_back_link_follows_back():
    rid = _waiting_req()
    code, body, loc = merge_queue.handle_retry(rid, {"back": ["flow"]})     # waiting 은 재시도 대상이 아니다
    assert loc == "" and 'href="/issues">← 돌아가기' in body


def test_refused_retry_from_now_goes_back_without_success_toast():
    # 두 번 누름·두 탭으로 이미 실패가 아닌 요청 — 「돌아가기」가 `/issues?nx=retry`(「머지 큐에 다시 올렸다」)면 거짓 토스트다(리뷰)
    import flow
    rid = _waiting_req()
    code, body, loc = merge_queue.handle_retry(rid, {"back": [flow.NOW_RETRY_BACK]})
    assert loc == "" and 'href="/issues">← 돌아가기' in body and "nx=" not in body
    code, body, loc = merge_queue.handle_dismiss(rid, {"back": [flow.NOW_DISMISS_BACK]})
    assert loc == "" and 'href="/issues">← 돌아가기' in body and "nx=" not in body
    assert flow.back_loc({"back": [flow.NOW_RETRY_BACK]}) == "/issues?nx=retry"        # 성공 길은 그대로 토스트를 싣는다
    assert flow.back_loc({"back": [flow.NOW_DISMISS_BACK]}) == "/issues?nx=dismiss"
    assert flow.back_loc({"back": [flow.NOW_RETRY_BACK]}, toast=False) == "/issues"
    assert flow.back_loc({"back": ["https://evil"]}, toast=False) is None


def test_handle_log_with_back_flow_returns_to_issues():
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "로그 이슈")
    finally:
        conn.close()
    assert issues.handle_log(iid, {"text": ["메모"], "back": ["flow"]})[2] == "/issues"
    assert issues.handle_log(iid, {"text": ["메모"]})[2].startswith(f"/issues/{iid}")


def test_handle_launch_with_back_flow_returns_to_issues(monkeypatch):
    import sessguard
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "띄울 이슈")
    finally:
        conn.close()
    monkeypatch.setattr(sl, "rounds_of", lambda c, i: [type("R", (), {"bg": "aaaaaaaa1111"})()])
    monkeypatch.setattr(sessguard, "registry_rows", lambda: [])
    monkeypatch.setattr(sl, "collect", lambda *a, **k: {})
    monkeypatch.setattr(sl, "verdict", lambda sig: ("wait", "relaunch"))
    monkeypatch.setattr(issues, "_quick_launch",
                        lambda c, i, *a, **k: (200, f"/issues/{i}", issues.LaunchResult("ok", bg="bbbbbbbb")))
    assert sl.handle_launch({"iid": [str(iid)], "s": ["aaaaaaaa"], "back": ["flow"]})[2] == "/issues"
    assert sl.handle_launch({"iid": [str(iid)], "s": ["aaaaaaaa"]})[2] == "/sessions?s=aaaaaaaa"
    assert sl.handle_launch({"iid": [str(iid)], "back": ["//evil"]})[2] == "/sessions?view=rounds"


# ── 쪽, 칩, 갈래 ────────────────────────────────────────────────────────────

def test_toolbar_has_no_view_chips_and_more_sits_left_of_new_issue():
    """도구 줄에는 보기 칩이 없다(목록을 고르는 자리는 제목 줄 탭, 이슈 #20619 §8). 짜임 · 필터 · ⋯ · 새 이슈 차례라 ⋯ 는 탭마다 같은
    자리다. 상태별로 가는 길은 ⋯ 에도 「이 화면」에도 없다."""
    lay = fv.layout_button("TOK", "state")
    h = fv.toolbar("turn", layout_btn=lay)
    bar = h[:h.index("<noscript>")]
    assert "wf-seg" not in bar and "data-viewbar" not in bar
    at = [bar.index(x) for x in ('class="rowmenu wf-lay"', "data-wd-filter", 'class="rowmenu wf-tools"', 'class="ni-new ni-ic"')]
    assert at == sorted(at)
    for view in ("turn", "made", "list", "chains"):
        assert "view=list" not in fv.toolbar(view) and "상태별" not in fv.toolbar(view).split("<script>")[0]
    # 「이 화면」이 있는 화면의 ⋯ 「맡길 거리」는 폰 판에서 빠진다 — 칸에 이미 있다
    assert f'href="{ui.addr("/delegate")}" data-in-acts>맡길 거리</a>' in h
    assert f'href="{ui.addr("/delegate")}">맡길 거리</a>' in fv.toolbar("chains")
    # 작업 탭은 `flow.js` 가 탭 줄을 맡고 그 밖은 `tabrow.js` 다.
    assert f"<script>{ui.TABROW_JS}</script>" not in h
    assert f"<script>{ui.TABROW_JS}</script>" in fv.toolbar("made")


def test_view_acts_are_work_made_and_delegate():
    """「이 화면」 칸 — 작업 · 만든 순 · 맡길 거리 · 더 보기(상태별 칸 자리가 맡길 거리다, 이슈 #20619 §8). 작업 주소는 탭 맞춤이 되돌리지
    않게 `t=work` 이고, 작업·만든 순은 거르기 글을 싣는다. 하단 「이슈」 칸의 보기는 작업·만든 순 둘이다."""
    acts = fv.view_acts("made", "결제")
    assert [a[:2] for a in acts[:3]] == [("turn", "작업"), ("made", "만든 순"), ("delegate", "맡길 거리")]
    q = "q=%EA%B2%B0%EC%A0%9C"
    assert [a[3] for a in acts[:3]] == [f"/issues?t=work&{q}", f"/issues?view=made&{q}", "/delegate"]
    assert acts[3:] == (ui.FIND_ACT, fv.MORE_ACT, ui.SCOPE_ACT) and "상태별" not in [a[1] for a in acts]
    assert ui.nav_views("/issues") == [("/issues?t=work", "작업"), ("/issues?view=made", "만든 순")]


def test_render_page_shell_slots_and_no_meta_refresh(monkeypatch):
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1)]), [("알림", "사유", "")], ""))
    h = fv.render_page("TOK")
    assert "<title>관제소 · 이슈</title>" in h
    assert fv.toolbar("turn", layout_btn=fv.layout_button("TOK", "state"), foldall=True) in h and "/merge/strip" not in h and fv.DETAIL_SLOT in h
    assert 'data-pane="detail"' in h and 'http-equiv="refresh"' not in h
    assert "대기 1" in h and "알림" in h


def test_turn_view_toasts_added_and_nx(monkeypatch):
    """옛 「지금」의 토스트 둘(담김·`nx`)은 차례별 쪽이 낸다(#20145 판 2) — `added`·`nx` 만 실린 `/issues` 도 차례별이다."""
    with LiveConsole() as c:
        _s, body = c.get("/issues?added=3")
        assert 'data-pane="list"' in body and '<a href="/issues/3">#3 담김 — 보기</a>' in body
        _s, body = c.get("/issues?nx=dismiss")
        assert 'data-pane="list"' in body and '<div class="toast">실패한 머지 요청을 내렸다</div>' in body
        _s, body = c.get("/issues?nx=evil")
        assert 'data-pane="list"' in body and '<div class="toast">' not in body
        # 없앤 상태별의 옛 주소(이슈 #20619) — 담김 표식은 이어 싣고, 없앤 거르기는 고정 글 한 줄로 말한다
        assert c.get_raw("/issues?view=list&added=3")[:2] == (302, "/issues?t=work&added=3")
        _s, body = c.get(c.get_raw("/issues?tag=evil")[1])
        assert '<div class="toast">태그 필터는 없앴다 — 거르지 않은 목록이다</div>' in body and "evil" not in body
    h = fv.render_page("TOK", added=5, nx="retry")                             # 담김이 먼저 — 토스트는 하나
    assert h.count('<div class="toast">') == 1 and "#5 담김" in h
    assert fv.NX_TOAST["retry"] == "머지 큐에 다시 올렸다"


def test_issues_t_field_redirects():
    """옛 기술지원 탭 주소(이슈 #20145 판 3)는 그 탭을 걷은 뒤(이슈 #20243 판 3 작업 13) — `t=field` 는 기술지원 창 목록 `/field` 로
    302(거르기 글이 실려도), 탭 이름이 아닌 `t` 는 `t` 만 뺀 차례별 주소로 302. `t=work` 는 작업 탭으로 그린다(이슈 #20152 판 1 — 단계 칸
    면 줄이 그 주소로 탭 기억을 덮는다). 조각 `/issues/flow?t=field` 는 모르는 값이라 작업 목록 200. 없앤 상태별의
    옛 주소(`view=list`)가 섞이면 그 표(`oldissues`)가 먼저라 작업 탭이다."""
    with LiveConsole() as c:
        for path in ("/issues?t=field", "/issues?t=field&q=x"):
            st, loc, _b = c.get_raw(path)
            assert st == 302 and loc.endswith("/field"), (path, st, loc)
        st, body = c.get("/issues?t=work&q=x")
        assert st == 200 and ' data-tab="work" data-tabcount=' in body and 'aria-selected="true" href="/issues" data-wtab="work"' in body
        st, loc, _b = c.get_raw("/issues?t=bogus&q=x")
        assert st == 302 and loc.endswith("/issues?q=x"), loc
        st, loc, _b = c.get_raw("/issues?t=bogus")
        assert st == 302 and loc.endswith("/issues"), loc
        st, body = c.get("/issues/flow?t=field")
        assert st == 200 and body.startswith('<div class="wf-list lite" data-pane="list"')
        assert c.get_raw("/issues?t=field&view=list")[:2] == (302, "/issues?t=work")


def test_issues_t_mine_is_turn_view():
    """`t=mine` 만 실린 `/issues` 는 차례별 쪽의 「내가 할 일」 탭이다(이슈 #20152 판 1). 조각도 탭을 따르고, 직접 대기 이슈는 그
    탭에만 선다."""
    with LiveConsole() as c:
        conn = tracker.connect()
        try:
            iid = new_issue(conn, "직접 대기 이슈", owner="me")
        finally:
            conn.close()
        _s, body = c.get("/issues?t=mine")
        assert 'data-pane="list"' in body and ' data-tab="mine" data-tabcount=' in body
        assert 'aria-selected="true" href="/issues?t=mine" data-wtab="mine"' in body
        assert f'data-key="issue-{iid}"' in body and f' data-mineids="{iid}"' in body
        _s, body = c.get("/issues/flow?t=mine")
        assert body.startswith('<div class="wf-list lite" data-pane="list"') and ' data-tab="mine" data-tabcount=' in body
        assert f'data-key="issue-{iid}"' in body
        _s, body = c.get("/issues/flow")
        assert ' data-tab="work" data-tabcount=' in body and f'data-key="issue-{iid}"' not in body


def test_mine_tab_has_oneline_outside_list(monkeypatch):
    """한 줄 담기 칸(이슈 #20152 판 2)은 「내가 할 일」 탭에만, 목록 조각(`data-pane="list"`) 앞·밖에 선다 — 30초 갱신이 칸을 갈지 않는다."""
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1)]), [], ""))
    h = fv.render_page("TOK", t="mine")
    at, pane = h.index("<form class=\"mol\" data-mol"), h.index('data-pane="list"')
    assert at < pane and h.index("</form>", at) < pane and h.index('<div class="wf-cols">') > at
    assert h.index(ui.FLOW_JS) < h.index(ui.MINEMEMO_JS) < h.index(ui.MINEDRAG_JS) < h.index(ui.MINELINE_JS)
    w = fv.render_page("TOK", t="work")
    assert "data-mol" not in w and ui.MINELINE_JS not in w


def test_issues_page_has_three_list_tabs():
    """`GET /issues` 의 목록 탭은 작업·내가 할 일·끝남 셋이다(이슈 #20152 판 1 → #20361) — 기술지원 탭(#20145 판 3)은 걷었다(이슈 #20243 판 3 작업 13, `/field`).
    탭 기억은 남기되 걷은 탭의 옛 기억(`field`)은 `web/flow.js` 가 실릴 때 지운다 — 지금 탭(`work`·`mine`·`done`)이면 그대로 둔다."""
    import ui
    with LiveConsole() as c:
        _s, body = c.get("/issues")
    assert 'data-pane="list"' in body and body.count(ui.FLOW_JS) == 1
    assert re.findall(r'data-wtab="(\w+)"', body.replace(ui.FLOW_JS, "")) == ["work", "mine", "done"]
    assert 'data-wtab="field"' not in body and "/issues?t=field" not in body
    lines = [ln for ln in ui.FLOW_JS.splitlines() if "wd.itab" in ln or "'mine'" in ln and "IK" in ln]
    assert "    var IK = 'wd.itab', iv = window.localStorage.getItem(IK);" in lines
    assert "    if (iv !== null && iv !== 'work' && iv !== 'mine' && iv !== 'done') window.localStorage.removeItem(IK);" in lines
    assert "wd.itab.hop" not in ui.FLOW_JS                                      # 건너간 해시 열쇠는 탭 맞춤(`tab_fit`) 몫이다
    assert "var IK = 'wd.itab' + WDB," in ui.FLOW_JS.based("/r/x")             # 사외 길 — 접두 붙은 열쇠


def test_render_page_failure_is_an_alert_with_way_to_list(monkeypatch):
    def boom(conn, now=None, **kw):
        raise RuntimeError("깨짐")
    monkeypatch.setattr(flow, "build", boom)
    h = fv.render_page("TOK")
    assert "작업 목록을 만들 수 없다" in h and "깨짐" in h and f'href="{fv.MADE_HREF}">만든 순</a>' in h and "view=list" not in h


def test_turn_view_has_no_outside_line(monkeypatch):
    """이슈 밖 줄(이슈 #20145 판 2)은 걷었다(이슈 #20256) — 차례별 쪽과 목록 조각 어디에도 그 자리와 받을 주소가 없다."""
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1)]), [], ""))
    h = fv.render_page("TOK")
    assert "data-wf-out" not in h and "/issues/outside" not in h and "이슈 밖" not in h
    assert "data-wf-out" not in fv.render_list(_rows([_issue(1)]), token="TOK")


def test_turn_view_drops_team_line_made_view_keeps_it(monkeypatch):
    """팀 서버 머리 줄(이슈 #2294 판 C 3.8)은 차례별에서 걷는다(설계 1절 — 정상이라는 말이 이슈를 밀었다). 맞춤 시각과 탈은 ⋯ 의
    「팀 서버」 줄로 `/team` 에 간다(이슈 밖 줄은 이슈 #20256 에서 걷었다). 만든 순은
    머리 줄을 그대로 싣고 ⋯ 에 「팀 서버」가 없다."""
    import console
    import team_fixture
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = tracker.connect()
    team_fixture.joined(conn)
    tracker.setting_set(conn, "team.last_pull", f"{dt.date.today().isoformat()}T14:02:00")
    tracker.setting_set(conn, "team.caught_up", "1")
    conn.commit()
    conn.close()
    with LiveConsole() as c:
        _s, turn = c.get("/issues")
        _s, made = c.get("/issues?view=made")
    item = '<a class="mi" href="/team">팀 서버 — 맞춤 14:02 · 보낼 것 0</a>'
    assert 'class="teamline' not in turn and item in turn and "팀 서버" in fv.toolbar("turn")
    assert 'class="teamline' in made and '<a class="mi" href="/team">' not in made


def test_team_menu_item_is_absent_when_not_joined():
    """합류하지 않은 콘솔의 ⋯ 에는 「팀 서버」가 없다(tests/test_team_page.py `test_not_joined_has_no_new_marks` 와 같은 규칙)."""
    h = fv.toolbar("turn")
    assert "팀 서버" not in h and 'href="/team"' not in h


def test_toolbar_only_on_the_issue_views():
    # 세션·머지 큐 화면에는 이슈 도구줄이 없다(spec 1113 §4.6 「세션·머지 큐 칩 — 뺀다」)
    assert "wf-seg" not in merge_queue.render_page("TOK")
    assert "wf-seg" not in sl.render_page("TOK", {}, now=NOW)
    with LiveConsole() as c:
        _s, flow_body = c.get("/issues")
    assert fv.toolbar("turn", layout_btn=fv.layout_button(auth.page_token(), "state"), foldall=True) in flow_body


def test_cost_and_elapsed_only_on_desktop():
    """비용·걸린 시간은 목록 폭 1200px 이상 한 줄 행의 꼬리 뒤에만 선다(이슈 #20145 r2 판단 19) — 그 밑과 두 줄 꼴(폰·좁은 창)은
    숨긴다(#2280 판단 87)."""
    css = open(CSS, encoding="utf-8").read()
    assert ".wf-cost{display:none}" in media_block(css, "@container wflist (max-width:1199px){")
    assert ".wf-cost{display:none}" in media_block(css, "@container wflist (max-width:899px){")


def test_bare_issues_is_flow_and_the_old_list_is_gone():
    with LiveConsole() as c:
        s, body = c.get("/issues")
        assert s == 200 and "<title>관제소 · 이슈</title>" in body and 'data-pane="list"' in body
        assert c.get_raw("/issues?view=list")[:2] == (302, "/issues?t=work")


# ── 리뷰 반영(#1082) — 목록으로·답할 구성원·패널 재개 토글 ────────────

def test_db_fail_back_link_is_the_list():
    _code, h, _loc = issues._db_fail(RuntimeError("잠김"))
    assert 'href="/issues">← 목록으로' in h


def test_answer_links_to_the_member_that_owns_the_open_decision():
    rep = _issue(11, _members=[{"id": 10, "state": "done", "done_at": "2026-10-13T18:00:00"},
                               {"id": 11, "state": "open", "done_at": None}])
    (r,) = _rows([rep], dcounts={10: 1})
    assert fv._ask_iid(r) == 10


def test_panel_decision_card_resume_toggle_returns_to_flow():
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "결정 이슈")
        tracker.add_decision(conn, iid, title="고를 것", body="", options=("가", "나"))
    finally:
        conn.close()
    panel = issues.decision_card("TOK", iid, "/issues", keep=(("back", flow.BACK),), anchor=False)
    tog = re.search(r'<form action="/issues/\d+/wait-decision".*?</form>', panel, re.S).group(0)
    assert '<input type="hidden" name="back" value="flow">' in tog
    detail = issues.decision_card("TOK", iid, "/issues")
    assert '<input type="hidden" name="back" value="detail">' in detail
    assert decisions.handle_wait_decision(iid, {"on": ["1"], "back": ["flow"]}) == (200, "", "/issues")
    assert decisions.handle_wait_decision(iid, {"on": ["0"], "back": ["flow"]}) == (200, "", "/issues")
    assert decisions.handle_wait_decision(iid, {"on": ["0"], "back": ["detail"]})[2] == f"/issues/{iid}"


def test_flow_js_keeps_a_typed_panel_composer_on_refresh():
    import ui
    js = ui.FLOW_JS
    # 갱신은 패널을 받아 보되(결정 판이 그새 답해졌는지 — 이슈 #2344 판 4) 안 낸 글이 있으면 갈지 않는다 — 행동은
    # test_flow_refresh_js.py 가 잰다
    assert "function dirty(except)" in js and "|| dirty() || " in js and "if (held()) {" in js and "defaultValue" in js


def test_every_panel_fragment_carries_its_key_and_the_close_button():
    """판에 서는 조각은 모두 열쇠(`data-panel`)와 닫기 단추를 단다 — 이슈 없는 행의 판과 받기 실패 판(flow.js 가 짓는다), 서버의
    실패 판도 같다(이슈 #20145)."""
    import ui
    assert ui.FLOW_JS.count("data-panel=\"' + esc(") == ui.FLOW_JS.count("'</p>' + X + '</div>") == 2
    assert fv.PANEL_X in ui.FLOW_JS and fv.PANEL_X in fv._panel_fail(7, "제목", "사유")


# ── 판 1 표시(이슈 #1116, spec 1113 §4.2~§4.5) — 구획 카드·순서, 동작 이름, 단추 꼴, 아이콘 ──────────────────

def _mixed_rows():
    """구획 넷과 동작 여럿이 다 서는 재료 — 내 차례(결정·카드·멈춤·승인·재시도), 진행 중(일하는 세션·머지 진행·이슈 없는
    세션), 최근 끝남(리포트 있음·없음), 대기."""
    rows = _rows([_issue(1), _issue(2), _issue(3), _issue(4), _issue(5), _issue(6), _issue(7),
                  _issue(8, "done", done_at=TODAY + "T09:00:00"), _issue(9, "done", done_at=TODAY + "T14:23:00"),
                  _issue(10)],
                 sess=[_sess(1, "wait", "decision", bg="11111111"), _sess(2, "wait", "card", bg="22222222"),
                       _sess(3, "wait", "relaunch", bg="33333333"), _sess(6, "work", "working", bg="66666666")],
                 merges=[_req(40, 4, "waiting"), _req(50, 5, "failed"), _req(70, 7, "running")],
                 reports={8: 42})
    return rows + _rows([], sess=[_sess(None, "work", "working", bg="ffffffff")])


def _by_key(h):
    return {re.match(r'<div class="wf-row(?: done)?(?: d)?(?: has-fu)?(?: bad)?" data-nav-item data-key="([^"]+)" data-ids="[^"]*" data-title="[^"]*"[^>]*>', b).group(1): b
            for b in _row_blocks(h)}


def test_sections_in_order_me_run_recent_done_wait_each_a_card():
    """작업 탭은 진행 중·내 차례·대기, 최근 끝남 구획은 셋째 탭 「끝남」에 선다(이슈 #20361)."""
    hw, hd = fv.render_list(_mixed_rows(), token="T"), fv.render_list(_mixed_rows(), tab="done", token="T")
    h = hw + hd
    assert re.findall(r'<section class="wf-b" id="wf-g-([a-z]+)"', hw) == ["run", "me", "wait"]
    assert re.findall(r'<section class="wf-b" id="wf-g-([a-z]+)"', hd) == ["done"]
    assert re.findall(r'<h2 class="wf-g"[^>]*><i class="wf-dot [a-z]+" aria-hidden="true"></i>([^<]+?) <span',
                      h) == ["진행 중", "내 차례", "대기", "최근 끝남"]
    # 머리는 카드(.wf-bl) 안 첫 줄, 행은 그 뒤(이슈 #20145 판단 11) — 섹션마다 카드 하나
    for b in ("run", "me", "done", "wait"):
        sec = h[h.index(f'id="wf-g-{b}"'):]
        sec = sec[:sec.index("</section>")]
        # 최근 끝남은 판정 층 머리가 카드 첫 자식이다(이슈 #2417 판단 12)
        first = r'<div class="wf-layer l-' if b == "done" else r'(?:<div id="wf-p-wait">)?(?:<div class="wf-row(?: done)?(?: d)?(?: has-fu)?"|<button type="button" class="wf-sf")'
        assert re.search(r'<div class="wf-bl"><h2 class="wf-g"[^>]*>.*?</h2>' + first, sec), b
    # 개수 알약은 구획 색 — 대기와 최근 끝남이 더는 같은 색이 아니다
    pills = dict(re.findall(r'id="wf-g-([a-z]+)".*?<span class="pill ([a-z]+)">', h))
    assert pills == {"me": "warn", "run": "acc", "done": "ok", "wait": "idle"}
    heads = "".join(re.findall(r'<h2 class="wf-g".*?</h2>', h))
    # 머리 아이콘은 없다(규칙 4) — 그 구획에 문제 행이 있을 때만 「문제 n」 앞 채운 경고 하나(이슈 #20145 r2 판단 40)
    assert "msr" not in re.sub(r'<span class="wf-gbad">.*?</span>문제 \d+</span>', "", heads)


def test_action_names_follow_what_happens():
    rows = _mixed_rows()
    want = {"issue-1": ("answer", "답하기"), "issue-2": ("reply", "답하기"), "issue-3": ("relaunch", "다시 띄우기"),
            "issue-4": ("approve", "승인"), "issue-5": ("retry", "재시도"), "issue-6": ("terminal", "터미널"),
            "issue-7": ("log", "로그"), "issue-8": ("report", "리포트"), "issue-9": ("open", "열기"),
            "issue-10": ("launch", "띄우기"), "bg-ffffffff": ("terminal", "터미널")}
    assert {r["key"]: (r["action"]["kind"], r["action"]["label"]) for r in rows} == want
    h = fv.render_list(rows, token="T")
    assert "이어하기" not in h




def test_rule4_icons_one_meaning_each_in_list_and_panel_actions():
    rows = {r["key"]: r for r in _mixed_rows()}
    # 행 동작에는 없다 — 최근 끝남 「끝」 층 머리 아이콘만 check_circle 이다(이슈 #2417 판단 22)
    h = fv.render_list(list(rows.values()), token="T")
    assert "check_circle" not in re.sub(r'<div class="wf-layer l-end"[^>]*>.*?</div>', "", h)


def test_every_icon_in_the_list_is_hidden_from_screen_readers():
    h = fv.render_list(_mixed_rows(), token="T")
    assert h.count('class="msr"') == h.count('class="msr" aria-hidden="true"') > 0


def test_recent_done_more_link_only_beyond_the_cap():
    few = _rows([_issue(i, "done", done_at=f"2026-10-0{i}T10:00:00") for i in range(1, flow.DONE_CAP + 1)])
    assert "최근 처리에서 더 보기" not in fv.render_list(few, tab="done", token="T")
    many = _rows([_issue(i, "done", done_at=f"2026-10-0{i}T10:00:00") for i in range(1, flow.DONE_CAP + 3)])
    h = fv.render_list(many, tab="done", token="T")
    sec = h[h.index('id="wf-g-done"'):h.index("</section>", h.index('id="wf-g-done"'))]
    assert len(re.findall(r'class="wf-row(?: done)?(?: d)?(?: has-fu)?"', sec)) == flow.DONE_CAP
    # 더 보기는 만든 순 「처리된 순」으로 간다(#2348 판단 79 — 옛 `/recent` 를 흡수). 오늘 처리 수가 없을 때만 옛 글이고(이슈 #20145
    # 판 2 작업 6), 있으면 「오늘 처리 전부 — …」가 같은 자리·같은 곳이다(`tests/test_flow_view.py`)
    assert flow.DONE_MORE_HREF == "/issues?view=made&order=done"
    assert re.search(r'</div><div class="wf-ends"><a class="wf-more" href="/issues\?view=made&amp;order=done" data-wmore[^>]*>'
                     r'최근 처리에서 더 보기</a></div>$', sec)
    today = fv.render_list(many, tab="done", token="T", ends={"unseen_more": 0, "today": {"close": 2, "merge": 0, "report": 0}})
    assert "최근 처리에서 더 보기" not in today and "오늘 처리 전부 — 닫힘 2 · 머지 0 · 리포트 0" in today


def test_one_off_header_actions_are_text_only():
    rows = _rows([_issue(i) for i in range(1, issues.WAIT_FOLD_AFTER + 3)]
                 + [_issue(99)], sess=[_sess(99, "wait", "relaunch", wait_min=sl.OLD_RELAUNCH_MIN + 5)])
    h = fv.render_list(rows, token="T")
    sums = re.findall(r"<summary data-nav-item[^>]*>(.*?)</summary>", h)
    assert len(sums) == 1         # 대기는 접이가 아니라 「모두」 줄이다(판단 40)
    for s in sums:
        assert "msr" not in s and s.startswith("오래 끊긴 회차")
    assert "wf-tolist" not in h and ">이슈 목록</a>" not in h   # 상태별 칩이 대신한다(spec 1113 §4.6)
    s = fv.strip("T", auto=True, pushes=[("edge", "EdgeSquare", 2, "", True)])
    assert re.search(r'<button type="submit" class="btn ghost sm"[^>]*>지금 push</button>', s)
    assert '<a class="wf-sg wf-tomq" href="/merge">머지 큐</a>' in s


def test_fold_summary_beats_the_shell_fold_inline_rule():
    """`.wf-fold>summary`(0,1,1)가 `details.fold-inline>summary`(0,1,2)에 져서 여백과 색이 빠지던 결함(spec 1113 §5)."""
    css = open(CSS, encoding="utf-8").read()
    assert "details.fold-inline.wf-fold>summary{padding:6px 12px;" in css
    assert not re.search(r"(?m)^\.wf-fold>summary\{", css)


def test_icon_button_padding_is_not_tied_to_the_batch_tile():
    css = open(CSS, encoding="utf-8").read()
    assert re.search(r"(?m)^\.btn\.icon\{padding-left:6px;padding-right:6px\}", css)
    assert ".bt-h .btn.icon" not in css
    # 1180px+ 블록의 `.btn.sm`(같은 특이도)보다 문서 뒤라야 이긴다
    assert css.index(".btn.icon{padding-left") > css.index(".btn.sm{min-height:28px")


# ── 판 2 끝난 모양(이슈 #1117, spec 1113 §4.1 ⋯ 메뉴·§4.4 두 층) ─────────────────────────────────────────

def _ended(iid, kind, *, bg, job_at, ended, job, live=False, group="ended", detail="판 끝"):
    r = _sess(iid, group, kind, bg=bg)
    r.update(live=live, ended=ended, job=job, job_at=job_at, detail=detail, last_state="", flow_only=False)
    return r


def _round_end(iid, bg="d0ne0001", job_at="2026-10-14T13:00:00"):
    return _ended(iid, "next", bg=bg, job_at=job_at, ended="done", job="done")


def _launch(row):
    """띄우기 줄 — ("post", 회차 bg) 는 그 회차를 바로 잇는 폼, ("link", "") 는 정보 면의 띄우기 칸, None 은 줄이 없다."""
    h = dict(fv.panel_lines(row, token="TOK")).get("launch")
    if h is None:
        return None
    bg = re.search(r'name="s" value="([^"]+)"', h)
    assert ('action="/sessions/launch"' in h and 'name="iid" value="1"' in h and 'name="back" value="flow"' in h) if bg else 'href="/issues/1#launch"' in h
    return ("post", bg.group(1)) if bg else ("link", "")


def test_round_end_rows_launch_the_next_round_in_one_press():
    (r,) = _rows([_issue(1)], sess=[_round_end(1)])
    assert (r["bucket"], r["layer"], _launch(r)) == ("done", "round", ("post", "d0ne0001"))
    (w,) = _rows([_issue(1)], sess=[_round_end(1, job_at="2026-10-05T10:00:00")])
    assert (w["bucket"], _launch(w)) == ("wait", ("post", "d0ne0001"))


@pytest.mark.parametrize("make, want", [
    (lambda: _rows([_issue(1, "done", done_at=TODAY + "T10:00:00")], sess=[_round_end(1)]), None),          # 닫힘 층
    (lambda: _rows([_issue(1)], sess=[_ended(1, "quiet", bg="7d0e0001", job_at="2026-10-14T14:00:00", ended="",
                                             job="done", live=True, group="work")]), None),                 # 산 세션
    (lambda: _rows([_issue(1)], sess=[_ended(1, "stopped", bg="5t0p0001", job_at="2026-10-12T10:00:00",
                                             ended="stopped", job="stopped")]), ("link", "")),               # 세움(대기)
    (lambda: _rows([_issue(1)], sess=[dict(_sess(1, "wait", "relaunch"), live=False)]), ("post", "aaaaaaaa")),  # 끊김
    (lambda: _rows([_issue(1)]), ("link", "")),                                                              # 시작 전
])
def test_launch_line_of_the_other_rows(make, want):
    (r,) = make()
    assert _launch(r) == want


# ── 브랜치 바로가기(이슈 #1119, spec 1113 §4.7) ─────────────────────────────

@pytest.fixture
def held_branch(tmp_path, monkeypatch, code_server_base):
    """`feat-x` 를 edge 워크트리 하나(`i1-feat`)가 잡고 있는 상태 — 맵과 허용목록을 함께 돌린다."""
    import config
    import links
    import livediff
    root = tmp_path / "edge"
    root.mkdir()
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(root))
    wt = livediff.WT("i1-feat", str(root / ".worktrees" / "i1-feat"), str(root), "develop")
    monkeypatch.setattr(links, "branch_map_for", lambda repo: {"feat-x": [wt.path]} if repo == "edge" else {})
    monkeypatch.setattr(links, "worktree_index", lambda: {wt.slug: wt})
    return wt


def _with_shortcuts(rows_):
    import links
    return flow.attach_shortcuts(rows_, links.Probe())


def test_panel_carries_the_three_shortcuts(held_branch):
    """브랜치 코드 · code-server · 관전이 줄 하나씩 — code-server 는 관제소 밖 앱이라 새 탭이다."""
    (r,) = _with_shortcuts(_rows([_issue(1)], merges=[_req(5, 1, "waiting")]))
    got = re.findall(r'<a data-pl="code"( target="_blank" rel="noopener")?[^>]* href="([^"]+)"><span class="msr" aria-hidden="true">([a-z_]+)</span> <span class="g">([^<]+)</span></a>',
                     dict(fv.panel_lines(r))["code"])
    assert [g[1:] for g in got] == [("/code/edge/feat-x/changes?base=develop", "difference", "브랜치 코드"),
                                    ("/o/i1-feat", "open_in_new", "code-server"), ("/live/i1-feat", "remove_red_eye", "관전")]
    assert [bool(g[0]) for g in got] == [False, True, False]


def test_flow_row_without_branch_has_no_shortcut_lines():
    (r,) = _with_shortcuts(_rows([_issue(1)]))
    assert r["shortcuts"] == [] and "code" not in dict(fv.panel_lines(r))


def test_merged_flow_row_code_shortcut_is_the_merge_commit(held_branch):
    sha = "0123abcd" * 5
    req = dict(_req(5, 1, "merged"), detail=sha + " 머지 완료")
    (r,) = _with_shortcuts(_rows([_issue(1)], merges=[req]))
    assert r["shortcuts"][0] == ("코드", f"/git/edge/{sha}", "difference")
    assert "/code/edge/feat-x/changes" not in fv.row_html(r, token="TOK") and f"/git/edge/{sha}" in dict(fv.panel_lines(r))["code"]


# ── 이슈 #2417 — 최근 끝남 그림: 판정 층 머리·7일 접이·리포트 칸·후속 줄·수·불러오는 중(판단 12·19~23·29·30·37) ──

def _fact(iid, state="open", *, sess_n=0, end_kind="", rep_n=0, title=None):
    return {"title": title or f"이슈 {iid}", "state": state, "tags": "", "end_kind": end_kind, "done_at": "",
            "archived_until": "", "sess_n": sess_n, "sid8": "", "mine": "", "rep_n": rep_n,
            "rep_last": 90 + rep_n if rep_n else None, "rep_title": "리포트" if rep_n else "", "files_n": 0}


def _closed(iid, *, ago=dt.timedelta(hours=1)):
    return _issue(iid, "done", done_at=(NOW - ago).strftime("%Y-%m-%dT%H:%M:%S"))


def _verdict_rows():
    """판정 셋이 하나씩 — 닫힌 #1(띄운 적 없는 후속 #2 → 띄울 차례), #3(도는 후속 #4 → 후속 확인), #5(후속 없음 → 끝)."""
    return _rows([_closed(1), _issue(2), _closed(3, ago=dt.timedelta(hours=2)), _issue(4, "doing"),
                  _closed(5, ago=dt.timedelta(hours=3))],
                 sess=[_sess(4, "work", "working")], followups={1: [(2, "부모 연결")], 3: [(4, "부모 연결")]},
                 ffacts={1: _fact(1, "done", rep_n=1), 2: _fact(2), 3: _fact(3, "done"),
                         4: _fact(4, "doing", sess_n=1), 5: _fact(5, "done")})


def _done_sec(h):
    return h[h.index('id="wf-g-done"'):h.index("</section>", h.index('id="wf-g-done"'))]


def _text(h):
    return re.sub(r"<[^>]+>", "", h)


def test_done_section_has_three_verdict_layers_in_order():
    sec = _done_sec(fv.render_list(_verdict_rows(), tab="done", token="T"))
    assert sec.count('<div class="wf-bl">') == 1
    heads = re.findall(r'<div class="wf-layer l-(\w+)" role="heading" aria-level="3" title="([^"]+)">(.*?)</div>', sec)
    assert [k for k, _t, _b in heads] == ["launch", "check", "end"]
    for (key, title, body), v in zip(heads, flow.VERDICTS):
        assert f'aria-hidden="true">{v[3]}</span>' in body                      # 아이콘 launch·visibility·check_circle
        assert f"<b>{v[1]}</b> <span>· {v[2]}</span>" in body
        assert title == v[5]
        assert 'class="ch' not in body                                          # 칸 이름은 걷었다 — 행이 칸을 두 줄로 나눈다(이슈 #20284)
    assert sec.index("l-launch") < sec.index('data-key="issue-1"') < sec.index("l-check") \
        < sec.index('data-key="issue-3"') < sec.index("l-end") < sec.index('data-key="issue-5"')
    assert re.search(r'<div class="wf-bl"><h2 class="wf-g".*?</h2><div class="wf-layer l-launch"', sec)
    assert "띄울 차례 — 다시 띄우거나 후속을 띄워야 넘어간다 — 7일 안 전부, 7일 넘은 것은 접이에" in sec
    assert flow.VERDICTS[2][2] == "이어 할 일 없음 · 최근 5개"
    assert not hasattr(flow, "LAYERS")                                         # 옛 두 층 표는 걷었다


def test_single_verdict_layer_still_gets_its_head():
    h = fv.render_list(_rows([_closed(5)], ffacts={5: _fact(5, "done")}), tab="done", token="T")
    assert re.findall(r'<div class="wf-layer l-(\w+)"', h) == ["end"]
    (r,) = _rows([_issue(1)], sess=[_round_end(1)])
    assert r["verdict"] == "launch"
    assert re.findall(r'<div class="wf-layer l-(\w+)"', fv.render_list([r], tab="done", token="T")) == ["launch"]


def _old_launch_rows():
    week = dt.timedelta(days=8)
    return _rows([_closed(1, ago=week), _issue(2), _closed(3, ago=week + dt.timedelta(hours=1)), _issue(4),
                  _closed(5, ago=dt.timedelta(hours=1)), _issue(6)],
                 followups={1: [(2, "부모 연결")], 3: [(4, "부모 연결")], 5: [(6, "부모 연결")]},
                 ffacts={i: _fact(i, "done" if i % 2 else "open") for i in range(1, 7)})


def test_old_rows_fold_at_the_end_of_their_layer():
    rows = _old_launch_rows()
    sec = _done_sec(fv.render_list(rows, tab="done", token="T"))
    fold = re.search(r'<details class="fold-inline wf-fold" data-keep="wf-old-launch" data-keep-tab="wf-old-launch">'
                     r'<summary data-nav-item data-key="fold-wf-old-launch" tabindex="0">([^<]+)'
                     r'<span class="ids"> — ([^<]+)</span></summary>', sec)
    assert fold and fold.group(1) == "7일 넘은 띄울 차례 2건" and fold.group(2) == "#1 · #3"
    assert sec.index('data-key="issue-5"') < sec.index("wf-old-launch") < sec.index('data-key="issue-1"')
    # 거를 때는 펴서 맞는 행을 보인다(판단 35)
    hq = fv.render_list(rows, tab="done", token="T", q="이슈")
    assert '<details class="fold-inline wf-fold" data-keep="wf-old-launch" data-keep-tab="wf-old-launch" open>' in hq


def _row_of(h, iid):
    return next(b for b in _row_blocks(h) if f'data-key="issue-{iid}"' in b)


def test_done_row_shows_report_count_and_followup_line():
    fids = [1619, 1620, 1621, 1622]
    rows = _rows([_closed(1611), _closed(1619)] + [_issue(i) for i in fids[1:]],
                 followups={1611: [(i, "부모 연결") for i in fids]},
                 ffacts={1611: _fact(1611, "done", rep_n=1), 1619: _fact(1619, "done"),
                         **{i: _fact(i) for i in fids[1:]}})
    row = next(r for r in rows if r["iid"] == 1611)
    b = _row_of(fv.render_list(rows, tab="done", token="T"), 1611)
    assert re.match(r'<div class="wf-row done d has-fu"', b)
    assert '<span class="wf-rep"><span class="wf-rep-k">리포트 </span>1</span>' in b         # 폰 「리포트 1」, 데스크톱 「1」
    assert _text(fv.fu_line(row)) == "후속 4 · 열림 3 · #1620 대기 · 띄운 적 없음 외 3"
    assert '<span class="nw-k st-warn">대기 · 띄운 적 없음</span>' in fv.fu_line(row)
    assert fv.fu_line(row) in b
    assert f'<span class="wf-st" data-lp-m title="{fv.st_title(row)}">{fv.row_tail(row)}</span>' in b
    # 행 안 차례 — 표지 · 제목 · 리포트 · 후속 · 꼬리
    order = [b.index(c) for c in ('class="wf-ic"', 'class="wf-t"', 'class="wf-rep', 'class="wf-fl', 'class="wf-st"')]
    assert order == sorted(order)
    go = b[b.index('<a class="wf-go"'):b.index("</a>")]
    # 행 아이콘은 앞자리 표지 하나(이슈 #20145 r2 판단 12) — 둘째 msr 은 좁은 꼴 꼬리 앞 같은 표지다(이슈 #20284, CSS 가 하나만 보인다)
    assert go.count('class="msr') == 2 and go.count("<svg") == 0
    assert f'<span class="wf-mk2">{fv.lead_mark(row)}</span>' in go


def test_followup_line_counts_open_and_more_only_from_two():
    one = _rows([_closed(1), _issue(2)], followups={1: [(2, "부모 연결")]}, ffacts={1: _fact(1, "done"), 2: _fact(2)})
    assert _text(fv.fu_line(next(r for r in one if r["iid"] == 1))) == "후속 1 · #2 대기 · 띄운 적 없음"
    shut = _rows([_closed(1), _closed(2), _closed(3)], followups={1: [(2, "부모 연결"), (3, "[인계] 로그")]},
                 ffacts={1: _fact(1, "done"), 2: _fact(2, "done"), 3: _fact(3, "done")})
    assert _text(fv.fu_line(next(r for r in shut if r["iid"] == 1))) == "후속 2 · #2 닫힘 외 1"
    assert fv.fu_line(next(r for r in _rows([_issue(9)]))) == ""                 # 최근 끝남이 아닌 행은 칸이 없다


def test_done_row_without_followups_draws_nothing_in_empty_cells():
    """리포트·후속이 없는 최근 끝남 행 — 빈 칸 표식(`none`)은 싣되 데스크톱은 그리지 않는다(칸 이름이 없어 「없음 없음」이 뜻이 없다,
    이슈 #20284). 폰은 「리포트 없음」(머리글 `.wf-rep-k`)만 서고 후속 줄은 숨는다."""
    rows = _rows([_closed(5)], ffacts={5: _fact(5, "done")})
    b = _row_of(fv.render_list(rows, tab="done", token="T"), 5)
    assert re.match(r'<div class="wf-row done d"', b) and "has-fu" not in b
    assert '<span class="wf-fl none"></span>' in b
    assert '<span class="wf-rep none"><span class="wf-rep-k">리포트 </span>없음</span>' in b
    css = open(CSS, encoding="utf-8").read()
    assert 'none::after' not in css[css.index(".wf-rep,.wf-fl{"):css.index("/* 데스크톱 꼴 최근 끝남 행")]
    assert ".wf-row.d :is(.wf-rep,.wf-fl).none{display:none}" in media_block(css, "@container wflist (min-width:900px){")
    narrow = media_block(css, "@container wflist (max-width:899px){")              # 흐름 행의 둘째 줄 꼴 블록 — 리포트·후속은 시트와 판에 있다
    assert ">:is(.wf-mk2,.wf-rep,.wf-fl){display:none}" in narrow


def test_team_done_row_shows_dashes():
    rows = _rows([_closed(2500), _issue(2501)], followups={2500: [(2501, "부모 연결")]},
                 ffacts={2500: _fact(2500, "done", rep_n=3), 2501: _fact(2501)}, team={2500})
    row = next(r for r in rows if r["iid"] == 2500)
    assert fv.rep_cell(row) == '<span class="wf-rep team">—</span>'
    assert fv.fu_line(row) == '<span class="wf-fl team">—</span>'
    assert "has-fu" not in _row_of(fv.render_list(rows, tab="done", token="T"), 2500)


def test_handoff_missing_line():
    rows = _rows([_closed(7)], ffacts={7: _fact(7, "done", end_kind="인계")})
    (row,) = rows
    # 인계로 막힌 행 — 꼬리가 「받은 이슈 모름 · 인계로 닫힘」을 말하니 후속 줄은 비운다(이슈 #20361 머지 리뷰)
    assert row["handoff_block"] and _text(fv.fu_line(row)) == ""
    h = _row_of(fv.render_list(rows, token="T"), 7)
    assert re.match(r'<div class="wf-row done d has-fu"', h)
    assert "받은 이슈 모름 · 인계로 닫힘" in _text(h)                          # 꼬리 첫 값


def test_pill_and_subtitle_count_the_same_rows():
    rows = _old_launch_rows()
    assert fv.bucket_counts(rows)["done"] == 1                                 # 접이 둘은 빠진다
    h = fv.render_list(rows, tab="done", token="T", sub=fv.subtitle(rows))
    assert re.search(r'최근 끝남 <span class="pill ok">1</span>', h)
    assert "최근 끝남 1 ·" in fv.subtitle(rows, "done") and "최근 끝남 0 ·" in fv.subtitle(rows)      # 작업 탭에는 안 선다
    # 정지 행은 서되 세지 않는다(이슈 #20141)
    halts = [("edge", "2026-10-14T10:00:00 · 게이트 실패")]
    hh = fv.render_list(rows, token="T", halts=halts, now=NOW)
    assert re.search(r'내 차례 <span class="pill warn">0</span>', hh) and 'data-key="halt-edge"' in hh
    assert fv.subtitle(rows).startswith("내 차례 0 ·")


def test_all_old_done_section_still_draws_with_zero_pill():
    rows = [r for r in _old_launch_rows() if r["iid"] != 5]
    sec = _done_sec(fv.render_list(rows, tab="done", token="T"))
    assert re.search(r'최근 끝남 <span class="pill ok">0</span>', sec) and "wf-old-launch" in sec


def test_pending_notice_replaces_the_session_pending_alert(monkeypatch):
    rows = _rows([_issue(1, "doing")], sess_pending=True)
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (rows, [], sl.PENDING))
    h = fv.render_list_fragment("TOK")
    assert "data-pending" in h and "세션 상태를 받는 중" in h
    assert "진행 중 이슈의 꼬리가 잠시 비어 있다. 끝난 이슈의 리포트·후속은 이미 맞다" in h
    assert "세션 상태를 모으는 중이다" not in h
    assert fv.FLOW_PENDING.startswith("<div data-pending>")
    (r,) = rows
    assert r["pending"] and '<span class="nw-k st-mute">세션 상태 받는 중</span>' in fv.tail(r)


def test_pending_notice_is_quiet_on_the_mine_tab(monkeypatch):
    """「내가 할 일」 탭은 받는 중 알림을 판 위에 세우지 않는다 — 완료(`/issues/<id>/state`)가 세션 목록 캐시를 비우면 다음 목록에
    알림이 서서 판이 64~72px 밀린다(최종 리뷰 3). 5초 재조회 표식 `data-pending` 은 숨긴 채 남긴다(web/flow.js). 작업 탭은 그대로."""
    rows = _rows([_issue(1, "doing")], sess_pending=True)
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (rows, [], sl.PENDING))
    h = fv.render_list_fragment("TOK", t="mine")
    assert "<div data-pending hidden></div>" in h
    assert "세션 상태를 받는 중" not in h and fv.FLOW_PENDING not in h
    w = fv.render_list_fragment("TOK", t="work")
    assert fv.FLOW_PENDING in w


def test_done_row_css_contract():
    css = open(CSS, encoding="utf-8").read()
    # 데스크톱 후속 줄은 2줄 꼬리 뒤 오른쪽 240px(164 + 틈 12 + 리포트 64, 이슈 #20284 2.3절) — 자리가 모자라면 0 까지 준다
    desk = media_block(css, "@container wflist (min-width:900px){")
    # 맨 오른쪽 모델 열 72px 가 하나 붙어 끝에서 센 줄 번호가 하나씩 밀린다(이슈 #20361)
    assert ".wf-row.d .wf-go{grid-template-columns:20px 144px minmax(0,1fr) minmax(0,164px) 64px auto 72px}" in desk
    assert ".wf-row.d .wf-fl{grid-column:-5/-3;grid-row:2}" in desk and ".wf-row.d .wf-rep{grid-column:-4/-3;grid-row:1" in desk
    layer = css_rule(css, ".wf-layer")
    assert "min-height:max(min(var(--rowfloor, 24px), 24px), calc(24px * var(--uz, 1)))" in layer and "font-size:calc(12px * var(--uz, 1))" in layer
    assert "font-size:calc(14px * var(--uz, 1))" in css_rule(css, ".wf-g")
    assert re.search(r"\.wf-layer\.l-launch[^{]*\{color:var\(--warn\)\}", css)
    assert re.search(r"\.wf-layer\.l-check[^{]*\{color:var\(--accent\)\}", css)
    assert re.search(r"\.wf-layer\.l-end[^{]*\{color:var\(--muted\)\}", css)
    assert ".wf-row.has-fu .wf-go" not in css                                          # 후속 줄 행 높이 갈래는 둘째 줄 꼴에서 걷었다(이슈 #20361)


def test_no_match_shows_one_next_step():
    """판단 32(계획 어긋난 사실 12) — 차례별 거르기 0건은 묶음 머리 없이 0건 줄(공용 `ui.filter_zero` — 「통합 검색에서 「q」 찾기」
    단추, 이슈 #20007 판 3) + 다음 걸음 하나. 만든 순 전체에도 없으면(made_n 0) 「끝난 이슈까지 찾아봤다」 한 줄, 있으면 「끝난
    이슈까지 만든 순에서 보기 — n건」. 못 셌으면(None) 만든 순 줄. 0건이면 「통합 검색에서 더 찾기」 줄은 없다(0건 줄 단추가 같은 일)."""
    rows = _rows([_issue(1, title="대화 면 고치기")])
    zero_line = ('<div class="fbox-zero" data-wd-fzero data-subj="이슈가"><p data-wd-fzt>「없는말」에 맞는 이슈가 없다</p>'
                 '<a class="btn ghost" data-sw-q="없는말" href="/search?q=%EC%97%86%EB%8A%94%EB%A7%90" data-search="/search?q=" data-keep-label="next">'
                 '<span class="msr" aria-hidden="true">search</span><span data-wd-fzb>통합 검색에서 「없는말」 찾기</span></a></div>')
    zero = fv.render_list(rows, token="TOK", q="없는말", made_n=0)
    assert zero_line in zero and "끝난 이슈까지 찾아봤다" in zero and "data-made" not in zero
    three = fv.render_list(rows, token="TOK", q="없는말", made_n=3)
    assert zero_line in three and "끝난 이슈까지 찾아봤다" not in three
    assert "끝난 이슈까지 만든 순에서 보기<span" in three and "— 3건" in three
    unknown = fv.render_list(rows, token="TOK", q="없는말")
    assert zero_line in unknown and "data-made" in unknown
    for h in (zero, three, unknown):
        assert '<section class="wf-b"' not in h and "통합 검색에서 더 찾기" not in h and h.count('data-sw-q=') == 1
    assert three.count('class="wf-guide"') == unknown.count('class="wf-guide"') == 1 and 'class="wf-guide"' not in zero
    hit = fv.render_list(rows, token="TOK", q="대화", made_n=0)        # 0건이 아니면 길잡이 두 줄 그대로
    assert "data-mn" not in hit and "0건</span>" not in hit                     # 제목 층만 맞은 때의 「— 0건」은 싣지 않는다(이슈 #20645)
    assert "data-made" in hit and "통합 검색에서 더 찾기" in hit and '<div class="fbox-zero" data-wd-fzero data-subj="이슈가" hidden>' in hit


# ── 행 꼴과 제목 줄 수(이슈 #20284 Task 3 — 3절 「구현이 할 일(G)」·2.3절·14절) ─────────────────

def test_title_lines_setting(monkeypatch):
    """제목 줄 수는 사람 설정(`issues.row_title_lines`)이고 목록 뿌리가 CSS 변수로 싣는다 — 쪽과 30초 조각이 같은 뿌리라 함께 바뀐다.
    못 읽으면 한 줄(`sessionlist.cost_view` 와 같은 관용)."""
    import defaults
    import people
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1)]), [], ""))

    def root(h):
        return re.search(r'<div class="wf-list lite"[^>]*>', h).group(0)
    assert root(fv.render_page("TOK")).endswith(' style="--row-title-lines:1">')
    conn = tracker.connect()
    assert fv.title_lines(conn) == 1
    tracker.setting_set(conn, "issues.row_title_lines", "2")
    assert fv.title_lines(conn) == 2
    tracker.setting_set(conn, "issues.row_title_lines", "9")                   # 선택지 밖은 공장값
    assert fv.title_lines(conn) == 1
    tracker.setting_set(conn, "issues.row_title_lines", "2")
    conn.close()
    assert root(fv.render_page("TOK")).endswith(' style="--row-title-lines:2">')
    assert root(fv.render_list_fragment("TOK")).endswith(' style="--row-title-lines:2">')
    assert "style=" not in root(fv.render_list(_rows([_issue(1)]), token="TOK"))   # 값을 안 받으면 CSS 공장값(1)

    class Broken:
        def execute(self, *a, **k):
            raise RuntimeError("깨짐")
    assert fv.title_lines(Broken()) == 1
    s = defaults.spec("issues.row_title_lines")
    assert (s.group, s.label, s.kind, s.options, s.default, s.scope) == (
        "ui", "이슈 목록 제목 줄 수", "select", (("1", "한 줄"), ("2", "두 줄")), "1", "person")
    assert s.help == "폰과 좁은 창에서 이슈 제목을 몇 줄까지 보일지. 두 줄이면 한 화면에 드는 행이 8개에서 6개로 준다"
    assert "issues.row_title_lines" in people.PERSON_KEYS


def test_row_css_contract():
    """좁은 꼴(목록 900 밑)은 둘째 줄 꼴(이슈 #20361 A3) — 「제목 / [표지 14][단계 칸][꼬리 한 줄 flex]」, 데스크톱 꼴은 두 줄 grid 48px 에 꼬리 한 줄
    말줄임. 꼬리 값 사이 점은 `::before` 하나다(판단 8). 둘째 표지(`.wf-mk2`)는 어느 폭에서도 안 그린다. 시트 제목은 줄 제한이 없다."""
    css = open(CSS, encoding="utf-8").read()
    narrow = media_block(css[css.index(".wf-go{"):], "@container wflist (max-width:899px){")
    assert ".wf-row:not(.mb-row)>.wf-go>.wf-ic{display:flex;grid-column:1;grid-row:2;width:14px;height:calc(18px * var(--uz, 1))}" in narrow
    assert "display:none" in re.search(r"\.wf-row:not\(\.mb-row\)>\.wf-go>\.wf-sg:empty\{([^}]*)\}", narrow).group(1)
    st = re.search(r"\n  \.wf-row:not\(\.mb-row\)>\.wf-go>\.wf-st\{([^}]*)\}", narrow).group(1)
    assert "display:flex" in st and "flex-wrap:wrap" in st and "height:calc(18px * var(--uz, 1))" in st and "overflow:hidden" in st and "line-clamp:none" in st
    # 꼬리 칸 높이·둘째 줄 트랙은 글 줄 높이(calc(18px * var(--uz, 1)))와 같은 배율이다 — 고정 18px 이면 보기 배율 0.857 에서 밀린 줄 윗부분이 비친다
    assert "grid-template-rows:auto calc(18px * var(--uz, 1))" in narrow and not re.search(r"(?<![(\d])18px[;}]", narrow.split(".wf-st>.wf-v{")[0])
    # 폰 모델 값이 선 꼬리는 한 줄 — 첫 값이 말줄임으로 자리를 내주고 모델 뒤 값은 안 그린다(독립 확인 2회차)
    assert ".wf-row:not(.mb-row)>.wf-go>.wf-st:has(>.wf-v.xf){flex-wrap:nowrap}" in narrow and ".wf-st>.wf-v.xf~.wf-v{display:none}" in narrow
    t = re.search(r"\n  \.wf-row:not\(\.mb-row\) \.wf-t\{([^}]*)\}", narrow).group(1)
    assert "-webkit-line-clamp:var(--row-title-lines,1)" in t and "line-clamp:var(--row-title-lines,1)" in t and "grid-column:1/-1" in t
    # 값 칸: 폰 글·폰에서 뺄 값·폰 모델 값·첫 보이는 값, 점은 값 앞 ::before 하나(줄 끝에 안 남는다)
    assert ".wf-st>.wf-v{flex:none;white-space:nowrap}" in narrow and ".wf-st>.wf-v>.vm{display:inline}" in narrow
    assert ".wf-st>.wf-v>.vf,.wf-st>.wf-v.xm{display:none}" in narrow and ".wf-st>.wf-v.xf{display:block}" in narrow
    assert ".wf-st>.wf-v.m1{flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis}" in narrow
    assert re.search(r'\.wf-st>\.wf-v\.m1::before,\.wf-st>\.wf-v:not\(\.xm\)~\.wf-v:not\(\.xm\)::before\{content:"·";margin:0 4px', narrow)
    assert ".wf-mk2{display:inline" not in css and ".wf-rep-k{display:inline}" not in css
    assert ".wf-layer .ch" not in css                                                   # 층 머리 칸 이름은 걷었다
    go = css_rule(css, ".wf-go")
    assert "display:grid" in go and "min-height:max(var(--rowfloor, 24px), calc(48px * var(--uz, 1)))" in go and ";height:" not in go
    assert "grid-template-columns:20px 144px minmax(0,1fr) auto" in go
    desk_st = css_rule(css, ".wf-st")
    assert "white-space:nowrap" in desk_st and "text-overflow:ellipsis" in desk_st and "max-width" not in desk_st
    assert "display:none" in css_rule(css, ".wf-mk2")                                # 데스크톱은 왼쪽 열이 표지 — 읽기도 한 번
    sd = css[css.index(".sd-head .sd-t{"):]
    assert "line-clamp" not in sd[:sd.index("}")]


def test_row_state_css():
    """행 상태 CSS(이슈 #20361 작업 7) — 둘째 줄 꼴·고정 행 옆 칸·데스크톱 모델 열·고정 묶음·나눔·접이·표지 칸 넘침."""
    css = open(CSS, encoding="utf-8").read()
    # 폰에서 뺄 값은 좁은 꼴에서만 숨고, 데스크톱에서 뺄 폰 모델 값(xf)·모델 열·폰 글(vm)은 데스크톱에서 숨는다(임시 세 줄은 걷었다)
    assert ".wf-v.xm{display:none}" in css and ".wf-md,.wf-v.xf,.wf-v>.vm{display:none}" in css and "TEMPORARY" not in css
    # 모델 열은 데스크톱 꼴에서만 서고, 모든 행(고정 행도) 오른쪽 44px 로 칸 x 를 맞춘다. 기본 모델은 흐림
    desk = media_block(css, "@container wflist (min-width:900px){")
    assert ".wf-md.d{color:var(--muted);font-weight:400}" in desk and ".wf-md{display:block;width:72px;grid-column:-2/-1;grid-row:1/3" in desk
    assert ".wf-row:not(.mb-row,.kid)>.wf-go{padding-right:44px}" in desk and ".wf-go{grid-template-columns:20px 144px minmax(0,1fr) auto 72px}" in desk
    assert ".wf-md.d" not in css.replace(desk, "")
    # 고정 행 — 손잡이는 오른쪽 끝(데스크톱은 떠 있고 32px), 왼쪽 위로 뜨던 옛 규칙은 내가 할 일 보드 행에만
    assert ".wf-row.pin>.wf-pin-h{position:absolute;right:0;left:auto" in desk
    assert ".wf-row[data-pin-iid]>.wf-pin-h{position:absolute;left:0" not in css
    assert re.search(r"\.wf-row\.mb-row\[data-pin-iid\]>\.wf-pin-h\{position:absolute;left:0", css)
    # 고정 묶음 — 띠 없이 선 하나, 비면 숨김. 접이와 빈 줄. 고정 칩과 대기|예약 나눔은 걷었다(이슈 #20619)
    assert ".wf-pins{border-bottom:1px solid var(--control-border)}" in css and ".wf-pins:empty{display:none}" in css
    assert ".wf-pinc" not in css and ".wf-wseg" not in css and "p.wf-none{" in css
    sf = css_rule(css, ".wf-sf")
    assert "border-top:1px solid var(--border)" in sf
    assert ".wf-sf[aria-expanded=true] .msr{transform:rotate(180deg)}" in css
    assert "transition:none" in css[css.index(".wf-sf .msr{transition"):css.index("@media (max-width:1179px) and (pointer:coarse){.wf-sf")]
    # 좁은 꼴 고정 행 — 펼침 칸(xp)은 다른 행처럼 오른쪽 끝이고(이슈 #20681) 빈 자리(xs)는 없다. 터치 44, 마우스 좁은 창(768 등)은 32
    assert ".wf-row.pin>.wf-xp{order:1;flex:0 0 44px}" in css and ".wf-row.pin>.wf-xs{display:none}" in css
    fine = media_block(css, "@media (pointer:fine){\n  @container wflist (max-width:899px){")
    assert ".wf-xp,.wf-row.pin>.wf-xp,.wf-row.pin>.wf-pin-h{flex:0 0 32px;min-width:0}" in fine
    assert css.index(".wf-row.pin>.wf-xp{order:1;flex:0 0 44px}") < css.index(fine)   # 32 가 뒤라 같은 힘이면 이긴다
    # 어두움에서 번지던 표지 칸
    assert "overflow:hidden" in css_rule(css, ".wf-ic")
    # 막는 이슈 형편 낱말 색은 차례(data-rank)를 읽는다 — 새 색 값 없이 토큰만
    assert '.wf-v[data-v=cause]>b.k[data-rank="0"]{color:var(--danger)}' in css


def test_hint_mentions_hidden_values():
    """안내 줄·범례가 숨은 값 가는 길과 관련 이슈 펼침을 말한다(이슈 #20284 Task 8) — 폰은 길게 누름 시트와 끝 칸, 데스크톱은 한 번
    누름 판과 왼쪽 칸·→. 새 글이라 열쇠도 새로 받아 닫은 사람에게 한 번 더 뜬다(#20255 `HINT_KEY_DESK` 선례)."""
    phone = "길게 누르면 잘린 값까지 이 행의 값이 다 보인다 · 끝 칸을 누르면 관련 이슈가 펼쳐진다"
    desk = "한 번 누르면 오른쪽 판에 이 행의 값이 다 보인다 · 왼쪽 칸이나 → 로 관련 이슈를 펼"
    assert all("「모두 펼치기」" in t for t in (fv.HINT_PHONE, fv.HINT_DESK))      # 한꺼번에 펴는 길(이슈 #20681)
    assert phone in fv.HINT_PHONE and phone in fv.LEGEND_TOUCH
    assert desk in fv.HINT_DESK and desk in fv.LEGEND_DESK
    h = fv.talk_hint()
    assert phone in h[h.index('class="wf-hp"'):h.index('class="wf-hd"')]
    assert desk in h[h.index('class="wf-hd"'):]
    # 옛 열쇠(#20145 `wd:one-list-hint`, #20255 `wd:row-press-hint`)와 다른 새 열쇠 둘 — JS 가 같은 글을 쓴다
    old = ("wd:one-list-hint", "wd:row-press-hint", "wd:tap-talk-hint2")
    assert fv.HINT_KEY not in old and fv.HINT_KEY_DESK not in old and fv.HINT_KEY != fv.HINT_KEY_DESK
    assert f"KEY = PHONE.matches ? '{fv.HINT_KEY}' : '{fv.HINT_KEY_DESK}';" in ui.FLOW_JS
    assert not any(f"'{k}'" in ui.FLOW_JS for k in old)


# ── 매주 하는 일의 탭 수(이슈 #20152 판 3 작업 6) ──

def test_tab_count_matches_head_with_ready_draft(monkeypatch, tmp_path):
    """기한이 내일인 매주 이슈의 초안(리포트)이 와 있으면 「오늘 n」 에 들고, 탭 수와 「지금 할 것」 머리가 같은 수이며 그 구획 첫 행이 그 이슈다 —
    실제 DB 에서 `_attach_week`(반복 줄·작업·리포트)가 `row["week"]` 를 싣는 길을 지난다."""
    from test_repo_jobs import _job, _manifest, _register
    import batch
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    import sessguard
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    weekly = """\
    [[jobs]]
    key = "weekly"
    name = "주간보고 초안"
    action = "session"
    prompt = "주간보고 초안을 쓴다"
    when = [{ dow = "wed", at = "08:30" }]
    """
    conn = tracker.connect()
    try:
        _register(conn, tmp_path, _manifest(weekly))
        batch.sync_repo_jobs(conn, "2026-10-13T01:00:00")
        tracker.batch_set_enabled(conn, _job(conn, "repo.rk.weekly")["id"], True)
        other = new_issue(conn, "다른 일", owner="me", due="2026-10-18")
        iid = new_issue(conn, "주간 보고 올리기", owner="me", due="2026-10-15")        # 내일(목)
        tracker.repeat_put(conn, iid, days="목", job="repo.rk.weekly", draft_due="2026-10-15", draft_at="2026-10-14T08:30:05")
        tracker.add_report(conn, iid, "목요일 차례 초안", 100, at="2026-10-14T09:10:00")
    finally:
        conn.close()
    rows, _notes, _stale, _ends, _works = fv._build(NOW)
    (r,) = [x for x in rows if x["iid"] == iid]
    assert r["week"]["draft"] == "ready" and r["week"]["st"]["at"] == "09:10" and r["week"]["jobs"][0]["key"] == "repo.rk.weekly"
    assert "week" not in next(x for x in rows if x["iid"] == other)
    assert fv.tab_counts(rows, today=NOW.date())["mine"]["n"] == 1
    h = fv.render_page("TOK", now=NOW, t="mine")
    assert re.search(r'data-wtab="mine">내가 할 일 <span class="wf-tn" data-tn><span class="wf-tnw">오늘 </span>1</span></a>', h)
    sec = h[h.index('data-mb-sec="now"'):]
    assert '<span class="pill warn mb-today">오늘 1</span>' in sec
    assert [int(n) for n in re.findall(r'data-mine-iid="(\d+)"', sec)][:2] == [iid, other]
    assert '<span class="mw-t warn">초안 확인할 차례</span>' in sec[:sec.index(f'data-mine-iid="{other}"')]


def test_page_and_fragment_pass_the_wait_prefs(monkeypatch):
    """쪽과 30초 조각이 보는 사람의 차례 설정을 싣는다 — 바꾸면 다음 조각부터 기준 줄이 바뀐다."""
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1)]), [], ""))
    assert "차례: 멈춘 것 → 급함 → 사람 몫 → 오래된 것" in fv.render_page("TOK")
    conn = tracker.connect()
    tracker.setting_set(conn, "issues.order_age", "new")
    conn.close()
    assert "→ 최근 것 · " in fv.render_list_fragment("TOK")


def test_이슈_상세_끝에_그_이슈의_토큰_사용량_링크():
    """이슈 상세 끝 — 토큰 사용량 화면의 그 이슈 상세(처음부터의 합)로 간다(이슈 #20436). 번호가 아니면 링크가 없다."""
    import flow_view
    html = flow_view.usage_link(2481)
    assert 'href="/usage?issue=2481&amp;days=all"' in html and flow_view.USAGE_GO in html and "data_usage" in html
    assert flow_view.usage_link(None) == "" and flow_view.usage_link("x1") == ""
