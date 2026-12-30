"""흔들리는 시험을 이슈 하나로 모은다(이슈 #20837 판 3).

그물의 축: ① 서로 다른 이슈의 요청 둘이면 3번을 안 기다리고 올린다 ② 열려 있으면 더 안 열고, 닫은 뒤 문턱에 다시 닿으면 새 이슈다
③ 여러 이슈를 흔든 시험의 이슈만 하루 둘까지 세션에 맡긴다 ④ 수리 지시문은 이미 맡은 이슈가 있는 시험만 알린다
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import flakyfix  # noqa: E402
import gatelog  # noqa: E402
import helpers  # noqa: E402
import merge_worker  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import conn, repo  # noqa: E402,F401 — fixture 재사용

T = "tests/t.py::a"


@pytest.fixture(autouse=True)
def _seat(monkeypatch):
    helpers.take_seat(monkeypatch)


def _req(conn, branch, iid=None):
    iid = iid or tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    return tracker.merge_req(conn, rid)


def _flaky(conn, row, test=T):
    return merge_worker._record_flaky(conn, row, [("pytest", test)])


def _raised(conn, test=T, tag="x"):
    """서로 다른 두 이슈의 요청이 흔든 시험 → 올라간 이슈 번호."""
    assert _flaky(conn, _req(conn, f"{tag}1"), test) == []
    iid, = _flaky(conn, _req(conn, f"{tag}2"), test)
    return iid


def _ago(days=0, seconds=0):
    return (dt.datetime.now() - dt.timedelta(days=days, seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S")


# ── 올리기 ────────────────────────────────────────────────────────────

def test_one_issue_waits_for_the_third_time(conn):
    iid = tracker.create(conn, "이슈", size="M")
    assert _flaky(conn, _req(conn, "a", iid)) == []
    assert _flaky(conn, _req(conn, "b", iid)) == []
    new, = _flaky(conn, _req(conn, "c", iid))
    body = tracker.get(conn, new)["body"]
    assert "30일 안 3번" in body and "서로 다른 이슈의 요청 2개" not in body
    assert f"#{iid}" in body


def test_two_issues_raise_at_the_second_time(conn):
    a, b = _req(conn, "a"), _req(conn, "b")
    assert _flaky(conn, a) == []
    new, = _flaky(conn, b)
    body = tracker.get(conn, new)["body"]
    assert "서로 다른 이슈의 요청 2개" in body
    assert f"#{a['issue_id']}" in body and f"#{b['issue_id']}" in body
    assert "열려 있는 동안에는" in body and "앞 이슈" not in body


def test_flaky_since_lists_distinct_issues_latest_first(conn):
    a = _req(conn, "a")
    b = _req(conn, "b")
    for i, (mr, at) in enumerate([(a["id"], _ago(3)), (b["id"], _ago(2)), (a["id"], _ago(1)), (9999, _ago(0))]):
        tracker.merge_flaky_add(conn, mr, "edge", f"lane{i}", T, at=at)
    g, = tracker.merge_flaky_since(conn, _ago(30))
    assert g["issues"] == [a["issue_id"], b["issue_id"]]      # 없는 요청(9999)은 안 센다


def test_an_open_issue_is_not_raised_again(conn):
    first = _raised(conn)
    for state in ("open", "doing", "hold"):
        assert tracker.update(conn, first, state=state)
        assert _flaky(conn, _req(conn, f"m{state}")) == []


def test_a_closed_issue_raises_a_new_one_that_points_back(conn):
    first = _raised(conn)
    conn.execute("UPDATE merge_flaky SET at=?", (_ago(2),))     # 닫기 앞의 흔들림
    conn.commit()
    assert tracker.update(conn, first, state="done")
    assert _flaky(conn, _req(conn, "c")) == [], "닫기 앞의 흔들림은 세지 않는다"
    second, = _flaky(conn, _req(conn, "d"))
    assert second != first
    body = tracker.get(conn, second)["body"]
    assert f"앞 이슈 #{first} 가 닫힌 뒤 다시 흔들렸다" in body
    assert tracker.merge_flaky_issue(conn, "edge", T) == second
    src = conn.execute("SELECT source FROM issue WHERE id=?", (second,)).fetchone()[0]
    assert src.endswith(f"@{first}")


def _close(conn, iid):
    """앞의 흔들림을 이틀 앞으로 밀고 이슈를 닫는다."""
    conn.execute("UPDATE merge_flaky SET at=?", (_ago(2),))
    conn.commit()
    assert tracker.update(conn, iid, state="done")


def test_shakes_before_the_fix_lands_are_not_counted(conn):
    """닫기가 착지보다 앞선다 — 고침이 큐에 서 있거나 막 들어가기 전에 흔들린 것은 이미 고친 시험이다."""
    first = _raised(conn)
    _close(conn, first)
    fix = _req(conn, "fix", first)["id"]
    assert _flaky(conn, _req(conn, "c")) == [] and _flaky(conn, _req(conn, "d")) == [], "고침이 아직 큐에 있다"
    tracker.merge_req_mark(conn, fix, "merged")
    conn.execute("UPDATE merge_flaky SET at=? WHERE at>?", (_ago(seconds=60), _ago(1)))
    conn.commit()
    assert _flaky(conn, _req(conn, "e")) == [], "들어가기 전의 둘은 세지 않는다"
    second, = _flaky(conn, _req(conn, "f"))
    assert "뒤로 2번이다" in tracker.get(conn, second)["body"]


def test_a_failed_fix_does_not_block_reopening(conn):
    first = _raised(conn)
    _close(conn, first)
    tracker.merge_req_mark(conn, _req(conn, "fix", first)["id"], "failed")
    assert _flaky(conn, _req(conn, "c")) == []
    assert len(_flaky(conn, _req(conn, "d"))) == 1


def test_a_deleted_issue_counts_from_when_it_was_raised(conn):
    first = _raised(conn)
    conn.execute("UPDATE merge_flaky SET at=?", (_ago(2),))
    conn.commit()
    assert tracker.delete(conn, first)
    assert _flaky(conn, _req(conn, "c")) == [], "지운 뒤 한 번에 다시 열리지 않는다"
    second, = _flaky(conn, _req(conn, "d"))
    assert "앞 이슈" not in tracker.get(conn, second)["body"]      # 없는 번호를 가리키지 않는다


def test_an_issue_moved_to_the_team_is_followed(conn, monkeypatch):
    import teampromote
    first = _raised(conn)
    team = tracker.create(conn, "팀으로 올린 이슈", size="S")
    monkeypatch.setattr(teampromote, "promoted_to", lambda c, i: team if i == first else None)
    _close(conn, first)                                             # 옛 행은 닫힌 채 남는다
    assert flakyfix.known(conn, "edge", [T]) == [(T, team)]
    assert _flaky(conn, _req(conn, "c")) == [] and _flaky(conn, _req(conn, "d")) == [], "팀 이슈가 열려 있다"


# ── 맡기기 ────────────────────────────────────────────────────────────

def _hand(conn):
    return flakyfix.hand_over(conn, merge_worker._flaky_since())


def _waits(conn):
    import batch
    return [r["id"] for r in batch.slot_waiters(conn)]


def test_two_a_day_and_the_third_the_next_day(conn):
    ids = [_raised(conn, f"tests/t.py::t{i}", f"g{i}") for i in range(3)]
    assert _hand(conn) == ids[:2]
    assert _waits(conn) == ids[:2]                            # 10분 tick 이 띄울 목록에 실제로 들었다
    assert [tracker.get(conn, i)["owner"] for i in ids] == ["", "", ""]          # 담당은 사람이 정한다
    assert _hand(conn) == []
    assert any("세션에 맡겼다(오늘 1/2)" in r["text"] for r in tracker.logs(conn, ids[0]))
    assert any("(오늘 2/2)" in r["text"] for r in tracker.logs(conn, ids[1]))
    conn.execute("UPDATE session_event SET at=? WHERE kind=?", (_ago(1), flakyfix.HANDED_EV))
    conn.commit()
    assert _hand(conn) == [ids[2]] and _waits(conn) == ids


def test_a_failed_launch_is_not_handed_again(conn):
    """자리 대기가 표식을 떼고 띄우다 실패했다 — 다시 맡기지 않고, 다음 날 몫은 뒤 이슈가 쓴다."""
    ids = [_raised(conn, f"tests/t.py::t{i}", f"g{i}") for i in range(4)]
    assert _hand(conn) == ids[:2]
    for i in ids[:2]:
        assert tracker.claim_issue_tag(conn, i, tracker.WAIT_SLOT_TAG)
    conn.execute("UPDATE session_event SET at=? WHERE kind=?", (_ago(1), flakyfix.HANDED_EV))
    conn.commit()
    assert _hand(conn) == ids[2:] and _waits(conn) == ids[2:]


def test_setting_keep_hands_nothing(conn):
    iid = _raised(conn)
    tracker.setting_set(conn, "flaky.launch", "keep")
    assert _hand(conn) == [] and _waits(conn) == []


@pytest.mark.parametrize("how", ["session", "hold_tag", "owner", "one_issue", "closed", "reserved", "bigger"])
def test_not_handed(conn, how):
    if how == "one_issue":
        mine = tracker.create(conn, "이슈", size="M")
        for b in ("a", "b"):
            assert _flaky(conn, _req(conn, b, mine)) == []
        iid, = _flaky(conn, _req(conn, "c", mine))
    else:
        iid = _raised(conn)
    if how == "session":
        tracker.add_session(conn, iid, "lbl", "11111111-2222-3333-4444-555555555555", "11111111")
    elif how == "hold_tag":
        tags = tracker.get(conn, iid)["tags"]
        assert tracker.update(conn, iid, tags=f"{tags},hold:no-launch")
    elif how == "owner":
        assert tracker.update(conn, iid, owner="me")
    elif how == "closed":
        assert tracker.update(conn, iid, state="done")
    elif how == "reserved":
        assert tracker.resv_set(conn, iid, (dt.date.today() + dt.timedelta(days=3)).isoformat(), "기다린다")
    elif how == "bigger":
        assert tracker.update(conn, iid, size="M")
    assert _hand(conn) == []
    assert tracker.WAIT_SLOT_TAG not in tracker.get(conn, iid)["tags"]


def test_tick_hands_over_and_reports(conn, capsys):
    iid = _raised(conn)
    assert merge_worker.main(["--tick"]) == 0
    assert f"'flaky_handed': [{iid}]" in capsys.readouterr().out
    assert _waits(conn) == [iid]


# ── 지시문 ────────────────────────────────────────────────────────────

def test_known_lists_tests_with_an_open_issue_of_another(conn):
    a = _raised(conn, "tests/a.py::x", "a")
    b = _raised(conn, "tests/b.py::y", "b")
    c = _raised(conn, "tests/c.py::z", "c")
    assert tracker.update(conn, c, state="done")
    names = ["tests/a.py::x", "tests/b.py::y", "tests/c.py::z", "tests/d.py::none"]
    assert flakyfix.known(conn, "edge", names) == [("tests/a.py::x", a), ("tests/b.py::y", b)]
    assert flakyfix.known(conn, "edge", names, but=b) == [("tests/a.py::x", a)]
    assert flakyfix.known(conn, "claude", names) == []


def _log_text(*names):
    return ("[claude-test] pytest : 실패 · rc=1 · %d failed in 1.0s\n" % len(names)
            + "".join(f"[claude-test] pytest 진 테스트 · FAILED {n} - boom\n" for n in names)
            + "[claude-test] 판정 : RED\n")


@pytest.fixture
def launched(monkeypatch, tmp_path, repo):
    """수리를 띄우는 길 — 지시문만 모은다."""
    seen = []
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda path, branch, listing=None: str(tmp_path))
    monkeypatch.setattr(merge_worker, "_notify", lambda *a, **k: None)
    monkeypatch.setattr(merge_worker.dispatch, "run_claude",
                        lambda prompt, **k: (seen.append(prompt), ("l", 0, ""))[1])
    return seen


def _red(conn, tail, *names):
    row = _req(conn, "red")
    detail = f"게이트 종료코드 1 — 짧은 점검 · {merge_worker.MINE_HEAD}{tail}"
    tracker.merge_req_mark(conn, row["id"], "failed", detail)
    gatelog.write(row["id"], _log_text(*names))
    return tracker.merge_req(conn, row["id"]), detail


def test_prompt_names_only_known_tests_that_are_not_this_requests_fault(conn, launched):
    a = _raised(conn, "tests/a.py::known", "a")
    _raised(conn, "tests/b.py::mine", "b")
    _raised(conn, "tests/p.py::t[a, (b) c]", "p")
    row, detail = _red(conn, "tests/b.py::mine(edge 에서 통과), tests/p.py::t[a, (b) c](edge 에 없음)",
                       "tests/a.py::known", "tests/b.py::mine", "tests/p.py::t[a, (b) c]", "tests/z.py::other")
    merge_worker.launch_repair(row, "gate_red", detail)
    prompt, = launched
    line = next(ln for ln in prompt.splitlines() if "이미 맡은 이슈" in ln)
    assert f"`tests/a.py::known` 은 #{a} 가 고친다" in line
    assert "tests/b.py::mine" not in line and "tests/p.py" not in line and "tests/z.py" not in line
    assert "잘렸다" not in prompt


@pytest.mark.parametrize("why", ["", merge_worker.UNSURE_HEAD + "진 시험 1개를 다시 재지 못했다"])
def test_prompt_does_not_say_leave_it_when_the_red_was_not_sorted(conn, launched, why):
    """누구 탓인지 가리지 않은 빨강(`[gate.quick]` 이 없는 저장소, 다시 못 잰 판)이면 이 브랜치가 그 시험을 정말 깼을 수 있다."""
    a = _raised(conn, "tests/a.py::known", "a")
    row, _ = _red(conn, "x", "tests/a.py::known")
    merge_worker.launch_repair(row, "gate_red", f"게이트 종료코드 1 — {why}")
    line = next(ln for ln in launched[0].splitlines() if f"#{a} 가 고친다" in ln)
    assert "파지 마라" not in line and "다시 돌려도 지면 여기서 고친다" in line


def test_prompt_warns_when_the_mine_list_was_cut(conn, launched):
    _raised(conn, "tests/a.py::known", "a")
    row, detail = _red(conn, "x.py::a(edge 에서 통과), x.py::b(edge 에서 통과), x.py::c(edge 에서 통과) 외 2건", "tests/a.py::known")
    merge_worker.launch_repair(row, "gate_red", detail)
    assert "목록이 잘렸다" in launched[0]


def test_prompt_is_untouched_without_a_known_test(conn, launched):
    row, detail = _red(conn, "x.py::a(edge 에서 통과) 외 1건", "tests/z.py::other")
    assert merge_worker.repair_prompt(row, "gate_red", detail, flaky=()) == merge_worker.repair_prompt(row, "gate_red", detail)
    merge_worker.launch_repair(row, "gate_red", detail)
    assert launched == [merge_worker.repair_prompt(row, "gate_red", detail)]


def test_a_conflict_prompt_reads_no_log(conn, launched, monkeypatch):
    _raised(conn, "tests/a.py::known", "a")
    row, _ = _red(conn, "x", "tests/a.py::known")
    monkeypatch.setattr(gatelog, "read", lambda rid: pytest.fail("충돌에는 로그를 안 읽는다"))
    merge_worker.launch_repair(row, "conflict", "충돌: a")
    assert "이미 맡은 이슈" not in launched[0]


def test_unreadable_log_still_launches(conn, launched, monkeypatch):
    row, detail = _red(conn, "x.py::a(edge 에서 통과)", "tests/a.py::known")

    def boom(rid):
        raise RuntimeError("로그가 깨졌다")
    monkeypatch.setattr(gatelog, "read", boom)
    merge_worker.launch_repair(row, "gate_red", detail)
    assert len(launched) == 1 and "이미 맡은 이슈" not in launched[0]
