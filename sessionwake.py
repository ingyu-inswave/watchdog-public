"""sessionwake — 이슈 화면 세션 대화의 깨우기 일(이슈 #2112 설계 5.8).

멈춘 세션에 보낸 글은 POST 가 행을 `waking` 으로 쓰고 곧바로 답한다. 이어 띄우기(`dispatch.resume_claude` — 인자 그대로,
플래그 없음)는 이 모듈의 일이 콘솔 스레드에서 돈다. 일은 세션마다 하나이고 콘솔 메모리(`_jobs`)에만 있다.

- 깨우기: 레지스트리에 그 sid 가 보이거나 기록 파일이 자란 뒤에만 행을 `sent` 로 쓴다(#2030, 계획 P1 — `_resume_now` 는 등록을
  기다리지 않고 돌아온다). 이어 띄우기가 실패하거나, 잡 `state.json` 이 깨우기 뒤에 끝난 꼴로 바뀌었는데(`ended_since`) 레지스트리에
  없으면 `failed` + 까닭이다(계획 P2). 잡 파일은 문서 밖 계약이라 못 읽으면 사건이 없는 것으로 친다. 이어 띄웠는지 모르면(이슈 #20676)
  실패가 아니다 — 성공한 때처럼 등록을 기다리고, 상한까지 안 보이면 「들어갔는지 모른다」로 적는다. 이미 돌고 있어 안 띄웠으면 등록부에 보일
  때를 기다려 그 세션의 소켓에 넣는다(`_hand_over`).
- 넘기기: 깨운 뒤 첫 글이 읽힐 때까지(`transcript.read_mids`) 그 세션에 온 글은 `held` 로 받아 이 일의 줄에 선다(`hold`). 첫 글이
  읽히면 줄을 차례로 소켓에 넘긴다 — 행마다 `held → sent` 전이가 1행일 때만 보낸다(거두기와의 경합은 그 한 문장이 가른다).
  첫 글이 읽히기 전에 세션이 레지스트리에서 사라지면(기록 성장으로만 확인돼 등록부엔 안 보였으면 잡이 깨우기 뒤 멈춘 것으로) 남은
  줄은 `failed`(「이어 띄운 세션이 사라졌다」)다.
- 멈춤(이슈 #20705): 깨우는 중인 글을 멈추면 표식을 미리 걸 수 없다 — 깨운 글은 기록에 사람 글로 서서 표식을 푼다. 그래서 메모리에
  걸어 두고(`halt`), 첫 글이 읽힌 것을 본 순간 이 일이 `sessionctl.stop` 을 부른다. 행의 `fate` 가 아니라 메모리를 보는 까닭은 둘이다:
  멈춘 글을 고쳐 보내면 `fate` 가 바뀌고, 읽힘을 본 것과 누름을 한 잠금이 갈라야 아무도 안 거는 틈이 없다. 멈춤이 서 있으면 줄에 선
  글은 소켓에 넣지 않고 「끝난 뒤」로 돌린다.
- 상한(`WAKE_CAP_S`·`FORWARD_CAP_S`)은 스레드 누수 막이일 뿐 판정이 아니다. 닿으면 행을 그대로 두고 끝난다 — 렌더가 「일이 없는
  waking·held」로 가른다(결정 24, 전달 안 됨은 사건으로만).

깨우기 자리(`sessionchat._claim_wake`)는 보내는 쪽이 잡고, 이 일이 끝날 때 `_release_wake(sid, 받음 여부)` 로 놓는다.
부수효과(이어 띄우기·레지스트리·기록·소켓·DB 연결)는 `run` 이 인자로 받는다 — 시험이 가짜 시계와 함께 같은 스레드에서 돈다.
"""
import contextlib
import os
import sys
import threading
import time

import claude_run
import dispatch
import driver
import issue_file
import mirror
import peersock
import plainchat
import sessguard
import sessionchat
import sessionctl
import tracker
import transcript

WAKE_EVERY_S = 0.5
WAKE_CAP_S = 1800                  # 스레드 누수 막이 — 판정이 아니다(설계 5.8)
FORWARD_CAP_S = 1800               # 넘기기 일의 같은 막이
STOP_TRY_S = 30                    # 걸어 둔 멈춤을 다시 거는 상한 — 첫 글이 막 읽힌 때는 등록부가 아직 「쉬는 중」일 수 있다
WHY_RESUME_FAIL = "이어 띄우기 실패 — {msg}"
WHY_NOT_UP = "이어 띄운 세션이 뜨지 못하고 멈췄다"
WHY_GONE = "이어 띄운 세션이 사라졌다"
WHY_BEFORE = "앞 글로 이어 띄운 세션이 끝내 안 보여 이 글은 안 넣었다"
_STOPPED = ("stopped", "done", "failed")      # `failed` 는 뜨다 죽어 CLI 가 포기한 것이다. `crashed` 는 곧 다시 띄우니 끝이 아니다

_jobs = {}                         # sid → {"job": job, "held": [(chat_id, 본문)], "alert": {실패하면 알릴 chat_id},
                                   # "halt": 걸어 둔 멈춤, "read": 첫 글이 읽힌 것을 봤나}
_lock = threading.Lock()
_version = 0


def _thread(fn):
    threading.Thread(target=fn, name="sessionwake", daemon=True).start()


_spawn = _thread                   # 기본 spawn — 시험은 conftest 가 기록만 하는 가짜로 바꾼다(F3)


def _bump():
    global _version
    _version += 1


def running(sid):
    """그 세션의 깨우기·넘기기 일이 콘솔 메모리에 있나 — 읽기만 한다."""
    with _lock:
        return sid in _jobs


def version():
    """일 목록이 바뀔 때마다(올림·내림) 1 오르는 메모리 판 번호 — 조각 도장이 읽는다."""
    with _lock:
        return _version


def hold(sid, chat_id, body, *, alert=False):
    """도는 일의 줄에 받아 둔 글 하나를 세운다 → 섰으면 True. 일이 이미 내려갔으면 False(보내는 쪽이 보통 길로 간다, F13). `alert` 면
    줄에서 실패할 때 알림 한 통이 간다 — 관제소가 들고 있다가 넘긴 글(이슈 #20705)은 보는 사람이 없다."""
    with _lock:
        entry = _jobs.get(sid)
        if entry is None:
            return False
        entry["held"].append((chat_id, body))
        if alert:
            entry["alert"].add(chat_id)
        return True


def halt(sid, chat_id):
    """깨우는 중인 글 `chat_id` 에 멈춤을 걸어 둔다 → 걸었나. 그 글을 깨우는 일이 없거나 이미 읽힌 것을 봤으면 False — 부른 쪽이 지금 멈춘다."""
    with _lock:
        entry = _jobs.get(sid)
        if entry is None or entry["read"] or entry["job"]["chat_id"] != chat_id:
            return False
        entry["halt"] = True
        return True


def wakes(sid, chat_id):
    """그 글을 깨우는 일이 돌고 아직 안 읽혔나(`halt` 를 걸 수 있나) — 읽기만 한다."""
    with _lock:
        entry = _jobs.get(sid)
        return entry is not None and not entry["read"] and entry["job"]["chat_id"] == chat_id


def halting(sid):
    """도는 깨우기 일에 멈춤이 걸려 있나 — 읽기만 한다."""
    with _lock:
        return bool((_jobs.get(sid) or {}).get("halt"))


def unhalt(sid):
    """걸어 둔 멈춤을 거둔다 → 그 글의 행 번호, 없었으면 None. 표식이 이미 섰으면 부른 쪽이 푼다."""
    with _lock:
        entry = _jobs.get(sid)
        if entry is None or not entry.get("halt"):
            return None
        entry["halt"] = False
        return entry["job"]["chat_id"]


def _read(entry):
    """첫 글이 읽힌 것을 봤다고 적는다 → 걸어 둔 멈춤이 있나. 이 뒤의 `halt` 는 False 다."""
    with _lock:
        entry["read"] = True
        return entry["halt"]


def _lined(entry):
    with _lock:
        return bool(entry["held"])


def _take(sid, entry, *, drop):
    """줄에 선 글을 모두 꺼낸다. `drop` 이고 꺼낼 것이 없으면 그 자리에서 메모리에서 내린다 — 확인과 내림이 한 잠금 안이라
    내린 뒤에 선 글은 없다(그 뒤의 `hold` 는 False)."""
    with _lock:
        if _jobs.get(sid) is not entry:
            return [], True
        items, entry["held"] = entry["held"], []
        if drop and not items:
            del _jobs[sid]
            _bump()
            return [], True
        return items, False


def start(job, *, spawn=None):
    """이 세션의 일을 메모리에 올리고 `spawn(fn)`(기본 데몬 스레드)으로 `run` 을 돈다. `job` 은 {iid, sid, chat_id, mid, body,
    cwd, path, on_done} 이고, 보내는 쪽이 주입받은 `resume`·`lookup`·`post` 를 실으면 그것이 기본값을 이긴다. spawn 이 실패하면
    메모리에서 내리고 예외를 올린다(행과 자리는 보내는 쪽이 정리한다)."""
    sid = job["sid"]
    entry = {"job": job, "held": [], "alert": set(), "halt": False, "read": False}
    with _lock:
        _jobs[sid] = entry
        _bump()

    def go():
        run(job, resume=job.get("resume") or dispatch.resume_claude, registry=sessguard.registry_rows,
            size_of=_size, job_state=job_state, read_rows=transcript.tail_rows,
            lookup=job.get("lookup") or peersock.lookup, post=job.get("post") or dispatch.post_chat,
            connect=tracker.connect)
    try:
        (spawn or _spawn)(go)
    except BaseException:
        with _lock:
            if _jobs.get(sid) is entry:
                del _jobs[sid]
                _bump()
        raise


def _size(path):
    try:
        return os.path.getsize(path) if path else 0
    except OSError:
        return 0


def job_state(id8):
    """잡 `<jobs>/<id8>/state.json` → {"state", "tempo", "updatedAt"(epoch 초)} — 문서 밖 계약이라 못 읽거나 꼴이 다르면 None(사건 없음).
    보관 자리로 옮긴 잡도 읽는다(`claude_run.job_path`, 이슈 #2134). 잡 파일이 없으면 다른 구동기에 묻는다(이슈 #20632)."""
    path = claude_run.job_path(id8, "state.json")
    if path is None:
        return None
    try:
        d = mirror.read_json(path)
    except FileNotFoundError:
        try:
            d = driver.job_state(id8)
        except driver.DriverError:
            return None
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    at = transcript._epoch(d.get("updatedAt"))
    if at is None:
        return None
    return {"state": str(d.get("state") or ""), "tempo": str(d.get("tempo") or ""), "updatedAt": at}


def ended_since(st, since):
    """`job_state` 의 답이 `since`(epoch 초) 뒤에 끝난 세션인가 — 모르면 아니다. 이어 띄우는 명령은 세션이 뜨기 전에 `updatedAt` 과 `tempo`
    (`active`)만 고치고 옛 `done` 을 첫 턴이 끝날 때까지 남긴다(이슈 #20887, CLI 2.1.358 실측). 끝난 세션의 `tempo` 는 `idle` 이다."""
    return bool(st) and st.get("state") in _STOPPED and st.get("tempo") != "active" and st.get("updatedAt", 0) >= since


def _registered(registry, sid):
    """레지스트리에 그 sid 의 산 행이 있나 — True/False, 못 읽었으면 None(모름 — 사건이 아니다)."""
    try:
        return any(r.get("sid") == sid for r in registry())
    except (sessguard.RegistryError, peersock.RegistryError, OSError):
        return None


def _takes(lookup, sid):
    """그 세션이 지금 글을 받나 — 막 뜬 세션은 등록부에 서고도 소켓 자리를 아직 안 적었을 수 있고, 그 PC 의 길이 닫혔을 수도 있다."""
    try:
        return bool((lookup(sid) or {}).get("sock"))
    except peersock.RegistryError:
        return False


def _sched_failed(db, chat_id, alert=()):
    """줄 서 있다 실패한 글이 예약 발송이거나(`via='sched'`) 관제소가 들고 있다가 넘긴 글(`alert` 에 든 행)이면 실패 알림 한 통(#20289·#20705).
    음성 메시지(이슈 #20346)도 같다 — 받아쓴 뒤 저절로 간 글이라 실패를 볼 사람이 화면에 없다. 그 행은 `alert` 에 안 들고 `chatstt` 가 행을 보고
    가른다(한 글에 한 통).
    `chatsched`·`chatstt` 가 이 모듈을 import 하므로 늦은 import. 알림 실패가 깨우기 일을 막지 않는다."""
    try:
        import chatsched
        import chatstt
        chatsched.notify_if_sched_failed(db, chat_id, alert=chat_id in alert)
        chatstt.notify_if_failed(db, chat_id)
    except Exception:  # noqa: BLE001
        pass


def _forward(db, sid, items, lookup, post, alert=()):
    """받아 둔 글을 id 차례로 소켓에 넘긴다. `held → sent` 가 1행일 때만 보낸다(거두기가 먼저 쳤으면 0행 — 안 보낸다). `alert` 가 None 이면
    실패를 알리지 않는다."""
    for cid, body in sorted(items, key=lambda x: x[0]):
        row, again = None, True
        with contextlib.suppress(Exception):        # 못 읽으면 아래의 넘기기가 까닭을 적는다
            row = lookup(sid)
            again = issue_file.place_ahead((row or {}).get("sock"), body)       # 첨부는 「보냄」으로 잡기 전에
        if tracker.set_session_chat_state(db, cid, "sent", only_from="held") != 1:
            continue
        try:
            if again:
                row = lookup(sid)
            if row is None:
                raise peersock.PeerError("레지스트리에 그 세션이 없다")
            post(row["sock"], body)
        except Exception as e:  # noqa: BLE001 — 한 글의 실패를 행에 남기고 다음 글로 간다
            if tracker.set_session_chat_state(db, cid, "failed", reason=sessionchat.post_why(e),
                                              only_from="sent") == 1 and alert is not None:
                _sched_failed(db, cid, alert)


def _to_after(db, items, alert):
    """멈춤이 선 턴 뒤에 줄 선 글 — 지금 넣으면 그 글의 도구까지 막힌다. 그 턴이 끝난 뒤로 넘긴다(이슈 #20705)."""
    for cid, body in sorted(items, key=lambda x: x[0]):
        if sessionchat.held_to_after(db, cid, body) is False and alert is not None:
            _sched_failed(db, cid, alert)


def _hand_over(db, job, entry, lookup, post):
    """깨우려던 세션이 이미 돌고 있었다 — 글은 안 들어갔으니 그 세션에 바로 넣는다. 멈춤이 서 있으면 그 턴이 끝난 뒤다. 사람이 이 글에 멈춤을
    걸어 두었으면 안 넣고 거둔다: 도는 턴은 이 글이 연 것이 아니다. 실패는 알리지 않는다 — 뒤이어 도는 `on_done` 이 행을 보고 알린다."""
    sid, cid = job["sid"], job["chat_id"]
    if entry is not None and _read(entry):
        unhalt(sid)
        tracker.set_session_chat_fate(db, cid, "", only_from="stop")
        tracker.set_session_chat_state(db, cid, "withdrawn", only_from="waking")
    elif tracker.set_session_chat_state(db, cid, "held", only_from="waking") == 1:
        if sessionctl.marker(sid) is not None:
            _to_after(db, [(cid, job["body"])], None)
        else:
            _forward(db, sid, [(cid, job["body"])], lookup, post, None)


def _stop_first(db, job, registry, read_rows, down):
    """걸어 둔 멈춤을 건다 → 걸었거나 답이 먼저 끝났거나 사람이 거뒀으면 True, 아직 못 걸었으면(등록부에 아직 안 섰거나 쉬는 중이라 하거나
    못 읽었다) False — 잠시 뒤 다시 부른다. 걸 턴이 없으면(끊겼다, `down()` — 잡이 멈췄다) None. 거는 사이 사람이 멈춤을 취소했으면 방금
    건 것을 푼다."""
    import sentact                 # 늦은 import — sentact 가 이 모듈을 부른다
    sid, path = job["sid"], job.get("path") or ""
    if not halting(sid):
        return True
    try:
        row = next((r for r in registry() if r.get("sid") == sid), None)
        rows = read_rows(path)
        # 등록부에 없는 것은 사라진 것이 아닐 수 있다 — 기록이 자란 것만으로 떴다고 본 세션은 등록부에 늦게 선다
        if row is None or not sessionctl.stop(db, job["iid"], sid, reg_row=row, rows=rows, path=path)[1].get("ok"):
            turns = transcript.turns(rows)
            if sentact.over(turns, job["mid"]):
                return None if sentact.cut_off(turns, job["mid"]) else True
            return None if row is None and down() else False
        if not halting(sid):
            sessionctl.cancel(db, job["iid"], sid, rows=rows)
        return True
    except Exception as e:  # noqa: BLE001 — 멈춤 실패가 깨우기 일을 죽이지 않는다
        if db.in_transaction:
            db.rollback()
        print(f"[sessionwake] {sid[:8]} 걸어 둔 멈춤을 못 걸었다 — {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return False


def run(job, *, resume, registry, size_of, job_state, read_rows, lookup, post, connect,
        sleep=time.sleep, clock=time.monotonic):
    """깨우기 일 하나의 몸통 — 이어 띄우기 → 등록 확인(sent·failed·상한) → `on_done` → 첫 글 읽힘 기다려 넘기기 → 자리 놓기.
    행을 바꾸는 문장은 모두 `tracker.set_session_chat_state(..., only_from=)`(F11) 이고 제 DB 연결(`connect()`)을 쓴다."""
    sid, cid, path = job["sid"], job["chat_id"], job.get("path") or ""
    with _lock:
        entry = _jobs.get(sid)
    got, fail, db, t_start, size0 = False, None, None, time.time(), 0

    def down():
        """이 일이 띄운 잡이 멈췄나(문서 밖 계약 — 모르면 아니다)."""
        return ended_since(job_state(sid[:8]), t_start)

    def ask(*a, **k):
        """이어 띄우기 — `down` 과 `grew` 의 기준을 부를 때마다 다시 잰다. 차례를 기다리는 사이 다른 자리가 이 세션을 띄웠다 멈췄을 수 있다."""
        nonlocal size0, t_start
        size0, t_start = size_of(path), time.time()
        return resume(*a, **k)
    try:
        # 연결도 try 안이다 — `tracker.connect()` 는 스키마·이전을 쓰다 바쁜 DB 에서 던질 수 있고, 그때도 아래 finally 가 일을
        # 메모리에서 내리고 깨우기 자리를 놓아야 한다(안 그러면 그 세션은 콘솔 재시작까지 영영 held·WAKING_BUSY). 행은 그대로
        # 두어 렌더가 일 없는 waking 으로 가른다.
        db = connect()
        # 이슈가 된 대화(이슈 #20544)면 세션이 아직 못 받은 이슈 글을 사람 글 뒤에 붙인다 — 세션이 뜬 것을 본 뒤에만 건넸다고 적는다
        with plainchat.wake_note(db, job.get("iid")) as (extra, told):
            ok, msg = sessionchat._call_resume(ask, sid, job["body"] + extra, job["cwd"])
            runs = ok == sessionchat.RUNS       # 이미 도는 세션이다. 기록이 자라는 것은 제 일이라 떴다는 표가 아니다

            def grew():
                """기록이 자랐나 — 떴는지 모르면 이 글이 읽힌 것까지 본다. 다리가 다시 이어지며 앞 회차의 밀린 꼬리가 거울에 붙어도 자란다."""
                return size_of(path) > size0 and (ok is True or job["mid"] in transcript.read_mids(read_rows(path)))
            if ok is False:
                fail = WHY_RESUME_FAIL.format(msg=msg)
            else:
                t0, seen = clock(), False
                while True:
                    reg = _registered(registry, sid)
                    if _takes(lookup, sid) if reg and runs else reg or not runs and grew():
                        seen, got = bool(reg), True
                        if not runs:            # 이미 도는 세션에는 아직 안 들어갔다 — 아래 `_hand_over` 가 넣는다
                            tracker.set_session_chat_state(db, cid, "sent", only_from="waking")
                            told()
                        break
                    if reg is False and down():
                        fail = WHY_RESUME_FAIL.format(msg=msg) if runs else WHY_NOT_UP
                        break
                    if clock() - t0 >= WAKE_CAP_S:
                        fail = None if ok is True else WHY_RESUME_FAIL.format(msg=sessionchat.shut_why(sid) or msg) if runs \
                            else sessionchat.unsure_why(msg)
                        break                   # 뜬 것을 아는 행은 그대로 둔다 — 렌더가 일 없는 waking 으로 가른다
                    sleep(WAKE_EVERY_S)
        if fail:
            tracker.set_session_chat_state(db, cid, "failed", reason=fail, only_from="waking")
            if fail.startswith(sessionchat.UNSURE_FAIL):
                fail = WHY_BEFORE       # 줄에 선 글은 안 들어간 것을 안다
        if got and runs:
            _hand_over(db, job, entry, lookup, post)
        on_done = job.get("on_done")
        if on_done:
            on_done()
        if got and entry is not None:
            t1, first_read, stop_by = clock(), runs, None
            while True:
                if not first_read:
                    first_read = job["mid"] in transcript.read_mids(read_rows(path))
                    if first_read and _read(entry):
                        stop_by = clock() + STOP_TRY_S
                if stop_by is not None:
                    stood = _stop_first(db, job, registry, read_rows, down)
                    if stood is False and clock() < stop_by:
                        sleep(WAKE_EVERY_S)
                        continue
                    if not stood:
                        unhalt(sid)             # 못 멈췄다 — 「멈추는 중」이라고 계속 말하지 않는다. 사람이 다시 누를 수 있다
                        tracker.set_session_chat_fate(db, cid, "", only_from="stop")
                    stop_by = None
                shut = sessionchat.shut_why(sid) if first_read and _lined(entry) else ""
                if shut:                        # 그 PC 의 길이 닫혔다(이슈 #20676) — 줄에 둔 채 기다린다
                    if clock() - t1 >= FORWARD_CAP_S:
                        fail = shut
                        break
                    sleep(WAKE_EVERY_S)
                    continue
                if first_read:
                    items, gone = _take(sid, entry, drop=True)
                    if gone:
                        break
                    if sessionctl.marker(sid) is not None:
                        _to_after(db, items, entry["alert"])
                    else:
                        _forward(db, sid, items, lookup, post, entry["alert"])
                    continue
                reg = _registered(registry, sid)
                seen = seen or bool(reg)
                if reg is False and seen:
                    fail = WHY_GONE         # 첫 글이 읽히기 전에 사라졌다 — 남은 줄은 아래 끝에서 failed
                    break
                if reg is False and down():   # 기록 성장으로만 확인된 세션 — 등록부엔 안 보였어도 잡이 멈췄으면 사라졌다(T6)
                    fail = WHY_GONE
                    break
                if clock() - t1 >= FORWARD_CAP_S:
                    break                   # 줄을 그대로 둔다 — 렌더가 일 없는 held 로 가른다
                sleep(WAKE_EVERY_S)
    finally:
        try:
            left = []
            if entry is not None:
                with _lock:
                    if _jobs.get(sid) is entry:
                        left = entry["held"]
                        del _jobs[sid]
                        _bump()
            # 사라짐으로 끝난 일(끄기 포함)은 유예 없이 놓는다 — 산 프로세스가 없어 두 번째 --resume 을 막을 까닭이 없다(재리뷰 N1)
            sessionchat._release_wake(sid, got and fail != WHY_GONE)
            for held_id, _body in left:
                if fail and db is not None:
                    if tracker.set_session_chat_state(db, held_id, "failed", reason=fail, only_from="held") == 1:
                        _sched_failed(db, held_id, entry["alert"])
        finally:
            if db is not None:
                db.close()
