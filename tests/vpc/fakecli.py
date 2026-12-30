"""명령줄로 뜨는 가짜 `claude` — 가상 PC 의 `~/.local/bin/claude` 가 이것을 부른다(이슈 #20676 판 4). 등록부, 잡 상태, 기록의 꼴은 `fakeclaude` 와 같다.

    claude --bg [옵션…] --name N 글        claude --bg --resume <번호> 글        claude stop <id8>        claude agents --json [--all]
    claude plugin …                        claude --term --name N 글 (터미널에서 연 세션 노릇)

세션은 소켓을 듣는 프로세스 하나다. 온 글을 기록에 적고 글 안의 `>>` 줄만 도구로 돌린다. 도구마다 앞뒤로, 턴이 끝나면 한 번 **등록된 플러그인의
`hooks.json` 에 적힌 훅을 그대로** 부르고 그 답(deny, `continue:false`, 깨우기)을 듣는다.

    claude -p … < 물음        줄로 흘려 답한다. 부른 것은 `fake/asks` 에 남는다

    >>sh <셸 한 줄>         나온 글과 코드를 기록과 `~/fake/ran` 에 적는다
    >>loop <이름> [초] [바이트]   0.3초(나 준 초)마다 도구를 부르며 `~/fake/loop.<이름>` 에 단조 시각을 한 줄씩 적는다. 도구의 답은 준 만큼 길다.
                            `~/fake/end.<이름>` 이 생기면 끝난다
    >>fill <KB>             지난 기록을 그만큼 적는다. 도구가 아니다
    >>both <이름>           본 세션과 하위 에이전트가 나란히 `loop` 를 돈다(하위의 이름은 `<이름>.sub`)

조종: `~/fake/auto` 의 글은 새로 뜬 세션마다 발사문 뒤에 붙는다 — 옮겨 온 세션도 뜨자마자 도구를 부르게 한다. `~/fake/lag` 가 있는 동안 일을 시작해도 잡 상태(`state.json`)는 앞의 값이다(진짜는 몇 초 늦다).

장부(시험이 읽는다): `claude-calls` 부른 명령줄, `fake/starts` 뜬 세션마다 `{sid, how, name, text, pid, t}`, `fake/heard` 소켓으로 온 글마다 `{sid, text, t}`,
`fake/ran` 돌린 셸마다 `{sid, cmd, rc, out, t}`, `fake/denied` 훅이 막은 도구마다 `{sid, tool, why, t}`. `fake/tools` 훅을 지난
도구의 시작과 끝(`calls.py` 가 읽는다). `t` 는 단조 시각이다."""
import base64
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fakeclaude import MODEL, VERSION, _iso, _put, _usage, project  # noqa: E402

HOME = os.path.expanduser("~")
FAKE, JOBS, REG = (os.path.join(HOME, x) for x in ("fake", ".claude/jobs", ".claude/sessions"))
SOCKS = f"/run/user/{os.getuid()}/cc-socks"
LOOP_SEC = 0.3
MU = threading.Lock()


def _read(path, other=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return other


def _load(path):
    try:
        return json.loads(_read(path))
    except ValueError:
        return {}


def note(name, /, **row):
    with MU, open(os.path.join(FAKE, name), "a", encoding="utf-8") as f:
        f.write(json.dumps({**row, "t": round(time.monotonic(), 3)}, ensure_ascii=False) + "\n")


def _start(pid):
    return _read(f"/proc/{pid}/stat").rpartition(")")[2].split()[19]


def alive():
    """산 세션 → {번호: 등록부 행}."""
    out = {}
    for n in os.listdir(REG) if os.path.isdir(REG) else ():
        r = _load(os.path.join(REG, n)) if n.endswith(".json") else {}
        try:
            if r and _start(r["pid"]) == r["procStart"]:
                out[r["sessionId"]] = r
        except IndexError:
            pass
    return out


class Session:
    def __init__(self, spec):
        self.sid, self.bg, self.name, self.cwd = spec["sid"], spec["bg"], spec["name"], spec["cwd"]
        self.id8, self.flags, self.created = self.sid[:8], spec["flags"], spec.get("created") or _iso()
        base = os.path.join(HOME, ".claude/projects", project(self.cwd))
        self.record, self.job = os.path.join(base, self.sid + ".jsonl"), os.path.join(JOBS, self.id8)
        self.sock = os.path.join(SOCKS, f"{os.getpid()}.sock")
        self.born, self.parent, self.prompt, self.over, self.n = int(time.time() * 1000), None, "", False, 0
        self.todo, self.more = [], threading.Condition()
        self.root = os.path.join(_read(os.path.join(HOME, "market")) or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                                 "claude-plugin")
        self.hooks = _load(os.path.join(self.root, "hooks/hooks.json"))["hooks"]
        for d in (base, REG, SOCKS, *([self.job] if self.bg else [])):
            os.makedirs(d, mode=0o700, exist_ok=True)
        # 훅은 조상 가운데 이름이 claude 인 프로세스를 제 세션으로 안다
        with open("/proc/self/comm", "w", encoding="utf-8") as f:
            f.write("claude")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
        self.env |= {"CLAUDE_PLUGIN_ROOT": self.root, "CLAUDE_CODE_SESSION_ID": self.sid, "CLAUDECODE": "1"}
        if self.bg:
            self.env["CLAUDE_JOB_DIR"] = self.job

    # 파일

    def status(self, status, state):
        now = int(time.time() * 1000)
        if self.bg and not (state == "working" and os.path.exists(os.path.join(FAKE, "lag"))):
            _put(os.path.join(self.job, "state.json"), {
                "state": state, "detail": "", "tempo": "active" if state == "working" else "idle", "template": "bg", "respawnFlags": self.flags,
                "name": self.name, "nameSource": "user", "sessionId": self.sid, "resumeSessionId": self.sid, "daemonShort": self.id8,
                "cliVersion": VERSION, "cwd": self.cwd, "createdAt": self.created, "updatedAt": _iso(), "backend": "daemon",
                "firstTerminalAt": None if state == "working" else _iso()})
        if status:
            _put(os.path.join(REG, f"{os.getpid()}.json"), {
                "pid": os.getpid(), "sessionId": self.sid, "cwd": self.cwd, "startedAt": self.born, "procStart": _start(os.getpid()), "version": VERSION,
                "peerProtocol": 1, "kind": "bg" if self.bg else "interactive", "entrypoint": "cli", "messagingSocketPath": self.sock, "name": self.name,
                "nameSince": self.born, "status": status, "updatedAt": now, "statusUpdatedAt": now, "nameSource": "peer",
                **({"jobId": self.id8} if self.bg else {})})

    def write(self, kind, agent="", **more):
        me = str(uuid.uuid4())
        row = {"parentUuid": self.parent, "isSidechain": bool(agent), **more, "type": kind, "uuid": me, "timestamp": _iso(), "userType": "external",
               "sessionKind": "bg" if self.bg else "interactive", "entrypoint": "cli", "cwd": self.cwd, "sessionId": self.sid, "version": VERSION,
               "gitBranch": "main"}
        path = self.record
        if agent:
            path = os.path.join(self.record[:-6], "subagents", f"agent-{agent}.jsonl")
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            row["agentId"] = agent
        with MU, open(path, "ab") as f:
            f.write((json.dumps(row, ensure_ascii=False) + "\n").encode())
        if not agent:
            self.parent = me

    def says(self, block, agent="", stop="tool_use"):
        self.n += 1
        self.write("assistant", agent, message={
            "model": MODEL, "id": f"msg_{uuid.uuid4().hex}", "type": "message", "role": "assistant", "content": [block], "stop_reason": stop,
            "usage": _usage(40_000 + self.n)}, requestId=f"req_{uuid.uuid4().hex}", effort="high")

    # 훅

    def hook(self, event, tool="", agent="", **more):
        """그 사건의 훅을 모두 나란히 부르고 기다린다 → 도구를 막는 까닭(안 막으면 빈 글)과 턴을 끝내나."""
        data = {"session_id": self.sid, "transcript_path": self.record, "cwd": self.cwd, "hook_event_name": event, "prompt_id": self.prompt,
                "permission_mode": "bypassPermissions", **({"tool_name": tool} if tool else {}), **({"agent_id": agent} if agent else {}), **more}
        ps = []
        for group in self.hooks.get(event, ()):
            if group.get("matcher") and not re.fullmatch(group["matcher"], tool or "startup"):
                continue
            for h in group["hooks"]:
                p = subprocess.Popen(["bash", "-c", h["command"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env,
                                     cwd=self.cwd, text=True)
                if h.get("asyncRewake"):
                    threading.Thread(target=self.rewake, args=(p, json.dumps(data)), daemon=True).start()
                else:
                    ps.append((p, h["timeout"]))
        for p, _ in ps:
            try:
                p.stdin.write(json.dumps(data))
                p.stdin.close()
            except BrokenPipeError:
                pass
        why, end = "", False
        for p, sec in ps:
            p.stdin = None
            try:
                out, err = p.communicate(timeout=sec)
            except subprocess.TimeoutExpired:       # 진짜처럼 죽이고 지나간다
                p.kill()
                p.communicate()
                continue
            try:
                got = json.loads(out) if out.strip() else {}
            except ValueError:
                got = {}
            spec = got.get("hookSpecificOutput") or {}
            if spec.get("additionalContext"):
                self.write("attachment", attachment={"type": "hook_additional_context", "hookEvent": event, "content": [spec["additionalContext"]]})
                note("context", sid=self.sid, event=event, text=spec["additionalContext"])
            if got.get("continue") is False:
                end = True
                self.write("attachment", attachment={"type": "hook_stopped_continuation", "message": got.get("stopReason", ""), "hookEvent": event})
            if spec.get("permissionDecision") == "deny" or p.returncode == 2:
                why = spec.get("permissionDecisionReason") or err or "막혔다"
        return why, end

    def rewake(self, p, data):
        _, err = p.communicate(data)
        if p.returncode == 2:
            self.push(err, "hook")

    # 도구

    def tool(self, name, args, run, agent=""):
        """도구 한 번 → 턴을 이어 가나."""
        tid = f"toolu_{uuid.uuid4().hex}"
        self.says({"type": "tool_use", "id": tid, "name": name, "input": args}, agent)
        why, end = self.hook("PreToolUse", name, agent, tool_input=args, tool_use_id=tid)
        if why:
            note("denied", sid=self.sid, tool=name, why=why, agent=agent)
        if not why:
            note("tools", sid=self.sid, name=self.name, tool=name, agent=agent, id=tid, end=False)
        out = why or run()
        if not why:
            note("tools", sid=self.sid, name=self.name, tool=name, agent=agent, id=tid, end=True)
        self.write("user", agent, promptId=self.prompt, toolUseResult={"stdout": out, "stderr": "", "interrupted": False}, message={"role": "user", "content": [
            {"tool_use_id": tid, "type": "tool_result", "content": out, "is_error": bool(why)}]})
        if not why:
            end = self.hook("PostToolUse", name, agent, tool_input=args, tool_use_id=tid)[1] or end
        return not end

    def sh(self, cmd):
        p = subprocess.run(["bash", "-c", cmd], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=self.env, cwd=self.cwd)
        note("ran", sid=self.sid, cmd=cmd, rc=p.returncode, out=p.stdout[-2000:])
        return p.stdout[-2000:] or f"rc={p.returncode}"

    def fill(self, kb):
        for _ in range(int(kb) // 8):
            self.says({"type": "text", "text": base64.b64encode(os.urandom(6000)).decode()})
        return True

    def loop(self, spec, agent=""):
        name, sec, size = spec.split() if " " in spec else (spec, LOOP_SEC, 0)

        def beat():
            with open(os.path.join(FAKE, f"loop.{name}"), "a", encoding="utf-8") as f:
                f.write(f"{time.monotonic():.3f}\n")
            return "똑" + base64.b64encode(os.urandom(int(size) * 3 // 4)).decode()
        while not os.path.exists(os.path.join(FAKE, f"end.{name.partition('.')[0]}")):
            if not self.tool("Read", {"file_path": "a.py"}, beat, agent):
                return False
            time.sleep(float(sec))
        return True

    def both(self, name):
        got = []
        t = threading.Thread(target=lambda: got.append(self.loop(name + ".sub", f"a{uuid.uuid4().hex[:16]}")), daemon=True)
        t.start()
        ok = self.loop(name)
        t.join()
        return ok and got[0]

    # 턴

    def push(self, text, how):
        with self.more:
            self.todo.append((text, how))
            self.more.notify()

    def turn(self, text, how):
        self.prompt = str(uuid.uuid4())
        self.status("busy", "working")
        self.write("user", promptId=self.prompt, turnPromptId=self.prompt, message={"role": "user", "content": text},
                   origin={"kind": "peer" if how == "sock" else "human"}, permissionMode="bypassPermissions")
        self.hook("UserPromptSubmit", prompt=text)
        for line in re.findall(r"^>>(.+)$", text, re.M):
            what, _, rest = line.strip().partition(" ")
            if not (self.tool("Bash", {"command": rest}, lambda rest=rest: self.sh(rest)) if what == "sh" else getattr(self, what)(rest)):
                break
        else:
            self.says({"type": "text", "text": f"했다 — {text[:80]}"}, stop="end_turn")
        self.hook("Stop", stop_hook_active=False)
        self.status("idle", "done")

    def listen(self, s):
        while True:
            c, _ = s.accept()
            with c:
                c.settimeout(5)
                data = b""
                while got := c.recv(1 << 16):
                    data += got
            for line in data.splitlines():
                text = json.loads(line)["message"]["content"]
                note("heard", sid=self.sid, text=text)
                self.push(text, "sock")

    def run(self, text, how):
        def stop(*_):
            for p in (os.path.join(REG, f"{os.getpid()}.json"), self.sock):
                if os.path.exists(p):
                    os.unlink(p)
            self.status("", "stopped")
            os._exit(0)
        signal.signal(signal.SIGTERM, stop)
        s = socket.socket(socket.AF_UNIX)
        s.bind(self.sock)
        s.listen(32)
        self.push(text, how)
        self.status("busy", "working")
        note("starts", sid=self.sid, how=how, name=self.name, text=text, pid=os.getpid())
        threading.Thread(target=self.listen, args=(s,), daemon=True).start()
        self.hook("SessionStart", source="startup")
        while True:
            with self.more:
                while not self.todo:
                    self.more.wait(1)               # 신호 처리기가 돌 틈
                got = self.todo.pop(0)
            self.turn(*got)


def spawn(spec, text, how):
    """세션 프로세스를 떼어 띄우고 등록부에 설 때까지 기다린다."""
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "session"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                         stderr=open(os.path.join(FAKE, "err"), "ab"), start_new_session=True, text=True)
    p.stdin.write(json.dumps([spec, text, how]))
    p.stdin.close()
    until = time.monotonic() + 15
    while not os.path.exists(os.path.join(REG, f"{p.pid}.json")):
        if p.poll() is not None or time.monotonic() > until:
            sys.exit("세션이 안 떴다")
        time.sleep(0.02)


def _opts(a, *flags):
    """`(옵션 사전, 남은 글)` — `flags` 는 값이 없는 것이다."""
    out, rest = {}, []
    while a:
        x = a.pop(0)
        if x in flags:
            out[x] = True
        elif x.startswith("--"):
            out[x] = a.pop(0)
        else:
            rest.append(x)
    return out, " ".join(rest)


def launch(a, bg=True):
    o, text = _opts(a, "--bg", "--term", "--dangerously-skip-permissions")
    sid, spec = o.get("--resume"), None
    if sid:
        old = _load(os.path.join(JOBS, sid[:8], "state.json"))
        if old.get("sessionId") == sid and sid not in alive():
            spec = {"sid": sid, "bg": True, "name": old["name"], "cwd": old["cwd"], "flags": old["respawnFlags"], "created": old["createdAt"]}
    if spec is None and (more := _read(os.path.join(FAKE, "auto"))):
        text += "\n" + more
    if spec is None:                    # 산 세션이나 모르는 번호를 이으면 진짜 CLI 처럼 새 번호의 사본이 뜬다
        spec = {"sid": str(uuid.uuid4()), "bg": bg, "name": o.get("--name", "이름 없음"), "cwd": os.getcwd(),
                "flags": [x for k, v in o.items() if k not in ("--bg", "--term", "--resume") for x in ([k] if v is True else [k, v])]}
    spawn(spec, text, "resume" if spec["sid"] == sid else "launch" if bg else "term")
    id8 = spec["sid"][:8]
    print(f"woke session {id8} with its saved options (effort)" if spec["sid"] == sid else f"backgrounded · {id8} · {spec['name']}")


def stop(id8):
    r = next((r for s, r in alive().items() if s[:8] == id8), None)
    if r is None:
        return print(f"No job matching {id8}")
    os.kill(r["pid"], signal.SIGTERM)
    while r["sessionId"] in alive():
        time.sleep(0.02)
    print(f"stopped {id8}")


def agents(ended):
    live, out = alive(), []
    for n in os.listdir(JOBS) if os.path.isdir(JOBS) else ():
        j = _load(os.path.join(JOBS, n, "state.json"))
        r = live.pop(j.get("sessionId"), None)
        if j and (r or ended):
            out.append({"id": n, "sessionId": j["sessionId"], "name": j["name"], "kind": "background", "cwd": j["cwd"], "state": j["state"],
                        "startedAt": r["startedAt"] if r else 0, **({"pid": r["pid"], "status": r["status"]} if r else {})})
    print(json.dumps(out + [{k: r[k] for k in ("pid", "sessionId", "name", "cwd", "status", "startedAt")} | {"kind": "interactive"} for r in live.values()]))


def plugin(line):
    """`claude plugin …` — 플러그인 등록(`plugin-register.sh`)이 읽는 만큼."""
    at, where = os.path.join(HOME, "plugin.json"), os.path.join(HOME, "market")
    if line == "marketplace list --json":
        print(json.dumps([{"name": "watchdog", "path": _read(where)}] if _read(where) else []))
    elif line == "list --json":
        print(json.dumps([{"id": "watchdog@watchdog", "scope": "user", "version": _read(at)}] if _read(at) else []))
    elif line.startswith("marketplace add "):
        _put(where, line.split()[-1])
    elif line.startswith(("install", "update")):
        _put(at, _load(os.path.join(_read(where), "claude-plugin/.claude-plugin/plugin.json"))["version"])


def answer(a):
    """`-p` — 표준 입력의 물음에 줄로 흘려 답한다. 물음에 `>>길게` 가 있으면 한참을 흘린다."""
    q, sid = sys.stdin.read(), next((a[i + 1] for i, x in enumerate(a[:-1]) if x in ("--session-id", "--resume", "-r")), str(uuid.uuid4()))
    note("asks", pid=os.getpid(), sid=sid, resume=bool({"--resume", "-r"} & set(a)), text=q[-2000:])

    def out(**row):
        print(json.dumps({"session_id": sid, **row}, ensure_ascii=False), flush=True)
    out(type="stream_event", event={"type": "message_start", "message": {"id": "msg", "model": "claude-sonnet-5-6", "usage": {"input_tokens": 1}}})
    for n in range(400 if ">>길게" in q else 4):
        out(type="stream_event", event={"type": "content_block_delta", "delta": {"type": "text_delta", "text": f"조각{n} "}})
        time.sleep(0.2)
    out(type="result", is_error=False, result="", total_cost_usd=0)


def main(a):
    if not os.path.exists(os.path.join(HOME, ".vpc")):
        sys.exit("fakecli: 가상 PC 안에서만 돈다")
    os.makedirs(FAKE, exist_ok=True)
    if a[:1] == ["session"]:
        spec, text, how = json.load(sys.stdin)
        return Session(spec).run(text, how)
    note("calls", argv=[x if x.startswith('{"permissions"') else x[:200] for x in a])
    with open(os.path.join(HOME, "claude-calls"), "a", encoding="utf-8") as f:
        f.write(f"{int(time.time())} {' '.join(a)[:300]}\n".replace("\n", " ").rstrip() + "\n")
    if a[:1] == ["agents"]:
        agents("--all" in a)
    elif a[:1] == ["stop"]:
        stop(a[1])
    elif a[:1] == ["plugin"]:
        plugin(" ".join(a[1:]))
    elif "--bg" in a or "--term" in a:
        launch(list(a), "--bg" in a)
    elif {"-p", "--print"} & set(a):
        answer(a)
    else:
        print(VERSION)


if __name__ == "__main__":
    main(sys.argv[1:])
