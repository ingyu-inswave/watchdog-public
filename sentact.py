"""sentact — 보낸 글 하나의 지금 상태(이슈 #20705, 설계 `specs/2026-12-24-unsend-20705-design.md` 4.2·4.5, 화면 글은
`specs/2026-12-24-unsend-20705-mockups/decisions.md` 2절의 상태 표).

앞쪽은 상태 한 줄, 글 옆 그림 하나, 점 셋의 줄을 가르는 순수 판정이다 — DB·파일·시계를 안 읽고 재료는 인자로 받는다
(`turns` 는 `transcript.turns`, `chats` 는 `issue_session_chat` 행, `lad` 는 `transcript.ladders` 의 그 글 값).
뒤쪽(`act`)은 말풍선에서 부르는 조작의 몸통이다 — 취소, 멈춤, 빼라는 글, 다시 쓰기, 다른 대화로 옮기기(`move`). 화면이 본 상태가
아니라 누른 때의 상태로 가른다. `dests` 는 옮길 곳의 목록이고 읽기만 한다. 모르면 「다른 일도 있다」로 친다."""
import collections
import os
import re
import sqlite3
import sys
import threading
import time
import traceback

import tracker
import transcript

LEFT = "{n}"                    # 지금 시각 없이 부른 `look` 의 남은 초 자리 — 그리는 쪽이 `ring`(data-due)에서 세는 칸으로 바꾼다
UNREACHED = "취소가 안 닿았다 · 다시 누른다"
_NAME_MAX = 16                  # 상태 줄의 대화 이름
_QUEUED_STATES = ("sent", "waking")        # 세션에 넘어간 글의 행 상태
_EDIT_TOOLS = ("Edit", "Write", "NotebookEdit", "MultiEdit")
_READ_TOOLS = ("Read", "Grep", "Glob", "LS", "NotebookRead", "WebFetch", "WebSearch", "ToolSearch", "TodoWrite",
               "AskUserQuestion", "TaskGet", "TaskList", "TaskOutput", "BashOutput")
# 실패로 적힌 Bash 가운데 돌기는 한 것 — 종료 코드(다른 구동기는 꼬리에)와 도중 끊김. 그 밖의 오류는 문이 막았거나 거절된 것이다
_CUT_HEAD = "[Request interrupted"          # 도는 중에 끊긴 도구의 결과 머리 — 그 도구는 돌기는 했다
_RAN_RE = re.compile(r"\AExit code \d+|Exit code: \d+\s*\Z|\A" + re.escape(_CUT_HEAD))
_CARD_RE = re.compile(r"\A질문 카드(?: 「.*」)?에 대한 사용자 답:\n- ")            # `sessionacts.card_text` 의 머리


def is_card_answer(text):
    """마감 뒤에 새 글로 간 카드 답인가 — 사람이 쓴 글로 세지 않고, 그 말풍선에는 그림이 없다."""
    return bool(_CARD_RE.match(text or ""))


def _read_at(turns, mid):
    """그 글이 읽힌 자리 → (턴, 항목 번호). 읽은 창에 없으면 (None, -1)."""
    for tn in turns:
        for i, e in enumerate(tn["entries"]):
            if e["t"] == "mine" and e["mid"] == mid:
                return tn, i
    return None, -1


def _not_counted(row):
    """「다른 내 글」로 세지 않는 행 — 빼라는 글(새 세션으로 넘기느라 받아 둔 것 포함, `tracker.repark_chat`)과 카드 답."""
    return row is not None and (row.get("via") == "drop" or (row.get("via"), row.get("reason")) == ("relay", "drop")
                                or is_card_answer(row.get("text")))


def solo(turns, chats, mid):
    """그 글만의 일인가 — 그 글이 연 턴이고, 같은 턴에 다른 내 글(터미널에서 친 글 포함)이나 다른 세션이 보낸 글이 없고, 세션에 넘어갔는데 안 읽힌 다른 내
    글도 없다. `chats` 는 그 세션의 행(`tracker.session_chats`)이다. 모르면 거짓이다(글이나 그 행을 못 찾음, 창이 턴 중간에서 시작).
    안 읽힌 글은 이 글이 선 뒤에 넘어간 것(`updated`)만 센다 — 앞서 넘어가 끝내 안 읽힌 옛 글은 줄에 없다. 들어갔는지 모르는
    글(`UNSURE_FAIL` 로 적힌 `failed`)도 줄에 있다고 친다."""
    import sessionchat

    row = next((c for c in chats if c.get("mid") == mid), None)
    tn, at = _read_at(turns, mid)
    if row is None or tn is None:
        return False
    # 알림이 연 턴에는 그 글보다 먼저 하던 일이 있다
    if at != 0 or tn["entries"][0]["via"] != "user" or tn["origin"] not in ("", "human", "peer"):
        return False
    rows = {c.get("mid"): c for c in chats}
    for e in tn["entries"][1:]:
        if e["t"] == "mine" and not _not_counted(rows.get(e["mid"])):
            return False
        if e["t"] == "prompt" or (e["t"] == "other" and e.get("who") in ("human", "peer")):
            return False
    read = {e["mid"] for t in turns for e in t["entries"] if e["t"] == "mine"}
    since = row.get("created") or ""
    for c in chats:
        queued = (c.get("state") in _QUEUED_STATES
                  or (c.get("state") == "failed" and (c.get("reason") or "").startswith(sessionchat.UNSURE_FAIL)))
        if c.get("mid") == mid or c.get("mid") in read or not queued or _not_counted(c):
            continue
        if c.get("sid") and row.get("sid") and c["sid"] != row["sid"]:
            continue
        if (c.get("updated") or c.get("created") or "") >= since:
            return False
    return True


def did(turns, mid):
    """그 글이 읽힌 뒤 그 턴에서 한 일 → `{"files", "cmds", "read_only", "other"}`, 읽힌 자리에 못 닿았으면 None.
    `files` 는 고친 서로 다른 경로 수, `cmds` 는 Bash 수, `other` 는 그 밖의 도구 수(읽기 포함)다. 막힌 도구와 실패한 고치기는 안 세고,
    돌다 실패한 명령과 도중에 끊긴 도구는 센다. 결과가 아직 없는 도구는 한 것으로 치되, 고치기는 턴이 도는 동안만이다 — 끝났거나
    끊긴 턴의 결과 없는 고치기는 고친 것이 아니다. `read_only` 는 읽는 도구만 있을 때다."""
    tn, at = _read_at(turns, mid)
    if tn is None:
        return None
    over = tn["end"] is not None or tn["superseded"] or tn["proc_end"]
    paths, cmds, names = set(), 0, []
    for e in tn["entries"][at + 1:]:
        if e["t"] != "tool":
            continue
        name = e["name"]
        if name == "Bash":
            if not e["error"] or _RAN_RE.search(e["result"] or ""):
                cmds += 1
        elif name in _EDIT_TOOLS:
            if e["error"] or (over and not e["end_ts"]):
                continue
            inp = e["input"] if isinstance(e["input"], dict) else {}
            paths.add(inp.get("file_path") or inp.get("notebook_path") or e["id"])
        elif not e["error"] or (e["result"] or "").startswith(_CUT_HEAD):
            names.append(name)
    read_only = bool(names) and not paths and not cmds and all(n in _READ_TOOLS for n in names)
    return {"files": len(paths), "cmds": cmds, "read_only": read_only, "other": len(names)}


def did_text(d, bg=0):
    """멈춘 글의 상태 한 줄. `d` 는 `did` 의 값, `bg` 는 뒤에서 도는 일의 수. 고친 파일도 명령도 없는데 읽기가 아닌 도구(subagent·
    MCP)가 있으면 무엇을 했는지 모른다 — 「멈췄다」만 적는 것은 아무것도 안 했을 때다."""
    if d is None:
        out = "멈췄다 · 한 일은 못 읽었다"
    else:
        parts = []
        if d["files"]:
            parts.append(f"파일 {d['files']}개 고침")
        if d["cmds"]:
            parts.append(f"명령 {d['cmds']}번")
        tail = ", ".join(parts) or ("읽기만 했다" if d["read_only"] else "한 일은 못 읽었다" if d["other"] else "")
        out = "멈췄다" + (f" · {tail}" if tail else "")
    return out + (f" · 뒤에서 {int(bg)}개 도는 중" if bg else "")


def halted(turns, mid):
    """그 글이 읽힌 턴을 관제소 멈춤 문이 세웠나. 문이 세운 턴은 턴 끝 줄이 있어 사다리가 「답함」이라, 그리는 쪽이 `lad["stopped"]`
    를 이 값으로 세워야 `look` 이 「멈췄다」로 말한다."""
    import sessionctl

    tn, _at = _read_at(turns, mid)
    return bool(tn) and ((tn.get("hook_stop") or {}).get("msg") or "").startswith(sessionctl.STOP_HEAD)


def _secs(chat, lad, key):
    """그 글을 보낸 뒤 `lad[key]` 까지의 초 글(「57초」). 못 재면 ''."""
    import sessionchat

    end = transcript._epoch(lad[key]) if lad.get(key) else None
    base = transcript._epoch(lad["base"]) if lad.get("base") else transcript._local_epoch(chat.get("created"))
    return "" if end is None or base is None or end < base else sessionchat._sec(end - base)


def tail(stopping, can_stop, busy):
    """점 셋 끝줄 가운데 글이 아니라 세션이 정하는 것 → `unstop`(멈춤 취소)·`all`(모두 멈춤)·"". 말풍선에 싣지 않고 조각 뿌리
    `data-sa-tail` 에 한 번 싣는다 — 세션이 쉬다가 일해도 말풍선이 안 갈린다."""
    return "unstop" if stopping else "all" if busy and can_stop else ""


def look(chat, lad, *, solo, did, stopping, can_stop, can_kill, busy, asks, moved, late="", relay_n=None, bg=0,
         now_ms=None):
    """내 글 하나의 겉 → `{"line", "cls": ""|"ok"|"bad", "icon": "undo"|"stop"|"more", "ring": due_ms|None, "menu": [열쇠…],
    "foot"}`. 메뉴 열쇠는 `again`·`move`·`all`·`unstop`·`kill`·`open`·`resend`·`give`.

    `chat` 은 `issue_session_chat` 행(올리는 중인 글은 `{"state": "up", "pct": n}`), `lad` 는 그 글의 사다리(없으면 None —
    문이 세운 턴이면 `stopped` 를 세워 준다, `halted`). `solo`·`did` 는 같은 이름 함수의 값. `stopping` 은 세션에 멈춤이 서 있나,
    `busy` 는 세션이 일하는 중인가, `asks` 는 질문 카드를 띄웠나. `moved` 는 옮겨 간 글의 `{"name", "st": "hold"|"sent"|"lost",
    "due": ms|None}` — `sent` 만 「옮겼다」다. `late` 는 늦은 누름(`read`·`answered`)이거나 요청이 안 닿음(`unreached`). `relay_n` 은 받아 둔 글을 받을 회차,
    `bg` 는 뒤에서 도는 일의 수. `now_ms` 가 없으면 남은 초 자리는 `LEFT` 다 — 지문이 초마다 갈리지 않는다."""
    import chathold
    import screensend
    import sessionchat

    lad = lad or {}
    state = chat.get("state") or "sent"
    fate = chat.get("fate") or ""
    st = lad.get("st") or ""
    out = {"line": "", "cls": "", "icon": "more", "ring": None, "menu": [], "foot": ""}
    kept = "세션은 이 글을 기억한다"
    lost = st == "lost" or (state == "failed" and st not in ("read", "ans") and not lad.get("read"))
    # 들어갔는지 모르는 글(`peersock.Unsure`)은 옮기거나 빼도 「모른다」고 잘라 말하지 않는다
    maybe = ((lost or state == "withdrawn") and not lad.get("read")
             and str(chat.get("reason") or lad.get("why") or "").startswith(sessionchat.UNSURE_FAIL))
    unsent = "세션이 받았을 수도 있다" if maybe else "세션은 아직 이 글을 모른다"
    # 깨우는 중인 글에는 멈춤 표식 없이 `fate` 만 선다. 등록부에 선 뒤 첫 글을 읽기 전까지는 행이 `sent` 라 사다리도 본다
    waking = state == "waking" or lad.get("ctx") == "waking"
    pending = (st in ("sent", "recv", "read") and lad.get("branch") != "cut"
               and (stopping or (fate == "stop" and waking)))

    def show(line, *extra, icon="more", foot="", cls="", ring=None):
        end = "unstop" if "unstop" in extra else tail(stopping, can_stop, busy)
        out.update(line=line, icon=icon, foot=foot, cls=cls, ring=ring,
                   menu=["again", "move", *(x for x in extra if x != "unstop"), *([end] if end else [])])

    def left(due):
        return LEFT if now_ms is None else str(max(1, -(-(due - now_ms) // 1000)))

    due = (chathold.due_ms(chat) or None) if chat.get("due") else None
    if state == "up":
        out.update(line=f"올리는 중 {int(chat.get('pct') or 0)}%", icon="undo", foot=unsent)
    elif fate == "move":
        foot = unsent if maybe else "여기 세션은 이 글을 모른다" if state == "withdrawn" or lost else "여기 세션은 이 글을 기억한다"
        if moved is None:                      # 옮겨 간 행이 지워졌다
            show("다른 대화로 옮겼다", foot=foot)
        else:
            name = moved["name"]
            name = f"「{name[:_NAME_MAX]}{'…' if len(name) > _NAME_MAX else ''}」"
            if moved["st"] == "hold" and moved.get("due"):
                show(f"{left(moved['due'])}초 뒤 {name}로", icon="undo", foot=foot, ring=moved["due"])
            elif moved["st"] == "lost":
                show(f"{name}에 전달 안 됨", "open", foot=foot, cls="bad")
            elif moved["st"] == "sent":
                show(f"{name}로 옮겼다", "open", foot=foot)
            else:                              # 때를 모르는 `hold` 나 모르는 값 — 옮겼다고 말하지 않는다
                show(f"{name}로 옮기는 중", "open", foot=foot)
    elif fate == "drop":
        show(("취소는 늦었다 · " if late == "read" else "") + "이 글은 빼라고 보냈다", foot=unsent if lost else kept)
    elif state == "hold":
        show(f"{left(due)}초 뒤 보냄" if due else "곧 보냄", icon="undo", foot=unsent, ring=due)
    elif state == "temp":
        if due and (now_ms is None or due > now_ms):
            show(f"{left(due)}초 뒤 {sessionchat.TEMP_NAME}에게", icon="undo", foot=unsent, ring=due)
        else:
            show(f"{sessionchat.TEMP_NAME}를 띄우는 중")
    elif state == "given":
        show(f"{sessionchat.TEMP_NAME}에게 줌", "open")
    elif state == "unsure":
        show(sessionchat.TEMP_GLOSS["unsure"])
    elif state == "held" and chat.get("via") == "relay" and not chat.get("sid"):
        # 받아 둔 글(받는 세션이 아직 없다) — 사다리는 이 행을 몰라 「전달 안 됨」으로 본다
        show(f"{int(relay_n)}회차가 뜨면 보냄" if relay_n else "다음 회차가 뜨면 보냄", icon="undo", foot=unsent)
    elif lost:
        why = lad.get("why") or chat.get("reason") or ""
        word = "들어갔는지 모름" if why.startswith(sessionchat.UNSURE_FAIL) else "전달 안 됨"
        said = why.removeprefix(sessionchat.UNSURE_FAR)          # 다른 PC 의 모름 까닭 — 낱말이 이미 말한다
        show(f"{word} · {said}" if said else word, *([] if lad.get("resent") else ["resend"]), foot=unsent, cls="bad")
    elif state == "withdrawn":
        pass                                   # 취소한 글은 안 그린다
    elif state == "after":
        why = lad.get("why") or ""
        room = lad.get("sec") and not lad.get("full") and why not in sessionchat.TEMP_REASONS
        show("하던 일이 끝나면 보냄", *(["give"] if room else []), icon="undo",
             foot=sessionchat.TEMP_GLOSS["fail"] if why in ("temp_fail", "temp_full") else unsent)
    elif state == "held":
        show("깨우는 중", icon="undo", foot=unsent)          # 깨우는 세션의 줄에 선 글 — 관제소가 들고 있다
    elif lad.get("stopped"):
        show(did_text(did, bg), foot=kept)
    elif pending:
        show(("취소는 늦었다 · " if late == "read" else "") + "멈추는 중", "unstop", foot=kept if st == "read" else unsent)
    elif fate == "swap":
        show("아래 글로 바꿨다", foot=kept)
    elif fate == "stop" and lad.get("branch") == "cut":
        show(did_text(did, bg), foot=kept)
    elif st == "ans":
        read, ans = _secs(chat, lad, "read"), _secs(chat, lad, "ans")
        line = f"답함 {ans}" if ans else "답함"
        if fate == "stop" or late == "answered":
            line += " · 멈춤은 늦었다"
        foot = " · ".join(x for x in (read and f"읽음 +{read}", ans and f"답함 +{ans}") if x)
        show(line, foot=foot, cls="ok")
    elif lad.get("branch") == "cut":
        show("끊겼다" if lad.get("first") else "끊겼다 · 답이 없다", foot=kept)     # 세션이 말한 뒤 끊긴 턴은 답이 있었다
    elif st in ("sent", "recv", "read"):
        icon = "stop" if can_stop else "more"
        extra = ["kill"] if can_kill and not can_stop else []
        if lad.get("ctx") == "waking":
            show("깨우는 중", *extra, icon=icon, foot="뜨면 읽는다")
        elif st != "read":
            show("받음", *extra, icon=icon, foot="아직 안 읽었다. 다른 일은 계속한다")
        else:
            secs = _secs(chat, lad, "read")
            what = ("여기 일은 못 멈춘다" if not can_stop else
                    "고르면 여기 일은 멈춘다" if solo else "다른 일은 계속한다")
            line = "읽음 · 아래 카드에 답한다" if asks or lad.get("branch") == "card" else "읽음"
            show(line, *extra, icon=icon, foot=(f"읽음 +{secs}" if secs else "읽음") + f" · {what}")
    else:
        show("")                               # 답이 끝난 옛 글 — 점 셋만 선다
    if out["menu"] and (chat.get("text") or "").startswith(screensend.HEAD):
        out["menu"] = ["move"]
    if late == "unreached":
        out.update(line=UNREACHED, cls="bad")
    return out


# ── 조작(`POST /issues/<id>/sessionchat/mine/…`) ──────────────────────────────

OPS = ("mine/undo", "mine/take", "mine/move")
REACH = (transcript.TAIL_BYTES, 4 * 1024 * 1024, 32 * 1024 * 1024)     # 글이 읽힌 자리까지 넓혀 읽는 기록 꼬리 — 끝 값이 상한이다
FRESH_S = 3                        # 이만큼 안에 열린 턴이면 등록부의 「쉬는 중」을 안 믿는다 — 등록부가 턴의 첫 줄보다 늦다(0.02~0.23초)
REACH_SLACK_S = 5                  # 바로 넣은 글의 행은 넣은 뒤에 서서, 읽힌 때가 행의 시각보다 조금 앞설 수 있다
HEAD_MAX = 60
NO_ROW = "그 글을 못 찾았다"
NO_ISSUE = "없는 이슈다"
NO_STOP = "이 세션은 여기서 못 멈춘다 — 하던 대로 일한다"
WAITING = "세션이 답을 기다린다 — 멈추지 않았다"
RELAYING = "새 세션으로 넘기는 중이다 — 새 세션이 뜬 뒤 다시 누른다"
NO_TEMP = "임시 조수를 띄우는 중인 글은 지금 취소하지 못한다"
GIVEN = "임시 조수에게 준 글은 취소하지 못한다"
_DEAD_STATES = ("failed", "withdrawn")     # 안 가게 된 글
_KEPT_STATES = ("hold", "held", "after")   # 관제소가 든 글 — 세션은 아직 모른다
DEST_CLOSED = "그 대화가 닫혔다"
DEST_GONE = "그 대화를 못 찾았다"
DEST_TEMP = "임시 조수에게는 못 옮긴다"
DEST_SAME = "지금 보는 대화다"
NO_DEST = "옮길 대화를 고르지 않았다"
COPY_FAIL = "첨부를 못 베꼈다"
MOVE_FAIL = "옮기지 못했다"
CHANGED = "그 글이 방금 바뀌었다 — 다시 누른다"
EMPTY = "보낼 글도 파일도 없다"
DESTS_MAX = 8                      # 찾는 말이 없을 때 고르는 창의 줄 수
_SWAP_RE = re.compile(r"\A(「.{0,%d}」 대신 이 글을 따른다\.)(?:\n+|\Z)" % HEAD_MAX)

# 콘솔이 건네는 재료 — `sessionacts.act` 의 같은 이름 인자다. `registry` 는 등록부 행 목록(못 읽었으면 None), `now` 는 epoch 초나 None
World = collections.namedtuple("World", "agents agents_err agents_all registry resume lookup post guard on_woke path_for tail now")


def _talk(conn, iid):
    """(자리표, 번호들) — 이 이슈와 같은 대화인 번호(`tracker.talk_ids`). 팀으로 올리면 화면은 새 번호인데 글은 옛 번호에 있다."""
    ids = tracker.talk_ids(conn, iid)
    return ",".join("?" * len(ids)), ids


def find(conn, iid, mid):
    """그 대화의 글 한 행 → dict. 없거나, 보낸 글이 아니거나(임시저장·예약, 못 받아쓴 음성), 그림이 없는 글(카드 답, 빼라는 글)이면 None.
    받아쓴 음성(`stt`, 이슈 #20346)은 준다 — 소켓에 못 붙어 막 되돌아온 글을 누른 것이라 `let_go` 가 「방금 바뀌었다」로 답한다. 올리기 전 번호의
    글이면 행의 `issue_id` 가 그 번호다 — 잠금, 들고 있기, 빼라는 글, 옮기기는 모두 그 번호로 한다."""
    marks, ids = _talk(conn, iid)
    r = conn.execute(f"SELECT * FROM issue_session_chat WHERE issue_id IN ({marks}) AND mid=? ORDER BY id DESC LIMIT 1",
                     (*ids, mid)).fetchone() if mid else None
    row = dict(r) if r is not None else None
    if row is None or row["state"] in tracker.CHAT_DRAFT_STATES or tracker.stt_failed(row) or _not_counted(row):
        return None
    return row


def over(turns, mid):
    """그 글을 읽은 턴이 끝났나(끊김과 멈춤도 끝이다) — 읽은 자리를 못 찾으면 거짓."""
    tn, _at = _read_at(turns, mid)
    return tn is not None and bool(tn["end"] or tn["superseded"] or tn["proc_end"] or tn["hook_stop"])


def cut_off(turns, mid):
    """그 글을 읽은 턴이 답 없이 끝났나 — 멈춤 문이 세웠거나, 끊겼거나, 턴 끝 줄 없이 다음 턴으로 넘어갔다."""
    tn, _at = _read_at(turns, mid)
    return tn is not None and (halted(turns, mid) or tn["end"] is None or tn["end"].get("why") == "interrupt")


def reach(path, row, *, tail=transcript.tail_rows):
    """그 글이 읽힌 자리까지 읽은 기록 → (행들, 턴들, 믿을 수 있나). 보통 꼬리(512KB)로 모자라면 4MB, 32MB 까지 넓힌다. 못 닿았어도 읽은
    창이 글이 선 때보다 앞에서 시작하면 「아직 안 읽었다」로 믿는다. 창의 첫 턴은 앞이 잘렸을 수 있어 더 넓힌다."""
    rows, turns = [], []
    since = transcript._local_epoch((row.get("created") or "")[:19])
    for limit in REACH if path else ():
        rows = tail(path, limit=limit)
        turns = transcript.turns(rows)
        try:
            whole = os.path.getsize(path) <= limit
        except OSError:
            whole = True
        tn, _at = _read_at(turns, row["mid"])
        first = transcript._epoch(transcript.first_ts(rows))
        if whole or (tn is not None and tn is not turns[0]) or (tn is None and None not in (first, since) and first < since - REACH_SLACK_S):
            return rows, turns, True
    return rows, turns, not path


# ── 대신·빼라는 글 ────────────────────────────────────────────────────────────

def _names(conn, iid, row):
    """그 글의 첨부 가운데 지금 있는 것 → [{"id", "name", "img"}](보낸 차례)."""
    import sessionchat
    info = sessionchat.chat_files(conn, iid, [row])
    return [{"id": f, "name": info[f][0], "img": bool(info[f][1])} for f in sessionchat._fid_list(row["fids"]) if f in info]


def split_swap(text):
    """고쳐 쓴 글 → (대신 줄, 사람이 쓴 글). 대신 줄이 없으면 앞이 빈 글이다. 그리는 쪽 몫이라 앞 글이 정말 있는지는 안 본다."""
    m = _SWAP_RE.match(text or "")
    return (m.group(1), text[m.end():]) if m else ("", text or "")


def _swapped(conn, row):
    """그 글 머리의 대신 줄이 가리키는 앞 글 → (사람이 쓴 글, 앞 글의 행 | None). 사람이 같은 꼴을 직접 쓴 것이면 그대로 둔다. 줄에는 앞
    60자뿐이라 같은 글이 둘일 수 있다. 이 글로 바꿨다고 적힌 글이 있으면 그것이고, 없으면 세션이 아는 글이 하나일 때만 그것이다 — 둘이면
    모른다(None)."""
    text = row.get("text") or ""
    m = _SWAP_RE.match(text)
    same = []
    if m:
        marks, ids = _talk(conn, row["issue_id"])
        for r in conn.execute(f"SELECT * FROM issue_session_chat WHERE issue_id IN ({marks}) AND id<? ORDER BY id DESC LIMIT 200",
                              (*ids, row["id"])):
            old = dict(r)
            if (old["fate_row"] == row["id"] or old["sid"] == row["sid"]) and old["state"] != "withdrawn" \
                    and swap_line(conn, old["issue_id"], old) == m.group(1):
                if old["fate"] == "swap" and old["fate_row"] == row["id"]:
                    return text[m.end():], old
                same.append(old)
    if not same:
        return text, None
    known = [o for o in same if not _dead(o)] if len(same) > 1 else same
    return text[m.end():], known[0] if len(known) == 1 else None


def _head(conn, iid, row):
    """그 글의 앞 60자(빈칸과 줄바꿈은 한 칸) — 글이 없으면 첫 첨부 이름. 대신 줄은 뺀다."""
    text = _SWAP_RE.sub("", row.get("text") or "")
    head = " ".join(text.split()) or next((f["name"] for f in _names(conn, iid, row)), "") or "첨부"
    return head[:HEAD_MAX].strip()


def swap_line(conn, iid, row):
    """고쳐 쓴 글의 머리 한 줄. 첨부 이름은 그 행이 사는 번호에서 읽는다."""
    return f"「{_head(conn, row.get('issue_id') or iid, row)}」 대신 이 글을 따른다."


def drop_text(conn, iid, row):
    """그 글을 빼라는 글."""
    return f"「{_head(conn, iid, row)}」는 잘못 보냈다. 이 글의 일은 하지 말고 다른 일은 이어 간다."


def swap_of(conn, iid, sid, mid):
    """고쳐 쓴 글이 대신할 앞 글의 행 — 받는 세션이 그 글을 알 때만(그 세션에 넘어간 글), 아니면 None. 받는 세션을 안 고른 임시저장·
    예약은 앞 글의 세션으로 친다."""
    import sessionchat
    row = find(conn, iid, mid)
    known = row is not None and (row["state"] in _QUEUED_STATES or (row["state"] == "failed"
                                                                    and row["reason"].startswith(sessionchat.UNSURE_FAIL)))
    return row if known and sid in ("", row["sid"]) else None


def _dead(row):
    """안 가게 된 글인가 — 거뒀거나 못 갔다. 들어갔는지 모르는 글은 갔을 수 있어 아니다."""
    import sessionchat
    return row["state"] == "withdrawn" or (row["state"] == "failed" and not (row["reason"] or "").startswith(sessionchat.UNSURE_FAIL))


def link_swap(conn, iid, old, obj):
    """새 글의 행이 섰으면 앞 글에 「아래 글로 바꿨다」를 적는다. 거절돼 행이 없거나 못 간 글이면 앞 글은 그대로다. 이 말은 새 글이 살아
    있거나 간 동안만 참이라, 뒤에 실패하거나 거두면 `tracker.set_session_chat_state` 가 되돌린다."""
    def new():
        return conn.execute("SELECT id, issue_id, state, reason FROM issue_session_chat WHERE issue_id=? AND mid=? ORDER BY id DESC LIMIT 1",
                            (int(iid), obj.get("mid") or "")).fetchone()
    r = new()
    if r is None or _dead(r):
        return
    if (tracker.session_chat_row(conn, old["issue_id"], old["id"]) or {}).get("fate") == "move":
        return                             # 그새 다른 대화로 옮겼다 — 옮긴 곳을 가리키는 칸이다
    tracker.set_session_chat_fate(conn, old["id"], "swap", r["id"])
    if _dead(new()):                       # 적는 사이 깨우기 일이 실패를 적었다
        unswap(conn, dict(r))


def relink_swap(conn, iid, cid, obj):
    """못 간 새 글 `cid` 를 다시 보냈다 — 그 글이 대신하던 앞 글을 다시 보낸 행으로 잇는다. 그사이 다른 글로 바꿨으면 그대로 둔다."""
    row = tracker.session_chat_row(conn, iid, cid)
    old = _swapped(conn, row)[1] if row is not None else None
    if old is not None and (old["fate"] != "swap" or old["fate_row"] == int(cid)):
        link_swap(conn, iid, old, obj)


def _drops_of(conn, row):
    """그 글을 빼라고 보낸 글 가운데 갔거나 갈 것의 행 번호 — 새것부터."""
    return [r[0] for r in conn.execute("SELECT id FROM issue_session_chat WHERE issue_id=? AND via='drop' AND id>? AND text=?"
                                       " AND state NOT IN ('failed','withdrawn') ORDER BY id DESC",
                                       (row["issue_id"], row["id"], drop_text(conn, row["issue_id"], row)))]


def _stopped_here(conn, row):
    """그 글이 여기 있는 동안 세션에 멈춤을 걸었나(깨우는 중의 멈춤 포함)."""
    return row["state"] != "withdrawn" and (row["state"] == "waking" or any(
        c["kind"] == "stop" and c["state"] not in ("failed", "cancelled") and c["created"] >= row["created"]
        for c in tracker.session_ctls(conn, row["sid"])))


def _rewrite_of(conn, old):
    """그 글을 대신하는, 아직 살아 있거나 간 고친 글의 행 번호 | None."""
    marks, ids = _talk(conn, old["issue_id"])
    for r in conn.execute(f"SELECT * FROM issue_session_chat WHERE issue_id IN ({marks}) AND id>? AND state<>'withdrawn'"
                          " ORDER BY id DESC LIMIT 200", (*ids, old["id"])):
        ref = None if _dead(r) else _swapped(conn, dict(r))[1]
        if ref is not None and ref["id"] == old["id"]:
            return r["id"]
    return None


def _revert(conn, old, *, only_from):
    """그 글에 적은 `fate` 를 바꾸기 전 모습으로 되돌린다: 옮기기를 되돌리는데 대신하는 글이 있으면 `swap`, 빼라고 보냈으면 `drop`, 멈춤을
    걸었으면 `stop`, 그 밖은 빈 값. 그새 다른 글을 가리키게 됐으면 둔다."""
    new = _rewrite_of(conn, old) if only_from == "move" else None
    drop = next(iter(_drops_of(conn, old)), None)
    fate = "swap" if new else "drop" if drop else "stop" if _stopped_here(conn, old) else ""
    tracker.set_session_chat_fate(conn, old["id"], fate, new or drop, only_from=only_from, only_row=old["fate_row"])


def unswap(conn, row, fates=("swap", "drop")):
    """새 글이나 빼라는 글 `row` 가 안 가게 됐다 — 그 글을 가리키던 앞 글을 그 전 모습으로 되돌린다. 못 갔거나 거둔 글은 `lost` 를 거쳐 오고,
    행을 지우는 쪽은 직접 부른다."""
    marks, ids = _talk(conn, row["issue_id"])
    for r in conn.execute(f"SELECT * FROM issue_session_chat WHERE issue_id IN ({marks}) AND fate IN ('swap','drop') AND fate_row=?",
                          (*ids, row["id"])).fetchall():
        if r["fate"] in fates:
            _revert(conn, dict(r), only_from=r["fate"])


def lost(conn, cid):
    """글 `cid` 가 `failed` 나 `withdrawn` 이 됐다(`tracker.set_session_chat_state` 가 부른다). 그 글을 가리키던 앞 글을 되돌린다 — 들어갔는지
    모르는 새 글은 갔을 수 있어 「아래 글로 바꿨다」를 둔다. 취소한 글이면 그 글을 빼라는, 아직 안 간 글도 거둔다 — 세션이 모르는 글을
    빼라는 말만 가지 않게."""
    row = dict(conn.execute("SELECT * FROM issue_session_chat WHERE id=?", (cid,)).fetchone())
    unswap(conn, row, ("swap", "drop") if _dead(row) else ("drop",))
    if row["state"] != "withdrawn" or row["fate"] != "drop" or not row["fate_row"]:
        return
    drop = tracker.session_chat_row(conn, row["issue_id"], row["fate_row"])
    if drop is not None and drop["state"] in _KEPT_STATES:
        tracker.set_session_chat_state(conn, drop["id"], "withdrawn", only_from=drop["state"])


def withdraw_drops(conn, iid, sid):
    """모두 멈춤 — 그 세션으로 갈 빼라는 글 가운데 아직 안 간 것을 거둔다 → 거둔 수. 안 거두면 그 글이 새 턴을 연다. 빼려던 글은 함께
    멈추므로 `fate` 를 `stop` 으로 바꾼다."""
    n = 0
    marks, ids = _talk(conn, iid)
    for r in conn.execute(f"SELECT id, state FROM issue_session_chat WHERE issue_id IN ({marks}) AND sid=? AND via='drop' AND state IN"
                          " ('hold','held','after')", (*ids, sid)).fetchall():
        olds = conn.execute(f"SELECT id FROM issue_session_chat WHERE issue_id IN ({marks}) AND fate='drop' AND fate_row=?",
                            (*ids, r["id"])).fetchall()
        if tracker.set_session_chat_state(conn, r["id"], "withdrawn", only_from=r["state"]) == 1:
            n += 1
            for o in olds:                 # 거두며 빈 값으로 돌아왔다(`unswap`)
                tracker.set_session_chat_fate(conn, o["id"], "stop", only_from="")
    return n


def clear_stop(conn, sid, marker, woke, *, path_for=transcript.path_sure, tail=transcript.tail_rows):
    """멈춤이 풀렸다(취소했거나 지금 끼워 넣었다) — 그 멈춤으로 `fate='stop'` 이 된 글 가운데 턴이 아직 안 끝난 것을 비운다. 두면 끝난 뒤
    「멈춤은 늦었다」로 선다. `marker` 는 풀기 전 표식, `woke` 는 깨우기 일에 걸어 둔 멈춤의 행 번호다(없으면 None). 이미 끝난 턴의 글은
    그대로 둔다 — 멈춘 것이 맞다. 나중에 넘어간 글(`updated`)부터 보고 끝난 턴을 만나면 그친다: 그 앞 글의 턴도 끝났고, 기록을 글마다 다시 읽으면 느리다."""
    stops = [c for c in tracker.session_ctls(conn, sid) if c["kind"] == "stop"]
    since = next((c["created"] for c in stops if marker and c["id"] == marker["id"]), None)
    # 풀지도 거두지도 않은 앞선 멈춤 — 그것이 세운 글은 그대로 둔다
    earlier = [c["created"] for c in stops if marker and c["id"] != marker["id"] and c["state"] not in ("failed", "cancelled", "cleared")]
    path = path_for(sid) or ""
    for r in conn.execute("SELECT * FROM issue_session_chat WHERE sid=? AND fate='stop' ORDER BY updated DESC, id DESC LIMIT 20", (sid,)).fetchall():
        row = dict(r)
        if row["id"] != woke and since is None:
            continue                       # 풀린 멈춤 표식이 없다
        _rows, turns, sure = reach(path, row, tail=tail)
        if not sure:
            continue
        if over(turns, row["mid"]):
            break
        if row["id"] != woke and _read_at(turns, row["mid"])[0] is None and any(at >= row["created"] for at in earlier):
            continue                       # 안 읽힌 글은 언제 멈췄는지 기록에 없다 — 앞선 멈춤이 있으면 그것이 세운 것으로 친다
        tracker.set_session_chat_fate(conn, row["id"], "", only_from="stop")


# ── 놓기 ──────────────────────────────────────────────────────────────────────

def _out(conn, row, did, *, late="", swap="", was=None):
    """`was` 는 취소하기 전에 본 앞 글 — 취소하면 그 글이 이 글을 안 가리켜, 같은 글이 둘이면 못 가른다."""
    text, old = _swapped(conn, row)
    old = old or was
    if was is not None:                    # 받아 둔 글(`sid=''`)은 취소한 뒤 앞 글을 다시 못 찾는다
        text = split_swap(row["text"])[1]
    if did == "cancel" and old is not None:
        swap = old["mid"]                  # 고쳐 쓴 글을 취소했다 — 글 칸의 글은 다시 그 앞 글을 대신한다
    return 200, {"ok": True, "did": did, "late": late, "text": text, "files": _names(conn, row["issue_id"], row), "swap": swap}


def _unread_by_old(row, w, conn):
    """옛 세션의 큐에서 옮겨 온 글인데 그 세션이 아직 살아 있을 수 있나 — 넘기기가 실패하면 그 세션이 읽는다."""
    import sessionchat
    if row["state"] != "held" or row["via"] != "relay" or row["sid"] or row["reason"] != "queue":
        return False
    sids = dict(sessionchat.issue_sids(tracker.sessions_for(conn, row["issue_id"]), w.agents))
    return w.registry is None or any(r.get("sid") in sids for r in w.registry)


def _cancel(conn, row, w):
    """관제소가 든 글이면 취소한다 → (취소했나, 겨루다 졌나). 가르는 것은 상태마다 조건 한 문장이다 — 넘기는 쪽도 같은 행을 한 문장으로
    잡아 하나만 이긴다. 끄기가 거둔 글도 세션은 모르는 글이라 취소한 것이다."""
    lost = False
    for _ in _KEPT_STATES:                 # 그사이 다른 기다림으로 옮겨 갔으면(`hold` → `after`) 그 상태로 다시 한다
        row = tracker.session_chat_row(conn, row["issue_id"], row["id"]) or row
        if row["state"] == "withdrawn":
            return True, lost
        if row["state"] not in _KEPT_STATES or _unread_by_old(row, w, conn):
            return False, lost
        if tracker.set_session_chat_state(conn, row["id"], "withdrawn", only_from=row["state"]) == 1:
            return True, lost              # 열쇠(`once`)는 둔다 — 비우면 답을 못 받아 다시 올린 글이나 녹음이 새 글로 간다
        lost = True
    return False, lost


_moving_locks, _moving_lock = {}, threading.Lock()


def _moving(iid, mid):
    """그 글을 옮기는 자리(같은 스레드는 다시 들어간다). 취소는 이 자리만 기다린다 — `chathold.lock` 을 기다리면 앞 글을 넣는 느린
    소켓이나 끄기 때문에 제때 누른 취소가 진다. 글마다 하나다 — 이슈마다면 다른 글을 옮기느라 그 자리를 기다리는 동안 취소가 진다.
    글 칸의 글(`mid` 빈 값)은 제 자리다. 둘을 함께 잡을 때는 이것이 먼저다."""
    with _moving_lock:
        return _moving_locks.setdefault((int(iid), mid or ""), threading.RLock())


def let_go(conn, iid, row, w, *, how="undo", late=""):
    """글 하나를 여기서 놓는다 → (코드, 응답). `how` 는 `undo`(취소·멈춤)·`take`(다시 쓰기)·`move`(다른 대화로 — 새 행을 세운 뒤
    부르고, `fate` 는 부른 쪽이 `move` 로 덮는다). 셋이 갈리는 곳은 세션에 이미 간 글이다.
    - 이 글만의 일이면 셋 다 멈춘다. 깨우는 중이면 읽힌 순간 멈추게 걸어 둔다(`sessionwake.halt`).
    - 다른 일도 있으면 `undo`·`move` 는 이 글만 빼라고 보내고, `take` 는 두어 새 글이 대신하게 한다(`swap`).
    - 멈추거나 빼지 못하면 `undo` 는 까닭을 오류로 내고, `take` 는 글만 돌려준다(`copy`). `move` 는 까닭을 가른다: 다시 누르면 될 일
      (소켓, 등록부, 넘기는 중, 표식 쓰기)은 오류이고, 본디 못 세우는 것(멈춤 문이 없는 세션, 터미널, 임시 조수에게 준 글)은 `copy` 다.
      `copy` 의 `late="answered"` 는 여기에 세울 일이 없다는 뜻이다(답이 끝났다, 세션이 꺼졌다, 못 간 글이다).
    - 임시 조수를 띄우기 전의 글(`tempsec.waiting`)은 셋 다 취소다. 띄우기로 이미 잡았으면 409 다.
    - 취소에 졌는데 세션에 넘어간 글(`sent`·`waking`·`failed`)이 아니면 멈추지도 빼지도 않는다. `move` 는 409 다(옛 세션 큐의 글 포함).
    `late` 는 화면이 아직 취소를 그리고 있었나(`read`)다. 취소가 겨루다 졌으면 여기서 `read` 가 된다.
    이미 옮긴 글의 `undo`·`take` 는 옮기기를 되돌리는 갈래다(`_unmove`). 옮기는 중이면 끝난 뒤에 본다 — 글을 돌려주고 받는 쪽에도 보내지
    않게."""
    import chathold
    import tempsec
    lost = False
    with _moving(iid, row["mid"]):
        row = tracker.session_chat_row(conn, iid, row["id"]) or row
        was = _swapped(conn, row)[1]
        if row["state"] == "temp":
            if tempsec.cancel(conn, row["id"]):
                return _out(conn, row, "cancel", was=was)
            row = tracker.session_chat_row(conn, iid, row["id"]) or row
            if row["state"] == "temp":
                return 409, {"error": NO_TEMP}
        if how == "move" or row["fate"] != "move":
            ok, lost = _cancel(conn, row, w)
            if ok:
                return _out(conn, row, "cancel", was=was)
    with chathold.lock(iid):               # 넘기는 쪽이 넣기를 마친 뒤에 재고, 두 기기가 함께 눌러도 차례로 본다
        row = tracker.session_chat_row(conn, iid, row["id"]) or row
        if how != "move" and row["fate"] == "move":
            return _unmove(conn, row, how)
        ok, again = _cancel(conn, row, w)  # 기다리는 사이 다시 관제소가 든 글이 됐을 수 있다(깨우기 줄)
        if ok:
            return _out(conn, row, "cancel", was=was)
        row = tracker.session_chat_row(conn, iid, row["id"]) or row
        return _let_go(conn, iid, row, w, how, "read" if lost or again else late)


def _let_go(conn, iid, row, w, how, late, *, dry=False):
    """`let_go` 의 세션에 간 글 몫. `dry` 면 아무것도 안 건드리고, 지금 놓을 수 없는 까닭이 이미 보이는지만 본다(보이면 그 오류, 아니면 200)."""
    import sessguard
    import sessionchat
    import sessionctl
    import sessionwake
    mid, sid, undo = row["mid"], row["sid"], how == "undo"

    def known():
        """새 글이 이 글을 대신해도 되나 → `swap` 에 실을 값. 상한까지 읽고도 못 찾은 글은 답이 끝난 글일 수 있다."""
        return mid if sure or read is not None else ""

    def copy(swap=None, *, idle=False):
        """`idle` 은 여기에 세울 일이 없나 — 옮기기의 답이 「못 멈췄다」와 가른다."""
        if how == "move":
            return _out(conn, row, "copy", late="answered" if idle else "")
        return _out(conn, row, "copy", late=late, swap=known() if swap is None else swap)

    def cannot(code, obj, *, fixed=False):
        """`fixed` 는 다시 눌러도 못 세우는 것이다 — 옮기기는 그때만 지나간다."""
        return (code, obj) if undo or (how == "move" and not fixed) else copy()

    def stopped():
        if row["fate"] in ("", "stop"):
            tracker.set_session_chat_fate(conn, row["id"], "stop")
        return _out(conn, row, "stop", late=late, swap=known() if how == "take" else "")
    if row["state"] in ("given", "unsure"):
        return (409, {"error": GIVEN}) if undo else copy("")
    if row["state"] == "withdrawn":                        # 취소에 진 사이 다른 쪽이 거뒀다
        return _out(conn, row, "cancel")
    if row["state"] not in ("sent", "waking", "failed", "held"):
        return 409, {"error": CHANGED}     # 그새 예약 따위가 됐다 — 세션은 모르고, 글을 돌려주면 그 행도 나가 두 번 간다
    path = w.path_for(sid) or "" if sid else ""
    rows, turns, sure = reach(path, row, tail=w.tail)
    read = _read_at(turns, mid)[0]
    if row["state"] == "failed" and read is None:
        unsure = (row["reason"] or "").startswith(sessionchat.UNSURE_FAIL)
        return copy(mid if unsure else "", idle=not unsure)
    away = sessguard.elsewhere_answer(sid) if sid else None
    if away:
        return cannot(*away, fixed=bool(sessguard.lost_why(away[1].get("elsewhere") or "")))      # 닿지 않는 PC 의 세션(이슈 #20676). 산 목록은 오는데 길만 닫힌 것은 배포 뒤 몇 초다 — 다시 누르면 된다
    if row["state"] == "held" and how == "move":
        return 409, {"error": RELAYING}                    # 옛 세션 큐의 글 — 그 세션이 아직 읽을 수 있어 옮기면 양쪽에 간다
    relaying = any(tracker.relay_active(conn, n) for n in tracker.talk_ids(conn, iid))
    if row["state"] == "held" or (relaying and not (how == "move" and over(turns, mid))):
        return cannot(409, {"error": RELAYING})            # 옛 세션 큐의 글이거나 그 세션을 끄는 중이다
    if dry and sessionwake.wakes(sid, row["id"]):
        return 200, {}
    if not dry and sessionwake.halt(sid, row["id"]):
        return stopped()
    if how != "take" and row["fate"] == "drop" and _drop_lives(conn, row):
        return _out(conn, row, "drop", late=late)          # 두 번 눌렀다 — 빼라는 글은 한 번만 간다
    if over(turns, mid):
        cut = cut_off(turns, mid)
        if undo and row["fate"] == "stop" and cut:
            return _out(conn, row, "stop", late=late)
        return _out(conn, row, "", late="answered") if undo else copy(mid if cut else "", idle=True)
    reg = _reg(conn, iid, sid, w)
    if reg is None:
        return cannot(502, {"error": sessionctl.REG_FAIL})
    if not reg:                                            # 세션이 꺼졌다 — 읽던 턴은 끊겼고, 안 읽은 글은 읽히지 않는다
        return _out(conn, row, "", late="answered") if undo and read is not None \
            else copy(mid if read is not None else "", idle=True)
    reg = _awake(reg, read, w)
    if reg.get("status") == "idle" and (read is not None or not sure):
        return _out(conn, row, "", late="answered") if undo else copy("", idle=True)
    if dry:
        return 200, {}
    try:
        pressed = sessionctl.press(sid)
    except sessionctl.Stuck as e:
        return cannot(*e.answer)
    if pressed is not None:
        return stopped()                                   # 멈춤이 이미 서 있다 — 이 글의 도구도 막힌다. 빼라고 보내면 새 턴이 열린다
    if sure and solo(turns, tracker.talk_chats(conn, iid, sid), mid):
        code, obj = sessionctl.stop(conn, iid, sid, reg_row=reg, rows=rows, path=path)
        if obj.get("ok"):
            return stopped()
        if obj.get("late") != "waiting":                   # 답을 기다리는 세션에는 멈춤이 안 선다 — 빼라고 보낸다
            return cannot(code, obj, fixed=obj.get("error") == sessionctl.TERMINAL_NOSTOP) if code != 200 \
                else cannot(409, {"error": NO_STOP, "nogate": True}, fixed=True)
    if how == "take":
        return copy()
    code, obj = send_drop(conn, iid, row, w)
    if how == "move" and code != 200:
        if code == 500 and obj.get("mid"):
            return _out(conn, row, "drop")                 # 빼라는 글은 갔고 기록만 못 남겼다
        up = _up(sid, w)
        if up == {}:                                       # 터미널에 켜져 있는데 글을 못 받거나, 그새 꺼졌다
            return copy(idle=not sessguard.in_terminal(reg))
        if up and code == 409:
            return copy()                                  # 그 세션에는 글을 못 넣는다(옛 조정자 따위) — 다시 눌러도 같다
    if code != 200:
        return cannot(code, {"error": obj.get("error") or sessionchat.SOCKET_FAIL})
    tracker.set_session_chat_fate(conn, row["id"], "drop", obj["chat_id"])
    drop = tracker.session_chat_row(conn, iid, obj["chat_id"])
    if drop is not None and drop["state"] in _DEAD_STATES:         # 적는 사이 거뒀거나 못 갔다
        unswap(conn, drop)
    return _out(conn, row, "drop", late=late)


def _drop_lives(conn, row):
    """그 글을 빼라는 글이 갔거나 갈 것인가 — 못 갔으면 다시 보낼 수 있어야 한다."""
    r = conn.execute("SELECT state FROM issue_session_chat WHERE id=?", (row["fate_row"] or 0,)).fetchone()
    return r is not None and r["state"] not in ("failed", "withdrawn")


def _reg(conn, iid, sid, w):
    """등록부의 그 세션 행 — 없으면 `{}`, 등록부를 못 읽었으면 None. 요청 머리에서 읽은 목록은 자리를 기다리는 사이 낡을 수 있어 상태는 지금
    다시 묻는다 — 막 시작한 턴을 「쉬는 중」으로 보면 답이 끝났다고 잘못 말한다."""
    import peersock
    import sessionchat
    mine = dict(sessionchat.issue_sids(tracker.sessions_for(conn, iid), w.agents))
    reg = sessionchat._reg_of(w.registry, sid, (mine.get(sid) or {}).get("bg_id") or "")
    if reg is None or not sid:
        return reg
    try:
        up = w.lookup(sid)
    except peersock.RegistryError:
        return reg
    return {**up, **reg, "status": up.get("status") or reg.get("status")} if up else reg


def _up(sid, w):
    """그 세션에 지금 닿는 등록부 행 — 없으면 `{}`, 못 물어봤으면 None."""
    import peersock
    try:
        return w.lookup(sid) or {}
    except peersock.RegistryError:
        return None


def _awake(reg, tn, w):
    """턴 `tn` 이 방금 열렸고 아직 안 끝났으면 등록부가 「쉬는 중」이라 해도 일하는 중으로 본다(`FRESH_S`)."""
    if not reg or reg.get("status") != "idle" or tn is None or not tn["entries"] or tn["end"] or tn["superseded"] or tn["proc_end"]:
        return reg
    at = transcript._epoch(tn["entries"][0]["ts"])
    now = time.time() if w.now is None else w.now
    return {**reg, "status": "busy"} if at is not None and abs(now - at) < FRESH_S else reg


def send_drop(conn, iid, row, w):
    """그 글을 빼라는 글을 그 세션에 보낸다 → `sessionchat.send` 의 (코드, 응답). 5초를 안 갖고 들고 있는 글을 앞지른다."""
    import sessguard
    import sessionchat

    def registry():
        if w.registry is None:
            raise sessguard.RegistryError("등록부를 못 읽었다")
        return w.registry
    return sessionchat.send(conn, iid, {"sid": [row["sid"]], "text": [drop_text(conn, iid, row)]}, [], agents=w.agents,
                            agents_err=w.agents_err, agents_all=w.agents_all, resume=w.resume, lookup=w.lookup, post=w.post,
                            guard=w.guard, on_woke=w.on_woke, registry=registry, now=w.now, via="drop")


def stop_all(conn, iid, row, w):
    """모두 멈춤(점 셋의 끝줄) → (코드, 응답). 누른 글의 상태와 상관없이 그 세션이 지금 하는 일을 세운다 — 아직 안 보낸 글은 취소하지
    않는다. 지금 턴에 읽힌 내 글마다 `fate='stop'` 을 적고, 기다리던 빼라는 글을 거둔다."""
    import chathold
    import sessionctl
    import sessionwake
    sid = row["sid"]
    with chathold.lock(iid):
        job = next((c for c in reversed(tracker.talk_chats(conn, iid, sid)) if sid and sessionwake.halt(sid, c["id"])), None)
        if job is not None:
            tracker.set_session_chat_fate(conn, job["id"], "stop")
            withdraw_drops(conn, iid, sid)
            return _out(conn, row, "stop")
        path = w.path_for(sid) or "" if sid else ""
        rows = w.tail(path) if path else []
        turns = transcript.turns(rows)
        reg = _awake(_reg(conn, iid, sid, w), turns[-1] if turns else None, w)
        code, obj = sessionctl.stop(conn, iid, sid, reg_row=reg, rows=rows, path=path)
        if code != 200:
            return code, obj
        if obj.get("nogate"):
            return 409, {"error": NO_STOP, "nogate": True}
        if obj.get("late") == "waiting":
            return 409, {"error": WAITING}
        withdraw_drops(conn, iid, sid)
        if not obj.get("ok"):
            return _out(conn, row, "", late="answered")    # 쉬는 중이거나 꺼졌다 — 멈출 일이 없다
        now_mids = {e["mid"] for e in turns[-1]["entries"] if e["t"] == "mine"} if turns and not turns[-1]["end"] else set()
        for c in tracker.talk_chats(conn, iid, sid):
            if c["mid"] in now_mids and not c["fate"] and not _not_counted(c):
                tracker.set_session_chat_fate(conn, c["id"], "stop")
        return _out(conn, row, "stop")


# ── 다른 대화로 ───────────────────────────────────────────────────────────────

def _dest_name(iid, title, *, sec, chat):
    """옮길 곳의 화면 이름 — 조수는 「조수 · 저장소」, 대화는 제목, 이슈는 「#번호 제목」."""
    import share_page
    t = share_page._HEAD_RE.sub("", title or "")
    return f"조수 · {t}" if sec else t if chat else f"#{int(iid)} {t}"


def _name_of(conn, iid):
    import secretary_ledger
    row = tracker.get(conn, iid)
    if row is None:
        return ""
    return _dest_name(iid, row["title"], sec=secretary_ledger.is_secretary(row), chat=row["kind"] == tracker.CHAT_KIND)


def _moved_row(conn, row):
    """옮긴 글 `row` 의 받는 쪽 행 → dict, 지워졌거나 옮긴 글이 아니면 None."""
    if row.get("fate") != "move" or not row.get("fate_row"):
        return None
    r = conn.execute("SELECT * FROM issue_session_chat WHERE id=?", (row["fate_row"],)).fetchone()
    return dict(r) if r is not None else None


def _dest_st(dest):
    """받는 쪽 행 → `hold`(아직 5초를 들고 있다)·`lost`(안 가게 됐다)·`sent`(어떤 꼴로든 넘겼다, 그쪽에서 또 옮긴 것 포함)."""
    st = dest["state"]
    return "hold" if st == "hold" else "lost" if st == "failed" or (st == "withdrawn" and dest["fate"] != "move") else "sent"


def moved_all(conn, rows):
    """그리는 쪽이 한 번에 읽는 `moved_of` → `{행 번호: 같은 꼴 + "to"(받는 이슈 번호)}`. 옮긴 글이 없으면 묻지 않는다. 받는 쪽 행이
    지워진 글은 없다."""
    import chathold
    import secretary_ledger
    want = {r["id"]: r["fate_row"] for r in rows if r.get("fate") == "move" and r.get("fate_row")}
    if not want:
        return {}
    ids = sorted(set(want.values()))
    got = {r["id"]: dict(r) for r in conn.execute(
        "SELECT c.id, c.issue_id, c.state, c.fate, c.due, i.title, i.kind, i.tags FROM issue_session_chat c"
        f" JOIN issue i ON i.id=c.issue_id WHERE c.id IN ({','.join('?' * len(ids))})", ids)}
    out = {}
    for rid, did_ in want.items():
        d = got.get(did_)
        if d is not None:
            st = _dest_st(d)
            name = _dest_name(d["issue_id"], d["title"], sec=secretary_ledger.is_secretary(d), chat=d["kind"] == tracker.CHAT_KIND)
            out[rid] = {"name": name, "st": st, "due": (chathold.due_ms(d) or None) if st == "hold" else None, "to": int(d["issue_id"])}
    return out


def moved_of(conn, row):
    """`look` 의 `moved` → `{"name", "st": "hold"|"sent"|"lost", "due": ms|None}`, 옮긴 글이 아니거나 받는 쪽 행이 지워졌으면 None.
    받는 쪽 관제소가 아직 5초를 들고 있으면 `hold`, 어떤 꼴로든 넘겼으면(바로, 깨우는 중, 끝난 뒤, 받아 둠, 예약) `sent` 다. 못 보냈거나
    그쪽에서 취소·끄기로 거둬 간 적이 없으면 `lost` — 그쪽에서 또 옮겨 거둔 것은 `sent` 다."""
    import chathold
    dest = _moved_row(conn, row)
    if dest is None:
        return None
    st = _dest_st(dest)
    return {"name": _name_of(conn, dest["issue_id"]), "st": st, "due": (chathold.due_ms(dest) or None) if st == "hold" else None}


def _drop_back(conn, dest, w=None):
    """받는 쪽이 아직 들고 있는 글이면 거두고 베낀 첨부를 지운다 → 거뒀나. 넘기는 쪽과는 조건 한 문장이 가른다. `w` 를 주면 5초 뒤의
    기다림(끝난 뒤, 깨우는 줄, 받아 둠)도 거둔다 — 옛 세션 큐의 글은 그 세션이 읽을 수 있어 뺀다."""
    import sessionchat
    for _ in _KEPT_STATES:                 # 그사이 다른 기다림으로 옮겨 갔으면 그 상태로 다시 한다
        cur = tracker.session_chat_row(conn, dest["issue_id"], dest["id"])
        if cur is None or cur["state"] not in (_KEPT_STATES if w else ("hold",)) or (w and _unread_by_old(cur, w, conn)):
            return False
        if tracker.set_session_chat_state(conn, cur["id"], "withdrawn", only_from=cur["state"]) == 1:
            sessionchat._drop(conn, cur["issue_id"], sessionchat._fid_list(cur["fids"]))
            return True
    return False


def _unmove(conn, row, how):
    """옮긴 글의 「옮기기 취소」(`undo`)와 「다시 쓰기」(`take`). 받는 쪽이 아직 들고 있으면 거두고 글과 첨부를 돌려준다 — 여기 걸었던 멈춤과
    빼라는 글은 그대로다(멈춘 턴은 안 살아난다). 이미 넘어갔으면 `undo` 는 아무것도 안 하고 `late="moved"` 와 받는 쪽의 지금 모습
    `moved`(`moved_of` — 못 보냈거나 그쪽에서 거뒀으면 `lost`)로 답하고, `take` 는 베끼기만 한다."""
    dest = _moved_row(conn, row)
    if dest is not None and _drop_back(conn, dest):
        _revert(conn, row, only_from="move")
        code, obj = _out(conn, row, "cancel")
        if row["state"] != "withdrawn":
            obj["swap"] = ""           # 세션이 이미 아는 글이다 — 대신 줄은 「다시 쓰기」의 몫이다
        return code, obj
    if how == "take":
        return _out(conn, row, "copy")
    code, obj = _out(conn, row, "", late="moved")
    return code, {**obj, "moved": moved_of(conn, row)}


def _dest(conn, to, w):
    """받는 대화가 지금 글을 받나 → `((sid, 이름), None)` 또는 `(None, (코드, 응답))`. 보내기와 같은 것을 먼저 본다(닫힘, 받을 세션, 산
    세션 하나 가드). 새 세션으로 넘기는 중이면 넘기는 쪽이 받아 두므로 세션은 안 잰다. 계정 한도는 넘길 때 예약으로 바뀐다(`chathold`)."""
    import chatsched
    import donefacts
    import peersock
    import secretary_ledger
    import sessionchat
    row = tracker.get(conn, to)
    if row is None or row["kind"] == "idea":
        return None, (409, {"error": DEST_GONE})
    if row["state"] == "done" or to in donefacts.promoted(conn):
        return None, (409, {"error": DEST_CLOSED})
    if secretary_ledger.is_temp(row):
        return None, (409, {"error": DEST_TEMP})
    sid, why = chatsched.pick_sid(conn, to, "", agents=w.agents, registry=w.registry)
    if why:
        return None, (409, {"error": why})
    mine, err = sessionchat._check_sid(conn, to, sid, w.agents, w.agents_err)
    if err:
        return None, err
    if not tracker.relay_active(conn, to):
        mode, x = sessionchat._resolve(sid, w.lookup, peersock.there, w.agents_all)
        if mode is None:
            return None, x
        why = w.guard(conn, sessionchat._who(mine[sid], sid), mode == "resume") if w.guard is not None else ""
        if why:
            return None, (409, {"error": why})
    return (sid, _name_of(conn, to)), None


def _read_files(conn, iid, fids):
    """그 이슈 첨부 가운데 지금 있는 것 → [(이름, 바이트)]. 있는데 못 읽으면 OSError."""
    import issue_file
    import sessionchat
    info = sessionchat.chat_files(conn, iid, [{"fids": ",".join(map(str, fids))}])
    out = []
    for fid in fids:
        if fid not in info:
            continue
        data = issue_file.read(conn, info[fid].iid, fid)     # 올리기 전 번호의 파일일 수 있다
        if data is None:
            raise OSError(f"「{info[fid][0]}」를 못 읽었다")
        out.append((info[fid][0], data))
    return out


def _composed(conn, iid, fields, files, now):
    """글 칸의 글과 첨부 → `((글, 이 이슈 첨부 번호, 새 파일 [(이름, 바이트)]), None)` 또는 `(None, (400, 응답))`. 검사는 보내기와 같다."""
    import issue_file
    import sessionchat
    text = sessionchat._text_field(fields, "text")
    try:
        have = sessionchat._form_fids(conn, iid, fields)
    except ValueError as e:
        return None, (400, {"error": str(e)})
    if len(text) > sessionchat.TEXT_MAX:
        return None, (400, {"error": f"글이 {sessionchat.TEXT_MAX:,}자를 넘는다({len(text):,}자)"})
    if not text and not files and not have:
        return None, (400, {"error": EMPTY})
    if len(files) + len(have) > issue_file.MAX_UPLOAD_FILES:
        return None, (400, {"error": f"파일은 한 번에 {issue_file.MAX_UPLOAD_FILES}개까지다"})
    if sum(len(f.get("data") or b"") for f in files) > issue_file.MAX_UPLOAD_BYTES:
        return None, (400, {"error": f"파일 합계가 {issue_file.MAX_UPLOAD_BYTES // (1024 * 1024)}MB 를 넘는다"})
    imgs, others, bad = sessionchat.prepare_files(files, now=now)
    if bad:
        return None, (400, {"error": "파일을 받지 못했다 — 옮기지 않았다", "files": [{"name": n, "reason": r} for n, r in bad]})
    return (text, have, imgs + others), None


def _moved_reply(to, name, mid, due_ms, did, late=""):
    return 200, {"ok": True, "to": to, "name": name, "mid": mid, "due_ms": due_ms, "did": did, "late": late}


def _did(conn, row):
    """이미 옮긴 글을 여기서 어떻게 놓았나 → `cancel`·`drop`·`stop`·`copy`(못 세웠거나 세울 일이 없었다)."""
    return "cancel" if row["state"] == "withdrawn" else "drop" if _drops_of(conn, row) else "stop" if _stopped_here(conn, row) else "copy"


def _traces(conn, row):
    """그 글을 놓은 자취 → (행 상태, 빼라는 글들, 선 멈춤들, 깨우기 일에 건 멈춤). 놓다가 예외가 났을 때 앞뒤를 견준다."""
    import sessionctl
    import sessionwake
    at = (sessionctl.marker(row["sid"]) or {}).get("id") if row["sid"] else None
    stops = {c["id"] for c in tracker.session_ctls(conn, row["sid"]) if c["kind"] == "stop" and (c["state"] == "done" or c["id"] == at)}
    state = (tracker.session_chat_row(conn, row["issue_id"], row["id"]) or row)["state"]
    return state, set(_drops_of(conn, row)), stops, sessionwake.halting(row["sid"])


def _since(old, new):
    """두 자취 사이에 여기를 놓았나 → `cancel`·`drop`·`stop`, 아무 일도 없었으면 빈 값."""
    return "cancel" if new[0] == "withdrawn" else "drop" if new[1] - old[1] else "stop" if new[2] - old[2] or new[3] and not old[3] else ""


def move(conn, iid, fields, files, w):
    """`mine/move` → (코드, 응답). 폼 `to` + `mid`, 또는 `text`·`fids`·새 파일(+ 받는 세션 `sid`). 받는 쪽 행을 먼저 세운다(첨부 베끼기 →
    `chathold.keep`). 그 글은 여기를 놓을 때까지 못박아 둔다. 여기를 놓았거나(`let_go` 의 `move`) 본디 못 세우는 일이면 `fate='move'` 를
    적고 보낸다. 지금만 못 놓는 것이면 받는 쪽과 베낀 것을 거두고 까닭을 답한다 — 여기는 그대로다. 글 칸의 글은 여기에도 「옮겼다」
    말풍선이 서도록 `withdrawn` 행 하나를 쓴다. 이미 옮긴 글을 다른 대화로 다시 옮기면 여기는 더 안 건드리고, 앞 대화가 아직 안 넘긴 글을
    거둔다(이미 넘겼으면 `late="moved"`). 같은 대화로 두 번은 한 번이다. 답의 `did` 는 여기를 어떻게 놓았나다(`cancel`·`stop`·`drop`,
    못 세웠으면 `copy` — `late="answered"` 면 세울 일이 없었다)."""
    import chathold
    import chatsched
    import sessionchat
    import tempsec
    raw = sessionchat._one(fields, "to")
    if not (raw.isascii() and raw.isdecimal() and len(raw) <= 9):
        return 400, {"error": NO_DEST}
    to = int(raw)
    if to in tracker.talk_ids(conn, iid):
        return 400, {"error": DEST_SAME}
    now = time.time() if w.now is None else w.now
    mid = sessionchat._one(fields, "mid")
    if mid:
        got = find(conn, iid, mid)
        iid = got["issue_id"] if got is not None else iid      # 올리기 전 번호의 글은 그 번호로 잠그고 옮긴다
    with _moving(iid, mid), chathold.lock(iid):    # 두 번 누름과 두 기기 — 같은 이슈의 옮기기, 같은 글의 취소는 차례로 돈다
        row = prev = None
        src = ""
        if mid:
            row = find(conn, iid, mid)
            if row is None:
                return 404, {"error": NO_ROW}
            if row["state"] == "temp" and not tempsec.waiting(row):
                return 409, {"error": NO_TEMP}
            prev = _moved_row(conn, row)
            if prev is not None and prev["issue_id"] == to and prev["state"] not in _DEAD_STATES:
                return _moved_reply(to, _name_of(conn, to), prev["mid"], chathold.due_ms(prev), _did(conn, row))
            if row["fate"] != "move" and (row["state"] not in (*_KEPT_STATES, "temp") or _unread_by_old(row, w, conn)):
                code, obj = _let_go(conn, iid, row, w, "move", "", dry=True)     # 놓을 수 없는 글은 받는 쪽을 세우기 전에 거절한다
                if code != 200:
                    return code, obj
        else:
            if tracker.get(conn, iid) is None:
                return 404, {"error": NO_ISSUE}
            src = sessionchat._one(fields, "sid")
            if src:
                err = sessionchat._check_sid(conn, iid, src, w.agents, w.agents_err)[1]
                if err:
                    return err
            else:
                src = chatsched.pick_sid(conn, iid, "", agents=w.agents, registry=w.registry)[0]
        dest, err = _dest(conn, to, w)
        if err:
            return err
        return _move_to(conn, iid, to, dest, row, prev, src, fields, files, w, now)


def _move_to(conn, iid, to, dest, row, prev, src, fields, files, w, now):
    """`move` 의 쓰는 몫. `row` 가 None 이면 글 칸의 글이고 `src` 가 그 받는 세션이다."""
    import auth
    import chathold
    import defaults
    import sessionchat
    sid, name = dest
    new = []
    if row is None:
        got, err = _composed(conn, iid, fields, files, now)
        if err:
            return err
        text, fids, new = got
    else:
        text = _swapped(conn, row)[0]     # 대신 줄은 여기 대화의 앞 글을 가리킨다
        fids = sessionchat._fid_list(row["fids"])
        if not text and not _names(conn, iid, row):
            return 400, {"error": EMPTY}
    made = []                             # (이슈, 새로 저장한 첨부) — 못 세우면 거둔다

    def undo_files():
        for n, saved in made:
            sessionchat._drop(conn, n, saved)
    try:
        theirs = sessionchat._save_all(conn, to, _read_files(conn, iid, fids) + new)
        made.append((to, theirs))
        if new:
            made.append((iid, sessionchat._save_all(conn, iid, new)))
    except sessionchat._SAVE_ERRORS as e:
        undo_files()
        return 409, {"error": f"{COPY_FAIL}: {str(e) or e.__class__.__name__}"}
    try:
        sec = float(defaults.get(conn, "talk.hold_s", auth.acting_user()))
        kept = chathold.keep(conn, to, sid, text, theirs, sec=sec, now=now, reason="after", pin=True)
    except sqlite3.Error as e:
        if conn.in_transaction:
            conn.rollback()
        undo_files()
        return 500, {"error": f"{MOVE_FAIL}: {e}"}
    there, void = {"id": kept["chat_id"], "issue_id": to}, False
    try:
        if row is None:
            mine = [*fids, *(made[1][1] if new else [])]
            code, obj, here = _bubble(conn, iid, src, text, mine)
        else:
            here = row["id"]
            code, obj = _leave_prev(conn, row, prev, w) if row["fate"] == "move" else _leave(conn, iid, row, w)
        if code != 200:
            void = True                   # 여기는 그대로다 — 받는 쪽은 어떤 길로도 안 간다
            back = _drop_back(conn, there, w) or _dest_st(tracker.session_chat_row(conn, to, there["id"]) or {"state": "failed"}) == "lost"
            void = False
            if back:
                for n, saved in made[1:]:                     # 받는 쪽 것은 거두며 지웠다(그쪽에서 먼저 거뒀으면 그 글의 것이다)
                    sessionchat._drop(conn, n, saved)
                return code, obj
            obj = {"did": "copy"}         # 그새 넘어갔다 — 양쪽에 있다고 말한다
        if here:
            _point(conn, here, there["id"])
        return _moved_reply(to, name, kept["mid"], kept["due_ms"], obj["did"], obj.get("late") or "")
    except sqlite3.Error as e:            # 거두지 못했다(잠긴 DB) — 타이머가 넘기지 않고 마저 거둔다
        traceback.print_exc()
        if conn.in_transaction:
            conn.rollback()
        return (code, obj) if code != 200 else (500, {"error": f"{MOVE_FAIL}: {e}"})
    finally:
        chathold.unpin(kept["mid"], void=void)


def _oops(conn, e):
    traceback.print_exc()
    if conn.in_transaction:
        conn.rollback()
    return 500, {"error": f"{MOVE_FAIL}: {str(e) or e.__class__.__name__}"}


def _bubble(conn, iid, sid, text, fids):
    """글 칸의 글을 옮긴 자리에 설 행 → (코드, 응답, 행 번호)."""
    import sessionchat
    try:
        return 200, {"did": "cancel"}, tracker.add_session_chat(conn, iid, sid, sessionchat.new_mid(), "socket", text, fids,
                                                                state="withdrawn")
    except Exception as e:  # noqa: BLE001
        return (*_oops(conn, e), None)


def _leave(conn, iid, row, w):
    """옮길 글을 여기서 놓는다 → (코드, 응답) — 200 이면 `did`·`late`, 아니면 아무것도 안 바뀌었다. 놓다가 예외가 나면 자취를 보고
    가른다 — 놓은 뒤에 난 것이면 놓은 것이다."""
    try:
        old = _traces(conn, row)
    except Exception as e:  # noqa: BLE001
        return _oops(conn, e)
    try:
        code, obj = let_go(conn, iid, row, w, how="move")
        return code, {"did": obj["did"], "late": obj["late"] if obj["did"] == "copy" else ""} if code == 200 else obj
    except Exception as e:  # noqa: BLE001
        err = _oops(conn, e)
    try:
        did = _since(old, _traces(conn, row))
    except Exception as e:  # noqa: BLE001 — 놓았는지 모른다. 글을 잃지 않는 쪽으로: 보내고, 여기는 못 세웠다고 말한다
        _oops(conn, e)
        did = "copy"
    return (200, {"did": did}) if did else err


def _leave_prev(conn, row, prev, w):
    """이미 옮긴 글을 또 옮긴다 — 앞서 옮긴 대화의 글 `prev`(지워졌으면 None)를 거둔다 → `_leave` 와 같은 답. 이미 넘어갔으면
    `late="moved"` 다."""
    try:
        did = _did(conn, row)
        gone = prev is None or _drop_back(conn, prev, w)
        now = None if gone else _moved_row(conn, row)
        return 200, {"did": did, "late": "moved" if now is not None and _dest_st(now) != "lost" else ""}
    except Exception as e:  # noqa: BLE001
        return _oops(conn, e)


def _point(conn, here, there):
    """여기 말풍선에 「옮겼다」를 적는다. 여기를 놓은 뒤라 못 적어도 옮긴 것은 옮긴 것이다."""
    try:
        tracker.set_session_chat_fate(conn, here, "move", there)
    except sqlite3.Error as e:
        _oops(conn, e)


# ── 옮길 곳 ───────────────────────────────────────────────────────────────────

def _live(conn, agents, registry):
    """산 세션이 묶인 이슈 → `{번호: 2 나를 기다림 | 1 작업 중 | 0 쉬는 중}`. 등록부를 못 읽었으면 살아 있는 목록으로 살았나만 본다."""
    import sessguard
    import sessionchat
    if registry is None:
        up = {key: 0 for a in (agents or {}).values() if a.get("pid") for key in (a.get("id"), a.get("sid")) if key}
    else:
        up = {}
        for r in registry:
            rank = 2 if r.get("status") == "waiting" else 1 if sessionchat.turn_busy(r.get("status")) else 0
            for key in (r.get("bg"), r.get("sid")):
                if key:
                    up[key] = max(rank, up.get(key, 0))
    out = {}
    marks = ",".join("?" * len(sessguard.BOUND_ORIGINS))
    for iid, bg, sid in conn.execute(f"SELECT issue_id, bg_id, claude_sid FROM issue_session WHERE origin IN ({marks})",
                                     sessguard.BOUND_ORIGINS):
        got = [up[k] for k in (bg, sid) if k and k in up]
        if got:
            out[iid] = max(*got, out.get(iid, 0))
    return out


def dests(conn, *, agents, registry, q="", here=0, now=None):
    """옮길 곳의 목록(설계 4.6) → `{"rows": [{"iid", "name", "word", "kind": "sec"|"talk"}], "found": 줄이 있나}`. 읽기만 한다. `word` 는
    `쉬는 중`·`작업 중`·`꺼짐`. 찾는 말 `q` 가 비면 여덟 줄 — 열린 조수, 나를 기다리거나 도는 대화, 최근에 내가 글을 보낸 이슈·대화·지원
    차례다. 있으면 열린 이슈와 대화를 번호·제목으로 거른다(번호가 꼭 맞는 줄이 앞). 닫힌 이슈, 임시 조수, `here`(지금 보는 대화), 받을 세션이 없는 이슈는 뺀다.
    `now` 는 안 쓴다."""
    import secretary
    import share_page
    issues = share_page._issues(conn)
    mine = set(tracker.talk_ids(conn, here)) if here else set()
    bound = {r[0] for r in conn.execute("SELECT DISTINCT issue_id FROM issue_session WHERE claude_sid<>'' OR bg_id<>''")}
    rows = {i: r for i, r in issues.items() if not r["done"] and i not in mine and i in bound}
    live = _live(conn, agents, registry)

    def newest(items):
        return sorted(items, key=lambda r: (r["at"], r["updated"], r["id"]), reverse=True)
    q = (q or "").strip()
    if q:
        m = share_page._ADDR_RE.fullmatch(q)
        hit = newest(r for r in rows.values() if tracker.filter_match(q, r["title"], ids=(r["id"], *r["olds"])))
        hit.sort(key=lambda r: not (m and m[1] in map(str, (r["id"], *r["olds"]))))       # 안정 정렬
        picked = hit[:share_page.FIND_MAX]
    else:
        seen = [r for r in rows.values() if not r["arch"]]
        picked = [rows[s["id"]] for s in secretary.open_all(conn) if s["id"] in rows]
        picked += sorted(newest(r for r in seen if live.get(r["id"], 0) > 0), key=lambda r: -live[r["id"]])
        picked += newest(r for r in seen if r["at"])
        picked = list({r["id"]: r for r in picked}.values())[:DESTS_MAX]
    out = [{"iid": r["id"], "name": _dest_name(r["id"], r["title"], sec=r["k"] == "sec", chat=r["chat"]),
            "word": "꺼짐" if r["id"] not in live else "작업 중" if live[r["id"]] else "쉬는 중",
            "kind": "sec" if r["k"] == "sec" else "talk"} for r in picked]
    return {"rows": out, "found": bool(out)}


def asked(conn, iid, row, late=""):
    """답을 못 받은 취소나 다시 쓰기가 어떻게 됐나(`ask=1`) → (코드, 응답). 읽기만 한다 — 취소도 멈춤도 빼라는 글도 새로 안 한다: 처음 요청이
    안 닿았으면 그 글이 연 턴이 몇 시간 뒤까지 돌고 있을 수 있다. 글은 이미 거둔 글일 때만 싣는다. 그 밖은 `did` 에 이미 한 일(멈춤, 빼라는
    글)이나 빈 값을, `state` 에 지금 상태를 적는다. 옮긴 글은 거둔 행이어도 글이 다른 대화에 있어 안 싣는다. 처음 요청이 아직 돌고 있으면
    끝나길 기다린다."""
    import chathold
    with _moving(iid, row["mid"]), chathold.lock(iid):
        row = tracker.session_chat_row(conn, iid, row["id"]) or row
        if row["state"] == "withdrawn" and row["fate"] != "move":
            code, obj = _out(conn, row, "cancel")
            return code, {**obj, "state": row["state"]}
        obj = {"ok": True, "did": "", "late": "", "text": "", "files": [], "swap": "", "state": row["state"]}
        if row["fate"] == "move":
            return 200, {**obj, "late": "moved", "moved": moved_of(conn, row)}
        if row["fate"] == "stop" or (row["fate"] == "drop" and _drop_lives(conn, row)):
            return 200, {**obj, "did": row["fate"], "late": late}
        return 200, obj


def act(conn, iid, op, fields, w, *, files=()):
    """말풍선의 조작 한 번 → (코드, 응답). `mine/move` 는 `move`(파일은 `files`)이고, 그 밖의 폼은 `mid`(+ `undo` 의 `how=all`, 화면이 그리던 그림 `saw=undo|stop`). 답은
    `{"ok", "did": "cancel"|"stop"|"drop"|"copy"|"", "late": ""|"read"|"answered", "text", "files", "swap"}` — `did` 가 빈 값이면
    아무것도 안 했다(답이 끝났다). 취소와 다시 쓰기의 `ask=1` 은 누름이 아니라 물음이다(`asked`)."""
    import sessionchat
    if op == "mine/move":
        return move(conn, iid, fields, list(files), w)
    row = find(conn, iid, sessionchat._one(fields, "mid"))
    if row is None:
        return 404, {"error": NO_ROW}
    iid = row["issue_id"]                          # 올리기 전 번호의 글이면 그 번호다
    late = "read" if sessionchat._one(fields, "saw") == "undo" else ""
    if sessionchat._one(fields, "ask") == "1":
        return asked(conn, iid, row, late)
    if op == "mine/undo" and sessionchat._one(fields, "how") == "all":
        return stop_all(conn, iid, row, w)
    return let_go(conn, iid, row, w, how=op.split("/")[1], late=late)
