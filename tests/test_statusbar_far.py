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


def row(name, s=None, *, ssh="", jobs="session", at=TS, why="닿지 않는다 — 마지막 닿음 09:12", code="down", codes=(), reach=None,
        on_mode="always", leaving=0, slots=1):
    """표본 파일의 한 줄. 표본이 없으면 `code`·`why` 까닭 하나가 붙고, `codes` 는 `pcs.reasons` 처럼 그 앞에 서는 까닭 `(코드, 글)` 들이다."""
    reasons = [{"code": c, "text": t} for c, t in codes] + ([] if s else [{"code": code, "text": why}])
    return {"name": name, "ssh": ssh or name, "jobs": jobs, "reach": s is not None if reach is None else reach, "at": at, "sample": s,
            "on_mode": on_mode, "leaving": leaving, "slots": slots, "reasons": reasons}


def worker(s=None, **kw):
    """시험만 받는 PC `lg` 의 줄."""
    return row("lg", s, jobs="run", **kw)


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


def test_no_other_pc_leaves_the_bar_and_the_phone_as_they_were(monkeypatch, pcs):
    """표본 파일이 없거나 관제소 PC 만 있으면 답이 그대로다."""
    monkeypatch.setattr(mirror, "pcs", lambda: [mirror.LOOP])

    def same():
        got = board().reply("box")
        assert "pcs" not in got["line"] and "다른 PC" not in got["pane"]["html"]
        assert "pcs" not in sb.phone_load(Box(), NOW)
        assert sb.box_name() == sb.group_name() == "이 머신"
    assert not os.path.exists(config.PCS_STATE_PATH)
    same()
    pcs(row("tower", sample(), ssh="local", jobs="run"))
    same()


def test_one_cell_per_session_pc_with_its_name(pcs):
    pcs(row("tower", sample(), ssh="local", jobs="run"), row("w1", sample(3.2)), row("lg", sample(), jobs="run"), row("w2"))
    w1, lg, w2 = cells(board().reply()["line"]["pcs"])
    assert text(lg) == "lg 부하 1.0"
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


def test_cell_empties_when_no_standing_pc_is_left(pcs):
    pcs(worker(sample(), codes=[("off", "빼 둠 — 다시 켤 때까지")]))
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
        {"n": "w1", "l": 9.0, "c": 8, "lv": "warn", "o": [["메모리", "50%", ""], ["디스크", "96%", "stop"]], "s": 1},
        {"n": "w2", "why": "닿지 않는다 — 마지막 닿음 09:12", "s": 1}]


def test_phone_rows_say_the_value_or_unknown():
    got = _run("P.pcs({pcs:[{n:'w1',l:9,c:8,lv:'warn',o:[['메모리','50%',''],['디스크','96%','stop']]},{n:'w2',why:'닿지 않는다'}]},'val')")
    assert got[0] == {"key": "w1", "name": "w1 부하", "n": "9.0", "c": "/ 8코어", "w": "주의", "lv": "warn", "sub": "메모리 50% · 디스크 96% 위험", "slv": "stop",
                      "bar": 100, "mark": 88.9}
    assert got[1] == {"key": "w2", "name": "w2 부하", "n": "모름", "c": "", "w": "", "lv": "", "sub": "닿지 않는다", "slv": "", "bar": None, "mark": None}
    assert [r["n"] for r in _run("P.pcs({pcs:[{n:'w1',l:9,c:8,lv:'',o:[]}]},'lost')")] == ["못 읽음"]
    assert _run("P.pcs({},'val')") == []


# ── 띠에 서는 PC(이슈 #20848, 설계 4절) ──────────────────────────────────────

BUSY_PC = {"n": "lg", "l": 1.0, "c": 8, "lv": "", "o": [["메모리", "50%", ""], ["디스크", "50%", ""]], "s": 1, "run": 1}
ABSENT = (False, None, "")


def three(name="lg"):
    """표의 세 열 — `(띠에 서나, 폰 ＋ 판의 항목, 데스크톱 칸의 글)`."""
    items = [p for p in sb.phone_load(Box(), NOW).get("pcs", []) if p["n"] == name]
    got = [text(c) for c in cells(board().reply()["line"].get("pcs", "")) if f'data-k="pc.{name}"' in c]
    assert len(items) <= 1 and len(got) <= 1
    item = items[0] if items else None
    return bool(item) and item.get("s") == 1, item, got[0] if got else ""


def gone(why):
    return {"n": "lg", "why": why, "run": 1, "out": 1}


def unknown(why):
    return True, {"n": "lg", "why": why, "s": 1, "run": 1}, "lg 모름"


def test_hub_pc_always_stands_and_its_sample_row_is_not_used(pcs):
    pcs(row("tower", sample(7.7), ssh="local", jobs="run"), worker(sample()))
    phone = sb.phone_load(Box(), NOW)
    assert phone["l"] and phone["l"][0] != 7.7 and [p["n"] for p in phone["pcs"]] == ["lg"]
    assert three("tower") == ABSENT


def test_leaving_pc_is_nowhere(pcs):
    pcs(worker(sample(), leaving=1))
    assert three() == ABSENT
    pcs(worker(leaving=1, codes=[("off", "빼 둠 — 다시 켤 때까지")]))
    assert three() == ABSENT


@pytest.mark.parametrize("why", ["빼 둠 — 다시 켤 때까지", "빼 둠 — 18:00 까지"])
def test_pc_a_person_took_out_is_only_in_the_phone_pane(pcs, why):
    pcs(worker(sample(), codes=[("off", why)]))
    assert three() == (False, gone(why), "")
    pcs(worker(codes=[("off", why)]))                                          # 꺼져 있어도 빼 둔 것이 먼저다
    assert three() == (False, gone(why), "")
    assert [p["name"] for p in sb.far_boxes(NOW, parted=True)] == ["lg"] and sb.far_boxes(NOW) == []       # 데스크톱은 뺀 것을 안 받는다
    html = board().reply("box")["pane"]["html"]
    assert 'data-k="box.pc.lg"' not in html and "일을 받는 다른 PC 없음" in html


def test_no_linked_pc_and_nothing_standing_is_no_far_pc_at_all(monkeypatch, pcs):
    monkeypatch.setattr(mirror, "pcs", lambda: [mirror.LOOP])
    pcs(worker(on_mode="sometimes"))
    assert sb.far_boxes(NOW, parted=True) is None and "pcs" not in sb.phone_load(Box(), NOW)
    assert "pcs" not in board().reply("box")["line"]


@pytest.mark.parametrize("code, why", [("power", "전원에 안 꽂혔다"), ("net", "사내망 밖이다"), ("closed", "PC 에서 닫음")])
def test_pc_a_condition_took_out_is_only_in_the_phone_pane(pcs, code, why):
    pcs(worker(sample(), codes=[(code, why)]))
    assert three() == (False, gone(why), "")


def test_pc_that_takes_nothing_is_nowhere(pcs):
    pcs(worker(sample(), codes=[("noheavy", "무거운 시험을 안 받게 해 뒀다")], slots=0))
    assert three() == ABSENT


def test_unreachable_pc_that_takes_nothing_is_nowhere(pcs):
    """닿지 않는 PC 의 까닭에는 `noheavy` 가 안 실려 등록 값(`slots`)을 본다."""
    pcs(worker(slots=0))
    assert three() == ABSENT


def test_pc_not_measured_yet_is_nowhere(pcs):
    pcs(worker(code="unseen", why="아직 안 쟀다"))
    assert three() == ABSENT


def test_session_pc_never_linked_is_nowhere(pcs):
    pcs(row("new", sample()))
    assert three("new") == ABSENT


@pytest.mark.parametrize("code, why", [("down", "PC 가 답이 없다 — 마지막 닿음 09:12"), ("auth", "관제소 키를 안 받는다 — bin/pc check lg"),
                                       ("agent", "PC 쪽 프로그램이 없거나 낡았다 — bin/pc check lg")])
def test_silent_always_on_pc_stands_as_unknown(pcs, code, why):
    pcs(worker(code=code, why=why))
    assert three() == unknown(why)
    assert why in cells(board().reply()["line"]["pcs"])[0]


def test_silent_sometimes_on_pc_is_nowhere(pcs):
    pcs(worker(on_mode="sometimes"))
    assert three() == ABSENT


def test_stale_sample_of_a_worker_stands_as_unknown(pcs):
    pcs(worker(sample(), at=TS - sb.PC_OLD_S - 1))
    strip, item, cell = three()
    assert strip and cell == "lg 모름" and item["why"].endswith("뒤로 새 값이 없다") and set(item) == {"n", "why", "s", "run"}


def test_sample_without_load_or_cores_still_stands(pcs):
    pcs(worker({**sample(), "load": None}))
    strip, item, cell = three()
    assert strip and item["l"] is None and item["c"] == 8 and cell == "lg 부하 못 읽음"
    pcs(worker({**sample(), "nproc": None}))
    strip, item, cell = three()
    assert strip and item["l"] == 1.0 and item["c"] is None and cell == "lg 부하 1.0"


@pytest.mark.parametrize("code, why", [("busy", "과부하"), ("cap_day", "하루 트래픽 한도를 넘었다"), ("cap_hour", "한 시간 트래픽 한도를 넘었다")])
def test_pc_that_only_takes_no_new_work_stands(pcs, code, why):
    pcs(worker(sample(), codes=[(code, why)]))
    assert three() == (True, BUSY_PC, "lg 부하 1.0")


def test_worker_with_nothing_against_it_stands(pcs):
    pcs(worker(sample()))
    assert three() == (True, BUSY_PC, "lg 부하 1.0")
    assert "lg" in board().reply("box")["pane"]["html"]


def test_session_pc_keeps_its_pane_and_cell_and_only_leaves_the_strip(pcs):
    """세션을 받는 PC 의 ＋ 판 줄과 데스크톱 칸은 지금 서는 때와 글 그대로다. 띠만 표를 따른다."""
    off = "빼 둠 — 다시 켤 때까지"
    pcs(row("w1", sample(), codes=[("off", off)]), row("w2", on_mode="sometimes"))
    assert three("w1") == (False, {"n": "w1", "l": 1.0, "c": 8, "lv": "", "o": [["메모리", "50%", ""], ["디스크", "50%", ""]]}, "w1 부하 1.0")
    assert three("w2") == (False, {"n": "w2", "why": "닿지 않는다 — 마지막 닿음 09:12"}, "w2 모름")


def test_unread_sample_file_stands_every_linked_pc_in_the_strip(pcs):
    assert sb.phone_load(Box(), NOW)["pcs"] == [{"n": n, "why": "PC 표본을 못 읽었다", "s": 1} for n in ("w1", "w2")]


def test_fields_of_the_real_judgement_are_read(monkeypatch, pcs):
    """`pcs.board` 가 낸 줄 그대로 — 손으로 지은 줄의 칸 이름이 실물과 어긋나지 않는다."""
    import pcs as real
    monkeypatch.setattr(mirror, "pcs", lambda: [mirror.LOOP])
    base = {"ssh": "x", "jobs": "run", "slots": 1, "on_mode": "always", "leaving": 0, "off_until": 0, "only_on_power": 0, "only_on_net": "",
            "net_cap_day": 0, "net_cap_hour": 0, "net_over": "hold"}
    rows = [{**base, "name": "lg"}, {**base, "name": "old", "off_until": real.OFF_UNTIL_ON}, {**base, "name": "spare", "on_mode": "sometimes"}]
    lost = {"kind": real.LOST[0], "err": "", "at": TS, "last_ok_at": None, "sample": None}
    pcs(*real.board(rows, {r["name"]: lost for r in rows}, TS))
    got = sb.phone_load(Box(), NOW)["pcs"]
    assert [(p["n"], p.get("s"), p.get("out")) for p in got] == [("lg", 1, None), ("old", None, 1)]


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


@pytest.mark.parametrize("over", [{}, {"on_mode": "sometimes"}, {"codes": [("off", "빼 둠 — 다시 켤 때까지")]}])
def test_a_registered_worker_names_the_hub_pc(monkeypatch, pcs, over):
    """시험만 받는 PC 가 등록돼 있으면 꺼져 있거나 빼 둬도 「관제소 PC」·「PC」다."""
    monkeypatch.setattr(mirror, "pcs", lambda: [mirror.LOOP])
    pcs(worker(**over))
    assert (sb.box_name(), sb.group_name()) == ("관제소 PC", "PC")


@pytest.mark.parametrize("over", [{"leaving": 1}, {"slots": 0}])
def test_a_pc_that_receives_nothing_keeps_the_names(monkeypatch, pcs, over):
    monkeypatch.setattr(mirror, "pcs", lambda: [mirror.LOOP])
    pcs(worker(**over))
    assert (sb.box_name(), sb.group_name()) == ("이 머신", "이 머신")


def test_a_broken_sample_file_keeps_the_names(monkeypatch, pcs):
    """표본의 `pcs` 가 목록이 아니어도 표시줄의 이름은 선다."""
    monkeypatch.setattr(mirror, "pcs", lambda: [mirror.LOOP])
    monkeypatch.setattr(sb.pcs, "read_state", lambda *a: {"pcs": {"a": 1}})
    assert (sb.box_name(), sb.group_name()) == ("이 머신", "이 머신")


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
