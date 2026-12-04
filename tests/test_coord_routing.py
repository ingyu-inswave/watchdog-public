"""조정 이슈의 발사 = 현재 조정자 호출(이슈 #841 spec 6절)."""
import functools
import html
import json
import re
import sqlite3
import urllib.request

import pytest

import batch
import codeinbox
import config
import coord
import dispatch
import issues
import peersock
import sessguard
import sessionchat
import tracker
from helpers import _REAL_COORD_CALL_VIA_CONSOLE
from helpers import LiveConsole, age_coord_slot, write_session

SID_C = "cccccccc-1111-4222-8333-944455556666"
SID_B = "bbbbbbbb-1111-4222-8333-944455556666"
VIA_STUB = "launch-failed: 콘솔에 못 물어봄 — 테스트는 운영 콘솔에 안 닿는다"   # conftest 스텁의 줄
WAIT = tracker.WAIT_DECISION_TAG


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


_TEXTAREA_RE = re.compile(r'<textarea name="prompt"([^>]*)>(.*?)</textarea>', re.S)


def _fold(conn, iid):
    """이슈 상세 머리 줄 아래 「옵션 바꿔 띄우기」 접이(이슈 #1487) — 발사 폼이 사는 자리. 조정 이슈는 옵션을 안 본다."""
    row = tracker.get(conn, iid)
    opts = None if coord.is_coord(row) else issues.manual_launch_opts(conn, iid, row)
    return issues.launch_fold("T", row, opts)


def _rendered_textarea(conn, iid):
    """발사 폼이 그린 프롬프트 textarea — (속성, 손대지 않고 누르면 제출될 값)."""
    page = _fold(conn, iid)
    attrs, body = _TEXTAREA_RE.search(page).groups()
    return attrs, html.unescape(body)


def _comment_payload(iid):
    """/code 바구니 — 「새 세션」으로 이슈 iid 에 보낸다."""
    return json.dumps({
        "items": [{"repo": "edge", "ref": "feat", "sha": "a" * 40, "wt": True, "path": "src/a.py",
                   "start": 2, "end": 3, "snippet": "x = 1", "note": "이 함수부터 쪼개라",
                   "seen": "17:39:00"}],
        "note": "B 조각에 넣어라", "target": {"mode": "launch", "issue": str(iid)}})


def _code_payload(mode, sid, bg):
    return json.dumps({
        "items": [{"repo": "edge", "ref": "feat", "sha": "a" * 40, "wt": True, "path": "a.py",
                   "start": 1, "end": 1, "snippet": "x", "note": "", "seen": ""}],
        "note": "", "target": {"mode": mode, "sid": sid, "bg": bg}})


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def busy_coordinator(conn, monkeypatch):
    """조정 이슈 하나와 일하는 1세대 조정자 cccccccc(오래전에 떴다). 콘솔 프로세스 안이다."""
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    alive = {21: "100"}
    monkeypatch.setattr(sessguard, "proc_start", alive.get)
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    tracker.coord_slot_set(conn, SID_C, "cccccccc", 1)
    age_coord_slot(conn)
    tracker.add_session(conn, cid, "coord1", SID_C, "cccccccc")
    write_session(sessguard.root(), SID_C, pid=21, status="busy", sock="/run/c.sock")
    posts = []
    monkeypatch.setattr(peersock, "post", lambda sock, text: posts.append(text))
    monkeypatch.setattr(dispatch, "stop_session",
                        lambda bg: pytest.fail("조정자를 멈추면 안 된다"))
    return cid, posts


@pytest.fixture
def call_texts(monkeypatch):
    """`coord.call` 이 받은 text 를 모으고 진짜 call 로 넘긴다."""
    seen, real = [], coord.call

    def spy(*a, **kw):
        seen.append(kw.get("text"))
        return real(*a, **kw)
    monkeypatch.setattr(coord, "call", spy)
    return seen


@pytest.fixture
def call_kwargs(monkeypatch):
    """`coord.call` 이 받은 키워드 인자 전부를 모으고 진짜 call 로 넘긴다."""
    seen, real = [], coord.call

    def spy(*a, **kw):
        seen.append(kw)
        return real(*a, **kw)
    monkeypatch.setattr(coord, "call", spy)
    return seen


# ── 자동 발사(`_auto_launch`) ────────────────────────────────────────────────

def test_decision_resume_on_coord_issue_posts_to_busy_coordinator(conn, busy_coordinator,
                                                                  _isolate_dispatch_run_claude):
    """Review Focus 3 — 일하는 조정자에게 글을 넣는다. 두 번째 조정자는 없다."""
    cid, posts = busy_coordinator
    line = issues._auto_launch(conn, cid, {}, why="결정 재개")
    assert line == "launched · cccccccc (1세대 이슈 조정 세션 — 글)" and len(posts) == 1
    assert "결정 재개" in posts[0] and _isolate_dispatch_run_claude == []
    assert tracker.get(conn, cid)["state"] == "doing"


def test_idle_coordinator_is_not_stopped_by_the_guard(conn, busy_coordinator, monkeypatch):
    cid, posts = busy_coordinator
    write_session(sessguard.root(), SID_C, pid=21, status="idle", sock="/run/c.sock")
    assert issues._auto_launch(conn, cid, {}, why="결정 재개").startswith("launched")


def test_outside_the_console_the_coordinator_is_called_through_the_console(
        conn, busy_coordinator, monkeypatch, _isolate_dispatch_run_claude,
        _no_coord_call_via_console):
    """PF-F4·F4b — batch.service·머지 워커는 별도 프로세스다. 깨우기 자리(`sessionchat._claim_wake`)가
    콘솔 메모리라 거기서 부르면 같은 세션에 --resume 이 둘 나갈 수 있다(#746). 이 프로세스에서는
    조정자를 직접 부르지 않고 콘솔에 부탁한다(`coord.call_via_console` — 사람 말 없이 iid·who·
    model·effort 만). 콘솔에 못 닿으면 그 실패 줄을 그대로 돌려준다 — 재개 호출자는 그 줄을 보고
    대기 표식을 남기고 다음 tick 에 다시 부른다. 진행 전이도 없다."""
    cid, posts = busy_coordinator
    monkeypatch.setattr(coord, "IN_CONSOLE", False)
    monkeypatch.setattr(coord, "call", lambda *a, **kw: pytest.fail("콘솔 밖에서 조정자를 불렀다"))
    line = issues._auto_launch(conn, cid, {"model": "sonnet", "effort": "low"}, why="push 재개")
    assert line == VIA_STUB
    assert _no_coord_call_via_console == [
        (cid, {"who": "push 재개", "model": "sonnet", "effort": "low"})]
    assert posts == [] and _isolate_dispatch_run_claude == []
    assert tracker.get(conn, cid)["state"] == "open"


def test_a_call_the_console_took_marks_the_issue_doing_in_the_calling_process(
        conn, busy_coordinator, monkeypatch):
    """PF-T11b — 콘솔은 `coord.call` 만 돌린다. 진행 전이(`_mark_doing`)는 부른 프로세스의
    `_coord_launch` 가 한다(콘솔 쪽 API 가 상태를 안 바꾸는 것은 아래 API 테스트가 잰다)."""
    cid, _posts = busy_coordinator
    monkeypatch.setattr(coord, "IN_CONSOLE", False)
    took = "launched · cccccccc (1세대 이슈 조정 세션 — 글)"
    monkeypatch.setattr(coord, "call_via_console", lambda conn, iid, **kw: (True, took))
    assert issues._auto_launch(conn, cid, {}, why="머지 재개") == took
    assert tracker.get(conn, cid)["state"] == "doing"


def test_the_triage_queue_calls_a_green_coord_issue_once_through_the_console(
        conn, busy_coordinator, monkeypatch, _isolate_dispatch_run_claude):
    """Task 10 리뷰 — 승인 대기열(batch.service 의 tick 이 부르는 `batch.fill_launch_queue`, 콘솔 밖)이
    🟢·owner=claude 조정 이슈를 집으면 콘솔을 거쳐 조정자를 한 번 부르고 진행으로 옮긴다 — 다음 tick 은 다시 집지 않는다.
    콘솔 밖 거절 줄을 받던 때는 tick 마다 같은 이슈가 자리 하나를 쓰고 아무것도 띄우지 않았다."""
    cid, _posts = busy_coordinator
    monkeypatch.setattr(coord, "IN_CONSOLE", False)
    tracker.set_src("web", "t")                   # owner=claude 는 사람 판정만 연다(이슈 #703)
    try:
        assert tracker.update(conn, cid, owner="claude")
    finally:
        tracker.clear_src()
    asked = []
    monkeypatch.setattr(coord, "call_via_console", lambda conn, iid, **kw: (
        True, asked.append(iid) or "launched · cccccccc (1세대 이슈 조정 세션 — 글)"))
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})     # 세션 수 조회는 됐다(실패면 안 뜬다)
    n, msg = batch.fill_launch_queue()
    assert n == 1 and msg.startswith(f"#{cid} launched")
    assert batch.fill_launch_queue() == (0, "")
    assert asked == [cid] and tracker.get(conn, cid)["state"] == "doing"
    assert _isolate_dispatch_run_claude == []


def test_outside_the_console_human_words_are_refused_not_dropped(conn, busy_coordinator,
                                                                monkeypatch,
                                                                _no_coord_call_via_console):
    """콘솔 경유 호출은 사람 말을 싣지 않는다(본문 없는 라우트) — 그 호출자는 `_auto_launch` 뿐이라
    글이 늘 비어 있다. 글이 왔으면 버리고 부르는 대신 실패 줄로 거절한다(코멘트가 조정자에게 안
    닿았는데 트레이가 성공을 받는 꼴을 만들지 않는다)."""
    cid, posts = busy_coordinator
    monkeypatch.setattr(coord, "IN_CONSOLE", False)
    line = issues._coord_launch(conn, cid, tracker.get(conn, cid), {}, "코드 코멘트(/code)",
                                text="이 함수부터 쪼개라")
    assert line.startswith("launch-failed: ") and "사람 말" in line
    assert _no_coord_call_via_console == [] and posts == []
    assert tracker.get(conn, cid)["state"] == "open"


def test_an_outside_call_reaches_the_coordinator_through_the_console_route(
        conn, busy_coordinator, monkeypatch, tmp_path):
    """끝에서 끝(PF-F4b) — 콘솔 밖 자동 발사가 콘솔의 `POST /api/coord/call` 을 지나 콘솔 안의
    `coord.call` 로 일하는 조정자에게 글을 넣고, 그 줄이 돌아와 부른 쪽이 진행으로 옮긴다. 전송은
    주입한다 — 보내는 자리가 이 테스트의 콘솔(127.0.0.1)인지 먼저 잰다(운영 콘솔에 닿지 않게)."""
    import console
    cid, posts = busy_coordinator
    monkeypatch.setattr(coord, "IN_CONSOLE", False)              # 부르는 쪽은 batch.service 다
    token = tmp_path / "token"
    token.write_text("t0ken\n", encoding="utf-8")
    monkeypatch.setattr(config, "TOKEN_PATH", str(token))
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    with LiveConsole() as lc:
        monkeypatch.setattr(coord, "OPS_SVC_BASE", lc.base)
        asked = []

        def local(req, timeout):
            assert req.full_url.startswith(lc.base + "/api/coord/call?")
            asked.append(req.full_url)
            return urllib.request.urlopen(req, timeout=timeout)
        monkeypatch.setattr(coord, "call_via_console",
                            functools.partial(_REAL_COORD_CALL_VIA_CONSOLE, urlopen=local))
        line = issues._auto_launch(conn, cid, {}, why="push 재개")
    assert line == "launched · cccccccc (1세대 이슈 조정 세션 — 글)" and len(asked) == 1
    assert len(posts) == 1 and "push 재개" in posts[0] and "사용자 말 아님" in posts[0]
    assert tracker.get(conn, cid)["state"] == "doing"


def test_the_console_call_api_runs_the_call_without_moving_the_issue(conn, busy_coordinator):
    """콘솔 쪽(`issues.handle_coord_call_api`) — `coord.call` 이 답하면 거절·실패 줄이어도 200 이고 그
    줄을 그대로 싣는다. 진행 전이는 부른 프로세스 몫이라 여기서는 상태를 안 바꾼다."""
    cid, posts = busy_coordinator
    code, obj = issues.handle_coord_call_api(str(cid), "push 재개", "", "")
    assert (code, obj) == (200, {"ok": True, "msg": "launched · cccccccc (1세대 이슈 조정 세션 — 글)"})
    assert len(posts) == 1 and tracker.get(conn, cid)["state"] == "open"
    plain = tracker.create(conn, "일반", size="S")
    assert issues.handle_coord_call_api(str(plain), "push 재개", "", "") == (
        200, {"ok": False, "msg": f"launch-failed: #{plain} 는 조정 이슈가 아니다"})


@pytest.mark.parametrize("iid", ["", "x", "-1", "1;2"])
def test_the_console_call_api_refuses_a_bad_issue_number(conn, iid):
    code, obj = issues.handle_coord_call_api(iid, "push 재개", "", "")
    assert code == 400 and obj["ok"] is False and obj["msg"].startswith("launch-failed: ")


def test_the_console_call_api_folds_an_exception_into_a_failed_line(conn, busy_coordinator,
                                                                    monkeypatch):
    """`coord.call` 의 tracker 쓰기는 글을 넣은 뒤에도 있다 — 예외는 `_coord_launch` 와 같은 줄로
    접어 500 이다(부른 쪽은 그 줄을 그대로 받는다)."""
    cid, _posts = busy_coordinator

    def locked(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(coord, "call", locked)
    assert issues.handle_coord_call_api(str(cid), "push 재개", "", "") == (
        500, {"ok": False,
              "msg": "launch-failed: 이슈 조정자 호출 실패 — OperationalError: database is locked"})


# ── 결정 재개 표식(PF-T10b) ─────────────────────────────────────────────────

@pytest.mark.parametrize("path", ["auto", "outside", "manual", "code", "fragment-event"])
def test_a_pending_decision_mark_survives_other_calls_until_the_answer(
        conn, busy_coordinator, monkeypatch, path):
    """PF-T10b — 조정 이슈의 계획 승인 결정이 열린 동안, 결정 재개가 아닌 조정자 호출(자동 재개·콘솔
    밖 자동 재개·수동 발사·/code·조각 사건 배달)은 `wait:decision` 표식을 안 뗀다. 떼면 사람이 나중에
    답해도 `batch.resume_on_decision` 이 표식 없음으로 접혀 답이 조정자에게 안 간다. 사람이 답하면
    결정 재개가 표식을 떼고 조정자를 부른다."""
    import console
    cid, posts = busy_coordinator
    tracker.add_issue_tag(conn, cid, WAIT)
    did = tracker.add_decision(conn, cid, title="계획 승인", body="원장", options=["승인", "반려"])
    if path == "auto":
        assert issues._auto_launch(conn, cid, {}, why="push 재개").startswith("launched")
    elif path == "outside":
        monkeypatch.setattr(coord, "IN_CONSOLE", False)
        monkeypatch.setattr(coord, "call_via_console", lambda conn, iid, **kw: (
            True, posts.append("콘솔이 넣은 글") or "launched · cccccccc (1세대 이슈 조정 세션 — 글)"))
        assert issues._auto_launch(conn, cid, {}, why="머지 재개").startswith("launched")
        monkeypatch.setattr(coord, "IN_CONSOLE", True)           # 사람의 답은 콘솔에서 온다
    elif path == "manual":
        code, _page, loc = issues.handle_session_launch(cid, {"token": ["T"], "prompt": ["B 부터"]})
        assert loc.startswith(f"/issues/{cid}")
    elif path == "code":
        assert console._launch_for_comment(conn, cid, text="이 함수부터")[0] is True
    else:
        frag = tracker.create(conn, "조각", size="S", parent_id=cid)
        coord.record_event(conn, frag, "close", "완료 — 다 했다")
        assert coord.deliver_all(conn=conn) == "posted"
    assert len(posts) == 1 and WAIT in _tags(conn, cid)
    tracker.answer_decision(conn, did, answer="1) 승인", answer_opt=1, by="user")
    status, line = batch.resume_on_decision(conn, cid, by="user", source="answer")
    assert status == "launched" and len(posts) == 2 and "결정 답 재개" in posts[1]
    assert WAIT not in _tags(conn, cid)


def test_a_coordinator_call_never_clears_the_mark_whatever_its_reason(conn, busy_coordinator):
    """PF-T10b(리뷰 Minor 1 판정) — 조정자 호출은 사유 글이 무엇이든 `wait:decision` 을 안 뗀다(결정
    재개의 사유 글 「결정 답 재개」도 같다 — 사유 글로 가르지 않는다). 조정자 호출 경로에서 조정 이슈의
    표식을 떼는 것은 `batch.resume_on_decision` 이 부르기 전에 하는 선점뿐이다(위 매개변수 테스트의 끝 단언)."""
    cid, posts = busy_coordinator
    tracker.add_issue_tag(conn, cid, WAIT)
    for why in ("push 재개", batch.DECISION_RESUME_WHY):
        assert issues._auto_launch(conn, cid, {}, why=why).startswith("launched")
        assert WAIT in _tags(conn, cid)
    assert len(posts) == 2


def test_coord_branch_comes_before_the_chain_backstop(conn, busy_coordinator):
    """PF-F8a — 사슬 백스톱은 트리 전체를 센다. 조각 11개면 12단이라, 갈래가 백스톱 뒤에 있으면
    조정 이슈의 결정 재개까지 launch-skipped 가 된다."""
    cid, posts = busy_coordinator
    for k in range(issues.MAX_AUTO_CHAIN - 1):
        tracker.create(conn, f"조각 {k}", size="S", parent_id=cid)
    assert len(tracker.chain_of(conn, cid)) >= issues.MAX_AUTO_CHAIN
    assert issues._auto_launch(conn, cid, {}, why="결정 재개").startswith("launched · cccccccc")
    assert len(posts) == 1


@pytest.mark.parametrize("exc, said", [
    (sqlite3.OperationalError("database is locked"), "OperationalError: database is locked"),
    (TimeoutError(), "TimeoutError")], ids=["with-message", "empty-message"])
def test_a_raising_coordinator_call_becomes_a_failed_line(conn, busy_coordinator, monkeypatch,
                                                          exc, said):
    """PF-T9d — `_auto_launch` 는 예외를 올리지 않는다. `coord.call` 은 tracker 쓰기의 sqlite 오류를
    올릴 수 있다 — 이름과 내용을 실은 실패 줄로 접는다."""
    cid, _posts = busy_coordinator

    def boom(*a, **kw):
        raise exc
    monkeypatch.setattr(coord, "call", boom)
    assert issues._auto_launch(conn, cid, {}, why="결정 재개") == \
        f"launch-failed: 이슈 조정자 호출 실패 — {said}"
    assert tracker.get(conn, cid)["state"] == "open"


def test_auto_launch_hands_the_last_models_to_a_new_generation(conn, busy_coordinator,
                                                               _isolate_dispatch_run_claude):
    """칸이 비었으면 새 조정자다 — 부모 발사분의 model·effort 가 그 발사로 간다."""
    cid, _posts = busy_coordinator
    conn.execute("DELETE FROM coord_slot")
    conn.commit()
    line = issues._auto_launch(conn, cid, {"model": "sonnet", "effort": "low"}, why="결정 재개")
    assert line == "launched · deadbeef (1세대 이슈 조정 세션 — 새로 띄움)"
    (args, kw), = _isolate_dispatch_run_claude
    assert args[1] == "coord1" and (kw["model"], kw["effort"]) == ("sonnet", "low")


def test_answered_plan_approval_reaches_the_busy_coordinator(conn, busy_coordinator,
                                                            _isolate_dispatch_run_claude):
    """Review Focus 3 끝에서 끝 — 조정자가 스스로 만든 조정 이슈(발사분 없이 붙인 행뿐)의 계획 승인에
    사람이 답하면 결정 재개가 `no-opts` 로 접히지 않고 일하는 조정자에게 글로 간다."""
    _cid, posts = busy_coordinator
    own = tracker.create(conn, "조정자가 만든 큰 일", size="L",
                         tags=f"조정,{tracker.WAIT_DECISION_TAG}")
    tracker.attach_session(conn, own, "cccccccc", {"sid": SID_C}, origin="attach")
    did = tracker.add_decision(conn, own, title="계획 승인", body="원장", options=["승인", "반려"])
    tracker.answer_decision(conn, did, answer="1) 승인", answer_opt=1, by="user")
    status, line = batch.resume_on_decision(conn, own, by="user", source="answer")
    assert status == "launched" and line.endswith("(옵션 출처: 이슈 조정자 호출)")
    assert len(posts) == 1 and f"조정 이슈 #{own}" in posts[0] and "결정 답 재개" in posts[0]
    assert _isolate_dispatch_run_claude == []


# ── 수동 발사(`handle_session_launch`) ──────────────────────────────────────

def test_manual_launch_on_coord_issue_calls_the_coordinator(conn, busy_coordinator):
    cid, posts = busy_coordinator
    code, page, loc = issues.handle_session_launch(
        cid, {"token": ["T"], "prompt": ["A 부터 쪼개라"], "pf_force": ["1"]})
    assert loc.startswith(f"/issues/{cid}") and "A 부터 쪼개라" in posts[0]
    assert "사용자가 보냄" in posts[0]
    assert tracker.get(conn, cid)["state"] == "doing"


def test_coord_issue_launch_card_has_an_empty_textarea(conn, busy_coordinator):
    """조정 이슈의 발사 textarea 는 비어 있다 — 발사는 조정자 호출이고 거기 적은 글만 사람 말이다.
    일반 이슈는 전처럼 발사 전문을 미리 채운다(양 상태)."""
    cid, _posts = busy_coordinator
    attrs, value = _rendered_textarea(conn, cid)
    assert value == "" and 'placeholder="이슈 조정자에게 보낼 말 — 비우면 부르기만"' in attrs
    plain = tracker.create(conn, "일반 이슈", size="M")
    attrs, value = _rendered_textarea(conn, plain)
    import prompt_pieces   # 칸은 세션이 받을 글(실행기가 채운 꼴)을 보인다(이슈 #1153)
    assert value == prompt_pieces.fill_machine(issues.session_prompt(tracker.get(conn, plain))) != ""
    assert 'placeholder="세션 프롬프트"' in attrs


def test_manual_launch_untouched_textarea_sends_no_user_words(conn, busy_coordinator,
                                                             call_texts):
    """손대지 않은 textarea 는 빈 글이다 — `text=''` 로 불러 「사용자 말 아님」 머리만 간다."""
    cid, posts = busy_coordinator
    _attrs, value = _rendered_textarea(conn, cid)
    issues.handle_session_launch(cid, {"token": ["T"], "prompt": [value]})
    assert call_texts == [""] and "사용자 말 아님" in posts[0]


def test_manual_launch_passes_the_typed_text_with_lf_newlines(conn, busy_coordinator,
                                                              call_texts):
    """브라우저는 textarea 개행을 CRLF 로 보낸다(`_norm_text`) — 앞뒤 공백을 걷고 LF 로 맞춘 글을
    그대로 넘긴다."""
    cid, posts = busy_coordinator
    issues.handle_session_launch(cid, {"token": ["T"], "prompt": ["  A 부터\r\n쪼개라\r\n"]})
    assert call_texts == ["A 부터\n쪼개라"]
    assert "사용자가 보냄" in posts[0] and "A 부터\n쪼개라" in posts[0] and "\r" not in posts[0]


def test_a_log_line_between_render_and_submit_changes_nothing(conn, busy_coordinator,
                                                             call_texts):
    """발사 전문에는 이슈 로그 최근 10줄이 실린다. 전문을 채워 두고 제출 때 다시 그린 전문과 비교하던
    꼴은, 화면을 연 뒤 로그가 한 줄만 늘어도 손대지 않은 전문 전체를 「사용자가 보냄」으로 보냈다.
    빈 textarea 는 그 사이의 로그와 상관이 없다."""
    cid, posts = busy_coordinator
    _attrs, value = _rendered_textarea(conn, cid)                       # 사람이 화면을 연다
    tracker.add_log(conn, cid, "[계획 원장] 조정자가 원장을 고쳤다")     # 그 사이 로그가 는다
    issues.handle_session_launch(cid, {"token": ["T"], "prompt": [value]})   # 손대지 않고 누른다
    assert call_texts == [""]
    assert "사용자 말 아님" in posts[0] and "사용자가 보냄" not in posts[0]


def test_manual_launch_failure_shows_the_reason_without_moving(conn, busy_coordinator,
                                                               monkeypatch):
    cid, _posts = busy_coordinator

    def refused(sock, text):
        raise peersock.PeerError(f"연결 실패({sock}): Connection refused")
    monkeypatch.setattr(peersock, "post", refused)
    code, page, loc = issues.handle_session_launch(cid, {"token": ["T"]})
    assert (code, loc) == (502, "") and "이슈 조정자를 부르지 못했다" in page
    assert "launch-failed: 1세대 이슈 조정 세션 cccccccc 소켓" in page
    assert tracker.get(conn, cid)["state"] == "open"


def test_manual_launch_that_raises_does_not_say_nothing_changed(conn, busy_coordinator,
                                                               monkeypatch):
    """`coord.call` 의 tracker 쓰기는 글을 넣거나 조정자를 띄운 **뒤**에도 있다 — 그 sqlite 오류를
    DB 실패 화면(「아무것도 바뀌지 않았다」)으로 접으면 거짓이고 사람이 다시 부른다."""
    cid, _posts = busy_coordinator

    def locked(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(coord, "call", locked)
    code, page, loc = issues.handle_session_launch(cid, {"token": ["T"]})
    assert (code, loc) == (500, "") and "이슈 조정자 호출을 확정하지 못했다" in page
    assert "database is locked" in page and "아무것도 바뀌지 않았다" not in page


def test_manual_launch_with_an_empty_slot_uses_the_form_models(conn, busy_coordinator,
                                                               _isolate_dispatch_run_claude):
    cid, _posts = busy_coordinator
    conn.execute("DELETE FROM coord_slot")
    conn.commit()
    code, page, loc = issues.handle_session_launch(
        cid, {"token": ["T"], "model": ["sonnet"], "effort": ["high"]})
    assert loc.startswith(f"/issues/{cid}")
    (args, kw), = _isolate_dispatch_run_claude
    assert args[1] == "coord1" and (kw["model"], kw["effort"]) == ("sonnet", "high")


# ── 세션 대화·/code 가드(`console._wake_guard`) ───────────────────────────────

def test_old_generation_cannot_be_reached_from_session_chat(conn, busy_coordinator):
    cid, _posts = busy_coordinator
    tracker.attach_session(conn, cid, "bbbbbbbb", {"sid": SID_B}, origin="attach")
    import console
    assert "현재 이슈 조정 세션은 1세대 cccccccc" in console._wake_guard(conn, "bbbbbbbb", False)
    assert console._wake_guard(conn, "cccccccc", False) == ""          # 현재 이슈 조정 세션은 받는다


def test_a_code_basket_cannot_borrow_the_current_coordinators_bg(conn, busy_coordinator,
                                                                 monkeypatch):
    """PF-T6 — /code 세션 모드의 가드는 바구니가 실어 온 bg 가 아니라 검증된 sid 의 앞 8자로 묻는다.
    바구니 bg 를 믿으면 옛 세대에게 가는 글이 현재 조정자의 묶음으로 판정돼 「현재 조정자만」을 비켜 간다."""
    import console
    cid, _posts = busy_coordinator
    tracker.attach_session(conn, cid, "bbbbbbbb", {"sid": SID_B}, origin="attach")
    monkeypatch.setattr(console, "_agent_rows",
                        lambda: [{"sid": SID_B, "id": "bbbbbbbb", "pid": "77"}])
    code, obj = console.code_inbox_send(_code_payload("session", SID_B, "cccccccc"))
    assert code == 409 and "현재 이슈 조정 세션은 1세대 cccccccc" in obj["error"]
    assert not codeinbox.pending_any(SID_B)


def test_a_code_wake_and_a_coordinator_call_never_resume_one_session_twice(
        conn, busy_coordinator, monkeypatch, tmp_path):
    """PF-T9 — /code 이어 깨우기도 세션 대화와 같은 깨우기 자리를 잡는다. 콘솔 가드가 현재 조정자를
    통과시키므로, 안 잡으면 /code 가 막 깨운 조정자를 조정 호출이 또 --resume 한다(#746 사본)."""
    import console
    cid, posts = busy_coordinator
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: None)      # 조정자가 멈췄다
    row = {"id": "cccccccc", "sid": SID_C, "cwd": str(tmp_path)}
    monkeypatch.setattr(dispatch, "agents_all", lambda: [row])
    monkeypatch.setattr(console, "_agent_rows", lambda: [])
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: ([row], ""))
    woke = []
    monkeypatch.setattr(dispatch, "resume_claude",
                        lambda sid, prompt, cwd: woke.append(sid) or (True, "woke"))
    code, obj = console.code_inbox_send(_code_payload("resume", SID_C, "cccccccc"))
    assert code == 200 and woke == [SID_C]
    assert issues._auto_launch(conn, cid, {}, why="결정 재개") == \
        f"launch-blocked: {sessionchat.WAKING_BUSY}"
    assert woke == [SID_C] and posts == []


# ── /code 「새 세션」(`console._launch_for_comment`) ──────────────────────────

@pytest.mark.parametrize("state", ["live", "stopped"])
def test_a_code_comment_launch_reaches_the_coordinator_as_human_words(
        conn, busy_coordinator, monkeypatch, tmp_path, _isolate_dispatch_run_claude, state):
    """조정 이슈에 「새 세션」으로 보낸 코멘트는 조정자에게 사람 말로 간다 — 글로 넣든(live) 이어
    깨우든(stopped). `_auto_launch` 의 조정 갈래는 「사용자 말 아님」 머리만 보내므로 로그 10줄에
    기대면 코멘트가 조정자에게 닿지 않는데, 트레이는 성공 줄을 받았다(태스크 리뷰 Important)."""
    import console
    cid, posts = busy_coordinator
    got = posts
    if state == "stopped":
        monkeypatch.setattr(sessguard, "proc_start", lambda pid: None)
        monkeypatch.setattr(dispatch, "agents_all",
                            lambda: [{"id": "cccccccc", "sid": SID_C, "cwd": str(tmp_path)}])
        got = []
        monkeypatch.setattr(dispatch, "resume_claude",
                            lambda sid, prompt, cwd: got.append(prompt) or (True, "woke"))
    monkeypatch.setattr(console, "_agent_rows", lambda: [])
    code, obj = console.code_inbox_send(_comment_payload(cid))
    kind = "글" if state == "live" else "깨움"
    assert (code, obj["ok"], obj["note"]) == (200, True,
                                              f"launched · cccccccc (1세대 이슈 조정 세션 — {kind})")
    assert len(got) == 1 and _isolate_dispatch_run_claude == []        # 새 세션은 없다
    text = got[0]
    assert "사용자가 보냄" in text and "사용자 말 아님" not in text
    assert "B 조각에 넣어라" in text and "이 함수부터 쪼개라" in text and "src/a.py:2-3" in text
    assert "코드 코멘트(/code)" in text


def test_a_code_comment_launch_on_an_ordinary_issue_is_unchanged(conn, monkeypatch,
                                                                 _isolate_dispatch_run_claude):
    """양 상태 — 일반 이슈의 「새 세션」은 전처럼 새 세션을 띄우고, 코멘트는 그 발사 프롬프트의 로그
    줄로 닿는다."""
    import console
    import preflight
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(console, "_agent_rows", lambda: [])
    iid = tracker.create(conn, "일반 이슈", size="M")
    code, obj = console.code_inbox_send(_comment_payload(iid))
    assert (code, obj["ok"], obj["note"]) == (200, True, "launched · deadbeef (코드 코멘트)")
    (args, _kw), = _isolate_dispatch_run_claude
    assert "B 조각에 넣어라" in args[0]


# ── 발사 카드는 서버가 읽는 칸만 그린다(최종 리뷰 I-2) ──────────────────────────
# 조정 이슈의 발사는 조정자 호출이라 서버의 조정 갈래는 글(prompt)과 model·effort 와 돌아갈 곳(back)만 읽는다.
# 카드가 방향·권한 모드·컨텍스트 상한·세 체크박스를 그리면 「권한 확인 생략」을 끄고 plan 을 골라도 조정자는
# skip_perms=True 로 뜬다(`coord._launch_new`) — 서버가 무시할 칸을 보여 주는 거짓 조작이다.

_NAME_RE = re.compile(r'name="([a-z_]+)"')
PLAIN_FIELDS = {"token", "prompt", "prompt_base", "mode", "model", "effort", "perm_mode", "ctx_max",
                "skip_perms", "notify"}   # 「자동 이어발사」 칸은 걷었다(이슈 #1481)        # prompt_base: 그린 전문의 지문(이슈 #847)
ONE_CLICK_FIELDS = {"back", "quick", "pf_seen", "fold"}   # 접이 폼은 머리 줄과 같은 한 번 누름이다(이슈 #1487) — `fold` 는 접이 표식
COORD_FIELDS = {"token", "back", "prompt", "model", "effort"}
ORDINARY_ONLY = PLAIN_FIELDS - COORD_FIELDS                      # 조정 갈래가 읽지 않는 칸 여섯


def _card(conn, iid):
    return _fold(conn, iid)


def test_the_two_launch_cards_draw_their_own_field_sets(conn, busy_coordinator):
    """한 테스트에서 두 카드의 칸 이름 집합을 함께 잰다 — 조정 카드는 서버가 읽는 칸만, 일반 카드는 종전 그대로."""
    cid, _posts = busy_coordinator
    plain = tracker.create(conn, "일반 이슈", size="M")
    assert set(_NAME_RE.findall(_card(conn, cid))) == COORD_FIELDS
    assert set(_NAME_RE.findall(_card(conn, plain))) == PLAIN_FIELDS | ONE_CLICK_FIELDS


class _Spy(dict):
    """폼 사전 — 핸들러가 `_f(form, key)` 로 읽은 키를 모은다."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.reads = set()

    def get(self, key, default=None):
        self.reads.add(key)
        return super().get(key, default)


def test_the_coordination_card_draws_exactly_what_the_server_reads(conn, busy_coordinator):
    """서버 경로가 실제로 읽는 폼 키를 센다(`_f(form, …)` 한 번씩) — 읽는데 안 그린 칸도, 그리는데 안 읽는 칸도 없다.
    토큰은 콘솔 라우트가 핸들러 앞에서 읽는다(`console.py` 의 /session 갈래)."""
    cid, posts = busy_coordinator
    form = _Spy({"token": ["T"], "prompt": ["A 부터"], "model": ["sonnet"], "effort": ["high"],
                 "back": ["/issues?state=open"]})
    code, _page, loc = issues.handle_session_launch(cid, form)
    assert code == 200 and loc.startswith(f"/issues/{cid}?back="), (code, loc)     # 성공 경로(back 까지 읽는다)
    assert form.reads | {"token"} == COORD_FIELDS == set(_NAME_RE.findall(_card(conn, cid)))
    assert not form.reads & ORDINARY_ONLY


def test_the_ordinary_fields_change_nothing_on_the_coordination_path(conn, busy_coordinator,
                                                                    call_kwargs):
    """카드에서 뺀 칸은 서버가 무시한다 — 함께 보내도 `coord.call` 의 인자도 돌아갈 곳도 같다. 빼도 잃는 조작이 없다."""
    cid, _posts = busy_coordinator
    base = {"token": ["T"], "prompt": ["A 부터"], "model": ["sonnet"], "effort": ["high"],
            "back": ["/issues?state=open"]}
    extras = {"mode": ["probe"], "perm_mode": ["plan"], "ctx_max": ["25"],
              "skip_perms": ["1"], "notify": ["1"], "prompt_base": ["0" * 64]}
    assert set(extras) == ORDINARY_ONLY
    first = issues.handle_session_launch(cid, dict(base))
    second = issues.handle_session_launch(cid, {**base, **extras})
    assert first == second and first[2].startswith(f"/issues/{cid}?back=")
    assert len(call_kwargs) == 2 and call_kwargs[0] == call_kwargs[1]
    assert call_kwargs[0]["text"] == "A 부터" and (call_kwargs[0]["model"], call_kwargs[0]["effort"]) == (
        "sonnet", "high")


def test_a_new_coordinator_always_starts_with_skip_perms(conn, busy_coordinator,
                                                        _isolate_dispatch_run_claude):
    """카드 문단 「조정자는 늘 권한 확인 생략으로 뜬다」가 참인지 서버로 잰다 — 권한 확인 생략을 끄고(체크박스
    부재) plan 과 조사만을 골라 보내도 새 조정자는 skip_perms=True 에 권한 모드 없음으로 뜬다."""
    cid, _posts = busy_coordinator
    conn.execute("DELETE FROM coord_slot")
    conn.commit()
    form = {"token": ["T"], "prompt": [""], "mode": ["probe"], "model": ["opus"], "effort": ["high"],
            "perm_mode": ["plan"], "ctx_max": ["25"]}
    code, _page, loc = issues.handle_session_launch(cid, form)
    assert loc.startswith(f"/issues/{cid}")
    (_args, kw), = _isolate_dispatch_run_claude
    assert kw["skip_perms"] is True and kw.get("perm_mode") is None


def test_the_coordination_card_says_what_the_call_does_and_the_ordinary_card_keeps_its_texts(
        conn, busy_coordinator):
    cid, _posts = busy_coordinator
    plain = tracker.create(conn, "일반 이슈", size="M")
    card, pcard = _card(conn, cid), _card(conn, plain)
    sentence = ("띄우기는 이슈 조정자 호출이다 · 모델·effort 는 새 세대를 띄울 때만 쓰인다 · "
                "이슈 조정 세션은 늘 권한 확인 생략으로 뜬다")
    assert f'<p class="meta">{sentence}</p>' in card and card.count('<p class="meta">') == 1
    assert card.count("<button") == 1 and "</span> 이슈 조정자 부르기</button>" in card
    assert '이슈 조정자에게 보낼 말 — 비우면 부르기만' in card and 'name="back" value=""' in card
    ordinary_only_texts = ("글을 손대지 않으면 방향에 맞는 전문으로 바꿔 보내고", "권한 모드를 plan 으로 고르면",
                           '<b class="danger">권한 확인 생략</b>', "폰 알림", "판부터 짜기(지금은 안 띄움)",
                           "컨텍스트 상한 70%", "처리 — 끝까지 하고 닫는다", "plan — 설계까지만")
    for text in ordinary_only_texts:
        assert text not in card, text
        assert text in pcard, text                             # 일반 카드는 그대로
    assert "</span> 이 옵션으로 띄우기</button>" in pcard and "이슈 조정자 부르기" not in pcard
    assert sentence not in pcard


def test_the_issue_page_draws_the_coordination_card_for_a_coordination_issue_only(conn, busy_coordinator):
    """상세 화면 전체를 거쳐도 같다 — 카드가 상세에 꽂히는 길(`render_issue_detail`)을 함께 잰다."""
    cid, _posts = busy_coordinator
    plain = tracker.create(conn, "일반 이슈", size="M")
    _code, page = issues.render_issue_detail("T", cid)
    assert "이슈 조정자 부르기" in page and 'name="skip_perms"' not in page and 'name="perm_mode"' not in page
    _code, page = issues.render_issue_detail("T", plain)
    assert "이슈 조정자 부르기" not in page and 'name="skip_perms"' in page and 'name="perm_mode"' in page
