"""#914 Task 3 — 발사 함수 하나(spec 4.3)와 판정 칸 「클로드」(spec 4.6). 최종 리뷰 I-1 — 발사 앞 선점과
예외 줄 도우미(`launch_exception_line`). 최종 리뷰 FR6 — 선점 뒤 예외의 되돌림. 재리뷰 2 I-1(FR9·FR11) — 비발사
줄 뒤 표식 쓰기의 예외와 그 반대 면. #20018 — 실패한 이슈는 보류가 아니라 열림 + `hold:no-launch` 다."""
import sqlite3
import subprocess
import threading

import pytest

import batch
import coord
import delegate_view
import dispatch
import issues
import launchgate
import preflight
import sessguard
import steward
import tracker
from helpers import new_issue, open_round


@pytest.fixture(autouse=True)
def _clean_src():
    tracker.clear_src()
    yield
    tracker.clear_src()


def _ready(conn, title="승인됨", **kw):
    """사람이 판정 칸에서 「클로드」를 누른 이슈(web 출처라 담당이 확정된다)."""
    tracker.set_src("web", "판정 칸")
    try:
        return tracker.create(conn, title, size="S", owner="claude", **kw)
    finally:
        tracker.clear_src()


def _face(conn, iid):
    """(상태, 담당, 「사람이 띄울 판」 표식이 섰나)."""
    row = tracker.get(conn, iid)
    return row["state"], row["owner"], tracker.NO_LAUNCH_TAG in (row["tags"] or "").split(",")


@pytest.fixture
def launches(monkeypatch):
    """`_auto_launch` 를 기록 스텁으로, 살아 있는 세션 수를 0 으로 바꾼다."""
    calls = []

    def fake(conn, iid, last, auto_next=True, why="", skip_perms_override=None, **kw):
        calls.append((iid, last, auto_next, why, skip_perms_override))
        return f"launched · deadbeef ({why})"
    monkeypatch.setattr(issues, "_auto_launch", fake)
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    return calls


def test_cap_zero_launches_nothing(conn, launches):
    tracker.setting_set(conn, "launch.queue_cap", "0")
    iid = _ready(conn)
    assert issues.launch_ready_now(conn, iid, "t") == "대기 — 자동 발사 꺼짐(동시 상한 0)"
    assert launches == []


def test_an_unapproved_issue_waits(conn, launches):
    tracker.set_src("web", "t")
    iid = tracker.create(conn, "미판정", size="S")
    tracker.clear_src()
    assert issues.launch_ready_now(conn, iid, "t") == "대기 — 승인 전"
    assert launches == []


def test_a_running_issue_waits_without_launching_twice(conn, launches):
    iid = _ready(conn)
    tracker.update(conn, iid, state="doing")
    assert issues.launch_ready_now(conn, iid, "t") == "대기 — 상태 doing"
    assert launches == []


def test_a_fragment_of_a_coordinator_waits(conn, launches):
    """조각은 대기열에 안 든다 — 띄우는 일은 조정자의 몫이다(`coord-launch`)."""
    cid = _ready(conn, "큰 일", tags="조정")
    frag = _ready(conn, "하위 이슈", parent_id=cid)
    assert issues.launch_ready_now(conn, frag, "t") == "대기 — 보관 중이거나 조정 하위 이슈다"
    assert launches == []


def test_a_missing_issue_waits(conn, launches):
    assert issues.launch_ready_now(conn, 987654, "t") == "대기 — 없는 이슈"
    assert launches == []


def test_an_open_dep_waits_with_the_chip_reason(conn, launches):
    dep = _ready(conn, "선행")
    iid = _ready(conn, "후행")
    assert tracker.add_dep(conn, iid, dep) is None
    assert issues.launch_ready_now(conn, iid, "t") == f"대기 — 대기(#{dep} 대기)"
    assert launches == []


def test_no_room_waits(conn, launches, monkeypatch):
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 3)
    iid = _ready(conn)
    assert issues.launch_ready_now(conn, iid, "t") == "대기 — 자리 없음"
    assert launches == []


def test_an_older_ready_issue_keeps_its_turn(conn, launches, monkeypatch):
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 2)  # 상한 3 → 빈 자리 1
    old = _ready(conn, "먼저")
    new = _ready(conn, "나중")
    assert issues.launch_ready_now(conn, new, "t") == "대기 — 순번 2"
    assert launches == []
    assert issues.launch_ready_now(conn, old, "t").startswith("launched")


def test_an_unknown_live_count_waits_without_launching(conn, monkeypatch, _isolate_dispatch_run_claude):
    """`claude agents` 조회가 실패하면 살아 있는 세션 수를 모른다 — 0 으로 읽으면 자리가 늘 상한 전부로 보여 이미 도는
    세션 위에 또 얹는다. 모르면 안 띄우고 상태·로그도 안 건드린다(보류가 아니다 — 조회가 돌아오면 같은 호출이
    뜬다). 판정 칸·관리인 승인·tick 이 모두 이 함수를 지난다."""
    iid = _ready(conn)
    monkeypatch.setattr(issues, "_launch_agents", lambda: None)
    assert (issues.launch_ready_now(conn, iid, "t")
            == "대기 — 살아 있는 세션 수를 모른다(claude agents 조회 실패)")
    assert _isolate_dispatch_run_claude == []
    assert tracker.get(conn, iid)["state"] == "open"
    assert not [e for e in tracker.logs(conn, iid) if e["text"].startswith("[발사 실패]")]
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    assert issues.launch_ready_now(conn, iid, "t").startswith("launched")


def test_the_launch_is_unattended_and_not_a_chain(conn, launches):
    iid = _ready(conn)
    line = issues.launch_ready_now(conn, iid, "정리자 승인 — 근거")
    assert line == "launched · deadbeef (정리자 승인 — 근거)"
    assert launches == [(iid, None, False, "정리자 승인 — 근거", True)]


def test_the_real_launch_path_marks_the_issue_doing(conn, monkeypatch, _isolate_dispatch_run_claude):
    """스텁 없이 실제 `_auto_launch`·`_live_claude_active_count` 로 간다(conftest 가 `dispatch.run_claude` 와
    `agents` 조회만 막는다 — 조회는 성공·산 세션 없음으로 돌려놓는다) — 무인 발사 옵션이 실제 발사 호출에 실리고
    이슈는 진행이 된다."""
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    iid = _ready(conn)
    line = issues.launch_ready_now(conn, iid, "정리자 승인 — 근거")
    assert line.startswith("launched") and "정리자 승인 — 근거" in line
    assert tracker.get(conn, iid)["state"] == "doing"
    sess = tracker.sessions_for(conn, iid)
    assert sess and sess[0]["auto_next"] == 0 and sess[0]["skip_perms"] == 1
    calls = _isolate_dispatch_run_claude
    assert len(calls) == 1 and calls[0][1].get("skip_perms") is True


def test_a_live_count_from_the_caller_skips_the_agents_query(conn, launches, monkeypatch):
    def boom(conn):
        raise AssertionError("살아 있는 세션을 다시 물었다")
    monkeypatch.setattr(issues, "_live_claude_active_count", boom)
    iid = _ready(conn)
    assert issues.launch_ready_now(conn, iid, "t", live=0).startswith("launched")


@pytest.mark.parametrize("line", [
    "launch-failed: rc=1 x — 후속 이슈는 등록됐다, 발사는 관제소에서",
    "launch-blocked: 프리플라이트 실패 — 디스크 (자원 복구 후 발사는 관제소에서)",
    "launch-skipped: 사슬이 12단 — 폭주 백스톱(MAX_AUTO_CHAIN=12), 발사는 관제소에서",
])
def test_a_failed_launch_leaves_the_issue_open_for_a_person(conn, monkeypatch, line):
    """보류는 사람만 세운다(이슈 #20018) — 실패한 이슈는 열림으로 돌아가고 「사람이 띄울 판」 표식이 선다. 표식이 없으면 tick 이
    10분마다 같은 실패를 되풀이한다."""
    tried = []
    monkeypatch.setattr(issues, "_auto_launch", lambda c, i, *a, **k: tried.append(i) or line)
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    iid = _ready(conn)
    assert issues.launch_ready_now(conn, iid, "t") == line
    assert _face(conn, iid) == ("open", "claude", True)
    assert f"[발사 실패] {line} — 사람 차례" in [e["text"] for e in tracker.logs(conn, iid)]
    assert tracker.launch_queue(conn, limit=None) == [] and batch.fill_launch_queue() == (0, "")
    assert tried == [iid]
    assert launchgate.block(conn, tracker.get(conn, iid), by="event") == "사람이 띄울 판이다"


def test_the_mark_goes_on_before_the_claim_is_undone(conn, monkeypatch):
    """거꾸로면 열림·담당 클로드·표식 없음인 틈이 생겨 그 사이 tick 이 같은 이슈를 집는다."""
    iid = _ready(conn)
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: _RC_FAILED)
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    seen, real = [], tracker.update

    def spy(c, i, **kw):
        if kw.get("state") == "open":
            seen.append(_face(c, i))
        return real(c, i, **kw)
    monkeypatch.setattr(tracker, "update", spy)
    issues.launch_ready_now(conn, iid, "t")
    assert seen == [("doing", "claude", True)] and _face(conn, iid) == ("open", "claude", True)


def test_a_failed_launch_does_not_overwrite_a_state_a_person_set_meanwhile(conn, monkeypatch):
    """ssh 발사는 20초까지 걸린다 — 그 사이 사람이 보류하거나 닫았으면 그 손이 이긴다."""
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    for state in ("hold", "done"):
        iid = _ready(conn, state)
        monkeypatch.setattr(issues, "_auto_launch",
                            lambda c, i, *a, _s=state, **k: tracker.update(c, i, state=_s) and _RC_FAILED)
        issues.launch_ready_now(conn, iid, "t")
        assert tracker.get(conn, iid)["state"] == state


def test_a_gate_held_line_undoes_the_claim_without_the_mark(conn, monkeypatch):
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: launchgate.held_line("12-13 예약이다"))
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    iid = _ready(conn)
    assert issues.launch_ready_now(conn, iid, "t") == "대기 — 12-13 예약이다"
    assert _face(conn, iid) == ("open", "claude", False)
    assert not [e for e in tracker.logs(conn, iid) if e["text"].startswith("[발사 실패]")]


@pytest.mark.parametrize("line, held", [
    ("launch-blocked: 1세대 이슈 조정 세션 cccccccc 를 방금 띄웠다 — 아직 레지스트리에 없다", False),
    (f"{coord._VIA_CONSOLE_FAIL}HTTP 403 토큰 불일치", False),
    ("launch-failed: 1세대 이슈 조정 세션 cccccccc 소켓 — 거부", True),
    ("launch-failed: 1세대 이슈 조정 세션 cccccccc 를 못 깨웠다 — 소켓 거부", True),
], ids=["blocked", "console-unreachable", "socket", "wake-failed"])
def test_a_coordinator_issue_is_marked_only_when_the_launch_failed(conn, monkeypatch, line, held):
    """조정 이슈의 일시 결과(`coord.retry_later` — 방금 띄웠다·깨우는 중·인계 중의 `launch-blocked` 와 콘솔에
    못 물어봄)는 알림도 안 내고 다음 호출이 다시 시도하는 몫이다. 표식을 달면 그 재시도가 막히므로 줄만
    돌려주고 상태·로그는 그대로 둔다. 소켓·못 깨웠다 같은 실패는 일반 이슈처럼 「사람이 띄울 판」이 된다."""
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: line)
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    iid = _ready(conn, "큰 일", tags="조정")
    assert issues.launch_ready_now(conn, iid, "t") == line
    assert _face(conn, iid) == ("open", "claude", held)
    logged = [e["text"] for e in tracker.logs(conn, iid) if e["text"].startswith("[발사 실패]")]
    assert logged == ([f"[발사 실패] {line} — 사람 차례"] if held else [])


def test_a_console_that_cannot_be_reached_does_not_hold_a_coordinator_issue(conn, monkeypatch):
    """tick(`batch.service`)은 콘솔 밖이라 조정 이슈를 `coord.call_via_console` 로 부른다 — 콘솔 재시작과 tick 이
    겹쳐도 준비된 조정 이슈를 사람 차례로 넘기지 않는다. 실제 `_auto_launch`·`_coord_launch` 경로이고 conftest 가
    콘솔 호출만 막는다(실패 줄을 돌려준다). `claude agents` 조회는 성공·산 세션 없음으로 돌려놓는다."""
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    iid = _ready(conn, "큰 일", tags="조정")
    line = issues.launch_ready_now(conn, iid, "승인 대기열 자동 발사")
    assert line.startswith(coord._VIA_CONSOLE_FAIL)
    assert tracker.get(conn, iid)["state"] == "open"
    assert not [e for e in tracker.logs(conn, iid) if e["text"].startswith("[발사 실패]")]


@pytest.mark.parametrize("line, want", [
    ("launch-blocked: 이슈 조정 세션 상태를 못 물어봤다 — rc=255", True),
    (f"{coord._VIA_CONSOLE_FAIL}토큰이 없다(/x/token)", True),
    ("launch-failed: 1세대 이슈 조정 세션 cccccccc 소켓 — 거부", False),
    ("launch-failed: 이슈 조정자 호출 실패 — OperationalError: x", False),
    ("launched · cccccccc (1세대 이슈 조정 세션 — 글)", False),
], ids=["blocked", "console-unreachable", "socket", "console-side-error", "launched"])
def test_retry_later_is_only_the_transient_coordinator_results(line, want):
    """호출자가 그냥 다시 부르면 되는 줄만 True 다 — 콘솔이 낸 예외 줄(세션이 이미 떴을 수 있다)·소켓 실패는 사람이 본다."""
    assert coord.retry_later(line) is want


# ── 발사 앞 선점(최종 리뷰 I-1) ──────────────────────────────────────────────
# `_auto_launch` 는 ssh 발사(길면 20초쯤)가 돌아온 뒤에야 진행 전이와 세션 기록을 남기고, 가드
# (`sessguard.clear_for_launch`)는 세션 기록으로 판정한다. 선점이 없으면 첫 발사가 도는 동안 같은 이슈가
# 여전히 열림·담당 클로드·🟢 라 tick·판정 칸 두 번 누름·관리인이 그 이슈를 또 띄웠다(셋 다 재현).

_LOST = "대기 — 그새 다른 발사가 잡았거나 담당·상태가 바뀌었다"


def test_a_tick_during_an_in_flight_launch_does_not_launch_the_same_issue_again(conn, monkeypatch):
    """판정 칸 「클로드」의 발사가 ssh 를 기다리는 동안 10분 tick 이 돈다 — 실제 `launch_ready_now` →
    `_auto_launch` → 가드 경로다. 바꾸는 것은 ssh 가장자리뿐이다: `dispatch.run_claude`(첫 호출 안에서 tick 을
    돌린다)·`dispatch.agents`·`sessguard.registry_rows`(둘 다 지금까지 띄운 세션을 모두 보고하는, 낡지 않은
    레지스트리)·프리플라이트. 발사는 한 번, 세션 기록은 한 줄이다."""
    launched, ticks = [], []

    def registry(read_start=None):
        return [{"sid": f"{bg}-0000-0000", "bg": bg, "pid": 1, "status": "busy", "sock": ""}
                for bg in launched]

    def agents():
        return [{"id": bg, "sid": f"{bg}-0000-0000", "state": "working", "pid": "1"} for bg in launched]

    def run_claude(prompt, seq, **kw):
        bg = f"{len(launched) + 1:08x}"
        launched.append(bg)                        # CLI 는 띄우자마자 레지스트리에 올린다
        if len(launched) == 1:
            ticks.append(batch.fill_launch_queue())   # 콘솔의 ssh 가 도는 동안 tick 이 돈다
        return (seq, 0, f"backgrounded · {bg} · {kw.get('display', '')}")

    monkeypatch.setattr(sessguard, "registry_rows", registry)
    monkeypatch.setattr(dispatch, "agents", agents)
    monkeypatch.setattr(dispatch, "run_claude", run_claude)
    monkeypatch.setattr(preflight, "check_body", lambda body: ([], ""))
    iid = _ready(conn, "판정 대기")
    line = issues.launch_ready_now(conn, iid, "판정 칸 「클로드」")
    assert line == "launched · 00000001 (판정 칸 「클로드」)"
    assert launched == ["00000001"]
    assert ticks == [(0, "")]                      # tick 의 대기열에 그 이슈가 없다 — 이미 진행이다
    assert [s["bg_id"] for s in tracker.sessions_for(conn, iid)] == ["00000001"]
    assert tracker.get(conn, iid)["state"] == "doing"


def test_two_concurrent_gives_launch_one_session(conn, monkeypatch):
    """「맡기기」를 두 번 보냈다(두 탭·브라우저 재전송) — 요청마다 제 스레드·제 연결로 진짜 임시 DB 파일에 들어간다. 첫 요청의
    발사가 ssh 를 기다리는 동안 둘째 요청이 끝까지 돈다. 발사는 한 번이어야 한다(걷은 판정 칸 「클로드」가 선점으로 지키던 것,
    이슈 #20619). 바꾸는 것은 ssh 가장자리뿐이다."""
    calls, first_in_flight, second_done = [], threading.Event(), threading.Event()

    def run_claude(prompt, seq, **kw):
        calls.append(threading.current_thread().name)
        if len(calls) == 1:
            first_in_flight.set()
            second_done.wait(timeout=10)           # ssh 발사가 도는 창
        return (seq, 0, f"backgrounded · cafe{len(calls):04d} · {kw.get('display', '')}")

    monkeypatch.setattr(dispatch, "run_claude", run_claude)
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(sessguard, "registry_rows", lambda read_start=None, broken=None: [])
    monkeypatch.setattr(preflight, "check_body", lambda body: ([], ""))
    tracker.set_src("web", "t")
    iid = tracker.create(conn, "맡길 일", size="S")
    tracker.clear_src()
    codes = {}

    def click(name, wait_for=None, then=None):
        try:
            if wait_for is not None:
                wait_for.wait(timeout=10)
            codes[name] = delegate_view.handle_give(iid, {})[0]
        except Exception as e:                     # noqa: BLE001 — 스레드 예외는 단언으로 드러낸다
            codes[name] = repr(e)
        finally:
            if then is not None:
                then.set()

    t1 = threading.Thread(target=click, args=("click1",), name="click1")
    t2 = threading.Thread(target=click, args=("click2", first_in_flight, second_done), name="click2")
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)
    assert calls == ["click1"], codes
    assert codes["click1"] == 200 and codes["click2"] != 200, codes
    assert tracker.get(conn, iid)["state"] == "doing"


@pytest.fixture
def manual(monkeypatch):
    """사람 손 발사의 ssh 가장자리만 바꾼다. `answer(n)` 이 n 번째 `run_claude` 의 답(예외면 던진다)을 정한다."""
    class Edge:
        calls = []

        @staticmethod
        def answer(n):
            return (0, f"backgrounded · cafe{n:04d} · x")
    edge = Edge()
    edge.calls = []

    def run_claude(prompt, seq, **kw):
        edge.calls.append(kw["issue_id"])
        got = edge.answer(len(edge.calls))
        if isinstance(got, Exception):
            raise got
        return (seq, *got)
    monkeypatch.setattr(dispatch, "run_claude", run_claude)
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(sessguard, "registry_rows", lambda read_start=None, broken=None: [])
    monkeypatch.setattr(preflight, "check_body", lambda body: ([], ""))
    return edge


def _while_in_flight(edge, second):
    """첫 발사가 ssh 를 기다리는 동안 `second()` 를 끝까지 돌린다 → 둘째의 답(같은 스레드, 제 연결)."""
    got, plain = [], edge.answer

    def answer(n):
        if n == 1:
            got.append(second())
        return plain(n)
    edge.answer = answer
    return got


@pytest.mark.parametrize("state", ["open", "doing", "hold", "done"])
@pytest.mark.parametrize("quick", [True, False])
def test_manual_launch_from_the_issue_page_is_claimed_too(conn, manual, state, quick):
    """이슈 화면의 띄우기 — 진행 중인 이슈의 다시 띄우기까지, 겹친 둘째 누름은 409 로 지고 까닭을 말한다."""
    iid = tracker.create(conn, "손으로 띄울 일", size="S")
    tracker.update(conn, iid, state=state)
    form = {"pf_force": ["1"], **({"quick": ["1"]} if quick else {})}
    got = _while_in_flight(manual, lambda: issues.handle_session_launch(iid, form))
    code, _html, loc = issues.handle_session_launch(iid, form)
    assert (code, bool(loc)) == (200, True) and manual.calls == [iid]
    (code2, html2, loc2), = got
    assert code2 == 409
    if quick:
        assert "look=taken" in loc2
    else:
        assert not loc2 and "그 사이 다른 띄우기가 먼저 잡았다" in html2 and "아무것도 띄우지 않았다" in html2
    assert tracker.get(conn, iid)["state"] == "doing" and len(tracker.sessions_for(conn, iid)) == 1
    assert not [r for r in tracker.logs(conn, iid) if issues.LAUNCH_FAIL_HEAD in r["text"]]     # 진 누름은 실패 로그를 안 남긴다


def test_the_tick_does_not_pick_an_issue_a_person_is_launching(conn, manual, monkeypatch):
    """콘솔 밖의 tick 은 콘솔 메모리를 못 본다 — 열린 이슈는 발사가 도는 동안 진행이라 대기열에서 빠진다."""
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    iid = _ready(conn)
    got = _while_in_flight(manual, lambda: issues.launch_ready_now(conn, iid, "tick"))
    assert delegate_view.handle_give(iid, {})[0] == 200
    assert got == ["대기 — 상태 doing"] and manual.calls == [iid]


@pytest.mark.parametrize("bad", [(255, "ssh: connect refused"), (0, "id 없는 출력"),
                                 subprocess.TimeoutExpired("ssh", 20)], ids=["rc", "no-id", "timeout"])
def test_a_failed_manual_launch_releases_the_claim(conn, manual, bad):
    """안 뜬 발사는 상태도 첫 착수 시각도 남기지 않고, 바로 다시 띄울 수 있다."""
    tracker.set_src("web", "t")
    iid = tracker.create(conn, "맡길 일", size="S")
    tracker.clear_src()
    before = tracker.get(conn, iid)
    plain, manual.answer = manual.answer, lambda n: bad
    code, _html, loc = delegate_view.handle_give(iid, {})
    after = tracker.get(conn, iid)
    assert code >= 400 and not loc and manual.calls == [iid]
    assert (after["state"], after["started_at"], after["tags"]) == (before["state"], None, before["tags"])
    manual.answer = plain
    assert delegate_view.handle_give(iid, {})[0] == 200
    assert manual.calls == [iid, iid] and tracker.get(conn, iid)["state"] == "doing"


@pytest.mark.parametrize("state", ["doing", "hold", "done"])
def test_a_failed_relaunch_keeps_the_state_and_can_be_retried(conn, manual, state):
    iid = tracker.create(conn, "다시 띄울 일", size="S")
    tracker.update(conn, iid, state=state)
    plain, manual.answer = manual.answer, lambda n: (255, "ssh 실패")
    form = {"pf_force": ["1"], "quick": ["1"]}
    assert issues.handle_session_launch(iid, form)[0] == 502
    assert tracker.get(conn, iid)["state"] == state
    manual.answer = plain
    assert issues.handle_session_launch(iid, form)[0] == 200
    assert issues.handle_session_launch(iid, form)[0] == 200        # 세션이 끝난 뒤의 다시 띄우기(등록부에 산 세션 없음)
    assert manual.calls == [iid] * 3


def test_a_session_that_came_up_unrecorded_keeps_the_issue_in_progress(conn, manual, monkeypatch):
    """세션은 떴는데 기록만 못 했다 — 열림으로 되돌리면 tick 이 같은 이슈를 또 띄운다."""
    iid = tracker.create(conn, "기록 못 한 일", size="S")

    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "add_session", boom)
    assert issues.handle_session_launch(iid, {"pf_force": ["1"], "quick": ["1"]})[0] == 500
    assert tracker.get(conn, iid)["state"] == "doing" and not issues._LAUNCHING


def test_a_refused_place_releases_the_claim(conn, manual, monkeypatch):
    """발사 앞 거절(띄울 자리 없음)과 뜻밖의 예외 — 이슈는 그대로고 다음 누름이 뜬다."""
    iid = tracker.create(conn, "자리 없는 일", size="S")
    form, real = {"pf_force": ["1"], "quick": ["1"]}, issues._place
    monkeypatch.setattr(issues, "_place", lambda c, i, p, _kind: ("", "", issues.LaunchResult("refuse", code=409, reason="자리 없음")))
    assert issues.handle_session_launch(iid, form)[0] == 409
    monkeypatch.setattr(issues, "_place", lambda c, i, p, _kind: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        issues.handle_session_launch(iid, form)
    assert tracker.get(conn, iid)["state"] == "open" and not issues._LAUNCHING
    monkeypatch.setattr(issues, "_place", real)
    assert issues.handle_session_launch(iid, form)[0] == 200


def test_a_lost_claim_does_not_stop_the_tick(conn, monkeypatch):
    """선점을 놓친 줄은 보류가 아니다 — 「대기 — 그새 다른 발사가 잡았거나 담당·상태가 바뀌었다」는 `launch-` 로
    시작하지 않아 tick 이 멈추지 않고 같은 tick 의 다음 🟢 를 띄운다. 대기열 검사와 선점 사이에 다른 발사(제 연결)가 같은 선점을 먼저
    해낸 순간을 만든다 — 진 쪽은 아무것도 안 바꾸고 보류·`[발사 실패]` 도 없다."""
    first, second = _ready(conn, "먼저"), _ready(conn, "다음")
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    sent = []

    def fake(c, iid, last, auto_next=True, why="", skip_perms_override=None, **kw):
        sent.append(iid)
        return f"launched · deadbeef ({why})"
    monkeypatch.setattr(issues, "_auto_launch", fake)
    real_update = tracker.update

    def other_launcher_claims_first(c, iid, **kw):
        if iid == first and kw.get("expect"):
            other = tracker.connect()
            try:
                assert real_update(other, iid, state="doing",
                                   expect={"state": "open", "owner": "claude"}) is True
            finally:
                other.close()
        return real_update(c, iid, **kw)
    monkeypatch.setattr(tracker, "update", other_launcher_claims_first)
    n, msg = batch.fill_launch_queue()
    assert (n, msg) == (1, f"#{first} {_LOST} · "
                           f"#{second} launched · deadbeef (승인 대기열 자동 발사)")
    assert sent == [second]
    assert tracker.get(conn, first)["state"] == "doing"            # 먼저 잡은 쪽의 것
    assert not [e for e in tracker.logs(conn, first) if e["text"].startswith("[발사 실패]")]


def test_a_human_who_takes_the_issue_after_the_queue_read_keeps_it(conn, monkeypatch):
    """tick 이 대기열을 읽은 뒤 선점 바로 앞에서 사람이 담당을 「내가」로 바꿨다(편집 폼·낡은 판정 탭) — 선점의
    조건에 담당 클로드가 들어 있어 그 이슈는 안 띄운다. 이슈는 사람 것 그대로(담당 me·열림·착수 시각 없음)이고
    보류·`[발사 실패]` 도 없다. tick 은 멈추지 않고 같은 tick 의 다음 🟢 를 띄운다(리뷰 M2)."""
    first, second = _ready(conn, "승인됨 — 사람이 가져간다"), _ready(conn, "승인됨 — 다음")
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    sent = []

    def fake(c, iid, last, auto_next=True, why="", skip_perms_override=None, **kw):
        sent.append(iid)
        return f"launched · deadbeef ({why})"
    monkeypatch.setattr(issues, "_auto_launch", fake)
    real_update = tracker.update

    def human_takes_it_first(c, iid, **kw):
        if iid == first and kw.get("expect"):
            other = tracker.connect()
            tracker.set_src("web", f"POST /issues/{iid}")
            try:
                assert real_update(other, iid, owner="me") is True
            finally:
                tracker.clear_src()
                other.close()
        return real_update(c, iid, **kw)
    monkeypatch.setattr(tracker, "update", human_takes_it_first)
    n, msg = batch.fill_launch_queue()
    assert (n, msg) == (1, f"#{first} {_LOST} · "
                           f"#{second} launched · deadbeef (승인 대기열 자동 발사)")
    assert sent == [second]
    row = tracker.get(conn, first)
    assert (row["owner"], row["state"], row["started_at"]) == ("me", "open", None)
    assert not [e for e in tracker.logs(conn, first) if e["text"].startswith("[발사 실패]")]


def test_a_coordinator_issue_is_never_claimed_but_a_plain_issue_is(conn, monkeypatch):
    """조정 이슈는 선점하지 않는다 — 발사 함수가 부르는 순간에도 열림이고, 일시 줄(`coord.retry_later`)이면 열림
    그대로 다음 호출 몫이다(착수 시각도 안 박힌다). 일반 이슈는 발사 바로 앞에서 진행으로 선점된다 — 발사 함수가
    보는 상태가 이미 doing 이고 첫 착수 시각이 박혀 있다."""
    coordinator = _ready(conn, "큰 일", tags="조정")
    plain = _ready(conn, "일반")
    seen = {}

    def fake(c, iid, last, auto_next=True, why="", skip_perms_override=None, **kw):
        row = tracker.get(c, iid)
        seen[iid] = (row["state"], bool(row["started_at"]))
        if iid == coordinator:
            return "launch-blocked: 1세대 이슈 조정 세션 cccccccc 를 방금 띄웠다 — 아직 레지스트리에 없다"
        return f"launched · deadbeef ({why})"
    monkeypatch.setattr(issues, "_auto_launch", fake)
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    assert issues.launch_ready_now(conn, coordinator, "t").startswith("launch-blocked")
    assert issues.launch_ready_now(conn, plain, "t").startswith("launched")
    assert seen == {coordinator: ("open", False), plain: ("doing", True)}
    row = tracker.get(conn, coordinator)
    assert row["state"] == "open" and row["started_at"] is None
    assert not [e for e in tracker.logs(conn, coordinator) if e["text"].startswith("[발사 실패]")]


def test_a_failed_launch_after_the_claim_keeps_the_attempt_as_its_start(conn, monkeypatch):
    """선점 뒤 발사가 실패하면 진행에서 열림으로 돌아간다(사람 차례). 알려진 부수효과 — 첫 착수 시각은 이 시도
    시각으로 남는다(선점이 진행 전이다)."""
    line = "launch-failed: rc=1 x — 후속 이슈는 등록됐다, 발사는 관제소에서"
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: line)
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    iid = _ready(conn)
    assert issues.launch_ready_now(conn, iid, "t") == line
    row = tracker.get(conn, iid)
    assert row["state"] == "open" and row["started_at"]


@pytest.mark.parametrize("old_rows", [0, 1], ids=["first-attempt", "old-session-row"])
def test_an_exception_before_the_spawn_returns_the_issue_to_the_queue(
        conn, monkeypatch, _isolate_dispatch_run_claude, old_rows):
    """선점 뒤 세션을 띄우기 전에 난 예외면(가드가 쓰는 `[정지 후 발사]` 로그가 잠금에 걸린 경우 등) 선점을 열림으로
    되돌리고 원래 예외를 올린다(최종 리뷰 FR6) — 실제 `_auto_launch` 경로다. 실패한 시도의 반쪽 쓰기도 되돌아가고,
    tick 의 줄은 대기열에 남는다고 말하며, 다음 tick 이 그 이슈를 한 번 띄운다(선점 전의 자가 치유). 옛 회차의
    세션 행이 있는 이슈도 같다 — 되돌림은 「행이 있나」가 아니라 이번 시도 전후의 행 수로 잰다(리뷰 M3)."""
    iid = _ready(conn)
    for n in range(old_rows):
        tracker.add_session(conn, iid, "옛 회차", bg_id=f"beef000{n}")
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    guarded = []

    def locked_then_clear(c, i, caller="", **kw):
        guarded.append(i)
        if len(guarded) == 1:                      # 첫 시도 — 로그 쓰기를 연 뒤 잠금에 걸린다
            c.execute("INSERT INTO issue_log(issue_id,at,text) VALUES(?,?,?)",
                      (i, "x", "[정지 후 발사] 반쪽"))
            raise sqlite3.OperationalError("database is locked")
        return True, ""
    monkeypatch.setattr(sessguard, "clear_for_launch", locked_then_clear)
    want = f"[발사 시도 예외] OperationalError: database is locked — {_QUEUED}"
    assert batch.fill_launch_queue() == (0, f"#{iid} {want}")
    row = tracker.get(conn, iid)
    assert (row["state"], row["owner"]) == ("open", "claude")
    assert row["started_at"]                       # 선점이 박은 시도 시각은 남는다(알려진 부수효과)
    texts = [e["text"] for e in tracker.logs(conn, iid)]
    assert want in texts and "[정지 후 발사] 반쪽" not in texts
    assert _isolate_dispatch_run_claude == []
    assert iid in [r["id"] for r in tracker.launch_queue(conn, limit=None)]
    assert batch.fill_launch_queue() == (1, f"#{iid} launched · deadbeef (승인 대기열 자동 발사)")
    assert guarded == [iid, iid] and len(_isolate_dispatch_run_claude) == 1
    assert tracker.get(conn, iid)["state"] == "doing"
    assert len(tracker.sessions_for(conn, iid)) == old_rows + 1


def test_an_exception_after_the_session_row_leaves_the_issue_doing_and_the_next_tick_skips_it(
        conn, monkeypatch):
    """이번 시도가 세션 행을 남긴 뒤에 난 예외면 세션이 떴다 — 진행으로 둔다(되돌리면 다음 tick 이 같은 이슈를 또
    띄운다). 줄은 지금 상태를 그대로 적고(대기열에 남는다고 말하지 않는다), 다음 tick 은 그 이슈를 안 띄운다."""
    iid = _ready(conn)
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    sent = []

    def recorded_then_boom(c, i, last, **kw):
        sent.append(i)
        tracker.add_session(c, i, "t", bg_id="cafe0001", auto=True)
        raise RuntimeError("기록 뒤")
    monkeypatch.setattr(issues, "_auto_launch", recorded_then_boom)
    want = "[발사 시도 예외] RuntimeError: 기록 뒤 — 지금 상태 doing · 담당 claude · 세션 기록 1건"
    assert batch.fill_launch_queue() == (0, f"#{iid} {want}")
    row = tracker.get(conn, iid)
    assert (row["state"], row["owner"]) == ("doing", "claude")
    assert want in [e["text"] for e in tracker.logs(conn, iid)]
    assert batch.fill_launch_queue() == (0, "")
    assert sent == [iid]


def test_a_failed_revert_leaves_the_issue_doing_and_the_original_exception_goes_up(conn, monkeypatch):
    """되돌림 단계의 sqlite 오류는 삼킨다 — 호출자는 원래 예외(같은 객체)를 받고, 연결에 열린 트랜잭션이 남지 않는다
    (tick 은 같은 연결로 다음 이슈를 선점한다). 되돌리지 못한 이슈는 진행으로 남고 줄은 세션을 확인하라고 한다."""
    iid = _ready(conn)
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    original = RuntimeError("발사 전")

    def boom(c, i, last, **kw):
        raise original
    monkeypatch.setattr(issues, "_auto_launch", boom)
    real_update = tracker.update

    def revert_locked(c, i, **kw):
        if kw.get("state") == "open":              # 되돌림 — 쓰기를 연 뒤 잠금에 걸린다
            c.execute("UPDATE issue SET updated=updated WHERE id=?", (i,))
            raise sqlite3.OperationalError("database is locked")
        return real_update(c, i, **kw)
    monkeypatch.setattr(tracker, "update", revert_locked)
    with pytest.raises(RuntimeError) as got:
        issues.launch_ready_now(conn, iid, "t")
    assert got.value is original and not conn.in_transaction
    assert tracker.get(conn, iid)["state"] == "doing"
    assert (issues.launch_exception_line(conn, iid, original)
            == f"[발사 시도 예외] RuntimeError: 발사 전 — {_CLAIMED}")


# ── 비발사 줄 뒤 표식·되돌림 쓰기의 예외(재리뷰 2 I-1 — 최종 리뷰 FR9·FR11) ─────

_RC_FAILED = "launch-failed: rc=255 ssh: connect to host tower port 22 — 후속 이슈는 등록됐다, 발사는 관제소에서"


def _mark_write_locked(monkeypatch):
    """표식 쓰기(`add_issue_tag(hold:no-launch)`)가 쓰기를 연 뒤 잠금에 걸리게 한다. 선점·되돌림 쓰기는 그대로 간다."""
    real = tracker.add_issue_tag

    def mark_locked(c, i, tag):
        if tag == tracker.NO_LAUNCH_TAG:
            c.execute("UPDATE issue SET updated=updated WHERE id=?", (i,))
            raise sqlite3.OperationalError("database is locked")
        return real(c, i, tag)
    monkeypatch.setattr(tracker, "add_issue_tag", mark_locked)


def _failed_then_launched(monkeypatch, line):
    """첫 시도는 `line` 으로 실패하고 다음 시도는 뜨는 `_auto_launch` — 시도한 이슈 번호를 모은다."""
    sent = []

    def auto(c, i, last, why="", **kw):
        sent.append(i)
        return line if len(sent) == 1 else f"launched · deadbeef ({why})"
    monkeypatch.setattr(issues, "_auto_launch", auto)
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    return sent


@pytest.mark.parametrize("line", [
    _RC_FAILED,
    "launch-blocked: 프리플라이트 실패 — 디스크 (자원 복구 후 발사는 관제소에서)",
    "launch-skipped: 사슬이 12단 — 폭주 백스톱(MAX_AUTO_CHAIN=12), 발사는 관제소에서",
], ids=["rc-failed", "blocked", "skipped"])
def test_a_mark_write_that_dies_after_a_no_spawn_line_returns_the_issue_to_the_queue(conn, monkeypatch, line):
    """비발사 줄 뒤 표식 쓰기가 잠금으로 죽어도, 이번 시도가 세션을 안 띄운 것이 분명한 줄이면(`run_claude` 앞에서
    돌아온 줄, 0 아닌 rc) 선점을 열림으로 되돌리고 원래 예외를 올린다(재리뷰 2 I-1). 되돌리지 않으면 세션 없는
    진행으로 대기열을 떠나 아무도 다시 띄우지 않는다. tick 의 줄은 대기열에 남는다고 말하고, 다음 tick 이 그 이슈를
    한 번 띄운다."""
    iid = _ready(conn)
    sent = _failed_then_launched(monkeypatch, line)
    _mark_write_locked(monkeypatch)
    want = f"[발사 시도 예외] OperationalError: database is locked — {_QUEUED}"
    assert batch.fill_launch_queue() == (0, f"#{iid} {want}")
    row = tracker.get(conn, iid)
    assert (row["state"], row["owner"]) == ("open", "claude")
    assert want in [e["text"] for e in tracker.logs(conn, iid)]
    assert iid in [r["id"] for r in tracker.launch_queue(conn, limit=None)]
    assert batch.fill_launch_queue() == (1, f"#{iid} launched · deadbeef (승인 대기열 자동 발사)")
    assert sent == [iid, iid]
    assert tracker.get(conn, iid)["state"] == "doing"


@pytest.mark.parametrize("line", [
    "launch-failed: Command 'ssh' timed out after 20 seconds — 후속 이슈는 등록됐다, 세션은 떠 있을 수도 있다"
    "(시스템 탭 확인)",
    "launch-failed: rc=0 ok — 후속 이슈는 등록됐다, 발사는 관제소에서",
], ids=["raised", "rc0-no-id"])
def test_a_mark_write_that_dies_after_a_maybe_spawned_line_leaves_the_issue_doing(conn, monkeypatch, line):
    """실패 줄이 세션이 떴을 수도 있다고 말하면(`run_claude` 가 끝을 못 본 예외 줄, rc 0 인데 id 를 못 읽은 줄) 표식
    쓰기가 죽어도 선점을 되돌리지 않는다 — 되돌리면 다음 tick 이 같은 이슈를 또 띄우는데, 중복이 미실행보다 비싸다
    (최종 리뷰 FR11). 이슈는 진행으로 남고 줄은 세션을 확인하라고 하며, 다음 tick 은 그 이슈를 안 띄운다."""
    iid = _ready(conn)
    sent = _failed_then_launched(monkeypatch, line)
    _mark_write_locked(monkeypatch)
    want = f"[발사 시도 예외] OperationalError: database is locked — {_CLAIMED}"
    assert batch.fill_launch_queue() == (0, f"#{iid} {want}")
    row = tracker.get(conn, iid)
    assert (row["state"], row["owner"]) == ("doing", "claude")
    assert want in [e["text"] for e in tracker.logs(conn, iid)]
    assert batch.fill_launch_queue() == (0, "")
    assert sent == [iid]


@pytest.mark.parametrize("line", [
    _RC_FAILED,
    "launch-failed: rc=0 ok — 후속 이슈는 등록됐다, 발사는 관제소에서",
], ids=["no-spawn", "maybe-spawned"])
def test_a_log_that_dies_after_the_mark_is_committed_keeps_the_mark(conn, monkeypatch, line):
    """표식과 되돌림이 커밋된 뒤 `[발사 실패]` 로그만 죽으면 줄 갈래와 상관없이 이슈는 열림·표식 그대로다 — 대기열이 안
    집으므로 예외 줄도 「tick 이 다시 띄운다」고 하지 않는다. 열린 트랜잭션은 줄을 만드는 도우미까지 거치면 남지
    않는다(세 호출자가 다 거친다)."""
    iid = _ready(conn)
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: line)
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda conn: 0)
    real_add_log = tracker.add_log

    def log_locked(c, i, text, **kw):
        if text.startswith("[발사 실패]"):                  # 쓰기를 연 뒤 잠금에 걸린다
            c.execute("INSERT INTO issue_log(issue_id,at,text) VALUES(?,?,?)", (i, "x", text))
            raise sqlite3.OperationalError("database is locked")
        return real_add_log(c, i, text, **kw)
    monkeypatch.setattr(tracker, "add_log", log_locked)
    with pytest.raises(sqlite3.OperationalError) as got:
        issues.launch_ready_now(conn, iid, "t")
    assert (issues.launch_exception_line(conn, iid, got.value)
            == "[발사 시도 예외] OperationalError: database is locked — 사람이 띄울 판으로 남겼다 — 관제소에서 띄워라")
    assert not conn.in_transaction
    assert _face(conn, iid) == ("open", "claude", True)


def test_an_unknown_failure_line_counts_as_maybe_spawned():
    """`_auto_launch` 가 나중에 새 비발사 줄을 내도 잣대는 「떴을 수도 있다」로 읽는다 — 되돌려 중복을 내는 쪽이 아니라
    진행으로 두는 쪽이 기본값이다(최종 리뷰 FR11, 범위 리뷰 m3)."""
    assert issues._spawn_ruled_out("launch-new: x") is False
    assert issues._spawn_ruled_out("launch-failed: 무엇 — rc 없음") is False


@pytest.mark.parametrize("face, ruled_out", [
    ("chain", True), ("guard", True), ("preflight", True), ("rc-failed", True),
    ("rc0-no-id", False), ("raised", False), ("place-raised", True), ("name-raised", True),
])
def test_the_spawn_judge_reads_the_lines_the_real_launch_writes(conn, monkeypatch, face, ruled_out):
    """표식 쓰기가 죽었을 때 선점을 되돌릴지는 `_spawn_ruled_out` 가 실패 줄로 정하고, 그 줄은 `_auto_launch` 가
    만든다 — 실제 경로가 내는 줄로 잰다(줄 모양이 바뀌면 여기서 빨개진다). `run_claude` 앞에서 돌아온 줄(사슬
    백스톱·가드·프리플라이트·발사 자리 읽기·세션 이름 짓기)과 0 아닌 rc 는 안 띄웠다. rc 0 인데 id 를 못 읽었거나 `run_claude` 가 예외로 끝나면
    떴을 수도 있다(수동 발사가 같은 두 경우를 「세션이 떠 있을 수도 있다」로 다룬다)."""
    iid = _ready(conn)
    if face == "chain":
        monkeypatch.setattr(issues, "_backstop_chain_len", lambda c, i: (issues.MAX_AUTO_CHAIN, 0))
    monkeypatch.setattr(sessguard, "clear_for_launch",
                        lambda c, i, caller="", **kw: (False, "산 세션 cafe0001") if face == "guard" else (True, ""))
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], "디스크 부족" if face == "preflight" else ""))

    def run(*a, **k):
        if face == "raised":
            raise subprocess.TimeoutExpired("ssh", 20)
        return ("n", 255 if face == "rc-failed" else 0, "ssh: connect to host tower port 22"
                if face == "rc-failed" else "ok")                   # rc 0 인데 backgrounded 줄이 없다
    monkeypatch.setattr(dispatch, "run_claude", run)

    def broken(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    if face == "place-raised":
        monkeypatch.setattr(dispatch, "launch_place", broken)
    if face == "name-raised":
        monkeypatch.setattr(issues, "_session_display", broken)
    line = issues._auto_launch(conn, iid, None, auto_next=False, why="t", skip_perms_override=True)
    assert line.startswith(("launch-skipped", "launch-blocked", "launch-failed"))
    assert issues._spawn_ruled_out(line) is ruled_out


# ── 예외 줄 도우미 — 두 호출자가 같은 줄을, 이슈의 지금 상태로(최종 리뷰 FR5) ─────

NOW = "2026-10-06T09:00:00"
IN_ROUND = "2026-10-06T09:30:00"
_QUEUED = "대기열에 남아 tick 이 다시 띄운다"
_CLAIMED = "진행으로 잡혔다 — 세션이 떴는지 시스템 탭에서 확인해라(다시 띄우면 중복이 될 수 있다)"


def _attempt(conn, caller):
    """두 호출자 중 하나로 발사 시도를 부른다 — (이슈 번호, 호출자가 응답·요약에 실은 줄 또는 None)."""
    if caller == "steward":
        open_round(conn, NOW, "run")
        iid = new_issue(conn, "관리인 후보")
        tracker.set_src("cli", "steward")
        try:
            code, obj = steward.act(conn, "launch", {"iid": str(iid), "why": "근거"}, now=IN_ROUND)
        finally:
            tracker.clear_src()
        assert code == 200 and obj["msg"].startswith(f"승인 #{iid} — ")
        return iid, obj["msg"][len(f"승인 #{iid} — "):]
    iid = _ready(conn)
    n, msg = batch.fill_launch_queue()
    assert n == 0 and msg.startswith(f"#{iid} ")
    return iid, msg[len(f"#{iid} "):]


@pytest.mark.parametrize("where, sentence, state", [
    ("before-claim", _QUEUED, "open"),
    ("after-claim", _QUEUED, "open"),
    ("after-session-row", "지금 상태 doing · 담당 claude · 세션 기록 1건", "doing"),
], ids=["before-claim", "after-claim", "after-session-row"])
@pytest.mark.parametrize("caller", ["steward", "tick"])
def test_every_caller_writes_the_exception_line_from_the_issues_state(
        conn, monkeypatch, caller, where, sentence, state):
    """관리인 승인·tick 둘 다 `[발사 시도 예외] <예외> — <지금 상태 문장>` 한 줄을 이슈 로그에 남기고(응답·요약에도
    같은 줄), 문장은 이슈를 다시 읽어 만든다. 선점 전에 죽었으면 대기열에 남는다. 선점 뒤에
    죽어도 세션 행이 안 생겼으면 `launch_ready_now` 가 선점을 되돌려 대기열에 남는다(FR6). 세션 행이 생긴 뒤에
    죽었으면 진행이고 줄은 그 상태를 그대로 적는다 — 옛 고정 문구 「대기열에 남아 tick 이 다시 띄운다」는 그때
    거짓이다."""
    def boom(*a, **k):
        raise RuntimeError("터짐")

    def recorded_then_boom(c, i, last, **kw):
        tracker.add_session(c, i, "t", bg_id="cafe0001", auto=True)
        raise RuntimeError("터짐")
    name, stub = {"before-claim": ("launch_ready_now", boom),
                  "after-claim": ("_auto_launch", boom),
                  "after-session-row": ("_auto_launch", recorded_then_boom)}[where]
    monkeypatch.setattr(issues, name, stub)
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    iid, shown = _attempt(conn, caller)
    want = f"[발사 시도 예외] RuntimeError: 터짐 — {sentence}"
    assert want in [e["text"] for e in tracker.logs(conn, iid)]
    assert shown == want
    row = tracker.get(conn, iid)
    assert (row["state"], row["owner"]) == (state, "claude")


@pytest.mark.parametrize("setup, sentence", [
    ("hold", "지금 상태 hold · 담당 claude"),
    ("doing-recorded", "지금 상태 doing · 담당 claude · 세션 기록 1건"),
    ("open-unowned", "지금 상태 open · 담당 빈칸"),
    ("missing", "이슈가 없다"),
])
def test_the_exception_line_says_any_other_state_as_it_is(conn, setup, sentence):
    """대기열에 남은 것도, 세션 기록 없이 진행으로 잡힌 것도 아니면 지금 상태·담당(세션 기록이 있으면 그 수)을 그대로
    적는다 — 지어낸 약속(「tick 이 다시 띄운다」)을 하지 않는다."""
    if setup == "missing":
        iid = 987654
    elif setup == "open-unowned":
        iid = new_issue(conn, "미판정")
    else:
        iid = _ready(conn)
        if setup == "hold":
            tracker.update(conn, iid, state="hold")
        else:
            tracker.update(conn, iid, state="doing")
            tracker.add_session(conn, iid, "t", bg_id="cafe0001")
    line = issues.launch_exception_line(conn, iid, RuntimeError("x"))
    assert line == f"[발사 시도 예외] RuntimeError: x — {sentence}"


def test_the_exception_line_reads_committed_state_and_leaves_no_open_transaction(conn, monkeypatch):
    """실패한 시도가 남긴 반쪽 쓰기(열린 트랜잭션)는 되돌리고 커밋된 상태로 문장을 만든다 — 다른 프로세스가 보는
    사실이 그것이다. 로그를 못 써도 줄은 돌려주고 예외를 올리지 않으며, 연결에 열린 트랜잭션을 남기지 않는다(tick
    은 같은 연결로 다음 이슈를 선점하고, 선점은 열린 트랜잭션 안에서 ValueError 다)."""
    iid = _ready(conn)
    conn.execute("UPDATE issue SET state='hold' WHERE id=?", (iid,))       # 실패한 시도의 반쪽 쓰기
    assert conn.in_transaction

    def locked(c, i, text, **k):
        c.execute("INSERT INTO issue_log(issue_id,at,text) VALUES(?,?,?)", (i, "x", text))
        raise sqlite3.OperationalError("database is locked")              # 쓰기를 연 뒤 죽는다
    monkeypatch.setattr(tracker, "add_log", locked)
    line = issues.launch_exception_line(conn, iid, TimeoutError())
    assert line == f"[발사 시도 예외] TimeoutError — {_QUEUED}"
    assert not conn.in_transaction
    assert tracker.get(conn, iid)["state"] == "open"
    assert not [e for e in tracker.logs(conn, iid) if e["text"].startswith("[발사 시도 예외]")]


def test_throughput_level_scales_the_queue_cap(conn, launches):
    tracker.setting_set(conn, "launch.pace", "low")                       # 기준 3 → 낮음 2
    iid = _ready(conn)
    assert issues.launch_ready_now(conn, iid, "t", live=2) == "대기 — 처리량 단계 낮음(동시 2)"
    tracker.setting_set(conn, "launch.pace", "high")                      # 3 → 6, 산 세션 5 면 자리 1
    assert issues.launch_ready_now(conn, iid, "t", live=5).startswith("launched")


def test_picked_high_number_opens_the_queue_past_six(conn, launches):
    """높음의 수를 사람이 정하면 6을 넘어 띄운다(이슈 #20610) — 산 세션 8, 정한 수 9 면 자리 1, 9 면 자리 없음."""
    tracker.setting_set(conn, "launch.pace", "high")
    tracker.setting_set(conn, "launch.queue_high", "9")
    iid = _ready(conn)
    assert issues.launch_ready_now(conn, iid, "t", live=9) == "대기 — 자리 없음"
    assert issues.launch_ready_now(conn, iid, "t", live=8).startswith("launched")


def test_open_high_launches_past_any_number(conn, launches, monkeypatch):
    """높음을 무제한으로 풀면 산 세션이 200 이어도 띄우고, 메모리가 모자라면 정한 수에서 막는다(이슈 #20610)."""
    pace = issues.pace
    monkeypatch.setattr(pace, "mem_tight", lambda: True)
    tracker.setting_set(conn, "launch.pace", "high")
    tracker.setting_set(conn, "launch.high_open", "queue")
    iid = _ready(conn)
    assert issues.launch_ready_now(conn, iid, "t", live=200) == "대기 — 자리 없음"
    monkeypatch.setattr(pace, "mem_tight", lambda: False)
    assert issues.launch_ready_now(conn, iid, "t", live=200).startswith("launched")


def test_open_queue_fills_in_ticks_and_stops_when_memory_runs_out(conn, launches, monkeypatch):
    """무제한으로 푼 대기열 채우기(이슈 #20610 리뷰) — 한 tick 은 넷까지만 더 띄우고, 도중에 메모리가 모자라면 정한 수에서 멈춘다."""
    pace = issues.pace
    tight = [False]
    monkeypatch.setattr(pace, "mem_tight", lambda: tight[0])
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda c, a: 10)
    tracker.setting_set(conn, "launch.pace", "high")
    tracker.setting_set(conn, "launch.high_open", "queue")
    for i in range(12):
        _ready(conn, f"승인됨 {i}")
    assert batch.fill_launch_queue()[0] == 4
    real = issues.launch_ready_now

    def one_then_tight(*a, **kw):
        line = real(*a, **kw)
        tight[0] = True
        return line
    monkeypatch.setattr(issues, "launch_ready_now", one_then_tight)
    assert batch.fill_launch_queue()[0] == 1


def test_stop_holds_the_queue_but_not_the_verdict_cell(conn, launches):
    tracker.setting_set(conn, "launch.pace", "stop")
    iid = _ready(conn)
    assert issues.launch_ready_now(conn, iid, "t") == "대기 — 처리량 단계 멈춤(동시 0)" and launches == []
    assert issues.launch_ready_now(conn, iid, "판정 칸 「클로드」", human=True).startswith("launched")   # 사람 손은 기준값(설계 3.1)


def test_verdict_cell_rides_the_high_level_like_the_queue(conn, launches):
    """높음이면 판정 칸 「클로드」도 기계 길과 같은 상한을 받는다 — 사람이 「자리 없음」을 받은 이슈를 다음 tick 이 띄우지 않게(최종 리뷰 I1)."""
    tracker.setting_set(conn, "launch.pace", "high")                      # 기준 3 → 6, 산 세션 4 면 자리 2
    assert issues.launch_ready_now(conn, _ready(conn), "판정 칸 「클로드」", live=4, human=True).startswith("launched")


def test_queue_cap_zero_stays_off_at_any_level(conn, launches):
    tracker.setting_set(conn, "launch.queue_cap", "0")
    tracker.setting_set(conn, "launch.pace", "high")
    assert issues.launch_ready_now(conn, _ready(conn), "t", human=True) == "대기 — 자동 발사 꺼짐(동시 상한 0)"
