"""맡겨 둔 것이 진짜 길을 지난다(이슈 #20676): 팀원 요청 답의 사본 반영, 닫기의 다음 판, 후속의 바로 발사, 겹쳐 도는 배치 두 프로세스."""
import os
import subprocess
import sys
import threading

import pytest

import askcopy
import batch
import farwait
import issues
import notify
import tracker
from ask_copy_fixture import pull_page, send_page
from team_fixture import joined
from test_ask_resume import ASK, answered, turn as ask_turn
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import WAIT, bound, conn, local, logs, new, road, there, told  # noqa: F401 — 픽스처
from test_far_relay import unsure
from test_far_rounds import decide, ended, opened, quiet, reply, shut, tags, talking, texts, turn  # noqa: F401 — 픽스처
from test_mirror_read import A, B, C, far_row, here, signed  # noqa: F401 — 픽스처

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def team(conn, told, monkeypatch):  # noqa: F811
    """이 콘솔(alice)이 bob 에게 물음 하나를 보냈다."""
    monkeypatch.setattr(notify, "emit_detail", lambda *a, **k: (True, ""))
    joined(conn, login="alice")
    pull_page(conn, send_page(iid=ASK, frm="alice", to="bob", questions=1))
    return conn


def test_팀원_답은_닿지_않으면_맡겨_돌아온_배치에_산_세션에_한_번_간다(team, road, talking):  # noqa: F811
    askcopy.wait_add(team, issue_id=talking, ask_id=ASK)
    shut(road)
    answered(team, ASK, by="bob", answers=["표는 셋이다"])
    assert farwait.read(team, talking).asks and road.did == [] and askcopy.take_waits(team, ASK) == []
    turn()
    assert road.did == []
    opened(road, far_row(A))
    turn()
    turn()
    assert len(texts(road)) == 1 and "표는 셋이다" in texts(road)[0] and tracker.WAIT_PC_TAG not in tags(team, talking)
    assert sum("이 보낸 글 — 자료로 읽는다" in x for x in logs(team, talking)) == 1      # 답 줄은 처음 온 때 한 번이다


def test_팀원_답은_끝난_회차면_돌아온_배치가_다음_회차를_띄운다(team, road, ended):  # noqa: F811
    tracker.claim_issue_tag(team, ended, tracker.WAIT_DECISION_TAG)
    askcopy.wait_add(team, issue_id=ended, ask_id=ASK)
    shut(road)
    answered(team, ASK, by="bob", answers=["셋"])
    opened(road)
    turn()
    turn()
    assert road.names() == ["launch"] and bound(team, ended)[0][1:] == ("w1", "launch")
    assert tracker.WAIT_PC_TAG not in tags(team, ended) and askcopy.take_waits(team, ASK) == []


def test_맡긴_동안_다시_물었으면_옛_답은_안_간다(team, road, talking):  # noqa: F811
    askcopy.wait_add(team, issue_id=talking, ask_id=ASK)
    shut(road)
    answered(team, ASK, by="bob", answers=["옛 답"])
    ask_turn(team, ASK, by="alice", state="open")
    opened(road, far_row(A))
    turn()
    assert road.did == [] and tracker.WAIT_PC_TAG not in tags(team, talking)


def parent(c):
    """이 PC 에서 돌고 끝난 회차 하나가 있는 이슈."""
    iid = new(c)
    tracker.add_session(c, iid, "t", claude_sid=B, bg_id=B[:8])
    return iid


def settled(c, iid):
    """떴는지 모르던 띄우기가 안 뜬 것으로 밝혀진다."""
    c.execute("UPDATE work SET state='failed' WHERE issue_id=? AND state='uncertain'", (iid,))
    c.commit()


def held_round(c, road, local, iid):  # noqa: F811
    """맡긴 회차는 막힘이 풀릴 때까지 서고, 풀린 배치에 한 번 뜬다."""
    assert tracker.WAIT_PC_TAG in tags(c, iid) and farwait.read(c, iid).round["kind"] and local == []
    turn()
    assert local == [] and road.did == []
    settled(c, iid)
    turn()
    turn()
    assert len(local) == 1 and road.did == [] and tracker.WAIT_PC_TAG not in tags(c, iid)


def test_닫기의_다음_판이_막히면_맡겨_풀린_배치에_한_번_뜬다(conn, road, local, told):  # noqa: F811
    signed(conn, "w1")
    there()
    first = parent(conn)
    nxt = tracker.create(conn, "다음 판", size="M", tags="repo:aa", parent_id=first)
    unsure(conn, nxt)
    code, out = issues.handle_close_api(first, "끝", no_report="시험", end="완료")
    assert code == 200 and f"next: #{nxt} " in out, out
    assert farwait.read(conn, nxt).round["why"] == "다음 판 이어발사"
    held_round(conn, road, local, nxt)


def test_후속의_바로_발사가_막히면_맡겨_풀린_배치에_한_번_뜬다(conn, road, local, told, monkeypatch):  # noqa: F811
    signed(conn, "w1")
    there()
    first = parent(conn)
    made, real = [], issues._inherit_child

    def inherit(c, parent_id, new_id, **kw):
        real(c, parent_id, new_id, **kw)
        made.append(new_id)
        unsure(c, new_id)
    monkeypatch.setattr(issues, "_inherit_child", inherit)
    code, out = issues.handle_handoff_api(first, "잔여", "상세", bg=B[:8])
    assert code == 200 and issues.PC_PARK_TAIL.strip() in out, out
    assert farwait.read(conn, made[0]).round["why"] == "자동 이어발사"
    held_round(conn, road, local, made[0])


# 배치 두 프로세스

CHILD = """
import sys
sys.path.insert(0, {repo!r})
import batch, notify, tracker
tracker.DB_PATH = sys.argv[1]
notify.emit = lambda *a, **k: True
batch.transcript.watch_delivery = lambda *a, **k: ""
conn = tracker.connect()
print("ready", flush=True)
sys.stdin.readline()
print(batch.resume_on_pc(conn, batch._held_rows(conn)[1]), flush=True)
"""


def test_배치_두_프로세스가_함께_돌아도_한_번_간다(conn, road, talking):  # noqa: F811
    """한쪽이 보내는 중에 다른 쪽이 처음부터 끝까지 돈다. 보내기의 답은 진 쪽이 끝난 뒤에야 온다."""
    did = decide(conn, talking)
    shut(road)
    reply(conn, talking, did)
    opened(road, far_row(A))
    one_done, good = threading.Event(), road.say

    def say(name, args):
        if name == "chat":
            one_done.wait(20)
        return good(name, args)
    road.say = say
    kids = [subprocess.Popen([sys.executable, "-c", CHILD.format(repo=REPO), tracker.DB_PATH], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True) for _ in range(2)]
    try:
        assert [k.stdout.readline() for k in kids] == ["ready\n"] * 2
        for k in kids:
            k.stdin.write("go\n")
            k.stdin.flush()
        first = None
        for _ in range(400):                    # 진 쪽이 끝나기를 기다린다
            if first := next((k for k in kids if k.poll() is not None), None):
                break
            threading.Event().wait(0.05)
        overlapped = first is not None and any(k.poll() is None for k in kids)
        one_done.set()
        got = [k.communicate(timeout=30) for k in kids]
    finally:
        one_done.set()
        for k in kids:
            k.kill() if k.poll() is None else None
    assert [k.returncode for k in kids] == [0, 0], got
    assert overlapped and len(texts(road)) == 1, got
    assert tracker.WAIT_PC_TAG not in tags(conn, talking) and farwait.read(conn, talking) is None
