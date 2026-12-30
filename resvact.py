"""예약 걸기와 취소(이슈 #20018 판 4) — 사람은 화면에서(`book`·`cancel`), 세션은 `issue-followup --wait-until <날짜>[T<시각>]`·`--wait-room` 으로(`put`) 건다. 거는 것은 때(날짜·시각)나 「계정 여유가 돌아오면」이다.

어디에 적을지는 `reserve.target_pan` 이 정한다. 그 판 하나를 기다림으로 두면 예약이 되는 판이 있으면 판 장부에, 없으면 이슈 행의 칸에
적는다. 읽는 쪽은 둘을 가르지 않는다(`reserve`).

검사와 쓰기는 쓰기 잠금(`BEGIN IMMEDIATE`) 하나 안이다. 화면을 그린 뒤 다른 탭이나 세션이 바꾼 예약은 잠금 안에서 다시 읽어 견주고,
거절하면 아무것도 안 남는다. 부르는 쪽은 열린 트랜잭션 없이 부른다. `issues`·`batch` 를 싣지 않는다(`issues` 가 이 모듈을 싣는다)."""
import datetime as _dt
import json
import re

import chain_state
import condwake
import config
import coord
import defaults
import disposition
import driver
import launchgate
import pan_ledger
import farwait
import reserve
import resvtime
import tracker

BOOK_HEAD, CANCEL_HEAD = "[예약]", reserve.CANCEL_HEAD      # 이슈 로그의 머리
SAME = "아무것도 바꾸지 않았다"
TEAM_NO_PAN = "팀 이슈는 남은 판이 하나일 때만 예약한다 — 이 예약은 이 PC 에만 남는다"
TEAM_RISING = "팀으로 올리는 중이다. 올라간 뒤에 예약한다"
TEAM_STUCK = "팀으로 올리기가 막혔다. 다시 올린 뒤에 예약한다"
_NOT_MINE = "담당이 아니다"                              # `teamsync.launch_check` 의 담당 거절 — 사람이 누르면 통과하므로 담당은 `unfit` 이 본다
_BREAK = re.compile(r"\s*[\x00-\x1f\x7f\x85  ]+\s*")
ROOM_WORD = chain_state.WAIT_WORD[tracker.WAIT_ACCT_TAG].removeprefix("예약 · ")     # 「계정 여유가 돌아오면」(이슈 #20485 3-2)
ROOM_WHY = "계정 여유 예약"                                # 맡김 사건의 `why` — 엔진이 맡긴 것과 가르는 것은 `wake.room` 이다
API_AWAY = "발사가 API 구동기로 가서"                  # 계정 여유 기준이 안 걸리는 관제소의 까닭(이슈 #20632)


class Said(str):
    """거절 글 — `field` 는 창이 그 글을 세울 칸(`time`·`early`), 비면 거절 띠다(이슈 #20485 3-2)."""
    field = ""


def _said(text, field=""):
    s = Said(text)
    s.field = field
    return s


def squash(text):
    return " ".join((text or "").split())


def clean_cond(cond):
    """조건 글 — 줄바꿈과 제어 문자는 빈칸 하나로(장부의 상태 줄은 한 줄이다). 비운 조건 대신 장부에 적는 글도 빈 글이다."""
    c = _BREAK.sub(" ", cond or "").strip()
    return "" if c == reserve.COND_BLANK else c


def followup_hint(iid):
    """세션이 예약을 거는 명령 — 세션의 보류와 화면 예약을 거절하는 글이 같이 쓴다."""
    return (f'{config.CLI_BIN}/issue-followup {iid} "<제목>" --wait-until <날짜[THH:MM]> --cond "<조건>"'
            f" (판 장부 이슈면 --pan <판> 도, {condwake.GUIDE_SHORT}, 계정 여유가 돌아올 때까지면 --wait-room)")


def unfit(conn, row, resv=None):
    """예약을 걸 수 없는 종류의 이슈면 그 까닭, 아니면 "" — 조정 이슈, 조각, 옮기는 중, 팀으로 올라갈 차례, 남의 담당이거나 적을 판이
    없는 팀 이슈."""
    iid = row["id"]
    if coord.is_coord(row):
        return "조정 이슈는 이슈 조정자가 맡는다"
    cid = coord.parent_coord(conn, iid, row)
    if cid:
        return f"조정 이슈 #{cid} 의 하위 이슈는 이슈 조정자가 띄운다"
    if tracker.MIGRATE_HOLD_TAG in (row["tags"] or "").split(","):
        return "팀 콘솔로 옮기는 중이다"
    ts = tracker.teamsync_for_issue(conn, iid)
    if ts is None:
        return _rising(conn, iid)
    why, _old = ts.launch_check(iid, conn=conn)
    if why and not why.startswith(_NOT_MINE):
        return why
    who, me = row["assignee"] or "", ts.login(conn)
    if not me or who not in ("", me):                    # 그날은 담당의 PC 가 띄운다. 담당이 비었으면 `book` 이 나를 담당으로 세운다
        return f"{_NOT_MINE}(담당 {who or '없음'})"
    return "" if reserve.target_pan(pan_ledger.parse_ledger(row["body"] or ""), resv) else TEAM_NO_PAN


def _rising(conn, iid):
    """못 닿아 개인 번호로 만든 팀 이슈가 아직 안 올라갔으면 그 까닭 — 사람 손 없이 올라가며(`teampromote.auto_pending`) 이 번호가 닫혀
    예약이 조용히 사라진다. 떠난 콘솔은 아무것도 안 올린다."""
    ts = tracker._teamsync(conn)
    if ts is None or ts.is_left(conn):
        return ""
    r = conn.execute("SELECT state FROM team_pending WHERE issue_id=?", (iid,)).fetchone()
    return "" if r is None else TEAM_STUCK if r["state"] == "held" else TEAM_RISING


def blocked(conn, row, resv=None):
    """사람이 화면에서 지금 예약을 걸 수 없는 까닭, 걸 수 있으면 "" — 단추와 창도 이 답을 읽는다. `resv` 는 `reserve.of` 의 답이다."""
    if row["state"] == "done":
        return "닫힌 이슈다"
    if chain_state._human_hold(conn, row):
        return "사람이 보류했다. 보류를 풀고 예약한다"
    return unfit(conn, row, resv)


def cancel_blocked(conn, row):
    """사람이 화면에서 지금 예약을 취소할 수 없는 까닭, 취소할 수 있으면 "". 취소할 예약이 있는지는 안 본다."""
    if row["state"] == "done":
        return "닫힌 이슈다"
    if chain_state._human_hold(conn, row):
        return "사람이 보류했다. 보류를 풀고 취소한다"
    ts = tracker.teamsync_for_issue(conn, row["id"])
    return ts.launch_check(row["id"], conn=conn)[0] if ts is not None and ts.is_left(conn) else ""      # 떠난 팀의 사본은 읽기 전용이다


def waits_of(row):
    """이 이슈가 기다리는 사건의 태그 — 취소가 함께 걷는다."""
    tags = (row["tags"] or "").split(",")
    return [t for t in chain_state.WAIT_WORD if t in tags]


def now_was(conn, row, old):
    """창의 `was`(낙관 잠금) — 계정 여유 예약이면 "room", 정한 때면 `YYYY-MM-DDTHH:MM`, 예약이 없으면 ""(이슈 #20485 3-2)."""
    if reserve.room(conn, row) is not None:
        return "room"
    return reserve.stamp(old) if old else ""


def _same_was(was, cur, old):
    """창을 그린 뒤 예약이 그대로인가 — 옛 창이 보낸 날짜만 `was` 는 08:00 예약과 같은 것으로 본다."""
    if was == cur:
        return True
    return (old is not None and len(was) == 10 and was == old.at and old.hm == resvtime.LEGACY_AT
            and cur == reserve.stamp(old))


def bad_when(day, hm, now, old=None):
    """화면에서 고를 수 없는 때면 그 까닭, 아니면 "". 그대로 두는 지금 예약(`old`, 지나지 않은 것)은 지난 때여도 둔다(조건만 고치기)."""
    if not tracker._is_day(day):
        return f"날짜 꼴이 아니다: {day!r}"
    if day < now[:10]:
        return f"{day[5:]} 은 지난 날짜다"
    keep = old is not None and not old.past and (old.at, old.hm) == (day, hm)
    if not keep and resvtime.too_early(day, hm, now):
        late = resvtime.stamp(day, hm) <= now[:16]
        return f"{resvtime.text(day, hm)} 은 {'지났다' if late else '5분이 안 남았다'} — 시각을 늦춘다"
    return ""


def _session_refusal(iid):
    if not disposition.from_session():
        return ""
    return f"세션은 화면 주소로 예약을 바꾸지 못한다 — {SAME}. 기다리는 것이면 {followup_hint(iid)}"


def _stale(resv, rm, today):
    now = (f"「{chain_state.WAIT_WORD[tracker.WAIT_ACCT_TAG]}」이다" if rm else
           f"「{reserve.word(resv, today)}」다" if resv else "예약이 없다")
    return 409, f"그새 바뀌었다 — 지금은 {now}. {SAME}"


def _locked(conn, iid, work):
    """쓰기 잠금을 쥐고 이슈 행을 읽어 `work(row)` — 200 이면 커밋하고, 거절이나 예외면 되돌린다."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = tracker.get(conn, iid)
        if row is None or row["kind"] in tracker.HIDDEN_KINDS:         # 조각·일반 대화는 이슈가 아니라 깨우기가 안 본다(`issue_task`)
            return 404, f"없는 이슈다: #{iid}"
        code, said = work(row)
        if code == 200:
            conn.commit()
        return code, said
    finally:
        if conn.in_transaction:
            conn.rollback()


def book(conn, iid, at, cond, *, was, hm="", early=None):
    """사람이 예약을 걸거나 바꾼다 → (코드, 한 일이나 까닭). `was` 는 화면을 그릴 때의 예약(`now_was`, 없으면 "")이다.
    `at` 은 날짜나 `room`(계정 여유가 돌아오면), `hm` 은 시각(비면 설정 「예약 시각 기본값」), `early` 는 창의 「더 일찍 띄울 조건」 칸
    글이고 None 이면 지금 표지를 그대로 둔다(세션이 단 문법 밖 표지 포함). 칸이 있는 거절은 `Said.field` 를 단다(이슈 #20485 3-2).

    산 세션이 있어도 막지 않는다 — 그때 그 세션에 글로 전한다. 같은 때로 다시 걸어도 쓴다 — 발사 실패 뒤에 잡은 예약이라는 사건이 있어야
    화면이 예약이라고 한다(`reserve.made_after`)."""
    if why := _session_refusal(iid):
        return 409, why
    at, now = (at or "").strip(), tracker._now()

    def work(row):
        old, rm = reserve.of(conn, row, now[:10]), reserve.room(conn, row)
        if why := blocked(conn, row, old):
            return 409, f"{why}. {SAME}"
        if not _same_was(was or "", now_was(conn, row, old), old):
            return _stale(old, rm, now[:10])
        if at == "room":
            return _write_room(conn, row, old, rm, cond, now)
        hm2 = resvtime.parse_hm(hm) if hm else defaults.get(conn, "resv.default_time")
        if hm2 is None:
            return 400, _said(f"시각 꼴이 아니다: {hm!r} — 18:30 처럼 쓴다. {SAME}", "time")
        if why := bad_when(at, hm2, now, None if rm else old):
            return 400, _said(f"{why}. {SAME}", "" if why.startswith("날짜 꼴") else "time")
        base = clean_cond(condwake.strip(cond))
        prev = condwake.mark_body(old.cond) if old else ""
        if early is None or squash(early) == squash(prev):
            full = f"{base} [{condwake.MARK}: {prev}]".strip() if prev else base
        else:
            targets = condwake.parse_items(early)
            if targets is None:
                return 400, _said(f"조건 꼴이 아니다: {early!r} — #번호, #번호 판 k, 큐 번호를 쉼표로 잇는다. {SAME}", "early")
            full = condwake.attach(base, targets)
            if targets:
                code, said = condwake.check_new(conn, iid, full)
                if code != 200:
                    return code, _said(f"{said.removesuffix('. 아무것도 남기지 않았다')}. {SAME}", "early")
        ts = tracker.teamsync_for_issue(conn, iid)
        if ts is not None and not row["assignee"]:
            ts.take_over(iid, "", conn=conn)
        return _write(conn, row, old, rm, at, hm2, full, now)
    return _locked(conn, iid, work)


def put(conn, iid, at, cond, *, hm=resvtime.LEGACY_AT, bg=""):
    """세션의 때 인계(`issues._handoff_wait_until`)가 장부 없는 이슈에 거는 예약 → (코드, 까닭). 때와 조건의 검사는 부르는 쪽이
    했다. 닫힌 이슈(부르는 쪽이 다시 연다)와 사람 보류(풀면 되살아난다) 위에도 건다 — 장부 쪽과 같다."""
    now = tracker._now()

    def work(row):
        old = reserve.of(conn, row, now[:10])
        why = unfit(conn, row, old)
        return (409, why) if why else _write(conn, row, old, reserve.room(conn, row), at, hm, cond, now, bg=bg)
    return _locked(conn, iid, work)


def put_room(conn, iid, cond, *, k=0, bg=""):
    """세션의 「계정 여유가 돌아오면」 인계(`issue-followup --wait-room`) → (코드, 까닭). 장부 판은 건드리지 않고 `wake.k` 에만 싣는다
    (설계 6절). 사용량을 못 읽거나 기준이 꺼져 있어도 받는다 — 답의 둘째 문장이 그것을 말한다."""
    now = tracker._now()

    def work(row):
        why = unfit(conn, row, reserve.of(conn, row, now[:10]))
        if why:
            return 409, why
        # 그 판에 이미 기다림 줄이 있으면 그 줄의 때가 깨움 열쇠다 — 열쇠가 비면 깨운 줄이 `판 k  — launched` 로 남아 그 날짜가 와도 또 깬다
        key = next((p.when for p in (pan_ledger.parse_ledger(row["body"]) or []) if k and p.k == k and p.state == "기다림" and p.date), "")
        return _write_room(conn, row, None, reserve.room(conn, row), cond, now, bg=bg, cli=True, k=k, key=key)
    return _locked(conn, iid, work)


def _write(conn, row, old, rm, day, hm, cond, now, *, bg=""):
    """예약을 적고 그때의 발사를 막을 표식을 뗀다 — 커밋하지 않는다. 정한 때는 계정 여유 예약과 엔진이 맡긴 대기를 이긴다
    (`wait:acct` 를 늘 뗀다, 설계 5.4 — 막이는 새 때에도 걸린다). 다른 PC 를 기다리며 맡긴 회차도 이긴다(이슈 #20676)."""
    iid, cond = row["id"], clean_cond(cond)
    gone = chain_state._b4(conn, row, _dt.datetime.fromisoformat(now))       # 안 올 사건을 기다리던 이슈 — 낡은 태그가 뜬 뒤에도 남지 않게
    pan = reserve.target_pan(pan_ledger.parse_ledger(row["body"] or ""), old)
    at, when = resvtime.stamp(day, hm), resvtime.ledger_when(day, hm)
    if pan is None:
        tracker.resv_set(conn, iid, at, cond, commit=False)
    else:
        if pan_ledger.pan_woken(conn, iid, pan.k, when):                     # `apply` 는 글자까지 같은 값을 그냥 지나친다
            return 400, f"{pan_ledger.woken_refusal(pan.k, when)}. {SAME}"
        code, said = pan_ledger.apply(conn, iid, pan.k, f"기다림 {when} — {cond or reserve.COND_BLANK}", commit=False)
        if code != 200:
            return code, said
    for tag in (tracker.NO_LAUNCH_TAG, *tracker.LINE_TAGS, *(chain_state.WAIT_TAGS if gone else ())):
        tracker.claim_issue_tag(conn, iid, tag, commit=False)
    tracker.press_forget(conn, iid, commit=False)
    farwait.no_launch(conn, iid, "때를 새로 정해", commit=False)
    disposition.release_by_hand(conn, iid, commit=False)
    tracker._event(conn, pan_ledger.RESV_ON_EV, iid, bg, f"{pan.k if pan else 0}:{at}")
    prev = ROOM_WORD if rm else resvtime.short(reserve.stamp(old)) if old else ""
    moved = bool(rm) or (old is not None and reserve.stamp(old) != at)
    late, new = at <= now[:16], resvtime.short(at)
    prev_cond = rm.cond if rm else old.cond if old else ""
    tail = f" — {cond}" if cond and not (moved and cond == clean_cond(prev_cond)) else ""
    tracker.add_log(conn, iid, f"{BOOK_HEAD} " + (f"{prev} → {new}" if moved else f"{reserve.NEXT if late else new} 에 띄운다") + tail,
                    commit=False)
    head = "예약을 바꿨다" if old or rm else "예약했다"
    said = f"{head} — {reserve.NEXT}에 띄운다" if late else f"{head} — {day[5:]} {hm} 에 띄운다"
    first = reserve.of(conn, tracker.get(conn, iid), now[:10])
    if first is not None and reserve.stamp(first) < at:                      # 함께 기다리는 다른 판의 때가 더 이르다
        said += f". 판 {first.pan}({resvtime.short(reserve.stamp(first))})이 먼저 뜬다"
    return 200, said


def _write_room(conn, row, old, rm, cond, now, *, bg="", cli=False, k=0, key=""):
    """「계정 여유가 돌아오면」 예약을 적는다(이슈 #20485 3-2, 설계 5.4) — 커밋하지 않는다. 이슈 행 예약과 「더 일찍」 표지를 지우고
    `wait:acct` 와 맡김 사건(`wake.room`)을 남긴다. 장부 예약이면 그 판의 기다림 줄은 두고 `wake` 에 판과 깨움 열쇠를 싣는다.
    창(`cli=False`)은 사용량을 못 읽거나(그 PC 의 계정이 관제소가 모르는 것이면 기다릴 것이 없어 받는다) 기준이 꺼져 있으면 새로 걸지 못한다(지금 예약이 이것이면 조건만 고칠 수 있다)."""
    iid, base = row["id"], clean_cond(condwake.strip(cond))
    pc = launchgate.acct_pc(conn, iid)
    model = launchgate.model_of(conn, iid, "date")
    st = launchgate.room_state(conn, pc=pc, iid=iid, model=model)
    strange = st.state == "unknown" and launchgate.acctroom.strange(pc)        # 쓴 양이 읽힐 날이 없는 계정(이슈 #20676) — 배치가 안 기다리고 띄운다
    # `off` 는 둘이다 — 기준이 0 이거나, 발사가 Claude 로 가지 않는다(이슈 #20632)
    away = bool(st.state == "off" and defaults.get(conn, "launch.acct_floor") and not driver.launches_claude(conn, iid, model))
    if rm is None and not cli and not strange and st.state in ("unknown", "off"):
        why = ("계정 사용량을 못 읽어" if st.state == "unknown" else
               f"{API_AWAY} Claude 계정 여유를 기다릴 일이 없어" if away else "계정 여유 기준이 꺼져 있어")
        return 409, f"{why} 「{ROOM_WORD}」를 고를 수 없다. {SAME}"
    if old is not None and old.pan:                    # 장부 예약 — 판 기다림 줄은 두고(판단 40) 「더 일찍」 표지만 뗀다
        k, key = old.pan, resvtime.ledger_when(old.at, old.hm)
        # 때가 지났거나 이미 깨운 예약은 표지를 안 뗀다 — `pan_ledger.apply` 가 지난 때(409)·깨운 때(400)를 다시 받지 않고, 더 일찍 띄울 일도 없다
        done = resvtime.stamp(old.at, old.hm) <= now[:16] or pan_ledger.pan_woken(conn, iid, old.pan, key)
        if condwake.mark_body(old.cond) and not done:
            code, said = pan_ledger.apply(conn, iid, old.pan,
                                          f"기다림 {key} — {condwake.strip(old.cond) or reserve.COND_BLANK}", commit=False)
            if code != 200:
                return code, said
    else:
        tracker.resv_clear(conn, iid, commit=False)
        tracker.resv_clear(conn, iid, commit=False)
    gone = chain_state._b4(conn, row, _dt.datetime.fromisoformat(now))
    for tag in (tracker.NO_LAUNCH_TAG, *(t for t in (chain_state.WAIT_TAGS if gone else ()) if t != tracker.WAIT_ACCT_TAG)):
        tracker.claim_issue_tag(conn, iid, tag, commit=False)
    farwait.no_launch(conn, iid, "계정 여유가 돌아오면 띄우기로 해", commit=False)
    disposition.release_by_hand(conn, iid, commit=False)
    tracker.line_mark(conn, iid, tracker.WAIT_ACCT_TAG, commit=False)
    tracker.press_forget(conn, iid, commit=False)
    detail = {"by": "date", "why": ROOM_WHY, "wake": {"k": k, "date": key, "room": 1, "cond": base}}
    tracker.add_event(conn, tracker.ACCT_WAIT_EV, issue_id=iid, detail=json.dumps(detail, ensure_ascii=False), commit=False)
    tracker._event(conn, pan_ledger.RESV_ON_EV, iid, bg, f"{k}:room")
    was = ROOM_WORD if rm else resvtime.short(reserve.stamp(old)) if old else ""
    tracker.add_log(conn, iid, f"{BOOK_HEAD} " + (f"{was} → {ROOM_WORD}" if was and not rm else f"{ROOM_WORD} 띄운다")
                    + (f" — {base}" if base else ""), commit=False)
    head = f"{'예약을 바꿨다' if old or rm else '예약했다'} — {ROOM_WORD} 띄운다"
    tail = {"room": f"지금 여유가 있어 다음 차례 {resvtime.next_tick(now)} 에 뜬다",
            "full": f"쓴 양이 {st.floor}% 밑이 되면 10분 안에 뜬다",
            "unknown": (f"{pc} 의 계정은 관제소가 쓴 양을 모르는 것이라 여유를 기다리지 않고 다음 차례(10분 안)에 뜬다" if strange
                        else "지금 계정 사용량을 못 읽는다 — 읽히고 기준 밑이 되면 띄운다"),
            "off": (f"{API_AWAY} 계정 여유를 기다리지 않고 다음 차례(10분 안)에 뜬다" if away
                    else "계정 여유 기준이 꺼져 있어 다음 차례(10분 안)에 뜬다")}[st.state]
    try:
        driver.pick(conn, model, iid)
    except driver.Refused:          # `batch.resume_on_acct` 가 구동기가 돌아올 때까지 그대로 둔다
        tail = "지금은 고른 구동기를 못 써 안 뜬다 — 구동기가 돌아오면 다음 차례에 띄운다"
    return 200, f"{head}. {tail}"


def cancel(conn, iid, *, was):
    """사람이 예약을 취소한다 → (코드, 한 일이나 까닭). 날짜 예약과 사건 예약(`wait:push`·`wait:merge`·`wait:slot`·`wait:acct`)을 함께 걷고 「사람이
    띄울 판」 표식을 단다. `was` 는 `book` 과 같고, 날짜 없는 사건 예약이면 "" 다."""
    if why := _session_refusal(iid):
        return 409, why
    today = tracker._now()[:10]

    def work(row):
        if why := cancel_blocked(conn, row):
            return 409, f"{why}. {SAME}"
        old, rm = reserve.of(conn, row, today), reserve.room(conn, row)
        if not _same_was(was or "", now_was(conn, row, old), old):
            return _stale(old, rm, today)
        waits = waits_of(row)
        if old is None and rm is None and not waits:
            return 409, f"취소할 예약이 없다 — 그새 떴거나 다른 곳에서 취소했다. {SAME}"
        # 표식이 먼저다 — 예약도 표식도 없는 순간이 있으면 승인 대기열이 그 이슈를 집는다.
        tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG, commit=False)
        if old is not None and old.pan:
            code, said = pan_ledger.apply(conn, iid, old.pan, pan_ledger.NONE_VALUE, commit=False)
            if code != 200:
                return code, said
        tracker.resv_clear(conn, iid, commit=False)                           # 장부 예약에 가린 칸도 걷는다 — 장부만 걷으면 그 날짜가 되살아난다
        for tag in waits:
            if tag != tracker.WAIT_PC_TAG:
                tracker.claim_issue_tag(conn, iid, tag, commit=False)
        tracker.press_forget(conn, iid, commit=False)
        farwait.no_launch(conn, iid, "예약을 취소해", commit=False)             # 산 세션에 넣을 답은 남는다(이슈 #20676)
        what = [resvtime.short(reserve.stamp(old))] if old else []
        what += [chain_state.WAIT_WORD[t].removeprefix("예약 · ") for t in waits]
        tracker.add_log(conn, iid, f"{CANCEL_HEAD} {' · '.join(what)}", commit=False)
        return 200, "예약을 취소했다 — 내가 띄울 때까지 안 뜬다"
    return _locked(conn, iid, work)
