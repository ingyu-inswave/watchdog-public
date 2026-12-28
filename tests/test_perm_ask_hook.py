"""권한 요청 폰 답 훅(`perm-ask.py`)과 heredoc 안 `$$(` 막기 훅(`heredoc-dollar-guard.py`) — 이슈 #1992.

훅은 진짜 프로세스로 돌린다(stdin JSON → stdout). 관제소는 가짜 로컬 http 서버(갈래별 응답)와 진짜 콘솔(`LiveConsole`,
끝에서 끝 한 번)이다. 지키는 것: 포그라운드(env `CLAUDE_JOB_DIR` 없음)·서버 접속 실패·토큰 없음·만들기 실패는 출력 없이
0 · allow 는 서버 상태가 정확히 `allow` 일 때만 · 거절은 사유를 실은 deny · 마감은 서버의 `expires_at` 을 따르고 닫은 뒤
답이 없으면 출력 없음.
"""
import datetime
import http.server
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

import pytest

import console
import notify
import permask
import tracker
from helpers import LiveConsole, capture_notes

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(WD, "claude-plugin", "hooks")
PERM_ASK = os.path.join(HOOKS, "perm-ask.py")
GUARD = os.path.join(HOOKS, "heredoc-dollar-guard.py")
TOKEN = "perm-hook-token"
SID = "0f0e0d0c-1111-4222-8333-944455556666"
INPUT = {"session_id": SID, "transcript_path": "/x.jsonl", "cwd": "/tmp/w", "permission_mode": "bypassPermissions",
         "agent_id": "a1", "agent_type": "general-purpose", "hook_event_name": "PermissionRequest",
         "tool_name": "Bash", "tool_input": {"command": "cat <<EOF\n$$(id)\nEOF", "description": "d"},
         "permission_suggestions": []}


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _iso(sec):
    return (datetime.datetime.now() + datetime.timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%S")


class Fake:
    """가짜 관제소 — `create`(만들기 응답 dict 또는 상태 코드), `states`(GET 마다 차례로 낼 상태, 끝값 반복),
    `expire_state`(마감 응답 상태), `answers`(GET 응답에 싣는 카드 답 — None 이면 옛 콘솔처럼 키가 없다).
    `/terminal` 은 터미널 답 닫기 응답을 낸다. 받은 요청은 `seen` 에 (메서드, 경로, 헤더, 본문)으로 쌓인다."""

    def __init__(self, create=None, states=("pending",), expire_state="expired", reason="", answers=None):
        self.create = create if create is not None else {"id": 7, "key": "k" * 32, "expires_at": _iso(30),
                                                         "ttl_sec": 1800}
        self.states, self.expire_state, self.reason = list(states), expire_state, reason
        self.answers = answers
        self.expired = False
        self.seen = []
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                try:
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass                # 훅이 먼저 끝났다

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                fake.seen.append(("POST", self.path, dict(self.headers), body))
                if self.path == "/api/perm":
                    if isinstance(fake.create, int):
                        self._reply(fake.create, {"error": "x"})
                    else:
                        self._reply(200, fake.create)
                elif self.path.endswith("/terminal"):
                    self._reply(200, {"state": "expired", "reason": "터미널에서 답함"})
                else:
                    fake.expired = True
                    self._reply(200, {"state": fake.expire_state, "reason": fake.reason})

            def do_GET(self):
                fake.seen.append(("GET", self.path, dict(self.headers), b""))
                if fake.expired:    # 마감을 친 뒤엔 마감 응답의 상태가 행의 상태다
                    st = fake.expire_state
                else:
                    st = fake.states.pop(0) if len(fake.states) > 1 else fake.states[0]
                obj = {"state": st, "reason": fake.reason}
                if fake.answers is not None:
                    obj["answers"] = fake.answers
                self._reply(200, obj)

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def job(tmp_path):
    d = tmp_path / "jobs" / "0f0e0d0c"
    d.mkdir(parents=True)
    (d / "state.json").write_text(json.dumps({"name": "probe1992", "daemonShort": "0f0e0d0c",
                                              "respawnFlags": ["--name", "옛이름"]}), encoding="utf-8")
    return d


def _env(tmp_path, base, job_dir, **extra):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_JOB_DIR", "PERM_ASK"))}
    env.update(HOME=str(home), WATCHDOG_TREE=WD, WATCHDOG_TOKEN=TOKEN, WATCHDOG_OPS=base, PERM_ASK_POLL_SEC="0.05")
    if job_dir is not None:
        env["CLAUDE_JOB_DIR"] = str(job_dir)
    env.update(extra)
    return env


_PROCS = []


@pytest.fixture(autouse=True)
def reap_hooks():
    """`_start` 로 띄운 훅은 시험이 중간에 실패해도 여기서 끝내고 거둔다 — 남으면 몇 시간씩 관제소에 묻는다."""
    yield
    while _PROCS:
        p = _PROCS.pop()
        if p.poll() is None:
            p.kill()
        p.communicate()


def _start(env, data, cmd=(sys.executable, PERM_ASK)):
    """훅 프로세스를 띄워 입력을 넣고 돌려준다."""
    p = subprocess.Popen(list(cmd), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    _PROCS.append(p)
    p.stdin.write(json.dumps(data))
    p.stdin.close()
    p.stdin = None                                                             # `communicate` 가 닫힌 stdin 을 다시 비우지 않게
    return p


def _run(env, data=INPUT, timeout=60):
    p = subprocess.run([sys.executable, PERM_ASK], input=json.dumps(data), env=env, capture_output=True,
                       text=True, timeout=timeout)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout) if p.stdout.strip() else None


def _decision(out):
    assert out["hookSpecificOutput"]["hookEventName"] == "PermissionRequest"
    return out["hookSpecificOutput"]["decision"]


def test_a_waiting_hook_follows_a_changed_token(tmp_path, job):
    """기다리는 사이에 관제소가 토큰을 바꿨다(이슈 #20757). 처음 읽은 값을 붙들면 답이 와도 끝까지 모른다."""
    fake = Fake(states=("pending",))
    tok = tmp_path / "token"
    tok.write_text("first-token\n", encoding="utf-8")
    try:
        p = _start(_env(tmp_path, fake.base, job, WATCHDOG_TOKEN="", WATCHDOG_TOKEN_FILE=str(tok)), INPUT)
        until = time.monotonic() + 30
        while not any(m == "GET" for m, *_ in fake.seen) and time.monotonic() < until:
            time.sleep(0.02)
        tok.write_text("second-token\n", encoding="utf-8")
        while fake.seen[-1][2].get("X-Watchdog-Token") != "second-token" and time.monotonic() < until:
            time.sleep(0.02)
        fake.states = ["allow"]
        out, _ = p.communicate(timeout=30)
        assert _decision(json.loads(out))["behavior"] == "allow"
        assert fake.seen[0][2]["X-Watchdog-Token"] == "first-token" and fake.seen[-1][2]["X-Watchdog-Token"] == "second-token"
    finally:
        fake.close()


def test_foreground_session_is_silent(tmp_path):
    fake = Fake()
    try:
        assert _run(_env(tmp_path, fake.base, None)) is None
        assert fake.seen == []
    finally:
        fake.close()


def test_allow_when_the_server_says_allow(tmp_path, job):
    fake = Fake(states=("pending", "pending", "allow"))
    try:
        assert _decision(_run(_env(tmp_path, fake.base, job))) == {"behavior": "allow"}
        method, path, headers, body = fake.seen[0]
        assert (method, path, headers["X-Watchdog-Token"]) == ("POST", "/api/perm", TOKEN)
        sent = json.loads(body)
        assert sent == {"session_id": SID, "session_name": "probe1992", "agent_type": "general-purpose",
                        "cwd": "/tmp/w", "tool_name": "Bash", "tool_input": INPUT["tool_input"], "watch": 1}
        assert [s[1] for s in fake.seen[1:]] == ["/api/perm/7"] * 3
    finally:
        fake.close()


@pytest.mark.parametrize("reason,shown", [("위험한 명령", "위험한 명령"), ("", "(no reason given)")])
def test_deny_carries_the_reason(tmp_path, job, reason, shown):
    fake = Fake(states=("deny",), reason=reason)
    try:
        d = _decision(_run(_env(tmp_path, fake.base, job)))
        assert d == {"behavior": "deny", "message": f"A person denied this on their phone: {shown}. "
                                                     "Do not retry the same command; choose another way or report it."}
    finally:
        fake.close()


def test_deadline_expires_and_hands_back_to_the_terminal(tmp_path, job):
    """서버의 `ttl_sec` 에 닿으면 마감을 치고(상대값이 `expires_at` 을 이긴다), 답이 없으면 출력 없음. 정확히 `allow` 가
    아닌 상태는 답이 아니다."""
    fake = Fake(create={"id": 9, "key": "k" * 32, "expires_at": _iso(1800), "ttl_sec": 2},
                states=("Allow", "allow ", "pending", "ALLOW"))
    try:
        t0 = time.monotonic()
        assert _run(_env(tmp_path, fake.base, job)) is None
        assert time.monotonic() - t0 < 20
        assert fake.seen[-1][:2] == ("POST", "/api/perm/9/expire")
    finally:
        fake.close()


def test_answer_that_wins_at_the_deadline_is_used(tmp_path, job):
    fake = Fake(create={"id": 9, "key": "k" * 32, "expires_at": _iso(1)}, states=("pending",), expire_state="allow")
    try:
        assert _decision(_run(_env(tmp_path, fake.base, job))) == {"behavior": "allow"}
    finally:
        fake.close()


def test_not_notified_hands_back_to_the_terminal_at_once(tmp_path, job):
    """폰에 알림이 안 갔으면(`notified` 거짓 — 조용시간·음소거·발송 실패) 기다리지도, 마감을 치지도 않고 바로 끝난다."""
    fake = Fake(create={"id": 7, "key": "k" * 32, "expires_at": _iso(1800), "ttl_sec": 1800, "notified": False},
                states=("allow",))
    try:
        t0 = time.monotonic()
        assert _run(_env(tmp_path, fake.base, job)) is None
        assert time.monotonic() - t0 < 10
        assert [s[1] for s in fake.seen] == ["/api/perm"]
    finally:
        fake.close()


@pytest.mark.parametrize("create", [500, 403, {"key": "no id"}])
def test_create_failure_is_silent(tmp_path, job, create):
    fake = Fake(create=create, states=("allow",))
    try:
        assert _run(_env(tmp_path, fake.base, job)) is None
        assert [s[1] for s in fake.seen] == ["/api/perm"]
    finally:
        fake.close()


def test_unreachable_console_is_silent(tmp_path, job):
    fake = Fake()
    base = fake.base
    fake.close()
    assert _run(_env(tmp_path, base, job)) is None


def test_no_token_or_no_console_is_silent(tmp_path, job):
    fake = Fake(states=("allow",))
    try:
        assert _run(_env(tmp_path, fake.base, job, WATCHDOG_TOKEN="")) is None
        assert _run(_env(tmp_path, fake.base, job, WATCHDOG_TREE="")) is None
        assert fake.seen == []
    finally:
        fake.close()


def test_broken_input_is_silent(tmp_path, job):
    fake = Fake(states=("allow",))
    try:
        p = subprocess.run([sys.executable, PERM_ASK], input="{not json", env=_env(tmp_path, fake.base, job),
                           capture_output=True, text=True, timeout=30)
        assert (p.returncode, p.stdout) == (0, "")
        assert fake.seen == []
    finally:
        fake.close()


def test_session_name_order(tmp_path):
    mod = _load(PERM_ASK, "perm_ask_hook")
    d = tmp_path / "j"
    d.mkdir()
    assert mod.session_name(str(d), SID) == "0f0e0d0c"                      # state.json 없음 → id8
    (d / "state.json").write_text(json.dumps({"respawnFlags": ["--bg", "--name", "플래그 이름"]}))
    assert mod.session_name(str(d), SID) == "플래그 이름"
    (d / "state.json").write_text(json.dumps({"name": "위 이름", "respawnFlags": ["--name", "플래그 이름"]}))
    assert mod.session_name(str(d), SID) == "위 이름"
    (d / "state.json").write_text(json.dumps({"name": " ", "respawnFlags": ["--name"]}))
    assert mod.session_name(str(d), SID) == "0f0e0d0c"


def test_end_to_end_with_the_real_console(tmp_path, job, monkeypatch):
    """진짜 콘솔에 훅을 붙인다 — 알림 주소의 키로 사람이 화면에서 승인하면 훅이 allow 를 낸다."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(notify, "_now", lambda: "2026-11-22T10:00:00")
    sent = capture_notes(monkeypatch)
    with LiveConsole() as lc:
        p = _start(_env(tmp_path, lc.base, job), INPUT)
        deadline = time.monotonic() + 20
        while not sent and time.monotonic() < deadline:
            time.sleep(0.05)
        assert sent and sent[0]["kind"] == "perm_ask" and sent[0]["title"] == "답 필요 · 권한 요청: probe1992"
        path = urllib.parse.urlsplit(sent[0]["url"]).path
        page = urllib.request.urlopen(lc.base + path, timeout=10).read().decode()
        assert TOKEN not in page and "$$(id)" in page
        req = urllib.request.Request(lc.base + path + "/answer", data=b"decision=allow", method="POST")
        assert urllib.request.urlopen(req, timeout=10).status == 200
        out, err = p.communicate(timeout=30)
    assert p.returncode == 0, err
    assert _decision(json.loads(out)) == {"behavior": "allow"}


def test_auto_approval_answers_the_unchanged_hook(tmp_path, job, monkeypatch):
    """설정이 자동이면(이슈 #20151) 사람 손 없이 훅이 allow 를 낸다."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(permask, "_later", lambda fn, *a: None)
    c = tracker.connect()
    tracker.setting_set(c, permask.MODE_KEY, "auto")
    c.close()
    with LiveConsole() as lc:
        out, err = _start(_env(tmp_path, lc.base, job), INPUT).communicate(timeout=30)
    assert _decision(json.loads(out)) == {"behavior": "allow"}, err


# ── 질문 카드(이슈 #2112 설계 5.6) ──────────────────────────────────────────

CARD_IN = dict(INPUT, tool_name="AskUserQuestion",
               tool_input={"questions": [{"question": "A와 B 중?", "header": "A/B", "multiSelect": False,
                                          "options": [{"label": "A", "description": ""}, {"label": "B", "description": ""}]}]})


def test_card_answer_from_the_panel_continues_the_turn(tmp_path, job):
    fake = Fake(create={"id": 7, "key": "k" * 32, "expires_at": _iso(30), "ttl_sec": 30, "notified": False, "wait": True},
                states=("pending", "allow"), answers={"A와 B 중?": "B"})
    try:
        d = _decision(_run(_env(tmp_path, fake.base, job), data=CARD_IN))
        assert d == {"behavior": "allow", "updatedInput": dict(CARD_IN["tool_input"], answers={"A와 B 중?": "B"})}
        body = json.loads(fake.seen[0][3])
        assert body["can_answer"] is True and "watch" not in body
    finally:
        fake.close()


def test_terminal_answer_closes_the_row_without_a_decision(tmp_path, job):
    tp = tmp_path / "t.jsonl"
    tp.write_text("")
    fake = Fake(create={"id": 7, "key": "k" * 32, "expires_at": _iso(30), "ttl_sec": 30, "wait": True}, states=("pending",))
    data = dict(CARD_IN, transcript_path=str(tp))
    row = json.dumps({"type": "user", "toolUseResult": {
        "questions": CARD_IN["tool_input"]["questions"], "answers": {"A와 B 중?": "A"}}}) + "\n"

    def answer_after_create():
        # 고정 타이머로 쓰면 부하에 훅이 늦게 떠 기록 크기를 답 뒤에서 잰다(이슈 #20194). 훅은 카드를 만들기 전에
        # 크기를 재니, 만들기 POST 를 받은 뒤에 쓰면 답은 늘 그 뒤에 붙는다.
        end = time.monotonic() + 30
        while time.monotonic() < end and ("POST", "/api/perm") not in [s[:2] for s in fake.seen]:
            time.sleep(0.02)
        tp.write_text(row)
    threading.Thread(target=answer_after_create, daemon=True).start()
    try:
        assert _run(_env(tmp_path, fake.base, job), data=data) is None
        assert ("POST", "/api/perm/7/terminal") in [s[:2] for s in fake.seen]
    finally:
        fake.close()


def test_issue_card_deadline_ends_the_turn_with_a_message(tmp_path, job):
    fake = Fake(create={"id": 9, "key": "k" * 32, "expires_at": _iso(1800), "ttl_sec": 1, "wait": True}, states=("pending",))
    try:
        d = _decision(_run(_env(tmp_path, fake.base, job), data=CARD_IN))
        assert d["behavior"] == "deny" and "interrupt" not in d and "next message" in d["message"]
    finally:
        fake.close()


def test_panel_answer_that_wins_at_the_card_deadline_is_used(tmp_path, job):
    """마감 응답(`/expire`)엔 답이 없다 — 마감 직전 패널 답이 이겼으면(`allow`) 상태를 한 번 더 읽어 그 답을 싣는다."""
    fake = Fake(create={"id": 9, "key": "k" * 32, "expires_at": _iso(1800), "ttl_sec": 1, "wait": True},
                states=("pending",), expire_state="allow", answers={"A와 B 중?": "A"})
    try:
        d = _decision(_run(_env(tmp_path, fake.base, job), data=CARD_IN))
        assert d == {"behavior": "allow", "updatedInput": dict(CARD_IN["tool_input"], answers={"A와 B 중?": "A"})}
        assert fake.seen[-1][:2] == ("GET", "/api/perm/9") and fake.seen[-2][:2] == ("POST", "/api/perm/9/expire")
    finally:
        fake.close()


def test_card_answered_reads_only_after_the_offset(tmp_path):
    mod = _load(PERM_ASK, "perm_ask_hook_card")
    qs = CARD_IN["tool_input"]["questions"]
    row = {"type": "user", "toolUseResult": {"questions": qs, "answers": {"A와 B 중?": "A"}}}
    p = tmp_path / "t.jsonl"
    p.write_text(json.dumps(row) + "\n")
    off = p.stat().st_size
    assert mod.card_answered(str(p), 0, qs) is True
    assert mod.card_answered(str(p), off, qs) is False                        # offset 앞 답은 이 카드 것이 아니다
    others = [dict(row, type="assistant"),                                    # user 행이 아님
              {"type": "user", "toolUseResult": {"questions": [{"question": "다른 물음"}], "answers": {"x": "y"}}},
              {"type": "user", "toolUseResult": {"questions": qs, "answers": {}}}]
    with open(p, "a") as f:
        f.write("{not json\n" + "".join(json.dumps(o) + "\n" for o in others))
    assert mod.card_answered(str(p), off, qs) is False
    with open(p, "a") as f:
        f.write(json.dumps(row))                                              # 반쯤 쓰인 끝 줄(줄바꿈 없음)
    assert mod.card_answered(str(p), off, qs) is False
    with open(p, "a") as f:
        f.write("\n")
    assert mod.card_answered(str(p), off, qs) is True
    assert mod.card_answered(str(tmp_path / "none.jsonl"), 0, qs) is False   # 못 읽으면 False


def test_unattached_card_without_wait_hands_back_at_once(tmp_path, job):
    """이슈에 안 붙은 카드(`wait` 거짓)는 기다리지도 마감을 치지도 않는다. `wait` 가 있으면 `notified` 보다 앞선다."""
    fake = Fake(create={"id": 7, "key": "k" * 32, "expires_at": _iso(1800), "ttl_sec": 1800, "notified": True,
                        "wait": False}, states=("allow",), answers={"A와 B 중?": "B"})
    try:
        t0 = time.monotonic()
        assert _run(_env(tmp_path, fake.base, job), data=CARD_IN) is None
        assert time.monotonic() - t0 < 0.5
        assert [s[1] for s in fake.seen] == ["/api/perm"]
    finally:
        fake.close()


# ── heredoc 안 `$$(` 막기 ────────────────────────────────────────────────────

def _guard(command):
    p = subprocess.run([sys.executable, GUARD], input=json.dumps({"tool_name": "Bash",
                                                                   "tool_input": {"command": command}}),
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)["hookSpecificOutput"] if p.stdout.strip() else None


@pytest.mark.parametrize("cmd", [
    "cat > a.sh <<EOF\necho $$(date)\nEOF",
    "cat > a.sh <<'EOF'\necho $$(date)\nEOF",
    'cat > a.sh <<"EOF"\necho $$(date)\nEOF',
    "cat > a.sh <<-EOF\n\techo $$(date)\n\tEOF",
    "cat > a.sh <<\\EOF\necho $$(date)\nEOF",
])
def test_guard_blocks_heredoc_with_double_dollar_paren(cmd):
    out = _guard(cmd)
    assert out["hookEventName"] == "PreToolUse" and out["permissionDecision"] == "deny"
    assert "Write tool" in out["permissionDecisionReason"] and '"$$("' in out["permissionDecisionReason"]


@pytest.mark.parametrize("cmd", [
    "echo $$(date)",                                   # heredoc 없음
    "echo $$(date); cat <<EOF\nplain\nEOF",            # `$$(` 가 heredoc 앞에만
    "cat <<EOF\necho $(date)\nEOF",                    # `$(` 만
    "cat <<< $$(date)",                                # here-string 은 heredoc 이 아니다
    "",
])
def test_guard_passes_other_commands(cmd):
    assert _guard(cmd) is None


def test_guard_passes_broken_input():
    for raw in ("{not json", "[]", json.dumps({"tool_input": None}), json.dumps({"tool_input": {"command": 5}})):
        p = subprocess.run([sys.executable, GUARD], input=raw, capture_output=True, text=True, timeout=30)
        assert (p.returncode, p.stdout) == (0, ""), raw
