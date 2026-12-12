"""「내가 할 일」 매주 하는 일의 순수 모델(이슈 #20152 판 3 작업 1) — 요일 글자, 차례 셈, 발사 전 문, 초안 상태, 지문, 첫머리 한 줄.
기준일은 2026-12-09(수)이고 이름은 모두 지어낸 것이다."""
from datetime import date, datetime, timedelta

import mineweek
import prompt_pieces

W = date(2026, 12, 9)        # 수요일
T = W + timedelta(days=1)    # 목요일 12/10
DAY = timedelta(days=1)
WEEK = timedelta(days=7)


def test_canon_and_word():
    assert mineweek.canon("목월목") == "월목"
    assert mineweek.canon("일토") == "토일"
    assert mineweek.canon("월,목 x") == "월목"
    assert mineweek.canon(None) == ""
    assert mineweek.valid("월목")
    assert not mineweek.valid("목월")
    assert not mineweek.valid("")
    assert mineweek.word("월목") == "매주 월·목"
    assert mineweek.buttons("목") == "월화수목금"
    assert mineweek.buttons("토") == "월화수목금토"
    assert mineweek.buttons("일월") == "월화수목금일"


def test_constants():
    assert mineweek.DAYS == "월화수목금토일"
    assert mineweek.DESK == "월화수목금"
    assert mineweek.DRAFT_GRACE_MIN == 20
    assert mineweek.UNDO_MAX_SEC == 120


def test_first_on_counts_today():
    assert mineweek.first_on("수", W) == W
    assert mineweek.first_on("목", W) == T
    assert mineweek.first_on("월", W) == date(2026, 12, 14)
    try:
        mineweek.first_on("", W)
    except ValueError:
        pass
    else:
        raise AssertionError("빈 요일이면 ValueError")


def test_next_due_early_and_late():
    assert mineweek.next_due("목", T, W) == T + WEEK              # 수요일에 목 차례를 미리 끝냄 → 12/17
    assert mineweek.next_due("목", T, T + 2 * DAY) == T + WEEK    # 토요일에 늦게 끝냄 → 오늘 뒤 첫 목
    assert mineweek.next_due("월목", T, T) == date(2026, 12, 14)
    assert mineweek.next_due("목", "2026-12-10", W) == T + WEEK   # DB 글도 받는다


def test_change_due_after_done():
    assert mineweek.change_due("월", None, W) == date(2026, 12, 14)
    assert mineweek.change_due("수목", T, W) == date(2026, 12, 16)   # 이미 끝낸 차례(12/10) 뒤 첫 요일
    assert mineweek.change_due("수목", None, W) == W                  # 끝낸 차례가 없으면 오늘부터


def test_reopen_due_from_today():
    assert mineweek.reopen_due("목", T) == T
    assert mineweek.reopen_due("월", T) == date(2026, 12, 14)


def _gate(**kw):
    base = {"state": "open", "due": "2026-12-10", "days": "목", "draft_due": "", "today": T, "iid": 20202, "runs": {3}}
    base.update(kw)
    return mineweek.gate(**base)


def test_gate_cases():
    assert _gate() == (True, "")
    assert _gate(today=W, runs={2}) == (True, "")                          # 차례 날에 안 도는 작업은 하루 전에 띄운다
    ok, why = _gate(draft_due="2026-12-10")
    assert not ok and why == "#20202 의 12/10(목) 차례로 이미 띄웠다"
    ok, why = _gate(due="2026-12-17")
    assert not ok and why == "#20202 의 이번 차례(12/10(목))는 이미 끝냈다 — 다음은 12/17(목)"
    ok, why = _gate(today=T + WEEK)
    assert not ok and why == "#20202 의 지난 차례(12/10(목))를 아직 안 끝냈다"
    ok, why = _gate(state="done")
    assert not ok and why == "#20202 이 닫혀 있다"
    ok, why = _gate(state=None)
    assert not ok and "닫혀 있다" in why
    ok, why = _gate(due="")
    assert not ok and why == "#20202 에 기한이 없다"
    for ok, why in (_gate(state="done"), _gate(due=""), _gate(today=T + WEEK), _gate(due="2026-12-17"),
                    _gate(draft_due="2026-12-10"), _gate(today=W)):
        assert "#20202" in why


def test_gate_window_is_round_day_or_eve():
    """띄우는 날은 차례 날, 그날 안 도는 작업이면 하루 전뿐이다(최종 리뷰 고침) — 어긋남 줄(`mismatch`)과 같은 잣대."""
    nxt, mon, fri = "2026-12-17", date(2026, 12, 14), T + DAY
    ok, why = _gate(due=nxt, today=mon, runs={0, 3})                       # 월·목 작업, 목 일 — 월요일에 사흘 앞서 안 띄운다
    assert not ok and why == "#20202 의 차례(12/17(목))는 아직이다"
    assert mineweek.mismatch("목", [({0, 3}, "08:30")]) == ""
    assert _gate(due=nxt, today=T + WEEK, runs={0, 3}) == (True, "")
    every = set(range(7))
    ok, why = _gate(due=nxt, today=fri, runs=every)                        # 매일 작업이 목요일에 끝낸 뒤 금요일 — 다음 주 것을 안 띄운다
    assert not ok and why == "#20202 의 차례(12/17(목))는 아직이다"
    assert not _gate(due=nxt, today=W + WEEK, runs=every)[0]               # 차례 날에도 도니 하루 전(수)도 기다린다
    assert _gate(due=nxt, today=T + WEEK, runs=every) == (True, "")
    assert _gate(today=W, runs={2}) == (True, "")                          # 수요일만 도는 작업은 하루 전(수)에 띄운다
    assert not _gate(today=W, runs={2, 3})[0]                              # 수·목 작업은 목요일을 기다린다
    assert not _gate(today=W - DAY, runs={1})[0]                           # 화요일은 하루 전도 아니다(어긋남 줄이 선다)
    assert _gate(today=T, runs={3}) == (True, "")                          # 목 작업, 목 일, 목요일
    assert _gate(due="2026-12-14", days="월", today=date(2026, 12, 13), runs={6}) == (True, "")   # 주를 넘는 하루 전(일요일)
    ok, why = _gate(days="수목", today=W, runs={2})                         # 하루 전이 앞 차례 날이면 그 차례 몫이다
    assert not ok and why == "#20202 의 이번 차례(12/9(수))는 이미 끝냈다 — 다음은 12/10(목)"


def test_stamp_refuses_zoned():
    """시간대가 붙은 글은 None — 표식·이력은 모두 naive 라 견주다 터진다(최종 리뷰 고침)."""
    assert mineweek._stamp("2026-12-09T08:30:00") == datetime(2026, 12, 9, 8, 30)
    assert mineweek._stamp("2026-12-09 08:30") == datetime(2026, 12, 9, 8, 30)
    for v in ("2026-12-09T08:30:00+09:00", "2026-12-09T08:30:00Z", "2026-12-09 08:30-05:00"):
        assert mineweek._stamp(v) is None, v
    assert mineweek._stamp(datetime(2026, 12, 9, 8, 30).astimezone()) is None
    assert mineweek._hm("2026-12-09T08:30:00Z") == ""


def test_launch_on_matches_gate():
    assert mineweek.launch_on(T, "목", SCHEDS) == (T, "08:30")
    assert mineweek.launch_on(T, "목", [({2}, "17:00")]) == (W, "17:00")
    assert mineweek.launch_on(T, "목", [({2}, "17:00"), ({3}, "09:00")]) == (T, "09:00")
    assert mineweek.launch_on(T, "수목", [({2}, "17:00")]) == (None, "")
    assert mineweek.launch_on(T, "목", [({1}, "17:00")]) == (None, "")
    assert mineweek.launch_on("", "목", SCHEDS) == (None, "")


SCHEDS = [({3}, "08:30")]          # 월=0 이라 3 은 목


def test_slot_and_mismatch():
    assert mineweek.slot_at(T, SCHEDS) == "08:30"
    assert mineweek.slot_at(W, SCHEDS) == ""
    assert mineweek.slot_at("2026-12-10", [({3}, "17:00"), ({1, 3}, "08:30")]) == "08:30"
    assert mineweek.mismatch("목", SCHEDS) == ""
    line = mineweek.mismatch("수", SCHEDS)
    assert "매주 목 08:30 에 돈다" in line and "(수)" in line
    assert line == "고른 작업은 매주 목 08:30 에 돈다 — 이 일의 요일(수)과 다르다"
    assert "(월·목)" in mineweek.mismatch("월목", SCHEDS)              # 하나라도 안 도는 날이 있으면 어긋남
    assert mineweek.mismatch("월목", [({0, 3}, "08:30")]) == ""
    assert mineweek.mismatch("목", [(set(range(7)), "08:30")]) == ""


def test_mismatch_day_before_counts():
    """차례 날 하루 전에 도는 작업은 맞다(계획이 정한 것 4) — 고침 1회차 판정."""
    wed, mon_wed, fri = [({2}, "08:30")], [({0, 2}, "08:30")], [({4}, "08:30")]
    assert mineweek.mismatch("목", wed) == ""                                  # 수요일에 목 차례 초안
    assert mineweek.mismatch("월목", wed) == "고른 작업은 매주 수 08:30 에 돈다 — 이 일의 요일(월·목)과 다르다"
    assert mineweek.mismatch("월목", mon_wed) == ""
    assert mineweek.mismatch("목", fri) == "고른 작업은 매주 금 08:30 에 돈다 — 이 일의 요일(목)과 다르다"
    assert mineweek.mismatch("월", [({6}, "20:00")]) == ""                     # 일요일 저녁에 월 차례(주를 넘는 하루 전)
    assert mineweek.mismatch("수목", wed) != ""                                # 목의 하루 전(수)은 앞 차례 날이라 목을 못 덮는다
    assert mineweek.mismatch("수목", [({2, 3}, "08:30")]) == ""


def _ds(**kw):
    base = {"job": "repo.rk.weekly", "on": True, "due": "2026-12-10", "today": T,
            "now": datetime(2026, 12, 10, 8, 35), "draft_due": "", "draft_at": "", "reports": [], "runs": [],
            "live": set(), "scheds": SCHEDS, "days": "목"}
    base.update(kw)
    return mineweek.draft_state(**base)


LAUNCHED = {"draft_due": "2026-12-10", "draft_at": "2026-12-10T08:30:05"}
RUN = {"at": "2026-12-10T08:30:07", "ok": 1, "bg": "ab12cd34", "first": "발사 ab12cd34"}


def test_draft_state_paths():
    assert _ds(job="") is None
    assert _ds(on=False)["k"] == "off"
    # 띄운 뒤 리포트 — draft_at 앞 하나는 셈하지 않고 뒤 둘 가운데 새것
    reps = [(11, "2026-12-03T09:00:00"), (12, "2026-12-10T08:41:00"), (13, "2026-12-10T08:52:00")]
    st = _ds(**LAUNCHED, reports=reps, runs=[RUN], now=datetime(2026, 12, 10, 9, 0))
    assert st["k"] == "ready" and st["rid"] == 13 and st["at"] == "08:52"
    st = _ds(**LAUNCHED, reports=[(11, "2026-12-03T09:00:00")], runs=[RUN], live={"ab12cd34"})
    assert st["k"] == "make" and st["at"] == "08:30" and st["rid"] is None
    assert _ds(**LAUNCHED, runs=[RUN], live={"ab12cd34-0000-full-id"})["k"] == "make"   # 등록부 전체 번호도 앞 8자로
    assert _ds(**LAUNCHED, runs=[RUN], live=None)["k"] == "make"                      # 등록부를 못 읽었다
    st = _ds(**LAUNCHED, runs=[RUN], live={"ffff0000"})
    assert st["k"] == "fail" and st["why"] == "08:30 에 띄운 세션이 초안 없이 끝났다"
    # 아직 안 띄움
    st = _ds(today=W, now=datetime(2026, 12, 9, 15, 0))
    assert st["k"] == "later" and st["at"] == "08:30"
    assert mineweek.draft_word(st, "2026-12-10") == ("12/10(목) 08:30 에 초안", "")
    assert _ds(now=datetime(2026, 12, 10, 8, 40))["k"] == "later"
    st = _ds(now=datetime(2026, 12, 10, 9, 0))
    assert st["k"] == "fail" and "안 떴다" in st["why"]
    assert st["why"] == "12/10(목) 차례에 초안 작업이 안 떴다"
    bad = {"at": "2026-12-10T08:30:02", "ok": 0, "bg": None, "first": "저장소가 잠겨 있다"}
    st = _ds(runs=[bad])
    assert st["k"] == "fail" and st["why"].startswith("08:30 에 띄우지 못했다") and "저장소가 잠겨 있다" in st["why"]
    old = {"at": "2026-12-08T08:30:02", "ok": 0, "bg": None, "first": "지난주 실패"}
    assert _ds(runs=[old])["k"] == "later"                         # 하루 전 0시 앞의 실패는 셈하지 않는다
    # 차례 날에 안 도는 작업 — 문이 띄우는 하루 전 시각을 댄다
    wed = [({2}, "17:00")]
    st = _ds(today=W, now=datetime(2026, 12, 9, 15, 0), scheds=wed)
    assert st["k"] == "later" and st["at"] == "17:00" and st["on"] == "2026-12-09"
    assert mineweek.draft_word(st, "2026-12-10") == ("12/9(수) 17:00 에 초안", "")
    st = _ds(today=W, now=datetime(2026, 12, 9, 17, 30), scheds=wed)
    assert st["k"] == "fail" and st["why"] == "12/10(목) 차례에 초안 작업이 안 떴다"
    # 띄울 스케줄이 없으면(어긋남) 시각 없이 차례 날까지 기다린다
    st = _ds(today=W, now=datetime(2026, 12, 9, 15, 0), scheds=[({1}, "17:00")])
    assert st["k"] == "later" and st["at"] == ""
    assert mineweek.draft_word(st, "2026-12-10") == ("12/10(목) 초안", "")
    st = _ds(today=W, now=datetime(2026, 12, 9, 15, 0), scheds=wed, days="수목")       # 하루 전이 앞 차례 날
    assert st["k"] == "later" and st["at"] == ""


def test_draft_word_and_line():
    due = "2026-12-10"
    assert mineweek.draft_word(None, due) == ("", "")
    assert mineweek.draft_word({"k": "off", "rid": None, "at": "", "why": ""}, due) == ("", "")
    assert mineweek.draft_word({"k": "make", "rid": None, "at": "08:30", "why": ""}, due) == ("초안 만드는 중", "work")
    assert mineweek.draft_word({"k": "ready", "rid": 3, "at": "08:41", "why": ""}, due) == ("초안 확인할 차례", "warn")
    assert mineweek.draft_word({"k": "fail", "rid": None, "at": "", "why": "x"}, due) == ("초안이 안 왔다", "bad")
    assert mineweek.draft_line({"k": "ready", "rid": 3, "at": "08:41", "why": ""}, due) == (
        "person", "12/10(목)치 초안이 08:41 에 왔다. 읽고 올린 뒤 「이번 차례 끝」을 누른다", "warn")
    assert mineweek.draft_line({"k": "make", "rid": None, "at": "08:30", "why": ""}, due) == (
        "progress_activity", "08:30 에 띄웠다. 다 되면 여기 선다", "work")
    assert mineweek.draft_line({"k": "fail", "rid": None, "at": "08:30", "why": "08:30 에 띄운 세션이 초안 없이 끝났다"},
                               due) == ("warning", "08:30 에 띄운 세션이 초안 없이 끝났다. 직접 쓰고 끝내도 된다", "bad")
    assert mineweek.draft_line({"k": "later", "rid": None, "at": "08:30", "why": ""}, due) == ("", "", "")
    assert mineweek.draft_line(None, due) == ("", "", "")


def test_was_of_changes_with_each_field():
    rep = {"days": "목", "job": "repo.rk.weekly", "done": "2026-12-03", "draft_due": "", "draft_at": "x"}
    base = mineweek.was_of("2026-12-10", "open", rep)
    assert len(base) == 16
    assert mineweek.was_of("2026-12-10", "open", dict(rep)) == base
    assert mineweek.was_of("2026-12-10", "open", {**rep, "draft_at": "y"}) == base      # draft_at 은 지문 밖
    others = {mineweek.was_of("2026-12-17", "open", rep), mineweek.was_of("2026-12-10", "doing", rep)}
    for k, v in (("days", "월목"), ("job", ""), ("done", "2026-12-10"), ("draft_due", "2026-12-10")):
        others.add(mineweek.was_of("2026-12-10", "open", {**rep, k: v}))
    assert base not in others and len(others) == 6
    assert len(mineweek.was_of("2026-12-10", "open", None)) == 16


def test_prefix_line_has_placeholder():
    line = mineweek.prefix_line(20202, "2026-12-10")
    for want in ("#20202", "12/10(목)", "{wd_bin}/issue-report 20202", "--plain"):
        assert want in line
    assert "/home" not in line and "\n" not in line
    assert line == ("이 세션은 관제소 이슈 #20202 의 12/10(목) 차례 초안을 만든다. 다 쓴 초안은 HTML 파일로 저장해 "
                    "`{wd_bin}/issue-report 20202 <파일.html> \"12/10(목) 차례 초안\" --plain \"초안 — 손으로 쓴 HTML\"` "
                    "로 그 이슈에 붙인다. 이슈를 닫거나 차례를 끝내지 않는다 — 사람이 읽고 끝낸다.")
    filled = prompt_pieces.fill_machine(line, {"wd_bin": "/x"})
    assert "/x/issue-report 20202" in filled


def test_no_job_table_names():
    """잡 표 이름 그물(Global) — 이 모듈은 표 이름을 모른다."""
    src = open(mineweek.__file__, encoding="utf-8").read()
    assert "batch_job" not in src and "batch_schedule" not in src
