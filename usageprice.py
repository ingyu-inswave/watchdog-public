"""usageprice — 모델 단가표와 금액 셈(이슈 #20436 판 2, 설계서 3절).

금액은 저장하지 않고 읽을 때 곱한다 — 단가가 바뀌어도 센 토큰은 그대로 두고 다시 곱하면 된다.
모르는 모델은 0달러로 내지 않고 `None` 을 낸다(부르는 쪽이 합계에 「적어도」 를 단다).

- 단가는 달러 / 100만 토큰이다. 모델 이름은 `canon` 뒤 **완전 일치**로만 찾는다(`opus-5` 가 `opus-5-5` 에 걸리면 안 된다).
- 같은 모델의 행이 여럿이면 `day` 이하에서 가장 늦은 시작일의 행을 쓴다(`''` 은 처음부터).
- 사이트 설정 `[usage.prices.<모델>]` 이 코드 표를 덮는다 — 다섯 항목이 모두 0 이상의 수일 때만 쓰고, 덮으면 날짜와
  10만 구분 없이 그 값 하나다. 못 쓰는 항목은 코드 표로 돌아가고 `problems()` 가 까닭을 말한다.
- 빠른 모드(`fast`)는 표준 단가의 두 배다(공식 표: opus 5.6·5.5 8/40, fable 5.2 16/80).
- haiku 5.5 는 프롬프트(입력 + 캐시 쓰기 + 캐시 읽기)가 10만 토큰을 넘으면 다섯 배 단가라 `over100k` 로 부른다.
"""
import re
from typing import NamedTuple

import sitecfg


class Rate(NamedTuple):
    """달러 / 100만 토큰."""
    inp: float
    cw5: float      # 5분 캐시 쓰기
    cw1h: float     # 1시간 캐시 쓰기
    cr: float       # 캐시 읽기
    out: float


FAST_X = 2

# (모델, 이 날부터 'YYYY-MM-DD' 또는 '', 단가, 프롬프트 10만 초과 단가 또는 None)
PRICES = (
    ("claude-fable-5-2", "", Rate(8, 10, 16, 0.20, 40), None),
    ("claude-mythos-5-2", "", Rate(8, 10, 16, 0.20, 40), None),
    ("claude-fable-5-1", "", Rate(10, 12.5, 20, 0.25, 50), None),
    ("claude-mythos-5-1", "", Rate(10, 12.5, 20, 0.25, 50), None),
    ("claude-fable-5", "", Rate(10, 12.5, 20, 1, 50), None),
    ("claude-mythos-5", "", Rate(10, 12.5, 20, 1, 50), None),
    ("claude-opus-5-6", "", Rate(4, 5, 8, 0.20, 20), None),
    ("claude-opus-5-5", "", Rate(4, 5, 8, 0.20, 20), None),
    ("claude-opus-5", "", Rate(5, 6.25, 10, 0.50, 25), None),
    ("claude-opus-4-8", "", Rate(5, 6.25, 10, 0.50, 25), None),
    ("claude-opus-4-7", "", Rate(5, 6.25, 10, 0.50, 25), None),
    ("claude-opus-4-6", "", Rate(5, 6.25, 10, 0.50, 25), None),
    ("claude-opus-4-5", "", Rate(5, 6.25, 10, 0.50, 25), None),
    ("claude-opus-4-1", "", Rate(15, 18.75, 30, 1.5, 75), None),
    ("claude-opus-4", "", Rate(15, 18.75, 30, 1.5, 75), None),
    ("claude-sonnet-5-6", "", Rate(2, 2.5, 4, 0.10, 10), None),
    ("claude-sonnet-5-5", "", Rate(2, 2.5, 4, 0.10, 10), None),
    ("claude-sonnet-5", "", Rate(2, 2.5, 4, 0.20, 10), None),
    ("claude-sonnet-4-6", "", Rate(3, 3.75, 6, 0.30, 15), None),
    ("claude-sonnet-4-5", "", Rate(3, 3.75, 6, 0.30, 15), None),
    ("claude-sonnet-4", "", Rate(3, 3.75, 6, 0.30, 15), None),
    ("claude-haiku-5-5", "", Rate(0.10, 0.125, 0.20, 0.01, 0.50), Rate(0.50, 0.625, 1, 0.05, 2.50)),
    ("claude-haiku-4-5", "", Rate(1, 1.25, 2, 0.10, 5), None),
)

FAMILIES = ("opus", "sonnet", "haiku", "fable", "mythos")

# 사이트 설정 항목 이름 → Rate 칸 순서
_SITE_KEYS = ("input", "cache_write_5m", "cache_write_1h", "cache_read", "output")

_CONTEXT_TAG = re.compile(r"\[[^\]]*\]$")       # 끝의 `[1m]` 꼴
_DATE_TAIL = re.compile(r"-\d{8}$")             # 끝의 `-20251001` 꼴


def canon(model):
    """끝의 `[1m]` 꼴과 `-YYYYMMDD` 를 뗀다."""
    name = _CONTEXT_TAG.sub("", (model or "").strip())
    return _DATE_TAIL.sub("", name)


def family(model):
    """opus·sonnet·haiku·fable·mythos. 모르면 canon 그대로."""
    name = canon(model)
    lowered = name.lower()
    for fam in FAMILIES:
        if fam in lowered:
            return fam
    return name


def _number(value):
    """0 이상의 수만 받는다(bool 은 수로 치지 않는다)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def _site_overrides():
    """사이트 설정의 덮기를 읽는다. (쓸 수 있는 {canon 모델: Rate}, 못 쓴 까닭 목록)."""
    raw = sitecfg.get("usage.prices")
    if raw is None:
        return {}, []
    if not isinstance(raw, dict):
        return {}, ["[usage.prices] 가 표가 아니라 통째로 무시했다"]
    usable, problems = {}, []
    for model, item in raw.items():
        if not isinstance(item, dict):
            problems.append(f"{model}: 표가 아니라 무시했다")
            continue
        bad = [key for key in _SITE_KEYS if not _number(item.get(key))]
        if bad:
            problems.append(f"{model}: {', '.join(bad)} 가 0 이상의 수가 아니라 무시했다(코드 표를 쓴다)")
            continue
        usable[canon(model)] = Rate(*(item[key] for key in _SITE_KEYS))
    return usable, problems


def problems():
    """사이트 덮기를 못 쓴 까닭 목록(없으면 빈 목록)."""
    return _site_overrides()[1]


def _from_table(name, day, over100k):
    """코드 표에서 name 의 행 가운데 day 이하의 가장 늦은 시작일 것."""
    best = None
    for model, since, base, big in PRICES:
        if model != name or since > day:
            continue
        if best is None or since >= best[0]:
            best = (since, base, big)
    if best is None:
        return None
    _since, base, big = best
    return big if (over100k and big is not None) else base


def rate(model, day, over100k=False):
    """그 날의 단가. 모르는 모델이면 None."""
    name = canon(model)
    override = _site_overrides()[0].get(name)
    if override is not None:
        return override
    return _from_table(name, day, over100k)


def apply_rate(found, inp, cw5, cw1h, cr, out, *, fast=False):
    """주어진 단가로 (새로 싣기 = 입력 + 캐시 쓰기, 되읽기, 쓰기) 달러. `parts` 와 칸 계산이 같은 식을 쓴다."""
    load = (inp * found.inp + cw5 * found.cw5 + cw1h * found.cw1h) / 1e6
    reread = cr * found.cr / 1e6
    write = out * found.out / 1e6
    mult = FAST_X if fast else 1
    return (load * mult, reread * mult, write * mult)


def parts(model, day, inp, cw5, cw1h, cr, out, *, over100k=False, fast=False):
    """(새로 싣기 = 입력 + 캐시 쓰기, 되읽기, 쓰기) 달러. 모르는 모델이면 None."""
    found = rate(model, day, over100k)
    if found is None:
        return None
    return apply_rate(found, inp, cw5, cw1h, cr, out, fast=fast)
