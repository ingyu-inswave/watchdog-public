"""아이디어 통화의 방(이슈 #20896, 설계 4.1~4.3·4.5·4.7) — 이슈 통화의 방(`call_room.Room`)에서 차례와 끼어들기, 소리를 그대로 쓰고 셋을 바꾼다.

- **대답하지 않기로 할 수 있다.** 통화 담당은 `plain=True` 라 답이 통째로 온다. `[듣기]` 면 소리도 줄도 없이 그 차례를 닫고(`_listen_on`) 화면의 상태만 `quiet` 로 바꾼다.
- **대답을 쥔다.** 사람이 바라지 않은 대답은 말이 끝난 때부터 `idea.wait` 가 조용히 지나야 나간다(`_due`). 그 전에 이어 말하면 버리고 앞말과 한 물음으로 다시 묻는다(방의
  `unanswered` 길). 바란 대답(`Ans.soon` — 물음으로 끝난 말과 「의견 묻기」)은 준비되는 대로다.
- **끝낸 뒤 10초를 선다**(`park`). 그동안 듣기와 묻기가 모두 서고, 새로 온 말의 끝은 적기만 한다.
- **뒤에서 찾는다**(판 2, `finder` 가 있을 때). 답 끝의 `[찾기]` 를 떼어 맡기고(`_seek`) 닿은 것을 다음 물음의 상태 한 장에 싣는다. 사람이 물어서 찾은 것은 빚이다(`Hunt.owe`) —
  사람이 그 답을 들은 때에만 갚아지고, 다음 말의 대답에 실려 가거나 아무도 말이 없을 때 따로 한 번 말한다(`_tell_found`). 버려진 대답에 실렸던 것은 그대로 빚이다.
- **남긴 글에 이어 건다**(`seed`). 그 글이 상태 한 장의 첫머리에 서고 첫마디가 그것을 묻는다.

맡기기, 이슈 살피기, 읽기 도구, 말로 거두기와 끊기는 없다. 맡기기의 상태 기계 자리에는 아무 일도 안 하는 `Still` 이 선다.
차례(`Turn`)는 `catch` 로 열려 `close_turn` 한 곳에서 닫힌다. 닫을 때 마지막 줄에 `way` 를 적는다 — `calllog.idea_rows` 가 그것으로 차례를 가른다.
끝난 방은 아이디어를 남기고(`keep`) 다시 듣기를 마저 기다린 뒤 `done` 을 세운다. 내려가는 `end` 줄은 `keep` 의 답을 싣고 가되 오래는 안 기다린다."""
import math
import re
import sys
import threading
import time

import call_brain
import call_idea
import call_room
import call_turn
from call_hold import Turn
from call_parts import Ans, num

PAUSE = 0.9             # 이만큼 조용하면 묻는다. 말할지를 통화 담당이 고르니 설정(`call.pause`)과 상관없다
NOISE = 6.0             # 글 없는 소리가 대답을 미루는 상한. 넘으면 소음이다 — 시끄러운 길에서 대답이 영영 안 나가지 않게
ONSET = 1.5             # 방금 난 소리는 사람이 말을 꺼낸 것일 수 있다. 글이 나오기를 이만큼 기다린 뒤에 「말을 기다린다」로 바꾼다
GIVE = 4.0              # 아무도 이만큼 말이 없으면 「말을 기다린다」
NUDGE = 20.0            # `idea.long` 이 nudge 면 이만큼 조용할 때 한 번 말을 건다
ASKING = 4.0            # 「의견 묻기」로 말을 끝내 달라고 했는데 엔진의 답이 이만큼 안 오면 지금까지의 글로 묻는다
PARK = 10.0             # 끝낸 뒤 이어 할 수 있는 시간
CUT = 0.6               # 끝내기를 누르기 전의 소리 조각이 마저 닿기를 기다렸다가 하던 말을 끝낸다
BYE = 2.0               # 끝내는 말의 소리가 이만큼 안 오면 글만 보낸다
PIECE = 6               # 이어 말해 묶인 줄이 이만큼이면 차례가 안 끝났어도 다시 듣기에 넘긴다. 엔진은 말 여덟의 소리만 쥔다
HEAR = 120.0            # 끝난 뒤 다시 듣기를 기다리는 상한
LATE = 8.0              # 남기기(`keep`)가 이만큼 안 끝나면 화면부터 끝낸다
AFTER = 1.0             # 「찾아볼게요」 뒤에 찾은 것이 닿았으면 이만큼만 조용해도 말한다. 
THINK = 8.0             # 덜 끝난 말 뒤의 침묵은 생각하는 중이다. 사람이 물은 것이라도 이만큼은 안 꺼낸다(회의 녹음에서 4초 넘게 쉬고 말을 이은 것이 10분에 한 번이었고, 혼자 생각할 때는 더 길다)
RETELL = 2              # 찾은 것을 말하라는 물음에 말이 안 나온 것을 이만큼까지 되풀이한다
ROW_TEXT, KEPT_FINDS = 120, 30      # 화면에 가는 발췌의 글자, 남긴 아이디어에 싣는 찾은 것의 수
SAID = "[사람의 말]\n"

SORRY = call_room.SORRY
MORE = "조금만 더 들려주세요."
LOOK = "찾아볼게요."
SHOWN = "찾아본 건 화면에 있어요."
UNSEEN = "그건 못 찾아봤어요."          # 횟수를 다 썼거나 가려서 못 찾은 것은 화면에 안 선다
HALF = "찾아본 건 화면에 있어요. 못 찾아본 것도 있어요."
BYES = {"tidy": "통화를 끝냈어요. 정리할게요.", "keep": "통화를 끝냈어요. 말씀하신 건 남겨 둘게요.", "short": "통화를 끝냈어요. 짧아서 그대로 남길게요."}
ENDS = {"gone": "창을 닫아 통화를 끝냈어요", "hidden": "화면이 2분 가려져 통화를 끝냈어요", "off": "관제소가 꺼져 통화를 끝냈어요"}
REFUSED = "아이디어 통화에는 없는 동작이에요"

_MARK = re.compile(r"\[[^\]\n]*\]")     # 말 뒤에 붙어 온 표시. 지시문이 금지해도 드물게 온다. 소리로 나가면 안 된다


class NoPlace(LookupError):
    """`keep` 이 낸다 — 아이디어를 담는 기능이 꺼졌다. 다시 켜지면 그때 옮긴다."""


def seed_of(seed):
    """화면에 가는 이어 가는 글. 정리 안 한 통화면 사람이 한 말만 보인다 — 줄머리의 「상대:」는 모델이 읽는 이름이다."""
    mine = [ln[3:] for ln in seed["text"].splitlines() if ln.startswith("나: ")] if seed["kind"] == "call" else []
    return {"ref": seed["ref"], "kind": seed["kind"], "line": seed["line"], "head": ("\n".join(mine) or seed["text"])[:200]}


class Hunt:
    """찾기 하나. `f` 는 `call_find` 가 마지막으로 준 것이고 통째로 갈아 끼운다 — 상태 한 장을 짓는 `brain` 갈래가 함께 읽는다."""

    def __init__(self, no, key, q, repo, asked, now):
        self.no, self.key, self.q, self.at = no, key, q, now
        self.asked = self.owe = asked       # 사람이 물어서 찾나, 사람이 아직 그 답을 못 들었나
        self.tries, self.sent = 0, ""       # 말하라고 했는데 말이 안 나온 수, 화면에 보낸 상태
        self.f = {"s": "look", "repo": repo, "rows": [], "text": "", "miss": ""}

    def same(self, key):
        """같은 것을 찾나. 글귀를 여럿 적으니 두 낱말짜리 하나만 같아도 그렇게 본다. 한 낱말은 너무 넓다."""
        mine, other = self.key[0], key[0]
        return self.key[1] == key[1] and (mine == other or any(len(way) > 1 for way in mine & other))

    @property
    def done(self):
        return self.f["s"] == "done"

    def cell(self):
        return {**self.f, "id": self.no, "q": self.q, "asked": self.asked, "owe": self.owe}


class Still:
    """맡기기가 없는 통화의 책상(`call_hold.Desk` 자리). 기다리는 말도 넘길 말도 없고, 차례의 갈래와 다시 들은 글만 방에 돌려준다."""
    pend, going = None, 0

    def __init__(self, _hold_s, room):
        self.room = room

    def put(self, t, s, _sub=""):
        self.room.close_turn(t, s)

    def aside(self, t, s, _rows=()):
        self.room.close_turn(t, s)

    def exact(self, piece, text):
        self.room.rewrite(piece, text)

    def waits(self):
        return False

    def _nothing(self, *_a):
        return None

    talk = missed = tend = end = said = _nothing


class IdeaRoom(call_room.Room):
    """`engine`·`brain`·`store`·`again`·`on_end`·`lanes`·`trace`·`clock` 는 `Room` 과 같다. `brain` 은 `Brain(모델, system=call_idea.system(이름, 말수), tail=call_idea.TAIL, plain=True)`.
    `keep(까닭) -> rid`: 끝난 통화를 아이디어로 남긴다. `store.close` 뒤에 `db` 갈래에서 한 번 부른다. 남길 것이 없으면 빈 글이고, 지면 예외를 내도 된다(받을 곳이 없으면 `NoPlace`).
    `finder`: `call_find.Finder` 나 None(안 찾는다). `seed`: 이어 가는 글 {ref, kind, line, text}(비밀값을 거른 것) 나 None.
    `least`: 사람이 말한 글자가 이보다 적으면 정리하지 않는다(화면과 끝내는 말의 글만 가른다). `settings` 는 `calllog.idea_settings`.

    끝난 뒤에 읽는 것: `ended`(까닭) · `idea`(rid) · `exacts`(다시 들은 글로 바뀐 토막의 수) · `hearing`(다시 듣는 중인가) · `done`(`threading.Event` — 남기기와 다시 들은 글 적기가 모두 끝났다.
    `HEAR` + 30초 안에는 꼭 선다)."""

    DESK, LINES = Still, 5000

    def __init__(self, who, device, *, engine, brain, store, keep, least=50, clock=time.monotonic, settings=None, on_end=None, lanes=None, trace=None, again=None, run=True, finder=None, seed=None, app=False):
        # `Room.__init__` 이 첫마디를 묻고 스레드까지 띄운다. 아래의 칸은 그보다 먼저 서야 한다
        s = settings or {}
        now = clock()
        self.keep, self.least = keep, least
        self.wait, self.nudge, self.wish = num(s.get("idea.wait"), 2.5), s.get("idea.long") == "nudge", s.get("idea.end")
        self.finder, self.seed, self.finds = finder, seed, {}       # 찾기는 번호 → `Hunt`, 찾은 차례대로
        self.sheet = call_idea.Talk(" ".join(str(s.get("call.name") or "").split()), seed=seed)       # 통화 담당의 잠금 안에서만 만진다(`_sheet`)
        self.hush_at = self.noise_at = -math.inf        # 사람 말이 끝난 때, 글 없는 소리가 끝난 때
        self.still_at = now             # 마지막으로 누가 말한 때
        self.give = self.hushed = False         # 말을 기다리는 중인가(`quiet`), 방금 말하지 않기로 했나
        self.spoke = True               # 마지막에 말한 쪽이 우리인가
        self.nudged = self.sorry = False        # 이 침묵에 말을 걸었나, 대답을 못 만들었다고 이미 말했나
        self.asking = None              # 「의견 묻기」를 누른 때. 하던 말의 끝을 기다린다
        self.idling = False             # 곧 끝난다고 화면에 알렸나
        self.park = self.parked_at = self.cut_by = None         # 끝나는 때, 선 때, 하던 말을 끝낼 때
        self.how = ""                   # 화면에 보낸 `park` 의 `how`
        self.left = None                # 화면이 떠난다고 알린 때
        self.ears, self.fed, self.exacts = set(), set(), 0      # 다시 듣는 토막들, 다시 듣기에 넘긴 줄의 번호
        self.ended_at, self.farewell = now, ("", "")
        self.bowed = self.wound = self.hearing = False
        self.idea, self.done = "", threading.Event()
        # 이슈 번호 자리의 0 은 `calllog.IDEA` 다
        super().__init__(0, who, device, engine=engine, brain=brain, store=store, hand=None, watch=None, clock=clock, settings={**s, "call.pause": PAUSE},
                         on_end=on_end, lanes=lanes, trace=trace, again=again, run=run, app=app)
        if finder is not None:
            self.lanes.do("find", self._safe(finder.warm))         # 비밀값 규칙을 싣는 0.15초를 방의 스레드와 첫마디가 안 기다리게 한다

    # ── 이슈 통화에만 있는 것 ──
    def _turn(self, *_a):
        """말풍선의 상태는 안 보낸다. 내 말은 `hear` 로만 간다."""

    def _look(self, _now):
        pass

    def _nag(self, _now):
        pass

    def _poll(self, _now):
        self.poll_at = math.inf

    def _shut(self):
        self.store.shut()

    def _cancels(self, _text):
        return False

    # ── 내려보내기 ──
    def _state(self, s):
        if self.park is None:
            super()._state(s)

    def _rest(self):
        """「생각하는 중」은 대답하기로 정했거나 사람이 바란 뒤에만 — 말할지 고르는 동안 그렇게 보이면 대답을 약속해 놓고 침묵한다."""
        a = self.ans
        self._state("dial" if not self.ready else "speak" if a is not None and a.out else
                    "think" if self.asking is not None or (a is not None and a.kind == "answer" and (a.soon or a.said)) else "quiet" if self.give else "listen")

    def _fresh(self, item):
        item = super()._fresh(item)
        if (until := item.pop("_until", None)) is not None:
            item["left_ms"] = int(max(0.0, until - self.clock()) * 1000)
        return item

    def now(self):
        until = self.park
        return {**super().now(), "idea": True, **({"seed": seed_of(self.seed)} if self.seed else {}), **({} if until is None or self.ended else {"left": math.ceil(max(0.0, until - self.clock()))})}

    def _write(self, line, hand="", talk=True):
        super()._write(line, "", talk)          # 맡길 말이 없다

    def _mark(self, line, **cells):
        line.kept.update(cells)         # 표에 못 적혀도 기억에는 남는다. 남길 때 여기서 채운다(`plugin._Idea._told`)
        super()._mark(line, **cells)

    def _unkept(self, a):
        """정해진 안내와 끝내는 말은 생각이 아니다. 남긴 아이디어에도 통화 담당이 읽는 글에도 안 싣는다."""
        return a.kind == "bye" or (a.kind == "note" and a is not self.greet)

    # ── 차례 ──
    def _settle(self):
        """대답을 기다리는 자리에서 빠진 차례를 닫는다. 길마다 적지 않는다."""
        a = self.ans
        live = () if self.ended else (self.unanswered, self.waiting, a.turn if a is not None else None)
        for t in self.turns:
            if t not in live:
                self.close_turn(t, "quiet")
        self.turns = [t for t in self.turns if t.s == "catch"]

    def close_turn(self, t, way):
        if t.s != "catch":
            return
        t.s, ln = way, t.line
        self.lanes.do("db", self._safe(lambda: self._mark(ln, way=way)))
        self._hear_again(t)

    def show(self, t, screen=True):
        pass

    # ── 다시 듣기 ──
    def _hear_again(self, t, least=1):
        """아직 안 넘긴 줄들의 소리를 청한다. 차례의 가운데서 끊은 토막에도 `way` 를 적는다 — 안 적으면 다음 토막의 글이 이 토막의 글을 덮는다."""
        rows = [ln for ln in t.lines if ln.no not in self.fed]
        if self.again is None or len(rows) < least:
            return
        self.fed.update(ln.no for ln in rows)
        piece = Turn(rows, "piece")
        if t.s == "catch":
            self.lanes.do("db", self._safe(lambda: self._mark(piece.line, way="quiet")))
        self.ears.add(piece)
        if self.listen(piece):
            self.engine.forget([ln.u for ln in rows])       # 청한 뒤에 버린다. 쥔 소리의 수가 줄어 뒷말이 안 밀려난다
        else:
            self.ears.discard(piece)

    def rewrite(self, piece, text):
        """다시 들은 글이 왔다. None 이면 빠른 글 그대로다."""
        if piece not in self.ears or self.wound:
            return
        self.ears.discard(piece)
        if text:
            self.exacts += 1
            self.lanes.do("db", self._safe(lambda: self._mark(piece.line, exact=text)))

    # ── 통화 담당에 묻기 ──
    def _greeting(self):
        return call_idea.greeting(self.name, bool(self.seed))

    @staticmethod
    def _words_of(lines):
        """물음의 글. 두 귀의 글을 함께 싣지 않는다 — 지시문을 그 꼴로는 안 쟀다."""
        return SAID + " ".join(ln.text for ln in lines)

    def _sheet(self, a=None):
        """줄은 지금 베끼고 글은 프로세스에 적는 순간에 짓는다. 여기서 지으면 적기 전에 버린 물음의 줄이 영영 빠진다.
        찾은 것도 적는 순간의 것이다 — 그래야 버린 물음이 삼키지 않고, 막 닿은 것이 이 물음에 실린다."""
        mine = () if not a.q.startswith(SAID) else (a.turn or self.unanswered or Turn([])).lines
        asked = {ln.no for ln in mine}
        lines = [{"who": ln.who, "text": ln.text, "cut": ln.heard} for ln in self.talk if ln.no not in asked]

        def build(fresh):
            got = [(h, h.cell()) for h in list(self.finds.values())]
            if a is not None:
                a.carried = [h for h, c in got if c["owe"] and c["s"] == "done"]
            return self.sheet.sheet(lines, fresh=fresh, finds=[c for _h, c in got])
        return lambda: build

    def _early_ask(self, text):
        return call_idea.asks(text, self.name)

    def _spoke(self, line, typed=False):
        quiet = 0.0 if self.asking is not None else call_turn.LONG if call_turn.unfinished(line.text) else PAUSE
        self.hush_at = self.noise_at = self.clock() - self.late - quiet
        super()._spoke(line, typed)

    def _reply(self, t, pre):
        if self.park is not None:       # 선 동안 끝난 말이다. 이어 하면 그때 묻는다
            self.unanswered, self.un_at = t, self.clock()
            return self._drop_pre()
        asked, self.asking = self.asking is not None, None
        q = self._words_of(t.lines)
        if pre is not None and pre.q == q:
            self.pre, pre.turn, a = None, t, pre
        else:
            self._drop_pre()
            if asked:                   # 말과 지시를 한 글로 물으면 첫 글이 세 배 늦다. 이 말은 상태 한 장의 마지막 줄로 간다
                return self._opine()
            a = self._ask("answer", q, t)
        a.soon, a.stage = asked or call_idea.asks(q[len(SAID):], self.name), "ask" if asked else ""
        self._hear_again(t, PIECE)
        self._release(a)

    def _opine(self):
        """지금까지의 이야기에 대한 의견을 묻는다."""
        self.asking = self.unanswered = None
        if not any(ln.who == "me" for ln in self.talk):
            return self._rest()
        self._stage("ask", call_idea.ASK)

    def _stage(self, stage, q, hummed=False):
        a = self._ask("answer", q)
        a.stage, a.soon, a.hummed = stage, stage != "nudge", hummed
        self._release(a)

    # ── 답이 왔다 ──
    def _on_done(self, a, text, err, mean=None):
        if a.dead:
            return
        text = text if isinstance(text, str) else ""
        rest, find = (text, None) if err else call_idea.take_find(text, self.finder.names if self.finder else ())
        hush, said = call_idea.silent(rest), _MARK.sub(" ", rest)
        # 찾기 줄뿐인 답은 말하지 않기다. 못 만든 답으로 치면 사과한다
        a.done, a.ripe, a.mute = True, self.clock(), not err and (hush or (rest != text and not call_room._HANGUL.search(said)))
        for s in () if err or a.mute else call_brain.split(said):
            self._add(a, s)
        if find and a is not self.greet:
            a.find = (*find, self._wanted(a, rest, hush))
        if not a.said:
            if a is self.greet:
                a.mute = False
                self._add(a, self.hello)
            elif not a.mute:
                a.err = err or "empty"
        if a is self.ans:
            self._decide(a)

    def _wanted(self, a, rest, hush):
        """이 찾기를 사람이 바랐나. 찾아보겠다고 말했으면 그 약속도 빚이다. 덜 끝난 말이라고 본 답의 찾기는 혼자 찾는 것이다."""
        if hush or a.stage in ("find", "nudge"):
            return False
        q = a.q[len(SAID):] if a.q.startswith(SAID) else next((ln.text for ln in reversed(self.talk) if ln.who == "me"), "")
        if call_idea.seeks(q):
            a.soon = True               # 물은 말이다. 「찾아볼게요」를 `idea.wait` 만큼 쥐지 않는다
        return a.soon and (a.mute or call_idea.seeks(q)) or call_idea.promised(rest)

    # ── 찾기 ──
    def _seek(self, a):
        """답에 딸린 찾기를 맡긴다 → 사람에게 빚진 찾기인가. 내보내기로 한 답의 것만 한다 — 말이 끝나기 전에 미리 지은 답은 버려지고 같은 말로 다시 묻는다."""
        got, a.find = getattr(a, "find", None), None
        if got is None or self.finder is None:
            return False
        words, repo, asked = got
        if asked:
            a.carried = []              # 이 대답은 찾아보겠다는 말이다. 실려 온 빚을 갚지 않는다
        key = (frozenset(frozenset(w.split()) for w in words.casefold().split("/")), "".join(repo.casefold().split()))
        old = next((h for h in self.finds.values() if h.same(key) and not (h.done and h.f["miss"])), None)
        if old is not None:             # 같은 것을 두 번 안 찾는다. 사람이 물었으면 그것으로 답한다
            old.asked, old.owe, old.tries = old.asked or asked, old.owe or asked, 0 if asked else old.tries
            return asked
        if not asked and any(h.asked and not h.done for h in self.finds.values()):
            return False                # 기다리는 자리는 하나다. 혼자 찾는 것이 사람이 물은 것을 밀어내지 않게 한다
        try:
            q = self.finder.clean(words)
        except Exception as e:  # noqa: BLE001 — 거르지 못한 글은 안 찾는다
            print(f"call-room: 찾는 낱말을 못 걸렀다 {type(e).__name__}", file=sys.stderr, flush=True)
            q = ""
        no = self.finder.ask(q, repo, asked, lambda f: self._post("find", f)) if q else None
        if no is None and not asked:
            return False
        h = Hunt(-len(self.finds) - 1 if no is None else no, key, q.split(" / ")[0] or "그 말", repo, asked, self.clock())
        self.finds[h.no] = h
        if no is None:                  # 물었는데 못 찾는다. 화면에는 안 서도 그렇다고 말은 한다
            h.f = {**h.f, "s": "done", "miss": "횟수" if q else "가림"}
        else:
            self._show_find(h)
        return asked

    def _on_find(self, f):
        h = self.finds.get(f["id"])
        if h is None or self.ended:
            return
        h.f = {k: f[k] for k in ("s", "repo", "rows", "text", "miss")}
        if h.done:
            self.trace.note("find", secs=round(self.clock() - h.at, 1), asked=h.asked, rows=len(f["rows"]), code=bool(f["repo"]), text=bool(f["text"]), miss=f["miss"])
        self._show_find(h)

    def _show_find(self, h):
        """화면에 보낸다. 줄에는 찾기마다 마지막 것 하나만 둔다. 선 10초에는 안 보내고 이어 할 때 보낸다(`_unpark`)."""
        if self.park is not None or h.no < 0:
            return
        f, h.sent = h.f, h.f["s"]
        cells = {} if f["s"] == "look" else {"rows": [{**{k: r[k] for k in ("kind", "title", "href")}, "text": r["text"][:ROW_TEXT]} for r in f["rows"]], "text": f["text"], "miss": f["miss"]}
        with self._cond:
            items = self._bufs[self.cid].items
            for old in [i for i in items if i["t"] == "find" and i["id"] == h.no]:
                items.remove(old)
            self._emit("find", id=h.no, s=f["s"], q=h.q, **cells)

    def _tell_found(self, now):
        """사람이 물은 것이 다 닿았다. 말하는 사람도, 짓거나 쥔 대답도 없을 때 한 번 말한다."""
        due = [h for h in self.finds.values() if h.owe and h.done]
        if not due or not self.ready or self.ans or self.pre or self.cur or self.unanswered or self.waiting or self.asking is not None or self.paused or not self.linked:
            return
        if self.voice and now - self.quiet < NOISE:         # 더 이어지면 소음이다. 글이 나온 말은 `cur` 가 막는다
            return
        last = max(self.still_at, self.last_ans[0], min(self.noise_at, self.still_at + NOISE))
        if now - last < (AFTER if self.spoke else THINK):
            return
        a = self._ask("answer", call_idea.TELL.format(q=", ".join(f"「{h.q}」" for h in due)))
        a.stage, a.due = "find", due
        self._release(a)

    def _pay(self, a):
        """이 대답에 실린 찾은 것을 사람이 들었다."""
        for h in (*getattr(a, "carried", ()), *getattr(a, "due", ())):
            h.owe = False

    def _unsaid(self, a):
        """찾은 것을 말하라고 했는데 말이 없다 → 그만 시키나. 끝없이 되풀이하지 않는다."""
        due = getattr(a, "due", ())
        for h in due:
            h.tries += 1
            h.owe = h.owe and h.tries < RETELL
        return bool(due) and not any(h.owe for h in due)

    @staticmethod
    def _closing(a):
        """말하기를 그만둘 때의 한마디. 화면에 안 선 찾기(번호가 음수다)를 화면에 있다고 하지 않는다."""
        lost = [h.no < 0 for h in a.due]
        return UNSEEN if all(lost) else HALF if any(lost) else SHOWN

    def found(self):
        """남긴 아이디어에 싣는 찾은 것."""
        rows = {r["href"] or r["title"]: {"title": r["title"], "href": r["href"]} for h in list(self.finds.values()) for r in h.f["rows"]}
        return list(rows.values())[:KEPT_FINDS]

    def _decide(self, a):
        """다 지은 답의 갈래."""
        owed = self._seek(a)
        if a.said:
            if a.kind == "answer":
                self.sorry = False
            self._flush(a)
            return self._rest()
        if a.err:
            return self._fail(a)
        self.sorry = False
        if owed:                        # 물었는데 찾기 줄만 왔다. 아무 말이 없으면 못 들은 줄 안다
            return self._tell(LOOK, a.soon)
        if self._unsaid(a):
            return self._tell(self._closing(a), True)
        if a.stage == "ask":            # 사람이 불렀는데 듣겠다고 했다. 한 번 더 묻는다
            return self._stage("again", call_idea.ASK, a.hummed)
        if a.stage == "again":
            return self._tell(MORE, True)
        self._listen_on(a)

    def _listen_on(self, a):
        """말하지 않기로 했다."""
        self.trace.note("quiet")
        self.ans, self.hushed = None, True
        self._calm(self.clock())
        self._rest()
        self._ask_waiting()

    def _fail(self, a):
        """답을 못 만들었다. 사람이 바란 대답이면 늘 말하고, 아니면 한 번만 — 말이 멎을 때마다 사과하면 생각을 끊는다. 아예 안 말하면 듣고 있는 줄 안다."""
        if a.turn is not None:
            self.close_turn(a.turn, "noans")
        self._forget(a)
        if self._unsaid(a):
            return self._tell(self._closing(a), True)
        told, self.sorry = self.sorry, True
        if a.soon or not (told or a.stage):
            return self._tell(SORRY, a.soon)
        self._listen_on(a)

    def _tell(self, text, soon):
        b = Ans("note")
        b.done, b.ripe, b.soon = True, self.clock(), soon
        self._add(b, text)
        self._release(b)

    # ── 소리 내기 ──
    def _release(self, a):
        self.ans, a.since, a.late = a, self.clock(), self.late
        a.released = a.soon or a.kind != "answer"       # 쥔 대답은 첫 문장의 소리만 미리 만든다. 버릴 수도 있고, 사람이 이어 말하면 듣기와 CPU 를 다툰다
        if a.released:
            self._voice_rest(a)
        self._decide(a) if a.done else self._rest()

    def _voice_rest(self, a):
        for i, s in enumerate(a.said):
            if s.asked is None:
                self._voice(a, i)

    def _due(self, a, now):
        """이 대답을 지금 내도 되나. 글 없는 소리가 나면 그것이 멎은 때부터 다시 기다리되 `NOISE` 까지만이다."""
        if a.soon or a is self.greet or a.kind == "bye":
            return True
        if a.stage == "find":           # 이미 조용한 것을 보고 물었다. 그사이 난 소리가 말이 될지만 본다
            return not self.voice or now >= a.ripe + NOISE
        last = max(self.hush_at + self.wait, a.ripe) + NOISE
        return now >= (last if self.voice else min(last, max(self.hush_at, self.noise_at) + self.wait))

    def _flush(self, a):
        if a is not self.ans or not a.said or (not a.out and not self._due(a, self.clock())):
            return
        if not a.released:
            a.released = True
            self._voice_rest(a)
        super()._flush(a)

    def _hums(self, a):
        """생각하는 사람에게 「음,」은 끼어드는 소리다. 바란 대답이 늦을 때만 낸다."""
        return a.soon and a.kind == "answer"

    def _slows(self, a):
        return self._hums(a)

    def _tick_ans(self, a, now):
        if a.kind == "answer" and not a.done and now - a.since > call_room.NOANS:
            return self._fail(a)
        if a.kind == "bye" and not a.out and now - a.since > BYE and a.said[0].snd is None:
            a.said[0].snd = b""
        if a.done and not a.out:
            self._flush(a)
        super()._tick_ans(a, now)

    def _stop(self, a, now):
        self.still_at, self.give, self.hushed = now, False, False
        super()._stop(a, now)
        self.spoke = self.spoke or bool(a.out)
        if a.out and a.line.heard >= len(a.said[0].text):       # 첫 문장도 못 들었으면 아직 못 들은 것이다
            self._pay(a)
        self.news.clear()               # 못 들려준 안내를 나중에 다시 꺼내지 않는다

    def _finish(self, a, now):
        if a.kind != "note" or a is self.greet:
            self.still_at, self.give, self.hushed = now, False, False
        self._pay(a)
        self.spoke = True
        super()._finish(a, now)

    # ── 엔진의 사건 ──
    def _on_engine(self, head, data):
        if self.park is None or self.ended:
            return super()._on_engine(head, data)
        t, a = head.get("t"), self.ans
        if t in ("early", "none", "miss"):
            return
        if t == "gone":
            self.lost = 0               # 선 통화는 엔진을 안 쓴다. 다시 띄워만 두고, 엔진 탓에 끝난 통화로 세지 않는다(그러면 정리를 안 한다)
        if t not in ("part", "end"):
            return super()._on_engine(head, data)
        self.ans = None                 # 누르기 전에 한 말이 이제 왔다. 끝내는 말을 끊지 않는다
        try:
            super()._on_engine(head, data)
        finally:
            self.ans = a
        if self._how() != self.how:
            self._say_park()

    def _eng_voice(self, head, data, now):
        super()._eng_voice(head, data, now)
        if not self.voice:
            self.noise_at = now - PAUSE

    def _words(self, text, now):
        mine = super()._words(text, now)
        if mine:
            self.spoke = False
            self.still_at, self.give, self.hushed, self.nudged = now, False, False, False
            self.news.clear()           # 사람이 말하니 못 들려준 안내는 지난 말이다
            self._rest()
        return mine

    def _cut(self, now):
        seq, at = self.cut_at
        waits = self.next <= seq and now - at < call_room.GAP + 0.5
        if waits or self.voice or self.cur is not None:
            return super()._cut(now)
        self.cut_at = None              # 끝낼 말이 없다
        self._opine()

    def _eng_none(self, head, data, now):
        self.trace.note("none", quiet=bool(head.get("quiet")), asked=self.cutting)
        if self.cutting and self.asking is not None:
            self._ask_now(now)

    def _ask_now(self, now):
        """하던 말의 끝이 안 온다. 나온 글까지로 묻는다."""
        self.cut_at, self.cutting = None, False
        self._lose_words(now)
        self._opine()

    # ── 누름 ──
    def _act(self, name, fields, now):
        if name in ("drop", "give", "edit", "shut", "write", "send"):
            return {"ok": False, "why": REFUSED}
        if self.ended or name not in ("ask", "end", "back", "leaving", "stop"):
            return super()._act(name, fields, now)
        if name == "leaving":
            self.left = now
        elif name == "end":
            self._end_by(fields.get("why"), now)
        elif name == "back":
            if self.park is not None:
                self._unpark(now)
        elif self.park is not None:
            return {"ok": False, "why": ""}
        elif name == "ask":
            self._ask_by(fields.get("seq"), now)
        else:
            self.asking = self.cut_at = None
            if name == "stop" and self.ans is not None:
                self._pay(self.ans)     # 그만 들으려고 눌렀다. 빚으로 두면 1초 뒤에 같은 것을 또 말한다. 말로 끼어든 것은 아직 답을 바란다(`_stop`)
            super()._act(name, fields, now)
            self._rest()
        return None

    def _ask_by(self, seq, now):
        """「의견 묻기」. 말할지 아직 고르는 답이나 쥐고 있는 답이 있으면 그것을 바로 듣는다 — 같은 말을 두 번 묻지 않는다."""
        self.last_talk, self.warned = now, None
        a, seq = self.ans, seq if type(seq) is int else 0
        if a is not None:
            if a.kind == "answer" and not a.out and not a.soon:
                a.soon, a.stage = True, "ask"
                self._flush(a)
                self._rest()
        elif self.asking is None:
            if self.voice or self.cur is not None or self.next <= seq:
                self.asking, self.cut_at = now, (seq, now)
                self._rest()
            else:
                self._opine()

    # ── 끝낸 뒤 10초 ──
    def _mine(self):
        """사람이 말한 글자 수. 아직 안 끝난 말도 센다."""
        cur = self.cur.line if self.cur is not None else None
        return sum(len(" ".join(ln.text.split())) for ln in (*self.talk, *([cur] if cur else ())) if ln.who == "me")

    def _how(self):
        return "short" if self._mine() < self.least else "keep" if self.wish == "keep" else "tidy"

    def _say_park(self):
        self.how = self._how()
        self._emit("park", left_ms=0, how=self.how, _until=self.park)

    def _end_by(self, why, now):
        if self.park is not None:
            if why in ("hidden", "net"):
                self._end("user")
        elif why in ("hidden", "net"):
            self._end(why)
        elif not self._mine():
            self._end("user")
        else:
            self._park(now)

    def _park(self, now):
        self.park, self.parked_at = now + PARK, now
        self.cut_by = now + CUT if self.voice or self.cur is not None else None
        self.asking = self.cut_at = self.warned = None
        self._warn(now)
        if self.ans is not None:
            self._stop(self.ans, now)
        self._drop_pre()
        self.news.clear()
        self.unanswered, self.waiting = self._join(self.unanswered, self.waiting), None
        self._say_park()
        b = Ans("bye")
        b.done = True
        self._add(b, BYES[self.how])
        self._release(b)

    def _unpark(self, now):
        gone = now - self.parked_at
        if self.ans is not None:
            self._stop(self.ans, now)
        self.park = self.cut_by = None
        self.last_talk, self.ready_by = self.last_talk + gone, self.ready_by + gone
        self.still_at = self.quiet = self.hush_at = self.noise_at = now
        self._emit("unpark")
        for h in self.finds.values():
            if h.sent != h.f["s"]:
                self._show_find(h)
        with self._cond:
            self.s = ""                 # 같은 상태라도 다시 보낸다
        self._rest()
        if self.unanswered is not None and self.cur is None:
            t, self.unanswered = self.unanswered, None
            self._question(t)

    def _on_leave(self, why, text, box):
        if self.park is not None:       # 이미 끝낸 통화다
            why, text = "user", ""
        super()._on_leave(why, text, box)

    def _on_link(self, cid, d):
        super()._on_link(cid, d)
        if cid == self.cid and d > 0:
            self.left = None
            with self._cond:            # 긴 통화에서는 앞의 찾은 것이 줄에서 밀려났을 수 있다
                there = {i["id"] for i in self._bufs[cid].items if i["t"] == "find"}
            for h in self.finds.values():
                if h.sent and h.no not in there:
                    self._show_find(h)

    # ── 때가 된 일 ──
    def _tick(self, now):
        if self.ended:
            self._wind(now)
            return super()._tick(now)
        if self.park is not None:
            return self._tick_park(now)
        if self.unanswered is not None and self.ready and not (self.cur or self.voice or self.ans or self.pre) and now - self.un_at > self.wait:
            t, self.unanswered = self.unanswered, None          # 듣기가 틀어져 끝을 잃은 말이다. 나온 글로 묻는다
            self._question(t)
        super()._tick(now)
        if self.ended:
            return None
        if self.left is not None and now - self.left > self.net:
            return self._end("net")
        if self.asking is not None and now - self.asking > ASKING:
            self._ask_now(now)
        if self._calm(now):
            self._rest()
        self._tell_found(now)
        if self.nudge and self.give and not self.nudged and self.ans is None and not self.muted and not self.paused and self.linked and now - self.still_at >= NUDGE:
            self.nudged = True
            self._stage("nudge", call_idea.NUDGE)
        self._warn(now)
        return None

    def _tick_park(self, now):
        self._feed(now)
        if self.cut_by is not None and now >= self.cut_by:
            self.cut_by = None
            if self.voice or self.cur is not None:
                self.engine.cut(1.0)
        if self.ans is not None:
            self._tick_ans(self.ans, now)
        if now >= self.park:
            self._end("user")

    def _calm(self, now):
        """말을 기다리는 때가 됐나 → 방금 바뀌었나."""
        if self.give or not self.ready or self.ans or self.asking is not None or self.unanswered or self.waiting or (self.cur is not None and self.cur.line is not None):
            return False
        if (self.voice and now - self.quiet < ONSET) or not (self.hushed or now - self.still_at >= GIVE):
            return False
        self.give = True
        return True

    def _warn(self, now):
        """말이 없어 곧 끝난다는 것을 화면에 알리고, 사람이 말하면 거둔다."""
        on = self.warned is not None
        if on != self.idling:
            self.idling = on
            self._emit("idle", left_ms=0, **({"_until": self.warned + call_room.WARN} if on else {}))

    # ── 끝 ──
    def _end(self, why, text="", at_once=False):
        if self.ended:
            return
        why = "gone" if why == "net" and self.left is not None else why
        super()._end(why, text or ENDS.get(why, ""), at_once)
        if self.finder is not None:
            self.lanes.do("brain", self._safe(self.finder.close))
        self.park, self.hearing = None, bool(self.ears)         # `at_once` 면 청한 소리를 안 기다린다. 여기서 다시 센다
        self.lanes.do("db", self._save)

    def _bow(self, why, text):
        """받는 것은 지금 그치고, `end` 줄은 남긴 아이디어의 번호를 알고 보낸다(`_save`)."""
        self.ended_at, self.farewell, self.hearing = self.clock(), (why, text), bool(self.ears)
        with self._cond:
            self.ended, self.s = why, "off"

    def _save(self):
        """`db` 갈래에서, 기록을 닫은 바로 뒤에."""
        fate = ""
        try:
            self.idea = self.keep(self.ended) or ""
            fate = "item" if self.idea else "none"
        except Exception as e:  # noqa: BLE001 — 화면은 끝나야 한다
            print(f"call-room: 아이디어로 못 남겼다 {type(e).__name__}", file=sys.stderr, flush=True)
            fate = self._fate("off" if isinstance(e, NoPlace) else "held")
        self._say_end(fate)

    def _fate(self, kept):
        """아이디어로 못 남긴 말이 어떻게 됐나. 표에 못 적은 말이 있으면 남았다고 하지 않는다."""
        mine = [ln for ln in self.talk if ln.who == "me" and ln.text.strip()]
        return "none" if not mine else kept if all(ln.row for ln in mine) else "lost"

    def _say_end(self, fate):
        """한 번만. 방의 스레드(늦을 때)와 `db` 갈래가 함께 부를 수 있다."""
        why, text = self.farewell
        with self._cond:
            if self.bowed:
                return
            self.bowed, buf = True, self._bufs[self.cid]
            buf.put({"t": "end", "why": why, "text": text, "idea": self.idea, "kept": fate})
            buf.shut = True
            self._cond.notify_all()

    def _busy(self):
        return not self.done.is_set()

    def _wind(self, now):
        """끝난 방의 마무리. 다시 듣던 것이 다 오면, 그것을 적은 뒤에 `done` 을 세운다."""
        gone = now - self.ended_at
        if gone > LATE and not self.bowed:
            self._say_end(self._fate("held"))
        if not self.wound and ((self.closing is None and not self.ears) or gone > HEAR):
            self.wound = True
            self.lanes.do("db", self._all_done)
        elif gone > HEAR + 30:          # `db` 갈래가 서 있다. 기다리는 쪽을 놓아 준다
            self._all_done()

    def _all_done(self):
        self.hearing = False
        self.done.set()

