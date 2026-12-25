"""대화 기록 하나에서 나오는 사실(이슈 #20676 판 3) — 지금 줄, 막혀 쉬는 까닭, 대화 줄 수, 지난 카드와 호출을 한 번에 뽑는다.

작업자 PC 와 관제소가 같은 함수를 쓴다. 뽑은 답은 순수한 JSON 값이라 PC 사이를 그대로 오간다. 기록의 줄만 보고 정해지는 것만 둔다 —
등록부, 트래커, 지금 시각을 보는 판정은 넣지 않는다. 트래커 DB 가 없는 PC 에서도 실리므로 `tracker`·`sessionlist`·`sessionchat`·
`statusbar` 를 싣지 않는다(그물 `tests/test_sessfacts.py`).

기록은 뒤에 붙기만 하므로 늘어난 몫만 읽는다. 도는 턴에 도구 호출과 결과가 붙은 것이면 꼬리의 답도 그것만으로 잇고
(`transcript.tail_next`), 못 이으면 꼬리 512KB 를 다시 읽는다. 줄었거나 다시 쓰였으면 처음부터 읽는다. 다시 쓰였는지는 앞 답의 끝
4096바이트가 그 자리에 그대로인지로 본다 — 가운데만 바뀌고 그 끝이 그대로인 기록은 못 알아보고 옛 답에 이어 읽는다. 읽는 사이 줄거나 다시
쓰인 기록은 못 읽은 것(None)이다. 그때도 끝 4096바이트가 그대로면 못 알아본다.

콘솔의 화면들은 `get` 으로 묻는다 — 산 세션의 사실을 기록 자리마다 기억해, 안 바뀐 기록은 열지 않는다. 처음 물으면 통째로 한 번 읽으므로
끝난 회차에는 쓰지 않는다(`tailfacts` 가 꼬리만 읽는다).
"""
import contextlib
import hashlib
import json
import os
import stat
import threading
import time

import mirror
import stuck
import transcript

EDGE = 4096                      # 이어 읽어도 되는지 볼 때 견주는 앞 답의 끝 바이트 수


def _fingerprint():
    h = hashlib.sha1()
    try:
        for path in (transcript.__file__, stuck.__file__, stuck.asktext.__file__, __file__):
            with open(path, "rb") as f:
                h.update(f.read())
    except OSError:
        return ""                # 못 재면 앞서 뽑은 것도 남이 뽑은 것도 안 쓴다
    return h.hexdigest()


# 실릴 때 잰다 — 나중에 재면 배포가 그새 바꿔 둔 새 파일의 지문을 옛 코드의 답에 찍는다
VERSION = _fingerprint()


def ours(facts):
    """이 코드가 뽑은 사실인가 — 아니면 판정이 다를 수 있어 안 쓴다."""
    return bool(VERSION and facts) and facts.get("v") == VERSION


def tail_of(facts):
    """`transcript.now_of`·`block_of` 가 받는 `TailState`."""
    return transcript.TailState.from_json(facts["tail"])


def stuck_of(facts):
    """`stuck.read` 의 답(`stuck.Read`). `stuck=True` 로 뽑은 사실에만 있다."""
    want, peer, issue = facts["stuck"]
    return stuck.Read(want, None if peer is None else stuck.Peer(*peer), issue)


@contextlib.contextmanager
def _open(path):
    """기록 파일과 그 stat — 파일일 수 없는 자리(빈 값, NUL 이 든 글)도 `OSError` 다. 끝 칸은 보통 파일만 연다: FIFO 를 그냥 열면 멈추고,
    심링크는 딴 자리를 읽힌다. 가는 길의 폴더는 심링크여도 된다."""
    try:
        f = open(path or "", "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK))
    except ValueError as e:
        raise OSError(str(e)) from e
    with f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise OSError("보통 파일이 아니다")
        yield f, st


def _whole(data, n):
    """읽은 바이트가 재어 둔 만큼인가 보고 그대로 낸다 — 모자라면 읽는 사이 줄어든 기록이다."""
    if len(data) != n:
        raise OSError("읽는 사이 기록이 줄었다")
    return data


def _read(f, at, end):
    f.seek(at)
    return _whole(f.read(end - at), end - at)


def _edge(f, size):
    """`size` 앞 바이트의 지문. 파일 객체가 앞서 읽어 둔 것이 아니라 지금 파일을 읽는다."""
    n = min(size, EDGE)
    return hashlib.sha1(_whole(os.pread(f.fileno(), n, size - n), n)).hexdigest()


def _lines(f, at, size):
    """`at` 부터 `size` 까지의 줄과 그 줄의 끝 위치 — 마지막은 쓰는 중인 줄일 수 있다."""
    f.seek(at)
    while at < size:
        line = f.readline(size - at)
        if not line.endswith(b"\n"):
            _whole(line, size - at)
        at += len(line)
        yield line, at


def _count(f, at, tool, size):
    """늘어난 대화 줄 수(`transcript.talk_lines`) → (수, 읽은 곳, 도구 묶음이 열렸나). 줄바꿈이 없는 마지막 줄은 다음에 읽는다."""
    n = 0
    for line, end in _lines(f, at, size):
        if not line.endswith(b"\n"):
            break
        more, tool = transcript.talk_lines(transcript._rows([line]), tool)
        n, at = n + more, end
    return n, at, tool


def _scan(f, got, at, size):
    """`transcript.scan` 의 답을 이어 짓는다 → (답, 읽은 곳). 줄바꿈이 없는 마지막 줄도 온전한 JSON 이면 읽는다 — `scan` 이 그렇다.
    그 줄에 줄바꿈 말고 딴 글이 이어졌으면 앞서 센 줄이 아니니 처음부터 읽는다."""
    if at and at < size and b"\n" not in _read(f, at - 1, at + 1):
        got, at = None, 0

    def texts():
        nonlocal at
        for line, end in _lines(f, at, size):
            text = line.decode("utf-8", "replace")
            if not line.endswith(b"\n") and not _is_row(text):
                return
            at = end
            yield text
    got = transcript.scan_more(got, texts())
    return got, at


def _is_row(text):
    try:
        return isinstance(json.loads(text), dict)
    except (ValueError, RecursionError):
        return False


def _tail(f, size):
    """꼬리의 줄(`transcript.tail_upto` 와 같은 줄)과 줄마다의 파일 안 위치."""
    start = max(size - transcript.TAIL_BYTES, 0)
    lines = _read(f, start, size).split(b"\n")
    if start:
        start += len(lines.pop(0)) + 1
    return _placed(lines, start)


def _placed(lines, at):
    rows, ats = [], []
    for line in lines:
        got = transcript._rows([line])
        rows += got
        ats += [at] * len(got)
        at += len(line) + 1
    return rows, ats


def _next(f, prev, size):
    """앞 답에 붙은 줄만 읽어 이은 `(줄, 꼬리의 답, 자리)`, 꼬리를 다시 읽어야 하면 None. 줄이 다 쓰인 자리에서만 잇는다."""
    was = prev["stamp"][1]
    if prev["marks"] is None or prev["lines_at"] != was or size - was > transcript.TAIL_BYTES // 2:
        return None
    data = _read(f, was, size)
    if data and not data.endswith(b"\n"):
        return None
    rows, ats = _placed(data.split(b"\n"), was)
    got = transcript.tail_next(tail_of(prev), prev["marks"], rows, ats)
    if got is None or size > transcript.TAIL_BYTES and min(got[1].values(), default=size) <= size - transcript.TAIL_BYTES:
        return None
    return rows, *got


def _quiet(rows):
    """턴을 끝낸 글(`stuck.say`)이 없다는 것이 이 줄들만으로 정해지나 — 마지막이 도구 호출이나 받은 글이다."""
    for r in reversed(rows):
        talk, uses, said = transcript._shape(r)
        if talk:
            if r["type"] == "user" or uses and not said:
                return True
            if said:
                return False
    return False


def compute(path, prev=None, *, scan=True, stuck=True):
    """기록 파일의 사실(dict, 순수한 JSON 값), 못 읽었거나 읽는 사이 줄거나 다시 쓰였으면 None.

    - `v` 뽑은 코드의 지문(`VERSION`), `stamp` `[수정 시각 ns, 크기]` — 읽기 앞에 잰 것이고 그 크기까지만 읽는다.
    - `tail` `TailState.to_json()`(`tail_of` 로 되살린다), `marks` 는 그 답이 기대는 줄의 자리(`transcript.tail_marks`).
    - `stuck` `[want, peer, issue]`(`stuck_of`).
    - `lines` 대화 줄 수, `lines_at`·`lines_tool` 은 어디까지 읽었고 거기서 도구 묶음이 열려 있었나.
    - `scan` `transcript.scan` 의 답, `scan_at` 은 어디까지 읽었나.
    - `edge` 읽은 끝 바이트의 지문 — 다음에 이어 읽어도 되는지 본다.

    `prev` 는 앞서 뽑은 답이다(고치지 않는다). `scan=False` 면 `scan` 과 `scan_at` 을 앞 답 그대로 두고, 앞 답이 없으면 None 이다.
    `stuck=False` 면 꼬리를 다시 읽지 않고는 모를 때 `stuck` 이 None 이다."""
    try:
        with _open(path) as (f, st):
            size = st.st_size
            edge = _edge(f, size)            # 앞 답과 견주기 앞에 잰다 — 뒤에 재면 견준 뒤 다시 쓰인 것을 놓친다
            if not (ours(prev) and prev["stamp"][1] <= size and _edge(f, prev["stamp"][1]) == prev["edge"]):
                prev = None
            was = prev or {"lines": 0, "lines_at": 0, "lines_tool": False, "scan": None, "scan_at": None}
            more = prev and _next(f, prev, size)
            read = None
            if more:
                rows, tail, marks = more
                read = prev["stuck"] if not rows else ["", None, None] if _quiet(rows) else None
            if not more or stuck and read is None:
                rows, ats = _tail(f, size)
                tail = transcript.tail_state(rows)
                marks = transcript.tail_marks(tail, rows, ats)
                read = _stuck(rows) if stuck else None
                n, lines_at, tool = _count(f, was["lines_at"], was["lines_tool"], size)
            else:
                (n, tool), lines_at = transcript.talk_lines(rows, was["lines_tool"]), size
            got, scan_at = _scan(f, was["scan"], was["scan_at"] or 0, size) if scan else (was["scan"], was["scan_at"])
            if _edge(f, size) != edge:
                return None
    except OSError:
        return None
    return {"v": VERSION, "stamp": [st.st_mtime_ns, size], "edge": edge, "tail": tail.to_json(), "marks": marks, "stuck": read,
            "lines": was["lines"] + n, "lines_at": lines_at, "lines_tool": tool, "scan": got, "scan_at": scan_at}


def _stuck(rows):
    try:
        r = stuck.read(rows)
    except (AttributeError, TypeError):      # `stuck` 은 깨진 줄을 견디지 않는다
        r = stuck.read([r for r in rows if transcript.well_formed(r)])
    return [r.want, None if r.peer is None else list(r.peer), r.issue]


# ── 산 세션의 기억 ──

KEEP_S = 600                     # 이만큼 안 물은 기록은 잊는다 — 끝난 세션이다
SENT_LAG_S = 5                   # 다른 PC 가 보낸 사실이 거울의 기록과 이만큼까지 어긋나도 쓴다
MAX = 512                        # 그래도 이보다 많이 들지 않는다


class _Held:
    __slots__ = ("lock", "facts", "used")

    def __init__(self):
        self.lock, self.facts, self.used = threading.Lock(), None, 0.0


_LOCK = threading.Lock()         # `_MEMO` 와 `_SWEPT` 만 지킨다 — 기록을 읽는 동안 쥐지 않는다
_MEMO = {}                       # 기록 자리 → `_Held`
_SWEPT = [0.0]                   # 마지막으로 비운 때(monotonic)


def _held(path):
    now = time.monotonic()
    with _LOCK:
        if now - _SWEPT[0] > KEEP_S / 10:
            _SWEPT[0] = now
            for p in [p for p, h in _MEMO.items() if now - h.used > KEEP_S]:
                del _MEMO[p]
        held = _MEMO.get(path)
        if held is None:
            if len(_MEMO) >= MAX:
                del _MEMO[min(_MEMO, key=lambda p: _MEMO[p].used)]
            held = _MEMO[path] = _Held()
        held.used = now
    return held


def _serves(facts, st, lag_s, scan, stuck):
    """쥔 사실이 지금 물음의 답이 되나 — `st` 는 기록의 `os.stat`."""
    if facts is None or scan and facts["scan_at"] != facts["stamp"][1] or stuck and facts["stuck"] is None:
        return False
    mtime, size = facts["stamp"]
    return (mtime, size) == (st.st_mtime_ns, st.st_size) or size <= st.st_size and 0 <= st.st_mtime_ns - mtime < lag_s * 1e9


def _sound(facts):
    """작업자가 올린 사실이 이 코드가 뽑은 것이고 꼴이 맞나."""
    if not ours(facts):
        return False
    try:
        (mtime, size), marks = facts["stamp"], facts["marks"]
        tail_of(facts)
        if facts["stuck"] is not None:
            stuck_of(facts)
        return (all(type(n) is int for n in (mtime, size, facts["lines"], facts["lines_at"])) and type(facts["lines_tool"]) is bool
                and type(facts["edge"]) is str and type(facts["scan_at"]) in (int, type(None)) and type(marks) in (dict, type(None))
                and type(facts["scan"]) in (dict, type(None)))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def _sent(path):
    """거울 안의 기록(`<거울>/<PC>/projects/<프로젝트>/<sid>.jsonl`)이면 그 PC 가 뽑아 보낸 사실, 없거나 못 쓸 것이면 None."""
    top = mirror.root() + os.sep
    parts = path[len(top):].split(os.sep) if path.startswith(top) else ()
    if len(parts) != 4 or parts[1] != "projects" or not parts[3].endswith(".jsonl"):
        return None
    got = mirror.facts(parts[0], parts[3][:-6])
    return got if got is not None and _sound(got) else None


def _near(facts, st):
    """보내온 사실이 거울의 기록과 `SENT_LAG_S` 안으로 어긋나나 — 사실과 기록은 따로 온다. 기록보다 앞선 사실은 그대로 쓰고, 뒤진 사실은
    기록이 방금 온 동안만 쓴다: 더 안 오는 기록에 뒤진 사실은 마지막 줄을 영영 못 본 답이다. 방금인지는 이 PC 의 시계로 잰 때(ctime)로 본다."""
    mtime, size = facts["stamp"]
    ahead = mtime - st.st_mtime_ns
    if ahead == 0 and size == st.st_size:
        return True
    if abs(ahead) >= SENT_LAG_S * 1e9:
        return False
    if ahead >= 0 and size >= st.st_size:
        return True
    return ahead <= 0 and size <= st.st_size and time.time() - st.st_ctime < SENT_LAG_S


def get(path, *, lag_s=0.0, scan=False, stuck=False):
    """산 세션의 기록에서 나온 사실(`compute` 의 답 — 여럿이 함께 쥐니 고치지 마라), 못 읽었으면 None. 기록이 안 바뀌었으면 열지 않는다.
    `scan`·`stuck` 을 켜지 않으면 그 칸은 묵었거나 None 이다. `lag_s` 초 안으로 늦은 사실은 그대로 낸다. 거울의 기록이면 그 PC 가 보낸
    사실을 먼저 쓰고(`_near`), 못 쓰면 여기서 뽑는다 — 같은 함수라 답이 같다.

    같은 기록을 여러 스레드가 함께 물으면 하나만 읽고 나머지는 그 답을 받는다."""
    if not path:
        return None
    held = _held(path)
    with held.lock:
        try:
            st = os.stat(path)
        except (OSError, ValueError):
            held.facts = None
            return None
        if not _serves(held.facts, st, lag_s, scan, stuck):
            prev, sent = held.facts, _sent(path)
            if sent and (prev is None or prev["stamp"][1] > st.st_size or prev["stamp"][1] <= sent["stamp"][1]):
                full = not (scan and sent["scan_at"] != sent["stamp"][1] or stuck and sent["stuck"] is None)
                near = full and _near(sent, st)
                if sent["stamp"][1] <= st.st_size:       # 기록보다 앞선 사실은 이어 읽을 바탕이 못 된다
                    held.facts = prev = sent
                if near:
                    return sent
            got = compute(path, prev, scan=scan, stuck=stuck)
            if got is None:
                return None              # 잠깐 못 읽은 것이다 — 쥔 답은 다음에 이어 읽을 바탕으로 둔다
            held.facts = got
        return held.facts
