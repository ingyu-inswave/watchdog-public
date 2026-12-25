"""작업 흐름 행 모델(이슈 #1082, spec 1055 §3.3 A·§5.4 태스크 3). `flow.rows` 는 순수 함수라 재료를 손으로 심는다.

상태 견본마다 한 행 — 묶음, 다섯 조각, 네 호, 가운데 표식, 앞선 실패 수, 사슬 접기, 이슈 없는 세션, 최근 끝남 상한
(이슈 #1116 — 옛 「끝남(오늘)」 경계), 행 동작, 상태 글 앞머리."""
import datetime as dt

import pytest

import flow
import tracker

NOW = dt.datetime(2026, 10, 14, 15, 0, 0)
TODAY = "2026-10-14"


def _issue(iid, state="open", *, title=None, members=None, tags="", done_at=None, rep=None):
    r = {"id": iid, "title": title or f"이슈 {iid}", "state": state, "tags": tags, "done_at": done_at,
         "_rep_state": rep or state}
    if members is not None:
        r["_members"] = members
    return r


def _phases(**states):
    """큰 단계 여섯 — 지정 안 한 단계는 `u`. 칸(steps)은 없다(근거만 있는 단계)."""
    return {"phases": [{"name": n, "state": states.get(n, "u"), "steps": []} for n in tracker.STEPS]}


def _sess(iid, group, kind, *, steps=None, bg="aaaaaaaa11112222", wait_min=None, start="2026-10-14T09:00:00",
          status="", title="", ended=None, last_state="", job="", job_at="", detail="", last_at=""):
    live = group in ("wait", "work") and kind != "relaunch"
    if ended is None:
        ended = "cut" if kind == "relaunch" else ""
    return {"key": bg[:8], "bg": bg, "sid": "s", "iid": iid, "title": title, "n": 1, "gen": 1, "group": group,
            "kind": kind, "status": status, "cost": "$1.0", "run": "1시간", "bar": [], "start": start,
            "ended_at": "", "live": live, "wait_min": wait_min,
            "steps": steps if steps is not None else _phases(), "g": group,
            "ended": ended, "last_state": last_state, "job": job, "job_at": job_at, "detail": detail,
            "last_at": last_at, "flow_only": False}


def _ago_iso(**kw):
    return (NOW - dt.timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%S")


def _done_round(iid, bg="d0ne0000", **kw):
    """정상 종료한 다음 회차 후보(세션 목록 판정 ended/next, 잡 state done)."""
    kw.setdefault("job_at", _ago_iso(hours=2))
    return _sess(iid, "ended", "next", bg=bg, ended="done", job="done", **kw)


def _stopped_round(iid, bg="5t0p0000", last_state="working", **kw):
    kw.setdefault("job_at", _ago_iso(days=4, hours=20))
    return _sess(iid, "ended", "stopped", bg=bg, ended="stopped", job="stopped", last_state=last_state, **kw)


def _turn_done(iid, bg="7d0e0000", **kw):
    """턴이 끝나 조용히 기다리는 산 세션(세션 목록 판정 work/quiet, 잡 state done) — R2."""
    kw.setdefault("job_at", _ago_iso(hours=1))
    kw.setdefault("status", "조용함 1시간째")
    return _sess(iid, "work", "quiet", bg=bg, job="done", **kw)


def _req(rid, iid, state, *, branch="b", updated="2026-10-14T14:30:00"):
    return {"id": rid, "issue_id": iid, "repo": "", "branch": branch, "base": "develop", "state": state,
            "created": "2026-10-14T14:00:00", "updated": updated}


def _rows(issues, sess=(), merges=(), dcounts=None, **kw):
    return flow.rows(list(issues), list(sess), list(merges), dcounts or {}, today=TODAY, now=NOW, **kw)


def _one(*a, **kw):
    (r,) = _rows(*a, **kw)
    return r


def test_session_waiting_for_a_merge_is_not_my_turn():
    """막혀 쉬지만 머지가 되면 관제소가 깨우는 세션(이슈 #20142) — 진행 중이고 무엇을 기다리는지 말한다. 내 일이 따로 있으면 내 차례다."""
    issue = {"id": 9, "title": "t", "state": "doing", "tags": "wait:merge"}
    s = _sess(9, "work", "merge", status="#20132 머지 기다림 14분째")
    r = _one([issue], [s])
    assert (r["bucket"], r["now"]) == ("run", "run") and r["status"].endswith("#20132 머지 기다림 14분")
    assert _one([issue], [s], [_req(1, 9, "waiting")])["bucket"] == "me"


def _st(cells):
    return [c["state"] for c in cells]


# ── 묶음 ────────────────────────────────────────────────────────────────────

def test_buckets_order_and_membership():
    issues = [_issue(1), _issue(2), _issue(3), _issue(4, "done", done_at=TODAY + "T10:00:00"), _issue(5)]
    sess = [_sess(1, "work", "working", steps=_phases(설계="c")),
            _sess(2, "wait", "decision", steps=_phases(설계="w"), bg="bbbbbbbb")]
    got = _rows(issues, sess)
    # 최근 끝남은 진행 중 다음, 대기 위다(이슈 #1116, spec 1113 §4.4)
    assert [(r["iid"], r["bucket"]) for r in got] == [(2, "me"), (1, "run"), (4, "done"), (3, "wait"), (5, "wait")]
    assert [b for b, _n, _m in flow.BUCKETS] == ["me", "run", "lim", "resv", "done", "wait"]
    assert dict((b, n) for b, n, _m in flow.BUCKETS)["done"] == "최근 끝남"


@pytest.mark.parametrize("state,bucket,act", [
    ("waiting", "me", "approve"), ("failed", "me", "retry"),
    ("approved", "run", "log"), ("running", "run", "log"),
])
def test_merge_state_decides_bucket_and_action(state, bucket, act):
    r = _one([_issue(7, "done", done_at="2026-10-13T10:00:00")], merges=[_req(70, 7, state)])
    assert (r["bucket"], r["action"]["kind"], r["action"]["rid"]) == (bucket, act, 70)


def test_open_decision_without_session_is_my_turn_answer():
    r = _one([_issue(8)], dcounts={8: 2})
    assert r["bucket"] == "me" and r["action"]["kind"] == "answer" and r["center"] == "w"
    assert r["status"].startswith("대기 · ") and "결정 2건" in r["status"]


def test_working_session_beats_open_decision_from_old_round():
    r = _one([_issue(8)], [_sess(8, "work", "working", steps=_phases(구현="c"), status="일하는 중")], dcounts={8: 1})
    assert r["bucket"] == "run" and r["action"]["kind"] == "terminal" and r["action"]["label"] == "터미널"


def test_unknown_session_is_running_with_unknown_text():
    r = _one([_issue(9)], [_sess(9, "unknown", "registry", steps=_phases(계획="c"), status="상태 모름 — x")])
    assert r["bucket"] == "run" and r["status"] == "계획 · 상태 모름"


# ── 다섯 조각 ───────────────────────────────────────────────────────────────

def test_slices_skip_before_last_evidence_and_dotted_after():
    r = _one([_issue(1)], [_sess(1, "work", "working", steps=_phases(계획="d", 리뷰="c"))])
    assert _st(r["slices"]) == ["k", "d", "k", "c", "u"]
    assert [c["word"] for c in r["slices"]][:2] == ["건너뜀", "끝남"]
    assert r["status"].startswith("리뷰")


def test_slices_without_session_are_all_dotted():
    assert _st(_one([_issue(1)])["slices"]) == ["u"] * 5


def test_slices_fold_dotted_to_skipped_once_request_exists():
    # 접는 규칙 2 — 머지 요청이 생기면 남은 아직은 건너뜀
    r = _one([_issue(1)], [_sess(1, "ended", "done", steps=_phases(구현="d"))], [_req(10, 1, "approved")])
    assert _st(r["slices"]) == ["k", "k", "d", "k", "k"]


def test_relaunch_marks_wait_bar_cell_as_relaunch():
    # 근거만 있는 끝난 단계(칸 없음) — wait_bar 가 마지막 근거 단계의 마지막 칸을 「띄우기」로 세운다
    r = _one([_issue(1)], [_sess(1, "wait", "relaunch", steps=_phases(설계="d", 계획="d"), wait_min=20)])
    assert _st(r["slices"]) == ["d", "h", "u", "u", "u"]
    assert r["slices"][1]["word"] == "내 차례, 띄우기"
    assert r["action"]["kind"] == "relaunch" and r["action"]["label"] == "다시 띄우기"
    assert r["status"] == "계획 · 끊김 20분"                # 내 차례의 다시 띄우기는 끊긴 회차뿐이다(#1117)


def test_decision_wait_keeps_existing_w_cell():
    r = _one([_issue(1)], [_sess(1, "wait", "decision", steps=_phases(설계="d", 계획="w"), wait_min=5)])
    assert _st(r["slices"]) == ["d", "w", "u", "u", "u"]
    assert r["action"]["kind"] == "answer" and r["status"] == "계획 · 결정 답 기다림 5분"


def test_wait_without_any_evidence_draws_empty_slices():
    # 근거가 하나도 없는 내 차례 행 — 조각을 비우고 가운데 ! 만(wait_bar 와 같다)
    r = _one([_issue(1)], [_sess(1, "wait", "relaunch", wait_min=3)])
    assert _st(r["slices"]) == ["u"] * 5 and r["center"] == "w"


# ── 네 호와 가운데 표식 ─────────────────────────────────────────────────────

@pytest.mark.parametrize("state,arcs,center", [
    ("waiting", ["d", "w", "u", "u"], "w"),
    ("approved", ["d", "r", "u", "u"], ""),
    ("running", ["d", "d", "c", "u"], ""),
    ("merged", ["d", "d", "d", "ok"], "ok"),
    ("failed", ["d", "d", "f", "u"], "f"),
    ("canceled", ["d", "x", "u", "u"], ""),
])
def test_four_arcs_and_center(state, arcs, center):
    r = _one([_issue(3, "done", done_at=TODAY + "T12:00:00")], merges=[_req(30, 3, state)])
    assert _st(r["arcs"]) == arcs and r["center"] == center


def test_arc_words():
    r = _one([_issue(3)], merges=[_req(30, 3, "waiting")])
    assert [c["word"] for c in r["arcs"]] == ["끝남", "승인 대기", "아직", "아직"]
    r = _one([_issue(3)], merges=[_req(30, 3, "approved")])
    assert r["arcs"][1]["word"] == "자동 차례" and r["status"] == "등록 · 자동 차례"


def test_no_request_open_issue_waits_before_request():
    r = _one([_issue(3)])
    assert _st(r["arcs"]) == ["q", "u", "u", "u"] and r["arcs"][0]["word"] == "머지 요청 전"


def test_closed_without_request_has_no_merge_axis():
    r = _one([_issue(3, "done", done_at=TODAY + "T08:00:00")])
    assert r["arcs"] is None and r["arcs_none"] == flow.NO_MERGE_CLOSED and r["center"] == ""


# ── 앞선 실패 수(접는 규칙 1)·해소(규칙 3) ──────────────────────────────────

def test_prior_failures_counted_on_latest_merged_and_resolved():
    # #1024 꼴 — 793, 795 가 선병합 충돌로 실패한 뒤 796 이 머지됐다
    reqs = [_req(793, 4, "failed"), _req(795, 4, "failed"), _req(796, 4, "merged")]
    r = _one([_issue(4, "done", done_at=TODAY + "T14:39:00")], merges=reqs)
    assert r["prior_fails"] == 2 and r["req_n"] == 3 and r["req"]["id"] == 796
    assert r["bucket"] == "done" and r["fail_rid"] is None and r["center"] == "ok"
    # 상태 글은 정렬과 같은 닫힌 시각(14:39)이다 — 머지 나이(요청 갱신 14:30, 「머지됨 30분 전」)가 아니다(#1116)
    assert r["status"] == "닫힘 · 21분 전"


def test_unresolved_failure_on_other_branch_stays_my_turn():
    reqs = [_req(80, 4, "failed", branch="a"), _req(81, 4, "canceled", branch="b")]
    r = _one([_issue(4)], merges=reqs)
    assert r["bucket"] == "me" and r["action"]["kind"] == "retry" and r["action"]["rid"] == 80
    assert r["prior_fails"] == 1 and r["status"] == "진행 · 실패한 요청 #80"


def test_latest_failure_is_retry_with_cross_center():
    r = _one([_issue(4)], merges=[_req(90, 4, "failed")])
    assert r["center"] == "f" and r["status"] == "진행 · 실패" and r["fail_rid"] == 90


# ── 사슬 접기 ───────────────────────────────────────────────────────────────

def test_chain_members_fold_sessions_requests_and_decisions_into_rep():
    members = [{"id": 10, "state": "done", "done_at": "2026-10-10T10:00:00"},
               {"id": 11, "state": "open", "done_at": None}]
    rep = _issue(11, members=members)
    rep["_root_id"] = 10
    sess = [_sess(10, "ended", "done", steps=_phases(설계="d"), bg="cccccccc", start="2026-10-10T09:00:00"),
            _sess(11, "work", "working", steps=_phases(구현="c"), bg="dddddddd", start="2026-10-14T09:00:00")]
    got = _rows([rep], sess, [_req(5, 10, "merged")], {10: 1})
    assert len(got) == 1
    r = got[0]
    assert r["key"] == "issue-11" and r["root_id"] == 10 and r["session"]["bg"] == "dddddddd"
    assert r["req_n"] == 1 and r["decisions"] == 1 and r["bucket"] == "run"


def test_sessions_of_unlisted_issues_are_dropped():
    got = _rows([_issue(1)], [_sess(99, "work", "working")])     # 목록 밖(보관 등) 이슈의 세션은 서지 않는다
    assert [r["iid"] for r in got] == [1] and got[0]["session"] is None


def test_blockers_from_own_chain_are_not_waits():
    members = [{"id": 1, "state": "open", "done_at": None}, {"id": 2, "state": "open", "done_at": None}]
    r = _one([_issue(1, members=members)], blockers={1: [2], 2: [77]})
    assert r["status"] == "대기 · 선행 #77 기다림"


# ── 이슈 없는 산 세션 ───────────────────────────────────────────────────────

def test_issueless_live_session_row():
    s = _sess(None, "work", "sub", bg="eeeeeeee99998888", title="merge-push-gate-latency",
              status="하위 작업 기다림 3분째 · 남은 8")
    r = _one([], [s])
    assert r["key"] == "bg-eeeeeeee" and r["free"] and r["iid"] is None
    assert _st(r["slices"]) == ["g"] * 5 and r["arcs"] is None and r["arcs_none"] == flow.NO_MERGE_FREE
    assert r["bucket"] == "run" and r["action"]["kind"] == "terminal" and r["action"]["bg"] == s["bg"]
    assert r["status"] == "단계 모름 · 하위 작업 3분 · 남은 8"


def test_issueless_waiting_session_is_my_turn_sorted_by_wait():
    s = _sess(None, "wait", "perm", bg="ffffffff", wait_min=4)
    got = _rows([_issue(1)], [s, _sess(1, "wait", "decision", steps=_phases(설계="w"), wait_min=1)])
    assert [r["key"] for r in got] == ["bg-ffffffff", "issue-1"]          # 오래 기다린 것 먼저
    assert got[0]["center"] == "w" and got[0]["status"] == "단계 모름 · 권한 요청 4분"


def test_issueless_working_session_sorts_after_issue_rows():
    got = _rows([_issue(1)], [_sess(None, "work", "working", bg="ffffffff"),
                              _sess(1, "work", "working", bg="11111111")])
    assert [r["key"] for r in got] == ["issue-1", "bg-ffffffff"]


# ── 최근 끝남(이슈 #1116 — 옛 「끝남(오늘)」 경계) ───────────────────────────

@pytest.mark.parametrize("done_at", ["2026-10-13T23:59:59", "2026-10-14T00:00:00", "2026-09-01T10:00:00"])
def test_recent_done_is_not_cut_by_day(done_at):
    # 옛 「끝남(오늘)」은 어제 닫힌 것을 버려 아침마다 구획이 비었다 — 이제 날짜로 자르지 않는다
    got = _rows([_issue(5, "done", done_at=done_at)])
    assert len(got) == 1 and got[0]["bucket"] == "done" and got[0]["closed_more"] == 0


def test_recent_done_keeps_latest_cap_and_counts_the_rest():
    issues = [_issue(i, "done", done_at=f"2026-10-{i:02d}T10:00:00") for i in range(1, 9)]
    got = _rows(issues + [_issue(20)])
    done = [r for r in got if r["bucket"] == "done"]
    assert [r["iid"] for r in done] == [8, 7, 6, 5, 4] and len(done) == flow.DONE_CAP
    assert {r["closed_more"] for r in done} == {3}
    assert [r["iid"] for r in got if r["bucket"] == "wait"] == [20]        # 상한은 최근 끝남에만 건다


def test_recent_done_cap_counts_session_opened_rows_apart():
    # 이슈 #20259 판 C 리뷰 — 세션이 연 끝남(접힌 구획에 선다) 다섯이 늦게 닫혔어도 사람이 닫은 끝남이 잘리지 않는다
    autos = [dict(_issue(i, "done", done_at=f"2026-10-{i:02d}T10:00:00"), _auto=True) for i in range(11, 18)]
    mine = [_issue(i, "done", done_at=f"2026-10-0{i}T10:00:00") for i in range(1, 4)]
    got = [r for r in _rows(autos + mine) if r["bucket"] == "done"]
    assert [r["iid"] for r in got if not r["auto"]] == [3, 2, 1]
    assert [r["iid"] for r in got if r["auto"]] == [17, 16, 15, 14, 13]
    assert {r["closed_more"] for r in got if r["auto"]} == {2} and {r["closed_more"] for r in got if not r["auto"]} == {0}


def test_recent_done_status_uses_the_close_time_it_sorts_by():
    got = _rows([_issue(1, "done", done_at=TODAY + "T14:23:00"), _issue(2, "done", done_at="2026-10-12T15:00:00")],
                merges=[_req(7, 2, "merged", updated=TODAY + "T14:50:00")])
    assert [(r["iid"], r["status"]) for r in got] == [(1, "닫힘 · 37분 전"), (2, "닫힘 · 2일 전")]


def test_recent_done_uses_latest_chain_member_close():
    members = [{"id": 1, "state": "done", "done_at": "2026-10-01T10:00:00"},
               {"id": 2, "state": "done", "done_at": TODAY + "T09:00:00"}]
    r = _one([_issue(1, "done", members=members)])
    assert r["bucket"] == "done" and r["done_at"] == TODAY + "T09:00:00" and r["status"] == "닫힘 · 6시간 전"


def test_done_row_action_is_latest_report_else_open():
    i = _issue(5, "done", done_at=TODAY + "T09:00:00")
    assert _one([i], reports={5: 42})["action"] == {"kind": "report", "label": "리포트", "iid": 5, "bg": "",
                                                     "rid": None, "report": 42, "report_iid": 5, "dec_iid": None,
                                                     "href": ""}
    r = _one([i])
    assert r["action"]["kind"] == "open" and r["status"] == "닫힘 · 6시간 전"


# ── 행 동작과 상태 글 ───────────────────────────────────────────────────────

# 질문 카드·물음·글 승인은 그 세션을 여는 자리로 간다(reply), 승인 화면 주소를 모르는 권한 요청도 그렇다(`test_perm_screens`), 멈춘 회차는 「다시 띄우기」(#1116)
@pytest.mark.parametrize("kind,act", [("decision", "answer"), ("card", "reply"), ("perm", "reply"),
                                      ("ask", "reply"), ("held", "reply"), ("relaunch", "relaunch"),
                                      ("blocked", "open")])
def test_my_turn_session_actions(kind, act):
    r = _one([_issue(1)], [_sess(1, "wait", kind, steps=_phases(구현="c"), wait_min=7)])
    assert r["bucket"] == "me" and r["action"]["kind"] == act and r["action"]["label"] == flow.ACTION_LABEL[act]


def test_wait_bucket_launch_and_hold_and_tag_text():
    assert _one([_issue(1)])["action"]["kind"] == "launch"
    assert _one([_issue(1)])["status"] == "대기"
    assert _one([_issue(1, "hold")])["status"] == "대기 · 보류"
    assert _one([_issue(1, tags="x,wait:push")])["status"] == "대기 · push 기다림"


def test_status_head_is_current_step_name():
    cases = [
        (_rows([_issue(1)], [_sess(1, "work", "working", steps=_phases(설계="d", 구현="c"), status="일하는 중")]),
         "구현"),
        (_rows([_issue(1)], merges=[_req(1, 1, "running")]), "진행"),
        (_rows([_issue(1)], merges=[_req(1, 1, "waiting")]), "등록"),
        (_rows([_issue(1)], [_sess(1, "work", "working", steps=_phases(머지="c"))]), "머지"),
    ]
    for got, head in cases:
        assert got[0]["step"] == head and got[0]["status"].split(" · ")[0] == head


def test_work_text_drops_still_suffix():
    r = _one([_issue(1)], [_sess(1, "work", "quiet", steps=_phases(구현="c"), status="조용함 1시간 5분째")])
    assert r["status"] == "구현 · 조용함 1시간 5분"


def test_old_cut_round_flag_for_list_fold():
    r = _one([_issue(1)], [_sess(1, "wait", "relaunch", steps=_phases(설계="d"), wait_min=1441)])
    assert r["old_relaunch"] is True


def test_my_turn_sort_answers_first_then_recent_cut_round():
    issues = [_issue(1), _issue(2), _issue(3)]
    sess = [_sess(1, "wait", "relaunch", wait_min=100, bg="11111111"),
            _sess(2, "wait", "decision", wait_min=5, bg="22222222"),
            _sess(3, "wait", "card", wait_min=50, bg="33333333")]
    assert [r["iid"] for r in _rows(issues, sess)] == [3, 2, 1]


# ── 재료 모으기(DB) ─────────────────────────────────────────────────────────

def test_collect_and_build_from_db(monkeypatch):
    import sessionlist as sl
    from helpers import new_issue
    conn = tracker.connect()
    try:
        root = new_issue(conn, "뿌리")
        child = new_issue(conn, "후속")
        conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (root, child))
        conn.execute("UPDATE issue SET state='done', done_at=? WHERE id=?", ("2026-10-01T10:00:00", root))
        conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated)"
                     " VALUES (?,?,?,?,?,?,?,?,?)",
                     (root, "edge", "b", "develop", "", "waiting", "", "2026-10-14T10:00:00", "2026-10-14T10:00:00"))
        conn.commit()
        monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
        got, notes, stale = flow.build(conn, now=NOW)
        mine = [r for r in got if r["iid"] in (root, child)]
        # 닫힌 뿌리는 처음 이슈이고 열린 후속이 일을 막는다 — 뿌리는 사슬 행 바로 위 「일 아직」 행(이슈 #20134 판단 45)이고 구성원도 제 행만 센다
        # (이슈 #20657). 뿌리의 머지 요청은 사슬 행이 진다
        wait, chain = mine
        assert chain["iid"] == child and chain["root_id"] == root and chain["member_ids"] == [child]
        assert chain["bucket"] == "me" and chain["action"]["kind"] == "approve"
        assert wait["iid"] == root and wait["work_wait"] and wait["bucket"] == "me" and wait["member_ids"] == [root]
        assert got.index(wait) + 1 == got.index(chain)
        assert (notes, stale) == ([], "")
    finally:
        conn.close()


def test_chain_index_matches_chain_root_id():
    from helpers import new_issue
    conn = tracker.connect()
    try:
        a, b, c = (new_issue(conn, t) for t in "abc")
        conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (a, b))
        conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (b, c))
        conn.commit()
        idx = tracker.chain_index(conn)
        for i in (a, b, c):
            assert idx[i][0] == tracker.chain_root_id(conn, i) == a
    finally:
        conn.close()


# ── 회차보다 앞선 요청(#1085·#1082 「완료 · 하위 작업 12분」) ─────────────────

def _req_at(rid, iid, state, created, *, branch="b"):
    r = _req(rid, iid, state, branch=branch)
    r["created"] = created
    return r


def test_request_older_than_latest_round_does_not_drive_merge_axis():
    # 사슬 앞 구성원이 머지된 뒤 새 회차가 일하는 중 — 머지 축은 「대기」(지금 일의 요청은 아직 없다)
    members = [{"id": 10, "state": "done", "done_at": "2026-10-13T18:00:00"},
               {"id": 11, "state": "open", "done_at": None}]
    rep = _issue(11, members=members)
    sess = [_sess(11, "work", "sub", steps=_phases(), status="하위 작업 기다림 12분째",
                  start="2026-10-14T13:00:00")]
    r = _one([rep], sess, [_req_at(5, 10, "merged", "2026-10-13T17:00:00")])
    assert _st(r["arcs"]) == ["q", "u", "u", "u"] and r["center"] == ""
    assert r["req"] is None and r["req_n"] == 1
    assert r["bucket"] == "run" and r["step"] != "완료" and not r["status"].startswith("완료")
    assert _st(r["slices"]) == ["u"] * 5                  # 요청이 없으니 아직을 건너뜀으로 접지 않는다


def test_request_made_during_latest_round_still_drives_merge_axis():
    sess = [_sess(1, "work", "working", steps=_phases(구현="d"), start="2026-10-14T09:00:00")]
    r = _one([_issue(1)], sess, [_req_at(7, 1, "running", "2026-10-14T09:00:00")])
    assert _st(r["arcs"]) == ["d", "d", "c", "u"] and r["step"] == "진행" and r["req"]["id"] == 7


def test_stale_request_rule_keeps_unresolved_failure_visible():
    # 앞선 실패는 해소 전까지 내 차례 — 새 회차가 시작했다고 실패를 숨기지 않는다
    sess = [_sess(1, "ended", "done", steps=_phases(구현="d"), start="2026-10-14T13:00:00")]
    r = _one([_issue(1)], sess, [_req_at(7, 1, "failed", "2026-10-14T10:00:00")])
    assert _st(r["arcs"]) == ["q", "u", "u", "u"]
    assert r["bucket"] == "me" and r["action"]["kind"] == "retry" and r["fail_rid"] == 7


def test_closed_row_keeps_its_merge_history_even_after_a_later_round():
    sess = [_sess(1, "ended", "done", steps=_phases(리포트="d"), start="2026-10-14T13:00:00")]
    r = _one([_issue(1, "done", done_at=TODAY + "T14:00:00")], sess,
             [_req_at(7, 1, "merged", "2026-10-14T10:00:00")])
    assert _st(r["arcs"]) == ["d", "d", "d", "ok"] and r["bucket"] == "done"


# ── 「오래 끊긴 회차」 접이에는 다시 띄우기만(이슈 #1117 — 옛 「오래 멈춘 회차」) ───────────────

@pytest.mark.parametrize("extra,act", [
    ({"merges": [_req(9, 1, "waiting")]}, "approve"),
    ({"merges": [_req(9, 1, "failed")]}, "retry"),
    ({"dcounts": {1: 1}}, "answer"),
])
def test_old_cut_round_with_human_work_is_not_folded_and_acts_on_that_work(extra, act):
    sess = [_sess(1, "wait", "relaunch", steps=_phases(설계="d"), wait_min=5000, start="2026-10-10T09:00:00")]
    merges = [dict(m, created="2026-10-14T10:00:00") for m in extra.get("merges", [])]
    r = _one([_issue(1)], sess, merges, extra.get("dcounts"))
    assert r["bucket"] == "me" and r["old_relaunch"] is False
    assert r["action"]["kind"] == act


def test_old_cut_round_alone_is_folded():
    sess = [_sess(1, "wait", "relaunch", steps=_phases(설계="d"), wait_min=5000)]
    r = _one([_issue(1)], sess)
    assert r["old_relaunch"] is True and r["action"]["kind"] == "relaunch"


def test_collect_does_not_wait_for_a_cold_session_list(monkeypatch):
    """세션 목록 캐시가 아예 없으면(첫 기동) `flow.collect` 는 조립을 기다리지 않는다 — 빈 세션 행과 「모으는 중」
    알림(`data-pending`, flow.js 가 5초 뒤 다시 받는다)으로 그리고 조립은 백그라운드에 건다(태스크 10 실측: 맨
    `/issues` 첫 요청 4.7초)."""
    import cache
    import sessionlist as sl
    kicked = []
    monkeypatch.setattr(cache, "_refresh_async", lambda name, fetch: kicked.append(name))
    monkeypatch.setattr(sl, "list_rows_with_hidden",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("동기 조립을 불렀다")))
    conn = tracker.connect()
    try:
        got = flow.collect(conn)
        assert got["sess_rows"] == [] and got["stale"] == sl.PENDING and "data-pending" in sl.PENDING
        assert kicked == ["sl-list-0"]
        # 세션 목록 화면은 그대로 기다린다(그 화면은 세션 행이 본문 전부다)
        with pytest.raises(AssertionError):
            sl._assembled(False, None)
    finally:
        conn.close()


def test_flow_js_chases_a_pending_list():
    import ui
    js = ui.FLOW_JS
    assert "[data-pending]" in js and "chased >= 6" in js and "5000" in js
    # 표식이 새로 올 때마다 재조회 여섯 번을 다시 센다(이슈 #20314) — 안 세면 여섯 번째 쓰기부터 재조회가 안 돈다
    assert "node.querySelector('[data-pending]')) chased = 0" in js


def _seed_list_cache(sl, rows):
    import cache
    for n in sl.LIST_NAMES:
        cache.save(n, rows)


def test_state_drop_keeps_old_sessions_for_the_flow(monkeypatch):
    """상태 바꾸기가 비운 뒤(`drop_list_cache(keep=True)`, 이슈 #20314) 기다리지 않는 자리는 빈 행과 「모으는 중」 대신 비우기 전
    목록과 숨은 재조회 표식(`KEPT`)을 받는다 — 값은 있으니 `list_state` 는 ok 다. 다시 모으기는 그대로 걸린다."""
    import cache
    import sessionlist as sl
    kicked = []
    monkeypatch.setattr(cache, "_refresh_async", lambda name, fetch, lag=0.0: kicked.append(name))
    monkeypatch.setattr(sl, "_KEPT", {})
    old = [["행"], ["알림"], 3]
    _seed_list_cache(sl, old)
    sl.drop_list_cache(keep=True)
    assert cache.load("sl-list-0", ttl=float("inf")) is None             # 캐시는 그대로 비운다(종전 의미)
    got, note = sl._assembled_base(False, None, wait=False)
    assert got == old and note == sl.KEPT and kicked == ["sl-list-0"]
    assert sl.list_state(note) == "ok" and "data-pending hidden" in note and "alert" not in note
    assert sl._assembled_base(True, None, wait=False) == (old, sl.KEPT)   # 14일 목록(거르기 전체 수)도
    # 그새 또 비웠다(파일 없음) — 앞서 쥔 값을 그대로 둔다
    sl.drop_list_cache(keep=True)
    assert sl._assembled_base(False, None, wait=False) == (old, sl.KEPT)


def test_other_drops_and_refills_let_go_of_the_kept_list(monkeypatch):
    """keep 없는 비우기(결정 답 등)는 쥔 목록을 버린다 — 옛 「결정 대기」를 되살리지 않게(#20004 설계 2.4). 다시 모였으면 쥔 목록은
    버리고 모은 값을 낸다. `KEEP_S` 가 지나도 버린다. 세션 목록 화면(`wait=True`)은 쥔 목록을 보지 않는다."""
    import cache
    import sessionlist as sl
    monkeypatch.setattr(cache, "_refresh_async", lambda name, fetch, lag=0.0: None)
    monkeypatch.setattr(sl, "_KEPT", {})
    old, new = [["옛"], [], 0], [["새"], [], 0]
    _seed_list_cache(sl, old)
    sl.drop_list_cache(keep=True)
    sl.drop_list_cache()
    assert sl._assembled_base(False, None, wait=False) == (([], [], 0), sl.PENDING)
    _seed_list_cache(sl, old)
    sl.drop_list_cache(keep=True)
    _seed_list_cache(sl, new)                                              # 다시 모았다
    got, note = sl._assembled_base(False, None, wait=False)
    assert got == new and note != sl.KEPT and "sl-list-0" not in sl._KEPT
    cache.invalidate(*sl.LIST_NAMES)
    assert sl._assembled_base(False, None, wait=False)[1] == sl.PENDING    # 모은 뒤 쥔 값은 남지 않는다
    _seed_list_cache(sl, old)
    sl.drop_list_cache(keep=True)
    t0 = __import__("time").monotonic()
    monkeypatch.setattr(sl.time, "monotonic", lambda: t0 + sl.KEEP_S + 1)
    assert sl._assembled_base(False, None, wait=False)[1] == sl.PENDING
    _seed_list_cache(sl, old)
    sl.drop_list_cache(keep=True)
    monkeypatch.setattr(sl, "_list_fetch", lambda more, now=None: lambda: new)
    assert sl._assembled_base(False, None, wait=True)[0] == new            # 세션 목록 화면은 기다려 새로 모은다


def test_kept_list_draws_no_alert_in_the_work_tab(monkeypatch):
    """쥔 옛 목록을 낸 작업 탭 조각 — 받는 중 알림 없이 숨은 표식만 실린다(이슈 #20314)."""
    import flow_view as fv
    import sessionlist as sl
    h = fv.render_list([], token="t", notes=sl.KEPT, now=dt.datetime(2026, 12, 11, 10, 0))
    assert "<div data-pending hidden></div>" in h and "세션 상태를 받는 중" not in h


# ── 리뷰 반영(#1082) — 회차 앞 진행 중 요청, 뒤가 진행 중인 실패, 답할 구성원, 끝남 정렬 ─────────

def test_in_flight_request_of_earlier_member_survives_the_round_filter():
    # 앞 구성원 A 의 승인 대기 요청은 뒤 구성원 B 의 회차가 시작했어도 사람 몫이다 — 「승인」이 사라지면 안 된다
    members = [{"id": 10, "state": "done", "done_at": "2026-10-13T18:00:00"},
               {"id": 11, "state": "open", "done_at": None}]
    rep = _issue(11, members=members)
    sess = [_sess(11, "work", "working", steps=_phases(설계="c"), start="2026-10-14T13:00:00")]
    r = _one([rep], sess, [_req_at(5, 10, "waiting", "2026-10-13T17:00:00")])
    assert r["bucket"] == "me" and r["action"]["kind"] == "approve" and r["action"]["rid"] == 5
    assert r["req"]["id"] == 5 and _st(r["arcs"]) == ["d", "w", "u", "u"]


def test_failure_followed_by_running_request_on_same_branch_is_not_retry():
    # 793 실패 뒤 같은 브랜치 796 이 도는 중 — 재시도를 내면 같은 브랜치 요청이 하나 더 선다
    reqs = [_req(793, 4, "failed"), _req(796, 4, "running")]
    r = _one([_issue(4)], merges=reqs)
    assert r["bucket"] == "run" and r["action"]["kind"] == "log" and r["action"]["rid"] == 796
    assert r["prior_fails"] == 1 and r["fail_rid"] is None


def test_failure_followed_by_another_failure_retries_the_later_one():
    reqs = [_req(793, 4, "failed"), _req(796, 4, "failed")]
    r = _one([_issue(4)], merges=reqs)
    assert r["bucket"] == "me" and r["action"]["kind"] == "retry" and r["action"]["rid"] == 796
    assert r["prior_fails"] == 1 and r["fail_rid"] == 796


def test_answer_action_carries_the_member_that_owns_the_open_decision():
    members = [{"id": 10, "state": "done", "done_at": "2026-10-13T18:00:00"},
               {"id": 11, "state": "open", "done_at": None}]
    r = _one([_issue(11, members=members)], dcounts={10: 1})
    assert r["action"]["kind"] == "answer" and r["action"]["dec_iid"] == 10


def test_done_bucket_sorts_by_latest_member_close_not_request_update():
    a = _issue(1, "done", done_at=TODAY + "T09:00:00")
    b = _issue(2, "done", done_at=TODAY + "T12:00:00")
    # 일찍 닫힌 1 의 요청이 늦게 갱신됐다 — 정렬은 닫힌 시각(늦게 닫힌 2 가 먼저)
    got = _rows([a, b], merges=[_req(7, 1, "merged", updated=TODAY + "T14:00:00"),
                                _req(8, 2, "merged", updated=TODAY + "T11:00:00")])
    assert [r["iid"] for r in got] == [2, 1]


def test_cold_list_says_collection_failed_after_repeated_background_failures(monkeypatch, tmp_path):
    import cache
    import sessionlist as sl
    monkeypatch.setattr(cache, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(cache, "_FAILS", {})

    def boom():
        raise RuntimeError("조립 실패")
    for _ in range(2):
        cache._refresh_async("k-boom", boom)
        for t in __import__("threading").enumerate():
            if t.name == "cache-swr-k-boom":
                t.join(5)
    assert cache.fail_info("k-boom") == (2, "조립 실패")
    monkeypatch.setattr(cache, "_refresh_async", lambda name, fetch: None)
    monkeypatch.setattr(cache, "_FAILS", {"sl-list-0": (2, "조립 실패")})
    (_rows_, stale) = sl._assembled(False, None, wait=False)
    assert stale != sl.PENDING and "data-pending" not in stale and "모으지 못했다" in stale and "조립 실패" in stale
    monkeypatch.setattr(cache, "_FAILS", {"sl-list-0": (1, "조립 실패")})
    assert sl._assembled(False, None, wait=False)[1] == sl.PENDING     # 한 번 실패는 아직 모으는 중


# ── 이슈 #1117 — 끝난 모양으로 구획을 다시 가른다(spec 1113 §4.1 「구획 규칙」, §4.4 두 층) ──────────────

def test_normal_done_round_goes_to_recent_done_upper_layer():
    r = _one([_issue(1)], [_done_round(1, detail="판 2 머지 등록")])
    assert (r["bucket"], r["layer"]) == ("done", "round")
    assert r["status"] == "회차 끝 · 2시간 전 · 판 2 머지 등록"
    assert r["action"]["kind"] == "open" and r["hot"] is False and r["center"] == ""
    assert _one([_issue(1)], [_done_round(1)], reports={1: 9})["action"]["kind"] == "report"
    assert r["next_bg"] == "d0ne0000"                      # ⋯ 메뉴 「다음 회차 띄우기」의 회차


def test_normal_done_round_six_days_ago_still_stands_in_upper_layer():
    """6일 전 정상 종료한 열린 이슈 회차 — 세션 목록 3일 창 예외(f1)로 실린 행이 위층에 선다."""
    r = _one([_issue(1)], [_done_round(1, job_at=_ago_iso(days=6, hours=18))])
    assert (r["bucket"], r["layer"]) == ("done", "round") and r["status"].startswith("회차 끝 · 6일 18시간 전")


@pytest.mark.parametrize("age,bucket", [(dict(days=7, minutes=-1), "done"), (dict(days=7), "done"),
                                        (dict(days=7, minutes=1), "wait")])
def test_round_end_window_is_seven_times_twenty_four_hours_from_job_update(age, bucket):
    r = _one([_issue(1)], [_done_round(1, job_at=_ago_iso(**age))])
    assert r["bucket"] == bucket


def test_normal_done_round_older_than_seven_days_waits():
    r = _one([_issue(1)], [_done_round(1, job_at=_ago_iso(days=8, hours=3), steps=_phases(구현="d"))])
    assert r["bucket"] == "wait" and r["status"] == "구현 · 회차 끝 8일"
    assert r["action"]["kind"] == "launch" and r["next_bg"] == "d0ne0000"


def test_many_closed_chains_do_not_push_round_end_rows_out():
    closed = [_issue(i, "done", done_at=_ago_iso(minutes=i)) for i in range(10, 18)]
    opens = [_issue(1), _issue(2)]
    got = _rows(opens + closed, [_done_round(1, bg="d0ne0001", job_at=_ago_iso(days=3)),
                                 _done_round(2, bg="d0ne0002", job_at=_ago_iso(hours=1))])
    done = [r for r in got if r["bucket"] == "done"]
    # 위층(회차 끝)은 늦게 끝난 순으로 모두, 아래층(닫힘)은 늦게 닫힌 5개 — 위층이 먼저다
    assert [(r["iid"], r["layer"]) for r in done] == [(2, "round"), (1, "round")] + \
        [(i, "closed") for i in (10, 11, 12, 13, 14)]
    assert {r["closed_more"] for r in done if r["layer"] == "closed"} == {3}
    assert not [r for r in got if r["bucket"] == "wait"]


def test_stopped_round_waiting_on_a_question_is_my_turn():
    r = _one([_issue(1)], [_stopped_round(1, last_state="blocked", steps=_phases(계획="d"))])
    assert r["bucket"] == "me" and r["status"] == "계획 · 물음 · 세움 4일"
    assert r["action"]["kind"] == "reply" and r["action"]["label"] == "답하기" and r["center"] == "w"


def test_stopped_round_waits_with_launch():
    r = _one([_issue(1)], [_stopped_round(1, steps=_phases(설계="d"))])
    assert r["bucket"] == "wait" and r["status"] == "설계 · 세움 4일"
    assert r["action"]["kind"] == "launch" and r["next_bg"] is None
    young = _one([_issue(1)], [_stopped_round(1, job_at=_ago_iso(hours=3, minutes=5))])
    assert young["status"].endswith("세움 3시간 5분")


@pytest.mark.parametrize("srow", [_done_round(1), _stopped_round(1), _sess(1, "wait", "relaunch", wait_min=30)])
@pytest.mark.parametrize("state", ["approved", "running"])
def test_approved_or_running_merge_beats_an_ended_round(srow, state):
    """승인됐거나 도는 머지는 끝난 회차 위에서도 진행 중이다 — 옛 판정은 멈춘 회차가 이겨 「띄우기」를 냈다."""
    r = _one([_issue(1)], [srow], [_req(5, 1, state, updated=_ago_iso(minutes=5))])
    assert r["bucket"] == "run" and r["action"]["kind"] == "log"


def test_waiting_merge_and_open_decision_still_win_over_an_ended_round():
    assert _one([_issue(1)], [_done_round(1)], [_req(5, 1, "waiting")])["action"]["kind"] == "approve"
    assert _one([_issue(1)], [_done_round(1)], dcounts={1: 1})["action"]["kind"] == "answer"
    assert _one([_issue(1)], [_stopped_round(1)], [_req(5, 1, "failed")])["action"]["kind"] == "retry"


def test_live_session_whose_turn_ended_is_running():
    """턴이 끝난 산 세션은 진행 중이다 — 세션이 살아 있으면 끝난 일이 아니다(이슈 #2417 판단 7, 옛 #1117 은 위층)."""
    r = _one([_issue(1)], [_turn_done(1, detail="다음 지시 기다림")])
    assert (r["bucket"], r["layer"]) == ("run", "")
    assert r["status"].endswith("조용함 1시간") and r["verdict"] == ""
    assert r["action"]["kind"] == "terminal" and r["next_bg"] is None    # 산 세션이라 다음 회차를 띄울 수 없다


def test_quiet_live_session_still_working_stays_running():
    r = _one([_issue(1)], [_sess(1, "work", "quiet", job="working", status="조용함 20분째")])
    assert r["bucket"] == "run" and r["action"]["kind"] == "terminal"


def test_turn_ended_live_session_of_a_closed_issue_is_running():
    # 닫힌 이슈도 같다(계획 「설계와 어긋난 사실」 9 — controller 승인). 되돌리려면 run 조건에 `not closed`
    r = _one([_issue(1, "done", done_at=_ago_iso(minutes=10))], [_turn_done(1)])
    assert (r["bucket"], r["layer"]) == ("run", "") and r["action"]["kind"] == "terminal"


def test_turn_ended_live_session_older_than_seven_days_is_running_with_terminal():
    r = _one([_issue(1)], [_turn_done(1, job_at=_ago_iso(days=9))])
    assert r["bucket"] == "run" and r["action"]["kind"] == "terminal"


def test_issueless_rows_keep_todays_rule():
    """이슈 없는 bg 행은 이 규칙 밖이다 — 세션 목록이 일하는 중이라 하면 진행 중, 물음이면 내 차례다. 마친 세션은 세션 목록의
    `rest` 판정이 정한다(tests/test_free_session_stop.py)."""
    got = _rows([], [_turn_done(None, bg="ffff0001"), _sess(None, "wait", "ask", bg="ffff0002", wait_min=3)])
    assert {r["key"]: r["bucket"] for r in got} == {"bg-ffff0001": "run", "bg-ffff0002": "me"}


def test_cut_round_is_my_turn_relaunch():
    r = _one([_issue(1)], [_sess(1, "wait", "relaunch", wait_min=30)])
    assert r["bucket"] == "me" and r["action"]["kind"] == "relaunch" and r["next_bg"] is None


# ── 리뷰 반영(#1117) — 나이 모름, 산 세션의 회차 끝 시각, 진행 중으로 간 끊긴 회차의 칸 ─────────────────

# 끝난 시각을 모르면 7일 창 안인지 모른다 — 위층에 못 서고 대기로 간다. 나이 자리는 비우되 빈칸을 남기지 않는다
@pytest.mark.parametrize("srow,want", [
    (_done_round(1, job_at="", detail="판 끝"), "대기 · 회차 끝"),
    (_done_round(1, job_at=""), "대기 · 회차 끝"),
    (_stopped_round(1, job_at=""), "세움"),
    (_stopped_round(1, job_at="", last_state="blocked"), "물음 · 세움"),
])
def test_unknown_end_time_drops_the_age_cleanly(srow, want):
    r = _one([_issue(1)], [srow])
    assert r["status"].endswith(want) and not r["status"].endswith(" ") and "  " not in r["status"]


def test_live_turn_end_last_at_uses_the_timeline_time_of_the_quiet_judgement():
    """산 세션의 마지막 움직임 시각은 조용함 판정과 같은 타임라인 마지막 줄 시각이다 — 잡 updatedAt 은 타임라인 없이도
    간다. 턴이 끝난 산 세션은 나이와 상관없이 진행 중이다(이슈 #2417 판단 7)."""
    r = _one([_issue(1)], [_turn_done(1, job_at=_ago_iso(minutes=5), last_at=_ago_iso(hours=3))])
    assert r["bucket"] == "run" and r["last_at"] == _ago_iso(hours=3)
    old = _one([_issue(1)], [_turn_done(1, job_at=_ago_iso(minutes=5), last_at=_ago_iso(days=8))])
    assert old["bucket"] == "run"


def test_cut_round_moved_to_running_by_a_merge_draws_no_my_turn_cell():
    sess = [_sess(1, "wait", "relaunch", steps=_phases(설계="d", 계획="d"), wait_min=30)]
    r = _one([_issue(1)], sess, [_req(5, 1, "running", updated=_ago_iso(minutes=5))])
    assert r["bucket"] == "run" and not {"h", "w"} & set(_st(r["slices"]))
    assert r["center"] != "w"


# ── 이슈 #2417 — 끝난 행 판정·7일 접이·사슬 접기 예외·후속 낱말(판단 7·12~17·30·33·34, 5.1 표) ──────────────

def _fact(iid, state="open", *, sess_n=0, tags="", end_kind="", rep_n=0, sid8="", mine="", title=None):
    return {"title": title or f"이슈 {iid}", "state": state, "tags": tags, "end_kind": end_kind, "done_at": "",
            "archived_until": "", "sess_n": sess_n, "sid8": sid8, "mine": mine, "rep_n": rep_n,
            "rep_last": 90 + rep_n if rep_n else None, "rep_title": "리포트" if rep_n else "", "files_n": 0}


def _closed(iid, **kw):
    kw.setdefault("done_at", _ago_iso(hours=1))
    return _issue(iid, "done", **kw)


def _by(rows_, iid, exc=False):
    return next(r for r in rows_ if r["iid"] == iid and bool(r.get("exc")) == exc)


def _with_fups(issues, fups, facts, sess=(), **kw):
    """닫힌 #1 의 후속 재료로 행을 짓는다 — fups: [(id, via)], facts: {id: 사실}."""
    facts = {1: _fact(1, "done"), **facts}
    return _rows(issues, sess, followups={1: fups}, ffacts=facts, **kw)


def test_closed_row_with_unlaunched_followup_is_launch():
    got = _with_fups([_closed(1), _issue(2)], [(2, "부모 연결")], {2: _fact(2)})
    r = _by(got, 1)
    assert r["bucket"] == "done" and r["layer"] == "closed" and r["verdict"] == "launch"
    f = r["fups"][0]
    assert (f["id"], f["word"], f["tone"], f["give"], f["via"]) == (2, "대기 · 띄운 적 없음", "warn", "launch", "부모 연결")
    assert r["fu_open"] == 1 and r["fu_missing"] is False


def test_closed_row_with_running_followup_is_check():
    got = _with_fups([_closed(1), _issue(2, "doing")], [(2, "부모 연결")], {2: _fact(2, "doing", sess_n=1)},
                     sess=[_sess(2, "work", "working")])
    r = _by(got, 1)
    assert r["verdict"] == "check" and (r["fups"][0]["word"], r["fups"][0]["tone"]) == ("진행 중", "acc")


def test_closed_row_my_turn_followup_word_carries_the_reason():
    got = _with_fups([_closed(1), _issue(2, "doing")], [(2, "부모 연결")], {2: _fact(2, "doing", sess_n=1)},
                     sess=[_sess(2, "wait", "decision", wait_min=5)])
    f = _by(got, 1)["fups"][0]
    assert (f["word"], f["tone"], f["give"]) == ("내 차례 · 결정 답 기다림 5분", "warn", "check")
    assert _by(got, 1)["verdict"] == "check"


def test_closed_row_blocked_followup_is_check_with_reason():
    got = _with_fups([_closed(1), _issue(2)], [(2, "부모 연결")], {2: _fact(2)}, blockers={2: [9]})
    r = _by(got, 1)
    assert (r["fups"][0]["word"], r["fups"][0]["tone"]) == ("대기 · 선행 #9 기다림", "mute")
    assert r["verdict"] == "check"


def test_closed_row_hold_or_done_followups_end():
    got = _with_fups([_closed(1), _issue(2, "hold"), _closed(3)], [(2, "부모 연결"), (3, "[인계] 로그")],
                     {2: _fact(2, "hold"), 3: _fact(3, "done")})
    r = _by(got, 1)
    assert r["verdict"] == "end" and [f["word"] for f in r["fups"]] == ["보류", "닫힘"] and r["fu_open"] == 0


def test_followup_order_and_open_count():
    issues = [_closed(1), _closed(2), _issue(3), _issue(4, "doing"), _issue(5, "hold")]
    got = _with_fups(issues, [(2, "부모 연결"), (3, "부모 연결"), (4, "부모 연결"), (5, "[인계] 로그")],
                     {2: _fact(2, "done"), 3: _fact(3), 4: _fact(4, "doing", sess_n=1), 5: _fact(5, "hold")},
                     sess=[_sess(4, "work", "working")])
    r = _by(got, 1)
    assert [f["id"] for f in r["fups"]] == [3, 4, 5, 2] and r["fu_open"] == 2
    assert [f["k"] for f in r["fups"]] == ["wait_launch", "run", "hold", "done"]


def test_round_end_open_followup_word_is_round_end():
    got = _with_fups([_closed(1), _issue(2)], [(2, "부모 연결")], {2: _fact(2, sess_n=1)}, sess=[_done_round(2)])
    f = _by(got, 1)["fups"][0]
    assert (f["word"], f["tone"], f["give"], f["k"]) == ("회차 끝", "warn", "launch", "round")


def test_handoff_close_without_followups_marks_missing():
    r = _one([_closed(1)], ffacts={1: _fact(1, "done", end_kind="인계")})
    assert r["verdict"] == "end" and r["fu_missing"] is True and r["fups"] == []
    r = _one([_closed(1)], ffacts={1: _fact(1, "done", end_kind="완료")})
    assert r["fu_missing"] is False


def test_round_end_without_live_session_is_launch():
    r = _one([_issue(1)], [_done_round(1)])
    assert r["verdict"] == "launch" and r["layer"] == "round" and r["old"] is False


def test_old_launch_rows_fold_and_only_end_rows_are_capped():
    old = _closed(1, done_at=_ago_iso(days=8))
    young = _closed(3, done_at=_ago_iso(hours=2))
    ends = [_closed(i, done_at=_ago_iso(minutes=i)) for i in range(10, 17)]
    facts = {1: _fact(1, "done"), 2: _fact(2), 3: _fact(3, "done"), 4: _fact(4)}
    got = _rows([old, young, _issue(2), _issue(4)] + ends, followups={1: [(2, "부모 연결")], 3: [(4, "부모 연결")]},
                ffacts=facts)
    done = [r for r in got if r["bucket"] == "done"]
    assert [(r["iid"], r["verdict"], r["old"]) for r in done[:2]] == [(3, "launch", False), (1, "launch", True)]
    assert [r["iid"] for r in done[2:]] == [10, 11, 12, 13, 14]
    assert {r["closed_more"] for r in done[2:]} == {2}
    assert all(r["layer"] == "closed" for r in done)                    # #2415 의 layer 그대로


def test_exception_ids_pick_the_nearest_closed_ancestor():
    def m(i, st):
        return {"id": i, "state": st, "done_at": None}
    tree = {1: (None, ""), 2: (1, ""), 3: (2, "")}
    assert flow.exception_ids([m(1, "done"), m(2, "done"), m(3, "open")], tree, rep_id=3, today=TODAY) == [2]
    tree = {1: (None, ""), 2: (1, ""), 3: (1, "")}
    assert flow.exception_ids([m(1, "done"), m(2, "done"), m(3, "open")], tree, rep_id=3, today=TODAY) == [1]
    tree = {1: (None, "2099-01-01"), 2: (1, "")}
    assert flow.exception_ids([m(1, "done"), m(2, "doing")], tree, rep_id=2, today=TODAY) == []
    tree = {1: (None, ""), 2: (1, "2099-01-01")}                        # 보관 중인 열린 구성원은 예외를 낳지 않는다
    assert flow.exception_ids([m(1, "done"), m(2, "open")], tree, rep_id=2, today=TODAY) == []
    tree = {1: (None, ""), 2: (1, ""), 3: (2, "")}                       # 보류 구성원은 건너 올라간다
    assert flow.exception_ids([m(1, "done"), m(2, "hold"), m(3, "open")], tree, rep_id=3, today=TODAY) == [1]
    tree = {1: (2, ""), 2: (1, "")}                                      # 순환 parent 지도도 끝난다
    assert flow.exception_ids([m(1, "open"), m(2, "open")], tree, rep_id=1, today=TODAY) == []


def test_exception_row_stands_beside_the_open_chain_row():
    members = [{"id": 1, "state": "done", "done_at": _ago_iso(hours=3)}, {"id": 2, "state": "open", "done_at": None}]
    rep = _issue(2, members=members)
    rep["_root_id"] = 1
    got = _rows([rep], [_sess(1, "ended", "done", bg="cccccccc")], [_req(5, 1, "merged")],
                exceptions=[_closed(1, done_at=_ago_iso(hours=3))], followups={1: [(2, "부모 연결")]},
                ffacts={1: _fact(1, "done", rep_n=2, sid8="abcd1234"), 2: _fact(2)})
    chain, exc = _by(got, 2), _by(got, 1, exc=True)
    assert chain["bucket"] == "wait" and chain["req_n"] == 1 and chain["exc"] is False   # 사슬 행 판정은 그대로
    assert exc["bucket"] == "done" and exc["layer"] == "closed" and exc["key"] == "issue-1"
    assert exc["session"] is None and exc["req_n"] == 1 and exc["member_ids"] == [1]
    assert [f["id"] for f in exc["fups"]] == [2] and exc["verdict"] == "launch"
    assert (exc["rep_n"], exc["talk_href"]) == (2, "/issues/1/talk#s-abcd1234")


def test_exception_row_with_its_own_open_decision_is_dropped():
    """닫힌 구성원에 열린 결정이 남으면 예외 행은 내 차례가 된다 — 그 일은 사슬 행이 지므로 같은 결정을 두 번 세우지 않는다."""
    members = [{"id": 1, "state": "done", "done_at": _ago_iso(hours=3)}, {"id": 2, "state": "open", "done_at": None}]
    got = _rows([_issue(2, members=members)], dcounts={1: 1}, exceptions=[_closed(1)])
    assert [(r["iid"], r["bucket"]) for r in got] == [(2, "me")]


def test_followup_without_a_row_falls_back_to_db_facts():
    def word(fact):
        return _with_fups([_closed(1)], [(7, "[인계] 로그")], {7: fact})[0]["fups"][0]
    f = word(_fact(7, tags="wait:merge", sess_n=2))
    assert (f["word"], f["tone"], f["give"]) == ("대기 · 머지 기다림", "mute", "check")
    assert word(_fact(7, tags=tracker.NO_LAUNCH_TAG, sess_n=3))["word"] == "대기 · 띄운 적 없음"
    f = word(_fact(7, sess_n=2))
    assert (f["word"], f["tone"], f["give"]) == ("대기 · 세션 없음", "warn", "launch")


def test_team_closed_row_has_no_facts_and_ends():
    got = _with_fups([_closed(1), _issue(2)], [(2, "부모 연결")], {2: _fact(2)}, team={1})
    r = _by(got, 1)
    assert r["team"] is True and r["rep_n"] is None and r["fups"] == [] and r["verdict"] == "end"
    assert r["fu_missing"] is False
    rnd = _one([_issue(1)], [_done_round(1)], team={1})
    assert rnd["verdict"] == "launch" and rnd["team"] is True


def test_promoted_team_row_shows_local_facts_and_old_number():
    """팀으로 올린 팀 행(이슈 #20404) — 리포트 수를 세고(「—」 아님), 마지막 보낸 글은 옛 개인 번호 것을 잇고, 옛 번호를 단다."""
    facts = {1: _fact(1, "done", rep_n=2), 9: _fact(9, "done", mine="샘플까지 작성해 줘")}
    r = _one([_closed(1)], ffacts=facts, team={1}, promoted={1: 9})
    assert r["team"] is True and r["promoted_from"] == 9 and r["rep_n"] == 2 and r["mine"] == "샘플까지 작성해 줘"
    assert r["fups"] == [] and r["verdict"] == "end" and not r["blocked"]
    # 올리지 않은 팀 행은 그대로(판단 34)
    r = _one([_closed(1)], ffacts=facts, team={1})
    assert r["promoted_from"] is None and r["rep_n"] is None and r["mine"] == ""


def test_sealed_personal_row_follows_its_team_number():
    """팀으로 올려 「인계」로 닫힌 개인 이슈는 새 팀 번호를 후속으로 이어 막힘이 아니다(이슈 #20404)."""
    r = _with_fups([_closed(1)], [(5, "팀으로 올림")], {1: _fact(1, "done", end_kind="인계"), 5: _fact(5, "done")})[0]
    assert r["fu_missing"] is False and not r["handoff_block"] and not r["blocked"] and r["lead"] != "block"
    assert [(f["id"], f["word"]) for f in r["fups"]] == [(5, "닫힘")]


def test_pending_sessions_keep_doing_issues_in_run():
    issues = [_issue(1, "doing"), _issue(2), _issue(3, "doing"), _closed(4)]
    got = _rows(issues, [], dcounts={3: 1}, sess_pending=True, followups={4: [(1, "부모 연결")]},
                ffacts={1: _fact(1, "doing", sess_n=1), 4: _fact(4, "done")})
    r1 = _by(got, 1)
    assert (r1["bucket"], r1["pending"], r1["status"]) == ("run", True, "세션 상태 받는 중")
    assert r1["action"]["kind"] == "open"
    assert _by(got, 2)["bucket"] == "wait" and _by(got, 2)["pending"] is False
    assert _by(got, 3)["bucket"] == "me"
    r4 = _by(got, 4)
    assert r4["fups"][0]["word"] == "진행 중" and r4["verdict"] == "check"
    # 캐시가 오면 지금처럼 — 세션 없는 doing 은 대기
    assert _by(_rows(issues, []), 1)["bucket"] == "wait"


def _db_chain(conn, *, archived=None):
    from helpers import new_issue
    a, b = new_issue(conn, "부모"), new_issue(conn, "후속")
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (a, b))
    conn.execute("UPDATE issue SET state='done', done_at=?, archived_until=? WHERE id=?",
                 (_ago_iso(hours=2), archived, a))
    conn.commit()
    return a, b


@pytest.fixture
def cold_sessions(monkeypatch):
    import sessionlist as sl
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


def test_archived_closed_parent_is_not_an_exception_row(cold_sessions):
    conn = tracker.connect()
    try:
        a, b = _db_chain(conn, archived="2099-01-01")
        c, d = _db_chain(conn)
        got = flow.rows(**{k: v for k, v in flow.collect(conn, now=NOW, done_facts=True).items()
                           if k not in ("notes", "stale")})
        assert not [r for r in got if r["iid"] == a]
        # 보관 안 한 닫힌 부모는 처음 이슈라 예외 행이 아니라 후속 줄 바로 위 「일 아직」 행이다(이슈 #20134 판단 41·45)
        assert not [r for r in got if r["iid"] == c and r["exc"]]
        assert _by(got, c)["work_wait"] and _by(got, c)["bucket"] == "wait"
        assert _by(got, d)["bucket"] == "wait" and _by(got, b)["bucket"] == "wait"
    finally:
        conn.close()


def test_now_screen_material_has_no_exception_rows(cold_sessions):
    conn = tracker.connect()
    try:
        a, b = _db_chain(conn)
        got = flow.collect(conn, now=NOW, include_doing=True, branches=False)
        assert not {"exceptions", "followups", "ffacts", "team"} & set(got)
        got.pop("notes"), got.pop("stale")
        out = flow.rows(**got)
        assert not [r for r in out if r["exc"]] and all(r["fups"] == [] for r in out)
        assert not [r for r in out if r["iid"] == a]
        # 차례별(build)은 닫힌 처음 이슈를 「일 아직」 행으로 세운다(이슈 #20134 — 예외 행·「띄울 차례」 층이 아니다)
        rows_, _n, _s = flow.build(conn, now=NOW)
        assert _by(rows_, a)["work_wait"] and _by(rows_, a)["verdict"] == ""
        assert not [r for r in rows_ if r["iid"] == a and r["exc"]]
    finally:
        conn.close()


def test_one_exc_returns_the_closed_parent_only_when_asked(cold_sessions):
    conn = tracker.connect()
    try:
        a, b = _db_chain(conn)
        conn.execute("INSERT INTO issue_report(issue_id, title, created) VALUES (?,?,?)", (a, "리포트", _ago_iso(hours=3)))
        conn.commit()
        assert flow.one(conn, a, now=NOW)["iid"] == b
        r = flow.one(conn, a, now=NOW, exc=True)
        assert r["iid"] == a and r["exc"] is True and r["rep_n"] == 1 and [f["id"] for f in r["fups"]] == [b]
        assert flow.one(conn, b, now=NOW, exc=True)["iid"] == b           # 열린 이슈는 예외가 아니다
    finally:
        conn.close()


# ── 행마다 범위(이슈 #20179 판 3) ─────────────────────────────────────────────

def test_rows_carry_the_scope_given_and_none_without_it():
    """`repo_of` 를 주면 행마다 그 이슈의 범위를, 이슈 없는 세션은 `-` 를 단다. 안 준 부름은 이슈 행이 None — 셈이 던진다."""
    import repos
    issues = [_issue(1), _issue(2)]
    sess = [_sess(None, "wait", "ask", bg="eeeeeeee99998888", wait_min=3)]
    got = {r["key"]: r["repo"] for r in _rows(issues, sess, repo_of={1: "aa", 2: ""})}
    assert got == {"issue-1": "aa", "issue-2": "", "bg-eeeeeeee": repos.NO_ISSUE}
    got = {r["key"]: r["repo"] for r in _rows(issues, sess)}
    assert got == {"issue-1": None, "issue-2": None, "bg-eeeeeeee": repos.NO_ISSUE}


def test_free_rows_take_their_scope_from_the_folder_hook():
    """이슈 없는 세션 행의 범위는 `free_scope`(작업 폴더 → 범위)가 정한다(이슈 #20179 판 4, 판단 55) — 행에 `cwd` 가 실리고
    훅이 그 글을 받는다. 훅이 없으면 `-`, 이슈 행은 훅과 상관없다."""
    import repos
    issues = [_issue(1)]
    asked = []

    def hook(cwd):
        asked.append(cwd)
        return {"/w/aa/x": "aa", "": repos.NO_ISSUE}.get(cwd, repos.NO_REPO)
    sess = [dict(_sess(None, "wait", "ask", bg="eeeeeeee99998888", wait_min=3), cwd="/w/aa/x"),
            dict(_sess(None, "work", "working", bg="ffffffff99998888"), cwd=""),
            dict(_sess(None, "wait", "ask", bg="99999999aaaabbbb", wait_min=3), cwd="/elsewhere"),
            _sess(None, "wait", "ask", bg="88888888aaaabbbb", wait_min=3)]               # cwd 칸이 아예 없는 행
    got = {r["key"]: (r["repo"], r.get("cwd")) for r in _rows(issues, sess, repo_of={1: ""}, free_scope=hook)}
    assert got == {"issue-1": ("", None), "bg-eeeeeeee": ("aa", "/w/aa/x"), "bg-ffffffff": (repos.NO_ISSUE, ""),
                   "bg-99999999": (repos.NO_REPO, "/elsewhere"), "bg-88888888": (repos.NO_ISSUE, "")}
    assert sorted(asked) == ["", "", "/elsewhere", "/w/aa/x"]
    assert {r["key"]: r["repo"] for r in _rows(issues, sess, repo_of={1: ""})}["bg-eeeeeeee"] == repos.NO_ISSUE


def test_collect_judges_every_drawn_issue_once(monkeypatch, tmp_path):
    """꼬리표·프로젝트 기본·화면 보내기·아무것도 없는 이슈와 이슈 없는 세션(등록 저장소 폴더·빈 폴더)이 각각 키·키·관제소 키·「안 정함」·그 폴더의 키·`-` 를 단다.
    값은 `repo_key_for` 와 같다."""
    import config
    import repos
    import screensend
    import sessionlist as sl
    monkeypatch.setattr(config, "SELF_REPO", ("wd", ""))
    free = dict(_sess(None, "wait", "ask", bg="eeeeeeee99998888", wait_min=3), cwd=str(tmp_path / "pp" / "sub"))
    bare = dict(_sess(None, "wait", "ask", bg="ffffffff99998888", wait_min=3), cwd="")
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([dict(free), dict(bare)], [], 0), ""))
    conn = tracker.connect()
    try:
        pid = tracker.project_create(conn, "proj", "프로젝트")
        repos.add(conn, "pp", github="o/pp", base="main")
        repos.bind(conn, "pp", "local", str(tmp_path / "pp"))
        repos.set_default(conn, "proj", "pp")
        tagged = tracker.create(conn, "꼬리표", size="S", tags="repo:tt")
        by_project = tracker.create(conn, "프로젝트", size="S")
        conn.execute("INSERT INTO issue_project(issue_id, project_id) VALUES(?,?)", (by_project, pid))
        sent = tracker.create(conn, "화면 요청", size="S", src=tracker.SCREEN_SEND_SRC)
        tracker.project_create(conn, screensend.PROJECT, "관제소")
        tracker.set_issue_projects(conn, sent, [tracker.project_get(conn, screensend.PROJECT)["id"]])
        plain = tracker.create(conn, "아무것도", size="S")
        conn.commit()
        got = flow.collect(conn, now=NOW, branches=False)
        got.pop("notes"), got.pop("stale")
        assert {k: got["repo_of"][k] for k in (tagged, by_project, sent, plain)} == {
            tagged: "tt", by_project: "pp", sent: "wd", plain: ""}
        rows_ = flow.rows(**got)
        assert {r["iid"]: r["repo"] for r in rows_ if r["iid"] is not None} == {
            tagged: "tt", by_project: "pp", sent: "wd", plain: ""}
        assert {r["key"]: r["repo"] for r in rows_ if r["iid"] is None} == {"bg-eeeeeeee": "pp", "bg-ffffffff": repos.NO_ISSUE}
        assert all(got["repo_of"][r["iid"]] == repos.repo_key_for(conn, r["iid"]) for r in rows_ if r["iid"] is not None)
    finally:
        conn.close()


# ── 막힘 표지·막는 것 형편·모델(이슈 #20361 판 2) ─────────────────────────────

def _brief(first, blocking):
    """`workspan.index` 값 꼴 일 요약 — 처음 이슈가 닫혔고 일이 안 끝났다(「일 아직」)."""
    return {"first": first, "first_state": "done", "first_closed": "2026-10-14T14:00:00", "end": "", "blocking": list(blocking),
            "left": [], "size": 3, "start": ""}


def test_failure_already_in_base_is_not_a_merge_failure_row(monkeypatch):
    """이슈 #20405 — 끝난 이슈의 옛 실패가 다른 요청에 얹혀 이미 base 에 들었으면 행은 「머지 실패」가 아니다(#20222 묶음 행
    빨간 ⚠ 의 현장). 브랜치 끝이 아직 안 들었으면 종전대로 문제 행이다."""
    import merge_queue
    for landed, bad in ((True, False), (False, True)):
        monkeypatch.setattr(merge_queue, "branch_in_base", lambda r, v=landed: v)
        r = _by(_rows([_closed(1)], merges=[_req(1, 1, "failed", branch="pan4"), _req(2, 1, "merged", branch="p4-3")]), 1)
        assert (r["lead"] == "bad") is bad and r["why"].startswith("머지 실패") is bad, landed


def test_work_wait_row_gets_block_mark():
    r = _by(_rows([_closed(1), _issue(2)], works={1: _brief(1, [2])}), 1)
    assert r["work_wait"] and r["blocked"] and r["lead"] == "block" and r["why"] == "" and r["note"] == []
    assert r["handoff_block"] is False
    # 문제 행(머지 실패)은 그대로 문제 — 막힘이어도 앞자리는 빨간 경고다
    r = _by(_rows([_closed(1), _issue(2)], merges=[_req(1, 1, "failed")], works={1: _brief(1, [2])}), 1)
    assert r["blocked"] and r["lead"] == "bad" and r["why"].startswith("머지 실패")
    # 막는 것이 아닌 닫힌 행은 막힘이 아니다
    r = _by(_rows([_closed(1)], ffacts={1: _fact(1, "done", end_kind="완료")}), 1)
    assert not r["blocked"] and r["lead"] == "done" and r["cause"] is None


@pytest.mark.parametrize("word,block,cause", [
    ("다른 이슈로 넘김", True, {"id": None, "word": "받은 이슈 모름", "rank": 3, "n": 1}),
    ("#123 으로 넘김", False, None)])
def test_handoff_missing_is_block(word, block, cause):
    r = _one([_closed(1)], ffacts={1: _fact(1, "done", end_kind="인계")}, followups={}, stages={1: {"code": {"word": word}}})
    assert r["fu_missing"] is True and r["handoff_block"] is block and r["blocked"] is block and r["cause"] == cause
    assert (r["lead"] == "block") is block


def test_cause_rank_picks_most_urgent():
    issues = [_closed(1), _issue(2), _issue(3)]
    sess = [_sess(2, "work", "working", bg="aaaaaaaa11112222")]
    merges = [_req(12, 3, "failed")]
    r = _by(_rows(issues, sess, merges, works={1: _brief(1, [2, 3, 4])}, block_sess={4: (2, "")}), 1)
    assert r["cause"] == {"id": 3, "word": "머지 실패", "rank": 0, "n": 3, "title": "이슈 3"}
    # 목록에 없는 번호 하나 — 세션이 있으면 멈춤(3), 없으면 안 띄움(6). 막는 번호가 자기뿐이면 None
    one = lambda **kw: _by(_rows([_closed(1)], works={1: _brief(1, [4])}, **kw), 1)["cause"]
    assert one(block_sess={4: (2, "")}) == {"id": 4, "word": "멈춤", "rank": 3, "n": 1, "title": ""}
    assert one() == {"id": 4, "word": "안 띄움", "rank": 6, "n": 1, "title": ""}
    assert _by(_rows([_closed(1)], works={1: _brief(1, [1])}), 1)["cause"] is None
    # 같은 차례면 작은 번호, 나머지는 n
    assert _by(_rows([_closed(1)], works={1: _brief(1, [9, 4])}), 1)["cause"] == {"id": 4, "word": "안 띄움", "rank": 6, "n": 2, "title": ""}


def test_cause_word_by_holder_lead():
    row = lambda lead, why="", sess_n=0: {"lead": lead, "why": why, "sess_n": sess_n}
    got = {k: flow._one_cause(5, {5: row(*a)}, {}) for k, a in {
        "me": ("me", "답하기 · 결정 1건"), "me0": ("me",), "block": ("block", "x"), "wait": ("wait", "예약 · 내일"), "wait0": ("wait",),
        "lim": ("lim", "계정 한도 · 곧"), "lim0": ("lim",), "work": ("work", "일하는 중"), "quiet": ("quiet",),
        "done": ("done", "", 2), "none": ("", "")}.items()}
    assert [(k, v["word"], v["rank"]) for k, v in got.items()] == [
        ("me", "답하기", 1), ("me0", "내 차례", 1), ("block", "막힘", 2), ("wait", "예약", 4), ("wait0", "기다림", 4),
        ("lim", "계정 한도", 4), ("lim0", "계정 한도", 4), ("work", "진행 중", 5), ("quiet", "조용함", 5), ("done", "멈춤", 3),
        ("none", "안 띄움", 6)]


def test_handoff_block_not_cut_by_done_cap():
    issues = [_closed(1, done_at=_ago_iso(days=3))] + [_closed(i, done_at=_ago_iso(hours=i)) for i in range(2, 9)]
    ffacts = {i: _fact(i, "done", end_kind="완료") for i in range(2, 9)} | {1: _fact(1, "done", end_kind="인계")}
    got = _rows(issues, ffacts=ffacts, followups={}, stages={1: {"code": {"word": "다른 이슈로 넘김"}}})
    ids = [r["iid"] for r in got]
    assert 1 in ids and len(ids) == flow.DONE_CAP + 1      # 인계 막힘 행은 상한 밖이라 남고, 나머지 끝 행은 DONE_CAP 개다


def test_models_of_and_row_model():
    from helpers import new_issue
    conn = tracker.connect()
    try:
        a, b, c = (new_issue(conn, t) for t in "abc")
        ins = "INSERT INTO issue_session(issue_id, tmux, created, model, effort) VALUES (?,?,?,?,?)"
        conn.execute(ins, (a, "t1", "2026-10-14T09:00:00", "opus", "high"))
        conn.execute(ins, (a, "t2", "2026-10-14T10:00:00", "", ""))              # 붙인 회차 — 모름
        conn.execute(ins, (c, "t3", "2026-10-14T09:00:00", "sonnet", "-"))
        conn.execute("UPDATE issue SET launch_model='sonnet', launch_effort='-' WHERE id=?", (b,))
        conn.commit()
        got = flow.models_of(conn, [a, b, c, None])
        assert got[a]["last"][2:] == ("", "") and got[a]["last"][0] == "2026-10-14T10:00:00" and got[b]["last"] is None
        assert got[b]["preset"] == ("sonnet", "-") and flow.models_of(conn, []) == {}
        issues = [_issue(a), _issue(b), _issue(c)]
        r = {x["iid"]: x for x in _rows(issues, models=got, model_dflt=("opus", "-"))}
        assert r[a]["model"] is None and r[a]["model_dflt"] is False                    # 마지막 회차가 빈 값이면 앞 회차로 채우지 않는다
        assert r[b]["model"] == {"m": "sonnet", "e": "", "src": "preset"}
        assert r[c]["model"] == {"m": "sonnet", "e": "", "src": "last"}
        # 기본값 비교는 effort `-` 와 빈 값을 같게 본다
        for dflt in (("sonnet", "-"), ("sonnet", "")):
            assert _by(_rows(issues, models=got, model_dflt=dflt), c)["model_dflt"] is True
        assert _by(_rows(issues, models=got, model_dflt=("opus", "-")), c)["model_dflt"] is False
        # 이어달리기 승계 회차(inherit)의 빈 값은 앞 회차 값을 잇는다 — 승계가 이어지면 계속, 붙인 회차(attach)는 여전히 모름
        d, e = new_issue(conn, "d"), new_issue(conn, "e")
        ins_o = "INSERT INTO issue_session(issue_id, tmux, created, model, effort, origin) VALUES (?,?,?,?,?,?)"
        conn.execute(ins_o, (d, "d1", "2026-10-14T09:00:00", "opus", "high", "launch"))
        conn.execute(ins_o, (d, "d2", "2026-10-14T10:00:00", "", "", "inherit"))
        conn.execute(ins_o, (d, "d3", "2026-10-14T11:00:00", "", "", "inherit"))
        conn.execute(ins_o, (e, "e1", "2026-10-14T09:00:00", "opus", "high", "launch"))
        conn.execute(ins_o, (e, "e2", "2026-10-14T10:00:00", "", "", "attach"))
        conn.commit()
        got2 = flow.models_of(conn, [d, e])
        assert got2[d]["last"][0] == "2026-10-14T11:00:00" and got2[d]["last"][2:] == ("opus", "high")
        assert got2[e]["last"][2:] == ("", "")
        r2 = {x["iid"]: x for x in _rows([_issue(d), _issue(e)], models=got2, model_dflt=("opus", "high"))}
        assert r2[d]["model"] == {"m": "opus", "e": "high", "src": "last"} and r2[d]["model_dflt"] is True
        assert r2[e]["model"] is None
        # 이슈 없는 세션 행·재료 없는 호출
        assert _one([_issue(a)])["model"] is None
        free = _rows([], [_sess(None, "work", "working")], models=got)
        assert free[0]["model"] is None and free[0]["model_dflt"] is False
    finally:
        conn.close()


def test_collect_carries_model_material(cold_sessions):
    conn = tracker.connect()
    try:
        a, b = _db_chain(conn)
        got = flow.collect(conn, now=NOW, done_facts=True)
        assert set(got["models"]) >= {a, b} and got["model_dflt"] == ("opus", "-")
        assert set(got["block_sess"]) <= {b} | {x for w in got["works"].values() for x in w["blocking"]}
        assert flow.collect(conn, now=NOW)["models"] == {}
        out = flow.rows(**{k: v for k, v in got.items() if k not in ("notes", "stale")})
        assert "model" in _by(out, b) and _by(out, a)["blocked"] and _by(out, a)["cause"]["id"] == b
    finally:
        conn.close()


@pytest.mark.parametrize("recv", ["human", "merge"])
def test_handoff_with_receiver_is_done_not_block(recv):
    # 받은 이슈 없이 사람 몫·머지 큐로 넘긴 인계(이슈 #20416) — 못 찾음도 막힘도 아니고 끝남 행이다
    r = _one([_closed(1)], ffacts={1: dict(_fact(1, "done", end_kind="인계"), recv=recv)}, followups={},
             stages={1: {"code": {"word": "다른 이슈로 넘김"}}})
    assert r["handed_to"] == recv and r["fu_missing"] is False and not r["handoff_block"] and not r["blocked"]
    assert r["lead"] != "block" and r["cause"] is None


def test_wait_prefs_factory_and_out_of_list_values():
    """대기 칸 차례 설정(이슈 #20421 §4) — 행이 없으면 공장값, 선택지 밖은 공장값, 못 읽으면 공장값."""
    import defaults
    import people
    conn = tracker.connect()
    assert flow.wait_prefs(conn) == flow.WAIT_DEFAULT == {"stall": "stall", "urgent": True, "human": True, "age": "old", "next_n": 3,
                                                          "next_at": "wait"}
    assert {k: v for k, v in defaults.factory("ui").items() if k.startswith("issues.order_") or k == "issues.next_n"} == {
        "issues.order_stall": "stall", "issues.order_urgent": True, "issues.order_human": True,
        "issues.order_age": "old", "issues.next_n": 3}
    for k, v in (("issues.order_stall", "fresh"), ("issues.order_urgent", "0"), ("issues.order_human", "0"),
                 ("issues.order_age", "new"), ("issues.next_n", "5")):
        tracker.setting_set(conn, k, v)
    assert flow.wait_prefs(conn) == {"stall": "fresh", "urgent": False, "human": False, "age": "new", "next_n": 5, "next_at": "wait"}
    tracker.setting_set(conn, "issues.order_age", "foo")
    tracker.setting_set(conn, "issues.next_n", "7")
    got = flow.wait_prefs(conn)
    assert got["age"] == "old" and got["next_n"] == 3
    conn.close()

    class Broken:
        def execute(self, *a, **k):
            raise RuntimeError("깨짐")
    assert flow.wait_prefs(Broken()) == flow.WAIT_DEFAULT
    s = defaults.spec("issues.next_n")
    assert (s.group, s.kind, s.options, s.default, s.scope) == (
        "ui", "int", ((0, "끔"), (1, "1건"), (3, "3건"), (5, "5건")), 3, "person")
    assert [k for k in defaults.keys("ui") if k.startswith("issues.")] == [
        "issues.row_title_lines", "issues.order_stall", "issues.order_urgent", "issues.order_human",
        "issues.order_age", "issues.next_n", "issues.open_in", "issues.layout", "issues.next_at",
        "issues.log_fold", "issues.pulse_quiet_min"]
    assert {"issues.order_stall", "issues.order_urgent", "issues.order_human", "issues.order_age",
            "issues.next_n"} <= set(people.PERSON_KEYS)


def _wi(iid, created, **kw):
    return dict(_issue(iid, tags=kw.pop("tags", "")), created=created, **kw)


_WAIT_ISS = [_wi(1, "2026-10-10T09:00:00"), _wi(2, "2026-08-01T09:00:00"), _wi(3, "2026-10-12T09:00:00", tags="정리자:사람"),
             _wi(4, "2026-10-13T09:00:00", prio="high"), _wi(5, "")]


def _wait_ids(got):
    return [r["iid"] for r in got if r["bucket"] == "wait"]


def test_wait_rows_carry_age_class_and_urgency():
    by = {r["iid"]: r for r in _rows(_WAIT_ISS)}
    assert by[2]["created"] == "2026-08-01T09:00:00" and by[2]["age"] == 74 and by[5]["age"] is None
    assert by[3]["dg"] == "tidy" and by[1]["dg"] == "other"
    assert by[4]["urg"] == (0, True, "") and by[1]["urg"] == (2, True, "")
    assert by[3]["issue"]["tags"] == "정리자:사람" and flow.issue_facts(by[3])["owner"] == ""


def test_wait_order_factory_is_urgent_human_then_oldest():
    """공장값(멈춘 것 → 급함 → 사람 몫 → 오래된 것) — 만든 날이 없는 행은 끝."""
    assert _wait_ids(_rows(_WAIT_ISS)) == [4, 3, 2, 1, 5]


def test_wait_order_follows_prefs():
    p = dict(flow.WAIT_DEFAULT, urgent=False, human=False, age="new")
    assert _wait_ids(_rows(_WAIT_ISS, wait_order=p)) == [4, 3, 1, 2, 5]


def test_wait_order_stall_first_or_last():
    """띄운 적 있는 행(`sess_n>0`)이 멈춤 — 공장값은 맨 앞, 「새로 시작할 것 먼저」면 맨 뒤."""
    sess = {1: (2, "aaaaaaaa")}
    assert _wait_ids(_rows(_WAIT_ISS, sessions=sess)) == [1, 4, 3, 2, 5]
    assert _wait_ids(_rows(_WAIT_ISS, sessions=sess, wait_order=dict(flow.WAIT_DEFAULT, stall="fresh"))) == [4, 3, 2, 5, 1]


def test_wait_key_is_the_list_order():
    """목록과 카드가 같은 함수(설계 §3.2) — 대기 행을 `wait_key` 로 다시 줄 세워도 목록 차례 그대로다."""
    got = [r for r in _rows(_WAIT_ISS) if r["bucket"] == "wait"]
    assert sorted(got, key=lambda r: flow.wait_key(r, flow.WAIT_DEFAULT)) == got


def test_wait_row_carries_blockers_and_tag_word_to_the_final_row():
    """다음 처리 카드(`nextcard._cands`)는 최종 행의 `blockers`·`tag_word` 로 굴러가지 않는 대기 행을 뺀다(이슈 #20421 리뷰 1) —
    둘은 앞자리 재료(`_lx`)에만 있다가 `_attach_lead` 에서 버려져 카드가 미완 선행 행을 「판정하기」로 세웠다(사본 콘솔 실측)."""
    r = _one([_issue(1)], blockers={1: [77]})
    assert r["bucket"] == "wait" and r["blockers"] == [77]
    import nextcard
    first, wait = nextcard._cands([r], flow.WAIT_DEFAULT)
    assert [x["iid"] for x in first + wait] == []


# ── 배치 세션·자동 수리 이슈의 갈래 `job`(이슈 #20277) ──────────────────────────

def test_batch_session_and_repair_issue_take_the_job_lane():
    """이름이 `batch-` 로 시작하는 이슈 없는 세션과 꼬리표 `auto:repair` 이슈는 갈래 `"job"` 이다 — 조수·기술지원 다음 갈래라 이슈 목록 차례에 안 선다."""
    batch = dict(_sess(None, "work", "working", bg="bbbbbbbb99998888", title="요약으로 바뀐 제목"), name="batch-edge-push")
    hand = dict(_sess(None, "work", "working", bg="cccccccc99998888", title="손 세션"), name="내가 띄운 세션")
    bare = _sess(None, "work", "working", bg="dddddddd99998888")             # name 칸이 아예 없는 행
    rows = _rows([_issue(1, "doing", tags=f"CI,{tracker.REPAIR_TAG},repo:edge"), _issue(2, "doing", tags="CI"),
                  _issue(3, "doing", tags=f"기술지원,{tracker.REPAIR_TAG}")], [batch, hand, bare])
    got = {r["key"]: (r["job"], flow.tab_key(r)) for r in rows}
    assert got["issue-1"] == ("repair", "job") and got["issue-2"] == ("", "work")
    assert got["issue-3"] == ("repair", "field")            # 조수·기술지원 갈래가 먼저다
    assert got["bg-bbbbbbbb"] == ("batch", "job")           # 제목이 아니라 원래 이름으로 안다
    assert got["bg-cccccccc"] == ("", "work") and got["bg-dddddddd"] == ("", "work")
    assert "job" in flow.TAB_KEYS


def test_job_lane_closed_rows_are_capped_apart():
    """닫힌 자동 수리 이슈가 늦게 닫힌 순 상한(`DONE_CAP`)을 작업 갈래에서 먹지 않는다 — 갈래마다 따로 센다."""
    work = [_issue(i, "done", done_at=f"2026-10-1{i}T10:00:00") for i in range(1, 6)]
    rep = [_issue(20 + i, "done", tags=tracker.REPAIR_TAG, done_at=f"2026-10-0{i}T10:00:00") for i in range(1, 3)]
    rows = _rows(work + rep)
    assert sorted(r["iid"] for r in rows if r["job"] == "repair") == [21, 22]
    assert sum(1 for r in rows if r["job"] == "") == 5


# ── 머지 큐 수리 중인 요청 이슈 행(이슈 #20277 작업 6) ───────────────────────────

def _repair_sess(label, group="work", kind="working", **kw):
    return dict(_sess(9, group, kind, bg="aaaaaaaa11112222", **kw), origin="repair", label=label)


def test_failed_merge_with_a_working_queue_repair_session_reads_repairing():
    """머지가 실패했고 그 요청의 수리 세션(`origin=repair`, 이름 `merge-<큐>-<브랜치>`)이 일하면 까닭이 「머지 큐 수리 중」이고 `repair_rid` 가 그 큐 번호다."""
    r = _one([_issue(9, "doing")], [_repair_sess("merge-7-i9-fix")], [_req(7, 9, "failed")])
    assert r["repair_rid"] == 7 and r["fail_rid"] == 7
    assert (r["lead"], r["why"], r["note"]) == ("bad", flow.issuestage.MQ_REPAIR, [])        # 표지는 그대로(빨강), 까닭만 바뀐다


@pytest.mark.parametrize("sess", [
    _repair_sess("merge-8-i9-fix"),                        # 다른 요청의 수리 세션
    _repair_sess("merge-7-i9-fix", "wait", "ask", wait_min=3),   # 수리 세션이 물음에 걸렸다(수리 중이 아니다)
    dict(_sess(9, "work", "working", bg="aaaaaaaa11112222"), origin="launch", label="merge-7-i9-fix"),   # 수리가 아닌 세션
    _sess(9, "work", "working", bg="aaaaaaaa11112222"),    # 재료 칸이 아예 없다
])
def test_failed_merge_without_its_working_repair_session_keeps_the_failure_word(sess):
    r = _one([_issue(9, "doing")], [sess], [_req(7, 9, "failed")])
    assert r["repair_rid"] is None and r["why"] != flow.issuestage.MQ_REPAIR
    assert r["why"].startswith("머지 실패") or r["bucket"] == "me"

