"""팀 콘솔 P5 Task 13 — 제출 트리거: 주기·즉시·손으로(이슈 #1161, 하위 설계 4 의 4.2·6.3).

잰다:
- 주기(`schedule`): 1분 검사(`executor_api.sweep`)가 `team_queue.due_submits` 로 시각이 된 (실행기, 저장소)를 골라
  `submit` 일을 넣는다. 같은 시각은 두 번 안 낸다(`merge.submit_last.<실행기>.<저장소>`). 사람 시각이 없으면 팀 기본.
  공휴일은 거르지 않는다 — 일은 들어가고, 묶음이 비면 제출 줄이 생기지 않는다.
- 즉시(`immediate`): 개인 큐 머지가 끝나면(`merge_worker.record_merge_local`) 곧바로 `submit`. 열린 제출이 있는 동안
  끝난 머지는 그 제출이 착지한 뒤 다음 제출로(6.3).
- 손으로(`manual`): 자동 제출이 없다. 어느 방법이든 `watchdog submit <저장소>`(`bin/submit` → `POST /merge/submit`).
- 열린 제출이나 열린 `submit` 일이 있으면 넣지 않는다(4.2).
- 착지 예약을 쥔 제출의 게이트가 제출자 실행기에 안 나간 채 팀 게이트 임대보다 오래 서 있으면 예약을 푼다(룰링 T5d).
- 수리 지시문의 `watchdog submit` 이 진짜 명령이다(룰링 T12a).

라이브 자리를 건드리지 않는다 — DB 는 conftest 의 임시 파일, git 은 `tmp_path` 의 bare 저장소와 클론, 개인 락 파일은
`tmp_path`, 콘솔은 소켓에 띄운 `LiveConsole` 하나(밖으로 나가는 연결은 막는다).
"""
import datetime as dt
import json
import os
import re
import runpy
import socket
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import config
import console
import defaults
import executor_api
import merge_bundles
import merge_worker
import people
import repos
import sesstoken
import team_merge_exec
import team_queue
import tracker
import work
from helpers import LiveConsole

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(WD, "bin")
M1 = "a" * 40
M2 = "b" * 40


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "locks" / "merge-worker.lock"))
    monkeypatch.setattr(merge_bundles, "BUNDLE_DIR", str(tmp_path / "bundles"))
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"),
                 ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(k, v)


@pytest.fixture
def c(monkeypatch, tmp_path):
    """팀 모드 콘솔 DB — 저장소 r1(develop), 멤버 mia 와 그 실행기(r1 체크아웃이 묶였다). 기록 몫 등록은 이 시험 안에서만."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(work, "_RECORDS", dict(work._RECORDS))
    monkeypatch.setattr(work, "_HANDLERS", dict(work._HANDLERS))
    monkeypatch.setattr(work, "_UNCERTAIN", dict(work._UNCERTAIN))
    monkeypatch.setattr(work, "_STARTED", dict(work._STARTED))
    team_queue.register_records()
    conn = tracker.connect()
    try:
        repos.add(conn, "r1", github="o/r1", base="develop")
        yield conn
    finally:
        conn.close()
        auth.bind(auth.ANON)


@pytest.fixture
def notes(monkeypatch):
    calls = []
    monkeypatch.setattr(team_queue, "_notify",
                        lambda conn, event, sub, **kw: calls.append((event, sub["id"] if sub else None, kw)))
    return calls


def _member(conn, login="mia", path="/tmp/never-used-checkout"):
    uid = people.add(conn, login, role="member")
    eid, tok = people.executor_new(conn, uid, f"{login}-pc")
    people.set_default_executor(conn, uid, eid)
    repos.bind(conn, "r1", eid, path)
    return uid, eid, tok


def _prefs(conn, uid, mode=None, schedule=None):
    if mode is not None:
        people.pref_set(conn, "merge.submit_mode", uid, json.dumps(mode))
    if schedule is not None:
        people.pref_set(conn, "merge.submit_schedule", uid, json.dumps(schedule))


def _submits(conn):
    return [dict(r, payload=json.loads(r["payload"])) for r in
            conn.execute("SELECT * FROM work WHERE kind='submit' ORDER BY id")]


def _open_submission(conn, eid, uid, repo="r1"):
    return team_queue.receive(conn, executor_id=eid, user_id=uid, repo=repo, base="develop", head_sha="1" * 40,
                              src_origin_sha="2" * 40, commits=1, requests=[], trigger="manual",
                              bundle_name="s.bundle")


# ── 시각 꼴 ──────────────────────────────────────────────────────────────────

def test_parse_schedule_weekdays_and_times():
    got = team_queue.parse_schedule("mon-fri 07:30,12:00,18:00")
    assert got == [({0, 1, 2, 3, 4}, dt.time(7, 30)), ({0, 1, 2, 3, 4}, dt.time(12, 0)),
                   ({0, 1, 2, 3, 4}, dt.time(18, 0))]
    assert team_queue.parse_schedule("Sat,sun 9:05 ; fri-mon 23:59") == [
        ({5, 6}, dt.time(9, 5)), ({4, 5, 6, 0}, dt.time(23, 59))]
    assert team_queue.parse_schedule("mon 07:30, 08:00") == [({0}, dt.time(7, 30)), ({0}, dt.time(8, 0))]


@pytest.mark.parametrize("bad", ["", "  ", "07:30", "mon-fri", "mon-fri 7.30", "mon-fri 24:00", "mon-fri 07:60",
                                 "mo 07:30", "mon-xyz 07:30", "mon-fri 07:30 12:00", "mon-fri 07:30,"])
def test_parse_schedule_rejects(bad):
    with pytest.raises(ValueError):
        team_queue.parse_schedule(bad)


@pytest.mark.parametrize("text", ["mon-fri 07:30,12:00,18:00", "Sat,sun 9:05 ; fri-mon 23:59", "mon 07:30, 08:00",
                                  "", "07:30", "mon-fri", "mon-fri 24:00", "mo 07:30", "mon-fri 07:30,",
                                  "mon-fri 07:30\n", "mon-fri 07:30 12:00"])
def test_team_default_schedule_gate_agrees_with_parser(text):
    """팀 기본 시각 저장 게이트(`defaults.accepts`)와 독자(`parse_schedule`)가 같은 글을 받는다(룰링 T2a) — 화면이 받은
    값을 독자가 못 읽어 주기 제출이 소리 없이 멈추는 일이 없다."""
    try:
        team_queue.parse_schedule(text)
        ok = "\n" not in text
    except ValueError:
        ok = False
    assert defaults.accepts("merge.submit_schedule_default", text) is ok


# ── 주기 ─────────────────────────────────────────────────────────────────────

def test_schedule_due_once_per_slot(c):
    uid, eid, _ = _member(c)
    _prefs(c, uid, mode={"r1": "schedule"}, schedule={"r1": "mon-fri 07:30,12:00"})
    # 2026-10-20 은 화요일이다.
    assert team_queue.due_submits(c, "2026-10-20T07:29:59") == []
    assert team_queue.due_submits(c, "2026-10-20T07:30:05") == [(eid, "r1")]
    assert team_queue.due_submits(c, "2026-10-20T07:30:50") == []          # 같은 시각은 한 번
    assert team_queue.due_submits(c, "2026-10-20T07:31:40") == []          # 늦게 돈 검사도 같은 시각을 또 안 낸다
    assert team_queue.due_submits(c, "2026-10-20T09:00:00") == []          # 시각 사이
    assert tracker.setting_get(c, f"merge.submit_last.{eid}.r1") == "2026-10-20T07:30:00"
    assert team_queue.due_submits(c, "2026-10-20T12:00:01") == [(eid, "r1")]
    assert team_queue.due_submits(c, "2026-10-24T07:30:05") == []          # 토요일
    # 한 tick 을 넘겨 늦은 시각은 건너뛴다(콘솔이 꺼져 있던 동안의 시각을 몰아서 내지 않는다).
    assert team_queue.due_submits(c, "2026-10-21T07:40:00") == []


def test_schedule_uses_team_default_when_person_empty(c):
    uid, eid, _ = _member(c)
    # 사람 설정이 없다 — 팀 기본(주기, mon-fri 07:30,12:00,18:00).
    assert team_queue.due_submits(c, "2026-10-20T18:00:10") == [(eid, "r1")]
    # 다른 저장소만 적었으면 r1 은 여전히 팀 기본이다.
    _prefs(c, uid, mode={"other": "manual"}, schedule={"other": "sat 09:00"})
    assert team_queue.due_submits(c, "2026-10-21T07:30:00") == [(eid, "r1")]
    # 팀 기본 시각을 관리자가 바꾸면 그것을 따른다.
    tracker.setting_set(c, "merge.submit_schedule_default", "sat 09:00")
    assert team_queue.due_submits(c, "2026-10-22T07:30:00") == []
    assert team_queue.due_submits(c, "2026-10-24T09:00:30") == [(eid, "r1")]
    # 사람 시각이 꼴 밖이면 팀 기본으로 — 멈추지 않는다.
    _prefs(c, uid, schedule={"r1": "아침마다"})
    assert team_queue.due_submits(c, "2026-10-31T09:00:00") == [(eid, "r1")]


def test_manual_mode_never_due(c):
    uid, eid, _ = _member(c)
    _prefs(c, uid, mode={"r1": "manual"}, schedule={"r1": "mon-sun 07:30"})
    for day in range(19, 26):
        assert team_queue.due_submits(c, f"2026-10-{day}T07:30:10") == []
    _prefs(c, uid, mode={"r1": "immediate"})                                # 즉시도 시각으로는 안 낸다
    assert team_queue.due_submits(c, "2026-10-27T07:30:10") == []
    tracker.setting_set(c, "merge.submit_mode_default", "manual")           # 팀 기본이 손으로만이면
    _prefs(c, uid, mode={})
    assert team_queue.due_submits(c, "2026-10-28T07:30:10") == []


def test_due_skips_revoked_unbound_and_public_uses_team_default(c):
    uid, eid, _ = _member(c)
    _prefs(c, uid, mode={"r1": "manual"})
    # 공용 실행기(무인)는 주인의 사람 설정이 아니라 팀 기본을 따른다(10.1).
    ada = people.add(c, "ada", role="admin")
    pub, _ = people.executor_new(c, ada, "public")
    c.execute("UPDATE executor SET unattended=1 WHERE id=?", (pub,))
    c.commit()
    repos.bind(c, "r1", pub, "/srv/r1")
    _prefs(c, ada, mode={"r1": "manual"})
    # 묶인 체크아웃이 없는 실행기, 폐기된 실행기는 안 낸다.
    _bob, bob_ex, _ = _member(c, "bob", path="")
    _ = bob_ex
    _cy, cy_ex, _ = _member(c, "cy")
    people.executor_revoke(c, cy_ex, by=_cy)
    assert team_queue.due_submits(c, "2026-10-20T07:30:00") == [(pub, "r1")]


def test_holiday_empty_bundle_no_submission(c, tmp_path, notes):
    """2026-10-09 는 한글날(금요일)이다 — 시각은 요일만 보므로 `submit` 일은 들어간다. 그날 머지가 없어 개인 develop 이
    `origin/develop` 보다 앞서지 않으면 실행기는 `empty` 를 내고 제출 줄은 생기지 않는다."""
    origin = tmp_path / "origin.git"
    _sh(tmp_path, "init", "-q", "--bare", "-b", "develop", str(origin))
    seed = tmp_path / "seed"
    _sh(tmp_path, "clone", "-q", str(origin), str(seed))
    _sh(seed, "symbolic-ref", "HEAD", "refs/heads/develop")
    (seed / "a.txt").write_text("a\n")
    _sh(seed, "add", "a.txt")
    _sh(seed, "commit", "-q", "-m", "a")
    _sh(seed, "push", "-q", "origin", "develop")
    me = tmp_path / "me"
    _sh(tmp_path, "clone", "-q", str(origin), str(me))
    uid, eid, _ = _member(c, path=str(me))
    assert team_queue.due_submits(c, "2026-10-09T07:30:20") == [(eid, "r1")]
    wid = team_queue.trigger_submit(c, eid, "r1", "schedule")
    [row] = _submits(c)
    assert row["id"] == wid and row["executor_id"] == eid
    assert row["payload"] == {"repo": "r1", "base": "develop", "trigger": "schedule"}
    [leased] = work.lease(c, eid, free=0)
    state, result = team_merge_exec.do_submit(leased["payload"], {"repos": {"r1": str(me)}}, client=None)
    assert (state, result) == ("done", {"empty": True})
    work.report(c, eid, wid, state, result)
    assert c.execute("SELECT COUNT(*) FROM merge_submission").fetchone()[0] == 0
    assert notes == []


def test_due_submits_not_called_in_personal_mode(monkeypatch):
    calls = []
    monkeypatch.setattr(team_queue, "due_submits", lambda conn, now: calls.append(now) or [])
    monkeypatch.setattr(team_queue, "release_stale_reservations", lambda conn, now=None: calls.append("rsv") or [])
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    conn = tracker.connect()
    try:
        executor_api.sweep(conn, now="2026-10-20T07:30:00")
        assert calls == []
        monkeypatch.setattr(config, "CONSOLE_MODE", "team")              # 그물이 공허하지 않게 — 팀 모드는 부른다
        executor_api.sweep(conn, now="2026-10-20T07:30:00")
        assert calls == ["rsv", "2026-10-20T07:30:00"]
    finally:
        conn.close()


def test_sweep_enqueues_scheduled_submit_once(c):
    uid, eid, _ = _member(c)
    executor_api.sweep(c, now="2026-10-20T12:00:20")
    executor_api.sweep(c, now="2026-10-20T12:01:20")
    [row] = _submits(c)
    assert (row["executor_id"], row["payload"]["trigger"], row["requested_by"]) == (eid, "schedule", str(uid))


# ── 넣기 규칙 ────────────────────────────────────────────────────────────────

def test_trigger_skips_when_open_submission(c):
    uid, eid, _ = _member(c)
    sid = _open_submission(c, eid, uid)
    assert team_queue.trigger_submit(c, eid, "r1", "manual") is None
    assert _submits(c) == []
    tracker.sub_set(c, sid, state="landed")                                 # 끝난 제출은 막지 않는다
    wid = team_queue.trigger_submit(c, eid, "r1", "manual")
    assert wid is not None
    assert team_queue.trigger_submit(c, eid, "r1", "schedule") is None      # 열린 submit 일이 있다
    for state in ("leased", "started", "uncertain"):
        c.execute("UPDATE work SET state=? WHERE id=?", (state, wid))
        c.commit()
        assert team_queue.trigger_submit(c, eid, "r1", "manual") is None, state
    c.execute("UPDATE work SET state='done' WHERE id=?", (wid,))
    c.commit()
    assert team_queue.trigger_submit(c, eid, "r1", "manual") is not None
    assert len(_submits(c)) == 2


def test_trigger_refuses_unbound_or_unknown(c):
    uid, eid, _ = _member(c, path="")
    with pytest.raises(LookupError):
        team_queue.trigger_submit(c, eid, "r1", "manual")                   # 체크아웃이 안 묶였다
    with pytest.raises(LookupError):
        team_queue.trigger_submit(c, eid, "nope", "manual")
    with pytest.raises(ValueError):
        team_queue.trigger_submit(c, eid, "r1", "whenever")
    assert _submits(c) == []


# ── 즉시(preflight F17 에서 옮겨 온 시험) ─────────────────────────────────────

def _merged_request(c, uid, eid, branch="feat-x"):
    """그 실행기 개인 큐의 요청 하나를 머지까지 — 결과는 재기 때 잰 꼴(`measured`)로 보고한다."""
    iid = tracker.create(c, "이슈", size="M")
    rid = tracker.merge_req_create(c, iid, branch, "초록", repo="r1", executor=eid, requested_by=uid)
    tracker.merge_req_mark(c, rid, "approved", "")
    [wid] = merge_worker.enqueue_team_local(c, rid)
    [row] = [r for r in work.lease(c, eid, free=0, gate_free=1) if r["kind"] == "merge_local"]
    assert row["id"] == wid
    work.report(c, eid, wid, "done", {"verdict": "ok", "sha": "abcdef1", "measured": True})
    assert tracker.merge_req(c, rid)["state"] == "merged"
    return rid


def test_immediate_mode_triggers_submit_after_merge(c):
    uid, eid, _ = _member(c)
    _prefs(c, uid, mode={"r1": "immediate"})
    _merged_request(c, uid, eid)
    [row] = _submits(c)
    assert (row["executor_id"], row["payload"]) == (eid, {"repo": "r1", "base": "develop", "trigger": "immediate"})


@pytest.mark.parametrize("mode", ["schedule", "manual"])
def test_other_modes_do_not_submit_after_merge(c, mode):
    uid, eid, _ = _member(c)
    _prefs(c, uid, mode={"r1": mode})
    _merged_request(c, uid, eid)
    assert _submits(c) == []


def test_immediate_merge_while_submission_open_goes_with_next_after_landing(c, notes):
    """제출이 열린 동안 끝난 머지는 그 제출에 안 실린다 — 그 제출이 착지하면 다음 제출로 곧바로 간다(6.3)."""
    uid, eid, _ = _member(c)
    _prefs(c, uid, mode={"r1": "immediate"})
    sid = _open_submission(c, eid, uid)
    _merged_request(c, uid, eid)
    assert _submits(c) == []                                                # 열린 제출 하나 규칙
    merge_ex, _ = people.executor_new(c, people.add(c, "ops", role="admin"), "merge")
    land = work.enqueue(c, "merge_land", {"submission": sid}, executor_id=merge_ex)
    tracker.sub_set(c, sid, state="running", m_sha=M1, gated_at="2026-10-20T07:00:00", work_id=land)
    [leased] = [r for r in work.lease(c, merge_ex, free=0) if r["kind"] == "merge_land"]
    work.report(c, merge_ex, leased["id"], "done", {"landed": M1})
    assert tracker.sub_get(c, sid)["state"] == "landed"
    [row] = _submits(c)
    assert row["payload"]["trigger"] == "immediate"
    # 그 사이 머지가 없었으면 착지가 빈 제출 일을 넣지 않는다.
    c.execute("UPDATE work SET state='done' WHERE id=?", (row["id"],))
    c.commit()
    sid2 = _open_submission(c, eid, uid)
    land2 = work.enqueue(c, "merge_land", {"submission": sid2}, executor_id=merge_ex)
    c.execute("UPDATE merge_request SET submission=? WHERE submission IS NULL", (sid2,))
    c.commit()
    tracker.sub_set(c, sid2, state="running", m_sha=M2, gated_at="2026-10-20T08:00:00", work_id=land2)
    [leased2] = [r for r in work.lease(c, merge_ex, free=0) if r["kind"] == "merge_land"]
    work.report(c, merge_ex, leased2["id"], "done", {"landed": M2})
    assert len(_submits(c)) == 1


# ── 착지 예약의 살아 있음(룰링 T5d) ────────────────────────────────────────────

def _reserved_with_queued_gate(c, eid, uid, *, age_sec, deadline=5400):
    sid = _open_submission(c, eid, uid)
    sub = tracker.sub_get(c, sid)
    with team_queue._tx(c):
        gid = team_queue._enqueue_gate(c, sub, M1, deadline)
        tracker.sub_set(c, sid, state="running", m_sha=M1, regate_count=2, reserved=team_queue.RESERVED,
                        work_id=gid, commit=False)
    old = (dt.datetime.now() - dt.timedelta(seconds=age_sec)).isoformat(timespec="seconds")
    c.execute("UPDATE work SET created=?, updated=? WHERE id=?", (old, old, gid))
    c.commit()
    return sid, gid


def test_reservation_released_when_holder_gate_stays_queued(c, notes):
    uid, eid, _ = _member(c)
    bob, bob_ex, _ = _member(c, "bob")
    sid, gid = _reserved_with_queued_gate(c, eid, uid, age_sec=6000 + 30)
    # 예약 줄의 다른 제출 — 게이트가 실행기에 나가 있다(살아 있다).
    sid2 = _open_submission(c, bob_ex, bob)
    sub2 = tracker.sub_get(c, sid2)
    with team_queue._tx(c):
        g2 = team_queue._enqueue_gate(c, sub2, M2, 5400)
        tracker.sub_set(c, sid2, state="running", m_sha=M2, regate_count=2, reserved=team_queue.RESERVE_WAIT,
                        work_id=g2, commit=False)
    work.lease(c, bob_ex, free=0, gate_free=1)
    assert team_queue.release_stale_reservations(c) == [sid]
    sub = tracker.sub_get(c, sid)
    assert sub["reserved"] == 0 and sub["state"] == "running" and sub["work_id"] == gid
    assert c.execute("SELECT state FROM work WHERE id=?", (gid,)).fetchone()[0] == "queued"   # 게이트는 그대로
    assert tracker.sub_get(c, sid2)["reserved"] == team_queue.RESERVED                      # 줄의 다음이 받는다
    assert [(e, s) for e, s, _kw in notes] == [("reserved", sid2), ("reservation_released", sid)]
    assert team_queue.release_stale_reservations(c) == []                                    # 한 번만


def test_reservation_kept_while_gate_queue_is_young(c, notes):
    uid, eid, _ = _member(c)
    sid, _gid = _reserved_with_queued_gate(c, eid, uid, age_sec=6000 - 60)
    assert team_queue.release_stale_reservations(c) == []
    assert tracker.sub_get(c, sid)["reserved"] == team_queue.RESERVED
    # 기한이 짧은 선언이면 임대도 짧다(기한 + 600초).
    uid2, eid2, _ = _member(c, "bob")
    sid2, _ = _reserved_with_queued_gate(c, eid2, uid2, age_sec=1300, deadline=600)
    tracker.sub_set(c, sid, reserved=team_queue.RESERVE_WAIT)               # 저장소마다 예약 하나 — 앞 것은 줄로
    assert team_queue.release_stale_reservations(c) == [sid2]
    assert notes[-1][:2] == ("reservation_released", sid2)


def test_sweep_releases_stale_reservation(c, notes):
    uid, eid, _ = _member(c)
    sid, _gid = _reserved_with_queued_gate(c, eid, uid, age_sec=7000)
    executor_api.sweep(c)
    assert tracker.sub_get(c, sid)["reserved"] == 0


# ── 「지금 제출」: 라우트와 `watchdog submit` ─────────────────────────────────────

@pytest.fixture
def team_console(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: "submit-trigger-shared")
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))

    def _no_proc(*a, **kw):
        raise OSError("submit trigger: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)
    tracker.connect().close()
    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real = socket.create_connection

    def _only_self(address, *a, **kw):
        if address[0] in ("127.0.0.1", "localhost") and address[1] == port:
            return real(address, *a, **kw)
        raise OSError(f"submit trigger: 외부 연결 금지 {address}")
    monkeypatch.setattr(socket, "create_connection", _only_self)
    for k in ("CLAUDE_JOB_DIR", "CLAUDE_CODE_SESSION_ID", "WATCHDOG_TOKEN_FILE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("WATCHDOG_OPS", lc.base)
    with lc:
        yield lc
    auth.clear()


def _session(login="mia", iid=None):
    """그 사람의 실행기(r1 체크아웃이 묶였다)가 띄운 세션의 토큰."""
    conn = tracker.connect()
    try:
        if conn.execute("SELECT 1 FROM repo WHERE key='r1'").fetchone() is None:
            repos.add(conn, "r1", github="o/r1", base="develop")
        uid, eid, _ = _member(conn, login)
        iid = iid or tracker.create(conn, "세션 이슈", size="M")
        tok = sesstoken.issue(conn, work_id=1, issue_id=iid, user_id=uid, executor_id=eid, now=auth._now())
    finally:
        conn.close()
    return uid, eid, tok


def _run(monkeypatch, capsys, *argv, token):
    monkeypatch.setenv("WATCHDOG_TOKEN", token)
    monkeypatch.setattr(sys, "argv", ["submit", *argv])
    monkeypatch.setattr(sys, "path", list(sys.path))
    code = None
    try:
        runpy.run_path(os.path.join(BIN, "submit"), run_name="__main__")
    except SystemExit as e:
        code = e.code
    out, err = capsys.readouterr()
    return code, out, err


def test_bin_submit_reports_open_submission(team_console, monkeypatch, capsys):
    uid, eid, tok = _session()
    code, out, err = _run(monkeypatch, capsys, "r1", token=tok)
    conn = tracker.connect()
    try:
        [row] = _submits(conn)
    finally:
        conn.close()
    assert code in (None, 0), err
    assert out.strip() == f"제출 일 #{row['id']}"
    assert (row["executor_id"], row["payload"]["trigger"], row["requested_by"]) == (eid, "manual", str(uid))
    # 열린 제출이 있으면 넣지 않고 그 번호를 알린다.
    conn = tracker.connect()
    try:
        conn.execute("UPDATE work SET state='done' WHERE id=?", (row["id"],))
        conn.commit()
        sid = _open_submission(conn, eid, uid)
    finally:
        conn.close()
    code, out, err = _run(monkeypatch, capsys, "r1", token=tok)
    assert code in (None, 0), err
    assert out.strip() == f"이미 열린 제출 #{sid}"
    conn = tracker.connect()
    try:
        assert len(_submits(conn)) == 1
    finally:
        conn.close()


def test_bin_submit_session_cannot_pick_another_executor(team_console, monkeypatch, capsys):
    _uid, _eid, tok = _session()
    _bob, bob_ex, _ = _session("bob")
    code, out, err = _run(monkeypatch, capsys, "r1", "--executor", bob_ex, token=tok)
    assert code == 1 and "403" in err, (out, err)
    conn = tracker.connect()
    try:
        assert _submits(conn) == []
    finally:
        conn.close()


def test_bin_submit_unknown_repo_is_an_error(team_console, monkeypatch, capsys):
    _uid, _eid, tok = _session()
    code, _out, err = _run(monkeypatch, capsys, "nope", token=tok)
    assert code == 1 and "nope" in err


def test_repair_prompt_names_the_real_submit_command():
    """수리 지시문 넷째 걸음의 명령이 진짜 CLI 로 닿는다(룰링 T12a) — `watchdog` 이 `bin/` 의 하위 명령으로 보내는
    `submit` 이 있고, 그 명령이 도움말을 낸다(없는 하위 명령이면 2 로 끝난다)."""
    sub = {"id": 9, "base": "develop", "repo": "r1", "detail": "게이트 빨강"}
    prompt = team_queue.submission_repair_prompt(sub, 77)
    [(name, sub_cmd, repo)] = re.findall(r"`\{wd_bin\}/(\S+) (\S+) (\S+)` 로 다시 제출", prompt)
    assert (name, repo) == ("watchdog", "r1")
    got = subprocess.run([os.path.join(BIN, name), sub_cmd, "--help"], capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr
    assert "usage: submit" in got.stdout and "<저장소>" in got.stdout


def _sh(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()
