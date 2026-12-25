"""수동 발사 거절 화면(이슈 #841 spec 9.2 수동 발사 줄).

수동 발사는 이 이슈에 산 세션이 있으면 `pf_force` 와 무관하게 거절 화면(HTTP 200, 이동 없음)을
낸다. 옛 프리플라이트의 「이미 도는 세션」 카드는 경고라 「그대로 발사」로 지나갔고, 쉬는 세션 위로
둘째 세션이 떴다(#691 — 두 세션이 한 워크트리에서 28분 겹쳤다). 화면의 「멈추고 다시 띄우기」(옛 「그 세션 정지 후
발사」, 이슈 #1487)는
같은 폼 값에 `stop_first=1` 을 실어 다시 보낸다.

산 세션은 레지스트리 파일과 `sessguard.proc_start` 표(`alive`)로 세운다 — 진짜 `/proc` 를 안 건드린다.
정지가 실제로 자지 않게 `wait_s`·`sleep`·`clock` 을 넘기거나 `STOP_WAIT_S` 를 0 으로 둔다."""
import inspect
import os
import sqlite3

import pytest

import dispatch
import issues
import preflight
import sessguard
import tracker
import ui
from helpers import write_session

SID_A = "aaaaaaaa-1111-4222-8333-944455556666"
SID_B = "bbbbbbbb-1111-4222-8333-944455556666"
SID_Z = "zzzzzzzz-1111-4222-8333-944455556666"

# 도달성 검사 실패 한 건 — 프리플라이트 화면이 서는 입력
PF_FAIL = ([{"label": "x", "ok": False, "detail": "no route"}], "x: no route")


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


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
def setup(conn, alive):
    iid = tracker.create(conn, "이슈", size="M")
    tracker.add_session(conn, iid, "sess-1", SID_A, "aaaaaaaa")

    def live(status):
        write_session(sessguard.root(), SID_A, pid=11, status=status)
        alive[11] = "100"
    return iid, alive, live


def _add_live(conn, alive, iid, sid, pid, status="idle", origin="launch"):
    """이슈에 세션 하나를 묶고 레지스트리에 산 것으로 둔다 — origin 이 launch 면 관제소가 띄운 것이다."""
    if origin == "launch":
        tracker.add_session(conn, iid, "lbl", sid, sid[:8])
    else:
        tracker.attach_session(conn, iid, sid[:8], {"sid": sid}, origin=origin)
    write_session(sessguard.root(), sid, pid=pid, status=status)
    alive[pid] = "100"


class _Stopper:
    """`dispatch.stop_session` 대역 — 부르면 bg 를 기록하고, kill 이면 그 bg 의 pid 를 죽인다."""

    def __init__(self, alive, pids, said=True, kill=True):
        self.alive, self.pids, self.said, self.kill, self.calls = alive, pids, said, kill, []

    def __call__(self, bg):
        self.calls.append(bg)
        if self.kill:
            self.alive.pop(self.pids[bg], None)
        return self.said, ("stopped" if self.said else "No job matching")


def _ticking_clock(step=5.0):
    """부를 때마다 `step` 초씩 가는 시계 — 대기 상한 테스트가 실제로 자지 않게 한다."""
    t = [0.0]

    def clock():
        t[0] += step
        return t[0]
    return clock


def _no_launch(monkeypatch, why="거절 화면에서 멈춰야 한다"):
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **kw: pytest.fail(why))


def _stop_logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if "[정지 후 발사]" in r["text"]]


# ── 거절 화면 ────────────────────────────────────────────────────────────

def test_idle_session_page_offers_talk_and_stop_then_launch(setup, monkeypatch):
    iid, alive, live = setup
    live("idle")
    _no_launch(monkeypatch)
    code, page, loc = issues.handle_session_launch(iid, _form(token="T", pf_force="1"))
    assert code == 409 and loc == ""
    assert f"이슈 #{iid} 발사 거절" in page
    assert "aaaaaaaa — 쉬는 중" in page
    assert "한 이슈에 세션은 하나다 — 그 세션에 말을 걸거나, 쉬는 중이면 멈추고 새로 띄워라" in page
    assert f'href="/issues/{iid}/talk"' in page and "그 세션에 말 걸기" in page
    assert 'name="stop_first" value="1"' in page and "멈추고 다시 띄우기" in page and "정지 후 발사" not in page


def test_busy_session_page_offers_talk_only(setup, monkeypatch):
    iid, alive, live = setup
    live("busy")
    _no_launch(monkeypatch)
    code, page, loc = issues.handle_session_launch(iid, _form(token="T"))
    assert loc == "" and "aaaaaaaa — 일하는 중" in page and "stop_first" not in page
    assert f'href="/issues/{iid}/talk"' in page


def test_pf_force_does_not_get_past_the_guard(setup, monkeypatch):
    """프리플라이트를 건너뛰는 `pf_force` 가 이 거절은 못 건너뛴다 — 두 번 눌러도 같다."""
    iid, alive, live = setup
    live("idle")
    _no_launch(monkeypatch)
    for _ in range(2):
        code, page, loc = issues.handle_session_launch(iid, _form(token="T", pf_force="1"))
        assert code == 409 and loc == "" and "발사 거절" in page


def test_a_busy_session_among_idle_ones_hides_the_stop_button(conn, alive, monkeypatch):
    """하나라도 일하는 중이면 아무도 정지 대상이 아니다 — 세션마다 한 줄은 그대로 보인다."""
    iid = tracker.create(conn, "판", size="M")
    _add_live(conn, alive, iid, SID_A, 11, status="idle")
    _add_live(conn, alive, iid, SID_B, 12, status="busy")
    monkeypatch.setattr(dispatch, "stop_session",
                        lambda bg: pytest.fail("하나라도 일하는 중이면 아무도 멈추지 않는다"))
    _no_launch(monkeypatch)
    ok, why = issues._stop_for_manual(conn, iid)
    assert not ok and "aaaaaaaa(쉬는 중)" in why and "bbbbbbbb(일하는 중)" in why
    for extra in ({}, {"stop_first": "1"}):
        code, page, loc = issues.handle_session_launch(iid, _form(token="T", **extra))
        assert loc == "" and "stop_first" not in page
        assert "aaaaaaaa — 쉬는 중" in page and "bbbbbbbb — 일하는 중" in page


def test_registry_failure_page_launches_nothing(setup, monkeypatch, tmp_path):
    iid, alive, live = setup
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))  # 폴더 아님 = 못 읽음(없음은 빈 목록, #20089)
    _no_launch(monkeypatch, "조회 실패면 띄우지 않는다")
    code, page, loc = issues.handle_session_launch(iid, _form(token="T", pf_force="1"))
    assert loc == "" and "레지스트리" in page and "stop_first" not in page
    assert "세션 목록을 못 읽었다 — 아무것도 띄우지 않았다" in page
    assert "#sessionchat" not in page


def test_lease_page_has_no_buttons_and_stop_first_stops_nobody(setup, conn, monkeypatch):
    """인계 잠금 중에는 거절 사유가 산 세션이 아니라 잠금이다 — 단추가 없고 정지도 안 부른다."""
    iid, alive, live = setup
    live("idle")
    tracker.lease_add(conn, iid, "continue", "aaaaaaaa", "bbbbbbbb")
    monkeypatch.setattr(dispatch, "stop_session",
                        lambda bg: pytest.fail("인계 중에는 아무도 멈추지 않는다"))
    _no_launch(monkeypatch, "인계 중에는 띄우지 않는다")
    for extra in ({}, {"stop_first": "1"}):
        code, page, loc = issues.handle_session_launch(iid, _form(token="T", pf_force="1", **extra))
        assert loc == "" and "인계 중" in page
        assert "stop_first" not in page and "#sessionchat" not in page


def test_guard_page_never_offers_the_stop_under_a_lease(setup, conn):
    """`check_start` 는 잠금이 열려 있으면 산 세션을 싣지 않지만, 렌더러는 그 가정에 기대지 않는다 —
    잠금과 쉬는 세션이 같이 와도 정지 단추는 없고 말 걸기만 남는다."""
    iid, alive, live = setup
    lease = {"old_bg": "aaaaaaaa", "new_bg": "bbbbbbbb"}
    live_rows = ({"bg": "aaaaaaaa", "sid": SID_A, "status": "idle", "busy": False},)
    v = sessguard.Verdict(False, "인계 중(옛 세대 aaaaaaaa 정지 확인 전)", live=live_rows, lease=lease)
    page = issues._guard_page(iid, tracker.get(conn, iid), _form(token="T"), v)
    assert "aaaaaaaa — 쉬는 중" in page and f'href="/issues/{iid}/talk"' in page
    assert "stop_first" not in page


def test_stop_form_resubmits_the_launch_form_but_not_pf_force(setup):
    iid, alive, live = setup
    live("idle")
    form = _form(token="T", prompt="내 프롬프트", prompt_base="ab" * 32, mode="design", model="sonnet",
                 effort="high",
                 perm_mode="plan", skip_perms="1", auto_next="1", notify="1", ctx_max="55",
                 back="/issues?state=open", pf_force="1", pc="-", prompt_raw="1", to_places="1")
    assert set(issues._LAUNCH_FORM_KEYS) <= set(form)     # 키가 늘면 이 입력도 늘려야 한다
    code, page, loc = issues.handle_session_launch(iid, form)
    assert f'action="/issues/{iid}/session"' in page
    assert 'name="token" value="T"' in page
    for k in issues._LAUNCH_FORM_KEYS:
        assert f'name="{k}" value="{ui.esc(form[k][0])}"' in page, k
    assert 'name="pf_force"' not in page         # 프리플라이트는 정지 뒤 한 번 더 탄다


def test_guard_page_follows_the_origin_of_the_door(setup):
    """인박스 문의 발사도 같은 가드를 지난다 — 재제출 주소·돌아갈 곳·제목 명사는 그 문의 것이다."""
    iid, alive, live = setup
    live("idle")
    origin = (f"/inbox/{iid}/launch", f"/inbox/{iid}", "이 조각으로 돌아가기", "/inbox", "조각")
    code, page, loc = issues.handle_session_launch(iid, _form(token="T"), preflight_origin=origin)
    assert loc == "" and f"조각 #{iid} 발사 거절" in page
    assert f'action="/inbox/{iid}/launch"' in page and f'href="/inbox/{iid}"' in page
    assert "이 조각으로 돌아가기" in page
    assert f'action="/issues/{iid}/session"' not in page


def test_guard_page_escapes_the_session_id(conn, alive):
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "lbl", SID_A, "<i>x</i>")     # 레지스트리에는 sessionId 로 이어진다
    write_session(sessguard.root(), SID_A, pid=11)
    alive[11] = "100"
    code, page, loc = issues.handle_session_launch(iid, _form(token="T"))
    assert loc == "" and "&lt;i&gt;x&lt;/i&gt;" in page and "<i>x</i>" not in page


def test_guard_page_tolerates_a_clean_verdict_with_a_note(setup, conn):
    """정지가 실패한 사이 그 세션이 사라지면 재본 판정은 통과다 — 사유 한 줄과 돌아가기만 낸다."""
    iid, alive, live = setup
    page = issues._guard_page(iid, tracker.get(conn, iid), _form(token="T"), sessguard.Verdict(True),
                              note="aaaaaaaa 을 멈추지 못했다 — 15초 안에 프로세스가 안 사라졌다")
    assert "aaaaaaaa 을 멈추지 못했다" in page and "stop_first" not in page
    assert f'href="/issues/{iid}"' in page


def test_guard_runs_before_the_preflight(setup, monkeypatch):
    """산 세션과 프리플라이트 실패가 겹치면 거절 화면이 먼저다 — 프리플라이트 화면은 없다."""
    iid, alive, live = setup
    live("idle")
    monkeypatch.setattr(preflight, "check_body", lambda b: PF_FAIL)
    _no_launch(monkeypatch)
    code, page, loc = issues.handle_session_launch(iid, _form(token="T"))
    assert loc == "" and "발사 거절" in page and "도달성 검사 실패" not in page


def test_preflight_no_longer_carries_the_live_card(setup, conn):
    """산 세션 경고는 가드 화면으로 옮겼다 — 프리플라이트는 그 카드도 `agents` 인자도 갖지 않는다.
    레지스트리에 산 세션이 있어 가드는 거절인데 프리플라이트는 조용하다. 변경 전에도 통과하는 단언은
    아무것도 안 잰다 — 서명과 두 쪽의 갈림을 함께 잰다."""
    iid, alive, live = setup
    live("idle")
    assert "agents" not in inspect.signature(issues._preflight_page).parameters
    assert not sessguard.check_start(conn, iid).ok
    assert issues._preflight_page(iid, tracker.get(conn, iid), _form(token="T")) == ""


# ── 「멈추고 다시 띄우기」 ─────────────────────────────────────────────

def test_stop_first_stops_then_launches(setup, conn, monkeypatch):
    iid, alive, live = setup
    live("idle")
    events = []

    def stop(bg):
        events.append(("stop", bg))
        alive.pop(11, None)
        return True, "stopped"
    monkeypatch.setattr(dispatch, "stop_session", stop)
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: events.append("launch") or ("nm", 0, "backgrounded · def45678"))
    code, page, loc = issues.handle_session_launch(
        iid, _form(token="T", stop_first="1", pf_force="1"))
    assert events == [("stop", "aaaaaaaa"), "launch"]
    assert loc.startswith(f"/issues/{iid}")
    logs = _stop_logs(conn, iid)
    assert len(logs) == 1 and logs[0].startswith("[정지 후 발사] 사람이 「정지 후 발사」 — aaaaaaaa")


def test_stop_first_refuses_a_busy_session(setup, conn, monkeypatch):
    iid, alive, live = setup
    live("busy")
    monkeypatch.setattr(dispatch, "stop_session",
                        lambda bg: pytest.fail("일하는 세션은 멈추지 않는다"))
    _no_launch(monkeypatch, "일하는 세션 위로는 띄우지 않는다")
    code, page, loc = issues.handle_session_launch(iid, _form(token="T", stop_first="1"))
    assert loc == "" and "일하는 중" in page and "stop_first" not in page
    assert _stop_logs(conn, iid) == []


def test_stop_first_stops_a_session_the_human_launched_too(conn, alive, monkeypatch):
    """사람이 화면에서 누른 정지라 관제소가 띄운 세션인지는 묻지 않는다 — 자동 발사의
    `clear_for_launch` 는 관제소 세션만 정지한다."""
    iid = tracker.create(conn, "손으로 띄운 판", size="M")
    _add_live(conn, alive, iid, SID_A, 11, origin="attach")
    assert "aaaaaaaa" not in tracker.owned_bg_ids(conn)
    stop = _Stopper(alive, {"aaaaaaaa": 11})
    monkeypatch.setattr(dispatch, "stop_session", stop)
    code, page, loc = issues.handle_session_launch(
        iid, _form(token="T", stop_first="1", pf_force="1"))
    assert stop.calls == ["aaaaaaaa"] and loc.startswith(f"/issues/{iid}")


def test_stop_first_stops_every_idle_session_and_logs_them_once(conn, alive, monkeypatch):
    iid = tracker.create(conn, "판", size="M")
    _add_live(conn, alive, iid, SID_A, 11)
    _add_live(conn, alive, iid, SID_B, 12)
    stop = _Stopper(alive, {"aaaaaaaa": 11, "bbbbbbbb": 12})
    monkeypatch.setattr(dispatch, "stop_session", stop)
    assert issues._stop_for_manual(conn, iid) == (True, "")
    assert sorted(stop.calls) == ["aaaaaaaa", "bbbbbbbb"]
    logs = _stop_logs(conn, iid)
    assert len(logs) == 1 and "aaaaaaaa" in logs[0] and "bbbbbbbb" in logs[0]


def test_stop_first_without_a_live_session_just_launches(conn, alive, monkeypatch):
    """화면을 연 뒤 세션이 사라졌다면(낡은 탭) 멈출 것이 없다 — 정지를 안 부르고 로그도 안 남기고 발사로 간다."""
    iid = tracker.create(conn, "판", size="M")
    monkeypatch.setattr(dispatch, "stop_session",
                        lambda bg: pytest.fail("멈출 세션이 없다"))
    code, page, loc = issues.handle_session_launch(
        iid, _form(token="T", stop_first="1", pf_force="1"))
    assert loc.startswith(f"/issues/{iid}")
    assert _stop_logs(conn, iid) == []


def test_stop_first_refuses_when_a_session_matched_only_by_sid_outlives_the_stop(conn, alive, monkeypatch):
    """`stop_confirm` 은 bg id 로만 사라졌는지 본다 — DB 의 bg id 와 레지스트리 jobId 가 어긋나 sessionId
    로만 이어진 산 세션은 정지 확인이 통과해도 살아 있다. 정지 뒤 같은 인자로 가드를 한 번 더 재서
    아직 거절이면 발사하지 않고 거절 화면을 낸다(`clear_for_launch` 와 같은 빈틈)."""
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "lbl", SID_A, "zzzzzzzz")    # DB 의 bg id 는 zzzzzzzz, 레지스트리 jobId 는 aaaaaaaa
    write_session(sessguard.root(), SID_A, pid=11)               # sessionId 로만 이어진 쉬는 세션 — 정지 뒤에도 산다
    write_session(sessguard.root(), SID_Z, pid=12)               # jobId 가 zzzzzzzz — `claude stop zzzzzzzz` 가 죽이는 쪽
    alive[11] = alive[12] = "100"
    stop = _Stopper(alive, {"zzzzzzzz": 12})                     # 정지는 성공을 말하고 그 pid 는 사라진다
    monkeypatch.setattr(dispatch, "stop_session", stop)
    _no_launch(monkeypatch, "정지 뒤에도 산 세션이 있으면 띄우지 않는다")
    code, page, loc = issues.handle_session_launch(
        iid, _form(token="T", stop_first="1", pf_force="1"))
    assert loc == "" and stop.calls == ["zzzzzzzz"]
    assert "이 이슈에 산 세션이 있다" in page and "zzzzzzzz — 쉬는 중" in page
    # 정지가 안 먹었다는 경고(정지 뒤 재본 판정의 사유)가 맨 위에 얹힌다 — 「zzzzzzzz(쉬는 중)」 꼴은
    # 판정 사유에만 있고 카드의 세션 줄(「zzzzzzzz — 쉬는 중」)에는 없다
    assert "멈추고 다시 띄우지 못했다" in page and "zzzzzzzz(쉬는 중)" in page
    assert _stop_logs(conn, iid) == []           # 거절인데 「정지 후 발사」를 남기지 않는다


def test_stop_for_manual_hands_the_wait_arguments_to_stop_confirm(setup, conn, monkeypatch):
    """`wait_s`·`sleep`·`clock` 은 `stop_confirm` 으로 그대로 넘어간다 — 정지가 안 먹는 시나리오도
    실제로 자지 않는다."""
    iid, alive, live = setup
    live("idle")
    stop = _Stopper(alive, {"aaaaaaaa": 11}, kill=False)    # 정지는 성공을 말하지만 프로세스가 안 사라진다
    monkeypatch.setattr(dispatch, "stop_session", stop)
    slept = []
    ok, why = issues._stop_for_manual(conn, iid, wait_s=10, sleep=slept.append, clock=_ticking_clock())
    assert not ok and why == "aaaaaaaa 을 멈추지 못했다 — 10초 안에 프로세스가 안 사라졌다"
    assert slept == [0.5] and _stop_logs(conn, iid) == []


def test_stop_first_failure_page_names_the_session_and_the_reason(setup, conn, monkeypatch):
    """정지가 안 먹으면 발사하지 않고, 거절 화면 맨 위에 어느 세션이 왜 안 멈췄는지 낸다. 그 세션은
    아직 산 쉬는 세션이라 다시 눌러 볼 수 있다."""
    iid, alive, live = setup
    live("idle")
    monkeypatch.setattr(sessguard, "STOP_WAIT_S", 0)         # 기다리지 않는다 — 실제로 자지 않는다
    stop = _Stopper(alive, {"aaaaaaaa": 11}, kill=False)
    monkeypatch.setattr(dispatch, "stop_session", stop)
    _no_launch(monkeypatch, "정지가 안 먹으면 띄우지 않는다")
    code, page, loc = issues.handle_session_launch(
        iid, _form(token="T", stop_first="1", pf_force="1"))
    assert code == 409 and loc == "" and stop.calls == ["aaaaaaaa"]
    assert "aaaaaaaa 을 멈추지 못했다" in page and "0초 안에 프로세스가 안 사라졌다" in page
    assert 'name="stop_first" value="1"' in page
    assert _stop_logs(conn, iid) == []


def test_stop_first_never_skips_the_handlers_own_guard(setup, monkeypatch):
    """`stop_first=1` 은 정지 단추가 싣는 값일 뿐 거절을 푸는 열쇠가 아니다 — 손으로 만든 제출이나
    정지 쪽 판정이 틀려도(여기선 「멈췄다」고 거짓으로 답하는 대역) 발사 앞의 가드가 산 세션을 다시
    재서 막는다. 두 겹이다: 정지 함수의 판정과 핸들러 자신의 `check_start`."""
    iid, alive, live = setup
    live("idle")
    monkeypatch.setattr(issues, "_stop_for_manual", lambda conn, iid, **kw: (True, ""))
    _no_launch(monkeypatch, "산 세션이 남았으면 stop_first 로도 못 지나간다")
    code, page, loc = issues.handle_session_launch(
        iid, _form(token="T", stop_first="1", pf_force="1"))
    assert code == 409 and loc == "" and "aaaaaaaa — 쉬는 중" in page


def test_a_failed_stop_never_launches_even_if_the_session_just_vanished(setup, monkeypatch):
    """정지가 실패했다고 답하면 그 요청에서는 발사하지 않는다 — 실패 직후 세션이 사라져 가드가 통과로
    재어져도 마찬가지다. 사람이 누른 것은 「멈추고 다시 띄우기」이고, 정지 단계가 틀어졌으면 사유를 보이고
    멈춘다(그 세션이 사라졌으면 이슈 상세 머리 줄에서 다시 띄우면 된다)."""
    iid, alive, live = setup                      # 레지스트리에 산 세션이 없다 — 가드는 통과다
    monkeypatch.setattr(issues, "_stop_for_manual",
                        lambda conn, iid, **kw: (False, "aaaaaaaa 을 멈추지 못했다 — 15초 안에 프로세스가 안 사라졌다"))
    _no_launch(monkeypatch, "정지가 실패한 요청은 발사하지 않는다")
    code, page, loc = issues.handle_session_launch(iid, _form(token="T", stop_first="1", pf_force="1"))
    assert code == 409 and loc == ""
    assert "aaaaaaaa 을 멈추지 못했다 — 15초 안에 프로세스가 안 사라졌다" in page
    assert "stop_first" not in page


def test_stop_first_then_the_preflight_still_runs(setup, conn, monkeypatch):
    """정지 단추는 `pf_force` 를 싣지 않는다 — 정지는 하되 프리플라이트가 막으면 발사하지 않고 그 화면을
    낸다. 그 화면의 「그래도 띄우기」에는 `stop_first` 가 없다(정지는 이미 했다)."""
    iid, alive, live = setup
    live("idle")
    monkeypatch.setattr(preflight, "check_body", lambda b: PF_FAIL)
    stop = _Stopper(alive, {"aaaaaaaa": 11})
    monkeypatch.setattr(dispatch, "stop_session", stop)
    _no_launch(monkeypatch, "프리플라이트 화면에서 멈춰야 한다")
    code, page, loc = issues.handle_session_launch(iid, _form(token="T", stop_first="1"))
    assert loc == "" and stop.calls == ["aaaaaaaa"]
    assert "도달성 검사 실패" in page and 'name="pf_force" value="1"' in page
    assert "stop_first" not in page


def test_a_failing_log_write_does_not_turn_a_done_stop_into_a_failure(conn, alive, monkeypatch):
    """정지가 끝난 뒤의 흔적 로그가 터져도(락) 정지는 사실이다 — 바깥 `_db_fail` 의 「아무것도 안 바뀌었다」로
    접으면 거짓말이 된다."""
    iid = tracker.create(conn, "판", size="M")
    _add_live(conn, alive, iid, SID_A, 11)
    monkeypatch.setattr(dispatch, "stop_session", _Stopper(alive, {"aaaaaaaa": 11}))

    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "add_log", boom)
    assert issues._stop_for_manual(conn, iid) == (True, "")


# ── 한 번 누름(이슈 #1487) — 같은 가드, 거절은 머리 줄로 ─────────────────────

def test_quick_stop_first_with_a_survivor_goes_back_as_live(conn, alive, monkeypatch):
    """`sessionId` 로만 이어진 산 세션이 정지 뒤에도 살아 있으면(위 시험과 같은 빈틈) 한 번 누름은 화면 대신
    머리 줄로 간다(`look=live`) — 띄우지 않고 「정지 후 발사」 로그도 안 남긴다."""
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "lbl", SID_A, "zzzzzzzz")
    write_session(sessguard.root(), SID_A, pid=11)
    write_session(sessguard.root(), SID_Z, pid=12)
    alive[11] = alive[12] = "100"
    monkeypatch.setattr(dispatch, "stop_session", _Stopper(alive, {"zzzzzzzz": 12}))
    _no_launch(monkeypatch, "정지 뒤에도 산 세션이 있으면 띄우지 않는다")
    code, page, loc = issues.handle_session_launch(iid, _form(token="T", quick="1", stop_first="1", pf_force="1"))
    assert (code, page, loc) == (409, "", f"/issues/{iid}?look=live#launch")
    assert _stop_logs(conn, iid) == []


def test_quick_guard_never_skipped_by_pf_force(setup, monkeypatch):
    """`pf_force` 는 경고만 건너뛴다 — 한 번 누름에서도 산 세션 가드는 그대로다."""
    iid, alive, live = setup
    live("idle")
    _no_launch(monkeypatch)
    _c, _p, loc = issues.handle_session_launch(iid, _form(token="T", quick="1", pf_force="1"))
    assert loc == f"/issues/{iid}?look=live#launch"
