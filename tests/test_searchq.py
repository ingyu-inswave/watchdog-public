"""searchq — 통합검색 접두 문법(이슈 #346).

`#`심볼 `/`경로 `@`화면 `?`관제소 `"…"`정확 `경로:숫자`.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import searchq  # noqa: E402


def test_bare_query_is_everything():
    q = searchq.parse("SseEmitter")
    assert q.text == "SseEmitter" and q.kinds is None and not q.exact


def test_hash_is_symbols_and_types():
    q = searchq.parse("#CSES")
    assert q.text == "CSES" and set(q.kinds) == set("TMFD")


def test_slash_is_paths():
    q = searchq.parse("/cluster/service")
    assert q.text == "cluster/service" and q.path is True


def test_at_is_screens():
    q = searchq.parse("@userList")
    assert q.text == "userList" and set(q.kinds) == set("SX")



# 대문자로 시작하는 `@이름` 은 화면 이름 접두 그대로에 애너테이션 표(`anno`)를 단다(이슈 #1435 D5) — 대문자로 시작하는
# 화면 ID(`ProcessId`·`APP_NAME`)도 있어 이름 검색을 끊지 않는다. 코드 본문 갈래가 `@` 를 되붙여 찾는다.
@pytest.mark.parametrize("raw,text", [("@Scheduled", "Scheduled"), ("@RequestMapping", "RequestMapping"),
                                      ("@Scheduled.Inner", "Scheduled.Inner"), ("@APP_NAME", "APP_NAME"),
                                      ("@ Scheduled", "Scheduled")])
def test_at_capitalized_keeps_screen_and_marks_annotation(raw, text):
    q = searchq.parse(raw)
    assert q.text == text and set(q.kinds) == set("SX") and q.exact is False and q.anno is True


@pytest.mark.parametrize("raw,text", [
    ("@javax.annotation.PostConstruct", "javax.annotation.PostConstruct"),   # 소문자 시작
    ("@org.Foo", "org.Foo"),
    ("@userList", "userList"),
    ("@Scheduled(fixed", "Scheduled(fixed"),                                # 통째로 맞지 않는다
    ("@Schéduled", "Schéduled"),                                            # ASCII 만 — JS 사본과 같은 판정
])
def test_at_not_annotation_stays_screen_only(raw, text):
    q = searchq.parse(raw)
    assert q.text == text and set(q.kinds) == set("SX") and q.anno is False


def test_at_annotation_is_judged_after_line_tail():
    q = searchq.parse("@Scheduled:12")
    assert q.text == "Scheduled" and q.line == 12 and q.anno is True


def test_other_prefixes_never_mark_annotation():
    assert not any(searchq.parse(r).anno for r in ("#Scheduled", "Scheduled", '"@Scheduled"', "/Scheduled", "?Scheduled"))


def test_question_is_console():
    q = searchq.parse("?이슈")
    assert q.text == "이슈" and q.kinds == "console"


def test_quoted_is_exact_text():
    q = searchq.parse('"new SseEmitter("')
    assert q.text == "new SseEmitter(" and q.exact is True


def test_path_colon_line():
    q = searchq.parse("Foo.java:88")
    assert q.text == "Foo.java" and q.line == 88


def test_prefix_only_has_empty_text():
    q = searchq.parse("#")
    assert q.text == "" and set(q.kinds) == set("TMFD")


def test_colon_without_number_is_not_a_line():
    q = searchq.parse("a:b")
    assert q.text == "a:b" and q.line is None


# ── 검색 정규화(판 B Task 6: ai_sessions 에서 올라왔다) ─────────────────────

def test_normalize_search_matches_engine_semantics():
    # 엔진 normalizeSearchText 동치 — 소문자·NFKC·구분자([_./\-])와 비문자 → 공백
    assert searchq.normalize_search("Foo_bar/baz.qux-x") == "foo bar baz qux x"
    assert searchq.normalize_search("한글 검색어!") == "한글 검색어"
    assert searchq.normalize_search("  ") == ""
    assert searchq.normalize_search(None) == ""


def test_parse_search_terms_dedupes_and_caps():
    assert searchq.parse_search_terms("a b a c") == ["a", "b", "c"]
    many = " ".join(f"t{i}" for i in range(20))
    assert len(searchq.parse_search_terms(many)) == 12


def test_normalize_search_memo_keeps_semantics_and_tolerates_non_str():
    """정규화는 순수 함수라 입력 문자열로 메모한다(2026-09-05 — 관제소 레인이
    질의마다 본문 800KB 를 정규화해 `tab=all` 이 255ms 였다). 캐시가 결과를
    바꾸지 않고, None·비문자열 관용도 그대로여야 한다."""
    f = searchq.normalize_search
    assert f(None) == "" and f("") == ""
    assert f(123) == "123"                       # str() 강제 — 해시 불가 인자가 캐시로 새지 않는다
    for s in ("Cluster/Sse-Emitter", "  A_b.c  ", "한글 검색어"):
        assert f(s) == f(s)                      # 두 번째는 캐시 — 같은 값
    assert f("Cluster/Sse-Emitter") == "cluster sse emitter"
    assert searchq._normalize_search.cache_info().hits > 0
