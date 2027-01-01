"""터미널의 브라우저 쪽 흉내(이슈 #20898) — `web/termwire.js` 의 채널이 하는 암호와 번호를 파이썬으로 한다. 판단은 안 한다: 무엇을 언제 보낼지는 시험이 정한다.

`Peer(dev, key)` 는 `termdoor` 를 바로 부르고, `ask(method, path, body) -> (코드, 바이트)` 를 주면 그 길로 보낸다(콘솔의 입구, 중계)."""
import base64
import contextlib
import json
import os
import pathlib
import shutil
import struct
import tempfile
import time

import termcrypt
import termdoor

LIMIT = 60          # 상태를 기다리는 상한 — 바쁜 머신에서도 넉넉하게. 다 쓰면 결함이다


def wait(pred, what="", limit=LIMIT):
    stop = time.monotonic() + limit
    while True:
        got = pred()
        if got:
            return got
        assert time.monotonic() < stop, f"안 왔다: {what}"
        time.sleep(0.01)


@contextlib.contextmanager
def short_dir():
    """소켓을 둘 짧은 자리 — 소켓 길은 108바이트까지라, 임시 자리가 긴 PC(등록 PC 의 실행 폴더)에서는 `tmp_path` 에 못 둔다."""
    d = tempfile.mkdtemp(prefix="wdt-", dir="/tmp")
    try:
        yield pathlib.Path(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def direct(relay):
    """`termdoor` 를 바로 부르는 길."""
    def ask(method, path, body=b""):
        if path == "/term/open":
            code, got = termdoor.open_(body, relay=relay)
        elif method == "POST":
            code, got = termdoor.up(path.rsplit("/", 1)[1], body, relay=relay)
        else:
            head, _, after = path.partition("?after=")
            return termdoor.down(head.rsplit("/", 1)[1], int(after), relay=relay)
        return code, json.dumps(got).encode()
    return ask


class Peer:
    def __init__(self, dev, key, *, relay=False, ask=None, win=None):
        self.dev, self.own, self.ask, self.win = dev, key, ask or direct(relay), win or os.urandom(4).hex()
        self.msgs, self.out, self.at, self.cuts, self.code = [], b"", None, 0, None
        self.got = self.num = 0
        self.frames = []            # 받은 그대로

    def open(self):
        """→ 코드. 200 이면 채널이 섰다."""
        with termcrypt.Pair() as p:
            n = os.urandom(32)
            code, got = self.ask("POST", "/term/open", json.dumps({"dev": self.dev, "pub": _e(p.pub), "n": _e(n)}).encode())
            self.said = json.loads(got)
            if code == 200:
                pub, mine = base64.b64decode(self.said["pub"]), base64.b64decode(self.said["n"])
                self.ch = self.said["ch"]
                self.up, self.down = termcrypt.channel_keys(p.shared(pub), self.own, termcrypt.transcript(p.pub, n, pub, mine))
        return code

    def seal(self, num, **m):
        return termcrypt.seal(self.up, num, f"{self.ch}|up".encode(), json.dumps(m).encode())

    def raw(self, frame):
        return self.ask("POST", f"/term/up/{self.ch}", frame)[0]

    def send(self, **m):
        self.num += 1
        return self.raw(self.seal(self.num, **m))

    def first(self, pc, *, new=False, at=None, again=False, cols=80, rows=24):
        return self.send(t="attach", pc=pc, new=new, at=at, cols=cols, rows=rows, win=self.win, again=again)

    def attach(self, pc, **kw):
        """열고 붙는다 → `on`."""
        assert self.open() == 200 and self.first(pc, **kw) == 200
        return self.hears("on")

    def pull(self, after=None):
        """`down` 한 번. 번호는 하나씩 이어져야 한다."""
        self.code, got = self.ask("GET", f"/term/down/{self.ch}?after={self.got if after is None else after}", b"")
        if self.code != 200:
            return []
        frames = []
        while got:
            n = struct.unpack_from(">I", got)[0]
            frames.append(got[4:4 + n])
            got = got[4 + n:]
        for f in frames:
            num, body = termcrypt.open_(self.down, f, f"{self.ch}|down".encode())
            if num <= self.got:
                continue
            assert num == self.got + 1, "번호가 이어진다"
            self.got = num
            if body[:1] == b"j":
                self.msgs.append(json.loads(body[1:]))
            else:
                at = struct.unpack_from(">Q", body, 1)[0]
                if self.at is None or at != self.at:        # 끊긴 자리 — 화면을 비운다
                    self.cuts += self.at is not None
                    self.out = b""
                self.out += body[9:]
                self.at = at + len(body) - 9
        self.frames += frames
        return frames

    def until(self, pred, what=""):
        def look():
            return pred() or self.pull() and None or pred()
        return wait(look, what or str([m["t"] for m in self.msgs]))

    def hears(self, t):
        self.until(lambda: any(m["t"] == t for m in self.msgs), t)
        return [m for m in self.msgs if m["t"] == t][-1]

    def sees(self, text):
        self.until(lambda: text.encode() in self.out, text)

    def key(self, n, d):
        return self.send(t="key", n=n, d=d)


def _e(b):
    return base64.b64encode(b).decode()
