"""이름 줄 훑기(이슈 #20646) — `linegrep.match` 가 사람이 친 말을 rg 표준 입력으로 찾는다."""
import re
import threading

import codecache
import linegrep


def _opts(**kw):
    return {"regex": False, "word": False, "case": "auto", "globs": [], **kw}


def _nos(lines, text, **kw):
    got, err = linegrep.match(lines, text, _opts(**kw))
    assert err is None, err
    return [i for i, _spans in got]


def _marked(lines, text, **kw):
    got, err = linegrep.match(lines, text, _opts(**kw))
    assert err is None, err
    return [[lines[i][s:e] for s, e in spans] for i, spans in got]


def test_case():
    lines = ["RelayClient.java", "relayclient.java", "other"]
    assert _nos(lines, "relay", case="s") == [1]
    assert _nos(lines, "Relay", case="s") == [0]
    assert _nos(lines, "Relay", case="i") == [0, 1]
    # 자동(코드 탭과 같다) — 대문자가 하나라도 있으면 가린다. 낱말마다가 아니라 친 글 전체로 정한다
    assert _nos(lines, "relay", case="auto") == [0, 1]
    assert _nos(lines, "Relay java", case="auto") == [0]
    assert _nos(["Relay JAVA"], "Relay java", case="auto") == []


def test_word_unit_in_hangul():
    lines = ["메뉴판 고치기", "메뉴 고치기", "새 메뉴", "내메뉴 하나", "메뉴-판"]
    assert _nos(lines, "메뉴", word=True) == [1, 2, 4]
    assert _nos(lines, "메뉴") == [0, 1, 2, 3, 4]


def test_all_words_must_be_in_the_line():
    lines = ["menu group", "group only", "menu only", "group of menu"]
    assert _nos(lines, "menu group") == [0, 3]
    assert _marked(lines, "menu group") == [["menu", "group"], ["group", "menu"]]


def test_overlapping_words_are_marked_once():
    # 한 낱말이 다른 낱말 안에 들어도 둘 다 든 줄이고, 표시할 자리는 겹치지 않는다
    assert linegrep.match(["RelayClient"], "RelayC Relay layClient", _opts()) == ([(0, [(0, 11)])], None)


def test_words_are_not_regex():
    assert _nos(["a.b", "axb", "-e x"], "a.b") == [0]
    assert _nos(["a.b", "axb", "-e x"], "-e") == [2]


def test_regex_is_one_expression():
    lines = ["RelayClient.java", "MyRelay.java", "Relay.javac", "Relay x.java"]
    assert _nos(lines, r"^Relay.*\.java$", regex=True, case="s") == [0, 3]
    assert _nos(lines, "Relay x", regex=True) == [3]
    assert _nos(["foobar", "foo bar"], "fo+", regex=True, word=True) == [1]


def test_bad_regex_says_the_same_as_the_code_tab(tmp_path):
    (tmp_path / "a.txt").write_text("x\n")
    got, err = linegrep.match(["x"], "(", _opts(regex=True))
    assert got == [] and err.startswith("정규식 오류")
    # 글자까지 같아야 화면이 두 종류의 오류를 한 번만 보인다
    assert err == codecache.grep_dir(str(tmp_path), "(", regex=True).error


def test_hangul_spans_are_characters():
    lines = ["관제소 메뉴 menu 묶음"]
    got, _ = linegrep.match(lines, "menu 묶음", _opts())
    assert got == [(0, [(7, 11), (12, 14)])]
    assert _marked(lines, r"메\S", regex=True) == [["메뉴"]]


def test_line_breaks_inside_a_line_keep_numbers_and_places():
    lines = ["첫\n줄 바늘", "\r\n둘째", "바늘"]
    assert linegrep.match(lines, "바늘", _opts()) == ([(0, [(4, 6)]), (2, [(0, 2)])], None)


def test_odd_bytes_do_not_stop_the_scan():
    # NUL 이 있으면 rg 는 이진으로 보고 멈추고, 맨 앞 BOM 은 떼거나 다른 인코딩으로 읽는다
    lines = ["\ufeffa 바늘", "b\x00c 바늘", "\udcff 바늘", "끝 바늘"]
    assert _marked(lines, "바늘") == [["바늘"]] * 4


def test_empty_inputs():
    assert linegrep.match([], "x", _opts()) == ([], None)
    assert linegrep.match([], "(", _opts(regex=True)) == ([], None)
    assert linegrep.match(["x"], "", _opts()) == ([], None)
    assert linegrep.match(["x"], "  ", _opts(regex=True)) == ([], None)
    assert linegrep.match(["x"], "...", _opts()) == ([], None)


def test_cancel_returns_nothing():
    stop = threading.Event()
    stop.set()
    assert linegrep.match(["x"], "x", _opts(), cancel=stop) == ([], None)


def test_cancel_while_rg_is_writing(monkeypatch):
    """긴 줄을 쓰던 rg 를 죽이면 마지막 줄이 반쪽이다 — 오류가 아니라 빈 목록이고, rg 는 거둬진다."""
    made, real = [], codecache.subprocess.Popen

    def spy(*a, **kw):
        made.append(real(*a, **kw))
        return made[-1]
    monkeypatch.setattr(codecache.subprocess, "Popen", spy)
    lines = ["menu 메뉴 " * 600] * 3000
    stopped = 0
    for n in range(12):
        stop = threading.Event()
        t = threading.Timer(0.02 * (n + 1), stop.set)
        t.start()
        got, err = linegrep.match(lines, "menu", _opts(regex=True), cancel=stop)
        t.cancel()
        assert err is None and len(got) in (0, len(lines))
        stopped += not got
    assert stopped                                      # 도는 중에 끊긴 판이 있었다
    assert all(p.returncode is not None for p in made)


def test_user_regex_never_runs_in_this_process(monkeypatch):
    """되짚기가 폭주하는 식을 이 프로세스의 `re` 로 돌리면 콘솔 전체가 멎는다."""
    real = re._compile                 # `re.search` 처럼 식을 바로 받는 길도 모두 여기를 지난다

    def guard(pat, flags):
        assert "(a+)+" not in str(pat)
        return real(pat, flags)
    monkeypatch.setattr(re, "_compile", guard)
    assert _nos(["a" * 60 + "!", "aaa"], "(a+)+$", regex=True) == [1]


def test_exact_is_one_literal_phrase():
    """정확히 `"…"` 는 낱말로 쪼개지 않고 글자 그대로 찾는다(정규식 단추가 켜져 있어도)."""
    lines = ["여기 메뉴 (묶음) 이야기", "메뉴 하나와 (묶음) 하나"]
    opts = {"regex": False, "word": False, "case": "auto", "globs": []}
    got, error = linegrep.match(lines, "메뉴 (묶음)", opts, exact=True)
    assert error is None and [i for i, _s in got] == [0]
