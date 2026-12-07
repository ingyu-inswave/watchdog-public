"""보류 재고(이슈 #1325) — 오래된 보류를 결정으로 묻고, 답을 tick 이 이슈에 옮긴다.

축은 넷이다.
① **묻는가** — 보류인 채 `REVIEW_DAYS` 일을 넘긴 이슈만, 한 번만 묻는다(열린 재고 결정이 있으면 안 묻는다).
② **결정 모양** — 제목 「보류 재고」, 보기 닫기 · 다시 열기 · 현 상태 유지, 기본값 없음(자동 확정 제외).
③ **옮기는가** — 닫기는 절단으로 닫고, 다시 열기는 열림으로, 현 상태 유지는 그 답부터 다시 센다.
④ **사람 손을 안 덮는가** — 답한 뒤 이슈를 손댔으면 옛 답을 적용하지 않는다. 답 없이 손으로 연 이슈를
   「기본값 없는 결정 → 보류」(`batch.hold_undecided_issues`)가 다시 끌어내리지 않는다.

날짜는 절대값을 박지 않는다 — 지금에서 뺀 상대값이다(`tests/test_decision_hold.py` 와 같은 계약).
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import hold_review
import launchgate
import tracker

SILENT = (lambda *a, **k: (True, ""))


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _ago(days):
    return (datetime.datetime.now()
            - datetime.timedelta(days=days)).isoformat(timespec="seconds")


def _hold(conn, days, title="오래된 보류"):
    tracker.set_src("web", "test_hold_review")
    try:
        iid = tracker.create(conn, title, state="hold", size="M")
    finally:
        tracker.clear_src()
    conn.execute("UPDATE issue SET updated=? WHERE id=?", (_ago(days), iid))
    conn.commit()
    return iid


def _answer(conn, did, opt, days_ago=0):
    tracker.answer_decision(conn, did, answer="x", answer_opt=opt, by="user",
                            at=_ago(days_ago))


def test_asks_only_holds_past_the_line(conn):
    old = _hold(conn, hold_review.REVIEW_DAYS + 3)
    young = _hold(conn, hold_review.REVIEW_DAYS - 3)
    n, ids = hold_review.ask(emit_fn=SILENT)
    assert n == 1
    assert tracker.get_decision(conn, ids[0])["issue_id"] == old
    assert tracker.unanswered_decisions(conn, young) == []


def test_open_issue_is_not_asked(conn):
    tracker.set_src("web", "test_hold_review")
    try:
        iid = tracker.create(conn, "열린 이슈", state="open", size="M")
    finally:
        tracker.clear_src()
    conn.execute("UPDATE issue SET updated=? WHERE id=?", (_ago(60), iid))
    conn.commit()
    assert hold_review.ask(emit_fn=SILENT)[0] == 0


def test_archived_hold_is_not_asked(conn):
    iid = _hold(conn, 60)
    future = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?", (future, iid))
    conn.commit()
    assert hold_review.ask(emit_fn=SILENT)[0] == 0


def test_does_not_ask_twice_while_open(conn):
    _hold(conn, 40)
    assert hold_review.ask(emit_fn=SILENT)[0] == 1
    assert hold_review.ask(emit_fn=SILENT)[0] == 0


def test_unanswered_old_question_is_not_stacked(conn):
    """물은 지 한 달이 넘어도 답이 없으면 새로 하나 더 쌓지 않는다 — 열린 물음이 이미 기다린다."""
    _hold(conn, 70)
    _, (did,) = hold_review.ask(emit_fn=SILENT)
    conn.execute("UPDATE issue_decision SET created=? WHERE id=?",
                 (_ago(hold_review.REVIEW_DAYS + 5), did))
    conn.commit()
    assert hold_review.ask(emit_fn=SILENT)[0] == 0


def test_decision_shape(conn):
    iid = _hold(conn, 40)
    _, (did,) = hold_review.ask(emit_fn=SILENT)
    row = tracker.get_decision(conn, did)
    assert row["title"] == hold_review.REVIEW_TITLE
    opts = tracker.decision_options(row)
    assert opts[0].startswith("닫기") and opts[1].startswith("다시 열기")
    assert opts[2].startswith(tracker.STATUS_QUO_PREFIX) and len(opts) == 3
    assert row["default_opt"] is None
    assert row["issue_id"] == iid
    # 묻는 일 자체가 이슈 시계를 밀지 않는다
    assert tracker.get(conn, iid)["state"] == "hold"


def test_one_push_for_many_and_marks_notified(conn):
    _hold(conn, 40, "가")
    _hold(conn, 50, "나")
    sent = []
    n, ids = hold_review.ask(emit_fn=lambda *a, **k: sent.append((a, k)) or (True, ""))
    assert n == 2 and len(sent) == 1
    assert "2건" in sent[0][0][1]
    assert all(tracker.get_decision(conn, d)["notified_at"] for d in ids)


def test_quiet_push_leaves_notified_empty(conn):
    _hold(conn, 40)
    _, (did,) = hold_review.ask(emit_fn=lambda *a, **k: (False, "quiet"))
    assert tracker.get_decision(conn, did)["notified_at"] is None


def test_answer_close_closes_as_cut(conn):
    iid = _hold(conn, 40)
    _, (did,) = hold_review.ask(emit_fn=SILENT)
    _answer(conn, did, hold_review.OPT_CLOSE)
    assert hold_review.apply_answers() == (1, 0, 0)
    row = tracker.get(conn, iid)
    assert row["state"] == "done" and row["end_kind"] == "절단"
    # 멱등 — 다음 tick 은 할 일이 없다
    assert hold_review.apply_answers() == (0, 0, 0)


def test_close_drops_other_open_decisions(conn):
    iid = _hold(conn, 40)
    _, (did,) = hold_review.ask(emit_fn=SILENT)
    other = tracker.add_decision(conn, iid, title="딴 물음", body="딴 물음")
    _answer(conn, did, hold_review.OPT_CLOSE)
    hold_review.apply_answers()
    assert tracker.get_decision(conn, other)["state"] == "dropped"


def test_answer_reopen_opens(conn):
    iid = _hold(conn, 40)
    _, (did,) = hold_review.ask(emit_fn=SILENT)
    _answer(conn, did, hold_review.OPT_REOPEN)
    assert hold_review.apply_answers() == (0, 1, 0)
    assert tracker.get(conn, iid)["state"] == "open"


def test_status_quo_keeps_hold_and_restarts_clock(conn):
    iid = _hold(conn, 60)
    _, (did,) = hold_review.ask(emit_fn=SILENT)
    _answer(conn, did, 3, days_ago=hold_review.REVIEW_DAYS - 2)
    assert hold_review.apply_answers() == (0, 0, 0)
    assert tracker.get(conn, iid)["state"] == "hold"
    assert hold_review.ask(emit_fn=SILENT)[0] == 0        # 답부터 아직 26일
    conn.execute("UPDATE issue_decision SET answered_at=? WHERE id=?",
                 (_ago(hold_review.REVIEW_DAYS + 1), did))
    conn.commit()
    assert hold_review.ask(emit_fn=SILENT)[0] == 1        # 답부터 29일 — 다시 묻는다


def test_human_touch_after_answer_wins(conn):
    iid = _hold(conn, 40)
    _, (did,) = hold_review.ask(emit_fn=SILENT)
    _answer(conn, did, hold_review.OPT_CLOSE, days_ago=1)
    conn.execute("UPDATE issue SET updated=? WHERE id=?", (_ago(0), iid))
    conn.commit()
    assert hold_review.apply_answers() == (0, 0, 0)
    assert tracker.get(conn, iid)["state"] == "hold"


def test_old_answer_does_not_reclose_reheld_issue(conn):
    """닫기로 닫힌 이슈를 사람이 다시 보류로 내려도 옛 답이 또 닫지 않는다."""
    iid = _hold(conn, 40)
    _, (did,) = hold_review.ask(emit_fn=SILENT)
    _answer(conn, did, hold_review.OPT_CLOSE, days_ago=1)
    hold_review.apply_answers()
    tracker.update(conn, iid, state="hold")
    assert hold_review.apply_answers() == (0, 0, 0)
    assert tracker.get(conn, iid)["state"] == "hold"


def test_no_default_means_no_auto_confirm(conn):
    """기본값이 없으니 기한 자동 확정이 「현 상태 유지」로 흘려 보내지 않는다."""
    _hold(conn, 40)
    _, (did,) = hold_review.ask(emit_fn=SILENT)
    conn.execute("UPDATE issue_decision SET created=?, notified_at=? WHERE id=?",
                 (_ago(3), _ago(3), did))
    conn.commit()
    batch.apply_decision_defaults()
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_catalog_wires_the_runner():
    item = batch.CATALOG["hold-review"]
    assert item["action"] == "command"
    assert batch.RUNNERS[item["run"]] is hold_review.run_batch


def test_dry_run_writes_nothing(conn, capsys):
    iid = _hold(conn, 40)
    assert hold_review._main(["hold_review.py", "--dry-run"]) == 0
    assert f"#{iid}" in capsys.readouterr().out
    assert tracker.unanswered_decisions(conn, iid) == []


def test_issue_with_open_decision_is_not_asked(conn):
    """결정 차단 보류처럼 이미 사람 답을 기다리는 물음이 있는 보류에는 하나 더 쌓지 않는다."""
    iid = _hold(conn, 40)
    tracker.add_decision(conn, iid, title="원래 물음", body="원래 물음")
    assert hold_review.ask(emit_fn=SILENT)[0] == 0


def test_manual_reopen_is_not_reheld(conn):
    """답 없이 손으로 연 이슈 — 같은 tick 에서 재고 결정을 거둬 기한 넘긴 결정의 발사 차단이 안 걸린다.
    거두기를 빼면(변이) `hold_undecided_issues` 가 발사를 막는다."""
    iid = _hold(conn, 40)
    _, (did,) = hold_review.ask(emit_fn=SILENT)
    past = _ago(1)
    conn.execute("UPDATE issue_decision SET created=?, notified_at=? WHERE id=?", (past, past, did))
    conn.commit()
    tracker.update(conn, iid, state="open")
    assert hold_review.apply_answers() == (0, 0, 1)
    assert tracker.get_decision(conn, did)["state"] == "dropped"
    batch.hold_undecided_issues(emit_fn=SILENT)
    assert tracker.get(conn, iid)["state"] == "open" and not launchgate.block_marked(conn, iid)
    assert hold_review.apply_answers() == (0, 0, 0)      # 멱등


def test_withdraw_skips_closed_issue(conn):
    """닫힌 이슈의 열린 결정은 `settle_closed_issue_decisions` 몫이라 거두지 않는다."""
    iid = _hold(conn, 40)
    _, (did,) = hold_review.ask(emit_fn=SILENT)
    tracker.update(conn, iid, state="done", end_kind="완료")
    assert hold_review.apply_answers() == (0, 0, 0)
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_claude_owned_reopen_option_says_it_launches(conn):
    iid = _hold(conn, 40)
    conn.execute("UPDATE issue SET owner='claude' WHERE id=?", (iid,))
    conn.commit()
    _, (did,) = hold_review.ask(emit_fn=SILENT)
    assert "세션이 뜬다" in tracker.decision_options(tracker.get_decision(conn, did))[1]


def test_waiting_pan_issue_is_not_reviewed(conn):
    """판 장부에 기다림 판이 있는 보류는 묻지 않는다(이슈 #1779 D3) — 그날 「판 깨우기」가 같은 이슈를 다시 띄운다.
    기다림이 없는 장부 이슈는 종전대로 묻는다."""
    def _ledger(status):
        return ("<!-- 이정표:시작 -->\n## 판 장부\n\n### 판 1/1 — 판\n"
                f"상태: {status}\n<!-- 이정표:끝 -->\n")
    waiting = _hold(conn, 60, title="기다림 판")
    other = _hold(conn, 60, title="진행 판")
    day = (datetime.date.today() + datetime.timedelta(days=9)).isoformat()
    for iid, status in ((waiting, f"기다림 {day} — 조건"), (other, "진행")):
        conn.execute("UPDATE issue SET body=? WHERE id=?", (_ledger(status), iid))
    conn.commit()
    ids = [row["id"] for row, _d, _t in hold_review.candidates(conn)]
    assert waiting not in ids and other in ids


def test_bundled_push_carries_the_decisions_it_covers(conn):
    """묶음 알림은 덮은 결정 번호를 판정 근거(`refs`)로 싣는다 — 해소된 알림 거두기가 읽는다(이슈 #2355)."""
    _hold(conn, 40, "가")
    _hold(conn, 50, "나")
    sent = []
    _, ids = hold_review.ask(emit_fn=lambda *a, **k: sent.append(k) or (True, ""))
    assert sent[0]["refs"] == {"decisions": ids} and len(ids) == 2
