"""콘솔 — 풀 소진 `held` 보고(이슈 #1163 Task 5).

공용 실행기가 후보 계정이 없어 띄우지 못한 일을 `held` 로 보고하면 콘솔은 그 일을 `queued` 로 되돌려
`HELD_RETRY_SEC`(300초) 뒤 다시 내준다. 기록 몫은 부르지 않는다. 관리자 알림은 소진 한 번에 한 번이고, 그 실행기에서
발사 `done` 이 한 번 오면 다음 소진을 또 한 번 알린다. hello·맥박 답의 `pool` 칸이 문턱·끈 계정을 싣는다."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest

import config  # noqa: E402
import executor_api  # noqa: E402
import people  # noqa: E402
import tracker  # noqa: E402
import work  # noqa: E402

HELD = {"held": "pool-exhausted", "resets_at": "2026-10-21T05:30:00+00:00"}


@pytest.fixture
def team(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(work, "_RECORDS", {})


def _shared(conn, *, unattended=1):
    uid = people.add(conn, "bot", role="member")
    admin = people.add(conn, "root", role="admin")
    eid, _tok = people.executor_new(conn, uid, "shared")
    conn.execute("UPDATE executor SET unattended=? WHERE id=?", (unattended, eid))
    conn.commit()
    return eid, admin


def _leased(conn, eid, kind="launch"):
    wid = work.enqueue(conn, kind, {"prompt": "p"}, executor_id=eid, requested_by="1")
    (got,) = work.lease(conn, eid, free=1)
    assert got["id"] == wid
    return wid


def _row(conn, wid):
    return dict(conn.execute("SELECT * FROM work WHERE id=?", (wid,)).fetchone())


def _notes(conn):
    return [dict(r) for r in conn.execute(
        "SELECT title, user_id FROM notification WHERE kind='launch_blocked' ORDER BY id").fetchall()]


def test_held_requeues_after_300s(team, conn):
    eid, _admin = _shared(conn)
    called = []
    work._RECORDS["launch"] = lambda c, row, state, result: called.append(state)
    wid = _leased(conn, eid)
    work.report(conn, eid, wid, "started", {})
    before = work._now()
    row = work.report(conn, eid, wid, "held", HELD)
    after = work._now(work.HELD_RETRY_SEC)
    assert work.HELD_RETRY_SEC == 300
    assert row["state"] == "queued" and not row["lease_until"]
    assert work._plus(before, 300) <= row["not_before"] <= after
    assert json.loads(row["result"]) == HELD
    assert called == []                                          # 기록 몫은 부르지 않는다
    assert work.lease(conn, eid, free=1) == []                   # 그 전에는 내주지 않는다
    assert work.lease(conn, eid, free=1, now=work._plus(row["not_before"], -1)) == []
    (again,) = work.lease(conn, eid, free=1, now=row["not_before"])
    assert again["id"] == wid                                    # 같은 일 번호로 다시


def test_held_on_finished_work_is_ignored(team, conn, capsys):
    eid, _admin = _shared(conn)
    wid = _leased(conn, eid)
    work.report(conn, eid, wid, "done", {"id8": "abcd1234"})
    row = work.report(conn, eid, wid, "held", HELD)
    assert row["state"] == "done" and not row["not_before"]
    assert "보고 무시" in capsys.readouterr().err


def test_exhausted_notice_once_per_episode(team, conn):
    eid, admin = _shared(conn)
    w1 = _leased(conn, eid)
    assert executor_api.report(eid, w1, {"state": "held", "result": HELD}) == {"ok": True, "state": "queued"}
    w2 = _leased(conn, eid, kind="session")
    executor_api.beat(eid, {"proto": 1, "journal": [{"work": w2, "state": "held", "result": HELD}]})
    notes = _notes(conn)
    assert len(notes) == 1 and notes[0]["user_id"] == admin
    assert notes[0]["title"] == "풀 소진, 가장 이른 재설정 10-21 14:30"       # KST
    assert tracker.setting_get(conn, f"pool.exhausted_noted.{eid}")

    conn.execute("UPDATE work SET not_before=NULL WHERE id=?", (w1,))
    conn.commit()
    (got,) = work.lease(conn, eid, free=1)
    executor_api.report(eid, got["id"], {"state": "done", "result": {"id8": "abcd1234", "account": "acct-a"}})
    assert tracker.setting_get(conn, f"pool.exhausted_noted.{eid}") == ""

    w3 = _leased(conn, eid)
    executor_api.report(eid, w3, {"state": "held", "result": {"held": "pool-exhausted", "resets_at": None}})
    notes = _notes(conn)
    assert len(notes) == 2 and notes[1]["title"] == "풀 소진, 재설정 시각 모름"


def test_non_launch_done_keeps_episode(team, conn):
    eid, _admin = _shared(conn)
    executor_api.report(eid, _leased(conn, eid), {"state": "held", "result": HELD})
    wid = work.enqueue(conn, "command", {"cmd": "x"}, executor_id=eid, requested_by="1")
    work.lease(conn, eid, free=0)
    executor_api.report(eid, wid, {"state": "done", "result": {}})
    assert tracker.setting_get(conn, f"pool.exhausted_noted.{eid}")


def test_pool_reply_on_hello_and_beat(team, conn):
    eid, _admin = _shared(conn)
    want = {"five_hour_max": 80.0, "seven_day_max": 90.0, "off": [], "unattended": True}
    assert executor_api.hello(eid, {"proto": 1})["pool"] == want
    tracker.setting_set(conn, "pool.five_hour_max", "70")
    tracker.setting_set(conn, "pool.seven_day_max", "85.5")
    tracker.setting_set(conn, f"pool.off.{eid}", json.dumps(["acct-b", "acct-a"]))
    want = {"five_hour_max": 70.0, "seven_day_max": 85.5, "off": ["acct-b", "acct-a"], "unattended": True}
    assert executor_api.hello(eid, {"proto": 1})["pool"] == want
    assert executor_api.beat(eid, {"proto": 1})["pool"] == want


def test_pool_reply_tolerates_bad_settings(team, conn):
    eid, _admin = _shared(conn, unattended=0)
    tracker.setting_set(conn, "pool.five_hour_max", "많이")
    tracker.setting_set(conn, f"pool.off.{eid}", "{깨짐")
    got = executor_api.hello(eid, {"proto": 1})["pool"]
    assert got == {"five_hour_max": 80.0, "seven_day_max": 90.0, "off": [], "unattended": False}
    tracker.setting_set(conn, f"pool.off.{eid}", json.dumps(["ok-name", 3, ""]))
    assert executor_api.beat(eid, {"proto": 1})["pool"]["off"] == ["ok-name"]
