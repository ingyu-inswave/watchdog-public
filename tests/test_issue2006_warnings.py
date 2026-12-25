"""관제소 도구 규칙을 관제소 자체로(이슈 #2006 판 2) — 표식·닫기의 두 경고.

① `issue-wait-decision` — 열린 결정이 전부 숫자 기본값(타이머가 닫는 결정)이면 경고 한 줄. 자동 확정은 세션을 다시
   띄우지 않는다. 섞였거나 전부 「없음 — 기다린다」면 조용하다.
② `issue-close` — 저절로는 착지하지 않을 머지 요청(failed·보류 approved)이 남은 채 닫으면 경고 한 줄. 닫기는 막지 않는다. 머지된 요청·취소·해소된
   실패는 세지 않는다.

라이브 DB·알림은 `tests/conftest.py` 의 autouse 가 이미 막는다."""
import importlib.machinery
import importlib.util
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import decisions
import issues
import merge_worker
import tracker
from helpers import capture_notes

TAG = "wait:decision"


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def _quiet_notify(monkeypatch):
    capture_notes(monkeypatch)


def _numeric(conn, iid, title="리포트 위치", opt=1):
    return tracker.add_decision(conn, iid, title=title, body=f"{title} — 1) 가 2) 나",
                                options=["가", "나"], default_opt=opt)


def _waiting(conn, iid, title="화면 눈 승인"):
    return tracker.add_decision(conn, iid, title=title, body=f"{title} — 1) 가 2) 나",
                                options=["가", "나"])


# ── ① 표식 경고 ────────────────────────────────────────────────────────

def test_all_numeric_defaults_warn_on_marker_on(conn):
    iid = tracker.create(conn, "전부 숫자", size="M")
    _numeric(conn, iid)
    _numeric(conn, iid, title="이름", opt=2)
    code, body, loc = decisions.handle_wait_decision(iid, {"on": ["1"], "by": ["session"]})
    assert (code, loc) == (200, "/decisions")
    assert TAG in tracker.get(conn, iid)["tags"].split(",")          # 표식은 그대로 단다
    assert body.startswith("warn: 열린 결정 2건이 모두 숫자 기본값이다")
    assert f"({iid}.1 → 1, {iid}.2 → 2)" in body
    assert f"{batch.DECISION_AUTO_MINUTES}분 뒤 기본값으로 자동 확정" in body
    assert "세션을 다시 띄우지 않는다" in body
    assert f"/issue-answer {iid}.<번호> --session-default" in body
    assert f"/issue-wait-decision {iid} --off" in body
    # 이미 달린 표식을 다시 켜도 같은 경고다(로그는 안 는다)
    n = len(tracker.logs(conn, iid))
    code, again, _ = decisions.handle_wait_decision(iid, {"on": ["1"]})
    assert code == 200 and again == body and len(tracker.logs(conn, iid)) == n


@pytest.mark.parametrize("shape", ["mixed", "all-wait", "boundary"])
def test_no_warning_when_a_person_must_answer(conn, shape):
    iid = tracker.create(conn, shape, size="M")
    if shape == "mixed":
        _numeric(conn, iid)
        _waiting(conn, iid)
    elif shape == "all-wait":
        _waiting(conn, iid)
        _waiting(conn, iid, title="배포 승인")
    else:
        # 경계 결정은 숫자 기본값이 있어도 타이머가 못 닫는다(#1474) — 사람이 답하니 재개가 돈다
        _numeric(conn, iid)
        _numeric(conn, iid, title="이번 판 합격선")
    assert decisions.handle_wait_decision(iid, {"on": ["1"]}) == (200, "", "/decisions")
    assert TAG in tracker.get(conn, iid)["tags"].split(",")


def test_marker_refusals_unchanged(conn):
    iid = tracker.create(conn, "결정 없음", size="M")
    code, body, loc = decisions.handle_wait_decision(iid, {"on": ["1"]})
    assert (code, loc) == (409, None) and body.startswith("열린 결정이 없다")
    _numeric(conn, iid)
    assert decisions.handle_wait_decision(iid, {"on": ["0"]}) == (200, "", "/decisions")   # 끄기는 경고 없음


def _load_wait_cli():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin",
                        "issue-wait-decision")
    loader = importlib.machinery.SourceFileLoader("issue_wait_decision_cli_2006", path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_cli_prints_the_warning_from_the_302_body(conn, monkeypatch, capsys):
    import console
    from helpers import LiveConsole
    cli = _load_wait_cli()
    warned = tracker.create(conn, "전부 숫자", size="M")
    _numeric(conn, warned)
    quiet = tracker.create(conn, "섞임", size="M")
    _numeric(conn, quiet)
    _waiting(conn, quiet)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    with LiveConsole() as c:
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        assert cli.main([str(warned)]) == 0
        out = capsys.readouterr().out
        lines = out.splitlines()
        assert lines[0].startswith(f"표식을 달았다 #{warned}")
        assert lines[1].startswith("warn: 열린 결정 1건이 모두 숫자 기본값이다")
        assert lines[2].startswith("그래도 멈춘다면 이 응답의 마지막 줄을 단독으로 `blocked:")
        assert cli.main([str(quiet)]) == 0
        out = capsys.readouterr().out
        assert "warn:" not in out
        assert out.splitlines()[1].startswith("이 응답의 마지막 줄을 단독으로 `blocked:")
        # 302 의 Location 은 그대로다 — 화면 토글이 따라가는 자리
        code, loc, _ = c.post(f"/issues/{warned}/wait-decision", {"on": "1", "back": "detail"}, token="tok")
        assert (code, loc) == (302, f"/issues/{warned}")


# ── ② 닫기 경고 ────────────────────────────────────────────────────────

def _mark(conn, rid, state):
    tracker.merge_req_mark(conn, rid, state)


def test_close_warns_on_unlanded_requests_and_still_closes(conn):
    iid = tracker.create(conn, "머지 남음", size="M")
    held = tracker.merge_req_create(conn, iid, f"i{iid}-a", "초록")
    _mark(conn, held, "approved")
    conn.execute("UPDATE merge_request SET detail=? WHERE id=?", ("보류: 브랜치가 앞으로 갔다", held))
    conn.commit()
    failed = tracker.merge_req_create(conn, iid, f"i{iid}-b", "초록")
    _mark(conn, failed, "failed")
    code, text = issues.handle_close_api(iid, "끝", no_report="작음", end="완료")
    assert code == 200
    assert tracker.get(conn, iid)["state"] == "done"                 # 경고일 뿐 — 닫혔다
    warn = [ln for ln in text.splitlines() if ln.startswith("warn:")]
    assert len(warn) == 1, text
    w = warn[0]
    assert w.startswith("warn: 저절로는 착지하지 않을 머지 요청 2건이 남은 채 닫았다")
    assert f"큐 {held} i{iid}-a → " in w and " approved" in w
    assert f"큐 {failed} i{iid}-b → " in w and " failed" in w
    assert f"/merge-status --issue {iid}" in w
    assert text.splitlines()[0].startswith(f"closed #{iid}")


@pytest.mark.parametrize("tail, warned", [("", False), (" · 보류 2/3 유지", True)])
def test_close_tells_a_line_wait_from_a_hold(conn, tail, warned):
    """시험 줄에서 기다리기만 하는 요청은 저절로 착지한다(이슈 #2669) — 이어 온 보류가 붙으면 지금처럼 경고한다."""
    iid = tracker.create(conn, "줄에서 기다림", size="M")
    rid = tracker.merge_req_create(conn, iid, f"i{iid}-a", "초록")
    _mark(conn, rid, "approved")
    conn.execute("UPDATE merge_request SET detail=? WHERE id=?", (merge_worker.LINE_WAIT + tail, rid))
    conn.commit()
    code, text = issues.handle_close_api(iid, "끝", no_report="작음", end="완료")
    assert code == 200 and ("warn: 저절로는 착지하지 않을" in text) is warned, text


@pytest.mark.parametrize("state", ["merged", "canceled", "waiting", "running", "approved"])
def test_close_quiet_when_requests_landed_or_canceled(conn, state):
    iid = tracker.create(conn, state, size="M")
    rid = tracker.merge_req_create(conn, iid, f"i{iid}-a", "초록")
    _mark(conn, rid, state)
    code, text = issues.handle_close_api(iid, "끝", no_report="작음", end="완료")
    assert code == 200 and "warn:" not in text
    assert tracker.get(conn, iid)["state"] == "done"


def test_close_quiet_for_failure_superseded_by_a_later_merge(conn):
    """같은 브랜치의 실패 뒤 다시 등록해 머지했으면 그 실패는 해소다 — 다른 이슈로 등록됐어도."""
    iid = tracker.create(conn, "실패 뒤 머지", size="M")
    other = tracker.create(conn, "다시 등록한 이슈", size="M")
    first = tracker.merge_req_create(conn, iid, f"i{iid}-a", "초록")
    _mark(conn, first, "failed")
    again = tracker.merge_req_create(conn, other, f"i{iid}-a", "초록")
    _mark(conn, again, "merged")
    code, text = issues.handle_close_api(iid, "끝", no_report="작음", end="완료")
    assert code == 200 and "warn:" not in text


def test_close_quiet_without_requests(conn):
    iid = tracker.create(conn, "머지 없음", size="M")
    code, text = issues.handle_close_api(iid, "끝", no_report="작음", end="완료")
    assert code == 200 and "warn:" not in text


def test_close_refusals_unchanged_with_unlanded_requests(conn):
    """경고는 닫힌 뒤에만 선다 — 거절(409) 갈래는 그대로이고 경고 줄을 싣지 않는다."""
    iid = tracker.create(conn, "종료 유형 없음", size="M")
    tracker.merge_req_create(conn, iid, f"i{iid}-a", "초록")
    code, text = issues.handle_close_api(iid, "끝", no_report="작음")
    assert code == 409 and "종료 유형(--end)이 없다" in text and "warn:" not in text
    assert tracker.get(conn, iid)["state"] != "done"


def test_issue_close_cli_shows_the_warning_line():
    """`bin/issue-close` 는 내부 계약 줄(bg:·stop-work:·stop-failed:)만 감춘다 — `warn:` 은 보인다."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "issue-close")
    loader = importlib.machinery.SourceFileLoader("issue_close_cli_2006", path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    assert not "warn: 저절로는 착지하지 않을 머지 요청".startswith(mod._INTERNAL)
