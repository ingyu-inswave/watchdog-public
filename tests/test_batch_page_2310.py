"""배치 화면 — 상태 판정과 새 꼴(이슈 #2310 판 2, 시안 판단 4·5·7·8·16).

`job_state` 는 순수 함수라 표로 재고, 화면은 `render_page` 로 절 차례와 타일 속을 잰다.
"""
import datetime as _dt
import inspect
import os
import re

import pytest

import batch
import repos
import tracker
import ui
from helpers import LiveConsole, fake_sessions, mark_catalog_registered, no_sessions

CMD = "issue-triage"             # 세션을 안 띄우는 카탈로그 잡
SES = "cut-gate-effect"          # 세션 잡
OLD = "2026-11-01T00:00:00"
NOW = "2026-12-03T21:23:00"      # 목요일


def _job(**kw):
    d = {"id": 1, "key": "k", "catalog_key": CMD, "name": "잡", "enabled": 1, "last_status": "", "repo_key": "",
         "trigger": "schedule", "model": "", "effort": "", "created": OLD, "updated": OLD}
    d.update(kw)
    return d


def _sched(**kw):
    d = {"id": 10, "job_id": 1, "dow": "*", "at": "08:00", "enabled": 1, "last_run": None, "created": OLD, "updated": OLD}
    d.update(kw)
    return d


def _run(at, ok=1, detail="끝", rid=0):
    return {"id": rid, "job_id": 1, "at": at, "ok": ok, "detail": detail}


def _fail(at, n=1, detail="종료 1", rid=1):
    return {"n": n, "id": rid, "at": at, "detail": detail}


def _kind(job=None, scheds=None, runs=(), fail=None, now=NOW, after=(), repo=None):
    return batch.job_state(job or _job(), [_sched()] if scheds is None else scheds, list(runs), fail, now, after, repo)["kind"]


# ── prev_slot ────────────────────────────────────────────────────────────

def test_prev_slot_is_the_latest_slot_older_than_the_grace():
    s = _sched(at="08:00")
    assert batch.MISS_GRACE_MIN == 15
    assert batch.prev_slot([s], "2026-12-03T08:14:59") == (_dt.datetime(2026, 12, 2, 8, 0), s)
    assert batch.prev_slot([s], "2026-12-03T08:15:00") == (_dt.datetime(2026, 12, 3, 8, 0), s)
    # 유예가 자정을 넘는다 — 00:05 에는 어제 23:50 이 예정 시각 15분 뒤다
    late = _sched(at="23:50")
    assert batch.prev_slot([late], "2026-12-03T00:05:00")[0] == _dt.datetime(2026, 12, 2, 23, 50)
    assert batch.prev_slot([late], "2026-12-03T00:04:59")[0] == _dt.datetime(2026, 12, 1, 23, 50)


def test_prev_slot_walks_weekdays_and_picks_the_latest_schedule():
    weekday = _sched(id=1, dow="0,1,2,3,4", at="09:00")
    assert batch.prev_slot([weekday], "2026-12-06T12:00:00")[0] == _dt.datetime(2026, 12, 4, 9, 0)     # 일요일 → 금요일
    thu = _sched(id=2, dow="3", at="21:20")                                                            # 오늘 몫은 유예 안 → 지난주
    assert batch.prev_slot([thu], NOW)[0] == _dt.datetime(2026, 11, 26, 21, 20)
    noon = _sched(id=3, at="12:00")
    assert batch.prev_slot([weekday, noon, thu], NOW) == (_dt.datetime(2026, 12, 3, 12, 0), noon)


def test_prev_slot_none_without_a_live_schedule():
    assert batch.prev_slot([], NOW) is None
    assert batch.prev_slot([_sched(enabled=0)], NOW) is None
    assert batch.prev_slot([_sched(dow="9")], NOW) is None


# ── 예정 실행 놓침 ─────────────────────────────────────────────────────────

def test_miss_when_the_last_slot_left_no_run():
    st = batch.job_state(_job(), [_sched()], [_run("2026-12-02T08:03:00")], None, NOW)
    assert st["kind"] == "miss" and st["slot"] == _dt.datetime(2026, 12, 3, 8, 0)


@pytest.mark.parametrize("why, kw", [
    ("예정 시각 뒤에 돌았다", {"runs": [_run("2026-12-03T08:04:00")]}),
    ("정각에 돌았다", {"runs": [_run("2026-12-03T08:00:00")]}),
    ("게이트가 접은 행도 실행 행이다", {"job": _job(catalog_key=SES),
                                       "runs": [_run("2026-12-03T08:04:00", detail="게이트 — 발사 안 함: 초록")]}),
    ("유예 안이다", {"now": "2026-12-03T08:14:00", "runs": [_run("2026-12-02T08:04:00")]}),
    ("한 번도 안 돈 새 잡", {"job": _job(created="2026-12-03T20:00:00", updated="2026-12-03T20:00:00"),
                             "scheds": [_sched(created="2026-12-03T20:00:00", updated="2026-12-03T20:00:00")]}),
    ("방금 켠 잡", {"job": _job(updated="2026-12-03T21:20:00"), "runs": [_run("2026-11-20T08:04:00")]}),
    ("방금 스케줄을 고친 잡", {"scheds": [_sched(updated="2026-12-03T21:20:00")], "runs": [_run("2026-12-02T08:04:00")]}),
    ("도는 중이라 기록이 아직 없다(슬롯을 잡으며 updated 를 쓴다)",
     {"now": "2026-12-03T08:25:00", "scheds": [_sched(updated="2026-12-03T08:00:20", last_run="2026-12-03 08:00")],
      "runs": [_run("2026-12-02T08:27:00")]}),
    ("스케줄이 없다", {"scheds": []}),
    ("카탈로그 밖이라 자동으로 안 돈다", {"job": _job(catalog_key="사라진키")}),
    ("머지 뒤 작업", {"job": _job(catalog_key="", repo_key="rk", trigger="merge")}),
    ("push 뒤 작업", {"job": _job(catalog_key="", repo_key="rk", trigger="push")}),
])
def test_not_a_miss(why, kw):
    assert _kind(**kw) == "on", why


def test_miss_covers_repo_schedule_jobs_but_not_jobs_turned_off():
    assert _kind(job=_job(catalog_key="", repo_key="rk")) == "miss"
    assert _kind(job=_job(enabled=0)) == "off"


# ── 슬롯을 잡은 실행과 사람이 고친 스케줄 ─────────────────────────────────

def _claimed(when, slot="2026-12-03 08:00", **kw):
    """실행기가 슬롯을 잡은 스케줄 행 — `batch_sched_claim` 은 `last_run` 과 `updated` 를 함께 쓰고 잡 행은 안 건드린다."""
    return _sched(last_run=slot, updated=when, **kw)


@pytest.mark.parametrize("why, sched, now, want", [
    ("25분째 도는 긴 잡", _claimed("2026-12-03T08:00:20"), "2026-12-03T08:25:00", "on"),
    ("한도 안", _claimed("2026-12-03T08:00:20"), "2026-12-03T08:30:19", "on"),
    ("잡고 죽었다", _claimed("2026-12-03T08:00:20"), "2026-12-03T08:30:20", "miss"),
    ("다음 예정 직전까지 놓침이다", _claimed("2026-12-03T08:00:20"), "2026-12-04T08:14:00", "miss"),
    ("주 한 번 잡은 며칠 뒤에도 놓침이다", _claimed("2026-12-03T08:00:20", dow="3"), "2026-12-09T23:00:00", "miss"),
    ("14시에 늦게 잡았다", _claimed("2026-12-03T14:00:05"), "2026-12-03T14:29:00", "on"),
    ("14시에 늦게 잡고 죽었다", _claimed("2026-12-03T14:00:05"), "2026-12-03T14:30:05", "miss"),
    ("예정보다 먼저 쓴 몫(저장이 오늘 몫을 새 시각으로 옮겼다)", _claimed("2026-12-03T07:40:00"), NOW, "on"),
])
def test_a_claimed_slot_without_a_row_is_a_miss_after_the_limit(why, sched, now, want):
    assert batch.CLAIM_LIMIT_MIN == 30
    assert _kind(scheds=[sched], runs=[_run("2026-12-02T07:33:00")], now=now) == want, why


def test_only_the_absorbed_slot_is_covered_by_its_skip_row():
    """늦게 켜진 날 — 09:00 몫은 12:00 에 흡수됐다는 행을 남기고, 12:00 몫은 잡은 채 죽었다. 흡수 행은 12:00 이 돈 증거가 아니다."""
    nine = _sched(id=1, at="09:00", last_run="2026-12-03 09:00", updated="2026-12-03T14:00:05")
    two = [nine, _claimed("2026-12-03T14:00:05", "2026-12-03 12:00", id=2, at="12:00")]
    skip = dict(_run("2026-12-03T14:00:05", detail="건너뜀 — 12:00 스케줄에 흡수"), slot="2026-12-03 09:00", schedule_id=1)
    assert _kind(scheds=two, runs=[skip], now="2026-12-03T14:20:00") == "on"
    assert _kind(scheds=two, runs=[skip], now="2026-12-03T14:31:00") == "miss"
    # 흡수된 몫 자신은 그 행이 덮는다 — 뒤 스케줄이 다른 요일이라 09:00 이 가장 최근 예정인 때다
    assert _kind(scheds=[nine], runs=[skip], now="2026-12-03T20:00:00") == "on"


def test_weekday_job_is_not_missed_over_the_weekend():
    wk = [_sched(dow="0,1,2,3,4", at="09:00")]
    assert _kind(scheds=wk, runs=[_run("2026-12-04T09:02:00")], now="2026-12-06T12:00:00") == "on"
    assert _kind(scheds=wk, runs=[_run("2026-12-03T09:02:00")], now="2026-12-06T12:00:00") == "miss"


def test_miss_looks_at_the_latest_of_several_schedules():
    two = [_sched(id=1, at="09:00"), _sched(id=2, at="18:00")]
    assert _kind(scheds=two, runs=[_run("2026-12-03T09:02:00")]) == "miss"
    assert _kind(scheds=two, runs=[_run("2026-12-03T18:02:00")]) == "on"


# ── 지금도 실패와 회복 ─────────────────────────────────────────────────────

F = "2026-12-02T13:52:00"
OKRUN = _run("2026-12-03T08:03:00", rid=9)


def test_failed_within_seven_days_without_a_success_after_is_still_failing():
    bad = _run(F, 0, "종료 1", rid=1)
    st = batch.job_state(_job(), [_sched(at="13:50")], [bad], _fail(F, n=4), "2026-12-03T10:00:00")
    assert (st["kind"], st["n"], st["bad"]["at"]) == ("fail", 4, F)


def test_recovered_needs_a_real_success_after_the_failure():
    st = batch.job_state(_job(), [_sched()], [OKRUN], _fail(F, n=41), NOW, [OKRUN])
    assert (st["kind"], st["n"], st["good"]["at"]) == ("recovered", 41, OKRUN["at"])
    ses = _job(catalog_key=SES)
    assert _kind(job=ses, runs=[OKRUN], fail=_fail(F), after=[_run(OKRUN["at"], detail="세션 abcd1234 발사", rid=9)]) == "recovered"


@pytest.mark.parametrize("job, detail", [
    (_job(catalog_key=SES), "게이트 — 발사 안 함: 요구 레인 초록"),
    (_job(catalog_key=SES), "[수동] 게이트 — 발사 안 함: 초록"),
    (_job(catalog_key=SES), "건너뜀 — 18:00 스케줄에 흡수"),
    (_job(), "건너뜀 — 18:00 스케줄에 흡수"),
    (_job(catalog_key="", repo_key="rk"), "게이트 — 발사 안 함: 초록"),
    (_job(catalog_key="", repo_key="rk"), "저장소 작업을 띄웠다(분리 실행)"),
    (_job(catalog_key="", repo_key="rk"), "[수동] 저장소 작업을 띄웠다(분리 실행)"),
    (_job(catalog_key="", repo_key="rk"), "머지 락이 잡혀 있어 미뤘다 — 다음 tick 에 다시 한다"),
])
def test_rows_that_did_nothing_are_not_a_recovery(job, detail):
    """게이트가 접은 행·흡수 행·띄우기만 한 저장소 작업 행·미룬 행은 초록이지만 성공이 아니다."""
    r = _run("2026-12-03T08:03:00", detail=detail, rid=9)
    assert _kind(job=job, runs=[r], fail=_fail(F), after=[r]) == "fail"


def test_repo_job_writers_use_the_shared_words():
    """화면이 읽는 글자와 실행기가 쓰는 글자가 같은 상수다 — 한쪽만 고치면 띄우기만 한 행이 회복으로 보인다."""
    assert "REPO_SPAWNED" in inspect.getsource(batch._launch_repo)
    assert inspect.getsource(batch.run_repo_job).count("{REPO_DELAYED}") == 3


def test_old_failure_stays_red_only_while_the_job_is_on():
    old = _run("2026-11-20T08:03:00", 0, "종료 1")
    st = batch.job_state(_job(), [_sched(enabled=0)], [old], None, NOW)
    assert (st["kind"], st["n"], st["bad"]["at"]) == ("fail", 0, old["at"])
    assert _kind(job=_job(enabled=0), runs=[old]) == "off"
    # 꺼진 잡도 7일 안 실패는 선다
    assert _kind(job=_job(enabled=0), runs=[_run(F, 0)], fail=_fail(F)) == "fail"
    assert _kind(job=_job(enabled=0), runs=[OKRUN], fail=_fail(F), after=[OKRUN]) == "recovered"


def test_a_missed_slot_beats_recovery_and_a_failure_beats_a_miss():
    good = _run("2026-12-02T14:30:00", rid=9)
    assert _kind(runs=[good], fail=_fail(F), after=[good]) == "miss"
    assert _kind(runs=[_run(F, 0)], fail=_fail(F)) == "fail"


# ── 꺼 둔 저장소와 탈 난 저장소 ────────────────────────────────────────────

RJ = dict(catalog_key="", repo_key="rk")


def test_job_of_a_turned_off_repo_is_never_red_for_not_running():
    off = {"why": batch.REPO_OFF, "at": OLD}
    st = batch.job_state(_job(**RJ), [_sched()], [_run("2026-11-20T08:03:00")], None, NOW, (), off)
    assert (st["kind"], st["slot"], st["why"]) == ("on", None, "저장소가 꺼져 있어 돌지 않는다")
    assert _kind(job=_job(enabled=0, **RJ), repo=off) == "off"
    # 7일이 지난 실패도 빨강이 아니다(꺼진 잡과 같다). 7일 안 실패는 선다
    assert _kind(job=_job(**RJ), runs=[_run("2026-11-20T08:03:00", 0)], repo=off) == "on"
    assert _kind(job=_job(**RJ), runs=[_run(F, 0)], fail=_fail(F), repo=off) == "fail"


def test_job_of_a_broken_repo_stays_a_miss_and_names_the_reason():
    bad = {"why": "선언 파일의 문법이 틀렸다", "at": OLD}
    st = batch.job_state(_job(**RJ), [_sched()], [], None, NOW, (), bad)
    assert (st["kind"], st["why"]) == ("miss", "선언 파일의 문법이 틀렸다")


def test_a_repo_just_turned_back_on_did_not_miss_the_passed_slot():
    back = {"why": "", "at": "2026-12-03T14:00:00"}
    assert _kind(job=_job(**RJ), repo=back) == "on"
    assert _kind(job=_job(**RJ), repo=back, now="2026-12-04T09:00:00") == "miss"


# ── 질의 ─────────────────────────────────────────────────────────────────

@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    no_sessions(monkeypatch)
    c = tracker.connect()
    mark_catalog_registered(c)
    yield c
    c.close()


def _add(conn, name, *, cat=CMD, on=True, at="08:00", dow="*", updated=OLD, runs=(), repo="", trigger="schedule"):
    """잡 하나와 실행 행들((시각, ok, 상세))을 심고 시각 칸을 못 박는다."""
    jid = tracker.batch_job_create(conn, name, "" if repo else cat, name, enabled=on, repo_key=repo, trigger=trigger)
    if at:
        tracker.batch_sched_add(conn, jid, dow, at)
    for when, ok, detail in runs:
        conn.execute("INSERT INTO batch_run(job_id,schedule_id,at,slot,ok,detail) VALUES(?,NULL,?,'',?,?)", (jid, when, ok, detail))
    conn.execute("UPDATE batch_job SET created=?, updated=? WHERE id=?", (OLD, updated, jid))
    conn.execute("UPDATE batch_schedule SET created=?, updated=? WHERE job_id=?", (OLD, OLD, jid))
    conn.commit()
    return jid


GOOD = ("2026-12-03T08:03:00", 1, "끝")


def test_batch_recent_failures_counts_and_keeps_the_last_row(conn):
    a = _add(conn, "가", runs=[("2026-11-01T08:00:00", 0, "옛것"), ("2026-12-01T08:00:00", 0, "첫째"),
                               ("2026-12-02T08:00:00", 0, "둘째"), GOOD])
    b = _add(conn, "나", runs=[("2026-12-01T09:00:00", 0, "하나")])
    _add(conn, "다", runs=[GOOD])
    out = tracker.batch_recent_failures(conn, "2026-11-26T21:23:00")
    assert set(out) == {a, b}
    assert (out[a]["n"], out[a]["at"], out[a]["detail"]) == (2, "2026-12-02T08:00:00", "둘째")
    assert out[a]["id"] == conn.execute("SELECT id FROM batch_run WHERE detail='둘째'").fetchone()[0]
    assert tracker.batch_recent_failures(conn, "2026-12-02T08:00:00")[a]["n"] == 1      # 경계 시각은 든다


def test_recovery_is_found_beyond_the_shown_runs(conn):
    """실패 뒤 첫 성공이 보이는 다섯 줄 밖이어도 회복이다 — 그 뒤로 게이트가 접은 행만 쌓였다."""
    skips = [(f"2026-12-03T{h:02d}:00:00", 1, "게이트 — 발사 안 함: 초록") for h in range(8, 15)]
    good = ("2026-12-02T15:00:00", 1, "세션 abcd1234 발사")
    yes = _add(conn, "수리", cat=SES, runs=[(F, 0, "종료 1"), good] + skips)
    no = _add(conn, "안 돈 수리", cat=SES, runs=[(F, 0, "종료 1")] + skips)
    html = _page()
    assert _tile(html, yes).startswith('<article class="card bt st-recovered"')
    assert _tile(html, no).startswith('<article class="card bt st-fail"')


def test_page_query_count_does_not_grow_past_the_jobs(conn, monkeypatch):
    for i in range(12):
        _add(conn, f"잡{i}", runs=[(F, 0, "종료 1"), GOOD])
    seen = []
    real = tracker.connect

    def counted(*a, **k):
        c = real(*a, **k)
        c.set_trace_callback(seen.append)
        return c
    monkeypatch.setattr(tracker, "connect", counted)
    _page()
    assert sum("FROM batch_run" in s and "GROUP BY" in s for s in seen) == 1
    assert sum("FROM batch_schedule" in s for s in seen) == 1
    assert sum("FROM batch_run" in s for s in seen) == 12 + 1


# ── 화면 ─────────────────────────────────────────────────────────────────

def _page(**kw):
    return batch.render_page("tok", now=kw.pop("now", NOW), **kw)


def _tile(html, jid):
    i = html.rindex("<article", 0, html.index(f'data-key="job-{jid}"'))
    return html[i:html.index("</article>", i)]


def _text(h):
    h = re.sub(r'<span class="msr[^>]*>[^<]*</span>', "", h)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).strip()


def _side(h, on):
    """켜짐·꺼짐으로 두 벌 그린 글 가운데 지금 보이는 쪽만 남긴다(`.w-on`·`.w-off` 안에는 아이콘 말고 다른 span 이 없다)."""
    return re.sub(r'<span class="%s">(?:[^<]|<span class="msr[^>]*>[^<]*</span>)*</span>' % ("w-off" if on else "w-on"), "", h)


def _tail(html, jid, on=True):
    t = _side(_tile(html, jid), on)
    return _text(re.search(r'<span class="bt-tail">(.*?)</span></span></summary>', t, re.S).group(1))


def _health(html):
    return _text(re.search(r'<p class="bt-health [^"]*">(.*?)</p>', html, re.S).group(1))


def _sections(html):
    """자리 판(이슈 #20223 판 1) — `{판 이름: 판 HTML}`. 시험 DB 의 자기 저장소는 등록 표에 없어 핵심 잡 판 이름이 「관제소」다."""
    root = html[html.index("<div data-wd-tiles>"):html.index('<div class="fbox-zero"')]
    return {_text(re.search(r"<h2>(.*?)</h2>", s).group(1)): s for s in root.split('<details class="bt-sec')[1:]}


def _ons(sec):
    """판 안 켜짐 접이(`data-bt-ons`)부터 그 뒤 — 켜짐 타일 다음에는 꺼짐 타일만 온다."""
    return sec[sec.index('<details class="bt-ons" data-bt-ons open>'):]


def _ids(sec):
    return [int(x) for x in re.findall(r'<article [^>]*data-key="job-(\d+)"', sec)]


def test_sections_stand_in_order_and_each_job_stands_once(conn):
    _repo(conn)
    ok1 = _add(conn, "나중에 도는 잡", at="09:00", runs=[("2026-12-03T09:03:00", 1, "끝")])
    ok2 = _add(conn, "먼저 도는 잡", at="22:20", runs=[("2026-12-02T22:23:00", 1, "끝")])
    gone = _add(conn, "나 카탈로그 밖", cat="사라진키", runs=[GOOD])
    hook = _add(conn, "가 머지 뒤", repo="rk", trigger="merge", at="", runs=[GOOD])
    rec_old = _add(conn, "회복 하나", runs=[("2026-12-01T08:00:00", 0, "종료 1"), GOOD])
    rec_new = _add(conn, "회복 둘", on=False, runs=[(F, 0, "종료 1"), GOOD])
    miss = _add(conn, "놓친 잡", runs=[("2026-12-02T08:03:00", 1, "끝")])
    bad = _add(conn, "실패 잡", runs=[("2026-12-03T08:03:00", 0, "종료 1")])
    off = _add(conn, "꺼진 잡", on=False, updated="2026-12-01T14:40:00")
    html = _page()
    secs = _sections(html)
    # 자리 판(이슈 #20223 판 1) — 핵심 잡은 관제소 판, 선언에 없는 저장소 행·카탈로그 밖 행은 옛 행 판. 판 안 차례는 그대로다
    assert list(secs) == ["관제소", "옛 행"]
    assert _ids(secs["관제소"]) == [bad, miss, rec_new, rec_old, ok2, ok1, off]
    assert _ids(_ons(secs["관제소"])) == [ok2, ok1, off]
    assert _ids(secs["옛 행"]) == [hook, gone]                                  # 옛 행은 바뀐 때 최근 먼저(같으면 읽은 차례 — 이름 순)
    head = secs["관제소"]
    assert _text(head[head.index('<summary class="bt-sh">'):head.index("</summary>")]) == "관제소 실패 1 · 놓침 1 · 켜짐 5 · 꺼짐 2"
    tabs = re.findall(r'<article [^>]*tabindex="(-?\d)"', html)
    assert len(tabs) == 9 and tabs[0] == "0" and set(tabs[1:]) == {"-1"}
    assert html.count('<details name="bt" data-nav-space>') == 9


# ── 저장과 실행기가 남기는 시각(진짜 길로) ─────────────────────────────────

def _at(monkeypatch, when):
    monkeypatch.setattr(tracker, "_now", lambda: when)
    return when


def _state(html, jid):
    return re.match(r'<article class="card bt st-(\w+)', _tile(html, jid)).group(1)


def _save(conn, jid, at, now, **more):
    form = {}
    for s in tracker.batch_schedules(conn, jid):
        form.setdefault("sid", []).append(str(s["id"]))
        form.update({f'preset_{s["id"]}': ["daily"], f'at_{s["id"]}': [at or s["at"]]})
    if tracker.batch_job(conn, jid)["catalog_key"] == SES:
        form.update(model=[""], effort=[""])
    assert batch.handle_schedules(jid, dict(form, **more), now=now)[2] == f"/batch?saved={jid}"


@pytest.mark.parametrize("cat", [CMD, SES])
def test_a_schedule_saved_in_the_afternoon_is_never_a_miss_for_the_passed_time(conn, monkeypatch, cat):
    """저장은 이미 지난 오늘 몫을 소진해 둔다 — 스케줄 행만 보면 실행기가 잡고 죽은 것과 글자까지 같다."""
    jid = _add(conn, "잡", cat=cat, at="18:00", dow="3", runs=[("2026-11-26T18:03:00", 1, "끝")])
    _save(conn, jid, "08:00", _at(monkeypatch, "2026-12-03T14:00:00"))
    assert tracker.batch_schedules(conn, jid)[0]["last_run"] == "2026-12-03 08:00"
    for now in ("2026-12-03T14:01:00", "2026-12-03T16:00:00", "2026-12-04T08:14:00"):
        assert _state(_page(now=now), jid) == "on", now
    assert _state(_page(now="2026-12-04T08:15:00"), jid) == "miss"              # 진짜 예정이 지났다


def test_moving_todays_spent_slot_later_is_not_a_miss(conn, monkeypatch):
    """08:00 에 이미 돈 잡을 08:30 에 09:00 으로 옮겼다 — 오늘 몫은 쓴 것이라 09:00 에 안 돈다."""
    jid = _add(conn, "잡", runs=[GOOD])
    conn.execute("UPDATE batch_schedule SET last_run='2026-12-03 08:00' WHERE job_id=?", (jid,))
    conn.commit()
    _save(conn, jid, "09:00", _at(monkeypatch, "2026-12-03T08:30:00"))
    assert _state(_page(now="2026-12-03T12:00:00"), jid) == "on"


def test_a_job_made_or_turned_on_after_the_time_is_not_a_miss(conn, monkeypatch):
    on = _add(conn, "켠 잡", on=False)
    added = _add(conn, "스케줄을 더한 잡", at="22:00", runs=[("2026-12-02T22:03:00", 1, "끝")])
    now = _at(monkeypatch, "2026-12-03T14:00:00")
    new = {"new_preset": ["daily"], "new_at": ["08:00"]}
    batch.handle_toggle(on, {"on": ["1"]})
    made = int(batch.handle_new(dict(new, catalog_key=[CMD], name=["새 잡"]), now=now)[2].rsplit("=", 1)[1])
    _save(conn, added, "", now, **new)
    assert len(tracker.batch_schedules(conn, added)) == 2
    for later in ("2026-12-03T14:01:00", "2026-12-03T21:00:00"):
        html = _page(now=later)
        assert [_state(html, j) for j in (on, added, made)] == ["on"] * 3, later


def test_a_run_that_claimed_its_slot_and_died_turns_the_health_line_red(conn, monkeypatch):
    """tick 이 끊기면(유닛 시한 3분·재부팅) 슬롯만 쓰이고 행도 알림도 없다 — 한도가 지나면 첫 줄이 말한다."""
    jid = _add(conn, "죽은 잡", runs=[("2026-12-02T08:03:00", 1, "끝")])

    def cut(*a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(batch, "_launch", cut)
    now = _at(monkeypatch, "2026-12-03T14:00:05")
    with pytest.raises(KeyboardInterrupt):
        batch._fire(conn, tracker.batch_job(conn, jid), tracker.batch_schedules(conn, jid), now)
    assert len(tracker.batch_runs(conn, job_id=jid)) == 1
    assert _state(_page(now="2026-12-03T14:29:00"), jid) == "on"
    html = _page(now="2026-12-03T14:31:00")
    assert _state(html, jid) == "miss" and _health(html).startswith("예정 실행 놓침 1 ( 관제소 1 ) — ")


# ── 저장소가 막힌 잡의 화면 ────────────────────────────────────────────────

REPO_TASKS = """schema = 1
[repo]
base = "main"
[gate]
cmd = ["x"]
[[jobs]]
key = "cmd"
action = "command"
run = ["true"]
when = [{ at = "02:00" }]
[[jobs]]
key = "ses"
action = "session"
prompt = "한다"
when = [{ at = "02:00" }]
"""


def _repo(conn, key="rk", on=True, path="/없는/자리", error=""):
    """등록된 저장소 — `error` 가 있으면 선언이 깨졌고, `path` 가 비면 이 PC 에 안 묶였다."""
    repos.add(conn, key, github=f"o/{key}", base="main")
    if path:
        conn.execute("INSERT INTO executor_repo(executor_id,repo_key,local_path,trusted,manifest_sha,manifest_ok,manifest_text,"
                     "manifest_error,reported_at) VALUES('local',?,?,1,'',?,?,?,?)",
                     (key, path, int(not error), "" if error else REPO_TASKS, error, OLD))
    conn.execute("UPDATE repo SET enabled=?, created=?, updated=? WHERE key=?", (int(on), OLD, OLD, key))
    conn.commit()


LAST = ("2026-12-02T08:03:00", 1, "저장소 작업을 띄웠다(분리 실행)")


def _note(html):
    return _text(html[html.index('<div class="bt-note'):html.index('<div class="fbox-bar">')])


def test_page_of_a_turned_off_repo_promises_nothing(conn):
    _repo(conn, on=False)
    jid = _add(conn, "가 야간", repo="rk", runs=[LAST])
    hook = _add(conn, "나 머지", repo="rk", trigger="merge", at="", runs=[LAST])
    ok = _add(conn, "다 보통", runs=[GOOD])
    html = _page(saved=jid)
    for j in (jid, hook):
        assert _tail(html, j) == "저장소가 꺼져 있어 돌지 않는다 · 시작함 12-02 08:03"
    assert _tail(html, jid, False) == "꺼짐 · 시작함 12-02 08:03"
    t = _text(_side(_tile(html, jid), True))
    assert "다음 저장소가 꺼져 있어 돌지 않는다" in t and "12-04" not in t and "놓친 예정" not in t
    assert _health(html).startswith("켜진 잡은 모두 예정대로 돌았다")
    secs = _sections(html)                                                    # 선언에 없는 저장소 행은 옛 행 판(이슈 #20223)
    assert _ids(secs["관제소"]) == [ok] and _ids(secs["옛 행"]) == [jid, hook]      # 다음이 없는 잡은 끝에 이름 순
    assert "저장소가 꺼져 있어 돌지 않는다" in _note(html) and "다음 실행" not in _note(html) and "tick" not in _note(html)


@pytest.mark.parametrize("kw, why", [
    ({"error": "TOML 오류: 3행"}, "선언 파일의 문법이 틀렸다"),
    ({"error": "선언 파일이 없다: .watchdog/repo.toml"}, "선언 파일이 없다"),
    ({"error": "경로가 없다: /없는/자리"}, "저장소 폴더가 없다"),
    ({"path": ""}, "이 PC 에 묶은 폴더가 없다"),
    (None, "등록되지 않은 저장소다"),
])
def test_page_of_a_broken_repo_is_a_miss_with_the_reason(conn, kw, why):
    if kw is not None:
        _repo(conn, **kw)
    jid = _add(conn, "야간", repo="rk", runs=[LAST])
    html = _page(saved=jid)
    assert _state(html, jid) == "miss"
    assert _tail(html, jid) == f"예정 실행 놓침 · {why} · 12-03 08:00 몫 기록 없음 · 시작함 12-02 08:03"
    assert f"다음 저장소를 고칠 때까지 돌지 않는다 — {why}" in _text(_side(_tile(html, jid), True))
    assert why in _note(html) and "다음 실행" not in _note(html)


def test_page_measures_each_repo_once(conn, monkeypatch):
    _repo(conn)
    _repo(conn, "r2", on=False)
    ids = [_add(conn, f"잡{i}", repo=r, runs=[GOOD]) for i, r in enumerate(("rk", "rk", "rk", "r2", "r2"))]
    seen = []
    real = batch._repo_fact
    monkeypatch.setattr(batch, "_repo_fact", lambda c, k: seen.append(k) or real(c, k))
    html = _page()
    assert sorted(seen) == ["r2", "rk"]
    assert _tail(html, ids[0]) == "지난 성공 12-03 08:03 · 다음 12-04 08:00"


def test_no_problem_section_when_nothing_failed_or_missed(conn):
    _add(conn, "잡", runs=[GOOD])
    html = _page()
    assert list(_sections(html)) == ["관제소"]
    assert _health(html) == "켜진 잡은 모두 예정대로 돌았다 — 지금도 실패 0 · 놓침 0 · 7일 안 회복 0 (21:23 기준)"   # r2 판단 35
    assert 'class="bt-health ok"' in html
    sub = re.search(r'<p class="sub">(.*?)</p>', html).group(1)
    assert re.sub(r"<[^>]+>", "", sub) == "켜짐 1 · 지금도 실패 0 · 놓침 0 · 10분마다 확인"


def test_health_line_says_the_bad_numbers_once(conn):
    _add(conn, "놓친 잡", runs=[("2026-12-02T08:03:00", 1, "끝")])
    assert _health(_page()) == ("예정 실행 놓침 1 ( 관제소 1 ) — 지금도 실패 0 · 7일 안 회복 0 "
                                "(21:23 기준. 예정 시각 뒤 15분 넘게 기록이 없으면 놓침)")
    _add(conn, "실패 잡", runs=[("2026-12-03T08:03:00", 0, "종료 1")])
    html = _page()
    assert _health(html).startswith("지금도 실패 1 · 예정 실행 놓침 1 ( 관제소 2 ) — 7일 안 회복 0 (")
    assert 'class="bt-health bad"' in html


def test_health_line_when_nothing_is_on(conn):
    assert _health(_page()).startswith("켜진 잡이 없다 — ")
    _add(conn, "꺼진 잡", on=False)
    html = _page()
    assert _health(html).startswith("켜진 잡이 없다 — ") and 'class="bt-health idle"' in html


def test_tails_by_kind(conn):
    _repo(conn)
    rec = _add(conn, "회복", on=False, runs=[(F, 0, "종료 1"), ("2026-12-02T15:00:00", 1, "끝"), GOOD])
    bad = _add(conn, "실패", runs=[(F, 0, "종료 1"), ("2026-12-03T08:03:00", 0, "종료 1")])
    old = _add(conn, "옛 실패", at="", runs=[("2026-11-20T08:03:00", 0, "종료 1")])
    miss = _add(conn, "놓침", runs=[("2026-12-02T08:03:00", 1, "끝")])
    on = _add(conn, "켜짐", runs=[GOOD])
    ses = _add(conn, "세션", cat=SES, runs=[("2026-12-03T08:03:00", 1, "세션 abcd1234 발사")])
    gate = _add(conn, "접음", cat=SES, runs=[("2026-12-03T08:03:00", 1, "게이트 — 발사 안 함: 초록")])
    new = _add(conn, "새 잡", updated="2026-12-03T21:00:00")
    hook = _add(conn, "머지", repo="rk", trigger="merge", at="", runs=[GOOD])
    push = _add(conn, "푸시", repo="rk", trigger="push", at="", runs=[GOOD])
    run = _add(conn, "도는 중", repo="rk", runs=[("2026-12-03T08:03:00", 1, "저장소 작업을 띄웠다(분리 실행)")])
    gone = _add(conn, "밖", cat="사라진키", runs=[GOOD])
    off = _add(conn, "꺼짐", on=False, updated="2026-11-27T14:40:00")
    offr = _add(conn, "꺼짐 이력", on=False, updated="2026-11-27T14:40:00", runs=[("2026-11-20T08:03:00", 1, "끝")])
    h = _page()
    assert _tail(h, rec, False) == "회복 · 7일 실패 1 · 꺼짐 · 마지막 실패 12-02 13:52 · 그 뒤 성공 12-03 08:03"
    assert _tail(h, bad) == "지금도 실패 · 7일 실패 2 · 마지막 실패 12-03 08:03"
    assert _tail(h, old) == "지금도 실패 · 마지막 실패 11-20 08:03"
    assert _tail(h, miss) == "예정 실행 놓침 · 12-03 08:00 몫 기록 없음 · 지난 성공 12-02 08:03 · 다음 12-04 08:00"
    assert _tail(h, on) == "지난 성공 12-03 08:03 · 다음 12-04 08:00"      # 켜짐 낱말은 뺐다(r3 판단 92)
    assert _tail(h, on, False) == "꺼짐 · 지난 성공 12-03 08:03"
    assert _tail(h, ses) == "지난 발사 12-03 08:03 · 다음 12-04 08:00"
    assert _tail(h, gate) == "건너뜀 12-03 08:03 · 최근 1번 · 다음 12-04 08:00"      # 한 줄이면 「모두」를 뺀다
    assert _tail(h, new) == "실행 기록 없음 · 다음 12-04 08:00"
    assert _tail(h, hook) == "지난 성공 12-03 08:03 · 다음 머지 뒤"
    assert _tail(h, push) == "지난 성공 12-03 08:03 · 다음 push 뒤"
    assert _tail(h, run) == "시작함 12-03 08:03 · 다음 12-04 08:00"
    assert _tail(h, gone) == "지난 성공 12-03 08:03 · 자동 발사 안 함"
    assert _tail(h, off, False) == "꺼짐 · 11-27 14:40 에 바뀜 · 실행 기록 없음"
    assert _tail(h, offr, False) == "꺼짐 · 11-27 14:40 에 바뀜 · 마지막 실행 11-20 08:03 성공"


SKIP = "게이트 — 발사 안 함: 초록"


def test_skip_tail_carries_the_last_real_run_from_the_loaded_rows(conn, monkeypatch):
    """「건너뜀」만 보이는 꼬리(r3 판단 77·92) — 읽은 줄 안의 마지막 실제 실행을 잇는다. 같은 날이면 시각, 다른 날이면 날짜만.
    없으면 「최근 n번 모두」(시안 짧은 꼴). 질의를 더하지 않는다 — 실행 행은 잡마다 `RUNS_SHOWN` 줄 한 번만 읽는다."""
    same = _add(conn, "같은 날", cat=SES, runs=[("2026-12-03T05:03:00", 1, "세션 abcd1234 발사"), ("2026-12-03T08:03:00", 1, SKIP)])
    other = _add(conn, "다른 날", cat=SES, runs=[("2026-11-13T08:50:00", 1, "세션 abcd1234 발사"),
                                               ("2026-12-02T08:03:00", 1, SKIP), ("2026-12-03T08:03:00", 1, SKIP)])
    cmd = _add(conn, "흡수", runs=[GOOD, ("2026-12-03T09:03:00", 1, "건너뜀 — 08:00 스케줄에 흡수")])
    allskip = _add(conn, "모두", cat=SES, runs=[("2026-11-20T08:03:00", 1, "세션 abcd1234 발사")]
                   + [(f"{d}T08:03:00", 1, SKIP) for d in ("2026-11-29", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03")])
    seen = []
    real = tracker.batch_runs
    monkeypatch.setattr(tracker, "batch_runs", lambda *a, **k: seen.append(k.get("limit")) or real(*a, **k))
    h = _page()
    assert _tail(h, same) == "건너뜀 12-03 08:03 · 지난 발사 05:03 · 다음 12-04 08:00"
    assert _tail(h, other) == "건너뜀 12-03 08:03 · 지난 발사 11-13 · 다음 12-04 08:00"
    assert _tail(h, cmd) == "건너뜀 12-03 09:03 · 지난 성공 08:03 · 다음 12-04 08:00"
    assert _tail(h, allskip) == "건너뜀 12-03 08:03 · 최근 5번 모두 · 다음 12-04 08:00"   # 여섯째 줄의 발사는 안 읽었다
    assert _tail(h, allskip, False) == "꺼짐 · 건너뜀 12-03 08:03 · 최근 5번 모두"
    assert seen and set(seen) == {batch.RUNS_SHOWN}


def test_off_job_never_shows_a_next_date(conn):
    off = _add(conn, "꺼진 잡", on=False)
    rec = _add(conn, "꺼진 회복", on=False, runs=[(F, 0, "종료 1"), GOOD])
    html = _page()
    for jid in (off, rec):
        t = _text(_side(_tile(html, jid), False))
        assert "꺼져 있어 돌지 않는다" in t and "12-04" not in t


def test_on_off_words_are_drawn_twice_so_the_tile_can_fix_itself(conn):
    """스위치를 누른 뒤 화면을 다시 읽기 전까지 CSS(`.off`)만으로 상태 아이콘·첫 낱말·「다음」이 맞는다."""
    jid = _add(conn, "잡", runs=[GOOD])
    html = _page()
    tail = _tail(html, jid, False)
    assert tail.startswith("꺼짐 · ") and "다음" not in tail
    t = _tile(html, jid)
    ic = t[:t.index('class="bt-txt"')]
    assert re.search(r'<span class="w-on"><span class="msr[^>]*>schedule<', ic)
    assert re.search(r'<span class="w-off"><span class="msr[^>]*>pause_circle<', ic)
    assert "꺼져 있어 돌지 않는다" in _text(_side(t, False)) and "꺼져 있어 돌지 않는다" not in _text(_side(t, True))
    assert ".w-off,.off .w-on{display:none}" in ui.BATCH_CSS and ".off .w-off{display:inline}" in ui.BATCH_CSS


def test_more_than_nine_on_jobs_fold(conn):
    ids = [_add(conn, f"잡{i:02d}", at=f"09:{i:02d}", runs=[(f"2026-12-03T09:{i:02d}:30", 1, "끝")]) for i in range(11)]
    sec = _ons(_sections(_page())["관제소"])
    head, fold = sec.split('<details class="bt-more">')
    assert _ids(head) == ids[:9] and _ids(fold) == ids[9:] and batch.ON_SHOWN == 9
    assert _text(fold[:fold.index("</summary>")]) == "켜짐 2개 더"
    assert _text(head[:head.index("</summary>")]) == "켜짐 11개"                 # 폰 켜짐 접이 머리(r2 몫 2)


def test_nine_on_jobs_do_not_fold(conn):
    for i in range(9):
        _add(conn, f"잡{i}", runs=[GOOD])
    assert '<details class="bt-more">' not in _page()


def test_off_jobs_changed_within_seven_days_stay_open(conn):
    new = _add(conn, "방금 끔", on=False, updated="2026-11-27T14:40:00")
    edge = _add(conn, "딱 이레", on=False, updated="2026-11-26T21:23:00")
    olds = [_add(conn, n, on=False, updated="2026-11-26T21:22:59") for n in ("가", "나", "다", "라")]
    sec = _sections(_page())["관제소"]
    head, fold = sec.split('<details class="bt-more">')
    assert _ids(head) == [new, edge] and _ids(fold) == olds
    assert _text(fold[:fold.index("</summary>")]) == "꺼진 지 7일 넘은 4 — 가 · 나 · 다 외"
    assert '<span class="bt-names">' in fold                      # 폰은 이름을 안 보인다(CSS)
    assert "bt-ons" not in head                                   # 켜진 잡이 없으면 켜짐 접이도 없다


def test_expanded_part_holds_values_switch_run_edit_and_history(conn):
    runs = [("2026-12-01T08:03:00", 1, "끝"), ("2026-12-02T13:52:00", 0, "종료 1 — " + "가" * 300)] \
        + [(f"2026-12-03T{h:02d}:03:00", 1, f"끝 {h}") for h in range(8, 14)]
    jid = _add(conn, "잡", runs=runs)
    head, x = _tile(_page(), jid).split("</summary>", 1)
    assert "<summary data-nav-main" in head
    assert not re.search(r"<(button|form|a|input|select)\b", head)      # 타일 머리는 통째로 누르는 자리 하나다
    assert f'<div class="bt-x" data-job="{jid}">' in x and " id=" not in x
    for action in ("toggle", "run", "schedules", "delete"):
        f = x[x.index(f'action="/batch/{jid}/{action}"'):]
        assert '<input type="hidden" name="token" value="tok">' in f[:f.index("</form>")], action
    vals = _side(x[x.index('<dl class="bt-vals">'):x.index("</dl>")], True)
    assert _text(vals).startswith("스케줄 매일 08:00 다음 12-04 08:00 마지막 실패 12-02 13:52")
    assert "가" * 300 in vals                                           # 실패 글은 자르지 않는다
    hist = re.search(r'<ul class="bt-runs">(.*?)</ul>', x, re.S).group(1)
    assert hist.count("<li") == 5 and "12-03 13:03" in hist and "12-03 08:03" not in hist and "종료 1" not in hist
    assert '<details class="bt-edit"><summary' in x and "스케줄 편집" in x and "세션 옵션" not in x


def test_missed_slot_is_named_in_the_values(conn):
    jid = _add(conn, "놓친 잡", runs=[("2026-12-02T08:03:00", 1, "끝")])
    assert "놓친 예정 12-03 08:00" in _text(_tile(_page(), jid))


def test_last_failure_outside_the_shown_runs_still_links(conn, monkeypatch):
    fake = fake_sessions(monkeypatch)
    iid = tracker.create(conn, "실존", size="M")
    skips = [(f"2026-12-03T{h:02d}:00:00", 1, "게이트 — 발사 안 함: 초록") for h in range(8, 14)]
    jid = _add(conn, "수리", cat=SES, runs=[(F, 0, f"발사 실패 #{iid}\n세션 abcd1234 발사")] + skips)
    vals = _tile(_page(), jid)
    vals = vals[vals.index('<dl class="bt-vals">'):vals.index("</dl>")]
    assert f'href="/issues/{iid}"' in vals
    assert [c for c in fake.calls if c[0] == "resolve_refs"] == [("resolve_refs", ["abcd1234"])]       # 화면 한 장에 한 번


def test_session_job_names_its_options_and_edit(conn):
    jid = _add(conn, "세션 잡", cat=SES)
    tracker.batch_job_set_launch_opts(conn, jid, "sonnet", "xhigh")
    t = _tile(_page(), jid)
    assert "매일 08:00 · model sonnet · effort xhigh" in _text(t) and "스케줄·세션 옵션 편집" in t


def test_out_of_catalog_job_says_it_never_fires(conn):
    jid = _add(conn, "밖", cat="사라진키", runs=[GOOD])
    assert "다음 자동으로 돌지 않는다 — 카탈로그에 없는 잡이다" in _text(_tile(_page(), jid))


def test_history_words_and_icons(conn):
    jid = _add(conn, "잡", cat=SES, runs=[("2026-12-03T05:03:00", 0, "발사 실패"), ("2026-12-03T06:03:00", 1, "게이트 — 발사 안 함: 초록"),
                                          ("2026-12-03T08:03:00", 1, "세션 abcd1234 발사")])
    li = re.findall(r'<li class="([a-z]+)">(.*?)</li>', _tile(_page(), jid), re.S)
    assert [c for c, _ in li] == ["idle", "idle", "bad"]                 # 발사함은 성공이 아니다 — 회색(r3 판단 66)
    assert [re.search(r'aria-hidden="true">(\w+)<', b).group(1) for _, b in li] == ["play_circle", "check", "report_problem"]
    for word, (_, b) in zip(("발사함", "건너뜀", "실패"), li):
        assert word in _text(b)
    assert batch.SESSION_RESULT_NOTE in li[0][1] and batch.SESSION_RESULT_NOTE not in li[1][1]
    assert batch.SKIP_NOTE in li[1][1] and batch.SKIP_NOTE not in li[0][1] + li[2][1]
    cmd = _add(conn, "명령", runs=[GOOD])
    ok = re.findall(r'<li class="([a-z]+)">(.*?)</li>', _tile(_page(), cmd), re.S)
    assert [c for c, _ in ok] == ["ok"] and ">check_circle<" in ok[0][1]          # 초록 체크는 「성공」에만


def test_long_run_text_folds_and_keeps_its_end(conn):
    """명령의 실패 이유는 출력 끝에 선다 — 접은 글에도 끝이 남고, 펴면 전부다."""
    long = "종료 1 — " + "진행 줄 " * 60 + "이유: pytest core"
    jid = _add(conn, "잡", runs=[("2026-12-02T08:03:00", 1, "짧다"), ("2026-12-03T08:03:00", 1, long)])
    li = re.findall(r"<li [^>]*>(.*?)</li>", _tile(_page(), jid), re.S)
    short = re.search(r'<details class="bt-d"><summary><span>(.*?)</span>', li[0], re.S).group(1)
    assert short.startswith("종료 1 — …") and short.endswith("이유: pytest core") and len(short) <= batch.LONG_DETAIL
    assert long in li[0] and "<details" not in li[1]


# ── 배너 ─────────────────────────────────────────────────────────────────

def test_banners_stand_under_the_health_line_with_the_job_name(conn):
    jid = _add(conn, "보고 <잡>", runs=[GOOD])
    _add(conn, "다른 잡", runs=[GOOD])
    for kw, title in (({"saved": jid}, "저장했다"), ({"raced": jid}, "이미 처리됐다"), ({"gated": jid}, "조건이 아니라 안 띄웠다")):
        html = _page(**kw)
        i = html.index(title)
        assert html.index('class="bt-health ') < i < html.index('<div class="fbox-bar">')
        assert "보고 &lt;잡&gt;" in html[i:i + 60] and html.count(title) == 1
    assert 'class="bt-note' not in _page(saved=9999) and 'class="alert"' not in _page(saved=jid)


def test_saved_banner_of_an_off_job_says_it_will_not_run(conn):
    jid = _add(conn, "꺼진 잡", on=False)
    html = _page(saved=jid)
    box = html[html.index('<div class="bt-note'):html.index('<div class="fbox-bar">')]
    assert "꺼져 있어 돌지 않는다" in box and "2026-12-04" not in box


# ── 스위치 ───────────────────────────────────────────────────────────────

def _on(jid):
    c = tracker.connect()
    try:
        return bool(tracker.batch_job(c, jid)["enabled"])
    finally:
        c.close()


def test_toggle_takes_an_explicit_value_and_flips_without_one(conn):
    jid = _add(conn, "잡")
    for form, want in (({"on": ["0"]}, False), ({"on": ["0"]}, False), ({"on": ["1"]}, True), ({"on": ["1"]}, True),
                       ({}, False), ({"on": ["예"]}, True), ({"on": [""]}, False)):
        assert batch.handle_toggle(jid, form) == (200, "", "/batch")
        assert _on(jid) is want, form
    assert batch.handle_toggle(9999, {"on": ["1"]})[0] == 404


def test_toggle_to_the_same_value_does_not_touch_the_changed_time(conn):
    """켜진 잡에 「켬」이 또 오면 쓰지 않는다 — `updated` 가 밀리면 놓친 예정이 화면에서 사라진다."""
    jid = _add(conn, "잡")
    batch.handle_toggle(jid, {"on": ["1"]})
    assert conn.execute("SELECT updated FROM batch_job WHERE id=?", (jid,)).fetchone()[0] == OLD


def test_switch_sends_what_it_will_become(conn):
    on, off = _add(conn, "켠 잡", runs=[GOOD]), _add(conn, "끈 잡", on=False)
    html = _page()
    for jid, val, checked in ((on, "0", "true"), (off, "1", "false")):
        t = _tile(html, jid)
        f = t[t.index(f'action="/batch/{jid}/toggle"'):]
        f = f[:f.index("</form>")]
        assert f'<input type="hidden" name="on" value="{val}">' in f
        assert f'<button type="submit" role="switch" aria-checked="{checked}" class="bt-sw" data-bt-sw>' in f
        assert "스케줄대로 돌기" in f


def test_toggle_route_passes_the_value(conn, monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    jid = _add(conn, "잡")
    with LiveConsole() as c:
        for _ in range(2):                                       # 같은 값을 두 번 보내도 그대로 꺼짐이다
            c.post(f"/batch/{jid}/toggle", {"token": "tok", "on": "0"})
            assert _on(jid) is False


# ── 지금 실행 확인 ────────────────────────────────────────────────────────

def test_run_confirmation_says_session_only_when_one_is_launched(conn):
    _repo(conn)
    assert repos.manifest(conn, "rk") is not None
    ses, cmd = _add(conn, "주간보고", cat=SES), _add(conn, "디스크 비우기")
    rs, rc = (tracker.batch_job_create(conn, f"repo.rk.{k}", "", f"저장소 {k}", repo_key="rk") for k in ("ses", "cmd"))
    for jid, want in ((ses, "주간보고 세션을 한 번 띄운다."), (rs, "저장소 ses 세션을 한 번 띄운다."),
                      (cmd, "디스크 비우기 작업을 한 번 돌린다."), (rc, "저장소 cmd 작업을 한 번 돌린다.")):
        code, body, loc = batch.handle_run(jid, {"token": ["t"]})
        text = _text(body[body.index('class="alert'):body.index("그만두기")])
        assert (code, loc) == (200, "") and want in text and ("세션" in text) is (jid in (ses, rs)), want
        assert ("정말 지금 띄울까" if jid in (ses, rs) else "정말 지금 돌릴까") in text


# ── 자산 ─────────────────────────────────────────────────────────────────

def test_batch_css_lives_on_this_screen_only(conn):
    with open(os.path.join(os.path.dirname(ui.__file__), "web", "shell.css"), encoding="utf-8") as f:
        shell = f.read()
    assert not re.search(r"(?m)^\s*\.bt[\s.:>{-]", shell)
    assert ".tilegrid{" in shell and ".btn.icon{" in shell
    assert f"<style>{ui.BATCH_CSS}</style>" in _page()
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b(?=[;} ])", re.sub(r"/\*.*?\*/", "", ui.BATCH_CSS, flags=re.S))      # 색은 토큰만
