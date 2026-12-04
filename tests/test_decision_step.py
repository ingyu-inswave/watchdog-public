"""결정의 단계 칸(이슈 #1024 spec 5.7) — 세션이 정한 결정을 큰 단계에 붙인다."""
import importlib.machinery
import importlib.util
import json
import os
import sqlite3
import urllib.parse

import pytest

import decisions
import tracker

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _cli():
    p = os.path.join(HERE, "bin", "issue-decided")
    spec = importlib.util.spec_from_loader(
        "issue_decided_step", importlib.machinery.SourceFileLoader("issue_decided_step", p))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def iid():
    conn = tracker.connect()          # conftest 가 DB_PATH 를 임시로 돌려 둔다
    try:
        yield tracker.create(conn, "단계 칸 시험", size="S")
    finally:
        conn.close()


def _rows(iid, title):
    conn = tracker.connect()
    try:
        return [dict(r) for r in tracker.decisions(conn, iid) if r["title"] == title]
    finally:
        conn.close()


def test_steps_are_the_six_big_stages():
    assert tracker.STEPS == ("설계", "계획", "구현", "리뷰", "리포트", "머지")


def test_migration_adds_step_to_an_old_db(tmp_path):
    p = str(tmp_path / "old.db")
    c = sqlite3.connect(p)
    c.executescript(
        "CREATE TABLE issue_decision (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " issue_id INTEGER NOT NULL, log_id INTEGER, seq INTEGER NOT NULL,"
        " title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',"
        " options TEXT NOT NULL DEFAULT '[]', default_opt INTEGER,"
        " default_note TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'open',"
        " answer TEXT NOT NULL DEFAULT '', answer_opt INTEGER, answered_at TEXT,"
        " answered_by TEXT, notified_at TEXT, created TEXT NOT NULL,"
        " carried_from INTEGER, carried_to INTEGER);"
        "INSERT INTO issue_decision (issue_id, seq, title, created)"
        " VALUES (1, 1, '옛 결정', '2026-10-01T09:00:00');")
    c.commit()
    c.close()
    conn = tracker.connect(p)
    try:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(issue_decision)")}
        old = conn.execute("SELECT step FROM issue_decision WHERE title='옛 결정'").fetchone()
    finally:
        conn.close()
    assert "step" in cols
    assert old["step"] == ""                  # 칸이 빠진 옛 기록 — 화면은 「세션이 정한 것 N」


def test_add_decision_rejects_unknown_step(iid):
    conn = tracker.connect()
    try:
        with pytest.raises(ValueError):
            tracker.add_decision(conn, iid, title="t", body="", step="배포")
    finally:
        conn.close()


def test_handle_decided_stores_step(iid):
    code, err, _loc = decisions.handle_decided(iid, {
        "title": ["리뷰 지적으로 방향을 틀었다"], "chose": ["큐를 좁힌다"], "step": ["리뷰"]})
    assert code == 200, err
    (r,) = _rows(iid, "리뷰 지적으로 방향을 틀었다")
    assert r["step"] == "리뷰" and r["answered_by"] == "session-decided"


def test_handle_decided_without_step_stores_empty(iid):
    code, err, _ = decisions.handle_decided(iid, {"title": ["칸 없음"], "chose": ["이 길"]})
    assert code == 200, err
    assert _rows(iid, "칸 없음")[0]["step"] == ""


def test_handle_decided_rejects_unknown_step_and_writes_nothing(iid):
    code, err, loc = decisions.handle_decided(iid, {
        "title": ["모르는 단계"], "chose": ["이 길"], "step": ["배포"]})
    assert code == 400 and loc is None
    assert "설계·계획·구현·리뷰·리포트·머지" in err
    assert _rows(iid, "모르는 단계") == []


def test_cli_parses_step():
    a = _cli().parse_args(["7", "갈림길", "--chose", "이쪽", "--step", "계획"])
    assert a.err == "" and a.step == "계획"
    assert _cli().parse_args(["7", "갈림길", "--chose", "이쪽"]).step == ""


def test_cli_rejects_unknown_step_before_sending(monkeypatch):
    m = _cli()
    a = m.parse_args(["7", "갈림길", "--chose", "이쪽", "--step", "배포"])
    assert "설계·계획·구현·리뷰·리포트·머지" in a.err
    monkeypatch.setattr(m.urllib.request, "build_opener",
                        lambda *x: (_ for _ in ()).throw(AssertionError("보내면 안 된다")))
    assert m.main(["7", "갈림길", "--chose", "이쪽", "--step", "배포"]) == 2


def test_cli_sends_step_field(monkeypatch):
    m = _cli()
    sent = {}

    class _Opener:
        def open(self, req, timeout=None):
            sent["body"] = urllib.parse.parse_qs(req.data.decode())

            class _R:
                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False
            return _R()

    monkeypatch.setattr(m.urllib.request, "build_opener", lambda *x: _Opener())
    monkeypatch.setenv("WATCHDOG_TOKEN", "t")
    assert m.main(["7", "갈림길", "--chose", "이쪽", "--step", "리뷰"]) == 0
    assert sent["body"]["step"] == ["리뷰"]
