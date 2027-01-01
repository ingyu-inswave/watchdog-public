"""termdoor — PC 에 붙기의 콘솔 쪽 길(이슈 #20898, 설계서 `specs/2027-01-01-pc-attach-20898-design.md` 3·4절).

브라우저와 채널을 맺고(`open_`), 잠근 글을 풀어 셸 지킴이(`termhold`)에 넘기고(`up`), 지킴이가 낸 것을 잠가 준다(`down`). 지킴이를 띄우고 닫고, 산
셸의 목록을 낸다. 선 위의 꼴은 `termcrypt` 머리가 정본이다. 토큰과 켬·끔과 손님을 재고 답을 쓰는 것은 `console.Handler` 다.

**채널**(`_Chan`)은 이 프로세스의 메모리에만 있고, 셸은 지킴이에 있다. 그래서 콘솔이 다시 뜨면 채널만 사라지고 브라우저가 새 채널로 같은 셸에 붙는다.
첫 글이 풀리기 전에는 지킴이를 찾지도 띄우지도 않는다. 채널이 끝나는 꼴은 둘이다.

- `dead` — 버렸다. 그 뒤의 요청은 410 이다. 안 풀린 글, 어긋난 번호, 10초 안에 안 온 첫 글, 150초 동안 `up`·`down` 이 없음, 끊은 기기.
- `over` — 셸 쪽이 끝났다(`end`·`taken`·`fail`·`full`). 그 말을 `down` 이 다 받아 갈 때까지 산다. 그사이 온 `up` 은 200 으로 받고 버린다 — 410 을 주면
  넘겨준 창이 「끊겼다」로 알고 셸을 도로 뺏는다.

어느 쪽이든 지킴이 연결을 곧바로 닫는다. 지킴이는 열린 연결을 모두 보는 창으로 치므로, 안 닫으면 `term.keep_min` 과 12시간이 영영 안 흐른다.

**다시 잇기와 넘겨받기.** 첫 글의 `win` 은 창마다 다른 글, `again` 은 저절로 다시 잇는 것이라는 뜻이다. `again` 이면 셸을 새로 띄우지 않고(끝났으면 끝난
까닭을 말한다), 그사이 다른 창이 넘겨받았으면 뺏지 않고 `taken` 을 말한다. 사람이 연 것만 띄우고 뺏는다. 첫 글의 `at`(이미 그린 자리)도 `again` 이고
셸을 마지막에 쥔 것이 그 창일 때만 쓴다. 사람이 연 창은 그사이 셸이 새것으로 바뀌었을 수 있어 처음부터 준다 — 이으면 두 셸의 글이 한 화면에 붙는다.

**도메인을 막으면**(`term.domain` 끔) 산 도메인 채널을 훑어 버리고, 훑기가 터졌어도 도메인으로 온 `up`·`down` 을 그 자리에서 403 `domain` 으로 거절한다.

**기다리는 `down`.** 직접 주소는 HTTP/1.0 이라 `down` 하나가 브라우저의 연결 여섯 가운데 하나를 쥔다. 한 기기의 것이 셋을 넘으면 넘는 것은 2초만 기다려,
글쇠를 보낼 연결이 곧 빈다. 도메인은 연결 하나에 여럿이 함께 가서 세지 않는다.

**밀린 화면 글.** `down` 이 부를 때 잠근다. 가려진 창은 `down` 을 안 걸어 글이 쌓이므로 256KB 를 넘으면 오래된 것부터 버린다. 번호는 안 건너뛰고 `o` 의
자리만 건너뛴다. 창은 자리가 이어지지 않으면 화면을 비운다. 준 글은 다음 `after` 가 받았다고 할 때까지 바이트 그대로 쥔다.

**잠금.** 잡는 차례는 `_Chan.turn` → PC 마다의 잠금(`_pc_lock`) → `_SEATS` → `_Chan.cond` → `_REG` 이고 거꾸로 잡지 않는다.

- `turn` — 한 채널의 `up` 은 하나씩. 답을 잃고 다시 보낸 첫 글은 여기서 앞의 것이 끝나기를 기다렸다가 같은 답을 받는다.
- `_pc_lock(pc)` — 그 PC 의 셸을 찾고, 띄우고, 붙고, 닫고, 연 기록을 닫는 것은 하나씩. 그래서 두 창이 한꺼번에 열어도 지킴이는 하나다. 여러 PC 의 잠금을
  한 스레드가 함께 쥐지 않는다.
- `_SEATS` — 산 셸을 세고 자리를 맡는 동안.
- `cond` — 그 채널의 상태와 내보낼 글. 쥔 채로 지킴이나 DB 를 기다리지 않는다. `down` 이 여기서 기다리고, 글이 오거나 채널이 끝나면 깨운다.
- `_REG` — 채널 표와 목록의 판 번호. 아주 짧게만.
- `_LISTING`(목록)과 `_FOLLOWING`(설정 맞추기)은 맨 바깥이다. 위의 것을 쥔 채로 잡지 않는다.

지킴이를 읽는 스레드는 채널마다 하나이고(`_listen`) 잠금 없이 읽는다. 채널을 닫는 쪽은 `turn` 을 안 잡는다 — 붙는 중인 채널도 바로 닫히고, 붙기를 마친
쪽이 `cond` 안에서 `dead` 를 보고 연결을 놓는다. **끄기와 기기 끊기는 먼저 적고(설정, 기기 파일) 나서 채널을 훑고**, 여는 쪽은 채널을 표에 올린 뒤와 PC
잠금을 쥔 뒤에 허락을 다시 재고, 띄우는 자리(`_seated`)도 훑는다. 그래서 어느 차례로 겹쳐도 끊은 뒤에 셸이 남지 않는다.

**연 기록**(`term_log`). 줄은 붙은 기기마다 하나다. 같은 기기가 다시 이으면 새 줄이 아니고, 다른 기기가 넘겨받으면 앞 줄을 `taken` 으로 닫는다. 그래서 열린
줄은 셸마다 하나이고 지금 쥔 기기의 것이다. 셸이 끝나면 그 줄을 닫는다. 까닭은 지킴이의 끝 파일이 말한다. 파일이 없으면(강제로 죽음, 재부팅) `exit` 다. 창 없이 끝난 셸의 줄은 `reap` 이 닫는다. 그래서 줄을 읽는 쪽(`termhosts.log_rows`)은
먼저 `shells()`(안에서 `reap` 한다)나 `reap()` 을 부른다. 안 부르면 끝난 셸이 열린 것으로 보인다.

친 글, 화면 글, 열쇠는 로그에도 DB 에도 예외 글에도 싣지 않는다. 터진 것은 이름만 적는다."""
import base64
import contextlib
import hashlib
import json
import os
import re
import secrets
import select
import struct
import subprocess
import sys
import tempfile
import threading
import time

import auth
import claude_run
import config
import defaults
import pcs
import termcrypt
import termhold
import termhosts
import termkeys
import tracker

# 안전 막이와 선의 약속이라 설정이 아니라 코드 상수다
SHELLS_MAX = 8
CHANS_MAX = 64                      # 쥐고 있는 채널 — 넘으면 첫 글이 안 온 것부터 버린다
FIRST_S = 10                        # 첫 글
QUIET_S = 150                       # `up`·`down` 없이 이만큼이면 버린다. 가려진 창도 60초마다 `beat` 를 보낸다
WAIT_S = 20                         # `down` 한 번이 기다리는 시간
CROWD, CROWD_S = 3, 2               # 한 기기의 `down` 이 직접 주소에서 이보다 많이 기다리면 그 뒤의 것은 이만큼만 — 글쇠가 갈 연결을 남긴다
PENDING_MAX = 256 * 1024            # 아직 안 잠근 화면 글
GIVE_MAX = 256 * 1024               # `down` 답 하나
PIECE = 64 * 1024                   # 화면 글 한 마디
UNREACH_S = 45                      # ssh 가 이 안에 255 로 끝났으면 「안 닿음」. 주소가 둘인 이름이면 15초(`termhosts.argv`)를 두 번 기다린다
UP_MAX = 128 * 1024                 # 올라오는 글 하나(글쇠 16KB 가 JSON 에서 여섯 배가 되어도 든다)
LAUNCH_S, ASK_S, KILL_S, LINK_S = 12, 2, 10, 10
TICK_S = 1.0                        # 읽는 스레드가 채널의 나이를 보는 박자
LIST_S = 1.0                        # `shells` 를 기억하는 시간

OPEN_PATH = "/term/open"
UP_RE = re.compile(r"/term/up/([^/]+)")
DOWN_RE = re.compile(r"/term/down/([^/]+)")
OK, GONE = (200, {}), (410, {"why": "gone"})
ODD = (400, {"error": "본문의 꼴이 틀리다"})
KEYS = ("term.on", "term.domain", "term.keep_min", "term.idle_min")
HOLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "termhold.py")

_clock = time.monotonic             # 채널의 나이를 재는 시계(시험이 갈아 끼운다)
_REG, _SEATS, _LISTING, _FOLLOWING = threading.Lock(), threading.Lock(), threading.Lock(), threading.Lock()
_chans = {}                         # 채널 번호 → _Chan
_pc_locks = {}
_seated = set()                     # 띄우는 중인 PC
_ver = 0                            # 셸이 생기거나 끝날 때마다 는다
_listed = None                      # (판 번호, 때, 목록)


def _said(what, e):
    """터진 것을 이름만 적는다 — 예외 글에 친 글이 실릴 수 있다."""
    print(f"termdoor: {what} — {type(e).__name__}", file=sys.stderr, flush=True)


class _Chan:
    def __init__(self, dev, label, relay, keys):
        self.cid, self.dev, self.label, self.relay = secrets.token_hex(16), dev, label, relay
        self.up_key, self.down_key = keys
        self.turn, self.cond = threading.Lock(), threading.Condition()
        self.born = self.seen = _clock()
        self.got, self.last = 0, None               # 받은 마지막 번호와 그 바이트
        self.pc, self.client, self.dead, self.over = "", None, False, False
        self.todo, self.size = [], 0                # 안 잠근 것 — `["j", 사전]` 이나 `["o", 자리, 바이트]`. size 는 화면 글의 바이트
        self.sent, self.low, self.frames = 0, 0, []     # 잠근 마지막 번호, 창이 받았다고 한 번호, 그 사이의 (번호, 길이‖글)
        self.calls = 0                              # `down` 의 차례 — 새로 부르면 앞의 것은 빈손으로 돌아간다
        self.waits = 0                              # 지금 기다리는 `down`

    def aad(self, way):
        return f"{self.cid}|{way}".encode()

    def stale(self):
        now = _clock()
        return now - self.seen > QUIET_S or (not self.got and now - self.born > FIRST_S)

    def say(self, m, *, over=False):
        """창에 할 말. 거듭되는 말은 마지막 것만 남긴다 — 가려진 창이 오래 쌓아 두지 않게."""
        with self.cond:
            if self.dead or self.over:
                return
            if m["t"] in ("ack", "echo", "soon"):
                self.todo = [x for x in self.todo if x[0] != "j" or x[1]["t"] != m["t"]]
            self.todo.append(["j", m])
            self.over = over
            self.cond.notify_all()

    def show(self, at, b):
        """화면 글. 밀린 것이 상한을 넘으면 오래된 것부터 버린다."""
        with self.cond:
            if self.dead or self.over:
                return
            end = self.todo[-1] if self.todo else None
            if end and end[0] == "o" and end[1] + len(end[2]) == at and len(end[2]) + len(b) <= PIECE:
                end[2] += b
            else:
                self.todo += [["o", at + i, bytearray(b[i:i + PIECE])] for i in range(0, len(b), PIECE)]
            self.size += len(b)
            while self.size > PENDING_MAX:
                i = next(i for i, x in enumerate(self.todo) if x[0] == "o")
                cut = min(self.size - PENDING_MAX, len(self.todo[i][2]))
                del self.todo[i][2][:cut]
                self.todo[i][1] += cut
                self.size -= cut
                if not self.todo[i][2]:
                    del self.todo[i]
            self.cond.notify_all()

    def seal(self):
        """밀린 것을 답 하나의 몫까지 잠근다. `cond` 를 쥐고 부른다."""
        held = sum(len(f) for _n, f in self.frames)
        while self.todo and held < GIVE_MAX:
            x = self.todo.pop(0)
            if x[0] == "o":
                self.size -= len(x[2])
                body = b"o" + struct.pack(">Q", x[1]) + bytes(x[2])
            else:
                body = b"j" + json.dumps(x[1], ensure_ascii=False).encode("utf-8", "replace")
            self.sent += 1
            frame = termcrypt.seal(self.down_key, self.sent, self.aad("down"), body)
            self.frames.append((self.sent, struct.pack(">I", len(frame)) + frame))
            held += len(frame) + 4


# ── 채널 ───────────────────────────────────────────────────────────────────

def _shut(ch):
    """채널을 버린다. 몇 번 불러도 된다. 지킴이 연결도 끊어 「보는 창」이 아니게 한다."""
    with ch.cond:
        ch.dead, client, ch.client = True, ch.client, None
        ch.todo, ch.frames, ch.size = [], [], 0
        ch.cond.notify_all()
    with _REG:
        _chans.pop(ch.cid, None)
    if client is not None:
        client.close()


def _all():
    with _REG:
        return list(_chans.values())


def _sweep():
    """묵은 채널을 버린다. 셸에 붙은 것은 읽는 스레드가 스스로 보지만, 첫 글이 안 온 것과 끝난 것은 보는 스레드가 없다."""
    for ch in _all():
        if ch.stale():
            _shut(ch)
    left = _all()
    if len(left) >= CHANS_MAX:
        for ch in sorted(left, key=lambda c: (c.client is not None, c.got > 0, c.seen))[:len(left) - CHANS_MAX + 1]:
            _shut(ch)


def _find(cid):
    with _REG:
        ch = _chans.get(cid)
    if ch is None:
        return None
    if ch.stale():
        _shut(ch)
        return None
    ch.seen = _clock()
    return ch


def _refused(dev, relay):
    """지금 이 기기가 이 길로 열 수 없는 까닭(`off`·`device`·`domain`), 되면 빈 글."""
    with contextlib.closing(tracker.connect()) as conn:
        if not termkeys.on(conn):
            return "off"
        domain = defaults.get(conn, "term.domain")
    if termkeys.key_of(dev) is None:
        return "device"
    return "domain" if relay and not domain else ""


def _no(why):
    return termkeys.OFF if why == "off" else (403, {"why": why})


def _barred(cid, relay):
    """도메인으로 온 `up`·`down` 을 지금 안 받나. 안 받으면 그 채널도 버린다 — 설정을 끌 때의 훑기가 터졌으면 아직 살아 있다."""
    if not relay:
        return False
    with contextlib.closing(auth.light_connect()) as conn:
        if defaults.get(conn, "term.domain"):
            return False
    with _REG:
        ch = _chans.get(cid)
    if ch is not None:
        _shut(ch)
    return True


def _crowded(ch):
    """이 기기의 `down` 이 직접 주소에서 `CROWD` 개를 넘겨 기다리나(이것까지 세어)."""
    with _REG:
        return not ch.relay and sum(c.waits > 0 and c.dev == ch.dev and not c.relay for c in _chans.values()) > CROWD


def open_(body, *, relay):
    """`POST /term/open` `{"dev","pub","n"}` → (코드, `{"ch","pub","n"}`). 채널만 맺는다. 대상 PC 는 모른다."""
    try:
        m = json.loads(body or b"")
        dev, pub, n = m["dev"], base64.b64decode(m["pub"], validate=True), base64.b64decode(m["n"], validate=True)
        if not isinstance(dev, str):
            return ODD
    except (ValueError, TypeError, KeyError):
        return ODD
    why = _refused(dev, relay)
    key = None if why else termkeys.key_of(dev)
    if key is None:
        return _no(why or "device")
    mine = secrets.token_bytes(termcrypt.NONCE_LEN)
    try:
        with termcrypt.Pair() as pair:
            at = pair.pub
            keys = termcrypt.channel_keys(pair.shared(pub), key, termcrypt.transcript(pub, n, at, mine))
    except termcrypt.Bad:
        return ODD
    label = next((d["label"] for d in termkeys.devices() if d["id"] == dev), "")
    _sweep()
    ch = _Chan(dev, label, relay, keys)
    with _REG:
        _chans[ch.cid] = ch
    why = _refused(dev, relay)      # 위에서 잰 뒤에 끊었거나 껐으면 훑기가 이 채널을 못 봤을 수 있다
    if why:
        _shut(ch)
        return _no(why)
    return 200, {"ch": ch.cid, "pub": base64.b64encode(at).decode("ascii"), "n": base64.b64encode(mine).decode("ascii")}


def up(cid, body, *, relay):
    """`POST /term/up/<채널>` → (코드, 객체). 바로 앞 글과 바이트가 같으면 답만 다시 준다 — 같은 글쇠를 두 번 치지 않는다."""
    if _barred(cid, relay):
        return _no("domain")
    ch = _find(cid)
    if ch is None:
        return GONE
    with ch.turn:
        if ch.dead:
            return GONE
        if ch.last is not None and body == ch.last:
            return OK
        try:
            num, data = termcrypt.open_(ch.up_key, body, ch.aad("up"))
            m = json.loads(data)
            ok = num == ch.got + 1 and isinstance(m, dict)
        except ValueError:          # `termcrypt.Bad` 도 이것이다
            ok = False
        if ok:
            ch.got, ch.last = num, body
            try:
                ok = _first(ch, m) if num == 1 else _later(ch, m)
            except Exception as e:  # noqa: BLE001 — 무엇이 터져도 이 채널만 버린다
                _said("올라온 글을 못 다뤘다", e)
                ok = False
            ch.seen = _clock()
        if not ok:
            _shut(ch)
        return GONE if ch.dead else OK


def down(cid, after, *, relay):
    """`GET /term/down/<채널>?after=<번호>` → (코드, 바이트). `after` 뒤의 잠근 글, 없으면 `WAIT_S`(붐비면 `CROWD_S`)까지 기다렸다가 빈 글."""
    gone = 410, b'{"why": "gone"}'
    if _barred(cid, relay):
        return 403, b'{"why": "domain"}'
    ch = _find(cid)
    if ch is None:
        return gone
    now = time.monotonic()
    stop = None
    try:
        with ch.cond:
            ch.calls += 1
            mine = ch.calls
            ch.cond.notify_all()
            while True:
                if ch.dead:
                    return gone
                if ch.calls != mine:
                    return 200, b""
                if not ch.low <= after <= ch.sent:      # 늦게 온 옛 요청이나 지어낸 번호 — 이 요청만 거절한다
                    return gone
                ch.low = after
                ch.frames = [f for f in ch.frames if f[0] > after]
                ch.seal()
                if ch.frames:
                    return 200, b"".join(f for _n, f in ch.frames)
                if ch.over:
                    _shut(ch)                           # 끝났다는 말까지 받아 갔다
                    return gone
                ch.waits += 1                           # 먼저 세고 나서 재야 한꺼번에 온 것들이 서로를 본다
                try:
                    stop = stop or now + (CROWD_S if _crowded(ch) else WAIT_S)
                    left = stop - time.monotonic()
                    if not ch.got:
                        left = min(left, ch.born + FIRST_S - _clock() + 0.01)
                    if left <= 0:
                        return 200, b""
                    ch.cond.wait(left)
                finally:
                    ch.waits -= 1
    finally:
        ch.seen = _clock()


def _later(ch, m):
    """첫 글 뒤의 글. 거짓이면 채널을 버린다. 모르는 글은 흘려 넘긴다."""
    t, client = m.get("t"), ch.client
    if ch.over or client is None:
        return True
    want = {"key": ("n", "d"), "size": ("cols", "rows"), "touch": (), "end": ()}.get(t)
    if want is None:
        return True
    try:
        client.send({"t": t, **{k: m.get(k) for k in want}})
    except TimeoutError:            # 반만 갔을 수 있다
        return False
    except OSError:                 # 지킴이 쪽이 끊었다 — 읽는 스레드가 까닭을 말한다
        pass
    return True


def _first(ch, m):
    """첫 글 — 셸을 찾거나 띄워 붙는다. 거짓이면 채널을 버린다."""
    pc, size = m.get("pc"), [m.get("cols"), m.get("rows")]
    if m.get("t") != "attach" or not isinstance(pc, str) or not all(type(v) is int and 1 <= v <= 2000 for v in size):
        return False
    if not pcs._NAME_RE.fullmatch(pc):
        ch.say({"t": "fail", "why": "pc"}, over=True)
        return True
    with ch.cond:
        ch.pc = pc                  # PC 잠금보다 먼저 — 끄기와 끊기가 이 PC 도 훑게
    try:
        with _pc_lock(pc):
            said = _attach(ch, m, pc, size)
    finally:
        _changed()
    if said:
        ch.say(said, over=True)
    return not ch.dead


def _attach(ch, m, pc, size):
    """PC 잠금 안에서 셸에 붙는다 → 못 붙었으면 창에 할 말, 붙었으면 None."""
    why = _refused(ch.dev, ch.relay)
    if why or ch.dead:
        return {"t": "fail", "why": why or "off"}
    again, at, win = m.get("again") is True, None, m.get("win")
    live, started = _ask(pc), False
    if again:
        if live is None:
            return {"t": "end", "why": _settle(pc)}
        if live:                    # 빈 답이면 누가 쥐었나를 모른다 — 자리를 안 잇는다
            last = live.get("last")
            if not last or last.get("win") != win:
                return {"t": "taken", "by": _label(last)}
            at = m.get("at")
    elif live is None or m.get("new") is True:
        started = True
        said = _start(ch, pc, live)
        if said:
            return said
    who = {"dev": ch.dev, "label": ch.label, "win": win if isinstance(win, str) else ""}
    client, on = _join(pc, {"op": "attach", "who": who, "at": at if type(at) is int else None, "cols": size[0], "rows": size[1]})
    if client is None:
        if _ask(pc) is not None:
            return {"t": "fail", "why": "launch"}
        if started:                 # 붙기도 전에 끝났다(ssh 가 곧바로 255) — 그래도 연 것이라 적는다
            _log(ch, pc)
        return {"t": "end", "why": _settle(pc)}
    with ch.cond:
        if not ch.dead:
            ch.client = client
    if ch.client is None:           # 붙는 사이에 버려졌다
        client.close()
        return None
    meta = on.get("meta") or {}
    keep = _tune()
    ch.say({"t": "on", "pc": pc, "host": meta.get("host", ""), "keep": keep[0], **{k: on.get(k) for k in ("since", "fresh", "seq", "at")}})
    _log(ch, pc)
    if started:                     # 띄우는 사이에 시한을 바꿨으면 `retune` 이 이 지킴이를 못 봤을 수 있다
        _talk(_sock(pc), {"op": "set", "keep": keep[0], "idle": keep[1]})
    threading.Thread(target=_listen, args=(ch, client, pc, meta), name="term-read", daemon=True).start()
    return None


def _listen(ch, client, pc, meta):
    """지킴이가 내는 것을 채널에 쌓는다. 채널이 묵었는지도 여기서 본다 — 창이 사라지면 아무도 안 부르기 때문이다."""
    try:
        poll = select.poll()
        poll.register(client, select.POLLIN)
        while not ch.dead and not ch.over:
            if ch.stale():
                return _shut(ch)
            if not poll.poll(TICK_S * 1000):
                continue
            try:
                got = client.recv()
            except TimeoutError:
                continue
            if got is None:
                break
            if got[0] == "o":
                ch.show(got[1], got[2])
                continue
            m = got[1]
            t = m.get("t")
            if t == "taken":
                ch.say({"t": "taken", "by": _label(m.get("by"))}, over=True)
            elif t == "end":
                ch.say({"t": "end", "why": _why({**m, "meta": meta, "at": time.time()})}, over=True)
            elif t in ("ack", "echo", "soon"):
                ch.say(m)
        if ch.dead:
            return None
        with ch.cond:
            ch.client = None
        client.close()
        with _pc_lock(pc):          # 끝났으면 연 기록을 닫는다. `end` 없이 끊겼으면 여기서 까닭을 안다
            why = _settle(pc) if _ask(pc) is None else ""
        if not ch.over:
            if why:
                ch.say({"t": "end", "why": why}, over=True)
            else:
                _shut(ch)           # 셸은 살았는데 이 연결만 끊겼다 — 창이 새로 잇는다
    except Exception as e:          # noqa: BLE001 — 닫는 쪽이 소켓을 먼저 닫으면 여기로 온다
        if not ch.dead:
            _said("셸을 읽다가 멈췄다", e)
            _shut(ch)
    finally:
        client.close()
        _changed()


def _label(who):
    return str((who or {}).get("label") or "") if isinstance(who, dict) else ""


# ── 지킴이 ─────────────────────────────────────────────────────────────────

def _pc_lock(pc):
    with _REG:
        return _pc_locks.setdefault(pc, threading.Lock())


def _changed():
    global _ver
    with _REG:
        _ver += 1


def _dir():
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.join(run, "watchdog-term") if os.path.isdir(run) else os.path.join(tempfile.gettempdir(), f"watchdog-term-{os.getuid()}")


def _tag():
    """이 관제소의 것이라는 머리. DB 의 자리까지 넣어, 사본 DB 로 뜬 콘솔과 시험이 운영의 셸을 보지도 닫지도 못한다."""
    return config.unit_name("term") + "." + hashlib.sha256(os.path.realpath(tracker.DB_PATH).encode()).hexdigest()[:8] + "."


def _base(pc):
    return os.path.join(_dir(), _tag() + hashlib.sha256(pc.encode()).hexdigest()[:12])


def _sock(pc):
    return _base(pc) + ".s"


def _files(tail):
    """이 관제소의 소켓(`.s`)이나 끝 파일(`.end`) 길들."""
    tag, d = _tag(), _dir()
    try:
        return [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.startswith(tag) and f.endswith(tail)]
    except OSError:
        return []


def _talk(sock, m, timeout=ASK_S):
    """지킴이에 한 번 묻는다 → 답, 산 지킴이가 없으면 None, 있는데 답을 안 하면 `{}`."""
    try:
        c = termhold.Client(sock, timeout)
    except (FileNotFoundError, ConnectionRefusedError):
        return None
    except OSError:
        return {}
    try:
        c.send(m)
        got = c.recv()
        return None if got is None else got[1]
    except ConnectionError:
        return None
    except (OSError, ValueError):
        return {}
    finally:
        c.close()


def _ask(pc):
    return _talk(_sock(pc), {"op": "ask"})


def _asks():
    """산 지킴이들의 답. 답을 안 하는 것은 `{}`."""
    return [got for got in (_talk(s, {"op": "ask"}) for s in _files(".s")) if got is not None]


def _pc_of(got):
    meta = got.get("meta")
    pc = meta.get("pc") if isinstance(meta, dict) else None
    return pc if isinstance(pc, str) else ""


def _join(pc, m):
    """창으로 붙는다 → (연결, `on`), 못 붙으면 (None, None)."""
    client = None
    try:
        client = termhold.Client(_sock(pc), LINK_S)
        client.send(m)
        got = client.recv()
        if got is not None and got[0] == "j" and got[1].get("t") == "on":
            return client, got[1]
    except (OSError, ValueError):
        pass
    if client is not None:
        client.close()
    return None, None


def _tune():
    """(살리는 분, 안 쓰면 닫는 분)."""
    with contextlib.closing(tracker.connect()) as conn:
        return int(defaults.get(conn, "term.keep_min")), int(defaults.get(conn, "term.idle_min"))


def _command(pc):
    """(명령, 끝 파일에 실을 것), 붙을 수 없는 곳이면 None."""
    with contextlib.closing(tracker.connect()) as conn:
        place = next((p for p in termhosts.places(conn, pcs.current_board()) if p["name"] == pc), None)
    if place is None:
        return None
    try:
        cmd = termhosts.argv(place)
    except termhosts.Refused:
        return None
    return cmd, {"pc": pc, "host": place["host"], "local": place["kind"] == "pc" and place["target"] == "local"}


def _start(ch, pc, live):
    """셸을 새로 띄운다(PC 잠금 안에서, `ch` 는 청한 채널). `live` 가 있으면 먼저 끝낸다. 못 띄웠으면 창에 할 말, 떴으면 None."""
    got = _command(pc)
    if got is None:
        return {"t": "fail", "why": "pc"}
    full = _seat(pc)
    if full:
        return full
    try:
        if ch.dead:                 # 이 뒤에 버려지면 끄는 쪽이 자리를 본다. 앞에 버려졌으면 채널도 자리도 못 봤을 수 있다
            return {"t": "fail", "why": "off"}
        if live is not None and not _kill(pc, "user"):
            return {"t": "fail", "why": "launch"}
        _settle(pc)
        run = secrets.token_hex(6)
        end, keep = f"{_base(pc)}-{run}.end", _tune()
        cmd = [sys.executable, HOLD, "--sock", _sock(pc), "--end", end, "--keep", str(keep[0]), "--idle", str(keep[1]),
               "--meta", json.dumps({**got[1], "run": run, "born": int(time.time())}), "--", *got[0]]
        if _launch(cmd, _unit(run)):
            stop = time.monotonic() + LAUNCH_S
            while time.monotonic() < stop:
                if os.path.exists(end) or _ask(pc) is not None:
                    return None
                time.sleep(0.02)
        return {"t": "fail", "why": "launch"}
    finally:
        with _SEATS:
            _seated.discard(pc)


def _seat(pc):
    """자리를 맡는다. 산 셸이 이미 `SHELLS_MAX` 개면 가장 오래 조용한 셸을 말한다. 맡은 자리는 지킴이가 답한 뒤에 놓으므로 둘이 겹쳐 세도 안 모자란다."""
    with _SEATS:
        others = [a for a in _asks() if _pc_of(a) != pc]
        if len(others) + len(_seated - {_pc_of(a) for a in others} - {pc}) >= SHELLS_MAX:
            old = max(others, key=lambda a: a.get("quiet") or 0, default={})
            return {"t": "full", "pc": _pc_of(old), "quiet": int(old.get("quiet") or 0)}
        _seated.add(pc)
    return None


def _launch(argv, unit):
    """지킴이를 콘솔 밖에 띄운다 → 됐나. 유닛은 `KillMode=process` 다 — 기본값이면 셸 안에서 띄운 tmux 가 지킴이와 함께 죽는다(실측 2027-01-01).
    사용자 systemd 가 없는 자리(컨테이너)에서는 떼어 띄운다."""
    home = os.path.expanduser("~")
    try:
        if not claude_run.systemd_user_ok():
            subprocess.Popen(argv, cwd=home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return True
        env = {"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", **os.environ}
        more = [f"--setenv={k}={os.environ[k]}" for k in ("WATCHDOG_HOME", "WATCHDOG_PC_ADDR") if os.environ.get(k)]       # `bin/pc-ssh` 가 읽는다
        p = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", f"--unit={unit}", "--property=KillMode=process",
                            "--description=관제소 터미널", f"--working-directory={home}", "--setenv=TERM=xterm-256color", *more, "--", *argv],
                           env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=LAUNCH_S)
    except (OSError, subprocess.SubprocessError) as e:
        _said("지킴이를 못 띄웠다", e)
        return False
    if p.returncode:
        print(f"termdoor: 지킴이를 못 띄웠다 — systemd-run rc={p.returncode}", file=sys.stderr, flush=True)
    return p.returncode == 0


def _kill(pc, why, dev=None):
    """셸을 닫고 다 닫힐 때까지 기다린다 → 이제 셸이 없나. `dev` 를 주면 그 기기가 쥔 것만 닫는다."""
    try:
        c = termhold.Client(_sock(pc), KILL_S)
    except (FileNotFoundError, ConnectionRefusedError):
        return True
    except OSError:
        return False
    try:
        c.send({"op": "kill", "why": why, **({} if dev is None else {"dev": dev})})
        got = c.recv()
        if got is not None and not got[1].get("ok"):
            return False
        while got is not None:
            got = c.recv()
        return True
    except ConnectionError:
        return True
    except (OSError, ValueError):
        return False
    finally:
        c.close()


def units():
    """산 지킴이들의 유닛 이름 — `bin/uninstall` 이 멈춘다. DB 의 자리로 가르므로 다른 벌과 사본 콘솔의 것은 없다. 답을 안 하는 지킴이는 이름을 모른다."""
    runs = [(a.get("meta") or {}).get("run") for a in _asks()]
    return [_unit(r) for r in runs if isinstance(r, str) and re.fullmatch(r"[0-9a-f]{12}", r)]


def _unit(run):
    return config.unit_name(f"watchdog-term-{run}")


# ── 연 기록 ────────────────────────────────────────────────────────────────

def _log(ch, pc):
    """붙은 기기를 적는다(PC 잠금 안에서). 그 셸을 마지막으로 쥔 기기가 이 기기면 새 줄이 아니다. 새 줄이면 앞 기기의 줄을 닫는다 — 새 줄부터 적으므로
    중간에 터져도 열린 줄이 없어지지는 않는다."""
    try:
        with contextlib.closing(tracker.connect()) as conn:
            had, now = conn.execute("SELECT id, dev FROM term_log WHERE pc=? AND closed='' ORDER BY id DESC", (pc,)).fetchall(), time.time()
            if not had or had[0][1] != ch.dev:
                termhosts.log_open(conn, {"name": pc}, ch.dev, ch.label, "domain" if ch.relay else "direct", now)
                for i, _dev in had:
                    termhosts.log_close(conn, i, "taken", now)
    except Exception as e:          # noqa: BLE001 — 기록이 안 돼도 터미널은 된다
        _said("연 기록을 못 적었다", e)


def _why(end):
    """끝 파일의 까닭 → 사람에게 말할 까닭. 곧바로 255 로 끝난 ssh 는 「안 닿음」이다."""
    why, meta = end.get("why"), end.get("meta") if isinstance(end.get("meta"), dict) else {}
    born, at = meta.get("born"), end.get("at")
    if (why == "exit" and end.get("rc") == 255 and not meta.get("local") and isinstance(born, int) and isinstance(at, (int, float))
            and at - born <= UNREACH_S):
        return "unreach"
    return why if why in termhold.WHYS else "exit"


def _end_of(path):
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _settle(pc):
    """끝난 셸의 연 기록을 닫고 끝 파일을 지운다 → 끝난 까닭. PC 잠금을 쥐고, 산 지킴이가 없을 때만 부른다. DB 에 못 적으면 끝 파일을 남긴다."""
    files = [f for f in _files(".end") if f.startswith(_base(pc) + "-")]
    end = max(map(_end_of, files), key=lambda e: e.get("at") or 0, default={})
    why = _why(end) if end else ""
    try:
        with contextlib.closing(tracker.connect()) as conn:
            for (i,) in conn.execute("SELECT id FROM term_log WHERE pc=? AND closed=''", (pc,)).fetchall():
                termhosts.log_close(conn, i, why or "exit", end.get("at") or time.time())
            if not why:             # 다른 스레드가 먼저 닫았다
                r = conn.execute("SELECT why FROM term_log WHERE pc=? ORDER BY id DESC LIMIT 1", (pc,)).fetchone()
                why = r[0] if r else ""
    except Exception as e:          # noqa: BLE001 — 다음 `reap` 이 다시 한다
        _said("연 기록을 못 닫았다", e)
        return why or "exit"
    for f in files:
        with contextlib.suppress(OSError):
            os.unlink(f)
    return why or "exit"


def reap(live=None):
    """셸은 끝났는데 아직 열린 줄을 닫는다. `live` 는 방금 물어본 산 PC 들이다."""
    live = {_pc_of(a) for a in _asks()} if live is None else live
    with contextlib.closing(tracker.connect()) as conn:
        todo = {r[0] for r in conn.execute("SELECT DISTINCT pc FROM term_log WHERE closed=''")}
    for f in _files(".end"):
        pc = _pc_of(_end_of(f))
        if pc:
            todo.add(pc)
        else:
            with contextlib.suppress(OSError):
                os.unlink(f)
    for pc in todo - live:
        lock = _pc_lock(pc)
        if lock.acquire(blocking=False):        # 못 잡으면 누가 띄우거나 닫는 중이다 — 그쪽이 적는다
            try:
                if _ask(pc) is None:
                    _settle(pc)
            finally:
                lock.release()


# ── 목록과 닫기 ────────────────────────────────────────────────────────────

def shells():
    """산 셸들 — `pc`·`since`(epoch 초)·`dev`·`dev_label`(마지막에 붙은 기기)·`quiet`(글이 안 오간 초)·`viewing`(지금 보는 창이 있나). 1초 기억한다."""
    global _listed
    with _LISTING:
        now = time.monotonic()
        if _listed and _listed[0] == (_ver, _tag()) and now - _listed[1] < LIST_S:
            return [dict(r) for r in _listed[2]]
        ver = _ver, _tag()
        _sweep()
        asks = [a for a in _asks() if _pc_of(a)]
        try:
            reap({_pc_of(a) for a in asks})
        except Exception as e:      # noqa: BLE001 — 기록을 못 닫아도 목록은 낸다
            _said("연 기록을 못 닫았다", e)
        rows = [{"pc": _pc_of(a), "since": a.get("since"), "dev": (a.get("last") or {}).get("dev", ""), "dev_label": _label(a.get("last")),
                 "quiet": a.get("quiet"), "viewing": bool(a.get("viewer"))} for a in asks]
        _listed = ver, now, rows
        return [dict(r) for r in rows]


def end(pc, why):
    """그 PC 의 셸을 닫는다 → 이제 셸이 없나."""
    return _end_one(pc, why, None)


def _end_one(pc, why, dev):
    try:
        with _pc_lock(pc):
            gone = _kill(pc, why, dev)
            if gone:
                _settle(pc)
            return gone
    finally:
        _changed()


def _opened(dev):
    """열린 줄이 있는 PC 들 — 답을 안 하는 지킴이는 어느 PC 인지 안 말하니 여기서 안다. `dev` 를 주면 그 기기가 쥔 것만."""
    try:
        with contextlib.closing(tracker.connect()) as conn:
            return {r[0] for r in conn.execute("SELECT DISTINCT pc FROM term_log WHERE closed='' AND (? IS NULL OR dev=?)", (dev, dev))}
    except Exception as e:          # noqa: BLE001 — 기록을 못 읽어도 답하는 셸은 닫는다
        _said("연 기록을 못 읽었다", e)
        return set()


def _end_many(chans, why, dev):
    """채널들과 셸들을 닫는다 → 끝났는지 모르는 셸의 PC 들. 부르기 전에 설정이나 기기 파일이 바뀌어 있어야 한다(머리의 「잠금」)."""
    for ch in chans:
        with ch.cond:
            free = ch.client is None and not ch.over
        if free:                    # 아직 안 붙었다 — 붙는 중이면 붙고 나서 놓는다
            _shut(ch)
    with _SEATS:
        seated = set(_seated)       # 띄우는 중인데 채널을 잃은 것 — 아직 답하는 지킴이도 없다
    names = ({ch.pc for ch in chans if ch.pc} | seated | _opened(dev)
             | {_pc_of(a) for a in _asks() if dev is None or (a.get("last") or {}).get("dev") == dev}) - {""}
    gone = set()

    def one(pc):
        if _end_one(pc, why, dev) or (dev is not None and _others(pc, dev)):
            gone.add(pc)
    work = [threading.Thread(target=one, args=(pc,), daemon=True) for pc in names]
    for t in work:
        t.start()
    for t in work:
        t.join(KILL_S + LAUNCH_S)
    for ch in chans:                # 닫혔다는 말이 채널에 들어올 틈을 준다. 안 오면 그냥 버린다
        with ch.cond:
            ch.cond.wait_for(lambda ch=ch: ch.over or ch.dead, 2)
            left = not ch.over and not ch.dead
        if left:
            _shut(ch)
    return sorted(names - gone)


def _others(pc, dev):
    """다른 기기가 쥔 셸인가 — 그래서 안 닫은 것은 못 닫은 것이 아니다. 답을 안 하면 아니다."""
    got = _ask(pc)
    return got is None or (bool(got) and (got.get("last") or {}).get("dev") != dev)


def end_device(dev_id):
    """그 기기의 채널을 모두 닫고, 지금 쥔 셸만 닫는다 → 끝났는지 모르는 셸의 PC 들. 다른 기기가 넘겨받은 셸은 그대로이고 세지 않는다.
    기기 파일에서 지운 뒤에 부른다."""
    return _end_many([ch for ch in _all() if ch.dev == dev_id], "device", dev_id)


def end_all(why):
    """채널과 셸을 모두 닫는다 → 끝났는지 모르는 셸의 PC 들."""
    return _end_many(_all(), why, None)


def retune():
    """산 지킴이에 지금의 시한 둘을 알린다 — 지킴이는 설정을 스스로 읽지 않는다."""
    keep, idle = _tune()
    for s in _files(".s"):
        _talk(s, {"op": "set", "keep": keep, "idle": idle})


def _follow():
    """설정의 지금 값을 산 셸과 채널에 맞춘다. 값이 아니라 형편을 보고 하므로 겹쳐 불려도 마지막 값이 남는다."""
    try:
        with _FOLLOWING:
            with contextlib.closing(tracker.connect()) as conn:
                live, domain = termkeys.on(conn), defaults.get(conn, "term.domain")
            if not live:
                termkeys.GATE.stop()
                return end_all("off")
            if not domain:
                for ch in _all():
                    if ch.relay:
                        _shut(ch)
            retune()
    except Exception as e:          # noqa: BLE001 — 뒤에서 도는 스레드다
        _said("바뀐 설정을 셸에 못 알렸다", e)


def _saved(key):
    """설정을 쓴 뒤(`defaults.AFTER`) — 저장한 사람을 세워 두지 않게 뒤에서 한다. 셸도 채널도 띄우는 중인 것도 열린 받기도 없으면 할 일이 없다."""
    if key in KEYS and (_all() or _seated or _files(".s") or termkeys.GATE.state()["open"]):
        threading.Thread(target=_follow, name="term-follow", daemon=True).start()


defaults.AFTER.append(_saved)


def start():
    """콘솔이 뜰 때 — 없는 사이에 끝난 셸의 기록을 닫고, 그사이 바뀐 설정을 산 셸에 맞춘다."""
    def boot():
        try:
            reap()
        except Exception as e:      # noqa: BLE001
            _said("연 기록을 못 닫았다", e)
        if _files(".s"):
            _follow()
    threading.Thread(target=boot, name="term-boot", daemon=True).start()
