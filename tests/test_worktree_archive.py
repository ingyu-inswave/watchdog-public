"""워크트리 백업(이슈 #113) — git 이 모르는 것만 담고, 복원이 실제로 된다.

실측 근거(2026-08-20): 머지 끝난 i111 워크트리는 1021MB 인데 빌드 산출물이
344MB, git 이 모르는 것은 0 KB 였다. 통째 tar 는 수백 MB 를 쌓지만 복원에
필요한 고유 정보는 대개 수 KB 다.

리뷰 라운드 1(2026-08-20) 반영: 비ASCII untracked 파일명이 `core.quotepath`
때문에 조용히 누락되던 Critical, 라운드트립 테스트가 untracked 파일을 실제로
복원하지 않던 Important, 같은 날 재아카이브가 이전 백업을 덮어쓰던 Important,
prune 이 디렉토리 mtime 이 아니라 meta.json 의 archived_at 을 써야 하는
Important, safe_to_remove 의 경로 부재 분기가 테스트되지 않던 Important —
5건을 모두 이 파일에서 커버한다.
"""
import datetime as dt
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
from helpers import dev_ls_row, fake_dev_ls

import worktree_archive


def _sh(cwd, *args):
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True,
                       text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.fixture
def repo_with_worktree(tmp_path):
    """develop + feature 브랜치 + feature 워크트리(미커밋·untracked·비ASCII
    untracked 파일명 포함)."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    (r / ".gitignore").write_text("build/\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "branch", "feature")
    wt = tmp_path / "wt-feature"
    _sh(r, "worktree", "add", str(wt), "feature")
    (wt / "a.txt").write_text("작업 중 미커밋\n")          # 미커밋
    (wt / "scratch.md").write_text("메모\n")                # untracked
    (wt / "한글파일.txt").write_text("한글 파일명 untracked\n")  # 비ASCII untracked
    (wt / "build").mkdir()
    (wt / "build" / "big.jar").write_text("x" * 1000)       # ignored — 제외 대상
    # spec §4.2 의 dev 슬롯 점검용 대역 — 슬롯이 하나도 없는 출력을 낸다.
    # 없으면 safe_to_remove 가 "확인 못 했다"로 fail-closed 거절해 뒤 검사들의
    # 갈래를 못 본다(실제 저장소엔 bin/dev-ls 가 있다).
    fake_dev_ls(r)
    return r, wt


def test_archive_keeps_only_what_git_does_not_know(repo_with_worktree, tmp_path,
                                                   monkeypatch):
    r, wt = repo_with_worktree
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    sha = _sh(r, "rev-parse", "feature")
    out = worktree_archive.archive(str(r), str(wt), "feature", sha, "develop",
                                   "abc1234", 113)
    assert out is not None
    assert os.path.exists(os.path.join(out, "uncommitted.patch"))
    assert os.path.exists(os.path.join(out, "untracked", "scratch.md"))
    assert not os.path.exists(os.path.join(out, "untracked", "build")), \
        "ignored 는 백업하지 않는다 — 재빌드로 생긴다"

    # 비ASCII 파일명도 실제로 복사됐는지 확인 (Critical — core.quotepath 함정)
    han = os.path.join(out, "untracked", "한글파일.txt")
    assert os.path.exists(han), "한글 파일명 untracked 파일이 백업에서 빠졌다"
    assert open(han, encoding="utf-8").read() == "한글 파일명 untracked\n"

    meta = json.load(open(os.path.join(out, "meta.json")))
    assert meta["branch"] == "feature" and meta["sha"] == sha
    # 숫자가 실제 담긴 내용과 일치해야 한다 — 2건(scratch.md, 한글파일.txt)
    assert meta["untracked_count"] == 2
    assert meta["untracked_uncopied"] == []
    assert "git worktree add" in open(os.path.join(out, "RESTORE.md")).read()


def test_restore_recipe_actually_restores(repo_with_worktree, tmp_path,
                                          monkeypatch):
    """RESTORE.md 가 말하는 대로 하면 미커밋·untracked(비ASCII 포함)가
    돌아온다 — untracked 도 문서화된 `cp -r` 절차를 실제로 실행해서
    검증한다(리뷰 Important #2: 이전 버전은 아카이브 안 존재만 확인해
    한글 파일 누락 Critical 을 못 잡았다)."""
    r, wt = repo_with_worktree
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    sha = _sh(r, "rev-parse", "feature")
    out = worktree_archive.archive(str(r), str(wt), "feature", sha, "develop",
                                   "abc1234", 113)
    _sh(r, "worktree", "remove", str(wt), "--force")
    restored = tmp_path / "restored"
    _sh(r, "worktree", "add", str(restored), sha)

    # RESTORE.md 의 "미커밋 변경 되돌리기" 절
    subprocess.run(["git", "-C", str(restored), "apply",
                    os.path.join(out, "uncommitted.patch")], check=True,
                   timeout=30)
    assert (restored / "a.txt").read_text() == "작업 중 미커밋\n"

    # RESTORE.md 의 "untracked 파일 되돌리기" 절 — 문서에 적힌 그대로
    # `cp -r {untracked}/. {worktree}/` 를 실행한다.
    subprocess.run(
        ["bash", "-c",
         f"cp -r {os.path.join(out, 'untracked')}/. {restored}/"],
        check=True, timeout=30)
    assert (restored / "scratch.md").read_text() == "메모\n"
    assert (restored / "한글파일.txt").read_text(encoding="utf-8") == \
        "한글 파일명 untracked\n"


def test_safe_to_remove_rejects_branch_mismatch(repo_with_worktree, tmp_path):
    """디렉토리명 ≠ 체크아웃 브랜치 — 2026-07-30 실측 사고. 이름만 믿고 지우면
    다른 세션의 활성 작업을 깨뜨린다."""
    r, wt = repo_with_worktree
    _sh(r, "branch", "other")
    _sh(wt, "checkout", "other")
    reason = worktree_archive.safe_to_remove(str(r), str(wt), "feature",
                                             "develop")
    assert reason is not None and "other" in reason


def test_safe_to_remove_rejects_unmerged_commits(repo_with_worktree):
    r, wt = repo_with_worktree
    (wt / "new.txt").write_text("아직 안 올린 작업\n")
    _sh(wt, "add", "."); _sh(wt, "commit", "-m", "미머지 커밋")
    reason = worktree_archive.safe_to_remove(str(r), str(wt), "feature",
                                             "develop")
    assert reason is not None and "미머지" in reason


def test_safe_to_remove_rejects_missing_path(tmp_path):
    """경로 자체가 없는 워크트리(리뷰 Important #5 — 직접 코드에 있다고
    적었으면서 테스트가 없던 분기)."""
    reason = worktree_archive.safe_to_remove(
        str(tmp_path / "repo-does-not-matter"),
        str(tmp_path / "no-such-worktree"), "feature", "develop")
    assert reason is not None and "없다" in reason


def test_archive_does_not_overwrite_same_day_rearchive(repo_with_worktree,
                                                        tmp_path, monkeypatch):
    """같은 날 같은 브랜치를 두 번 아카이브해도 먼저 만든 백업을 덮어쓰지
    않는다(리뷰 Important #3) — safe_to_remove 가 거부해 삭제가 미뤄지고
    그 사이 워크트리가 바뀐 채 재시도되는 실제 시나리오를 재현한다."""
    r, wt = repo_with_worktree
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    sha = _sh(r, "rev-parse", "feature")
    out1 = worktree_archive.archive(str(r), str(wt), "feature", sha, "develop",
                                    "abc1234", 113)
    # 재시도 전에 워크트리 내용이 바뀐다(더 작은/다른 diff)
    (wt / "a.txt").write_text("두 번째 시도의 다른 변경\n")
    out2 = worktree_archive.archive(str(r), str(wt), "feature", sha, "develop",
                                    "abc1234", 113)
    assert out1 != out2, "두 번째 호출이 첫 아카이브 디렉토리를 그대로 재사용하면 안 된다"
    assert os.path.exists(out1) and os.path.exists(out2)
    # 첫 백업의 patch 내용이 재시도로 지워지지 않았는지 확인
    patch1 = open(os.path.join(out1, "uncommitted.patch")).read()
    assert "작업 중 미커밋" in patch1


def test_archive_cleans_up_partial_directory_on_non_oserror_failure(
        repo_with_worktree, tmp_path, monkeypatch):
    """`os.makedirs(out)` 이후 `OSError` 가 아닌 예외(예: `_git()` 의
    `TimeoutExpired` 부류)가 나도 `archive()` 는 자기가 만든 디렉토리를
    지우고 원래 예외를 다시 던진다(독립 리뷰 round 2 — round 1 수정은
    `merge_worker.archive_after_merge` 의 `except OSError` 만 신경 썼는데,
    `worktree_archive._git()` 은 타임아웃을 안 잡아 `TimeoutExpired`(OSError
    아님)를 낼 수 있고, 그 경로에서 partial 디렉토리가 그대로 남았다).
    예외가 새 나가는 것만으로는 부족하다 — 디렉토리가 실제로 사라졌는지
    확인한다."""
    r, wt = repo_with_worktree
    arc = tmp_path / "arc"
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(arc))
    sha = _sh(r, "rev-parse", "feature")

    def _boom(*a, **kw):
        raise RuntimeError("TimeoutExpired 흉내 — OSError 가 아니다")

    monkeypatch.setattr(worktree_archive, "_untracked", _boom)
    with pytest.raises(RuntimeError):
        worktree_archive.archive(str(r), str(wt), "feature", sha, "develop",
                                 "abc1234", 113)
    made = list(arc.iterdir()) if arc.exists() else []
    assert made == [], f"실패한 archive() 가 디렉토리를 남겼다: {made}"


def test_prune_removes_only_expired(tmp_path, monkeypatch):
    """만료 판정은 meta.json 의 archived_at 이다(리뷰 Important #4 — 디렉토리
    mtime 은 자식 파일이 바뀌면 갱신돼 보존 기간이 조용히 늘어난다)."""
    arc = tmp_path / "arc"
    arc.mkdir()
    old = arc / "2020-01-01-old"
    old.mkdir()
    old_ts = (dt.datetime.now() - dt.timedelta(days=31)).isoformat(
        timespec="seconds")
    (old / "meta.json").write_text(json.dumps({"archived_at": old_ts}))
    fresh = arc / "2099-01-01-fresh"
    fresh.mkdir()
    fresh_ts = dt.datetime.now().isoformat(timespec="seconds")
    (fresh / "meta.json").write_text(json.dumps({"archived_at": fresh_ts}))
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(arc))
    assert worktree_archive.prune(days=30) == 1
    assert not old.exists() and fresh.exists()


def test_prune_preserves_directories_with_missing_or_broken_metadata(
        tmp_path, monkeypatch):
    """meta.json 이 없거나 깨져 만료 판정 근거가 없으면 지우지 않는다
    (fail-safe — 삭제는 되돌릴 수 없다). 디렉토리 mtime 은 오래됐어도(예전
    구현이라면 지웠을 값) archived_at 이 없으면 건드리지 않는 것을 mtime 을
    아주 오래된 값으로 세팅해 확인한다."""
    arc = tmp_path / "arc"
    arc.mkdir()
    no_meta = arc / "2020-01-01-no-meta"
    no_meta.mkdir()
    broken = arc / "2020-01-01-broken"
    broken.mkdir()
    (broken / "meta.json").write_text("이건 json 이 아니다")
    long_ago = time.time() - 400 * 86400
    os.utime(no_meta, (long_ago, long_ago))
    os.utime(broken, (long_ago, long_ago))
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(arc))
    assert worktree_archive.prune(days=30) == 0
    assert no_meta.exists() and broken.exists()


# ── spec §4.2 dev 슬롯 점검 (최종 전체 브랜치 리뷰 C2) ───────────────────

def test_safe_to_remove_refuses_when_dev_slot_runs_on_this_worktree(
        repo_with_worktree):
    """머지 직후가 정확히 이 창이다 — post-merge 훅의 `bin/dev-restart
    --async` 는 즉시 반환하고 슬롯은 그 뒤에 내려간다. 그 사이에 지우면
    JVM 이 cwd 를 잃은 채 포트를 쥐고, registry 는 계속 '실행중' 이라
    말하는데 `bin/dev-down` 은 워크트리를 못 찾는다."""
    r, wt = repo_with_worktree
    fake_dev_ls(r, dev_ls_row(wt, state="실행중"))
    reason = worktree_archive.safe_to_remove(str(r), str(wt), "feature",
                                             "develop")
    assert reason is not None and "dev 슬롯" in reason
    assert "dev-down" in reason, "사람이 뭘 해야 하는지까지 말해야 한다"


def test_safe_to_remove_refuses_while_slot_is_still_booting(
        repo_with_worktree):
    """'기동중' = 포트는 아직인데 프로세스는 살아있다 — 재기동 중인 슬롯이
    바로 이 상태다. 여기서 통과시키면 이 검사가 잡으려는 창을 그대로
    놓친다(실행중만 보면 안 되는 이유)."""
    r, wt = repo_with_worktree
    fake_dev_ls(r, dev_ls_row(wt, state="기동중(12초)"))
    assert worktree_archive.safe_to_remove(str(r), str(wt), "feature",
                                           "develop") is not None


def test_safe_to_remove_passes_when_slot_is_stopped(repo_with_worktree):
    """양 상태 매트릭스 — 같은 워크트리라도 '중지' 면 통과한다. 한쪽만 보면
    '항상 거절' 회귀(제거가 영영 안 되는 상태)를 못 잡는다."""
    r, wt = repo_with_worktree
    fake_dev_ls(r, dev_ls_row(wt, state="중지"))
    assert worktree_archive.safe_to_remove(str(r), str(wt), "feature",
                                           "develop") is None


def test_safe_to_remove_ignores_other_machines_slots(repo_with_worktree):
    """registry 는 `~/.claude` 를 타고 머신 간 공유된다 — 남의 머신 슬롯은
    이 머신에 프로세스가 없으니(상태 '타머신') 제거를 막으면 안 된다."""
    r, wt = repo_with_worktree
    fake_dev_ls(r, dev_ls_row(wt, state="타머신", owner="host-b"))
    assert worktree_archive.safe_to_remove(str(r), str(wt), "feature",
                                           "develop") is None


def test_safe_to_remove_ignores_slots_of_other_worktrees(repo_with_worktree):
    """다른 워크트리에서 도는 슬롯은 무관하다 — 이걸로 막으면 슬롯 하나만
    떠 있어도 모든 정리가 멈춘다."""
    r, wt = repo_with_worktree
    fake_dev_ls(r, dev_ls_row("/srv/u/.worktrees/other", state="실행중"))
    assert worktree_archive.safe_to_remove(str(r), str(wt), "feature",
                                           "develop") is None


def test_safe_to_remove_fails_closed_when_dev_ls_missing(repo_with_worktree,
                                                          tmp_path):
    """`bin/dev-ls` 를 못 돌리면 '슬롯이 없다'고 말할 근거가 없다 — 되돌릴
    수 없는 쪽(제거)을 막는다. 백업은 이미 섰으므로 대가는 워크트리가 남는
    것뿐이다."""
    r, wt = repo_with_worktree
    os.remove(os.path.join(str(r), "bin", "dev-ls"))
    reason = worktree_archive.safe_to_remove(str(r), str(wt), "feature",
                                             "develop")
    assert reason is not None and "확인 못 했다" in reason


def test_safe_to_remove_fails_closed_when_dev_ls_errors(repo_with_worktree):
    """rc != 0 도 같은 취급 — 출력이 비었다고 '슬롯 없음'으로 읽으면 안 된다."""
    r, wt = repo_with_worktree
    path = os.path.join(str(r), "bin", "dev-ls")
    with open(path, "w", encoding="utf-8") as f:
        f.write("#!/bin/sh\necho 'registry 깨짐' >&2\nexit 3\n")
    reason = worktree_archive.safe_to_remove(str(r), str(wt), "feature",
                                             "develop")
    assert reason is not None and "확인 못 했다" in reason


# ── 손 정리용 CLI (`python3 worktree_archive.py <워크트리>`) ──────────────────
# 머지 큐를 안 타는 경로에도 백업을 뜰 수단이 있어야 한다 — 없으면 삭제 지점을 지키는
# 훅(`hooks/worktree-archive-guard.py`)이 차단만 하고 해결책을 못 줘서 우회당한다.
#
# 이 진입점의 일은 `archive()` 인자 일곱 중 여섯을 워크트리 하나에서 **유도**하는 것이라,
# 유도 결과를 값으로 고정한다. 초판 그물은 "유도가 맞는지 본다"고 적어 놓고 정작
# `repo`·`merged_sha`·`issue_id` 를 단언하지 않아, 그 셋을 망가뜨리는 변이가 전부 살아
# 돌아왔다(독립 리뷰 I4). RESTORE.md 를 거짓으로 만들 수 있는 필드가 바로 그것들이다.
def _archived_dir(root):
    made = os.listdir(root)
    assert len(made) == 1, made
    return os.path.join(root, made[0])


def test_cli_derives_repo_branch_and_sha(repo_with_worktree, tmp_path,
                                         monkeypatch):
    r, wt = repo_with_worktree
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    assert worktree_archive.main([str(wt)]) == 0

    out = _archived_dir(str(tmp_path / "arc"))
    meta = json.load(open(os.path.join(out, "meta.json")))
    assert meta["branch"] == "feature"
    assert meta["sha"] == _sh(r, "rev-parse", "feature")
    assert meta["base"] == "develop"
    # repo 는 **메인 체크아웃**이어야 한다 — 워크트리 자신을 적으면 RESTORE.md 의
    # `cd <repo>` 가 곧 지워질 디렉토리를 가리켜 복원 절차가 통째로 무의미해진다.
    assert os.path.realpath(meta["repo"]) == os.path.realpath(str(r))
    assert f"cd {r}" in open(os.path.join(out, "RESTORE.md")).read()
    assert os.path.exists(os.path.join(out, "untracked", "scratch.md"))
    assert not os.path.exists(os.path.join(out, "untracked", "build"))


def test_cli_marks_unmerged_branch_instead_of_claiming_merged(
        repo_with_worktree, tmp_path, monkeypatch):
    """머지 안 된 브랜치에 '머지 완료' 를 적으면 안 된다.

    그 한 줄은 "이 브랜치 ref 를 지워도 되나" 를 판단하는 자리에서 읽힌다 — 거짓이면
    미머지 커밋이 사라진다. 초판은 포함 여부를 보지 않고 base 의 현재 HEAD 를 그대로
    박았다(독립 리뷰 C1).
    """
    r, wt = repo_with_worktree
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    # 픽스처의 feature 는 develop 과 **같은 커밋**이라 그대로 두면 "이미 포함됨" 이
    # 기술적으로 참이다. 미머지 상태를 실제로 만들려면 커밋이 하나 얹혀야 한다.
    (wt / "work.txt").write_text("커밋된 작업\n")
    _sh(wt, "add", "work.txt")
    _sh(wt, "commit", "-m", "feature work")
    assert worktree_archive.main([str(wt)]) == 0

    out = _archived_dir(str(tmp_path / "arc"))
    meta = json.load(open(os.path.join(out, "meta.json")))
    assert meta["merged_sha"] == "", meta["merged_sha"]
    body = open(os.path.join(out, "RESTORE.md")).read()
    assert "머지 완료" not in body
    assert "머지되지 않았다" in body


def test_cli_records_merge_point_when_actually_merged(repo_with_worktree,
                                                      tmp_path, monkeypatch):
    r, wt = repo_with_worktree
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    # 머지할 것이 실제로 있어야 이 검사가 의미를 갖는다(같은 커밋이면 자명하게 참).
    (wt / "work.txt").write_text("커밋된 작업\n")
    _sh(wt, "add", "work.txt")
    _sh(wt, "commit", "-m", "feature work")
    _sh(r, "merge", "--no-ff", "-m", "merge feature", "feature")
    develop_sha = _sh(r, "rev-parse", "develop")
    assert worktree_archive.main([str(wt)]) == 0

    out = _archived_dir(str(tmp_path / "arc"))
    meta = json.load(open(os.path.join(out, "meta.json")))
    # 머지된 뒤에는 base 의 그 지점이 '머지된 곳' 이다 — 빈 값이면 정보가 죽는다
    assert meta["merged_sha"] == develop_sha
    assert "머지 완료" in open(os.path.join(out, "RESTORE.md")).read()


def test_cli_carries_issue_id_and_omits_it_when_absent(repo_with_worktree,
                                                       tmp_path, monkeypatch):
    r, wt = repo_with_worktree
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    assert worktree_archive.main([str(wt), "--issue", "42"]) == 0
    out = _archived_dir(str(tmp_path / "arc"))
    assert json.load(open(os.path.join(out, "meta.json")))["issue_id"] == "42"
    assert "이슈 #42" in open(os.path.join(out, "RESTORE.md")).read()

    # 이슈를 안 주면 "이슈 #None" 같은 쓰레기를 적지 않는다
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc2"))
    assert worktree_archive.main([str(wt)]) == 0
    out2 = _archived_dir(str(tmp_path / "arc2"))
    assert "이슈 #" not in open(os.path.join(out2, "RESTORE.md")).read()


def test_cli_archive_dir_option_overrides(repo_with_worktree, tmp_path):
    """가드가 안내하는 명령을 운영 아카이브에 쓰지 않고 스모크할 수 있어야 한다."""
    r, wt = repo_with_worktree
    dest = tmp_path / "elsewhere"
    assert worktree_archive.main([str(wt), "--archive-dir", str(dest)]) == 0
    assert os.path.isdir(str(dest)) and os.listdir(str(dest))


def test_cli_rejects_missing_worktree(tmp_path, monkeypatch):
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    assert worktree_archive.main([str(tmp_path / "nope")]) == 2
    assert not os.path.exists(str(tmp_path / "arc")), \
        "실패한 실행이 빈 아카이브 디렉토리를 남기면 안 된다"


def test_cli_rejects_main_checkout(repo_with_worktree, tmp_path, monkeypatch):
    """메인 체크아웃을 받아주면 `<날짜>-develop` 백업이 생기고, 그 순간 가드의 develop
    판정이 '백업 있음' 으로 뒤집혀 가드를 스스로 무력화한다."""
    r, _wt = repo_with_worktree
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    assert worktree_archive.main([str(r)]) == 2
    assert not os.path.exists(str(tmp_path / "arc"))


def test_cli_archives_detached_worktree_and_recipe_restores_it(repo_with_worktree, tmp_path, monkeypatch):
    """브랜치 없는 워크트리도 담고(이슈 #20613), 레시피는 없는 브랜치 이름이 아니라 sha 로 되살린다. 무시되는 인계문과
    바이너리 변경까지 돌아와야 한다 — 삭제 훅은 이 백업을 믿고 지우게 한다."""
    r, wt = repo_with_worktree
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    _sh(wt, "checkout", "--detach")
    (r / ".git" / "info" / "exclude").write_text("HANDOFF.md\n")
    (wt / "HANDOFF.md").write_text("인계\n")
    (wt / "a.txt").write_bytes(b"\0\1\xff\0")
    sha = _sh(wt, "rev-parse", "HEAD")
    assert worktree_archive.main([str(wt)]) == 0

    out = _archived_dir(str(tmp_path / "arc"))
    meta = json.load(open(os.path.join(out, "meta.json")))
    assert (meta["branch"], meta["detached"], meta["sha"]) == (f"detached-{sha[:10]}", True, sha)
    assert not os.path.exists(os.path.join(out, "ignored", "build"))
    body = open(os.path.join(out, "RESTORE.md")).read()
    _sh(r, "worktree", "remove", "--force", str(wt))
    for block in body.split("```bash\n")[1:]:
        subprocess.run(["bash", "-ec", block.split("```")[0]], check=True, capture_output=True, timeout=30)
    assert _sh(wt, "rev-parse", "HEAD") == sha
    assert (wt / "HANDOFF.md").read_text() == "인계\n"
    assert (wt / "a.txt").read_bytes() == b"\0\1\xff\0"
    assert (wt / "scratch.md").read_text() == "메모\n"


def test_cli_refuses_commit_no_branch_has(repo_with_worktree, tmp_path, monkeypatch, capsys):
    """백업은 커밋을 담지 않는다. 어느 브랜치에도 없는 커밋을 담았다고 하면 복원이 거짓이 된다."""
    _r, wt = repo_with_worktree
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    _sh(wt, "checkout", "--detach")
    _sh(wt, "commit", "-am", "이름 없는 커밋")
    assert worktree_archive.main([str(wt)]) == 2
    assert "switch -c" in capsys.readouterr().err
    assert not os.path.exists(str(tmp_path / "arc"))


def test_cli_refuses_too_large_ignored_files(repo_with_worktree, tmp_path, monkeypatch, capsys):
    r, wt = repo_with_worktree
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    monkeypatch.setattr(worktree_archive, "IGNORED_MAX_BYTES", 10)
    (r / ".git" / "info" / "exclude").write_text("*.dump\n")
    (wt / "big.dump").write_text("x" * 11)
    assert worktree_archive.main([str(wt)]) == 2
    assert "big.dump" in capsys.readouterr().err
    assert not os.path.exists(str(tmp_path / "arc"))


# ── 슬롯 개념이 없는 저장소 (이슈 #170) ──────────────────────────────────

def test_safe_to_remove_skips_slot_check_when_slots_false(repo_with_worktree,
                                                          monkeypatch):
    """`slots=False` 면 `running_slot` 을 아예 안 부른다.

    claude-home 엔 `bin/dev-ls` 가 없다 — `running_slot` 의 "모르니 거절"이
    상수 거절이 돼 백업만 서고 제거는 영영 안 된다. 그 판단이 옳은 건 슬롯이
    **있을 수 있는** 저장소에서다.

    두 겹으로 잰다: ① 살아있는 슬롯 행이 보여도 통과한다(검사를 실제로 건너뛴
    결과) ② 대역을 폭발물로 바꿔도 통과한다(호출 자체가 없음 — '결과를 무시'
    하는 구현이면 여기서 터진다)."""
    r, wt = repo_with_worktree
    fake_dev_ls(r, dev_ls_row(wt, state="실행중"))
    assert worktree_archive.safe_to_remove(str(r), str(wt), "feature",
                                           "develop", slots=False) is None

    def boom(*a, **kw):
        raise AssertionError("slots=False 인데 running_slot 을 불렀다")

    monkeypatch.setattr(worktree_archive, "running_slot", boom)
    assert worktree_archive.safe_to_remove(str(r), str(wt), "feature",
                                           "develop", slots=False) is None


def test_safe_to_remove_still_checks_slots_by_default(repo_with_worktree):
    """양 상태 매트릭스 — 기본값은 True 다. 기존 호출부(EdgeSquare)가 인자를
    안 주고도 슬롯 검사를 그대로 받는지 같은 fixture 로 대조한다. 이쪽이 없으면
    `slots` 를 무조건 False 로 눕히는 변이가 살아 돌아온다."""
    r, wt = repo_with_worktree
    fake_dev_ls(r, dev_ls_row(wt, state="실행중"))
    reason = worktree_archive.safe_to_remove(str(r), str(wt), "feature",
                                             "develop")
    assert reason is not None and "dev 슬롯" in reason


def test_safe_to_remove_slots_false_still_checks_unmerged_commits(
        repo_with_worktree):
    """건너뛰는 건 슬롯 검사 하나뿐이다 — 미머지 커밋 검사까지 같이 꺼지면
    큐가 커밋을 담은 워크트리를 지운다."""
    r, wt = repo_with_worktree
    _sh(wt, "add", "-A")
    _sh(wt, "commit", "-m", "미머지 작업")
    reason = worktree_archive.safe_to_remove(str(r), str(wt), "feature",
                                             "develop", slots=False)
    assert reason is not None and "미머지" in reason


# ── 이슈 #280 — 비UTF-8 diff · 보존 5일 · 백업 찾기 ──────────────────────


def test_archive_survives_non_utf8_diff_and_keeps_bytes(repo_with_worktree,
                                                        tmp_path, monkeypatch):
    """diff 본문에 UTF-8 이 아닌 바이트가 있어도 백업이 죽지 않고, 패치는
    바이트 그대로 담겨 `git apply` 가 받는다(이슈 #280 — i210·i212 는
    `UnicodeDecodeError` 로 백업도 제거도 빠졌다). `errors="replace"` 로만
    고치면 여기서 apply --check 가 거부한다 — 그래서 바이트다."""
    r, wt = repo_with_worktree
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(tmp_path / "arc"))
    # HEAD 에 있는 파일을 비UTF-8 바이트로 고친다(NUL 없음 — git 은 텍스트로 본다)
    (wt / "a.txt").write_bytes("base\n".encode() + b"smoke \xff\xfe tail\n")
    sha = _sh(r, "rev-parse", "feature")
    out = worktree_archive.archive(str(r), str(wt), "feature", sha, "develop",
                                   "abc1234", 280)
    patch = os.path.join(out, "uncommitted.patch")
    raw = open(patch, "rb").read()
    assert b"\xff\xfe" in raw, "비UTF-8 바이트가 치환되지 않고 그대로 담겨야 한다"
    # 되돌리기 레시피가 실제로 성립하는지 — 깨끗한 체크아웃에 apply --check
    wt2 = tmp_path / "wt2"
    _sh(r, "worktree", "add", str(wt2), sha)
    _sh(wt2, "apply", "--check", patch)


def test_prune_default_is_five_days(tmp_path, monkeypatch):
    """보존 기간 기본값은 `PRUNE_DAYS`(5일, 이슈 #280 사용자 결정) — 인자 없이
    부르면 6일 전 것은 지우고 4일 전 것은 남긴다."""
    arc = tmp_path / "arc"
    arc.mkdir()
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(arc))
    assert worktree_archive.PRUNE_DAYS == 5
    for name, days in (("old", 6), ("fresh", 4)):
        d = arc / name
        d.mkdir()
        ts = (dt.datetime.now() - dt.timedelta(days=days)).isoformat(
            timespec="seconds")
        (d / "meta.json").write_text(json.dumps({"archived_at": ts}))
    assert worktree_archive.prune() == 1
    assert not (arc / "old").exists()
    assert (arc / "fresh").exists()


def test_find_archive_matches_branch_before_sha(tmp_path, monkeypatch):
    """(브랜치, sha) 둘 다 맞아야 한다 — sha 만 같은 다른 브랜치의 백업은
    남의 것이다(가드와 같은 규칙). 빈 sha 는 절대 맞지 않는다."""
    arc = tmp_path / "arc"
    arc.mkdir()
    monkeypatch.setattr(worktree_archive, "ARCHIVE_DIR", str(arc))
    for name, branch, sha in (("a", "feature", "s1"), ("b", "other", "s1"),
                              ("c", "feature", "s2")):
        (arc / name).mkdir()
        (arc / name / "meta.json").write_text(
            json.dumps({"branch": branch, "sha": sha}))
    (arc / "broken").mkdir()
    (arc / "broken" / "meta.json").write_text("{not json")
    assert worktree_archive.find_archive("feature", "s1") == str(arc / "a")
    assert worktree_archive.find_archive("feature", "s2") == str(arc / "c")
    assert worktree_archive.find_archive("feature", "zzz") is None
    assert worktree_archive.find_archive("feature", "") is None
    assert worktree_archive.find_archive("nobody", "s1") is None


# ── 낡은 index(stale index) 판정(이슈 #2006 판 2) ────────────────────────────
# 머지 큐가 브랜치 ref 를 워크트리 **밖에서** 옮기면 워크트리 HEAD 는 새 커밋인데
# index·작업 파일은 옛 트리다 — `diff HEAD` 가 머지가 들여온 것의 역방향을 staged
# 로 보여 준다. 픽스처는 머지 큐와 같은 꼴로 옮긴다: detached 임시 워크트리에서
# base 를 병합하고 메인 체크아웃에서 `update-ref` 로 브랜치를 그 커밋에 놓는다.

@pytest.fixture
def stale_wt(tmp_path):
    """(repo, wt, T, HEAD) — wt 의 index 가 T 에 멈춘 채 브랜치만 HEAD 로 옮겨졌다."""
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "branch", "feature")
    wt = tmp_path / "wt-feature"
    _sh(r, "worktree", "add", str(wt), "feature")
    (wt / "f.txt").write_text("feature 작업\n")
    _sh(wt, "add", "f.txt"); _sh(wt, "commit", "-m", "feature 작업")
    t = _sh(wt, "rev-parse", "HEAD")
    # base 쪽에 파일 추가·삭제·수정 — 역방향 diff 의 세 꼴이 다 나오게.
    (r / "d.txt").write_text("develop 쪽\n")
    (r / "a.txt").write_text("base 고침\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "develop 쪽")
    temp = tmp_path / "gate"
    _sh(r, "worktree", "add", "--detach", str(temp), t)
    _sh(temp, "merge", "--no-ff", "develop", "-m", "base 선병합")
    merged = _sh(temp, "rev-parse", "HEAD")
    _sh(r, "worktree", "remove", "--force", str(temp))
    _sh(r, "update-ref", "refs/heads/feature", merged)
    return r, wt, t, merged


def _diff_head_rc(wt):
    return subprocess.run(["git", "-C", str(wt), "diff", "HEAD", "--quiet"],
                          capture_output=True, timeout=30).returncode


def test_stale_index_is_named_with_both_shas(stale_wt):
    """(a) 밖에서 옮긴 브랜치 — 사유가 낡은 index 라고 말하고 두 sha 를 싣는다.
    지우지 않는 판정은 그대로라 사유 끝에 `DIRTY_NOTE`(사람이 봐야 한다)가 있다."""
    _r, wt, t, head = stale_wt
    assert _diff_head_rc(wt) == 1, "전제: diff HEAD 가 더럽다고 해야 한다"
    assert _sh(wt, "rev-parse", "HEAD") == head
    assert worktree_archive.stale_index(str(wt)) == (t, head)
    why = worktree_archive.dirty_reason(str(wt))
    assert why.startswith("index 가 낡았다(stale index)"), why
    assert f"{t[:10]} → {head[:10]}" in why
    assert "잃을 것이 없다" in why
    assert f"git -C {wt} reset -q --hard" in why and "편집이 없었으면" in why
    assert why.endswith("사람이 봐야 한다")
    # 120자로 잘리는 tick 보고에도 판정과 두 sha 가 남는다.
    assert f"{t[:10]} → {head[:10]}" in why[:120]


def test_head_at_zero_is_not_the_reflog_value(stale_wt):
    """T 를 `HEAD@{0}` 으로 읽으면 안 되는 까닭의 그물 — git 은 `@{0}` 을 ref 의
    현재 값으로 특례 처리해 HEAD 와 같게 낸다. 그러면 판정이 늘 「HEAD == T」 로
    빠진다."""
    _r, wt, t, head = stale_wt
    assert _sh(wt, "rev-parse", "HEAD@{0}") == head
    assert _sh(wt, "log", "-g", "-1", "--format=%H", "HEAD") == t


def test_genuine_staged_edit_keeps_old_reason(repo_with_worktree):
    """(b) 사람이 stage 한 진짜 변경 — 브랜치는 안 옮겨졌다(HEAD == T)."""
    _r, wt = repo_with_worktree
    _sh(wt, "add", "a.txt")
    assert worktree_archive.stale_index(str(wt)) is None
    assert worktree_archive.dirty_reason(str(wt)) == \
        "미커밋 변경이 있다 — 사람이 봐야 한다"


def test_stale_index_plus_working_edit_keeps_old_reason(stale_wt):
    """(c) 낡은 index 위에 작업 파일 편집이 하나 더 얹혔다 — 잃을 것이 있다."""
    _r, wt, _t, _h = stale_wt
    (wt / "f.txt").write_text("사람이 얹은 편집\n")
    assert worktree_archive.stale_index(str(wt)) is None
    assert worktree_archive.dirty_reason(str(wt)) == \
        "미커밋 변경이 있다 — 사람이 봐야 한다"


def test_stale_index_plus_staged_edit_keeps_old_reason(stale_wt):
    """낡은 index 위에 stage 한 편집 — index 가 T 의 트리와 달라진다."""
    _r, wt, _t, _h = stale_wt
    (wt / "f.txt").write_text("stage 한 편집\n")
    _sh(wt, "add", "f.txt")
    assert worktree_archive.stale_index(str(wt)) is None
    assert worktree_archive.dirty_reason(str(wt)) == \
        "미커밋 변경이 있다 — 사람이 봐야 한다"


def test_stale_index_plus_untracked_keeps_old_reason(stale_wt):
    """untracked 파일은 백업 밖이다 — 낡은 index 라고 말하지 않는다. 심볼릭 링크는
    세지 않는다(`dirty_reason` 과 같은 규칙)."""
    _r, wt, t, head = stale_wt
    os.symlink("/nonexistent-target", wt / "CLAUDE.md")
    assert worktree_archive.stale_index(str(wt)) == (t, head)
    (wt / "scratch.md").write_text("메모\n")
    assert worktree_archive.stale_index(str(wt)) is None
    assert worktree_archive.dirty_reason(str(wt)) == \
        "미커밋 변경이 있다 — 사람이 봐야 한다"


def test_stale_index_needs_t_to_be_ancestor_of_head(stale_wt):
    """브랜치가 T 의 조상이 아닌 곳(되감기·다른 갈래)으로 옮겨졌으면 T 의 내용이
    HEAD 이력에 없을 수 있다 — 낡은 index 라고 말하지 않는다."""
    r, wt, _t, _h = stale_wt
    base = _sh(r, "rev-list", "--max-parents=0", "develop")
    _sh(r, "update-ref", "refs/heads/feature", base)
    assert _diff_head_rc(wt) == 1
    assert worktree_archive.stale_index(str(wt)) is None
    assert worktree_archive.dirty_reason(str(wt)) == \
        "미커밋 변경이 있다 — 사람이 봐야 한다"


def test_stale_index_fails_safe_without_reflog(stale_wt):
    """HEAD reflog 를 못 읽으면(지워졌거나 reflog 를 끈 저장소) 판정 못 함 —
    옛 사유로 물러난다."""
    _r, wt, _t, _h = stale_wt
    log = _sh(wt, "rev-parse", "--path-format=absolute", "--git-path",
              "logs/HEAD")
    os.remove(log)
    assert worktree_archive.stale_index(str(wt)) is None
    assert worktree_archive.dirty_reason(str(wt)) == \
        "미커밋 변경이 있다 — 사람이 봐야 한다"


def test_stale_index_fails_safe_on_git_error(stale_wt, monkeypatch):
    """git 이 타임아웃 등으로 예외를 내도 판정은 None — 옛 사유로."""
    _r, wt, _t, _h = stale_wt
    real = worktree_archive._git

    def boom(cwd, *args):
        if args[:1] == ("log",):
            raise subprocess.TimeoutExpired(cmd="git", timeout=1)
        return real(cwd, *args)
    monkeypatch.setattr(worktree_archive, "_git", boom)
    assert worktree_archive.stale_index(str(wt)) is None
    assert worktree_archive.dirty_reason(str(wt)) == \
        "미커밋 변경이 있다 — 사람이 봐야 한다"


def test_reset_hard_aligns_and_loses_nothing(stale_wt):
    """사유가 권하는 `reset -q --hard` 뒤 워크트리는 깨끗하고, 옛 판(T)은 HEAD 의 조상이라
    잃은 커밋이 없다 — 판정 조건(작업 파일 = index = T)이 지울 미커밋 작업이 없음을 이미 확인했다."""
    _r, wt, t, head = stale_wt
    _sh(wt, "reset", "-q", "--hard")
    assert worktree_archive.dirty_reason(str(wt)) is None
    assert subprocess.run(["git", "-C", str(wt), "merge-base", "--is-ancestor", t, head],
                          timeout=30).returncode == 0


def test_clean_worktree_has_no_reason(stale_wt, tmp_path):
    """(d) 깨끗한 워크트리 — None."""
    r, _wt, _t, _h = stale_wt
    _sh(r, "branch", "clean")
    wt2 = tmp_path / "wt-clean"
    _sh(r, "worktree", "add", str(wt2), "clean")
    assert worktree_archive.stale_index(str(wt2)) is None
    assert worktree_archive.dirty_reason(str(wt2)) is None
