"""작업자 쪽 다리 `pcagent link`(이슈 #20676 판 2) — 받을 다리만 받나, 제 것만 걷나, 관제소 PC 가 말없이 죽으면 스스로 끝내나.

ssh 와 sshd 는 가짜다(`link_fake`). 진짜 ssh 로는 `test_pclink.py` 의 끝에서 한 번 잇는다."""
import contextlib
import hashlib
import json
import os
import socket
import signal
import subprocess
import sys
import time

import pytest

import errand
import owner
import pcagent
from link_fake import CODE, FEEDER, PLACED, WD, Far, ask, wait
from test_work_permit import _boot, _load, _up

N1, N2 = "0a0a0a0a", "0b0b0b0b"
CALM = {"LINK_QUIET_S": 20}         # `Side` 는 맥박을 스스로 안 보낸다. 침묵을 재는 시험이 아니면 느린 PC 에서 짝이 먼저 끊지 않게 한다


@pytest.fixture
def far():
    f = Far()
    yield f
    f.close()


class Side:
    """관제소 PC 가 보는 짝 하나 — 줄로 주고받는다."""

    def __init__(self, far, gen=3, nonce=N1, loopback=False, forced=True, sock=True, feed="", errand="", console=None, preview=False):
        """`preview` 는 화면 미리보기의 소켓까지, `console` 은 콘솔의 소켓까지 넘기나 — 기본은 진짜 다리의 꼴이다(부탁을 나르는 작업자에게만)."""
        self.far, self.root = far, far.far
        run = os.path.join(self.root, "run")
        words = f"link {gen} {nonce}" + (" loopback" if loopback else "") + (f" feed={feed}" if feed else "") + (f" errand={errand}" if errand else "")
        env = far.env(SSH_CONNECTION="x")
        env.update(WATCHDOG_HOME=self.root, HOME=far.pchome)
        if forced:
            env["SSH_ORIGINAL_COMMAND"] = words
        if sock and not os.path.exists(run):
            os.mkdir(run, 0o700)
        kinds = ["db"] * sock + ["preview"] * preview + ["console"] * (sock and bool(errand) and not loopback if console is None else console)
        pairs = [x for k in kinds for x in (os.path.join(run, f"{k}.{nonce}.sock"), os.path.join(far.home, "run", "door.sock"))]
        self.p = far.spawn([os.path.join(far.bin, "sshd-session"), f"{sys.executable} {WD}/pcagent.py {words}", *pairs], env=env)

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

    def errand(self, *kinds):
        """그 갈래의 다음 부탁 말."""
        while True:
            head, data = self.frame()
            if head.get("errand") in kinds:
                return head, data

    def permit(self):
        """다음 허가 물음의 번호."""
        while True:
            head, _ = self.frame()
            if "permit" in head:
                return head["permit"]

    def hear(self, *keys):
        """그 칸이 든 다음 줄. 맥박과 허가 물음은 넘긴다."""
        for ln in self.p.stdout:
            row = json.loads(ln)
            if not {"pulse", "permit"} & set(row) or "pulse" in row and "pulse" in keys:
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
                                   "link 1 " + N1 + " feed=W1", "link 1 " + N1 + " feed=w1 loopback", "link 1 " + N1 + " feed=w1 feed=w2",
                                   "link 1 " + N1 + " errand", "link 1 " + N1 + " errand=", "link 1 " + N1 + " errand=../x", "link 1 " + N1 + " errand=w1 feed=w1",
                                   "link 1 " + N1 + " errand=w1 errand=w1", "link 1 " + N1 + " errand=w1 loopback", "link 1 " + N1 + " loopback feed=w1 errand=w1 x", "link 1 " + N1.upper(), "link ١ " + N1])
def test_arguments_are_strict(words):
    with pytest.raises(pcagent.Refusal):
        pcagent.parse_ssh(words)


@pytest.mark.parametrize("env,words", [({}, ["1", N1]), ({"SSH_CONNECTION": "x", "SSH_TTY": "/dev/pts/1"}, ["1", N1]),
                                       ({"SSH_CONNECTION": "x", "SSH_ORIGINAL_COMMAND": "…"}, ["1", N1, "loopback"]),
                                       ({"SSH_CONNECTION": "x", "SSH_ORIGINAL_COMMAND": "…"}, ["1", N1, "loopback", "feed=loopback"]),
                                       ({"SSH_CONNECTION": "x", "SSH_ORIGINAL_COMMAND": "…"}, ["1", N1, "loopback", "errand=loopback"])])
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
    f = Far(const=CALM, more=CODE)
    f.owner(f.far, False, 3)
    yield f
    f.close()


def gone(pid):
    def ended():
        try:
            with open(f"/proc/{pid}/status") as f:
                return "zombie" in f.read()
        except (FileNotFoundError, ProcessLookupError):     # 여는 사이에 거둬졌다
            return True
    return wait(ended)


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


# ── 부탁 나르기 ───────────────────────────────────────────────────────────

# 가짜 `errand.py` — 받은 말의 머리와 뒤의 지문을 적고 `how` 가 놓은 `hear(머리, 뒤)` 를 부른다. 표준 입력이 닫히면 `bye()`.
ERRAND = """import hashlib, json, os, signal, sys, threading, time
D = os.path.dirname(os.path.abspath(__file__))
def note(name, row):
    with open(os.path.join(D, name), "a") as f:
        f.write(json.dumps(row) + "\\n")
def say(head, data=b""):
    try:
        os.write(1, json.dumps(dict(head, len=len(data)) if data else head).encode() + b"\\n" + data)
    except OSError:
        note("e-lost", head)
def up(code=os.environ.get("E_CODE", "")):
    say({"errand": "up", "code": code})
def end(head, body=b"{}", state="done"):
    say({"errand": "end", "id": head["id"], "state": state}, body)
def hear(head, tail):
    say({"errand": "got", "id": head["id"]})
    end(head, tail or b"{}")
def bye():
    pass
def turns():
    return len(open(os.path.join(D, "e-pids")).readlines())
note("e-args", sys.argv[1:])
note("e-env", sorted(k for k in os.environ if k.startswith("SSH_")))
note("e-pids", os.getpid())
exec(open(os.path.join(D, "e-how")).read())
for ln in sys.stdin.buffer:
    head = json.loads(ln)
    tail = sys.stdin.buffer.read(head.get("len", 0))
    if len(tail) < head.get("len", 0):
        break
    note("e-heard", [head, hashlib.sha256(tail).hexdigest()])
    hear(head, tail)
bye()
"""
# 짝이 진짜 `errand.py` 말고 `errander` 가 놓은 것을 찾게 한다
ASKED = CODE + """
pcagent.errand_code = lambda root: _code if os.path.isfile(os.path.join(_code, "errand.py")) else ""
pcagent.LINK_ASK_LEAVE_S = float(os.environ.get("ASK_LEAVE", 35))
"""
ID1, ID2 = "1" * 32, "2" * 32


def errander(far, how="up()"):
    d = os.path.join(far.d, "code")
    os.makedirs(d, exist_ok=True)
    for name, text in (("e-how", how), ("errand.py", ERRAND)):
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write(text)


def do(id=ID1, name="x", **more):
    return {"errand": "do", "id": id, "name": name, "v": 1, **more}


def held_by(pid):
    """그 프로세스가 연 자리들."""
    out = []
    for fd in os.listdir(f"/proc/{pid}/fd"):
        with contextlib.suppress(OSError):
            out.append(os.readlink(f"/proc/{pid}/fd/{fd}"))
    return out


@pytest.fixture
def asked():
    f = Far(const=CALM, more=ASKED)
    f.owner(f.far, False, 3)
    yield f
    f.close()


def test_numbers_match_the_errand_child():
    assert pcagent.LINK_ASK_ANSWER_MAX == errand.ANSWER_MAX and pcagent.LINK_ASK_TODO_MAX > 2 * errand.FRAME_MAX
    assert pcagent.LINK_ASK_LEAVE_S > errand.DRAIN_SEC and pcagent.LINK_BLOB_MAX > errand.FRAME_MAX
    assert pcagent._ERRAND_ID_RE.pattern == errand._ID.pattern


def in_run(far, name):
    return os.path.join(far.far, "run", name)


def test_the_console_socket_and_the_name_come_with_errands(asked):
    """작업자의 명령과 훅이 콘솔에 닿는 자리. 끊기면 진짜 소켓만 없어진다 — 링크까지 없으면 명령이 말없이 직접 주소로 간다."""
    errander(asked)
    asked.door()
    s = Side(asked, errand="w1")
    assert s.hear()["ok"] is True
    assert os.readlink(in_run(asked, "console.sock")) == f"console.{N1}.sock" and os.readlink(in_run(asked, "db.sock")) == f"db.{N1}.sock"
    assert ask(asked.far, name="console.sock") == b"PING"
    with open(in_run(asked, "pc-name"), encoding="utf-8") as f:
        assert f.read() == "w1\n"
    assert os.stat(in_run(asked, "pc-name")).st_mode & 0o777 == 0o600
    s.p.stdin.close()
    s.p.wait(10)
    left = files(asked)
    assert {"console.sock", "pc-name"} <= set(left) and not {"db.sock", f"db.{N1}.sock", f"console.{N1}.sock"} & set(left)


@pytest.mark.parametrize("kw", [{"loopback": True, "forced": False, "errand": "loopback"}, {"feed": "w1"}, {}])
def test_no_console_socket_without_a_worker_errand(asked, kw):
    if kw.get("loopback"):
        asked.owner(asked.far, True, 3)
    errander(asked)
    asked.feeder()
    s = Side(asked, **kw)
    assert s.hear()["ok"] is True and s.hear("pulse")
    assert not {"console.sock", "pc-name"} & set(files(asked))


def test_the_new_link_takes_the_console_socket_too(asked):
    """앞 다리가 죽으며 남긴 소켓을 치우고, 살아 있는 남의 것은 둔다. 늦게 끝나는 앞 다리는 새것을 안 걷는다."""
    errander(asked)
    asked.door()
    old = Side(asked, errand="w1")
    old.hear()
    with socket.socket(socket.AF_UNIX) as dead, socket.socket(socket.AF_UNIX) as live:
        dead.bind(in_run(asked, "console.dddddddd.sock"))
        live.bind(in_run(asked, "console.eeeeeeee.sock"))
        live.listen()
        new = Side(asked, nonce=N2, errand="w1")
        new.hear()
        old.p.stdin.close()
        old.p.wait(10)
        assert os.readlink(in_run(asked, "console.sock")) == f"console.{N2}.sock" and ask(asked.far, name="console.sock") == b"PING"
        assert [x for x in files(asked) if x.startswith("console.")] == [f"console.{N2}.sock", "console.eeeeeeee.sock", "console.sock"]


def test_the_preview_socket_is_taken_when_it_comes(asked):
    """앞문의 8100 이 갈 자리. 끊겨도 링크는 남아 앞문이 온 연결을 곧바로 닫는다."""
    errander(asked)
    asked.door()
    s = Side(asked, errand="w1", preview=True)
    assert s.hear()["ok"] is True
    assert os.readlink(in_run(asked, "preview.sock")) == f"preview.{N1}.sock" and ask(asked.far, name="preview.sock") == b"PING"
    with socket.socket(socket.AF_UNIX) as dead:
        dead.bind(in_run(asked, "preview.dddddddd.sock"))
    new = Side(asked, nonce=N2, errand="w1", preview=True)
    new.hear()
    s.p.stdin.close()
    s.p.wait(10)
    assert os.readlink(in_run(asked, "preview.sock")) == f"preview.{N2}.sock" and ask(asked.far, name="preview.sock") == b"PING"
    assert [x for x in files(asked) if x.startswith("preview.")] == [f"preview.{N2}.sock", "preview.sock"]
    new.p.stdin.close()
    new.p.wait(10)
    assert [x for x in files(asked) if x.startswith("preview.")] == ["preview.sock"]


def test_an_old_bridge_brings_no_preview_socket(asked):
    """미리보기를 안 넘기는 옛 다리와도 그대로 이어진다. 앞 다리의 소켓은 치우고, 끊긴 링크는 둔다."""
    errander(asked)
    asked.door()
    old = Side(asked, errand="w1", preview=True)
    old.hear()
    new = Side(asked, nonce=N2, errand="w1")
    assert new.hear()["ok"] is True and ask(asked.far, name="console.sock") == b"PING"
    old.p.stdin.close()
    old.p.wait(10)
    assert [x for x in files(asked) if x.startswith("preview.")] == ["preview.sock"]
    assert not os.path.exists(in_run(asked, "preview.sock"))


def test_a_refused_link_leaves_no_preview_socket(asked):
    asked.owner(asked.far, False, 9)
    s = Side(asked, errand="w1", preview=True)
    assert s.hear()["ok"] is False
    s.p.wait(10)
    assert not [x for x in files(asked) if "." in x and x.endswith(".sock")]


def test_a_link_without_the_console_socket_is_not_a_link(asked):
    errander(asked)
    s = Side(asked, errand="w1", console=False)
    assert s.hear()["code"] == "no-socket"
    s.p.wait(10)
    assert not {"db.sock", "console.sock", "pc-name"} & set(files(asked))


def test_a_refused_link_leaves_no_console_socket(asked):
    asked.owner(asked.far, False, 9)
    s = Side(asked, errand="w1")
    assert s.hear()["code"] == "stale-gen"
    s.p.wait(10)
    assert files(asked) == []


def test_the_name_is_there_before_the_console_link(asked, monkeypatch):
    """이름보다 링크가 먼저면 그 틈의 명령이 제 세션을 남의 것으로 읽는다. 이름을 못 적으면 아무것도 안 바꾼다."""
    run, seen, real = os.path.join(asked.far, "run"), [], os.replace
    os.mkdir(run, 0o700)
    with socket.socket(socket.AF_UNIX) as a, socket.socket(socket.AF_UNIX) as b:
        a.bind(os.path.join(run, f"db.{N1}.sock"))
        b.bind(os.path.join(run, f"console.{N1}.sock"))
        with monkeypatch.context() as mp:
            mp.setattr(pcagent, "_write_atomic", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "No space left on device")))
            with pytest.raises(pcagent.Refusal, match="No space left") as e:
                pcagent._link_take(run, N1, 3, False, "w1")
            assert e.value.code == "error" and not {"db.sock", "console.sock"} & set(os.listdir(run))
        monkeypatch.setattr(os, "replace", lambda x, y: (seen.append(os.path.basename(y)), real(x, y)))
        pcagent._link_take(run, N1, 3, False, "w1")
        assert set(seen) == {"pc-name", "db.sock", "console.sock", "link-gen"} and seen.index("pc-name") < seen.index("console.sock")
        seen.clear()
        pcagent._link_take(run, N1, 3, False, "w1")         # 이름이 그대로면 다시 안 쓴다 — 꽉 찬 디스크에서도 다시 이어진다
        assert "pc-name" not in seen


def test_no_errand_word_starts_no_errand_child(asked):
    """옛 관제소. 코드가 곁에 있어도 자식이 없고 부탁의 말이 오가지 않는다."""
    errander(asked)
    asked.feeder("send({'feed': 'live'}, b'{}')")
    s = Side(asked, feed="w1")
    s.feed("live")
    s.say(do())
    seen = [s.frame()[0] for _ in range(5)]
    assert all(set(x) == {"pulse"} for x in seen) and asked.fed("e-pids") == []


@pytest.mark.parametrize("loopback", [False, True])
def test_the_errand_goes_and_comes_through_the_link(asked, loopback):
    if loopback:
        asked.owner(asked.far, True, 3)
    errander(asked, "up('abc123')")
    with open(os.path.join(asked.far, "site.toml"), "w", encoding="utf-8") as f:
        f.write("[me]\n")
    s = Side(asked, loopback=loopback, forced=not loopback, errand="w1")
    assert s.hear()["ok"] is True
    site = {} if loopback else {"site": pcagent.site_print(b"[me]\n")}
    assert s.errand("up", "down") == ({"errand": "up", "code": "abc123", **site}, b"")
    data = bytes(range(256)) * 1000 + b'\n{"end": "x"}\n'
    s.say(do(name="이름", len=len(data)), data)
    assert s.errand("got", "end") == ({"errand": "got", "id": ID1}, b"")
    assert s.errand("got", "end") == ({"errand": "end", "id": ID1, "state": "done", "len": len(data)}, data)
    s.say({"errand": "what", "id": ID2})
    s.errand("end")
    s.say({"errand": "딴말", "id": ID2})
    s.say({"errand": "do", "id": ID2, "name": "y", "v": 1, "len": 2}, b"{}")
    s.errand("end")
    assert asked.fed("e-heard") == [[do(name="이름", len=len(data)), hashlib.sha256(data).hexdigest()],
                                    [{"errand": "what", "id": ID2}, hashlib.sha256(b"").hexdigest()],
                                    [do(ID2, "y", len=2), hashlib.sha256(b"{}").hexdigest()]]
    assert asked.fed("e-args") == [["serve", "--pc", "w1"]]
    assert asked.fed("e-env") == [[]]           # 띄운 세션이 이 ssh 의 것인 줄 알면 안 된다
    assert asked.fed("pids") == []              # 거울은 안 켰다


def test_one_dead_child_leaves_the_other_alone(asked):
    errander(asked, "up()\nif turns() < 3: raise ValueError('sk-ant-SECRET 비밀')")
    asked.feeder("while True: send({'feed': 'live'}, b'{}'); time.sleep(0.05)")
    s = Side(asked, feed="w1", errand="w1")
    said = [s.errand("up", "down")[0] for _ in range(5)]
    assert [x["errand"] for x in said] == ["up", "down"] * 2 + ["up"]
    assert said[1]["why"].startswith("errand 가 끝났다(종료 코드 1, ValueError, ") and "SECRET" not in json.dumps(said, ensure_ascii=False)
    s.feed("live")
    assert len(asked.fed("pids")) == 1
    asked.feeder("send({'feed': 'live'}, b'{}')")
    os.kill(asked.fed("pids")[0], signal.SIGKILL)
    assert s.feed("down") and s.feed("up")[0]["n"] == 2
    s.say(do(len=2), b"{}")
    assert s.errand("end", "down")[0]["errand"] == "end" and len(asked.fed("e-pids")) == 3 and "db.sock" in files(asked)


def test_what_the_dead_child_did_not_read_is_never_given_to_the_next(asked):
    errander(asked, "up()\nif turns() == 1: time.sleep(100)")
    s = Side(asked, errand="w1")
    s.errand("up")
    s.say(do(len=300000), b"x" * 300000)        # 관보다 길다 — 짝이 들고 있다
    s.say(do(ID2, len=2), b"{}")
    time.sleep(0.5)
    os.kill(asked.fed("e-pids")[0], signal.SIGKILL)
    assert s.errand("down", "up")[0]["errand"] == "down"
    s.say(do("3" * 32, len=2), b"{}")           # 새 자식의 `up` 앞에 온 것도 앞 자식에게 간 말이다
    assert s.errand("up")
    s.say(do("4" * 32, len=2), b"{}")
    assert s.errand("end")[0]["id"] == "4" * 32
    assert [h["id"] for h, _ in asked.fed("e-heard")] == ["4" * 32]


def test_a_stopped_errand_child_is_replaced_and_nothing_else_waits(asked, monkeypatch):
    """산 채로 멎은 자식 — 받은 말을 안 읽는다. 그동안 맥박과 거울과 DB 문은 그대로이고, 걷은 자식은 시한 뒤에 죽는다."""
    monkeypatch.setenv("FEED_QUIET", "2")
    monkeypatch.setenv("ASK_LEAVE", "1")
    asked.door()
    errander(asked, "up()\nif turns() == 1: os.kill(os.getpid(), 19)")
    asked.feeder("while True: send({'feed': 'live'}, b'{}'); time.sleep(0.1)")
    s = Side(asked, feed="w1", errand="w1")
    s.errand("up")
    [pid] = asked.fed("e-pids")
    for _ in range(8):
        s.say(do(len=1 << 20), b"x" * (1 << 20))
    at, seen = time.monotonic(), []
    while True:
        s.say({"pulse": 1})
        head = s.frame()[0]
        seen.append((time.monotonic(), "pulse" if "pulse" in head else head.get("feed", "")))
        if head.get("errand"):
            break
    assert head["errand"] == "down" and "안 읽" in head["why"] and 1.5 < time.monotonic() - at < 10
    for kind in ("pulse", "live"):
        when = [t for t, k in seen if k == kind]
        assert max(b - a for a, b in zip(when, when[1:])) < 0.7
    assert ask(asked.far) == b"PING" and len(asked.fed("pids")) == 1
    assert s.errand("up")
    wait(lambda: s.say({"pulse": 1}) or gone_now(pid))


def gone_now(pid):
    return pcagent._who(pid) is None


def test_a_child_that_never_reads_does_not_fill_the_memory(asked):
    errander(asked, "up()\nif turns() == 1: time.sleep(100)")
    s = Side(asked, errand="w1")
    s.errand("up")
    for i in range(5):
        s.say(do(len=15 << 20), b"x" * (15 << 20))
    assert "안 읽" in s.errand("down", "up")[0]["why"] and s.errand("up")


@pytest.mark.parametrize("how", ["eof", "kill", "term", "sshd"])
def test_a_running_errand_outlives_the_link(asked, how):
    """다리가 끊겨도 돌던 부탁은 장부에 답을 적고 끝난다. 짝은 안 기다리고, 남은 자식은 잠금도 ssh 의 관도 안 쥔다.

    부탁은 시험이 `e-go` 를 놓을 때까지 돈다 — 짝이 자식을 기다리면 `p.wait` 가 시한에 걸린다. 초로 재면 바쁜 PC 에서 진다."""
    errander(asked, """up()
def hear(head, tail):
    say({"errand": "got", "id": head["id"]})
    if head["name"] == "slow":
        threading.Thread(target=slow, args=(head,)).start()
def slow(head):
    for _ in range(2400):                       # `gone` 의 60초보다 길다
        if os.path.exists(os.path.join(D, "e-go")): break
        time.sleep(0.05)
    end(head)
    note("e-done", os.getpid())
def bye():
    note("e-bye", time.time())
""")
    asked.feeder("send({'feed': 'live'}, b'{}')")
    s = Side(asked, feed="w1", errand="w1")
    s.errand("up")
    s.say(do(name="slow", len=2), b"{}")
    s.errand("got")
    [feeder] = wait(lambda: asked.fed("pids"))
    [pid], [agent] = asked.fed("e-pids"), asked.agents()
    if how == "eof":
        s.p.stdin.close()
    elif how == "sshd":                         # ssh 세션이 통째로 없어진다
        s.p.kill()
    else:
        os.kill(agent, signal.SIGKILL if how == "kill" else signal.SIGTERM)
    gone(agent)
    s.p.wait(10)
    assert not asked.fed("e-done") and not gone_now(pid)
    gone(feeder)
    wait(lambda: asked.fed("e-bye"))            # 표준 입력이 닫힌 것은 곧바로 안다
    assert os.getsid(pid) == pid
    assert not [x for x in held_by(pid) if x.endswith(".lock") or "socket:" in x]
    new = Side(asked, nonce=N2, errand="w1")    # 새 다리는 앞 자식이 끝나기를 안 기다린다
    assert new.errand("up", "down")[0]["errand"] == "up" and not asked.fed("e-done")
    new.say(do(ID2, len=2), b"{}")
    assert new.errand("got")[0]["id"] == ID2 and not asked.fed("e-done")
    with open(os.path.join(asked.d, "code", "e-go"), "w", encoding="utf-8"):
        pass
    wait(lambda: asked.fed("e-done"))
    assert asked.fed("e-done") == [pid] and asked.fed("e-lost")[0]["id"] == ID1
    gone(pid)


@pytest.mark.parametrize("bad", ["say({'end': 'eof'})", "say({'feed': 'live'})", "say({'errand': 'down', 'why': 'x'})", "say({'errand': 'got'})",
                                 "say({'errand': 'end', 'id': '../x', 'state': 'done'})", "say({'errand': ['up']})", "print('안녕', flush=True)",
                                 "say({'errand': 'end', 'id': '1' * 32, 'len': 1 << 21})", "say({'errand': 'up', 'code': '가' * 60000})"])
def test_bad_words_end_the_errand_child_only(asked, bad):
    errander(asked, bad)
    asked.feeder("send({'feed': 'live'}, b'{}')")
    s = Side(asked, feed="w1", errand="w1")
    assert "말이 틀렸다" in s.errand("up", "down")[0]["why"]
    errander(asked)
    while s.errand("up", "down")[0]["errand"] != "up":
        pass
    assert "db.sock" in files(asked) and len(asked.fed("pids")) == 1


def test_an_old_console_gets_nothing_done():
    """맥박 사이에 더 큰 번호를 알게 된 PC 는 앞 관제소의 부탁을 안 돌린다."""
    f = Far(const={"LINK_PULSE_S": 2}, more=ASKED)
    try:
        f.owner(f.far, False, 3)
        errander(f)
        s = Side(f, errand="w1")
        s.errand("up")
        f.owner(f.far, False, 5)
        s.say(do(len=2), b"{}")
        assert s.hear("end")["end"] == "stale-gen" and f.fed("e-heard") == []
    finally:
        f.close()


def test_no_errand_code_is_said_and_picked_up_when_it_comes(asked):
    s = Side(asked, errand="w1")
    assert "관제소 코드(errand.py)" in s.errand("up", "down")[0]["why"]
    errander(asked)
    while s.errand("up", "down")[0]["errand"] != "up":
        pass


def test_an_answer_overtakes_the_flood_and_the_flood_goes_on(asked):
    """차례: 맥박, 부탁의 답, 산 목록과 사실, 기록."""
    errander(asked, "up()\ndef hear(head, tail):\n    end(head, b'y' * 500000)")
    asked.feeder("while not os.path.exists(os.path.join(D, 'go')): time.sleep(0.01)\n" + FLOOD.format(n=80))
    s = Side(asked, feed="w1", errand="w1")
    s.errand("up")
    open(os.path.join(asked.d, "code", "go"), "w").close()
    s.feed("add")
    s.say(do(len=2), b"{}")
    after, answered = 1, None
    while after < 80:
        s.say({"pulse": 1})
        head, data = s.frame()
        if head.get("feed") == "add":
            after += 1
            time.sleep(0.02)
        elif head.get("errand") == "end":
            answered = after
            assert len(data) == 500000
    assert answered <= 10


def test_the_order_of_words():
    r, w = os.pipe()
    out = pcagent._Out(w)
    try:
        while True:                             # 관을 채운다
            os.write(w, b"." * 4096)
    except BlockingIOError:
        pass
    raw = [out.put(level, name * 3) for level, name in ((pcagent.OUT_FILE, b"a"), (pcagent.OUT_LIVE, b"l"), (pcagent.OUT_ASK, b"e"), (pcagent.OUT_ASK, b"f"),
                                                        (pcagent.OUT_NOW, b"p"), (pcagent.OUT_FILE, b"b"))]
    out.flush()
    assert out.size == 18 and out.depth(pcagent.OUT_ASK) == 6
    assert out.recall(raw[2]) and not out.recall(raw[2]) and out.size == 15        # 한 바이트도 안 나갔다
    got = b""
    while out.size:
        got += os.read(r, 1 << 20)
        out.flush()
    got += os.read(r, 1 << 20)
    assert got.lstrip(b".") == b"pppffflllaaabbb"
    assert not any(map(out.recall, raw))
    os.close(r)
    os.close(w)


def test_a_line_that_began_is_never_recalled():
    r, w = os.pipe()
    out = pcagent._Out(w)
    big = out.put(pcagent.OUT_ASK, b"x" * 300000)
    small = out.put(pcagent.OUT_ASK, b"y")
    out.flush()
    assert not out.recall(big) and out.recall(small)
    out.forget()
    assert out.size == out.depth(pcagent.OUT_ASK) + len(out.now) > 0
    os.close(r)
    os.close(w)


# ── 작업 허가 ─────────────────────────────────────────────────────────────

def permit(far):
    """허가 파일의 낱말들. 없으면 None."""
    try:
        with open(in_run(far, "work-permit"), encoding="utf-8") as f:
            return f.read().split()
    except FileNotFoundError:
        return None


def leave_permit(far, text="옛것 1\n"):
    os.makedirs(os.path.join(far.far, "run"), mode=0o700, exist_ok=True)
    with open(in_run(far, "work-permit"), "w", encoding="utf-8") as f:
        f.write(text)


def test_permit_numbers_match_the_gate(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(WD, "claude-plugin", "lib"))
    lib = _load(os.path.join(WD, "claude-plugin", "lib", "permit.py"), "permit")
    assert pcagent.LINK_PERMIT_S == lib.FRESH_SEC and lib.NAME == os.path.join("run", pcagent.PERMIT) and owner.PERMIT == pcagent.PERMIT


@pytest.mark.parametrize("loopback", [False, True])
def test_the_permit_says_when_it_was_asked(asked, loopback):
    """늦게 온 답은 허가를 안 늘린다. 이 PC 자신의 것은 재기만 한다(`watch`)."""
    if loopback:
        asked.owner(asked.far, True, 3)
    errander(asked)
    s = Side(asked, loopback=loopback, forced=not loopback, errand="w1")
    n, at = s.permit(), _up()
    assert permit(asked) is None                        # 답을 받기 앞에는 허가를 보는 PC 가 아니다
    time.sleep(2.2)
    s.say({"permit": n})
    boot, got, *mode = wait(lambda: permit(asked))
    assert boot == _boot() and at - 1 <= int(got) <= at and mode == ["watch"] * loopback
    assert os.stat(in_run(asked, "work-permit")).st_mode & 0o777 == 0o600
    s.p.stdin.close()
    s.p.wait(10)
    assert permit(asked)[1] == got                      # 끊긴 뒤에는 묵는다. 없애면 끊긴 세션이 이어 간다


def test_only_asked_and_newer_answers_count(asked):
    errander(asked)
    s = Side(asked, errand="w1")
    ns = [s.permit() for _ in range(8)]
    s.say({"permit": ns[7]})
    got = wait(lambda: permit(asked))
    for x in (ns[2], ns[7], 999, 0, True, None, "1", [1], {}):
        s.say({"permit": x})
    s.say({"blob": "x", "len": 0, "sha256": ""})         # 앞의 말을 다 읽었다
    assert s.hear("blob")["blob"] == "x" and permit(asked) == got


class Clock:
    """`_Permit` 하나와 가짜 때."""

    def __init__(self, tmp_path, monkeypatch, nonce=N1):
        self.root, self.now = str(tmp_path), 1000.0
        os.makedirs(tmp_path / "run", exist_ok=True)
        (tmp_path / "owner.json").write_text('{"here": false, "gen": 3, "owner": "t"}')
        self.points(nonce)
        monkeypatch.setattr(pcagent, "_uptime", lambda: int(self.now))
        self.permit = pcagent._Permit(self.root, os.path.join(self.root, "run"), nonce, 3, False)

    def points(self, nonce):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(os.path.join(self.root, "run", "db.sock"))
        os.symlink(f"db.{nonce}.sock", os.path.join(self.root, "run", "db.sock"))

    def file(self):
        try:
            with open(os.path.join(self.root, "run", "work-permit"), encoding="utf-8") as f:
                return int(f.read().split()[1])
        except FileNotFoundError:
            return None


@pytest.mark.parametrize("trip", [0.1, 8, 60])
def test_a_slow_round_trip_keeps_the_permit_fresh(tmp_path, monkeypatch, trip):
    """왕복이 늘 5초를 넘으면 답은 모두 옛 번호의 것이다. 버리면 다리가 멀쩡한데 9분 뒤 모든 세션이 선다."""
    c, way = Clock(tmp_path, monkeypatch), []
    for n in range(1, 241):                             # 20분
        while way and way[0][0] <= c.now + 5:
            c.now, k, at = max(c.now, way[0][0]), *way.pop(0)[1:]
            c.permit.heard(k)
            assert c.file() == int(at)
        c.now = 1000.0 + 5 * n
        assert c.permit.ask(n) == {"permit": n}
        way.append((c.now + trip, n, c.now))
        assert c.now - (c.file() or 1000) <= trip + 10
    assert c.file() > 2100


def test_what_was_asked_is_forgotten_in_time(tmp_path, monkeypatch):
    c = Clock(tmp_path, monkeypatch)
    for n in range(1, 1000):
        c.now += 5
        c.permit.ask(n)
    assert len(c.permit.asked) <= pcagent.LINK_PERMIT_S // 5 + 1
    c.permit.heard(800)                                 # 이미 죽은 허가다
    assert c.file() is None
    c.permit.heard(990)
    assert c.file() == int(c.now - 45)
    new = Clock(tmp_path, monkeypatch).permit            # 새 이음은 빈 채로 시작한다. 앞 이음의 답이 건너오지 못한다
    was = c.file()
    new.heard(995)
    assert c.file() == was


def test_a_displaced_link_writes_no_permit(tmp_path, monkeypatch):
    c = Clock(tmp_path, monkeypatch)
    c.permit.ask(1)
    c.points(N2)
    c.permit.heard(1)
    assert c.file() is None


def test_a_full_disk_leaves_the_old_permit_whole(tmp_path, monkeypatch):
    """옛 허가가 묵어 9분 뒤 세션이 기다린다. 까닭은 다음 물음에 실려 관제소에 보이고, 자리가 나면 다음 답에 풀린다."""
    c = Clock(tmp_path, monkeypatch)
    c.permit.ask(1)
    c.permit.heard(1)
    c.now += 5
    c.permit.ask(2)
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    c.permit.heard(2)
    assert c.file() == 1000 and "No space left" in c.permit.ask(3)["why"]
    monkeypatch.setattr(os, "replace", real)
    c.permit.heard(3)
    assert c.file() == 1005 and c.permit.ask(4) == {"permit": 4}


@pytest.mark.parametrize("what", ["_uptime", "_boot_id"])
def test_no_clock_no_permit(tmp_path, monkeypatch, what):
    """때나 부팅 번호를 못 읽으면 허가를 증명할 수 없다. 틀린 줄을 적지 않는다."""
    c = Clock(tmp_path, monkeypatch)
    monkeypatch.setattr(pcagent, what, lambda: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    c.permit.ask(1)
    c.permit.heard(1)
    assert c.file() is None and "Permission denied" in c.permit.ask(2)["why"]


@pytest.mark.parametrize("loopback", [False, True])
def test_a_link_without_errands_asks_nothing_and_clears_a_leftover(asked, loopback):
    """부탁을 끈 관제소나 허가를 모르는 옛 관제소의 다리다. 아무도 새로 안 적는 허가가 남으면 이 PC 의 세션이 모두 선다."""
    if loopback:
        asked.owner(asked.far, True, 3)
    asked.feeder()
    leave_permit(asked)
    s = Side(asked, loopback=loopback, forced=not loopback, feed="w1")
    seen = [s.frame()[0] for _ in range(8)]
    assert not [x for x in seen if "permit" in x]
    s.say({"permit": 1})
    s.hear("pulse")
    s.hear("pulse")
    assert permit(asked) is None


@pytest.mark.parametrize("here,gen,gone", [(True, 3, True), (None, 0, True), (False, 9, False), ("깨짐", 0, False)])
def test_a_refusal_clears_the_permit_only_when_this_is_no_worker(asked, here, gen, gone):
    """관제소 PC 가 됐거나 한 PC 로 돌아간 곳의 것만 걷는다. 번호가 어긋났거나 모르는 것은 둔다 — 걷으면 끊긴 세션이 이어 간다."""
    path = os.path.join(asked.far, "owner.json")
    if here is None:
        os.unlink(path)
    elif here == "깨짐":
        with open(path, "w", encoding="utf-8") as f:
            f.write("{")
    else:
        asked.owner(asked.far, here, gen)
    leave_permit(asked)
    s = Side(asked, errand="w1")
    assert s.hear()["ok"] is False
    s.p.wait(10)
    assert (permit(asked) is None) == gone


def test_a_linked_pc_that_becomes_the_console_drops_the_permit_itself(asked):
    """`owner.write` 가 주인 파일을 바꾸고 허가를 못 지운 채 죽었다. 걷는 것은 이음을 끝내는 짝이다."""
    errander(asked)
    s = Side(asked, errand="w1")
    s.say({"permit": s.permit()})
    wait(lambda: os.path.exists(in_run(asked, "work-permit")))
    asked.owner(asked.far, True, 3)
    said = [json.loads(ln) for ln in s.p.stdout]
    assert said[-1]["end"] == "is-owner"
    s.p.wait(10)
    assert "work-permit" not in files(asked)


def test_a_link_without_errands_takes_down_the_cut_console_socket(asked):
    """부탁을 거둔 관제소가 다시 이으면, 끊긴 링크만 남아 그 PC 의 명령이 모두 지는 일이 없어야 한다. 산 소켓을 가리키면 둔다."""
    errander(asked)
    s = Side(asked, errand="w1")
    s.hear()
    s.p.stdin.close()
    s.p.wait(10)
    assert "console.sock" in files(asked)
    def once(nonce):
        """부탁 없는 이음 한 번. 걷는 것은 첫 답을 보낸 뒤라 그 프로세스가 끝난 다음에 본다."""
        s = Side(asked, nonce=nonce)
        s.hear()
        s.p.stdin.close()
        s.p.wait(10)
    once(N2)
    assert "console.sock" not in files(asked)
    with socket.socket(socket.AF_UNIX) as live:
        live.bind(in_run(asked, "console.eeeeeeee.sock"))
        live.listen()
        os.symlink("console.eeeeeeee.sock", in_run(asked, "console.sock"))
        once("0c0c0c0c")
        assert "console.sock" in files(asked)


def test_becoming_the_console_clears_it_for_good(asked, monkeypatch):
    """주인이 바뀐 뒤 오는 답이 지운 파일을 되살리면 관제소 PC 의 세션이 모두 선다."""
    errander(asked)
    s = Side(asked, errand="w1")
    n = [s.permit() for _ in range(3)]
    s.say({"permit": n[0]})
    wait(lambda: permit(asked))
    owner.write(True, 4, "lg", root=asked.far)
    s.say({"permit": n[2]})
    assert s.hear("end")["end"] == "is-owner"
    s.p.wait(10)
    assert permit(asked) is None


def test_an_answer_that_crosses_the_change_is_taken_back(tmp_path, monkeypatch):
    """허락을 본 뒤, 바꿔 끼우기 앞에 주인이 바뀌었다."""
    c = Clock(tmp_path, monkeypatch)
    c.permit.ask(1)
    real = os.replace

    def late(a, b):
        monkeypatch.setattr(os, "replace", real)
        owner.write(True, 4, "lg", root=c.root)
        real(a, b)
    monkeypatch.setattr(os, "replace", late)
    with pytest.raises(pcagent.Refusal) as e:
        c.permit.heard(1)
    assert e.value.code == "is-owner" and c.file() is not None     # 걷는 것은 이음을 끝내는 자리(`link`)다


# ── 놓인 코드 ──────────────────────────────────────────────────────────────

V1, V2 = "1a" * 16, "2b" * 16


@pytest.fixture
def placed():
    f = Far(more=PLACED)
    f.owner(f.far, False, 3)
    f.top = os.path.join(f.pchome, ".local/share/watchdog-pc")
    os.makedirs(f.top)
    yield f
    f.close()


def place(far, code, how=None, link=True):
    """가짜 코드 한 벌. `how` 가 없으면 있는 폴더로 링크만 바꾼다."""
    d = os.path.join(far.top, "code-" + code)
    if how is not None:
        os.mkdir(d)
        for name, text in (("errand.py", ERRAND), ("e-how", how), ("feeder.py", FEEDER)):
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text)
    if link:
        os.symlink("code-" + code, os.path.join(far.top, "code.new"))
        os.replace(os.path.join(far.top, "code.new"), os.path.join(far.top, "code"))
    return d


def noted(d, name):
    try:
        with open(os.path.join(d, name), encoding="utf-8") as f:
            return [json.loads(x) for x in f]
    except FileNotFoundError:
        return []


def test_the_first_line_says_the_code_and_the_plugin(placed):
    s = Side(placed, errand="w1")
    assert s.hear() == {"ok": True, "link": 1, "gen": 3, "version": pcagent.AGENT_VERSION, "code": "", "plugin": False}
    place(placed, V1, "up()")
    with open(os.path.join(placed.top, "code-plugin.ok"), "w", encoding="utf-8"):
        pass
    got = Side(placed, nonce=N2, errand="w1").hear()
    assert (got["code"], got["plugin"]) == (V1, True)
    os.symlink("/etc", os.path.join(placed.top, "code.x"))
    os.replace(os.path.join(placed.top, "code.x"), os.path.join(placed.top, "code"))
    assert Side(placed, nonce="0c0c0c0c", errand="w1").hear()["code"] == ""


@pytest.mark.parametrize("kw", [{"loopback": True, "forced": False, "errand": "loopback"}, {"feed": "w1"}, {}])
def test_the_first_line_is_as_before_for_the_others(placed, kw):
    if kw.get("loopback"):
        placed.owner(placed.far, True, 3)
    place(placed, V1, "up()")
    assert Side(placed, **kw).hear() == {"ok": True, "link": 1, "gen": 3, "version": pcagent.AGENT_VERSION}


SLOW = """up("%s")
def hear(head, tail):
    say({"errand": "got", "id": head["id"]})
    time.sleep(1.5)
    note("did", os.getcwd())
    end(head)
"""


def test_a_new_code_takes_the_next_errand_and_the_running_one_ends_in_the_old(placed):
    """자식은 링크가 아니라 진짜 폴더에서 돈다. 링크가 바뀌어도 돌던 부탁은 제 폴더에서 끝까지 간다."""
    a = place(placed, V1, SLOW % V1)
    b = place(placed, V2, SLOW % V2, link=False)
    s = Side(placed, feed="w1", errand="w1")
    assert s.errand("up")[0]["code"] == V1
    [old] = noted(a, "e-pids")
    assert os.readlink(f"/proc/{old}/cwd") == a and os.path.join(a, "errand.py") in open(f"/proc/{old}/cmdline", encoding="utf-8").read().split("\0")
    s.say(do(ID1))
    s.errand("got")
    place(placed, V2)
    assert "바뀌어" in s.errand("down")[0]["why"]
    assert s.errand("up")[0]["code"] == V2
    s.say(do(ID2))
    assert s.errand("end")[0]["id"] == ID2
    assert wait(lambda: noted(a, "did")) == [a] and noted(b, "did") == [b] and [h[0]["id"] for h in noted(b, "e-heard")] == [ID2]
    wait(lambda: gone(old))
    assert len(noted(a, "pids")) == len(noted(b, "pids")) == 1             # 거울의 자식도 한 번씩만 떴다


def test_the_children_start_when_the_code_comes(placed):
    """코드가 없던 PC — 다시 띄우기까지의 쉼(30초까지 는다)을 기다리지 않는다."""
    s = Side(placed, feed="w1", errand="w1")
    assert "코드" in s.errand("down")[0]["why"]
    time.sleep(1)
    d = place(placed, V1, 'up("%s")' % V1)
    t0 = time.monotonic()
    assert s.errand("up")[0]["code"] == V1 and time.monotonic() - t0 < 2
    wait(lambda: len(noted(d, "pids")) == 1, 2)


def test_a_new_site_restarts_the_children(placed):
    """자식은 사이트 설정을 뜰 때 한 번 읽는다."""
    d = place(placed, V1, 'up("%s")' % V1)
    s = Side(placed, feed="w1", errand="w1")
    s.errand("up")
    for n in (2, 3):
        with open(os.path.join(placed.far, "site.new"), "w", encoding="utf-8") as f:
            f.write("# %d\n" % n)
        os.replace(os.path.join(placed.far, "site.new"), os.path.join(placed.far, "site.toml"))
        assert s.errand("up")[0]["code"] == V1
        wait(lambda: len(noted(d, "e-pids")) == len(noted(d, "pids")) == n)
    time.sleep(1)
    assert len(noted(d, "e-pids")) == 3


def test_this_pc_itself_ignores_both(asked):
    asked.owner(asked.far, True, 3)
    errander(asked)
    s = Side(asked, loopback=True, forced=False, errand="loopback")
    s.errand("up")
    with open(os.path.join(asked.far, "site.toml"), "w", encoding="utf-8") as f:
        f.write("# x\n")
    time.sleep(1)
    assert len(asked.fed("e-pids")) == 1
