"""세션 목록 화면(이슈 #1024 spec 4·7절)."""
import datetime as dt
import json
import os

import pytest
from helpers import fake_sessions, no_sessions, write_session
from transcript_data import lines, tool_use

import claude_run
import console
import hotkeys
import sessguard
import sessionlist as sl
import tracker
import ui

NOW = dt.datetime(2026, 10, 12, 15, 0, 0)
SID = "aaaaaaaa-1111-4222-8333-444444444444"
BG = SID[:8]


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _sess(conn, iid, bg, created, sid="", origin="launch"):
    conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin)"
                 " VALUES (?,?,?,?,?,?)", (iid, f"i{iid}", sid, created, bg, origin))
    conn.commit()


def _live(monkeypatch, sid=SID):
    write_session(os.environ["WATCHDOG_CLAUDE_SESSIONS"], sid, pid=4242, status="busy", proc_start="100")
    monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)


def _transcript(rows, sid=SID):
    d = os.path.join(os.environ["WATCHDOG_CLAUDE_PROJECTS"], "-x")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{sid}.jsonl"), "w", encoding="utf-8") as f:
        f.write(lines(rows))


@pytest.mark.parametrize("v,sig,want", [
    (("wait", "card"), {}, "질문 카드 · 답 기다림 20분"),
    (("wait", "perm"), {"block_min": 7}, "권한 요청 · 답 기다림 7분"),
    (("wait", "held"), {"block_min": 3}, "대화 글 승인 기다림 3분"),
    (("wait", "blocked"), {"quiet_min": 12, "detail": "사람 확인 필요"}, "막힘 12분째 · 사람 확인 필요"),
    (("wait", "relaunch"), {}, "끊김 5분째 — 다음 회차 띄워야 함"),     # 나를 기다림의 띄우기는 끊긴 회차뿐(#1117)
    (("wait", "perm"), {"block_min": 125}, "권한 요청 · 답 기다림 2시간 5분"),
    (("wait", "blocked"), {"quiet_min": 1500}, "막힘 1일 1시간째"),
    (("work", "quiet"), {"quiet_min": 60}, "조용함 1시간째"),
    (("work", "sub"), {"quiet_min": 2880}, "하위 작업 기다림 2일째 · 남은 6"),
    (("work", "sub"), {"quiet_min": 22}, "하위 작업 기다림 22분째 · 남은 6"),
    (("work", "quiet"), {"quiet_min": 20}, "조용함 20분째"),
    (("work", "job"), {}, "잡 상태 못 읽음"),
    (("unknown", "transcript"), {}, "대화 기록 못 읽음"),
    (("ended", "machine"), {"machine_wait": "wait:merge"}, "끝남 · 머지 기다림"),
    (("ended", "done"), {}, "끝남 · 리뷰"),
])
def test_status_line_rules(v, sig, want):
    base = dict(live=True, open_decisions=(), block="", block_min=None, tempo="", detail="",
                relaunch=False, sub_wait=False, quiet_min=None, machine_wait="")
    base.update(sig)
    row = {"open_card_min": 20, "stop_min": 5, "remaining": 6, "soon": False, "last_phase": "리뷰",
           "open_decision_phase": "계획", "open_decision_min": 25}
    assert sl.status_line(sl.Verdict(*v), sl.Signals(**base), row) == want


def test_status_line_decision_and_soon():
    s = sl.Signals(True, ((1, "x"),), "", None, "", "", False, False, None, "")
    row = {"open_decision_phase": "계획", "open_decision_min": 25}
    assert sl.status_line(sl.Verdict("wait", "decision"), s, row) == "계획 결정 · 답 기다림 25분"
    w = s._replace(open_decisions=(), detail="Task 5 리뷰 중")
    assert sl.status_line(sl.Verdict("work", "working"), w,
                          {"remaining": 2, "soon": True}) == "Task 5 리뷰 중 · 곧 끝남"


@pytest.mark.parametrize("m,live,want", [(45, True, "45분째"), (192, False, "3시간 12분"),
                                         (120, False, "2시간"), (0, True, "0분째"),
                                         (6053, False, "4일 4시간"), (6053, True, "4일 4시간째"),
                                         (1440, False, "1일")])
def test_run_text(m, live, want):
    assert sl.run_text(m, live) == want


@pytest.mark.parametrize("m,want", [(None, "0분"), (0, "0분"), (59, "59분"), (60, "1시간"), (61, "1시간 1분"),
                                    (1439, "23시간 59분"), (1440, "1일"), (1499, "1일"), (1500, "1일 1시간"),
                                    (6028, "4일 4시간"), (-3, "0분")])
def test_dur_text(m, want):
    """분 → 길이 글 하나(이슈 #1031) — 하루 넘으면 분은 버리고 「D일 H시간」."""
    assert sl.dur_text(m) == want


def test_long_cut_status_reads_in_days():
    s = sl.Signals(False, (), "", None, "", "", True, False, None, "")
    assert sl.status_line(sl.Verdict("wait", "relaunch"), s, {"stop_min": 6028}) == \
        "끊김 4일 4시간째 — 다음 회차 띄워야 함"
    row = {"open_decision_phase": "", "open_decision_min": 25}
    assert sl.status_line(sl.Verdict("wait", "decision"), s, row) == "결정 · 답 기다림 25분"


def test_list_card_open_is_wait(conn, monkeypatch):
    iid = tracker.create(conn, "카드 이슈", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _live(monkeypatch)
    _transcript([tool_use("AskUserQuestion", "toolu_Q", {"questions": []}, ts="2026-10-12T05:40:00.000Z")])
    rows, notes = sl.list_rows(conn, now=NOW)
    (r,) = rows
    assert (r["group"], r["kind"], r["status"]) == ("wait", "card", "질문 카드 · 답 기다림 20분")
    assert r["n"] == 1 and r["run"] == "1시간째"


def test_list_registry_error_banner_and_unknown_group(conn, monkeypatch):
    iid = tracker.create(conn, "모름", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)

    def boom():
        raise sessguard.RegistryError("권한 없음")
    monkeypatch.setattr(sessguard, "registry_rows", boom)
    rows, notes = sl.list_rows(conn, now=NOW)
    assert rows[0]["group"] == "unknown"
    assert any("세션이 살았는지 못 물어봤다" in n for n in notes)


def test_list_hides_old_ended_and_counts_more(conn):
    iid = tracker.create(conn, "오래 끝남", size="M")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    _sess(conn, iid, "cccccccc", "2026-10-05T09:00:00")
    rows, _ = sl.list_rows(conn, now=NOW)
    assert rows == []
    _r, _n, hidden = sl.list_rows_with_hidden(conn, now=NOW)
    assert hidden == 1
    rows, _ = sl.list_rows(conn, now=NOW, more=True)
    assert [r["key"] for r in rows] == ["cccccccc"]


def test_list_all_costs_missing_banner(conn, monkeypatch):
    fake_sessions(monkeypatch)          # 제공자는 있는데 이 세션 행이 아직 없다 — 개인판의 「집계 전」
    iid = tracker.create(conn, "비용 없음", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _live(monkeypatch)
    rows, notes = sl.list_rows(conn, now=NOW)
    assert rows[0]["cost"] == "집계 전"
    assert any("비용 못 읽음" in n for n in notes)


def test_issue_row_cost_is_all_rounds_total(conn, monkeypatch):
    """이슈 줄 비용은 전 회차 합이다(이슈 #20209) — 13회차 이슈가 지금 회차 1.8달러로만 보였다. 못 읽은 회차와
    단가를 못 찾아 0달러인 회차는 합에서 감추지 않고 풀이에 센다."""
    old1, old2 = "bbbbbbbb-1111-4222-8333-444444444444", "cccccccc-1111-4222-8333-444444444444"
    gone = "dddddddd-1111-4222-8333-444444444444"
    fake_sessions(monkeypatch, rows=[
        {"session_id": old1, "estimated_cost_usd": 50.0, "sub_cost_usd": 20.0, "output_tokens": 9},
        {"session_id": old2, "estimated_cost_usd": 0, "output_tokens": 9},          # 단가 못 찾음
        {"session_id": SID, "estimated_cost_usd": 1.5, "sub_cost_usd": 0.3, "output_tokens": 9}])
    iid = tracker.create(conn, "여러 회차", size="M")
    _sess(conn, iid, old1[:8], "2026-10-12T09:00:00", sid=old1)
    _sess(conn, iid, old2[:8], "2026-10-12T10:00:00", sid=old2)
    _sess(conn, iid, gone[:8], "2026-10-12T11:00:00", sid=gone)                  # 집계 전
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _live(monkeypatch)
    (r,), _ = sl.list_rows(conn, now=NOW)
    assert r["cost"] == "합 $71.8 이상" and r["cost_round"] == "$1.8"      # 모자란 합을 온전한 금액처럼 내지 않는다(이슈 #20700)
    t = r["cost_total"]
    assert (round(t.usd, 4), t.rounds, t.pending, t.unpriced) == (71.8, 4, 1, 1)
    html = sl.render_list([r], more_hidden=0)
    assert ('<span class="sl-cost" title="4회차 합 · 이번 회차 $1.8 · 집계 전 회차 1개는 빠졌다'
            ' · 단가를 못 찾은 모델이 든 회차 1개 · 시간을 모르는 회차 3개는 빠졌다">합 $71.8 이상</span>') in html
    # 목록 캐시는 행을 JSON 으로 디스크에 둔다 — 합계가 list 로 돌아와도 같은 풀이를 그린다(배포 뒤 /sessions 500)
    cached = json.loads(json.dumps(r, default=str))
    assert isinstance(cached["cost_total"], list)
    assert sl.render_list([cached], more_hidden=0) == html
    assert sl.as_cost_total(cached["cost_total"]) == t and sl.as_cost_total(None) is None


def test_unknown_price_is_never_shown_as_zero(conn, monkeypatch):
    """단가를 못 찾은 회차(이슈 #20700) — 아는 몫이 없으면 「단가 모름」, 일부만 모르면 「이상」. 토큰 보기에는 붙지 않는다."""
    old1 = "bbbbbbbb-1111-4222-8333-444444444444"
    zero = {"estimated_cost_usd": 0, "sub_cost_usd": 0, "output_tokens": 900, "cost_unpriced_models": ["claude-zzz-9"]}
    part = {**zero, "estimated_cost_usd": 2.5}
    iid = tracker.create(conn, "새 모델", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _live(monkeypatch)

    def cost(*rows):
        fake_sessions(monkeypatch, rows=list(rows))
        (r,), _ = sl.list_rows(conn, now=NOW)
        return r["cost"], r["cost_round"]
    assert cost({"session_id": SID, **zero}) == ("단가 모름", "단가 모름")
    assert cost({"session_id": SID, **part}) == ("$2.5 이상", "$2.5 이상")
    _sess(conn, iid, old1[:8], "2026-10-12T09:00:00", sid=old1)
    assert cost({"session_id": SID, **zero}, {"session_id": old1, **zero}) == ("단가 모름", "단가 모름")
    assert cost({"session_id": SID, **zero}, {"session_id": old1, **part}) == ("합 $2.5 이상", "단가 모름")
    tracker.setting_set(conn, "sessions.cost_view", "tokens")
    assert cost({"session_id": SID, **zero}, {"session_id": old1, **part}) == ("합 2K", "900")


def test_issue_row_run_is_sum_of_rounds_without_gaps(conn, monkeypatch):
    """이슈 줄 시간도 비용처럼 전 회차 합이다(이슈 #20485 5-1) — 회차마다 시작부터 마지막 활동까지만 더하고 회차 사이의 빈 시간은
    넣지 않는다. 모르는 회차(집계 전, 산 세션도 아님)는 합에서 빼고 풀이에 센다. 회차가 하나면 옛 값 그대로다."""
    old1, old2 = "bbbbbbbb-1111-4222-8333-444444444444", "cccccccc-1111-4222-8333-444444444444"
    gone = "dddddddd-1111-4222-8333-444444444444"
    fake_sessions(monkeypatch, rows=[
        {"session_id": old1, "estimated_cost_usd": 5.0, "last_activity_at": "2026-10-12T01:00:00Z"},     # 09:00~10:00 = 60분
        {"session_id": old2, "estimated_cost_usd": 3.0, "last_activity_at": "2026-10-12T03:00:00Z"},     # 10:30~12:00 = 90분
        {"session_id": SID, "estimated_cost_usd": 1.0, "last_activity_at": "2026-10-12T05:59:00Z"}])
    iid = tracker.create(conn, "여러 회차 시간", size="M")
    _sess(conn, iid, old1[:8], "2026-10-12T09:00:00", sid=old1)
    _sess(conn, iid, old2[:8], "2026-10-12T10:30:00", sid=old2)
    _sess(conn, iid, gone[:8], "2026-10-12T12:30:00", sid=gone)                   # 활동을 모른다
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)                          # 산 세션 — 지금(15:00)까지 60분
    _live(monkeypatch)
    _transcript([tool_use("Bash", "toolu_B", ts="2026-10-12T05:59:00.000Z")])       # 일하는 중 — 쉬는 회차는 마지막 활동까지만 센다
    (r,), _ = sl.list_rows(conn, now=NOW)
    assert r["run"] == "합 3시간 30분째" and r["rounds"] == 4
    assert "시간을 모르는 회차 1개는 빠졌다" in sl.cost_tip(r["cost_total"], r["cost_round"])
    assert r["cost_tip"] == sl.cost_tip(r["cost_total"], r["cost_round"])
    # 목록 캐시를 거친 값(list)도 같은 글이다
    cached = json.loads(json.dumps(r, default=str))
    assert sl.render_list([cached], more_hidden=0) == sl.render_list([r], more_hidden=0)
    assert '<span class="sl-run">합 3시간 30분째</span>' in sl.render_list([r], more_hidden=0)


@pytest.mark.parametrize("busy,live,here_end,want", [
    (True, True, None, 60 + 60 * 30),          # 일하는 중 — 어제 09:00 부터 지금 15:00 까지
    (False, True, "2026-10-11T10:10:00", 60 + 70),     # 산 채로 쉰다 — 늦은 쪽(잡 타임라인)까지만, 밤새 쉰 시간은 안 든다
    (False, True, None, 60 + 60),              # 잡 타임라인을 못 읽으면 mangru
    (False, False, "2026-10-11T12:00:00", 60 + 60)])   # 끝난 회차는 mangru 가 먼저
def test_issue_run_total_leaves_out_resting_time(busy, live, here_end, want):
    """회차 합은 쉬는 산 세션의 빈 시간을 넣지 않는다(이슈 #20485 리뷰). 앞 회차는 산 채로 남아 있어도 마지막 활동까지다."""
    import datetime as dt
    from types import SimpleNamespace as R
    d = dt.datetime.fromisoformat
    mine = [R(bg="a", sid="sa", start="2026-10-10T09:00:00", end="2026-10-11T09:00:00"), R(bg="b", sid="sb", start="2026-10-11T09:00:00", end=None)]
    mangru = {"sa": {"last_activity_at": "2026-10-10T01:00:00Z"}, "sb": {"last_activity_at": "2026-10-11T01:00:00Z"}}
    got = sl.issue_run_total(mine, mine[1], mangru, d("2026-10-12T15:00:00"), busy=busy, live=live, here_end=here_end and d(here_end))
    assert got == (want, 0)


def test_issue_row_run_one_round_unchanged(conn, monkeypatch):
    fake_sessions(monkeypatch, rows=[{"session_id": SID, "estimated_cost_usd": 1.0}])
    iid = tracker.create(conn, "한 회차", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _live(monkeypatch)
    (r,), _ = sl.list_rows(conn, now=NOW)
    assert r["run"] == "1시간째" and r["rounds"] == 1 and r["cost_tip"] == ""


def test_cost_view_tokens_setting_shows_token_usage(conn, monkeypatch):
    """사람 설정으로 비용 칸을 토큰 사용량으로 바꾼다(이슈 #20209 사람 답) — 합은 본 세션과 하위 에이전트의 토큰 넷이다."""
    old1 = "bbbbbbbb-1111-4222-8333-444444444444"
    fake_sessions(monkeypatch, rows=[
        {"session_id": old1, "estimated_cost_usd": 5.0, "cache_read_tokens": 2_000_000, "output_tokens": 100_000,
         "sub_input_tokens": 100_000},
        {"session_id": SID, "estimated_cost_usd": 1.0, "cache_read_tokens": 1500}])
    iid = tracker.create(conn, "토큰으로", size="M")
    _sess(conn, iid, old1[:8], "2026-10-12T09:00:00", sid=old1)
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _live(monkeypatch)
    tracker.setting_set(conn, "sessions.cost_view", "tokens")
    (r,), _ = sl.list_rows(conn, now=NOW)
    assert (r["cost"], r["cost_round"]) == ("합 2.2M", "2K")
    tracker.setting_set(conn, "sessions.cost_view", "usd")
    (r,), _ = sl.list_rows(conn, now=NOW)
    assert (r["cost"], r["cost_round"]) == ("합 $6.0", "$1.0")
    assert sl.tok_text(950) == "950" and sl.tok_text(None) == "집계 전"


def test_single_round_cost_stays_round_value(conn, monkeypatch):
    fake_sessions(monkeypatch, rows=[{"session_id": SID, "estimated_cost_usd": 2.5, "output_tokens": 9}])
    iid = tracker.create(conn, "한 회차", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _live(monkeypatch)
    (r,), _ = sl.list_rows(conn, now=NOW)
    assert r["cost"] == "$2.5"
    assert '<span class="sl-cost">$2.5</span>' in sl.render_list([r], more_hidden=0)


def test_list_without_session_provider_has_no_cost_banner(conn, monkeypatch):
    """공개판처럼 세션 제공자가 없으면 비용은 영영 안 읽힌다 — 칸은 비우고 「비용 못 읽음」 경고도 내지 않는다(이슈 #20187)."""
    no_sessions(monkeypatch)            # 개인 플러그인을 켜고 돌려도 mangru 제공자가 남지 않게 뗀다(이슈 #20214)
    iid = tracker.create(conn, "제공자 없음", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _live(monkeypatch)
    rows, notes = sl.list_rows(conn, now=NOW)
    assert rows[0]["cost"] == ""
    assert not any("비용 못 읽음" in n for n in notes)
    assert "집계 전" not in sl._row_html(rows[0])


def test_issueless_live_session_is_a_row(conn, monkeypatch):
    _live(monkeypatch)
    d = os.path.join(claude_run.JOBS_DIR, BG)
    os.makedirs(d)
    with open(os.path.join(d, "state.json"), "w") as f:
        json.dump({"name": "손으로 띄운 세션", "tempo": "active"}, f)
    rows, _ = sl.list_rows(conn, now=NOW)
    (r,) = rows
    assert r["iid"] is None and r["title"] == "손으로 띄운 세션" and r["n"] == 0


def test_cut_round_wait_runs_until_now(conn):
    """마지막 회차가 끊겼고(잡 폴더 없음, #1117) 이슈가 열려 있으면 끊김→지금이 나를 기다림이다(Task 7 이 남긴 몫)."""
    iid = tracker.create(conn, "끊김", size="M")
    _sess(conn, iid, "dddddddd", "2026-10-12T13:00:00", sid=SID)
    _transcript([tool_use("Bash", "toolu_B", ts="2026-10-12T05:00:00.000Z")])   # 14:00 KST 에 멈춤
    rows, _ = sl.list_rows(conn, now=NOW)
    (r,) = rows
    assert (r["group"], r["kind"]) == ("wait", "relaunch")
    assert r["status"] == "끊김 1시간째 — 다음 회차 띄워야 함" and r["wait_min"] == 60
    assert r["run"] == "2시간"                      # 시작 13:00 → 지금 15:00(멈춤 구간 포함)
    w = r["steps"]["wait"]
    assert (w["run_min"], w["me_min"], w["work_min"]) == (120, 60, 60)
    assert w["segs"][-1][0] == "m"


def test_wait_group_orders_longest_wait_first(conn, monkeypatch):
    a = tracker.create(conn, "짧게 기다림", size="M")
    b = tracker.create(conn, "오래 기다림", size="M")
    _sess(conn, a, "eeeeeeee", "2026-10-12T13:00:00")
    _sess(conn, b, "ffffffff", "2026-10-12T13:30:00")
    tracker.add_decision(conn, a, title="q1", body="", options=["x"], at="2026-10-12T14:50:00")
    tracker.add_decision(conn, b, title="q2", body="", options=["x"], at="2026-10-12T14:00:00")
    rows, _ = sl.list_rows(conn, now=NOW)
    assert [r["key"] for r in rows] == ["ffffffff", "eeeeeeee"]
    assert rows[0]["wait_min"] == 60


def test_page_renders_groups_and_does_not_call_agents(conn, monkeypatch):
    iid = tracker.create(conn, "화면", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _live(monkeypatch)
    _transcript([tool_use("AskUserQuestion", "toolu_Q", {"questions": []}, ts="2026-10-12T05:40:00.000Z")])
    html = sl.render_page("tok", {}, now=NOW)
    assert "나를 기다림 <b>1</b>" in html and 'data-key="aaaaaaaa"' in html and "sl-row" in html
    assert "<title>관제소 · 세션</title>" in html
    assert "tl-seg" not in html and "view=talk" not in html          # 「대화 · 세션별」 보기 칩을 걷었다(#2417 판단 5)


def test_page_empty_and_more_link(conn):
    html = sl.render_page("tok", {}, now=NOW)
    assert "도는 세션도 최근 3일 안에 끝난 세션도 없다" in html
    iid = tracker.create(conn, "오래 끝남", size="M")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    _sess(conn, iid, "cccccccc", "2026-10-05T09:00:00")
    html = sl.render_page("tok", {}, now=NOW)
    assert 'href="/sessions?more=1">더 보기 1 ▸' in html


def test_list_fragment_is_inner_list_only(conn):
    iid = tracker.create(conn, "조각", size="M")
    _sess(conn, iid, "dddddddd", "2026-10-12T14:00:00")
    html = sl.render_list_fragment({}, now=NOW)
    assert 'data-key="dddddddd"' in html and "<html" not in html


def test_db_failure_is_one_alert(monkeypatch):
    def boom(*a, **k):
        raise __import__("sqlite3").OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect", boom)
    html = sl.render_page("tok", {}, now=NOW)
    assert "세션 목록을 만들 수 없다" in html and "database is locked" in html


def test_menu_and_hotkey():
    # 서브탭 칸이 없고 「도구 모두」에 「세션」으로만 선다(이슈 #2417 판단 3·28) — 그룹은 그대로라 하단 탭 「업무」가 켜진다
    assert "/sessions" not in [p for p, *_ in ui.SUBNAV["/issues"]]
    assert ui.DRAWER_EXTRA["/issues"][1] == ("/sessions", "세션", "smart_toy")      # 조수(#20111 판 3) 다음
    assert ("/sessions", "세션", "smart_toy") in ui.drawer_items("/issues", "업무")
    assert "/sessions" in ui.NO_FIRST_TIER
    assert ui.GROUP["/sessions"] == "/issues"
    assert hotkeys.factory()["/sessions"] == "."
    assert "/sessions" not in console.ABSORBED


def test_tracker_session_bgs_since(conn):
    iid = tracker.create(conn, "후보", size="M")
    _sess(conn, iid, "11111111", "2026-10-01T09:00:00")
    _sess(conn, iid, "22222222", "2026-10-10T09:00:00")
    _sess(conn, iid, "", "2026-10-11T09:00:00")
    assert tracker.session_bgs_since(conn, "2026-10-02T00:00:00") == ["22222222"]


def _served(monkeypatch, age, err=None):
    """목록 캐시가 (낡은) 값을 내게 한다 — 백그라운드 갱신이 계속 실패하는 날의 모양(cache.py 151~153행)."""
    import cache
    rows = [{"key": "eeeeeeee", "bg": "eeeeeeee", "sid": "", "iid": None, "title": "낡은 행", "n": 0, "gen": 0,
             "group": "work", "kind": "working", "status": "일하는 중", "cost": "—", "run": "", "bar": [],
             "start": "", "ended_at": "", "live": True, "wait_min": None, "steps": None}]
    monkeypatch.setattr(cache, "cached", lambda name, fetch, fresh=False, ttl=0, lag=0: ([rows, [], 0], age, err, True))


@pytest.mark.parametrize("age,err,want", [
    (5, None, False),             # TTL 안 — 표시 없음
    (20, None, False),            # 만료 직후 SWR — 갱신이 곧 끼워진다
    (300, None, True),            # 갱신이 계속 실패 — 나이가 신호다
    (20, "database is locked", True),
])
def test_stale_list_shows_age_on_page_and_fragment(monkeypatch, age, err, want):
    _served(monkeypatch, age, err)
    frag = sl.render_list_fragment({})
    page = sl.render_page("tok", {})
    assert 'data-key="eeeeeeee"' in frag and 'data-key="eeeeeeee"' in page
    label = f"{age // 60}분 전 값" if age >= 60 else "전 값"
    assert (label in frag) is want and (label in page) is want
    if want and err:
        assert err in frag


@pytest.mark.parametrize("by", ["session-decided", "default-auto", "session-default"])
def test_decided_without_person_does_not_wait(conn, monkeypatch, by):
    """세션이 정한 결정·기본값으로 답한 결정은 행을 「나를 기다림」에 세우지 않고, 기다림 시간에도 안 든다."""
    iid = tracker.create(conn, "사람 없이 정함", size="M")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _live(monkeypatch)
    _transcript([tool_use("Bash", "toolu_B", ts="2026-10-12T05:59:00.000Z")])
    did = tracker.add_decision(conn, iid, title="정함", body="", options=["a"], at="2026-10-12T14:10:00")
    tracker.answer_decision(conn, did, answer="a", answer_opt=1, by=by, at="2026-10-12T14:40:00")
    rows, _ = sl.list_rows(conn, now=NOW)
    (r,) = rows
    assert r["group"] == "work" and r["steps"]["wait"]["me_min"] == 0


# ── 이슈 #1031 — 시안 v6 맞추기 ──────────────────────────────────────────────
def _r(key, group, kind, *, wait_min=None, iid=7, n=1, status="상태", bar=(), cost="$1.0", g=None):
    r = {"key": key, "bg": key, "sid": "", "iid": iid, "title": f"제목 {key}", "n": n, "gen": 1,
         "group": group, "kind": kind, "status": status, "cost": cost, "run": "", "bar": list(bar),
         "start": "2026-10-12T09:00:00", "ended_at": "", "live": group == "work", "wait_min": wait_min,
         "steps": None}
    if g:
        r["g"] = g
    return r


def test_wait_status_is_accent_and_round_prefix_is_not():
    html = sl.render_list([_r("aaaaaaaa", "wait", "card", wait_min=20, status="질문 카드 · 답 기다림 20분"),
                           _r("bbbbbbbb", "work", "working", status="일하는 중")], more_hidden=0)
    assert '1회차 · <span class="sl-hot">질문 카드 · 답 기다림 20분</span>' in html
    assert html.count("sl-hot") == 1                    # 일하는 행은 강조색 없음


def test_left_dot_column_per_group():
    html = sl.render_list([_r("aaaaaaaa", "wait", "card", wait_min=1),
                           _r("bbbbbbbb", "work", "working"),
                           _r("cccccccc", "ended", "done", g="done"),
                           _r("dddddddd", "ended", "done", g="pass"),
                           _r("eeeeeeee", "unknown", "registry")], more_hidden=0)
    for g in ("wait", "done", "pass", "unk"):
        assert f'<span class="sl-g {g}" aria-hidden="true"></span>' in html, g
    # 맥박 점은 상태 줄에서 왼쪽 점 칸으로 옮겼다
    assert '<span class="sl-g work" aria-hidden="true"><span class="sl-pulse"></span></span>' in html
    assert '<span class="sl-s"><span class="sl-pulse"' not in html


def test_ended_dot_is_pass_for_earlier_round(conn):
    iid = tracker.create(conn, "넘김", size="M")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    _sess(conn, iid, "11111111", "2026-10-12T09:00:00")
    _sess(conn, iid, "22222222", "2026-10-12T11:00:00")
    rows, _ = sl.list_rows(conn, now=NOW)
    # 끝난 세션은 이슈마다 최신 회차 한 행(이슈 #1040) — 넘긴 회차는 펼친 안 「회차 1 → 회차 2」 줄이 잇는다
    assert {r["key"]: r["g"] for r in rows} == {"22222222": "done"}


def test_ended_keeps_latest_round_per_issue(conn):
    a = tracker.create(conn, "회차 셋", size="M")
    b = tracker.create(conn, "회차 하나", size="M")
    conn.execute("UPDATE issue SET state='done' WHERE id IN (?,?)", (a, b))
    conn.commit()
    _sess(conn, a, "11111111", "2026-10-12T08:00:00")
    _sess(conn, b, "44444444", "2026-10-12T08:30:00")
    _sess(conn, a, "22222222", "2026-10-12T09:00:00")
    _sess(conn, a, "33333333", "2026-10-12T10:00:00")
    rows, _ = sl.list_rows(conn, now=NOW)
    assert sorted(r["key"] for r in rows) == ["33333333", "44444444"]
    assert next(r for r in rows if r["key"] == "33333333")["n"] == 3
    html = sl.render_list(rows, more_hidden=0)
    assert "끝난 세션 <b>2</b>" in html


def test_ended_round_hidden_when_issue_stands_in_other_group(conn, monkeypatch):
    iid = tracker.create(conn, "도는 이슈", size="M")
    _sess(conn, iid, "11111111", "2026-10-12T09:00:00")
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID)
    _live(monkeypatch)
    rows, _ = sl.list_rows(conn, now=NOW)
    assert [r["key"] for r in rows] == [BG] and rows[0]["group"] != "ended"


def test_css_row_grid_has_dot_column_and_keeps_66px():
    css = ui.CSS
    block = css[css.index("세션 목록(이슈 #1024)"):]
    row = next(ln for ln in block.splitlines() if ln.startswith(".sl-row{"))
    assert "grid-template-columns:14px minmax(0,1fr) auto" in row and "height:66px" in row
    assert ".sl-bar{grid-column:2 / span 2" in block
    assert ".sl-hot{color:var(--warn);font-weight:600}" in block
    # 끝난 행 제목은 흐린 색에 굵기 500(시안 v6 `.ge .row > .t`, 이슈 #1040)
    assert ".sl-ended .sl-t{font-weight:500}" in block
    # 새 hex 없이 셸 토큰을 섞어 밝은·어두운 화면을 함께 따른다
    seg = next(ln for ln in block.splitlines() if ln.startswith("#sl{"))
    assert "--sl-seg-done:color-mix(" in seg and "--sl-seg-dim:color-mix(" in seg and "#" not in seg[3:]


def test_wait_group_order_answers_first_then_recent_cut_round():
    rows = [_r("r3000000", "wait", "relaunch", wait_min=3000), _r("dec00030", "wait", "decision", wait_min=30),
            _r("r0000005", "wait", "relaunch", wait_min=5), _r("card0090", "wait", "card", wait_min=90),
            _r("r2000000", "wait", "relaunch", wait_min=2000), _r("blk00010", "wait", "blocked", wait_min=10)]
    got = [r["key"] for r in sorted(rows, key=sl._sort_key)]
    assert got == ["card0090", "dec00030", "blk00010", "r0000005", "r2000000", "r3000000"]


def test_old_cut_rows_fold_at_bottom_of_wait_group():
    rows = sorted([_r("dec00030", "wait", "decision", wait_min=30), _r("r0000005", "wait", "relaunch", wait_min=5),
                   _r("r1440000", "wait", "relaunch", wait_min=1440),          # 24시간 「넘게」만 접는다
                   _r("r2000000", "wait", "relaunch", wait_min=2000),
                   _r("r3000000", "wait", "relaunch", wait_min=3000)], key=sl._sort_key)
    html = sl.render_list(rows, more_hidden=0)
    assert "나를 기다림 <b>5</b>" in html                       # 머리 수는 접힌 것까지 전체
    i = html.index('<details class="sl-old"><summary>오래 끊긴 회차 2 ▸</summary>')
    fold = html[i:html.index("</details>", i)]
    assert 'data-key="r2000000"' in fold and 'data-key="r3000000"' in fold
    for k in ("dec00030", "r0000005", "r1440000"):
        assert html.index(f'data-key="{k}"') < i
    opened = sl.render_list(rows, more_hidden=0, open_key="r3000000", open_html="<p>펼침</p>")
    assert '<details class="sl-old" open><summary>' in opened
    assert '<details class="sl-old"' not in sl.render_list(rows[:3], more_hidden=0)


def test_wait_bar_marks_current_cell_without_touching_input():
    bar = [["설계", ["d"]], ["리뷰", ["d", "d"]], ["리포트", ["u"]], ["머지", ["u"]]]
    got = sl.wait_bar(bar)
    assert got == [["설계", ["d"]], ["리뷰", ["d", "w"]], ["리포트", ["u"]], ["머지", ["u"]]]
    assert bar[1][1] == ["d", "d"]                            # 캐시된 단계일 수 있다 — 원본은 그대로
    assert sl.wait_bar([["구현", ["d", "c", "t"]]]) == [["구현", ["d", "w", "t"]]]   # 지금 칸이 있으면 그 칸
    # 마지막 근거 단계가 덜 끝났으면 첫 빈 칸 — 맨 끝에 세우면 완료 칸과 강조 사이에 빈 칸이 낀다(리뷰 Minor)
    assert sl.wait_bar([["구현", ["d", "t", "t", "t"]], ["리뷰", ["u"]]]) == [["구현", ["d", "w", "t", "t"]], ["리뷰", ["u"]]]
    # 태스크 이름이 뒤 단계로 간 막대 — 단계를 건너서 첫 빈 칸(재리뷰 Minor)
    assert sl.wait_bar([["구현", ["d", "t", "t"]], ["리포트", ["t"]]]) == [["구현", ["d", "w", "t"]], ["리포트", ["t"]]]
    already = [["설계", ["d"]], ["계획", ["w"]]]
    assert sl.wait_bar(already) is already                    # 열린 결정·카드 칸이 이미 있다
    dotted = [[p, ["u"]] for p in ("설계", "계획", "구현", "리뷰", "리포트", "머지")]
    assert sl.wait_bar(dotted) == dotted                      # 근거 단계가 없으면 아무것도 안 바꾼다


def test_relaunch_row_bar_gets_accent_cell_from_cached_steps(conn, monkeypatch):
    import sessionsteps
    steps = {"phases": [], "bar": [["설계", ["d"]], ["계획", ["d"]], ["구현", ["u"]]], "wait": {"run_min": 60},
             "remaining": None, "soon": False, "last_phase": "계획", "open_decision_phase": "",
             "open_card_min": None, "ended_at": "2026-10-12T14:00:00"}
    monkeypatch.setattr(sessionsteps, "steps_for", lambda *a, **k: steps)
    iid = tracker.create(conn, "멈춤 막대", size="M")
    _sess(conn, iid, "dddddddd", "2026-10-12T13:00:00", sid=SID)
    (r,), _ = sl.list_rows(conn, now=NOW)
    assert (r["group"], r["kind"]) == ("wait", "relaunch")
    assert r["bar"] == [["설계", ["d"]], ["계획", ["w"]], ["구현", ["u"]]]
    assert steps["bar"][1][1] == ["d"]


def test_missing_cost_reads_pending_with_reason():
    assert sl.money(None) == "집계 전" and sl.money(0) == "$0.0"
    assert sl.money(None, True) == "집계 전" and sl.money(.04, True) == "단가 모름" and sl.money(.05, True) == "$0.1 이상"
    html = sl.render_list([_r("aaaaaaaa", "work", "working", cost=sl.money(None))], more_hidden=0)
    assert '<span class="sl-cost" title="비용 집계가 아직 이 세션을 읽지 않았다">집계 전</span>' in html
    assert "—" not in html
    paid = sl.render_list([_r("bbbbbbbb", "work", "working", cost="$2.5")], more_hidden=0)
    assert '<span class="sl-cost">$2.5</span>' in paid


def test_batch_session_is_not_a_round_but_live_one_is_an_issueless_row(conn, monkeypatch):
    iid = tracker.create(conn, "배치가 커밋한 이슈", size="M")
    conn.execute("UPDATE issue SET created='2026-09-01T09:00:00' WHERE id=?", (iid,))   # 발사보다 먼저 있던 이슈
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID, origin="commit")
    conn.execute("INSERT INTO batch_job(key, name, created, updated) VALUES ('edge-push', 'edge-push', '', '')")
    conn.execute("INSERT INTO batch_run(job_id, at, detail) VALUES (last_insert_rowid(), '2026-10-12T14:00:00', ?)",
                 (f"세션 {BG} 발사",))
    conn.commit()
    assert sl.list_rows(conn, now=NOW)[0] == []               # 살아 있지 않으면 행이 없다
    _live(monkeypatch)
    d = os.path.join(claude_run.JOBS_DIR, BG)
    os.makedirs(d)
    with open(os.path.join(d, "state.json"), "w") as f:
        json.dump({"name": "edge-push 배치", "tempo": "active"}, f)
    (r,), _ = sl.list_rows(conn, now=NOW)
    assert r["iid"] is None and r["title"] == "edge-push 배치" and r["n"] == 0
    rnd, issue = sl.round_of_bg(conn, BG, SID)
    assert rnd.iid is None and issue is None


def test_ended_session_never_becomes_an_issueless_row(conn, monkeypatch):
    """끝난 세션은 이슈 없는 행이 되지 않는다 — 이슈 없는 후보는 등록부의 산 세션뿐이다(이슈 #20179 판 5 작업 7, 규칙 변경 아님).
    14일 안에 `issue_session` 에 적힌 bg 가 주 이슈에 회차를 못 가졌어도(배치 잡이 커밋한 이슈 — 발사보다 먼저 있던 이슈) 등록부에서
    사라졌으면 행이 없다. 살아 있는 같은 세션은 이슈 없는 행이다."""
    iid = tracker.create(conn, "배치가 커밋한 이슈", size="M")
    conn.execute("UPDATE issue SET created='2026-09-01T09:00:00' WHERE id=?", (iid,))
    _sess(conn, iid, BG, "2026-10-12T14:00:00", sid=SID, origin="commit")
    conn.execute("INSERT INTO batch_job(key, name, created, updated) VALUES ('edge-push', 'edge-push', '', '')")
    conn.execute("INSERT INTO batch_run(job_id, at, detail) VALUES (last_insert_rowid(), '2026-10-12T14:00:00', ?)",
                 (f"세션 {BG} 발사",))
    conn.commit()
    assert sl.round_of_bg(conn, BG, SID)[0].iid is None            # 주 이슈에 회차가 없는 bg 다 — 후보로 올라올 수 있는 쪽
    assert sl.list_rows(conn, now=NOW)[0] == []                    # 등록부에 없다 = 끝났다 → 행 없음
    _live(monkeypatch)
    (r,), _ = sl.list_rows(conn, now=NOW)
    assert r["iid"] is None and r["n"] == 0                        # 산 세션이면 이슈 없는 행


def test_issueless_row_carries_the_registry_cwd(conn, monkeypatch, tmp_path):
    """이슈 없는 행은 등록부의 작업 폴더를 `cwd` 로 싣는다(이슈 #20179 판 4 — 범위가 그 폴더의 저장소다). 못 읽으면 빈 글이다.
    권한 요청이 풀린 뒤의 행(`after`)도 같다. 이슈 행에는 안 싣는다."""
    write_session(os.environ["WATCHDOG_CLAUDE_SESSIONS"], SID, pid=4242, status="busy", proc_start="100", cwd=str(tmp_path / "x"))
    write_session(os.environ["WATCHDOG_CLAUDE_SESSIONS"], "bbbbbbbb-1111-4222-8333-444444444444", pid=4243, status="busy",
                  proc_start="101")
    monkeypatch.setattr(sessguard, "proc_start", {4242: "100", 4243: "101"}.get)
    rows, _n, _h = sl.list_rows_with_hidden(conn, now=NOW)
    assert {r["bg"]: r["cwd"] for r in rows} == {BG: str(tmp_path / "x"), "bbbbbbbb": ""}
    assert all(r["iid"] is None and r["cwd"] == r["after"]["cwd"] for r in rows if r["after"])


def test_work_row_without_current_cell_gets_moving_tail():
    """일하는 중 행은 지금 칸이 없어도 막대가 움직인다(이슈 #1040) — 막대 끝에 빗금 꼬리 하나. 지금 칸이 있거나
    다른 묶음이면 꼬리가 없다. 막대가 빈 이슈 없는 행도 꼬리 하나로 움직인다."""
    tail = '<b class="sl-pg sl-tail"><i class="c"></i></b>'
    done = _r("aaaaaaaa", "work", "working", bar=[["구현", ["d"]], ["머지", ["d"]]])
    cur = _r("bbbbbbbb", "work", "working", bar=[["구현", ["d", "c"]]])
    free = _r("cccccccc", "work", "working", bar=[])
    ended = _r("dddddddd", "ended", "done", g="done", bar=[["머지", ["d"]]])
    row = lambda r: sl._row_html(r)
    assert row(done).count(tail) == 1 and row(done).index(tail) > row(done).index('<i class="d">')
    assert tail not in row(cur)
    assert '<span class="sl-bar">' + tail + "</span>" in row(free)
    assert tail not in row(ended)


def test_css_desktop_row_is_two_lines_and_work_motion():
    """데스크톱(700px~)은 막대를 상태 줄 오른쪽으로 올려 두 줄 54px(이슈 #1040) — 폰은 세 줄 66px 그대로.
    반짝임은 글자 폭에 맞춰(justify-self:start) 넓은 화면에서도 글자 위를 지난다. 움직임 줄이기면 멈춘다."""
    block = ui.CSS[ui.CSS.index("세션 목록(이슈 #1024)"):]
    desk = next(ln for ln in block.splitlines() if ln.startswith("@media (min-width:700px){.sl-row{"))
    assert "height:54px" in desk and ".sl-bar{grid-column:3;grid-row:2" in desk
    assert ".sl-tail{flex:0 0 40px}" in block
    shine = next(ln for ln in block.splitlines() if ln.startswith('.sl-item[data-grp="work"] .sl-s{'))
    assert "justify-self:start" in shine and "background-clip:text" in shine and "animation:sl-shine" in shine
    rm = next(ln for ln in block.splitlines() if ln.startswith("@media (prefers-reduced-motion: reduce){"))
    assert ".sl-pulse" in rm and '.sl-item[data-grp="work"] .sl-s' in rm and "sl-spin" not in block
    # 빗금 규칙(0,4,1)과 같은 우선순위로 멈춘다 — `.sl-bar i.c`(0,2,1)만으로는 져서 움직임 줄이기에서도 돌았다(재리뷰)
    assert '.sl-item[data-grp="work"] .sl-bar i.c{animation:none}' in rm


def test_quiet_row_is_marked_still_and_working_row_is_untouched():
    """조용함 행은 움직이지 않는다(이슈 #20026 결정 20026.3) — 15분 넘게 새 신호가 없는 행이 일하는 행과 똑같이 반짝여 살아 보였다.
    일하는 행의 글과 움직임 규칙은 #1040 사용자 확인분 그대로다 — 표식은 조용함 행에만 붙고, 멈추는 규칙은 따로 선다."""
    def item(kind, group="work"):
        return sl._row_html(_r("aaaaaaaa", group, kind, bar=[["구현", ["d", "c"]]]))
    assert '<div class="sl-item" data-key="aaaaaaaa" data-grp="work" data-quiet data-ids="7"' in item("quiet")
    for kind in ("working", "sub", "job"):
        assert "data-quiet" not in item(kind), kind
        assert item("quiet").replace(" data-quiet", "") == item(kind)          # 표식 말고는 같은 글이다
    assert "data-quiet" not in item("quiet", "ended")
    css = ui.CSS.splitlines()
    still = next(ln for ln in css if ln.startswith(".sl-item[data-quiet] .sl-pulse"))
    # 셋 다 멈춘다 — 빗금과 반짝임은 일하는 행의 규칙(`.sl-item[data-grp="work"] …`)보다 속성 하나만큼 세야 이긴다
    assert '.sl-item[data-grp="work"][data-quiet] .sl-bar i.c{animation:none}' in still
    assert '.sl-item[data-grp="work"][data-quiet] .sl-s{animation:none;background:none;color:var(--muted)}' in still


def test_summary_chips_jump_to_groups():
    """맨 위 묶음 요약 칩(이슈 #1040) — 그린 묶음마다 하나, 수는 묶음 머리와 같고 누르면 그 묶음으로 간다."""
    html = sl.render_list([_r("aaaaaaaa", "wait", "card", wait_min=1), _r("bbbbbbbb", "work", "working"),
                           _r("cccccccc", "ended", "done", g="done", iid=8),
                           _r("dddddddd", "ended", "done", g="done", iid=9)], more_hidden=0)
    # <nav> 는 셸 폰 CSS 가 하단 고정 탭 바로 만든다 — 칩이 화면 맨 아래 탭 바에 겹쳤다
    assert html.startswith('<div class="sl-chips" role="navigation" aria-label="묶음">') and "<nav" not in html
    assert '<a class="wait" href="#sl-g-wait">나를 기다림 <b>1</b></a>' in html
    assert '<a class="work" href="#sl-g-work">일하는 중 <b>1</b></a>' in html
    assert '<a class="ended" href="#sl-g-ended">끝난 세션 <b>2</b></a>' in html
    assert 'href="#sl-g-unknown"' not in html                 # 빈 묶음은 칩도 없다
    for g in ("wait", "work", "ended"):
        assert f'<section id="sl-g-{g}" class="sl-grp sl-{g}">' in html
    assert sl.render_list([], more_hidden=0).count("sl-chips") == 0


def test_css_wait_and_work_tint_cards_without_band():
    """B2 톤(이슈 #1040) — 바깥 띠 없이 행 카드에 옅은 묶음 색. 기다림 6%, 일하는 중 5%."""
    block = ui.CSS[ui.CSS.index("세션 목록(이슈 #1024)"):]
    assert ".sl-wait .sl-list{background:color-mix(in srgb,var(--warn) 6%,var(--surface))" in block
    assert ".sl-work .sl-list{background:color-mix(in srgb,var(--ok) 5%,var(--surface))" in block
    assert not any(ln.startswith(".sl-wait{") for ln in block.splitlines())
    assert "box-shadow:inset 3px 0 0" not in block


def test_more_count_matches_rows_more_adds_after_grouping(conn):
    """「더 보기 N」 = `more=1` 화면에서 늘어나는 행 수(이슈 #1040 리뷰) — 묶기 전 회차를 세면 같은 이슈의
    기간 밖 회차가 N 에 들어가 눌러도 행이 안 는다."""
    a = tracker.create(conn, "기간 안팎", size="M")
    b = tracker.create(conn, "기간 밖만", size="M")
    conn.execute("UPDATE issue SET state='done' WHERE id IN (?,?)", (a, b))
    conn.commit()
    _sess(conn, a, "11111111", "2026-10-05T09:00:00")      # 기간 밖 — a 의 최신 회차가 기간 안이라 묶인다
    _sess(conn, a, "22222222", "2026-10-12T09:00:00")
    _sess(conn, b, "33333333", "2026-10-04T09:00:00")      # 기간 밖 — b 는 「더 보기」로 하나 는다
    _sess(conn, b, "44444444", "2026-10-05T10:00:00")
    rows, _n, hidden = sl.list_rows_with_hidden(conn, now=NOW)
    more, _ = sl.list_rows(conn, now=NOW, more=True)
    assert [r["key"] for r in rows] == ["22222222"]
    assert hidden == 1 == len(more) - len(rows)


def test_latest_ended_picks_highest_round_not_last_input():
    rows = [_r("cccccccc", "ended", "done", n=3), _r("aaaaaaaa", "ended", "done", n=1),
            _r("bbbbbbbb", "ended", "done", n=2), _r("dddddddd", "ended", "done", iid=None, n=0),
            _r("eeeeeeee", "ended", "done", iid=None, n=0)]
    assert [r["key"] for r in sl.latest_ended_per_issue(rows)] == ["cccccccc", "dddddddd", "eeeeeeee"]


def test_found_work_row_tail_still_moves():
    """「찾은 회차」(.sl-found)로 연 일하는 중 행도 꼬리·반짝임이 움직인다 — 묶음 칸이 아니라 행의 data-grp 로 건다."""
    block = ui.CSS[ui.CSS.index("세션 목록(이슈 #1024)"):]
    assert '.sl-item[data-grp="work"] .sl-bar i.c{' in block and ".sl-work .sl-bar i.c" not in block
    assert '.sl-item[data-grp="work"] .sl-s{' in block and ".sl-work .sl-s{" not in block


def test_more_count_with_hidden_unknown_round_of_shown_issue(conn, monkeypatch):
    """숨긴 상태 모름 회차가 끝난 행이 선 이슈의 것이면 「더 보기」가 늘리는 행은 0 이다(이슈 #1040 재리뷰) —
    `more=1` 에서 그 회차가 서면 같은 이슈의 끝난 행이 빠져 행이 바뀌기만 한다."""
    from transcript_data import turn_end
    x = tracker.create(conn, "X", size="M")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (x,))
    conn.commit()
    _sess(conn, x, BG, "2026-10-07T09:00:00", sid=SID)              # 살았는데 대화 기록 없음 → 상태 모름, 기간 밖
    sid2 = "bbbbbbbb-1111-4222-8333-444444444444"
    _sess(conn, x, sid2[:8], "2026-10-08T09:00:00", sid=sid2)        # 끝남, 기간 안
    _transcript([turn_end(ts="2026-10-11T03:00:00.000Z")], sid=sid2)
    _live(monkeypatch)
    rows, _n, hidden = sl.list_rows_with_hidden(conn, now=NOW)
    more, _ = sl.list_rows(conn, now=NOW, more=True)
    assert len(rows) + hidden == len(more)
