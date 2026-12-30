"""chatstt — 음성 메시지를 받아써서 보내는 서버 몫(이슈 #20346, 설계 `specs/2026-12-11-20253-pan5-voice.md` 3.2·3.3).

녹음 하나는 `issue_session_chat` 의 행 하나(`state='stt'`)와 소리 파일 하나(`voicefile`)다. 올리면(`upload`) 행을 세우고 소리를 쓰고
대기 일 `chat_stt` 를 넣는다. 일(`run`)은 받아쓰기 스레드를 하나 띄우고 끝난다 — 받아쓰기는 몇 분이 걸릴 수 있어 콘솔의 일 고리(스레드
하나) 안에서 돌리지 않는다. 글이 서면(`finish`) `edit` 는 임시저장으로, `send` 는 받는 세션을 **그때** 골라 `chatsched.deliver` 로 보낸다.

행이 두 번 가지 않고 없어지지도 않게 하는 약속 셋.
- `stt` 에서 나가는 길은 모두 조건이 붙은 한 문장이다(`tracker.stt_*`·`claim_session_chat`·`stt_purge`). 겨루면 늦은 쪽이 0 을 받는다.
- 일은 행을 다시 읽고 할 일을 정한다. 같은 행의 일이 겹쳐도 뒤의 것은 할 일이 없다 — 그래서 모자랄 바에 더 넣는다.
- 콘솔이 내려가면 도는 받아쓰기가 사라지고 DB 가 잠기면 일을 못 넣는다. 뜰 때와 일 고리마다 열린 일이 없는 `stt` 행에 다시 넣는다(`recover`).

지우기는 두 걸음이다. 누르는 순간 행에 지움 대기를 달아(`voice/drop`) 그새 받아쓴 글이 가지 않게 하고, 12초 뒤 일이 행과 소리를 지운다.
부수효과(제공자·세션·스레드·알림)는 주입받는다. GET 에서 부르는 것은 `ready`·`sound` 뿐이고 둘 다 읽기만 한다."""
import json
import math
import sqlite3
import statistics
import sys
import threading
import time

import chathold
import chatsched
import plugin_registry
import sessionchat
import tracker
import voicefile
import work

KIND = "chat_stt"
MAX_BYTES = 10 * 1024 * 1024                   # 녹음 상한 — 120초 opus 는 약 1MB 다
DUR_MIN, DUR_MAX = 1, 125                      # 녹음은 120초에서 멈춘다. 끝이 조금 늦는 기기를 받는다
THENS = ("send", "edit")
TIMEOUT_S = 600                                # 받아쓰기 하나의 시한 — 줄 서서 기다린 시간은 안 든다
BUSY_RETRY_SEC = 10                            # 다른 받아쓰기가 돌 때 다시 보는 간격
EARLY_SEC = 600                                # 올리기를 앞지른 지우기를 기억하는 동안 — 기기의 올리기 시한(120초)보다 넉넉하다
DROP_SEC = 12                                  # 지움 대기를 단 뒤 지우기까지 — 화면의 되돌리기 10초보다 길다
ETA_BASE_S, ETA_RATIO = 15, 3.0
NOTIFY_KIND = "voice_fail"

NO_STT = "이 관제소는 지금 음성을 받아쓸 수 없다 — 받아쓰기 도구가 꺼져 있거나 설치되지 않았다"
BAD_DUR = f"녹음 길이가 맞지 않는다 — {DUR_MIN}초부터 {DUR_MAX}초까지 받는다"
BAD_THEN = "받아쓴 뒤 할 일은 보내기나 고치기다"
BAD_ONCE = "녹음을 가리는 값의 꼴이 아니다 — 화면을 다시 열고 녹음한다"
DROPPED = "올라오기 전에 지운 녹음이다"
DELETED = "다른 화면에서 지웠거나 글 칸으로 가져간 녹음이다"
NO_AUDIO = "녹음이 비었거나 webm 이 아니다 — 다시 녹음한다"
SAVE_FAIL = "녹음을 저장하지 못했다 — 잠시 뒤 다시 보낸다"
ENQUEUE_FAIL = "받아쓰기 일을 못 넣었다 — 「다시」를 누른다"
NO_SOUND = "녹음 파일이 없다 — 다시 녹음한다"
SOUND_GONE = "소리를 지웠다 — 다시 받아쓸 수 없으니 다시 녹음한다"
SILENT = "들린 말이 없다 — 다시 녹음한다"
TIMED_OUT = f"{TIMEOUT_S // 60}분 안에 받아쓰지 못했다 — 다시 받아쓰기를 누른다"
STT_FAIL = "받아쓰기에 실패했다"
WAIT_OVER = "6시간 동안 받아쓰지도 보내지도 못했다"
WAIT_OVER_SHUT = "6시간 동안 못 보냈다 — {why}"         # 닿지 않는 PC 의 세션(이슈 #20676)
MOVING = "팀으로 올린 이슈가 이 관제소에 들어오기를 기다린다"
USE_RESEND = "이 글은 세션을 골라 보내다 실패했다 — 「다시 보내기」로 보낸다"
STT_TITLE = "음성 메시지를 못 받아썼다 — #{iid}"
SEND_TITLE = "음성 메시지를 못 보냈다 — #{iid}"
UNSURE_TITLE = "음성 메시지가 들어갔는지 모름 — #{iid}"

_BUSY = threading.Lock()                       # 받아쓰기는 한 번에 하나 — whisper 가 CPU 여덟 스레드를 쓴다
_NOW = {"cid": None}                           # 스레드가 지금 맡은 행 — 열린 일이 없어도 버려진 행이 아니다(`recover`)
STRAY_SEC = 60                                 # 도는 콘솔이 일 없는 `stt` 행을 버려진 것으로 보는 나이 — 올리는 중인 행을 안 건드린다


_EARLY = {}                                    # 행이 서기 전에 지운 녹음 {once: 지운 때} — 이 프로세스의 기억이면 된다. 콘솔이 내려가면 그 올리기도 끊긴다
_EARLY_LOCK = threading.Lock()
_BURIED = {}                                   # 사람이 지웠거나 글 칸으로 가져가 행이 없어진 녹음 {once: 그때}. 올리기의 답을 잃은 기기는 하루까지 다시 올린다
BURIED_SEC = 25 * 3600                         # 기기가 녹음을 쥐는 하루(`web/talkrec.js` `KEEP_MS`)보다 넉넉하다


def _thread(fn):
    threading.Thread(target=fn, name="chatstt", daemon=True).start()


_spawn = _thread


def door():
    """받아쓰기 제공자, 자리가 비었으면 None."""
    return plugin_registry.PROVIDERS.get("stt")


def ready(p=None):
    """지금 음성을 받을 수 있나 — 화면이 마이크를 낼지와 올리기가 같이 묻는다. 파일만 보므로 싸다."""
    p = p or door()
    try:
        return bool(p is not None and p.available())
    except Exception as e:  # noqa: BLE001 — 플러그인의 고장이 화면을 막지 않는다
        _say(f"받아쓰기 제공자에 못 물었다 — {type(e).__name__}: {e}")
        return False


def _say(line):
    print(f"[{KIND}] {line}", file=sys.stderr, flush=True)


def _iso(epoch):
    return chatsched._iso(epoch)


def _row(conn, cid):
    """행을 번호로만 읽는다 — 이슈를 팀으로 올리면 행이 새 번호로 옮겨 가(`_follow`) 일에 적힌 번호가 낡는다. 이슈는 행의 것을 쓴다."""
    r = conn.execute("SELECT * FROM issue_session_chat WHERE id=?", (int(cid),)).fetchone()
    return dict(r) if r else None


def _follow(conn, row):
    """받아쓰는 사이 이슈를 팀으로 올렸으면 행을 새 번호로 옮긴다 → `(행, 아직 기다리나)`. 올리기는 옛 이슈를 닫고 세션만 새 번호에 붙여서,
    옛 번호에 두면 「이슈가 닫혔다」로 진다. 새 이슈의 사본은 다음 동기화에 들어온다 — 그 전에는 옮기지 않고 기다림이라 답한다."""
    import teampromote             # 늦은 import — 올리기 사슬은 무겁다
    new = teampromote.promoted_to(conn, row["issue_id"])
    if new is None:
        return row, False
    if tracker.get(conn, new) is None:
        return row, True
    tracker.stt_move(conn, row["id"], new)
    return _row(conn, row["id"]) or row, False


def _ratio(took, dur):
    """행에 적을 배율 — `eta` 를 거꾸로 푼 값이다. 늘 드는 15초를 빼지 않으면 짧은 녹음의 배율이 긴 녹음의 예상을 몇 배로 부풀린다."""
    return max(0.1, (took - ETA_BASE_S) / max(1, dur))


def eta(conn, dur):
    """받아쓰기에 걸릴 초 — 15초 + 길이 × 최근 20건 배율의 중앙값(잰 것이 없으면 3.0). 줄 서는 시간은 안 든다."""
    got = tracker.stt_ratios(conn)
    return int(round(ETA_BASE_S + int(dur) * (statistics.median(got) if got else ETA_RATIO)))


def sound(conn, iid, cid):
    """화면이 틀 소리의 경로, 없으면 None. 이 이슈(팀으로 올리기 전후 번호도 같은 대화다)의 음성 행일 때만 준다. 다시 보낸 행은 제
    소리가 없어 옛 행(`resend_of`)의 것을 쓴다. 읽기만 한다."""
    ids, seen = tracker.talk_ids(conn, iid), set()
    row = _row(conn, cid)
    while row and row["voice_dur"] and row["issue_id"] in ids and row["id"] not in seen:
        path = voicefile.find(row["issue_id"], row["id"]) if voicefile.may_have(row["created"]) else None
        if path:
            return path
        seen.add(row["id"])
        row = _row(conn, row["resend_of"]) if row["resend_of"] is not None else None
    return None


# ── 일 넣기와 실패 ────────────────────────────────────────────────────────────

def enqueue(conn, iid, cid, *, not_before, attempt=1, far=""):
    """받아쓰기(글이 이미 있으면 보내기) 일 하나를 넣는다. 못 넣으면 `sqlite3.Error`·`work.Refused` 가 오른다. `far` 는 가드가 다른 PC 때문에
    기다리게 한 까닭이다 — 기다림의 끝(`run`)이 댄다."""
    return work.enqueue(conn, KIND, {"iid": int(iid), "chat_id": int(cid), "try": int(attempt), **({"far": far} if far else {})},
                        executor_id=work.LOCAL_EXECUTOR, issue_id=int(iid), not_before=not_before)


def enqueue_drop(conn, row):
    """지움 대기 행을 지울 일 — 표지를 단 때(`updated`)에서 12초 뒤. 도장으로 그 표지를 실어, 되돌렸다 다시 지운 행을 옛 일이 먼저
    지우지 않는다."""
    at = (chatsched._epoch(row["updated"]) or time.time()) + DROP_SEC
    return work.enqueue(conn, KIND, {"iid": row["issue_id"], "chat_id": row["id"], "drop": row["updated"]},
                        executor_id=work.LOCAL_EXECUTOR, issue_id=row["issue_id"], not_before=_iso(at))


def _notify(iid, row, why):
    """실패 폰 알림 한 통 — 누르면 그 글로. 알림 실패가 일을 막지 않는다."""
    import config                  # 늦은 import — 알림 자리에서만
    import notify
    head = " ".join((row.get("text") or "").split())[:40]
    if not head:
        title, gist = STT_TITLE, f"음성 메시지를 못 받아썼다 — {why}"
    elif why.startswith(sessionchat.UNSURE_FAIL):
        title, gist = UNSURE_TITLE, why
    else:
        title, gist = SEND_TITLE, f"음성 메시지를 못 보냈다 — {why}"
    try:
        notify.emit(NOTIFY_KIND, title.format(iid=int(iid)), body=f"{why} · 「{head}」" if head else why, issue_id=int(iid),
                    url=f"{config.OPS_SVC_BASE}/issues/{int(iid)}/talk#m-{row.get('mid') or ''}", about="", gist=gist)
    except Exception as e:  # noqa: BLE001
        _say(f"#{iid} 실패 알림을 못 냈다 — {type(e).__name__}: {e}")


def notify_if_failed(conn, chat_id):
    """깨우기 일의 줄에 섰거나(`sessionwake`) 멈춘 턴이 끝나기를 기다리다(`sessionchat.run_after`) 실패한 음성 메시지면 알림 한 통. 한도로 미뤘다 간 행은 예약 발송 알림이 맡고, 사람이 다시
    보낸 행은 보통 다시 보내기처럼 화면으로만 알린다."""
    cur = conn.execute("SELECT issue_id, text, mid, reason FROM issue_session_chat WHERE id=? AND state='failed'"
                       " AND voice_dur>0 AND stt_then='send' AND via='' AND resend_of IS NULL", (int(chat_id),))
    got = cur.fetchone()                       # 연결의 row_factory 는 건드리지 않는다 — 깨우기 일의 연결이다
    if got:
        row = dict(zip(("issue_id", "text", "mid", "reason"), tuple(got)))
        _notify(row["issue_id"], row, row["reason"] or "")


# ── 올리기 ────────────────────────────────────────────────────────────────────

def _dur(raw):
    """녹음 길이 글 → 1~125 의 정수 초, 아니면 None."""
    try:
        x = float(raw)
    except ValueError:
        return None
    if not math.isfinite(x):
        return None
    d = math.floor(x + 0.5)
    return d if DUR_MIN <= d <= DUR_MAX else None


def _again(conn, row, audio, now):
    """같은 녹음이 다시 왔다 — 먼저 선 행으로 답한다. 처음 올리다 소리를 쓰기 전에 콘솔이 내려갔으면 행만 남고 소리가 없다. 기기는 이 답을
    보고 제 녹음을 지우므로, 그때는 이번에 온 소리로 채우고 받아쓰기를 다시 넣는다."""
    iid, cid = row["issue_id"], row["id"]
    if not row["text"] and row["state"] in ("stt", "failed") and voicefile.find(iid, cid) is None:
        try:
            voicefile.save(iid, cid, audio)
        except OSError as e:
            return 500, {"error": f"{SAVE_FAIL}: {e}"}
        if row["state"] == "failed":
            tracker.stt_again(conn, iid, cid)
        bad = _start(conn, iid, cid, now)
        if bad:
            return bad
        row = _row(conn, cid) or row
    return 200, {"ok": True, "state": row["state"], "mid": row["mid"], "chat_id": cid, "eta": eta(conn, row["voice_dur"]),
                 "again": True}


def _start(conn, iid, cid, now, **more):
    """행의 일을 지금 때로 넣는다 → None, 못 넣으면 행을 실패로 두고 500 답."""
    try:
        enqueue(conn, iid, cid, not_before=_iso(now))
    except (sqlite3.Error, work.Refused) as e:
        row = _row(conn, cid) or {}
        # 일 없이 받아쓰는 중으로 두면 영영 안 끝난다. 받는 세션은 아직 안 골랐으니 비운다
        tracker.stt_fail(conn, cid, f"{ENQUEUE_FAIL}: {e}", sid="" if row.get("text") else None)
        return 500, {"error": f"{ENQUEUE_FAIL}: {e}", "state": "failed", "chat_id": cid, **more}
    return None


def bury(row, delete, now=None):
    """음성 행을 지우는 일 하나(`delete` → 지운 행 수)를 열쇠를 기억하며 한다 → 그 수. 답을 잃은 기기가 같은 녹음을 다시 올려, 지운 말이 새
    행으로 서서 세션에 가지 않게 한다. 기억을 먼저 남긴다 — 지운 뒤에 남기면 그 사이에 닿은 올리기가 샌다. 이 프로세스의 기억이다."""
    once = row["once"] if row["voice_dur"] else ""
    if not once:
        return delete()
    now, n = time.time() if now is None else now, 0
    with _EARLY_LOCK:
        for k in [k for k, at in _BURIED.items() if now - at > BURIED_SEC]:
            del _BURIED[k]
        _BURIED[once] = now
    try:
        n = delete()
    finally:
        if n != 1:
            with _EARLY_LOCK:
                _BURIED.pop(once, None)
    return n


def _buried(once, undone, now):
    """지운 녹음이 다시 왔나. 지운 그 기기가 되돌린 것(`undone`)이면 기억을 걷고 새로 세운다."""
    with _EARLY_LOCK:
        if undone:
            _BURIED.pop(once, None)
        at = _BURIED.get(once)
    return at is not None and now - at <= BURIED_SEC


def _once_row(conn, iid, once):
    r = conn.execute("SELECT * FROM issue_session_chat WHERE issue_id=? AND once=?", (int(iid), once)).fetchone()
    return dict(r) if r else None


def upload(conn, iid, fields, audio, *, agents, agents_err, provider=None, now=None):
    """`POST /issues/<id>/sessionchat/voice` → (코드, 응답). 폼 `dur`(초)·`then`(`send`|`edit`)·`sid`(받는 세션 바람, 비어도 된다)·`once`
    (같은 녹음을 두 번 세우지 않는 열쇠, 꼭 있어야 한다)·`undone`(지웠다 되돌린 녹음)과 소리 바이트. 200 이면 녹음은 관제소 몫이다 — 기기는 제 녹음을 지워도 된다."""
    now = time.time() if now is None else now
    issue = tracker.get(conn, iid)
    if issue is None:
        return 404, {"error": "없는 이슈다"}
    shut = sessionchat.closed_temp(issue)
    if shut is not None:
        return shut
    if not ready(provider):
        return 503, {"error": NO_STT}
    one = sessionchat._one
    dur, then, sid, once = _dur(one(fields, "dur")), one(fields, "then"), one(fields, "sid"), one(fields, "once")
    if dur is None:
        return 400, {"error": BAD_DUR}
    if then not in THENS:
        return 400, {"error": BAD_THEN}
    if not sessionchat.ONCE_RE.match(once):
        return 400, {"error": BAD_ONCE}
    if sid:
        _mine, err = sessionchat._check_sid(conn, iid, sid, agents, agents_err)
        if err:
            return err
    if not audio or not voicefile.is_webm(audio):
        return 400, {"error": NO_AUDIO}
    old = _once_row(conn, iid, once)
    if old is not None:
        return _again(conn, old, audio, now)
    if _buried(once, one(fields, "undone"), now):
        return 409, {"error": DELETED, "deleted": True}
    if tracker.pre_count(conn, iid) >= chatsched.CAP:
        return 400, {"error": chatsched.CAP_FULL}
    if then == "send" and chatsched.closed(issue):
        return 409, {"error": chatsched.CLOSED}
    mid = sessionchat.new_mid()
    try:
        cid = tracker.add_session_chat(conn, iid, sid, mid, "socket", "", [], state="stt", once=once, voice_dur=dur,
                                       stt_then=then)
    except sqlite3.IntegrityError:             # 같은 녹음을 두 요청이 함께 올렸다
        old = _once_row(conn, iid, once)
        if old is None:
            return 409, {"error": chatsched.LATE_ROW, "late": True}
        return _again(conn, old, audio, now)
    # 행을 세운 뒤에 본다 — 지우기는 거꾸로 표를 먼저 남기고 행을 찾으므로(`_drop_once`) 어느 차례로 겹쳐도 한쪽은 안다
    if _early_take(once):
        tracker.delete_pre_chat(conn, iid, cid)
        return 409, {"error": DROPPED, "gone": True}
    try:
        voicefile.save(iid, cid, audio)
    except OSError as e:
        tracker.delete_pre_chat(conn, iid, cid)
        return 500, {"error": f"{SAVE_FAIL}: {e}"}
    return _start(conn, iid, cid, now, mid=mid) or (
        200, {"ok": True, "state": "stt", "mid": mid, "chat_id": cid, "eta": eta(conn, dur)})


# ── 일(`chat_stt`) ────────────────────────────────────────────────────────────

def _done(why, **extra):
    return (True, why), "done", {"reason": why, **extra}


def _held(why, sec):
    return (False, why), "held", {"retry_sec": sec, "reason": why}


def run(p, *, connect=None, deps=None, provider=None, spawn=None, limit=None, notify=None, now=None):
    """`chat_stt` 일 하나 → `(값, 끝 상태, 결과)`(`work.register` 꼴). 페이로드 `{iid, chat_id, try}` 또는 지우는 일 `{…, drop}`.
    - 행이 `stt` 가 아니거나 지움 대기면 할 일이 없다. 되돌리기가 새 일을 넣는다.
    - 글이 이미 있으면(다시 시도, 콘솔 재기동, 되돌리기) 받아쓰지 않고 `finish` 로 보낸다.
    - 글이 없으면 스레드를 띄운다. 다른 받아쓰기가 돌면 10초 뒤 같은 일로 다시 본다.
    - 행이 선 지 6시간을 넘겼으면 실패로 둔다. 되풀이되는 고장이나 오래 꺼져 있던 콘솔이 묵은 말을 뒤늦게 보내지 않는다.
    뜻밖의 예외(잠긴 DB)는 1분 뒤 다시 본다 — 행이 상태를 들고 있어 몇 번을 돌아도 한 번만 간다."""
    connect = connect or tracker.connect
    kw = {"connect": connect, "deps": deps, "limit": limit, "notify": notify or _notify}
    cid, attempt = int(p["chat_id"]), int(p.get("try") or 1)
    db = None
    try:
        db = connect()
        row = _row(db, cid)
        if "drop" in p:
            return _purge(db, row, p["drop"])
        if row is None or row["state"] != "stt" or row["reason"] == tracker.STT_DROP:
            return _done("받아쓰거나 보낼 음성이 아니다 — 보냈거나 지웠다")
        t = time.time() if now is None else now
        if t - (chatsched._epoch(row["created"]) or t) > chatsched.LATE_MAX_SEC:
            shut = sessionchat.shut_why(row["sid"]) if row["text"] and row["sid"] else ""
            shut = shut or p.get("far", "")                # 가드가 다른 PC 때문에 기다리게 했다
            return _done(_fail(db, row, WAIT_OVER_SHUT.format(why=shut) if shut else WAIT_OVER, kw["notify"]))
        if row["text"]:
            return _done(finish(db, cid, attempt=attempt, now=now, **kw))
        if not _BUSY.acquire(blocking=False):
            return _held("다른 음성을 받아쓰는 중이다", BUSY_RETRY_SEC)

        def free():
            _NOW["cid"] = None
            _BUSY.release()

        def go():
            try:
                _transcribe(cid, attempt=attempt, provider=provider, now=now, **kw)
            finally:
                free()
        _NOW["cid"] = cid
        try:
            (spawn or _spawn)(go)
        except BaseException:
            free()
            raise
        return _done("받아쓰기를 시작했다")
    except Exception as e:  # noqa: BLE001
        _say(f"행 {cid} 의 일이 걸렸다 — {type(e).__name__}: {e}")
        return _held(f"{type(e).__name__}: {e}", chatsched.RETRY_SEC)
    finally:
        if db is not None:
            db.close()


def _fail(conn, row, why, notify, sid=""):
    """행을 실패로 두고 알린다 → 까닭. 받는 세션을 고르기 전에 진 행은 `sid` 를 비운다 — 어느 세션에도 넘긴 적이 없다는 표지다
    (`tracker.stt_unsent`). 못 받아쓴 행은 사람이 고른 세션을 남긴다(`sid=None`)."""
    if tracker.stt_fail(conn, row["id"], why, sid=sid if row["text"] else None) == 1:     # 지움 대기면 0 이다
        row = _follow(conn, _row(conn, row["id"]) or row)[0]
        notify(row["issue_id"], row, why)
    return why


def _purge(conn, row, stamp):
    """지움 대기 행과 소리를 지운다 — 표지가 이 일이 받은 그것일 때만."""
    if row is None or bury(row, lambda: tracker.stt_purge(conn, row["id"], stamp)) != 1:
        return _done("지울 음성이 아니다 — 되돌렸거나 이미 지웠다")
    voicefile.remove(row["issue_id"], row["id"])
    return _done("지웠다", deleted=row["id"])


def _why(e):
    """제공자가 진 까닭 — 사람이 읽을 첫 줄."""
    if isinstance(e, TimeoutError):
        return TIMED_OUT
    line = next((x.strip() for x in str(e).splitlines() if x.strip()), "") or type(e).__name__
    return f"{STT_FAIL} — {line}"


def _transcribe(cid, *, connect, attempt, provider, now, deps, limit, notify):
    """받아쓰기 스레드의 몸통 — 제 DB 연결을 쓴다. 받아쓰는 동안은 연결을 놓는다(몇 분이 걸린다). 뜻밖에 죽으면 일을 다시 넣는다 — 안
    그러면 행이 콘솔이 다시 뜰 때까지 받아쓰는 중으로 남는다."""
    try:
        db = connect()
        try:
            row = _row(db, cid)
            if row is None or row["state"] != "stt" or row["text"]:
                return
            iid = row["issue_id"]
            text, why, took = _listen(provider or door(), voicefile.find(iid, cid))
            row = _row(db, cid)
            if row is None:
                return
            iid = row["issue_id"]
            if not text:
                _fail(db, row, why, notify)     # 지움 대기면 그대로 둔다 — 되돌리면 다시 받아쓴다
                return
            if tracker.stt_done(db, cid, text, _ratio(took, row["voice_dur"])) != 1:
                return
            try:
                voicefile.after_text(db, iid, cid)
            except Exception as e:  # noqa: BLE001 — 소리를 못 지워도 글은 간다. 하루 한 번 정리가 다시 본다
                _say(f"행 {cid} 의 소리를 못 지웠다 — {type(e).__name__}: {e}")
            finish(db, cid, attempt=attempt, now=now, connect=connect, deps=deps, limit=limit, notify=notify)
        finally:
            db.close()
    except Exception as e:  # noqa: BLE001
        _say(f"행 {cid} 의 받아쓰기가 걸렸다 — {type(e).__name__}: {e}")
        try:
            db = connect()
            try:
                row = _row(db, cid)
                if row is not None and row["state"] == "stt":
                    enqueue(db, row["issue_id"], cid, not_before=_iso(time.time() + chatsched.RETRY_SEC), attempt=attempt)
            finally:
                db.close()
        except Exception as e2:  # noqa: BLE001 — 콘솔이 다시 뜰 때 `recover` 가 잡는다
            _say(f"행 {cid} 의 일을 다시 못 넣었다 — {type(e2).__name__}: {e2}")


def _listen(p, path):
    """소리 하나를 받아쓴다 → (글, 까닭, 걸린 초). 글이 비면 까닭이 찬다."""
    if path is None:
        return "", NO_SOUND, 0
    if not ready(p):
        return "", NO_STT, 0
    t0 = time.monotonic()
    try:
        text = p.transcribe(path, TIMEOUT_S)
    except Exception as e:  # noqa: BLE001 — 플러그인이 무엇을 던지든 그 행의 실패다
        return "", _why(e), 0
    text = (text or "").strip()[:sessionchat.TEXT_MAX].strip()
    return text, "" if text else SILENT, time.monotonic() - t0


def finish(conn, cid, *, connect, deps, attempt, now, limit, notify):
    """받아쓴 행을 할 일대로 끝낸다 → 한 줄. 행을 다시 읽어 `stt` 가 아니거나 지움 대기면 아무것도 안 한다.
    - `edit` 는 임시저장이다. 세션에 가지 않는다.
    - `send` 는 받는 세션을 지금 고른다. 계정 한도로 막히면 예약 발송의 한도 기다림(`sched`/`limit`)에 넘기고, 그 밖은 보낸다.
    - 인계 중이거나 깨우기 자리가 잡혀 있거나 받는 세션의 PC 가 닿지 않거나(이슈 #20676) 팀으로 올린 이슈의 사본이 아직 없으면 실패가 아니다 — 1분 뒤 다시 본다(`run` 이 6시간에 끊는다).
      먼저 보낸 글을 아직 넘기는 중이면 1초 뒤다. 받아쓰는 동안 취소할 수 있었으므로 「보내기 취소 시간」은 더 갖지 않는다(이슈 #20705).
    - 사람이 건 멈춤이 서 있고 그 턴이 아직 돌면 그 턴이 끝난 뒤로 간다(`chatsched.deliver` 의 `human`).
    - 첫 실패는 1분 뒤 한 번 더, 둘째는 실패. 들어갔는지 모르는 글은 다시 보내지 않는다."""
    now = time.time() if now is None else now
    row = _row(conn, cid)
    if row is None or row["state"] != "stt" or row["reason"] == tracker.STT_DROP or not row["text"]:
        return "보낼 음성이 아니다 — 보냈거나 지웠다"
    row, moving = _follow(conn, row)
    iid = row["issue_id"]

    def fail(why, sid=""):
        return _fail(conn, row, why, notify, sid)

    def later(why, sid, n, sec=chatsched.RETRY_SEC, far=""):
        try:
            enqueue(conn, iid, cid, not_before=_iso(now + sec), attempt=n, far=far)
        except (sqlite3.Error, work.Refused) as e:
            return fail(f"{ENQUEUE_FAIL}: {e} — {why}", sid)
        return why
    if moving:
        return later(MOVING, "", attempt)
    if row["stt_then"] != "send":
        tracker.stt_to_kept(conn, cid)
        return "임시저장으로 두었다"
    if chatsched.closed(tracker.get(conn, iid)):
        return fail(chatsched.CLOSED)
    d = deps if deps is not None else chatsched.live_deps()
    sid, why = chatsched.pick_sid(conn, iid, row["sid"], agents=d.agents, registry=d.registry)
    if not sid:
        return fail(why)
    if (limit or chatsched.limit_held)(conn, sid, now):
        due = _iso(now)
        try:            # 일을 먼저 넣는다 — 행을 먼저 바꾸고 콘솔이 내려가면 보낼 일이 없는 예약 행이 남는다
            chatsched.enqueue(conn, iid, cid, due, not_before=_iso(now + chatsched.LIMIT_RETRY_SEC))
        except (sqlite3.Error, work.Refused) as e:
            return fail(f"{chatsched.ENQUEUE_FAIL}: {e}")
        tracker.stt_to_sched(conn, cid, due, chatsched.LIMIT)
        return chatsched.LIMIT_HELD
    # 이 음성보다 먼저 보내 들고 있는 글(이슈 #20705)이 먼저 간다. 넣기가 끝날 때까지 넘기는 자리를 잡는다 — 이 글을 빼라는 글이 본 글보다
    # 먼저 들어가지 않게. 자리가 잡혀 있거나 앞 글이 남았으면 기다리지 않고 다시 본다(일 고리는 하나다)
    spot = chathold.lock(iid)
    if not spot.acquire(blocking=False):
        return later(chatsched.HOLD_AHEAD, "", attempt, chathold.AGAIN_SEC)
    try:
        if chathold.clear(conn, iid, sid, before=cid, deps=d, now=now, connect=connect)[1]:
            return later(chatsched.HOLD_AHEAD, "", attempt, chathold.AGAIN_SEC)
        code, obj = chatsched.deliver(conn, iid, row, sid, d, now=now, mark=False, human=True, keep_on_fail=attempt < 2,
                                      notify=notify, connect=connect)
    finally:
        spot.release()
    if code == 200:
        return "멈춘 일이 끝나면 보낸다" if obj.get("state") == "after" else "보냈다"
    if obj.get("late"):
        return chatsched.LATE_ROW
    why = str(obj.get("error") or f"HTTP {code}")
    if obj.get("wait"):
        return later(why, sid, attempt, far=obj.get("far", ""))
    if attempt < 2 and not obj.get("unsure"):
        return later(why, sid, 2)
    cur = _row(conn, cid) or {}
    if cur.get("state") == "failed":           # 소켓 실패 — `deliver` 가 이미 적었다
        notify(iid, cur, why)
        return why
    return fail(why, sid)


work.register(KIND, lambda p: run(p))


def recover(conn, now=None, min_age=0):
    """`stt` 행마다 열린 일이 없으면 다시 넣는다 → 넣은 수. 받아쓰는 중에 내려간 행은 처음부터 다시 받아쓰고, 글이 선 행은 보내기만 한다.
    지움 대기 행은 지우는 일을 넣는다. 콘솔이 뜰 때 일 고리보다 먼저 한 번, 그 뒤로는 고리가 회차마다 부른다(`sweep`) — DB 가 잠겨 일을
    못 넣은 행이 다음 기동까지 갇히지 않게. 스레드가 맡은 행과 바뀐 지 `min_age` 초가 안 된 행은 건너뛴다."""
    now, have, mine = time.time() if now is None else now, set(), _NOW["cid"]
    rows = [r for r in tracker.stt_rows(conn)
            if r["id"] != mine and not 0 <= now - (chatsched._epoch(r["updated"]) or 0) < min_age]
    if not rows:
        return 0
    for (raw,) in conn.execute("SELECT payload FROM work WHERE kind=? AND executor_id=? AND state IN ('queued','leased','started')",
                               (KIND, work.LOCAL_EXECUTOR)):
        try:
            p = json.loads(raw)
            have.add((int(p["chat_id"]), p.get("drop")))
        except (KeyError, TypeError, ValueError):
            continue
    n = 0
    for row in rows:
        drop = row["reason"] == tracker.STT_DROP
        if (row["id"], row["updated"] if drop else None) in have:
            continue
        try:                                   # 한 행의 실패가 나머지를 막지 않는다
            if drop:
                enqueue_drop(conn, row)
            else:
                enqueue(conn, row["issue_id"], row["id"], not_before=_iso(now))
            n += 1
        except (sqlite3.Error, work.Refused) as e:
            _say(f"행 {row['id']} 의 일을 다시 못 넣었다 — {type(e).__name__}: {e}")
    return n


def sweep(conn):
    """콘솔 일 고리의 걸음 — 도는 동안 버려진 행을 줍는다."""
    return recover(conn, min_age=STRAY_SEC)


# ── 조작(`POST /issues/<id>/sessionchat/voice/<동작>`) ─────────────────────────

OPS = ("voice/again", "voice/edit", "voice/drop", "voice/undo", "voice/delete")


def _early_take(once):
    """앞질러 온 지우기가 있었나 — 있었으면 표를 걷는다. 한 번만 막아서, 되돌린 녹음을 같은 열쇠로 다시 올리면 선다."""
    with _EARLY_LOCK:
        return _EARLY.pop(once, None) is not None


def _drop_once(conn, iid, once, now):
    """`voice/drop` 을 녹음의 열쇠로(이슈 #20347) — 지우고 답을 받기 전에 화면을 떠난 기기는 행 번호를 모른다 → 행, 아직 안 섰으면 None.
    그때는 표를 남겨 뒤에 닿는 올리기가 행을 세우지 않게 한다."""
    with _EARLY_LOCK:
        for k in [k for k, at in _EARLY.items() if now - at > EARLY_SEC]:
            del _EARLY[k]
        _EARLY[once] = now
    for n in tracker.talk_ids(conn, iid):
        row = _once_row(conn, n, once)
        if row is not None:
            _early_take(once)
            return row
    return None


def act(conn, iid, op, fields, *, provider=None, now=None):
    """음성 메시지 조작 한 번 → (코드, 응답). `fields` 는 urlencoded 폼(`id` — 행 번호, 지우기는 `once` 도 된다). 상태 전이는 모두 조건 한 문장이라 일이나 다른
    기기와 겨뤄 늦은 쪽은 409 `late`(지금 상태)다."""
    now = time.time() if now is None else now
    raw, once = sessionchat._one(fields, "id"), sessionchat._one(fields, "once")
    if op == "voice/drop" and not raw and sessionchat.ONCE_RE.match(once):
        got = _drop_once(conn, iid, once, now)
        if got is None:
            return 200, {"ok": True, "drop": True}
        raw = str(got["id"])
    if not (raw.isascii() and raw.isdecimal()):
        return 400, {"error": "글 번호 꼴이 아니다"}
    row = _row(conn, int(raw))
    if row is None or not row["voice_dur"] or row["issue_id"] not in tracker.talk_ids(conn, iid):
        return 409, {"error": chatsched.NO_ROW, "gone": True}
    cid, iid = row["id"], row["issue_id"]      # 팀으로 올리기 전후 번호는 같은 대화다 — 행이 사는 번호로 한다

    def late():
        cur = _row(conn, cid)
        if cur is None:
            return 409, {"error": chatsched.NO_ROW, "gone": True}
        return 409, {"error": chatsched.LATE_ROW, "late": cur["state"]}
    if op == "voice/edit":
        return _act_edit(conn, iid, cid, late)
    if op == "voice/delete":
        if not (row["state"] == "stt" or tracker.stt_failed(row) or tracker.stt_unsent(row)) \
                or bury(row, lambda: tracker.delete_pre_chat(conn, iid, cid), now) != 1:
            return late()
        voicefile.remove(iid, cid)
        return 200, {"ok": True, "deleted": cid}
    if op == "voice/drop":
        if tracker.stt_drop(conn, iid, cid) != 1:
            return late()
        cur = _row(conn, cid)
        try:
            if cur is not None:
                enqueue_drop(conn, cur)
        except (sqlite3.Error, work.Refused) as e:
            tracker.stt_undrop(conn, iid, cid)
            return _start(conn, iid, cid, now) or (500, {"error": f"못 지웠다 — 다시 누른다: {e}"})
        return 200, {"ok": True, "state": "stt", "drop": True, "chat_id": cid}
    if op == "voice/undo":
        if tracker.stt_undrop(conn, iid, cid) != 1:
            return late()
        # 도는 받아쓰기가 있든 없든 일을 넣는다 — 스레드가 막 끝나는 참이면 「도는 중」을 믿었다가 아무도 안 보내는 행이 된다
        return _start(conn, iid, cid, now) or (200, {"ok": True, "state": "stt", "chat_id": cid})
    return _act_again(conn, iid, row, late, provider, now)


def _act_edit(conn, iid, cid, late):
    """`voice/edit`(이슈 #20347) — 받아쓰는 말풍선의 「고치기」. 글이 아직 없으면 받아쓴 뒤 할 일만 바꾸고, 이미 있으면 곧장 임시저장이다
    (보내기의 잡기와 한 문장씩 겨룬다). 이미 그렇게 된 행은 그대로 200 이다."""
    if tracker.stt_want_edit(conn, iid, cid) == 1:
        return 200, {"ok": True, "state": "stt", "then": "edit", "chat_id": cid}
    if tracker.stt_to_kept(conn, cid) == 1:
        tracker.stt_mark_edit(conn, cid)
        return 200, {"ok": True, "state": "kept", "chat_id": cid}
    cur = _row(conn, cid) or {}
    if cur.get("stt_then") == "edit" and cur.get("reason") != tracker.STT_DROP:
        if cur["state"] == "stt":
            return 200, {"ok": True, "state": "stt", "then": "edit", "chat_id": cid}
        if cur["state"] == "kept":
            return 200, {"ok": True, "state": "kept", "chat_id": cid}
    return late()


def _act_again(conn, iid, row, late, provider, now):
    """`voice/again` — 실패한 받아쓰기는 다시 받아쓰고, 받아썼는데 세션을 못 골라 못 간 글은 받아쓰지 않고 다시 보낸다."""
    row = _follow(conn, row)[0]
    cid, iid, unsent = row["id"], row["issue_id"], tracker.stt_unsent(row)
    if row["state"] == "failed" and row["text"] and not unsent:
        return 409, {"error": USE_RESEND, "code": "resend"}
    if not unsent and not tracker.stt_failed(row):
        return late()
    if row["stt_then"] == "send" and chatsched.closed(tracker.get(conn, iid)):
        return 409, {"error": chatsched.CLOSED}
    if not unsent:
        if voicefile.find(iid, cid) is None:
            return 409, {"error": SOUND_GONE, "code": "nosound"}
        if not ready(provider):
            return 503, {"error": NO_STT}
    if (tracker.stt_resend if unsent else tracker.stt_again)(conn, iid, cid) != 1:
        return late()
    out = {"ok": True, "state": "stt", "chat_id": cid}
    if not unsent:
        out["eta"] = eta(conn, row["voice_dur"])
    return _start(conn, iid, cid, now) or (200, out)
