"""이슈 #20676 판 7 task 5 — 목록과 머리 줄이 말하는 「어디에 왜 뜨나」: `sessguard.launch_places`, 고르개의 찬 자리, 「다음 처리」의 둘째 줄.

PC 와 자리는 `test_pcpick` 의 것이다."""
import datetime
import re

import dispatch
import flow
import issues
import nextcard
import pcpick
import pcready
import sessguard
import tracker
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import conn, form, local, new, old, told  # noqa: F401 — 픽스처
from test_launch_pc_form import buttons, field, goes, head, radios
from test_mirror_read import A, B, C, far_row, here, signed  # noqa: F401 — 픽스처
from test_nextcard import _w
from test_pcpick import alive, loads, mine, ready, sid, two  # noqa: F401 — 픽스처


def full(pc, n):
    alive(pc, *(far_row(sid(i), status="busy") for i in range(n)))


def test_목록의_자리는_이슈마다_물은_것과_같고_까닭도_든다(conn, two):  # noqa: F811
    signed(conn, "w1", "w2")
    fresh, ran = new(conn), old(conn, new(conn))
    got = sessguard.launch_places(conn, [fresh, ran])
    with tracker.hand_press(preview=True):
        assert {i: s for i, (s, _a) in got.items()} == {i: sessguard.launch_spot(conn, i) for i in (fresh, ran)}
    assert got[fresh][0][:2] == ("w1", "덜 바쁘다") and got[ran][0][:2] == ("w1", sessguard.LAST_WHY)
    assert {i: pc for i, (pc, _a) in sessguard.launch_spots(conn, [fresh, ran]).items()} == {fresh: "w1", ran: "w1"}
    assert sessguard.launch_places(conn, []) == {}


def test_다른_PC_가_없으면_자리를_안_묻고_SQL_이_없다(conn):  # noqa: F811
    iid, asked = new(conn), []
    sessguard.has_far()
    conn.set_trace_callback(asked.append)
    assert sessguard.launch_places(conn, [iid]) == {} and asked == []


def test_저절로_고른_곳은_단추가_아니라_뜰_PC_줄이_말한다(conn, two):  # noqa: F811
    line, fold = head(conn, new(conn))
    assert goes(line) == ("w1", "덜 바쁘다") and buttons(line)[0] == ["띄우기"] and "저절로 고르면 w1 — 덜 바쁘다" in fold
    assert radios(line)[0] == ("*", False, True, "지금은 w1 — 덜 바쁘다")


def test_찬_PC_는_찼다고_말하고_그래도_고를_수_있다(conn, two, local, monkeypatch):  # noqa: F811
    full("w1", 4)
    iid = new(conn)
    line, fold = head(conn, iid)
    assert {v: (off, sub) for v, off, _on, sub in radios(line)} == {
        "*": (False, "지금은 w2 — 덜 바쁘다"), "-": (False, "세션을 띄울 수 있다"), "w1": (False, "자리가 다 찼다 4/2"), "w2": (False, "세션을 띄울 수 있다")}
    assert ("w1", "w1 — 자리가 다 찼다 4/2", False, False) in field(fold)
    asked = []
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **k: asked.append(k.get("pc")) or ("이름", 0, f"backgrounded · {A[:8]} · 이름"))
    monkeypatch.setattr(sessguard, "check_start", lambda *a, **k: sessguard.Verdict(True, ""))
    assert issues.handle_session_launch(iid, form(pc="w1", quick="1"))[2] and asked == ["w1"]


def test_못_띄우는_PC_의_까닭이_자리보다_먼저다(conn, two):  # noqa: F811
    full("w1", 4)
    two["w1"].tell(up=False)
    got = {v: (off, sub) for v, off, _on, sub in radios(head(conn, new(conn))[0])}
    assert got["w1"][0] and "자리가" not in got["w1"][1]


def test_다음_처리의_둘째_줄이_저절로_뜰_곳을_말한다(conn, two):  # noqa: F811
    signed(conn, "w1", "w2")
    fresh, ran = new(conn), old(conn, new(conn))
    rows = flow.attach_launch(conn, [{**_w(i, dg="ready"), "repo": "aa"} for i in (fresh, ran)])
    assert [r["launch_to"] for r in rows] == ["w1 에 뜬다 — 덜 바쁘다", ""]
    html = nextcard.render(rows, {**flow.WAIT_DEFAULT, "next_n": 5}, token="tk")
    whys = dict(zip(re.findall(r'class="wf-nx-ti">#(\d+)', html), re.findall(r'class="wf-nx-why">([^<]*)', html)))
    assert whys[str(fresh)].endswith(" · w1 에 뜬다 — 덜 바쁘다") and "뜬다" not in whys[str(ran)]


def test_못_띄우는_이슈의_둘째_줄은_뜬다고_안_한다(conn, two, tmp_path):  # noqa: F811
    for pc in ("w1", "w2"):
        alive(pc, places=["/딴곳"])
    (tmp_path / "aa").rmdir()
    got = flow.attach_launch(conn, [{**_w(new(conn), dg="ready"), "repo": "aa"}])[0]
    assert got["launch_shut"] and not got["launch_to"]


def test_갖출_것이_모자란_PC_는_그렇게_말하고_그래도_고를_수_있다(conn, two, ready, monkeypatch):  # noqa: F811
    """저절로는 안 고르는 PC 를 「세션을 띄울 수 있다」고 하지 않는다. 확인이 묵었으면 그 까닭을 말한다."""
    lacks = {"git-name:block": {"level": "block", "text": "git 이름과 메일이 없다"}, "clock:block": {"level": "block", "text": "시계가 4초 어긋났다"}}
    monkeypatch.setattr(pcpick, "lacks", lambda pc, key=None: lacks if pc == "w1" else {})
    ready.discard("w1")
    line, fold = head(conn, iid := new(conn))
    said = {v: (off, sub) for v, off, _on, sub in radios(line)}
    assert said["w1"] == (False, "모자란 것 2(git 이름과 메일이 없다)") and said["w2"] == (False, "세션을 띄울 수 있다")
    assert ("w1", "w1 — 모자란 것 2(git 이름과 메일이 없다)", False, False) in field(fold)
    full("w1", 2)
    lacks.clear()
    lacks[pcpick.NO_RECORD] = {"level": "unknown", "text": "하루 넘게 못 봤다"}
    monkeypatch.setattr(pcready, "takes", lambda name, key: (name in ready, "" if name in ready else "하루 넘게 못 봤다"))
    assert {v: sub for v, _off, _on, sub in radios(head(conn, iid)[0])}["w1"] == "갖췄는지 모른다(하루 넘게 못 봤다) · 자리가 다 찼다 2/2"
    ready.add("w1")
    lacks.clear()
    assert {v: sub for v, _off, _on, sub in radios(head(conn, iid)[0])}["w1"] == "자리가 다 찼다 2/2"


def test_펼친_바꾸기는_화면이_스스로_다시_받아도_펴져_있다(conn, two):  # noqa: F811
    """접이의 이름이 있어야 `web/scroll_keep.js` 가 잇는다."""
    line, _fold = head(conn, new(conn))
    assert re.search(r'<details class="pc-go" data-keep-tab="[^"]+"', line)
