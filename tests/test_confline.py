"""「구성」 줄(이슈 #20676 판 8) — 구성을 끌어내는 판정과 줄의 HTML. 상태마다의 글은 `specs/…-20676-mockups/decisions.md`."""
import json
import os
import re

import pytest

import confline
import owner
import wdhome

NOW = 1_798_000_000.0          # 2026-12-23 무렵 — 때 글은 견주지 않는다


def pc(name, ssh=None, jobs="run", on_mode="always", rank=1, **kw):
    return {"name": name, "ssh": ssh or f"me@{name}.invalid", "jobs": jobs, "on_mode": on_mode, "rank": rank, "leaving": False, **kw}


HUB = pc("tower", ssh="local", rank=2)
LG = pc("lg", rank=1)
X1 = pc("x1", on_mode="sometimes", rank=3)
ALONE = owner.Owner(True, 0, "", "")
MOVED = owner.Owner(True, 1, "c", "")
NONE = {"move": None, "copy": None, "checks": {}}


def rec(**kw):
    return {**NONE, **kw}


def render(board, own=ALONE, r=NONE, copy_pc="lg", now=NOW, direct="old"):
    s = confline.derive(own, board, r, copy_pc, now, direct)
    return "" if s is None else confline.line(s)


def plain(h):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))


def summary(h):
    return plain(re.search(r"<summary>(.*?)</summary>", h, re.S)[1])


def cmds(h):
    return re.findall(r'data-copy="([^"]*)"', h)


def opened(h):
    return "<details class=\"pmore\" open>" in h


# ── 줄이 서는 때 ─────────────────────────────────────────────────────────────

def test_no_other_pc_and_no_move_record_means_no_line():
    assert render([]) == render([HUB]) == ""


def test_test_only_pc_makes_a_closed_one_line_with_nothing_to_run_but_check():
    h = render([HUB, LG, X1])
    assert "구성 한 PC 화면도 세션도 tower 에서 돈다" in summary(h) and not opened(h)
    assert cmds(h) == ["bin/console-move --check lg", "bin/console-move --from-copy"]
    t = plain(h)
    assert "x1 은 가끔 켜는 PC 라 뺐다." in t and "재 본 결과에 모자란 것이 없으면 여기에 나온다" in t
    assert "bin/console-move lg" in t and t.index("한 PC 지금") < t.index("한 PC 에 작업자 더하기") < t.index("관제소 따로")


def test_session_worker_is_add_and_hub_without_sessions_is_own():
    add = render([pc("tower", ssh="local", jobs="session"), pc("lg", jobs="session")])
    assert "구성 한 PC 에 작업자 더하기 관제소는 tower, 세션은 tower, lg" in summary(add)
    assert 'href="#pc-edit-lg"' in add and "lg 는 옮긴 뒤 새 이슈의 세션을 안 받는다. 거기서 하던 저장소 이슈는 워크트리가 있는 그 PC 에서 잇고" in plain(add)
    own = render([pc("lg", ssh="local"), pc("tower", jobs="session")], MOVED, rec(move=(ledger("done", []), NOW - 50)))
    assert "구성 관제소 따로 관제소는 lg, 세션은 tower" in summary(own)
    assert "bin/console-move --back" in cmds(own) and "tower 로 되돌린다" in own
    assert "직접 주소는 tower 가 받아 넘긴다" in plain(own) and "tower 가 꺼지면" in plain(own)


def test_leaving_worker_does_not_count_and_unregistered_hub_is_this_machine():
    h = render([pc("lg", jobs="session", leaving=True)])
    assert "구성 한 PC 화면도 세션도 이 머신 에서 돈다" in summary(h)


def test_moved_console_with_no_other_pc_still_shows_the_line():
    assert "구성 한 PC" in summary(render([HUB], MOVED, copy_pc=""))
    assert "늘 켜 둔 다른 PC 가 없다" in plain(render([HUB], MOVED, copy_pc=""))


# ── 사본 ────────────────────────────────────────────────────────────────────

def test_copy_row_names_the_copy_pc_or_links_to_choose_one():
    assert "lg 의 관제소 디렉터리에서 친다" in plain(render([HUB, LG]))
    for copy_pc in ("", "tower"):
        h = render([HUB, LG], copy_pc=copy_pc)
        assert 'href="/settings?at=copy.pc"' in h and "bin/console-move --from-copy" not in cmds(h)


# ── 재 본 결과 ────────────────────────────────────────────────────────────────

SCREENS = {"issues": {"here": 1540, "there": 800, "times": 0.52}, "decisions": {"here": 280, "there": 100, "times": 0.36}}


def item(key, level, label=None, text="값", fix=""):
    return {"key": key, "label": label or key, "level": level, "text": text, "fix": fix}


def check(items, speed=None, ok=None, **kw):
    speed = {"screens": SCREENS, "low": 1.9, "high": 2.8, "all": 2.0, "verdict": "faster"} if speed is None else speed
    return {"pc": "lg", "at": NOW - 100, "ok": all(i["level"] != "block" for i in items) if ok is None else ok, "items": items, "speed": speed, **kw}


def checked(record, board=(HUB, LG)):
    return render(list(board), r=rec(checks={"lg": (record, NOW - 100)}))


def test_ready_check_offers_the_move_command():
    h = checked(check([item("disk", "ok", "디스크"), item("clock", "ok", "시계")]))
    t = plain(h)
    assert "모자란 것이 없다" in t and "1.9~2.8배 빠르다. 이슈 목록이 1.54초에서 0.80초" in t and "갖춘 것 2" in t
    assert "bin/console-move lg" in cmds(h) and "bin/console-move --check lg" not in cmds(h)


def test_blocked_items_are_counted_and_hide_the_move_box():
    h = checked(check([item("mem", "block", "메모리", "15GB", "lg 고치기에서 줄인다"), item("disk", "ok")]))
    assert "모자란 것 1" in plain(h) and 'href="#pc-edit-lg"' in h
    assert cmds(h) == ["bin/console-move --check lg", "bin/console-move --from-copy"] and "채운 뒤 다시 재 본다" in plain(h)


def test_warning_alone_is_shown_but_does_not_hold_the_move():
    h = checked(check([item("net", "warn", "연결", "무선", "유선 랜을 꽂는다")]))
    assert "유선 랜을 꽂는다" in plain(h) and "bin/console-move lg" in cmds(h)


@pytest.mark.parametrize("record", [
    check([item("disk", "ok")], speed={"why": "그 PC 에서 못 지었다"}),
    check([item("disk", "unknown", "디스크", "")]),
    check([]),
    check([item("disk", "ok")], ok=False),
    check([item("disk", "ok")], speed={"screens": {"issues": {"here": 10, "there": None}}, "verdict": "faster"}),
    {"pc": "lg", "at": NOW},
])
def test_anything_not_measured_is_never_counted_as_ready(record):
    h = checked(record)
    assert "못 쟀다" in plain(h) and "모자란 것이 없다" not in plain(h)
    assert "bin/console-move lg" not in cmds(h) and "bin/console-move --check lg" in cmds(h)


def test_slower_pc_says_so_and_offers_neither_box():
    h = checked(check([item("disk", "block", "디스크")], speed={"screens": {"issues": {"here": 1540, "there": 4710}}, "verdict": "slower"}))
    assert "지금보다 느리다" in plain(h) and "3.1배 느리다" in plain(h)
    assert cmds(h) == ["bin/console-move --from-copy"]


def test_same_speed_says_so_but_still_offers_the_move():
    h = checked(check([item("disk", "ok")], speed={"screens": {"issues": {"here": 1000, "there": 900}}, "verdict": "same"}))
    assert "빨라지지 않는다" in plain(h) and "bin/console-move lg" in cmds(h)


def test_busy_record_shows_waiting_and_a_stale_one_does_not_wait_forever():
    h = checked({"pc": "lg", "at": NOW - 130, "busy": True})
    assert "재는 중" in plain(h) and "3분째" in plain(h) and not any("check" in c for c in cmds(h))
    h = checked({"pc": "lg", "at": NOW - 3600, "busy": True})
    assert "재는 중" not in plain(h) and "bin/console-move --check lg" in cmds(h)


def test_the_latest_checked_pc_wins_over_rank_and_a_sometimes_pc_is_never_offered():
    other = pc("mini", rank=5)
    r = rec(checks={"mini": (check([item("disk", "ok")]), NOW), "x1": (check([], at=NOW + 50), NOW)})
    r["checks"]["mini"][0]["pc"] = "mini"
    h = render([HUB, LG, X1, other], r=r)
    assert "bin/console-move mini" in cmds(h) and not any("x1" in c for c in cmds(h))
    assert "bin/console-move --check lg" in cmds(render([HUB, LG, other]))


def test_record_texts_are_escaped():
    h = checked(check([item("disk", "block", "<b>x", "<script>", "<i>")]))
    assert "<script>" not in h and "<i>" not in h and "&lt;script&gt;" in h


# ── 옮기는 중, 진 것 ──────────────────────────────────────────────────────────

def step(name, at, done=None, note=""):
    return {"name": name, "at": at, "done_at": done, "note": note}


def ledger(end="", steps=(), **kw):
    return {"id": "m1", "from": "tower", "to": "lg", "gen": 1, "steps": list(steps), "end": end, **kw}


def test_moving_shows_five_rungs_and_hides_configurations_and_commands():
    m = ledger(steps=[step("prepare", NOW - 300, NOW - 200), step("hold", NOW - 125, None, "머지 1건을 기다린다")])
    h = render([HUB, LG], r=rec(move=(m, NOW)))
    assert "구성 옮기는 중 tower 에서 lg 로" in summary(h) and "1 / 5" in summary(h) and opened(h) and "data-busy" in h
    assert cmds(h) == [] and "pc-cfs" not in h and h.count("<li class=") == 5
    assert "머지 1건을 기다린다" in plain(h) and "3분째" in plain(h)


@pytest.mark.parametrize("name,at", [("stop", 2), ("send", 3), ("yield", 3), ("sit", 4), ("link", 5), ("go", 5)])
def test_ledger_step_names_map_to_the_five_rungs(name, at):
    h = render([HUB, LG], r=rec(move=(ledger(steps=[step(name, NOW)]), NOW)))
    assert f"{at} / 5" in summary(h)


def undone(age=0.0, at_step="sit", end="undone", steps=None):
    t = NOW - age
    steps = [step("hold", t - 500, t - 420), step("stop", t - 360, t - 300), step("sit", t - 200)] if steps is None else steps
    return (ledger(end, steps, why="lg 에서 이슈 상세가 안 열렸다(HTTP 500)", at_step=at_step), t)


def test_undone_move_stays_open_says_why_and_that_nothing_was_lost():
    h = render([HUB, LG], r=rec(move=undone()))
    t = plain(h)
    assert "옮기다 되돌렸다" in summary(h) and opened(h)
    assert "넷째 걸음에서 졌다: lg 에서 이슈 상세가 안 열렸다(HTTP 500)." in t and "6분 멈췄고" in t and "잃은 것은 없다" in t
    assert "bin/console-move --check lg" in cmds(h)


def test_undone_before_the_console_stopped_does_not_claim_a_stop():
    m = undone(at_step="hold", steps=[step("hold", NOW - 100)])
    assert "콘솔은 멈추지 않았다" in plain(render([HUB, LG], r=rec(move=m)))


def test_the_mark_goes_after_seven_days_or_after_a_later_check():
    old = render([HUB, LG], r=rec(move=undone(age=8 * 86400)))
    assert "옮기다 되돌렸다" not in summary(old) and not opened(old) and "넷째 걸음에서" in plain(old)
    later = render([HUB, LG], r=rec(move=undone(age=1000), checks={"lg": (check([item("d", "ok")]), NOW)}))
    assert "옮기다" not in plain(later)


def test_a_failed_move_that_had_stopped_the_console_is_never_called_fine():
    h = render([HUB, LG], r=rec(move=undone(age=30 * 86400, end="failed"), checks={"lg": (check([item("d", "ok")]), NOW)}))
    t = plain(h)
    assert "옮기다 졌다" in summary(h) and opened(h) and "그대로 돈다" not in t
    assert cmds(h) == ["bin/console-move --status", "bin/console-move --undo"]


# ── 사본으로 켰다 ──────────────────────────────────────────────────────────────

def copyrun(end="", waiting=({"pc": "x1", "why": ""},), done=("start",)):
    return {"at": NOW - 60, "from": "tower", "to": "lg", "copy_at": NOW - 700, "end": end, "waiting": list(waiting),
            "steps": [step(n, NOW - 60, NOW - 50) for n in done]}


FAR = (pc("lg", ssh="local", jobs="session"), pc("tower", jobs="session"), pc("x1", jobs="session"))


def test_started_from_a_copy_shows_four_rungs_the_red_mark_and_no_command():
    h = render(list(FAR), owner.Owner(True, 2, "c", ""), rec(copy=copyrun()))
    assert "구성 사본으로 켰다 관제소는 lg" in summary(h) and "새 발사를 멈춰 두었다" in summary(h) and opened(h)
    t = plain(h)
    assert cmds(h) == [] and "1 / 2" in t and "lg 는 되살렸다" in t and "x1 이 닿지 않아 기다린다" in t and 'href="#pc-edit-x1"' in h
    assert "tower 로 돌아가는 명령은 발사가 풀린 뒤" in t


def test_after_go_the_copy_started_console_never_offers_back():
    h = render(list(FAR[:2]) , MOVED, rec(copy=copyrun(end="done")))
    assert "bin/console-move --back" not in cmds(h)
    own = render([pc("lg", ssh="local"), pc("tower", jobs="session")], MOVED, rec(copy=copyrun(end="done")))
    assert "bin/console-move --back" not in cmds(own) and "--join" in plain(own) and "bin/console-move --check tower" in cmds(own)


# ── 못 읽은 기록 ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("own,r", [(ALONE, rec(move=(confline.BAD, NOW))), (ALONE, rec(copy=confline.BAD)),
                                   (owner.Owner(False, 0, "", "owner.json 이 깨졌다"), NONE)])
def test_unreadable_record_is_said_and_hides_every_command_but_status(own, r):
    h = render([HUB], own, r)
    assert "못 읽었다" in summary(h) and opened(h) and cmds(h) == ["bin/console-move --status"]


def test_unreadable_check_record_is_not_ready():
    h = render([HUB, LG], r=rec(checks={"lg": (confline.BAD, NOW)}))
    assert "못 쟀다" in plain(h) and "bin/console-move lg" not in cmds(h)


def test_records_reads_the_files_and_marks_the_broken_ones(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    assert wdhome.path("move").startswith(str(tmp_path))          # 운영의 `move/` 에 적지 않는다
    assert confline.records() == {"move": None, "copy": None, "checks": {}}
    d = wdhome.path("move")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "state.json"), "w") as f:
        f.write("{")
    with open(os.path.join(d, "copy.json"), "w") as f:
        json.dump([1], f)
    with open(os.path.join(d, "check-lg.json"), "w") as f:
        json.dump({"pc": "lg"}, f)
    got = confline.records()
    assert got["move"][0] is confline.BAD and got["copy"] is confline.BAD and got["checks"]["lg"][0] == {"pc": "lg"}


# ── 카드에 싣기 ──────────────────────────────────────────────────────────────

def full(name, **kw):
    return {"name": name, "ssh": f"me@{name}.invalid", "jobs": "run", "slots": 1, "session_slots": 0, "on_mode": "always", "only_on_power": 0,
            "only_on_net": "", "rank": 1, "wd_dir": "", "takes": True, "reasons": [], "reach": True, "sample": None, "off_until": None,
            "off_why": "", "busy": None, "note": "", "leaving": False, **kw}


def card(board, **kw):
    import pc_view
    return pc_view.settings_card("T", board, NOW, **kw)


def test_the_card_of_a_console_with_no_other_pc_is_what_it_was(monkeypatch):
    board = [full("tower", ssh="local")]
    before = card(board, copy_pc="lg")
    monkeypatch.setattr(confline, "card", lambda *a, **k: (False, ""))
    assert card(board, copy_pc="lg") == before and "pc-conf" not in before


@pytest.mark.parametrize("top", [False, True])
def test_the_line_sits_under_the_bands_except_while_moving(monkeypatch, top):
    import pc_view
    monkeypatch.setattr(confline, "card", lambda board, copy_pc="", now=None: (top, f"<i>LINE {copy_pc}</i>"))
    monkeypatch.setattr(pc_view, "_lost_bands", lambda *a: "<i>LOST</i>")
    monkeypatch.setattr(pc_view, "_failed_band", lambda *a: "<i>FAILED</i>")
    h = card([full("tower", ssh="local")], copy_pc="lg")
    order = [h.index(x) for x in ("card-head", "pc-lead", "LINE lg", "LOST", "FAILED", 'class="pc-reg"')]
    assert (order == sorted(order)) is top
    if not top:
        assert h.index("LOST") < h.index("FAILED") < h.index("LINE lg") < h.index('class="pc-reg"')


def test_a_record_that_breaks_the_reading_is_said_and_keeps_the_card(monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    os.makedirs(tmp_path / "move")
    (tmp_path / "move" / "state.json").write_text(json.dumps({"end": "", "steps": [{"name": ["x"]}]}))
    top, h = confline.card([HUB, LG], "lg", NOW)
    assert "못 읽었다" in summary(h) and cmds(h) == ["bin/console-move --status"] and not top


# ── 상태 줄과 이슈 목록의 머리 ───────────────────────────────────────────────

SESS = {"age": 3.0, "err": "", "n": 2, "busy": False, "level": ""}


def test_hold_shows_on_the_issue_list_head_and_the_status_bar_and_nothing_otherwise(monkeypatch, tmp_path):
    import datetime as dt

    import flow_view
    import hold
    import statusbar
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    now = dt.datetime.now()
    calm = statusbar._c_sess(SESS, now, lambda *a: False)
    assert flow_view._sink_band() == "" and "held" not in statusbar._sess(now) and "멈춰" not in calm
    hold.put("lg 로 옮기는 중 <", "console-move")
    head = flow_view._sink_band()
    assert "새 발사를 멈춰 두었다" in head and "lg 로 옮기는 중 &lt;" in head and 'href="/settings#pc-conf"' in head
    got = statusbar._sess(now)
    cell = statusbar._c_sess({**SESS, "held": got["held"]}, now, lambda *a: False)
    assert "새 발사를 멈춰 두었다" in plain(cell) and 'href="/settings#pc-conf"' in cell and "lg 로 옮기는 중" in cell


def test_a_move_whose_command_died_says_so_with_the_undo_command(monkeypatch, tmp_path):
    import copystate
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    assert wdhome.root() == str(tmp_path)
    os.makedirs(tmp_path / "move")
    born = copystate._proc_start(os.getpid())

    def drawn(**who):
        (tmp_path / "move" / "state.json").write_text(json.dumps(ledger(steps=[{"name": "sit", "at": NOW - 60, "done_at": ""}], **who)[0]
                                                                 if isinstance(ledger(), tuple) else ledger(steps=[{"name": "sit", "at": NOW - 60, "done_at": ""}], **who)))
        return confline.records()["move"][0]
    assert not drawn(pid=os.getpid(), born=born)["cut"]
    for who in ({"pid": os.getpid(), "born": "1"}, {"pid": 2 ** 22 + 5, "born": born}, {"pid": os.getpid()}):       # 다시 쓰인 pid, 죽은 pid, 때를 못 적은 것
        assert drawn(**who)["cut"]
    s = confline.derive(owner.Owner(True, 1, "tw", ""), [], {**confline.records(), "copy": None}, now=NOW)
    html = confline.line(s)
    assert "옮기다 끊겼다" in html and "bin/console-move --undo" in html and "옮기는 중" not in html


def test_a_console_that_never_moved_is_not_offered_a_way_back():
    hub = pc("tower", ssh="local", jobs="run")
    lg, x1 = pc("lg", jobs="session"), pc("x1", jobs="session", rank=4)
    first = ledger("undone", [step("hold", NOW - 90)], first=True)
    for board, own, r in (([hub, lg], ALONE, NONE), ([hub, lg, x1], ALONE, NONE), ([hub, lg], MOVED, rec(move=(first, NOW - 50)))):
        h = render(board, own, r)
        assert "관제소 따로" in summary(h) and "bin/console-move --back" not in cmds(h)
        assert "직접 주소는" not in plain(h) and "앞의 관제소 PC" not in plain(h)
        assert "tower" in plain(h) and "「받는 일」을 「세션까지」로 바꾼다" in plain(h) and "bin/console-move --check lg" in cmds(h)
    h = render([pc("lg", ssh="local"), pc("tower", jobs="session")], MOVED, rec(move=(ledger("done", []), NOW - 50)))      # 옮긴 근거가 있으면 되돌리는 명령이 선다
    assert "bin/console-move --back" in cmds(h) and "직접 주소는 tower 가 받아 넘긴다" in plain(h)


def test_a_slower_pc_with_something_missing_is_not_said_to_be_movable():
    slow = {"screens": {"issues": {"here": 1540, "there": 4710}}, "verdict": "slower"}
    lacking = plain(checked(check([item("disk", "block", "디스크")], speed=slow)))
    assert "모자란 것이 없으면" in lacking and "— 옮길 수는 있지만" not in lacking
    assert "— 옮길 수는 있지만" in plain(checked(check([item("disk", "ok", "디스크")], speed=slow)))


# ── 직접 주소를 누가 받나(이슈 #20913) ─────────────────────────────────────────

OWN = [pc("lg", ssh="local"), pc("tower", jobs="session")]
DOOR = {"bind": "192.0.2.7", "port": 8097}


def direct_said(direct, r=None):
    """「관제소 따로」의 글에서 직접 주소를 말하는 대목."""
    t = plain(render(OWN, MOVED, rec(move=(ledger("done", []), NOW - 50)) if r is None else r, direct=direct))
    assert "lg 는 화면과 DB 만 맡고 세션은 tower 가 돌린다." in t
    return t.split("세션은 tower 가 돌린다.")[1].split(" 관제소 PC 가 죽으면")[0].strip()


def test_the_line_says_who_takes_the_direct_address_now():
    assert direct_said("old") == "직접 주소는 tower 가 받아 넘긴다. tower 가 꺼지면 도메인으로 연다."
    assert direct_said("here") == "직접 주소는 lg 가 바로 받는다. tower 가 꺼져도 열린다."
    assert direct_said("other") == "직접 주소는 다른 PC 가 받아 넘긴다. 그 PC 가 꺼지면 도메인으로 연다."
    assert direct_said("unknown") == "직접 주소를 지금 어느 PC 가 받는지는 모른다. 안 열리면 도메인으로 연다."
    assert direct_said("") == ""


def test_the_previous_pc_is_named_only_when_the_move_record_says_so():
    """장부가 없거나 사본으로 켰으면 앞문이 앞의 PC 에 놓였는지 적힌 데가 없다."""
    assert direct_said("old", NONE).startswith("직접 주소는 다른 PC 가 받아 넘긴다")
    copied = rec(copy={"from": "tower", "to": "lg", "end": "done", "at": NOW, "steps": []})
    for direct in ("old", "other"):
        assert direct_said(direct, copied).startswith("직접 주소를 지금 어느 PC 가 받는지는 모른다")
    assert direct_said("here", copied) == "직접 주소는 lg 가 바로 받는다. tower 가 꺼져도 열린다."


@pytest.mark.parametrize("bind,redirect,mine,book,want", [
    ("127.0.0.1", "https://192.0.2.7:8097", (), {"front": DOOR, "url": "https://192.0.2.7:8097"}, "old"),
    ("127.0.0.1", "https://ops.invalid:8097", (), {"front": DOOR, "url": "https://ops.invalid:8097"}, "old"),           # 주소를 이름으로 적은 관제소
    ("192.0.2.7", "", ("192.0.2.7",), {"front": DOOR, "url": "https://192.0.2.7:8097"}, "here"),                       # 옮긴 뒤에 주소를 가져왔다
    ("192.0.2.7", "https://192.0.2.7:8097", ("192.0.2.7",), {"front": DOOR, "url": "https://192.0.2.7:8097"}, "here"),  # 옛 칸이 남았다
    ("0.0.0.0", "https://192.0.2.7:8097", ("192.0.2.7",), {"front": DOOR, "url": "https://192.0.2.7:8097"}, "here"),
    ("192.0.2.7", "", ("192.0.2.7",), {"front": None, "url": "https://192.0.2.7:8097"}, "here"),                       # 새 PC 가 이미 그 주소를 가졌다
    ("127.0.0.1", "", (), {"front": None, "url": ""}, ""),                                                          # 루프백에서만 듣는 관제소
    ("127.0.0.1", "", (), {"front": DOOR, "url": "https://192.0.2.7:8097"}, ""),                                     # 장부만 남았다
    ("127.0.0.1", "https://192.0.2.7:8097", (), {"front": None, "url": "https://192.0.2.7:8097"}, "other"),            # 두 번 옮겼다: 앞문은 더 앞의 PC 다
    ("127.0.0.1", "https://192.0.2.9:8097", (), {"front": DOOR, "url": "https://192.0.2.7:8097"}, "other"),            # 그 뒤 주소를 바꿨다
    ("198.51.100.3", "https://192.0.2.7:8097", (), {"front": DOOR, "url": "https://192.0.2.7:8097"}, "old"),           # 제 주소에서 듣지만 직접 주소는 앞문의 것이다
    ("127.0.0.1", "https://192.0.2.7:8097", ("192.0.2.7",), {"front": DOOR, "url": "https://192.0.2.7:8097"}, "unknown"),  # 주소만 오고 콘솔은 아직 안 듣는다
    ("127.0.0.1", "https://ops.invalid:8097", (), {"front": None, "url": "https://ops.invalid:8097"}, "unknown"),
    ("127.0.0.1", "https://192.0.2.7:8097", (), None, "other"),
    ("127.0.0.1", "https://192.0.2.7:8097", (), {"front": "깨진 꼴", "url": "https://192.0.2.7:8097"}, "other"),
])
def test_who_takes_the_address_comes_from_what_the_console_listens_to(monkeypatch, bind, redirect, mine, book, want):
    import config
    import front
    monkeypatch.setattr(config, "CONSOLE_BIND", bind)
    monkeypatch.setattr(config, "CONSOLE_REDIRECT", redirect)
    monkeypatch.setattr(front, "here", lambda a: front.address(a) in mine)
    assert confline.direct(None if book is None else (ledger("done", [], **book), NOW)) == want


def test_an_address_that_cannot_be_measured_is_unknown(monkeypatch):
    import config
    import front

    def broken(_a):
        raise front.Failed("못 쟀다")
    monkeypatch.setattr(config, "CONSOLE_BIND", "127.0.0.1")
    monkeypatch.setattr(config, "CONSOLE_REDIRECT", "https://192.0.2.7:8097")
    monkeypatch.setattr(front, "here", broken)
    assert confline.direct((ledger("done", [], front=DOOR, url="https://192.0.2.7:8097"), NOW)) == "unknown"
    assert confline.direct((confline.BAD, NOW)) == "unknown"


def test_the_card_reads_the_address_by_itself(monkeypatch, tmp_path):
    import config
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    os.makedirs(tmp_path / "move")
    (tmp_path / "move" / "state.json").write_text(json.dumps(ledger("done", [], front=DOOR, url="https://192.0.2.7:8097")))
    monkeypatch.setattr(owner, "state", lambda: MOVED)
    for bind, redirect, want in (("127.0.0.1", "https://192.0.2.7:8097", "직접 주소는 tower 가 받아 넘긴다"), ("192.0.2.7", "", "직접 주소는 lg 가 바로 받는다")):
        monkeypatch.setattr(config, "CONSOLE_BIND", bind)
        monkeypatch.setattr(config, "CONSOLE_REDIRECT", redirect)
        assert want in plain(confline.card(OWN, "", NOW)[1])
