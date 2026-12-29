"""핵심 자체 점검의 PC 둘(`pc_up`·`pc_busy`, 이슈 #20228 판 2) — `pcs.json` 을 읽어 연속 두 번 같은 관찰 뒤에만 알린다.
트래픽 한도(이슈 #20768)만 첫 관찰에 울리고 한도마다 하루 한 번이다."""
import json
import time

import pytest

import config
import notify
import pcs
import selfcheck
import tracker
from helpers import capture_notes, notices_to_phone

NOW = 2_000_000
HOT = {"load15_core": 3.0, "psi_mem60": 0.0, "mem_avail_pct": 50.0}


@pytest.fixture(autouse=True)
def _no_rules_measure(monkeypatch):
    """`run` 이 규칙 재기(이슈 #20293)를 실제로 돌려 알림을 더하지 않게 한다 — 규칙 알림은 `test_selfcheck_rules.py` 가 잰다."""
    monkeypatch.setattr(selfcheck, "_rules_data", lambda: None)
    monkeypatch.setattr(selfcheck, "_handoff_ids", lambda today: None)


def _pc(name, *, on_mode="always", reach=True, codes=(), sample=None):
    return {"name": name, "on_mode": on_mode, "reach": reach, "kind": "ok" if reach else "conn", "err": "",
            "reasons": [{"code": c, "text": f"{c} 글"} for c in codes],
            "sample": sample if sample is not None else ({"load15_core": 0.2, "psi_mem60": 0.0, "mem_avail_pct": 50.0} if reach else None)}


def _write(pcs_rows, ts=NOW):
    with open(config.PCS_STATE_PATH, "w", encoding="utf-8") as f:
        json.dump({"ts": ts, "pcs": pcs_rows}, f)


def _run(monkeypatch, now):
    monkeypatch.setattr(selfcheck, "gather", lambda now: [])
    selfcheck.run(now)


def _names(rows, now=NOW):
    return [r["name"] for r in selfcheck.pc_results({"ts": now, "pcs": rows}, now)]


def test_down_pc_rings_after_two_rounds_then_recovers(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    _write([_pc("pc-a", reach=False, codes=("down",))], NOW)
    _run(monkeypatch, NOW)
    assert sent == []                                              # 첫 관찰은 울리지 않는다
    _write([_pc("pc-a", reach=False, codes=("down",))], NOW + 300)
    _run(monkeypatch, NOW + 300)
    assert [(n["title"], n["prio"]) for n in sent] == [("이상 · PC pc-a 닿지 않음", 4)]
    assert sent[0]["url"] == f"{config.OPS_SVC_BASE}/infra/pc" and sent[0]["body"] == "down 글\n→ 인프라"
    for t in (600, 900):
        _write([_pc("pc-a")], NOW + t)
        _run(monkeypatch, NOW + t)
    assert sent[-1]["title"] == "기록 · PC pc-a 다시 닿음" and len(sent) == 2


def test_single_blip_between_oks_never_rings(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    for t, reach in ((0, True), (300, False), (600, True), (900, False), (1200, True)):
        _write([_pc("pc-a", reach=reach, codes=() if reach else ("down",))], NOW + t)
        _run(monkeypatch, NOW + t)
    assert sent == []


def test_busy_rings_info_after_two_rounds_with_numbers(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    hot = {"load15_core": 2.1, "psi_mem60": 3.0, "mem_avail_pct": 41.0}
    for t in (0, 300):
        _write([_pc("pc-a", sample=hot, codes=("busy",))], NOW + t)
        _run(monkeypatch, NOW + t)
    assert [(n["title"], n["prio"]) for n in sent] == [("이상 · PC pc-a 과부하", 3)]
    assert sent[0]["body"] == "pc-a 15분 부하 2.10/코어 · 메모리 기다림 3% · 쓸 수 있는 메모리 41%\n→ 인프라"


def test_sometimes_pc_never_rings_up(monkeypatch):
    sent = capture_notes(monkeypatch)
    for t in (0, 300, 600):
        _write([_pc("lap", on_mode="sometimes", reach=False, codes=("down",))], NOW + t)
        _run(monkeypatch, NOW + t)
    assert sent == []
    assert _names([_pc("lap", on_mode="sometimes", reach=False, codes=("down",))]) == []


def test_off_pc_counts_neither_up_nor_busy_and_other_taken_out_still_counts_up():
    assert _names([_pc("a", sample=HOT)]) == ["pc_up:a", "pc_setup:a", "pc_busy:a"]
    assert _names([_pc("a", sample=HOT, codes=("off",))]) == []                # 빼 두면 pc_up 도 안 센다
    assert _names([_pc("a", reach=False, codes=("off", "down"))]) == []        # 빼 두고 끄는 일은 안 울린다
    for code in ("power", "net", "closed"):                                    # 안 받는 PC 는 pc_busy 만 안 센다
        assert _names([_pc("a", sample=HOT, codes=(code,))]) == ["pc_up:a", "pc_setup:a"], code
    assert _names([_pc("a", sample=HOT, codes=("noheavy", "busy"))]) == ["pc_up:a", "pc_setup:a", "pc_busy:a"]      # 닿는 PC 라 앞의 둘은 초록이다
    assert _names([_pc("a", sample=HOT, codes=("busy",))]) == ["pc_up:a", "pc_setup:a", "pc_busy:a"]
    busy = [r for r in selfcheck.pc_results({"ts": NOW, "pcs": [_pc("a", sample=HOT)]}, NOW) if r["name"] == "pc_busy:a"][0]
    assert busy["ok"] is False and busy["severity"] == "info"


def test_recovery_rings_even_when_the_pc_comes_back_closed(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    for t in (0, 300):
        _write([_pc("pc-a", reach=False, codes=("down",))], NOW + t)
        _run(monkeypatch, NOW + t)
    assert [n["title"] for n in sent] == ["이상 · PC pc-a 닿지 않음"]
    for t in (600, 900):                                                       # 닿지만 PC 에서 닫아 둔 채
        _write([_pc("pc-a", codes=("closed",))], NOW + t)
        _run(monkeypatch, NOW + t)
    assert [n["title"] for n in sent] == ["이상 · PC pc-a 닿지 않음", "기록 · PC pc-a 다시 닿음"]


def test_unreachable_or_unmeasured_pc_has_no_busy_and_unseen_has_no_up():
    assert _names([_pc("a", reach=False, codes=("down",))]) == ["pc_up:a"]
    assert _names([_pc("a", reach=False, codes=("unseen",))]) == []
    assert _names([_pc("a", reach=True, sample={"load15_core": None})]) == ["pc_up:a", "pc_setup:a", "pc_busy:a"]


def test_setup_is_its_own_alert_and_up_stays_green():
    rows = [_pc("a", reach=False, codes=("auth",))]
    got = {r["name"]: r for r in selfcheck.pc_results({"ts": NOW, "pcs": rows}, NOW)}
    assert set(got) == {"pc_up:a", "pc_setup:a"}
    assert got["pc_up:a"]["ok"] is True and got["pc_setup:a"]["ok"] is False
    assert got["pc_setup:a"]["say"] == {"fail": "PC a 손볼 것", "ok": "PC a 손볼 것 풀림"}
    assert got["pc_setup:a"]["detail"] == "auth 글"


def test_setup_alert_title_is_words(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    for t in (0, 300):
        _write([_pc("pc-a", reach=False, codes=("agent",))], NOW + t)
        _run(monkeypatch, NOW + t)
    assert [n["title"] for n in sent] == ["이상 · PC pc-a 손볼 것"]
    assert all(":" not in n["title"] for n in sent)


def test_missing_or_garbled_state_file_is_silent(monkeypatch, capsys):
    capture_notes(monkeypatch)
    _run(monkeypatch, NOW)                                         # 파일 없음
    with open(config.PCS_STATE_PATH, "w", encoding="utf-8") as f:
        f.write("[1, 2]")
    _run(monkeypatch, NOW + 300)
    with open(config.PCS_STATE_PATH, "w", encoding="utf-8") as f:
        json.dump({"ts": NOW, "pcs": "x"}, f)
    _run(monkeypatch, NOW + 600)
    assert capsys.readouterr().err == ""
    assert selfcheck.pc_round({}, NOW, None) == []


def test_stale_state_file_changes_nothing(monkeypatch):
    capture_notes(monkeypatch)
    _write([_pc("pc-a", reach=False, codes=("down",))], NOW - pcs.STATE_FRESH_S - 1)
    _run(monkeypatch, NOW)
    with open(config.SELFCHECK_STATE_PATH, encoding="utf-8") as f:
        assert json.load(f) == {}


def test_pc_rows_stay_out_of_the_check_snapshot(monkeypatch):
    capture_notes(monkeypatch)
    _write([_pc("pc-a")], NOW)
    _run(monkeypatch, NOW)
    assert selfcheck.latest()["checks"] == []


def test_removed_pc_state_is_forgotten(monkeypatch):
    capture_notes(monkeypatch)
    for t in (0, 300):
        _write([_pc("pc-a", reach=False, codes=("down",))], NOW + t)
        _run(monkeypatch, NOW + t)
    _write([], NOW + 600)
    _run(monkeypatch, NOW + 600)
    with open(config.SELFCHECK_STATE_PATH, encoding="utf-8") as f:
        st = json.load(f)
    assert "pc_up:pc-a" not in st and "pc_up:pc-a" not in st.get("_streak", {})


def test_taken_out_gap_does_not_join_two_separate_observations():
    st = {}
    down = _pc("a", reach=False, codes=("down",))
    selfcheck.pc_round(st, NOW, {"ts": NOW, "pcs": [down]})
    selfcheck.pc_round(st, NOW + 300, {"ts": NOW + 300, "pcs": [_pc("a", reach=False, codes=("off", "down"))]})
    assert "pc_up:a" not in st["_streak"]
    selfcheck.pc_round(st, NOW + 600, {"ts": NOW + 600, "pcs": [down]})
    assert "pc_up:a" not in st                                     # 떨어진 두 관찰은 아직 한 번이다


def test_pc_failure_does_not_stop_the_core_round(monkeypatch, capsys):
    capture_notes(monkeypatch)

    def boom(st, now, data):
        raise RuntimeError("x")
    monkeypatch.setattr(selfcheck, "pc_round", boom)
    _run(monkeypatch, NOW)
    assert "PC 점검 실패" in capsys.readouterr().err
    assert selfcheck.latest()["ts"] == NOW


def test_a_session_pc_with_a_full_disk_rings_at_the_console_disk_limit():
    """세션이 도는 작업자의 디스크(이슈 #20676) — 시험만 돌리는 PC, 관제소 PC, 디스크를 못 잰 표본은 안 센다."""
    def pc(name, used, **kw):
        return {**_pc(name, sample={"load15_core": 0.1, "home_size": 100 << 30, "home_free": (100 - used) << 30}), "jobs": "session", "ssh": "u@h", **kw}
    rows = [pc("a", 86), pc("b", 85), pc("c", 99, jobs="run"), pc("d", 99, ssh="local"), {**_pc("e"), "jobs": "session", "ssh": "u@h"}]
    got = {r["name"]: r for r in selfcheck.pc_results({"ts": NOW, "pcs": rows}, NOW) if r["name"].startswith("pc_disk:")}
    assert {k: r["ok"] for k, r in got.items()} == {"pc_disk:a": False, "pc_disk:b": True}
    assert got["pc_disk:a"]["detail"] == "a 홈 디스크 86% · 남은 14GB"


# ── 트래픽 한도(이슈 #20768) ─────────────────────────────────────────────

GB = 1 << 30
DAY_TITLE, HOUR_TITLE = "이상 · PC lg 오늘 트래픽 한도 넘음", "이상 · PC lg 1시간 트래픽 한도 넘음"


def _capped(now=NOW, *, day=21.3, hour=0.0, cap=20, hour_cap=0, over="hold", at=None, name="lg", **kw):
    return {**_pc(name, **kw), "net_cap_gb": cap, "net_hour_gb": hour_cap, "net_over": over,
            "traffic": {"day": int(day * GB), "hour": int(hour * GB), "at": now if at is None else at}}


def _cap_run(monkeypatch, now, *rows):
    _write(list(rows), now)
    _run(monkeypatch, now)


def _cap_state():
    with open(config.SELFCHECK_STATE_PATH, encoding="utf-8") as f:
        return json.load(f).get("_pc_cap")


@pytest.fixture
def sent(monkeypatch):
    got = capture_notes(monkeypatch)
    notices_to_phone()
    return got


def test_cap_rings_once_a_day_and_again_the_next_day(monkeypatch, sent):
    _cap_run(monkeypatch, NOW, _capped(NOW))
    assert [(n["title"], n["prio"]) for n in sent] == [(DAY_TITLE, 4)]                 # 두 번 세기 없이 첫 관찰에 울린다
    assert sent[0]["body"] == "21.3 / 20 GB — 자정까지 새 일을 안 보낸다(하던 이슈는 이어진다)\n→ 인프라"
    assert sent[0]["url"] == f"{config.OPS_SVC_BASE}/infra/pc"
    _cap_run(monkeypatch, NOW + 300, _capped(NOW + 300))
    _cap_run(monkeypatch, NOW + 600, _capped(NOW + 600, cap=30))                       # 한도를 올려 풀렸다 — 풀림 알림은 없다
    _cap_run(monkeypatch, NOW + 900, _capped(NOW + 900, day=31, cap=30))               # 다시 넘었다
    assert len(sent) == 1
    _cap_run(monkeypatch, NOW + 86400, _capped(NOW + 86400))
    assert [n["title"] for n in sent] == [DAY_TITLE, DAY_TITLE]


def test_both_caps_ring_separately_and_the_hour_cap_rings_once_over_two_crossings(monkeypatch, sent):
    _cap_run(monkeypatch, NOW, _capped(NOW, hour=10.4, hour_cap=10))
    assert [n["title"] for n in sent] == [DAY_TITLE, HOUR_TITLE]
    assert sent[1]["body"] == "10.4 / 10 GB — 최근 1시간의 양이 줄 때까지 새 일을 안 보낸다(하던 이슈는 이어진다)\n→ 인프라"
    for t, hour in ((300, 1.0), (600, 12.0)):
        _cap_run(monkeypatch, NOW + t, _capped(NOW + t, hour=hour, hour_cap=10))
    assert len(sent) == 2
    assert selfcheck.latest()["checks"] == []


def test_alert_only_says_the_work_keeps_going(monkeypatch, sent):
    _cap_run(monkeypatch, NOW, _capped(NOW, over="alert"))
    assert sent[0]["body"] == "21.3 / 20 GB — 알리기만 하기로 해 일은 그대로 간다\n→ 인프라"


def test_unreachable_pc_rings_but_a_set_aside_pc_does_not(monkeypatch, sent):
    _cap_run(monkeypatch, NOW, _capped(NOW, reach=False, codes=("off",)))
    assert sent == [] and _cap_state() is None
    _cap_run(monkeypatch, NOW + 300, _capped(NOW + 300, reach=False, codes=("down",), at=NOW - 3600))
    assert [n["title"] for n in sent if "트래픽" in n["title"]] == [DAY_TITLE]


def test_stale_board_changes_nothing(monkeypatch, sent):
    st = {"_pc_cap": {"gone": {"cap_day": "1970-01-01"}}}
    data = {"ts": NOW - pcs.STATE_FRESH_S - 1, "pcs": [_capped(NOW)]}
    assert selfcheck.pc_cap_round(st, NOW, data) == [] and selfcheck.pc_cap_round(st, NOW, None) == []
    assert st == {"_pc_cap": {"gone": {"cap_day": "1970-01-01"}}} and sent == []


def test_yesterdays_day_sum_does_not_ring_but_the_recent_hour_does(monkeypatch, sent):
    late = int(time.mktime((2026, 12, 28, 23, 59, 30, 0, 0, -1)))
    row = _capped(late + 60, at=late, hour=10.4, hour_cap=10)          # 자정을 막 넘겼고 마지막 표본은 어제다
    assert selfcheck.pc_cap_round({}, late + 60, {"ts": late + 60, "pcs": [row]}) == ["lg:cap_hour"]


def test_failed_send_is_tried_again_next_round(monkeypatch):
    notices_to_phone()
    capture_notes(monkeypatch, ok=False)
    _cap_run(monkeypatch, NOW, _capped(NOW))
    got = capture_notes(monkeypatch)
    _cap_run(monkeypatch, NOW + 300, _capped(NOW + 300))
    _cap_run(monkeypatch, NOW + 600, _capped(NOW + 600))
    assert [n["title"] for n in got] == [DAY_TITLE] and list(_cap_state()) == ["lg"]


def test_send_that_keeps_failing_stops_after_three_tries_a_day(monkeypatch):
    """켠 발송처가 없는 관제소는 늘 실패다 — 다시 보내도 알림함에는 한도마다 하루 한 행이다."""
    notices_to_phone()
    got = capture_notes(monkeypatch, ok=False)
    for i in range(6):
        _cap_run(monkeypatch, NOW + 300 * i, _capped(NOW + 300 * i, hour=10.4, hour_cap=10))
    assert [n["title"] for n in got] == [DAY_TITLE, HOUR_TITLE] * 3
    _cap_run(monkeypatch, NOW + 86400, _capped(NOW + 86400))
    assert len(got) == 7                                                               # 다음 날은 다시 센다
    conn = tracker.connect()
    rows = [(r[0], r[1]) for r in conn.execute("SELECT title, sent FROM notification ORDER BY id")]
    conn.close()
    day, hour = "🔴 PC lg 오늘 트래픽 한도 넘음", "🔴 PC lg 1시간 트래픽 한도 넘음"
    assert rows == [(day, 0), (hour, 0), (day, 0)]


def _at(day, h, m):
    return int(time.mktime((2026, 12, day, h, m, 0, 0, 0, -1)))


def test_hour_cap_rung_before_midnight_waits_an_hour_into_the_new_day(sent):
    st = {}

    def go(now, **kw):
        return selfcheck.pc_cap_round(st, now, {"ts": now, "pcs": [_capped(now, **{"day": 11, "hour": 10.4, "hour_cap": 10, **kw})]})
    assert go(_at(28, 23, 55)) == ["lg:cap_hour"]
    assert go(_at(29, 0, 5)) == go(_at(29, 0, 59)) == []                               # 어제 알린 그 한 시간이다
    assert go(_at(29, 0, 59), day=21.3) == ["lg:cap_day"]                              # 하루 한도는 새 날의 양이라 안 기다린다
    assert go(_at(29, 1, 0)) == ["lg:cap_hour"]


def test_hour_cap_not_rung_yesterday_rings_right_after_midnight(sent):
    now = _at(29, 0, 5)
    st = {"_pc_cap": {"lg": {"cap_hour": "2026-12-27"}}}
    assert selfcheck.pc_cap_round(st, now, {"ts": now, "pcs": [_capped(now, day=1, hour=10.4, hour_cap=10)]}) == ["lg:cap_hour"]


def test_gated_send_counts_as_told(monkeypatch):
    monkeypatch.setattr(notify, "emit_detail", lambda *a, **k: (False, "mute"))
    st = {}
    assert selfcheck.pc_cap_round(st, NOW, {"ts": NOW, "pcs": [_capped(NOW)]}) == ["lg:cap_day"]
    assert list(st["_pc_cap"]["lg"]) == ["cap_day"]


def test_removed_pc_cap_record_is_dropped(monkeypatch, sent):
    _cap_run(monkeypatch, NOW, _capped(NOW))
    _cap_run(monkeypatch, NOW + 300, _capped(NOW + 300, name="a", day=1))
    assert _cap_state() is None


@pytest.mark.parametrize("seen", ["x", [1], {"lg": "x"}, {"lg": {"cap_day": 3}}, {"lg": {"cap_day": ["1970-01-01"]}}, {"lg": {"cap_day": [None, "x"]}}])
def test_garbled_cap_record_does_not_kill_the_round(sent, seen):
    st = {"_pc_cap": seen}
    assert selfcheck.pc_cap_round(st, NOW, {"ts": NOW, "pcs": [_capped(NOW)]}) == ["lg:cap_day"]


@pytest.mark.parametrize("broken", [
    {"traffic": "x"}, {"traffic": {"day": "9", "hour": 0, "at": NOW}}, {"traffic": {"day": 10 ** 400, "hour": 0, "at": NOW}},
    {"traffic": {"day": 99 * GB, "hour": 0, "at": 10 ** 30}}, {"traffic": None}, {"net_cap_gb": "20"}, {"net_cap_gb": True},
])
def test_garbled_board_row_is_skipped_and_the_others_still_ring(sent, broken):
    rows = [{**_capped(NOW, name="a"), "reasons": 5, **broken}, _capped(NOW)]
    assert selfcheck.pc_cap_round({}, NOW, {"ts": NOW, "pcs": rows}) == ["lg:cap_day"]


def test_cap_failure_does_not_stop_the_core_round(monkeypatch, capsys):
    capture_notes(monkeypatch)

    def boom(st, now, data):
        raise RuntimeError("x")
    monkeypatch.setattr(selfcheck, "pc_cap_round", boom)
    _run(monkeypatch, NOW)
    assert "PC 트래픽 점검 실패" in capsys.readouterr().err
    assert selfcheck.latest()["ts"] == NOW
