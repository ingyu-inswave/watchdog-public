"""이름 색인 — 저장소 안팎 파일·심볼·이슈·화면·DDL·설정 키의 이름(이슈 #1409 T3, 설계 4.3).

순수 모듈이다(입출력·tracker·indexer 없음). 색인기가 항목 목록으로 `NameIndex` 를 짓고
`warm()` 으로 게으른 표를 미리 채운 뒤 `publish(ix)` 로 참조 하나를 바꿔 끼운다. 검색 경로는
`current().search(q, ...)` 로 읽기만 한다.

빠르게 하는 장치(설계 4.3 「1~2글자 최악」, 「점진 좁히기」):
  - 항목은 전역 순서(이름 길이, 키, 조각 순서)로 매긴다 — 이 순서가 곧 같은 등급 안의 순서다. 색인은 갈래별
    조각(`Segment`)을 이어 붙인 것이고(이슈 #2150), 후보가 여러 조각에 있으면 조각마다 뽑아 이 순서로 합친다.
  - 글자 비트(글자 → 그 글자를 이름에 가진 항목들의 큰 정수 비트)를 AND 해 후보를 고른다.
    질의 안쪽 대문자(결정 54)는 「머리가 될 수 있는 글자」 비트로 한 번 더 거른다.
  - 낱말 하나 질의는 등급 하한이 다른 층으로 나눠 돈다 — 앞머리(≤1, 정렬된 이름에서 이분 탐색)
    → 첫 글자가 같음(≥2) → 첫 글자가 낱말 머리일 수 있음(≥3) → 그 밖(≥4). 층 하한보다 나은 행이
    `limit` 개 모이면 멈춘다. 1~2글자 질의가 전수를 피하는 것이 이 첫 글자·머리 글자 역색인 덕이다.
  - 후보는 1,000개씩 C 수준 정규식(부분수열 + 안쪽 대문자 규칙)으로 먼저 걸러 매처를 덜 부른다.
  - `prev`(직전 결과의 `memo`)가 같은 색인에서 나왔고 새 질의가 그 연장이면, 직전에 떨어진
    항목은 다시 보지 않는다.
  - 경로만 맞음(등급 5)은 나은 행이 `limit` 보다 모자랄 때만 디렉터리 단위로 찾는다.

자판 변환(결정 14)·오타(결정 49)·초성(결정 50)·사본 묶음(결정 8·52)·파일 접기(결정 13)도 여기서 한다.
순위의 최종 열쇠는 `searchrank`(T5) 몫이고, 이 모듈은 (등급, 빈틈, 이름 길이, 키) 순 상위 `limit` 을 낸다.
"""
import heapq
import itertools
import re
import time
from bisect import bisect_left, bisect_right
from typing import NamedTuple

import hangul
import namematch

LAYOUT_EXTRA = 5          # 원 결과가 있을 때 바꾼 말 결과를 붙이는 개수(결정 14)
CHECK_EVERY = 1000        # 이만큼씩 묶어 매기고, 묶음마다 취소·마감을 본다
FOLD_EXT = (".java", ".xml")
CHOSUNG_MAX_GRADE = 3     # 초성은 낱말 머리에서만(결정 50)
# 자음 낱자만인 질의(`ㅇㄷㅍ`)는 초성 질의이자 영문 자판 오타다. 바꾼 말(`dev`)이 이 등급 이하(같음·앞머리)로 맞고
# 초성 쪽에 등급 0(초성열 전체가 같음)이 없으면 바꾼 말 결과를 원 결과로 올리고 초성 결과 5개를 그 아래에 붙인다
# (B13). 아니면 초성이 위다(X1 — `ㅎㄱㅅ`→`grt` 는 앞머리로 맞는 이름이 없다). 결정 이력 34.
LAYOUT_OVER_CHOSUNG_GRADE = 1
CHAIN_MAX = 16            # 조각 잇기 거르개를 거는 낱말 길이 상한(더 긴 낱말은 부분수열만으로 충분히 좁다)

_SEPS = "-_./ :#\t\n\r\f\v"
# 낱말 머리가 될 수 있는 글자(첫 글자 제외): 대문자, 구분자 다음 글자, 숫자 줄의 첫 숫자.
# `namematch.heads` 의 머리 글자 집합을 덮는다(더 넓어도 된다 — 거르기에만 쓴다).
_HUMP = re.compile(r"[A-Z]|(?<=[-_./ :#\s])[^-_./ :#\s]|(?<![0-9])[0-9]")
_HANGUL = re.compile("[가-힣]")
_JAMO_LO, _JAMO_HI = "\u3131", "\u314e"     # 호환 자모(초성 질의 낱자, `hangul.is_chosung_query`)

_SERIAL = itertools.count(1)
_CURRENT = None


class _Flt(NamedTuple):
    """`search` 거르개 — 종류 집합과 이름 항목 갈래 집합(각각 None 이면 거르지 않음), 뺄 (종류, 갈래) 쌍 집합
    (`drop`, 창의 거르기 칸 — 이슈 #1449), 경로 범위(`scope`, 창의 경로 칸 — 이슈 #1720). 허용 비트 캐시의 열쇠다."""
    kinds: object
    subs: object
    drop: object = None
    scope: object = None


SCOPE_KEEP = 32           # 경로 범위 비트를 기억해 두는 개수(칸에 글쇠를 칠 때마다 새 범위다)
LINES_KEEP = 4            # 원문 거르기용 줄 목록을 기억해 두는 거르개 수


def scope_path(it):
    """경로 범위가 거는 항목의 상대 경로 — 저장소 파일은 저장소 안, 밖 자리 파일은 자리 안(키 `x:<자리>:<경로>`), 코드
    이름(타입·메서드·함수·화면·DB 테이블·설정 키)은 그 선언이 든 파일. 경로가 없는 종류(이슈·관제소 화면)는 None."""
    if it.kind == "file":
        if it.key.startswith("x:"):
            return it.key.split(":", 2)[2]
        return it.path or None
    if it.kind == "name":
        return it.path or None
    return None


class Item(NamedTuple):
    """색인 항목. `kind` 는 file·name·rec·act, `sub` 는 그 안의 갈래(T·M·F·D·screen·table·config,
    파일이면 저장소나 자리 이름). 키 머리 `f:` 는 저장소 파일, `x:` 는 밖 자리 파일이다(계획 결정 2).
    `size` 가 있는 파일만 (이름, 크기) 사본 묶음에 든다. `place` 는 파일의 자리 이름(`copy_places`
    에 든 자리는 「사본까지」를 켜야 보인다 — 결정 8). `places` 는 브랜치·워크트리 새 파일(키 `bf:`, 이슈 #1722 D8)의
    자리 목록(대표가 맨 앞, `branchsearch.place` 꼴)이고 그 밖은 None 이다."""
    key: str
    kind: str
    sub: str = ""
    name: str = ""
    path: str = ""
    loc: str = ""
    href: str = ""
    line: object = None
    when: object = None
    size: object = None
    place: str = ""
    places: object = None


class Hit(NamedTuple):
    """결과 한 행. `spans` 는 `item.name` 안의 글자 자리. `alt` 는 자판 변환으로 찾은 행의 바꾼 말.
    `copies_at` 는 같은 (이름, 크기) 의 다른 자리 항목(원본 우선 순). `folded` 는 이 행으로 접힌 파일 항목."""
    item: Item
    grade: int
    gap: int
    spans: tuple
    copies: int = 0
    copies_at: tuple = ()
    alt: object = None
    folded: object = None


class Memo(NamedTuple):
    """다음 글쇠의 `prev` 로 넘길 것. 호출자에게는 불투명하다."""
    serial: int
    words: tuple
    bits: int            # 연장 질의가 맞을 수 있는 후보(이 질의의 후보 − 매겨서 떨어진 것, 종류·사본 거르기 전)
    cho: object          # 초성 갈래에서 맞은 번호 frozenset, 안 돌았으면 None


class Result(NamedTuple):
    rows: list
    note: object         # None | {"kind": "layout"|"typo", "from": q, "to": …}
    cut: bool            # 마감·취소로 중간에 멈췄다
    asof: object
    line: object = None  # 질의 끝의 `:줄`·`#L줄`
    memo: object = None
    examined: int = 0    # 들여다본 후보 수(시험·실측용)


# ---------------------------------------------------------------- 비트 도우미

def _bits(ids, n):
    """번호 목록 → 큰 정수 비트(중복 무관)."""
    if not ids:
        return 0
    if len(ids) < 48:
        x = 0
        for i in ids:
            x |= 1 << i
        return x
    ba = bytearray(b"0") * n
    for i in ids:
        ba[i] = 49
    ba.reverse()
    return int(ba, 2)


def _frozen(d):
    """열쇠 → 번호 목록 사전의 값을 튜플로. 번호(정수)·문자열만 든 튜플은 GC 가 처음 훑을 때 추적을 끊는다 — 오래 사는
    색인 표가 수거 때마다 다시 훑히지 않게(이슈 #2150 수리 2회차: 조각 색인의 검색 중 GC 튐)."""
    return {k: tuple(v) for k, v in d.items()}


_NUMS = ()          # 0부터 차례로 든 번호 — 표마다 같은 번호를 새로 만들지 않고 이 한 벌을 나눠 쓴다


def _nums(n):
    """0..n-1 이상이 든 번호 튜플(이슈 #20670). 표 여섯이 항목 35만 개의 번호를 저마다 새로 만들면 정수만 100MB 였다. 모자라면 뒤를
    이어 붙인 새 튜플로 바꿔 끼운다 — 두 스레드가 함께 늘려도 값이 같아 잠그지 않는다. 다시 지은 색인도 같은 번호를 쓴다."""
    global _NUMS
    t = _NUMS
    if len(t) < n:
        t = _NUMS = t + tuple(range(len(t), n))
    return t


def _lower(s):
    """소문자 이름 — 이미 소문자면 같은 객체를 낸다(`str.lower` 는 늘 새로 만든다, 이슈 #20670)."""
    l = s.lower()
    return s if l == s else l


def _iter_bits(x):
    """큰 정수의 켜진 비트 번호를 오름차순으로."""
    if not x:
        return
    s = bin(x)[:1:-1]
    f = s.find
    p = f("1")
    while p >= 0:
        yield p
        p = f("1", p + 1)


def _dirpart(path, low):
    pl = (path or "").lower()
    return pl[:-len(low)] if low and pl.endswith(low) else pl


def _plain(w):
    return "*" not in w and "/" not in w


def _extends(old, new):
    """`new` 낱말들이 `old` 의 연장인가 — 그러면 new 에 맞는 이름은 old 에도 맞는다."""
    if not old or len(new) < len(old):
        return False
    if not all(_plain(w) for w in old) or not all(_plain(w) for w in new):
        return False
    k = len(old) - 1
    return new[:k] == old[:k] and new[k].startswith(old[k])


def _and_all_but(bs, k):
    """비트 목록에서 많아야 `k` 개를 빼고 나머지를 모두 AND 한 것들의 OR(k 는 1·2)."""
    m = len(bs)
    full = (1 << max(b.bit_length() for b in bs)) - 1 if any(bs) else 0

    def but(skip):
        x = full
        for j, b in enumerate(bs):
            if j not in skip:
                x &= b
        return x
    out = 0
    for i in range(m):
        out |= but({i})
        if k >= 2:
            for j in range(i + 1, m):
                out |= but({i, j})
    return out


def _cls(chars):
    return "".join(re.escape(c) for c in sorted(set(chars)))


def _cho_grade(r):
    """초성 맞춤의 등급 다시 매기기(X1, #1409 결정 이력 54). 초성 질의는 보통 한 낱말의 이어진 초성이다(`ㅎㄱㅅ`→
    「합격선」). 그래서 낱말 머리에서 이어 맞은 것(등급 3, 조각 하나)은 낱말 머리 잇기(등급 2)와 같은 등급의 빈틈 0 으로
    올리고, 여러 낱말에 걸친 잇기(「한투 구성 실측」)는 빈틈을 하나 이상 줘 그 아래에 둔다. 앞머리·같음(0·1)은 그대로."""
    grade, gap, spans = r
    if grade == 3 and len(spans) == 1:
        return (2, 0, spans)
    if grade == 2 and len(spans) > 1:
        return (2, max(gap, len(spans) - 1), spans)
    return r


def _pieces(text, k):
    """글을 길이가 고른 k 조각으로(앞 조각이 하나 더 길 수 있다)."""
    q, r = divmod(len(text), k)
    out, p = [], 0
    for i in range(k):
        n = q + (1 if i < r else 0)
        out.append(text[p:p + n])
        p += n
    return out


def _globfilter(word):
    """`*` 낱말의 이름 쪽 필요조건 — 조각들이 차례로 든다(대소문자 무시)."""
    pieces = [p for p in word.lower().split("*") if p]
    return re.compile(".*?".join(re.escape(p) for p in pieces), re.I | re.S).search


def _prefilter(word):
    """낱말 하나의 이름 맞춤(등급 0~4)에 꼭 필요한 조건 — 원래 대소문자 이름에 `match` 로 건다.
    부분수열이고, 질의 안쪽 대문자는 이름의 대문자나 구분자 다음 글자에 놓인다(결정 54).
    글자마다 「다음 허용 자리까지 건너뛰기」를 소유 수량자로 써서 되돌아감이 없다(가장 이른 자리가 늘 최선)."""
    parts = []
    for k, c in enumerate(word):
        lo, up = c.lower(), c.upper()
        if k and "A" <= c <= "Z":
            # 안쪽 대문자: 대문자 그대로, 또는 구분자 다음의 그 글자(대소문자 무관)
            allow = f"(?:{re.escape(c)}|(?<=[-_./ :#\\s])[{_cls(lo + c)}])"
            parts.append(f"(?:(?!{allow}).)*+{allow}")
        else:
            cs = _cls(c + (lo if len(lo) == 1 else "") + (up if len(up) == 1 else ""))
            parts.append(f"[^{cs}]*+[{cs}]")
    return re.compile("".join(parts), re.S).match


_SEPCLS = "-_./ :#\\s"


def _pairfilters(word):
    """잇기 꼴의 선형 필요조건 — 둘째 글자부터 각 글자는 앞 글자 바로 뒤(두 글자 짝이 이름에 든다)이거나 낱말 머리
    (구분자 다음·대문자·숫자 줄 첫 숫자)다. 글자마다 정규식 하나(되돌아감 없음). `_chainfilter` 보다 약하지만 싸서 앞에 건다
    (#1409 결정 이력 52 — `tria` 는 잇기 정규식이 이름 6천여 개에 되돌아가며 30ms 를 썼다)."""
    out = []
    for k in range(1, len(word)):
        a, c = word[k - 1], word[k]
        lo, up = c.lower(), c.upper()
        both = _cls(c + (lo if len(lo) == 1 else "") + (up if len(up) == 1 else ""))
        abo = _cls(a + (a.lower() if len(a.lower()) == 1 else "") + (a.upper() if len(a.upper()) == 1 else ""))
        alts = [f"[{abo}][{both}]", f"(?<=[{_SEPCLS}])[{both}]"]
        if len(up) == 1 and up != lo:
            alts.append(re.escape(up))
        if c.isdigit():
            alts.append(f"(?<![0-9]){re.escape(c)}")
        if c in _SEPS:
            alts = [f"[{abo}]{re.escape(c)}"]
        out.append(re.compile("|".join(alts), re.S).search)
    return out


def _chainfilter(word):
    """매처의 조각 잇기 꼴(첫 조각은 아무 데서나, 다음 조각은 낱말 머리에서 — 등급 0~4 모두 이 꼴)에
    꼭 필요한 조건. 머리 자리는 넓게 잡는다(대문자 아무 곳, 구분자 다음, 숫자 줄 첫 숫자). 구분자 글자는
    머리가 될 수 없어 바로 앞 글자에 붙어야 한다. 부분수열 거르개를 지난 것에만 건다(되돌아감이 짧다)."""
    parts = []
    for k, c in enumerate(word):
        lo, up = c.lower(), c.upper()
        both = _cls(c + (lo if len(lo) == 1 else "") + (up if len(up) == 1 else ""))
        if k == 0:
            parts.append(f"[{both}]")
            continue
        head = [f"(?<=[{_SEPCLS}])[{both}]"]
        if len(up) == 1 and up != lo:
            head.append(re.escape(up))
        if c.isdigit():
            head.append(f"(?<![0-9]){re.escape(c)}")
        head = "|".join(head)
        if "A" <= c <= "Z":
            parts.append(f"(?:.*?(?:{head}))")
        elif c in _SEPS:
            parts.append(re.escape(c))
        else:
            parts.append(f"(?:[{both}]|.*?(?:{head}))")
    return re.compile("".join(parts), re.S).search


class _Run:
    """한 번의 search 안에서 공유하는 마감·취소·셈."""
    __slots__ = ("deadline", "cancel", "cut", "examined")

    def __init__(self, deadline, cancel):
        self.deadline = deadline
        self.cancel = cancel
        self.cut = False
        self.examined = 0

    def check(self):
        if self.cut:
            return True
        if (self.cancel is not None and self.cancel.is_set()) or \
                (self.deadline is not None and time.monotonic() > self.deadline):
            self.cut = True
        return self.cut


class Segment:
    """갈래 하나의 색인 조각(이슈 #2150) — 항목을 (이름 길이, 키) 안정 정렬한 조각 안 번호(로컬)로 표를 짓는다.
    한 번 지으면 바뀌지 않아, 갈래 항목이 그대로인 동안 새 색인이 같은 조각을 다시 쓴다. 게으른 표·비트 캐시는
    처음 쓸 때 같은 값으로 채운다(여러 스레드가 같이 채워도 같은 값이라 잠금이 없다). 사본 묶음과 접기 짝은 갈래를
    건너므로 조각 안에서 확정하지 않고 재료(`size_groups`·`foldable`·`partner_of`)만 남긴다 — 색인이 합친다.
    오래 드는 번호·이름 목록은 튜플로 둔다(`_frozen` — GC 가 추적을 끊어 검색 중 수거가 색인을 다시 훑지 않는다)."""

    def __init__(self, items, *, copy_places=()):
        self.src = items
        lst = list(items)
        lst.sort(key=lambda it: (len(it.name), it.key))
        its = self.items = tuple(lst)
        self.copy_places = frozenset(copy_places)
        n = self.n = len(its)
        names = self._names = tuple([it.name for it in its])
        self._keys = tuple([it.key for it in its])
        lows = self._low = tuple([_lower(s) for s in names])
        nums = _nums(n)
        self._heads = [None] * n

        chars, first, hump, kinds, subs, pairs = {}, {}, {}, {}, {}, {}
        groups, partner_of, foldable = {}, {}, []
        copy = [False] * n
        cps = self.copy_places
        hfind = _HUMP.findall
        for i, it in zip(nums, its):
            l = lows[i]
            for c in set(l):
                chars.setdefault(c, []).append(i)
            if l:
                first.setdefault(l[0], []).append(i)
                for c in set("".join(hfind(names[i])).lower()):
                    hump.setdefault(c, []).append(i)
            kinds.setdefault(it.kind, []).append(i)
            if it.kind == "name":
                subs.setdefault(it.sub, []).append(i)
            pairs.setdefault((it.kind, it.sub), []).append(i)
            if it.place in cps:
                copy[i] = True
            if it.kind == "file":
                if it.size is not None:
                    groups.setdefault((it.name, it.size), []).append(i)
                if it.key.startswith("f:edge:") and it.path.endswith(FOLD_EXT):
                    foldable.append(i)
            elif it.kind == "name" and it.sub in ("T", "screen") and it.key.startswith("s:edge:"):
                partner_of.setdefault(it.path, []).append(i)
        pairs = _frozen(pairs)
        self._tables = {"c": _frozen(chars), "f": _frozen(first), "h": _frozen(hump), "k": _frozen(kinds),
                        "sub": _frozen(subs), "pair": pairs}
        self.pairs = pairs
        groups = _frozen(groups)
        partner_of = _frozen(partner_of)
        # 교차 갈래 표의 재료 — (이름, 크기) → 번호들(사본 묶음), 둘 이상인 것, 접힐 수 있는 파일, 경로 → 짝 후보
        self.size_groups = groups
        self.size_keys = frozenset(groups)       # 해시를 품은 열쇠 집합 — 색인이 조각 사이 교집합을 해시 다시 재지 않고 구한다
        self.dups = {k: ids for k, ids in groups.items() if len(ids) > 1}
        self.foldable = tuple(foldable)
        self.partner_of = partner_of
        self.copy_bits = _bits([i for i in range(n) if copy[i]], n)

        srt = sorted(nums[:n], key=lows.__getitem__)
        self._slow = tuple([lows[i] for i in srt])
        self._sid = tuple(srt)
        self._bitcache = {}
        self._masks = {}
        self._dirs = None      # 게으른 표 넷 — warm() 이 미리 채운다
        self._odd_bits = 0
        self._cho = None
        self._cho_by = None
        self._bylen = None
        self._by_path = None
        self._act_bits = 0
        self._by_key = None

    def __len__(self):
        return self.n

    def warm(self):
        """게으른 표(디렉터리·초성·길이·경로)와 흔한 글자 비트를 미리 짓는다."""
        self._dir_table()
        self._cho_table()
        self._len_table()
        self._path_table()
        for c in "abcdefghijklmnopqrstuvwxyz0123456789":
            self.bits("c", c)
            self.bits("f", c)
            self.bits("h", c)
        return self

    def bits(self, tag, key):
        """조각 안 비트 — 글자(`c`)·첫 글자(`f`)·머리(`h`)·종류(`k`)·갈래(`sub`)·쌍(`pair`)·길이(`l`). 없는 열쇠는 0."""
        k = (tag, key)
        x = self._bitcache.get(k)
        if x is None:
            ids = (self._len_table() if tag == "l" else self._tables[tag]).get(key)
            if not ids:
                return 0
            x = self._bitcache[k] = _bits(ids, self.n)
        return x

    # ------------------------------------------------------------ 게으른 표

    def _dir_table(self):
        t = self._dirs
        if t is None:
            groups, odd = {}, []
            for i, it in zip(_nums(self.n), self.items):
                d = _dirpart(it.path, self._low[i])
                groups.setdefault(d, []).append(i)
                if (it.path or "").endswith("/"):
                    odd.append(i)          # 경로가 `/` 로 끝나는 항목(화면 `/` 등) — `/` 로 끝나는 경로 질의의 등급 0 후보
            self._odd_bits = _bits(odd, self.n)
            keys = list(groups)
            text = "\n".join(k.replace("\n", " ") for k in keys) + "\n"
            starts, p = [], 0
            for k in keys:
                starts.append(p)
                p += len(k) + 1
            t = self._dirs = (text, tuple(starts), tuple([tuple(groups[k]) for k in keys]))
        return t

    def _cho_table(self):
        t = self._cho
        if t is None:
            t, by = [], {}
            for i, s in zip(_nums(self.n), self._names):
                if _HANGUL.search(s):
                    cs = hangul.chosung(s)
                    for c in set(cs):
                        if _JAMO_LO <= c <= _JAMO_HI:
                            by.setdefault(c, []).append(len(t))
                    t.append((i, cs, namematch.heads(cs)))
            self._cho_by = _frozen(by)
            self._cho = t = tuple(t)
        return t

    def _cho_cands(self, need):
        """초성 질의의 낱자를 모두 가진 초성 표 자리(오름차순). 낱자마다 자리 비트를 AND 한다 — 한글 이름 전부를
        훑지 않는다(결정 이력 52: 기동 직후 `ㅇㄷㅍ` 가 20ms 마감에 걸리던 몫의 하나). 자리 비트는 항목 번호가 아니라
        초성 표의 행 번호라 조각 안에서만 쓴다."""
        table = self._cho_table()
        if not all(_JAMO_LO <= c <= _JAMO_HI for c in need):
            return range(len(table))
        x = None
        for c in need:
            ids = self._cho_by.get(c)
            if not ids:
                return ()
            k = ("cho", c)
            b = self._bitcache.get(k)
            if b is None:
                b = self._bitcache[k] = _bits(ids, len(table))
            x = b if x is None else x & b
        return _iter_bits(x) if x else ()

    def _len_table(self):
        t = self._bylen
        if t is None:
            t = {}
            for i, l in zip(_nums(self.n), self._low):
                t.setdefault(len(l), []).append(i)
                dot = l.rfind(".")
                if dot > 0:
                    t.setdefault(dot, []).append(i)
            self._bylen = t = _frozen(t)
        return t

    def _path_table(self):
        """상대 경로 → 그 경로를 가진 항목 번호들(파일·코드 이름). 같은 파일의 심볼이 수십 개라 술어를 경로마다 한 번만
        건다. 관제소 화면 항목은 따로 모은다 — 경로 범위가 켜져도 늘 남는다(시안 D4)."""
        t = self._by_path
        if t is None:
            t, acts = {}, []
            for i, it in zip(_nums(self.n), self.items):
                p = scope_path(it)
                if p is not None:
                    t.setdefault(p, []).append(i)
                elif it.kind == "act":
                    acts.append(i)
            self._act_bits = _bits(acts, self.n)
            t = self._by_path = _frozen(t)
        return t

    def item(self, key):
        """키 → 이 조각의 항목(같은 키면 조각 안 순서로 마지막, 없으면 None)."""
        t = self._by_key
        if t is None:
            t = self._by_key = {it.key: it for it in self.items}
        return t.get(key)

    # ------------------------------------------------------------ 색인이 조각마다 부르는 것(로컬 번호)

    def prefix_bits(self, ql, exact=False):
        """소문자 이름이 `ql` 로 시작하는(`exact` 면 같은) 항목(정렬된 이름에서 이분 탐색)."""
        a = bisect_left(self._slow, ql)
        b = bisect_right(self._slow, ql, a) if exact else bisect_left(self._slow, ql + "\U0010ffff", a)
        return _bits(sorted(self._sid[a:b]), self.n)

    def dirs_with(self, needle):
        """디렉터리 쪽 문자열에 `needle` 이 든 자리들."""
        text, starts, _members = self._dir_table()
        out = []
        f = text.find
        p = f(needle)
        last = -1
        while p >= 0:
            k = bisect_right(starts, p) - 1
            if k != last:
                out.append(k)
                last = k
            p = f(needle, starts[k + 1] if k + 1 < len(starts) else len(text))
        return out

    def dirs_ending(self, head):
        """디렉터리 쪽 문자열이 `head` 로 끝나는 자리들."""
        text, starts, _members = self._dir_table()
        out = []
        f = text.find
        needle = head + "\n"
        p = f(needle)
        while p >= 0:
            k = bisect_right(starts, p) - 1
            if p + len(head) == (starts[k + 1] - 1 if k + 1 < len(starts) else len(text) - 1):
                out.append(k)
            p = f(needle, p + 1)
        return out

    def dirs_glob(self, rx):
        """디렉터리 쪽 문자열에 정규식 `rx` 가 맞는 자리들(집합)."""
        text, starts, _members = self._dir_table()
        return {bisect_right(starts, m.start()) - 1 for m in rx.finditer(text)}

    def dir_ids(self, ks):
        """자리들 → 그 자리 항목 번호들."""
        members = self._dir_table()[2]
        return [i for d in ks for i in members[d]]

    def scope_ids(self, ok):
        """경로 범위 술어(`ok(경로)`)가 맞는 항목 번호들."""
        return [i for p, members in self._path_table().items() if ok(p) for i in members]


def _walk(x, runs):
    """후보 비트 `x` 의 켜진 번호를 `runs`(전역 번호 구간들, 전역 순서로 늘어선) 차례로 — 구간 안은 오름차순."""
    s = bin(x)[:1:-1]
    f = s.find
    for a, b, _k in runs:
        p = f("1", a, b)
        while p >= 0:
            yield p
            p = f("1", p + 1, b)


def _okey_item(it):
    return (len(it.name), it.key)


class NameIndex:
    """조각(`Segment`)을 이어 붙인 읽기 전용 색인(이슈 #2150). 조각 k 의 로컬 번호 j 는 전역 번호 `off[k] + j` 다.
    `items` 로 부르면 조각 하나짜리 색인이다. 전역 순서는 (이름 길이, 키, 조각 순서, 로컬 번호) — 갈래 순서로
    이어 붙인 항목을 (이름 길이, 키) 로 안정 정렬한 것과 같다. 지은 뒤에는 항목을 바꾸지 않는다 — 게으른 표·비트
    캐시는 처음 쓸 때 같은 값으로 채운다(여러 스레드가 같이 채워도 같은 값이라 잠금이 없다)."""

    def __init__(self, items=None, *, segments=None, built_at=None, asof=None, copy_places=()):
        cps = frozenset(copy_places)
        if (items is None) == (segments is None):
            raise TypeError("items 와 segments 가운데 하나만 준다")
        if segments is None:
            segs = [Segment(items, copy_places=cps)]
        else:
            segs = list(segments)
            for s in segs:
                if s.copy_places != cps:
                    raise ValueError(f"조각의 사본 자리 {sorted(s.copy_places)} ≠ 색인의 {sorted(cps)}")
        self.built_at = built_at
        self.asof = asof
        self.serial = next(_SERIAL)
        self.copy_places = cps
        self._segs = segs
        off, p = [], 0
        for s in segs:
            off.append(p)
            p += s.n
        self._off = off
        self._n = p
        live = self._live = [(s, o) for s, o in zip(segs, off) if s.n]
        if len(segs) == 1:
            s = segs[0]
            self.items, self._names, self._low = s.items, s._names, s._low
        else:
            # 검색 경로가 후보마다 번호로 바로 읽는 것만 이어 붙인다(키·사본 표지는 항목에서 읽는다 — 다시 짓기마다
            # 20만 개짜리 목록을 덜 만든다)
            chain = itertools.chain.from_iterable
            self.items = tuple(chain(s.items for s in segs))
            self._names = tuple(chain(s._names for s in segs))
            self._low = tuple(chain(s._low for s in segs))
        cb = 0
        for s, o in live:
            if s.copy_bits:
                cb |= s.copy_bits << o
        self._copy_bits = cb
        self._bitcache = {}
        self._allow_cache = {}
        self._line_cache = {}  # (거르개, 사본까지, 경로) → `lines` 가 낸 (번호, 줄) 목록
        self._scopes = {}      # 경로 범위 열쇠 → 비트(`SCOPE_KEEP` 개)
        self._odd_bits = None
        self._act_bits = None
        self._runs = None

        # (이름, 크기) 사본 묶음 — 둘 이상인 것만(결정 52). 지을 때는 번호 → 묶음(`_gid`)과 묶음 → 열쇠(`_gkeys`)만 두고
        # 구성원은 처음 쓸 때 조각들에서 모은다(`_members`). 조각 둘 이상에 걸친 열쇠는 해시를 품은 열쇠 집합의 교집합으로 찾는다
        self._gid = gid = {}
        nums = _nums(p)                 # 전역 번호도 같은 한 벌에서 집는다
        self._gkeys = gkeys = []
        self._gmembers = {}
        fsegs = self._fsegs = [(s, o) for s, o in live if s.size_groups]
        cross = set()
        if len(fsegs) > 1:
            seen = set()
            for s, _o in fsegs:
                cross |= s.size_keys & seen
                seen |= s.size_keys
        for s, o in fsegs:
            for k, ids in s.dups.items():
                if k in cross:
                    continue
                g = len(gkeys)
                gkeys.append(k)
                for j in ids:
                    gid[nums[o + j]] = g
        if cross:
            gno = {}
            for s, o in fsegs:
                sg = s.size_groups
                for k in cross & s.size_keys:
                    g = gno.get(k)
                    if g is None:
                        g = gno[k] = len(gkeys)
                        gkeys.append(k)
                    for j in sg[k]:
                        gid[nums[o + j]] = g
        # 접기 짝: edge .java·.xml 파일 → 같은 경로의 타입(이름 = 파일 줄기)·화면 항목(결정 13). 짝 후보 가운데
        # 전역 순서로 첫째 — 조각 안에서는 로컬 순서로 첫째, 조각을 건너면 그 가운데 전역 순서가 앞인 것
        self._fold = {}
        psegs = [(s, o) for s, o in live if s.partner_of]
        for s, o in live:
            for j in s.foldable:
                stem = s._names[j].rsplit(".", 1)[0]
                path = s.items[j].path
                best = None
                for ps, po in psegs:
                    for p in ps.partner_of.get(path, ()):
                        if ps.items[p].sub == "screen" or ps._names[p] == stem:
                            if best is None or self._okey(po + p) < self._okey(best):
                                best = po + p
                            break
                if best is not None:
                    self._fold[o + j] = best

    def __len__(self):
        return self._n

    def warm(self):
        """조각의 게으른 표와 흔한 글자 비트를 미리 짓는다 — 내걸기 전에 짓는 쪽이 부른다."""
        for s in self._segs:
            s.warm()
        for c in "abcdefghijklmnopqrstuvwxyz0123456789":
            self._gbits("c", c)
            self._gbits("f", c)
            self._gbits("h", c)
        self._odd()
        self._act()
        self._run_table()
        return self

    # ------------------------------------------------------------ 전역 번호

    def _seg(self, i):
        """전역 번호 → (조각, 로컬 번호)."""
        k = bisect_right(self._off, i) - 1
        return self._segs[k], i - self._off[k]

    def _okey(self, i):
        """전역 순서 열쇠 — 블록 번호는 조각 순서를 따르므로 (이름 길이, 키, 전역 번호) 가 곧
        (이름 길이, 키, 조각 순서, 로컬 번호) 다."""
        return (len(self._names[i]), self.items[i].key, i)

    def _gbits(self, tag, key):
        """전역 비트 — 조각마다 로컬 비트를 시작 번호만큼 밀어 OR 한 것(색인 단위로 캐시, 없는 열쇠는 0)."""
        k = (tag, key)
        x = self._bitcache.get(k)
        if x is None:
            x = 0
            for s, o in self._live:
                b = s.bits(tag, key)
                if b:
                    x |= b << o
            self._bitcache[k] = x
        return x

    def _seg_bits(self, ids_of):
        """조각마다 `ids_of(조각)` 로 얻은 로컬 번호들 → 전역 비트."""
        x = 0
        for s, o in self._live:
            ids = ids_of(s)
            if ids:
                x |= _bits(ids, s.n) << o
        return x

    def _odd(self):
        x = self._odd_bits
        if x is None:
            x = 0
            for s, o in self._live:
                s._dir_table()
                if s._odd_bits:
                    x |= s._odd_bits << o
            self._odd_bits = x
        return x

    def _act(self):
        x = self._act_bits
        if x is None:
            x = 0
            for s, o in self._live:
                s._path_table()
                if s._act_bits:
                    x |= s._act_bits << o
            self._act_bits = x
        return x

    def _run_table(self):
        """전역 순서를 전역 번호 구간 `(시작, 끝, 조각)` 의 줄로 — 조각마다 이미 (이름 길이, 키) 순이라 조각들을 구간 단위로
        합친다(가장 앞 머리의 조각에서, 다음 조각 머리보다 앞인 항목까지를 이분 탐색으로 한 구간에). 같은 (이름 길이, 키) 는
        조각 순서. 구간 수는 조각들이 전역 순서에서 서로 엇갈린 횟수다(2026-11-27 라이브 덤프 실측: 조각 10개·20만 7천 개에서 591개·2ms)."""
        t = self._runs
        if t is None:
            heads = [((len(s._names[0]), s._keys[0]), k) for k, s in enumerate(self._segs) if s.n]
            heapq.heapify(heads)
            pos = [0] * len(self._segs)
            t = []
            while heads:
                _hk, k = heapq.heappop(heads)
                s = self._segs[k]
                a = pos[k]
                if not heads:
                    b = s.n
                else:
                    nk, m = heads[0]
                    b = (bisect_right if k < m else bisect_left)(s.items, nk, a + 1, s.n, key=_okey_item)
                o = self._off[k]
                t.append((o + a, o + b, k))
                pos[k] = b
                if b < s.n:
                    heapq.heappush(heads, ((len(s._names[b]), s._keys[b]), k))
            self._runs = t
        return t

    def _order(self, cand):
        """후보 비트 → 전역 번호를 전역 순서로. 후보가 한 조각 안에만 있으면 번호 오름차순 그대로, 아니면 전역 순서
        구간(`_run_table`)을 차례로 훑는다."""
        if not cand:
            return iter(())
        lo = (cand & -cand).bit_length() - 1
        hi = cand.bit_length() - 1
        if len(self._segs) == 1 or bisect_right(self._off, lo) == bisect_right(self._off, hi):
            return _iter_bits(cand)
        return _walk(cand, self._run_table())

    def _cho_cands(self, need):
        """초성 질의의 낱자를 모두 가진 한글 이름 → (전역 번호, 초성열, 머리) 를 전역 순서로. 초성 표와 낱자 비트는
        조각마다 따로다(행 번호라 밀어 합칠 수 없다) — 조각마다 `Segment._cho_cands` 로 뽑은 행을 전역 순서 구간
        (`_run_table`)을 따라 잇는다(한 조각의 구간들은 로컬 순서로 늘어서니 조각마다 앞에서부터 읽어 나가면 된다)."""
        per = {}
        for k, s in enumerate(self._segs):
            if s.n:
                table = s._cho_table()
                if table:
                    rows = [table[r] for r in s._cho_cands(need)]
                    if rows:
                        per[k] = rows
        if not per:
            return
        if len(per) == 1:
            ((k, rows),) = per.items()
            o = self._off[k]
            for i, cs, hd in rows:
                yield o + i, cs, hd
            return
        at = dict.fromkeys(per, 0)
        for a, b, k in self._run_table():
            rows = per.get(k)
            if rows is None:
                continue
            o = self._off[k]
            p, end, n = at[k], b - o, len(rows)
            while p < n and rows[p][0] < end:
                i, cs, hd = rows[p]
                yield o + i, cs, hd
                p += 1
            at[k] = p

    # ------------------------------------------------------------ 비트 캐시

    def _and(self, tag, chars):
        x = None
        for c in chars:
            b = self._gbits(tag, c)
            if not b:
                return 0
            x = b if x is None else x & b
            if not x:
                return 0
        return (1 << self._n) - 1 if x is None else x

    def item(self, key):
        """키 → 항목(없으면 None). 같은 키가 여럿이면 전역 순서로 마지막 — 이름이 가장 긴 것, 같으면 뒤 조각의 것."""
        best, bl = None, -1
        for s in self._segs:
            it = s.item(key)
            if it is not None and len(it.name) >= bl:
                best, bl = it, len(it.name)
        return best

    def scope_bits(self, scope):
        """경로 범위 → 허용 비트(경로가 맞는 파일·코드 이름 + 관제소 화면). 경로가 없는 종류(이슈)는 들지 않는다."""
        x = self._scopes.get(scope.key)
        if x is None:
            seen = {}

            def ok(p):
                m = seen.get(p)
                if m is None:
                    m = seen[p] = bool(scope.match(p))
                return m
            x = self._seg_bits(lambda s: s.scope_ids(ok)) | self._act()
            if len(self._scopes) >= SCOPE_KEEP:
                self._scopes.pop(next(iter(self._scopes), None), None)   # 두 요청 스레드가 함께 밀어내도 KeyError 가 없게
            self._scopes[scope.key] = x
        return x

    def scope_files(self, scope, inc=False):
        """경로 범위가 맞는 파일 수(시안 D7·D8 의 「파일 N개」) — 「사본까지」면 사본 자리 파일도 센다."""
        x = self.scope_bits(scope)
        x &= self._gbits("k", "file")
        if not inc:
            x &= ~self._copy_bits
        return bin(x).count("1")

    def _allow(self, flt, inc):
        """거르개(`_Flt` 또는 None)와 「사본까지」 → 허용 비트. 갈래(`subs`)도 열쇠에 든다 — 빼면 같은 종류의 다른
        갈래 결과가 캐시에서 나온다."""
        key = (flt, inc)
        x = self._allow_cache.get(key)
        if x is None:
            x = (1 << self._n) - 1
            if flt is not None and flt.kinds is not None:
                x = 0
                for k in flt.kinds:
                    x |= self._gbits("k", k)
            if flt is not None and flt.subs is not None:
                y = 0
                for c in flt.subs:
                    y |= self._gbits("sub", c)
                x &= y
            if flt is not None and flt.drop:
                for pair in flt.drop:
                    x &= ~self._gbits("pair", pair)
            if flt is not None and flt.scope is not None:
                x &= self.scope_bits(flt.scope)
            if not inc:
                x &= ~self._copy_bits
            if len(self._allow_cache) >= 4 * SCOPE_KEEP:
                self._allow_cache.clear()          # 경로 칸이 글쇠마다 새 범위를 만든다 — 끝없이 쌓이지 않게
            self._allow_cache[key] = x
        return x

    def _ok(self, i, flt, inc):
        if not inc and self.items[i].place in self.copy_places:
            return False
        if flt is None:
            return True
        it = self.items[i]
        return (flt.kinds is None or it.kind in flt.kinds) and \
            (flt.subs is None or (it.kind == "name" and it.sub in flt.subs)) and \
            not (flt.drop and (it.kind, it.sub) in flt.drop) and \
            (flt.scope is None or bool(self.scope_bits(flt.scope) >> i & 1))

    def _match(self, nq, i):
        s, j = self._seg(i)
        h = s._heads[j]
        if h is None:
            h = s._heads[j] = namematch.heads(s._names[j])
        return namematch.match(nq, s._names[j], s.items[j].path, low=s._low[j], heads=h)

    def _members(self, g):
        """사본 묶음 `g` 의 구성원 — 조각 순서, 조각 안은 로컬 순서. 이 순서는 `_finish` 의 원본 고르기(`_pref` 안정 정렬)에서
        `_pref` 가 같은 것, 곧 키가 같은 것끼리만 갈리고, 키가 같으면 이름 길이도 같아 전역 순서와 같다."""
        m = self._gmembers.get(g)
        if m is None:
            k = self._gkeys[g]
            m = self._gmembers[g] = tuple(o + j for s, o in self._fsegs for j in s.size_groups.get(k, ()))
        return m

    def _gkey(self, i):
        g = self._gid.get(i)
        return i if g is None else -1 - g

    # ------------------------------------------------------------ 질의

    def subs_of(self, kind):
        """그 종류 항목에 있는 갈래 이름들 — 파일이면 저장소·자리 이름(창의 「저장소 밖 자리」 거르기가 읽는다)."""
        return frozenset(sub for s in self._segs for k, sub in s.pairs if k == kind)

    def lines(self, *, kinds=None, subs=None, drop=None, scope=None, inc=False, by_path=False):
        """원문 거르기(`linegrep`)에 먹일 `(번호 목록, 줄 목록)` — 거르개는 `search` 와 같고 차례는 짧은 이름 먼저다. 줄은
        이름이고 `by_path` 면 경로다. 같은 거르개의 목록은 한 번만 짓는다."""
        key = (self._filter(kinds, subs, drop, scope), inc, by_path)
        got = self._line_cache.get(key)
        if got is None:
            ids = list(self._order(self._allow(key[0], inc)))
            texts = [self.items[i].path for i in ids] if by_path else [self._names[i] for i in ids]
            if len(self._line_cache) >= LINES_KEEP:
                self._line_cache.clear()           # 20만 줄짜리 목록이 거르개마다 쌓이지 않게
            got = self._line_cache[key] = (ids, texts)
        return got

    def literal(self, found, limit, *, kinds=None, subs=None, drop=None, scope=None, inc=False):
        """`lines` 를 원문으로 거른 결과 `{번호: (등급, 빈틈, 이름 안 자리)}` → `Hit` 목록. 접기·사본 묶음·차례는 `search`
        와 같되, 거르개에 안 맞은 짝을 느슨한 맞춤으로 끌어오지는 않는다."""
        return self._finish(None, found, limit, self._filter(kinds, subs, drop, scope), inc, match=lambda _nq, _i: None)

    @staticmethod
    def _filter(kinds, subs, drop, scope):
        drop = frozenset(drop) if drop else None
        if kinds is None and subs is None and not drop and scope is None:
            return None
        return _Flt(frozenset(kinds) if kinds is not None else None, frozenset(subs) if subs is not None else None,
                    drop, scope)

    def search(self, q, *, kinds=None, subs=None, limit=50, deadline=None, cancel=None, prev=None, inc=False,
               drop=None, scope=None):
        """질의 → `Result`. `kinds` 는 종류 집합(None 이면 전부), `subs` 는 이름 항목(`kind == "name"`) 갈래 집합
        (None 이면 거르지 않음 — 주면 그 갈래의 이름 항목만, 접두 `#`·`@` 의 종류 글자), `inc` 는 「사본까지」(결정 8),
        `deadline` 은 `time.monotonic()` 기준 시각, `cancel` 은 `is_set()` 이 있는 표식,
        `prev` 는 같은 사람의 직전 `Result.memo`, `drop` 은 뺄 (종류, 갈래) 쌍들(창의 거르기 칸, 이슈 #1449 — 상위
        `limit` 에서 자른 뒤가 아니라 색인 안에서 뺀다), `scope` 는 경로 범위(`.key`·`.match(상대 경로)` 를 가진 것 — 창의
        경로 칸, 이슈 #1720. 파일·코드 이름을 선언 파일의 경로로 거르고 경로 없는 종류는 뺀다. 이것도 색인 안에서다)."""
        q = (q if isinstance(q, str) else str(q or "")).strip()
        flt = self._filter(kinds, subs, drop, scope)
        run = _Run(deadline, cancel)
        nq = namematch.parse(q)
        if not any(w.strip("*") for w in nq.words) or run.check():
            return Result([], None, run.cut, self.asof, nq.line, None, 0)
        # 자음 낱자만인 질의(`ㅇㄷㅍ`)는 바꾼 말(`dev`, 1~2ms)을 초성(수 ms)보다 먼저 찾아 둔다 — 마감이 초성 갈래 중에 와도
        # 「자판 변환」 안내와 바꾼 말 행을 낸다(#1409 결정 이력 48·52: 마감에 걸린 조각이 note 없이 초성 행만 내던 것)
        pre = {}
        if hangul.is_chosung_query(q):
            for alt in hangul.layout_alternates(q):
                anq = namematch.parse(alt)
                if any(w.strip("*") for w in anq.words):
                    pre[alt] = (anq, self._direct(anq, alt, run, 2 * limit, None, flt, inc, cho=False)[0])
                    break
        found, memo = self._direct(nq, q, run, limit, prev, flt, inc, cho=True)
        rows = self._finish(nq, found, limit, flt, inc)
        note = None
        if not run.cut or pre:
            have = {h.item.key for h in rows}
            # 자음 낱자만인 질의는 초성과 자판 변환 두 뜻이다(결정 이력 34) — 둘 다 돌려 고른다
            cho_q = bool(rows) and hangul.is_chosung_query(q)
            for alt in hangul.layout_alternates(q):
                if alt not in pre and run.check():
                    break
                anq = namematch.parse(alt)
                if not any(w.strip("*") for w in anq.words):
                    continue
                lim = limit if (not rows or cho_q) else LAYOUT_EXTRA
                f2 = pre[alt][1] if alt in pre else \
                    self._direct(anq, alt, run, lim + len(have), None, flt, inc, cho=False)[0]
                alt_rows = [h._replace(alt=alt) for h in self._finish(anq, f2, lim + len(have), flt, inc)]
                if cho_q and alt_rows and alt_rows[0].grade <= LAYOUT_OVER_CHOSUNG_GRADE and rows[0].grade > 0:
                    keys = {h.item.key for h in alt_rows[:limit]}
                    rows = alt_rows[:limit] + [h for h in rows if h.item.key not in keys][:LAYOUT_EXTRA]
                    note = {"kind": "layout", "from": q, "to": alt, "primary": True}
                    break
                extra = [h for h in alt_rows if h.item.key not in have][:LAYOUT_EXTRA if rows else lim]
                if extra:
                    # `primary` — 바꾼 말 결과가 원 결과인가(원 질의 0건). 순위 열쇠의 질의 꼴을 바꾼 말로 잰다
                    note = {"kind": "layout", "from": q, "to": alt, "primary": not rows}
                    rows = rows + extra
                    break
        if not rows and not run.cut:
            rows = self._typo(nq, limit, flt, inc, run)
            if rows:
                note = {"kind": "typo", "from": q, "to": rows[0].item.name}
        return Result(rows, note, run.cut, self.asof, nq.line, memo, run.examined)

    # ------------------------------------------------------------ 이름 갈래

    def _direct(self, nq, qs, run, limit, prev, flt, inc, *, cho):
        """질의의 이름 맞춤 → ({번호: (등급, 빈틈, spans)}, Memo|None)."""
        words = nq.words
        plain = all(_plain(w) for w in words)
        found = {}
        rejected = []
        allow = self._allow(flt, inc)
        use_prev = prev is not None and prev.serial == self.serial and _extends(prev.words, words)
        base = None
        pwords = [w for w in words if "/" in w and "*" not in w]
        if pwords:
            # 등급 0(경로 끝이 낱말)은 경계 후보에만 있다 — 그것을 먼저 다 매기고, 나머지는 등급 1 층으로 `limit` 에서
            # 멈춘다(전역 순서(이름 길이, 키, 조각 순서) = 같은 등급 안 순서라 앞 `limit` 개가 곧 결과다)
            edge, rest = self._path_cands(pwords)
            self._scan(nq, edge & allow, run, found, rejected, None, limit, ())
            if not run.cut:
                self._scan(nq, rest & ~edge & allow, run, found, rejected, 1, limit, ())
        else:
            wl = [w for w in words if "*" not in w]
            base = self._and("c", set("".join(words).lower()) - {"*"})
            caps = {c.lower() for w in wl for c in w[1:] if "A" <= c <= "Z"}
            if caps and base:
                base &= self._and("h", caps)
            if use_prev:
                base &= prev.bits
            cand = base & allow
            pre = tuple(_prefilter(w) for w in sorted(wl, key=len, reverse=True))
            # `*` 낱말도 이름에 조각들이 차례로 들어야 한다 — 디렉터리 쪽만 맞는 등급 5 는 `_path_only` 가 따로 찾는다.
            # 이 거르개가 없으면 `arch*` 가 글자 비트 후보 1만 7천 개를 다 매겼다(#1409 결정 이력 52)
            pre += tuple(_globfilter(w) for w in words if "*" in w and w.strip("*"))
            # 짝 거르개를 잇기 거르개 앞에 — 선형이라 싸고, 되돌아감이 긴 잇기 정규식을 부를 이름을 줄인다(결정 이력 52)
            pre += tuple(f for w in wl if 2 <= len(w) <= CHAIN_MAX for f in _pairfilters(w))
            pre += tuple(_chainfilter(w) for w in wl if 2 <= len(w) <= CHAIN_MAX)
            if len(words) == 1 and plain:
                self._tiers(nq, words[0], cand, run, found, rejected, limit, flt, inc, pre)
            else:
                # 낱말들이 이름 전체와 같으면(구분자는 공백으로) 대소문자 규칙 없이 0 이다 — 거르개 밖에서
                # 첫 낱말로 시작하는 이름을 먼저 본다(구분자로 시작하는 이름은 이 길에 안 든다)
                self._scan(nq, self._prefix_bits(words[0].lower()) & allow, run, found, rejected, None, limit, ())
                self._scan(nq, cand, run, found, rejected, None, limit, pre)
            if not run.cut and self._rows_below(found, namematch.GRADE_PATH) < limit:
                self._path_only(nq, words, allow, run, found, limit)
        cho_set = None
        if cho and not run.cut and hangul.is_chosung_query(qs):
            pool = prev.cho if (use_prev and prev.cho is not None) else None
            cho_set = self._chosung(qs, found, flt, inc, pool)
        memo = None
        if plain and base is not None:
            # 큰 정수 하나로 접어 둔다 — 메모는 cid 마다 하나씩 오래 들려 있다(번호 목록이면 수십만 개가 된다)
            memo = Memo(self.serial, words, base & ~_bits(rejected, self._n) if rejected else base, cho_set)
        return found, memo

    def _rows_below(self, found, below):
        """등급이 `below` 보다 나은 행 수(사본 묶음은 하나, 접힐 수 있는 파일은 빼고 센다)."""
        return len({self._gkey(i) for i, r in found.items() if r[0] < below and i not in self._fold})

    def _scan(self, nq, cand, run, found, rejected, bound, limit, pre):
        """후보를 전역 순서(이름 길이, 키, 조각 순서)로 매긴다. `bound`(이 층의 등급 하한)가 있으면 그보다 나은 행과
        이 층에서 나온 (bound, 빈틈 0) 행이 `limit` 개가 되는 순간 멈춘다 — 남은 후보는 그 뒤에 선다.
        멈춤 조건을 채웠으면 True. `pre` 는 이름에 거는 정규식 거르개(떨어진 것은 `rejected` 로)."""
        strong = None
        if bound is not None:
            strong = {self._gkey(i) for i, r in found.items() if r[0] < bound and i not in self._fold}
            if len(strong) >= limit:
                return True
        names = self._names
        fold = self._fold
        it = self._order(cand)
        while True:
            if run.check():
                return False
            chunk = list(itertools.islice(it, CHECK_EVERY))
            if not chunk:
                return False
            run.examined += len(chunk)
            if pre:
                keep = chunk
                for f in pre:
                    keep = [i for i in keep if f(names[i])]
                if len(keep) != len(chunk):
                    ks = set(keep)
                    rejected.extend(i for i in chunk if i not in ks)
                chunk = keep
            for i in chunk:
                if i in found:
                    continue
                r = self._match(nq, i)
                if r is None:
                    rejected.append(i)
                    continue
                found[i] = r
                if strong is not None and i not in fold and (r[0] < bound or (r[0] == bound and r[1] == 0)):
                    strong.add(self._gkey(i))
                    if len(strong) >= limit:
                        return True

    def _tiers(self, nq, w, cand, run, found, rejected, limit, flt, inc, pre):
        """낱말 하나 질의 — 등급 하한이 다른 층을 차례로."""
        ql = w.lower()
        c = ql[0]
        first_bits = self._gbits("f", c)
        prefix_bits = first_bits if len(ql) == 1 else self._prefix_bits(ql)
        # 앞머리(정확 일치 0 포함) — cand(글자·안쪽 대문자 머리·점진 좁히기 메모)로 거른다. 앞머리 이름은 질의 글자를 다
        # 담으니 글자 비트는 아무것도 안 빼지만, 직전 글쇠에서 이미 떨어진 이름(`EdgeS` 에 안 맞은 `edgesquare_web.js`)을
        # 다시 매기지 않는다(#1409 결정 이력 52 — 안 거르면 `EdgeSq` 가 앞머리 이름 1,300개를 글쇠마다 다시 매겨 20ms 를 넘겼다)
        # 이름이 질의와 같으면(등급 0) 대소문자 규칙도 메모도 안 본다 — 그 항목은 늘 넣는다
        exact = self._prefix_bits(ql, exact=True) & self._allow(flt, inc)
        if self._scan(nq, (prefix_bits & cand) | exact, run, found, rejected, 1, limit, ()) or run.cut:
            return
        rest = cand & ~prefix_bits
        if self._scan(nq, rest & first_bits, run, found, rejected, 2, limit, pre) or run.cut:
            return
        hump_bits = self._gbits("h", c)
        rest &= ~first_bits
        if self._scan(nq, rest & hump_bits, run, found, rejected, 3, limit, pre) or run.cut:
            return
        self._scan(nq, rest & ~hump_bits, run, found, rejected, 4, limit, pre)

    def _prefix_bits(self, ql, exact=False):
        """소문자 이름이 `ql` 로 시작하는(`exact` 면 같은) 항목 — 조각마다 정렬된 이름에서 이분 탐색해 합친다."""
        x = 0
        for s, o in self._live:
            b = s.prefix_bits(ql, exact)
            if b:
                x |= b << o
        return x

    def _dirs_with(self, needle):
        """디렉터리 쪽 문자열에 `needle` 이 든 자리의 항목들(전역 비트)."""
        return self._seg_bits(lambda s: s.dir_ids(s.dirs_with(needle)))

    def _dirs_ending(self, head):
        """디렉터리 쪽 문자열이 `head` 로 끝나는 자리의 항목들(전역 비트)."""
        return self._seg_bits(lambda s: s.dir_ids(s.dirs_ending(head)))

    def _path_cands(self, pwords):
        """`/` 가 든 낱말(결정 53) — 낱말 전체가 경로(디렉터리 쪽 + 이름)에 드는 항목만. 이름엔 `/` 가 없으니 낱말이 이름에
        걸치면 마지막 `/` 까지(`head`)는 디렉터리 쪽 끝이고 나머지(`tail`)는 이름 앞머리다 — 그래서 후보는 ① 디렉터리 쪽에
        낱말이 다 든 자리 ② 디렉터리 쪽이 `head` 로 끝나는 자리 ∩ 이름이 `tail` 로 시작하는 항목 이다. `head` 가 든
        자리를 통째로 훑던 옛 길은 `/custo`(head `/`)·붙여 넣은 `~/Downloads/…` 에서 자리 하나 전부(수만 개)를 매겨
        20ms 마감을 넘겼다(#1409 결정 이력 52). → (경계 후보 ②, 전체 후보 ①∪②)."""
        edge = rest = None
        for w in pwords:
            ql = w.lower()
            k = ql.rfind("/")
            head, tail = ql[:k + 1], ql[k + 1:]
            inner = self._dirs_with(ql)
            cross = exact = 0
            if tail:
                if head in ("", "/"):
                    ends = None                          # 모든 자리가 `/` 로 끝난다 — 자리 목록을 짓지 않는다
                else:
                    ends = self._dirs_ending(head)
                if ends != 0:
                    cross, exact = self._prefix_bits(tail), self._prefix_bits(tail, exact=True)
                    if ends is not None:
                        cross, exact = cross & ends, exact & ends
            if not tail:
                exact = inner & self._odd()        # 낱말이 `/` 로 끝나면 경로 끝이 낱말(등급 0)인 것은 경로가 `/` 로 끝나는 항목뿐이다
            edge = exact if edge is None else edge & (cross | inner)
            rest = (cross | inner) if rest is None else rest & (cross | inner)
        return edge or 0, rest or 0

    def _path_only(self, nq, words, allow, run, found, limit):
        """경로만 맞음(등급 5) — 이름 층을 다 돈 뒤 나은 행이 모자랄 때만, 낱말을 담은 디렉터리 쪽에서."""
        cand, some = None, 0
        for w in words:
            wl = w.lower()
            if "*" in wl:
                pieces = [p for p in wl.split("*") if p]
                if not pieces:
                    continue
                rx = re.compile("[^\n]*?".join(re.escape(p) for p in pieces))
                xd = self._seg_bits(lambda s: s.dir_ids(s.dirs_glob(rx)))
            elif len(wl) == 1 and len(words) > 1:
                # 한 글자 낱말은 거의 모든 디렉터리에 든다 — 자리 목록을 짓지 않고 조건 없음으로 친다(위 결정 이력 52)
                full = (1 << self._n) - 1
                cand = full if cand is None else cand
                some |= full
                continue
            else:
                xd = self._dirs_with(wl)
            x = xd
            if len(words) > 1:
                # 여러 낱말 — 낱말마다 「디렉터리 쪽에 든다 ∪ 이름에 그 글자들이 있다」 를 만족해야 한다(행은 낱말마다
                # 이름이나 경로에 맞는다). 합집합만 쓰면 한 글자 낱말(`관제소 ㄱ` 의 자판 변환 `rhkswpth r`)이 거의 모든
                # 자리를 끌어와 수만 개를 매겼다(#1409 결정 이력 52)
                x |= self._and("c", set(wl) - {"*"})
            cand = x if cand is None else cand & x
            some |= xd
        if not cand:
            return
        if len(words) > 1:
            cand &= some           # 경로만 맞음은 적어도 한 낱말이 디렉터리 쪽에 든 행이다(나머지는 이름 층이 이미 매겼다)
        cand &= allow
        # 이름 층에서 이미 나온 등급 5 행은 번호가 뒤일 수 있어 세지 않는다(층 멈춤과 같은 규칙)
        self._scan(nq, cand, run, found, [], namematch.GRADE_PATH, limit, ())

    def _chosung(self, qs, found, flt, inc, pool):
        """초성 질의 — 한글 이름의 초성열에 낱말 머리에서 맞춘다(결정 50, X1)."""
        cq = namematch.parse(qs)
        need = set(qs) - {" "}
        hit = set()
        for i, cs, hd in self._cho_cands(need):
            if pool is not None and i not in pool:
                continue
            if not need <= set(cs):
                continue
            r = namematch.match(cq, cs, "", low=cs, heads=hd)
            if r is None or r[0] > CHOSUNG_MAX_GRADE:
                continue
            r = _cho_grade(r)
            hit.add(i)
            if not self._ok(i, flt, inc):
                continue
            old = found.get(i)
            if old is None or (r[0], r[1]) < (old[0], old[1]):
                found[i] = r
        return frozenset(hit)

    # ------------------------------------------------------------ 오타(결정 49)

    def _typo(self, nq, limit, flt, inc, run):
        """한두 글자 다른 이름(결정 49). 후보는 ① 이름이나 줄기 길이가 ±거리 ② 질의 글자 가운데
        빠진 것이 거리 이하(편집 하나가 글자 하나를 없앨 수 있다) — 둘 다 비트로 고른 뒤 거리를 잰다."""
        if nq.glob:
            return []
        text = " ".join(w.lower() for w in nq.words)
        maxd = namematch.typo_limit(text)
        if not maxd:
            return []
        cand = 0
        for k in range(len(text) - maxd, len(text) + maxd + 1):
            cand |= self._gbits("l", k)
        cand &= self._allow(flt, inc)
        bs = [self._gbits("c", c) for c in sorted(set(text))]
        if len(bs) > maxd:
            cand &= _and_all_but(bs, maxd)
        # 비둘기집 — 질의를 2d+1 조각으로 나누면 편집 d 번(자리 바꿈 하나가 조각 둘을 건드려도)이 다 못 건드린 조각이
        # 하나는 이름(·줄기)에 그대로 든다. 조각이 3자 이상일 때만 건다(#1409 결정 이력 52 — 결과 0인 긴 질의
        # `project_console_code` 가 길이·글자 거르개를 지난 이름마다 거리를 쟀다 — 조각 포함은 그보다 싸다)
        pieces = _pieces(text, 2 * maxd + 1)
        if min(len(x) for x in pieces) < 3:
            pieces = None
        out = []
        it = self._order(cand)
        while not run.check():
            chunk = list(itertools.islice(it, CHECK_EVERY))
            if not chunk:
                break
            run.examined += len(chunk)
            for i in chunk:
                nl = self._low[i]
                if pieces is not None:
                    if not any(pc in nl for pc in pieces):
                        continue
                s, j = self._seg(i)
                m = s._masks.get(j)
                if m is None:
                    m = s._masks[j] = namematch.mask(nl)
                d = namematch.fuzzy(nq, self._names[i], low=nl, name_mask=m)
                if d:
                    out.append((d, i))
        found = {i: (namematch.GRADE_TYPO, d, ()) for d, i in out}
        return self._finish(nq, found, limit, flt, inc)

    # ------------------------------------------------------------ 접기·사본·정렬

    def _finish(self, nq, found, limit, flt, inc, *, match=None):
        match = match or self._match
        found = dict(found)
        folded = {}
        for i in [i for i in found if i in self._fold]:
            p = self._fold[i]
            if not self._ok(p, flt, inc):
                continue
            pr = found.get(p)
            if pr is None and found[i][0] < namematch.GRADE_TYPO:
                pr = match(nq, p)
            if pr is None:
                continue
            fr = found.pop(i)
            if (fr[0], fr[1]) < (pr[0], pr[1]):
                cap = len(self._names[p])
                pr = (fr[0], fr[1], tuple((a, min(b, cap)) for a, b in fr[2] if a < cap))
            found[p] = pr
            folded[p] = self.items[i]

        rows = []
        seen = set()
        for i, r in found.items():
            g = self._gid.get(i)
            if g is None:
                rows.append((r[0], r[1], i, r, ()))
                continue
            if g in seen:
                continue
            seen.add(g)
            members = sorted((m for m in self._members(g) if self._ok(m, flt, inc)), key=self._pref)
            pick = (i, r)
            for m in members:
                mr = found.get(m)
                if mr is None and r[0] < namematch.GRADE_TYPO:
                    mr = match(nq, m)
                if mr is not None:
                    pick = (m, mr)
                    break
            m, mr = pick
            rows.append((mr[0], mr[1], m, mr, tuple(self.items[o] for o in members if o != m)))
        okey = self._okey
        rows.sort(key=lambda t: (t[0], t[1], okey(t[2])))     # 같은 등급·빈틈이면 전역 순서(이름 길이, 키, 조각 순서)
        return [Hit(self.items[i], g, gap, r[2], len(others), others, None, folded.get(i))
                for g, gap, i, r, others in rows[:limit]]

    def _pref(self, i):
        """원본 고르기 순(결정 52): 저장소 > 허용 자리 > 사본 자리, 그 안에서 경로 짧은 순."""
        it = self.items[i]
        rank = 2 if it.place in self.copy_places else (1 if it.key.startswith("x:") else 0)
        return (rank, len(it.path), it.key)


def publish(ix):
    """새 색인을 내건다 — 참조 하나 대입(잠금 없음). 읽는 쪽은 `current()` 로 그 순간의 것을 쥔다."""
    global _CURRENT
    _CURRENT = ix


def current():
    """지금 내걸린 색인(첫 짓기 전이면 None)."""
    return _CURRENT
