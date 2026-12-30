"""OpenCode 의 메시지를 관제소의 기록 줄로 옮긴다(이슈 #20637). 줄의 꼴은 `driver` 머리말 「기록의 줄」이고 읽는 쪽은 `transcript` 다.

**같은 목록은 늘 같은 줄이 된다.** 줄의 uuid 와 시각은 메시지의 id 와 시각에서 나온다. 그래서 파일을 새로 만들어도 같고, 도는 동안에는
뒤에 붙기만 한다(읽는 쪽이 읽은 자리를 기억한다). 뒤에 붙기만 하려면 줄은 더 바뀌지 않을 때 써야 한다:
- 답 글은 그 뒤에 다른 블록이 섰거나 메시지가 끝났을 때 쓴다.
- 도구 호출은 입력이 다 온 때(도는 중) 쓰고, 결과는 끝난 때 따로 쓴다. 나란히 돈 도구의 결과는 끝난 차례다.
- 토큰은 메시지가 끝나야 나온다. 마지막 블록이 글이면 그 줄에 싣고, 도구면 블록이 빈 답 줄을 하나 더 써서 싣는다.
- 턴의 끝은 OpenCode 의 `idle` 이나 다음 글이 왔을 때 쓴다.

턴을 가르는 법. OpenCode 는 줄에 선 글과 하위 일꾼의 결과를 `idle` 없이 이어 돌린다. 앞의 답이 다 끝난 뒤(`finish` 가 `tool-calls` 가
아니다) 온 글은 새 턴이고, 도구를 부르는 사이에 온 글은 같은 턴이다. 서버가 죽어 끊긴 턴은 다음 글이 올 때 OpenCode 가 그 답을
`aborted` 로 닫는다. 이때는 끝 줄을 쓰지 않는다 — 새 턴이 열리면서 `transcript` 가 앞 턴을 끊긴 턴으로 읽는다.

API 세션에는 터미널이 없다(이슈 #20643). 첫 글(세션을 띄운 글) 뒤에 받은 글은 모두 관제소가 넣은 것이라 `CONSOLE` 로 적는다 — Claude
세션이 관제소의 글을 받을 때와 같은 꼴(`peer`, 이름 「관제소」)이라 화면이 「터미널에서 친 글」이나 내 글로 칠하지 않는다. 사람이 대화에서
보낸 글은 표지(`transcript.MARK_RE`)로 먼저 가려 그대로 내 글이다.

감독이 모델에게 한 말(`NOTES`, 이슈 #20643)은 `synthetic` 메시지로 들어오고 `metadata` 의 `NOTE_KEY` 칸으로 가린다. 모델이 읽은 글은 싣지
않고 짧은 한 줄만 `DRIVER_NOTE` 로 적는다. 사람이 쓴 글로 보이지 않고 턴도 열지 않는다. 물음을 되돌린 말(`ask`)은 앞의 `idle` 을 지나 같은
턴을 잇는다. 앞에서 끝내면 화면에 끝난 턴과 물음 없는 새 턴이 따로 선다. 줄은 뒤에 붙기만 하므로, 감독은 되돌릴지 정하기 전에는 끝 줄을
쓰지 않는다(`sync` 의 `waiting`).
"""
import contextlib
import datetime
import json
import os
import re
import sys
import tempfile
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
_WD = os.path.dirname(os.path.dirname(HERE))
if _WD not in sys.path:
    sys.path.insert(0, _WD)

import transcript  # noqa: E402

_NS = uuid.UUID("6f0b1c52-20c6-4f37-9a3e-206370206370")
CONSOLE = {"kind": "peer", "name": "관제소"}       # 띄운 글 뒤에 받은 글의 `origin`
# OpenCode 의 도구 → (Claude 의 이름, {칸: Claude 의 칸}). 표에 없는 칸이 오면 이름과 입력을 그대로 둔다 — 화면은 Claude 의 이름이면
# 아는 칸만 그리므로, 옮기면 그 칸이 안 보인다(예: `shell` 의 `workdir`)
TOOLS = {
    "shell": ("Bash", {"command": "command", "description": "description", "timeout": "timeout", "background": "run_in_background"}),
    "read": ("Read", {"path": "file_path", "offset": "offset", "limit": "limit"}),
    "write": ("Write", {"path": "file_path", "content": "content"}),
    "edit": ("Edit", {"path": "file_path", "oldString": "old_string", "newString": "new_string", "replaceAll": "replace_all"}),
    "grep": ("Grep", {"pattern": "pattern", "path": "path", "include": "glob"}),
    "glob": ("Glob", {"pattern": "pattern", "path": "path"}),
    "subagent": (transcript.AGENT_TOOL, {"agent": "subagent_type", "description": "description", "prompt": "prompt", "model": "model"}),
    "skill": (transcript.SKILL_TOOL, {"id": "skill"}),
}
# 적으나 안 적으나 같은 값 — 옮길 칸이 없어도 버려도 된다
_NOOP = {("grep", "literal"): False, ("grep", "caseSensitive"): True, ("glob", "hidden"): False}
NOTE_KEY = "watchdog"
NOTES = {"ask": "관제소가 세션을 한 번 되돌렸다. 대화 글로만 물어서 결정 카드로 올리라고 했다.",
         "ctx": "관제소가 세션에 말했다. 맥락이 정한 선을 넘었으니 하던 일을 마무리하고 넘기라고 했다."}
_READ_HEAD = re.compile(r"Read file .*, lines \d+-\d+.*\n")
_READ_LINE = re.compile(r"^(\d+): ", re.M)
_DATA_IMAGE = re.compile(r"data:(image/[\w.+-]+);base64,([A-Za-z0-9+/=]+)\Z")


def tool_use_id(message_id, call_id):
    """기록의 도구 호출 id. 모델이 붙인 호출 id 는 답마다 되풀이될 수 있어(`call_0`) 메시지 id 와 묶는다."""
    return "toolu_" + uuid.uuid5(_NS, f"{message_id}\n{call_id}").hex


def tool_call(name, inp, cwd):
    """OpenCode 의 도구 이름과 입력 → 화면이 아는 이름과 입력. 꼭 맞게 옮길 수 없으면 그대로."""
    inp = inp if isinstance(inp, dict) else {}
    if name not in TOOLS:
        return name, inp
    to, keys = TOOLS[name]
    out = {}
    for k, v in inp.items():
        if (name, k) in _NOOP and v is _NOOP[name, k]:
            continue
        if name == "shell" and k == "workdir" and isinstance(v, str) and _abs(v, cwd) == os.path.normpath(cwd):
            continue
        if k not in keys:
            return name, inp
        out[keys[k]] = _abs(v, cwd) if k == "path" and isinstance(v, str) else v
    return to, out


def _abs(path, cwd):
    return path if path.startswith("~") else os.path.normpath(os.path.join(cwd, path))


def _iso(ms):
    d = datetime.datetime.fromtimestamp(ms // 1000, datetime.timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ms % 1000:03d}Z"


def _ms(obj, *keys):
    """`time` 칸에서 먼저 있는 시각(정수 밀리초), 없으면 None."""
    t = obj.get("time")
    for k in keys:
        v = t.get(k) if isinstance(t, dict) else None
        if isinstance(v, (int, float)) and 0 < v < 1e14:
            return int(v)
    return None


def _dict(v):
    return v if isinstance(v, dict) else {}


def _str(v):
    return v if isinstance(v, str) else ""


def _blocks(obj):
    c = obj.get("content")
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


def _usage(tokens):
    """→ Claude 꼴의 `usage`, 센 것이 없으면 None(제 셈을 안 주는 서버가 있다)."""
    t = _dict(tokens)
    c = _dict(t.get("cache"))
    inp, out, think, read, write = (int(v) if isinstance(v, (int, float)) and 0 <= v < 1e12 else 0 for v in
                                    (t.get("input"), t.get("output"), t.get("reasoning"), c.get("read"), c.get("write")))
    if not inp + out + think + read + write:
        return None
    # OpenCode 는 생각에 쓴 토큰을 답의 토큰에서 빼고 적는다. Claude 의 `output_tokens` 에는 들어 있다
    return {"input_tokens": inp, "cache_creation_input_tokens": write, "cache_read_input_tokens": read, "output_tokens": out + think}


def note_kind(m):
    """감독이 넣은 말이면 그 갈래(`NOTES` 의 이름), 아니면 빈 글. 상자가 흉내 낼 수 있으니 화면에는 정해 둔 글만 낸다."""
    kind = _dict(m.get("metadata")).get(NOTE_KEY) if m.get("type") == "synthetic" else None
    return kind if isinstance(kind, str) and kind in NOTES else ""


def answer_text(m):
    """답 메시지의 글."""
    return "\n".join(_str(b.get("text")) for b in _blocks(m) if b.get("type") == "text")


def size(messages):
    """지금 맥락의 토큰 수 — 토큰을 센 마지막 답이 읽은 것과 쓴 것을 더한다. 센 답이 없거나 그 뒤에 대화를 줄였으면 모른다(None)."""
    for m in reversed(messages):
        if m.get("type") == "compaction" and m.get("status") != "failed":
            return None
        usage = _usage(m.get("tokens")) if m.get("type") == "assistant" else None
        if usage:
            return sum(usage.values())
    return None


def least(messages):
    """토큰을 센 답들의 크기 가운데 가장 작은 것. 없으면 None. 선 이상이면 첫 답부터 한 번도 선 밑에 있은 적이 없는 세션이다."""
    return min((sum(u.values()) for m in messages if m.get("type") == "assistant" and (u := _usage(m.get("tokens")))), default=None)


def repeated(messages, n):
    """마지막 턴이 같은 도구를 같은 입력으로 `n` 번 잇달아 부르는 중이면 그 (도구, 입력), 아니면 None. OpenCode 의 이름과 칸 그대로다.
    사이에 선 글은 끊지 않고, 결과가 달라도 같은 호출이다. 입력이 아직 다 안 온 호출은 세지 않는다."""
    calls = []
    for m in reversed(messages):
        if m.get("type") in ("user", "idle"):
            break
        for b in reversed(_blocks(m) if m.get("type") == "assistant" else ()):
            state = _dict(b.get("state"))
            if b.get("type") != "tool" or state.get("status") not in ("running", "completed", "error"):
                continue
            calls.append((_str(b.get("name")), _dict(state.get("input"))))
            if calls[-1][0] != calls[0][0] or json.dumps(calls[-1][1], sort_keys=True) != json.dumps(calls[0][1], sort_keys=True):
                return None
            if len(calls) == n:
                return calls[0]
    return None


def shrink_fails(messages):
    """대화를 줄이는 요약이 마지막으로 된 뒤 잇달아 진 수. OpenCode 는 요약 하나 안에서 스스로 한 번 더 시킨다. 여기 하나는 둘 다 진 것이다."""
    n = 0
    for m in reversed(messages):
        if m.get("type") == "compaction":
            if m.get("status") == "completed":
                break
            n += m.get("status") == "failed"
    return n


def _result(name, state):
    """끝난 도구의 결과 → (`content`, 실패인가)."""
    parts = _blocks(state)
    text = "\n".join(_str(p.get("text")).rstrip("\n") for p in parts if p.get("type") == "text")
    if state.get("status") == "error":
        return "\n".join(x for x in (text, _str(_dict(state.get("error")).get("message"))) if x), True
    if name == "read" and _READ_HEAD.match(text):
        # 화면은 「번호, 탭, 줄」을 파일의 줄로 칠한다. 머리 줄을 두면 한 줄짜리 파일이 맨글로 떨어진다
        text = _READ_LINE.sub("\\1\t", text.split("\n", 1)[1])
    images = []
    for p in parts:
        if p.get("type") == "file":
            m = _DATA_IMAGE.match(_str(p.get("uri")))
            if m:
                images.append({"type": "image", "source": {"type": "base64", "media_type": m[1], "data": m[2]}})
            else:
                text += f"\n[파일 {_str(p.get('name')) or '이름 없음'} ({_str(p.get('mime'))})]"
    code = _dict(state.get("metadata")).get("exit")
    failed = name == "shell" and isinstance(code, int) and code != 0      # Claude 도 0 이 아닌 종료 코드를 실패로 적는다
    return ([{"type": "text", "text": text}, *images] if images else text), failed


class _Turn:
    """열린 턴 — `last` 는 그 턴의 마지막 답 메시지."""

    def __init__(self, prompt, start):
        self.prompt, self.start, self.last = prompt, start, None

    def answered(self):
        """마지막 답이 다 끝났으면 그 끝난 시각, 아니면 None."""
        m = self.last
        done = _ms(m, "completed") if m else None
        return done if done is not None and not m.get("error") and m.get("finish") != "tool-calls" else None

    def cut(self):
        """서버가 죽어 끊겼나. 모델 서버의 오류로 다시 부르는 중인 답은 아니다."""
        m = self.last
        return m is not None and (_ms(m, "completed") is None or _dict(m.get("error")).get("type") == "aborted")


class _Lines:
    """메시지 목록 → 기록 줄."""

    def __init__(self, sid, cwd, model_name):
        self.sid, self.cwd, self.model = sid, cwd, model_name
        self.rows, self.turn, self.first = [], None, True

    def uid(self, *key):
        return str(uuid.uuid5(_NS, "\n".join((self.sid, *map(str, key)))))

    def add(self, kind, ms, *key, **cells):
        self.rows.append({"type": kind, "uuid": self.uid(*key), "timestamp": _iso(ms), "sessionId": self.sid, "cwd": self.cwd,
                          "isSidechain": False, **cells})

    def end(self, ms, mid):
        self.add("system", ms, mid, "end", subtype="turn_duration", durationMs=max(0, ms - self.turn.start))
        self.turn = None

    def message(self, m):
        at = _ms(m, "created")
        kind = m.get("type")
        if at is None:
            return
        if kind == "user":
            self.got(m, at, {"kind": "human"} if self.first else CONSOLE)
        elif said := note_kind(m):
            self.add("system", at, m["id"], "note", subtype=transcript.DRIVER_NOTE, content=NOTES[said])
        elif kind == "synthetic":
            self.got(m, at, {"kind": "task-notification"})
        elif kind == "assistant":
            self.answer(m, at)
        elif kind == "compaction":
            self.compaction(m, at)
        elif kind == "idle":
            self.idle(m, at)

    def got(self, m, at, origin):
        """받은 글과 하위 일꾼·뒤로 보낸 명령의 결과. 띄운 글이 아닌 것은 사람이 친 글로 안 보이게 `isMeta` 를 단다(Claude 의 `peer` 줄과 같다)."""
        mid = m["id"]
        if self.turn:
            done = self.turn.answered()
            if done is not None:
                self.end(done, self.turn.last["id"])
            elif self.turn.cut():
                self.turn = None
        if self.turn is None:
            self.turn = _Turn(self.uid(mid, "prompt"), at)
        cells = {}
        if origin["kind"] != "human":
            cells["isMeta"] = True
        elif self.first:
            cells["turnPosition"] = {"promptIndex": 1, "turnIndex": 1}      # 세션을 띄운 글이라는 표지
            self.first = False
        self.add("user", at, mid, "text", promptId=self.turn.prompt, turnPromptId=self.turn.prompt, origin=origin,
                 message={"role": "user", "content": _str(m.get("text"))}, **cells)

    def say(self, m, at, key, content, *, done=False):
        msg = {"id": m["id"], "type": "message", "role": "assistant", "model": _str(_dict(m.get("model")).get("id")) or self.model,
               "content": content, "stop_reason": None}
        if done:
            msg["stop_reason"] = "tool_use" if m.get("finish") == "tool-calls" else "end_turn"
            usage = _usage(m.get("tokens"))
            if usage:
                msg["usage"] = usage
        self.add("assistant", at, m["id"], key, message=msg)

    def answer(self, m, at):
        if self.turn is None:
            self.turn = _Turn("", at)
        self.turn.last = m
        done = _ms(m, "completed")
        blocks = _blocks(m)
        results = []               # 아직 안 쓴 결과 [(끝난 때, 자리, 호출 id, content, 실패)]

        def flush(until=None):
            results.sort(key=lambda r: r[:2])
            while results and (until is None or results[0][0] <= until):
                t, i, tid, content, bad = results.pop(0)
                self.add("user", t, m["id"], i, "result",
                         message={"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": content, "is_error": bad}]})

        told = False               # 토큰을 실은 줄을 썼나
        for i, b in enumerate(blocks):
            more = blocks[i + 1] if i + 1 < len(blocks) else None
            if b.get("type") == "text":
                if more is None and done is None:
                    break
                if not _str(b.get("text")).strip():
                    continue
                t = done if more is None else _ms(more, "created") or at
                flush(t)
                told = more is None
                self.say(m, t, i, [{"type": "text", "text": b["text"]}], done=told)
            elif b.get("type") == "tool":
                state = _dict(b.get("state"))
                if state.get("status") not in ("running", "completed", "error"):
                    break
                t = _ms(b, "ran", "created") or at
                flush(t)
                name = _str(b.get("name"))
                tid = tool_use_id(m["id"], b.get("id"))
                shown, inp = tool_call(name, state.get("input"), self.cwd)
                self.say(m, t, i, [{"type": "tool_use", "id": tid, "name": shown, "input": inp}])
                if state["status"] != "running":
                    results.append((_ms(b, "completed") or done or t, i, tid, *_result(name, state)))
        flush()
        if done is not None and not told and _usage(m.get("tokens")):
            self.say(m, done, "usage", [], done=True)

    def compaction(self, m, at):
        """자동 요약. 요약 글은 모델이 읽을 것이라 받은 글로 적지 않고 `system` 줄에 둔다."""
        why = "manual" if m.get("reason") == "manual" else "auto"
        if m.get("status") == "completed":
            self.add("system", at, m["id"], "compact", subtype="compact_boundary", content="Conversation compacted",
                     compactMetadata={"trigger": why, "preTokens": sum(v for k, v in (_usage(m.get("tokens")) or {}).items() if k != "output_tokens")},
                     summary=_str(m.get("summary")))
        elif m.get("status") == "failed":
            self.add("system", at, m["id"], "compact", subtype="informational", level="warning",
                     content="긴 대화를 줄이지 못했다: " + _str(_dict(m.get("error")).get("message")))

    def idle(self, m, at):
        if self.turn is None:                 # 글 없이 돈 일(손으로 부른 요약)
            return
        if m.get("outcome") == "interrupted":
            tool = self.turn.last and any(b.get("type") == "tool" for b in _blocks(self.turn.last))
            self.add("user", at, m["id"], "interrupt", message={"role": "user", "content": [
                {"type": "text", "text": transcript.INTERRUPT_HEAD + (" for tool use]" if tool else "]")}]})
            self.turn = None
            return
        if m.get("outcome") == "failed":
            e = _dict(m.get("error"))
            code = e.get("status")
            ours = '"apirun_relay"' in _str(_dict(e.get("response")).get("body"))       # 중계가 스스로 낸 오류다. 그 코드는 추론 서버의 것이 아니다
            text = "턴이 실패했다: " + (_str(e.get("message")) or _str(e.get("type")) or "까닭을 말하지 않았다") + (
                f" (HTTP {code})" if isinstance(code, int) and not ours else "")
            self.add("assistant", at, m["id"], "error", isApiErrorMessage=True, message={
                "id": m["id"], "type": "message", "role": "assistant", "model": transcript.SYNTHETIC,
                "content": [{"type": "text", "text": text}], "stop_reason": "stop_sequence"})
        self.end(at, m["id"])


def lines(messages, *, sid, cwd, model_name):
    """메시지 목록 → 기록 줄(dict)들."""
    b = _Lines(sid, cwd, model_name)
    for i, m in enumerate(messages):
        if m.get("type") == "idle" and m.get("outcome") == "succeeded":
            # 다음 턴을 기다리던 다른 말이 되돌린 말보다 먼저 읽힐 수 있다
            after = next((k for k in map(note_kind, messages[i + 1:i + 1 + len(NOTES)]) if k != "ctx"), "")
            if after == "ask":
                continue                      # 되돌린 턴이다. 이어 돈 끝에서 닫는다
        b.message(m)
    return b.rows


def _ended(rows):
    """마지막 턴이 닫혔나."""
    for row in reversed(rows):
        if row["type"] == "user":
            c = row["message"]["content"]
            return isinstance(c, list) and str(_dict(c[0] if c else {}).get("text") or "").startswith(transcript.INTERRUPT_HEAD)
        if row["type"] == "assistant" or row.get("subtype") == "turn_duration":
            return row["type"] == "system"
    return False


def final_answer(path):
    """기록의 마지막 턴이 끝까지 간 턴이면 그 마지막 답의 글(없으면 빈 글), 끝나지 않았거나 끊겼으면 None. 도구를 부르고 만 답은 마지막 답이 아니다."""
    try:
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(ln) for ln in f]
    except (OSError, ValueError):
        return None
    while rows and rows[-1].get("subtype") == transcript.DRIVER_NOTE:
        rows.pop()
    if not rows or rows.pop().get("subtype") != "turn_duration":
        return None
    mid, texts = "", []
    for r in reversed(rows):
        if r["type"] == "system" and r.get("subtype") == "turn_duration" or r["type"] == "user" and isinstance(r["message"]["content"], str):
            break
        if r["type"] != "assistant" or r.get("isApiErrorMessage"):
            continue
        if mid and r["message"]["id"] != mid:
            break
        mid = r["message"]["id"]
        for b in r["message"]["content"]:
            if b["type"] != "text":
                return ""
            texts.insert(0, b["text"])
    return "\n".join(texts)


class Recorder:
    """세션 하나의 기록 파일. 쓰는 쪽은 하나라고 본다."""

    def __init__(self, path, *, sid, cwd, model_name):
        self.path, self._who = path, {"sid": sid, "cwd": cwd, "model_name": model_name}
        self.last_outcome = ""     # 마지막 턴이 끝난 꼴: succeeded·failed·interrupted, 도는 중이거나 모르면 빈 글
        self.count = 0             # 마지막으로 옮긴 파일의 줄 수
        self._last = None          # 앞서 옮긴 (메시지들, waiting, notes)와 그때 파일의 도장

    def sync(self, messages, *, active=False, waiting=False, notes=()):
        """메시지를 파일에 옮긴다 → 파일이 바뀌었나. 앞부분이 같으면 뒤에 붙이고, 다르면 새로 만들어 바꿔 끼운다.
        목록이 비면 파일을 건드리지 않는다 — 서버의 저장이 사라졌다고 기록까지 지우지 않는다.

        `notes` 는 메시지에 없는 일(모델 서버의 오류가 이어진다)을 적은 `(줄 자리, 밀리초, 글)` 목록이다. 줄 자리는 그것을 처음 적을 때
        파일의 줄 수(`count`)라, 같은 목록을 다시 주면 같은 파일이 된다. 턴이 끝난 뒤의 말은 답이 아니라 `DRIVER_NOTE` 줄로 적는다. 답으로
        적으면 기록을 읽는 쪽이 새 턴이 도는 것으로, 세션이 끝난 뒤에는 끊긴 것으로 본다."""
        tail = next((m for m in reversed(messages) if m.get("type") in ("user", "synthetic", "assistant", "compaction", "idle")), {})
        out = tail.get("outcome") if tail.get("type") == "idle" and not active else ""
        self.last_outcome = out if out in ("succeeded", "failed", "interrupted") else ""
        if not messages or self._last == (messages, waiting, list(notes), self._stamp()):
            return False
        rows = lines(messages, **self._who)
        for at, ms, text in notes:
            rows.insert(at, self._note(ms, text, after=_ended(rows[:at])))
        raw = [json.dumps(r, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace") + b"\n" for r in rows]
        new, old = b"".join(raw), self._read()
        if waiting and rows and rows[-1].get("subtype") == "turn_duration" and new != old:
            new = b"".join(raw[:-1])          # 권한 답을 기다리는 동안에는 턴의 끝을 적지 않는다. 이미 적은 끝은 지우지 않는다
        if new != (old or b""):
            if old is not None and new.startswith(old):
                with open(self.path, "ab") as f:
                    f.write(new[len(old):])
            else:
                self._replace(new)
        self.count = new.count(b"\n")
        self._last = (messages, waiting, list(notes), self._stamp())
        return new != (old or b"")

    def _note(self, ms, text, after):
        b = _Lines(self._who["sid"], self._who["cwd"], self._who["model_name"])
        if after:
            b.add("system", ms, "note", ms, subtype=transcript.DRIVER_NOTE, content=text)
            return b.rows[0]
        b.add("assistant", ms, "note", ms, isApiErrorMessage=True, message={
            "id": f"note_{ms}", "type": "message", "role": "assistant", "model": transcript.SYNTHETIC,
            "content": [{"type": "text", "text": text}], "stop_reason": None})
        return b.rows[0]

    def _stamp(self):
        try:
            st = os.stat(self.path)
        except FileNotFoundError:
            return None
        return st.st_ino, st.st_size, st.st_mtime_ns

    def _read(self):
        try:
            with open(self.path, "rb") as f:
                return f.read()
        except FileNotFoundError:
            return None

    def _replace(self, data):
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), prefix=".new-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, self.path)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)
            raise
