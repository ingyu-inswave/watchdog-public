"""다시 챙길 날 아침 08:30 폰 알림(이슈 #20147 작업 7, decisions.md 4.1 규칙 파·4.2 「폰 알림 한 건」·「폰 알림 여럿」).

알림은 가짜 `notify.emit_detail` 로만 잰다 — 폰으로는 아무것도 안 나간다. 날짜는 `remind._recheck(conn, today=…)` 에 넘겨 정하고,
지난 날짜로 걸린 행은 칸에 바로 박는다(`recheck_set` 은 앞날만 받는다).
"""
import json

import pytest

import notify
import recheck
import remind
import tracker
from tests.helpers import new_issue


def _rc(iid, title, until, since, note="", state="open"):
    return {"id": iid, "title": title, "state": state, "archived_until": until, "wait_since": since, "wait_note": note}


def _force(conn, title, until, since="2026-11-25", note=""):
    iid = new_issue(conn, title)
    conn.execute("UPDATE issue SET archived_until=?, wait_since=?, wait_note=? WHERE id=?", (until, since, note, iid))
    conn.commit()
    return iid


def _fake(monkeypatch, result=(True, "")):
    sent = []

    def emit(kind, title, **kw):
        sent.append(dict(kw, kind=kind, title=title))
        return result
    monkeypatch.setattr(notify, "emit_detail", emit)
    return sent


# ── 글 ─────────────────────────────────────────────────────────────────────────

def test_single_and_many_texts():
    today = "2026-12-09"
    one = recheck.notice([_rc(90102, "고객사 나 — 새 버전 전달", "2026-12-09", "2026-11-25", "2주 동안 연락 없으면 끝")], today)
    assert one == {"title": "#90102 챙길 차례 · 고객사 나 — 새 버전 전달", "body": "2주 동안 연락 없으면 끝 · 14일째",
                   "path": "/issues/90102#info", "issue_id": 90102, "refs": {"recheck": {"90102": "2026-12-09"}}}
    bare = recheck.notice([_rc(7, "가", "2026-12-09", "2026-11-25")], today)
    assert bare["body"] == "기다린 지 14일"

    two = recheck.notice([_rc(90114, "고객사 사 — 시험 서버 주소 받기", "2026-12-09", "2026-11-30"),
                          _rc(90102, "고객사 나 — 새 버전 전달", "2026-12-09", "2026-11-25")], today)
    assert two["title"] == "오늘 챙길 이슈 2건"
    # 목록 차례 — 같은 날이면 기다린 첫날이 이른 것이 먼저
    assert two["body"] == "#90102 고객사 나 — 새 버전 전달 / #90114 고객사 사 — 시험 서버 주소 받기"
    assert two["path"] == "/issues#wf-g-me" and two["issue_id"] is None
    assert two["refs"] == {"recheck": {"90102": "2026-12-09", "90114": "2026-12-09"}}

    long = "가" * 30
    many = recheck.notice([_rc(1, long, "2026-12-07", "2026-11-01"), _rc(2, "나", "2026-12-09", "2026-11-01"),
                           _rc(3, "다", "2026-12-08", "2026-11-01"), _rc(4, "라", "2026-12-09", "2026-11-02"),
                           _rc(5, "마", "2026-12-09", "2026-11-03")], today)
    assert many["title"] == "챙길 이슈 5건"                       # 지난 날 것이 섞였다
    assert many["body"] == f"#1 {'가' * 23}… / #3 다 / #2 나 / 그 밖 2건"
    # 앞날 것·닫힌 것·그냥 보관은 담기지 않는다
    assert recheck.notice([_rc(1, "가", "2026-12-10", "2026-11-01"), _rc(2, "나", "2026-12-09", "2026-11-01", state="done"),
                           _rc(3, "다", "2026-12-09", "")], today) is None


# ── 보내기 ──────────────────────────────────────────────────────────────────────

def test_sends_one_card_with_info_url_and_refs(conn, monkeypatch):
    sent = _fake(monkeypatch)
    iid = _force(conn, "고객사 나 — 새 버전 전달", "2026-12-09", note="2주 동안 연락 없으면 끝")
    assert remind._recheck(conn, today="2026-12-09") is True
    assert len(sent) == 1
    n = sent[0]
    assert n["kind"] == "recheck" and n["title"] == f"#{iid} 챙길 차례 · 고객사 나 — 새 버전 전달"
    assert n["url"].endswith(f"/issues/{iid}#info") and n["issue_id"] == iid
    assert n["dedup"] == "recheck:2026-12-09" and n["refs"] == {"recheck": {str(iid): "2026-12-09"}}
    assert tracker.setting_get(conn, recheck.SENT_KEY) == "2026-12-09"


def test_missed_day_is_caught_and_nothing_rings_twice(conn, monkeypatch):
    sent = _fake(monkeypatch)
    tracker.setting_set(conn, recheck.SENT_KEY, "2026-12-08")      # 12-08 에 한 번 보냈다
    old = _force(conn, "어제 담은 것", "2026-12-08")
    a = _force(conn, "놓친 날 것", "2026-12-09")
    b = _force(conn, "오늘 것", "2026-12-10")
    # 12-09 실행은 안 돌았다(꺼짐). 12-10 실행이 12-09·12-10 것을 함께 담는다 — 12-08 것은 이미 담았다
    remind._recheck(conn, today="2026-12-10")
    assert [n["title"] for n in sent] == ["챙길 이슈 2건"]
    assert set(sent[0]["refs"]["recheck"]) == {str(a), str(b)} and str(old) not in sent[0]["refs"]["recheck"]
    # 같은 날 다시 실행 → 안 보낸다
    remind._recheck(conn, today="2026-12-10")
    assert len(sent) == 1
    # 다음 날 → 앞에 담은 것은 챙기지 않았어도 안 든다
    remind._recheck(conn, today="2026-12-11")
    assert len(sent) == 1 and tracker.setting_get(conn, recheck.SENT_KEY) == "2026-12-11"
    c = _force(conn, "다음 날 것", "2026-12-12")
    remind._recheck(conn, today="2026-12-12")
    assert len(sent) == 2 and sent[1]["refs"] == {"recheck": {str(c): "2026-12-12"}}


def test_plain_archive_never_rings(conn, monkeypatch):
    sent = _fake(monkeypatch)
    iid = new_issue(conn, "그냥 보관")
    conn.execute("UPDATE issue SET archived_until='2026-12-09' WHERE id=?", (iid,))
    conn.commit()
    remind._recheck(conn, today="2026-12-09")
    assert sent == []
    assert tracker.recheck_to_notify(conn, "", "2026-12-09") == []


def test_gate_block_still_marks_sent_but_hard_failure_does_not(conn, monkeypatch):
    _force(conn, "이슈", "2026-12-09")
    _fake(monkeypatch, (False, "quiet"))
    remind._recheck(conn, today="2026-12-09")
    assert tracker.setting_get(conn, recheck.SENT_KEY) == "2026-12-09"   # 사람이 고른 막힘 — 다음 날 다시 안 담는다

    tracker.setting_set(conn, recheck.SENT_KEY, "2026-12-08")
    sent = _fake(monkeypatch, (False, ""))
    remind._recheck(conn, today="2026-12-09")
    assert len(sent) == 1 and tracker.setting_get(conn, recheck.SENT_KEY) == "2026-12-08"   # 못 보냄 — 다음 실행이 다시 담는다


@pytest.mark.parametrize("gate", ["burst", "backoff", "dedup"])
def test_system_gate_does_not_mark_sent_so_next_run_retries(conn, monkeypatch, gate):
    """시스템이 막은 것(몰림·간격 늘림·dedup)은 사람이 고른 막힘이 아니다 — 날을 옮기지 않아 다음 실행이 다시 담는다.
    몰림·간격 늘림은 `emit_detail` 이 `(True, 사유)` 로 돌려줘도 폰에는 안 나갔다."""
    iid = _force(conn, "이슈", "2026-12-09")
    tracker.setting_set(conn, recheck.SENT_KEY, "2026-12-08")
    sent = _fake(monkeypatch, (gate != "dedup", gate))
    assert remind._recheck(conn, today="2026-12-09") is False
    assert len(sent) == 1 and tracker.setting_get(conn, recheck.SENT_KEY) == "2026-12-08"
    sent = _fake(monkeypatch)
    assert remind._recheck(conn, today="2026-12-10") is True
    assert sent[0]["refs"] == {"recheck": {str(iid): "2026-12-09"}}
    assert tracker.setting_get(conn, recheck.SENT_KEY) == "2026-12-10"


def test_retry_gates_are_system_gates_but_quiet_is_the_persons():
    import retract
    assert set(remind.RECHECK_RETRY_GATES) == set(retract.SYSTEM_GATES) - {"quiet"}


@pytest.mark.parametrize("gate", ["quiet", "mute"])
def test_person_gate_marks_sent(conn, monkeypatch, gate):
    _force(conn, "이슈", "2026-12-09")
    _fake(monkeypatch, (False, gate))
    assert remind._recheck(conn, today="2026-12-09") is False
    assert tracker.setting_get(conn, recheck.SENT_KEY) == "2026-12-09"


def test_main_runs_recheck_and_survives_its_failure(conn, monkeypatch, capsys):
    """마감 다음 절로 돈다. 터져도 판 장부 점검은 돌고 종료 코드는 마감 절 규칙 그대로다(부수 절)."""
    import pan_check
    ran = []
    monkeypatch.setattr(pan_check, "run", lambda conn, **kw: ran.append("pan") or False)
    monkeypatch.setattr(remind, "_recheck", lambda conn: (_ for _ in ()).throw(RuntimeError("꽝")))
    remind.main()
    assert ran == ["pan"] and "다시 챙길 날 알림 실패" in capsys.readouterr().err


def test_ledger_row_carries_refs_for_retraction(conn):
    """진짜 `emit_detail` 로 원장에 적는다 — 발송처는 루트 conftest(`_isolate_sinks`)가 막는다. `refs` 가 원장에 남아야 거두기가 읽는다."""
    iid = _force(conn, "이슈", "2026-12-09")
    remind._recheck(conn, today="2026-12-09")
    row = conn.execute("SELECT kind, refs, issue_id FROM notification WHERE kind='recheck'").fetchone()
    assert row is not None and row["issue_id"] == iid
    assert json.loads(row["refs"]) == {"recheck": {str(iid): "2026-12-09"}}
