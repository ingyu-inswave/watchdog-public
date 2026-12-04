"""작업 레포의 비밀 가림 훅(`.githooks/pre-commit`·`pre-push`, 이슈 #2294 판 A 작업 9, spec 3.10).

관제소가 제 레포가 되면 claude-home 의 커밋 훅을 더는 지나지 않는다. 그 보호가 소리 없이 사라지지 않게 관제소
트리가 제 `.githooks/` 를 갖고, 훅은 트리 안 원본 `secret-scrub/scrub.py` 를 부른다. 여기서는 작업 레포 꼴(뿌리에
`secret-scrub/scrub.py` 와 `.githooks/`, `core.hooksPath .githooks`)의 가짜 저장소와 로컬 bare 원격을 tmp 에 만들어
세 가지를 잰다 — 커밋본이 가려진다, 훅을 건너뛴 blob 은 push 가 막는다, `secret-scrub/` 안 견본은 가리지 않는다.

`.githooks/` 는 발행에서 빠지므로(`pubgate.PUBLISH_EXCLUDE`) 공개 레포 클론에서는 건너뛴다. 이 체크아웃의
`core.hooksPath` 는 건드리지 않는다. 가짜 값만 쓰고 견본은 조각을 이어 짓는다(이 파일 자체가 가려지지 않게)."""
import os
import shutil
import subprocess

import pytest

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(WD, ".githooks")
SCRUB = os.path.join(WD, "secret-scrub", "scrub.py")
FAKE = '{"cmd":"ssh' 'pass -pFakePw9x ssh u@h"}\n'

pytestmark = pytest.mark.skipif(not os.path.isdir(HOOKS), reason="관제소 트리에 .githooks/ 가 없다(발행본)")


def _git(repo, *args, home, check=True, extra=None):
    """사용자 전역 git 설정·비밀 값(`~/.claude/.env`)·폰 알림을 피해 tmp HOME 으로 돈다."""
    env = {k: v for k, v in os.environ.items() if k != "SECRET_SCRUB_DISABLE"}
    env.update({"HOME": str(home), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
                "SECRET_SCRUB_NO_ALERT": "1"})
    env.update(extra or {})
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env)
    if check and r.returncode:
        raise AssertionError(f"git {args}: {r.stderr}")
    return r


@pytest.fixture
def work(tmp_path):
    """작업 레포 꼴 가짜 저장소 → (저장소, bare 원격, HOME). 기준 커밋 하나를 원격에 올려 둔다."""
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    remote, repo = tmp_path / "remote.git", tmp_path / "r"
    _git(tmp_path, "init", "-q", "--bare", str(remote), home=home)
    _git(tmp_path, "init", "-q", "-b", "main", str(repo), home=home)
    (repo / "secret-scrub").mkdir()
    shutil.copy(SCRUB, repo / "secret-scrub" / "scrub.py")
    shutil.copytree(HOOKS, repo / ".githooks")
    for k, v in (("core.hooksPath", ".githooks"), ("user.email", "t@t"), ("user.name", "t")):
        _git(repo, "config", k, v, home=home)
    _git(repo, "remote", "add", "origin", str(remote), home=home)
    _git(repo, "add", "-A", home=home)
    _git(repo, "commit", "-qm", "base", home=home)
    _git(repo, "push", "-q", "origin", "main", home=home)
    return repo, remote, home


def _write(repo, rel, text):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _remote_has(remote, home):
    return "FakePw9x" in _git(remote, "log", "-p", "main", home=home).stdout


def test_hooks_are_the_claude_home_shape_calling_the_in_tree_scrub():
    """두 훅이 있고 실행 가능하며, 트리 안 원본(`$ROOT/secret-scrub/scrub.py`)을 같은 인자로 부른다."""
    for name, arg in (("pre-commit", "--staged"), ("pre-push", "--pre-push")):
        p = os.path.join(HOOKS, name)
        assert os.access(p, os.X_OK), f"{name} 이 실행 가능하지 않다"
        body = open(p, encoding="utf-8").read()
        assert 'SCRUB="$ROOT/secret-scrub/scrub.py"' in body
        assert f'"$SCRUB" {arg}' in body


def test_commit_masks_the_committed_blob_and_push_passes(work):
    """가짜 비밀이 든 파일을 커밋하면 커밋본만 가려지고(작업 트리는 그대로) push 는 통과한다."""
    repo, remote, home = work
    _write(repo, "notes/s.jsonl", FAKE)
    _git(repo, "add", "-A", home=home)
    _git(repo, "commit", "-qm", "s", home=home)
    blob = _git(repo, "show", "HEAD:notes/s.jsonl", home=home).stdout
    assert "FakePw9x" not in blob and "REDACTED" in blob
    assert "FakePw9x" in (repo / "notes/s.jsonl").read_text(encoding="utf-8")
    p = _git(repo, "push", "-q", "origin", "main", home=home, check=False)
    assert p.returncode == 0, p.stderr
    assert not _remote_has(remote, home)


def test_push_blocks_a_blob_committed_past_the_hook(work):
    """`--no-verify` 로 가림을 건너뛴 커밋은 push 가 막고, 막힌 이유에 경로가 실린다."""
    repo, remote, home = work
    _write(repo, "notes/t.jsonl", FAKE)
    _git(repo, "add", "-A", home=home)
    _git(repo, "commit", "--no-verify", "-qm", "leak", home=home)
    assert "FakePw9x" in _git(repo, "show", "HEAD:notes/t.jsonl", home=home).stdout   # 전제: 커밋본에 남았다
    p = _git(repo, "push", "-q", "origin", "main", home=home, check=False)
    assert p.returncode != 0
    assert "notes/t.jsonl" in p.stderr
    assert not _remote_has(remote, home)


def test_samples_inside_secret_scrub_are_not_masked(work):
    """작업 레포 자리 `secret-scrub/` 은 자기 디렉터리 면제다 — 견본이 커밋본에서 가려지지 않고 push 도 통과한다."""
    repo, remote, home = work
    _write(repo, "secret-scrub/tests/sample.txt", FAKE)
    _git(repo, "add", "-A", home=home)
    _git(repo, "commit", "-qm", "sample", home=home)
    assert "FakePw9x" in _git(repo, "show", "HEAD:secret-scrub/tests/sample.txt", home=home).stdout
    p = _git(repo, "push", "-q", "origin", "main", home=home, check=False)
    assert p.returncode == 0, p.stderr
