"""이슈의 단계와 행 앞자리 표지·까닭(이슈 #20145 2회차 시안 4~7절, 판 1 작업 5).

단계(`issuestage.judge`)는 재료 dict 로, 표지와 까닭은 흐름 행(`flow.rows`)으로 잰다 — 행이 쓰는 사실을 판정이 그대로 받는지 함께 본다."""
import pytest

import chain_state
import fieldstart
import flow
import issues
import issuestage
import issuestage as st
import pan_ledger
import secretary_ledger
import sessionlist
from test_flow import NOW, _ago_iso, _done_round, _issue, _one, _req, _rows, _sess, _stopped_round
from test_flow_turn import B1, B2, CLOSE, PAST, RESV, WAIT, _t, _turn

CUT = _turn("broken", "띄울 차례", "회차가 끊김", code="B3", at=_ago_iso(hours=14))
IDLE = _turn("idle", "띄울 차례", "2회차 끝남", ran=2)


def P(k, n, state=""):
    return pan_ledger.Pan(k=k, n=n, title=f"판 {k}", state=state)


def R(rid, state, *, pan=0, repo=""):
    return {"id": rid, "state": state, "pan": pan, "repo": repo}


def _code(k, *, rid=1, none=False, word="", det=""):
    """`codestage.issue_stage` 의 꼴 — 판정이 읽는 열쇠만."""
    if none:
        return {"k": k, "word": word or "코드 변경 없음", "det": det, "items": [], "worst": None, "none": True}
    w = {"k": k, "rid": rid, "label": "관제소", "fix": "deploy" if k == "fail" else "", "det": det}
    return {"k": k, "word": word, "det": det, "items": [w], "worst": w, "none": False}


def J(**f):
    f.setdefault("sess_n", 1)
    return st.judge(f)


def cells(s):
    return (s["w"], s["d"], s["c"], s["p"]) if s else None


# ── 상수가 다른 모듈과 같은 글이다 ──────────────────────────────────────────

def test_constants_match_their_sources():
    assert st.ACCEPT_BEGIN == issues.SCOPE_BEGIN
    assert st.FIELD_TAG == fieldstart.FIELD_TAG and set(st.NO_STAGE_TAGS) == {fieldstart.FIELD_TAG, secretary_ledger.TAG, secretary_ledger.TEMP_TAG}
    for m in (0, 5, 60, 75, 1440, 1500, 3000):
        assert st.dur(m) == sessionlist.dur_text(m)


def test_doc_paths():
    assert st.classify(["specs/a.md", "docs/x.png", "plans/p.txt", "README.md"]) == "doc"
    assert st.classify(["specs/a.md", "flow.py"]) == "code"
    assert st.classify([]) == st.classify([""]) == "none"
    assert st.has_accept("앞\n<!-- 합격선:시작 -->\n본문") and not st.has_accept("  <!-- 합격선:시작 -->")


# ── 사다리(4절) — 위에서부터 먼저 맞는 줄 ───────────────────────────────────

@pytest.mark.parametrize("tags", [["기술지원"], ["조수"], ["임시조수"], ["x", "기술지원"]])
def test_1_no_stage_for_field_and_secretary(tags):
    assert J(tags=tags, reqs=[R(1, "merged")], closed=True) is None


def test_2_nothing_left_by_closed_ledger_or_landed_code():
    assert cells(J(closed=True, reqs=[R(1, "merged")], code=_code("ok"))) == ("쓸 수 있음", 4, -1, None)
    two = [P(1, 2, "끝남"), P(2, 2, "끝남")]
    assert cells(J(pans=two, reqs=[R(1, "merged")], code=_code("ok"))) == ("쓸 수 있음", 4, -1, None)
    assert cells(J(reqs=[R(1, "merged")], folder="none", code=_code("ok"))) == ("쓸 수 있음", 4, -1, None)
    assert cells(J(reqs=[R(1, "merged")], folder=None, code=_code("ok"))) == ("쓸 수 있음", 4, -1, None)


@pytest.mark.parametrize("code,reqs,want", [
    (_code("me", rid=2), [R(1, "merged"), R(2, "waiting")], ("머지", 2, 2, None)),
    (_code("wait", rid=2), [R(2, "approved")], ("머지", 2, 2, None)),
    (_code("run", rid=2), [R(2, "running")], ("머지", 2, 2, None)),
    (_code("fail", rid=2), [R(2, "failed")], ("머지", 2, 2, None)),
    (_code("wait", rid=1), [R(1, "merged")], ("내보내기", 3, 3, None)),
    (_code("run", rid=1), [R(1, "merged")], ("내보내기", 3, 3, None)),
    (_code("fail", rid=1), [R(1, "merged")], ("내보내기", 3, 3, None)),
    (_code("none", rid=1), [R(1, "merged")], ("단계 모름", -1, -1, None)),
    (_code("ok", rid=1), [R(1, "merged")], ("쓸 수 있음", 4, -1, None)),
    (_code("ok", none=True), [], ("끝남", -1, -1, None)),
])
def test_2_nothing_left_table(code, reqs, want):
    assert cells(J(closed=True, reqs=reqs, code=code)) == want


def test_2_closed_doc_only_issue_is_usable_open_one_is_design():
    """문서가 결과물인 이슈는 닫힐 때까지 「설계」, 닫히면 「쓸 수 있음」이다."""
    assert J(closed=True, reqs=[R(1, "merged")], docs={1}, code=_code("ok"))["w"] == "쓸 수 있음"
    assert J(reqs=[R(1, "merged")], docs={1})["w"] == "설계"


def test_3_merge_when_one_pan_or_none_left():
    assert cells(J(reqs=[R(1, "waiting")], folder="code")) == ("머지", 2, 2, None)
    pans = [P(1, 2, "끝남"), P(2, 2, "진행")]
    assert cells(J(pans=pans, reqs=[R(1, "merged", pan=1), R(2, "running", pan=2)])) == ("머지", 2, 2, None)
    # 저장소마다 가장 늦은 요청이 말한다 — 앞선 실패를 뒤 머지가 이었으면 머지 단계가 아니다
    assert J(reqs=[R(1, "failed"), R(2, "merged")], folder="none", code=_code("ok", rid=2))["w"] == "쓸 수 있음"


def test_4_implement_with_pan_counts():
    pans = [P(1, 4, "끝남"), P(2, 4, "끝남"), P(3, 4, "진행"), P(4, 4)]
    assert cells(J(pans=pans, reqs=[R(1, "merged", pan=1), R(2, "merged", pan=2)])) == ("구현 2/4판", 1, 1, (2, 4))
    # 판이 둘 이상 남은 채 요청이 걸렸다
    assert cells(J(pans=[P(1, 3), P(2, 3), P(3, 3)], reqs=[R(1, "waiting", pan=1)]))[0] == "구현 0/3판"
    # 폴더에 문서 아닌 파일 — 「0/2판」과 판 없는 「구현」은 똑같이 비어 있다
    assert cells(J(pans=[P(1, 2, "진행"), P(2, 2)], folder="code")) == ("구현 0/2판", 1, 1, None)
    assert cells(J(folder="code")) == ("구현", 1, 1, None)


def test_pan_counts_skip_and_merge_record():
    """「안 함」은 앞뒤에서 빼고, 장부와 머지 기록이 어긋나면 더 나아간 쪽이다. 하기로 한 판이 하나면 수를 안 쓴다."""
    pans = [P(1, 3, "끝남"), P(2, 3, "안 함"), P(3, 3, "진행")]
    assert J(pans=pans, folder="code", reqs=[R(1, "merged", pan=1)])["w"] == "구현 1/2판"
    assert J(pans=[P(1, 2, "진행"), P(2, 2, "안 함")], folder="code")["w"] == "구현"
    pans = [P(1, 3), P(2, 3), P(3, 3)]
    assert J(pans=pans, reqs=[R(1, "merged", pan=1)])["w"] == "구현 1/3판"     # 장부는 아직이지만 그 판의 머지가 착지했다


def test_pan_counts_include_doc_only_pans():
    """장부가 판으로 적은 것이면 문서만 담은 판도 센다."""
    pans = [P(1, 3, "끝남"), P(2, 3), P(3, 3)]
    assert J(pans=pans, reqs=[R(1, "merged", pan=1)], docs={1})["w"] == "구현 1/3판"


def test_doc_only_request_without_ledger_is_not_a_stage():
    assert J(reqs=[R(1, "waiting")], docs={1})["w"] == "설계"
    assert J(reqs=[R(1, "merged")], docs={1}, folder="none")["w"] == "설계"


@pytest.mark.parametrize("f,why", [
    ({"folder": "?"}, "작업 폴더를 못 읽었다"),
    ({"sess_n": 0, "other": True}, "다른 사람"),
])
def test_5_unknown(f, why):
    s = J(**f)
    assert cells(s) == ("단계 모름", -1, -1, None) and why in s["tip"] and s["dim"]


def test_5_unreadable_folder_beats_accept_line():
    assert J(folder="?", accept=True, live=True)["w"] == "단계 모름"


def test_6_not_started_even_with_accept_line():
    s = J(sess_n=0, accept=True)
    assert cells(s) == ("시작 전", -1, -1, None) and s["dim"]


@pytest.mark.parametrize("f", [{"live": True}, {"folder": "doc"}, {"folder": "none"}, {"accept": True},
                               {"reqs": [R(1, "merged")], "docs": {1}}])
def test_7_design(f):
    assert cells(J(**f)) == ("설계", 0, 0, None)


def test_8_unknown_when_launched_but_no_trace():
    assert J()["w"] == "단계 모름"


def test_backward_moves():
    """장부 없는 이슈가 착지한 뒤 코드를 새로 고치면 「쓸 수 있음」→「구현」, 걸어 둔 요청을 내리면 「머지」→「구현」."""
    landed = dict(reqs=[R(1, "merged")], code=_code("ok"))
    assert J(**landed, folder="none")["w"] == "쓸 수 있음"
    assert J(**landed, folder="code")["w"] == "구현"
    assert J(reqs=[R(1, "waiting")])["w"] == "머지"
    assert J(reqs=[R(1, "canceled")])["w"] == "구현"
    # 새 회차가 뜬 것만으로는 안 바뀐다
    assert J(**landed, folder="none", live=True)["w"] == "쓸 수 있음"


def test_stage_tip_names_each_cell():
    s = J(pans=[P(1, 3, "끝남"), P(2, 3), P(3, 3)], reqs=[R(1, "merged", pan=1)])
    assert s["tip"] == "설계 끝남 · 구현 하는 중(판 3개 가운데 1개 착지) · 머지 아직 · 내보내기 아직"


# ── 문제 목록(5절)과 겹침 차례(6절) — 흐름 행에서 ─────────────────────────────

def L(r):
    return r["lead"], r["why"], r["note"]


@pytest.mark.parametrize("make,why", [
    (lambda: _one([_issue(1, "doing")], [_sess(1, "wait", "relaunch", wait_min=840)]), "회차가 끊김 14시간 전"),
    (lambda: _one([_t(1, CUT)]), "회차가 끊김 14시간 전"),
    (lambda: _one([_t(1, _turn("broken", "띄울 차례", "자동 발사가 막힘", code="B1", at=_ago_iso(minutes=5)))]),
     "자동 발사가 막힘 5분 전"),
    (lambda: _one([_t(1, _turn("broken", "띄울 차례", "기다리던 머지가 안 옴 · #7 머지 실패", code="B4"))]),
     "기다리던 머지가 안 옴 · #7 머지 실패"),
    (lambda: _one([_t(1, _turn("broken", "띄울 차례", chain_state.B4_UNASSIGNED, code="B4"))]), "담당이 비어 안 뜸"),
    (lambda: _one([_t(1, PAST)]), "지난 예약 10-10 · 그날 안 떴다"),
    (lambda: _one([_issue(1, "doing")], [], [_req(5, 1, "failed")]), "머지 실패 · "),
    (lambda: _one([_issue(1, "doing")], [_sess(1, "wait", "limit", wait_min=3)]), "계정 한도"),
    (lambda: _one([_issue(1, "doing")], [_sess(1, "wait", "blocked", wait_min=12)]), "막힘 12분"),
])
def test_problem_rows(make, why):
    r = make()
    assert r["lead"] == "bad" and r["why"].startswith(why)


def test_merge_failure_reason_names_queue_and_cause():
    rq = dict(_req(2438, 1, "failed"), detail="게이트 종료코드 1")
    r = _one([_issue(1, "doing")], [], [rq])
    assert r["why"].endswith("큐 2438 게이트 시험 실패")


def test_cut_round_is_not_a_problem_while_its_merge_runs():
    r = _one([_issue(1, "doing")], [_sess(1, "wait", "relaunch", wait_min=30)], [_req(5, 1, "running")])
    assert r["lead"] == "work" and r["why"].startswith("게이트 도는 중")


@pytest.mark.parametrize("make,lead,why", [
    (lambda: _one([_issue(1, "doing")], [_sess(1, "wait", "ask", wait_min=17)]), "me", "물음 17분"),
    (lambda: _one([_issue(1, "doing")], [_sess(1, "wait", "card", wait_min=4)]), "me", "질문 카드 4분"),
    (lambda: _one([_issue(1, "doing")], [_sess(1, "wait", "perm", wait_min=5)]), "me", "권한 요청 5분"),
    (lambda: _one([_issue(1, "doing")], [_sess(1, "wait", "held", wait_min=2)]), "me", "글 승인 기다림 2분"),
    (lambda: _one([_issue(1, "doing")], [], [], {1: 2}), "me", "결정 2건 답 기다림"),
    (lambda: _one([_issue(1, "doing")], [], [], {1: 2}, pending={}), "wait", "밀어 둔 결정 2건"),
    (lambda: _one([_issue(1, "doing")], [], [_req(5, 1, "waiting")]), "me", "승인 대기"),
    (lambda: _one([_t(1, IDLE)], [_done_round(1)]), "me", "띄울 차례 · 2회차 끝남"),
    (lambda: _one([_t(1, CLOSE)]), "me", "닫을 차례"),
    (lambda: _one([_t(1, B2)]), "me", "닫을지 정할 차례 · 머지됨 10-10"),
    (lambda: _one([_issue(1, "doing")], [_sess(1, "work", "working", status="조용함 28분")]), "quiet", "조용함 28분"),
    (lambda: _one([_t(1, RESV, "open")]), "wait", "예약 10-20 · 뜨면 먼저: 조건"),
    (lambda: _one([_t(1, WAIT, tags="wait:merge")]), "wait", "예약 · #9 머지되면"),
    (lambda: _one([_issue(1)], blockers={1: [7]}), "wait", "선행 #7 기다림"),
    (lambda: _one([_issue(1, "doing")], [], [_req(5, 1, "approved")]), "wait", "머지 차례 · 큐 5"),
    (lambda: _one([_issue(1, "done", done_at=_ago_iso(minutes=16))]), "done", "닫힘 16분 전"),
    (lambda: _one([_issue(1)]), "", ""),
    (lambda: _one([_issue(1, "hold")]), "", "보류"),
    (lambda: _one([_issue(1, "doing")], [_stopped_round(1)]), "", "세움 4일"),
    (lambda: _one([_issue(1, "doing")], [_sess(1, "unknown", "unknown", status="상태 모름")]), "", "상태 모름"),
])
def test_non_problem_rows(make, lead, why):
    r = make()
    assert r["lead"] == lead and r["why"].startswith(why), (r["lead"], r["why"])


def test_asks_marks_only_turn_one():
    """`asks` 는 6절 차례 1(물음·질문 카드·권한 요청·글 승인·밀어 두지 않은 결정·승인 대기)로 표지가 정해진 행이다(판 3 탭 수의 재료).
    띄울 차례·닫을 차례·밀어 둔 결정·문제만 있는 행은 아니다. 문제가 덧말로 밀린 물음 행은 그렇다. 이슈 없는 세션은 내 차례와 같다."""
    yes = [_one([_issue(1, "doing")], [_sess(1, "wait", k, wait_min=3)]) for k in ("ask", "card", "perm", "held")]
    yes += [_one([_issue(1, "doing")], [], [], {1: 2}), _one([_issue(1, "doing")], [], [_req(5, 1, "waiting")]),
            _one([_issue(1, "doing")], [_sess(1, "wait", "ask", wait_min=3)], [_req(5, 1, "failed")])]
    assert all(r["asks"] for r in yes), [r["why"] for r in yes if not r["asks"]]
    no = [_one([_t(1, IDLE)], [_done_round(1)]), _one([_t(1, CLOSE)]), _one([_t(1, B2)]),
          _one([_issue(1, "doing")], [], [], {1: 2}, pending={}), _one([_issue(1, "doing")], [], [_req(5, 1, "failed")]),
          _one([_issue(1, "doing")], [_sess(1, "wait", "relaunch", wait_min=30)]), _one([_issue(1)])]
    assert not any(r["asks"] for r in no), [r["why"] for r in no if r["asks"]]
    free = {r["key"]: r for r in _rows([], [_sess(None, "wait", "ask", bg="cccccccc11112222"),
                                             _sess(None, "work", "working", bg="dddddddd11112222", status="x")])}
    assert (free["bg-cccccccc"]["asks"], free["bg-dddddddd"]["asks"]) == (True, False)


def test_overlap_1_answer_beats_problem_and_problem_stays_as_note():
    r = _one([_issue(1, "doing")], [_sess(1, "wait", "ask", wait_min=3)], [_req(5, 1, "failed")])
    assert r["lead"] == "me" and r["why"] == "물음 3분" and r["note"][0].startswith("머지 실패")
    cut = _one([_issue(1, "doing")], [_sess(1, "wait", "relaunch", wait_min=30)], [], {1: 1})
    assert cut["lead"] == "me" and cut["note"] == ["회차가 끊김 30분 전"]


def test_overlap_2_problem_beats_live_session_and_says_working():
    r = _one([_issue(1, "doing")], [_sess(1, "work", "working", status="하위 작업 7분")], [_req(5, 1, "failed")])
    assert r["lead"] == "bad" and r["why"].startswith("머지 실패") and r["note"] == ["일하는 중"]


def test_overlap_3_working_beats_turns_and_waits():
    r = _one([_t(1, RESV, "open")], [_sess(1, "work", "working", status="하위 작업 7분 · 남은 0")])
    assert r["lead"] == "work" and r["why"] == "하위 작업 중 7분"


def test_overlap_closed_issue_asking_is_my_turn():
    r = _one([_issue(1, "done", done_at=_ago_iso(hours=1))], [_sess(1, "wait", "ask", wait_min=2)])
    assert r["lead"] == "me" and r["why"] == "물음 2분"


def test_overlap_not_started_issue():
    assert L(_one([_issue(1)], blockers={1: [3]}))[0] == "wait"
    assert L(_one([_t(1, B1, "open")]))[0] == "bad"
    assert L(_one([_issue(1)]))[0] == ""


def test_overlap_field_window_turns_are_gray():
    r = _one([_t(1, IDLE, tags="기술지원")], [_done_round(1)])
    assert r["lead"] == "" and r["why"].startswith("띄울 차례") and r["field"]


def test_pending_session_list_keeps_mark_empty():
    r = _one([_issue(1, "doing")], sess_pending=True)
    assert (r["lead"], r["why"]) == ("", "세션 상태 받는 중")


@pytest.mark.parametrize("status,want", [
    ("하위 작업 7분 · 남은 5", "하위 작업 중 7분"), ("하위 작업 0분 · 남은 5", "하위 작업 중"), ("하위 작업", "하위 작업 중"),
    ("Running python3 x.py", "일하는 중"), ("곧 끝남", "일하는 중"), ("테스트 고치는 중", "테스트 고치는 중"),
])
def test_work_words(status, want):
    assert st.work_words(status) == want


# ── 단계를 실은 뒤(finish) ───────────────────────────────────────────────────

def _with_stage(r, stage, code=None, closed=False):
    r = dict(r, stage=stage, own_code=code, closed=closed, note=list(r.get("note") or ()))
    return st.finish(r)


def test_not_closed_note_when_code_shipped_and_session_lives():
    r = _one([_issue(1, "doing")], [_sess(1, "work", "working", status="조용함 28분")])
    got = _with_stage(r, J(reqs=[R(1, "merged")], folder="none", code=_code("ok")))
    assert got["why"] == "조용함 28분" and got["note"] == [st.NOT_CLOSED]


def test_deploy_failure_is_a_problem_unless_a_session_lives():
    base = _one([_issue(1, "done", done_at=_ago_iso(minutes=10))])
    code = _code("fail", word="배포 실패", det="관제소 복사 전에 멈춤")
    got = _with_stage(base, J(closed=True, reqs=[R(1, "merged")], code=code), code, closed=True)
    assert got["lead"] == "bad" and got["why"] == "배포 실패 · 관제소 복사 전에 멈춤"
    live = _one([_issue(1, "doing")], [_sess(1, "work", "working", status="고치는 중")])
    got = _with_stage(live, J(reqs=[R(1, "merged")], folder="none", code=code), code)
    assert got["lead"] == "work" and got["note"] == ["배포 실패", st.NOT_CLOSED]


def test_closed_row_reason_leads_with_code_evidence():
    base = _one([_issue(1, "done", done_at=_ago_iso(minutes=16))])
    code = _code("ok", word="쓸 수 있음", det="관제소 10:58 배포")
    got = _with_stage(base, J(closed=True, reqs=[R(1, "merged")], code=code), code, closed=True)
    assert got["why"] == "관제소 10:58 배포 · 닫힘 16분 전"
    none = _code("ok", none=True, word="#9 으로 넘김")
    got = _with_stage(base, J(closed=True, code=none), none, closed=True)
    assert got["why"] == "#9 으로 넘김 · 닫힘 16분 전" and got["stage"]["w"] == "끝남"


def test_waiting_push_reads_as_waiting():
    base = _one([_issue(1, "done", done_at=_ago_iso(minutes=16))])
    code = _code("wait", word="push 대기", det="EdgeSquare 12:00 push 예정")
    got = _with_stage(base, J(closed=True, reqs=[R(1, "merged")], code=code), code, closed=True)
    assert got["lead"] == "wait" and got["why"] == "EdgeSquare 12:00 push 예정 · 닫힘 16분 전"


# ── 행에 싣기(flow.rows 의 stages) ─────────────────────────────────────────

def test_rows_attach_stage_from_facts_and_own_session():
    facts = {1: {"tags": [], "reqs": [], "folder": "code"}, 2: {"tags": ["기술지원"]}}
    got = _rows([_issue(1, "doing"), _issue(2, "doing", tags="기술지원")],
                [_sess(1, "work", "working", status="x")], stages=facts, sessions={1: (3, "s")})
    by = {r["iid"]: r for r in got}
    assert by[1]["stage"]["w"] == "구현" and by[2]["stage"] is None


def test_rows_without_facts_have_no_stage_key():
    assert "stage" not in _one([_issue(1)])


def test_marks_block_and_work_names():
    """막힘 표지(이슈 #20361)는 닫혔는데 일이 안 끝난 행·인계로 막힌 행의 앞자리, 「진행 중」은 돌아가는 표지의 읽는 이름이다.
    까닭 글 「일하는 중」(`WORKING`)은 판정 글이라 그대로다."""
    assert issuestage.MARKS["block"] == ("block", "막힘", "text")
    assert issuestage.MARKS["work"][1] == "진행 중" and issuestage.WORKING == "일하는 중"


# ── PC 자리 기다림(이슈 #20631) ───────────────────────────────────────────────

_PCW = {"id": 3, "pc": "lg", "mins": 3, "issue_id": 1, "caller": "session", "kind": "esq-test", "repo": "edge", "holders": []}


def _pcw(*a, **kw):
    return _one(*a, pc_waits={1: _PCW}, **kw)


def test_pc_wait_beats_working_and_gate_running():
    r = _pcw([_issue(1, "doing")], [_sess(1, "work", "working", status="시험을 돌리는 중")])
    assert L(r) == ("wait", "lg 자리 기다림 · 3분", ["시험을 돌리는 중"])
    r = _pcw([_issue(1, "doing")], [_sess(1, "work", "quiet", status="조용함 28분")])
    assert L(r) == ("wait", "lg 자리 기다림 · 3분", ["조용함 28분"])
    assert L(_pcw([_issue(1, "doing")], [], [_req(5, 1, "running")])) == ("wait", "lg 자리 기다림 · 3분", [])
    assert L(_one([_issue(1, "doing")], [_sess(1, "work", "working", status="시험을 돌리는 중")], pc_waits={2: _PCW}))[0] == "work"


@pytest.mark.parametrize("make,lead,why", [
    (lambda: _pcw([_issue(1, "doing")], [_sess(1, "wait", "ask", wait_min=17)]), "me", "물음 17분"),
    (lambda: _pcw([_issue(1, "doing")], [], [], {1: 2}), "me", "결정 2건 답 기다림"),
    (lambda: _pcw([_issue(1, "doing")], [_sess(1, "work", "working")], [_req(5, 1, "failed")]), "bad", "머지 실패 · "),
    (lambda: _pcw([_issue(1, "doing")], [_sess(1, "wait", "limit", wait_min=3)]), "bad", "계정 한도"),
])
def test_pc_wait_yields_to_people_and_problems(make, lead, why):
    r = make()
    assert r["lead"] == lead and r["why"].startswith(why), L(r)


def test_pc_wait_of_a_live_session_is_not_replaced_by_the_shipped_code():
    """앞 판이 push 를 기다려도 지금 회차가 기다리는 것이 까닭이다 — 일하는 중과 같은 규칙."""
    code = {"k": "run", "word": "배치 게이트 도는 중", "det": "EdgeSquare 17:20 시작", "none": False,
            "worst": {"k": "run", "fix": ""}}
    row = {"lead": "wait", "why": "lg 자리 기다림 · 3분", "note": [], "pc_wait": "lg 자리 기다림 · 3분", "closed": False,
           "closed_text": "", "stage": {"name": "내보내기"}, "own_code": code}
    assert issuestage.finish(dict(row))["why"] == "lg 자리 기다림 · 3분"
    assert issuestage.finish(dict(row, pc_wait="", why="선행 #7 기다림"))["why"] == "EdgeSquare 17:20 시작"


@pytest.mark.parametrize("running,lead", [(True, "work"), (False, "wait")])
def test_line_words_stand_where_the_pc_wait_stood(running, lead):
    """시험 줄의 글(이슈 #2669)은 `pcwait` 글 자리에 선다 — 도는 시험이면 표지가 일하는 중이다."""
    words = {"text": "시험 줄의 글", "phone": "폰 글", "work": running, "iid": 1}
    r = _one([_issue(1, "doing")], [_sess(1, "work", "working", status="시험을 돌리는 중")], pc_waits={1: words})
    assert L(r) == (lead, "시험 줄의 글", ["시험을 돌리는 중"]) and r["line_words"] == words
    asked = _one([_issue(1, "doing")], [_sess(1, "wait", "ask", wait_min=17)], pc_waits={1: words})
    assert (asked["lead"], asked["why"]) == ("me", "물음 17분")
