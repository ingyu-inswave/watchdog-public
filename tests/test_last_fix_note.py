"""앞 회차의 것을 말하는 발사문(이슈 #20676 판 7) — 어느 PC 에 뜨든 거기서 볼 수 있는 이름으로 말하고, 없으면 보내고, 못 보내면 그렇게 말하나."""
import contextlib
import json
import re
import shlex
import subprocess

import farside
import gather
import pcmove
import tracker
from test_farside import commit
from test_gather import PC, lab  # noqa: F401
from test_pcmove import ISSUE, left, move  # noqa: F401


# ── 뜨는 자리를 아는 발사문 ─────────────────────────────────────────────────

def carried(move, to):
    """`w2` 의 이슈를 `to` 로 옮긴 때의 장부 — 그 워크트리에는 커밋과 커밋 안 한 변경이 있다."""
    commit(move.at, "커밋\n", "커밋한것.txt")
    (move.at / "안한것.txt").write_text("뜬 내용\n")
    move.dies()
    got = move.carry(to)
    with contextlib.closing(tracker.connect()) as c, c:
        tracker.pc_move_set(c, "w2", ISSUE, done_at="2026-12-20T10:00:00", to_pc=to, head=got["head"], wip=got["wip"], more=json.dumps(
            {**{k: got[k] for k in ("was", "path", "branch", "base", "wip_at")}, "src": "w2"}))
    return got


def seen(cmd, cwd):
    return subprocess.run(shlex.split(cmd), cwd=cwd, capture_output=True, text=True, check=True).stdout


def shows(text):
    return re.findall(r"`(git [^`]+)`", text)


def test_the_note_is_for_the_pc_that_runs_it(move):
    got = carried(move, "")                                         # 관제소 PC 로 옮겼는데
    row = {"id": ISSUE}
    draft = pcmove.moved_note(row)
    assert "이 회차가 거기서 돌면 새로 만들지 말고" in draft
    here = pcmove.note_at(row, "앞" + draft + "뒤", "")
    assert here.startswith("앞") and here.endswith("뒤") and ". 새로 만들지 말고 거기서 잇는다" in here and "에는 없다" not in here
    there = pcmove.note_at(row, "앞" + draft, PC)                    # 사람이 작업자를 골랐다
    assert "새로 만들지 말고" not in there and "펴 두었다" not in there and f"이 회차가 도는 {PC} 에는 없다" in there and got["path"] in there
    cmds = shows(there)
    assert len(cmds) == 2 and "커밋\n" in seen(cmds[0], move.lab.far) and "뜬 내용" in seen(cmds[1], move.lab.far)
    assert pcmove.note_at(row, "사람이 고친 글", PC) == "사람이 고친 글"


def test_the_hub_reads_what_was_moved_to_a_worker(move):
    carried(move, PC)
    text = pcmove.note_at({"id": ISSUE}, pcmove.moved_note({"id": ISSUE}), "")
    assert "관제소 PC 에는 없다" in text and "펴 두었다" not in text
    assert "뜬 내용" in seen(shows(text)[-1], "/") and "뜬 내용" not in seen(shows(text)[0], "/")


def test_what_could_not_be_sent_is_said(move, monkeypatch):
    carried(move, "")
    draft = pcmove.moved_note({"id": ISSUE})
    monkeypatch.setattr(gather, "push", lambda *a, **k: (_ for _ in ()).throw(farside.Away("창구가 안 열린다")))
    text = pcmove.note_at({"id": ISSUE}, draft, PC)
    assert "못 보냈다(창구가 안 열린다)" in text and "여기서는 안 보인다" in text and shows(text) == []


# ── 뺀 PC 에 남긴 변경 ──────────────────────────────────────────────────────

def test_what_a_removed_pc_left_goes_to_the_worker_that_runs_the_round(move):
    (move.at / "남긴것.txt").write_text("뜬 내용\n")
    move.dies()
    draft, row = left(move), {"id": ISSUE}
    assert "거기에는 없을 수 있다" in draft
    hub = pcmove.note_at(row, draft, "")
    assert "이 PC 의 저장소에 `refs/wip/w2/" in hub and "없을 수 있다" not in hub and "뜬 내용" in seen(shows(hub)[0], "/")
    far = pcmove.note_at(row, draft, PC)
    assert "`refs/pc/w2/wip/" in far and "refs/wip/" not in far and "뜬 내용" in seen(shows(far)[0], move.lab.far)
    assert pcmove.note_at(row, draft, PC) == far                    # 못 뜬 뒤 다시 띄워도 같다


def test_a_failed_transfer_does_not_stop_the_launch(move, monkeypatch):
    (move.at / "남긴것.txt").write_text("뜬 내용\n")
    move.dies()
    draft, row = left(move), {"id": ISSUE}
    monkeypatch.setattr(gather, "push", lambda *a, **k: (_ for _ in ()).throw(farside.Failed("자리가 없다")))
    text = pcmove.note_at(row, draft, PC)
    assert "`refs/wip/w2/" in text and "못 보냈다(자리가 없다)" in text and shows(text) == []
    monkeypatch.setattr(gather, "push", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("모르는 일")))
    assert pcmove.note_at(row, draft, PC) == draft                  # 절이 자리를 안 가린 채 간다
    monkeypatch.setattr(gather, "push", lambda *a, **k: {})
    assert "못 보냈다(까닭을 모른다)" in pcmove.note_at(row, draft, PC)
