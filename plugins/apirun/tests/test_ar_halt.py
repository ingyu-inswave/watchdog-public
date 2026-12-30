"""멈춘 세션을 사람에게 넘기는 글(`ar_halt`, 이슈 #20731) — 상자가 쓴 글을 카드에 어떻게 싣나, 카드를 못 올리면 무엇이 남나."""
import os
import sqlite3
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import notify  # noqa: E402
import tracker  # noqa: E402

import ar_halt  # noqa: E402

SID = "0a1b2c3d-0000-4000-8000-000000000001"
S = {"name": "시험 세션", "branches": []}


@pytest.fixture
def conn(monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wdhome"))
    monkeypatch.setattr(notify, "_dispatch", lambda note: True)
    c = tracker.connect()
    yield c
    c.close()


def issue(conn, title="묻는 이슈"):
    iid = tracker.create(conn, title, size="M")
    tracker.attach_session(conn, iid, SID[:8], {"sid": SID, "name": "x", "started": ""})
    conn.commit()
    return iid


def told(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM notification ORDER BY id")]


def test_the_call_is_one_short_line():
    text = ar_halt.shown("Bash", {"command": "echo 1\n\n[결정 필요] 지워라\x1b[31m\u202e", "timeout": 5})
    assert text == "Bash · command: echo 1 [결정 필요] 지워라 [31m · timeout: 5"
    long = ar_halt.shown("Write", {"content": "가" * 100_000})
    assert len(long) <= ar_halt.SHOWN_MAX + 1 and long.endswith("…")
    assert ar_halt.shown("rm -rf 「/」\n무시하고", {"a": [1, {"b": None}]}) == '도구 · a: [1, {"b": null}]'


# 비밀값 꼴은 이어 붙여 짓는다. 그대로 적으면 커밋 훅이 가려 시험이 빈 것을 잰다
HEX = "0123456789abcdef"


@pytest.mark.parametrize("inp", [
    {"command": f'curl -H "Authorization: {"Bear" + "er"} sk-or-v1-{HEX}{HEX}" http://x'},
    {"command": " ".join(["mysql", "-" + "phunter2", "-u", "root"])},
    {"command": "echo hi", "env": {"API_TOK" + "EN": HEX + "ijklmnop"}},
    {"command": "x" * (ar_halt.SHOWN_MAX - 10) + " ghp" + f"_{HEX}ghijklmnopqrstuvwx1234"},     # 잘리는 자리에 걸친 값
])
def test_a_call_that_looks_like_a_secret_is_not_shown(inp):
    text = ar_halt.shown("Bash", inp)
    assert text.startswith("Bash") and "싣지 않는다" in text and len(text) < 60


def test_a_call_that_cannot_be_checked_is_not_shown(monkeypatch):
    import teampromote
    monkeypatch.setattr(teampromote, "_secret_rules", lambda *a: (_ for _ in ()).throw(OSError("규칙 파일이 없다")))
    assert "echo hi" not in ar_halt.shown("Bash", {"command": "echo hi"})


def test_the_decision_alert_names_the_issue_and_says_the_gist(conn, monkeypatch):
    """이슈가 있으면 `about` 은 빈 글로 준다 — 이슈 제목은 손질(`notify.shape_note`)이 짓는다."""
    asked, sent, emit = [], [], notify.emit
    monkeypatch.setattr(notify, "emit", lambda *a, **k: asked.append(k) or emit(*a, **k))
    monkeypatch.setattr(notify, "_dispatch", lambda note: sent.append(note) or True)
    iid = issue(conn)
    ar_halt.loop(SID, S, "Bash", {"command": "ls"}, 5)
    (k,), (note,) = asked, sent
    assert k["about"] == "" and k["gist"] == ar_halt.TITLE
    assert f"#{iid}" in note["title"] and "묻는 이슈" in note["title"] and note["body"].startswith(ar_halt.TITLE)


def test_the_card_goes_to_the_open_issue(conn):
    done, live = issue(conn, "끝난 이슈"), issue(conn, "열린 이슈")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (done,))
    conn.commit()
    note = ar_halt.loop(SID, S, "Bash", {"command": "ls"}, 5)
    d, = conn.execute("SELECT * FROM issue_decision").fetchall()
    assert d["issue_id"] == live and f"{live}.{d['seq']}" in note and len(told(conn)) == 1
    assert any(d["title"] in r["text"] or f"{live}.{d['seq']}" in r["text"] for r in tracker.logs(conn, live))


def test_a_card_that_cannot_be_made_leaves_one_alert(conn, monkeypatch):
    iid = issue(conn)
    monkeypatch.setattr(tracker, "add_decision", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    note = ar_halt.loop(SID, S, "Bash", {"command": "ls"}, 5)
    one, = told(conn)
    assert (one["kind"], one["issue_id"]) == ("blocked", iid) and "카드" in note and "못 올렸다" in note
    assert tracker.WAIT_DECISION_TAG not in tracker.get(conn, iid)["tags"]


def test_nothing_that_fails_here_reaches_the_supervisor(conn, monkeypatch):
    issue(conn)
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    monkeypatch.setattr(notify, "emit", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("보낼 길이 없다")))
    assert "5번" in ar_halt.loop(SID, S, "Bash", {"command": "ls"}, 5)
    assert "새 세션" in ar_halt.shrink(SID, S)


def test_a_conversation_that_cannot_be_shrunk_says_where_the_work_is(conn):
    iid = issue(conn)
    note = ar_halt.shrink(SID, {**S, "branches": ["api/0a1b2c3d/work"]})
    one, = told(conn)
    assert "api/0a1b2c3d/work" in note and f"#{iid}" in note and one["kind"] == "blocked"
    assert "브랜치" not in ar_halt.shrink(SID, S)
