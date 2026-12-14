"""받은 `tjob` 일지 행 넣기(이슈 #20223 판 3, 계획 Task 4) — 사본 갈이와 실패 알림 판정(양 상태)."""
import pytest

import team_fixture
import teamapply
import teamjobs
import teamschema
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    team_fixture.joined(c)
    yield c
    c.close()


def data(**kw):
    return {"id": 7, "repo": "rk", "key": "collect", "name": "수집", "unit": "collect.service", "timeout_s": 600, "note": "",
            "enabled": 1, "last_result": "ok", "last_at": "2026-12-14T21:00:00", "prev_result": None, "schedules": [],
            "created_at": "2026-12-10T00:00:00", "updated_at": "2026-12-14T21:00:00"} | kw


def ch(fields, **kw):
    return {"seq": 1, "tx": 1, "at": "2026-12-14T21:00:00", "by": "machine", "via": "machine", "entity": "tjob", "op": "upsert",
            "id": "7", "issue_id": None, "fields": list(fields), "data": data(**kw)}


def apply(conn, *changes):
    ctx = teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="alice", after=[], seen=None)
    with teamschema.applying(conn, "t"):
        for c in changes:
            teamapply.apply(conn, c, ctx)
    return ctx


def test_row_is_stored(conn):
    ctx = apply(conn, ch(["repo", "key", "name"]))
    assert teamjobs.one(conn, 7)["name"] == "수집" and ctx.after == []


def test_fail_after_ok_queues_notice(conn):
    ctx = apply(conn, ch(["last_result", "prev_result", "last_at"], last_result="fail", prev_result="ok"))
    assert [a[0] for a in ctx.after] == ["notify_job"] and ctx.after[0][1] == "수집 팀 작업 실패"
    assert ctx.after[0][3].endswith("/batch#place-rk")


def test_fail_again_and_enable_rows_do_not_renotify(conn):
    # 앞 상태 = 실패 → 되풀이 없음, 켜기 행(prev_result 를 싣지만 fields 에 last_result 없음) 도 없음
    assert apply(conn, ch(["last_result"], last_result="fail", prev_result="fail")).after == []
    assert apply(conn, ch(["enabled"], last_result="fail", prev_result="ok")).after == []


def test_disabled_job_not_notified(conn):
    assert apply(conn, ch(["last_result"], last_result="fail", prev_result="ok", enabled=0)).after == []


def test_run_after_emits_through_notify(conn, monkeypatch):
    import notify
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append((kind, title, kw)))
    ctx = apply(conn, ch(["last_result"], last_result="missed", prev_result="ok"))
    teamapply.run_after(conn, ctx)
    assert sent[0][1] == "수집 팀 작업 놓침" and sent[0][2]["prio"] == 4 and sent[0][2]["url"].endswith("/batch#place-rk")


@pytest.mark.parametrize("quiet,want", [(True, 0), (False, 1)])
def test_quiet_catchup_does_not_notify(conn, monkeypatch, quiet, want):
    """첫 따라잡기(quiet)는 실패 알림을 보내지 않고, 사본에는 넣는다 — 진짜 `teampull._page` 로 잰다."""
    import notify
    import teampull
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append(title))
    page = {"changes": [ch(["last_result"], last_result="fail", prev_result="ok")], "next": 5, "head": 5, "more": False}
    team_fixture.FakeApi(monkeypatch).on("GET", "/changes", 200, page)
    assert teampull._page(conn, 0, quiet=quiet) is not None
    assert len(sent) == want and teamjobs.one(conn, 7)["last_result"] == "fail"


def test_resync_drops_jobs_the_server_no_longer_has(conn, monkeypatch):
    """세대가 바뀌어 처음부터 다시 받으면 이번에 오지 않은 팀 작업 사본은 걷는다(m4) — 남기면 없는 작업이 화면에 선다."""
    import teampull
    teamjobs.upsert_journal(conn, data(id=8, key="gone", name="사라진 것"))
    teamjobs.upsert_journal(conn, data())
    conn.commit()
    page = {"changes": [ch(["last_result"], last_result="ok")], "next": 5, "head": 5, "more": False}
    team_fixture.FakeApi(monkeypatch).on("GET", "/changes", 200, page)
    assert teampull.resync(conn) is not None
    assert teamjobs.one(conn, 8) is None and teamjobs.one(conn, 7)["name"] == "수집"
