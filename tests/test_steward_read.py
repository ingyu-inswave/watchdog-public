"""#914 Task 2 — 관리인 읽기 층: 후보·전체 지도·sheet·실행권 상태·하루 사용량."""
import re
import time

import pytest

import defaults
import links
import steward
import tracker
from helpers import new_issue


@pytest.fixture(autouse=True)
def _clean_src():
    """스레드 출처는 프로세스에 남는다 — 테스트 사이에 새지 않게 앞뒤로 지운다."""
    tracker.clear_src()
    yield
    tracker.clear_src()


def _ids(rows):
    return [r["id"] for r in rows]


def _excluded(conn, case):
    """spec 5.1 조건 하나로 후보에서 빠져야 하는 이슈를 만든다."""
    if case == "owner_me":
        return new_issue(conn, "x", owner="me")
    if case == "owner_claude":
        return new_issue(conn, "x", owner="claude")        # web 출처라 확정된다
    if case in ("hold", "doing"):
        return new_issue(conn, "x", state=case)
    if case == "done":
        iid = new_issue(conn, "x")
        tracker.update(conn, iid, state="done", end_kind="완료")
        return iid
    if case == "idea":
        return new_issue(conn, "x", kind="idea", size=None)
    if case == "archived":
        iid = new_issue(conn, "x")
        conn.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (iid,))
        conn.commit()
        return iid
    if case == "coord":
        return new_issue(conn, "x", tags=tracker.COORD_TAG)
    if case == "fragment":
        parent = new_issue(conn, "조정", tags=tracker.COORD_TAG)
        return new_issue(conn, "x", parent_id=parent)
    if case == "session":
        iid = new_issue(conn, "x")
        tracker.add_session(conn, iid, "batch-x", bg_id="deadbeef")
        return iid
    if case == "open_decision":
        iid = new_issue(conn, "x")
        conn.execute("INSERT INTO issue_decision(issue_id, seq, title, state, created)"
                     " VALUES (?,?,?,?,?)", (iid, 1, "물음", "open", "2026-10-06T09:00:00"))
        conn.commit()
        return iid
    tag = {"tag_human": steward.TAG_HUMAN, "tag_defer": steward.TAG_DEFER,
           "tag_suggest": steward.TAG_SUGGEST, "tag_spawn": tracker.SPAWN_TAG,
           "tag_wait": "wait:push"}[case]
    return new_issue(conn, "x", tags=f"관제소,{tag}")


@pytest.mark.parametrize("case", [
    "owner_me", "owner_claude", "hold", "doing", "done", "idea", "archived",
    "coord", "fragment", "session", "open_decision", "tag_human", "tag_defer",
    "tag_suggest", "tag_spawn", "tag_wait"])
def test_each_spec_condition_drops_the_issue(conn, case):
    keep = new_issue(conn, "후보")
    gone = _excluded(conn, case)
    ids = _ids(steward.candidates(conn))
    assert keep in ids and gone not in ids


def test_candidates_are_oldest_first(conn):
    a = new_issue(conn, "a")
    b = new_issue(conn, "b")
    assert _ids(steward.candidates(conn)) == [a, b]


def test_a_picked_issue_brings_its_siblings_even_past_the_limit(conn):
    parent = new_issue(conn, "부모")
    tracker.update(conn, parent, state="done", end_kind="완료")
    a = new_issue(conn, "형제 a", parent_id=parent)
    loner = new_issue(conn, "외톨이")
    b = new_issue(conn, "형제 b", parent_id=parent)
    c = new_issue(conn, "형제 c", parent_id=parent)
    assert _ids(steward.candidates(conn, limit=1)) == [a, b, c]
    assert _ids(steward.candidates(conn, limit=4)) == [a, b, c, loner]


def test_action_recheck_keeps_a_suggested_issue_but_selection_drops_it(conn):
    iid = new_issue(conn, "제안된 것", tags=steward.TAG_SUGGEST)
    assert steward.candidates(conn) == []
    assert steward.is_candidate(conn, iid) is True
    assert steward.is_candidate(conn, iid, for_action=False) is False


def test_board_lists_open_doing_hold_but_not_done(conn, monkeypatch):
    o = new_issue(conn, "열림")
    d = new_issue(conn, "진행", state="doing")
    h = new_issue(conn, "보류", state="hold")
    x = new_issue(conn, "닫힘")
    tracker.update(conn, x, state="done", end_kind="완료")
    monkeypatch.setattr(links, "branch_of_issue", lambda c, i, probe=None: (
        links.BranchOf("claude", "worktree-i9-x", "main", "queued") if i == d else None))
    head, lines = steward.board(conn)
    assert head.startswith("열린·진행·보류 3건")
    assert any(line.startswith(f"#{o} 열림") for line in lines)
    assert any(line.startswith(f"#{h} 보류") for line in lines)
    assert not any(line.startswith(f"#{x} ") for line in lines)
    doing = next(line for line in lines if line.startswith(f"#{d} "))
    assert "브랜치 worktree-i9-x" in doing


def test_board_marks_deps_with_their_state(conn):
    a = new_issue(conn, "선행")
    b = new_issue(conn, "후행")
    assert tracker.add_dep(conn, b, a) is None
    _head, lines = steward.board(conn)
    assert f"선행 #{a}(open)" in next(line for line in lines if line.startswith(f"#{b} "))


def test_board_marks_a_live_session(conn):
    d = new_issue(conn, "진행", state="doing")
    tracker.add_session(conn, d, "batch-x", bg_id="aaaa1111")
    agents = {"aaaa1111": {"id": "aaaa1111", "state": "working", "pid": "1"}}
    _head, lines = steward.board(conn, agents=agents)
    assert "세션 살아 있음" in next(line for line in lines if line.startswith(f"#{d} "))


def test_board_over_the_cap_keeps_only_open_ones(conn, monkeypatch):
    monkeypatch.setattr(steward, "BOARD_MAX", 2)
    new_issue(conn, "a")
    new_issue(conn, "b")
    new_issue(conn, "c", state="hold")
    head, lines = steward.board(conn)
    assert len(lines) == 2
    assert "열린 것(보관 제외) 2건만" in head


def test_settings_have_spec_defaults(conn):
    assert defaults.get(conn, "steward.mode") == "suggest"
    assert defaults.choices("steward.mode") == ("suggest", "run")
    assert defaults.get(conn, "steward.daily_cap") == 30
    assert defaults.choices("steward.daily_cap") == (10, 20, 30, 40, 50, 60)
    assert defaults.get(conn, "steward.focus") == ""
    assert defaults.accepts("steward.focus", "이번 주: 알파은행 회신(10/7) / 미뤄도 됨: 매뉴얼")
    assert not defaults.accepts("steward.focus", "두 줄\n메모")
    assert not defaults.accepts("steward.focus", "가" * 501)


def test_lease_state_reads_two_settings(conn):
    assert steward.lease_state(conn, "2026-10-06T09:00:00")["open"] is False
    tracker.setting_set(conn, "steward.lease_opened", "2026-10-06T09:00:00")
    tracker.setting_set(conn, "steward.lease_until", "2026-10-06T11:00:00")
    s = steward.lease_state(conn, "2026-10-06T10:59:59")
    assert s["open"] and not s["expired"] and s["opened"] == "2026-10-06T09:00:00"
    s = steward.lease_state(conn, "2026-10-06 11:00:00")      # 공백 꼴도 같은 시각
    assert not s["open"] and s["expired"]


def test_round_mode_is_the_mode_seen_at_lease_open(conn):
    assert steward.round_mode(conn) == "suggest"
    tracker.setting_set(conn, "steward.mode_seen", "suggest")
    tracker.setting_set(conn, "steward.mode", "run")
    assert steward.mode(conn) == "run"
    assert steward.round_mode(conn) == "suggest"


def test_actions_today_counts_only_steward_source_and_counted_heads(conn):
    iid = new_issue(conn, "x")
    tracker.add_log(conn, iid, "[정리자 승인] 근거 — launched", src=("steward", "launch"))
    tracker.add_log(conn, iid, "[정리자 닫음] 중복 #1 — 근거", src=("steward", "close"))
    tracker.add_log(conn, iid, "[정리자 미룸] 메모", src=("steward", "defer"))
    tracker.add_log(conn, iid, "[정리자 제안] 승인 — 근거", src=("steward", "launch"))
    tracker.add_log(conn, iid, "[정리자 승인] 흉내", src=("cli", "issue-log"))
    assert steward.actions_today(conn) == 2
    assert steward.actions_today(conn, "1999-01-01") == 0


def test_sheet_carries_mode_focus_board_and_facts(conn):
    tracker.setting_set(conn, "steward.focus", "이번 주: KB 설치 준비")
    p = new_issue(conn, "부모")
    tracker.update(conn, p, state="done", end_kind="완료")
    a = new_issue(conn, "형제 a", parent_id=p, body="본문 " * 400)
    b = new_issue(conn, "형제 b", parent_id=p)
    sh = steward.sheet(conn, now="2026-10-06T09:00:00")
    assert sh["mode"] == "suggest" and sh["focus"] == "이번 주: KB 설치 준비"
    assert [f["id"] for f in sh["issues"]] == [a, b]
    fa = sh["issues"][0]
    assert fa["parent"] == p and fa["siblings"] == [f"#{b}(open) 형제 b"]
    assert len(fa["body"]) == steward.BODY_HEAD
    assert sh["lease"]["open"] is False
    assert sh["cap"] == {"limit": 30, "used": 0}
    text = steward.sheet_text(sh)
    assert "모드 제안" in text and "이번 주: KB 설치 준비" in text
    assert f"### #{a} 형제 a" in text and "## 전체 지도" in text


# ── 변이로 확인한 빈틈 메움 ─────────────────────────────────────────────────
# 위 테스트만으로는 steward.py 를 비튼 변이가 초록이던 자리다 — `is_candidate` 가 iid 를
# 무시, `COUNTED` 에서 병합·선행 줄머리 탈락, 후보 상한 경계 `>=`→`>`, 지도의 `·제안` 표식
# 탈락 같은 것. 뒤 태스크(판정 층·요약·CLI)가 이 계약을 믿고 쓴다.

def test_is_candidate_answers_for_that_issue_only(conn):
    keep = new_issue(conn, "후보")
    gone = new_issue(conn, "사람 몫", tags=f"관제소,{steward.TAG_HUMAN}")
    assert steward.is_candidate(conn, keep) is True
    assert steward.is_candidate(conn, gone) is False
    assert steward.is_candidate(conn, 99999) is False


def test_candidates_stop_exactly_at_the_limit(conn):
    ids = [new_issue(conn, f"이슈 {n}") for n in range(11)]
    assert steward.ROUND_LIMIT == 10
    assert _ids(steward.candidates(conn, limit=2)) == ids[:2]
    assert _ids(steward.candidates(conn)) == ids[:10]


def test_board_marks_a_proposed_dep(conn):
    a = new_issue(conn, "선행")
    b = new_issue(conn, "후행")
    assert tracker.add_dep(conn, b, a) is None
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?", (b, a))
    conn.commit()
    _head, lines = steward.board(conn)
    assert f"선행 #{a}(open·제안)" in next(line for line in lines if line.startswith(f"#{b} "))


def test_board_line_carries_size_owner_parent_and_tags(conn):
    p = new_issue(conn, "부모")
    tracker.update(conn, p, state="done", end_kind="완료")
    plain = new_issue(conn, "맨몸")
    legacy = new_issue(conn, "옛 행")
    conn.execute("UPDATE issue SET size=NULL WHERE id=?", (legacy,))      # 크기 게이트 전의 행
    conn.commit()
    rich = new_issue(conn, "자식", size="M", owner="claude", parent_id=p,
                     tags="관제소,wait:push")
    _head, lines = steward.board(conn)
    assert f"#{plain} 맨몸 · open · S · 담당 -" in lines
    assert f"#{legacy} 옛 행 · open · 크기? · 담당 -" in lines
    assert f"#{rich} 자식 · open · M · 담당 claude · 부모 #{p} · 태그 관제소,wait:push" in lines


def test_board_at_the_cap_lists_all_and_over_it_drops_archived(conn, monkeypatch):
    monkeypatch.setattr(steward, "BOARD_MAX", 3)
    new_issue(conn, "a")
    new_issue(conn, "b")
    new_issue(conn, "c", state="hold")
    head, lines = steward.board(conn)                        # 딱 상한 — 전부 싣는다
    assert len(lines) == 3 and "넘어" not in head
    z = new_issue(conn, "보관")
    conn.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (z,))
    conn.commit()
    head, lines = steward.board(conn)                        # 넘으면 보관을 뺀 열린 것만
    assert len(lines) == 2 and not any(line.startswith(f"#{z} ") for line in lines)
    assert "열린 것(보관 제외) 2건만" in head


def test_lease_state_without_a_lease_is_neither_open_nor_expired(conn):
    assert steward.lease_state(conn, "2026-10-06T09:00:00") == {
        "open": False, "opened": "", "until": "", "expired": False}


def test_ts_is_the_tracker_now_shape():
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", steward._ts())
    assert steward._ts("2026-10-06 09:00:00") == "2026-10-06T09:00:00"
    assert steward._ts("2026-10-06T09:00:00.123456") == "2026-10-06T09:00:00"


@pytest.mark.parametrize("head", ["[정리자 승인]", "[정리자 닫음]", "[정리자 병합]", "[정리자 선행]"])
def test_actions_today_counts_each_of_the_four_heads(conn, head):
    iid = new_issue(conn, "x")
    tracker.add_log(conn, iid, f"{head} 근거", src=("steward", "x"))
    assert steward.actions_today(conn) == 1


def test_age_days_counts_whole_days_since_creation(conn):
    iid = new_issue(conn, "묵은 것")
    old = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3.5 * 86400))
    conn.execute("UPDATE issue SET created=? WHERE id=?", (old, iid))
    conn.commit()
    assert steward.sheet(conn)["issues"][0]["age_days"] == 3
    assert steward._age_days("꼴이 아님") is None


def test_a_blank_focus_reads_as_empty(conn):
    tracker.setting_set(conn, "steward.focus", "   ")
    assert steward.focus(conn) == ""
    assert "(비어 있음 — 오래된 것부터 본다)" in steward.sheet_text(steward.sheet(conn))


def test_sheet_wires_cap_modes_lease_and_deps(conn):
    tracker.setting_set(conn, "steward.daily_cap", "40")
    tracker.setting_set(conn, "steward.mode", "run")
    tracker.setting_set(conn, "steward.mode_seen", "suggest")
    tracker.setting_set(conn, "steward.lease_opened", "2026-10-06T09:00:00")
    tracker.setting_set(conn, "steward.lease_until", "2026-10-06T11:00:00")
    a = new_issue(conn, "선행")
    b = new_issue(conn, "후행")
    assert tracker.add_dep(conn, b, a) is None
    tracker.add_log(conn, a, f"{steward.HEAD_LAUNCH} 근거", src=("steward", "launch"))
    sh = steward.sheet(conn, now="2026-10-06T10:00:00")
    assert sh["mode"] == "suggest" and sh["setting_mode"] == "run"      # 회차 모드는 연 때 찍은 값
    assert sh["cap"] == {"limit": 40, "used": 1}
    assert sh["lease"]["open"] is True
    assert sh["board_head"].startswith("열린·진행·보류 2건")
    assert next(f for f in sh["issues"] if f["id"] == b)["deps"] == [f"#{a}(open)"]
    text = steward.sheet_text(sh)
    assert "실행권 열림 ~11:00" in text and "하루 상한 1/40" in text
    assert f"선행: #{a}(open)" in text


def test_sheet_text_lays_out_the_issue_blocks(conn):
    iid = new_issue(conn, "제목", size="M", prio="high", tags="관제소", body="본문 한 줄")
    assert tracker.set_owner_hint(conn, iid, "claude") is None
    p = new_issue(conn, "부모")
    tracker.update(conn, p, state="done", end_kind="완료")
    a = new_issue(conn, "형제 a", parent_id=p)
    b = new_issue(conn, "형제 b", parent_id=p)
    text = steward.sheet_text(steward.sheet(conn))
    assert ("### #%d 제목\n"
            "크기 M · 분류 제안 claude · 우선순위 high · 0일째 · 태그 관제소\n"
            "부모 없음\n형제: 없음\n선행: 없음\n본문 한 줄" % iid) in text
    assert ("### #%d 형제 a\n"
            "크기 S · 분류 제안 없음 · 우선순위 normal · 0일째 · 태그 없음\n"
            "부모 #%d\n형제: #%d(open) 형제 b\n선행: 없음\n(본문 없음)" % (a, p, b)) in text
