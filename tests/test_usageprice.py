"""usageprice — 모델 단가표·덮기·셈(이슈 #20436 판 2)."""
import pytest

import sitecfg
import usageprice
from usageprice import Rate

DAY = "2026-12-15"
MILLION = 1e6


def test_opus_5_5_한_몫씩_백만_토큰():
    got = usageprice.parts("claude-opus-5-5", DAY, MILLION, MILLION, MILLION, MILLION, MILLION)
    assert got == pytest.approx((17, 0.2, 20))


def test_sonnet_5_5_는_opus_5_5_의_절반():
    opus = usageprice.parts("claude-opus-5-5", DAY, MILLION, MILLION, MILLION, MILLION, MILLION)
    sonnet = usageprice.parts("claude-sonnet-5-5", DAY, MILLION, MILLION, MILLION, MILLION, MILLION)
    assert sonnet == pytest.approx(tuple(x / 2 for x in opus))


def test_haiku_5_5_는_프롬프트_10만을_넘으면_출력이_다섯_배():
    low = usageprice.parts("claude-haiku-5-5", DAY, 0, 0, 0, 0, MILLION)
    high = usageprice.parts("claude-haiku-5-5", DAY, 0, 0, 0, 0, MILLION, over100k=True)
    assert low[2] == pytest.approx(0.5)
    assert high[2] == pytest.approx(2.5)


def test_넘는_단가가_없는_모델은_over100k_여도_같은_값():
    a = usageprice.parts("claude-opus-5-5", DAY, MILLION, 0, 0, 0, 0)
    b = usageprice.parts("claude-opus-5-5", DAY, MILLION, 0, 0, 0, 0, over100k=True)
    assert a == b


def test_빠른_모드는_모든_몫이_두_배():
    std = usageprice.parts("claude-opus-5-5", DAY, MILLION, MILLION, MILLION, MILLION, MILLION)
    fast = usageprice.parts("claude-opus-5-5", DAY, MILLION, MILLION, MILLION, MILLION, MILLION, fast=True)
    assert usageprice.FAST_X == 2
    assert fast == pytest.approx(tuple(x * 2 for x in std))


def test_모르는_모델은_None():
    assert usageprice.rate("claude-opus-9", DAY) is None
    assert usageprice.parts("claude-opus-9", DAY, 1, 1, 1, 1, 1) is None


def test_canon():
    assert usageprice.canon("claude-haiku-4-5-20251001") == "claude-haiku-4-5"
    assert usageprice.canon("claude-opus-5-5[1m]") == "claude-opus-5-5"
    assert usageprice.canon("claude-opus-5-5") == "claude-opus-5-5"


def test_family():
    assert usageprice.family("claude-opus-5-5[1m]") == "opus"
    assert usageprice.family("claude-sonnet-4-6") == "sonnet"
    assert usageprice.family("claude-haiku-4-5-20251001") == "haiku"
    assert usageprice.family("claude-fable-5-2") == "fable"
    assert usageprice.family("claude-mythos-5") == "mythos"
    assert usageprice.family("gpt-9") == "gpt-9"


def test_5_6_두_모델의_단가():
    # 공식 표(2026-12-22 확인) — 5.5 와 같은 값이다(이슈 #20616)
    assert usageprice.rate("claude-opus-5-6", DAY) == Rate(4, 5, 8, 0.20, 20)
    assert usageprice.rate("claude-opus-5-6[1m]", DAY) == Rate(4, 5, 8, 0.20, 20)
    assert usageprice.rate("claude-sonnet-5-6", DAY) == Rate(2, 2.5, 4, 0.10, 10)
    # 빠른 모드 공식 단가는 입력 8, 출력 40
    fast = usageprice.parts("claude-opus-5-6", DAY, MILLION, 0, 0, 0, MILLION, fast=True)
    assert fast == pytest.approx((8, 0, 40))


def test_이름은_완전_일치만_찾는다():
    # opus-5 가 opus-5-5 에 걸리면 안 된다
    assert usageprice.rate("claude-opus-5", DAY) == Rate(5, 6.25, 10, 0.5, 25)
    assert usageprice.rate("claude-opus-5-5", DAY) == Rate(4, 5, 8, 0.2, 20)
    assert usageprice.rate("claude-opus-5-7", DAY) is None          # 아직 없는 이름이 앞 버전 값을 빌리지 않는다
    assert usageprice.rate("claude-sonnet-5", DAY).cr == pytest.approx(0.2)
    assert usageprice.rate("claude-sonnet-5-5", DAY).cr == pytest.approx(0.1)


def test_시작일은_day_이하에서_가장_늦은_행(monkeypatch):
    old, new = Rate(1, 1, 1, 1, 1), Rate(2, 2, 2, 2, 2)
    monkeypatch.setattr(usageprice, "PRICES",
                        (("claude-x-1", "", old, None), ("claude-x-1", "2027-01-01", new, None)))
    assert usageprice.rate("claude-x-1", "2026-12-31") == old
    assert usageprice.rate("claude-x-1", "2027-01-01") == new


@pytest.fixture
def site(monkeypatch):
    """`sitecfg.get("usage.prices")` 를 대역으로 바꾼다."""
    box = {}
    real = sitecfg.get

    def fake(dotted, default=None):
        if dotted == "usage.prices":
            return box.get("prices", default)
        return real(dotted, default)

    monkeypatch.setattr(sitecfg, "get", fake)
    return box


GOOD = {"input": 1, "cache_write_5m": 2, "cache_write_1h": 3, "cache_read": 0.5, "output": 9}


def test_사이트_덮기로_새_모델이_값을_얻는다(site):
    site["prices"] = {"claude-newbie-1": GOOD}
    assert usageprice.rate("claude-newbie-1", DAY) == Rate(1, 2, 3, 0.5, 9)
    assert usageprice.rate("claude-newbie-1", "1999-01-01", over100k=True) == Rate(1, 2, 3, 0.5, 9)
    assert usageprice.problems() == []


def test_덮기는_코드_표_값도_이긴다(site):
    site["prices"] = {"claude-haiku-5-5[1m]": GOOD}
    assert usageprice.rate("claude-haiku-5-5", DAY, over100k=True) == Rate(1, 2, 3, 0.5, 9)


def test_다섯이_다_없으면_무시하고_까닭을_말한다(site):
    bad = {k: v for k, v in GOOD.items() if k != "output"}
    site["prices"] = {"claude-newbie-1": bad, "claude-neg-1": {**GOOD, "input": -1},
                      "claude-str-1": {**GOOD, "input": "1"}, "claude-ok-1": GOOD}
    assert usageprice.rate("claude-newbie-1", DAY) is None
    assert usageprice.rate("claude-neg-1", DAY) is None
    assert usageprice.rate("claude-str-1", DAY) is None
    assert usageprice.rate("claude-ok-1", DAY) is not None
    probs = usageprice.problems()
    assert len(probs) == 3
    for name in ("claude-newbie-1", "claude-neg-1", "claude-str-1"):
        assert any(name in p for p in probs)


def test_못_쓰는_덮기는_코드_표로_돌아간다(site):
    site["prices"] = {"claude-opus-5-5": {**GOOD, "output": None}}
    assert usageprice.rate("claude-opus-5-5", DAY) == Rate(4, 5, 8, 0.2, 20)
    assert any("claude-opus-5-5" in p for p in usageprice.problems())


def test_표가_아닌_덮기는_통째로_무시하고_까닭을_말한다(site):
    site["prices"] = "oops"
    assert usageprice.rate("claude-opus-5-5", DAY) is not None
    assert usageprice.problems()
