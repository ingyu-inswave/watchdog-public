"""가짜 OpenCode 서버(이슈 #20637) — AF_UNIX 듣는 소켓 위에서 실물 2.6.7 과 같은 끝점과 꼴로 답한다. 꼴은 `data/` 의 캡처와 맞춘다
(`test_ar_oc.py` 가 잰다). 모델도 여기 들어 있어, 받은 글의 낱말로 할 일을 고른다.

    SHELL   셸 도구를 한 번 부르고 답한다. 세션의 권한 규칙이 셸을 `ask` 로 적었으면 묻는다
    ASK     규칙과 상관없이 권한을 묻고 셸 도구를 부른다
    SLOW    답을 반쯤 쓰고 `slow_s` 초를 끈다. SHELL·ASK 와 함께면 도구가 그만큼 돈다. 끊으면 곧 멎는다
    FAIL    모델 서버가 거절한 턴
    SUB …   하위 일꾼을 띄운다. 뒤의 글이 일꾼의 글이다(`SUB ASK` 면 일꾼이 권한을 묻는다)
    JOB 3   명령을 뒤로 보내고 답한다. 3초 뒤 끝나면 `job` 목록에서 빠지고 스스로 턴을 연다
    QUIZ    사람에게 묻는 말로 답한다. 사람 글이 아닌 것을 받은 뒤에는 묻지 않는다
    NAG     무엇을 받든 다음 사람 글이 올 때까지 묻는 말로 답한다
    TOK 500 그 부름의 토큰이 500개다
    LOOP 9  같은 셸 명령을 아홉 번 잇달아 부르고 답한다. VARY 와 함께면 부를 때마다 명령이 다르다
    CROWD   이 글부터는 글마다 대화를 줄이다 진다
    AMP     `cmd &` 처럼 명령을 떼어 놓고 답한다. 목록에 없다
    그 밖   「끝났다」

상태는 바뀔 때마다 폴더에 적는다. 같은 폴더로 다시 띄우면 세션이 남아 있고, 돌던 턴은 멎은 채다.

    f = FakeOc(tmp_path / "oc"); f.connect  →  ar_oc.Client(f.connect, "pw")
    f.kill()                                 강제로 죽인 꼴(닫는 줄을 못 쓴다)
    python3 fake_oc.py --dir <폴더> (--fd <듣는 소켓> | --sock <경로>)   암호는 환경변수 OPENCODE_PASSWORD
"""
import argparse
import base64
import contextlib
import copy
import http.server
import json
import os
import re
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
import urllib.parse

VERSION = "2.6.7"
STEP_S = 0.005                     # 토막마다 쉬는 시간 — 도는 중을 볼 수 있을 만큼만
ABORT = {"type": "aborted", "message": "Step interrupted"}
SUB_NOTE = ("The subagent is working in the background (sessionID: %s). You will receive a <background-result kind=\"subagent\"> message "
            "when it goes idle, and again after each later round of work.")


class _Dead(Exception):
    """서버가 죽었다 — 돌던 턴은 아무것도 더 적지 못한다."""


class _Cut(Exception):
    """턴이 끊겼다."""


class _Refused(Exception):
    def __init__(self, status, tag, message, **more):
        self.status, self.body = status, {"_tag": tag, **more, "message": message}


class FakeOc:
    def __init__(self, root, word="pw", *, listener=None, slow_s=20.0):
        self.root, self.word, self.slow_s = str(root), word, slow_s
        os.makedirs(self.root, exist_ok=True)
        self.lock = threading.RLock()
        self.sizes = {}            # 메시지 id → 그 답의 토큰(TOK)
        self.dead = False
        self.asked = {}            # 요청 id → {"req", "ev", "answer"}
        self.runs = {}             # 도는 세션 → 끊으라는 신호
        self.jobs = {}             # 뒤로 보낸 명령 — id → `job` 끝점이 주는 꼴
        self.no_jobs = False       # 그 끝점이 없는 판
        self.sessions = {}
        for n in sorted(os.listdir(self.root)):
            if n.startswith("ses_") and n.endswith(".json"):
                with open(os.path.join(self.root, n), encoding="utf-8") as f:
                    s = json.load(f)
                self.sessions[s["info"]["id"]] = s
        self._clock = max((m["time"]["created"] for s in self.sessions.values() for m in s["messages"]), default=0)
        self._n = sum(s["used"] for s in self.sessions.values())
        self._own = None
        if listener is None:
            self._own = tempfile.TemporaryDirectory(prefix="foc-")      # 시험 폴더는 길어 소켓 경로 한도(107)를 넘는다
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            listener.bind(os.path.join(self._own.name, "s"))
            listener.listen(64)
        self.address = listener.getsockname()
        self.httpd = _Httpd(listener, self)
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    # ---------------------------------------------- 시험이 쓰는 것

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.connect(self.address)
        except OSError:
            s.close()
            raise
        return s

    def kill(self):
        """강제로 죽인다. 도는 턴은 닫히지 않은 채 폴더에 남는다."""
        with self.lock:
            self.dead = True
            for ev in self.runs.values():
                ev.set()
            for a in self.asked.values():
                a["ev"].set()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.httpd.drop()
        self.thread.join(5)
        if self._own:
            self._own.cleanup()

    def texts(self, sid):
        """세션이 읽은 사람 글."""
        with self.lock:
            return [m["text"] for m in self.sessions[sid]["messages"] if m["type"] == "user"]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.kill()

    # ---------------------------------------------- 저장

    def now(self):
        with self.lock:
            self._clock = max(int(time.time() * 1000), self._clock + 1)
            return self._clock

    def new_id(self, kind, s=None):
        with self.lock:
            self._n += 1
            if s is not None:
                s["used"] += 1
            return f"{kind}_{self._n:012x}{os.urandom(7).hex()}"

    @contextlib.contextmanager
    def edit(self, s):
        """세션을 고치고 적는다. 죽은 뒤에는 고치지 못한다."""
        with self.lock:
            if self.dead:
                raise _Dead
            yield
            p = os.path.join(self.root, s["info"]["id"] + ".json")
            with open(p + ".new", "w", encoding="utf-8") as f:
                json.dump(s, f)
            os.replace(p + ".new", p)

    def get(self, sid):
        if sid not in self.sessions:
            raise _Refused(404, "SessionNotFoundError", f"Session not found: {sid}", sessionID=sid)
        return self.sessions[sid]

    # ---------------------------------------------- 끝점의 일

    def create(self, body):
        if body.get("model") is not None and not isinstance(body["model"], dict):
            raise _Refused(400, "InvalidRequestError", 'Expected Model.Ref | null\n  at ["model"]', kind="Payload")
        at = self.now()
        info = {"id": self.new_id("ses"), "projectID": "0" * 40, "cost": 0, "tokens": _tokens(0, 0), "time": {"created": at, "updated": at},
                "location": {"directory": (body.get("location") or {}).get("directory") or os.getcwd()}}
        info.update({k: body[k] for k in ("parentID", "title", "model", "metadata", "permissions") if body.get(k) is not None})
        s = {"info": info, "messages": [], "inbox": [], "used": 1}
        with self.edit(s):
            self.sessions[info["id"]] = s
        return info

    def put(self, sid, kind, payload, delivery, resume=True):
        """줄에 넣고, 쉬는 세션이면 돌린다. `resume` 이 거짓이면 줄에만 세운다."""
        with self.lock:
            s = self.get(sid)
            item = {"id": self.new_id("msg", s), "sessionID": sid, "time": {"created": self.now()}, "type": kind, "payload": payload,
                    "delivery": delivery}
            with self.edit(s):
                s["inbox"].append(item)
            if resume and sid not in self.runs:
                self.runs[sid] = threading.Event()
                threading.Thread(target=self.run, args=(s, self.runs[sid]), daemon=True).start()
            return item

    def interrupt(self, sid):
        with self.lock:
            self.get(sid)
            ev = self.runs.get(sid)
            if ev is None or ev.is_set():
                return False
            ev.set()
            for a in self.asked.values():
                if a["req"]["sessionID"] == sid:
                    a["ev"].set()
            return True

    def reply(self, sid, rid, body):
        if body.get("decision") not in ("once", "always", "reject"):
            raise _Refused(400, "InvalidRequestError", 'Expected "once" | "always" | "reject"', kind="Payload")
        with self.lock:
            self.get(sid)
            a = self.asked.get(rid)
            if a is None or a["req"]["sessionID"] != sid or a["answer"] is not None:
                raise _Refused(404, "PermissionNotFoundError", f"Permission request not found: {rid}", requestID=rid)
            a["answer"] = body
            a["ev"].set()

    def page(self, sid, q):
        """한 쪽. 실물처럼 마지막 쪽도 다음 표를 주고, 그다음은 빈 쪽이다."""
        with self.lock:
            rows = copy.deepcopy(self.get(sid)["messages"])
        limit = int(q.get("limit", "50"))
        if not 1 <= limit <= 200:
            raise _Refused(400, "InvalidRequestError", "Expected a value between 1 and 200", kind="Query")
        order, after = q.get("order", "desc"), None
        if q.get("cursor"):
            try:
                c = json.loads(base64.urlsafe_b64decode(q["cursor"] + "==="))
                order, after, back = c["order"], c["id"], c["direction"] == "previous"
            except (ValueError, KeyError):
                raise _Refused(400, "InvalidCursorError", "Invalid cursor") from None
        if order == "desc":
            rows.reverse()
        if after is not None:
            i = next(i for i, m in enumerate(rows) if m["id"] == after)
            rows = rows[max(0, i - limit):i] if back else rows[i + 1:i + 1 + limit]
        rows = rows[:limit]

        def mark(m, way):
            return base64.urlsafe_b64encode(json.dumps({"id": m["id"], "order": order, "direction": way}).encode()).decode().rstrip("=")
        return {"data": rows, "cursor": {"previous": mark(rows[0], "previous") if rows else None, "next": mark(rows[-1], "next") if rows else None}}

    # ---------------------------------------------- 턴

    def run(self, s, ev):
        sid = s["info"]["id"]
        with contextlib.suppress(_Dead):
            while True:
                try:
                    self.repair(s)
                    end = self.turns(s, ev)
                except _Cut:
                    end = {"outcome": "interrupted"}
                with self.edit(s):
                    self.add(s, "idle", **end)
                    s["info"]["outcome"] = end["outcome"]
                    # 끊은 턴은 줄에 선 글을 남긴 채 멎는다. 그 밖에는 방금 온 글이 있으면 이어 돈다
                    if end["outcome"] == "interrupted" or ev.is_set() or not s["inbox"]:
                        del self.runs[sid]
                        return

    def repair(self, s):
        """죽은 서버가 남긴 답을 닫는다. 실물은 다음 글을 받을 때 한다."""
        m = s["messages"][-1] if s["messages"] else None
        if m and m["type"] == "assistant" and "completed" not in m["time"]:
            with self.edit(s):
                self.close(m, error=ABORT, tool={"type": "aborted", "message": "Tool execution interrupted: %s"})

    def turns(self, s, ev):
        """줄이 빌 때까지 돈다 → `idle` 줄에 적을 것."""
        while self.deliver(s):
            while True:
                more = self.step(s, ev)
                if isinstance(more, dict):
                    return more
                if not self.deliver(s, only="steer") and not more:
                    break
        return {"outcome": "succeeded"}

    def deliver(self, s, only=""):
        """줄에 선 글을 읽는다 — `steer` 는 모두, 없으면 `queue` 하나. 읽은 때의 시각으로 목록에 선다."""
        with self.edit(s):
            got = [x for x in s["inbox"] if x["delivery"] == "steer"] or ([] if only else s["inbox"][:1])
            for x in got:
                s["inbox"].remove(x)
                s["messages"].append({"id": x["id"], "time": {"created": self.now()}, **x["payload"], "type": x["type"]})
            return bool(got)

    def add(self, s, kind, **cells):
        m = {"id": self.new_id("msg", s), "time": {"created": self.now()}, "type": kind, **cells}
        s["messages"].append(m)
        return m

    def step(self, s, ev):
        """모델을 한 번 부른다 → 도구를 불렀으면 참, 답을 마쳤으면 거짓, 실패했으면 `idle` 에 적을 것."""
        if any(m["type"] == "user" and "CROWD" in m["text"] for m in s["messages"]):
            err = {"type": "compaction.failed", "message": "Compaction summary did not match the required template"}
            with self.edit(s):
                self.add(s, "compaction", status="failed", reason="auto", error=err)
            return {"outcome": "failed", "error": err}
        text, called = "", 0
        for m in reversed(s["messages"]):
            if m["type"] in ("user", "synthetic"):
                text = m["text"] if m["type"] == "user" else ""
                break
            called += m["type"] == "assistant"
        words = set(re.findall(r"[A-Z]+", text))
        nag = "NAG" in next((x["text"] for x in reversed(s["messages"]) if x["type"] == "user"), "")
        with self.edit(s):
            m = self.add(s, "assistant", agent="build", model={k: v for k, v in (s["info"].get("model") or {"id": "ds", "providerID": "wd"}).items()
                                                              if k in ("id", "providerID")}, content=[])
        if tok := re.search(r"TOK (\d+)", text):
            self.sizes[m["id"]] = int(tok[1])
        if "FAIL" in words:
            err = {"type": "provider.invalid-request", "message": "bad model", "status": 400, "response": {"body": "{}"}}
            with self.edit(s):
                m.update(finish="error", error=err)
                m["time"]["completed"] = self.now()
            return {"outcome": "failed", "error": err}
        if (loop := re.search(r"LOOP (\d+)", text)) and called < int(loop[1]):
            return self.tool(s, m, ev, "shell", {"command": f"echo {called if 'VARY' in words else 'ran'}"}, words)
        if not called and "SUB" in words:
            return self.tool(s, m, ev, "subagent", {"agent": "helper", "description": "하위 일", "prompt": text.split("SUB", 1)[1].strip()}, words)
        if not called and words & {"JOB", "AMP"}:
            self.launch(s, float((re.search(r"JOB (\d+)", text) or [0, 30])[1]), "JOB" in words)
        if not called and words & {"SHELL", "ASK", "JOB", "AMP"}:
            return self.tool(s, m, ev, "shell", {"command": "echo ran", "description": "가짜 명령"}, words)
        with self.edit(s):
            m["time"]["firstToken"] = self.now()
            m["content"].append({"type": "text", "text": "반쯤 " if "SLOW" in words else ""})
        self.rest(s, m, ev, self.slow_s if "SLOW" in words and not called else STEP_S)
        with self.edit(s):
            m["content"][0]["text"] += "어느 쪽으로 할까요?" if nag or "QUIZ" in words else "끝났다"
            self.finish(m, "stop")
        return False

    def tool(self, s, m, ev, name, inp, words):
        b = {"type": "tool", "id": f"call_{time.time_ns()}", "name": name, "executed": False, "state": {"status": "streaming", "input": ""},
             "time": {"created": self.now()}}
        with self.edit(s):
            m["time"]["firstToken"] = self.now()
            m["content"].append(b)
        self.rest(s, m, ev, STEP_S)
        with self.edit(s):
            b["state"] = {"status": "running", "input": inp, "metadata": {}}
            b["time"]["ran"] = m["time"]["streamed"] = self.now()
        rule = next((r["effect"] for r in reversed(s["info"].get("permissions") or []) if r["action"] in ("*", name)), "allow")
        if rule == "deny":
            return self.tool_error(s, m, b, "tool.execution", f'No tool named "{name}" is currently available. Please use a tool from the available tool list.')
        if name == "subagent":
            return self.spawn(s, m, b, inp)
        if "ASK" in words or rule == "ask":
            a = self.ask(s, m, b, inp["command"])
            if a is None:
                self.abort(s, m, "Command interrupted by the user before it started.")
            if a["decision"] == "reject":
                if a.get("message"):
                    return self.tool_error(s, m, b, "permission.rejected", a["message"])
                self.abort(s, m, "The user declined this tool call", kind="aborted")
        self.rest(s, m, ev, self.slow_s if "SLOW" in words else STEP_S)
        with self.edit(s):
            b["state"] = {"status": "completed", "input": inp, "content": [{"type": "text", "text": "ran\n"}],
                          "metadata": {"status": "completed", "truncated": False, "exit": 0}}
            b["time"]["completed"] = self.now()
            self.finish(m, "tool-calls")
        return True

    def launch(self, s, sec, listed):
        """실물처럼 셸을 띄운다. 표준입력을 쥐고 있어 이 서버가 죽으면 함께 끝난다."""
        sid, line = s["info"]["id"], f"read -t {sec:g} x || true # 긴 빌드"
        p = subprocess.Popen(["/usr/bin/bash", "-c", line], stdin=subprocess.PIPE, env={**os.environ, "OPENCODE_SESSION_ID": sid})
        if not listed:
            threading.Thread(target=p.wait, daemon=True).start()
            return
        jid = self.new_id("sh", s)
        self.jobs[jid] = {"kind": "shell", "id": jid, "sessionID": sid, "status": "running", "title": line, "time": {"started": self.now()},
                          "shellID": jid, "command": line}

        def wait():
            p.wait()
            with contextlib.suppress(_Dead):
                del self.jobs[jid]
                self.put(sid, "synthetic", {"metadata": {"source": "shell"}, "description": line,
                                            "text": f'<background-result kind="shell" id="{jid}" state="completed">\n</background-result>'}, "steer")
        threading.Thread(target=wait, daemon=True).start()

    def ask(self, s, m, b, command):
        """권한을 묻고 답을 기다린다 → 답(dict), 끊겼으면 None."""
        rid = self.new_id("per", s)
        a = {"ev": threading.Event(), "answer": None, "req": {"id": rid, "sessionID": s["info"]["id"], "action": "shell", "resources": [command],
             "save": [command.split()[0] + " *"], "source": {"type": "tool", "messageID": m["id"], "id": b["id"]}}}
        with self.lock:
            self.asked[rid] = a
        try:
            while not a["ev"].wait(0.05) and not self.runs[s["info"]["id"]].is_set():
                pass
        finally:
            with self.lock:
                del self.asked[rid]
        if self.dead:
            raise _Dead
        return a["answer"]

    def spawn(self, s, m, b, inp):
        """하위 일꾼을 뒤에서 돌린다. 끝나면 결과가 부모의 줄에 선다. 권한 규칙은 부모의 것을 물려받는다."""
        sid = s["info"]["id"]
        child = self.create({"parentID": sid, "title": inp["description"], "permissions": s["info"].get("permissions"), "model": s["info"].get("model")})["id"]
        with self.edit(s):
            b["state"] = {"status": "completed", "input": inp, "content": [{"type": "text", "text": SUB_NOTE % child}],
                          "metadata": {"sessionID": child, "status": "running", "truncated": False}}
            b["time"]["completed"] = self.now()
            self.finish(m, "tool-calls")

        def wait():
            with contextlib.suppress(_Dead):
                self.put(child, "user", {"text": "You are a subagent spawned by another session.\n" + inp["prompt"]}, "steer")
                while child in self.runs:
                    if self.dead:
                        return
                    time.sleep(0.01)
                last = self.sessions[child]["messages"][-1]
                state = {"succeeded": "completed", "failed": "error"}.get(last["outcome"], "cancelled")
                self.put(sid, "synthetic", {
                    "metadata": {"source": "subagent", "childID": child, "agent": inp["agent"], "state": state}, "description": inp["description"],
                    "text": f'<background-result kind="subagent" sessionID="{child}" state="{state}" description="{inp["description"]}">\n'
                            f"끝났다\n</background-result>"}, "steer")
        threading.Thread(target=wait, daemon=True).start()
        return True

    # ---------------------------------------------- 답 하나를 닫기

    def finish(self, m, how):
        t = m["time"]
        t.setdefault("streamed", self.now())
        t["completed"] = self.now()
        n = self.sizes.get(m["id"])
        m.update(finish=how, rawFinish=how.replace("-", "_"), cost=0.001, tokens=_tokens(1000, 20) if n is None else
                 {**_tokens(0, 20), "input": n - 20})

    def close(self, m, *, error, tool):
        """끊긴 답을 닫는다. 다 안 돈 도구는 `tool` 의 오류로 끝난다."""
        for b in m["content"]:
            if b["type"] == "tool" and b["state"]["status"] in ("streaming", "running"):
                inp = b["state"]["input"] if isinstance(b["state"]["input"], dict) else {}
                b["state"] = {"status": "error", "input": inp, "error": {**tool, "message": tool["message"].replace("%s", b["name"])}}
                b["time"]["completed"] = self.now()
        m["time"]["completed"] = self.now()
        m.update(finish="error", error=error)

    def abort(self, s, m, why, kind="tool.execution"):
        with self.edit(s):
            self.close(m, error=ABORT, tool={"type": kind, "message": why})
            if m["content"][-1]["type"] == "tool":        # 모델의 답은 다 받은 뒤라 셈이 있다
                m.update(rawFinish="tool_calls", cost=0.001, tokens=_tokens(1000, 20))
        raise _Cut

    def tool_error(self, s, m, b, kind, why):
        with self.edit(s):
            b["state"] = {"status": "error", "input": b["state"]["input"], "error": {"type": kind, "message": why}}
            b["time"]["completed"] = self.now()
            self.finish(m, "tool-calls")
        return True

    def rest(self, s, m, ev, sec):
        """쉬되, 끊으라면 곧 끊는다."""
        if ev.wait(sec):
            if self.dead:
                raise _Dead
            self.abort(s, m, "Command interrupted by the user.")


def _tokens(inp, out):
    return {"input": inp, "output": out, "reasoning": 0, "cache": {"read": inp, "write": 0}}


# ------------------------------------------------- HTTP

class _Httpd(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def __init__(self, listener, oc):
        super().__init__(None, _Handler, bind_and_activate=False)
        self.socket.close()
        self.socket, self.oc, self.open = listener, oc, set()

    def process_request(self, request, client_address):
        self.open.add(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request):
        self.open.discard(request)
        super().shutdown_request(request)

    def drop(self):
        for r in list(self.open):
            with contextlib.suppress(OSError):
                r.shutdown(socket.SHUT_RDWR)

    def handle_error(self, request, client_address):
        if not self.oc.dead:
            super().handle_error(request, client_address)


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.answer("GET")

    def do_POST(self):
        self.answer("POST")

    def answer(self, method):
        oc = self.server.oc
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            want = "Basic " + base64.b64encode(f"opencode:{oc.word}".encode()).decode()
            if self.headers.get("Authorization") != want:
                raise _Refused(401, "UnauthorizedError", "Unauthorized")
            code, out = 200, self.route(oc, method, json.loads(raw) if raw else {})
            if out is None:
                code = 204
        except _Refused as e:
            code, out = e.status, e.body
        except _Dead:
            self.close_connection = True
            return
        data = b"" if out is None else json.dumps(out).encode()
        self.send_response(code)
        if out is not None:
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def route(self, oc, method, body):
        u = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        parts = [urllib.parse.unquote(p) for p in u.path.split("/")[2:]]
        match [method, *parts]:
            case ["GET", "info"]:
                return {"version": VERSION, "pid": os.getpid(), "hostname": "box", "urls": ["http://127.0.0.1:4096"], "paths": {"tmp": "/tmp/opencode"},
                        "capabilities": {"persistentPty": True}}
            case ["POST", "session"]:
                return {"data": oc.create(body)}
            case ["GET", "session", "active"]:
                with oc.lock:
                    return {"data": {k: {"type": "running"} for k in oc.runs}}
            case ["GET", "session", sid]:
                with oc.lock:
                    return {"data": copy.deepcopy(oc.get(sid)["info"])}
            case ["POST", "session", sid, "prompt"]:
                if not isinstance(body.get("text"), str):
                    raise _Refused(400, "InvalidRequestError", 'Missing key\n  at ["text"]', kind="Payload")
                return {"data": oc.put(sid, "user", {"text": body["text"]}, body.get("delivery") or "steer")}
            case ["POST", "session", sid, "synthetic"]:
                if not isinstance(body.get("text"), str):
                    raise _Refused(400, "InvalidRequestError", 'Missing key\n  at ["text"]', kind="Payload")
                return {"data": oc.put(sid, "synthetic", {k: body[k] for k in ("metadata", "text", "description") if k in body},
                                       body.get("delivery") or "steer", body.get("resume") is not False)}
            case ["POST", "session", sid, "interrupt"]:
                return {"interrupted": oc.interrupt(sid)}
            case ["GET", "session", sid, "message"]:
                return oc.page(sid, q)
            case ["GET", "session", sid, "inbox"]:
                with oc.lock:
                    return {"data": copy.deepcopy(oc.get(sid)["inbox"])}
            case ["GET", "experimental", "job"] if not oc.no_jobs:
                return {"data": [j for j in list(oc.jobs.values()) if q.get("status") in (None, j["status"])]}
            case ["GET", "permission", "request"]:
                with oc.lock:
                    return {"location": {"directory": os.getcwd()}, "data": [a["req"] for a in oc.asked.values() if a["answer"] is None]}
            case ["GET", "session", sid, "permission"]:
                with oc.lock:
                    oc.get(sid)
                    return {"data": [a["req"] for a in oc.asked.values() if a["answer"] is None and a["req"]["sessionID"] == sid]}
            case ["POST", "session", sid, "permission", rid, "reply"]:
                return oc.reply(sid, rid, body)
        raise _Refused(404, "NotFoundError", f"가짜 서버에 없는 끝점: {method} {u.path}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="가짜 OpenCode 서버")
    ap.add_argument("--dir", required=True, help="세션을 적는 폴더")
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--fd", type=int, help="물려받은 듣는 소켓")
    where.add_argument("--sock", help="여기서 새로 듣는다")
    ap.add_argument("--slow", type=float, default=20.0, help="SLOW 가 끄는 초")
    a = ap.parse_args(argv)
    if a.fd is not None:
        listener = socket.socket(fileno=a.fd)
    else:
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(a.sock)
        listener.listen(64)
    FakeOc(a.dir, os.environ.get("OPENCODE_PASSWORD", ""), listener=listener, slow_s=a.slow).thread.join()


if __name__ == "__main__":
    main()
