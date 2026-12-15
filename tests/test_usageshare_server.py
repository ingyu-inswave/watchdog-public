"""usageshare ↔ 팀 서버 — 하위 프로세스 서버와 진짜 HTTP 로 올리고 받고 지운다(이슈 #20436 판 4).

서버는 실제 시계로 날짜 폭(62일)을 재므로 날짜를 박지 않는다 — 사용량 칸은 지금 한 시간 앞에 둔다."""
import datetime as dt
import json

import pytest

import config
import teamschema
import tracker
import usageshare as us
import usagewin
from team_server import ServerProc, console_site
from test_usagecalc import issue, sess, u, use  # noqa: F401


@pytest.fixture
def srv(tmp_path):
    s = ServerProc(tmp_path)
    yield s
    s.close()


def test_켠_콘솔이_올리고_받고_지운다(srv, tmp_path, monkeypatch, u, conn):  # noqa: F811
    console_site(tmp_path, monkeypatch, srv, "alice")
    monkeypatch.setattr(config, "USAGE_DB_PATH", u.execute("PRAGMA database_list").fetchone()[2])
    now = dt.datetime.now().replace(microsecond=0)
    hour = (now - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H")
    tracker.setting_set(conn, "team.ranges", json.dumps({"issue": [101, 20000]}))
    tracker.setting_set(conn, "usage.team_share", "send")
    teamschema.ensure_tables(conn)                      # 팀 표(team_conflict 등)는 팀에 합류할 때 생긴다
    conn.execute("INSERT INTO repo(key, base, created, updated, team) VALUES ('edge', 'develop', '', '', 1)")
    tracker.bump_next_id(conn, "issue", 150)
    team_iid = issue(conn, "팀 일", "repo:edge")
    sess(conn, team_iid, "a0000001", created=now.strftime("%Y-%m-%dT%H:%M:%S"))
    use(u, "a0000001", hour=hour, out=1_000_000)
    u.execute("UPDATE meta SET v=? WHERE k='scanned_at'", (now.strftime("%Y-%m-%dT%H:%M:%S"),))
    u.commit(); conn.commit()
    usagewin.clear_cache()
    ok, line = us.run_batch()
    assert ok, line
    today = now.date()
    code, body = us.fetch((today - dt.timedelta(days=13)).isoformat(), (today - dt.timedelta(days=6)).isoformat(),
                          (today + dt.timedelta(days=1)).isoformat())
    assert code == 200, body
    team = us.summarize(body, ((today - dt.timedelta(days=6)).isoformat(), (today + dt.timedelta(days=1)).isoformat()),
                        ((today - dt.timedelta(days=13)).isoformat(), (today - dt.timedelta(days=6)).isoformat()))
    assert (team.team, team.counted) == (2, 1)
    assert [(p.login, p.state) for p in team.people] == [("alice", "sent"), ("bob", "none")]
    assert team.issues[0][0] == team_iid and round(team.total.usd, 2) == 20.0
    assert "31일 합계 보냄" in line
    assert body["partial"] == 0 and team.partial == 0 and team.people[0].covered is None and not team.total.at_least
    d = lambda k: (today + dt.timedelta(days=k)).isoformat()        # noqa: E731
    code, body = us.fetch(d(-59), d(-29), d(1))                      # 30일 탭 — 이번 기간은 31일 보내기가 덮고 앞 기간은 못 덮는다
    assert code == 200 and (body["partial"], body["partial_before"]) == (0, 1)
    alice = next(p for p in body["people"] if p["login"] == "alice")
    assert (alice["first_day"], alice["last_day"]) == (d(-30), d(0))
    ok, line = us.clear()
    assert ok, line
    assert us.fetch(today.isoformat(), today.isoformat(), (today + dt.timedelta(days=1)).isoformat())[0] == 403
