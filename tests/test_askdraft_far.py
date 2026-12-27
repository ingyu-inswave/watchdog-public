"""이슈 #20676 판 8 task 9 — 답 초안 세션이 그 저장소가 있는 세션 PC 에서 돈다. 나가는 것은 저장소의 키, 발사문, 첨부뿐이고 서버에는 관제소가 넣는다.

작업자는 이 프로세스의 창구 서버(`test_here_far.Window`)이고 `claude` 는 시험이 쓴 작은 프로그램이다."""
import json
import os
import sys
import threading

import pytest

import askdraft
import config
import farside
import pcpick
import sessguard
import teampull
import tracker
import wdhome
from test_askdraft_run import ask, bob, repo, row, send_ask, seqs_of, server_view, srv  # noqa: F401 — 픽스처
from test_here_far import Window
from test_herask_run import _alive, _gone, _until

CLAUDE = """#!{py}
import json, os, sys, time
argv = sys.argv[1:]
folder = argv[argv.index("--add-dir") + 1] if "--add-dir" in argv else ""
seen = {{"pid": os.getpid(), "argv": argv, "stdin": sys.stdin.read(), "cwd": os.getcwd(), "folder": folder, "env": sorted(os.environ),
         "files": {{n: open(os.path.join(folder, n)).read() for n in os.listdir(folder)}} if folder else {{}}}}
with open({log!r} + ".part", "w") as f:
    json.dump(seen, f)
os.rename({log!r} + ".part", {log!r})
while os.path.exists({hang!r}):
    time.sleep(0.02)
print(json.dumps({{"type": "result", "is_error": False, "total_cost_usd": 0.12, "duration_ms": 3400,
                  "structured_output": {{"answers": [{{"seq": {seq}, "answer": "있다", "unsure": False, "basis": "README.md:1"}}]}}}}))
"""


class Far:
    def __init__(self, tmp_path, monkeypatch):
        self.log, self.hang, self.bin, self.mp = tmp_path / "seen.json", tmp_path / "hang", tmp_path / "claude", monkeypatch

    def answers(self, seq):
        self.bin.write_text(CLAUDE.format(py=sys.executable, log=str(self.log), hang=str(self.hang), seq=seq))
        self.bin.chmod(0o755)
        self.mp.setattr(config, "CLAUDE_BIN", str(self.bin))

    def seen(self):
        return json.loads(self.log.read_text()) if self.log.exists() else None


@pytest.fixture
def far(srv, bob, repo, short_dir, tmp_path, monkeypatch):  # noqa: F811
    """세션을 안 받는 관제소 PC 와 세션 PC 둘. 저장소의 자리는 작업자의 작은 사본이 안다."""
    os.makedirs(short_dir / "far")
    monkeypatch.setattr(farside, "hub_sock", lambda pc: str(short_dir / "far" / f"{pc}.sock"))
    got = Far(tmp_path, monkeypatch)
    got.w = {pc: Window(pc) for pc in ("w1", "w2")}
    monkeypatch.setattr(pcpick, "short_pcs", lambda c, key=None: (["w1", "w2"], ""))
    monkeypatch.setattr(config, "_registry_rows", lambda: [({"key": "edge", "enabled": 1, "base": "main"}, {"local_path": str(repo["local"])})])
    yield got
    for w in got.w.values():
        w.shut()


def test_초안이_세션_PC_에서_돌고_관제소가_서버에_넣는다(srv, bob, repo, far):  # noqa: F811
    iid = send_ask(srv, files=[("plan.sql", b"select 42;\n")])
    teampull.pull_once(bob)
    s1, _s2 = seqs_of(srv, iid)
    far.answers(s1)
    far.w["w1"].shut()                                                  # 안 닿는 PC 는 넘긴다
    r = row(bob, askdraft.start(bob, iid, how="manual"))
    assert r["state"] == "done" and r["draft_rev"] == 1 and r["cost_usd"] == 0.12, r
    seen = far.seen()
    assert seen["cwd"] == wdhome.path("askdraft", "wt", "edge") and list(seen["files"].values()) == ["select 42;\n"]
    (name,) = seen["files"]
    assert f"{seen['folder']}/{name} ← plan.sql" in seen["stdin"] and "AGENTS.md" in seen["stdin"]
    assert not any(k.startswith("WATCHDOG_") for k in seen["env"]) and not os.path.exists(seen["folder"])
    assert os.listdir(wdhome.path("askdraft", "files")) == []
    assert server_view(srv, iid)["answer_draft"]


def test_도중에_끊기면_다시_안_묻고_그_PC_의_프로세스가_끝난다(srv, bob, ask, far):  # noqa: F811
    far.answers(seqs_of(srv, ask)[0])
    far.hang.touch()
    got = []
    t = threading.Thread(target=lambda: got.append(_start(ask)), daemon=True)
    t.start()
    pid = _until(far.seen, "부름")["pid"]
    assert _alive(pid)
    far.w["w1"].cut()
    t.join(20)
    r = row(bob, got[0])
    assert r["state"] == "error" and "w1 와 이어진 것이 도중에 끊겨 끝을 모른다" in r["error"] and far.w["w2"].took == []
    _gone(pid)


def _start(iid):
    c = tracker.connect()
    try:
        return askdraft.start(c, iid, how="manual")
    finally:
        c.close()


def test_자리를_못_맞춘_PC_는_넘기고_모두_그러면_까닭이다(srv, bob, ask, repo, far):  # noqa: F811
    far.answers(1)
    os.rename(repo["origin"], str(repo["origin"]) + ".gone")
    r = row(bob, askdraft.start(bob, ask, how="manual"))
    assert r["state"] == "error" and r["error"].startswith("w2: origin 에서 main 를 받지 못했다") and far.seen() is None
    assert len(far.w["w1"].took) == len(far.w["w2"].took) == 1


def test_받을_PC_가_없으면_까닭이_카드에_선다(srv, bob, ask, far, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pcpick, "short_pcs", lambda c, key=None: ([], f"세션을 받는 PC 가운데 {key} 저장소가 있는 곳이 없다"))
    assert askdraft.blocked_why(bob, ask) == "세션을 받는 PC 가운데 edge 저장소가 있는 곳이 없다"


def test_등록부를_못_읽으면_카드가_안_죽고_까닭이_선다(srv, bob, ask, far, monkeypatch):  # noqa: F811
    def broken(c, key=None):
        raise sessguard.RegistryError("거울을 못 읽었다")
    monkeypatch.setattr(pcpick, "short_pcs", broken)
    assert "거울을 못 읽었다" in askdraft.blocked_why(bob, ask)


@pytest.mark.parametrize("closed", [False, True])
def test_첨부를_오래_보내도_도는_행이_중단됨이_안_된다(srv, bob, far, monkeypatch, closed):  # noqa: F811
    iid = send_ask(srv, files=[("plan.sql", b"select 42;\n")])
    teampull.pull_once(bob)
    far.answers(seqs_of(srv, iid)[0])
    real, shown = askdraft.farpipe.send_head, []

    def slow(sock, head):
        """보내는 데 상한을 거의 다 썼다."""
        c = tracker.connect()
        c.execute("UPDATE ask_draft_run SET started=?, state=? WHERE state='running'", (askdraft._cutoff(tracker._now()), "error" if closed else "running"))
        c.commit()
        c.close()
        return real(sock, head)
    take = askdraft.farpipe.read_head

    def read(sock, until):
        c = tracker.connect()
        shown.append(c.execute("SELECT started FROM ask_draft_run").fetchone()[0] > askdraft._cutoff(tracker._now()))
        c.close()
        return take(sock, until)
    monkeypatch.setattr(askdraft.farpipe, "send_head", lambda s, h: slow(s, h) if "files" in h else real(s, h))
    monkeypatch.setattr(askdraft.farpipe, "read_head", lambda s, u: read(s, u) if threading.current_thread() is threading.main_thread() else take(s, u))
    r = row(bob, askdraft.start(bob, iid, how="manual"))
    if closed:
        assert r["state"] == "error" and not server_view(srv, iid)["answer_draft"] and len(shown) == 2      # 닫힌 행이다 — 답을 안 기다린다
    else:
        assert r["state"] == "done" and shown[-1], r


@pytest.mark.parametrize("bad", [{"repo": "../x"}, {"repo": "none"}, {"model": "x"}, {"effort": "x"}, {"path": "/srv"}])
def test_창구는_표_밖의_값을_안_받는다(far, bad):
    with pytest.raises(farside.Failed) as e:
        farside.stream("w1", "draft", {"repo": "edge", "model": "sonnet", "effort": "", **bad})
    assert e.value.code == "refused"
