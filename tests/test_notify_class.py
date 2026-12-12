"""폰 알림 갈래 판정(이슈 #20072) — note 에 `cls`(할 일·내 글에 온 답·크게·확인할 것·소식)와 표지 `slot` 을 싣는다.

갈래는 받는 쪽(웹 푸시 플러그인)이 낱장·카드를 가르는 근거다. 게이트·받는 방식·중요도 판정은 한 줄도 안 바뀐다 —
note 에 키 둘이 더 실릴 뿐이다."""
import datetime

import pytest

import notify
import tracker
from helpers import capture_notes


@pytest.fixture
def sent(monkeypatch):
    return capture_notes(monkeypatch)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _at(minutes_before=0):
    """오늘 10:00(조용시간 밖)에서 `minutes_before` 분 앞 — 날짜는 지금에서 끌어낸다."""
    base = datetime.datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
    return (base - datetime.timedelta(minutes=minutes_before)).isoformat(timespec="seconds")


def _chat(conn, issue_id, created, state="sent"):
    conn.execute(
        "INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,fids,created,state,updated)"
        " VALUES(?,?,?,?,?,?,?,?,?)", (issue_id, "s", "m", "session", "글", "", created, state, created))
    conn.commit()


def _last_id(conn):
    return conn.execute("SELECT MAX(id) FROM notification").fetchone()[0]


# ── phone_class: 순수 함수 ──────────────────────────────────────────────────

def test_phone_class_todo_kinds():
    assert notify.TODO_KINDS == ("merge_fail", "blocked", "decision", "perm_ask", "report_ask", "watch_fail", "recheck")
    for k in notify.TODO_KINDS:
        assert notify.phone_class(k, 3, explicit="", reply=False) == "todo"
        assert notify.phone_class(k, 3, explicit="banner", reply=False) == "todo"
        assert notify.phone_class(k, 3, explicit="", reply=True) == "todo"


def test_phone_class_reply_only_other():
    assert notify.phone_class("other", 3, explicit="", reply=True) == "reply"
    assert notify.phone_class("spawn", 3, explicit="", reply=True) == "check"


def test_phone_class_loud_info_check():
    assert notify.phone_class("spawn", 3, explicit="sound", reply=False) == "loud"
    assert notify.phone_class("merge", 3, explicit="banner", reply=False) == "loud"
    assert notify.phone_class("merge", 3, explicit="digest", reply=False) == "info"
    for k in notify.NOTICE_KINDS + ("other", "notice_digest", "quiet_digest"):
        assert notify.phone_class(k, 3, explicit="", reply=False) == "info"
    assert notify.phone_class("spawn", 3, explicit="", reply=False) == "check"


def test_batch_prio_split():
    assert notify.phone_class("batch", 4, explicit="", reply=False) == "check"
    assert notify.phone_class("batch", 3, explicit="", reply=False) == "info"


def test_cli_kinds_unchanged():
    assert notify.CLI_KINDS == {"": "other", "done": "report_done", "ask": "report_ask"}


# ── emit_detail 이 note 에 싣는다 ───────────────────────────────────────────

def test_classify_other_without_issue_is_info(conn, sent):
    assert notify.emit_detail("other", "회의록 정리 완료", issue_id=None, now=_at(), conn=conn) == (True, "")
    assert sent[0]["cls"] == "info"
    assert sent[0]["slot"] == f"i{_last_id(conn)}"


def test_todo_slot_is_seq(conn, sent):
    assert notify.emit_detail("decision", "결정", issue_id=3, prio=4, now=_at(), conn=conn) == (True, "")
    assert sent[0]["cls"] == "todo"
    assert sent[0]["slot"] == sent[0]["seq"] == f"n{_last_id(conn)}"


def test_reply_within_15_min(conn, sent):
    _chat(conn, 7, _at(10))
    assert notify.emit_detail("other", "답", issue_id=7, now=_at(), conn=conn) == (True, "")
    assert sent[-1]["cls"] == "reply" and sent[-1]["slot"] == "wd.talk.7"

    _chat(conn, 8, _at(16))
    assert notify.emit_detail("other", "답", issue_id=8, now=_at(), conn=conn) == (True, "")
    assert sent[-1]["cls"] == "info" and sent[-1]["slot"] == f"i{_last_id(conn)}"

    _chat(conn, 9, _at(5), state="failed")
    assert notify.emit_detail("other", "답", issue_id=9, now=_at(), conn=conn) == (True, "")
    assert sent[-1]["cls"] == "info"


def test_reply_ignores_later_chat(conn, sent):
    """알림 뒤에 보낸 글은 그 알림이 답한 글이 아니다."""
    _chat(conn, 11, _at(-3))
    assert notify.emit_detail("other", "답", issue_id=11, now=_at(), conn=conn) == (True, "")
    assert sent[-1]["cls"] == "info"


def test_reply_to_me_tolerates_errors():
    class Broken:
        def execute(self, *a, **k):
            raise RuntimeError("db gone")
    assert notify._reply_to_me(Broken(), 7, _at()) is False
    assert notify._reply_to_me(None, None, _at()) is False


def test_loud_when_explicit(conn, sent):
    assert notify.emit_detail("spawn", "발사", issue_id=21, now=_at(), conn=conn) == (True, "")
    assert sent[-1]["cls"] == "check"
    tracker.setting_set(conn, "notify.deliver", "spawn=sound")
    assert notify.emit_detail("spawn", "발사", issue_id=22, now=_at(), conn=conn) == (True, "")
    assert sent[-1]["cls"] == "loud" and sent[-1]["slot"] == f"i{_last_id(conn)}"


def test_emit_batch_prio_split(conn, sent):
    assert notify.emit_detail("batch", "배치", prio=4, now=_at(), conn=conn) == (True, "")
    assert notify.emit_detail("batch", "배치 둘", prio=3, now=_at(), conn=conn) == (True, "")
    assert [n["cls"] for n in sent] == ["check", "info"]


def test_no_slot_without_row(monkeypatch, sent):
    """원장 적재가 실패하면 표지를 안 싣는다 — 갈래는 싣는다(발송은 계속)."""
    def boom(*a, **k):
        raise RuntimeError("no db")
    monkeypatch.setattr(tracker, "connect", boom)
    assert notify.emit_detail("other", "x", now=_at()) == (True, "")
    assert sent[0]["cls"] == "info"
    assert "slot" not in sent[0] and "seq" not in sent[0]


def test_send_test_carries_no_cls(conn, sent):
    """시험 알림은 옛 꼴 그대로다(갈래 없는 note 는 받는 쪽이 옛 동작)."""
    notify.send_test(now=_at(), conn=conn)
    assert "cls" not in sent[0] and "slot" not in sent[0]
