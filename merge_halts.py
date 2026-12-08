"""오늘 머지 큐 정지 집계 한 줄(이슈 #20102) — `/merge` 「오늘 끝남」 절 머리 아래 「오늘 정지 N번 · 합계 M분 ·
원인 … · 부하 k」.

정지를 사람이 물어보기 전에 보이게 하려는 줄이다(2026-12-08 하루에 관제소 게이트 빨강이 열한 번, 다음 머지까지 합계
184분). 화면 길이 30초마다 부르므로 DB 묶음 질의 둘과 오늘 실패 행의 게이트 로그만 읽는다.

**정지로 세는 행은 머지 워커가 줄을 세우는 규칙(`merge_worker._halt_and_repair`)을 그대로 따른다** — failed 행 가운데
① 게이트가 빨강으로 끝났고(`merge_progress.gate_ok == 0`·`gate_timeout`, 또는 게이트 로그의 `판정 : RED`) 요약이
`충돌:`·`경합:` 으로 시작하지 않는 행(gate_red), ② 따라 받기 충돌(`SYNC_HALT` 로 시작, sync_conflict). 머지 충돌·경합·
예상 못 한 오류·늦은 실패는 그 항목만 내리고 줄을 세우지 않으니 안 센다.

정지 구간은 그 행이 끝난 시각(진행 `finished_at`, 없으면 행 `updated`)부터 같은 저장소의 다음 머지 행이 끝난 시각
(없으면 지금)까지다 — 사람이 정지를 푼 시각이 아니라 다음 머지 시각이라, 풀린 뒤 등록이 늦게 오면 분이 늘어난다. 같은 저장소의 겹치는 구간은 합쳐 분을 센다 — 정지 중 수리 행이 또 빨강이면 두 번째 행은 횟수만
늘고 분은 안 늘어난다. 「오늘」은 「오늘 끝남」 머리(`merge_rows._done_head`)와 같이 끝난 시각 글의 날짜 앞 열 글자다.

원인은 게이트 로그에서 센다 — 행 하나에서 시험 하나는 한 번. 사유가 시간 초과인 진 시험과 레인 타임아웃은 「부하」로
따로 세고, 발행 검사 적중은 행마다 「발행 검사」 하나다. 아무 원인도 못 찾으면 「게이트 빨강」(시한 초과면 부하)이다.
"""
import datetime as _dt
import os
import re
from collections import Counter

import merge_worker
import tracker

LOAD = "부하"
PUBGATE = "발행 검사"
UNKNOWN = "게이트 빨강"
TOP = 3
# 정지를 걸지 않는 실패 요약 머리 — 머지 충돌·경합(3회 연속 보류 포함)·워커 예상 못 한 오류·늦은 실패
_NO_HALT = ("충돌:", "경합:", "예상 못 한 오류", merge_worker.LATE_FAILED_WHY)
_HEAD = r"^\[[\w-]+\] "
_TEST = re.compile(_HEAD + r"(?P<lane>\S+) 진 테스트 · (?:FAILED|ERROR) (?P<node>\S.*?)(?: - (?P<why>.*))?\s*$", re.M)
_LANE_FAIL = re.compile(_HEAD + r"(?P<lane>\S+) : 실패 · (?P<rest>.*)$", re.M)
_PUB_HIT = re.compile(_HEAD + r"pubgate 적중 · ", re.M)
_RED = re.compile(_HEAD + r"판정 : RED\s*$", re.M)
# gradle 게이트의 진 시험 줄 — `클래스 > 시험 FAILED`(`> Task …`·`BUILD …` 줄은 시험이 아니다)
_GRADLE = re.compile(r"^(?!> Task )(?!BUILD )(?P<name>.*\S)\s+FAILED\s*$", re.M)
# 시간 초과 사유 — 게이트 재실행 면제(`bin/claude-test` 의 `_TIMEOUT_REASON`)와 같은 잣대다. 대소문자를 가려 단언 문구의
# 소문자 `timeout` 을 부하로 읽지 않는다(머지 전 리뷰).
_TIMEOUT = re.compile(r"\bTimeout(?:Err|Exp|\s+\d+\s*ms|\.\.\.|…)")
_NAME_MAX = 60


def _end(row, p):
    """행이 끝난 시각 글 — 진행 `finished_at`, 없으면 행 `updated`."""
    return str((p or {}).get("finished_at") or row.get("updated") or "")


def _parse(stamp):
    try:
        return _dt.datetime.fromisoformat(str(stamp)[:19])
    except ValueError:
        return None


def is_halt(row, p, log):
    """이 failed 행이 그 저장소 줄을 세웠나 — 머리 docstring 의 규칙."""
    if row.get("state") != "failed":
        return False
    detail = row.get("detail") or ""
    if detail.startswith(merge_worker.SYNC_HALT):
        return True
    if detail.startswith(_NO_HALT):
        return False
    p = p or {}
    return p.get("gate_ok") == 0 or bool(p.get("gate_timeout")) or bool(_RED.search(log or ""))


def _short(node):
    """`tests/test_a.py::test_b[x]` → `test_a.py::test_b[x]` — 파일은 이름만, 너무 길면 자른다."""
    path, sep, rest = node.partition("::")
    name = os.path.basename(path) + sep + rest
    return name if len(name) <= _NAME_MAX else name[:_NAME_MAX - 1] + "…"


def causes(log, row=None, p=None):
    """게이트 로그 하나 → (원인 이름 목록, 부하 수). 원인 이름은 행 안에서 겹치지 않는다."""
    log = log or ""
    names, load, failed_lanes = [], 0, set()
    for m in _TEST.finditer(log):
        failed_lanes.add(m["lane"])
        if _TIMEOUT.search(m["why"] or ""):
            load += 1
        else:
            names.append(_short(m["node"]))
    if _PUB_HIT.search(log):
        names.append(PUBGATE)
    for m in _LANE_FAIL.finditer(log):
        lane = m["lane"]
        if lane == "pubgate":
            names.append(PUBGATE)
        elif lane not in failed_lanes:
            if "타임아웃" in m["rest"]:
                load += 1
            else:
                names.append(lane)
    if not names and not load and not _LANE_FAIL.search(log):
        names += [_short(m["name"].split(" > ")[-1].strip()) for m in _GRADLE.finditer(log)]
    if not names and not load:
        detail = (row or {}).get("detail") or ""
        if (p or {}).get("gate_timeout") or detail.startswith("게이트 타임아웃"):
            load = 1
        elif detail.startswith(merge_worker.SYNC_HALT):
            names.append(merge_worker.SYNC_HALT)
        else:
            names.append(UNKNOWN)
    return list(dict.fromkeys(names)), load


def _union_seconds(spans):
    total, cur_s, cur_e = 0.0, None, None
    for s, e in sorted(spans):
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                total += (cur_e - cur_s).total_seconds()
            cur_s, cur_e = s, e
        elif e > cur_e:
            cur_e = e
    if cur_e is not None:
        total += (cur_e - cur_s).total_seconds()
    return total


def today_halts(conn, now, log_reader, rows=None):
    """오늘 정지 요약 → `{"n": 횟수, "minutes": 합계 분, "causes": [(이름, 수)…상위 셋], "load": 부하 수}`.

    `log_reader(rid)` 는 게이트 로그 글(없으면 None)을 낸다 — 화면은 `gatelog.read`, 시험은 가짜. `rows` 는 부르는
    쪽이 이미 읽은 `tracker.merge_reqs(conn)` 이다(안 주면 여기서 읽는다)."""
    rows = tracker.merge_reqs(conn) if rows is None else rows
    today = now.strftime("%Y-%m-%d")
    fails = [r for r in rows if r["state"] == "failed"]
    merged = [r for r in rows if r["state"] == "merged"]
    prog = tracker.merge_progress_map(conn, [r["id"] for r in fails + merged])
    fails = [r for r in fails if _end(r, prog.get(r["id"]))[:10] == today]
    merge_ends = {}
    for r in merged:
        t = _parse(_end(r, prog.get(r["id"])))
        if t is not None:
            merge_ends.setdefault(r.get("repo") or "", []).append(t)
    spans, tally, load, n = {}, Counter(), 0, 0
    for r in sorted(fails, key=lambda x: (_end(x, prog.get(x["id"])), x["id"])):
        p = prog.get(r["id"])
        log = log_reader(r["id"]) or ""
        if not is_halt(r, p, log):
            continue
        start = _parse(_end(r, p))
        if start is None:
            continue
        n += 1
        repo = r.get("repo") or ""
        end = min((t for t in merge_ends.get(repo, ()) if t > start), default=max(now, start))
        spans.setdefault(repo, []).append((start, end))
        names, k = causes(log, r, p)
        tally.update(names)
        load += k
    seconds = sum(_union_seconds(s) for s in spans.values())
    return {"n": n, "minutes": int(round(seconds / 60)), "causes": tally.most_common(TOP), "load": load}


def halt_line(summary):
    """요약 → 한 줄 글(정지 0이면 빈 글). HTML 이스케이프는 부르는 쪽 몫이다."""
    if not summary or not summary.get("n"):
        return ""
    out = f'오늘 정지 {summary["n"]}번 · 합계 {summary["minutes"]}분'
    if summary.get("causes"):
        out += " · 원인 " + " · ".join(f"{name} {c}" for name, c in summary["causes"])
    if summary.get("load"):
        out += f' · {LOAD} {summary["load"]}'
    return out
