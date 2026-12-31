"""되돌려 둔 동안 고친 화자 이름을 다시 합칠 때 데려온다(`join._follow_names`, 이슈 #20811 설계 4.4).

회의와 사람은 모두 지어낸 것이다. 음성지문 갤러리는 `tmp_path` 의 것이다."""
import json
import os
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import console  # noqa: E402,F401 — 켜진 플러그인을 싣는다
import join  # noqa: E402
import joinfile  # noqa: E402
import meetings  # noqa: E402
from test_join import _quiet, finish_tidy, other_two, path, two  # noqa: E402,F401

OFF = 47 * 60           # 둘째 녹음의 자리(`two` 의 첫 녹음이 47분이다)


@pytest.fixture(autouse=True)
def gallery(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "gallery.json"))


def counts():
    try:
        with open(meetings.SPEAKER_GALLERY, encoding="utf-8") as f:
            return {name: r["n"] for name, r in json.load(f).items()}
    except OSError:
        return {}


def voice(cid, turns, **more):
    return {"cid": cid, "minutes": round(sum(e - s for s, e in turns) / 60, 1), "name": None, "registered": False, "score": 0,
            "suspect_merge": False, "emb": [1.0, float(cid)], "clips": [], "quotes": [], "turns": turns, **more}


def speakers(mid, *clusters, **more):
    with open(path(mid, "speakers.json"), "w", encoding="utf-8") as f:
        json.dump({"status": "ok", "clusters": list(clusters), **more}, f)


def call(mid, cid, name):
    assert meetings.handle_name_speaker(mid, {"name": [name], "cid": [str(cid)]})[0] == 302


def says(mid):
    return {c["cid"]: (c["name"], c.get("from")) for c in meetings.load_speakers(mid)["clusters"]}


@pytest.fixture
def named(two):
    """첫 녹음에 가온(0)과 이름 없는 사람(1), 둘째에도 가온(1)과 이름 없는 사람(0). 합친 것의 0 은 두 가온이다."""
    a, b = two
    speakers(a, voice(0, [[0, 60]]), voice(1, [[60, 100]]))
    speakers(b, voice(0, [[0, 50]]), voice(1, [[50, 90]]))
    call(a, 0, "가온")
    call(b, 1, "가온")
    mid = join.make(two)
    finish_tidy(mid)
    speakers(mid, voice(0, [[0, 60], [OFF + 50, OFF + 90]], name="가온", **{"from": [[a, 0], [b, 1]]}),
             voice(1, [[60, 100]], anon_no=1), voice(2, [[OFF, OFF + 50]], anon_no=2), parts=[a, b])
    return mid, a, b


def test_names_fixed_while_undone_come_back(named):
    mid, a, b = named
    join.undo(mid)
    call(a, 0, "다온")
    call(b, 1, "다온")
    call(b, 0, "라온")
    held = counts()
    assert held == {"다온": 2, "라온": 1}
    join.redo(mid)
    assert says(mid) == {0: ("다온", [[a, 0], [b, 1]]), 1: (None, None), 2: ("라온", [[b, 0]])}
    assert "anon_no" not in meetings.load_speakers(mid)["clusters"][2]
    assert counts() == held
    call(mid, 0, "다온")                            # 다시 달아도 같은 사람을 두 번 세지 않는다
    call(mid, 2, "라온")
    assert counts() == held
    join.undo(mid)
    assert counts() == held and says(b) == {0: ("라온", None), 1: ("다온", None)}


def test_a_name_fixed_in_the_joined_one_after_redo_goes_to_the_part(named):
    mid, a, b = named
    join.undo(mid)
    call(b, 0, "라온")
    join.redo(mid)
    call(mid, 2, "마온")
    assert says(b)[0] == ("마온", None) and counts() == {"가온": 2, "마온": 1}


def test_a_name_the_joined_one_holds_is_not_overwritten(named):
    mid, _a, b = named
    call(mid, 2, "바온")                            # 이 회의록이 처음 단 이름
    before = meetings.load_speakers(mid)["clusters"][2]
    join.undo(mid)
    call(b, 0, "라온")
    join.redo(mid)
    assert meetings.load_speakers(mid)["clusters"][2] == before and before["registered"]
    assert counts() == {"가온": 2, "바온": 1, "라온": 1}


def test_the_same_name_given_on_both_sides_is_counted_once(named):
    mid, _a, b = named
    call(mid, 2, "라온")
    join.undo(mid)
    call(b, 0, "라온")                              # 되돌리면 나뉜 것에는 그 이름이 없어 또 단다
    join.redo(mid)
    assert says(mid)[2] == ("라온", [[b, 0]]) and counts() == {"가온": 2, "라온": 1}
    join.undo(mid)
    assert counts() == {"가온": 2, "라온": 1}


def test_a_name_removed_in_every_part_is_gone(named):
    mid, a, b = named
    join.undo(mid)
    call(a, 0, "")
    join.redo(mid)
    assert says(mid)[0] == ("가온", [[b, 1]])        # 둘째 녹음이 아직 그렇게 부른다
    join.undo(mid)
    call(b, 1, "")
    join.redo(mid)
    assert says(mid)[0] == (None, None) and counts() == {}
    assert len({c["anon_no"] for c in meetings.load_speakers(mid)["clusters"]}) == 3


def test_two_owners_who_disagree_give_the_one_who_talked_longer(named):
    mid, a, b = named
    join.undo(mid)
    call(b, 1, "다온")                              # 첫 녹음의 가온이 더 길게 말했다
    join.redo(mid)
    assert says(mid)[0] == ("가온", [[a, 0]])


def test_an_owner_numbered_anew_is_found_by_when_it_talks(named):
    mid, a, _b = named
    join.undo(mid)
    sp = meetings.load_speakers(a)
    sp["clusters"][0]["cid"], sp["clusters"][1]["cid"] = 1, 0        # 다시 식별해 번호가 뒤바뀌었다
    speakers(a, *sp["clusters"])
    call(a, 1, "다온")
    call(a, 0, "라온")
    call(_b, 1, "다온")
    join.redo(mid)
    assert says(mid)[0] == ("다온", [[a, 1], [_b, 1]]) and says(mid)[1] == ("라온", [[a, 0]])


def test_an_owner_that_cannot_be_read_leaves_the_old_name(named):
    mid, a, b = named
    join.undo(mid)
    for one in (a, b):
        os.remove(path(one, "speakers.json"))
    join.redo(mid)
    assert says(mid)[0] == ("가온", [[a, 0], [b, 1]])


def test_a_result_laid_out_on_another_clock_is_left_alone(named):
    """사이에 녹음을 더하고 아직 다시 식별하지 않았다 — 구간이 옛 자리라 겹침을 믿지 못한다."""
    mid, a, b = named
    sp = meetings.load_speakers(mid)
    speakers(mid, *sp["clusters"], parts=[b, a])
    before = says(mid)
    join.undo(mid)
    call(b, 0, "라온")
    join.redo(mid)
    assert says(mid) == before


def test_a_failure_here_does_not_stop_the_redo(named, monkeypatch, capsys):
    mid, _a, b = named
    join.undo(mid)
    call(b, 0, "라온")
    before = says(mid)
    monkeypatch.setattr(joinfile, "overlap", lambda *a: 1 / 0)
    join.redo(mid)
    assert not join.load(mid)["undone"] and says(mid) == before
    assert "ZeroDivisionError" in capsys.readouterr().err


def test_a_name_first_given_in_a_joined_one_inside_comes_back(two, other_two):
    """합친 것 둘을 합쳤다 되돌린 사이, 안에 있던 합친 회의록에서 처음 단 이름 — 구간을 여기의 자리로 옮겨 맞춘다."""
    one, inner = join.make(two), join.make(other_two)
    finish_tidy(one)
    finish_tidy(inner)
    speakers(inner, voice(0, [[10, 40]]), parts=other_two)
    join.make([one, inner])
    finish_tidy(one)
    at = {p["mid"]: p["offset"] for p in join.load(one)["parts"]}[other_two[0]]
    speakers(one, voice(0, [[at + 10, at + 40]], anon_no=1), parts=[p["mid"] for p in join.load(one)["parts"]])
    join.undo(one)
    call(inner, 0, "라온")
    join.redo(one)
    assert says(one) == {0: ("라온", [[inner, 0]])} and counts() == {"라온": 1}
    call(one, 0, "마온")
    assert says(inner)[0] == ("마온", None) and counts() == {"마온": 1}
