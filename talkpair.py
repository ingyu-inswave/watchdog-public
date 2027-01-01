"""talkpair — 내 글과 그 답을 짝으로 잇는다(이슈 #20883, `specs/2027-01-01-answer-pair-20883-plan.md` 1.1~1.4).

`link` 는 `transcript.turns` 의 턴에서 내 글 묶음마다 답과 상태를 고르는 순수 함수이고, `scan` 은 기록 파일 하나를 그렇게 읽는다. `Book` 은 한
이슈의 내 글과 회차를 모아 글마다 짝과 본 것을 답하고, `last` 가 흐름 끝의 짝, `talkmine` 이 목록의 답을 거기서 얻는다. 흐름 줄의 이음은 `Joiner` 가
그리기가 이미 지은 턴에서 잇는다. 쓰는 것은 `mark_seen` 하나다.
`sessionchat` 이 싣는 모듈이라 맨 위에서는 `transcript` 와 표준 라이브러리만 싣는다(나머지는 함수 안에서)."""
import collections
import os
import re
import threading

import transcript

BIG = 400            # 끝 글이 짧을 때 같은 턴에서 답으로 대신 고르는 글의 길이(결정 7)
LEAD_MIN = 40        # 앞부분이 이보다 짧으면 다음 문단까지 싣는다(결정 10)
MEMO_MAX = 256       # `scan` 결과를 두는 자리 수
PLAIN_MAX = 1200     # 목록의 답 한 줄과 거르기가 쓰는 글자 수

# 답을 기다리지 않는 글 — 세션에 안 갔거나(failed), 임시 조수에게 준 글(temp·given, 답이 그 조수의 대화에 있다)
_UNASKED = ("failed", "temp", "given")
_TAKEN_BACK = ("drop", "swap", "move")          # 읽힌 뒤에 거둔 글(`issue_session_chat.fate`) — 멈춤(stop)은 말을 거둔 것이 아니다
_KEY_RE = re.compile(r"(?:wait|hold|ans|short|maybe|none):[^\s<>\"'&]{0,160}")


# ── 답 잇기 ────────────────────────────────────────────────────────────────

def _normal(tn):
    """정상 끝인 턴 — 끝 행이 있고, 끊김(`interrupt`)도 구동기 글만의 꼬리 턴(`note`)도 아니다."""
    end = tn["end"]
    return bool(end) and end.get("why") != "interrupt" and not end.get("note")


def _content(says, short):
    """그 턴의 세션 글에서 내용 있는 답 — 끝 글이 `short` 보다 길면 그것, 아니면 `BIG` 이상인 다른 글 가운데 가장 긴 것. 없으면 None."""
    if len(says[-1]["text"]) > short:
        return says[-1]
    big = [e for e in says[:-1] if len(e["text"]) >= BIG]
    return max(big, key=lambda e: len(e["text"])) if big else None


def link(turns, *, short, bg_tail, ended, skip=()):
    """턴 → 내 글 묶음(옛 것부터) `[{mids, st, e, at, between, after, akey, held}]`.

    `e` 는 답인 세션 글 항목(없으면 None), `at` 은 그 시각 글(기록의 UTC, 없으면 None), `akey` 는 흐름의 `data-k`(`say_keys`, 없으면 "").
    `between` 은 마지막 내 글과 답 사이에 다른 세션 글이 있나, `after` 는 답 뒤의 세션 글 수다. `st` 는 wait 답 기다리는 중 · hold 일을 이어
    가는 중 · ans 답함 · short 짧은 답 · maybe 답일 수 있는 글 · none 답 없이 멈춤. `bg_tail` 은 지금 도는 배경 작업 수(마지막 턴에만 쓴다),
    `ended` 는 세션이 없다. 구동기가 턴 밖에서 한 말(`notes`)은 답이 아니지만 흐름에 세션 글로 서니 `between`·`after` 에는 센다.
    `held` 는 `maybe` 일 때 앞서 한 짧은 글의 항목이다 — 그 글이 진짜 답이었을 수 있어(#2478 의 89자) 뒤 글이 가리지 않게 함께 보인다.
    `skip` 은 내 글로 치지 않을 번호들이다(질문 카드의 답, `rows_of`) — 앞 글의 묶음을 닫지도, 새 묶음을 열지도 않는다.
    사람이 터미널에서 친 글이 연 턴은 그 글의 몫이라 앞 묶음의 답을 거기서 찾지 않는다. 남이 보낸 글(`peer`, 결정 답 전달 등)은 끊지 않는다."""
    # 그리는 턴만 본다(`sessionchat._turns` 와 같은 거르기) — 두 입력의 「다음 턴」이 같아야 한다
    turns = [tn for tn in turns if tn["entries"] or tn["notes"] or tn["origin"] == "task-notification"]
    flat = [(i, e) for i, tn in enumerate(turns) for e in tn["entries"] + tn["notes"]]
    pos = {id(e): p for p, (_i, e) in enumerate(flat)}
    says = [p for p, (_i, e) in enumerate(flat) if e["t"] == "say"]
    groups = []          # 잇달은 내 글 사이에 정상 끝이 없으면 한 묶음이다
    for p, (i, e) in enumerate(flat):
        if e["t"] != "mine" or e["mid"] in skip:
            continue
        if groups and not any(map(_normal, turns[groups[-1]["turn"]:i])):
            groups[-1]["mids"].append(e["mid"])
            groups[-1].update(pos=p, turn=i)
        else:
            groups.append({"mids": [e["mid"]], "first": i, "pos": p, "turn": i})

    typed = [i for i, tn in enumerate(turns) if tn["entries"] and tn["entries"][0]["t"] == "other" and tn["entries"][0]["who"] == "human"]

    def bg_left(i):      # 지난 턴의 판정은 지금 수가 아니라 다음 턴이 무엇으로 열렸나로 가른다
        return turns[i + 1]["origin"] == "task-notification" if i + 1 < len(turns) else bg_tail > 0

    def answer(g, until):
        ends = []        # 범위 안의 정상 끝 [(턴 자리, 마지막 내 글 뒤의 세션 글)] — 글 없는 끝은 뺀다
        for i in range(g["turn"], until):
            if _normal(turns[i]):
                own = [e for e in turns[i]["entries"] if e["t"] == "say" and pos[id(e)] > g["pos"]]
                if own:
                    ends.append((i, own))
        has_next = until < len(turns)
        if not ends:
            if has_next or ended:
                return "none", None, None
            last = turns[-1]
            if _normal(last):
                return ("wait" if bg_tail > 0 else "none"), None, None
            cut = last["end"] or last["superseded"] or last["proc_end"]
            return ("none" if cut else "wait"), None, None
        first, own = ends[0]
        got = _content(own, short)
        if got is not None:
            return "ans", got, None
        if not bg_left(first):
            return "ans", own[-1], None                    # 짧은 진짜 답
        for _i, later in ends[1:]:
            got = _content(later, short)
            if got is not None:
                return "maybe", got, own[-1]
        done = has_next or ended or (bg_tail <= 0 and _normal(turns[-1]))          # 도는 작업 없이 턴이 끝났으면 더 올 답이 없다
        return ("short" if done else "hold"), own[-1], None

    keys = say_keys(turns)
    out = []
    for n, g in enumerate(groups):
        until = groups[n + 1]["first"] if n + 1 < len(groups) else len(turns)
        st, e, held = answer(g, next((i for i in typed if g["turn"] < i < until), until))
        at = pos[id(e)] if e else None
        out.append({"mids": g["mids"], "st": st, "e": e, "at": e["ts"] if e else None,
                    "between": bool(e) and any(g["pos"] < p < at for p in says),
                    "after": sum(p > at for p in says) if e else 0, "akey": keys[id(e)] if e else "", "held": held})
    return out


def say_keys(turns):
    """세션 글 항목 → 흐름 `data-k`, `{id(항목): 열쇠}`. `sessionchat.LogCtx.row_key` 와 같은 차례로 센다 — uuid(없으면 `s:<시각>:<차례>`),
    되풀이되면 `~2`…. 같은 셈을 나눠 쓰는 prompt·other 항목도 세고, 턴의 항목 뒤에 구동기 글이 선다. 한 기록 안의 셈이다."""
    out, seen, anon = {}, collections.Counter(), collections.Counter()
    for tn in turns:
        for e in tn["entries"] + tn["notes"]:
            if e["t"] not in ("say", "prompt", "other"):
                continue
            k = e.get("uuid")
            if not k:
                k = f"s:{e['ts']}:{anon[e['ts']]}"
                anon[e["ts"]] += 1
            seen[k] += 1
            if e["t"] == "say":
                out[id(e)] = k if seen[k] == 1 else f"{k}~{seen[k]}"
    return out


# ── 앞부분 ─────────────────────────────────────────────────────────────────

# 맥락 예산 안내 첫 문장(`context-budget-guard` 가 적게 하는 글) — 마침표까지, 없으면 그 줄 끝까지
_CTX_RE = re.compile(r"\A(?:\*\*)?이 세션은 (?:이미 )?맥락[^\n]{0,12}?\d+\s?K[^\n]*?(?:[.!?](?:\*\*)?(?=\s|$)|$)", re.M)
_HEAD_RE = re.compile(r"^#{1,6}\s+")
_TABLE_RULE_RE = re.compile(r"^\|?[\s:|-]+$")
_RULE_RE = re.compile(r"^([-*_])(?:\s*\1){2,}$")
_MARK_HEAD_RE = re.compile(r"^(?:>\s*)*(?:[-*+]\s+)?")
_CODE_RE = re.compile(r"`+([^`\n]+)`+")
_INLINE = ((re.compile(r"!?\[([^\]\n]*)\]\([^)\s]*\)"), r"\1"), (re.compile(r"\*\*([^*]+)\*\*"), r"\1"),
           (re.compile(r"\*([^*\n]+)\*"), r"\1"))


def _bare(line):
    """한 줄의 마크다운 기호를 벗긴다 — 코드 조각 안은 그대로 둔다."""
    parts = _CODE_RE.split(_MARK_HEAD_RE.sub("", line.strip()))
    codes = parts[1::2]
    s = "\x00".join(parts[::2])
    for rx, to in _INLINE:
        s = rx.sub(to, s)
    out = s.split("\x00")
    return "".join(a + b for a, b in zip(out, codes + [""])).strip()


def _blocks(text):
    """글 → `[(종류, 줄들)]` — p 문단 · head 제목 · table 표 · code 울타리."""
    out, cur, kind, fence = [], [], "p", ""

    def flush():
        if cur:
            out.append((kind, cur[:]))
            cur.clear()
    for line in text.split("\n"):
        s = line.strip()
        if fence:
            if s.startswith(fence):
                flush()
                fence = ""
            elif s:
                cur.append(s)
        elif s.startswith(("```", "~~~")):
            flush()
            kind, fence = "code", s[:3]
        elif not s or _RULE_RE.match(s):
            flush()
        elif _HEAD_RE.match(s):
            flush()
            out.append(("head", [_HEAD_RE.sub("", s)]))
        else:
            now = "table" if s.startswith("|") else "p"
            if now != kind:
                flush()
                kind = now
            cur.append(s)
    flush()
    return out


def plain(text, limit=PLAIN_MAX):
    """마크다운 기호를 벗긴 글 `limit` 자까지 — 맥락 안내 첫 문장은 빼고, 표는 칸의 글만 남긴다. 목록이 싣고 거르기가 찾는다."""
    out, n = [], 0
    for kind, lines in _blocks(_CTX_RE.sub("", (text or "").strip(), count=1)):
        if kind == "table":
            lines = [" ".join(filter(None, map(str.strip, x.strip("|").split("|")))) for x in lines if not _TABLE_RULE_RE.match(x)]
        for x in lines if kind == "code" else map(_bare, lines):
            if x:
                out.append(x)
                n += len(x) + 1
        if n > limit:
            break
    return "\n".join(out)[:limit]


def lead(text):
    """답의 앞부분 `(글, 더 있나)`(결정 10) — 첫 문단, `LEAD_MIN` 자보다 짧거나 제목으로 끝나면 다음 문단까지. 표는 「(표)」, 맥락 안내
    첫 문장은 뺀다. 마크다운 기호를 벗긴 글이고 문단은 줄바꿈으로 잇는다."""
    blocks = _blocks(_CTX_RE.sub("", (text or "").strip(), count=1))
    got, table = [], False
    for n, (kind, lines) in enumerate(blocks, 1):
        if kind == "table":
            got.append("(표)")
            table = True
        else:
            got.append(" ".join(x for x in (lines if kind == "code" else map(_bare, lines)) if x))
        if kind != "head" and len("\n".join(got)) >= LEAD_MIN:
            return "\n".join(got), table or n < len(blocks)
    return "\n".join(got), table


# ── 기록 읽기 ──────────────────────────────────────────────────────────────

# 도구 결과 user 행의 꼴 — 글 속의 같은 글자는 JSON 에서 따옴표가 `\"` 라 안 걸린다
_TOOL_RESULT_RE = re.compile(rb'"message":\{"role":"user","content":\[\{(?:"tool_use_id":"[^"\\]*",)?"type":"tool_result"')

_memo = collections.OrderedDict()     # (path, short, 배경 작업 있나, ended, skip) → ((mtime_ns, size), 묶음들)
_memo_lock = threading.Lock()


def _light_rows(path, size):
    """파일 `size` 앞의 행 — 도구 결과 user 행은 `transcript.turns` 가 항목을 만들지 않으니 풀지 않고 버린다(도구 항목의 결과 칸은 빈다)."""
    def lines(f):
        n = 0
        for line in f:
            n += len(line)
            if n > size:
                return
            if b'"tool_result"' not in line or not _TOOL_RESULT_RE.search(line):
                yield line
    with open(path, "rb") as f:
        return transcript._rows(lines(f))


def _copy(groups):
    return [dict(g, mids=list(g["mids"]), e=g["e"] and dict(g["e"]), held=g["held"] and dict(g["held"])) for g in groups]


def scan(path, *, short, bg_tail=0, ended=False, live=False, skip=frozenset()):
    """기록 파일 → `link` 의 묶음들. 못 읽으면 `[]`. 파일의 `(mtime_ns, size)` 가 같으면 메모리의 것을 준다(자리 `MEMO_MAX`, 열쇠마다 한 판).
    `live` 는 마지막 실(자라는 기록) — 그리기가 이미 든 `talkflow.read_rows` 의 행을 쓰고, 아니면 도구 결과 행을 뺀 가벼운 읽기를 한다."""
    try:
        st = os.stat(path)
    except OSError:
        return []
    key, ver = (path, short, bg_tail > 0, bool(ended), frozenset(skip)), (st.st_mtime_ns, st.st_size)
    with _memo_lock:
        hit = _memo.get(key)
        if hit is not None and hit[0] == ver:
            _memo.move_to_end(key)
            return _copy(hit[1])
    try:
        if live:
            import talkflow     # 순환을 피한다 — talkflow 가 sessionchat 을, sessionchat 이 이 모듈을 싣는다
            rows = talkflow.read_rows(path, since_ms=0, full=True)[0]
        else:
            rows = _light_rows(path, st.st_size)
    except OSError:
        return []
    groups = link(transcript.turns(rows), short=short, bg_tail=bg_tail, ended=ended, skip=skip)
    with _memo_lock:
        _memo[key] = (ver, groups)
        _memo.move_to_end(key)
        while len(_memo) > MEMO_MAX:
            _memo.popitem(last=False)
    return _copy(groups)


# ── 이슈 하나의 짝과 본 것 ──────────────────────────────────────────────────

def _person():
    """`pair_seen.person` — 지금 요청의 사람 번호, 개인 콘솔은 0(`keyuse.record` 와 같다)."""
    import auth
    return int(auth.acting_user() or 0)


def short_of(conn):
    """답으로 보지 않을 짧은 글의 글자 수(설정 `talk.pair_short`). 못 읽으면 공장값이다."""
    import auth
    import defaults
    try:
        return int(defaults.get(conn, "talk.pair_short", auth.acting_user()))
    except Exception:  # noqa: BLE001 — 설정을 못 읽어도 대화는 선다
        return defaults.spec("talk.pair_short").default


def settled(look, *, short, path, reg):
    """`look(배경 작업 수)` 가 주는 묶음들 — 배경 작업은 마지막 묶음의 판정이 거기서 갈릴 때만 센다(기록과 하위 기록을 더 읽는다). `reg` 는
    등록부 행, `{}` 는 끝난 세션, None 은 못 읽음이다(배경 작업이 없다고 하지 않는다)."""
    got = look(0)
    if not got or got[-1]["st"] not in ("ans", "none", "short") or got[-1]["e"] and len(got[-1]["e"]["text"]) > short:
        return got
    if reg is None:
        return look(1)
    import sessionchat                   # 끝난 세션은 끝을 못 본 작업이 있나를 본다 — 두고 끝났으면 「짧은 답」이다
    bg = sessionchat.bg_of(path, reg or {"started_at": 1})
    return look(1) if bg and bg["items"] else got


def rows_of(conn, iid):
    """이 대화의 내 글 행(보낸 차례)과 내 물음이 아닌 글 `{sid: 번호들}` — 앞은 `tracker.CHAT_MINE`(빼라는 글과 취소한 글을 이미 뺀다)에서
    질문 카드의 답과 한도 깨우기 글을 뺀 것이다. 뒤는 `link` 의 `skip` 이고 그 둘과 「이 글은 빼라」 글이다 — 셋은 앞 물음의 답 찾기를 끊지 않는다."""
    import sentact
    import sessionchat
    import tracker
    ids = tracker.talk_ids(conn, iid)
    rows = conn.execute(f"SELECT *, ({tracker.CHAT_MINE}) AS my FROM issue_session_chat WHERE issue_id IN ({','.join('?' * len(ids))})"
                        " ORDER BY created, id", ids)
    mine, cards = [], collections.defaultdict(set)
    for r in map(dict, rows):
        my = r.pop("my")
        if sessionchat.is_drop(r) or (my and (sentact.is_card_answer(r["text"]) or sessionchat.wake_acct(r["text"]) is not None)):
            cards[r["sid"]].add(r["mid"])
        elif my:
            mine.append(r)
    return mine, {sid: frozenset(mids) for sid, mids in cards.items()}


def _asks(rows):
    """내 글 가운데 답을 기다리는 글 — 안 간 글, 읽힌 뒤 거둔 글, 다시 보낸 글의 옛 글을 뺀다."""
    again = {r["resend_of"] for r in rows if r["resend_of"] is not None}
    return [r for r in rows if r["state"] not in _UNASKED and r["fate"] not in _TAKEN_BACK and r["id"] not in again]


class Book:
    """한 이슈의 내 글마다 짝을 답한다 — 기록은 묻는 글의 회차만, 한 번씩 읽는다. **아무것도 쓰지 않는다.**

    `threads` 는 `talkflow.threads`, `registry` 는 등록부 행(None 은 못 읽음 — 세션이 끝났다고도, 배경 작업이 없다고도 하지 않는다).
    짝은 dict 다: `mids`(이 이슈의 내 글만) · `sid`(그 회차) · `st` · `e`(답 항목, 없으면 None) · `at`(지역 시각, 없으면 "") · `akey` · `key`(`<st>:<akey>`) ·
    `held`(항목 또는 None) · `between` · `after` · `seen`. 같은 묶음의 글은 같은 dict 를 받는다."""

    def __init__(self, conn, iid, threads, *, registry, short=None):
        import tracker
        self.rows, self.cards = rows_of(conn, iid)
        self.asks = _asks(self.rows)
        self.by_mid = {r["mid"]: r for r in self.asks}
        self.registry = registry
        self.last_path = threads[-1]["path"] if threads else None
        self.threads = {}                # 글은 그 sid 의 첫 실에 선다(`talkmine._keys` 와 같다)
        for t in threads:
            if t["sid"]:
                self.threads.setdefault(t["sid"], t)
        self.newest = max((r["created"] for r in self.rows), default="")       # 못 간 글도 사람이 그때 화면 앞에 있었다는 뜻이다
        self.short, self.marks, self.base, self._pairs = short, {}, 0, {}
        if self.asks:
            self.short = short_of(conn) if short is None else short
            ids = tracker.talk_ids(conn, iid)
            for mid, key in conn.execute("SELECT mid, key FROM pair_seen WHERE mid='' OR (person=? AND issue_id IN"
                                         f" ({','.join('?' * len(ids))}))", (_person(), *ids)):
                if mid:
                    self.marks[mid] = key
                elif key.isdecimal():
                    self.base = int(key)

    def pair(self, mid):
        """그 글의 짝 — 답을 기다리는 내 글이 아니거나, 흐름에 안 서는 회차(기록이 지워짐, 남과 나눔)의 글이면 None."""
        r = self.by_mid.get(mid)
        if r is None:
            return None
        if r["sid"] not in self._pairs:
            self._pairs[r["sid"]] = self._read(r["sid"])
        return self._pairs[r["sid"]].get(mid)

    def _read(self, sid):
        """그 회차의 {mid: 짝}."""
        import talkflow
        rows = [r for r in self.asks if r["sid"] == sid]
        t = self.threads.get(sid)
        if t is None:                    # 받을 세션이 아직 안 정해진 글(넘기는 중, 이어 띄우는 중) — 보낸 세션을 못 찾는 옛 글은 모른다
            return self._waiting([r for r in rows if r["state"] != "sent"], "wait")
        if not (talkflow.drawable(t) or talkflow.unwritten(t)):
            return {}
        ended = self._reg(t) == {}
        out = {}
        for g in self._scan(t, ended) if t["path"] else []:
            mids = [m for m in g["mids"] if m in self.by_mid]
            if mids:
                out.update(dict.fromkeys(mids, self._shape(mids, **{k: g[k] for k in ("st", "e", "akey", "held", "between", "after")})))
        left = [r for r in rows if r["mid"] not in out]
        gone = [r for r in left if ended and r["state"] == "sent" and not talkflow.unwritten(t)]     # 끝난 세션이 안 읽은 글은 읽히지 않는다
        return {**out, **self._waiting(gone, "none"), **self._waiting([r for r in left if r not in gone], "wait")}

    def _reg(self, t):
        import sessionchat
        return sessionchat._reg_of(self.registry, t["sid"], t["bg"])

    def _scan(self, t, ended):
        """그 회차의 묶음들."""
        kw = {"short": self.short, "ended": ended, "live": t["path"] == self.last_path, "skip": self.cards.get(t["sid"], frozenset())}
        return settled(lambda n: scan(t["path"], bg_tail=n, **kw), short=self.short, path=t["path"], reg=self._reg(t))

    def _waiting(self, rows, st):
        mids = [r["mid"] for r in rows]
        return dict.fromkeys(mids, self._shape(mids, st=st)) if mids else {}

    def _shape(self, mids, *, st, e=None, akey="", held=None, between=False, after=0):
        import timeline
        p = {"mids": mids, "sid": self.by_mid[mids[-1]]["sid"], "st": st, "e": e, "at": timeline.norm(e["ts"]) if e else "", "akey": akey, "key": f"{st}:{akey}",
             "held": held, "between": between, "after": after}
        p["seen"] = (self.by_mid[mids[-1]]["id"] <= self.base or bool(p["at"]) and self.newest > p["at"]
                     or any(self.marks.get(m) == p["key"] for m in mids))
        return p

    def older(self, p):
        """`p` 앞의 안 본 답 수. 마지막 내 글보다 먼저 온 답은 본 것이라, 그 뒤로 안 바뀐 기록은 안 읽는다."""
        since, stale, got = transcript._local_epoch(self.newest) or 0, {}, []
        for r in self.asks:
            if r["id"] <= self.base or r["mid"] in p["mids"]:
                continue
            t = self.threads.get(r["sid"])
            if t is None or not t["path"]:
                continue
            if r["sid"] not in stale:
                try:
                    stale[r["sid"]] = os.stat(t["path"]).st_mtime < since
                except OSError:
                    stale[r["sid"]] = True
            q = None if stale[r["sid"]] else self.pair(r["mid"])
            if q is not None and q is not p and q["e"] and not q["seen"] and not any(q is x for x in got):
                got.append(q)
        return len(got)


def held_of(p):
    """「답일 수 있는 글」 앞에 한 짧은 글 `{"at", "text"}` — 한 줄로 편 글이다. 없으면 None."""
    import timeline
    e = p["held"]
    return e and {"at": timeline.norm(e["ts"]), "text": plain(e["text"]).replace("\n", " ")}


def html_of(p):
    """답 전문의 HTML, 없으면 "" — 코드 칠과 링크가 흐름의 그 글과 같다."""
    import mdrender
    import talkhl
    import textlinks
    with textlinks.by_session(p["sid"]):
        return mdrender.md_html(p["e"]["text"], fence=talkhl.fence) if p["e"] else ""


class Joiner:
    """흐름 줄의 이음 — 대화 하나를 그릴 때 한 번 짓고 실마다 `join` 을 부른다. 내 글과 `skip` 의 고르기가 `Book` 과 같아 목록·흐름 끝의 짝과
    같은 답을 가리킨다. 기록은 읽지 않는다 — 그리기가 지은 턴을 받는다."""

    def __init__(self, conn, iid):
        rows, self.cards = rows_of(conn, iid)
        self.asks = {r["mid"] for r in _asks(rows)}
        self.short = short_of(conn) if self.asks else 0

    def join(self, turns, *, sid, path, reg):
        """턴들 → 답 있는 묶음들 `[(답 항목, 내 글 번호들, 상태, 사이에 다른 글이 있나)]`. `reg` 는 `settled` 와 같다."""
        if not self.asks:
            return []
        kw = {"short": self.short, "ended": reg == {}, "skip": self.cards.get(sid, frozenset())}
        got = settled(lambda n: link(turns, bg_tail=n, **kw), short=self.short, path=path, reg=reg)
        out = [(g["e"], [m for m in g["mids"] if m in self.asks], g["st"], g["between"]) for g in got if g["e"]]
        return [x for x in out if x[1]]


def stamp(conn, iid, ids):
    """흐름 도장의 짝 몫 — 이 대화의 본 것(수·마지막 때·글마다의 열쇠)과 두 설정. 열쇠까지 드는 까닭은 `at` 이 초까지라 같은 초에 두 번 바뀌면
    수와 때가 그대로여서다. `ids` 는 `tracker.talk_ids` 다."""
    import auth
    import defaults
    rows = [tuple(r) for r in conn.execute(f"SELECT mid, key, at FROM pair_seen WHERE person=? AND issue_id IN ({','.join('?' * len(ids))})"
                                           " ORDER BY mid", (_person(), *ids))]
    try:
        way = defaults.get(conn, "talk.pair", auth.acting_user())
    except Exception:  # noqa: BLE001 — 설정을 못 읽어도 대화는 선다
        way = defaults.spec("talk.pair").default
    return len(rows), max((r[2] for r in rows), default=""), rows, way, short_of(conn)


def files_only(files):
    """글 없이 보낸 글의 이름 — `web/talkmine.js` `emptyLabel` 과 같은 말이다. `files` 는 그림인가의 목록."""
    img, etc = sum(map(bool, files)), sum(not x for x in files)
    bits = ([f"그림 {img}장"] if img else []) + ([f"파일 {etc}개"] if etc else [])
    return " · ".join(bits) + "만 보냄" if bits else "파일만 보냄"


def last(conn, iid, threads, *, registry, short=None):
    """흐름 끝의 짝 — 마지막 내 글이 든 묶음, 없으면 None(내 글이 없거나 그 회차의 기록이 없다). **아무것도 쓰지 않는다.**

    `{"mids", "texts", "asked", "st", "key", "akey", "at", "lead", "more", "html", "held", "after", "between", "seen", "older"}` — `texts` 는 `mids` 와 같은
    차례, `asked` 는 마지막 글을 보낸 때, `at` 은 답의 때다(둘 다 지역 `YYYY-MM-DDTHH:MM:SS`). `lead`·`more` 는 앞부분과 더 있나, `html` 은 전문,
    `held` 는 `held_of`, `older` 는 앞의 안 본 답 수다. 답이 없으면 `akey`·`at`·`lead`·`html` 이 빈 글이다. `render_flow` 와 `talkmine.render` 가 같은
    `threads`·`registry` 로 부르면 같은 값이다."""
    book = Book(conn, iid, threads, registry=registry, short=short)
    p = book.pair(book.asks[-1]["mid"]) if book.asks else None
    if p is None:
        return None
    rows = [book.by_mid[m] for m in p["mids"]]
    head, more = lead(p["e"]["text"]) if p["e"] else ("", False)
    return {"mids": list(p["mids"]), "texts": _texts(conn, iid, rows), "asked": rows[-1]["created"], "st": p["st"], "key": p["key"],
            "akey": p["akey"], "at": p["at"], "lead": head, "more": more, "html": html_of(p), "held": held_of(p), "after": p["after"],
            "between": p["between"], "seen": p["seen"], "older": book.older(p)}


def _texts(conn, iid, rows):
    """글마다의 글 — 첨부만 보낸 글은 `files_only` 의 이름."""
    import sessionchat
    bare = [r for r in rows if not (r["text"] or "").strip()]
    files = sessionchat.chat_files(conn, iid, bare) if bare else {}

    def only(r):
        return files_only([files[int(f)][1] for f in (r["fids"] or "").split(",") if f.isdecimal() and int(f) in files])
    return [r["text"] if (r["text"] or "").strip() else only(r) for r in rows]


def last_mid(conn, iid):
    """마지막 내 글의 번호 — 알림이 그 글의 짝으로 여는 주소에 쓴다(`notify`). 없으면 ""."""
    rows = _asks(rows_of(conn, iid)[0])
    return rows[-1]["mid"] if rows else ""


def mark_seen(conn, iid, mid, key):
    """POST …/talk/pair-seen — 이 사람이 그 글의 답을 봤다고 적는다 → (코드, 응답). `key` 는 본 때의 `<st>:<akey>` 다. 이 대화의 글이 아니면
    404, 열쇠 꼴이 아니면 400."""
    import tracker
    ids = tracker.talk_ids(conn, iid)
    if not mid or conn.execute(f"SELECT 1 FROM issue_session_chat WHERE mid=? AND issue_id IN ({','.join('?' * len(ids))})",
                               (mid, *ids)).fetchone() is None:
        return 404, {"error": "이 대화의 글이 아니다"}
    if not _KEY_RE.fullmatch(key or ""):
        return 400, {"error": "key 꼴이 아니다"}
    with conn:
        conn.execute("INSERT INTO pair_seen(mid, person, key, issue_id, at) VALUES(?,?,?,?,?)"
                     " ON CONFLICT(mid, person) DO UPDATE SET key=excluded.key, at=excluded.at",
                     (mid, _person(), key, int(iid), tracker._now()))
    return 200, {"ok": True}
