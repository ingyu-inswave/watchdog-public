"""coord-launch 판정 일곱 단계(이슈 #841 spec 11.5)."""
import ast
import http.server
import inspect
import json
import os
import re
import runpy
import sqlite3
import sys
import threading
import urllib.error
import urllib.request

import pytest

import console
import coord
import dispatch
import issues
import ledger
import sessguard
import tracker
from helpers import LiveConsole, write_session

TABLE_HEAD = ("| 조각 | 합격선 요약 | 의존 | 파일 영역 | 모델 | 상태 |\n"
              "|---|---|---|---|---|---|\n")
WATCHDOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(WATCHDOG, "bin", "coord-launch")
COORD_SID = "cccccccc-1111-4222-8333-944455556666"


def _plan(conn, rows, scope=True):
    """조정 이슈 하나와 조각들 — rows 는 [(제목, 의존 칸 틀, 모델, 상태)]. 의존 칸의 {0} 은
    첫 조각 번호로 채운다. 원장은 API 를 거치지 않고 본문에 바로 쓴다(형식 오류도 실험한다).
    조각마다 합격선 구획을 박는다 — spec 11.3 4단계가 조각마다 issue-scope 를 요구한다(`scope=False`
    면 안 박는다, PF-T12a)."""
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    ids = [tracker.create(conn, t, size="S", parent_id=cid,
                          body=issues.apply_scope("", f"{t} 합격선") if scope else "")
           for t, *_ in rows]
    lines = [f"| #{i} | {t} | {dep.format(*ids)} | claude-home:a | {m} | {s} |"
             for i, (t, dep, m, s) in zip(ids, rows)]
    body = issues._apply_marked("", ledger.BEGIN, ledger.END, ledger.HEAD,
                                TABLE_HEAD + "\n".join(lines))
    tracker.update(conn, cid, body=body)
    return cid, ids


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


# ── 1단계 — 이슈·조각 ────────────────────────────────────────────────────

def test_happy_path_launches_with_ledger_options(conn, _isolate_dispatch_run_claude):
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·max", "대기")])
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 200 and obj["ok"], obj
    assert obj["msg"].startswith("launched · deadbeef") and "조정 발사" in obj["msg"]
    assert len(_isolate_dispatch_run_claude) == 1
    kw = _isolate_dispatch_run_claude[0][1]
    assert (kw["model"], kw["effort"], kw["skip_perms"]) == ("opus", "max", True)
    assert kw["perm_mode"] is None                      # 방향은 do(plan 이 아니다)
    s = tracker.last_launch_session(conn, f1)
    assert (s["auto_next"], s["skip_perms"], s["notify"], s["model"], s["effort"]) == (
        0, 1, 1, "opus", "max")
    for iid in (cid, f1):
        assert any(f"[조정] 하위 이슈 #{f1} 발사(opus·max)" in t for t in _logs(conn, iid)), iid


def test_launch_gate_returns_the_ledger_model_and_effort(conn):
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "sonnet·low", "대기")])
    assert coord.launch_gate(conn, f1) == (True, "", "sonnet", "low")


def test_not_a_fragment_or_closed(conn, _isolate_dispatch_run_claude):
    plain = tracker.create(conn, "일반", size="S")
    code, obj = issues.handle_coord_launch_api(plain, "")
    assert code == 409 and "조정 하위 이슈가 아니다" in obj["msg"]
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    code, obj = issues.handle_coord_launch_api(cid, "")       # 조정 이슈 자신도 조각이 아니다
    assert code == 409 and "조정 하위 이슈가 아니다" in obj["msg"]
    tracker.update(conn, f1, state="done")
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 409 and "닫혔다" in obj["msg"]
    code, obj = issues.handle_coord_launch_api(987654, "")
    assert code == 409 and "없는 이슈" in obj["msg"]
    assert _isolate_dispatch_run_claude == []


@pytest.mark.parametrize("state, said", [
    ("hold", "조정 하위 이슈 #{f} 은 보류 중이다 — 사람이 풀어야 띄운다"),
    ("doing", "조정 하위 이슈 #{f} 은 이미 진행 중이다 — 원장을 맞춰라(멈춘 하위 이슈 재발사는 이 판 밖)"),
    ("done", "#{f} 는 닫혔다"),
])
def test_only_an_open_fragment_launches(conn, _isolate_dispatch_run_claude, state, said):
    """이슈 상태 판정(spec 11.5 1단계 「열려 있고」) — 원장은 「대기」인데 이슈가 보류·진행·닫힘이면 안 띄운다.
    보류를 띄우면 사람이 건 보류를 덮는다(자동 발사는 보류를 안 덮어서 세션은 도는데 상태는 보류로 남는다).
    진행은 이중 발사이거나 멈춘 조각의 재발사(이 판 밖)다."""
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    tracker.update(conn, f1, state=state)
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert (code, obj) == (409, {"ok": False, "msg": said.format(f=f1)})
    assert _isolate_dispatch_run_claude == []
    tracker.update(conn, f1, state="open")             # 반대 상태 — 거절의 원인은 이슈 상태 하나였다
    assert issues.handle_coord_launch_api(f1, "")[0] == 200
    assert len(_isolate_dispatch_run_claude) == 1


TODAY = "2026-10-02"


def _park(conn, iid, until):
    """보관 날짜를 그대로 박는다 — `tracker.archive` 는 오늘 이하를 거절해 경계를 못 만든다."""
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?", (until, iid))
    conn.commit()


def _written(conn, *iids):
    """거절이 아무것도 안 쓰는지 보려는 흔적 — 상태·보관 날짜·로그 줄 수·세션 수."""
    return [(i, tracker.get(conn, i)["state"], tracker.get(conn, i)["archived_until"],
             len(tracker.logs(conn, i)), len(tracker.sessions_for(conn, i))) for i in iids]


def test_an_archived_fragment_is_refused_and_nothing_is_written(conn, monkeypatch,
                                                                _isolate_dispatch_run_claude):
    """최종 리뷰 I-3 — 보관 중인 조각은 안 띄운다. 띄우면 세션은 도는데 조각이 사람 화면(목록·홈·큐)에서 사라진다
    (`issues._handoff_continue` 의 보관 게이트가 적은 「화면에는 없는데 세션은 돈다」 모양 그대로). 다른 자동 발사 자리는
    보관을 저마다 거르고, 보류는 이미 거절한다."""
    monkeypatch.setattr(tracker, "today_str", lambda: TODAY)
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    _park(conn, f1, "2026-10-09")
    before = _written(conn, cid, f1)
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert (code, obj) == (409, {"ok": False,
                                 "msg": f"조정 하위 이슈 #{f1} 은 2026-10-09 까지 보관 중이다 — 사람이 풀어야 띄운다"})
    assert coord.launch_gate(conn, f1) == (False, obj["msg"], "", "")
    assert _isolate_dispatch_run_claude == []
    assert _written(conn, cid, f1) == before
    assert before[1][1:3] == ("open", "2026-10-09")


def test_the_real_archive_call_blocks_a_launch_until_it_is_released(conn, _isolate_dispatch_run_claude):
    """리뷰 재현(repro_retry ④) — `tracker.archive` 로 일주일 보관한 조각은 거절이고, 사람이 보관을 풀면(`unarchive`)
    같은 조각이 뜬다. 거절은 보관 로그 말고는 아무 줄도 더하지 않는다."""
    import datetime as dt
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    until = (dt.date.today() + dt.timedelta(days=7)).isoformat()
    assert tracker.archive(conn, f1, until)
    logs = len(tracker.logs(conn, f1))
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 409 and obj["msg"] == f"조정 하위 이슈 #{f1} 은 {until} 까지 보관 중이다 — 사람이 풀어야 띄운다"
    assert len(tracker.logs(conn, f1)) == logs and tracker.get(conn, f1)["state"] == "open"
    assert _isolate_dispatch_run_claude == []
    assert tracker.unarchive(conn, f1)
    assert issues.handle_coord_launch_api(f1, "")[0] == 200
    assert len(_isolate_dispatch_run_claude) == 1


@pytest.mark.parametrize("until", [TODAY, "2026-10-01", "2000-01-01", "", None],
                         ids=["today", "yesterday", "long-ago", "empty", "null"])
def test_a_fragment_whose_archive_has_ended_or_is_empty_still_launches(
        conn, monkeypatch, _isolate_dispatch_run_claude, until):
    """반대 면 — 보관 경계는 `archive_visible` 과 같다(`archived_until <= 오늘` 이면 돌아온 것). 오늘로 끝나는 보관은 돌아온
    날이라 띄운다. 과거·빈 칸·NULL 도 띄운다."""
    monkeypatch.setattr(tracker, "today_str", lambda: TODAY)
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    _park(conn, f1, until)
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 200 and obj["ok"], obj
    assert len(_isolate_dispatch_run_claude) == 1
    assert tracker.get(conn, f1)["state"] == "doing"


def test_the_archive_boundary_is_the_one_tracker_archive_visible_hides(conn, monkeypatch):
    """게이트와 큐가 같은 날을 「돌아온 날」로 본다 — 내일까지 보관된 조각은 오늘 거절이고 날이 바뀌면(내일) 통과한다.
    `tracker.archive_visible` 이 가리는 행과 게이트가 거절하는 행이 같은 집합이어야 화면과 발사가 어긋나지 않는다."""
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    _park(conn, f1, "2026-10-03")
    for today, hidden in (("2026-10-01", True), ("2026-10-02", True), ("2026-10-03", False), ("2026-10-04", False)):
        monkeypatch.setattr(tracker, "today_str", lambda t=today: t)
        sql, day = tracker.archive_visible()
        visible = bool(conn.execute("SELECT 1 FROM issue WHERE id=?" + sql, (f1, day)).fetchone())
        refused = not coord.launch_gate(conn, f1)[0]
        assert refused == hidden == (not visible), today


def test_the_state_check_comes_before_the_archive_check(conn, monkeypatch):
    """보관 검사는 상태 검사 바로 뒤다 — 보류·진행·닫힘은 보관 중이어도 자기 거절 줄을 말한다."""
    monkeypatch.setattr(tracker, "today_str", lambda: TODAY)
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    _park(conn, f1, "2026-10-09")
    for state, said in (("hold", "보류 중이다"), ("doing", "이미 진행 중이다"), ("done", "닫혔다")):
        tracker.update(conn, f1, state=state)
        ok, why, *_ = coord.launch_gate(conn, f1)
        assert not ok and said in why and "보관" not in why, (state, why)


def test_an_unknown_issue_state_is_refused_too(conn, monkeypatch):
    """`open` 만 띄운다 — 알려진 거절 상태만 막는 것이 아니다. 새 상태가 생기면(지금 `tracker.STATES` 는 넷이다)
    말없이 통과하지 않고 상태를 말하며 거절한다."""
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    real = tracker.get
    monkeypatch.setattr(tracker, "get", lambda c, i: {**real(c, i), "state": "검토"} if i == f1 else real(c, i))
    assert coord.launch_gate(conn, f1) == (False, f"#{f1} 의 상태가 「검토」다 — 「open」만 띄운다", "", "")


def test_a_launched_fragment_is_in_progress_and_a_second_call_is_refused(conn, _isolate_dispatch_run_claude):
    """발사가 성공하면 조각은 진행(`doing`)이 된다. 스텁 레지스트리에는 띄운 세션이 안 보여 5단계 가드는 둘째
    호출을 못 막는다 — 띄운 직후 세션이 레지스트리에 나타나기 전의 창과 같은 모양이다. 여기서 안 막히면 같은
    조각에 둘째 세션이 뜬다."""
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    assert issues.handle_coord_launch_api(f1, "")[0] == 200
    assert tracker.get(conn, f1)["state"] == "doing"
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 409 and "이미 진행 중이다" in obj["msg"]
    assert len(_isolate_dispatch_run_claude) == 1


# ── 2단계 — 원장 ─────────────────────────────────────────────────────────

def test_must_be_waiting_in_the_ledger(conn):
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "계획")])
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 409 and "대기" in obj["msg"]
    stray = tracker.create(conn, "원장에 없는 하위 이슈", size="S", parent_id=cid)
    assert "원장에" in issues.handle_coord_launch_api(stray, "")[1]["msg"]


@pytest.mark.parametrize("state", [s for s in ledger.STATES if s != "대기"])
def test_only_the_waiting_state_launches(conn, _isolate_dispatch_run_claude, state):
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", state)])
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 409 and f"「{state}」" in obj["msg"], obj
    assert _isolate_dispatch_run_claude == []


def test_a_ledger_with_a_format_error_refuses_even_for_a_clean_row(conn, _isolate_dispatch_run_claude):
    """PF-T8d — 손으로 고친 본문은 쓰기 검사를 안 거친다. 오류를 버리고 행만 읽으면 다른 줄의 오류가
    가린 행·의존을 모른 채 띄운다 — 오류가 하나라도 있으면 어느 조각도 안 띄운다."""
    cid, (f1, f2) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기"),
                                 ("하위 이슈2", "—", "opus·high", "대기")])
    body = tracker.get(conn, cid)["body"].replace(ledger.END, "표 밖 설명 글\n" + ledger.END)
    tracker.update(conn, cid, body=body)
    for frag in (f1, f2):
        code, obj = issues.handle_coord_launch_api(frag, "")
        assert code == 409, obj
        assert obj["msg"].startswith("원장 형식 오류 — issue-ledger 로 다시 써라: ")
        assert "표 밖 줄이다" in obj["msg"]
        assert obj["msg"].endswith("(표 5째 줄)")      # 머리 줄 1 · 구분 줄 2 · 두 행 · 그 뒤의 설명 글
    assert _isolate_dispatch_run_claude == []


def test_a_malformed_dependency_cell_is_not_read_as_no_dependency(conn, _isolate_dispatch_run_claude):
    """PF-T8d 의 실제 위험 — 의존 칸이 깨지면 파서는 그 행의 의존을 비워 두고 오류만 낸다. 오류를 버리면
    앞 조각이 안 닫혔는데도 의존 없는 조각으로 읽고 띄운다."""
    cid, (f1, f2) = _plan(conn, [("하위 이슈1", "—", "opus·high", "발사"),
                                 ("하위 이슈2", "#{0}.", "opus·high", "대기")])
    code, obj = issues.handle_coord_launch_api(f2, "")
    assert code == 409 and obj["msg"].startswith("원장 형식 오류") and "의존 칸" in obj["msg"], obj
    assert _isolate_dispatch_run_claude == []


def test_a_coordinator_issue_without_a_ledger_refuses(conn, _isolate_dispatch_run_claude):
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    f1 = tracker.create(conn, "하위 이슈1", size="S", parent_id=cid,
                        body=issues.apply_scope("", "합격선"))
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 409 and obj["msg"].startswith("원장 형식 오류") and "표가 없다" in obj["msg"]
    assert _isolate_dispatch_run_claude == []


# ── 3단계 — 모델 칸·합격선 ───────────────────────────────────────────────

def test_bad_model_cell_refuses(conn):
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·기본", "대기")])
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 409 and "모델" in obj["msg"]


def test_an_empty_model_refuses_even_when_the_parser_stays_silent(conn, monkeypatch,
                                                                  _isolate_dispatch_run_claude):
    """모델 칸 검사는 파서의 오류 보고에 기대지 않는다 — 빈 model 로 띄우면 `_auto_launch` 가 설정 기본값으로
    말없이 떨어져, 승인한 계획과 실제 발사 값이 갈린다."""
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    monkeypatch.setattr(ledger, "parse", lambda text: (
        [ledger.Row(f"#{f1}", f1, "요약", (), ("claude-home:a",), "", "", "대기")], []))
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 409 and "모델 칸이 허용값이 아니다" in obj["msg"]
    assert _isolate_dispatch_run_claude == []


def test_a_fragment_without_a_scope_is_refused(conn, _isolate_dispatch_run_claude):
    """PF-T12a — 조각 세션은 합격선으로 「완료·절단」으로 닫을 일과 `[조각 #N 발견]` 으로 넘길 잔여를 가른다(조각은
    issue-followup 으로 이어가지 못한다, 이슈 #883). 그 기준이 없는 조각, 곧 합격선 없는 조각은 안 띄운다."""
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")], scope=False)
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert (code, obj) == (409, {"ok": False,
                                 "msg": f"조정 하위 이슈 #{f1} 에 합격선이 없다 — issue-scope 로 먼저 박아라"})
    assert _isolate_dispatch_run_claude == []
    # 반대 상태 — 합격선을 박으면 뜬다
    tracker.update(conn, f1, body=issues.apply_scope("", "합격선 한 줄\n- 밖: 나머지"))
    assert issues.handle_coord_launch_api(f1, "")[0] == 200
    assert len(_isolate_dispatch_run_claude) == 1


# ── 4단계 — 의존 ─────────────────────────────────────────────────────────

def test_dependencies_must_be_closed_and_merged(conn, _isolate_dispatch_run_claude):
    cid, (f1, f2) = _plan(conn, [("하위 이슈1", "—", "opus·high", "발사"),
                                 ("하위 이슈2", "#{0}", "opus·high", "대기")])
    code, obj = issues.handle_coord_launch_api(f2, "")
    assert code == 409 and f"#{f1}(안 닫힘)" in obj["msg"]
    tracker.update(conn, f1, state="done")
    rid = tracker.merge_req_create(conn, f1, "b", "초록")
    code, obj = issues.handle_coord_launch_api(f2, "")
    assert code == 409 and "머지 안 됨" in obj["msg"]
    assert _isolate_dispatch_run_claude == []
    tracker.merge_req_mark(conn, rid, "merged", "abc")
    assert issues.handle_coord_launch_api(f2, "")[0] == 200


def test_a_closed_dependency_without_a_merge_request_is_enough(conn):
    """머지 요청이 있던 조각만 머지를 본다 — 요청이 없으면(문서 조각 등) 닫힘으로 충분하다."""
    cid, (f1, f2) = _plan(conn, [("하위 이슈1", "—", "opus·high", "닫힘"),
                                 ("하위 이슈2", "#{0}", "opus·high", "대기")])
    tracker.update(conn, f1, state="done")
    assert issues.handle_coord_launch_api(f2, "")[0] == 200


def test_issue_dep_rows_count_too(conn):
    cid, (f1, f2) = _plan(conn, [("하위 이슈1", "—", "opus·high", "발사"),
                                 ("하위 이슈2", "—", "opus·high", "대기")])
    tracker.add_dep(conn, f2, f1)
    code, obj = issues.handle_coord_launch_api(f2, "")
    assert code == 409 and f"#{f1}(안 닫힘)" in obj["msg"]


def test_launch_refuses_a_draft_dependency(conn, _isolate_dispatch_run_claude):
    """Review Focus 5 — 이슈를 만든 뒤 남은 `안2` 의존은 「아직 이슈가 아니다」."""
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    body = tracker.get(conn, cid)["body"].replace(f"| #{f1} | 하위 이슈1 | — |", f"| #{f1} | 하위 이슈1 | 안2 |")
    body = body.replace(ledger.END, "| 안2 | 나중 | — | claude-home:b | opus·low | 계획 |\n" + ledger.END)
    tracker.update(conn, cid, body=body)
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 409 and "안2" in obj["msg"] and "아직 이슈가 아니다" in obj["msg"]
    assert _isolate_dispatch_run_claude == []


# ── 5단계 — 산 세션 가드 ─────────────────────────────────────────────────

def test_a_live_session_on_the_fragment_refuses(conn, monkeypatch, _isolate_dispatch_run_claude):
    """쉬는 관제소 세션이어도 멈추고 띄우지 않는다. 자동 발사의 가드(`clear_for_launch`)는 그 세션을 정지하고
    통과시키는데, 「대기」 조각에 산 세션이 있는 것 자체가 원장과 어긋난 상태라 사람·조정자가 봐야 한다. 정지가
    잘 먹도록 해 둔다 — 5단계 점검이 없으면 이 세션은 멈추고 새 세션이 뜬다."""
    sid = "aaaaaaaa-1111-4222-8333-944455556666"
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    tracker.add_session(conn, f1, "s", sid, "aaaaaaaa")
    write_session(sessguard.root(), sid, pid=11)          # 쉬는 중(idle)
    alive = {11: "100"}
    monkeypatch.setattr(sessguard, "proc_start", alive.get)
    stops = []

    def stop(bg):
        stops.append(bg)
        alive.pop(11)                                      # 프로세스가 사라진다 — 정지 확인이 통과한다
        return True, "stopped"
    monkeypatch.setattr(dispatch, "stop_session", stop)
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 409 and "aaaaaaaa(쉬는 중)" in obj["msg"]
    assert stops == [] and _isolate_dispatch_run_claude == []


def test_an_unreadable_session_registry_refuses(conn, monkeypatch, tmp_path,
                                                _isolate_dispatch_run_claude):
    """fail-closed(spec 13) — 레지스트리를 못 읽으면 산 세션이 없다고 접지 않고 거절한다."""
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))  # 폴더 아님 = 못 읽음(없음은 빈 목록, #20089)
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 409 and "레지스트리" in obj["msg"]
    assert _isolate_dispatch_run_claude == []


# ── 6·7단계 — 발사와 기록 ────────────────────────────────────────────────

def test_a_refused_launch_line_is_a_409_and_leaves_no_success_log(conn, monkeypatch,
                                                                  _isolate_dispatch_run_claude):
    """`_auto_launch` 가 발사를 못 했으면(여기서는 rc≠0) 줄을 그대로 409 로 싣고 「발사」 로그를 안 남긴다. 조각은
    열린 채라 다시 부를 수 있다 — 진행으로 옮기면 한 번의 실패가 그 조각을 영영 못 띄우게 한다."""
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    stub = dispatch.run_claude                                    # conftest 의 기록 스텁
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **kw: ("n", 1, "boom"))
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 409 and not obj["ok"] and obj["msg"].startswith("launch-failed: rc=1")
    for iid in (cid, f1):
        assert not any("발사(" in t for t in _logs(conn, iid)), iid
    assert tracker.get(conn, f1)["state"] == "open"
    monkeypatch.setattr(dispatch, "run_claude", stub)
    assert issues.handle_coord_launch_api(f1, "")[0] == 200       # 같은 조각이 다시 뜬다
    assert len(_isolate_dispatch_run_claude) == 1


def test_an_account_brake_refusal_tells_the_coordinator_to_call_again(conn, _isolate_dispatch_run_claude):
    """조각 발사는 맡기지 않는다(`acct_park=False`) — 409 줄이 「관제소가 띄운다」고 하면 조정자가 다시 안 불러 조각이 「대기」로
    남는다. 아무것도 안 띄우고 다시 부르라고 말한다(이슈 #20259 최종 리뷰 I2)."""
    import acctroom
    acctroom.publish([{"name": "a1", "weekly_pct": 95, "resets_at": None, "active": True}])
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·max", "대기")])
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 409 and not obj["ok"] and _isolate_dispatch_run_claude == []
    assert obj["msg"] == "launch-held: 계정 여유가 없다(a1 주간 95%, 기준 90%) (맡기지 않았다 — 여유가 돌아온 뒤 다시 불러라)"
    assert tracker.WAIT_ACCT_TAG not in (tracker.get(conn, f1)["tags"] or "").split(",")


def test_a_log_failure_after_the_launch_does_not_turn_the_answer_into_an_error(conn, monkeypatch):
    """세션은 이미 떴다 — 기록 실패를 500 으로 접으면 조정자가 안 떴다고 읽고 다시 부른다."""
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    real = tracker.add_log

    def flaky(c, iid, text, **kw):
        if text.startswith("[조정] 하위 이슈"):
            raise sqlite3.OperationalError("database is locked")
        return real(c, iid, text, **kw)
    monkeypatch.setattr(tracker, "add_log", flaky)
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 200 and obj["ok"]
    assert obj["msg"].startswith("launched") and "로그 기록 실패" in obj["msg"]


def test_a_storage_error_is_a_500(monkeypatch):
    def boom():
        raise sqlite3.Error("database is locked")
    monkeypatch.setattr(issues.tracker, "connect", boom)
    code, obj = issues.handle_coord_launch_api(1, "")
    assert code == 500 and not obj["ok"] and "database is locked" in obj["msg"]


# ── 부르는 쪽 ────────────────────────────────────────────────────────────

def test_only_the_coordinator_or_a_human_may_call(conn, _isolate_dispatch_run_claude):
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    code, obj = issues.handle_coord_launch_api(f1, "bbbbbbbb")      # 칸이 비었다 — 사람 아닌 세션은 거절
    assert code == 403 and obj == {"ok": False, "msg": "현재 이슈 조정 세션이나 사람만 조정 하위 이슈를 띄운다"}
    tracker.coord_slot_set(conn, "", "cccccccc", 1)
    assert issues.handle_coord_launch_api(f1, "bbbbbbbb")[0] == 403
    assert _isolate_dispatch_run_claude == []
    assert issues.handle_coord_launch_api(f1, "cccccccc")[0] == 200
    assert len(_isolate_dispatch_run_claude) == 1


def test_a_human_may_call_while_a_coordinator_is_in_the_slot(conn):
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    tracker.coord_slot_set(conn, "", "cccccccc", 1)
    assert issues.handle_coord_launch_api(f1, "")[0] == 200


# ── 콘솔 라우트 ──────────────────────────────────────────────────────────

def test_launch_route_is_wired(monkeypatch):
    """PF-F16 — 표의 행과 갈래 둘 다 잰다. 접두만 재면 `launch` 갈래가 없어도(404 「모르는 동작이다」) 초록이다."""
    assert console.POST_ROUTES.resolve("POST", "/api/coord/launch") is not None
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    with LiveConsole() as lc:
        status, _h, body = lc.request("POST", "/api/coord/launch?frag=x", {"X-Watchdog-Token": "t0ken"})
        assert (status, json.loads(body)) == (400, {"ok": False, "msg": "frag 가 번호가 아니다"})
        status, _h, body = lc.request("POST", "/api/coord/launch", {"X-Watchdog-Token": "t0ken"})
        assert status == 400 and json.loads(body)["msg"] == "frag 가 번호가 아니다"
        big = "9" * 5000                      # int() 상한(4300자리)을 넘는 숫자도 500 이 아니라 400 이다
        status, _h, body = lc.request("POST", f"/api/coord/launch?frag={big}", {"X-Watchdog-Token": "t0ken"})
        assert status == 400 and json.loads(body)["msg"] == "frag 가 번호가 아니다"


def test_launch_route_passes_the_calling_session_to_the_gate(conn, monkeypatch, _isolate_dispatch_run_claude):
    """호출 세션은 출처 헤더(`X-Watchdog-Session`)가 정한다 — 라우트가 그 값을 안 넘기면 모든 호출자가 사람이
    되어 403 이 사라지는데, 핸들러만 부르는 테스트는 그걸 못 잡는다."""
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    tracker.coord_slot_set(conn, "", "cccccccc", 1)
    hdr = {"X-Watchdog-Token": "t0ken", "X-Watchdog-Src": "cli:coord-launch"}
    with LiveConsole() as lc:
        status, _h, body = lc.request("POST", f"/api/coord/launch?frag={f1}",
                                      {**hdr, "X-Watchdog-Session": "bbbbbbbb"})
        assert status == 403 and json.loads(body)["msg"] == "현재 이슈 조정 세션이나 사람만 조정 하위 이슈를 띄운다"
        assert _isolate_dispatch_run_claude == []
        status, _h, body = lc.request("POST", f"/api/coord/launch?frag={f1}",
                                      {**hdr, "X-Watchdog-Session": "cccccccc"})
        assert status == 200 and json.loads(body)["msg"].startswith("launched")
    assert len(_isolate_dispatch_run_claude) == 1


# ── 판 밖 발사로는 조각을 못 띄운다 ──────────────────────────────────────

def test_a_fragment_is_not_a_spawn_target(conn, _isolate_dispatch_run_claude):
    """PF-T8a — `POST /issues/<조각>/spawn` 이 원장·의존 판정을 비켜 조각을 띄우지 못한다. 다른 문(열림·S·세션
    없음·담당 없음·issue-new 출처)은 전부 통과하는 이슈라, 이 갈래 하나만 거절의 원인이다."""
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    plain_parent = tracker.create(conn, "일반 부모", size="M")
    tracker.set_src("cli", "issue-new", "")
    try:
        frag = tracker.create(conn, "하위 이슈", size="S", parent_id=cid)
        plain = tracker.create(conn, "일반 자식", size="S", parent_id=plain_parent)
    finally:
        tracker.clear_src()
    code, text = issues.handle_spawn_api(frag, "")
    assert code == 409 and "조정 하위 이슈는 coord-launch 로 띄운다" in text and text.startswith("not-launched:")
    assert _isolate_dispatch_run_claude == []
    assert _logs(conn, frag) == []
    # 반대 상태 — 조정 이슈 밑이 아닌 같은 모양의 이슈는 그대로 통과한다
    assert issues._spawn_target_error(conn, tracker.get(conn, plain), "") == ""
    assert issues._spawn_target_error(conn, tracker.get(conn, frag), "").startswith("조정 하위 이슈는 coord-launch 로 띄운다")


# ── bin/coord-launch ─────────────────────────────────────────────────────

def _cli(monkeypatch, capsys, *args, base, token="t0ken"):
    """bin/coord-launch 를 이 프로세스에서 한 번 돌린다 — (종료 코드, stdout, stderr). 스크립트가
    `sys.path` 앞에 제 폴더를 꽂으므로 부를 때마다 되돌린다."""
    monkeypatch.setenv("WATCHDOG_OPS", base)
    monkeypatch.setenv("WATCHDOG_TOKEN", token)
    monkeypatch.setattr(sys, "argv", ["coord-launch", *args])
    monkeypatch.setattr(sys, "path", list(sys.path))
    with pytest.raises(SystemExit) as e:
        runpy.run_path(CLI, run_name="__main__")
    out = capsys.readouterr()
    return e.value.code, out.out, out.err


def test_the_cli_round_trip_launches_and_maps_a_refusal_to_one(conn, monkeypatch, capsys,
                                                               _isolate_dispatch_run_claude):
    """CLI → 라우트 → `handle_coord_launch_api` 왕복. 사람 터미널(세션 환경 없음)이 부른다."""
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    cid, (f1, f2) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기"),
                                 ("하위 이슈2", "#{0}", "opus·high", "대기")])
    with LiveConsole() as lc:
        rc, out, err = _cli(monkeypatch, capsys, str(f2), base=lc.base)
        assert rc == 1 and f"#{f1}(안 닫힘)" in out and err == ""
        assert _isolate_dispatch_run_claude == []
        rc, out, err = _cli(monkeypatch, capsys, f"#{f1}", base=lc.base)     # 원장 표기 `#N` 도 받는다
        assert rc == 0 and out.startswith("launched · deadbeef") and err == ""
    assert len(_isolate_dispatch_run_claude) == 1


def test_the_cli_is_refused_as_a_foreign_session_and_accepted_as_the_coordinator(
        conn, monkeypatch, capsys, _isolate_dispatch_run_claude):
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])
    tracker.coord_slot_set(conn, "", "cccccccc", 1)
    with LiveConsole() as lc:
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "bbbbbbbb-1111-4222-8333-944455556666")
        rc, out, err = _cli(monkeypatch, capsys, str(f1), base=lc.base)
        assert (rc, out, err) == (1, "현재 이슈 조정 세션이나 사람만 조정 하위 이슈를 띄운다\n", "")
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", COORD_SID)
        rc, out, err = _cli(monkeypatch, capsys, str(f1), base=lc.base)
        assert rc == 0 and out.startswith("launched")


@pytest.fixture
def stub():
    """정해 둔 (상태, 본문)을 돌려주고 받은 요청을 적는 최소 관제소."""
    seen = {"status": 200, "body": "{}", "paths": []}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):                       # noqa: N802
            seen["paths"].append(self.path)
            seen["token"] = self.headers.get("X-Watchdog-Token")
            seen["src"] = self.headers.get("X-Watchdog-Src")
            seen["session"] = self.headers.get("X-Watchdog-Session")
            body = seen["body"].encode()
            self.send_response(seen["status"])
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):               # 테스트 출력 오염 방지
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}", seen
    finally:
        srv.shutdown()
        srv.server_close()


def test_the_cli_sends_the_fragment_the_token_and_its_source(stub, monkeypatch, capsys):
    base, seen = stub
    seen["body"] = '{"ok": true, "msg": "launched · deadbeef (조정 발사)"}'
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", COORD_SID)
    assert _cli(monkeypatch, capsys, "903", base=base) == (0, "launched · deadbeef (조정 발사)\n", "")
    assert seen["paths"] == ["/api/coord/launch?frag=903"]
    assert (seen["token"], seen["src"], seen["session"]) == ("t0ken", "cli:coord-launch", "cccccccc")


@pytest.mark.parametrize("status, body, rc, said", [
    (409, '{"ok": false, "msg": "의존이 안 풀렸다 —\\n #5(안 닫힘)"}', 1, "의존이 안 풀렸다 — #5(안 닫힘)"),
    (403, '{"ok": false, "msg": "현재 이슈 조정 세션이나 사람만 조정 하위 이슈를 띄운다"}', 1, "현재 이슈 조정 세션이나 사람만 조정 하위 이슈를 띄운다"),
    (400, '{"ok": false, "msg": "frag 가 번호가 아니다"}', 1, "frag 가 번호가 아니다"),
    (500, '{"ok": false, "msg": "저장소 오류: x"}', 2, "저장소 오류: x"),
    (200, "<html>옛 관제소</html>", 2, "JSON"),
    (404, "<html>없는 경로</html>", 2, "JSON"),
], ids=["409-refused", "403-foreign", "400-bad", "500-storage", "200-not-json", "404-not-json"])
def test_the_cli_exit_code_follows_the_answer(stub, monkeypatch, capsys, status, body, rc, said):
    """4xx 는 관제소가 답한 거절이라 1(stdout 한 줄), 5xx·JSON 아님(옛 관제소에는 이 동작이 없다)은 못
    물어본 것이라 2(stderr) 다."""
    base, seen = stub
    seen["status"], seen["body"] = status, body
    got_rc, out, err = _cli(monkeypatch, capsys, "903", base=base)
    assert got_rc == rc
    if rc == 1:
        assert (out, err) == (said + "\n", "")
    else:
        assert out == "" and said in err


@pytest.mark.parametrize("exc", [TimeoutError("timed out"),
                                 urllib.error.URLError(TimeoutError("timed out"))],
                         ids=["read-timeout", "connect-timeout"])
def test_a_timeout_warns_that_the_console_may_still_be_launching(monkeypatch, capsys, exc):
    """끊은 쪽이 이 스크립트라 관제소는 아직 띄우는 중일 수 있다 — 그대로 다시 부르면 둘째 세션이 뜬다."""
    def late(*a, **kw):
        raise exc
    monkeypatch.setattr(urllib.request, "urlopen", late)
    rc, out, err = _cli(monkeypatch, capsys, "903", base="http://127.0.0.1:9")
    assert rc == 2 and out == "" and "아직 띄우는 중일 수 있다" in err and "세션을 확인" in err


def test_the_cli_cannot_ask_without_a_console_a_token_or_its_arguments(monkeypatch, capsys, tmp_path):
    rc, out, err = _cli(monkeypatch, capsys, "903", base="http://127.0.0.1:9")
    assert rc == 2 and out == "" and "닿지 못했다" in err and "띄우는 중" not in err   # 안 닿았으면 안 띄웠다
    monkeypatch.setenv("HOME", str(tmp_path))                     # ~/.watchdog/token 도 없다
    rc, out, err = _cli(monkeypatch, capsys, "903", base="http://127.0.0.1:9", token="")
    assert rc == 2 and out == "" and "토큰" in err
    for args in ((), ("x",), ("903", "904"), ("#", ), ("9" * 10,), ("-1",), ("９０３",)):
        rc, out, err = _cli(monkeypatch, capsys, *args, base="http://127.0.0.1:9")
        assert rc == 2 and out == "" and "usage" in err, args


# ── 역할 지시문이 인용하는 거절 문구 ─────────────────────────────────────

def test_role_prompt_quotes_refusal_phrases_the_gate_really_says():
    """역할 지시문 「굴리기」는 coord-launch 의 거절 문구를 「」로 인용하고 그 줄대로 고치라고 한다. 판정 쪽
    문구가 바뀌면 조정자가 줄을 지시문의 말과 못 맞춘다 — 지시문이 인용한 말이 `launch_gate` 코드에 그대로
    있어야 한다. 독스트링은 세지 않는다: 거절 줄을 바꿔도 설명 문장에 같은 말이 남아 있으면 이 그물이 안 걸린다."""
    with open(coord.PROMPT_PATH, encoding="utf-8") as f:
        prompt = f.read()
    quoted = [p for line in prompt.splitlines() if line.startswith("  - 「")
              for p in re.findall(r"「([^」]+)」", line.split("→", 1)[0])]
    assert quoted == ["원장 형식 오류", "합격선이 없다", "보류 중이다", "보관 중이다", "이미 진행 중이다",
                      "닫혔다", "위임 처분 요약 뒤에 풀린다", "계정 여유가 없다", "아직 이슈가 아니다"], "지시문의 거절 목록이 바뀌었다 — 이 기대와 launch_gate 를 같이 맞춰라"
    fn = ast.parse(inspect.getsource(coord.launch_gate)).body[0]
    doc = fn.body[0].value if isinstance(fn.body[0], ast.Expr) else None
    literals = [n.value for n in ast.walk(fn)
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and n is not doc]
    import launchgate
    literals.append(launchgate.ACCT_HEAD)  # 계정 여유 거절(이슈 #20259)은 launch_gate 밖 launchgate 가 낸다
    for phrase in quoted:
        assert any(phrase in s for s in literals), f"launch_gate 의 거절 줄에 「{phrase}」가 없다 — 지시문과 판정의 문구가 갈렸다"
