"""stucksheet — 막힌 이슈 한 장의 판정(이슈 #20795, 설계 `specs/2026-12-30-stuck-20795-design.md` 3절).

「내가 풀 것」과 「저절로 풀릴 것」을 가르고 줄마다 까닭 한두 문장과 단추 하나를 정한다. 읽기만 한다 — DB 에 쓰지 않고 git 과 네트워크를
돌리지 않는다. 묶음은 이슈 목록의 판정(`issuegroup`), 까닭은 이슈 진단(`diagnose`)의 것을 그대로 쓴다. 여기서 새로 정하는 것은 셋뿐이다:
앞 이슈가 너무 늦어 못 뜨는 이슈(`late`), 기다리던 머지가 들어갔는데도 서 있는 이슈(`landed`), 내 차례지만 예약이 와서 저절로 풀릴 줄.

뜬다는 말은 보일 수 있을 때만 한다. 이 관제소의 깨우기가 그 예약으로 띄운다는 것을 `_fate` 가 끝까지 보였을 때(`WILL`)만 「저절로 풀릴 것」에 서고
「뜬다」와 때를 말한다. 안 뜨거나(`WONT`) 모르면(`UNSURE`) 「내가 풀 것」에 남는다. 새 예외를 만나면 `_fate` 가 `UNSURE` 를 내게 하면 된다.

모르는 것에는 단추를 달지 않는다. 진단이 던지거나 비면 그 줄은 「까닭을 못 읽었다」와 이슈 링크만이다. 막혀 쉬는 세션이 무엇을 기다리는지는 `stuck` 이
가른다."""
import datetime as dt
import re
import sys
from typing import NamedTuple

import askcopy
import chain_state
import defaults
import diagnose
import flow
import flow_view
import group_view
import issuegroup
import issues
import launchgate
import linewords
import menucount
import merge_queue
import next_view
import pan_ledger
import pclost_view
import permask
import preflight
import reserve
import resvtime
import sessguard
import sessionlist
import tracker

UNREAD = "까닭을 못 읽었다"
OPEN, TO_MERGE, NOW, UNDEP = "이슈 열기", "머지에서 보기", "지금 띄우기", "앞 이슈 빼기"
FAILED, BLOCKED, MY_TURN = "머지에서 졌다", "자동 발사가 막혔다", "내 차례다"
NOT_HERE, NOT_AUTO = "이 관제소에서 건 예약이 아니다", "팀 이슈 자동 발사를 꺼 두었다"      # 깨우기가 예약을 안 보는 까닭(`_unseen`)


class Act(NamedTuple):
    kind: str          # "launch" · "undep" · "link"
    label: str
    hint: str = ""     # 누르면 바뀌는 것 한 줄, 없으면 ""
    href: str = ""     # link 만
    dep: int = 0       # undep 만 — 뺄 앞 이슈


class Item(NamedTuple):
    iid: int | None    # 끊긴 PC, 멈춘 머지, 이슈 없는 세션의 줄은 None
    title: str
    href: str
    short: str         # 알림 한 줄의 짧은 까닭
    why: str           # 화면의 한두 문장
    behind: tuple      # 뒤에서 함께 기다리는 열린 이슈 번호, 번호순
    act: Act | None
    ctx: dict | None = None      # launch 단추를 그릴 `next_view` 재료, 그 밖은 None


class Sheet(NamedTuple):
    me: tuple          # 내가 풀 것
    auto: tuple        # 저절로 풀릴 것
    asks: int          # 답할 결정 수 — 메뉴의 결정 수와 같은 셈이다
    asks_since: str    # 그 가운데 가장 오래된 것의 때(ISO), 없으면 ""
    until: str         # `auto` 가 다 풀리는 때 — 가장 늦은 예약(`YYYY-MM-DDTHH:MM`), 없거나 앞 이슈를 기다리는 줄이 있어 모르면 ""
    stale: str = ""    # 판정에 쓴 세션 목록의 낡음 알림(`sessionlist._assembled` 의 둘째 값) — 새 목록이면 ""


class Unread(Exception):
    """세션 목록이 아직 없다 — 멈춘 것과 도는 것을 못 가른다."""


# 세션이나 요청이 내 손을 기다리는 까닭(`issuegroup._reason`) — 줄의 사실만으로 말한다. 예약이 있어도 새 세션이 대신 풀지 못한다
_WAITS = {"ask": "세션이 묻고 기다린다. 답을 보내야 이어 간다.", "card": "세션이 묻고 기다린다. 답을 골라야 이어 간다.",
          "perm": "세션이 권한 허락을 기다린다.", "held": "세션이 쓴 글이 승인을 기다린다.", "acct": "세션이 계정 확인 창 앞에 멈췄다.",
          "asked": "마지막 회차가 묻고 끝났다. 답을 보내야 이어 간다.", "limit": "계정 한도에 걸려 세션이 멈췄다.",
          "blocked": "세션이 막혀 멈췄다.", "approve": "머지 요청이 내 승인을 기다린다."}
_LOGIN = "계정 로그인이 풀려 세션이 멈췄다. 다시 로그인해야 이어 간다."

_TURN = re.compile(r"^띄울 차례(?: — | · )")                                      # 단추가 이미 말하는 첫말
_DUE = re.compile(r"(?:^| — |\.? )(?:\d+회차를 띄울 차례다?|띄우면 이 표시는 떨어진다)$")      # 단추가 이미 말하는 끝말
_CODE = re.compile(r"^.*?\b(?:launch-[a-z]+|refused): ")                          # 발사 실패 줄에서 까닭 앞의 기계 말
_TAIL = re.compile(r"\s*(?:\([^()]*관제소에서\))?(?: — 사람 차례)?\s*$")
_PROMISE = re.compile(r"(?<!안 )(?:뜬다|돈다|띄운다|깨운다)|떠서|지금 할 일은 없다")           # 진단이 저절로 뜬다고 하는 말
_NO_PATH = re.compile(r"^(?:프리플라이트 실패 — )?(\S+): 경로 없음")


# ── 앞 이슈 ──────────────────────────────────────────────────────────────────

def _ahead(conn, ids):
    """`ids` 에서 앞 이슈를 끝까지 따라간 `{번호: [열린 확정 선행]}`. 본 번호는 다시 안 본다."""
    got, left = {}, set(ids)
    while left:
        deps = tracker.open_blockers_map(conn, sorted(left))
        got.update((i, deps.get(i, [])) for i in left)
        left = {d for i in left for d in got[i]} - set(got)
    return got


def _reach(graph, iid, wall=()):
    """앞으로 끝까지 닿는 이슈들. `wall` 의 이슈에는 닿되 그 앞은 안 본다."""
    seen, left = set(), [iid]
    while left:
        at = left.pop()
        for d in graph.get(at, ()) if at not in wall else ():
            if d not in seen:
                seen.add(d)
                left.append(d)
    return seen


def _theirs(conn, row):
    """담당이 동료인 팀 이슈인가. 담당이 빈 이슈는 아니다 — 내가 넘겨받아 띄울 수 있다."""
    ts = tracker.teamsync_for_issue(conn, row["id"])
    return ts is not None and bool(row["assignee"]) and row["assignee"] != ts.login(conn)


def late(conn, rows, *, today, days, busy):
    """`{못 뜨는 이슈: (뺄 앞 이슈, 풀리는 날짜, 그 날짜를 낸 이슈)}`. `rows` 는 견줄 이슈의 행(dict)이고 `busy` 는 도는 중이거나 머지 차례인
    이슈 번호다. `days` 가 0 이면 보지 않는다.

    이슈마다 바로 앞 이슈와 견준다. 앞 이슈가 풀리는 날짜는 그 이슈와 그 앞의 모든 이슈의 예약 가운데 가장 늦은 것이고, 그것이 이 이슈의 예약보다
    `days` 일 넘게 늦으면 못 뜬다. 예약이 없거나 지났으면 오늘부터 센다. 도는 이슈는 막지 않고, 서로 물린 이슈의 예약은 오지 않을 날이라 안 센다.

    같은 까닭을 앞의 다른 줄이 이미 말하면 줄을 만들지 않는다 — 그 줄의 `behind` 가 센다. 동료의 이슈는 내가 못 풀어 줄이 안 되고 날짜만 넘긴다.
    `rows` 에 없는 내 이슈(결정을 기다리거나 보류한 것)가 스스로 늦었으면 그 앞의 까닭은 거기서 멈춘다."""
    if not days:
        return {}
    rows = {r["id"]: r for r in rows if r["id"] not in busy}
    graph = _ahead(conn, rows)
    reach = {i: _reach(graph, i) for i in graph}
    graph = {i: deps for i, deps in graph.items() if i not in busy}          # 도는 이슈의 예약도 그 앞도 안 센다
    issue = {i: rows.get(i) or tracker.get(conn, i) for i in graph}
    own, book = {}, {}
    for i, row in issue.items():
        r = reserve.of(conn, row, today)
        own[i] = dt.date.fromisoformat(max(r.at if r else today, today))
        if r is not None and not r.past and i not in reach[i]:
            book[i] = r.at
    theirs = {i for i in graph.keys() - rows.keys() if _theirs(conn, issue[i])}

    def whys(i, wall=()):
        """이 이슈가 못 뜨는 까닭들 — (풀리는 날짜, 앞 이슈의 제 예약인가, 그 날짜를 낸 이슈, 앞 이슈). 내 이슈끼리 물린 앞은 뺀다."""
        for d in graph[i]:
            ends = ({d} | _reach(graph, d, wall)) & book.keys() if d in theirs or i not in reach[d] else ()
            if ends:
                end = max(ends, key=lambda e: (book[e], e == d, e))
                if (dt.date.fromisoformat(book[end]) - own[i]).days > days:
                    yield book[end], end == d, end, d

    wall = {i for i in graph.keys() - rows.keys() - theirs if any(whys(i))}
    out = {}
    for i in sorted(rows, key=lambda i: (len(reach[i] - {i}), i)):          # 앞의 이슈부터 — 앞줄이 말한 까닭인지 보려면 그 줄이 먼저 서야 한다
        got = [x for x in whys(i, wall) if not any(j in reach[i] and i not in reach[j] and x[2] in reach[j] for j in out)]
        if got:
            day, _near, end, dep = max(got)
            out[i] = (dep, day, end)
    return out


def landed(conn, rows, *, now):
    """`{서 있는 이슈: (뺄 앞 이슈, 머지가 들어간 때)}` — `merge-request --wait` 로 기다리던 머지는 들어갔는데 앞 이슈가 열려 있어 막힌 것.

    보통은 착지가 깨운다. 한 번에 깨우는 수를 넘은 것은 다음 차례에 이어 깨우고 앞날 예약이 선 것은 이 선행만 푼다(`batch.retry_missed_wakes`·
    `_free_booked`, 이슈 #20867). 여기 서는 것은 그러고도 남은 것이다 — 발사가 막혔거나 실패해 더 밀지 않는 이슈다. 머지를 낸 앞 이슈는 닫혀도
    깨우지 않아(`issues._wake_unblocked`) 예약이 없으면 끝내 안 뜬다. 그 선행은 할 일을 마쳤으니 빼면 된다.

    사람이 건 선행은 아니다(`issues.wait_deps`). 다른 앞 이슈가 남았거나 앞 이슈의 다른 머지가 열려 있으면(그 착지가 깨운다) 뺀다. 방금 들어간
    것은 깨우는 중일 수 있어 `chain_state.SETTLE_MIN` 분을 둔다."""
    import batch            # 함수 안 — `sheet` 와 같다
    old = (now - dt.timedelta(minutes=chain_state.SETTLE_MIN)).isoformat(timespec="seconds")
    out = {}
    for iid, deps in tracker.open_blockers_map(conn, [r["id"] for r in rows]).items():
        for dep, rid in issues.wait_deps(conn, iid) if len(deps) == 1 else ():
            if dep != deps[0] or not rid:
                continue
            asked = tracker.merge_req(conn, rid)
            from_ = {dep, asked["issue_id"]} if asked is not None else {dep}         # 인계로 옮긴 선행의 요청은 옛 이슈의 것이다
            reqs = [r for i in from_ for r in tracker.merge_reqs_for(conn, i) if r["id"] >= rid]
            done = [r["updated"] for r in reqs if r["state"] == "merged" and batch._lands_awaited(conn, r["id"], rid)]
            if done and min(done) < old and not any(r["state"] in tracker.MERGE_OPEN_STATES for r in reqs):
                out[iid] = (dep, min(done))
    return out


def behind(conn, iid):
    """이 이슈가 닫히기를 기다리는 열린 이슈 번호 — 그 뒤의 뒤까지, 번호순."""
    seen, left = {iid}, [iid]
    while left:
        got = {r[0] for r in conn.execute(
            "SELECT d.issue_id FROM issue_dep d JOIN issue_task i ON i.id=d.issue_id JOIN issue_task b ON b.id=d.dep_id"
            f" WHERE d.dep_id IN ({','.join('?' * len(left))}) AND d.proposed=0 AND i.state!='done' AND b.state!='done'", left)}
        left = sorted(got - seen)
        seen |= got
    return tuple(sorted(seen - {iid}))


# ── 글 조각 ──────────────────────────────────────────────────────────────────

def _say(*parts):
    """조각들을 문장으로 잇는다 — 가운뎃점은 문장 뒤면 마침표, 낱말 사이면 쉼표다."""
    said = [p.strip().rstrip(".").replace("다 · ", "다. ").replace(" · ", ", ") for p in parts if p and p.strip()]
    return " ".join(f"{p}." for p in said)


def _plain(text):
    """진단의 글에서 저절로 뜬다는 문장을 뺀다 — 진단은 깨우기가 정말 띄우는지까지 보지 않는다."""
    return " ".join(x for x in re.split(r"(?<=\.) ", text) if not _PROMISE.search(x))


def _refs(ids, particle):
    """「#7 이」·「#7, #9 가」."""
    return linewords.josa(", ".join(f"#{i}" for i in ids), particle)


def _no_path(path):
    parts = path.rstrip("/").split("/")
    return f"본문에 적힌 파일 자리 「{path if len(parts) <= 3 else '…/' + '/'.join(parts[-2:])}」가 이 PC 에 없다"


def _clean(text):
    """발사 실패 줄 → 사람이 읽는 까닭 한 문장."""
    t = _CODE.sub("", re.sub(r"^\[[^\]]*\]\s*", "", (text or "").strip().split("\n", 1)[0]))
    t = _TAIL.sub("", t)
    m = _NO_PATH.match(t)
    return t.removeprefix("프리플라이트 실패 — ") if m is None else _no_path(m[1])


def _miss(conn, iid, diag, turn):
    """자동 발사가 막힌 이슈의 실패 기록(시각, 원문), 막힌 것이 아니면 None. 사슬 판정의 글은 잘려 있어 로그에서 다시 읽는다."""
    logs = tracker.logs(conn, iid)
    if diag.kind == "manual":
        by, e = diagnose.mark_by(logs)
        return (e["at"], e["text"]) if by == "fail" else None
    if diag.code != "B1":
        return None
    b = turn["broken"]
    return b["at"], next((e["text"] for e in logs if e["at"] == b["at"] and chain_state._clip(e["text"]) == b["miss"]), b["miss"])


# ── 한 줄 ────────────────────────────────────────────────────────────────────

class _Look(NamedTuple):
    conn: object
    now: dt.datetime
    given: dt.datetime | None      # 부른 쪽이 준 때 — None 이면 세션 목록의 캐시를 빌린다
    today: str
    wake: str                      # 배치 「판 깨우기」가 안 돌면 그 까닭
    registry: tuple


WILL, WONT, UNSURE = "will", "wont", "unsure"      # 뜬다 · 안 뜬다 · 모른다


class _Fate(NamedTuple):
    """예약한 때의 앞날. 셋을 이름으로 가른다 — 빈 글이나 None 으로 두면 「안 뜬다」가 「막는 것이 없다」로 읽힌다."""
    state: str         # WILL · WONT · UNSURE
    why: str = ""      # WONT 의 까닭


def _room(k, row):
    """「계정 여유가 돌아오면」 예약인가 — 여유를 기다려도 판 깨우기의 길로 뜬다."""
    return reserve.room(k.conn, row) is not None


def _acct(row):
    """계정 여유나 API 자리를 기다리는 줄에 맡긴 이슈인가 — 판 깨우기가 건너뛴다."""
    import batch            # 함수 안 — `sheet` 와 같다
    return batch._acct_parked(row)


def _mark(row):
    """기다림 표식(`wait:acct`·`wait:pc`·`wait:slot` 따위), 없으면 "" — 단 이슈는 표식마다 다른 길이 언제 띄울지를 정한다."""
    tags = (row["tags"] or "").split(",")
    return next((t for t in (tracker.WAIT_ACCT_TAG, tracker.WAIT_PC_TAG, *issues.WAIT_TAGS) if t in tags), "")


def _gate(k, row):
    """앞 이슈가 다 풀려도 자동 발사 문이 이 이슈를 막는 까닭, 없으면 ""."""
    why = launchgate.block(k.conn, row, by="date", today=k.today, skip=("dep",)) or diagnose._auto_refusal(k.conn, row["id"])
    return why or ("" if _acct(row) and not _room(k, row) else k.wake)


def _unreach(row):
    """시작 전 점검이 이 발사를 어떻게 하나 — 자동 발사와 같은 잣대다(`diagnose._pf_block`).

    파일 자리는 여기서 잰다 — 이 PC 의 파일이 있는지만 보는 일이다. 주소는 네트워크라 두드리지 않고, 화면이 방금 잰 값(120초)이 있으면 그것을
    읽는다. 없으면 모르는 것이다."""
    got = next_view.unreach_get(row["id"], row["body"])
    blind = False
    if got is None:
        res = next_view._resources(row["body"])
        got = preflight.probe([x for x in res if x["kind"] == "path"])
        blind = any(x["kind"] != "path" and not x.get("local") and not x.get("proxied") for x in res)
    bad = preflight.failures(got)
    if not bad or preflight.local_only(bad):
        return _Fate(UNSURE if blind else WILL)
    first = next(x for x in bad if not x.get("local"))
    return _Fate(WONT, _no_path(first["label"]) if first["label"].startswith(("~/", "/")) else f"본문에 적힌 {first['label']} 에 닿지 않는다")


def _unseen(k, row, r):
    """깨우기가 이 예약을 고르지도 않는 까닭, 없으면 "". 깨우기가 행을 고르는 조건을 그대로 묻는다. 보낸 사람이 붙여 온 장부를 거르는 것은 장부
    예약뿐이다 — 이슈 행의 예약은 가리지 않고 깨운다(`batch._wake_pass`)."""
    import batch            # 함수 안 — `sheet` 와 같다
    here, booked = k.conn.execute(f"SELECT {batch._wake_here(k.conn)}, {batch._wake_booked(k.conn)} FROM issue_task WHERE id=?",
                                  (row["id"],)).fetchone() or (True, True)       # 깨우기가 안 보는 종류다 — 까닭은 모른다(`_fate`)
    return NOT_AUTO if not here else NOT_HERE if r.pan and not booked else ""


def _alone(k, iid):
    """이 이슈에 산 세션이 없는 것이 확실한가 — 있으면 깨우기는 새로 띄우지 않고 그 세션에 글을 전한다."""
    rows = k.registry[0]
    return rows is not None and not sessguard.live_bound(k.conn, iid, rows)


def _fate(k, row, r):
    """앞 이슈가 다 풀렸을 때 이 관제소의 깨우기가 예약 `r` 로 이 이슈를 띄우나. 차례는 깨우기의 것이다(`batch._wake_pass`·`_wake_same_issue`):
    발사 문과 담당, 깨우기가 그 예약을 고르나, 회차 백스톱, 시작 전 점검. `WILL` 은 모두 통과한 것을 봤을 때만이다.

    계정 여유에 맡긴 이슈는 여유가 돌아올 때 다른 길로 뜬다. 그 길은 깨우기가 보는 것 둘(고르기, 백스톱)을 안 봐서 까닭으로 대지 않는다. 표식을 단
    이슈는 막는 것이 안 보여도 언제 뜨는지, 정말 뜨는지 모른다(`batch.resume_on_acct` 는 그새 세션이 붙었으면 건너뛴다)."""
    why, handed = _gate(k, row), _acct(row)
    if not why and r is not None and not handed:
        why = _unseen(k, row, r)
    if not why and (not handed or _room(k, row)):
        n = issues.rounds_since_landing(k.conn, row["id"])
        if n >= issues.MAX_AUTO_CHAIN:
            why = f"마지막 머지 뒤로 회차가 {n}번 돌아 관제소가 더 띄우지 않는다"
    checked = _Fate(WONT, why) if why else _unreach(row)
    if checked.state == WILL and (not _will_wake(r) or _acct(row) or tracker.is_chat(row) or not _alone(k, row["id"])):
        return _Fate(UNSURE)
    return checked


def _not_run(stop):
    """안 뜬다는 말 — 팀 이슈 자동 발사를 끈 것은 이 PC 뿐이라, 같은 계정의 다른 PC 까지 안 띄운다고 하지 않는다."""
    return f"{'이 PC 에서는 ' if stop == NOT_AUTO else ''}안 뜬다. {stop}"


def _will_wake(r):
    """깨우기가 이 예약을 아직 볼 것인가 — 한 번 깨운 예약은 날짜가 지난 채 남아도 다시 안 깨운다."""
    return r is not None and (not r.past or r.why == reserve.WHY_MISSED)


def _due(k, r):
    """예약한 때가 됐나."""
    return resvtime.due(reserve.stamp(r), k.now.isoformat())


def _booked(k, row, r, fate, deps):
    """저절로 뜬다고 못 하는 예약을 말하는 문장들 — 안 뜨면 그 까닭, 모르면 예약이 있다는 것과 먼저 풀려야 할 것."""
    if fate.state == WONT:
        return [f"예약이 있지만 {_not_run(fate.why)}"]
    at = next_view._resv_day(r.at, r.hm, k.today)
    got = [f"{at} 예약이었지만 안 떴다" if r.past else f"{at} 예약이 있다"]
    if deps:
        got.append(f"앞 이슈 {_refs(deps, '가')} 먼저 닫혀야 한다")
    return got + _waits_on(row)


def _waits_on(row):
    word = chain_state.WAIT_TAGS.get(_mark(row))
    return [f"{word}{' ' if word[-1].isascii() else ''}를 기다린다"] if word else []


def _clock(at, now):
    return issuegroup._clock(at, now).text


def _open(iid, href):
    return Act("link", OPEN, href=href or f"/issues/{iid}")


def _undep(k, row, dep, r):
    """못 뜨는 이슈의 (단추, 덧붙일 문장) — 빼도 안 뜨면 「앞 이슈 빼기」를 권하지 않고, 뜬다는 말은 `WILL` 일 때만 한다."""
    rest = [d for d in tracker.open_blockers_map(k.conn, [row["id"]]).get(row["id"], []) if d != dep]
    if rest:
        return None, f"앞 이슈를 빼도 {_refs(rest, '가')} 남아 안 뜬다"
    fate = _fate(k, row, r) if _will_wake(r) and not _acct(row) else None
    if fate is None:                       # 기다릴 때가 없거나 언제인지 모른다 — 빼면 내가 띄울 수 있다는 것까지만 말한다
        stop = _gate(k, row)
        return (None, f"앞 이슈를 빼도 {_not_run(stop)}") if stop else (Act("undep", UNDEP, "누르면 띄울 차례가 된다", dep=dep), "")
    if fate.state == WONT:
        return None, f"앞 이슈를 빼도 {_not_run(fate.why)}"
    if fate.state == UNSURE:
        hint = "누르면 예약을 막던 앞 이슈가 빠진다"
    elif _due(k, r):
        hint = "누르면 10분 안에 뜬다"
    else:
        hint = f"누르면 예약대로 {next_view._resv_day(r.at, r.hm, k.today).removeprefix('오늘 ')} 에 뜬다"
    return Act("undep", UNDEP, hint, dep=dep), ""


def _late_item(k, iid, dep, day, end, href, wait):
    row, last = tracker.get(k.conn, iid), tracker.get(k.conn, end)
    r = reserve.of(k.conn, row, k.today)
    when = "" if r is None else next_view._resv_day(r.at, r.hm, k.today)
    gone = r is not None and (r.past or _due(k, r))
    head = "" if r is None else f"{when} 예약이었지만 안 떴다" if gone else f"{when} 예약이지만 그때 안 뜬다"
    runs = f"에야 {'다시 돈다' if tracker.sessions_for(k.conn, end) else '돈다'}"
    if _fate(k, last, reserve.of(k.conn, last, k.today)).state != WILL:       # 그날 도는지는 모른다 — 예약이 그날이라는 것만 안다
        runs = "예약이다"
    act, more = _undep(k, row, dep, r)
    short = ("앞 이슈가 늦어 안 뜬다" if r is None else "예약해도 안 뜬다") + (f", 뒤로 {len(wait)}건" if wait else "")
    href = href or f"/issues/{iid}"
    who = "그 이슈는" if end == dep else f"그 앞의 {_refs([end], '는')}"
    why = _say(head, f"앞 이슈 {_refs([dep], '가')} 닫혀야 하는데, {who} {day[5:]} {runs}", more)
    return Item(iid, row["title"], href, short, why, wait, act or _open(iid, href))


def _landed_item(k, iid, dep, at, href, wait):
    row = tracker.get(k.conn, iid)
    r = reserve.of(k.conn, row, k.today)
    when = "" if r is None else next_view._resv_day(r.at, r.hm, k.today)
    head = "" if r is None else f"{when} 예약이었지만 안 떴다" if r.past or _due(k, r) else f"{when} 예약이 있다"
    act, more = _undep(k, row, dep, r)
    short = "기다리던 머지는 들어갔는데 안 뜬다" + (f", 뒤로 {len(wait)}건" if wait else "")
    href = href or f"/issues/{iid}"
    why = _say(head, f"기다리던 #{dep} 의 머지는 {_clock(at, k.now)} 에 들어갔는데, 그 이슈가 아직 열려 있어 막혀 있다", more)
    return Item(iid, row["title"], href, short, why, wait, act or _open(iid, href))


def _made_item(row, now):
    """이슈가 아닌 줄 — 안 닿는 PC, 멈춘 머지 줄, 나를 기다리는 이슈 없는 세션."""
    fact = issuegroup.fact(row, "me").text
    if row.get("pc") and row.get("made"):
        href = pclost_view.href(row["pc"])
        return Item(None, row["title"], href, f"{row['title']}, {fact}", _say(fact), (), Act("link", "옮길지 고르기", href=href))
    if row.get("made"):
        why = re.sub(r"^[\d\-T: ]+(?:· )?", "", row.get("why") or "")
        at = row["made"]["since"]
        head = f"{row['label']} 줄이 " + (f"{_clock(at, now)} 에 " if at else "") + "멈췄다"
        return Item(None, row["title"], "/merge", row["title"], _say(head, why, fact), (), Act("link", TO_MERGE, href="/merge"))
    href = flow_view.row_href(row)
    return Item(None, row["title"], href, fact, _wait_text(row), (), Act("link", "세션 열기", href=href))


def _wait_text(row):
    why = issuegroup._reason(row)
    if why == "limit" and ((row.get("grp") or {}).get("lim") or {}).get("why") == "login":
        return _LOGIN
    if why == "blocked":
        return _say(_WAITS[why], (row.get("session") or {}).get("detail"))
    return _WAITS.get(why) or _say(issuegroup.fact(row, "me").text)


def _read(k, iid):
    """(진단, 단추 재료) — 못 읽었으면 (None, None)."""
    try:
        got, _frag = next_view._prep(k.conn, iid, now=k.given, registry=k.registry, head=False)
        ctx = got["launch"]
        if ctx["diag"] is not None and ctx["diag"].kind != "unknown" and got["sess"] == "ok":
            return ctx["diag"], ctx
    except Exception as e:  # noqa: BLE001 — 줄 하나가 한 장을 죽이면 안 된다
        print(f"[stucksheet] 진단 실패(#{iid}): {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    return None, None


def _launch(ctx, diag, kinds):
    """(띄우기로 쓸 동작, 못 쓰는 까닭) — 저장소를 안 골랐거나 PC 가 못 받으면 여기서 누를 수 없다."""
    fix = next((f for f in diag.fixes if f.kind in kinds), None)
    if fix is None:
        return None, ""
    if not fix.changes:
        return None, fix.hint
    if ctx["pick"] is not None:
        return None, "저장소를 아직 안 골랐다"
    shut = next_view._pc_shut(ctx)
    return (None, shut) if shut else (fix, "")


class _Line(NamedTuple):
    item: Item
    fate: str = ""     # 예약의 앞날 — WILL 만 「저절로 풀릴 것」이다. 깨울 예약이 없거나 그것과 상관없이 나를 기다리면 ""
    at: str | None = ""     # WILL 이 풀리는 때, 10분 안이면 "", 앞 이슈가 언제 닫힐지 몰라 모르면 None


def _issue_line(k, row):
    """내 차례 이슈 하나 → `_Line`. 세션이 이미 맡고 있으면 None. 뒤에서 기다리는 이슈는 `sheet` 가 채운다."""
    iid, why, href = row["iid"], issuegroup._reason(row), flow_view.row_href(row)
    fact = issuegroup.fact(row, "me").text

    def item(short, text, act, ctx=None):
        return Item(iid, row["title"], href, short, text, (), act, ctx)

    if why in _WAITS:
        act = _open(iid, href)
        if why == "approve":
            rid = int(row["req"]["id"])
            act = Act("link", TO_MERGE, f"큐 {rid} 에서 승인하거나 거둔다", f"/merge#mq{rid}")
        return _Line(item(fact, _wait_text(row), act))
    diag, ctx = _read(k, iid)
    if diag is None:
        return _Line(item(UNREAD, f"{UNREAD}.", _open(iid, "")))
    live = ctx["live"]
    if diag.kind == "run" and (why == "fail" or live is None or not live["idle"]):
        return None
    issue = tracker.get(k.conn, iid)
    r = reserve.of(k.conn, issue, k.today)
    fate = _fate(k, issue, r) if _will_wake(r) else None
    deps = tracker.open_blockers_map(k.conn, [iid]).get(iid, []) if fate else []
    miss = _miss(k.conn, iid, diag, ctx["turn"]) if why != "fail" else None
    short = FAILED if why == "fail" else BLOCKED if miss else fact or _plain(_say(diag.first)).rstrip(".") or MY_TURN
    if fate and fate.state == WILL and not live:
        fix, _shut = _launch(ctx, diag, ("now", "launch"))
        due, at = _due(k, r), next_view._resv_day(r.at, r.hm, k.today)
        when = ("" if due else f"{at} 뒤에 ") + f"앞 이슈 {_refs(deps, '가')} 닫히면" if deps else "10분 안에" if due else f"{at} 에"
        act = Act("launch", NOW, f"누르면 {next_view._round_no(ctx)}회차가 뜬다") if fix else _open(iid, href)
        text = _say(short, f"{when} 세션이 떠서 이어 {'고친다' if why == 'fail' else '한다'}")
        return _Line(item(short, text, act, ctx if fix else None), WILL, None if deps else "" if due else reserve.stamp(r))
    booked = _booked(k, issue, r, fate, deps) if fate else []
    state = fate.state if fate and not live else ""
    if why == "fail":
        rid, at = int(row["fail_rid"]), _clock((row["grp"].get("at") or {}).get("fail"), k.now)
        head = "이슈는 닫혔지만 마지막 고침이 main 에 안 들어갔다" if issue["state"] == "done" else ""
        return _Line(item(short, _say(head, f"{at} 머지에서 졌고, 고치는 세션도 없다", *booked),
                          Act("link", TO_MERGE, f"큐 {rid} 에서 다시 돌리거나 거둔다", f"/merge#mq{rid}")), state)
    fix, shut = _launch(ctx, diag, ("launch",)) if diag.fixes and diag.fixes[0].kind == "launch" else (None, "")
    if miss:
        at, raw = miss
        checked = any(w in raw for w in ("launch-blocked", "[프리플라이트 차단]"))
        said = _clean(raw)
        if fate and fate.state == WONT and fate.why == said:       # 같은 까닭을 두 번 말하지 않는다
            booked = ["예약이 있지만 안 뜬다"]
        text = _say(f"{_clock(at, k.now)} 에 띄우려다 " + ("시작 전 점검에서 막혔다" if checked else "못 띄웠다"), said, *booked)
        if fix and _NO_PATH.match(_CODE.sub("", raw)):       # 이 줄이 그 경고를 말했다 — 서버가 같은 것을 다시 묻지 않는다
            seen = [x for x in (ctx["pf_seen"] or "").split(",") if x]
            ctx = dict(ctx, pf_seen=",".join(dict.fromkeys(["unreach", *seen])))
    elif booked and not live:              # 진단은 「그때 다시 돈다」고 한다
        text = _say(short, *booked)
    else:
        first, second = diag.first, diag.second
        if fix:
            first, second = _TURN.sub("", first), _DUE.sub("", second)
        text = _plain(_say(first, second)) or _say(short, *([] if booked else _waits_on(issue)))
        text = _say(text, *booked)
    if shut and shut not in text:
        text = _say(text, shut)
    if fix is None:
        return _Line(item(short, text, _open(iid, href)), state)
    return _Line(item(short, text, Act("launch", fix.label, f"누르면 {next_view._round_no(ctx)}회차가 뜬다"), ctx), state)


# ── 한 장 ────────────────────────────────────────────────────────────────────

def _working(row):
    group, kind = issuegroup._session(row)
    return group == "work" and kind in issuegroup._BUSY


def _rows(conn, now):
    """목록과 같은 길로 모은 (묶음, 도는 중이거나 머지 차례인 이슈 번호, 세션 목록의 낡음 알림). 세션 목록이 없으면 `Unread`."""
    got = flow.collect(conn, now=now, branches=False, pins=True)
    got.pop("notes", None)
    stale = got.pop("stale", "")
    state = sessionlist.list_state(stale)
    if state != "ok":
        raise Unread(f"세션 목록이 아직 없다({state})")
    rows = [r for r in flow.rows(**got) if flow_view.tab_of(r) == "work"]
    at = now or dt.datetime.now()
    flow_view._attach_lostpc(conn, rows, at.timestamp())
    stand = [r for r in rows if issuegroup.stands(r, "work")]
    parts = issuegroup.split(stand + group_view.halt_rows(merge_queue.halt_rows(conn)), at)
    busy = {m["issue_id"] for m in got["merges"] if m["state"] in ("approved", "running")}
    # 제 행이 없는 이슈(보관)의 세션은 사슬의 행이 진다 — 도는 줄이면 그 세션의 이슈도 도는 것이다
    for r in parts["run"]:
        s = r.get("session") or {}
        busy |= {r["iid"], s.get("iid") if s.get("live") else None}
    # 머지 실패나 예약이 까닭인 줄이라도 그 세션이 일하는 중이면 도는 이슈다. 조용한 세션은 아니다
    busy |= {r["session"]["iid"] for r in stand if r.get("session") and _working(r)}
    return parts, busy - {None}, stale


def _asks_since(conn):
    """답할 결정과 권한 요청 가운데 가장 오래된 것의 때 — 거르는 잣대는 `menucount.decision_count` 와 같다."""
    skip = askcopy.not_to_answer(conn)
    at = [d["created"] for d in tracker.decisions(conn, state="open") if not d["deferred_at"] and d["issue_id"] not in skip]
    return min([a for a in at + [p["created_at"] for p in permask.open_rows(conn)] if a], default="")


def _candidates(k, parts, busy):
    """못 뜨는지 볼 이슈의 행 — 결정만 기다리는 줄, 미룬 줄, 사람이 보류한 이슈, 남의 이슈는 뺀다. 예약 없이 내 차례인 이슈도 뺀다: 그 까닭이
    먼저다."""
    ids = set()
    for g in ("me", "resv", "fresh"):
        for r in parts[g]:
            if r.get("iid") is None or not r["grp"].get("mine", True) or (g == "me" and (issuegroup.kind_of(r) == "dec" or issuegroup._reason(r) in _WAITS)):
                continue
            ids |= {r["iid"], *r["member_ids"]}
            if g == "me" and reserve.of(k.conn, tracker.get(k.conn, r["iid"]), k.today) is None:
                ids.discard(r["iid"])
    ids &= tracker.open_blockers_map(k.conn, ids - busy).keys()
    rows = [tracker.get(k.conn, i) for i in sorted(ids)]
    return [r for r in rows if r["state"] != "done" and (r["state"] != "hold" or pan_ledger.wait_hold_is_ours(k.conn, r["id"]))
            and not _theirs(k.conn, r)]


def _fold(conn, slow, lines, own=frozenset()):
    """(줄로 설 못 뜨는 이슈, 앞줄에 접을 이슈). `own` 은 앞에 무엇이 있든 제 줄로 서는 이슈다. 제 발사가 앞 이슈를 기다릴 뿐인 이슈는 그 앞 어디든 줄이 섰으면 그 줄의 `behind` 만 센다. 제 까닭이
    따로 있어 내 손이 필요한 줄은 접지 않는다. 앞의 이슈부터 정해서, 접힌 이슈의 앞에는 늘 선 줄이 있다."""
    graph = _ahead(conn, {*slow, *lines})
    reach = {i: _reach(graph, i) for i in (*slow, *lines)}
    front = sorted(lines, key=lambda i: (len(reach[i] - {i}), i))
    stand = {i for i in lines if lines[i].fate not in (WILL, UNSURE)} | own
    late_ids, folded = {i for i in slow if not reach[i] & stand}, set()
    for i in front:
        if lines[i].fate == UNSURE:
            (folded if reach[i] & (stand | late_ids) else stand).add(i)
    late_ids = {i for i in late_ids if not reach[i] & stand}
    stand |= late_ids
    for i in front:
        if lines[i].fate == WILL:
            (folded if reach[i] & stand else stand).add(i)
    return late_ids, folded


def sheet(conn, *, now=None):
    """지금의 막힌 이슈 한 장. `now` 는 시험이 준다. 세션 목록이 아직 없으면 `Unread` 를 던진다."""
    parts, busy, stale = _rows(conn, now)
    import batch            # 함수 안 — 배치 잡 표를 아는 모듈은 `batch` 와 `tracker` 둘뿐이다(`diagnose._collect`)
    at = now or dt.datetime.now()
    k = _Look(conn, at, now, at.strftime("%Y-%m-%d"), diagnose.WAKE_OFF if batch.catalog_off(conn, "pan-wake") else "",
              issues._registry_once())
    rows = _candidates(k, parts, busy)
    done = landed(conn, rows, now=at)
    slow = {i: x for i, x in late(conn, rows, today=k.today, days=int(defaults.get(conn, "stuck.late_days")), busy=busy).items() if i not in done}
    lines, made = {}, []                   # 차례는 목록의 「내 차례」 차례다
    for row in parts["me"]:
        iid = row.get("iid")
        if iid in slow or iid in done or issuegroup.kind_of(row) == "dec":
            continue
        if iid is None:
            made.append((len(lines), _made_item(row, at)))
            continue
        got = _issue_line(k, row)
        if got is not None:
            lines[iid] = got
    late_ids, folded = _fold(conn, slow, lines, done.keys())
    shown = (late_ids | done.keys() | lines.keys()) - folded

    def wait(i):                           # 제 줄이 있는 이슈는 앞줄이 또 세지 않는다
        return tuple(x for x in behind(conn, i) if x not in shown)

    hrefs = {r["iid"]: flow_view.row_href(r) for g in ("me", "resv", "fresh") for r in parts[g] if r.get("iid") is not None}
    stuck = [_landed_item(k, i, *done[i], hrefs.get(i, ""), wait(i)) for i in sorted(done)]
    stuck += [_late_item(k, i, *slow[i], hrefs.get(i, ""), wait(i)) for i in sorted(late_ids)]
    stuck.sort(key=lambda x: -len(x.behind))
    mine, auto = [], []
    for n, (iid, line) in enumerate(lines.items()):
        mine += [x for at_n, x in made if at_n == n]
        if iid not in folded:
            (auto if line.fate == WILL else mine).append(line.item._replace(behind=wait(iid)))
    mine += [x for at_n, x in made if at_n == len(lines)]
    ends = [line.at for iid, line in lines.items() if line.fate == WILL and iid not in folded]
    until = "" if None in ends else max(ends, default="")
    return Sheet((*stuck, *mine), tuple(auto), menucount.decision_count(conn).n, _asks_since(conn), until, stale)


def as_json(s):
    """알림이 읽는 꼴 — 이슈마다 번호와 짧은 까닭, 나머지는 수다."""
    return {"me": [{"iid": x.iid, "short": x.short} for x in s.me], "asks": s.asks, "auto": len(s.auto)}
