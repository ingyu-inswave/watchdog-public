"""통합검색 — 문장 꼴 질의(이슈 #1720 ①②) 서버 몫.

① 코드 갈래가 0줄일 때만 다시 찾는다 — ⓐ 끝 문장부호·따옴표를 떼고, ⓑ 그래도 0줄이고 낱말이 둘 이상이면 낱말이 모두 든
줄(차례 무관). 맞는 줄이 있는 길은 한 번만 찾는다(#1435 의 hit 경로 그대로).
② 「구」(질의 전체가 글자 그대로 든 행)를 서버가 행 칸 `phrase` 로 단다 — 코드 정확 줄은 그 자체로, 본문 색인·대화 행은
발췌에서 잰다(발췌가 구 자리를 먼저 짚는다). 한 낱말 질의는 따지지 않는다.
코드 갈래는 진짜 rg 로 임시 디렉터리를 찾는다(rg 가 없으면 건너뛴다)."""
import json
import os
import shutil
import threading
import urllib.parse

import pytest

import search
import searchq
import searchstream
import textindex
from helpers import index_docs

_REAL = searchstream.CONTRIBUTORS
SENT = "주변기기 공유가 꺼져 있다"


@pytest.fixture(autouse=True)
def _roomy(monkeypatch):
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        tuple(c._replace(soft_ms=max(c.soft_ms, 5000)) for c in _REAL))


def _need_rg():
    if not shutil.which("rg") and not os.path.exists("/usr/bin/rg"):
        pytest.skip("rg 없음")


@pytest.fixture
def tree(tmp_path):
    """작은 코드 트리 — 정확한 문장이 든 줄 둘, 낱말만 흩어진 줄 하나."""
    _need_rg()
    src = tmp_path / "src" / "main"
    src.mkdir(parents=True)
    (src / "Ctl.java").write_text('x\n  throw of(404, "FEATURE", "주변기기 공유가 꺼져 있다");\n')
    (src / "Hold.java").write_text('y\n\n  bad("주변기기 공유가 꺼져 있다");\n')
    (src / "Doc.java").write_text('// 꺼져 있다면 주변기기 공유가 안 된다\nz\n')
    return str(tmp_path)


def _spy(monkeypatch):
    """`_grep_latest` 를 지나가는 호출의 질의를 적는다(진짜 rg 는 그대로 돈다)."""
    calls, real = [], search._grep_latest

    def spy(root, q, limit, head, **kw):
        calls.append((q, kw.get("pcre", False)))
        return real(root, q, limit, head, **kw)
    monkeypatch.setattr(search, "_grep_latest", spy)
    return calls


# ── searchq 다듬기 ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,want", [
    ("주변기기 공유가 꺼져 있다.", SENT), (f'"{SENT}."', SENT), (f"“{SENT}”", SENT), ("왜?!", "왜"),
    (f"  '{SENT}'  ", SENT), ("끝。", "끝"), ("foo", "foo"), ("a.b", "a.b"), ("...", ""),
])
def test_strip_punct(raw, want):
    assert searchq.strip_punct(raw) == want


def test_phrase_only_for_two_or_more_words():
    assert searchq.phrase(f"  주변기기   공유가 꺼져 있다. ") == SENT
    assert searchq.phrase("Foo  Bar!") == "foo bar"
    assert searchq.phrase("주변기기.") is None and searchq.phrase("") is None
    assert searchq.has_phrase(f"…, \"주변기기 공유가\n 꺼져 있다\");", SENT)          # 공백 덩어리는 하나로 본다
    assert searchq.has_phrase("FOO bar baz", "foo bar")
    assert not searchq.has_phrase("주변기기 공유가 켜진 사이트", SENT)
    assert not searchq.has_phrase("anything", None)


# ── ① 코드 다시 찾기 ────────────────────────────────────────────────────────────

def test_hit_path_searches_once(tree, monkeypatch):
    """맞는 줄이 있으면 한 번만 찾는다 — 다시 찾기는 0줄일 때만이다."""
    calls = _spy(monkeypatch)
    hits, used, note = search.code_grep(tree, SENT, 50, None, partial=True, err=[])
    assert sorted(h[0] for h in hits) == ["src/main/Ctl.java", "src/main/Hold.java"]
    assert used == SENT and note is None
    assert calls == [(SENT, False)]


def test_trailing_dot_is_stripped_and_retried(tree, monkeypatch):
    calls = _spy(monkeypatch)
    hits, used, note = search.code_grep(tree, SENT + ".", 50, None, partial=True, err=[])
    assert sorted(h[0] for h in hits) == ["src/main/Ctl.java", "src/main/Hold.java"]
    assert used == SENT
    assert note == {"kind": "strip", "from": SENT + ".", "to": SENT}
    assert [c[0] for c in calls] == [SENT + ".", SENT]                    # 대비 — 첫 찾기는 0줄이었다


def test_all_words_fallback_any_order(tree, monkeypatch):
    """정확한 줄이 없으면 낱말이 모두 든 줄 — 차례는 안 본다. 자리는 낱말마다다(대안 묶음의 통째 자리가 아니다)."""
    calls = _spy(monkeypatch)
    q = "꺼져 있다 공유가 주변기기."
    hits, used, note = search.code_grep(tree, q, 50, None, partial=True, err=[])
    assert used is None and note == {"kind": "loose", "words": ["꺼져", "있다", "공유가", "주변기기"]}
    assert sorted(h[0] for h in hits) == ["src/main/Ctl.java", "src/main/Doc.java", "src/main/Hold.java"]
    doc = next(h for h in hits if h[0].endswith("Doc.java"))
    assert sorted(doc[2][s:e] for s, e in doc[3]) == sorted(["꺼져", "있다", "주변기기", "공유가"])
    assert len(calls) == 3 and calls[-1][1] is False                      # 넷은 차례 바꿈 대안 묶음(기본 엔진)


def test_all_words_fallback_honours_word_and_case(tree):
    """낱말 단위면 `공유` 가 `공유가` 에 안 걸린다. 대소문자 구분이면 `ABC` 가 `abc` 에 안 걸린다."""
    hits, _u, _n = search.code_grep(tree, "공유 주변기기", 50, None, partial=True, err=[], word=True)
    assert hits == []
    hits, _u, note = search.code_grep(tree, "공유 주변기기", 50, None, partial=True, err=[])
    assert hits and note["kind"] == "loose"                                 # 대비 — 낱말 단위를 끄면 걸린다
    with open(os.path.join(tree, "src", "main", "Case.java"), "w") as f:
        f.write("abc def\n")
    assert search.code_grep(tree, "DEF ABC", 50, None, partial=True, err=[], case="s")[0] == []
    got = search.code_grep(tree, "DEF ABC", 50, None, partial=True, err=[], case="i")[0]
    assert [h[0] for h in got] == ["src/main/Case.java"]


def test_no_retry_with_regex_exact_or_cancel(tree, monkeypatch):
    calls = _spy(monkeypatch)
    assert search.code_grep(tree, "꺼져 있다 공유가 주변기기", 50, None, partial=True, err=[], regex=True)[0] == []
    assert len(calls) == 1                                                   # 정규식이면 다시 찾지 않는다
    del calls[:]
    assert search.code_grep(tree, "꺼져 있다 공유가 주변기기", 50, None, partial=True, err=[], exact=True)[0] == []
    assert len(calls) == 1                                                   # `"…"` 정확히 — 낱말 줄은 없다
    del calls[:]
    ev = threading.Event()
    ev.set()
    tok = search._CANCEL.set(ev)
    try:
        search.code_grep(tree, SENT + ".", 50, None, partial=True, err=[])
    finally:
        search._CANCEL.reset(tok)
    assert len(calls) == 1                                                   # 마감·취소 표식이 서면 다시 찾지 않는다


def test_loose_pattern_shapes():
    pat, pcre = search.loose_pattern(["a.b", "c"])
    assert not pcre and pat == r"a\.b.*c|c.*a\.b"
    pat, pcre = search.loose_pattern(["foo", "bar"], word=True)
    assert pat == r"\bfoo\b.*\bbar\b|\bbar\b.*\bfoo\b"
    pat, pcre = search.loose_pattern(list("abcdef"))
    assert pcre and pat == "^" + "".join(f"(?=.*{c})" for c in "abcdef")    # 여섯 이상은 PCRE2 앞보기
    assert search.loose_words('"a" b. a') == ["a", "b"] and search.loose_words("한낱말.") == []


def test_six_words_use_pcre(tree, monkeypatch):
    calls = _spy(monkeypatch)
    with open(os.path.join(tree, "src", "main", "Six.java"), "w") as f:
        f.write("one two three four five six\n")
    hits, _u, note = search.code_grep(tree, "six five four three two one", 50, None, partial=True, err=[])
    assert [h[0] for h in hits] == ["src/main/Six.java"] and note["kind"] == "loose"
    assert calls[-1][1] is True


# ── ①② 흘려보내기 코드 기여자 ───────────────────────────────────────────────────

class _Src:
    sha, spec = "abc", {"base": "develop"}

    def __init__(self, root):
        self.text_root = root

    def text_head(self):
        return "abc"


class _Shared:
    def __init__(self, root):
        self.root = root

    def code_source(self):
        return _Src(self.root)


def _code(tree, q, **kw):
    ctx = searchstream._Ctx(searchq.parse(q), "all", False, _Shared(tree), 0, **kw)
    return searchstream._code(ctx)


def _hq(href):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(href).query).get("q")


def test_code_rows_exact_are_phrase_and_carry_query(tree):
    items, _a, err, note = _code(tree, SENT)
    assert err is None and note is None and len(items) == 2
    assert all(it["phrase"] is True and it["loose"] is None for it in items)
    assert all(_hq(it["href"]) == [SENT] for it in items)
    one, _a, _e, _n = _code(tree, "주변기기")
    assert one and all(it["phrase"] is False for it in one)                # 한 낱말은 구를 따지지 않는다


def test_code_rows_stripped_carry_stripped_query(tree):
    items, _a, _e, note = _code(tree, SENT + ".")
    assert note["kind"] == "strip" and len(items) == 2
    assert all(_hq(it["href"]) == [SENT] and it["phrase"] for it in items)  # 코드 화면이 뗀 말을 짚는다


def test_code_rows_loose_are_marked_and_carry_no_query(tree):
    items, _a, _e, note = _code(tree, "꺼져 있다 공유가 주변기기")
    assert note["kind"] == "loose" and len(items) == 3
    assert all(it["loose"] is True and it["phrase"] is False for it in items)
    # 본문 묶음에서 본문 색인 행(등급 2~4) 위에 서도록 등급 1 을 단다 — 등급이 없으면 묶음 끝 「더 보기」 뒤로 숨는다
    assert all(it["grade"] == searchstream.LOOSE_GRADE == 1 for it in items)
    assert all(_hq(it["href"]) is None and it["href"].endswith(f"#L{it['line']}") for it in items)


def test_code_chunk_carries_note_and_empty_when_nothing(tree, monkeypatch):
    monkeypatch.setattr(search, "_code_source", lambda: _Src(tree))
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", tuple(c._replace(soft_ms=5000) for c in _REAL
                                                            if c.name == "code"))
    ch = [json.loads(b) for b in searchstream.response("꺼져 있다 공유가 주변기기", "body") if b.strip()]
    code = next(c for c in ch if c["contrib"] == "code")
    assert code["note"]["kind"] == "loose" and {it["loose"] for it in code["items"]} == {True}
    ch = [json.loads(b) for b in searchstream.response("없는말 하나 더", "body") if b.strip()]
    code = next(c for c in ch if c["contrib"] == "code")
    assert code["done"] and code["error"] is None and code["items"] == [] and code["note"] is None


# ── ② 본문 색인·대화 행의 구 ─────────────────────────────────────────────────────

def test_text_and_talk_rows_marked_by_phrase(monkeypatch):
    """구가 글자 그대로 든 행만 `phrase`. 발췌는 구 자리를 먼저 짚는다 — 첫 낱말이 글 머리에 있고 구가 300자 뒤에
    있어도 발췌가 구를 담는다. 낱말이 흩어진 행은 거짓이다. 한 낱말 질의는 칸을 안 채운다(null)."""
    pad = "가나다 " * 120
    index_docs([
        dict(kind="issue", key="i:1", title="이슈 하나", body=f"주변기기 얘기. {pad} 「{SENT}.」 를 찾았다",
             label="#1 이슈 하나", href="/issues/1"),
        dict(kind="issue", key="i:2", title="이슈 둘", body="주변기기 공유가 켜진 사이트에서 꺼져 있다 했다",
             label="#2 이슈 둘", href="/issues/2"),
        dict(kind=textindex.KIND_TALK, key="t:a", body=f"코드에는 \"{SENT}\" 가 두 곳", label="t",
             meta={"sid": "s1"}),
    ])
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", tuple(c._replace(soft_ms=5000) for c in _REAL
                                                            if c.name in ("text", "talk")))
    ch = {c["contrib"]: c for c in (json.loads(b) for b in searchstream.response(SENT + ".", "all") if b.strip())}
    rows = {it["key"]: it for c in ch.values() for it in c["items"]}
    assert rows["i:1"]["phrase"] is True and SENT in rows["i:1"]["loc"]
    assert rows["i:2"]["phrase"] is False
    assert rows["t:a"]["phrase"] is True
    ch = [json.loads(b) for b in searchstream.response("주변기기", "all") if b.strip()]
    assert {it["phrase"] for c in ch for it in c["items"]} == {None}


def test_snippet_prefers_phrase_probe():
    text = "주변기기 " + "x" * 400 + f" {SENT} 끝"
    assert SENT in textindex._snippet(text, ["주변기기", "공유가"], SENT)
    assert SENT not in textindex._snippet(text, ["주변기기", "공유가"])      # 대비 — 구가 없으면 첫 덩어리 자리
    assert textindex._probes(["a", "b"], "a b")[0] == "a b" and textindex._probes(["a"])[0] == "a"

