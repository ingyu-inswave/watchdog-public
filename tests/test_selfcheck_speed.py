"""자체 점검의 느려짐(이슈 #20671) — 그날 새로 연 화면의 가운데 값이 기준보다 느려지면 한 번, 풀리면 한 번."""
import time

import pytest

import defaults
import retract
import selfcheck
import state
from helpers import capture_notes, notices_to_phone

DAY = 86400
EVENING = int(time.mktime((2031, 3, 4, 18, 5, 0, 0, 0, -1)))
FAST, SLOW = [200] * 60 + [1500] * 40, [200] * 40 + [1500] * 60


def _line(at, ttfb, how="slot-open", tail=""):
    day = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at))
    return f"{day} GET /fresh hdr_token=N -> 200 move=page:issue,how:{how},bf:0,paint:9,ttfb:{ttfb}{tail}\n"


def test_speed_result_needs_a_hundred_moves_and_names_the_numbers():
    assert selfcheck.speed_result([900] * 99, 0.7) is None
    assert selfcheck.speed_result([700] * 100, 0.7)["ok"] is True                     # 기준과 같으면 느린 것이 아니다
    res = selfcheck.speed_result(SLOW, 0.7)
    assert res["ok"] is False
    assert res["detail"] == "오늘 새로 연 화면 100번의 응답 시간 가운데 값이 1.50초다(기준 0.7초). 1초를 넘긴 것은 60%다"


def test_speed_round_rings_once_when_slow_and_once_when_back(conn, monkeypatch):
    notes = capture_notes(monkeypatch)
    notices_to_phone()
    st, asked = {}, []

    def rnd(at, ms, limit=0.7):
        return selfcheck.speed_round(st, at, limit, lambda day: asked.append(day) or ms)
    assert rnd(EVENING - 3 * 3600, SLOW) is None and asked == []                      # 아직 이르면 로그를 안 읽는다
    assert rnd(EVENING, FAST)["ok"] is True and notes == []
    assert rnd(EVENING + 300, SLOW) is None and len(asked) == 1                       # 그날은 한 번만
    rnd(EVENING + DAY, SLOW)
    rnd(EVENING + 2 * DAY, SLOW)                                                      # 그대로 느리면 조용
    assert rnd(EVENING + 3 * DAY, FAST[:99]) is None                                  # 이동이 모자란 날은 관찰 없음
    assert st[selfcheck.SPEED_CHECK]["status"] == "fail"
    rnd(EVENING + 4 * DAY, FAST)
    assert [n["title"] for n in notes] == ["이상 · 관제소 화면이 느려졌다", "기록 · 관제소 화면이 다시 빨라졌다"]
    assert notes[0]["url"].endswith("/settings?at=speed.alert_s")
    first = conn.execute("SELECT * FROM notification WHERE kind='watch_fail'").fetchone()
    assert retract._watch_fail(conn, first) is True                                   # 복구가 나가면 느려짐 알림을 거둔다


def test_turning_it_off_forgets_the_state(conn, monkeypatch):
    notes = capture_notes(monkeypatch)
    st = {}
    selfcheck.speed_round(st, EVENING, 0.7, lambda day: SLOW)
    assert selfcheck.speed_round(st, EVENING + DAY, 0, lambda day: pytest.fail("끄면 로그를 안 읽는다")) is None
    assert st == {}
    selfcheck.speed_round(st, EVENING + 2 * DAY, 0.7, lambda day: FAST)
    assert len(notes) == 1                                                            # 복구 알림은 없다


def test_run_reads_the_setting_and_the_log(conn, monkeypatch):
    """`run` 이 설정과 `ops.log` 를 실제로 읽어 그날 새로 연 이동만 센다 — 앞날·되돌아가기·하네스 줄은 뺀다."""
    monkeypatch.setattr(selfcheck, "_rules_data", lambda: None)
    monkeypatch.setattr(selfcheck, "_handoff_ids", lambda today: None)
    seen = []
    monkeypatch.setattr(selfcheck, "_publish", lambda ev, res, url=None: seen.append((ev, res["name"], res["detail"])))
    with open(selfcheck.OPS_LOG, "w", encoding="utf-8") as f:
        f.writelines([_line(EVENING - DAY, 100)] * 300 + [_line(EVENING - 60, 100, how="slot-back")] * 300
                     + [_line(EVENING - 60, 100, tail=" ua=headless")] * 300 + [_line(EVENING - 60, 800)] * 100)
    speed = lambda: [s for s in seen if s[1] == selfcheck.SPEED_CHECK]
    defaults.put(conn, "speed.alert_s", "1")
    conn.commit()
    selfcheck.run(EVENING)
    assert speed() == []
    defaults.put(conn, "speed.alert_s", "0.5")
    conn.commit()
    selfcheck.run(EVENING + 300)                                                      # 같은 날은 다시 안 본다
    assert speed() == []
    st = state.load(selfcheck.config.SELFCHECK_STATE_PATH)
    st.pop(selfcheck.SPEED_DAY)
    state.save(selfcheck.config.SELFCHECK_STATE_PATH, st)
    selfcheck.run(EVENING + 600)
    assert speed() == [("to_fail", "nav_speed", "오늘 새로 연 화면 100번의 응답 시간 가운데 값이 0.80초다(기준 0.5초). 1초를 넘긴 것은 0%다")]


def test_missing_log_is_no_observation():
    assert selfcheck._speed_moves("2031-03-04") == []
