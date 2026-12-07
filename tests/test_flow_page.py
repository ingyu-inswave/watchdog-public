"""작업 흐름 목록과 쪽(이슈 #1082, spec 1055 §5.4 태스크 5·6) — 묶음, 행마다 동작 하나, `back=flow` 왕복(고정 값만),
접이 둘, 보기 칩, 맨 `/issues` 갈래."""
import datetime as dt
import re

import pytest
from helpers import LiveConsole, css_rule, media_block, new_issue

import decisions
import flow
import flow_view as fv
import issues
import merge_queue
import sessionlist as sl
import tracker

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
    starts = [m.start() for m in re.finditer(r'<div class="wf-row(?: done)?(?: d)?(?: has-fu)?"', html)]
    return [html[s:(starts[i + 1] if i + 1 < len(starts) else len(html))] for i, s in enumerate(starts)]


# ── 묶음과 행 ───────────────────────────────────────────────────────────────

def test_buckets_in_order_empty_bucket_not_drawn_and_mean_is_tooltip():
    rows = _rows([_issue(1), _issue(2), _issue(3, "done", done_at=TODAY + "T09:00:00")],
                 sess=[_sess(1, "wait", "decision"), _sess(2, "work", "working", bg="bbbbbbbb")])
    h = fv.render_list(rows, token="TOK")
    ids = re.findall(r'<section class="wf-b" id="wf-g-([a-z]+)"', h)
    assert ids == ["me", "run", "done"]                        # 대기 묶음은 비어 안 그린다
    for b, name, mean in flow.BUCKETS:
        if b not in ("resv", "wait"):
            assert f'<h2 class="wf-g" title="{mean}">' in h and name in h
    assert h.startswith('<div class="wf-list lite" data-pane="list" aria-label="작업 목록">')
    assert f'href="{fv.LIST_HREF}"' not in h                    # 상태별 보기로 가는 길은 목록 밖 보기 칩이다(spec 1113 §4.6)


def test_every_row_is_nav_item_with_key_and_exactly_one_main_action():
    rows = _rows([_issue(1), _issue(2), _issue(3), _issue(4), _issue(5, "done", done_at=TODAY + "T09:00:00")],
                 sess=[_sess(1, "wait", "decision"), _sess(9, "work", "working", bg="cccccccc")],
                 merges=[_req(7, 2, "waiting"), _req(8, 3, "failed"), _req(9, 4, "running")],
                 reports={5: 42})
    rows += _rows([], sess=[dict(_sess(None, "work", "working", bg="dddddddd"))])
    h = fv.render_list(rows, token="TOK")
    blocks = _row_blocks(h)
    keys = [re.match(r'<div class="wf-row(?: done)?(?: d)?(?: has-fu)?" data-nav-item data-key="([^"]+)" data-ids="[^"]*" data-title="[^"]*"[^>]*>', b).group(1) for b in blocks]
    assert sorted(keys) == sorted(r["key"] for r in rows)
    for k, b in zip(keys, blocks):
        assert b.count("data-nav-main") == 1, k


def test_tail_front_word_is_warn_only_in_my_turn_bucket():
    rows = _rows([_issue(1), _issue(2)], sess=[_sess(1, "wait", "card"), _sess(2, "work", "working",
                                                                               bg="bbbbbbbb")])
    me, run = _row_blocks(fv.render_list(rows, token="T"))
    assert '<span class="nw-k st-warn">' in me and "st-warn" not in run and "wf-st hot" not in me
    # 숨은 행 동작의 꼴은 그대로 — 내 차례는 아이콘+글 채운 단추, 진행 중은 아이콘만 유령 단추(spec 1113 §4.5 규칙 1·2).
    # 폰 시트 줄이 이 원본을 복제한다(판 4 방식 1)
    assert '<div class="wf-a"><a class="btn sm" href=' in me and '<div class="wf-a"><a class="btn sm ghost icon" href=' in run


def test_row_menu_is_the_shared_issue_menu():
    (r,) = _rows([_issue(1)])
    h = fv.row_html(r, token="TOK")
    menu = issues._row_menu(r["issue"], "TOK", "/issues")
    assert menu.startswith('<details class="rowmenu">') and menu in h
    assert 'action="/issues/1/state"' in menu
    # 이슈 목록도 같은 함수를 쓴다
    row = {"id": 1, "title": "t", "state": "open", "prio": "normal", "tags": "", "due": "", "size": "",
           "kind": "normal"}
    assert issues._row_menu(row, "TOK", "/issues") in issues.issue_rows([row], "TOK", "/issues")


def test_issueless_row_has_no_menu_and_no_issue_link():
    (r,) = _rows([], sess=[_sess(None, "work", "working")])
    h = fv.row_html(r, token="T")
    assert "rowmenu" not in h and 'href="/issues/' not in h and '<span class="free">이슈 없음</span>' in h


def test_titles_and_status_are_escaped():
    (r,) = _rows([_issue(1, title='<b x="1">')])
    h = fv.row_html(r, token="T")
    assert '<b x="1">' not in h and "&lt;b x=&quot;1&quot;&gt;" in h


# ── #2280 행 꼴(이슈 #2344 판 4) — 행 본문 링크 하나, Enter 대상, 꼬리 앞 낱말 색, 숨은 행 단추 ─────────────

def test_row_body_is_one_link_to_detail_and_the_enter_target():
    """행 본문은 `a.wf-go` 하나가 원판·제목·꼬리를 감싸고, Enter(`data-nav-main`)는 그 링크 = 이슈 상세다(판단 42).
    행 동작은 `data-nav-main` 을 떼고 숨은 `.wf-a` 에 남는다."""
    (r,) = _rows([_issue(3, title="긴 제목")], dcounts={3: 1})
    h = fv.row_html(r, token="T")
    go = re.search(r'<a class="wf-go" href="/issues/3" data-nav-main title="#3 긴 제목">(.*?)</a><div class="wf-a">', h)
    assert go, h
    body = go.group(1)
    assert body.startswith('<span class="wf-ic"><svg class="wf-ring"')
    assert '<span class="wf-t" data-lp-t data-wd-name><span class="id">#3</span> 긴 제목</span>' in body
    assert body.index('class="wf-t"') < body.index('class="wf-cells"') < body.index('class="wf-st"')
    assert h.count("data-nav-main") == 1
    hidden = h[h.index('<div class="wf-a">'):]
    assert 'href="/issues/3#idec"' in hidden and '<details class="rowmenu">' in hidden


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
    m = re.search(r'<span class="wf-st"[^>]*><span class="nw-k st-([a-z]+)">([^<]*)</span>', h)
    return m and (m.group(1), m.group(2))


def test_tail_front_word_tone_five_cases():
    """꼬리 = 흐름 상태 글 그대로, 앞 낱말(첫 「 · 」 앞) 하나만 구획 색(#2280 판단 87) — 내 차례 warn · 밀어 둔 결정 mute ·
    진행 중/최근 끝남 ok · 대기 mute. 다섯째 갈래 「실패 낱말은 --danger」는 앞 낱말이 아니라 「실패」 낱말 자체다 — 실패 행의
    앞 낱말(「진행」)은 구획 색 그대로다. 실패는 흐름이 이미 낸 값(`fail_rid`·`center`)만 읽는다."""
    rows = {r["key"]: r for r in _rows(
        [_issue(1), _issue(2), _issue(3), _issue(4, "done", done_at=TODAY + "T09:00:00"), _issue(5), _issue(6)],
        sess=[_sess(1, "wait", "card", bg="11111111"), _sess(3, "work", "working", bg="33333333")],
        merges=[_req(60, 6, "failed")], dcounts={2: 1}, pending={})}
    want = {"issue-1": "warn", "issue-2": "mute", "issue-3": "ok", "issue-4": "ok", "issue-5": "mute", "issue-6": "warn"}
    assert {k: rows[k]["bucket"] for k in want} == {"issue-1": "me", "issue-2": "me", "issue-3": "run",
                                                     "issue-4": "done", "issue-5": "wait", "issue-6": "me"}
    for k, tone in want.items():
        h = fv.row_html(rows[k], token="T")
        got = _tone(h)
        assert got and got[0] == tone, (k, got)
        assert got[1] == rows[k]["status"].split(" · ")[0], k            # 앞 낱말만 구획 색
        assert f'title="{rows[k]["status"]}"' in h, k
        assert ("st-bad" in h) == (k == "issue-6"), k                     # 위험 색은 실패 행에만
    # 실패 행: 「진행」은 구획 색, 「실패」 낱말만 위험 색
    fail = fv.tail(rows["issue-6"])
    assert rows["issue-6"]["status"] == "진행 · 실패"
    assert fail == '<span class="nw-k st-warn">진행</span> · <span class="nw-k st-bad">실패</span>'


def test_failure_word_is_coloured_on_its_own_only_with_a_flow_failure_signal():
    """앞선 실패 요청이 남은 행(「실패한 요청 #N」)도 그 낱말만 위험 색. 흐름의 실패 신호(`fail_rid`·`center`)가 없으면 글에
    「실패」가 들어 있어도 칠하지 않는다 — 새 판정을 하지 않는다."""
    (r,) = _rows([_issue(7)], merges=[_req(70, 7, "failed")])
    assert r["fail_rid"] == 70
    older = dict(r, center="", status="진행 · 실패한 요청 #70")          # `flow` 의 앞선 실패 갈래 글 꼴
    assert fv.tail(older) == '<span class="nw-k st-warn">진행</span> · <span class="nw-k st-bad">실패한</span> 요청 #70'
    plain = dict(r, fail_rid=None, center="", status="구현 · 실패 원인 찾는 중")
    assert "st-bad" not in fv.tail(plain)
    by_center = dict(plain, center="f")
    assert '<span class="nw-k st-bad">실패</span> 원인 찾는 중' in fv.tail(by_center)


def test_deferred_only_when_every_open_decision_is_deferred():
    """`deferred` 는 「답하기」 행의 열린 결정이 모두 밀어 둔 것일 때만 — 하나라도 안 밀어 둔 결정이 있으면 내 차례 색."""
    (all_def,) = _rows([_issue(1)], dcounts={1: 2}, pending={})
    (one_live,) = _rows([_issue(1)], dcounts={1: 2}, pending={1: 1})
    (no_info,) = _rows([_issue(1)], dcounts={1: 2})
    assert (all_def["deferred"], one_live["deferred"], no_info["deferred"]) == (True, False, False)
    assert fv.tail_tone(one_live) == "warn" and fv.tail_tone(all_def) == "mute"


def test_no_visible_buttons_in_the_row():
    """행 안 보이는 단추 0(#2280) — 단추·폼·⋯ 은 모두 숨은 `.wf-a` 안에만 있고, CSS 가 `.wf-a` 의 자식을 숨긴다.
    `.` 키가 연 행 메뉴(`details[open]`)만 서고, 그 요약 단추(⋯)는 열린 뒤에도 숨는다."""
    h = fv.render_list(_mixed_rows(), token="T")
    for k, b in _by_key(h).items():
        vis = b[:b.index('<div class="wf-a">')] if '<div class="wf-a">' in b else b
        assert not re.search(r"<(?:button|form|details|summary)\b|class=\"btn\b", vis), k
    css = open(CSS, encoding="utf-8").read()
    assert "display:none" in css_rule(css, ".wf-row>.wf-a>*")    # a.btn(0,1,1) 보다 높은 특이도
    assert "display:block" in css_rule(css, ".wf-a>details[open]")
    assert "display:none" in css_rule(css, ".wf-a>details[open]>summary")


def test_row_heights_follow_the_three_shapes():
    """1180px 이상 한 줄 40px · 그 아래 두 줄 48px · 폰(1179↓·coarse) 두 줄 64px(판단 30) — 만든 순 `.mv-row` 와 같은 세 높이."""
    css = open(CSS, encoding="utf-8").read()
    assert "min-height:40px" in css_rule(css, ".wf-go") and "display:flex" in css_rule(css, ".wf-go")
    narrow = media_block(css[css.index(".wf-go{"):], "@media (max-width:1179px){")
    assert re.search(r"\.wf-go\{display:grid;[^}]*min-height:48px", narrow)
    # 두 줄 꼴(grid)은 줄 사이 틈 0 — 넓은 꼴(flex)의 gap:12px 이 row-gap 으로 남으면 48·64 가 59·67 이 된다(live 실측)
    assert re.search(r"\.wf-go\{display:grid;[^}]*gap:0 12px", narrow)
    phone = media_block(css[css.index(".wf-go{"):], "@media (max-width:1179px) and (pointer:coarse){")
    assert re.search(r"\.wf-go\{[^}]*min-height:64px", phone)
    assert "left:52px" in phone and "border-radius:0" in phone           # 틀 없이 위아래 선만, 행 사이 선은 52px 부터
    assert "border-radius:8px" in css_rule(css, ".wf-bl")                 # 데스크톱은 테두리 하나·모서리 8
    assert "max-width:280px" in css_rule(css, ".wf-st")


def test_selected_row_is_second_surface_with_four_px_accent_bar():
    """고른 행 = `--surface-2` + 왼쪽 4px `--accent`(#2280 구현자 몫 「고른 행」, 판단 61) — `--sel-bg` 가 아니다."""
    rule = css_rule(open(CSS, encoding="utf-8").read(), ".wf-row.sel")
    assert "background:var(--surface-2)" in rule and "box-shadow:inset 4px 0 0 var(--accent)" in rule
    assert "--sel-bg" not in rule


# ── 행 동작 ─────────────────────────────────────────────────────────────────

def _act(rows, i=0, **kw):
    return fv.action(rows[i], token="TOK", **kw)


def test_answer_links_to_detail_decision_card():
    a = _act(_rows([_issue(3)], dcounts={3: 2}))
    assert 'href="/issues/3#idec"' in a and "답하기" in a and "data-nav-main" in a


def test_decision_card_has_the_answer_anchor():
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "결정 이슈")
        tracker.add_decision(conn, iid, title="고를 것", body="", options=("가", "나"))
    finally:
        conn.close()
    assert issues.decision_card("TOK", iid, "/issues").startswith('<div class="card dz" id="idec"')


def test_approve_and_retry_post_to_merge_endpoints_with_token_back_and_confirm():
    rows = _rows([_issue(1), _issue(2)], merges=[_req(7, 1, "waiting"), _req(8, 2, "failed", branch="fix-y")])
    ap = next(fv.action(r, token="TOK") for r in rows if r["iid"] == 1)
    assert '<form class="wf-af" action="/merge/7/approve" method="post" onsubmit="return confirm(' in ap
    assert '<input type="hidden" name="token" value="TOK">' in ap
    assert '<input type="hidden" name="back" value="flow">' in ap
    assert "feat-x 을 큐에 올린다" in ap
    rt = next(fv.action(r, token="TOK") for r in rows if r["iid"] == 2)
    assert 'action="/merge/8/retry"' in rt and "fix-y 을 큐에 다시 올린다" in rt and 'value="flow"' in rt


def test_relaunch_posts_sessions_launch_and_wait_launch_links_detail_launch_form():
    me = _rows([_issue(1)], sess=[_sess(1, "wait", "relaunch")])
    a = _act(me)
    assert 'action="/sessions/launch"' in a and 'name="iid" value="1"' in a and 'name="s" value="aaaaaaaa"' in a
    assert 'name="back" value="flow"' in a
    wait = _rows([_issue(2)])
    assert wait[0]["bucket"] == "wait"
    assert 'href="/issues/2#launch"' in _act(wait)


def test_session_attach_rows_open_the_session_screen():
    """물음·도는 세션 행은 웹 터미널에 붙던 자리다 — 터미널 단추를 걷어(이슈 #2395) 그 세션을 보는 화면 「열기」다."""
    rows = _rows([_issue(1)], sess=[_sess(1, "wait", "card")])
    a = _act(rows)
    assert 'href="/issues/1"' in a and "열기" in a
    assert 'target="_blank"' not in a and ":8098" not in a and ">terminal<" not in a
    (free,) = _rows([], sess=[_sess(None, "work", "working")])
    assert 'href="/sessions?s=aaaaaaaa"' in fv.action(free, token="T")


def test_free_row_in_my_turn_keeps_label_but_running_free_row_is_icon_only():
    """이슈 없는 bg 세션도 내 차례(물음)에 서면 이름을 읽어야 한다 — 규칙 2 가 규칙 1 보다 앞선다(독립 확인 지적)."""
    (ask,) = _rows([], sess=[_sess(None, "wait", "card")])
    assert ask["bucket"] == "me"
    a = fv.action(ask, token="T")
    assert "열기</a>" in a and " icon" not in a.split(">", 1)[0] and "aria-label" not in a
    (run,) = _rows([], sess=[_sess(None, "work", "working")])
    r = fv.action(run, token="T")
    assert 'class="btn sm ghost icon"' in r and 'aria-label="열기"' in r


def test_log_report_and_open_links():
    rows = _rows([_issue(1), _issue(2, "done", done_at=TODAY + "T09:00:00"),
                  _issue(3, "done", done_at=TODAY + "T10:00:00")],
                 merges=[_req(9, 1, "running")], reports={2: 42})
    by = {r["iid"]: fv.action(r, token="T") for r in rows}
    assert 'href="/merge/9/gate"' in by[1]          # 게이트 로그 보기(이슈 #1328 결정 20)
    assert 'href="/issues/2/report/42"' in by[2]
    assert 'href="/issues/3"' in by[3]


def test_report_link_uses_the_member_that_owns_the_report():
    rep = _issue(5, "done", done_at=TODAY + "T09:00:00", _members=[{"id": 4, "state": "done", "done_at": TODAY + "T08:00:00"},
                             {"id": 5, "state": "done", "done_at": TODAY + "T09:00:00"}])
    (r,) = _rows([rep], reports={4: 77})
    assert 'href="/issues/4/report/77"' in fv.action(r, token="T")


# ── 접이 ────────────────────────────────────────────────────────────────────

def test_old_cut_rows_fold_at_the_end_of_my_turn():
    rows = _rows([_issue(1), _issue(2)],
                 sess=[_sess(1, "wait", "relaunch", wait_min=sl.OLD_RELAUNCH_MIN + 5),
                       _sess(2, "wait", "relaunch", bg="bbbbbbbb", wait_min=10)])
    h = fv.render_list(rows, token="T")
    i = h.index('<details class="fold-inline wf-fold" data-keep="wf-old">')
    assert h.index('data-key="issue-2"') < i < h.index('data-key="issue-1"')
    assert '<summary data-nav-item data-key="fold-wf-old" tabindex="0">' in h and "오래 끊긴 회차 1건" in h


def test_wait_bucket_hands_the_rest_to_the_made_view():
    """대기는 앞 `issues.WAIT_FOLD_AFTER` 건 뒤를 제자리에서 펴지 않고 「대기 n건 모두 — 만든 순 「대기」」 줄로 넘긴다
    (이슈 #2344 판단 40). 뒤 행은 숨긴 채(`data-wover`) 실려 화면 거르기가 서버를 기다리지 않고 켠다."""
    n = issues.WAIT_FOLD_AFTER
    rows = _rows([_issue(i) for i in range(1, n + 4)])
    h = fv.render_list(rows, token="T", wait_n=1234)
    assert 'data-keep="wf-wait"' not in h
    assert len(re.findall(r'class="wf-row(?: done)?(?: d)?(?: has-fu)?" data-nav-item', h)) == n
    assert len(re.findall(r'class="wf-row(?: done)?(?: d)?(?: has-fu)?" hidden data-wover data-nav-item', h)) == 3
    line = re.search(r'<a class="wf-guide" href="([^"]*)" data-keepq data-wmore>.*?</a>', h)
    assert line and line.group(1) == "/issues?view=made&amp;state=open"
    # n 은 구획 크기가 아니라 누른 뒤 서는 만든 순 「대기」 수다(구획에는 세션 없는 진행·보류도 든다) — 못 세면 수 없이
    assert "대기 1,234건 모두 — 만든 순 「대기」" in line.group(0) and f"대기 {n + 3}건" not in line.group(0)
    assert h.index('data-wover') < line.start()       # 숨은 행 뒤, 카드 끝에 선다
    assert "<span>대기 모두 — 만든 순 「대기」</span>" in fv.render_list(rows, token="T")


def test_wait_more_line_is_absent_when_few_rows():
    h = fv.render_list(_rows([_issue(1)]), token="T")
    assert "data-wmore" not in h and "data-wover" not in h


def test_no_fold_when_few_rows():
    assert "wf-fold" not in fv.render_list(_rows([_issue(1)]), token="T")


def test_empty_list_says_so():
    assert fv.EMPTY in fv.render_list([], token="T")


# ── back=flow ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,want", [("flow", "/issues"), ("", None), ("/issues", None), ("//evil.example", None),
                                      ("https://evil.example/", None), ("flow?x=1", None), ("FLOW", None),
                                      ("now", "/")])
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
    # 두 번 누름·두 탭으로 이미 실패가 아닌 요청 — 「돌아가기」가 `/?nx=retry`(「머지 큐에 다시 올렸다」)면 거짓 토스트다(리뷰)
    import flow
    rid = _waiting_req()
    code, body, loc = merge_queue.handle_retry(rid, {"back": [flow.NOW_RETRY_BACK]})
    assert loc == "" and 'href="/">← 돌아가기' in body and "nx=" not in body
    code, body, loc = merge_queue.handle_dismiss(rid, {"back": [flow.NOW_DISMISS_BACK]})
    assert loc == "" and 'href="/">← 돌아가기' in body and "nx=" not in body
    assert flow.back_loc({"back": [flow.NOW_RETRY_BACK]}) == "/?nx=retry"              # 성공 길은 그대로 토스트를 싣는다
    assert flow.back_loc({"back": [flow.NOW_RETRY_BACK]}, toast=False) == "/"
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

def test_toolbar_segments_and_active():
    # 나눔 단추 「차례별 · 만든 순 · 상태별」(이슈 #2344 판단 9, 만든 순은 판 2) — 사슬은 ⋯ 「사슬 보기」, 세션·머지 큐는 단추에 없다
    h = fv.toolbar("list")
    seg = h[h.index("wf-seg"):h.index("</div>", h.index("wf-seg"))]
    assert re.findall(r'href="([^"]+)"', seg) == ["/issues", "/issues?view=made", "/issues?view=list"]
    assert re.findall(r'>([^<]+)</a>', seg) == ["차례별", "만든 순", "상태별"]       # 켜진 칸의 check 는 span 안
    assert re.search(r'<a class="chip on" href="/issues\?view=list" data-base="/issues\?view=list"[^>]* aria-current="page">'
                     r'<span class="msr" aria-hidden="true">check</span>상태별</a>', seg)
    assert seg.count("chip on") == 1


def test_render_page_shell_slots_and_no_meta_refresh(monkeypatch):
    monkeypatch.setattr(flow, "build", lambda conn, now=None: (_rows([_issue(1)]), [("알림", "사유", "")], ""))
    h = fv.render_page("TOK")
    assert "<title>관제소 · 이슈</title>" in h
    assert fv.toolbar("turn") in h and "/merge/strip" not in h and fv.DETAIL_SLOT in h
    assert 'data-pane="detail"' in h and 'http-equiv="refresh"' not in h
    assert "대기 1" in h and "알림" in h


def test_render_page_failure_is_an_alert_with_way_to_list(monkeypatch):
    def boom(conn, now=None):
        raise RuntimeError("깨짐")
    monkeypatch.setattr(flow, "build", boom)
    h = fv.render_page("TOK")
    assert "차례별 보기를 만들 수 없다" in h and "깨짐" in h and f'href="{fv.LIST_HREF}"' in h


def test_toolbar_only_on_the_issue_views():
    # 세션·머지 큐 화면에는 이슈 도구줄이 없다(spec 1113 §4.6 「세션·머지 큐 칩 — 뺀다」)
    assert "wf-seg" not in merge_queue.render_page("TOK")
    assert "wf-seg" not in sl.render_page("TOK", {}, now=NOW)
    with LiveConsole() as c:
        _s, flow_body = c.get("/issues")
        _s, list_body = c.get("/issues?view=list")
    assert fv.toolbar("turn") in flow_body
    assert fv.toolbar("list") in list_body


def test_cost_and_elapsed_only_on_desktop():
    """비용·걸린 시간은 1180px 이상 한 줄 행의 꼬리 뒤에만 선다 — 두 줄 꼴(폰·좁은 마우스 창)은 숨긴다(#2280 판단 87)."""
    css = open(CSS, encoding="utf-8").read()
    block = media_block(css[css.index(".wf-cols{"):], "@media (max-width:1179px){")
    assert ".wf-cost{display:none}" in block or ",.wf-cost{display:none}" in block


def test_bare_issues_is_flow_and_any_query_is_old_list():
    with LiveConsole() as c:
        s, body = c.get("/issues")
        assert s == 200 and "<title>관제소 · 이슈</title>" in body and 'data-pane="list"' in body
        s, body = c.get("/issues?view=list")
        assert s == 200 and "<title>관제소 · 이슈</title>" in body and 'data-pane="list"' not in body


# ── 리뷰 반영(#1082) — 옛 목록 칩·목록으로·답할 구성원·패널 재개 토글 ────────────

def test_old_list_chips_without_params_stay_on_the_old_list():
    # 모든 칸이 빈 칩(전체, 보관함 끄기, 병합 모드 끄기, 후속 펼치기 끄기)이 맨 `/issues`(작업 흐름)로 튀지 않는다
    assert 'href="/issues?view=list"' in issues._chip("전체", {"tag": "", "q": None}, True)
    assert 'href="/issues?tag=x"' in issues._chip("x", {"tag": "x"}, False)
    conn = tracker.connect()
    try:
        chips = issues._filter_chips(conn, "", "", "", "", archived=True, merge=True, expand=True)
    finally:
        conn.close()
    assert 'href="/issues"' not in chips and 'href="/issues?view=list"' in chips


def test_db_fail_back_link_is_the_old_list():
    _code, h, _loc = issues._db_fail(RuntimeError("잠김"))
    assert 'href="/issues?view=list">← 목록으로' in h


def test_answer_links_to_the_member_that_owns_the_open_decision():
    rep = _issue(11, _members=[{"id": 10, "state": "done", "done_at": "2026-10-13T18:00:00"},
                               {"id": 11, "state": "open", "done_at": None}])
    a = _act(_rows([rep], dcounts={10: 1}))
    assert 'href="/issues/10#idec"' in a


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
    assert "function dirty(except)" in js and "|| dirty()); }" in js and "if (held()) {" in js and "defaultValue" in js


def test_keys_across_waits_for_the_focused_rows_panel():
    # ↓ 직후(패널을 받기 전) → 가 앞 행의 패널로 들어가지 않는다 — 패널 뿌리의 열쇠(data-panel)가 그 행이어야 한다
    import pathlib
    js = (pathlib.Path(fv.__file__).parent / "web" / "keys.js").read_text(encoding="utf-8")
    body = js[js.index("function wantPanel("):js.index("function rowOf()")]
    assert "data-panel" in body and "setTimeout" in body
    fjs = (pathlib.Path(fv.__file__).parent / "web" / "flow.js").read_text(encoding="utf-8")
    assert fjs.count("data-panel=") >= 2                     # 이슈 없는 행의 자리 카드와 불러오기 실패 상자도 열쇠를 단다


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
    return {re.match(r'<div class="wf-row(?: done)?(?: d)?(?: has-fu)?" data-nav-item data-key="([^"]+)" data-ids="[^"]*" data-title="[^"]*"[^>]*>', b).group(1): b
            for b in _row_blocks(h)}


def test_sections_in_order_me_run_recent_done_wait_each_a_card():
    h = fv.render_list(_mixed_rows(), token="T")
    assert re.findall(r'<section class="wf-b" id="wf-g-([a-z]+)"', h) == ["me", "run", "done", "wait"]
    assert re.findall(r'<h2 class="wf-g"[^>]*><i class="wf-dot [a-z]+" aria-hidden="true"></i>([^<]+?) <span',
                      h) == ["내 차례", "진행 중", "최근 끝남", "대기"]
    # 머리는 카드(.wf-bl) 위, 행은 카드 안 — 섹션마다 카드 하나
    for b in ("me", "run", "done", "wait"):
        sec = h[h.index(f'id="wf-g-{b}"'):]
        sec = sec[:sec.index("</section>")]
        # 최근 끝남은 판정 층 머리가 카드 첫 자식이다(이슈 #2417 판단 12)
        first = r'<div class="wf-layer l-' if b == "done" else r'<div class="wf-row(?: done)?(?: d)?(?: has-fu)?"'
        assert re.search(r'</h2><div class="wf-bl">' + first, sec), b
    # 개수 알약은 구획 색 — 대기와 최근 끝남이 더는 같은 색이 아니다
    pills = dict(re.findall(r'id="wf-g-([a-z]+)".*?<span class="pill ([a-z]+)">', h))
    assert pills == {"me": "warn", "run": "acc", "done": "ok", "wait": "idle"}
    assert "msr" not in "".join(re.findall(r'<h2 class="wf-g".*?</h2>', h))     # 머리 아이콘은 없다(규칙 4)


def test_action_names_follow_what_happens():
    rows = _mixed_rows()
    want = {"issue-1": ("answer", "답하기"), "issue-2": ("reply", "답하기"), "issue-3": ("relaunch", "다시 띄우기"),
            "issue-4": ("approve", "승인"), "issue-5": ("retry", "재시도"), "issue-6": ("terminal", "터미널"),
            "issue-7": ("log", "로그"), "issue-8": ("report", "리포트"), "issue-9": ("open", "열기"),
            "issue-10": ("launch", "띄우기"), "bg-ffffffff": ("terminal", "터미널")}
    assert {r["key"]: (r["action"]["kind"], r["action"]["label"]) for r in rows} == want
    h = fv.render_list(rows, token="T")
    assert "이어하기" not in h


def test_my_turn_rows_keep_icon_and_text_filled_buttons():
    blocks = _by_key(fv.render_list(_mixed_rows(), token="T"))
    for k, ic, name in (("issue-1", "call_split", "답하기"), ("issue-2", "open_in_new", "열기"),
                        ("issue-3", "play_circle", "다시 띄우기"), ("issue-4", "check", "승인"),
                        ("issue-5", "replay", "재시도")):
        m = re.search(r'<(?:a|button)[^>]*class="btn sm"[^>]*>(.*?)</(?:a|button)>', blocks[k])
        assert m and m.group(1) == f'<span class="msr" aria-hidden="true">{ic}</span> {name}', k


def test_other_sections_and_issueless_rows_are_icon_only_ghost_buttons_with_names():
    blocks = _by_key(fv.render_list(_mixed_rows(), token="T"))
    for k, ic, name in (("issue-6", "open_in_new", "열기"), ("issue-7", "history", "로그"),
                        ("issue-8", "description", "리포트"), ("issue-9", "open_in_new", "열기"),
                        ("issue-10", "play_circle", "띄우기"), ("bg-ffffffff", "open_in_new", "열기")):
        m = re.search(r'<(a|button) class="btn sm ghost icon"[^>]*>(.*?)</\1>', blocks[k])
        assert m, k
        assert m.group(2) == f'<span class="msr" aria-hidden="true">{ic}</span>', k     # 글 없음
        assert f'aria-label="{name}"' in m.group(0) and 'data-tip="' in m.group(0), k
    assert "세션을 보는 화면을 연다" in blocks["issue-6"] and "세션을 보는 화면을 연다" in blocks["bg-ffffffff"]


def test_rule4_icons_one_meaning_each_in_list_and_panel_actions():
    rows = {r["key"]: r for r in _mixed_rows()}
    assert ">history</span>" in fv.action(rows["issue-7"], token="T")              # 로그
    assert ">description</span>" in fv.action(rows["issue-8"], token="T")          # 리포트
    # 행 동작에는 없다 — 최근 끝남 「끝」 층 머리 아이콘만 check_circle 이다(이슈 #2417 판단 22)
    h = fv.render_list(list(rows.values()), token="T")
    assert "check_circle" not in re.sub(r'<div class="wf-layer l-end"[^>]*>.*?</div>', "", h)
    # 상세 패널의 단추는 자리가 넉넉해 아이콘+글이다
    panel = fv.action(rows["issue-6"], token="T", compact=False)
    assert '<span class="msr" aria-hidden="true">open_in_new</span> 열기</a>' in panel and "aria-label" not in panel


def test_every_icon_in_the_list_is_hidden_from_screen_readers():
    h = fv.render_list(_mixed_rows(), token="T")
    assert h.count('class="msr"') == h.count('class="msr" aria-hidden="true"') > 0


def test_recent_done_more_link_only_beyond_the_cap():
    few = _rows([_issue(i, "done", done_at=f"2026-10-0{i}T10:00:00") for i in range(1, flow.DONE_CAP + 1)])
    assert "최근 처리에서 더 보기" not in fv.render_list(few, token="T")
    many = _rows([_issue(i, "done", done_at=f"2026-10-0{i}T10:00:00") for i in range(1, flow.DONE_CAP + 3)])
    h = fv.render_list(many, token="T")
    sec = h[h.index('id="wf-g-done"'):h.index("</section>", h.index('id="wf-g-done"'))]
    assert len(re.findall(r'class="wf-row(?: done)?(?: d)?(?: has-fu)?"', sec)) == flow.DONE_CAP
    # 더 보기는 만든 순 「처리된 순」으로 간다(#2348 판단 79 — 옛 `/recent` 를 흡수), 링크 글은 그대로
    assert flow.DONE_MORE_HREF == "/issues?view=made&order=done"
    assert re.search(r'</div><a class="wf-more" href="/issues\?view=made&amp;order=done"[^>]*>최근 처리에서 더 보기</a>$', sec)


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


def _menu(block):
    return block[block.index('<details class="rowmenu">'):]


def test_round_end_row_menu_offers_next_round_launch():
    (r,) = _rows([_issue(1)], sess=[_round_end(1)])
    assert (r["bucket"], r["layer"]) == ("done", "round")
    m = _menu(fv.row_html(r, token="TOK"))
    f = re.search(r'<form action="/sessions/launch" method="post">(.*?)</form>', m)
    assert f, m
    assert all(x in f.group(1) for x in ('name="token" value="TOK"', 'name="iid" value="1"',
                                         'name="s" value="d0ne0001"', 'name="back" value="flow"'))
    assert "다음 회차 띄우기</button>" in f.group(1) and ">play_circle</span>" in f.group(1)
    # 닫기는 새로 더하지 않는다 — 「완료로」가 같은 동작이다(spec 1113 §4.1)
    assert m.count("완료로") == 1 and "닫기" not in m


def test_old_round_end_in_wait_also_offers_next_round_launch():
    (r,) = _rows([_issue(1)], sess=[_round_end(1, job_at="2026-10-05T10:00:00")])
    assert r["bucket"] == "wait"
    assert "다음 회차 띄우기" in _menu(fv.row_html(r, token="TOK"))


@pytest.mark.parametrize("make", [
    lambda: _rows([_issue(1, "done", done_at=TODAY + "T10:00:00")], sess=[_round_end(1)]),          # 닫힘 층
    lambda: _rows([_issue(1)], sess=[_ended(1, "quiet", bg="7d0e0001", job_at="2026-10-14T14:00:00", ended="",
                                            job="done", live=True, group="work")]),                 # 산 세션
    lambda: _rows([_issue(1)], sess=[_ended(1, "stopped", bg="5t0p0001", job_at="2026-10-12T10:00:00",
                                            ended="stopped", job="stopped")]),                       # 세움(대기)
    lambda: _rows([_issue(1)], sess=[_sess(1, "wait", "relaunch")]),                                 # 끊김
    lambda: _rows([_issue(1)]),                                                                      # 시작 전
])
def test_other_rows_have_no_next_round_item(make):
    (r,) = make()
    assert "다음 회차 띄우기" not in fv.row_html(r, token="TOK")


def test_status_view_row_menu_is_unchanged():
    """상태별 보기(`?view=list`)의 행 메뉴는 그대로다 — 흐름 전용 인자는 흐름 행만 준다(f3). 브랜치 바로가기
    줄(이슈 #1119)도 없다."""
    row = {"id": 1, "title": "t", "state": "open", "prio": "normal", "tags": "", "due": "", "size": "",
           "kind": "normal"}
    listed = issues.issue_rows([row], "TOK", "/issues")
    assert "다음 회차 띄우기" not in listed and "/sessions/launch" not in listed
    assert '<a class="mi"' not in listed
    assert issues._row_menu(row, "TOK", "/issues") == issues._row_menu(row, "TOK", "/issues", round_bg=None,
                                                                        shortcuts=None)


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


def test_flow_row_menu_carries_the_three_shortcuts_after_the_state_items(held_branch):
    """⋯ 메뉴 끝에 코드 · code-server · 관전 링크 줄 — 행의 주 동작은 그대로 하나다(1055 판단 2)."""
    (r,) = _with_shortcuts(_rows([_issue(1)], merges=[_req(5, 1, "waiting")]))
    block = fv.row_html(r, token="TOK")
    m = _menu(block)
    got = re.findall(r'<a class="mi" href="([^"]+)"[^>]*><span class="msr" aria-hidden="true">([a-z_]+)</span> ([^<]+)</a>',
                     m)
    assert got == [("/code/edge/feat-x/changes?base=develop", "difference", "코드"),
                   ("/o/i1-feat", "edit", "code-server"),
                   ("/live/i1-feat", "remove_red_eye", "관전")]
    assert m.index("완료로") < m.index('<a class="mi"')
    assert block.count("data-nav-main") == 1


def test_flow_row_without_branch_has_no_shortcut_lines():
    (r,) = _with_shortcuts(_rows([_issue(1)]))
    assert r["shortcuts"] == [] and '<a class="mi"' not in fv.row_html(r, token="TOK")


def test_merged_flow_row_code_shortcut_is_the_merge_commit(held_branch):
    sha = "0123abcd" * 5
    req = dict(_req(5, 1, "merged"), detail=sha + " 머지 완료")
    (r,) = _with_shortcuts(_rows([_issue(1)], merges=[req]))
    assert r["shortcuts"][0] == ("코드", f"/git/edge/{sha}", "difference")
    assert "/code/edge/feat-x/changes" not in fv.row_html(r, token="TOK")


# ── 이슈 #2417 — 최근 끝남 그림: 판정 층 머리·7일 접이·리포트 칸·후속 줄·수·불러오는 중(판단 12·19~23·29·30·37) ──

def _fact(iid, state="open", *, sess_n=0, end_kind="", rep_n=0, title=None):
    return {"title": title or f"이슈 {iid}", "state": state, "tags": "", "end_kind": end_kind, "done_at": "",
            "archived_until": "", "sess_n": sess_n, "sid8": "", "mine": "", "rep_n": rep_n,
            "rep_last": 90 + rep_n if rep_n else None, "rep_title": "리포트" if rep_n else "", "files_n": 0}


def _closed(iid, *, ago=dt.timedelta(hours=1)):
    return _issue(iid, "done", done_at=(NOW - ago).strftime("%Y-%m-%dT%H:%M:%S"))


def _verdict_rows():
    """판정 셋이 하나씩 — 닫힌 #1(띄운 적 없는 후속 #2 → 띄울 일 남음), #3(도는 후속 #4 → 후속 확인), #5(후속 없음 → 끝)."""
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
    sec = _done_sec(fv.render_list(_verdict_rows(), token="T"))
    assert sec.count('<div class="wf-bl">') == 1
    heads = re.findall(r'<div class="wf-layer l-(\w+)" role="heading" aria-level="3" title="([^"]+)">(.*?)</div>', sec)
    assert [k for k, _t, _b in heads] == ["launch", "check", "end"]
    for (key, title, body), v in zip(heads, flow.VERDICTS):
        assert f'aria-hidden="true">{v[3]}</span>' in body                      # 아이콘 launch·visibility·check_circle
        assert f"<b>{v[1]}</b> <span>· {v[2]}</span>" in body
        assert title == v[5]
        assert '<span class="ch n">리포트</span><span class="ch">후속</span><span class="ch">단계 · 닫힘</span>' in body
    assert sec.index("l-launch") < sec.index('data-key="issue-1"') < sec.index("l-check") \
        < sec.index('data-key="issue-3"') < sec.index("l-end") < sec.index('data-key="issue-5"')
    assert re.search(r'</h2><div class="wf-bl"><div class="wf-layer l-launch"', sec)
    assert "띄울 일 남음 — 다시 띄우거나 후속을 띄울 차례 — 7일 안 전부, 7일 넘은 것은 접이에" in sec
    assert flow.VERDICTS[2][2] == "이어 할 일 없음 · 최근 5개"
    assert not hasattr(flow, "LAYERS")                                         # 옛 두 층 표는 걷었다


def test_single_verdict_layer_still_gets_its_head():
    h = fv.render_list(_rows([_closed(5)], ffacts={5: _fact(5, "done")}), token="T")
    assert re.findall(r'<div class="wf-layer l-(\w+)"', h) == ["end"]
    (r,) = _rows([_issue(1)], sess=[_round_end(1)])
    assert r["verdict"] == "launch"
    assert re.findall(r'<div class="wf-layer l-(\w+)"', fv.render_list([r], token="T")) == ["launch"]


def _old_launch_rows():
    week = dt.timedelta(days=8)
    return _rows([_closed(1, ago=week), _issue(2), _closed(3, ago=week + dt.timedelta(hours=1)), _issue(4),
                  _closed(5, ago=dt.timedelta(hours=1)), _issue(6)],
                 followups={1: [(2, "부모 연결")], 3: [(4, "부모 연결")], 5: [(6, "부모 연결")]},
                 ffacts={i: _fact(i, "done" if i % 2 else "open") for i in range(1, 7)})


def test_old_rows_fold_at_the_end_of_their_layer():
    rows = _old_launch_rows()
    sec = _done_sec(fv.render_list(rows, token="T"))
    fold = re.search(r'<details class="fold-inline wf-fold" data-keep="wf-old-launch">'
                     r'<summary data-nav-item data-key="fold-wf-old-launch" tabindex="0">([^<]+)'
                     r'<span class="ids"> — ([^<]+)</span></summary>', sec)
    assert fold and fold.group(1) == "7일 넘은 띄울 일 남음 2건" and fold.group(2) == "#1 · #3"
    assert sec.index('data-key="issue-5"') < sec.index("wf-old-launch") < sec.index('data-key="issue-1"')
    # 거를 때는 펴서 맞는 행을 보인다(판단 35)
    hq = fv.render_list(rows, token="T", q="이슈")
    assert '<details class="fold-inline wf-fold" data-keep="wf-old-launch" open>' in hq


def _row_of(h, iid):
    return next(b for b in _row_blocks(h) if f'data-key="issue-{iid}"' in b)


def test_done_row_shows_report_count_and_followup_line():
    fids = [1619, 1620, 1621, 1622]
    rows = _rows([_closed(1611), _closed(1619)] + [_issue(i) for i in fids[1:]],
                 followups={1611: [(i, "부모 연결") for i in fids]},
                 ffacts={1611: _fact(1611, "done", rep_n=1), 1619: _fact(1619, "done"),
                         **{i: _fact(i) for i in fids[1:]}})
    row = next(r for r in rows if r["iid"] == 1611)
    b = _row_of(fv.render_list(rows, token="T"), 1611)
    assert re.match(r'<div class="wf-row done d has-fu"', b)
    assert '<span class="wf-rep"><span class="wf-rep-k">리포트 </span>1</span>' in b         # 폰 「리포트 1」, 데스크톱 「1」
    assert _text(fv.fu_line(row)) == "후속 4 · 열림 3 · #1620 대기 · 띄운 적 없음 외 3"
    assert '<span class="nw-k st-warn">대기 · 띄운 적 없음</span>' in fv.fu_line(row)
    assert fv.fu_line(row) in b
    assert f'<span class="wf-st" data-lp-m title="{row["status"]}">{fv.tail(row)}</span>' in b   # #2415 꼬리 그대로
    # 행 안 차례 — 원판 · 제목 · 리포트 · 후속 · 아홉 칸 · 꼬리
    order = [b.index(c) for c in ('class="wf-ic"', 'class="wf-t"', 'class="wf-rep', 'class="wf-fl', 'class="wf-cells"',
                                  'class="wf-st"')]
    assert order == sorted(order)
    go = b[b.index('<a class="wf-go"'):b.index("</a>")]
    assert go.count('class="msr"') == 0 and go.count("<svg") == 1               # 행 아이콘은 고리 하나(판단 22)


def test_followup_line_counts_open_and_more_only_from_two():
    one = _rows([_closed(1), _issue(2)], followups={1: [(2, "부모 연결")]}, ffacts={1: _fact(1, "done"), 2: _fact(2)})
    assert _text(fv.fu_line(next(r for r in one if r["iid"] == 1))) == "후속 1 · #2 대기 · 띄운 적 없음"
    shut = _rows([_closed(1), _closed(2), _closed(3)], followups={1: [(2, "부모 연결"), (3, "[인계] 로그")]},
                 ffacts={1: _fact(1, "done"), 2: _fact(2, "done"), 3: _fact(3, "done")})
    assert _text(fv.fu_line(next(r for r in shut if r["iid"] == 1))) == "후속 2 · #2 닫힘 외 1"
    assert fv.fu_line(next(r for r in _rows([_issue(9)]))) == ""                 # 최근 끝남이 아닌 행은 칸이 없다


def test_done_row_without_followups_has_no_line_but_desktop_none_cell():
    rows = _rows([_closed(5)], ffacts={5: _fact(5, "done")})
    b = _row_of(fv.render_list(rows, token="T"), 5)
    assert re.match(r'<div class="wf-row done d"', b) and "has-fu" not in b
    assert '<span class="wf-fl none"></span>' in b
    assert '<span class="wf-rep none"><span class="wf-rep-k">리포트 </span>없음</span>' in b
    css = open(CSS, encoding="utf-8").read()
    assert '.wf-fl.none::after{content:"없음"}' in css
    at = css.index("@media (max-width:1179px){\n  .wf-go{display:grid")             # 흐름 행의 좁은 창 블록
    narrow = media_block(css[at:], "@media (max-width:1179px){")
    assert re.search(r"\.wf-fl\.none[^{]*\{display:none\}", narrow)
    assert ".wf-rep-k{display:inline}" in narrow


def test_team_done_row_shows_dashes():
    rows = _rows([_closed(2500), _issue(2501)], followups={2500: [(2501, "부모 연결")]},
                 ffacts={2500: _fact(2500, "done", rep_n=3), 2501: _fact(2501)}, team={2500})
    row = next(r for r in rows if r["iid"] == 2500)
    assert fv.rep_cell(row) == '<span class="wf-rep team">—</span>'
    assert fv.fu_line(row) == '<span class="wf-fl team">—</span>'
    assert "has-fu" not in _row_of(fv.render_list(rows, token="T"), 2500)


def test_handoff_missing_line():
    rows = _rows([_closed(7)], ffacts={7: _fact(7, "done", end_kind="인계")})
    (row,) = rows
    assert _text(fv.fu_line(row)) == "후속 못 찾음 · 인계로 닫힘"
    assert re.match(r'<div class="wf-row done d has-fu"', _row_of(fv.render_list(rows, token="T"), 7))


def test_pill_and_subtitle_count_the_same_rows():
    rows = _old_launch_rows()
    assert fv.bucket_counts(rows)["done"] == 1                                 # 접이 둘은 빠진다
    h = fv.render_list(rows, token="T", sub=fv.subtitle(rows))
    assert re.search(r'최근 끝남 <span class="pill ok">1</span>', h)
    assert "최근 끝남 1 ·" in fv.subtitle(rows)
    # 정지 행 하나면 내 차례 알약과 머리 줄이 함께 +1
    halts = [("edge", "2026-10-14T10:00:00 · 게이트 실패")]
    hh = fv.render_list(rows, token="T", halts=halts, now=NOW)
    assert re.search(r'내 차례 <span class="pill warn">1</span>', hh)
    assert fv.subtitle(rows, halts_n=1).startswith("내 차례 1 ·")
    assert fv.bucket_counts(rows, halts_n=1)["me"] == 1


def test_all_old_done_section_still_draws_with_zero_pill():
    rows = [r for r in _old_launch_rows() if r["iid"] != 5]
    sec = _done_sec(fv.render_list(rows, token="T"))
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


def test_done_row_css_contract():
    css = open(CSS, encoding="utf-8").read()
    assert re.search(r"\.wf-row\.d \.wf-fl\{[^}]*min-width:0", css)
    layer = css_rule(css, ".wf-layer")
    assert "min-height:24px" in layer and "font-size:12px" in layer
    assert "font-size:14px" in css_rule(css, ".wf-g")
    assert re.search(r"\.wf-layer\.l-launch[^{]*\{color:var\(--warn\)\}", css)
    assert re.search(r"\.wf-layer\.l-check[^{]*\{color:var\(--accent\)\}", css)
    assert re.search(r"\.wf-layer\.l-end[^{]*\{color:var\(--muted\)\}", css)
    assert re.search(r"\.wf-row\.has-fu \.wf-go\{min-height:72px\}", css)


def test_no_match_shows_one_next_step():
    """판단 32(계획 어긋난 사실 12) — 차례별 거르기 0건은 묶음 머리 없이 0건 줄(공용 `ui.filter_zero` — 「검색 창에서 「q」 찾기」
    단추, 이슈 #20007 판 3) + 다음 걸음 하나. 만든 순 전체에도 없으면(made_n 0) 「끝난 이슈까지 찾아봤다」 한 줄, 있으면 「끝난
    이슈까지 만든 순에서 보기 — n건」. 못 셌으면(None) 만든 순 줄. 0건이면 「본문까지 찾기」 줄은 없다(0건 줄 단추가 같은 일)."""
    rows = _rows([_issue(1, title="대화 면 고치기")])
    zero_line = ('<div class="fbox-zero" data-wd-fzero data-subj="이슈가"><p data-wd-fzt>「없는말」에 맞는 이슈가 없다</p>'
                 '<a class="btn ghost" data-sw-q="없는말" href="/search?q=%EC%97%86%EB%8A%94%EB%A7%90" data-search="/search?q=">'
                 '검색 창에서 「없는말」 찾기</a></div>')
    zero = fv.render_list(rows, token="TOK", q="없는말", made_n=0)
    assert zero_line in zero and "끝난 이슈까지 찾아봤다" in zero and "data-made" not in zero
    three = fv.render_list(rows, token="TOK", q="없는말", made_n=3)
    assert zero_line in three and "끝난 이슈까지 찾아봤다" not in three
    assert "끝난 이슈까지 만든 순에서 보기<span" in three and "— 3건" in three
    unknown = fv.render_list(rows, token="TOK", q="없는말")
    assert zero_line in unknown and "data-made" in unknown
    for h in (zero, three, unknown):
        assert '<section class="wf-b"' not in h and "본문까지 찾기" not in h and h.count('data-sw-q=') == 1
    assert three.count('class="wf-guide"') == unknown.count('class="wf-guide"') == 1 and 'class="wf-guide"' not in zero
    hit = fv.render_list(rows, token="TOK", q="대화", made_n=0)        # 0건이 아니면 길잡이 두 줄 그대로
    assert "data-made" in hit and "본문까지 찾기" in hit and '<div class="fbox-zero" data-wd-fzero data-subj="이슈가" hidden>' in hit
