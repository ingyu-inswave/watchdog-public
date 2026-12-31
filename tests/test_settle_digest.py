"""#20794 Task 4 — 정한 대로 만든 이슈(`issue-dispose … --settled`)와 둘로 나눈 요약: 저녁 「세션이 정한 것」, 아침 「위임대기 풀기」."""
import datetime
import json
import re

import pytest

import batch
import config
import dispatch
import disposition
import issues
import settle
import settleflip
import tracker
from helpers import capture_notes, new_issue

HOLD, STAY, LAUNCH = tracker.DISPOSE_HOLD_TAG, tracker.NO_LAUNCH_TAG, tracker.DISPOSE_LAUNCH_TAG
REG = ["등록만 — 이슈로 남긴다", "등록하고 바로 띄운다 — 세션이 고친다", "기록만 남긴다 — 이슈를 안 만든다"]
F = {"title": "단추 자리 어긋남", "body": "재현: 창을 좁힌다", "why": "판 밖", "size": "S"}


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    """제품과 시험이 오늘 12:00 에 멈춘 한 시계를 읽는다."""
    noon = datetime.date.today().isoformat() + "T12:00:00"
    monkeypatch.setattr(tracker, "_now", lambda: noon)
    monkeypatch.setattr(tracker, "today_str", lambda: noon[:10])
    tracker.clear_src()
    yield
    tracker.clear_src()


def _t(days=0, minutes=0):
    d = datetime.datetime.fromisoformat(tracker._now()) + datetime.timedelta(days=days, minutes=minutes)
    return d.strftime("%Y-%m-%dT%H:%M:%S")


class Emit:
    def __init__(self, ret=(True, "")):
        self.ret, self.calls = ret, []

    def __call__(self, kind, title, **kw):
        self.calls.append((kind, title, kw))
        return self.ret


@pytest.fixture
def launches(monkeypatch):
    """발사 대역 — 부른 (이슈, by) 를 모은다. `during` 은 띄우는 사이 끼어드는 일이다."""
    class Got:
        calls, line, during = [], "launched · stub1234 (시험)", None
    got = Got()
    got.calls = []

    def stub(conn, iid, last, **kw):
        got.calls.append((iid, kw))
        if got.during:
            got.during(iid)
        return got.line
    monkeypatch.setattr(issues, "_auto_launch", stub)
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    return got


def _decide(conn, iid, opt=1, kind="outside", title="[판 밖 등록] 단추 자리", mode="settled", opts=REG):
    """세션이 묻지 않고 정한 결정 하나 → (번호, 주소)."""
    import decisions
    did, seq = decisions.record_self_decision(conn, iid, title=title, chose=opts[opt - 1],
                                              over=opts[:opt - 1] + opts[opt:], why="화면이 좁다", opt=opt)
    if kind is not None:
        settle.record(conn, did, iid, kind, opt, mode)
    return did, f"{iid}.{seq}"


def _dispose(conn, ob, settled, kind="등록만", **extra):
    return disposition.act(conn, kind, ob.iid, dict(F, settled=settled, **extra), ob.sid, agents=ob.agents, bin_="/wd/bin")


def _made(conn, ob, opt=2, kind="outside", **extra):
    did, addr = _decide(conn, ob.iid, opt, kind)
    code, text = _dispose(conn, ob, addr, **extra)
    assert code == 200, text
    return did, int(re.search(r"등록만 #(\d+)", text)[1])


def _tags(conn, iid):
    return set(filter(None, (tracker.get(conn, iid)["tags"] or "").split(",")))


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _line(conn, did):
    return conn.execute("SELECT * FROM settled WHERE did=? AND q=0", (did,)).fetchone()


def _issues(conn):
    return conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]


# ---- 이관 ----

OLD_NAME = "위임 처분 요약"


def _job(conn, at="09:10", *, name=OLD_NAME, enabled=True, last_run=None):
    jid = tracker.batch_job_create(conn, "dispose-digest", "dispose-digest", name, enabled=enabled)
    tracker.batch_sched_add(conn, jid, "*", at, last_run=last_run)
    return jid


def _ats(conn, jid):
    return [(s["dow"], s["at"]) for s in tracker.batch_schedules(conn, jid)]


def test_migration_moves_only_untouched_time(conn):
    jid = _job(conn)
    assert batch.ensure_settle_20794(conn, _t())
    assert _ats(conn, jid) == [("*", "18:30")] and tracker.batch_job(conn, jid)["name"] == "세션이 정한 것"
    assert batch.ensure_settle_20794(conn, _t()) == []
    tracker.batch_sched_set(conn, tracker.batch_schedules(conn, jid)[0]["id"], "*", "09:10")   # 사람이 되돌린 시각은 둔다
    assert batch.ensure_settle_20794(conn, _t()) == [] and _ats(conn, jid) == [("*", "09:10")]


@pytest.mark.parametrize("at, enabled", [("08:00", True), ("09:10", False)])
def test_migration_leaves_changed_or_off(conn, at, enabled):
    jid = _job(conn, at, enabled=enabled)
    batch.ensure_settle_20794(conn, _t())
    assert _ats(conn, jid) == [("*", at)] and bool(tracker.batch_job(conn, jid)["enabled"]) is enabled


def test_migration_leaves_added_schedule(conn):
    jid = _job(conn)
    tracker.batch_sched_add(conn, jid, "4", "17:00")
    batch.ensure_settle_20794(conn, _t())
    assert _ats(conn, jid) == [("*", "09:10"), ("4", "17:00")]


def test_migration_keeps_a_name_the_person_chose(conn):
    jid = _job(conn, name="아침 모음")
    batch.ensure_settle_20794(conn, _t())
    assert tracker.batch_job(conn, jid)["name"] == "아침 모음" and _ats(conn, jid) == [("*", "18:30")]


def test_migration_after_the_evening_does_not_fire_now(conn):
    """배포가 18:30 을 지난 뒤면 오늘 몫은 쓴 것으로 둔다 — 그 전이면 오늘 저녁에 돈다."""
    day = _t()[:10]
    late = _job(conn, last_run=f"{day} 09:10")
    batch.ensure_settle_20794(conn, f"{day}T20:00:00")
    job, [s] = tracker.batch_job(conn, late), tracker.batch_schedules(conn, late)
    assert not batch.is_due(job, s, f"{day}T20:10:00")


def test_migration_before_the_evening_runs_today(conn):
    day = _t()[:10]
    jid = _job(conn, last_run=f"{day} 09:10")
    batch.ensure_settle_20794(conn, f"{day}T11:00:00")
    job, [s] = tracker.batch_job(conn, jid), tracker.batch_schedules(conn, jid)
    assert not batch.is_due(job, s, f"{day}T11:10:00") and batch.is_due(job, s, f"{day}T18:30:00")


def _running_console(conn, *, removed=False):
    """이미 도는 관제소 — 앞 판의 잡이 모두 심겼고 `dispose-release` 만 모른다."""
    tracker.setting_set(conn, batch.SEED_MARKER_KEY, "1")
    for key in batch.CATALOG:
        if key != "dispose-release":
            tracker.setting_set(conn, batch.register_marker_key(key), "1")
    return None if removed else _job(conn)


@pytest.mark.parametrize("removed", [False, True])
def test_running_console_gets_the_morning_job(conn, monkeypatch, removed):
    jid = _running_console(conn, removed=removed)
    for name in batch.RUNNERS:
        monkeypatch.setitem(batch.RUNNERS, name, lambda: (True, "스텁"))
    day = _t()[:10]
    batch.run_due(f"{day}T11:00:00")
    new = tracker.batch_job_by_key(conn, "dispose-release")
    assert new["name"] == "위임대기 풀기" and new["enabled"] and _ats(conn, new["id"]) == [("*", "09:10")]
    old = tracker.batch_job_by_key(conn, "dispose-digest")
    assert old is None if removed else _ats(conn, jid) == [("*", "18:30")]


def test_catalog_has_both_jobs():
    digest, rel = batch.CATALOG["dispose-digest"], batch.CATALOG["dispose-release"]
    assert (digest["name"], digest["seed"]) == ("세션이 정한 것", [("*", "18:30")])
    assert (rel["name"], rel["seed"], rel["action"]) == ("위임대기 풀기", [("*", "09:10")], "command")
    assert batch.RUNNERS[digest["run"]] is disposition.run_batch and batch.RUNNERS[rel["run"]] is disposition.run_release_batch


# ---- 저녁 ----

def test_digest_sends_with_only_settled(conn, origin_bound):
    _decide(conn, origin_bound.iid, 2, "fork", title="줄 간격", opts=["좁게 — 더 선다", "넓게 — 편하다"])
    emit = Emit()
    ok, line = disposition.run_digest(conn, _t(minutes=1), emit=emit)
    assert ok and "정한 것 1" in line and line.endswith("· 보냄")
    [(kind, title, kw)] = emit.calls
    assert kind == "dispose" and title == "세션이 정한 것 1건"
    assert kw["url"] == f"{config.OPS_SVC_BASE}/decisions?f=revert&day={_t()[:10]}"
    assert kw["body"].splitlines() == ["설계 갈림길 1", f"#{origin_bound.iid} 줄 간격 → 넓게"]


def test_digest_counts_settled_and_dispositions_once(conn, origin_bound):
    """정한 대로 만든 이슈는 결정 하나로만 센다. 작은 갈림길, 물은 것, 답이 없어 제안대로 된 것은 안 센다."""
    _made(conn, origin_bound)
    assert disposition.act(conn, "기록만", origin_bound.iid, dict(F, title="이미 적힌 것"), origin_bound.sid,
                           agents=origin_bound.agents)[0] == 200
    _decide(conn, origin_bound.iid, kind=None, title="작은 갈림길")
    _decide(conn, origin_bound.iid, kind="screen", title="물은 것", mode="asked")
    did, _addr = _decide(conn, origin_bound.iid, kind=None, title="제안대로 된 것")
    conn.execute("UPDATE issue_decision SET answered_by='default' WHERE id=?", (did,))
    conn.execute("INSERT INTO settled(did, q, issue_id, kind, rec, mode, at) VALUES(?, 2, ?, 'fork', 1, 'settled', ?)",
                 (did, origin_bound.iid, _t()))          # 승인 묶음 속 갈림길
    conn.commit()
    assert disposition.digest(conn, _t(minutes=-1), _t())["title"] == "세션이 정한 것 2건"


def test_digest_window_starts_at_the_last_sent(conn, origin_bound):
    _decide(conn, origin_bound.iid, 1, "fork", title="줄 간격")
    assert disposition.run_digest(conn, _t(minutes=1), emit=Emit((False, "mute")))[0]
    emit = Emit()
    assert disposition.run_digest(conn, _t(days=1), emit=emit)[0] and emit.calls[0][1] == "세션이 정한 것 1건"
    again = Emit()
    assert disposition.run_digest(conn, _t(days=2), emit=again)[0] and again.calls == []


def test_digest_quiet_day(conn, origin_bound):
    """정한 것도 처분도 없으면 안 보낸다 — 거절은 사람에게 카드로 갔다."""
    assert disposition.act(conn, "기록만", origin_bound.iid, dict(F, title="운영 로그"), origin_bound.sid,
                           agents=origin_bound.agents)[0] == 409
    emit = Emit()
    ok, line = disposition.run_digest(conn, _t(minutes=1), emit=emit)
    assert ok and emit.calls == [] and "실을 것 없음" in line


def _brake(conn, at, text="「화면 세부」 종류를 껐다"):
    tracker.setting_set(conn, settle.OFF_WHY + "screen", json.dumps({"at": at, "text": text}, ensure_ascii=False))


def test_braked_kind_leads_the_body(conn, origin_bound):
    _decide(conn, origin_bound.iid, 1, "fork", title="줄 간격")
    _brake(conn, _t())
    assert disposition.digest(conn, _t(minutes=-1), _t())["body"].splitlines()[0] == "「화면 세부」 종류를 껐다"
    _brake(conn, _t(days=-3))                        # 지난 창에서 꺼졌다
    assert "껐다" not in disposition.digest(conn, _t(minutes=-1), _t())["body"]
    tracker.setting_set(conn, settle.OFF_WHY + "screen", "깨진 글")
    assert disposition.digest(conn, _t(minutes=-1), _t())["title"] == "세션이 정한 것 1건"


def test_held_issue_made_after_the_evening_is_reported_next_time(conn, origin_bound):
    """정한 것은 어제 알림에 실렸고 이슈는 그 뒤에 만들었다 — 보고돼야 풀리므로 0건이어도 보낸다."""
    did, addr = _decide(conn, origin_bound.iid, 2)
    assert disposition.run_digest(conn, _t(minutes=1), emit=Emit())[0]
    code, text = _dispose(conn, origin_bound, addr)
    assert code == 200
    new = _line(conn, did)["made_issue"]
    emit = Emit()
    assert disposition.run_digest(conn, _t(minutes=2), emit=emit)[0]
    [(_k, title, kw)] = emit.calls
    assert title == "세션이 정한 것 — 다음 날 아침 풀릴 이슈 1건"
    assert f"#{new} {F['title']} — 다음 날 아침 풀리면서 바로 뜬다" in kw["body"]
    assert any(t.startswith("[위임 보고]") for t in _logs(conn, new))


def test_issues_that_will_launch_come_first(conn, origin_bound):
    """상한에 잘려도 저절로 뜰 이슈는 보인다 — 어제 알린 결정으로 뒤늦게 만든 것과 오늘 정한 것 둘 다."""
    did, addr = _decide(conn, origin_bound.iid, 2)
    _evening(conn)
    assert _dispose(conn, origin_bound, addr)[0] == 200
    late = _line(conn, did)["made_issue"]
    late_at = _t(minutes=1)
    for n in range(disposition.DIGEST_MAX_ITEMS + 3):
        _decide(conn, origin_bound.iid, 1, "fork", title=f"갈림길 {n}")
    _did, today = _made(conn, origin_bound, title="오늘 발견")
    conn.execute("UPDATE settled SET at=? WHERE did<>?", (late_at, did))
    conn.commit()
    body = disposition.digest(conn, late_at, late_at)["body"].splitlines()
    rows = [t for t in body if t.startswith("#")]
    assert len(rows) == disposition.DIGEST_MAX_ITEMS and "외 " in body[-1]
    assert "등록하고 바로 띄운다" in rows[0] and rows[1].startswith(f"#{late} ") and "뜬다" in rows[1]
    assert {LAUNCH, HOLD} <= _tags(conn, today)


def test_digest_leaves_out_what_the_person_already_changed(conn, origin_bound, launches):
    """그새 뒤집거나 다시 연 결정은 세지도 싣지도 않는다."""
    flipped, _addr = _decide(conn, origin_bound.iid, 1, "fork", title="뒤집은 것")
    opened, _addr = _decide(conn, origin_bound.iid, 1, "fork", title="다시 연 것")
    _decide(conn, origin_bound.iid, 1, "fork", title="그대로인 것")
    new = _line(conn, _made(conn, origin_bound)[0])["made_issue"]
    made = conn.execute("SELECT did FROM settled WHERE made_issue=?", (new,)).fetchone()[0]
    _flip(conn, flipped, 2)
    _flip(conn, made, 1)
    conn.execute("UPDATE issue_decision SET state='open', answered_by='' WHERE id=?", (opened,))
    conn.commit()
    d = disposition.digest(conn, _t(minutes=-1), _t())
    assert d["title"] == "세션이 정한 것 1건" and "그대로인 것" in d["body"] and "설계 갈림길 1" in d["body"]
    assert "뒤집은 것" not in d["body"] and "다시 연 것" not in d["body"] and "바로 띄운다" not in d["body"]
    assert f"#{new} " not in d["body"]                  # 사람이 남기라고 한 이슈는 풀리지 않으니 풀린다는 줄도 없다


# ---- 아침 ----

def _evening(conn, days=0):
    assert disposition.run_digest(conn, _t(days=days), emit=Emit())[0]


def test_release_runs_in_morning_job_only(conn, origin_bound, launches):
    _did, old = _made(conn, origin_bound, opt=1)
    _evening(conn)
    _evening(conn, days=1)
    assert {HOLD, STAY} <= _tags(conn, old)                         # 저녁 작업은 풀지 않는다
    _did, fresh = _made(conn, origin_bound, opt=1, title="다른 발견")
    ok, line = disposition.run_release(conn, _t(days=1))
    assert ok and "풀림 1" in line
    assert not {HOLD, STAY} & _tags(conn, old) and {HOLD, STAY} <= _tags(conn, fresh)     # 보고 안 된 것은 그대로다
    assert launches.calls == []                                    # 「등록만」은 풀리기만 한다


def test_release_same_day_does_nothing(conn, origin_bound, launches):
    _did, new = _made(conn, origin_bound)
    _evening(conn)
    disposition.run_release(conn, _t(minutes=5))
    assert {HOLD, STAY, LAUNCH} <= _tags(conn, new) and launches.calls == []


def test_release_launches_marked(conn, origin_bound, launches):
    _did, new = _made(conn, origin_bound)
    _evening(conn)
    ok, line = disposition.run_release(conn, _t(days=1))
    assert ok and "띄움 1" in line
    [(iid, kw)] = launches.calls
    assert iid == new and kw["by"] == "queue" and kw["acct_park"] is False
    assert not {HOLD, STAY, LAUNCH} & _tags(conn, new)
    disposition.run_release(conn, _t(days=2))
    assert len(launches.calls) == 1


@pytest.mark.parametrize("line, ok", [("launch-failed: rc=1", False), ("launch-held: 계정 여유가 없다", True),
                                      ("launch-failed: 발사 자리를 못 읽었다 — 시험", False),       # 띄우기 앞에서 진 것 — rc 가 없어도 안 떴다
                                      ("launch-failed: 세션 이름을 못 지었다 — 시험 (발사 안 함)", False)])
def test_unlaunched_issue_goes_again_next_morning(conn, origin_bound, launches, line, ok):
    _did, new = _made(conn, origin_bound)
    _evening(conn)
    launches.line = line
    got = disposition.run_release(conn, _t(days=1))
    assert got[0] is ok and "띄움 0" in got[1]
    assert LAUNCH in _tags(conn, new) and not {HOLD, STAY} & _tags(conn, new)
    launches.line = "launched · stub1234"
    disposition.run_release(conn, _t(days=2))
    assert [i for i, _kw in launches.calls] == [new, new] and LAUNCH not in _tags(conn, new)


def _boom(launches, iid):
    def boom(n):
        if n == iid:
            raise RuntimeError("시험")
    launches.during = boom


def test_broken_launch_does_not_stop_the_rest(conn, origin_bound, launches):
    _d, a = _made(conn, origin_bound)
    _d, b = _made(conn, origin_bound, title="다른 발견")
    _evening(conn)
    _boom(launches, a)
    ok, line = disposition.run_release(conn, _t(days=1))
    assert not ok and "띄움 1" in line and "RuntimeError" in line
    assert [i for i, _kw in launches.calls] == [a, b] and LAUNCH not in _tags(conn, b)


@pytest.mark.parametrize("line", [None, "launch-failed: rc=0 — 후속 이슈는 등록됐다, 발사는 관제소에서",
                                  "launch-failed: TimeoutExpired — 세션은 떠 있을 수도 있다(시스템 탭 확인)"])
def test_launch_that_may_have_started_is_left_to_the_person(conn, origin_bound, launches, monkeypatch, line):
    """세션이 떴을 수도 있는 실패는 다시 안 띄운다 — 둘이 되느니 사람이 확인한다. `None` 은 예외다."""
    capture_notes(monkeypatch)
    _did, new = _made(conn, origin_bound)
    _evening(conn)
    if line is None:
        _boom(launches, new)
    else:
        launches.line = line
    before = len(_logs(conn, new))
    assert not disposition.run_release(conn, _t(days=1))[0]
    assert STAY in _tags(conn, new) and LAUNCH not in _tags(conn, new)
    [log] = [t for t in _logs(conn, new) if t.startswith(issues.LAUNCH_READY_FAIL_HEAD)]
    assert (line or "RuntimeError") in log and len(_logs(conn, new)) == before + 2       # 풀림 줄과 이 줄
    assert [r["title"] for r in conn.execute("SELECT title FROM notification WHERE kind='launch_blocked' AND issue_id=?", (new,))] == [
        f"⛔ 사람이 띄울 판: #{new} {F['title']}"]
    launches.during, launches.line = None, "launched · stub1234"
    assert disposition.run_release(conn, _t(days=2))[0] and len(launches.calls) == 1


def _flip(conn, did, opt):
    tracker.set_src("web", "POST /decisions/1/flip")
    try:
        return settle.flip(conn, did, opt=opt)
    finally:
        tracker.clear_src()


def test_flipped_before_morning_is_not_launched(conn, origin_bound, launches):
    did, new = _made(conn, origin_bound)
    _evening(conn)
    assert _flip(conn, did, 1)["state"] == "issue"
    assert disposition.run_release(conn, _t(days=1))[0]
    assert launches.calls == [] and {HOLD, STAY, LAUNCH} & _tags(conn, new) == {STAY}
    assert tracker.get(conn, new)["state"] == "open"


@pytest.mark.parametrize("what", ["closed", "doing", "mine", "session", "again_held"])
def test_issue_taken_by_hand_is_not_launched(conn, origin_bound, launches, what):
    _did, new = _made(conn, origin_bound)
    _evening(conn)
    launches.line = "launch-failed: rc=1"
    disposition.run_release(conn, _t(days=1))
    launches.calls.clear()
    if what == "closed":
        tracker.update(conn, new, state="done", end_kind="절단")
    elif what == "doing":
        tracker.update(conn, new, state="doing")
    elif what == "mine":
        tracker.update(conn, new, owner="me")
    elif what == "session":
        tracker.add_session(conn, new, f"i{new}x1", claude_sid="bbbb1111-2222", bg_id="bbbb1111")
    else:
        tracker.add_issue_tag(conn, new, STAY)
    assert disposition.run_release(conn, _t(days=2))[0]
    assert launches.calls == []


def test_a_tag_without_a_release_does_not_launch(conn, launches):
    """표식만 붙인 이슈는 안 뜬다 — 이 작업이 푼 이슈(출처 `batch` 의 풀림 줄)만 띄운다."""
    iid = new_issue(conn, "표식만", tags=LAUNCH)
    tracker.add_log(conn, iid, disposition.RELEASE_LINE, src=("cli", "issue-log"))
    disposition.run_release(conn, _t(days=1))
    assert launches.calls == []


@pytest.mark.parametrize("dep", ["", "1"])
def test_released_issue_passes_the_real_gate(conn, origin_bound, monkeypatch, dep):
    """진짜 `_auto_launch` 와 `launchgate.block(by="queue")` 를 지난다 — 풀린 이슈는 뜨고, 열린 선행이 있으면 표식을 둔 채 기다린다."""
    ran = []

    def run(prompt, seq, *a, issue_id=None, **kw):
        ran.append(issue_id)
        return f"lbl-{seq}", 0, "backgrounded · 0000beef · x"
    monkeypatch.setattr(dispatch, "run_claude", run)
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    _did, new = _made(conn, origin_bound, dep=dep)
    _evening(conn)
    ok, line = disposition.run_release(conn, _t(days=1))
    assert ok, line
    if dep:
        assert ran == [] and "띄움 0" in line and f"#{origin_bound.iid}" in line and LAUNCH in _tags(conn, new)
        tracker.update(conn, origin_bound.iid, state="done", end_kind="완료")
        assert "띄움 1" in disposition.run_release(conn, _t(days=2))[1]
    assert ran == [new] and LAUNCH not in _tags(conn, new) and tracker.get(conn, new)["state"] == "doing"


def _three(conn, ob, monkeypatch, *, cap=2, agents=lambda: {}):
    """띄우기로 정한 이슈 셋이 저녁에 보고된 뒤 — 동시 상한은 `cap`."""
    monkeypatch.setattr(issues, "_launch_agents", agents)
    tracker.setting_set(conn, "launch.queue_cap", str(cap))
    got = [_made(conn, ob, title=f"발견 {n}")[1] for n in "가나다"]
    _evening(conn)
    return got


def test_launches_stay_within_the_queue_cap(conn, origin_bound, launches, monkeypatch):
    """승인 대기열과 같은 동시 상한 안에서만 띄운다 — 넘는 것은 표식을 둔 채 다음 날 아침에 간다."""
    a, b, c = _three(conn, origin_bound, monkeypatch)
    ok, line = disposition.run_release(conn, _t(days=1))
    assert ok and "풀림 3 · 띄움 2 · 다음 날 아침으로 미룸 1(" in line and f"#{c} 자리 없음" in line
    assert [i for i, _kw in launches.calls] == [a, b]
    assert LAUNCH in _tags(conn, c) and not {HOLD, STAY} & _tags(conn, c)
    disposition.run_release(conn, _t(days=2))
    assert [i for i, _kw in launches.calls] == [a, b, c]


def test_running_sessions_take_the_room(conn, origin_bound, launches, monkeypatch):
    """이미 도는 세션도 자리를 쓴다."""
    tracker.set_src("web", "")                       # 담당을 클로드로 정하는 것은 사람 손이다
    tracker.update(conn, origin_bound.iid, owner="claude")
    tracker.clear_src()
    tracker.update(conn, origin_bound.iid, state="doing")
    a, *_rest = _three(conn, origin_bound, monkeypatch, agents=lambda: origin_bound.agents)
    line = disposition.run_release(conn, _t(days=1))[1]
    assert "띄움 1 · 다음 날 아침으로 미룸 2(" in line and [i for i, _kw in launches.calls] == [a]


@pytest.mark.parametrize("cap, agents", [(0, lambda: {}), (2, lambda: None)])
def test_no_room_or_unknown_sessions_launch_nothing(conn, origin_bound, launches, monkeypatch, cap, agents):
    _three(conn, origin_bound, monkeypatch, cap=cap, agents=agents)
    ok, line = disposition.run_release(conn, _t(days=1))
    assert ok and "풀림 3 · 띄움 0 · 다음 날 아침으로 미룸 3(" in line and launches.calls == []


def test_overlapping_run_does_not_launch_twice(conn, origin_bound, launches):
    """「지금 실행」이 10분 tick 과 겹치면 뒤에 온 쪽은 띄우지 않는다."""
    _made(conn, origin_bound)
    _evening(conn)
    launches.during = lambda _iid: disposition._launch_marked(conn)
    disposition.run_release(conn, _t(days=1))
    assert len(launches.calls) == 1


def test_mark_put_on_by_hand_never_launches(conn, origin_bound, launches):
    """위임 처분으로 만든 이슈에 손으로 붙인 표식은 풀려도 안 뜬다 — 정한 결정이 만든 이슈가 아니다."""
    code, text = _dispose(conn, origin_bound, "")
    new = int(re.search(r"등록만 #(\d+)", text)[1])
    assert code == 200
    tracker.add_issue_tag(conn, new, LAUNCH)
    _evening(conn)
    assert "풀림 1 · 띄움 0" in disposition.run_release(conn, _t(days=1))[1] and launches.calls == []


def test_flipping_an_ordinary_disposition_to_launch_goes_in_the_morning(conn, origin_bound, launches):
    """보통 위임 처분으로 만든 이슈를 사람이 「바로 띄운다」로 뒤집으면 다음 날 아침에 뜬다."""
    did, addr = _decide(conn, origin_bound.iid, 1, kind=None)
    new = tracker.create(conn, "단추 자리", size="S", tags=f"{HOLD},{STAY}", owner="", src=("dispose", "등록만"))
    tracker.add_log(conn, origin_bound.iid, f"[판 밖 등록 처리] {addr} → #{new} (위임 처분)", src=("dispose", "등록만"))
    assert _flip(conn, did, 2)["state"] == "issue"
    assert LAUNCH in _tags(conn, new) and _line(conn, did)["made_issue"] == new
    _evening(conn)
    assert "띄움 1" in disposition.run_release(conn, _t(days=1))[1]
    assert [i for i, _kw in launches.calls] == [new]


def test_flip_to_an_unreadable_option_does_not_launch(conn, origin_bound, launches):
    """띄우기로 정한 것을 못 읽는 보기로 뒤집었으면 띄우지 않는다."""
    opts = [REG[1], "팀장에게 물어본다"]
    did, addr = _decide(conn, origin_bound.iid, 1, opts=opts)
    assert _dispose(conn, origin_bound, addr)[0] == 200
    new = _line(conn, did)["made_issue"]
    assert LAUNCH in _tags(conn, new) and _flip(conn, did, 2)["state"] == "wait"
    _evening(conn)
    disposition.run_release(conn, _t(days=1))
    assert launches.calls == [] and LAUNCH not in _tags(conn, new)


def test_reopened_decision_does_not_launch(conn, origin_bound, launches):
    """다시 묻게 한 결정은 답이 없다 — 옛 답으로 띄우지 않는다."""
    did, new = _made(conn, origin_bound)
    tracker.set_src("web", "POST /decisions/1/reopen")
    settleflip.reopened(conn, did)
    tracker.clear_src()
    _evening(conn)
    disposition.run_release(conn, _t(days=1))
    assert launches.calls == [] and LAUNCH not in _tags(conn, new)


def test_settled_flag_refuses_an_option_that_makes_no_issue(conn, origin_bound):
    """고른 것이 「기록만」이면 그 결정으로 이슈를 만들지 않는다."""
    _did, addr = _decide(conn, origin_bound.iid, 3)
    code, text = _dispose(conn, origin_bound, addr)
    assert code == 409 and "이슈로 남기거나 띄우는 보기가 아니다" in text


def test_hand_launch_drops_the_mark(conn, origin_bound):
    _did, new = _made(conn, origin_bound)
    tracker.set_src("web", "POST /issues/1/session")
    assert disposition.release_by_hand(conn, new)
    assert not {HOLD, LAUNCH} & _tags(conn, new)


def test_release_lines_carry_batch_source(conn, origin_bound, launches):
    _did, new = _made(conn, origin_bound)
    _evening(conn)
    tracker.set_src("web", "POST /batch/run")
    disposition.run_release(conn, _t(days=1))
    assert tracker.src_kind_now() == "web"
    assert {r["src_kind"] for r in tracker.logs(conn, new) if r["text"].startswith("[위임 풀림]")} == {"batch"}


# ---- 정한 대로 만들기 ----

def test_settled_register_makes_one_held_issue(conn, origin_bound):
    did, addr = _decide(conn, origin_bound.iid, 2)
    code, text = _dispose(conn, origin_bound, addr)
    new = _line(conn, did)["made_issue"]
    assert code == 200 and text.startswith(f"등록만 #{new} ") and "뜬다" in text and text.endswith(f"결정 {addr}")
    assert {HOLD, STAY, LAUNCH, "repo:claude"} <= _tags(conn, new)
    logs = _logs(conn, origin_bound.iid)
    assert f"[판 밖 등록 처리] {addr} → #{new} (위임 처분)" in logs
    assert not any(t.startswith(disposition.HEAD) for t in logs)               # 처분으로 또 세지 않는다
    assert len(tracker.decisions(conn, origin_bound.iid)) == 1                 # 결정을 또 만들지 않는다
    assert tracker.unregistered_register_answers(conn, origin_bound.iid) == []
    assert settleflip._made_issue(conn, settleflip._ask(conn, did, 0))["id"] == new
    n = _issues(conn)
    code, text = _dispose(conn, origin_bound, addr, title="다른 제목")
    assert code == 409 and f"#{new}" in text and "결정으로 물어라" not in text and _issues(conn) == n


def test_register_only_option_is_not_marked(conn, origin_bound):
    _did, new = _made(conn, origin_bound, opt=1)
    assert {HOLD, STAY} <= _tags(conn, new) and LAUNCH not in _tags(conn, new)


def test_settled_skips_risk_and_cap_only(conn, origin_bound):
    tracker.setting_set(conn, "dispose.issue_cap", "1")
    tracker.add_log(conn, origin_bound.iid, f"{disposition.HEAD} 기록만 「x」", src=("dispose", "기록만"))
    _did, new = _made(conn, origin_bound, title="운영 화면 삭제 단추")
    _did, addr = _decide(conn, origin_bound.iid, 2)
    code, text = _dispose(conn, origin_bound, addr, title="운영 화면 삭제 단추")
    assert code == 409 and "같은 일" in text and f"#{new}" in text
    code, text = disposition.act(conn, "등록만", origin_bound.iid, dict(F, settled=addr), "ffff9999",
                                 agents=origin_bound.agents)
    assert code == 409 and "신원" in text
    code, text = _dispose(conn, origin_bound, "", title="그냥 처분")              # 정한 것이 아니면 상한 그대로다
    assert code == 409 and "상한" in text


@pytest.mark.parametrize("field", ["title", "body", "why", "tags"])
def test_risky_text_registers_without_launching(conn, origin_bound, launches, field):
    """정할 때 본 물음에는 본문이 없었다 — 위험 낱말이 있으면 등록만 하고 사람 없이 띄우지 않는다."""
    if field == "tags":
        tracker.add_issue_tag(conn, origin_bound.iid, "db")
    did, addr = _decide(conn, origin_bound.iid, 2)
    code, text = _dispose(conn, origin_bound, addr, **({} if field == "tags" else {field: "운영 DB 를 삭제한다"}))
    new = _line(conn, did)["made_issue"]
    assert code == 200 and text.startswith(f"등록만 #{new} ") and text.endswith(f"결정 {addr}")
    assert "등록했지만 띄우지 않는다" in text and "위험" in text and "사람이 이슈 화면에서 띄운다" in text
    assert {HOLD, STAY} <= _tags(conn, new) and LAUNCH not in _tags(conn, new)
    assert any("저절로 띄우지 않는다" in t for t in _logs(conn, new))
    assert "등록하고 바로 띄운다 (등록만 했다 — 저절로 안 뜬다)" in disposition.digest(conn, _t(minutes=-1), _t())["body"]
    _evening(conn)
    assert disposition.run_release(conn, _t(days=1))[0] and launches.calls == []


@pytest.mark.parametrize("opt, word", [(1, "다음 날 아침 풀린다 ·"), (2, "다음 날 아침 풀리면서 바로 뜬다 ·")])
def test_reply_says_what_happens_next_morning(conn, origin_bound, opt, word):
    _did, addr = _decide(conn, origin_bound.iid, opt)
    assert word in _dispose(conn, origin_bound, addr)[1]


@pytest.mark.parametrize("case", ["none", "asked", "person", "fork", "plain", "flipped", "reopened", "other"])
def test_settled_flag_needs_a_settled_decision(conn, origin_bound, launches, case):
    iid = origin_bound.iid
    did, addr = _decide(conn, new_issue(conn, "남의 이슈") if case == "other" else iid, 2,
                        {"fork": "fork", "plain": None}.get(case, "outside"), mode="asked" if case == "asked" else "settled")
    if case == "none":
        addr = f"{iid}.99"
    elif case == "person":
        conn.execute("UPDATE issue_decision SET answered_by='user' WHERE id=?", (did,))
        conn.commit()
    elif case == "flipped":
        tracker.set_src("web", "")
        settle.flip(conn, did, opt=1)
        tracker.clear_src()
    elif case == "reopened":
        conn.execute("UPDATE issue_decision SET state='open', answered_by='' WHERE id=?", (did,))
        conn.commit()
    n = _issues(conn)
    code, text = _dispose(conn, origin_bound, addr)
    assert code == 409 and addr in text and _issues(conn) == n
    assert _line(conn, did) is None or _line(conn, did)["made_issue"] is None


@pytest.mark.parametrize("kind, extra", [("기록만", {}), ("등록만", {"for": "1.1"}), ("등록만", {"settled": "이십"})])
def test_settled_flag_bad_input_is_400(conn, origin_bound, kind, extra):
    _did, addr = _decide(conn, origin_bound.iid, 2)
    before = _logs(conn, origin_bound.iid)
    fields = dict(F, **{"settled": addr, **extra})
    if "for" in extra:
        fields["for"] = addr
    code, _text = disposition.act(conn, kind, origin_bound.iid, fields, origin_bound.sid, agents=origin_bound.agents)
    assert code == 400 and _logs(conn, origin_bound.iid) == before


def test_post_form_carries_settled(conn, origin_bound):
    did, addr = _decide(conn, origin_bound.iid, 2)
    form = {k: [v] for k, v in dict(F, kind="등록만", settled=addr).items()}
    code, text = disposition.handle_api(origin_bound.iid, form, origin_bound.sid, agents=origin_bound.agents)
    assert code == 200, text
    assert _line(conn, did)["made_issue"]


# ---- 처리 안 적힌 말(이슈 #20836) ----

def _word(conn, iid, n, at):
    cid = tracker.add_session_chat(conn, iid, "0f0f0f0f-1111-4222-8333-444444444444", f"c{n:08x}", "socket", "글자를 키워 줘", ())
    conn.execute("UPDATE issue_session_chat SET created=? WHERE id=?", (at, cid))
    conn.commit()


@pytest.fixture
def words(conn, monkeypatch):
    import said
    monkeypatch.setattr(said, "_live_issues", lambda conn, ids: set())
    tracker.setting_set(conn, said.SINCE, _t(days=-5))
    return new_issue(conn, "말을 받은 이슈")


def test_unmarked_words_alone_send_the_evening_note(conn, words):
    _word(conn, words, 1, _t(minutes=-60))
    _word(conn, words, 2, _t(minutes=-90))
    _word(conn, words, 3, _t(days=-2))
    emit = Emit()
    ok, line = disposition.run_digest(conn, emit=emit)
    [(_kind, title, kw)] = emit.calls
    assert ok and "보냄" in line and "처리 안 적힌 말 2" in kw["body"].splitlines()[0]
    assert title == "세션이 정한 것 — 처리 안 적힌 말 2" and kw["gist"] == "처리 안 적힌 말 2건" and "정한 것 0" not in kw["body"]


def test_word_that_was_not_late_last_evening_is_told_the_next_one(conn, words):
    """어제 저녁에 아직 안 늦었던 말(세션이 돌고 12시간 전)은 오늘 저녁엔 24시간이 넘었다 — 그래도 실린다(이슈 #20836)."""
    _word(conn, words, 1, _t(days=-1, minutes=-11 * 60))
    emit = Emit()
    disposition.run_digest(conn, emit=emit)
    assert [kw["gist"] for _kind, _title, kw in emit.calls] == ["처리 안 적힌 말 1건"]


def test_old_unmarked_words_do_not_ring_again(conn, words):
    _word(conn, words, 1, _t(days=-1, minutes=-12 * 60 - 10))
    emit = Emit()
    assert disposition.run_digest(conn, emit=emit)[0] and emit.calls == []


def test_unmarked_words_join_what_was_settled(conn, words):
    import said
    _word(conn, words, 1, _t(minutes=-60))
    _word(conn, words, 2, _t(minutes=-60))
    _decide(conn, words)
    said.mark(conn, words, "c00000002", "안함", what="글자", now="안 키운다", why="좁다")       # 그때 따로 알렸다
    emit = Emit()
    disposition.run_digest(conn, emit=emit)
    [(_kind, title, kw)] = emit.calls
    assert title == "세션이 정한 것 1건" and "처리 안 적힌 말 1" in kw["body"] and "글자" not in kw["body"]
    assert "처리 안 적힌 말" not in disposition.digest(conn, _t(days=-1), _t())["body"]       # 화면이 부르는 셈에는 없다


# ── 크기 재기를 백업 뒤로(이슈 #20872) — 같은 이관 규칙 ───────────────────────

def _measure(conn, at="03:50", *, enabled=True, last_run=None):
    jid = tracker.batch_job_create(conn, "retention-measure", "retention-measure", "보관 자리 크기 재기", enabled=enabled)
    tracker.batch_sched_add(conn, jid, "*", at, last_run=last_run)
    return jid


def test_measure_moves_once_and_does_not_fire_now(conn):
    day = _t()[:10]
    jid = _measure(conn, last_run=f"{day} 03:50")
    assert batch.ensure_measure_20872(conn, f"{day}T14:00:00") == ["잡 retention-measure: 03:50 → 05:10"]
    job, [s] = tracker.batch_job(conn, jid), tracker.batch_schedules(conn, jid)
    assert s["at"] == "05:10" and not batch.is_due(job, s, f"{day}T14:10:00")
    tracker.batch_sched_set(conn, s["id"], "*", "03:50")          # 사람이 되돌린 시각은 둔다
    assert batch.ensure_measure_20872(conn, _t()) == [] and _ats(conn, jid) == [("*", "03:50")]


@pytest.mark.parametrize("at, enabled", [("02:00", True), ("03:50", False)])
def test_measure_leaves_changed_or_off(conn, at, enabled):
    jid = _measure(conn, at, enabled=enabled)
    assert batch.ensure_measure_20872(conn, _t()) == [] and _ats(conn, jid) == [("*", at)]
