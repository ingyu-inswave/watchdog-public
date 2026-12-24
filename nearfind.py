"""이슈 목록 필터 칸이 목록 행 밖에서 제목으로 찾는 층의 재료(이슈 #20645) — 목록에 행이 없는 끝난 이슈와, 띄어쓰기·조사가 달라
글자 그대로는 안 맞는 이슈.

**읽기만 한다 · 화면 글 없음 · 형태소 분석기 없음**(#1409·#1382). 목록 행을 거르는 규칙(`tracker.filter_match` — 화면 `wdFilter.match` 와 한 벌)은
그대로 두고 느슨한 맞춤은 이 층에만 선다. 그래서 정확히 맞은 행 위에 느슨한 행이 오지 않는다.

맞은 급(`Near.rows` 의 `grade`, 작은 쪽이 앞):
  0 제목이 규칙 그대로 맞는다
  1 내 글까지 보면 규칙 그대로 맞는다(`widefind.Said`)
  2 끝 조사를 떼거나(`stem`) 띄어쓰기를 없애면(`_glued`) 맞는다
  3 붙여 쓴 낱말을 제목에 나오는 낱말로 가르면(`split_word`) 맞는다 — 앞 급이 하나도 없을 때만. 「대화창」처럼 이미 맞는 말까지 갈라
    찾으면 「대화」와 「창」이 따로 든 이슈가 층을 채운다."""
import collections
import functools
import math
import re
import time
from typing import NamedTuple

import textindex
import tracker
import widefind

PART_CAP = 10                 # 일부 낱말 층에 서는 이슈 수 상한
PART_MS = 600                 # 일부 낱말 층의 색인 읽기 마감(밀리초, 낱말 모두 합쳐) — 찬 색인은 낱말 하나가 50~90ms 라 짧으면 뒤쪽 낱말이 빠져 차례가 바뀐다
_PART_HITS = 200              # 낱말 하나가 색인에서 받는 맞음 수
_PART_WORDS = 6               # 이보다 많은 낱말은 앞의 것만 본다
_GLUE_MIN = 3                 # 띄어쓰기를 없앤 맞춤은 이 글자 수부터 — 두 글자는 낱말 경계에 걸쳐 아무 데나 맞는다
_ONE_MIN = 3                  # 한 글자 조각(「큐」「창」)은 제목에 홀로 선 것이 이만큼 있어야 낱말로 친다
_SPLIT_MAX = 16               # 이보다 긴 낱말은 가르지 않는다

_SEP = re.compile(r"[^\w]+|_+")
_HANGUL = re.compile(r"[가-힣]")
_JOSA = tuple(sorted(("은 는 이 가 을 를 의 에 로 으로 와 과 도 만 나 이나 랑 이랑 에서 에게 까지 부터 처럼 보다 마다 에는 에도 에서는 에서도"
                      " 으로는 로는 이라 라").split(), key=len, reverse=True))


@functools.lru_cache(maxsize=512)
def stem(w):
    """끝 조사를 뗀 낱말(작은 글자) — 한글로 끝나고 떼어도 두 글자 이상 남을 때만, 가장 긴 조사 하나. 아니면 그대로."""
    w = w.casefold()
    if _HANGUL.fullmatch(w[-1:]):
        for j in _JOSA:
            if w.endswith(j) and len(w) - len(j) >= 2:
                return w[:-len(j)]
    return w


@functools.lru_cache(maxsize=20000)
def _title(t):
    """제목 → (작은 글자 제목, 구분자를 뺀 글자열, 그 안에서 낱말이 시작하는 자리들, 앞뒤에 빈칸을 둔 낱말 줄)."""
    low = t.casefold()
    ws = [w for w in _SEP.split(low) if w]
    starts, n = set(), 0
    for w in ws:
        starts.add(n)
        n += len(w)
    return low, "".join(ws), frozenset(starts), " " + " ".join(ws) + " "


@functools.lru_cache(maxsize=512)
def _flat(w):
    """낱말에서 구분자를 뺀 글자열 — 제목마다 다시 셈하지 않는다."""
    return _SEP.sub("", w)


def _glued(w, t):
    """띄어쓰기를 없애면 맞는가 — 제목의 낱말이 시작하는 자리에서만(낱말 가운데서 시작한 우연한 맞음을 뺀다)."""
    w = _flat(w)
    if len(w) < _GLUE_MIN:
        return False
    _low, flat, starts, _line = t
    i = flat.find(w)
    while i >= 0:
        if i in starts:
            return True
        i = flat.find(w, i + 1)
    return False


def loose_match(q, title, iid):
    """`tracker.filter_match` 를 조사와 띄어쓰기만큼 느슨하게 — 낱말이 **모두** 맞아야 하는 것과 번호꼴 낱말의 규칙은 같다."""
    t = _title(title or "")
    for w in (q or "").split():
        if tracker._FILTER_NUM.fullmatch(w):
            if not tracker.filter_match(w, title, (iid,)):
                return False
            continue
        s = stem(w)
        if s not in t[0] and not _glued(s, t):
            return False
    return True


def split_word(w, titles):
    """붙여 쓴 낱말을 제목에 나오는 낱말로 가른다 — 조각 목록, 못 가르면 `[w]`. `titles` 는 `_title` 값들.
    조각은 어느 제목의 낱말 앞머리여야 하고, 한 글자 조각은 홀로 선 낱말로 `_ONE_MIN` 번 넘게 나와야 한다. 영문 낱말 가운데는 자르지 않는다.
    조각이 적은 쪽, 같으면 가장 드문 조각이 더 흔한 쪽을 고른다."""
    n = len(w)
    if not 3 <= n <= _SPLIT_MAX or not _HANGUL.search(w):
        return [w]
    cuts = [i for i in range(1, n) if _HANGUL.match(w[i]) or _HANGUL.match(w[i - 1])]
    lines = [t[3] for t in titles]
    seen = {}

    def common(p):
        if p not in seen:
            key = f" {p} " if len(p) == 1 else f" {p}"
            k = sum(1 for s in lines if key in s)
            seen[p] = k if k >= (_ONE_MIN if len(p) == 1 else 1) else 0
        return seen[p]
    best = {0: (0, 0, [])}                                # 자리 → (조각 수, -가장 드문 조각의 흔함, 조각들)
    for end in [*cuts, n]:
        for a in [0, *cuts]:
            if a >= end or a not in best or (a == 0 and end == n):
                continue
            k = common(w[a:end])
            if not k:
                continue
            c, rare, parts = best[a]
            cand = (c + 1, max(rare, -k) if parts else -k, [*parts, w[a:end]])
            if end not in best or cand[:2] < best[end][:2]:
                best[end] = cand
    return best[n][2] if n in best else [w]


def relax(q, titles=None):
    """칸 글 → 느슨한 글(조사를 떼고 붙여 쓴 낱말을 가른 것, 겹침 없이. `titles` 가 없으면 조사만 뗀다). 바뀐 것이 없으면 원래 글과 같다. 본문 층이 이 글로 한 번 더
    찾고, 화면은 이 낱말들도 칠한다. 번호꼴 낱말은 그대로다."""
    out = []
    for w in (q or "").split():
        parts = [w] if tracker._FILTER_NUM.fullmatch(w) else split_word(stem(w), titles) if titles is not None else [stem(w)]
        if parts == [w.casefold()]:
            parts = [w]
        out += [p for p in parts if p not in out]
    return " ".join(out)


class NearRow(NamedTuple):
    iid: int
    title: str
    state: str        # `tracker.STATE_LABEL` 낱말
    grade: int        # 머리말의 급
    said: object      # 내 글로 맞았으면 `widefind.SaidLine`, 아니면 None


class PartRow(NamedTuple):
    iid: int
    title: str
    state: str
    words: tuple      # 맞은 낱말 — 친 차례


class Near(NamedTuple):
    rows: tuple       # `NearRow` — 급, 새 이슈 차례. 목록에 행이 선 이슈도 든다(빼는 것은 그리는 쪽)
    words: str        # `relax` 값 — 규칙 그대로 맞은 이슈(급 0·1)가 있으면 조사만 뗀 글이다. 칸 글과 같으면 빈 글
    part: tuple       # `PartRow` — 제목이 맞는 이슈가 없을 때만(`look`)


EMPTY = Near((), "", ())


def _state(s):
    return tracker.STATE_LABEL.get(s, s or "")


def find(conn, q, said, *, ids=None):
    """칸 글 → `Near`. 번호꼴 낱말뿐이면 `EMPTY`(번호는 바로 가기 카드가 맡는다). `ids` 는 보는 저장소와 「내 요청」 칩의 이슈 집합."""
    if not widefind.said_words(q):
        return EMPTY
    every = tracker.title_rows(conn, ids=ids)
    titles = [_title(r["title"] or "") for r in every]
    rows = []
    for r in every:
        i, t = r["id"], r["title"] or ""
        if tracker.filter_match(q, t, (i,)):
            rows.append(NearRow(i, t, _state(r["state"]), 0, None))
        elif tracker.filter_match(q, t, (i,), said=said.words_for([i])):
            rows.append(NearRow(i, t, _state(r["state"]), 1, said.line_for(q, [i], t)))
        elif loose_match(q, t, i):
            rows.append(NearRow(i, t, _state(r["state"]), 2, None))
    # 규칙 그대로 맞은 말은 가르지 않는다 — 가른 글로 본문 층을 찾으면 「대화」와 「창」이 따로 든 이슈가 「대화창」의 층을 채운다
    words = relax(q, None if any(r.grade < 2 for r in rows) else titles)
    words = "" if words == " ".join((q or "").split()) else words
    if not rows and words:
        more = widefind.load_said(conn, words)
        for r in every:
            i, t = r["id"], r["title"] or ""
            if tracker.filter_match(words, t, (i,), said=more.words_for([i])):
                rows.append(NearRow(i, t, _state(r["state"]), 3, more.line_for(words, [i], t)))
    rows.sort(key=lambda r: (r.grade, -r.iid))
    return Near(tuple(rows), words, ())


def look(conn, q, said, *, ids=None):
    """칸 글로 목록 행 밖을 한 번에 — `(Near, widefind.Body)`. 제목이 맞는 이슈가 하나도 없으면(내 글로만 맞은 것은 제목이 아니다)
    낱말이 일부만 맞는 이슈(`Near.part`)도 찾는다. 앞 두 층에 선 이슈는 거기서 뺀다."""
    near = find(conn, q, said, ids=ids)
    got = body(conn, q, near, said, ids=ids)
    if all(r.said is not None for r in near.rows):
        near = near._replace(part=_part(conn, near.words or q, {r.iid for r in near.rows + got.rows}, ids))
    return near, got


def body(conn, q, near, said, *, ids=None):
    """본문 층(`widefind.body_hits`) — 칸 글로 찾고, 느슨한 글이 따로 있으면 그 글로도 찾아 뒤에 잇는다. 제목 층에 선 이슈는 뺀다."""
    hide = frozenset(r.iid for r in near.rows)
    got = widefind.body_hits(conn, q, said, ids=ids, hide=hide)
    if not near.words or got.state != "ok" or len(got.rows) >= widefind.BODY_CAP:
        return got
    more = widefind.body_hits(conn, near.words, said, ids=ids, hide=hide | {r.iid for r in got.rows})
    if more.state != "ok":
        return got
    rows = got.rows + more.rows
    return widefind.Body(rows[:widefind.BODY_CAP], got.more or more.more or len(rows) > widefind.BODY_CAP, "ok")


def _part(conn, q, hide, ids):
    """낱말이 일부만 맞는 이슈(`hide` 밖) — 맞은 낱말이 많은 차례, 같으면 낱말 무게의 합이 큰 차례, 새 이슈 차례로 `PART_CAP` 건.
    무게는 드문 낱말일수록 크고(「폴더」보다 「청소」) 제목에서 맞으면 두 배다.
    낱말마다 제목과 본문 색인(이슈 본문·기록·리포트)을 본다. 낱말이 하나뿐이면 일부가 없어 비고, 번호꼴 낱말은 안 본다."""
    ws = [w for w in widefind.said_words(q) if len(w) >= 2][:_PART_WORDS]
    if len(ws) < 2:
        return ()
    info = {r["id"]: r for r in tracker.title_rows(conn, ids=ids) if r["id"] not in hide}
    hit = {}                                              # 이슈 번호 → {낱말: 제목에서 맞았나}
    end = time.monotonic() + PART_MS / 1000
    for w in ws:
        low = w.casefold()
        for i, r in info.items():
            if low in (r["title"] or "").casefold():
                hit.setdefault(i, {})[w] = True
        res = textindex.search(w, kinds=(textindex.KIND_ISSUE, textindex.KIND_LOG, textindex.KIND_REPORT),
                               limit=_PART_HITS, per_kind=_PART_HITS // 2, deadline=end)
        for h in res.hits:
            i = widefind._issue_of_key(h.key) if h.kind == textindex.KIND_ISSUE else (h.meta or {}).get("iid")
            if str(i).isdigit() and int(i) in info:
                hit.setdefault(int(i), {}).setdefault(w, False)
    many = collections.Counter(w for got in hit.values() for w in got)       # 낱말 → 맞은 이슈 수
    heavy = {w: math.log((len(info) + 1) / k) for w, k in many.items()}
    order = sorted(hit, key=lambda i: (-len(hit[i]), -sum(heavy[w] * (2 if t else 1) for w, t in hit[i].items()), -i))
    return tuple(PartRow(i, info[i]["title"] or "", _state(info[i]["state"]), tuple(w for w in ws if w in hit[i]))
                 for i in order[:PART_CAP])
