"""chatsched — 보내기 전 글: 임시저장(`kept`)·예약 발송(`sched`)의 서버 몫(이슈 #20289, 설계
`specs/2026-12-11-20253-pan2-schedule-and-limit.md` 3절).

새 표 없이 `issue_session_chat` 에 얹는다. 행은 이슈에 묶이고 `sid` 는 사람이 고른 세션 바람이다 — 받는 세션은 보낼 때 정한다
(`pick_sid`, 작성 줄 기본 받는 세션 규칙 `talkview.default_sid` 와 같다). 예약은 대기 일 `chat_sched`(`work.enqueue`,
`not_before=due`)가 콘솔 15초 고리에서 돈다(`run_sched`). 보낼 때는 행을 그 자리에서 `sched → sent|waking` 으로 바꾼다
(`tracker.claim_session_chat` 한 문장 — 둘이 겨뤄도 하나만 보낸다). 이어 띄우기는 `sessionwake` 일이 새 행이 아니라 이 행에
결과를 적는다(일의 `chat_id`).

갈래(설계 3.2) — 닫힌·보관 이슈는 `failed` · 받는 세션이 계정 한도로 서 있고 깨우기 기준만큼 여유가 없으면 `sched`/`limit` 로 두고
10분 뒤 다시(`limit_held`) · 받는 세션이 일하는 중이면 지금 넣는다(갈림길 1) · 첫 실패는 1분 뒤 한 번 더, 또 실패하면 `failed` ·
예약 시각을 6시간 넘겨 지났으면 `failed`(시안 7절 경험값, 한도로 미룬 행은 빼고). 실패는 폰 알림 한 통(`sched_fail`).

**부수효과는 주입받는다**(`Deps`) — 시험이 가짜 등록부·소켓·이어 띄우기로 돈다. GET 에서 부르지 않는다."""
import collections
import sqlite3
import sys
import time
import traceback

import acctroom
import defaults
import dispatch
import issue_file
import limitwake
import peersock
import sessguard
import sessionchat
import sessionwake
import tracker
import transcript
import voicefile
import work

KIND = "chat_sched"
# 임시저장·예약 — 때를 바꾸거나 지금 보낼 수 있는 행. 관제소가 들고 있는 글(`hold`)과 받아쓰는 중인 음성(`stt`)은 이 화면의 조작이 안 건드린다
PRE = tracker.CHAT_DRAFT_STATES
LIMIT = "limit"                                # `sched` 행의 사유 — 계정 한도로 미룸
VIA = "sched"                                  # 예약대로 관제소가 보낸 행의 표지
ROOM = "room"                                  # `due` 자리 값 — 「계정 여유가 생기면」(시안 판단 7)
CAP = 50                                       # 이슈마다 임시저장+예약(설계 3.1)
DUE_MIN_SEC, DUE_MAX_SEC = 5 * 60, 7 * 86400   # 예약 범위(시안 판단 8)
DUE_SLACK_SEC = 60                             # 「5분 뒤」 경계가 오는 길에 몇 초 늦어도 받는다
LIMIT_RETRY_SEC = 600                          # 한도로 미룬 행을 다시 보는 간격(설계 3.2)
RETRY_SEC = 60                                 # 첫 실패 뒤 한 번 더(설계 3.2)
OWN_SLACK_SEC = 60                             # 지울 때 「이 행이 저장한 첨부」로 치는 첨부 시각 여유(리뷰 M3, `_drop_unshared`)
LATE_MAX_SEC = 6 * 3600                        # 예약 시각을 이만큼 넘겨 지났으면 보내지 않는다(시안 7절, 끝난 뒤 보내기 6시간과 맞춤)

CAP_FULL = f"이 이슈에 보내기 전 글이 {CAP}개다 — 하나를 보내거나 지운 뒤 건다"
BAD_DUE = "보낼 시각 꼴이 아니다(YYYY-MM-DDTHH:MM)"
DUE_EARLY = "보낼 시각은 5분 뒤부터다"
DUE_LATE = "보낼 시각은 7일 안이다"
ENQUEUE_FAIL = "예약 발송 일을 못 넣었다"
NO_ROW = "그 글을 못 찾았다 — 다른 기기에서 보냈거나 지웠다"
LATE_ROW = "그 글은 그새 바뀌었다 — 화면을 다시 그린다"
NO_SESSION = "받을 세션이 없다 — 이 이슈에 세션이 없다"
GONE_SESSION = "받을 세션이 없다 — 마지막 회차 기록이 보관 기한을 지났다"
CLOSED = "이슈가 닫혔다"
TAKE_OUT = "「고치기」로 글 칸에 꺼내 「보내기」로 보낸다"
LATE = "예약 시각을 6시간 넘겨 지났다 — 콘솔이 그동안 꺼져 있었다"
LATE_SHUT = "예약 시각을 6시간 넘겨 지났다 — {why}"         # 닿지 않는 PC 의 세션(이슈 #20676)
LIMIT_HELD = "계정 한도로 미룸 — 계정 여유가 생기면 보낸다"
MOVED_WAIT = "다른 PC 로 옮긴 이슈다 — 다음 회차가 뜨면 보낸다"
RELAY_WAIT = "인계 중이다 — 다음 회차가 뜨면 보낸다"
FAIL_TITLE = "예약 발송 못 함 — #{iid}"
UNSURE_TITLE = "예약한 글이 들어갔는지 모름 — #{iid}"
HOLD_AHEAD = "먼저 보낸 글을 아직 넘기는 중이다"
HOLD_FAIL_TITLE = "글을 못 보냈다 — #{iid}"           # 몇 초 들고 있다가 넘긴 글(이슈 #20705) — 예약이 아니다
HOLD_UNSURE_TITLE = "글이 들어갔는지 모름 — #{iid}"
NOTIFY_KIND = "sched_fail"

Deps = collections.namedtuple("Deps", "agents agents_err agents_all registry resume lookup post sock_exists guard on_woke spawn")


def _iso(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(epoch))


def _epoch(iso):
    try:
        return time.mktime(time.strptime(str(iso), "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return None


def due_of(raw, now):
    """사람이 고른 보낼 시각(`YYYY-MM-DDTHH:MM`, 초는 있어도 된다 — 기기 시각 고르개 꼴) → `(지역 시각 글, None)` 또는
    `(None, 400 사유)`. 범위는 `now`(epoch 초)의 5분 뒤(`DUE_SLACK_SEC` 여유)부터 7일 안."""
    raw = (raw or "").strip()
    t = None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            t = time.mktime(time.strptime(raw, fmt))
            break
        except ValueError:
            continue
    if t is None:
        return None, BAD_DUE
    if t < now + DUE_MIN_SEC - DUE_SLACK_SEC:
        return None, DUE_EARLY
    if t > now + DUE_MAX_SEC:
        return None, DUE_LATE
    return _iso(t), None


def enqueue(conn, iid, cid, due, *, not_before, attempt=1):
    """예약 행 하나의 일(`chat_sched`)을 넣는다 → 일 번호. 페이로드의 `due` 는 넣은 때의 행 시각이다 — 사람이 시각을 바꾸면 옛
    일은 돌 때 그것을 보고 아무것도 안 한다(새 시각의 일이 따로 선다). 못 넣으면 `sqlite3.Error`·`work.Refused` 가 오른다."""
    return work.enqueue(conn, KIND, {"iid": int(iid), "chat_id": int(cid), "due": due, "try": int(attempt)},
                        executor_id=work.LOCAL_EXECUTOR, issue_id=int(iid), not_before=not_before)


def _new_row(conn, iid, sid, text, ok_imgs, ok_files, old, reuse, now, *, state, due="", reason="", not_before=None, once="", mid=""):
    """보내기 전 행 하나 → (코드, 응답). 상한을 보고, 첨부를 저장하고(`sessionchat._attach`), 행을 쓰고, 예약이면 일을 넣는다.
    일을 못 넣으면 행을 `failed` 로 두고 500(첨부는 다시 보내기용으로 남는다 — 끝난 뒤 보내기와 같은 처방)."""
    if tracker.pre_count(conn, iid) >= CAP:
        return 400, {"error": CAP_FULL}
    mid = mid or sessionchat.new_mid()
    try:
        row_fids = sessionchat._attach(conn, iid, mid, text, ok_imgs, ok_files, old, now, reuse=reuse, say=False)[0]
    except sessionchat._SAVE_ERRORS as e:
        return sessionchat._save_fail(e)
    cid = tracker.add_session_chat(conn, iid, sid, mid, "socket", text, row_fids, state=state, reason=reason, due=due, once=once)
    if state == "sched":
        try:
            enqueue(conn, iid, cid, due, not_before=not_before or due)
        except (sqlite3.Error, work.Refused) as e:
            tracker.set_session_chat_state(conn, cid, "failed", reason=f"{ENQUEUE_FAIL}: {e}", only_from="sched")
            return 500, {"error": f"{ENQUEUE_FAIL}: {e}", "mid": mid, "state": "failed"}
    return 200, {"ok": True, "state": state, "reason": reason, "due": due, "mode": "socket", "mid": mid, "chat_id": cid}


def keep(conn, iid, fields, files, *, agents, agents_err, convert=sessionchat.heif_to_jpeg, now=None,
         text_max=sessionchat.TEXT_MAX):
    """`POST /issues/<id>/sessionchat` 의 `when=kept|sched` → (코드, 응답). 폼: `text`·`img` 파일·`fids`(고친 글의 첨부)·`sid`
    (바람, 비어도 된다 — 있으면 이 이슈 세션이어야 한다)·`due`(`sched` 만 — 시각 글 또는 `ROOM`). 검사는 보내기(`send`)와 같은
    글 상한·파일 상한·형식이고, 이슈마다 `CAP` 행까지다. 로그는 남기지 않는다 — 보낼 때 남는다(설계 3.2 감사)."""
    now = time.time() if now is None else now
    when = sessionchat._one(fields, "when")
    if tracker.get(conn, iid) is None:
        return 404, {"error": "없는 이슈다"}
    sid, text = sessionchat._one(fields, "sid"), sessionchat._text_field(fields, "text")
    if sid:
        _mine, err = sessionchat._check_sid(conn, iid, sid, agents, agents_err)
        if err:
            return err
    try:
        reuse = sessionchat._form_fids(conn, iid, fields)
    except ValueError as e:
        return 400, {"error": str(e)}
    due, reason, nb = "", "", None
    if when == "sched":
        raw = sessionchat._one(fields, "due")
        if raw == ROOM:
            due, reason = _iso(now), LIMIT
            nb = due
        else:
            due, why = due_of(raw, now)
            if why:
                return 400, {"error": why}
            nb = due
    if len(text) > text_max:
        return 400, {"error": f"글이 {text_max:,}자를 넘는다({len(text):,}자)"}
    if not text and not files and not reuse:
        return 400, {"error": "보낼 글도 파일도 없다"}
    if len(files) + len(reuse) > issue_file.MAX_UPLOAD_FILES:
        return 400, {"error": f"파일은 한 번에 {issue_file.MAX_UPLOAD_FILES}개까지다"}
    if sum(len(f.get("data") or b"") for f in files) > issue_file.MAX_UPLOAD_BYTES:
        return 400, {"error": f"파일 합계가 {issue_file.MAX_UPLOAD_BYTES // (1024 * 1024)}MB 를 넘는다"}
    ok_imgs, ok_files, bad = sessionchat.prepare_files(files, convert=convert, now=now)
    if bad:
        return 400, {"error": "파일을 받지 못했다 — 아무것도 두지 않았다",
                     "files": [{"name": n, "reason": w} for n, w in bad]}
    return _new_row(conn, iid, sid, text, ok_imgs, ok_files, None, reuse, now, state=when, due=due, reason=reason,
                    not_before=nb)


def hold_limit(conn, iid, sid, text, ok_imgs, ok_files, old, reuse, now, *, once="", mid=""):
    """한도 중 짧게 누름(설계 3.2 끝, 시안 판단 27) — 보내지 않고 `sched`/`limit`(`due`=지금) 행으로 둔다 → (코드, 응답). 일은
    10분 뒤부터 본다(헛 이어 띄우기가 곧바로 다시 한도 글을 남기므로). `send(hold_on_limit=True)` 가 부른다."""
    due = _iso(now)
    return _new_row(conn, iid, sid, text, ok_imgs, ok_files, old, reuse, now, state="sched", due=due, reason=LIMIT,
                    not_before=_iso(now + LIMIT_RETRY_SEC), once=once, mid=mid)


# ── 받는 세션·한도·닫힘 판정 ──────────────────────────────────────────────────

def closed(issue):
    """보내지 않을 이슈인가 — 없거나 닫혔거나(`done`) 보관 중(`archived_until > 오늘`, 그날은 이미 돌아왔다)."""
    if issue is None or issue.get("state") == "done":
        return True
    return (issue.get("archived_until") or "") > tracker.today_str()


def pick_sid(conn, iid, wish, *, agents, registry):
    """받는 세션을 **지금** 고른다(설계 3.2, C3) → `(sid, "")` 또는 `("", 사유)`. 바람 `wish`(＋ 서랍에서 고른 세션)는 이 이슈 실이고
    지금 살아 있을 때만 쓴다(`talkview._alive` — 등록부, 못 읽었으면 agents). 그 밖은 작성 줄 기본 받는 세션과 같은 규칙
    (`talkview.default_sid` — 인계 새 세대 → 산 가장 새 실 → 이 이슈에만 붙은 가장 새 실 → 가장 새 실). 읽기만 한다."""
    import talkflow                # 늦은 import — talkflow·talkview 가 sessionchat 을 싣는다
    import talkview
    ths = talkflow.threads(conn, iid, agents=agents, registry=registry)
    if wish:
        t = next((t for t in reversed(ths) if t["sid"] == wish), None)
        if t is not None and talkview._alive(t, registry, agents):
            return wish, ""
    sid, lock = talkview.default_sid(conn, iid, ths, registry=registry, agents=agents)
    if not sid:
        return "", NO_SESSION
    if lock == "expired":
        return "", GONE_SESSION
    return sid, ""


def _pc_of(sid):
    """그 세션이 있는 작업자, 이 PC 의 것이거나 못 읽었으면 빈 글."""
    try:
        return sessguard.elsewhere(sid)
    except sessguard.RegistryError:
        return ""


def limit_held(conn, sid, now, *, path_for=transcript.path_sure, room_of=None):
    """받는 세션이 계정 한도로 서 있고 활성 계정에 깨우기 기준만큼 여유가 없나(설계 3.2, 갈림길 2). 마지막 assistant 줄이 한도 글
    (`transcript.limit_hit`)이고, 활성 계정 사용량을 알고(`acctroom.active`), 기준(`limitwake.threshold` — 자동 전환 기준, 꺼져 있으면
    `launch.acct_floor`)이 0 보다 크며 `limitwake.has_room` 이 거짓일 때만 참이다. 사용량을 모르거나 기준이 0 이면 거짓 — 막아 둘
    근거가 없고, 막으면 사람이 누른 보내기까지 영영 갇힌다. 발사 브레이크(`launchgate.acct_block`)는 쓰지 않는다(설계 3.2)."""
    path = path_for(sid) if sid else None
    if not path or transcript.limit_hit(transcript.tail_rows(path)) is None:
        return False
    room = room_of(now=now) if room_of else acctroom.active(now=now, pc=_pc_of(sid))
    if room is None:
        return False
    thr = limitwake.threshold(room, defaults.get(conn, "launch.acct_floor"))
    return thr > 0 and not limitwake.has_room(room, thr)


def live_deps():
    """콘솔 대기 일 고리에서 쓰는 진짜 부수효과(`Deps`) — 살아 있는 목록(`dispatch.agents`, 못 물으면 None + 까닭)·등록부(못 읽으면
    None)·전체 목록·이어 띄우기·소켓·산 세션 하나 가드(`coord.check_wake`). 깨운 뒤 agents 캐시 비우기(`on_woke`)는 없다 — 콘솔
    캐시는 8초 뒤 스스로 낡는다."""
    import coord                   # 늦은 import — coord 는 dispatch·ledger·notify 를 싣는다
    try:
        agents, err = {a["id"]: a for a in dispatch.agents()}, ""
    except Exception as e:  # noqa: BLE001 — 못 물어본 것은 None 으로(「없다」가 아니다)
        agents, err = None, str(e) or e.__class__.__name__
    try:
        registry = sessguard.registry_rows()
    except sessguard.RegistryError:
        registry = None

    def agents_all():
        try:
            return dispatch.agents_all(), ""
        except Exception as e:  # noqa: BLE001
            return None, str(e) or e.__class__.__name__
    return Deps(agents, err, agents_all, registry, dispatch.resume_claude, peersock.lookup, dispatch.post_chat,
                peersock.there, lambda conn, bg, resume: coord.check_wake(conn, bg, resume=resume), None, None)


# ── 보내기(`deliver`)와 때가 된 일(`run_sched`) ───────────────────────────────

def log_quiet(conn, iid, line):
    """글을 넘긴 자리의 기록 한 줄 — 못 남겨도 넘기기를 멈추지 않는다. 예외를 올리면 깨우지 못한 글이 `waking` 으로 남거나, 이미 들어간
    글이 실패로 적힌다(이슈 #20705)."""
    try:
        tracker.add_log(conn, iid, line)
    except Exception as e:  # noqa: BLE001
        if conn.in_transaction:
            conn.rollback()
        print(f"[chat] #{iid} 넘긴 기록을 못 남겼다 — {type(e).__name__}: {e} · {line}", file=sys.stderr, flush=True)


def deliver(conn, iid, row, sid, d, *, now, mark=True, human=False, alert=True, keep_on_fail=False, notify=None, connect=None):
    """보내기 전 행 하나를 받는 세션 `sid` 에 넘긴다 → (코드, 응답). 넘기기 전 검사 — 이 이슈 세션인가(`_check_sid`)·인계 중인데
    등록부에 없나·대상 풀기(`_resolve`: 산 세션 소켓 / 꺼진 세션 이어 띄우기)·산 세션 하나 가드 — 가 모두 지난 뒤에만 행을
    `tracker.claim_session_chat` 한 문장으로 `sent`(소켓)·`waking`(이어 띄우기)으로 바꾼다. 0행이면 그새 바뀐 것이라 409 `late`.
    받는 세션이 일하는 중이어도 지금 넣는다(설계 갈림길 1).
    - 그 세션을 깨우는 중이면(`sessionwake.running`) 보통 보내기와 같이 행을 `held` 로 잡아 깨우기 일의 줄에 세운다
      (`sessionwake.hold`, 리뷰 I1). 일이 막 내려갔으면 잡기를 되돌리고 보통 길로 간다.
    - 인계 중인데 다음 회차 소켓이 없거나 깨우기 자리가 잡혀 있으면 409 + `wait` — 일(`run_sched`)은 실패로 세지 않고 다시 본다.
      저절로 가는 글의 받는 세션이 닿지 않는 PC 에 있거나 보내는 순간에 그 길이 닫혀도 같다(`elsewhere` 에 그 PC, 이슈 #20676).
    - 소켓 실패는 `keep_on_fail` 이면 잡기를 통째로 되돌리고(`tracker.unclaim_session_chat` — 다음 시도가 있다), 아니면 `failed`.
      들어갔는지 모르면(`peersock.Unsure`) 늘 `failed` 이고 응답에 `unsure` 가 선다.
      소켓 실패가 아닌 예외도 들어갔는지 모르는 것이다(넣은 뒤 장부를 적다 났을 수 있다).
    - 이어 띄우기는 `sessionwake.start` 에 이 행 id 를 넘겨 결과를 이 행에 적는다. 일을 못 띄우면 행 `failed` 다.
    - 넘긴 뒤에는 예외를 내지 않는다(기록 줄·멈춤 풀기 실패는 적고 지나간다). 그래서 잡은 뒤의 예외는 「못 넘겼다」다(`chathold._settle`).
    부르는 길이 고르는 셋(이슈 #20705) — 예약은 공장값, 사람이 누른 「지금 보내기」(`fire_now`)는 셋을 뒤집고, 들고 있던 글
    (`chathold`)과 받아쓴 음성(`stt` 행, 이슈 #20346 — `chatstt.finish`)은 표지 없이 멈춤을 풀며 알린다: 사람이 방금 보낸 글이지만
    넘기는 때에 그 사람이 화면 앞에 없다.
    - `mark` 는 「예약 발송」 표지다(행 `via` 와 로그 꼬리). 없으면 행의 `via` 를 그대로 두고 꼬리는 `socket`·`resume`·`held` 다
      (음성은 `VOICE_TAG`).
    - `human` 이면 성공 때 넣기 전에 본 멈춤 표식을 지운다(`_human_ok`) — 예약대로 보낸 글은 사람이 건 멈춤을 풀지 않는다(리뷰 I3).
      멈춤이 걸린 턴이 아직 돌면 넣지 않고 그 턴이 끝난 뒤로 넘긴다(`_to_after`) — 넣으면 멈춤이 풀려 앞 일이 되살아난다. 잡기 바로 앞에서
      본다: 깨우기 일이 멈춤을 걸고 막 내려간 때도 이 길로 온다. 사람이 「지금 끼워 넣기」를 고른 글(`reason='now'`)은 풀고 넣는다.
    - `alert` 는 응답을 보는 사람이 없다는 뜻이다. 넘긴 뒤 깨우기 일에서 실패하면 `notify` 로 알림 한 통을 내고(리뷰 I2), 인계 중이면
      다시 누르라고 하지 않고 `wait` 다."""
    voice = row["state"] == "stt"
    mine, err = sessionchat._check_sid(conn, iid, sid, d.agents, d.agents_err)
    if err:
        return err
    who = sessionchat._who(mine[sid], sid)
    if tracker.relay_active(conn, iid):
        # 새 세션으로 넘기는 중(이슈 #20300) — 옛 세션을 깨우거나 그 소켓에 보내지 않는다. 실패로 세지 않고 다시 본다(새 세대로 간다)
        import forcerelay          # 늦은 import — forcerelay 가 sessionchat 을 싣는다
        # 사람이 누른 「지금 보내기」(`alert=False`, `fire_now`)는 그 행이 저절로 가지 않으니 다시 누르라고 답한다
        # 화면은 `code: relay` 를 붉은 알림 줄로 남긴다(`web/talksched.js` — 저절로 사라지면 다시 누를 때를 놓친다)
        return 409, ({"error": forcerelay.MARK_WAIT, "wait": True} if alert else {"error": forcerelay.MARK_RETRY, "code": "relay"})

    via = VIA if mark else row["via"] or ""

    def ok(obj, seen):
        try:
            code, obj = sessionchat._human_ok(conn, sid, obj, seen) if human else (200, obj)
            if obj.get("stop_note"):            # 저절로 간 글이면 응답을 볼 화면이 없다 — 이슈 기록이 말한다
                log_quiet(conn, iid, sessionchat.stuck_line(sid, obj["stop_note"]))
            return code, obj
        except Exception as e:  # noqa: BLE001 — 글은 이미 넘겼다
            if conn.in_transaction:
                conn.rollback()
            print(f"[chat] {sid[:8]} 멈춤 풀림 실패 — {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            return 200, obj

    def tail(mode):
        if voice:
            return f"{row['mid']}, {sessionchat.VOICE_TAG}"
        return f"{row['mid']}, {sessionchat.WHEN_TAG['sched'] if mark else mode}"

    def tell():
        if alert and notify is not None:
            cur = tracker.session_chat_row(conn, iid, row["id"]) or {}
            if cur.get("state") == "failed":
                notify(iid, cur, cur.get("reason") or "")

    def far(x):
        # 닿지 않는 PC 의 세션이면(이슈 #20676) 저절로 가는 글은 실패로 세지 않고 다시 본다. 배포 뒤 몇 초의 닫힌 길도 같다
        return (x[0], {**x[1], "wait": True}) if alert and x[1].get("elsewhere") else x

    def barred(why):
        # 가드의 까닭이 기다리면 풀리는 PC 의 것이면(옛 회차의 끊긴 PC, 안 끝난 띄우기) 그것도 기다린다
        far = alert and sessguard.waits(why)
        return 409, {"error": why, **({"wait": True, "far": why} if far else {})}     # `far` 는 기다림의 끝이 댈 까닭
    if sessionwake.running(sid):
        # 받아 두기 — 이 세션의 깨우기 일이 돈다. 넘길 때는 산 세션 소켓이라 가드는 깨우기가 아니다(resume=False)
        if d.guard is not None:
            why = d.guard(conn, who, False)
            if why:
                return barred(why)
        _fids, _saved, n_img, n_file, body = sessionchat._attach(conn, iid, row["mid"], row["text"] or "", [], [],
                                                                sessionchat._fid_list(row["fids"]), now, row=row)
        if tracker.claim_session_chat(conn, row["id"], state="held", mode="socket", sid=sid, via=via,
                                      only_from=row["state"], only_due=row["due"]) != 1:
            return 409, {"error": LATE_ROW, "late": True}
        if sessionwake.hold(sid, row["id"], body, alert=alert and not voice):     # 음성은 `chatstt.notify_if_failed` 가 행을 보고 알린다
            log_quiet(conn, iid, sessionchat._log_line(who, row["text"] or "", n_img, n_file, tail("held")))
            got = {"ok": True, "state": "held", "mid": row["mid"], "chat_id": row["id"]}
            # 아직 안 들어간 글이 그 턴에 걸린 멈춤을 풀면 앞 글의 일이 되살아난다(이슈 #20705) — 그 줄은 깨우기 일이 끝난 뒤로 돌린다
            stands, seen = sessionchat.stop_look(sid, d.lookup)
            return (200, got) if stands and row["reason"] != "now" else ok(got, seen)
        tracker.unclaim_session_chat(conn, row["id"], row, only_from="held")     # 일이 막 내려갔다 — 보통 길로
    try:
        gone = sessionchat.moved_away(conn, iid, sid)
    except peersock.RegistryError as e:
        return far(sessionchat._asked_fail(e))
    if gone:                                    # 다른 PC 로 옮겨 간 세션이다(이슈 #20676) — 받을 세션은 다음 차례가 새로 고른다(`pick_sid`)
        if why := sessionchat.raise_moved(conn, iid, row["mid"]):
            return 502, {"error": why}
        return 409, {"error": MOVED_WAIT, "wait": True}
    if (sessionchat._relay_target(conn, iid, sid, agents=d.agents, registry=lambda: d.registry or []) is not None
            or sessionchat._is_relay_new(conn, iid, mine[sid])):
        try:
            up = d.lookup(sid)
        except peersock.RegistryError as e:
            return far(sessionchat._asked_fail(e))
        if up is None:
            return 409, {"error": RELAY_WAIT, "wait": True}
    if sessionchat.waking(sid):
        # 깨우기 자리가 잡혀 있고 아직 안 떴다 — 끝난 세션 목록(`agents --all`)을 묻기 전에 답한다. 1초마다 다시 보는 길이 있다
        try:
            up = d.lookup(sid)
        except peersock.RegistryError as e:
            return far(sessionchat._asked_fail(e))
        if up is None:
            return 409, {"error": sessionchat.WAKING_BUSY, "wait": True}
    mode, x = sessionchat._resolve(sid, d.lookup, d.sock_exists, d.agents_all)
    if mode is None:
        return far(x)
    if d.guard is not None:
        why = d.guard(conn, who, mode == "resume")
        if why:
            return barred(why)
    if mode == "resume" and not sessionchat._claim_wake(sid):
        return 409, {"error": sessionchat.WAKING_BUSY, "wait": True}
    started = False
    try:
        text = row["text"] or ""
        _fids, _saved, n_img, n_file, body = sessionchat._attach(conn, iid, row["mid"], text, [], [],
                                                                sessionchat._fid_list(row["fids"]), now, row=row)
        if mode == "socket":
            issue_file.place_ahead(x, body)     # 행을 「보냄」으로 잡기 전에 — 올리는 동안 콘솔이 죽어도 행이 그대로다
        stands, seen = sessionchat.stop_look(sid, d.lookup)
        if human and stands and row["reason"] != "now":
            return _to_after(conn, iid, row, sid, body, sessionchat._log_line(who, text, n_img, n_file,
                                                                                    f"{row['mid']}, {sessionchat.WHEN_TAG['after']}"))
        to = "sent" if mode == "socket" else "waking"
        if tracker.claim_session_chat(conn, row["id"], state=to, mode=mode, sid=sid, via=via,
                                      only_from=row["state"], only_due=row["due"]) != 1:
            return 409, {"error": LATE_ROW, "late": True}
        line = sessionchat._log_line(who, text, n_img, n_file, tail(mode))
        if mode == "socket":
            try:
                d.post(x, body)
            except Exception as e:  # noqa: BLE001
                if not isinstance(e, peersock.PeerError):
                    traceback.print_exc()
                    e = peersock.Unsure(f"{type(e).__name__}: {e}")
                why, unsure = sessionchat.post_why(e), sessionchat.unsure_mark(e)
                if alert and sessionchat.put_off(e):
                    tracker.unclaim_session_chat(conn, row["id"], row, only_from="sent")
                    return 409, {"error": why, "wait": True, "elsewhere": peersock.split(x)[0]}
                if keep_on_fail and not unsure:
                    tracker.unclaim_session_chat(conn, row["id"], row, only_from="sent")
                else:
                    tracker.set_session_chat_state(conn, row["id"], "failed", reason=why, only_from="sent")
                return 502, {"error": why, "mid": row["mid"], "state": row["state"] if keep_on_fail and not unsure else "failed",
                             **unsure}
            log_quiet(conn, iid, line)
            return ok({"ok": True, "state": "sent", "mode": "socket", "mid": row["mid"], "chat_id": row["id"]}, seen)
        on_done = d.on_woke
        if alert and notify is not None:
            def on_done(woke=d.on_woke):
                # 이어 띄우기의 끝은 깨우기 일 스레드에서 온다 — 제 연결로 행을 다시 읽어 실패면 알림 한 통(리뷰 I2)
                if woke:
                    woke()
                db = (connect or tracker.connect)()
                try:
                    cur = tracker.session_chat_row(db, iid, row["id"]) or {}
                finally:
                    db.close()
                if cur.get("state") == "failed" and cur.get("via") == via:
                    notify(iid, cur, cur.get("reason") or "")
        job = {"iid": int(iid), "sid": sid, "chat_id": row["id"], "mid": row["mid"], "body": body, "cwd": x,
               "path": transcript.path_sure(sid) or "", "on_done": on_done, "resume": d.resume, "lookup": d.lookup,
               "post": d.post}
        try:
            sessionwake.start(job, spawn=d.spawn)
        except BaseException:
            tracker.set_session_chat_state(conn, row["id"], "failed", reason=sessionchat.WAKE_START_FAIL,
                                           only_from="waking")
            tell()
            raise
        started = True
        log_quiet(conn, iid, line)
        return ok({"ok": True, "state": "waking", "mode": "resume", "mid": row["mid"], "chat_id": row["id"]}, seen)
    finally:
        if mode == "resume" and not started:
            sessionchat._release_wake(sid, False)


def _notify_fail(iid, row, why, *, held=False):
    """예약 발송 실패 폰 알림 한 통(시안 판단 15) — 누르면 그 글로. 알림 실패가 일을 막지 않는다. `held` 는 예약이 아니라 몇 초 들고
    있던 글(이슈 #20705)이라 제목과 요지에 「예약」이 없다."""
    import config                  # 늦은 import — 알림 자리에서만
    import notify
    head = " ".join((row.get("text") or "").split())[:40]
    unsure = why.startswith(sessionchat.UNSURE_FAIL)
    title = (HOLD_UNSURE_TITLE if unsure else HOLD_FAIL_TITLE) if held else UNSURE_TITLE if unsure else FAIL_TITLE
    try:
        notify.emit(NOTIFY_KIND, title.format(iid=int(iid)), body=f"{why} · 「{head}」", issue_id=int(iid),
                    url=f"{config.OPS_SVC_BASE}/issues/{int(iid)}/talk#m-{row.get('mid') or ''}",
                    about="", gist=why if unsure else f"{'' if held else '예약한 '}글을 못 보냈다 — {why}")
    except Exception as e:  # noqa: BLE001
        print(f"[chat_sched] #{iid} 실패 알림을 못 냈다 — {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def notify_if_sched_failed(conn, chat_id, *, alert=False):
    """행이 `failed` 이고 예약대로 보낸 글(`via='sched'`)이면 실패 알림 한 통 — 깨우기 일 줄에 섰다 실패한 글(`sessionwake`)용. `alert` 는
    들고 있다가 넘긴 글(이슈 #20705)이다 — 표지가 없어 줄에 세운 쪽이 알려 준다."""
    got = conn.execute("SELECT issue_id, text, mid, state, via, reason FROM issue_session_chat WHERE id=?",
                       (int(chat_id),)).fetchone()     # 연결의 row_factory 는 건드리지 않는다 — 깨우기 일의 연결이다
    if not got:
        return
    row = dict(zip(("issue_id", "text", "mid", "state", "via", "reason"), tuple(got)))
    if row["state"] == "failed" and (row["via"] == VIA or alert):
        _notify_fail(row["issue_id"], row, row["reason"] or "", held=row["via"] != VIA)


def _done(why, **extra):
    return (False, why), "done", {"reason": why, **extra}


def _chat_wait(conn, iid, sid, d, now):
    """멈춘 **대화**(이슈 #20544)에 「계정 여유가 생기면」으로 보낸 글을 더 기다리게 할 초, 아니면 0(`plainchat.room_wait`). 이슈는 받는
    세션이 한도로 서 있을 때만 기다리지만(`limit_held`), 대화는 답을 마치고 멈췄어도 깨우는 데 드는 여유를 기다린다(시안 판단 38)."""
    import plainchat               # 늦은 import — plainchat 이 sessionchat 을 싣는다
    import talkview
    bg = next((s["bg_id"] or "" for s in tracker.sessions_for(conn, iid) if s["claude_sid"] == sid), "")
    return plainchat.room_wait(conn, iid, talkview._alive({"sid": sid, "bg": bg}, d.registry, d.agents), now)


def _any_far():
    """다른 PC 가 있나 — 못 읽은 것도 있는 쪽이다(까닭을 물어볼 값어치가 있다)."""
    try:
        return sessguard.has_far()
    except sessguard.RegistryError:
        return True


def run_sched(p, *, connect=None, deps=None, limit=None, notify_fail=None, now=None):
    """`chat_sched` 일 하나 → `(값, 끝 상태, 결과)`(`work.register` 꼴). 페이로드 `{iid, chat_id, due, try}`.
    - 행이 `sched` 가 아니거나(보냈다·지웠다·임시저장으로 돌렸다) `due` 가 페이로드와 다르면(시각을 바꿨다 — 새 일이 맡는다) `done`.
    - 이슈가 닫혔거나 보관 중이면 `failed`(`CLOSED`). 한도로 미룬 행이 아닌데 예약 시각을 6시간 넘겨 지났으면 `failed`(`LATE`, 받는 세션이
      닿지 않는 PC 에 있거나 가드가 다른 PC 때문에 기다리게 했으면 그 까닭 — 기다리는 동안 행의 `reason` 이 든다).
    - 받는 세션을 지금 고른다(`pick_sid`). 없으면 `failed`.
    - 받는 세션이 계정 한도로 서 있고 여유가 없으면(`limit_held`) 행 사유를 `limit` 로 두고 `held`(10분 뒤 같은 일).
    - 「계정 여유가 생기면」으로 보낸 글의 받는 쪽이 멈춘 대화면 계정 여유가 돌아올 때까지 `held`(`_chat_wait`).
    - 그 밖은 `deliver`. 깨우는 중인 세션이면 그 일 줄에 `held` 로 선다. 인계 중(다음 회차 소켓 없음)·깨우기 자리 잡힘이면 실패로
      세지 않고 `held`(1분 뒤 같은 일 — 6시간을 넘기면 `LATE`). 닿지 않는 PC 의 세션과 가드의 PC 까닭도 같다(이슈 #20676). 한도로 미룬 행은 그 상한이 없으므로
      이때 지금 시각의 보통 예약으로 바꾼다. 첫 시도(`try`=1)가 실패하면 행은 `sched` 그대로 두고 1분 뒤 `try`=2
      일을 넣는다(못 넣으면 `failed`). 둘째도 실패하면 `failed`. 이어 띄우기의 실패는 깨우기 일이 끝날 때 알린다(`deliver`).
    `failed` 로 끝난 행마다 알림 한 통(`notify_fail`). 행이 `failed` 여도 일의 끝 상태는 `done` 이다(일은 할 일을 했다 —
    `run_after` 와 같다). 여러 번 돌아도 한 번만 보낸다 — 그래서 콘솔 재기동 뒤 다시 넣어도 된다(`work._requeue_stale_stops`)."""
    connect = connect or tracker.connect
    limit = limit or limit_held
    notify_fail = notify_fail or _notify_fail
    now = time.time() if now is None else now
    cid, iid, attempt = int(p["chat_id"]), int(p["iid"]), int(p.get("try") or 1)
    try:
        db = connect()
    except Exception as e:  # noqa: BLE001 — 못 열면 다음 고리가 다시 본다
        return (False, f"DB 를 못 열었다 — {e}"), "held", {"retry_sec": RETRY_SEC}
    try:
        row = tracker.session_chat_row(db, iid, cid)
        if row is None or row["state"] != "sched":
            return _done("보낼 예약 글이 아니다 — 보냈거나 지웠거나 임시저장으로 돌렸다")
        if row["due"] != p.get("due"):
            return _done("예약 시각이 바뀌었다 — 새 일이 맡는다")

        def fail(why, sid=None):
            if tracker.set_session_chat_state(db, cid, "failed", reason=why, only_from="sched", via=VIA, sid=sid) == 1:
                notify_fail(iid, row, why)
            return _done(why, failed=True)
        if closed(tracker.get(db, iid)):
            return fail(CLOSED)
        due_t = _epoch(row["due"])
        late = row["reason"] != LIMIT and due_t is not None and now - due_t > LATE_MAX_SEC
        waited = row["reason"] if sessguard.is_far_why(row["reason"]) else ""      # 앞 차례가 기다린 가드의 까닭
        if late and not waited and not _any_far():
            return fail(LATE)
        d = deps if deps is not None else live_deps()
        sid, why = pick_sid(db, iid, row["sid"], agents=d.agents, registry=d.registry)
        if late:
            shut = sid and sessionchat.shut_why(sid) or waited
            return fail(LATE_SHUT.format(why=shut) if shut else LATE)
        if not sid:
            return fail(why)
        if limit(db, sid, now):
            if row["reason"] != LIMIT:
                tracker.set_session_chat_pre(db, cid, iid, state="sched", due=row["due"], reason=LIMIT,
                                             only_from="sched", only_due=row["due"])
            return (False, LIMIT_HELD), "held", {"retry_sec": LIMIT_RETRY_SEC, "reason": LIMIT_HELD}
        if row["reason"] == LIMIT and (sec := _chat_wait(db, iid, sid, d, now)):
            return (False, LIMIT_HELD), "held", {"retry_sec": sec, "reason": LIMIT_HELD}
        # 먼저 보내 들고 있는 글(이슈 #20705)을 먼저 넘긴다 — 예약 행은 번호가 앞서도 나가는 때가 지금이다. 아직 못 넘기면 이 글도 기다린다
        import chathold            # 늦은 import — chathold 가 이 모듈을 싣는다
        if chathold.clear(db, iid, sid, deps=d, now=now, connect=connect)[1]:
            return (False, HOLD_AHEAD), "held", {"retry_sec": chathold.AGAIN_SEC, "reason": HOLD_AHEAD}
        code, obj = deliver(db, iid, row, sid, d, now=now, keep_on_fail=attempt < 2, notify=notify_fail,
                            connect=connect)
        if code == 200:
            return (True, "보냈다"), "done", {"state": obj["state"], "sid": sid}
        if obj.get("late"):
            return _done(LATE_ROW)
        why = str(obj.get("error") or f"HTTP {code}")
        far = obj.get("far", "")
        if (far or obj.get("elsewhere")) and row["reason"] == LIMIT:      # 여유는 있는데 PC 때문에 못 간다 — 상한이 있는 보통 예약으로 바꾼다
            due = _iso(now)
            try:                                    # 일을 먼저 넣는다(`chatstt.finish` 와 같다)
                enqueue(db, iid, cid, due, not_before=_iso(now + RETRY_SEC))
            except (sqlite3.Error, work.Refused) as e:
                return fail(f"{ENQUEUE_FAIL}: {e} — {why}")
            tracker.set_session_chat_pre(db, cid, iid, state="sched", due=due, reason=far, only_from="sched", only_due=row["due"])
            return _done(why, retry=True)
        if obj.get("wait"):                         # 인계 중·깨우기 자리 잡힘·닫힌 길 — 실패가 아니다, 셈 없이 다시 본다(리뷰 I1)
            if row["reason"] != LIMIT and (row["reason"] or "") != far:     # 6시간 끝의 글이 댄다. 다른 기다림이면 지난 까닭은 지운다
                tracker.set_session_chat_pre(db, cid, iid, state="sched", due=row["due"], reason=far, only_from="sched", only_due=row["due"])
            return (False, why), "held", {"retry_sec": RETRY_SEC, "reason": why}
        if attempt < 2 and not obj.get("unsure"):   # 들어갔을 수 있는 글은 저절로 다시 보내지 않는다
            try:
                enqueue(db, iid, cid, row["due"], not_before=_iso(now + RETRY_SEC), attempt=2)
            except (sqlite3.Error, work.Refused) as e:     # 다시 볼 일이 없으면 행을 sched 로 버려 두지 않는다(리뷰 M1)
                return fail(f"{ENQUEUE_FAIL}: {e} — {why}")
            return _done(why, retry=True)
        cur = tracker.session_chat_row(db, iid, cid) or {}
        if cur.get("state") == "failed":            # 소켓 실패 — `deliver` 가 이미 적었다
            notify_fail(iid, cur, why)
            return _done(why, failed=True)
        return fail(why, sid=sid)
    finally:
        db.close()


work.register(KIND, lambda p: run_sched(p))


# ── 조작(`POST /issues/<id>/sessionchat/keep/<동작>`) ─────────────────────────
# 라우트와 토큰 검사는 패널 조작과 같다(`console._post_sessionchat_op` → `sessionacts.act`). 「지우기」 10초 되돌리기는 화면이 요청을
# 10초 뒤에 보내는 것이라(`esqSwipe.defer` 꼴) 서버는 바로 지운다.

OPS = ("keep/when", "keep/send", "keep/delete", "keep/take")


def _drop_unshared(conn, iid, row):
    """지운 행 `row` 의 첨부 가운데 그 행이 스스로 저장한 것만 거둔다 — 남기면 흐름에 「첨부」 줄로 선다(`talkflow.build`). 스스로
    저장한 것은 이 이슈의 다른 글 행이 안 가리키고 첨부 시각이 행 시각보다 `OWN_SLACK_SEC` 넘게 앞서지 않은 것이다(리뷰 M3) — 행을
    쓰기 전에 같은 요청에서 저장하므로 그 사이만큼 앞선다. 그보다 먼저 있던 첨부(이슈 첨부 카드에 올린 것, 고치기로 돌아온 옛 첨부)
    는 남긴다 — 남이 가진 첨부를 지우는 것보다 「첨부」 줄 하나가 남는 편이 낫다. 예약대로 보내다 못 간 행은 보낼 때 행 시각이
    바뀌어 아무것도 거두지 않는다(같은 까닭으로 안전한 쪽)."""
    used = {f for r in conn.execute("SELECT fids FROM issue_session_chat WHERE issue_id=? AND fids<>''", (int(iid),))
            for f in sessionchat._fid_list(r[0])}
    born = _epoch(row["created"])
    made = {int(f["id"]): _epoch(f.get("created")) for f in tracker.files_for(conn, iid)}
    own = [f for f in sessionchat._fid_list(row["fids"])
           if f not in used and born is not None and made.get(f) is not None and made[f] >= born - OWN_SLACK_SEC]
    sessionchat._drop(conn, iid, own)


def _when(conn, iid, row, raw, now):
    """때 바꾸기 — 빈 값은 임시저장, `ROOM` 은 「계정 여유가 생기면」, 그 밖은 예약 시각."""
    if not raw:
        state, due, reason, nb = "kept", "", "", None
    elif raw == ROOM:
        state, due, reason = "sched", _iso(now), LIMIT
        nb = due
    else:
        due, why = due_of(raw, now)
        if why:
            return 400, {"error": why}
        state, reason, nb = "sched", "", due
    if tracker.set_session_chat_pre(conn, row["id"], iid, state=state, due=due, reason=reason,
                                    only_from=row["state"], only_due=row["due"]) != 1:
        return 409, {"error": LATE_ROW, "late": True}
    if nb is not None:
        try:
            enqueue(conn, iid, row["id"], due, not_before=nb)
        except (sqlite3.Error, work.Refused) as e:
            tracker.set_session_chat_pre(conn, row["id"], iid, state="kept", due="", reason="", only_from="sched",
                                         only_due=due)
            return 500, {"error": f"{ENQUEUE_FAIL} — 임시저장으로 두었다: {e}"}
    return 200, {"ok": True, "state": state, "due": due, "reason": reason, "chat_id": row["id"]}


def _to_after(conn, iid, row, sid, body, line):
    """멈춤이 걸린 턴이 아직 도는데 넘기려던 글(`deliver`) — 보통 보내기처럼 그 턴이 끝난 뒤로 넘기고 1초마다 본다(이슈 #20705) →
    (코드, 응답)."""
    import chathold                # 늦은 import — chathold 가 이 모듈을 싣는다
    if tracker.claim_session_chat(conn, row["id"], state="after", mode="socket", sid=sid, via=row["via"] or "",
                                  only_from=row["state"], only_due=row["due"]) != 1:
        return 409, {"error": LATE_ROW, "late": True}
    try:
        sessionchat.enqueue_after(conn, {**row, "sid": sid}, body=body)
    except (sqlite3.Error, work.Refused) as e:
        tracker.unclaim_session_chat(conn, row["id"], row, only_from="after")
        return 500, {"error": f"{sessionchat.AFTER_ENQUEUE_FAIL}: {e}"}
    log_quiet(conn, iid, line)
    chathold.watch(row["id"])
    return 200, {"ok": True, "state": "after", "mode": "socket", "mid": row["mid"], "chat_id": row["id"]}


def fire_now(conn, iid, row, d, *, now, limit=limit_held):
    """보내기 전 말풍선의 「지금 보내기」(시안 판단 6·35) → (코드, 응답). 닫힌·보관 이슈는 409(행은 그대로). 받는 세션은 지금
    고르고(`pick_sid`), 계정 한도로 막히면 `sched`/`limit`(`due`=지금)로 두고 10분 뒤 일을 넣는다(시안 판단 27). 그 밖은 `deliver`
    (사람이 지금 보낸 글이라 「예약 발송」 표지가 없다). 실패는 다시 시도하지 않는다 — 사람이 응답을 본다."""
    if closed(tracker.get(conn, iid)):
        return 409, {"error": f"{CLOSED} — {TAKE_OUT}"}
    sid, why = pick_sid(conn, iid, row["sid"], agents=d.agents, registry=d.registry)
    if not sid:
        return 409, {"error": why}
    if limit(conn, sid, now):
        away = sessguard.elsewhere_answer(sid)
        if away:
            return away
        due = _iso(now)
        if tracker.set_session_chat_pre(conn, row["id"], iid, state="sched", due=due, reason=LIMIT,
                                        only_from=row["state"], only_due=row["due"]) != 1:
            return 409, {"error": LATE_ROW, "late": True}
        try:
            enqueue(conn, iid, row["id"], due, not_before=_iso(now + LIMIT_RETRY_SEC))
        except (sqlite3.Error, work.Refused) as e:         # 일 없는 sched 로 두지 않는다 — 처음 상태로(리뷰 M1)
            tracker.set_session_chat_pre(conn, row["id"], iid, state=row["state"], due=row["due"], reason=row["reason"],
                                         only_from="sched", only_due=due)
            return 500, {"error": f"{ENQUEUE_FAIL}: {e}"}
        return 200, {"ok": True, "state": "sched", "reason": LIMIT, "due": due, "chat_id": row["id"]}
    import chathold                # 늦은 import — chathold 가 이 모듈을 싣는다
    chathold.flush(conn, iid, deps=d, now=now)     # 먼저 보내 들고 있는 글(이슈 #20705)이 이 글보다 먼저 간다
    code, obj = deliver(conn, iid, row, sid, d, now=now, mark=False, human=True, alert=False)
    if code == 409 and not obj.get("late"):
        # 이어 띄울 수 없는 세션이다(이슈 #20808) — 새 회차는 「보내기」만 띄운다. 까닭과 다음에 누를 것을 말한다
        import newround
        nd = newround.of_send(conn, iid, sid, agents=d.agents, registry=lambda: d.registry if d.registry is not None else sessguard.registry_rows())
        if nd is not None:
            return 409, {"error": f"{nd.why} — " + (nd.shut or TAKE_OUT)}
    return code, obj


def act(conn, iid, op, fields, *, agents, agents_err, agents_all, registry, resume, lookup=peersock.lookup,
        post=dispatch.post_chat, guard=None, on_woke=None, now=None, limit=None):
    """보내기 전 행 조작 한 번 → (코드, 응답). `fields` 는 urlencoded 폼(`id` — 행 번호, `keep/when` 은 `due`). 받는 세션 검사는
    없다(행이 이슈에 묶인다). 지우기·고치기는 예약대로 못 보낸 행(`failed`·`via='sched'`)에도 된다. 상태 전이는 모두 조건 한 문장
    이라 일·다른 기기와 겨뤄 늦은 쪽은 409 `late` 다."""
    now = time.time() if now is None else now
    raw = sessionchat._one(fields, "id")
    if not (raw.isascii() and raw.isdecimal()):
        return 400, {"error": "글 번호 꼴이 아니다"}
    row = tracker.session_chat_row(conn, iid, int(raw))
    if row is None:
        return 409, {"error": NO_ROW, "gone": True}
    loose = row["state"] in PRE or (row["state"] == "failed" and row["via"] == VIA)
    if op in ("keep/delete", "keep/take"):
        import chatstt             # 늦은 import — chatstt 가 이 모듈을 싣는다
        if not loose or chatstt.bury(row, lambda: tracker.delete_pre_chat(conn, iid, row["id"]), now) != 1:
            return 409, {"error": LATE_ROW, "late": row["state"]}
        fids = sessionchat._fid_list(row["fids"])
        if row["voice_dur"]:
            voicefile.remove(iid, row["id"])       # 소리를 가리킬 행이 없어졌다(이슈 #20346)
        import sentact             # 늦은 import — 이 글이 대신하던 앞 글(이슈 #20705)을 되돌린다
        sentact.unswap(conn, row)
        if op == "keep/delete":
            _drop_unshared(conn, iid, row)
            return 200, {"ok": True, "deleted": row["id"]}
        info = sessionchat.chat_files(conn, iid, [row])
        return 200, {"ok": True, "text": row["text"] or "", "sid": row["sid"] or "",
                     "files": [{"id": f, "name": info[f][0], "img": bool(info[f][1])} for f in fids if f in info]}
    if row["state"] not in PRE:
        return 409, {"error": LATE_ROW, "late": row["state"]}
    if op == "keep/when":
        return _when(conn, iid, row, sessionchat._one(fields, "due"), now)
    d = Deps(agents, agents_err, agents_all, registry, resume, lookup, post, peersock.there, guard, on_woke, None)
    return fire_now(conn, iid, row, d, now=now, limit=limit or limit_held)
