"""자체 점검의 게이트 시간(이슈 #20816) — 저장소마다 지난 7일 머지 게이트의 가운데값이 기준을 넘으면 한 번, 한 주 뒤 다시, 풀리면 한 번."""
import time

import pytest

import config
import defaults
import retract
import selfcheck
import state
from helpers import capture_notes, notices_to_phone

DAY = 86400
EVENING = int(time.mktime((2031, 3, 4, 18, 5, 0, 0, 0, -1)))
SHORT, LONG = [9.0] * 5 + [20.0] * 3, [9.0] * 3 + [20.0] * 5


def test_result_needs_eight_runs_and_names_the_numbers():
    assert selfcheck.gate_result("a", "가 머지 게이트", [20] * 7, 15) is None
    assert selfcheck.gate_result("a", "가 머지 게이트", [15] * 8, 15)["ok"] is True          # 기준과 같으면 넘긴 것이 아니다
    res = selfcheck.gate_result("a", "가 머지 게이트", LONG, 15)
    assert (res["ok"], res["name"]) == (False, "gate_time:a")
    assert res["detail"] == "지난 7일 가 머지 게이트 8번의 시간 가운데 값이 20.0분이다(기준 15분). 기준을 넘긴 것은 5번이다"


def test_rings_once_again_after_a_week_and_once_when_back(conn, monkeypatch):
    notes = capture_notes(monkeypatch)
    notices_to_phone()
    st, asked = {}, []

    def rnd(at, mins, limit=15):
        return selfcheck.gate_round(st, at, limit, lambda now: asked.append(now) or {"a": ("가 머지 게이트", mins), "b": ("나 머지 게이트", SHORT)})
    assert rnd(EVENING - 3 * 3600, LONG) == [] and asked == []                        # 아직 이르면 기록을 안 읽는다
    rnd(EVENING, LONG)
    assert rnd(EVENING + 300, LONG) == [] and len(asked) == 1                         # 그날은 한 번만
    for d in range(1, 7):
        rnd(EVENING + d * DAY, LONG)
    assert len(notes) == 1                                                            # 길어진 채여도 한 주 안에는 조용
    rnd(EVENING + 7 * DAY, LONG)
    rnd(EVENING + 8 * DAY, LONG)
    rnd(EVENING + 9 * DAY, LONG[:7])                                                  # 모자란 날은 관찰 없음
    assert st["gate_time:a"]["status"] == "fail"
    rnd(EVENING + 10 * DAY, SHORT)
    assert [n["title"] for n in notes] == ["이상 · 가 머지 게이트 시간이 길어졌다"] * 2 + ["기록 · 가 머지 게이트 시간이 다시 짧아졌다"]
    assert notes[0]["url"].endswith("/settings?at=gate.alert_min&gate=a")
    first = conn.execute("SELECT * FROM notification WHERE kind='watch_fail'").fetchone()
    assert retract._watch_fail(conn, first) is True                                   # 복구가 나가면 앞 알림을 거둔다


def test_turning_it_off_forgets_the_state(conn, monkeypatch):
    notes = capture_notes(monkeypatch)
    st = {}
    selfcheck.gate_round(st, EVENING, 15, lambda now: {"a": ("가", LONG)})
    assert selfcheck.gate_round(st, EVENING + DAY, 0, lambda now: pytest.fail("끄면 기록을 안 읽는다")) == []
    assert st == {} and len(notes) == 1


def _gate(conn, rid, repo, end, mins, profile, skipped=0, start=True):
    stamp = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))
    conn.execute("INSERT INTO merge_request(id, issue_id, repo, branch, base, state, created, updated) VALUES(?, 1, ?, ?, 'main', 'merged', ?, '')",
                 (rid, repo, f"b{rid}", stamp(end)))
    conn.execute("INSERT INTO merge_progress(mr_id, gate_start_at, gate_end_at, gate_profile, gate_skipped, updated) VALUES(?, ?, ?, ?, ?, '')",
                 (rid, stamp(end - mins * 60) if start else None, stamp(end), profile, skipped))


def test_run_reads_the_setting_and_the_gate_records(conn, monkeypatch):
    """`run` 이 설정과 머지 기록을 실제로 읽는다. 짧은 점검은 전체 시험과 갈라 세고, 건너뛴 것과 시작 때가 빈 것, 7일 지난 것, 짧은 점검에서 멈춘 것은 뺀다."""
    monkeypatch.setattr(selfcheck, "_rules_data", lambda: None)
    monkeypatch.setattr(selfcheck, "_handoff_ids", lambda today: None)
    monkeypatch.setitem(config.MERGE_REPOS, "duo", {"label": "두 게이트", "quick": {"cmd": ["x"]}})
    monkeypatch.setitem(config.MERGE_REPOS, "solo", {"label": "한 게이트"})
    seen = []
    monkeypatch.setattr(selfcheck, "_publish", lambda ev, res, url=None: seen.append((ev, res["name"], res["detail"])))
    n = iter(range(1, 999))
    for i in range(8):
        end = EVENING - 3600 * (i + 1)
        _gate(conn, next(n), "duo", end, 25, "claude")
        _gate(conn, next(n), "duo", end, 2, "claude-quick")
        _gate(conn, next(n), "solo", end, 10, "edge")
        _gate(conn, next(n), "solo", end, 90, "edge", skipped=1)
        _gate(conn, next(n), "solo", end, 90, "edge", start=False)
        _gate(conn, next(n), "solo", EVENING - 8 * DAY, 90, "edge")
        _gate(conn, next(n), "gone", end, 90, "edge")                                 # 등록이 풀린 저장소
    for i in range(9):                                                                # 짧은 점검에서 멈춘 전체 시험
        rid = next(n)
        _gate(conn, rid, "duo", EVENING - 3600 * (i + 1), 3, "claude")
        conn.execute("INSERT INTO merge_stage(mr_id, name, result) VALUES(?, '짧은점검', 'fail')", (rid,))
    conn.commit()
    selfcheck.run(EVENING)
    assert [s for s in seen if s[1].startswith("gate_time:")] == [
        ("to_fail", "gate_time:duo", "지난 7일 두 게이트 전체 시험 게이트 8번의 시간 가운데 값이 25.0분이다(기준 15분). 기준을 넘긴 것은 8번이다")]
    st = state.load(config.SELFCHECK_STATE_PATH)
    assert {k: v["status"] for k, v in st.items() if k.startswith("gate_time:")} == {
        "gate_time:duo": "fail", "gate_time:duo-quick": "ok", "gate_time:solo": "ok"}
    defaults.put(conn, "gate.alert_min", "0")
    conn.commit()
    selfcheck.run(EVENING + 300)
    assert not [k for k in state.load(config.SELFCHECK_STATE_PATH) if "gate" in k]
