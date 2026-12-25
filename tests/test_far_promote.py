"""이슈 #20676 판 4 — 띄웠는지 모르는 동안 이슈를 팀으로 올려도 같은 일의 세션이 둘 뜨지 않는다."""
import json

import dispatch
import migrate
import sessguard
import teampromote
import teamsync
import tracker
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import (ago, bound, conn, cut, local, loop, new, old, orphan, OUT, press, road, rows, RUN, settle,  # noqa: F401
                             there, told)
from test_mirror_read import A, B, far_row, here  # noqa: F401


def raised(c, iid):
    """올린 뒤의 새 번호 — 봉하고 묶는 데까지(서버 요청 없이)."""
    to = tracker.create(c, "올린 것", size="M", tags="repo:aa")
    c.execute(migrate.MAP_SCHEMA)
    c.commit()
    migrate.seal_one(c, iid, to, f"/issues/{to}")
    teampromote.rebind_after_promote(c, iid, to)
    return to


def test_떴는지_모르는_띄우기는_새_번호를_막는다(conn, road, told):  # noqa: F811
    there()
    iid = old(conn, new(conn))
    r = cut(conn, road, iid)
    to = raised(conn, iid)
    assert rows(conn)[-1]["issue_id"] == to and not sessguard.check_start(conn, to, there=None).ok
    teampromote.rebind_after_promote(conn, iid, to)                     # 멱등
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    there(far_row(A))
    settle(conn)
    assert (A[:8], "w1", "launch") in bound(conn, to) and A[:8] not in [b[0] for b in bound(conn, iid)]
    assert told == [] and [s["bg"] for s in sessguard.live_bound(conn, to, sessguard.registry_rows())] == [A[:8]]
    assert not sessguard.check_start(conn, to, there=None).ok


def test_회차가_안_선_띄우기도_새_번호로_가고_선_것은_남는다(conn, road, told):  # noqa: F811
    there()
    iid = old(conn, new(conn))
    assert press(conn, iid).kind == "ok"
    first = rows(conn)[-1]["id"]
    road.say = lambda name, args: ("done", {**OUT, "out": f"backgrounded · {B[:8]}", "id8": B[:8]})
    ago(conn, first, 60)
    r = orphan(conn, iid)
    to = raised(conn, iid)
    assert {x["id"]: x["issue_id"] for x in rows(conn)} == {first: iid, r["id"]: to}
    assert not sessguard.check_start(conn, to, there=None).ok
    ago(conn, r["id"], 4000)
    settle(conn)
    assert (B[:8], "w1", "launch") in bound(conn, to) and rows(conn)[-1]["state"] == "done"


def test_올리는_순간_도는_띄우기는_정산이_새_번호에도_세운다(conn, road, monkeypatch):  # noqa: F811
    """부른 쪽은 옛 번호에 회차를 적는다."""
    there()
    iid = old(conn, new(conn))
    said, to = road.say, []
    road.say = lambda name, args: (to.append(None), said(name, args))[1]
    real = dispatch.errand.call

    def call(*a, **k):
        got = real(*a, **k)
        to[:] = [raised(conn, iid)]
        return got
    monkeypatch.setattr(dispatch.errand, "call", call)
    press(conn, iid)
    assert not sessguard.check_start(conn, to[0], there=None).ok
    ago(conn, rows(conn)[-1]["id"], 4000)
    settle(conn)
    assert (A[:8], "w1", "launch") in bound(conn, to[0])


def test_자동_올리기는_모르는_띄우기가_끝날_때까지_기다린다(conn, road, monkeypatch):  # noqa: F811
    monkeypatch.setattr(teamsync, "judge_issue", lambda c, i: True)
    there()
    iid = old(conn, new(conn))
    conn.execute("CREATE TABLE IF NOT EXISTS team_pending(issue_id INTEGER PRIMARY KEY, confirmed TEXT NOT NULL DEFAULT '')")
    assert teampromote._ready(conn, iid, sessguard.registry_rows())
    r = cut(conn, road, iid)
    assert not teampromote._ready(conn, iid, sessguard.registry_rows())
    settle(conn)                                                        # `none` — 안 떴다
    assert rows(conn)[-1]["id"] == r["id"] and teampromote._ready(conn, iid, sessguard.registry_rows())


def test_다른_PC_가_없으면_올릴_때_일_기록을_안_본다(conn, wd):  # noqa: F811
    iid, to, said = new(conn), new(conn), []
    conn.set_trace_callback(said.append)
    teampromote._move_asks(conn, iid, to)
    conn.set_trace_callback(None)
    assert said == []
