"""pcwait — PC 자리를 기다리는 무거운 실행 읽기(이슈 #20631). 순수 — DB 를 열지 않는다.

재료는 `pcs.live_runs` 의 행이다(부른 쪽이 죽은 묵은 행은 거기서 빠진다). `queued` 행의 `pc` 가 기다리는 PC 이고 `queued` 칸이 그때부터다.
이슈 행(`flow`), 내보내기 까닭(`codestage_facts`), 머지 큐 줄(`merge_queue`), PC 카드(`pcs.board`)가 이 한 벌로 같은 글을 낸다."""
import re
import time

NAMELESS_MIN = 1        # PC 를 고르는 몇 초 동안의 행은 기다림이 아니다 — 이름이 빈 행은 이만큼(분) 지나야 센다


def _mins(at, now):
    try:
        return max(0, int(now - time.mktime(time.strptime(at or "", "%Y-%m-%dT%H:%M:%S"))) // 60)
    except (ValueError, OverflowError):
        return 0


def waits(runs, now):
    """기다리는 실행마다 `{"id", "pc", "mins", "queued", "issue_id", "caller", "kind", "repo", "holders"}`, `runs` 차례 그대로. `now` 는 epoch 초.
    판정은 `state` 하나로 한다 — `started`·`run_id` 는 앞 시도의 것이 남을 수 있다. `holders` 는 그 PC 에서 도는 행들(PC 이름이 없으면 빈 목록)."""
    held = {}
    for r in runs:
        if r.get("state") == "running" and r.get("pc"):
            held.setdefault(r["pc"], []).append(r)
    out = []
    for r in runs:
        if r.get("state") != "queued":
            continue
        pc, mins = r.get("pc") or "", _mins(r.get("queued"), now)
        if pc or mins >= NAMELESS_MIN:
            out.append({**{k: r.get(k) for k in ("id", "queued", "issue_id", "caller", "kind", "repo")},
                        "pc": pc, "mins": mins, "holders": held.get(pc, [])})
    return out


def _text(w, verb):
    return f"{w['pc'] or '시험'} 자리 {verb}" + (f" · {w['mins']}분" if w["mins"] else "")


def words(w):
    """「lg 자리 기다림 · 3분」 — 1분이 안 됐으면 분 없이, PC 이름이 없으면 「시험 자리 기다림」."""
    return _text(w, "기다림")


def doing(w):
    """「lg 자리 기다리는 중 · 3분」 — 머지 큐 줄 판의 단계 값."""
    return _text(w, "기다리는 중")


_GATE = re.compile(r"\S가 (\S+ 자리 기다림(?: · \d+분)?)")
# 시험 줄이 켜진 까닭(이슈 #2669) — 「…가 시험 줄 4번째 · 11분째」. 폰은 이슈 행의 폰 꼴(「시험 4번째 · …」)로 줄인다
_PLACE = re.compile(r"\S가 시험 (?:줄 (\d+번째)|(줄 멈춤))( · (?:방금|(?:\d+시간 ?)?(?:\d+분)?째))?")


def gate_words(text):
    """「EdgeSquare 배치 게이트가 lg 자리 기다림 · 3분」(`codestage._push`)에서 「lg 자리 기다림 · 3분」, 시험 줄의 것이면 「시험 4번째 ·
    11분째」 — 둘 다 아니면 빈 글."""
    m = _GATE.search(text or "")
    if m:
        return m.group(1)
    m = _PLACE.search(text or "")
    return f"시험 {m[1] or m[2]}{m[3] or ''}" if m else ""


def _longest(ws):
    return max(ws, key=lambda w: w["mins"], default=None)


def by_issue(ws):
    """이슈 id → 그 이슈의 가장 오래된 기다림."""
    return {i: _longest([w for w in ws if w["issue_id"] == i]) for i in {w["issue_id"] for w in ws} if i is not None}


def batch_of(ws, repo):
    """그 저장소 배치 실행의 가장 오래된 기다림, 없으면 None."""
    return _longest([w for w in ws if w["caller"] == "batch" and w["repo"] == repo])
