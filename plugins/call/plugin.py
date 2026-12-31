"""실시간 음성 통화 팀 선택 플러그인(이슈 #20871, 설계 specs/2026-12-31-voice-call-20871-design.md) — 이슈 하나에 전화를 걸어 말로 묻고 맡긴다.

- 주소와 응답 코드는 핵심 `calldoor` 가, 여기는 제공자 자리 `call` 을 맡는다. 통화는 관제소에 하나다. 차례는 `call_room`, 소리는 `call_link` 뒤의 엔진,
  대답은 `call_brain` 이다. 이 파일은 그 셋에 기록(`calllog`), 넘기기(`callhand`), 이슈 살피기(`_Watch`)를 이어 준다.
- 엔진은 `<관제소>/plugins/call/bin/call-install` 이 깐다. 안 깔았으면 켜져 있어도 화면에 단추가 없다(`available`).
- **결정에는 답하지 않는다** — 결정, 물음, 권한 카드는 올라온 것만 말하고 답은 화면에서 받는다(그물 `tests/test_call_plugin.py`).
- **등록은 부작용이 없다.** 콘솔이 꺼지며 열린 채 남은 통화 기록은 콘솔에서 처음 불릴 때 한 번 닫는다 — 플러그인은 `coord.IN_CONSOLE` 이 켜지기 전에
  실리고, 화면을 미리 짓는 프로세스도 이 파일을 싣는다. 거기서 닫으면 산 통화가 닫힌다."""
import json
import sys
import threading
import time

import call_brain
import call_brief
import call_engine
import call_link
import call_room
import call_trace
import callhand
import calllog
import coord
import permask
import sessguard
import tracker

KEEP = 60.0             # 끝난 통화를 이만큼 쥔다. 뒤늦은 조각에 「모르는 통화」라고 답하면 화면이 끝난 까닭 대신 「끊김」을 보인다
WHY_OFF = "통화 엔진이 아직 안 깔렸어요"
WHY_CLOSED = "닫힌 이슈에는 걸 수 없어요"
WHY_BUSY = "다른 통화가 이어지고 있어요"
WHY_LEFT = "다른 이슈로 통화를 옮겼어요"


class _Db:
    """연결은 스레드마다 하나 — sqlite 연결은 연 스레드에서만 쓴다. `shut` 이 부른 스레드의 것을 닫는다."""

    def __init__(self):
        self._own = threading.local()

    @property
    def conn(self):
        if getattr(self._own, "conn", None) is None:
            self._own.conn = tracker.connect()
        return self._own.conn

    def shut(self):
        conn, self._own.conn = getattr(self._own, "conn", None), None
        if conn is not None:
            conn.close()


class _Store(_Db):
    """방의 `store` — 통화 하나의 기록."""

    def __init__(self, iid, who, device):
        super().__init__()
        self._args, self._id = (iid, who, device), 0

    def open(self):
        self._id = calllog.open_call(self.conn, *self._args)

    def add(self, who, text, hand=""):
        return calllog.add_line(self.conn, self._id, who, text, hand)

    def set(self, line, **cells):
        calllog.set_line(self.conn, line, **cells)

    def close(self, why):
        calllog.close_call(self.conn, self._id, why)


def _closed(conn, iid):
    """그 대화의 이슈가 모두 닫혔거나 없나 — 팀으로 올리면 옛 번호만 닫힌다."""
    rows = [tracker.get(conn, i) for i in tracker.talk_ids(conn, iid)]
    return all(r is None or r["state"] == "done" for r in rows)


def _card(row):
    """세션이 띄운 카드 한 장의 제목. 권한 요청의 명령은 읽어 주지 않는다 — 귀로 들어 판단할 수 있는 글이 아니다."""
    if row["can_answer"]:
        try:
            return call_brief._plain(json.loads(row["tool_input"])["questions"][0]["question"], 80)
        except (ValueError, LookupError, TypeError):
            pass
        return "세션이 하나를 물었어요."
    return "세션이 권한을 물었어요."


class _Watch(_Db):
    """방의 `watch` — 그 이슈에서 새로 생긴 일. `poll` 의 첫 부름은 지금을 바탕으로만 잡는다."""

    def __init__(self, iid):
        super().__init__()
        self._iid, self._turn, self._seen = iid, None, None

    def sheet(self, lines, name="", missed=0):
        try:
            rows = sessguard.shown_rows()
        except sessguard.RegistryError:
            rows = None
        return call_brief.sheet(self.conn, self._iid, lines=lines, agents=None, registry=rows, name=name, missed=missed)

    def poll(self):
        conn, iid = self.conn, self._iid
        self._turn, done = call_brief.session_done(conn, iid, self._turn)
        titles = {("dec", d["id"]): call_brief._plain(d["title"], 80) for d in tracker.unanswered_decisions(conn, iid)}
        titles.update({("ask", r["id"]): _card(r) for r in reversed(permask.recent_of(conn, call_brief._sessions(conn, iid)))
                       if r["state"] == "pending"})
        typed = {("chat", c["id"]): c["text"] for c in tracker.talk_chats(conn, iid) if not c["via"] and c["state"] != "withdrawn"}
        old, self._seen = self._seen, (self._seen or set()) | titles.keys() | typed.keys()
        if old is None:
            titles, typed = {}, {}
        return {"done": done, "cards": [t for k, t in titles.items() if k not in old] if titles else [],
                "typed": [t for k, t in typed.items() if k not in old] if typed else [], "closed": _closed(conn, iid)}


class Calls:
    """제공자 `call`. `_gate` 는 걸기를 하나씩 세우고 `_lock` 은 표만 지킨다. 방은 자기 스레드에서 `_ended` 를 부르므로
    `_lock` 을 쥔 채 방에 묻지 않는다."""

    def __init__(self, engine=None, brain=call_brain.Brain, room=call_room.Room, clock=time.monotonic):
        self._engine, self._brain, self._make, self._clock = engine or call_link.Engine(), brain, room, clock
        self._gate, self._lock = threading.Lock(), threading.Lock()
        self._room, self._past, self._swept = None, [], False      # `_past` 는 [(끝난 때, 방)]

    def _sweep(self):
        if self._swept or not coord.IN_CONSOLE:
            return
        with self._lock:
            if self._swept:
                return
            try:
                conn = tracker.connect()
                try:
                    calllog.sweep(conn)
                finally:
                    conn.close()
                self._swept = True
            except Exception as e:  # noqa: BLE001 — 못 닫아도 화면은 떠야 한다. 다음 부름이 다시 한다
                print(f"call: 남은 통화 기록을 못 닫았다 ({type(e).__name__})", file=sys.stderr, flush=True)

    def _ended(self, room):
        with self._lock:
            if self._room is room:
                self._room = None
            self._past.append((self._clock(), room))

    def _find(self, cid):
        with self._lock:
            now = self._clock()
            self._past = [(t, r) for t, r in self._past if now - t < KEEP or not r.over]
            for room in (self._room, *(r for _t, r in self._past)):
                if room is not None and room.knows(cid):
                    return room
        return None

    def available(self):
        self._sweep()
        return call_engine.installed()

    def start(self, iid, who, device, take=False, mic=None):
        self._sweep()
        if not call_engine.installed():
            return {"error": "off", "why": WHY_OFF}
        with self._gate:
            conn = tracker.connect()
            try:
                if _closed(conn, iid):
                    return {"error": "closed", "why": WHY_CLOSED}
                same, settings = tracker.talk_ids(conn, iid), calllog.settings(conn, who)
            finally:
                conn.close()
            room = self._room
            if room is not None and take:
                if room.iid in same:
                    cid = room.take(device)
                    if cid:
                        return {"call": cid}
                else:
                    room.leave("moved", WHY_LEFT)
                room = self._room       # 끝난 방은 돌아오기 전에 자리를 비운다
            if room is not None:
                now = room.now()
                return {"error": "busy", "why": WHY_BUSY, "other": {k: now[k] for k in ("device", "iid", "secs")}}
            self._swept = True          # 이제부터 열린 기록은 산 통화다
            room = self._make(iid, who, device, engine=self._engine, brain=self._brain(settings["call.model"]), store=_Store(iid, who, device),
                              hand=lambda text: callhand.send(iid, text), watch=_Watch(iid), settings=settings, on_end=self._ended,
                              trace=call_trace.Trace(time.strftime("%Y%m%dT%H%M%S"), iid, device, mic))
            with self._lock:
                if not room.ended:      # 짓자마자 끝났으면 `_ended` 가 먼저 왔다
                    self._room = room
            return {"call": room.cid}

    def up(self, cid, seq, data):
        room = self._find(cid)
        if room is None:
            return "gone"
        room.up(cid, seq, data)         # 끝났거나 옮겨 간 통화의 조각은 방이 버린다
        return ""

    def down(self, cid, after):
        room = self._find(cid)
        return None if room is None else room.down(cid, after)

    def act(self, cid, name, fields):
        room = self._find(cid)
        return {"ok": False, "why": "gone"} if room is None else room.act(cid, name, fields)

    def now(self):
        self._sweep()
        room = self._room
        return None if room is None else room.now()


def register(reg):
    reg.provider("call", Calls())
