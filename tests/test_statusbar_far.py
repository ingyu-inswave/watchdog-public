"""상태 표시줄과 폰 부하의 다른 PC(이슈 #20676 판 6) — 세션이 뜨는 PC 마다 한 칸이고, 못 읽은 PC 는 「모름」이다."""
import json
import os
import re

import pytest

import config
import desk
import mirror
import plugin_registry
import statusbar as sb
from test_fabload_js import _run
from test_statusbar import NOW, TS, Box, _quiet, board  # noqa: F401

GB = 1 << 30


def sample(load=1.0, avail=8, free=50):
    return {"nproc": 8, "load": [load, 1.0, 1.0], "mem_total": 16 * GB, "mem_avail": avail * GB, "home_size": 100 * GB, "home_free": free * GB}


def row(name, s=None, *, ssh="", jobs="session", at=TS, why="닿지 않는다 — 마지막 닿음 09:12"):
    return {"name": name, "ssh": ssh or name, "jobs": jobs, "reach": s is not None, "at": at, "sample": s,
            "reasons": [] if s else [{"code": "down", "text": why}]}


@pytest.fixture
def pcs(monkeypatch):
    """`pcs(행, …)` 이 표본 파일을 적는다. 다른 PC 의 거울이 있다."""
    monkeypatch.setattr(mirror, "pcs", lambda: ["w1", mirror.LOOP, "w2"])

    def put(*rows):
        os.makedirs(os.path.dirname(config.PCS_STATE_PATH), exist_ok=True)
        with open(config.PCS_STATE_PATH, "w", encoding="utf-8") as f:
            json.dump({"ts": int(TS), "pcs": list(rows)}, f)
    return put


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def cells(html):
    return re.findall(r'<a class="sb-c.*?</a>', html, re.S)


def test_no_other_pc_leaves_the_bar_and_the_phone_as_they_were(monkeypatch):
    monkeypatch.setattr(mirror, "pcs", lambda: [mirror.LOOP])
    monkeypatch.setattr("pcs.read_state", lambda *a: pytest.fail("표본 파일을 읽었다"))
    got = board().reply("box")
    assert "pcs" not in got["line"] and "다른 PC" not in got["pane"]["html"]
    assert "pcs" not in sb.phone_load(Box(), NOW)


def test_one_cell_per_session_pc_with_its_name(pcs):
    pcs(row("tower", sample(), ssh="local", jobs="run"), row("w1", sample(3.2)), row("lg", sample(), jobs="run"), row("w2"))
    w1, w2 = cells(board().reply()["line"]["pcs"])
    assert text(w1) == "w1 부하 3.2" and "sb-mk" not in w1 and 'data-k="pc.w1"' in w1 and "/infra?pc=w1" in w1
    assert text(w2) == "w2 모름" and "sb-off" in w2 and "마지막 닿음 09:12" in w2


def test_trouble_of_a_worker_stands_beside_its_load(pcs):
    pcs(row("w1", sample(9.0, avail=1, free=4)))
    [w1] = cells(board().reply()["line"]["pcs"])
    assert text(w1) == "w1 부하 9.0 메모리 94% 디스크 96%" and w1.count("sb-wr") >= 2 and "sb-stop" in w1


def test_old_sample_is_not_todays_value(pcs):
    pcs(row("w1", sample(), at=TS - sb.PC_OLD_S - 1))
    assert text(cells(board().reply()["line"]["pcs"])[0]) == "w1 모름"


def test_unread_sample_file_names_every_linked_pc_unknown(pcs):
    assert [text(c) for c in cells(board().reply()["line"]["pcs"])] == ["w1 모름", "w2 모름"]


def test_nothing_readable_is_said_once_and_keeps_the_rest(monkeypatch):
    def broken():
        raise mirror.Unreadable(5, "못 훑었다", "mirror")
    monkeypatch.setattr(mirror, "pcs", broken)
    got = board().reply("box")
    assert text(got["line"]["pcs"]) == "다른 PC 못 읽음" and text(got["line"]["load"])
    phone = sb.phone_load(Box(), NOW)
    assert phone["l"] and phone["pcs"] == [{"n": "다른 PC", "why": "이어진 PC 의 목록과 표본을 못 읽었다"}]


def test_cell_empties_when_no_session_pc_is_left(pcs):
    pcs(row("lg", sample(), jobs="run"))
    assert board().reply()["line"]["pcs"] == ""


def test_a_pc_never_linked_has_no_cell(pcs):
    """「세션까지」로 저장만 한 PC 에는 세션이 안 뜬다(이슈 #20730)."""
    pcs(row("w1", sample()), row("new"))
    assert [text(c) for c in cells(board().reply()["line"]["pcs"])] == ["w1 부하 1.0"]
    assert [p["n"] for p in sb.phone_load(Box(), NOW)["pcs"]] == ["w1"]


def test_pane_lists_the_other_pcs(pcs):
    pcs(row("w1", sample(3.2)), row("w2"))
    html = board().reply("box")["pane"]["html"]
    at = html[html.index("다른 PC"):]
    assert text(at) == "다른 PC w1 부하 3.2 / 8 메모리 50% 디스크 50% w2 모름 닿지 않는다 — 마지막 닿음 09:12"


def test_unread_part_of_a_sample_is_said(pcs):
    pcs(row("w1", {**sample(), "load": None, "home_size": None}))
    got = board().reply("box")
    assert text(got["line"]["pcs"]) == "w1 부하 못 읽음 디스크 못 읽음"      # 못 읽은 값은 정상처럼 빠지지 않는다
    assert "디스크 못 읽음" in text(got["pane"]["html"])
    pcs(row("w1", {**sample(), "mem_avail": None}))
    assert text(board().reply()["line"]["pcs"]) == "w1 부하 1.0 메모리 못 읽음"


def test_phone_gets_every_session_pc(pcs):
    pcs(row("w1", sample(9.0, free=4)), row("w2"))
    assert sb.phone_load(Box(), NOW)["pcs"] == [
        {"n": "w1", "l": 9.0, "c": 8, "lv": "warn", "o": [["메모리", "50%", ""], ["디스크", "96%", "stop"]]},
        {"n": "w2", "why": "닿지 않는다 — 마지막 닿음 09:12"}]


def test_phone_rows_say_the_value_or_unknown():
    got = _run("P.pcs({pcs:[{n:'w1',l:9,c:8,lv:'warn',o:[['메모리','50%',''],['디스크','96%','stop']]},{n:'w2',why:'닿지 않는다'}]},'val')")
    assert got[0] == {"key": "w1", "name": "w1 부하", "n": "9.0", "c": "/ 8코어", "w": "주의", "lv": "warn", "sub": "메모리 50% · 디스크 96% 위험", "slv": "stop",
                      "bar": 100, "mark": 88.9}
    assert got[1] == {"key": "w2", "name": "w2 부하", "n": "모름", "c": "", "w": "", "lv": "", "sub": "닿지 않는다", "slv": "", "bar": None, "mark": None}
    assert [r["n"] for r in _run("P.pcs({pcs:[{n:'w1',l:9,c:8,lv:'',o:[]}]},'lost')")] == ["못 읽음"]
    assert _run("P.pcs({},'val')") == []


# ── 묶음의 이름과 접힌 탭 ───────────────────────────────────────────────────

def _tab(html):
    return re.search(r'id="sb-t-box".*?<span>(.*?)</span>', html, re.S)[1]


def test_group_is_named_pc_only_when_another_pc_stands_in_it(monkeypatch):
    monkeypatch.setattr(mirror, "pcs", lambda: [mirror.LOOP])
    assert _tab(desk.bar_html()) == sb.box_name() == "이 머신"
    monkeypatch.setattr(mirror, "pcs", lambda: ["w1", mirror.LOOP])
    assert _tab(desk.bar_html()) == "PC" and 'title="PC 펼치기' in desk.bar_html() and sb.box_name() == "관제소 PC"
    monkeypatch.setattr(sb.merge_lane, "_role_names", lambda: {"local": "타워"})      # 사람이 지은 이름은 그대로다
    assert sb.box_name() == "타워"


# ── 계정 칸의 다른 PC ───────────────────────────────────────────────────────

OWN = {"name": "edge03", "me": True, "p5": 12, "p7": 30, "at": int(TS)}


@pytest.fixture
def accts(monkeypatch):
    def put(*rows):
        monkeypatch.setitem(plugin_registry.FRAGMENTS, sb.ACCT_SLOT, [("x", lambda: list(rows))])
        got = board().reply("ops")
        return got["line"]["acct"], re.search(r'<section[^>]*>(?:(?!</section>).)*5시간·7일.*?</section>', got["pane"]["html"], re.S)[0]
    return put


def test_account_cell_names_each_pc_and_its_account(accts):
    plain, box = accts(OWN)
    cell, pane = accts(OWN, {"pc": "w1", "name": "edge04", "why": "", "last": "", "bad": False},
                       {"pc": "w2", "name": "", "why": "w2 가 3분째 닿지 않는다", "last": "edge05", "bad": False},
                       {"pc": "w3", "name": "로그인 끊김", "why": "", "last": "", "bad": True})
    assert "w1 edge04, w2 모름, w3 로그인 끊김" in cell and re.sub(r'(title|aria-label|data-tip)="[^"]*"', "", cell) == re.sub(r'(title|aria-label|data-tip)="[^"]*"', "", plain)
    assert '<span class="pc-n">w1</span>' in pane and "w2 모름 마지막 값 edge05" in text(pane) and "sb-dg" in pane
    assert "자동 전환은 관제소 PC 에서만" in pane and "자동 전환" not in box and "pc-n" not in box
