"""이슈 #20018 판 2 — 자동 발사 문(`launchgate.block`)과 그 문을 지나는 길들.

앞 절은 까닭 일곱 × 길 여섯 표를 그대로 잰다. 뒤 절은 진짜 `issues._auto_launch` 로 장면을 잰다 — 예약 이슈는 남의 사건으로
날짜 전에 뜨지 않고, 날짜가 왔는데 막혔으면 깨운 것으로 적지 않아 풀린 다음 실행에 뜬다. 날짜는 오늘에서 센다."""
import ast
import datetime
import glob
import inspect
import os
import subprocess
import sys

import pytest

import acctroom
import batch
import chain_state
import dispatch
import issues
import launchgate
import merge_worker
import pan_ledger
import recheck
import reserve
import resvtime
import sessguard
import tracker
from helpers import capture_notes, notices_to_phone

BG = "aaaa1111"
OLD_BG = "dead0001"
SHA = "abc1234def5678"
BYS = ("queue", "date", "event", "own", "answer", "hand")


def _day(delta):
    return (datetime.date.today() + datetime.timedelta(days=delta)).isoformat()


def _md(delta):
    return _day(delta)[5:]


def _ledger(status):
    return (f"머리 글\n{pan_ledger.BEGIN}\n## 판 장부\n\n### 판 1/2 — 앞 판\n크기: M\n상태: 끝남 abc1234\n\n"
            f"### 판 2/2 — 뒤 판\n크기: M\n상태: {status}\n{pan_ledger.END}\n")


def _body(delta):
    """판 1 은 끝났고 판 2 가 `delta` 일 뒤를 기다리는 장부 — 예약 이슈의 본문."""
    return _ledger(f"기다림 {_day(delta)} — 조건")


def _issue(conn, *, state="open", tags="", body="", bg="", title="트랙", **kw):
    iid = tracker.create(conn, title, size="M", body=body, tags=tags, **kw)
    if state != "open":
        tracker.update(conn, iid, state=state)
    if bg:
        tracker.add_session(conn, iid, "t", bg_id=bg, claude_sid=f"sid-{bg}", origin="launch")
    return iid


def _decide(conn, iid, title="정할 것"):
    return tracker.add_decision(conn, iid, title=title, body=title)


def _answer(conn, did):
    return tracker.answer_decision(conn, did, answer="그대로", by="user")


def _block(conn, iid, by):
    return launchgate.block(conn, tracker.get(conn, iid), by=by)


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


# ── 표 — 까닭 일곱 × 길 여섯 ───────────────────────────────────────────

def _case(conn, key):
    """까닭 하나만 선 이슈와 그 까닭 글."""
    if key == "hold":
        return _issue(conn, state="hold"), "사람이 보류했다"
    if key == "arch":
        iid = _issue(conn)
        assert tracker.archive(conn, iid, _day(13))
        return iid, f"{_md(13)} 까지 보관 중이다"
    if key == "manual":
        return _issue(conn, tags=tracker.NO_LAUNCH_TAG), "사람이 띄울 판이다"
    if key == "ask":
        iid = _issue(conn)
        _decide(conn, iid)
        return iid, f"답을 기다리는 결정이 있다({iid}.1)"
    if key == "dblock":
        iid = _issue(conn)
        _decide(conn, iid)
        tracker.add_event(conn, "decision_block", issue_id=iid)
        return iid, "기한 넘긴 결정이 발사를 막고 있다"
    if key == "dep":
        dep, iid = _issue(conn, title="선행"), _issue(conn)
        assert tracker.add_dep(conn, iid, dep) is None
        return iid, f"선행 #{dep} 가 안 끝났다"
    if key == "recheck":                                # 다시 챙길 날 — 날짜가 지나도 잡혀 있다(이슈 #20147 규칙 가)
        iid = _issue(conn)
        assert tracker.recheck_restore(conn, iid, _day(-8), _day(-50), "제품 담당 확인", log=False)
        return iid, f"다시 챙길 날 {recheck.day(_day(-8))}이 걸려 있다"
    return _issue(conn, state="doing", body=_body(6)), f"{_md(6)} 예약이다"


BLOCKS = {                                              # 까닭마다 그 까닭에 막히는 길 — 나머지 길은 지나간다
    "hold": {"queue", "date", "event", "own", "answer"},
    "arch": {"queue", "date", "event", "own", "answer"},
    "manual": {"queue", "date", "event", "own"},
    "ask": {"queue", "date"},
    "dblock": {"queue", "date", "event", "own", "answer"},
    "dep": {"queue", "date"},
    "resv": {"queue", "event"},
    "recheck": {"queue", "date", "event", "own", "answer"},
}


@pytest.mark.parametrize("key", BLOCKS)
@pytest.mark.parametrize("by", BYS)
def test_reason_by_path_table(conn, key, by):
    iid, why = _case(conn, key)
    if key == "dblock" and by in BLOCKS["ask"]:         # 막는 결정은 열린 결정이라 앞의 까닭이 먼저 말한다
        why = f"답을 기다리는 결정이 있다({iid}.1)"
    assert _block(conn, iid, by) == (why if by in BLOCKS[key] else None)


def test_a_clean_issue_passes_every_path(conn):
    iid = _issue(conn)
    assert [_block(conn, iid, by) for by in BYS] == [None] * len(BYS)


def test_unknown_path_is_a_key_error(conn):
    with pytest.raises(KeyError):
        _block(conn, _issue(conn), "nope")
    with pytest.raises(KeyError):
        launchgate.block(conn, None, by="nope")


def test_reasons_come_in_the_planned_order(conn):
    """둘 넘게 막으면 앞 까닭이 이긴다 — 보류, 보관, 사람이 띄울 판, 결정, 선행, 예약."""
    dep = _issue(conn, title="선행")
    iid = _issue(conn, state="hold", tags=tracker.NO_LAUNCH_TAG, body=_body(6))
    tracker.archive(conn, iid, _day(13))
    did = _decide(conn, iid)
    tracker.add_dep(conn, iid, dep)
    seen = [_block(conn, iid, "queue")]
    for undo in (lambda: tracker.update(conn, iid, state="open"),
                 lambda: tracker.unarchive(conn, iid),
                 lambda: tracker.claim_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG),
                 lambda: _answer(conn, did),
                 lambda: tracker.update(conn, dep, state="done")):
        undo()
        seen.append(_block(conn, iid, "queue"))
    assert seen == ["사람이 보류했다", f"{_md(13)} 까지 보관 중이다", "사람이 띄울 판이다",
                    f"답을 기다리는 결정이 있다({iid}.1)", f"선행 #{dep} 가 안 끝났다", f"{_md(6)} 예약이다"]


@pytest.mark.parametrize("body", ["", _ledger("진행")], ids=["no-ledger", "ledger"])
@pytest.mark.parametrize("delta, woke, why, held", [
    (6, "", "{} 예약이다", {"queue", "event"}), (0, "", "{} 예약이다", {"queue", "event"}),
    (-3, "", "지난 예약이다({})", {"queue"}), (0, "backstop", "지난 예약이다({})", {"queue"})])
def test_a_row_reservation_stops_the_same_paths(conn, body, delta, woke, why, held):
    """이슈 행에 적은 예약도 장부 예약과 같은 길을 같은 말로 막는다 — 할 판이 남은 장부 위에서도 그렇다."""
    iid = _issue(conn, state="doing", body=body)
    assert tracker.resv_set(conn, iid, _day(delta), "조건") and (not woke or tracker.resv_woke(conn, iid, _day(delta), woke))
    assert {by: _block(conn, iid, by) for by in BYS} == {by: why.format(_md(delta)) if by in held else None for by in BYS}


def test_past_reservation_stops_only_the_queue(conn):
    """지난 예약은 사람이 누를 차례라 승인 대기열이 집지 않는다. 남의 사건은 앞날 예약에만 막힌다."""
    iid = _issue(conn, state="doing", body=_body(-3))
    assert _block(conn, iid, "queue") == f"지난 예약이다({_md(-3)})"
    assert [_block(conn, iid, by) for by in ("date", "event", "own", "answer")] == [None] * 4


def test_reservation_for_today_is_still_ahead_until_it_is_woken(conn):
    iid = _issue(conn, state="doing", body=_body(0))
    assert _block(conn, iid, "event") == f"{_md(0)} 예약이다"
    tracker.add_log(conn, iid, f"{pan_ledger.WAKE_TAG} 판 2 {_day(0)} — launched")
    assert _block(conn, iid, "event") is None


def test_decision_block_needs_the_event_the_open_state_and_an_unanswered_decision(conn):
    iid = _issue(conn)
    did = _decide(conn, iid)

    def blocked():
        return launchgate.decision_blocked(conn, tracker.get(conn, iid))
    assert not blocked()                                         # 막힌 사건이 없다
    tracker.add_event(conn, "decision_block", issue_id=iid)
    assert blocked()
    tracker.update(conn, iid, state="doing")
    assert not blocked()                                         # 진행은 막지 않는다 — 풀어 줄 사건이 없다
    tracker.update(conn, iid, state="open")
    _answer(conn, did)
    assert not blocked()                                         # 답한 순간 풀린다 — 배치가 푸는 사건을 안 기다린다
    tracker.add_event(conn, "decision_unblock", issue_id=iid)
    _decide(conn, iid, "새 결정")
    assert not blocked()                                         # 새 결정은 기한이 지나기 전에 막지 않는다


def test_old_machine_hold_is_not_a_human_hold_but_still_not_launched(conn):
    """판 2 앞의 기다림 보류 — 사람이 보류했다고 말하지 않고, 날짜 깨우기와 사람 손 말고는 여전히 띄우지 않는다."""
    iid = _issue(conn, state="hold", body=_body(6))
    tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=iid)
    assert _block(conn, iid, "event") == f"{_md(6)} 예약이다"
    assert _block(conn, iid, "own") == _block(conn, iid, "answer") == "판 기다림으로 보류 중이다"
    assert _block(conn, iid, "date") is None and _block(conn, iid, "hand") is None


def test_old_decision_hold_reads_as_a_hold(conn):
    iid = _issue(conn, state="hold")
    tracker.add_event(conn, "decision_block", issue_id=iid)
    assert _block(conn, iid, "event") == "사람이 보류했다"


def test_held_line_round_trips():
    line = launchgate.held_line("12-13 예약이다")
    assert line == "launch-held: 12-13 예약이다 (발사는 관제소에서)"
    assert launchgate.held_why(line) == "12-13 예약이다"
    assert launchgate.held_why("launch-blocked: 산 세션") is None and launchgate.held_why("launched · x") is None


def test_imports_stay_light():
    out = subprocess.run([sys.executable, "-c", "import sys, launchgate; print([m for m in "
                          "('issues','batch','flow','chain_state','console') if m in sys.modules])"],
                         capture_output=True, text=True, check=True,
                         cwd=os.path.dirname(os.path.abspath(launchgate.__file__)))
    assert out.stdout.strip() == "[]"


def _call_sites():
    """`_auto_launch(` 를 부르는 자리 — {(모듈, 함수): `by` 값}. 값이 글자가 아니면 식 그대로다."""
    root, out = os.path.dirname(os.path.abspath(launchgate.__file__)), {}
    for path in sorted(glob.glob(f"{root}/*.py") + glob.glob(f"{root}/plugins/*/*.py")):
        with open(path, encoding="utf-8") as f:
            src = f.read()
        if "_auto_launch(" not in src:
            continue
        for fn in [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef)]:
            for c in [n for n in ast.walk(fn) if isinstance(n, ast.Call)]:
                if "_auto_launch" in (getattr(c.func, "attr", ""), getattr(c.func, "id", "")):
                    by = next((k.value for k in c.keywords if k.arg == "by"), None)
                    out[os.path.basename(path)[:-3], fn.name] = by and (getattr(by, "value", None) or ast.unparse(by))
    return out


def _park_off_sites():
    """`_auto_launch(` 를 `acct_park=False` 로 부르는 자리 — {(모듈, 함수)}(이슈 #20259). 나머지 자리는 계정 까닭이면 맡긴다."""
    root, out = os.path.dirname(os.path.abspath(launchgate.__file__)), set()
    for path in sorted(glob.glob(f"{root}/*.py") + glob.glob(f"{root}/plugins/*/*.py")):
        with open(path, encoding="utf-8") as f:
            src = f.read()
        if "_auto_launch(" not in src:
            continue
        for fn in [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef)]:
            for c in [n for n in ast.walk(fn) if isinstance(n, ast.Call)]:
                if "_auto_launch" in (getattr(c.func, "attr", ""), getattr(c.func, "id", "")) and any(
                        k.arg == "acct_park" and isinstance(k.value, ast.Constant) and k.value.value is False
                        for k in c.keywords):
                    out.add((os.path.basename(path)[:-3], fn.name))
    return out


def test_park_off_sites():
    """맡기지 않는 자리 다섯 — 승인 대기열(tick 이 다시 고른다), 아침 발사(표식이 남아 다음 날 아침이 다시 고른다, 이슈 #20794), 판 밖 발사(`wait:slot` 이 맡는다), 조각 발사(조정자가 다시 띄운다),
    계정 여유 재개(다시 막히면 표식만 되달아 처음 맡긴 사건의 제자리를 지킨다 — 맡긴 회차를 띄우는 `_launch_parked` 에 넘긴다)."""
    assert _park_off_sites() == {("issues", "launch_ready_now"), ("issues", "_spawn_fire"),
                                 ("issues", "handle_coord_launch_api"), ("disposition", "_launch_one")}
    assert "acct_park=False" in inspect.getsource(batch.resume_on_acct) and "acct_park=True" in inspect.getsource(batch._pc_round)


def test_every_call_site_names_its_path():
    """발사 자리마다 길을 밝힌다 — 정본은 `tracker.launch_queue` 주석이다. 자리가 늘면 그 주석과 이 표를 함께 고친다."""
    assert _call_sites() == {
        ("issues", "launch_ready_now"): "queue", ("issues", "handle_close_api"): "event",
        ("issues", "_continue_round"): "own", ("issues", "handle_handoff_api"): "event",
        ("issues", "_spawn_fire"): "event", ("issues", "handle_coord_launch_api"): "own",
        ("batch", "resume_on_push"): "event", ("batch", "_launch_waiter"): "event",
        ("batch", "_wake_same_issue"): "by", ("batch", "_launch_round"): "answer",
        ("batch", "_launch_parked"): "d.get('by') or 'event'", ("console", "_launch_for_comment"): "hand",
        ("issues", "_wake_unblocked"): "event", ("settleflip", "_launch"): "answer",
        ("disposition", "_launch_one"): "queue"}


# ── 계정 여유(이슈 #20259) ────────────────────────────────────────────

ACCT = "계정 여유가 없다(a1 주간 {}%, 기준 {}%)"


def _room(pct, *, active=True, name="a1"):
    acctroom.publish([{"name": name, "weekly_pct": pct, "resets_at": None, "active": active}])


@pytest.mark.parametrize("by", BYS + ("daily",))
def test_acct_block_sees_only_the_automatic_paths(conn, by):
    _room(95)
    assert launchgate.acct_block(conn, by) == (ACCT.format(95, 90) if by in launchgate.ACCT_BYS else None)


def test_acct_block_boundary_off_and_unknown(conn):
    assert launchgate.acct_block(conn, "own") is None                  # 스냅숏 없음
    _room(90)
    assert launchgate.acct_block(conn, "own") == ACCT.format(90, 90)   # 경계값 = 기준이면 막는다
    _room(89)
    assert launchgate.acct_block(conn, "own") is None
    _room(100)
    tracker.setting_set(conn, "launch.acct_floor", "0")
    assert launchgate.acct_block(conn, "own") is None                  # 0 은 끔


def test_room_state_four_states_match_acct_block(conn):
    """예약 창 상태 줄과 계정 여유 재개가 읽는 판정(이슈 #20485 3-2) — `acct_block` 과 같은 잣대다."""
    def same():
        return bool(launchgate.acct_block(conn, "own")) == (launchgate.room_state(conn).state == "full")
    assert launchgate.room_state(conn) == launchgate.Room("unknown", None, "", 90, None) and same()     # 스냅숏 없음
    _room(97)
    tracker.setting_set(conn, "launch.acct_floor", "97")
    assert launchgate.room_state(conn)[:4] == ("full", 97, "a1", 97) and same()                       # 경계 = 기준이면 없음
    _room(4)
    assert launchgate.room_state(conn)[:4] == ("room", 4, "a1", 97) and same()
    tracker.setting_set(conn, "launch.acct_floor", "0")
    assert launchgate.room_state(conn) == launchgate.Room("off", None, "", 0, None) and same()


def test_acct_brake_is_not_part_of_block(conn):
    """`block()` 에 넣지 않는다(설계 4.2) — 고르는 쪽이 거기서 걸리면 `_auto_launch` 의 맡기기가 안 일어난다."""
    _room(100)
    iid = _issue(conn)
    assert [_block(conn, iid, by) for by in BYS] == [None] * len(BYS)


def test_acct_held_line_round_trips():
    why = ACCT.format(95, 90)
    line = launchgate.held_line(why)
    assert line == f"launch-held: {why} (여유가 돌아오면 관제소가 띄운다)"
    assert launchgate.held_why(line) == why
    assert launchgate.is_acct(why) and not launchgate.is_acct("12-13 예약이다") and not launchgate.is_acct(None)


def test_acct_held_line_for_a_caller_that_is_not_queued(conn):
    """맡기지도 다시 고르지도 않는 자리(조각 발사)는 「관제소가 띄운다」고 하지 않는다 — 부른 쪽이 다시 부른다(최종 리뷰 I2)."""
    why = ACCT.format(95, 90)
    line = launchgate.held_line(why, requeued=False)
    assert line == f"launch-held: {why} (맡기지 않았다 — 여유가 돌아온 뒤 다시 불러라)"
    assert "관제소가 띄운다" not in line and launchgate.held_why(line) == why
    assert launchgate.held_line("12-13 예약이다", requeued=False) == launchgate.held_line("12-13 예약이다")


# ── 장면 대역 ─────────────────────────────────────────────────────────

@pytest.fixture
def fired(monkeypatch):
    """진짜 `_auto_launch` 를 태우고 `run_claude` 만 대역이다 — 뜬 이슈 번호들."""
    seen = []

    def _run(prompt, seq, *a, issue_id=None, **k):
        seen.append(issue_id)
        return f"lbl-{seq}", 0, f"backgrounded · {len(seen):08x} · x"
    monkeypatch.setattr(dispatch, "run_claude", _run)
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    return seen


@pytest.fixture
def registry(monkeypatch):
    """레지스트리 대역 — 행을 넣으면 산 세션이다."""
    rows = []
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: list(rows))
    return rows


@pytest.fixture
def chats(monkeypatch):
    sent = []
    monkeypatch.setattr(dispatch, "post_chat", lambda sock, text, **k: sent.append((sock, text)) or "ok")
    monkeypatch.setattr(batch, "_decision_live_session",
                        lambda conn, iid, only=None: {"bg": BG, "sid": f"sid-{BG}", "sock": f"/tmp/{BG}.sock"})
    return sent


def _live(registry, bg=BG):
    registry.append({"sid": f"sid-{bg}", "bg": bg, "pid": 1, "status": "idle", "status_at": 0,
                     "sock": f"/tmp/{bg}.sock"})


def _wake(conn, delta):
    ok, line = batch.wake_waiting_pans(now=f"{_day(delta)}T08:00:00", conn=conn)
    assert ok
    return line


def _woken(conn, iid):
    return [t for t in _logs(conn, iid) if t.startswith((pan_ledger.WAKE_TAG, batch.ROW_WAKE_TAG))]


# ── `_auto_launch` 의 마지막 물음 ─────────────────────────────────────

def test_auto_launch_asks_the_gate_last_and_stays_quiet(conn, fired, registry, monkeypatch):
    sent = capture_notes(monkeypatch)
    iid = _issue(conn, state="doing", body=_body(6))
    before = _logs(conn, iid)
    assert issues._auto_launch(conn, iid, {}) == f"launch-held: {_md(6)} 예약이다 (발사는 관제소에서)"
    assert fired == [] and sent == [] and _logs(conn, iid) == before
    assert issues._auto_launch(conn, iid, {}, by="own").startswith("launched") and fired == [iid]


def test_hand_launch_passes_everything(conn, fired, registry):
    iid = _issue(conn, state="hold", tags=tracker.NO_LAUNCH_TAG, body=_body(6))
    assert issues._auto_launch(conn, iid, {}, by="hand").startswith("launched") and fired == [iid]


# ── 날짜가 왔는데 막혔다(facts F-3·F-4) ───────────────────────────────

PLACES = ("ledger", "row")             # 예약이 적힌 자리 — 판 장부의 기다림 판, 이슈 행의 칸(판 4)


def _due(conn, place, *, bg="", state="doing"):
    iid = _issue(conn, state=state, body=_body(0) if place == "ledger" else "", bg=bg)
    if place == "row":
        assert tracker.resv_set(conn, iid, _day(0), "조건")
    return iid


def _done_line(place, outcome):
    return f"{pan_ledger.WAKE_TAG} 판 2 {_day(0)} — {outcome}" if place == "ledger" else f"{batch.ROW_WAKE_TAG} {_md(0)} — {outcome}"


def _blocked_scene(conn, key, place="ledger"):
    """날짜가 오늘이고 까닭 하나가 막는 예약 이슈와 그것을 푸는 손."""
    iid = _due(conn, place, bg=OLD_BG)
    if key == "arch":
        tracker.archive(conn, iid, _day(5))
        return iid, lambda: tracker.unarchive(conn, iid)
    if key == "ask":
        did = _decide(conn, iid)
        return iid, lambda: _answer(conn, did)
    if key == "dep":
        dep = _issue(conn, title="선행")
        tracker.add_dep(conn, iid, dep)
        return iid, lambda: tracker.update(conn, dep, state="done")
    tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
    return iid, lambda: tracker.claim_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("key", ["arch", "ask", "dep", "manual"])
def test_a_blocked_date_is_not_spent_and_launches_on_the_run_after_unblocking(conn, fired, registry, key, place):
    iid, undo = _blocked_scene(conn, key, place)
    before = _logs(conn, iid)
    assert _wake(conn, 0) == "판 깨움 0건 · 전달 0 · 막힘 0 · 막혀서 미룸 1 · 사람 보류라 안 깨움 0"
    assert fired == [] and _logs(conn, iid) == before             # 깨움 줄도 `[잔여 본문]` 도 없다
    assert _wake(conn, 1).startswith("판 깨움 0건") and fired == []
    undo()
    assert _wake(conn, 2) == "판 깨움 1건 · 전달 0 · 막힘 0 · 막혀서 미룸 0 · 사람 보류라 안 깨움 0"
    assert fired == [iid] and _woken(conn, iid) == [_done_line(place, "launched")]
    assert _wake(conn, 3).startswith("판 깨움 0건") and fired == [iid]


@pytest.mark.parametrize("state", ["open", "doing"])
def test_a_row_reservation_launches_once_and_is_used_up(conn, fired, registry, state):
    """한 번도 안 띄운 이슈도 뜬다 — 옵션은 설정 기본이다. 뜬 예약은 끝나고, 그날 떴으니 「그 전에 떴다」는 줄은 없다."""
    iid = _due(conn, "row", state=state)
    assert _wake(conn, 0).startswith("판 깨움 1건 · 전달 0 · 막힘 0") and fired == [iid]
    row = tracker.get(conn, iid)
    assert (row["state"], row["resv_at"], row["resv_cond"], row["resv_woke"]) == ("doing", "", "", "")
    assert _woken(conn, iid) == [_done_line("row", "launched")] and not any(t.startswith("[예약] ") for t in _logs(conn, iid))
    assert any(t.startswith(f"{issues.CONTINUE_BODY_TAG} 예약한 때({resvtime.text(_day(0))})가 됐다") for t in _logs(conn, iid))
    assert _wake(conn, 0).startswith("판 깨움 0건") and _wake(conn, 1).startswith("판 깨움 0건") and fired == [iid]


def _kind(conn, iid):
    return chain_state.kind_of(conn, tracker.get(conn, iid), live=set())


def test_a_row_that_could_not_launch_is_a_past_reservation(conn, fired, registry, monkeypatch):
    """진짜 `_auto_launch` 의 프리플라이트 막힘 — 발사 실패(B1)가 아니라 지난 예약이고, 날마다 되풀이해 띄우지 않는다."""
    monkeypatch.setattr(issues.preflight, "check_body", lambda body: ([{"kind": "http", "ok": False}], "자원이 안 닿는다"))
    iid = _due(conn, "row", bg=OLD_BG)
    assert _wake(conn, 0).startswith("판 깨움 1건 · 전달 0 · 막힘 1") and fired == []
    got = _kind(conn, iid)
    assert (got["kind"], got["word"], got["short"]) == ("past", f"지난 예약 {_md(0)}", "프리플라이트 실패")
    assert tracker.get(conn, iid)["resv_woke"].startswith("blocked: launch-blocked: 프리플라이트 실패")
    assert _wake(conn, 1).startswith("판 깨움 0건")


def test_a_row_stopped_by_the_backstop_is_a_past_reservation(conn, fired, registry, monkeypatch):
    monkeypatch.setattr(issues, "rounds_since_landing", lambda conn, iid: issues.MAX_AUTO_CHAIN)
    iid = _due(conn, "row")
    _wake(conn, 0)
    _wake(conn, 1)
    assert fired == [] and _woken(conn, iid) == [_done_line("row", "backstop")]
    assert (_kind(conn, iid)["kind"], _kind(conn, iid)["short"]) == ("past", reserve.WHY_BACKSTOP)


def test_a_row_the_live_session_could_not_hear_is_a_past_reservation(conn, fired, registry, monkeypatch):
    """산 세션에 못 전했다 — 착지 깨우기의 머리로 적으면 「전달 실패」가 끊김(B1)으로 읽힌다."""
    monkeypatch.setattr(batch, "_decision_live_session", lambda conn, iid, only=None: None)
    iid = _due(conn, "row", bg=BG)
    _live(registry)
    assert _wake(conn, 0).startswith("판 깨움 1건 · 전달 0 · 막힘 1") and fired == []
    assert any("전달 실패" in t and t.startswith(batch.ROW_WAKE_TAG) for t in _logs(conn, iid))
    assert _kind(conn, iid)["kind"] == "past" and tracker.get(conn, iid)["resv_woke"] == "blocked"


def test_registry_outage_leaves_the_row_for_the_next_run(conn, fired, monkeypatch):
    def _rows(*a, **k):
        raise sessguard.RegistryError("폴더를 못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", _rows)
    iid = _due(conn, "row")
    assert _wake(conn, 0).startswith("판 깨움 1건 · 전달 0 · 막힘 1") and _woken(conn, iid) == []
    assert _logs(conn, iid)[0] == f"{batch.ROW_WAKE_FAIL_TAG} {_md(0)} — 세션 확인 실패, 띄우지 않음: 폴더를 못 읽음"
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    _wake(conn, 1)
    assert fired == [iid]


# ── 쓰인 예약 — 날짜 앞에 떴다 ────────────────────────────────────────

@pytest.mark.parametrize("by,state", [(b, s) for b in ("hand", "own", "answer") for s in ("open", "doing")] + [("hand", "hold")])
def test_a_launch_before_the_date_uses_the_row_reservation(conn, fired, registry, by, state):
    """남으면 그날 한 번 더 뜬다. 이미 진행이거나 자동 길이 보류를 만나 이르게 돌아가는 갈래에서도 비운다."""
    iid = _issue(conn, state=state)
    tracker.resv_set(conn, iid, _day(6), "조건")
    assert issues._auto_launch(conn, iid, {}, by=by).startswith("launched")
    assert tracker.get(conn, iid)["resv_at"] == "" and _logs(conn, iid).count(f"[예약] {_md(6)} 예약은 그 전에 떠서 끝났다") == 1


def test_a_ledger_reservation_survives_an_early_launch(conn, fired, registry):
    iid = _issue(conn, state="doing", body=_body(6))
    assert issues._auto_launch(conn, iid, {}, by="hand").startswith("launched")
    assert reserve.of(conn, tracker.get(conn, iid)).at == _day(6) and not any("[예약]" in t for t in _logs(conn, iid))


def test_old_machine_hold_is_released_to_doing_even_when_blocked(conn, fired, registry):
    """옛 보류를 열림으로 풀면 담당이 클로드인 이슈를 승인 대기열이 집는다 — 진행으로 푼다."""
    iid = _issue(conn, state="hold", body=_body(0))
    tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=iid)
    tracker.archive(conn, iid, _day(5))
    _wake(conn, 0)
    assert tracker.get(conn, iid)["state"] == "doing" and fired == [] and _woken(conn, iid) == []
    tracker.unarchive(conn, iid)
    _wake(conn, 1)
    assert fired == [iid]


@pytest.mark.parametrize("place", PLACES)
def test_a_live_session_hears_the_date_even_when_the_gate_would_hold(conn, fired, registry, chats, place):
    """산 세션이 있으면 문을 묻지 않고 전한다 — 그 세션이 조건을 재고 판을 잇는다."""
    iid = _due(conn, place, bg=BG)
    _decide(conn, iid)
    _live(registry)
    assert _wake(conn, 0).startswith("판 깨움 1건 · 전달 1")
    assert fired == [] and len(chats) == 1
    assert _woken(conn, iid)[0] == _done_line(place, "delivered")
    assert _wake(conn, 1).startswith("판 깨움 0건") and len(chats) == 1 and tracker.get(conn, iid)["resv_at"] == ""


def test_missed_reservation_says_when_it_launches_next(conn):
    iid = _issue(conn, state="doing", body=_body(-2))
    assert reserve.of(conn, tracker.get(conn, iid)).why == "그때 안 떴다 · 막은 것이 풀리면 10분 안에 뜬다"     # 10분 tick(이슈 #20485 3-2)


# ── 착지(facts F-5) ───────────────────────────────────────────────────

def _land(conn, iid):
    rid = tracker.merge_req_create(conn, iid, "i1-a", "초록")
    tracker.merge_req_mark(conn, rid, "merged", f"{SHA[:10]} 머지 완료")
    return tracker.merge_req(conn, rid)


def _self_lines(conn, iid):
    return [t for t in _logs(conn, iid) if t.startswith(batch.SELF_RESUME_TAG)]


@pytest.mark.parametrize("live", [False, True])
def test_own_landing_does_not_launch_a_reserved_issue(conn, fired, registry, chats, monkeypatch, live):
    """장부만 있는 예약 이슈에 제 머지가 착지했다 — 띄우지도 산 세션에 전하지도 않고 로그 한 줄뿐이다."""
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    iid = _issue(conn, state="doing", body=_body(6), bg=BG)
    if live:
        _live(registry)
    row = _land(conn, iid)
    before = len(_logs(conn, iid))
    merge_worker._resume_waiters(conn, row, SHA)
    assert fired == [] and chats == [] and sent == []
    assert _self_lines(conn, iid) == [
        f"{batch.SELF_RESUME_TAG} 머지 {SHA[:10]} 착지 · held — {_md(6)} 예약이다, 띄우지 않았다"]
    assert len(_logs(conn, iid)) == before + 1                    # 머지 워커의 「[머지 재개 실패]」 꼬리가 없다


def test_own_merge_wait_beats_the_reservation(conn, fired, registry):
    iid = _issue(conn, state="doing", body=_body(6), bg=OLD_BG)
    row = _land(conn, iid)
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=iid, bg_id=OLD_BG, detail=str(row["id"]))
    tracker.add_issue_tag(conn, iid, "wait:merge")
    merge_worker._resume_waiters(conn, row, SHA)
    assert fired == [iid] and _self_lines(conn, iid)[0].split(" · ")[1].startswith("launched")


def test_own_landing_held_by_archive_still_reaches_a_live_session(conn, fired, registry, chats):
    """예약이 아닌 까닭은 새 회차만 막는다 — 일하는 산 세션은 착지 소식을 받는다."""
    iid = _issue(conn, state="doing", body=_ledger("진행"), bg=BG)
    tracker.archive(conn, iid, _day(5))
    _live(registry)
    assert batch.resume_on_merge(iid, SHA, conn=conn, pan=1).own == "delivered"
    assert len(chats) == 1 and fired == []


# ── 막힌 채 들어온 자기 머지 ── 되돌린 대기는 「올 머지」가 아니다 ─────────

def _held_landing(conn, why):
    """자기 머지를 기다리던 이슈의 머지가 막힌 채 들어왔다 — 대기를 되돌려 `wait:merge` 가 다시 서 있다."""
    iid = _issue(conn, state="doing", body=_ledger("진행"), bg=OLD_BG)
    if why == "arch":
        tracker.archive(conn, iid, _day(5))
    else:
        tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
    failed = tracker.merge_req_create(conn, iid, "i1-a", "초록")
    tracker.merge_req_mark(conn, failed, "failed", "red")        # 같은 브랜치를 다시 올려 들어왔다 — 기다린 번호와 다르다
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=iid, bg_id=OLD_BG, detail=str(failed))
    tracker.add_issue_tag(conn, iid, "wait:merge")
    merge_worker._resume_waiters(conn, _land(conn, iid), SHA)
    assert "wait:merge" in tracker.get(conn, iid)["tags"]
    return iid


@pytest.mark.parametrize("why", ["arch", "manual"])
def test_an_answer_launches_past_a_merge_that_already_landed(conn, fired, registry, why):
    iid = _held_landing(conn, why)
    assert fired == []
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    _answer(conn, _decide(conn, iid))
    tracker.unarchive(conn, iid)
    status, line = batch.resume_on_decision(conn, iid, by="user", source="web")
    assert status == "launched" and fired == [iid], line
    assert "wait:merge" not in (tracker.get(conn, iid)["tags"] or "")


def test_an_answer_still_waits_for_an_own_merge_that_has_not_landed(conn, fired, registry):
    iid = _issue(conn, state="doing", body=_ledger("진행"), bg=OLD_BG, tags="wait:merge," + tracker.WAIT_DECISION_TAG)
    rid = tracker.merge_req_create(conn, iid, "i1-a", "초록")
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=iid, bg_id=OLD_BG, detail=str(rid))
    _answer(conn, _decide(conn, iid))
    assert batch.resume_on_decision(conn, iid, by="user", source="web")[0] == "waiting" and fired == []
    issues._mark_doing(conn, iid)                                  # 사람이 띄워도 아직 올 머지의 대기는 남는다
    assert "wait:merge" in tracker.get(conn, iid)["tags"]


def test_a_spent_merge_wait_does_not_beat_a_later_reservation(conn, fired, registry):
    iid = _held_landing(conn, "arch")
    tracker.unarchive(conn, iid)
    assert issues._auto_launch(conn, iid, {}, by="hand").startswith("launched")
    assert "wait:merge" not in (tracker.get(conn, iid)["tags"] or "")
    fired.clear()
    tracker.update(conn, iid, body=_body(6))                       # 그 회차가 6일 뒤로 예약하고 고침 머지를 올렸다
    merge_worker._resume_waiters(conn, _land(conn, iid), "fedcba9876543")
    assert fired == [] and f"{_md(6)} 예약이다" in _self_lines(conn, iid)[0]


def test_another_merge_does_not_wake_it_and_says_why(conn, fired, registry):
    parent = _issue(conn, title="앞 이슈", state="doing")
    iid = _held_landing(conn, "manual")
    tracker.add_dep(conn, iid, parent)
    waiting, held = batch.merge_waiters(conn, parent)
    assert waiting == [] and [r["hold_why"] for r in held] == ["제 머지는 이미 들어왔다 — 사람이 띄울 차례다"]


# ── 남의 사건 — push·남의 머지·자리 ───────────────────────────────────

def test_push_and_other_merge_do_not_launch_a_reserved_issue(conn, fired, registry):
    parent = _issue(conn, title="앞 이슈", state="doing")
    push = _issue(conn, state="doing", body=_body(6), tags="wait:push")
    merge = _issue(conn, state="doing", body=_body(6), tags="wait:merge", parent_id=parent)
    waiting, held = batch.push_waiters(conn)
    assert waiting == [] and [(r["id"], r["hold_why"]) for r in held] == [(push, f"{_md(6)} 예약이다")]
    waiting, held = batch.merge_waiters(conn, parent)
    assert waiting == [] and [(r["id"], r["hold_why"]) for r in held] == [(merge, f"{_md(6)} 예약이다")]
    assert batch.resume_on_merge(parent, SHA, conn=conn)[0] == 0 and fired == []
    assert f"{_md(6)} 예약이다 — 깨우지 않는다(태그 유지)" in _logs(conn, merge)[0]
    assert "wait:merge" in tracker.get(conn, merge)["tags"]


def test_a_missed_wake_retried_later_still_asks_the_gate(conn, fired, registry, monkeypatch):
    """산 세션에 못 전한 머지 깨우기를 5분마다 다시 미는 길(이슈 #20031)도 예약 전에는 안 띄우고, 막혔다고 그만두지 않는다."""
    parent = _issue(conn, title="앞 이슈", state="doing")
    iid = _issue(conn, state="doing", body=_body(6), tags="wait:merge", parent_id=parent)
    batch._note_missed_wake(conn, iid, "failed", parent, SHA, "i1-a", 0)
    assert batch.retry_missed_wakes(conn)["launched"] == 0 and fired == []
    tracker.update(conn, iid, body=_ledger("진행"))
    real = issues._auto_launch
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: launchgate.held_line("12-13 예약이다"))     # 고른 뒤 막혔다
    assert batch.retry_missed_wakes(conn) == {"delivered": 0, "launched": 0, "failed": 0, "waiting": 1}
    assert "wait:merge" in tracker.get(conn, iid)["tags"] and _logs(conn, iid)[0].startswith("[머지 재개 보류]")
    monkeypatch.setattr(issues, "_auto_launch", real)
    assert batch.retry_missed_wakes(conn)["launched"] == 1 and fired == [iid]


def test_an_open_decision_does_not_stop_an_event(conn):
    """기본값 결정을 열어 둔 채 잇는 것이 정상 길이다 — push·머지 재개는 열린 결정을 안 본다."""
    iid = _issue(conn, state="doing", tags="wait:push")
    _decide(conn, iid)
    assert [r["id"] for r in batch.push_waiters(conn)[0]] == [iid]


def test_old_machine_hold_without_a_date_is_not_woken_by_events(conn):
    iid = _issue(conn, state="hold", body=_ledger("진행"), tags="wait:push")
    tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=iid)
    waiting, held = batch.push_waiters(conn)
    assert waiting == [] and [r["hold_why"] for r in held] == ["판 기다림으로 보류 중이다"]


def test_push_held_at_the_last_moment_is_not_a_failure(conn, registry, monkeypatch):
    """고른 뒤 막혔다(그새 예약을 걸었다) — 연속 실패로 세지 않고 태그를 둔다."""
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: launchgate.held_line("12-13 예약이다"))
    monkeypatch.setattr(batch.repos, "repo_key_for", lambda conn, iid: "edge")
    iid = _issue(conn, state="doing", tags="wait:push")
    tracker.repo_push_set(conn, "edge", "f" * 40)
    for n in range(batch.PUSH_FAIL_OFF + 1):
        batch.resume_on_push(tip=f"{n}" * 40, repo="edge")
    logs = _logs(conn, iid)
    assert len(logs) == batch.PUSH_FAIL_OFF + 1 and all(t.startswith("[push 재개 보류]") for t in logs), logs
    assert batch._push_fail_streak(conn, iid) == 0 and "wait:push" in tracker.get(conn, iid)["tags"]
    assert chain_state.kind_of(conn, tracker.get(conn, iid), live=set())["kind"] == "wait"     # B1 이 아니다


def test_merge_held_at_the_last_moment_is_not_a_failure(conn, registry, monkeypatch):
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: launchgate.held_line("12-13 예약이다"))
    parent = _issue(conn, title="앞 이슈", state="doing")
    iid = _issue(conn, state="doing", tags="wait:merge", parent_id=parent)
    batch.resume_on_merge(parent, SHA, conn=conn)
    assert _logs(conn, iid)[0].startswith("[머지 재개 보류]") and "wait:merge" in tracker.get(conn, iid)["tags"]


def test_slot_waiter_with_a_reservation_waits_silently(conn):
    iid = tracker.create(conn, "판 밖", size="S", tags=f"{issues.SPAWN_TAG},{tracker.WAIT_SLOT_TAG}")
    assert [r["id"] for r in batch.slot_waiters(conn)] == [iid]
    before = _logs(conn, iid)
    tracker.update(conn, iid, body=_body(6))
    assert batch.slot_waiters(conn) == [] and _logs(conn, iid) == before


def test_slot_tag_comes_back_when_held_at_the_last_moment(conn, monkeypatch):
    """발사 앞에서 뗀 자리 표식을 되단다 — 안 달면 막은 것이 풀려도 다시 볼 사건이 없다."""
    sent = capture_notes(monkeypatch)
    monkeypatch.setattr(issues, "_launch_agents", lambda: [])
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: launchgate.held_line("12-13 예약이다"))
    iid = tracker.create(conn, "판 밖", size="S", tags=f"{issues.SPAWN_TAG},{tracker.WAIT_SLOT_TAG}")
    assert batch.resume_on_slot()[0] == 0
    assert tracker.WAIT_SLOT_TAG in tracker.get(conn, iid)["tags"]
    assert sent == [] and not any("실패" in t for t in _logs(conn, iid))


# ── 승인 대기열 ───────────────────────────────────────────────────────

def _approved(conn, **kw):
    tracker.set_src("web", "판정 칸")
    try:
        return tracker.create(conn, "승인됨", size="S", owner="claude", **kw)
    finally:
        tracker.clear_src()


@pytest.mark.parametrize("place", ["ledger", "row"])
@pytest.mark.parametrize("delta,word", [(6, "예약"), (-3, "지난 예약")])
def test_queue_never_picks_a_reservation(conn, delta, word, place):
    iid = _approved(conn, body=_body(delta) if place == "ledger" else "")
    if place == "row":
        tracker.resv_set(conn, iid, _day(delta), "")
    row, chip = tracker.get(conn, iid), ("wait", f"{word} {_md(delta)}")
    assert tracker.triage_chip(row, [], []) == chip
    assert tracker.triage_chip({**row, "owner": ""}, [], []) == chip                # 담당을 묻기 앞이다
    assert tracker.triage_chip({**row, "owner": "claude"}, [{"title": "정할 것"}], []) == ("mine", "정할 것")   # 답할 것이 먼저다
    assert tracker.triage_chip({**row, "tags": tracker.NO_LAUNCH_TAG}, [], []) == ("mine", "사람이 띄울 판")
    assert tracker.launch_queue(conn) == []


def test_chip_ignores_the_reservation_of_closed_and_held_rows_and_a_missing_body():
    row = {"state": "done", "owner": "claude", "tags": "", "body": _body(6)}
    assert tracker.triage_chip(row, [], []) == ("ready", "")
    assert tracker.triage_chip({**row, "state": "hold"}, [], []) == ("mine", "보류")
    assert tracker.triage_chip({"state": "open", "owner": "claude", "tags": ""}, [], []) == ("ready", "")
    row = {"state": "done", "owner": "claude", "tags": "", "body": "", "resv_at": _day(6)}
    assert tracker.triage_chip(row, [], []) == ("ready", "")
    assert tracker.triage_chip({**row, "state": "hold"}, [], []) == ("mine", "보류")


def test_queue_held_at_the_last_moment_gives_the_claim_back(conn, monkeypatch):
    """고른 뒤 막힌 것은 발사 실패가 아니다 — 선점만 풀고 보류도 표식도 로그도 없이 다음 tick 을 기다린다."""
    monkeypatch.setattr(issues, "_launch_agents", lambda: [])
    first, second = _approved(conn), _approved(conn)
    monkeypatch.setattr(issues, "_auto_launch", lambda conn, iid, *a, **k: (
        launchgate.held_line("12-13 예약이다") if iid == first else "launched · 0a1b2c34"))
    before = _logs(conn, first)
    n, text = batch.fill_launch_queue()
    assert n == 1 and f"#{first} 대기 — 12-13 예약이다" in text and f"#{second} launched" in text     # tick 이 안 멈춘다
    row = tracker.get(conn, first)
    assert (row["state"], row["tags"]) == ("open", "") and _logs(conn, first) == before


def test_held_line_rules_out_a_spawned_session():
    assert issues._spawn_ruled_out(launchgate.held_line("12-13 예약이다"))


# ── 세션이 잇는 길 ────────────────────────────────────────────────────

def _chain(conn, **kid):
    """닫을 판과 그 다음 판 — 닫기 문지기를 지나게 리포트 행을 단다."""
    a = _issue(conn, title="판 1", bg=BG)
    b = _issue(conn, title="판 2", parent_id=a, **kid)
    conn.execute("INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)",
                 (a, "결과 리포트", 1, "2026-08-15T00:00:00"))
    conn.commit()
    return a, b


def test_close_does_not_launch_a_reserved_next_pan(conn, fired, registry, monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    a, b = _chain(conn, body=_body(6))
    code, out = issues.handle_close_api(a, "판 1 끝", end="완료")
    assert code == 200 and f"next: #{b}" in out and f"next-held: {_md(6)} 예약이다" in out
    assert fired == [] and "확인 후 발사해라" not in str([vars(n) if hasattr(n, "__dict__") else n for n in sent])


def test_close_keeps_the_words_for_no_launch(conn, fired, registry, monkeypatch):
    capture_notes(monkeypatch)
    a, _b = _chain(conn, tags=tracker.NO_LAUNCH_TAG)
    out = issues.handle_close_api(a, "판 1 끝", end="완료")[1]
    assert "next-manual: 사람이 띄울 판이라" in out and "next-held" not in out and fired == []


@pytest.mark.parametrize("key", ["hold", "arch", "dblock"])
def test_continue_round_says_why_it_did_not_launch(conn, fired, registry, key):
    iid, why = _case(conn, key)
    assert issues._continue_round(conn, iid, BG) == f"미발사 — {why}(발사는 관제소에서)" and fired == []


def test_continue_round_launches_over_a_reservation(conn, fired, registry):
    iid = _issue(conn, state="doing", body=_body(6))
    assert issues._continue_round(conn, iid, "").startswith("launched") and fired == [iid]


def test_wait_merge_refusal_names_the_real_reason(conn):
    def said(iid):
        return issues._wait_merge_refusal(conn, tracker.get(conn, iid))
    hold = said(_case(conn, "hold")[0])
    assert "사람이 보류했다" in hold and "결정" not in hold            # 결정에 답해도 사람 보류는 안 풀린다
    assert "기한 넘긴 결정이 발사를 막고 있다" in said(_case(conn, "dblock")[0])
    assert "보관 중이다" in said(_case(conn, "arch")[0])
    assert said(_issue(conn, tags=tracker.NO_LAUNCH_TAG)) == ""          # 이 명령이 그 표식을 뗀다
    assert said(_issue(conn, body=_body(6))) == ""                       # 자기 머지 대기는 예약을 이긴다


# ── 사람의 답 ─────────────────────────────────────────────────────────

def test_an_answer_launches_a_decision_blocked_open_issue_at_once(conn, fired, registry):
    """결정 차단이 상태를 안 쓰면(`open`) 답한 순간 바로 뜬다 — 배치가 푸는 tick 을 안 기다리고, 앞날 예약도 이긴다."""
    iid = _issue(conn, body=_body(6), tags=tracker.WAIT_DECISION_TAG, bg=OLD_BG)
    did = _decide(conn, iid)
    tracker.add_event(conn, "decision_block", issue_id=iid)
    _answer(conn, did)
    assert batch.resume_on_decision(conn, iid, by="user", source="answer")[0] == "launched"
    assert fired == [iid]


def test_an_answer_held_at_the_last_moment_keeps_the_mark_without_a_failure(conn, registry, monkeypatch):
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: launchgate.held_line("사람이 보류했다"))
    iid = _issue(conn, tags=tracker.WAIT_DECISION_TAG, bg=OLD_BG)
    status, line = batch.resume_on_decision(conn, iid, by="user", source="answer")
    assert status == "skipped" and line.startswith("[결정 재개 안 함] 사람이 보류했다")
    assert tracker.WAIT_DECISION_TAG in tracker.get(conn, iid)["tags"]
