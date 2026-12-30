"""감독이 OpenCode 와 관제소 사이에서 어긋나는 순간들(`ar_super`, 이슈 #20637) — 스스로 시작한 턴, 멎은 상자에 넣은 글, 마감된 권한 요청,
띄우던 쪽이 죽은 세션. 감독은 진짜 프로세스이고 상자 자리에는 가짜 OpenCode 가 선다. 겹치는 순간을 골라야 하는 것만 감독 객체를 직접 부른다."""
import contextlib
import datetime
import glob
import http.server
import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import ar_helpers  # noqa: E402
from ar_helpers import until  # noqa: E402

import driver  # noqa: E402
import permask  # noqa: E402
import tracker  # noqa: E402
import transcript  # noqa: E402

import ar_box  # noqa: E402
import ar_driver  # noqa: E402
import ar_ledger  # noqa: E402
import ar_oc  # noqa: E402
import ar_state  # noqa: E402
import ar_super  # noqa: E402


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(permask, "_notify_ask", lambda conn, rid, key: (True, ""))
    d = ar_helpers.api_driver(monkeypatch, tmp_path)
    for at in ("quiet_from", "quiet_to"):       # 감독은 딴 프로세스라 conftest 의 멈춘 시계가 안 닿는다. 밤에 돌아도 알림이 나가게 조용한 시간을 없앤다
        query("INSERT OR REPLACE INTO setting(key, value, updated) VALUES(?, '00:00', '')", f"notify.{at}")
    yield d
    ar_helpers.reap()


def start(d, text="안녕", **kw):
    got = d.start(text, "i1x1", **{"cwd": "/tmp", "skip_perms": True, **kw})
    assert got.rc == 0, got.out
    return got.id8, ar_state.sid_of(got.id8)


def rest(d, id8, status="idle"):
    return until(lambda: (r := d.session_row(id8)) and r["status"] == status and r, why=status)


def turns(d, sid):
    return transcript.turns(transcript.tail_rows(d.rows(sid)))


def query(sql, *args):
    conn = tracker.connect()
    try:
        got = [dict(r) for r in conn.execute(sql, args)]
        conn.commit()
        return got
    finally:
        conn.close()


def asks():
    return query("SELECT * FROM perm_ask ORDER BY id")


def late_alerts():
    return query("SELECT * FROM notification WHERE title LIKE '권한 요청 마감 지남%'")


def box_pid(sid):
    pid = ar_state.read(sid)["pid"]
    kids = []
    for t in os.listdir(f"/proc/{pid}/task"):
        with contextlib.suppress(FileNotFoundError):        # 그사이 끝난 스레드
            kids += open(f"/proc/{pid}/task/{t}/children").read().split()
    got, = kids
    return int(got)


def inside(sid):
    """상자 안의 서버를 감독 몰래 부르는 손 — 뒤로 보낸 명령이 끝나 OpenCode 가 스스로 여는 턴을 이것으로 만든다."""
    env = dict(x.split("=", 1) for x in open(f"/proc/{box_pid(sid)}/environ").read().split("\0") if "=" in x)
    at = os.path.join(os.path.dirname(ar_box.load(sid).run), "oc.sock")
    return ar_oc.Client(lambda: ar_state.dial(at), env["OPENCODE_PASSWORD"]), ar_state.read(sid)["oc"]


@contextlib.contextmanager
def frozen(sid):
    pid = box_pid(sid)
    os.kill(pid, signal.SIGSTOP)
    try:
        yield
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGCONT)


# ------------------------------------------------- OpenCode 가 스스로 시작한 턴

def test_a_turn_opencode_starts_itself_reads_as_busy_until_it_ends(api):
    id8, sid = start(api)
    rest(api, id8)
    oc, ses = inside(sid)
    oc.prompt(ses, "SLOW")
    row = rest(api, id8, "busy")
    assert row["state"] == "working"
    oc.interrupt(ses)
    assert rest(api, id8)["status_at"] >= row["status_at"] and len(turns(api, sid)) == 2


def test_a_short_turn_between_two_looks_is_recorded(api, monkeypatch):
    """쉬는 동안에는 드문드문 묻는다. 그 사이에 열리고 끝난 턴도 기록에 서고, 쉼은 거기서부터 센다."""
    ar_helpers.set_knobs(monkeypatch, IDLE_POLL_SEC=0.6)
    id8, sid = start(api)
    was = rest(api, id8)["status_at"]
    time.sleep(0.7)
    oc, ses = inside(sid)
    oc.prompt(ses, "짧게")
    until(lambda: not oc.active() and len(turns(api, sid)) == 2 and turns(api, sid)[-1]["end"], 5)
    now = until(lambda: (r := rest(api, id8)) and r["status_at"] > was and r)["status_at"]
    time.sleep(1.5)
    assert rest(api, id8)["status_at"] == now                   # 같은 것을 되풀이해 새 턴으로 보지 않는다


@pytest.mark.parametrize("op", ["interrupt", "stop"])
def test_cut_sees_a_turn_the_row_does_not_show_yet(api, monkeypatch, op):
    ar_helpers.set_knobs(monkeypatch, IDLE_POLL_SEC=30)
    id8, sid = start(api)
    oc, ses = inside(sid)
    for _ in range(5):      # 앞 턴의 브랜치 가져오기가 끝나며 감독을 한 번 깨운다. 바쁠 때 그것이 늦어 새 턴을 보면 끊고 다시 한다
        rest(api, id8)
        oc.prompt(ses, "SLOW")
        until(oc.active)
        if api.session_row(id8)["status"] == "idle":
            break
        api.interrupt(id8)
    assert api.session_row(id8)["status"] == "idle"             # 감독이 아직 못 봤다
    ok, said = getattr(api, op)(id8)
    assert ok is True, said
    if op == "interrupt":
        assert said == "턴을 끊었다" and not oc.active() and api.session_row(id8)["status"] == "idle"
    else:
        assert api.session_row(id8)["state"] == "stopped"
    last = turns(api, sid)[-1]
    assert last["end"]["why"] == "interrupt"


def test_cut_of_a_resting_session_adds_nothing(api):
    id8, sid = start(api)
    rest(api, id8)
    assert api.interrupt(id8) == (True, "도는 턴이 없다")
    assert api.session_row(id8)["status"] == "idle" and len(turns(api, sid)) == 1


def test_cut_does_not_claim_rest_when_the_box_cannot_say(api, monkeypatch):
    """멎은 상자에 턴이 있는지는 모른다. 끝내기는 그래도 된다."""
    ar_helpers.set_knobs(monkeypatch, CUT_SEC=1, BOX_STOP_SEC=1)
    id8, sid = start(api)
    rest(api, id8)
    with frozen(sid):
        assert api.interrupt(id8)[0] is False
        assert api.stop(id8)[0] is True
    assert api.session_row(id8)["state"] == "stopped"


def test_idle_shutdown_counts_from_the_end_of_that_turn(api, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, idle=1.5)
    id8, sid = start(api)
    rest(api, id8)
    oc, ses = inside(sid)
    time.sleep(0.5)
    oc.prompt(ses, "SLOW")
    time.sleep(2)                                               # 앞 턴의 끝에서 세면 벌써 내려갔다
    assert api.session_row(id8)["pid"]
    oc.interrupt(ses)
    rest(api, id8)
    t0 = time.monotonic()
    until(lambda: not api.session_row(id8)["pid"])
    assert time.monotonic() - t0 > 1.2 and api.session_row(id8)["state"] == "done"


# ------------------------------------------------- 뒤로 보낸 명령

def said(d, sid):
    return [e["text"] for t in turns(d, sid) for e in t["entries"] + t["notes"] if e["t"] == "say"]


def gone(d, id8, sec=10):
    """내려갈 때까지 → 걸린 초."""
    t0 = time.monotonic()
    until(lambda: not d.session_row(id8)["pid"], sec)
    return time.monotonic() - t0


@pytest.mark.parametrize("once", [False, True])
def test_idle_shutdown_waits_for_a_command_left_running(api, monkeypatch, once):
    """끝나면 OpenCode 가 스스로 여는 턴까지 기록에 선다."""
    ar_helpers.set_knobs(monkeypatch, idle=0.5, JOB_GAP_SEC=1)
    got = api.start("JOB 3", "i1x1", cwd="/tmp", skip_perms=True, once=once)
    sid, = ar_state.sids()
    assert got.rc == 0
    until(lambda: len(turns(api, sid)) == 2, 8)
    assert gone(api, sid[:8]) < 4 and turns(api, sid)[-1]["end"] and said(api, sid) == ["끝났다", "끝났다"]


def test_idle_shutdown_gives_up_on_a_command_that_never_ends(api, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, idle=0.5, JOB_MAX_SEC=2)
    id8, sid = start(api, "JOB 30")
    rest(api, id8)
    assert 1.2 < gone(api, id8) < 6
    note = said(api, sid)[-1]
    assert "명령 1개를 끝냈다" in note and "read -t 30" in note and "기다렸" in note and api.session_row(id8)["state"] == "done"


@pytest.mark.parametrize("knobs, text", [({}, "AMP"), ({"no_jobs": 1}, "JOB 30")])
def test_idle_shutdown_does_not_wait_for_what_is_not_listed(api, monkeypatch, knobs, text):
    """`cmd &` 로 떼어 놓은 것, 또는 도는 명령을 묻는 끝점이 없는 판. 전처럼 내려가되 끝낸 것을 말한다."""
    ar_helpers.set_knobs(monkeypatch, idle=0.5, **knobs)
    id8, sid = start(api, text)
    rest(api, id8)
    assert gone(api, id8) < 4
    note = said(api, sid)[-1]
    assert "명령 1개를 끝냈다" in note and "read -t 30" in note and "기다렸" not in note


@pytest.mark.parametrize("text, n", [("AMP", 1), ("SHELL", 0)])
def test_stop_says_what_it_ended_only_when_something_ran(api, text, n):
    id8, sid = start(api, text)
    rest(api, id8)
    assert api.stop(id8)[0] is True
    assert sum("끝냈다" in x for x in said(api, sid)) == n and turns(api, sid)[-1]["end"]
    api.resume(sid, "다시", "/tmp")
    rest(api, id8)
    assert sum("끝냈다" in x for x in said(api, sid)) == n and all(t["end"] for t in turns(api, sid))      # 이어 띄워도 그 자리에 한 번 있다


# ------------------------------------------------- 못 가져온 브랜치

def stuck(sid, **names):
    p = os.path.join(os.path.dirname(ar_box.load(sid).home), "stuck.json")
    with open(p + ".new", "w") as f:
        json.dump({f"api/{n}": v for n, v in names.items()}, f)
    os.replace(p + ".new", p)


def test_a_branch_left_alone_is_said_once_until_it_clears(api):
    held = ["held", "덮지 않았다. 이름을 바꾸면 가져온다"]
    id8, sid = start(api)
    rest(api, id8)

    def turn(text="더"):
        n = len(turns(api, sid))
        api.send(ar_state.sock_path(sid), text)
        until(lambda: len(turns(api, sid)) > n)
        rest(api, id8)
        time.sleep(0.4)                                         # 가져오기는 턴 뒤 딴 스레드가 한다
        return [x for x in said(api, sid) if "덮지" in x or "체크아웃" in x]
    assert turn() == []
    stuck(sid, feat=held, two=held)
    first = turn()
    assert first == ["브랜치를 못 가져왔다 — api/feat, api/two: 덮지 않았다. 이름을 바꾸면 가져온다"]
    assert api.session_row(id8)["status"] == "idle"
    assert turn() == first
    stuck(sid, feat=["open", "체크아웃돼 있다"], two=held)     # 까닭이 바뀌면 할 일도 바뀐다
    assert turn()[1:] == ["브랜치를 못 가져왔다 — api/feat: 체크아웃돼 있다"]
    assert api.stop(id8)[0] is True
    assert api.resume(sid, "이어서", "/tmp")[0] is True         # 이어 띄워도 되풀이하지 않는다
    rest(api, id8)
    assert len(turn()) == 2
    stuck(sid)
    turn()
    stuck(sid, two=held)
    assert turn()[2:] == ["브랜치를 못 가져왔다 — api/two: 덮지 않았다. 이름을 바꾸면 가져온다"]


def test_a_one_shot_session_says_it_before_it_goes(api, monkeypatch):
    """끝내면서 한 가져오기에서 알게 된 것도 기록에 선다."""
    got = api.start("SLOW", "i1x1", cwd="/tmp", skip_perms=True, once=True)
    assert got.rc == 0
    sid, = ar_state.sids()
    stuck(sid, feat=["held", "덮지 않았다"])
    oc, ses = inside(sid)
    oc.interrupt(ses)
    gone(api, sid[:8])
    assert [x for x in said(api, sid) if "덮지" in x] == ["브랜치를 못 가져왔다 — api/feat: 덮지 않았다"]


# ------------------------------------------------- 넣은 글의 끝을 모를 때

def test_text_sent_to_a_stalled_box_is_reported_as_unknown_and_lands_once(api, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, POST_SEC=1, POST_MIN_SEC=0.5)
    id8, sid = start(api)
    rest(api, id8)
    with frozen(sid):
        t0 = time.monotonic()
        got = ar_state.ask(sid, "send", 5, text="늦은 글")
        assert got["ok"] is False and got.get("unsure") is True, got
        assert time.monotonic() - t0 < 3
        assert "답하지 않았다" in got["out"]
    until(lambda: len(turns(api, sid)) == 2)
    rest(api, id8)
    assert inside(sid)[0].messages(ar_state.read(sid)["oc"])[-1]["type"] == "idle" and len(turns(api, sid)) == 2


def test_send_does_not_start_when_too_little_time_is_left(api):
    id8, sid = start(api)
    rest(api, id8)
    with frozen(sid):
        t0 = time.monotonic()
        got = ar_state.ask(sid, "send", ar_super.POST_MIN_SEC, text="늦은 글")
        assert got["ok"] is False and not got.get("unsure") and time.monotonic() - t0 < 1
    time.sleep(0.5)
    assert len(turns(api, sid)) == 1 and api.session_row(id8)["status"] == "idle"


def test_text_that_never_left_is_a_plain_failure(api):
    id8, sid = start(api)
    rest(api, id8)
    os.unlink(os.path.join(os.path.dirname(ar_box.load(sid).run), "oc.sock"))
    got = ar_state.ask(sid, "send", 5, text="못 간 글")
    assert got["ok"] is False and not got.get("unsure")


# ------------------------------------------------- 권한 요청의 마감

def due(rid):
    query("UPDATE perm_ask SET expires_at='2020-01-01T00:00:00' WHERE id=?", rid)


def test_deadline_closes_the_request_and_alerts_once(api, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, HEART_SEC=0.1)
    id8, sid = start(api, "SHELL", skip_perms=False)
    rest(api, id8, "waiting")
    due(asks()[0]["id"])
    rest(api, id8)
    row, = until(lambda: [a for a in asks() if a["state"] == "expired"])
    assert row["answered_at"] and not row["reason"]
    result = next(b for r in transcript.tail_rows(api.rows(sid)) if r["type"] == "user" and isinstance(r["message"]["content"], list)
                  for b in r["message"]["content"] if b.get("type") == "tool_result")
    assert ar_super.LATE_WHY in result["content"]
    api.stop(id8)
    assert len(late_alerts()) == 1


def test_a_request_answered_in_time_never_alerts(api, monkeypatch):
    ar_helpers.set_knobs(monkeypatch, HEART_SEC=0.1)
    id8, sid = start(api, "SHELL", skip_perms=False)
    rest(api, id8, "waiting")
    rid = asks()[0]["id"]
    query("UPDATE perm_ask SET state='allow', answered_at='2026-01-01T00:00:00' WHERE id=?", rid)
    api.answer(sid, rid, "allow", "", None)
    rest(api, id8)
    due(rid)
    time.sleep(0.3)
    assert [a["state"] for a in asks()] == ["allow"] and late_alerts() == []


def just_passed(rid):
    """마감이 1초 앞서 지났다 → 그 앞에 누른 시각."""
    query("UPDATE perm_ask SET expires_at=? WHERE id=?", permask._stamp(permask._now() - datetime.timedelta(seconds=1)), rid)
    return permask._now() - datetime.timedelta(seconds=5)


class Box:
    """감독이 부르는 서버 자리 — 전한 답만 적는다. `during` 은 답을 전하는 도중에 부른다."""

    def __init__(self):
        self.replies, self.during = [], lambda: None

    def reply(self, oc, per, decision, message=""):
        self.replies.append(decision)
        self.during()

    def permissions(self):
        return []


@pytest.fixture
def waiting(api, monkeypatch):
    """기다리는 요청 하나를 든 감독 객체 — `(감독, 서버 자리, 요청 번호, 키로 답하기)`."""
    sid = driver.new_sid()
    ar_state.create({"sid": sid, "name": "x", "cwd": "/tmp", "model": "lab/small", "phase": "up", "pid": os.getpid(),
                     "proc_start": ar_state.proc_start(os.getpid()), "end": "done", "status": "busy", "status_at": 1, "started_at": 1,
                     "asks": {}, "oc": "ses_x", "once": False})
    sup = ar_super.Supervisor(sid)
    sup.act = sup.read = box = Box()
    conn = tracker.connect()
    rid, key = permask.open_request(conn, {"session_id": sid, "session_name": "x", "cwd": "/tmp", "watch": True, "tool_name": "Bash",
                                           "tool_input": {"command": "ls"}, "agent_type": ""})[:2]
    conn.close()
    sup.asks["per_1"] = {"rid": rid, "oc": "ses_x", "beat": 0.0, "since": 0.0}

    class Owner:
        FEATURES = frozenset()

        def answer(self, _sid, n, decision, reason, answers):
            ok, out = sup.on_answer({"rid": n, "decision": decision, "reason": reason, "until": time.monotonic() + 5})
            if not ok:
                raise driver.DriverError(out)
            return True
    monkeypatch.setattr(driver, "owner", lambda x: Owner())
    got = []

    def press(now=None):
        c = tracker.connect()
        try:
            got.append(permask.answer(c, key, "allow", now=now))
        finally:
            c.close()
    press.got = got
    yield sup, box, rid, press
    ar_state.drop(sid)


def test_answer_that_loses_to_the_deadline_is_told_so_once(waiting):
    """마감 직전에 누른 승인이 거절을 전하는 도중에 표에 섰다 — 세션은 거절 하나만 받고, 사람은 마감 알림 한 통을 받는다."""
    sup, box, rid, press = waiting
    early = just_passed(rid)
    t = threading.Thread(target=press, args=(early,))

    def during():
        t.start()
        until(lambda: asks()[0]["state"] == "allow")
    box.during = during
    sup.beat()
    t.join(5)
    assert press.got == [(False, "expired")] and box.replies == ["reject"]
    assert asks()[0]["state"] == "expired" and len(late_alerts()) == 1


def test_answer_that_beats_the_deadline_is_not_refused(waiting, monkeypatch):
    """감독이 마감을 읽은 바로 뒤에 앞서 누른 승인이 표에 섰다 — 거절하지 않고 그 승인을 전한다."""
    sup, box, rid, press = waiting
    real, early = permask.api_state, just_passed(rid)
    t = threading.Thread(target=press, args=(early,))

    def slow(conn, n):
        got = real(conn, n)
        sup.mu.acquire()                # 답을 표에 적었지만 아직 세션에 못 전한 순간에 멈춘다
        t.start()
        until(lambda: asks()[0]["state"] == "allow")
        sup.mu.release()
        return got
    monkeypatch.setattr(permask, "api_state", slow)
    sup.beat()
    t.join(5)
    assert press.got == [(True, "")] and box.replies == ["once"]
    assert asks()[0]["state"] == "allow" and late_alerts() == []


def test_deadline_that_could_not_be_written_is_written_later(waiting, monkeypatch):
    sup, box, rid, _press = waiting
    due(rid)
    real, broken = permask.expire, [True]

    def expire(conn, n, **kw):
        if broken:
            broken.pop()
            raise tracker.sqlite3.OperationalError("database is locked")
        return real(conn, n, **kw)
    monkeypatch.setattr(permask, "expire", expire)
    sup.beat()
    assert box.replies == ["reject"] and asks()[0]["state"] == "pending"
    sup.beat()
    sup.beat()
    assert box.replies == ["reject"] and asks()[0]["state"] == "expired" and len(late_alerts()) == 1


# ------------------------------------------------- 띄우던 쪽이 죽었을 때

def deaf(monkeypatch):
    """띄웠다는 답을 들을 쪽이 없는 채로 띄운다."""
    pids = []

    def spawn(sid, prompt, resume):
        p = subprocess.Popen([sys.executable, ar_driver.SUPER, sid], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        p.stdout.close()
        p.stdin.write(json.dumps({"prompt": prompt, "resume": resume}).encode())
        p.stdin.close()
        p.wait()
        pids.append(until(lambda: ar_state.read(sid) and ar_state.read(sid)["pid"], why="pid"))
        return True, ""
    monkeypatch.setattr(ar_driver, "_spawn", spawn)
    return pids


@pytest.mark.parametrize("once", [False, True])
def test_first_launch_nobody_heard_of_goes_away_with_its_box(api, monkeypatch, once):
    pids = deaf(monkeypatch)
    assert api.start("SLOW", "i1x1", cwd="/tmp", skip_perms=True, once=once).rc == 0
    until(lambda: not ar_state.proc_start(pids[0]))
    assert ar_state.sids() == [] and api.live(ended=True) == []
    assert os.listdir(os.path.dirname(ar_box._dir(driver.new_sid()))) == []


def test_resume_nobody_heard_of_keeps_working(api, monkeypatch):
    id8, sid = start(api)
    rest(api, id8)
    api.stop(id8)
    pids = deaf(monkeypatch)
    assert api.resume(sid, "이어서", "/tmp").ok
    until(lambda: len(turns(api, sid)) == 2)
    row = rest(api, id8)
    assert row["pid"] == pids[0] and row["sock"]


# ── 금액 장부(이슈 #20686) ───────────────────────────────────────────────

class _Model(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        body = json.dumps({"usage": {"prompt_tokens": 9, "completion_tokens": 3, "cost": 0.0021}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)


def has_table():
    """스키마를 짓지 않고 본다 — `tracker.connect` 로 보면 이 프로세스가 표를 만들 수 있다."""
    conn = sqlite3.connect(tracker.DB_PATH)
    try:
        return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE name='llm_call'").fetchone())
    finally:
        conn.close()


def test_supervisor_loads_the_table(api, monkeypatch, tmp_path):
    """콘솔이 새 표를 아직 안 만들었을 수 있다 — 감독이 뜰 때 싣고, 그 중계가 거기에 적는다."""
    monkeypatch.setenv("WATCHDOG_PLUGINS", "apirun")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Model)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        site = tmp_path / "site.toml"
        site.write_text(ar_helpers.SITE.replace(":9/", f":{srv.server_port}/"), encoding="utf-8")
        for f in glob.glob(tracker.DB_PATH + "*"):
            os.unlink(f)
        assert not has_table()
        _id8, sid = start(api, model="lab/small")
        model = ar_state.read(sid)["model"]
        body = json.dumps({"model": model, "messages": []}).encode()
        s = ar_state.dial(os.path.join(ar_box.load(sid).run, "relay.sock"))
        try:
            s.settimeout(10)
            s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%b"
                      % (len(body), body))
            while s.recv(65536):
                pass
        finally:
            s.close()
        # 표는 감독이 실은 스키마로 그 첫 쓰기 때 생긴다 — 싣지 않았으면 줄이 쥐인 채 남는다
        (row,) = until(lambda: has_table() and query("SELECT * FROM llm_call"), why="장부의 줄")
        assert (row["sid"], f"{row['place']}/{row['model']}", row["usd"], row["src"]) == (sid, model, 0.0021, "bill")
    finally:
        srv.shutdown()
        srv.server_close()


def test_session_starts_without_the_table(api, monkeypatch):
    monkeypatch.setenv("WATCHDOG_PLUGINS", "")          # 감독이 플러그인을 못 찾는 판
    _id8, sid = start(api)
    with open(ar_state.path(sid, ".log"), encoding="utf-8") as f:
        assert f.read().count("금액 장부의 표를 못 실었다") == 1


ROW = {"at": "2026-12-24T01:02:03Z", "sid": "0a1b2c3d", "place": "lab", "model": "org/fast", "sec": 1.5, "code": 499,
       "tok_in": 9, "tok_cached": None, "tok_out": 3, "usd": 0.0123, "src": "bill", "why": "", "gen": "gen-xyz"}


@pytest.fixture
def book():
    """줄 하나를 쥔 장부와, 그 DB 의 쓰기 잠금을 쥔 다른 접속. `(장부, 접속)`."""
    conn = tracker.connect()
    conn.executescript(ar_ledger.SQL)
    conn.close()
    other = sqlite3.connect(tracker.DB_PATH, check_same_thread=False)
    other.execute("BEGIN IMMEDIATE")
    yield ar_ledger.Ledger(), other
    other.close()


def ending(ledger, close=lambda: None):
    return types.SimpleNamespace(child=None, relay=types.SimpleNamespace(close=close), ledger=ledger)


def booked():
    return [r["gen"] for r in query("SELECT gen FROM llm_call")]


def test_locked_ledger_does_not_hold_the_end(book, capsys):
    """DB 가 잠겼고 다른 스레드가 먼저 그것을 기다리고 있어도(핵심의 시한 15초) 끝은 2초 남짓이다."""
    ledger, other = book
    first = threading.Thread(target=ledger.add, args=(dict(ROW, gen="gen-1"),))
    first.start()
    until(ledger.left)
    t0 = time.monotonic()
    # 줄은 중계를 닫는 동안에도 들어온다
    ar_super.Supervisor.close_box(ending(ledger, lambda: ledger.hold(ROW)))
    assert time.monotonic() - t0 < 3.5
    err = capsys.readouterr().err
    assert err.count("금액 장부에 아직 못 적은 줄") == 2 and err.count("금액 장부에 못 적었다") == 1 and "gen-" not in err and "0a1b2c3d" not in err
    for part in ("2026-12-24T01:02:03Z", "lab/org/fast", "499", "0.0123", "9/-/3"):
        assert part in err, part
    other.rollback()
    first.join(10)
    until(lambda: len(booked()) == 2)
    assert sorted(booked()) == ["gen-1", "gen-xyz"]          # 두고 온 쓰기와 겹쳐도 한 번씩이다


def test_rows_are_logged_before_the_last_try(book, monkeypatch):
    """쓰는 중에 죽어도 줄이 로그에 있다. 그사이 잠금이 풀리면 적었다고 말한다."""
    ledger, other = book
    ledger.hold(ROW)
    seen = []
    monkeypatch.setattr(ar_super, "say", seen.append)
    connect = tracker.connect

    def opened():
        seen.append("연다")
        threading.Timer(0.3, other.rollback).start()
        return connect()
    ledger._connect = opened
    ar_super.Supervisor.close_box(ending(ledger))
    assert [s.split(" — ")[0] for s in seen] == ["금액 장부에 아직 못 적은 줄", "연다", "위의 줄을 금액 장부에 적었다"]
    assert booked() == ["gen-xyz"]


def test_nothing_held_says_nothing(book, capsys):
    ar_super.Supervisor.close_box(ending(book[0]))
    assert capsys.readouterr().err == ""


# ------------------------------------------------- 세션에 실을 글

def text_file(sid, name):
    return os.path.join(ar_box.load(sid).run, name)


def read_text(sid, name):
    with open(text_file(sid, name), encoding="utf-8") as f:
        return f.read()


def turn(d, sid, text):
    """글 하나를 넣고 턴 끝 손질까지 끝나기를 기다린다. 손질은 글을 적고 나서 브랜치를 가져온다."""
    at = os.path.join(os.path.dirname(ar_box.load(sid).home), "fetched")
    count = lambda: os.path.getsize(at) if os.path.exists(at) else 0       # noqa: E731
    was = count()
    d.send(ar_state.sock_path(sid), text)
    until(lambda: count() > was, why="턴 끝 손질")


def attach(id8, title):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, title, size="M")
        tracker.attach_session(conn, iid, id8, {"sid": "", "name": "x", "started": ""})
        conn.commit()
        return iid
    finally:
        conn.close()


def test_the_texts_are_there_from_the_start_and_say_who_is_the_main_session(api):
    id8, sid = start(api, "SLOW")                               # 첫 턴이 안 끝난 동안이다. 턴 끝 손질이 적은 것이 아니다
    assert api.session_row(id8)["status"] == "busy"
    assert read_text(sid, "main-session") == ar_state.read(sid)["oc"]
    main, sub = read_text(sid, "rules-main.md"), read_text(sid, "rules-sub.md")
    for text in (main, sub):
        assert "관제소 팀 규칙" in text and "## 이 세션의 자리와 낱말" in text
    assert "subagent 짧은 판" in sub and "subagent 짧은 판" not in main
    assert "관제소 이슈에 붙어 있다" not in main


def test_an_issue_attached_later_shows_up_after_the_turn_and_the_same_text_is_not_rewritten(api):
    id8, sid = start(api)
    rest(api, id8)
    iid = attach(id8, "나중에 붙인 이슈")
    turn(api, sid, "다음")
    main = read_text(sid, "rules-main.md")
    assert f"#{iid} [" in main and "나중에 붙인 이슈" in main and "관제소 이슈에 붙어 있다" in main
    assert "나중에 붙인 이슈" not in read_text(sid, "rules-sub.md")
    rest(api, id8)
    was = {n: os.stat(text_file(sid, n)) for n in ("rules-main.md", "rules-sub.md")}
    turn(api, sid, "또")
    for name, st in was.items():
        now = os.stat(text_file(sid, name))
        assert (now.st_ino, now.st_mtime_ns) == (st.st_ino, st.st_mtime_ns), name


def test_a_tracker_that_cannot_be_read_neither_stops_the_session_nor_drops_what_was_read(api, monkeypatch, tmp_path):
    flag = tmp_path / "db_broken"
    flag.write_text("x")
    ar_helpers.set_knobs(monkeypatch, db_flag=str(flag))
    id8, sid = start(api)
    rest(api, id8)                                              # 띄울 때 못 읽어도 뜬다
    assert "관제소 팀 규칙" in read_text(sid, "rules-main.md")
    flag.unlink()
    attach(id8, "읽어 둔 이슈")
    turn(api, sid, "다음")
    assert "읽어 둔 이슈" in read_text(sid, "rules-main.md")
    rest(api, id8)
    flag.write_text("x")
    turn(api, sid, "또")                                        # 못 읽은 턴도 끝까지 간다
    rest(api, id8)
    assert "읽어 둔 이슈" in read_text(sid, "rules-main.md")
    with open(ar_state.path(sid, ".log"), encoding="utf-8") as f:
        assert "붙은 이슈를 못 읽었다" in f.read()


def _bare_supervisor(tmp_path):
    (tmp_path / "run").mkdir()
    return types.SimpleNamespace(role="", briefing=threading.Lock(), sid="abcdef12-0000-0000-0000-000000000000", linked=[],
                                 box=types.SimpleNamespace(run=str(tmp_path / "run")))


def test_a_locked_tracker_holds_the_turn_end_only_briefly(tmp_path, monkeypatch):
    """잠긴 DB 를 `BUSY_TIMEOUT_SEC` 만큼 기다리면 띄울 때의 첫 글과 턴 끝의 브랜치 가져오기가 그만큼 늦는다."""
    db = str(tmp_path / "locked.db")
    holder = sqlite3.connect(db, isolation_level=None)          # 옛 저널 방식이라야 쓰는 쪽이 읽는 쪽을 막는다
    holder.execute("CREATE TABLE t(x)")
    holder.execute("BEGIN EXCLUSIVE")
    monkeypatch.setattr(tracker, "DB_PATH", db)
    me = _bare_supervisor(tmp_path)
    try:
        began = time.monotonic()
        ar_super.Supervisor.brief(me)
        took = time.monotonic() - began
    finally:
        holder.close()
    assert ar_super.BRIEF_DB_SEC * 0.5 <= took < 8, took
    assert os.path.exists(os.path.join(me.box.run, "rules-main.md"))


def test_brief_never_raises_when_the_texts_cannot_be_built(tmp_path, monkeypatch):
    import ar_rules

    def broken(_linked):
        raise OSError("규칙 파일이 없다")
    monkeypatch.setattr(ar_rules, "texts", broken)
    me = _bare_supervisor(tmp_path)
    ar_super.Supervisor.brief(me)
    assert os.listdir(me.box.run) == []


# ------------------------------------------------- 턴 끝의 물음과 맥락의 크기(이슈 #20643)

def with_db(fn):
    conn = tracker.connect()
    try:
        got = fn(conn)
        conn.commit()
        return got
    finally:
        conn.close()


def heard(sid):
    """모델에게 간 감독의 말들 (갈래, 글)."""
    oc, ses = inside(sid)
    return [(m["metadata"]["watchdog"], m["text"]) for m in oc.messages(ses) if m["type"] == "synthetic" and "watchdog" in (m.get("metadata") or {})]


def asking(api, title="물을 이슈", **cells):
    """이슈에 붙어 쉬는 세션."""
    id8, sid = start(api)
    rest(api, id8)
    iid = attach(id8, title)
    for k, v in cells.items():
        query(f"UPDATE issue SET {k}=? WHERE id=?", v, iid)
    return id8, sid, iid


def test_a_question_in_chat_is_sent_back_once_before_the_row_rests(api):
    id8, sid, iid = asking(api)
    seen = os.path.getsize(fetched := os.path.join(os.path.dirname(ar_box.load(sid).home), "fetched"))
    ino = os.stat(api.rows(sid)).st_ino
    api.send(ar_state.sock_path(sid), "NAG")                    # 되돌려도 또 묻는 모델
    rest(api, id8)
    (kind, text), = heard(sid)                                  # 처음 쉬는 것을 본 때에 벌써 되돌린 뒤다
    assert kind == "ask" and f"issue-ask {iid} --short" in text and "/issue-ask" not in text and os.sep + "home" not in text
    assert os.stat(api.rows(sid)).st_ino == ino, "정하기 전에 턴의 끝을 적어 파일을 다시 지었다"
    last = turns(api, sid)[-1]
    assert [e["text"] for e in last["entries"]][0] == "NAG" and last["end"] and len(turns(api, sid)) == 2
    assert sum(e["t"] == "say" and "되돌렸다" in e["text"] for e in last["entries"]) == 1
    assert "[watchdog]" not in open(api.rows(sid), encoding="utf-8").read()
    until(lambda: os.path.getsize(fetched) == seen + 1, why="턴 끝 손질은 한 번이다")
    api.send(ar_state.sock_path(sid), "NAG 또")                 # 새 사람 글에는 다시 한 번
    rest(api, id8)
    assert len(heard(sid)) == 2


def test_an_open_card_covers_the_question(api):
    id8, sid, iid = asking(api)
    with_db(lambda c: tracker.add_decision(c, iid, title="어느 쪽", body="본문"))
    turn(api, sid, "QUIZ")
    rest(api, id8)
    assert heard(sid) == []


def test_a_closed_issue_is_told_to_register_one(api):
    id8, sid, iid = asking(api, state="done")
    turn(api, sid, "QUIZ")
    (_, text), = heard(sid)
    assert f"Issue #{iid} is already closed" in text and "--size S --body" in text and "--attach" not in text and "issue-ask" not in text


@pytest.mark.parametrize("cells", [None, {"kind": "chat"}])
def test_a_session_nobody_answers_by_card_is_left_alone(api, cells):
    if cells is None:
        id8, sid = start(api)
        rest(api, id8)
    else:
        id8, sid, _ = asking(api, **cells)
    turn(api, sid, "QUIZ")
    rest(api, id8)
    assert heard(sid) == []


def test_a_tracker_that_cannot_be_read_ends_the_turn_as_usual(api, monkeypatch, tmp_path):
    flag = tmp_path / "db_broken"
    ar_helpers.set_knobs(monkeypatch, db_flag=str(flag))
    id8, sid, _ = asking(api)
    flag.write_text("x")
    turn(api, sid, "QUIZ")
    rest(api, id8)
    assert heard(sid) == [] and turns(api, sid)[-1]["end"]


def test_a_sent_back_session_is_not_stopped_by_the_idle_clock(api, monkeypatch):
    """쉼 끄기가 짧아도 되돌린 턴을 다 돌고 나서 내려간다."""
    ar_helpers.set_knobs(monkeypatch, idle=2)       # 첫 턴이 끝나고 글을 넣기까지는 살아 있어야 한다. 바쁘면 그 사이가 1초에 가깝다
    id8, sid, _ = asking(api)
    api.send(ar_state.sock_path(sid), "QUIZ")
    until(lambda: (r := api.session_row(id8)) and not r["pid"], why="쉬어 내려간다")
    last = turns(api, sid)[-1]
    assert last["last_say"] == "끝났다" and last["end"]


class Oc:
    """글을 받는 손만 있는 서버."""

    def __init__(self, error=None):
        self.got, self.error = [], error

    def note(self, _oc, text, metadata, *, resume):
        assert self.saved, "적기 전에 말했다"
        self.got.append((text, metadata, resume))
        if self.error:
            raise self.error
        return "msg_new"


def _sup(monkeypatch, tmp_path, oc, dialed=True, **s):
    me = object.__new__(ar_super.Supervisor)
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)

    def client(_sec, on=lambda: None):
        if dialed:
            on()
        return oc
    me.__dict__.update(sid="abcdef12-0000-0000-0000-000000000000", oc="ses_1", s={"once": False, "model": "lab/ds", **s}, gate=threading.Lock(),
                       mu=threading.RLock(), turns=3, closing=False, quit="", busy=True, quiet_ticks=2, pending=set(), posted=True, quiet_at=0.0,
                       window=1000, cut_at=700, sized="", linked=[], client=client, saved=[], box=types.SimpleNamespace(run=str(run)))
    me.save = lambda **cells: me.saved.append(cells)
    monkeypatch.setattr(ar_super.ar_rules, "unasked", lambda *a: "[watchdog] Post it")
    monkeypatch.setattr(ar_super, "_ro", contextlib.nullcontext)
    oc.saved = me.saved
    return me


def _msgs(outcome="succeeded", **answer):
    t = {"created": 1_700_000_000_000}
    return [{"id": "u1", "type": "user", "text": "해 줘", "time": t},
            {"id": "a1", "type": "assistant", "content": [{"type": "text", "text": "할까요?"}], "time": t, **answer},
            {"id": "i1", "type": "idle", "outcome": outcome, "time": t}]


def test_send_back_marks_the_human_message_before_it_speaks(monkeypatch, tmp_path):
    oc = Oc()
    me = _sup(monkeypatch, tmp_path, oc)
    assert me.send_back(_msgs(), 3) is True
    assert oc.got == [("[watchdog] Post it", {"watchdog": "ask"}, True)] and me.saved == [{"asked_back": "u1"}]
    assert me.pending == {"msg_new"} and me.quiet_ticks == 0 and me.busy and not me.gate.locked()
    assert me.send_back(_msgs(), 4) is False
    again = _sup(monkeypatch, tmp_path, oc, asked_back="u1")    # 이어 띄운 감독
    assert again.send_back(_msgs(), 3) is False and len(oc.got) == 1


@pytest.mark.parametrize("what", ["interrupted", "failed", "cut", "once", "gate", "closing", "newer", "unsaved"])
def test_send_back_stays_out_of_the_way(monkeypatch, tmp_path, what):
    oc = Oc()
    me = _sup(monkeypatch, tmp_path, oc, once=what == "once")
    messages, turns_ = _msgs(what if what in ("interrupted", "failed") else "succeeded"), 3
    if what == "cut":
        messages.pop()
    elif what == "gate":
        me.gate.acquire()                                       # 글이 들어오거나 사람이 끊는 중이다
    elif what == "closing":
        me.closing = True
    elif what == "newer":
        turns_ = 2
    elif what == "unsaved":
        me.save = lambda **_: (_ for _ in ()).throw(OSError("디스크가 찼다"))
    assert me.send_back(messages, turns_) is False
    assert oc.got == [] and me.gate.locked() == (what == "gate")


def test_send_back_that_may_have_landed_waits_and_never_repeats(monkeypatch, tmp_path):
    oc = Oc(ar_oc.OcError(0, "시한을 넘겼다"))
    me = _sup(monkeypatch, tmp_path, oc)
    assert me.send_back(_msgs(), 3) is True and me.quiet_ticks == 0 and me.pending == set()
    assert me.send_back(_msgs(), 3) is False and len(oc.got) == 1
    for refused in (_sup(monkeypatch, tmp_path, Oc(ar_oc.OcError(404, "없다"))), _sup(monkeypatch, tmp_path, Oc(ar_oc.OcError(0, "닿지 못했다")), dialed=False)):
        assert refused.send_back(_msgs(), 3) is False


def test_measure_speaks_once_until_the_size_falls_below_the_line(monkeypatch, tmp_path):
    oc = Oc()
    me = _sup(monkeypatch, tmp_path, oc)
    me.can_relay = lambda: True

    def at(n, running=True):
        me.measure(_msgs(tokens={"input": n, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}}), running)
        return len(oc.got)
    assert at(699) == 0
    assert at(700, running=False) == 0                          # 쉬는 세션은 깨우지 않는다. 다음 턴에 말한다
    assert at(700) == 1 and at(900) == 1
    text, meta, resume = oc.got[0]
    assert "700 tokens" in text and "HANDOFF.md" in text and "`handoff-relay`" in text and meta == {"watchdog": "ctx"} and resume is False
    assert at(100, running=False) == 1 and at(800) == 2         # 대화를 줄인 뒤 다시 넘었다
    assert me.saved == [{"ctx_told": True}, {"ctx_told": False}, {"ctx_told": True}]
    assert json.loads((tmp_path / "run" / "ctx.json").read_text()) == {
        "session": me.sid, "model": "lab/ds", "turns": 1, "used": 800, "limit": 1000, "cut": 700}


@pytest.mark.parametrize("heir, sizes, want", [
    ((), [800], "handoff-relay"),                                       # 처음 띄운 세션은 한 번 넘겨 볼 수 있다
    (("old", "feat", "c0"), [800], "wrap up"),
    (("old", "feat", "c0"), [None, 800, 900], "wrap up"),               # 토큰을 안 준 답은 첫 답으로 세지 않는다
    (("old", "feat", "c0"), [699, 800], "handoff-relay"),
    (("old", "feat", "c0"), [800, 300, 900], "handoff-relay")])
def test_an_heir_that_was_never_under_the_line_is_told_to_wrap_up(monkeypatch, tmp_path, heir, sizes, want):
    oc = Oc()
    me = _sup(monkeypatch, tmp_path, oc, heir_of=list(heir))
    me.can_relay = lambda: True
    messages = [{"id": f"a{n}", "type": "assistant", "content": [], "time": {"created": n}, **({} if size is None else {"tokens": {"input": size}})}
                for n, size in enumerate(sizes)]
    me.measure(messages, True)
    (text, _meta, _resume), = oc.got
    assert [w for w in ("handoff-relay", "wrap up") if w in text] == [want]


@pytest.mark.parametrize("on, default, given, want", [
    ("api", "claude", {}, True), ("both", "api", {}, True), ("both", "claude", {}, True), ("claude", "api", {}, False),
    ("api", "claude", {"once": True}, False), ("api", "claude", {"kind": "chat"}, False), ("api", "claude", {"state": "done"}, False),
    ("api", "claude", {"origin": "commit"}, False), ("api", "claude", {"broken": True}, False)])
def test_relay_is_advised_only_when_the_console_would_start_an_api_session(api, monkeypatch, tmp_path, on, default, given, want):
    """새 세션이 Claude 로 뜨는 관제소는 `handoff-relay` 를 거절한다. 권하면 선을 넘은 맥락으로 헤맨다."""
    import defaults
    oc = Oc()
    me = _sup(monkeypatch, tmp_path, oc, once=given.get("once", False), model="lab/small")
    monkeypatch.setattr(ar_super, "_ro", lambda: contextlib.closing(tracker.connect_ro()))

    def seed(c):
        defaults.put(c, "driver.on", on)
        defaults.put(c, "driver.default", default)
        iid = tracker.create(c, "일", size="M")
        tracker.attach_session(c, iid, me.sid[:8], {"sid": "", "name": "x", "started": ""})
        c.execute("UPDATE issue SET kind=?, state=? WHERE id=?", (given.get("kind", "normal"), given.get("state", "doing"), iid))
        c.execute("UPDATE issue_session SET origin=? WHERE issue_id=?", (given.get("origin", "attach"), iid))
    with_db(seed)
    if given.get("broken"):
        monkeypatch.setattr(ar_super.ar_rules, "issues", lambda *a: 1 / 0)
    me.measure(_msgs(tokens={"input": 800, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}}), True)
    (text, _meta, _resume), = oc.got
    assert ("handoff-relay" in text, "wrap up" in text) == (want, not want)


def test_measure_without_a_window_says_unknown_and_never_speaks(monkeypatch, tmp_path):
    oc = Oc()
    me = _sup(monkeypatch, tmp_path, oc)
    me.window = me.cut_at = 0
    me.measure(_msgs(tokens={"input": 10 ** 7}), True)
    got = json.loads((tmp_path / "run" / "ctx.json").read_text())
    assert got["used"] == 10 ** 7 and got["limit"] is got["cut"] is None and oc.got == []


def test_the_line_follows_the_setting_and_a_session_without_an_issue_wraps_up(api, tmp_path, monkeypatch):
    import defaults
    site = tmp_path / "site.toml"
    ar_helpers.set_knobs(monkeypatch, step=0.1)                 # 말은 도는 턴에만 넣는다. 감독이 도는 턴을 볼 만큼 끈다
    site.write_text(ar_helpers.SITE + "context = 1000\n", encoding="utf-8")
    monkeypatch.setattr(ar_driver.ar_conf, "SESSION_MIN", 0)            # 선을 작게 잡으려고 맥락을 줄였다
    with_db(lambda c: defaults.put(c, "launch.ctx_max", "50"))
    id8, sid = start(api, "TOK 600 SHELL")
    rest(api, id8)
    assert json.loads(read_text(sid, "ctx.json"))["cut"] == 500 and ar_state.read(sid)["ctx_pct"] == 50
    n = len(turns(api, sid))
    api.send(ar_state.sock_path(sid), "TOK 700 SHELL")
    rest(api, id8)
    assert len(turns(api, sid)) == n + 1
    (kind, text), = heard(sid)
    assert kind == "ctx" and "500 token line" in text and "wrap up" in text and "handoff-relay" not in text
    assert ar_state.read(sid)["ctx_told"] is True


def test_a_resting_place_refuses_a_new_session_and_a_resume(api, monkeypatch):
    import ar_rest
    monkeypatch.setattr(ar_rest, "tell", lambda *a, **kw: None)
    got = api.start("인사해", "rest0", cwd="~", model="lab/small")
    assert got.rc == 0
    sid = ar_state.sid_of(got.id8)
    assert api.stop(got.id8)[0]
    ar_rest.start("lab", "추론 서버가 HTTP 500 으로 답했다")
    new, again = api.start("인사해", "rest1", cwd="~", model="lab/small"), api.resume(sid, "이어서", "~")
    assert new.rc and "까지 쉰다" in new.out and not again.ok and "까지 쉰다" in again.out


def test_a_turn_the_relay_ended_says_why_only_when_it_failed():
    sup = ar_super.Supervisor.__new__(ar_super.Supervisor)
    said, sup.wake = [], threading.Event()
    sup.tell = said.append
    sup.say_halted("API 서버 「lab」 이 14:20까지 쉰다", [{"type": "idle", "outcome": "succeeded"}])
    sup.say_halted("", [{"type": "idle", "outcome": "failed"}])
    assert said == []
    sup.say_halted("API 서버 「lab」 이 14:20까지 쉰다", [{"type": "idle", "outcome": "failed"}])
    assert len(said) == 1 and "14:20까지 쉰다" in said[0] and sup.wake.is_set()
    # 실패한 턴의 줄이 같은 까닭을 이미 말한다. 두 번 적지 않는다
    sup.say_halted("API 서버 「lab」 이 14:20까지 쉰다", [{"type": "idle", "outcome": "failed", "error": {"message": "API 서버 「lab」 이 14:20까지 쉰다"}}])
    assert said[1:] == ["턴이 멈췄다. 풀린 뒤에 글을 보내면 이어서 한다."]


# ------------------------------------------------- 되풀이를 끊고 사람에게 묻기, 못 줄이는 대화(이슈 #20731)

def alerts(iid=None):
    return [r for r in query("SELECT * FROM notification ORDER BY id") if r["kind"] in ("decision", "blocked") and (iid is None or r["issue_id"] == iid)]


def cards(iid):
    return query("SELECT * FROM issue_decision WHERE issue_id=? ORDER BY id", iid)


def driver_notes(api, sid):
    return [r["content"] for r in map(json.loads, open(api.rows(sid), encoding="utf-8")) if r.get("subtype") == transcript.DRIVER_NOTE]


def shells(sid):
    oc, ses = inside(sid)
    return sum(b["type"] == "tool" for m in oc.messages(ses) if m["type"] == "assistant" for b in m["content"])


def test_the_same_call_five_times_cuts_the_turn_and_asks_on_the_issue(api):
    id8, sid, iid = asking(api)
    api.send(ar_state.sock_path(sid), "LOOP 500")
    note, = until(lambda: driver_notes(api, sid), why="기록에 까닭이 선다")
    rest(api, id8)
    card, = cards(iid)
    assert ar_super.SAME_CALLS <= shells(sid) < 500 and turns(api, sid)[-1]["end"]["why"] == "interrupt"
    assert "5번" in note and f"{iid}.{card['seq']}" in note
    assert card["state"] == "open" and card["default_opt"] is None and "Bash" in card["body"] and "echo ran" in card["body"]
    assert "echo ran" not in card["title"]
    assert tracker.WAIT_DECISION_TAG in query("SELECT tags FROM issue WHERE id=?", iid)[0]["tags"].split(",")
    told, = alerts()
    assert (told["kind"], told["issue_id"], told["sent"]) == ("decision", iid, 1) and told["url"].endswith(f"/decisions?d={card['id']}")
    assert card["notified_at"] and "echo ran" not in told["title"] + told["body"]
    time.sleep(0.5)
    assert len(cards(iid)) == len(alerts()) == len(driver_notes(api, sid)) == 1


def test_a_second_loop_replaces_the_card_nobody_answered(api):
    """답 안 한 카드 둘이 서면 하나에 답해도 세션이 안 깬다."""
    id8, sid, iid = asking(api)
    for n in (1, 2):
        api.send(ar_state.sock_path(sid), "LOOP 500")
        until(lambda: len(driver_notes(api, sid)) == n, why=f"{n}번째")
        rest(api, id8)
    assert [c["state"] for c in cards(iid)] == ["dropped", "open"]


@pytest.mark.parametrize("text", ["LOOP 4", "LOOP 9 VARY"])
def test_four_calls_or_different_ones_are_left_alone(api, text):
    id8, sid, iid = asking(api)
    turn(api, sid, text)
    rest(api, id8)
    assert shells(sid) == int(text.split()[1]) and turns(api, sid)[-1]["last_say"] == "끝났다"
    assert cards(iid) == alerts() == driver_notes(api, sid) == []


@pytest.mark.parametrize("cells", [None, {"kind": "chat"}, {"state": "done"}])
def test_a_loop_nobody_can_answer_by_card_only_alerts(api, cells):
    if cells is None:
        id8, sid = start(api)
        rest(api, id8)
    else:
        id8, sid, iid = asking(api, **cells)
    api.send(ar_state.sock_path(sid), "LOOP 500")
    until(lambda: driver_notes(api, sid))
    told, = alerts()
    assert told["kind"] == "blocked" and query("SELECT * FROM issue_decision") == []


def test_a_one_shot_session_waits_until_the_loop_is_told(api, monkeypatch):
    got = api.start("LOOP 500", "i1x1", cwd="/tmp", skip_perms=True, once=True)
    assert got.rc == 0
    sid, = ar_state.sids()
    until(lambda: not api.session_row(sid[:8])["pid"], 15, why="내려간다")
    assert len(alerts()) == 1 and len(driver_notes(api, sid)) == 1


def test_a_loop_waiting_for_a_person_is_not_cut_under_their_hand(monkeypatch):
    me = object.__new__(ar_super.Supervisor)
    went = []
    me.__dict__.update(asks={"per_1": {}}, cutter=None, aside=lambda fn: went.append(fn) or threading.current_thread())
    monkeypatch.setattr(ar_super.ar_record, "repeated", lambda messages, n: ("shell", {}))
    me.look_loop([])
    assert went == []
    me.asks = {}
    me.look_loop([])
    me.look_loop([])                                            # 끊는 중이면 하나 더 세우지 않는다
    assert went == [me.halt_loop]


def test_a_conversation_that_cannot_be_shrunk_twice_is_told_once(api):
    id8, sid, iid = asking(api)
    turn(api, sid, "CROWD")
    rest(api, id8)
    assert alerts() == driver_notes(api, sid) == []             # 한 번은 봐준다
    turn(api, sid, "다시")
    note, = until(lambda: driver_notes(api, sid))
    assert "새 세션" in note and f"#{iid}" in note
    turn(api, sid, "또")
    rest(api, id8)
    time.sleep(0.3)
    told, = alerts()
    assert (told["kind"], told["issue_id"]) == ("blocked", iid) and len(driver_notes(api, sid)) == 1 and cards(iid) == []
    assert ar_state.read(sid)["shrink_told"] is True            # 이어 띄운 감독도 다시 말하지 않는다


# ------------------------------------------------- 하위 일꾼의 모델

def pick_helper(name, effort=""):
    for key, v in (("api.helper_model", name), ("api.helper_effort", effort)):
        query("INSERT OR REPLACE INTO setting(key, value, updated) VALUES(?, ?, '')", key, v)


def box_models(sid):
    return list(json.loads(read_text(sid, ar_box.CONFIG))["providers"]["wd"]["models"])


def test_the_box_is_told_the_helper_model_picked_at_its_start(api):
    pick_helper("lab/big")
    _id8, sid = start(api, model="lab/small")
    assert box_models(sid) == ["lab/small", "lab/big"]
    assert json.loads(read_text(sid, ar_box.CONFIG))["agents"]["general"] == {"model": "wd/lab/big"}


@pytest.mark.parametrize("name", ["", "lab/small"])
def test_a_helper_that_is_the_sessions_model_adds_nothing(api, name):
    pick_helper(name, "low")
    _id8, sid = start(api, model="lab/small")
    assert box_models(sid) == ["lab/small"] and "general" not in json.loads(read_text(sid, ar_box.CONFIG)).get("agents", {})


def test_a_helper_model_that_cannot_be_used_still_lets_the_session_start_and_says_why(api):
    pick_helper("lab/없다")
    got = api.start("안녕", "i1x1", cwd="/tmp", skip_perms=True, model="lab/small")
    assert got.rc == 0 and "lab/없다" in got.out and "세션의 모델" in got.out, got.out
    sid = ar_state.sid_of(got.id8)
    assert box_models(sid) == ["lab/small"]

    def recorded():
        with open(api.rows(sid), encoding="utf-8") as f:
            return "lab/없다" in f.read()
    until(recorded, why="기록에 까닭")


@pytest.mark.parametrize("set_to, own, sent", [("", "high", "high"), ("low", "high", "low"), ("max", "", "high"), ("", "", "")])
def test_the_effort_of_the_helper(api, set_to, own, sent):
    pick_helper("lab/big", set_to)
    assert ar_super.helper_for("lab/small", own)[0::2] == ("lab/big", sent)
