"""배치 세션을 띄우는 동안과 그 뒤(이슈 #20676 판 6) — 띄우는 중이라는 줄, 도중에 죽은 회차의 정산, 잠깐의 거절, 느린 PC 의 몫, 까닭을 보이는 답."""
import json

import pytest

import batch
import config
import dispatch
import errand
import farside
import merge_queue
import mergehome
import pclink
import repo_jobs
import sessguard
import tracker
import work
from tests.test_home_batch import BG, conn, declared, w  # noqa: F401 — 같은 관제소의 픽스처

MON = "2026-12-28T09:01:00"


def rows(conn, w):
    return tracker.batch_runs(conn, job_id=w.job["id"])


class Cut(BaseException):
    """배치 유닛이 시한에 끊겼다."""


@pytest.fixture
def site(w, conn, monkeypatch):
    w.sched = conn.execute("INSERT INTO batch_schedule(job_id,dow,at,enabled,created,updated) VALUES(?,'*','09:00',1,'','')", (w.job["id"],)).lastrowid
    conn.commit()
    w.clock, w.undone, w.told = MON, [], []
    monkeypatch.setattr(tracker, "_now", lambda: w.clock)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    monkeypatch.setattr(mergehome, "_others", lambda: True)
    monkeypatch.setattr(batch.notify, "emit", lambda *a, **k: w.told.append((a[1], k.get("body", ""))))
    monkeypatch.setitem(batch.GATES, "push_session_idle", batch.push_session_idle)
    w.item.update(gate="push_session_idle", on_undone=w.undone.append)
    w.fire = lambda turn=None, **kw: batch._fire(conn, w.job, tracker.batch_schedules(conn, w.job["id"]), w.clock, turn=turn, **kw)
    w.last = lambda: tracker.batch_schedules(conn, w.job["id"])[0]["last_run"]
    return w


def cut(w):
    def die():
        raise Cut
    w.said = die
    with pytest.raises(Cut):
        w.fire()
    w.said = lambda: (0, f"backgrounded · {BG}")


def wrote(conn, w, state, result=None, *, run=True, pc="w1", at=None):
    """띄우던 회차가 남긴 일 한 행."""
    p = {"display": "batch-zz-push"}
    if pc:
        p |= {"pc": pc, "ask": "a" * 32, "tie": {"batch": w.job["id"], **({"run": rows(conn, w)[0]["id"]} if run else {})}}
    conn.execute("INSERT INTO work(kind,state,payload,result,executor_id,created,updated) VALUES('session',?,?,?,'local',?,?)",
                 (state, json.dumps(p), json.dumps(result or {}), at or w.clock, at or w.clock))
    conn.commit()


def later(w, monkeypatch, sec):
    import datetime
    at = datetime.datetime.fromisoformat(MON) + datetime.timedelta(seconds=sec)
    w.clock = at.isoformat(timespec="seconds")
    monkeypatch.setattr(work, "_now", lambda off=0: (at + datetime.timedelta(seconds=off)).isoformat(timespec="seconds"))


# ── 띄우는 중이라는 줄 ───────────────────────────────────────────────────────

def test_the_mark_stands_before_the_home_is_chosen_and_becomes_the_result(site, conn, monkeypatch):
    seen = []
    monkeypatch.setattr(mergehome, "where", lambda repo: seen.append(rows(conn, site)[0]["detail"]) or "w1")
    monkeypatch.setattr(config, "repos_reload", lambda: seen.append("reload"))
    assert site.fire()[0] is True
    assert seen[0] == "reload" and tracker.LAUNCHING in seen[1]
    (row,), (_p, kw) = rows(conn, site), site.launched[0]
    assert row["detail"].split("\n")[1].split(" · ")[0] == "w1 에서"
    assert tracker.launch_bg_id(row["detail"]) == BG and kw["tie"] == {"batch": site.job["id"], "run": row["id"]}
    assert tracker.batch_job(conn, site.job["id"])["last_status"] == row["detail"]


def test_a_second_launch_steps_back_while_the_first_is_on_its_way(site, conn):
    inside = []

    def slow():
        inside.append(batch.run_one(site.job["id"], now=MON))
        return 0, f"backgrounded · {BG}"
    site.said = slow
    assert site.fire()[0] is True                       # 제 줄에는 안 걸린다
    assert inside[0][0] is None and batch.LAUNCH_PENDING in inside[0][1] and len(site.launched) == 1


def test_a_console_with_no_other_pc_writes_one_row_as_before(site, conn, monkeypatch):
    monkeypatch.setattr(errand, "used", lambda: False)
    monkeypatch.setattr(mergehome, "_others", lambda: False)
    monkeypatch.setattr(errand, "_mark_used", lambda: pytest.fail("표시를 남겼다"))
    site.home = ""
    seen = []
    site.said = lambda: seen.append(rows(conn, site)) or (0, f"backgrounded · {BG}")
    assert site.fire()[0] is True and seen == [[]] and len(rows(conn, site)) == 1
    assert " 에서" not in rows(conn, site)[0]["detail"]


# ── 도중에 죽은 회차 ─────────────────────────────────────────────────────────

def test_a_cut_launch_holds_the_next_until_that_pc_is_asked(site, conn, monkeypatch):
    cut(site)
    wrote(conn, site, "uncertain")
    later(site, monkeypatch, 7200)                      # 아무리 지나도 모르는 것은 모르는 것이다
    batch.settle_launching(conn)
    assert batch.push_session_idle(job=site.job)[0] is False and site.undone == []
    tie = {"batch": site.job["id"], "run": rows(conn, site)[0]["id"]}
    for _ in range(2):
        batch.settle_launch(conn, tie, True, f"세션 {BG} 발사")
    (row,) = rows(conn, site)
    assert (row["ok"], tracker.launch_bg_id(row["detail"])) == (1, BG) and site.undone == site.told == []


@pytest.mark.parametrize("state, result, ok, text, undone", [
    ("done", {"id8": BG}, 1, f"세션 {BG} 발사\nw1 에서", 0),
    ("refused", {"reason": "w1: 너무 늦었다"}, 0, "띄우지 않았다", 1),
    ("failed", {"error": "모른다", "unknown": True}, 0, "떴는지 끝내 모른다", 0)])
def test_what_the_ledger_knows_ends_the_row(site, conn, monkeypatch, state, result, ok, text, undone):
    cut(site)
    wrote(conn, site, state, result)
    later(site, monkeypatch, 0)          # 진짜 시계로 재면 MON 이 지난 날부터 「띄운 쪽이 적을 틈」이 이미 지난 것이 된다
    batch.settle_launching(conn)
    assert tracker.LAUNCHING in rows(conn, site)[0]["detail"]          # 띄운 쪽이 적을 틈을 준다
    later(site, monkeypatch, 90)
    batch.settle_launching(conn)
    batch.settle_launching(conn)
    (row,) = rows(conn, site)
    assert row["ok"] == ok and text in row["detail"] and len(site.undone) == undone
    assert batch.push_session_idle(job=site.job)[0] is True or state == "done"
    if undone:
        assert site.undone[0]["batch"] == site.job["id"] and site.undone[0]["pc"] == "w1" and "띄우지 않았다" in site.told[0][1]


def test_nothing_was_ever_sent(site, conn, monkeypatch):
    cut(site)
    later(site, monkeypatch, 300)
    batch.settle_launching(conn)
    assert tracker.LAUNCHING in rows(conn, site)[0]["detail"]
    later(site, monkeypatch, 700)
    batch.settle_launching(conn)
    assert "띄우기 앞에서 끊겼다" in rows(conn, site)[0]["detail"] and len(site.undone) == len(site.told) == 1


@pytest.mark.parametrize("alive, text, undone", [(True, f"세션 {BG} 발사", 0), (False, "끝내 모른다", 0), (None, tracker.LAUNCHING, 0)])
def test_a_launch_on_the_console_pc_is_looked_up_in_its_live_list(site, conn, monkeypatch, alive, text, undone):
    site.home = ""
    cut(site)
    wrote(conn, site, "started", pc="")

    def live(*a, **k):
        if alive is None:
            raise sessguard.RegistryError("못 읽었다")
        return [{"bg": BG, "name": "batch-zz-push", "pc": "", "started_at": 1e14}] if alive else [
            {"bg": BG, "name": "batch-zz-push", "pc": "", "started_at": 1}]
    monkeypatch.setattr(sessguard, "registry_rows", live)
    later(site, monkeypatch, 700)
    batch.settle_launching(conn)
    assert text in rows(conn, site)[0]["detail"] and len(site.undone) == undone


def test_a_launch_with_no_row_gets_one_and_only_one(site, conn):
    for _ in range(2):
        batch.settle_launch(conn, {"batch": site.job["id"]}, True, f"세션 {BG} 발사")
    assert [tracker.launch_bg_id(r["detail"]) for r in rows(conn, site)] == [BG]


def test_many_folded_rows_do_not_hide_the_unknown_one(site, conn):
    rid = tracker.batch_mark_run(conn, site.job["id"], None, "", False, batch.LAUNCH_UNSURE + "w1")
    other = tracker.batch_mark_run(conn, site.job["id"], None, "", False, batch.LAUNCH_UNSURE + "w1 둘째")
    for _ in range(30):
        tracker.batch_mark_run(conn, site.job["id"], None, "", True, "게이트 — 발사 안 함: 앞 회차")
    assert batch.push_session_idle(job=site.job)[0] is False
    batch.settle_launch(conn, {"batch": site.job["id"], "run": rid}, True, f"세션 {BG} 발사")
    assert tracker.launch_bg_id(tracker.batch_run_get(conn, rid)["detail"]) == BG
    assert batch.LAUNCH_UNSURE in tracker.batch_run_get(conn, other)["detail"]


def test_the_mark_of_an_unknown_launch_carries_its_number(site, conn, monkeypatch):
    notes = []
    monkeypatch.setitem(batch.AFTER_LAUNCH, "zz_mark", lambda note="": notes.append(note))
    site.item["after_launch"] = "zz_mark"

    def lost():
        raise errand.Unsure("launch", 15, "답이 끊겼다")
    site.said = lost
    assert site.fire()[0] is False
    assert notes == [f"launch={rows(conn, site)[0]['id']} 떴는지 모른다(w1)"]


def test_a_mark_that_cannot_be_taken_back_is_said_and_does_not_hold_the_row(site, conn):
    def broken(_tie):
        raise OSError("못 지웠다")
    site.item["on_undone"] = broken
    cut(site)
    batch.settle_launch(conn, {"batch": site.job["id"], "run": rows(conn, site)[0]["id"]}, False, "띄우지 않았다", undone=True)
    assert "발사 표식을 못 걷었다" in rows(conn, site)[0]["detail"] and batch.push_session_idle(job=site.job)[0] is True


@pytest.mark.parametrize("sec, text, undone, stamped", [
    (700, f"세션 {BG} 발사\nw1 에서", False, True), (700, "떴는지 끝내 모른다 — 끊겼다", False, True), (700, "띄우지 않았다", True, False),
    (90000, f"세션 {BG} 발사", False, False)], ids=["떴다", "끝내 모른다", "안 떴다", "하루 뒤에 알았다"])
def test_a_cut_launch_that_did_start_is_stamped_when_it_is_known(site, conn, monkeypatch, sec, text, undone, stamped):
    """끊긴 회차는 표식을 못 찍었다. 하루 뒤의 표식은 그 사이의 다른 빨강에 찍히니 안 찍는다."""
    notes = []
    monkeypatch.setitem(batch.AFTER_LAUNCH, "zz_mark", lambda note="": notes.append((note, tracker.launch_open(rows(conn, site)[0]["detail"]))))
    site.item["after_launch"] = "zz_mark"
    cut(site)
    later(site, monkeypatch, sec)
    for _ in range(2):
        batch.settle_launch(conn, {"batch": site.job["id"], "run": rows(conn, site)[0]["id"]}, not undone, text, undone=undone)
    assert [open_ for _note, open_ in notes] == ["going"] * stamped         # 줄이 끝나기 앞이다
    assert not any("\n" in n or n.endswith("떴는지 모른다(w1)") for n, _ in notes)      # 표식은 한 줄에 하나다


@pytest.mark.parametrize("text", ["빨강 2건 — AssertionError: '" + tracker.LAUNCH_OPEN + "'", "tests/x.py: " + tracker.LAUNCH_UNSURE + "w1 가",
                                  "[다른 표지] " + tracker.LAUNCH_OPEN, tracker.LAUNCH_OPEN + " 를 본 시험이 졌다"])
def test_a_result_that_quotes_the_marker_is_no_launch(site, conn, monkeypatch, text):
    before = tracker.batch_run_top(conn, site.job["id"])
    rid = tracker.batch_mark_run(conn, site.job["id"], None, "", True, text)
    later(site, monkeypatch, 7200)
    batch.settle_launching(conn)
    row = tracker.batch_run_get(conn, rid)
    assert (row["ok"], row["detail"], site.told) == (1, text, []) and batch.push_session_idle(job=site.job)[0] is True
    assert not tracker.batch_launch_since(conn, site.job["id"], before) and tracker.batch_far_idle(row) == ""


@pytest.mark.parametrize("mark", ["", "[수동] ", merge_queue.PUSH_HISTORY_MARK])
@pytest.mark.parametrize("text, how", [(tracker.LAUNCH_OPEN, "going"), (tracker.LAUNCH_UNSURE + "w1 가 답하지 않았다\n둘째 줄", "unsure")])
def test_the_marker_is_known_behind_every_mark(site, conn, mark, text, how):
    tracker.batch_mark_run(conn, site.job["id"], None, "", how == "going", mark + text)
    assert tracker.launch_open(mark + text) == how and len(tracker.batch_launches_open(conn)) == 1
    batch.settle_launch(conn, {"batch": site.job["id"], "run": rows(conn, site)[0]["id"]}, True, f"세션 {BG} 발사")
    assert rows(conn, site)[0]["detail"] == f"{mark}세션 {BG} 발사"


def test_a_job_declared_by_the_repo_takes_its_mark_back(declared, site, conn, monkeypatch):
    monkeypatch.setattr(batch, "_repo_task", lambda job: (repo_jobs.Task("schedule", "t", "t", "plugin", "zz.zz-push", "", (), 60, False, None), "/x", ""))
    batch.settle_launch(conn, {"batch": declared.job["id"]}, False, "띄우지 않았다", undone=True)
    assert len(site.undone) == 1


def test_one_broken_row_does_not_stop_the_settling(site, conn, monkeypatch):
    bad, good = (tracker.batch_mark_run(conn, site.job["id"], None, "", True, tracker.LAUNCH_OPEN) for _ in range(2))
    conn.execute("UPDATE batch_run SET at='' WHERE id=?", (bad,))
    conn.commit()
    real = tracker.batch_launch_work
    monkeypatch.setattr(tracker, "batch_launch_work", lambda c, run, *a: real(c, run, *a) if run != bad else 1 / 0)
    later(site, monkeypatch, 700)
    batch.settle_launching(conn)
    assert tracker.LAUNCHING in tracker.batch_run_get(conn, bad)["detail"] and "끊겼다" in tracker.batch_run_get(conn, good)["detail"]


def test_the_wait_names_the_pc_that_must_answer(site, conn):
    cut(site)
    wrote(conn, site, "uncertain")
    assert "등록에서 지운다" not in batch.push_session_idle(job=site.job)[1]
    site.away = "w1 이 닿지 않는다"
    why = batch.push_session_idle(job=site.job)[1]
    assert batch.LAUNCH_PENDING in why and "w1 이 닿지 않는다" in why and "등록에서 지운다" in why


# ── 잠깐의 거절 ──────────────────────────────────────────────────────────────

def off(code, why="w1: 코드를 맞추는 중이다"):
    res = dispatch.PutOff(("x", 2, "refused: " + why))
    res.code = code
    return res


def test_a_passing_refusal_gives_the_slot_back_and_keeps_one_line(site, conn, monkeypatch):
    site.said = lambda: off("version")
    for sec in (0, 600, 1200):
        later(site, monkeypatch, sec)
        assert site.fire()[0] is None and site.last() is None
    (row,) = rows(conn, site)
    assert row["ok"] == 1 and row["detail"].endswith(batch.PUT_OFF) and row["at"] == MON
    site.said = lambda: (0, f"backgrounded · {BG}")
    assert site.fire()[0] is True and site.last()


def test_an_hour_of_refusals_fails_once(site, conn, monkeypatch):
    site.said = lambda: off("busy")
    got = []
    for sec in (0, 1800, 3660, 4200):
        later(site, monkeypatch, sec)
        got.append(site.fire()[0])
    assert got == [None, None, False, None] and len(site.launched) == 3
    (row,) = rows(conn, site)
    assert row["ok"] == 0 and "접는다" in row["detail"]


def test_a_pc_that_is_away_uses_the_slot(site, conn):
    site.said = lambda: off("away")
    assert site.fire()[0] is None and site.last()


ROADS = {"코드를 맞추는 중": ({"alive": True, "state": pclink.LINKED, "errand": {"up": False, "why": "코드가 다르다"}}, True),
         "길이 열려 있다": ({"alive": True, "state": pclink.LINKED, "errand": {"up": True}}, False),
         "다리가 끊겼다": ({"alive": True, "state": pclink.CUT, "errand": {"up": False}}, False),
         "다리가 죽었다": ({"alive": False, "state": pclink.LINKED, "errand": {"up": False}}, False), "다리가 없다": (None, False)}


@pytest.fixture(params=ROADS)
def road(request, monkeypatch):
    row, back = ROADS[request.param]
    monkeypatch.setattr(pclink, "links", lambda: [{"name": "lg", **ROADS["코드를 맞추는 중"][0]}] + ([{"name": "w1", **row}] if row else []))
    return back


@pytest.mark.parametrize("late", [False, True], ids=["보내기 앞", "보낸 뒤"])
def test_only_a_closed_road_on_a_live_link_gives_the_slot_back(site, conn, road, late):
    """배포 뒤 코드를 맞추는 동안 다리는 이어진 채 부탁만 안 받는다. 꺼졌거나 끊긴 PC 는 그 회차를 쓴다."""
    if late:
        site.said = lambda: off("away")
    else:
        site.away = "w1 에 지금 일을 시킬 수 없다"
    assert site.fire()[0] is None and (site.last() is None) is road
    assert rows(conn, site)[0]["detail"].endswith(batch.PUT_OFF) is road


@pytest.mark.parametrize("late", [False, True], ids=["보내기 앞", "보낸 뒤"])
def test_a_declared_job_follows_the_same_road(declared, monkeypatch, road, late):
    if late:
        def no(*a, **k):
            raise errand.Refused("away", "w1 이 닿지 않는다")
        monkeypatch.setattr(errand, "call", no)
    else:
        declared.away = "w1 에 지금 일을 시킬 수 없다"
    ok, _detail, burn = batch._launch(declared.job, {"id": None, "dow": "*", "at": "09:00"})
    assert (ok, burn) == (None, not road)


def test_refusals_of_short_slots_add_up_to_one_failure(site, conn, monkeypatch):
    """슬롯의 사이가 한 시간보다 짧아도 한 시간을 넘기면 한 번 진다. 묵은 줄은 잇지 않는다."""
    put = lambda sec, slot: later(site, monkeypatch, sec) or batch._put_off(conn, site.job, 7, slot, "", batch.FAR_SKIP + "w1", None)[2]
    assert [put(i * 1800, f"s{i}") for i in range(4)] == [False, False, True, False] and len(rows(conn, site)) == 2
    assert put(86400, "내일") is False and len(rows(conn, site)) == 3


def test_the_name_of_the_refusal_reaches_the_batch(monkeypatch):
    import gather

    def lead(*a, **k):
        raise farside.Failed("코드가 다르다", "version")
    monkeypatch.setattr(gather, "lead", lead)
    monkeypatch.setattr("repos.longest_match", lambda *a: "edge")
    with pytest.raises(errand.Refused) as e:
        dispatch._lead("w1", "/srv/edge")
    assert (e.value.code, e.value.cause) == ("away", "version")


# ── 느린 PC ──────────────────────────────────────────────────────────────────

def test_a_silent_pc_is_asked_once_a_pass_by_declared_jobs(declared, conn, monkeypatch):
    asked = []

    def mute(pc, name, args, **kw):
        asked.append(pc)
        raise errand.Unsure(name, 1, "답이 없다")
    monkeypatch.setattr(errand, "call", mute)
    turn = batch._FarTurn()
    got = [batch._send_repo_job(declared.job, "w1", "", None, "", None, 60, turn) for _ in range(8)]
    assert len(asked) == 1 and got[0][0] is True and all(g[0] is None and g[2] is False for g in got[1:])
    assert "떴는지 모른다" not in got[0][1]
    batch._send_repo_job(declared.job, "w1", "", None, "", None, 60, batch._FarTurn())     # 사람이 누른 것은 제 몫이다
    assert len(asked) == 2


def test_a_slow_launch_uses_the_pass_share(site, conn, monkeypatch):
    turn, clock = batch._FarTurn(), [0.0]
    monkeypatch.setattr(batch.time, "monotonic", lambda: clock[0])

    def slow():
        clock[0] += 40
        return 0, f"backgrounded · {BG}"
    site.said = slow
    assert batch._launch(site.job, {"id": None, "dow": "*", "at": "09:00"}, turn=turn)[0] is True
    ok, detail, burn = batch._launch(site.job, {"id": None, "dow": "*", "at": "09:00"}, turn=turn)
    assert (ok, burn) == (None, False) and "몫을 다 썼다" in detail and len(site.launched) == 1
    assert turn.shut("lg")                              # 회차의 몫은 PC 하나가 아니라 모두의 것이다
    assert batch._launch(site.job, {"id": None, "dow": "*", "at": "09:00"})[0] is True


# ── 화면의 답 ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("detail, shown", [
    (batch.FAR_SKIP + "w1 이 지금 닿지 않는다", "w1 이 지금 닿지 않는다"),
    (batch._GATE_PREFIX + "발사 안 함: " + batch.LAUNCH_PENDING + " — 5분 점검", batch.LAUNCH_PENDING),
    ("다른 실행이 이 슬롯을 방금 먼저 처리했다", None),
    (batch._GATE_PREFIX + "발사 안 함: 진행 중인 push 세션 ab12cd34 이 있다", None)])
def test_the_screens_say_why_nothing_was_sent(monkeypatch, detail, shown):
    monkeypatch.setattr(batch, "run_one", lambda *a, **k: (None, detail))
    monkeypatch.setattr(batch, "catalog_job_id", lambda key: 7)
    monkeypatch.setattr(merge_queue, "push_spec", lambda repo: {"how": "batch", "job": "zz-push"})
    monkeypatch.setattr(merge_queue, "push_pending", lambda repo: (1, ""))
    pushed = merge_queue.handle_push({"confirm": ["1"], "repo": ["edge"]})
    assert pushed[0] == (503 if shown else 200)             # 수리 세션은 200 을 근무 창 밖으로 읽는다
    for body, loc in (batch.handle_run(7, {"confirm": ["1"]})[1:], pushed[1:]):
        assert (shown in body and not loc) if shown else ("raced=" in loc or "gated=" in loc)


# ── 그 밖 ────────────────────────────────────────────────────────────────────

def test_a_declared_plugin_job_of_another_pc_is_not_run_here(declared, monkeypatch):
    ran = []
    monkeypatch.setitem(batch.CATALOG, "zz-cmd", {"name": "x", "action": "command", "plugin": "zz", "run": "zz", "where": "home", "repo": "edge"})
    monkeypatch.setattr(batch, "_command_item", lambda *a: ran.append(1) or (True, "돌았다"))
    monkeypatch.setattr(batch, "_repo_task", lambda job: (repo_jobs.Task("schedule", "t", "t", "plugin", "zz.zz-cmd", "", (), 60, False, None), "/x", ""))
    ok, detail, _burn = batch._launch(declared.job, {"id": None, "dow": "*", "at": "09:00"})
    assert ok is False and "w1" in detail and ran == []
    declared.home = ""
    assert batch._launch(declared.job, {"id": None, "dow": "*", "at": "09:00"})[0] is True and ran == [1]


def test_an_unregistered_repo_alone_does_not_read_the_registry(monkeypatch):
    monkeypatch.setattr(mergehome, "_others", lambda: False)
    monkeypatch.setattr(mergehome, "where", lambda repo: pytest.fail("등록 표를 읽었다"))
    assert batch._home_pc("no-such-repo") == ""


@pytest.mark.parametrize("argv, yes", [(["bin/main-check"], True), (["env", "A=1", "bin/main-check", "--x"], True), (["python3", "/srv/w/bin/main-check"], True),
                                       (["bash", "-c", "cd x && bin/main-check"], True), (["bin/main-check-lite"], False), (["bin/other"], False)])
def test_a_publishing_command_is_known_behind_other_words(argv, yes):
    assert repo_jobs.publishes(argv) is yes
