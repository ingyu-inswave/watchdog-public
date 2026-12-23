"""세션 기록(JSONL) 행 표본 — 2026-09-30 버리는 세션 실측 모양(이슈 #807 spec 4절)."""
import json
import os

SID = "11111111-2222-4333-8444-555555555555"
MID = "c1a2b3c4d"
HEAD = f"[관제소 이슈 #7 대화 {MID} · 사용자가 보냄 · 2026-09-30 11:30]"
PEER_NOTE = ("\n\nThis came from another Claude session — not typed by your user, but very "
             "likely working on their behalf.")


def T(s):
    return f"2026-09-30T02:20:{s:02d}.000Z"


def user(text, ts="2026-09-30T02:20:00.000Z"):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}}


def peer(text, ts="2026-09-30T02:21:49.162Z"):
    return {"type": "user", "isMeta": True, "timestamp": ts,
            "origin": {"kind": "peer", "from": "unknown", "verifiedPeerPid": 1},
            "message": {"role": "user",
                        "content": f"Another Claude session sent a message:\n{text}{PEER_NOTE}"}}


def queued(text, ts="2026-09-30T02:25:37.630Z", kind="peer"):
    return {"type": "attachment", "timestamp": ts,
            "attachment": {"type": "queued_command", "prompt": text, "commandMode": "prompt",
                           "origin": {"kind": kind}}}


def answer(text, ts="2026-09-30T02:21:51.000Z", usage=None, model=None):
    """usage 는 실제 기록처럼 `input_tokens`·`cache_creation_input_tokens`·`cache_read_input_tokens` 를 담은 dict."""
    row = {"type": "assistant", "timestamp": ts,
           "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": ""},
                                                         {"type": "text", "text": text}]}}
    if usage is not None:
        row["message"]["usage"] = usage
    if model is not None:
        row["message"]["model"] = model
    return row


def tool_use(name, tid="toolu_1", inp=None, ts="2026-09-30T02:25:19.000Z"):
    return {"type": "assistant", "timestamp": ts,
            "message": {"role": "assistant",
                        "content": [{"type": "tool_use", "id": tid, "name": name,
                                     "input": inp or {"command": "python3 -c 1"}}]}}


def tool_result(tid="toolu_1", text="(Bash completed with no output)",
                ts="2026-09-30T02:26:00.000Z", error=False, images=()):
    """도구 결과 행 — `error` 면 `is_error`(권한 거절·카드 마감 deny 는 실데이터에서 `is_error: true` 다).
    `images` 는 (media_type, base64) 쌍 — 있으면 `content` 가 글 블록 + 그림 블록 목록이 된다."""
    b = {"type": "tool_result", "tool_use_id": tid, "content": text}
    if images:
        b["content"] = [{"type": "text", "text": text}] + [
            {"type": "image", "source": {"type": "base64", "media_type": m, "data": d}} for m, d in images]
    if error:
        b["is_error"] = True
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": [b]}}


def info(text, ts="2026-09-30T02:22:47.000Z"):
    return {"type": "system", "subtype": "informational", "content": text, "timestamp": ts}


HELD = "Held peer message — from an unidentified session [verified pid 3740029]; preview: «x» — not delivered to Claude (1 held)."
RELEASED = "Released 1 held cross-session message to Claude's queue (you approved it)."


def turn_end(ts="2026-09-30T02:22:51.000Z", ms=100, uuid=""):
    r = {"type": "system", "subtype": "turn_duration", "durationMs": ms, "timestamp": ts}
    if uuid:
        r["uuid"] = uuid
    return r


def queue_op(op, content="", ts="2026-09-30T02:21:49.054Z", reason=""):
    r = {"type": "queue-operation", "operation": op, "content": content, "timestamp": ts}
    if reason:
        r["reason"] = reason
    return r


def cost_state(cost=0.1):
    """세션 프로세스가 끝날 때 CLI 가 쓰는 행(실측 — 끄기마다 둘, timestamp 없음)."""
    return {"type": "cost-state", "sessionId": "s", "totalCostUSD": cost, "startTime": 1795715247469}


def driver_note(text, ts=T(0), uuid=""):
    """구동기가 턴 밖에서 한 말(이슈 #20637) — Claude 의 기록에는 없는 줄이다."""
    return {"type": "system", "subtype": "driver_note", "content": text, "timestamp": ts, "uuid": uuid or f"n-{ts}"}


def turn_user(text, pid, ti=1, pi=1, kind="human", ts=T(0), uuid="", meta=False, origin=None):
    """한 턴의 첫 user 행 — 턴 표지(`promptId`·`turnPromptId`·`turnPosition`)와 출처(`origin`)를 싣는다."""
    r = {"type": "user", "timestamp": ts, "uuid": uuid or f"u-{pid}-{ti}", "promptId": pid, "turnPromptId": pid,
         "turnPosition": {"promptIndex": pi, "turnIndex": ti}, "origin": {"kind": kind, **(origin or {})},
         "message": {"role": "user", "content": text}}
    if meta:
        r["isMeta"] = True
    return r


def peer_turn(text, pid, ti=1, ts=T(0), origin=None):
    """다른 세션이 보낸 턴의 첫 행 — 본문을 두르고 `isMeta`."""
    return turn_user(f"Another Claude session sent a message:\n{text}{PEER_NOTE}", pid, ti, kind="peer", ts=ts,
                     meta=True, origin=origin or {"from": "unknown", "verifiedPeerPid": 1})


def note_turn(pid, ts=T(0)):
    """백그라운드 작업 끝 알림이 연 턴의 첫 행 — 세션이 이 글에 답한다."""
    return turn_user("<task-notification>\n<task-id>a6cd</task-id>\n<status>completed</status>\n</task-notification>", pid,
                     kind="task-notification", ts=ts, origin={"producer": "session-task"})


def recorded_note(pid, ts=T(0)):
    """기록에만 남는 알림 두 행(실측 2.1.352, 이슈 #20544) — subagent 의 보고를 이미 글로 받은 세션에 CLI 가 턴 끝 줄 뒤에 적는다. 턴을
    열지 않고 답도 없다. 여는 알림(`note_turn`)과 다른 것은 `queueTranscriptOnly` 다."""
    mark = {"rowSource": "recorded", "queueSkipAttachments": True, "queueTranscriptOnly": True}
    rem = {"type": "user", "timestamp": ts, "uuid": f"r-{pid}", "promptId": pid, "isMeta": True, "turnCompanion": True, **mark,
           "message": {"role": "user", "content": "<system-reminder>\n<tools-used-before-summary>SubagentHandback</tools-used-before-summary>\n"
                                                  "</system-reminder>"}}
    note = {**note_turn(pid, ts), **mark}
    for k in ("turnPromptId", "turnPosition"):
        note.pop(k)
    return [rem, note]


def subagent(root, sid, aid, rows, *, desc="d", finished=None):
    """`<root>/<sid>/subagents/agent-<aid>.jsonl`(행마다 `isSidechain`)과 `.meta.json` 을 쓴다 → jsonl 경로."""
    d = os.path.join(str(root), sid, "subagents")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"agent-{aid}.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        f.write(lines([dict(r, isSidechain=True) for r in rows]))
    meta = {"description": desc, "toolUseId": f"toolu_{aid}"}
    if finished is not None:
        meta["finished"] = finished
    with open(os.path.join(d, f"agent-{aid}.meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    return path


def shell(tid, ts, *, cmd="python3 -m pytest -q", desc="시험", out=""):
    """백그라운드로 띄운 명령의 두 행(호출과 결과) — 결과 행의 `toolUseResult` 가 작업 번호와 출력 자리를 싣는다(이슈 #20124)."""
    res = {"stdout": "", "stderr": "", "interrupted": False, "backgroundTaskId": tid, "backgroundOutputPath": out}
    return [tool_use("Bash", "toolu_" + tid, {"command": cmd, "description": desc, "run_in_background": True}, ts=ts),
            dict(tool_result("toolu_" + tid, f"Command running in background with ID: {tid}", ts=ts), toolUseResult=res)]


def task_note(tid, ts, status="completed", summary=""):
    """백그라운드 작업의 끝 알림 — 본 기록의 큐 행이다."""
    return queue_op("enqueue", f"<task-notification>\n<task-id>{tid}</task-id>\n<status>{status}</status>\n"
                               f"<summary>{summary}</summary>\n</task-notification>", ts=ts)


def lines(rows):
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
