"""이슈 목록 작업 탭의 묶음 그림(이슈 #20762 작업 3, 설계 3~5절) — 행의 속, 머리, 접이, 두 번 서는 이슈, 세션 목록을 모르는 때, 거르기.

행은 `flow.rows` 가 재료에서 지은 것을 쓴다(`test_issuegroup` 과 같다). html 은 글로 견주지 않고 열쇠와 속성으로 찾는다."""
import os
import re

import pytest

import flow_view
import group_view
import issuegroup as ig
import merge_queue
import sessionlist
import ui
from test_flow import NOW, _ago_iso, _rows, _sess, _stopped_round
from test_flow_turn import _turn
from test_issuegroup import _i, _lost, _resv


@pytest.fixture(autouse=True)
def _no_git(monkeypatch):
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda row: False)


def _draw(rows, **kw):
    return flow_view.render_list(rows, token="T", now=NOW, **kw)


def _sec(html, group):
    """묶음 하나의 html — 없으면 빈 글."""
    m = re.search(rf'<section [^>]*id="wf-g-{group}".*?</section>', html, re.S)
    return m.group(0) if m else ""


def _groups(html):
    return re.findall(r'<section [^>]*id="wf-g-([a-z-]+)"', html)


def _keys(html):
    return re.findall(r'<div class="wf-row"[^>]* data-key="([^"]+)"', html)


def _row(html, key):
    """행 하나의 본문 링크까지."""
    m = re.search(rf'<div class="wf-row"[^>]* data-key="{re.escape(key)}".*?</a>', html, re.S)
    assert m, key
    return m.group(0)


def _say(html):
    """보이는 글 — 아이콘 이름과 태그를 뺀 것."""
    return " ".join(re.sub(r"<[^>]+>", " ", re.sub(r'<span class="msr[^>]*>[^<]*</span>', "", html)).split())


def _head(sec):
    return _say(re.search(r'<(div|h2) (?:data-app-name-room )?class="wf-gh[^>]*>.*?</\1>(?=<|$)', sec, re.S).group(0))


def _boxes(sec):
    """접이 상자 id → 그 안의 행 열쇠."""
    return {i: _keys(body) for i, body in
            re.findall(r'<div id="([^"]+)" data-sfbox[^>]*>(.*?)(?=<div id="[^"]+" data-sfbox|</section>)', sec, re.S)}


def _btn(sec):
    return re.search(r"<button [^>]*data-sf=.*?</button>", sec, re.S).group(0)


def _mirror(rows, today=0, unseen=0):
    return flow_view.DoneMirror(rows, today, unseen)


def _stopped(*ids, pinned=0):
    """사람이 세워 둔 이슈들 — 「미뤄 둔 것」에 선다."""
    return _rows([_i(n, pinned=int(n == pinned)) for n in ids], [_stopped_round(n) for n in ids], sessions={n: (1, "") for n in ids})


def _fresh(n, **kw):
    return [_i(i, "open", created=_ago_iso(days=100 - i), **kw) for i in range(1, n + 1)]


# ── 행 ───────────────────────────────────────────────────────────────────────

def test_a_row_says_when_title_one_fact_and_repo():
    (r,) = _rows([_i(7, turn=_turn("close", "닫을 차례"), updated=_ago_iso(days=2))], sessions={7: (1, "")})
    html = _draw([dict(r, repo="")], names=True)
    row = _row(html, "issue-7")
    assert 'data-g="me"' in row and 'class="wf-gl"' in row and "data-nav-main" in row
    assert _say(row).startswith("2일째 #7 이슈 7 닫을 차례")
    assert row.index("wf-when") < row.index("wf-t") < row.index("wf-fact") < row.index("wf-rp")
    # 옛 행의 칸은 없다 — 표지, 단계 칸, 비용, 문제 바탕
    assert not re.search(r'wf-ic|wf-sg|wf-cost|wf-st"|class="wf-row [a-z]|data-other', row)
    # 껍데기는 그대로다: 거르기 재료, 시트, 밀기, ⋯
    assert 'data-ids="7"' in row and " data-lp" in row and "data-swipe" in row
    assert "rowmenu" in html and 'class="rp-acts' in html
    assert "wf-rp" not in _row(_draw([r]), "issue-7")


def test_a_row_without_fact_or_repo_has_no_second_part():
    (r,) = _rows([_i(1, "open")])
    row = _row(_draw([r]), "issue-1")
    assert "wf-mt" not in row and _say(row) == "3일째 #1 이슈 1"


def test_a_running_row_shows_step_bars_and_tokens_and_the_rest_do_not():
    rows = _rows([_i(1), _i(2, "open")], [_sess(1, "work", "working")], sessions={1: (1, ""), 2: (0, "")})
    row = next(r for r in rows if r["iid"] == 1)
    row["tk"] = {"key": "s-a", "round": 34700, "issue": None, "run": 3, "irun": None, "last": NOW.timestamp(), "missing": 0,       # `outpulse.entry` 의 꼴
                 "bars": [1] * 10, "live": True, "wait": {"k": "", "at": None}, "gate": None}
    row["stage"] = {"d": 1, "c": 1, "p": (1, 2), "m": 0, "s": 0, "w": "구현", "name": "구현", "tip": ""}
    html = _draw(rows)
    got = _row(html, "issue-1")
    assert '<span class="wf-step">구현</span>' in got and 'data-g="run"' in got and 'data-tk="s-a"' in got and "<b>34.7K</b> 토큰" in got
    assert "wf-tk" not in _row(html, "issue-2") and "wf-step" not in _row(html, "issue-2")


def test_a_bad_fact_wears_the_warning_mark():
    r = _rows([_i(1)], [_sess(1, "work", "working")])[0]
    r = _lost(r, "ask")
    (pc,) = re.findall(r'<div class="wf-row"[^>]*data-noiid>.*?</div>', _draw([r]), re.S)
    assert 'class="wf-fact bad"' in pc and 'aria-hidden="true">warning<' in pc


def test_the_related_issue_button_is_hidden_and_still_opens_the_place():
    rows = _rows([_i(1, "open"), _i(2, "open")])
    rows[0]["kids"] = [{"id": 2, "title": "이슈 2", "state": "open", "sess_n": 0}]
    html = _draw(rows)
    b = re.search(r'<button type="button" class="wf-xp"[^>]*>', html).group(0)
    assert " hidden" in b and 'aria-controls="rel-1"' in b and 'id="rel-1"' in html


# ── 머리와 차례 ──────────────────────────────────────────────────────────────

def _all():
    issues = [_i(1, turn=_turn("close", "닫을 차례")), _i(2), _i(3, turn=_resv("2026-10-15", "09:00")), _i(4, "open"),
              _i(5), _i(6, "done", done_at=_ago_iso(hours=1)),
              _i(7, "done", done_at=_ago_iso(days=3), pinned=1, pin_rank=1)]
    return _rows(issues, [_sess(2, "work", "working"), _stopped_round(5)], sessions={i["id"]: (0 if i["id"] == 4 else 1, "") for i in issues})


def test_groups_stand_in_the_order_of_the_design_and_rows_in_the_order_of_split():
    rows = _all()
    done = [r for r in rows if r["iid"] in (6, 7)]
    html = _draw(rows, mirror=_mirror(done, today=1))
    want = ig.split(rows, NOW)
    assert all(want[g] for g in ig.GROUPS if g != "tail")
    assert _groups(html) == [g for g in ig.GROUPS if want[g]]
    for g in _groups(html):
        got = [re.sub(r"^(pins|tail)-", "issue-", k) for k in _keys(_sec(html, g))]
        assert got == [r["key"] for r in want[g]], g


def test_my_turn_counts_its_lines_by_the_three_menus():
    rows = _rows([_i(1, turn=_turn("close", "닫을 차례")), _i(2, turn=_turn("close", "닫을 차례"), pinned=1)], sessions={1: (1, ""), 2: (1, "")})
    sec = _sec(_draw(rows, halts=[("관제소", "2026-10-14T14:00:00 · 게이트 빨강")]), "me")
    assert _head(sec) == "내 차례 3 머지 1 · 이슈 2"
    halt = _row(sec, "halt-관제소")
    assert _say(halt) == "1시간째 머지 큐가 멈췄다 다시 돌려야 이어진다" and 'href="/merge"' in halt and "data-noiid" in halt


def test_done_says_today_and_unseen_reports_and_goes_to_its_tab():
    rows = [dict(r, unseen=[6]) for r in _all() if r["iid"] == 6]
    sec = _sec(_draw(_all(), mirror=_mirror(rows, today=2, unseen=13)), "done")
    assert _head(sec) == "끝남 오늘 2건 · 안 본 리포트 13 모두 보기" and "data-gn" not in sec
    assert 'href="/issues?t=done"' in sec and "data-mirror" in sec
    assert 'class="wf-fact rep wf-unseen" data-unseen="6"' in sec
    assert not _sec(_draw(_all()), "done")            # 재료를 못 읽었으면 그 묶음만 빠진다


# ── 접이 ─────────────────────────────────────────────────────────────────────

def test_a_folded_group_says_what_each_width_hides():
    sec = _sec(_draw(_rows(_fresh(6))), "fresh")
    b = _btn(sec)
    assert '<span class="wf-gm-d">3건 더</span><span class="wf-gm-p">4건 더</span>' in b
    assert 'aria-expanded="false"' in b and 'aria-controls="wf-sf-fresh"' in b
    assert _keys(re.search(r'<div class="wf-po">.*?(?=<div id=)', sec, re.S).group(0)) == ["issue-3"]
    assert _boxes(sec) == {"wf-sf-fresh": ["issue-4", "issue-5", "issue-6"]}
    assert "대기 모두" in sec


def test_only_the_phone_folds_when_the_desktop_has_room():
    sec = _sec(_draw(_rows(_fresh(3))), "fresh")
    b = _btn(sec)
    assert 'class="wf-gm po"' in b and "wf-gm-d" not in b and '<span class="wf-gm-p">1건 더</span>' in b
    assert "aria-controls" not in b and "data-sfbox" not in sec and "대기 모두" not in sec
    assert "data-sf" not in _sec(_draw(_rows(_fresh(2))), "fresh")


def test_both_widths_hide_the_same_in_the_reserved_group():
    issues = [_i(n, turn=_resv("2026-10-15", f"{n + 8:02d}:00")) for n in range(1, 6)]
    sec = _sec(_draw(_rows(issues)), "resv")
    assert '<span class="wf-gm-n"><span>2건 더</span></span>' in _btn(sec) and "wf-po" not in sec
    assert _boxes(sec) == {"wf-sf-resv": ["issue-4", "issue-5"]}


def test_a_pinned_row_never_folds_and_splits_the_box():
    issues = [_i(n, turn=_resv("2026-10-15", f"{n + 8:02d}:00"), pinned=int(n == 5)) for n in range(1, 8)]
    sec = _sec(_draw(_rows(issues)), "resv")
    assert 'aria-controls="wf-sf-resv wf-sf-resv-2"' in _btn(sec) and "3건 더" in _btn(sec)
    assert _boxes(sec)["wf-sf-resv"][0] == "issue-4" and _boxes(sec)["wf-sf-resv-2"] == ["issue-6", "issue-7"]
    assert _keys(sec) == [f"issue-{n}" for n in range(1, 8)]


def test_rows_waiting_for_another_issue_fold_under_their_own_line_once():
    rows = _rows([*_fresh(2), _i(3, "open", created=_ago_iso(days=200))])
    r = next(r for r in rows if r["iid"] == 3)
    r["grp"] = dict(r["grp"], deps=[1])
    sec = _sec(_draw(rows), "fresh")
    assert _keys(sec) == ["issue-1", "issue-2", "issue-3"]            # 한 번씩만 그린다 — 두 번이면 열쇠가 밀린다
    assert _boxes(sec) == {"wf-sf-fresh": ["issue-3"]}
    assert "앞 이슈가 끝나야 시작할 수 있는 것 1" in sec and "<span>1건 더</span>" in _btn(sec)


def test_the_put_off_group_folds_all_but_the_pinned():
    sec = _sec(_draw(_stopped(1, 2, 3, pinned=2)), "later")
    assert "low" in sec.split(">")[0] and "data-sfhead" in _btn(sec) and _say(_btn(sec)) == "미뤄 둔 것 3"
    assert "issue-2" not in _boxes(sec)["wf-sf-later"] and len(_boxes(sec)["wf-sf-later"]) == 2


def test_fold_names_are_the_ones_the_browser_remembers():
    issues = [*_fresh(5), *[_i(n, turn=_resv("2026-10-15", "09:00")) for n in range(11, 16)],
              _i(22, "done", done_at=_ago_iso(days=3), pinned=1)]
    html = _draw(_rows(issues) + _stopped(21))
    assert set(re.findall(r'data-sf="([^"]+)"', html)) <= set(flow_view.SF_KEYS)
    assert {"resv", "fresh", "later", "pins"} <= set(re.findall(r'data-sf="([^"]+)"', html))
    assert "split(' ')" in flow_view.FOLD_OPEN_JS            # 단추 하나가 상자 여럿을 편다
    ids = re.findall(r'\sid="([^"]+)"', html)
    assert len(ids) == len(set(ids))


# ── 두 번 서는 이슈 ──────────────────────────────────────────────────────────

def test_an_issue_that_stands_twice_keeps_one_key_and_one_panel():
    rows = _rows([_i(7, "done", done_at=_ago_iso(hours=1), pinned=1, pin_rank=1)])
    rows[0]["kids"] = [{"id": 9, "title": "이슈 9", "state": "open", "sess_n": 0}]
    html = _draw(rows, mirror=_mirror(rows, today=1))
    assert _keys(_sec(html, "done")) == ["issue-7"] and _keys(_sec(html, "pins")) == ["pins-7"]
    again = _row(html, "pins-7")
    assert 'data-panel-iid="7"' in again and 'data-pin-iid="7"' in again and "data-rel" not in again
    assert html.count('id="rel-7"') == 1 and "data-pinsort" in _sec(html, "pins")
    assert "wf-pin-h" in _sec(html, "pins") and "wf-pin-h" not in _sec(html, "done")
    assert _keys(_draw(rows)) == ["issue-7"]                  # 끝남 줄에 없으면 제 열쇠다


# ── 끊긴 PC ──────────────────────────────────────────────────────────────────

def _lost_two():
    rows = _rows([_i(1), _i(2)], [_sess(n, "work", "working", bg=str(n) * 8) for n in (1, 2)])
    return [_lost(r, "ask") for r in rows]


def test_a_lost_pc_is_one_line_that_opens_its_issues():
    html = _draw(_lost_two(), names=True)
    assert _keys(html) == ["pc:w1"] and _head(_sec(html, "me")) == "내 차례 1 이슈 1"
    row = _row(html, "pc:w1")
    assert "pc=w1" in row and _say(row).startswith("40분째 PC w1 이 안 닿는다 이슈 2건을 옮길지 고른다")
    # 셈은 첫 이슈의 저장소로 하고(메뉴의 범위별 수가 목록과 맞는다), 화면은 저장소 칸을 비운다
    rows = [dict(r, repo="edge") for r in _lost_two()]
    assert [r["repo"] for r in ig.lost_rows(rows, NOW)] == ["edge"] and "wf-rp" not in _row(_draw(rows, names=True), "pc:w1")


@pytest.mark.parametrize("kw", [{"pick": frozenset({1, 2})}, {"q": "이슈"}])
def test_the_view_of_that_pc_and_a_filter_show_each_issue(kw):
    html = _draw(_lost_two(), **kw)
    assert sorted(_keys(_sec(html, "me"))) == ["issue-1", "issue-2"] and "data-noiid" not in html


# ── 이슈 없는 세션, 빈 화면, 세션 목록을 모르는 때 ───────────────────────────

def test_a_session_without_an_issue_has_no_number_and_no_menu():
    s = dict(_sess(None, "work", "working"), flow_only=True, title="손으로 띄운 것")
    html = _draw(_rows([], [s]))
    row = _row(html, "bg-aaaaaaaa")
    assert 'class="id"' not in row and "손으로 띄운 것" in _say(row) and "/sessions?s=aaaaaaaa" in row
    assert "rowmenu" not in _sec(html, "run")


def test_the_two_first_groups_stand_empty_and_the_others_do_not():
    html = _draw(_rows([_i(1, "open")]))
    assert _groups(html) == ["me", "run", "fresh"]
    assert _head(_sec(html, "me")) == "내 차례 없음" and _head(_sec(html, "run")) == "처리 중 없음"
    assert "warn" not in _sec(html, "me") and "progress_activity" not in _sec(html, "run")


def test_nothing_at_all_is_the_empty_page():
    html = _draw([])
    assert "data-groups" not in html and flow_view.EMPTY in html
    assert "data-groups" in _draw([], halts=[("관제소", "")])
    assert "data-groups" in _draw([], sess=group_view.Sess("pending"))


def test_an_empty_repo_does_not_say_none_twice():
    done = _rows([_i(6, "done", done_at=_ago_iso(hours=1))])
    html = _draw(done, scope="/r", mirror=_mirror(done, today=1))
    assert _groups(html) == ["done"] and "열린 이슈 0건" in _say(html)


def test_a_session_list_still_coming_is_said_in_the_head():
    rows = _rows([_i(1)], sess_pending="pending", sessions={1: (1, "")})
    sec = _sec(_draw(rows, sess=group_view.Sess("pending")), "run")
    assert _head(sec) == "처리 중 1 세션 상태를 받는 중" and _say(_row(sec, "issue-1")).startswith("확인 중 #1")


def test_a_session_list_that_failed_offers_to_read_again():
    rows = _rows([_i(1)], sess_pending="failed", sessions={1: (1, "")})
    sec = _sec(_draw(rows, sess=group_view.Sess("failed", "3번 잇달아 실패")), "run")
    assert _head(sec) == "처리 중 1 못 읽었다 다시 읽기" and "data-reread" in sec and 'title="3번 잇달아 실패"' in sec
    assert _say(_row(sec, "issue-1")).startswith("모름 #1")


def test_the_alert_about_sessions_moves_into_the_head_only_on_the_work_tab():
    say = flow_view._sess_state
    assert say([], flow_view.FLOW_PENDING, "work") == ([], flow_view.FLOW_PENDING_QUIET, group_view.Sess("pending"))
    notes, stale, sess = say([], sessionlist.pending_failed(3, "잠김"), "work")
    assert (notes, stale, sess.state) == ([], "", "failed") and "3번 잇달아 실패했다: 잠김" in sess.why and "<" not in sess.why
    lost, other = (sessionlist.REGISTRY_FAIL, "OSError", "다시"), ("다른 알림", "글", "")
    notes, stale, sess = say([lost, other], "낡음", "work")
    assert notes == [other] and stale == "낡음" and sess.state == "failed" and "OSError" in sess.why
    assert say([lost], "낡음", "done") == ([lost], "낡음", group_view.Sess())
    assert say([other], "", "work") == ([other], "", group_view.Sess())


# ── 짜임 셋 ──────────────────────────────────────────────────────────────────

def _busy():
    """묶음 여덟이 다 서는 행들과 끝남 줄의 재료."""
    rows = _rows([_i(1, turn=_turn("close", "닫을 차례")), _i(2), _i(3, turn=_resv("2026-10-15", "09:00")), *_fresh(9)[3:],
                  _i(20, "done", pinned=1, done_at=_ago_iso(days=2)), _i(50)],
                 [_sess(2, "work", "working"), _stopped_round(50)], sessions={1: (1, ""), 2: (1, ""), 50: (1, "")})
    done = [_rows([_i(n, "done", done_at=_ago_iso(hours=n))])[0] for n in range(30, 46)]
    return rows + done, _mirror(done, today=2)


def _band(html):
    return re.search(r'<div (?:data-app-name-room )?class="wf-now">.*?</div>', html, re.S).group(0)


def _cols(html):
    return {k: _groups(body) for k, body in re.findall(r'<div class="wf-gs" id="wf-c-([a-z]+)"(.*?)(?=<div class="wf-gs" id=|$)', html, re.S)}


def test_columns_hold_the_groups_by_when():
    rows, mirror = _busy()
    html = _draw(rows, mirror=mirror, layout="cols")
    assert _cols(html) == {"now": ["me", "run"], "next": ["resv", "fresh", "later"], "end": ["done", "pins"]}
    tabs = re.search(r'<div class="wf-ct" role="tablist".*?</div>', html, re.S).group(0)
    assert _say(tabs) == "지금 2 다음 7 끝남"                                  # 접힌 「미뤄 둔 것」은 안 센다
    assert re.findall(r'aria-selected="(true|false)"', tabs) == ["true", "false", "false"] and tabs.count('tabindex="-1"') == 2
    for key in ("now", "next", "end"):
        assert f'id="wf-ct-{key}" aria-controls="wf-c-{key}"' in tabs and f'id="wf-c-{key}" role="tabpanel" aria-labelledby="wf-ct-{key}"' in html
    assert len(_keys(_sec(html, "done"))) == 14 and "wf-po" not in html
    assert len(_boxes(_sec(html, "fresh"))["wf-sf-fresh"]) == 1                  # 여섯 가운데 다섯이 먼저 보인다


def test_an_empty_column_says_so():
    html = _draw(_rows([_i(1, turn=_turn("close", "닫을 차례"))], sessions={1: (1, "")}), layout="cols", mirror=_mirror([]))
    assert _cols(html) == {"now": ["me", "run"], "next": [], "end": []} and html.count('class="wf-nil">없음<') == 2
    assert 'class="wf-nil">못 읽었다<' in _draw(_rows([_i(1, "open")]), layout="cols")      # 끝남 줄의 재료를 못 읽었다


def test_the_time_line_runs_from_done_through_now_to_later():
    rows, mirror = _busy()
    html = _draw(rows, mirror=mirror, layout="time")
    assert _groups(html) == ["done", "me", "run", "resv", "fresh", "later", "pins"]
    done = _sec(html, "done")
    assert _keys(done) == ["issue-33", "issue-32", "issue-31", "issue-30"]        # 오래된 것이 위
    assert _keys(re.search(r'<div class="wf-po">.*?(?=</div><div class="wf-row" data-nav-item data-key="issue-31")', done, re.S).group(0)) == ["issue-33", "issue-32"]
    assert html.index('id="wf-g-done"') < html.index("wf-now") < html.index('id="wf-g-me"')
    assert _say(_band(html)) == f"지금 {NOW:%H:%M} 내 차례 1 · 처리 중 1"
    for g in ("me", "run"):
        assert "wf-gh" not in _sec(html, g) and f'aria-label="{ig.NAMES[g]}"' in _sec(html, g)
    assert "data-sf=" not in _sec(html, "resv")


def test_the_now_band_says_what_the_two_heads_said():
    idle = _rows([_i(1, "open")])
    say = lambda **kw: _say(_band(_draw(idle, layout="time", **kw))).split(" ", 2)[2]      # noqa: E731
    assert say() == "내 차례 없음 · 처리 중 없음"
    assert say(sess=group_view.Sess("pending")) == "내 차례 없음 · 처리 중 세션 상태를 받는 중"
    assert say(sess=group_view.Sess(old="세션 목록 1분 전 값")) == "내 차례 없음 · 처리 중 없음 세션 목록 1분 전 값"
    failed = _draw(idle, layout="time", sess=group_view.Sess("failed", "3번 잇달아 실패"))
    assert _say(_band(failed)).endswith("처리 중 못 읽었다 다시 읽기") and "data-reread" in _band(failed) and 'title="3번 잇달아 실패"' in _band(failed)


def test_filtering_uses_one_arrangement():
    """거르는 동안은 어느 짜임이든 위에서 아래로다 — 안 고른 탭에 맞는 이슈가 숨지 않는다."""
    rows, _m = _busy()
    cut = lambda h: h.split(">", 1)[1]      # noqa: E731 — 뿌리의 `data-layout` 만 다르다
    want = _draw(rows, q="이슈")
    for lay in ("cols", "time"):
        got = _draw(rows, q="이슈", layout=lay)
        assert cut(got) == cut(want) and f'data-layout="{lay}"' in got.split(">", 1)[0], lay


def test_counts_do_not_depend_on_the_layout():
    rows, mirror = _busy()
    attr = lambda h: re.search(r"data-tabcount='([^']*)'", h).group(1)      # noqa: E731
    heads = lambda h, gs: {g: re.search(r"data-gn>(\d+)<", _sec(h, g)).group(1) for g in gs}      # noqa: E731
    got = {lay: _draw(rows, mirror=mirror, layout=lay) for lay in flow_view.LAYOUTS}
    every = ("resv", "fresh", "later", "pins")
    assert len({attr(h) for h in got.values()}) == 1 and len({str(heads(h, every)) for h in got.values()}) == 1


def test_the_app_name_has_a_line_in_every_layout():
    """관제소 이름이 설 줄(`data-app-name-room`) — 짜임마다 맨 위 묶음의 머리이고, 세 열은 열마다 하나다. 접이의 머리에는 안 단다."""
    rows, mirror = _busy()
    for lay, n in (("list", 1), ("cols", 3), ("time", 1)):
        assert _draw(rows, mirror=mirror, layout=lay).count("data-app-name-room") == n, lay
    html = _draw(rows, mirror=mirror, layout="time")
    assert html.index("data-app-name-room") < html.index('data-key="')
    assert "data-app-name-room" in _band(_draw(_rows([_i(1, "open")]), layout="time"))      # 끝난 것이 없으면 띠가 첫 줄이다


# ── 거르기 ───────────────────────────────────────────────────────────────────

def test_a_filter_opens_the_folds_and_drops_the_mirrored_groups():
    rows = _rows([*_fresh(6), _i(8, "done", done_at=_ago_iso(hours=1), pinned=1)])
    html = _draw(rows, q="이슈", halts=[("관제소", "")], mirror=_mirror([], today=1))
    assert _keys(_sec(html, "fresh")) == [f"issue-{n}" for n in range(1, 7)]
    assert "data-sfbox" not in _sec(html, "fresh") and "data-sf=" not in _sec(html, "fresh")
    assert not {"done", "pins", "tail", "run"} & set(_groups(html)) and "halt-" not in html


def test_a_filter_keeps_the_put_off_fold_open_and_out_of_the_memory():
    sec = _sec(_draw(_stopped(1), q="이슈"), "later")
    assert "data-sfq disabled" in _btn(sec) and 'aria-expanded="true"' in _btn(sec) and "data-sfbox hidden" not in sec


def test_a_filter_with_no_match_says_so():
    html = _draw(_rows([_i(1, "open")]), q="없는말")
    assert "data-groups" not in html and "없는말" in html


def test_the_page_and_the_fragment_draw_with_the_same_materials(monkeypatch):
    """두 부르는 곳이 끝남 줄과 세션 형편을 함께 넘긴다 — 한쪽이 빠지면 30초 뒤 묶음이 사라지거나 생긴다."""
    seen = []
    rows = _rows([_i(1)], sess_pending="pending", sessions={1: (1, "")})
    monkeypatch.setattr(flow_view, "_build", lambda now: (rows, [], flow_view.FLOW_PENDING, None, {}))
    monkeypatch.setattr(flow_view, "done_mirror", lambda *a, **k: _mirror([], today=4))
    real = flow_view.render_list
    monkeypatch.setattr(flow_view, "render_list", lambda *a, **k: seen.append(k) or real(*a, **k))
    flow_view.render_list_fragment("T", now=NOW)
    flow_view.render_page("T", now=NOW)
    assert [(k["mirror"].today, k["sess"].state) for k in seen] == [(4, "pending")] * 2
    seen.clear()
    flow_view.render_list_fragment("T", now=NOW, q="이슈")                 # 글로 거를 때도 싣는다 — 끝남 줄에 서 있던 이슈를 찾는다
    flow_view.render_list_fragment("T", now=NOW, t="done")
    assert ["mirror" in k for k in seen] == [True, False]


def test_icons_the_groups_use_are_in_the_font():
    names = set(open(os.path.join(os.path.dirname(ui.__file__), "assets/msr-icons.txt")).read().split())
    assert {"warning", "description", "expand_more", "progress_activity"} <= names
