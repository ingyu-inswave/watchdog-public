"""이동 기록 읽기(이슈 #20060·#20671) — `ops.log` 의 `GET /fresh … move=` 줄을 읽어 화면·길·이동 방식마다 센다. 읽기만 한다.

부르는 곳은 둘이다. 손으로 재는 도구 `tests/live/nav_report.py` 와, 화면이 느려지면 알리는 자체 점검(`selfcheck.speed_round`)이다.
줄 꼴의 정본은 `changes.move_mark` 이고, 낱말이 갈리면 `tests/test_navlog.py` 가 진다. 관제소 모듈을 import 하지 않는다 —
라이브 로그만 읽는 도구가 이 파일 하나로 돈다.
"""
import math
import re
import statistics

_LINE = re.compile(r"^(\d{4}-\d\d-\d\d) (?P<at>\S+) GET /fresh hdr_token=[YN] -> \d{3}(?P<tail>.*)$")
_MOVE = re.compile(r"(?:^| )move=(\S+)")
_MARK = re.compile(r"^page:([a-z]+),how:((?:slot-)?(?:open|back|reload|auto)|slot|slot-wake|stage-(?:open|back|tab|lost)),bf:([01]),paint:(\d+|-),ttfb:(\d+|-)(?:,live:(\d{1,2}))?$")


# 사람이 새로 열어 서버가 문서를 새로 보낸 이동 — 첫 바이트가 곧 기다린 시간이다. 되돌아가기와 스스로 다시 받기(`auto`)는 뺀다.
SERVED_HOWS = frozenset(("open", "reload", "slot-open", "slot-reload", "slot-wake", "stage-open"))


def served(rec):
    """새로 연 이동인가 — 여는 꼴이 `SERVED_HOWS` 이고 첫 바이트를 쟀다."""
    return rec["how"] in SERVED_HOWS and rec["ttfb"] is not None


def _ms(v):
    return None if v == "-" else int(v)


def parse(line):
    """줄 하나 → dict(`day, at, page, how, bf, paint, ttfb, way, headless`) 또는 None(재는 줄이 아니거나 `bad`). at 은 `HH:MM:SS`."""
    m = _LINE.match(line.rstrip("\n"))
    if not m:
        return None
    tail = m.group("tail")
    mv = _MOVE.search(tail)
    if not mv:
        return None
    k = _MARK.match(mv.group(1))
    if not k:
        return None
    rec = {"day": m.group(1), "at": m.group("at"), "page": k.group(1), "how": k.group(2), "bf": int(k.group(3)),
           "paint": _ms(k.group(4)), "ttfb": _ms(k.group(5)),
           "way": "relay" if " via=relay" in tail else "local", "headless": " ua=headless" in tail}
    if k.group(6) is not None:                           # 꼬리 live(판 3, stage-* 줄만 — 서버가 다른 줄엔 안 단다) — 없으면 키도 없다
        if not rec["how"].startswith("stage-"):
            return None
        rec["live"] = int(k.group(6))
    return rec


def p90(vals):
    """가까운 순위 p90 — `sorted(v)[ceil(0.9*n)-1]`. 비면 None."""
    if not vals:
        return None
    v = sorted(vals)
    return v[math.ceil(0.9 * len(v)) - 1]


def _med(vals):
    return statistics.median(vals) if vals else None


def summarize(recs):
    """(page, way, how, bf) 마다 건수·중앙값·p90 — 그 차례 오름차순."""
    groups = {}
    for r in recs:
        groups.setdefault((r["page"], r["way"], r["how"], r["bf"]), []).append(r)
    out = []
    for (page, way, how, bf), rs in sorted(groups.items()):
        paint = [r["paint"] for r in rs if r["paint"] is not None]
        ttfb = [r["ttfb"] for r in rs if r["ttfb"] is not None]
        out.append({"page": page, "way": way, "how": how, "bf": bf, "n": len(rs),
                    "paint_med": _med(paint), "paint_p90": p90(paint),
                    "ttfb_med": _med(ttfb), "ttfb_p90": p90(ttfb)})
    return out


def live_dist(recs):
    """`stage-open·back·tab` 줄의 live(살아 있는 칸 수) 분포 `{live: 건수}` — `stage-lost` 줄(버려지기 전 마지막 값)과 live 없는 줄은 뺀다."""
    out = {}
    for r in recs:
        if r["how"].startswith("stage-") and r["how"] != "stage-lost" and r.get("live") is not None:
            out[r["live"]] = out.get(r["live"], 0) + 1
    return dict(sorted(out.items()))


def live_summary(recs):
    """칸 상한 고침 근거 한 줄 — `stage-lost` 수와 그 줄들의 최소 live(없으면 `-`). 규칙: lost 0 이면 8 그대로, 있으면 최소 live - 2(하한 4)."""
    lost = [r.get("live") for r in recs if r["how"] == "stage-lost"]
    seen = [v for v in lost if v is not None]
    return f"stage-lost {len(lost)}, 최소 live {min(seen) if seen else '-'}"


def _secs(at):
    """`HH:MM:SS` → 하루 안의 초, 꼴이 틀리면 None."""
    try:
        h, m, s = (int(x) for x in at.split(":"))
    except (AttributeError, ValueError):
        return None
    return h * 3600 + m * 60 + s


def pairs(recs, how="stage-back", gap_s=1):
    """한 손짓이 두 단계를 걷었나(판단 49·54) — `how` 줄을 차례대로 보아 같은 길(local/relay)·같은 날의 잇단 두 줄이 `gap_s` 초 안이면
    짝 하나로 센다(짝이 된 둘째 줄은 다음 짝에 다시 쓰지 않는다). 로그 눈금이 1초라 0 이면 「500ms 안 두 줄」도 0 이다. 자정 넘김은 안 본다.
    다른 how 줄은 건너뛰고 잇는다(「stage-back, stage-open, stage-back」이 1초 안이면 앞뒤 두 back 이 짝이다). 로그에 기기 구분이 없어
    같은 길이면 다른 기기의 두 줄도 짝이 된다 — 0 이 아닌 값은 그 둘을 걸러 읽는다."""
    n, prev = 0, {}
    for r in recs:
        if r.get("how") != how:
            continue
        t, k = _secs(r.get("at")), (r.get("way"), r.get("day"))
        p = prev.get(k)
        if p is not None and t is not None and 0 <= t - p <= gap_s:
            n += 1
            prev.pop(k)
            continue
        prev[k] = t
    return n


def load(path, since=None, until=None, headless=False):
    """로그를 읽어 재는 줄만 — 날(양끝 포함)과 headless 로 거른다."""
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "move=" not in line:                      # 열에 아홉은 재는 줄이 아니다 — 정규식을 안 태운다
                continue
            r = parse(line)
            if r is None:
                continue
            if since and r["day"] < since or until and r["day"] > until:
                continue
            if r["headless"] and not headless:
                continue
            out.append(r)
    return out
