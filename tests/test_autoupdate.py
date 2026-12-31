"""새 버전 저절로 깔기(이슈 #20877, 설계서 `specs/2026-12-31-auto-update-20877-design.md` 3·5·6·7절) — `autoupdate`.

읽기 재료(갈래, 최신 번호, 도는 일)는 갈아 끼우고 실행 기록과 `auto.json` 은 임시 상태 폴더의 진짜 파일로 쓴다. 가짜 `start` 는 진짜
`new_run` 으로 기록을 만들고 실행기의 끝은 시험이 `update` 로 적는다. 시각은 모두 `now` 로 넘긴다."""
import datetime
import json
import os
import types

import pytest

import autoupdate
import defaults
import hold
import merge_worker
import notifications
import notify
import tracker
import typingmark
import updateinfo
import updaterun


def at(day, hm="03:00"):
    """2027-01-<day> <hm>(이 PC 의 로컬 시각) → 초."""
    return int(datetime.datetime.strptime(f"2027-01-{day:02d} {hm}", "%Y-%m-%d %H:%M").timestamp())


@pytest.fixture
def w(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wdhome"))
    monkeypatch.setattr(merge_worker, "LOCK_DIR", str(tmp_path / "locks"))
    box = types.SimpleNamespace(kind="public", channel="public", cur=10, latest=13, newer=None, busy=[], typing=False, block="", fixed="",
                                checks=[], sent=[], lose=False, starts=0, now=0)

    def newer():
        return box.latest > box.cur if box.newer is None else box.newer
    monkeypatch.setattr(updateinfo, "branch", lambda dst=None: {"kind": box.kind, "channel": box.channel, "team": False, "deploy_dir": ""})
    monkeypatch.setattr(updateinfo, "status", lambda conn=None: {
        "branch": box.kind, "channel": box.channel, "current": {"number": box.cur}, "latest": {"number": box.latest}, "newer": newer()})
    monkeypatch.setattr(updateinfo, "check_now", lambda now=None, wait=False: box.checks.append(now))
    monkeypatch.setattr(hold, "busy", lambda conn: list(box.busy))
    box.naps = []
    monkeypatch.setattr(autoupdate, "_nap", box.naps.append)
    monkeypatch.setattr(typingmark, "recent", lambda now=None: box.typing)
    monkeypatch.setattr(updaterun, "precheck", lambda: box.block)
    monkeypatch.setattr(updaterun, "fixed_why", lambda: box.fixed)

    def start(by=""):
        rec = updaterun.new_run("public", f"r{box.cur}", f"r{box.latest}", 24, frm_full=box.cur, to_full=box.latest, now=box.now,
                                channel=box.channel, **({"by": by} if by else {}))
        box.starts += 1
        if box.lose:
            updaterun.update(rec["id"], cause=updaterun.LOCK)
            end(rec["id"], box.now + 1, "다른 배포가 돌고 있다")
        return "띄웠다", 0
    box.start = start
    monkeypatch.setattr(updaterun, "start", start)

    def end(run_id, when, why=None, step=4):
        state = updaterun.DONE if why is None else updaterun.FAILED
        return updaterun.update(run_id, state=state, ended=updateinfo._now_iso(when), why=why or "", step=step)

    def finish(when, why=None, step=4):
        """마지막 기록을 닫는다 — `why` 를 주면 실패다."""
        rec = end(updaterun.latest()["id"], when, why, step)
        if why is None:
            box.cur = rec["to_full"]
        return rec
    box.finish = finish

    def manual(when, to, why=None):
        updaterun.new_run("public", f"r{box.cur}", f"r{to}", None, frm_full=box.cur, to_full=to, now=when)
        return finish(when + 60, why)
    box.manual = manual

    monkeypatch.setattr(notify, "_dispatch", lambda note: box.sent.append(note) or True)

    def tick(when):
        box.now = when
        return autoupdate.tick(when)
    box.tick = tick
    put("update.auto_install", "1")
    quiet("00:00", "00:00")          # 조용시간 없음
    return box


def put(key, value):
    c = tracker.connect()
    try:
        tracker.setting_set(c, key, value)
    finally:
        c.close()


def quiet(start, end):
    put("notify.quiet_from", start)
    put("notify.quiet_to", end)


def rows():
    c = tracker.connect()
    try:
        return [tuple(r) for r in c.execute("SELECT kind, title, body, url FROM notification ORDER BY id")]
    finally:
        c.close()


def line(when):
    c = tracker.connect()
    try:
        return autoupdate.line(c, updateinfo.status(c), when)
    finally:
        c.close()


# ── 시간대 ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("hm, inside", [("02:59", False), ("03:00", True), ("04:59", True), ("05:00", False)])
def test_window_edges(hm, inside):
    got = autoupdate.window_at(at(1, hm), "03:00", 2)
    assert got == (("2027-01-01", at(1), at(1, "05:00")) if inside else None)


def test_window_over_midnight_is_named_after_the_day_it_started():
    assert autoupdate.window_at(at(2, "01:59"), "23:00", 3) == ("2027-01-01", at(1, "23:00"), at(2, "02:00"))
    assert autoupdate.window_at(at(2, "02:00"), "23:00", 3) is None
    assert autoupdate.window_at(at(2, "23:00"), "23:00", 3)[0] == "2027-01-02"


def test_next_window_is_the_first_to_start_after_now():
    assert autoupdate.next_window(at(1, "02:59"), "03:00", 2)[0] == "2027-01-01"
    assert autoupdate.next_window(at(1), "03:00", 2) == ("2027-01-02", at(2), at(2, "05:00"))


# ── 차례 ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", ["author", "unknown"])
def test_only_public_installs(w, kind):
    w.kind = kind
    assert w.tick(at(1)) == "skip:branch" and not w.checks and not w.starts


def test_factory_value_is_off(w):
    put("update.auto_install", "0")
    assert w.tick(at(1)) == "skip:off" and not w.checks and not w.starts


def test_outside_the_window_asks_nothing(w):
    assert w.tick(at(1, "02:55")) == "skip:window" and not w.checks and not w.starts


def test_starts_once_in_a_window(w):
    assert w.tick(at(1)) == "started"
    st = autoupdate.read_state()
    assert (st["window"], st["run"], st["wait"]) == ("2027-01-01", updaterun.latest()["id"], None)
    assert w.tick(at(1, "03:05")) == "skip:begun"          # 도는 중
    w.finish(at(1, "03:06"))
    w.latest = 14
    assert w.tick(at(1, "03:10")) == "skip:begun"          # 끝난 뒤 또 새 발행
    assert w.tick(at(2)) == "started" and w.starts == 2


def test_nothing_to_install(w):
    w.latest = 10
    assert w.tick(at(1)) == "skip:same" and not w.starts


def test_checks_in_the_window_even_when_auto_check_is_off(w):
    put("update.auto_check", "0")
    updateinfo._write_check({"latest": 13, "notes": None, "at": updateinfo._now_iso(at(1, "02:29")), "error": "", "ok_at": ""})
    w.tick(at(1))
    assert w.checks == [at(1)]


def test_does_not_ask_again_within_the_check_interval(w):
    updateinfo._write_check({"latest": 13, "notes": None, "at": updateinfo._now_iso(at(1, "02:50")), "error": "", "ok_at": ""})
    assert w.tick(at(1)) == "started" and not w.checks


def test_an_unreachable_public_repo_waits_instead_of_failing_the_version(w, monkeypatch):
    chk = {**updateinfo._empty_check(), "latest": 13, "at": updateinfo._now_iso(at(1, "02:50")), "error": ""}
    monkeypatch.setattr(updateinfo, "read_check", lambda: chk)
    monkeypatch.setattr(updateinfo, "check_now", lambda now=None, wait=False: w.checks.append(now))
    chk["error"] = "공개 저장소에 닿지 못했다 — Could not resolve host"
    assert w.tick(at(1)) == "wait:block" and w.checks == [at(1)]         # 간격 안이어도 진 확인은 다시 해 본다
    assert autoupdate.read_state()["wait"]["what"] == "공개 저장소에 닿지 못했다" and w.starts == 0
    w.latest = 10
    assert w.tick(at(1, "03:05")) == "skip:same"
    w.latest, chk["error"] = 13, ""
    assert w.tick(at(1, "03:10")) == "started"


def test_team_follows_the_last_known_version_when_the_check_failed(w, monkeypatch):
    w.channel = "team"
    monkeypatch.setattr(updateinfo, "read_check", lambda: {**updateinfo._empty_check("team"), "latest": 13, "error": "팀 서버에 닿지 못했다"})
    assert w.tick(at(1)) == "started"


def test_busy_waits_then_starts(w):
    w.busy = ["머지 watchdog", "배포"]
    assert w.tick(at(1)) == "wait:busy" and not w.starts
    assert autoupdate.read_state()["wait"] == {"at": at(1), "window": "2027-01-01", "kind": "busy", "what": "머지"}
    w.busy = []
    assert w.tick(at(1, "03:05")) == "started" and autoupdate.read_state()["wait"] is None


def test_a_program_that_ends_in_seconds_is_not_busy(w, monkeypatch):
    """머지 워커와 배치의 타이머도 5분 박자라 할 일 없는 회차가 이 점검과 같은 초에 뜬다 — 그것을 세면 시간대를 통째로 놓칠 수 있다."""
    looks = [["프로그램 merge_worker.py (pid 7)"], ["머지 watchdog"], []]
    monkeypatch.setattr(hold, "busy", lambda conn: looks.pop(0))
    assert w.tick(at(1)) == "started" and len(w.naps) == 2


def test_a_real_merge_is_looked_at_a_few_times_only(w):
    w.busy = ["머지 watchdog"]
    assert w.tick(at(1)) == "wait:busy"
    assert w.naps == [autoupdate.LOOK_GAP_S] * (autoupdate.LOOKS - 1) and sum(w.naps) <= 20


def test_busy_all_window_moves_to_the_next_day(w):
    w.busy = ["배포"]
    assert {w.tick(t) for t in range(at(1), at(1, "05:00"), 300)} == {"wait:busy"}
    w.busy = []
    assert w.tick(at(1, "05:00")) == "skip:window" and not w.starts
    assert w.tick(at(2)) == "started"


def test_typing_waits(w):
    w.typing = True
    assert w.tick(at(1)) == "wait:typing" and not w.starts
    assert autoupdate.read_state()["wait"]["kind"] == "typing"


def test_a_letter_typed_after_the_tick_began_counts(w, monkeypatch):
    """5분 점검은 제 시작 시각을 넘긴다 — 앞 일이 도는 사이에 온 신호는 그보다 앞날이다."""
    monkeypatch.setattr(typingmark, "recent", lambda now=None: now is None)
    assert w.tick(at(1)) == "wait:typing"


def test_precheck_block_waits_with_the_short_reason(w):
    w.block = "배포가 돌고 있다 — 끝난 뒤 다시 누른다"
    assert w.tick(at(1)) == "wait:block" and not w.starts
    assert autoupdate.read_state()["wait"]["what"] == "배포가 돌고 있다"


def test_start_refused_without_a_record_waits(w, monkeypatch):
    monkeypatch.setattr(updaterun, "start", lambda by="": ("업데이트가 이미 돌고 있다", 1))
    assert w.tick(at(1)) == "wait:block" and autoupdate.read_state()["window"] == ""


def test_start_refused_after_a_lock_loss_is_a_wait(w, monkeypatch):
    w.lose = True
    w.tick(at(1))
    monkeypatch.setattr(updaterun, "start", lambda by="": ("업데이트가 이미 돌고 있다", 1))
    assert w.tick(at(1, "03:05")) == "wait:block" and autoupdate.read_state()["window"] == ""


def test_spawn_failure_counts_as_started(w, monkeypatch):
    def start(by=""):
        w.start(by)
        w.finish(at(1, "03:01"), "실행기를 띄우지 못했다", step=1)
        return "실행기를 띄우지 못했다", 1
    monkeypatch.setattr(updaterun, "start", start)
    assert w.tick(at(1)) == "started"
    assert w.tick(at(1, "03:05")) == "skip:begun"
    assert w.tick(at(2)) == "skip:failed"


@pytest.mark.parametrize("raw, word", [
    ("머지 watchdog", "머지"), ("게이트 3 x (이 PC)", "머지"), ("프로그램 merge_worker.py (pid 1)", "머지"),
    ("배포", "배포"), ("프로그램 deploy-console (pid 1)", "배포"), ("프로그램 update-run (pid 1)", "배포"),
    ("프로그램 batch.py (pid 1)", "배치"), ("사본 회차", "사본 보내기"), ("프로그램 console-copy (pid 1)", "사본 보내기"),
    ("시험 자리: 도는지 모른다(X: y)", "못 잰 일"), ("일 3 launch 이슈 #4", "관제소 일"), ("프로그램 tick.py (pid 1)", "관제소 일")])
def test_busy_word(raw, word):
    assert autoupdate._busy_word(raw) == word


# ── 실패한 버전 ─────────────────────────────────────────────────────────

def test_failed_version_is_not_installed_again_but_a_newer_one_is(w):
    w.tick(at(1))
    w.finish(at(1, "03:02"), "rsync 가 졌다", step=2)
    assert w.tick(at(2)) == "skip:failed"
    assert autoupdate.read_state()["failed"]["to"] == 13
    w.latest = 14
    assert w.tick(at(3)) == "started"


def test_retry_by_hand_clears_the_failure(w):
    w.tick(at(1))
    w.finish(at(1, "03:02"), "졌다", step=2)
    w.manual(at(1, "10:00"), 13)
    w.tick(at(1, "10:05"))
    assert autoupdate.read_state()["failed"] is None


def test_a_version_that_failed_by_hand_is_skipped(w):
    w.manual(at(1, "01:00"), 13, "졌다")
    assert w.tick(at(1)) == "skip:failed" and not w.starts


def test_auto_failure_is_kept_when_a_retry_lost_the_lock_before_the_next_tick(w):
    w.tick(at(1))
    w.finish(at(1, "03:02"), "졌다", step=2)
    w.manual(at(1, "03:03"), 13, "다른 배포가 돌고 있다")
    updaterun.update(updaterun.latest()["id"], cause=updaterun.LOCK)
    w.tick(at(1, "03:05"))
    assert autoupdate.read_state()["failed"]["to"] == 13 and w.tick(at(2)) == "skip:failed"


def test_failure_outlives_its_pruned_record(w):
    w.tick(at(1))
    w.finish(at(1, "03:02"), "졌다", step=2)
    w.tick(at(1, "03:05"))
    updaterun.prune(0)
    assert w.tick(at(2)) == "skip:failed"


def test_team_version_lowered_below_the_failed_one_is_installed(w):
    w.channel = "team"
    w.manual(at(1, "01:00"), 13, "졌다")
    assert w.tick(at(1)) == "skip:failed"
    w.latest = 12
    assert w.tick(at(1, "03:05")) == "started"


def test_public_target_below_the_failed_one_is_skipped(w):
    w.manual(at(1, "01:00"), 14, "졌다")          # 확인 창은 r13 이었는데 받다 보니 r14 였다
    assert w.tick(at(1)) == "skip:failed"


def test_losing_the_lock_tries_again_in_the_same_window(w):
    w.lose = True
    assert w.tick(at(1)) == "started"
    w.lose = False
    assert w.tick(at(1, "03:05")) == "started" and w.starts == 2
    assert not rows() and autoupdate.read_state()["failed"] is None


# ── 알림 ────────────────────────────────────────────────────────────────

DONE_ROW = ("update_done", "관제소를 r10 에서 r13 으로 올렸다", "이슈 24건이 들어왔다 · 03:05", "/update")


def test_done_is_told_once(w):
    w.tick(at(1))
    w.finish(at(1, "03:05"))
    w.tick(at(1, "03:10"))
    w.tick(at(1, "03:15"))
    assert rows() == [DONE_ROW] and len(w.sent) == 1


def test_done_without_an_issue_count(w):
    w.tick(at(1))
    updaterun.update(updaterun.latest()["id"], issues=None)
    w.finish(at(1, "03:05"))
    w.tick(at(1, "03:10"))
    assert rows()[0][2] == "03:05"


def test_quiet_hours_hold_the_notice_until_they_end(w):
    quiet("22:00", "07:00")
    w.tick(at(1))
    w.finish(at(1, "03:05"))
    w.tick(at(1, "03:10"))
    assert not rows()
    w.tick(at(1, "06:55"))
    assert not rows()
    w.tick(at(1, "07:00"))
    assert rows() == [DONE_ROW] and len(w.sent) == 1


def test_a_failure_fixed_by_hand_in_quiet_hours_is_not_told(w):
    quiet("22:00", "07:30")
    w.tick(at(1))
    w.finish(at(1, "03:02"), "디스크가 찼다", step=2)
    w.tick(at(1, "03:05"))
    w.manual(at(1, "06:00"), 13)
    w.tick(at(1, "07:30"))
    w.tick(at(1, "07:35"))
    assert rows() == [] and autoupdate.read_state()["told"]


def test_a_notice_that_could_not_be_sent_is_sent_later_in_one_row(w, monkeypatch):
    up = []
    monkeypatch.setattr(notify, "_dispatch", lambda note: bool(up) and (w.sent.append(note) or True))
    w.tick(at(1))
    w.finish(at(1, "03:02"))
    w.tick(at(1, "03:05"))
    w.tick(at(1, "03:10"))
    assert w.sent == [] and autoupdate.read_state()["told"] == "" and len(rows()) == 1
    up.append(1)
    w.tick(at(1, "03:15"))
    w.tick(at(1, "03:20"))
    assert len(w.sent) == 1 and len(rows()) == 1 and autoupdate.read_state()["told"]


def test_a_notice_nobody_can_receive_is_dropped_after_a_day(w, monkeypatch):
    monkeypatch.setattr(notify, "_dispatch", lambda note: False)
    w.tick(at(1))
    w.finish(at(1, "03:02"))
    w.tick(at(2, "03:01"))
    assert autoupdate.read_state()["told"] == ""
    w.tick(at(2, "03:05"))
    assert autoupdate.read_state()["told"]


def test_a_muted_notice_counts_as_told(w):
    put("notify.mute_kinds", "update_done")
    w.tick(at(1))
    w.finish(at(1, "03:02"))
    w.tick(at(1, "03:05"))
    assert w.sent == [] and autoupdate.read_state()["told"]


def test_told_even_after_the_setting_is_turned_off(w):
    w.tick(at(1))
    w.finish(at(1, "03:05"))
    put("update.auto_install", "0")
    assert w.tick(at(1, "03:10")) == "skip:off" and rows() == [DONE_ROW]


def test_failure_notice(w):
    w.tick(at(1))
    w.finish(at(1, "03:02"), "rsync 가 졌다", step=2)
    w.tick(at(1, "03:05"))
    assert rows() == [("update_fail", "관제소 r13 깔기 실패, 설치 단계에서 멈췄다", "rsync 가 졌다. r13 은 다시 저절로 깔지 않는다", "/update")]


def test_failure_without_a_reason_points_to_the_log(w):
    w.tick(at(1))
    w.finish(at(1, "03:02"), "x", step=2)
    updaterun.update(updaterun.latest()["id"], why="")
    w.tick(at(1, "03:05"))
    assert rows()[0][2] == "까닭은 실행 로그에 있다. r13 은 다시 저절로 깔지 않는다"


def test_dead_runner_is_told_once_and_not_retried(w):
    """새벽에 실행기가 끝을 못 적고 죽었다(재부팅)."""
    w.tick(at(1))
    later = at(1, "03:00") + updaterun.STALE_S + 60
    w.tick(later)
    w.tick(later + 300)
    assert [r[0] for r in rows()] == ["update_fail"]
    assert w.tick(at(2)) == "skip:failed" and w.starts == 1


def test_manual_runs_are_not_told(w):
    w.manual(at(1, "01:00"), 13)
    w.tick(at(1, "01:05"))
    assert not rows()


def test_an_untold_run_is_still_told_after_the_next_one_started(w):
    quiet("22:00", "07:00")
    w.tick(at(1))
    w.finish(at(1, "03:05"))
    w.latest = 14
    assert w.tick(at(2)) == "started"
    w.finish(at(2, "03:05"))
    w.tick(at(2, "08:00"))
    assert [r[1] for r in rows()] == ["관제소를 r10 에서 r13 으로 올렸다", "관제소를 r13 에서 r14 로 올렸다"]


def test_state_is_saved_before_the_notice_goes_out(w, monkeypatch):
    w.tick(at(1))
    w.finish(at(1, "03:02"), "졌다", step=2)

    def boom(*a, **kw):
        raise RuntimeError("알림 고장")
    monkeypatch.setattr(notify, "emit_detail", boom)
    assert w.tick(at(1, "03:05")) == "error"
    assert autoupdate.read_state()["failed"]["to"] == 13 and autoupdate.read_state()["told"] == ""


def test_kinds_are_registered():
    assert notify.INTEREST["update_done"] == "result" and notify.INTEREST["update_fail"] == "alert"
    assert {"update_done", "update_fail"} <= set(notify.KINDS) and not {"update_done", "update_fail"} & set(notify.NOTICE_KINDS)
    assert (notifications.KIND_LABEL["update_done"], notifications.KIND_LABEL["update_fail"]) == ("업데이트", "업데이트 실패")


# ── 이어지는 상태 ───────────────────────────────────────────────────────

@pytest.mark.parametrize("raw", ["", "{", "[]", '{"window": 3, "run": [], "wait": {"at": "x"}, "failed": {"to": "13"}, "told": null}'])
def test_broken_state_reads_as_empty(w, raw):
    os.makedirs(updateinfo.state_dir(), exist_ok=True)
    with open(autoupdate.path(), "w", encoding="utf-8") as f:
        f.write(raw)
    assert autoupdate.read_state() == {"window": "", "run": "", "wait": None, "failed": None, "told": ""}
    assert w.tick(at(1)) == "started"


def test_tick_that_died_right_after_starting_is_recognised(w):
    """띄운 직후 `auto.json` 을 못 적었다 — 실행 기록의 `by` 가 말해 준다."""
    w.now = at(1)
    w.start(by=updaterun.AUTO)
    assert w.tick(at(1, "03:01")) == "skip:begun"
    w.finish(at(1, "03:05"))
    w.latest = 14
    assert w.tick(at(1, "03:10")) == "skip:begun" and w.starts == 1 and rows() == [DONE_ROW]


def test_window_over_midnight_started_yesterday_is_not_started_again(w):
    put("update.auto_at", "23:00")
    put("update.auto_hours", "3")
    assert w.tick(at(1, "23:30")) == "started"
    w.finish(at(1, "23:35"))
    w.latest = 14
    assert w.tick(at(2, "01:00")) == "skip:begun"
    os.unlink(autoupdate.path())
    assert w.tick(at(2, "01:05")) == "skip:begun"          # 상태를 잃어도 기록의 시작 시각에서 어제 이름을 되찾는다


def test_lost_state_does_not_tell_twice(w):
    w.tick(at(1))
    w.finish(at(1, "03:05"))
    w.tick(at(1, "03:10"))
    os.unlink(autoupdate.path())
    w.tick(at(1, "03:15"))
    assert len(w.sent) == 1


def test_unwritable_state_does_not_start_twice(w, tmp_path, monkeypatch):
    monkeypatch.setattr(autoupdate, "path", lambda: str(tmp_path / "없는 자리" / "auto.json"))
    assert [w.tick(at(1)), w.tick(at(1, "03:05"))] == ["error", "error"] and w.starts == 1


@pytest.mark.parametrize("mod, name", [(updateinfo, "branch"), (updateinfo, "status"), (hold, "busy"), (updaterun, "precheck"),
                                       (updaterun, "start"), (tracker, "connect")])
def test_never_throws(w, monkeypatch, capsys, mod, name):
    def boom(*a, **kw):
        raise RuntimeError("고장")
    monkeypatch.setattr(mod, name, boom)
    assert w.tick(at(1)) == "error"
    assert len([ln for ln in capsys.readouterr().err.splitlines() if "고장" in ln]) == 1


# ── 설정 ────────────────────────────────────────────────────────────────

def test_settings_factory_values_and_bounds(w):
    c = tracker.connect()
    try:
        c.execute("DELETE FROM setting")
        c.commit()
        assert autoupdate.settings(c) == {"on": False, "at": "03:00", "hours": 2}
    finally:
        c.close()
    assert defaults.accepts("update.auto_at", "23:59") and not defaults.accepts("update.auto_at", "24:00")
    assert defaults.accepts("update.auto_hours", "12") and not defaults.accepts("update.auto_hours", "13")
    assert defaults.choices("update.auto_hours") == (1, 2, 3, 6)


# ── 화면 한 줄 ──────────────────────────────────────────────────────────

def test_line_only_on_public_installs(w):
    w.kind = "author"
    assert line(at(1)) is None


def test_line_off(w):
    put("update.auto_install", "0")
    assert line(at(1)) == ("저절로 깔기 꺼짐", "설정에서 켠다", "cloud_off", "up-k-wait")


def test_line_fixed(w):
    w.fixed = "이 설치는 r10 에 고정돼 있다 — 고정을 풀려면 명령으로"
    assert line(at(1)) == ("저절로 깔지 않는다", "이 설치는 r10 에 고정돼 있다", "pause_circle", "up-k-wait")


def test_line_failed_version_even_before_the_next_tick(w):
    w.manual(at(1, "01:00"), 13, "졌다")
    assert line(at(1, "01:02")) == ("r13 은 저절로 깔지 않는다", "한 번 실패했다. 직접 올리거나 다음 버전을 기다린다", "report_problem", "up-k-warn")


def test_line_waiting_in_the_window(w):
    w.busy = ["머지 watchdog"]
    w.tick(at(1))
    assert line(at(1, "03:02")) == ("저절로 깔기 기다리는 중", "머지가 돌고 있다 · 05:00 까지 5분마다 다시 본다", "hourglass_top", "up-k-warn")


def test_line_missed_the_window(w):
    w.busy = ["머지 watchdog"]
    w.tick(at(1, "04:55"))
    assert line(at(1, "09:00")) == ("01-01 에는 못 깔았다", "머지가 돌고 있었다 · 다음은 01-02 03:00~05:00", "hourglass_top", "up-k-warn")


def test_line_forgets_the_miss_after_a_start(w):
    w.busy = ["머지 watchdog"]
    w.tick(at(1, "04:55"))
    w.manual(at(1, "09:00"), 13)
    w.latest = 14
    assert line(at(1, "10:00"))[0] == "r14 는 01-02 03:00~05:00 에 저절로 깐다"


def test_line_typing_and_block_words(w):
    w.typing = True
    w.tick(at(1))
    assert line(at(1, "03:02"))[1].startswith("누가 글을 쓰는 중이다 · ")
    assert line(at(1, "09:00"))[1].startswith("누가 글을 쓰는 중이었다 · ")
    w.typing, w.block = False, "배포가 돌고 있다 — 끝난 뒤 다시 누른다"
    w.tick(at(1, "03:05"))
    assert line(at(1, "03:06"))[1].startswith("배포가 돌고 있다 · ")
    assert line(at(1, "09:00"))[1].startswith("배포가 돌고 있다 · ")


def test_line_says_when(w):
    ok = ("check_circle", "up-k-ok")
    assert line(at(1, "00:10")) == ("r13 은 01-01 03:00~05:00 에 저절로 깐다", "", *ok)
    assert line(at(1, "03:01"))[0] == "r13 은 01-01 03:00~05:00 에 저절로 깐다"      # 시간대 안, 아직 시작 전
    w.tick(at(1))
    w.finish(at(1, "03:05"))
    w.latest = 14
    assert line(at(1, "03:10"))[0] == "r14 는 01-02 03:00~05:00 에 저절로 깐다"


def test_line_nothing_to_do(w):
    w.latest = 10
    assert line(at(1)) == ("저절로 깔기 켜짐", "03:00~05:00", "check_circle", "up-k-ok")
