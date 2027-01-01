"""아이디어 통화의 찾기(`call_find`, 이슈 #20896 설계 4.4). 진짜 `claude` 는 안 띄운다."""
import os
import queue
import subprocess
import sys
import threading

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CORE = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, _CORE)
import call_find  # noqa: E402
import call_look  # noqa: E402
import codecache  # noqa: E402
import gitlog  # noqa: E402
import indexer  # noqa: E402
import search  # noqa: E402
import tracker  # noqa: E402
from tests.helpers import new_issue  # noqa: E402

TOKEN = "ghp_" + "a1B2c3D4e5F6" * 3                      # 글자 그대로 적으면 이 파일이 비밀값 검사에 걸린다
KEY = "-----BEGIN " + "OPENSSH PRIVATE KEY-----\n" + "b3BlbnNzaC1rZXktdjEAAAAA\n" * 30 + "QyNTUxOQAAACBkeylinetwo\n-----END " + "OPENSSH PRIVATE KEY-----"
REPOS = {"edge": {"label": "EdgeSquare", "path": "/x/edge", "base": "develop"},
         "watchdog": {"label": "관제소", "path": "/x/wd", "base": "main"},
         "mobile": {"label": "관제소 앱", "path": "/x/app", "base": "master"}}


class Proc:
    """`claude -p` 대역. `gate` 가 있으면 열릴 때까지 답이 안 온다."""

    def __init__(self, out="있어요. 목록에서 골라 봅니다.", rc=0, hang=False, gate=None):
        self.out, self.rc, self.hang, self.gate = out, rc, hang, gate
        self.returncode, self.killed, self.said, self.timeout = None, False, "", None
        self.started = threading.Event()

    def communicate(self, text=None, timeout=None):
        if text is not None:
            self.said, self.timeout = text, timeout
        self.started.set()
        if self.gate and not self.killed:
            assert self.gate.wait(5)
        if self.hang and not self.killed:
            raise subprocess.TimeoutExpired("claude", timeout)
        self.returncode = -9 if self.killed else self.rc
        return self.out, None

    def kill(self):
        self.killed = True
        if self.gate:
            self.gate.set()


class Spawn:
    def __init__(self, *procs):
        self.procs, self.calls = list(procs), []

    def __call__(self, argv, env, cwd):
        self.calls.append((argv, env, cwd))
        return self.procs.pop(0) if self.procs else Proc()


class Got(queue.Queue):
    def __call__(self, f):
        self.put(f)

    def next(self):
        return self.get(timeout=5)


def _row(kind, n, title=None):
    return (f"#{n} ", title or f"{kind} {n}", {"kind": kind, "href": f"/issues/{n}", "detail": "", "state": ""})


@pytest.fixture
def bare(monkeypatch, tmp_path):
    """색인 없이 — 제목은 비고, 코드 자리는 빈 폴더."""
    monkeypatch.setattr(call_look, "hits", lambda words, limit: ([], False))
    monkeypatch.setattr(call_find, "_root", lambda key, spec: str(tmp_path))
    return tmp_path


def _finder(*procs, level="code", **kw):
    spawn = Spawn(*procs)
    return call_find.Finder(level, repos=REPOS, spawn=spawn, **kw), spawn


def test_titles_come_first_and_the_code_answer_after(bare):
    proc, got = Proc(), Got()
    finder, spawn = _finder(proc)
    assert finder.names == ["EdgeSquare", "관제소", "관제소 앱"]
    assert finder.ask("막힌 이슈 모아 보기", "관제소", True, got) == 1
    first, done = got.next(), got.next()
    assert first == {"id": 1, "s": "titles", "q": "막힌 이슈 모아 보기", "repo": "관제소", "asked": True, "rows": [], "text": "", "miss": ""}
    assert done == dict(first, s="done", text="있어요. 목록에서 골라 봅니다.")
    argv, env, cwd = spawn.calls[0]
    assert argv[argv.index("--tools") + 1] == "Read,Grep,Glob" and argv[argv.index("--model") + 1] == "sonnet"
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert {"-p", "--strict-mcp-config", "--no-session-persistence"} <= set(argv)
    assert not [a for a in argv[:argv.index("--system-prompt")] if "Bash" in a or a.startswith("--allowed") or a == "--mcp-config"]
    assert cwd == str(bare) and env["MAX_THINKING_TOKENS"] == "0"
    assert "막힌 이슈 모아 보기" in proc.said and 0 < proc.timeout <= call_find.TIMEOUT


@pytest.mark.parametrize("name", ["watchdog", "관제소 ", "WatchDog"])
def test_a_repo_is_known_by_its_label_or_key(bare, name):
    got = Got()
    finder, spawn = _finder()
    finder.ask("말", name, False, got)
    assert [got.next()["repo"], got.next()["repo"]] == ["관제소", "관제소"] and len(spawn.calls) == 1


@pytest.mark.parametrize("level, repo", [("code", "모르는 곳"), ("code", ""), ("code", None), ("issues", "관제소")])
def test_without_a_known_repo_only_the_titles_come(bare, level, repo):
    got = Got()
    finder, spawn = _finder(level=level)
    assert finder.names == ([] if level == "issues" else ["EdgeSquare", "관제소", "관제소 앱"])
    finder.ask("말", repo, False, got)
    f = got.next()
    assert (f["s"], f["repo"], f["text"], f["miss"]) == ("done", "", "", "") and not spawn.calls and got.empty()


def test_a_slow_code_answer_is_cut_off_and_the_titles_stay(bare, monkeypatch):
    monkeypatch.setattr(call_look, "hits", lambda words, limit: ([_row("이슈", 3, "막힘")], False))
    proc, got = Proc(hang=True), Got()
    finder, _spawn = _finder(proc)
    finder.ask("말", "관제소", False, got)
    got.next()
    f = got.next()
    assert (f["s"], f["miss"], f["text"], [r["title"] for r in f["rows"]]) == ("done", "시간초과", "", ["#3 막힘"])
    assert proc.killed and proc.returncode == -9


def test_the_time_spent_getting_the_code_counts_against_the_limit(bare):
    ticks, got = iter([0.0, call_find.TIMEOUT + 1]), Got()
    finder, spawn = _finder(clock=lambda: next(ticks))
    finder.ask("말", "관제소", False, got)
    got.next()
    assert got.next()["miss"] == "시간초과" and not spawn.calls


@pytest.mark.parametrize("proc", [Proc(rc=1), Proc(out="  \n")])
def test_a_failed_answer_is_not_text(bare, proc):
    got = Got()
    finder, _spawn = _finder(proc)
    finder.ask("말", "관제소", False, got)
    got.next()
    f = got.next()
    assert (f["text"], f["miss"]) == ("", "실패")


def test_twenty_finds_a_call(bare):
    got = Got()
    finder, _spawn = _finder(level="issues")
    for n in range(1, call_find.LIMIT + 1):
        assert finder.ask("말", "", False, got) == n
        assert got.next()["id"] == n
    assert finder.ask("말", "", False, got) is None


def test_one_runs_and_only_the_newest_waits(bare):
    gate, got = threading.Event(), Got()
    first = Proc(gate=gate)
    finder, spawn = _finder(first)
    finder.ask("하나", "관제소", False, got)
    assert got.next()["s"] == "titles" and first.started.wait(5)
    finder.ask("둘", "관제소", True, got)
    assert finder.ask("셋", "관제소", False, got) == 3
    pushed = got.next()             # 도는 것이 끝나기 전에 온다
    assert (pushed["id"], pushed["s"], pushed["q"], pushed["miss"], pushed["asked"]) == (2, "done", "둘", "밀림", True)
    assert len(spawn.calls) == 1
    gate.set()
    assert [(f["id"], f["s"]) for f in (got.next(), got.next(), got.next())] == [(1, "done"), (3, "titles"), (3, "done")]
    assert got.empty() and len(spawn.calls) == 2


def test_nothing_comes_after_close(bare):
    proc, got = Proc(gate=threading.Event()), Got()
    finder, _spawn = _finder(proc)
    finder.ask("하나", "관제소", False, got)
    got.next()
    assert proc.started.wait(5)
    finder.ask("둘", "관제소", False, got)
    finder.close()
    assert proc.killed and finder.ask("셋", "관제소", False, got) is None
    for t in [t for t in threading.enumerate() if t.name.startswith("call-find")]:
        t.join(5)
    assert got.empty()


def test_an_error_stays_in_the_thread_and_only_its_kind_is_logged(bare, monkeypatch, capsys):
    def boom(argv, env, cwd):
        raise OSError("찾던 글이 섞인 예외 글")

    got = Got()
    finder = call_find.Finder("code", repos=REPOS, spawn=boom)
    finder.ask("말", "관제소", False, got)
    got.next()
    assert got.next()["miss"] == "실패"

    def bad(f):
        got(f)
        raise ValueError("찾던 글")

    finder.ask("말", "없음", False, bad)
    got.next()
    finder.ask("말", "없음", False, got)        # 앞의 예외 뒤에도 돈다
    assert got.next()["id"] == 3
    err = capsys.readouterr().err
    assert "OSError" in err and "ValueError" in err and "찾던 글" not in err


def test_the_real_claude_is_never_started_by_a_test():
    with pytest.raises(OSError):
        call_find._spawn(["claude"], env={}, cwd=".")


def test_rows_leave_room_for_ideas(bare, monkeypatch):
    found = [_row("이슈", n) for n in (1, 2, 3)] + [_row("결정 로그", 1, "이슈 1")] + [_row("회의록", n) for n in (7, 8, 9)]
    monkeypatch.setattr(call_look, "hits", lambda words, limit: (found, False))
    ideas = [{"title": f"녹음 {n}", "href": f"/thoughts/{n}", "text": f"token={TOKEN}\n수박"} for n in range(4)]
    got = Got()
    finder, _spawn = _finder(level="issues", ideas=lambda words: ideas)
    finder.ask("말", "", False, got)
    rows = got.next()["rows"]
    assert [r["title"] for r in rows] == ["#1 이슈 1", "#2 이슈 2", "#3 이슈 3", "녹음 0", "녹음 1", "녹음 2"]
    assert [r["kind"] for r in rows[-3:]] == ["아이디어"] * 3 and set(rows[0]) == {"kind", "title", "href", "text"}
    assert all(r["text"] == "수박" for r in rows[-3:])


def _indexed(*issues):
    conn = tracker.connect()
    try:
        got = [new_issue(conn, title, body=body) for title, body in issues]
    finally:
        conn.close()
    assert indexer.sync_once().get("sources")
    return got


def _found(q):
    return [r["title"].partition(" ")[2] for r in call_find.Finder("issues")._titles(q)[0]]


def test_an_issue_said_in_other_words_is_found():
    """한 글귀의 낱말이 다 들지는 않았어도, 여러 글귀의 낱말이 겹친 이슈가 앞에 선다."""
    _indexed(("머지 큐는 바뀐 곳의 시험만 먼저 돌린다", "전체는 세 시간마다"), ("시험 서버 비밀번호", ""), ("수박 밭", "물을 준다"))
    got = _found("시험 배포 / 바뀐 것만 / 먼저 돌리")
    assert got[0] == "머지 큐는 바뀐 곳의 시험만 먼저 돌린다" and "수박 밭" not in got


def test_the_likeliest_phrase_whole_in_a_title_is_not_pushed_out():
    """맨 앞의 글귀가 제목에 그대로 있는 이슈가 딴 낱말이 여럿 걸린 이슈들에 밀리면, 있는 것을 못 찾았다고 말한다(「막힌 이슈 / 이슈 멈춤 / 답 대기」)."""
    want = "막힌 이슈의 까닭과 누를 것을 묻기 전에 한 장으로 미리 알려 준다"
    others = [(t, "답 대기 이슈 멈춤 " * k) for n in range(10) for t, k in ((f"이슈 멈춤 {n}", 1), (f"답 대기 {n}", 3))]
    _indexed((want, ""), *others, *((f"막힌 배관 {n}", "") for n in range(40)))         # 「막힌」 이 드문 낱말이면 그것만으로 앞에 선다
    assert want in _found("막힌 이슈 / 이슈 멈춤 / 답 대기")


def test_one_word_brushed_is_not_a_find():
    _indexed(("계정 여유 발사 재개", "계정을 본다"),)
    assert _found("우주선 발사 / 달 여행 요금") == [] and _found("발사 재개 / 달 여행") == ["계정 여유 발사 재개"]


def test_an_issue_takes_one_row_whatever_it_was_found_by(bare, monkeypatch):
    found = [_row("리포트", 1, "이슈 1 구현"), _row("이슈", 1), _row("결정 로그", 1, "이슈 1"), _row("이슈", 2)]
    monkeypatch.setattr(call_look, "hits", lambda words, limit: (list(found), False))
    assert sorted(r["title"] for r in call_find.Finder("issues")._titles("이슈 / 구현")[0]) == ["#1 이슈 1", "#2 이슈 2"]


def test_every_way_is_scrubbed_and_searched(bare, monkeypatch):
    asked = []
    monkeypatch.setattr(call_look, "hits", lambda words, limit: asked.append(words) or ([], False))
    ideas = []
    call_find.Finder("issues", ideas=lambda w: ideas.append(w) or [])._titles(call_find.Finder.clean(f"막힌 이슈 / {TOKEN} / 답 대기 / / 하나 / 둘 / 셋"))
    assert asked == ["막힌 이슈", "답 대기", "하나", "둘"] and ideas == ["막힌 이슈 / 답 대기 / 하나 / 둘"]


def test_ideas_that_cannot_be_read_are_said_so(bare):
    def boom(words):
        raise RuntimeError("x")

    got = Got()
    finder, _spawn = _finder(level="issues", ideas=boom)
    finder.ask("말", "", False, got)
    assert got.next()["miss"] == "녹음"


def test_no_index_is_unseen_but_an_empty_result_is_not(monkeypatch):
    got = Got()
    finder, _spawn = _finder(level="issues")
    finder.ask("두리안파파야", "", False, got)
    f = got.next()
    assert (f["rows"], f["miss"]) == ([], "색인")
    conn = tracker.connect()
    try:
        new_issue(conn, "통화 화면")
    finally:
        conn.close()
    assert indexer.sync_once().get("sources")
    finder.ask("두리안파파야", "", False, got)
    f = got.next()
    assert (f["rows"], f["miss"]) == ([], "")


def test_an_excerpt_never_carries_a_cut_secret(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(call_find, "_root", lambda key, spec: str(tmp_path))
    conn = tracker.connect()
    try:
        cut = new_issue(conn, "통화 화면 만들기", body=f"열쇠는 {TOKEN} 수박을 심는다")     # 발췌의 창이 비밀값 가운데서 시작한다
        clean = new_issue(conn, "참외 밭", body="참외와 수박을 함께 심는다")
        keyed = new_issue(conn, "열쇠 적은 글", body=f"{KEY} 수박")                       # 머리 줄은 창 밖, 열쇠의 끝만 창에 든다
    finally:
        conn.close()
    assert indexer.sync_once().get("sources")
    raw = " ".join(h["detail"] for h in search.search_all("수박", code=False)["이슈"])
    assert TOKEN[-12:] in raw and TOKEN not in raw and "netwo" in raw      # 그대로 쓰면 새는 자리인지부터
    proc, got = Proc(out=f"있어요.\ntoken={TOKEN}"), Got()
    finder, _spawn = _finder(proc)
    finder.ask("수박", "관제소", False, got)
    first, done = got.next(), got.next()
    by = {r["title"].split()[0]: r for r in done["rows"]}
    assert set(by) == {f"#{cut}", f"#{clean}", f"#{keyed}"} and first["rows"] == done["rows"]
    assert "심는다" in by[f"#{clean}"]["text"] and by[f"#{clean}"]["text"].startswith(tracker.STATE_LABEL["open"])
    seen = str(first) + str(done) + proc.said + capsys.readouterr().err
    assert TOKEN[-12:] not in seen and "netwo" not in seen and "b3Blbn" not in seen and done["text"] == "있어요."


def test_words_with_a_secret_are_not_searched(bare, monkeypatch):
    asked, got = [], Got()
    monkeypatch.setattr(call_look, "hits", lambda words, limit: (asked.append(words) or [], False))
    finder, spawn = _finder()
    finder.ask(f"token={TOKEN}", "관제소", False, got)
    f = got.next()
    assert (f["s"], f["q"], f["miss"]) == ("done", "", "가림") and not asked and not spawn.calls


def test_where_the_code_is_read(monkeypatch):
    sha = "a" * 40
    monkeypatch.setattr(gitlog, "resolve", lambda path, base: sha)
    monkeypatch.setattr(codecache, "latest_worktree", lambda spec: "/latest")
    monkeypatch.setattr(codecache, "snapshot", lambda key, got: codecache.Snap(key, got, f"/snap/{key}", [], frozenset()))
    assert call_find._root("edge", REPOS["edge"]) == "/latest"
    assert call_find._root("watchdog", REPOS["watchdog"]) == "/snap/watchdog"       # 최신 워크트리는 EdgeSquare 것뿐
    monkeypatch.setattr(codecache, "latest_worktree", lambda spec: None)
    assert call_find._root("edge", REPOS["edge"]) == "/snap/edge"
    monkeypatch.setattr(codecache, "snapshot", lambda key, got: codecache.Pending(since=0))
    assert call_find._root("watchdog", REPOS["watchdog"]) is None


def test_a_snapshot_still_being_unpacked_is_said_so(bare, monkeypatch):
    monkeypatch.setattr(call_find, "_root", lambda key, spec: None)
    got = Got()
    finder, spawn = _finder()
    finder.ask("말", "관제소", False, got)
    got.next()
    assert got.next()["miss"] == "준비중" and not spawn.calls
