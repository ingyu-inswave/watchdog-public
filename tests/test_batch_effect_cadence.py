"""효과 측정(#536) 4주 주기 게이트 — 2026-10-16 사용자 결정.

스케줄은 요일만 받아 금요일 슬롯이 매주 오므로, 4주 중 3주는 게이트가 접어야 한다.
날짜는 오늘이 아니라 인자로 준다 — 달력이 흘러도 이 파일의 판정은 같다."""
import datetime as dt

import batch

A = batch._EFFECT_ANCHOR


def test_the_effect_job_points_at_the_cadence_gate():
    assert batch.CATALOG["cut-gate-effect"]["gate"] == "effect_every_4_weeks"
    assert batch.GATES["effect_every_4_weeks"] is batch.effect_every_4_weeks


def test_only_every_fourth_friday_passes():
    got = [batch.effect_every_4_weeks(today=A + dt.timedelta(days=7 * k))[0]
           for k in range(9)]
    assert got == [True, False, False, False, True, False, False, False, True]


def test_a_folded_week_names_the_next_run():
    ok, why = batch.effect_every_4_weeks(today=A + dt.timedelta(days=7))
    assert not ok
    assert (A + dt.timedelta(days=28)).isoformat() in why


def test_a_late_tick_inside_the_run_week_still_passes():
    """서버가 금요일 내내 꺼졌다 주말에 슬롯을 따라잡아도 그 주 안이면 띄운다."""
    assert batch.effect_every_4_weeks(today=A + dt.timedelta(days=30))[0] is True


def test_the_manual_button_always_passes():
    assert batch.effect_every_4_weeks(manual=True, today=A + dt.timedelta(days=7))[0]


def test_the_gate_reads_the_calendar_in_one_place(monkeypatch):
    """`today` 를 안 주면 `_effect_today` 만 읽는다 — 루트 conftest 의 고정이 닿는 자리다."""
    monkeypatch.setattr(batch, "_effect_today", lambda: A + dt.timedelta(days=14))
    assert batch.effect_every_4_weeks()[0] is False
    monkeypatch.setattr(batch, "_effect_today", lambda: A + dt.timedelta(days=56))
    assert batch.effect_every_4_weeks()[0] is True
