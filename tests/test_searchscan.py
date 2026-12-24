"""색인 원문 훑기(이슈 #20646) — `searchscan.scan` 이 따로 띄운 파이썬으로 `search.db` 의 글을 본다."""
import os
import re
import signal
import subprocess
import sys
import textwrap
import threading
import time

import pytest

import indexer
import searchscan
import textindex
from helpers import index_docs

ISSUE = textindex.KIND_ISSUE
LOG = textindex.KIND_LOG
REPORT = textindex.KIND_REPORT
TALK = textindex.KIND_TALK
RUNAWAY = "a" * 60 + "!"                 # `(a+)+$` 가 2^60 번 되짚는 글
WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _doc(key, title="", body="", diff="", kind=ISSUE, **kw):
    return dict(kind=kind, key=key, title=title, body=body, diff=diff,
                label=kw.pop("label", title or key), href=kw.pop("href", f"/x/{key}"), **kw)


def _opts(**kw):
    return {"regex": False, "word": False, "case": "auto", "globs": [], **kw}


def _scan(text, kinds=(ISSUE,), limit=50, injected=False, cancel=None, on_rows=None, **kw):
    return searchscan.scan(kinds, text, _opts(**kw), limit=limit, injected=injected, cancel=cancel,
                           on_rows=on_rows)


def _keys(res):
    assert res.error is None, res.error
    return [h.key for h in res.hits]


def _graded(res):
    assert res.error is None, res.error
    return {h.key: h.grade for h in res.hits}


@pytest.fixture
def children(monkeypatch):
    """`scan` 이 띄운 자식들 — 남았는지는 `poll()` 로 본다."""
    made, real = [], subprocess.Popen

    def spy(*a, **kw):
        made.append(real(*a, **kw))
        return made[-1]
    monkeypatch.setattr(searchscan.subprocess, "Popen", spy)
    return made


# ── 무엇이 맞나 ────────────────────────────────────────────────────────────────

def test_rows_past_the_index_cap_are_found():
    """색인은 최근 것부터 `BODY_K` 만 후보로 받는다 — 그 뒤에만 맞는 행이 있어도 나온다."""
    n = textindex.BODY_K + 20
    index_docs([_doc("old", body="Needle 하나")] + [_doc(f"n{i}", body="needle 하나") for i in range(n)])
    assert _keys(_scan("Needle", case="s")) == ["old"]
    assert _keys(_scan(r"N\w+e", regex=True, case="s")) == ["old"]


def test_grades():
    index_docs([
        _doc("both", "바늘글", body="실뭉치 이야기"),
        _doc("body", "남은 일", body="바늘글 과 실뭉치"),
        _doc("title", "바늘글 실뭉치", body="빈 글"),
        _doc("half", "바늘글", body="다른 이야기"),
        _doc("diff", "셋째", diff="바늘글 실뭉치"),
    ])
    res = _scan("바늘글 실뭉치")
    assert _graded(res) == {"title": 1, "body": 2, "both": 3, "diff": 3}
    # 등급 차례, 같은 등급은 최근에 바뀐 것부터
    assert _keys(res) == ["title", "body", "diff", "both"]
    assert _graded(_scan("바늘글.*실뭉치", regex=True)) == {"title": 1, "body": 2, "diff": 3}


def test_case_and_words():
    index_docs([
        _doc("up", body="Menu 를 고친다"), _doc("low", body="menu 를 고친다"), _doc("in", body="submenus 를"),
        _doc("pan", body="메뉴판 이야기"), _doc("menu", body="새 메뉴 이야기"), _doc("josa", body="메뉴를 연다"),
    ])
    assert _keys(_scan("menu", case="s")) == ["in", "low"]
    assert _keys(_scan("MENU", case="i")) == ["in", "low", "up"]
    assert _keys(_scan("Menu")) == ["up"]               # 자동 — 대문자가 있으면 가린다(코드 탭과 같다)
    assert _keys(_scan("menu")) == ["in", "low", "up"]
    assert _keys(_scan(r"m\Snu", regex=True)) == ["in", "low", "up"]    # `\S` 는 대문자를 친 것이 아니다
    assert _keys(_scan("menu", word=True)) == ["low", "up"]
    assert _keys(_scan("메뉴", word=True)) == ["menu"]
    assert _keys(_scan("menu|메뉴", regex=True, word=True)) == ["menu", "low", "up"]
    assert _keys(_scan("(?i)MENU", regex=True, word=True, case="s")) == ["low", "up"]


def test_typed_symbols_are_letters():
    index_docs([_doc("dot", body="a.b(c) 를 부른다"), _doc("not", body="axb(c) 를 부른다"),
                _doc("pct", body="할인 50% 적용"), _doc("five", body="500원")])
    assert _keys(_scan("a.b(c)")) == ["dot"]
    assert _keys(_scan('"a.b(c)"')) == ["dot"]
    assert _keys(_scan("50%")) == ["pct"]


def test_only_asked_kinds_and_injected_rows():
    index_docs([
        _doc("i", body="바늘글"), _doc("l", body="바늘글", kind=LOG), _doc("r", body="바늘글", kind=REPORT),
        _doc("t", body="바늘글", kind=TALK), _doc("inj", body="바늘글", kind=TALK, injected=1),
        _doc("d", "바늘글", kind=textindex.doc_kind("guide")),
    ])
    for kw in ({}, {"regex": True}):                    # 후보를 줄이는 길과 전부 훑는 길
        assert set(_keys(_scan("바늘글", kinds=(ISSUE, LOG), **kw))) == {"i", "l"}
        assert _keys(_scan("바늘글", kinds=(TALK,), **kw)) == ["t"]
        assert set(_keys(_scan("바늘글", kinds=(TALK,), injected=True, **kw))) == {"t", "inj"}
        assert set(_keys(_scan("바늘글", kinds=(ISSUE, TALK, "doc:guide"), **kw))) == {"i", "t", "d"}


def test_row_fields_and_snippet():
    index_docs([_doc("k", "제목", body="앞 " * 300 + "바늘글 Relay 뒤 " + "뒤 " * 300, label="보이는 이름",
                     href="/issues/7", at="2026-12-23T01:02:03", copies=3, meta={"iid": 7}),
                _doc("t", "바늘글 제목", body="머리 글")])
    title, body = _scan("바늘글").hits
    assert body == textindex.Hit(ISSUE, "k", "보이는 이름", "/issues/7", body.snip, "2026-12-23T01:02:03", 2, 0.0,
                                 3, {"iid": 7})
    assert "바늘글 Relay" in body.snip and body.snip.startswith("…") and len(body.snip) < 320
    assert (title.key, title.grade, title.snip) == ("t", 1, "머리 글")


def test_snippet_shows_the_diff_when_only_it_matches():
    index_docs([_doc("r", "리포트", body="본문 글", diff="+ 바늘글 한 줄", kind=REPORT)])
    assert [(h.grade, h.snip) for h in _scan("바늘글", kinds=(REPORT,)).hits] == [(3, "+ 바늘글 한 줄")]


def test_nothing_to_look_for():
    index_docs([_doc("a", body="x")])
    for res in (_scan(""), _scan("..."), _scan(" ", regex=True), _scan("x", kinds=())):
        assert (res.hits, res.cut, res.missing, res.error) == ([], False, False, None)
    assert _scan("...").asof[ISSUE]                     # 「짓는 중」 으로 읽히지 않는다


# ── 끝나는 길 ──────────────────────────────────────────────────────────────────

def test_limit_cuts():
    index_docs([_doc(f"b{i}", body="바늘글") for i in range(6)] + [_doc("t", "바늘글")])
    res = _scan("바늘글", limit=3)
    assert _keys(res) == ["t", "b5", "b4"] and res.cut
    assert not _scan("바늘글", limit=50).cut


def test_early_rows_come_before_the_end(children):
    """먼저 찾은 행은 훑기가 끝나기 전에 온다."""
    index_docs([_doc("stuck", body=RUNAWAY), _doc("quick", body="aaa")])
    stop, early = threading.Event(), []

    def on_rows(hits):
        early.extend(h.key for h in hits)
        stop.set()
    res = _scan("(a+)+$", regex=True, cancel=stop, on_rows=on_rows)
    assert early == ["quick"] and _keys(res) == ["quick"] and res.cut


def test_rows_behind_the_first_batch_arrive_during_a_stall(children):
    """첫 묶음 바로 뒤에 찾은 행도 다음 행을 기다리지 않고 온다 — 자식이 식에 갇혀 있는 동안이다."""
    index_docs([_doc("stuck", body=RUNAWAY), _doc("q1", body="aaa"), _doc("q2", body="aaa")])
    stop, early, state, threads = threading.Event(), [], [], set()
    guard = threading.Timer(15, stop.set)               # 안 오면 여기서 끝난다
    guard.start()

    def on_rows(hits):
        threads.add(threading.get_ident())
        early.extend(h.key for h in hits)
        if len(early) == 2:
            state.append((stop.is_set(), children[0].poll()))
            stop.set()
    res = _scan("(a+)+$", regex=True, cancel=stop, on_rows=on_rows)
    guard.cancel()
    assert early == ["q2", "q1"] and state == [(False, None)]
    assert threads == {threading.get_ident()}           # 부른 스레드에서만 부른다
    assert _keys(res) == ["q2", "q1"]


def test_scan_leaves_no_open_files_or_threads():
    index_docs([_doc("stuck", body=RUNAWAY), _doc("q", body="aaa")])

    def held():
        return len(os.listdir("/proc/self/fd")), sum(t.name == "searchscan-read" for t in threading.enumerate())
    before = held()
    for _ in range(3):
        stop = threading.Event()
        _scan("(a+)+$", regex=True, cancel=stop, on_rows=lambda hits: stop.set())
        _scan("aaa")
    assert held() == before


def test_user_regex_never_runs_in_this_process(monkeypatch):
    index_docs([_doc("a", body="aaa")])
    real = re._compile                 # `re.search` 처럼 식을 바로 받는 길도 모두 여기를 지난다

    def guard(pat, flags):
        assert "(a+)+" not in str(pat)
        return real(pat, flags)
    monkeypatch.setattr(re, "_compile", guard)
    assert _keys(_scan("(a+)+$", regex=True, on_rows=lambda hits: None)) == ["a"]


def test_rows_found_just_before_a_stall_are_kept():
    """묶음 간격 안에 찾은 행도, 바로 뒤에서 식이 폭주해 그만둬도 결과에 남는다."""
    index_docs([_doc("stuck", body=RUNAWAY)] + [_doc(f"q{i}", body="aaa") for i in range(3)])
    stop = threading.Event()
    res = _scan("(a+)+$", regex=True, cancel=stop, on_rows=lambda hits: threading.Timer(1, stop.set).start())
    assert _keys(res) == ["q2", "q1", "q0"] and res.cut


def test_cancel_kills_a_runaway_regex(children):
    index_docs([_doc("stuck", body=RUNAWAY)])
    stop, at = threading.Event(), []

    def later():
        at.append(time.monotonic())
        stop.set()
    t = threading.Timer(1.5, later)
    t.start()
    res = _scan("(a+)+$", regex=True, cancel=stop)
    assert at and time.monotonic() - at[0] < 1          # 표식이 선 뒤에야, 1초 안에 돌아왔다
    assert (res.hits, res.cut, res.error) == ([], True, None)
    assert [p.poll() for p in children] == [-signal.SIGKILL]


def test_already_cancelled_starts_nothing(children):
    index_docs([_doc("a", body="x")])
    stop = threading.Event()
    stop.set()
    res = _scan("x", cancel=stop)
    assert res.hits == [] and res.cut and children == []


def test_callback_failure_leaves_no_child(children):
    index_docs([_doc("stuck", body=RUNAWAY), _doc("quick", body="aaa")])

    def boom(hits):
        raise RuntimeError("받는 쪽 실패")
    with pytest.raises(RuntimeError):
        _scan("(a+)+$", regex=True, on_rows=boom)
    assert [p.poll() for p in children] == [-signal.SIGKILL]


@pytest.mark.parametrize("text", [r"\p{Hangul}", "(", "a{99999999999}", "(?au)x", "(?a)(?u)x"])
def test_regex_python_cannot_read(text):
    index_docs([_doc("a", body="x")])
    res = _scan(text, regex=True)
    assert res.hits == [] and res.error == "이 종류에서는 이 정규식을 못 읽는다"


def test_broken_meta_does_not_lose_the_row():
    index_docs([_doc("a", body="바늘글"), _doc("b", body="바늘글"), _doc("c", body="바늘글", meta={"iid": 1})])
    conn = indexer.connect_rw()
    conn.execute("UPDATE doc SET meta = '{반쪽' WHERE key = 'a'")
    conn.execute("UPDATE doc SET meta = '[1]' WHERE key = 'b'")
    conn.commit()
    conn.close()
    res = _scan("바늘글")
    assert res.error is None and [(h.key, h.meta) for h in res.hits] == [("c", {"iid": 1}), ("b", {}), ("a", {})]


def test_missing_index(children):
    res = _scan("x", kinds=(ISSUE, TALK))
    assert res == textindex.Result([], {ISSUE: None, TALK: None}, False, True, None)
    assert children == []


def test_broken_index_is_an_error_not_an_empty_result():
    index_docs([_doc("a", body="x")])
    with open(textindex.db_path(), "wb") as f:
        f.write(b"not a database" * 100)
    for side in ("-wal", "-shm"):
        if os.path.exists(textindex.db_path() + side):
            os.unlink(textindex.db_path() + side)
    res = _scan("x")
    assert res.hits == [] and "DatabaseError" in res.error


def test_dead_child_is_an_error(children, monkeypatch):
    """자식이 끝 줄을 못 내고 죽었다 — 「없다」 로 읽히면 안 된다."""
    index_docs([_doc("a", body="x")])
    monkeypatch.setattr(searchscan.sys, "executable", "/bin/false")
    res = _scan("x")
    assert res.hits == [] and res.cut and res.error


def _gone(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] == "Z"
    except OSError:
        return True


def test_child_dies_with_its_parent(tmp_path):
    """부모가 강제로 죽으면 식 하나에 갇힌 자식도 죽는다 — 쓸 것이 없는 자식은 끊긴 출력으로는 모른다."""
    index_docs([_doc("stuck", body=RUNAWAY)])
    code = textwrap.dedent("""
        import subprocess, sys
        sys.path.insert(0, sys.argv[1])
        import config
        config.SEARCH_DIR = sys.argv[2]
        import searchscan
        real = subprocess.Popen
        def spy(*a, **kw):
            p = real(*a, **kw)
            print(p.pid, flush=True)
            return p
        searchscan.subprocess.Popen = spy
        searchscan.scan(("issue",), "(a+)+$", {"regex": True, "word": False, "case": "s"}, limit=5)
    """)
    p = subprocess.Popen([sys.executable, "-c", code, WD, os.path.dirname(textindex.db_path())],
                         stdout=subprocess.PIPE, text=True)
    try:
        child = int(p.stdout.readline())
        end = time.monotonic() + 20
        while time.monotonic() < end:                   # 식에 갇힐 때까지 — CPU 를 1초 넘게 썼다
            with open(f"/proc/{child}/stat") as f:
                ticks = int(f.read().rsplit(")", 1)[1].split()[11])
            if ticks > os.sysconf("SC_CLK_TCK"):
                break
            time.sleep(0.05)
        else:
            pytest.fail("자식이 식에 갇히지 않았다")
    finally:
        p.kill()
        p.wait()
        p.stdout.close()
    end = time.monotonic() + 5
    while not _gone(child) and time.monotonic() < end:
        time.sleep(0.02)
    alive = not _gone(child)
    if alive:
        os.kill(child, signal.SIGKILL)
    assert not alive


# ── 흘려보내기가 거는 조건(이슈 #20646 단추 셋) ─────────────────────────────────

def test_grade_range_filters_before_the_cap():
    """등급은 상한보다 먼저 건다 — 제목 맞음이 상한을 채워도 본문 몫이 비지 않는다."""
    index_docs([_doc("body", "딴 것", body="Needle 하나")] + [_doc(f"t{i}", "Needle 제목") for i in range(3)])
    res = searchscan.scan((ISSUE,), "Needle", _opts(case="s"), limit=2, grades=(2, 4))
    assert _graded(res) == {"body": 2} and not res.cut
    res = searchscan.scan((ISSUE,), "Needle", _opts(case="s"), limit=50, grades=(0, 1))
    assert sorted(_keys(res)) == ["t0", "t1", "t2"]


def test_per_kind_cap_keeps_every_kind():
    """종류마다 상한이 따로면 많은 종류가 적은 종류를 밀어내지 않는다."""
    index_docs([_doc("few", body="바늘", kind=LOG)] + [_doc(f"n{i}", body="바늘") for i in range(5)])
    res = searchscan.scan((ISSUE, LOG), "바늘", _opts(word=True), limit=6, per_kind=3)
    assert sorted(_keys(res)) == ["few", "n2", "n3", "n4"] and res.cut


def test_exact_is_one_literal_phrase():
    index_docs([_doc("near", body="여기 메뉴 묶음 이야기"), _doc("far", body="메뉴 하나와 묶음 하나")])
    res = searchscan.scan((ISSUE,), "메뉴 묶음", _opts(word=True), limit=50, exact=True)
    assert _keys(res) == ["near"]
