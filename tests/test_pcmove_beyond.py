"""돌아온 PC 의 옛 자리를 옮길 때 쓴 것과 견준다 — 진짜 git(이슈 #20676 판 7)."""
import json

import pytest

import gather
import pcmove
from test_farside import git
from test_gather import lab  # noqa: F401
from test_pcmove import BRANCH, ISSUE, mess, move, sha  # noqa: F401 — 픽스처


def pcmove_row(conn, to):
    conn.execute("INSERT INTO pc_move(pc, issue_id, to_pc, done_at, back_at) VALUES ('w2', ?, ?, 't', 't')", (ISSUE, to))


def test_only_what_was_done_after_the_move_is_told(move, monkeypatch):  # noqa: F811
    mess(move)
    move.dies()
    got = move.carry()
    monkeypatch.setattr(pcmove.gather, "pull", lambda key, pc: None)
    m = {"id": 1, "pc": "w2", "issue_id": ISSUE, "head": got["head"], "wip": got["wip"], "more": json.dumps(got)}
    with move.conn:
        pcmove_row(move.conn, "w1")
    assert pcmove._beyond(move.conn, m) == []
    move.dies()                                   # 같은 것을 다시 떴다
    assert pcmove._beyond(move.conn, m) == []
    (move.at / "더 한 것.txt").write_text("끊긴 사이")
    move.dies()
    ((key, ref, said),) = pcmove._beyond(move.conn, m)
    assert key == "edge" and ref.startswith("refs/wip/w2/") and "커밋 안 한 변경" in said
    git(move.at, "add", "-A")
    git(move.at, "commit", "-qm", "끊긴 사이의 커밋")
    move.dies()
    refs = [r for _k, r, _t in pcmove._beyond(move.conn, m)]
    assert any(r.startswith("refs/pc/w2/heads/") for r in refs)
    top = sha(move.at)
    assert top[:12] in pcmove._beyond(move.conn, m)[0][2]
    pcmove_row(move.conn, "w2")
    assert pcmove._beyond(move.conn, m) == []           # 이슈가 그 PC 로 다시 갔으면 지금 하는 일이다


def _moved(move, got):
    with move.conn:
        move.conn.execute("INSERT INTO pc_move(pc, issue_id, to_pc, done_at, back_at) VALUES ('w2', ?, 'w1', 't', 't')", (ISSUE,))
    return {"id": 1, "pc": "w2", "issue_id": ISSUE, "head": got["head"], "wip": got["wip"], "more": json.dumps(got)}


def test_a_commit_without_a_branch_is_not_the_same(move):  # noqa: F811
    """rebase 하던 중에 끊긴 워크트리는 브랜치가 없다. 끊긴 사이의 커밋은 워크트리 목록의 끝에만 보인다."""
    git(move.at, "checkout", "-q", "--detach")
    (move.at / "a").write_text("1")
    git(move.at, "add", "a")
    git(move.at, "commit", "-qm", "하나")
    (move.at / "b").write_text("1")
    move.dies()
    m = _moved(move, move.carry())
    move.mp.setattr(pcmove.gather, "pull", lambda key, pc: None)
    assert pcmove._beyond(move.conn, m) == []
    git(move.at, "add", "b")
    git(move.at, "commit", "-qm", "끊긴 사이")
    move.dies()
    assert any("브랜치 없이 한 커밋" in t for _k, _r, t in pcmove._beyond(move.conn, m))


def test_a_place_that_could_not_be_read_is_not_the_same(move):  # noqa: F811
    move.dies()
    m = _moved(move, move.carry())
    move.mp.setattr(pcmove.gather, "pull", lambda key, pc: None)
    real = pcmove._trees
    move.mp.setattr(pcmove, "_trees", lambda *a: (real(*a)[0], ["저장소 x 의 목록을 못 읽었다"]))
    with pytest.raises(pcmove.NotMoved, match="못 읽었다"):
        pcmove._beyond(move.conn, m)


@pytest.mark.parametrize("to", ["", "w1"])
def test_a_branch_is_given_back_when_nothing_was_moved(move, to):  # noqa: F811
    """운반이 끝난 뒤 옛 PC 가 돌아왔다. 거기서 한 다음 커밋이 관제소의 refs/heads 에 닿는다."""
    (move.at / "a").write_text("1")
    git(move.at, "add", "a")
    git(move.at, "commit", "-qm", "하나")
    move.dies()
    hub = move.lab.hub
    git(hub, "update-ref", "refs/heads/" + BRANCH, sha(move.at))
    git(hub, "update-ref", f"refs/pc/{to}/shown/" + BRANCH if to else "refs/heads/zz", sha(move.at))      # `hand_over` 가 끝난 꼴
    pcmove._give_back(move.conn, ISSUE, "w2", to)
    (move.at / "a").write_text("2")
    git(move.at, "commit", "-qam", "둘")
    move.dies()
    move.mp.setattr(gather, "_standing", lambda *a: {BRANCH})
    gather._show(gather._repo("edge"), "edge", "w2")
    assert sha(hub, "refs/heads/" + BRANCH) == sha(move.at)
