"""이슈 #20348 — 조건 대상(이슈 닫힘·판 착지·머지 요청 착지)이 끝나면 기다림을 날짜 전에 깨운다.

표지(`condwake`) 읽기·쓰기·상태, 거는 쪽(`issue-followup --cond-issue`·`--cond-merge`, `issues._handoff_wait_until`),
깨우는 쪽(`batch.wake_cond_met`), 머지 대기 실패 알림(`batch.notice_failed_merge_waits`)을 잰다. 깨우기는
`batch._wake_same_issue` 대역이고 알림은 `notify.emit` 대역이다."""
import datetime
import importlib.machinery
import importlib.util
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import batch
import condwake
import issues
import notify
import pan_ledger
import resvtime
import tracker
from condwake import Target

BG = "aaaa1111"
COND = "현장에서 한 주 돈 뒤"
DAY = (datetime.date.today() + datetime.timedelta(days=10)).isoformat()


def _ledger(s1="상태: 진행", s2=""):
    return ("머리 글\n<!-- 이정표:시작 -->\n## 판 장부\n크기: L\n판수: 2\n\n"
            f"### 판 1/2 — 앞 판\n크기: M\n{s1}\n\n"
            f"### 판 2/2 — 뒤 판\n크기: M\n{s2}\n<!-- 이정표:끝 -->\n")


def _issue(conn, body="", state="doing", bound=False):
    iid = tracker.create(conn, "트랙", size="L", body=body)
    tracker.update(conn, iid, state=state)
    if bound:
        tracker.add_session(conn, iid, "t", bg_id=BG)
    return iid


def _waiter(conn, cond, day=DAY):
    """판 2 가 기다림인 장부 이슈."""
    return _issue(conn, _ledger("상태: 안 함 1.1", f"상태: 기다림 {day} — {cond}"))


def _row_waiter(conn, cond, day=DAY):
    iid = _issue(conn)
    assert tracker.resv_set(conn, iid, day, cond)
    return iid


def _mr(conn, iid, state="waiting", branch="b1"):
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    assert rid
    tracker.merge_req_mark(conn, rid, state)
    return rid


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


# ── 표지 읽기·쓰기 ────────────────────────────────────────────────────

def test_fmt_parse_roundtrip():
    ts = [Target("issue", 20179, 4), Target("merge", 2707), Target("issue", 5)]
    assert condwake.fmt(ts) == "[깨울 대상: #20179 판 4 · 큐 2707 · #5]"
    assert condwake.parse(f"{COND} {condwake.fmt(ts)}") == ts
    assert condwake.fmt([]) == ""


def test_parse_tolerates_absence_and_garbage():
    assert condwake.parse("") == []
    assert condwake.parse(COND) == []
    assert condwake.parse("조건 [깨울 대상: #12 · 뭔가]") == []        # 항목 하나라도 틀리면 대상 없음
    assert condwake.parse("조건 [깨울 대상: ]") == []
    assert condwake.parse("[깨울 대상: #12] 뒤에 글") == []              # 표지는 끝에만
    assert condwake.parse("조건 [깨울 대상: #12 · #12]") == [Target("issue", 12)]


def test_attach_replaces_existing_marker_and_stays_one_line():
    c = condwake.attach(COND, [Target("issue", 7)])
    assert c == f"{COND} [깨울 대상: #7]" and "\n" not in c
    c2 = condwake.attach(c, [Target("merge", 9), Target("issue", 8, 2)])
    assert c2 == f"{COND} [깨울 대상: 큐 9 · #8 판 2]"
    assert condwake.attach(c2, []) == COND
    assert condwake.strip(c2) == COND


def test_marker_survives_the_ledger_status_line(conn):
    iid = _waiter(conn, condwake.attach(COND, [Target("issue", 7), Target("merge", 3)]))
    p = pan_ledger.parse_ledger(tracker.get(conn, iid)["body"])[1]
    assert (p.state, p.date) == ("기다림", DAY)
    assert condwake.parse(p.cond) == [Target("issue", 7), Target("merge", 3)]


def test_describe():
    assert condwake.describe(Target("issue", 7)) == "#7 닫힘"
    assert condwake.describe(Target("issue", 7, 3)) == "#7 판 3 착지"
    assert condwake.describe(Target("merge", 9)) == "큐 9 머지"
    assert condwake.describe_all([Target("issue", 7), Target("merge", 9)]) == "#7 닫힘 · 큐 9 머지"


# ── 상태 ──────────────────────────────────────────────────────────────

def test_state_issue(conn):
    a = _issue(conn)
    assert condwake.state(conn, Target("issue", a)) == condwake.PENDING
    tracker.update(conn, a, state="done")
    assert condwake.state(conn, Target("issue", a)) == condwake.MET
    assert condwake.state(conn, Target("issue", 99999)) == condwake.MISSING


def test_state_pan(conn):
    a = _issue(conn, _ledger("상태: 진행"))
    assert condwake.state(conn, Target("issue", a, 1)) == condwake.PENDING
    assert condwake.state(conn, Target("issue", a, 9)) == condwake.MISSING
    b = _issue(conn, _ledger("상태: 안 함 1.1"))
    assert condwake.state(conn, Target("issue", b, 1)) == condwake.MET
    c = _issue(conn, _ledger("상태: 끝남 abcdef1"))
    assert condwake.state(conn, Target("issue", c, 1)) == condwake.MET
    tracker.update(conn, a, state="done")                        # 이슈가 닫히면 판은 따지지 않는다
    assert condwake.state(conn, Target("issue", a, 1)) == condwake.MET
    d = _issue(conn, "장부 없음")
    assert condwake.state(conn, Target("issue", d, 1)) == condwake.MISSING


@pytest.mark.parametrize("st,want", [("waiting", "pending"), ("approved", "pending"), ("running", "pending"),
                                     ("merged", "met"), ("failed", "failed"), ("canceled", "failed")])
def test_state_merge(conn, st, want):
    rid = _mr(conn, _issue(conn), st)
    assert condwake.state(conn, Target("merge", rid)) == want
    assert condwake.state(conn, Target("merge", 99999)) == condwake.MISSING


# ── 새 기다림 검사 ────────────────────────────────────────────────────

def test_check_new_without_marker_passes(conn):
    me = _issue(conn)
    assert condwake.check_new(conn, me, COND) == (200, "")
    assert condwake.check_new(conn, me, "#12 가 끝나면") == (200, "")


def test_check_new_rejections(conn):
    me, other = _issue(conn), _issue(conn)
    ok_mr = _mr(conn, other, "waiting", "b-ok")
    bad_mr = _mr(conn, other, "failed", "b-bad")
    done = _issue(conn, state="done")
    code, msg = condwake.check_new(conn, me, f"{COND} [깨울 대상: #99999]")
    assert code == 400 and msg.endswith("아무것도 남기지 않았다")
    assert condwake.check_new(conn, me, f"{COND} [깨울 대상: 큐 99999]")[0] == 400
    assert condwake.check_new(conn, me, f"{COND} [깨울 대상: #{other} 판 3]")[0] == 400
    code, msg = condwake.check_new(conn, me, f"{COND} [깨울 대상: #{me}]")
    assert code == 400 and "자기 이슈" in msg and msg.endswith("아무것도 남기지 않았다")
    code, msg = condwake.check_new(conn, me, f"{COND} [깨울 대상: 큐 {bad_mr}]")
    assert code == 400 and "실패" in msg and msg.endswith("아무것도 남기지 않았다")
    code, msg = condwake.check_new(conn, me, f"{COND} [깨울 대상: #{done}]")
    assert code == 409 and msg.endswith("아무것도 남기지 않았다")
    assert condwake.check_new(conn, me, f"{COND} [깨울 대상: #{other} · 큐 {ok_mr}]") == (200, "")
    # 일부만 채워졌으면 받는다
    assert condwake.check_new(conn, me, f"{COND} [깨울 대상: #{done} · #{other}]") == (200, "")
    # 자기 이슈의 판은 받는다
    me2 = _issue(conn, _ledger("상태: 진행"))
    assert condwake.check_new(conn, me2, f"{COND} [깨울 대상: #{me2} 판 1]") == (200, "")


def test_hint_only_for_bare_numbers():
    assert "--cond-issue" in condwake.hint("#20179 가 끝나면") and "날짜까지 잔다" in condwake.hint("#20179 가 끝나면")
    assert condwake.hint(COND) == ""
    assert condwake.hint("#20179 가 끝나면 [깨울 대상: #20179]") == ""


# ── 거는 쪽 1 — CLI 가 표지를 붙인다 ──────────────────────────────────

def _load_cli():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "issue-followup")
    loader = importlib.machinery.SourceFileLoader("issue_followup_cli_condwake", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def test_cli_split_attaches_the_marker():
    cli = _load_cli()
    rest, until, cond, pan, _room = cli.split_wait_until(
        ["x", "12", "제목", "--cond-issue", "20179:4", "--wait-until", "2026-12-20", "--cond", "한 주 뒤",
         "--cond-merge", "2707", "--cond-issue", "5", "--pan", "2"])
    assert rest == ["x", "12", "제목"] and until == "2026-12-20" and pan == "2"
    assert cond == "한 주 뒤 [깨울 대상: #20179 판 4 · 큐 2707 · #5]"
    assert condwake.parse(cond) == [Target("issue", 20179, 4), Target("merge", 2707), Target("issue", 5)]
    # 안 달면 조건 글 그대로
    assert cli.split_wait_until(["x", "12", "제목", "--wait-until", "--cond", "c"])[2] == "c"


@pytest.mark.parametrize("argv", [
    ["x", "12", "제목", "--wait-until", "--cond", "c", "--cond-issue", "abc"],
    ["x", "12", "제목", "--wait-until", "--cond", "c", "--cond-issue", "5:x"],
    ["x", "12", "제목", "--wait-until", "--cond", "c", "--cond-issue"],
    ["x", "12", "제목", "--wait-until", "--cond", "c", "--cond-merge", "7:1"],
    ["x", "12", "제목", "--wait-until", "--cond", "c", "--cond-merge", "큐"],
    ["x", "12", "제목", "--cond", "c", "--cond-issue", "5"],                     # --wait-until 없이
    ["x", "12", "제목", "--wait-until", "--cond-merge", "5"],                    # --cond 없이
])
def test_cli_cond_targets_bad_forms_are_usage(argv):
    cli = _load_cli()
    with pytest.raises(SystemExit) as e:
        cli.split_wait_until(argv)
    assert cli.USAGE in str(e.value)


def test_cli_cond_targets_without_wait_until_die_in_main():
    cli = _load_cli()
    with pytest.raises(SystemExit) as e:
        cli.main(["x", "12", "제목", "--cond-issue", "5"])
    assert cli.USAGE in str(e.value)
    with pytest.raises(SystemExit):
        cli.main(["x", "12", "제목", "--wait-until", "--cond", "c", "--cond-issue", "5", "--wait-merge"])


# ── 거는 쪽 2 — 서버 `_handoff_wait_until` ────────────────────────────

@pytest.fixture
def no_launch(monkeypatch):
    def _boom(*a, **k):
        raise AssertionError("기다림은 발사하지 않는다")
    monkeypatch.setattr(issues, "_auto_launch", _boom)


def _handoff(conn, iid, cond, pan="", day=DAY):
    return issues.handle_handoff_api(iid, "기다림", "인계", bg=BG, wait_until=day, cond=cond, pan=pan)


def test_handoff_accepts_a_marker_on_a_ledger_pan(conn, no_launch):
    other = _issue(conn)
    me = _issue(conn, _ledger("상태: 안 함 1.1", "상태: 진행"), bound=True)
    cond = condwake.attach(COND, [Target("issue", other)])
    code, text = _handoff(conn, me, cond, pan="2")
    assert code == 200, text
    p = pan_ledger.parse_ledger(tracker.get(conn, me)["body"])[1]
    assert condwake.parse(p.cond) == [Target("issue", other)] and p.state == "기다림"


def test_handoff_accepts_a_marker_on_a_row_reservation(conn, no_launch):
    other = _issue(conn)
    me = _issue(conn, bound=True)
    code, text = _handoff(conn, me, condwake.attach(COND, [Target("issue", other)]))
    assert code == 200, text
    assert condwake.parse(tracker.get(conn, me)["resv_cond"]) == [Target("issue", other)]


@pytest.mark.parametrize("target", ["#99999", "큐 99999", "#SELF"])
def test_handoff_400_leaves_nothing(conn, no_launch, target):
    me = _issue(conn, bound=True)
    cond = f"{COND} [깨울 대상: {target.replace('SELF', str(me))}]"
    code, text = _handoff(conn, me, cond)
    assert code == 400 and text.endswith("아무것도 남기지 않았다"), text
    row = tracker.get(conn, me)
    assert row["resv_at"] == "" and not any(t.startswith("[잔여]") for t in _logs(conn, me))


def test_handoff_failed_request_is_400(conn, no_launch):
    me = _issue(conn, bound=True)
    rid = _mr(conn, _issue(conn), "failed")
    code, text = _handoff(conn, me, f"{COND} [깨울 대상: 큐 {rid}]")
    assert code == 400 and text.endswith("아무것도 남기지 않았다")


def test_handoff_already_met_is_409_and_partial_is_accepted(conn, no_launch):
    done = _issue(conn, state="done")
    open_ = _issue(conn)
    me = _issue(conn, bound=True)
    code, text = _handoff(conn, me, f"{COND} [깨울 대상: #{done}]")
    assert code == 409 and text.endswith("아무것도 남기지 않았다")
    assert tracker.get(conn, me)["resv_at"] == ""
    code, text = _handoff(conn, me, f"{COND} [깨울 대상: #{done} · #{open_}]")
    assert code == 200, text
    assert tracker.get(conn, me)["resv_at"] == f"{DAY}T08:00"     # 새로 쓰는 꼴은 늘 시각을 붙인다(이슈 #20485 3-2)


def test_rewait_after_a_cond_wake_is_told_to_drop_the_marker(conn, no_launch):
    """조건 깨움 뒤 세션이 같은 표지로 다시 기다리려 하면, 거절문은 「이어라」가 아니라 끝난 대상을 빼고 날짜로만 다시 걸라고 한다
    (리뷰 Important — 사람 글로 적은 남은 조건(사흘 관찰 등)을 건너뛰게 하지 않는다)."""
    target = _issue(conn)
    me = _issue(conn, bound=True)
    cond = condwake.attach("착지 뒤 사흘 관찰", [Target("issue", target)])
    assert _handoff(conn, me, cond)[0] == 200
    tracker.update(conn, target, state="done")
    code, text = _handoff(conn, me, cond)
    assert code == 409 and "빼고 날짜로만 다시 걸고" in text and "기다리지 말고" not in text
    assert _handoff(conn, me, condwake.strip(cond))[0] == 200              # 표지를 빼면 받는다


def test_unreadable_marker_is_400(conn):
    me = _issue(conn)
    for cond in (f"{COND} [깨울 대상: #12 · 뭔가]", f"{COND} [깨울 대상: #12] 뒤에 글", f"{COND} [깨울 대상: ]"):
        code, msg = condwake.check_new(conn, me, cond)
        assert code == 400 and "표지를 못 읽는다" in msg and msg.endswith("아무것도 남기지 않았다"), cond


def test_notice_skips_a_wait_flag_whose_failed_request_was_raised_again(conn, notes):
    """`--wait` 대기자의 요청이 실패했어도 같은 (저장소, 브랜치)로 다시 올린 열린 요청이 있으면 그 착지가 깨우니 알리지 않는다."""
    other = _issue(conn)
    rid = _mr(conn, other, "failed", "feat-y")
    w = _issue(conn)
    _wait_merge(conn, w)
    tracker.add_event(conn, issues.CONFLICT_WAIT_EV, issue_id=w, detail=str(rid))
    _mr(conn, other, "waiting", "feat-y")
    assert batch.notice_failed_merge_waits(conn) == {"waiters": 0, "requests": 0}
    assert notes == []


def test_handoff_hint_for_bare_issue_number(conn, no_launch):
    me = _issue(conn, bound=True)
    code, text = _handoff(conn, me, "#20179 가 끝나면")
    assert code == 200 and "--cond-issue" in text and "날짜까지 잔다" in text
    me2 = _issue(conn, bound=True)
    code, text = _handoff(conn, me2, COND)
    assert code == 200 and "--cond-issue" not in text
    me3 = _issue(conn, bound=True)
    code, text = _handoff(conn, me3, f"#{me2} 가 끝나면 [깨울 대상: #{me2}]")
    assert code == 200 and "--cond-issue" not in text


# ── 깨우는 쪽 — `batch.wake_cond_met` ─────────────────────────────────

@pytest.fixture
def notes(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append(
        {"kind": kind, "title": title, "body": kw.get("body", ""), "issue_id": kw.get("issue_id")}) or True)
    return sent


@pytest.fixture
def wakes(monkeypatch):
    """`_wake_same_issue` 대역 — 부른 것을 모으고 `result` 로 정한 결과를 낸다."""
    class Seen(list):
        box = {"result": ("launched", "launched · zzzz9999")}
    seen, box = Seen(), Seen.box

    def _wake(conn, iid, head, *, why, by, live_text="", unknown_head="", live_head="", acct_note=None):
        seen.append({"iid": iid, "head": head, "live": live_text, "unknown_head": unknown_head, "by": by})
        return box["result"]
    monkeypatch.setattr(batch, "_wake_same_issue", _wake)
    return seen


def _cond(*targets):
    return condwake.attach(COND, list(targets))


def test_sweep_wakes_a_ledger_pan_when_the_target_issue_closes(conn, wakes):
    target = _issue(conn)
    me = _waiter(conn, _cond(Target("issue", target)))
    assert batch.wake_cond_met(conn) == {"woken": 0, "failed_notice": 0, "held": 0}
    assert wakes == []
    tracker.update(conn, target, state="done")
    assert batch.wake_cond_met(conn) == {"woken": 1, "failed_notice": 0, "held": 0}
    assert [w["iid"] for w in wakes] == [me] and wakes[0]["by"] == "date"
    assert wakes[0]["head"].startswith(f"기다리던 대상(#{target} 닫힘)이 끝났다 — 때({resvtime.text(DAY)}) 전에 깨운다. 남은 조건이 있어 "
                                       "다시 기다리면 끝난 대상은 표지에서 빼고")
    assert f"판 2 의 조건 「{COND}" in wakes[0]["head"]
    assert wakes[0]["live"].startswith(wakes[0]["head"].splitlines()[0]) and "지금 자리에서" in wakes[0]["live"]
    logs = _logs(conn, me)
    assert f"[판 깨움] 판 2 {DAY} — launched" in logs
    assert f"[조건 깨움] 판 2 — 대상(#{target} 닫힘)이 끝나 날짜 {DAY} 전에 깨웠다 — launched" in logs
    assert pan_ledger.pan_woken(conn, me, 2, DAY)


def test_sweep_wakes_when_the_target_pan_finishes(conn, wakes):
    target = _issue(conn, _ledger("상태: 진행"))
    me = _waiter(conn, _cond(Target("issue", target, 1)))
    assert batch.wake_cond_met(conn)["woken"] == 0
    tracker.update(conn, target, body=_ledger("상태: 끝남 abcdef1"))
    assert batch.wake_cond_met(conn)["woken"] == 1 and [w["iid"] for w in wakes] == [me]
    assert any("대상(#%d 판 1 착지)이 끝나" % target in t for t in _logs(conn, me))


def test_sweep_wakes_a_row_reservation(conn, wakes):
    target = _issue(conn)
    me = _row_waiter(conn, _cond(Target("issue", target)))
    tracker.update(conn, target, state="done")
    assert batch.wake_cond_met(conn)["woken"] == 1
    assert wakes[0]["iid"] == me and wakes[0]["head"].startswith(f"기다리던 대상(#{target} 닫힘)이 끝났다 — 때({resvtime.text(DAY)}) 전에 깨운다.")
    assert "남은 일을 이어라." in wakes[0]["head"]
    row = tracker.get(conn, me)
    assert row["resv_at"] == ""                                       # launched 면 예약 칸이 빈다
    assert any(t.startswith("[조건 깨움] 예약 %s —" % DAY[5:]) for t in _logs(conn, me))
    assert batch.wake_cond_met(conn)["woken"] == 0 and len(wakes) == 1


def test_all_targets_must_be_met(conn, wakes):
    a, b = _issue(conn), _issue(conn)
    rid = _mr(conn, b, "waiting")
    me = _waiter(conn, _cond(Target("issue", a), Target("merge", rid)))
    tracker.update(conn, a, state="done")
    assert batch.wake_cond_met(conn)["woken"] == 0 and wakes == []
    tracker.merge_req_mark(conn, rid, "merged")
    assert batch.wake_cond_met(conn)["woken"] == 1
    assert f"#{a} 닫힘 · 큐 {rid} 머지" in wakes[0]["head"] and wakes[0]["iid"] == me


def test_second_tick_and_the_morning_date_wake_do_not_wake_again(conn, wakes):
    target = _issue(conn, state="done")
    me = _waiter(conn, _cond(Target("issue", target)), day=DAY)
    # 조건이 이미 찬 기다림은 걸 때 409 지만 장부에 직접 적힌 것은 깨운다
    assert batch.wake_cond_met(conn)["woken"] == 1
    n = len(_logs(conn, me))
    assert batch.wake_cond_met(conn) == {"woken": 0, "failed_notice": 0, "held": 0}
    assert len(_logs(conn, me)) == n and len(wakes) == 1
    ok, line = batch.wake_waiting_pans(now=f"{DAY}T08:00:00", conn=conn)       # 그날 아침의 날짜 깨우기
    assert ok and line.startswith("판 깨움 0건") and len(wakes) == 1


def test_no_marker_means_the_date_wake_only(conn, wakes):
    _waiter(conn, COND)
    _row_waiter(conn, "#12 가 끝나면")
    assert batch.wake_cond_met(conn) == {"woken": 0, "failed_notice": 0, "held": 0} and wakes == []


@pytest.mark.parametrize("result", [("held", "12-20 까지 보관 중이다"), ("unknown", "")])
def test_held_and_unknown_leave_no_log_and_retry(conn, wakes, result):
    target = _issue(conn, state="done")
    me = _waiter(conn, _cond(Target("issue", target)))
    wakes.box["result"] = result
    before = _logs(conn, me)
    for _ in range(3):
        assert batch.wake_cond_met(conn) == {"woken": 0, "failed_notice": 0, "held": 1}
    assert _logs(conn, me) == before and not pan_ledger.pan_woken(conn, me, 2, DAY)
    assert len(wakes) == 3 and wakes[0]["unknown_head"] == ""         # 실패 줄을 남기지 말라는 표시
    wakes.box["result"] = ("launched", "launched · zzzz")
    assert batch.wake_cond_met(conn)["woken"] == 1                     # 막은 것이 풀리면 깨운다


def test_registry_outage_is_silent_for_the_cond_wake(conn, monkeypatch):
    import sessguard

    def _rows(*a, **k):
        raise sessguard.RegistryError("폴더를 못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", _rows)
    target = _issue(conn, state="done")
    me = _waiter(conn, _cond(Target("issue", target)))
    before = _logs(conn, me)
    for _ in range(2):
        assert batch.wake_cond_met(conn)["held"] == 1
    assert _logs(conn, me) == before


def test_human_hold_is_silent(conn, wakes):
    target = _issue(conn, state="done")
    me = _waiter(conn, _cond(Target("issue", target)))
    tracker.update(conn, me, state="hold")
    before = _logs(conn, me)
    assert batch.wake_cond_met(conn) == {"woken": 0, "failed_notice": 0, "held": 1}
    assert _logs(conn, me) == before and wakes == []


def test_closed_waiters_and_acct_parked_are_skipped(conn, wakes):
    target = _issue(conn, state="done")
    closed = _waiter(conn, _cond(Target("issue", target)))
    tracker.update(conn, closed, state="done")
    parked = _waiter(conn, _cond(Target("issue", target)))
    tracker.update(conn, parked, tags=tracker.WAIT_ACCT_TAG)
    assert batch.wake_cond_met(conn)["woken"] == 0 and wakes == []


def test_failed_merge_target_notifies_once(conn, wakes, notes):
    other = _issue(conn)
    rid = _mr(conn, other, "failed", "b-fail")
    me = _waiter(conn, _cond(Target("merge", rid)))
    for _ in range(3):
        assert batch.wake_cond_met(conn)["woken"] == 0
    logs = [t for t in _logs(conn, me) if t.startswith(batch.COND_FAIL_TAG)]
    assert len(logs) == 1 and f"큐 {rid}(#{other} b-fail)" in logs[0] and "실패" in logs[0] and DAY in logs[0]
    assert len(notes) == 1 and notes[0]["kind"] == "merge_resume" and notes[0]["issue_id"] == me
    assert wakes == [] and not pan_ledger.pan_woken(conn, me, 2, DAY)       # 기다림은 날짜까지 남는다
    # 취소도 같다 — 다른 요청이라 새로 한 번
    rid2 = _mr(conn, other, "canceled", "b-cancel")
    me2 = _row_waiter(conn, _cond(Target("merge", rid2)))
    batch.wake_cond_met(conn)
    batch.wake_cond_met(conn)
    assert len(notes) == 2 and sum(t.startswith(batch.COND_FAIL_TAG) for t in _logs(conn, me2)) == 1
    # 한 요청이 둘 다 pending 이 아니고 실패가 섞이면 다른 대상이 찼어도 깨우지 않는다
    done = _issue(conn, state="done")
    me3 = _waiter(conn, _cond(Target("issue", done), Target("merge", rid)))
    assert batch.wake_cond_met(conn)["woken"] == 0 and wakes == []
    assert sum(t.startswith(batch.COND_FAIL_TAG) for t in _logs(conn, me3)) == 1


def test_one_wake_per_issue_per_tick(conn, wakes):
    done = _issue(conn, state="done")
    cond = _cond(Target("issue", done))
    me = _issue(conn, ("<!-- 이정표:시작 -->\n## 판 장부\n크기: L\n판수: 2\n\n"
                       f"### 판 1/2 — 앞\n크기: M\n상태: 기다림 {DAY} — {cond}\n\n"
                       f"### 판 2/2 — 뒤\n크기: M\n상태: 기다림 {DAY} — {cond}\n<!-- 이정표:끝 -->\n"))
    assert batch.wake_cond_met(conn)["woken"] == 1 and len(wakes) == 1
    assert pan_ledger.pan_woken(conn, me, 1, DAY) and not pan_ledger.pan_woken(conn, me, 2, DAY)


# ── 「X 머지 뒤 깨운다」가 X 실패로 끝날 때 — `notice_failed_merge_waits` ──

def _wait_merge(conn, iid, **kw):
    tracker.update(conn, iid, tags="wait:merge", **kw)


def test_notice_for_a_wait_flag_whose_request_failed(conn, notes):
    other = _issue(conn)
    rid = _mr(conn, other, "failed", "feat-x")
    a, b = _issue(conn), _issue(conn)
    for w in (a, b):
        _wait_merge(conn, w)
        tracker.add_event(conn, issues.CONFLICT_WAIT_EV, issue_id=w, detail=str(rid))
    for _ in range(3):
        out = batch.notice_failed_merge_waits(conn)
    assert out == {"waiters": 0, "requests": 0}                       # 둘째 tick 부터는 아무것도 없다
    assert len(notes) == 1 and f"큐 {rid}" in notes[0]["title"] and f"#{a}" in notes[0]["body"] and f"#{b}" in notes[0]["body"]
    for w in (a, b):
        lines = [t for t in _logs(conn, w) if t.startswith(batch.MERGE_WAIT_FAIL_TAG)]
        assert len(lines) == 1 and f"큐 {rid}(#{other} feat-x)이 실패로 끝났다" in lines[0]
        assert "wait:merge" in tracker.get(conn, w)["tags"]            # 태그는 그대로


def test_notice_first_run_counts(conn, notes):
    other = _issue(conn)
    rid = _mr(conn, other, "canceled")
    a = _issue(conn)
    _wait_merge(conn, a)
    tracker.add_event(conn, issues.CONFLICT_WAIT_EV, issue_id=a, detail=str(rid))
    assert batch.notice_failed_merge_waits(conn) == {"waiters": 1, "requests": 1}
    assert "취소로 끝났다" in [t for t in _logs(conn, a) if t.startswith(batch.MERGE_WAIT_FAIL_TAG)][0]


def test_notice_for_a_dep_waiter_whose_dep_failed(conn, notes):
    dep = _issue(conn)
    _mr(conn, dep, "merged", "old")
    rid = _mr(conn, dep, "failed", "again")                          # 마지막 요청이 실패
    w = _issue(conn)
    _wait_merge(conn, w)
    tracker.add_dep(conn, w, dep, allow_done=True)
    child = tracker.create(conn, "자식", size="S", parent_id=dep)
    tracker.update(conn, child, tags="wait:merge")
    assert batch.notice_failed_merge_waits(conn) == {"waiters": 2, "requests": 1}         # 확정 선행 w 와 자식(부모 관계)
    assert any(t.startswith(batch.MERGE_WAIT_FAIL_TAG) and f"큐 {rid}" in t for t in _logs(conn, w))
    assert any(t.startswith(batch.MERGE_WAIT_FAIL_TAG) for t in _logs(conn, child))
    assert len(notes) == 1 and f"#{w}" in notes[0]["body"] and f"#{child}" in notes[0]["body"]
    assert batch.notice_failed_merge_waits(conn) == {"waiters": 0, "requests": 0}


def test_notice_skips_self_waiters_and_landed_or_open(conn, notes):
    other = _issue(conn)
    rid = _mr(conn, other, "failed")
    me = _issue(conn)
    _wait_merge(conn, me)
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=me, detail=str(rid))      # 자기 머지 대기
    open_dep = _issue(conn)
    _mr(conn, open_dep, "waiting", "open-b")
    w = _issue(conn)
    _wait_merge(conn, w)
    tracker.add_dep(conn, w, open_dep, allow_done=True)
    done_dep = _issue(conn, state="done")
    _mr(conn, done_dep, "failed", "x")
    w2 = _issue(conn)
    _wait_merge(conn, w2)
    tracker.add_dep(conn, w2, done_dep, allow_done=True)
    assert batch.notice_failed_merge_waits(conn) == {"waiters": 0, "requests": 0} and notes == []


def test_notice_re_raised_request_is_noticed_again(conn, notes):
    dep = _issue(conn)
    r1 = _mr(conn, dep, "failed", "b1")
    w = _issue(conn)
    _wait_merge(conn, w)
    tracker.add_dep(conn, w, dep, allow_done=True)
    batch.notice_failed_merge_waits(conn)
    r2 = _mr(conn, dep, "failed", "b2")
    assert batch.notice_failed_merge_waits(conn) == {"waiters": 1, "requests": 1}
    assert len(notes) == 2 and r1 != r2


# ── 머지 워커 tick ───────────────────────────────────────────────────

def test_tick_reports_the_two_new_steps(conn, monkeypatch, capsys):
    import merge_worker
    monkeypatch.setattr(merge_worker, "drain", lambda *a, **k: {"merged": 0})
    monkeypatch.setattr(merge_worker.worktree_archive, "prune", lambda days=30: 0)
    monkeypatch.setattr(batch, "wake_cond_met", lambda c, *a, **k: {"woken": 0, "failed_notice": 0, "held": 0})
    monkeypatch.setattr(batch, "notice_failed_merge_waits", lambda c: {"waiters": 0, "requests": 0})
    assert merge_worker.main(["--tick"]) == 0
    printed = capsys.readouterr().out
    assert "'cond_wakes': {'woken': 0, 'failed_notice': 0, 'held': 0}" in printed, printed
    assert "'merge_wait_fail': {'waiters': 0, 'requests': 0}" in printed, printed


def test_tick_steps_are_independent(conn, monkeypatch, capsys):
    import merge_worker
    monkeypatch.setattr(merge_worker, "drain", lambda *a, **k: {"merged": 0})
    monkeypatch.setattr(merge_worker.worktree_archive, "prune", lambda days=30: 0)

    def _boom(*a, **k):
        raise RuntimeError("깨우기 폭발")
    monkeypatch.setattr(batch, "wake_cond_met", _boom)
    monkeypatch.setattr(batch, "notice_failed_merge_waits", lambda c: {"waiters": 0, "requests": 0})
    assert merge_worker.main(["--tick"]) == 0
    printed = capsys.readouterr().out
    assert "cond_wake_error" in printed and "'merge_wait_fail': {" in printed, printed


# ── 안내 문구 ─────────────────────────────────────────────────────────

def test_guidance_is_the_same_sentence_everywhere(conn):
    import resvact
    g = condwake.GUIDE
    assert "--cond-issue <번호>[:<판>]" in g and "--cond-merge <요청번호>" in g and "날짜 전에 깬다" in g
    assert g in issues._wait_line(7)
    assert g in pan_ledger.prompt_block(_ledger(), 7)
    iid = _issue(conn, _ledger())
    assert condwake.GUIDE_SHORT in pan_ledger.close_gate(conn, iid, "/opt/wd/bin")
    assert condwake.GUIDE_SHORT in resvact.followup_hint(7)
    p = pan_ledger.Pan(k=2, n=2, title="", state="기다림", date=DAY, cond=COND)
    assert g in batch._pan_wake_sentence(7, p) and g in batch._pan_wake_sentence(7, p, "#5 닫힘")
    assert g in batch._pan_wake_sentence(7, pan_ledger.Pan(k=0, n=0, title="", date=DAY, cond=COND))


@pytest.mark.parametrize("text,want", [
    ("#5", [condwake.Target("issue", 5)]), ("#5 판 2", [condwake.Target("issue", 5, 2)]), ("큐 7", [condwake.Target("merge", 7)]),
    ("#5,큐 7", [condwake.Target("issue", 5), condwake.Target("merge", 7)]),
    ("#5 · #6", [condwake.Target("issue", 5), condwake.Target("issue", 6)]), ("#5 #6", [condwake.Target("issue", 5), condwake.Target("issue", 6)]),
    ("", []), ("#5 판", None), ("abc", None),
])
def test_parse_items_reads_the_window_field(text, want):
    """예약 창의 「더 일찍 띄울 조건」 칸(이슈 #20485 3-2)."""
    assert condwake.parse_items(text) == want


def test_mark_body_keeps_text_outside_the_grammar():
    assert condwake.mark_body("x [깨울 대상: push 뒤]") == "push 뒤" and condwake.mark_body("x") == ""


# ── 목록 행의 「무엇을 기다리나」(이슈 #20537) ─────────────────────────────

def test_waiting_text_names_only_what_has_not_come(conn, monkeypatch):
    got = {7: condwake.MET, 8: condwake.PENDING, 9: condwake.PENDING}
    monkeypatch.setattr(condwake, "state", lambda _c, t: got[t.n])
    w = lambda *ts: condwake.waiting_text(conn, condwake.attach(COND, ts))
    assert w(Target("merge", 7), Target("issue", 8, 3)) == "#8 판 3 착지 기다림"
    assert w(Target("issue", 8), Target("issue", 9)) == "#8 닫힘 외 1 기다림"
    assert w(Target("merge", 7)) == "" and condwake.waiting_text(conn, COND) == ""      # 다 왔거나 표지가 없다
    got[9] = condwake.FAILED
    assert w(Target("issue", 8), Target("merge", 9)) == "큐 9 머지 실패"                # 실패는 저절로 안 깬다


def test_failed_request_raised_again_and_landed_is_not_a_reason(conn):
    """앞 요청이 실패하고 같은 가지의 뒤 요청이 착지했으면 앞 실패를 까닭으로 말하지 않는다(이슈 #20762 — #20757 의 큐 3417 과 3419)."""
    iid = _issue(conn)
    old = _mr(conn, iid, "failed")
    w = lambda *ts: condwake.waiting_text(conn, condwake.attach(COND, ts))
    assert w(Target("merge", old)) == f"큐 {old} 머지 실패"
    _mr(conn, iid, "merged", branch="b2")                                     # 다른 가지의 착지는 이 일이 아니다
    assert w(Target("merge", old)) == f"큐 {old} 머지 실패"
    _mr(conn, iid, "merged")
    assert w(Target("merge", old)) == ""
    other = _issue(conn)
    assert w(Target("merge", old), Target("issue", other)) == f"#{other} 닫힘 기다림"
    assert condwake.left(conn, condwake.attach(COND, [Target("merge", old), Target("issue", other)])) == (None, [Target("issue", other)])
    assert condwake.state(conn, Target("merge", old)) == condwake.FAILED      # 깨우기 판정은 그대로다 — 저절로 띄우는 규칙은 안 바꾼다
