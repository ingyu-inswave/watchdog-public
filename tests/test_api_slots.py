"""API 자리의 줄(이슈 #20731) — 자리가 없는 자동 발사는 계정 여유와 같은 줄(`wait:api`)에 서고, 자리가 나면 배치 tick 이 한 번 띄운다.
Claude 계정 여유와 API 자리는 서로의 이슈를 막지 않는다. 세는 일은 구동기 몫이라(`plugins/apirun/tests/test_ar_slots.py`) 여기서는 가짜다."""
import json

import pytest

import batch
import chain_state
import dispatch
import driver
import flow
import issuegroup
import issues
import launchgate
import merge_worker
import next_view
import notify
import resvact
import sessguard
import sessionchat
import sessionlist
import tracker
from test_driver_model import API_MODEL, CLAUDE_MODEL, _full, _issue, _jobs, _queued, _set, idle, world  # noqa: F401
from test_driver_route import _no_claude, broken, fake  # noqa: F401 — 픽스처

API, ACCT = tracker.WAIT_API_TAG, tracker.WAIT_ACCT_TAG
WHY = f"{driver.FULL_HEAD}(살아 있는 세션 1개, 동시 세션 수 1개)"
HELD = f"launch-held: {WHY} (API 자리가 나면 관제소가 띄운다)"


@pytest.fixture
def seats(world, monkeypatch):  # noqa: F811
    """자리를 세는 가짜 구동기. `cap` 이 상한이고, `blind` 면 물을 때는 자리가 있다 하고 띄울 때 진다."""
    world.cap, world.blind = 1, False
    kind, begin = type(world.api), type(world.api).start

    def full(_self, spare=(), ahead=0):
        live = [r["bg"] for r in world.api.live()]
        n = sum(bg not in spare for bg in live)
        ahead = ahead if n == len(live) else 0
        line = f", 먼저 줄 선 것 {ahead}개" if ahead else ""
        return "" if n + ahead < world.cap else f"{driver.FULL_HEAD}(살아 있는 세션 {n}개{line}, 동시 세션 수 {world.cap}개)"

    def start(self, prompt, seq, **kw):
        if why := full(self):
            return driver.Started(seq, 1, f"API 세션을 못 띄웠다 — {why}", "")
        return begin(self, prompt, seq, **kw)
    monkeypatch.setattr(kind, "full", lambda self, spare=(), ahead=0: "" if world.blind else full(self, spare, ahead), raising=False)
    monkeypatch.setattr(kind, "start", start)
    _set(world.conn, "both")
    return world


def _take(w):
    """다른 세션이 자리를 쥔다 → 그 세션의 id8."""
    got = w.api.start("안녕", "other", cwd="/tmp", model=API_MODEL)
    assert got.rc == 0
    w.went()
    return got.id8


def _free(w, id8):
    w.api.stop(id8)
    w.went()


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _events(conn, iid):
    return [(r["id"], json.loads(r["detail"])) for r in conn.execute(
        "SELECT id, detail FROM session_event WHERE issue_id=? AND kind=? ORDER BY id", (iid, tracker.ACCT_WAIT_EV))]


@pytest.fixture
def sent(monkeypatch):
    got = []
    monkeypatch.setattr(notify, "_dispatch", lambda note: got.append(note) or True)
    return got


# ── 줄에 서고 풀리기 ──

@pytest.mark.parametrize("by", ["own", "event", "date", "answer", "hand"])
def test_a_launch_without_a_slot_waits_and_starts_by_itself_once(seats, by, sent):
    conn = seats.conn
    other = _take(seats)
    iid = _issue(conn, API_MODEL)
    assert issues._auto_launch(conn, iid, {"skip_perms": 1}, by=by, why="시험") == HELD
    assert issues._auto_launch(conn, iid, {"skip_perms": 1}, by=by, why="시험") == HELD
    assert seats.went() == "" and API in _tags(conn, iid) and ACCT not in _tags(conn, iid)
    assert [t for t in _logs(conn, iid) if WHY in t] == [f"{issues.API_WAIT_HEAD} {WHY} — API 자리가 나면 관제소가 다시 띄운다"]
    (_id, ev), = _events(conn, iid)
    assert (ev["by"], ev["why"], ev["last"]) == (by, "시험", {"skip_perms": 1})
    before = _logs(conn, iid)
    assert batch.resume_on_acct() == (0, "") and _logs(conn, iid) == before and API in _tags(conn, iid)
    _free(seats, other)
    n, said = batch.resume_on_acct()
    assert (n, seats.went()) == (1, "api"), said
    assert API not in _tags(conn, iid) and f"[API 자리 재개] 자리가 나 띄웠다({by})" in _logs(conn, iid)
    assert batch.resume_on_acct() == (0, "") and seats.went() == "" and sent == []


def test_api_only_console_waits_too(seats):
    conn = seats.conn
    _set(conn, "api")
    other, iid = _take(seats), _issue(conn)
    assert issues._auto_launch(conn, iid, {}, by="own") == HELD and API in _tags(conn, iid)
    _free(seats, other)
    assert batch.resume_on_acct()[0] == 1 and seats.went() == "api"


def test_losing_the_last_slot_parks_instead_of_failing(seats, sent):
    """물을 때는 있던 자리를 다른 쪽이 먼저 잡았다."""
    conn, iid = seats.conn, _issue(seats.conn, API_MODEL)
    other, seats.blind = _take(seats), True
    assert issues._auto_launch(conn, iid, {}, by="own", caller="", why="시험") == HELD
    assert API in _tags(conn, iid) and len(_events(conn, iid)) == 1
    first = _events(conn, iid)
    n, said = batch.resume_on_acct()                # 또 진다
    assert (n, seats.went()) == (0, "") and API in _tags(conn, iid) and _events(conn, iid) == first, said
    assert not any("재개 실패]" in t for t in _logs(conn, iid)) and sent == []
    _free(seats, other)
    assert batch.resume_on_acct()[0] == 1


def test_a_person_takes_over_the_place_in_the_line(seats):
    """줄에 선 이슈에 사람이 답했다. 자리는 그대로고, 뜰 때는 사람의 길로 뜬다."""
    conn, iid = seats.conn, _issue(seats.conn, API_MODEL)
    _take(seats)
    issues._auto_launch(conn, iid, {}, by="event", why="push 재개")
    (first, _d), = _events(conn, iid)
    issues._auto_launch(conn, iid, {}, by="answer", why="결정 답")
    issues._auto_launch(conn, iid, {}, by="event", why="push 재개")          # 기계는 못 바꾼다
    (again, d), = _events(conn, iid)
    assert again == first and (d["by"], d["why"]) == ("answer", "결정 답")


# ── 두 까닭은 서로를 막지 않는다 ──

def _line(w, models):
    """Claude 계정도 API 자리도 없는 때 맡긴 이슈들."""
    out = []
    for m in models:
        out.append(_issue(w.conn, m))
        assert issues._auto_launch(w.conn, out[-1], {}, by="own").startswith("launch-held")
    return out


def test_full_accounts_do_not_hold_api_rows(seats):
    conn = seats.conn
    _full()
    other = _take(seats)
    claude, api = _line(seats, [CLAUDE_MODEL, API_MODEL])
    assert ACCT in _tags(conn, claude) and API in _tags(conn, api)
    _free(seats, other)
    assert batch.resume_on_acct()[0] == 1 and seats.went() == "api"
    assert ACCT in _tags(conn, claude) and API not in _tags(conn, api)


def test_no_slot_does_not_hold_claude_rows(seats, monkeypatch):
    import acctroom
    conn = seats.conn
    _full()
    _take(seats)
    *api, claude = _line(seats, [API_MODEL] * (batch.ACCT_RESUME_MAX + 1) + [CLAUDE_MODEL])
    acctroom.publish([{"name": "a1", "weekly_pct": 5, "resets_at": None, "active": True}])
    seats.blind = True                              # 앞의 것들이 띄우다 져도 한 차례의 몫을 안 먹는다
    assert batch.resume_on_acct()[0] == 1 and seats.went() == "claude"
    assert ACCT not in _tags(conn, claude) and all(API in _tags(conn, i) for i in api)


def test_the_mark_follows_the_reason(seats):
    """맡긴 뒤 모델을 바꿨다. 기다리는 까닭이 바뀌면 표식도 바뀐다."""
    conn = seats.conn
    _full()
    _take(seats)
    a, b = _line(seats, [CLAUDE_MODEL, API_MODEL])
    tracker.set_launch_preset(conn, a, model=API_MODEL)
    tracker.set_launch_preset(conn, b, model=CLAUDE_MODEL)
    assert batch.resume_on_acct() == (0, "")
    assert (API in _tags(conn, a), ACCT in _tags(conn, a), API in _tags(conn, b), ACCT in _tags(conn, b)) == (True, False, False, True)


def test_a_room_reservation_waits_for_a_slot_without_losing_itself(seats):
    import reserve
    conn, iid = seats.conn, _issue(seats.conn, API_MODEL)
    other = _take(seats)
    tracker.add_issue_tag(conn, iid, ACCT)
    tracker.add_event(conn, tracker.ACCT_WAIT_EV, issue_id=iid, detail=json.dumps(
        {"by": "date", "why": "계정 여유 예약", "wake": {"k": 0, "date": "", "room": 1, "cond": ""}}))
    for seats.blind in (False, True):
        assert batch.resume_on_acct()[0] == 0 and seats.went() == ""
        assert reserve.room(conn, tracker.get(conn, iid)) is not None
        assert len({API, ACCT} & set(_tags(conn, iid))) == 1
    _free(seats, other)
    assert batch.resume_on_acct()[0] == 1 and not {API, ACCT} & set(_tags(conn, iid))


# ── 다시 고르는 길 ──

def test_queue_and_spawn_skip_api_rows_without_marking_them(seats, idle):  # noqa: F811
    conn = seats.conn
    other = _take(seats)
    api, claude = _queued(conn, API_MODEL), _queued(conn, CLAUDE_MODEL)
    assert batch.fill_launch_queue()[0] == 1 and seats.went() == "claude"
    row = tracker.get(conn, api)
    assert row["state"] == "open" and not {API, tracker.NO_LAUNCH_TAG} & set(_tags(conn, api))
    seats.blind = True
    assert batch.fill_launch_queue()[0] == 0
    row = tracker.get(conn, api)
    assert row["state"] == "open" and not {API, tracker.NO_LAUNCH_TAG} & set(_tags(conn, api))
    seats.blind = False
    _free(seats, other)
    assert batch.fill_launch_queue()[0] == 1 and seats.went() == "api"


def test_spawn_now_waits_in_its_own_line(seats, monkeypatch):
    conn = seats.conn
    _take(seats)
    iid = _issue(conn, API_MODEL, state="open")
    conn.execute("UPDATE issue SET size='S', src_kind='cli', src_detail='issue-new' WHERE id=?", (iid,))
    conn.commit()
    code, line = issues.handle_spawn_api(iid, "")
    assert code == 200, line
    assert line == f"wait:slot — {WHY} — API 자리가 나면 관제소가 띄운다"
    assert tracker.WAIT_SLOT_TAG in _tags(conn, iid) and API not in _tags(conn, iid)
    assert batch.resume_on_slot() == (0, "")


# ── 결정 답과 코드 코멘트 ──

def test_a_code_comment_without_a_slot_is_kept_in_the_line(seats):
    import console
    iid = _issue(seats.conn, API_MODEL)
    _take(seats)
    assert console._launch_for_comment(seats.conn, iid) == (True, f"{WHY} — API 자리가 나면 관제소가 띄운다")
    assert API in _tags(seats.conn, iid)


def test_an_answer_without_a_slot_says_it_waits(seats, sent):
    conn = seats.conn
    other, iid = _take(seats), _issue(conn, API_MODEL)
    tracker.add_session(conn, iid, "i1x1", claude_sid="", bg_id="c1a0de77", model=API_MODEL, skip_perms=1)
    conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
    did = tracker.add_decision(conn, iid, title="어느 쪽", body="본문", options=["가", "나"])
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
    st, line = batch.resume_on_decision(conn, iid, by="user", source="answer", dids=[did])
    assert (st, line) == ("queued", f"[결정 재개 대기] {WHY} — API 자리가 나면 관제소가 띄운다")
    assert API in _tags(conn, iid) and sent == []
    _free(seats, other)
    assert batch.resume_on_acct()[0] == 1 and tracker.WAIT_DECISION_TAG not in _tags(conn, iid)


# ── 물음 ──

def test_the_session_it_replaces_does_not_count_but_the_caller_does(seats, monkeypatch):
    """쉬는 앞 회차는 멈추고 띄운다. 부른 세션은 새 세션이 뜬 뒤에야 끝난다."""
    conn, iid = seats.conn, _issue(seats.conn, API_MODEL)
    assert issues._auto_launch(conn, iid, {}, by="own").startswith("launched")
    bg, = [r["bg"] for r in seats.api.live()]
    assert launchgate.acct_block(conn, "own", iid=iid) is None
    assert launchgate.acct_block(conn, "own", iid=iid, caller=bg) == WHY
    assert launchgate.acct_block(conn, "own", iid=_issue(conn, API_MODEL)) == WHY
    assert launchgate.acct_block(conn, "askdraft") is None


def test_a_refused_model_is_a_refusal_not_a_line(seats, monkeypatch):
    conn = seats.conn
    _take(seats)
    models = type(seats.api).models
    monkeypatch.setattr(type(seats.api), "models", lambda self: models(self)._replace(refused={API_MODEL: "서버가 쉰다"}))
    iid = _issue(conn, API_MODEL)
    assert launchgate.acct_block(conn, "own", iid=iid) is None
    assert issues._auto_launch(conn, iid, {}, by="own").startswith("launch-blocked") and API not in _tags(conn, iid)


def test_a_driver_that_cannot_say_or_does_not_count_holds_nothing(seats, monkeypatch):
    conn, iid = seats.conn, _issue(seats.conn, API_MODEL)
    _take(seats)

    def boom(self, spare=()):
        raise OSError("디스크")
    monkeypatch.setattr(type(seats.api), "full", boom)
    assert launchgate.acct_block(conn, "own", iid=iid) is None
    monkeypatch.delattr(type(seats.api), "full")
    assert launchgate.acct_block(conn, "own", iid=iid) is None


# ── 배치 ──

@pytest.mark.parametrize("on, model", [("both", API_MODEL), ("api", "")])
def test_batch_jobs_wait_without_failing(seats, monkeypatch, sent, on, model):
    conn = seats.conn
    _set(conn, on)
    monkeypatch.setitem(batch.CATALOG, "t-job", {"name": "t", "title": "t", "action": "session", "payload": "글"})
    jid = tracker.batch_job_create(conn, "t-job", "t-job", "시험")
    conn.execute("UPDATE batch_job SET model=? WHERE id=?", (model, jid))
    tracker.batch_sched_add(conn, jid, "0,1,2,3,4,5,6", "09:00", last_run="2026-12-28")
    conn.commit()
    monkeypatch.setattr(batch, "live_jobs", lambda c: [tracker.batch_job(c, jid)])
    runs = lambda: [r for r in tracker.batch_runs(conn, limit=50, job_id=jid) if r["schedule_id"]]
    other, base = _take(seats), len(runs())
    for t in ("10:00", "10:10"):
        assert batch.run_due(f"2026-12-29T{t}:00") == (0, 0)
    assert len(runs()) == base and sent == [] and seats.went() == ""
    seats.blind = True                              # 물은 뒤에 자리를 뺏겼다
    assert batch.run_due("2026-12-29T10:20:00") == (0, 0) and sent == []
    seats.blind = False
    _free(seats, other)
    assert batch.run_due("2026-12-29T10:30:00") == (1, 0) and seats.went() == "api"


def test_a_person_running_a_job_hears_the_reason(seats, monkeypatch):
    _take(seats)
    seats.blind = True
    job, = _jobs(monkeypatch, API_MODEL)
    ok, said, burn = batch._launch(job, {}, prefix="머리", manual=True)
    assert ok is False and WHY in said and not burn


# ── 이미 알린 거절 ──

@pytest.mark.parametrize("told", [False, True])
def test_the_core_does_not_alert_what_the_driver_already_alerted(seats, monkeypatch, sent, told):
    conn, iid = seats.conn, _issue(seats.conn, API_MODEL)
    models = type(seats.api).models
    monkeypatch.setattr(type(seats.api), "models", lambda self: models(self)._replace(
        refused={API_MODEL: f"서버가 쉰다 {told}"}, told=frozenset([API_MODEL] if told else [])))
    line = issues._auto_launch(conn, iid, {}, by="own")
    assert line.startswith("launch-blocked") and "서버가 쉰다" in line
    merge_worker._driver_alert(driver.refusal(conn, iid), iid)
    assert len(sent) == (0 if told else 1)
    assert any(t.startswith(issues.DRIVER_REFUSED_HEAD) for t in _logs(conn, iid))


# ── 글 ──

def test_the_mark_reads_the_same_everywhere(conn):
    iid = tracker.create(conn, "대기", size="M", tags=f"{API},wait:merge")
    tracker.update(conn, iid, state="doing")
    kind = chain_state.kind_of(conn, dict(tracker.get(conn, iid)), live=set())
    assert (kind["kind"], kind["word"]) == ("wait", "예약 · API 자리가 나면") and kind["why"].startswith("API 자리·머지 기다림")
    assert flow._TAG_WORD[API] == sessionlist._WAIT_WORD[API] == sessionchat.held_why(conn, iid) == "API 자리 기다림"
    assert API in next_view.RESUME_WAITS and issuegroup._EVENT[API] == "API 자리가 나면" and API in issuegroup._NOW_TAGS
    assert issues._strip_wait(f"a,{API}") == "a"
    assert resvact.cancel(conn, iid, was="")[0] == 200 and API not in _tags(conn, iid)


def test_held_line_tails():
    assert launchgate.held_line(WHY) == HELD and launchgate.held_why(HELD) == WHY and launchgate.is_acct(WHY)
    again = launchgate.held_line(WHY, requeued=False)
    assert "API 자리가 난 뒤 다시 불러라" in again and launchgate.held_why(again) == WHY


@pytest.mark.parametrize("on", ["claude", "both", "api"])
def test_a_console_without_the_plugin_marks_nothing(conn, _no_claude, on):  # noqa: F811
    _set(conn, on)
    assert launchgate.slot_block(conn, "own", iid=_issue(conn)) is None
