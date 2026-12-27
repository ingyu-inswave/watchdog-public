"""워크트리를 읽는 층(이슈 #20676 판 5) — 다른 PC 의 워크트리가 이 PC 의 것과 같은 화면으로 열리나, 두 PC 의 것이 섞이지 않나, 읽으면 안 되는 것을
안 읽나, 못 읽은 것을 「바뀐 것 없음」이라고 하지 않나, 묻는 횟수가 파일 수를 따라가지 않나.

`Road` 는 창구 자리에 서서 진짜 몸통(`farside.VERBS`)을 부르고 횟수를 센다. 소켓까지 지나는 것은 끝의 시험 하나다."""
import builtins
import contextlib
import json
import os
import re
import subprocess
import sys
import threading

import pytest

import config
import farside
import livediff
import mirror
import wipsnap
import workledger
import wtread
from test_codecache import _commit, _g

PNG = b"\x89PNG\r\n\x1a\n\0" + b"A" * 40


class Road:
    def __init__(self, repos):
        self.repos, self.asked, self.down = repos, [], ""

    def __call__(self, pc, do, args, *, timeout):
        self.asked.append((pc, do))
        if self.down:
            raise farside.Away(self.down)
        verb, args = farside.VERBS[do], json.loads(json.dumps(args))
        assert set(verb.keys) <= args.keys() <= {*verb.keys, *verb.maybe}, (do, args.keys())
        head, data = verb.body(verb.check(args))
        return {**json.loads(json.dumps(head)), "ok": True, "len": len(data)}, data

    def count(self, fn):
        n = len(self.asked)
        got = fn()
        return got, [do for _pc, do in self.asked[n:]]


@pytest.fixture(autouse=True)
def fresh():
    for memo in (livediff._changes_cache, wtread._behind, wtread._lists, wtread._forks):
        memo.clear()
    livediff._probe_cache.update(at=0.0, key=None, rows=None)


class World:
    """관제소의 저장소와, 거기서 복제한 작업자의 저장소와 워크트리 `i7`. 작업자의 커밋은 `gather` 가 관제소로 옮긴다."""

    def __init__(self, tmp, monkeypatch):
        self.hub, self.far, self.wt, self.mirror = tmp / "hub/app", tmp / "far/app", tmp / "far/i7", tmp / "mirror"
        self.hub.mkdir(parents=True)
        _g(self.hub, "init", "-q", "-b", "main")
        _commit(self.hub, "base", **{"src/a.py": "def a():\n    return 1\n", "doc/r.md": "# 제목\n\n본문\n", "img/logo.png": PNG,
                                    "gone.txt": "지워질 파일\n", ".gitignore": "*.secret\n.superpowers/\nHANDOFF.md\n"})
        _g(tmp, "clone", "-q", str(self.hub), str(self.far))
        _g(self.far, "worktree", "add", "-q", "-b", "feat", str(self.wt))
        _commit(self.wt, "커밋된 변경", **{"src/a.py": "def a():\n    return 2\n", "img/logo.png": PNG + b"B"})
        _g(self.wt, "rm", "-q", "gone.txt")
        (self.wt / "doc/r.md").write_text("# 제목\n\n본문 고침\n")
        (self.wt / "new.txt").write_text("새로 만든 것\n")
        (self.wt / "my.secret").write_text("비밀\n")
        (tmp / "outside.txt").write_text("밖의 것\n")
        os.symlink("my.secret", self.wt / "inlink")
        os.symlink(tmp / "outside.txt", self.wt / "outlink")
        monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(self.hub),))
        monkeypatch.setitem(config.MERGE_REPOS, "app", {"path": str(self.hub), "base": "main", "label": "app"})
        monkeypatch.setenv(mirror.ROOT_ENV, str(self.mirror))
        monkeypatch.setattr(farside, "repo_path", self._repo_path)
        self.road = Road({"app": self.far})
        monkeypatch.setattr(farside, "ask", self.road)
        self.gather()
        self.report()

    def _repo_path(self, key):
        if key != "app":
            raise farside.Refused(f"등록 안 된 저장소다: {key}")
        return str(self.far)

    def head(self, path=None):
        return _g(path or self.wt, "rev-parse", "HEAD").strip()

    def gather(self):
        _g(self.hub, "fetch", "-q", str(self.far), "+refs/heads/*:refs/pc/w1/heads/*", "+refs/wip/*:refs/wip/*")

    def report(self, pc="w1", trees=None):
        """작업자가 올린 워크트리 목록."""
        d = self.mirror / pc
        d.mkdir(parents=True, exist_ok=True)
        trees = trees if trees is not None else [
            {"path": str(self.far), "branch": "main", "head": self.head(self.far), "main": True, "ts": 1},
            {"path": str(self.wt), "branch": "feat", "head": self.head(), "main": False, "ts": 2}]
        (d / "trees.json").write_text(json.dumps({"at": 1, "repos": {"app": {"tips": "x", "trees": trees}}}))

    def snap(self):
        """작업자의 떠 두기와 관제소의 받기."""
        got = wipsnap.snapshot_repo(str(self.far), "w1", base="main")
        self.gather()
        return got

    def tree(self, name="i7"):
        return livediff.resolve(f"w1:{name}")

    def ask(self, do, **a):
        return self.road("w1", do, {"repo": "app", "path": str(self.wt), **a}, timeout=1)

    def far_changes(self, view="wt"):
        return json.loads(self.ask("changes", view=view, base=self.head(self.hub))[1])


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def page(path, agents=None, **q):
    r = livediff.handle(path, {k: [v] for k, v in q.items()}, agents=agents if agents is not None else [])
    return r.body.decode() if isinstance(r.body, bytes) else r.body


# ── 같은 화면 ─────────────────────────────────────────────────────────────

def test_a_far_worktree_reads_like_a_local_one(world):
    """같은 폴더를 이 PC 의 것으로 읽은 답과 창구로 읽은 답이 같다."""
    far = world.tree()
    here = livediff.WT("i7", str(world.wt), str(world.far), "main")
    for view in (livediff.VIEW_ALL, livediff.VIEW_WT):
        a, b = livediff.changes(here, view), livediff.changes(far, view)
        pick = lambda ch: [(c.code, c.path, c.orig, c.raw, c.add, c.dele) for c in ch.rows]
        assert pick(a) == pick(b) and a.status_paths == b.status_paths and (a.head, a.branch, a.total) == (b.head, b.branch, b.total)
        for c, d in zip(a.rows, b.rows):
            assert livediff._sec_sig(here, c) == livediff._sec_sig(far, d)
            assert livediff._row_kind(here, c) == livediff._row_kind(far, d) and livediff._diff_text(here, a, c) == livediff._diff_text(far, b, d)
            if c.path != "outlink":
                assert livediff._read_work(here, c) == livediff._read_work(far, d), c.path
    assert livediff.changes(here, "all").base == livediff.changes(far, "all").base
    assert (far.slug, far.branch, far.pc, far.repo) == ("w1:i7", "feat", "w1", str(world.hub))


def test_screens_open_in_one_or_two_questions(world):
    html, asked = world.road.count(lambda: page("/live/w1%3Ai7"))
    assert asked == ["changes", "diff"] and "return 2" in html and "새로 만든 것" in html and "/live/w1%3Ai7/f/src/a.py" in html
    fp = re.search(r'data-lvfp="([^"]+)"', html)[1]
    got, asked = world.road.count(lambda: json.loads(page("/live/w1%3Ai7/v")))
    assert asked == ["changes"] and got["fp"] == fp
    for path, want in (("src/a.py", "return 2"), ("doc/r.md", "본문 고침"), ("new.txt", "새로 만든 것"), ("gone.txt", "지워질 파일"), ("img/logo.png", "/raw/")):
        html, asked = world.road.count(lambda: page("/live/w1%3Ai7/f/" + path))
        assert want in html and len(asked) <= 2, (path, asked)
        fp = re.search(r'data-lvfp="([^"]+)"', html)[1]
        assert json.loads(page("/live/w1%3Ai7/v", p=path))["fp"] == fp
    html, asked = world.road.count(lambda: page("/live/w1%3Ai7/f/src/a.py", sec="1"))
    assert "return 2" in html and len(asked) <= 2
    livediff._changes_cache.clear()
    r, asked = world.road.count(lambda: livediff.handle("/live/w1%3Ai7/raw/img/logo.png", {}))
    assert r.body == PNG + b"B" and len(asked) == 2
    r, asked = world.road.count(lambda: livediff.handle("/live/w1%3Ai7/raw/img/logo.png", {"a": ["1"]}))
    assert r.body == PNG and asked == []                       # 기준의 것은 관제소의 저장소에 있다


def test_questions_do_not_follow_the_number_of_files(world, monkeypatch):
    for i in range(40):
        (world.wt / f"n{i:02}.txt").write_text("줄\n" * 30)
    monkeypatch.setattr(livediff, "STREAM_BUDGET", 200)
    html, asked = world.road.count(lambda: page("/live/w1%3Ai7"))
    assert asked == ["changes", "diff"] and "예산 200줄을 다 썼다" in html and html.count('data-lvlazy="1"') > 30
    monkeypatch.setattr(wtread, "DIFF_BYTES", 300)             # 예산보다 나르는 한도가 먼저 찬다
    html, asked = world.road.count(lambda: page("/live/w1%3Ai7"))
    assert asked == ["changes", "diff"] and "한 번에 받을 만큼 다 받았다" in html


NAMES = ["한글 이름.txt", 'a "q".txt', "tab\t.txt", "glob*[x]?.txt", "#c.txt", "back\\slash.txt", "b/x b/x.txt", " 앞뒤 ", "줄\n바꿈.txt"]


def _odd_tree(world):
    """git 이 이름과 꼴을 갖가지로 적는 변경들."""
    wt = world.wt
    (wt / "b/x b").mkdir(parents=True)
    _commit(wt, "갖가지", **{**{n: f"처음 {i}\n" for i, n in enumerate(NAMES)}, "move.txt": "옮길 것\n" * 9, "move2.txt": "또 옮길 것\n" * 9,
                          "type.txt": "글\n", "mode.sh": "#!/bin/sh\n", "crlf.txt": "가\r\n나\r\n", "same.txt": "x\n"})
    _g(wt, "update-ref", "refs/heads/old", "HEAD")
    for n in NAMES:
        (wt / n).write_text("고침\ndiff --git a/new.txt b/new.txt\n")
        (wt / ("새 " + n.replace("/", "_"))).write_text("새것\ndiff --git a/new.txt b/new.txt")
    _g(wt, "mv", "move.txt", "moved.txt")
    _g(wt, "mv", "move2.txt", "옮긴 것.txt")
    (wt / "type.txt").unlink()
    (wt / "type.txt").symlink_to("same.txt")
    (wt / "mode.sh").chmod(0o755)
    (wt / "crlf.txt").write_bytes("가\r\n다\r\n".encode())
    (wt / "empty").touch()
    (wt / "bin.dat").write_bytes(b"\0\1\2")
    (wt / "run.sh").write_text("x\n")
    (wt / "run.sh").chmod(0o755)
    return world.head()


def test_many_diffs_in_one_run_are_the_same_as_one_by_one(world, monkeypatch):
    base = _odd_tree(world)
    git, git_rc = wtread._runner(str(world.wt))
    rows, _st = wtread.read_rows(git, "wt", base)
    assert {c.code for c in rows} >= {"M", "R", "T", "?"} and len(rows) > 24
    rows.reverse()
    want = [[c.path, *wtread.read_diff(git, git_rc, base, c.code, c.path, c.orig)] for c in rows]
    ran, real = [], subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda argv, *a, **k: (ran.append(argv), real(argv, *a, **k))[1])
    monkeypatch.setattr(wtread, "DIFF_SEC", 20)
    own = lambda: {str(p): p.stat().st_mtime_ns for p in (world.far / ".git").rglob("*")}
    before = own()
    got = json.loads(world.ask("diff", base=base, files=[[c.code, c.path, c.orig] for c in rows])[1])
    assert [r[:3] for r in got] == want
    assert own() == before                                      # 세션의 색인도 객체도 안 건드린다
    assert len(ran) <= 7, [a[3:5] for a in ran]                  # 파일 수를 안 따라간다


def _diffs(world, files, **a):
    return {r[0]: r for r in json.loads(world.ask("diff", base=world.head(), files=files, **a)[1])}


@pytest.mark.parametrize("lines", [0, 1])
def test_a_file_that_became_a_link_shows_both_halves(world, lines):
    """스테이지에서 고친 뒤 심링크로 바꾼 파일(`MT`)은 git 이 지움과 새로 만듦 두 덩이로 낸다. 예산이 그 사이에서 차도 반쪽만 오지 않는다."""
    _commit(world.wt, "둘", **{"m.txt": "처음\n", "z.txt": "가\n"})
    (world.wt / "m.txt").write_text("스테이지\n")
    _g(world.wt, "add", "m.txt")
    (world.wt / "m.txt").unlink()
    (world.wt / "m.txt").symlink_to("z.txt")
    (world.wt / "z.txt").write_text("나\n")
    row, = [c for c in livediff.changes(world.tree(), "wt").rows if c.path == "m.txt"]
    assert (row.raw, row.code) == ("MT", "M")
    rows = _diffs(world, [["M", "m.txt", ""], ["M", "z.txt", ""]], lines=lines, per=100)
    assert "-처음" in rows["m.txt"][1] and "+z.txt" in rows["m.txt"][1] and not rows["m.txt"][2]
    assert lines or "+나" in rows["z.txt"][1] and "z.txt\n\\" not in rows["z.txt"][1]


def test_two_renames_with_one_header_keep_their_own_text(world):
    """`p1` → `q b/r` 와 `p1 b/q` → `r` 의 머리줄은 둘 다 `diff --git a/p1 b/q b/r` 다."""
    _commit(world.wt, "둘", **{"p1": "하나\n" * 9, "p1 b/q": "둘\n" * 9})
    (world.wt / "q b").mkdir()
    _g(world.wt, "mv", "p1", "q b/r")
    _g(world.wt, "mv", "p1 b/q", "r")
    (world.wt / "q b/r").write_text("하나\n" * 9 + "하나 끝\n")
    (world.wt / "r").write_text("둘\n" * 9 + "둘 끝\n")
    rows = _diffs(world, [["R", "q b/r", "p1"], ["R", "r", "p1 b/q"]])
    assert "+하나 끝" in rows["q b/r"][1] and "+둘 끝" in rows["r"][1]
    assert "둘 끝" not in rows["q b/r"][1] and "하나 끝" not in rows["r"][1]


@pytest.mark.parametrize("n", [1, 3])
def test_a_new_file_swapped_after_the_check_is_not_reopened_by_git(world, monkeypatch, n):
    """새 파일을 본 뒤 git 이 뜨기 전에 그 폴더가 무시된 폴더로 가는 심링크로 바뀐 때."""
    (world.wt / "d").mkdir()
    (world.wt / "x.secret").mkdir()
    for i in range(3):
        (world.wt / f"d/{i}").write_text("보여도 되는 것\n")
        (world.wt / f"x.secret/{i}").write_text("IGNORED\n")
    real = wtread._texts

    def texts(*a):
        (world.wt / "d").rename(world.wt / "d2")
        (world.wt / "d").symlink_to("x.secret")
        return real(*a)
    monkeypatch.setattr(wtread, "_texts", texts)
    rows = _diffs(world, [["?", f"d/{i}", ""] for i in range(n)])
    assert all("IGNORED" not in text for _path, text, *_ in rows.values()) and all(r[1] or r[2] for r in rows.values())


def test_a_new_file_reads_the_same_alone(world):
    """하나만 물은 새 파일도 git 이 그 자리에서 연 것과 같은 글이다 — 끝줄, 실행 비트, 이진, 빈 파일, 심링크, 정한 필터까지."""
    _odd_tree(world)
    (world.wt / ".gitattributes").write_text("*.up filter=up\n*.tc diff=tc\n*.crlf text\n")
    _g(world.far, "config", "filter.up.clean", "tr a-z A-Z")
    _g(world.far, "config", "diff.tc.textconv", "sed s/^/tc:/")
    for name in ("a.up", "a.tc", "a.crlf"):
        (world.wt / name).write_bytes(b"one\r\ntwo\r\n")
    (world.wt / "in2").symlink_to("my.secret")
    (world.wt / "out2").symlink_to(world.wt.parent.parent / "outside.txt")
    git, git_rc = wtread._runner(str(world.wt))
    news = [c.path for c in wtread.read_rows(git, "wt", "")[0] if c.code == "?"]
    assert len(news) > 14 and {"empty", "bin.dat", "run.sh", "in2", "out2"} <= {*news}
    own = lambda: {str(p): p.stat().st_mtime_ns for p in (world.far / ".git").rglob("*")}
    before = own()
    for path in news:
        assert _diffs(world, [["?", path, ""]])[path][1:3] == [*wtread.read_diff(git, git_rc, "", "?", path)], path
    assert own() == before


def test_a_huge_new_file_is_not_carried(world, monkeypatch):
    monkeypatch.setattr(wtread, "DIFF_BYTES", 500)
    (world.wt / "big.txt").write_text("줄\n" * 500)
    (world.wt / "big.bin").write_bytes(b"\0" * 5000)
    assert "너무 크다(2,000바이트)" in _diffs(world, [["?", "big.txt", ""]])["big.txt"][2]
    assert _diffs(world, [["?", "big.bin", ""]])["big.bin"][1].endswith("\nBinary files /dev/null and b/big.bin differ\n")


def test_diffs_out_of_time_keep_what_arrived(world, monkeypatch):
    """파일 하나의 차이가 안 끝나도 앞서 온 것은 펴지고, 나머지는 접힌 절로 남고, 화면이 되풀이해 받지 않는다."""
    for i in range(20):
        (world.wt / f"n{i:02}.txt").write_text(f"새 줄 {i}\n")
        os.utime(world.wt / f"n{i:02}.txt", ns=(1, 10**18 * 2 - i * 10**12))            # 최근 것부터 n00, n01, …
    (world.wt / ".gitattributes").write_text("n10.txt diff=slow\n")
    _g(world.far, "config", "diff.slow.textconv", "sleep 30; cat")
    monkeypatch.setattr(wtread, "DIFF_SEC", 1.0)
    html, asked = world.road.count(lambda: page("/live/w1%3Ai7"))
    assert asked == ["changes", "diff"] and "지금은 모른다" not in html
    assert all(f"새 줄 {i}<" in html for i in range(10)) and "return 2" in html
    assert "새 줄 10<" not in html and 'data-lvpath="n10.txt"' in html and "한 번에 받을 만큼 다 받았다" in html
    assert re.search(r'data-lvfp="([^"]+)"', html)[1] == json.loads(page("/live/w1%3Ai7/v"))["fp"]
    assert "안에 안 끝났다" in page("/live/w1%3Ai7/f/n10.txt", sec="1")
    monkeypatch.setattr(wtread, "DIFF_SEC", 0)
    html = page("/live/w1%3Ai7")
    assert "지금은 모른다" not in html and html.count('data-lvlazy="1"') >= 25


def test_a_file_that_cannot_be_read_does_not_stop_the_others(world):
    for name in ("doc/r.md", "new.txt"):
        (world.wt / name).chmod(0)
    if os.access(world.wt / "new.txt", os.R_OK):
        pytest.skip("root 는 다 읽는다")
    rows = {r[0]: r for r in json.loads(world.ask("diff", base=world.head(world.hub), files=[
        ["M", "doc/r.md", ""], ["?", "new.txt", ""], ["M", "src/a.py", ""], ["?", "inlink", ""], ["D", "gone.txt", ""]])[1])}
    assert rows["doc/r.md"][2] and rows["new.txt"][2] and "return 2" in rows["src/a.py"][1] and "my.secret" in rows["inlink"][1]
    assert "지워질 파일" in rows["gone.txt"][1]


def test_base_is_the_hubs_even_when_the_workers_branch_is_old(world):
    """작업자의 `main` 은 낡았고 세션은 관제소의 새 `main` 을 합쳤다. 갈림점은 관제소의 것으로 잰다."""
    _commit(world.hub, "관제소가 앞서간다", **{"other.txt": "딴 일\n"})
    _g(world.wt, "fetch", "-q", str(world.hub), "main")
    _g(world.wt, "stash", "-q")
    _g(world.wt, "merge", "-q", "-m", "합친다", "FETCH_HEAD")
    merged = world.head(world.hub)
    # 목록도 받은 ref 도 아직 옛 HEAD 를 말하지만 그 PC 에 관제소의 끝이 있다
    ch, asked = world.road.count(lambda: livediff.changes(world.tree(), "all"))
    assert ch.base == merged and "other.txt" not in ch.by_path and asked == ["changes"]
    # 관제소가 더 앞서가면 그 PC 에 없는 커밋이다. 옛 갈림점으로 답하고, 새 HEAD 를 받은 뒤에는 다시 재서 한 번 더 묻는다
    _commit(world.hub, "또 앞서간다", **{"other2.txt": "딴 일\n"})
    ch, asked = world.road.count(lambda: livediff.changes(world.tree(), "all"))
    assert asked == ["changes"] and ch.head == world.head() and ch.base != merged and not ch.base_err
    world.gather()
    ch, asked = world.road.count(lambda: livediff.changes(world.tree(), "all"))
    assert ch.base == merged and "other.txt" not in ch.by_path and asked == ["changes", "changes"]
    world.report()
    ch, asked = world.road.count(lambda: livediff.changes(world.tree(), "all"))
    assert ch.base == merged and asked == ["changes"]


def test_a_commit_the_hub_has_not_fetched_still_opens(world):
    """목록이 새 HEAD 를 말했고 관제소는 그 커밋도, 그 PC 는 관제소의 새 기준도 아직 없다. 둘 다 아는 커밋으로 잰다."""
    fork = world.head(world.hub)
    _commit(world.hub, "관제소가 앞서간다", **{"other.txt": "딴 일\n"})
    _commit(world.wt, "아직 안 받은 커밋", **{"x.txt": "x\n"})
    _g(world.far, "worktree", "add", "-q", "-b", "처음", str(world.far.parent / "i8"))
    _commit(world.far.parent / "i8", "한 번도 안 받은 브랜치", **{"y.txt": "y\n"})
    world.report(trees=[{"path": str(p), "branch": b, "head": world.head(p), "main": False, "ts": 1}
                        for p, b in ((world.wt, "feat"), (world.far.parent / "i8", "처음"))])
    for name, file in (("i7", "x.txt"), ("i8", "y.txt")):
        ch, asked = world.road.count(lambda: livediff.changes(world.tree(name), "all"))
        assert (ch.base_err, ch.base, ch.head, asked) == ("", fork, world.head(world.far.parent / name), ["changes"]) and file in ch.by_path
    probes = wtread.far_probes(list(wtread.far_trees().trees.values()), 20)
    assert [(p.err, p.base) for p in probes] == [("", fork)] * 2


def test_a_base_the_worker_does_not_have_is_said(world):
    """둘 다 아는 커밋을 하나도 못 찾으면 그렇다고 한다."""
    _commit(world.hub, "관제소가 앞서간다", **{"other.txt": "딴 일\n"})
    _commit(world.wt, "아직 안 받은 커밋", **{"x.txt": "x\n"})
    (world.wt / "doc/r.md").write_text("또 고침\n")
    world.report()
    for ref in _g(world.hub, "for-each-ref", "--format=%(refname)", "refs/pc").split():
        _g(world.hub, "update-ref", "-d", ref)
    ch = livediff.changes(world.tree(), "all")
    assert "그 PC 에 아직 없다" in ch.base_err and "저절로 이어진다" in ch.base_err and not ch.rows and ch.head == world.head()
    assert "기준선을 못 잡았다" in page("/live/w1%3Ai7") and "바뀐 파일이 없다" not in page("/live/w1%3Ai7")
    assert "doc/r.md" in page("/live/w1%3Ai7", view="wt")
    assert "그 PC 에 아직 없다" in page("/live/w1%3Ai7/f/doc/r.md")


def test_away_says_so_even_without_a_base(world, monkeypatch):
    world.snap()
    world.road.down = DOWN
    _g(world.hub, "branch", "딴-뿌리", _g(world.hub, "commit-tree", "HEAD^{tree}", "-m", "공통 조상이 없다").strip())
    monkeypatch.setitem(config.MERGE_REPOS, "app", {"path": str(world.hub), "base": "딴-뿌리", "label": "app"})
    html = page("/live/w1%3Ai7")
    assert "기준선을 못 잡았다" in html and DOWN in html and "에 떠 둔 것" in html


def test_pair_asks_once(world):
    far = world.tree()
    (a, w), asked = world.road.count(lambda: wtread.pair(far))
    assert asked == ["changes"] and (a.view, w.view) == ("all", "wt")
    assert [c.path for c in a.rows] == [c.path for c in livediff.changes(far, "all").rows]
    assert [c.path for c in w.rows] == [c.path for c in livediff.changes(far, "wt").rows]
    here = livediff.WT("i7", str(world.wt), str(world.far), "main")
    (a, w), asked = world.road.count(lambda: wtread.pair(here))
    assert asked == [] and w.rows and len(a.rows) > len(w.rows)


# ── 두 PC 가 안 섞인다 ────────────────────────────────────────────────────

@pytest.fixture
def twins(world, monkeypatch):
    """이 PC 와 w1, w2 에 같은 경로의 워크트리 `i7` 과 같은 이름의 본체 `app` 이 있다."""
    here = world.hub.parent / "i7"
    _g(world.hub, "worktree", "add", "-q", "-b", "mine", str(here))
    (here / "hub.txt").write_text("관제소\n")
    trees = [{"path": str(world.hub), "branch": "main", "head": world.head(), "main": True, "ts": 1},
             {"path": str(here), "branch": "feat", "head": world.head(), "main": False, "ts": 2}]
    for pc in ("w1", "w2"):
        world.report(pc, trees)
    head = world.head()

    def ask(pc, do, args, *, timeout):
        world.road.asked.append((pc, do))
        rows = [["?", f"{pc}.txt", "", "??", "", "", f"{pc}:1", False]]
        base = world.head(world.hub)
        if do == "changes":
            got = {"head": head, "branch": "feat", "views": {"all": {"base": base, "err": "", "rows": rows, "status": [f"{pc}.txt"]}}}
        else:
            got = {path: [head, pc, base, int(pc[1]), 0, ""] for v in args["repos"].values() for path, _base in v}
        return {}, json.dumps(got).encode()
    monkeypatch.setattr(farside, "ask", ask)
    return here


def test_same_path_and_name_on_two_pcs_stay_apart(world, twins):
    trees, lost = livediff._everywhere()
    assert {*trees} == {"app", "i7", "w1:app", "w1:i7", "w2:app", "w2:i7"} and not lost
    assert {*livediff.worktrees()} == {"app", "i7"}                              # 이 PC 의 경로로 읽는 자리에는 안 섞인다
    assert len({w.path for w in trees.values()}) == 2 and len({w.key for w in trees.values()}) == 6
    got = {s: [*livediff.changes_cached(livediff.resolve(s), "all").by_path] for s in ("i7", "w1:i7", "w2:i7")}
    assert got == {"i7": ["hub.txt"], "w1:i7": ["w1.txt"], "w2:i7": ["w2.txt"]}
    assert got == {s: [*livediff.changes_cached(livediff.resolve(s), "all").by_path] for s in got}      # 메모에서 나와도 같다
    probes = {p.wt.slug: p for p in livediff.probe_all_cached(trees.values())}
    assert (probes["i7"].branch, probes["w1:i7"].branch, probes["w2:i7"].branch) == ("mine", "w1", "w2")
    assert (probes["i7"].n_all, probes["w1:i7"].n_all, probes["w2:i7"].n_all) == (1, 1, 2)


def test_sessions_sit_on_their_own_pcs_worktree(world, twins):
    trees, _lost = livediff._everywhere()
    agents = [{"id": "a", "cwd": str(twins), "pid": 1, "state": "working"},
              {"id": "b", "cwd": str(twins) + "/sub", "pid": "w1:9", "pc": "w1", "state": "blocked", "lost": False},
              {"id": "c", "cwd": str(twins), "pid": "w2:9", "pc": "w2", "state": "working", "lost": True},
              {"id": "d", "cwd": "/딴/곳", "pid": "w2:8", "pc": "w2", "state": "working"}]
    got = {k: [a["id"] for a in v] for k, v in livediff.sessions_by_worktree(agents, trees).items()}
    assert got == {str(twins): ["a"], f"w1:{twins}": ["b"], f"w2:{twins}": ["c"]}
    assert "모름" in livediff.session_badges([agents[2]]) and "working" not in livediff.session_badges([agents[2]])
    assert livediff._moving([agents[2]]) == 1                                  # 도는지 모르는 것을 쉰다고 하지 않는다
    html = page("/live", agents)
    assert html.index("/live/w1%3Ai7") < html.index("/live/i7")
    assert "움직이는 것 2 · 모름 1<" in html                                      # 도는지 모르는 것은 움직이는 것으로 안 센다


# ── 창구가 안 읽는 것 ─────────────────────────────────────────────────────

def test_a_folder_turned_into_a_link_opens_nothing_behind_it(world):
    """추적하던 `conf/key` 의 `conf` 가 심링크로 바뀌면 이름은 색인에 남고 실체는 딴 파일이다."""
    _commit(world.wt, "conf", **{"conf/key": "처음 값\n", "conf/config": "처음 값\n", "conf/link": "처음 값\n"})
    behind = world.wt / "priv.secret"
    behind.mkdir()
    (behind / "key").write_text("IGNORED SECRET\n")
    (behind / "link").symlink_to("IGNORED-TARGET")
    base = world.head(world.hub)
    (world.wt / "conf").rename(world.wt / "old")
    for target in ("priv.secret", str(world.far / ".git")):
        (world.wt / "conf").unlink(missing_ok=True)
        (world.wt / "conf").symlink_to(target)
        for file in ("conf/key", "conf/config", "conf/link", "conf/HEAD"):
            with pytest.raises(farside.Gone):
                world.ask("file", file=file, at=0, size=100)
            for code in "?M":
                [(_path, text, why, data, bad)] = json.loads(world.ask("diff", base=base, files=[[code, file, ""]], work=100)[1])
                assert data is None and bad and (code == "M" or why) and "IGNORED" not in text and "repositoryformat" not in text, (file, code, text)


@pytest.mark.parametrize("file", ["src/a.py", "doc/r.md"])
def test_a_link_put_in_after_the_check_is_not_followed(world, monkeypatch, file):
    """git 에 물은 뒤 여는 사이에 파일이나 그 폴더가 심링크로 바뀐 때."""
    real = wtread._known

    def known(git, files):
        got = real(git, files)
        if (world.wt / "src").is_symlink() or (world.wt / "doc/r.md").is_symlink():
            return got
        (world.wt / "x.secret").mkdir()
        (world.wt / "x.secret/a.py").write_text("IGNORED\n")
        (world.wt / "src").rename(world.wt / "src2")
        (world.wt / "src").symlink_to("x.secret")
        (world.wt / "doc/r.md").unlink()
        (world.wt / "doc/r.md").symlink_to("../my.secret")
        return got
    monkeypatch.setattr(wtread, "_known", known)
    try:
        data = world.ask("file", file=file, at=0, size=100)[1]
    except farside.Gone:
        return
    assert file == "doc/r.md" and data == b"../my.secret"

@pytest.mark.parametrize("file", ["my.secret", ".git", ".git/config", "outlink", "../far/app/src/a.py", "/etc/hostname", "src", "src/",
                                  "없는 파일", "", "a\0b", "src/../src/a.py"])
def test_refuses_files_git_does_not_show(world, file):
    with pytest.raises((farside.Gone, farside.Refused)):
        world.ask("file", file=file, at=0, size=100)
    base = world.head(world.hub)
    try:
        rows = json.loads(world.ask("diff", base=base, files=[["?", file, ""]], work=100)[1])
    except farside.Refused:
        return
    for path, text, why, data, _bad in rows:
        assert data is None and (("밖의 것" not in text and "outside.txt" in text) if path == "outlink" else not text and why), rows


def test_one_odd_name_costs_only_its_own_row(world):
    """추적 안 된 git 저장소를 `git status` 는 `nested/` 로 낸다. 그 행만 까닭을 내고 나머지는 그대로 온다."""
    _g(world.wt, "init", "-q", "nested")
    (world.wt / "nested/x.txt").write_text("안의 것\n")
    assert "nested/" in livediff.changes(world.tree(), "all").by_path
    html = page("/live/w1%3Ai7")
    assert "return 2" in html and "새로 만든 것" in html and "nested/" in html and "파일의 경로의 꼴이 아니다" in html
    odd = ["nested/", "../x", "/etc/hostname", "a\0b", "", "\ud800"]
    rows = json.loads(world.ask("diff", base=world.head(world.hub), files=[["M", "src/a.py", ""], ["M", "doc/r.md", "../x"],
                                                                          *(["?", f, ""] for f in odd), ["?", "new.txt", ""]], work=99)[1])
    assert [r[0] for r in rows] == ["src/a.py", "doc/r.md", *odd[:-1], "?", "new.txt"]
    assert all(r[2] and not r[1] and r[3] is None for r in rows[1:-1]) and "return 2" in rows[0][1] and "새로 만든 것" in rows[-1][1]


def test_a_link_gives_its_own_text(world):
    head, data = world.ask("file", file="inlink", at=0, size=100)
    assert data == b"my.secret" and head["size"] == len(data)


@pytest.mark.parametrize("path", ["/etc", "/", "../i7", "", 7, None])
def test_refuses_paths_that_are_not_worktrees(world, path):
    for do, a in (("changes", {"view": "wt"}), ("file", {"file": "src/a.py", "at": 0, "size": 9}), ("ledger", {}),
                  ("diff", {"base": "0" * 40, "files": [["M", "src/a.py", ""]]})):
        with pytest.raises((farside.Gone, farside.Refused)):
            world.ask(do, **{**a, "path": path})
    with pytest.raises(farside.Gone):
        world.ask("changes", view="wt", path=str(world.wt / "src"))
    rows = json.loads(world.road("w1", "probe", {"repos": {"app": [["/etc", ""], [str(world.wt), ""]]}}, timeout=1)[1])
    assert rows["/etc"][5] and not rows["/etc"][0] and not rows[str(world.wt)][5]


@pytest.mark.parametrize("do, a", [
    ("changes", {"view": "all"}), ("changes", {"view": "all", "base": "main"}), ("changes", {"view": "x", "base": "0" * 40}),
    ("changes", {"view": "all", "base": "--output=/tmp/x"}), ("diff", {"base": "HEAD", "files": [["M", "src/a.py", ""]]}),
    ("diff", {"base": "0" * 40, "files": []}), ("diff", {"base": "0" * 40, "files": [["M", "src/a.py"]]}),
    ("diff", {"base": "0" * 40, "files": [["M", "src/a.py", None]]}), ("file", {"file": "src/a.py", "at": -1, "size": 1}),
    ("file", {"file": "src/a.py", "at": 0, "size": 1 << 30}), ("file", {"file": "src/a.py", "at": 0, "size": True})])
def test_refuses_odd_values(world, do, a):
    with pytest.raises(farside.Refused):
        world.ask(do, **a)


def test_file_pieces_and_ledger(world):
    head, data = world.ask("file", file="src/a.py", at=4, size=3)
    assert (head["size"], data) == (len("def a():\n    return 2\n"), b"a()")
    sdd = world.wt / ".superpowers/sdd/2026-일/progress.md"
    sdd.parent.mkdir(parents=True)
    sdd.write_text("- [x] 하나\n")
    (sdd.parent / "딴 것.md").write_text("안 보낸다\n")
    link = world.wt / ".superpowers/sdd/링크/progress.md"
    link.parent.mkdir()
    link.symlink_to(world.wt / "my.secret")
    (world.wt / "HANDOFF.md").write_text("인계\n")
    want = {"sdd": [[str(sdd.relative_to(world.wt)), "- [x] 하나\n"]], "handoff": "인계\n", "bad": [str(link.relative_to(world.wt))]}
    assert json.loads(world.ask("ledger")[1]) == want
    assert wtread.ledger(world.tree(), wait=10) == want
    assert wtread.SDD_GLOB == workledger.SDD_GLOB


def _ledgers(world, repos):
    return json.loads(world.road("w1", "ledger", {"repos": repos}, timeout=1)[1])


def test_many_ledgers_in_one_question(world, monkeypatch):
    """여럿을 한 번에 물어도 하나씩 물은 답과 같고, 못 읽은 것은 제 행에만 까닭이 선다. 한 답에 다 못 실으면 나머지는 행이 없다."""
    (world.wt / "HANDOFF.md").write_text("인계\n")
    one = json.loads(world.ask("ledger")[1])
    got = _ledgers(world, {"app": [str(world.wt), str(world.far), "/etc"], "bbb": ["/srv/b"]})
    assert got[str(world.wt)] == one and got[str(world.far)] == {"sdd": [], "handoff": None, "bad": []}
    assert "gone" in got["/etc"] and "bbb" in got["/srv/b"]["why"]
    (world.far / "HANDOFF.md").write_text("인계\n")
    monkeypatch.setattr(wtread, "LEDGER_ALL", 4)
    assert list(_ledgers(world, {"app": [str(world.wt), str(world.far)]})) == [str(world.wt)]


@pytest.mark.parametrize("a", [{}, {"repo": "app"}, {"repos": []}, {"repos": {"app": "x"}}, {"repos": {"app": [1]}}, {"repos": {}, "repo": "app", "path": "/"},
                               {"repos": {"app": ["/x"] * 2001}}])
def test_refuses_odd_ledger_questions(world, a):
    with pytest.raises(farside.Refused):
        world.road("w1", "ledger", a, timeout=1)


def test_ledgers_of_a_pc_come_in_one_question(world, monkeypatch):
    """이슈마다 묻는 목록이 창구의 자리보다 많은 워크트리를 물어도 물음은 하나다. 한 답에 다 안 실리면 나머지를 이어 묻는다."""
    names = [f"i{n}" for n in range(8, 8 + farside.READS + 4)]
    for n in names:
        _g(world.far, "worktree", "add", "-q", "-b", n, str(world.wt.parent / n))
        (world.wt.parent / n / "HANDOFF.md").write_text(n)
    world.report(trees=[{"path": str(world.wt.parent / n), "branch": n, "head": world.head(), "main": False, "ts": 1} for n in ("i7", *names)])
    trees = [world.tree(n) for n in names]

    def read():
        return [wtread.ledger(wt, wait=10)["handoff"] for wt in trees]
    assert world.road.count(read) == (names, ["ledger"])
    assert world.road.count(read) == (names, [])
    wtread._behind.clear()
    monkeypatch.setattr(wtread, "LEDGER_ALL", 25)
    got, asked = world.road.count(read)
    assert got == names and 1 < len(asked) < len(names)
    # 읽은 뒤에 생긴 워크트리는 메모가 낡기를 안 기다린다
    _g(world.far, "worktree", "add", "-q", "-b", "late", str(world.wt.parent / "i99"))
    world.report(trees=[{"path": str(world.wt.parent / "i99"), "branch": "late", "head": world.head(), "main": False, "ts": 1}])
    assert wtread.ledger(world.tree("i99"), wait=10)["handoff"] is None


def test_unknown_and_gone_ledgers_are_told_apart(world, monkeypatch):
    wt = world.tree()
    monkeypatch.setattr(wtread, "LEDGER_SEC", 0)
    world.road.down = "w1 에 안 닿는다"
    with pytest.raises(livediff.Unknown, match="안 닿는다"):
        wtread.ledger(wt, wait=10)
    world.road.down = ""
    _g(world.far, "worktree", "remove", "--force", str(world.wt))
    for _ in range(2):
        with contextlib.suppress(livediff.Unknown):             # 첫 답은 앞서 잰 것이다
            try:
                wtread.ledger(wt)
            except livediff.NoWorktree:
                return
        for row in list(wtread._behind.values()):
            assert row[2] is None or row[2].wait(20)
    pytest.fail("없는 워크트리를 모른다고 했다")


def test_bodies_open_no_database_and_no_screen(world, tmp_path):
    """작업자의 서버가 싣는 것 — 화면과 트래커가 딸려 오지 않는다."""
    code = ("import sqlite3, sys\ndef no(*a, **k): raise SystemExit('DB 를 열었다')\nsqlite3.connect = no\nimport farside, wtread\n"
            f"farside.repo_path = lambda key: {str(world.far)!r}\n"
            f"a = {{'repo': 'app', 'path': {str(world.wt)!r}}}\n"
            f"for do, more in (('changes', dict(view='both', base={world.head(world.hub)!r})), ('file', dict(file='new.txt', at=0, size=9)), ('ledger', {{}}),\n"
            f"                 ('diff', dict(base={world.head(world.hub)!r}, files=[['M', 'src/a.py', '']], work=9))):\n"
            "    farside.VERBS[do].body({**a, **more})\n"
            f"farside.VERBS['probe'].body({{'repos': {{'app': [[a['path'], '']]}}}})\n"
            "print(sorted({'ui', 'tracker', 'livediff', 'gitlog', 'codeview'} & set(sys.modules)))")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # 앞 시험이 남긴 DB 를 `config` 가 읽으면 이 시험의 일이 아니다 — 루트 conftest 가 정한 `WATCHDOG_TRACKER_DB` 가 홈보다 먼저라 둘 다 빈 자리로 돌린다
    env = {**os.environ, "WATCHDOG_HOME": str(tmp_path / "빈 홈"), "WATCHDOG_TRACKER_DB": str(tmp_path / "빈 홈" / "tracker.db")}
    p = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, timeout=60)
    assert (p.returncode, p.stdout.strip()) == (0, "[]"), p.stderr


# ── 끊긴 때 ───────────────────────────────────────────────────────────────

DOWN = "w1 이 닿지 않는다"


def test_away_shows_the_snapshot_and_its_time(world):
    world.snap()
    live = page("/live/w1%3Ai7")
    world.road.down = DOWN
    html, asked = world.road.count(lambda: page("/live/w1%3Ai7"))
    assert asked == ["changes"]                                # 내용은 떠 둔 것에서 읽는다
    assert "에 떠 둔 것" in html and DOWN in html and "return 2" in html and "새로 만든 것" in html
    fp = re.search(r'data-lvfp="([^"]+)"', html)[1]
    assert json.loads(page("/live/w1%3Ai7/v"))["fp"] == fp != re.search(r'data-lvfp="([^"]+)"', live)[1]
    assert "본문 고침" in page("/live/w1%3Ai7/f/doc/r.md") and livediff.handle("/live/w1%3Ai7/raw/img/logo.png", {}).body == PNG + b"B"
    ch = livediff.changes(world.tree(), "wt")
    assert ch.away == DOWN and ch.snap_at and {"doc/r.md", "new.txt", "gone.txt"} <= {*ch.by_path} and "src/a.py" not in ch.by_path
    html = page("/live/w1%3Ai7/f/my.secret", frag="1")         # 떠 둔 것에 없는 파일은 「없다」가 아니다
    assert "지금은 모른다" in html and "이 갈래엔 지금 없다" not in html
    assert re.search(r'data-lvfp="([^"]+)"', html)[1] == json.loads(page("/live/w1%3Ai7/v", p="my.secret"))["fp"]
    world.road.down = ""
    assert json.loads(page("/live/w1%3Ai7/v"))["fp"] == re.search(r'data-lvfp="([^"]+)"', live)[1]      # 돌아오면 이어진다


def test_the_ledger_kept_with_the_snapshot_is_not_a_change(world):
    """떠 두기는 무시하는 원장도 싣는다. 닿을 때의 목록에 없던 것이 끊긴 동안 「추가」로 서지 않는다."""
    _g(world.wt, "config", "core.excludesFile", str(world.wt.parent / "skip"))
    (world.wt.parent / "skip").write_text(".superpowers/\n")
    sdd = world.wt / ".superpowers/sdd/일/progress.md"
    sdd.parent.mkdir(parents=True)
    sdd.write_text("- [x] Task 1\n")
    here = {*livediff.changes(world.tree(), "all").by_path}
    world.snap()
    world.road.down = DOWN
    ch = livediff.changes(world.tree(), "all")
    assert ch.away and {*ch.by_path} == here


def test_away_without_a_snapshot_is_unknown_not_clean(world):
    _g(world.wt, "add", "-A")
    _g(world.wt, "commit", "-qm", "다 커밋했다")
    world.report()
    assert not [r for r in world.snap() if r["path"] == str(world.wt) and r.get("commit")]         # 깨끗한 워크트리는 떠 둔 것이 없다
    assert "미커밋 변경이 없다" in page("/live/w1%3Ai7", view="wt")
    world.road.down = DOWN
    for q in ({}, {"view": "wt"}, {"frag": "1"}):
        html = page("/live/w1%3Ai7", **q)
        assert "지금은 모른다" in html and "떠 둔 것도 없어" in html
        assert "바뀐 파일이 없다" not in html and "미커밋 변경이 없다" not in html and "차이 없음" not in html
        fp, frag = re.search(r'data-lvfp="([^"]+)"', html)[1], re.search(r'data-lvfrag="([^"]+)"', html)[1]
        assert fp == json.loads(page("/live/w1%3Ai7/v", **q))["fp"] == livediff.AWAY_FP and "w1%3Ai7" in frag
    assert livediff.handle("/live/w1%3Ai7/raw/src/a.py", {}).code == 503
    with pytest.raises(livediff.Unknown):
        livediff.changes(world.tree(), "all")
    world.road.down = ""
    assert json.loads(page("/live/w1%3Ai7/v"))["fp"] != livediff.AWAY_FP


def test_cut_between_the_two_questions_keeps_the_list(world):
    """목록은 받았고 내용만 못 받았다: 목록을 접어서 낸다. 지문은 `/v` 와 같아 본문을 되풀이해 안 받는다."""
    real = world.road

    def ask(pc, do, args, *, timeout):
        if do != "changes":
            raise farside.Away(DOWN)
        return real(pc, do, args, timeout=timeout)
    farside.ask = ask                                          # 픽스처의 monkeypatch 가 되돌린다
    html = page("/live/w1%3Ai7", frag="1")
    assert "내용을 못 받았다" in html and DOWN in html and "src/a.py" in html and html.count('data-lvlazy="1"') == 6
    assert re.search(r'data-lvfp="([^"]+)"', html)[1] == json.loads(page("/live/w1%3Ai7/v"))["fp"]


def test_a_worker_that_answers_with_a_fault_is_not_away(world, monkeypatch):
    world.snap()

    def no(*_a, **_k):
        raise farside.Failed("읽다가 졌다")
    monkeypatch.setattr(farside, "ask", no)
    html = page("/live/w1%3Ai7")
    assert "조회 실패" in html and "읽다가 졌다" in html and "에 떠 둔 것" not in html
    monkeypatch.setattr(farside, "ask", lambda *_a, **_k: ({}, b'{"head": 1}'))
    assert "모르는 꼴" in page("/live/w1%3Ai7")


def test_gone_worktree_is_a_404(world):
    _g(world.far, "worktree", "remove", "--force", str(world.wt))
    r = livediff.handle("/live/w1%3Ai7", {})
    assert r.code == 404 and "이 워크트리는 지금 없다" in (r.body if isinstance(r.body, str) else r.body.decode())
    assert livediff.handle("/live/w9%3Ai7", {}).code == livediff.handle("/live/w1%3Ano", {}).code == 404


# ── 목록 ──────────────────────────────────────────────────────────────────

def test_index_lists_far_worktrees_with_one_question(world):
    html, asked = world.road.count(lambda: page("/live"))
    assert asked == ["probe"] and "/live/w1%3Ai7" in html and "w1:app" in html and "<code>feat</code>" in html
    fp = re.search(r'data-lvfp="([^"]+)"', html)[1]
    got, asked = world.road.count(lambda: json.loads(page("/live", fp="1")))
    assert asked == [] and got["fp"] == fp


def test_index_does_not_wait_for_a_slow_pc(world, monkeypatch):
    gate, real = threading.Event(), world.road

    def ask(*a, **k):
        gate.wait(20)
        return real(*a, **k)
    monkeypatch.setattr(farside, "ask", ask)
    monkeypatch.setattr(livediff, "FAR_WAIT_SEC", 0.05)
    trees = livediff._everywhere()[0]
    first = livediff.probe_all_cached(trees.values())
    assert all(p.unknown and "아직 안 쟀다" in p.err for p in first if p.wt.pc) and any(not p.wt.pc and not p.err for p in first)
    html = page("/live")
    assert "모름" in html and "조회 실패" not in html
    done = wtread._behind[("probe", "w1")][2]
    gate.set()
    assert done.wait(20)
    assert {p.wt.slug: p.n_wt > 0 for p in livediff.probe_all_cached(trees.values()) if p.wt.pc} == {"w1:app": False, "w1:i7": True}


def test_one_broken_repo_costs_only_its_own_rows(world):
    """`bbb` 가 그 PC 에 없거나 목록을 못 읽어도 `app` 의 워크트리는 그대로 잰다."""
    rows = json.loads(world.road("w1", "probe", {"repos": {"bbb": [["/srv/b", ""]], "app": [[str(world.wt), world.head(world.hub)]]}}, timeout=1)[1])
    assert "bbb" in rows["/srv/b"][5] and not rows["/srv/b"][0] and rows[str(world.wt)][0] == world.head() and not rows[str(world.wt)][5]


def test_probes_do_not_depend_on_who_asked_first(world):
    trees = wtread.far_trees().trees
    [one], asked = world.road.count(lambda: wtread.far_probes([trees["w1:i7"]], 20))
    assert not one.unknown and asked == ["probe"]
    both, asked = world.road.count(lambda: wtread.far_probes(list(trees.values())))
    assert asked == [] and {p.wt.slug: p.unknown for p in both} == {"w1:i7": False, "w1:app": False}
    # 잰 뒤에 생긴 워크트리는 메모가 낡기를 안 기다린다
    _g(world.far, "worktree", "add", "-q", "-b", "late", str(world.far.parent / "i8"))
    world.report(trees=[{"path": str(p), "branch": b, "head": world.head(p), "main": False, "ts": 1}
                        for p, b in ((world.far, "main"), (world.wt, "feat"), (world.far.parent / "i8", "late"))])
    late = wtread.far_tree("w1:i8")
    wtread.far_probes([late])
    (done := wtread._behind[("probe", "w1")][2]) and done.wait(20)
    [got], asked = world.road.count(lambda: wtread.far_probes([late]))
    assert not got.unknown and got.branch == "late" and asked == []


def test_index_of_an_away_pc_says_unknown_and_the_snapshot_time(world):
    world.snap()
    world.road.down = DOWN
    html = page("/live")
    assert DOWN in html and "에 떠 둔 것이 있다" in html and "모름 2" in html
    assert 'class="pc-n"' not in html and "data-wd-name>i7<" in html and "data-wd-name>w1:" not in html      # 까닭이 PC 를 대니 표지는 없다
    got = {p.wt.slug: p for p in livediff.probe_all_cached(livediff._everywhere()[0].values())}
    assert got["w1:i7"].snap_at and got["w1:i7"].unknown and not got["w1:app"].snap_at and got["w1:app"].unknown


@pytest.mark.parametrize("text", [None, "", "[]", '{"repos": 3}', '{"repos": {"app": {"trees": 3}}}'])
def test_a_missing_or_broken_list_is_unknown_not_empty(world, text):
    path = world.mirror / "w1/trees.json"
    path.unlink()
    if text is not None:
        path.write_text(text)
    far = wtread.far_trees()
    assert not far.trees and "w1" in far.lost
    html = page("/live")
    assert "다른 PC 의 워크트리를 모른다" in html and "없는 것이 아니다" in html
    assert json.loads(page("/live", fp="1"))["fp"] == re.search(r'data-lvfp="([^"]+)"', html)[1]
    assert "지금은 모른다" in page("/live/w1%3Ai7")
    world.report()
    assert "w1:i7" in wtread.far_trees().trees


def test_own_loopback_mirror_is_not_another_pc(world):
    os.rename(world.mirror / "w1", world.mirror / mirror.LOOP)
    assert wtread.far_trees() == wtread.Far({}, {}) and livediff.handle("/live/loopback%3Ai7", {}).code == 404


def test_list_rows_are_checked(world):
    ok = {"path": "/srv/i9", "branch": "b", "head": "0" * 40, "main": False, "ts": 1}
    world.report(trees=[ok, {**ok, "path": "상대/i8"}, {**ok, "path": "/srv/a\nb"}, {**ok, "path": "/srv/a b"}, "글", {**ok, "path": "/x/dup"},
                        {**ok, "path": "/y/dup"}, {**ok, "path": "/srv/remote-view-app"}, {**ok, "path": "/srv/i10", "head": "--all", "ts": "x"}])
    trees = wtread.far_trees().trees
    assert {*trees} == {"w1:i9", "w1:i10"} and (trees["w1:i10"].head, trees["w1:i10"].ts) == ("", 0)
    config.CODE_OPEN_REPOS = ()                                # 관제소가 안 여는 저장소의 것은 안 싣는다
    assert not wtread.far_trees().trees


# ── 다른 PC 가 없으면 그대로다 ────────────────────────────────────────────

def test_without_other_pcs_nothing_more_happens(world, monkeypatch):
    """git 횟수는 이 층이 서기 전(08827f23d)에 같은 자리에서 센 값이다. 연 파일도 그대로이고 거울은 `stat` 한 번이다."""
    (world.mirror / "w1/trees.json").unlink()
    (world.mirror / "w1").rmdir()
    world.mirror.rmdir()
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(world.far),))
    monkeypatch.setitem(config.MERGE_REPOS, "app", {"path": str(world.far), "base": "main", "label": "app"})
    page("/live"), page("/live/i7"), page("/live/i7/f/doc/r.md")                # 처음 한 번만 읽는 것들을 데운다
    seen, opened, stats = [], [], []
    run, real_open, real_stat = subprocess.run, builtins.open, os.stat
    monkeypatch.setattr(subprocess, "run", lambda argv, *a, **k: (seen.append(argv[0]), run(argv, *a, **k))[1])
    monkeypatch.setattr(builtins, "open", lambda p, *a, **k: (opened.append(str(p)), real_open(p, *a, **k))[1])
    monkeypatch.setattr(os, "stat", lambda p, *a, **k: (stats.append(str(p)), real_stat(p, *a, **k))[1])
    got = {}
    for name, path, q in (("목록", "/live", {}), ("스트림", "/live/i7", {}), ("지문", "/live/i7/v", {}), ("파일", "/live/i7/f/doc/r.md", {}),
                          ("절", "/live/i7/f/src/a.py", {"sec": "1"}), ("raw", "/live/i7/raw/new.txt", {})):
        livediff._probe_cache.update(at=0.0, key=None, rows=None)
        livediff._changes_cache.clear()
        seen.clear(), opened.clear(), stats.clear()
        page(path, **q)
        assert not [p for p in opened if not p.startswith(str(world.wt))], (name, opened)
        got[name] = (len(seen), sum(p.startswith(str(world.mirror)) for p in stats))
    assert got == COUNTS and world.road.asked == [] and not wtread._behind


COUNTS = {"목록": (9, 1), "스트림": (12, 0), "지문": (6, 0), "파일": (7, 0), "절": (7, 0), "raw": (6, 0)}


# ── 소켓까지 ──────────────────────────────────────────────────────────────

def test_through_the_real_socket(world, short_dir, monkeypatch):
    monkeypatch.undo()                                         # `farside.ask` 를 진짜로 되돌리고 나머지는 다시 세운다
    monkeypatch.setenv("WATCHDOG_HOME", str(short_dir))
    monkeypatch.setenv(mirror.ROOT_ENV, str(world.mirror))
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(world.hub),))
    monkeypatch.setitem(config.MERGE_REPOS, "app", {"path": str(world.hub), "base": "main", "label": "app"})
    monkeypatch.setattr(farside, "repo_path", world._repo_path)
    assert "지금은 모른다" in page("/live/w1%3Ai7")
    ear = farside.place()
    os.makedirs(short_dir / "run/far")
    os.symlink(farside.worker_sock(), farside.hub_sock("w1"))
    tie, mine = os.pipe()
    t = threading.Thread(target=farside.serve, args=(ear, tie, os.pidfd_open(os.getpid())), daemon=True)
    t.start()
    try:
        html = page("/live/w1%3Ai7")
        assert "return 2" in html and "새로 만든 것" in html
        assert livediff.handle("/live/w1%3Ai7/raw/img/logo.png", {}).body == PNG + b"B"
        with pytest.raises(farside.Gone):
            farside.ask("w1", "file", {"repo": "app", "path": str(world.wt), "file": "my.secret", "at": 0, "size": 9}, timeout=10)
    finally:
        os.close(mine)
        t.join(10)
        os.close(tie)
    assert not t.is_alive()


def test_a_pc_that_never_linked_says_so(world, monkeypatch, tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    for name in ("w1", "w9", "loopback"):
        (run / f"link-{name}.json").write_text("{}")
    monkeypatch.setattr("pclink.run_path", lambda *parts: str(run.joinpath(*parts)))
    lost = wtread.far_trees().lost
    assert list(lost) == ["w9"] and "아직 이은 적이 없어" in lost["w9"] and lost["w9"] in page("/live")
    monkeypatch.setattr("mirror.pcs", lambda: [])
    assert wtread.far_trees() == wtread.Far({}, {})
