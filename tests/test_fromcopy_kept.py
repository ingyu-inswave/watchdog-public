"""이슈 #20676 판 8 — 사본으로 켰다가 그만둘 때 그사이 새 콘솔이 받은 것이 남나(리뷰 B1 의 Important 2)."""
import pytest

import console_move
import fromcopy
import seat
from test_consolecopy import w  # noqa: F401 — 픽스처다
from test_fromcopy import Boom, die, heard, new, pytestmark  # noqa: F401 — `new` 는 픽스처다


def test_what_came_in_before_giving_up_is_kept_and_told(new, capsys):  # noqa: F811
    new.live["w2"] = heard()
    die(new, "smoke", "after")
    (new.root / "files").mkdir(exist_ok=True)
    (new.root / "files" / "photo").write_text("사진")
    gen = seat._book("sit")["gen"]
    assert console_move.main(["--undo"]) == 0
    kept, out = new.root / "was-seat" / str(gen), capsys.readouterr().out
    assert str(kept) in out and "주의" in out and not (new.root / "move" / "in").exists()
    assert (kept / "home" / "files" / "photo").read_text() == "사진" and (kept / "db" / "tracker.db").exists() and not (kept / "home" / "token").exists()
    assert not list(kept.glob("home/google/*.json"))


def test_a_seat_that_was_left_by_a_broken_move_is_cleared_first(new, capsys):  # noqa: F811
    """옮기다 꺼졌던 PC 가 사본 PC 이고, 그 뒤 옛 관제소가 죽었다."""
    new.live["w2"] = heard()
    book = {"gen": 5, "done": True, "going": True}
    (new.root / "move").mkdir(exist_ok=True)
    seat._write("sit", book)
    assert new.run() == 1 and "--join" in capsys.readouterr().err and seat._book("sit") == book
    seat._write("sit", {**book, "done": False, "going": False})
    calls = []
    new.mp.setitem(seat.VERBS, "rise", lambda ask: calls.append(ask["gen"]) or seat._close("sit") or {"used": False})
    assert new.run() == 0, capsys.readouterr().err
    assert calls == [6]


def test_starting_again_after_a_broken_giving_up_places_everything_again(new, capsys):  # noqa: F811
    new.live["w2"] = heard()
    die(new, "smoke", "after")
    drop = fromcopy._drop
    new.mp.setattr(fromcopy, "_drop", lambda: (_ for _ in ()).throw(Boom()))
    with pytest.raises(Boom):
        console_move.main(["--undo"])
    new.mp.setattr(fromcopy, "_drop", drop)
    new.die = None
    assert new.run() == 0, capsys.readouterr().err
