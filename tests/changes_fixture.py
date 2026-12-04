"""브랜치·워크트리 변경분 모으기(이슈 #1722) 시험 도우미 — 대역 EdgeSquare 저장소를 tmp 안에 짓는다.

라이브 EdgeSquare·검색 자리·콘솔과 무관하다. `make_edge` 가 develop·브랜치·원격 ref 를, `add_worktrees` 가
`.worktrees/` 아래 워크트리를 만든다. 짓는 내용은 계획 `plans/2026-11-13-branch-search-1722.md` Task 1·2 Step 1.
"""
import os
import subprocess
from typing import Callable, NamedTuple

import config
from helpers import use_repo

KEEP = "webapp-manager/src/main/java/a/Keep.java"
VO = "webapp-manager/src/main/java/a/IntegrityErrorEquipVO.java"
QUOTED = 'docs/한글 "인용" 문서 2.md'


class Edge(NamedTuple):
    path: str
    origin: str
    develop: str                   # develop 끝 커밋 sha
    run: Callable


def _runner(default_cwd):
    def run(*args, cwd=None):
        p = subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                            "-c", "core.hooksPath=/dev/null", *args],
                           cwd=cwd or default_cwd, capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, (args, p.stderr)
        return p.stdout.strip()
    return run


def _write(root, rel, data):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data.encode() if isinstance(data, str) else data)


def make_edge(tmp_path, monkeypatch):
    origin = str(tmp_path / "origin.git")
    path = str(tmp_path / "edge")
    subprocess.run(["git", "init", "-q", "--bare", "-b", "develop", origin], check=True, capture_output=True)
    os.makedirs(path)
    run = _runner(path)
    run("init", "-q", "-b", "develop")
    run("config", "user.email", "t@t")
    run("config", "user.name", "t")
    run("remote", "add", "origin", origin)

    _write(path, KEEP, "class Keep {\n  int shared = 1;\n}\n")
    _write(path, "docs/한글 문서.md", "안내\n")
    _write(path, "bin/esq-test", "#!/bin/sh\n")
    run("add", "-A")
    run("commit", "-q", "-m", "develop 첫 커밋")
    run("push", "-q", "origin", "develop")

    run("checkout", "-q", "-b", "for-site")
    _write(path, VO, "package a;\npublic class IntegrityErrorEquipVO {\n}\n")
    _write(path, KEEP, "class Keep {\n  int shared = 1;\n  int siteOnly = 2;\n    int shared = 1;   \n}\n")
    _write(path, "img/logo.bin", b"\x00\x01PNG")
    _write(path, "big.txt", b"x\n" * (1 << 19) + b"x")        # 1MB + 1바이트 — 상한 밖
    _write(path, QUOTED, "브랜치만 있는 말\n")
    _write(path, ".ignore", "*.java\n")
    run("add", "-A")
    run("commit", "-q", "-m", "for-site")
    run("push", "-q", "origin", "for-site")

    run("checkout", "-q", "-b", "remote-only", "develop")
    _write(path, "R.java", "class RemoteOnly {}\n")
    run("add", "-A")
    run("commit", "-q", "-m", "remote-only")
    run("push", "-q", "origin", "remote-only")
    run("checkout", "-q", "develop")
    run("branch", "-q", "-D", "remote-only")

    run("checkout", "-q", "-b", "tmp", "develop")
    _write(path, "Ahead.java", "class Ahead {}\n")
    run("add", "-A")
    run("commit", "-q", "-m", "원격 develop 앞섬")
    run("push", "-q", "origin", "tmp:develop", "tmp:master")
    run("checkout", "-q", "develop")
    run("branch", "-q", "-D", "tmp")
    run("fetch", "-q", "origin")
    run("remote", "set-head", "origin", "develop")         # origin/HEAD — 빼야 할 ref

    run("switch", "-q", "--orphan", "main")
    _write(path, "M.java", "class M {}\n")
    run("add", "-A")
    run("commit", "-q", "-m", "공통 조상 없음")
    run("push", "-q", "origin", "main")
    run("checkout", "-q", "develop")
    run("branch", "-q", "-D", "main")

    run("checkout", "-q", "-b", "for-big", "develop")
    for i in range(1, 5):
        _write(path, f"big/F{i}.java", f"class F{i} {{}}\n")
    run("add", "-A")
    run("commit", "-q", "-m", "for-big")

    run("checkout", "-q", "develop")
    develop = run("rev-parse", "develop")
    use_repo(monkeypatch, "edge", path, base="develop")
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", "")
    return Edge(path, origin, develop, run)


WT_FILES = {"webapp-manager/src/main/java/a/New.java": "class NewWt {}\n",
            "push-sender/bin/main/application.yml": "꺼져 있다\n",
            "bin/new-tool": "echo newTool\n",
            "out/x.txt": "out\n",
            "img/a.png": "not really png\n",
            "agent-win/A.cs": "class Agent {}\n",
            "docs/새 문서 2.md": "워크트리 한글\n"}


def add_worktrees(e):
    """`.worktrees/` 아래 워크트리 넷 — 이름 → 경로. `latest-develop`(상시 슬롯, 빼야 한다), `wt-a`(제 커밋 하나 +
    커밋 안 된 것 여럿), `wt-det`(detached), `wt-clean`(밖을 가리키는 `CLAUDE.md` 심링크만)."""
    root = os.path.join(e.path, ".worktrees")
    outside = os.path.join(os.path.dirname(e.path), "personal-CLAUDE.md")
    with open(outside, "w") as f:
        f.write("개인 설정\n")
    wts = {n: os.path.join(root, n) for n in ("latest-develop", "wt-a", "wt-det", "wt-clean")}
    e.run("worktree", "add", "-q", "--detach", wts["latest-develop"], "develop")

    e.run("worktree", "add", "-q", "-b", "wt-a", wts["wt-a"], "develop")
    a = wts["wt-a"]
    _write(a, KEEP, "class Keep {\n  int shared = 1;\n  int wtCommitted = 4;\n}\n")
    e.run("commit", "-q", "-am", "wt-a 커밋", cwd=a)
    _write(a, KEEP, "class Keep {\n  int shared = 1;\n  int wtCommitted = 4;\n  int wtOnly = 3;\n}\n")
    for rel, body in WT_FILES.items():
        _write(a, rel, body)
    os.symlink(outside, os.path.join(a, "CLAUDE.md"))
    os.remove(os.path.join(a, "docs/한글 문서.md"))

    e.run("worktree", "add", "-q", "--detach", wts["wt-det"], "develop")
    _write(wts["wt-det"], "Det.java", "class Det {}\n")

    e.run("worktree", "add", "-q", "-b", "wt-clean", wts["wt-clean"], "develop")
    os.symlink(outside, os.path.join(wts["wt-clean"], "CLAUDE.md"))
    return wts


def add_type_change_branch(e):
    """브랜치 `for-link` — 추적 파일 `bin/esq-test` 를 심링크로 바꾸고(diff 가 이름 하나에 블록 둘을 낸다), `Keep.java`
    에 줄 하나를 더한다. 본 체크아웃은 develop 으로 돌아온다."""
    e.run("checkout", "-q", "-b", "for-link", "develop")
    os.remove(os.path.join(e.path, "bin/esq-test"))
    os.symlink("../docs/link-target", os.path.join(e.path, "bin/esq-test"))
    _write(e.path, KEEP, "class Keep {\n  int shared = 1;\n  int linkBranch = 5;\n}\n")
    e.run("add", "-A")
    e.run("commit", "-q", "-m", "for-link")
    e.run("checkout", "-q", "develop")
    return "for-link"
