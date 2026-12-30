"""한 번 짓는 동안 한 번만 읽기, 그리고 짓기에서 던 계산이 같은 답을 내나(이슈 #20853)."""
import html
import os
import random
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import commits  # noqa: E402
import gitlog  # noqa: E402
import onelook  # noqa: E402
import tracker  # noqa: E402
import transcript  # noqa: E402
import verdict  # noqa: E402


def test_once_reads_once_only_inside_a_look():
    n = []
    read = lambda: n.append(1) or len(n)        # noqa: E731
    assert [onelook.once("k", read), onelook.once("k", read)] == [1, 2]
    with onelook.look():
        assert [onelook.once("k", read), onelook.once("k", read), onelook.once("j", read)] == [3, 3, 4]
    assert onelook.once("k", read) == 5


def test_a_failed_read_is_not_kept():
    with onelook.look():
        with pytest.raises(ZeroDivisionError):
            onelook.once("k", lambda: 1 / 0)
        assert onelook.once("k", lambda: 7) == 7


def test_merge_rows_are_copies(tmp_path):
    conn = tracker.connect(str(tmp_path / "t.db"))
    try:
        conn.execute("INSERT INTO merge_request(issue_id,branch,created,updated) VALUES(1,'b','t','t')")
        with onelook.look():
            tracker.merge_reqs(conn)[0]["branch"] = "고침"
            assert tracker.merge_reqs(conn)[0]["branch"] == "b"
    finally:
        conn.close()


def test_merge_rows_folds_the_same_commits_as_before():
    """옛 셈(하나씩 앞글자 견주기)과 같은 줄이 남는다 — 줄인 번호가 어느 쪽에 있어도."""
    def old(recorded, found):
        seen = [x for x in (str(r.get("sha") or "").strip().lower() for r in recorded) if x]
        out = list(recorded)
        for r in found:
            sha = str(r.get("sha") or "").strip().lower()
            if sha and not any(sha.startswith(x) or x.startswith(sha) for x in seen):
                out.append(r)
        return sorted(out, key=lambda r: r.get("at") or r.get("recorded") or "", reverse=True)
    rnd = random.Random(20853)
    for _ in range(200):
        pool = ["".join(rnd.choice("0a") for _ in range(40)) for _ in range(6)]
        pick = lambda: {"sha": rnd.choice(pool)[:rnd.choice((0, 3, 7, 40))].upper(), "at": str(rnd.randrange(9))}      # noqa: E731
        a, b = [pick() for _ in range(4)], [pick() for _ in range(6)]
        assert commits.merge_rows(a, b) == old(a, b)


def test_claimed_paths_same_as_unescaping_all():
    def old(text, limit):
        text = html.unescape(verdict._TAG_RE.sub(" ", verdict._BLOCK_RE.sub(" ", text)))
        out = []
        for m in verdict._PATH_RE.finditer(text):
            v = m.group(0).strip("./")
            ext = v.rsplit(".", 1)[-1].lower()
            if v.lower().endswith((".png", ".jpg", ".gif", ".svg", ".css")) or v in out:
                continue
            if ext in verdict._SRC_EXTS or ("/" in v and re.search("[a-z]", ext)):
                out.append(v)
        return out[:limit]
    rnd = random.Random(1)
    bits = ["a/b.py", "x.md", "&quot;", "&#x2F;", "&#10;", "&amp;", "&lt;c.py&gt;", "\n", " ", "<b>", "</b>", "<style>.a.b</style>", "1.2", "d.png",
            "&#46;py", "e", "/", "&nbsp;f.js", "\r\n", "<a\nhref='q.py'>"]
    for _ in range(300):
        text = "".join(rnd.choice(bits) for _ in range(60))
        assert verdict.claimed_paths(text, 5) == old(text, 5)


FULL = ["%040x" % n for n in range(1, 4)]


@pytest.fixture()
def asks(monkeypatch):
    got = []
    monkeypatch.setattr(verdict, "_GIT_MEMO", type(verdict._GIT_MEMO)())
    monkeypatch.setattr(verdict, "_repo_key", lambda rows: "r")
    monkeypatch.setattr(gitlog, "repo_spec", lambda key: {"path": "/r"})
    monkeypatch.setattr(gitlog, "resolve", lambda path, rev: got.append("resolve") or "x")
    monkeypatch.setattr(gitlog, "rev_list", lambda path, *revs: got.append("list") or FULL[:2])
    monkeypatch.setattr(gitlog, "name_status", lambda path, rng: got.append("files") or {"b.py": ("M", None), "a.py": ("A", None)})
    return got


def test_a_round_asks_git_once(asks):
    rows = [{"sha": s} for s in FULL[:2]]
    for _ in range(3):
        assert verdict.range_url(rows) == f"/git/r/{FULL[0]}^..{FULL[1]}"
        assert verdict.committed_paths(rows) == ["a.py", "b.py"]
    assert asks == ["resolve", "list", "files"]


def test_a_round_that_is_not_one_range_is_remembered_too(asks):
    rows = [{"sha": s} for s in FULL]
    assert [verdict.range_url(rows), verdict.range_url(rows)] == ["", ""] and asks == ["resolve", "list"]


@pytest.mark.parametrize("why", ["short", "error", "root"])
def test_answers_that_can_change_are_asked_again(asks, monkeypatch, why):
    rows = [{"sha": s[-8:] if why == "short" else s} for s in FULL[:2]]
    if why == "error":
        monkeypatch.setattr(gitlog, "rev_list", lambda *a: asks.append("list") or (_ for _ in ()).throw(gitlog.GitError("x")))
    if why == "root":
        monkeypatch.setattr(gitlog, "resolve", lambda *a: asks.append("resolve") or (_ for _ in ()).throw(gitlog.NotFound("x")))
    verdict.range_url(rows)
    n = len(asks)
    verdict.range_url(rows)
    assert len(asks) == 2 * n


@pytest.fixture()
def projects(tmp_path, monkeypatch):
    tmp_path = tmp_path / "projects"            # 위 폴더는 시험의 관제소 집이라 다른 폴더가 있다
    tmp_path.mkdir()
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path))
    transcript._PATH_MEMO.clear()
    transcript._WHERE.clear()
    for d in ("-a", "-a-b", "-c"):
        (tmp_path / d).mkdir()
        os.utime(tmp_path / d, (1, 1))
    yield tmp_path
    transcript._PATH_MEMO.clear()
    transcript._WHERE.clear()


def test_missing_records_list_the_folders_once(projects, monkeypatch):
    """지워진 옛 세션 백 건을 물어도 폴더 속은 한 번만 읽는다."""
    n, real = [], os.listdir
    monkeypatch.setattr(os, "listdir", lambda p: n.append(p) or real(p))
    assert [transcript.path_here(f"s{i}") for i in range(100)] == [None] * 100 and len(n) == 3


def test_a_new_record_is_found_at_once(projects):
    """정하는 자리(`path_here`·`path_sure`)는 방금 없던 것이 생기면 바로 안다. 폴더가 새로 생겨도 같다."""
    assert transcript.path_here("s") is None
    (projects / "-c" / "s.jsonl").write_text("")
    assert transcript.path_here("s") == transcript.path_sure("s") == str(projects / "-c" / "s.jsonl")
    assert transcript.path_here("t") is None
    (projects / "-new").mkdir()
    (projects / "-new" / "t.jsonl").write_text("")
    assert transcript.path_here("t") == str(projects / "-new" / "t.jsonl")
    (projects / "-new" / "u.jsonl").write_text("")         # 방금 고친 폴더는 수정 시각이 같아도 또 읽는다
    assert transcript.path_here("u") == str(projects / "-new" / "u.jsonl")


def test_one_look_walks_the_folders_once(projects, monkeypatch):
    """짓기 프로세스가 한 화면을 짓는 동안은 폴더도 한 번만 훑는다. 그 사이 지워진 기록은 없는 것이다."""
    (projects / "-a" / "s.jsonl").write_text("")
    n, real = [], os.scandir
    monkeypatch.setattr(os, "scandir", lambda p: n.append(p) or real(p))
    with onelook.look():
        assert [transcript.path_for(f"s{i}") for i in range(50)] == [None] * 50 and len(n) == 1
        os.remove(projects / "-a" / "s.jsonl")
        assert transcript.path_for("s") is None
    (projects / "-c" / "s.jsonl").write_text("")
    assert transcript.path_for("s") == str(projects / "-c" / "s.jsonl")


def test_the_first_folder_wins_as_glob_did(projects):
    for d in ("-a", "-a-b"):
        (projects / d / "s.jsonl").write_text("")
    import glob
    assert transcript.path_here("s") == sorted(glob.glob(str(projects / "*" / "s.jsonl")))[0]
    os.remove(transcript.path_here("s"))
    assert transcript.path_here("s") == str(projects / "-a" / "s.jsonl")
