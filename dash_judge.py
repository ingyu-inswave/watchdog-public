"""대시보드 판정 — 평소 범위(띠)·바닥값·같은 요일·문턱을 순수 함수로(이슈 #2386 판 1).

`dash_collect` 가 창 29개(0~28)로 묶은 값을 받아 판정 낱말만 돌려준다. 입출력도 시계도 없다.
판정은 반올림 전 값으로 한다 — 표시 자릿수(소수 한 자리)는 렌더 몫이다(결정 판단 53).

「하루」 = 창 0, 「평소」 = 창 1~14(`USUAL`), 같은 요일 = 창 7·14·21·28(`SAME`). 기록이 시작되기 전 창은
0 이 아니라 None(기록 없음)이다(결정 6.7) — 이 모듈은 None 을 세지 않을 뿐 0 으로 바꾸지 않는다.
갈래 순서는 시안 r3 `collect.metric` 을 그대로 옮겼다.
"""
import statistics

import retract

# 문턱은 이 머리 한곳에 둔다
COUNT_FLOOR = 3          # 하루 횟수: 띠 밖으로 이만큼은 벗어나야 주의
RATE_FLOOR = 5.0         # 비율(%p)
MIN_N = 5                # 한 건 시간·비율: 이보다 건이 적은 창은 평소에서 뺀다
MIN_USUAL = 4            # 평소 창이 이보다 적게 남으면 띠가 없다(「평소 표본 적음」)
MIN_SAME = 2             # 같은 요일 값이 이보다 적으면 같은 요일을 쓰지 않는다
REPO_THIN = 10           # 저장소별 기다림: 앞 14일 머지가 이보다 적으면 「평소가 얇다」
QUEUE_FLOOR_MIN = 30     # 머지 큐 기다림 문턱의 바닥(분) — 문턱은 max(이 값, 하루 총 시간 중앙값의 2배)
URGENT_H = 24            # 급함: 결정을 이만큼(시간) 넘게 묵히면 급하다
REPEAT_MIN = 3           # 배치 되풀이 실패: 같은 작업이 24시간에 이만큼 실패하면 주의

USUAL = range(1, 15)
SAME = (7, 14, 21, 28)

# 「살펴볼 것」 순서
RANK = {"urgent": 0, "err": 1, "warn": 2}

_WHY = {("count", "low"): "줄어듦", ("count", "high"): "늘어남", ("time", "high"): "느려짐", ("rate", "high"): "높아짐"}


def median(xs):
    """None 을 뺀 중앙값. 값이 없으면 None."""
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def band_of(vals):
    """평소 범위 — None 을 빼고 줄 세워 가장 낮은 하나와 가장 높은 하나를 뺀 나머지의 범위
    (둘째로 낮은 값 ~ 둘째로 높은 값). 남은 값이 `MIN_USUAL` 미만이면 None."""
    xs = sorted(x for x in vals if x is not None)
    if len(xs) < MIN_USUAL:
        return None
    return (xs[1], xs[-2])


def floor_of(kind, band):
    """바닥값 — 범위 밖으로 이만큼은 벗어나야 주의. 한 건 시간은 띠 위 끝의 절반을 1~5분으로 자른 값이고
    띠가 없으면 5분이다."""
    if kind == "count":
        return COUNT_FLOOR
    if kind == "rate":
        return RATE_FLOOR
    return min(5.0, max(1.0, band[1] * 0.5)) if band else 5.0


def win_value(kind, xs):
    """한 창의 값. 한 건 시간(`time`)은 건들의 중앙값이고 건이 없으면 None. 횟수·비율은 호출 쪽이 이미 셌다."""
    return median(xs)


def metric(kind, bad, v, n=None):
    """한 지표의 판정.

    v: 창 0..28 값(None = 기록 없음). n: 창마다 건수(한 건 시간·비율만 — MIN_N 미만 창은 평소에서 빼고,
    창 0 이 그렇게 적으면 판정하지 않는다). kind ∈ count|time|rate, bad ∈ low|high(나쁜 쪽).

    st: warn(나쁜 쪽으로 바닥값 넘게 범위 밖) · out(범위 밖이지만 주의 아님 — 좋은 쪽, 나쁜 쪽이어도 바닥값 안,
        같은 요일 범위 안) · ok(범위 안) · nocmp(건 없음·표본 적음).
    verdict: 화면 낱말 — warn · above|below(out 의 위치) · ok · nocmp.
    """
    def ok_win(i):
        return n is None or (n[i] or 0) >= MIN_N

    usual_i = [i for i in USUAL if v[i] is not None and ok_win(i)]
    dropped = [i for i in USUAL if v[i] is not None and not ok_win(i)]
    missing = [i for i in USUAL if v[i] is None and (n is None or n[i] is None)]
    vals = [v[i] for i in usual_i]
    b = band_of(vals)
    m = median(vals)
    f = floor_of(kind, b)
    out = {"kind": kind, "bad": bad, "v": list(v[:15]), "n": None if n is None else list(n[:15]),
           "band": b, "med": m, "used": len(usual_i), "dropped": len(dropped), "missing": len(missing),
           "floor": f, "excluded": dropped}
    same_rng = None
    if kind == "count":
        same = [{"i": i, "v": v[i]} for i in SAME]
        sv = [x["v"] for x in same if x["v"] is not None]
        same_rng = [min(sv), max(sv)] if len(sv) >= MIN_SAME else None
        out.update(same=same, same_n=len(sv), same_rng=same_rng, same_med=median(sv))
    v0 = v[0]
    pos = excess = None
    if v0 is not None and b:
        pos = "above" if v0 > b[1] else "below" if v0 < b[0] else "in"
        excess = v0 - b[1] if pos == "above" else b[0] - v0 if pos == "below" else 0
    out["pos"], out["excess"] = pos, excess
    out["ratio"] = v0 / m if (v0 is not None and m) else None
    if v0 is None:
        st, why = "nocmp", ("기록 없음" if n is None or n[0] is None else "건 없음")
    elif n is not None and (n[0] or 0) < MIN_N:
        st, why = "nocmp", f"건 {n[0] or 0}개뿐"
    elif b is None:
        st, why = "nocmp", "평소 표본 적음"
    elif pos == "in":
        st, why = "ok", ""
    else:
        bad_side = (pos == "below") if bad == "low" else (pos == "above")
        if not bad_side:
            st, why = "out", "나쁜 쪽 아님"
        elif excess < f:
            st, why = "out", "바닥값 안"
        elif same_rng and ((bad == "low" and same_rng[0] - v0 < f) or (bad == "high" and v0 - same_rng[1] < f)):
            st, why = "out", "같은 요일 범위 안"
        else:
            st, why = "warn", _WHY[(kind, bad)]
    out["st"], out["why"] = st, why
    out["verdict"] = pos if st == "out" else st
    return out


def queue_verdict(items, total_med):
    """머지 큐 — (warn|ok, 문턱 분). 문턱은 max(QUEUE_FLOOR_MIN, 2 * 하루 총 시간 중앙값).
    가장 오래 기다린 건(`waited_min`)이 문턱을 넘으면 warn."""
    thr = max(QUEUE_FLOOR_MIN, 2 * total_med) if total_med is not None else QUEUE_FLOOR_MIN
    oldest = max((it["waited_min"] for it in items), default=None)
    return ("warn" if oldest is not None and oldest > thr else "ok"), thr


def session_counts(states):
    """세션 상태 맵 {id: state} → 갈래별 셈(결정 판단 62). working·busy 는 일하는 중, 그 밖은 알 수 없음. `still` 은 묻지 않고 멈춘 것이다(이슈 #20698)."""
    c = {"working": 0, "blocked": 0, "still": 0, "machine": 0, "failed": 0, "done": 0, "unknown": 0}
    for s in states.values():
        key = "working" if s in ("working", "busy") else s if s in ("blocked", "still", "machine", "failed", "done") else "unknown"
        c[key] += 1
    return c


def session_verdict(counts, age_s):
    """세션 줄 — 상태 맵이 낡았거나 없으면 err(확인 못 함), blocked·failed 가 있으면 warn, 아니면 ok."""
    if age_s is None or age_s > retract.AGENTS_FRESH_S:
        return "err"
    return "warn" if counts.get("blocked", 0) + counts.get("failed", 0) >= 1 else "ok"


def repeat_jobs(rows):
    """배치 되풀이 실패 — n 이 `REPEAT_MIN` 이상인 작업만, 횟수 많은 순."""
    return sorted((r for r in rows if r["n"] >= REPEAT_MIN), key=lambda r: -r["n"])
