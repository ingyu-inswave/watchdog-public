"""넘겨받은 집의 알림과 다시 띄우기, 다른 PC 가 없는 관제소의 대기열(이슈 #20676 판 7)."""
import json
import os
import re

import pytest

import config
import launchgate
import merge_queue
import merge_worker
import mirror
import pclink
import repohome
import sessguard
import tracker
from test_merge_home import PC, s  # noqa: F401 — 픽스처
from test_merge_worker import conn  # noqa: F401 — 픽스처

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.parametrize("how,told", [("batch", 0), ("direct", 1), (None, 1)])
def test_two_sides_with_commits_is_news_only_where_no_batch_joins_them(conn, monkeypatch, how, told):  # noqa: F811
    said = []
    monkeypatch.setattr(repohome, "_alert", lambda title, body, gist, kind="blocked": said.append(title))
    monkeypatch.setattr(config, "MERGE_REPOS", {k: dict(v) for k, v in config.MERGE_REPOS.items()})
    config.MERGE_REPOS["edge"]["push"] = {"how": how} if how else None
    conn.execute(tracker._SETTING_PUT, (merge_worker.FOUND + "edge", json.dumps({"from": [PC], "to": "", "at": 1, "apart": [2, 3], "lost": []}), "t"))
    conn.commit()
    repohome.tell_found(conn)
    repohome.tell_found(conn)
    assert len([t for t in said if "갈라졌다" in t]) == told
    assert not conn.execute("SELECT 1 FROM setting WHERE key LIKE ?", (merge_worker.FOUND + "%",)).fetchone()


def test_a_hub_with_no_other_pc_is_not_asked_by_sql(conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sessguard, "_TOLD", {})
    seen = []
    conn.set_trace_callback(seen.append)
    monkeypatch.setattr(tracker, "any_far_session", lambda *a: pytest.fail("세션 행을 물었다"))
    assert not launchgate.many(conn) and launchgate.acct_pcs(conn, [1, 2]) == {1: "", 2: ""} and seen == []


@pytest.mark.parametrize("sign", ["wanted", "mirror", "unread"])
def test_any_sign_of_another_pc_is_looked_into(conn, monkeypatch, sign):  # noqa: F811
    monkeypatch.setattr(sessguard, "has_far", lambda: True)
    if sign == "wanted":
        monkeypatch.setattr(pclink, "wants_any", lambda: True)
    else:
        def pcs():
            if sign == "unread":
                raise mirror.Unreadable(13, "x")
            return [mirror.LOOP, "w1"]
        monkeypatch.setattr(mirror, "pcs", pcs)
    assert launchgate.many(conn)


@pytest.mark.parametrize("left", ["approved", "running"])
def test_a_start_the_new_home_refused_is_made_again_by_the_five_minute_timer(s, left):  # noqa: F811
    """새 집이 집의 말을 듣기 앞이라 진 띄우기 — 다시 하는 것은 관제소 PC 의 `merge-worker.timer` 다."""
    s.live(PC)
    rid = s.req()
    if left == "running":                   # 죽은 집이 머지 도중에 남긴 것
        s.conn.execute("UPDATE merge_request SET state='running', work_id=7 WHERE id=?", (rid,))
        s.conn.commit()
    s.slim = ""
    assert not merge_queue.spawn_worker("edge") and not s.spawned
    s.slim = PC
    assert tracker.merge_req_lanes(s.conn) == ["edge"]
    assert merge_worker._tick_lanes(tracker.merge_req_lanes(s.conn)) == {"edge": "띄움"} and s.spawned == [(PC, "edge")]
    with open(os.path.join(WD, "systemd", "merge-worker.timer.in"), encoding="utf-8") as f:
        assert re.search(r"^OnUnitActiveSec=5min$", f.read(), re.M)
    with open(os.path.join(WD, "systemd", "merge-worker.service.in"), encoding="utf-8") as f:
        assert re.search(r"^ExecStart=.*merge_worker\.py --tick$", f.read(), re.M)
