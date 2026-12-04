"""워크트리 미커밋 변경분 모으기(이슈 #1722 Task 2, spec D4) — HEAD·develop 에 없는 줄, 심링크·빌드 산출물 빼기.

대역 저장소는 `changes_fixture.make_edge` + `add_worktrees` 가 tmp 안에 짓는다(라이브 EdgeSquare 무관).
"""
import os
import subprocess

import changesrc
import codeview
import config
from changes_fixture import KEEP, add_worktrees, make_edge

NEW = "webapp-manager/src/main/java/a/New.java"


def _setup(tmp_path, monkeypatch):
    e = make_edge(tmp_path, monkeypatch)
    paths = add_worktrees(e)
    wts = {w.dir: w for w in changesrc.list_worktrees(e.path, config.code_repo("edge"))}
    root = str(tmp_path / "changes")
    os.makedirs(root)
    return e, paths, wts, root


def _slot(e, wt, root, now=100.0):
    return changesrc.build_worktree(e.path, e.develop, changesrc.plan_worktree(e.path, e.develop, wt), root, now)


def _lines(root, slot, path):
    with open(os.path.join(root, slot["slot"], path), "rb") as f:
        return f.read().split(b"\n")


def test_lists_only_dot_worktrees_minus_latest(tmp_path, monkeypatch):
    e, paths, wts, _ = _setup(tmp_path, monkeypatch)
    assert set(wts) == {"wt-a", "wt-det", "wt-clean"}
    assert wts["wt-a"].ref == "refs/heads/wt-a" and wts["wt-det"].ref is None
    assert wts["wt-a"].path == paths["wt-a"] and wts["wt-a"].head == e.run("rev-parse", "wt-a")
    assert wts["wt-det"].head == e.develop
    # 상시 슬롯 자리를 사이트 설정으로 옮기면 그 자리가 빠지고 latest-develop 이 다시 보인다
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", paths["wt-det"])
    assert {w.dir for w in changesrc.list_worktrees(e.path, config.code_repo("edge"))} == {
        "latest-develop", "wt-a", "wt-clean"}


def test_worktree_outside_dot_worktrees_and_pruned_ones_are_not_listed(tmp_path, monkeypatch):
    e, paths, _, _ = _setup(tmp_path, monkeypatch)
    e.run("worktree", "add", "-q", "--detach", str(tmp_path / "elsewhere"), "develop")
    subprocess.run(["rm", "-rf", paths["wt-clean"]], check=True)            # 디렉터리가 없는(prunable) 것
    assert {w.dir for w in changesrc.list_worktrees(e.path, config.code_repo("edge"))} == {"wt-a", "wt-det"}


def test_worktree_keeps_uncommitted_lines_not_in_head_nor_develop(tmp_path, monkeypatch):
    e, _, wts, root = _setup(tmp_path, monkeypatch)
    slot = _slot(e, wts["wt-a"], root)
    files = {f["path"]: f for f in slot["files"]}
    assert set(files) == {KEEP, NEW, "bin/new-tool", "docs/새 문서 2.md", "agent-win/A.cs"}
    # CLAUDE.md·push-sender/bin·out·png·지운 파일 없음, agent-win 은 모은다
    assert files[NEW]["st"] == "?" and files[KEEP]["st"] == "M"
    assert (files[KEEP]["kept"], files[NEW]["kept"]) == (1, 1)
    assert all(set(f) == {"path", "st", "kept", "mtime"} and isinstance(f["mtime"], float) for f in slot["files"])
    keep = _lines(root, slot, KEEP)
    assert b"  int wtOnly = 3;" in keep and b"  int wtCommitted = 4;" not in keep      # HEAD 에 있는 줄은 브랜치 슬롯 몫(B26)
    assert keep.index(b"  int wtOnly = 3;") == 3                                      # 작업 사본의 4행
    assert slot["kind"] == "worktree" and slot["label"] == slot["dir"] == "wt-a" and slot["ref"] == "refs/heads/wt-a"
    assert slot["sha"] == slot["base"] == wts["wt-a"].head and slot["aliases"] == [] and slot["changed"] == 5
    assert slot["when"] == max(f["mtime"] for f in slot["files"]) and slot["built"] == 100.0
    assert slot["slot"].startswith("w-wt-a-") and slot["slot"].endswith(slot["sig"][:12])
    assert not any(n.startswith(changesrc.TMP_PREFIX) for n in os.listdir(root))


def test_symlink_only_worktree_has_nothing(tmp_path, monkeypatch):
    e, _, wts, _ = _setup(tmp_path, monkeypatch)
    assert changesrc.plan_worktree(e.path, e.develop, wts["wt-clean"]) is None


def test_detached_worktree_slot_has_null_ref(tmp_path, monkeypatch):
    e, _, wts, root = _setup(tmp_path, monkeypatch)
    slot = _slot(e, wts["wt-det"], root)
    assert slot["ref"] is None and slot["label"] == slot["dir"] == "wt-det"
    assert [f["path"] for f in slot["files"]] == ["Det.java"]
    assert _lines(root, slot, "Det.java")[0] == b"class Det {}"


def test_same_status_and_stat_keeps_the_signature(tmp_path, monkeypatch):
    e, paths, wts, _ = _setup(tmp_path, monkeypatch)
    a = changesrc.plan_worktree(e.path, e.develop, wts["wt-a"])
    assert changesrc.plan_worktree(e.path, e.develop, wts["wt-a"]).sig == a.sig
    with open(os.path.join(paths["wt-a"], NEW), "a") as f:
        f.write("// 더\n")
    assert changesrc.plan_worktree(e.path, e.develop, wts["wt-a"]).sig != a.sig


def test_worktree_over_cap_has_worktree_fields(tmp_path, monkeypatch):
    e, _, wts, _ = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(codeview, "CHANGED_MAX_FILES", 2)
    assert changesrc.plan_worktree(e.path, e.develop, wts["wt-a"]) == {
        "kind": "worktree", "label": "wt-a", "dir": "wt-a", "ref": "refs/heads/wt-a", "changed": 5, "reason": "cap"}


def test_untracked_korean_path_in_worktree(tmp_path, monkeypatch):                       # Review Focus 3
    e, _, wts, root = _setup(tmp_path, monkeypatch)
    slot = _slot(e, wts["wt-a"], root)
    assert _lines(root, slot, "docs/새 문서 2.md")[0] == "워크트리 한글".encode()


def test_binary_and_large_untracked_files_are_dropped(tmp_path, monkeypatch):
    e, paths, wts, root = _setup(tmp_path, monkeypatch)
    with open(os.path.join(paths["wt-det"], "blob.dat"), "wb") as f:
        f.write(b"head\x00tail\n")
    with open(os.path.join(paths["wt-det"], "huge.txt"), "wb") as f:
        f.write(b"y" * (changesrc.FILE_MAX_BYTES + 1))
    slot = _slot(e, wts["wt-det"], root)
    assert [f["path"] for f in slot["files"]] == ["Det.java"] and slot["changed"] == 1


def test_inside_symlink_is_read_as_its_link_text(tmp_path, monkeypatch):
    e, paths, wts, root = _setup(tmp_path, monkeypatch)
    os.symlink("Det.java", os.path.join(paths["wt-det"], "link-to-det"))
    slot = _slot(e, wts["wt-det"], root)
    assert _lines(root, slot, "link-to-det") == [b"Det.java"]


def test_every_worktree_git_call_carries_no_optional_locks(tmp_path, monkeypatch):       # Review Focus 5
    e, paths, _, root = _setup(tmp_path, monkeypatch)
    calls, real = [], subprocess.run

    def spy(argv, *a, **kw):
        calls.append(list(argv))
        return real(argv, *a, **kw)
    monkeypatch.setattr(subprocess, "run", spy)
    wts = {w.dir: w for w in changesrc.list_worktrees(e.path, config.code_repo("edge"))}
    for d in ("wt-a", "wt-det"):
        _slot(e, wts[d], root)
    changesrc.plan_worktree(e.path, e.develop, wts["wt-clean"])
    monkeypatch.setattr(subprocess, "run", real)
    assert calls and all(a[:2] == ["git", "--no-optional-locks"] for a in calls)
    subs = {next(x for x in a[a.index("-c") + 2:] if not x.startswith("-")) for a in calls}
    assert subs >= {"worktree", "status", "diff", "cat-file"}
    gd = e.run("rev-parse", "--absolute-git-dir", cwd=paths["wt-a"])
    assert not os.path.exists(os.path.join(gd, "index.lock"))


def test_worktree_keeps_agent_win_drops_binary_ext(tmp_path, monkeypatch):     # 결정 1722.9-3 에 맞춘 세션 결정
    e, paths, wts, _ = _setup(tmp_path, monkeypatch)
    p = wts["wt-a"].path
    assert changesrc.excluded(p, "agent-win/A.cs", untracked=True) is False
    assert changesrc.excluded(p, "img/a.png", untracked=True) is True
    assert changesrc.excluded(p, "img/a.png", untracked=False) is True
    assert changesrc.excluded(p, "CLAUDE.md", untracked=True) is True                  # 밖을 가리키는 심링크
    assert changesrc.excluded(p, "push-sender/bin/main/application.yml", untracked=True) is True
    assert changesrc.excluded(p, "push-sender/bin/main/application.yml", untracked=False) is False   # 추적은 남긴다
    assert changesrc.excluded(p, "bin/new-tool", untracked=True) is False              # 루트 bin 은 남긴다
    assert changesrc.excluded(p, "out/x.txt", untracked=True) is True
    assert changesrc.excluded(p, "a/build/x.java", untracked=True) is True


def test_staged_rename_is_one_added_entry(tmp_path, monkeypatch):
    """이름바꿈 항목은 `XY 새\\0옛\\0` — 옛 경로를 다음 항목으로 잘못 읽지 않는다."""
    e, paths, wts, root = _setup(tmp_path, monkeypatch)
    e.run("mv", "docs/한글 문서.md", "docs/옮김.md", cwd=paths["wt-det"])
    plan = changesrc.plan_worktree(e.path, e.develop, wts["wt-det"])
    assert sorted((st, p) for st, p, _ in plan.entries) == [("?", "Det.java"), ("A", "docs/옮김.md")]
    slot = changesrc.build_worktree(e.path, e.develop, plan, root, 1.0)
    assert {f["path"]: f["kept"] for f in slot["files"]} == {"Det.java": 1, "docs/옮김.md": 1}


def test_uncommitted_type_change_to_symlink_is_collected(tmp_path, monkeypatch):
    """fix round 1 — 추적 파일을 심링크로 바꾼 미커밋 변경(T, 블록 둘)도 짝이 맞아 모은다."""
    e, paths, wts, root = _setup(tmp_path, monkeypatch)
    f = os.path.join(paths["wt-det"], "bin/esq-test")
    os.remove(f)
    os.symlink("../Det.java", f)
    slot = _slot(e, wts["wt-det"], root)
    assert {x["path"]: x["kept"] for x in slot["files"]} == {"Det.java": 1, "bin/esq-test": 1}
    assert _lines(root, slot, "bin/esq-test") == [b"../Det.java"]
