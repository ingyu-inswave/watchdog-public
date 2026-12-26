"""다른 PC 의 워크트리에서 떠 둔 줄의 검색(이슈 #20676 판 5) — 떠 둔 커밋(`refs/wip/<PC>/*`)의 새 줄이 모이나, 목록에서 빠지면 사라지나,
본체와 못 담을 것이 안 드나, 한 PC 를 못 읽은 것이 다른 자리를 건드리지 않나, 다른 PC 가 없으면 하는 일이 그대로인가.

관제소의 저장소는 `changes_fixture` 가, 작업자의 것은 거기서 복제해 짓는다. 떠 두기는 진짜 `wipsnap` 이다."""
import json
import os
import subprocess

import pytest

import branchsearch
import changesrc
import codeview
import config
import livediff
import mirror
import searchpreview
import wipsnap
import wtread
from changes_fixture import KEEP, _runner, _write, add_worktrees, make_edge

KEEP_BODY = "class Keep {\n  int shared = 1;\n  int farCommitted = 4;\n}\n"


class Lab:
    """작업자 `w1` 의 복제본에 본체, 워크트리 `i7`(브랜치 `feat`)과 `det`(브랜치 없음)이 있고 셋 다 커밋 안 한 줄이 있다."""

    def __init__(self, tmp, monkeypatch):
        self.edge = make_edge(tmp, monkeypatch)
        self.hub, self.far, self.mirror = self.edge.path, str(tmp / "far" / "edge"), tmp / "mirror"
        self.run = _runner(self.far)
        self.edge.run("clone", "-q", self.hub, self.far)
        self.i7, self.det = (os.path.join(self.far, ".worktrees", n) for n in ("i7", "det"))
        self.run("worktree", "add", "-q", "-b", "feat", self.i7, "develop")
        self.run("worktree", "add", "-q", "--detach", self.det, "develop")
        _write(self.i7, KEEP, KEEP_BODY)
        self.run("commit", "-q", "-am", "feat 커밋", cwd=self.i7)
        _write(self.i7, KEEP, KEEP_BODY.replace("}\n", "  int farOnly = 3;\n}\n"))
        _write(self.i7, "New.java", "class FarNew {}\n")
        _write(self.det, "Det.java", "class FarDet {}\n")
        _write(self.far, "Main.java", "class FarMain {}\n")
        monkeypatch.setenv(mirror.ROOT_ENV, str(self.mirror))

    def git(self, *args, cwd=None):
        return self.run(*args, cwd=cwd or self.i7)

    def row(self, path, branch="", main=False):
        return {"path": path, "branch": branch, "head": self.git("rev-parse", "HEAD", cwd=path), "main": main, "ts": 1}

    def report(self, trees=None, pc="w1"):
        d = self.mirror / pc
        d.mkdir(parents=True, exist_ok=True)
        rows = trees if trees is not None else [self.row(self.far, "develop", True), self.row(self.i7, "feat"), self.row(self.det)]
        (d / "trees.json").write_text(json.dumps({"at": 1, "repos": {"edge": {"tips": "x", "trees": rows}}}))

    def snap(self, pc="w1"):
        """떠 두고 관제소가 받는다. 목록도 올린다."""
        wipsnap.snapshot_repo(self.far, pc, base="develop")
        self.edge.run("fetch", "-q", "--prune", self.far, f"+refs/heads/*:refs/pc/{pc}/heads/*", f"+refs/wip/{pc}/*:refs/wip/{pc}/*")
        self.report(pc=pc)

    def sync(self, now=1000.0, **kw):
        _fresh()
        got = changesrc.sync(now=lambda: now, **kw)
        return got, branchsearch.load_manifest()


def _fresh():
    for memo in (wtread._lists, codeview._FAR_TIPS, codeview._BRANCH_MAP_CACHE):
        memo.clear()


@pytest.fixture
def lab(tmp_path, monkeypatch):
    _fresh()
    yield Lab(tmp_path, monkeypatch)
    _fresh()


def _far(man):
    return {s["dir"]: s for s in man.slots if s.get("pc")}


def _paths(slot):
    return {f["path"] for f in slot["files"]}


def _find(q):
    return branchsearch.find(q, limit=20)[1]


# ── 모으기 ────────────────────────────────────────────────────────────────

def test_a_new_line_of_a_snapshot_is_found(lab):
    lab.snap()
    _, man = lab.sync()
    line, = _find("farOnly")
    spot, = line.places
    assert (line.path, line.text.strip(), spot["line"], spot["label"], spot["kind"]) == (KEEP, "int farOnly = 3;", 4, "w1:i7", "worktree")
    assert spot["href"] == f"/code/edge/refs%2Fpc%2Fw1%2Fheads%2Ffeat/blob/{KEEP}?q=farOnly#L4"
    assert [x.path for x in _find("FarNew")] == ["New.java"]
    slot = _far(man)["w1:i7"]
    ref = lab.edge.run("rev-parse", "refs/wip/w1/i7")
    at = int(lab.edge.run("log", "-1", "--format=%ct", ref))
    assert (slot["snap"], slot["sha"], slot["when"], spot["when"]) == (ref, lab.git("rev-parse", "HEAD"), at, at)
    assert _find("farCommitted") == []                     # HEAD 의 줄은 브랜치 슬롯의 몫이다


def test_the_branch_name_follows_the_hub(lab):
    """관제소의 같은 이름이 그 PC 의 것이 되면 링크가 짧은 이름으로 바뀐다. 슬롯은 다시 안 짓는다."""
    lab.snap()
    _, man = lab.sync()
    before = _far(man)["w1:i7"]
    lab.edge.run("update-ref", "refs/heads/feat", "refs/pc/w1/heads/feat")
    _, man = lab.sync()
    after = _far(man)["w1:i7"]
    assert (before["ref"], after["ref"]) == ("refs/pc/w1/heads/feat", "refs/heads/feat") and before["slot"] == after["slot"]
    assert _find("farOnly")[0].places[0]["href"].startswith("/code/edge/feat/blob/")


def test_without_a_branch_the_link_is_the_worktree_screen(lab):
    lab.snap()
    lab.sync()
    assert _find("FarDet")[0].places[0]["href"] == "/live/w1%3Adet/f/Det.java"


def test_a_main_checkout_is_not_included(lab):
    lab.snap()
    assert lab.edge.run("for-each-ref", "refs/wip/w1/_main")              # 떠 둔 것은 있다
    _, man = lab.sync()
    assert set(_far(man)) == {"w1:i7", "w1:det"} and _find("FarMain") == []


def test_it_goes_when_the_worktree_leaves_the_list(lab):
    lab.snap()
    lab.sync()
    lab.report([lab.row(lab.far, "develop", True), lab.row(lab.det)])     # 떠 둔 ref 는 14일 남는다
    _, man = lab.sync()
    assert _find("farOnly") == [] and set(_far(man)) == {"w1:det"} and _find("FarDet")


def test_a_clean_worktree_has_nothing(lab):
    lab.snap()
    lab.sync()
    lab.git("checkout", "-q", "--", ".")
    os.remove(os.path.join(lab.i7, "New.java"))
    lab.snap()
    _, man = lab.sync()
    assert "w1:i7" not in _far(man) and man.pending == ()


def test_what_a_local_worktree_leaves_out_is_left_out(lab, tmp_path):
    """무시된 파일, 빌드 산출물, 그림, 이진, 큰 파일, 밖을 가리키는 링크. 떠 둔 커밋에는 다 들어 있다."""
    (tmp_path / "outside").write_text("밖\n")
    with open(os.path.join(lab.hub, ".git/info/exclude"), "a") as f:
        f.write("HANDOFF.md\n*.local\n")
    with open(os.path.join(lab.far, ".git/info/exclude"), "a") as f:
        f.write("HANDOFF.md\n*.local\n")
    for rel, body in {"HANDOFF.md": "인계\n", "a[1].local": "x\n", "out/x.txt": "x\n", "m/bin/y.txt": "x\n", "bin/tool": "echo\n", "i.png": "x\n",
                      "n.dat": b"\0\1", "big.txt": b"x\n" * (1 << 19) + b"x", "docs/새 [1].md": "한글\n"}.items():
        _write(lab.i7, rel, body)
    os.symlink(tmp_path / "outside", os.path.join(lab.i7, "CLAUDE.md"))
    os.symlink("../../up", os.path.join(lab.i7, "docs/up"))
    os.symlink("../New.java", os.path.join(lab.i7, "docs/in"))
    lab.snap()
    held = lab.edge.run("-c", "core.quotePath=false", "ls-tree", "-r", "--name-only", "refs/wip/w1/i7").split("\n")
    assert {"HANDOFF.md", "out/x.txt", "i.png", "CLAUDE.md", "big.txt"} <= set(held)
    _, man = lab.sync()
    assert _paths(_far(man)["w1:i7"]) == {KEEP, "New.java", "bin/tool", "docs/새 [1].md", "docs/in"}


def test_only_a_link_outside_is_nothing(lab, tmp_path):
    os.remove(os.path.join(lab.det, "Det.java"))
    os.symlink(tmp_path, os.path.join(lab.det, "CLAUDE.md"))
    lab.snap()
    _, man = lab.sync()
    assert "w1:det" not in _far(man)


def test_too_many_files_is_said(lab, monkeypatch):
    lab.snap()
    monkeypatch.setattr(codeview, "CHANGED_MAX_FILES", 1)
    _, man = lab.sync()
    over, = [o for o in man.over if o.get("pc")]
    assert (over["label"], over["dir"], over["reason"], over["changed"]) == ("w1:i7", "w1:i7", "cap", 2)


ALONE_GIT = 31            # 이 장면의 한 회차가 띄우는 프로세스 — 이 기능을 넣기 전에 잰 값


# ── 회차 ──────────────────────────────────────────────────────────────────

def _calls(monkeypatch):
    got, real = [], changesrc.git
    monkeypatch.setattr(changesrc, "git", lambda path, *a, **kw: got.append((path, *a)) or real(path, *a, **kw))
    return got


def test_an_unmoved_snapshot_is_not_measured_again(lab, monkeypatch):
    lab.snap()
    lab.sync()
    calls = _calls(monkeypatch)
    lab.sync()
    assert [c[1] for c in calls] == ["rev-parse", "for-each-ref", "worktree"]


def test_a_new_snapshot_replaces_the_old_slot(lab):
    lab.snap()
    _, man = lab.sync()
    old = _far(man)["w1:i7"]["slot"]
    _write(lab.i7, "New.java", "class FarSecond {}\n")
    lab.snap()
    _, man = lab.sync()
    assert _far(man)["w1:i7"]["slot"] != old and [r["slot"] for r in man.retired] == [old]
    assert _find("FarSecond") and _find("FarNew") == []


def test_the_budget_carries_over_to_the_next_round(lab):
    lab.snap()
    got, man = lab.sync(over=lambda: True)
    assert got["more"] and {"kind": "worktree", "label": "w1:i7"} in man.pending
    for _ in range(8):
        got, man = lab.sync(over=lambda: True)
    assert not got["more"] and man.pending == () and set(_far(man)) == {"w1:i7", "w1:det"}


def _second_pc(lab):
    """같은 경로의 워크트리를 가진 둘째 PC."""
    lab.snap()
    _write(lab.i7, "New.java", "class SecondPc {}\n")
    lab.snap("w2")


def test_one_unreadable_list_touches_only_its_pc(lab):
    _second_pc(lab)
    (lab.mirror / "w1/trees.json").write_text("{")
    _, man = lab.sync()
    assert man.pending == ({"kind": "worktree", "label": "w1"},) and set(_far(man)) == {"w2:i7", "w2:det"}
    lab.report()
    _, man = lab.sync()
    kept = _far(man)
    assert man.pending == () and set(kept) == {"w1:i7", "w1:det", "w2:i7", "w2:det"}
    (lab.mirror / "w1/trees.json").write_text("{")
    _, man = lab.sync()
    assert _far(man) == kept and man.pending == () and _find("FarNew") and _find("SecondPc")      # 마지막 것이 남는다


def test_unreadable_snapshots_touch_only_their_pc(lab, monkeypatch):
    _second_pc(lab)
    real = wipsnap._refs

    def refs(repo, pc):
        if pc == "w1":
            raise wipsnap.WipError("막혔다")
        return real(repo, pc)
    monkeypatch.setattr(wipsnap, "_refs", refs)
    _, man = lab.sync()
    assert man.pending == ({"kind": "worktree", "label": "w1"},) and set(_far(man)) == {"w2:i7", "w2:det"}
    monkeypatch.setattr(wipsnap, "_refs", real)
    lab.sync()
    monkeypatch.setattr(wipsnap, "_refs", refs)
    lab.report([lab.row(lab.i7, "feat")])                  # 목록은 읽혔다 — 빠진 것은 남기지 않는다
    _, man = lab.sync()
    assert set(_far(man)) == {"w1:i7", "w2:i7", "w2:det"}


def test_one_broken_snapshot_is_pending_alone(lab, monkeypatch):
    lab.snap()
    bad, real = lab.edge.run("rev-parse", "refs/wip/w1/i7"), changesrc.git

    def git(path, *a, **kw):
        if bad in a:
            raise changesrc.GitFailure("막혔다")
        return real(path, *a, **kw)
    monkeypatch.setattr(changesrc, "git", git)
    _, man = lab.sync()
    assert man.pending == ({"kind": "worktree", "label": "w1:i7"},) and set(_far(man)) == {"w1:det"}


def _link_hub(lab):
    """관제소의 본체에서는 `.claude` 가 심링크다 — git 이 그 아래의 경로를 무시 규칙에 안 물어 준다."""
    os.makedirs(os.path.join(lab.hub, "..", "shared"))
    os.symlink("../shared", os.path.join(lab.hub, ".claude"))


def _left(man):
    return [(o["label"], o["pc"], o["changed"], o["reason"]) for o in man.over if o.get("pc")]


@pytest.mark.parametrize("before", [False, True])
def test_a_file_under_a_linked_folder_costs_only_itself(lab, before):
    """앞서 모은 것이 있든 없든 같은 회차에 새 줄이 모이고 지운 줄이 빠지며, 못 담은 것을 말한다."""
    if before:
        lab.snap()
        lab.sync()
    _link_hub(lab)
    _write(lab.i7, KEEP, KEEP_BODY.replace("}\n", "  int farLater = 5;\n}\n"))
    _write(lab.i7, ".claude/settings.local.json", "farHidden\n")
    _write(lab.i7, ".claude/deep/x.md", "farHidden\n")
    lab.snap()
    for _ in range(2):                                     # 다음 회차가 지난 자리를 물려받아도 말한다
        _, man = lab.sync()
        assert _find("farLater") and not _find("farOnly") and not _find("farHidden")
        assert _paths(_far(man)["w1:i7"]) == {KEEP, "New.java"} and man.pending == () and _left(man) == [("w1:i7", "w1", 2, "link")]
    lab.report([])
    os.remove(lab.mirror / "w1/trees.json")                # 목록을 못 읽어 지난 자리를 쓰는 때도
    _, man = lab.sync()
    assert _left(man) == [("w1:i7", "w1", 2, "link")]


def test_only_files_under_a_linked_folder_is_said_too(lab):
    _link_hub(lab)
    lab.git("checkout", "-q", "--", ".", cwd=lab.det)
    os.remove(os.path.join(lab.det, "Det.java"))
    _write(lab.det, ".claude/a.json", "x\n")
    lab.snap()
    _, man = lab.sync()
    assert "w1:det" not in _far(man) and man.pending == () and _left(man) == [("w1:det", "w1", 1, "link")]


def test_a_name_that_looks_like_git_magic_is_asked_as_a_name(lab):
    for name in (":(x", ":!New.java"):
        _write(lab.i7, name, "class Odd {}\n")
    lab.snap()
    _, man = lab.sync()
    assert _paths(_far(man)["w1:i7"]) == {KEEP, "New.java", ":(x", ":!New.java"}


def test_a_snapshot_that_cannot_be_read_keeps_the_old_lines_and_says_so(lab, monkeypatch):
    lab.snap()
    lab.sync()
    _write(lab.i7, "New.java", "class FarNewer {}\n")
    lab.snap()
    bad, real = lab.edge.run("rev-parse", "refs/wip/w1/i7"), changesrc.git

    def git(path, *a, **kw):
        if bad in a:
            raise changesrc.GitFailure("막혔다")
        return real(path, *a, **kw)
    monkeypatch.setattr(changesrc, "git", git)
    _, man = lab.sync()
    assert _find("FarNew") and man.pending == ({"kind": "worktree", "label": "w1:i7"},) and set(_far(man)) == {"w1:i7", "w1:det"}


def test_a_pc_that_left_takes_its_slots(lab):
    lab.snap()
    lab.sync()
    os.remove(lab.mirror / "w1/trees.json")
    os.rmdir(lab.mirror / "w1")
    _, man = lab.sync()
    assert _far(man) == {} and man.pending == ()


def test_alone_the_round_is_as_before(lab, monkeypatch):
    """다른 PC 가 없으면 부르는 git 과 목록이 이 기능 전과 같다. 떠 둔 ref 가 남아 있어도 안 본다."""
    lab.snap()
    os.remove(lab.mirror / "w1/trees.json")
    os.rmdir(lab.mirror / "w1")
    add_worktrees(lab.edge)
    ran, real = [], subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda argv, *a, **kw: ran.append(argv) or real(argv, *a, **kw))
    _, man = lab.sync()
    assert len(ran) == ALONE_GIT and not [a for a in ran if any("refs/wip" in str(x) or "refs/pc" in str(x) for x in a)]
    assert [(s["kind"], s["label"]) for s in man.slots] == [
        ("branch", "for-big"), ("branch", "for-site"), ("branch", "origin/remote-only"), ("branch", "wt-a"),
        ("worktree", "wt-a"), ("worktree", "wt-det")]
    assert not [s for s in (*man.slots, *man.over, *man.pending) if {"pc", "snap"} & s.keys()]


# ── 미리보기 ──────────────────────────────────────────────────────────────

def _preview(path, line=1, q="", wdir="w1:i7"):
    return searchpreview.render({"dir": [wdir], "path": [path], "line": [str(line)], "q": [q]})


@pytest.fixture
def shut(lab, monkeypatch):
    """모은 뒤, 미리보기가 그 PC 의 폴더나 창구를 찾으면 진다."""
    os.symlink("New.java", os.path.join(lab.i7, "ln"))
    lab.snap()
    lab.sync()

    def no(*a, **k):
        raise AssertionError("창구에 물었다")
    monkeypatch.setattr(livediff, "resolve", no)
    monkeypatch.setattr(livediff, "work_file", no)
    return lab


def test_preview_reads_the_snapshot(shut):
    html = _preview(KEEP, 4, "farOnly")
    assert "sw-hit" in html and "farOnly" in html
    assert "class FarNew {}" in _preview("New.java") and "FarNew" not in _preview("ln") and "New.java" in _preview("ln")


def test_preview_opens_only_what_the_list_holds(shut):
    assert _preview("docs/한글 문서.md") == "" and _preview("New.java", wdir="w2:i7") == "" and _preview("../New.java") == ""


def test_preview_keeps_the_size_limit(shut, monkeypatch):
    monkeypatch.setattr(searchpreview, "MAX_BYTES", 8)
    html = _preview("New.java")
    assert "큰 파일" in html and "FarNew" not in html


def test_preview_of_a_vanished_snapshot_says_so(shut, monkeypatch):
    man = branchsearch.load_manifest()
    _far(man)["w1:i7"]["snap"] = "0" * 39 + "1"
    assert 'class="meta"' in _preview("New.java")


