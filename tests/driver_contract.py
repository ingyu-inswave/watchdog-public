"""구동기 계약의 시험(이슈 #20637) — `driver` 머리말의 약속 가운데 부르는 쪽이 기대는 것. 구동기마다 `Contract` 를 물려받아 돌린다
(가짜는 `test_driver.py`, 플러그인의 구동기는 그 플러그인의 시험).

진짜 구동기는 따로 도는 프로세스라 결과를 곧바로 못 본다. 그래서 상태는 `until` 로 기다려 잰다."""
import json
import os
import signal
import subprocess
import sys
import time

import pytest

import claude_run
import driver
import permask
import sessguard
import tracker
import transcript

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SENDER = """
import sys, driver
d, sock = driver.get("api"), driver.live_rows()[0]["sock"]
print("ready", flush=True)
sys.stdin.readline()                    # 둘이 함께 출발한다
for i in range(int(sys.argv[1]), int(sys.argv[1]) + 5):
    d.send(sock, f"글 {i}", timeout=10)
"""


RECEIVED = ("human", "peer")      # 받은 글의 `origin.kind`. 터미널이 없는 구동기는 띄운 글 뒤를 `peer` 로 적는다(`driver` 「기록의 줄」)


def until(fn, sec=15, why=""):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        if got := fn():
            return got
        time.sleep(0.01)
    raise AssertionError(f"{sec}초 안에 안 됐다 {why}")


class Contract:
    ASK = BUSY = ""             # 권한을 묻게 하는 글, 멈출 때까지 도는 글

    @pytest.fixture
    def d(self):
        raise NotImplementedError

    @pytest.fixture
    def no_boot(self):
        """띄우기가 지게 만들고 그 까닭에 들 글을 준다."""
        raise NotImplementedError

    def child_env(self):
        """콘솔 밖 프로세스가 이 구동기를 싣게 하는 환경변수."""
        raise NotImplementedError

    @pytest.fixture(autouse=True)
    def _quiet(self, monkeypatch):
        monkeypatch.setattr(permask, "_notify_ask", lambda conn, rid, key: (True, ""))

    # -------------------------------------------- 도움

    def start(self, d, text="안녕", status="idle", **kw):
        kw = {"cwd": "/tmp", "model": None, "once": False, "display": "", "effort": None, "skip_perms": False,
              "perm_mode": None, **kw}
        got = d.start(text, "i1x1", **kw)
        assert got.rc == 0, got.out
        return got, self.at(d, got.id8, status)

    @staticmethod
    def at(d, id8, status):
        return until(lambda: (r := d.session_row(id8)) and r["status"] == status and r, why=f"{id8} → {status}")

    @staticmethod
    def turns(d, sid):
        return transcript.turns(transcript.tail_rows(d.rows(sid)))

    @staticmethod
    def open_asks(sid):
        conn = tracker.connect()
        try:
            return [r["id"] for r in permask.open_rows(conn) if r["session_id"] == sid]
        finally:
            conn.close()

    @staticmethod
    def ask_state(rid):
        conn = tracker.connect()
        try:
            return permask.get(conn, rid)["state"]
        finally:
            conn.close()

    # -------------------------------------------- 성질

    def test_round_trip(self, d):
        got, row = self.start(d)
        sid = row["sid"]
        assert got.id8 == sid[:8] == row["bg"] and row["kind"] == "bg" and os.path.isabs(row["sock"]) and os.path.exists(row["sock"])
        assert row["name"] == got.label and row["cwd"] == "/tmp" and row["state"] == "working"
        assert sessguard.proc_start(row["pid"]) == row["proc_start"] and row["pid"] != os.getpid()
        assert claude_run.RESUME_SID_RE.match(sid) and driver.live_rows() == [row]
        d.send(row["sock"], "둘째", timeout=3)
        until(lambda: len(self.turns(d, sid)) == 2)
        self.at(d, got.id8, "idle")
        rows = transcript.tail_rows(d.rows(sid))
        assert rows[-1]["subtype"] == "turn_duration" and all(r["type"] and r["uuid"] and r["timestamp"].endswith("Z") for r in rows)
        got_rows = [r for r in rows if (r.get("origin") or {}).get("kind") in RECEIVED]
        assert [r["message"]["content"] for r in got_rows] == ["안녕", "둘째"] and len({r["promptId"] for r in got_rows}) == 2
        assert got_rows[0]["origin"]["kind"] == "human"      # 띄운 글은 사람 글이다
        assert all(t["last_say"] for t in self.turns(d, sid)) and d.row_names() == {sid}
        for x in (sid, got.id8, row["sock"]):
            assert driver.owner(x) == d
        assert not d.owns(driver.new_sid()) and not d.owns("../../etc") and not d.owns("/x/%s.sock" % got.id8) and not d.owns("")
        assert d.stop(got.id8)[0] is True
        assert d.live() == [] and not os.path.exists(row["sock"])
        until(lambda: sessguard.proc_start(row["pid"]) is None)       # 끝난 뒤에도 거둬지기까지 잠깐 좀비로 남는다
        ended, = driver.live_rows(ended=True)
        assert (ended["sid"], ended["pid"]) == (sid, 0) and ended["state"] in ("done", "stopped")
        assert ended["status_at"] >= row["status_at"]
        assert d.owns(sid) and d.owns(got.id8) and d.owns(row["sock"])
        with pytest.raises(driver.DriverError, match="끝났다"):
            d.send(row["sock"], "셋째", timeout=1)
        assert ended["resumable"] is True
        back = d.resume(sid, "다시", "/tmp")
        assert (back.ok, back.id8, back.stray) == (True, got.id8, "")
        assert [r["sid"] for r in driver.live_rows()] == [sid]
        self.at(d, got.id8, "idle")
        assert len(self.turns(d, sid)) == 3

    def test_short_answers_or_says_why(self, d):
        """던지지 않는다. 답과 까닭 가운데 하나만 차고, `stop` 이 있으면 까닭도 있다."""
        got = d.short("짧게 답한다", "안녕", what="contract", model=d.models().default, effort=None, timeout=5)
        assert isinstance(got, driver.Short) and all(isinstance(x, str) for x in got[:3])
        assert bool(got.body) != bool(got.error) and (got.error or not got.stop)
        assert got.cost_usd is None or got.cost_usd >= 0
        assert got.ms is None or type(got.ms) is int

    def test_row_columns(self, d, tmp_path, monkeypatch):
        """행의 칸은 Claude 등록부 행과 같고 `state`·`resumable` 과 이어받은 것 두 칸이 더 있다. `agent_row` 는 CLI 의 꼴이 된다."""
        reg = tmp_path / "claude-sessions"
        reg.mkdir()
        (reg / "1.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": driver.new_sid()}))
        monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(reg))
        got, row = self.start(d)
        assert set(driver.MORE_CELLS) == {"state", "resumable", "heir_of", "heir_head"} <= set(row) and row["resumable"] and (row["heir_of"], row["heir_head"]) == ("", "")
        assert all(set(row) - set(driver.MORE_CELLS) == set(r) for r in sessguard.registry_rows())
        assert set(driver.get("claude").live()[0]) == set(row) - {"resumable", "heir_of", "heir_head"}
        cli = claude_run.parse_agents(json.dumps([{
            "id": got.id8, "sessionId": row["sid"], "name": row["name"], "kind": "background", "cwd": "/tmp", "state": "working",
            "status": "idle", "pid": row["pid"], "startedAt": row["started_at"]}]))[0]
        assert driver.agent_row(row) == cli and claude_run.finished([cli]) == []
        d.stop(got.id8)
        done = driver.agent_row(driver.live_rows(ended=True)[0])
        assert done["pid"] == "" and done["kind"] == cli["kind"]

    def test_permission(self, d):
        _got, row = self.start(d, self.ASK, "waiting")
        sid = row["sid"]
        assert row["state"] == "blocked" and row["waiting_for"].startswith("permission")
        rid, = self.open_asks(sid)
        assert not self.turns(d, sid)[-1]["end"]        # 답을 기다리는 턴은 열려 있다
        assert d.answer(sid, rid, "allow", "", None) is True
        self.at(d, sid[:8], "idle")
        assert self.turns(d, sid)[-1]["end"]
        d.send(row["sock"], self.ASK, timeout=3)
        self.at(d, sid[:8], "waiting")
        last = max(self.open_asks(sid))
        assert last != rid
        d.stop(sid[:8])
        assert self.ask_state(last) == "expired"        # 끝낸 세션의 요청은 닫힌다

    def test_finished_turns_are_closed(self, d):
        _got, row = self.start(d)

        def closed():
            return [t["end"] is not None and not t["superseded"] for t in self.turns(d, row["sid"])]
        assert closed() == [True]
        d.send(row["sock"], self.BUSY, timeout=3)
        self.at(d, row["bg"], "busy")
        until(lambda: closed() == [True, False])

    def test_interrupt_keeps_the_session(self, d):
        got, row = self.start(d, self.ASK, "waiting")
        sid, id8 = row["sid"], got.id8
        rid, = self.open_asks(sid)
        assert driver.get("api").interrupt(id8)[0] is True
        after, = d.live()
        assert (after["status"], after["state"], after["pid"]) == ("idle", "working", row["pid"])
        assert after["status_at"] >= row["status_at"] and self.ask_state(rid) == "expired"
        turn, = self.turns(d, sid)
        assert turn["end"]["why"] == "interrupt" and not turn["superseded"]
        size = os.path.getsize(d.rows(sid))
        assert d.interrupt(id8)[0] is True and os.path.getsize(d.rows(sid)) == size       # 도는 턴이 없어도 참이다
        d.send(row["sock"], self.BUSY, timeout=3)
        self.at(d, id8, "busy")
        assert d.interrupt(id8)[0] is True and self.turns(d, sid)[-1]["end"]["why"] == "interrupt"
        d.send(row["sock"], "이어서", timeout=3)
        until(lambda: len(self.turns(d, sid)) == 3 and self.turns(d, sid)[-1]["end"])
        d.stop(id8)
        assert d.interrupt(id8)[0] is False and d.interrupt("0" * 8)[0] is False

    def test_killed_from_outside(self, d):
        got, row = self.start(d, self.ASK, "waiting")
        os.kill(row["pid"], signal.SIGKILL)
        until(lambda: d.live() == [])
        assert not os.path.exists(row["sock"]) and d.session_row(got.id8)["state"] == "working"       # 끊김
        assert d.resume(row["sid"], "이어서", "/tmp").ok
        back = self.at(d, got.id8, "idle")
        assert back["state"] == "working" and os.path.exists(back["sock"]) and self.open_asks(row["sid"]) == []

    def test_start_failure_is_told(self, d, no_boot):
        got = d.start("안녕", "i1x1")
        assert got.rc != 0 and no_boot in got.out and got.id8 == "" and d.live(ended=True) == []

    def test_other_processes_share_the_session(self, d):
        """콘솔 밖에서 실은 구동기가 같은 세션을 본다. 함께 넣은 글이 하나도 안 사라지고, 거기서 끄면 끝난 것이다."""
        got, row = self.start(d)
        env = {**os.environ, "PYTHONPATH": ROOT, **self.child_env()}

        def run(code, *args):
            return subprocess.Popen([sys.executable, "-c", code, *args], env=env, cwd=ROOT, text=True,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        ps = [run(SENDER, "0"), run(SENDER, "5")]
        said = [p.stdout.readline().strip() for p in ps]
        outs = [p.communicate("\n", timeout=60) for p in ps]
        assert said == ["ready"] * 2 and [p.returncode for p in ps] == [0, 0], outs

        def texts():
            return [r["message"]["content"] for r in transcript.tail_rows(d.rows(row["sid"]))
                    if (r.get("origin") or {}).get("kind") in RECEIVED]
        until(lambda: len(texts()) == 11)
        assert sorted(texts()) == sorted(["안녕"] + [f"글 {i}" for i in range(10)])
        out = run("import sys, driver; print(driver.owner(sys.argv[1]).stop(sys.argv[1])[0])", got.id8).communicate(timeout=60)
        assert out[0].strip() == "True", out
        assert d.live() == []
        until(lambda: sessguard.proc_start(row["pid"]) is None)
