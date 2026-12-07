"""먼저 끝난 권한 요청을 알아보는 훅(`perm-ask.py` 의 `CallWatch`, 이슈 #20020).

지키는 것: 기록에서 이름·입력이 같은 도구 호출의 결과를 본다 · 앞서 돈 같은 명령은 세지 않는다 · 나란한 같은 호출은 둘 다 끝나야
닫힌다 · 호출 줄이 훅보다 늦게 적혀도 본다 · 결과 없이 버려진 옛 호출이 막지 않는다 · 새로 붙은 줄만 읽는다 · subagent 는 제 기록을
본다 · 자동 거절과 터미널 답을 가른다 · 서버의 승인을 내기 전에 한 번 더 본다 · 못 읽으면 지금처럼 기다린다 ·
멈춤 신호를 받으면 요청을 한 번 닫고 출력 없이 0 으로 끝난다 · 본 세션의 권한 창이 닫힌 것을 등록부로 본다(subagent 는 안 본다) ·
부모(Claude)가 죽으면 닫고 끝난다.
기록 줄 꼴은 진짜 세션 기록(2.1.337)의 것이다.
"""
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

import console
import notify
import permask
import tracker
from helpers import LiveConsole, capture_notes
from test_perm_ask_hook import (  # noqa: F401 — 픽스처 둘(job·reap_hooks)
    CARD_IN, INPUT, PERM_ASK, SID, TOKEN, Fake, _decision, _env, _iso, _load, _run, _start, job, reap_hooks)

CMD = {"command": "rm -rf \"$X\"/*", "description": "지운다"}
DENIED = ("Permission for this command was denied by a built-in Claude Code safety check, not by the user. The check stops"
          " removals that can delete far more than intended")
REJECTED = "The user doesn't want to proceed with this tool use. The tool use was rejected"


def use(tid, inp=CMD, name="Bash", msg="m1"):
    return {"type": "assistant", "message": {"id": msg, "role": "assistant", "content": [
        {"type": "tool_use", "id": tid, "name": name, "input": inp}]}}


def result(tid, text="ok", error=False):
    block = {"tool_use_id": tid, "type": "tool_result", "content": text}
    if error:
        block["is_error"] = True
    return {"type": "user", "message": {"role": "user", "content": [block]}}


def say(msg):
    return {"type": "assistant", "message": {"id": msg, "role": "assistant", "content": [{"type": "text", "text": "글"}]}}


def put(path, *rows, end="\n"):
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows) + end)


@pytest.fixture(scope="module")
def mod():
    return _load(PERM_ASK, "perm_ask_hook_watch")


@pytest.fixture
def tx(tmp_path):
    p = tmp_path / "t.jsonl"
    p.write_text("")
    return p


def _watch(mod, path, inp=CMD, name="Bash"):
    return mod.CallWatch(str(path), name, inp)


# ── CallWatch ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("res,why", [
    (result("a"), "answered"),                                                # 터미널에서 허락해 돌았다
    (result("a", "Exit code 1", error=True), "answered"),
    (result("a", REJECTED, error=True), "answered"),                          # 터미널에서 사람이 거절했다
    (result("a", DENIED, error=True), "denied"),
    (result("a", [{"type": "text", "text": DENIED}], error=True), "denied"),
    (result("a", DENIED), "answered"),                                        # 오류가 아니면 명령이 낸 글이다
    (result("a", "Exit code 1\n" + "x" * 300 + DENIED, error=True), "answered"),
])
def test_result_after_the_start_finishes_the_request(mod, tx, res, why):
    put(tx, say("m0"), use("a"))
    w = _watch(mod, tx)
    assert w.finished() is None
    put(tx, res)
    assert w.finished() == why and w.finished() == why


def test_earlier_identical_command_does_not_count(mod, tx):
    put(tx, use("old", msg="m1"), result("old", DENIED, error=True), use("a", msg="m2"))
    w = _watch(mod, tx)
    assert w.finished() is None
    put(tx, result("a"))
    assert w.finished() == "answered"


def test_call_line_may_come_after_the_hook_started(mod, tx):
    put(tx, use("old", msg="m1"), result("old"))
    w = _watch(mod, tx)
    assert w.finished() is None
    put(tx, use("a", msg="m2"))
    assert w.finished() is None
    put(tx, result("a", DENIED, error=True))
    assert w.finished() == "denied"


def test_two_identical_parallel_calls_close_together(mod, tx):
    put(tx, use("a"), use("b"))
    w = _watch(mod, tx)
    put(tx, result("a"))
    assert w.finished() is None
    put(tx, result("b"))
    assert w.finished() == "answered"


def test_abandoned_old_call_does_not_block(mod, tx):
    """세션이 꺼져 결과 없이 끊긴 같은 호출이 앞에 있다 — 새 메시지가 왔으니 기다리는 호출이 아니다."""
    put(tx, use("dead", msg="m1"), use("a", msg="m2"))
    w = _watch(mod, tx)
    put(tx, result("a"))
    assert w.finished() == "answered"


def test_other_calls_do_not_count(mod, tx):
    put(tx, use("a"), use("b", dict(CMD, description="다른 설명")), use("c", name="Write"), result("b"), result("c"))
    w = _watch(mod, tx)
    put(tx, result("b"), result("c"), result("zz"), {"type": "user", "message": {"content": "a 결과"}}, ["a"], "a")
    assert w.finished() is None


def test_only_the_session_rows_count(mod, tx):
    """기록에는 API 요청을 되담은 줄(`api-request-blob`)이 같은 블록을 품고 진짜 결과 줄보다 앞에 있을 수 있다."""
    put(tx, use("a"), dict(result("a", DENIED, error=True), type="api-request-blob"), dict(use("b"), type="api-request-blob"))
    w = _watch(mod, tx)
    assert w.finished() is None
    put(tx, result("a", DENIED, error=True))
    assert w.finished() == "denied"


def test_half_written_line_is_read_later(mod, tx):
    put(tx, use("a"))
    w = _watch(mod, tx)
    put(tx, result("a"), end="")
    assert w.finished() is None
    with open(tx, "a") as f:
        f.write("\n{broken a\n")
    assert w.finished() == "answered"


def test_reads_only_new_lines(mod, tx, monkeypatch):
    """기록은 수십 MB 다 — 처음 한 번만 앞에서부터 읽고, 그때도 이 호출과 무관한 줄은 풀지 않는다."""
    put(tx, *[result(f"x{i}", "y" * 100) for i in range(50)], use("a"))
    w = _watch(mod, tx)
    parsed = []
    real = json.loads
    monkeypatch.setattr(mod.json, "loads", lambda s, *a, **k: parsed.append(s) or real(s, *a, **k))
    assert w.finished() is None and len(parsed) == 1
    assert w.offset == tx.stat().st_size
    assert w.finished() is None and len(parsed) == 1
    put(tx, result("a"))
    assert w.finished() == "answered" and len(parsed) == 2


def test_unreadable_log_sees_nothing(mod, tmp_path):
    assert _watch(mod, tmp_path / "none.jsonl").finished() is None
    assert _watch(mod, tmp_path).finished() is None


def test_call_log_path(mod):
    base = {"transcript_path": "/p/s.jsonl"}
    assert mod.call_log(base) == "/p/s.jsonl"
    assert mod.call_log(dict(base, agent_id="ae31433479f3c2f46")) == "/p/s/subagents/agent-ae31433479f3c2f46.jsonl"
    for bad in ("../x", "a/b", "a b", 7, "x" * 65):
        assert mod.call_log(dict(base, agent_id=bad)) is None
    assert mod.call_log({"transcript_path": "/p/s.txt"}) is None and mod.call_log({}) is None


# ── 훅 프로세스 ───────────────────────────────────────────────────────────

def _terminals(fake):
    return [(s[1], json.loads(s[3])) for s in fake.seen if s[1].endswith("/terminal")]


def _later(tx, *rows):
    threading.Timer(0.4, lambda: put(tx, *rows)).start()


@pytest.mark.parametrize("text,why", [(DENIED, "denied"), (REJECTED, "answered")])
def test_hook_closes_a_finished_request_with_the_reason(tmp_path, job, tx, text, why):  # noqa: F811
    put(tx, use("a"))
    data = dict(INPUT, transcript_path=str(tx), tool_input=CMD)
    del data["agent_id"]
    fake = Fake(create={"id": 7, "key": "k" * 32, "expires_at": _iso(30), "ttl_sec": 30, "wait": True})
    _later(tx, result("a", text, error=True))
    try:
        assert _run(_env(tmp_path, fake.base, job), data=data) is None
        assert _terminals(fake) == [("/api/perm/7/terminal", {"why": why})]
        assert not fake.expired
    finally:
        fake.close()


def test_hook_reads_the_subagent_log(tmp_path, job, tx):  # noqa: F811
    """subagent 의 호출은 제 기록에만 적힌다 — 부모 기록의 같은 명령은 이 호출이 아니다."""
    sub = tmp_path / "t" / "subagents"
    sub.mkdir(parents=True)
    put(sub / "agent-a1.jsonl", use("s"))
    put(tx, use("a"))
    fake = Fake(create={"id": 7, "key": "k" * 32, "expires_at": _iso(30), "ttl_sec": 30, "wait": True})
    _later(tx, result("a"))
    threading.Timer(1.2, lambda: put(sub / "agent-a1.jsonl", result("s", DENIED, error=True))).start()
    try:
        t0 = time.monotonic()
        assert _run(_env(tmp_path, fake.base, job), data=dict(INPUT, transcript_path=str(tx), tool_input=CMD)) is None
        assert time.monotonic() - t0 > 1.0 and _terminals(fake) == [("/api/perm/7/terminal", {"why": "denied"})]
    finally:
        fake.close()


@pytest.mark.parametrize("at_deadline", [False, True])
def test_allow_for_a_finished_call_is_not_emitted(tmp_path, job, tx, at_deadline, monkeypatch, mod):  # noqa: F811
    """서버가 승인을 주는 사이 호출이 끝났다 — 승인을 내지 않고 「이미 끝났다」를 알린다."""
    data = dict(INPUT, transcript_path=str(tx), tool_input=CMD)
    del data["agent_id"]
    put(tx, use("a"))
    fake = Fake(create={"id": 7, "key": "k" * 32, "expires_at": _iso(30), "ttl_sec": 0.3 if at_deadline else 30, "wait": True},
                states=("pending",) if at_deadline else ("pending", "allow"), expire_state="allow")
    checks = []
    real = mod.CallWatch.finished

    def finished(self):
        if fake.expired or len(checks) == 2:                                   # 답을 읽은 바로 뒤의 확인
            put(tx, result("a", DENIED, error=True))
        checks.append(1)
        return real(self)
    monkeypatch.setattr(mod.CallWatch, "finished", finished)
    for k, v in _env(tmp_path, fake.base, job).items():
        monkeypatch.setenv(k, v)
    try:
        assert mod.run(data) is None
        assert _terminals(fake) == [("/api/perm/7/terminal", {"why": "denied"})]
    finally:
        fake.close()


def test_allow_still_works_while_the_call_is_open(tmp_path, job, tx):  # noqa: F811
    data = dict(INPUT, transcript_path=str(tx), tool_input=CMD)
    del data["agent_id"]
    put(tx, use("old", msg="m0"), result("old"), use("a"))
    fake = Fake(states=("pending", "allow"))
    try:
        assert _decision(_run(_env(tmp_path, fake.base, job), data=data)) == {"behavior": "allow"}
        assert _terminals(fake) == []
    finally:
        fake.close()


def test_end_to_end_auto_denied_request_refuses_the_phone(tmp_path, job, tx, monkeypatch):  # noqa: F811
    """진짜 콘솔 — 세션이 스스로 거절한 요청을 훅이 닫고, 뒤늦게 연 승인 화면은 거절됐다고 말하며 승인을 받지 않는다."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(notify, "_now", lambda: time.strftime("%Y-%m-%dT12:00:00"))
    sent = capture_notes(monkeypatch)
    data = dict(INPUT, transcript_path=str(tx), tool_input=CMD)
    del data["agent_id"]
    put(tx, use("a"))
    with LiveConsole() as lc:
        p = _start(_env(tmp_path, lc.base, job), data)
        deadline = time.monotonic() + 20
        while not sent and time.monotonic() < deadline:
            time.sleep(0.05)
        put(tx, result("a", DENIED, error=True))
        out, err = p.communicate(timeout=30)
        assert (p.returncode, out) == (0, ""), err
        path = urllib.parse.urlsplit(sent[0]["url"]).path
        page = urllib.request.urlopen(lc.base + path, timeout=10).read().decode()
        assert permask.DENIED_REASON in page and "<form" not in page
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(lc.base + path + "/answer", data=b"decision=allow", method="POST"),
                                   timeout=10)
        assert e.value.code == 409
    conn = tracker.connect()
    try:
        assert conn.execute("SELECT state, reason FROM perm_ask").fetchone()[:] == ("expired", permask.DENIED_REASON)
    finally:
        conn.close()


# ── 멈춤 신호 ─────────────────────────────────────────────────────────────

WAIT = {"id": 7, "key": "k" * 32, "expires_at": _iso(30), "ttl_sec": 30, "wait": True}


def _until(cond, sec=15):
    end = time.monotonic() + sec
    while not cond():
        assert time.monotonic() < end, "기다리던 일이 안 일어났다"
        time.sleep(0.01)


def _main_input(tx):
    data = dict(INPUT, transcript_path=str(tx), tool_input=CMD)
    del data["agent_id"]
    return data


def _polled(fake):
    return any(s[0] == "GET" for s in fake.seen)


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_stop_signal_closes_the_request(tmp_path, job, tx, sig):  # noqa: F811
    """자는 중이든 묻는 중이든 신호 하나에 닫기 하나 — 신호가 겹쳐 와도 한 번이다."""
    put(tx, use("a"))
    fake = Fake(create=WAIT)
    try:
        p = _start(_env(tmp_path, fake.base, job), _main_input(tx))
        _until(lambda: _polled(fake))
        p.send_signal(sig)
        p.send_signal(signal.SIGTERM)
        out, err = p.communicate(timeout=15)
        assert (p.returncode, out) == (0, ""), err
        assert _terminals(fake) == [("/api/perm/7/terminal", {"why": "gone"})] and not fake.expired
    finally:
        fake.close()


@pytest.mark.parametrize("text,why", [(REJECTED, "answered"), (DENIED, "denied")])
def test_stop_signal_tells_the_result_it_can_see(tmp_path, job, tx, text, why):  # noqa: F811
    """신호를 받은 순간 기록에 결과가 있으면 그 까닭을 말한다(묻기 간격이 길어 아직 못 본 결과)."""
    put(tx, use("a"))
    fake = Fake(create=WAIT)
    try:
        p = _start(_env(tmp_path, fake.base, job, PERM_ASK_POLL_SEC="20"), _main_input(tx))
        _until(lambda: fake.seen)
        time.sleep(0.5)                                                        # 첫 묻기 앞의 잠 — 아직 한 번도 안 물었다
        put(tx, result("a", text, error=True))
        p.send_signal(signal.SIGTERM)
        out, err = p.communicate(timeout=15)
        assert (p.returncode, out) == (0, ""), err
        assert [s[1] for s in fake.seen] == ["/api/perm", "/api/perm/7/terminal"]
        assert _terminals(fake)[0][1] == {"why": why}
    finally:
        fake.close()


class SlowFake(Fake):
    """정한 요청(`slow(메서드, 경로)`)의 응답을 `gate` 가 열릴 때까지 붙든다 — 요청은 `seen` 에 먼저 쌓인다."""

    def __init__(self, slow, **kw):
        super().__init__(**kw)
        self.gate = threading.Event()
        handler = self.srv.RequestHandlerClass
        real = handler._reply

        def reply(h, code, obj):
            if slow(h.command, h.path):
                self.gate.wait(10)
            try:
                real(h, code, obj)
            except OSError:
                pass                                                           # 훅이 먼저 끝났다
        handler._reply = reply


def test_stop_signal_while_creating_closes_after_the_row_exists(tmp_path, job, tx):  # noqa: F811
    """만들기 응답을 기다리는 중 — 관제소에는 행이 생겼고 훅은 아직 번호를 모른다. 응답이 오면 닫고 묻지 않는다."""
    fake = SlowFake(lambda m, p: p == "/api/perm", create=WAIT, states=("allow",))
    try:
        p = _start(_env(tmp_path, fake.base, job), _main_input(tx))
        _until(lambda: fake.seen)
        p.send_signal(signal.SIGTERM)
        time.sleep(0.3)
        fake.gate.set()
        out, err = p.communicate(timeout=15)
        assert (p.returncode, out) == (0, ""), err
        assert [s[1] for s in fake.seen] == ["/api/perm", "/api/perm/7/terminal"]
        assert _terminals(fake)[0][1] == {"why": "gone"}
    finally:
        fake.close()


def test_stop_signal_beats_an_allow_on_its_way(tmp_path, job, tx):  # noqa: F811
    """서버가 승인을 들고 있고 훅이 그 응답을 읽는 중이다 — 승인을 내지 않고 닫기를 보낸다(관제소가 늦은 승인으로 적는다)."""
    put(tx, use("a"))
    fake = SlowFake(lambda m, p: m == "GET", create=WAIT, states=("allow",))
    try:
        p = _start(_env(tmp_path, fake.base, job), _main_input(tx))
        _until(lambda: _polled(fake))
        p.send_signal(signal.SIGTERM)
        out, err = p.communicate(timeout=15)
        assert (p.returncode, out) == (0, ""), err
        assert _terminals(fake) == [("/api/perm/7/terminal", {"why": "gone"})]
    finally:
        fake.gate.set()
        fake.close()


def test_stop_signal_while_closing_does_not_post_twice(tmp_path, job, tx):  # noqa: F811
    put(tx, use("a"))
    fake = SlowFake(lambda m, p: p.endswith("/terminal"), create=WAIT)
    try:
        p = _start(_env(tmp_path, fake.base, job), _main_input(tx))
        _until(lambda: _polled(fake))
        put(tx, result("a"))
        _until(lambda: _terminals(fake))
        p.send_signal(signal.SIGTERM)
        time.sleep(0.2)
        fake.gate.set()
        out, err = p.communicate(timeout=15)
        assert (p.returncode, out) == (0, ""), err
        assert _terminals(fake) == [("/api/perm/7/terminal", {"why": "answered"})]
    finally:
        fake.close()


def test_stop_signal_gives_up_quickly_on_a_hung_console(tmp_path, job, tx):  # noqa: F811
    fake = SlowFake(lambda m, p: p.endswith("/terminal"), create=WAIT)
    try:
        p = _start(_env(tmp_path, fake.base, job), _main_input(tx))
        _until(lambda: _polled(fake))
        t0 = time.monotonic()
        p.send_signal(signal.SIGTERM)
        out, err = p.communicate(timeout=15)
        assert (p.returncode, out) == (0, ""), err
        assert time.monotonic() - t0 < 6 and len(_terminals(fake)) == 1
    finally:
        fake.gate.set()
        fake.close()


def test_question_card_keeps_the_default_signal(tmp_path, job, tx):  # noqa: F811
    """질문 카드의 흐름은 그대로다 — 신호에 그냥 죽고 아무것도 안 보낸다."""
    fake = Fake(create=WAIT)
    try:
        p = _start(_env(tmp_path, fake.base, job), dict(CARD_IN, transcript_path=str(tx)))
        _until(lambda: _polled(fake))
        p.send_signal(signal.SIGTERM)
        out, _err = p.communicate(timeout=15)
        assert (p.returncode, out) == (-signal.SIGTERM, "") and _terminals(fake) == [] and not fake.expired
    finally:
        fake.close()


def test_plugin_command_lets_the_signal_reach_the_hook(tmp_path, job, tx):  # noqa: F811
    """하네스는 명령을 `/bin/sh -c` 로 돌리고 그 프로세스에 신호를 보낸다 — `exec` 가 없으면 셸만 죽고 훅은 남는다."""
    root = os.path.dirname(os.path.dirname(PERM_ASK))
    with open(os.path.join(root, "hooks", "hooks.json"), encoding="utf-8") as f:
        cmd = json.load(f)["hooks"]["PermissionRequest"][0]["hooks"][0]["command"]
    fake = Fake(create=WAIT)
    try:
        p = _start(_env(tmp_path, fake.base, job, CLAUDE_PLUGIN_ROOT=root), _main_input(tx), cmd=("/bin/sh", "-c", cmd))
        _until(lambda: _polled(fake))
        p.send_signal(signal.SIGTERM)
        out, _err = p.communicate(timeout=15)
        assert (p.returncode, out) == (0, "") and len(_terminals(fake)) == 1
    finally:
        fake.close()


def test_end_to_end_allow_then_stop_is_a_late_approval(tmp_path, job, tx, monkeypatch):  # noqa: F811
    """진짜 콘솔 — 사람이 승인했지만 훅이 읽기 전에 멈췄다. 화면은 승인이 먹었다고 말하지 않는다."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(notify, "_now", lambda: time.strftime("%Y-%m-%dT12:00:00"))
    sent = capture_notes(monkeypatch)
    put(tx, use("a"))
    with LiveConsole() as lc:
        p = _start(_env(tmp_path, lc.base, job, PERM_ASK_POLL_SEC="20"), _main_input(tx))
        _until(lambda: sent)
        path = urllib.parse.urlsplit(sent[0]["url"]).path
        req = urllib.request.Request(lc.base + path + "/answer", data=b"decision=allow", method="POST")
        assert urllib.request.urlopen(req, timeout=10).status == 200
        p.send_signal(signal.SIGTERM)
        out, err = p.communicate(timeout=15)
        assert (p.returncode, out) == (0, ""), err
        page = urllib.request.urlopen(lc.base + path, timeout=10).read().decode()
        assert "승인이 늦었다" in page and "승인함" not in page


# ── 본 세션의 권한 창이 닫힘(등록부) ──────────────────────────────────────

@pytest.fixture
def reg(tmp_path, monkeypatch, mod, job):  # noqa: F811
    """가짜 세션 등록부 — `put(상태)` 가 부모 pid 의 파일을 쓴다. 시계는 손으로 옮긴다."""
    d = tmp_path / "sessions"
    d.mkdir(exist_ok=True)

    class Reg:
        dir = d
        t = 100.0

        def watch(self, sid=SID):
            return mod.DialogWatch(str(job), sid)

        def put(self, status, sid=SID, name=None):
            (d / f"{name or mod.PARENT}.json").write_text(json.dumps({"sessionId": sid, "status": status}))

        def at(self, watch, status, sec):
            self.t += sec
            if status is not None:
                self.put(status)
            return watch.closed()
    r = Reg()
    monkeypatch.setattr(mod.time, "monotonic", lambda: r.t)
    return r


def test_dialog_closes_after_it_left_waiting_for_a_while(mod, reg):
    w = reg.watch()
    assert [reg.at(w, s, 3) for s in ("waiting", "waiting", "busy", "busy", "busy")] == [False] * 4 + [True]


def test_dialog_flicker_between_two_prompts_does_not_close(mod, reg):
    w = reg.watch()
    assert not any(reg.at(w, s, 3) for s in ("waiting", "busy", "waiting", "busy", "busy", "waiting", "idle"))


def test_dialog_needs_waiting_first(mod, reg):
    """창이 아직 안 떴거나 등록부가 이 요청을 `waiting` 으로 안 적으면 아무리 오래 `busy` 여도 닫지 않는다."""
    w = reg.watch()
    assert not any(reg.at(w, "busy", 60) for _ in range(20))


def test_unreadable_registry_is_no_conclusion(mod, reg):
    w = reg.watch()
    mine = reg.dir / f"{mod.PARENT}.json"
    assert not reg.at(w, "waiting", 3) and not reg.at(w, "busy", 3)
    for bad in ("{half", "[]", json.dumps({"sessionId": SID}), json.dumps({"sessionId": SID, "status": 3}),
                json.dumps({"sessionId": "other", "status": "busy"}), None):
        mine.unlink() if bad is None else mine.write_text(bad)
        assert reg.at(w, None, 60) is False and w.off is None
    assert not reg.at(w, "busy", 3) and reg.at(w, "busy", 4)                  # 다시 읽히면 처음부터 잰다
    assert reg.watch("").closed() is False


def test_registry_file_is_found_by_session_id(mod, reg):
    """부모 pid 의 파일이 남의 세션이면 세션 id 로 찾는다. 둘이면 모르는 것이고, 찾은 뒤에는 옮겨 가지 않는다."""
    reg.put("busy", sid="other")
    reg.put("waiting", name=41)
    (reg.dir / "41.abc.key").write_text("k")
    w = reg.watch()
    assert w.closed() is False and w.seen and w.path.endswith("/41.json")
    reg.put("busy", name=42)
    (reg.dir / "41.json").unlink()
    assert not any(reg.at(w, None, 10) for _ in range(3))
    reg.put("waiting", name=43)
    w = reg.watch()
    assert w.closed() is False and not w.seen


def _registry(tmp_path, status):
    d = tmp_path / "sessions"
    d.mkdir(exist_ok=True)
    tmp = d / "x.tmp"
    tmp.write_text(json.dumps({"sessionId": SID, "status": status}))
    tmp.rename(d / f"{os.getpid()}.json")


def test_terminal_approval_of_a_long_command_closes_the_request(tmp_path, job, tx):  # noqa: F811
    """터미널에서 승인했고 명령이 도는 중이다 — 기록에 결과가 없어도 몇 초 안에 닫고 출력이 없다."""
    put(tx, use("a"))
    _registry(tmp_path, "waiting")
    fake = Fake(create=WAIT)
    try:
        p = _start(_env(tmp_path, fake.base, job), _main_input(tx))
        _until(lambda: _polled(fake))
        _registry(tmp_path, "busy")
        t0 = time.monotonic()
        out, err = p.communicate(timeout=25)
        assert (p.returncode, out) == (0, ""), err
        assert 3 < time.monotonic() - t0 < 12
        assert _terminals(fake) == [("/api/perm/7/terminal", {"why": "answered"})] and not fake.expired
    finally:
        fake.close()


def _patched(monkeypatch, tmp_path, fake, job, mod):  # noqa: F811
    for k, v in _env(tmp_path, fake.base, job).items():
        monkeypatch.setenv(k, v)


@pytest.mark.parametrize("who", ["main", "sub"])
def test_subagent_request_ignores_the_registry(tmp_path, job, tx, monkeypatch, mod, who):  # noqa: F811
    """subagent 의 요청은 부모 세션이 `waiting` 을 오가도 그 창이 아니다 — 서버의 답을 그대로 낸다. 본 세션이면 닫는다."""
    fake = Fake(create=WAIT, states=["pending"] * 20 + ["allow"])
    _patched(monkeypatch, tmp_path, fake, job, mod)
    monkeypatch.setattr(mod, "LEFT_SEC", 0.1)
    states = iter(["waiting"])
    monkeypatch.setattr(mod.DialogWatch, "_status", lambda self: next(states, "busy"))
    data = _main_input(tx) if who == "main" else dict(_main_input(tx), agent_id="a1")
    try:
        got = mod.run(data)
        assert (got is None) == (who == "main")
        assert _terminals(fake) == ([("/api/perm/7/terminal", {"why": "answered"})] if who == "main" else [])
    finally:
        fake.close()


@pytest.mark.parametrize("answer", ["allow", "deny"])
@pytest.mark.parametrize("after,late", [(["busy"], True), (["busy", "waiting"], False), (["waiting"], False), ([None], False)])
def test_server_answer_waits_until_the_dialog_is_settled(tmp_path, job, tx, monkeypatch, mod, answer, after, late):  # noqa: F811
    """답을 읽은 순간 등록부가 막 `waiting` 을 벗어났다 — 정해질 때까지 보고, 정말 닫혔으면 늦었다고 알린다. 창이 그대로면 답을 낸다
    (그 행은 늦은 것으로 적히지 않는다)."""
    fake = Fake(create=WAIT, states=(answer,), reason="위험")
    _patched(monkeypatch, tmp_path, fake, job, mod)
    monkeypatch.setattr(mod, "LEFT_SEC", 0.3)
    states = ["waiting"] + after
    monkeypatch.setattr(mod.DialogWatch, "_status", lambda self: states.pop(0) if len(states) > 1 else states[0])
    try:
        got = mod.run(_main_input(tx))
        if late:
            assert got is None and _terminals(fake) == [("/api/perm/7/terminal", {"why": "answered"})]
        else:
            assert _decision(got)["behavior"] == answer and _terminals(fake) == []
    finally:
        fake.close()


def test_deny_for_a_finished_call_is_not_emitted(tmp_path, job, tx, monkeypatch, mod):  # noqa: F811
    """거절을 읽는 사이 명령이 이미 끝났다 — 거절을 내지 않고 늦었다고 알린다."""
    put(tx, use("a"))
    fake = Fake(create=WAIT, states=("deny",))
    _patched(monkeypatch, tmp_path, fake, job, mod)
    real = mod._answer_of
    monkeypatch.setattr(mod, "_answer_of", lambda *a: put(tx, result("a")) or real(*a))
    try:
        assert mod.run(_main_input(tx)) is None
        assert _terminals(fake) == [("/api/perm/7/terminal", {"why": "answered"})]
    finally:
        fake.close()


# ── 부모(Claude)가 죽음 ────────────────────────────────────────────────────

# 훅을 자식으로 띄우고 그 pid 를 적은 뒤 기다리는 가짜 Claude
PARENT_SRC = """import subprocess, sys
p = subprocess.Popen([sys.executable, sys.argv[1]], stdin=open(sys.argv[2]), stdout=open(sys.argv[3], "w"))
print(p.pid, flush=True)
p.wait()
"""


def _alive(pid):
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


@pytest.mark.parametrize("card", [False, True])
def test_killed_parent_closes_the_request(tmp_path, job, tx, card):  # noqa: F811
    """Claude 가 SIGKILL 로 죽었다 — 훅은 신호를 못 받는다. 권한 요청이면 부모가 바뀐 것을 보고 닫고 끝난다. 질문 카드의 흐름은 그대로다."""
    put(tx, use("a"))
    fake = Fake(create=WAIT)
    (tmp_path / "in.json").write_text(json.dumps(dict(CARD_IN, transcript_path=str(tx)) if card else _main_input(tx)))
    parent = subprocess.Popen([sys.executable, "-c", PARENT_SRC, PERM_ASK, str(tmp_path / "in.json"), str(tmp_path / "out")],
                              stdout=subprocess.PIPE, text=True, env=_env(tmp_path, fake.base, job))
    pid = None
    try:
        pid = int(parent.stdout.readline())
        _until(lambda: _polled(fake))
        time.sleep(0.5)
        assert _alive(pid) and _terminals(fake) == []                          # 부모가 살아 있으면 그대로 기다린다
        parent.kill()
        parent.wait()
        if card:
            n = len(fake.seen)
            _until(lambda: len(fake.seen) > n + 3)
            assert _alive(pid) and _terminals(fake) == []
        else:
            _until(lambda: not _alive(pid))
            assert _terminals(fake) == [("/api/perm/7/terminal", {"why": "gone"})] and (tmp_path / "out").read_text() == ""
    finally:
        parent.kill()
        parent.communicate()
        if pid and _alive(pid):
            os.kill(pid, signal.SIGKILL)
        fake.close()
