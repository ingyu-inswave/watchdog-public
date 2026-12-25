"""「여기서 묻기」 돌리기와 주소 다섯(`herask_run`, 이슈 #20628) — 배경에서 도는 부름 하나를 여럿이 구독하고, 떠나도 끝까지 받아 저장하며,
끊으면 프로세스가 남지 않는다.

`claude` 는 `fake_claude_here.py` 가 대신한다. 순서는 시간이 아니라 조건(기록 파일, 문 파일, 저장된 행)으로 맞춘다."""
import datetime as dt
import itertools
import json
import os
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import auth  # noqa: E402
import claude_run  # noqa: E402
import console  # noqa: E402
import defaults  # noqa: E402
import docs_page  # noqa: E402
import helpers  # noqa: E402
import herask  # noqa: E402
import herask_db  # noqa: E402
import herask_run as hr  # noqa: E402
import tracker  # noqa: E402
import usagecalc  # noqa: E402
import usageprice  # noqa: E402
import usagescan  # noqa: E402
import wdhome  # noqa: E402
from helpers import LiveConsole  # noqa: E402

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_claude_here.py")
URL = "/docs/console/r.md"
TEXT = "# 실행기\n\n새 관제소는 OpenCode 로 돈다.\n\n## 3. 순서\n\n먼저 떠야 한다.\n"
M, H = "OpenCode: 터미널에서 돌아가는 오픈소스 AI 코딩 에이전트 도구.", "새 관제소를 실제로 구동하는 실행기 역할을 맡는다."
WAIT = 20
RID, RID2 = "r" + "a1" * 12, "r" + "b2" * 12


def _until(fn, what):
    end = time.monotonic() + WAIT
    while not (got := fn()):
        assert time.monotonic() < end, f"기다리던 일이 안 일어났다: {what}"
        time.sleep(0.01)
    return got


class Fake:
    def __init__(self, tmp_path, monkeypatch):
        self.mp, self.log, self.go = monkeypatch, tmp_path / "calls.jsonl", tmp_path / "go"
        self.doc = tmp_path / "docs" / "r.md"

    def mode(self, name, **env):
        self.mp.setenv("HERE_FAKE", name)
        for k, v in env.items():
            self.mp.setenv("HERE_FAKE_" + k, str(v))

    def gate(self):
        """글을 절반 흘리고 `open_gate` 를 기다리게 한다."""
        self.mp.setenv("HERE_FAKE_GO", str(self.go))

    def open_gate(self):
        self.go.touch()

    def calls(self):
        return [json.loads(x) for x in self.log.read_text().splitlines(True) if x.endswith("\n")] if self.log.exists() else []

    def wait_calls(self, n):
        return _until(lambda: len(self.calls()) >= n and self.calls(), f"부름 {n}번")


@pytest.fixture
def fake(tmp_path, monkeypatch):
    f = Fake(tmp_path, monkeypatch)
    f.doc.parent.mkdir()
    f.doc.write_text(TEXT)
    monkeypatch.setattr(docs_page, "CONSOLE_DIR", str(f.doc.parent))
    monkeypatch.setattr(docs_page, "src_repo_docs", lambda: None)
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    monkeypatch.setenv("HERE_FAKE_PROJECTS", str(tmp_path / "projects"))
    monkeypatch.setenv("HERE_FAKE_LOG", str(f.log))
    monkeypatch.setattr(claude_run, "CLAUDE_BIN", FAKE)
    monkeypatch.setattr(claude_run, "SSH", claude_run.local_prefix(systemd=False))
    monkeypatch.setattr(hr, "GRACE_S", 0.3)
    f.mode("ok")
    yield f
    for run in list(hr._RUNS.values()):
        run.stop("stopped")
    _until(lambda: not hr._RUNS, "남은 부름이 끝남")


@pytest.fixture
def conn(fake):
    c = tracker.connect()
    yield c
    c.close()


def _body(quote="OpenCode", **kw):
    return {"url": URL, "quote": quote, "before": "새 관제소는 ", "after": " 로 돈다.", "q": "", "root": None, "web": "",
            "again": False, **kw}


def _rows(it):
    return [json.loads(x) for x in it]


def _ask(quote="OpenCode", **kw):
    return _rows(hr.ask(_body(quote, **kw)))


def _more(root, q="왜 그런가", **kw):
    return _ask(root=root, q=q, **kw)


def _text(rows, k):
    return "".join(r["s"] for r in rows if r["t"] == "text" and r["k"] == k)


class Reading:
    """흐름을 다른 스레드에서 읽는다 — 시험은 받은 줄을 조건으로 기다린다."""

    def __init__(self, it):
        self.rows, self.it = [], it
        self.th = threading.Thread(target=self._go, daemon=True)
        self.th.start()

    def _go(self):
        for x in self.it:
            self.rows.append(json.loads(x))

    def has(self, t):
        return _until(lambda: next((r for r in list(self.rows) if r["t"] == t), None), f"{t} 줄")

    def end(self):
        self.th.join(WAIT)
        assert not self.th.is_alive()
        return self.rows


def _alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return False


def _gone(pid):
    """끊은 부름의 프로세스가 사라지기를 기다린다. `_drive` 는 무리 전체에 SIGKILL 을 보내고 제 자식(껍데기)만 거둔다. 그 아래
    프로세스는 신호를 받고도 CPU 를 얻어야 사라지므로, 끝 줄이 온 순간에 한 번만 보면 바쁜 기계에서 진다."""
    _until(lambda: not _alive(pid), "끊은 프로세스가 죽음")


# ── 흐름 ────────────────────────────────────────────────────────────

def test_흐름의_줄_차례(fake, conn):
    rows = _ask()
    kinds = [r["t"] for r in rows]
    assert kinds[0] == "begin" and kinds[-1] == "end" and set(kinds[1:-1]) == {"text"}
    begin, end = rows[0], rows[-1]
    assert begin["id"] == begin["root"]
    assert begin["turn"] == {"id": begin["id"], "kind": "ask", "q": herask.Q_WORD, "m": "", "h": "", "x": "", "w": "", "none": False,
                             "state": "run", "src": [], "at": begin["turn"]["at"], "why": ""}
    read = begin["read"]
    assert set(read) == {"face", "name", "here", "part", "items", "missing"}
    assert (read["face"], read["name"], read["here"], read["part"], read["missing"]) == ("docs", "문서 전체", "이 글", False, False)
    assert read["items"][-2:] == [["간 곳", "답만 하는 sonnet 한 번. 일하는 세션에는 아무것도 안 갔다"],
                                  ["남는 것", "이 문답은 지난 물음에 30일 남는다"]]
    assert (_text(rows, "m"), _text(rows, "h")) == (M, H)
    assert (end["state"], end["src"]) == ("done", []) and dt.datetime.fromisoformat(end["at"])
    row = herask_db.get(conn, begin["id"])
    assert (row["state"], row["m"], row["h"], row["ended"], row["cost_usd"]) == ("done", M, H, end["at"], 0.02)
    assert (row["key"], row["label"], row["quote"], row["model"]) == ("docs:r.md", "r.md", "OpenCode", "sonnet")
    call, = fake.calls()
    assert TEXT.strip() in call["stdin"] and "[고른 말]\nOpenCode" in call["stdin"]
    assert call["argv"][call["argv"].index("--session-id") + 1] == row["sid"]


def test_모름과_표식_없는_답(fake):
    fake.mode("none")
    rows = _ask()
    assert [r["t"] for r in rows][:2] == ["begin", "none"] and rows[-1]["state"] == "done"
    fake.mode("plain")
    assert _text(_ask(again=True), "x")


def test_글_둘레만_보낸다(fake, conn):
    fake.doc.write_text("앞줄이다\n" * 5000 + TEXT + "뒷줄이다\n" * 5000)
    defaults.put(conn, "here.scope", "near")
    assert _ask()[0]["read"]["part"] is True
    assert len(fake.calls()[0]["stdin"]) < 3 * herask.NEAR
    defaults.put(conn, "here.scope", "all")
    assert _ask(again=True)[0]["read"]["part"] is False
    assert len(fake.calls()[1]["stdin"]) > 40000


def test_받아_둔_답은_안_부른다(fake, conn):
    first = _ask()[0]["root"]
    row, = _ask(" OpenCode ")
    assert row["t"] == "thread" and row["root"] == first and len(fake.calls()) == 1
    assert (row["quote"], row["from"], row["old"]) == ("OpenCode", "", False)
    turn, = row["turns"]
    assert (turn["m"], turn["h"], turn["state"], turn["id"]) == (M, H, "done", first)
    assert set(row["read"]) == {"face", "name", "here", "part", "items", "missing"}
    fake.doc.write_text(TEXT + "\n더 썼다.\n")
    assert _ask()[0]["old"] is True and _ask()[0]["read"]["missing"] is False
    fake.doc.write_text("다 지웠다\n")
    assert _ask()[0]["read"]["missing"] is True
    assert len(fake.calls()) == 1


def test_답의_머리가_물은_글의_저장소를_준다(fake, monkeypatch):
    """새로 부른 답(`begin`)과 다시 연 답(`thread`) 모두 — 다른 화면에서 열어도 물은 글의 것이다(이슈 #20636)."""
    monkeypatch.setattr(docs_page, "src_repo_docs", lambda: ("edge", "docs"))
    head = _ask()[0]
    assert (head["t"], head["repo"]) == ("begin", "edge")
    row, = _rows(hr.follow(str(head["root"]), "/issues/1/talk"))
    assert (row["t"], row["repo"]) == ("thread", "edge") and row["from"]
    monkeypatch.setattr(docs_page, "src_repo_docs", lambda: None)
    assert _ask(again=True)[0]["repo"] == ""


def test_다른_물음을_적었으면_받아_둔_답을_안_낸다(fake):
    first = _ask()[0]["root"]
    assert _ask(q="누가 만들었나")[0]["t"] == "begin"
    assert _ask(q=herask.Q_WORD)[0]["root"] == first
    assert len(fake.calls()) == 2


def test_again_이면_부른다(fake):
    first = _ask()[0]["root"]
    rows = _ask(again=True)
    assert rows[0]["t"] == "begin" and rows[0]["root"] == rows[0]["id"] != first
    assert len(fake.calls()) == 2


def test_같은_물음을_도는_중에_또_물으면_그_흐름에_붙는다(fake):
    fake.gate()
    one = Reading(hr.ask(_body()))
    one.has("text")
    two = Reading(hr.ask(_body()))
    two.has("text")
    fake.open_gate()
    a, b = one.end(), two.end()
    assert [r["t"] for r in b][:2] == ["thread", "text"] and "begin" not in [r["t"] for r in b]
    assert b[0]["turns"][0]["state"] == "run" and b[0]["turns"][0]["m"] == ""
    assert a[1:] == b[1:] and len(fake.calls()) == 1


def test_떠나도_끝까지_저장한다(fake, conn):
    fake.gate()
    it = hr.ask(_body())
    id = json.loads(next(it))["id"]
    fake.wait_calls(1)
    it.close()
    fake.open_gate()
    assert _until(lambda: herask_db.get(conn, id)["state"] != "run" and herask_db.get(conn, id), "저장")["h"] == H


def test_한_번도_안_읽은_흐름도_저장된다(fake, conn):
    hr.ask(_body())
    row = _until(lambda: (r := conn.execute("SELECT * FROM here_ask").fetchone()) and r["state"] == "done" and r, "저장")
    assert row["m"] == M
    _until(lambda: not hr._RUNS, "표에서 빠짐")


def test_도는_중에_다시_붙으면_처음부터_이어_받는다(fake):
    fake.gate()
    one = Reading(hr.ask(_body()))
    one.has("text")
    id = one.rows[0]["id"]
    two = Reading(hr.follow(id))
    head, _ = two.has("thread"), two.has("text")
    assert head["turns"][0]["id"] == id and head["turns"][0]["state"] == "run"
    fake.open_gate()
    rows = two.end()
    assert (_text(rows, "m"), _text(rows, "h"), rows[-1]["state"]) == (M, H, "done")
    one.end()
    again, = _rows(hr.follow(id))
    assert again["turns"][0]["state"] == "done" and again["turns"][0]["h"] == H


def test_다시_열기는_읽는_글이_다르면_이름을_댄다(fake):
    root = _ask()[0]["root"]
    (fake.doc.parent / "b.md").write_text("다른 글\n")
    assert _rows(hr.follow(root, URL))[0]["from"] == ""
    assert _rows(hr.follow(root, "/docs/console/b.md"))[0]["from"] == "r.md"
    assert _rows(hr.follow(root))[0]["from"] == "r.md"
    gone, = _rows(hr.follow(99999))
    assert (gone["t"], gone["why"]) == ("fail", "gone")


# ── 끊기 ────────────────────────────────────────────────────────────

def test_그만두기(fake, conn):
    fake.gate()
    r = Reading(hr.ask(_body()))
    r.has("text")
    id = r.rows[0]["id"]
    pid = fake.calls()[0]["pid"]
    assert hr.stop(id) is True
    end = r.end()[-1]
    assert (end["t"], end["state"]) == ("end", "stopped")
    row = herask_db.get(conn, id)
    assert row["state"] == "stopped" and row["m"] and M.startswith(row["m"])
    _gone(pid)
    assert hr.stop(id) is False


def test_시한을_넘기면_프로세스가_없다(fake, conn, monkeypatch):
    fake.mode("hang")
    r = Reading(hr.ask(_body()))
    pid = fake.wait_calls(1)[0]["pid"]
    run, = hr._RUNS.values()
    assert herask.ASK_S - 5 < run.deadline - time.monotonic() <= herask.ASK_S
    run.deadline = time.monotonic()
    end = r.end()[-1]
    assert (end["t"], end["why"], end["until"]) == ("fail", "timeout", "") and "45초" in end["text"]
    _gone(pid)
    row = herask_db.get(conn, r.rows[0]["id"])
    assert (row["state"], row["why"]) == ("fail", "timeout")


def test_시한을_넘겨도_받은_글은_남는다(fake, conn):
    fake.gate()
    r = Reading(hr.ask(_body()))
    r.has("text")
    next(iter(hr._RUNS.values())).deadline = time.monotonic()
    assert r.end()[-1]["state"] == "cut"
    assert herask_db.get(conn, r.rows[0]["id"])["m"]


def test_ssh_너머의_프로세스도_남지_않는다(fake, tmp_path, monkeypatch):
    """ssh 를 죽이는 것만으로는 원격 명령이 안 죽는다 — 입력이 닫히면 원격 껍데기가 제 무리를 끊는다."""
    ssh = tmp_path / "ssh.py"
    ssh.write_text("import os, subprocess, sys, threading\n"
                   "p = subprocess.Popen(['bash', '-c', ' '.join(sys.argv[1:])], stdin=-1, stdout=-1, start_new_session=True)\n"
                   "def up():\n"
                   "    while b := os.read(0, 65536):\n"
                   "        p.stdin.write(b); p.stdin.flush()\n"
                   "    p.stdin.close()\n"
                   "threading.Thread(target=up, daemon=True).start()\n"
                   "while b := os.read(p.stdout.fileno(), 65536):\n"
                   "    os.write(1, b)\n"
                   "sys.exit(p.wait())\n")
    monkeypatch.setattr(claude_run, "SSH", [sys.executable, str(ssh)])
    assert _text(_ask(), "m") == M
    fake.mode("hang")
    r = Reading(hr.ask(_body(again=True)))
    pid = fake.wait_calls(2)[1]["pid"]
    assert _alive(pid)
    hr.stop(r.has("begin")["id"])
    assert r.end()[-1]["state"] == "stopped"
    _gone(pid)


def test_셋째를_물으면_첫째를_끊는다(fake, conn):
    fake.gate()
    runs = [Reading(hr.ask(_body(q))) for q in ("OpenCode", "새 관제소")]
    for r in runs:
        r.has("text")
    third = Reading(hr.ask(_body("순서")))
    assert runs[0].end()[-1]["state"] == "cut"
    third.has("text")
    fake.open_gate()
    assert runs[1].end()[-1]["state"] == third.end()[-1]["state"] == "done"
    assert herask_db.get(conn, runs[0].rows[0]["id"])["m"]


HALF = "앞\ud83d"             # 그림 글자를 반으로 자른 글


def test_반쪽_글자가_와도_묻는다(fake, conn):
    fake.doc.write_text("앞\U0001f600 OpenCode 로 돈다 \U0001f600 끝\n")
    rows = _rows(hr.ask(_body("OpenCode 로 돈다 \ud83d", before=HALF, after="\ude00 끝")))
    assert rows[-1]["state"] == "done" and rows[0]["read"]["missing"] is False
    assert herask_db.get(conn, rows[0]["id"])["quote"] == "OpenCode 로 돈다"
    root = rows[0]["root"]
    assert _more(root, "왜 " + HALF)[-1]["state"] == "done" and _ask(root=root, web=HALF)[-1]["state"] == "done"
    bad, = _ask(quote="", q="\ud83d")
    assert (bad["t"], bad["text"]) == ("fail", "물을 말이 없다")


# ── 값 ──────────────────────────────────────────────────────────────

SCRIPT = """#!/usr/bin/env python3
import json, os, sys, time
at = os.path.dirname(os.path.abspath(__file__))
sys.stdin.read()
n = len(os.listdir(at + "/done"))
turn = json.load(open(at + "/turns.json"))[n]
open(f"{at}/done/{n}", "w").close()
for row in turn["rows"]:
    print(json.dumps(row), flush=True)
if turn.get("hang"):
    time.sleep(600)
"""


def _start(model="claude-sonnet-5-6", **usage):
    return {"type": "stream_event", "event": {"type": "message_start", "message": {"id": "msg", "model": model, "usage": usage}}}


def _say(text):
    return {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}}


def _result(cost):
    return {"type": "result", "is_error": False, "result": "", "total_cost_usd": cost}


@pytest.fixture
def script(fake, tmp_path, monkeypatch):
    """부름마다 정한 줄을 내는 `claude` — 값과 이상한 답을 글자로 정할 때 쓴다. 세션 기록은 늘 있는 것으로 둔다."""
    at = tmp_path / "script"
    (at / "done").mkdir(parents=True)
    (at / "claude").write_text(SCRIPT)
    (at / "claude").chmod(0o755)
    monkeypatch.setattr(claude_run, "CLAUDE_BIN", str(at / "claude"))
    real = os.path.isfile
    monkeypatch.setattr(os.path, "isfile", lambda p: str(p).startswith(herask_db.transcript_dir()) or real(p))
    return lambda *turns: (at / "turns.json").write_text(json.dumps(turns))


def test_끊긴_부름도_하루_몫에_든다(script, conn):
    use = {"input_tokens": 2, "cache_creation_input_tokens": 100_000, "cache_read_input_tokens": 0,
           "cache_creation": {"ephemeral_1h_input_tokens": 100_000}, "output_tokens": 2}
    again = {"input_tokens": 2, "cache_read_input_tokens": 100_000, "output_tokens": 2}
    script({"rows": [_start(**use), _say("[뜻] 풀이"), _result(0.41)]},
           {"rows": [_start(**again), _say("[여기서] 반")], "hang": True},
           {"rows": [_start(**again), _say("[여기서] 끝"), _result(0.43)]},
           {"rows": [_start(**again), _say("[여기서] 끝"), _result(0.012)]})
    root = _ask()[0]["root"]
    r = Reading(hr.ask(_body(root=root, q="왜")))
    r.has("text")
    id = r.rows[0]["id"]
    _until(lambda: herask_db.get(conn, id)["est_usd"], "도는 중에도 어림값 저장")          # 콘솔이 죽어도 몫에 든다
    hr.stop(id)
    r.end()
    first, cut = herask_db.thread(conn, root)
    assert (first["cost_usd"], first["est_usd"], cut["cost_usd"]) == (0.41, 0, 0)
    assert cut["est_usd"] == pytest.approx((2 * 2 + 100_000 * 0.10 + 2 * 10) / 1e6)
    # 이어 부르면 누적값에서 CLI 가 알린 값만 뺀다. 어림값을 빼면 이번 몫이 준다
    _more(root)
    assert herask_db.thread(conn, root)[2]["cost_usd"] == pytest.approx(0.02)
    assert herask_db.today(conn, dt.datetime.now())[1] == pytest.approx(0.43 + cut["est_usd"])
    # 누적값이 앞의 합보다 작으면 CLI 가 처음부터 다시 센 것이다
    _more(root)
    assert herask_db.thread(conn, root)[3]["cost_usd"] == pytest.approx(0.012)


def test_어림을_못_해도_답은_온다(script, conn, monkeypatch):
    monkeypatch.setattr(usageprice, "parts", lambda *a, **kw: 1 / 0)
    script({"rows": [_start(input_tokens=5), _say("[뜻] 다 왔다"), _result(0.01)]}, {"rows": [_start(input_tokens=5), _say("[뜻] 반")]})
    assert _ask()[-1]["state"] == "done" and _ask(again=True)[-1]["state"] == "cut"
    assert [r["state"] for r in (herask_db.get(conn, 1), herask_db.get(conn, 2))] == ["done", "cut"]


def test_모르는_모델의_끊긴_값은_0이다(script, conn):
    script({"rows": [_start("claude-new-9", input_tokens=5), _say("[뜻] 반")]})
    assert _ask()[-1]["state"] == "cut" and herask_db.get(conn, 1)["est_usd"] == 0


def test_답에_반쪽_글자가_와도_저장된다(script, conn):
    script({"rows": [_say("[뜻] 앞\ud83d"), _say("뒤"), _result(0.01)]},
           {"rows": [{"type": "result", "is_error": True, "result": "오류\ud83d", "total_cost_usd": 0}]})
    rows = _ask()
    assert _text(rows, "m") == "앞뒤" and herask_db.get(conn, rows[0]["id"])["m"] == "앞뒤"
    assert _ask(again=True)[-1]["text"].endswith("오류")


# ── 이어 묻기 ───────────────────────────────────────────────────────

def test_같은_묶음에_겹쳐_묻지_못한다(fake):
    root = _ask()[0]["root"]
    fake.gate()
    r = Reading(hr.ask(_body(root=root, q="첫째")))
    r.has("text")
    for kw in ({"q": "둘째"}, {"web": "OpenCode"}):
        bad, = _ask(root=root, **kw)
        assert (bad["t"], bad["why"], bad["text"]) == ("fail", "error", "앞 답이 끝나면 묻는다")
    fake.open_gate()
    r.end()
    assert len(fake.calls()) == 2


def test_이어_묻기는_세_번(fake, conn):
    root = _ask()[0]["root"]
    sid = herask_db.get(conn, root)["sid"]
    for i in range(3):
        rows = _more(root, f"물음 {i}")
        assert rows[0]["root"] == root and _text(rows, "h") and rows[0]["read"]["name"] == "문서 전체"
    bad, = _more(root)
    assert (bad["t"], bad["why"]) == ("fail", "error") and "세 번" in bad["text"]
    calls = fake.calls()
    assert len(calls) == 4
    for i, c in enumerate(calls[1:]):
        assert c["argv"][c["argv"].index("--resume") + 1] == sid and "--session-id" not in c["argv"]
        assert f"물음 {i}" in c["stdin"] and "먼저 떠야" not in c["stdin"]
    assert [round(r["cost_usd"], 4) for r in herask_db.thread(conn, root)] == [0.02] * 4       # 누적값에서 앞의 합을 뺐다


def _flag(call, name):
    return call["argv"][call["argv"].index(name) + 1]


def test_이어_묻기는_모델은_첫_물음의_것이고_effort_와_시한은_지금_설정이다(fake, conn):
    defaults.put(conn, "here.model", "opus")
    defaults.put(conn, "here.effort", "max")
    rows = _ask()
    root = rows[0]["root"]
    assert rows[0]["wait"] == 145_000
    first = fake.calls()[0]
    assert (_flag(first, "--model"), _flag(first, "--effort"), _flag(first, "--max-budget-usd")) == ("opus", "max", "2")
    defaults.put(conn, "here.model", "sonnet")
    defaults.put(conn, "here.effort", "low")
    fake.gate()
    reading = Reading(hr.ask(_body(root=root, q="왜 그런가")))
    fake.wait_calls(2)
    run, = hr._RUNS.values()
    assert run.limit == herask.ASK_S
    again = _rows(itertools.islice(hr.follow(str(root)), 1))[0]          # 도는 물음을 다시 여는 응답
    assert again["t"] == "thread" and again["wait"] == 70_000
    fake.open_gate()
    _until(lambda: not hr._RUNS, "이어 묻기가 끝남")
    reading.th.join(WAIT)
    assert reading.rows[0]["wait"] == 70_000
    call = fake.calls()[1]
    assert (_flag(call, "--model"), _flag(call, "--effort"), _flag(call, "--max-budget-usd")) == ("opus", "low", "2")


def test_설정을_못_읽어도_공장값으로_묻는다(fake, monkeypatch):
    real = defaults.get

    def get(conn, key, user=None):
        if key in ("here.model", "here.effort"):
            raise sqlite3.OperationalError("database is locked")
        return real(conn, key, user)
    monkeypatch.setattr(defaults, "get", get)
    assert _ask()[-1]["state"] == "done"
    call, = fake.calls()
    assert (_flag(call, "--model"), _flag(call, "--effort"), _flag(call, "--max-budget-usd")) == ("sonnet", "low", "1")


def test_기록이_없으면_앞_문답을_싣는다(fake, conn):
    fake.doc.write_text("OpenCode 는 옛 이름이다.\n" + "가운데 줄\n" * 3 + TEXT)
    root = _ask()[0]["root"]
    old = herask_db.get(conn, root)["sid"]
    assert _ask(root=root, web="OpenCode")[-1]["state"] == "done"
    os.remove(os.path.join(herask_db.transcript_dir(), old + ".jsonl"))
    rows = _more(root, "그래서 누가 띄우나")
    assert rows[-1]["state"] == "done"
    call = fake.calls()[2]
    assert "--resume" not in call["argv"] and old not in call["argv"]
    assert "먼저 떠야 한다" in call["stdin"] and M in call["stdin"] and H in call["stdin"] and "그래서 누가 띄우나" in call["stdin"]
    assert "오픈소스 코딩 도구다" not in call["stdin"]          # 웹에서 찾은 것은 이어 묻기에 안 싣는다
    _more(root, "하나 더")                                    # 그 뒤로는 새 세션을 잇는다
    assert fake.calls()[3]["argv"][-1] == herask_db.get(conn, rows[0]["id"])["sid"]


def test_이어_부르기를_거절당하면_원문을_다시_싣는다(fake, conn, tmp_path, monkeypatch):
    """기록 파일은 있는데 CLI 가 못 잇는 때 — 여기서 못 돌아가면 그 묶음은 영영 못 이어 묻는다."""
    defaults.put(conn, "here.effort", "high")                  # 다시 부를 때도 같은 effort 로 부른다
    root = _ask()[0]["root"]
    old = herask_db.get(conn, root)["sid"]
    monkeypatch.setenv("HERE_FAKE_PROJECTS", str(tmp_path / "elsewhere"))
    rows = _more(root, "그래서 누가 띄우나")
    assert [r["t"] for r in rows].count("begin") == 1 and rows[-1]["state"] == "done" and _text(rows, "m") == M
    _first, refused, sent = fake.calls()
    assert refused["argv"][-2:] == ["--resume", old] and sent["argv"][-2] == "--session-id"
    assert _flag(refused, "--effort") == _flag(sent, "--effort") == "high"
    assert "먼저 떠야 한다" in sent["stdin"] and H in sent["stdin"] and "그래서 누가 띄우나" in sent["stdin"]
    row = herask_db.get(conn, rows[0]["id"])
    assert row["sid"] == sent["argv"][-1] != old and row["state"] == "done" and row["src_hash"]
    fake.mode("fail")
    assert _more(root)[-1]["why"] == "error"
    assert len(fake.calls()) == 5                              # 거절 뒤 한 번만 다시 부른다


def test_한도나_그만두기는_다시_싣지_않는다(fake):
    root = _ask()[0]["root"]
    fake.mode("limit")
    assert _more(root)[-1]["why"] == "limit" and len(fake.calls()) == 2
    fake.mode("hang")
    r = Reading(hr.ask(_body(root=root, q="왜")))
    fake.wait_calls(3)
    hr.stop(r.has("begin")["id"])
    assert r.end()[-1]["state"] == "stopped" and len(fake.calls()) == 3


def test_이어_물을_묶음이_없다(fake):
    bad, = _more(777)
    assert (bad["t"], bad["why"]) == ("fail", "gone") and not fake.calls()


# ── 보낸 표 — `begin` 을 못 받은 화면이 같은 물음을 두 번 내지 않는다 ──

def _dead(conn, like, **kw):
    """콘솔이 다시 떠 죽은 부름의 행 — `like` 와 같은 글에서 물은 것이다."""
    row = herask_db.get(conn, like)
    cols = {k: row[k] for k in ("kind", "face", "key", "url", "label", "quote", "q", "model", "src_hash", "part", "read")}
    return herask_db.add(conn, **{**cols, "root": None, "sid": "gone", **kw})


def test_같은_표로_또_보내면_앞_부름에_붙는다(fake):
    fake.gate()
    r = Reading(hr.ask(_body(again=True, rid=RID)))
    r.has("begin")
    r2 = Reading(hr.ask(_body(again=True, rid=RID)))
    assert r2.has("thread")["turns"][-1]["state"] == "run"
    fake.open_gate()
    assert r.end()[-1]["state"] == r2.end()[-1]["state"] == "done"
    root = r.rows[0]["root"]
    for kw in ({"q": "왜 그런가"}, {"web": "OpenCode"}):
        n, rid = len(fake.calls()), "r" + ("c3" if "q" in kw else "d4") * 12
        first = _ask(root=root, rid=rid, **kw)
        again, = _ask(root=root, rid=rid, **kw)
        assert len(fake.calls()) == n + 1 and again["turns"][-1]["id"] == first[0]["id"]
    assert _ask(again=True, rid=RID2)[0]["t"] == "begin"          # 표가 다르면 새 물음이다


def test_같은_표가_원문을_읽는_사이에_겹쳐도_한_번만_부른다(fake, monkeypatch):
    real, inside, go = hr._load, threading.Barrier(2, timeout=WAIT), threading.Event()

    def load(conn, a):
        src = real(conn, a)
        if not go.is_set():
            inside.wait()
            go.set()
        return src

    monkeypatch.setattr(hr, "_load", load)
    rs = [Reading(iter_) for iter_ in _both(lambda: hr.ask(_body(again=True, rid=RID)))]
    assert [r.end()[-1]["t"] in ("end", "thread") for r in rs] == [True, True] and len(fake.calls()) == 1


def _both(fn):
    out = []
    ths = [threading.Thread(target=lambda: out.append(fn())) for _ in range(2)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(WAIT)
    assert len(out) == 2
    return out


def test_보낸_표로_다시_붙는다(fake):
    root = _ask()[0]["root"]
    bad, = _rows(hr.follow(RID, URL))
    assert (bad["t"], bad["why"], bad["text"]) == ("fail", "gone", "물음이 콘솔에 닿지 않았다")
    id = _more(root, rid=RID)[0]["id"]
    head, = _rows(hr.follow(RID, URL))
    assert head["root"] == root and head["turns"][-1]["id"] == id


def test_묶음은_첫_물음을_다시_물을_것을_싣는다(fake):
    root = _ask()[0]["root"]
    head, = _rows(hr.follow(root, "/docs/console/x.md"))
    assert head["from"] and head["url"] == URL and head["near"] == ["새 관제소는 ", " 로 돈다."]


def test_끊긴_이어_묻기는_세지_않고_다시_물으면_숨는다(fake, conn):
    root = _ask()[0]["root"]
    for i in range(3):
        _dead(conn, root, root=root, q="왜 그런가", quote="OpenCode")
    head, = _rows(hr.follow(root, URL))
    assert [t["state"] for t in head["turns"]] == ["done", "lost"]          # 거듭 끊긴 것은 마지막 하나만
    assert _more(root)[-1]["state"] == "done"
    quit = _dead(conn, root, root=root, q="그만둔 것")
    herask_db.update(conn, quit, state="stopped")
    head, = _rows(hr.follow(root, URL))
    assert [(t["q"], t["state"]) for t in head["turns"][1:]] == [("왜 그런가", "done")]


# ── 웹 ──────────────────────────────────────────────────────────────

def test_웹은_검색어만_간다(fake, conn):
    root = _ask()[0]["root"]
    rows = _ask(root=root, web="OpenCode 도구")
    call = fake.calls()[1]
    assert "OpenCode 도구" in call["stdin"]
    for s in ("새 관제소", "실행기", "먼저 떠야", M, "r.md"):
        assert s not in call["stdin"]
    assert rows[0]["turn"]["kind"] == "web" and rows[0]["turn"]["q"] == "OpenCode 도구" and _text(rows, "w")
    assert rows[-1]["src"] == ["https://opencode.example/docs"]          # 검색 결과에 없던 주소는 빠진다
    assert ["안 보낸 것", "읽던 글, 고른 자리, 앞 답"] in rows[0]["read"]["items"]
    row = herask_db.get(conn, rows[0]["id"])
    assert row["root"] == root and row["sid"] != herask_db.get(conn, root)["sid"] and row["src"] == rows[-1]["src"]
    assert herask_db.more_count(conn, root) == 0
    head, = _rows(hr.follow(rows[0]["id"]))
    assert [t["kind"] for t in head["turns"]] == ["ask", "web"] and head["read"]["name"] == "문서 전체"


def test_웹을_끄면_거절(fake, conn):
    root = _ask()[0]["root"]
    defaults.put(conn, "here.web", "off")
    bad, = _ask(root=root, web="OpenCode")
    assert (bad["t"], bad["why"]) == ("fail", "error") and len(fake.calls()) == 1


@pytest.mark.parametrize("kw", [
    {"quote": "가" * (herask.MAX_QUOTE + 1)}, {"q": "가" * (herask.MAX_Q + 1)}, {"web": "가"}, {"quote": "", "q": " "},
    {"root": 1, "web": "가" * (herask.MAX_WEB + 1)}, {"root": "1"}, {"root": True}, {"quote": 3}, {"url": None}, {"url": "/issues"}])
def test_꼴이_아닌_물음은_부르지_않는다(fake, conn, kw):
    bad, = _ask(**kw)
    assert (bad["t"], bad["why"], bad["until"]) == ("fail", "error", "") and bad["text"]
    assert not fake.calls() and conn.execute("SELECT COUNT(*) FROM here_ask").fetchone()[0] == 0


def test_없는_글(fake):
    assert _ask(url="/docs/console/none.md")[0]["why"] == "gone"


# ── 상한과 실패 ─────────────────────────────────────────────────────

def test_하루_몫(fake, conn, monkeypatch):
    root = _ask()[0]["root"]
    monkeypatch.setattr(herask_db, "DAY_CALLS", 1)
    for body in (_body("순서"), _body(root=root, q="더"), _body(root=root, web="더")):
        bad, = _rows(hr.ask(body))
        assert (bad["t"], bad["why"]) == ("fail", "cap") and bad["text"]
    assert _ask()[0]["t"] == "thread"                           # 받아 둔 답은 몫과 무관하다
    assert len(fake.calls()) == 1
    tomorrow = dt.datetime.now() + dt.timedelta(days=1)
    assert _rows(hr.ask(_body("순서"), now=tomorrow))[-1]["state"] == "done"


def test_한도(fake, conn):
    at = dt.datetime.now() + dt.timedelta(hours=2)
    at = at.replace(minute=20)
    fake.mode("limit", RESETS=at.strftime("%I:%M%p").lstrip("0").lower())
    rows = _ask()
    assert [r["t"] for r in rows] == ["begin", "fail"]
    assert (rows[1]["why"], rows[1]["until"]) == ("limit", at.strftime("%H:%M")) and at.strftime("%H:%M") in rows[1]["text"]
    row = herask_db.get(conn, rows[0]["id"])
    assert (row["state"], row["why"]) == ("fail", "limit") and herask_db.today(conn, dt.datetime.now())[0] == 1


def test_실패와_끊긴_답(fake, conn, monkeypatch):
    fake.mode("fail")
    end = _ask()[-1]
    assert (end["t"], end["why"]) == ("fail", "error") and "API Error: 500" in end["text"]
    fake.mode("cut")
    rows = _ask()
    assert rows[-1]["state"] == "cut" and _text(rows, "m")
    assert herask_db.get(conn, rows[0]["id"])["state"] == "cut"
    monkeypatch.setattr(claude_run, "CLAUDE_BIN", "/no/such/claude")
    end = _ask()[-1]
    assert (end["t"], end["why"]) == ("fail", "error") and "/no/such/claude" in end["text"]


def test_띄우지_못해도_행이_닫힌다(fake, conn, monkeypatch):
    monkeypatch.setattr(claude_run, "SSH", ["/no/such/prefix"])
    rows = _ask()
    assert (rows[-1]["t"], rows[-1]["why"]) == ("fail", "error")
    assert herask_db.get(conn, rows[0]["id"])["state"] == "fail" and not hr._RUNS


def test_콘솔이_다시_뜨면_끊김으로_닫힌다(fake, conn):
    fake.gate()
    r = Reading(hr.ask(_body()))
    r.has("text")
    id = r.rows[0]["id"]
    _until(lambda: herask_db.get(conn, id)["m"], "도는 중에도 받은 데까지 저장")
    assert hr.listing(URL)["mine"][0]["root"] == id and herask_db.get(conn, id)["state"] == "run"      # 산 것은 안 닫는다
    row = herask_db.get(conn, id)
    dead = herask_db.add(conn, **{k: row[k] for k in ("kind", "face", "key", "url", "label", "quote", "q", "model", "src_hash",
                                                       "part", "read")}, root=None, sid="gone")
    herask_db.update(conn, dead, m=row["m"])
    head, = _rows(hr.follow(dead))
    turn, = head["turns"]
    assert turn["state"] == "lost" and turn["m"] == row["m"]
    fake.open_gate()
    assert r.end()[-1]["state"] == "done"


def test_도는_중의_저장이_져도_답은_온다(fake, conn, monkeypatch):
    real = herask_db.update

    def update(c, id, **cols):
        if "state" not in cols:
            raise sqlite3.OperationalError("database is locked")
        return real(c, id, **cols)

    monkeypatch.setattr(herask_db, "update", update)
    rows = _ask()
    assert rows[-1]["state"] == "done" and herask_db.get(conn, rows[0]["id"])["h"] == H


def _lock(path):
    c = sqlite3.connect(path, timeout=WAIT, isolation_level=None, check_same_thread=False)
    c.execute("BEGIN IMMEDIATE")
    return c


def test_DB_가_잠겨도_답_읽기와_끊기가_멎지_않는다(fake, conn):
    fake.gate()
    r = Reading(hr.ask(_body()))
    r.has("text")
    id = r.rows[0]["id"]
    _until(lambda: herask_db.get(conn, id)["m"], "첫 저장")
    lock = _lock(tracker.DB_PATH)
    try:
        t = time.monotonic()
        assert hr.listing(URL)["mine"] and _rows(itertools.islice(hr.follow(id), 1))[0]["t"] == "thread"      # 닫을 것이 없으면 쓰지 않는다
        fake.open_gate()
        _until(lambda: _text(list(r.rows), "h") == H, "잠긴 동안에도 흐름")
        assert time.monotonic() - t < tracker.BUSY_TIMEOUT_SEC / 2
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    assert r.end()[-1]["state"] == "done" and herask_db.get(conn, id)["h"] == H


def test_끊으라는_말은_잠금을_기다리지_않는다(fake):
    fake.gate()
    r = Reading(hr.ask(_body()))
    r.has("text")
    got = []
    with hr._GATE:
        th = threading.Thread(target=lambda: got.append(hr.stop(r.rows[0]["id"])), daemon=True)
        th.start()
        th.join(WAIT)
        assert got == [True]
    assert r.end()[-1]["state"] == "stopped"


@pytest.mark.parametrize("fails,state", [(3 - 1, "done"), (3, "run")])
def test_마지막_저장은_몇_번_다시_한다(fake, conn, monkeypatch, fails, state):
    monkeypatch.setattr(hr, "SAVE_WAIT_S", 0)
    real, seen = herask_db.update, []

    def update(c, id, **cols):
        if "state" in cols:
            seen.append(id)
            if len(seen) <= fails:
                raise sqlite3.OperationalError("database is locked")
        return real(c, id, **cols)

    monkeypatch.setattr(herask_db, "update", update)
    rows = _ask()
    assert rows[-1]["state"] == "done" and herask_db.get(conn, rows[0]["id"])["state"] == state
    assert len(seen) == min(fails + 1, 3) and not hr._RUNS


def test_넣자마자_다른_읽기가_닫지_않는다(fake, conn, monkeypatch):
    """행을 넣고 도는 표에 올리기 전에 목록을 읽는 요청이 끼면 그 행을 「끊김」으로 닫을 수 있다."""
    seen, real = [], herask_db.add

    def add(c, **kw):
        id = real(c, **kw)
        th = threading.Thread(target=lambda: seen.append(hr.listing(URL)), daemon=True)
        th.start()
        th.join(0.2)
        return id

    monkeypatch.setattr(herask_db, "add", add)
    fake.gate()
    r = Reading(hr.ask(_body()))
    r.has("text")
    _until(lambda: seen, "끼어든 읽기")
    assert herask_db.get(conn, r.rows[0]["id"])["state"] == "run"
    fake.open_gate()
    r.end()


def test_새로_물을_때_오래된_것을_치운다(fake, conn):
    root = _ask()[0]["root"]
    herask_db.update(conn, root, at="2020-01-01T00:00:00")
    tracker.setting_set(conn, herask_db.SWEPT_KEY, "2020-01-01")
    _ask("순서")
    assert herask_db.get(conn, root) is None


def test_일하는_자리는_herask(fake):
    _ask()
    cwd = os.path.realpath(wdhome.path("herask"))
    assert fake.calls()[0]["cwd"] == cwd
    assert len(os.listdir(herask_db.transcript_dir())) == 1


def test_시험은_진짜_claude_를_못_부른다(fake, monkeypatch):
    import config
    monkeypatch.setattr(claude_run, "CLAUDE_BIN", config.CLAUDE_BIN)
    end = _ask()[-1]
    assert end["t"] == "fail" and not fake.calls()


def test_목록과_이름(fake, conn):
    a = _ask()[0]["root"]
    (fake.doc.parent / "b.md").write_text("다른 글의 순서\n")
    b = _ask("순서", url="/docs/console/b.md")[0]["root"]
    got = hr.listing(URL)
    assert (got["face"], got["here"]) == ("docs", "이 글")
    assert [r["root"] for r in got["mine"]] == [a] and [r["root"] for r in got["other"]] == [b]
    assert got["mine"][0] == {"root": a, "quote": "OpenCode", "q": herask.Q_WORD, "at": got["mine"][0]["at"], "s": M, "label": "r.md",
                              "none": False}
    none = hr.listing("/issues")
    assert (none["face"], none["here"], none["mine"]) == ("", "", []) and len(none["other"]) == 2
    assert isinstance(hr.names()["names"], list)


# ── 주소 ────────────────────────────────────────────────────────────

def _req(lc, method, path, body=None, token=True):
    head = {"X-Watchdog-Token": auth.page_token()} if token else {}
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    try:
        with urllib.request.urlopen(urllib.request.Request(lc.base + path, data, head, method=method), timeout=WAIT) as r:
            return r.status, r.headers["Content-Type"], r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers["Content-Type"], e.read().decode()


FIVE = [("POST", "/here/ask"), ("POST", "/here/1/stop"), ("GET", "/here/1"), ("GET", "/here/list?url=" + URL), ("GET", "/here/names")]


def test_토큰_없으면_403(fake, conn):
    with LiveConsole() as lc:
        for method, path in FIVE:
            code, ctype, body = _req(lc, method, path, _body() if path == "/here/ask" else None, token=False)
            assert code == 403 and ctype.startswith("application/json") and json.loads(body)["error"], path
    assert not fake.calls() and not hr._RUNS


def test_주소_다섯(fake):
    fake.gate()
    with LiveConsole() as lc:
        got = {}
        th = threading.Thread(target=lambda: got.update(r=_req(lc, "POST", "/here/ask", _body())), daemon=True)
        th.start()
        fake.wait_calls(1)
        id = next(iter(hr._RUNS))
        assert json.loads(_req(lc, "POST", f"/here/{id}/stop")[2]) == {"ok": True}
        th.join(WAIT)
        code, ctype, body = got["r"]
        rows = _rows(body.splitlines())
        assert code == 200 and ctype.startswith("application/x-ndjson") and rows[-1]["state"] == "stopped"
        assert json.loads(_req(lc, "POST", f"/here/{id}/stop")[2]) == {"ok": False}
        code, ctype, body = _req(lc, "GET", f"/here/{id}?url={URL}")
        head, = _rows(body.splitlines())
        assert code == 200 and ctype.startswith("application/x-ndjson") and (head["t"], head["from"]) == ("thread", "")
        code, ctype, body = _req(lc, "GET", "/here/list?url=" + urllib.parse.quote(URL))
        assert code == 200 and ctype.startswith("application/json") and json.loads(body)["mine"][0]["root"] == id
        assert "names" in json.loads(_req(lc, "GET", "/here/names")[2])
        assert _req(lc, "POST", "/here/ask", [1])[0] == 400
        assert _req(lc, "GET", "/here/nope")[0] == 404


def test_감사_로그는_POST(fake, monkeypatch):
    seen = []
    monkeypatch.setattr(console, "_log", lambda method, path, tok, code: seen.append((method, path, tok, code)))
    with LiveConsole() as lc:
        _req(lc, "POST", "/here/ask", _body())
        _req(lc, "GET", "/here/1")
    assert seen == [("POST", "/here/ask", True, 200), ("GET", "/here/1", True, 200)]


def test_사용량이_호출로_센다(fake, conn, tmp_path):
    _ask()
    u = usagescan.connect(str(tmp_path / "usage.db"))
    try:
        usagescan.scan_once(u, root=str(tmp_path / "projects"), workers=1)
        cells = usagecalc.cells(u, "2000-01-01T00", "2999-01-01T00")
        assert [o.who for o in usagecalc.owners(conn, cells).values()] == [usagecalc.WHO_CALL]
    finally:
        u.close()


@pytest.mark.parametrize("loaded", [True, False], ids=["loaded", "plugin-off"])
def test_console_without_claude_says_why_and_calls_nothing(fake, conn, tmp_path, monkeypatch, loaded):
    """받아 둔 답은 그대로 보인다 — 새로 부르는 것만 거절한다(이슈 #20643). 구동기 플러그인이 꺼져 있어도 같다."""
    kept = _rows(hr.ask(_body()))
    assert kept[-1]["t"] != "fail" and len(fake.calls()) == 1
    if loaded:
        helpers.fake_driver(monkeypatch, tmp_path)
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))
    defaults.put(conn, "driver.on", "api")
    again = _rows(hr.ask(_body()))
    assert again[0]["t"] == "thread" and again[-1]["t"] != "fail"
    n = conn.execute("SELECT COUNT(*) FROM here_ask").fetchone()[0]
    (bad,) = _rows(hr.ask(_body("실행기")))
    assert (bad["t"], bad["text"]) == ("fail", hr.NO_CLAUDE)
    assert len(fake.calls()) == 1 and conn.execute("SELECT COUNT(*) FROM here_ask").fetchone()[0] == n
