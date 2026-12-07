"""경계 결정은 무응답 기본값으로 닫히지 않는다(이슈 #1474).

합격선·원칙·규칙 예외처럼 판의 범위나 규칙을 정하는 결정(`decisions.is_boundary`)은 숫자 기본값이 있어도
기한 뒤 자동 확정·확정 예고·세션 기본값 진행을 안 받고 사람 답을 기다린다. 세부 결정은 그대로 자동 확정된다.

**양 상태로 잰다** — 경계 결정이 막히는 테스트마다 같은 조건의 세부 결정이 그대로 흐르는 짝을 같은 테스트 안에 둔다.
막는 쪽만 재면 술어가 모든 결정을 막아도 초록이다.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import launchgate
import decisions
import issues
import tracker


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _issue(conn, state="open"):
    tracker.set_src("web", "test_decision_boundary")
    try:
        return tracker.create(conn, "경계 결정 이슈", state=state, size="M")
    finally:
        tracker.clear_src()


def _ago(minutes):
    """지금부터 `minutes`분 전 — 절대 날짜를 안 박는다."""
    return (datetime.datetime.now()
            - datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")


PAST = batch.DECISION_AUTO_MINUTES + 1
WARN = batch.DECISION_WARN_MINUTES + 1
BOUNDARY = "이번 판 합격선"
DETAIL = "시안 캡처 폭"


def _dec(conn, iid, title, ago=PAST, default_opt=1):
    did = tracker.add_decision(conn, iid, title=title, body="b",
                               options=["가", "나"], default_opt=default_opt)
    if ago is not None:
        tracker.mark_decision_notified(conn, did, at=_ago(ago))
    return did


@pytest.mark.parametrize("title", ["이번 판 합격선", "원칙을 적을 자리", "고객사 이름 일치 규칙",
                                   "발사문 기본값 의무의 예외"])
def test_boundary_words_classify(title):
    assert decisions.is_boundary({"title": title, "body": ""})


@pytest.mark.parametrize("title", ["시안 캡처 폭", "fetch 주체", "폰 도착 판정", ""])
def test_detail_titles_are_not_boundary(title):
    assert not decisions.is_boundary({"title": title, "body": ""})


def test_timer_skips_boundary_but_confirms_detail(conn):
    iid = _issue(conn)
    b = _dec(conn, iid, BOUNDARY)
    d = _dec(conn, iid, DETAIL)
    assert batch.apply_decision_defaults() == 1
    assert tracker.get_decision(conn, b)["state"] == "open"
    row = tracker.get_decision(conn, d)
    assert row["state"] == "answered" and row["answered_by"] == "default-auto"
    logs = [r["text"] for r in tracker.logs(conn, iid)]
    assert any(DETAIL in t and "[기본값 적용]" in t for t in logs)
    assert not any(BOUNDARY in t and "[기본값 적용]" in t for t in logs)


def test_no_confirm_warning_for_boundary(conn):
    iid = _issue(conn)
    _dec(conn, iid, BOUNDARY, ago=WARN)
    _dec(conn, iid, DETAIL, ago=WARN)
    sent = []
    n = batch.warn_decision_defaults(
        emit_fn=lambda *a, **k: (sent.append(a[1]), (True, ""))[1])
    assert n == 1
    assert len(sent) == 1 and DETAIL in sent[0]


def _blocked(conn, iid):
    row = tracker.get(conn, iid)
    assert row["state"] == "open"                # 보류는 사람만 세운다(이슈 #20018)
    return launchgate.decision_blocked(conn, row)


def test_overdue_boundary_blocks_issue_detail_does_not(conn):
    """기한 넘긴 경계 결정은 기본값 없는 결정처럼 이슈의 자동 발사를 막는다 — 답 없는 채 다음 발사가 안 뜬다."""
    held = _issue(conn)
    _dec(conn, held, BOUNDARY)
    free = _issue(conn)
    _dec(conn, free, DETAIL)
    batch.apply_decision_defaults()
    batch.hold_undecided_issues(emit_fn=lambda *a, **k: (True, ""))
    assert _blocked(conn, held) and not _blocked(conn, free)
    assert any("경계 결정" in r["text"] and "[발사 차단]" in r["text"]
               for r in tracker.logs(conn, held))


def test_boundary_before_deadline_does_not_block(conn):
    iid = _issue(conn)
    _dec(conn, iid, BOUNDARY, ago=10)
    batch.hold_undecided_issues(emit_fn=lambda *a, **k: (True, ""))
    assert not _blocked(conn, iid)


def test_human_answer_frees_a_boundary_block(conn):
    iid = _issue(conn)
    did = _dec(conn, iid, BOUNDARY)
    batch.hold_undecided_issues(emit_fn=lambda *a, **k: (True, ""))
    assert _blocked(conn, iid)
    code, _msg, _loc = decisions.handle_answer(did, {"opt": "1"})
    assert code == 200
    assert not _blocked(conn, iid)
    batch.hold_undecided_issues(emit_fn=lambda *a, **k: (True, ""))
    assert not _blocked(conn, iid)


def test_closed_issue_boundary_expires_detail_confirms(conn):
    iid = _issue(conn, state="done")
    b = _dec(conn, iid, BOUNDARY)
    d = _dec(conn, iid, DETAIL)
    confirmed, expired = batch.settle_closed_issue_decisions()
    assert (confirmed, expired) == (1, 1)
    assert tracker.get_decision(conn, b)["state"] == "expired"
    assert tracker.get_decision(conn, d)["answered_by"] == "default-auto"


def test_session_default_rejected_for_boundary_allowed_for_detail(conn):
    iid = _issue(conn)
    b = _dec(conn, iid, BOUNDARY, ago=None)
    d = _dec(conn, iid, DETAIL, ago=None)
    code, msg, _ = decisions.handle_answer(b, {"opt": "1", "via": "session-default"})
    assert code == 409 and "issue-wait-decision" in msg
    assert tracker.get_decision(conn, b)["state"] == "open"
    code, _msg, _ = decisions.handle_answer(d, {"opt": "1", "via": "session-default"})
    assert code == 200
    assert tracker.get_decision(conn, d)["answered_by"] == "session-default"


@pytest.mark.parametrize("via, by", [("", "user"), ("session", "user-via-session")])
def test_people_can_still_answer_boundary(conn, via, by):
    iid = _issue(conn)
    did = _dec(conn, iid, BOUNDARY, ago=None)
    code, _msg, _ = decisions.handle_answer(did, {"opt": "1", "via": via, "text": "그대로"})
    assert code == 200
    assert tracker.get_decision(conn, did)["answered_by"] == by


def test_human_bulk_accept_still_closes_boundary(conn):
    """사람이 「모두 제안대로」로 일괄 확정하는 길은 막지 않는다 — 막는 것은 타이머와 세션 기본값뿐이다."""
    iid = _issue(conn)
    b = _dec(conn, iid, BOUNDARY, ago=None)
    d = _dec(conn, iid, DETAIL, ago=None)
    code, obj, _ = decisions.handle_accept_proposals(iid, {"d": [f"{b}:1", f"{d}:1"]})
    assert code == 200 and sorted(obj["ok"]) == sorted([b, d])
    assert tracker.get_decision(conn, b)["answered_by"] == "user"


def test_launch_prompt_names_every_boundary_word():
    """발사문이 세션에게 알리는 낱말과 서버가 가르는 낱말이 어긋나면, 세션은 경계 결정이라 믿고 쓴 제목이
    자동 확정되는 것을 모른다."""
    text = issues._decision_ask("bin", 1)
    line = next(ln for ln in text.splitlines() if "경계 결정" in ln)
    for w in decisions.BOUNDARY_WORDS:
        assert w in line


def _logged(conn, iid, text):
    """세션이 `issue-log` 로 남긴 한 줄을 서버와 같은 파서로 결정 행으로 만든다."""
    p = tracker.parse_decision(text)
    return tracker.add_decision(conn, iid, title=p["title"], body=p["body"],
                                options=p["options"], default_opt=p["default_opt"],
                                default_note=p["default_note"])


def test_boundary_word_cut_off_the_title_still_counts(conn):
    """제목은 첫 `·`·`—` 에서 잘린다 — 「이번 판 범위·합격선」의 제목은 「이번 판 범위」다(독립 리뷰 재현)."""
    iid = _issue(conn)
    did = _logged(conn, iid, "[결정 필요] 이번 판 범위·합격선 — 1) 넓힌다 2) 그대로 · 기본값(답 없으면): 2")
    row = tracker.get_decision(conn, did)
    assert "합격선" not in row["title"] and row["default_opt"] == 2
    tracker.mark_decision_notified(conn, did, at=_ago(PAST))
    assert decisions.is_boundary(row)
    assert batch.apply_decision_defaults() == 0
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_boundary_word_only_in_an_option_is_detail(conn):
    """보기 글에만 든 낱말은 안 센다 — 「1) 기존 규칙대로」는 세부 결정의 보기다."""
    iid = _issue(conn)
    did = _logged(conn, iid, "[결정 필요] 정렬 방향 — 1) 기존 규칙대로 2) 새로 · 기본값(답 없으면): 1")
    assert not decisions.is_boundary(tracker.get_decision(conn, did))


def test_all_default_cli_skips_boundary(monkeypatch):
    """`issue-answer --all-default` 는 via 없이 보내 사람 답으로 기록된다 — 세션이 409 뒤 이 길로 경계 결정을 닫지 못한다."""
    import console
    from helpers import LiveConsole
    from test_decisions import _load_issue_answer_cli
    conn = tracker.connect()
    iid = _issue(conn)
    b = _dec(conn, iid, BOUNDARY, ago=None)
    d = _dec(conn, iid, DETAIL, ago=None)
    conn.close()
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        cli = _load_issue_answer_cli()
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
        assert cli._run_all_default(iid, ("tok", c.base)) == 0
    conn = tracker.connect()
    assert tracker.get_decision(conn, b)["state"] == "open"
    assert tracker.get_decision(conn, d)["state"] == "answered"
    conn.close()


def test_boundary_word_in_the_explanation_is_detail(conn):
    """첫 `—` 뒤 설명에 든 낱말은 안 센다 — 라이브 실측의 세부 결정(방화벽 「영구 규칙」)이 그랬다."""
    iid = _issue(conn)
    did = _logged(conn, iid, "[결정 필요] 143 검토 슬롯 수명 — 슬롯과 함께 firewalld 영구 규칙을 만들었다 — "
                             "1) 남긴다 2) 지운다 · 기본값(답 없으면): 1")
    assert not decisions.is_boundary(tracker.get_decision(conn, did))
