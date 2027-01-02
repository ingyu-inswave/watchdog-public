"""실시간 음성 통화 팀 선택 플러그인(이슈 #20871, 설계 specs/2026-12-31-voice-call-20871-design.md) — 이슈 하나에 전화를 걸어 말로 묻고 맡긴다.

- 주소와 응답 코드는 핵심 `calldoor` 가, 여기는 제공자 자리 `call` 을 맡는다. 통화는 관제소에 하나다. 차례는 `call_room`, 소리는 `call_link` 뒤의 엔진,
  대답은 `call_brain`, 맡기는 말 다시 듣기는 `call_link.Again` 과 `call_mean.Judge` 다. 이 파일은 그것들에 기록(`calllog`), 넘기기(`callhand`), 이슈 살피기(`_Watch`), 관제소 전체의 묶음(`call_world`)과 읽기 도구(`call_look`)를 이어 준다.
- 엔진은 `<관제소>/plugins/call/bin/call-install` 이 깐다. 안 깔았으면 켜져 있어도 화면에 단추가 없다(`available`).
- 아이디어 통화(이슈 #20896)는 이슈 없이 건다. 방은 `call_idearoom`, 통화 담당의 말은 `call_idea` 이고 이슈 살피기, 넘기기, 읽기 도구가 없다. 끝나면 `_Idea` 가
  제공자 `idea_call`(meetings)에 넘겨 아이디어 항목으로 옮기고 표의 줄을 지운다. 못 옮긴 것은 줄이 남아 있어 다시 켜진 콘솔이 옮긴다(`_carry`).
  통화하는 동안의 찾기는 `call_find`(설정 `idea.find`), 남긴 글에 이어 거는 것은 `idea_call.seed` 가 푼다(`_seed`).
- **결정에는 답하지 않는다** — 결정, 물음, 권한 카드는 올라온 것만 말하고 답은 화면에서 받는다(그물 `tests/test_call_plugin.py`).
- **등록은 부작용이 없다.** 콘솔이 꺼지며 열린 채 남은 통화 기록은 콘솔에서 처음 불릴 때 한 번 닫는다 — 플러그인은 `coord.IN_CONSOLE` 이 켜지기 전에
  실리고, 화면을 미리 짓는 프로세스도 이 파일을 싣는다. 거기서 닫으면 산 통화가 닫힌다."""
import base64
import json
import sys
import threading
import time
from datetime import datetime

import call_again
import call_brain
import call_brief
import call_engine
import call_find
import call_idea
import call_idearoom
import call_link
import call_look
import call_mean
import call_room
import call_trace
import call_wait
import call_world
import callhand
import calllog
import coord
import permask
import plugin_registry
import sessguard
import tracker

KEEP = 60.0             # 끝난 통화를 이만큼 쥔다. 뒤늦은 조각에 「모르는 통화」라고 답하면 화면이 끝난 까닭 대신 「끊김」을 보인다
WHY_OFF = "통화 엔진이 아직 안 깔렸어요"
WHY_CLOSED = "닫힌 이슈에는 걸 수 없어요"
WHY_BUSY = "다른 통화가 이어지고 있어요"
WHY_LEFT = "다른 이슈로 통화를 옮겼어요"
WHY_NEW = "새로 건 통화로 옮겼어요"
WHY_NOIDEA = "아이디어를 담는 기능이 꺼져 있어요"
WHY_NOSEED = "남긴 글에 이어 거는 기능이 없어요"
WHY_UNREAD = "이어 갈 글을 못 읽었어요"
WHY_NOWORDS = "통화 소리를 못 만들었어요"
# 앱이 쥔 통화가 미리 받아 두는 마디 — 망이 끊기거나 화면이 꺼진 동안은 관제소에 못 청한다
WORDS = {"cut": "잠깐 끊겼어요. 기다려 주세요.", "back": "다시 이어졌어요.", "card": call_wait.TAP}
TIDIES = ("user", "idle", "long", "moved")      # 저절로 정리하는 끝(`moved` 는 「끝내고 새로 걸기」를 누른 것이다). 나머지는 사람이 모르는 새 끝난 것이라 남기기만 한다
VACATE = 3.0            # 끝난 통화는 청한 소리를 `call_room.LAST` 까지 기다리느라 자리를 쥔다. 새로 거는 쪽이 그것을 이만큼 기다린다
DUMB = 30.0             # 통화 중에 낼 말을 못 만든 엔진은 이만큼 다시 안 두드린다
FINISH = 200.0          # 방은 끝나고 늦어도 150초 안에 `done` 을 세운다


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
    """방의 `store` — 통화 하나의 기록. 잠겨서 진 쓰기는 한 번 더 한다. 여는 것이 끝내 졌으면 다음 줄을 적을 때 다시 연다."""

    def __init__(self, iid, who, device):
        super().__init__()
        self._args, self._id, self.seed = (iid, who, device), 0, ""
        self._at = tracker._now()       # 건 때. 늦게 열어도 이것을 적는다 — 아이디어 항목의 열쇠가 여기서 나온다

    def _try(self, job, times=2):
        """진 쓰기는 되돌린다. 안 되돌리면 그 연결은 옛 읽기를 쥔 채라 잠금이 풀린 뒤에도 계속 진다."""
        while True:
            try:
                return job()
            except Exception:
                times -= 1
                self._undo()
                if not times:
                    raise

    def _undo(self):
        conn = getattr(self._own, "conn", None)
        if conn is not None:
            conn.rollback()

    def open(self):
        self._id = self._try(lambda: calllog.open_call(self.conn, *self._args, started=self._at, seed=self.seed))

    def add(self, who, text, hand=""):
        if not self._id:
            self.open()
        return self._try(lambda: calllog.add_line(self.conn, self._id, who, text, hand))

    def set(self, line, **cells):
        self._try(lambda: calllog.set_line(self.conn, line, **cells), 1)        # 한 번 더 하는 것은 방이 한다(`Room._mark`)

    def close(self, why):
        self._try(lambda: calllog.close_call(self.conn, self._id, why))


def _door():
    """끝난 아이디어 통화를 받는 곳. 부를 때마다 다시 본다 — 통화 중에 회의록 플러그인이 꺼질 수 있다."""
    return plugin_registry.PROVIDERS.get("idea_call")


def _keep(door, row, name, unread=False, whole=False, finds=()):
    """`calllog.idea_rows` 의 한 줄을 아이디어 항목으로 → rid, 남길 것이 없으면 빈 글. 열쇠가 줄에서만 나와, 옮기다 죽어도 다시 옮기면 같은 항목이다.
    `unread`: 정리할 통화인데 읽을 계정을 몰라 남기기만 한다. `whole`: 표에 덜 적혀 방의 기억에서 옮기는 글이다.
    `finds`: 통화하는 동안 찾은 것 [{title, href}]. 표에는 없어, 꺼졌다 켜진 콘솔이 옮긴 통화에는 안 붙는다."""
    began, ended = (datetime.fromisoformat(row[k]).timestamp() for k in ("started", "ended"))
    return door.keep({"key": f"{row['started']}/{row['id']}", "at": began, "secs": max(0, int(ended - began)), "device": row["device"], "name": name,
                      "why": row["why"], "lines": row["lines"], "unread": unread, "whole": whole, "seed": row["seed"], "finds": list(finds)})


def _seed(ref):
    """이어 갈 글 → {ref, kind, line, text} 또는 {why: 한 줄}. 모델과 화면으로 가는 글이라 여기서 거른다."""
    solve = getattr(_door(), "seed", None)
    if solve is None:
        return {"why": WHY_NOSEED}
    try:
        got = solve(ref)
        if "why" in got:
            return {"why": got["why"]}
        text = call_world.scrub(got["text"]).strip()
        return {"ref": ref, "kind": got["kind"], "line": call_world.scrub(got["line"]), "text": text} if text else {"why": WHY_UNREAD}
    except Exception as e:  # noqa: BLE001 — 거르지 못했거나 그새 지워졌다. 통화를 빈 채로 걸지 않고 까닭을 말한다
        _trouble("이어 갈 글을 못 읽었다", e)
        return {"why": WHY_UNREAD}


def _ideas(ref):
    """정리 안 한 녹음에서 찾는 함수(없는 제공자면 None). 이어 가는 그 글은 뺀다 — 사람이 방금 누른 것이다."""
    find = getattr(_door(), "search", None)
    if find is None or not ref:
        return find
    return lambda words: [r for r in find(words) if not str(r.get("href") or "").endswith(("/" + ref, "#" + ref))]


def _trace(iid, device, mic):
    return call_trace.Trace(time.strftime("%Y%m%dT%H%M%S"), iid, device, mic)


def _trouble(what, e):
    """예외는 이름만 — 글에는 사람이 한 말이 들 수 있다."""
    print(f"call: {what} ({type(e).__name__})", file=sys.stderr, flush=True)


class _Idea(_Store):
    """아이디어 통화 하나의 기록과 끝난 뒤의 일. `keep` 은 방의 `db` 갈래, `finish` 는 제 스레드에서 돈다.
    표의 줄은 끝까지 다 됐을 때만 지운다 — 어디서 죽거나 져도 남은 줄을 다시 켜진 콘솔이 옮긴다. 못 적은 줄이 있으면(`torn`) 방의 기억으로 표를 다시
    적고, 그것도 지면 기억에서 바로 옮긴다."""

    def __init__(self, who, device, settings, unread=False, seed=""):
        super().__init__(calllog.IDEA, who, device)
        self.seed = seed            # 이어 가는 것의 이름. 표에도 적어야 꺼졌다 켜진 콘솔이 옮긴 통화도 앞의 것과 함께 정리된다
        self.name, self.wish, self.unread = settings["call.name"], settings["idea.end"], unread
        self.torn, self._end = False, ("", "")          # 표가 방의 기억과 다른가, (끝난 때, 까닭)
        self.room, self.kept, self.amended = None, False, False
        self.doorless = False       # 받을 곳이 없어 못 옮겼다

    def owns(self, call_id):
        return self._id == call_id

    def add(self, who, text, hand=""):
        row = 0
        try:
            row = super().add(who, text, hand)
        finally:
            self.torn = self.torn or not row
        return row

    def set(self, line, **cells):
        try:
            super().set(line, **cells)
        except Exception:
            self.torn = True
            raise

    def close(self, why):
        self._end = self._end if self._end[0] else (tracker._now(), why)
        super().close(why)

    def _told(self):
        """방이 기억하는 말 — `calllog.idea_lines` 가 읽는 꼴."""
        return [{"who": ln.who, "text": ln.text, "heard": ln.heard, "way": ln.kept["way"], "exact": ln.kept["exact"]} for ln in self.room.talk]

    def _mend(self):
        talk = list(self.room.talk)
        self._id, rows = self._try(lambda: calllog.rewrite(self.conn, self._id, *self._args[1:], self._at, self._told(), self.seed))
        for ln, row in zip(talk, rows):
            ln.row = row
        self.torn = False

    def _row(self):
        if self.torn:
            ended, why = self._end
            return {"id": self._id, "started": self._at, "ended": ended, "why": why, "device": self._args[2], "seed": self.seed, "lines": calllog.idea_lines(self._told())}
        return next((r for r in calllog.idea_rows(self.conn) if self.owns(r["id"])), None)

    def _to(self):
        door = _door()
        self.doorless = door is None
        if self.doorless:
            raise call_idearoom.NoPlace("idea_call")
        return door

    def keep(self, why):
        if self.torn:
            try:
                self._mend()
            except Exception as e:  # noqa: BLE001 — 표가 아직 잠겼다. 항목은 파일이라 그래도 남길 수 있다
                _trouble("통화의 말을 표에 못 적어 기억에서 옮긴다", e)
        row = self._row()
        if row is None:             # 말이 없어 지워졌거나, 닫는 것이 졌다. 안 닫힌 것을 「남길 것이 없다」로 읽으면 뒤에서 말까지 지운다
            self.close(why)
            row = self._row()
        rid = _keep(self._to(), row, self.name, self.unread, self.torn, self.room.found()) if row else ""
        self.kept = True
        return rid

    def phase(self, rid):
        """그 항목의 마무리가 어디인가 — `hear` 다시 듣는 중, `end` 다 듣고 정리로 넘어가는 중, 이 통화의 것이 아니면 빈 글."""
        room = self.room
        if room is None or not rid or room.idea != rid:
            return ""
        return "hear" if room.hearing or (room.exacts and not self.amended) else "end"

    def _amend(self, rid):
        try:
            row = self._row()
            if row:
                self._to().amend(rid, row["lines"], self.torn)
            return True
        except Exception as e:  # noqa: BLE001 — 빠른 글로라도 정리한다. 줄이 남으니 다시 켜질 때 고친다
            _trouble("다시 들은 글로 못 바꿨다", e)
            return False

    def _tidy(self, rid):
        try:
            self._to().tidy(rid)        # 못 띄운 까닭은 항목에 적혀 쪽이 보인다
        except Exception as e:  # noqa: BLE001 — 항목은 남았다. 화면에서 다시 한다
            _trouble("통화를 정리하지 못했다", e)

    def finish(self):
        """다시 듣기를 기다린 뒤 글을 바꾸고, 정리를 띄우고, 표의 줄을 지운다."""
        room = self.room
        try:
            room.done.wait(FINISH)
            if not self.kept:
                return
            rid, sure = room.idea, True
            if rid and room.exacts:
                sure = self._amend(rid) or self.torn        # 표가 성하지 않으면 남겨도 고칠 글이 없다
            self.amended = True
            if rid and self.wish == "tidy" and room.ended in TIDIES:
                self._tidy(rid)
            if sure:
                self._try(lambda: calllog.drop_idea(self.conn, self._id))
        except Exception as e:  # noqa: BLE001
            _trouble("끝난 아이디어 통화의 줄을 못 지웠다", e)
        finally:
            self.shut()


def _closed(conn, iid):
    """그 대화의 이슈가 모두 닫혔거나 없나 — 팀으로 올리면 옛 번호만 닫힌다."""
    rows = [tracker.get(conn, i) for i in tracker.talk_ids(conn, iid)]
    return all(r is None or r["state"] == "done" for r in rows)


def _card(row):
    """세션이 띄운 카드 한 장의 제목. 권한 요청의 명령은 읽어 주지 않는다 — 귀로 들어 판단할 수 있는 글이 아니다."""
    if row["can_answer"]:
        try:
            return call_brief._safe(json.loads(row["tool_input"])["questions"][0]["question"], 80)
        except (ValueError, LookupError, TypeError):
            pass
        return "여쭤볼 것이 하나 있어요."
    return "허락이 필요한 일이 있어요."


class _Watch(_Db):
    """방의 `watch` — 그 이슈에서 새로 생긴 일. `poll` 의 첫 부름은 지금을 바탕으로만 잡는다."""

    def __init__(self, iid, world):
        super().__init__()
        self._iid, self._world, self._turn, self._seen = iid, world, None, None

    def shut(self):
        self._world.close()
        super().shut()

    @staticmethod
    def _registry():
        try:
            return sessguard.shown_rows()
        except sessguard.RegistryError:
            return None

    def sheet(self, lines, name="", missed=0, pending=(), wait=""):
        return call_brief.sheet(self.conn, self._iid, lines=lines, agents=None, registry=self._registry(), name=name, missed=missed, pending=pending, wait=wait,
                                world=self._world.now())

    def poll(self, mids=()):
        conn, iid = self.conn, self._iid
        self._turn, done = call_brief.session_done(conn, iid, self._turn)
        # 답을 먼저 읽는다 — 사이에 턴이 끝나면 「마쳤다」가 답보다 먼저 방에 닿고, 방은 그 답이 올 때까지 무엇을 물었나를 쥔다
        over, cut, wait = call_wait.look(conn, iid, mids, self._registry() if mids else None)
        titles = {("dec", d["id"]): call_brief._safe(d["title"], 80) for d in tracker.unanswered_decisions(conn, iid)}
        titles.update({("ask", r["id"]): _card(r) for r in reversed(permask.recent_of(conn, call_brief._sessions(conn, iid)))
                       if r["state"] == "pending"})
        chats = tracker.talk_chats(conn, iid)
        typed = {("chat", c["id"]): c["text"] for c in chats if not c["via"] and c["state"] != "withdrawn"}
        halted = [c["mid"] for c in chats if c["mid"] and (c["state"] == "withdrawn" or c["fate"] in ("stop", "drop", "move"))] + cut
        old, self._seen = self._seen, (self._seen or set()) | titles.keys() | typed.keys()
        if old is None:
            titles, typed = {}, {}
        return {"done": done, "over": over, "wait": wait, "cards": [t for k, t in titles.items() if k not in old] if titles else [],
                "typed": [t for k, t in typed.items() if k not in old] if typed else [], "halted": halted, "closed": _closed(conn, iid)}


class Calls:
    """제공자 `call`. `_gate` 는 걸기를 하나씩 세우고 `_lock` 은 표만 지킨다. 방은 자기 스레드에서 `_ended` 를 부르므로
    `_lock` 을 쥔 채 방에 묻지 않는다."""

    def __init__(self, engine=None, brain=call_brain.Brain, room=call_room.Room, clock=time.monotonic, again=None, judge=call_mean.Judge,
                 world=call_world.World, idea_room=call_idearoom.IdeaRoom, finder=call_find.Finder):
        self._finder = finder
        self._engine, self._brain, self._make, self._clock = engine or call_link.Engine(), brain, room, clock
        self._again, self._judge, self._world, self._make_idea = again or call_link.Again(), judge, world, idea_room
        self._gate, self._lock = threading.Lock(), threading.Lock()
        self._free = threading.Condition(self._lock)
        self._room, self._past, self._swept = None, [], False      # `_past` 는 [(끝난 때, 방)]
        self._ideas = []            # 걸려 있거나 마무리하는 아이디어 통화(`_Idea`). 이 줄들은 `_carry` 가 안 옮긴다
        self._owed = True           # 못 옮긴 아이디어 통화가 표에 있을지 모른다
        self._sounds, self._sounding = {}, threading.Lock()         # (목소리, 빠르기) → `words` 의 답
        self._failed = {}                                           # (목소리, 빠르기) → 못 만든 것을 다시 안 해 보는 때까지

    def _sweep(self):
        if not coord.IN_CONSOLE:
            return
        if not self._swept:
            with self._lock:
                if not self._swept:
                    try:
                        conn = tracker.connect()
                        try:
                            calllog.sweep(conn)
                        finally:
                            conn.close()
                        self._swept = True
                    except Exception as e:  # noqa: BLE001 — 못 닫아도 화면은 떠야 한다. 다음 부름이 다시 한다
                        _trouble("남은 통화 기록을 못 닫았다", e)
        if self._swept and self._owed and _door() is not None:
            self._carry()

    def _carry(self):
        """옮기지 못하고 남은 아이디어 통화를 모두 옮긴다. 정리는 안 한다 — 언제 끝났는지 사람이 모른다. `idea_call` 이 아직 없으면 생긴 뒤의 첫 부름이
        한다. 진 것은 다음에 켜질 때 다시 한다 — 상태 칸이 몇 초마다 부르니 여기서 되풀이하지 않는다."""
        with self._lock:
            if not self._owed:
                return
            self._owed = False
        try:
            conn = tracker.connect()
            try:
                rows = calllog.idea_rows(conn)
                with self._lock:            # 줄을 읽은 뒤에 본다 — 그사이에 끝난 통화도 제 스레드가 옮긴다
                    live = list(self._ideas)
                for row in [r for r in rows if not any(i.owns(r["id"]) for i in live)]:
                    try:
                        door = _door()
                        rid = _keep(door, row, calllog.idea_settings(conn, row["who"])["call.name"])
                        if rid:             # 항목만 만들고 죽었으면 다시 들은 글은 표에만 있다. 기억에서 적은 항목(`whole`)은 표가 더 모자라 받는 쪽이 안 바꾼다
                            door.amend(rid, row["lines"])
                        calllog.drop_idea(conn, row["id"])
                    except Exception as e:  # noqa: BLE001 — 하나가 져도 나머지는 옮긴다
                        _trouble("남은 아이디어 통화를 못 옮겼다", e)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001
            _trouble("남은 아이디어 통화를 못 읽었다", e)

    def _ended(self, room):
        with self._free:
            if self._room is room:
                self._room = None
            self._past.append((self._clock(), room))
            self._free.notify_all()

    def _idea_ended(self, idea, room):
        """자리부터 비운다. 마무리는 다시 듣기를 2분까지 기다리니 새 통화를 세우면 안 된다."""
        idea.room = room
        self._ended(room)
        threading.Thread(target=self._finish, args=(idea,), name="call-idea-end", daemon=True).start()

    def _finish(self, idea):
        idea.finish()
        with self._lock:
            self._ideas.remove(idea)
            self._owed = self._owed or idea.doorless or not idea.kept       # 통화 중에 회의록 플러그인이 꺼졌으면 다시 켜질 때, 못 옮겼으면 곧 한 번 더 옮긴다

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

    def words(self, who):
        """`WORDS` 를 그 사람의 통화 목소리와 빠르기로 만든 것 → `{이름: base64 Ogg Opus}`, 못 하면 `{"error": "off"|"fail", "why"}`. 목소리와 빠르기마다 한 번 만들고, 다 못 만들었으면 안 쥔다.
        엔진은 답을 못 해도 45초를 문다. 그동안 줄을 선 것과 그 뒤 `DUMB` 초에 온 것에는 바로 못 한다고 답한다."""
        if not call_engine.installed():
            return {"error": "off", "why": WHY_OFF}
        conn = tracker.connect()
        try:
            got = calllog.settings(conn, who)
        finally:
            conn.close()
        voice, rate = key = got["call.voice"], call_room.num(got["talk.voice_rate"], 1.0)
        fail = {"error": "fail", "why": WHY_NOWORDS}
        if key not in self._sounds:             # 다 된 것은 남의 것을 만드는 동안에도 바로 준다
            if self._clock() < self._failed.get(key, 0):
                return fail
            with self._sounding:
                if self._clock() < self._failed.get(key, 0):
                    return fail
                if key not in self._sounds:
                    made = {}
                    for name, text in WORDS.items():        # 하나씩 청한다 — 걸려 있는 통화의 대답이 사이에 낀다
                        data = self._engine.sound(text, voice, rate)
                        if not data:
                            self._failed[key] = self._clock() + DUMB
                            return fail
                        made[name] = base64.b64encode(data).decode()
                    self._sounds[key] = made
                    self._failed.pop(key, None)
        return dict(self._sounds[key])

    def _vacate(self, room):
        """끝낸 뒤 10초에 선 통화는 여기서 마저 끝낸다. 끝난 통화가 자리를 놓기를 기다린다 → 지금 자리에 있는 방."""
        if room.now().get("left") is not None:
            room.leave("user")
        with self._free:
            if room.ended:
                self._free.wait_for(lambda: self._room is not room, VACATE)
            return self._room

    def _seat(self, same, take, device, idea, ref="", app=False):
        """자리를 비운다 → None, 아니면 `start` 의 답(옮겼거나 못 비웠다). `same` 은 같은 통화로 보는 이슈 번호들이다. 아이디어 통화는 이어 가는 글(`ref`)까지 같아야
        같은 통화다 — 다른 글로 걸었는데 하던 통화를 잇는 것은 누른 것과 다르다."""
        room = self._room
        either = room is not None and (idea or room.iid == calllog.IDEA)        # 이슈 통화끼리는 기다리지 않는다
        if either:
            room = self._vacate(room)
        if room is not None and take:
            seed = getattr(room, "seed", None)
            if room.iid in same and (seed or {}).get("ref", "") == ref:
                cid = room.take(device, app)
                if cid:
                    return self._got(cid, idea, seed)
            else:
                room.leave("moved", WHY_NEW if either else WHY_LEFT)
            room = self._room       # 끝난 방은 돌아오기 전에 자리를 비운다
            if room is not None and either:
                room = self._vacate(room)
        if room is None:
            return None
        now = room.now()
        return {"error": "busy", "why": WHY_BUSY, "other": {k: now[k] for k in ("device", "iid", "secs", "idea", "seed") if k in now}}

    @staticmethod
    def _got(cid, idea, seed):
        return {"call": cid, **({"idea": True} if idea else {}), **({"seed": call_idearoom.seed_of(seed)} if seed else {})}

    def start(self, iid, who, device, take=False, mic=None, idea=False, seed="", app=False):
        self._sweep()
        if not call_engine.installed():
            return {"error": "off", "why": WHY_OFF}
        if idea and _door() is None:
            return {"error": "noidea", "why": WHY_NOIDEA}
        ref = seed if idea and isinstance(seed, str) else ""
        with self._gate:
            conn = tracker.connect()
            try:
                if idea:
                    same, settings, title = [calllog.IDEA], calllog.idea_settings(conn, who), ""
                else:
                    if _closed(conn, iid):
                        return {"error": "closed", "why": WHY_CLOSED}
                    same, settings = tracker.talk_ids(conn, iid), calllog.settings(conn, who)
                    title = (tracker.get(conn, iid) or {}).get("title") or ""
            finally:
                conn.close()
            live, seed = (getattr(self._room, "seed", None) or {}).get("ref"), None
            if ref and not (take and live == ref):      # 못 이을 글이면 하던 통화를 끊기 전에 안다. 그 글로 하던 통화를 옮겨 받는 것이면 글이 그새 지워졌어도 된다
                seed = _seed(ref)
                if "why" in seed:
                    return {"error": "seed", "why": seed["why"]}
            mute = {"mute_tone": settings["call.mute_tone"]}     # 음소거하고 있는 동안의 소리는 화면이 낸다
            got = self._seat(same, take, device, idea, ref, app)
            if got is not None:
                return {**got, **mute} if "call" in got else got
            if ref and seed is None:    # 옮겨 받으려던 통화가 그새 끝났다
                seed = _seed(ref)
                if "why" in seed:
                    return {"error": "seed", "why": seed["why"]}
            exact = settings["call.again"] == "on" and call_again.installed()      # 아니면 빠른 글로 간다. 뜻을 견줄 글도 없다
            with self._lock:
                self._swept = True      # 이제부터 열린 기록은 산 통화다
            room = self._idea(who, device, settings, exact, mic, seed, app) if idea else self._issue(iid, who, device, settings, exact, mic, title, app)
            with self._lock:
                if not room.ended:      # 짓자마자 끝났으면 `_ended` 가 먼저 왔다
                    self._room = room
            return {**self._got(room.cid, idea, seed), **mute}

    def _issue(self, iid, who, device, settings, exact, mic, title, app):
        world = self._world(live=_Watch._registry)       # 방이 서면 방의 갈래가 닫는다(`_Watch.shut`)
        try:
            world.start()
            brain = self._brain(settings["call.model"], look=call_look.server(world.folder),
                                system=call_brain.system(settings["call.name"], settings["call.talk"], settings["call.result"]))
            return self._make(iid, who, device, engine=self._engine, brain=brain, store=_Store(iid, who, device),
                              hand=lambda text, lines, swap: callhand.send(iid, text, lines=lines, swap=swap), watch=_Watch(iid, world), settings=settings,
                              on_end=self._ended, trace=_trace(iid, device, mic), judge=self._judge() if exact else None, again=self._again if exact else None, title=title, app=app)
        except BaseException:
            world.close()
            raise

    def _looker(self, level, ref):
        """통화 하나의 찾기, 안 찾으면 None. 못 지어도 통화는 걸린다 — 그때는 지시문도 안 찾는 통화의 것이다."""
        if level not in ("code", "issues"):
            return None
        try:
            return self._finder(level, ideas=_ideas(ref))
        except Exception as e:  # noqa: BLE001
            _trouble("찾기를 못 세웠다", e)
            return None

    def _idea(self, who, device, settings, exact, mic, seed, app):
        """아이디어 통화의 방 — 이슈를 읽는 것도 세션에 넘기는 것도 안 준다."""
        unread = settings["idea.end"] == "tidy" and not self._reads()
        if unread:                  # 방의 끝내는 말과 끝난 뒤의 일이 이 판단 하나를 따른다
            settings = {**settings, "idea.end": "keep"}
        idea = _Idea(who, device, settings, unread, seed["ref"] if seed else "")
        with self._lock:
            self._ideas.append(idea)
        try:
            finder = self._looker(settings.get("idea.find"), idea.seed)
            find, names = (settings["idea.find"], finder.names) if finder else ("off", ())
            brain = self._brain(settings["idea.model"], system=call_idea.system(settings["call.name"], settings["idea.talk"], find, names), tail=call_idea.tail(find), plain=True)
            idea.room = self._make_idea(who, device, engine=self._engine, brain=brain, store=idea, keep=idea.keep, least=getattr(_door(), "least", 50),
                                        settings=settings, on_end=lambda room: self._idea_ended(idea, room), trace=_trace(calllog.IDEA, device, mic), again=self._again if exact else None,
                                        finder=finder, seed=seed, app=app)
            return idea.room
        except BaseException:
            with self._lock:
                if idea in self._ideas:
                    self._ideas.remove(idea)
            raise

    @staticmethod
    def _reads():
        """정리할 글을 읽을 계정을 아나. 걸 때 한 번 본다 — 파일을 여럿 읽어 방의 스레드에서는 못 한다. 그 칸이 없는 제공자면 안다고 본다."""
        try:
            return getattr(_door(), "reads", lambda: True)()
        except Exception as e:  # noqa: BLE001 — 못 읽으면 모르는 것이다. 통화는 걸린다
            _trouble("정리할 계정을 못 읽었다", e)
            return False

    def hearing(self, rid):
        """그 아이디어 항목의 통화가 마무리하는 중인가 — `hear`(말한 것을 다시 듣는 중)·`end`(다 듣고 정리로 넘어가는 중), 아니면 빈 글."""
        with self._lock:
            ideas = list(self._ideas)
        return next((p for i in ideas if (p := i.phase(rid))), "")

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
