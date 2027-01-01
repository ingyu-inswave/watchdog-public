"""맡기기의 상태 기계(이슈 #20871) — 내 말 한 차례(`Turn`)가 세션에 가기까지. 규칙의 정본은 시안 `understood/decisions.md` 의 「다음 줄의 상태 표」와
「처리 규칙」이다. 스레드도 엔진도 모르고, 때는 받아 쓴다. 바깥 일은 방(`call_room.Room`)의 손을 부른다.

지키는 것 넷
- 기다리는 말(`pend`)은 언제나 하나다. 새로 맡긴 말은 앞말을 이어받고(`swap`), 늦게 온 고침(`later`)은 자리가 빌 때 선다.
- 저절로 가는 길은 `tend` 의 세기 하나다. 세는 것은 뜻을 보이고 소리로 다 들려준 뒤(`tell` 이 비었을 때)에만 시작한다.
- 뜻이 없거나 의심스러우면 `held` 다. 사람이 누르거나 다시 말해야 간다.
- 거두거나 이어진 말에는 뒤늦게 온 글도 판정도 안 닿는다.

방의 손: `show(t, screen=True)` 화면과 기록에 적는다 · `listen(t)` 다시 듣기를 시작한다(→ `exact`, 못 하면 곧바로 거짓) · `judge(t)` 뜻이 달라졌나 묻는다(→ `judged`) ·
`ask_mean(t)` 정확한 글로 뜻을 묻는다(→ `meant`) · `tell(t)` 말한다(다 들려주면 → `said`) · `hush(t)` 그 말을 되짚던 소리를 멈춘다 ·
`notice()` 「아직 시작 안 했어요」 · `redo(t)` 고친 뜻의 새 말풍선을 짓는다 · `hand_turn(t, 글, 줄들, 대신할 글)`(→ `sent`)."""
import re

WAIT = 3.0              # 다 셌는데 다시 들은 글이나 판정이 안 왔다 — 이만큼 더 기다리고 화면의 뜻으로 간다
WAIT_OVER = 20.0        # 통화가 끝난 뒤에는 이만큼. 기다리는 사람이 없다
REDO = 60.0             # 맡긴 뒤 이 안에 뜻이 달라졌으면 앞 글을 대신한다
EDIT = 120.0            # 고치는 판에 손을 안 댄 채 이만큼이면 안 맡긴 채로 둔다
DEFER = 15.0            # 글이 한 자도 없는 소리가 세기를 미루는 상한. 넘으면 소음이다

FIXED = ("다시 들으니 이 말씀이네요.", "이렇게 할게요.")
REDONE = ("아까 말씀을 다시 들으니 달라요.", "이렇게 바꿔서 할게요.")
SAID = ("아까 하신 말씀은 이거예요.", "이렇게 할게요.")

# 말풍선의 자리 → 기록의 `hand`
HAND = {"hear": "undecided", "catch": "undecided", "answer": "", "card": "", "unclear": "", "noans": "", "cancel": "", "hold": "hold", "talkover": "hold",
        "fixing": "hold", "going": "hold", "held": "held", "sent": "sent", "swapsent": "sent", "fail": "failed", "drop": "dropped", "keep": "dropped",
        "swap": "dropped", "over": "dropped"}
GONE = ("drop", "keep", "swap", "over", "swapsent")     # 이 말은 이제 어디에도 안 간다


def flat(text):
    """견줄 때의 글 — 공백과 문장부호를 뺀다."""
    return re.sub(r"[\W_]+", "", text or "")


class Turn:
    """내 말 한 차례 = 말풍선 하나. `lines` 는 방의 줄(`no`·`text`·`u`)이고 화면의 번호는 마지막 줄이다.
    `s` 는 상태 표의 이름에 `going`(넘기는 중)을 더한 것이다. `ask` 와 `redo` 는 `face` 가 가른다."""

    def __init__(self, lines, s="hear", typed=False):
        self.lines, self.s, self.typed = list(lines), s, typed
        self.base = []              # 이어받은 앞말의 줄들. 화면에는 제 말풍선이 따로 있고, 다시 듣기와 넘기기에는 함께 든다
        self.backs = []             # 되짚은 통화의 줄. 이 말이 갈 때까지 다른 글에 못 실린다
        self.mean, self.exact = [], ""
        self.sub = self.why = self.mid = ""
        self.of = None              # 대신하려는 앞말, 또는 이 말을 이어받은 뒷말
        self.due = None             # 세는 끝. 안 셀 때는 None
        self.late = False           # 다 세고 다시 들은 글을 기다린다
        self.tell = ""              # 세기 전에 들려줄 것: again(되짚던 말이 끊겼다) · fix · redo
        self.ear = ""               # 다시 듣기: wait → judge → done
        self.verdict = None         # 넘기는 중에 온 판정. 넘긴 뒤에 본다
        self.fixed = self.lost = self.done = False      # 뜻을 고쳤다 · 고치는 중에 「모름」이 왔다 · 세션이 끝냈다
        self.noise = None           # 글 없는 소리에 처음 멈춘 때
        self.edited = self.at = 0.0         # 마지막으로 친 때 · 맡긴 때
        self.job = False            # 세션이 바로 받은 일이다(예약은 아니다)
        self.open = False           # 맡긴 말의 고치는 판이 열려 있다. 그동안 그 말을 대신하는 글은 안 간다

    @property
    def line(self):
        return self.lines[-1]

    def all(self):
        return [*self.base, *self.lines]

    def words(self):
        return [r["t"] for r in self.mean if r["t"]]

    def heard(self):
        return self.exact or " ".join(ln.text for ln in self.lines)

    def face(self):
        """화면과 기록에 적는 이름."""
        if self.s not in ("hold", "going"):
            return self.s
        rows = [r for r in self.mean if r["t"]]
        return "redo" if self.of else "ask" if rows and all(r["k"] == "card" for r in rows) else "hold"

    def due_ms(self, now):
        return None if self.s != "hold" or self.due is None else -1 if self.late else int(max(0.0, self.due - now) * 1000)

    def speech(self):
        """세기 전에 들려줄 문장들. 틀은 여기 있고 바뀐 줄만 끼운다."""
        head, tail = {"fix": FIXED, "redo": REDONE}.get(self.tell, SAID)
        rows = [r for r in self.mean if "was" in r] if self.tell != "again" else []
        out = [f"{r['t']}." if r["t"] else f"{r['was']}. 이건 뺄게요." for r in rows or [r for r in self.mean if r["t"]]]
        return (head, *out, tail)


class Desk:
    def __init__(self, hold_s, room):
        self.hold_s, self.room = hold_s, room
        self.pend, self.later, self.going, self.ended = None, [], 0, False

    def put(self, t, s, sub=""):
        t.s, t.sub, t.due, t.late = s, sub, None, False
        if s not in ("hold", "talkover", "fixing", "held", "catch"):
            t.backs = []
        self.room.show(t)

    def waits(self):
        """저절로 갈 말이나 고치는 말이 있나. 사람을 기다리는 말(`held`)은 통화를 붙들지 않는다."""
        return self.going > 0 or (self.pend is not None and self.pend.s != "held")

    # ── 말 한 차례의 갈래가 정해졌다(처리 규칙 2) ──
    def take(self, t, rows, told, talking):
        """맡기는 말이고 뜻이 섰다. `told` 는 되짚는 말을 다 들려줬나, `talking` 은 사람이 벌써 또 말하나."""
        p, self.pend = self.pend, t
        if p is not None:
            t.base, t.backs, t.of = [*p.all(), *t.base], [*p.backs, *t.backs], p.of
            p.of = t
            self.put(p, "swap")
        t.mean, t.tell = rows, "" if told else "again"
        self.put(t, "talkover" if talking else "hold")
        self._listen(t)

    def miss(self, t):
        """맡기는 말인데 뜻을 못 적었다."""
        if self.pend is not None:
            self.missed()
            return self.put(t, "unclear", "mean")
        self.pend = t
        self.put(t, "held", "mean")
        self._listen(t)

    def aside(self, t, s, rows=()):
        """맡기는 말이 아니다: `answer`·`card`·`unclear`·`noans`."""
        t.mean = list(rows)
        self.put(t, s)
        if s in ("unclear", "noans"):
            self.missed()
        elif self.pend is not None and self.pend.s == "talkover":
            self.put(self.pend, "talkover", "reply")

    def missed(self):
        """방금 한 말을 놓쳤다. 고치려던 말일 수 있어 앞의 뜻을 저절로 보내지 않는다."""
        if self.pend is not None and self.pend.s in ("hold", "talkover"):
            self.put(self.pend, "held", "missed")

    def talk(self):
        """사람 말이 나오기 시작했다."""
        p = self.pend
        if p is not None and (p.s == "hold" or (p.s == "talkover" and p.sub)):
            p.noise = None
            self.put(p, "talkover")

    def said(self, t, what):
        """되짚는 말을 다 들려줬다. 그사이 할 말이 바뀌었으면 그것은 남는다."""
        if t.tell == what:
            t.tell = ""

    # ── 때 ──
    def tend(self, now, free, voice):
        """`free` 는 통화도 사람도 할 말이 없나, `voice` 는 글 없는 소리가 나나."""
        p = self.pend
        if p is None:
            return self._stand(now) if free and not voice else None
        if p.s == "fixing":
            if now - p.edited > EDIT:
                self._over(p) if self.ended else self.put(p, "held", "idle")
            return None
        if p.s == "held" or not (free or p.due is not None):
            return None
        if voice:
            p.noise = now if p.noise is None else p.noise
            if now - p.noise < DEFER:
                return self.put(p, "talkover") if p.due is not None else None
        if p.due is None:
            if not p.tell:
                return self._count(p, now)
            if p.s != "hold":
                self.put(p, "hold", "fixed" if p.fixed else "")
            return self.room.tell(p)
        if now < p.due:
            return None
        if p.ear in ("wait", "judge") and now < p.due + (WAIT_OVER if self.ended else WAIT):
            if not p.late:
                p.late = True
                self.room.show(p)
            return None
        return self._send(p)

    def _count(self, t, now):
        t.s, t.sub, t.due, t.late = "hold", "fixed" if t.fixed else "", now + self.hold_s, False
        self.room.show(t)

    def _stand(self, now):
        """맡긴 뒤에 달라진 뜻을 세운다. 사람이 그 말을 고치는 중이면 닫을 때까지 둔다."""
        for item in list(self.later):
            old, rows = item
            if old.open and now - old.edited <= EDIT:
                continue
            self.later.remove(item)
            if old.s != "sent" or old.done:
                continue
            t = self.pend = self.room.redo(old)
            t.of, t.mean, t.exact, t.fixed, t.ear, t.tell = old, rows, old.exact, True, "done", "redo"
            return self.put(t, "hold")
        return None

    # ── 넘기기 ──
    def _send(self, t, shown=True):
        if t is self.pend:
            self.pend = None
        t.s, t.sub, t.due, t.late, t.backs = "going", "", None, False, []
        self.going += 1
        if not shown:                   # 손으로 맡겼다. 세던 글이 화면에 남지 않게 한 번 적는다
            self.room.show(t)
        # 못 간 말을 다시 보낼 때는 그 글이 무엇을 대신하던 것인지 `callhand` 가 안다
        self.room.hand_turn(t, "\n".join(t.words()) or t.heard(), t.all(), t.of.mid if t.of and not t.mid else "")

    def sent(self, t, mid, why, ok, now):
        self.going -= 1
        old, t.of = t.of, t.of if not ok else None
        t.mid, t.why, t.at = mid or t.mid, why, now
        self.put(t, "sent" if ok else "fail", "raw" if ok and not t.words() else "")
        if ok and old is not None:
            old.of = t
            self.put(old, "swapsent")
        if t.verdict is not None:
            self.judged(t, *t.verdict, now)

    # ── 다시 듣기 ──
    def _listen(self, t):
        if not t.ear:
            t.ear = "wait" if not t.typed and self.room.listen(t) else "done"

    def exact(self, t, text):
        """정확한 글이 왔다. None 이면 못 들었다."""
        if t.ear != "wait":
            return
        t.ear = "done"
        if not text or t.typed or t.s in GONE:
            return
        t.exact = text
        self.room.show(t, screen=t.s not in ("going", "sent"))      # 간 말풍선은 안 고친다. 기록에만 적는다
        if not t.words():
            if t.s == "held":
                self.room.ask_mean(t)
        elif flat(text) != flat(" ".join(ln.text for ln in t.all())):
            t.ear = "judge"
            self.room.judge(t)

    def judged(self, t, kind, rows, now):
        """뜻이 달라졌나의 답: `same` · `diff` · `lost` · `none`."""
        if t.ear != "judge":
            return
        if t.s == "going":
            t.verdict = kind, rows
            return
        t.ear, t.verdict = "done", None
        if t.typed or t.s in GONE or kind not in ("diff", "lost"):
            return
        if kind == "lost":
            if t is self.pend:
                self._doubt(t)
        elif t.s == "sent":
            if not self.ended and not t.done and now - t.at <= REDO:
                self.later.append((t, rows))
        else:
            t.mean, t.fixed = rows, True
            if t.s in ("hold", "talkover") and not self.ended:
                t.tell = "fix"
                self.room.hush(t)
                self.put(t, t.s, "fixed" if t.s == "hold" else t.sub)
            else:                       # 고치는 중, 멈춰 둔 말, 못 간 말은 글만 바뀐다. 끝난 통화에는 들을 사람이 없어 새로 세지 않는다
                self.room.show(t)

    def _doubt(self, t):
        """정확한 글로는 뜻을 모르겠다."""
        if self.ended:
            return self._over(t)
        if t.s == "fixing":
            t.lost = True
            return None
        quiet = t.s != "hold"
        self.room.hush(t)
        self.put(t, "held", "lost")
        return None if quiet else self.room.notice()

    def meant(self, t, rows, talking):
        """멈춰 둔 말의 뜻이 정확한 글로 섰다."""
        if t is self.pend and t.s == "held" and not t.words() and rows:
            t.mean, t.tell = rows, "fix"
            self.put(t, "talkover" if talking else "hold")

    # ── 누름 ──
    def drop(self, t):
        if t is self.pend:
            self.pend = None
        self.put(t, "keep" if t.of else "drop")

    def halted(self, t):
        """맡긴 글을 사람이 화면에서 멈췄거나 거뒀다. 뒤늦게 달라진 뜻으로 같은 일을 다시 시키지 않는다."""
        self._leave(t, "drop")

    def replaced(self, t, new):
        """맡긴 말을 사람이 고쳐 적었다. 기계가 고친 뜻이 그 뒤를 따라가 덮지 않게 한다."""
        self._leave(t, "swap", new)

    def _leave(self, t, s, new=None):
        """맡긴 말 `t` 를 대신하려던 것을 그만둔다. 새 부탁까지 이어받은 말이면 거두지 않고 사람을 기다린다 — 거두면 새 부탁이 말없이 사라진다."""
        t.done, p = True, self.pend
        if p is None or p.of is not t:
            return
        self.room.hush(p)
        if p.base:
            p.of, p.tell = None, ""
            return self.put(p, "held")
        self.pend, p.of = None, new or t
        self.put(p, s)

    def give(self, t):
        """이대로 맡긴다, 다시 보낸다 → 받았나."""
        if t is not self.pend and t.s != "fail":
            return False
        self.room.hush(t)
        self._send(t, shown=False)
        return True

    def write(self, t, rows):
        """사람이 뜻을 고쳐 적었다. 갈래를 다시 안 가르고 바로 맡긴다."""
        t.mean, t.typed, t.fixed, t.ear = rows, True, False, "done"
        self.room.hush(t)
        self._send(t, shown=False)

    def edit(self, t, now):
        """고치는 판을 열었거나 친다. 기다리는 말과, 고치는 말을 대신하려던 말만 멈춘다."""
        if t.s == "sent":
            t.open, t.edited = True, now
            t = self.pend if self.pend is not None and self.pend.of is t else t
        if t is self.pend and t.s in ("hold", "talkover", "fixing"):
            t.edited = now
            if t.s != "fixing":
                self.room.hush(t)
                self.put(t, "fixing")

    def shut(self, t, now, busy):
        """판을 닫았다. `busy` 는 사람이 말하는 중(`words`)이거나 통화가 답하는 중(`reply`)인가."""
        old, t.open = t, False
        if t.s == "sent" and self.pend is not None and self.pend.of is t:
            t = self.pend               # 앞말의 판이라 고친 뜻은 아직 못 읽었다. 말하던 것이 남았으면 말하고 센다
        if t is not self.pend or t.s != "fixing":
            return
        if t is old or self.ended:
            t.tell = ""                 # 판에서 읽었다
        if t.lost:
            t.s, t.lost = "talkover", False
            self._doubt(t)
        elif (busy or t.tell) and not self.ended:
            self.put(t, "talkover", "reply" if busy == "reply" else "")
        else:
            self._count(t, now)

    # ── 끝 ──
    def end(self, now):
        """통화가 끝났다. 세던 말은 마저 세고, 되짚던 말은 지금부터 세고, 사람을 기다리던 말은 안 간다(처리 규칙 9)."""
        self.ended, self.later = True, []
        p = self.pend
        if p is None or p.s == "fixing":
            return
        if p.s == "held":
            self._over(p)
        elif p.due is None:
            p.tell = ""
            self._count(p, now)

    def _over(self, t):
        self.pend = None if t is self.pend else self.pend
        self.put(t, "over")
