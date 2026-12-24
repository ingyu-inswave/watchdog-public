"""본문 색인 질의(이슈 #1382 T1) — `textindex.search` 의 매칭·등급·상한·마감과 읽기 전용 연결.

설계 `specs/2026-10-30-console-search-everywhere-v2-design.md` 4.3·4.4, 9.3 의 1단계 그물 둘
(FTS5 질의 이스케이프, LIKE 와일드카드), 계획 `plans/2026-10-30-search-v2-p1-1382.md` 결정 8."""
import os
import sqlite3
import time

import pytest

import config
import indexer
import textindex
from helpers import index_docs

ISSUE = textindex.KIND_ISSUE
REPORT = textindex.KIND_REPORT


def _doc(key, title="", body="", diff="", kind=ISSUE, **kw):
    return dict(kind=kind, key=key, title=title, body=body, diff=diff,
                label=kw.pop("label", title or key), href=kw.pop("href", f"/x/{key}"), **kw)


def _keys(res):
    return [h.key for h in res.hits]


def _search(q, kinds=(ISSUE,), **kw):
    return textindex.search(q, kinds=kinds, **kw)


# ── 9.3 그물: FTS5 질의 이스케이프 ────────────────────────────────────────────────

def test_fts5_operators_in_input_are_literal():
    """사용자 입력은 FTS5 문법이 아니다 — 따옴표·연산자·괄호·별표·빼기가 오류도 연산자도 되지 않는다."""
    index_docs([
        _doc("quote", 'a"b 가 든 줄'),
        _doc("and", "android AND 이야기"),
        _doc("or3", "alpha or beta 셋"),
        _doc("alpha", "alpha 혼자"),
        _doc("beta", "beta 혼자"),
        _doc("near", "NEAR(a b) 를 친다"),
        _doc("star", "foo* 별표"),
        _doc("paren", "(x) 괄호"),
        _doc("minus", "-x 빼기"),
    ])
    assert "quote" in _keys(_search('a"b'))
    assert "and" in _keys(_search("AND"))
    # OR 는 연산자가 아니라 셋째 덩어리다 — 셋 다 가진 문서만 나온다
    assert _keys(_search("alpha OR beta")) == ["or3"]
    assert "near" in _keys(_search("NEAR(a b)"))
    assert "star" in _keys(_search("foo*"))
    assert "paren" in _keys(_search("(x)"))
    assert "minus" in _keys(_search("-x"))
    for q in ('"', '""', '"a', "(", ")", "*", "-", "NEAR(", "AND OR NOT"):
        res = _search(q)                      # 예외 없이 돈다
        assert res.error is None, (q, res.error)


# ── 9.3 그물: LIKE 와일드카드 ────────────────────────────────────────────────────

def test_like_wildcards_do_not_widen_trigram():
    """`%`·`_` 는 LIKE 의 와일드카드지만 사람에게는 글자다 — 넓어지면 '전부' 가 나온다
    (옛 `test_like_wildcards_do_not_leak` 의 이어받음)."""
    index_docs([
        _doc("real", "issue_log 표 정리"),
        _doc("fake", "issueXlog 는 다른 말"),
        _doc("inner", "myissue_logger 안쪽"),
        _doc("plain", "아무 제목 a 하나"),
        _doc("pct", "할인 50% 적용"),
        _doc("about", "about 이야기"),
        _doc("five", "500원 할인"),
    ])
    got = _keys(_search("issue_log"))
    assert "real" in got and "inner" in got
    assert "fake" not in got
    for q in ("%%%", "__", "_", "%", "%a%", "%%%%%", "_%_"):
        res = _search(q)
        assert res.hits == [], (q, _keys(res))
    # 낱말 경로도 `%` 를 글자로 본다 — `"%ab%"*` 는 토큰 `ab*` 라 `about` 을 낸다
    assert _search("%ab%").hits == []
    assert _keys(_search("50%")) == ["pct"]


# ── 덩어리 ───────────────────────────────────────────────────────────────────────

def test_identifier_and_path_chunks_stay_together():
    index_docs([
        _doc("id", "issue_log 의 고수위"),
        _doc("id-split", "issue log 띄어 쓴 말"),
        _doc("path", "kit-roundtrip.mp4 를 올렸다"),
        _doc("path-split", "mp4 파일과 kit 의 roundtrip"),
        _doc("key", "edgesquare.common.session.sse.echo.interval 기본값"),
        _doc("key-split", "interval 과 echo 와 sse 와 session 과 common 과 edgesquare"),
    ])
    assert _keys(_search("issue_log")) == ["id"]
    assert _keys(_search("kit-roundtrip.mp4")) == ["path"]
    assert _keys(_search("edgesquare.common.session.sse.echo.interval")) == ["key"]
    assert textindex.parse_chunks("kit-roundtrip.mp4  issue_log") == ["kit-roundtrip.mp4", "issue_log"]


def test_word_boundary_beats_substring():
    """B15 — 「머지 큐」 는 구로 맞은 것이 위, 조사가 붙은 낱말도 남고, `나머지` 속 `머지` 는 아니다."""
    index_docs([
        _doc("other", "나머지 큐"),
        _doc("josa", "머지를 큐에 넣었다"),
        _doc("phrase", "머지 큐에 넣었다"),
        _doc("other-body", "남은 일", body="나머지 큐에 넣었다"),
    ])
    res = _search("머지 큐")
    assert _keys(res) == ["phrase", "josa"]
    assert [h.grade for h in res.hits] == [0, 1]


def test_substring_inside_word_is_found_and_ranked_last():
    index_docs([
        _doc("inner", "ClusterSseEmitterService 정리"),
        _doc("word", "흐름 정리", body="SseEmitter 를 그대로 쓴다"),
    ])
    res = _search("SseEmitter")
    assert _keys(res) == ["word", "inner"]
    assert res.hits[-1].grade == 4 and res.hits[0].grade == 2


def test_title_beats_body_beats_diff():
    index_docs([
        _doc("diff", "셋째", diff="여기 바늘글 이 있다", kind=REPORT),
        _doc("body", "둘째", body="여기 바늘글 이 있다", kind=REPORT),
        _doc("title", "바늘글 제목", kind=REPORT),
    ])
    res = _search("바늘글", kinds=(REPORT,))
    assert _keys(res) == ["title", "body", "diff"]
    assert [h.grade for h in res.hits] == [1, 2, 3]


def test_compat_jamo_and_fullwidth_match():
    index_docs([
        _doc("jamo", "ㅇㄷㅍ 메모"),
        _doc("wide", "표 하나", body="ＡＢＣ 값을 바꿨다"),
    ])
    assert _keys(_search("ㅇㄷㅍ")) == ["jamo"]
    assert _keys(_search("abc")) == ["wide"]
    assert _keys(_search("ＡＢＣ")) == ["wide"]


def test_two_char_chunk_uses_word_prefix_only():
    """2자 덩어리는 낱말 접두만 — trigram 하한 3자라 낱말 속 2자는 안 잡는다(설계 4.3)."""
    index_docs([
        _doc("inside", "권한그룹 배정"),
        _doc("prefix", "그룹들 정리"),
    ])
    assert _keys(_search("그룹")) == ["prefix"]
    # 한 글자뿐인 질의는 본문을 돌지 않는다
    assert _search("그").hits == []


def test_injected_docs_hidden_unless_asked():
    index_docs([
        _doc("plain", "주입바늘 보통 글", kind=textindex.KIND_TALK),
        _doc("inj", "주입바늘 주입 글", kind=textindex.KIND_TALK, injected=1),
    ])
    kinds = (textindex.KIND_TALK,)
    assert _keys(_search("주입바늘", kinds=kinds)) == ["plain"]
    assert sorted(_keys(_search("주입바늘", kinds=kinds, injected=True))) == ["inj", "plain"]


def test_kinds_filter_and_per_kind_cap():
    index_docs([_doc(f"i{n}", f"갈래바늘 이슈 {n}") for n in range(5)]
               + [_doc(f"r{n}", f"갈래바늘 리포트 {n}", kind=REPORT) for n in range(5)])
    only_issue = _search("갈래바늘", kinds=(ISSUE,))
    assert {h.kind for h in only_issue.hits} == {ISSUE} and len(only_issue.hits) == 5
    both = _search("갈래바늘", kinds=(ISSUE, REPORT), per_kind=2)
    assert sorted(h.kind for h in both.hits) == [ISSUE, ISSUE, REPORT, REPORT]
    assert len(_search("갈래바늘", kinds=(ISSUE, REPORT), limit=3).hits) == 3
    assert _search("갈래바늘", kinds=()).hits == []


def test_bounded_body_query_still_returns_title_hits(monkeypatch):
    """본문 질의는 `rowid DESC LIMIT BODY_K` 라 오래된 본문 맞음은 밀린다 — 제목 맞음은 따로 받는다(결정 8)."""
    monkeypatch.setattr(textindex, "BODY_K", 5)
    index_docs([_doc("old-title", "상한바늘 제목")]
               + [_doc(f"b{n}", f"본문 {n}", body="상한바늘 본문") for n in range(12)])
    res = _search("상한바늘")
    assert _keys(res)[0] == "old-title"
    assert res.cut is True


# ── 마감·취소 ────────────────────────────────────────────────────────────────────

def test_body_k_widens_or_narrows_the_candidates():
    """본문 후보 수는 부르는 쪽이 정할 수 있다(이슈 탭은 2000 — 최근 기록이 몇 이슈에 몰려도 다른 이슈가 선다, 이슈 #20646)."""
    index_docs([_doc(f"i:{n}", body="너비") for n in range(textindex.BODY_K + 5)])
    two = _search("너비", limit=1000, body_k=2)
    assert len(two.hits) == 2 and two.cut
    base = _search("너비", limit=1000)
    assert textindex.BODY_K == 150 and len(base.hits) == 150 and base.cut
    wide = _search("너비", limit=1000, body_k=1000)
    assert len(wide.hits) == 155 and not wide.cut


def _many(n=120):                     # `BODY_K` 밑 — 마감 없이는 다 나오고 `cut` 이 없다
    index_docs([_doc(f"m{i}", f"마감바늘 {i}", body=f"마감바늘 본문 {i} " * 5) for i in range(n)])


def test_deadline_interrupts_with_cut(monkeypatch):
    _many()
    ticks = iter(range(10_000))
    monkeypatch.setattr(textindex, "_clock", lambda: next(ticks))
    monkeypatch.setattr(textindex, "PROGRESS_STEPS", 10)
    res = _search("마감바늘", deadline=3)          # 몇 번 재고 나면 넘는다 — 질의 한가운데서 끊긴다
    assert res.cut is True and res.error is None
    assert len(res.hits) < 120
    # 마감 없이는 다 나온다(대비)
    monkeypatch.setattr(textindex, "_clock", time.monotonic)
    full = _search("마감바늘", limit=1000)
    assert len(full.hits) == 120 and full.cut is False


def _late_at(monkeypatch, marker, deadline=100.0):
    """`marker` 가 든 SQL 이 시작되면 시계를 마감 뒤로 — 그 단계 한가운데서 마감을 넘긴 것을 흉내 낸다."""
    now = [deadline - 1]
    monkeypatch.setattr(textindex, "_clock", lambda: now[0])
    monkeypatch.setattr(textindex, "PROGRESS_STEPS", 1)
    monkeypatch.setattr(textindex, "ROW_STEPS", 1)
    _search("데움바늘")
    conn = textindex._conn()

    def trace(s):
        if marker in s:
            now[0] = deadline + 1
    conn.set_trace_callback(trace)
    return lambda: conn.set_trace_callback(None)


def test_find_stops_tail_ms_before_the_deadline(monkeypatch):
    """이슈 #20443 — 찾기는 마감보다 `TAIL_MS` 앞에서 멈춘다(뒤 단계가 마감 안에 행을 내게). 반대 상태: 그보다 이르면 다 나온다."""
    _many()
    monkeypatch.setattr(textindex, "_clock", lambda: 100 - textindex.TAIL_MS / 1000 / 2)
    res = _search("마감바늘", deadline=100, limit=1000)
    assert res.cut is True and res.hits == []
    monkeypatch.setattr(textindex, "_clock", lambda: 100 - textindex.TAIL_MS / 1000 * 2)
    res = _search("마감바늘", deadline=100, limit=1000)
    assert len(res.hits) == 120 and res.cut is False


def test_snippets_past_the_deadline_give_rows_without_snippets(monkeypatch):
    """이슈 #20443 — 발췌가 마감을 넘기면 발췌 없이 행을 낸다(예전엔 발췌를 다 돌아 부르는 쪽이 행을 통째 잃었다).
    반대 상태: 마감 안이면 발췌가 있다."""
    _many(5)
    undo = _late_at(monkeypatch, "MATERIALIZED")
    try:
        res = _search("마감바늘", deadline=100.0)
    finally:
        undo()
    assert len(res.hits) == 5 and res.error is None
    assert all(h.snip == "" for h in res.hits)
    monkeypatch.setattr(textindex, "_clock", lambda: 0)
    res = _search("마감바늘", deadline=100.0)
    assert len(res.hits) == 5 and all("마감바늘" in h.snip for h in res.hits)


def test_short_chunk_check_past_the_deadline_drops_unchecked_rows(monkeypatch):
    """이슈 #20443 — 한 글자 확인도 마감에 끊긴다. 확인하지 못한 행은 내지 않고(글자가 없을 수 있다) `cut` 이다.
    반대 상태: 마감 안이면 글자가 있는 행만 나온다."""
    index_docs([_doc(f"s{i}", f"마감바늘 {i} {'q' if i % 2 else 'z'}") for i in range(6)])
    undo = _late_at(monkeypatch, "instr(title")
    try:
        res = _search("마감바늘 q", deadline=100.0)
    finally:
        undo()
    assert res.error is None and res.cut is True and res.hits == []
    monkeypatch.setattr(textindex, "_clock", lambda: 0)
    res = _search("마감바늘 q", deadline=100.0)
    assert sorted(_keys(res)) == ["s1", "s3", "s5"] and res.cut is False


def test_trigram_stopped_mid_batches_keeps_rows_already_checked(monkeypatch):
    """이슈 #20443 리뷰 — trigram 확인이 둘째 묶음에서 끊겨도 첫 묶음에서 확인한 등급 4 행은 남고 `cut` 이다(예전엔
    끝에 몰아 적어 0행이었다). 반대 상태: 끊기지 않으면 다 나온다."""
    index_docs([_doc(f"t{i}", f"prewxyzqpost{i} 끝") for i in range(12)])
    monkeypatch.setattr(textindex, "TRI_BATCH", 2)
    full = _search("wxyzq", deadline=None)
    assert len(full.hits) == 12
    now = [99.0]
    monkeypatch.setattr(textindex, "_clock", lambda: now[0])
    monkeypatch.setattr(textindex, "ROW_STEPS", 1)
    conn = textindex._conn()
    checks = []

    def trace(s):
        if s.startswith("SELECT id FROM doc WHERE id IN ("):
            checks.append(s)
            if len(checks) == 2:
                now[0] = 101.0
    conn.set_trace_callback(trace)
    try:
        res = _search("wxyzq", deadline=100.0)
    finally:
        conn.set_trace_callback(None)
    assert len(checks) == 2 and res.cut is True and res.error is None
    assert len(res.hits) == 2 and all(h.grade == 4 for h in res.hits)


class _LateEvent:
    """`is_set()` 을 n 번째 물음부터 참으로 — 질의 도중에 밀려난 요청을 흉내 낸다."""

    def __init__(self, n):
        self.n, self.asked = n, 0

    def is_set(self):
        self.asked += 1
        return self.asked > self.n


def test_cancel_event_interrupts(monkeypatch):
    _many()
    monkeypatch.setattr(textindex, "PROGRESS_STEPS", 10)
    ev = _LateEvent(2)
    res = _search("마감바늘", cancel=ev, limit=1000)
    assert res.cut is True and ev.asked > 2
    assert len(res.hits) < 120


# ── 연결·파일 ────────────────────────────────────────────────────────────────────

def test_reader_connection_is_read_only():
    index_docs([_doc("a", "읽기바늘")])
    _search("읽기바늘")
    conn = textindex._conn()
    assert conn.execute("PRAGMA query_only").fetchone()[0] == 1
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("UPDATE doc SET title='x'")
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("CREATE TABLE t(x)")
    # 두 겹이다 — `query_only` 를 꺼도 `mode=ro` 연결은 쓰지 못한다
    conn.execute("PRAGMA query_only=0")
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("UPDATE doc SET title='x'")
    finally:
        conn.execute("PRAGMA query_only=1")


def test_reader_reopens_when_the_file_is_replaced():
    index_docs([_doc("a", "갈이바늘 하나")])
    assert _keys(_search("갈이바늘")) == ["a"]
    for suf in ("", "-wal", "-shm"):          # 색인기가 판을 갈 때처럼 세 파일을 함께 지운다
        if os.path.exists(textindex.db_path() + suf):
            os.remove(textindex.db_path() + suf)
    index_docs([_doc("b", "갈이바늘 둘")])
    assert _keys(_search("갈이바늘")) == ["b"]


def test_missing_index_is_reported_not_created():
    assert not os.path.exists(config.SEARCH_DIR)
    res = _search("아무거나")
    assert res.missing is True and res.hits == [] and res.error is None
    assert not os.path.exists(config.SEARCH_DIR)
    assert textindex.status()["missing"] is True


def test_asof_is_per_source():
    index_docs([_doc("i", "기준바늘")], asof=True)
    index_docs([_doc("r", "기준바늘", kind=REPORT)], asof=False)
    res = _search("기준바늘", kinds=(ISSUE, REPORT))
    assert res.asof[ISSUE] and res.asof[REPORT] is None
    st = textindex.status()
    assert st["missing"] is False and st["sources"]["tracker"]["asof"]
    assert "reports" not in st["sources"]


def test_hit_carries_label_href_snippet_and_meta():
    index_docs([_doc("i:7", "제목칸", body="앞 문장이 길게 이어진 뒤 스니펫바늘 이 나온다", label="#7 제목칸",
                     href="/issues/7", at="2026-10-30T10:00:00", meta={"state": "open"})])
    [h] = _search("스니펫바늘").hits
    assert (h.title, h.href, h.when, h.meta) == ("#7 제목칸", "/issues/7", "2026-10-30T10:00:00",
                                                 {"state": "open"})
    assert "스니펫바늘" in h.snip and h.copies == 1


def test_same_grade_orders_by_newer_at_then_key():
    index_docs([_doc("b", "순서바늘", at="2026-10-01"), _doc("a", "순서바늘", at="2026-10-01"),
                _doc("c", "순서바늘", at="2026-10-02")])
    assert _keys(_search("순서바늘")) == ["c", "a", "b"]


def test_indexer_writes_are_cleaned_like_the_reader_expects():
    """색인기 쓰기는 `clean_text` 를 거친다 — 전각은 NFKC, base64·`data:` 는 빠진다."""
    b64 = "iVBORw0KGgo" + "A" * 60 + "vlsQ" + "B" * 200
    index_docs([_doc("b64", "그림", body=f"앞 {b64} 뒤"),
                _doc("data", "그림둘", body="url data:image/png;base64,AAAAvlsAAAA 끝"),
                _doc("meta", "메타", body="x metadata:vls y")])
    assert _keys(_search("vls")) == ["meta"]
    assert indexer.clean_text("ＡＢＣ  ㅇㄷㅍ\n\n둘") == "ABC ㅇㄷㅍ 둘"


# ── 상한 있는 질의(실측 고침 — 계획 결정 이력 30) ─────────────────────────────────────
# 시간이 아니라 SQLite 가 실제로 돈 문장(trace)으로 잰다 — 질의마다 비용이 맞은 수에 매이는 길이 다시 생기면
# 여기서 잡힌다.

def _traced(q, kinds=(ISSUE,), **kw):
    """`textindex.search` 가 돈 SQL 문장들(인자가 박힌 꼴)과 결과."""
    _search("데움바늘", kinds=kinds)              # 이 스레드의 연결을 연다
    conn = textindex._conn()
    seen = []
    conn.set_trace_callback(seen.append)
    try:
        res = _search(q, kinds=kinds, **kw)
    finally:
        conn.set_trace_callback(None)
    return [s for s in seen if not s.startswith("--")], res     # `--` 는 FTS5 가 안에서 도는 문장


def test_one_char_chunk_is_not_prefix_queried_but_checked_literally():
    """한 글자 덩어리(`머지 큐` 의 `큐`)는 `"큐"*` 접두 질의가 되지 않는다 — 접두 색인(2~6자) 밖이라 그 글자로
    시작하는 어휘를 통째로 병합한다(실측 `current s` 2.8초). 다른 덩어리가 찾은 후보에서 글자 그대로 본다."""
    index_docs([
        _doc("phrase", "머지 큐 정리"),
        _doc("title-body", "머지 정리", body="큐에 넣었다"),
        _doc("no-q", "머지 정리 둘", body="아무것도"),
        _doc("other", "나머지 큐"),
    ])
    sql, res = _traced("머지 큐")
    assert not [s for s in sql if '"큐"' in s], sql
    assert _keys(res) == ["phrase", "title-body"]
    assert [h.grade for h in res.hits] == [0, 3]       # 제목에 둘 다 → 구(0) · 흩어짐 → 3
    # 덩어리 안 마지막 낱말이 한 글자여도 접두를 걸지 않는다(`c-s` → `"c-s"`)
    sql, _res = _traced("current c-s")
    assert not [s for s in sql if '"c-s"*' in s], sql


def test_title_phrase_is_checked_within_title_hits_without_an_fts_phrase_query():
    """등급 0(제목에서 여러 덩어리가 구로)은 제목 맞음 안에서만 본다 — FTS 구 질의 `{title} : "a b"*` 는 제목에
    맞는 행이 없을 때(대화) 일찍 못 끝났다(실측 대화만 `머지 큐` 25초)."""
    index_docs([_doc("phrase", "머지 큐 정리"), _doc("josa", "머지를 큐에")])
    sql, res = _traced("머지 큐")
    assert not [s for s in sql if '{title} : "' in s], sql
    assert [(h.key, h.grade) for h in res.hits] == [("phrase", 0), ("josa", 1)]


def test_titleless_kinds_skip_the_title_query():
    talk = textindex.KIND_TALK
    index_docs([_doc("t1", body="대화바늘 하나", kind=talk)])
    sql, res = _traced("대화바늘", kinds=(talk,))
    assert _keys(res) == ["t1"]
    assert not [s for s in sql if "{title}" in s], sql


def _wordy(n):
    return [_doc(f"w{i}", f"잔뜩바늘 {i}") for i in range(n)] + [_doc("inner", "가잔뜩바늘나 속")]


def test_trigram_is_skipped_once_the_word_path_fills_the_list():
    """등급 4(trigram)는 늘 낱말 경로 행 밑이라, 낱말 경로가 보일 행을 다 채웠으면 trigram 을 돌지 않는다 —
    `test` 의 trigram 후보 3만 행을 모으던 251ms 가 사라진다. 그 밑에 더 있을 수 있으니 `cut` 이다."""
    index_docs(_wordy(5))
    sql, res = _traced("잔뜩바늘", limit=3)
    assert not [s for s in sql if "fts_tri" in s], sql
    assert len(res.hits) == 3 and res.cut is True
    sql, res = _traced("잔뜩바늘", limit=50)          # 다 못 채우면 돈다 — 낱말 속 맞음이 맨 뒤에
    assert [s for s in sql if "fts_tri" in s]
    assert _keys(res)[-1] == "inner" and res.hits[-1].grade == 4


def test_trigram_still_runs_when_per_kind_caps_leave_room():
    """`per_kind` 로 한 종류가 막혀 보일 행이 덜 차면 trigram 이 다른 종류를 채울 수 있다 — 건너뛰지 않는다."""
    index_docs([_doc(f"i{n}", f"종류바늘 {n}") for n in range(5)]
               + [_doc("r-inner", "가종류바늘나", kind=REPORT)])
    res = _search("종류바늘", kinds=(ISSUE, REPORT), limit=4, per_kind=2)
    assert "r-inner" in _keys(res)


def test_trigram_takes_candidates_by_match_and_checks_only_what_it_needs(monkeypatch):
    """trigram 후보는 `MATCH`(trigram 이 다 든 문서, 최근 바뀐 순 상한)로 받고, 글은 후보를 `TRI_BATCH` 씩 글자
    그대로 확인해 보일 행을 채우면 멈춘다. `LIKE` 는 trigram 이 든 후보 전부의 글을 읽었다(말뭉치에 비례)."""
    monkeypatch.setattr(textindex, "TRI_BATCH", 4)
    index_docs([_doc(f"in{n}", f"prewxyzqpost{n}") for n in range(12)]
               + [_doc("cross", "awxyz byzq")])         # trigram 셋(wxy·xyz·yzq)은 다 들었지만 이어져 있지 않다
    sql, res = _traced("wxyzq", limit=3)
    tri = [s for s in sql if "fts_tri" in s]
    assert len(tri) == 1 and "MATCH" in tri[0] and "LIKE" not in tri[0], tri
    assert f"LIMIT {textindex.TRI_SCAN}" in tri[0]
    checks = [s for s in sql if s.startswith("SELECT id FROM doc WHERE id IN") and "ESCAPE" in s]
    assert len(checks) == 1, checks                     # 첫 묶음 4개로 3행을 채웠다 — 더 읽지 않는다
    assert len(res.hits) == 3 and all(h.grade == 4 for h in res.hits) and res.cut is True
    full = _search("wxyzq", limit=50)
    assert sorted(_keys(full)) == sorted(f"in{n}" for n in range(12))     # `cross` 는 글자 그대로 확인에서 빠진다


def test_trigram_reads_at_most_tri_check_candidates(monkeypatch):
    monkeypatch.setattr(textindex, "TRI_BATCH", 2)
    monkeypatch.setattr(textindex, "TRI_CHECK", 4)
    index_docs([_doc("old", "prewxyzqpost")] + [_doc(f"x{n}", f"awxyz byzq {n}") for n in range(10)])
    sql, res = _traced("wxyzq", limit=50)
    assert len([s for s in sql if s.startswith("SELECT id FROM doc WHERE id IN") and "ESCAPE" in s]) == 2
    assert res.hits == [] and res.cut is True           # 확인 상한 안에 맞음이 없었다 — 더 있을 수 있다


def test_one_group_of_kinds_puts_a_rowid_range_on_the_fts_queries():
    """대화가 문서의 9할이다. 관제소 종류만 물으면 rowid 범위로 대화 무리를 건너뛰고(종류는 `doc` 를 이어야 알아
    FTS 가 거르지 못한다), 두 무리를 함께 물으면 범위를 걸지 않는다."""
    talk = textindex.KIND_TALK
    index_docs([_doc("i", "무리바늘 이슈"), _doc("t", body="무리바늘 대화", kind=talk)])
    base = textindex.TALK_ID_BASE
    sql, res = _traced("무리바늘")
    fts = [s for s in sql if "MATCH" in s or "fts_tri" in s]
    # 관제소 종류의 위 끝은 문서 대역의 시작이다(이슈 #2203 — 문서 무리가 대화 무리 아래에 선다)
    assert fts and all(f"< {textindex.DOC_ID_BASE}" in s for s in fts), fts
    assert _keys(res) == ["i"]
    sql, res = _traced("무리바늘", kinds=(talk,))
    assert all(f">= {base}" in s for s in sql if "MATCH" in s)
    assert _keys(res) == ["t"]
    sql, res = _traced("무리바늘", kinds=(ISSUE, talk))
    assert not [s for s in sql if "MATCH" in s and str(base) in s]
    assert sorted(_keys(res)) == ["i", "t"]


def test_doc_ids_are_counted_per_group_and_move_to_the_top_on_change():
    talk = textindex.KIND_TALK
    index_docs([_doc("i1", "a"), _doc("t1", body="b", kind=talk), _doc("i2", "c"), _doc("t2", body="d", kind=talk)])
    conn = sqlite3.connect(textindex.db_path())
    ids = dict(conn.execute("SELECT key, id FROM doc"))
    conn.close()
    base = textindex.TALK_ID_BASE
    assert ids["i1"] < ids["i2"] < base <= ids["t1"] < ids["t2"]
    index_docs([_doc("i1", "a 고침")])
    conn = sqlite3.connect(textindex.db_path())
    assert conn.execute("SELECT id FROM doc WHERE key='i1'").fetchone()[0] == ids["i2"] + 1
    conn.close()


def test_status_does_not_count_talk_sessions_on_the_search_path():
    """세션 수는 색인기가 talk 회차 끝에 남긴 값을 읽는다 — `talk_occ` 를 세면 말뭉치에 비례한다(옛 대화 카드 머리)."""
    index_docs([_doc("i", "상태바늘")])
    conn = indexer.connect_rw()
    indexer.mark_source(conn, "talk", note='{"files": 1, "sessions": 7}')
    conn.commit()
    conn.close()
    textindex.status()
    c = textindex._conn()
    seen = []
    c.set_trace_callback(seen.append)
    try:
        st = textindex.status()
    finally:
        c.set_trace_callback(None)
    assert st["talk_sessions"] == 7
    assert not [s for s in seen if "talk_occ" in s], seen


def test_one_char_check_reads_only_the_leading_candidates(monkeypatch):
    """한 글자 덩어리는 원문을 읽어 확인한다 — 지금 순위 앞쪽 `SHORT_K` 개만 보고, 못 본 것이 있으면 `cut`."""
    monkeypatch.setattr(textindex, "SHORT_K", 3)
    index_docs([_doc(f"s{n}", f"짧은바늘 {n} 큐") for n in range(6)])
    res = _search("짧은바늘 큐")
    assert len(res.hits) == 3 and res.cut is True


def test_snippet_window_is_cut_in_sqlite_around_a_deep_match():
    """긴 본문(리포트)을 통째로 읽지 않고 맞은 자리 둘레만 잘라 온다 — 스니펫은 그대로 맞음 중심이다."""
    body = "가나 " * 2000 + "깊은바늘 여기 " + "다라 " * 5000
    index_docs([_doc("deep", "깊은 글", body=body),
                _doc("deeper", "더 깊은 글", body="가나 " * (textindex.SNIP_SCAN // 3 + 10) + "심연바늘 끝")])
    [h] = _search("깊은바늘").hits
    assert h.snip.startswith("…") and "깊은바늘" in h.snip and h.snip.endswith("…")
    assert len(h.snip) <= 302
    [h] = _search("심연바늘").hits                         # `SNIP_SCAN` 뒤에만 있으면 글 머리 창이다
    assert h.snip.startswith("가나") and "심연바늘" not in h.snip


def test_small_columns_sit_before_the_long_text():
    """질의가 후보마다 읽는 칸(`kind`·`injected` …)이 긴 글 세 칸 뒤에 있으면 넘침 페이지 사슬을 다 따라간다."""
    index_docs([_doc("a", "칸바늘")])
    conn = sqlite3.connect(textindex.db_path())
    cols = [r[1] for r in conn.execute("PRAGMA table_info(doc)")]
    conn.close()
    assert cols[-3:] == ["title", "body", "diff"]


def test_multi_word_probe_drops_false_trigram_candidates_before_reading_them():
    """`edgesquare-cap-push.html` 이 글자 그대로 있으면 첫 낱말 뒤(`cap push html`)는 낱말 색인에 구로 있다 — 그 구가
    없는 trigram 후보는 글을 읽지 않고 버린다(큰 리포트의 거짓 양성이 질의 비용을 말뭉치에 매었다)."""
    index_docs([_doc("scatter", "edgesquare 와 cap 과 push 와 html 이 흩어진 글 cap-pushy"),
                _doc("inner", "myedgesquare-cap-push.html 을 열었다")])
    sql, res = _traced("edgesquare-cap-push.html")
    assert not [s for s in sql if "fts_tri" in s], sql              # 구의 문서가 적으면 trigram 은 묻지 않는다
    reads = [s for s in sql if s.startswith("SELECT id FROM doc WHERE id IN") and "ESCAPE" in s]
    assert all("(1," not in s and "(1)" not in s for s in reads), reads      # `scatter`(id 1)는 읽지 않았다
    assert _keys(res) == ["inner"] and res.hits[0].grade == 4
    assert textindex._tail_phrase("edgesquare-cap-push.html") == '"cap push html"*'
    assert textindex._tail_phrase("x.y.z") == '"y"'                          # 마지막 한 글자는 뺀다
    assert textindex._tail_phrase("cses") is None and textindex._tail_phrase("가·나다") is None


def test_single_phrase_query_grades_from_one_statement_when_it_got_every_match():
    """FTS 구가 하나면 제목·본문에 맞았는지를 bm25 열 가중(가중 0 인 열은 점수 0)으로 한 문장에서 안다 — 전체 질의가
    상한 밑으로 맞음을 다 받았으면 제목·본문 열 질의를 따로 돌지 않는다(구마다 doclist 를 다시 읽는다)."""
    index_docs([_doc("t", "한문장바늘 제목", kind=REPORT), _doc("b", "둘째", body="한문장바늘 본문", kind=REPORT),
                _doc("d", "셋째", diff="한문장바늘 diff", kind=REPORT)])
    sql, res = _traced("한문장바늘", kinds=(REPORT,))
    assert len([s for s in sql if "fts_word" in s and "MATCH" in s]) == 1, sql
    assert [(h.key, h.grade) for h in res.hits] == [("t", 1), ("b", 2), ("d", 3)]


# ── 리뷰 반영(지적 3·4·10) ─────────────────────────────────────────────────────────

def _doc_text_stmts(stmts):
    """글(제목·본문·diff)을 다시 읽어 글자 그대로 확인하는 문장들의 자리."""
    return [k for k, s in enumerate(stmts)
            if "FROM doc WHERE id IN" in s and ("ESCAPE" in s or "title, body, diff" in s)]


def test_interrupt_in_the_trigram_literal_check_is_a_stop_not_an_error(monkeypatch):
    """trigram 경로의 마지막 글자 그대로 확인(`%` 든 덩어리)이 마감·취소에 끊겨도 오류가 아니라 멈춤이다 — 낱말
    경로 행은 남고 `cut` 이 선다. 예전 `_literal` 은 progress handler 가 켜진 채 `each` 밖에서 돌아 `interrupted`
    가 결과 전체를 오류로 바꿨다(리뷰 지적 3)."""
    index_docs([_doc("w1", "rate 100% done"), _doc("t1", "build x100%y here")])
    monkeypatch.setattr(textindex, "PROGRESS_STEPS", 1)
    monkeypatch.setattr(textindex, "ROW_STEPS", 1)
    stmts, base = _traced("100%")
    assert sorted(_keys(base)) == ["t1", "w1"] and base.error is None
    at = _doc_text_stmts(stmts)[-1]
    import threading
    ev = threading.Event()
    conn = textindex._conn()
    seen = []

    def trace(s):
        if s.startswith("--"):
            return
        if len(seen) == at:
            ev.set()
        seen.append(s)
    conn.set_trace_callback(trace)
    try:
        res = _search("100%", cancel=ev)
    finally:
        conn.set_trace_callback(None)
    assert ev.is_set()
    assert res.error is None, res.error
    assert res.cut is True
    assert "w1" in _keys(res)


def test_percent_query_checks_literally_in_sql_not_in_python():
    """`%` 가 든 덩어리의 글자 그대로 확인은 SQL(`LIKE … ESCAPE`)에서 한다 — 후보 전부의 제목·본문·diff 를 파이썬
    으로 끌어오지 않는다(리뷰 지적 4, 실측 50~94ms)."""
    index_docs([_doc("pct", "할인 50% 적용", body="본문 " * 50), _doc("five", "500원 할인"),
                _doc("up", "할인 50% UP"), _doc("inner", "x50%y 할인")])
    stmts, res = _traced("50%")
    assert not [s for s in stmts if "title, body, diff FROM doc" in s], stmts
    # `50%` 는 `%` 밖 글자가 2자뿐이라 trigram 을 돌지 않는다(결정 이력 2) — 낱말 속 `x50%y` 는 안 나온다
    assert sorted(_keys(res)) == ["pct", "up"]
    stmts, res = _traced("할인 50%")
    assert not [s for s in stmts if "title, body, diff FROM doc" in s]
    assert "five" not in _keys(res) and {"pct", "up"} <= set(_keys(res))


def test_percent_literal_check_honors_the_deadline(monkeypatch):
    """`%` 확인이 마감에 끊기면 확인한 데까지만 내고 `cut` 이다(오류 아님)."""
    index_docs([_doc(f"p{i}", f"할인 50% 적용 {i}") for i in range(40)])
    monkeypatch.setattr(textindex, "PROGRESS_STEPS", 1)
    monkeypatch.setattr(textindex, "ROW_STEPS", 1)
    stmts, base = _traced("50%")
    at = _doc_text_stmts(stmts)[0]
    import threading
    ev = threading.Event()
    conn = textindex._conn()
    seen = []

    def trace(s):
        if s.startswith("--"):
            return
        if len(seen) == at:
            ev.set()
        seen.append(s)
    conn.set_trace_callback(trace)
    try:
        res = _search("50%", cancel=ev, limit=100)
    finally:
        conn.set_trace_callback(None)
    assert res.error is None and res.cut is True
    assert len(res.hits) < 40


@pytest.mark.parametrize("q", ["ab\x00cd", "\x00", "ab\x01", "a\x1fbc", "x\x7fyz", "머지\x00큐"])
def test_control_characters_in_the_query_are_not_an_fts_error(q):
    """NUL·제어 글자는 FTS5 구를 `unterminated string` 으로 깨뜨린다(리뷰 지적 10) — 덩어리를 가르는 공백으로 친다."""
    index_docs([_doc("a", "ab cd 머지 큐 xyz abc")])
    res = _search(q)
    assert res.error is None, (q, res.error)
    assert all(not any(ord(ch) < 32 or ord(ch) == 127 for ch in c) for c in textindex.parse_chunks(q))


def test_grades_filter_before_the_limit():
    """이슈 #1449 리뷰 — 한쪽 몫만 원하면(기록=제목 맞음 0·1, 본문=본문 맞음 2~4) 순위 전에 등급으로 거른다. 상위 50 을 자른 뒤
    거르면 제목 맞음이 50건을 넘는 말에서 본문 몫이 0행이 된다(반대 상태: grades 없으면 그 본문 행은 50 밖이다)."""
    index_docs([_doc(f"g{i}", f"등급바늘 {i}") for i in range(60)] + [_doc("gb", "다른 제목", body="본문에 등급바늘 있다")])
    assert "gb" not in _keys(_search("등급바늘", limit=50))
    assert _keys(_search("등급바늘", limit=50, grades=(2, 4))) == ["gb"]
    rec = _search("등급바늘", limit=50, grades=(0, 1))
    assert len(rec.hits) == 50 and "gb" not in _keys(rec)


def test_grades_body_share_reaches_trigram_past_title_hits():
    """이슈 #1449 재리뷰 — 본문 몫(grades=(2, 4))의 등급 4(낱말 속 부분문자열)는 제목 맞음이 50건을 넘어도 막히지 않는다.
    「다 찼나」 를 거르기 전 행으로 세면 trigram 을 건너뛰어 0행이 된다(반대 상태: 기록만이면 trigram 행은 안 나온다)."""
    index_docs([_doc(f"t{i}", f"needleword {i}") for i in range(60)] + [_doc("tri", "other title", body="xxneedlewordyy")])
    assert _keys(_search("needleword", limit=50, grades=(2, 4))) == ["tri"]
    rec = _search("needleword", limit=50, grades=(0, 1))
    assert len(rec.hits) == 50 and "tri" not in _keys(rec)


def test_word_query_pins_the_join_order():
    """차례를 계획기에 맡기지 않는다 — 새 SQLite 는 대화만 물을 때 `doc` 부터 훑어 검색이 끝나지 않았다(이슈 #20670). 지금 파이썬의
    SQLite 로는 어느 꼴이든 빠르므로 문장의 꼴을 잰다."""
    talk = textindex.KIND_TALK
    index_docs([_doc("t", body="차례바늘 대화", kind=talk)])
    sql, _res = _traced("차례바늘", kinds=(talk,))
    joined = [s for s in sql if "MATCH" in s and " doc d " in s]
    assert joined and all("fts_word CROSS JOIN doc d" in s for s in joined), sql
