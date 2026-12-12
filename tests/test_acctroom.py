"""계정 여유 스냅숏(이슈 #20259 설계 4.1) — 쓰기 꼴, 읽기 판정(활성 계정·초기화·낡음·꼴 깨짐)."""
import datetime
import json
import os
import time

import pytest

import acctroom
import config


def _acct(name, pct, *, active=False, resets_at=None):
    return {"name": name, "weekly_pct": pct, "resets_at": resets_at, "active": active}


def _iso(hours):
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours)).isoformat()


def test_room_path_is_isolated(tmp_path):
    assert config.ACCT_ROOM_PATH.startswith(str(tmp_path))


def test_missing_file_reads_none():
    assert acctroom.read() is None


def test_active_account_is_judged_even_when_others_have_room():
    acctroom.publish([_acct("a1", 95, active=True), _acct("a2", 10)])
    pct, name, age = acctroom.read()
    assert (pct, name) == (95, "a1") and 0 <= age < 5


def test_without_active_mark_the_roomiest_account_is_judged():
    acctroom.publish([_acct("a1", 95), _acct("a2", 40)])
    assert acctroom.read()[:2] == (40, "a2")


def test_passed_reset_counts_as_zero_and_future_reset_keeps_value():
    acctroom.publish([_acct("a1", 99, active=True, resets_at=_iso(-1))])
    assert acctroom.read()[:2] == (0, "a1")
    acctroom.publish([_acct("a1", 99, active=True, resets_at=_iso(5))])
    assert acctroom.read()[:2] == (99, "a1")


def test_unknown_pct_account_is_left_out():
    acctroom.publish([_acct("a1", None, active=True)])
    assert acctroom.read() is None
    acctroom.publish([_acct("a1", None), _acct("a2", 70)])
    assert acctroom.read()[:2] == (70, "a2")


def test_stale_or_future_snapshot_reads_none():
    t = time.time()
    acctroom.publish([_acct("a1", 99, active=True)], now=t - acctroom.STALE_S - 1)
    assert acctroom.read(now=t) is None
    assert acctroom.read(now=t - 60) is not None
    acctroom.publish([_acct("a1", 99, active=True)], now=t + 120)
    assert acctroom.read(now=t) is None


def test_broken_file_reads_none():
    os.makedirs(os.path.dirname(config.ACCT_ROOM_PATH), exist_ok=True)
    for raw in ("{", "[]", '{"ts": "x", "accounts": []}', '{"ts": 1, "accounts": {}}'):
        with open(config.ACCT_ROOM_PATH, "w", encoding="utf-8") as f:
            f.write(raw)
        assert acctroom.read() is None, raw


def test_publish_filters_rows_and_leaves_no_temp_file():
    n = acctroom.publish([_acct("a1", 130, active=True), {"name": "", "weekly_pct": 5}, "junk", _acct("a2", "x")])
    with open(config.ACCT_ROOM_PATH, encoding="utf-8") as f:
        data = json.load(f)
    assert n == 2 and isinstance(data["ts"], int)
    assert data["accounts"] == [{"name": "a1", "weekly_pct": 100, "resets_at": None, "active": True},
                                {"name": "a2", "weekly_pct": None, "resets_at": None, "active": False}]
    assert [p for p in os.listdir(os.path.dirname(config.ACCT_ROOM_PATH)) if p.endswith(".tmp")] == []


def test_publish_failure_leaves_no_temp_file(monkeypatch):
    """쓰다 실패하면 임시 파일을 지우고 예외를 올린다 — 있던 스냅숏은 그대로다."""
    acctroom.publish([_acct("a1", 40, active=True)])

    def _boom(*a, **k):
        raise OSError("디스크가 찼다")
    monkeypatch.setattr(acctroom.json, "dump", _boom)
    with pytest.raises(OSError):
        acctroom.publish([_acct("a1", 99, active=True)])
    d = os.path.dirname(config.ACCT_ROOM_PATH)
    assert [n for n in os.listdir(d) if n.endswith(".tmp")] == []
    assert acctroom.read()[:2] == (40, "a1")


def _raw():
    with open(config.ACCT_ROOM_PATH, encoding="utf-8") as f:
        return json.load(f)


def test_publish_without_new_kwargs_writes_old_shape():
    acctroom.publish([_acct("a1", 50, active=True)])
    assert set(_raw()) == {"ts", "accounts"}


def test_publish_new_fields_round_trip():
    acctroom.publish([_acct("a1", 50, active=True) | {"session_pct": 30, "session_resets_at": _iso(2), "at": 123}],
                     switch_pct=95, next_name="a2", switched_at=1000)
    data = _raw()
    assert (data["switch_pct"], data["next"], data["switched_at"]) == (95, "a2", 1000)
    row = data["accounts"][0]
    assert row["session_pct"] == 30 and row["at"] == 123 and isinstance(row["session_resets_at"], str)


def test_bad_new_fields_are_dropped():
    acctroom.publish([_acct("a1", 50, active=True) | {"session_pct": "x", "session_resets_at": 5, "at": True}],
                     switch_pct=True, next_name=7, switched_at="x")
    data = _raw()
    row = data["accounts"][0]
    assert row.get("session_pct") is None and row.get("session_resets_at") is None and row.get("at") is None
    assert (data["switch_pct"], data["next"], data["switched_at"]) == (0, "", 0)


def _two(switch_pct, next_name):
    acctroom.publish([_acct("a1", 99, active=True), _acct("a2", 10)], switch_pct=switch_pct, next_name=next_name)


def test_read_judges_next_when_autoswitch_on():
    _two(95, "a2")
    assert acctroom.read()[:2] == (10, "a2")


def test_read_ignores_next_when_autoswitch_off():
    _two(0, "a2")
    assert acctroom.read()[:2] == (99, "a1")


def test_read_ignores_unknown_next():
    _two(95, "zz")
    assert acctroom.read()[:2] == (99, "a1")


def test_read_takes_the_roomier_of_active_and_next():
    """바꿀 계정이 활성 계정보다 더 썼으면 활성 계정으로 판정한다 — 전환은 활성 계정이 기준에 닿아야 일어난다(최종 리뷰 I1)."""
    acctroom.publish([_acct("a1", 10, active=True), _acct("a2", 88)], switch_pct=95, next_name="a2")
    assert acctroom.read()[:2] == (10, "a1")
    acctroom.publish([_acct("a1", 50, active=True), _acct("a2", 50)], switch_pct=95, next_name="a2")
    assert acctroom.read()[:2] == (50, "a1")                  # 같으면 쓰는 계정 이름을 댄다


def test_read_next_applies_reset_and_falls_back_on_unknown_pct():
    acctroom.publish([_acct("a1", 99, active=True), _acct("a2", 80, resets_at=_iso(-1))], switch_pct=95, next_name="a2")
    assert acctroom.read()[:2] == (0, "a2")
    acctroom.publish([_acct("a1", 99, active=True), _acct("a2", None)], switch_pct=95, next_name="a2")
    assert acctroom.read()[:2] == (99, "a1")


def test_active_reports_both_windows_and_reset():
    acctroom.publish([_acct("a1", 97, active=True, resets_at=_iso(-1)) | {"session_pct": 40, "session_resets_at": _iso(3)},
                      _acct("a2", 10)], switch_pct=95, next_name="a2", switched_at=1000)
    assert acctroom.active() == {"name": "a1", "weekly": 0, "session": 40, "switch_pct": 95, "switched_at": 1000}


def test_active_none_when_stale_or_no_active_row():
    assert acctroom.active() is None
    t = time.time()
    acctroom.publish([_acct("a1", 50, active=True)], now=t - acctroom.STALE_S - 1)
    assert acctroom.active(now=t) is None
    acctroom.publish([_acct("a1", 50), _acct("a2", 10)])
    assert acctroom.active() is None
    with open(config.ACCT_ROOM_PATH, "w", encoding="utf-8") as f:
        f.write("{")
    assert acctroom.active() is None
