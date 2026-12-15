"""멈춘 조각 감시(이슈 #883 항목 3) — 머지됐는데 열린 채 산 세션이 없는 조각을 조정자와 사람에게 한 번씩.

#863 에서 조각이 머지 요청 merged 뒤 이슈가 열린 채, 산 세션 없이 9시간 40분 서 있었고 그동안 조정자 사건은
0건이었다 — 그 사이 `coord-launch` 는 형제 조각 다섯을 의존 미해결로 붙들고 있었다. `coord.check_stalled` 는
tick.py 5분 점검이 부른다.

시계는 `now=` 로 주고, DB 가 찍는 시각(머지 요청 `updated`·사건 `created`)도 같은 가짜 시계(`tracker._now`)로
찍는다 — 둘이 다른 시계면 「새 머지 뒤 새 일화」를 같은 초 안에서 못 가른다. 레지스트리는 `registry=` 주입(기본
경로를 재는 테스트는 conftest 의 가짜 `WATCHDOG_CLAUDE_SESSIONS` 폴더), 사람 알림은 `alert=` 주입으로 센다.
라이브 DB·발행은 `tests/conftest.py` 의 autouse 가 이미 막고, 조정자 칸에 닿는 배달 입구(`CONSOLE_ONLY`)는 이 파일의
autouse 가 막는다 — 멈춤 점검은 콘솔 밖(tick.py)에서 돌아 우편에 쓰기만 한다."""
import ast
import datetime
import inspect
import json
import os
import re
import shlex
import sqlite3
import textwrap

import pytest

import config
import coord
import decisions
import issues
import ledger
import notify
import prompt_pieces
import sessguard
import tracker
from helpers import write_session
from test_coord_launch import TABLE_HEAD, _plan  # noqa: E402 — 원장 있는 조정 이슈와 조각, 원장 표 머리(헬퍼 재사용)

SID = "aaaaaaaa-1111-4222-8333-944455556666"
SID2 = "bbbbbbbb-1111-4222-8333-944455556666"
T0 = datetime.datetime(2026, 10, 3, 10, 0, 0)
KEY = "coord.stall_seen"          # 시계 설정 키 — 사본 콘솔 증거 스크립트도 이 이름으로 읽는다
# `coord` 에서 조정자 칸에 닿는 함수(깨우고·글을 넣고·새로 띄운다) — `_reach_slot`·`_launch_new` 와 그 둘로 가는 입구다.
# 모두 콘솔 프로세스 안에서만 부른다(coord 모듈 독스트링). 멈춤 점검은 콘솔 밖인 tick.py 가 부르니 어느 것도 부르면
# 안 된다 — 같은 세션에 `--resume` 이 두 번 나간다(#746). 이 점검이 하는 일은 우편에 쓰기뿐이고, 배달은 뒤따르는 찌르기→콘솔이 한다.
CONSOLE_ONLY = ("deliver_all", "deliver_async", "_deliver_locked", "call", "_call_locked", "_reach_slot",
                "_launch_new", "handover")


class Clock:
    """가짜 시계 — `tracker._now` 와 `check_stalled(now=)` 가 같은 값을 본다."""

    def __init__(self):
        self.t = T0

    def iso(self):
        return self.t.isoformat(timespec="seconds")

    def at(self, minutes, seconds=0):
        self.t = T0 + datetime.timedelta(minutes=minutes, seconds=seconds)
        return self.iso()


class Probe:
    """주입하는 레지스트리와 사람 알림 — 산 세션 행을 `rows` 에 넣고, `error` 면 레지스트리가 못 읽은 척한다."""

    def __init__(self):
        self.rows, self.error, self.alerts, self.asked = [], "", [], 0

    def registry(self):
        self.asked += 1
        if self.error:
            raise sessguard.RegistryError(self.error)
        return list(self.rows)

    def alert(self, kind, title, **kw):
        self.alerts.append((kind, title, kw))
        return True


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(tracker, "_now", c.iso)
    return c


@pytest.fixture
def probe():
    return Probe()


@pytest.fixture(autouse=True)
def _no_delivery_outside_the_console(monkeypatch):
    """이 파일의 모든 테스트에서 `CONSOLE_ONLY` 를 막는다 — 멈춤 점검이 지나는 길에 배달이 끼면 그 테스트가 빨개진다.
    조정자 칸이 빈 테스트 DB 에서는 `deliver_all` 이 그냥 `no-coordinator` 를 돌려줘, 불러도 아무 일 없이 초록이다.
    `pytest.fail` 은 `BaseException` 이라 점검 안의 `except Exception` 이 삼키지 못한다."""
    def blocked(name):
        return lambda *a, **kw: pytest.fail(f"멈춤 점검이 콘솔 안에서만 부르는 coord.{name} 을 불렀다(#746)")
    for name in CONSOLE_ONLY:
        monkeypatch.setattr(coord, name, blocked(name))


@pytest.fixture
def frag(conn, clock):              # conn — conftest 의 임시 DB 연결
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    fid = tracker.create(conn, "하위 이슈", size="S", parent_id=cid)
    return cid, fid


def _merge(conn, iid, branch="worktree-a", state="merged"):
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    if state != "waiting":
        tracker.merge_req_mark(conn, rid, state, "abc1234")
    return rid


def _check(conn, clock, probe, minutes, seconds=0):
    return coord.check_stalled(conn, now=clock.at(minutes, seconds), registry=probe.registry,
                               alert=probe.alert)


def _stalls(conn):
    return [(r["frag_issue"], r["coord_issue"], r["text"]) for r in conn.execute(
        "SELECT * FROM coord_event WHERE kind='stall' ORDER BY id")]


def _seen(conn):
    return json.loads(tracker.setting_get(conn, KEY, "") or "{}")


def _live(sid, status="idle"):
    return {"sid": sid, "bg": sid[:8], "pid": 4242, "status": status, "sock": ""}


def _bind(conn, iid, sid=SID):
    tracker.add_session(conn, iid, "하위 이슈", claude_sid=sid, bg_id=sid[:8])


# ── 15분 · 1회 · 알림 ────────────────────────────────────────────────────────

@pytest.mark.parametrize("state", ["open", "doing"])
def test_a_merged_open_fragment_without_a_session_stalls_once_after_15_minutes(
        conn, clock, probe, frag, state):
    cid, fid = frag
    tracker.update(conn, fid, state=state)
    rid = _merge(conn, fid, "worktree-a")
    assert _check(conn, clock, probe, 0) == []
    assert _seen(conn) == {str(fid): clock.at(0)}
    assert _check(conn, clock, probe, 14, 59) == []
    assert _stalls(conn) == [] and probe.alerts == []

    lines = _check(conn, clock, probe, 15)
    text = (f"머지 요청 #{rid}(worktree-a) merged 뒤 15분 넘게 이슈가 {state} 로 열린 채 산 세션이 "
            "없다 — 묻지 말고 절단으로 닫고 남은 일을 넘겨라(합격선 안이면 coord-approve, 밖이면 issue-dispose, 남은 일을 "
            "가를 수 없을 때만 결정으로)")
    assert _stalls(conn) == [(fid, cid, text)]
    assert len(lines) == 1 and f"#{fid}" in lines[0]
    # 조정자에게 가는 우편 줄과 조정 이슈 로그가 「멈춤」으로 읽힌다
    ev = tracker.coord_events_pending(conn)
    assert [e["kind"] for e in ev] == ["stall"] and "멈춤" in coord.event_line(ev[0])
    assert tracker.logs(conn, cid)[0]["text"].startswith(f"[조정 사건] 하위 이슈 #{fid} 멈춤 — 머지 요청")
    # 사람 알림 한 번 — 지시문의 「사람 알림은 관제소가 이미 보냈다」가 사실이 되는 자리
    assert len(probe.alerts) == 1
    kind, title, kw = probe.alerts[0]
    assert (kind, title) == ("coord", f"🧭 조정 하위 이슈 #{fid} 이 머지 뒤 멈췄다")
    assert kw["url"] == f"{coord.OPS_SVC_BASE}/issues/{fid}"
    assert (kw["prio"], kw["issue_id"], kw["tags"], kw["dedup"]) == (
        4, fid, ["compass"], f"coord-stall:{fid}:{rid}")
    assert f"#{rid}" in kw["body"] and "worktree-a" in kw["body"] and f"#{cid}" in kw["body"]


def test_the_next_checks_do_not_repeat_the_stall(conn, clock, probe, frag):
    cid, fid = frag
    _merge(conn, fid)
    _check(conn, clock, probe, 0)
    assert len(_check(conn, clock, probe, 15)) == 1
    for m in (20, 25, 60, 600):
        assert _check(conn, clock, probe, m) == []
    assert len(_stalls(conn)) == 1 and len(probe.alerts) == 1


def test_each_fragment_is_judged_on_its_own(conn, clock, probe):
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    f1 = tracker.create(conn, "하위 이슈1", size="S", parent_id=cid)
    f2 = tracker.create(conn, "하위 이슈2", size="S", parent_id=cid)
    _merge(conn, f1, "worktree-a")
    _merge(conn, f2, "worktree-b")
    _bind(conn, f2, SID2)
    probe.rows = [_live(SID2)]
    _check(conn, clock, probe, 0)
    _check(conn, clock, probe, 15)
    assert [s[0] for s in _stalls(conn)] == [f1]
    assert [a[2]["issue_id"] for a in probe.alerts] == [f1]


# ── 산 세션 · 레지스트리 ─────────────────────────────────────────────────────

@pytest.mark.parametrize("status", ["idle", "busy"])
def test_a_live_session_idle_included_is_not_a_stall(conn, clock, probe, frag, status):
    """쉬는 세션도 산 것이다(`sessguard.live_bound`) — 결정을 물은 세션은 턴만 끝내고 15~60분 산다."""
    cid, fid = frag
    _merge(conn, fid)
    _bind(conn, fid)
    probe.rows = [_live(SID, status)]
    for m in (0, 15, 60):
        assert _check(conn, clock, probe, m) == []
    assert _stalls(conn) == [] and probe.alerts == [] and _seen(conn) == {}


def test_a_returning_session_restarts_the_clock(conn, clock, probe, frag):
    cid, fid = frag
    _merge(conn, fid)
    _bind(conn, fid)
    _check(conn, clock, probe, 0)
    assert _seen(conn) == {str(fid): clock.at(0)}
    probe.rows = [_live(SID)]
    _check(conn, clock, probe, 10)
    assert _seen(conn) == {}
    probe.rows = []
    _check(conn, clock, probe, 12)
    assert _seen(conn) == {str(fid): clock.at(12)}
    assert _check(conn, clock, probe, 26, 59) == [] and _stalls(conn) == []
    assert len(_check(conn, clock, probe, 27)) == 1 and len(_stalls(conn)) == 1


def test_a_registry_error_sends_nothing_and_leaves_the_clock(conn, clock, probe, frag, monkeypatch):
    """못 물어본 것은 「후보 아님」이 아니다 — 시계를 빼지도 새로 넣지도 않는다(controller Ruling)."""
    cid, fid = frag
    _merge(conn, fid)
    _check(conn, clock, probe, 0)
    before = tracker.setting_get(conn, KEY)
    probe.error = "권한 없음"
    real_set = tracker.setting_set
    monkeypatch.setattr(tracker, "setting_set",
                        lambda *a, **kw: pytest.fail("레지스트리를 못 읽었는데 시계를 썼다"))
    lines = _check(conn, clock, probe, 20)
    assert len(lines) == 1 and "레지스트리" in lines[0] and "권한 없음" in lines[0]
    assert _stalls(conn) == [] and probe.alerts == [] and tracker.setting_get(conn, KEY) == before
    # 레지스트리가 돌아오면 묵은 시계 그대로 사건 1회
    monkeypatch.setattr(tracker, "setting_set", real_set)
    probe.error = ""
    assert len(_check(conn, clock, probe, 25)) == 1 and len(probe.alerts) == 1


def test_a_registry_error_on_the_first_look_writes_no_clock(conn, clock, probe, frag):
    cid, fid = frag
    _merge(conn, fid)
    probe.error = "권한 없음"
    for m in (0, 30):
        assert len(_check(conn, clock, probe, m)) == 1
    assert tracker.setting_get(conn, KEY) == "" and _stalls(conn) == [] and probe.alerts == []


def test_the_registry_is_asked_only_when_a_fragment_needs_it(conn, clock, probe, frag):
    """산 세션을 물을 후보가 없으면 레지스트리를 읽지 않는다 — 조각이 없는 날마다 5분마다 「건너뜀」 줄이
    journal 에 쌓이지 않는다."""
    cid, fid = frag                                     # 머지 요청 없음 — 후보가 아니다
    probe.error = "권한 없음"
    assert _check(conn, clock, probe, 0) == [] and probe.asked == 0


# ── 후보가 아닌 꼴 ──────────────────────────────────────────────────────────

def _no_merge_request(conn, cid, fid):
    return fid


def _latest_waiting(conn, cid, fid):
    _merge(conn, fid, "worktree-a")
    _merge(conn, fid, "worktree-b", state="waiting")
    return fid


def _latest_failed(conn, cid, fid):
    _merge(conn, fid, "worktree-a")
    _merge(conn, fid, "worktree-b", state="failed")
    return fid


def _hold(conn, cid, fid):
    _merge(conn, fid)
    tracker.update(conn, fid, state="hold")
    return fid


def _closed(conn, cid, fid):
    _merge(conn, fid)
    tracker.update(conn, fid, state="done")
    return fid


def _archived(conn, cid, fid):
    _merge(conn, fid)
    conn.execute("UPDATE issue SET archived_until='2026-10-04' WHERE id=?", (fid,))
    conn.commit()
    return fid


def _ordinary_issue(conn, cid, fid):
    plain = tracker.create(conn, "일반", size="S")
    _merge(conn, plain)
    return plain


def _child_of_ordinary(conn, cid, fid):
    plain = tracker.create(conn, "일반", size="S")
    kid = tracker.create(conn, "일반의 후속", size="S", parent_id=plain)
    _merge(conn, kid)
    return kid


def _grandchild(conn, cid, fid):
    """조각의 자식(손자)은 조각이 아니다 — 판정은 직접 부모의 조정 태그뿐이다."""
    kid = tracker.create(conn, "하위 이슈의 후속", size="S", parent_id=fid)
    _merge(conn, kid)
    return kid


def _coord_closed(conn, cid, fid):
    _merge(conn, fid)
    tracker.update(conn, cid, state="done")
    return fid


def _open_decision(conn, cid, fid):
    _merge(conn, fid)
    tracker.add_decision(conn, fid, title="A 냐 B 냐", body="")
    return fid


def _wait(tag):
    def setup(conn, cid, fid):
        _merge(conn, fid)
        tracker.update(conn, fid, tags=tag)
        return fid
    setup.__name__ = f"_{tag}"
    return setup


def _open_lease(conn, cid, fid):
    _merge(conn, fid)
    tracker.lease_add(conn, fid, "relay", "aaaaaaaa", "bbbbbbbb")
    return fid


@pytest.mark.parametrize("setup", [
    _no_merge_request, _latest_waiting, _latest_failed, _hold, _closed, _archived, _ordinary_issue,
    _child_of_ordinary, _grandchild, _coord_closed, _open_decision, _wait("wait:push"),
    _wait("wait:merge"), _wait("wait:slot"), _open_lease,
], ids=lambda f: f.__name__.lstrip("_"))
def test_not_a_stall(conn, clock, probe, frag, setup):
    cid, fid = frag
    iid = setup(conn, cid, fid)
    for m in (0, 30, 600):
        assert _check(conn, clock, probe, m) == []
    assert _stalls(conn) == [] and probe.alerts == [] and str(iid) not in _seen(conn)


def test_an_archive_that_ends_today_is_back(conn, clock, probe, frag):
    """보관 날짜가 오늘이면 돌아온 날이다(`tracker.archive_visible` 과 같은 경계) — 오늘은 `now` 의 날짜다."""
    cid, fid = frag
    _merge(conn, fid)
    conn.execute("UPDATE issue SET archived_until='2026-10-03' WHERE id=?", (fid,))
    conn.commit()
    _check(conn, clock, probe, 0)
    assert len(_check(conn, clock, probe, 15)) == 1


def test_a_stale_wait_decision_mark_does_not_hide_a_stall(conn, clock, probe, frag):
    """#863 의 꼴 — 결정은 다 닫혔는데 `wait:decision` 표식만 남았다. 그 표식은 아무것도 띄우지 않는다."""
    cid, fid = frag
    _merge(conn, fid)
    tracker.update(conn, fid, tags="wait:decision")
    did = tracker.add_decision(conn, fid, title="A 냐 B 냐", body="")
    tracker.answer_decision(conn, did, answer="A", answer_opt=1, by="session")
    assert tracker.unanswered_decisions(conn, fid) == []
    _check(conn, clock, probe, 0)
    assert len(_check(conn, clock, probe, 15)) == 1 and len(probe.alerts) == 1


def test_stall_wait_tags_are_the_resume_marks_minus_the_decision_mark():
    """coord 는 issues·batch 를 맨 위에서 import 할 수 없어 이름을 한 번 더 적는다 — 재개 표식이 늘면
    멈춤 감시가 그 표식을 대기로 볼지 여기서 정해야 한다."""
    assert set(coord.STALL_WAIT_TAGS) == set(issues.WAIT_TAGS) - {tracker.WAIT_DECISION_TAG}


# ── 새 일화 · 기록 실패 · 시계 쓰기 ──────────────────────────────────────────

def test_a_new_merge_after_a_stall_is_a_new_episode(conn, clock, probe, frag):
    cid, fid = frag
    r1 = _merge(conn, fid, "worktree-a")
    _check(conn, clock, probe, 0)
    _check(conn, clock, probe, 15)
    assert len(_stalls(conn)) == 1
    clock.at(20)                                        # 새 회차가 머지 요청을 다시 낸다
    r2 = tracker.merge_req_create(conn, fid, "worktree-b", "초록")
    assert _check(conn, clock, probe, 20) == [] and _seen(conn) == {}
    clock.at(30)
    tracker.merge_req_mark(conn, r2, "merged", "def5678")
    assert _check(conn, clock, probe, 30) == []
    assert _check(conn, clock, probe, 44, 59) == []
    assert len(_check(conn, clock, probe, 45)) == 1
    assert _check(conn, clock, probe, 50) == []
    texts = [s[2] for s in _stalls(conn)]
    assert len(texts) == 2 and f"#{r1}(worktree-a)" in texts[0] and f"#{r2}(worktree-b)" in texts[1]
    assert [a[2]["dedup"] for a in probe.alerts] == [f"coord-stall:{fid}:{r1}",
                                                     f"coord-stall:{fid}:{r2}"]


@pytest.mark.parametrize("registry_down", [False, True], ids=["plain", "registry-outage"])
def test_a_merge_landing_between_two_checks_restarts_the_fifteen_minutes(
        conn, clock, probe, frag, registry_down):
    """두 점검 사이에 새 머지 요청이 등록되고 머지까지 끝나면(그동안 점검이 그 조각을 후보 아님으로 본 적이 없다) 옛 일화의
    시계가 그대로 이어졌다 — 머지 1분 뒤에 「merged 뒤 15분 넘게」 사건이 나가 사건 본문이 거짓이었다. 처음 본 시각은
    가장 최근 머지 요청의 `updated` 보다 앞설 수 없다. 레지스트리 장애는 시계를 통째로 얼려 그 창을 넓힌다."""
    cid, fid = frag
    _merge(conn, fid, "worktree-a")
    _check(conn, clock, probe, 0)
    assert len(_check(conn, clock, probe, 15)) == 1                 # 첫 일화의 사건
    clock.at(21)
    r2 = tracker.merge_req_create(conn, fid, "worktree-b", "초록")   # :21 등록
    clock.at(24)
    tracker.merge_req_mark(conn, r2, "merged", "def5678")           # :24 머지 — 그 사이 점검이 없었다
    if registry_down:
        probe.error = "권한 없음"
        assert "레지스트리" in _check(conn, clock, probe, 25)[0]       # 시계는 :00 에 얼어 있다
        probe.error = ""
    assert _check(conn, clock, probe, 26) == [] and len(_stalls(conn)) == 1
    assert _check(conn, clock, probe, 38, 59) == []                 # 머지 :24 + 14분 59초
    assert len(_check(conn, clock, probe, 39)) == 1                 # + 15분
    texts = [s[2] for s in _stalls(conn)]
    assert len(texts) == 2 and f"#{r2}(worktree-b)" in texts[1]
    assert len(probe.alerts) == 2 and _check(conn, clock, probe, 60) == []


def test_a_stall_in_the_same_second_as_the_merge_already_counts(conn, clock, probe, frag):
    """중복 억제의 경계 — 가장 최근 머지 요청의 `updated` 와 같은 초에 쓴 멈춤 사건도 그 일화의 것이다
    (「같은 초이거나 그 뒤」). 시각이 초 단위라 `>` 로 견주면 같은 초의 사건을 못 보고 한 번 더 알린다."""
    cid, fid = frag
    _merge(conn, fid)                                               # updated = T0
    tracker.coord_event_add(conn, cid, fid, "stall", "앞서 남긴 멈춤")  # created = T0
    _check(conn, clock, probe, 0)
    assert _check(conn, clock, probe, 15) == [] and probe.alerts == [] and len(_stalls(conn)) == 1


def test_the_merge_workers_merge_event_does_not_suppress_a_stall(conn, clock, probe, frag):
    """머지 워커는 머지 직후 그 조각에 `merge` 사건을 쓴다(`merge_worker._coord_after` → `coord.record_event`) — 그
    `created` 는 머지 요청의 `updated` 와 같은 초이거나 그 뒤다. 중복 억제가 사건 종류를 안 보면 그 사건 하나가 모든
    멈춤을 가려 운영에선 감시가 영영 안 울리는데, `_merge` 만 쓰는 다른 테스트는 그 사건이 없어 초록이다."""
    cid, fid = frag
    _merge(conn, fid)
    coord.record_event(conn, fid, "merge", "worktree-a → main (ok)")     # `_coord_after` 가 머지 직후 쓰는 줄
    _check(conn, clock, probe, 0)
    assert len(_check(conn, clock, probe, 15)) == 1 and len(probe.alerts) == 1
    assert [e["kind"] for e in tracker.coord_events_pending(conn)] == ["merge", "stall"]


def test_siblings_that_stall_together_are_each_reported(conn, clock, probe):
    """중복 억제는 조각마다다 — 한 조각의 멈춤 사건이 같은 조정 이슈의 다른 조각 멈춤을 가리면 안 된다(조각은 셋까지
    동시에 돈다, coordinator.md). 같은 점검 안에서 앞 조각이 방금 쓴 사건의 `created` 가 뒤 조각의 문턱(그 조각 머지
    요청의 `updated`) 이상이라, 조각을 안 가르면 뒤 조각이 이미 알렸다고 친다."""
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    f1 = tracker.create(conn, "하위 이슈1", size="S", parent_id=cid)
    f2 = tracker.create(conn, "하위 이슈2", size="S", parent_id=cid)
    _merge(conn, f1, "worktree-a")
    _merge(conn, f2, "worktree-b")
    _check(conn, clock, probe, 0)
    _check(conn, clock, probe, 15)
    assert [s[0] for s in _stalls(conn)] == [f1, f2]
    assert [a[2]["issue_id"] for a in probe.alerts] == [f1, f2]


@pytest.mark.parametrize("how", ["raises", "refuses"])
def test_no_human_alert_when_the_event_was_not_recorded(conn, clock, probe, frag, monkeypatch, how):
    """사람 알림은 사건이 우편에 들어간 뒤에만 — 조정자가 모르는 멈춤을 사람만 들으면 지시문의 말이 거짓이
    된다. 기록이 없으니 중복 억제도 없어 다음 점검이 다시 시도한다."""
    cid, fid = frag
    _merge(conn, fid)
    _check(conn, clock, probe, 0)
    # 되돌릴 때 `monkeypatch.undo()` 를 쓰지 않는다 — conftest autouse 격리(DB 경로·발행)도 같은 객체라 함께 풀린다
    real_add, real_record = tracker.coord_event_add, coord.record_event
    if how == "raises":
        def locked(*a, **kw):
            raise sqlite3.OperationalError("database is locked")
        monkeypatch.setattr(tracker, "coord_event_add", locked)
    else:
        monkeypatch.setattr(coord, "record_event", lambda *a, **kw: None)
    lines = _check(conn, clock, probe, 15)
    assert probe.alerts == [] and _stalls(conn) == [] and len(lines) == 1 and f"#{fid}" in lines[0]
    if how == "raises":
        assert "database is locked" in lines[0]
    monkeypatch.setattr(tracker, "coord_event_add", real_add)
    monkeypatch.setattr(coord, "record_event", real_record)
    assert len(_check(conn, clock, probe, 20)) == 1 and len(probe.alerts) == 1


def test_a_stall_row_whose_log_line_failed_still_alerts_the_human(conn, clock, probe, frag, monkeypatch):
    """`record_event` 는 우편 행을 커밋한 뒤 조정 이슈 로그 한 줄(`add_log`)을 따로 쓴다 — 그 줄이 터져도 행은 이미
    조정자 우편에 대기한다. 그 행이 다음 점검들의 중복 억제로 남는데 알림까지 안 가면, 「사람 알림은 관제소가 이미
    보냈다」는 조정자 지시문이 거짓이 되고 사람은 영영 모른다. 행이 있으면 알림을 이어간다."""
    cid, fid = frag
    _merge(conn, fid)
    _check(conn, clock, probe, 0)

    def locked(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "add_log", locked)
    lines = _check(conn, clock, probe, 15)
    assert len(_stalls(conn)) == 1 and len(probe.alerts) == 1
    assert [e["kind"] for e in tracker.coord_events_pending(conn)] == ["stall"]
    assert len(lines) == 1 and f"#{fid}" in lines[0]
    assert "database is locked" in lines[0] and "사람 알림 보냄" in lines[0]
    assert _check(conn, clock, probe, 20) == [] and len(probe.alerts) == 1      # 알림도 한 번뿐이다


def test_a_failed_second_episode_is_not_mistaken_for_the_first_episodes_row(conn, clock, probe, frag, monkeypatch):
    """반대 상태 — 우편에 행이 안 들어갔으면 알리지 않는다. 행을 다시 찾는 문턱은 이 일화의 머지 요청(`updated`)이라, 앞
    일화가 남긴 멈춤 행을 이 일화의 것으로 읽어 알림을 내보내지 않는다."""
    cid, fid = frag
    _merge(conn, fid, "worktree-a")
    _check(conn, clock, probe, 0)
    assert len(_check(conn, clock, probe, 15)) == 1                 # 앞 일화의 행과 알림
    clock.at(20)
    r2 = tracker.merge_req_create(conn, fid, "worktree-b", "초록")
    clock.at(30)
    tracker.merge_req_mark(conn, r2, "merged", "def5678")
    _check(conn, clock, probe, 30)

    def locked(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "coord_event_add", locked)
    lines = _check(conn, clock, probe, 45)
    assert len(lines) == 1 and "못 남겼다" in lines[0] and "database is locked" in lines[0]
    assert len(_stalls(conn)) == 1 and len(probe.alerts) == 1       # 앞 일화의 것뿐이다


def test_an_unreadable_row_lookup_after_a_failed_log_line_counts_as_not_recorded(conn, clock, probe, frag, monkeypatch):
    """로그 줄이 터진 뒤 행을 다시 읽는 것까지 터지면(DB 가 계속 잠겼다) 못 남긴 것으로 본다 — 그 예외가 점검 밖으로
    새면 같은 점검의 다른 조각 점검이 끊기고 tick.py 가 점검 전체를 실패로 찍는다."""
    cid, fid = frag
    _merge(conn, fid)
    _check(conn, clock, probe, 0)
    broken = []
    real_since = tracker.coord_event_since

    def locked_log(*a, **kw):
        broken.append(1)
        raise sqlite3.OperationalError("database is locked")

    def since(*a, **kw):
        if broken:                                                  # 로그 줄이 터진 뒤의 재확인
            raise sqlite3.OperationalError("database is locked")
        return real_since(*a, **kw)
    monkeypatch.setattr(tracker, "add_log", locked_log)
    monkeypatch.setattr(tracker, "coord_event_since", since)
    lines = _check(conn, clock, probe, 15)
    assert broken and len(lines) == 1 and "못 남겼다" in lines[0] and probe.alerts == []


@pytest.mark.parametrize("exc, said", [
    (OSError("연결 거부"), "연결 거부"), (ValueError("나쁜 값"), "나쁜 값"),
    (sqlite3.OperationalError("database is locked"), "database is locked"),
    (RuntimeError(), "RuntimeError")], ids=["oserror", "valueerror", "sqlite", "empty-message"])
def test_a_raising_human_alert_keeps_the_event_and_the_other_fragments(conn, clock, probe, exc, said):
    """사람 알림이 예외를 내면 — 발행이 실패하는 모양은 하나가 아니다 — 이미 우편에 든 사건은 되돌리지 않고, 돌려주는
    줄이 사건 번호와 사유를 말하며(빈 메시지는 예외 이름), 같은 점검의 다른 조각 알림은 이어진다. 받는 폭은 `except
    Exception` 이다: 좁히면 알림 구현이 던지는 다른 예외가 점검 밖으로 새어, 그 회차의 나머지 조각과 그 회차가
    journal 에 찍을 줄을 잃는다(tick.py 는 자기 `except Exception` 으로 받으므로 뒤 블록인 찌르기는 그대로 돈다).
    사건 행이 중복 억제라 그 알림은 다시 시도하지 않는다."""
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    f1 = tracker.create(conn, "하위 이슈1", size="S", parent_id=cid)
    f2 = tracker.create(conn, "하위 이슈2", size="S", parent_id=cid)
    _merge(conn, f1, "worktree-a")
    _merge(conn, f2, "worktree-b")

    def alert(kind, title, **kw):
        if kw["issue_id"] == f1:
            raise exc
        return probe.alert(kind, title, **kw)

    def check(minutes):
        return coord.check_stalled(conn, now=clock.at(minutes), registry=probe.registry, alert=alert)
    check(0)
    lines = check(15)
    assert [s[0] for s in _stalls(conn)] == [f1, f2]                        # 알림이 터진 조각의 사건도 우편에 남는다
    eid = conn.execute("SELECT id FROM coord_event WHERE frag_issue=? AND kind='stall'", (f1,)).fetchone()[0]
    assert len(lines) == 2 and lines[0] == f"조정 하위 이슈 #{f1} 멈춤 사건 #{eid} — 사람 알림 실패: {said}"
    assert f"하위 이슈 #{f2}" in lines[1] and "사람 알림 보냄" in lines[1]
    assert [a[2]["issue_id"] for a in probe.alerts] == [f2]
    assert check(20) == [] and [a[2]["issue_id"] for a in probe.alerts] == [f2]


def test_the_clock_is_written_only_when_it_changes(conn, clock, probe, frag, monkeypatch):
    """5분마다 도는 자리라 무변화 점검에서 쓰지 않는다(`tick.check_quiet_release` 의 `notify.quiet_last`
    와 같은 규율)."""
    writes = []
    real = tracker.setting_set

    def spy(c, key, value):
        writes.append((key, value))
        real(c, key, value)
    monkeypatch.setattr(tracker, "setting_set", spy)
    cid, fid = frag
    _merge(conn, fid)
    _check(conn, clock, probe, 0)
    assert writes == [(KEY, json.dumps({str(fid): clock.at(0)}))]
    for m in (5, 15, 20):
        _check(conn, clock, probe, m)
    assert len(writes) == 1
    tracker.update(conn, fid, state="done")
    _check(conn, clock, probe, 25)
    assert writes[-1] == (KEY, "{}") and len(writes) == 2
    _check(conn, clock, probe, 30)
    assert len(writes) == 2


def test_without_now_the_clock_is_the_wall_clock_in_seconds(conn, clock, probe, frag):
    """tick.py 는 `now` 없이 부른다 — 벽시계를 초 단위 ISO(`isoformat(timespec="seconds")`)로 적는다."""
    cid, fid = frag
    _merge(conn, fid)
    assert coord.check_stalled(conn, registry=probe.registry, alert=probe.alert) == []
    first = _seen(conn)[str(fid)]
    assert first == datetime.datetime.fromisoformat(first).isoformat(timespec="seconds")


def test_a_broken_clock_value_restarts_the_clock_instead_of_failing(conn, clock, probe, frag):
    cid, fid = frag
    _merge(conn, fid)
    tracker.setting_set(conn, KEY, json.dumps({str(fid): "어제쯤"}))
    assert _check(conn, clock, probe, 0) == []
    assert _seen(conn) == {str(fid): clock.at(0)}
    tracker.setting_set(conn, KEY, "[1, 2")
    assert _check(conn, clock, probe, 5) == [] and _seen(conn) == {str(fid): clock.at(5)}


@pytest.mark.parametrize("value", [{}, {"at": "2026-10-03T10:00:00"}, [], 7, None],
                         ids=["dict", "dict-with-time", "list", "number", "null"])
def test_a_clock_value_that_is_not_a_string_restarts_the_clock_instead_of_failing(
        conn, clock, probe, frag, value):
    """시각 칸이 문자열이 아닌 값(사전·배열·숫자·null)이어도 점검이 터지지 않는다. 사전에 `[:19]` 를 쓰면 Python 3.13
    에서는 TypeError 가 아니라 KeyError 라 `_stall_seen` 의 except 튜플이 못 받았고, 점검이 5분마다 같은 자리에서
    터져 시계가 다시 쓰이지 않았다 — 손으로 고쳤거나 깨진 설정에서만 닿는다. 그런 값은 버리고 시계는 처음부터다."""
    cid, fid = frag
    _merge(conn, fid)
    tracker.setting_set(conn, KEY, json.dumps({str(fid): value}))
    assert _check(conn, clock, probe, 0) == []
    assert _seen(conn) == {str(fid): clock.at(0)}               # 버리고 지금 시각으로 다시 적었다
    assert len(_check(conn, clock, probe, 15)) == 1             # 그 시각부터 15분이다


# ── 기본 주입 — 부를 때 푼다 ─────────────────────────────────────────────────

def test_the_default_registry_reads_the_session_folder(conn, clock, frag, monkeypatch):
    """`registry` 를 안 주면 진짜 `sessguard.registry_rows` 가 레지스트리 폴더(conftest 의 가짜
    `WATCHDOG_CLAUDE_SESSIONS`)를 읽는다 — 부를 때 풀어야 테스트의 monkeypatch 가 따라온다."""
    cid, fid = frag
    _merge(conn, fid)
    _bind(conn, fid)
    path = write_session(os.environ["WATCHDOG_CLAUDE_SESSIONS"], SID, pid=4242, status="idle")
    monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append((kind, title, kw)) or True)
    for m in (0, 30):
        assert coord.check_stalled(conn, now=clock.at(m)) == []
    os.remove(path)                                     # 세션이 사라졌다
    coord.check_stalled(conn, now=clock.at(31))
    assert len(coord.check_stalled(conn, now=clock.at(46))) == 1
    assert [(k, kw["dedup"]) for k, _t, kw in sent] == [
        ("coord", f"coord-stall:{fid}:{tracker.merge_reqs_for(conn, fid)[-1]['id']}")]


def test_an_unreadable_session_folder_is_a_skip_not_a_stall(conn, clock, frag, monkeypatch, tmp_path):
    """폴더를 못 읽으면(폴더 아님·권한) 건너뛴다. 폴더가 아예 **없는** 것은 이슈 #20089 부터 「산 세션 없음」이라
    여기 갈래가 아니다(`sessguard.registry_rows`)."""
    cid, fid = frag
    _merge(conn, fid)
    not_dir = tmp_path / "폴더-아님"
    not_dir.write_text("", encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(not_dir))
    monkeypatch.setattr(notify, "emit", lambda *a, **kw: pytest.fail("레지스트리 없이 알렸다"))
    for m in (0, 30):
        lines = coord.check_stalled(conn, now=clock.at(m))
        assert len(lines) == 1 and "레지스트리" in lines[0]
    assert _stalls(conn) == [] and tracker.setting_get(conn, KEY) == ""


def test_the_default_alert_is_a_real_notification(conn, clock, probe, frag):
    """기본 알림은 `notify.emit` 이다 — 브리프의 키워드(body·url·prio·issue_id·tags·dedup)를 진짜 서명이
    받아 알림 원장에 한 줄을 남긴다(발행은 conftest 가 막는다)."""
    cid, fid = frag
    rid = _merge(conn, fid)
    coord.check_stalled(conn, now=clock.at(0), registry=probe.registry)
    coord.check_stalled(conn, now=clock.at(15), registry=probe.registry)
    rows = [dict(r) for r in conn.execute("SELECT * FROM notification WHERE kind='coord'")]
    assert len(rows) == 1
    r = rows[0]
    assert (r["title"], r["prio"], r["issue_id"], r["dedup"]) == (
        f"🧭 조정 하위 이슈 #{fid} 이 머지 뒤 멈췄다", 4, fid, f"coord-stall:{fid}:{rid}")
    assert r["url"] == f"{coord.OPS_SVC_BASE}/issues/{fid}" and f"#{rid}" in r["body"]


# ── tick.py 5분 점검 배선 ────────────────────────────────────────────────────

def test_tick_main_runs_the_stall_check_guarded_and_right_before_the_poke():
    """`tick.main()` 은 세션 목록 ssh·실 DB 까지 건드려 스텁 없이는 못 부르므로 배선만 본다(test_coord_events 의
    `test_tick_main_is_wired_to_poke_coord_mail` 과 같은 꼴). 멈춤 감시는 모든 예외(`except Exception`)를 받아 찍고
    끝나는 try 안에 있어야 한다 — 받는 폭을 좁히거나(`except ValueError`) 되던지거나 일찍 돌아가면 sqlite3 오류 하나가
    `main()` 을 찌르기 앞에서 끝낸다. 우편을 쓴 그 점검 바로 뒤에 찌르기가 와야 같은 회차에 콘솔이 배달한다. tick.py 는
    배달을 직접 부르지 않는다 — 콘솔 밖에서 부르면 같은 세션에 `--resume` 이 두 번 나간다(#746). 멈춤 블록은 조정자
    칸에 닿는 입구(`CONSOLE_ONLY` 전부)를 하나도 안 부르고, tick.py 어디서도 `deliver_all` 을 안 부른다."""
    import tick
    tree = ast.parse(textwrap.dedent(inspect.getsource(tick.main)))

    def calls(node, name):
        return any(isinstance(n, ast.Call)
                   and name in (getattr(n.func, "id", None), getattr(n.func, "attr", None))
                   for n in ast.walk(node))
    body = tree.body[0].body
    tries = [(i, t) for i, t in enumerate(body) if isinstance(t, ast.Try)]
    stall = [(i, t) for i, t in tries if any(calls(s, "check_stalled") for s in t.body)]
    poke = [(i, t) for i, t in tries if any(calls(s, "poke_coord_mail") for s in t.body)]
    assert len(stall) == 1 and len(poke) == 1
    handlers = stall[0][1].handlers
    assert any("멈춘 조정 하위 이슈 감시 실패" in ast.unparse(h) for h in handlers)
    assert [ast.unparse(h.type) if h.type is not None else None for h in handlers] == ["Exception"], \
        "멈춤 감시 try 는 옆 블록들처럼 `except Exception` 하나로 받아야 한다(좁히면 sqlite3 오류가 main() 을 죽인다)"
    assert not any(isinstance(n, (ast.Raise, ast.Return)) for h in handlers for n in ast.walk(h)), \
        "핸들러가 되던지거나 돌아가면 main() 이 찌르기 앞에서 끝난다 — 찍고 지나가야 한다"
    assert poke[0][0] == stall[0][0] + 1, "멈춤 감시는 찌르기 바로 앞이어야 한다"
    for name in CONSOLE_ONLY:
        assert not calls(stall[0][1], name), (
            f"tick.py 의 멈춤 감시 블록이 콘솔 안에서만 부르는 {name} 을 부른다 — 우편에 쓰기만 하고 배달은 바로 뒤 "
            "찌르기가 콘솔에 맡긴다(#746)")
    assert not calls(ast.parse(inspect.getsource(tick)), "deliver_all")


# ── 콘솔 밖에서는 배달하지 않는다(#746) ──────────────────────────────────────

def test_the_stall_check_source_never_calls_a_delivery_entry():
    """위 autouse 는 테스트가 지난 길만 막는다 — 사람 알림이 터지는 갈래처럼 안 지나는 갈래에 낀 배달은 못 본다.
    그래서 멈춤 점검이 도는 함수들(`check_stalled` 와 그가 부르는 이 모듈의 `_stall_seen`·`_report_stall`·
    `record_event`)의 소스에서도 `CONSOLE_ONLY` 의 호출을 찾는다. tick.py 쪽은 위 배선 테스트가 본다. 함수마다 읽은
    호출 집합이 비어 있지 않음도 잰다 — 소스를 못 읽거나 파싱이 호출을 하나도 못 잡으면 `not called & …` 가 빈 집합에
    대해 늘 참이라 이 검사가 아무것도 안 보고 초록이 된다(모집단 단언)."""
    for fn in (coord.check_stalled, coord._stall_seen, coord._report_stall, coord.record_event):
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        called = {getattr(n.func, "id", None) or getattr(n.func, "attr", None)
                  for n in ast.walk(tree) if isinstance(n, ast.Call)}
        assert called, f"coord.{fn.__name__} 소스에서 호출을 하나도 못 읽었다 — 정적 검사가 빈 집합을 보고 있다"
        assert not called & set(CONSOLE_ONLY), (
            f"coord.{fn.__name__} 이 콘솔 안에서만 부르는 {sorted(called & set(CONSOLE_ONLY))} 를 부른다 — "
            "멈춤 점검은 우편에 쓰기만 하고 배달은 찌르기→콘솔이 한다(#746)")


# ── 머지가 닫힘보다 먼저 온 조각 — 닫으면 기다리던 조각이 풀린다(접면) ─────────────────

def _pending_kinds(conn):
    return [(e["frag_issue"], e["kind"]) for e in tracker.coord_events_pending(conn)]


def _merged_with_event(conn, fid, branch="worktree-a"):
    """머지 요청을 merged 로 찍고, 머지 워커(`merge_worker._coord_after`)처럼 머지 사건을 우편에 쓴다."""
    rid = _merge(conn, fid, branch)
    coord.record_event(conn, fid, "merge", f"{branch} → main (abc1234)")
    return rid


def test_a_fragment_closed_as_its_refusal_says_releases_the_waiting_fragment(conn):
    """머지 뒤 같은 이슈에 이어가려던 조각은 409 를 받고, 거절문대로 발견 줄을 남긴 뒤 `--end 절단` 으로 닫는다 — 이 판이 연
    길이고 머지 사건이 닫힘보다 먼저 온다(이슈 #883 최종 리뷰 I-1). 머지 사건 때는 조각이 열려 있어 `coord-launch` 가
    기다리던 조각을 「안 닫힘」으로 거절하고, 닫은 뒤에야 풀린다. 그래서 이미 머지된 조각의 닫힘도 사건으로 우편에 들어야
    조정자가 띄울 차례를 안다 — 빼먹으면 형제는 풀렸는데 아무도 모른다(#863 꼴). 우편 차례는 머지·발견·닫힘이고, 닫힘
    본문 끝은 조정자 지시문의 닫힘 줄이 읽는 `머지 요청 merged(…)` 다."""
    cid, (f1, f2) = _plan(conn, [("하위 이슈1", "—", "opus·high", "발사"), ("하위 이슈2", "#{0}", "opus·high", "대기")])
    tracker.update(conn, f1, state="doing")
    tracker.add_session(conn, f1, "i1x1", bg_id="abcd1234", auto_next=0)
    _merged_with_event(conn, f1)
    ok, why, *_ = coord.launch_gate(conn, f2)
    assert not ok and f"#{f1}(안 닫힘)" in why, why
    code, text = issues.handle_handoff_api(f1, "잔여", "상세", launch="0", bg="abcd1234")   # #863 꼴의 이어가기
    assert code == 409, text
    # 거절문 그대로 — 발견 줄을 먼저 남기고 닫는다. 리포트가 없으면 리포트 게이트가 먼저 막는다.
    code, _body, _loc = issues.handle_log(cid, {"text": [f"[조각 #{f1} 발견] 남은 일"]})
    assert code == 200
    code, out = issues.handle_close_api(f1, "여기까지", end="절단")
    assert code == 409 and "리포트" in out, out
    code, out = issues.handle_close_api(f1, "여기까지", no_report="리포트 없이 닫는다", end="절단")
    assert code == 200, out
    assert _pending_kinds(conn) == [(f1, "merge"), (f1, "finding"), (f1, "close")]
    ok, why, *_ = coord.launch_gate(conn, f2)
    assert ok, why
    close = [e for e in tracker.coord_events_pending(conn) if e["kind"] == "close"]
    assert len(close) == 1 and close[0]["text"].endswith("머지 요청 merged(worktree-a)"), close


def test_a_stalled_fragment_closed_by_the_coordinator_releases_the_waiting_fragment(conn, clock, probe):
    """멈춤 결정 1) 로 조정자가 닫는 조각도 머지가 닫힘보다 먼저다 — 멈춤은 「머지 뒤」다. 닫힘 사건이 우편에 들어야 조정자가
    지시문의 닫힘 줄대로 기다리던 조각을 띄우고, 그 조각의 `coord-launch` 판정은 닫힌 뒤 풀린다. 닫힌 조각은 다음 점검의
    후보가 아니라서 시계에서도 빠진다."""
    cid, (f1, f2) = _plan(conn, [("하위 이슈1", "—", "opus·high", "발사"), ("하위 이슈2", "#{0}", "opus·high", "대기")])
    tracker.update(conn, f1, state="doing")
    _merged_with_event(conn, f1)
    _check(conn, clock, probe, 0)
    _check(conn, clock, probe, 15)
    assert (f1, "stall") in _pending_kinds(conn) and len(probe.alerts) == 1
    # 조정자: 결정 1) → 지시문 그대로 절단으로 닫는다(`--keep-session` 은 CLI 가 쓰는 플래그라 서버 호출에는 없다)
    code, out = issues.handle_close_api(f1, "멈춤 — 절단", no_report="세션이 리포트 없이 죽었다", end="절단")
    assert code == 200, out
    assert (f1, "close") in _pending_kinds(conn)
    ok, why, *_ = coord.launch_gate(conn, f2)
    assert ok, why
    assert _check(conn, clock, probe, 20) == []
    assert tracker.setting_get(conn, KEY) == "{}"


# ── 조정자 지시문 ────────────────────────────────────────────────────────────

def _bin(name):
    import importlib.machinery
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", name)
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_") + "_cli", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def test_role_prompt_tells_the_coordinator_what_to_do_with_a_stall():
    """지시문 「굴리기」의 멈춤 줄은 다시 띄우거나 이어가지 말고 묻지 말고 `--keep-session` 을 단 절단으로 닫으라 하고,
    남은 일을 가를 수 없을 때만 결정으로 묻는다(이슈 #1963 판 3) — 그 경우 1) 의 처리는 같은 명령을 다시 적지 않고
    가리킨다. 그 명령 줄을 진짜 CLI 파서에 넣어 플래그가 갈리면 걸린다."""
    with open(coord.PROMPT_PATH, encoding="utf-8") as f:
        text = prompt_pieces.fill_machine(prompt_pieces.fill(f.read()))   # 조정자가 받는 꼴(실행기가 채운다)
    m = re.search(r"^## 굴리기\n(.*?)^## ", text, re.M | re.S)
    assert m, "「굴리기」 절이 있어야 한다"
    hits = [ln for ln in m.group(1).splitlines() if ln.startswith("  - 멈춤 → 「막힘」")]
    assert len(hits) == 1, "「굴리기」 사건 목록에 멈춤 줄이 하나 있어야 한다"
    line = hits[0]
    assert "사람 알림은 관제소가 이미 보냈다" in line and "[결정 필요] 하위 이슈 #M 멈춤 — " in line
    # 멈춤 결정 문안은 관제소가 받을 때 거는 결정 글 검사를 통과해야 한다(이슈 #1498) — 아니면 조정자가 올릴 때마다 거절된다
    asks = re.findall(r'"(\[결정 필요\] 하위 이슈 #M 멈춤[^"]*)"', line)
    assert len(asks) == 1 and decisions.lint_decision(asks[0]) == [], asks
    assert tracker.parse_decision(asks[0])["options"][0].startswith("절단하고 남은 일은 새 하위 이슈(안k)으로 — ")
    cmds = re.findall(r"`([^`]*/bin/issue-close [^`]*)`", line)
    assert len(cmds) == 1, "멈춤 줄에 issue-close 명령이 하나 있어야 한다"
    argv = [{"<M>": "902", "<요약>": "여기까지"}.get(a, a) for a in shlex.split(cmds[0])[1:]]
    keep, no_report, drop, end, rest = _bin("issue-close").parse_args(argv)
    assert (keep, end, rest) == (True, "절단", ["902", "여기까지"])
    # 멈춘 조각은 세션이 리포트를 못 붙이고 죽은 판이 대부분이라 닫기가 리포트 게이트에 걸린다 — 같은 줄이 그 탈출구(`--no-report`)도
    # 말하고(조정자 「마무리」 절의 문장과 같다), 그 플래그를 붙인 명령도 진짜 파서가 읽는다
    assert "리포트 게이트에 걸리면 `--no-report \"<사유>\"` 를 단다" in line
    keep, no_report, drop, end, rest = _bin("issue-close").parse_args(argv + ["--no-report", "세션이 리포트 없이 죽었다"])
    assert (keep, no_report, end, rest) == (True, "세션이 리포트 없이 죽었다", "절단", ["902", "여기까지"])


def _prompt_line(section, head):
    """지시문 `section` 절에서 `head` 로 시작하는 줄 — 하나뿐이어야 한다."""
    with open(coord.PROMPT_PATH, encoding="utf-8") as f:
        text = prompt_pieces.fill_machine(prompt_pieces.fill(f.read()))   # 조정자가 받는 꼴(실행기가 채운다)
    m = re.search(rf"^## {section}\n(.*?)^## ", text, re.M | re.S)
    assert m, f"「{section}」 절이 있어야 한다"
    hits = [ln for ln in m.group(1).splitlines() if ln.startswith(head)]
    assert len(hits) == 1, f"「{section}」에 {head!r} 로 시작하는 줄이 하나 있어야 한다"
    return hits[0]


def _rolling_line(head):
    """지시문 「굴리기」 절에서 `head` 로 시작하는 줄 — 하나뿐이어야 한다."""
    return _prompt_line("굴리기", head)


def _gate_says(phrase):
    """`launch_gate` 의 거절 줄에 그 문구가 있나 — 독스트링은 세지 않는다(test_coord_launch 의 인용 그물과 같은 자)."""
    fn = ast.parse(textwrap.dedent(inspect.getsource(coord.launch_gate))).body[0]
    doc = fn.body[0].value if isinstance(fn.body[0], ast.Expr) else None
    return any(phrase in n.value for n in ast.walk(fn)
               if isinstance(n, ast.Constant) and isinstance(n.value, str) and n is not doc)


def test_role_prompt_launches_the_waiting_fragments_when_a_merged_fragment_closes():
    """머지가 닫힘보다 먼저 온 조각을 닫으면 기다리던 조각을 띄우라고 한다(이슈 #883 최종 리뷰 I-1). 거절문대로 발견을 남기고
    절단으로 닫는 조각과 멈춤 결정 1) 로 조정자가 닫는 조각이 이 순서다. 머지 사건 때는 조각이 열려 있어 `coord-launch` 가
    기다리던 조각을 「안 닫힘」으로 거절하니, 닫힘 줄이 머지 요청이 없던 조각만 말하면 의존은 풀렸는데 아무도 안 띄운다(#863
    의 형제 묶임이 닫힌 조각으로 되풀이된다). 원장은 「머지」에서 「닫힘」으로 내려 적지 않는다 — 「마무리」의 「모든 조각이
    머지되면」이 그 칸을 읽는다. 멈춤 줄은 닫은 뒤 이 규칙으로 넘기고, 띄울 조각을 멈춘 조각의 번호로 「#M 을 기다리던
    조각」이라 가리킨다 — 「그 조각을 기다리던 조각」이면 바로 앞의 「대기 조각」으로도 읽힌다. 인용한 거절 문구는 판정
    코드에 그대로 있어야 한다."""
    close = _rolling_line("  - 닫힘 → 「닫힘」")
    assert close.startswith("  - 닫힘 → 「닫힘」(본문 끝이 `머지 요청 merged(…)` 면 「머지」).")
    assert ("머지 요청이 없었거나 이미 머지된 하위 이슈면 그 하위 이슈를 기다리던 하위 이슈 가운데 의존이 다 풀린 것을 상한 안에서 "
            "띄운다.") in close
    assert ("머지가 먼저 온 하위 이슈는 머지 사건 때 아직 열려 있어 `coord-launch` 가 기다리던 하위 이슈를 「#M(안 닫힘)」으로 "
            "거절하므로, 띄울 때는 이 닫힘이다.") in close
    assert _gate_says("(안 닫힘)"), "launch_gate 의 의존 거절에 「(안 닫힘)」이 없다 — 지시문과 판정의 문구가 갈렸다"
    assert close.endswith("머지 요청이 아직 머지 전이면 머지 사건 때 띄운다.")
    stall = _rolling_line("  - 멈춤 → 「막힘」")
    assert stall.endswith("#M 을 기다리던 하위 이슈는 위 「닫힘」 줄대로 띄운다 — 멈춘 하위 이슈는 이미 머지됐다.")


def test_role_prompt_holds_a_waiting_fragment_behind_a_finding_it_needs():
    """발견이 「대기」 조각의 전제이면 그 대기 조각의 의존 칸에 `안k` 를 더하라고 한다(최종 리뷰 I-2). 조각은 남은 일을 발견 줄로
    남기고 절단으로 닫으므로(이슈 #883), 안 더하면 발견을 남긴 조각이 닫히고 머지되는 대로 대기 조각이 남은 일보다 먼저 뜬다.
    붙드는 것은 `coord-launch` 의 「아직 이슈가 아니다」 거절이라 그 문구가 판정 코드에 그대로 있어야 한다. 발견과 닫힘이 한
    번에 오면 발견부터 반영하고 띄우는 일은 그 뒤다 — 차례가 거꾸로면 붙들 칸을 쓰기 전에 띄운다. 멈춤 결정 1) 로 조정자가
    닫는 조각의 남은 일에도 같은 규칙을 쓴다(발견 사건 없이 오는 잔여다)."""
    head = _rolling_line("- 사건이 오면 원장을 **먼저** 쓴다.")
    assert head.endswith("사건이 한 번에 여럿 오면 발견부터 원장에 반영하고, 닫힘과 머지로 하위 이슈를 띄우는 일은 그 뒤에 한다.")
    finding = _rolling_line("  - 발견 → ")
    assert "그 일이 아직 「대기」인 하위 이슈의 전제이면 그 대기 하위 이슈의 의존 칸에도 그 `안k` 를 더한다." in finding
    assert ("`coord-launch` 는 이슈가 아닌 `안k` 의존을 「아직 이슈가 아니다」로 거절하므로 이 한 칸이 대기 하위 이슈를 "
            "붙든다.") in finding
    assert _gate_says("아직 이슈가 아니다"), "launch_gate 의 의존 거절에 「아직 이슈가 아니다」가 없다"
    stall = _rolling_line("  - 멈춤 → 「막힘」")
    assert ("닫은 뒤 남은 일이 대기 하위 이슈의 전제이면 아래 「발견」 줄처럼 그 일의 `안k` 를 대기 하위 이슈의 의존 칸에 먼저 "
            "더하고,") in stall


def test_role_prompt_asks_right_away_for_a_draft_that_holds_a_waiting_fragment():
    """대기 조각을 붙든 `안k` 는 다음 승인까지 미루지 않는다(이슈 #883 재리뷰). 붙듦은 그 `안k` 의 승인을 기다리는데, 다른
    조각이 돌지 않으면 조정자를 깨울 조각 사건이 더 오지 않는다 — 「다음 승인 때」로 미루면 사람이 먼저 말을 걸지 않는 한
    아무도 묻지 않고 대기 조각은 「대기」로 영영 남는다. 합격선 안의 S·M 이면 묻지 않고 `coord-approve` 로 스스로
    승인하고(이슈 #1963 판 3 — 그 순서는 test_coord_selfapprove_texts 가 잰다), 묻는 경우(L·위험·거절·넣기·버리기
    권장)는 계획 승인·멈춤 줄과 같은 두 명령(`issue-log <N> "[결정 필요] …"` 다음에 `issue-wait-decision <N>`)으로 묻고,
    사람의 답이 조정자를 다시 부른다. 아무 조각도 붙들지 않는 `안k` 도 같다 — 옛 「다음 승인 때 묻는다」를 남기면 자가
    승인과 두 지시가 갈린다. 결정 문안은 결정함이 쓰는 파서에 넣어
    선택지 셋이 서는지 잰다 — 셋째 「버린다」의 답을 「아직 이슈가 아니다」 줄의 버림 갈래가 받는다. 표식 명령은 진짜 CLI
    파서에, 로그 명령은 `bin/issue-log` 가 받는 인자 꼴(번호 하나와 글 한 줄)에 넣는다."""
    finding = _rolling_line("  - 발견 → ")
    assert "새 하위 이슈가 필요하면 원장에 `안k`(계획)로 올린다." in finding
    assert ("대기 하위 이슈를 붙든 `안k` 와 합격선 안의 새 일은 묻지 않고 스스로 승인한다: ") in finding
    assert ("L 이거나 위험하거나 관제소가 거절하면, 또는 도는 하위 이슈의 합격선에 넣거나 버리자고 권할 때는 결정으로 "
            "묻는다:") in finding
    assert ("다른 하위 이슈가 돌지 않으면 너를 깨울 사건이 더 오지 않아, 다음 승인을 기다리면 아무도 묻지 않고 대기 하위 이슈는 "
            "「대기」로 남는다.") in finding
    assert finding.endswith("아무 하위 이슈도 붙들지 않는 `안k` 도 같다 — 합격선 안이면 지금 자가 승인하고, 묻는 경우면 "
                            "지금 묻는다.")
    bin_ = re.escape(config.CLI_BIN)
    logs = re.findall(rf"`({bin_}/issue-log <N> \"\[결정 필요\] [^`]*)`", finding)
    waits = re.findall(rf"`({bin_}/issue-wait-decision [^`]*)`", finding)
    assert len(logs) == 1 and waits == [f"{config.CLI_BIN}/issue-wait-decision <N>"], (logs, waits)
    assert finding.index(logs[0]) < finding.index(waits[0]), "결정을 남긴 뒤에 표식을 단다"
    argv = [{"<N>": "883"}.get(a, a) for a in shlex.split(logs[0])[1:]]
    assert len(argv) == 2 and argv[0].isdecimal() and argv[1].strip(), argv    # `bin/issue-log` main 의 인자 검사
    d = tracker.parse_decision(argv[1])
    # 보기마다 결과를 ` — ` 뒤에 단다(이슈 #1498) — 머리는 종전 셋 그대로고, 관제소의 결정 글 검사를 통과한다
    heads = [o.split(" — ")[0] for o in d["options"]]
    assert (d["title"], heads) == ("새 하위 이슈 안k 승인", ["이대로", "고쳐서(무엇을)", "버린다"]), d
    assert decisions.lint_decision(argv[1]) == []
    w = _bin("issue-wait-decision").parse_args(["883" if a == "<N>" else a for a in shlex.split(waits[0])[1:]])
    assert (w.iid, w.off, w.err) == (883, False, "")


def test_role_prompt_names_the_acct_refusal_and_how_to_wake():
    """조각 발사의 계정 여유 거절(이슈 #20259) — 맡기지 않아 깨울 사건이 없으니 지시문이 다시 부를 길을 말해야 한다."""
    import launchgate
    line = _rolling_line(f"  - 「{launchgate.ACCT_HEAD}」 → ")
    assert "「대기」 그대로" in line and "다음 사건이 오면 다시 부른다" in line
    assert "issue-wait-decision <N>" in line and "[결정 필요] 하위 이슈 #M 계정 여유 기다림" in line
    refusal = launchgate.held_line(f"{launchgate.ACCT_HEAD}(a1 주간 95%, 기준 90%)", requeued=False)
    assert refusal.startswith(f"{launchgate.HELD_HEAD} {launchgate.ACCT_HEAD}")


def test_role_prompt_leaves_a_draft_hold_until_the_draft_is_approved_or_dropped():
    """「아직 이슈가 아니다」 거절 줄은 발견 줄이 일부러 건 붙듦과 맞아야 한다(이슈 #883 재리뷰 — 판 3(#1963)부터 「승인
    전」은 자가 승인 전이거나 승인을 묻는 중이다). 종전 줄은 이 거절이 오면 늘
    `안k` 를 `#번호` 로 고치라고 했는데, 발견 줄 뒤로는 이 거절이 조정자가 일부러 대기 조각을 붙든 결과인 때가 많다 — 승인
    전에는 고칠 번호가 없어, 그대로 따르면 조정자가 의존 칸을 비워 대기 조각을 남은 일보다 먼저 띄운다. 그래서 승인 전이면
    그대로 두고, 승인돼 이슈가 되면 `#번호` 로 고치고, 버리면 대기 조각의 의존 칸에서 지운 뒤 남은 의존이 다 풀렸으면 그
    자리에서 `coord-launch` 로 띄운다. 버림은 닫힘이나 머지 사건이 아니라 결정의 답으로 와서, 지우기만 하면 사건이 올 때
    띄우는 닫힘·머지 줄이 그 조각에 닿지 않는다. 승인 갈래는 따로 띄우라고 하지 않는다 — `#번호` 가 된 조각이 닫히고
    머지되면 위 닫힘·머지 줄이 대기 조각을 띄운다. 줄이 이겨야 하는 거절 줄의 「고쳐라」는 판정 코드에 그대로 있어야
    한다. 줄 끝의 두 사실은 바로 아래 테스트가 진짜 원장 쓰기와 발사 판정으로 잰다."""
    line = _rolling_line("  - 「아직 이슈가 아니다」 → ")
    assert line.startswith("  - 「아직 이슈가 아니다」 → 그 `안k` 가 아직 자가 승인 전이거나 승인을 묻는 중이면 거절 "
                           "줄이 고치라고 해도 그대로 둔다 — 아래 「발견」 줄대로 대기 하위 이슈를 일부러 붙든 칸이다.")
    assert "승인돼 하위 이슈가 되면 의존 칸의 `안k` 를 `#번호` 로 고친다." in line
    assert ("버리면(사람이 거절했거나 다른 데서 맡기로 했으면) 그 `안k` 를 대기 하위 이슈의 의존 칸에서 지우고, 남은 의존이 "
            "다 풀렸으면 그 하위 이슈를 상한 안에서 `coord-launch` 로 띄운다 — 버림은 닫힘이나 머지 사건이 아니라 결정의 답으로 "
            "와서, 여기서 안 띄우면 그 하위 이슈를 띄울 사건이 따로 오지 않는다.") in line
    assert line.endswith("행만 지우고 의존 칸에 남기면 `issue-ledger` 가 「표에 없다」로 거절하고, 행을 「버림」으로 "
                         "두어도 의존 칸에 남은 `안k` 는 계속 붙든다.")
    assert _gate_says("#번호로 고쳐라"), "launch_gate 의 의존 거절이 더는 고치라고 하지 않는다 — 지시문 줄의 말을 맞춰라"


def test_a_draft_hold_lifts_only_when_the_draft_leaves_the_dependency_column(conn):
    """위 지시문 줄 끝의 두 사실을 진짜 원장 쓰기(`handle_ledger_api` — `issue-ledger` 가 부르는 자리)와 `launch_gate` 로
    잰다. 대기 조각의 의존 칸에 남은 `안k` 는 그 행이 「계획」이든 「버림」이든 「아직 이슈가 아니다」로 붙들고, 행만 지우고
    의존 칸에 남기면 원장 쓰기가 「표에 없다」로 거절한다. 의존 칸에서 지워야 풀린다(행은 「버림」으로 두든 지우든)."""
    cid, (f1,) = _plan(conn, [("하위 이슈1", "—", "opus·high", "대기")])

    def write(dep, draft_state):
        rows = [f"| #{f1} | 하위 이슈1 | {dep} | claude-home:a | opus·high | 대기 |"]
        if draft_state:
            rows.append(f"| 안2 | 남은 일 | — | claude-home:b | opus·high | {draft_state} |")
        return issues.handle_ledger_api(cid, TABLE_HEAD + "\n".join(rows))

    for draft_state in ("계획", "버림"):
        assert write("안2", draft_state)[0] == 200
        ok, why, *_ = coord.launch_gate(conn, f1)
        assert not ok and "아직 이슈가 아니다" in why, (draft_state, why)
    code, text = write("안2", None)
    assert code == 400 and "의존 안2 가 표에 없다" in text, text
    for draft_state in ("버림", None):
        assert write("—", draft_state)[0] == 200
        ok, why, *_ = coord.launch_gate(conn, f1)
        assert ok, (draft_state, why)


def test_role_prompt_says_the_dependency_column_takes_a_draft_row():
    """「원장 형식」의 의존 칸 줄은 같은 표의 계획 행 `안k` 도 받는다고 말한다(이슈 #883 재리뷰). 「굴리기」의 발견·멈춤·
    「아직 이슈가 아니다」 줄은 대기 조각의 의존 칸에 `안k` 를 적어 그 조각을 붙드는데, 형식 줄이 `—` 와 `#a, #b` 만
    말하면 두 절이 어긋나 조정자가 그 칸을 형식 밖으로 읽는다. 줄이 든 `안k` 예를 진짜 파서(`ledger.parse` —
    `issue-ledger` 가 쓰기 전에 거는 검사)에 넣어, 같은 표에 그 행이 있으면 받고 없으면 「표에 없다」로 거절하는지 잰다."""
    line = _prompt_line("원장 형식", "- 의존 칸은 ")
    assert line.startswith("- 의존 칸은 `—` 이거나, 이슈 번호 `#a` 와 같은 표의 계획 행 `안k` 를 쉼표로 이은 것이다"
                           "(`#a, #b`, `#a, 안k`). 표에 없는 `안k` 는 `issue-ledger` 가 거절한다.")
    examples = [s for s in re.findall(r"`([^`]*)`", line) if ", " in s]
    assert examples == ["#a, #b", "#a, 안k"], examples
    dep = examples[1].replace("#a", "#900").replace("안k", "안2")
    row = f"| #902 | 조각 | {dep} | claude-home:a | opus·high | 대기 |"
    rows, errs = ledger.parse(TABLE_HEAD + "\n".join([row, "| 안2 | 남은 일 | — | claude-home:b | opus·high | 계획 |"]))
    assert errs == [] and rows[0].deps == ("#900", "안2"), errs
    _rows, errs = ledger.parse(TABLE_HEAD + row)
    assert [why for _n, why in errs] == ["#902 의 의존 안2 가 표에 없다"], errs
