"""조정자 세대 교체(이슈 #841 spec 9.4) — `coord.handover`·`POST /api/coord/handover`·`bin/coord-handover`,
그리고 조정자 세대의 handoff-relay 거절과 현재 조정자의 이어가기(issue-followup) 거절."""
import datetime as dt
import http.server
import json
import os
import runpy
import sqlite3
import sys
import threading
import urllib.error
import urllib.request

import pytest

import console
import coord
import issues
import sessguard
import tracker
from helpers import LiveConsole, write_session

WATCHDOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(WATCHDOG, "bin", "coord-handover")
SID_C = "cccccccc-1111-4222-8333-944455556666"
RELAY_REFUSED = "refused: 이슈 조정자는 coord-handover 로 넘긴다 — handoff-relay 는 쓰지 않는다"


@pytest.fixture
def gen1(conn):
    """열린 조정 이슈 둘(A·B)과 칸의 1세대 조정자 cccccccc — A 에 opus·high 로 떴다. `run` 은 2세대
    dddddddd 를 띄운 것처럼 답하고 받은 인자를 `runs` 에 모은다."""
    a = tracker.create(conn, "큰 일 A", size="L", tags="조정")
    b = tracker.create(conn, "큰 일 B", size="L", tags="조정")
    tracker.coord_slot_set(conn, "", "cccccccc", 1)
    tracker.add_session(conn, a, "coord1", "", "cccccccc", model="opus", effort="high")
    runs = []

    def run(prompt, seq, **kw):
        runs.append((prompt, seq, kw))
        return "coord2", 0, "backgrounded · dddddddd · x"
    return a, b, runs, run


def _at(conn, table, rid, column, value):
    """시각 칸 하나를 정해 둔다 — 원장 신선도는 초 단위 시각 비교라 테스트가 시각을 고른다."""
    conn.execute(f"UPDATE {table} SET {column}=? WHERE id=?", (value, rid))
    conn.commit()


# ── coord.handover ───────────────────────────────────────────────────────

def test_handover_launches_the_next_generation_and_leases_every_coord_issue(conn, gen1):
    a, b, runs, run = gen1
    code, text = coord.handover(conn, "cccccccc", run=run)
    assert code == 200 and "cccccccc → dddddddd" in text
    assert text == "handover · cccccccc → dddddddd (2세대)"
    prompt, seq, kw = runs[0]
    assert prompt.startswith(coord.HANDOVER_LEAD) and seq == "coord2"
    assert coord.HANDOVER_LEAD == "교체는 앞 세대가 이미 했다 — 다시 하지 마라."
    assert (kw["model"], kw["effort"]) == ("opus", "high")       # 물려받는다
    assert kw["skip_perms"] is True and kw["display"] == "2세대 이슈 조정 세션"
    slot = tracker.coord_slot(conn)
    assert (slot["bg_id"], slot["gen"]) == ("dddddddd", 2)
    assert {(L["issue_id"], L["kind"], L["old_bg"], L["new_bg"]) for L in tracker.leases_open(conn)} \
        == {(a, "coord", "cccccccc", "dddddddd"), (b, "coord", "cccccccc", "dddddddd")}


def test_the_new_generation_is_bound_to_every_open_coord_issue(conn, gen1):
    """4단계 — 칸만 바뀌는 게 아니라 새 세대가 열린 조정 이슈 전부에 붙고, 이슈마다 잠금 로그가 남는다.
    발사 로그는 누가 누구에게 넘겼는지 말한다."""
    a, b, runs, run = gen1
    coord.handover(conn, "cccccccc", run=run)
    for iid in (a, b):
        assert "dddddddd" in {s["bg_id"] for s in tracker.sessions_for(conn, iid)}
        assert any("[인계 잠금] coord — cccccccc → dddddddd" in r["text"]
                   for r in tracker.logs(conn, iid))
    assert any("2세대 이슈 조정 세션 dddddddd 발사" in r["text"] and "1세대 cccccccc 가 넘김" in r["text"]
               for r in tracker.logs(conn, a))


def test_arguments_override_the_inherited_options(conn, gen1):
    a, b, runs, run = gen1
    coord.handover(conn, "", model="sonnet", effort="max", run=run)
    assert (runs[0][2]["model"], runs[0][2]["effort"]) == ("sonnet", "max")


def _launched_with(conn, bg, model, effort):
    """그 세션의 발사 행 옵션을 바꾼다 — 물려받기를 설정 기본값(`launch.model` opus·effort 지정 안 함)과
    갈리게 잴 때 쓴다. 기본값과 같은 opus 로는 물려받기가 빠져도 초록이다."""
    conn.execute("UPDATE issue_session SET model=?, effort=? WHERE bg_id=? AND origin='launch'",
                 (model, effort, bg))
    conn.commit()


def test_the_inherited_options_are_not_the_settings_defaults(conn, gen1):
    a, b, runs, run = gen1
    _launched_with(conn, "cccccccc", "fable", "xhigh")
    coord.handover(conn, "cccccccc", run=run)
    assert (runs[0][2]["model"], runs[0][2]["effort"]) == ("fable", "xhigh")


def test_an_argument_outside_the_allowed_values_falls_back_to_the_inherited_one(conn, gen1):
    a, b, runs, run = gen1
    _launched_with(conn, "cccccccc", "fable", "xhigh")
    coord.handover(conn, "", model="gpt", effort="기본", run=run)
    assert (runs[0][2]["model"], runs[0][2]["effort"]) == ("fable", "xhigh")


def test_a_stale_ledger_refuses(conn, gen1):
    a, b, runs, run = gen1
    tracker.add_log(conn, a, "[계획 원장] 갱신 — 하위 이슈 1개(대기 1)")
    fid = tracker.create(conn, "하위 이슈", size="S", parent_id=a)
    eid = tracker.coord_event_add(conn, a, fid, "close", "x")
    conn.execute("UPDATE coord_event SET delivered_at='2999-01-01T00:00:00' WHERE id=?", (eid,))
    conn.commit()
    code, text = coord.handover(conn, "cccccccc", run=run)
    assert code == 409 and f"원장부터 갱신하라(#{a})" in text and runs == []


def test_the_ledger_must_be_strictly_newer_than_the_last_delivered_event_of_every_issue(conn, gen1):
    """2단계의 경계 — 이슈마다 따로 본다(둘째 이슈도 잰다). 전달된 사건이 있는데 원장 로그가 없으면 낡았고,
    같은 초도 낡았다(받은 사건보다 「새것」이어야 한다 — 초 단위 시각이 같으면 원장이 그 사건 전에 쓰였을 수
    있다). 1초라도 새것이면 통과다. 거절은 아무것도 안 바꾼다."""
    a, b, runs, run = gen1
    fid = tracker.create(conn, "하위 이슈", size="S", parent_id=b)
    eid = tracker.coord_event_add(conn, b, fid, "merge", "x")
    _at(conn, "coord_event", eid, "delivered_at", "2026-10-01T10:00:00")
    code, text = coord.handover(conn, "cccccccc", run=run)
    assert code == 409 and f"원장부터 갱신하라(#{b})" in text           # 원장 로그가 아예 없다
    lid = tracker.add_log(conn, b, "[계획 원장] 갱신 — 하위 이슈 1개(머지 1)")
    _at(conn, "issue_log", lid, "at", "2026-10-01T10:00:00")              # 같은 초
    assert coord.handover(conn, "cccccccc", run=run)[0] == 409
    _at(conn, "issue_log", lid, "at", "2026-10-01T09:59:59")              # 1초 낡음
    assert coord.handover(conn, "cccccccc", run=run)[0] == 409
    assert runs == [] and tracker.coord_slot(conn)["bg_id"] == "cccccccc"
    assert tracker.leases_open(conn) == []
    _at(conn, "issue_log", lid, "at", "2026-10-01T10:00:01")              # 1초 새것
    assert coord.handover(conn, "cccccccc", run=run)[0] == 200


def test_an_undelivered_event_does_not_make_the_ledger_stale(conn, gen1):
    """아직 안 보낸 사건은 원장과 견주지 않는다 — 새 세대 발사문이 싣고 보낸 것으로 찍는다."""
    a, b, runs, run = gen1
    fid = tracker.create(conn, "하위 이슈", size="S", parent_id=a)
    eid = tracker.coord_event_add(conn, a, fid, "close", "완료 — 다 했다")
    code, _ = coord.handover(conn, "cccccccc", run=run)
    assert code == 200
    assert f"하위 이슈 #{fid} 닫힘: 완료 — 다 했다" in runs[0][0]
    assert tracker.coord_events_pending(conn) == []
    delivered = conn.execute("SELECT delivered_at FROM coord_event WHERE id=?", (eid,)).fetchone()[0]
    assert delivered and delivered == tracker.coord_last_delivered(conn, a)


def test_no_second_handover_while_a_coord_lease_is_open(conn, gen1):
    a, b, runs, run = gen1
    coord.handover(conn, "cccccccc", run=run)
    code, text = coord.handover(conn, "dddddddd", run=run)
    assert code == 409 and "교체 직후" in text and len(runs) == 1


def test_only_a_coord_lease_blocks_the_next_handover(conn, gen1):
    """1단계는 `coord` 잠금만 본다(spec 9.4) — 다른 종류의 잠금은 교체 직후의 표지가 아니다. 그 잠금이
    닫히면 다음 교체가 다시 된다."""
    a, b, runs, run = gen1
    tracker.lease_add(conn, b, "relay", "eeeeeeee", "ffffffff")
    assert coord.handover(conn, "cccccccc", run=run)[0] == 200
    coord_lease = next(L for L in tracker.leases_open(conn, b) if L["kind"] == "coord")
    for L in tracker.leases_open(conn):
        if L["kind"] == "coord" and L["issue_id"] == a:
            tracker.lease_mark(conn, L["id"], "closed_at")
    code, text = coord.handover(conn, "dddddddd", run=run)
    assert code == 409 and f"#{b}" in text                           # B 의 coord 잠금이 아직 열려 있다
    tracker.lease_mark(conn, coord_lease["id"], "closed_at")
    assert coord.handover(conn, "dddddddd", run=run)[0] == 200
    assert len(runs) == 2 and tracker.coord_slot(conn)["gen"] == 3


def test_launch_failure_keeps_the_old_generation(conn, gen1):
    a, b, runs, run = gen1
    code, text = coord.handover(conn, "cccccccc", run=lambda *a, **k: ("x", 1, "boom"))
    assert code == 502 and tracker.coord_slot(conn)["bg_id"] == "cccccccc"
    assert tracker.leases_open(conn) == []
    assert "칸은 그대로다(cccccccc)" in text and "boom" in text


def test_a_lease_write_failure_after_the_launch_is_not_an_error(conn, gen1, monkeypatch):
    """새 세대가 이미 떴으면 잠금 기록이 실패해도 교체는 일어났다 — 오류로 답하면 부른 쪽이 안 됐다고 읽고
    다시 불러 세대가 하나 더 뜬다(잠금이 없으니 1단계도 못 막는다). 200 줄 끝에 말만 붙인다."""
    a, b, runs, run = gen1

    def locked(*args, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(sessguard, "open_lease", locked)
    code, text = coord.handover(conn, "cccccccc", run=run)
    assert code == 200 and text.startswith("handover · cccccccc → dddddddd (2세대)")
    assert "잠금 기록 실패" in text and "database is locked" in text
    assert tracker.coord_slot(conn)["bg_id"] == "dddddddd"


def test_only_the_coordinator_or_a_human(conn, gen1):
    a, b, runs, run = gen1
    assert coord.handover(conn, "bbbbbbbb", run=run)[0] == 403
    code, text = coord.handover(conn, "bbbbbbbb", run=run)
    assert text == "현재 이슈 조정 세션이나 사람만 교체를 부른다" and runs == []
    assert tracker.coord_slot(conn)["bg_id"] == "cccccccc"


def test_an_empty_slot_or_no_open_coord_issue_refuses(conn):
    runs = []

    def run(prompt, seq, **kw):
        runs.append(seq)
        return "x", 0, "backgrounded · dddddddd · x"
    assert coord.handover(conn, "bbbbbbbb", run=run)[0] == 403      # 칸이 비면 세션은 조정자가 아니다
    code, text = coord.handover(conn, "", run=run)
    assert code == 409 and "칸이 비었다" in text
    tracker.coord_slot_set(conn, "", "cccccccc", 1)
    done = tracker.create(conn, "끝난 큰 일", size="L", tags="조정")
    tracker.update(conn, done, state="done")
    code, text = coord.handover(conn, "cccccccc", run=run)
    assert code == 409 and "열린 조정 이슈가 없다" in text and runs == []


def test_handover_waits_for_the_coordinator_lock(conn, gen1):
    """칸과 발사는 `call`·`deliver_all` 과 같은 잠금(`coord._LOCK`) 아래에서 바뀐다 — 잠금을 쥔 동안 교체는
    기다린다. 안 기다리면 칸이 비었다고 읽은 `call` 이 띄운 세대와 교체가 띄운 세대가 둘 다 뜬다."""
    a, b, runs, run = gen1
    out = []

    def go():
        c = tracker.connect()
        try:
            out.append(coord.handover(c, "cccccccc", run=run))
        finally:
            c.close()
    t = threading.Thread(target=go, daemon=True)
    with coord._LOCK:
        t.start()
        t.join(0.2)
        assert t.is_alive() and runs == []
    t.join(5)
    assert not t.is_alive() and out[0][0] == 200 and len(runs) == 1


def test_after_the_handover_only_the_new_generation_may_be_woken(conn, gen1):
    """교체 중 옛 세대 깨우기는 거절이고 새 세대는 이어 깨울 수 있다(spec 9.3·9.4, 라이브 검증 3단계)."""
    a, b, runs, run = gen1
    coord.handover(conn, "cccccccc", run=run)
    refused = coord.check_wake(conn, "cccccccc", resume=True)
    assert "현재 이슈 조정 세션은 2세대 dddddddd" in refused
    assert coord.check_wake(conn, "dddddddd", resume=True) == ""


# ── 조정자 세대의 handoff-relay · 현재 조정자의 이어가기 거절 ───────────

def test_relay_refuses_the_coordinator(conn, gen1):
    a, b, runs, run = gen1
    code, obj = issues.handle_relay_api("permit", "cccccccc")
    assert code == 409 and "coord-handover" in obj["msg"]
    assert obj == {"ok": False, "msg": RELAY_REFUSED}


def test_relay_refuses_the_coordinator_even_without_a_bound_issue(conn):
    """묶인 이슈가 없어도 거절이다 — 「묶인 이슈 없음」 통과보다 앞에서 본다."""
    tracker.coord_slot_set(conn, "", "cccccccc", 1)
    code, obj = issues.handle_relay_api("permit", "cccccccc")
    assert code == 409 and "coord-handover" in obj["msg"]
    assert issues.handle_relay_api("permit", "bbbbbbbb") == (
        200, {"ok": True, "msg": "ok: 묶인 이슈 없음", "issues": [], "team": False})


def test_after_the_handover_both_generations_are_refused_by_the_relay(conn, gen1, monkeypatch):
    """조정자 세대는 handoff-relay 를 쓰지 않는다(spec 9.4) — 칸의 새 세대만이 아니라 칸에서 내려온 옛 세대도 같은
    문구로 거절된다. 옛 세대는 아직 조정 이슈에 묶여 있다(인계 잠금이 열려 있어도 잠금 사유보다 이 규칙이 먼저다)."""
    a, b, runs, run = gen1
    monkeypatch.setattr(sessguard, "proc_start", {21: "100"}.get)
    write_session(sessguard.root(), SID_C, pid=21)
    coord.handover(conn, "cccccccc", run=run)
    assert tracker.leases_open(conn)
    for bg in ("dddddddd", "cccccccc"):
        assert issues.handle_relay_api("permit", bg) == (409, {"ok": False, "msg": RELAY_REFUSED}), bg


def test_an_old_generation_stays_refused_after_its_coord_lease_closed(conn, gen1, monkeypatch):
    """새 세대가 120초 안에 죽으면 잠금 정리는 옛 세대를 정지하지 않고 coord 잠금만 닫는다(Task 7 판정). 그 뒤에도
    살아 있는 옛 세대는 현재 조정자가 아니지만 열린 조정 이슈에 묶여 있어 relay 를 못 쓴다 — 쓰면 조정 이슈에 relay
    잠금과 조정자 아닌 세션이 생긴다."""
    a, b, runs, run = gen1
    monkeypatch.setattr(sessguard, "proc_start", {21: "100"}.get)
    write_session(sessguard.root(), SID_C, pid=21)          # 옛 세대만 산다 — 새 세대 dddddddd 는 죽었다
    coord.handover(conn, "cccccccc", run=run)
    t0 = dt.datetime.fromisoformat(tracker.leases_open(conn)[0]["started"])
    sessguard.resolve_leases(conn, now=(t0 + dt.timedelta(seconds=121)).isoformat(timespec="seconds"))
    assert tracker.leases_open(conn) == []                  # 잠금만 닫혔다
    assert tracker.coord_slot(conn)["bg_id"] == "dddddddd"   # 옛 세대는 칸이 아니다
    assert issues.handle_relay_api("permit", "cccccccc") == (409, {"ok": False, "msg": RELAY_REFUSED})
    assert tracker.leases_open(conn) == []


def test_sessions_bound_only_to_ordinary_issues_still_relay(conn, gen1):
    """반대 상태 — 일반 이슈, 조각(조정 이슈의 자식이지만 조정 이슈가 아니다), 닫힌 조정 이슈, commit 묶음(우연히
    붙은 것)만 있는 세션은 그대로 허가받는다."""
    a, b, runs, run = gen1
    plain = tracker.create(conn, "일반 판", size="M")
    frag = tracker.create(conn, "하위 이슈", size="S", parent_id=a)
    shut = tracker.create(conn, "끝난 큰 일", size="L", tags="조정")
    tracker.add_session(conn, plain, "s", "", "eeeeeeee")
    tracker.add_session(conn, frag, "s", "", "ffffffff")
    tracker.add_session(conn, shut, "s", "", "abababab")
    tracker.update(conn, shut, state="done")
    tracker.attach_session(conn, b, "cdcdcdcd", {"sid": ""}, origin="commit")
    for bg in ("eeeeeeee", "ffffffff", "abababab", "cdcdcdcd"):
        code, obj = issues.handle_relay_api("permit", bg)
        assert code == 200 and obj["ok"] and obj["msg"].startswith("ok:"), (bg, obj)


def test_the_coordinator_cannot_hand_off_through_issue_followup(conn, gen1, _isolate_dispatch_run_claude):
    """PF-T10 — 이어가기 API(`bin/issue-followup` → `handle_handoff_api`)도 현재 조정자를 거절한다(relay permit
    거절과 짝). 거절 전에는 합격선 안 이어가기가 조정 갈래로 들어가 caller·잠금을 버리고 조정자가 자기에게 글을
    넣었다. 갈래(같은 이슈에 잇기·새 번호·대기 표식·발사 끔) 모두 아무것도 만들거나 남기지 않는다."""
    a, b, runs, run = gen1
    tracker.update(conn, a, body=issues.apply_scope("", "A 합격선"))
    logs = len(tracker.logs(conn, a))
    for kw in ({}, {"outside": "판 밖이다"}, {"wait_merge": "1"}, {"wait_push": "1"},
               {"launch": "0"}):
        code, text = issues.handle_handoff_api(a, "잔여", "본문", bg="cccccccc", **kw)
        assert code == 409 and text.startswith("이슈 조정자는 coord-handover 로 넘긴다"), kw
    assert len(tracker.logs(conn, a)) == logs
    assert conn.execute("SELECT id FROM issue WHERE parent_id=?", (a,)).fetchall() == []
    assert "wait:" not in (tracker.get(conn, a)["tags"] or "")
    assert _isolate_dispatch_run_claude == [] and tracker.leases_open(conn) == []


def test_other_callers_still_hand_off_through_issue_followup(conn, gen1):
    """반대 상태 — 조정자가 아닌 세션과 사람(빈 bg)의 이어가기는 종전대로 간다."""
    a, b, runs, run = gen1
    tracker.update(conn, a, body=issues.apply_scope("", "A 합격선"))
    for bg in ("bbbbbbbb", ""):
        code, text = issues.handle_handoff_api(a, "잔여", "본문", bg=bg)
        assert code == 200 and text.startswith(f"continue #{a}"), bg


# ── 콘솔 라우트 ──────────────────────────────────────────────────────────

def test_handover_route_is_wired(monkeypatch):
    """PF-F16 — 표의 행만이 아니라 갈래를 잰다. 접두만 재면 `handover` 갈래가 없어도(404 「모르는 동작이다」)
    초록이다. 빈 칸이면 갈래가 409 로 답한다."""
    assert console.POST_ROUTES.resolve("POST", "/api/coord/handover") is not None
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    with LiveConsole() as lc:
        status, _h, body = lc.request("POST", "/api/coord/handover", {"X-Watchdog-Token": "t0ken"})
    obj = json.loads(body)
    assert status != 404 and "모르는 동작이다" not in obj["msg"]
    assert status == 409 and obj["ok"] is False and obj["msg"].startswith("칸이 비었다")


def test_handover_route_passes_the_calling_session_and_the_options(conn, gen1, monkeypatch,
                                                                   _isolate_dispatch_run_claude):
    """호출 세션은 출처 헤더(`X-Watchdog-Session`)가 정한다 — 라우트가 그 값을 안 넘기면 모든 호출자가 사람이
    되어 403 이 사라진다. 쿼리의 model·effort 가 발사까지 간다."""
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    hdr = {"X-Watchdog-Token": "t0ken", "X-Watchdog-Src": "cli:coord-handover"}
    with LiveConsole() as lc:
        status, _h, body = lc.request("POST", "/api/coord/handover",
                                      {**hdr, "X-Watchdog-Session": "bbbbbbbb"})
        assert (status, json.loads(body)) == (
            403, {"ok": False, "msg": "현재 이슈 조정 세션이나 사람만 교체를 부른다"})
        assert _isolate_dispatch_run_claude == []
        status, _h, body = lc.request("POST", "/api/coord/handover?model=sonnet&effort=max",
                                      {**hdr, "X-Watchdog-Session": "cccccccc"})
    assert (status, json.loads(body)) == (
        200, {"ok": True, "msg": "handover · cccccccc → deadbeef (2세대)"})
    [(args, kw)] = _isolate_dispatch_run_claude
    assert args[1] == "coord2" and (kw["model"], kw["effort"]) == ("sonnet", "max")


def test_a_storage_error_in_the_route_is_a_json_500(monkeypatch):
    """`/api/` 는 JSON 으로 답한다 — 저장소 오류도 HTML 「내부 오류」 화면이 아니라 JSON 500 이다."""
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")

    def boom():
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect", boom)
    with LiveConsole() as lc:
        status, headers, body = lc.request("POST", "/api/coord/handover", {"X-Watchdog-Token": "t0ken"})
    obj = json.loads(body)
    assert status == 500 and obj["ok"] is False and "database is locked" in obj["msg"]
    assert (headers.get("content-type") or "").startswith("application/json")


# ── bin/coord-handover ───────────────────────────────────────────────────

def _cli(monkeypatch, capsys, *args, base, token="t0ken"):
    """bin/coord-handover 를 이 프로세스에서 한 번 돌린다 — (종료 코드, stdout, stderr). 스크립트가
    `sys.path` 앞에 제 폴더를 꽂으므로 부를 때마다 되돌린다."""
    monkeypatch.setenv("WATCHDOG_OPS", base)
    monkeypatch.setenv("WATCHDOG_TOKEN", token)
    monkeypatch.setattr(sys, "argv", ["coord-handover", *args])
    monkeypatch.setattr(sys, "path", list(sys.path))
    with pytest.raises(SystemExit) as e:
        runpy.run_path(CLI, run_name="__main__")
    out = capsys.readouterr()
    return e.value.code, out.out, out.err


def test_the_cli_is_executable():
    assert os.access(CLI, os.X_OK)


def test_the_cli_round_trip_hands_over(conn, gen1, monkeypatch, capsys, _isolate_dispatch_run_claude):
    """CLI → 라우트 → `coord.handover` 왕복. 사람 터미널(세션 환경 없음)이 부르고, 곧바로 다시 부르면
    「교체 직후」로 거절된다(1)."""
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    with LiveConsole() as lc:
        rc, out, err = _cli(monkeypatch, capsys, base=lc.base)
        assert (rc, out, err) == (0, "handover · cccccccc → deadbeef (2세대)\n", "")
        rc, out, err = _cli(monkeypatch, capsys, "--effort", "max", base=lc.base)
        assert rc == 1 and "교체 직후" in out and err == ""
    assert len(_isolate_dispatch_run_claude) == 1
    assert tracker.coord_slot(conn)["bg_id"] == "deadbeef"


def test_the_cli_is_refused_as_a_foreign_session(conn, gen1, monkeypatch, capsys,
                                                _isolate_dispatch_run_claude):
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "bbbbbbbb-1111-4222-8333-944455556666")
    with LiveConsole() as lc:
        rc, out, err = _cli(monkeypatch, capsys, base=lc.base)
    assert (rc, out, err) == (1, "현재 이슈 조정 세션이나 사람만 교체를 부른다\n", "")
    assert _isolate_dispatch_run_claude == []


@pytest.fixture
def stub():
    """정해 둔 (상태, 본문)을 돌려주고 받은 요청을 적는 최소 관제소."""
    seen = {"status": 200, "body": "{}", "paths": []}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):                       # noqa: N802
            seen["paths"].append(self.path)
            seen["token"] = self.headers.get("X-Watchdog-Token")
            seen["src"] = self.headers.get("X-Watchdog-Src")
            seen["session"] = self.headers.get("X-Watchdog-Session")
            body = seen["body"].encode()
            self.send_response(seen["status"])
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):               # 테스트 출력 오염 방지
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}", seen
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.parametrize("args, query", [
    ((), "model=&effort="),
    (("--model", "sonnet"), "model=sonnet&effort="),
    (("--effort", "max", "--model", "fable"), "model=fable&effort=max"),
], ids=["inherit", "model", "both"])
def test_the_cli_sends_the_options_the_token_and_its_source(stub, monkeypatch, capsys, args, query):
    base, seen = stub
    seen["body"] = '{"ok": true, "msg": "handover · cccccccc → dddddddd (2세대)"}'
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID_C)
    assert _cli(monkeypatch, capsys, *args, base=base) == (
        0, "handover · cccccccc → dddddddd (2세대)\n", "")
    assert seen["paths"] == [f"/api/coord/handover?{query}"]
    assert (seen["token"], seen["src"], seen["session"]) == ("t0ken", "cli:coord-handover", "cccccccc")


@pytest.mark.parametrize("status, body, rc, said", [
    (409, '{"ok": false, "msg": "원장부터 갱신하라(#5) —\\n 받은 사건이 원장에 아직 없다"}', 1,
     "원장부터 갱신하라(#5) — 받은 사건이 원장에 아직 없다"),
    (403, '{"ok": false, "msg": "현재 이슈 조정 세션이나 사람만 교체를 부른다"}', 1, "현재 이슈 조정 세션이나 사람만 교체를 부른다"),
    (502, '{"ok": false, "msg": "새 세대를 못 띄웠다 — 칸은 그대로다(cccccccc): x"}', 2,
     "칸은 그대로다(cccccccc)"),
    (500, '{"ok": false, "msg": "저장소 오류: x"}', 2, "저장소 오류: x"),
    (200, "<html>옛 관제소</html>", 2, "JSON"),
    (404, "<html>없는 경로</html>", 2, "JSON"),
], ids=["409-refused", "403-foreign", "502-launch-failed", "500-storage", "200-not-json", "404-not-json"])
def test_the_cli_exit_code_follows_the_answer(stub, monkeypatch, capsys, status, body, rc, said):
    """4xx 는 관제소가 답한 거절이라 1(stdout 한 줄), 5xx(발사 실패 502 포함)·JSON 아님(옛 관제소에는 이 동작이
    없다)은 2(stderr) 다."""
    base, seen = stub
    seen["status"], seen["body"] = status, body
    got_rc, out, err = _cli(monkeypatch, capsys, base=base)
    assert got_rc == rc
    if rc == 1:
        assert (out, err) == (said + "\n", "")
    else:
        assert out == "" and said in err


@pytest.mark.parametrize("exc", [TimeoutError("timed out"),
                                 urllib.error.URLError(TimeoutError("timed out"))],
                         ids=["read-timeout", "connect-timeout"])
def test_a_timeout_warns_that_the_console_may_still_be_handing_over(monkeypatch, capsys, exc):
    """끊은 쪽이 이 스크립트라 관제소는 아직 교체하는 중일 수 있다."""
    def late(*a, **kw):
        raise exc
    monkeypatch.setattr(urllib.request, "urlopen", late)
    rc, out, err = _cli(monkeypatch, capsys, base="http://127.0.0.1:9")
    assert rc == 2 and out == "" and "아직 교체하는 중일 수 있다" in err


def test_the_cli_cannot_ask_without_a_console_a_token_or_good_arguments(monkeypatch, capsys, tmp_path):
    rc, out, err = _cli(monkeypatch, capsys, base="http://127.0.0.1:9")
    assert rc == 2 and out == "" and "닿지 못했다" in err and "교체하는 중" not in err
    monkeypatch.setenv("HOME", str(tmp_path))                     # ~/.watchdog/token 도 없다
    rc, out, err = _cli(monkeypatch, capsys, base="http://127.0.0.1:9", token="")
    assert rc == 2 and out == "" and "토큰" in err
    for args in (("x",), ("--model",), ("--model", "gpt"), ("--effort", "기본"),
                 ("--model", "opus", "--model", "sonnet"), ("--effort=max",), ("--force",)):
        rc, out, err = _cli(monkeypatch, capsys, *args, base="http://127.0.0.1:9")
        assert rc == 2 and out == "" and "usage" in err, args
