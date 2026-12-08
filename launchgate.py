"""자동 발사 문(이슈 #20018, 설계 `specs/2026-12-07-reserve-diagnose-design.md` 4절).

사람이 안 누른 발사가 이 이슈를 띄워도 되는지를 여기 하나가 답한다. 고르는 쪽이 한 번 묻고 `issues._auto_launch` 가 발사
바로 앞에서 한 번 더 묻는다. 막힌 것은 발사 실패가 아니다 — 로그도 알림도 없고, 막은 것이 풀리면 그 길이 다시 본다.
발사하는 자리와 자리마다의 `by` 는 `tracker.launch_queue` 주석이 센다.

읽기만 한다. `issues`·`batch` 가 이 모듈을 싣으므로 그쪽을 싣지 않는다."""
import pan_ledger
import reserve
import secretary_ledger
import tracker

HELD_HEAD = "launch-held:"
_HELD_TAIL = " (발사는 관제소에서)"

# 길(`by`)마다 보는 까닭 — 앞의 것이 먼저 말한다. 안 보는 것의 까닭:
#   date    자기 날짜라 예약이 막지 않는다
#   event   기본값 결정을 열어 둔 채 잇는 것이 정상 길이라 열린 결정을 안 본다. 선행은 머지 대기자 고르기가 따로 본다
#   own     세션이 방금 밝힌 뜻이거나 자기 머지를 기다린 것이라 예약까지 이긴다
#   answer  사람의 답이 방아쇠라 사람이 띄울 판도 지나간다. 상시 비서면 남은 결정의 차단도 지나간다(`_why` 의 dblock)
#   daily   상시 비서의 새벽 교체다(이슈 #20111). 비서의 카드와 원장은 서로 다른 부탁이라 사람이 세운 것만 본다
#   hand    사람이 누른 띄우기다
_SEES = {
    "queue": ("hold", "arch", "manual", "ask", "dblock", "dep", "resv"),
    "date": ("hold", "arch", "manual", "ask", "dblock", "dep"),
    "event": ("hold", "arch", "manual", "dblock", "resv"),
    "own": ("hold", "arch", "manual", "dblock"),
    "answer": ("hold", "arch", "dblock"),
    "daily": ("hold", "arch", "manual"),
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
    if key == "arch":
        until = row["archived_until"] or ""
        return f"{until[5:]} 까지 보관 중이다" if until > today else ""
    if key == "manual":         # 넘긴 세션, 발사 실패, 예약 취소가 같은 표식을 단다 — 셋에 다 맞는 말만 한다(`diagnose.mark_by` 가 가른다)
        return "사람이 띄울 판이다" if tracker.NO_LAUNCH_TAG in (row["tags"] or "").split(",") else ""
    if key == "ask":
        left = tracker.unanswered_decisions(conn, iid)
        return f"답을 기다리는 결정이 있다({iid}.{left[0]['seq']})" if left else ""
    if key == "dblock":
        if by == "answer" and secretary_ledger.is_secretary(row):       # 비서의 카드는 서로 다른 부탁이다(이슈 #20111)
            return ""
        return "기한 넘긴 결정이 발사를 막고 있다" if decision_blocked(conn, row) else ""
    if key == "dep":
        deps = tracker.open_blockers_map(conn, [iid]).get(iid)
        return f"선행 {', '.join(f'#{d}' for d in deps)} 가 안 끝났다" if deps else ""
    r = reserve.of(conn, row, today)
    if r is None or (r.past and by != "queue"):         # 지난 예약은 사람이 누를 차례다 — 대기열만 이것까지 막는다
        return ""
    return f"지난 예약이다({r.at[5:]})" if r.past else f"{r.at[5:]} 예약이다"


def block(conn, row, *, by, today=None) -> str | None:
    """`by` 길로 이 이슈(행)를 띄우면 안 되는 까닭 하나, 없으면 None. 모르는 `by` 는 KeyError 다."""
    sees = _SEES[by]
    if row is None or not sees:
        return None
    today = today or tracker.today_str()
    for key in sees:
        why = _why(key, conn, row, by, today)
        if why:
            return why
    # 판 2 앞의 기계가 세운 기다림 보류 — 날짜 깨우기만 풀고 띄운다. 위 까닭이 하나도 안 서도(장부만 바뀌었다) 보류 위로 안 띄운다
    return "판 기다림으로 보류 중이다" if row["state"] == "hold" and by != "date" else None


def held_line(why: str) -> str:
    """막힌 발사의 응답 한 줄(`issues._auto_launch` 의 반환)."""
    return f"{HELD_HEAD} {why}{_HELD_TAIL}"


def held_why(line: str) -> str | None:
    """발사 줄이 막힌 줄이면 그 까닭, 아니면 None."""
    return line[len(HELD_HEAD):].strip().removesuffix(_HELD_TAIL.strip()).strip() if line.startswith(HELD_HEAD) else None
