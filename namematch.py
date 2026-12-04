"""이름 매처 — IntelliJ MinusculeMatcher 꼴(이슈 #1409 T1, 설계 4.3, UX 결정 12·49·51·53·54).

순수 함수만 둔다(입출력 없음). 이름 색인(`nameindex`)이 항목마다 `mask`·`heads`·소문자
이름을 미리 계산해 `match(..., low=, heads=)` 로 넘긴다 — 글쇠마다 수만 번 불린다.

등급(결정 12 ④, `match` 의 첫 값):
  0 같음 · 1 앞머리 · 2 낱말 머리 잇기(이름 첫머리부터) · 3 낱말 머리 포함(다른 머리에서)
  · 4 낱말 속 · 5 경로만 · 6 한두 글자 다름(`fuzzy` 몫, 이름 결과가 0일 때만 — 결정 49)
`gap` 은 낱말 머리 잇기에서 건너뛴 낱말 머리 수(결정 12 ⑤ — IntelliJ `matchingDegree` 자리).

낱말 머리: 첫 글자, 구분자(`-_./ :#` 와 공백) 다음, 소문자·숫자 뒤의 대문자, 대문자 줄의
마지막 대문자(뒤가 소문자 — `XMLHttp` 의 H), 숫자 줄의 첫 숫자.
질의 안쪽(첫 글자 뒤)의 대문자는 이름의 낱말 머리나 이름 쪽 대문자에만 맞는다(결정 54) —
`CSES` 는 `clearSession` 에 안 맞고, 약어 이름 `SMSCHandler` 에는 맞는다.
"""
import re
from bisect import bisect_left

_SEP = "-_./ :#\t"
_SEP_RUN = re.compile(r"[-_./ :#\s]+")
_HEAD = re.compile(
    r"(?<=[-_./ :#\s])(?=[^-_./ :#\s])"      # 구분자 다음
    r"|(?<=[^A-Z])(?=[A-Z])"                  # 대문자 아닌 글자 뒤의 대문자
    r"|(?<=[A-Z])(?=[A-Z][a-z])"              # 대문자 줄의 끝(뒤가 소문자)
    r"|(?<=[^0-9])(?=[0-9])")                 # 숫자 줄 시작
_LINE = re.compile(r"^(.+?)(?::|#L)(\d+)$")

GRADE_PATH = 5
GRADE_TYPO = 6


def mask(s):
    """글자 집합 비트 — a-z 0~25, 0-9 26~35, 그 밖의 글자(한글 등)는 36~62 에 해시.
    `mask(q) & mask(name) == mask(q)` 가 아니면 `name` 은 `q` 에 맞을 수 없다(거짓 음성 없음).
    ASCII 구두점·공백은 넣지 않는다."""
    m = 0
    for c in s.lower():
        o = ord(c)
        if 97 <= o <= 122:
            m |= 1 << (o - 97)
        elif 48 <= o <= 57:
            m |= 1 << (o - 22)
        elif o > 127 and not c.isspace():
            m |= 1 << (36 + o % 27)
    return m


def heads(name):
    """낱말 머리 자리(오름차순 튜플). 0 은 늘 든다(빈 이름 제외)."""
    if not name:
        return ()
    return (0,) + tuple(m.start() for m in _HEAD.finditer(name) if m.start())


_heads = heads


class NameQuery:
    """`parse` 의 결과. 공개 칸은 `words`·`glob`·`line`·`raw` 넷이다."""
    __slots__ = ("words", "glob", "line", "raw", "_specs", "_joined", "_fz")

    def __init__(self, words, glob, line, raw):
        self.words = words
        self.glob = glob
        self.line = line
        self.raw = raw
        specs = []
        for w in words:
            ql = w.lower()
            if "*" in w:
                pieces = [p for p in ql.split("*") if p]
                if not pieces:
                    continue            # `*` 만인 낱말은 조건이 없다
                rx = re.compile("(" + ").*?(".join(re.escape(p) for p in pieces) + ")", re.S)
                specs.append(("g", ql, rx, not w.startswith("*"), not w.endswith("*")))
            elif "/" in w:
                specs.append(("p", ql))
            else:
                caps = frozenset(i for i in range(1, len(w)) if "A" <= w[i] <= "Z")
                specs.append(("w", ql, caps))
        self._specs = tuple(specs)
        plain = [s[1] for s in specs if s[0] == "w"]
        self._joined = " ".join(plain) if len(plain) == len(specs) and len(plain) > 1 else None
        self._fz = None if glob else " ".join(w.lower() for w in words)

    def __repr__(self):
        return f"NameQuery(words={self.words!r}, glob={self.glob!r}, line={self.line!r}, raw={self.raw!r})"


def parse(q):
    """질의 → `NameQuery`. 공백으로만 낱말을 가른다(`-_./:` 가 든 덩어리는 그대로 — 설계 4.3).
    마지막 낱말 끝의 `:줄`·`#L줄` 은 떼어 `line`(결정 51). `*` 가 있으면 `glob`(B11)."""
    raw = q if isinstance(q, str) else str(q or "")
    words = raw.split()
    line = None
    if words:
        m = _LINE.match(words[-1])
        if m:
            words[-1] = m.group(1)
            line = int(m.group(2))
    return NameQuery(tuple(words), any("*" in w for w in words), line, raw)


# ---------------------------------------------------------------- 낱말 하나 맞추기

def _caps_ok(caps, qi0, p0, n, name, hset):
    """질의 [qi0, qi0+n) 을 이름 [p0, p0+n) 에 그대로 맞출 때 결정 54 를 지키나."""
    for i in caps:
        if qi0 <= i < qi0 + n:
            p = p0 + i - qi0
            if p not in hset and not name[p].isupper():
                return False
    return True


def _chain(ql, caps, nl, name, hl, hset, p0, memo):
    """질의 전체를 `p0` 에서 여는 조각 잇기로 맞춘다. 둘째 조각부터는 낱말 머리에서만 연다.
    → (gap, spans) 가운데 gap 최소, 못 맞추면 None."""
    nq, nn = len(ql), len(nl)

    def go(qi, p):
        key = (qi, p)
        if key in memo:
            return memo[key]
        # 이 조각을 얼마나 늘일 수 있나(결정 54: 안쪽 대문자는 머리·대문자 자리에만)
        L = 0
        while qi + L < nq and p + L < nn and nl[p + L] == ql[qi + L]:
            if L and (qi + L) in caps and (p + L) not in hset and not name[p + L].isupper():
                break
            L += 1
        best = None
        for k in range(L, 0, -1):
            if qi + k == nq:
                best = (0, ((p, p + k),))
                break
            c = ql[qi + k]
            lo = bisect_left(hl, p + k)
            for j in range(lo, len(hl)):
                s = hl[j]
                if nl[s] != c:
                    continue
                r = go(qi + k, s)
                if r is not None:
                    g = r[0] + (j - lo)
                    if best is None or g < best[0]:
                        best = (g, ((p, p + k),) + r[1])
                        if g == 0:
                            break
            if best is not None and best[0] == 0:
                break
        memo[key] = best
        return best

    return go(0, p0)


def _subseq(ql, nl):
    """C 수준 `find` 로 부분수열인지 먼저 본다(대부분의 낙방을 싸게 거른다)."""
    p = 0
    f = nl.find
    for c in ql:
        p = f(c, p)
        if p < 0:
            return False
        p += 1
    return True


def _word(spec, name, nl, hl):
    """낱말 하나 → (grade, gap, spans) 또는 None. 경로 등급은 호출자가 본다."""
    _k, ql, caps = spec
    n = len(ql)
    if nl == ql:
        return (0, 0, ((0, n),))
    if not _subseq(ql, nl):
        return None
    hset = set(hl)
    if nl.startswith(ql) and (not caps or _caps_ok(caps, 0, 0, n, name, hset)):
        return (1, 0, ((0, n),))
    memo = {}
    c0 = ql[0]
    # 2: 이름 첫머리부터 낱말 머리 잇기
    if nl[0] == c0:
        r = _chain(ql, caps, nl, name, hl, hset, 0, memo)
        if r is not None:
            return (2, r[0], r[1])
    # 3: 다른 낱말 머리에서 — 그대로 포함(gap 0)이 먼저, 아니면 잇기
    best = None
    for s in hl[1:]:
        if nl[s] != c0:
            continue
        if nl.startswith(ql, s) and _caps_ok(caps, 0, s, n, name, hset):
            return (3, 0, ((s, s + n),))
        r = _chain(ql, caps, nl, name, hl, hset, s, memo)
        if r is not None and (best is None or r[0] < best[0]):
            best = r
    if best is not None:
        return (3, best[0], best[1])
    # 4: 낱말 속
    p = nl.find(ql)
    while p >= 0:
        if _caps_ok(caps, 0, p, n, name, hset):
            return (4, 0, ((p, p + n),))
        p = nl.find(ql, p + 1)
    p = nl.find(c0)
    while p >= 0:
        if p not in hset:
            r = _chain(ql, caps, nl, name, hl, hset, p, memo)
            if r is not None and (best is None or r[0] < best[0]):
                best = r
        p = nl.find(c0, p + 1)
    if best is not None:
        return (4, best[0], best[1])
    return None


def _glob(spec, nl, hl):
    _k, _ql, rx, anchored_l, anchored_r = spec
    m = rx.search(nl)
    if m is None:
        return None
    spans = tuple(m.span(i) for i in range(1, (rx.groups or 0) + 1))
    a, b = m.start(), m.end()
    if a == 0 and anchored_l and anchored_r and b == len(nl):
        return (0, 0, spans)
    if a == 0 and anchored_l:
        return (1, 0, spans)
    return (3 if a in hl else 4, 0, spans)


def _pathword(ql, nl, pl):
    """`/` 가 든 낱말(결정 53) — 경로 끝 0, `/` 경계에서 시작 1, 그 밖의 포함 4."""
    if pl.endswith(ql):
        tail = ql.rsplit("/", 1)[1]
        spans = ((len(nl) - len(tail), len(nl)),) if tail and nl.endswith(tail) else ()
        return (0, 0, spans)
    if pl.startswith(ql) or ("/" + ql) in pl or ql.startswith("/") and ql in pl:
        return (1, 0, ())
    if ql in pl:
        return (4, 0, ())
    return None


def _dirpart(path, nl):
    pl = (path or "").lower()
    return pl[:-len(nl)] if pl.endswith(nl) else pl


def match(nq, name, path, *, low=None, heads=None):
    """`nq` 가 이 이름(·경로)에 맞으면 (grade, gap, spans), 아니면 None.

    spans 는 `name` 안의 (시작, 끝) 글자 자리(코드 포인트) 튜플이다. 여러 낱말은 모두 맞아야 하고
    가장 나쁜 등급·빈틈의 합을 낸다. 낱말들이 이름 전체(구분자를 공백으로 본)와 같으면 0.
    `low`·`heads` 는 색인이 미리 계산한 `name.lower()`·`heads(name)` 이다(없으면 여기서 계산)."""
    specs = nq._specs
    if not specs:
        return None
    nl = name.lower() if low is None else low
    if not nl:
        return None
    if nq._joined is not None and nq._joined == _SEP_RUN.sub(" ", nl).strip():
        return (0, 0, ((0, len(nl)),))
    hl = _heads(name) if heads is None else heads
    pl = None       # 경로 소문자(`/` 낱말용)
    dl = None       # 경로에서 이름 꼬리를 뗀 디렉터리 쪽(등급 5 — 이름에서 이미 떨어진 낱말이 다시 붙지 않게)
    worst = 0
    gaps = 0
    spans = []
    for spec in specs:
        kind = spec[0]
        if kind == "w":
            r = _word(spec, name, nl, hl)
            if r is None:
                if dl is None:
                    dl = _dirpart(path, nl)
                r = (GRADE_PATH, 0, ()) if spec[1] in dl else None
        elif kind == "g":
            r = _glob(spec, nl, hl)
            if r is None:
                if dl is None:
                    dl = _dirpart(path, nl)
                r = (GRADE_PATH, 0, ()) if spec[2].search(dl) else None
        else:
            if pl is None:
                pl = (path or "").lower()
            r = _pathword(spec[1], nl, pl)
        if r is None:
            return None
        if r[0] > worst:
            worst = r[0]
        gaps += r[1]
        spans.extend(r[2])
    if len(spans) > 1:
        spans.sort()
        merged = [spans[0]]
        for a, b in spans[1:]:
            if a <= merged[-1][1]:
                if b > merged[-1][1]:
                    merged[-1] = (merged[-1][0], b)
            else:
                merged.append((a, b))
        spans = merged
    return (worst, gaps, tuple(spans))


# ---------------------------------------------------------------- 오타(결정 49)

def _osa(a, b, maxd):
    """Damerau-Levenshtein(이웃 바꿈 1회 = 1, optimal string alignment). maxd 넘으면 None."""
    la, lb = len(a), len(b)
    if abs(la - lb) > maxd:
        return None
    prev2 = None
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        ai = a[i - 1]
        rmin = cur[0]
        for j in range(1, lb + 1):
            cost = 0 if ai == b[j - 1] else 1
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and j > 1 and ai == b[j - 2] and a[i - 2] == b[j - 1]:
                v = min(v, prev2[j - 2] + 1)
            cur[j] = v
            if v < rmin:
                rmin = v
        if rmin > maxd:
            return None
        prev2, prev = prev, cur
    d = prev[lb]
    return d if d <= maxd else None


def typo_limit(text):
    """질의 길이 → 허용 거리(5자 미만 0, 5~9자 1, 10자 이상 2)."""
    n = len(text)
    return 0 if n < 5 else (1 if n < 10 else 2)


def fuzzy(nq, name, *, low=None, name_mask=None):
    """한두 글자 다른 이름이면 그 거리(1·2), 아니면 None(결정 49, B14).

    이름 전체와 확장자를 뗀 줄기 둘에 견준다. 길이 차이와 글자 집합 비트의 대칭차
    (거리 d 면 2d 이하)로 먼저 거른다. 이름 결과가 0일 때만 부르는 것은 호출자 몫이다."""
    text = nq._fz
    if not text:
        return None
    maxd = typo_limit(text)
    if not maxd:
        return None
    nl = name.lower() if low is None else low
    qm = mask(text)
    best = None
    cands = [nl]
    dot = nl.rfind(".")
    if dot > 0:
        cands.append(nl[:dot])
    for cand in cands:
        if abs(len(cand) - len(text)) > maxd:
            continue
        cm = mask(cand) if (cand is not nl or name_mask is None) else name_mask
        if bin(qm ^ cm).count("1") > 2 * maxd:
            continue
        d = _osa(text, cand, maxd)
        if d and (best is None or d < best):
            best = d
    return best
