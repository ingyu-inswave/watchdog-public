"""한 줄 풀기 `mineline.parse` 시험(이슈 #20152 판 2) — 사례 표는 `tests/mineline_cases.py`(node 대조와 같이 쓴다)."""
from datetime import date

import pytest

import mineline
from mineline_cases import CASES, NAMES, TODAY


@pytest.mark.parametrize("text,lit,key,want", CASES)
def test_cases(text, lit, key, want):
    assert mineline.parse(text, NAMES, date.fromisoformat(TODAY), lit)[key] == want


def test_raw_pieces():
    r = mineline.parse("#가나은행 ~금 18:00 전화", NAMES, date.fromisoformat(TODAY))
    assert r["raw"] == {"proj": "#가나은행", "due": "~금 18:00"}
    assert r["time"] == "18:00"


def test_today_weekday_is_today():
    r = mineline.parse("~금 전화", NAMES, date(2026, 12, 11))
    assert r["due"] == "2026-12-11"


def test_long_name_and_tag_stay_text():
    x = "#" + "가" * 41
    r = mineline.parse(x + " 일", NAMES, date.fromisoformat(TODAY))
    assert r["proj"] == ""
    assert mineline.NOT_TAG.format(x=x) in r["notes"]
    assert r["title"] == x + " 일"


def test_week_raw_piece():
    r = mineline.parse("~매주 월,목 18:00 보고", NAMES, date.fromisoformat(TODAY))
    assert r["raw"] == {"due": "~매주 월,목 18:00"}
    assert r["time"] == "18:00"
    assert r["rec"] == "월목"


def test_week_on_thursday_is_today():
    r = mineline.parse("~매주 목 보고", NAMES, date(2026, 12, 10))
    assert r["due"] == "2026-12-10"


def test_week_lone_comma_word_is_text():
    # 다음 낱말이 쉼표뿐이면 요일이 아니다 — 그 낱말을 먹지 않고 「~매주」는 글로 남는다
    r = mineline.parse("~매주 , 보고", NAMES, date.fromisoformat(TODAY))
    assert (r["due"], r["rec"], r["title"]) == ("", "", "~매주 , 보고")
