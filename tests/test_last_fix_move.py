"""옮기기의 남은 고침(이슈 #20676 판 7) — 고르기의 눌린 단추, 벌마다의 유닛, 지금 옮기기, 남은 로그인."""
import time

import pytest

import batch
import pclink
import pclost_view
import pcmove
import sessguard
import tracker
import wdhome
from test_pcleave import A, B, alive, conn, far_row, local, new, ready, site, told, two, wd  # noqa: F401
from test_pcmove_facts import worker_known  # noqa: F401
from test_pcmove_fixed import die, scene  # noqa: F401
from test_pcmove_go import lab, leaving  # noqa: F401
from test_pcmove_mark import cut, link, lost  # noqa: F401


# ── 고르기의 단추 ───────────────────────────────────────────────────────────

def press(conn, iid, choice, met="m1"):
    return pclost_view.handle({"pc": "w1", "issue": str(iid), "choice": choice, "met": met}, token="t", by="나", now=time.time())[0]


@pytest.mark.parametrize("where", ["PC", "이슈"])
def test_the_pressed_move_button_can_be_pressed_again(lab, conn, lost, where):  # noqa: F811
    """「꺼졌다, 옮긴다」 뒤에는 「옮긴다」가 물음 없이 눌린 꼴이다. 다시 눌러도 받고, 꺼진 것을 봤다는 말은 남는다."""
    cut("w1", far_row(A, status="busy", kind="interactive"))
    link("w1", met="m1", back="b1")
    at = 0 if where == "PC" else lost
    assert press(conn, at, "move") == press(conn, lost, "move") == pclost_view.ASK_FIRST
    assert press(conn, at, "move-seen") == ""

    def now():
        f = pcmove.facts(conn, time.time())["w1"]
        return f, f["issues"][lost]
    for iid in ((0, lost) if where == "PC" else (lost,)):
        assert press(conn, iid, "move") == ""
        f, x = now()
        assert pcmove._word(x["choice"], x["pc_choice"]) == pcmove.SEEN_OFF and pcmove.verdict(x)[0] == pcmove.MOVING
        assert pclost_view.plan("w1", lost, x, time.time())["on"] == "move"
    assert (f["pc_choice"] if where == "PC" else x["choice"]) == pcmove.SEEN_OFF
    assert "형편이 바뀌었다" in press(conn, at, "move", met="m0")
    assert press(conn, lost, "wait") == "" and press(conn, lost, "move") == pclost_view.ASK_FIRST     # 그 뒤에 「기다린다」를 고른 이슈는 다시 묻는다


# ── 긴 걸음의 유닛 ──────────────────────────────────────────────────────────

def test_each_install_moves_in_its_own_unit(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(pclink, "_call", lambda argv, *a, **k: ran.append(argv) or (0, "", ""))
    monkeypatch.setattr(wdhome, "in_pytest", lambda: False)
    monkeypatch.setattr(wdhome, "is_default", lambda: True)
    pcmove.kick()
    monkeypatch.setattr(wdhome, "is_default", lambda: False)
    for d in ("a", "b"):
        monkeypatch.setattr(wdhome, "root", lambda d=d: str(tmp_path / d))
        pcmove.kick()
    names = [next(x for x in argv if x.startswith("--unit=")) for argv in ran]
    assert names[0] == "--unit=watchdog-pc-move" and len(set(names)) == 3 and all(x.startswith(names[0]) for x in names)


# ── 조각에 도는 세션 ────────────────────────────────────────────────────────

@pytest.fixture
def idea(conn, lost):  # noqa: F811
    """띄운 뒤 승격을 못 적은 조각 — 세션은 돈다(`inbox.handle_launch`)."""
    conn.execute("UPDATE issue SET kind='idea' WHERE id=?", (lost,))
    conn.commit()
    return lost


def test_a_session_of_a_fragment_is_moved_too(scene, conn, idea):  # noqa: F811
    scene.upto_carry()
    assert pcmove.leave_all(conn, "w1") == "" and scene.ran == [("w1", "stop"), ("w2", "launch")]


def test_a_fragment_of_a_lost_pc_moves_as_its_box_says(lab, conn, idea):  # noqa: F811
    cut("w1", far_row(A, status="busy"))
    assert pcmove.verdict(pcmove.facts(conn, time.time())["w1"]["issues"][idea])[0] == pcmove.MOVING
    lab.go()
    assert lab.launched == [(idea, "w2")]


def test_a_moved_fragment_that_could_not_start_is_told(lab, conn, idea, told, monkeypatch):  # noqa: F811
    monkeypatch.setattr(batch, "_launch_parked", lambda *a, **k: "launch-failed: 로그인이 풀렸다")
    cut("w1", far_row(A, status="busy"))
    lab.go()
    assert [(m["issue_id"], why) for m, why, _said in pcmove._unstarted(conn)] == [(idea, "launch-failed: 로그인이 풀렸다")]
