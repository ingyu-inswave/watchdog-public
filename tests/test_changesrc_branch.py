"""브랜치 변경분 모으기(이슈 #1722 Task 1, spec D1 슬롯 꼴·D2·D3) — ref 고르기, 바뀐 줄만 남긴 슬롯.

대역 저장소는 `changes_fixture.make_edge` 가 tmp 안에 짓는다(라이브 EdgeSquare 무관).
"""
import os
import subprocess

import changesrc
import codeview
import gitlog
from changes_fixture import KEEP, QUOTED, VO, add_type_change_branch, make_edge


def _groups(e):
    return {g.label: g for g in changesrc.list_refs(e.path, e.develop, "develop")}


def test_refs_fold_same_commit_and_drop_develop_twins(tmp_path, monkeypatch):
    e = make_edge(tmp_path, monkeypatch)
    gs = _groups(e)
    assert set(gs) == {"for-site", "origin/remote-only", "origin/main", "for-big"}   # origin/develop·master·HEAD 없음
    assert gs["for-site"].ref == "refs/heads/for-site" and gs["for-site"].aliases == ("origin/for-site",)
    assert gs["origin/remote-only"].ref == "refs/remotes/origin/remote-only"
    assert gs["for-site"].sha == e.run("rev-parse", "for-site")
    assert gs["for-site"].when == int(e.run("log", "-1", "--format=%ct", "for-site"))
    assert list(gs) == sorted(gs)


def test_plan_counts_like_changed_files_and_marks_over(tmp_path, monkeypatch):
    e = make_edge(tmp_path, monkeypatch)
    gs = _groups(e)
    p = changesrc.plan_branch(e.path, e.develop, gs["for-site"])
    assert len(p.entries) == len(gitlog.changed_files(e.path, e.develop, "for-site"))
    assert ("A", VO) in p.entries and ("M", KEEP) in p.entries
    assert p.base == e.develop and len(p.sig) == 40
    monkeypatch.setattr(codeview, "CHANGED_MAX_FILES", 3)
    over = changesrc.plan_branch(e.path, e.develop, gs["for-big"])
    assert over == {"kind": "branch", "label": "for-big", "ref": "refs/heads/for-big", "sha": gs["for-big"].sha,
                    "aliases": [], "changed": 4, "reason": "cap"}
    nb = changesrc.plan_branch(e.path, e.develop, gs["origin/main"])
    assert nb["reason"] == "no-base" and nb["changed"] is None and nb["label"] == "origin/main"


def test_plan_signature_follows_develop_blobs_of_its_paths(tmp_path, monkeypatch):
    """develop 이 앞으로 가도 그 경로들이 그대로면 서명이 같다, 그 경로의 develop 파일이 바뀌면 서명이 바뀐다(D3)."""
    e = make_edge(tmp_path, monkeypatch)
    g = _groups(e)["for-site"]
    sig0 = changesrc.plan_branch(e.path, e.develop, g).sig
    with open(os.path.join(e.path, "other.txt"), "w") as f:
        f.write("x\n")
    e.run("add", "other.txt"); e.run("commit", "-q", "-m", "develop 다른 경로")
    d1 = e.run("rev-parse", "develop")
    assert changesrc.plan_branch(e.path, d1, g).sig == sig0
    with open(os.path.join(e.path, KEEP), "a") as f:
        f.write("// develop 이 바꿈\n")
    e.run("add", KEEP); e.run("commit", "-q", "-m", "develop Keep")
    d2 = e.run("rev-parse", "develop")
    assert changesrc.plan_branch(e.path, d2, g).sig != sig0


def test_branch_without_changed_files_has_no_plan(tmp_path, monkeypatch):
    e = make_edge(tmp_path, monkeypatch)
    e.run("checkout", "-q", "-b", "only-delete", "develop")
    e.run("rm", "-q", "bin/esq-test"); e.run("commit", "-q", "-m", "지우기만")
    e.run("checkout", "-q", "develop")
    assert changesrc.plan_branch(e.path, e.develop, _groups(e)["only-delete"]) is None


def test_kept_lines_keep_line_numbers_and_drop_develop_lines():
    body = b"class Keep {\n  int shared = 1;\n  int siteOnly = 2;\n    int shared = 1;   \n}\n"
    out, n = changesrc.kept(body, [(3, 2)], frozenset({b"class Keep {", b"int shared = 1;", b"}"}))
    assert out == b"\n\n  int siteOnly = 2;\n\n\n" and n == 1          # 줄 수가 같다, 공백만 다른 develop 줄은 빠진다
    whole, m = changesrc.kept(b"a\n\n  \nb", None, frozenset())
    assert whole == b"a\n\n\nb" and m == 2                                  # 빈 줄·공백 줄은 남기지 않는다


def test_parse_patch_ranges_and_binary():
    raw = (b"diff --git a/x b/x\nindex 1..2 100644\n--- a/x\n+++ b/x\n@@ -1,0 +2,3 @@\n+a\n+b\n+c\n@@ -9 +12 @@\n-q\n+r\n"
           b"diff --git a/y.bin b/y.bin\nindex 1..2\nBinary files a/y.bin and b/y.bin differ\n"
           b"diff --git a/z b/z\nindex 1..2\n--- a/z\n+++ b/z\n@@ -3,2 +3,0 @@\n-a\n-b\n")
    assert changesrc.parse_patch(raw) == [{"binary": False, "ranges": [(2, 3), (12, 1)]},
                                          {"binary": True, "ranges": []}, {"binary": False, "ranges": []}]
    assert changesrc.parse_patch(b"") == []
    # 내용 줄이 머리 꼴을 닮아도(앞에 +/-) 블록·범위로 읽지 않는다
    tricky = b"diff --git a/w b/w\n--- a/w\n+++ b/w\n@@ -0,0 +1,2 @@\n+diff --git a/q b/q\n+@@ -1 +1 @@\n"
    assert changesrc.parse_patch(tricky) == [{"binary": False, "ranges": [(1, 2)]}]


def _build(e, label, tmp_path, now=100.0):
    root = str(tmp_path / "changes")
    os.makedirs(root)
    plan = changesrc.plan_branch(e.path, e.develop, _groups(e)[label])
    return root, changesrc.build_branch(e.path, e.develop, plan, root, now)


def _lines(root, slot, path):
    with open(os.path.join(root, slot["slot"], path), "rb") as f:
        return f.read().split(b"\n")


def test_build_branch_slot(tmp_path, monkeypatch):
    e = make_edge(tmp_path, monkeypatch)
    root, slot = _build(e, "for-site", tmp_path)
    g = _groups(e)["for-site"]
    assert slot["kind"] == "branch" and slot["label"] == "for-site" and slot["dir"] is None
    assert set(slot) >= {"slot", "kind", "label", "ref", "dir", "sha", "base", "aliases", "files", "changed", "when",
                         "built", "sig"}
    assert (slot["ref"], slot["sha"], slot["base"], slot["aliases"]) == ("refs/heads/for-site", g.sha, e.develop,
                                                                         ["origin/for-site"])
    assert slot["when"] == g.when and slot["built"] == 100.0 and slot["changed"] == 6
    assert {f["path"] for f in slot["files"]} == {VO, KEEP, QUOTED, ".ignore"}      # 이진·1MB 초과는 없다
    assert all(set(f) == {"path", "st", "kept", "mtime"} for f in slot["files"])
    files = {f["path"]: f for f in slot["files"]}
    assert (files[VO]["st"], files[VO]["kept"], files[KEEP]["st"], files[KEEP]["kept"]) == ("A", 3, "M", 1)
    assert all(f["mtime"] is None for f in slot["files"])
    assert _lines(root, slot, VO) == [b"package a;", b"public class IntegrityErrorEquipVO {", b"}", b""]
    keep = _lines(root, slot, KEEP)
    branch_keep = e.run("show", f"for-site:{KEEP}").split("\n")
    assert keep[2] == b"  int siteOnly = 2;" and branch_keep[2] == "  int siteOnly = 2;"     # 줄 번호가 같다
    assert [x for x in keep if x] == [b"  int siteOnly = 2;"] and len(keep) == len(branch_keep) + 1
    sd = os.path.join(root, slot["slot"])
    assert not os.path.exists(os.path.join(sd, "img/logo.bin")) and not os.path.exists(os.path.join(sd, "big.txt"))
    assert slot["slot"].startswith("b-for-site-") and slot["slot"].endswith(slot["sig"][:12])
    assert not any(n.startswith(changesrc.TMP_PREFIX) for n in os.listdir(root))


def test_build_branch_reuses_an_existing_slot_dir(tmp_path, monkeypatch):
    e = make_edge(tmp_path, monkeypatch)
    root, a = _build(e, "for-site", tmp_path)
    plan = changesrc.plan_branch(e.path, e.develop, _groups(e)["for-site"])
    b = changesrc.build_branch(e.path, e.develop, plan, root, 200.0)
    assert a["slot"] == b["slot"] and sorted(os.listdir(root)) == [a["slot"]]


def test_paths_with_korean_space_and_quote_are_collected(tmp_path, monkeypatch):      # Review Focus 3
    e = make_edge(tmp_path, monkeypatch)
    root, slot = _build(e, "for-site", tmp_path)
    assert _lines(root, slot, QUOTED)[0] == "브랜치만 있는 말".encode()
    assert {f["path"]: f["kept"] for f in slot["files"]}[QUOTED] == 1


def test_every_branch_git_call_carries_no_optional_locks(tmp_path, monkeypatch):     # Review Focus 5
    e = make_edge(tmp_path, monkeypatch)
    calls, real = [], subprocess.run

    def spy(argv, *a, **kw):
        calls.append(list(argv))
        return real(argv, *a, **kw)
    monkeypatch.setattr(subprocess, "run", spy)
    _build(e, "for-site", tmp_path)
    changesrc.plan_branch(e.path, e.develop, _groups(e)["origin/main"])
    assert calls and all(a[:2] == ["git", "--no-optional-locks"] for a in calls)
    subs = {next(x for x in a[a.index("-c") + 2:] if not x.startswith("-")) for a in calls}
    assert subs >= {"for-each-ref", "merge-base", "diff", "ls-tree", "cat-file"}


def test_git_failure_raises():
    try:
        changesrc.git("/nonexistent-dir-1722", "rev-parse", "HEAD")
    except changesrc.GitFailure:
        pass
    else:
        raise AssertionError("GitFailure 가 아니다")


def test_slot_name_is_short_and_safe():
    n = changesrc.slot_name("b", "origin/for-acmebank-demo-jdk17/" + "x" * 300, "ab" * 20)
    assert n.startswith("b-origin-for-acmebank") and n.endswith("-" + "ab" * 6) and len(n.encode()) <= 80 and "/" not in n
    assert changesrc.slot_name("w", "한글 워크트리", "cd" * 20) == "w-" + "-" * 7 + "-" + "cd" * 6


def test_type_change_to_symlink_is_collected(tmp_path, monkeypatch):
    """파일 → 심링크(T) 는 `--name-status` 한 항목에 diff 블록 둘이다 — 짝이 어긋나 실패하지 않고 모은다(fix round 1)."""
    e = make_edge(tmp_path, monkeypatch)
    add_type_change_branch(e)
    root, slot = _build(e, "for-link", tmp_path)
    files = {f["path"]: f for f in slot["files"]}
    assert set(files) == {KEEP, "bin/esq-test"} and slot["changed"] == 2
    assert files["bin/esq-test"]["st"] == "M" and files["bin/esq-test"]["kept"] == 1
    assert _lines(root, slot, "bin/esq-test") == [b"../docs/link-target"]
    assert [x for x in _lines(root, slot, KEEP) if x] == [b"  int linkBranch = 5;"]


def test_unpaired_blocks_fall_back_to_per_file_diffs(tmp_path, monkeypatch):
    """한 번에 부른 diff 의 블록 수가 그래도 어긋나면 파일마다 따로 부른다(실패로 만들지 않는다)."""
    e = make_edge(tmp_path, monkeypatch)
    real = changesrc.parse_patch
    calls = []

    def lossy(raw):
        calls.append(raw)
        out = real(raw)
        return out[:-1] if len(calls) == 1 else out          # 첫 한 번(묶음 diff)만 블록 하나를 잃는다
    monkeypatch.setattr(changesrc, "parse_patch", lossy)
    root, slot = _build(e, "for-site", tmp_path)
    assert {f["path"] for f in slot["files"]} == {VO, KEEP, QUOTED, ".ignore"} and len(calls) > 2
