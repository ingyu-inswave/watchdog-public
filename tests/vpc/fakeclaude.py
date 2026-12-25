"""가짜 Claude 세션 — 등록부, 기록, 하위 기록, 잡 상태, 상태 줄 입력, 작업 출력을 Claude Code 2.1.358 과 같은 꼴로 쓴다(이슈 #20676 판 3).

    python3 fakeclaude.py --pc w1 --count 25 --bytes 73000 --issues 101,102 [--mark 1] [--history 1500] [--subs 1] [--cwd DIR]

세션 하나는 `sleep` 프로세스 하나이고(등록부의 pid 와 시작 시각이 진짜다) 파일은 이 프로그램이 모두 쓴다. 이 PC 의 홈에만 쓰므로
가상 PC 밖에서는 `--home` 을 줘야 돈다.

- `--issues` 는 세션이 차례로 맡을 이슈 번호다. 모자라면 남는 세션은 이슈 없이 뜬다. 번호는 세션 이름 `#<번호> …` 에 든다.
- `--bytes` 는 세션 하나가 1분에 쓰는 기록의 바이트, `--subs` 는 세션마다 하위 기록의 수(그 4분의 1을 나눠 쓴다)다.
- `--mark` 초마다 `[<PC>-<몇째> <번호> <단조 시각>]` 로 시작하는 글을 따로 한 줄 쓴다. 단조 시계는 한 기계의 가상 PC 가 함께 쓰므로, 화면에서
  이 글을 본 쪽이 제 시계에서 빼면 걸린 시간이다. 0 이면 안 쓴다.
- 세션 번호는 `sid(PC, 몇째)` 로 정해져 있다. 같은 인자로 다시 띄우면 같은 기록에 이어 쓴다(이어 띄우기).
- 소켓은 진짜로 듣고, 온 글을 `~/fake/heard` 에 적는다. 아무도 안 건드렸으면 그 파일은 없다.
- 조종: `~/fake/pause` 가 있는 동안 아무 파일도 안 쓰고 `~/fake/paused` 를 둔다. `~/fake/stop` 이 생기면 세션을 끝낸다. 다 서면
  `~/fake/ready` 에 세션마다 `{sid, bg, name, issue, pid, record}` 를 적는다."""
import argparse
import datetime
import itertools
import json
import os
import random
import re
import signal
import socket
import subprocess
import sys
import time
import uuid

VERSION = "2.1.358"
MODEL = "claude-opus-5-6"
STATUSLINE_SEC, STATE_SEC = 3, 20
_WORDS = ("거울 다리 기록 세션 작업자 관제소 화면 줄 파일 바이트 시험 목록 상태 이슈 커밋 폴더 시각 연결 답 자리 읽는다 쓴다 본다 고친다 잰다 "
          "mirror feeder link session return assert path read write state").split()


def sid(pc, n):
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{pc}-{n}.fakeclaude"))


def project(cwd):
    """`~/.claude/projects` 아래의 폴더 이름."""
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def _iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _put(path, obj):
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False))
    os.replace(tmp, path)


class Session:
    def __init__(self, a, n, home, runtime):
        self.a, self.n, self.rnd = a, n, random.Random(f"{a.pc}-{n}")
        self.sid, self.issue = sid(a.pc, n), a.issues[n] if n < len(a.issues) else 0
        self.bg, self.tag = self.sid[:8], f"{a.pc}-{n}"
        self.name = (f"#{self.issue} 1회 " if self.issue else "") + f"가짜 세션 {self.tag}"
        self.cwd, base = a.cwd, os.path.join(home, ".claude/projects", project(a.cwd))
        self.record = os.path.join(base, self.sid + ".jsonl")
        self.registry, self.job = os.path.join(home, ".claude/sessions"), os.path.join(home, ".claude/jobs", self.bg)
        self.status, self.marks, self.spent = os.path.join(runtime, f"claude-statusline-input-{self.sid}.json"), 0, 0
        tasks = os.path.join(a.tmp, f"claude-{os.getuid()}", project(a.cwd), self.sid, "tasks")
        self.output = os.path.join(tasks, "b" + self.sid[:8] + ".output")
        self.subs = [(f"a{self.rnd.getrandbits(64):016x}", os.path.join(base, self.sid, "subagents")) for _ in range(a.subs)]
        for d in (base, self.registry, self.job, tasks, *(d for _, d in self.subs)):
            os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(self.registry, 0o700)
        self.parent, self.prompt, self.kinds = None, str(uuid.uuid4()), itertools.cycle(_CYCLE)
        self.tool, self.created = "", _iso()
        self.p = subprocess.Popen(["sleep", "infinity"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=a.cwd)
        with open(f"/proc/{self.p.pid}/stat", encoding="utf-8") as f:
            self.start = f.read().rpartition(")")[2].split()[19]
        self.path = os.path.join(runtime, "cc-socks", f"{self.p.pid}.sock")
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.path)
        self.sock.listen(8)
        self.sock.setblocking(False)
        self.born = int(time.time() * 1000)
        if a.history and not os.path.exists(self.record):
            self.write(*self.history(a.history * 1000))
        self.write(self.user("이어서 해라 — " + self.text(200)))
        for agent, d in self.subs:
            _put(os.path.join(d, f"agent-{agent}.meta.json"), {
                "agentType": "general-purpose", "isBuiltIn": True, "launchedOnNamedModel": True, "description": "가짜 하위 작업", "toolUseId":
                self.ident("toolu_01"), "spawnDepth": 1, "model": "opus", "effort": "high", "finished": False})
            self.sub(agent, d, self.user("하위 작업을 해라", side=True))
        self.print()
        self.state()
        self.line()
        self.register()
        self.due = time.monotonic() + self.rnd.random()
        self.mark_at = time.monotonic() + self.rnd.random() * (a.mark or 1)
        self.line_at, self.state_at = (time.monotonic() + self.rnd.random() * s for s in (STATUSLINE_SEC, STATE_SEC))

    # 등록부, 잡 상태, 상태 줄

    def register(self, status="busy"):
        now = int(time.time() * 1000)
        _put(os.path.join(self.registry, f"{self.p.pid}.json"), {
            "pid": self.p.pid, "sessionId": self.sid, "cwd": self.cwd, "startedAt": self.born, "procStart": self.start, "version": VERSION,
            "peerProtocol": 1, "peerFeatures": ["notify_idle", "reply_across_default_dirs", "artifact_yield"], "kind": "bg", "entrypoint": "cli",
            "pidDomain": f"linux:{uuid.uuid5(uuid.NAMESPACE_DNS, self.a.pc).hex}:{os.readlink('/proc/self/ns/pid')}",
            "messagingSocketPath": self.path, "name": self.name, "nameSince": self.born, "jobId": self.bg, "status": status, "updatedAt": now,
            "statusUpdatedAt": now, "nameSource": "peer"})

    def state(self, state="working", detail=""):
        detail, now = detail or self.text(30), _iso()
        with open(os.path.join(self.job, "timeline.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": now, "state": state, "detail": detail, "text": ""}, ensure_ascii=False) + "\n")
        _put(os.path.join(self.job, "state.json"), {
            "state": state, "detail": detail, "tempo": "active" if state == "working" else "idle", "inFlight": {
                "tasks": len(self.subs), "queued": 0, "kinds": ["local_agent"] * bool(self.subs), "drainableMonitors": 0}, "fan": [],
            "tokens": self.spent, "output": None, "children": None, "linkScanOffset": 0, "linkScanPath": self.record, "template": "bg",
            "respawnFlags": ["--effort", "high", "--name", self.name, "--dangerously-skip-permissions", "--model", "opus"], "providerEnv": {},
            "intent": "가짜 세션이다", "name": self.name, "nameSource": "user", "sessionId": self.sid, "resumeSessionId": self.sid,
            "daemonShort": self.bg, "cliVersion": VERSION, "cwd": self.cwd, "createdAt": self.created, "updatedAt": now,
            "firstTerminalAt": None if state == "working" else now, "backend": "daemon"})

    def line(self):
        used = 40_000 + self.spent % 900_000
        _put(self.status, {
            "session_id": self.sid, "transcript_path": self.record, "cwd": self.cwd, "prompt_id": self.prompt, "effort": {"level": "high"},
            "session_name": self.name, "model": {"id": MODEL, "display_name": "Opus 5.6"}, "workspace": {
                "current_dir": self.cwd, "project_dir": self.cwd, "added_dirs": []}, "version": VERSION, "output_style": {"name": "default"},
            "cost": {"total_cost_usd": self.spent / 1e5, "total_duration_ms": int(time.time() * 1000) - self.born, "total_api_duration_ms": 0,
                     "total_lines_added": 0, "total_lines_removed": 0},
            "context_window": {"total_input_tokens": used, "total_output_tokens": 97, "context_window_size": 1000000, "current_usage": _usage(used),
                               "used_percentage": used // 10000, "remaining_percentage": 100 - used // 10000},
            "exceeds_200k_tokens": used > 200_000, "fast_mode": False, "thinking": {"enabled": True}})

    # 기록의 줄

    def ident(self, head):
        return head + "".join(self.rnd.choices("ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz123456789", k=22))

    def text(self, size):
        """`size` 바이트쯤 되는 글. 줄과 낱말이 있다 — 뜻 없는 긴 낱말은 사실 뽑기를 실제보다 느리게 한다."""
        out, n = [], 0
        while n < size:
            w = self.rnd.choice(_WORDS)
            out.append(w + ("\n" if self.rnd.random() < 0.07 else " "))
            n += len(w.encode()) + 1
        return "".join(out).strip()

    def head(self, kind, side=False, **more):
        me = str(uuid.uuid4())
        d = {"parentUuid": self.parent, "isSidechain": side, **more, "type": kind, "uuid": me, "timestamp": _iso(), "sessionKind": "bg",
             "userType": "external", "entrypoint": "cli", "cwd": self.cwd, "sessionId": self.sid, "version": VERSION, "gitBranch": "main"}
        if not side:
            self.parent = me
        return d

    def user(self, text, side=False):
        self.prompt = str(uuid.uuid4())
        return self.head("user", side, promptId=self.prompt, message={"role": "user", "content": text}, permissionMode="bypassPermissions",
                         origin={"kind": "human"}, promptSource="typed", turnOrigin="human", turnPromptId=self.prompt)

    def says(self, block, side=False, stop="tool_use"):
        self.spent += 150
        return self.head("assistant", side, message={
            "model": MODEL, "id": self.ident("msg_01"), "type": "message", "role": "assistant", "content": [block], "container": None,
            "stop_reason": stop, "stop_sequence": None, "stop_details": None, "usage": _usage(40_000 + self.spent % 900_000)},
            requestId=self.ident("req_01"), requestedModel=MODEL, effort="high", session_id=self.sid)

    def next(self, side=False):
        """차례의 다음 줄. 갈래와 크기의 몫은 진짜 기록 한 벌에서 잰 것이다."""
        kind = next(self.kinds)
        if kind == "text":
            return self.says({"type": "text", "text": self.text(300)}, side)
        if kind == "thinking":
            return self.says({"type": "thinking", "thinking": "", "signature": self.ident("") * 80}, side)
        if kind == "tool":
            self.tool = self.ident("toolu_01")
            return self.says({"type": "tool_use", "id": self.tool, "name": "Bash", "input": {
                "command": f"grep -n {self.rnd.choice(_WORDS)} {self.cwd}/a.py", "description": self.text(40)}, "caller": {"type": "direct"}}, side)
        if kind == "result":
            out = self.text(3000)
            return self.head("user", side, promptId=self.prompt, message={"role": "user", "content": [
                {"tool_use_id": self.tool, "type": "tool_result", "content": out, "is_error": False}]}, toolUseResult={
                    "stdout": out, "stderr": "", "interrupted": False, "isImage": False}, session_id=self.sid)
        if kind == "hook":
            return self.head("attachment", side, attachment={
                "type": "hook_success", "hookName": "PostToolUse:Bash", "toolUseID": self.tool, "hookEvent": "PostToolUse", "content": "",
                "stdout": self.text(300), "stderr": "", "exitCode": 0, "command": "python3 hook.py", "durationMs": 40})
        if kind == "turn":
            return self.user(self.text(400), side)
        return {"type": "api-request-blob", "sessionId": self.sid, "id": str(uuid.uuid4()), "message": {
            "role": "user", "content": [{"type": "text", "text": self.text(4500)}]}}

    def history(self, size):
        out = [self.user("이 이슈를 맡아라 — " + self.text(1500))]
        n = 0
        while n < size:
            out.append(self.next())
            n += len(json.dumps(out[-1], ensure_ascii=False).encode())
        return out

    def write(self, *rows, path=""):
        """→ 쓴 바이트. 진짜처럼 줄마다 통째로 덧붙인다."""
        data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()
        with open(path or self.record, "ab") as f:
            f.write(data)
        return len(data)

    def sub(self, agent, d, row):
        return self.write({**row, "agentId": agent}, path=os.path.join(d, f"agent-{agent}.jsonl"))

    def print(self):
        with open(self.output, "a", encoding="utf-8") as f:
            f.write(self.text(60) + "\n")

    # 돌기

    def step(self, now):
        if self.a.mark and now >= self.mark_at:
            self.mark_at = max(self.mark_at + self.a.mark, now)
            self.marks += 1
            row = self.says({"type": "text", "text": ""})
            row["message"]["content"][0]["text"] = f"[{self.tag} {self.marks} {time.monotonic():.3f}] {self.text(40)}"
            self.write(row)
        if self.a.bytes and now >= self.due:
            n = self.write(self.next())
            if self.subs:
                agent, d = self.rnd.choice(self.subs)
                if self.rnd.random() < 0.25:
                    n += self.sub(agent, d, self.next(side=True))
            self.print()
            self.due = max(self.due + n * 60 / self.a.bytes, now - 5)       # 오래 멎었다 깨도 밀린 것을 한꺼번에 안 쏟는다
        if now >= self.line_at:
            self.line_at = now + STATUSLINE_SEC
            self.line()
        if now >= self.state_at:
            self.state_at = now + STATE_SEC
            self.state()
            self.register()

    def hear(self, log):
        try:
            c, _ = self.sock.accept()
        except BlockingIOError:
            return
        with c, open(log, "ab") as f:
            c.settimeout(2)
            try:
                f.write(f"{self.sid} ".encode() + c.recv(1 << 16) + b"\n")
            except OSError as e:
                f.write(f"{self.sid} {e}\n".encode())

    def end(self):
        """세션이 스스로 끝난 꼴."""
        self.state("done", "끝냈다")
        self.p.terminate()
        self.p.wait()
        for p in (os.path.join(self.registry, f"{self.p.pid}.json"), self.path):
            os.unlink(p)
        self.sock.close()


# 진짜 기록 한 벌에서 잰 갈래의 몫 — 화면에 안 보이는 줄이 바이트의 절반이다
_CYCLE = (("blob", "thinking", "text", "tool", "hook", "result") * 6 + ("turn",))


def _usage(used):
    return {"input_tokens": 2, "cache_creation_input_tokens": 800, "cache_read_input_tokens": used, "output_tokens": 150,
            "server_tool_use": {"web_search_requests": 0, "web_fetch_requests": 0}, "service_tier": "standard",
            "cache_creation": {"ephemeral_1h_input_tokens": 800, "ephemeral_5m_input_tokens": 0}, "speed": "standard"}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pc", required=True)
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--issues", default="", type=lambda s: [int(x) for x in s.split(",") if x])
    ap.add_argument("--bytes", type=float, default=73_000)
    ap.add_argument("--mark", type=float, default=0)
    ap.add_argument("--history", type=int, default=100, help="처음 뜰 때 깔아 두는 기록(KB)")
    ap.add_argument("--subs", type=int, default=0)
    ap.add_argument("--cwd", default="")
    ap.add_argument("--home", default="")
    a = ap.parse_args(argv)
    home, runtime, a.tmp = os.path.abspath(a.home or os.path.expanduser("~")), f"/run/user/{os.getuid()}", "/tmp"
    if a.home:
        runtime, a.tmp = os.path.join(home, "run"), os.path.join(home, "tmp")
    elif os.path.exists(os.path.join(home, ".claude/.credentials.json")):
        sys.exit("fakeclaude: 진짜 Claude 의 홈이다 — 가상 PC 안에서 돌리거나 --home 을 준다")
    a.cwd, ctl = a.cwd or os.path.join(home, "git/proj"), os.path.join(home, "fake")
    for d in (os.path.join(runtime, "cc-socks"), a.cwd, ctl):
        os.makedirs(d, mode=0o700, exist_ok=True)
    pause, paused, stop, ready = (os.path.join(ctl, n) for n in ("pause", "paused", "stop", "ready"))
    for p in (paused, stop, ready):
        if os.path.exists(p):
            os.unlink(p)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    all_, over = [], False
    try:
        for n in range(a.count):
            all_.append(Session(a, n, home, runtime))
        _put(ready, [{"sid": s.sid, "bg": s.bg, "name": s.name, "issue": s.issue, "pid": s.p.pid, "record": s.record} for s in all_])
        while not over:
            over = os.path.exists(stop)
            if os.path.exists(pause):
                if not os.path.exists(paused):
                    _put(paused, "")
            else:
                if os.path.exists(paused):
                    os.unlink(paused)
                now = time.monotonic()
                for s in all_:
                    s.step(now)
            for s in all_:
                s.hear(os.path.join(ctl, "heard"))
            time.sleep(0.02)
        for s in all_:
            s.end()
    finally:
        for s in all_:
            if s.p.poll() is None:
                s.p.kill()
                s.p.wait()


if __name__ == "__main__":
    main()
