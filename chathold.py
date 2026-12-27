"""chathold — 보낸 글을 몇 초 들고 있다가 넘기기(이슈 #20705, 설계 `specs/2026-12-24-unsend-20705-design.md` 4.1).

사람이 누른 보내기는 설정 「보내기 취소 시간」(`talk.hold_s`)만큼 행 `hold` 로 서 있다가 세션에 넘어간다. 그 안에 취소하면 세션은 그
글을 읽지 않는다. 행의 `due` 가 넘길 시각이고 `sid` 가 사람이 고른 세션이다.

넘기는 길은 셋이고 모두 `flush` 를 지난다 — 콘솔 안 타이머(`tick`), 콘솔이 그사이 다시 떴을 때의 대기 일 `chat_hold`(`run_hold`,
15초 고리), 5초를 갖지 않는 글이 바로 나가기 전의 부름(`sessionchat.send`·`chatsched`·`chatstt`). 한 번만 가는 까닭은 행을 잡는 한 문장
(`tracker.claim_session_chat` 등 `state='hold'` 조건)이다 — 취소와 겨뤄도 하나만 이긴다. 이슈마다의 자리(`lock`)는 차례를 지키는
것이다: 앞 글을 소켓에 넣는 사이에 뒷글이 먼저 들어가지 않는다. 잡은 뒤 넣기 전에 콘솔이 죽으면 예약 발송과 같다 — 다시 보내지
않고 행은 `sent`(이어 띄우기면 `waking`)로 남는다. 두 번 가는 것보다 사람이 보고 다시 보내는 편이 낫다.

타이머는 데몬 스레드 하나다. 들고 있는 것이 없으면 깨울 때까지 잔다(DB 도 안 연다). 때가 된 글을 넘기는 일은 이슈마다 짧은 스레드
하나가 한다(`_off`) — 한 대화의 끄기나 느린 소켓이 다른 대화의 때를 늦추지 않는다. 타이머와 대기 일은 그 이슈의 자리가 잡혀 있으면
기다리지 않고 1초 뒤 다시 본다."""
import contextlib
import datetime
import json
import sqlite3
import sys
import threading
import time
import traceback

import chatsched
import peersock
import sessionchat
import tracker
import work

KIND = "chat_hold"
AGAIN_SEC = 1                      # 깨우기 자리가 잡혀 있거나 인계 중일 때 다시 보는 간격
OOPS_SEC = 5                       # 한 바퀴가 통째로 실패했을 때(DB 를 못 열었다) 다시 보는 간격
NAP_SEC = 30                       # 한 번에 자는 상한 — 벽시계가 뒤로 가도 이만큼 뒤에는 다시 잰다
WATCH_SEC = 600                    # `after` 글을 1초마다 보는 상한 — 넘으면 15초 고리만 본다
LATE_MAX_SEC = 3600                             # 몇 초 들고 있을 글이다 — 되돌렸다 다시 올려도 몇 시간 묵은 글은 안 보낸다
LATE = "보낸 지 1시간이 지났다 — 콘솔이 그동안 꺼져 있었거나 세션이 받을 수 없었다"
LATE_SHUT = "보낸 지 1시간이 지났다 — {why}"         # 닿지 않는 PC 의 세션(이슈 #20676)
OOPS = "넘기다 예외가 났다 — {why}"
SRC = ("web", "들고 있던 글 넘기기")        # 기록 줄의 출처 — 보내기와 같은 `web` 이다
SLIP_SEC = 1                       # 벽시계로 남은 때가 실제로 흐른 때보다 이만큼 넘게 길면 벽시계가 뒤로 간 것이다
_TAKEN = ("sent", "waking", "held")   # 넘기려고 잡은 행의 상태

DEPS = None                        # `chatsched.Deps` 를 짓는 함수 — 콘솔이 제 캐시를 쓰는 것으로 건다(`console._hold_start`)

_cv = threading.Condition()
_alarm = None                      # 타이머가 깰 때(epoch 초). None 이면 잔다
_on = False                        # 타이머 스레드가 떠 있나
_watching = {}                     # 1초마다 볼 `after` 행 id → 그만 볼 때(epoch 초)
_until = {}                        # 들고 있는 행 id → 넘길 때(`_mono` 초). 벽시계가 뒤로 가도 고른 초보다 오래 들고 있지 않게
_giving = set()                    # 넘기는 스레드가 도는 이슈 — 이슈마다 하나다
_owed = {}                         # 행 id → (행, 까닭, 상태들). 실패로 못 적은 행 — DB 가 풀리면 타이머가 적고 알린다
_pinned = {}                       # `mid` → 못박음. 아직 넘기면 안 되는 글(`keep(pin=True)`)이다: `PIN` 은 기다리고 `VOID` 는 거둔다
PIN, VOID = "pin", "void"
_mono = time.monotonic
_locks, _locks_lock = {}, threading.Lock()


def lock(iid):
    """그 이슈의 들고 있는 글을 넘기는 자리(같은 스레드는 다시 들어간다). 세션을 끄는 쪽도 잡는다 — 끄는 사이에 글이 나가 깨우지 않게."""
    with _locks_lock:
        return _locks.setdefault(int(iid), threading.RLock())


@contextlib.contextmanager
def locks(ids):
    """여러 번호의 자리를 함께 — 팀으로 올리기 전후 번호(`tracker.talk_ids`)의 글을 한 번에 거둘 때. 번호 차례로 잡는다(서로 기다리지 않게)."""
    taken = []
    try:
        for n in sorted({int(x) for x in ids}):
            one = lock(n)
            one.acquire()
            taken.append(one)
        yield
    finally:
        for one in reversed(taken):
            one.release()


# ── 행 만들기 ─────────────────────────────────────────────────────────────────

def _stamp(ms):
    """epoch 밀리초 → 행에 적는 지역 시각. 초까지만 적으면 「5초」가 4초가 되므로 밀리초까지 적는다."""
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ms // 1000)) + f".{ms % 1000:03d}"


def due_ms(row):
    """그 행을 넘길 때(epoch 밀리초). 못 읽는 값이면 0 — 이미 지난 것으로 쳐 묶여 있지 않게 한다."""
    try:
        return round(datetime.datetime.fromisoformat(row["due"]).timestamp() * 1000)
    except (TypeError, ValueError):
        return 0


def _left(row, now):
    """그 행을 넘길 때까지 남은 초(0 이하면 때가 됐다). 벽시계가 뒤로 갔으면 흐른 시간으로 잰다 — 다시 뜬 콘솔은 언제부터 들었는지
    모르니 그 행이 들고 있기로 한 만큼(`due` 빼기 `created`, 초로 잘린 값이라 1초 더)을 넘기지 않는다."""
    left = due_ms(row) / 1000 - now
    with _cv:
        by = _until.get(row["id"])
        if by is None:
            own = due_ms(row) / 1000 - due_ms({"due": row["created"]}) / 1000
            by = _until[row["id"]] = _mono() + min(max(left, 0.0), own + 1 if own > 0 else AGAIN_SEC)
    real = by - _mono()
    return real if left - real > SLIP_SEC else left


def _enqueue(conn, iid, cid, due):
    """콘솔이 다시 떠도 남는 몫 하나. 못 넣어도 타이머가 넘기고, 다시 뜬 콘솔은 표를 훑어 타이머를 건다(`boot`)."""
    try:
        work.enqueue(conn, KIND, {"iid": int(iid), "chat_id": int(cid)}, executor_id=work.LOCAL_EXECUTOR,
                     issue_id=int(iid), not_before=due)
    except (sqlite3.Error, work.Refused) as e:
        print(f"[chat_hold] 글 {cid} 의 대기 일을 못 넣었다 — 타이머만 돈다: {e}", file=sys.stderr, flush=True)


def keep(conn, iid, sid, text, row_fids, *, sec, now, reason="", via="", resend_of=None, pin=False, once=""):
    """`sec` 초 뒤 `sid` 에 넘길 글 한 행과 그 대기 일 → 응답 사전. 첨부는 부른 쪽이 이미 저장했다(`row_fids`). `reason="after"` 는
    때가 됐을 때 받는 쪽이 일하는 중이면 끼워 넣지 말고 끝난 뒤로 넘기라는 바람이다(다른 대화로 옮긴 글). 검사와 로그는 여기 없다 —
    검사는 부른 쪽이 먼저 하고, 로그는 넘길 때 남는다. `pin` 이면 `unpin` 을 부를 때까지 때가 지나도, 뒷글이 밀어도 안 넘긴다(다른 대화로
    옮기는 글은 앞 대화를 놓은 뒤에 가야 한다). 못박음은 메모리에만 있다 — 콘솔이 그사이 죽으면 다시 뜬 콘솔이 제때 넘긴다. `once` 는 보내기 한 번의
    열쇠다(`sessionchat.send`)."""
    ms = round((now + sec) * 1000)
    due, mid = _stamp(ms), sessionchat.new_mid()
    if pin:                        # 행이 보이기 전에 박는다
        with _cv:
            _pinned[mid] = PIN
    cid = None
    try:
        cid = tracker.add_session_chat(conn, iid, sid, mid, "socket", text, row_fids, state="hold", reason=reason, due=due,
                                       via=via, resend_of=resend_of, once=once)
        with _cv:
            _until[cid] = _mono() + sec
        _enqueue(conn, iid, cid, due)
        arm(ms / 1000)
    except BaseException:
        if pin and cid is not None:    # 부른 쪽은 못 세운 것으로 친다 — 타이머가 거둔다. 못박은 채 두면 행이 `hold` 로 묶인다
            unpin(mid, void=True)
        else:
            with _cv:
                _pinned.pop(mid, None)
        raise
    return {"ok": True, "state": "hold", "due": due, "due_ms": ms, "mid": mid, "chat_id": cid}


def unpin(mid, *, void=False):
    """못박은 글을 푼다 — 타이머가 곧 다시 본다. `void` 면 넘기지 않고 거둘 글이다: 거두기로 했는데 DB 가 잠겨 못 거뒀을 때 부른다."""
    with _cv:
        if _pinned.pop(mid, None) is None:
            return
        if void:
            _pinned[mid] = VOID
    arm(time.time())               # 때가 남았으면 타이머가 재고 다시 건다


def _held_back(conn, row):
    """넘기면 안 되는 글인가 — 못박은 글이거나, 거두기로 한 글이라 여기서 거뒀다(못 거뒀으면 다음에 다시 본다)."""
    with _cv:
        mark = _pinned.get(row["mid"])
    if mark == VOID:
        try:
            if tracker.set_session_chat_state(conn, row["id"], "withdrawn", only_from="hold") == 1:
                sessionchat._drop(conn, row["issue_id"], sessionchat._fid_list(row["fids"]))
        except sqlite3.Error:
            traceback.print_exc()
            _undo(conn)
            return True
        with _cv:
            _pinned.pop(row["mid"], None)
    return mark is not None


def restore(conn, iid, cid, sid):
    """새 세션으로 넘기기가 실패해 받아 둔 글을 되돌린다(`forcerelay._fail_stop`) → 되돌렸나. 먼저 있던 대기 일은 받아 둔 사이에 때가
    되면 할 일이 없다고 끝나므로 새로 넣는다."""
    if tracker.unpark_hold(conn, cid, sid=sid) != 1:
        return False
    row = tracker.session_chat_row(conn, iid, cid)
    _enqueue(conn, iid, cid, row["due"])
    arm(due_ms(row) / 1000)
    return True


# ── 넘기기 ────────────────────────────────────────────────────────────────────

def _deps_of(deps):
    """`chatsched.Deps` 하나 — None 이면 콘솔이 건 것이나 진짜, 함수면 불러서. 살아 있는 목록을 묻는 값이라 넘길 글이 있을 때만 짓는다."""
    deps = deps if deps is not None else DEPS or chatsched.live_deps
    return deps if isinstance(deps, chatsched.Deps) else deps()


def _notify(iid, row, why):
    chatsched._notify_fail(iid, row, why, held=True)


def _fail(conn, row, why, only_from="hold"):
    """행을 `failed` 로 내리고 알림 한 통 → 더 들고 있지 않나. 그새 취소했으면 아무 일도 없다. DB 가 잠겨 못 적으면 들고 있는 글은 다음에
    다시 보고(False), 이미 잡은 글은 다시 볼 길이 없으므로 적어 두었다가 타이머가 마저 적는다(`_pay`)."""
    try:
        n = tracker.set_session_chat_state(conn, row["id"], "failed", reason=why, only_from=only_from)
    except sqlite3.OperationalError:
        traceback.print_exc()
        _undo(conn)
        if only_from == "hold":
            return False
        _owe(row, why, (only_from,))
        return True
    if n == 1:
        _notify(row["issue_id"], row, why)
    return True


def _undo(conn):
    if conn.in_transaction:
        conn.rollback()


def _owe(row, why, states):
    with _cv:
        _owed[row["id"]] = (row, why, states)
    arm(time.time() + AGAIN_SEC)


def _pay(conn):
    """실패로 못 적은 행을 마저 적는다. 그사이 다른 길이 상태를 바꿨으면 그대로 둔다."""
    with _cv:
        items = list(_owed.items())
    for cid, (row, why, states) in items:
        try:
            cur = tracker.session_chat_row(conn, row["issue_id"], cid) or {}
        except sqlite3.Error:
            traceback.print_exc()
            continue
        with _cv:
            if _owed.pop(cid, None) is None:       # 그새 들고 있는 글로 다시 넘겼다(`_step`)
                continue
        if cur.get("state") in states and cur.get("via") != "relay" and (cur["state"] != "after" or _jobless(conn, cid)):
            _lost(conn, row, why, cur["state"])


def _lost(conn, row, why, st):
    """잡았는데 넘기지 못한 행 — `sent` 는 소켓에 넣다 난 일이라 들어갔는지 모른다고 적는다."""
    if st == "sent" and not why.startswith(sessionchat.UNSURE_FAIL):
        why = f"{sessionchat.UNSURE_FAIL}: {why}. {sessionchat.UNSURE_DO}"
    return _fail(conn, row, why, only_from=st)


def _jobless(conn, cid):
    """끝난 뒤 보내기 행에 살아 있는 일이 없나 — 없으면 아무도 안 넘긴다."""
    return conn.execute("SELECT 1 FROM work WHERE kind=? AND state IN ('queued','leased','started')"
                        " AND json_extract(payload,'$.chat_id')=? LIMIT 1", (sessionchat.AFTER_KIND, int(cid))).fetchone() is None


def _settle(conn, row, e):
    """넘기다 난 예외의 뒤처리 → 더 들고 있지 않나. 행을 다시 읽어 가른다. 아직 `hold` 면 잡기 전이다 — 잠긴 DB 는 잠시 뒤 다시 보고 그
    밖은 `failed` 다. 잡은 행이면 다시 넘길 길이 없으니 `failed` 다: `deliver` 는 넘긴 뒤에는 예외를 내지 않으므로 여기 온 것은 넘겼다고
    볼 수 없는 글이다. 「끝난 뒤」로 바꿨는데 그 일을 못 넣은 행도 같다. 받아 둔 글(`via='relay'`)과 끝난 상태는 둔다."""
    why = OOPS.format(why=f"{type(e).__name__}: {e}")
    try:
        cur = tracker.session_chat_row(conn, row["issue_id"], row["id"]) or {}
    except sqlite3.Error:
        traceback.print_exc()
        _owe(row, why, (*_TAKEN, "after"))
        return False
    st = cur.get("state")
    if st == "hold":
        return False if isinstance(e, sqlite3.OperationalError) else _fail(conn, row, why)
    if (st in _TAKEN and cur.get("via") != "relay") or (st == "after" and _jobless(conn, row["id"])):
        return _lost(conn, row, why, st)
    return True


def _target(conn, row, d):
    """받을 세션 — 사람이 고른 그 세션이다. 인계 잠금이 열려 있고 그 세션이 이미 꺼졌으면 새 세대로 간다(`sessionchat._send_relay`
    와 같은 판정). 새 세대가 아직 안 떴으면 `deliver` 가 기다리라고 답한다."""
    iid, sid = row["issue_id"], row["sid"]
    try:
        to = sessionchat._relay_target(conn, iid, sid, agents=d.agents, registry=lambda: d.registry or [])
        return to[0] if to is not None and to[0] and (sessionchat.moved_away(conn, iid, sid) or d.lookup(sid) is None) else sid
    except peersock.RegistryError:      # 꺼졌는지 모른다(닿지 않는 PC, 이슈 #20676) — `deliver` 가 그 까닭으로 기다리라고 답한다
        return sid


def _to_sched(conn, row, now):
    """계정 한도로 선 세션 — 지금 보내기와 같이 「계정 여유가 생기면」 예약으로 바꾼다."""
    due = chatsched._iso(now)
    if tracker.hold_to_sched(conn, row["id"], due=due, reason=chatsched.LIMIT) == 1:
        try:
            chatsched.enqueue(conn, row["issue_id"], row["id"], due, not_before=chatsched._iso(now + chatsched.LIMIT_RETRY_SEC))
        except (sqlite3.Error, work.Refused) as e:
            _fail(conn, row, f"{chatsched.ENQUEUE_FAIL}: {e}", only_from="sched")
    return True


def _to_after(conn, row, sid, d, now):
    """턴이 도는 세션에 「끝난 뒤」로 넘긴다 — 보내기의 `when=after` 와 같은 행이고, 일은 그 턴만 기다린다(`sessionchat.enqueue_after`)."""
    iid, text = row["issue_id"], row["text"] or ""
    mine, err = sessionchat._check_sid(conn, iid, sid, d.agents, d.agents_err)
    if err:
        return _fail(conn, row, str(err[1].get("error") or ""))
    who = sessionchat._who(mine[sid], sid)
    why = d.guard(conn, who, False) if d.guard is not None else ""
    if why:
        return _fail(conn, row, why)
    _fids, _saved, n_img, n_file, body = sessionchat._attach(conn, iid, row["mid"], text, [], [],
                                                            sessionchat._fid_list(row["fids"]), now, row=row)
    if tracker.set_session_chat_state(conn, row["id"], "after", reason="", only_from="hold", sid=sid) != 1:
        return True
    try:
        sessionchat.enqueue_after(conn, {**row, "sid": sid}, body=body, turn=True)
    except (sqlite3.Error, work.Refused) as e:
        return _fail(conn, row, f"{sessionchat.AFTER_ENQUEUE_FAIL}: {e}", only_from="after")
    chatsched.log_quiet(conn, iid, sessionchat._log_line(who, text, n_img, n_file, f"{row['mid']}, {sessionchat.WHEN_TAG['after']}"))
    return True


# 행 번호 → 가드가 다른 PC 때문에 기다리게 한 까닭. 행의 `reason` 은 넘기는 법(`after`·`now`)이라 못 싣는다. 콘솔이 다시 뜨면 비고, 그때의 「꺼져
# 있었다」는 맞는 말이다
_BARRED = {}


def _hand(conn, row, d, now, connect):
    """들고 있는 글 하나를 넘긴다 → 더 들고 있지 않으면 True, 잠시 뒤 다시 볼 것이면 False. 지금 보내기와 같은 차례로 가른다 —
    닫힌 임시 조수, 새 세션으로 넘기는 중(받아 둔다), 계정 한도(예약), 끝난 뒤 바람, 그 밖은 `chatsched.deliver`. 멈춤이 걸린 턴이 아직
    돌면 `deliver` 가 끝난 뒤로 넘긴다. 깨우는 중이면 `deliver` 가 줄에 세우고, 멈춤을 건 깨우기 일이 그 줄을 끝난 뒤로 돌린다.
    `reason='now'` 는 멈춤이 선 때에 사람이 「지금 끼워 넣기」를 고른 글이다."""
    iid = row["issue_id"]
    if now - due_ms(row) / 1000 > LATE_MAX_SEC:
        shut = sessionchat.shut_why(row["sid"]) or _BARRED.pop(row["id"], "")
        return _fail(conn, row, LATE_SHUT.format(why=shut) if shut else LATE)
    closed = sessionchat.closed_temp(tracker.get(conn, iid))
    if closed is not None:
        return _fail(conn, row, closed[1]["error"])
    if tracker.relay_active(conn, iid):
        import forcerelay          # 늦은 import — forcerelay 가 이 모듈을 싣는다
        forcerelay.park_row(conn, iid, row)
        return True
    sid = _target(conn, row, d)
    if chatsched.limit_held(conn, sid, now):
        return _to_sched(conn, row, now)
    if row["reason"] == "after" and sessionchat._busy_now(d.lookup, sid, sessionchat.turn_runs):
        return _to_after(conn, row, sid, d, now)
    code, obj = chatsched.deliver(conn, iid, row, sid, d, now=now, mark=False, human=True, notify=_notify, connect=connect)
    if code == 200 or obj.get("late"):                 # 넘겼거나 그새 취소했다
        return True
    _BARRED.pop(row["id"], None)
    if obj.get("wait"):
        if obj.get("far"):
            _BARRED[row["id"]] = obj["far"]
        return False
    why = str(obj.get("error") or f"HTTP {code}")
    cur = tracker.session_chat_row(conn, iid, row["id"]) or {}
    if cur.get("state") == "failed":                   # 소켓 실패 — `deliver` 가 이미 적었다
        _notify(iid, cur, why)
        return True
    return _fail(conn, row, why)


def _sender(conn, row, kind=KIND):
    """그 글을 보낸 사람의 `user.id`, 모르면 None — 넣을 때의 대기 일이 들고 있다(`work.enqueue` 의 `requested_by`). 되돌리며 새로 넣은
    일(`restore`)은 넘기기를 시킨 사람 것이라 첫 일을 읽는다."""
    r = conn.execute("SELECT requested_by FROM work WHERE kind=? AND json_extract(payload,'$.chat_id')=? ORDER BY id LIMIT 1",
                     (kind, int(row["id"]))).fetchone()
    return int(r[0]) if r is not None and (r[0] or "").isdecimal() else None


def _step(conn, row, d, now, connect):
    """`_hand` 하나 — 예외가 다른 글을 막지 않는다(`_settle`). 기록 줄의 사람은 그 글을 보낸 사람이다."""
    with _cv:
        _owed.pop(row["id"], None)                     # 아직 들고 있는 글이다 — 앞 시도는 잡지 못했다
    try:
        with tracker.src_user_scope(_sender(conn, row)):
            return _hand(conn, row, d, now, connect)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        _undo(conn)
        return _settle(conn, row, e)


def flush(conn, iid, *, before=None, deps=None, now=None, connect=None, wait=True):
    """그 이슈의 들고 있는 글을 지금, 보낸 차례(행 번호)로 넘긴다 → 넘긴 수. `before` 를 주면 그 행보다 먼저 보낸 것만이다. 때가 됐는지는
    안 본다 — 뒷글이 나가려면 앞 글이 먼저 나가야 한다. 다시 볼 글(못박은 글 포함)이 있으면 같은 세션의 뒷글도 남긴다. `deps` 는 `chatsched.Deps` 나
    그것을 짓는 함수다. 도는 넘기기나 끄기가 있으면 끝나기를 기다리고, `wait=False` 면 기다리지 않고 0 이다."""
    now = time.time() if now is None else now
    n, stuck, spot = 0, set(), lock(iid)
    if not spot.acquire(blocking=wait):
        return 0
    try:
        for row in tracker.hold_chats(conn, iid):
            if before is not None and row["id"] >= int(before):
                break
            if row["sid"] in stuck:
                continue
            if _held_back(conn, row):
                stuck.add(row["sid"])
                continue
            deps = _deps_of(deps)
            if _step(conn, row, deps, now, connect):
                n += 1
            else:
                stuck.add(row["sid"])
    finally:
        spot.release()
    return n


def clear(conn, iid, sid, *, before=None, deps=None, now=None, connect=None):
    """대기 일이 `sid` 에 글을 넣기 앞에서 부른다 → `(넘긴 수, 아직 남았나)`. `flush` 뒤에 그 세션으로 갈 앞 글이 남았거나, 다른 넘기기나
    끄기가 자리를 잡고 있으면 남은 것이다 — 부른 쪽은 넣지 말고 나중에 다시 본다. 기다리지 않는다(대기 일 고리는 하나다)."""
    spot = lock(iid)
    if not spot.acquire(blocking=False):
        return 0, True
    try:
        n = flush(conn, iid, before=before, deps=deps, now=now, connect=connect)
        return n, any(before is None or r["id"] < int(before) for r in tracker.hold_chats(conn, iid, sid))
    finally:
        spot.release()


def run_hold(p, *, connect=None, deps=None, now=None):
    """`chat_hold` 일 하나 → `(값, 끝 상태, 결과)`(`work.register` 꼴). 페이로드 `{iid, chat_id}`. 행이 `hold` 가 아니면(타이머가 넘겼다·
    취소했다·받아 뒀다) 아무것도 안 하고 `done`. 그래서 여러 번 돌아도, 재기동 뒤 다시 넣어도 된다(`work._requeue_stale_stops`)."""
    connect = connect or tracker.connect
    cid = int(p["chat_id"])

    def state(db):
        r = db.execute("SELECT issue_id, state FROM issue_session_chat WHERE id=?", (cid,)).fetchone()
        return (r["issue_id"], r["state"]) if r is not None else (0, "")
    with contextlib.closing(connect()) as db:
        iid, st = state(db)
        if st == "hold":
            flush(db, iid, before=cid + 1, deps=deps, now=now, connect=connect, wait=False)
            st = state(db)[1]
    if st == "hold":                                    # 깨우기 자리나 넘기는 자리가 잡혀 있거나 인계 중 — 타이머가 1초마다 본다
        arm((time.time() if now is None else now) + AGAIN_SEC)
        return (False, "아직 못 넘긴다"), "held", {"retry_sec": AGAIN_SEC}
    return (True, st), "done", {"state": st}


work.register(KIND, lambda p: run_hold(p))


# ── 타이머 ────────────────────────────────────────────────────────────────────

def _thread(fn):
    threading.Thread(target=fn, name="chathold", daemon=True).start()


_spawn = _thread                   # 시험은 이 자리를 갈아 끼운다(루트 conftest 가 늘 막는다)


def arm(due):
    """타이머가 늦어도 `due`(epoch 초)에는 깨게 한다. 스레드가 없으면 띄운다. 더 이른 때가 걸려 있으면 그대로 둔다."""
    global _alarm, _on
    with _cv:
        if _alarm is None or due < _alarm:
            _alarm = due
            _cv.notify()                                # 그대로면 안 깨운다 — 자던 시간을 처음부터 다시 재지 않게(`_loop`)
        if _on:
            return
        _on = True
    try:
        _spawn(_loop)
    except Exception:  # noqa: BLE001 — 못 띄우면 대기 일이 넘긴다. 보내기를 막지 않는다
        traceback.print_exc()
        with _cv:
            _on = False


def _nap(now):
    """더 잘 초 — None 이면 깨울 때까지, 0 이면 깰 때다. `_cv` 를 잡고 부른다."""
    return None if _alarm is None else max(0.0, min(_alarm - now, NAP_SEC))


def _loop():
    """타이머 몸통 — 때가 되면 `tick` 한 번. 한 바퀴의 실패가 다음 바퀴를 막지 않는다. 자기로 한 만큼 잤으면 벽시계가 뒤로 갔어도 본다."""
    global _alarm, _on
    tracker.set_src(*SRC, session="")
    try:
        while True:
            with _cv:
                while (sec := _nap(time.time())) != 0:
                    if not _cv.wait(sec):
                        break
                _alarm = None
            try:
                tick(spawn=_spawn)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                arm(time.time() + OOPS_SEC)
    finally:
        with _cv:
            _on = False


def tick(*, connect=None, deps=None, now=None, spawn=None):
    """한 바퀴 → 넘긴 수. 때가 된 글을 이슈마다 보낸 차례로 넘기고(그보다 먼저 보낸 글은 때가 남았어도 먼저 간다), `watch` 한 글을
    보고, 남은 것 가운데 가장 이른 때로 타이머를 다시 건다. `spawn` 을 주면(타이머) 넘기는 일을 이슈마다 스레드 하나에 맡기고 기다리지
    않는다 — 그때 넘긴 수는 0 이고, 맡은 이슈의 다음 때는 그 스레드가 건다. 없으면 이 자리에서 차례로 넘긴다."""
    connect = connect or tracker.connect
    now = time.time() if now is None else now
    n, got = 0, []

    def once():                                         # 한 바퀴에 살아 있는 목록은 한 번만 묻는다
        if not got:
            got.append(_deps_of(deps))
        return got[0]
    with contextlib.closing(connect()) as conn:
        _pay(conn)
        todo, rows = {}, tracker.hold_chats(conn)
        for r in rows:
            if _left(r, now) <= 0:
                todo.setdefault(r["issue_id"], [0, []])[0] = r["id"]
        temps = conn.execute("SELECT id FROM issue_session_chat WHERE state='temp' AND due<>'' AND child_id IS NULL").fetchall()
        with _cv:                        # 띄우기를 기다리는 임시 조수 글의 시계(`tempsec._wait`)도 둔다
            for cid in _until.keys() - {r["id"] for r in rows} - {r[0] for r in temps}:
                del _until[cid]
        for iid, p in _watched(conn, now):
            todo.setdefault(iid, [0, []])[1].append(p)
        for iid, (last, afters) in todo.items():
            if spawn is None:
                n += _give(conn, iid, last, afters, once, now, connect)
            else:
                _off(iid, last, afters, deps, connect, spawn)
        again = _next(conn, now)
    if again is not None:
        arm(again)
    return n


def _give(conn, iid, last, afters, deps, now, connect):
    """이슈 하나의 몫 — 들고 있는 글은 `last` 까지, 그다음 `watch` 한 글들(`afters`, 대기 일 페이로드) → 넘긴 수. 한 글의 실패가 다음 글을
    막지 않는다."""
    n = 0
    if last:
        try:
            n += flush(conn, iid, before=last + 1, deps=deps, now=now, connect=connect, wait=False)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    for p in afters:
        try:
            n += bool(sessionchat.run_after(p, connect=connect)[2].get("sent"))
        except Exception:  # noqa: BLE001 — 15초 고리가 남아 있다
            traceback.print_exc()
    return n


def _off(iid, last, afters, deps, connect, spawn):
    """이슈 하나의 몫을 스레드에 맡긴다 — 그 이슈의 스레드가 이미 돌면 두지 않는다(끝나며 다음 때를 건다). 못 띄우면 1초 뒤 다시 본다."""
    with _cv:
        if iid in _giving:
            return
        _giving.add(iid)

    def go():
        tracker.set_src(*SRC, session="")
        again, mine = time.time() + OOPS_SEC, True      # DB 를 못 열었을 때. `mine` 은 아직 이 스레드의 자리인가
        try:
            with contextlib.closing(connect()) as conn:
                _give(conn, iid, last, afters, deps, time.time(), connect)
                with _cv:
                    mine = False
                    _giving.discard(iid)                # 다음 때를 재기 전에 놓는다 — 그사이 온 글을 타이머도 여기도 안 보는 틈이 없게
                again = _next(conn, time.time(), iid)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        finally:
            if mine:                                    # 이미 놓았으면 그사이 선 다음 스레드의 자리다
                with _cv:
                    _giving.discard(iid)
            if again is not None:
                arm(again)
    try:
        spawn(go)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        with _cv:
            _giving.discard(iid)


def _next(conn, now, iid=None):
    """남은 것 가운데 가장 이른 때(epoch 초), 없으면 None. 때가 지났는데 남은 글은 1초 뒤다. 스레드가 맡은 이슈는 뺀다(그 스레드가 건다)."""
    with _cv:
        busy, owed = set(_giving), bool(_owed)
    out = [now + (left if (left := _left(r, now)) > 0 else AGAIN_SEC)
           for r in tracker.hold_chats(conn, iid) if r["issue_id"] not in busy]
    out += [now + AGAIN_SEC for i, _p in _watched(conn, now) if i not in busy and iid in (None, i)]
    return min(out + [now + AGAIN_SEC] * owed, default=None)


def watch(chat_id):
    """끝난 뒤 보내기로 들고 있는 글(`after`) 하나를 15초 고리와 함께 1초마다도 본다 — 멈춘 뒤 고쳐 쓴 글이 늦지 않게(설계 4.1). 콘솔
    메모리에만 있다. 다시 뜨면 15초 고리가 넘긴다."""
    with _cv:
        _watching[int(chat_id)] = time.time() + WATCH_SEC
    arm(time.time() + AGAIN_SEC)


def _watched(conn, now):
    """`watch` 한 글 가운데 아직 `after` 인 것 → [(이슈 번호, 대기 일 페이로드)]. 넘겼거나 거뒀거나 상한을 넘긴 글은 그만 본다."""
    out = []
    with _cv:
        items = sorted(_watching.items())
    for cid, until in items:
        # 본문은 넣은 일이 들고 있다 — 새로 지으면 머리에 붙인 줄이 빠진다
        r = conn.execute("SELECT c.issue_id, w.payload FROM work w JOIN issue_session_chat c ON c.id=? WHERE w.kind=?"
                         " AND c.state='after' AND json_extract(w.payload,'$.chat_id')=c.id ORDER BY w.id DESC LIMIT 1",
                         (cid, sessionchat.AFTER_KIND)).fetchone()
        if r is not None and now < until:
            out.append((r[0], json.loads(r[1])))
        else:
            with _cv:
                _watching.pop(cid, None)
    return out


def boot(conn):
    """콘솔이 뜰 때 한 번 — 들고 있던 글이 남았으면 타이머를 건다 → 남은 수. 넘기기는 타이머가 한다."""
    rows = tracker.hold_chats(conn)
    if rows:
        now = time.time()
        arm(now + min(_left(r, now) for r in rows))
    return len(rows)
