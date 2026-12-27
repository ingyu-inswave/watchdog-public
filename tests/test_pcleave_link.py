"""이슈 #20676 판 7 task 4 — 빼기가 진짜 다리와 문과 새 프로세스로 끝까지 가나. systemd 와 ssh 만 대역이다(`test_pclink`)."""
import os
import subprocess
import sys
import time

import dbdoor
import gather
import mirror
import pcleave
import pclink
import pcs
import pytest
import sessguard
import tracker
from test_pclink import asked, form, home, leaving, outside, permit, site, sysd, table  # noqa: F401 — 픽스처

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _heard(name):
    os.makedirs(os.path.join(mirror.root(), name))


@pytest.mark.parametrize("loop", [False, True])
def test_the_last_worker_takes_the_door_with_it_unless_the_loopback_needs_it(home, site, sysd, table, outside, monkeypatch, loop):  # noqa: F811
    site(loop)
    monkeypatch.setattr(pclink, "_let_go", lambda *a: "")
    for name in ("w1", "w2"):
        table.put(name)
        _heard(name)
    assert pclink.ensure() == "" and sysd.up() == {u for u in pclink.units() if loop or u != pclink.units()[1]} and sessguard.has_far()
    pcleave.start(table.conn, "w1", now=1)
    pcleave.go()
    assert pclink.link_unit("w1") not in sysd.up() and pclink.link_unit("w2") in sysd.up() and sessguard.has_far()
    pcleave.start(table.conn, "w2", delete=True, now=1)
    pcleave.go()
    door, loopback = pclink.units()[:2]
    assert sysd.up() == ({door, loopback} if loop else set()) and (home / "run" / dbdoor.ON_MARK).exists() is loop and not sessguard.has_far()
    assert [(r["name"], r["jobs"], r["leaving"]) for r in pcs.rows(table.conn)] == [("w1", "run", "")]
    assert pclink.ensure() == "" and not any("w1" in u or "w2" in u for u in sysd.up()), "다음 점검이 다시 놓지 않는다"


def test_the_button_s_own_process_does_it(home, sysd, table, outside):  # noqa: F811
    """세션을 맡은 적도 허가를 준 적도 없는 PC 는 안 닿아도 빠진다."""
    table.put("w1", ssh="me@192.0.2.1")
    assert pclink.ensure() == ""
    pcleave.start(table.conn, "w1", now=1)
    env = {**os.environ, "WATCHDOG_PC_SSH": "/bin/false"}
    p = subprocess.run([sys.executable, os.path.join(WD, "pcleave.py"), "go"], env=env, capture_output=True, text=True, timeout=100)
    assert (p.returncode, p.stderr) == (0, "") and not sysd.up()
    assert (pcs.get(table.conn, "w1")["jobs"], pcs.get(table.conn, "w1")["leaving"]) == ("run", "")


@pytest.mark.parametrize("force", [True, False])
def test_dropping_by_force_leaves_the_permit_where_ssh_still_works(leaving, monkeypatch, force):  # noqa: F811
    """다리는 죽었는데 ssh 는 된다. 묵은 허가가 끊긴 PC 의 옛 세션을 세워 두므로 지우면 그것이 다시 돈다. 세션이 모두 끝난 것을 본 보통 걸음은 지운다."""
    monkeypatch.setattr(tracker, "DB_PATH", os.path.join(leaving.home, "t.db"))
    conn = tracker.connect()
    conn.execute("DELETE FROM pc")
    conn.commit()
    pcs.add(conn, {**pcs.validate(form("w1")), "ssh": "box"}, time.time())
    tracker.add_session(conn, tracker.create(conn, "일", size="M", tags=""), "t", claude_sid="a" * 8 + "-1111-4111-8111-111111111111", bg_id="a" * 8, pc="w1")
    conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
    conn.commit()
    before = len(leaving.calls())
    if force:
        assert sessguard.away_why("w1") and permit(leaving)
        pcleave.force(conn, "w1", now=1)
        pcleave.go()
        assert pcs.get(conn, "w1") is None and permit(leaving) and len(leaving.calls()) == before
        return
    pcleave.start(conn, "w1", delete=True, now=1)
    pcleave.go()
    assert permit(leaving) and pcs.get(conn, "w1")["jobs"] == "session", "안 보이는 것은 끝난 것이 아니다"
    monkeypatch.setattr(sessguard, "away_why", lambda pc: "")
    monkeypatch.setattr(mirror, "live", lambda pc: mirror.Live(pc, [], 0, False, "b1"))
    monkeypatch.setattr(mirror, "places", lambda pc: (set(), set()))
    monkeypatch.setattr(gather, "rows", dict)
    pcleave.go()
    assert pcs.get(conn, "w1") is None and permit(leaving) is None
