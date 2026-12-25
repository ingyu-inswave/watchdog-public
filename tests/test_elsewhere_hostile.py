"""이슈 #20676 — 작업자 PC 하나가 틀린 값을 올려도 제 행만 망가진다. 이 PC 의 행과 그 PC 의 나머지 행은 그대로 선다."""
import datetime as dt
import json

import pytest

import codeinbox
import dispatch
import mirror
import sessfacts
import sessguard
import sessionchat
import sessionctl
import statusbar
import talkview
from test_mirror_read import wd  # noqa: F401 — 픽스처
from test_mirror_screens import FREE, NEAR, busy, scene, three  # noqa: F401 — 픽스처

SUR = "가\ud800나"
DEEP = "[" * 100_000 + "]" * 100_000


def alive(s):
    """화면이 서고, 이 PC 의 행과 w1 의 이슈 행이 있고, UTF-8 로 나간다."""
    sessfacts._MEMO.clear()
    for h in (s.sessions(), s.issues()):
        h.encode("utf-8")
        assert "여기서 도는 일" in h and "w1" in h
    now = dt.datetime.now()
    json.dumps(statusbar._turns(s.conn, now, {}, {a["id"]: a for a in dispatch.agents()}), ensure_ascii=False, default=str).encode("utf-8")


@pytest.fixture(params=["받을 때 거른다", "옛 코드가 적은 거울"])
def put_live(request, three):
    """산 목록을 올린다 — 뒤엣것은 거르지 않고 적은 파일이다."""
    w1 = three.pcs[0]

    def put(*rows):
        if request.param == "받을 때 거른다":
            w1.live(*rows)
            assert w1.sink.why and not w1.sink.stopped
        else:
            with open(w1.path("live.json"), "w", encoding="utf-8") as f:
                json.dump({"rows": list(rows), "boot": "b1"}, f)
        return w1
    return put


@pytest.mark.parametrize("bad", ["ab\ncd", "a\0b", SUR, "../../etc", "", 5, "z" * 100])
def test_번호가_틀린_행은_그_행만_없다(three, put_live, bad):
    put_live(busy(NEAR), busy(FREE) | {"sid": bad, "bg": bad}, "행이 아니다")
    assert [r["sid"] for r in sessguard.registry_rows() if r.get("pc") == "w1"] == [NEAR]
    alive(three)


@pytest.mark.parametrize("cell,bad,want", [("cwd", "/w/\0x", ""), ("cwd", "/w/" + SUR, ""), ("name", SUR, "가�나"), ("status", "a\nb", "a�b"),
                                           ("name", "가" * 700_000, "가" * 1000), ("status_at", 10**30, 0), ("pid", "7", 0), ("cwd", [1], ""),
                                           ("job_state", SUR, None)])
def test_칸이_틀린_행은_그_칸만_고친다(three, put_live, cell, bad, want):
    put_live(busy(NEAR) | {cell: bad}, busy(FREE))
    [near] = [r for r in sessguard.registry_rows() if r["sid"] == NEAR]
    assert near.get(cell) == want or cell == "pid"
    assert sessguard.elsewhere(NEAR) == sessguard.elsewhere(FREE) == "w1"
    alive(three)


@pytest.mark.parametrize("f,text", [(f"jobs/{NEAR[:8]}/state.json", DEEP), (f"jobs/{NEAR[:8]}/state.json", json.dumps({"state": "blocked", "needs": SUR, "name": SUR})),
                                    ("jobs/12345678/state.json", json.dumps({"state": "blocked", "name": SUR, "sessionId": SUR, "cwd": "/\0"})),
                                    (f"code-inbox/where/{NEAR}.json", DEEP), (f"statusline/{NEAR}.json", DEEP),
                                    (f"session-ctl/{NEAR}/stop", "9" * 5000 + " t 5"), (f"session-ctl/{NEAR}/cap", "9" * 5000)])
def test_작은_파일이_틀려도_화면이_선다(three, f, text):
    three.pcs[0].put(f, text)
    alive(three)
    codeinbox.where_all()
    assert sessionchat.statusline_of(NEAR) is None and sessionctl.has_gate(NEAR) is False
    if f.endswith("/stop"):
        assert sessionctl.marker(NEAR)["id"] is None
    three.flow("near")


@pytest.mark.parametrize("told", [False, True])
@pytest.mark.parametrize("bad", [{"scan": 5}, {"scan": [1, 2]}, {"tail": 3}, {"lines": 10**30}, {"stamp": "x"}])
def test_꼴이_틀린_사실은_안_쓰고_기록에서_뽑는다(three, bad, told):
    w1 = three.pcs[0]
    good = sessfacts.compute(w1.path("projects", "-home-x", f"{NEAR}.jsonl"))
    data = json.dumps({**good, **bad}).encode()
    if told:
        w1.sink.take({"feed": "facts", "sid": NEAR, "len": len(data)}, data)
        assert mirror.facts("w1", NEAR) is None and "사실을 못 받았다" in w1.sink.why and not w1.sink.stopped
    else:
        w1.put(f"facts/{NEAR}.json", data.decode())
    alive(three)
    data = json.dumps(good).encode()
    w1.sink.take({"feed": "facts", "sid": NEAR, "len": len(data)}, data)
    assert w1.sink.why == "" and mirror.facts("w1", NEAR) == json.loads(data)


def test_먼_앞날의_시각은_날짜_줄만_없다():
    assert talkview._day_of(253_402_300_799_000 + 86_400_000) == "" and talkview._day_of(0)[:3] == "197"
