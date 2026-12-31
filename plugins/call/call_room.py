"""통화 방(이슈 #20871, 설계 4.3~4.9) — 통화 하나의 차례를 쥐는 상태 기계. 엔진, 앞 담당, 기록, 넘기기, 이슈 살피기는 모두 밖에서 넣어 준다.

짜임
- 들어오는 일(소리 조각, 엔진의 사건, 앞 담당의 문장, 누름)은 모두 줄에 서고 **방 스레드 하나**가 차례로 다룬다. 그래서 상태에는 잠금이 없다.
- 잠금(`_cond`)은 내려가는 줄 하나만 지킨다. 쥔 채 밖을 부르지 않는다.
- 느릴 수 있는 일은 갈래 스레드가 하고 결과를 줄에 다시 세운다: `brain`(상태 한 장과 앞 담당), `db`(기록과 넘기기), `watch`(이슈 살피기).
  DB 가 잠기거나 넘기기가 새 회차를 띄우느라 늦어도 소리 올리기와 끼어들기는 안 밀린다.

말의 이름
- 말(`_Utter`)은 사람이 지금 하는 말, 대답(`_Ans`)은 통화가 하는 말이다. `pre` 는 말이 끝나기 전에 미리 짓는 대답이고 `ans` 는 내보내는 대답이다.
- 맡기기(`_Hold`)는 세션에 넘기기 전에 취소를 기다리는 말이다.

오간 말의 글은 로그와 예외 글에 싣지 않는다."""
import base64
import collections
import itertools
import json
import queue
import re
import secrets
import sys
import threading
import time

import call_turn

KEEP = 400              # 내려가는 줄을 이만큼 쥔다
TICK = 4.0              # 조용할 때 긴 응답이 산 것을 알리는 틈. 닫힌 탭은 두 번 써야 알고 30초는 그때부터 세니, 이 값이 「닫으면 30초」를 늦춘다
NET = 30.0              # 올라오는 것도 내려받는 것도 없이 이만큼이면 끊긴 것이다
STALE = 150.0           # 긴 응답이 열려 있어도 이만큼 아무것도 안 올라오면 사라진 화면이다. 화면은 조용해도 10초마다 음소거 값을 보내는데,
                        # 가려진 폰은 120초까지 서 있고 뒤로 간 창의 시계는 1분에 한 번까지 느려져 그보다 길어야 한다
LONG = 3600.0           # 통화 하나의 끝
WARN = 30.0             # 말이 없어 끝내기 전에 이만큼 앞서 알린다
QUIET = 2.0             # 결과와 카드는 사람도 대답도 이만큼 조용할 때 말한다
HEARD = 2.0             # 다 들었다는 소식이 안 오면 소리 길이 + 이만큼 뒤에 들은 것으로 친다
GAP = 1.0               # 빈 조각 번호를 기다리는 시간
PARTS = 600             # 차례를 기다리는 조각의 상한(2분)
SLOW = 4.0              # 대답이 이만큼 안 나오면 소리 신호를 낸다
SAY = 15.0              # 문장 하나의 소리가 이만큼 안 오면 글만 내보낸다
GREET = 4.0             # 첫마디가 이만큼 늦으면 짧은 말로 갈음한다
READY = 45.0            # 엔진이 모델을 올리는 시한
TAIL = 1.5              # 끊긴 대답에 넘김 표시가 있나를 이만큼 기다린다
ECHO = 1.5              # 대답이 끝나고 이만큼 안에 시작한 말은 되울림일 수 있다
DEFER = 15.0            # 사람이 말하는 중이라 미룬 맡기기도 이만큼 지나면 나간다
MISS = 0.8              # 글 없이 끝난 말이 소리 난 시간으로 이보다 짧으면 못 들었다고 하지 않는다. 기침이나 문소리다
OVER = 10               # 둘레 소리보다 이만큼(dB) 도드라져야 말이다. 지하철 소음을 말로 잘못 친 셋은 3~7, 사람의 말은 23~47 이었다
POLL = 1.5              # 이슈를 살피는 틈

GREETING = "(통화가 이어졌다. '듣고 있어요. 지금은 …' 꼴의 한 문장으로만 첫마디를 한다. '지금은' 뒤에는 상태 한 장의 「세션이 지금」 줄만 쓴다.)"
RESULT = "(세션이 일을 마쳤다. 상태 한 장의 마지막 답을 두 문장으로 들려준다.)"
LISTENING = "듣고 있어요."
MISHEARD = "잘 못 들었어요. 한 번만 더 말해 주세요."
CANCELED = ("네, 취소했어요.",)
SORRY = "지금은 대답을 못 만들었어요. 한 번만 다시 말해 주세요."
IDLE = ("말이 없어서 곧 통화를 끝낼게요.",)
ENDS = {"user": "통화를 끝냈어요", "idle": "말이 없어 통화를 끝냈어요", "long": "한 시간이 되어 통화를 끝냈어요", "net": "연결이 끊겨 통화를 끝냈어요",
        "closed": "이슈가 닫혀 통화를 끝냈어요", "moved": "통화는 그 기기에서 이어져요", "engine": "통화 엔진이 멎었어요"}
UNDECIDED = "undecided"     # 기록의 `hand` — 맡길 말인지 아직 모른다. 이 줄은 어느 글에도 실리지 않는다(`calllog`)
COUNT = ("", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉", "열")

_HANGUL = re.compile(r"[가-힣]")
_ids = itertools.count(1)       # 대답 번호. 엔진의 접속을 통화끼리 이어 쓰므로 방마다 1부터 세면 앞 통화의 소리가 섞인다


def ogg_secs(data):
    """Ogg Opus 의 길이(초) — 마지막 쪽에 적힌 표본 수. 못 읽으면 0."""
    at = data.rfind(b"OggS")
    if at < 0 or len(data) < at + 14:
        return 0.0
    return max(0.0, (int.from_bytes(data[at + 6:at + 14], "little", signed=True) - 312) / 48000)


def _num(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


class _Line:
    """오간 말 한 줄. `row` 는 기록의 번호이고 `db` 갈래만 만진다."""

    def __init__(self, no, who, text=""):
        self.no, self.who, self.text = no, who, text
        self.hand, self.heard, self.row = "", None, 0

    def cell(self):
        return {"who": self.who, "text": self.text, "heard": self.heard, "hand": self.hand}


class _Utter:
    def __init__(self, spoken):
        self.spoken = spoken        # 되울림일 수 있는 글. 빈 글이면 되울림이 아니다
        self.line = None            # 첫 낱말이 사람 말로 가려지면 선다


class _Said:
    def __init__(self, text):
        self.text, self.snd, self.secs, self.asked, self.heard = text, None, 0.0, None, False


class _Ans:
    def __init__(self, kind, q="", lines=()):
        self.id, self.kind, self.q, self.lines = next(_ids), kind, q, list(lines)
        self.n = None               # 앞 담당의 번호(`brain` 갈래만 만진다)
        self.said, self.out = [], 0         # 문장들, 내보낸 수
        self.line = self.hold = None
        self.done = self.hand = self.closed = self.released = self.dead = self.cut = self.slow = False
        self.cancel = None          # 끊긴 대답에만 — 「취소해」가 넘김 표시보다 먼저 왔을 때, 그때 기다리던 앞의 맡기기
        self.since = self.play_end = 0.0

    def text(self):
        return " ".join(s.text for s in self.said)


class _Hold:
    """`lines` 는 이 글이 된 말 모두다(쉬었다 이어 말하면 여럿). 화면의 취소는 마지막 줄 `line` 에 선다. `back` 은 되짚은 말이다."""

    def __init__(self, lines, text, back):
        self.lines, self.line, self.text, self.back, self.due = lines, lines[-1], text, back, None


class _Buf:
    """기기 하나로 내려가는 줄들. 방의 `_cond` 가 지킨다."""

    def __init__(self):
        self.items, self.n, self.shut, self.epoch = collections.deque(maxlen=KEEP), 0, False, 0

    def put(self, item):
        if item["t"] == "hear" and self.items:
            for k in range(len(self.items) - 1, max(-1, len(self.items) - 9), -1):      # 자라던 말은 마지막 꼴만 쥔다
                if self.items[k]["t"] == "hear" and self.items[k]["line"] == item["line"]:
                    del self.items[k]
                    break
        if item["t"] == "voice":        # 소음에 켜졌다 꺼졌다 하는 것이 오간 말을 밀어내지 않게 마지막 것만 쥔다
            for k in range(len(self.items) - 1, -1, -1):
                if self.items[k]["t"] == "voice":
                    del self.items[k]
                    break
        self.n += 1
        self.items.append({"n": self.n, **item})


class _Lanes:
    """갈래마다 스레드 하나 — 같은 갈래의 일은 맡긴 차례대로 돈다."""

    def __init__(self):
        self.q = {}

    def do(self, name, fn):
        if name not in self.q:
            self.q[name] = queue.SimpleQueue()
            threading.Thread(target=self._run, args=(self.q[name],), name=f"call-{name}", daemon=True).start()
        self.q[name].put(fn)

    @staticmethod
    def _run(q):
        while (fn := q.get()) is not None:
            fn()

    def stop(self, last):
        """남은 일을 마저 하고 끝낸다. `last` 는 갈래마다 마지막에 한 번 — DB 연결은 연 스레드가 닫아야 한다."""
        for q in self.q.values():
            q.put(last)
            q.put(None)


class _NoTrace:
    def note(self, kind, **nums):
        pass

    def part(self, seq, data):
        pass

    def close(self, why):
        pass


class Room:
    """`engine` `call_link.Engine` · `brain` `call_brain.Brain` · `hand(글) -> {state, mid, why}` · `clock() -> 초` · `settings` `calllog.settings`.
    `store`: `open()` · `add(who, 글, hand) -> 번호` · `set(번호, **칸)` · `close(까닭)`(모두 `db` 갈래에서).
    `watch`: `sheet(줄들, name=이름, missed=글이 안 된 말의 수) -> 글`(`brain` 갈래) · `poll() -> {"done": 글|None, "cards": [제목], "typed": [글], "closed": bool}`(`watch` 갈래, 새것만).
    `trace`: `note(종류, **수)` · `part(차례, 조각)`(방의 스레드) · `close(까닭)`(`db` 갈래) — 말을 놓친 자리를 가리는 숫자(`call_trace`). 없어도 된다.
    둘 다 `shut()` 은 갈래마다 끝에 한 번. `on_end(방)` 은 통화가 끝나 자리가 비었을 때다. 맡긴 말을 마저 넘기느라 방은 더 살 수 있다."""

    def __init__(self, iid, who, device, *, engine, brain, store, hand, watch, clock=time.monotonic, settings=None, on_end=None, lanes=None, trace=None, run=True):
        s = settings or {}
        self.iid, self.who, self.device = iid, who, device
        self.engine, self.brain, self.store, self.hand, self.watch, self.clock = engine, brain, store, hand, watch, clock
        self.on_end, self.lanes, self.trace = on_end, lanes or _Lanes(), trace or _NoTrace()
        self.tap, self.mute_result = s.get("call.barge") == "tap", s.get("call.result") == "text"
        self.idle, self.hold_s = _num(s.get("call.idle"), 5.0) * 60, _num(s.get("talk.hold_s"), 5.0)
        self.name = " ".join(str(s.get("call.name") or "").split())
        self.opts = {"pause": _num(s.get("call.pause"), 0.9), "voice": s.get("call.voice") or "F1", "rate": _num(s.get("talk.voice_rate"), 1.0)}
        now = clock()
        self.t0 = self.seen = self.last_talk = self.quiet = now
        self.cid = secrets.token_hex(16)
        self._cond = threading.Condition()
        self._bufs = {self.cid: _Buf()}
        self._q = queue.SimpleQueue()
        self.linked = 0                 # 지금 기기의 긴 응답이 열려 있나
        self.paused = False             # 화면이 가려져 소리가 서 있나. 그동안의 대답은 못 들은 것이다
        self.s, self.ended, self.over = "", "", False
        self.ready, self.lost, self.ready_by = False, 0, now + READY
        self.next, self.parts, self.gap_at, self.fresh = 1, {}, None, False
        self.no = 0                     # 줄 번호
        self.talk = []                  # 오간 말(`_Line`). 상태 한 장에 싣는다
        self.voice, self.cur, self.pre, self.ans, self.tail, self.tail_at = False, None, None, None, None, 0.0
        self.cut_at, self.cutting = None, False         # 「지금 보내기」 — (이 조각까지 받으면 끝낸다, 누른 때), 엔진의 답을 기다리나
        self.missed = 0                 # 마지막으로 알아들은 말 뒤로 글이 안 된 말의 수
        self.last_ans = (now - 99, "")          # 마지막 대답이 끝난 때와 그 글(되울림 가리기)
        self.unanswered = []            # 대답 소리가 나기 전에 이어 말한 앞말
        self.waiting = []               # `tap` 에서 대답을 듣는 중에 한 말. 대답이 끝나면 묻는다
        self.asks = []                  # 끊긴 대답의 넘김 표시를 기다리는 물음
        self.holds, self.sending = [], 0
        self.open = []                  # 기록에 `UNDECIDED` 로 적힌 줄. `_settle` 만 푼다
        self.n_hand, self.news = 0, collections.deque()
        self.warned = None
        self.polling, self.poll_at = False, now
        self._state("dial")
        self.lanes.do("db", self._safe(store.open))
        engine.open(self.opts, self._heard_engine)
        self.greet = self._ask("note", GREETING)
        if run:
            threading.Thread(target=self._loop, name="call-room", daemon=True).start()

    # ── 밖에서 부르는 것(어느 스레드든) ──
    def _post(self, *ev):
        self._q.put(ev)

    def _heard_engine(self, head, data=b""):
        self._post("engine", head, data)

    def up(self, cid, seq, data):
        self._post("up", cid, seq, data)

    def _call(self, *ev):
        box = queue.SimpleQueue()
        self._post(*ev, box)
        try:
            return box.get(timeout=3)
        except queue.Empty:
            return {"ok": False, "why": "통화가 끝났어요" if self.ended else "통화가 답하지 않아요"}

    def act(self, cid, name, fields):
        if self.over or cid != self.cid:
            return {"ok": name == "end", "why": "" if name == "end" else "통화가 끝났어요"}
        return self._call("act", name, fields)

    def take(self, device):
        """다른 기기로 옮긴다 → 새 `cid`, 끝난 통화면 None."""
        return self._call("take", device).get("call")

    def leave(self, why, text=""):
        """밖에서 끝낸다(다른 이슈로 옮길 때). 돌아오면 `on_end` 까지 불렸다."""
        self._call("leave", why, text)

    def knows(self, cid):
        """이 통화의 것인가. 옮기기 전의 번호도 안다."""
        with self._cond:
            return cid in self._bufs

    def now(self):
        with self._cond:
            return {"call": self.cid, "iid": self.iid, "device": self.device, "secs": int(self.clock() - self.t0), "state": self.s}

    def down(self, cid, after, tick=TICK):
        """그 기기의 `after` 뒤 줄들을 NDJSON 바이트로. 같은 기기가 다시 붙으면 앞 응답은 끝난다 — 죽은 연결이 산 것처럼 세지 않게."""
        with self._cond:
            buf = self._bufs[cid]
            buf.epoch += 1
            mine = buf.epoch
            self._cond.notify_all()
        self._post("link", cid, 1)
        try:
            yield b'{"t": "tick"}\n'       # 새 줄이 없는 조용한 통화도 이어진 것을 화면이 바로 안다. 줄이 와야 화면의 30초 시계가 멎는다
            while True:
                with self._cond:
                    items = [i for i in buf.items if i["n"] > after]
                    if not items:
                        if buf.shut or mine != buf.epoch:
                            return
                        self._cond.wait(tick)
                        items = [i for i in buf.items if i["n"] > after]
                        if not items and not buf.shut and mine == buf.epoch:
                            items = [{"t": "tick"}]
                    items = [dict(i) for i in items]
                for item in items:
                    after = item.get("n", after)
                    yield (json.dumps(item, ensure_ascii=False) + "\n").encode()
        finally:
            self._post("link", cid, -1)

    # ── 방 스레드 ──
    def _loop(self):
        while not self.over:
            try:
                ev = self._q.get(timeout=0.1)
            except queue.Empty:
                ev = None
            self._step(ev)

    def pump(self):
        """줄에 선 것을 모두 다루고 때를 한 번 본다(시험은 스레드 없이 이것을 부른다)."""
        while not self._q.empty():
            self._step(self._q.get())
        self._step(None)

    def _step(self, ev):
        try:
            if ev is not None:
                getattr(self, "_on_" + ev[0])(*ev[1:])
            self._settle()              # 때보다 먼저 — 끝난 방의 `_tick` 은 갈래를 닫아, 그 뒤의 쓰기는 안 돈다
            self._tick(self.clock())
        except Exception as e:  # noqa: BLE001 — 사건 하나가 져도 통화는 잇는다. 예외 글에는 오간 말이 들 수 있다
            tb = e.__traceback__
            while tb.tb_next:
                tb = tb.tb_next
            print(f"call-room: {ev[0] if ev else 'tick'} 에서 {type(e).__name__} ({tb.tb_lineno}줄)", file=sys.stderr, flush=True)

    def _safe(self, fn, fail=None):
        def run():
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                print(f"call-room: 갈래 일 실패 {type(e).__name__}", file=sys.stderr, flush=True)
                if fail:
                    fail()
        return run

    # ── 내려보내기 ──
    def _emit(self, t, **cells):
        with self._cond:
            self._bufs[self.cid].put({"t": t, **cells})
            self._cond.notify_all()

    def _state(self, s):
        if s == self.s or self.ended:
            return
        with self._cond:
            self.s = s
        self._emit("state", s=s)

    def _rest(self):
        """지금 있을 자리."""
        a = self.ans
        self._state("dial" if not self.ready else "listen" if a is None or (a is self.greet and not a.out) else "speak" if a.out else "think")

    def _line(self, who, text=""):
        self.no += 1
        return _Line(self.no, who, text)

    def _keep(self, line, **cells):
        """기록의 줄을 고친다."""
        self.lanes.do("db", self._safe(lambda: line.row and self.store.set(line.row, **cells)))

    def _write(self, line, undecided=False):
        """말 한 줄을 오간 말과 기록에 더한다. `undecided` 는 적는 순간부터 다른 글에 못 실리게 한다."""
        self.talk.append(line)
        del self.talk[:-60]
        if undecided:
            line.hand = UNDECIDED
            self.open.append(line)
        who, text, hand = line.who, line.text, line.hand

        def job():
            line.row = self.store.add(who, text, hand)
        self.lanes.do("db", self._safe(job))

    def _settle(self):
        """「정하는 중」을 푸는 곳은 여기 하나다. 푸는 때를 길마다 적지 않고, 아직 맡겨질 수 있는 자리에 든 줄만 남긴다 — 어느 길로 끝났든
        그 자리에서 빠지면 풀려 다음 글의 머리에 실린다. 안 풀리면 오간 말이 조용히 빠지고, 일찍 풀면 거둔 말이 세션에 간다."""
        if not self.open:
            return
        live = [h.back for h in self.holds]         # 되짚은 말은 제 글과 함께 간다. 먼저 가면 거둔 일을 시킨 것처럼 읽힌다
        if not self.ended:
            live += self.unanswered + self.waiting
            for a in (self.ans, self.tail):
                if a is not None and (a.hand or not a.done):
                    live += [*a.lines, a.line]
        for ln in [ln for ln in self.open if ln not in live]:
            self.open.remove(ln)
            if ln.hand == UNDECIDED:
                ln.hand = ""
                self.lanes.do("db", self._safe(lambda ln=ln: self._mark(ln, hand="")))

    # ── 앞 담당에 묻기 ──
    def _ask(self, kind, q, lines=()):
        """물음 하나를 짓기 시작한다. 내보내려면 `_release`."""
        a = _Ans(kind, q, lines)
        if self.tail is not None:
            self.asks.append(a)         # 새로 물으면 앞 물음의 소식이 끊긴다. 넘김 표시가 올 때까지 잠깐 세운다
        else:
            self._think(a)
        return a

    def _think(self, a):
        # 말하는 중인 대답도 싣는다 — 어디까지 들었는지는 아직 모르니 지금 글 그대로
        lines, missed = [ln.cell() for ln in self.talk], self.missed

        def job():
            if a.dead:
                return
            sheet = self.watch.sheet(lines, name=self.name, missed=missed)
            if not a.dead:
                a.n = self.brain.ask(sheet, a.q, lambda _n, _i, s: self._post("sent", a, s), lambda _n, hand, err: self._post("done", a, hand, err))
        self.lanes.do("brain", self._safe(job, lambda: self._post("done", a, False, "sheet")))

    def _forget(self, a):
        """그 답을 버린다. 뒤늦은 문장도 소리도 안 받는다."""
        a.dead = True
        if a in self.asks:
            self.asks.remove(a)
        self.lanes.do("brain", self._safe(lambda: a.n is not None and self.brain.drop(a.n)))

    def _on_sent(self, a, text):
        if not a.dead and not a.cut:
            self._add(a, text)
            self._flush(a)

    def _on_done(self, a, hand, err):
        if a.dead:
            return
        a.done, a.hand = True, bool(hand)       # 미리 지은 답은 아직 `lines` 가 없다. `_hold_for` 가 본다
        if a is self.tail:
            a.done = not err                    # 틀어진 답은 넘길 말이었는지 모른다
            self._tail_done()
            return
        if not a.said:
            if a.kind == "result":              # 못 줄였으면 말하지 않는다. 답은 화면에 있다
                return self._finish(a, self.clock())
            text = LISTENING if a.kind == "note" else SORRY if err else f"네, 이렇게 전할게요. {a.q}" if a.hand else "방금 말을 잘 못 알아들었어요."
            self._add(a, text)
        self._flush(a)

    def _add(self, a, text):
        """대답의 문장 하나. 한글이 없는 문장은 새어 나온 혼잣말이라 읽지 않는다."""
        if not _HANGUL.search(text):
            return
        a.said.append(_Said(text))
        if a.released or len(a.said) == 1:      # 내보내기 전에는 첫 문장 소리만 미리 만든다
            self._voice(a, len(a.said) - 1)

    def _voice(self, a, i):
        a.said[i].asked = self.clock()
        self.engine.say(a.id, i, a.said[i].text)

    def _release(self, a):
        now = self.clock()
        self.ans, a.released, a.since = a, True, now
        for i, s in enumerate(a.said):
            if s.asked is None:
                self._voice(a, i)
        self._flush(a)
        self._rest()

    def _speak(self, kind, texts, front=False):
        """앞 담당을 안 거치는 말. 다른 대답이 도는 중이면 그 뒤에 선다."""
        if self.ans is not None or not self.ready:
            (self.news.appendleft if front else self.news.append)((kind, texts))
            return None
        a = _Ans(kind)
        a.done = True
        a.released = True
        for t in texts:
            self._add(a, t)
        self._release(a)
        return a

    def _flush(self, a):
        """소리가 된 문장을 차례대로 내보낸다."""
        if a is not self.ans or not self.ready:
            return
        now = self.clock()
        while a.out < len(a.said) and a.said[a.out].snd is not None:
            s = a.said[a.out]
            if a.line is None:
                a.line = self._line("call", s.text)
                self._write(a.line, undecided=bool(a.lines) and (a.hand or not a.done))
                self.unanswered = []
            a.line.text = " ".join(x.text for x in a.said[:a.out + 1])
            a.closed = a.done and a.out == len(a.said) - 1
            s.heard = s.heard or not s.snd      # 소리가 없으면 다 틀었다는 소식도 안 온다
            self._emit("say", line=a.line.no, i=a.out, text=s.text, snd=base64.b64encode(s.snd).decode(), last=a.closed, kind=a.kind)
            self.trace.note("say", i=a.out, secs=round(s.secs, 1))
            a.out += 1
            a.play_end = max(now, a.play_end) + s.secs
            self._rest()
        if a.done and a.out and a.out == len(a.said) and not a.closed:
            a.closed = True             # 마지막인 줄 모르고 보낸 뒤에 끝을 알았다. 빈 문장으로 닫는다
            self._emit("say", line=a.line.no, i=a.out, text="", snd="", last=True, kind=a.kind)
        self._hold_for(a, now)

    # ── 맡기기 ──
    def _hold_for(self, a, now, over=False):
        """되짚는 말이 나가기 시작하면 맡기기를 세우고, 다 들려주면(`over`) 그때부터 센다."""
        if not a.hand or not a.lines or not a.out or not a.done:
            return
        if a.hold is None:
            a.hold = _Hold(a.lines, a.q, a.line)
            self.holds.append(a.hold)
            for ln in a.lines:              # 앞 토막도 적어 둔다. 안 적으면 기다리는 동안 다른 글에 실려 간다
                ln.hand = "hold"
                self._keep(ln, hand="hold")
            if not over:
                self._emit("hand", line=a.hold.line.no, s="hold", due_ms=int((max(0.0, a.play_end - now) + self.hold_s) * 1000), why="", mid="")
        if over and a.hold in self.holds and a.hold.due is None:
            a.hold.due = now + self.hold_s
            self._emit("hand", line=a.hold.line.no, s="hold", due_ms=int(self.hold_s * 1000), why="", mid="")

    def _dropped(self, line):
        line.hand = "dropped"
        self.lanes.do("db", self._safe(lambda: self._mark(line, hand="dropped")))       # 져서 안 적히면 통화를 닫으며 풀려 거둔 말이 간다
        self._emit("hand", line=line.no, s="dropped", due_ms=0, why="", mid="")

    def _withdraw(self, no=None):
        """기다리는 맡기기를 거둔다 → 거뒀나. 번호를 안 주면(「취소」라는 말) 가장 새 말부터 본다: 대답을 못 들은 말(`tap` 에서는 대답 뒤에 선 말도),
        대답을 끊은 말, 기다리는 맡기기.
        끊은 대답이 넘기는 것이었는지 아직 모르면 거둘 것을 정하지 않고 적어 둔다(`_tail_done` 이 정하고, 그때까지 아무것도 안 나간다)."""
        lines, tail = [], self.tail
        if no is None and (self.unanswered or self.waiting):       # 함께 한 물음이 될 말이라 함께 거둔다
            lines, self.unanswered, self.waiting = self.unanswered + self.waiting, [], []
        elif no is None and tail is not None and self.holds:
            tail.cancel = self.holds[-1]
            return True
        elif tail is not None and (no is None or any(ln.no == no for ln in tail.lines)):
            lines, tail.cancel = tail.lines, None
            self._forget(tail)
            self._tail_done(ask=False)
        else:
            h = next((h for h in reversed(self.holds) if no is None or any(ln.no == no for ln in h.lines)), None)
            if h is not None:
                self.holds.remove(h)
                lines = h.lines
        for ln in lines:
            self._dropped(ln)           # 거둔 말이 다음 글에 함께 실려 가지 않게 적어 둔다
        return bool(lines)

    def _send(self, h):
        self.holds.remove(h)
        self.sending += 1
        self._settle()                  # 되짚은 말이 이 글의 머리에 실리게 먼저 푼다

        def job():
            got = {"state": "failed", "mid": "", "why": "보내지 못했다"}
            try:
                got = self.hand(h.text)
            finally:
                ok = got.get("state") != "failed"
                self._post("handed", h, got, ok)        # 기록보다 먼저 — 기록이 져도 방은 넘긴 것을 알아야 끝난다
                for ln in h.lines:
                    self._mark(ln, hand="sent" if ok else "failed", mid=got.get("mid") or "")
        self.lanes.do("db", self._safe(job))        # 기록과 같은 갈래 — 되짚은 말이 적힌 뒤에 나간다

    def _mark(self, line, **cells):
        """정해진 것을 적는다(`db` 갈래에서). 잠겨 지면 한 번 더 — `hold` 로 남으면 다시 켠 뒤 다음 글에 같은 말이 또 실린다."""
        for _ in range(2):
            try:
                return line.row and self.store.set(line.row, **cells)
            except Exception as e:  # noqa: BLE001
                print(f"call-room: 맡기기 기록 실패 {type(e).__name__}", file=sys.stderr, flush=True)

    def _on_handed(self, h, got, ok):
        self.sending -= 1
        why = str(got.get("why") or "")
        for ln in h.lines:
            ln.hand = "sent" if ok else "failed"
            if not self.ended:
                self._emit("hand", line=ln.no, s=ln.hand, due_ms=0, why=why, mid=got.get("mid") or "")
        if self.ended:
            return
        if ok and got.get("state") != "sched":      # 예약으로 둔 글은 언제 시작할지 몰라 통화가 기다리지 않는다
            self.n_hand += 1
            self._emit("count", n_hand=self.n_hand)
        if not ok or got.get("state") == "sched":
            self.news.appendleft(("note", ("세션에 바로 못 전했어요.", why or "화면에서 다시 보내 주세요.")))

    # ── 끊기와 끝나기 ──
    def _stop(self, a, now):
        """대답 하나를 멈춘다(끼어들기, 멈춤 단추)."""
        self.ans, self.quiet = None, now
        a.cut = True
        self.engine.hush()
        if not a.out:                   # 아직 아무 소리도 안 냈다 — 없던 대답이다
            self._forget(a)
            self.unanswered = a.lines
            if a.kind == "result":
                self.news.appendleft(("result", ()))
            elif a.kind in ("card", "note") and a is not self.greet:
                self.news.appendleft((a.kind, tuple(s.text for s in a.said)))
            return self._rest()
        text = a.text()
        a.line.text, a.line.heard = text, min(self._reached(a, now), len(text))
        self.last_ans = (now, text)
        self._emit("hush", line=a.line.no, heard=a.line.heard)
        self._keep(a.line, text=text, heard=a.line.heard)
        if a.done:
            self._hold_for(a, now, over=True)
        elif a.lines:
            self.tail, self.tail_at = a, now        # 「전할게요」를 듣고 끼어들었을 수 있다. 넘김 표시가 있나만 마저 본다
        else:
            self._forget(a)
        self._rest()

    @staticmethod
    def _reached(a, now):
        """들은 글자 수 — 다 튼 문장과, 틀던 문장의 시간만큼."""
        at, begin = 0, a.play_end - sum(s.secs for s in a.said[:a.out] if not s.heard)
        for s in a.said[:a.out]:
            if not s.heard:
                return at + round(len(s.text) * min(1.0, max(0.0, (now - begin) / s.secs if s.secs else 0.0)))
            at += len(s.text) + 1
        return at

    def _tail_done(self, ask=True):
        a, self.tail = self.tail, None
        if a.cancel is not None:        # 「취소해」가 먼저 왔다. 넘기는 말이었으면 그것을, 아니면 앞의 맡기기를 거둔다. 끝내 모르면 둘 다 — 못 거두는 쪽이 더 나쁘다
            lines = [] if a.done and not a.hand else list(a.lines)
            if not (a.done and a.hand) and a.cancel in self.holds:
                self.holds.remove(a.cancel)
                lines += a.cancel.lines
            for ln in lines:
                self._dropped(ln)
        elif ask and a.done:
            self._hold_for(a, self.clock(), over=True)
        asks, self.asks = self.asks, []
        for b in asks:
            self._think(b)

    def _finish(self, a, now):
        """대답을 끝까지 들려줬다."""
        self.ans, self.quiet, self.last_talk = None, now, max(self.last_talk, now) if a.kind != "note" else self.last_talk
        if a.line is not None:
            self.last_ans = (now, a.text())
            self._keep(a.line, text=a.text())
            self._hold_for(a, now, over=True)
        self._rest()
        self._ask_waiting()

    def _ask_waiting(self):
        if self.waiting and self.ans is None:
            lines, self.waiting = self.waiting, []
            self._question(lines)

    def _question(self, lines):
        lines, self.unanswered = [*self.unanswered, *lines], []
        self._release(self._ask("answer", " ".join(ln.text for ln in lines), lines))

    # ── 엔진의 사건 ──
    def _on_engine(self, head, data):
        if self.ended:
            return
        fn = getattr(self, "_eng_" + str(head.get("t")), None)
        if fn is not None:
            fn(head, data, self.clock())

    def _eng_ready(self, head, data, now):
        if self.ready:
            return
        self.ready = True
        self._emit("tone", k="link")
        for a in (self.ans, self.greet):        # 모델을 올리는 동안은 소리를 기다린 시간으로 안 센다
            for x in a.said if a is not None else ():
                if x.asked is not None:
                    x.asked = now
        if self.ans is not None:                # 다시 띄웠다
            self._flush(self.ans)
        elif not self.greet.dead and not self.greet.released:
            if self.cur is None:
                self._release(self.greet)
            else:
                self._forget(self.greet)
        self._rest()

    def _eng_gone(self, head, data, now):
        """엔진을 잃었다. 한 번은 다시 띄운다."""
        self.lost += 1
        if self.lost > 1:
            return self._end("engine", str(head.get("why") or ENDS["engine"]))
        self.ready, self.ready_by, self.voice, self.cutting = False, now + READY, False, False
        self._emit("voice", on=False)
        self._lose_words()
        self._rest()
        self.engine.open(self.opts, self._heard_engine)
        for a in {self.ans, self.greet} - {None}:       # 옛 엔진에 맡겼던 소리는 안 온다. 새 엔진의 줄에 다시 세운다
            for i, x in enumerate(a.said):
                if x.asked is not None and x.snd is None and not a.dead:
                    self._voice(a, i)

    def _lose_words(self):
        """받아쓰던 말의 끝이 안 온다. 들은 데까지 남기고, 이어 말하면 앞에 붙는다."""
        u, self.cur = self.cur, None
        if u is not None and u.line is not None:
            self._emit("hear", line=u.line.no, text=u.line.text, done=True)
            self._write(u.line, undecided=True)
            self.unanswered.append(u.line)
        self._drop_pre()

    def _eng_voice(self, head, data, now):
        self.voice, self.quiet = bool(head.get("on")), now
        self.trace.note("voice", on=self.voice)
        self._emit("voice", on=self.voice)
        if not self.voice and self.ans is not None and self.ans.out:
            self._emit("unduck")        # 끊을 말이었으면 대답은 벌써 멎었다. 남아 있으면 소음이나 되울림이다

    def _eng_level(self, head, data, now):
        self.trace.note("level", db=head.get("db"), voiced=head.get("voiced"))

    def _eng_miss(self, head, data, now):
        """말로 쳤는데 글 없이 끝났다."""
        secs, over = _num(head.get("secs"), 0.0), _num(head.get("over"), 0.0)
        self.trace.note("miss", secs=secs, over=over)
        if secs >= MISS and over >= OVER and (self.ans is None or not self.ans.out):      # 대답하는 중의 소리는 되울림이나 맞장구다
            self.missed += 1
            self._emit("miss", secs=secs)

    def _cut(self, now):
        """「지금 보내기」 — 누르기 전의 소리가 다 닿으면 말을 끝낸다."""
        seq, at = self.cut_at
        if self.next <= seq and now - at < GAP + 0.5:
            return
        self.cut_at, self.cutting = None, True
        self.engine.cut(max(1.0, now - max(self.last_ans[0], self.t0)))      # 대답 소리가 되울린 것까지 받아쓰지 않게 그 뒤만

    def _eng_none(self, head, data, now):
        """끝낸 말에 글이 없다. 사람이 말했다고 알려 준 것이라 소음일 수 없다 — 못 들었다고 반드시 말한다. 조용하기만 했으면 화면이 글로만 알린다."""
        self.trace.note("none", quiet=bool(head.get("quiet")), asked=self.cutting)
        if not self.cutting:                    # 그사이 말이 저절로 끝나 벌써 답하고 있다
            return
        self.cutting = False
        if self.cur is not None and self.cur.line is None:
            self.cur = None
        self._drop_pre()
        if head.get("quiet"):
            return self._emit("nosay")
        self.missed += 1
        self._speak("note", (MISHEARD,), front=True)

    def _drop_pre(self):
        if self.pre is not None:
            self.engine.hush()
            self._forget(self.pre)
            self.pre = None

    def _words(self, text, now):
        """받아쓴 글 → 사람 말인가. 사람 말이면 화면에 띄우고 도는 대답을 멈춘다."""
        a, u = self.ans, self.cur
        if u is None:
            at, said = self.last_ans
            u = self.cur = _Utter(said if now - at < ECHO else "")
        if u.line is None:
            if a is not None and a.out:
                u.spoken = a.line.text
            if not any(c.isalnum() for c in text) or call_turn.is_echo(text, u.spoken):
                return False
            u.line = self._line("me")
        if text != u.line.text:
            u.line.text = text
            self._emit("hear", line=u.line.no, text=text, done=False)
        self.quiet = self.last_talk = now
        self.warned = None
        if a is not None and (not self.tap or not a.out):
            self._stop(a, now)
        return True

    def _eng_part(self, head, data, now):
        self._words(str(head.get("text") or ""), now)

    def _eng_early(self, head, data, now):
        text = str(head.get("text") or "")
        if not self._words(text, now) or self.ans is not None or (call_turn.is_cancel(text) and self._can_withdraw()):
            return
        self._drop_pre()
        self.pre = self._ask("answer", " ".join([*(ln.text for ln in self.unanswered), text]))

    def _can_withdraw(self):
        return bool(self.holds or self.tail or self.unanswered)

    def _eng_resume(self, head, data, now):
        self._drop_pre()

    def _eng_end(self, head, data, now):
        text = str(head.get("text") or "")
        mine = self._words(text, now)
        self.trace.note("end", chars=len(text), mine=mine)
        u, self.cur = self.cur, None
        if not mine:
            if self.cutting:
                return self._eng_none({}, b"", now)
            return self._drop_pre()
        self.cut_at, self.cutting = None, False         # 보내려던 말이 끝났다. 아직 조각을 기다리던 「지금 보내기」도 이것으로 됐다
        line = u.line
        self._emit("hear", line=line.no, text=text, done=True)
        self._write(line, undecided=True)
        if call_turn.is_cancel(text) and self._withdraw():
            self._drop_pre()
            self._speak("note", CANCELED, front=True)
            return
        if self.ans is not None:                # `tap` — 듣던 대답이 끝나면 묻는다
            self.waiting.append(line)
            return
        lines, pre = [*self.unanswered, line], self.pre
        if pre is not None and pre.q == " ".join(ln.text for ln in lines):
            self.pre, self.unanswered, pre.lines = None, [], lines
            self._release(pre)
        else:
            self._drop_pre()
            self._question([line])
        self.missed = 0                         # 물음에 실어 보낸 뒤에 — 「내 말 들려?」에 못 들은 것을 못 들었다고 답한다

    def _eng_sound(self, head, data, now):
        for a in (self.ans, self.pre, self.greet):
            i = head.get("i")
            if a is not None and a.id == head.get("id") and not a.dead and not a.cut and type(i) is int and i < len(a.said):
                if a.said[i].snd is None:
                    a.said[i].snd, a.said[i].secs = data, ogg_secs(data)
                return self._flush(a)

    # ── 기기의 것 ──
    def _on_up(self, cid, seq, data):
        if self.ended or cid != self.cid:
            return
        now = self.seen = self.clock()
        self.trace.part(seq, data)
        if seq < self.next:
            if not (self.fresh and seq <= 4 < self.next - seq):
                self.trace.note("late", seq=seq)
                return
            self.next, self.parts = 1, {}       # 다시 붙은 화면이 번호를 1부터 다시 센다
        self.fresh = self.fresh and seq <= 4
        if len(self.parts) < PARTS:
            self.parts.setdefault(seq, data)
        self._feed(now)

    def _feed(self, now):
        while self.parts:
            if self.next not in self.parts:
                if self.gap_at is None:
                    self.gap_at = now
                if now - self.gap_at < GAP:
                    return
                self.trace.note("skip", n=min(self.parts) - self.next)
                self.next = min(self.parts)
            self.gap_at = None
            self.engine.audio(self.parts.pop(self.next))
            self.next += 1
        self.gap_at = None

    def _on_link(self, cid, d):
        if cid != self.cid:
            return
        now = self.seen = self.clock()
        self.linked += d
        if d > 0:
            self.fresh = True
            self._replay(now)

    def _replay(self, now):
        """끊기거나 서 있던 동안 못 튼 문장을 이제 튼다."""
        a = self.ans
        if a is not None and a.out:
            a.play_end = max(a.play_end, now + sum(s.secs for s in a.said[:a.out] if not s.heard))

    def _on_take(self, device, box):
        if self.ended:
            return box.put({"call": None})
        new = _Buf()
        cid = secrets.token_hex(16)
        a = self.ans
        live = a.line.no if a is not None and a.line is not None else None
        with self._cond:
            old = self._bufs[self.cid]
            for item in old.items:              # 오간 말은 그대로 가고, 이미 들은 소리와 신호음은 안 간다
                if item["t"] in ("tone", "unduck", "state", "voice", "miss", "nosay"):
                    continue
                item = {k: v for k, v in item.items() if k != "n"}
                if item["t"] == "say" and (item["line"] != live or a.said[item["i"]:item["i"] + 1] and a.said[item["i"]].heard):
                    item["snd"] = ""
                if item["t"] == "hand" and item["s"] == "hold":
                    h = next((h for h in self.holds if h.line.no == item["line"]), None)
                    item["due_ms"] = int(max(0.0, (h.due if h and h.due is not None else self.clock() + self.hold_s) - self.clock()) * 1000)
                new.put(item)
            new.put({"t": "state", "s": self.s})
            old.put({"t": "end", "why": "moved", "text": ENDS["moved"]})
            old.shut = True
            self._bufs[cid] = new
            self.cid, self.device = cid, device
            self._cond.notify_all()
        self.linked, self.paused, self.seen, self.next, self.parts, self.gap_at, self.cut_at = 0, False, self.clock(), 1, {}, None, None
        box.put({"call": cid})

    def _on_leave(self, why, text, box):
        self._end(why, text)
        box.put({})

    def _on_act(self, name, fields, box):
        now = self.seen = self.clock()
        box.put(self._act(name, fields, now) or {"ok": True, "why": ""})

    def _act(self, name, fields, now):
        no, i = fields.get("line"), fields.get("i")
        if name == "drop":
            if not self._withdraw(no if type(no) is int else -1):
                return {"ok": False, "why": "이미 맡겼어요"}
            if not self.ended and (self.ans is None or self.ans.out):       # 다른 말의 답을 짓는 중이면 그대로 둔다. 거둔 것은 화면에 보인다
                if self.ans is not None:
                    self._stop(self.ans, now)
                self._speak("note", CANCELED, front=True)
        elif self.ended:
            return {"ok": name == "end", "why": "" if name == "end" else "통화가 끝났어요"}
        elif name == "end":
            self._end("user")
        elif name == "stop":
            if self.ans is not None:
                self._stop(self.ans, now)
                self.unanswered = []
                self._ask_waiting()
        elif name == "send":
            if self.s != "listen":
                return {"ok": False, "why": ""}
            seq = fields.get("seq")
            self.trace.note("send")
            self.last_talk, self.warned = now, None     # 못 알아들어도 사람은 있다
            self.cut_at = (seq if type(seq) is int else 0, now)
        elif name == "heard":
            a = self.ans
            if a is not None and a.line is not None and a.line.no == no and type(i) is int and 0 <= i < a.out:
                a.said[i].heard = True
                self.trace.note("heard", i=i)
                a.play_end = now + sum(s.secs for s in a.said[:a.out] if not s.heard)
                with self._cond:                # 다시 붙는 화면에 이미 튼 소리를 또 보내지 않는다
                    for item in self._bufs[self.cid].items:
                        if item["t"] == "say" and item["line"] == no and item["i"] == i:
                            item["snd"] = ""
        elif name in ("mute", "unmute"):        # 음소거는 화면이 한다. 산 표시로 되풀이해 오고, 소리가 서 있나만 본다
            was, self.paused = self.paused, fields.get("paused") is True
            self.trace.note(name, paused=self.paused)
            if was and not self.paused:
                self._replay(now)
        else:
            return {"ok": False, "why": "모르는 동작이에요"}
        return None

    # ── 때가 된 일 ──
    def _tick(self, now):
        if self.holds:
            # 말하는 중이면 그 말이 「취소」인지 듣고 정한다. 「취소해」가 무엇을 거둘지 정해지는 동안에도 안 보낸다
            busy = not self.ended and (self.voice or self.cur is not None or (self.tail is not None and self.tail.cancel is not None))
            for h in [h for h in self.holds if h.due is not None and now >= h.due + (DEFER if busy else 0)]:
                self._send(h)
        if self.ended:
            if not self.holds and not self.sending and not self.over:
                self.over = True
                self.lanes.stop(self._safe(self._shut))
            return
        self._feed(now)
        if self.cut_at is not None:
            self._cut(now)
        a = self.ans
        if a is not None:
            self._tick_ans(a, now)
            a = self.ans
        if self.cur is not None and not self.voice and now - self.quiet > GAP:      # 듣기가 틀어졌다. 말 끝은 소리가 끊긴 때에 바로 온다
            self._lose_words()
        if self.tail is not None and now - self.tail_at > TAIL:
            self._forget(self.tail)
            self._tail_done(ask=False)
        if not self.ready and now > self.ready_by:
            return self._end("engine", "통화 엔진이 준비되지 않아요")
        if now - self.seen > (STALE if self.linked else NET):
            return self._end("net")
        if now - self.t0 > LONG:
            return self._end("long")
        if (a is not None and a.kind != "note") or any(k != "note" for k, _t in self.news):
            self.warned, self.last_talk = None, now         # 끝낸다고 알린 뒤에 온 결과도 끝까지 들려준다
        elif self.n_hand or self.holds or self.sending or self.ans or self.cur or self.pre:
            if self.warned is None:
                self.last_talk = max(self.last_talk, now)
        elif self.warned is None and now - self.last_talk > self.idle - WARN and self.ready:
            self.warned = now
            self._speak("note", IDLE, front=True)
        if self.warned is not None and now - self.warned > WARN:
            return self._end("idle")
        if not self.polling and now >= self.poll_at:
            self._poll(now)
        if self.news and self.ready and not (self.ans or self.pre or self.cur or self.voice or self.waiting or self.tail) and now - self.quiet >= QUIET:
            kind, texts = self.news.popleft()
            if kind == "result":
                self._release(self._ask("result", RESULT))
            else:
                self._speak(kind, texts)

    def _tick_ans(self, a, now):
        if self.ready:
            if a.out < len(a.said) and a.said[a.out].asked is not None and now - a.said[a.out].asked > SAY:
                a.said[a.out].snd = b""         # 소리를 못 만들었다. 글이라도 보인다
                self._flush(a)
            if a is self.greet and not a.said and not a.done and now - a.since > GREET:
                self._forget(a)                 # 늦게 온 첫마디가 짧은 말 뒤에 붙지 않게 새 대답으로 갈음한다
                self.greet = a = _Ans("note")
                a.done = True
                self._add(a, LISTENING)
                self._release(a)
            if a is not self.greet and not a.out and not a.slow and now - a.since > SLOW:
                a.slow = True
                self._emit("tone", k="slow")
        if a.closed and (all(s.heard for s in a.said) or (self.linked and not self.paused and now > a.play_end + HEARD)):
            self._finish(a, now)

    def _poll(self, now):
        self.polling = True

        def job():
            got = {}
            try:
                got = self.watch.poll()
            finally:
                self._post("poll", got)
        self.lanes.do("watch", self._safe(job))

    def _on_poll(self, got):
        self.polling, self.poll_at = False, self.clock() + POLL
        if self.ended:
            return
        for text in got.get("typed") or ():     # 통화 중에 글로 친 것. 화면과 기록에는 제 말풍선이 따로 있다
            line = _Line(0, "me", text)
            line.hand = "sent"
            self.talk.append(line)
        if got.get("done"):
            if self.n_hand:
                self.n_hand = 0
                self._emit("count", n_hand=0)
            if not self.mute_result and not any(k == "result" for k, _t in self.news):
                self.news.append(("result", ()))
        cards = got.get("cards") or ()
        if cards:
            head = "화면에 결정 카드를 올렸어요." if len(cards) == 1 else f"화면에 결정 카드 {COUNT[len(cards)] if len(cards) < len(COUNT) else len(cards)} 개를 올렸어요."
            self.news.append(("card", (head, cards[0] if len(cards) == 1 else f"첫 번째는 {cards[0]}")))
        if got.get("closed"):
            self._end("closed")

    # ── 끝 ──
    def _end(self, why, text=""):
        if self.ended:
            return
        now = self.clock()
        if self.cur is not None and self.cur.line is not None:
            self._write(self.cur.line)
        self._drop_pre()
        a = self.ans
        if a is not None:
            self._stop(a, now)
        self.asks = []
        if self.tail is not None:
            self._forget(self.tail)
            if self.tail.cancel is not None:
                self._tail_done(ask=False)
        self._emit("end", why=why, text=text or ENDS.get(why, ""))
        with self._cond:
            self.ended, self.s = why, "off"
            self._bufs[self.cid].shut = True
            self._cond.notify_all()
        self.engine.close()
        self.lanes.do("brain", self._safe(self.brain.close))
        self.lanes.do("db", self._safe(lambda: self.store.close(why)))
        self.lanes.do("db", self._safe(lambda: self.trace.close(why)))
        if self.on_end is not None:
            self.on_end(self)

    def _shut(self):
        self.store.shut()
        self.watch.shut()
