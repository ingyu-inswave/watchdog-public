"""다시 챙길 날 넣기·지우기·되돌리기(이슈 #20147 작업 5) — 사람이 화면의 「다시 챙길 날」 창에서 누른 것을 검사하고 쓴다.

검사와 쓰기는 쓰기 잠금(`BEGIN IMMEDIATE`) 하나 안이다(`resvact._locked` 와 같은 꼴). 화면을 그린 뒤 다른 탭이나 세션이 바꾼 날짜는
`was`(그릴 때의 「날짜|첫날」)로 견주고, 거절하면 아무것도 안 남는다. 부르는 쪽은 열린 트랜잭션 없이 부른다.

- 넣기(`put`) — 처음 걸기, 날짜 다시 잡기, 글이나 첫날만 고치기(규칙 카), 그냥 보관을 다시 챙길 날로 바꾸기(판단 4, 날짜는 그대로).
- 지우기(`clear`) — 세 칸을 비운다. 미룬 사이 때가 지난 예약·이미 온 사건·결정 재개 표식·승인 대기열에 들 이슈는 「사람이 띄울 판」
  표식을 **먼저** 달고 날짜를 지운다(규칙 나, 한 커밋) — 표식 없이 날짜만 빈 순간이 있으면 자동 길이 그 이슈를 집는다.
- 되돌리기(`undo`) — 받은 `undo` 칸 그대로 세 칸을 되살리고, 지우기가 단 표식을 뗀다. 기록 줄은 안 지우고 한 줄을 더한다(규칙 하).

기다리는 것(`wait_note`)은 어떤 로그 줄에도 적지 않는다. `issues`·`batch` 를 싣지 않는다(`recheck_view` 가 `issues` 를 늦게 싣는다)."""
import chain_state
import flow
import recheck
import reserve
import tracker

SAME = "바꾼 것이 없다"
TOO_EARLY = "내일부터 고를 수 있다"
CLOSED = "닫힌 이슈다"
STALE = "그새 바뀌었다 — 창을 다시 연다. 아무것도 바꾸지 않았다"
UNDO_STALE = "그새 바뀌었다 — 되돌리지 않았다"
UNDONE = "되돌렸다"
NOTE_ONLY = "적은 것을 바꿨다"
BAD_SINCE = "기다린 첫날은 오늘이나 그 앞 날짜다. 아무것도 바꾸지 않았다"
_BUCKET_NAME = {k: label for k, label, _m in flow.BUCKETS}


def was_of(row):
    """화면이 그릴 때 싣는 지금 값 — `"2026-12-16|2026-12-09"`(날짜|첫날). 그냥 보관은 `"2026-12-15|"`, 아무것도 없으면 `"|"`."""
    return f"{row.get('archived_until') or ''}|{row.get('wait_since') or ''}"


def head(row):
    """알림 막대 첫 줄 — `#90102 고객사 나 — 새 버전 전달`."""
    return f"#{row['id']} {row['title']}"


def _today(now):
    return now.strftime("%Y-%m-%d")


def _tags(row):
    return [t for t in (row.get("tags") or "").split(",") if t]


def needs_manual(conn, row, now):
    """날짜를 지우면 사람이 띄울 판으로 둘 이슈인가(규칙 나, 계획 1절 나) — 넷 가운데 하나라도 맞으면 True.
    지난 예약, 사건 예약 꼬리표가 있고 그 사건이 이미 왔다(`chain_state._b4`), `wait:decision` 이 있는데 답 안 한 결정이 없다,
    담당이 `claude` 이고 열림이다(승인 대기열 후보). 이미 표식이 있으면 그것도 사람이 띄울 판이다."""
    tags = _tags(row)
    if tracker.NO_LAUNCH_TAG in tags:
        return True
    resv = reserve.of(conn, row, _today(now))
    if resv is not None and resv.past:
        return True
    if chain_state._b4(conn, row, now) is not None:
        return True
    if tracker.WAIT_DECISION_TAG in tags and not tracker.unanswered_decisions(conn, row["id"]):
        return True
    return row.get("owner") == "claude" and row.get("state") == "open"


def _blank(row):
    return dict(row, archived_until=None, wait_since="", wait_note="")


def dest(conn, row, now):
    """날짜를 지우면 가는 구획 이름 — 「진행 중」·「예약」·「내 차례」·「대기」. 표식을 다는 이슈는 표식이 선 뒤로 재서 「사람이 띄울
    판」의 자리(내 차례, 일부러 미룬 것이면 대기 — `chain_state.manual_mine`, 이슈 #20579)를 말한다."""
    row2 = _blank(row)
    if needs_manual(conn, row2, now) and tracker.NO_LAUNCH_TAG not in _tags(row2):
        row2["tags"] = tracker.norm_tags(",".join((*_tags(row2), tracker.NO_LAUNCH_TAG)))
    try:
        turn = chain_state.kind_of(conn, row2, live=None, today=_today(now))
        got = flow.bucket_if(conn, row2, turn, now=now)
    except Exception:                                       # noqa: BLE001 — 구획을 못 재도 지우기는 막지 않는다
        return _BUCKET_NAME["wait"]
    return _BUCKET_NAME.get(got, _BUCKET_NAME["wait"]) if got in ("run", "resv", "me") else _BUCKET_NAME["wait"]


def clear_note(conn, row, now):
    """창의 지우는 줄 아래 글(4.2 「지우는 줄」)."""
    if needs_manual(conn, _blank(row), now):
        return f"기다리는 것과 첫날도 지운다. 「{dest(conn, row, now)}」로 가고 직접 띄울 때까지 안 뜬다"
    return f"기다리는 것과 첫날도 지운다. 「{dest(conn, row, now)}」로 간다"


def read_only(conn, iid):
    """떠난 콘솔의 팀 이슈면 그 까닭(`teamschema.READONLY_MSG`), 아니면 "" — 팀 사본은 읽기 전용이라 쓰면 트리거
    (`ro_issue_log_insert`)가 DB 오류로 끊는다. 미리 걸러 글로 거절한다(`resvact.cancel_blocked` 와 같은 판정)."""
    ts = tracker.teamsync_for_issue(conn, iid)
    if ts is None or not ts.is_left(conn):
        return ""
    import teamschema  # 함수 안 — 팀 사본이 있는 콘솔만 싣는다
    return teamschema.READONLY_MSG


def _locked(conn, iid, work):
    """쓰기 잠금을 쥐고 이슈 행을 읽어 `work(row)` → (코드, 글, 덧). 200 이면 커밋하고, 거절이나 예외면 되돌린다."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = tracker.get(conn, iid)
        if row is None or row["kind"] in tracker.HIDDEN_KINDS:
            return 404, f"없는 이슈다: #{iid}", {}
        if row["state"] == "done":
            return 409, CLOSED, {}
        why = read_only(conn, iid)
        if why:
            return 409, why, {}
        code, said, extra = work(row)
        if code == 200:
            conn.commit()
        return code, said, extra
    finally:
        if conn.in_transaction:
            conn.rollback()


def put(conn, iid, *, at, day="", note="", since="", was, now):
    """다시 챙길 날을 넣거나 고친다 → (코드, 한 일이나 까닭, {"head", "undo"}).

    `at` 은 `keep`(지금 날짜 그대로)·날짜·`pick`(그때는 `day`), `since` 는 기다린 첫날(비면 지금 첫날, 없으면 오늘), `was` 는 `was_of` 꼴.
    날짜를 바꾸면 오늘 이하는 고를 수 없다(400 `내일부터 고를 수 있다`). 지난 다시 챙길 날을 그대로 두고 글이나 첫날만 고치는 것은 받는다.
    아무것도 안 바뀌면 400 `바꾼 것이 없다`. 담당이 남인 팀 이슈에도 넣는다(규칙 아) — 담당 칸은 안 건드린다."""
    today = _today(now)

    def work(row):
        if was_of(row) != (was or ""):
            return 409, STALE, {}
        cur, on = row.get("archived_until") or "", recheck.on(row)
        if at == "keep":
            target = cur if cur and (on or cur > today) else ""
        else:
            target = (day if at == "pick" else at or "").strip()
        if not tracker._is_day(target) or (target != cur and target <= today) or (not on and target <= today):
            return 400, TOO_EARLY, {}
        first = (since or "").strip() or row.get("wait_since") or today
        if not tracker._is_day(first) or first > today:
            return 400, BAD_SINCE, {}
        text = recheck.clean_note(note)
        moved = not on or target != cur
        if not moved and text == (row.get("wait_note") or "") and first == row.get("wait_since"):
            return 400, SAME, {}
        prev = tracker.recheck_set(conn, iid, target, first, text, commit=False)
        if prev is None:
            return 400, TOO_EARLY, {}
        said = f"{recheck.day(target)}에 다시 챙긴다 · 보관함에 있다" if moved else NOTE_ONLY
        undo = {"act": "undo", "until": prev[0], "since": prev[1], "note": prev[2], "cur": f"{target}|{first}"}
        return 200, said, {"head": head(row), "undo": undo}
    return _locked(conn, iid, work)


def clear(conn, iid, *, was, now):
    """다시 챙길 날을 지운다 → (코드, 한 일이나 까닭, {"head", "undo"}). 규칙 나에 걸리면 표식을 먼저 달고(원래 없을 때만,
    `undo["tag"]="1"`) 날짜를 지운다 — 한 트랜잭션이다. 가는 구획(`dest`)은 세션 목록까지 읽어 잠금 밖에서 먼저 잰다."""
    first = tracker.get(conn, iid)
    where = dest(conn, first, now) if first is not None else ""

    def work(row):
        if not recheck.on(row):
            return 409, "다시 챙길 날이 걸려 있지 않다. 아무것도 바꾸지 않았다", {}
        if was_of(row) != (was or ""):
            return 409, STALE, {}
        manual = needs_manual(conn, _blank(row), now)
        tagged = manual and tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG, commit=False)
        prev = tracker.recheck_clear(conn, iid, commit=False)
        if prev is None:
            return 409, STALE, {}
        undo = {"act": "undo", "until": prev[0], "since": prev[1], "note": prev[2], "cur": "|"}
        if tagged:
            undo["tag"] = "1"
        return 200, f"날짜를 지웠다 · 「{where}」에 있다", {"head": head(row), "undo": undo}
    return _locked(conn, iid, work)


def undo(conn, iid, form, *, now):
    """`put`·`clear` 가 준 `undo` 칸 그대로 → (코드, 글). 지금 값이 `cur` 와 다르면 409 이고 아무것도 안 쓴다. 세 칸을 되살리고
    (지난 날짜도 받는다 — 사람이 이미 넣었던 값이다) 로그 `다시 챙길 날 되돌림`, `tag=1` 이면 지우기가 단 표식을 뗀다."""
    def f(name):
        v = form.get(name, "")
        return (v[0] if v else "") if isinstance(v, list) else (v or "")
    until, since, note, cur = f("until"), f("since"), f("note"), f("cur")
    if (until and not tracker._is_day(until)) or (since and not (tracker._is_day(since) and until)):
        return 400, "되돌릴 값이 맞지 않다. 아무것도 바꾸지 않았다"

    def work(row):
        if was_of(row) != cur:
            return 409, UNDO_STALE, {}
        if since:
            tracker.recheck_restore(conn, iid, until, since, note, commit=False)
        else:                                               # 처음 넣기나 그냥 보관 바꾸기의 되돌림 — 날짜만(또는 없이) 돌아간다
            conn.execute("UPDATE issue SET archived_until=?, wait_since='', wait_note='', updated=? WHERE id=?",
                         (until or None, tracker._now(), int(iid)))
            tracker.add_log(conn, iid, "다시 챙길 날 되돌림", commit=False)
        if f("tag") == "1":
            tracker.claim_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG, commit=False)
        return 200, UNDONE, {"head": head(row)}
    code, said, _extra = _locked(conn, iid, work)
    return code, said
