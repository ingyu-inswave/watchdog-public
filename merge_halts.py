"""오늘 머지 큐 정지 집계 한 줄(이슈 #20102) — `/merge` 「오늘 끝남」 절 머리 아래 줄마다 가른 「오늘 정지(지난 것) —
관제소 2번 · 39분(원인 … · 부하 k), 지금은 풀림 · 다른 N줄은 0번」(이슈 #20179 판 3, `halt_line`). 같은 셈이 줄 표
「오늘 머지」·「오늘 정지」 칸의 값(`today_halts` 의 `by`·`merged`)도 낸다.

정지를 사람이 물어보기 전에 보이게 하려는 줄이다(2026-12-08 하루에 관제소 게이트 빨강이 열한 번, 다음 머지까지 합계
184분). 화면(30초)과 줄 표 조각(4초)이 `merge_queue.queue_facts` 를 거쳐 부르므로 DB 묶음 질의 둘과 오늘 실패 행의
게이트 로그만 읽고, 끝난 행의 판정은 요청 번호로 기억한다(`today_halts(memo=)`).

**정지로 세는 행은 머지 워커가 줄을 세우는 규칙(`merge_worker._halt_and_repair`)을 그대로 따른다** — failed 행 가운데
① 게이트가 빨강으로 끝났고(`merge_progress.gate_ok == 0`·`gate_timeout`, 또는 게이트 로그의 `판정 : RED`) 요약이
`충돌:`·`경합:` 으로 시작하지 않는 행(gate_red), ② 따라 받기 충돌(`SYNC_HALT` 로 시작, sync_conflict). 머지 충돌·경합·
예상 못 한 오류·늦은 실패는 그 항목만 내리고 줄을 세우지 않으니 안 센다. 게이트 빨강이라도 줄을 세우지
않은 것은 안 센다 — 짧은 점검으로 머지하는 저장소(`[gate.quick]`, 이슈 #20121)의 빨강과 기준 브랜치가 의심되지 않는 빨강(이슈 #20837,
`merge_worker._base_suspect`)이고, 워커가 요약 끝에 `merge_worker.NO_HALT_TAIL` 을 붙인다.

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

import config
import gatelog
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
    if detail.startswith(_NO_HALT) or detail.endswith(merge_worker.NO_HALT_TAIL):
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


def _key(row):
    """행의 줄 키 — 빈 값은 기본 저장소다(`merge_queue._repo_of` 와 같은 근거, 순환을 피해 여기 둔다)."""
    return row.get("repo") or config.MERGE_REPO_DEFAULT


def _whole(row, stamp, now):
    """끝난 행의 로그가 다 왔나 — 작업자가 돈 게이트의 것은 상태보다 늦게 온다(이슈 #20676)."""
    end = _parse(stamp)
    done, short = gatelog.standing(row["id"], row.get("gate_log") or "", (now - end).total_seconds() if end else None)
    return done and not short


def _verdict(row, p, log_reader, memo, now):
    """끝난 failed 행 하나 → (정지인가, 원인 이름 목록, 부하 수). `memo` 는 `{rid: (끝난 시각, 요약, 판정)}` 이다 —
    끝난 행의 게이트 로그는 안 바뀌므로 번호로 기억한다(4초 조각이 줄 표를 다시 그린다, 이슈 #20179 판 3).
    끝난 시각·요약이 다르면 다른 행으로 보고 다시 읽는다. 로그가 아직 없거나(None) 덜 온 행은 기억하지 않는다."""
    rid, stamp, detail = row["id"], _end(row, p), row.get("detail") or ""
    got = memo.get(rid) if memo is not None else None
    if got is not None and got[0] == stamp and got[1] == detail:
        return got[2]
    whole = memo is not None and _whole(row, stamp, now)
    raw = log_reader(rid)
    log = raw or ""
    out = (True, *causes(log, row, p)) if is_halt(row, p, log) else (False, [], 0)
    if whole and raw is not None:
        memo[rid] = (stamp, detail, out)
    return out


def today_halts(conn, now, log_reader, rows=None, memo=None):
    """오늘 정지 요약 → `{"n": 횟수, "minutes": 합계 분, "causes": [(이름, 수)…상위 셋], "load": 부하 수,
    "by": {줄 키: {"n", "minutes", "causes", "load"}}, "merged": {줄 키: 오늘 머지 수}}`.

    `by` 는 정지가 하나라도 있는 줄만 든다(이슈 #20179 판 3). 줄마다 구간을 따로 모으므로 횟수·부하의 줄 합은 위 합과
    같고, 분은 줄마다 반올림해 합과 1분 어긋날 수 있다. 원인 상위 셋은 줄마다 따로 고른다. `merged` 는 끝난 시각이
    오늘인 merged 행을 줄마다 센다(머지 큐 줄 표 「오늘 머지」). 줄 키는 행 `repo`, 빈 값이면 기본 저장소다.

    `log_reader(rid)` 는 게이트 로그 글(없으면 None)을 낸다 — 화면은 `gatelog.read`, 시험은 가짜. `rows` 는 부르는
    쪽이 이미 읽은 `tracker.merge_reqs(conn)` 이다(안 주면 여기서 읽는다). `memo` 를 주면 끝난 행 판정을 번호로 기억하고
    (`_verdict`), 오늘 실패가 아닌 번호는 버린다 — 하루 실패 수보다 커지지 않는다."""
    rows = tracker.merge_reqs(conn) if rows is None else rows
    today = now.strftime("%Y-%m-%d")
    fails = [r for r in rows if r["state"] == "failed"]
    merged = [r for r in rows if r["state"] == "merged"]
    prog = tracker.merge_progress_map(conn, [r["id"] for r in fails + merged])
    fails = [r for r in fails if _end(r, prog.get(r["id"]))[:10] == today]
    merge_ends, merged_today = {}, Counter()
    for r in merged:
        end = _end(r, prog.get(r["id"]))
        t = _parse(end)
        if t is not None:
            merge_ends.setdefault(_key(r), []).append(t)
        if end[:10] == today:
            merged_today[_key(r)] += 1
    spans, tally, load, n, lane = {}, Counter(), 0, 0, {}
    for r in sorted(fails, key=lambda x: (_end(x, prog.get(x["id"])), x["id"])):
        p = prog.get(r["id"])
        halt, names, k = _verdict(r, p, log_reader, memo, now)
        if not halt:
            continue
        start = _parse(_end(r, p))
        if start is None:
            continue
        n += 1
        repo = _key(r)
        end = min((t for t in merge_ends.get(repo, ()) if t > start), default=max(now, start))
        spans.setdefault(repo, []).append((start, end))
        tally.update(names)
        load += k
        one = lane.setdefault(repo, {"n": 0, "tally": Counter(), "load": 0})
        one["n"] += 1
        one["tally"].update(names)
        one["load"] += k
    if memo is not None:
        keep = {r["id"] for r in fails}
        for rid in list(memo):          # 화면 요청 스레드 여럿이 같은 기억을 쓴다(ThreadingHTTPServer) — 훑는 중 바뀌어도 안 터지게
            if rid not in keep:
                memo.pop(rid, None)
    secs = {repo: _union_seconds(s) for repo, s in spans.items()}
    by = {repo: {"n": v["n"], "minutes": int(round(secs[repo] / 60)), "causes": v["tally"].most_common(TOP),
                 "load": v["load"]} for repo, v in lane.items()}
    return {"n": n, "minutes": int(round(sum(secs.values()) / 60)), "causes": tally.most_common(TOP), "load": load,
            "by": by, "merged": dict(merged_today)}


def _lane_piece(label, v, halted):
    """줄 토막 하나 — 「<이름> n번 · m분(원인 a 2 · b 1 · 부하 1), 지금은 풀림」. 원인·부하는 괄호 안이라 줄 사이 ` · ` 와
    안 섞인다(판 3 리뷰). 둘 다 없으면 괄호가 없다."""
    inner = []
    if v.get("causes"):
        inner.append("원인 " + " · ".join(f"{name} {c}" for name, c in v["causes"]))
    if v.get("load"):
        inner.append(f'{LOAD} {v["load"]}')
    out = f'{label} {v["n"]}번 · {v["minutes"]}분' + (f'({" · ".join(inner)})' if inner else "")
    return out + (", 지금도 정지" if halted else ", 지금은 풀림")


def halt_line(summary, *, halted=(), labels=None, only=None):
    """요약 → 한 줄 글(정지 0이면 빈 글). HTML 이스케이프는 부르는 쪽 몫이다.

    꼴은 시안 판단 30(이슈 #20179) — 「오늘 정지(지난 것) — 관제소 2번 · 39분(원인 …), 지금은 풀림 · 다른 3줄은 0번」.
    정지한 줄마다 「<이름> n번 · m분(원인 … · 부하 k), 지금 …」을 ` · ` 로 잇고, `halted`(지금 선 줄 키)에 든 줄은
    「지금도 정지」, 아니면 「지금은 풀림」이다 — 「쉼」은 줄 표에서 할 일이 없는 줄의 낱말이라, 같은 화면에서 게이트가 도는
    줄을 「쉼」이라 부르면 어긋난다(판 3 최종 리뷰). `labels` 는 줄 키 → 이름(줄 차례, 화면은 등록 표 전부)이다 — 그 차례로 서고, 정지가 없는 줄은
    「다른 N줄은 0번」으로 센다. 안 주면 정지한 줄의 키를 이름으로 쓴다. 빨강은 여기서 쓰지 않는다(지금 정지는 줄 표
    「지금」 칸 몫).

    `only`(줄 키)를 주면 보는 저장소의 그 줄 조각만이다(이슈 #20179 판단 62) — 「다른 N줄은 0번」 없이, 그 줄에 정지가 없으면 빈 글."""
    if not summary or not summary.get("n"):
        return ""
    by = {k: v for k, v in (summary.get("by") or {}).items() if v.get("n")}
    if only is not None:
        if only not in by:
            return ""
        return "오늘 정지(지난 것) — " + _lane_piece((labels or {}).get(only, only), by[only], only in set(halted or ()))
    labels = dict(labels) if labels is not None else {k: k for k in by}
    order = [k for k in labels if k in by] + [k for k in by if k not in labels]
    halted = set(halted or ())
    pieces = [_lane_piece(labels.get(k, k), by[k], k in halted) for k in order]
    rest = sum(1 for k in labels if k not in by)
    return "오늘 정지(지난 것) — " + " · ".join(pieces) + (f" · 다른 {rest}줄은 0번" if rest else "")
