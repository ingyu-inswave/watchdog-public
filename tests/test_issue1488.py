"""이슈 #1488 — `bin/issue set --state done`(POST /api/issues/<id> 부분 갱신)은 닫기 길이 아니다.

닫기 게이트(리포트 0건 거절·미응답 결정 409·종료 유형·판 밖 등록 물음 경고)는 `issue-close`
(`handle_close_api`)에만 산다. 부분 갱신이 `state=done` 을 그대로 `tracker.update` 에 넘기면 그
게이트 전부를 건너뛰었다(재현: 리포트 0건·미응답 결정 1건 이슈가 200 으로 done). 그래서 API 는
열린 이슈를 done 으로 바꾸는 요청을 400 으로 거절하고 `issue-close … --end …` 를 안내한다.

변이 방향도 잰다 — done 이 아닌 상태 전이, 이미 done 인 이슈의 재요청(멱등), done 에서 되여는
요청은 종전대로 통과한다.
"""
import json
import os

import pytest

import issues
import tracker

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def _report(conn, iid):
    conn.execute("INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)",
                 (iid, "결과 리포트", 1, "2026-11-05T00:00:00"))
    conn.commit()


def _decision(conn, iid):
    text = "[결정 필요] 시험 결정 — 1) 가 2) 나 · 기본값(답 없으면): 1"
    issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, text), text)
    conn.commit()


def _err(text):
    return json.loads(text)["error"]


def test_api_done_rejected_without_report_or_decision_answer(conn):
    """재현 그대로 — 리포트 0건·미응답 결정 1건. 고치기 전엔 200 으로 done 이 됐다."""
    iid = tracker.create(conn, "게이트 우회 재현", size="S")
    _decision(conn, iid)
    code, text = issues.handle_api_update(iid, _form(state="done"))
    assert code == 400
    row = tracker.get(conn, iid)
    assert row["state"] == "open"
    assert row["end_kind"] == ""
    msg = _err(text)
    assert f"issue-close {iid}" in msg
    assert "--end" in msg


def test_api_done_rejected_even_when_gates_would_pass(conn):
    """리포트가 있고 결정도 없어도 거절한다 — 부분 갱신에는 종료 유형을 받을 칸이 없고,
    닫기 게이트를 두 벌 두면 갈라진다(정본 길은 issue-close 하나)."""
    iid = tracker.create(conn, "게이트를 다 채운 이슈", size="S")
    _report(conn, iid)
    code, _text = issues.handle_api_update(iid, _form(state="done"))
    assert code == 400
    assert tracker.get(conn, iid)["state"] == "open"


@pytest.mark.parametrize("start", ["doing", "hold"])
def test_api_done_rejected_from_any_open_state(conn, start):
    iid = tracker.create(conn, "진행 중 이슈", size="S")
    tracker.update(conn, iid, state=start)
    code, _text = issues.handle_api_update(iid, _form(state="done"))
    assert code == 400
    assert tracker.get(conn, iid)["state"] == start


def test_api_done_rejection_applies_nothing_else(conn):
    """같은 요청에 실린 다른 필드·dep 도 적용하지 않는다 — 형식 검증을 먼저 끝내고 적용한다는
    handle_api_update 계약 그대로(일부만 커밋된 채 400 을 내지 않는다)."""
    iid = tracker.create(conn, "옛 제목", size="S")
    dep_id = tracker.create(conn, "선행", size="S")
    code, _text = issues.handle_api_update(
        iid, _form(state="done", title="새 제목", dep=str(dep_id)))
    assert code == 400
    row = tracker.get(conn, iid)
    assert (row["state"], row["title"]) == ("open", "옛 제목")
    assert not conn.execute("SELECT 1 FROM issue_dep WHERE issue_id=?", (iid,)).fetchall()


def test_api_done_on_already_done_issue_is_idempotent(conn):
    """이미 done 인 이슈에 같은 값을 다시 보내는 것은 닫기가 아니다 — issue-close 의 재시도와
    같은 이유로 막지 않는다(다른 필드를 함께 고치는 요청이 깨지지 않게)."""
    iid = tracker.create(conn, "닫힌 이슈", size="S")
    tracker.update(conn, iid, state="done", end_kind="완료")
    code, text = issues.handle_api_update(iid, _form(state="done", title="고친 제목"))
    assert code == 200
    row = tracker.get(conn, iid)
    assert (row["state"], row["title"], row["end_kind"]) == ("done", "고친 제목", "완료")


@pytest.mark.parametrize("to", ["open", "doing", "hold"])
def test_api_non_done_transitions_still_pass(conn, to):
    iid = tracker.create(conn, "상태 바꾸기", size="S")
    if to == "open":
        tracker.update(conn, iid, state="done")      # 되열기 — done → open
    code, _text = issues.handle_api_update(iid, _form(state=to))
    assert code == 200
    assert tracker.get(conn, iid)["state"] == to


def test_close_api_is_still_the_way_to_close(conn):
    """안내한 길이 실제로 닫는다 — 리포트를 붙이고 --end 를 주면 issue-close 가 done 으로 만든다."""
    iid = tracker.create(conn, "정본 길로 닫기", size="S")
    _report(conn, iid)
    code, _text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 200
    row = tracker.get(conn, iid)
    assert (row["state"], row["end_kind"]) == ("done", "완료")


def test_cli_help_does_not_offer_done():
    """`bin/issue set --state` 도움말이 done 을 선택지로 내세우지 않고 issue-close 를 가리킨다."""
    with open(os.path.join(WD, "bin", "issue"), encoding="utf-8") as f:
        src = f.read()
    assert '"open|doing|hold|done"' not in src
    assert "[--state open|doing|hold|done]" not in src
    assert "issue-close" in src
