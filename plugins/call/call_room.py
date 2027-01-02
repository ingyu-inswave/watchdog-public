"""통화 방(이슈 #20871, 설계 4.3~4.9) — 통화 하나의 차례를 쥐는 상태 기계. 엔진, 앞 담당, 기록, 넘기기, 이슈 살피기는 모두 밖에서 넣어 준다.

짜임
- 들어오는 일(소리 조각, 엔진의 사건, 앞 담당의 문장, 누름)은 모두 줄에 서고 **방 스레드 하나**가 차례로 다룬다. 그래서 상태에는 잠금이 없다.
- 잠금(`_cond`)은 내려가는 줄 하나만 지킨다. 쥔 채 밖을 부르지 않는다.
- 느릴 수 있는 일은 갈래 스레드가 하고 결과를 줄에 다시 세운다: `brain`(상태 한 장과 앞 담당), `db`(기록과 넘기기), `watch`(이슈 살피기), `judge`(뜻이 달라졌나).
  DB 가 잠기거나 넘기기가 새 회차를 띄우느라 늦어도 소리 올리기와 끼어들기는 안 밀린다.

말의 이름
- 말(`Utter`)은 사람이 지금 하는 말, 대답(`Ans`)은 통화가 하는 말이다. `pre` 는 말이 끝나기 전에 미리 짓는 대답이고 `ans` 는 내보내는 대답이다.
- 차례(`call_hold.Turn`)는 내 말풍선 하나다. 대답이 나기 전에 이어 한 말은 한 차례다. 맡기기의 상태와 세기는 `call_hold.Desk` 가 쥐고, 여기는 말하고 듣는 차례만 쥔다.
- 찾는 중(`Ans.look`)은 대답이 읽기 도구를 부르고 그 뒤의 문장을 아직 안 낸 때다. 그때 사람이 말하면 앞 물음과 한 물음이 된다. 맡긴 일을 기다리는 것(`w`)과는 따로다 — 둘은 함께 있을 수 있다.
- 차례의 갈래(맡긴다, 통화가 답한다, 못 알아들었다)는 첫 대답 소리가 나갔고 앞 담당의 답이 끝났을 때 한 번 정해진다(`_resolve`).

오간 말의 글은 로그와 예외 글에 싣지 않는다."""
import base64
import collections
import json
import queue
import re
import secrets
import sys
import threading
import time

import call_again
import call_brain
import call_hold
import call_look
import call_mean
import call_turn
import call_wait
from call_hold import Turn
from call_parts import Ans, Buf, Lanes, Line, NoTrace, Only, Said, Utter, num, ogg_secs

TICK = 4.0              # 조용할 때 긴 응답이 산 것을 알리는 틈. 닫힌 탭은 두 번 써야 알고 30초는 그때부터 세니, 이 값이 「닫으면 30초」를 늦춘다
NET = 30.0              # 올라오는 것도 내려받는 것도 없이 이만큼이면 끊긴 것이다
APP_NET = 120.0         # 폰 앱이 쥔 통화는 이만큼 기다린다. 화면을 끄고 걸어 다니는 통화라 망이 길게 빈다
STALE = 150.0           # 긴 응답이 열려 있어도 이만큼 아무것도 안 올라오면 사라진 화면이다. 화면은 조용해도 10초마다 음소거 값을 보내는데,
                        # 가려진 폰은 120초까지 서 있고 뒤로 간 창의 시계는 1분에 한 번까지 느려져 그보다 길어야 한다
LONG = 3600.0           # 통화 하나의 끝
WARN = 30.0             # 말이 없어 끝내기 전에 이만큼 앞서 알린다
QUIET = 2.0             # 결과와 카드는 사람도 대답도 이만큼 조용할 때 말한다
HEARD = 2.0             # 다 들었다는 소식이 안 오면 소리 길이 + 이만큼 뒤에 들은 것으로 친다
GAP = 1.0               # 빈 조각 번호를 기다리는 시간
PARTS = 600             # 차례를 기다리는 조각의 상한(2분)
HUM = 1.5               # 말 끝으로 칠 때부터 이만큼 대답 소리가 없으면 「음,」을 먼저 낸다(엔진이 밀려 들은 시간도 센다). Sonnet 이 답하기 전에 생각하면 1~2초 더 늦고, 생각은 끌 수 없다. 빠른 대답 앞에서는 안 난다
SLOW = 4.0              # 대답이 이만큼 안 나오면 소리 신호를 낸다
SAY = 15.0              # 문장 하나의 소리가 이만큼 안 오면 글만 내보낸다
GREET = 4.0             # 첫마디가 이만큼 늦으면 짧은 말로 갈음한다
READY = 45.0            # 엔진이 모델을 올리는 시한
TAIL = 1.5              # 끊긴 대답에 넘김 표시가 있나를 이만큼 기다린다
ECHO = 1.5              # 대답이 끝나고 이만큼 안에 시작한 말은 되울림일 수 있다
NOANS = 10.0            # 말 끝에서 이만큼 대답이 안 나오면 못 한 것이다. 앞 담당의 시한(8초)보다 길다
ONLY = 3.0              # 뜻 줄이 빠진 답 뒤에 뜻만 다시 묻는 시한
MISS = 0.8              # 글 없이 끝난 말이 소리 난 시간으로 이보다 짧으면 못 들었다고 하지 않는다. 기침이나 문소리다
BEFORE = 4              # 판정자에게 함께 주는 앞 대화의 줄 수
OVER = 10               # 둘레 소리보다 이만큼(dB) 도드라져야 말이다. 지하철 소음을 말로 잘못 친 셋은 3~7, 사람의 말은 23~47 이었다
LAST = 1.0              # 통화가 끝난 뒤 다시 들을 말의 소리를 이만큼 기다렸다가 엔진을 놓는다. 보통은 바로 온다
POLL = 1.5              # 이슈를 살피는 틈
LOST = 10.0             # 세션의 상태를 이만큼 못 읽으면 모르는 것이다. 그때까지는 마지막으로 안 것을 보인다
FLASH = 4.0             # 맡긴 일이 말없이 끝난 까닭(내가 멈췄다, 답은 화면에)이 서 있기
NAGS = {"often": (15.0, 40.0, 60.0), "rare": (30.0, 150.0, 120.0)}     # 맡긴 뒤 첫째와 둘째를 말하는 때, 그 뒤의 틈
BYE = 1.5               # 「끊을게요」를 들려주고 이만큼 더 듣다가 끊는다. 그사이 말하면 안 끊는다

RESULT = ("(네가 하던 일이 끝났다. 아래가 그 결과다. 네가 한 일로 말한다.{first} 권하는 쪽이나 다음 할 일이 있으면 함께 말한다. 길이는 네 말수를 지킨다."
          "\n결과: {text})")
FIRST = " 사람이 물은 것의 답부터 말한다: {asked}."
MISHEARD = "잘 못 들었어요. 한 번만 더 말해 주세요."
CANCELED = ("네, 취소했어요.",)
KEPT = ("네, 아까 말씀대로 할게요.",)
HINT = "틀리면 바로 말해 주세요."
NO_MEAN = ("무슨 일인지 못 알아들어서 아직 시작 안 했어요.", "한 번만 다시 말해 주세요.")
UNCLEAR = "방금 말을 잘 못 알아들었어요."
ON_CARD = "그건 화면에서 눌러 주세요."
WAIT_A_BIT = "네, 잠깐만요."        # 넘기는 말인데 소리도 뜻도 없다. 뜻만 다시 묻는 동안의 말
SORRY = "지금은 대답을 못 만들었어요. 한 번만 다시 말해 주세요."
OPENER = ("잠깐만요,", "볼게요.")         # 말없이 도구부터 불렀을 때. 쉼표에서 나눠야 미리 만든 소리(`call_engine.HEADS`)를 쓴다
SLOW_LOOK = ("금방은 안 찾아지네요.", "제대로 찾아볼까요?")
STUCK = ("찾아보다가 막혔어요.", "한 번만 다시 말씀해 주세요.")
GOODBYE = "네, 끊을게요."
NO_ANSWER = ("하던 일은 끝났어요.", "따로 적어 둔 답은 없어요.")
NOT_YET, RESEND = "아직 시작을 못 했어요.", "화면에서 다시 보내 주세요."
REFUSED = "지금은 일을 받을 수 없다"      # 못 넘긴 까닭이 세션 얘기일 때 화면에 갈음하는 글
GIVEN = "이미 맡았어요"
IDLE = ("말이 없어서 곧 통화를 끝낼게요.",)
ENDS = {"user": "통화를 끝냈어요", "bye": "말씀하신 대로 통화를 끝냈어요", "idle": "말이 없어 통화를 끝냈어요", "long": "한 시간이 되어 통화를 끝냈어요", "net": "연결이 끊겨 통화를 끝냈어요",
        "closed": "이슈가 닫혀 통화를 끝냈어요", "moved": "통화는 그 기기에서 이어져요", "engine": "통화 엔진이 멎었어요"}
UNDECIDED = "undecided"     # 기록의 `hand` — 맡길 말인지 아직 모른다. 이 줄은 어느 글에도 실리지 않는다(`calllog`)
QUIET_ENDS = ("answer", "card", "unclear", "noans", "drop", "keep", "over", "cancel")      # 다시 들을 일이 없어진 차례. 쥐던 소리를 버린다
COUNT = ("", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉", "열")

_HANGUL = re.compile(r"[가-힣]")


class Room:
    """`engine` `call_link.Engine` · `brain` `call_brain.Brain` · `hand(글, 줄 번호들, 대신할 글) -> {state, mid, why}` · `clock() -> 초` · `settings` `calllog.settings`.
    `again` `call_link.Again` · `judge` `call_mean.Judge`: 맡기는 말 다시 듣기. 없으면 빠른 글로 간다. `title` 은 이슈 제목(다시 듣기의 힌트).
    `store`: `open()` · `add(who, 글, hand) -> 번호` · `set(번호, **칸)` · `close(까닭)`(모두 `db` 갈래에서).
    `watch`: `sheet(줄들, name=이름, missed=글이 안 된 말의 수, pending=아직 안 맡긴 뜻들, wait=맡긴 일이 지금 어떤가) -> 글`(`brain` 갈래) · `poll(맡긴 글의 번호들) -> {"done": 글|None, "over": [그 가운데 세션이 마친 것], "wait": 안 끝난 것을 기다리는 지금(`call_wait.judge`)|None, "cards": [제목], "typed": [글], "halted": [사람이 멈춘 글의 번호, 지금까지 모두], "closed": bool}`(`watch` 갈래, 새것만).
    `trace`: `note(종류, **수)` · `part(차례, 조각)`(방의 스레드) · `close(까닭)`(`db` 갈래) — 말을 놓친 자리를 가리는 숫자(`call_trace`). 없어도 된다.
    둘 다 `shut()` 은 갈래마다 끝에 한 번. `on_end(방)` 은 통화가 끝나 자리가 비었을 때다. 맡긴 말을 마저 넘기느라 방은 더 살 수 있다.
    아이디어 통화(`call_idearoom.IdeaRoom`)가 아래의 값 둘과 `_greeting`·`_sheet`·`_cancels`·`_early_ask`·`_unkept`·`_hums`·`_slows`·`_bow`·`_busy` 를 갈아 끼운다."""

    DESK, LINES = call_hold.Desk, 60        # 맡기기의 상태 기계, 상태 한 장에 싣는 오간 말의 줄 수

    def __init__(self, iid, who, device, *, engine, brain, store, hand, watch, clock=time.monotonic, settings=None, on_end=None, lanes=None, trace=None,
                 judge=None, again=None, title="", run=True, app=False):
        s = settings or {}
        self.iid, self.who, self.device = iid, who, device
        self._held_by(app)
        self.engine, self.brain, self.store, self.hand, self.watch, self.clock = engine, brain, store, hand, watch, clock
        self.on_end, self.lanes, self.trace = on_end, lanes or Lanes(), trace or NoTrace()
        self.judger, self.again = judge, again
        self.tap, self.mute_result = s.get("call.barge") == "tap", s.get("call.result") == "text"
        self.idle, self.desk = num(s.get("call.idle"), 5.0) * 60, self.DESK(num(s.get("talk.hold_s"), 5.0), self)
        self.name = " ".join(str(s.get("call.name") or "").split())
        self.hint = ". ".join(filter(None, (" ".join(str(title or "").split())[:120], self.name, call_again.WORDS)))
        self.opts = {"pause": num(s.get("call.pause"), 0.9), "voice": s.get("call.voice") or "M3", "rate": num(s.get("talk.voice_rate"), 1.0)}
        now = clock()
        self.t0 = self.seen = self.last_talk = self.quiet = now
        self.cid = secrets.token_hex(16)
        self._cond = threading.Condition()
        self._bufs = {self.cid: Buf()}
        self._q = queue.SimpleQueue()
        self.linked = 0                 # 지금 기기의 긴 응답이 열려 있나
        self.came = False               # 지금 기기의 긴 응답이 한 번이라도 열렸나. 아니면 건 답을 못 받은 쪽이라 앱이 쥔 통화여도 `NET` 만 기다린다
        self.paused = False             # 화면이 가려져 소리가 서 있나. 그동안의 대답은 못 들은 것이다
        self.s, self.ended, self.over = "", "", False
        self.ready, self.lost, self.ready_by = False, 0, now + READY
        self.next, self.parts, self.gap_at, self.fresh = 1, {}, None, False
        self.no = 0                     # 줄 번호
        self.talk = []                  # 오간 말(`Line`). 상태 한 장에 싣는다
        self.voice, self.cur, self.pre, self.ans, self.tail, self.tail_at = False, None, None, None, None, 0.0
        self.cut_at, self.cutting = None, False         # 「지금 보내기」 — (이 조각까지 받으면 끝낸다, 누른 때), 엔진의 답을 기다리나
        self.missed = 0                 # 마지막으로 알아들은 말 뒤로 글이 안 된 말의 수
        self.last_ans = (now - 99, "")          # 마지막 대답이 끝난 때와 그 글(되울림 가리기)
        self.unanswered, self.un_at = None, now         # 대답 소리가 나기 전에 이어 말한 앞말(`Turn`)과 그때
        self.waiting = None             # `tap` 에서 대답을 듣는 중에 한 말. 대답이 끝나면 묻는다
        self.asks = []                  # 끊긴 대답의 넘김 표시를 기다리는 물음
        self.only, self.wants = None, None              # 뜻만 다시 묻는 중인 물음, 틈이 나면 정확한 글로 뜻을 물을 말
        self.orphan = []                # 갈래를 못 받고 이어진 앞말의 줄들. 다음 차례가 맡기는 말이면 함께 간다
        self.turns = []                 # 이 통화의 차례 모두
        self.backs = []                 # 기록에 `UNDECIDED` 로 적힌 통화의 줄. `_settle` 만 푼다
        self.closing = None             # 끝났는데 청한 소리가 아직이다 — 이때까지 엔진과 통화 자리를 쥔다
        self.fetching, self.judging = {}, None          # 소리를 청한 차례들(번호 묶음 → 차례), 판정을 기다리는 차례
        self.hinted = self.muted = False
        self.late = 0.0                 # 지금 다루는 말 끝이 얼마나 밀려 왔나. 그 사건을 다루는 동안만 선다
        self.hum, self.hums = None, s.get("call.wait") != "quiet"       # 「음,」의 소리. 엔진이 틈날 때 만들어 보낸다
        self.look_sent = ("", 0.0)      # 화면에 보낸 찾는 것과 그때
        self.n_hand, self.news = 0, collections.deque()     # 아직 안 끝난 맡긴 일의 수, 틈이 나면 할 말
        self.asked, self.dry = [], 0    # 세션이 마쳤는데 아직 답이 안 온 뜻들, 그러고 살핀 횟수
        self.tone = "" if s.get("call.hold_tone") == "off" else s.get("call.hold_tone") or "drop"
        self.nag = NAGS.get(s.get("call.hold_say") or "often")          # None 이면 되풀이해 말하지 않는다
        self.w, self.w_sent = {"k": "", "what": "", "still": False}, None       # 맡긴 일을 기다리는 지금(`call_wait`)과 화면에 보낸 것
        self.sure, self.sure_at = None, now             # 마지막으로 안 것과 그때
        self.flash = None               # 잠깐 세워 둘 것 (k, 글, 언제까지)
        self.nags, self.nag_at, self.nag_what, self.nag_k = 0, 0.0, "", ""      # 되풀이한 수와 마지막에 말한 때(맡긴 뒤 초)·활동, 한 번 말한 상태
        self.bye_at = self.byer = None          # 끊어 달라는 말에 인사를 다 한 때와 그 말
        self.warned = None
        self.polling, self.poll_at = False, now
        self._state("dial")
        self.lanes.do("db", self._safe(store.open))
        self.warmed = again is None
        if judge is not None:
            self.lanes.do("judge", self._safe(judge.warm))
        engine.open(self.opts, self._heard_engine)
        ask, self.hello = self._greeting()
        self.greet = self._ask("note", ask)
        if run:
            threading.Thread(target=self._loop, name="call-room", daemon=True).start()

    # ── 밖에서 부르는 것(어느 스레드든) ──
    def _post(self, *ev):
        self._q.put(ev)

    def _heard_engine(self, head, data=b""):
        self._post("engine", head, data)

    def up(self, cid, seq, data):
        self._post("up", cid, seq, data)

    def _call(self, *ev, after=()):
        box = queue.SimpleQueue()
        self._post(*ev, box, *after)
        try:
            return box.get(timeout=3)
        except queue.Empty:
            return {"ok": False, "why": "통화가 끝났어요" if self.ended else "통화가 답하지 않아요"}

    def act(self, cid, name, fields):
        if self.over or cid != self.cid:
            return {"ok": name == "end", "why": "" if name == "end" else "통화가 끝났어요"}
        return self._call("act", name, fields)

    def take(self, device, app=False):
        """다른 기기로 옮긴다 → 새 `cid`, 끝난 통화면 None. `app` 은 옮겨 받는 쪽이 폰 앱인가다."""
        return self._call("take", device, after=(app,)).get("call")

    def _held_by(self, app):
        """통화를 쥔 쪽이 폰 앱이면 망을 더 기다리고, 멎은 동안은 말 없는 시간을 안 센다."""
        self.app, self.net = app, APP_NET if app else NET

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
                    items = [self._fresh(i) for i in items]
                for item in items:
                    after = item.get("n", after)
                    yield (json.dumps(item, ensure_ascii=False) + "\n").encode()
        finally:
            self._post("link", cid, -1)

    def _fresh(self, item):
        """내보낼 꼴. 다시 붙은 화면에 옛 줄이 갈 때도 남은 초는 지금 값이다."""
        item = dict(item)
        if (due := item.pop("_due", None)) is not None and item["due_ms"] > 0:
            item["due_ms"] = int(max(0.0, due - self.clock()) * 1000)
        if (since := item.pop("_since", None)) is not None:
            item["gone_ms"] = int(max(0.0, self.clock() - since) * 1000)
        return item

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
        """지금 있을 자리. 찾는 것을 먼저 보낸다 — 화면은 `think` 를 받은 때부터 대기음을 센다."""
        a = self.ans
        self._sight(a)
        self._state("dial" if not self.ready else "listen" if a is None or (a is self.greet and not a.out) else
                    "speak" if a.out and not self._silent(a, self.clock()) else "think")

    def _sight(self, a):
        """내보내는 대답이 찾는 것을, 바뀌었으면 화면에 보낸다. 첫 소리가 나간 뒤부터다 — 앞말의 소리를 만드는 동안 보내면 대기음이 앞말보다 먼저 난다."""
        got = (a.look, max(a.look_at, a.since)) if a is not None and a.out and a.look else ("", 0.0)
        if got != self.look_sent:
            self.look_sent = got
            self._emit("look", what=got[0], **({"tone": self.tone, "gone_ms": 0, "_since": got[1]} if got[0] else {}))

    def _silent(self, a, now):
        """찾는 중이고 앞말을 다 들려줬나. 들려줄 소리가 없는 때다. 가려지거나 끊긴 화면은 들은 것이 아니다."""
        return a is not None and bool(a.look) and a.out >= max(a.mark, 1) and \
            (all(s.heard for s in a.said[:a.out]) or (self.linked > 0 and not self.paused and now >= a.play_end))

    def _line(self, who, text=""):
        self.no += 1
        return Line(self.no, who, text)

    def _keep(self, line, **cells):
        """기록의 줄을 고친다."""
        self.lanes.do("db", self._safe(lambda: line.row and self.store.set(line.row, **cells)))

    def _write(self, line, hand="", talk=True):
        """말 한 줄을 오간 말과 기록에 더한다. 맡길 말일 수 있으면 적는 순간부터 `hand` 를 줘 다른 글에 못 실리게 한다."""
        if talk:
            self.talk.append(line)
            del self.talk[:-self.LINES]
        line.hand = line.kept["hand"] = hand
        who, text = line.who, line.text

        def job():
            line.row = self.store.add(who, text, hand)
        self.lanes.do("db", self._safe(job))

    # ── 내 말풍선 ──
    def show(self, t, screen=True):
        """그 차례의 지금을 화면에 보내고 기록에 적는다. 뜻과 상태와 다시 들은 글은 마지막 줄에만 적는다."""
        way = t.face()
        if screen:
            self._turn(t, t.lines, way, t.heard())
        for ln in t.lines:
            end = ln is t.line
            ln.hand, ln.way, ln.mean = call_hold.HAND[t.s], way if end else "", t.mean if end else []
            cells = {"hand": ln.hand, "mid": t.mid, "way": ln.way, "mean": ln.mean, "exact": t.exact if end else "", "typed": t.typed and end}
            new = {k: v for k, v in cells.items() if ln.kept[k] != v}
            if new:
                ln.kept.update(new)
                self.lanes.do("db", self._safe(lambda ln=ln, new=new: self._mark(ln, **new)))       # 져서 안 적히면 통화를 닫으며 풀려 거둔 말이 간다
        if t.s in QUIET_ENDS and self.again is not None and not self.ended and (us := [ln.u for ln in t.all() if ln.u]):
            self.engine.forget(us)

    def _turn(self, t, lines, s, heard):
        if self.ended:
            return
        now = self.clock()
        due = {"_due": t.due} if t.due is not None and not t.late else {}
        self._emit("turn", line=lines[-1].no, lines=[ln.no for ln in lines], s=s, mean=t.mean, heard=heard, exact=bool(t.exact), typed=t.typed, due_ms=t.due_ms(now),
                   sub=t.sub, why=t.why, mid=t.mid, of=t.of.line.no if t.of else 0, **due)

    def _open(self, line, typed=False):
        """다 한 말 한 줄로 차례를 연다."""
        t = Turn([line], "catch", typed)
        self.turns.append(t)
        return t

    def _join(self, a, b):
        """이어 한 말은 한 차례다. 둘 가운데 없는 것이 있어도 된다."""
        if a is None or b is None:
            return a or b
        a.lines, a.base, a.typed = a.lines + b.lines, a.base + b.base, a.typed and b.typed
        self.turns.remove(b)
        return a

    def _find(self, no):
        """화면이 말한 번호의 차례. 앞 토막의 번호로도 찾는다."""
        return next((t for t in reversed(self.turns) if any(ln.no == no for ln in t.lines)), None)

    def _settle(self):
        """「정하는 중」을 푸는 곳은 여기 하나다. 푸는 때를 길마다 적지 않고, 아직 정해질 수 있는 자리에 든 것만 남긴다 — 어느 길로 끝났든
        그 자리에서 빠지면 풀린다. 안 풀리면 오간 말이 조용히 빠지고, 일찍 풀면 거둔 말이 세션에 간다."""
        asked = [a for a in (self.ans, self.tail, *self.asks) if a is not None and not a.settled]
        live = [] if self.ended else [self.unanswered, self.waiting, *(a.turn for a in asked), self.only and self.only.turn]
        for t in [t for t in self.turns if t.s == "catch" and t not in live]:
            self.desk.put(t, "over") if self.ended else self.desk.aside(t, "noans")
        # 되짚은 말은 제 글과 함께 간다. 먼저 가면 거둔 일을 시킨 것처럼 읽힌다
        held = [] if self.ended else [a.line for a in asked if a.turn is not None]
        for t in self.turns:
            if t.s in ("catch", "hold", "talkover", "fixing", "held"):
                held += t.backs
        for ln in [ln for ln in self.backs if ln not in held]:
            self.backs.remove(ln)
            ln.hand = ""
            self.lanes.do("db", self._safe(lambda ln=ln: self._mark(ln, hand="")))

    # ── 앞 담당에 묻기 ──
    def _ask(self, kind, q, turn=None):
        """물음 하나를 짓기 시작한다. 내보내려면 `_release`."""
        a = Ans(kind, q, turn)
        if self.tail is not None:
            self.asks.append(a)         # 새로 물으면 앞 물음의 소식이 끊긴다. 넘김 표시가 올 때까지 잠깐 세운다
        else:
            self._think(a)
        return a

    def _greeting(self):
        return call_brain.greeting(self.name)

    def _sheet(self, a=None):
        """지금의 상태 한 장을 짓는 함수. `brain` 갈래에서 부른다. `a` 는 물을 대답이다."""
        # 말하는 중인 대답도 싣는다 — 어디까지 들었는지는 아직 모르니 지금 글 그대로
        lines, missed, p = [ln.cell() for ln in self.talk], self.missed, self.desk.pend
        waits = tuple(p.words() or [p.heard()]) if p is not None else ()
        wait = call_wait.note(self.w["k"], self.w["what"], self.clock() - self._since())
        return lambda: self.watch.sheet(lines, name=self.name, missed=missed, pending=waits, wait=wait)

    def _think(self, a):
        self._give_up()                 # 새로 물으면 뜻만 묻던 것의 소식도 끊긴다
        a.base, sheet = self.desk.pend, self._sheet(a)

        def job():
            if a.dead:
                return
            text = sheet()
            if not a.dead:
                a.n = self.brain.ask(text, a.q, lambda _n, _i, s: self._post("sent", a, s),
                                     lambda _n, hand, err, mean=None: self._post("done", a, hand, err, mean), lambda _n, name: self._post("look", a, name))
        self.lanes.do("brain", self._safe(job, lambda: self._post("done", a, False, "sheet", None)))

    def _ask_only(self, t, q, ans=None):
        """뜻만 묻는다. 소리 낼 말이 섞여 와도 안 읽는다."""
        o = self.only = Only(t, q, ans, self.clock() + ONLY)
        sheet = self._sheet()

        def job():
            text = sheet()
            if self.only is o:
                o.n = self.brain.ask(text, call_mean.ONLY.format(q=q), lambda *_a: None, lambda _n, _hand, err, mean=None: self._post("only", o, mean, err))
        self.lanes.do("brain", self._safe(job, lambda: self._post("only", o, None, "sheet")))

    def _on_only(self, o, mean, err):
        if o is not self.only:
            return
        self.only = None
        rows = list(mean.rows) if mean is not None and not err else []
        rows = [r for r in rows if r["k"] != "pick"]            # 말로 한 결정 답은 안 맡긴다
        if o.ans is None:
            self.desk.meant(o.turn, rows, self._talking())
        elif rows:
            self.desk.take(o.turn, rows, o.ans.told and o.ans.what == "again", self._talking())
        else:
            self.desk.miss(o.turn)
            if not self._talking():
                self.hush(o.turn)
                self.notice()

    def _give_up(self):
        """뜻만 묻던 것을 그만둔다. 그 말은 뜻을 못 적은 것이다."""
        o, self.only = self.only, None
        if o is not None:
            self.lanes.do("brain", self._safe(lambda: o.n is not None and self.brain.drop(o.n)))
            if o.ans is not None:
                self.desk.miss(o.turn)

    def _redo_asks(self, p):
        """기다리던 앞말이 사람 손으로 가거나 거둬졌다. 그 말을 함께 적으라고 물은 답은 버리고 새로 묻는다 — 거둔 일이 새 뜻에 섞여 가거나 두 번 간다."""
        for a in (self.pre, self.ans, self.tail):
            if a is None or a.settled or a.base is not p:
                continue
            if a.out or a.cut:
                a.stale = True
                continue
            self._forget(a)
            if a is self.pre:
                self.pre = self._ask("answer", a.q)
            else:
                b = self._ask("answer", a.q, a.turn)
                b.hummed = a.hummed         # 한 말에 「음,」은 한 번이다
                self._release(b)
        if self.only is not None and self.only.turn is not p:
            self._ask_only(self.only.turn, self.only.q, self.only.ans)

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

    def _on_look(self, a, name):
        """읽기 도구를 부르기 시작했다. 미리 지은 대답이면 적어만 두고 내보낼 때 알린다."""
        if a.dead or a.cut:
            return
        self.trace.note("look", what=name if name in call_look.SHOWN else "?")        # 모델이 지어낸 이름은 글이라 안 적는다
        a.look, a.look_at, a.looks = call_look.SHOWN.get(name) or "기록", a.look_at or self.clock(), a.looks + 1
        if not a.said and a.kind == "answer":
            for text in OPENER:
                self._add(a, text)
        a.mark = len(a.said)
        self._flush(a)

    def _on_done(self, a, hand, err, mean=None):
        if a.dead:
            return
        a.done, a.hand, a.err, a.mean = True, bool(hand), err, mean or a.mean       # 미리 지은 답은 아직 `turn` 이 없다. `_resolve` 가 본다
        if a is self.tail:
            self._tail_done()
            return
        if err == "look" and a.kind == "answer":        # 답한 것이다. 놓친 말로 닫으면 기다리던 부탁까지 멈춘다
            a.err = a.what = ""
            for text in SLOW_LOOK:
                self._add(a, text)
        elif len(a.said) <= (a.mark if a.kind == "answer" else 0):
            if a.kind == "result":              # 못 줄였으면 말하지 않는다. 답은 화면에 있다
                return self._finish(a, self.clock())
            rows = a.mean.rows
            pick = bool(rows) and all(r["k"] == "pick" for r in rows)
            if a.kind == "answer" and not (a.hand or a.mean.lost or pick or a.mean.bye):
                a.err = err or "empty"          # 드물게 소리도 넘김도 없이 끝난다
            if not rows:
                a.what = ""                     # 되짚은 뜻이 없다. 뜻이 오면 그때 소리로 말한다
            texts = STUCK if a.kind == "answer" and a.err and a.looks else \
                (self.hello if a.kind == "note" else SORRY if a.err else UNCLEAR if a.mean.lost else ON_CARD if pick else GOODBYE if a.mean.bye and not rows else
                 f"네, 이렇게 할게요. {'. '.join(r['t'] for r in rows)}." if rows else WAIT_A_BIT,)
            for text in texts:
                self._add(a, text)
        self._flush(a)

    def _add(self, a, text):
        """대답의 문장 하나. 한글이 없는 문장은 새어 나온 혼잣말이라 읽지 않는다."""
        if not _HANGUL.search(text):
            return
        a.said.append(Said(text))
        if a.released or len(a.said) == 1:      # 내보내기 전에는 첫 문장 소리만 미리 만든다
            self._voice(a, len(a.said) - 1)

    def _voice(self, a, i):
        a.said[i].asked = self.clock()
        self.engine.say(a.id, i, a.said[i].text)

    def _release(self, a):
        now = self.clock()
        self.ans, a.released, a.since, a.late = a, True, now, self.late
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
        a = Ans(kind)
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
        self._hint(a)
        while a.out < len(a.said) and a.said[a.out].snd is not None:
            s = a.said[a.out]
            if a.line is None:
                a.line = self._line("call", s.text)
                t = a.owner()           # 되짚는 말은 그 글이 갈 때까지 다른 글에 못 실린다
                if not self._unkept(a):     # 기다리라는 말은 지나가면 쓸모가 없다. 기록에도 세션에 가는 글에도 안 남긴다
                    self._write(a.line, UNDECIDED if t is not None and (a.fix or a.hand or not a.done) else "")
                if a.line.hand:
                    self.backs.append(a.line)
                    t.backs.append(a.line)
            a.line.text = " ".join(x.text for x in a.said[:a.out + 1])
            a.closed = a.done and a.out == len(a.said) - 1
            s.heard = s.heard or not s.snd      # 소리가 없으면 다 틀었다는 소식도 안 온다
            self._emit("say", line=a.line.no, i=a.out, text=s.text, snd=base64.b64encode(s.snd).decode(), last=a.closed, kind=a.kind)
            self.trace.note("say", i=a.out, secs=round(s.secs, 1))
            a.out += 1
            a.play_end = max(now, a.play_end) + s.secs
            if a.out > a.mark or a.closed:
                a.look = ""
            self._rest()
        if a.done and a.out and a.out == len(a.said) and not a.closed:
            a.closed, a.look = True, ""         # 마지막인 줄 모르고 보낸 뒤에 끝을 알았다. 빈 문장으로 닫는다
            self._emit("say", line=a.line.no, i=a.out, text="", snd="", last=True, kind=a.kind)
            self._rest()
        self._resolve(a)

    @staticmethod
    def _unkept(a):
        """기록에도 오간 말에도 안 남기는 말인가."""
        return a.kind == "wait"

    # ── 맡기기 ──
    def _hint(self, a):
        """통화의 첫 맡기기에만 고치는 법을 한 문장 붙인다. 음소거면 말로 못 고치니 안 붙인다."""
        if a.turn is not None and a.done and not a.closed and not self.hinted and not self.muted and self._hands(a):
            self.hinted = True
            self._add(a, HINT)

    @staticmethod
    def _hands(a):
        """세션에 갈 말인가. 말로 한 결정 답뿐이면 아니다."""
        return a.hand and not a.err and not a.stale and any(r["k"] != "pick" for r in a.mean.rows)

    def _resolve(self, a):
        """내 말 한 차례의 갈래를 정한다. 실제로 일어나는 일에서 정하니 화면과 어긋날 수 없다."""
        t = a.turn
        if t is None or a.settled or not a.done or a.out <= a.mark:         # 찾은 답은 「볼게요」 뒤의 소리가 나가야 답한 것이다
            return
        a.settled, rows = True, list(a.mean.rows)
        if a.err:
            self.desk.aside(t, "noans")
        elif a.mean.lost:
            self.desk.aside(t, "unclear")
        elif self._hands(a):
            self.desk.take(t, rows, a.told, a.cut or self._talking())
        elif a.hand and (a.stale or not rows):
            self.desk.miss(t) if a.cut else self._ask_only(t, a.q, a)
        elif rows and all(r["k"] == "pick" for r in rows):
            self.desk.aside(t, "card", rows)
        else:
            self.desk.aside(t, "answer", [] if a.stale else rows)

    def _talking(self):
        """사람 말이 글로 나오는 중이거나, 한 말이 아직 물음이 안 됐나."""
        return bool((self.cur is not None and self.cur.line is not None) or self.unanswered or self.waiting)

    def _free(self):
        """통화도 사람도 할 말이 없나. 여기서만 세기 시작한다."""
        return self.ready and not (self.ans or self._talking() or self.tail or self.asks or self.pre or (self.only and self.only.ans))

    def _warm(self):
        """다시 듣는 모델을 올린다. 거는 때가 아니라 첫마디를 들려준 뒤다 — 엔진과 함께 올리면 CPU 를 다퉈 첫마디가 두 배 넘게 늦었다."""
        if not self.warmed:
            self.warmed = True
            self.again.warm()

    def listen(self, t):
        """맡기는 말을 다시 듣기 시작한다 → 시작했나. 소리가 없는 줄(글로 고친 말, 끝을 잃은 말)이 끼면 못 한다."""
        us = tuple(ln.u for ln in t.all())
        if self.again is None or self.ended or not all(us):
            return False
        self._warm()
        self.fetching[us] = t
        self.engine.fetch(us)
        return True

    def _eng_pcm(self, head, data, now):
        t = self.fetching.pop(tuple(head.get("u") or ()), None)
        if t is None:
            return
        if not data:
            return self.desk.exact(t, None)
        self.again.hear(t.line.no, data, self.hint, lambda _key, text: self._post("exact", t, text))

    def _no_sound(self):
        """청한 소리는 이제 안 온다. 그 말들은 빠른 글로 간다."""
        lost, self.fetching = self.fetching, {}
        for t in lost.values():
            self.desk.exact(t, None)

    def _on_exact(self, t, text):
        self.trace.note("exact", line=t.line.no, chars=len(text or ""), at=t.s)
        self.desk.exact(t, text)

    def judge(self, t):
        if self.judger is None:
            return self.desk.judged(t, "none", [], self.clock())
        old, self.judging = self.judging, t
        if old is not None:             # 판정자는 앞 물음의 답을 안 준다
            self.desk.judged(old, "none", [], self.clock())
        rows, exact, mine = [r for r in t.mean if r["t"]], t.exact, t.all()
        fast = " ".join(ln.text for ln in mine)
        before = [f"{'사람' if ln.who == 'me' else '너'}: {ln.text[:200]}" for ln in self.talk if ln.no < mine[0].no and ln.text][-BEFORE:]
        self.lanes.do("judge", self._safe(lambda: self.judger.compare(rows, exact, lambda kind, got: self._post("judged", t, kind, got), fast, before),
                                          lambda: self._post("judged", t, "none", [])))

    def _on_judged(self, t, kind, rows):
        if self.judging is t:
            self.judging = None
        self.trace.note("judged", line=t.line.no, said=kind, at=t.s)
        self.desk.judged(t, kind, rows, self.clock())

    def ask_mean(self, t):
        self.wants = t

    def tell(self, t):
        """세기 전에 뜻을 소리로 말한다. 다 들려주면 그때부터 센다."""
        a = Ans("fix")
        a.fix, a.what, a.done, a.released = t, t.tell, True, True
        for text in t.speech():
            self._add(a, text)
        self._release(a)

    def hush(self, t):
        a = self.ans
        if a is not None and a.owner() is t:
            self._stop(a, self.clock())

    def notice(self):
        self._speak("note", NO_MEAN, front=True)

    def redo(self, old):
        """맡긴 뒤에 달라진 뜻의 말풍선. 오간 말에는 안 더한다 — 앞 담당이 같은 말을 두 번 들은 줄 안다."""
        line = self._line("me", old.exact)
        self._write(line, "hold", talk=False)
        t = Turn([line])
        self.turns.append(t)
        return t

    def _withdraw(self, no=None):
        """기다리는 말을 거둔다 → 거둔 차례들(없으면 빈 목록), 아직 못 정했으면 참. 번호를 안 주면(「취소」라는 말) 가장 새 말부터 본다: 대답을 못 들은 말
        (`tap` 에서는 대답 뒤에 선 말도), 대답을 끊은 말, 뜻만 다시 묻는 말, 기다리는 맡기기.
        끊은 대답이 넘기는 것이었는지 아직 모르면 거둘 것을 정하지 않고 적어 둔다(`_tail_done` 이 정하고, 그때까지 아무것도 안 나간다)."""
        tail, only, p = self.tail, self.only, self.desk.pend
        mine = (lambda t: True) if no is None else (lambda t: any(ln.no == no for ln in t.lines))
        got = []
        if no is None and (self.unanswered or self.waiting):       # 함께 한 물음이 될 말이라 함께 거둔다
            got = [t for t in (self.unanswered, self.waiting) if t]
            self.unanswered = self.waiting = None
        elif no is None and tail is not None and p is not None:
            tail.cancel = p
            return True
        elif tail is not None and mine(tail.turn):
            got, tail.cancel, tail.settled = [tail.turn], None, True
            self._forget(tail)
            self.desk.drop(tail.turn)           # `_tail_done` 이 이어진 말로 적기 전에
            self._tail_done(ask=False)
            return got
        elif only is not None and only.ans is not None and mine(only.turn):
            got, only.ans = [only.turn], None   # 뜻을 못 적었다고 하지 않게 먼저 뗀다
            self._give_up()
        elif p is not None and mine(p):
            got = [p]
        for t in got:
            self.desk.drop(t)
        if p in got:
            self._redo_asks(p)
        return got

    def hand_turn(self, t, text, lines, swap):
        """세션에 넘긴다. 기록과 같은 갈래라, 되짚은 말이 적힌 뒤에 나간다."""
        self._settle()                  # 되짚은 말이 이 글의 머리에 실리게 먼저 푼다

        def job():
            got = {"state": "failed", "mid": "", "why": "보내지 못했다"}
            try:
                got = self.hand(text, [ln.row for ln in lines if ln.row], swap)
            finally:
                self._post("handed", t, got)
        self.lanes.do("db", self._safe(job))

    def _mark(self, line, **cells):
        """정해진 것을 적는다(`db` 갈래에서). 잠겨 지면 한 번 더 — `hold` 로 남으면 다시 켠 뒤 다음 글에 같은 말이 또 실린다."""
        for _ in range(2):
            try:
                return line.row and self.store.set(line.row, **cells)
            except Exception as e:  # noqa: BLE001
                print(f"call-room: 맡기기 기록 실패 {type(e).__name__}", file=sys.stderr, flush=True)

    def _on_handed(self, t, got):
        ok, why = got.get("state") != "failed", str(got.get("why") or "")
        now, told = self.clock(), why
        if "세션" in why:
            why, told = "" if ok else REFUSED, ""
        self.desk.sent(t, got.get("mid") or "", why, ok, now)
        if self.ended:
            return
        if ok and got.get("state") != "sched":      # 예약으로 둔 글은 언제 시작할지 몰라 통화가 기다리지 않는다
            if self.w["k"] in call_wait.DEAD:           # 멈춘 일은 새로 맡긴 일과 함께 세지 않는다. 끝나지 않아 끝까지 남는다
                for old in self._jobs():
                    old.done = True
            t.job = True
            self._count()
            self.sure, self.sure_at, self.poll_at = None, now, now
            self.nags, self.nag_at, self.nag_what, self.nag_k, self.flash = 0, 0.0, "", "", None
        if not ok or got.get("state") == "sched":
            self.news.appendleft(("note", (NOT_YET, told or RESEND)))

    def _jobs(self):
        """안 끝난 맡긴 일. 대신한 말과 멈춘 말은 `sent` 가 아니거나 `done` 이라 저절로 빠진다."""
        return [t for t in self.turns if t.job and t.s == "sent" and not t.done]

    def _count(self):
        n = len(self._jobs())
        if n != self.n_hand:
            self.n_hand = n
            self._emit("count", n_hand=n)

    # ── 맡기고 기다리는 동안 ──
    def _since(self):
        """마지막에 맡긴 때."""
        return max((t.at for t in self._jobs()), default=self.clock())

    def _look(self, now):
        """기다리는 지금을 정하고, 바뀌었으면 화면에 보낸다."""
        a = self.ans
        if any(k == "result" for k, _t in self.news) or (a is not None and a.kind == "result" and not a.out):
            w = {"k": "done", "what": "", "still": False}
        elif self.n_hand:
            w = {"k": "unk", "what": "", "still": False} if now - self.sure_at > LOST else self.sure or {"k": "wake", "what": call_wait.WAKE, "still": False}
        elif self.flash is not None and now < self.flash[2]:
            w = {"k": self.flash[0], "what": self.flash[1], "still": False}
        else:
            w = {"k": "", "what": "", "still": False}
        self.w, since = w, self._since() if self.n_hand else now
        sent = (*w.values(), self.n_hand, since if self.n_hand else 0)
        if sent != self.w_sent and (w["k"] or self.w_sent):
            self.w_sent = sent if w["k"] else None
            self._emit("wait", **w, jobs=self.n_hand, tone=self.tone, gone_ms=0, _since=since)
        if w["k"] in call_wait.OK:
            self.nag_k = ""             # 모르다가 다시 알았다. 또 모르게 되면 또 말한다

    def _nag(self, now):
        """맡긴 일이 어떤지 말할 때면 말한다. 부르는 쪽이 통화가 조용한지 본다."""
        k, what = self.w["k"], self.w["what"]
        if self.paused or not self.linked or self.desk.waits():
            return
        if k not in call_wait.OK:
            if k != self.nag_k and (say := call_wait.words(k)):
                self.nag_k = k
                self._speak("wait", say)
            return
        gone = now - self._since()
        if self.nag is None or gone < (self.nag[self.nags] if self.nags < 2 else self.nag_at + self.nag[2]) or self.nags and gone < self.nag_at + self.nag[0]:
            return
        self.nags += 1
        self._speak("wait", call_wait.words(k, what, self.nags, gone, self.nag_what))
        self.nag_at, self.nag_what = gone, what

    # ── 끊기와 끝나기 ──
    def _stop(self, a, now):
        """대답 하나를 멈춘다(끼어들기, 멈춤 단추)."""
        self.ans, self.quiet = None, now
        a.cut = True
        self.engine.hush()
        if not a.out:                   # 아직 아무 소리도 안 냈다 — 없던 대답이다
            self._forget(a)
            if a.turn is not None:
                self.unanswered, self.un_at = a.turn, now
            if a.kind == "result":
                self.news.appendleft(("result", a.news))
            elif a.kind in ("card", "note") and a is not self.greet:
                self.news.appendleft((a.kind, tuple(s.text for s in a.said)))
            return self._rest()
        text = a.text()
        a.line.text, a.line.heard = text, min(self._reached(a, now), len(text))
        self.last_ans = (now, text)
        self._emit("hush", line=a.line.no, heard=a.line.heard)
        self._keep(a.line, text=text, heard=a.line.heard)
        a.told = a.told or (a.done and a.line.heard >= len(text))
        if a.told and a.owner() is not None:
            self.desk.said(a.owner(), a.what)
        if a.turn is not None and a.look and not a.settled:     # 「볼게요」만 들었지 답은 못 들었다. 첫 소리 앞에 이어 한 말처럼 다음 말과 함께 묻는다
            self._forget(a)
            self.unanswered, self.un_at = a.turn, now
        elif not a.done and a.turn is not None:
            self.tail, self.tail_at = a, now        # 「할게요」를 듣고 끼어들었을 수 있다. 넘김 표시가 있나만 마저 본다
        elif not a.done:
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
        """끊긴 대답의 표시가 왔거나, 안 온다고 정했다."""
        a, self.tail = self.tail, None
        t, known, p = a.turn, a.done and not a.err, a.cancel
        if p is not None:               # 「취소해」가 먼저 왔다. 넘기는 말이었으면 그것을(앞의 맡기기를 합쳐 되짚었으면 그것까지), 아니면 앞의 맡기기를 거둔다. 끝내 모르면 둘 다 — 못 거두는 쪽이 더 나쁘다
            if known and not a.hand:
                self._resolve(a)
            else:
                a.settled = True
                self.desk.drop(t)
            if (not (known and a.hand) or a.base is p) and p is self.desk.pend:
                self.desk.drop(p)
                self._redo_asks(p)
        elif known:
            self._resolve(a)
        elif not a.settled:
            a.settled = True
            if a.told:                  # 「멈춤」을 눌러 끊었다. 이어진 말이 없다
                self.desk.aside(t, "noans")
            else:
                self.desk.put(t, "swap")
                b = next((b for b in self.asks if b.turn is not None), None)
                if b is not None:
                    b.turn.base = [*b.turn.base, *t.all()]
                else:
                    self.orphan = [*self.orphan, *t.all()]
        asks, self.asks = self.asks, []
        for b in asks:
            self._think(b)

    def _finish(self, a, now):
        """대답을 끝까지 들려줬다."""
        self.ans, self.quiet, self.last_talk = None, now, max(self.last_talk, now) if a.kind != "note" else self.last_talk
        if a.line is not None:
            self.last_ans = (now, a.text())
            self._keep(a.line, text=a.text())
            a.told = True
            if a.owner() is not None:
                self.desk.said(a.owner(), a.what)
            if a.kind == "answer" and self.w["k"] in call_wait.OK:       # 물음에 답한 것도 기다리는 사람에게 한 번 말한 것이다
                self.nags, self.nag_at = self.nags + 1, now - self._since()
            if a.mean.bye and a.turn is not None and not self.waiting:      # 인사를 듣는 동안 한 말이 있으면 통화를 잇는다
                self.bye_at, self.byer = now, a.turn
        self._rest()
        self._ask_waiting()

    def _ask_waiting(self):
        if self.waiting and self.ans is None:
            t, self.waiting = self.waiting, None
            self._question(t)

    @staticmethod
    def _words_of(lines):
        """물음의 글. 두 귀의 글이 다른 줄이 있으면 둘 다 싣는다."""
        return call_mean.question(" ".join(ln.text for ln in lines), " ".join(ln.alt or ln.text for ln in lines) if any(ln.alt for ln in lines) else "")

    def _question(self, t):
        t, self.unanswered = self._join(self.unanswered, t), None
        self._reply(t, None)

    def _reply(self, t, pre):
        """물음이 된 차례의 대답을 내보낸다. 미리 지은 답은 같은 글을 물었을 때만 쓴다."""
        t.base, self.orphan = [*self.orphan, *t.base], []
        self.show(t)
        q = self._words_of(t.lines)
        if pre is not None and pre.q == q:
            self.pre, pre.turn = None, t
            return self._release(pre)
        self._drop_pre()
        self._release(self._ask("answer", q, t))

    # ── 엔진의 사건 ──
    def _on_engine(self, head, data):
        if self.ended:
            if self.closing is not None:
                if head.get("t") == "pcm":
                    self._eng_pcm(head, data, self.clock())
                elif head.get("t") == "gone":
                    self._no_sound()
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
        self._lose_words(now)
        self._rest()
        for t in self.turns:                    # 쥐고 있던 소리는 없어졌고 번호는 1부터 다시 센다
            for ln in t.lines:
                ln.u = 0
        self._no_sound()
        self.engine.open(self.opts, self._heard_engine)
        for a in {self.ans, self.greet} - {None}:       # 옛 엔진에 맡겼던 소리는 안 온다. 새 엔진의 줄에 다시 세운다
            for i, x in enumerate(a.said):
                if x.asked is not None and x.snd is None and not a.dead:
                    self._voice(a, i)

    def _lose_words(self, now):
        """받아쓰던 말의 끝이 안 온다. 들은 데까지 남기고, 이어 말하면 앞에 붙는다."""
        u, self.cur = self.cur, None
        if u is not None and u.line is not None:
            self._emit("hear", line=u.line.no, text=u.line.text, done=True)
            self._write(u.line, UNDECIDED)
            self.unanswered, self.un_at = self._join(self.unanswered, self._open(u.line)), now
            self.show(self.unanswered)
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
        secs, over = num(head.get("secs"), 0.0), num(head.get("over"), 0.0)
        self.trace.note("miss", secs=secs, over=over)
        if secs >= MISS and over >= OVER and (self.ans is None or not self.ans.out or self._silent(self.ans, now)):      # 대답하는 중의 소리는 되울림이나 맞장구다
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
        self.desk.missed()                      # 사람이 말했다고 알려 준 말을 놓쳤다. 고치려던 말일 수 있다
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
            u = self.cur = Utter(said if now - at < ECHO else "")
        if u.line is None:
            if a is not None and (a.out or a.hummed):
                u.spoken = ("음 " if a.hummed else "") + (a.line.text if a.out else "")
            if not any(c.isalnum() for c in text) or call_turn.is_echo(text, u.spoken):
                return False
            u.line = self._line("me")
        new = text != u.line.text
        if new:
            u.line.text = text
            self._emit("hear", line=u.line.no, text=text, done=False)
        self.quiet = self.last_talk = now
        self.warned = self.bye_at = None
        if a is not None and (not self.tap or not a.out or self._silent(a, now)):
            self._stop(a, now)
        self.desk.talk()
        before = [ln for t in (self.unanswered, self.waiting) if t for ln in t.lines]
        if new and u.seen != before:        # 말풍선은 말을 시작할 때 한 번 선다. 자라는 글은 `hear` 가 나른다
            u.seen = before
            self._turn(Turn([u.line]), [*before, u.line], "hear", " ".join(ln.text for ln in [*before, u.line]))
        return True

    def _eng_part(self, head, data, now):
        self._words(str(head.get("text") or ""), now)

    def _eng_early(self, head, data, now):
        text = str(head.get("text") or "")
        if not self._words(text, now) or self.ans is not None or not self._early_ask(text):
            return
        self._drop_pre()
        self.cur.line.alt = str(head.get("alt") or "")
        self.pre = self._ask("answer", self._words_of([*(self.unanswered.lines if self.unanswered else ()), self.cur.line]))

    def _cancels(self, text):
        return call_turn.is_cancel(text)

    def _early_ask(self, text):
        """말이 끝나기 전에 미리 물을 글인가."""
        return not (self._cancels(text) and self._can_withdraw())

    def _can_withdraw(self):
        return bool(self.desk.pend or self.tail or self.unanswered or (self.only and self.only.ans))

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
        line.u, line.alt = head.get("u") if type(head.get("u")) is int else 0, str(head.get("alt") or "")
        self._emit("hear", line=line.no, text=text, done=True)
        self.late = num(head.get("late"), 0.0)
        self.trace.note("late_end", secs=self.late)
        try:
            self._spoke(line)
        finally:
            self.late = 0.0
        self.missed = 0                         # 물음에 실어 보낸 뒤에 — 「내 말 들려?」에 못 들은 것을 못 들었다고 답한다

    def _spoke(self, line, typed=False):
        """사람의 말 한 줄이 끝났다. 고쳐 적은 글도 방금 한 말처럼 여기로 온다."""
        self._write(line, UNDECIDED)
        got = self._cancels(line.text) and self._withdraw()
        t = self._open(line, typed)
        if got:
            self._drop_pre()
            self.desk.put(t, "cancel")
            self._speak("note", KEPT if got is not True and any(x.s == "keep" for x in got) else CANCELED, front=True)
        elif self.ans is not None:              # `tap` — 듣던 대답이 끝나면 묻는다
            self.waiting = self._join(self.waiting, t)
            self.show(self.waiting)
        else:
            t, self.unanswered = self._join(self.unanswered, t), None
            self._reply(t, self.pre)

    def _eng_hum(self, head, data, now):
        self.hum = data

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
            self.fresh = self.came = True
            self._replay(now)

    def _replay(self, now):
        """끊기거나 서 있던 동안 못 튼 문장을 이제 튼다."""
        a = self.ans
        if a is not None and a.out:
            a.play_end = max(a.play_end, now + sum(s.secs for s in a.said[:a.out] if not s.heard))

    def _on_take(self, device, box, app=False):
        if self.ended:
            return box.put({"call": None})
        new = Buf()
        cid = secrets.token_hex(16)
        a = self.ans
        live = a.line.no if a is not None and a.line is not None else None
        with self._cond:
            old = self._bufs[self.cid]
            for item in old.items:              # 오간 말은 그대로 가고, 이미 들은 소리와 신호음은 안 간다
                if item["t"] in ("tone", "hum", "unduck", "state", "voice", "miss", "nosay"):
                    continue
                item = {k: v for k, v in item.items() if k != "n"}
                if item["t"] == "say" and (item["line"] != live or a.said[item["i"]:item["i"] + 1] and a.said[item["i"]].heard):
                    item["snd"] = ""
                new.put(item)
            new.put({"t": "state", "s": self.s})
            old.put({"t": "end", "why": "moved", "text": ENDS["moved"]})
            old.shut = True
            self._bufs[cid] = new
            self.cid, self.device = cid, device
            self._held_by(app)
            self._cond.notify_all()
        self.muted = False
        self.linked, self.came, self.paused, self.seen, self.next, self.parts, self.gap_at, self.cut_at = 0, False, False, self.clock(), 1, {}, None, None
        box.put({"call": cid})

    def _on_leave(self, why, text, box):
        self._end(why, text, at_once=True)
        box.put({})

    def _on_act(self, name, fields, box):
        now = self.seen = self.clock()
        box.put(self._act(name, fields, now) or {"ok": True, "why": ""})

    def _act(self, name, fields, now):
        no, i = fields.get("line"), fields.get("i")
        if name in ("drop", "give", "edit", "shut", "write"):
            return {"ok": False, "why": "통화가 끝났어요"} if self.over else self._act_turn(name, no, fields, now)      # 갈래가 닫혔다. 받아도 안 간다
        if self.ended:
            return {"ok": name == "end", "why": "" if name == "end" else "통화가 끝났어요"}
        if name == "end":
            self._end("user")
        elif name == "stop":
            if self.ans is not None:
                self.ans.told = True            # 화면에서 읽었다고 친다. 되짚던 말이면 바로 센다
                self._stop(self.ans, now)
                t, self.unanswered = self.unanswered, None
                if t is not None:               # 답하기 전에 그만두라고 했다. 놓친 말로 닫으면 앞서 맡긴 부탁까지 선다
                    self.desk.aside(t, "answer")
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
            was, self.paused, self.muted = self.paused, fields.get("paused") is True, name == "mute"
            self.trace.note(name, paused=self.paused)
            if was and not self.paused:
                self._replay(now)
        else:
            return {"ok": False, "why": "모르는 동작이에요"}
        return None

    def _act_turn(self, name, no, fields, now):
        """내 말풍선의 단추와 고치는 판. 끝난 통화도 방이 사는 동안 받는다."""
        t, p, gone = self._find(no) if type(no) is int else None, self.desk.pend, {"ok": False, "why": "통화가 끝났어요" if self.ended else GIVEN}
        if name == "drop":
            got = self._withdraw(no if type(no) is int else -1)
            if not got:
                return {"ok": False, "why": GIVEN}
            if self.ended:
                return None
            self.hush(got[0])
            if self.ans is None:                # 다른 말에 답하는 중이면 말하지 않는다. 거둔 것은 화면에 보인다
                self._speak("note", KEPT if got[0].s == "keep" else CANCELED, front=True)
            return None
        if t is None or t.s in ("going", "drop", "keep", "swap", "over", "cancel", "swapsent"):
            return None if name in ("edit", "shut") and not self.ended else gone
        if name in ("edit", "shut") and self.ended and t is not p and not (p is not None and p.of is t):
            return gone                 # 끝난 통화의 화면은 받았다는 답만 보고 「맡기기를 멈췄다」를 그린다
        if name == "edit":
            self.desk.edit(t, now)
        elif name == "shut":
            self.desk.shut(t, now, "words" if self._talking() else "" if self._free() else "reply")
        elif name == "give":
            if not self.desk.give(t):
                return gone
        else:
            rows = [{"t": x, "k": ""} for x in (" ".join(x.split()) for x in str(fields.get("text") or "").splitlines()) if x]
            if not rows:
                return {"ok": False, "why": "글이 비었어요"}
            if t is p or t.s == "fail":
                self.desk.write(t, rows)
            elif t.s == "sent":
                new = self.redo(t)
                self.desk.replaced(t, new)
                new.of, new.exact = t, t.exact
                self.desk.write(new, rows)
            elif self.ended:
                return gone
            else:
                self._typed(" ".join(r["t"] for r in rows), now)
        if p is not None and p is not self.desk.pend:
            self._redo_asks(p)
        return None

    def _typed(self, text, now):
        """맡기는 말이 아니던 것을 고쳐 적었다. 방금 한 말처럼 처음부터 알아듣는다."""
        if self.ans is not None:
            self._stop(self.ans, now)
        self.desk.talk()
        line = self._line("me", text)
        if self.cur is None or self.cur.line is None:
            return self._spoke(line, typed=True)
        self._write(line, UNDECIDED)            # 말하는 중이다. 그 말과 한 물음이 된다
        self.unanswered, self.un_at = self._join(self.unanswered, self._open(line, typed=True)), now
        self.show(self.unanswered)
        self._drop_pre()

    # ── 때가 된 일 ──
    def _tick(self, now):
        if self.ended:
            if self.closing is not None and (not self.fetching or now > self.closing):
                self._let_go()
            self.desk.tend(now, True, False)
            self._settle()              # 갈래를 닫기 앞에. 닫은 뒤의 쓰기는 안 돈다
            if self.closing is None and not self._busy() and not self.over:
                self.over = True
                if self.judger is not None:
                    self.lanes.do("judge", self._safe(self.judger.close))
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
            self._lose_words(now)
        if self.tail is not None and now - self.tail_at > TAIL:
            self._forget(self.tail)
            self._tail_done(ask=False)
        if self.only is not None and now > self.only.until:
            o = self.only
            self.lanes.do("brain", self._safe(lambda: o.n is not None and self.brain.drop(o.n)))
            self._on_only(o, None, "timeout")
        if self.unanswered and self.cur is None and now - self.un_at > NOANS:
            t, self.unanswered = self.unanswered, None          # 끝을 잃은 말 뒤로 이어 한 말이 없다
            self.desk.aside(t, "unclear")
        if self.waiting and self.cur is None:
            if self._silent(self.ans, now):     # 앞말을 듣는 동안 한 말이다. 이제 멈출 소리가 없으니 다 찾기를 기다리지 않는다
                self._stop(self.ans, now)
            self._ask_waiting()
        if self.wants is not None and not (self._talking() or self.tail or self.asks or self.pre or self.only) and (self.ans is None or self.ans.done):
            t, self.wants = self.wants, None
            if t is self.desk.pend and t.s == "held":
                self._ask_only(t, t.exact)
        self._look(now)
        self._settle()                          # 세기 앞에 — 갈래를 못 받고 버려진 말이 앞의 맡기기를 멈춰야 하면 먼저 멈춘다
        self.desk.tend(now, self._free(), self.voice)
        if not self.warmed and self._free():
            self._warm()
        if not self.ready and now > self.ready_by:
            return self._end("engine", "통화 엔진이 준비되지 않아요")
        if now - self.seen > (STALE if self.linked else self.net if self.came else NET):
            return self._end("net")
        if now - self.t0 > LONG:
            return self._end("long")
        if self.app and self.paused:            # 앱이 쥔 통화가 멎었다(다른 통화, 녹음). 풀린 뒤부터 다시 센다
            if self.warned is not None:
                self._unwarn(now)
            self.warned, self.last_talk = None, max(self.last_talk, now)
        elif (a is not None and a.kind != "note") or any(k != "note" for k, _t in self.news):
            self.warned, self.last_talk = None, now         # 끝낸다고 알린 뒤에 온 결과도 끝까지 들려준다
        elif self.w["k"] not in ("", *call_wait.DEAD, "unk") or self.desk.waits() or self.ans or self.cur or self.pre:
            if self.warned is None:
                self.last_talk = max(self.last_talk, now)
        elif self.warned is None and now - self.last_talk > self.idle - WARN and self.ready:
            self.warned = now
            self._speak("note", IDLE, front=True)
        if self.warned is not None and now - self.warned > WARN:
            return self._end("idle")
        if self.bye_at is not None and self.byer.s in ("held", "unclear"):
            self.bye_at = None                  # 함께 한 부탁의 뜻을 못 적어 사람을 기다린다. 끊으면 그 부탁이 사라진다
        if self.bye_at is not None and self.only is None and self.ans is None and now - self.bye_at > (BYE if not self.voice else 2 * BYE):
            return self._end("bye")
        if not self.polling and now >= self.poll_at:
            self._poll(now)
        if not self.ready or self.ans or self.pre or self.cur or self.voice or self.waiting or self.tail or self.only or now - self.quiet < QUIET:
            return
        if not self.news:
            self._nag(now)
        else:
            kind, texts = self.news.popleft()
            if kind == "result":
                asked, text = texts
                a = self._ask("result", RESULT.format(first=FIRST.format(asked=" / ".join(asked)) if asked else "", text=text))
                a.news = texts
                self._release(a)
            elif kind == "card" and self.w["k"] == "ask" and call_wait.TAP not in texts:
                self.nag_k = "ask"
                self._speak(kind, (*texts, call_wait.TAP))
            else:
                self._speak(kind, texts)

    def _busy(self):
        """통화는 끝났는데 아직 할 일이 있나. 있으면 방이 더 산다."""
        return bool(self.desk.pend or self.desk.going)

    def _hums(self, a):
        """늦으면 「음,」을 먼저 낼 대답인가."""
        return a.turn is not None

    def _slows(self, a):
        """늦으면 소리 신호를 낼 대답인가."""
        return a is not self.greet

    def _unwarn(self, now):
        """거둔 「곧 끝낼게요」를 풀린 뒤에 틀면 거짓말이다. 앱에 간 소리와 줄에 선 것을 버린다."""
        if self.ans is not None and tuple(s.text for s in self.ans.said) == IDLE:
            self._stop(self.ans, now)           # 소리가 오기 전이면 줄에 도로 선다
        if ("note", IDLE) in self.news:
            self.news.remove(("note", IDLE))

    def _tick_ans(self, a, now):
        if a.look:
            self._rest()                        # 찾는 것이 바뀌었나, 앞말을 다 들려줬나. 사건마다 그 바로 뒤에 온다
        if self.ready:
            if a.out < len(a.said) and a.said[a.out].asked is not None and now - a.said[a.out].asked > SAY:
                a.said[a.out].snd = b""         # 소리를 못 만들었다. 글이라도 보인다
                self._flush(a)
            if a is self.greet and not a.said and not a.done and now - a.since > GREET:
                self._forget(a)                 # 늦게 온 첫마디가 짧은 말 뒤에 붙지 않게 새 대답으로 갈음한다
                self.greet = a = Ans("note")
                a.done = True
                self._add(a, self.hello)
                self._release(a)
            if a.turn is not None and not a.done and not a.out and now - a.since > NOANS:
                self._forget(a)
                b = Ans("answer", a.q, a.turn)
                b.done, b.err, b.hummed = True, "late", a.hummed
                self._add(b, SORRY)
                return self._release(b)
            if self._hums(a) and not a.out and not a.hummed and self.hum and self.hums and not self.voice and not self.paused and now - a.since + a.late > HUM:
                a.hummed, a.play_end = True, now + ogg_secs(self.hum)
                self._emit("hum", snd=base64.b64encode(self.hum).decode())
                self.trace.note("hum")
            if self._slows(a) and not a.out and not a.slow and now - a.since > SLOW:
                a.slow = True
                self._emit("tone", k="slow")
        if a.closed and (all(s.heard for s in a.said) or (self.linked and not self.paused and now > a.play_end + HEARD)):
            self._finish(a, now)

    def _poll(self, now):
        self.polling = True

        mids = [t.mid for t in self.turns if t.mid and t.s in ("sent", "swapsent") and not t.done]

        def job():
            got = {}
            try:
                got = {**self.watch.poll(mids), "mids": mids}
            finally:
                self._post("poll", got)
        self.lanes.do("watch", self._safe(job))

    def _on_poll(self, got):
        now = self.clock()
        self.polling, self.poll_at, had = False, now + POLL, self.n_hand
        if self.ended:
            return
        for text in got.get("typed") or ():     # 통화 중에 글로 친 것. 화면과 기록에는 제 말풍선이 따로 있다
            line = Line(0, "me", text)
            line.hand = "sent"
            self.talk.append(line)
        for t in [t for t in self.turns if t.mid and t.mid in (got.get("halted") or ()) and not t.done]:
            p = self.desk.pend
            self.desk.halted(t)
            if p is not None and p is not self.desk.pend:
                self._redo_asks(p)
        self._count()
        if had and not self.n_hand:
            self.flash = ("halt", "", now + FLASH)
        over = got.get("over")
        if over or (over is None and got.get("done")):      # None 은 어느 글이 끝났는지 모른다는 뜻이다
            fin = [t for t in self.turns if t.s in ("sent", "swapsent") and not t.done and (over is None or t.mid in over or not t.mid)]
            for t in fin:
                t.done = True                               # 끝난 일은 고친 뜻으로 다시 시키지 않는다
            self.asked += [w for t in fin if t.s == "sent" for w in t.words()]
        self._count()
        fresh = all(t.mid in got.get("mids", ()) for t in self._jobs() if t.mid)      # 살피기가 시작한 뒤에 맡긴 일이 있으면 앞일의 얘기다
        if fresh and (w := got.get("wait")) is not None and w["k"] != "unk":
            self.sure, self.sure_at = w, now
        self.dry = self.dry + 1 if self.asked and not got.get("done") else 0
        if got.get("done"):
            asked, self.asked = tuple(self.asked), []
            if self.mute_result and had and not self.n_hand:
                self.flash = ("done", "답은 화면에 있다", now + FLASH)
        elif self.dry > 2:                                  # 답을 안 쓰고 끝난 턴이다. 소리만 멎으면 끊긴 줄 안다
            self.asked = []
            if not self.mute_result:
                self.news.append(("note", NO_ANSWER))
        if got.get("done") and not self.mute_result:
            old = next((n for n in self.news if n[0] == "result"), None)
            if old is not None:                             # 아직 못 들려준 답이 있다. 뒤의 답이 덮지 않게 잇는다
                self.news.remove(old)
                asked, got["done"] = (*old[1][0], *asked), f"{old[1][1]}\n{got['done']}"
            self.news.append(("result", (asked, got["done"])))
        cards = got.get("cards") or ()
        if cards:
            head = "화면에 결정 카드를 올렸어요." if len(cards) == 1 else f"화면에 결정 카드 {COUNT[len(cards)] if len(cards) < len(COUNT) else len(cards)} 개를 올렸어요."
            self.news.append(("card", (head, cards[0] if len(cards) == 1 else f"첫 번째는 {cards[0]}")))
        if got.get("closed"):
            self._end("closed")

    # ── 끝 ──
    def _end(self, why, text="", at_once=False):
        if self.ended:
            return
        now = self.clock()
        if self.cur is not None and self.cur.line is not None:
            self._write(self.cur.line, UNDECIDED)
            self.unanswered = self._join(self.unanswered, self._open(self.cur.line))
        self._drop_pre()
        if self.ans is not None:
            self._stop(self.ans, now)
        self.asks = []
        if self.tail is not None:
            self._forget(self.tail)
            if self.tail.cancel is not None:
                self._tail_done(ask=False)
        if any(t.s == "catch" and call_turn.takes_back(t.heard()) for t in self.turns):       # 「아니 취소해」 하고 바로 끊었다. 못 알아들은 채 앞 부탁을 보내지 않는다
            self.desk.missed()
        self.cur = self.tail = self.only = self.wants = self.unanswered = self.waiting = None      # 끝난 뒤의 누름이 끝난 말을 다시 집지 않게
        for t in [t for t in self.turns if t.s == "catch"]:       # 알아듣던 말은 안 맡긴다. 통화를 닫기 전에 적는다
            self.desk.put(t, "over")
        self.desk.end(now)
        self._bow(why, text or ENDS.get(why, ""))
        self.lanes.do("brain", self._safe(self.brain.close))
        self.lanes.do("db", self._safe(lambda: self.store.close(why)))
        self.lanes.do("db", self._safe(lambda: self.trace.close(why)))
        self.closing = now + LAST
        if not self.fetching or at_once:
            self._let_go()

    def _bow(self, why, text):
        """끝났다고 알리고 내려가는 줄을 닫는다."""
        self._emit("end", why=why, text=text)
        with self._cond:
            self.ended, self.s = why, "off"
            self._bufs[self.cid].shut = True
            self._cond.notify_all()

    def _let_go(self):
        """엔진과 통화 자리를 놓는다. 엔진은 다음 통화가 이어 쓰니, 자리를 비운 뒤에 닫으면 새 통화를 닫는다."""
        self.closing = None
        self._no_sound()
        self.engine.close()
        if self.again is not None:
            self.again.close()          # 듣던 것은 마저 듣고 알려 준다
        if self.on_end is not None:
            self.on_end(self)

    def _shut(self):
        self.store.shut()
        self.watch.shut()
