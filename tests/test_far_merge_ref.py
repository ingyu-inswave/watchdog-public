"""이슈 #20676 판 5 — 머지 워커가 요청의 브랜치를 무슨 이름으로 읽나. 이 PC 의 행은 git 에 대는 글자가 그대로여야 한다."""
import ast
import re
import subprocess

import pytest

import helpers
import merge_worker
import tracker
from test_merge_worker_ff_gate import _advance_base, _row, _sh, conn, gate, repo  # noqa: F401 — 픽스처


@pytest.fixture(autouse=True)
def _seat(monkeypatch):
    """요청은 이 머신에서 차례를 받았다 — 줄에 서는 몫은 `test_merge_worker_line.py` 가 잰다."""
    helpers.take_seat(monkeypatch)


@pytest.fixture
def said(repo, monkeypatch):  # noqa: F811
    """그 뒤에 돈 git 의 인자들. 저장소의 자리는 R, sha 는 나온 차례로 #1, #2 …"""
    out, real, seen = [], subprocess.Popen, {}

    def tidy(x):
        x = str(x).replace(str(repo), "R")
        return re.sub(r"\b[0-9a-f]{40}\b", lambda m: seen.setdefault(m[0], f"#{len(seen) + 1}"), x)

    def spy(argv, *a, **k):
        if isinstance(argv, (list, tuple)) and argv and argv[0] == "git" and str(repo) in " ".join(map(str, argv)):
            out.append(" ".join(tidy(x) for x in argv[3:]))
        return real(argv, *a, **k)
    monkeypatch.setattr(subprocess, "Popen", spy)
    return out


# 판 5 앞의 워커(ec6867cc5)가 돌던 그대로다. 게이트 없는 3-way 만 산 폴더 밖에서 만들어 올리는 꼴로 바뀌었다(이슈 #20748)
GATED = """\
rev-parse --is-inside-work-tree
symbolic-ref --short HEAD
rev-parse --verify --quiet feature^{commit}
status --porcelain -z -uall
diff --name-only -z develop...feature
diff --cached --name-only -z
merge-base --is-ancestor develop feature
worktree remove -f -f R/.worktrees/_gate-feature
worktree prune
rev-parse --verify --quiet refs/heads/develop^{commit}
rev-parse --verify --quiet refs/heads/feature^{commit}
worktree add --detach R/.worktrees/_gate-feature #1
merge --no-ff #2 -m [#1] 머지: feature — 관제소 머지 큐(초록: 초록)
rev-parse HEAD^{tree}
rev-parse HEAD
rev-parse refs/heads/feature
worktree remove -f -f R/.worktrees/_gate-feature
worktree prune
diff --cached --name-only -z
rev-parse --verify --quiet refs/heads/feature^{commit}
log --no-color --format=%H%aI%s develop..#2
rev-parse --verify --quiet refs/heads/develop^{commit}
merge --ff-only #3
rev-parse --short HEAD
config --get remote.origin.url
rev-parse S^{tree}
rev-parse #3^{tree}
worktree list --porcelain"""
PLAIN = """\
rev-parse --is-inside-work-tree
symbolic-ref --short HEAD
rev-parse --verify --quiet f2^{commit}
status --porcelain -z -uall
diff --name-only -z develop...f2
diff --cached --name-only -z
merge-base --is-ancestor develop f2
diff --cached --name-only -z
log --no-color --format=%H%aI%s develop..f2
rev-parse HEAD^{commit} f2^{commit}
merge-base --is-ancestor #4 #3
merge-tree --write-tree --name-only --messages #3 #4
hook run --ignore-missing prepare-commit-msg -- MSG merge
hook run --ignore-missing commit-msg -- MSG
config --type=bool commit.gpgSign
commit-tree #5 -p #3 -p #4 -F MSG
merge --ff-only #6
rev-parse --short HEAD
config --get remote.origin.url
rev-parse develop^{tree}
rev-parse f2^{tree}
worktree list --porcelain"""
MEASURE = """\
rev-parse -q --verify MERGE_HEAD
merge-base --is-ancestor f2 develop
rev-list --ancestry-path --reverse f2..develop
rev-parse --short #6"""


def test_a_row_of_this_pc_asks_git_the_same_words(conn, repo, gate, said):  # noqa: F811
    _advance_base(repo)
    iid, rid = _row(conn)
    said.clear()
    assert merge_worker.process(rid)[0] and _plain(said) == GATED
    _sh(repo, "checkout", "-q", "-b", "f2")
    _sh(repo, "commit", "-q", "--allow-empty", "-m", "x")
    _sh(repo, "checkout", "-q", "develop")
    rid = tracker.merge_req_create(conn, iid, "f2", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    said.clear()
    assert merge_worker.process(rid)[0] and _plain(said) == PLAIN
    said.clear()
    assert merge_worker._measure_git(str(repo), "develop", "f2")[0] == "merged" and _plain(said) == MEASURE


def _plain(said):
    """`\\x1f` 같은 칸막이와 짧은 sha, 문구 파일의 자리를 지운 글."""
    text = re.sub(r"\S+/MERGE_MSG", "MSG", "\n".join(said))
    return re.sub(r"\b[0-9a-f]{7}\^", "S^", re.sub("[\0-\x09\x0b-\x1f]", "", text))


@pytest.mark.parametrize("pc, full, want", [
    ("", False, "a/b"), ("", True, "refs/heads/a/b"), (None, False, "a/b"),
    ("w1", False, "refs/pc/w1/heads/a/b"), ("w1", True, "refs/pc/w1/heads/a/b")])
def test_which_ref_a_row_means(pc, full, want):
    assert merge_worker._ref({"branch": "a/b", "pc": pc}, full) == want
    assert pc or merge_worker._ref({"branch": "a/b"}, full) == want


def test_only_one_place_picks_the_name():
    """`merge_predict.ref` 를 곧장 부르면 워커가 관제소 밖에서 돌 때 관제소의 행을 제 것으로 읽는다."""
    with open(merge_worker.__file__, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    calls = {fn.name for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef) for n in ast.walk(fn)
             if isinstance(n, ast.Call) and ast.unparse(n.func) == "merge_predict.ref"}
    assert calls == {"_ref"}


# ── 그물 ──

def _raw(src):
    """git 에 브랜치의 맨 이름이 가는 줄들. git 을 부르는 것은 이름이 `_git` 으로 시작하는 함수와, 그리로 넘길 칸 `ref`·`target` 이 있는 함수다."""
    tree, bad = ast.parse(src), []
    takes = {f.name: [a.arg for a in f.args.args].index(cell) for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)
             for cell in ("ref", "target") if cell in [a.arg for a in f.args.args]}

    def named(x):
        """브랜치의 이름이 그대로 든 식인가 — `_ref(...)`·`merge_predict.ref(...)` 안은 지난다. `gated["branch"]` 는 잰 sha 다."""
        if isinstance(x, ast.Call) and getattr(x.func, "id", getattr(x.func, "attr", "")) in ("_ref", "ref"):
            return False
        if isinstance(x, ast.Name) and x.id == "branch":
            return True
        if isinstance(x, ast.Subscript) and getattr(x.slice, "value", "") == "branch":
            return getattr(x.value, "id", "") != "gated"
        if isinstance(x, ast.Call) and getattr(x.func, "attr", "") == "get" and x.args and getattr(x.args[0], "value", "") == "branch":
            return True
        return any(named(c) for c in ast.iter_child_nodes(x))

    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):                # 온 이름을 손으로 짓는 자리는 기준 브랜치뿐이다
            for a, b in zip(n.values, n.values[1:]):
                if str(getattr(a, "value", "")).endswith("refs/heads/") and getattr(getattr(b, "value", None), "id", "") != "base":
                    bad.append(n.lineno)
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in ("ref", "target") and named(n.value):
            bad.append(n.lineno)
        if not isinstance(n, ast.Call):
            continue
        name = getattr(n.func, "id", "")
        if name.startswith("_git"):
            args = [a for i, a in enumerate(n.args) if not (i and getattr(n.args[i - 1], "value", "") == "-m")]
        elif name in takes:
            args = [*n.args[takes[name]:takes[name] + 1], *(k.value for k in n.keywords if k.arg in ("ref", "target"))]
        else:
            continue
        bad += [n.lineno for a in args if named(a)]
    return bad


def test_no_git_argument_is_built_from_the_bare_name():
    with open(merge_worker.__file__, encoding="utf-8") as f:
        assert _raw(f.read()) == []


@pytest.mark.parametrize("line", [
    '_git(p, "rev-parse", row["branch"])', '_git(p, "log", f"{base}..{branch}")', 'x = f"refs/heads/{row[\'branch\']}"',
    '_git(p, "rev-parse", r.get("branch") + "^{tree}")', "look(p, row['branch'])", "look(p, target=branch)", '_git(p, "log", *[f"x..{m[\'branch\']}"])',
    "target = row['branch']", '_git_merge_retrying_index_lock(p, "--no-ff", row["branch"], "-m", msg)'])
def test_the_net_catches(line):
    assert _raw("def look(path, target): pass\n" + line) == [2]


def test_the_net_lets_through():
    assert _raw("def look(path, target): pass\n_git(p, 'x', _ref(row), gated['branch'], '-m', f'{branch}')\nlook(row['branch'], _ref(row))") == []
