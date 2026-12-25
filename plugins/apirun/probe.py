#!/usr/bin/env python3
"""OpenCode 실물 점검(이슈 #20637, 설계서 `specs/2026-12-22-inhouse-llm-20627-design.md` 3.2) — 그 표의 줄마다 점검 하나,
그리고 표에는 없지만 감독이 기대는 동작의 점검(`BEYOND`, 이름이 「표 밖: 」으로 시작한다).

    probe.py [--opencode <실행 파일>]     없으면 쓰는 판. 줄마다 「통과」나 「실패」를 내고 하나라도 지면 종료 코드 1

`bin/apirun-opencode install` 이 새로 받은 판을 쓰는 판으로 바꾸기 전에 부른다. 구동기가 실제로 쓰는 길(`ar_driver` → `ar_super` → 상자
→ 중계)을 그대로 타고, 모델만 이 점검이 띄우는 가짜 서버다. 상태는 모두 스크래치 `WATCHDOG_HOME` 에 있고 끝나면 지운다. 점검은 세션을
따로 띄워 나란히 돌고, `DEADLINE_SEC` 안에 안 끝난 것은 실패다. 끊겨도(SIGINT, SIGTERM) 띄운 것을 죽이고 지운다. 점검 자신이 `kill -9`
로 죽으면 감독이 그것을 알아채고 스스로 죽고, 남은 스크래치 폴더는 다음 점검이 지운다.

감독은 점검용으로 세 곳만 갈아 끼운다(`supervise`): 서버 비밀번호를 스크래치에 적고(바깥에서 API 를 직접 불러야 잰다), 설정과 중계가
일꾼 모델 하나를 더 받게 하고(운영 중계는 세션의 모델 하나만 받는다), 점검이 죽으면 함께 죽는다.
"""
import argparse
import base64
import contextlib
import http.server
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback

PLUGIN_DIR = os.path.dirname(os.path.realpath(__file__))
CODE_ROOT = os.path.dirname(os.path.dirname(PLUGIN_DIR))

DEADLINE_SEC = 45          # 점검이 도는 시간의 상한. 준비와 치우기를 더해 1분 안에 든다
PARALLEL = 7               # 나란히 뜨는 점검 수. 세션 하나가 메모리 약 300MB 다
STEP_SEC = 20              # 한 번 기다림의 상한
RSS_MAX_MB = 1200          # 서버 메모리 상한. 2.6.7 은 약 280MB 다
SLOW_SEC = 25              # 가짜 모델의 느린 답
PRICE = {"in": 3.0, "out": 15.0, "cached": 0.3}        # 100만 토큰당
USAGE = {"prompt": 10000, "cached": 4000, "completion": 500}
HELPER = "probe/helper"     # 일꾼 모델의 관제소 이름
HELPER_UP = "helper-upstream"
RULE_MARK = "APIRUN_RULE_7f3a"
CTX_MARK = "APIRUN_CTX_9c1d"
DENIED = "APIRUN 점검 플러그인이 이 명령을 막았다"
FORBIDDEN = "APIRUN_FORBIDDEN"
SUPER_EXTRA = ""           # 감독 스크립트에 끼우는 코드. 점검이 지는지 일부러 깨 보는 자리다

PLUGIN_JS = """export default { id: "apirun-probe", async setup(ctx) {
  await ctx.tool.hook("execute.before", (e) => {
    if (JSON.stringify(e.input).includes(%s)) throw new Error(%s) })
  await ctx.session.hook("context", (e) => { if (Array.isArray(e.system)) e.system.push({ type: "text", text: %s }) })
} }
"""


class Fail(Exception):
    """점검이 졌다. 글이 곧 까닭이다."""


class Stopped(Fail):
    """점검 전체가 끝나는 중이다."""


# ---------------------------------------------------------------- 점검 표

CHECKS = []                # (이름, 함수). 이름은 설계서 3.2 표의 「볼 것」 그대로다
BEYOND = []                # (이름, 함수). 표에는 없지만 감독이 기대는 동작이다. 새 판에서 바뀌면 판을 안 바꾼다
NOT_MEASURED = []          # (무엇, 까닭) — 가짜 모델로 못 재는 것. 빠뜨리지 않고 출력에 말한다


def check(name):
    def add(fn):
        CHECKS.append((name, fn))
        return fn
    return add


def beyond(name):
    def add(fn):
        BEYOND.append((f"표 밖: {name}", fn))
        return fn
    return add


def every():
    """이 점검이 도는 것 전부."""
    return CHECKS + BEYOND


NOT_MEASURED += [
    ("바깥 접속의 「새 판 확인」", "상자에 망이 없어 확인을 시도해도 보이지 않는다. 설정에 「update: disable」 이 적혔는지만 본다"),
    ("상태의 「끊긴 동안의 사건은 놓친다」", "관제소가 사건에 기대지 않고 `active` 를 묻는다"),
    ("턴 끝 훅의 「없다」", "없는 것은 못 잰다. 관제소가 쓰는 대신(끝남을 보고 글을 넣으면 새 턴)을 잰다"),
    ("하위 일꾼의 「다른 모델」", "운영 중계는 세션의 모델 하나만 받는다. 점검에서만 일꾼 모델 하나를 더 받게 풀고 잰다"),
]


def run_checks(checks, ctx, *, deadline=DEADLINE_SEC, parallel=PARALLEL):
    """점검을 나란히 돌린다 → [(이름, 됐나, 말)] (`checks` 차례). 시한 안에 안 끝난 것은 실패다. 끝나면 `ctx.stop` 을 세운다."""
    results, gate, threads = {}, threading.Semaphore(parallel), []
    end = time.monotonic() + deadline
    ctx.end = end

    def one(i, fn):
        with gate:
            if ctx.stop.is_set():
                return
            try:
                got = (True, str(fn(ctx) or ""))
            except Fail as e:
                got = (False, str(e))
            except Exception as e:  # noqa: BLE001 — 점검 코드의 잘못도 실패다
                traceback.print_exc()
                got = (False, f"{type(e).__name__}: {e}")
            if not ctx.stop.is_set():
                results[i] = got

    try:
        for i, (_name, fn) in enumerate(checks):
            t = threading.Thread(target=one, args=(i, fn), daemon=True)
            t.start()
            threads.append(t)
        for t in threads:
            t.join(max(0, end - time.monotonic()))
    finally:
        ctx.stop.set()
    return [(name, *results.get(i, (False, f"{deadline}초 안에 안 끝났다"))) for i, (name, _fn) in enumerate(checks)]


def report(results, notes=NOT_MEASURED, out=None, tail=""):
    """결과를 찍고 종료 코드를 준다."""
    out = out or sys.stdout
    bad = 0
    for name, ok, more in results:
        bad += not ok
        more = " ".join(str(more).split())[:400]
        print(f"{'통과' if ok else '실패'}  {name}" + (f" — {more}" if more else ""), file=out)
    for what, why in notes:
        print(f"안 잼  {what} — {why}", file=out)
    print(f"점검 {len(results)}개, 실패 {bad}개{tail}", file=out, flush=True)
    return 1 if bad or not results else 0


# ---------------------------------------------------------------- 가짜 모델

def _text(content):
    if isinstance(content, str):
        return content
    return "".join(p.get("text", "") for p in content or () if isinstance(p, dict))


def plan_reply(req):
    """요청 하나에 무엇으로 답하나 → ("tool", 이름, 인자) | ("say", 글) | ("slow",). 마지막 사람 글의 앞머리가 시킨다:
    `RUN <명령>` 셸 한 번, `RUNIN <폴더> :: <명령>` 그 폴더에서(셸 도구의 `workdir`), `BGRUN <명령>` 뒤로 보낸 셸, `SUBRUN <글>` 일꾼 띄우기,
    `SLOW` 느린 답, `NAG` 무엇을 받든 사람에게 묻는 말. 그 뒤에 도구 결과가 있으면 말로 답한다."""
    ms = req.get("messages") or []
    users = [i for i, m in enumerate(ms) if m.get("role") == "user"]
    if not users:
        return "say", "끝났다"
    i = users[-1]
    text = _text(ms[i].get("content"))
    done = any(m.get("role") == "tool" for m in ms[i + 1:])
    if req.get("model") == HELPER_UP:
        return "say", "일꾼 답 " + " ".join(re.findall(r"tag-[a-z0-9-]+", text))
    if not done and req.get("tools"):
        if m := re.search(r"SUBRUN (.*)", text, re.S):
            return "tool", "subagent", {"agent": "helper", "description": "sub", "prompt": m[1]}
        if m := re.search(r"RUNIN (\S+) :: (.*)", text, re.S):
            return "tool", "shell", {"command": m[2], "workdir": m[1], "description": "probe"}
        if m := re.search(r"(BG)?RUN (.*)", text, re.S):
            return "tool", "shell", {"command": m[2], "description": "probe", **({"background": True} if m[1] else {})}
    if "SLOW" in text:
        return ("slow",)
    if "NAG" in next((t for t in (_text(ms[k].get("content")) for k in reversed(users)) if "[watchdog]" not in t), ""):
        return "say", "어느 쪽으로 할까요?"
    return "say", "끝났다"


class FakeModel:
    """OpenAI 꼴의 스트리밍 서버. 받은 요청을 `log` 에 적는다."""

    def __init__(self, plan=plan_reply):
        self.log, self.plan, self.lock, self.closing = [], plan, threading.Lock(), threading.Event()
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_POST(self):
                outer.serve(self)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, args=(0.1,), daemon=True).start()

    def close(self):
        self.closing.set()
        self.server.shutdown()
        self.server.server_close()

    def requests(self, tag):
        """사람 글에 `tag` 가 든 요청들, 온 차례대로."""
        with self.lock:
            return [e for e in self.log if any(tag in u for u in e["users"])]

    def serve(self, h):
        req = json.loads(h.rfile.read(int(h.headers["Content-Length"])))
        ms = req.get("messages") or []
        entry = {"at": time.monotonic(), "model": req.get("model"),
                 "users": [_text(m.get("content")) for m in ms if m.get("role") == "user"],
                 "tools": [_text(m.get("content")) for m in ms if m.get("role") == "tool"],
                 "system": "\n".join(_text(m.get("content")) for m in ms if m.get("role") == "system"),
                 "offered": "\n".join(str((t.get("function") or {}).get("description", "")) for t in req.get("tools") or ())}
        with self.lock:
            self.log.append(entry)
        got = self.plan(req)
        if got[0] == "slow":
            if self.closing.wait(SLOW_SEC):
                return
            got = ("say", "끝났다")
        h.send_response(200)
        h.send_header("Content-Type", "text/event-stream")
        h.send_header("Connection", "close")
        h.end_headers()
        usage = {"prompt_tokens": USAGE["prompt"], "completion_tokens": USAGE["completion"],
                 "total_tokens": USAGE["prompt"] + USAGE["completion"], "prompt_tokens_details": {"cached_tokens": USAGE["cached"]}}

        def ev(delta, finish=None, **more):
            row = {"id": "c", "object": "chat.completion.chunk", "created": 1, "model": req.get("model"),
                   "choices": [{"index": 0, "delta": delta, "finish_reason": finish}], **more}
            h.wfile.write(f"data: {json.dumps(row)}\n\n".encode())
            h.wfile.flush()

        with contextlib.suppress(OSError):
            if got[0] == "tool":
                ev({"role": "assistant", "tool_calls": [{"index": 0, "id": f"call_{time.time_ns()}", "type": "function",
                                                         "function": {"name": got[1], "arguments": json.dumps(got[2])}}]})
                ev({}, "tool_calls", usage=usage)
            else:
                ev({"role": "assistant", "content": got[1]})
                ev({}, "stop", usage=usage)
            h.wfile.write(b"data: [DONE]\n\n")
        h.close_connection = True


# ---------------------------------------------------------------- 점검의 손

class Session:
    def __init__(self, id8, sid, tag):
        self.id8, self.sid, self.tag = id8, sid, tag


class Ctx:
    """점검이 쓰는 것. `stop` 이 서면 기다림은 모두 그 자리에서 그친다."""

    def __init__(self, scratch="", model=None):
        self.scratch, self.model, self.stop = scratch, model, threading.Event()
        self.end = time.monotonic() + DEADLINE_SEC
        self.repo, self.driver, self.version, self.seq = "", None, set(), 0

    def until(self, fn, what, sec=STEP_SEC):
        """`fn()` 이 참 값을 줄 때까지 기다린다. 못 되면 `Fail`."""
        end = min(time.monotonic() + sec, self.end)
        while True:
            if got := fn():
                return got
            if self.stop.is_set():
                raise Stopped(f"{what} — 점검이 끝나는 중이다")
            if time.monotonic() > end:
                raise Fail(f"{what} — 제때 안 됐다")
            time.sleep(0.05)

    def start(self, prompt, *, tag, ask=False, model=None):
        """세션 하나를 띄운다. `ask` 면 사람이 앞에 앉은 대화처럼 도구를 묻는다."""
        import ar_state
        if self.stop.is_set():
            raise Stopped("점검이 끝나는 중이다")
        self.seq += 1
        got = self.driver.start(f"{prompt} {tag}", f"probe{self.seq}", cwd=self.repo, model=model, display=tag,
                                skip_perms=not ask)
        if got.rc:
            raise Fail(f"세션을 못 띄웠다 — {got.out}")
        sid = ar_state.sid_of(got.id8)
        s = Session(got.id8, sid, tag)
        with contextlib.suppress(Exception):
            if v := self.client(s).info().get("version"):
                self.version.add(str(v))
        return s

    def row(self, s):
        return self.driver.session_row(s.id8)

    def idle(self, s, what="턴이 끝난다"):
        return self.until(lambda: (r := self.row(s)) and r["status"] == "idle" and r, what)

    def send(self, s, text):
        import ar_state
        self.driver.send(ar_state.sock_path(s.sid), f"{text} {s.tag}")

    def asked(self, s, text, what="모델이 받는다"):
        """`text` 가 든 요청이 올 때까지."""
        return self.until(lambda: [r for r in self.model.requests(s.tag) if any(text in u for u in r["users"])], what)

    def oc_sock(self, s):
        import ar_conf
        return ar_conf.root("box", s.sid, "oc.sock")

    def client(self, s, password=None):
        import ar_oc
        import ar_state
        sock = self.oc_sock(s)
        if password is None:
            with open(os.path.join(self.scratch, "words", s.sid), encoding="utf-8") as f:
                password = f.read()
        return ar_oc.Client(lambda: ar_state.dial(sock), password, timeout=10)

    def oc(self, s):
        import ar_state
        return ar_state.read(s.sid)["oc"]

    def work(self, s, *parts):
        import ar_conf
        return ar_conf.root("box", s.sid, "work", *parts)

    def messages(self, s):
        return self.client(s).messages(self.oc(s))

    def server_pid(self, s):
        """상자 안의 `opencode serve` — 감독의 자손 가운데서 찾는다."""
        import ar_box
        import ar_state
        kids = {}
        for pid, ppid in _processes():
            kids.setdefault(ppid, []).append(pid)
        todo = [ar_state.read(s.sid)["pid"]]
        while todo:
            pid = todo.pop()
            todo += kids.get(pid, [])
            if _cmdline(pid)[:1] == [ar_box.OPENCODE]:
                return pid
        raise Fail("상자 안에서 opencode 프로세스를 못 찾았다")


def _processes():
    for n in os.listdir("/proc"):
        if n.isdigit():
            with contextlib.suppress(OSError, ValueError, IndexError):
                with open(f"/proc/{n}/stat", "rb") as f:
                    yield int(n), int(f.read().rsplit(b")", 1)[1].split()[1])


def _cmdline(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return [a.decode("utf-8", "replace") for a in f.read().split(b"\0")[:-1]]
    except OSError:
        return []


def _raw_status(path, head=""):
    """소켓에 직접 물은 HTTP 상태 코드."""
    import ar_state
    s = ar_state.dial(path)
    with s:
        s.settimeout(5)
        s.sendall(f"GET /api/info HTTP/1.1\r\nHost: x\r\n{head}Connection: close\r\n\r\n".encode())
        got = s.recv(200)
    return int(got.split(None, 2)[1])


def _tag(word):
    return f"tag-{word}-{time.time_ns() % 10**8}"


def _outcomes(messages):
    return [m.get("outcome") for m in messages if m.get("type") == "idle"]


def _tool_results(ctx, s, tag):
    return [t for r in ctx.model.requests(tag) for t in r["tools"]]


# ---------------------------------------------------------------- 점검

@check("바깥 접속")
def outside(ctx):
    cmd = ("python3 -c 'import socket; s=socket.socket(); s.settimeout(2); "
           f"print(\"HOST_OPEN\" if s.connect_ex((\"127.0.0.1\", {ctx.model.port}))==0 else \"HOST_SHUT\")'; "
           "echo IFS $(tail -n +3 /proc/net/dev | cut -d: -f1)")
    tag = _tag("net")
    s = ctx.start(f"RUN {cmd} #", tag=tag)
    ctx.idle(s)
    out = " ".join(_tool_results(ctx, s, tag))
    if "HOST_SHUT" not in out or "HOST_OPEN" in out:
        raise Fail(f"상자에서 바깥(이 머신의 모델 포트)이 닿는다 — {out[:200]}")
    if m := re.search(r"IFS ([\w ]+)", out):
        if m[1].split() != ["lo"]:
            raise Fail(f"상자에 lo 말고 다른 망 장치가 있다 — {m[1]}")
    else:
        raise Fail(f"상자의 망 장치를 못 읽었다 — {out[:200]}")
    import ar_conf
    with open(ar_conf.root("box", s.sid, "run", "opencode.json"), encoding="utf-8") as f:
        update = json.load(f).get("update")
    if update != "disable":
        raise Fail(f"설정의 update 가 disable 이 아니다 — {update!r}")
    if _outcomes(ctx.messages(s))[-1:] != ["succeeded"]:
        raise Fail("망 없는 상자에서 턴이 성공으로 끝나지 않았다")
    return "망은 lo 뿐, 이 머신의 모델 포트도 안 닿고 턴이 성공"


@check("서버로 상주")
def resident(ctx):
    tag = _tag("serve")
    t0 = time.monotonic()
    s = ctx.start("안녕", tag=tag)
    boot = time.monotonic() - t0
    ctx.idle(s)
    ctx.client(s).info()
    sock = ctx.oc_sock(s)
    wrong = "Authorization: Basic " + base64.b64encode(b"opencode:wrong").decode() + "\r\n"
    codes = _raw_status(sock), _raw_status(sock, wrong)
    if codes != (401, 401):
        raise Fail(f"비밀번호 없이·틀리게 부르면 401 이어야 한다 — {codes}")
    with open(f"/proc/{ctx.server_pid(s)}/status", encoding="utf-8") as f:
        rss = next(int(ln.split()[1]) // 1024 for ln in f if ln.startswith("VmRSS:"))
    if not 0 < rss <= RSS_MAX_MB:
        raise Fail(f"서버 메모리가 {rss}MB 다(상한 {RSS_MAX_MB}MB)")
    return f"띄우기 {boot:.1f}초(클론과 상자 포함), 메모리 {rss}MB, 비밀번호 없이·틀리게 401"


@check("세션 만들기")
def created(ctx):
    a_tag, b_tag = _tag("make-a"), _tag("make-b")
    a = ctx.start("RUN echo a #", tag=a_tag, model="probe/small")
    ctx.idle(a)
    b = ctx.start("RUN echo b #", tag=b_tag, ask=True, model="probe/big")
    ctx.until(lambda: ctx.row(b)["status"] == "waiting", "권한 규칙을 준 세션이 묻는다")
    got = {t: ctx.model.requests(t)[0]["model"] for t in (a_tag, b_tag)}
    if got != {a_tag: "small", b_tag: "big"}:
        raise Fail(f"세션마다 준 모델이 안 갔다 — {sorted(got.values())}")
    if "a" not in " ".join(_tool_results(ctx, a, a_tag)):
        raise Fail("권한 규칙을 안 준 세션의 셸이 안 돌았다")
    for s in (a, b):
        meta = ctx.client(s).session(ctx.oc(s)).get("metadata")
        if not isinstance(meta, dict) or meta.get("watchdog") != s.sid:
            raise Fail(f"표식(metadata)이 안 남았다 — {meta!r}")
    return "모델 small/big, 묻는 세션과 안 묻는 세션, 표식"


@check("상태")
def state(ctx):
    tag = _tag("state")
    s = ctx.start("RUN sleep 3 #", tag=tag)
    client = ctx.client(s)
    oc = ctx.oc(s)
    other = client.create("probe-idle", "probe/small")
    ctx.until(lambda: oc in client.active(), "도는 동안 active 에 선다", 10)
    seen = client.active()
    if other in seen:
        raise Fail(f"돈 적 없는 세션이 active 에 있다 — {sorted(seen)}")
    if ctx.row(s)["status"] != "busy":
        raise Fail("도는 세션의 행이 busy 가 아니다")
    ctx.idle(s)
    if client.active():
        raise Fail(f"끝난 뒤에도 active 에 남았다 — {sorted(client.active())}")
    return "도는 것만 active, 끝나면 비고 행은 idle"


def _tool_running(ctx, s):
    return any(b.get("type") == "tool" and (b.get("state") or {}).get("status") == "running"
               for m in ctx.messages(s) for b in m.get("content") or () if isinstance(b, dict))


@check("도는 중에 글 넣기")
def steer(ctx):
    tag = _tag("steer")
    s = ctx.start("RUN echo begun; sleep 3 #", tag=tag)
    ctx.until(lambda: _tool_running(ctx, s), "셸이 도는 것을 본다")
    ctx.send(s, "STEER_NOW")
    ctx.client(s).prompt(ctx.oc(s), f"QUEUE_LATER {tag}", delivery="queue")
    ctx.asked(s, "QUEUE_LATER", "줄에 선 글이 모델에게 간다")
    reqs = ctx.model.requests(tag)
    after_tool = next((r for r in reqs if r["tools"]), None)
    if after_tool is None:
        raise Fail("도구 결과가 모델에게 가지 않았다")
    if not any("STEER_NOW" in u for u in after_tool["users"]):
        raise Fail("바로 끼운 글(steer)이 도구 결과와 함께 가지 않았다")
    if any("QUEUE_LATER" in u for u in after_tool["users"]):
        raise Fail("끝난 뒤 주기(queue)가 도는 턴에 끼었다")
    ctx.idle(s)
    return "steer 는 도구 바로 뒤 요청에, queue 는 턴이 끝난 뒤 새 요청에"


@check("중단하고 다시 잇기")
def interrupted(ctx):
    tag = _tag("cut")
    s = ctx.start("SLOW", tag=tag)
    ctx.asked(s, "SLOW")
    t0 = time.monotonic()
    ok, why = ctx.driver.interrupt(s.id8)
    took = time.monotonic() - t0
    if not ok:
        raise Fail(f"못 끊었다 — {why}")
    if took > 6:
        raise Fail(f"끊는 데 {took:.1f}초")
    ctx.idle(s)
    if _outcomes(ctx.messages(s))[-1:] != ["interrupted"]:
        raise Fail(f"끊은 턴이 interrupted 로 안 섰다 — {_outcomes(ctx.messages(s))}")
    ctx.send(s, "RESUME_AFTER_CUT")
    ctx.asked(s, "RESUME_AFTER_CUT")
    ctx.idle(s)
    if _outcomes(ctx.messages(s))[-1:] != ["succeeded"]:
        raise Fail("다음 글이 성공으로 안 끝났다")
    return f"{took:.1f}초에 멎고 다음 글로 이어짐"


@check("서버를 강제로 죽인 뒤")
def killed(ctx):
    import ar_state
    tag = _tag("kill")
    s = ctx.start("RUN sleep 30 #", tag=tag)
    ctx.until(lambda: _tool_running(ctx, s), "셸이 도는 것을 본다")
    sup = ar_state.read(s.sid)["pid"]
    os.kill(ctx.server_pid(s), signal.SIGKILL)
    ctx.until(lambda: not ar_state.proc_start(sup), "감독까지 내려간다")
    asked = len(ctx.model.requests(tag))
    r = ctx.driver.resume(s.sid, f"RESUME_AFTER_KILL {tag}", ctx.repo)
    if not r.ok:
        raise Fail(f"못 이었다 — {r.out}")
    ctx.asked(s, "RESUME_AFTER_KILL")
    ctx.idle(s)
    after = ctx.model.requests(tag)[asked:]
    if not after or not any("RESUME_AFTER_KILL" in u for u in after[0]["users"]):
        raise Fail("새 글 앞에 돌던 턴이 저절로 이어졌다")
    users = [m.get("text", "") for m in ctx.messages(s) if m.get("type") == "user"]
    if not any("RUN sleep 30" in u for u in users):
        raise Fail(f"죽이기 전의 글이 남지 않았다 — {users}")
    if _outcomes(ctx.messages(s))[-1:] != ["succeeded"]:
        raise Fail("이어 넣은 턴이 성공으로 안 끝났다")
    return "글이 남고 돌던 턴은 안 이어지며 새 글로 이어짐"


@check("도구 막기")
def blocked(ctx):
    tag = _tag("block")
    s = ctx.start(f"RUN echo {FORBIDDEN} > blocked.txt #", tag=tag)
    ctx.idle(s)
    out = " ".join(_tool_results(ctx, s, tag))
    if os.path.exists(ctx.work(s, "blocked.txt")):
        raise Fail("플러그인 훅이 던졌는데 도구가 돌았다")
    if DENIED not in out:
        raise Fail(f"까닭이 모델에게 안 갔다 — {out[:200]}")
    return "도구가 안 돌고 까닭이 모델에게"


@check("맥락 싣기")
def context(ctx):
    tag = _tag("ctx")
    s = ctx.start("안녕", tag=tag)
    ctx.idle(s)
    if not any(CTX_MARK in r["system"] for r in ctx.model.requests(tag)):
        raise Fail("훅이 더한 시스템 글이 모델에게 안 갔다")
    return "훅이 더한 글이 시스템 글에"


class _Events:
    """`/api/event` 를 따로 읽는다."""

    def __init__(self, ctx, s):
        import ar_state
        with open(os.path.join(ctx.scratch, "words", s.sid), encoding="utf-8") as f:
            word = f.read()
        self.got = bytearray()
        self.sock = ar_state.dial(ctx.oc_sock(s))
        self.sock.settimeout(STEP_SEC)
        auth = base64.b64encode(f"opencode:{word}".encode()).decode()
        self.sock.sendall(f"GET /api/event HTTP/1.1\r\nHost: x\r\nAuthorization: Basic {auth}\r\n\r\n".encode())
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        with contextlib.suppress(OSError):
            while b := self.sock.recv(65536):
                self.got += b

    def close(self):
        with contextlib.suppress(OSError):
            self.sock.shutdown(socket.SHUT_RDWR)
        self.sock.close()


@check("턴 끝 훅")
def turn_end(ctx):
    tag = _tag("turn")
    s = ctx.start("안녕", tag=tag)
    ctx.idle(s)
    events = _Events(ctx, s)
    try:
        ctx.until(lambda: b"server.connected" in events.got, "사건 흐름이 열린다", 10)
        ctx.send(s, "NEXT_ONE")
        ctx.until(lambda: b"session.execution.succeeded" in events.got, "끝났다는 사건이 온다")
    finally:
        events.close()
    ctx.idle(s)
    ctx.send(s, "NEXT_TWO")
    ctx.asked(s, "NEXT_TWO")
    ctx.idle(s)
    if _outcomes(ctx.messages(s)) != ["succeeded"] * 3:
        raise Fail(f"글마다 새 턴이 안 섰다 — {_outcomes(ctx.messages(s))}")
    return "끝났다는 사건이 오고, 쉬는 세션에 넣은 글마다 새 턴"


@check("권한 묻기")
def permission(ctx):
    import permask
    import tracker
    tag = _tag("perm")
    s = ctx.start("RUN echo 물음 > asked.txt #", tag=tag, ask=True)
    ctx.until(lambda: ctx.row(s)["status"] == "waiting", "세션이 사람을 기다린다")
    listed = ctx.client(s).permissions()
    if [p.get("action") for p in listed] != ["shell"]:
        raise Fail(f"바깥에서 읽은 요청 목록이 다르다 — {listed}")

    def mine():
        conn = tracker.connect()
        try:
            return next((r for r in permask.open_rows(conn) if r["session_id"] == s.sid), None)
        finally:
            conn.close()

    ask = ctx.until(mine, "요청이 관제소 표에 선다")
    ctx.driver.answer(s.sid, ask["id"], "deny", "PERMISSION_REFUSED_REASON", None)
    ctx.until(lambda: any("PERMISSION_REFUSED_REASON" in t for t in _tool_results(ctx, s, tag)), "거절 까닭이 모델에게 간다")
    ctx.idle(s)
    if os.path.exists(ctx.work(s, "asked.txt")):
        raise Fail("거절했는데 명령이 돌았다")
    return "목록을 읽어 거절, 까닭이 모델에게, 명령은 안 돎"


@check("하위 일꾼")
def subagent(ctx):
    tag = _tag("sub")
    s = ctx.start("SUBRUN 일꾼아 인사해 #", tag=tag)
    child = ctx.until(lambda: [r for r in ctx.model.requests(tag) if r["model"] == HELPER_UP], "일꾼이 다른 모델로 뜬다")
    if any("SUBRUN" in u for u in child[0]["users"]):
        raise Fail("일꾼의 요청에 부모 대화가 섞였다")
    ctx.until(lambda: [r for r in ctx.model.requests("background-result")
                       if r["model"] != HELPER_UP and any(f"일꾼 답 {tag}" in u for u in r["users"])],
              "일꾼의 결과가 부모에게 간다")
    ctx.idle(s)
    return "다른 모델의 일꾼이 뒤에서 돌고 결과가 부모에게"


@check("규칙 파일")
def rules_file(ctx):
    tag = _tag("rule")
    s = ctx.start("안녕", tag=tag)
    ctx.idle(s)
    if not any(RULE_MARK in r["system"] or any(RULE_MARK in u for u in r["users"]) for r in ctx.model.requests(tag)):
        raise Fail("저장소의 CLAUDE.md 가 모델에게 안 갔다")
    return "저장소의 CLAUDE.md 가 요청에"


def expected_cost():
    """단계 하나의 금액. 입력에서 캐시 몫을 뺀 것에 입력 단가, 캐시 몫에 캐시 단가, 출력에 출력 단가."""
    fresh = USAGE["prompt"] - USAGE["cached"]
    return (fresh * PRICE["in"] + USAGE["cached"] * PRICE["cached"] + USAGE["completion"] * PRICE["out"]) / 1e6


@check("토큰과 금액")
def money(ctx):
    tag = _tag("cost")
    s = ctx.start("RUN echo 값 #", tag=tag)
    ctx.idle(s)
    steps = [m for m in ctx.messages(s) if m.get("type") == "assistant"]
    if len(steps) != 2:
        raise Fail(f"단계가 2개여야 한다 — {len(steps)}")
    fresh = USAGE["prompt"] - USAGE["cached"]
    for m in steps:
        t = m.get("tokens") or {}
        got = (t.get("input"), t.get("output"), (t.get("cache") or {}).get("read"))
        if got != (fresh, USAGE["completion"], USAGE["cached"]):
            raise Fail(f"단계의 토큰이 다르다 — {got}")
        cost = m.get("cost")
        if not isinstance(cost, (int, float)) or abs(cost - expected_cost()) > 1e-6:
            raise Fail(f"단계의 금액이 {cost!r}, 설정 단가로는 {expected_cost():.6f}")
    return f"단계마다 입력 {fresh}, 캐시 {USAGE['cached']}, 출력 {USAGE['completion']}, {expected_cost():.4f}달러"


HOLD = "until [ -e GO ]; do sleep 0.1; done"       # `_go` 를 부를 때까지 안 끝나는 명령


def _go(ctx, s):
    with open(ctx.work(s, "GO"), "w", encoding="utf-8"):
        pass


@beyond("뒤로 보낸 명령의 목록")
def jobs_listed(ctx):
    """`GET /api/experimental/job` — 감독은 여기 선 것이 있는 동안 쉼으로 내려가지 않는다(`ar_super.job_holds`)."""
    tag = _tag("job")
    s = ctx.start(f"BGRUN {HOLD} #", tag=tag)
    client = ctx.client(s)
    ctx.idle(s)
    got = client.jobs()
    if len(got) != 1 or HOLD not in str(got[0].get("command")):
        raise Fail(f"턴이 끝난 뒤에도 도는 명령이 목록에 없다 — {got}")
    asked = len(ctx.model.requests(tag))
    _go(ctx, s)
    ctx.until(lambda: not client.jobs(), "끝난 명령이 목록에서 빠진다", 10)
    ctx.until(lambda: len(ctx.model.requests(tag)) > asked, "끝난 결과가 새 턴으로 모델에게 간다", 10)
    return "턴이 끝난 뒤에도 도는 동안 서고, 끝나면 빠지고 결과가 새 턴으로"


@beyond("팀 규칙이 주 세션과 일꾼에게")
def rules_carried(ctx):
    """플러그인(`oc_plugin`)의 `context` 훅과 감독이 적은 두 글. 일꾼에게는 짧은 판만 간다(이슈 #20643)."""
    import ar_box
    import ar_rules
    tag = _tag("carry")
    s = ctx.start("SUBRUN 일꾼아 인사해 #", tag=tag)
    child = ctx.until(lambda: [r for r in ctx.model.requests(tag) if r["model"] == HELPER_UP], "일꾼이 뜬다")[0]
    ctx.idle(s)
    main = next(r for r in ctx.model.requests(tag) if r["model"] != HELPER_UP)
    texts = {}
    for name in (ar_rules.MAIN, ar_rules.SUB):
        with open(os.path.join(ar_box.load(s.sid).run, name), encoding="utf-8") as f:
            texts[name] = f.read().strip()
    long, short = texts[ar_rules.MAIN], texts[ar_rules.SUB]
    if "관제소 팀 규칙" not in long or "## 이 세션의 자리와 낱말" not in long:
        raise Fail("주 세션의 글에 팀 규칙이나 낱말표가 없다")
    if "subagent 짧은 판" not in short or "## 이 세션의 자리와 낱말" not in short or "subagent 짧은 판" in long:
        raise Fail("일꾼의 글이 짧은 판이 아니다")
    if long not in main["system"] or short in main["system"]:
        raise Fail("주 세션의 요청에 주 세션의 글이 안 갔다")
    if short not in child["system"] or long in child["system"]:
        raise Fail("일꾼의 요청에 짧은 판이 안 갔거나 주 세션의 글이 갔다")
    return "주 세션은 팀 규칙과 낱말표, 일꾼은 짧은 판"


@beyond("잃을 것이 있는 워크트리 지우기 막기")
def worktree_guard(ctx):
    """플러그인의 `execute.before` 가 Claude 의 막이를 부른다. 상자의 클론을 지킬 저장소로 아는가까지다(이슈 #20643)."""
    tag = _tag("guard")
    s = ctx.start("RUN git worktree add -q -b side .worktrees/side && git worktree add -q -b clean .worktrees/clean "
                  "&& echo x > .worktrees/side/new.txt #", tag=tag)
    ctx.idle(s)
    kept = ctx.work(s, ".worktrees", "side", "new.txt")
    if not os.path.exists(kept):
        raise Fail("막이가 볼 워크트리를 못 만들었다")
    for i, text in enumerate(("RUN git worktree remove --force .worktrees/side #", "RUNIN .worktrees :: git worktree remove --force side #")):
        ctx.send(s, f"AGAIN{i} {text}")
        ctx.asked(s, f"AGAIN{i}")
        got = ctx.until(lambda: [t for r in ctx.model.requests(tag) if f"AGAIN{i}" in r["users"][-1] for t in r["tools"][i + 1:]],
                        "지우기의 결과가 모델에게 간다")
        ctx.idle(s)
        if not os.path.exists(kept):
            raise Fail(f"커밋 안 한 것이 든 워크트리가 지워졌다 — {text}")
        if "WORKTREE ARCHIVE" not in got[-1]:
            raise Fail(f"막은 까닭이 모델에게 안 갔다 — {got[-1][:200]}")
    ctx.send(s, "CLEAN RUN git worktree remove .worktrees/clean #")
    ctx.asked(s, "CLEAN")
    ctx.until(lambda: not os.path.exists(ctx.work(s, ".worktrees", "clean")), "잃을 것이 없는 워크트리는 지워진다")
    return "잃을 것이 있으면 안 지워지고 까닭이 모델에게, 없으면 지워짐"


@beyond("관제소 스킬과 리뷰어가 목록에")
def skills_listed(ctx):
    """설정의 `skills` 와 `agents`(이슈 #20643). 스킬은 시스템 글의 목록에, 일꾼은 `subagent` 도구의 설명에 선다."""
    import ar_rules
    tag = _tag("skill")
    s = ctx.start("안녕", tag=tag)
    ctx.idle(s)
    first = ctx.model.requests(tag)[0]
    missing = [n for n in ("session-report", "handoff") if f"<id>{n}</id>" not in first["system"]]
    if missing:
        raise Fail(f"스킬이 목록에 없다 — {missing}")
    if f"- {ar_rules.REVIEWER}: " not in first["offered"]:
        raise Fail("리뷰어가 일꾼 목록에 없다")
    return "session-report, handoff 와 리뷰어가 모델에게"


@beyond("모델이 돌린 명령의 표식")
def commands_marked(ctx):
    """환경변수 `OPENCODE_SESSION_ID` — 감독은 이것으로 상자를 내릴 때 끝난 명령을 가려 기록에 적는다(`ar_box.commands`)."""
    import ar_box
    import ar_state
    tag = _tag("mark")
    s = ctx.start(f"RUN {HOLD} #", tag=tag)
    pid = ar_state.read(s.sid)["pid"]
    ctx.until(lambda: _tool_running(ctx, s), "셸이 도는 것을 본다")
    got = ctx.until(lambda: ar_box.commands(pid), "도는 명령이 표식으로 보인다", 5)
    if len(got) != 1 or HOLD not in next(iter(got.values())):
        raise Fail(f"표식이 모델의 명령 하나만 가리켜야 한다 — {sorted(got.values())}")
    _go(ctx, s)
    ctx.idle(s)
    if got := ar_box.commands(pid):
        raise Fail(f"명령이 끝난 뒤에도 표식을 단 것이 있다(OpenCode 의 도우미일 수 있다) — {sorted(got.values())}")
    return "도는 명령 하나만 표식을 달고, 끝나면 표식을 단 것이 없다"


@beyond("대화 글로만 물은 턴 되돌리기")
def question_sent_back(ctx):
    """`POST …/synthetic` 이 쉬는 세션의 턴을 열고 사람 글(`user`)과 섞이지 않는 줄로 선다(`ar_super.send_back`)."""
    import tracker
    import transcript
    tag = _tag("ask")
    s = ctx.start("인사해", tag=tag)
    ctx.idle(s)
    with contextlib.closing(tracker.connect()) as conn:
        iid = tracker.create(conn, "점검", size="S")
        tracker.attach_session(conn, iid, s.id8, {"sid": s.sid, "name": tag, "started": ""})
        conn.commit()

    def ask(n):
        """사람 글을 하나 넣고 턴이 끝난 뒤 → 그 턴에 감독이 넣은 글들."""
        old = len(ctx.messages(s))
        ctx.send(s, f"NAG {n}")
        ctx.until(lambda: any(m["type"] == "user" and f"NAG {n}" in m["text"] for m in ctx.messages(s)), "글이 목록에 선다")
        ctx.idle(s)                                      # 되돌리는 사이에 쉬는 것으로 보이면 아래에서 진다
        new = ctx.messages(s)[old:]
        return [m["text"] for m in new if m["type"] == "synthetic"], sum(m["type"] == "assistant" for m in new)

    backs, answers = ask("하나")
    if len(backs) != 1 or f"issue-ask {iid}" not in backs[0] or answers != 2:
        raise Fail(f"또 물어도 한 번만 되돌려야 한다 — 되돌린 글 {len(backs)}개, 답 {answers}개")
    if not any(backs[0] in u for r in ctx.model.requests(tag) for u in r["users"]):
        raise Fail("되돌린 글이 모델에게 안 갔다")
    last = transcript.turns(transcript.tail_rows(ctx.driver.rows(s.sid)))[-1]
    with open(ctx.driver.rows(s.sid), encoding="utf-8") as f:
        if "[watchdog]" in f.read() or not last["end"] or sum(e["t"] != "say" for e in last["entries"]) != 1:
            raise Fail("기록에 사람 글 하나와 짧은 줄로 된 한 턴이 서야 한다")
    with contextlib.closing(tracker.connect()) as conn:
        tracker.add_decision(conn, iid, title="어느 쪽", body="점검")
        conn.commit()
    backs, answers = ask("둘")
    if backs or answers != 1:
        raise Fail(f"결정 카드가 있는데 되돌렸다 — {backs}")
    return "한 번만 되돌리고, 카드가 있으면 되돌리지 않는다. 기록은 한 턴이다"


@beyond("상자 안의 맥락 크기")
def context_size(ctx):
    """감독이 적은 `ctx.json` 을 상자 안의 `ctx` 가 읽는다. 크기는 마지막으로 끝난 답의 토큰이다(`ar_super.measure`)."""
    tag = _tag("ctx")
    s = ctx.start("인사해", tag=tag)
    ctx.idle(s)
    ctx.send(s, "RUN ctx --json #")
    want = USAGE["prompt"] + USAGE["completion"]
    out = ctx.until(lambda: [t for t in _tool_results(ctx, s, tag) if "used" in t or "ctx" in t or "맥락" in t], "`ctx` 가 답한다")[0]
    m = re.search(r'\{"session".*\}', out)
    got = json.loads(m[0]) if m else {}
    if got.get("used") != want or got.get("limit") != 200000 or got.get("session") != s.sid:
        raise Fail(f"상자 안의 `ctx` 가 {want} 토큰을 말해야 한다 — {out[:300]}")
    return f"사용 {got['used']} / {got['limit']} 토큰"


@beyond("이어달리기로 넘긴 브랜치와 인계문")
def handed_over(ctx):
    """옛 세션이 상자 안에서 커밋하고 `handoff-relay save` 로 인계문을 저장하면, 구동기의 `heir` 가 그 자리에서 새 세션을 세운다.

    여기에는 콘솔이 없어 재지 못하는 것이 있다. 상자 안의 `handoff-relay` 가 관제소를 부르는 것, 중계가 옛 세션의 id 를 채우는 것, 관제소의
    허가와 기록과 늦춘 정지다. 그래서 상자가 보냈을 네 값을 점검이 대신 건넨다. 그쪽은 `tests/test_relay_heir.py`,
    `tests/test_relay_box.py`, `test_ar_routes.py` 가 저마다 가짜로 잰다."""
    import ar_state
    tag, heir_tag = _tag("old"), _tag("heir")
    note = "# HANDOFF — 점검"
    s = ctx.start("RUN git switch -qc feat && echo done > work.txt && git add work.txt && git commit -qm work "
                  f"&& echo '{note}' > HANDOFF.md && handoff-relay save && echo HEAD_IS $(git rev-parse HEAD) #", tag=tag)
    ctx.idle(s)
    out = " ".join(_tool_results(ctx, s, tag))
    m = re.search(r"HEAD_IS ([0-9a-f]{40})", out)
    if not m or "refs/handoff/feat" not in out:
        raise Fail(f"상자 안에서 커밋하고 인계문을 저장하지 못했다 — {out[:300]}")
    prompt = f"이어 받아라 RUN git symbolic-ref HEAD; git rev-parse HEAD; cat HANDOFF.md work.txt; git status --porcelain # {heir_tag}"

    def relay():
        got = ctx.driver.start(prompt, "probe-heir", cwd="/nowhere", display=heir_tag, heir=(s.id8, "feat", m[1], note + "\n"))
        if got.rc:
            raise Fail(f"이을 세션을 못 띄웠다 — {got.out}")
        return got.id8

    new = Session(relay(), "", heir_tag)
    if relay() != new.id8:
        raise Fail("같은 것을 다시 넘기니 둘째 세션이 떴다")
    new.sid = ar_state.sid_of(new.id8)
    ctx.idle(new)
    first = ctx.model.requests(heir_tag)[0]
    if prompt not in first["users"] or first["tools"]:
        raise Fail(f"첫 요청에 인계 글이 없다 — {first['users']}")
    seen = " ".join(_tool_results(ctx, new, heir_tag)[0].split())
    if not seen.startswith(f"refs/heads/feat {m[1]} {note} done") or "??" in seen:
        raise Fail(f"새 상자가 넘긴 커밋의 브랜치에 인계문과 함께 서지 않았다 — {seen[:300]}")
    if not ctx.row(s)["pid"]:
        raise Fail("넘긴 세션이 스스로 끝났다. 멈추는 것은 관제소다")
    return "그 브랜치의 그 커밋에 인계문과 함께 서고, 다시 넘겨도 하나다"


# ---------------------------------------------------------------- 감독

def supervise():
    """점검의 감독 — 진짜 감독에 비밀번호 적기, 일꾼 모델, 점검이 죽으면 함께 죽기를 끼운다."""
    import ar_box
    import ar_relay
    import ar_super
    scratch, owner = os.environ["APIRUN_PROBE_DIR"], int(os.environ["APIRUN_PROBE_PID"])
    command, config, body, boot = ar_super.command, ar_box.opencode_config, ar_relay.model_body, ar_super.Supervisor.boot

    def keeping(box, fd, word, wall):
        fd2 = os.open(os.path.join(scratch, "words", box.sid), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.write(fd2, word.encode())
        os.close(fd2)
        return command(box, fd, word, wall)

    def with_helper(box, model_name, place):
        got = config(box, model_name, place)
        models = got["providers"][ar_box.PROVIDER]["models"]
        models[HELPER] = {**next(iter(models.values())), "name": HELPER}
        return got

    def also_helper(raw, *, model_name, model, **more):
        with contextlib.suppress(ValueError, AttributeError):
            if json.loads(raw).get("model") == HELPER:
                model_name, model = HELPER, HELPER_UP
        return body(raw, model_name=model_name, model=model, **more)

    def watched(self, *a):
        def watch():
            while os.path.exists(f"/proc/{owner}/stat"):
                time.sleep(0.5)
            os.kill(os.getpid(), signal.SIGKILL)      # 상자도 함께 죽는다
        threading.Thread(target=watch, daemon=True).start()
        return boot(self, *a)

    ar_super.command, ar_box.opencode_config, ar_relay.model_body, ar_super.Supervisor.boot = keeping, with_helper, also_helper, watched
    ar_super.IDLE_SEC = 120          # 점검 도중에 쉬어 내려가지 않게
    code = ar_super.main()
    sys.stderr.flush()
    os._exit(code)


# ---------------------------------------------------------------- 준비와 치우기

def scratch_env(scratch, base=None, port=0):
    """점검이 쓰는 환경 — 부른 쪽의 관제소와 Claude 설정은 하나도 넘기지 않는다."""
    base = os.environ if base is None else base
    env = {k: v for k, v in base.items() if not k.startswith(("WATCHDOG_", "CLAUDE", "COPY_", "OPS_SVC", "ANTHROPIC", "APIRUN_"))}
    wd, claude, bin_ = os.path.join(scratch, "wd"), os.path.join(scratch, "claude"), os.path.join(scratch, "bin")
    env.update(
        HOME=os.path.join(scratch, "user"), WATCHDOG_HOME=wd, WATCHDOG_SITE=os.path.join(scratch, "site.toml"),
        WATCHDOG_TRACKER_DB=os.path.join(scratch, "tracker.db"), WATCHDOG_SEARCH_DIR=os.path.join(scratch, "search"),
        CLAUDE_CONFIG_DIR=claude, WATCHDOG_CLAUDE_HOME=claude, WATCHDOG_CLAUDE_SESSIONS=os.path.join(claude, "sessions"),
        WATCHDOG_CLAUDE_JOBS=os.path.join(claude, "jobs"), WATCHDOG_CLAUDE_BIN=os.path.join(bin_, "claude"),
        WATCHDOG_CLAUDE_WRAPPER=os.path.join(bin_, "claude-run"), PATH=f"{bin_}:{base.get('PATH', '/usr/bin:/bin')}",
        WATCHDOG_TLS_CERT=os.path.join(scratch, "none.crt"), WATCHDOG_TLS_KEY=os.path.join(scratch, "none.key"),
        OPS_SVC_PORT=str(port), WATCHDOG_OPS=f"http://127.0.0.1:{port}",
        APIRUN_PROBE_DIR=scratch, APIRUN_PROBE_PID=str(os.getpid()))
    return env


def site_toml(model_port):
    return ("[plugins.apirun.places.probe]\n"
            f'base_url = "http://127.0.0.1:{model_port}/v1"\n'
            'models = ["small", "big", "helper"]\ncontext = 200000\n'
            f"price = {{ in = {PRICE['in']}, out = {PRICE['out']}, cached = {PRICE['cached']} }}\n")


def _git(repo, *args):
    subprocess.run(["git", "-c", "user.name=probe", "-c", "user.email=probe@localhost", "-c", "core.hooksPath=/dev/null",
                    *args], cwd=repo, check=True, capture_output=True, timeout=30)


def make_repo(repo):
    """점검 세션의 저장소 — 플러그인, 일꾼, 규칙 파일이 커밋돼 있어 상자의 클론에도 있다."""
    files = {".opencode/plugins/probe.js": PLUGIN_JS % tuple(map(json.dumps, (FORBIDDEN, DENIED, CTX_MARK))),
             ".opencode/agents/helper.md": f"---\ndescription: helper\nmode: subagent\nmodel: wd/{HELPER}\n---\n일을 돕는다\n",
             "CLAUDE.md": f"# 규칙\n\n{RULE_MARK}\n"}
    for rel, text in files.items():
        p = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "probe")
    _git(repo, "config", "user.email", "probe@localhost")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "점검")


def prepare(scratch, binary, model_port):
    """스크래치 자리를 만들고 이 프로세스의 환경을 그쪽으로 돌린다. 그 뒤에야 관제소 모듈을 싣는다."""
    for d in ("wd", "user", "bin", "words", "claude/sessions", "claude/jobs", "repo"):
        os.makedirs(os.path.join(scratch, d), 0o700, exist_ok=True)
    for n in ("claude", "claude-run"):                   # 점검 중에 Claude 를 부르면 지고 끝난다
        p = os.path.join(scratch, "bin", n)
        with open(p, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(p, 0o755)
    with open(os.path.join(scratch, "site.toml"), "w", encoding="utf-8") as f:
        f.write(site_toml(model_port))
    ver = os.path.join(scratch, "wd", "apirun", "opencode", "probe")
    os.makedirs(ver, 0o700, exist_ok=True)
    os.symlink(binary, os.path.join(ver, "opencode"))
    os.symlink("probe", os.path.join(os.path.dirname(ver), "current"))
    make_repo(os.path.join(scratch, "repo"))
    with socket.socket() as s:                            # 콘솔은 없다. 상자의 콘솔 부름이 진짜 콘솔에 닿지 않게 빈 포트를 준다
        s.bind(("127.0.0.1", 0))
        closed = s.getsockname()[1]
    env = scratch_env(scratch, port=closed)
    os.environ.clear()
    os.environ.update(env)
    sys.path[:0] = [PLUGIN_DIR, CODE_ROOT]
    with open(os.path.join(scratch, "super.py"), "w", encoding="utf-8") as f:
        f.write(f"import sys\nsys.path[:0] = [{PLUGIN_DIR!r}, {CODE_ROOT!r}]\nimport probe\n{SUPER_EXTRA}\nprobe.supervise()\n")
    import ar_driver
    import tracker
    ar_driver.SUPER = os.path.join(scratch, "super.py")
    tracker.connect().close()                             # 표를 먼저 만든다. 감독들이 함께 만들며 다투지 않게
    if why := ar_driver.why_not():
        raise Fail(why)
    return ar_driver.ApiDriver()


def leftovers(scratch):
    """명령 줄에 스크래치 자리가 적힌 프로세스(감독, bwrap, git). 나와 내 조상은 뺀다."""
    mine, parents = {os.getpid()}, dict(_processes())
    p = os.getpid()
    while p := parents.get(p, 0):
        mine.add(p)
    return [pid for pid in parents if pid not in mine and any(scratch in a for a in _cmdline(pid))]


def cleanup(scratch):
    """띄운 것을 모두 죽이고(상자는 bwrap 과 함께 죽는다) 자리를 지운다. 늦게 뜬 것까지 비워질 때까지 되풀이한다."""
    end = time.monotonic() + 10
    quiet = 0
    while quiet < 3 and time.monotonic() < end:
        found = leftovers(scratch)
        for pid in found:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        quiet = 0 if found else quiet + 1
        time.sleep(0.1)
    with contextlib.suppress(OSError):                   # systemd 의 범위(scope)는 비면 걷힌다. 남았으면 멈춘다
        ids = [n[:8] for n in os.listdir(os.path.join(scratch, "words"))]
        if ids:
            subprocess.run(["systemctl", "--user", "stop", *(f"watchdog-api-{i}-*.scope" for i in ids)],
                           capture_output=True, timeout=10)
    for _ in range(3):
        for top, dirs, _files in os.walk(scratch):
            for d in dirs:
                p = os.path.join(top, d)
                if not os.path.islink(p):
                    with contextlib.suppress(OSError):
                        os.chmod(p, 0o700)
        shutil.rmtree(scratch, ignore_errors=True)
        if not os.path.exists(scratch):
            return
        time.sleep(0.2)
    print(f"점검 자리를 다 못 지웠다 — {scratch}", file=sys.stderr)


def make_scratch(base):
    """`base` 아래 이번 점검의 자리. 주인이 죽은 묵은 자리(`kill -9` 된 점검)는 지운다."""
    os.makedirs(base, 0o700, exist_ok=True)
    for n in os.listdir(base):
        m = re.match(r"run-(\d+)-", n)
        if m and not os.path.exists(f"/proc/{m[1]}/stat"):
            cleanup(os.path.join(base, n))
    return tempfile.mkdtemp(prefix=f"run-{os.getpid()}-", dir=base)


def current_binary():
    sys.path[:0] = [PLUGIN_DIR, CODE_ROOT]
    import ar_conf
    return ar_conf.opencode_bin()


def _interrupt(signum, _frame):
    raise KeyboardInterrupt(signum)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="probe.py", description="OpenCode 실물 점검 — 설계서 3.2 의 표와 감독이 더 기대는 것")
    ap.add_argument("--opencode", help="점검할 실행 파일(없으면 쓰는 판)")
    ap.add_argument("--scratch", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    t0 = time.monotonic()
    # 상자는 /tmp 아래의 저장소를 받지 않는다. 집 아래에 둔다
    base = a.scratch or os.path.expanduser("~/.cache/watchdog-apirun-probe")
    try:
        binary = os.path.realpath(a.opencode or current_binary())
    except Exception as e:  # noqa: BLE001
        print(f"점검할 실행 파일이 없다 — {e}", file=sys.stderr)
        return 1
    if not os.path.isfile(binary):
        print(f"점검할 실행 파일이 없다 — {binary}", file=sys.stderr)
        return 1
    old = {s: signal.signal(s, _interrupt) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    scratch = model = None
    ctx = None
    try:
        scratch = make_scratch(base)
        model = FakeModel()
        ctx = Ctx(scratch, model)
        try:
            ctx.driver = prepare(scratch, binary, model.port)
        except Exception as e:  # noqa: BLE001 — 준비가 안 되면 모든 줄이 실패다
            traceback.print_exc()
            return report([(n, False, f"준비를 못 했다 — {e}") for n, _ in every()])
        ctx.repo = os.path.join(scratch, "repo")
        results = run_checks(every(), ctx)
        ver = ",".join(sorted(ctx.version)) or "모름"
        return report(results, tail=f" · OpenCode {ver} · {time.monotonic() - t0:.1f}초")
    except KeyboardInterrupt:
        print("점검을 끊었다", file=sys.stderr)
        return 1
    finally:
        for s in old:
            signal.signal(s, signal.SIG_IGN)
        if ctx:
            ctx.stop.set()
        if scratch:
            cleanup(scratch)
        if model:
            model.close()
        with contextlib.suppress(OSError):
            os.rmdir(base)
        for s, h in old.items():
            signal.signal(s, h)


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)                                        # 시한을 넘긴 점검 스레드를 기다리지 않는다
