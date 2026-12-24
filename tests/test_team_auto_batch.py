"""배치가 제 판단으로 팀 이슈를 고르는 자리도 PC 마다 가른다(이슈 #20690).

노트북 시험 관제소가 타워 몫의 팀 이슈를 함께 분류해 「[분류 실패]」 54줄을 남겼고(12-10~24), 위임 처분 요약은 #2476 에 보고
줄을 한 번 더 남겼으며, 표본 대조는 같은 처분을 따로 뽑아 사람에게 한 번 더 물었다(#2531.1). `mine_clause` 는 같은 팀 계정의 두
PC 에 같은 답을 내니, 고르는 자리에 `auto_clause` 를 쓴다. 설정 「팀 이슈 자동 발사」가 켜진 PC 는 저장소가 안 묶였어도 고르고
(아무도 안 맡는 이슈가 없게), 꺼진 PC 는 팀 이슈를 고르지 않는다. 개인 이슈는 어느 쪽이든 그대로다."""
import pytest

import batch
import disposition
import hold_review
import issue_triage
import pan_ledger
import stalesweep
import steward
import team_fixture
import tracker

TEAM, OTHERS = 301, 302
OLD = "2026-01-05T00:00:00"
NOW = "2026-12-24T09:00:00"


@pytest.fixture
def team(conn):
    return team_fixture.joined(conn, login="me")


def _pair(conn, **cols):
    """내 담당 팀 이슈와 개인 이슈를 같은 꼴로 하나씩 — 남의 담당 팀 이슈도 하나 둔다(어느 설정에서도 안 골라야 한다)."""
    row = {"size": "S", "created": OLD, "updated": OLD, **cols}
    team_fixture.team_issue(conn, TEAM, assignee="me", **row)
    team_fixture.team_issue(conn, OTHERS, assignee="you", **row)
    tracker.set_src("web", "t")
    try:
        mine = tracker.create(conn, "개인", size="S")
    finally:
        tracker.clear_src()
    sets = ", ".join(f"{k}=?" for k in row)
    conn.execute(f"UPDATE issue SET {sets} WHERE id=?", (*row.values(), mine))
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=?", (OLD, mine))
    conn.commit()
    return mine


def _digest_released(conn):
    for iid in [r["id"] for r in conn.execute("SELECT id FROM issue_task")]:
        conn.execute("INSERT INTO issue_log(issue_id, at, text, src_kind) VALUES(?,?,?,?)",
                     (iid, OLD, f"{disposition.REPORT_HEAD} 요약에 실었다", disposition.BATCH_SRC))
    conn.commit()
    return disposition.release(conn, NOW)


def _sampled_from(conn):
    for iid in [r["id"] for r in conn.execute("SELECT id FROM issue_task")]:
        conn.execute("INSERT INTO issue_log(issue_id, at, text, src_kind) VALUES(?,?,?,?)",
                     (iid, "2026-12-23T09:00:00", f"{disposition.HEAD} 기록만 「요지」", disposition.SRC_KIND))
    conn.commit()
    return [origin for _lid, origin, _k, _t in disposition._population(conn, NOW)]


PICKERS = {
    "issue-triage": ({}, lambda c: [r["id"] for r in issue_triage.candidates(c)]),
    "issue-steward": ({}, lambda c: [r["id"] for r in steward.candidates(c)]),
    "hold-review": ({"state": "hold"}, lambda c: [r["id"] for r, _d, _t in hold_review.candidates(c, NOW)]),
    "dispose-digest-report": ({"tags": disposition.HOLD_TAG}, disposition._held_unreported),
    "dispose-digest-release": ({"tags": disposition.HOLD_TAG}, _digest_released),
    "dispose-sample": ({}, _sampled_from),
    "dispose-sample-target": ({}, lambda c: [r["id"] for r in c.execute("SELECT id FROM issue_task").fetchall()
                                             if disposition._target_ok(c, r["id"], [])]),
    "stale-sweep": ({}, lambda c: [r["id"] for r in stalesweep.candidates(c, NOW)]),
}


@pytest.mark.parametrize("on", [True, False], ids=["on", "off"])
@pytest.mark.parametrize("key", PICKERS)
def test_batch_picks_team_issue_only_where_it_is_on(team, key, on):
    """저장소 꼬리표가 이 PC 에 안 묶였어도 켜진 PC 는 고른다 — 분류와 물음에는 저장소가 필요 없다."""
    conn = team
    cols, pick = PICKERS[key]
    mine = _pair(conn, **{**cols, "tags": ",".join(filter(None, ("repo:nowhere", cols.get("tags"))))})
    if not on:
        tracker.setting_set(conn, "launch.team_auto", "0")
    got = pick(conn)
    assert (TEAM in got) is on
    assert mine in got and OTHERS not in got


def test_not_joined_console_ignores_the_setting(conn):
    tracker.setting_set(conn, "launch.team_auto", "0")
    tracker.set_src("web", "t")
    try:
        iid = tracker.create(conn, "개인", size="S")
    finally:
        tracker.clear_src()
    assert tracker.auto_clause(conn, "issue_task.id") == "1"
    assert iid in [r["id"] for r in issue_triage.candidates(conn)]


LEDGER = (f"{pan_ledger.BEGIN}\n## 판 장부\n크기: M\n판수: 1\n\n### 판 1/1 — 하나\n크기: M\n"
          f"상태: 기다림 2026-12-01 — 볼 것\n{pan_ledger.END}\n")


@pytest.mark.parametrize("off, tie, woken", [
    (False, "", True), (True, "", False), (True, "round", True), (True, "resv", True)],
    ids=["on", "off", "off-but-round-here", "off-but-booked-here"])
def test_pan_wake_leaves_other_pcs_booking_alone(team, monkeypatch, off, tie, woken):
    """다른 PC 가 건 팀 예약을 끈 PC 가 먼저 집으면 「깨움」만 남기고 못 띄워 그 PC 가 안 깨운다. 이 PC 에서 하던 이슈는 깨운다."""
    conn = team
    assert pan_ledger.parse_ledger(LEDGER), "장부 꼴이 바뀌었다"
    team_fixture.team_issue(conn, TEAM, assignee="me", state="doing", size="S", body=LEDGER)
    if off:
        tracker.setting_set(conn, "launch.team_auto", "0")
    if tie == "round":
        tracker.attach_session(conn, TEAM, "abcd1234", {})
    if tie == "resv":
        tracker.add_event(conn, pan_ledger.RESV_ON_EV, issue_id=TEAM, detail="1:2026-12-01")
    seen = []
    monkeypatch.setattr(batch, "_wake_due", lambda c, row, p, *a, **k: seen.append(row["id"]) or "launched")
    batch.wake_waiting_pans(NOW, conn)
    assert seen == ([TEAM] if woken else [])
