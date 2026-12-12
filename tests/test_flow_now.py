"""흐름 행의 `now` 갈래(옛 「지금」 갈래, 이슈 #1214 판 1 Task 1) — `now`(답 기다림·멈춤·돌고 있음)와 `stall`(멈춤 모양) 칸.

판정은 흐름 행 계산 하나에서 하고, 읽는 쪽(이슈 상세 머리 줄 `next_action`, 옛 「지금」 카드도)은 이 칸으로 가르기만 한다."""
import pytest

import flow
from test_flow import NOW, _done_round, _issue, _one, _req, _rows, _sess, _stopped_round, _turn_done  # noqa: F401


def test_live_session_waiting_is_ask():
    r = _one([_issue(1, "doing")], [_sess(1, "wait", "card", status="질문 카드 · 답 기다림 3분")])
    assert (r["now"], r["stall"]) == ("ask", "")


def test_open_decision_without_session_is_ask():
    r = _one([_issue(1, "doing")], [], dcounts={1: 1})
    assert r["now"] == "ask" and r["action"]["kind"] == "answer"


def test_blocked_live_session_is_ask():
    assert _one([_issue(1, "doing")], [_sess(1, "wait", "blocked")])["now"] == "ask"


def test_asked_stopped_round_is_ask():
    r = _one([_issue(1, "doing")], [_stopped_round(1, last_state="blocked")])
    assert r["now"] == "ask"


def test_working_session_is_run_with_status():
    r = _one([_issue(1, "doing")], [_sess(1, "work", "sub", status="하위 작업 기다림 7분째")])
    assert r["now"] == "run" and r["sstatus"] == "하위 작업 기다림 7분째" and (r["n"], r["gen"]) == (1, 1)


def test_quiet_turn_done_live_session_is_run():
    assert _one([_issue(1, "doing")], [_turn_done(1)])["now"] == "run"


def test_cut_round_open_issue_is_stall_cut():
    r = _one([_issue(1, "open")], [_sess(1, "wait", "relaunch", wait_min=600)])
    assert (r["now"], r["stall"], r["bg8"]) == ("stall", "cut", "aaaaaaaa")


def test_doing_round_done_is_stall_next():
    r = _one([_issue(1, "doing")], [_done_round(1)])
    assert (r["now"], r["stall"]) == ("stall", "next") and r["last_at"]      # 회차 끝 시각이 기준


def test_doing_stopped_round_is_stall_stopped():
    assert _one([_issue(1, "doing")], [_stopped_round(1)])["stall"] == "stopped"


def test_doing_without_session_row_is_stall_none():
    r = _one([_issue(1, "doing")], [])
    assert (r["now"], r["stall"], r["last_at"], r["bg8"]) == ("stall", "none", "", "")


def test_open_ended_round_is_not_stall():
    assert _one([_issue(1, "open")], [_done_round(1)])["now"] == ""


def test_doing_with_wait_tag_is_not_stall():
    assert _one([_issue(1, "doing", tags="wait:merge")], [])["now"] == ""


def test_stall_uses_displayed_issue_state_not_chain_rep():
    # #1159 꼴 — 표시 이슈 진행, 대표 상태(가장 늦은 미완 판) 대기
    members = [{"id": 1, "state": "doing", "done_at": None}, {"id": 2, "state": "open", "done_at": None}]
    r = _one([_issue(1, "doing", members=members, rep="open")], [])
    assert r["now"] == "stall" and r["member_ids"] == [1, 2]
    # 표시 이슈가 대기(가장 작은 미완 id)고 뒤 구성원이 진행이면, 그 구성원이 제 id 로 멈춤에 선다(spec §2 「빠짐없이」)
    members2 = [{"id": 3, "state": "open", "done_at": None}, {"id": 4, "state": "doing", "done_at": None}]
    got = _rows([_issue(3, "open", members=members2, rep="doing")], [], member_issues={4: _issue(4, "doing")})
    assert [(r["iid"], r["now"], r["stall"]) for r in got] == [(3, "", ""), (4, "stall", "none")]
    assert got[1]["member_ids"] == [4] and got[1]["action"]["iid"] == 4


def test_free_rows_get_now():
    got = _rows([], [_sess(None, "work", "working", bg="ffff0000aaaa"), _sess(None, "wait", "ask", bg="eeee0000bbbb")])
    assert sorted(r["now"] for r in got) == ["ask", "run"]


def test_back_loc_now():
    # 「지금」 쪽을 걷은 뒤(#20145 판 2) 옛 `back=now` 는 이슈 목록으로 돌아온다 — `/` 는 들머리 302 를 한 번 더 탄다
    assert flow.back_loc({"back": ["now"]}) == "/issues" and flow.back_loc("now") == "/issues"


def test_list_state():
    import sessionlist as sl
    assert sl.list_state(sl.PENDING) == "pending"
    assert sl.list_state(sl.pending_failed(2, "boom")) == "failed"
    assert sl.list_state("") == "ok" and sl.list_state(sl.stale_note(4000, "")) == "ok"


# 머지 축이 살아 있는 진행 이슈(D3) — 머지 큐가 움직이는 중이라 멈춤이 아니다
@pytest.mark.parametrize("st", ["waiting", "approved", "running"])
def test_doing_with_active_merge_is_not_stall(st):
    assert _one([_issue(1, "doing")], [], [_req(9, 1, st)])["now"] == ""


# ── 사슬 구성원 멈춤(머지 전 리뷰 Important 2) ─────────────────────────────────

def _chain(*states):
    return [{"id": i, "state": st, "done_at": None} for i, st in states]


def test_chain_two_doing_members_both_stall():
    got = _rows([_issue(1, "doing", members=_chain((1, "doing"), (2, "doing")))], [],
                member_issues={2: _issue(2, "doing")})
    assert sorted((r["iid"], r["now"]) for r in got) == [(1, "stall"), (2, "stall")]


def test_chain_member_stall_respects_definition():
    members = _chain((1, "open"), (2, "doing"))
    # 기다림 꼬리표
    got = _rows([_issue(1, "open", members=members)], [], member_issues={2: _issue(2, "doing", tags="wait:merge")})
    assert [r["now"] for r in got] == [""]
    # 산 세션(그 구성원 것)
    got = _rows([_issue(1, "open", members=members)], [_sess(2, "work", "sub")], member_issues={2: _issue(2, "doing")})
    assert [r["iid"] for r in got if r["now"] == "stall"] == []
    # 살아 있는 머지
    got = _rows([_issue(1, "open", members=members)], [], [_req(9, 2, "waiting")], member_issues={2: _issue(2, "doing")})
    assert [r["iid"] for r in got if r["now"] == "stall"] == []


def test_chain_member_same_round_as_rep_stalls_once():
    """대표 행이 구성원의 끝난 회차로 이미 멈춤에 섰으면 그 구성원 행을 또 세우지 않는다(같은 bg8)."""
    got = _rows([_issue(1, "doing", members=_chain((1, "doing"), (2, "doing")))], [_done_round(2)],
                member_issues={2: _issue(2, "doing")})
    assert [(r["iid"], r["now"], r["stall"]) for r in got if r["now"] == "stall"] == [(1, "stall", "next")]


def test_flow_screen_rows_unchanged_without_member_issues():
    """차례별 보기(`flow.build`)는 구성원 행을 받지 않는다 — 사슬 하나는 행 하나다."""
    got = _rows([_issue(1, "doing", members=_chain((1, "doing"), (2, "doing")))], [])
    assert [r["iid"] for r in got] == [1]


# ── 팀 모드 보는 사람(머지 전 리뷰 Important 1) ─────────────────────────────────

A, B = 11, 22


def test_team_others_question_card_is_not_my_ask():
    sess = [_sess(1, "wait", "card", status="질문 카드 · 답 기다림 3분")]
    assert _one([_issue(1, "doing")], sess)["now"] == "ask"                                   # 개인 모드 그대로
    assert _one([_issue(1, "doing")], sess, viewer=A, sess_users={1: (100, B)})["now"] == ""
    assert _one([_issue(1, "doing")], sess, viewer=B, sess_users={1: (100, B)})["now"] == "ask"


def test_team_others_cut_round_is_not_my_stall():
    for st in ("open", "doing"):
        sess = [_sess(1, "wait", "relaunch", wait_min=600)]
        assert _one([_issue(1, st)], sess)["now"] == "stall"                                  # 개인 모드 그대로
        assert _one([_issue(1, st)], sess, viewer=A, sess_users={1: (100, B)})["now"] == "", st
        assert _one([_issue(1, st)], sess, viewer=B, sess_users={1: (100, B)})["now"] == "stall", st


def test_team_unowned_doing_issue_stalls_for_everyone():
    assert _one([_issue(1, "doing")], [], viewer=A, sess_users={})["now"] == "stall"


def test_team_member_stall_is_filtered_by_viewer():
    members = _chain((1, "open"), (2, "doing"))
    got = _rows([_issue(1, "open", members=members)], [], member_issues={2: dict(_issue(2, "doing"), owner_user=B)},
                viewer=A, sess_users={})
    assert [r["iid"] for r in got if r["now"] == "stall"] == []


def test_team_others_doing_issue_without_session_is_not_my_stall():
    issue = dict(_issue(1, "doing"), owner_user=B)
    assert _one([issue], [])["now"] == "stall"                                                 # 개인 모드 그대로
    assert _one([issue], [], viewer=A, sess_users={})["now"] == ""
    assert _one([issue], [], viewer=B, sess_users={})["now"] == "stall"
