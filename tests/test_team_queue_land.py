"""팀 콘솔 P5 Task 5 — 팀 큐 상태 기계: 착지·재게이트·착지 예약·보류·정지·확인 불가(이슈 #1161, 하위 설계 4 의
5.4·5.5·7.3·7.4·8.2절).

Task 4 시험(`test_team_queue`)의 세계와 헬퍼를 그대로 쓴다. 결과는 `work.report` 로, 임대 끝은 `work.expire` 로 보내
기록 몫·확인 불가 몫이 팀 모드 콘솔과 같은 길로 돌게 한다. 알림·수리·`wait:push` 재개·세션 발사는 바깥 일이라 부른
기록만 잰다.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import batch  # noqa: E402
import repos  # noqa: E402
import team_queue  # noqa: E402
import tracker  # noqa: E402
import work  # noqa: E402
from test_team_queue import (M1, MANIFEST, ON_MERGE, _executor, _issue, _prepare, _receive,  # noqa: E402,F401
                             _report_gate, _world, c)

M2, M3, M4 = "d" * 40, "e" * 40, "f" * 40
FAR = "2999-01-01T00:00:00"


@pytest.fixture
def ext(monkeypatch):
    """바깥 일(알림·수리·wait:push 재개·세션 발사)을 부른 기록. 연달은 빨강 검사는 진짜를 쓴다."""
    calls = []
    monkeypatch.setattr(team_queue, "_notify",
                        lambda conn, event, sub, **kw: calls.append(("notify", event, sub["id"] if sub else None)))
    monkeypatch.setattr(team_queue, "launch_submission_repair", lambda conn, sid: calls.append(("repair", sid)))
    monkeypatch.setattr(batch, "resume_on_push", lambda **kw: calls.append(("resume", kw["tip"], kw["repo"])))
    return calls


def _carol(c, w, key="r1"):
    uid, eid = _executor(c, "carol")
    repos.bind(c, key, eid, f"/w/{key}")
    repos.store_probe(c, eid, key, {"sha": "1" * 40, "text": MANIFEST})
    return uid, eid


def _prepare_sub(c, w, sid, m=M1):
    """제출 `sid` 의 준비를 내주고 `prepared` 를 보고한다 → 넣어진 게이트 일 번호. 고르기 순서(`next_team_work`)는
    Task 4 시험이 잰다 — 여기서는 제출을 골라 lease 와 같은 세 걸음(넣기·내준 표시·임대)을 한다."""
    payload = team_queue._prepare_payload(tracker.sub_get(c, sid))
    wid = work.enqueue(c, "merge_prepare", payload, executor_id=w["hub"], commit=False)
    team_queue.note_issued(c, "merge_prepare", payload, wid)
    c.commit()
    assert [r["id"] for r in work.lease(c, w["hub"], free=0)] == [wid]
    work.report(c, w["hub"], wid, "done", {"prepared": True, "m_sha": m})
    return tracker.sub_get(c, sid)["work_id"]


def _green(c, w, who, sid, m=M1):
    """제출을 준비·초록까지 → 착지 대기."""
    gid = _prepare_sub(c, w, sid, m)
    _report_gate(c, who[1], gid, "green", sha=m)
    assert tracker.sub_get(c, sid)["gated_at"]


def _land_issue(c, w, sid):
    wid, kind, payload = _issue(c, w["hub"])
    assert (kind, payload["submission"]) == ("merge_land", sid)
    return wid, payload


def _push_back(c, w, who, sid, new_m):
    """착지를 내주고 base 가 움직였다는 결과(`regate`)를 보고한 뒤 새 M 의 게이트 일 번호."""
    wid, _p = _land_issue(c, w, sid)
    work.report(c, w["hub"], wid, "done", {"regate": new_m})
    s = tracker.sub_get(c, sid)
    assert s["m_sha"] == new_m and s["gated_at"] is None
    return s["work_id"]


def _reserve(c, w, who, sid):
    """세 번 밀린 제출 — 착지 예약을 쥐고 새 M 의 게이트가 줄에 있다 → 그 게이트 일 번호."""
    _green(c, w, who, sid, M1)
    for m in (M2, M3):
        _report_gate(c, who[1], _push_back(c, w, who, sid, m), "green", sha=m)
    gid = _push_back(c, w, who, sid, M4)
    s = tracker.sub_get(c, sid)
    assert (s["regate_count"], s["reserved"]) == (2, team_queue.RESERVED)
    return gid


def _issue_with_request(c, sid):
    """제출 `sid` 묶음에 개인 큐 요청 하나(이슈 하나)를 단다 → 이슈 번호."""
    iid = tracker.create(c, "머지된 일", size="S")
    now = tracker._now()
    rid = c.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,created,updated)"
                    " VALUES(?,?,?,?,?,?,?,?)", (iid, "r1", "i1-x", "develop", "ok", "merged", now, now)).lastrowid
    tracker.sub_set(c, sid, requests=[rid])
    return iid, rid


def _logs(c, iid):
    return [r["text"] for r in tracker.logs(c, iid)]


# ── 착지 ───────────────────────────────────────────────────────────────────────

def test_landed_sets_request_submission_and_logs_push(c, ext):
    w = _world(c)
    sid = _receive(c, w["a"])
    iid, rid = _issue_with_request(c, sid)
    _green(c, w, w["a"], sid)
    wid, _p = _land_issue(c, w, sid)
    work.report(c, w["hub"], wid, "done", {"landed": M1})
    s = tracker.sub_get(c, sid)
    assert (s["state"], s["landed_sha"], s["work_id"]) == ("landed", M1, wid)
    assert c.execute("SELECT submission FROM merge_request WHERE id=?", (rid,)).fetchone()[0] == sid
    assert f"[push] 제출 #{sid} 로 origin/develop 에 올라감({M1})" in _logs(c, iid)
    assert ("notify", "landed", sid) in ext


def test_landed_resumes_wait_push(c, ext):
    w = _world(c)
    sid = _receive(c, w["a"])
    _green(c, w, w["a"], sid)
    wid, _p = _land_issue(c, w, sid)
    work.report(c, w["hub"], wid, "done", {"landed": M1})
    assert ("resume", M1, "r1") in ext


def test_landed_enqueues_submit_after(c, ext):
    w = _world(c)
    sid = _receive(c, w["a"])
    _green(c, w, w["a"], sid)
    wid, _p = _land_issue(c, w, sid)
    work.report(c, w["hub"], wid, "done", {"landed": M1})
    rows = [dict(r) for r in c.execute("SELECT * FROM work WHERE kind='submit_after'")]
    assert len(rows) == 1 and rows[0]["executor_id"] == w["a"][1] and rows[0]["state"] == "queued"
    assert json.loads(rows[0]["payload"]) == {"submission": sid, "repo": "r1", "base": "develop",
                                              "head_sha": "a" * 40, "landed_sha": M1}


def test_landed_is_picked_by_merge_after(c, ext):
    """T4b — 착지한 제출의 `work_id` 는 그 `merge_land` 일로 남아 `merge_after` 가 고른다."""
    w = _world(c, text=MANIFEST + ON_MERGE)
    sid = _receive(c, w["a"])
    _green(c, w, w["a"], sid)
    wid, _p = _land_issue(c, w, sid)
    work.report(c, w["hub"], wid, "done", {"landed": M1})
    assert team_queue.next_team_work(c, w["hub"]) == ("merge_after", {"repo": "r1", "base": "develop",
                                                                      "landed": [sid], "tasks": []})


def test_land_not_done_goes_back_to_wait(c, ext):
    w = _world(c)
    sid = _receive(c, w["a"])
    _green(c, w, w["a"], sid)
    wid, _p = _land_issue(c, w, sid)
    work.report(c, w["hub"], wid, "done", {"not_done": "팀 락을 못 잡았다"})
    s = tracker.sub_get(c, sid)
    assert (s["state"], s["work_id"], s["regate_count"]) == ("running", None, 0)
    assert team_queue.next_team_work(c, w["hub"])[0] == "merge_land"


def test_land_conflict_fails_releases_reservation_and_repairs(c, ext):
    w = _world(c)
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    _report_gate(c, w["a"][1], _reserve(c, w, w["a"], sa), "green", sha=M4)
    _green(c, w, w["b"], sb)
    wid, _p = _land_issue(c, w, sa)
    work.report(c, w["hub"], wid, "done", {"conflict": ["a.py"]})
    s = tracker.sub_get(c, sa)
    assert (s["state"], s["reserved"]) == ("failed", 0) and "a.py" in s["detail"]
    assert ("notify", "failed_conflict", sa) in ext and ("repair", sa) in ext
    assert team_queue.next_team_work(c, w["hub"])[1]["submission"] == sb


def test_land_push_auth_fails_and_notifies_admin(c, ext):
    w = _world(c)
    sid = _receive(c, w["a"])
    _green(c, w, w["a"], sid)
    wid, _p = _land_issue(c, w, sid)
    work.report(c, w["hub"], wid, "failed", {"class": "push-auth", "error": "403"})
    assert tracker.sub_get(c, sid)["state"] == "failed"
    assert ("notify", "push_auth", sid) in ext


# ── 재게이트와 착지 예약 ───────────────────────────────────────────────────────────

def test_regate_increments_count(c, ext):
    w = _world(c)
    sid = _receive(c, w["a"])
    _green(c, w, w["a"], sid)
    gid = _push_back(c, w, w["a"], sid, M2)
    s = tracker.sub_get(c, sid)
    assert (s["regate_count"], s["reserved"], s["state"]) == (1, 0, "running")
    g = dict(c.execute("SELECT * FROM work WHERE id=?", (gid,)).fetchone())
    assert g["kind"] == "gate" and g["executor_id"] == w["a"][1]
    assert json.loads(g["payload"])["m_sha"] == M2
    assert ("notify", "regate", sid) in ext


def test_third_push_back_reserves(c, ext):
    w = _world(c)
    sid = _receive(c, w["a"])
    gid = _reserve(c, w, w["a"], sid)
    assert ("notify", "reserved", sid) in ext
    _report_gate(c, w["a"][1], gid, "green", sha=M4)
    _wid, payload = _land_issue(c, w, sid)
    assert (payload["reserved"], payload["regate_count"], payload["m_sha"]) == (True, 2, M4)


def test_reserved_push_back_keeps_reservation(c, ext):
    """예약 동안 팀 콘솔 밖 push 로 또 밀리면 예약을 쥔 채 한 번 더 재게이트(5.5)."""
    w = _world(c)
    sid = _receive(c, w["a"])
    _report_gate(c, w["a"][1], _reserve(c, w, w["a"], sid), "green", sha=M4)
    _push_back(c, w, w["a"], sid, "9" * 40)
    s = tracker.sub_get(c, sid)
    assert (s["reserved"], s["regate_count"]) == (team_queue.RESERVED, 2)


def test_reservation_blocks_other_lands_not_gates(c, ext):
    w = _world(c)
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    _green(c, w, w["b"], sb)
    _reserve(c, w, w["a"], sa)                       # a 의 새 게이트는 아직 돈다
    sc = _receive(c, _carol(c, w))
    # 예약된 a 가 초록 전이라 b 의 착지는 안 나가고, c 의 준비는 나간다.
    kind, payload = team_queue.next_team_work(c, w["hub"])
    assert (kind, payload["submission"]) == ("merge_prepare", sc)
    gc = _prepare_sub(c, w, sc, M2)
    assert dict(c.execute("SELECT state FROM work WHERE id=?", (gc,)).fetchone())["state"] == "queued"
    assert team_queue.next_team_work(c, w["hub"]) is None


def test_one_reservation_per_repo(c, ext):
    w = _world(c)
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    _green(c, w, w["b"], sb)
    tracker.sub_set(c, sb, regate_count=2)
    ga = _prepare_sub(c, w, sa)                       # 팀 락은 하나씩 — a 의 준비는 b 의 착지 앞에(Task 6)
    wid_b, _p = _land_issue(c, w, sb)                 # b 의 착지가 나간 사이 a 가 초록·예약을 쥐었다
    _report_gate(c, w["a"][1], ga, "green")
    tracker.sub_set(c, sa, reserved=team_queue.RESERVED)
    work.report(c, w["hub"], wid_b, "done", {"regate": M3})
    assert tracker.sub_get(c, sb)["reserved"] == team_queue.RESERVE_WAIT
    assert [s["id"] for s in tracker.sub_list(c, states=["running"]) if s["reserved"] == team_queue.RESERVED] == [sa]
    gb = tracker.sub_get(c, sb)["work_id"]
    assert [r["id"] for r in work.lease(c, w["b"][1], free=0, gate_free=1)] == [gb]      # b 의 게이트가 돈다
    wid_a, _p = _land_issue(c, w, sa)
    work.report(c, w["hub"], wid_a, "done", {"landed": M1})
    assert tracker.sub_get(c, sb)["reserved"] == team_queue.RESERVED
    assert ("notify", "reserved", sb) in ext


def _wait_line(c, w):
    """a 가 예약을 쥐고 초록, b 는 예약 줄(새 M 의 게이트가 줄에 있다), c 는 초록 착지 대기 → (sa, sb, sc)."""
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    _green(c, w, w["b"], sb)
    tracker.sub_set(c, sb, regate_count=2)
    ga = _prepare_sub(c, w, sa)                       # 팀 락은 하나씩 — a 의 준비는 b 의 착지 앞에(Task 6)
    wid_b, _p = _land_issue(c, w, sb)
    _report_gate(c, w["a"][1], ga, "green")
    tracker.sub_set(c, sa, reserved=team_queue.RESERVED)
    work.report(c, w["hub"], wid_b, "done", {"regate": M3})
    assert tracker.sub_get(c, sb)["reserved"] == team_queue.RESERVE_WAIT
    carol = _carol(c, w)
    sc = _receive(c, carol)
    _green(c, w, carol, sc)
    return sa, sb, sc


def test_wait_line_with_unleased_gate_not_promoted(c, ext):
    """예약 줄 제출의 게이트가 아직 아무 실행기에도 안 나갔으면(꺼진 PC) 예약을 넘겨받지 않는다 — 다른 착지가 돈다."""
    w = _world(c)
    sa, sb, sc = _wait_line(c, w)
    wid_a, _p = _land_issue(c, w, sa)
    work.report(c, w["hub"], wid_a, "done", {"landed": M1})
    assert tracker.sub_get(c, sb)["reserved"] == team_queue.RESERVE_WAIT
    assert ("notify", "reserved", sb) not in ext
    kind, payload = team_queue.next_team_work(c, w["hub"])
    assert (kind, payload["submission"]) == ("merge_land", sc)


def test_wait_line_gate_uncertain_drops_place_and_lands_others(c, ext):
    """예약 줄 제출의 게이트가 확인 불가가 되면 줄 자리도 놓는다. 자동 재시도 게이트가 꺼진 PC 의 줄에 남아도 예약을
    넘겨받지 않고, 앞 예약이 착지한 뒤 초록인 다른 제출의 착지가 나간다(5.5, Y18)."""
    w = _world(c)
    sa, sb, sc = _wait_line(c, w)
    gb = tracker.sub_get(c, sb)["work_id"]
    assert [r["id"] for r in work.lease(c, w["b"][1], free=0, gate_free=1)] == [gb]
    work.expire(c, executor_id=w["b"][1], now=FAR)
    s = tracker.sub_get(c, sb)
    assert s["reserved"] == 0 and s["work_id"] != gb                      # 자동 재시도는 줄에 있다(안 나감)
    wid_a, _p = _land_issue(c, w, sa)
    work.report(c, w["hub"], wid_a, "done", {"landed": M1})
    assert tracker.sub_get(c, sb)["reserved"] == 0
    kind, payload = team_queue.next_team_work(c, w["hub"])
    assert (kind, payload["submission"]) == ("merge_land", sc)


def test_reservation_released_on_gate_uncertain(c, ext):
    w = _world(c)
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    _green(c, w, w["b"], sb)
    gid = _reserve(c, w, w["a"], sa)
    assert [r["id"] for r in work.lease(c, w["a"][1], free=0, gate_free=1)] == [gid]
    work.expire(c, executor_id=w["a"][1], now=FAR)
    assert tracker.sub_get(c, sa)["reserved"] == 0
    assert team_queue.next_team_work(c, w["hub"])[1]["submission"] == sb


def test_gate_red_releases_reservation(c, ext):
    w = _world(c)
    sa = _receive(c, w["a"])
    _report_gate(c, w["a"][1], _reserve(c, w, w["a"], sa), "red", sha=M4)
    s = tracker.sub_get(c, sa)
    assert (s["state"], s["reserved"]) == ("failed", 0)


# ── 보류 ─────────────────────────────────────────────────────────────────────

def test_hold_releases_reservation(c, ext):
    w = _world(c)
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    _green(c, w, w["b"], sb)
    _report_gate(c, w["a"][1], _reserve(c, w, w["a"], sa), "green", sha=M4)
    assert team_queue.hold(c, sa, 1)
    s = tracker.sub_get(c, sa)
    assert (s["held_by"], s["reserved"]) == (1, 0) and s["hold_at"]
    assert team_queue.next_team_work(c, w["hub"])[1]["submission"] == sb


def test_unhold_goes_to_end(c, ext):
    w = _world(c)
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    _green(c, w, w["a"], sa)
    _green(c, w, w["b"], sb)
    tracker.sub_set(c, sa, gated_at="2026-01-01T00:00:01")
    tracker.sub_set(c, sb, gated_at="2026-01-01T00:00:02")
    assert team_queue.hold(c, sa, 1)
    assert not team_queue.hold(c, sa, 1)                      # 이미 보류
    assert team_queue.next_team_work(c, w["hub"])[1]["submission"] == sb
    assert team_queue.unhold(c, sa)
    s = tracker.sub_get(c, sa)
    assert s["held_by"] is None and s["hold_at"] is None and s["gated_at"] > "2026-01-01T00:00:02"
    assert s["regate_count"] == 0
    assert team_queue.next_team_work(c, w["hub"])[1]["submission"] == sb


# ── 연달은 빨강과 정지 ─────────────────────────────────────────────────────────

def _red(c, w, who, sid, m=M1):
    _report_gate(c, who[1], _prepare_sub(c, w, sid, m), "red", sha=m)


def test_two_consecutive_reds_halt_team_queue(c, ext):
    w = _world(c)
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    _red(c, w, w["a"], sa)
    assert not team_queue._halted(c, "r1")
    _red(c, w, w["b"], sb)
    assert tracker.setting_get(c, "team_merge.halted.r1") == "1"
    assert ("notify", "team_halted", sb) in ext
    sc = _receive(c, w["a"])
    assert sc and team_queue.next_team_work(c, w["hub"]) is None


def test_red_then_green_then_red_no_halt(c, ext):
    w = _world(c)
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    sc = _receive(c, _carol(c, w))
    _red(c, w, w["a"], sa)
    _green(c, w, w["b"], sb)
    _red(c, w, (None, tracker.sub_get(c, sc)["executor"]), sc)
    assert not team_queue._halted(c, "r1")
    assert ("notify", "team_halted", sc) not in ext


def test_halt_unhalt_by_admin_resets_red_streak(c, ext):
    w = _world(c)
    assert team_queue.halt(c, "r1", 1) and not team_queue.halt(c, "r1", 1)
    sa = _receive(c, w["a"])
    assert team_queue.next_team_work(c, w["hub"]) is None
    assert team_queue.unhalt(c, "r1", 1)
    _red(c, w, w["a"], sa)
    assert team_queue.unhalt(c, "r1", 1) is False             # 정지가 아니다
    sb = _receive(c, w["b"])
    _red(c, w, w["b"], sb)
    assert team_queue._halted(c, "r1")                        # 풀린 뒤의 빨강 둘
    team_queue.unhalt(c, "r1", 1)
    sc = _receive(c, w["a"])
    _red(c, w, w["a"], sc)
    assert not team_queue._halted(c, "r1")                    # 해제 전 빨강은 세지 않는다


# ── 확인 불가 ──────────────────────────────────────────────────────────────────

def test_land_uncertain_blocks_merge_executor(c, ext):
    w = _world(c)
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    _green(c, w, w["a"], sa)
    wid, _p = _land_issue(c, w, sa)
    work.expire(c, executor_id=w["hub"], now=FAR)
    s = tracker.sub_get(c, sa)
    assert s["uncertain"] and s["state"] == "running" and s["work_id"] == wid
    assert ("notify", "land_uncertain", sa) in ext and ("notify", "team_halted", sa) not in ext   # 정지가 아니다
    assert not team_queue._halted(c, "r1")
    assert team_queue.NOTIFY_EVENTS["land_uncertain"][3].startswith("착지 확인 불가")
    assert team_queue.next_team_work(c, w["hub"]) is None     # b 의 준비도 안 나간다
    # 실행기가 돌아와 잰 결과(Y14)를 보고하면 착지로 고치고 다시 돈다.
    work.report(c, w["hub"], wid, "done", {"landed": M1})
    s = tracker.sub_get(c, sa)
    assert (s["state"], s["uncertain"], s["work_id"]) == ("landed", None, wid)
    assert team_queue.next_team_work(c, w["hub"])[1]["submission"] == sb


def test_land_uncertain_measured_failed(c, ext):
    w = _world(c)
    sa = _receive(c, w["a"])
    _green(c, w, w["a"], sa)
    wid, _p = _land_issue(c, w, sa)
    work.report(c, w["hub"], wid, "uncertain", {})              # 재기 때 장부의 「시작」만
    assert tracker.sub_get(c, sa)["uncertain"]
    work.report(c, w["hub"], wid, "failed", {"error": "머지 실행기가 착지 도중 멈췄다"})
    s = tracker.sub_get(c, sa)
    assert (s["state"], s["uncertain"]) == ("failed", None)


def test_clear_uncertain_fails_submission_then_late_landed(c, ext):
    w = _world(c, text=MANIFEST + ON_MERGE)
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    iid, _rid = _issue_with_request(c, sa)
    _green(c, w, w["a"], sa)
    wid, _p = _land_issue(c, w, sa)
    work.expire(c, executor_id=w["hub"], now=FAR)
    assert team_queue.clear_uncertain(c, wid, 1)
    assert not team_queue.clear_uncertain(c, wid, 1)
    assert c.execute("SELECT state FROM work WHERE id=?", (wid,)).fetchone()[0] == "cancelled"
    s = tracker.sub_get(c, sa)
    assert (s["state"], s["uncertain"], s["work_id"]) == ("failed", None, wid)
    assert team_queue.next_team_work(c, w["hub"])[1]["submission"] == sb     # 큐가 다시 돈다
    # 실행기가 나중에 실제로 push 했다고 보고한다.
    work.report(c, w["hub"], wid, "done", {"landed": M1})
    s = tracker.sub_get(c, sa)
    assert (s["state"], s["landed_sha"], s["work_id"]) == ("landed", M1, wid)
    assert any(t.startswith(f"[착지(늦은 확인)] 제출 #{sa}") for t in _logs(c, iid))
    assert ("resume", M1, "r1") in ext
    # T4b — 늦은 착지도 merge_after 가 고른다(준비할 b 가 먼저라 b 를 치운다).
    team_queue.cancel(c, sb, 1)
    assert team_queue.next_team_work(c, w["hub"]) == ("merge_after", {"repo": "r1", "base": "develop",
                                                                      "landed": [sa], "tasks": []})


def test_gate_uncertain_auto_retries_once(c, ext):
    w = _world(c)
    sid = _receive(c, w["a"])
    g1 = _prepare(c, w, sid)
    assert [r["id"] for r in work.lease(c, w["a"][1], free=0, gate_free=1)] == [g1]
    work.expire(c, executor_id=w["a"][1], now=FAR)
    g2 = tracker.sub_get(c, sid)["work_id"]
    assert g2 != g1
    assert json.loads(c.execute("SELECT payload FROM work WHERE id=?", (g2,)).fetchone()[0])["m_sha"] == M1
    assert ("notify", "gate_uncertain_twice", sid) not in ext
    assert [r["id"] for r in work.lease(c, w["a"][1], free=0, gate_free=1)] == [g2]
    work.report(c, w["a"][1], g2, "uncertain", {})              # 두 번째 — report 길로도 닿는다
    s = tracker.sub_get(c, sid)
    assert s["work_id"] == g2 and s["state"] == "running"
    assert c.execute("SELECT COUNT(*) FROM work WHERE kind='gate' AND state='queued'").fetchone()[0] == 0
    assert ("notify", "gate_uncertain_twice", sid) in ext
    # 사람이 다시 누른다 — 같은 M 으로 새 게이트.
    assert team_queue.clear_uncertain(c, g2, 1)
    g3 = tracker.sub_get(c, sid)["work_id"]
    assert g3 not in (g1, g2)
    # 옛 일의 결과가 늦게 와도 같은 M 의 먼저 닿은 결과 하나만 쓴다.
    work.report(c, w["a"][1], g1, "done", {"verdict": "green", "sha": M1,
                                           "tail": "판정 : 초록\n레인 : 다 돎\n", "secs": 1, "where": "local"})
    assert tracker.sub_get(c, sid)["gated_at"]


def test_prepare_uncertain_goes_back_before_prepare(c, ext):
    w = _world(c)
    sid = _receive(c, w["a"])
    wid, kind, _p = _issue(c, w["hub"])
    assert kind == "merge_prepare"
    work.expire(c, executor_id=w["hub"], now=FAR)
    assert tracker.sub_get(c, sid)["work_id"] is None
    assert team_queue.next_team_work(c, w["hub"])[1]["submission"] == sid


def test_uncertain_hook_registered_for_team_kinds_only(c):
    """확인 불가 몫은 팀 일 셋에만 붙는다 — 개인 큐의 `merge_local`(merge_worker 의 `work.expire`)에는 안 붙는다.
    개인 모드에서 등록 자체가 없다는 것(기록 몫·확인 불가 몫 모두)은 `test_team_queue.py` 의
    `test_team_queue_not_registered_in_personal_mode` 가 새 개인 모드 프로세스로 잰다."""
    assert work._UNCERTAIN["gate"] is team_queue.on_uncertain
    assert "merge_local" not in work._UNCERTAIN


# ── 승인·취소 ────────────────────────────────────────────────────────────────

def test_approve_moves_waiting_to_approved(c, ext):
    w = _world(c)
    tracker.setting_set(c, "team_merge.auto", "0")
    sid = _receive(c, w["a"])
    assert tracker.sub_get(c, sid)["state"] == "waiting"
    assert team_queue.approve(c, sid, 1)
    assert tracker.sub_get(c, sid)["state"] == "approved"
    assert not team_queue.approve(c, sid, 1)


def test_cancel_releases_reservation_and_refuses_during_land(c, ext):
    w = _world(c)
    sa, sb = _receive(c, w["a"]), _receive(c, w["b"])
    _green(c, w, w["b"], sb)
    gid = _reserve(c, w, w["a"], sa)
    assert team_queue.cancel(c, sa, 1)
    assert c.execute("SELECT state FROM work WHERE id=?", (gid,)).fetchone()[0] == "cancelled"
    s = tracker.sub_get(c, sa)
    assert (s["state"], s["reserved"]) == ("canceled", 0)
    assert not team_queue.cancel(c, sa, 1)
    _wid, _p = _land_issue(c, w, sb)
    with pytest.raises(team_queue.Conflict):
        team_queue.cancel(c, sb, 1)
    assert tracker.sub_get(c, sb)["state"] == "running"


# ── 머지 뒤 ──────────────────────────────────────────────────────────────────

def test_record_after_launches_session_tasks_and_logs_failures(c, ext, monkeypatch):
    w = _world(c, text=MANIFEST + ON_MERGE)
    sid = _receive(c, w["a"])
    iid, _rid = _issue_with_request(c, sid)
    _green(c, w, w["a"], sid)
    wid, _p = _land_issue(c, w, sid)
    work.report(c, w["hub"], wid, "done", {"landed": M1})
    now = tracker._now()
    for key in ("deploy", "slot"):
        c.execute("INSERT INTO batch_job(key,name,repo_key,trigger,enabled,created,updated) VALUES(?,?,?,?,?,?,?)",
                  (f"repo.r1.{key}", key, "r1", "merge", 1, now, now))
    c.commit()
    launched = []
    monkeypatch.setattr(batch, "_launch", lambda job, sched, prefix=None, **kw:
                        (launched.append((job["key"], prefix)) or (False, "발사 실패", False)))
    awid, kind, payload = _issue(c, w["hub"])
    assert kind == "merge_after"
    work.report(c, w["hub"], awid, "done", {"ran": [{"key": "deploy", "ok": True, "detail": "ok"}],
                                            "launch": ["slot"]})
    assert [k for k, _ in launched] == ["repo.r1.slot"] and f"#{sid}" in launched[0][1]
    assert any(t.startswith("[머지 훅 실패] slot") for t in _logs(c, iid))
    assert ("notify", "after_failed", sid) in ext
    assert tracker.sub_get(c, sid)["state"] == "landed"                         # 큐·착지는 그대로


def test_record_after_failure_keeps_output_tail(c, ext):
    """실행기가 돌린 작업의 긴 실패 출력도 이력 칸과 이슈 로그에 꼬리(실패 이유)가 남는다(이슈 #2379)."""
    w = _world(c, text=MANIFEST + ON_MERGE)
    sid = _receive(c, w["a"])
    iid, _rid = _issue_with_request(c, sid)
    _green(c, w, w["a"], sid)
    wid, _p = _land_issue(c, w, sid)
    work.report(c, w["hub"], wid, "done", {"landed": M1})
    now = tracker._now()
    c.execute("INSERT INTO batch_job(key,name,repo_key,trigger,enabled,created,updated) VALUES(?,?,?,?,?,?,?)",
              ("repo.r1.deploy", "deploy", "r1", "merge", 1, now, now))
    c.commit()
    detail = "종료 1 — " + "\n".join([f"진행 줄 {i} " + "가" * 70 for i in range(6)] + ["판정 · 빨강 — 이유: 끝 줄"])
    awid, kind, _payload = _issue(c, w["hub"])
    assert kind == "merge_after"
    work.report(c, w["hub"], awid, "done", {"ran": [{"key": "deploy", "ok": False, "detail": detail}], "launch": []})
    (line,) = [t for t in _logs(c, iid) if t.startswith("[머지 훅 실패]")]
    assert len(line) <= 300 and line.endswith("이유: 끝 줄"), line
    (run,) = c.execute("SELECT detail FROM batch_run r JOIN batch_job j ON j.id = r.job_id "
                       "WHERE j.key = 'repo.r1.deploy'").fetchall()
    assert len(run["detail"]) <= 300 and run["detail"].endswith("이유: 끝 줄")
