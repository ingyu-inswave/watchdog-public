"""이슈 상세 머리 줄 한 번 누름의 서버 알맹이(이슈 #1487 덩이 1).

재는 것:
1. `issues.manual_launch_opts` — 칸마다 사슬(판에 정한 값 → 발사분 → 설정)과 출처 글 넷, 다음 회차 번호.
2. `issues.preflight_kinds` — 발사 전 확인이 무엇을 세우나(화면 없이), 검사 실패는 통과.
3. `handle_session_launch` 의 `quick=1` 갈래 — 「한 번 누름 계약」 서버 갈래 1~7 과 `look=` 값, `[띄우기 실패]` 로그.
4. `sessionlist.handle_launch`(`POST /sessions/launch`) — 다음 회차 판정 뒤 같은 길(builder check 정리 1).
5. spec 구현자 몫 「/sessions/launch」 시험 넷(`hold:no-launch` 와 끝난 회차가 있는 진행 이슈).
6. `sessguard.registry_rows` 의 `status_at`, 세션 화면 대기 말의 「사람이 띄울 판」.

산 세션은 레지스트리 파일과 `sessguard.proc_start` 표(`alive`)로 세운다 — 진짜 `/proc` 를 안 건드린다. 발사는
`dispatch.run_claude` 대역으로 받는다(루트 conftest 가 진짜 발사를 이미 끊는다)."""
import datetime as dt
import json
import os
import sqlite3

import pytest

import config
import defaults
import dispatch
import errand
import flow
import issues
import next_action as na
import next_view as nv
import notify
import now_model
import preflight
import sessguard
import sessionlist as sl
import tracker
from helpers import write_session
from sessionchat_data import ended_round as _ended_round

SID_A = "aaaaaaaa-1111-4222-8333-944455556666"
SID_B = "bbbbbbbb-1111-4222-8333-944455556666"
NEW_BG = "def45678"
PF_FAIL = ([{"label": "x", "ok": False, "detail": "no route"}], "x: no route")
NOW = dt.datetime(2026, 10, 12, 15, 0, 0)


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def _qform(**kw):
    return _form(token="T", quick="1", **kw)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def alive(monkeypatch):
    """산 pid 표 — `sessguard.proc_start` 가 이 표를 읽는다. 프리플라이트는 늘 통과로 둔다."""
    table = {}
    monkeypatch.setattr(sessguard, "proc_start", table.get)
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    return table


@pytest.fixture
def launches(monkeypatch):
    """`dispatch.run_claude` 대역 — 부른 인자를 모으고 `backgrounded · def45678` 을 낸다."""
    calls = []

    def run(prompt, seq, **kw):
        calls.append(dict(kw, prompt=prompt, seq=seq))
        return "nm", 0, f"backgrounded · {NEW_BG}"
    monkeypatch.setattr(dispatch, "run_claude", run)
    return calls


def _no_launch(monkeypatch, why="띄우지 않아야 한다"):
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **kw: pytest.fail(why))


def _add_live(conn, alive, iid, sid, pid, status="idle", origin="launch"):
    if origin == "launch":
        tracker.add_session(conn, iid, "lbl", sid, sid[:8])
    else:
        tracker.attach_session(conn, iid, sid[:8], {"sid": sid}, origin=origin)
    write_session(sessguard.root(), sid, pid=pid, status=status)
    alive[pid] = "100"


def _logs(conn, iid, head):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith(head)]


def _set(conn, **kv):
    for k, v in kv.items():
        tracker.setting_set(conn, k, v)


def _tags(conn, iid):
    return [t for t in (tracker.get(conn, iid)["tags"] or "").split(",") if t]


def _events(conn, iid):
    return [r[0] for r in conn.execute("SELECT kind FROM session_event WHERE issue_id=? ORDER BY id", (iid,))]


# ── 1. manual_launch_opts ────────────────────────────────────────────────

def test_opts_without_any_launch_are_the_settings(conn):
    _set(conn, **{"launch.model": "sonnet", "launch.effort": "high", "launch.ctx_max": "30",
                  "launch.skip_perms": "1", "launch.notify": "1", "launch.mode": "probe"})
    iid = tracker.create(conn, "처음", size="M")
    o = issues.manual_launch_opts(conn, iid)
    assert (o["model"], o["effort"], o["ctx_max"], o["skip_perms"], o["notify"]) == ("sonnet", "high", 30, 1, 1)
    assert (o["perm_mode"], o["mode"]) == ("", "probe")
    assert o["src_text"] == "설정 기본값" and o["round"] == 1


def test_opts_take_this_issues_last_launch_and_name_its_round(conn):
    _set(conn, **{"launch.ctx_max": "30", "launch.skip_perms": "0", "launch.notify": "1"})
    iid = tracker.create(conn, "두 회차", size="M")
    tracker.add_session(conn, iid, "s1", "", "a0000001", ctx_max=50, model="fable", effort="max",
                        skip_perms=1, notify=0)
    conn.execute("UPDATE issue_session SET created='2026-10-31T09:28:00' WHERE bg_id='a0000001'")
    # 붙인 행은 옵션 칸이 비어 발사분이 아니다 — 건너뛰지만 회차로는 센다
    tracker.attach_session(conn, iid, "a0000002", {"sid": ""}, origin="attach")
    conn.execute("UPDATE issue_session SET created='2026-11-01T10:00:00' WHERE bg_id='a0000002'")
    conn.commit()
    o = issues.manual_launch_opts(conn, iid)
    assert (o["model"], o["effort"], o["ctx_max"], o["skip_perms"], o["notify"]) == ("fable", "max", 50, 1, 0)
    assert o["src_text"] == "이 이슈 발사분(1회차, 10-31 09:28)"
    assert o["round"] == 3


def test_opts_fall_back_to_the_nearest_ancestors_launch(conn):
    a = tracker.create(conn, "조상", size="M")
    b = tracker.create(conn, "자식", size="M", parent_id=a)
    tracker.add_session(conn, a, "s1", "", "a0000001", ctx_max=25, model="sonnet", effort="low", skip_perms=1)
    o = issues.manual_launch_opts(conn, b)
    assert (o["model"], o["effort"], o["ctx_max"], o["skip_perms"]) == ("sonnet", "low", 25, 1)
    assert o["src_text"] == f"조상 #{a} 발사분" and o["round"] == 1


def test_opts_never_borrow_an_inherited_row(conn):
    """이어받은 행(origin inherit)은 옵션 칸이 스키마 기본값이라 그 값으로 띄우면 빈 옵션 발사다(결정 3)."""
    _set(conn, **{"launch.model": "opus", "launch.effort": "high", "launch.ctx_max": "30"})
    iid = tracker.create(conn, "이어받음", size="M")
    tracker.attach_session(conn, iid, "a0000001", {"sid": ""}, origin="inherit")
    o = issues.manual_launch_opts(conn, iid)
    assert (o["model"], o["effort"], o["ctx_max"]) == ("opus", "high", 30)
    assert o["src_text"] == "설정 기본값" and o["round"] == 2


def test_opts_preset_names_the_rest(conn):
    iid = tracker.create(conn, "판에 정함", size="M")
    tracker.set_launch_preset(conn, iid, model="fable", effort="max")
    o = issues.manual_launch_opts(conn, iid)
    assert (o["model"], o["effort"]) == ("fable", "max")
    assert o["src_text"] == "모델·effort 는 판에 정함, 나머지는 설정 기본값"
    tracker.add_session(conn, iid, "s1", "", "a0000001", ctx_max=50, model="sonnet", effort="low")
    conn.execute("UPDATE issue_session SET created='2026-10-31T09:28:00'")
    conn.commit()
    o = issues.manual_launch_opts(conn, iid)
    assert (o["model"], o["effort"], o["ctx_max"]) == ("fable", "max", 50)
    assert o["src_text"] == "모델·effort 는 판에 정함, 나머지는 이 이슈 발사분(1회차, 10-31 09:28)"


def test_opts_perm_mode_comes_from_settings_only(conn):
    """권한 모드는 발사분에서 안 받는다(이슈 #197) — 설정이 plan 이면 권한 확인 생략은 꺼지고 방향은 설계까지."""
    _set(conn, **{"launch.perm_mode": "plan", "launch.mode": "do"})
    iid = tracker.create(conn, "설계", size="M")
    tracker.add_session(conn, iid, "s1", "", "a0000001", skip_perms=1, perm_mode="")
    o = issues.manual_launch_opts(conn, iid)
    assert (o["perm_mode"], o["skip_perms"], o["mode"]) == ("plan", 0, "design")
    _set(conn, **{"launch.perm_mode": "-"})
    tracker.add_session(conn, iid, "s2", "", "a0000002", perm_mode="plan", skip_perms=1)
    o = issues.manual_launch_opts(conn, iid)
    assert (o["perm_mode"], o["skip_perms"], o["mode"]) == ("", 1, "do")


# ── 2. preflight_kinds ───────────────────────────────────────────────────

def test_preflight_kinds_reports_each_kind_and_no_unsplit(conn, monkeypatch):
    """판수 2·자식 없는 이정표 이슈도 분할 권유(`unsplit`)는 서지 않는다 — 판 장부는 한 이슈에서 잇는다(이슈 #1779)."""
    monkeypatch.setattr(preflight, "check_body", lambda b: PF_FAIL)
    a = tracker.create(conn, "선행", size="M")
    b = tracker.create(conn, "본문", body=f"{issues.MILESTONE_BEGIN}\n판 2\n{issues.MILESTONE_END}", size="M")
    tracker.add_dep(conn, b, a)
    conn.execute("UPDATE issue SET sessions=2 WHERE id=?", (b,))
    conn.commit()
    pf = issues.preflight_kinds(tracker.get(conn, b), conn)
    assert pf["fail"] == "x: no route" and [r["label"] for r in pf["unreach"]] == ["x"]
    assert pf["blocked"] == [a] and "unsplit" not in pf and pf["missing_ms"] is False
    assert issues.preflight_shown(pf) == ["unreach", "blocked"] and issues.PF_KINDS == ("unreach", "blocked")


def test_preflight_kinds_is_fail_open(conn, monkeypatch):
    def boom(_b):
        raise OSError("probe died")
    monkeypatch.setattr(preflight, "check_body", boom)
    iid = tracker.create(conn, "본문만", body="그냥 글", size="M")
    pf = issues.preflight_kinds(tracker.get(conn, iid))
    assert (pf["fail"], pf["unreach"], pf["blocked"]) == ("", [], [])
    assert pf["missing_ms"] is True and issues.preflight_shown(pf) == []      # 판 짜기 권함은 경고가 아니다


# ── 3. quick=1 갈래 ──────────────────────────────────────────────────────

def test_quick_success_redirects_with_the_new_bg_and_records_a_human_launch(conn, alive, launches):
    iid = tracker.create(conn, "띄울 판", size="M")
    code, body, loc = issues.handle_session_launch(iid, _qform(model="sonnet", effort="high", ctx_max="30",
                                                                skip_perms="1"))
    assert (code, body, loc) == (200, "", f"/issues/{iid}?launched={NEW_BG}")
    s = tracker.sessions_for(conn, iid)[0]
    assert (s["bg_id"], s["model"], s["effort"], s["ctx_max"], s["skip_perms"]) == (NEW_BG, "sonnet", "high", 30, 1)
    assert _events(conn, iid)[-1] == "launch"                     # auto_launch 가 아니다
    assert tracker.get(conn, iid)["state"] == "doing"


def test_quick_keeps_the_back_param(conn, alive, launches):
    iid = tracker.create(conn, "목록에서", size="M")
    _c, _b, loc = issues.handle_session_launch(iid, _qform(back="/issues?view=made"))
    assert loc == f"/issues/{iid}?back=/issues%3Fview%3Dmade&launched={NEW_BG}"


def test_quick_from_the_now_panel_stays_on_the_now_page(conn, alive, launches):
    """이슈 #20018 판 3 — 옛 「지금」 진단 판의 띄우기(`back=now`)는 이슈 화면으로 간다(「지금」을 이슈로 합쳤다, #20145 판 2).
    못 띄우면 까닭을 말하는 머리 줄로 간다."""
    iid = tracker.create(conn, "지금 화면에서", size="M")
    assert issues.handle_session_launch(iid, _qform(back="now")) == (200, "", "/issues")
    _add_live(conn, alive, iid, "bbbbbbbb-0000", 4242)
    _c, _b, loc = issues.handle_session_launch(iid, _qform(back="now"))
    assert loc.startswith(f"/issues/{iid}?") and "look=live" in loc and loc.endswith("#launch") and len(launches) == 1


def test_quick_live_idle_session_refuses_without_stopping(conn, alive, monkeypatch):
    iid = tracker.create(conn, "산 세션", size="M")
    _add_live(conn, alive, iid, SID_A, 11, status="idle")
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: pytest.fail("stop_first 없이는 멈추지 않는다"))
    _no_launch(monkeypatch)
    code, _b, loc = issues.handle_session_launch(iid, _qform())
    assert code == 409 and loc == f"/issues/{iid}?look=live#launch"


def test_quick_stop_first_on_a_busy_session_is_busy(conn, alive, monkeypatch):
    iid = tracker.create(conn, "다시 일함", size="M")
    _add_live(conn, alive, iid, SID_A, 11, status="busy")
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: pytest.fail("일하는 세션은 멈추지 않는다"))
    _no_launch(monkeypatch)
    _c, _b, loc = issues.handle_session_launch(iid, _qform(stop_first="1"))
    assert loc == f"/issues/{iid}?look=busy#launch"


def test_quick_stop_first_stops_then_launches(conn, alive, launches, monkeypatch):
    iid = tracker.create(conn, "쉬는 세션", size="M")
    _add_live(conn, alive, iid, SID_A, 11, status="idle")
    stopped = []

    def stop(bg):
        stopped.append(bg)
        alive.pop(11, None)
        return True, "stopped"
    monkeypatch.setattr(dispatch, "stop_session", stop)
    _c, _b, loc = issues.handle_session_launch(iid, _qform(stop_first="1"))
    assert stopped == ["aaaaaaaa"] and len(launches) == 1 and loc == f"/issues/{iid}?launched={NEW_BG}"


def test_quick_stop_failure_is_stopfail(conn, alive, monkeypatch):
    iid = tracker.create(conn, "안 멈춤", size="M")
    _add_live(conn, alive, iid, SID_A, 11, status="idle")
    monkeypatch.setattr(sessguard, "STOP_WAIT_S", 0)
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: (True, "stopped"))   # 프로세스는 남는다
    _no_launch(monkeypatch)
    _c, _b, loc = issues.handle_session_launch(iid, _qform(stop_first="1"))
    assert loc == f"/issues/{iid}?look=stopfail#launch"
    assert _logs(conn, iid, issues.LAUNCH_FAIL_HEAD) == []


def test_quick_lease_and_registry_error(conn, alive, monkeypatch):
    iid = tracker.create(conn, "인계 중", size="M")
    tracker.lease_add(conn, iid, "relay", "aaaaaaaa", "bbbbbbbb")
    _add_live(conn, alive, iid, SID_A, 11, status="idle")
    _no_launch(monkeypatch)
    _c, _b, loc = issues.handle_session_launch(iid, _qform())
    assert loc == f"/issues/{iid}?look=lease#launch"
    other = tracker.create(conn, "등록부 못 읽음", size="M")
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))  # 폴더 아님 = 못 읽음(없음은 빈 목록, #20089)
    _c, _b, loc = issues.handle_session_launch(other, _qform())
    assert loc == f"/issues/{other}?look=regerr#launch"


def test_quick_unseen_warning_goes_back_to_the_head_line(conn, alive, monkeypatch, launches):
    monkeypatch.setattr(preflight, "check_body", lambda b: PF_FAIL)
    iid = tracker.create(conn, "닿지 않음", body="http://x/", size="M")
    code, _b, loc = issues.handle_session_launch(iid, _qform())
    assert code == 200 and loc == f"/issues/{iid}?look=pf#launch" and launches == []
    _c, _b, loc = issues.handle_session_launch(iid, _qform(pf_seen="blocked,unreach"))
    assert loc == f"/issues/{iid}?launched={NEW_BG}" and len(launches) == 1


def test_quick_ignores_the_plan_advice_and_honours_pf_force(conn, alive, monkeypatch, launches):
    """「판 짜기 권함」(본문은 있는데 이정표·합격선이 없다)은 경고가 아니다. `pf_force` 는 경고를 건너뛴다."""
    iid = tracker.create(conn, "본문만", body="그냥 글", size="M")
    _c, _b, loc = issues.handle_session_launch(iid, _qform())
    assert loc == f"/issues/{iid}?launched={NEW_BG}"
    monkeypatch.setattr(preflight, "check_body", lambda b: PF_FAIL)
    other = tracker.create(conn, "낡은 탭", body="http://x/", size="M")
    _c, _b, loc = issues.handle_session_launch(other, _qform(pf_force="1"))
    assert loc == f"/issues/{other}?launched={NEW_BG}"


def test_quick_stop_first_checks_warnings_before_stopping(conn, alive, monkeypatch):
    """builder check 3 — 그려지지 않은 경고가 있으면 멈추지 않는다(세션만 멈추고 아무것도 안 뜨는 틈)."""
    monkeypatch.setattr(preflight, "check_body", lambda b: PF_FAIL)
    iid = tracker.create(conn, "재는 중에 누름", body="http://x/", size="M")
    _add_live(conn, alive, iid, SID_A, 11, status="idle")
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: pytest.fail("경고를 그리기 전에는 멈추지 않는다"))
    _no_launch(monkeypatch)
    _c, _b, loc = issues.handle_session_launch(iid, _qform(stop_first="1"))
    assert loc == f"/issues/{iid}?look=pf#launch"


def test_quick_new_warning_after_the_stop_is_a_failure(conn, alive, monkeypatch):
    """정지 뒤 띄우기 직전의 재검사에서 막히면 실패 길이다 — 세션은 이미 멈췄다."""
    seq = iter([([], ""), PF_FAIL])
    monkeypatch.setattr(preflight, "check_body", lambda b: next(seq))
    iid = tracker.create(conn, "사이에 바뀜", body="http://x/", size="M")
    _add_live(conn, alive, iid, SID_A, 11, status="idle")

    def stop(bg):
        alive.pop(11, None)
        return True, "stopped"
    monkeypatch.setattr(dispatch, "stop_session", stop)
    _no_launch(monkeypatch)
    code, _b, loc = issues.handle_session_launch(iid, _qform(stop_first="1"))
    assert code == 409 and loc == f"/issues/{iid}#launch"
    assert _logs(conn, iid, issues.LAUNCH_FAIL_HEAD) == [
        "[띄우기 실패] 쉬는 세션을 멈춘 뒤 다시 잰 경고가 새로 섰다 — 닿지 않는 자원"]


@pytest.mark.parametrize("run,want_code,want_log", [
    (lambda *a, **k: ("nm", 1, "ssh: refused"), 502, "[띄우기 실패] 띄우지 못했다(rc=1) — ssh: refused"),
    (lambda *a, **k: ("nm", 0, "옛 wrapper\n출력"), 502,
     "[띄우기 실패] 세션 id 를 못 읽었다 — 옛 wrapper 출력 · 떠 있을 수도 있다"),
])
def test_quick_failures_log_and_return_to_the_head_line(conn, alive, monkeypatch, run, want_code, want_log):
    monkeypatch.setattr(dispatch, "run_claude", run)
    iid = tracker.create(conn, "실패", size="M")
    code, body, loc = issues.handle_session_launch(iid, _qform())
    assert (code, body, loc) == (want_code, "", f"/issues/{iid}#launch")
    assert _logs(conn, iid, issues.LAUNCH_FAIL_HEAD) == [want_log]
    assert tracker.sessions_for(conn, iid) == []


def test_quick_exception_may_be_running(conn, alive, monkeypatch):
    def boom(*a, **k):
        raise TimeoutError("ssh 20초")
    monkeypatch.setattr(dispatch, "run_claude", boom)
    iid = tracker.create(conn, "모름", size="M")
    code, _b, loc = issues.handle_session_launch(iid, _qform())
    assert code == 500 and loc == f"/issues/{iid}#launch"
    assert _logs(conn, iid, "[띄우기 실패]") == ["[띄우기 실패] 띄우기를 확정하지 못했다 — ssh 20초 · 떠 있을 수도 있다"]


def test_quick_far_unsure_is_logged_as_unknown_not_failed(conn, alive, monkeypatch):
    """다른 PC 에 시킨 뒤 끊긴 띄우기는 실패가 아니다 — 머리가 「띄웠는지 모름」이고 「확정하지 못했다」 말을 겹쳐 적지 않는다(이슈 #20676)."""
    def boom(*a, **k):
        raise errand.Unsure("launch", 30, "w1: 보낸 뒤에 끊겼다. 됐는지 모른다")
    monkeypatch.setattr(dispatch, "run_claude", boom)
    iid = tracker.create(conn, "모름", size="M")
    code, _b, loc = issues.handle_session_launch(iid, _qform())
    assert code == 500 and loc == f"/issues/{iid}#launch"
    assert _logs(conn, iid, "[띄우기 실패]") == []
    assert _logs(conn, iid, "[띄웠는지 모름]") == ["[띄웠는지 모름] w1: 보낸 뒤에 끊겼다. 됐는지 모른다"]


def test_quick_record_failure_may_be_running(conn, alive, launches, monkeypatch):
    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "add_session", locked)
    iid = tracker.create(conn, "기록 실패", size="M")
    code, _b, loc = issues.handle_session_launch(iid, _qform())
    assert code == 500 and loc == f"/issues/{iid}#launch"
    assert _logs(conn, iid, "[띄우기 실패]") == [
        f"[띄우기 실패] 세션 {NEW_BG} 은 떴는데 기록하지 못했다 — database is locked · 떠 있을 수도 있다"]


def test_quick_no_launch_place_is_a_plain_failure(conn, alive, monkeypatch):
    import repos

    def nowhere(conn, iid, pc=None, kind="launch"):
        raise repos.NoLaunchRepo("등록된 저장소가 없다")
    monkeypatch.setattr(dispatch, "launch_place", nowhere)
    _no_launch(monkeypatch)
    iid = tracker.create(conn, "자리 없음", size="M")
    code, _b, loc = issues.handle_session_launch(iid, _qform())
    assert code == 409 and loc == f"/issues/{iid}#launch"
    assert _logs(conn, iid, "[띄우기 실패]") == ["[띄우기 실패] 띄울 자리가 없다 — 등록된 저장소가 없다"]


def test_quick_keeps_the_doors_that_refuse_before_the_guard(conn, alive, monkeypatch):
    """옮기는 중 태그·조각은 지금 그대로다(서버 갈래 1)."""
    _no_launch(monkeypatch)
    held = tracker.create(conn, "옮김", tags=tracker.MIGRATE_HOLD_TAG, size="M")
    code, page, loc = issues.handle_session_launch(held, _qform())
    assert code == 409 and loc == "" and "발사를 거절했다" in page
    idea = tracker.create(conn, "조각", kind="idea")
    code, page, loc = issues.handle_session_launch(idea, _qform())
    assert code == 404 and loc == ""


# ── 3-2. 누른 자리로 돌려주는 답(`quick=1`·`fmt=json`, 이슈 #20795) ─────────────

def _press(iid, **kw):
    code, r = issues.handle_session_press(iid, _qform(fmt="json", back="/issues/stuck", **kw))
    assert r["ok"] is (r["how"] == "launched") and "look=" not in r["said"]
    return code, r


def test_press_says_which_round_it_launched(conn, alive, launches):
    iid = tracker.create(conn, "띄울 판", size="M")
    tracker.add_session(conn, iid, "lbl", SID_A, SID_A[:8])
    conn.execute("UPDATE issue_session SET created='2026-01-01T00:00:00' WHERE issue_id=?", (iid,))
    conn.commit()
    code, r = _press(iid)
    assert (code, r["how"], r["said"], r["round"]) == (200, "launched", "2회차를 띄웠다", 2) and len(launches) == 1


@pytest.mark.parametrize("run,code,how,said", [
    (lambda *a, **k: ("nm", 1, "ssh: refused"), 502, "no", "띄우지 못했다(rc=1) — ssh: refused"),
    (lambda *a, **k: ("nm", 0, "옛 wrapper\n출력"), 502, "unsure",
     "띄우기를 확정하지 못했다 — 세션 id 를 못 읽었다 — 옛 wrapper 출력. 세션이 떠 있을 수도 있다"),
])
def test_press_carries_its_own_reason_not_the_head_lines(conn, alive, monkeypatch, run, code, how, said):
    """머리 줄이 안 본 리포트인 이슈다. 머리 줄은 실패를 안 적지만 누른 자리의 답은 까닭을 든다."""
    monkeypatch.setattr(dispatch, "run_claude", run)
    iid = tracker.create(conn, "리포트가 있는 이슈", size="M")
    tracker.add_report(conn, iid, "지난 결과", 10)
    assert _press(iid)[0] == code
    c, r = _press(iid)
    assert (c, r["how"], r["said"]) == (code, how, said)


def test_press_launched_survives_a_back_that_drops_the_query(conn, alive, launches):
    """`back=now` 는 돌아갈 주소가 고정이라 `launched=` 가 빠진다. 그래도 뜬 것은 떴다고 답한다."""
    iid = tracker.create(conn, "지금에서 띄움", size="M")
    code, r = issues.handle_session_press(iid, _qform(fmt="json", back="now"))
    assert (code, r["ok"], r["how"], r["said"], r["round"]) == (200, True, "launched", "1회차를 띄웠다", 1)
    assert r["loc"] == "/issues" and len(launches) == 1


def test_press_far_unsure_is_unsure(conn, alive, monkeypatch):
    def boom(*a, **k):
        raise errand.Unsure("launch", 30, "w1: 보낸 뒤에 끊겼다. 됐는지 모른다")
    monkeypatch.setattr(dispatch, "run_claude", boom)
    iid = tracker.create(conn, "모름", size="M")
    _c, r = _press(iid)
    assert r["how"] == "unsure" and r["said"].startswith("띄우기를 확정하지 못했다 — w1: 보낸 뒤에 끊겼다")


def test_press_refusals_before_the_launch(conn, alive, monkeypatch):
    """띄워 보지도 않은 거절 — 산 세션, 등록되지 않은 PC, 닿지 않는 PC 의 세션, 옮기는 중, 없는 이슈, 잠긴 DB."""
    _no_launch(monkeypatch)
    live = tracker.create(conn, "도는 판", size="M")
    _add_live(conn, alive, live, SID_A, 11, status="busy")
    assert _press(live) == (409, {**_press(live)[1], "how": "no", "said": nv.LOOK_TEXT["live"], "round": 0})
    iid = tracker.create(conn, "누를 판", size="M")
    code, r = _press(iid, pc="nope")
    assert code == 409 and r["how"] == "no" and r["said"].startswith("띄우지 못했다 — nope")
    monkeypatch.setattr(sessguard, "far_block", lambda *a, **k: "w1 이 안 닿는다")
    assert _press(iid)[1]["said"] == "w1 이 안 닿는다. 그래서 띄우지 않았다"
    held = tracker.create(conn, "옮김", tags=tracker.MIGRATE_HOLD_TAG, size="M")
    code, r = _press(held)
    assert code == 409 and r["how"] == "no" and r["said"].startswith("발사를 거절했다 — ")
    code, r = _press(999999)
    assert code == 404 and r["how"] == "no" and r["said"] == "없는 이슈다"

    def locked():
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect", locked)
    code, r = _press(iid)
    assert code == 409 and r["how"] == "no" and "database is locked" in r["said"]


def test_press_unseen_warning_points_to_the_head_line(conn, alive, monkeypatch):
    """화면이 말하지 않은 경고 — 갈 자리는 이슈 머리 줄이다. 접이 표식(`fold`)이 실려도 확인 화면의 HTML 을 답에 싣지 않는다."""
    monkeypatch.setattr(preflight, "check_body", lambda b: PF_FAIL)
    _no_launch(monkeypatch)
    iid = tracker.create(conn, "닿지 않음", body="http://x/", size="M")
    code, r = _press(iid, fold="1")
    assert code == 200 and r["how"] == "confirm" and r["loc"] == f"/issues/{iid}?back=/issues/stuck&look=pf#launch"


def test_press_through_the_route(conn, alive, launches, monkeypatch):
    """같은 주소, 같은 토큰 막이다. `quick` 이 없는 `fmt=json` 은 새 이슈 판의 것 그대로이고, `fmt` 가 없으면 302 다."""
    import auth
    import helpers
    monkeypatch.setattr(auth, "form_ok", lambda t: t == "tok")
    a, b, c, d = (tracker.create(conn, t, size="M") for t in ("하나", "둘", "셋", "넷"))
    head = {"Content-Type": "application/x-www-form-urlencoded"}
    with helpers.LiveConsole() as lc:
        def post(iid, body):
            st, h, text = lc.request("POST", f"/issues/{iid}/session", head, body)
            return st, h, text
        st, _h, text = post(a, b"token=tok&quick=1&fmt=json&back=%2Fissues%2Fstuck")
        r = json.loads(text)
        assert st == 200 and r["how"] == "launched" and r["said"] == "1회차를 띄웠다"
        assert isinstance(r["fresh"][0], str) and isinstance(r["fresh"][1], int)
        st, _h, text = post(b, b"token=tok&fmt=json")
        assert st == 200 and json.loads(text)["launched"] is True
        st, h, _t = post(c, b"token=tok&quick=1&back=%2Fissues%2Fstuck")
        assert st == 302 and "launched=" in h["location"]
        st, _h, text = post(d, b"token=old&quick=1&fmt=json")
        assert st == 403 and "토큰 불일치" in text and tracker.sessions_for(conn, d) == []


def test_old_path_without_quick_keeps_its_screens(conn, alive, monkeypatch):
    """`quick` 없는 제출은 거절 화면(409)·확인 화면(200)을 그대로 낸다."""
    iid = tracker.create(conn, "옛 길", size="M")
    _add_live(conn, alive, iid, SID_A, 11, status="idle")
    _no_launch(monkeypatch)
    code, page, loc = issues.handle_session_launch(iid, _form(token="T"))
    assert code == 409 and loc == "" and "멈추고 다시 띄우기" in page


# ── 4. /sessions/launch — 같은 알맹이(builder check 정리 1) ─────────────────



def test_sessions_launch_uses_the_manual_options_and_records_a_human_launch(conn, alive, launches, monkeypatch):
    """옵션은 `manual_launch_opts` — 붙인 회차(옵션 칸이 빔)만 있으면 설정 기본값이다. 사람 발사로 남는다."""
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: pytest.fail("자동 길을 거치지 않는다"))
    _set(conn, **{"launch.model": "sonnet", "launch.effort": "high", "launch.ctx_max": "30",
                  "launch.skip_perms": "1"})
    iid = tracker.create(conn, "붙인 회차", size="M")
    tracker.attach_session(conn, iid, "a0000001", {"sid": ""}, origin="attach")
    code, _m, loc = sl.handle_launch({"iid": [str(iid)], "s": ["a0000001"]})
    assert (code, loc) == (200, "/sessions?s=a0000001")
    (call,) = launches
    assert (call["model"], call["effort"], call["skip_perms"]) == ("sonnet", "high", True)
    s = tracker.sessions_for(conn, iid)[0]
    assert (s["bg_id"], s["ctx_max"], s["origin"]) == (NEW_BG, 30, "launch")
    assert _events(conn, iid)[-1] == "launch"


def test_sessions_launch_success_returns_where_it_was_pressed(conn, alive, launches):
    iid = tracker.create(conn, "흐름", size="M")
    _ended_round(conn, iid)
    assert sl.handle_launch({"iid": [str(iid)], "back": ["flow"]})[2] == "/issues"


def test_sessions_launch_warnings_go_to_the_head_line_without_block_logs(conn, alive, monkeypatch):
    """경고는 손 길 규칙 — 로컬 주소만 실패해도(자동 길은 낮춰 띄운다, #1459) 머리 줄로 간다. 자동 길의
    `[프리플라이트 차단]` 로그·폰 알림은 없다."""
    bad = [{"label": "http://localhost:8080/", "ok": False, "detail": "refused", "local": True}]
    monkeypatch.setattr(preflight, "check_body", lambda b: (bad, "localhost: refused"))
    sent = []
    monkeypatch.setattr(notify, "emit", lambda *a, **k: sent.append(a))
    _no_launch(monkeypatch)
    iid = tracker.create(conn, "로컬 주소", body="http://localhost:8080/", size="M")
    _ended_round(conn, iid)
    code, _m, loc = sl.handle_launch({"iid": [str(iid)], "s": ["a0000001"]})
    assert loc == f"/issues/{iid}?look=pf#launch"
    texts = [r["text"] for r in tracker.logs(conn, iid)]
    assert not any(t.startswith(("[프리플라이트", "[재발사 차단]", "[띄우기 실패]")) for t in texts) and sent == []


def test_sessions_launch_never_stops_an_attached_idle_session(conn, alive, monkeypatch):
    """회차로 세지 않는 붙은 세션(주 이슈가 다른 세션)이 쉬면 `look=live` — 동결 단추는 세션을 멈추지 않는다
    (옛 자동 길의 `clear_for_launch` 는 쉬는 관제소 세션을 말없이 멈췄다)."""
    other = tracker.create(conn, "주 이슈", size="M")
    iid = tracker.create(conn, "붙은 이슈", size="M")
    _ended_round(conn, iid)
    tracker.add_session(conn, other, "o1", SID_B, "bbbbbbbb")
    conn.execute("UPDATE issue_session SET created='2026-10-12T08:00:00' WHERE bg_id='bbbbbbbb'")
    tracker.attach_session(conn, iid, "bbbbbbbb", {"sid": SID_B}, origin="attach")
    conn.execute("UPDATE issue_session SET created='2026-10-12T08:00:00', attached_at='2026-10-12T10:00:00'"
                 " WHERE bg_id='bbbbbbbb' AND issue_id=?", (iid,))
    conn.commit()
    write_session(sessguard.root(), SID_B, pid=12, status="idle")
    alive[12] = "100"
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: pytest.fail("동결 단추는 세션을 멈추지 않는다"))
    _no_launch(monkeypatch)
    code, _m, loc = sl.handle_launch({"iid": [str(iid)], "s": ["a0000001"]})
    assert loc == f"/issues/{iid}?look=live#launch"
    assert not any("[재발사 차단]" in r["text"] for r in tracker.logs(conn, iid))


def test_sessions_launch_live_round_is_notnext(conn, alive, monkeypatch):
    """이슈의 회차가 등록부에 살아 있으면(쉬는 중 포함) 다음 회차 판정이 먼저 막는다."""
    iid = tracker.create(conn, "쉬는 회차", size="M")
    _add_live(conn, alive, iid, SID_A, 11, status="idle")
    _no_launch(monkeypatch)
    code, _m, loc = sl.handle_launch({"iid": [str(iid)], "s": ["aaaaaaaa"]})
    assert code == 409 and loc == f"/issues/{iid}?look=notnext#launch"


def test_sessions_launch_registry_error_is_regerr(conn, monkeypatch):
    iid = tracker.create(conn, "등록부", size="M")
    _ended_round(conn, iid)

    def broken():
        raise sessguard.RegistryError("nope")
    monkeypatch.setattr(sessguard, "registry_rows", broken)
    _no_launch(monkeypatch)
    assert sl.handle_launch({"iid": [str(iid)]})[2] == f"/issues/{iid}?look=regerr#launch"


def test_sessions_launch_failure_logs_and_goes_to_the_head_line(conn, alive, monkeypatch):
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **k: ("nm", 1, "ssh: refused"))
    iid = tracker.create(conn, "실패", size="M")
    _ended_round(conn, iid)
    code, _m, loc = sl.handle_launch({"iid": [str(iid)], "s": ["a0000001"]})
    assert code == 502 and loc == f"/issues/{iid}#launch"
    assert _logs(conn, iid, "[띄우기 실패]") == ["[띄우기 실패] 띄우지 못했다(rc=1) — ssh: refused"]


def test_sessions_launch_prompt_carries_the_mark_preamble(conn, alive, launches, monkeypatch):
    import inbox
    monkeypatch.setattr(inbox, "mark_preamble", lambda row: "마크마다 자리를 찍어라\n")
    iid = tracker.create(conn, "마킹 묶음", size="M")
    _ended_round(conn, iid)
    sl.handle_launch({"iid": [str(iid)], "s": ["a0000001"]})
    assert launches[0]["prompt"].startswith("마크마다 자리를 찍어라\n")


def test_sessions_launch_from_the_talk_comes_back_to_the_talk(conn, alive, launches):
    iid = tracker.create(conn, "대화에서", size="M")
    _ended_round(conn, iid)
    assert sl.handle_launch({"iid": [str(iid)], "back": ["talk"]})[2] == f"/issues/{iid}/talk"


def test_never_launched_issue_launches_from_the_talk_with_the_issue_values(conn, alive, launches):
    _set(conn, **{"launch.model": "sonnet", "launch.effort": "high"})
    iid = tracker.create(conn, "처음 띄움", size="M")
    tracker.set_launch_preset(conn, iid, model="fable", effort="max")
    code, _m, loc = sl.handle_launch({"iid": [str(iid)], "back": ["talk"]})
    assert (code, loc) == (200, f"/issues/{iid}/talk")
    (call,) = launches
    assert (call["model"], call["effort"]) == ("fable", "max")


def test_never_launched_issue_without_the_talk_back_stays_404(conn, alive, monkeypatch):
    _no_launch(monkeypatch)
    iid = tracker.create(conn, "목록에서", size="M")
    assert sl.handle_launch({"iid": [str(iid)]})[0] == 404


def test_never_launched_closed_issue_is_not_launched_from_the_talk(conn, alive, monkeypatch):
    _no_launch(monkeypatch)
    iid = tracker.create(conn, "닫힘", size="M")
    tracker.update(conn, iid, state="done")
    code, _m, loc = sl.handle_launch({"iid": [str(iid)], "back": ["talk"]})
    assert (code, loc) == (409, f"/issues/{iid}?look=notnext#launch")


def test_never_launched_idea_is_not_launched_from_the_talk(conn, alive, monkeypatch):
    """조각은 이슈가 아니다 — 대화 길(`back=talk`)도 `handle_session_launch` 처럼 띄우지 않는다(머지 전 리뷰 Important 1)."""
    _no_launch(monkeypatch)
    iid = tracker.create(conn, "조각", kind="idea")
    code, _m, loc = sl.handle_launch({"iid": [str(iid)], "back": ["talk"]})
    assert (code, loc) == (409, f"/issues/{iid}?look=notnext#launch")


def test_talk_launch_keeps_the_single_live_session_guard(conn, alive, monkeypatch):
    """대화에서 처음 띄우는 길도 산 세션이 있으면 `_quick_launch` 가드가 막는다 — 가드를 건너뛰지 않는다."""
    _no_launch(monkeypatch)
    iid = tracker.create(conn, "산 세션 있음", size="M")
    _add_live(conn, alive, iid, SID_A, 4001, status="busy")
    code, _m, loc = sl.handle_launch({"iid": [str(iid)], "back": ["talk"]})
    assert code == 409 and "look=" in loc


# ── 5. spec 구현자 몫 「/sessions/launch」 시험 넷 ────────────────────────

@pytest.fixture
def marked(conn, alive):
    """`hold:no-launch` 표식이 붙은 진행 이슈 + 끝난 회차 하나(등록부에 산 세션 없음)."""
    iid = tracker.create(conn, "사람이 띄울 판", size="M")
    tracker.update(conn, iid, state="doing")
    _ended_round(conn, iid)
    tracker.update(conn, iid, tags=tracker.NO_LAUNCH_TAG)
    assert tracker.NO_LAUNCH_TAG in _tags(conn, iid)
    return iid


def test_marked_round_is_ended_machine_and_its_stall_is_none(conn, marked):
    """첫째 — 세션 판정이 「끝남 · 기다림 꼬리표」(`ended/machine`)라 흐름·지금의 멈춤이 `none` 이다."""
    rnd = sl.rounds_of(conn, marked)[-1]
    sig = sl.collect(conn, rnd, registry=[], now=NOW, issue=tracker.get(conn, marked), issue_live=False,
                     latest=True)
    assert tuple(sl.verdict(sig)) == ("ended", "machine") and sl.verdict(sig) not in sl.NEXT_ROUND
    assert sl._WAIT_WORD[tracker.NO_LAUNCH_TAG] == "사람이 띄울 판"
    row = flow.one(conn, marked, now=NOW)
    assert (row["now"], row["stall"]) == ("stall", "none")
    stalls = now_model.build(conn, now=NOW)["stall"]
    assert [(r["iid"], r["stall"]) for r in stalls] == [(marked, "none")]


def test_marked_round_now_row_links_instead_of_posting(conn, marked):
    """둘째 — 지금 다음 할 일 행의 「다시 띄우기」는 POST 가 아니라 `/issues/N#launch` 링크다(상세 발사 폼)."""
    r = now_model.build(conn, now=NOW)["stall"][0]
    d = na.decide([{"kind": "stall", "iid": marked, "title": r["title"], "wait_min": r.get("stall_min"), "row": r}])
    d["iid"] = marked
    h = nv.row_html(d, token="T")
    assert f'href="/issues/{marked}#launch"' in h and 'action="/sessions/launch"' not in h and "다시 띄우기" in h


def test_stale_sessions_launch_post_now_goes_to_the_head_line(conn, marked, monkeypatch):
    """셋째 — 표식이 붙기 전에 그린 낡은 화면의 POST 는 409 글자 대신 머리 줄 302(`look=notnext`)다."""
    _no_launch(monkeypatch, "다음 회차 후보가 아니면 띄우지 않는다")
    code, msg, loc = sl.handle_launch({"iid": [str(marked)], "s": ["a0000001"]})
    assert (code, msg, loc) == (409, "", f"/issues/{marked}?look=notnext#launch")
    assert tracker.NO_LAUNCH_TAG in _tags(conn, marked)


def test_head_line_quick_launch_launches_and_drops_the_marker(conn, marked, launches):
    """넷째 — 머리 줄의 `POST /issues/N/session quick=1` 은 띄우고 표식을 뗀다(손 발사, `_mark_doing`)."""
    code, _b, loc = issues.handle_session_launch(marked, _qform())
    assert loc == f"/issues/{marked}?launched={NEW_BG}" and len(launches) == 1
    assert tracker.NO_LAUNCH_TAG not in _tags(conn, marked)
    assert issues.manual_launch_opts(conn, marked)["round"] == 3


# ── 6. 등록부 status_at ─────────────────────────────────────────────────

def test_registry_rows_carry_status_updated_at(alive):
    path = write_session(sessguard.root(), SID_A, pid=11, status="idle")
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    d["statusUpdatedAt"] = 1792391191332
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f)
    write_session(sessguard.root(), SID_B, pid=12, status="busy")       # 칸이 없으면 0
    alive[11] = alive[12] = "100"
    got = {r["bg"]: r for r in sessguard.registry_rows()}
    assert got["aaaaaaaa"]["status_at"] == 1792391191332 and got["bbbbbbbb"]["status_at"] == 0
    assert {"sid", "bg", "pid", "status", "sock"} <= set(got["aaaaaaaa"])


# ── 7. 리뷰 반영(2026-11-05) — 접이 경고 시 고친 값 보존 · look=pf 다시 재기 · 세션 화면 [발사 옵션] · 자리 거절 안내 ──

import html as _html
import re as _re

_HID = _re.compile(r'<input type="hidden" name="([^"]+)" value="([^"]*)">')


def _fold_form(fold):
    """접이 `form.lform` 의 숨은 칸 — 사람이 고칠 칸(글·모델 …)은 시험이 따로 싣는다."""
    m = _re.search(r'<form class="lform"[^>]*>(.*?)</form>', fold, _re.S)
    assert m, "접이 발사 폼이 없다"
    return {k: _html.unescape(v) for k, v in _HID.findall(m.group(1))}


def _page_resubmit(page):
    """발사 전 확인 화면의 「그래도 …」 폼 숨은 칸(마지막 POST 폼)."""
    forms = _re.findall(r'<form action="[^"]*" method="post" style="margin:0">(.*?)</form>', page, _re.S)
    assert forms, "되싣는 폼이 없다"
    return {k: _html.unescape(v) for k, v in _HID.findall(forms[-1])}


EDITED = "고친 글 — 이 판은 문서만 고친다"


@pytest.fixture
def head_ok(monkeypatch):
    """머리 줄을 그릴 때 세션 상태를 「모음」으로 둔다(`test_next_view` 의 `_ok_sessions` 와 같다)."""
    import merge_queue
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)


def _edited(fields, **kw):
    out = dict(fields, prompt=EDITED, model="sonnet", effort="max", ctx_max="40", mode="do", skip_perms="1")
    out.update(kw)
    return _form(**out)


@pytest.fixture
def held_with_blocker(conn, alive, head_ok):
    """보류 이슈 + 열린 선행 하나 — 머리 줄은 「보류 중」이고 띄우기는 접이에서만, 경고 줄은 평소 안 그린다."""
    b = tracker.create(conn, "선행", size="M")
    a = tracker.create(conn, "보류된 뒤", size="M")
    tracker.add_dep(conn, a, b)
    tracker.update(conn, a, state="hold")
    return a, b


def test_fold_submit_meeting_an_unseen_warning_keeps_the_edits_and_shows_the_warning(conn, held_with_blocker,
                                                                                     monkeypatch):
    """리뷰 Important 1 — 보류 이슈의 접이(`pf_seen=""`)에서 글·모델을 고쳐 누르면, 서버가 선행 미완을 만나도 머리 줄로
    302 하지 않는다(302 면 접이가 처음 값으로 다시 그려져 고친 값이 버려진다). 고친 값을 되싣는 발사 전 확인 화면이 경고를
    보이고, 아무것도 안 뜬다."""
    a, b = held_with_blocker
    line, fold, _out = nv.render_head_for(conn, a, token="T")
    assert "앞 이슈가 끝나야 풀린다" in line and "warnrow" not in line
    fields = _fold_form(fold)
    assert fields["pf_seen"] == "" and fields["quick"] == "1"
    _no_launch(monkeypatch)
    code, page, loc = issues.handle_session_launch(a, _edited(fields))
    assert (code, loc) == (200, "") and tracker.sessions_for(conn, a) == []
    assert fields["fold"] == "1"                            # 접이 제출 표식
    assert "선행 미완" in page and f"#{b}" in page and "그래도 띄우기" in page
    again = _page_resubmit(page)
    assert (again["prompt"], again["model"], again["effort"], again["ctx_max"], again["skip_perms"]) == \
        (EDITED, "sonnet", "max", "40", "1")
    assert again["pf_seen"] == "blocked" and "pf_force" not in again
    assert again["quick"] == "1" and again["fold"] == "1" and "stop_first" not in again


def test_fold_confirm_page_resubmit_launches_once_with_the_edits(conn, held_with_blocker, launches):
    """반대 상태 — 확인 화면의 「그래도 띄우기」는 고친 값으로 꼭 한 번 띄우고 머리 줄로 돌아간다."""
    a, _b = held_with_blocker
    _line, fold, _out = nv.render_head_for(conn, a, token="T")
    _code, page, _loc = issues.handle_session_launch(a, _edited(_fold_form(fold)))
    assert launches == []
    code, body, loc = issues.handle_session_launch(a, _form(**_page_resubmit(page)))
    assert (code, body, loc) == (200, "", f"/issues/{a}?launched={NEW_BG}") and len(launches) == 1
    assert launches[0]["model"] == "sonnet" and launches[0]["effort"] == "max" and EDITED in launches[0]["prompt"]
    (s,) = tracker.sessions_for(conn, a)
    assert (s["model"], s["effort"], s["ctx_max"]) == ("sonnet", "max", 40)


def test_fold_submit_that_saw_the_warning_launches_once(conn, held_with_blocker, launches):
    """반대 상태 — 경고를 그린 접이(`look=pf` 로 돌아온 머리 줄, `pf_seen=blocked`)는 확인 화면 없이 꼭 한 번 띄운다."""
    a, _b = held_with_blocker
    line, fold, _out = nv.render_head_for(conn, a, token="T", look="pf")
    assert "warnrow" in line
    fields = _fold_form(fold)
    assert fields["pf_seen"] == "blocked"
    code, body, loc = issues.handle_session_launch(a, _edited(fields))
    assert (code, body, loc) == (200, "", f"/issues/{a}?launched={NEW_BG}") and len(launches) == 1
    assert launches[0]["model"] == "sonnet"


def test_head_line_button_without_fold_still_goes_back_to_the_head_line(conn, held_with_blocker, monkeypatch):
    """머리 줄 단추(`fold` 없음)는 spec 결정 6 그대로 — 고칠 값이 없으니 머리 줄로 302 해 경고를 그린다."""
    a, _b = held_with_blocker
    _no_launch(monkeypatch)
    code, body, loc = issues.handle_session_launch(a, _qform(pf_seen=""))
    assert (code, body, loc) == (200, "", f"/issues/{a}?look=pf#launch")


def test_stop_fold_meeting_an_unseen_warning_keeps_the_edits_and_does_not_stop(conn, alive, head_ok, monkeypatch,
                                                                                launches):
    """「멈추고 이 옵션으로 띄우기」 접이가 정지 앞 경고를 만나면 멈추지 않고 확인 화면 — 그 재제출은 멈추고 꼭 한 번 띄운다."""
    b = tracker.create(conn, "선행", size="M")
    a = tracker.create(conn, "쉬는 세션 있음", size="M")
    tracker.add_dep(conn, a, b)
    _add_live(conn, alive, a, SID_A, 11, status="idle")
    stopped = []

    def stop(bg):
        stopped.append(bg)
        alive.pop(11, None)
        return True, "stopped"
    monkeypatch.setattr(dispatch, "stop_session", stop)
    _line, fold, _out = nv.render_head_for(conn, a, token="T")
    fields = _fold_form(fold)
    assert fields["stop_first"] == "1"
    code, page, loc = issues.handle_session_launch(a, _edited(fields, pf_seen=""))      # 그 사이 경고가 섰다
    assert (code, loc) == (200, "") and stopped == [] and launches == []
    assert "그래도 멈추고 이 옵션으로 띄우기" in page
    again = _page_resubmit(page)
    assert again["stop_first"] == "1" and again["prompt"] == EDITED
    _c, _b, loc = issues.handle_session_launch(a, _form(**again))
    assert stopped == ["aaaaaaaa"] and len(launches) == 1 and loc == f"/issues/{a}?launched={NEW_BG}"


def _stop_fold_confirm(conn, alive, monkeypatch):
    """「멈추고 이 옵션으로 띄우기」 접이가 선행 미완을 만나 낸 확인 화면 — (이슈, 되싣는 칸, 멈춘 bg 목록)."""
    b = tracker.create(conn, "선행", size="M")
    a = tracker.create(conn, "쉬는 세션 있음", size="M")
    tracker.add_dep(conn, a, b)
    _add_live(conn, alive, a, SID_A, 11, status="idle")
    stopped = []

    def stop(bg):
        stopped.append(bg)
        alive.pop(11, None)
        return True, "stopped"
    monkeypatch.setattr(dispatch, "stop_session", stop)
    _line, fold, _out = nv.render_head_for(conn, a, token="T")
    _code, page, _loc = issues.handle_session_launch(a, _edited(_fold_form(fold), pf_seen=""))
    return a, _page_resubmit(page), stopped


def test_stop_fold_confirm_resubmit_carries_the_shown_kinds_not_pf_force(conn, alive, head_ok, monkeypatch, launches):
    """재리뷰 — 확인 화면의 재제출은 `pf_force` 대신 그린 경고 종류(`pf_seen`)와 `fold=1` 을 싣는다. 그래야 정지 앞·뒤
    경고 확인이 둘 다 산다."""
    _a, again, _stopped = _stop_fold_confirm(conn, alive, monkeypatch)
    assert again["pf_seen"] == "blocked" and "pf_force" not in again
    assert again["fold"] == "1" and again["quick"] == "1" and again["stop_first"] == "1"


def test_stale_stop_fold_confirm_page_meeting_a_new_kind_does_not_stop(conn, alive, head_ok, monkeypatch, launches):
    """재리뷰 — 확인 화면이 열려 있는 사이 새 종류(닿지 않는 자원)가 섰으면 「그래도 멈추고 이 옵션으로 띄우기」는
    쉬는 세션을 멈추지 않고, 고친 값을 되싣는 확인 화면을 다시 낸다. 아무것도 안 뜬다."""
    a, again, _stopped = _stop_fold_confirm(conn, alive, monkeypatch)
    real = issues.preflight_kinds

    def with_unreach(row, conn=None, **kw):
        got = dict(real(row, conn, **kw))
        got["results"] = [{"label": "h:1", "ok": False, "detail": "연결 거부"}]
        got["fail"] = "닿지 않음 1건"
        got["unreach"] = got["results"]
        return got
    monkeypatch.setattr(issues, "preflight_kinds", with_unreach)
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: pytest.fail("새 경고를 안 보이고 멈췄다"))
    _no_launch(monkeypatch)
    code, page, loc = issues.handle_session_launch(a, _form(**again))
    assert (code, loc) == (200, "") and launches == []
    assert "그래도 멈추고 이 옵션으로 띄우기" in page
    twice = _page_resubmit(page)
    assert twice["prompt"] == EDITED and twice["model"] == "sonnet"
    assert set(twice["pf_seen"].split(",")) == {"unreach", "blocked"}
    assert "pf_force" not in twice


def test_stop_fold_confirm_resubmit_without_a_new_kind_stops_once_and_launches_once(conn, alive, head_ok,
                                                                                    monkeypatch, launches):
    """반대 상태 — 그린 종류 그대로면 한 번 멈추고 꼭 한 번 띄운다."""
    a, again, stopped = _stop_fold_confirm(conn, alive, monkeypatch)
    assert stopped == [] and launches == []
    _c, _b, loc = issues.handle_session_launch(a, _form(**again))
    assert stopped == ["aaaaaaaa"] and len(launches) == 1 and loc == f"/issues/{a}?launched={NEW_BG}"


RES = [{"kind": "tcp", "label": "h:1", "host": "h", "port": 1}]


def _cache(iid, body, res):
    """머리 줄 120초 캐시에 지금 시각으로 한 줄 — 그린 뒤 자원이 바뀐 상황을 만든다."""
    import time
    nv._UNREACH[nv._key(iid, body)] = (time.monotonic(), res)
OK = [{"label": "h:1", "ok": True, "detail": "도달"}]
DOWN = [{"label": "h:1", "ok": False, "detail": "연결 거부"}]


@pytest.fixture
def probe_state(alive, head_ok, monkeypatch):
    """닿지 않는 자원 — 서버(`check_body`)와 조각(`probe`)이 같은 상태를 두드린다. 상세 첫 그림이 재면 실패다."""
    nv._UNREACH.clear()
    st = {"res": OK, "calls": 0, "allow": False}

    def probe(res, **kw):
        if not st["allow"]:
            pytest.fail("상세 첫 그림은 재지 않는다")
        st["calls"] += 1
        return st["res"]
    monkeypatch.setattr(preflight, "extract_resources", lambda body: RES if body else [])
    monkeypatch.setattr(preflight, "probe", probe)
    monkeypatch.setattr(preflight, "check_body", lambda b: (st["res"], preflight.summary(st["res"])))
    yield st
    nv._UNREACH.clear()


def test_look_pf_after_the_cache_said_reachable_draws_the_warning(conn, probe_state, monkeypatch):
    """리뷰 Important 2 — 캐시가 「닿음」인 채 자원이 끊기면 서버는 `look=pf` 로 돌려보낸다. 돌아간 머리 줄은 캐시를 믿지
    않고(첫 그림은 「확인 중」 — 재지 않는다) 조각이 다시 재서 경고를 그린다. 같은 `look=pf` 가 경고 없이 되풀이되지 않는다."""
    monkeypatch.setattr(issues, "repo_facts", lambda conn, row, rows=None: (None, []))      # 임시 DB 에는 등록된 저장소가 없어 띄우기가 잠긴다
    a = tracker.create(conn, "자원 있음", size="M", body="h:1")
    _cache(a, "h:1", OK)
    line, _fold, _out = nv.render_head_for(conn, a, token="T")
    assert "warnrow" not in line and "확인 중" not in line
    probe_state["res"] = DOWN
    _no_launch(monkeypatch)
    code, _b, loc = issues.handle_session_launch(a, _qform(pf_seen=""))
    assert loc == f"/issues/{a}?look=pf#launch"
    line, fold, _out = nv.render_head_for(conn, a, token="T", look="pf")
    assert "아래 경고를 먼저 보이려고 띄우지 않았다" in line
    assert ("본문 자원 1건 확인 중" in line and "fresh=1" in line) or "본문 자원 1건에 지금 닿지 않는다" in line
    probe_state["allow"] = True
    frag = nv.render_line_for(conn, a, token="T", look="pf", fresh=True, measure=True)
    assert "본문 자원 1건에 지금 닿지 않는다 — h:1: 연결 거부" in frag and ">다시 재기</a>" in frag
    assert 'name="pf_seen" value="unreach"' in frag and "그래도 띄우기" in frag


def test_look_pf_skips_the_cache_without_probing_on_the_first_paint(conn, probe_state):
    """`look=pf` 는 캐시를 건너뛴다 — 상세 첫 그림은 재지 않고(「확인 중」, 조각 주소가 `fresh=1&look=pf`), 조각이 잰다."""
    a = tracker.create(conn, "자원 있음", size="M", body="h:1")
    _cache(a, "h:1", OK)
    line, _fold, _out = nv.render_head_for(conn, a, token="T", look="pf")
    assert "본문 자원 1건 확인 중" in line and f'data-frag="/issues/{a}/todoline?seen=none&amp;fresh=1&amp;look=pf"' in line
    assert probe_state["calls"] == 0
    line, _fold, _out = nv.render_head_for(conn, a, token="T")                 # 보통 그림은 그대로 캐시를 믿는다
    assert "확인 중" not in line


def test_server_measure_is_written_to_the_head_line_cache(conn, probe_state, monkeypatch):
    """한 번 누름이 잰 값은 머리 줄 캐시에도 들어간다 — 보통 그림(`look` 없음)도 서버와 같은 경고를 그린다."""
    a = tracker.create(conn, "자원 있음", size="M", body="h:1")
    _cache(a, "h:1", OK)
    probe_state["res"] = DOWN
    _no_launch(monkeypatch)
    issues.handle_session_launch(a, _qform(pf_seen=""))
    line, _fold, _out = nv.render_head_for(conn, a, token="T")
    assert "본문 자원 1건에 지금 닿지 않는다" in line and "확인 중" not in line


def test_cache_unreachable_but_server_reachable_anyway_launches_once(conn, probe_state, launches, monkeypatch):
    """반대 상태 — 캐시는 「안 닿음」(경고·「그래도 띄우기」)인데 누른 순간 서버가 재니 닿는다: 꼭 한 번 띄운다."""
    monkeypatch.setattr(issues, "repo_facts", lambda conn, row, rows=None: (None, []))      # 임시 DB 에는 등록된 저장소가 없어 띄우기가 잠긴다
    a = tracker.create(conn, "자원 있음", size="M", body="h:1")
    _cache(a, "h:1", DOWN)
    line, _fold, _out = nv.render_head_for(conn, a, token="T")
    assert "그래도 띄우기" in line
    seen = _re.search(r'name="pf_seen" value="([^"]*)"', line).group(1)
    assert seen == "unreach"
    probe_state["res"] = OK
    code, _b, loc = issues.handle_session_launch(a, _qform(pf_seen=seen))
    assert loc == f"/issues/{a}?launched={NEW_BG}" and len(launches) == 1


def test_sessions_launch_logs_the_preset_values(conn, alive, launches):
    """세션 화면 「다시 띄우기」가 판에 정한 값으로 띄우면 `[발사 옵션]` 한 줄 — 옛 자동 길이 남기던 것이다."""
    iid = tracker.create(conn, "판에 정함", size="M")
    _ended_round(conn, iid)
    tracker.set_launch_preset(conn, iid, model="fable", effort="max")
    sl.handle_launch({"iid": [str(iid)], "s": ["a0000001"]})
    assert len(launches) == 1
    assert _logs(conn, iid, "[발사 옵션]") == [
        f"[발사 옵션] ({issues.PRESET_SRC} fable·max) — 조상·이 이슈 발사분 대신 이 판에 정한 값으로 띄웠다"]
    plain = tracker.create(conn, "판 값 없음", size="M")
    _ended_round(conn, plain, bg="a0000002")
    sl.handle_launch({"iid": [str(plain)]})
    assert _logs(conn, plain, "[발사 옵션]") == []


def test_no_place_failure_row_points_where_to_fix(conn, alive, head_ok, monkeypatch):
    """발사 자리 거절 실패 줄은 고칠 자리를 잇는다 — 저장소 등록 안내(옛 거절 화면)."""
    import repos

    def nowhere(conn, iid, pc=None, kind="launch"):
        raise repos.NoLaunchRepo("등록된 저장소가 없다")
    monkeypatch.setattr(dispatch, "launch_place", nowhere)
    _no_launch(monkeypatch)
    iid = tracker.create(conn, "자리 없음", size="M")
    issues.handle_session_launch(iid, _qform())
    line, _fold, _out = nv.render_head_for(conn, iid, token="T")
    assert "띄울 자리가 없다 — 등록된 저장소가 없다. 까닭을 고친 뒤 다시 띄운다" in line
