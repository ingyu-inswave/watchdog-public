"""스스로 승인한 조각의 「보류 풀림 기다림」(이슈 #20306).

이슈 조정자가 스스로 승인한 조각(`disposition.approve` — 부모가 조정 이슈, 표식 `hold:no-launch`·`위임대기`)은 사람이 띄울 판도
판정할 차례도 아니다. 위임 처분 요약 뒤 보류가 풀리면 이슈 조정자가 띄운다. 머리·진단·계보 카드·내 할 일이 그 말로 서고,
띄우기 단추와 판정 단추를 세우지 않는다. 부모 없는 「등록만」 이슈와 손으로 단 `hold:no-launch` 는 그대로다."""
import re

import pytest

import chain_state
import diagnose
import disposition
import flow
import flow_view
import issues
import merge_queue
import next_view as nv
import preflight
import sessguard
import sessionlist
import todos
import todos_model
import tracker

TAGS = f"{tracker.NO_LAUNCH_TAG},{tracker.DISPOSE_HOLD_TAG}"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    monkeypatch.setattr(issues, "repo_facts", lambda conn, row, rows=None: (None, []))
    monkeypatch.setattr(sessguard, "proc_start", {}.get)
    monkeypatch.setattr(preflight, "extract_resources", lambda body: [])
    nv._UNREACH.clear()


def _frag(conn, cid=None, title="로그 화면 정렬"):
    """자가 승인과 같은 출처(`disposition.SRC_KIND`·`APPROVE_KIND`)를 심고 조각을 만든다."""
    cid = cid or tracker.create(conn, "큰 일", size="L", tags=tracker.COORD_TAG)
    tracker.set_src(disposition.SRC_KIND, disposition.APPROVE_KIND, "cccccccc")
    try:
        fid = tracker.create(conn, title, size="M", parent_id=cid, tags=TAGS)
    finally:
        tracker.clear_src()
    return cid, fid


def test_chip_is_an_info_row_not_a_verdict_or_a_manual_launch(conn):
    _cid, fid = _frag(conn)
    assert tracker.triage_chip(tracker.get(conn, fid), [], []) == ("wait", tracker.COORD_HOLD_WORD)
    reg = tracker.create(conn, "등록만 이슈", size="S", tags=TAGS)          # 부모 없음 — 판정할 차례 그대로
    assert tracker.triage_chip(tracker.get(conn, reg), [], []) == ("untriaged", "위임 처분 요약 대기")
    # 부모를 나중에 단 「등록만」 이슈 — 출처가 자가 승인이 아니라 판정할 차례 그대로다(리뷰 지적)
    plain = tracker.create(conn, "원 이슈", size="M")
    tracker.set_src(disposition.SRC_KIND, "등록만", "cccccccc")
    try:
        reg2 = tracker.create(conn, "등록만 뒤 부모 지정", size="S", tags=TAGS, parent_id=plain)
    finally:
        tracker.clear_src()
    assert tracker.triage_chip(tracker.get(conn, reg2), [], []) == ("untriaged", "위임 처분 요약 대기")
    hand = tracker.create(conn, "손 표식", size="S", tags=tracker.NO_LAUNCH_TAG, owner="claude")
    assert tracker.triage_chip(tracker.get(conn, hand), [], []) == ("mine", "사람이 띄울 판")


def test_chain_turn_says_the_coordinator_launches_it(conn):
    _cid, fid = _frag(conn)
    t = chain_state.kind_of(conn, tracker.get(conn, fid), live=set())
    assert t["kind"] == "held" and t["word"] == tracker.COORD_HOLD_WORD
    assert t["why"] == "위임 처분 요약 뒤 보류가 풀리면 이슈 조정자가 띄운다"


def test_reason_line_tells_whether_the_summary_has_shown_it(conn):
    cid, fid = _frag(conn)
    row = tracker.get(conn, fid)
    why = nv.coord_hold_reason(conn, row, tracker.logs(conn, fid))
    assert why.startswith(f"#{cid} 의 이슈 조정자가 ") and "에 스스로 승인했다. " in why
    assert "다음 위임 처분 요약에 실리고 그다음 요약 때 보류가 풀린다 — 풀리면 이슈 조정자가 띄운다" in why
    tracker.set_src(disposition.BATCH_SRC, "dispose-digest", "")
    try:
        tracker.add_log(conn, fid, f"{disposition.REPORT_HEAD} 12-11 위임 처분 요약에 실었다")
    finally:
        tracker.clear_src()
    at = tracker.logs(conn, fid)[0]["at"]
    why = nv.coord_hold_reason(conn, row, tracker.logs(conn, fid))
    assert f"{at[5:10]} 위임 처분 요약에 실렸고 다음 요약 때 보류가 풀린다" in why


def test_head_has_the_new_words_and_no_launch(conn):
    _cid, fid = _frag(conn)
    line, fold, _out = nv.render_head_for(conn, fid, token="T")
    first = re.search(r'<span class="dg-f">(.*?)</span>', line).group(1)
    assert first == diagnose.COORD_WAIT_FIRST == "보류 풀림 기다림 — 이슈 조정자가 띄울 하위 이슈"
    assert "스스로 승인했다" in line and "사람이 띄울 판" not in line
    assert "data-launch" not in line and "띄우기</button>" not in line
    assert fold == ""


def test_todos_row_opens_the_fragment_without_verdict_or_close(conn):
    _cid, fid = _frag(conn)
    rows = [m for m in todos_model.mine_issues(conn)["rows"] if m["iid"] == fid]
    assert rows and rows[0]["why"] == tracker.COORD_HOLD_WORD
    html = todos._mine_row(rows[0], None, token="T")
    assert f'/issues/{fid}?back=/todos"' in html and "판정" not in html
    assert "data-close" not in html and 'data-sw="close"' not in html
    assert "할 것은 없다" in html


def test_fragment_waiting_on_a_dep_has_no_launch_either(conn):
    cid, first = _frag(conn)
    _cid, fid = _frag(conn, cid, title="뒤 하위 이슈")
    assert tracker.add_dep(conn, fid, first) is None
    line, fold, _out = nv.render_head_for(conn, fid, token="T")
    assert "data-launch" not in line and "띄우기</button>" not in line and fold == ""


def test_work_tab_keeps_the_fragment_waiting_and_not_in_my_turn(conn):
    cid, fid = _frag(conn)
    rows = flow.build(conn)[0]
    assert {r["iid"]: r["bucket"] for r in rows} == {cid: "wait", fid: "wait"}   # 내 차례(`me`)가 아니다. 열린 이슈라 제 행이다(이슈 #20653)
    html = flow_view.render_page("T")
    assert re.search(rf'data-ids="[^"]*\b{fid}\b', html) and "내 차례 보류" not in html
