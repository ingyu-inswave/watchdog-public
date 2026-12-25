"""bgtasks — 세션이 띄워 지금 도는 백그라운드 작업(명령, 지켜보기, 하위 에이전트)을 세션 기록에서 읽는다(이슈 #20124).

정본은 본 기록(`<세션>.jsonl`)과 하위 기록(`<세션>/subagents/agent-*.jsonl`)이고 읽기만 한다. 화면 글은 짓지 않는다.

- 시작: 명령은 결과 행의 `toolUseResult.backgroundTaskId`(시간 초과나 글 전달로 뒤로 넘어간 Bash 도 같다), 지켜보기는 `Monitor`
  결과의 `taskId`(할 일 도구도 `taskId` 를 남겨 도구 이름으로 가른다), 하위 에이전트는 `agent-*.meta.json` 이다.
- 끝: 본 기록 `queue-operation` 의 `<task-notification>` 에서 `<status>` 가 선 것, `TaskStop` 결과, 앞에서 부른 `Agent` 의 결과다.
  하위 에이전트가 띄운 명령의 끝 알림도 본 기록에 온다. **알림이 없거나 `<status>` 가 없는 끝이 둘 있다** — 시한이 찬 지켜보기는
  「[Monitor expired after …」 글만 남고, Esc 로 끊긴 하위 에이전트는 제 기록 마지막 행에만 남는다.
- 시작과 끝이 멀어(p99 4.4MB) 꼬리만으로는 시작을 놓친다. 처음 한 번 통째로 훑고 그 뒤는 늘어난 바이트만 읽는다.
- 강제로 죽은 프로세스의 작업은 끝이 안 남으므로, 이 프로세스가 선 때(`started_at`)보다 먼저 시작한 작업은 시작도 끝도 버린다."""
import codecs
import collections
import os
import re
import stat
import threading
import time
import zlib

import mirror
import transcript

FILES_MAX = 256                    # 기억하는 기록 파일 수 — 넘으면 오래 안 본 세션부터 통째로 버린다
USES_MAX = 256                     # 파일마다 결과를 기다리는 Bash 호출 — 결과는 곧 와서 오래된 것은 버려도 된다
ENDS_MAX = 20
NAME_MAX = 120
DOING_MAX = 160
STATUSES = ("completed", "failed", "killed", "stopped")
WAIT = "wait"                      # 끝이 아닌 사건 — 하위 에이전트가 자기 작업을 기다리며 턴을 닫았다
WAIT_TEXT = "is waiting on its own background work"
EXPIRED_HEAD = "[Monitor expired after"
NOTE_HEAD = "<task-notification"
_CALL_KEYS = (b'"Bash"', b'"Monitor"', b'"Agent"', b'"TaskStop"', b'"run_in_background"')
_WATCHED = ("Monitor", "Agent", "TaskStop")
_ID_RE = re.compile(r"<task-id>(.*?)</task-id>", re.S)
_STATUS_RE = re.compile(r"<status>\s*(.*?)\s*</status>", re.S)
_SUMMARY_RE = re.compile(r"<summary>(.*?)</summary>", re.S)
_BODY_RE = re.compile(r"<(?:result|event)>")
_CODE_RE = re.compile(r"\bexit (?:code )?(-?\d+)")


def _str(v):
    return v if isinstance(v, str) else ""


def _content(row):
    m = row.get("message")
    c = m.get("content") if isinstance(m, dict) else None
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


class _File:
    """기록 파일 하나에서 읽은 것 — 읽은 자리와 그때까지의 시작 표·사건 표."""

    def __init__(self, ino):
        self.ino = ino
        self.pos = 0
        self.first = None          # 첫 행의 시각
        self.uses = {}             # 호출 번호 → (도구 이름, 입력, 시각) — 결과를 기다리는 것
        self.watch = set()         # `_WATCHED` 호출 번호(바이트)
        self.starts = {}           # 작업 번호 → 시작
        self.events = {}           # 작업 번호 → [(시각, 상태 또는 WAIT, 코드)]
        self.calls = {}            # `Agent` 호출 번호 → 부른 시각
        self.results = {}          # `Agent` 호출 번호 → (시각, 상태, None) — 띄웠다는 결과는 안 담는다

    def read(self, path):
        with open(path, "rb") as f:
            f.seek(self.pos)
            for line in f:
                if not line.endswith(b"\n"):
                    break                                # 쓰는 중인 줄 — 다음에 처음부터 읽는다
                self.pos += len(line)
                if self._hit(line):
                    for row in transcript._rows((line,)):
                        self._row(row)

    def _hit(self, line):
        """JSON 으로 풀 줄인가. 기록의 태반은 그림이 든 결과 줄이라 줄마다 찾는 글을 줄인다 — 도구 이름은 호출 줄에서만 찾는다.
        `Agent`·`Monitor`·`TaskStop` 의 결과 줄에는 도구 이름이 없어 호출 번호로 건진다."""
        return (self.first is None or b"backgroundTaskId" in line or b"<task-notification" in line
                or (b'"tool_use"' in line and any(k in line for k in _CALL_KEYS))
                or (bool(self.watch) and b'"tool_use_id"' in line and any(w in line for w in self.watch)))

    def _row(self, row):
        at = transcript._ms(row.get("timestamp"))
        if at is None:
            return
        if self.first is None:
            self.first = at
        kind = row.get("type")
        if kind == "assistant":
            for b in _content(row):
                if b.get("type") == "tool_use" and isinstance(b.get("id"), str):
                    self._use(b["id"], _str(b.get("name")), b.get("input"), at)
        elif kind == "user":
            for b in _content(row):
                if b.get("type") == "tool_result" and isinstance(b.get("tool_use_id"), str):
                    self._result(b["tool_use_id"], row.get("toolUseResult"), at)
        elif kind == "queue-operation" and row.get("operation") == "enqueue":
            self._note(_str(row.get("content")).lstrip(), at)

    def _use(self, uid, name, inp, at):
        while len(self.uses) >= USES_MAX:
            self.uses.pop(next(iter(self.uses)))
        if name in _WATCHED:
            self.watch.add(uid.encode())
        if name == "Agent":
            self.calls[uid] = at
            inp = None                                   # 맡긴 글은 길다 — 상세가 호출 번호로 찾는다
        self.uses[uid] = (name, inp if isinstance(inp, dict) else {}, at)

    def _result(self, uid, res, at):
        self.watch.discard(uid.encode())
        name, inp, t0 = self.uses.pop(uid, ("", {}, at))
        got = res if isinstance(res, dict) else {}
        if uid in self.calls:
            if got.get("status") != "async_launched" and not got.get("isAsync"):
                how = "completed" if got else "failed" if _str(res).startswith("Error") else "stopped"
                self.results[uid] = (at, how, None)
        elif name == "TaskStop":
            self._event(got.get("task_id"), at, "stopped", None)
        elif name == "Monitor":
            self._start(got.get("taskId"), "monitor", name, inp, t0, "")
        else:
            self._start(got.get("backgroundTaskId"), "shell" if name == "Bash" else "other", name, inp, t0,
                        _str(got.get("backgroundOutputPath")))

    def _start(self, tid, kind, tool, inp, t0, out):
        if not isinstance(tid, str) or not tid:
            return
        cmd, desc = _str(inp.get("command")), _str(inp.get("description")).strip()
        short = name_of(cmd)
        self.starts[tid] = {"kind": kind, "name": (desc or short or tool)[:NAME_MAX], "mono": bool(short) and not desc,
                            "brief": short if desc else "", "t0": t0, "cmd": cmd, "out": out}

    def _note(self, text, at):
        if not text.startswith(NOTE_HEAD):
            return
        cut = _BODY_RE.search(text)                      # 결과와 사건 글은 남의 글이라 그 안의 태그는 안 본다
        head, body = (text[:cut.start()], text[cut.end():]) if cut else (text, "")
        st, sm = _STATUS_RE.search(head), _SUMMARY_RE.search(head)
        tail = sm.group(1).rsplit('"', 1)[-1] if sm else ""      # 따옴표 안은 사람이 쓴 설명이다
        code = None
        if WAIT_TEXT in tail:
            how = WAIT
        elif st and st.group(1) in STATUSES:
            how = st.group(1)
            m = _CODE_RE.search(tail)
            code = int(m.group(1)) if m else None
        elif not st and body.lstrip().startswith(EXPIRED_HEAD):
            how = "stopped"
        else:
            return
        for tid in _ID_RE.findall(head):
            self._event(tid.strip(), at, how, code)

    def _event(self, tid, at, how, code):
        if isinstance(tid, str) and tid:
            self.events.setdefault(tid, []).append((at, how, code))


class _Sess:
    def __init__(self):
        self.lock = threading.Lock()
        self.files = {}            # 경로 → _File
        self.waiting = ()          # 마지막 표에서 자기 작업을 기다리던 하위 에이전트의 (번호, 기록 경로)


_LOCK = threading.Lock()           # `_SESS` 몫 — 읽는 동안은 세션마다의 잠금만 쥔다
_SESS = collections.OrderedDict()  # 본 기록 경로 → _Sess, 최근에 본 것이 뒤


def _session(path):
    with _LOCK:
        s = _SESS.setdefault(path, _Sess())
        _SESS.move_to_end(path)
        return s


def _trim(path):
    """기억한 파일이 상한을 넘으면 오래 안 본 세션부터 버린다. 지금 본 세션은 남긴다 — 버리면 부를 때마다 처음부터 읽는다."""
    with _LOCK:
        n = sum(len(s.files) for s in _SESS.values())
        for k in [k for k in _SESS if k != path]:
            if n <= FILES_MAX:
                break
            n -= len(_SESS.pop(k).files)


def _scan(sess, path, newer=None):
    """늘어난 만큼 읽은 `_File`. 못 읽거나 `newer`(epoch 밀리초) 뒤로 안 쓴 파일이면 None."""
    try:
        st = os.stat(path)
        if newer is not None and st.st_mtime_ns / 1e6 <= newer:
            return None
        f = sess.files.get(path)
        if f is None or f.ino != st.st_ino or st.st_size < f.pos:
            f = sess.files[path] = _File(st.st_ino)
        if st.st_size > f.pos:
            f.read(path)
        return f
    except OSError:
        return None


def _metas(path):
    """`<세션>/subagents/` 의 하위 에이전트 → `{번호: (meta, 기록 경로, meta 경로)}`."""
    d = os.path.join(os.path.splitext(path)[0], "subagents")
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return {}
    out = {}
    for n in names:
        if n.startswith("agent-") and n.endswith(".meta.json"):
            mp = os.path.join(d, n)
            meta = transcript._meta_of(mp)
            if meta is not None:
                out[n[len("agent-"):-len(".meta.json")]] = (meta, mp[:-len(".meta.json")] + ".jsonl", mp)
    return out


def _desc(meta):
    return _str(meta.get("description")).strip() or _str(meta.get("agentType"))


def _mtime(*paths):
    for p in paths:
        try:
            return os.stat(p).st_mtime
        except OSError:
            continue
    return 0.0


def _last_talk(rows, default):
    """꼬리 행에서 마지막으로 주고받은 시각(epoch 밀리초). 마지막 줄이 꼬리보다 커 행을 못 읽었으면 `default`."""
    return max((transcript._ms(r.get("timestamp")) or 0 for r in rows if r.get("type") in ("user", "assistant")), default=default)


def _agent_state(meta, jp, mp, events):
    """하위 에이전트 하나가 사는지 → `(사나, 끝 또는 None, 꼬리 행, 기다린다는 알림 뒤로 조용한가)`.
    meta 의 `finished` 만으로는 못 가른다 — 자기 작업을 기다리는 것은 참인 채 살아 있고, 멈춘 것은 영영 안 선다."""
    last = max(events, key=lambda e: e[0], default=None)
    waits = last is not None and last[1] == WAIT
    end = None if last is None or waits else {"status": last[1], "code": last[2], "at": last[0]}
    if meta.get("finished") is True and not waits and not meta.get("stoppedByUser"):
        return False, end or {"status": "completed", "code": None, "at": int(_mtime(jp, mp) * 1000)}, [], False
    mt = _mtime(jp) * 1000
    if end and mt <= end["at"]:
        return False, end, [], False
    rows = transcript.tail_rows(jp, transcript.SUB_TAIL_BYTES)
    still = last is not None and _last_talk(rows, mt - 1000) <= last[0]
    if not still:
        end = None                                       # 끝보다 늦은 행이 있으면 다시 이어 띄운 것이라 앞 회의 끝은 안 쓴다
    if meta.get("stoppedByUser"):
        return False, end or {"status": "stopped", "code": None, "at": int(_mtime(jp, mp) * 1000)}, [], False
    talk = [r for r in rows if r.get("type") in ("user", "assistant")]
    if talk and talk[-1]["type"] == "user" and any(b.get("type") == "text" and _str(b.get("text")).startswith(transcript.INTERRUPT_HEAD)
                                                   for b in _content(talk[-1])):
        return False, end or {"status": "stopped", "code": None, "at": transcript._ms(talk[-1].get("timestamp")) or int(mt)}, [], False
    if end:
        return False, end, [], False
    return True, None, rows, waits and still


def _depth(tasks, aid):
    """하위 에이전트가 몇 겹 속인가. 부모가 표에 없거나 돌고 돌면 거기서 멈춘다."""
    seen = set()
    while aid in tasks and aid not in seen:
        seen.add(aid)
        aid = tasks[aid]["by"]
    return len(seen)


def _unwoken(kids, dead):
    """자기 작업을 기다리며 선 하위 에이전트를 아무도 안 깨우나 → 그 끝 또는 None. 명령이 끝나면 곧 깨어나지만(실제 기록
    76건, 최대 1초) 마지막 작업이 시한이 찬 지켜보기면 안 깨어난다(7건 모두, 네 시간 넘게 남은 것도 있다). 중단된 작업도 같게 본다.
    기다리던 하위 에이전트가 그렇게 선 것(`dead`)이어도 같다. 틀려서 깨어나면 기록에 행이 늘어 이 판정에 안 오므로 다시 실린다."""
    if not kids or any(k["live"] for k in kids):
        return None
    last = max(kids, key=lambda k: k["end"]["at"] if k["end"] else 0)
    if last["end"] and (last["kind"] == "monitor" or last["id"] in dead or last["end"]["status"] in ("killed", "stopped")):
        return {"status": "completed", "code": None, "at": last["end"]["at"]}
    return None


def _turn_end(rows):
    """하위 기록의 마지막 말이 턴의 끝이면 그 시각(epoch 밀리초), 아니거나 못 읽으면 None(판단 10)."""
    last = next((r for r in reversed(rows) if r.get("type") in ("user", "assistant")), None)
    if last is None or last["type"] != "assistant" or any(b.get("type") == "tool_use" for b in _content(last)):
        return None
    m = last.get("message")
    if not isinstance(m, dict) or m.get("stop_reason") in (None, "", "tool_use", "pause_turn"):
        return None
    return transcript._ms(last.get("timestamp"))


def _table(path, started_at):
    """이 프로세스가 띄운 작업 전부 → `({번호: 작업}, subs)`. 작업은 `running` 의 item 칸에 `cmd·out·prompt_id·jsonl·end·live` 를 더한 것."""
    sess = _session(path)
    with sess.lock:
        metas = _metas(path)
        files = {None: _scan(sess, path)}
        for aid, (_meta, jp, _mp) in metas.items():
            files[aid] = _scan(sess, jp, started_at)
        files = {k: f for k, f in files.items() if f is not None}

        def events(tid):
            return [e for f in files.values() for e in f.events.get(tid, ())]

        tasks = {}
        # 갈라 띄운 하위 에이전트의 기록은 부모의 행을 베껴 시작한다 — 나중에 봐서 부모의 명령이 부모에게 남게 한다
        for aid in sorted(files, key=lambda a: a is not None and bool(metas[a][0].get("isFork"))):
            for tid, s in files[aid].starts.items():
                if tid in tasks or s["t0"] < started_at:
                    continue
                e = min(events(tid), key=lambda x: x[0], default=None)
                tasks[tid] = {"id": tid, "type": "", "doing": "", "wait": None, "by": aid, "byname": _desc(metas[aid][0]) if aid else "",
                              "prompt_id": "", "jsonl": "", "live": e is None,
                              "end": {"status": e[1], "code": e[2], "at": e[0]} if e else None, **s}
        subs, turn, waiting, check = [], {}, [], {}

        def show(aid, rows):
            """산 하위 에이전트의 꼬리 행에서 지금 하는 일, 턴의 끝, `subs` 를 채운다."""
            meta, jp, mp = metas[aid]
            tools = transcript.open_tools(rows, sidechain=True)
            if tools:
                tasks[aid]["doing"] = f"{tools[-1]['name']} {transcript.tool_gist(tools[-1]['name'], tools[-1]['input'])}".strip()[:DOING_MAX]
            else:
                turn[aid] = _turn_end(rows)
            if meta.get("finished") is True:
                waiting.append((aid, jp))
            subs.append({"id": aid, "desc": _desc(meta), "tool": transcript.open_tool_at(rows, sidechain=True), "tools": tools,
                         "mtime": _mtime(jp, mp)})

        for aid, (meta, jp, mp) in metas.items():
            by, uid = _str(meta.get("parentAgentId")) or None, _str(meta.get("toolUseId"))
            parent, own = files.get(by), files.get(aid)
            t0 = next((f.calls[uid] for f in (parent, own) if f and uid in f.calls), None)
            if t0 is None:
                t0 = own.first if own and own.first else None if os.path.exists(jp) else int(_mtime(mp) * 1000)
            if t0 is None or t0 < started_at:
                continue
            ev = events(aid)
            if parent and uid in parent.results:         # 부모 기록의 결과만 — 갈라 띄운 것은 제 기록에도 「that fork is you」 결과가 있다
                ev.append(parent.results[uid])
            live, end, rows, quiet = _agent_state(meta, jp, mp, ev)
            tasks[aid] = {"id": aid, "kind": "agent", "name": (_desc(meta) or "Agent")[:NAME_MAX], "mono": False, "brief": "", "t0": t0,
                          "by": by, "byname": _desc(metas[by][0]) if by in metas else "", "type": _str(meta.get("agentType")),
                          "doing": "", "wait": None, "cmd": "", "out": "", "prompt_id": uid, "jsonl": jp, "live": live, "end": end}
            if live:
                show(aid, rows)
            if quiet or (not live and meta.get("finished") is True and not meta.get("stoppedByUser")):
                check[aid] = max((e[0] for e in ev), default=-1)
        kids, dead = collections.defaultdict(list), set()
        for t in tasks.values():
            kids[t["by"]].append(t)
        for aid in sorted(check, key=lambda a: _depth(tasks, a), reverse=True):      # 속부터 — 겉의 판정이 속의 것에 달렸다
            t = tasks[aid]
            if t["live"]:
                end = _unwoken(kids[aid], dead)
                if end:
                    t.update(live=False, end=end)
                    dead.add(aid)
            elif any(k["live"] for k in kids[aid]):
                # `finished` 는 알림보다 먼저 선다. 마지막 말 뒤로 온 알림이 없고 띄운 작업이 돌면 「기다린다」는 알림이 올 차례다
                rows = transcript.tail_rows(t["jsonl"], transcript.SUB_TAIL_BYTES)
                if _last_talk(rows, 0) > check[aid]:
                    t.update(live=True, end=None)
                    show(aid, rows)
        subs = [s for s in subs if s["id"] not in dead]
        owners = {t["by"] for t in tasks.values() if t["live"]}
        for aid, at in turn.items():
            if aid in owners and tasks[aid]["live"]:
                tasks[aid]["wait"] = at
        sess.waiting = tuple(waiting)
    _trim(path)
    return tasks, sorted(subs, key=lambda s: s["mtime"], reverse=True)


_ITEM = ("id", "kind", "name", "mono", "brief", "t0", "by", "byname", "type", "doing", "wait")


def running(path, started_at):
    """지금 도는 작업 → `{"items", "ends", "subs"}`. `path` 가 없거나 `started_at`(epoch 밀리초)이 거짓이면 None(모른다).
    `items` 는 시작 순이고 명령 전문과 출력 자리는 없다(`find` 가 준다). `ends` 는 최근 끝 `ENDS_MAX` 건의 `{status, code, at}`.
    `subs` 는 `transcript.subagents` 와 같은 꼴이되 산 것만이라 `transcript.signal` 에 그대로 넣는다."""
    if not path or not started_at:
        return None
    tasks, subs = _table(path, started_at)
    ends = sorted((t for t in tasks.values() if t["end"]), key=lambda t: t["end"]["at"], reverse=True)[:ENDS_MAX]
    return {"items": [{k: t[k] for k in _ITEM} for t in sorted(tasks.values(), key=lambda t: (t["t0"], t["id"])) if t["live"]],
            "ends": {t["id"]: t["end"] for t in ends}, "subs": subs}


def find(path, started_at, tid):
    """도는 것이든 끝난 것이든 이 프로세스의 작업 하나 → item 의 칸에 `cmd`(명령 전문), `out`(기록에 적힌 출력 자리), `prompt_id`(띄운
    호출 번호), `jsonl`(하위 기록), `end`(`ends` 의 상한에 안 걸리는 끝, 도는 중이면 None), `sid`(세션 번호)를 더한 dict. 없으면 None."""
    if not path or not started_at:
        return None
    t = _table(path, started_at)[0].get(tid)
    return None if t is None else {**{k: v for k, v in t.items() if k != "live"}, "sid": os.path.splitext(os.path.basename(path))[0]}


def wait_stamp(path):
    """마지막 표에서 자기 작업을 기다리던 하위 에이전트 기록의 `((번호, mtime_ns, 크기), …)`. stat 만 한다 — 그런 것은 meta 가
    `finished` 라 `transcript.subagent_stamp` 에 안 들고, 깨어나 쓰기 시작해도 화면 도장이 안 움직인다."""
    with _LOCK:
        s = _SESS.get(path)
    out = []
    for aid, jp in s.waiting if s else ():
        try:
            st = os.stat(jp)
        except OSError:
            continue
        out.append((aid, st.st_mtime_ns, st.st_size))
    return tuple(out)


# ── 작업 하나의 상세(설계 4절) ──

TMP_ROOT = f"/tmp/claude-{os.getuid()}"    # Claude 임시 폴더 — 출력은 `<여기>/<프로젝트>/<세션>/tasks/<번호>.output`. 시험이 바꾼다
OUT_BYTES = 16 * 1024
OUT_LINES = 200
RECENT_MAX = 5
WIDE_TAIL_BYTES = 1024 * 1024              # 꼬리에 말도 도구도 없을 때 — 그림을 읽은 결과 한 행이 꼬리보다 크다
_PROMPTS = {}                              # 하위 기록 경로 → 맡긴 글. 본 기록을 훑어 찾으므로 한 번만 한다
_PROMPTS_MAX = 64
# OSC(창 제목, 링크), CSI(색, 커서), 그 밖의 ESC 글자열(글자 집합 고르기)
_ANSI_RE = re.compile(r"\x1b\][^\x07\x1b\n]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*(?:[@-~]|\Z)|\x1b[ -/]*[0-~]")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_UTF8_REST = bytes(range(0x80, 0xc0))      # 여러 바이트 글자의 둘째 바이트부터


def _open_at(sid, name, path, top=None):
    """`path` 의 실제 자리가 `<top>/<프로젝트>/<sid>/tasks/<name>`(`top` 의 기본은 `TMP_ROOT`)인 보통 파일이면 연 fd, 아니면 None. 자리를 본 뒤 여는 사이에
    링크로 바뀌어도 안 따라가게, 뿌리부터 한 칸씩 앞 폴더의 fd 에서 링크를 안 따라가며 열고 보통 파일인지는 연 fd 로 본다."""
    fd = None
    try:
        root = os.path.realpath(top or TMP_ROOT)
        parts = os.path.relpath(os.path.realpath(path), root).split(os.sep)
        if len(parts) != 4 or parts[0] == os.pardir or parts[1:] != [sid, "tasks", name]:
            return None
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        for i, part in enumerate(parts):
            # 관(FIFO)이면 쓰는 쪽을 기다리며 서므로 `O_NONBLOCK`
            up, fd = fd, os.open(part, os.O_RDONLY | os.O_NOFOLLOW | (os.O_NONBLOCK if i == 3 else os.O_DIRECTORY), dir_fd=fd)
            os.close(up)
        if stat.S_ISREG(os.fstat(fd).st_mode):
            out, fd = fd, None
            return out
    except (OSError, ValueError):
        pass
    finally:
        if fd is not None:
            os.close(fd)
    return None


def _open_out(task):
    """작업의 출력 파일 fd 또는 None. 기록에 자리가 없으면(지켜보기) 세션 번호로 찾는다 — 워크트리로 옮긴 세션은 임시 폴더의 프로젝트
    이름이 기록 폴더의 이름과 다르다. 이 PC 에 없으면 다른 PC 의 거울에서 찾는다(이슈 #20676)."""
    name = task["id"] + ".output"
    paths = [task["out"]]
    if not task["out"]:
        paths = [p for p in _under(TMP_ROOT, task["sid"], "tasks", name) if os.path.lexists(p)]
    fd = next((fd for fd in (_open_at(task["sid"], name, p) for p in paths) if fd is not None), None)
    if fd is not None:
        return fd
    return next((fd for top in _far_tmps(task["sid"]) for p in _under(top, task["sid"], "tasks", name)
                 if (fd := _open_at(task["sid"], name, p, top)) is not None), None)


def _under(top, *parts):
    """`<top>/<프로젝트>/<parts…>` 들, 프로젝트 이름 순. `top` 을 못 읽으면 빈 목록."""
    try:
        return [os.path.join(top, d, *parts) for d in sorted(os.listdir(top))]
    except OSError:
        return []


def _far_tmps(sid):
    """다른 PC 의 거울에서 작업 출력이 있는 자리들(`<거울>/<PC>/tasks`, 그 아래는 `TMP_ROOT` 와 같은 꼴). 이 PC 에서 도는 세션이면 없다."""
    try:
        tops = [os.path.join(mirror.root(), pc, "tasks") for pc in mirror.pcs() if pc != mirror.LOOP]
    except mirror.Unreadable:
        return []
    if tops:
        import sessguard        # 함수 안 — 다른 PC 가 있을 때만 쓴다
        tops = [] if sessguard.alive_here(sid) else tops
    return tops


def _has_tmp(sid):
    return any(os.path.isdir(p) for p in _under(TMP_ROOT, sid)) or any(os.path.isdir(p) for top in _far_tmps(sid) for p in _under(top, sid))


def _out_text(raw, mid):
    """출력 끝부분의 바이트 → `(글, 줄 수로 더 잘랐나)`. `mid` 면 앞이 잘렸고 첫 바이트는 자른 자리 바로 앞의 것이다."""
    if mid:
        rest = raw.partition(b"\n")[2]
        raw = rest if rest.strip() else raw[1:].lstrip(_UTF8_REST)        # 한 줄뿐이면 잘린 채로 준다
    text = codecs.getincrementaldecoder("utf-8")("replace").decode(raw)  # 끝의 덜 쓴 글자는 뺀다
    lines = _ANSI_RE.sub("", text).removesuffix("\n").split("\n")
    # 진행 줄은 CR 로 제자리에 덮어쓴다 — 마지막 조각이 터미널에 보이는 것이다
    return "\n".join(_CTRL_RE.sub("", x.rstrip("\r").rsplit("\r", 1)[-1]) for x in lines[-OUT_LINES:]), len(lines) > OUT_LINES


def _out_of(task):
    """→ `(out 칸 또는 None, 판 표시 재료)`. 지켜보기의 파일은 첫 줄을 쓸 때 생긴다 — 세션의 임시 폴더가 이 컴퓨터나 거울에 있으면 없는 파일은
    아직 아무것도 안 찍은 것이다."""
    fd = _open_out(task)
    if fd is None:
        quiet = task["kind"] == "monitor" and not task["out"] and _has_tmp(task["sid"])
        return ({"text": "", "cut": False, "mt": task["t0"]} if quiet else None), ()
    with os.fdopen(fd, "rb") as f:
        try:
            st = os.fstat(fd)
            at = max(0, st.st_size - OUT_BYTES)
            f.seek(max(0, at - 1))
            text, cut = _out_text(f.read(st.st_size - f.tell()), at > 0)
        except OSError:
            return None, ()
    return {"text": text, "cut": at > 0 or cut, "mt": st.st_mtime_ns // 10**6}, (st.st_mtime_ns, st.st_size)


def _text(row):
    m = row.get("message")
    c = m.get("content") if isinstance(m, dict) else None
    return c if isinstance(c, str) else "\n".join(_str(b.get("text")) for b in _content(row) if b.get("type") == "text")


def _call_prompt(path, uid):
    """기록에서 호출 번호 `uid` 인 `Agent` 호출의 맡긴 글. 없으면 빈 글."""
    key = uid.encode()
    try:
        with open(path, "rb") as f:
            for line in f:
                if key in line and b'"tool_use"' in line:
                    for row in transcript._rows((line,)):
                        for b in _content(row):
                            if b.get("type") == "tool_use" and b.get("id") == uid and isinstance(b.get("input"), dict):
                                return _str(b["input"].get("prompt"))
    except OSError:
        pass
    return ""


def _first_text(path):
    try:
        with open(path, "rb") as f:
            for line in f:
                for row in transcript._rows((line,)):
                    if row.get("type") == "user":
                        return _text(row)
    except OSError:
        pass
    return ""


def _prompt_of(task):
    jp = task["jsonl"]
    if jp not in _PROMPTS:
        d = os.path.dirname(jp)
        caller = os.path.join(d, f"agent-{task['by']}.jsonl") if task["by"] else os.path.dirname(d) + ".jsonl"
        text = (_call_prompt(caller, task["prompt_id"]) if task["prompt_id"] else "") or _first_text(jp)
        if not text:
            return ""                                    # 기록이 아직 없다 — 다음에 다시 찾는다
        if len(_PROMPTS) >= _PROMPTS_MAX:
            _PROMPTS.clear()
        _PROMPTS[jp] = text
        return text
    return _PROMPTS.get(jp, "")


def _agent_of(task):
    """→ `(agent 칸, 판 표시 재료)`. 막 떠서 기록이 아직 없으면 마지막 움직임은 시작한 때다."""
    try:
        st = os.stat(task["jsonl"])
        mt, key = st.st_mtime_ns // 10**6, (st.st_mtime_ns, st.st_size)
    except OSError:
        mt, key = task["t0"], ()
    for n in (transcript.SUB_TAIL_BYTES, WIDE_TAIL_BYTES):
        rows = transcript.tail_rows(task["jsonl"], n)
        say = next((x for x in (_text(r).strip() for r in reversed(rows) if r.get("type") == "assistant") if x), "")
        uses = transcript._tool_uses(rows, True)[0]
        if say or uses:
            break
    recent = [[u["name"], transcript.tool_gist(u["name"], u["input"]), transcript._ms(u["ts"])] for u in uses[:-RECENT_MAX - 1:-1]]
    return {"mt": mt, "doing": task["doing"], "wait": task["wait"], "say": say, "recent": recent, "prompt": _prompt_of(task)}, key


def detail(task, ends=None):
    """작업 하나(`find` 결과)의 상세 → `{v, now, id, kind, cmd, to, out, miss, agent, end}`(시각은 epoch 밀리초). `out` 은
    `{text, cut, mt}` — 출력 끝 `OUT_LINES` 줄 또는 `OUT_BYTES` 가운데 작은 쪽이고, 파일을 못 열면 None 에 `miss` 가 참이다. 하위 에이전트는
    `out` 대신 `agent` 가 선다. 명령이 출력을 돌린 파일(`to`)은 이름만 주고 안 연다(판단 15). `v` 는 내용이 바뀌었나를 가르는 판 표시다.
    끝은 `task["end"]` 이고 없으면 `ends`(`running` 의 것)에서 찾는다."""
    end = task["end"] or (ends or {}).get(task["id"])
    out = agent = None
    if task["kind"] == "agent":
        agent, key = _agent_of(task)
    else:
        out, key = _out_of(task)
    # `doing` 은 파일을 재기 전에 읽은 것이라 판 표시에 넣는다 — 그 사이에 행이 붙으면 새 크기에 옛 글이 실려 다음 물음이 304 로 끝난다
    doing = zlib.crc32(task["doing"].encode("utf-8", "surrogatepass")) if task["doing"] else ""
    return {"v": ".".join(str(x) for x in (*key, task["wait"] or "", doing, *((end["status"], end["code"]) if end else ()))),
            "now": int(time.time() * 1000), "id": task["id"], "kind": task["kind"], "cmd": task["cmd"], "to": out_to(task["cmd"]),
            "out": out, "miss": agent is None and out is None, "agent": agent, "end": end}


# ── 설명 없는 명령의 이름(판단 4) — 시안 `src/model.js` 의 `nameOf`·`outTo` 를 옮겼다 ──
# 금방 끝나는 앞 조각(cd·mkdir·sed …)과 앞에 붙은 환경변수·timeout 을 걷고, 출력 돌리기(> |) 앞에서 자르고, 긴 경로는 파일 이름만 남긴다.

_QUICK_RE = re.compile(r"(cd|mkdir|rm|cp|mv|ln|touch|chmod|export|unset|set|source|\.|date|echo|printf|sed|pwd|ls|test|\[|true|:)")
_LOOP_RE = re.compile(r"(for|while|until|if)\b", re.A)
_HERE_RE = re.compile(r"<<-?\s*['\"]?\w+['\"]?", re.A)
# 뒤보기는 같은 낱말 안에서 거듭 시작하지 않게 한다 — 없으면 긴 한 낱말에서 길이의 제곱으로 늘어진다
_PATH_RE = re.compile(r"(?:~|(?<![\w.@+$-])[\w.@+$-]*)(?:/[\w.@+-]+)+", re.A)
_ENV_RE = re.compile(r"[A-Za-z_]\w*=(\"[^\"]*\"|'[^']*'|\$\([^)]*\)|\S*)\s*", re.A)
_LEAD_RE = re.compile(r"(timeout\s+\S+|nohup|exec|time|sudo)\s+")
_OUT_RE = re.compile(r"(?:^|\s|&)>>?\s*(?!&)(\S+)")


def _outside(s):
    """따옴표와 괄호 밖의 글자 → `(자리, 글자)`. 안 닫힌 따옴표는 끝까지 안이다."""
    q, d = "", 0
    for i, c in enumerate(s):
        if q:
            if c == q:
                q = ""
        elif c in "\"'":
            q = c
        else:
            d += (c == "(") - (c == ")")
            if not d:
                yield i, c


def _split(line):
    """따옴표·괄호 밖의 `;` 와 `&&` 에서 가른다."""
    out, at = [], 0
    for i, c in _outside(line):
        if i < at:
            continue
        if c == ";" or line.startswith("&&", i):
            out.append(line[at:i])
            at = i + (1 if c == ";" else 2)
    out.append(line[at:])
    return [x.strip() for x in out if x.strip()]


def _cut_out(s):
    """따옴표·괄호 밖의 첫 `>` 나 `|` 앞까지."""
    i = next((i for i, c in _outside(s) if c in ">|"), None)
    return s if i is None else re.sub(r"\s[12&]$", "", s[:i]).strip()


def _short(s):
    return _PATH_RE.sub(lambda m: m.group(0).rsplit("/", 1)[-1], s)


def _bare(s):
    while True:
        was = s
        for rx in (_ENV_RE, _LEAD_RE):
            m = rx.match(s)
            s = s[m.end():] if m else s
        if s == was:
            return s


def name_of(cmd):
    """명령에서 지은 이름(`NAME_MAX` 자까지). 안 풀리면 명령 첫 줄이다."""
    lines = _str(cmd).strip().split("\n")
    first = lines[0]
    if _LOOP_RE.match(first):
        return _short(first)[:NAME_MAX]
    here = _HERE_RE.search(first)
    segs = [_bare(s) for s in _split(first[:here.start()] if here else first)]
    pick = next((s for s in segs if s and not _QUICK_RE.fullmatch(s.split()[0])), "") or (segs[-1] if segs else "") or first
    pick = _short(_cut_out(pick)) or first
    if here and len(lines) > 1 and lines[1]:
        pick = re.sub(r"\s+-$", "", pick) + " · " + lines[1].strip()
    return pick[:NAME_MAX]


def out_to(cmd):
    """명령이 출력을 돌린 파일 이름. 안 돌렸거나 `/dev/null` 이면 빈 글."""
    m = _OUT_RE.search(_str(cmd).split("\n")[0])
    return m.group(1).rsplit("/", 1)[-1].strip("\"';)") if m and "/dev/null" not in m.group(1) else ""
