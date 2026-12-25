"""sessionacts — 이슈 화면 세션 대화 패널의 조작 몸통(이슈 #2112 판 2, 설계 5.6·5.7·5.8·5.13).

라우트(`POST /issues/<id>/sessionchat/<op>`)가 부르는 `act` 하나가 여덟 조작을 가른다 — 멈춤·멈춤 취소·끄기(`sessionctl`),
카드 답(`permask.answer_card`, 마감 지났으면 새 글), 끄고 답 보내기, 다시 보내기, 거두기, 모델 바꾸기(`model`, 이슈 #20061).
보낸 글 하나의 취소·멈춤·다시 쓰기(`mine/…`, 이슈 #20705)는 `sentact.act` 에 넘긴다.
글을 넣는 갈래는 모두 `sessionchat.send` 를 지나 산 세션 하나 가드(`guard`, #841)·깨우기 자리·멈춤 풀림 1 을 그대로 받는다.
보내기 전 글 조작(`keep/…`, 이슈 #20289)은 `chatsched.act`, 음성 메시지 조작(`voice/…`, 이슈 #20346)은 `chatstt.act` 에 넘긴다.

- 모델 바꾸기(`model`)는 누른 때의 등록부 상태로 다시 가른다 — 일하는 중이면 「끊고 지금」(`cut`: 가드 → 끄기 → 꺼짐 확인 →
  저장 옵션 두 칸 고치기 → 「이어서 한다」 글을 보통 보내기 길로), 쉬는 중이면 끄고 옵션만 고쳐 꺼 둔다, 꺼진 세션은 옵션만
  고친다(`swap`). 나를 기다리는 세션·깨우는 중·끄는 중·저장 옵션이 없는(터미널에서 연) 세션은 아무것도 바꾸지 않고 거절한다.
  옵션을 CLI 인자로 주는 이어 띄우기는 새 id 사본을 띄우고, 글 없는 이어 띄우기는 빈 새 세션을 띄운다 — 그래서 옵션 파일을
  고치고 글 하나로 깨운다(`claude_run.set_respawn_opts`).

- 카드 답 꼴(설계 5.6-4)은 서버가 짓는다(`card_answers`, 계획 P7) — 화면은 고른 라벨·차례·「다른 답」 글만 보낸다.
- 카드 행 찾기는 한 규칙 `permask.card_of`(F8) — 붙박이 그리기도 같은 것을 쓴다.
- 등록부를 못 읽었으면(`registry` None) 멈춤·끄기는 판정하지 않는다(F7, `sessionctl` 이 502). 끄고 답 보내기의 사라짐 확인은
  부를 수 있는 등록부(`sessguard.registry_rows`)를 0.5초마다 다시 읽는다.
- 이 모듈은 GET 에서 부르지 않는다. 오류 꼴은 `sessionchat` 보내기와 같은
  `(코드, {"error": 글})` 이다(R2).
"""
import datetime
import json
import sys

import chathold
import chatsched
import chatstt
import claude_run
import dispatch
import driver
import peersock
import permask
import sentact
import sessguard
import sessionchat
import sessionctl
import sessionwake
import talkacts
import tracker
import transcript

OPS = ("stop", "stop/cancel", "kill", "card", "kill-answer", "resend", "withdraw", "model")
NO_OP = "없는 조작이다"
NOHOOK = "이 세션은 관제소 답을 바로 못 받는다 — 「끄고 답 보내기」를 쓴다"
NO_CARD = "답할 질문 카드가 없다 — 세션이 이미 카드를 넘겼다"
CARD_MISSING = "그 카드 요청을 못 찾았다 — 화면을 다시 그려 본다"
BAD_PICKS = "답 꼴이 맞지 않는다"
NOT_GONE = "못 보냈다 — 세션이 아직 꺼지지 않았다"
MODEL_NOT_GONE = "세션을 끄라고 했으나 아직 남아 있다 — 모델은 그대로다. 잠시 뒤 다시 눌러라"
NO_CHAT = "그 글을 못 찾았다"
NO_WITHDRAW_TEMP = f"{sessionchat.TEMP_NAME}에게 준 글은 거두지 못한다"
ONLY_LOST = "전달 안 됨인 글만 다시 보낸다"
NONE_TEXT = "(하나도 안 고름)"
# 모델 바꾸기(이슈 #20061)
TERMINAL = "이 세션은 터미널에서 연 것이라 여기서 모델을 바꾸지 못한다"
FLAGS_FAIL = "세션 저장 옵션을 못 고쳤다 — 모델은 그대로다"                    # 끄지 않았을 때만(이미 꺼진 세션)
FLAGS_UNSURE = "모델을 고쳤는지 모른다 — 그 PC 의 답을 못 들었다. 다시 고르면 된다"
FLAGS_UNSURE_KILLED = "세션은 꺼졌고 모델을 고쳤는지 모른다 — 그 PC 의 답을 못 들었다. 다시 고르면 된다"
FLAGS_FAIL_KILLED = "세션은 꺼졌고 모델은 못 바꿨다 — 다음에 보내는 글이 전 모델로 깨운다."   # 끈 뒤 — 「그대로」가 아니다
NO_SWAP = "이 구동기는 뜬 세션의 모델을 못 바꾼다"
KILLING = "세션을 끄는 중이다 — 끝난 뒤 다시 누른다"
BAD_HOW = "바꾸는 때 값이 아니다"
CONT_TEXT = "모델을 {label} 바꾸느라 하던 일이 끊겼다. 이어서 한다."
HOWS = ("cut", "swap")


# ── 카드 답 꼴(설계 5.6-4·5) ──────────────────────────────────────────────────

def _labels(q):
    return [o.get("label") for o in (q.get("options") or []) if isinstance(o, dict) and isinstance(o.get("label"), str)]


def card_answers(questions, picks):
    """고른 것 → CLI 꼴 답 dict `{물음 글: 답}`(늘 dict). `picks = {"<qi>": {"labels": [...], "other": str, "none": bool}}`.
    하나 고름은 원래 라벨 하나 또는 「다른 답」 글 하나, 여러 개 고름은 고른 차례대로 「, 」로 잇고 「다른 답」 글을 끝에,
    「하나도 안 고름」(여러 개 고름만)은 `""`. 물음마다 답이 없거나, 보기에 없는(또는 겹친) 라벨이거나, 「다른 답」 글이
    비었거나, 하나 고름에 둘 이상이거나, 「하나도 안 고름」과 고름이 함께면 `ValueError`. 「다른 답」을 안 골랐으면 `other`
    키를 싣지 않는다(빈 글은 「빈 다른 답」이다)."""
    if not isinstance(questions, list) or not questions:
        raise ValueError("물음이 없다")
    if not isinstance(picks, dict):
        raise ValueError("고른 것이 객체가 아니다")
    out = {}
    for i, q in enumerate(questions):
        if not isinstance(q, dict) or not isinstance(q.get("question"), str):
            raise ValueError(f"물음 {i} 꼴이 아니다")
        p = picks.get(str(i))
        if not isinstance(p, dict):
            raise ValueError(f"물음 {i} 에 답이 없다")
        labels = p.get("labels") or []
        if not isinstance(labels, list) or not all(isinstance(x, str) for x in labels):
            raise ValueError(f"물음 {i} 의 라벨 꼴이 아니다")
        known = _labels(q)
        if any(x not in known for x in labels) or len(set(labels)) != len(labels):
            raise ValueError(f"물음 {i} 에 보기에 없거나 겹친 라벨이 있다")
        other = p.get("other")
        if other is not None:
            if not isinstance(other, str) or not other.strip():
                raise ValueError(f"물음 {i} 의 「다른 답」 글이 비었다")
            other = other.strip()
        none = p.get("none") is True
        picked = labels + ([other] if other is not None else [])
        if q.get("multiSelect") is True:
            if none and picked:
                raise ValueError(f"물음 {i} 에 「하나도 안 고름」과 고른 것이 함께 있다")
            if not none and not picked:
                raise ValueError(f"물음 {i} 에 답이 없다")
            out[q["question"]] = ", ".join(picked)
        else:
            if none or len(picked) != 1:
                raise ValueError(f"물음 {i} 는 하나만 고른다")
            out[q["question"]] = picked[0]
    return out


def card_text(questions, answers):
    """마감 뒤 답·끄고 답 보내기의 새 글 본문(설계 5.6-5) — 「질문 카드 「<첫 물음 header>」에 대한 사용자 답:」 + 물음마다
    `\\n- <물음> → <답 또는 (하나도 안 고름)>`. 표지 머리와 `NOTE` 는 `sessionchat.send`(`chat_body`)가 단다."""
    head = str((questions[0] if questions and isinstance(questions[0], dict) else {}).get("header") or "").strip()
    out = f"질문 카드 「{head}」에 대한 사용자 답:" if head else "질문 카드에 대한 사용자 답:"
    for q in questions:
        a = answers.get(q["question"], "")
        out += f"\n- {q['question']} → {a if a else NONE_TEXT}"
    return out


# ── 조작 ──────────────────────────────────────────────────────────────────────

def _one(fields, key):
    return sessionchat._one(fields, key)


def _hms(stamp):
    """로컬 `%Y-%m-%dT%H:%M:%S` 글 → `HH:MM:SS`(없으면 "")."""
    return str(stamp or "")[11:19]


_QUEUE_TYPES = ("queue-operation", transcript.PROCESS_END)


def _queue_rows(path):
    """기록 파일 전체의 큐 행과 프로세스 끝 행(`transcript.PROCESS_END`, D4)(파일 순서) — 못 읽으면 None. 그 줄만 JSON 으로
    푼다(끄기 한 번의 비용)."""
    out = []
    try:
        with open(path, "rb") as f:
            for line in f:
                if b"queue-operation" not in line and transcript.PROCESS_END.encode() not in line:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("type") in _QUEUE_TYPES:
                    out.append(r)
    except OSError:
        return None
    return out


def _kill_rows(path, rows):
    """끄기가 넘길 행 — 큐 행은 기록 전체에서, 그 밖은 꼬리에서. 안 읽은 글 FIFO(`transcript.unread_queue`)는 꼬리만 받으면
    꼬리 앞 enqueue 의 짝 dequeue 가 꼬리 안의 엉뚱한 글을 뺀다(Task 5 넘김). 큐 행을 앞에 두어도 지금 턴(`turns` 의 마지막
    턴)은 꼬리 행이 정한다. 프로세스 끝 행도 큐 행과 함께 전체에서 읽고 꼬리의 같은 행은 뺀다 — 뒤에 다시 붙으면 큐를 또 비운다.
    전체를 못 읽으면 꼬리 그대로."""
    q = _queue_rows(path) if path else None
    if q is None:
        return rows
    return q + [r for r in rows if not (isinstance(r, dict) and r.get("type") in _QUEUE_TYPES)]


def _picks(fields):
    raw = _one(fields, "picks")
    try:
        return json.loads(raw)
    except ValueError:
        raise ValueError("고른 것이 JSON 이 아니다") from None


def _bad(e):
    return 400, {"error": f"{BAD_PICKS} — {e}"}


def _chat_row(conn, iid, sid, mid):
    if not mid:
        return None
    r = conn.execute(f"SELECT * FROM issue_session_chat WHERE issue_id=? AND sid=? AND mid=? AND {tracker.CHAT_NOT_PRE}"
                     " ORDER BY id DESC LIMIT 1",
                     (int(iid), sid, mid)).fetchone()
    return dict(r) if r is not None else None


def act(conn, iid, op, fields, *, agents, agents_err, agents_all, registry, resume, lookup=peersock.lookup,
        post=dispatch.post_chat, stop_session=None, on_woke=None, path_for=transcript.path_sure,
        tail=transcript.tail_rows, wait_gone=sessionctl.wait_gone, guard=None, now=None, files=()):
    """패널 조작 한 번 → `(HTTP 코드, 응답 dict)`. `op` ∈ `OPS`, `fields` 는 urlencoded 폼(`sid`, `card`·`kill-answer` 은
    `picks`(JSON), `resend`·`withdraw` 는 `mid`). `registry` 는 등록부 행 목록(못 읽었으면 None), `guard` 는 콘솔의 산 세션
    하나 가드(`send` 에 넘긴다, F6). `files` 는 `mine/move` 가 싣는 새 파일이다. `stop_session` 이 None 이면 `sessionctl.kill` 이 부를 때 `dispatch.stop_session` 을
    찾는다. `now` 는 epoch 초."""
    if op in chatsched.OPS:
        # 보내기 전 글(이슈 #20289) — 행이 이슈에 묶여 받는 세션 검사(`_check_sid`) 앞에서 넘긴다
        return chatsched.act(conn, iid, op, fields, agents=agents, agents_err=agents_err, agents_all=agents_all,
                             registry=registry, resume=resume, lookup=lookup, post=post, guard=guard, on_woke=on_woke,
                             now=now)
    if op in sentact.OPS:
        return sentact.act(conn, iid, op, fields, sentact.World(agents, agents_err, agents_all, registry, resume, lookup, post,
                                                                guard, on_woke, path_for, tail, now), files=files)
    if op in chatstt.OPS:
        return chatstt.act(conn, iid, op, fields, now=now)      # 이것도 행이 이슈에 묶인다
    if op not in OPS:
        return 404, {"error": NO_OP}
    sid = _one(fields, "sid")
    mine, err = sessionchat._check_sid(conn, iid, sid, agents, agents_err)
    if err:
        return err
    at = None if now is None else datetime.datetime.fromtimestamp(now)
    bg0 = mine[sid].get("bg_id") or ""
    reg_row = sessionchat._reg_of(registry, sid, bg0)
    bg = bg0 or (reg_row or {}).get("bg") or sid[:8]
    path = path_for(sid) or ""
    rows = tail(path) if path else []

    def send(text, **kw):
        return sessionchat.send(conn, iid, {"sid": [sid], "text": [text]}, [], agents=agents, agents_err=agents_err,
                                agents_all=agents_all, resume=resume, lookup=lookup, post=post, now=now, guard=guard,
                                on_woke=on_woke, **kw)

    def kill():
        # 끄는 동안 들고 있던 글(이슈 #20705)이 나가면 방금 끈 세션을 깨운다 — 넘기는 자리를 잡고 끈 뒤 함께 거둔다
        with chathold.locks(tracker.talk_ids(conn, iid)):
            held = sessionctl.held_chats(conn, iid, sid)
            code, obj = sessionctl.kill(conn, iid, sid, bg, reg_row=reg_row, rows=_kill_rows(path, rows), held=held,
                                        stop_session=stop_session)
        if code == 200 and obj.get("ok"):
            sessionchat.end_grace(sid)         # 끈 세션 — 깨우기 성공 뒤 유예가 다음 깨우기를 막지 않는다(D5)
        return code, obj

    def card():
        """→ (오류 | None, 질문들, 카드 행 | None). 질문 꼴은 `card_answers` 가 잰다."""
        got = permask.card_of(conn, sid, rows, now=at)
        if got is None:
            return (409, {"error": NO_CARD}), None, None
        tool, row = got
        inp = tool.get("input")
        return None, (inp.get("questions") if isinstance(inp, dict) else None), row

    if op in ("resend", "model"):              # 멈춤·끄기는 `sessionctl` 이, 카드는 훅 행이 없을 때만 아래에서 거절한다(이슈 #20676)
        away = sessguard.elsewhere_answer(sid, bg)
        if away:
            return away
    if op == "stop":
        code, obj = sessionctl.stop(conn, iid, sid, reg_row=reg_row, rows=rows, path=path)
        if obj.get("ok") or obj.get("late") == "idle":
            sentact.withdraw_drops(conn, iid, sid)      # 모두 멈춤 — 기다리던 빼라는 글이 새 턴을 열지 않게(이슈 #20705)
        return code, obj
    if op == "stop/cancel":
        m, cid = sessionctl.marker(sid), sessionwake.unhalt(sid)
        code, obj = sessionctl.cancel(conn, iid, sid, rows=rows)
        if m is not None or cid is not None:
            try:
                sentact.clear_stop(conn, sid, m, cid, path_for=path_for, tail=tail)
            except Exception as e:  # noqa: BLE001 — 멈춤은 이미 풀렸다
                print(f"[chat] {sid[:8]} 멈춤 자국을 못 비웠다 — {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        # 깨우는 중인 글의 멈춤은 아직 표식이 없다 — 걸어 둔 것을 거뒀으면 취소한 것이다
        return code, ({"ok": True} if cid is not None and obj.get("late") == "none" else obj)
    if op == "kill":
        return kill()

    def change_model():
        """모델 바꾸기 — 누른 때의 상태로 다시 가른다(모듈 머리 글). 응답 `how` 는 실제로 간 갈래다."""
        how, model, effort = _one(fields, "how"), _one(fields, "model"), _one(fields, "effort")
        if how not in HOWS:
            return 400, {"error": BAD_HOW}
        if not (driver.model_ok(model) and driver.effort_ok(effort)):
            return 400, {"error": talkacts.BAD_MODEL}
        try:
            if not driver.can(sid, "swap_model", conn):
                return 409, {"error": NO_SWAP}                  # 끄기 전에 거절한다
            foreign = driver.fit(driver.CLAUDE, model, effort) != (model, effort) and driver.owner(sid) is None
        except driver.DriverError as e:
            return 502, {"error": str(e)}
        if foreign:
            return 400, {"error": talkacts.BAD_MODEL}           # Claude 세션은 다른 구동기의 모델로 못 바꾼다 — 끄기 전에 거절
        if tracker.has_coord_tag((tracker.get(conn, iid) or {}).get("tags")):
            return 409, {"error": talkacts.COORD_NO}
        if reg_row is None:
            return 502, {"error": sessionctl.REG_FAIL}
        if sessionchat.waking(sid):
            return 409, {"error": dispatch.WAKING_BUSY}
        if sessionctl.killing(tracker.session_ctls(conn, sid), reg_row):
            return 409, {"error": KILLING}
        flags = claude_run.respawn_opts(bg)
        # 저장 옵션이 없으면 터미널에서 연 세션이다. 옵션이 있어도 지금 터미널에 켜져 있으면 바꾸려고 끌 수 없다(이슈 #20544)
        if flags is None or sessguard.in_terminal(reg_row):
            return 409, {"error": TERMINAL, "terminal": True}
        live = bool(reg_row)
        status = reg_row.get("status") or ""
        if live and status == "waiting":
            return 409, {"late": "waiting"}
        busy = live and sessionchat.turn_busy(status)
        if busy and how == "swap":             # 쉬는 줄 알고 눌렀는데 일하는 중 — 끊지 않는다
            return 409, {"late": "busy"}
        eff = "cut" if busy else "swap"
        # 끄기는 되돌릴 수 없다 — 끈 뒤 이어 띄우기를 가드가 막을 길이면 끄지 않는다(`kill-answer` 와 같은 자리)
        if eff == "cut" and guard is not None:
            why = guard(conn, sessionchat._who(mine[sid], sid), True)
            if why:
                return 409, {"error": why}
        if live:
            code, obj = kill()
            if code != 200:
                return code, obj
            if obj.get("late") != "gone" and not wait_gone(sid, registry=sessguard.registry_rows):
                # 끄라고는 했다 — 턴은 이미 끊겼을 수 있다. 「못 보냈다」가 아니라 모델이 그대로라고 말하고 화면을 다시 재게 한다
                return 409, {"error": MODEL_NOT_GONE, "killed": True}
        wrote = claude_run.set_respawn_opts(bg, model, effort)
        if wrote is None:                      # 다른 PC 에 시키고 답을 못 들었다(이슈 #20676)
            return 502, {"error": FLAGS_UNSURE_KILLED if live else FLAGS_UNSURE, "killed": live}
        if not wrote:
            return 502, {"error": FLAGS_FAIL_KILLED if live else FLAGS_FAIL, "killed": live}
        lab = talkacts.label(model, effort)
        was = " ".join(_one(fields, "was").split())[:40] or talkacts.label(flags["model"] or "", flags["effort"] or "")
        prev = talkacts.write_now(conn, iid, model, effort, was)
        out = {"how": eff, "label": lab, "prev": prev,
               "flags_prev": {"model": flags["model"] or "", "effort": flags["effort"] or ""}}
        if eff == "swap":
            return 200, {"ok": True, **out}
        code, obj = send(CONT_TEXT.format(label=talkacts.ro(lab)))
        if code == 200:
            return 200, {"ok": True, **obj, **out}
        return code, {**obj, **out, "changed": True}     # 끈 뒤 보내기가 안 됐다 — 옵션과 이슈 값은 이미 바뀌었다

    if op == "model":
        return change_model()

    def late_answered(rid, why):
        got = permask.get(conn, rid) or {}
        return 200, {"late": "answered", "by": "terminal" if why == "terminal" else "panel",
                     "at": _hms(got.get("answered_at"))}

    def answer_row(row, qs, answers):
        """훅 행이 있는 카드에 답한다 — 한 문장 답, 먼저 답함은 늦음, 마감 지남은 행을 잡은 쪽만 새 글(R6)."""
        ok, why = permask.answer_card(conn, row["id"], answers, now=at)
        if ok:
            return 200, {"ok": True, "state": "answered"}
        if why in ("answered", "terminal"):
            return late_answered(row["id"], why)
        if why == "undelivered":           # 행은 다시 열려 있다 — 같은 카드를 다시 누른다
            return 502, {"error": permask.UNDELIVERED}
        if why != "expired":
            return 409, {"error": CARD_MISSING}
        # 마감 지남 — 훅이 deny 로 턴을 끝냈다. 답을 새 글로(설계 5.6-5). 두 번 누름·두 패널은 잡기 한 문장이 가른다
        before = (permask.get(conn, row["id"]) or {}).get("answered_at")
        if not permask.claim_late(conn, row["id"], answers, now=at):
            return late_answered(row["id"], "answered")
        code, obj = send(card_text(qs, answers))
        if code != 200 and not obj.get("mid"):          # 글도 행도 안 남았다 — 다시 누를 수 있게 놓는다
            permask.unclaim_late(conn, row["id"], before)
        return code, {**obj, "as": "message"}

    if op in ("card", "kill-answer"):
        err, qs, row = card()
        if err:
            return err
        away = sessguard.elsewhere_answer(sid, bg) if row is None else None     # 훅 행이 있으면 DB 의 행에만 답한다
        if away:
            return away
        if op == "card" and row is None:
            return 409, {"error": NOHOOK, "nohook": True}
        try:
            answers = card_answers(qs, _picks(fields))
        except ValueError as e:
            return _bad(e)
        if row is not None:                    # 훅 행이 있으면 끄지 않는다 — 끄고 답 보내기는 훅 없는 카드만(설계 5.6-6)
            return answer_row(row, qs, answers)
        text = card_text(qs, answers)
        # 끄기는 되돌릴 수 없다 — 끈 뒤의 이어 띄우기를 가드가 막을 길이면 끄지 않고 거절한다(카드가 그대로 남는다, 최종 리뷰 I1).
        # 가드는 대상 세션 자신을 「다른 산 세션」으로 세지 않는다(`sessguard.check_start` 의 caller)
        if guard is not None:
            why = guard(conn, sessionchat._who(mine[sid], sid), True)
            if why:
                return 409, {"error": why}
        code, obj = kill()
        if code != 200:
            return code, obj
        if obj.get("late") != "gone" and not wait_gone(sid, registry=sessguard.registry_rows):
            return 409, {"error": NOT_GONE, "keep": text}
        code, obj = send(text)
        if code != 200 and not obj.get("mid"):          # 끈 뒤 보내기가 거절됐다 — 카드는 내려갔으니 답 글을 돌려준다
            return code, {**obj, "keep": text}
        return code, obj
    if op == "resend":
        with chathold.lock(iid):               # 확인과 새 행 쓰기를 한 번에 — 두 번 눌러도 새 행은 하나다. 이슈마다라 다른 이슈는 안 기다린다
            old = _chat_row(conn, iid, sid, _one(fields, "mid"))
            if old is None:
                return 409, {"error": NO_CHAT}
            went = tracker.session_chat_resent(conn, iid, old["id"])
            if went:                           # 간 글의 `mid` 도 준다 — 다시 보내는 동안 취소를 눌렀으면 화면이 그 글을 취소한다(이슈 #20705)
                return 200, {"late": "resent", "mid": tracker.session_chat_row(conn, iid, went)["mid"]}
            if _one(fields, "again") == "1":   # 답을 못 받은 화면의 물음이다 — 보내지 않고, 다시 보낸 글이 어떻게 됐는지만 답한다
                tried = tracker.session_chat_resent(conn, iid, old["id"], dead=True)
                return sessionchat.row_reply(tracker.session_chat_row(conn, iid, tried)) if tried \
                    else (409, {"error": sessionchat.ONCE_UNKNOWN, "unknown": True})
            chats = tracker.session_chats(conn, iid, sid)
            running = sessionwake.running(sid)
            kills = [k for k in tracker.session_ctls(conn, sid) if k.get("kind") == "kill"]
            lad = transcript.ladders(rows, chats, alive=None if reg_row is None else bool(reg_row), waking=running,
                                     forwarding=running, kills=kills).get(old["mid"]) or {}
            if lad.get("st") != "lost":
                return 409, {"error": ONLY_LOST}
            # 대신 줄(이슈 #20705)이 붙은 글은 상한보다 조금 길 수 있다 — 한 번 받은 글이다
            return send(old.get("text") or "", fids=old.get("fids") or "", resend_of=old["id"],
                        text_max=max(sessionchat.TEXT_MAX, len(old.get("text") or "")))
    # withdraw — 넘기기 일과의 경합은 held 조건 한 문장(`set_session_chat_state` only_from)이 가른다(결정 48·59). 끝난 뒤
    # 보내기 행(`after`, 이슈 #2395)도 같은 한 문장이다 — 그 일(`sessionchat.run_after`)은 `after → sent` 1행일 때만 넘긴다
    old = _chat_row(conn, iid, sid, _one(fields, "mid"))
    if old is None:
        return 409, {"error": NO_CHAT}
    if old.get("state") in sessionchat.TEMP_STATES:
        # 임시 조수에게 준 글(이슈 #20111 판 3)은 거두지 않는다 — 띄우는 중이면 곧 줌이나 조수 차례가 되고(그때 차례 글은 거둔다),
        # 떴는지 모르면 「조수에게 넘기기」가 길이다
        return 409, {"error": NO_WITHDRAW_TEMP, "state": old["state"]}
    if any(tracker.set_session_chat_state(conn, old["id"], "withdrawn", only_from=st) == 1 for st in sessionctl.HELD_STATES):
        return 200, {"ok": True, "state": "withdrawn"}
    now_row = _chat_row(conn, iid, sid, old["mid"]) or old
    if now_row.get("state") == "withdrawn":
        return 200, {"ok": True, "state": "withdrawn"}
    if now_row.get("state") == "failed":
        return 200, {"late": "failed", "at": _hms(now_row.get("updated"))}
    return 200, {"late": "delivered", "at": _hms(now_row.get("updated"))}
