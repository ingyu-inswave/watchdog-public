"""옮겨 간 회차를 읽는 자리의 고침(이슈 #20676 판 7, 7b-B 리뷰) — 이슈 둘을 맡은 세션, 옮기기 앞에 붙은 세션, 두 번 옮긴 이슈."""
import json
import os
import sqlite3
import urllib.parse

import pytest

import batch
import console
import farwait
import issues
import mirror
import movedrow
import pcmove
import quarantine
import relaylate
import resv_view
import sessguard
import sessionchat
import tracker
from test_moved_readers import heir
from test_moved_writes import web  # noqa: F401 — 픽스처
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, two, wd  # noqa: F401 — 픽스처
from test_pcmove_mark import NOW, cut, link, lost  # noqa: F401 — 픽스처

D = "d" * 8 + A[8:]


def rows(conn, iid):
    return tracker.sessions_for(conn, iid)


def bound(conn, iid):
    return [r["bg_id"] for r in rows(conn, iid)]


# ── 이슈 둘을 맡은 세션의 늦은 이어달리기 기록 ───────────────────────────────


@pytest.mark.parametrize("first", ["kept", "moved"])
def test_안_옮긴_이슈의_새_세대는_적히고_옮긴_이슈는_안_잇는다(conn, lost, web, monkeypatch, first):  # noqa: F811
    """S1 이 두 이슈를 맡았고 끊긴 사이 D 로 이어달렸다. 하나(`lost`)만 옮겼다. 주 이슈가 어느 쪽이든 같다."""
    kept = new(conn, A, pc="w1")
    conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
    conn.execute("UPDATE issue_session SET attached_at='2026-12-01T10:00:00', origin='attach' WHERE issue_id=?", (lost if first == "kept" else kept,))
    conn.commit()
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    os.unlink(quarantine.path("w1"))
    monkeypatch.setattr(sessguard, "_away_why", sessguard.lost_why)      # 다리가 다시 이어졌다
    alive("w1", {**far_row(D), "name": f"#{kept} 다음"})
    assert sessguard.check_start(conn, kept, there=None).ok, "안 적혔으면 둘째가 뜬다"
    form = urllib.parse.urlencode({"old_id8": A[:8], "old_sid": A, "new_id8": D[:8]}).encode()
    code, said = web(f"/api/issues/{kept if first == 'kept' else lost}/relay", A[:8], body=form)
    assert code == 200 and f"#{lost}" in said and "1/1건 승계" in said, said
    assert D[:8] in bound(conn, kept) and D[:8] not in bound(conn, lost)
    assert not sessguard.check_start(conn, kept, there=None).ok
    assert web(f"/issues/{kept}/log", A[:8])[0] == 409, "나머지 쓰기는 그대로 거절한다"


def test_맡은_이슈가_다_옮겨_갔으면_이어달리기도_거절이다(conn, lost, web):  # noqa: F811
    form = lambda: urllib.parse.urlencode({"old_id8": A[:8], "old_sid": A, "new_id8": D[:8]}).encode()  # noqa: E731
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    for iid in (lost, 0):
        code, said = web(f"/api/issues/{iid}/relay", A[:8], body=form())
        assert code in relaylate.REFUSED and "옮겨 가" in said and D[:8] not in bound(conn, lost)


def test_끊기기만_한_세션의_이어달리기는_다_잇는다(conn, lost, web):  # noqa: F811
    kept = new(conn, A, pc="w1")
    form = urllib.parse.urlencode({"old_id8": A[:8], "old_sid": A, "new_id8": D[:8]}).encode()
    first = issues._relay_bound(conn, A[:8])[0][0]
    code, said = web(f"/api/issues/{first}/relay", A[:8], body=form)
    assert code == 200 and "2/2건 승계" in said and "옮김" not in said
    assert D[:8] in bound(conn, kept) and D[:8] in bound(conn, lost)


# ── 잇는 회차 ────────────────────────────────────────────────────────────────


def test_옮기기_앞에_붙은_세션은_새_회차가_아니다(conn, lost):  # noqa: F811
    tracker.attach_session(conn, lost, D[:8], {"sid": D, "created": "2026-12-10T00:00:00", "started": "2026-12-10T00:00:00", "name": "x"})
    assert movedrow.heir(rows(conn, lost))["bg_id"] == D[:8], "안 옮긴 이슈는 가장 새 회차다"
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    got = rows(conn, lost)
    assert movedrow.heir(got) is None and movedrow.waits(got) and sessguard.far_home(conn, lost) == "w2"
    assert "(w2)" in movedrow.refusal(A[:8])
    assert sessionchat._relay_target(conn, lost, A, agents=None, registry=sessguard.registry_rows) == ("", {})
    heir(conn, lost)
    got = rows(conn, lost)
    assert movedrow.heir(got)["bg_id"] == B[:8] and not movedrow.waits(got)


def test_두_번_옮긴_이슈의_첫_세션은_지금_있는_곳을_듣는다(conn, lost):  # noqa: F811
    pcmove.mark(conn, lost, "w1", "w2", "2026-12-20T12:00:00")
    tracker.add_session(conn, lost, "t2", claude_sid=B, bg_id=B[:8], pc="w2", at="2026-12-21T09:00:00")
    cut("w2", far_row(B))
    link("w2")
    pcmove.mark(conn, lost, "w2", "", NOW)
    assert "(관제소 PC)" in movedrow.refusal(A[:8]) and "(관제소 PC)" in movedrow.refusal(B[:8])


def test_잇던_회차도_끝났으면_그_회차를_말한다(conn, lost):  # noqa: F811
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    ask = lambda: sessionchat.send(conn, lost, {"sid": [A], "text": ["이것 봐라"], "when": ["now"]}, [], agents={}, agents_err="", agents_all=lambda: [],  # noqa: E731
                                   resume=lambda *a, **k: pytest.fail("옛 세션을 깨운다"))
    assert ask()[1]["error"] == sessionchat.RELAY_NOT_UP
    heir(conn, lost)
    alive("w2")
    code, said = ask()
    assert code == 502 and said["error"] == sessionchat.HEIR_ENDED.format(n=2)


# ── 거절의 길 ────────────────────────────────────────────────────────────────


def broken(monkeypatch):
    monkeypatch.setattr(mirror, "pcs", lambda: (_ for _ in ()).throw(mirror.Unreadable(13, "Permission denied", "mirror")))


def test_거울을_못_훑어도_옮긴_적이_없으면_쓰기를_받는다(conn, wd, web, monkeypatch):  # noqa: F811
    iid = new(conn, A)
    broken(monkeypatch)
    assert web(f"/issues/{iid}/log", A[:8])[0] == 302


def test_거울을_못_훑어도_옮겨_간_세션은_거절한다(conn, lost, web, monkeypatch):  # noqa: F811
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    broken(monkeypatch)
    assert web(f"/issues/{lost}/log", A[:8])[0] == 409 and movedrow.is_gone(A[:8]) and not movedrow.is_gone(B[:8])


def test_큰_본문도_다_읽고_거절한다(conn, lost, web):  # noqa: F811
    pcmove.mark(conn, lost, "w1", "w2", NOW)
    path = f"/issues/{lost}/report"
    assert console.post_max_bytes(path) > 8 << 20
    code, said = web(path, A[:8], body=b"x" * (8 << 20))
    assert code == 409 and "w2" in said


# ── 띄우는 차례 ──────────────────────────────────────────────────────────────


def test_기다리는_것이_없어도_앞차례가_갖춰진_것을_잊는다(conn, lost, monkeypatch):  # noqa: F811
    called = []
    monkeypatch.setattr(farwait, "eased", lambda c: called.append(1))
    assert batch.resume_on_pc_first() == (True, "") and not called
    tracker.setting_set(conn, farwait.LACKS_KEY, json.dumps({"w1": {"x:unknown": {"at": 1, "told": 1}}}))
    conn.commit()
    assert batch.resume_on_pc_first() == (True, "") and called == [1]


def test_앞차례가_띄운_뒤_던져도_같은_tick_에_또_안_띄운다(conn, lost, monkeypatch):  # noqa: F811
    monkeypatch.setattr(batch, "resume_on_pc", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    farwait.put(conn, lost, pc="w1", why="w1 이 닿지 않는다 — 그 PC 의 세션이 도는지 모른다", at=NOW, round={"by": "answer", "why": "x"})
    conn.commit()
    seen, said = batch.resume_on_pc_first()
    assert seen and "database is locked" in said


# ── 관제소가 모르는 계정의 예약 창 ───────────────────────────────────────────


@pytest.mark.parametrize("strange", [False, True])
def test_예약_창은_서버가_받는_여유_줄을_켠다(conn, lost, monkeypatch, strange):  # noqa: F811
    lg = resv_view.launchgate
    monkeypatch.setattr(lg, "acct_pc", lambda c, iid: "w1")
    monkeypatch.setattr(lg, "room_state", lambda c, pc="", **kw: lg.Room("unknown", None, "", 90, None))
    monkeypatch.setattr(lg.acctroom, "strange", lambda pc: pc == "w1" and strange)
    st = resv_view._room_state(conn, lost)
    assert st.state == ("strange" if strange else "unknown")
    now = "2026-12-26T12:00:00"
    assert ("고를 수 없다" in resv_view._room_desc(st, False, now)) is not strange
    assert ("여유가 돌아올 때까지 미룬다" in resv_view._say(st, False, "2026-12-27", "08:00", [], False, now)) is False
