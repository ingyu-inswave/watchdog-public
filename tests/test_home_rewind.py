"""집이던 PC 의 기준 브랜치를 새 집에 맞춘다(이슈 #20676 판 7) — 남겨 둔 끝일 때만 되감고, 사람의 것은 안 잃는다."""
import os

import pytest

import errand
import gather
import merge_worker
import owner
from test_farside import commit, git
from test_gather import PC, lab  # noqa: F401 — 픽스처


@pytest.fixture
def two(lab):  # noqa: F811
    """집이던 작업자에만 있는 끝 `old` 와 새 집의 끝 `new`."""
    lab.old = commit(lab.far, "옛 집의 착지", name="old")
    git(lab.far, "checkout", "-q", "--detach", lab.first)
    lab.new = commit(lab.far, "새 집의 착지", name="new")
    git(lab.far, "checkout", "-q", "main")
    return lab


def tip(lab):  # noqa: F811
    return lab.ref("refs/heads/main", lab.far)


def test_the_kept_end_is_rewound_and_only_with_back(two):
    assert "집에 없는 커밋이 1개" in gather.follow_base(str(two.far), "main", two.new) and tip(two) == two.old
    assert gather.follow_base(str(two.far), "main", two.new, two.old) == "" and tip(two) == two.new
    assert (two.far / "new").exists() and not (two.far / "old").exists()
    assert gather.follow_base(str(two.far), "main", two.new, two.old) == "", "두 번 불러도 같다"


@pytest.mark.parametrize("what", ["moved", "dirty", "merging", "in-the-way"])
def test_what_a_person_did_there_is_not_touched(two, what):
    if what == "moved":
        want = commit(two.far, "사람의 커밋", name="mine")
    elif what == "dirty":
        (two.far / "old").write_text("고친 것")
        want = two.old
    elif what == "merging":
        (two.far / ".git" / "MERGE_HEAD").write_text(two.new + "\n")
        want = two.old
    else:
        (two.far / "new").write_text("추적 안 하는 것")
        want = two.old
    assert gather.follow_base(str(two.far), "main", two.new, two.old) and tip(two) == want
    if what == "dirty":
        assert (two.far / "old").read_text() == "고친 것"
    if what == "in-the-way":
        assert (two.far / "new").read_text() == "추적 안 하는 것"


def test_a_file_git_ignores_is_not_overwritten(two):
    """`reset --keep` 은 무시되는 파일을 말없이 덮는다."""
    (two.far / ".git" / "info").mkdir(exist_ok=True)
    (two.far / ".git" / "info" / "exclude").write_text("new\n")
    (two.far / "new").write_text("사람의 비밀값")
    assert "new" in gather.follow_base(str(two.far), "main", two.new, two.old)
    assert (two.far / "new").read_text() == "사람의 비밀값" and tip(two) == two.old
    (two.far / "new").unlink()
    assert gather.follow_base(str(two.far), "main", two.new, two.old) == "" and tip(two) == two.new


def test_a_commit_made_while_rewinding_comes_back(two, monkeypatch):
    git_, mine = gather._git, []

    def late(top, *args, **kw):
        if args[:3] == ("reset", "-q", "--keep") and not mine:
            mine.append(commit(two.far, "그사이의 커밋", name="mine"))
        return git_(top, *args, **kw)
    monkeypatch.setattr(gather, "_git", late)
    assert "그사이" in gather.follow_base(str(two.far), "main", two.new, two.old) and tip(two) == mine[0]


def test_a_branch_nobody_has_open_is_rewound_too(two):
    git(two.far, "checkout", "-q", "--detach")
    assert gather.follow_base(str(two.far), "main", two.new, two.old) == "" and tip(two) == two.new


def test_the_errand_waits_for_the_old_worker_and_for_the_news(two, monkeypatch):
    monkeypatch.setattr(owner, "pc_name", lambda: PC)
    ask = {"repo": "edge", "sha": two.new, "back": two.old}
    errand.TABLE["base"].check(ask)
    with monkeypatch.context() as m:
        m.setattr(gather, "rows", lambda: {"edge": gather.Repo(str(two.far), "main", PC, True)})
        assert "집으로 안다" in errand._base(ask)[1]["why"]
    monkeypatch.setattr(gather, "rows", lambda: {"edge": gather.Repo(str(two.far), "main", "w2", True)})
    monkeypatch.setattr(errand.farside, "repo_path", lambda key: str(two.far))
    lock = merge_worker.acquire_lock("edge")
    assert "옛 머지" in errand._base(ask)[1]["why"] and tip(two) == two.old
    lock.close()
    assert errand._base(ask) == ("done", {"why": ""}) and tip(two) == two.new
    lock = merge_worker.acquire_lock("edge")
    assert lock, "잠금을 놓았다"
    lock.close()
    os.stat(two.far / "new")
