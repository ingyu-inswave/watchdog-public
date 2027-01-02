"""통화 방(`call_room`)이 쥐는 것들 — 오간 말 한 줄, 지금 하는 말, 대답, 내려가는 줄, 갈래 스레드. 여기는 판단이 없다. 상태는 방 스레드만 만진다."""
import collections
import itertools
import queue
import threading

import call_mean

KEEP = 400              # 내려가는 줄을 이만큼 쥔다
_ids = itertools.count(1)       # 대답 번호. 엔진의 접속을 통화끼리 이어 쓰므로 방마다 1부터 세면 앞 통화의 소리가 섞인다


def ogg_secs(data):
    """Ogg Opus 의 길이(초) — 마지막 쪽에 적힌 표본 수. 못 읽으면 0."""
    at = data.rfind(b"OggS")
    if at < 0 or len(data) < at + 14:
        return 0.0
    return max(0.0, (int.from_bytes(data[at + 6:at + 14], "little", signed=True) - 312) / 48000)


def num(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


class Line:
    """오간 말 한 줄. `row` 는 기록의 번호이고 `db` 갈래만 만진다. `u` 는 엔진이 쥔 소리의 번호(없으면 0), `alt` 는 다른 귀의 글이다."""

    def __init__(self, no, who, text=""):
        self.no, self.who, self.text = no, who, text
        self.hand, self.heard, self.row = "", None, 0
        self.way, self.mean, self.u, self.alt = "", [], 0, ""
        self.kept = {"hand": "", "mid": "", "way": "", "mean": [], "exact": "", "typed": False}        # 기록에 적은 것. 바뀐 칸만 적는다

    def cell(self):
        return {"who": self.who, "text": self.text, "heard": self.heard, "hand": self.hand, "way": self.way, "mean": self.mean}


class Utter:
    def __init__(self, spoken):
        self.spoken = spoken        # 되울림일 수 있는 글. 빈 글이면 되울림이 아니다
        self.line = None            # 첫 낱말이 사람 말로 가려지면 선다
        self.seen = None            # 말풍선에 함께 세운 앞말의 줄들


class Said:
    def __init__(self, text):
        self.text, self.snd, self.secs, self.asked, self.heard = text, None, 0.0, None, False


class Ans:
    """`turn` 은 이 대답이 받는 내 말, `fix` 는 이 말이 되짚는 내 말이다(`what` 은 무엇을 되짚나 — `Turn.tell`)."""

    def __init__(self, kind, q="", turn=None):
        self.id, self.kind, self.q, self.turn = next(_ids), kind, q, turn
        self.n = None               # 앞 담당의 번호(`brain` 갈래만 만진다)
        self.said, self.out = [], 0         # 문장들, 내보낸 수
        self.line = self.fix = None
        self.what, self.err, self.mean = "again", "", call_mean.Mean([], False)
        self.done = self.hand = self.closed = self.released = self.dead = self.cut = self.slow = False
        self.settled = False        # 갈래를 정했다
        self.told = False           # 다 들려줬다. 사람이 「멈춤」을 누른 것도 그렇게 친다 — 화면에서 읽은 것이다
        self.base = None            # 물을 때 기다리던 앞말. 답의 뜻에 그 말이 섞여 있다
        self.stale = False          # 그 앞말이 그사이 가거나 거둬졌다. 답의 뜻을 못 믿는다
        self.cancel = None          # 끊긴 대답에만 — 「취소해」가 넘김 표시보다 먼저 왔을 때, 그때 기다리던 앞의 맡기기
        self.since = self.play_end = 0.0
        self.news = ((), "")        # `result` 에만 — (사람이 맡긴 뜻들, 세션의 답). 소리 내기 전에 끊기면 다시 줄에 세운다
        self.late = 0.0             # 엔진이 말 끝을 이만큼 밀려 알았다
        self.look, self.look_at, self.looks = "", 0.0, 0        # 지금 찾아보는 것(빈 글이면 안 찾는다), 처음 찾기 시작한 때, 찾은 횟수
        self.mark = 0               # 마지막 도구까지의 문장 수. 그 뒤에 말한 것이 없으면 아직 답을 못 들은 것이다
        self.rang = False           # 늦어서 화면에 기다리는 소리를 알렸다(`late`). 한 대답에 한 번이고 알린 대답에는 느림 신호를 안 낸다. 문장이 아니라 `out` 에 안 든다 — 그 뒤에 이어 말하면 대답 전에 이어 한 말과 같다

        # 여기부터는 아이디어 통화(`call_idearoom`)만 쓴다
        self.soon = False           # 사람이 대답을 바란다. 준비되는 대로 말한다
        self.stage = ""             # 콘솔의 지시로 하는 말: ask(「의견 묻기」) · nudge(오래 조용하다)
        self.mute = False           # 말하지 않기로 했다
        self.ripe = 0.0             # 다 지은 때

    def text(self):
        return " ".join(s.text for s in self.said)

    def owner(self):
        """이 소리가 되짚는 내 말."""
        return self.fix or self.turn


class Only:
    """뜻만 다시 묻는 물음. `ans` 는 뜻이 빠졌던 대답이고, 멈춰 둔 말의 뜻을 정확한 글로 묻는 것이면 None 이다."""

    def __init__(self, turn, q, ans, until):
        self.turn, self.q, self.ans, self.until, self.n = turn, q, ans, until, None


class Buf:
    """기기 하나로 내려가는 줄들. 방의 `_cond` 가 지킨다."""

    def __init__(self):
        self.items, self.n, self.shut, self.epoch = collections.deque(maxlen=KEEP), 0, False, 0

    def put(self, item):
        if item["t"] == "hear" and self.items:
            for k in range(len(self.items) - 1, max(-1, len(self.items) - 9), -1):      # 자라던 말은 마지막 꼴만 쥔다
                if self.items[k]["t"] == "hear" and self.items[k]["line"] == item["line"]:
                    del self.items[k]
                    break
        if item["t"] in ("voice", "wait", "look", "idle", "park", "unpark"):        # 소음에 켜졌다 꺼졌다 하는 것과 도구를 바꾸는 것이 오간 말을 밀어내지 않게 마지막 것만 쥔다
            for k in range(len(self.items) - 1, -1, -1):
                if self.items[k]["t"] == item["t"]:
                    del self.items[k]
                    break
        if item["t"] == "turn":         # 화면도 앞엣것을 덮는다. 이어받은 화면에 옛 상태를 늘어놓지 않는다
            for old in [i for i in self.items if i["t"] == "turn" and i["line"] in item["lines"]]:
                self.items.remove(old)
        self.n += 1
        self.items.append({"n": self.n, **item})


class Lanes:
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


class NoTrace:
    def note(self, kind, **nums):
        pass

    def part(self, seq, data):
        pass

    def close(self, why):
        pass
