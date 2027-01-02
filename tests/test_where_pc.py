"""대화와 이슈 목록이 세션이 도는 PC 와 다른 PC 에 보낸 시험을 말한다(이슈 #20908) — `pcmark.where`, 목록 머리와 행, 대화의 값 줄과 도장."""
import re
import time

import pytest

import config
import defaults
import group_view as gv
import linewords as lw
import pcmark
import pcs
import sessionchat
from pcmark import Where
from test_flow import NOW as AT
from test_linewords import NOW, line_of, run
from test_mirror_screens import attr, scene, text, three  # noqa: F401 — 픽스처

HUB = Where("tower")


def add(conn, name, ssh):
    pcs.add(conn, {"name": name, "ssh": ssh, "slots": 1, "jobs": "run", "session_slots": 0, "on_mode": "always", "rank": 1,
                   "only_on_power": 0, "only_on_net": "", "wd_dir": ""}, NOW)
    conn.commit()


# ── 재료 ──

def test_이름은_다른_PC_를_등록했을_때만_있다(conn):
    assert pcmark.where(conn) == Where("", "always", "head", True)
    add(conn, "tower", "local")
    assert pcmark.where(conn).hub == ""
    add(conn, "lg", "u@lg")
    assert pcmark.where(conn) == HUB


def test_설정_셋을_읽는다(conn):
    for k, v in (("pc.talk", "far"), ("pc.list", "all"), ("pc.sent", "0")):
        defaults.put(conn, k, v)
    assert pcmark.where(conn)[1:] == ("far", "all", False)


def test_못_읽으면_공장값이고_이름이_없다():
    assert pcmark.where(None) == Where()


def test_대화에_설_이름():
    assert (HUB.talk_name(""), HUB.talk_name("w1")) == ("tower", "w1")
    assert (HUB._replace(talk="far").talk_name(""), HUB._replace(talk="far").talk_name("w1")) == ("", "w1")


# ── 보낸 시험의 글 ──

def test_보낸_시험은_세션_것만_도는_것부터():
    line = line_of(running=[run(pc="lg", state="called", issue_ids=[7]), run(pc="x1", issue_ids=[7]), run(pc="lg", issue_ids=[8]), run(pc="lg", cls="merge", issue_ids=[7])])
    got = lw.sent_runs(7, line)
    assert [r["pc"] for r in got] == ["x1", "lg"]
    assert re.fullmatch(r"x1 에서 시험 \d+분째", got[0]["row"]) and re.fullmatch(r"x1 에서 시험 도는 중 · \d\d:\d\d 부터", got[0]["talk"])
    assert got[1]["row"] == got[1]["talk"] == "lg 에서 시험 시작하는 중"


def test_세션이_있는_PC_의_시험은_보낸_것이_아니다():
    runs = [{"pc": p, "row": f"{p} 에서", "talk": ""} for p in ("tower", "lg", "x1")]
    assert lw.sent_text(runs, "tower", "row") == "lg 에서 외 1건"
    assert lw.sent_text(runs[:1], "tower", "row") == lw.sent_text(None, "tower", "row") == ""
    assert lw.sent_text(runs[:1], "", "row") == "tower 에서"


# ── 이슈 목록 ──

def r(pc="", live=True, **kw):
    return {"session": {"live": live}, "stage": {"name": "구현"}, **({"pc": pc} if pc else {}), **kw}


def facts(row, where):
    return text(gv._facts(row, "run", AT, where))


SENT = [{"pc": "lg", "row": "lg 에서 시험 22분째", "talk": ""}]


@pytest.mark.parametrize("mode,here,there", [("head", "구현", "w1 구현"), ("far", "구현", "w1 구현"), ("all", "tower 구현", "w1 구현")])
def test_행의_이름(mode, here, there):
    where = HUB._replace(list=mode)
    assert (facts(r(), where), facts(r("w1"), where)) == (here, there)
    assert facts(r("w1"), None) == facts(r(), None) == "구현"


def test_산_세션이_없는_행에는_관제소_이름이_안_선다():
    assert facts(r(live=False), HUB._replace(list="all")) == "구현"


def test_보낸_시험은_단계_글을_대신하고_끄면_단계_글이다():
    assert facts(r(sent_runs=SENT), HUB) == "lg 에서 시험 22분째"
    assert facts(r(sent_runs=SENT), HUB._replace(sent=False)) == "구현"
    assert facts(r("lg", sent_runs=SENT), HUB) == "lg 구현"


def test_머리_한_줄():
    by = gv._seats_by
    assert by([r(), r()], HUB) == "모두 tower" and by([r("w1")], HUB) == "모두 w1"
    rows = [r("b"), r("a"), r("a"), r(), r("w2", lost=True), r(live=False)]
    assert by(rows, HUB) == "tower 1 · a 2 · b 1 · 모름 1"
    assert by([r("w2", lost=True)], HUB) == "모름 1"
    assert by([], HUB) == by([r(live=False)], HUB) == ""
    assert by(rows, None) == by(rows, Where()) == by(rows, HUB._replace(list="all")) == by(rows, HUB._replace(list="far")) == ""


def test_머리는_치는_동안_숨고_세션_상태를_모르면_없다():
    assert '<span class="wf-by" data-gby>모두 tower</span>' in gv._run_head(2, gv.Sess(), "모두 tower")
    assert "tower" not in gv._run_head(2, gv.Sess("pending"), "모두 tower") + gv._run_head(2, gv.Sess("failed"), "모두 tower")
    assert "처리 중 2 (모두 tower)" in text(gv._now_band(AT, 0, 2, gv.Sess(), "모두 tower"))


# ── 대화 ──

def test_값_줄의_앞에_이름_뒤에_보낸_시험이_선다():
    f = sessionchat.with_seat
    assert text(f('<div class="sc-sl"><span class="sl-m">Opus</span></div>', "tower", "lg 에서")) == "tower Opus lg 에서"
    assert f('<div class="sc-sl off"><i>끝</i></div>', "tower").startswith('<div class="sc-sl off"><span class="pc-n"')
    assert text(f("", "tower")) == "tower" and f("", "", "") == "" and f("<div>x</div>") == "<div>x</div>"


def sub(h):
    return text(h.split('class="sc-subx"')[1].split("sc-whox")[0].split('class="sc-sheetx"')[0].split(">", 1)[1])


def test_대화가_도는_PC_를_말하고_도장이_함께_바뀐다(three):
    was = three.flow("here")
    add(three.conn, "tower", "local")
    add(three.conn, "lg", "u@lg")
    here, near = three.flow("here"), three.flow("near")
    assert "tower" not in was and attr(here, "data-hub-pc") == "tower" and "data-at-pc" not in here and sub(here).startswith("tower")
    assert attr(here, "data-stamp") != attr(was, "data-stamp")
    assert attr(near, "data-at-pc") == "w1" and "data-hub-pc" not in near and sub(near).startswith("w1") and "tower" not in sub(near)
    defaults.put(three.conn, "pc.talk", "far")
    assert "tower" not in three.flow("here") and sub(three.flow("near")).startswith("w1")


def test_대화가_보낸_시험을_말하고_끝나면_걷는다(three):
    add(three.conn, "tower", "local")
    add(three.conn, "lg", "u@lg")
    first = three.flow("here")
    rid = pcs.run_begin(three.conn, repo=next(iter(config.MERGE_REPOS)), kind="k", caller="session", label="t", sha="", issue_id=three.iid["here"], now=time.time())
    pcs.run_update(three.conn, rid, now=time.time(), pc="lg", state="running")
    on = three.flow("here")
    assert re.search(r"lg 에서 시험 도는 중 · \d\d:\d\d 부터", sub(on)) and attr(on, "data-stamp") != attr(first, "data-stamp")
    assert "에서 시험" not in sub(three.flow("near"))
    defaults.put(three.conn, "pc.sent", "0")
    assert "에서 시험" not in sub(three.flow("here"))
    defaults.put(three.conn, "pc.sent", "1")
    pcs.run_update(three.conn, rid, now=time.time(), state="done", rc=0)
    assert "에서 시험" not in sub(three.flow("here"))
