"""다시 챙길 날(이슈 #20147) 작업 4 — 차례별 목록의 「챙길 차례」 행과 수.

돌아온 다시 챙길 날(`recheck.due`)은 `flow.attach_turns` 가 `_rc` 로 싣고, `_row_for_issue` 가 내 차례에 세운다. 다른 「내 차례」 까닭이
있으면 그 글 뒤에 붙고(판단 19), 진행 중·예약·보류·선행·대기·오래 끊긴 회차는 챙길 차례가 이긴다(규칙 마). 내 차례 안 차례와 접기는
decisions.md 5절 「내 차례 안의 순서」, 수는 판단 21. 흐름 행의 `now`·`stall` 칸(옛 「지금」 갈래)은 손대지 않는다(규칙 사).
"""
import datetime as dt
import re

import pytest
from helpers import new_issue

import flow
import flow_view as fv
import menucount as mc
import recheck
import sessionlist as sl
import tracker
from test_flow import _sess

NOW = dt.datetime(2026, 12, 9, 15, 0, 0)
TODAY = "2026-12-09"


def rc_issue(iid=1, *, at, since, note="", state="open", tags="", title=None, **kw):
    r = {"id": iid, "title": title or f"이슈 {iid}", "state": state, "tags": tags, "done_at": None, "_rep_state": state,
         "archived_until": at, "wait_since": since, "wait_note": note, **kw}
    r["_rc"] = recheck.due(r, TODAY)
    return r


def plain(iid, state="open", **kw):
    return {"id": iid, "title": kw.pop("title", f"이슈 {iid}"), "state": state, "tags": kw.pop("tags", ""),
            "done_at": None, "_rep_state": state, **kw}


def _rows(issues, sess=(), merges=(), dcounts=None, **kw):
    return flow.rows(list(issues), list(sess), list(merges), dcounts or {}, today=TODAY, now=NOW, **kw)


def _one(*a, **kw):
    (r,) = _rows(*a, **kw)
    return r


def _by(rows, iid):
    return next(r for r in rows if r["iid"] == iid)


# ── 행 판정 ────────────────────────────────────────────────────────────────

def test_waiting_issue_comes_back_as_my_turn_with_reason():
    r = _one([rc_issue(at="2026-12-01", since="2026-10-20", note="제품 담당 확인")])
    assert (r["bucket"], r["rc_only"], r["other"], r["center"]) == ("me", True, "", "w")
    assert r["status"] == "챙길 차례 8일 지남 · 제품 담당 확인 · 50일째"
    assert r["hot"] is True and r["action"]["kind"] == "open"
    assert r["issue"]["wait_since"] == "2026-10-20" and r["issue"]["wait_note"] == "제품 담당 확인"
    today = _one([rc_issue(at=TODAY, since="2026-11-25")])
    assert today["status"] == "챙길 차례 오늘 · 기다린 지 14일"


def test_other_turn_reason_stays_first_and_gets_the_suffix():
    r = _one([rc_issue(at=TODAY, since="2026-11-25", note="배포 일정 회신")], dcounts={1: 1})
    assert r["status"] == "대기 · 결정 1건 답 기다림 · 챙길 차례 오늘 · 배포 일정 회신"
    assert (r["bucket"], r["rc_only"], r["other"]) == ("me", False, "")          # 결정 몫으로 안 빠진다
    assert r["action"]["kind"] == "answer"
    bare = _one([plain(1)], dcounts={1: 1})
    assert bare["other"] == "dec" and "rc" in bare and bare["rc"] is None


@pytest.mark.parametrize("case", ["run", "resv", "hold", "dep", "wait"])
def test_recheck_wins_over_run_resv_hold_dep_wait(case):
    import reserve
    kw, sess = {}, []
    issue = rc_issue(at="2026-12-01", since="2026-10-20", note="제품 담당 확인")
    if case == "run":
        sess = [_sess(1, "work", "working", status="일하는 중")]
    elif case == "resv":
        issue["_turn"] = {"kind": "resv", "word": "예약 12-13", "short": "", "why": "", "miss": "",
                          "resv": reserve.Resv("2026-12-13", "조건", 6, 7, 1, False, ""), "broken": None}
    elif case == "hold":
        issue["state"] = issue["_rep_state"] = "hold"
    elif case == "dep":
        kw["blockers"] = {1: [5]}
    got = _one([issue], sess, **kw)
    assert (got["bucket"], got["rc_only"]) == ("me", True)
    want = "챙길 차례 8일 지남 · 제품 담당 확인 · 50일째"
    assert got["status"] == (want + " · 세션 일하는 중" if case == "run" else want)


def test_old_relaunch_is_not_folded_when_due():
    s = _sess(1, "wait", "relaunch", wait_min=sl.OLD_RELAUNCH_MIN + 60)
    assert _one([plain(1)], [s])["old_relaunch"] is True
    r = _one([rc_issue(at=TODAY, since="2026-11-25", note="회신")], [s])
    assert (r["old_relaunch"], r["rc_only"]) == (False, True)
    assert r["status"] == "챙길 차례 오늘 · 회신 · 14일째"
    fresh = _one([rc_issue(at=TODAY, since="2026-11-25", note="회신")], [_sess(1, "wait", "relaunch", wait_min=30)])
    assert fresh["rc_only"] is False and fresh["status"].endswith(" · 챙길 차례 오늘 · 회신")


@pytest.mark.parametrize("sess", [[], [_sess(1, "work", "working")], [_sess(1, "wait", "relaunch", wait_min=30)]])
def test_now_columns_are_untouched(sess):
    a = _one([rc_issue(at="2026-12-01", since="2026-10-20")], sess)
    b = _one([plain(1)], sess)
    assert (a["now"], a["stall"]) == (b["now"], b["stall"])


def test_plain_archive_coming_back_stays_in_wait():
    r = _one([rc_issue(at="2026-12-01", since="")])
    assert r["rc"] is None and r["bucket"] == "wait" and not r["rc_only"]
    assert fv.bucket_counts([r])["me"] == 0


def test_order_inside_my_turn():
    rows = _rows([plain(1), plain(2),
                  rc_issue(3, at="2026-12-04", since="2026-11-01"),
                  rc_issue(4, at="2026-12-01", since="2026-11-01"),
                  rc_issue(5, at="2026-12-02", since="2026-10-01"),
                  rc_issue(6, at="2026-12-02", since="2026-09-01"),
                  rc_issue(7, at=TODAY, since="2026-11-01"),
                  rc_issue(8, at="2026-12-02", since="2026-09-01")],
                 [_sess(1, "wait", "ask", wait_min=5, bg="aaaaaaaa"), _sess(2, "wait", "relaunch", wait_min=30, bg="bbbbbbbb")])
    me = [r["iid"] for r in fv.me_order(rows)]
    assert me == [1, 2, 4, 6, 8, 5, 3, 7]
    assert [r["iid"] for r in rows if r["bucket"] == "me"] == me


def test_layout_folds_after_three_and_never_today():
    past = [_one([rc_issue(i, at=f"2026-12-0{i}", since="2026-11-01")]) for i in range(1, 6)]
    today = [_one([rc_issue(i, at=TODAY, since="2026-11-01")]) for i in (6, 7)]
    opened, folded, now = recheck.layout(past + today, filtering=False)
    assert [r["iid"] for r in opened] == [1, 2, 3] and [r["iid"] for r in folded] == [4, 5]
    assert [r["iid"] for r in now] == [6, 7]
    assert recheck.fold_label(folded) == "챙길 차례 2건 더 · 가장 오래된 것 5일 지남"
    opened, folded, _n = recheck.layout(past[:4], filtering=False)
    assert len(opened) == 4 and folded == []
    opened, folded, _n = recheck.layout(past, filtering=True)
    assert len(opened) == 5 and folded == []
    two = [_one([rc_issue(i, at=d, since="2026-11-01")]) for i, d in ((1, "2026-12-05"), (2, "2026-12-06"),
                                                                        (3, "2026-12-06"), (4, "2026-12-07"), (5, "2026-12-07"))]
    assert recheck.fold_label(recheck.layout(two, filtering=False)[1]) == "챙길 차례 2건 더 · 가장 오래된 것 2일 지남"


def _pile():
    return _rows([rc_issue(i, at=f"2026-12-0{i}", since="2026-11-01") for i in range(1, 6)]
                 + [rc_issue(i, at=TODAY, since="2026-11-01") for i in (6, 7)])


def test_counts_include_folded_recheck_rows():
    rows = _pile()
    assert fv.bucket_counts(rows)["me"] == 7
    assert fv.subtitle(rows).startswith("내 차례 7 · ")


def test_render_list_bold_title_and_tail_spans():
    rows = _rows([rc_issue(9, at="2026-12-01", since="2026-10-20", note="제품 담당 확인")]) + _pile()
    h = fv.render_list(rows, token="T")
    row = re.search(r'<div class="wf-row[^"]*"[^>]*data-key="issue-9".*?</a>', h, re.S).group(0)
    assert re.match(r'<div class="wf-row rc"', row)
    assert '<span class="nw-k st-warn">챙길 차례 8일 지남</span>' in row
    assert '<span class="rc-n">제품 담당 확인</span>' in row and "50일째" in row
    fold = re.search(r'<details class="fold-inline wf-fold" data-keep="wf-rc">\s*<summary[^>]*>([^<]*)', h)
    assert fold and fold.group(1).startswith("챙길 차례 3건 더 · 가장 오래된 것 ")
    me = re.search(r'id="wf-g-me".*?</section>', h, re.S).group(0)
    keys = re.findall(r'data-key="(issue-\d+)"', me)
    assert keys == [f"issue-{i}" for i in (9, 1, 2, 3, 4, 5, 6, 7)]
    assert keys[:3] == ["issue-9", "issue-1", "issue-2"] and me.index("wf-rc") < me.index('data-key="issue-6"')
    over = _rows([rc_issue(1, at=TODAY, since="2026-11-25", note="배포 일정 회신")], dcounts={1: 1})
    tail = fv.tail(over[0])
    assert tail.endswith(' · <span class="nw-k st-warn">챙길 차례 오늘</span> · 배포 일정 회신')


def test_render_list_bold_title_css():
    css = open(fv.__file__.rsplit("/", 1)[0] + "/web/shell.css", encoding="utf-8").read()
    assert ".wf-row.rc .wf-t{font-weight:600}" in css
    assert re.search(r"\.rc-n\{[^}]*text-overflow:ellipsis", css) and ".wf-st.rc-fx{display:flex" in css
    # 가운데(기다리는 것)만 준다(판단 7) — `.rc-n` 은 까닭 값(`.wf-v[data-v=why]`) 안이라 그 값도 줄어드는 flex 다(이슈 #20284). 제목은
    # 제 줄이라 꼬리와 자리를 다투지 않는다 — 펴진 행의 제목 하한 낮추기는 걷었다
    assert ".wf-st.rc-fx>.wf-v[data-v=why]{display:flex;flex:0 1 auto;min-width:0}" in css
    assert ".wf-go:has(>.wf-st.rc-fx)>.wf-t" not in css


def test_filter_reaches_the_note():
    rows = _rows([rc_issue(1, at="2026-12-01", since="2026-10-20", note="제품 담당 확인", title="새 버전 전달"),
                  plain(2, title="다른 일")])
    h = fv.render_list(rows, q="담당")
    assert 'data-key="issue-1"' in h and 'data-key="issue-2"' not in h
    assert 'data-title="새 버전 전달 제품 담당 확인"' in fv.filter_attrs(rows[0])
    # 거르는 동안은 접지 않는다
    pile = _pile()
    h = fv.render_list(pile, q="이슈")
    assert 'data-keep="wf-rc"' not in h and all(f'data-key="issue-{i}"' in h for i in range(1, 8))


# ── 재료 모으기(DB) ─────────────────────────────────────────────────────────

@pytest.fixture
def cold_sessions(monkeypatch):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


def _force(conn, iid, until, since, note=""):
    conn.execute("UPDATE issue SET archived_until=?, wait_since=?, wait_note=? WHERE id=?", (until, since, note, iid))
    conn.commit()


def test_collect_brings_due_rows_beyond_the_list_cap(conn, cold_sessions, monkeypatch):
    a, b = new_issue(conn, "돌아온 것"), new_issue(conn, "목록 안")
    _force(conn, a, "2026-12-01", "2026-10-20", "회신")
    orig = tracker.list_issues
    monkeypatch.setattr(tracker, "list_issues",
                        lambda c, **k: orig(c, **k) if k else [r for r in orig(c) if r["id"] != a])
    got = flow.collect(conn, now=NOW)
    assert a in {i["id"] for i in got["issues"]}
    got.pop("notes"), got.pop("stale")
    r = _by(flow.rows(**got), a)
    assert (r["bucket"], r["rc_only"]) == ("me", True)


def test_hidden_chain_member_stands_on_its_own(conn, cold_sessions):
    a, b = new_issue(conn, "앞 판"), new_issue(conn, "뒤 판")
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (a, b))
    conn.commit()
    got = flow.collect(conn, now=NOW)
    shown = {i["id"] for i in got["issues"]}
    assert b not in shown, "시험 전제 — 뒤 구성원은 사슬에 접힌다"
    _force(conn, b, "2026-12-01", "2026-10-20", "회신")
    got = flow.collect(conn, now=NOW)
    assert b in got["member_issues"]
    got.pop("notes"), got.pop("stale")
    r = _by(flow.rows(**got), b)
    assert (r["bucket"], r["rc_only"], r["status"]) == ("me", True, "챙길 차례 8일 지남 · 회신 · 50일째")


# ── 메뉴 수와 상태 표시줄 다섯 줄 ──────────────────────────────────────────

def test_menu_rows_follow_the_screen_order(conn, monkeypatch):
    rows = _rows([plain(9)], [_sess(9, "wait", "relaunch", wait_min=30)]) + _pile()
    for r in rows:
        r["free"], r["repo"] = False, ""            # 범위는 `collect` 의 `repo_of` 가 단다 — 재료를 건너뛰었으니 손으로
    monkeypatch.setattr(mc.flow, "collect", lambda c, **k: {"notes": "", "stale": ""})
    monkeypatch.setattr(mc.sessionlist, "list_state", lambda s: "ok")
    monkeypatch.setattr(mc.flow, "rows", lambda **k: rows)
    got = mc.issue_count(conn)
    assert got.n == 8 and [r["iid"] for r in got.rows] == [9, 1, 2, 3, 4]
