"""이슈 #20676 판 4 — push 는 깨우는 사건을 한 번에 쓴다. 그 순간 다른 PC 가 막으면 회차를 맡긴다. 도우미는 `test_far_rounds` 다."""
import json
import subprocess
import time

import pytest

import batch
import config
import coord
import dispatch
import farwait
import issues
import sessguard
import tracker
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import OUT, WAIT, ago, bound, conn, cut, local, logs, new, old, road, settle, there, told  # noqa: F401 — 픽스처
from test_far_rounds import A, before, decide, ended, opened, quiet, reply, shut, tags, turn  # noqa: F401 — 픽스처
from test_mirror_read import signed


@pytest.fixture
def pushed(conn, road, monkeypatch):  # noqa: F811
    """push 를 기다리는, w1 에서 돌던 이슈와 `push(끝)`."""
    signed(conn, "w1")
    iid = old(conn, new(conn))
    tracker.update(conn, iid, owner="claude")
    tracker.add_issue_tag(conn, iid, "wait:push")
    there()

    def push(n):
        return batch.resume_on_push(tip=f"{n:040d}", repo="aa")
    push(0)                         # 첫 번은 기준선만 잡는다
    return iid, push


@pytest.mark.parametrize("when", ["고르기 전", "고른 뒤"])
def test_push_에_닿지_않던_이슈는_PC_가_돌아온_배치에_한_번_뜬다(conn, road, pushed, when):  # noqa: F811
    iid, push = pushed
    if when == "고르기 전":
        shut(road)
    else:
        road.say = lambda name, args: ("refused", {"code": "away", "reason": "준비"})
    push(1)
    assert {"wait:push", tracker.WAIT_PC_TAG} <= set(tags(conn, iid)) and batch._push_fail_streak(conn, iid) == 0
    assert any(x.startswith("[push 재개 보류]") and x.endswith(issues.PC_PARK_TAIL) for x in logs(conn, iid)), logs(conn, iid)
    assert push(1) == (0, "")
    before(conn, iid)
    opened(road)
    road.did.clear()
    road.say = lambda name, args: ("done", OUT)
    turn()
    assert bound(conn, iid)[0] == (A[:8], "w1", "launch") and not {"wait:push", tracker.WAIT_PC_TAG} & set(tags(conn, iid))
    opened(road)
    turn()
    push(2)
    assert road.names() == ["launch"]


@pytest.fixture
def merged(conn, pushed, tmp_path, monkeypatch):  # noqa: F811
    """`aa` 를 진짜 git 저장소로 두고 `merged(실렸나)` — 그 이슈의 머지 커밋이 `origin/main` 에 있거나 곁가지에만 있다."""
    def git(*args):
        return subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                              capture_output=True, text=True, check=True).stdout.strip()

    def put(carried):
        git("init", "-q", "-b", "main")
        git("commit", "-q", "--allow-empty", "-m", "바닥")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        git("commit", "-q", "--allow-empty", "-m", "내 머지")
        if carried:
            git("update-ref", "refs/remotes/origin/main", "HEAD")
        monkeypatch.setitem(config.MERGE_REPOS, "aa", dict(config.MERGE_REPOS["edge"], label="aa", path=str(tmp_path), base="main"))
        rid = tracker.merge_req_create(conn, pushed[0], "i1-x", "초록", repo="aa")
        tracker.merge_req_mark(conn, rid, "merged", git("rev-parse", "HEAD"))
    return put


@pytest.mark.parametrize("carried", [True, False])
def test_제_머지를_실은_push_만_맡긴다(conn, road, pushed, merged, carried):  # noqa: F811
    iid, push = pushed
    merged(carried)
    shut(road)
    push(1)
    assert "wait:push" in tags(conn, iid) and (tracker.WAIT_PC_TAG in tags(conn, iid)) is carried
    assert any(x.startswith("[push 재개 보류]") and x.endswith(issues.PC_PARK_TAIL) is carried for x in logs(conn, iid)), logs(conn, iid)
    if carried:
        before(conn, iid)
    opened(road)
    road.did.clear()
    road.say = lambda name, args: ("done", OUT)
    turn()
    assert road.names() == ["launch"] * carried and ("wait:push" in tags(conn, iid)) is not carried


def test_다음_push_가_먼저_띄우면_맡긴_것은_걷힌다(conn, road, pushed):  # noqa: F811
    iid, push = pushed
    shut(road)
    push(1)
    push(2)
    before(conn, iid)
    opened(road)
    push(3)
    assert bound(conn, iid)[0] == (A[:8], "w1", "launch") and farwait.read(conn, iid) is None and tracker.WAIT_PC_TAG not in tags(conn, iid)


def test_기다려도_안_풀리는_까닭과_보류는_push_가_안_맡긴다(conn, road, pushed):  # noqa: F811
    iid, push = pushed
    tracker.update(conn, iid, state="hold")
    push(1)
    assert tracker.WAIT_PC_TAG not in tags(conn, iid) and "wait:push" in tags(conn, iid)


def test_조정자_때문에_막힌_push_도_실패로_안_세고_맡긴다(conn, road, pushed, monkeypatch):  # noqa: F811
    iid, push = pushed
    monkeypatch.setattr(coord, "is_coord", lambda row: row is not None and row["id"] == iid)
    monkeypatch.setattr(coord, "slot_pc", lambda c: "w1")
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: f"launch-blocked: {sessguard.wait_why('w1')}")
    push(1)
    assert farwait.read(conn, iid).round["why"] == "push 재개" and batch._push_fail_streak(conn, iid) == 0


# ── 모름이 적힌 뒤 맡기기 전에 정산이 끝낸 것 ─────────────────────────────────

def between(conn, road, monkeypatch, owner, name):  # noqa: F811
    """답 없이 끊긴 띄우기를, `owner.name` 이 돌아온 직후 5분 점검이 뜬 것으로 끝낸다. 그 세션은 곧 끝난다."""
    real, seen = getattr(owner, name), []
    road.say = lambda n, args: None

    def then(c, iid, *a, **k):
        got = real(c, iid, *a, **k)
        if not seen:
            r = conn.execute("SELECT id, payload FROM work WHERE kind='launch' ORDER BY id DESC LIMIT 1").fetchone()
            seen.append(r["id"])
            road.book[dispatch.ask_of(r["id"], json.loads(r["payload"]))] = ("done", OUT)
            settle(conn)
            assert bound(conn, iid)[0] == (A[:8], "w1", "launch")
            time.sleep(1.1)             # 띄우기 시작한 때와 맡긴 때가 같은 초에 안 서게
        return got
    monkeypatch.setattr(owner, name, then)


def test_맡기기_전에_뜬_것으로_밝혀진_회차는_또_안_뜬다(conn, road, pushed, monkeypatch):  # noqa: F811
    iid, push = pushed
    between(conn, road, monkeypatch, issues, "_auto_launch")
    push(1)
    assert farwait.read(conn, iid).round
    ago(conn, conn.execute("SELECT MAX(id) FROM work WHERE kind='launch'").fetchone()[0], 60)       # 산 목록에 설 15초가 지났다
    opened(road)
    turn()
    assert road.names() == ["launch"] and farwait.read(conn, iid) is None and tracker.WAIT_PC_TAG not in tags(conn, iid)


def test_맡기기_전에_뜬_것으로_밝혀진_회차가_읽은_답도_또_안_띄운다(conn, road, ended, monkeypatch):  # noqa: F811
    between(conn, road, monkeypatch, batch, "_launch_round")
    reply(conn, ended, decide(conn, ended))
    assert farwait.read(conn, ended).dids
    ago(conn, conn.execute("SELECT MAX(id) FROM work WHERE kind='launch'").fetchone()[0], 60)       # 산 목록에 설 15초가 지났다
    opened(road)
    turn()
    assert road.names() == ["launch"] and farwait.read(conn, ended) is None
    assert not {tracker.WAIT_PC_TAG, tracker.WAIT_DECISION_TAG} & set(tags(conn, ended))


def test_정산된_회차가_끝난_뒤에_맡긴_회차는_뜬다(conn, road):  # noqa: F811
    iid = old(conn, new(conn))
    there()
    cut(conn, road, iid)
    road.book[dispatch.ask_of(*[(r["id"], json.loads(r["payload"])) for r in conn.execute("SELECT id, payload FROM work")][-1])] = ("done", OUT)
    settle(conn)
    conn.execute("UPDATE work SET created='2026-12-24T00:00:00'")
    conn.execute("UPDATE work SET updated='2026-12-24T00:00:00'")
    conn.execute("UPDATE issue_session SET created='2026-12-24T00:00:00' WHERE bg_id=?", (A[:8],))
    conn.commit()
    assert issues._park_pc(conn, iid, WAIT, {}, why="합격선 안 이어달리기", kind=issues.ROUND_NEXT)
    before(conn, iid)
    road.did.clear()
    road.say = lambda name, args: ("done", OUT)
    turn()
    assert road.names() == ["launch"]
