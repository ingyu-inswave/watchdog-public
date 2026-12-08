"""산 세션이 묶인 개인 이슈를 팀으로 올리는 길 끝에서 끝(이슈 #20080 작업 7) — 진짜 팀 서버(`ServerProc`)·합류한 콘솔·
진짜 HTTP 라우트(`LiveConsole`)·세션 등록부 파일·세션 수신 소켓 대역을 지난다. 앞 작업 여섯이 이어 붙는지만 잰다(조각 시험은
`test_teampromote.py`·`test_sealfwd.py`)."""
import json
import os
import shutil
import socket
import tempfile
import threading
import urllib.parse

import pytest

import sealfwd
import sessguard
import teampromote
import teamsync
import tracker
from helpers import LiveConsole
from team_server import ServerProc
from test_teampromote import TOKEN, _ask_did, _auto_setting, _console, _piled, _srv_count

SID = "sid-e2e-1"
BG = "b1"


@pytest.fixture
def srv(tmp_path):
    s = ServerProc(tmp_path)
    yield s
    s.close()


class SockStub:
    """세션 수신 소켓 대역 — 연결마다 받은 바이트를 모아 두고 JSON 줄(`peersock.frame`)의 글만 `texts` 로 낸다."""

    def __init__(self, path):
        self.path = path
        self.chunks = []
        self._lock = threading.Lock()
        self._srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._srv.bind(path)
        self._srv.listen(8)
        self._stop = False
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self):
        while not self._stop:
            try:
                c, _ = self._srv.accept()
            except OSError:
                return
            buf = b""
            c.settimeout(2)
            try:
                while True:
                    d = c.recv(65536)
                    if not d:
                        break
                    buf += d
            except OSError:
                pass
            finally:
                c.close()
            with self._lock:
                self.chunks.append(buf)

    def texts(self):
        with self._lock:
            raw = list(self.chunks)
        out = []
        for buf in raw:
            for line in buf.decode("utf-8", "replace").splitlines():
                if line.strip():
                    out.append(json.loads(line)["message"]["content"])
        return out

    def close(self):
        self._stop = True
        try:
            self._srv.close()
        except OSError:
            pass


@pytest.fixture
def sock():
    d = tempfile.mkdtemp(prefix="e2e")      # AF_UNIX 경로 길이 한도(108)를 피해 짧은 자리에 둔다
    s = SockStub(os.path.join(d, "s.sock"))
    yield s
    s.close()
    shutil.rmtree(d, ignore_errors=True)


def _srv_tables(srv):
    db = srv.db()
    try:
        return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        db.close()


def _hdrs(src, session=""):
    h = {"X-Watchdog-Src": src, "X-Watchdog-Token": TOKEN, "Content-Type": "application/x-www-form-urlencoded"}
    if session:
        h["X-Watchdog-Session"] = session
    return h


def _form(**kw):
    return urllib.parse.urlencode(dict({"token": TOKEN}, **kw)).encode()


def test_promote_live_end_to_end(tmp_path, monkeypatch, srv, sock):
    import console
    conn = _console(tmp_path, monkeypatch, srv)
    _auto_setting(tmp_path, "false")                     # 결정 길을 잰다(묻지 않고 올리기는 test_teampromote 몫, 이슈 #20092)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    try:
        # 세션 등록부 대역 — 이 프로세스가 산 세션이다(pid), 소켓은 위 대역
        reg = tmp_path / "sessions"
        reg.mkdir(exist_ok=True)
        (reg / "e2e.json").write_text(json.dumps({
            "pid": os.getpid(), "sessionId": SID, "jobId": BG, "status": "busy",
            "messagingSocketPath": sock.path}), encoding="utf-8")
        rows = sessguard.registry_rows()
        assert [(r["bg"], r["sid"], r["sock"]) for r in rows] == [(BG, SID, sock.path)]

        # ① 팀 조건 개인 이슈에 산 세션이 묶였다
        old, _ = _piled(conn)
        tracker.add_session(conn, old, "t", claude_sid=SID, bg_id=BG, model="opus", effort="high")

        with LiveConsole() as c:
            # ② 세션이 올리기 결정을 올린다
            code, _h, page = c.request("POST", f"/issues/{old}/promote-ask",
                                       headers=_hdrs("cli:issue-promote-ask", BG), body=_form())
            assert code == 200 and page.startswith(f"asked #{old}."), page
            did = _ask_did(conn, old)

            # ③ 같은 세션 출처의 직접 올리기는 거절
            code, _h, page = c.request("POST", f"/issues/{old}/promote",
                                       headers=_hdrs("cli:issue-promote", BG), body=_form(confirm="1"))
            assert code == 400 and "세션은 올리지 못한다" in page, (code, page)
            assert teampromote._sealed_id(conn, old) is None

            # ④ 사람이 화면에서 첫 보기(「올린다」)로 답한다
            code, _loc, _p = c.post(f"/decisions/{did}/answer", {"opt": str(teampromote.ASK_YES)}, token=TOKEN)
            assert code == 302
            new = teampromote._sealed_id(conn, old)
            assert new is not None and new != old
            assert tracker.get(conn, new) is not None
            assert tracker.get(conn, new)["assignee"] == teamsync.login(conn)

            # ⑤ 산 세션 소켓이 새 번호 안내를 받았다
            notes = sock.texts()
            assert any(f"팀 이슈 #{new}" in t and f"commit-renumber {old} {new}" in t and "{wd_" not in t
                       for t in notes), notes

            # ⑥ 옛 번호로 친 CLI 쓰기가 새 번호로 넘어간다
            code, hdrs, _p = c.request("POST", f"/issues/{old}/log", headers=_hdrs("cli:issue-log", BG),
                                       body=_form(text="옛 번호로 친 줄"))
            assert code == 302
            assert hdrs.get(sealfwd.FORWARD_HEADER.lower()) == f"{old}>{new}"
            assert "옛 번호로 친 줄" in [r["text"] for r in tracker.logs(conn, new)]
            assert "옛 번호로 친 줄" not in [r["text"] for r in tracker.logs(conn, old)]

        # ⑦ 새 번호에도 그 세션이 산 채로 묶여 있다
        assert [s["bg"] for s in sessguard.live_bound(conn, new, sessguard.registry_rows())] == [BG]

        # ⑧ 서버로는 세션 묶음이 가지 않는다
        tables = _srv_tables(srv)
        # 서버 DB 는 콘솔 스키마를 같이 만들어 `issue_session` 표 자체는 있을 수 있다 — 비어 있어야 한다(로컬 표는 안 간다)
        assert "issue" in tables, tables
        for t in ("issue_session", "issue_session_chat"):
            if t in tables:
                assert _srv_count(srv, f"SELECT COUNT(*) FROM {t}") == 0, t
    finally:
        conn.close()
