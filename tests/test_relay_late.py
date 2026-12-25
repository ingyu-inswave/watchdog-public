"""이어달리기 기록이 관제소에 못 닿았을 때(이슈 #20676, `relaylate`) — 남겨 두고 다시 보낸다. 새 세대는 이미 떴고, 그 사이 셋째가 안 뜬다."""
import http.server
import json
import os
import subprocess
import threading
import time
import urllib.parse

import pytest

import config
import errand
import issues
import relaylate
import sessguard
import test_errand
import tracker
import wdhome
from helpers import LiveConsole
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_relay_http import _bound_fixture, _cli, _load_relay, _no_real_processes, conn, NEW, OLD, OLD_SID, WD  # noqa: F401 — 픽스처

DEAD = "http://127.0.0.1:9"
THIRD = "cccc3333"


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    """`relay.log` 는 시험 폴더에 쓴다."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv(wdhome.ENV, str(tmp_path / "wd"))
    return tmp_path / "state" / "watchdog" / "relay.log"


@pytest.fixture
def live(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    with LiveConsole() as lc:
        yield lc


def kept():
    return sorted(os.listdir(relaylate.folder())) if os.path.isdir(relaylate.folder()) else []


def alive(*bgs):
    return lambda *a, **k: [{"sid": b + "-1", "bg": b, "pid": 1, "status": "idle", "status_at": 0, "sock": "", "cwd": "", "kind": "bg"} for b in bgs]


def record(monkeypatch, capsys, iid, base, new=NEW, old=OLD):
    return _cli(monkeypatch, capsys, "relay", str(iid), "--old-id8", old, "--new-id8", new, "--delay", "120", "--stop", base=base)


def late(monkeypatch, capsys, base, *args):
    return _cli(monkeypatch, capsys, "late", *args, base=base)


def written(conn, iid):  # noqa: F811
    """이 이어달리기가 적은 행의 수 — (세션 행, 잠금, 원장, 정지 일)."""
    def n(sql, *a):
        return conn.execute(f"SELECT COUNT(*) FROM {sql}", a).fetchone()[0]
    return (n("issue_session WHERE issue_id=? AND bg_id=?", iid, NEW), n("session_lease WHERE issue_id=? AND old_bg=?", iid, OLD),
            n("bg_launch WHERE bg_id=?", NEW), n("work WHERE kind='stop'"))


# ── 남기고 다시 보내기 ──────────────────────────────────────────────────────

def test_못_닿은_기록은_남고_다시_보내면_한_번_적힌다(conn, live, monkeypatch, capsys, state):  # noqa: F811
    a = _bound_fixture(conn)[0]
    rc, out, err = record(monkeypatch, capsys, a, DEAD)
    assert rc == 3 and out == "" and "기록을 남겨 두었다" in err and len(kept()) == 1
    assert late(monkeypatch, capsys, DEAD)[0] == 2 and len(kept()) == 1 and written(conn, a) == (0, 0, 0, 0)
    assert late(monkeypatch, capsys, live.base)[0] == 0
    assert not relaylate.waiting() and written(conn, a) == (1, 1, 1, 1)
    assert "LATE-RECORDED" in state.read_text()
    assert late(monkeypatch, capsys, DEAD)[0] == 0                          # 남은 것이 없으면 묻지 않는다


def test_닿은_기록은_남지_않고_또_와도_행이_안_는다(conn, live, monkeypatch, capsys):  # noqa: F811
    a, b, _c, _d = _bound_fixture(conn)
    assert record(monkeypatch, capsys, a, live.base)[0] == 0 and not relaylate.waiting()
    once = written(conn, a), written(conn, b), len(tracker.logs(conn, a))
    assert once[0] == (1, 1, 1, 1)
    relaylate.put(a, {"old_id8": OLD, "new_id8": NEW, "delay": "120", "stop": "1"})
    assert late(monkeypatch, capsys, live.base)[0] == 0
    assert (written(conn, a), written(conn, b), len(tracker.logs(conn, a))) == once
    tracker.lease_mark(conn, tracker.leases_open(conn, a)[0]["id"], "closed_at")        # 옛 세대가 이미 멎은 뒤에 또 와도
    record(monkeypatch, capsys, a, live.base)
    assert written(conn, a) == (1, 1, 1, 1) and tracker.leases_open(conn, a) == []


class Stub(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        self.server.got.append((self.path, urllib.parse.parse_qs(body)["new_id8"][0], self.headers["X-Watchdog-Session"]))
        code = self.server.codes.pop(0) if self.server.codes else 200
        said = b'{"ok": false, "msg": "refused: why"}' if code != 200 else b'{"ok": true, "lines": []}'
        self.send_response(code)
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)

    def log_message(self, *a):
        pass


@pytest.fixture
def stub():
    srv = http.server.HTTPServer(("127.0.0.1", 0), Stub)
    srv.got, srv.codes = [], []
    srv.base = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def form(new, old=OLD):
    return {"old_id8": old, "old_sid": old + OLD_SID[8:], "new_id8": new}


def test_오래된_것부터_보내고_거절된_것과_사흘_넘은_것은_버린다(stub, monkeypatch, capsys, state):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "dddddddd-1")
    with monkeypatch.context() as m:
        m.setattr(relaylate.time, "time", lambda: 1.0)
        relaylate.put(1, form("11111111"))
    for new in ("22222222", "33333333"):
        relaylate.put(1, form(new))
    with open(os.path.join(relaylate.folder(), "0-x.json"), "w") as f:
        f.write("{")
    stub.codes = [409]
    rc, _out, err = late(monkeypatch, capsys, stub.base)
    assert rc == 0 and not relaylate.waiting()
    assert [(n, s) for _p, n, s in stub.got] == [("22222222", OLD), ("33333333", OLD)]
    assert os.environ["CLAUDE_CODE_SESSION_ID"] == "dddddddd-1"
    dropped = [ln for ln in err.splitlines() if "LATE-DROPPED" in ln]
    assert len(dropped) == 3 and "못 읽었다" in dropped[0] and "사흘" in dropped[1] and "refused: why" in dropped[2]
    assert state.read_text().count("LATE-DROPPED") == 3


@pytest.mark.parametrize("code", [401, 403, 404, 500, 503])
def test_고쳐질_수_있는_답이면_남기고_차례를_지킨다(stub, monkeypatch, capsys, code):
    stub.codes = [code] * 2
    assert record(monkeypatch, capsys, 1, stub.base)[0] == 3 and len(kept()) == 1
    relaylate.put(1, form("22222222"))
    assert late(monkeypatch, capsys, stub.base)[0] == 2 and len(kept()) == 2 and [n for _p, n, _s in stub.got] == [NEW, NEW]


def test_바로_거절된_기록은_안_남긴다(stub, monkeypatch, capsys):
    stub.codes = [409]
    assert record(monkeypatch, capsys, 1, stub.base)[:2] == (1, "refused: why\n") and not relaylate.waiting()


def test_토큰이_없으면_안_남긴다(monkeypatch, capsys):
    monkeypatch.setattr(config, "TOKEN_PATH", "/nonexistent/token")
    monkeypatch.setattr(config.wdhome, "refuse_live_in_test", lambda *a: None)
    assert _cli(monkeypatch, capsys, "relay", "1", "--old-id8", OLD, "--new-id8", NEW, base=DEAD, token="")[0] == 2 and not relaylate.waiting()


def test_허가를_묻기_앞에_앞_세대의_기록을_먼저_보낸다(conn, live, monkeypatch, capsys):  # noqa: F811
    """안 적힌 세대가 또 넘기면 「묶인 이슈 없음」이 되어 그 뒤가 모두 이슈를 잃는다."""
    a = _bound_fixture(conn)[0]
    monkeypatch.setattr(sessguard, "registry_rows", alive(NEW))
    record(monkeypatch, capsys, a, DEAD)
    rc, out, _err = _cli(monkeypatch, capsys, "permit", NEW, "--json", base=live.base)
    assert not relaylate.waiting() and written(conn, a)[0] == 1 and (rc, a in json.loads(out).get("issues", [])) == (0, True), out


def test_기다리라면_콘솔이_뜰_때까지_다시_한다(conn, live, monkeypatch, capsys):  # noqa: F811
    a = _bound_fixture(conn)[0]
    record(monkeypatch, capsys, a, DEAD)
    real, n = config.cli_request, []

    def slow(*x, **k):
        n.append(None)
        if len(n) < 2:
            raise OSError("아직")
        return real(*x, **k)
    monkeypatch.setattr(config, "cli_request", slow)
    assert late(monkeypatch, capsys, live.base, "--wait", "20")[0] == 0 and len(n) == 2 and written(conn, a) == (1, 1, 1, 1)


# ── 셋째가 안 뜬다 ─────────────────────────────────────────────────────────

def test_허가부터_기록까지_그_이슈는_잠긴다(conn, live, monkeypatch, capsys):  # noqa: F811
    a, b, _c, _d = _bound_fixture(conn)
    monkeypatch.setattr(sessguard, "registry_rows", alive(OLD))
    assert issues.handle_relay_api("permit", OLD)[0] == 200
    assert record(monkeypatch, capsys, a, DEAD)[0] == 3
    for iid in (a, b):
        ok, why = sessguard.clear_for_launch(conn, iid)
        assert not ok and "새 세대가 기록되지 않아 모두 거절한다" in why
    assert late(monkeypatch, capsys, live.base)[0] == 0
    assert [(x["old_bg"], x["new_bg"]) for x in tracker.leases_of(conn, a)] == [(OLD, NEW)]
    assert f"새 세대 {NEW} 를" in sessguard.clear_for_launch(conn, a)[1]


@pytest.mark.parametrize("old_alive", [True, False])
def test_콘솔이_오래_꺼졌다_떠도_기록이_남아_있으면_잠금을_안_닫는다(conn, live, monkeypatch, capsys, old_alive):  # noqa: F811
    a = _bound_fixture(conn)[0]
    monkeypatch.setattr(sessguard, "registry_rows", alive(OLD, NEW))
    assert issues.handle_relay_api("permit", OLD)[0] == 200
    record(monkeypatch, capsys, a, DEAD)
    conn.execute("UPDATE session_lease SET started='2026-01-01T00:00:00'")
    conn.commit()
    kicked = []
    monkeypatch.setattr(relaylate, "kick", lambda: kicked.append(None))
    monkeypatch.setattr(sessguard, "registry_rows", alive(NEW, *[OLD] * old_alive))
    ok, why = sessguard.clear_for_launch(conn, a)
    assert not ok and "새 세대가 기록되지 않아" in why and kicked
    assert late(monkeypatch, capsys, live.base)[0] == 0
    assert NEW in [x["bg"] for x in sessguard.live_bound(conn, a, sessguard.registry_rows())]


def test_못_띄운_허가는_다시_받을_수_있고_잠금이_저절로_닫힌다(conn, monkeypatch):  # noqa: F811
    a = _bound_fixture(conn)[0]
    monkeypatch.setattr(sessguard, "registry_rows", alive(OLD))
    for _ in range(2):
        assert issues.handle_relay_api("permit", OLD)[0] == 200
    assert len(tracker.leases_open(conn, a)) == 1
    conn.execute("UPDATE session_lease SET started='2026-01-01T00:00:00'")
    conn.commit()
    sessguard.resolve_leases(conn)
    assert tracker.leases_open(conn, a) == [] and tracker.lease_handed_off(conn, a) == set()       # 넘긴 것이 아니다
    assert not sessguard.clear_for_launch(conn, a, THIRD)[0]                # 옛 세대가 그대로 산 세션이다


def test_늦는_사이_팀으로_올랐으면_새_번호에_적는다(conn, live, monkeypatch, capsys):  # noqa: F811
    import migrate
    import teampromote
    a, b, _c, _d = _bound_fixture(conn)
    tracker.update(conn, b, state="done")
    record(monkeypatch, capsys, a, DEAD)
    to = tracker.create(conn, "올린 것", size="M")
    conn.execute(migrate.MAP_SCHEMA)
    conn.commit()
    migrate.seal_one(conn, a, to, f"/issues/{to}")
    teampromote.rebind_after_promote(conn, a, to)
    assert late(monkeypatch, capsys, live.base)[0] == 0 and written(conn, to)[:2] == (1, 1)


def half(at=None):
    """쓰다 죽은 `put` 이 남긴 것."""
    os.makedirs(relaylate.folder(), mode=0o700, exist_ok=True)
    path = os.path.join(relaylate.folder(), f"00000000000000000001-{OLD}.json.tmp")
    with open(path, "w") as f:
        f.write('{"iid"')
    if at:
        os.utime(path, (at, at))


def blank_lease(conn, monkeypatch):  # noqa: F811
    """허가만 받고 새 세대가 안 선 채 옛 세대가 죽은 이슈."""
    a = _bound_fixture(conn)[0]
    monkeypatch.setattr(sessguard, "registry_rows", alive(OLD))
    assert issues.handle_relay_api("permit", OLD)[0] == 200
    conn.execute("UPDATE session_lease SET started=?", (tracker._now(),))
    conn.commit()
    monkeypatch.setattr(sessguard, "registry_rows", alive())
    monkeypatch.setattr(relaylate, "kick", lambda: None)
    return a


@pytest.mark.parametrize("left", ["적다 만 것", "남의 것"])
def test_제_옛_세대의_기록이_아니면_빈_잠금을_안_붙든다(conn, monkeypatch, left):  # noqa: F811
    a = blank_lease(conn, monkeypatch)
    if left == "적다 만 것":
        half()
    else:
        relaylate.put(99, form(NEW, old="99999999"))
    sessguard.resolve_leases(conn)
    assert tracker.leases_open(conn, a) == []


def test_적다_만_것은_남은_기록이_아니고_묵은_것만_치운다():
    half()
    assert not relaylate.waiting() and not relaylate.waiting(OLD)
    assert relaylate.flush(lambda *a: None) and kept() == [f"00000000000000000001-{OLD}.json.tmp"]      # 지금 적는 중일 수 있다
    half(at=time.time() - relaylate.TMP_SEC - 1)
    assert relaylate.flush(lambda *a: None) and not os.path.exists(relaylate.folder())


def test_적다가_지면_반쪽을_안_남긴다(monkeypatch):
    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(relaylate.json, "dump", full)
    with pytest.raises(OSError):
        relaylate.put(1, form(NEW))
    assert not os.path.exists(relaylate.folder())


@pytest.mark.parametrize("days", [0, 4])
def test_못_읽는_폴더는_모름이고_사흘까지만_빈_잠금을_붙든다(conn, monkeypatch, days):  # noqa: F811
    a = blank_lease(conn, monkeypatch)
    os.makedirs(os.path.dirname(relaylate.folder()), exist_ok=True)
    with open(relaylate.folder(), "w"):          # 폴더 자리에 파일 — 없는 것과 달리 못 읽는다
        pass
    assert relaylate.waiting(OLD) is None
    conn.execute("UPDATE session_lease SET started=?",
                 (time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - days * 86400)),))
    conn.commit()
    sessguard.resolve_leases(conn)
    assert bool(tracker.leases_open(conn, a)) is (days == 0)
    assert any("못 읽어 더 안 기다린다" in x["text"] for x in tracker.logs(conn, a)) is (days == 4)


# ── 다시 보내는 자리 ────────────────────────────────────────────────────────

def test_명령과_훅은_남은_것이_있을_때만_다시_보내기를_띄운다(stub, monkeypatch, tmp_path):
    got = []
    monkeypatch.setattr(relaylate.subprocess, "Popen", lambda argv, **k: got.append((argv[1:], k["start_new_session"])))
    monkeypatch.setenv("WATCHDOG_TOKEN", "t")
    monkeypatch.setenv("WATCHDOG_OPS", stub.base)
    config.cli_request("issue-log", "/x", data={"new_id8": "x"}).close()
    assert got == []
    relaylate.put(1, form(NEW))
    config.cli_request("issue-log", "/x", data={"new_id8": "x"}).close()
    config.cli_request("relay-guard", "/x", data={"new_id8": "x"}).close()
    assert got == [([os.path.join(WD, "bin", "relay-guard"), "late"], True)]


def test_배포_사본은_관제소_명령의_자리에서_다시_보내기를_찾는다(stub, monkeypatch, tmp_path):
    """배포 사본에는 `bin/` 이 없다."""
    ran, bin_ = [], tmp_path / "repo" / "bin"
    monkeypatch.setattr(config, "CLI_BIN", str(bin_))
    monkeypatch.setattr(relaylate.subprocess, "Popen", lambda argv, **k: ran.append(argv[1:]))
    monkeypatch.setattr(errand.subprocess, "run", lambda argv, **k: ran.append(argv[1:3]) or subprocess.CompletedProcess(argv, 0))
    relaylate.put(1, form(NEW))
    relaylate.kick()
    errand._late_relays()
    assert ran == [[str(bin_ / "relay-guard"), "late"]] * 2


def test_훅의_문이_다시_보낸다(stub):
    gate = os.path.join(WD, "claude-plugin", "hooks", "code-inbox-gate.sh")
    env = {**os.environ, "WATCHDOG_TREE": WD, "WATCHDOG_TOKEN": "t", "WATCHDOG_OPS": stub.base, "WATCHDOG_CODE_INBOX": "/nonexistent"}
    relaylate.put(7, form(NEW))
    p = subprocess.run(["bash", gate], input="{}", env=env, capture_output=True, text=True, timeout=20)
    assert (p.returncode, p.stdout, p.stderr) == (0, "", "")
    until = time.monotonic() + 20
    while relaylate.waiting() and time.monotonic() < until:
        time.sleep(0.05)
    assert not relaylate.waiting() and stub.got == [("/api/issues/7/relay", NEW, OLD)]


def test_부탁의_자식은_기록을_보낸_뒤에야_일을_받는다(stub, short_dir, monkeypatch):
    home = short_dir
    monkeypatch.setenv(wdhome.ENV, str(home))
    monkeypatch.setenv("WATCHDOG_TOKEN", "t")
    monkeypatch.setenv("WATCHDOG_OPS", stub.base)
    relaylate.put(7, form(NEW))
    stub.codes = [503]                          # 콘솔도 막 뜨는 중이다
    child = test_errand.Child(home, stub=False)
    try:
        child.until(lambda h: h["errand"] == "up")
        assert [n for _p, n, _s in stub.got] == [NEW, NEW] and not relaylate.waiting()
    finally:
        child.stop()


def test_끝내_못_보내도_일은_받는다(monkeypatch):
    ran = []
    monkeypatch.setattr(errand.subprocess, "run", lambda argv, **k: ran.append((argv[-2:], k["timeout"])) or (_ for _ in ()).throw(
        subprocess.TimeoutExpired("x", 1)))
    said = []
    errand._late_relays(said.append)
    assert ran == [] and said == []
    relaylate.put(7, form(NEW))
    errand._late_relays(said.append)
    assert ran == [(["--wait", str(errand.LATE_SEC)], errand.LATE_SEC + 20)] and len(said) == 1


def test_이어달리기는_남긴_것을_실패와_다르게_말한다(monkeypatch):
    relay = _load_relay()
    monkeypatch.setattr(relay, "GUARD_CLI", "/x")
    for rc, want in ((3, None), (2, False), (1, False)):
        assert relay.console_relay(5, OLD, new_id=NEW, run=lambda *a, **k: subprocess.CompletedProcess(a, rc, "", "못 닿았다")) == (want, "못 닿았다")
