"""자동 발사 문(이슈 #20018, 설계 `specs/2026-12-07-reserve-diagnose-design.md` 4절).

사람이 안 누른 발사가 이 이슈를 띄워도 되는지를 여기 하나가 답한다. 고르는 쪽이 한 번 묻고 `issues._auto_launch` 가 발사
바로 앞에서 한 번 더 묻는다. 막힌 것은 발사 실패가 아니다 — 로그도 알림도 없고, 막은 것이 풀리면 그 길이 다시 본다.
발사하는 자리와 자리마다의 `by` 는 `tracker.launch_queue` 주석이 센다.
계정 여유는 `block()` 밖이다 — `acct_block` 을 `_auto_launch` 가 `block()` 다음에 한 번 묻는다(이슈 #20259).

읽기만 한다. `issues`·`batch` 가 이 모듈을 싣으므로 그쪽을 싣지 않는다."""
import sqlite3
from typing import NamedTuple

import acctroom
import defaults
import driver
import farwait
import pan_ledger
import recheck
import reserve
import secretary_ledger
import tracker

HELD_HEAD = "launch-held:"
_HELD_TAIL = " (발사는 관제소에서)"

# 계정 여유 브레이크(이슈 #20259 설계 4.2)가 보는 길 — answer·daily·hand 는 사람이 시킨 일이라 안 본다.
# `askdraft`(팀원 요청 답 초안 세션, #20494 판 3 정한 것 9)는 누를 때도 막는다 — 남이 보낸 요청이 내 계정을 쓰는 길이라서다.
ACCT_BYS = ("own", "event", "queue", "date", "askdraft")
ACCT_HEAD = "계정 여유가 없다"
_ACCT_TAIL = " (여유가 돌아오면 관제소가 띄운다)"
# 맡기지도 다시 고르지도 않는 자리(조각 발사 `issues.handle_coord_launch_api`)의 꼬리 — 다시 띄울 쪽은 부른 쪽이다(최종 리뷰 I2)
_ACCT_CALL_AGAIN_TAIL = " (맡기지 않았다 — 여유가 돌아온 뒤 다시 불러라)"

# 길(`by`)마다 보는 까닭 — 앞의 것이 먼저 말한다. 안 보는 것의 까닭:
#   date    자기 날짜라 예약이 막지 않는다
#   event   기본값 결정을 열어 둔 채 잇는 것이 정상 길이라 열린 결정을 안 본다. 선행은 머지 대기자 고르기가 따로 본다
#   own     세션이 방금 밝힌 뜻이거나 자기 머지를 기다린 것이라 예약까지 이긴다
#   answer  사람의 답이 방아쇠라 사람이 띄울 판도 지나간다. 조수면 남은 결정의 차단도 지나간다(`_why` 의 dblock)
#   daily   조수의 새벽 교체다(이슈 #20111). 조수의 카드와 원장은 서로 다른 부탁이라 사람이 세운 것만 본다
#   hand    사람이 누른 띄우기다
# 구동기 표식(`pin`, 이슈 #20637)은 사람이 누른 띄우기(`hand`)만 지나간다. 사람의 답은 답이지 띄우기가 아니라서 `answer` 도 본다 — 물음과
# 보기를 상자가 썼다.
#   askdraft  팀원 요청의 답 초안 세션이다(#20494 판 3). 이슈 세션이 아니라 이 표의 이슈 까닭은 안 보고 계정 여유만 본다 — 누를 때도 막는다
# 다른 PC 의 세션(`far`, 이슈 #20676)도 `hand` 만 안 본다 — 누른 사람에게는 `sessguard.check_start` 가 같은 까닭으로 거절한다. 여기서 먼저
# 막아야 자동 길이 발사 실패로 세지 않고, 산 세션에 글을 넣는 것(`live_block`)도 멈춘다(그 소켓은 여기서 못 닿는다). SQL 을 더 쓰는 까닭이라 맨 뒤다.
_SEES = {
    "queue": ("hold", "arch", "manual", "ask", "dblock", "dep", "resv", "pin", "far"),
    "date": ("hold", "arch", "manual", "ask", "dblock", "dep", "pin", "far"),
    "event": ("hold", "arch", "manual", "dblock", "resv", "pin", "far"),
    "own": ("hold", "arch", "manual", "dblock", "pin", "far"),
    "answer": ("hold", "arch", "dblock", "pin", "far"),
    "daily": ("hold", "arch", "manual", "pin", "far"),
    "hand": (),
}


def block_marked(conn, iid) -> bool:
    """마지막 결정 차단 사건이 `decision_block` 인가 — 배치(`batch.hold_undecided_issues`)가 막았다고 적고 아직 안 풀었다."""
    last = conn.execute("SELECT kind FROM session_event WHERE issue_id=? AND kind IN ('decision_block','decision_unblock')"
                        " ORDER BY id DESC LIMIT 1", (iid,)).fetchone()
    return last is not None and last["kind"] == "decision_block"


def decision_blocked(conn, row) -> bool:
    """기한 넘긴 결정이 이 이슈의 발사를 막고 있나 — 막았다는 사건이 서 있고, 열림이고, 답 안 한 결정이 남았다.

    진행은 막지 않는다 — 착지 재개까지 막히면 풀어 줄 사건이 없다. 남은 결정을 함께 보는 것은 배치가 `decision_unblock` 을
    남기기 전이라도 답한 순간 풀리게 하려는 것이다."""
    return (row["state"] == "open" and block_marked(conn, row["id"])
            and bool(tracker.unanswered_decisions(conn, row["id"])))


def booked(conn, row, today=None) -> str:
    """앞날 예약이면 그 까닭 글(「12-13 예약이다」), 아니면 "". 오늘 08:00 을 기다리는 것도 앞날이다."""
    return _why("resv", conn, row, "event", today)


def _why(key, conn, row, by, today):
    iid = row["id"]
    if key == "hold":
        return "사람이 보류했다" if row["state"] == "hold" and not pan_ledger.wait_hold_is_ours(conn, iid) else ""
    if key == "arch":           # 앞날 보관, 그리고 다시 챙길 날은 날짜가 지나도 잡혀 있다(이슈 #20147 규칙 가)
        return recheck.held_why(row, today) if recheck.held(row, today) else ""
    if key == "manual":         # 넘긴 세션, 발사 실패, 예약 취소, 저장소를 안 고른 답이 같은 표식을 단다 — 넷에 다 맞는 말만 한다(`diagnose.mark_by` 가 가른다)
        return "사람이 띄울 판이다" if tracker.NO_LAUNCH_TAG in (row["tags"] or "").split(",") else ""
    if key == "ask":
        left = tracker.unanswered_decisions(conn, iid)
        return f"답을 기다리는 결정이 있다({iid}.{left[0]['seq']})" if left else ""
    if key == "dblock":
        if by == "answer" and secretary_ledger.is_secretary(row):       # 조수의 카드는 서로 다른 부탁이다(이슈 #20111)
            return ""
        return "기한 넘긴 결정이 발사를 막고 있다" if decision_blocked(conn, row) else ""
    if key == "pin":
        return driver.pin_refusal(conn, row)
    if key == "far":
        return far(conn, iid)
    if key == "dep":
        deps = tracker.open_blockers_map(conn, [iid]).get(iid)
        return f"선행 {', '.join(f'#{d}' for d in deps)} 가 안 끝났다" if deps else ""
    r = reserve.of(conn, row, today)
    if r is None or (r.past and by != "queue"):         # 지난 예약은 사람이 누를 차례다 — 대기열만 이것까지 막는다
        return ""
    return f"지난 예약이다({r.at[5:]})" if r.past else f"{r.at[5:]} 예약이다"


def far(conn, iid, room=True):
    """다른 PC 때문에 지금 새로 띄우면 안 되는 까닭 — `sessguard.check_start` 와 같은 판정이다. 그 PC 가 닿지 않아서면 「w1 이 닿지 않아
    기다린다」다. 못 읽었으면 빈 글이다: 발사 앞의 가드가 까닭과 함께 거절한다. `room` 은 `sessguard.far_hold` 의 것이다."""
    import sessguard            # 함수 안 — sessguard 가 싣는 모듈이 많아 읽기만 하는 이 모듈은 쓸 때 싣는다
    try:
        pc, why = sessguard.far_hold(conn, iid, room=room)
        return sessguard.wait_why(pc) if pc else why
    except sessguard.RegistryError:
        return ""


# 새 세션만 막는 까닭(이슈 #20419) — 산 세션에 깨우기 글을 넣는 것은 띄우기가 아니라서 이것들은 그 전달을 막지 않는다. 착지
# 깨우기(`batch._resume_self` → `_wake_same_issue`)가 먼저 쓰던 선이다. 사람 보류와 예약은 그 세션에게도 지금 할 일이 없다는
# 뜻이라 전달까지 막는다. 「사람이 띄울 판」(`hold:no-launch`)을 여기서 빼면 `--wait` 를 건 산 세션이 착지 글을 못 받고 선다(#20223).
# `room` 은 `far` 가운데 닿는 PC 가 지금 새 세션을 못 받는 것(자리가 찼다, 빼 두었다)이다(이슈 #20676).
NEW_ONLY = ("arch", "manual", "dblock", "pin", "room")


def block(conn, row, *, by, today=None, skip=()) -> str | None:
    """`by` 길로 이 이슈(행)를 띄우면 안 되는 까닭 하나, 없으면 None. 모르는 `by` 는 KeyError 다. `skip` 의 까닭은 보지 않는다."""
    sees = _SEES[by]
    if row is None or not sees:
        return None
    today = today or tracker.today_str()
    for key in sees:
        if key in skip:
            continue
        why = far(conn, row["id"], room=False) if key == "far" and "room" in skip else _why(key, conn, row, by, today)
        if why:
            return why
    # 판 2 앞의 기계가 세운 기다림 보류 — 날짜 깨우기만 풀고 띄운다. 위 까닭이 하나도 안 서도(장부만 바뀌었다) 보류 위로 안 띄운다
    return "판 기다림으로 보류 중이다" if row["state"] == "hold" and by != "date" else None


def live_block(conn, row, *, by, today=None) -> str | None:
    """`by` 길이 이 이슈의 **산 세션에 글을 넣는 것**까지 막는 까닭, 없으면 None — `block()` 에서 새 세션만 막는 까닭
    (`NEW_ONLY`)을 뺀 것이다(이슈 #20419)."""
    return block(conn, row, by=by, today=today, skip=NEW_ONLY)


def acct_pc(conn, iid, repo=None) -> str:
    """이슈 `iid` 의 새 세션이 쓸 계정이 있는 PC, 관제소 PC 면 빈 글 — 다른 PC 가 없으면 SQL 도 파일도 안 본다. 못 읽으면 빈 글이다: 발사 앞의 가드가 거절한다."""
    import sessguard            # 함수 안 — `far` 와 같다
    try:
        return sessguard.launch_pc(conn, iid, repo=repo)
    except sessguard.RegistryError:
        return ""


def acct_pcs(conn, iids) -> dict:
    """`acct_pc` 를 이슈 여럿에 한꺼번에 → {이슈: PC}. PC 의 형편은 한 번만 읽는다."""
    if not iids or not many(conn):
        return dict.fromkeys(iids, "")
    import sessguard            # 함수 안 — `far` 와 같다
    try:
        with sessguard._paged(sessguard._Page(conn, iids)):
            return {i: acct_pc(conn, i) for i in iids}
    except sqlite3.Error:
        return dict.fromkeys(iids, "")


def split(conn, by, rows):
    """길 `by` 로 띄울 이슈 행들 가운데 갈 PC 의 계정에 여유가 있는 것만. 다른 PC 가 없으면 모두이거나 하나도 없다."""
    held = {}

    def full(pc):
        if pc not in held:
            held[pc] = acct_block(conn, by, pc=pc)
        return held[pc]
    pcs = acct_pcs(conn, [r["id"] for r in rows])
    return [r for r in rows if not full(pcs[r["id"]])]


def all_full(conn, by) -> bool:
    """계정 여유를 이슈를 보기 전에 한 번에 물을 수 있고 그 답이 「막는다」인가 — 다른 PC 가 있으면 이슈마다 갈 곳의 계정이 달라 거짓이다(`split` 이 가른다)."""
    return not many(conn) and bool(acct_block(conn, by))


def many(conn) -> bool:
    """세션이 다른 PC 에서도 뜨는 관제소인가. 못 읽으면 그렇다고 본다 — 이슈마다 물어도 답은 같다. 「세션까지」로 등록한 PC 도 다른 PC 의 거울도 없으면
    파일만 보고 답한다: 대기열 tick 은 프로세스마다 새로 떠서, 세션 행까지 물으면 PC 하나인 관제소의 SQL 이 는다."""
    import pclink               # 함수 안 — `far` 와 같다
    import sessguard
    try:
        return (pclink.wants_any() or any(pc != sessguard.mirror.LOOP for pc in sessguard._pcs())) and sessguard.has_far()
    except sessguard.RegistryError:
        return True


def acct_block(conn, by: str, *, iid=None, pc: str = "", now: float | None = None) -> str | None:
    """`by` 길의 자동 발사를 계정 여유가 막으면 그 까닭, 아니면 None.

    활성 계정의 주간 사용 % 가 `launch.acct_floor` 이상이면 막는다 — 자동 전환이 켜져 있으면 활성 계정과 바꿀 계정 중 여유가 큰 쪽으로 판정한다
    (이슈 #20275, `acctroom` 머리글). 기준 0 은 끔이고, 스냅숏이 없거나 낡았으면
    (`acctroom.read` 가 None) 막지 않는다. `block()` 에 넣지 않는 까닭은 머리말.

    Claude 로 가지 않는 자동 발사(`driver.launches_claude` 가 거짓)는 막지 않는다 — 계정 여유는 Claude 의 것이다(이슈 #20632).
    `askdraft` 같은 짧은 호출은 아직 Claude 라 그대로 막는다.

    계정은 띄울 PC 의 것이다(이슈 #20676): `iid` 를 주면 그 이슈가 뜰 PC, `pc` 를 주면 그 PC, 둘 다 없으면 관제소 PC 다."""
    if by not in ACCT_BYS:
        return None
    floor = defaults.get(conn, "launch.acct_floor")
    if not floor:
        return None
    pc = pc or (acct_pc(conn, iid) if iid else "")
    room = acctroom.read(now=now, pc=pc)
    if room is None:
        return None
    pct, name, _age = room
    if pct < floor or (by != "askdraft" and not driver.launches_claude(conn)):
        return None
    return f"{ACCT_HEAD}({f'{pc} 의 ' if pc else ''}{name} 주간 {pct}%, 기준 {floor}%)"


class Room(NamedTuple):
    """계정 여유 판정 한 벌(이슈 #20485 3-2)."""
    state: str          # off(기준 0·Claude 로 안 감) · unknown(사용량을 못 읽음) · full(기준 이상) · room
    pct: int | None
    name: str
    floor: int
    resets_at: str | None


def room_state(conn, *, now=None, pc: str = "") -> Room:
    """계정 여유 판정 한 벌(이슈 #20485 3-2) — 예약 창 상태 줄과 `batch.resume_on_acct` 가 같이 읽는다. `acct_block` 과 같은 잣대다
    (Claude 로 가지 않으면 기준 0 처럼 `off`). `pc` 는 세션이 뜰 작업자다."""
    floor = defaults.get(conn, "launch.acct_floor")
    if not floor or not driver.launches_claude(conn):
        return Room("off", None, "", 0, None)
    j = acctroom.judged(now=now, pc=pc)
    if j is None:
        return Room("unknown", None, "", floor, None)
    return Room("full" if j["pct"] >= floor else "room", j["pct"], j["name"], floor, j["resets_at"])


def is_acct(why: str | None) -> bool:
    """까닭이 계정 여유 브레이크의 것인가."""
    return bool(why) and why.startswith(ACCT_HEAD)


def is_pin(why: str | None) -> bool:
    """까닭이 구동기 표식의 것인가(`driver.pin_refusal`)."""
    return bool(why) and why.startswith(driver.PIN_HEAD)


def is_told(why: str | None) -> bool:
    """까닭이 사람 손이 가야 풀리는 기다림인가 — 구동기 표식과, 갈 PC 에 갖출 것이 모자란 것이다. 저절로 띄우는 길이 `issues.tell_pin` 에 준다."""
    return is_pin(why) or bool(farwait.short_of(why))


def is_far(why: str | None) -> bool:
    """까닭이 다른 PC 인가(이슈 #20676) — 그 PC 가 돌아오거나 정산되면 풀려, 「발사는 관제소에서」가 안 맞는다."""
    import sessguard            # 함수 안 — `far` 와 같다
    return sessguard.is_far_why(why)


def held_line(why: str, *, requeued: bool = True) -> str:
    """막힌 발사의 응답 한 줄(`issues._auto_launch` 의 반환). 계정 여유면 관제소가 다시 띄운다는 꼬리를 단다.

    `requeued=False` 는 그 줄을 받은 자리가 맡기지도(`wait:acct`) 다시 고르지도(승인 대기열 tick·`wait:slot`) 않을 때다 — 그때
    계정 여유 꼬리는 「다시 불러라」다. 계정 여유가 아닌 까닭은 어느 쪽이든 「발사는 관제소에서」다.
    세션이 다른 PC 에 있으면 꼬리가 없다 — 관제소에서 눌러도 안 뜬다."""
    if is_far(why):
        return f"{HELD_HEAD} {why}"
    if not is_acct(why):
        return f"{HELD_HEAD} {why}{_HELD_TAIL}"
    return f"{HELD_HEAD} {why}{_ACCT_TAIL if requeued else _ACCT_CALL_AGAIN_TAIL}"


def held_why(line: str) -> str | None:
    """발사 줄이 막힌 줄이면 그 까닭(꼬리 셋 다 벗긴다), 아니면 None."""
    if not line.startswith(HELD_HEAD):
        return None
    why = line[len(HELD_HEAD):].strip()
    for tail in (_HELD_TAIL, _ACCT_TAIL, _ACCT_CALL_AGAIN_TAIL):
        why = why.removesuffix(tail.strip())
    return why.strip()
