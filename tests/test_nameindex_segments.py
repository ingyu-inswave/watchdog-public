"""nameindex 조각(`Segment`) — 갈래별 조각으로 지은 색인이 같은 항목을 조각 하나로 지은 색인과 같은 결과를 낸다(이슈 #2150).

전역 번호는 조각 안 번호에 조각 시작을 더한 것이고, 검색은 후보를 (이름 길이, 키, 조각 순서) 로 합쳐 매긴다 — 그래서
행·순서·사본·접기·안내·잘림·매긴 수가 모두 같아야 한다. 합성 항목은 시드를 고정한다.
"""
import os
import random
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nameindex import Item, NameIndex, Segment  # noqa: E402

CP = ("backup",)

_WORDS = ["edge", "service", "hold", "main", "arch", "device", "relay", "config", "screen", "user", "store",
          "abc", "ab", "a", "b", "cse", "sync", "event", "x"]
_HAN = ["관제소", "합격선", "검색", "한글", "개선", "구성", "실측", "화면", "기록", "하나", "강의"]
_EXT = [".java", ".xml", ".png", ".md", ".txt", ".js"]
_DIRS = ["src/main", "src/test", "ui/screen", "a/b", "docs/arch", "tools/edge", "x/y/z", "src/main/a/b"]
_SIZES = [10, 20, 30, 40, 50]


class _Scope:
    """경로 범위(`.key`·`.match(상대 경로)`) — 시험용."""

    def __init__(self, prefix):
        self.key = ("prefix", prefix)
        self.prefix = prefix

    def match(self, path):
        return path.startswith(self.prefix)


def _word(rnd):
    w = rnd.choice(_WORDS)
    r = rnd.random()
    return w.capitalize() if r < 0.4 else (w.upper() if r < 0.5 else w)


def _stem(rnd):
    n = rnd.randint(1, 3)
    style = rnd.random()
    if style < 0.15:
        return rnd.choice(_HAN) + (rnd.choice(_HAN) if rnd.random() < 0.5 else "")
    ws = [_word(rnd) for _ in range(n)]
    if style < 0.55:
        return ws[0] + "".join(w.capitalize() for w in ws[1:])
    return rnd.choice("_-.").join(w.lower() for w in ws)


def _parts():
    """갈래 다섯(파일 둘·이름 하나·이슈 하나·밖 자리 하나) — 합 3천 개 안팎."""
    rnd = random.Random(2150)
    edge, claude, names, issues, outside = [], [], [], [], []
    files = []
    for _ in range(800):
        stem = _stem(rnd)
        ext = rnd.choice(_EXT)
        path = f"{rnd.choice(_DIRS)}/{stem}{ext}"
        it = Item(key=f"f:edge:{path}", kind="file", sub="edge", name=stem + ext, path=path,
                  href=f"/code/edge/develop/blob/{path}", size=rnd.choice(_SIZES), place="edge")
        edge.append(it)
        files.append(it)
    for _ in range(450):
        stem = _stem(rnd)
        ext = rnd.choice(_EXT)
        path = f"{rnd.choice(_DIRS)}/{stem}{ext}"
        it = Item(key=f"f:claude:{path}", kind="file", sub="claude", name=stem + ext, path=path,
                  href=f"/code/claude/blob/{path}", size=rnd.choice(_SIZES), place="claude")
        claude.append(it)
        files.append(it)
    # 갈래를 건너는 (이름, 크기) 사본 — 밖 자리(사본 자리 포함)와 claude 에 edge 파일 이름·크기를 그대로
    for src in rnd.sample(edge, 120):
        rel = f"copy/{rnd.choice(_DIRS)}/{src.name}"
        place = rnd.choice(["documents", "backup", "backup"])
        outside.append(Item(key=f"x:{place}:{rel}", kind="file", sub=place, name=src.name, path=rel,
                            href=f"/f/{place}/{rel}", size=src.size, place=place))
    for src in rnd.sample(edge, 40):
        path = f"mirror/{src.path}"
        claude.append(Item(key=f"f:claude:{path}", kind="file", sub="claude", name=src.name, path=path,
                           href=f"/code/claude/blob/{path}", size=src.size, place="claude"))
    for _ in range(380):
        stem = _stem(rnd)
        ext = rnd.choice(_EXT)
        place = rnd.choice(["documents", "backup", "downloads"])
        rel = f"{rnd.choice(_DIRS)}/{stem}{ext}"
        outside.append(Item(key=f"x:{place}:{rel}", kind="file", sub=place, name=stem + ext, path=rel,
                            href=f"/f/{place}/{rel}", size=rnd.choice(_SIZES + [None]), place=place))
    # 접기 짝 — edge .java ↔ 타입(이름 = 파일 줄기), edge .xml ↔ 화면(같은 경로)
    for it in edge:
        stem = it.name.rsplit(".", 1)[0]
        if it.path.endswith(".java") and rnd.random() < 0.7:
            names.append(Item(key=f"s:edge:{it.path}:3:{stem}", kind="name", sub="T", name=stem, path=it.path,
                              href=it.href + "#L3", line=3))
        elif it.path.endswith(".xml") and rnd.random() < 0.7:
            nm = rnd.choice(_HAN) + " " + _stem(rnd) if rnd.random() < 0.5 else _stem(rnd) + "Screen"
            names.append(Item(key=f"s:edge:{it.path}:1:{nm}", kind="name", sub="screen", name=nm, path=it.path,
                              href=it.href, line=1))
    for k in range(700):
        src = rnd.choice(edge)
        nm = _stem(rnd)
        sub = rnd.choice(["T", "M", "M", "F"])
        line = 10 + k
        names.append(Item(key=f"s:edge:{src.path}:{line}:{nm}", kind="name", sub=sub, name=nm, path=src.path,
                          href=f"{src.href}#L{line}", line=line))
    for n in range(420):
        title = " ".join(rnd.choice(_HAN) if rnd.random() < 0.6 else _word(rnd) for _ in range(rnd.randint(1, 4)))
        issues.append(Item(key=f"i:{n}", kind="rec", sub="issue", name=title, path="", href=f"/issues/{n}"))
    # 경로가 `/` 로 끝나는 관제소 화면 항목
    for path, nm in (("/issues/", "이슈 화면"), ("/code/", "코드 화면"), ("/", "첫 화면"), ("/live/", "live screen")):
        issues.append(Item(key=f"a:{path}", kind="act", sub="screen", name=nm, path=path, href=path))
    # 두 갈래에 같은 키 — 똑같은 항목 둘, 그리고 이름 길이가 다른 둘(앞 갈래 쪽이 더 길다)
    for src in rnd.sample(edge, 15):
        outside.append(src)
    for src in rnd.sample(edge, 5):
        issues.append(src._replace(name=src.name[:2] or "q"))
    names.append(issues[3]._replace(name=issues[3].name + " 연장"))
    # 조각을 건너는 동점 — 접기 짝 후보가 두 갈래에 있고 뒤 갈래 쪽 키가 앞선다(`:1:` < `:9:`), 키까지 같은 사본 짝이
    # 두 갈래에 다른 객체로 있다(원본 고르기 `_pref` 가 같아 묶음 안 순서가 가른다)
    for it in [e for e in edge if e.path.endswith(".java")][:6]:
        stem = it.name.rsplit(".", 1)[0]
        names.append(Item(key=f"s:edge:{it.path}:9:{stem}", kind="name", sub="T", name=stem, path=it.path,
                          href=it.href + "#L9", line=9))
        issues.append(Item(key=f"s:edge:{it.path}:1:{stem}", kind="name", sub="T", name=stem, path=it.path,
                           href=it.href + "#L1", line=1))
    for it in [e for e in edge if e.path.endswith((".png", ".md", ".txt", ".js"))][:6]:
        outside.append(it._replace(href=it.href + "?copy"))
    return [edge, claude, names, issues, outside]


_PARTS = _parts()
_ALL = [it for p in _PARTS for it in p]


@pytest.fixture(scope="module")
def pair():
    single = NameIndex(_ALL, copy_places=CP).warm()
    multi = NameIndex(segments=[Segment(p, copy_places=CP).warm() for p in _PARTS], copy_places=CP).warm()
    return single, multi


QUERIES = ["a", "e", "s", "x", "ab", "ed", "ma", "abc", "srv", "cse", "EdgeS", "EdgeService", "HoldMain",
           "edge service", "hold a", "main java", "a/b", "src/main", "ui/", "/", "/issues", "arch*png", "e*java",
           "ㅎㄱ", "ㅎㄱㅅ", "ㄱㅅ", "rhkswpth", "gkqrurtjs", "관제", "합격선", "servce", "devcie", "releay",
           "Main.java:12", "edge#L3", "copy", "config.xml", "이슈"]


def _filters():
    return [dict(), dict(kinds={"file"}), dict(subs={"T"}), dict(drop={("file", "edge")}),
            dict(scope=_Scope("src/")), dict(inc=True), dict(kinds={"file"}, inc=True, scope=_Scope("a/"))]


def _row(h):
    return (h.item.key, h.grade, h.gap, h.spans, h.copies, tuple(c.key for c in h.copies_at), h.alt,
            h.folded.key if h.folded else None)


def _ids(h):
    """행이 가리키는 항목 객체들 — 키가 같은 다른 객체(사본 짝)를 가른다. 두 색인은 같은 항목 객체를 쓴다."""
    return (id(h.item), tuple(id(c) for c in h.copies_at), id(h.folded) if h.folded else None)


def _same(a, b):
    assert [_row(h) for h in a.rows] == [_row(h) for h in b.rows]
    assert [_ids(h) for h in a.rows] == [_ids(h) for h in b.rows]
    assert (a.note, a.cut, a.line, a.examined) == (b.note, b.cut, b.line, b.examined)


def test_data_has_the_hard_cases(pair):
    """동치 시험이 재는 자리가 합성 항목에 실제로 든다 — 갈래를 건너는 사본·접기·같은 키·`/` 로 끝나는 경로."""
    single, multi = pair
    assert len(single) == len(multi) == len(_ALL) and 2500 <= len(_ALL) <= 3500
    off = {it.key: k for k, p in enumerate(_PARTS) for it in p}
    groups = [single._members(g) for g in range(len(single._gkeys))]
    cross_groups = [g for g in groups if len({off[single.items[i].key] for i in g}) > 1]
    assert cross_groups
    assert any(single.items[p].sub == "T" for p in single._fold.values())
    assert any(single.items[p].sub == "screen" for p in single._fold.values())
    keys = [it.key for it in _ALL]
    assert len(keys) - len(set(keys)) >= 20
    assert any(it.kind == "act" and it.path.endswith("/") for it in _ALL)
    assert any(it.place in CP for it in _ALL)
    assert any(single.search("a", **f).rows for f in _filters())


def test_segmented_search_equals_single(pair):
    single, multi = pair
    for q in QUERIES:
        for f in _filters():
            for limit in (50, 7):
                a = single.search(q, limit=limit, **f)
                b = multi.search(q, limit=limit, **f)
                try:
                    _same(a, b)
                except AssertionError:
                    raise AssertionError(f"q={q!r} f={f} limit={limit}")


def test_cross_segment_ties_follow_global_order(pair):
    """갈래를 건너는 동점이 전역 순서대로 갈린다 — 접기 짝은 뒤 갈래에 있어도 전역 순서가 앞인 후보(`:1:`), 키까지 같은
    사본 짝은 앞 갈래 객체가 원본이고 뒤 갈래 객체가 사본 자리에 선다."""
    single, multi = pair
    edge, _claude, _names, issues, outside = _PARTS
    folds = [it for it in issues if it.kind == "name" and ":1:" in it.key]
    copies = [it for it in outside if it.href.endswith("?copy")]
    assert len(folds) == 6 and len(copies) == 6
    for p in folds:
        stem_file = p.path.rsplit("/", 1)[-1]
        for q in (p.name, stem_file):
            a, b = single.search(q, limit=50), multi.search(q, limit=50)
            _same(a, b)
        row = next(h for h in multi.search(p.name, limit=50).rows if h.folded is not None and h.folded.path == p.path)
        assert row.item is p
    for c in copies:
        a, b = single.search(c.name, limit=50), multi.search(c.name, limit=50)
        _same(a, b)
        row = next(h for h in b.rows if any(x is c for x in (h.item, *h.copies_at)))
        orig = next(it for it in edge if it.key == c.key)
        seq = [id(x) for x in (row.item, *row.copies_at)]
        assert seq.index(id(orig)) < seq.index(id(c))


def test_equal_keys_across_segments_scan_in_segment_order():
    """(이름 길이, 키) 가 같은 항목이 두 갈래에 있으면 앞 갈래 것을 먼저 매긴다 — `limit` 에서 멈출 때 어느 쪽이 남는지가
    갈린다. 뒤 갈래에 그보다 앞선 항목(`i:0`)이 있어 뒤 갈래 구간이 먼저 열리는 꼴이다."""
    c = Item(key="i:1", kind="rec", sub="issue", name="zzqc", href="/issues/1")
    a = Item(key="i:0", kind="rec", sub="issue", name="zzqa", href="/issues/0")
    b = Item(key="i:1", kind="rec", sub="issue", name="zzqb", href="/issues/1")
    parts = [[c], [a, b]]
    single = NameIndex([c, a, b]).warm()
    multi = NameIndex(segments=[Segment(p) for p in parts]).warm()
    for limit in (1, 2, 3):
        _same(single.search("zzq", limit=limit), multi.search("zzq", limit=limit))
    assert [h.item for h in multi.search("zzq", limit=2).rows] == [a, c]


def test_chosung_rows_follow_global_order():
    """초성 갈래도 후보를 전역 순서로 매긴다 — 같은 짝으로 접히는 파일이 둘이면 나중에 매긴 것이 접힌 파일로 남는다(`_finish`).
    키가 앞서는 파일(`…:a`)이 뒤 갈래에 있고, 앞 갈래에는 전역 순서가 더 앞인 이슈도 있어 앞 갈래 구간이 둘로 갈린다 —
    조각마다 통째로 이으면 순서가 뒤집힌다."""
    path = "src/합격선.java"
    first = Item(key=f"f:edge:{path}:z", kind="file", sub="edge", name="합격선.java", path=path, href="/z", place="edge")
    later = Item(key=f"f:edge:{path}:a", kind="file", sub="edge", name="합격선.java", path=path, href="/a", place="edge")
    typ = Item(key=f"s:edge:{path}:1:합격선", kind="name", sub="T", name="합격선", path=path, href="/t", line=1)
    issue = Item(key="i:1", kind="rec", sub="issue", name="합격선", href="/issues/1")
    parts = [[first, issue], [typ], [later]]
    single = NameIndex([it for p in parts for it in p]).warm()
    multi = NameIndex(segments=[Segment(p) for p in parts]).warm()
    a, b = single.search("ㅎㄱㅅ"), multi.search("ㅎㄱㅅ")
    _same(a, b)
    row = next(h for h in b.rows if h.item is typ)
    assert row.folded is first


def test_segmented_typing_with_prev_equals_single(pair):
    single, multi = pair
    for word in ("EdgeService", "holdmain", "관제소", "ㅎㄱㅅ", "src/main/a", "edge serv", "configXml"):
        for f in (dict(), dict(kinds={"file"}), dict(inc=True)):
            pa = pb = None
            for k in range(1, len(word) + 1):
                q = word[:k]
                a = single.search(q, prev=pa, limit=20, **f)
                b = multi.search(q, prev=pb, limit=20, **f)
                try:
                    _same(a, b)
                except AssertionError:
                    raise AssertionError(f"q={q!r} f={f}")
                pa, pb = a.memo, b.memo


def test_item_returns_last_duplicate_key(pair):
    single, multi = pair
    keys = {it.key for it in _ALL}
    for k in keys:
        assert multi.item(k) is single.item(k), k
    assert multi.item("f:nope") is None and single.item("f:nope") is None
    # 이름 길이가 다른 같은 키 — 전역 순서의 마지막(이름이 더 긴 앞 갈래 항목)이다
    dup = next(it for it in reversed(_PARTS[3]) if it.key.startswith("f:edge:"))
    assert len(single.item(dup.key).name) > len(dup.name) and multi.item(dup.key) is single.item(dup.key)


def test_scope_files_and_subs_of_equal(pair):
    single, multi = pair
    for prefix in ("src/", "a/", "copy/", "nope/", ""):
        for inc in (False, True):
            assert multi.scope_files(_Scope(prefix), inc) == single.scope_files(_Scope(prefix), inc), (prefix, inc)
    assert single.scope_files(_Scope("copy/"), True) > single.scope_files(_Scope("copy/"), False)
    for kind in ("file", "name", "rec", "act", "none"):
        assert multi.subs_of(kind) == single.subs_of(kind)


class _CountCancel:
    """`is_set()` 을 `n` 번째 부를 때부터 켠다 — 마감이 검색의 정해진 자리에서 오게 한다."""

    def __init__(self, n):
        self.n = n
        self.calls = 0

    def is_set(self):
        self.calls += 1
        return self.calls >= self.n


def test_deadline_cut_during_merge(pair):
    single, multi = pair
    past = time.monotonic() - 1
    for q in ("e", "a", "ㅎㄱ", "src/main"):
        r = multi.search(q, deadline=past, limit=30)
        assert r.cut is True and 0 <= len(r.rows) <= 30
    # 중간에 끊겨도 같다 — 묶음(1,000개)마다 보는 자리가 두 색인에서 같은 차례다
    for q in ("e", "a", "s", "ab", "servce"):
        for n in range(2, 12):
            a = single.search(q, cancel=_CountCancel(n), limit=2000)
            b = multi.search(q, cancel=_CountCancel(n), limit=2000)
            _same(a, b)
    # 그 가운데 하나는 여러 조각에 걸친 후보를 합쳐 매기던 묶음(1,000개) 사이에서 끊긴 것이다
    full = multi.search("e", limit=2000)
    a = multi.search("e", cancel=_CountCancel(8), limit=2000)
    assert a.cut is True and 1000 <= a.examined < full.examined and 0 < len(a.rows) < len(full.rows)


def _typo_parts():
    """오타 질의의 후보가 조각 셋에 걸쳐 2,100개 — 키가 조각을 번갈아(`k0000` 은 0, `k0001` 은 1 …) 전역 순서가 조각 순서와 다르다.
    이름 길이가 같아(`service`) 전역 순서는 키 순서다. 짝 둘(`a/…`·`b/…` 경로)은 같은 이름·크기라 사본 묶음이다."""
    parts = [[], [], []]
    for n in range(2100):
        parts[n % 3].append(Item(key=f"f:edge:k{n:04d}", kind="file", name="service", path=f"d{n}/service", size=n))
    return parts


def test_typo_scan_follows_global_order_across_segments():
    """`_typo` 가 후보를 전역 순서로 훑는다 — 마감이 후보 묶음(1,000개) 사이에서 끊어도 통짜 색인과 같은 행·`cut`·`examined`.
    `_order` 대신 비트(조각) 순서로 훑으면 끊긴 자리에서 든 후보가 달라진다(변이로 확인)."""
    parts = _typo_parts()
    single = NameIndex([it for p in parts for it in p], copy_places=CP).warm()
    multi = NameIndex(segments=[Segment(p, copy_places=CP).warm() for p in parts], copy_places=CP).warm()
    cuts = 0
    for n in range(12, 19):                               # 앞 ~14번은 직접 맞춤 패스가 쓴다 — 오타 패스가 묶음 사이에서 끊기는 자리는 15·16
        a = single.search("servce", cancel=_CountCancel(n), limit=2000)
        b = multi.search("servce", cancel=_CountCancel(n), limit=2000)
        _same(a, b)
        if a.cut and a.note and a.note["kind"] == "typo":
            cuts += 1
            assert 0 < len(a.rows) < 2100
    assert cuts >= 2
    # 끝까지 훑으면 전부
    full = multi.search("servce", limit=2000)
    assert full.note["kind"] == "typo" and not full.cut
    _same(single.search("servce", limit=2000), full)


def test_copy_places_mismatch_raises():
    with pytest.raises(ValueError):
        NameIndex(segments=[Segment(_PARTS[0], copy_places=())], copy_places=CP)
    with pytest.raises(ValueError):
        NameIndex(segments=[Segment(_PARTS[0], copy_places=CP), Segment(_PARTS[4], copy_places=("x",))],
                  copy_places=CP)
    ok = NameIndex(segments=[Segment(_PARTS[0], copy_places=CP)], copy_places=CP)
    assert len(ok) == len(_PARTS[0])


def test_segment_keeps_source_object_and_empty_segments():
    src = list(_PARTS[1])
    seg = Segment(src, copy_places=CP)
    assert seg.src is src and seg.n == len(src) and seg.warm() is seg
    empty = Segment([], copy_places=CP)
    ix = NameIndex(segments=[empty, seg, Segment([], copy_places=CP)], copy_places=CP).warm()
    one = NameIndex(src, copy_places=CP).warm()
    for q in ("a", "ed", "src/main", "servce"):
        _same(ix.search(q), one.search(q))


def _tracked_containers(roots, skip):
    """`roots` 에서 닿는 GC 추적 자료 컨테이너(튜플·목록·사전·집합) 수 — `skip` 형의 객체(항목)는 세지도 따라가지도 않는다."""
    import gc
    data = (tuple, list, dict, set, frozenset)
    seen, stack, n = set(), list(roots), 0
    while stack:
        o = stack.pop()
        if id(o) in seen or isinstance(o, skip) or type(o) not in data or not gc.is_tracked(o):
            continue
        seen.add(id(o))
        n += 1
        stack.extend(gc.get_referents(o))
    return n


def test_long_lived_tables_are_not_gc_tracked():
    """조각·색인이 오래 드는 번호·이름 목록은 튜플이라 GC 가 한 번 훑은 뒤 추적을 끊는다(이슈 #2150 수리 2회차) —
    목록으로 두면 경로·글자·묶음마다 추적 컨테이너가 남아(라이브 크기에서 19만 개·참조 550만) 검색 중 GC 한 번이 수십 ms 로
    튀었다. 항목 수에 비례하는 추적 컨테이너가 없어야 한다(항목 자체는 빼고 센다)."""
    import gc
    segs = [Segment(p, copy_places=CP).warm() for p in _PARTS]
    ix = NameIndex(segments=segs, copy_places=CP).warm()
    for q in ("a", "ed", "src/main", "servce", "ㅎㄱ", "CSE", "edge*xml"):
        ix.search(q)
    gc.collect()
    gc.collect()        # GIL 없는 파이썬은 튜플을 든 튜플의 추적을 한 바퀴 늦게 끊는다(이슈 #20670)
    roots = [v for s in segs for k, v in vars(s).items() if k != "src"]
    roots += [v for k, v in vars(ix).items() if k != "_segs"]
    n = _tracked_containers(roots, Item)
    # 남는 것은 조각마다 몇 개인 사전·캐시뿐이다(이 시험 크기에서 117 — 목록으로 두던 때는 5,750)
    assert sum(len(p) for p in _PARTS) > 2000 and n < 300, n


def _numbers(seg):
    """조각의 표들이 든 번호 객체 전부."""
    seg.warm()
    out = list(seg._sid)
    for d in (*seg._tables.values(), seg._by_path, seg._bylen, seg.size_groups):
        out += [i for ids in d.values() for i in ids]
    return out + [i for ids in seg._dirs[2] for i in ids]


def test_tables_share_one_object_per_number_and_lower_name():
    """표마다 번호를, 이미 소문자인 이름마다 소문자 이름을 새로 만들지 않는다(이슈 #20670) — 다시 지은 조각도 같은 번호를 쓴다."""
    items = [Item(f"f:edge:d{i % 7}/n{i}.md", "file", "edge", f"n{i}.md" if i % 2 else f"N{i}.md", f"d{i % 7}/n{i}.md",
                  size=i % 5) for i in range(900)]
    a, b = Segment(items), Segment(list(items))
    nums = _numbers(a) + _numbers(b)
    assert max(nums) == 899
    assert len({id(i) for i in nums}) == 900
    assert all(l is n for n, l in zip(a._names, a._low) if n == l) and "n1.md" in a._names
    assert [l for l in a._low] == [n.lower() for n in a._names]
