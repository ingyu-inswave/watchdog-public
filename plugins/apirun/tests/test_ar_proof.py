"""상자가 청하는 독립 확인의 온 길(이슈 #20731) — 상자의 `watchdog proof` 명령, 중계, 진짜 콘솔, 상자에 놓인 결과(`ar_proof`), 리포트. 확인자만 대역이다.
상자 대신 시험이 중계 소켓에 포트를 하나 잇고 상자의 환경으로 명령을 돌린다."""
import json
import os
import re
import socket
import subprocess
import sys
import threading
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
WD = os.path.dirname(os.path.dirname(PLUGIN))
sys.path[:0] = [HERE, PLUGIN, WD, os.path.join(WD, "tests")]

import ar_proof  # noqa: E402
import ar_relay  # noqa: E402
import issue_face  # noqa: E402
import issue_report  # noqa: E402
import proofask  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402
from test_driver_route import _no_claude, fake  # noqa: E402,F401 — 픽스처
from test_proofask import ITEMS, PNG, REQ, TOKEN, _finish, _press, rig  # noqa: E402,F401 — 픽스처

_RUN = subprocess.run           # `_no_claude` 가 막기 앞의 것 — 상자 안의 명령만 이것으로 돌린다
SID = "0c0c0c0c-1111-4222-8333-444455556666"
SEEN = [{"id": 1, "verdict": "done", "after": ["a.png"], "saw": "첫 행에서 봤다"}, {"id": 2, "verdict": "done", "after": ["run.json"], "saw": "0"}]


class Box:
    """상자 하나 — `run` 은 `/run/wd` 이고 `home` 은 상자의 집이다."""

    def __init__(self, tmp, w, console):
        self.run, self.home, self.w = str(tmp / "run"), tmp / "box", w
        os.mkdir(self.run)
        self.dir = self.home / ".cache" / "session-proof" / f"{w.iid}-feat"
        (self.dir / "after").mkdir(parents=True)
        (self.dir / "after" / "a.png").write_bytes(PNG)
        self.items()
        self.relay = ar_relay.Relay(os.path.join(self.run, "relay.sock"), sid=SID, model_name="lab/a", console_base=console.base,
                                    proof=ar_proof.Proof(types.SimpleNamespace(box=types.SimpleNamespace(run=self.run)))).start()
        self.ear = socket.create_server(("127.0.0.1", 0))
        threading.Thread(target=self._link, daemon=True).start()

    def _link(self):
        while True:
            try:
                a, _ = self.ear.accept()
            except OSError:
                return
            b = socket.socket(socket.AF_UNIX)
            b.connect(self.relay.path)
            for x, y in ((a, b), (b, a)):
                threading.Thread(target=self._pump, args=(x, y), daemon=True).start()

    @staticmethod
    def _pump(x, y):
        try:
            while d := x.recv(65536):
                y.sendall(d)
            y.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def items(self, **over):
        ev = {"files": ["after/a.png"]}
        rows = [{**i, "verdict": "done", "after": ev, "before": {"none_reason": "새 화면이다"}, "place": "이슈 목록 => /issues", **over} for i in ITEMS]
        (self.dir / "items.json").write_text(json.dumps({"request": REQ, "items": rows}, ensure_ascii=False))

    def cmd(self, tool, *args):
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "WATCHDOG_HOME": str(self.home / ".watchdog"), "WATCHDOG_DRIVER": "api",
               "WATCHDOG_OPS": f"http://127.0.0.1:{self.ear.getsockname()[1]}", "WATCHDOG_TOKEN": "box", "CLAUDE_CODE_SESSION_ID": SID,
               "WATCHDOG_PROOF_DIR": os.path.join(self.run, "proof"), "PYTHONDONTWRITEBYTECODE": "1"}
        p = _RUN([sys.executable, os.path.join(WD, *tool.split("/")), *args], cwd=self.home, env=env, capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout, p.stderr

    def proof(self, *args):
        return self.cmd("diff-report/proof.py", *args)

    def close(self):
        self.relay.close()
        self.ear.close()


@pytest.fixture
def box(rig, tmp_path):  # noqa: F811
    tracker.add_session(rig.conn, rig.iid, "t", bg_id=SID[:8])
    with LiveConsole() as c:
        b = Box(tmp_path, rig, c)
        b.web = c
        yield b
        b.close()


def _did(w):
    return proofask.outcome(w.conn, w.iid)["did"]


def test_ask_wait_and_report(box, monkeypatch):
    w = box.w
    monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)     # 중계의 토큰
    rc, out, err = box.proof("prompt", str(box.dir))
    assert rc == 0, err
    assert f"결정 카드 {w.iid}.1 를 올렸다" in out and "사람이" in out and "턴을 마친다" in out and "Agent" not in out + err
    assert not (box.dir / "check").exists() and w.ran == []
    assert proofask.read_doc(json.dumps({"request": REQ, "items": ITEMS})) == json.loads(
        (w.home / "proof-ask" / str(w.iid) / "1" / "items.json").read_text())                 # 세션의 판정은 안 갔다
    rc, out, _ = box.proof("prompt", str(box.dir))
    assert rc == 0 and "새로 올리지 않았다" in out and len(tracker.decisions(w.conn, w.iid)) == 1
    rc, out, _ = box.proof("wait", str(box.dir), "--sec", "1")
    assert rc == 4 and "턴을 마친다" in out
    _press(w, _did(w))
    rc, out, _ = box.proof("wait", str(box.dir), "--sec", "1")
    assert rc == 4 and "깨우지 않는다" in out
    _finish(w, SEEN)
    rc, out, err = box.proof("wait", str(box.dir), "--sec", "5")
    assert rc == 0, out + err
    assert "1번 됨 · 첫 행에 판정이 선다 — 첫 행에서 봤다" in out and f"/run/wd/proof/{w.iid}-1" in out
    at = os.path.join(box.run, "proof", f"{w.iid}-1")
    assert sorted(os.listdir(at)) == ["1-after-1.png", "outcome.json"] and open(f"{at}/1-after-1.png", "rb").read() == PNG
    assert str(w.home) not in open(f"{at}/outcome.json", encoding="utf-8").read()
    rc, out, err = box.proof("status", str(box.dir))
    assert rc == 0 and "확인됨 2/2" in out, out + err
    box.items(ask="고친 물음")                       # 청한 뒤에 고친 항목표
    rc, out, _ = box.proof("status", str(box.dir))
    assert "확인됨 0/2" in out and "항목표가 바뀌었다" in out


def test_report_of_the_builder_is_counted_by_the_console(box, monkeypatch):
    pil = pytest.importorskip("PIL.Image")
    w = box.w
    monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
    pil.new("RGB", (4, 4)).save(box.dir / "after" / "a.png")
    assert box.proof("prompt", str(box.dir))[0] == 0
    _press(w, _did(w))
    own = _finish(w, SEEN)
    pil.new("RGB", (4, 4)).save(os.path.join(own, "a.png"))
    assert box.proof("wait", str(box.dir), "--sec", "5")[0] == 0
    made = str(box.home / "r.html")
    rc, out, err = box.cmd("diff-report/diff_report.py", "--proof", str(box.dir), "--verdict", "고쳤다", "--title", "결과", "--out", made)
    assert rc == 0, err
    assert re.search('<meta name="dr-ask" content="[0-9a-f]{64}">', open(made, encoding="utf-8").read())
    rc, out, err = box.cmd("bin/issue-report", str(w.iid), made)
    assert rc == 0, out + err
    rep = tracker.reports_for(w.conn, w.iid)[0]
    assert issue_face.report_facts(w.conn, w.iid, [rep])[rep["id"]]["ok"] == 2
    head = open(issue_report.path_for(w.iid, rep["id"]), encoding="utf-8").read(400)
    assert "wd-box-report" in head


def test_refusals_reach_the_box(box, monkeypatch):
    w = box.w
    monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
    monkeypatch.setattr(proofask, "refusal", lambda conn: (409, "Claude 가 없다"))
    rc, _out, err = box.proof("prompt", str(box.dir))
    assert rc == 1 and "Claude 가 없다" in err and "독립 확인 없음" in err and tracker.decisions(w.conn, w.iid) == []
    assert box.proof("wait", str(box.dir), "--sec", "1")[0] == 1           # 청한 적이 없다
    monkeypatch.setattr(proofask, "refusal", lambda conn: None)
    assert box.proof("prompt", str(box.dir))[0] == 0
    proofask.decline(w.conn, _did(w))
    rc, out, _ = box.proof("wait", str(box.dir), "--sec", "1")
    assert rc == 3 and "안 띄우기로" in out
    rc, out, _ = box.proof("status", str(box.dir))
    assert "안 띄우기로" in out and "확인됨 0/2" in out


def test_the_box_cannot_press_or_read_the_page(box, monkeypatch):
    monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
    assert box.proof("prompt", str(box.dir))[0] == 0
    did = _did(box.w)
    st = proofask.state(box.w.conn, did)

    def say(method, path, body=b"", ctype="application/x-www-form-urlencoded"):
        s = socket.socket(socket.AF_UNIX)
        s.connect(box.relay.path)
        s.sendall(f"{method} {path} HTTP/1.1\r\nHost: x\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
        got = b""
        while d := s.recv(65536):
            got += d
        s.close()
        return int(got.split()[1])
    assert say("GET", f"/proof-ask/{did}") == 403
    assert say("POST", f"/proof-ask/{did}", f"token=box&do=go&sum={st['sum']}".encode()) == 403
    assert say("POST", f"/decisions/{did}/answer", b"token=box&opt=1&via=session") != 200
    assert say("GET", f"/issues/{box.w.iid}/proof-ask/1/1-after-1.png") == 403
    other = tracker.create(box.w.conn, "남의 이슈", size="S")
    assert say("GET", f"/issues/{other}/proof-ask") == 403
    assert say("POST", f"/issues/{other}/proof-ask", b"{}", "application/json") == 403
    assert box.w.ran == [] and proofask.outcome(box.w.conn, box.w.iid)["state"] == "asked"


def test_wait_outside_a_box(tmp_path):
    p = _RUN([sys.executable, os.path.join(WD, "diff-report", "proof.py"), "wait", str(tmp_path)], capture_output=True, text=True,
                       env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)})
    assert p.returncode == 2 and "상자 안에서만" in p.stderr


def test_names_and_sizes_are_held_to(tmp_path, monkeypatch):
    box, asked = types.SimpleNamespace(run=str(tmp_path)), []
    monkeypatch.setattr(ar_proof, "FILES_MAX", 2)
    names = ["1-after-1.png", "../../x.png", "outcome.json", "1-after-2.png", "1-after-3.png"]
    got = {"state": "done", "n": 1, "sum": "s", "items": [{"id": 1, "before": [], "after": names}], "lost": 1}
    out = ar_proof.bring(box, 7, got, lambda n, f: asked.append(f) or b"x")
    assert asked == ["1-after-1.png", "1-after-2.png"] and out["lost"] == 4 and out["at_box"] == "/run/wd/proof/7-1"
    assert sorted(os.listdir(tmp_path / "proof" / "7-1")) == ["1-after-1.png", "1-after-2.png", "outcome.json"]
    ar_proof.bring(box, 7, got, lambda n, f: pytest.fail("이미 놓은 회차다"))
    for n in range(2, 6):
        ar_proof.bring(box, 7, {**got, "n": n}, lambda n, f: b"x")
    assert len(os.listdir(tmp_path / "proof")) == ar_proof.KEEP
    assert ar_proof.bring(box, 7, {"state": "running", "n": 9}, None) == {"state": "running", "n": 9}
    assert not (tmp_path / "proof" / "7-9").exists()
