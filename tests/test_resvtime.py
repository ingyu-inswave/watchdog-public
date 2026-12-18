"""이슈 #20485 3-2 — 예약 때 꼴(`resvtime`) 순수 함수. 날짜는 꼴만 재는 값이라 어느 날이어도 같다."""
import datetime

import pytest

import chatsched
import resvtime

D = "2026-12-18"


@pytest.mark.parametrize("raw,want", [
    ("18:30", "18:30"), ("1830", "18:30"), ("830", "08:30"), ("0005", "00:05"), ("18", "18:00"), ("8", "08:00"),
    ("24:00", None), ("1860", None), ("12345", None), ("a", None), ("", None), (None, None),
])
def test_parse_hm(raw, want):
    assert resvtime.parse_hm(raw) == want


def test_split():
    assert resvtime.split(D) == (D, "08:00")
    assert resvtime.split(f"{D}T18:30") == (D, "18:30")
    assert resvtime.split(f"{D} 18:30") == (D, "18:30")
    assert resvtime.split(f"{D}T1830") == ("", "")
    assert resvtime.split("x") == ("", "")
    assert resvtime.split("") == ("", "")


def test_key_and_due():
    assert resvtime.key(D) == f"{D}T08:00"
    assert resvtime.key("x") == ""
    assert not resvtime.due(D, f"{D}T07:59:59")
    assert resvtime.due(D, f"{D}T08:00:00")
    assert not resvtime.due(f"{D}T18:30", f"{D}T18:29:59")
    assert resvtime.due(f"{D}T18:30", f"{D}T18:30:00")
    assert not resvtime.due("", f"{D}T18:30:00")


def test_ledger_when_short_text():
    assert resvtime.ledger_when(D, "08:00") == D
    assert resvtime.ledger_when(D, "") == D
    assert resvtime.ledger_when(D, "18:30") == f"{D} 18:30"
    assert resvtime.short(D) == "12-18"
    assert resvtime.short(f"{D}T08:00") == "12-18"
    assert resvtime.short(f"{D}T18:30") == "12-18 18:30"
    for delta in range(7):
        day = (datetime.date.fromisoformat(D) + datetime.timedelta(days=delta)).isoformat()
        want = "월화수목금토일"[datetime.date.fromisoformat(day).weekday()]
        assert resvtime.text(day, "18:30") == f"{day[5:]}({want}) 18:30"
    assert resvtime.text(D).endswith(" 08:00")


@pytest.mark.parametrize("now,want", [
    (f"{D}T13:25:00", "13:30"), (f"{D}T13:30:00", "13:40"), (f"{D}T23:55:00", "00:00"), (f"{D}T13:39:59", "13:40"),
])
def test_next_tick(now, want):
    assert resvtime.next_tick(now) == want


def test_parse_when():
    assert resvtime.parse_when(D, "09:00") == (D, "09:00")
    assert resvtime.parse_when(f"{D}T18:30", "09:00") == (D, "18:30")
    assert resvtime.parse_when(f"{D} 18:30", "09:00") == (D, "18:30")
    assert resvtime.parse_when(f"{D}T1830", "09:00") == (D, "18:30")
    assert resvtime.parse_when(f"{D}T8", "09:00") == (D, "08:00")
    assert resvtime.parse_when("2026-02-30", "09:00") is None
    assert resvtime.parse_when(f"{D}T25:00", "09:00") is None
    assert resvtime.parse_when("내일", "09:00") is None
    assert resvtime.parse_when("", "09:00") is None


def test_too_early():
    now = f"{D}T07:30:00"
    assert resvtime.too_early(D, "07:33", now)                 # 3분 — 서버도 거절
    assert not resvtime.too_early(D, "07:34", now)             # 4분 — 서버는 60초를 봐준다
    assert resvtime.too_early(D, "07:34", now, slack=False)    # 창은 잠근다
    assert not resvtime.too_early(D, "07:35", now, slack=False)
    sec = f"{D}T07:30:01"                                      # 초 단위 경계 — 서버 4분 거짓 쪽, 3분 59초 참 쪽
    assert resvtime.too_early(D, "07:34", sec)
    assert resvtime.too_early(D, "07:35", sec, slack=False)


def test_same_values_as_chatsched():
    assert resvtime.EARLY_SEC == chatsched.DUE_MIN_SEC
    assert resvtime.SLACK_SEC == chatsched.DUE_SLACK_SEC
