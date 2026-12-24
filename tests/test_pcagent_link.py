"""작업자 쪽 다리 `pcagent link`(이슈 #20676 판 2) — 받을 다리만 받나, 제 것만 걷나, 관제소 PC 가 말없이 죽으면 스스로 끝내나.

ssh 와 sshd 는 가짜다(`link_fake`). 진짜 ssh 로는 `test_pclink.py` 의 끝에서 한 번 잇는다."""
import hashlib
import json
import os
import socket
import subprocess
import sys

import pytest

import owner
import pcagent
from link_fake import WD, Far, ask, wait

N1, N2 = "0a0a0a0a", "0b0b0b0b"


@pytest.fixture
def far():
    f = Far()
    yield f
    f.close()


class Side:
    """관제소 PC 가 보는 짝 하나 — 줄로 주고받는다."""

    def __init__(self, far, gen=3, nonce=N1, loopback=False, forced=True, sock=True):
        self.far, self.root = far, far.far
        run = os.path.join(self.root, "run")
        words = f"link {gen} {nonce}" + (" loopback" if loopback else "")
        env = far.env(SSH_CONNECTION="x")
        env["WATCHDOG_HOME"] = self.root
        if forced:
            env["SSH_ORIGINAL_COMMAND"] = words
        if sock and not os.path.exists(run):
            os.mkdir(run, 0o700)
        self.p = far.spawn([os.path.join(far.bin, "sshd-session"), os.path.join(run, f"db.{nonce}.sock") if sock else "-",
                            os.path.join(far.home, "run", "door.sock"),
                            f"{sys.executable} {WD}/pcagent.py {words}"], env=env)

    def say(self, row, tail=b""):
        self.p.stdin.write(json.dumps(row).encode() + b"\n" + tail)
        self.p.stdin.flush()

    def hear(self, *keys):
        """그 칸이 든 다음 줄. 맥박은 넘긴다."""
        for ln in self.p.stdout:
            row = json.loads(ln)
            if "pulse" not in row or "pulse" in keys:
                return row
        return None


def files(far):
    return sorted(os.listdir(os.path.join(far.far, "run")))


def test_takes_the_link_and_clears_it_on_eof(far):
    far.owner(far.far, False, 3)
    far.door()
    s = Side(far)
    assert s.hear() == {"ok": True, "link": 1, "gen": 3, "version": pcagent.AGENT_VERSION}
    run = os.path.join(far.far, "run")
    assert os.readlink(os.path.join(run, "db.sock")) == f"db.{N1}.sock" and os.stat(run).st_mode & 0o777 == 0o700
    assert ask(far.far) == b"PING"
    assert s.hear("pulse")["pulse"] == 1
    s.p.stdin.close()
    assert s.hear()["end"] == "eof"
    assert s.p.wait(10) != 0                    # sshd 를 끝냈다 — 넘겨받은 연결이 함께 닫힌다
    assert files(far) == ["link-gen", "link.lock"]
    wait(lambda: not far.living())


def test_silence_ends_the_ssh_session(far):
    """관제소 PC 가 말없이 죽으면 표준 입력은 안 닫힌다. 문의 답을 기다리던 프로그램이 풀려야 한다."""
    far.owner(far.far, False, 3)
    s = Side(far)
    s.hear()
    with socket.socket(socket.AF_UNIX) as c:
        c.connect(os.path.join(far.far, "run", "db.sock"))
        c.settimeout(10)
        assert s.hear()["end"] == "quiet"
        assert c.recv(1) == b""
    assert s.p.wait(10) != 0 and "db.sock" not in files(far)


def test_pulses_keep_it_alive(far):
    far.owner(far.far, False, 3)
    s = Side(far)
    s.hear()
    for n in range(20):                         # 침묵의 상한 3초를 넘겨 이어진다
        s.say({"pulse": n})
        s.hear("pulse")
    assert "db.sock" in files(far) and s.hear("pulse")["pulse"] > 15


@pytest.mark.parametrize("here,gen,loopback,code", [
    (None, 0, False, "no-owner"), (True, 3, False, "is-owner"), (False, 4, False, "stale-gen"), ("깨짐", 0, False, "bad-owner"),
    (False, 3, True, "not-owner"), (True, 4, True, "stale-gen"), ("깨짐", 0, True, "bad-owner")])
def test_refuses_and_leaves_no_socket(far, here, gen, loopback, code):
    if here == "깨짐":
        with open(os.path.join(far.far, "owner.json"), "w", encoding="utf-8") as f:
            f.write("{")
    elif here is not None:
        far.owner(far.far, here, gen)
    s = Side(far, loopback=loopback, forced=not loopback)
    got = s.hear()
    assert got["ok"] is False and got["code"] == code and got["reason"]
    s.p.wait(10)
    assert files(far) == []


@pytest.mark.parametrize("here", [None, True])
def test_loopback_is_for_the_owner_pc(far, here):
    if here:
        far.owner(far.far, True, 3)
    s = Side(far, loopback=True, forced=False)
    assert s.hear()["ok"] is True and "link-gen" not in files(far)


def test_no_socket_makes_the_folder(far):
    """소켓 없이 부르면 `run/` 을 만들고 까닭을 말한다 — 다리가 처음 잇는 PC 에서 이 길을 쓴다."""
    far.owner(far.far, False, 3)
    s = Side(far, sock=False)
    assert s.hear()["code"] == "no-socket"
    assert os.stat(os.path.join(far.far, "run")).st_mode & 0o777 == 0o700


@pytest.mark.parametrize("which", ["root", "run"])
def test_symlinked_folders_are_refused(far, which):
    far.owner(far.far, False, 3)
    away = os.path.join(far.d, "away")
    if which == "run":
        os.mkdir(away, 0o700)
        os.symlink(away, os.path.join(far.far, "run"))
    else:
        os.rename(far.far, away)
        os.symlink(away, far.far)
    s = Side(far)
    assert s.hear()["code"] == "bad-place"
    s.p.wait(10)
    assert not os.path.lexists(os.path.join(far.far, "run", "db.sock"))


def test_the_new_link_takes_over_and_the_old_one_leaves_it(far):
    far.owner(far.far, False, 3)
    far.door()
    os.mkdir(os.path.join(far.far, "run"), 0o700)
    with socket.socket(socket.AF_UNIX) as dead:     # 끊긴 ssh 가 남긴 것
        dead.bind(os.path.join(far.far, "run", "db.dddddddd.sock"))
    open(os.path.join(far.far, "run", "db.eeeeeeee.sock"), "w").close()     # 소켓이 아닌 파일은 남의 것이다
    old = Side(far)
    old.hear()
    assert "db.dddddddd.sock" not in files(far) and "db.eeeeeeee.sock" in files(far)
    new = Side(far, nonce=N2)
    assert new.hear()["ok"] is True
    assert f"db.{N1}.sock" not in files(far)
    old.p.stdin.close()
    assert old.hear()["end"] == "eof"
    assert os.readlink(os.path.join(far.far, "run", "db.sock")) == f"db.{N2}.sock" and ask(far.far) == b"PING"


def test_a_bigger_number_ends_the_old_link_and_is_remembered(far):
    """주인 파일이 아직 3 이어도 5 의 관제소를 받은 PC 는 4 를 받지 않는다 — 되살아난 옛 관제소다."""
    far.owner(far.far, False, 3)
    old = Side(far, gen=3)
    old.hear()
    new = Side(far, gen=5, nonce=N2)
    new.hear()
    assert old.hear()["end"] == "stale-gen"
    again = Side(far, gen=4, nonce="0c0c0c0c")
    assert again.hear()["code"] == "stale-gen"
    assert os.readlink(os.path.join(far.far, "run", "db.sock")) == f"db.{N2}.sock"


def test_unknown_blob_is_drained_and_refused(far):
    far.owner(far.far, False, 3)
    s = Side(far)
    s.hear()
    data = b'{"end": 1}\n' * 30000              # 바이트가 말로 읽히면 안 된다
    s.say({"blob": "nope", "len": len(data), "sha256": hashlib.sha256(data).hexdigest()}, data)
    assert s.hear() == {"blob": "nope", "ok": False, "code": "unknown-blob"}
    s.say({"new-word": 1})                      # 모르는 말은 넘긴다
    s.say({"blob": "nope", "len": 0, "sha256": ""})
    assert s.hear()["code"] == "unknown-blob"
    s.say({"blob": "../x", "len": 0})
    assert s.hear()["end"] == "bad-frame"


def test_known_blob_is_checked_and_handed_over():
    f = Far(more="def put(run, data, loopback):\n    open(os.path.join(run, 'got'), 'wb').write(data)\npcagent.LINK_BLOBS['x.db'] = put")
    try:
        f.owner(f.far, False, 3)
        s = Side(f)
        s.hear()
        s.say({"blob": "x.db", "len": 3, "sha256": "0" * 64}, b"abc")
        assert s.hear() == {"blob": "x.db", "ok": False, "code": "bad-digest"}
        s.say({"blob": "x.db", "len": 3, "sha256": hashlib.sha256(b"abc").hexdigest()}, b"abc")
        assert s.hear() == {"blob": "x.db", "ok": True}
        with open(os.path.join(f.far, "run", "got"), "rb") as fh:
            assert fh.read() == b"abc"
    finally:
        f.close()


@pytest.mark.parametrize("bad", [b"x\n", b"[]\n", b'{"len": -1}\n', b'{"len": true}\n', b'{"len": 99999999999}\n', b"a" * 5000])
def test_bad_frames(bad):
    with pytest.raises(pcagent.Refusal) as e:
        list(pcagent._Frames().feed(bad))
    assert e.value.code == "bad-frame"


def test_frames_come_in_any_pieces():
    raw = b'{"pulse": 1}\n{"blob": "a", "len": 4}\n\n{}\n{"pulse": 2}\n'
    f, got = pcagent._Frames(), []
    for i in range(len(raw)):
        got += f.feed(raw[i:i + 1])
    assert got == list(pcagent._Frames().feed(raw)) == [({"pulse": 1}, b""), ({"blob": "a", "len": 4}, b"\n{}\n"), ({"pulse": 2}, b"")]


@pytest.mark.parametrize("words", ["link", "link 1", "link 01 " + N1, "link -1 " + N1, "link 1 ../../x", "link 1 0a0a", "link 1 " + N1 + " x",
                                   "link 1 " + N1 + " loopback y", "link 1 " + N1.upper(), "link ١ " + N1])
def test_arguments_are_strict(words):
    with pytest.raises(pcagent.Refusal):
        pcagent.parse_ssh(words)


@pytest.mark.parametrize("env,words", [({}, ["1", N1]), ({"SSH_CONNECTION": "x", "SSH_TTY": "/dev/pts/1"}, ["1", N1]),
                                       ({"SSH_CONNECTION": "x", "SSH_ORIGINAL_COMMAND": "…"}, ["1", N1, "loopback"])])
def test_only_the_bridge_calls_it(env, words, far):
    got, rc = pcagent._do("link", words, dict(env, WATCHDOG_HOME=far.far), sys.stdin, sys.stdout)
    assert rc == 1 and got["code"] == "bad-request"


@pytest.mark.parametrize("text", [None, '{"here": true, "gen": 2, "owner": "a"}', '{"here": false, "gen": 0, "owner": ""}', "{", "[]",
                                  '{"here": 1, "gen": 2, "owner": "a"}', '{"here": true, "gen": true, "owner": "a"}',
                                  '{"here": true, "gen": -1, "owner": "a"}', '{"here": true, "gen": 2}', "링크"])
def test_reads_the_owner_file_like_the_console(text, tmp_path):
    p = tmp_path / "owner.json"
    if text == "링크":
        p.symlink_to(tmp_path / "없음")
    elif text is not None:
        p.write_text(text, encoding="utf-8")
    want = owner.state(str(tmp_path))
    try:
        got = pcagent._link_owner(str(tmp_path)) or (True, 0)
    except pcagent.Refusal as e:
        assert e.code == "bad-owner" and want.error
    else:
        assert not want.error and got == (want.here, want.gen)


def test_end_session_never_touches_another_process():
    p = subprocess.Popen(["sleep", "60"])
    try:
        pid, born = p.pid, pcagent._who(p.pid)[2]
        pcagent.end_session((pid, born))        # 이름이 sshd 가 아니다
        pcagent.end_session((pid, "1"))
        pcagent.end_session(None)
        assert p.poll() is None
    finally:
        p.kill()
        p.wait()
