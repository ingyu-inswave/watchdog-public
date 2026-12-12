"""stagereplay — 원래 기록을 사건으로 뽑아 굴린 단계 옮김(이슈 #20328 덩어리 ①, 시안 1회차 판단표 15.1 줄마다 하나).

순수 함수라 시계를 읽지 않는다 — 시각 글은 차례만 뜻한다."""
import stagereplay as sr

ISSUE = {"id": 7, "created": "2026-01-01T09:00:00", "done_at": None}


def _roll(issue=None, sev=(), logs=(), reqs=(), decs=(), pans_n=0):
    evs = sr.events(dict(ISSUE, **(issue or {})), list(sev), list(logs), list(reqs), list(decs), pans_n)
    return sr.roll(evs, pans_n)


def _moves(rows):
    """(from, to, kind) 만."""
    return [(f, t, k) for _at, f, t, k, _ref, _left in rows]


def _sev(i, at, kind, detail=""):
    return {"id": i, "at": at, "kind": kind, "detail": detail}


def _log(i, at, text):
    return {"id": i, "at": at, "text": text}


def _req(i, created, state, updated=None, pan=0, repo="claude", finished_at=None):
    return {"id": i, "created": created, "updated": updated or created, "state": state, "pan": pan, "repo": repo,
            "finished_at": finished_at}


def test_create_is_not_yet():
    """만듦 → 시작 전(기록). 첫 줄의 from 은 None."""
    rows = _roll()
    assert rows == [("2026-01-01T09:00:00", None, "시작 전", "create", "issue:7", None)]


def test_launch_is_design_approx_and_merge_repair_launch_skipped():
    """띄움 → 설계(추정). 머지 수리 세션(`merge-…`)은 단계 사건이 아니다."""
    sev = [_sev(1, "2026-01-01T09:05:00", "launch", "merge-fix 12"), _sev(2, "2026-01-01T09:10:00", "auto_launch")]
    evs = sr.events(ISSUE, sev, [], [], [], 0)
    launch = [e for e in evs if e["kind"] == "launch"]
    assert [(e["ref"], e["acc"]) for e in launch] == [("session_event:2", "approx")]
    assert _moves(sr.roll(evs, 0)) == [(None, "시작 전", "create"), ("시작 전", "설계", "launch")]


def test_design_log_is_design():
    rows = _roll(logs=[_log(3, "2026-01-01T10:00:00", "[합격선] 이번 판 …")])
    assert _moves(rows)[-1] == ("시작 전", "설계", "design")
    assert rows[-1][4] == "issue_log:3"


def test_pan_start_is_impl():
    """판 장부 「→ 진행」 → 구현(기록). 다른 상태로 바뀐 판 장부 줄은 사건이 아니다."""
    logs = [_log(1, "2026-01-01T10:00:00", "[판 장부] 판 1: 기다림 → 진행"),
            _log(2, "2026-01-01T11:00:00", "[판 장부] 판 1: 진행 → 끝남")]
    assert _moves(_roll(logs=logs, pans_n=2)) == [(None, "시작 전", "create"), ("시작 전", "구현", "pan_start")]


def test_mr_with_two_pans_left_is_impl():
    """판이 둘 이상 남은 채 머지 등록 → 구현(판 머지 중)."""
    rows = _roll(sev=[_sev(1, "2026-01-01T09:10:00", "launch")], reqs=[_req(40, "2026-01-01T12:00:00", "waiting", pan=1)],
                 pans_n=3)
    assert _moves(rows)[-1] == ("설계", "구현", "mr")
    assert rows[-1][4:] == ("merge_request:40", 3)


def test_merged_with_pans_left_is_impl_loop():
    """남은 판이 있는 머지 초록 → 구현 그대로 — from = to 되돌이 줄(다음 판), 남은 판 수가 준다."""
    logs = [_log(1, "2026-01-01T10:00:00", "[판 장부] 판 1: 기다림 → 진행")]
    reqs = [_req(40, "2026-01-01T12:00:00", "merged", pan=1, finished_at="2026-01-01T12:30:00")]
    rows = _roll(logs=logs, reqs=reqs, pans_n=2)
    assert _moves(rows) == [(None, "시작 전", "create"), ("시작 전", "구현", "pan_start"), ("구현", "구현", "merged")]
    assert rows[-1][0] == "2026-01-01T12:30:00"          # 착지 시각은 merge_progress.finished_at
    assert rows[-1][5] == 1


def test_last_merge_green_is_ship_then_deploy_is_usable():
    """마지막 머지 초록 → 내보내기, 배포 → 쓸 수 있음."""
    reqs = [_req(40, "2026-01-01T12:00:00", "merged", updated="2026-01-01T12:20:00")]
    logs = [_log(9, "2026-01-01T13:00:00", "[배포] 관제소 배포")]
    rows = _roll(sev=[_sev(1, "2026-01-01T09:10:00", "launch")], reqs=reqs, logs=logs)
    assert _moves(rows) == [(None, "시작 전", "create"), ("시작 전", "설계", "launch"), ("설계", "머지", "mr"),
                            ("머지", "내보내기", "merged"), ("내보내기", "쓸 수 있음", "ship")]
    assert rows[3][0] == "2026-01-01T12:20:00"           # finished_at 이 없으면 updated


def test_close_without_merge_is_ended():
    rows = _roll(issue={"done_at": "2026-01-02T09:00:00"}, sev=[_sev(1, "2026-01-01T09:10:00", "launch")])
    assert _moves(rows)[-1] == ("설계", "끝남", "close")
    assert rows[-1][4] == "issue:7"


def test_close_after_merge_without_ship_stays_ship():
    """머지됐는데 안 내보낸 채 닫힘 → 내보내기 그대로(줄 없음)."""
    reqs = [_req(40, "2026-01-01T12:00:00", "merged")]
    rows = _roll(issue={"done_at": "2026-01-02T09:00:00"}, reqs=reqs)
    assert _moves(rows)[-1] == ("머지", "내보내기", "merged")


def test_red_with_same_stage_is_loop():
    """빨강이 단계를 안 바꾸면(머지 그대로) from = to 되돌이 줄."""
    reqs = [_req(40, "2026-01-01T12:00:00", "failed")]
    logs = [_log(5, "2026-01-01T12:10:00", "[머지 실패] 큐 40 · 게이트 빨강")]
    rows = _roll(reqs=reqs, logs=logs)
    assert _moves(rows)[-2:] == [("시작 전", "머지", "mr"), ("머지", "머지", "red")]
    assert rows[-1][4] == "issue_log:5"


def test_cancel_goes_back_to_impl():
    reqs = [_req(40, "2026-01-01T12:00:00", "canceled", updated="2026-01-01T12:05:00")]
    assert _moves(_roll(reqs=reqs))[-1] == ("머지", "구현", "canceled")


def test_reopen_after_end_is_impl():
    issue = {"done_at": "2026-01-02T09:00:00"}
    rows = _roll(issue=issue, sev=[_sev(8, "2026-01-03T09:00:00", "reopen")])
    assert _moves(rows)[-2:] == [("시작 전", "끝남", "close"), ("끝남", "구현", "reopen")]


def test_marks_stay_in_events_but_not_in_roll():
    """표지 사건(결정·한도·세션 뜸과 섬)은 사건 목록에 남고 굴리기는 단계만 낸다."""
    decs = [{"id": 2, "seq": 1, "created": "2026-01-01T10:00:00", "answered_at": "2026-01-01T11:00:00", "deferred_at": None}]
    sev = [_sev(1, "2026-01-01T09:10:00", "launch"), _sev(2, "2026-01-01T09:30:00", "acct_wait")]
    evs = sr.events(ISSUE, sev, [], [], decs, 0)
    kinds = [e["kind"] for e in evs]
    assert {"dec_on", "dec_off", "limit_on", "sess_on", "sess_off"} <= set(kinds)
    assert _moves(sr.roll(evs, 0)) == [(None, "시작 전", "create"), ("시작 전", "설계", "launch")]


def test_space_separated_time_is_normalized():
    rows = _roll(issue={"created": "2026-01-01 09:00:00"})
    assert rows[0][0] == "2026-01-01T09:00:00"
