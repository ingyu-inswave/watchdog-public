"""옛 번호 커밋 접두 고치기(이슈 #20080) — 제목 머리 접두의 `#옛` 만 새 번호로, 기준 브랜치와 트리는 그대로."""
import os
import subprocess
import sys

import pytest

import commitfix

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_renumber_subject_exact():
    assert commitfix.renumber_subject("[#20054] 투어", 20054, 140) == "[#140] 투어"
    assert commitfix.renumber_subject("[#1,#20054] 둘", 20054, 140) == "[#1,#140] 둘"
    assert commitfix.renumber_subject("[#200540] 다른", 20054, 140) == "[#200540] 다른"
    assert commitfix.renumber_subject("Revert \"[#20054] x\"", 20054, 140) == "Revert \"[#20054] x\""
    assert commitfix.renumber_subject("[#20054][Matrix] 꼬리 #20054", 20054, 140) == "[#140][Matrix] 꼬리 #20054"


def _g(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def _commit(repo, name, msg):
    (repo / name).write_text(name)
    _g(repo, "add", name)
    _g(repo, "commit", "-q", "-m", msg)


def make_repo(tmp_path):
    """main 에 `[#20054] 기준`, 브랜치 w 에 `[#20054]` 둘·`[#7]` 하나, main 에 한 커밋 더 뒤 w 에 merge(--no-ff), w 를 체크아웃."""
    repo = tmp_path / "r"
    repo.mkdir()
    _g(repo, "init", "-q", "-b", "main")
    _g(repo, "config", "user.email", "t@t")
    _g(repo, "config", "user.name", "t")
    _commit(repo, "a", "[#20054] 기준")
    _g(repo, "checkout", "-q", "-b", "w")
    _commit(repo, "b", "[#20054] 하나")
    _commit(repo, "c", "[#20054] 둘")
    _commit(repo, "d", "[#7] 셋")
    _g(repo, "checkout", "-q", "main")
    _commit(repo, "e", "main 쪽 더")
    _g(repo, "checkout", "-q", "w")
    _g(repo, "merge", "-q", "--no-ff", "-m", "merge main", "main")
    return repo


def test_renumber_branch_only_outside_base(tmp_path):
    repo = make_repo(tmp_path)
    assert len(commitfix.stale_commits(str(repo), "main", "w", 20054)) == 2
    tree = _g(repo, "rev-parse", "w^{tree}")
    assert commitfix.renumber(str(repo), "main", 20054, 140) == 2
    subjects = _g(repo, "log", "main..w", "--format=%s").splitlines()
    assert sum("[#20054]" in s for s in subjects) == 0
    assert sum("[#140]" in s for s in subjects) == 2
    assert "[#7] 셋" in subjects
    assert "[#20054] 기준" in _g(repo, "log", "main", "--format=%s")
    assert _g(repo, "rev-parse", "w^{tree}") == tree
    assert _g(repo, "for-each-ref", "refs/original") == ""
    assert commitfix.renumber(str(repo), "main", 20054, 140) == 0           # 고칠 것이 없으면 0


def test_renumber_refuses_dirty_tree(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "b").write_text("더럽다")
    with pytest.raises(commitfix.CommitFixError, match="커밋하지 않은 변경"):
        commitfix.renumber(str(repo), "main", 20054, 140)
    assert len(commitfix.stale_commits(str(repo), "main", "w", 20054)) == 2   # 아무것도 안 고쳤다


def test_stale_commits_git_failure(tmp_path):
    with pytest.raises(commitfix.CommitFixError):
        commitfix.stale_commits(str(tmp_path / "없다"), "main", "w", 1)


def test_cli_renumber(tmp_path):
    repo = make_repo(tmp_path)
    r = subprocess.run([os.path.join(ROOT, "bin", "commit-renumber"), "20054", "140", "--base", "main"],
                       cwd=repo, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "고쳤다 2건: [#20054] → [#140] (기준 main)"
    r = subprocess.run([os.path.join(ROOT, "bin", "commit-renumber"), "20054", "140"], cwd=repo,
                       capture_output=True, text=True)
    assert r.returncode == 2 and "--base" in r.stderr                       # 등록 저장소가 아니면 기준을 못 찾는다


# ── 수정 1회차 ─────────────────────────────────────────────────────────

def test_renumber_ignores_untracked_files(tmp_path):
    """실제 워크트리엔 추적 안 하는 CLAUDE.md 심링크가 있다 — 그것만으로 거절하면 머지 문턱이 출구 없이 막는다."""
    repo = make_repo(tmp_path)
    (repo / "CLAUDE.md").write_text("untracked")
    assert commitfix.renumber(str(repo), "main", 20054, 140) == 2
    assert (repo / "CLAUDE.md").read_text() == "untracked"


def test_renumber_refuses_detached_head(tmp_path):
    repo = make_repo(tmp_path)
    _g(repo, "checkout", "-q", "--detach")
    with pytest.raises(commitfix.CommitFixError, match="HEAD 가 떨어져 있다"):
        commitfix.renumber(str(repo), "main", 20054, 140)


def test_msg_filter_keeps_bytes_after_first_line():
    """필터는 첫 줄만 건드리고 나머지는 바이트 그대로(CRLF 도 그대로)다."""
    msg = "[#20054] 제목\r\n\r\n본문 #20054\r\n끝".encode()
    r = subprocess.run([sys.executable, os.path.join(ROOT, "commitfix.py"), "--msg-filter", "20054", "140"],
                       input=msg, capture_output=True)
    assert r.returncode == 0
    assert r.stdout == "[#140] 제목\r\n\r\n본문 #20054\r\n끝".encode()


def test_prefix_pattern_copy_equals_commits():
    """필터 프로세스가 무거운 `commits` 를 싣지 않게 정규식을 복사했다 — 갈라지지 않는지 잰다."""
    import commits
    assert commitfix.PREFIX_RE.pattern == commits.ISSUE_PREFIX_RE.pattern
    for s in ("[#1,#2] x", "[#20054][M] y", "Revert \"[#1] z\"", "무접두"):
        assert commitfix._subject_issues(s) == commits.subject_issues(s)


def test_msg_filter_does_not_import_heavy_modules():
    r = subprocess.run([sys.executable, "-c",
                        "import sys; sys.path.insert(0, %r); import commitfix; "
                        "print('tracker' in sys.modules or 'config' in sys.modules)" % ROOT],
                       capture_output=True, text=True)
    assert r.stdout.strip() == "False", r.stderr


def test_backup_ref_delete_failure_is_reported(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path)
    real = subprocess.run

    def fake(cmd, *a, **k):
        if "update-ref" in cmd:
            return subprocess.CompletedProcess(cmd, 1, "", "boom")
        return real(cmd, *a, **k)
    monkeypatch.setattr(commitfix.subprocess, "run", fake)
    assert commitfix.renumber(str(repo), "main", 20054, 140) == 2
    assert "백업 ref" in capsys.readouterr().err
