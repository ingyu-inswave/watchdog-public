"""실측 하네스 `tests/live/search_bench.py` 의 순수 함수(이슈 #1409 T0) — 정답 표 뽑기·경로 견주기·상위 3 고르기.

하네스는 pytest 가 줍지 않는 자리(`tests/live/`)라 파일 경로로 싣는다. 라이브 기록·콘솔에는 닿지 않는다.
"""
import importlib.util
import json
import os

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live", "search_bench.py")
if not os.path.exists(_PATH):  # 발행 트리는 tests/live 를 싣지 않는다 — 하네스가 없으면 이 파일도 뜻이 없다
    import pytest
    pytest.skip("tests/live/search_bench.py 없음(발행 트리)", allow_module_level=True)
_spec = importlib.util.spec_from_file_location("search_bench_t", _PATH)
sb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sb)


# ── 경로 견주기 ─────────────────────────────────────────────────────────────────

def test_norm_code_drops_ref_query_and_line_anchor():
    assert sb.norm_href("/code/edge/develop/blob/a/B.java?q=x#L12") == "/code/edge/blob/a/B.java"
    assert sb.norm_href("/code/edge/i1385-sse/blob/a/B.java") == "/code/edge/blob/a/B.java"


def test_norm_code_unquotes_encoded_slashes_but_keeps_ref_one_segment():
    """`codeview.url` 은 ref 를 `safe=""` 로 싸서 `/` 든 브랜치도 한 마디다 — 경로는 `%2F` 로 올 수 있다."""
    got = sb.norm_href("/code/edge/feat%2Fx/blob/webapp-manager%2Fsrc%2FConfigKey.java#L640")
    assert got == "/code/edge/blob/webapp-manager/src/ConfigKey.java"


def test_norm_is_idempotent_and_leaves_other_paths_plain():
    for h in ("/code/edge/develop/blob/a/b.py#L3", "/issues/12?x=1", "/issues/12/report/7#top",
              "/meetings/20261015-kb"):
        once = sb.norm_href(h)
        assert sb.norm_href(once) == once
    assert sb.norm_href("/issues/12?x=1") == "/issues/12"
    assert sb.norm_href("/issues/12/report/7#top") == "/issues/12/report/7"
    assert sb.norm_href("") == ""


# ── 「결과를 연」 GET ──────────────────────────────────────────────────────────

def test_open_paths_follow_the_rule():
    yes = ["/code/edge/develop/blob/a.py", "/code/claude/main/blob/x/y.md?q=1", "/issues/12",
           "/issues/12/report/3", "/sessions/0f3a9c21-aaaa", "/ai/s/claude-code/0f3a9c21-aaaa",
           "/meetings/20261015-kb", "/decisions", "/decisions?x=1", "/decisions/4", "/memos/m1",
           "/projects/kb"]
    no = ["/issues/12/panel", "/issues/12/sessionchat", "/issues/12/file/3", "/issues/12?chrome=0",
          "/search/hits?q=a", "/code/edge/develop/tree/a", "/sessions/list", "/sessions/steps?x=1",
          "/meetings/20261015-kb/clip/s1.wav", "/decisions/4/answer", "/ai/s/claude-code/x/events",
          "/meetings", "/"]
    assert [p for p in yes if not sb.is_open(p)] == []
    assert [p for p in no if sb.is_open(p)] == []


# ── 정답 표 ─────────────────────────────────────────────────────────────────────

def _log(*rows):
    return [f"2026-10-01 {t} {m} {p} hdr_token=N -> {c}\n" for t, m, p, c in rows]


def test_truth_first_open_within_60s_before_another_search():
    lines = _log(("10:00:00", "GET", "/search/hits?q=abc&tab=all", 200),
                 ("10:00:01", "GET", "/issues/5/panel", 200),            # 조각 — 연 것 아님
                 ("10:00:02", "GET", "/issues/5", 200),                  # 첫 「연」 GET
                 ("10:00:03", "GET", "/issues/6", 200),
                 ("10:01:00", "GET", "/search/hits?q=late&tab=all", 200),
                 ("10:02:01", "GET", "/issues/7", 200),                  # 61초 뒤 — 없음
                 ("10:03:00", "GET", "/search/hits?q=cut&tab=all", 200),
                 ("10:03:01", "GET", "/search?q=cut2", 200),             # 다른 검색이 끼었다
                 ("10:03:02", "GET", "/issues/8", 200))
    got = sb.truth_events(lines)
    assert got["events"] == [("abc", "/issues/5")]
    assert got["searches"] == 3


def test_truth_ignores_errors_chrome_hits_and_post():
    lines = _log(("10:00:00", "GET", "/search/hits?q=a", 200),
                 ("10:00:01", "POST", "/issues/5", 200),
                 ("10:00:02", "GET", "/issues/5", 404),
                 ("10:00:03", "GET", "/issues/5?chrome=0", 200),
                 ("10:00:04", "GET", "/code/edge/develop/blob/x%2Fy.py?q=a", 200))
    assert sb.truth_events(lines)["events"] == [("a", "/code/edge/blob/x/y.py")]


def test_truth_later_search_of_same_query_takes_the_open():
    """`jump=1` 빠른 조각 뒤 전체 조각처럼 같은 질의가 이어 오면 연 것은 마지막 요청 몫이다(한 번만 센다)."""
    lines = _log(("10:00:00", "GET", "/search/hits?q=%2312&tab=all&jump=1", 200),
                 ("10:00:00", "GET", "/search/hits?q=%2312&tab=all", 200),
                 ("10:00:02", "GET", "/issues/12", 200))
    assert sb.truth_events(lines)["events"] == [("#12", "/issues/12")]


def test_truth_table_picks_most_opened_path_per_query():
    events = [("a", "/issues/1"), ("a", "/issues/2"), ("a", "/issues/2"), ("b", "/issues/9"),
              ("zz", "/issues/3")]
    rows = sb.truth_table(events, ["a", "b", "c"])
    assert rows == [("a", "/issues/2", 2), ("b", "/issues/9", 1)]


def test_truth_tsv_round_trip(tmp_path):
    p = tmp_path / "t.tsv"
    sb.write_truth(str(p), [("머지 큐", "/issues/2", 2), ("#12", "/code/edge/blob/a b.py", 1)], ["# 머리"])
    assert p.read_text(encoding="utf-8").startswith("# 머리\n")
    assert sb.load_truth(str(p)) == {"머지 큐": "/issues/2", "#12": "/code/edge/blob/a b.py"}


# ── 상위 3 ──────────────────────────────────────────────────────────────────────

def test_hits_top_follows_document_order_of_rows():
    html = ('<div id="hits" data-go="/issues/3"><div class="card"><a class="row" href="/issues/3">'
            '<div class="row-main">x</div></a></div><div class="card"><div class="rows">'
            '<a class="row" href="/code/edge/develop/blob/a.py?q=a#L2"><div class="row-main"></div></a>'
            '<div class="row"><div class="row-main">세션(주소 없음)</div></div>'
            '<a class="row" href="/issues/9">y</a></div>'
            '<p class="meta"><a href="/search?q=a&amp;tab=file">더 보기 →</a></p></div></div>')
    assert sb.hits_rows(html) == ["/issues/3", "/code/edge/develop/blob/a.py?q=a#L2", "", "/issues/9"]


def test_stream_order_is_contributor_order_not_arrival():
    chunks = [{"contrib": "text", "items": [{"href": "/issues/1"}]},
              {"contrib": "code", "items": [{"href": "/code/edge/develop/blob/c.py#L1"}]},
              {"contrib": "jump", "items": []},
              {"contrib": "file", "items": [{"href": "/code/edge/develop/blob/f.py"}, {"href": None}]}]
    assert sb.stream_rows(chunks) == ["/code/edge/develop/blob/f.py", "", "/issues/1",
                                      "/code/edge/develop/blob/c.py#L1"]


def test_stream_order_is_the_stage1_baseline():
    """T0 기준은 1단계 배포본(329249dfe)의 `searchstream.CONTRIBUTORS` 순서로 쟀다 — 2단계가 기여자를 바꿔도 기준
    재생과 견줄 수 있게 하네스는 그 순서를 얼려 든다(2단계 순서는 T13 이 `searchrank.key` 로 따로 낸다)."""
    assert sb.STREAM_ORDER == ("jump", "file", "symbol", "text", "talk", "session", "code")


def test_screen_rows_follow_the_window_order():
    """2단계 창 순서(T13) — 위쪽 묶음은 순위 열쇠, 본문(code·text 등급 2+)·대화(talk·session)는 그 밑. 같은 키는 먼저
    온 행 하나. 자판 변환이 원 결과면(note.primary) 질의 꼴을 바꾼 말로 잰다(정확 일치 `dev` 가 위)."""
    chunks = [{"contrib": "talk", "items": [{"key": "t1", "kind": "talk", "href": "/talk/1", "grade": 0}]},
              {"contrib": "text", "items": [{"key": "i:5", "kind": "issue", "href": "/issues/5", "grade": 2},
                                            {"key": "i:6", "kind": "issue", "href": "/issues/6", "grade": 1}]},
              {"contrib": "name", "note": {"kind": "layout", "from": "ㅇㄷㅍ", "to": "dev", "primary": True},
               "items": [{"key": "f:a", "kind": "file", "href": "/f/a", "title": "devtools.md", "grade": 1},
                         {"key": "s:b", "kind": "type", "href": "/s/b", "title": "Dev", "grade": 0},
                         {"key": "i:6", "kind": "issue", "href": "/issues/6-dup", "grade": 0}]},
              {"contrib": "code", "items": [{"key": "c1", "kind": "code", "href": "/code/x#L1", "grade": 0}]}]
    assert sb.screen_rows(chunks, "ㅇㄷㅍ") == ["/s/b", "/f/a", "/issues/6", "/code/x#L1", "/issues/5", "/talk/1"]


def test_top3_score_counts_only_truth_queries():
    truth = {"a": "/issues/2", "b": "/code/edge/blob/x.py", "c": "/issues/7"}
    tops = {"a": ["/issues/1", "/issues/2?x", "/issues/3"],
            "b": ["/code/edge/develop/blob/x.py#L4"],
            "c": ["/issues/1", "/issues/2", "/issues/3", "/issues/7"],     # 4번째 — 상위 3 밖
            "d": ["/issues/9"]}
    got = sb.top3_score(tops, truth)
    assert (got["matched"], got["denominator"]) == (2, 3)
    assert got["missed"] == ["c"]


def test_load_queries_is_the_frozen_230():
    assert len(sb.load_queries()) == 230
    assert json.loads(json.dumps(sb.load_queries()[0])) == "머지"
