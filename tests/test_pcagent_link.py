"""작업자 쪽 다리 `pcagent link`(이슈 #20676 판 2) — 받을 다리만 받나, 제 것만 걷나, 관제소 PC 가 말없이 죽으면 스스로 끝내나.

ssh 와 sshd 는 가짜다(`link_fake`). 진짜 ssh 로는 `test_pclink.py` 의 끝에서 한 번 잇는다."""
import hashlib
import json
import os
import socket
import signal
import subprocess
import sys
import time

import pytest

import owner
import pcagent
from link_fake import CODE, WD, Far, ask, wait

N1, N2 = "0a0a0a0a", "0b0b0b0b"


@pytest.fixture
def far():
    f = Far()
    yield f
    f.close()


class Side:
    """관제소 PC 가 보는 짝 하나 — 줄로 주고받는다."""

    def __init__(self, far, gen=3, nonce=N1, loopback=False, forced=True, sock=True, feed=""):
        self.far, self.root = far, far.far
        run = os.path.join(self.root, "run")
        words = f"link {gen} {nonce}" + (" loopback" if loopback else "") + (f" feed={feed}" if feed else "")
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

    def frame(self):
        """다음 말과 뒤의 바이트, 맥박까지."""
        row = json.loads(self.p.stdout.readline())
        return row, self.p.stdout.read(row.get("len", 0))

    def feed(self, *kinds):
        """그 갈래의 다음 거울 말."""
        while True:
            head, data = self.frame()
            if head.get("feed") in kinds:
                return head, data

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


@pytest.mark.parametrize("bad", [b"x\n", b"[]\n", b'{"len": -1}\n', b'{"len": true}\n', b'{"len": 99999999999}\n', b"a" * 70000])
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
                                   "link 1 " + N1 + " loopback y", "link 1 " + N1 + " feed=", "link 1 " + N1 + " feed=../x",
                                   "link 1 " + N1 + " feed=W1", "link 1 " + N1 + " feed=w1 loopback", "link 1 " + N1 + " feed=w1 feed=w2", "link 1 " + N1.upper(), "link ١ " + N1])
def test_arguments_are_strict(words):
    with pytest.raises(pcagent.Refusal):
        pcagent.parse_ssh(words)


@pytest.mark.parametrize("env,words", [({}, ["1", N1]), ({"SSH_CONNECTION": "x", "SSH_TTY": "/dev/pts/1"}, ["1", N1]),
                                       ({"SSH_CONNECTION": "x", "SSH_ORIGINAL_COMMAND": "…"}, ["1", N1, "loopback"]),
                                       ({"SSH_CONNECTION": "x", "SSH_ORIGINAL_COMMAND": "…"}, ["1", N1, "loopback", "feed=loopback"])])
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


# ── 거울 나르기 ───────────────────────────────────────────────────────────

@pytest.fixture
def fed():
    f = Far(more=CODE)
    f.owner(f.far, False, 3)
    yield f
    f.close()


def gone(pid):
    return wait(lambda: pcagent._who(pid) is None or "zombie" in open(f"/proc/{pid}/status").read())


def rss(pid):
    with open(f"/proc/{pid}/status") as f:
        return int(next(x for x in f if x.startswith("VmRSS")).split()[1])


def test_no_feed_word_starts_nothing(fed):
    """옛 관제소. 코드가 곁에 있어도 자식이 없고 오가는 말이 판 8 과 같다."""
    fed.feeder("send({'feed': 'live'}, b'{}')")
    s = Side(fed)
    assert s.hear()["ok"] is True
    seen = [s.frame()[0] for _ in range(5)]
    assert all(set(x) == {"pulse"} for x in seen) and fed.fed("pids") == []


@pytest.mark.parametrize("loopback", [False, True])
def test_the_feeder_talks_through_the_link(fed, loopback):
    if loopback:
        fed.owner(fed.far, True, 3)
    data = bytes(range(256)) * 100 + b'\n{"end": "x"}\n'
    fed.feeder(f"send({{'feed': 'live'}}, b'{{}}'); send({{'feed': 'add', 'f': 'projects/가/a.jsonl', 'at': 0}}, {data!r}); send({{'feed': 'ask', 'f': 'x'}})")
    s = Side(fed, loopback=loopback, forced=not loopback, feed="w1")
    assert s.hear()["ok"] is True
    assert s.feed("up", "live") == ({"feed": "up", "n": 1}, b"")
    assert s.feed("live", "add", "ask") == ({"feed": "live", "len": 2}, b"{}")
    assert s.feed("live", "add", "ask") == ({"feed": "add", "f": "projects/가/a.jsonl", "at": 0, "len": len(data)}, data)
    assert s.feed("live", "add", "ask") == ({"feed": "ask", "f": "x"}, b"")
    assert fed.fed("args") == [["--pc", "w1"] + (["--loopback"] if loopback else [])]
    s.say({"feed": "ack", "n": 99})             # 앞 feeder 의 답일 수 있다
    s.say({"feed": "up", "n": 2})
    s.say({"feed": "ack", "n": 98})
    s.say({"feed": "up", "n": 1})
    s.say({"feed": "at", "f": "projects/가/a.jsonl", "size": 3, "tail": ""})
    s.say({"feed": "ack", "n": 5})
    wait(lambda: len(fed.fed("heard")) == 2)
    assert fed.fed("heard") == [{"feed": "at", "f": "projects/가/a.jsonl", "size": 3, "tail": ""}, {"feed": "ack", "n": 5}]
    s.p.stdin.close()
    assert s.hear("end")["end"] == "eof"
    gone(fed.fed("pids")[0])


def test_a_dead_feeder_comes_back_and_the_link_stays(fed):
    """까닭에는 오류의 이름과 자리만 — 오류의 글에는 대화가 섞일 수 있다."""
    fed.feeder("send({'feed': 'live'}, b'{}')\nif len(open(os.path.join(D, 'pids')).readlines()) < 3: raise ValueError('sk-ant-SECRET 비밀')")
    s = Side(fed, feed="w1")
    said = [s.feed("up", "down")[0] for _ in range(5)]
    assert [x["feed"] for x in said] == ["up", "down"] * 2 + ["up"] and [x["n"] for x in said[::2]] == [1, 2, 3]
    assert said[1]["why"].startswith("feeder 가 끝났다(종료 코드 1, ValueError, ") and "SECRET" not in json.dumps(said, ensure_ascii=False)
    assert s.feed("live")[1] == b"{}" and "db.sock" in files(fed)
    s.say({"feed": "up", "n": 1})               # 늦게 온 앞 feeder 의 답
    s.say({"feed": "ack", "n": 500})
    s.say({"feed": "up", "n": 3})
    s.say({"feed": "ack", "n": 2})
    wait(lambda: fed.fed("heard"))
    assert fed.fed("heard") == [{"feed": "ack", "n": 2}]


def test_restarts_wait_longer_each_time(monkeypatch):
    f = pcagent._Feed("w1", False, type("Out", (), {"say": lambda *a: None})())
    gaps = []
    for _ in range(7):
        t = time.monotonic()
        f._down("x")
        gaps.append(round(f.due - t))
    assert gaps == [1, 2, 4, 8, 16, 30, 30]


@pytest.mark.parametrize("bad", ["send({'end': 'eof'})", "send({'feed': 'up', 'n': 7})", "send({'feed': 'down', 'why': 'x'})", "print('안녕', flush=True)",
                                 "sys.stdout.buffer.write(json.dumps({'feed': 'ask', 'f': '가' * 20000}, ensure_ascii=False).encode() + b'\\n'); sys.stdout.flush()",
                                 "send({'feed': 'ask', 'f': [[]]})", "send({'feed': 'ask', 'n': 1 << 70})", "print('x' * 70000, flush=True)",
                                 "send({'feed': 'live', 'len': 1 << 40})"])
def test_bad_words_end_the_feeder_only(fed, bad):
    fed.feeder(bad)
    s = Side(fed, feed="w1")
    got = [s.feed("up", "down")[0] for _ in range(3)]
    assert [x.get("n") for x in got] == [1, None, 2] and "말이 틀렸다" in got[1]["why"]
    assert "db.sock" in files(fed)


def test_no_code_is_said_and_picked_up_when_it_comes(fed):
    s = Side(fed, feed="w1")
    assert "관제소 코드" in s.feed("up", "down")[0]["why"]
    fed.feeder()
    assert s.feed("up")[0]["n"] == 1


FLOOD = "for i in range({n}):\n    send({{'feed': 'add', 'f': 'projects/p/a.jsonl', 'at': i * 65536}}, b'x' * 65536)\n    note('wrote', str(i))\n"


def test_an_unread_link_does_not_grow(fed):
    """관제소가 안 읽는다(맥박은 보낸다). 자식이 관에서 기다리고 짝의 메모리는 그대로다."""
    fed.feeder(FLOOD.format(n=2000))            # 125MB
    s = Side(fed, feed="w1")
    s.hear()
    [pid] = fed.agents()
    before, wrote = rss(pid), -1
    until = time.monotonic() + 4
    while time.monotonic() < until:
        s.say({"pulse": 1})
        time.sleep(0.2)
        wrote = len(fed.fed("wrote"))
    assert 0 < wrote < 20 and rss(pid) - before < 3000
    n = 0
    while n < 2000:                             # 다시 읽으면 남김없이 온다
        s.say({"pulse": 1})
        assert s.feed("add")[0]["at"] == n * 65536
        n += 1


def test_pulses_and_answers_overtake_the_flood(fed):
    fed.feeder(FLOOD.format(n=80))              # 5MB
    s = Side(fed, feed="w1")
    s.feed("add")
    s.say({"blob": "nope", "len": 3, "sha256": ""}, b"abc")
    after = 1                                   # 답 앞에 온 거울 조각 — 이미 관에 든 것(64KB)과 나가던 말뿐이다
    pulses = []
    until = time.monotonic() + 60
    while after < 80 and time.monotonic() < until:
        head, _ = s.frame()
        if head.get("feed") == "add":
            after += 1
            time.sleep(0.02)                    # 초당 3MB 로 읽는 관제소 — 다 받는 데 1.6초
        elif "blob" in head:
            answered = after
        elif "pulse" in head:
            pulses.append(time.monotonic())
    assert answered <= 8 and max(b - a for a, b in zip(pulses, pulses[1:])) < 0.6


STUCK = "import signal\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nsend({'feed': 'live'}, b'{}')\nwhile True: time.sleep(1)\n"


@pytest.mark.parametrize("how", ["eof", "kill", "term"])
def test_no_orphan_feeder(fed, how):
    """표준 입력을 안 보는(멎은) feeder 도 짝과 함께 없어진다."""
    fed.feeder(STUCK)
    s = Side(fed, feed="w1")
    s.feed("live")
    [pid], [agent] = fed.fed("pids"), fed.agents()
    if how == "eof":
        s.p.stdin.close()
    else:
        os.kill(agent, signal.SIGKILL if how == "kill" else signal.SIGTERM)
    gone(pid)
    s.p.wait(10)
    if how != "kill":
        assert "db.sock" not in files(fed)


def test_a_feeder_that_reads_no_answers_is_replaced(fed):
    fed.feeder(STUCK)
    s = Side(fed, feed="w1")
    s.feed("live")
    s.say({"feed": "up", "n": 1})
    row = {"feed": "at", "f": "x" * 1000, "size": 0, "tail": ""}
    for _ in range(1300):
        s.say(row)
    got = s.feed("down", "up")[0]
    assert "안 읽어" in got["why"] and s.feed("up")[0]["n"] == 2
    pid = fed.fed("pids")[0]
    wait(lambda: s.say({"pulse": 1}) or pcagent._who(pid) is None)
    assert "db.sock" in files(fed)                      # 다리가 끝나며 함께 죽은 것이 아니다


@pytest.mark.parametrize("how", ["", "send({'feed': 'live'}, b'{}')", "sys.stdout.write('{\"feed\": \"li'); sys.stdout.flush()"])
def test_a_stopped_feeder_is_replaced(fed, how, monkeypatch):
    """산 채로 멎은 feeder. SIGTERM 은 멎은 프로세스에 안 닿는다."""
    monkeypatch.setenv("FEED_QUIET", "2")
    fed.feeder("if len(open(os.path.join(D, 'pids')).readlines()) == 1:\n    " + how + "\n    os.kill(os.getpid(), 19)\n"
               "while True: send({'feed': 'live'}, b'{}'); time.sleep(0.1)\n")
    s = Side(fed, feed="w1")
    pid = None

    def on(kind):
        while True:
            s.say({"pulse": 1})
            head = s.frame()[0]
            if head.get("feed") == kind:
                return head
            assert time.monotonic() < end
    end = time.monotonic() + 30
    assert on("up")["n"] == 1 and "말이 없어" in on("down")["why"] and on("up")["n"] == 2
    pid = fed.fed("pids")[0]
    assert pcagent._who(pid) is None
    until = time.monotonic() + 2                # 새것은 멀쩡하니 안 건드린다
    while time.monotonic() < until:
        on("live")
    assert len(fed.fed("pids")) == 2 and "db.sock" in files(fed)


def test_waiting_for_the_console_is_not_silence(fed, monkeypatch):
    """관제소가 안 읽어 짝이 자식의 말을 안 읽는 동안은 자식이 조용한 것이 아니다."""
    monkeypatch.setenv("FEED_QUIET", "2")
    fed.feeder(FLOOD.format(n=100) + "while True: send({'feed': 'live'}, b'{}'); time.sleep(0.1)\n")
    s = Side(fed, feed="w1")
    s.hear()
    for _ in range(20):
        s.say({"pulse": 1})
        time.sleep(0.2)
    assert len(fed.fed("wrote")) < 20
    for n in range(100):
        assert s.feed("add", "down")[0].get("at") == n * 65536
    assert len(fed.fed("pids")) == 1


def test_silence_is_counted_by_turns_not_by_the_clock(monkeypatch):
    """짝이 통째로 멎었다 깨면 시계만 뛴다. 그 틈은 맥박 하나로만 친다."""
    f = pcagent._Feed("w1", False, type("Out", (), {"say": lambda *a: None, "forget": lambda *a: None, "size": 0})())
    f.p = type("P", (), {"poll": lambda *a: None, "stdin": None, "stdout": 1, "stderr": type("E", (), {"closed": True})})()
    over = []
    monkeypatch.setattr(f, "_over", over.append)
    f.turn(100.0)
    f.watch()
    f.turn(100000.0)
    assert not over
    for i in range(1, 6):
        f.watch()
        f.turn(100000.0 + 5 * i)
    assert len(over) == 1
    f.quiet = 0
    f.out.size = pcagent.LINK_OUT_MAX
    for i in range(6, 60):
        f.watch()
        f.turn(100000.0 + 5 * i)
    assert len(over) == 1


def test_where_the_code_is(tmp_path, monkeypatch):
    assert pcagent.feed_code(str(tmp_path)) == WD
    here = tmp_path / "pc"
    here.mkdir()
    monkeypatch.setattr(pcagent, "__file__", str(here / "pcagent.py"))
    assert pcagent.feed_code(str(tmp_path)) == ""
    (tmp_path / "v1").mkdir()
    (tmp_path / "code").symlink_to(tmp_path / "v1")
    (tmp_path / "v1" / "feeder.py").touch()
    assert pcagent.feed_code(str(tmp_path)) == str(tmp_path / "code")


@pytest.mark.parametrize("text,want", [
    ("", ""), ("sk-ant-SECRET", ""), ("ValueError: 앞줄이 없다", ""),
    ('  File "/a/b c/feeder.py", line 7, in x\nKeyError: \'비밀\'\nAbcTOKEN', "KeyError, feeder.py:7"),
    ('  File "/a/x.py", line 7\nModuleNotFoundError: No module named \'a.b\'', "ModuleNotFoundError a.b, x.py:7")])
def test_the_reason_has_no_text_of_the_error(text, want):
    assert pcagent._err_brief(text) == want
