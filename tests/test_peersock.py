"""세션 수신 소켓(이슈 #807 spec F1) — 레지스트리 조회·프레임·전송."""
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading

import pytest

import peersock
import sessguard

SID = "11111111-2222-4333-8444-555555555555"


@pytest.fixture
def sockdir():
    """소켓 자리 — AF_UNIX 경로 상한(108B) 안의 짧은 디렉터리. tmp_path 는 xdist 의 `popen-gwN/` 과
    노트북 게이트의 긴 TMPDIR 이 겹치면 상한을 넘는다(2026-10-15 노트북 실측)."""
    d = tempfile.mkdtemp(prefix="ps")
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _reg(tmp_path, monkeypatch, rows):
    d = tmp_path / "sessions"
    d.mkdir(exist_ok=True)
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(d))
    for pid, body in rows:
        (d / f"{pid}.json").write_text(body if isinstance(body, str) else json.dumps(body))
    return d


def test_lookup_finds_the_row_by_session_id(tmp_path, monkeypatch):
    me = os.getpid()
    _reg(tmp_path, monkeypatch, [
        (10, {"pid": me, "sessionId": "other", "messagingSocketPath": "/x/10.sock"}),
        (11, {"pid": me, "sessionId": SID, "messagingSocketPath": "/x/11.sock", "procStart": sessguard.proc_start(me),
              "status": "idle", "cwd": "/tmp/w", "name": "t"})])
    assert peersock.lookup(SID) == {"pid": me, "sock": "/x/11.sock", "status": "idle",
                                    "cwd": "/tmp/w", "name": "t"}
    assert peersock.lookup("no-such") is None


def test_lookup_skips_a_session_whose_process_is_gone(tmp_path, monkeypatch):
    """강제로 끝난 세션은 등록부 파일과 소켓 파일이 남는다 — 산 것으로 읽으면 이어 띄우지 못하고 늘 실패한다(이슈 #20544)."""
    dead = subprocess.Popen(["true"])
    dead.wait()
    row = {"pid": dead.pid, "sessionId": SID, "messagingSocketPath": "/x/11.sock"}
    _reg(tmp_path, monkeypatch, [(11, row)])
    assert peersock.lookup(SID) is None
    _reg(tmp_path, monkeypatch, [(11, {**row, "pid": os.getpid(), "procStart": "1"})])     # 번호를 물려받은 남의 프로세스
    assert peersock.lookup(SID) is None


def test_lookup_skips_broken_and_keyless_files(tmp_path, monkeypatch):
    _reg(tmp_path, monkeypatch, [(1, "{not json"), (2, {"sessionId": SID})])
    assert peersock.lookup(SID) is None            # 소켓 경로 없는 행은 못 쓴다


def test_lookup_missing_dir_is_none_but_unreadable_dir_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(tmp_path / "none"))
    assert peersock.lookup(SID) is None
    f = tmp_path / "file-not-dir"
    f.write_text("x")
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(f))
    with pytest.raises(peersock.RegistryError):
        peersock.lookup(SID)


def test_frame_is_one_json_line_with_newlines_inside(tmp_path):
    b = peersock.frame("첫 줄\n둘째 줄")
    assert b.endswith(b"\n") and b.count(b"\n") == 1
    assert json.loads(b) == {"type": "user", "message": {"role": "user", "content": "첫 줄\n둘째 줄"}}


def _server(path, got):
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(1)

    def run():
        c, _ = srv.accept()
        f = c.makefile("rb")
        got.append(f.readline())
        c.close()
        srv.close()
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def test_post_round_trip(sockdir):
    path = os.path.join(sockdir, "s.sock")
    got = []
    t = _server(path, got)
    peersock.post(path, "안녕")
    t.join(3)
    assert json.loads(got[0])["message"]["content"] == "안녕"


def test_post_refused_raises(sockdir):
    path = os.path.join(sockdir, "gone.sock")
    with pytest.raises(peersock.PeerError):
        peersock.post(path, "x")                     # 파일 없음
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.close()                                      # 파일은 남고 아무도 듣지 않는다
    with pytest.raises(peersock.PeerError) as e:
        peersock.post(path, "x")
    assert "refused" in str(e.value).lower() or "연결" in str(e.value)
