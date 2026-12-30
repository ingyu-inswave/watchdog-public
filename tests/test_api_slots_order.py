"""API 자리의 차례(이슈 #20731) — 줄 밖의 자동 발사와 배치 잡은 먼저 줄 선 것 가운데 지금 뜰 수 있는 것의 자리를 남긴다. 사람의 누름과 답은 빈자리를 바로
잡는다. 못 뜨는 맨 앞 이슈는 뒤의 것을 막지 않는다."""
import pytest

import batch
import driver
import issues
import launchgate
import sessguard
import tracker
from test_api_slots import ACCT, API, _events, _free, _logs, _tags, _take, seats, sent  # noqa: F401 — 픽스처
from test_api_slots_hand import press  # noqa: F401
from test_driver_model import API_MODEL, CLAUDE_MODEL, _issue, _queued, _set, idle, world  # noqa: F401
from test_driver_route import _no_claude, broken, fake  # noqa: F401


def _lined(w, by="event", **kw):
    """줄에 선 이슈 하나 — `by` 가 press 면 사람이 눌렀다."""
    iid = _issue(w.conn, "" if by == "press" else API_MODEL, **kw)
    if by == "press":
        w.press(iid)
    else:
        issues._auto_launch(w.conn, iid, {}, by=by, why="먼저 선 것")
    assert API in _tags(w.conn, iid)
    return iid


@pytest.mark.parametrize("first", ["press", "event", "hand"])
@pytest.mark.parametrize("by", ["own", "event", "date"])
def test_an_automatic_launch_does_not_jump_the_line(press, first, by):
    conn = press.conn
    other = _take(press)
    a, b = _lined(press, first), _issue(conn, API_MODEL)
    _free(press, other)
    line = issues._auto_launch(conn, b, {}, by=by, why="나중 것")
    assert line.startswith("launch-held") and "먼저 줄 선 것 1개" in line and press.went() == "" and API in _tags(conn, b)
    n, said = batch.resume_on_acct()
    assert (n, press.went()) == (1, "api") and API not in _tags(conn, a) and API in _tags(conn, b), said


def test_a_first_comer_is_not_starved(press):
    """자리가 날 때마다 줄 밖의 자동 발사가 온다. 첫 차례에 먼저 선 것이 뜬다."""
    conn = press.conn
    other, a = _take(press), None
    a = _lined(press, "press")
    for _ in range(3):
        _free(press, other)
        issues._auto_launch(conn, _issue(conn, API_MODEL), {}, by="own")
        assert press.went() == ""
        batch.resume_on_acct()
        other = press.api.live()[-1]["bg"]
        press.went()
        if API not in _tags(conn, a):
            return
    pytest.fail("먼저 선 것이 안 떴다")


def test_a_spare_slot_beyond_the_line_is_free(press):
    conn = press.conn
    other = _take(press)
    _lined(press)
    _free(press, other)
    press.cap = 2
    assert issues._auto_launch(conn, _issue(conn, API_MODEL), {}, by="own").startswith("launched") and press.went() == "api"


@pytest.mark.parametrize("who", ["press", "answer", "comment"])
def test_a_person_takes_a_free_slot_at_once(press, who):
    conn = press.conn
    other = _take(press)
    a, b = _lined(press), _issue(conn, API_MODEL)
    _free(press, other)
    if who == "press":
        assert "launched=" in press.press(b)[2]
    else:
        assert issues._auto_launch(conn, b, {}, by="answer" if who == "answer" else "hand").startswith("launched")
    assert press.went() == "api" and API in _tags(conn, a)


def _hold(w, iid, mp):
    tracker.update(w.conn, iid, state="hold")


def _refused(w, iid, mp):
    """그 이슈의 모델만 거절한다 — 다른 서버가 쉰다."""
    kind = type(w.api)
    models = kind.models
    mp.setattr(kind, "models", lambda self: (lambda m: m._replace(names=(*m.names, "fake-rest"), refused={"fake-rest": "그 서버가 쉰다"},
                                                                   waits=frozenset(["fake-rest"])))(models(self)))
    tracker.set_launch_preset(w.conn, iid, model="fake-rest")


def _to_claude(w, iid, mp):
    tracker.set_launch_preset(w.conn, iid, model=CLAUDE_MODEL)


def _busy(w, iid, mp):
    """줄이 띄워 봤는데 산 세션에 막혔다."""
    real = sessguard.clear_for_launch
    mp.setattr(sessguard, "clear_for_launch", lambda conn, i, *a, **k: (False, "이 이슈에 산 세션이 있다") if int(i) == iid else real(conn, i, *a, **k))
    assert batch.resume_on_acct()[0] == 0 and API in _tags(w.conn, iid) and _events(w.conn, iid)[0][1]["balk"]


@pytest.mark.parametrize("make", [_hold, _refused, _to_claude, _busy])
def test_a_first_comer_that_cannot_start_does_not_block_the_rest(press, monkeypatch, make):
    conn = press.conn
    other = _take(press)
    a, b = _lined(press), _issue(conn, API_MODEL)
    _free(press, other)
    make(press, a, monkeypatch)
    assert issues._auto_launch(conn, b, {}, by="own").startswith("launched") and press.went() == "api"


def test_a_balked_row_counts_again_after_a_while(press, monkeypatch):
    conn = press.conn
    other, a = _take(press), None
    a = _lined(press)
    _free(press, other)
    with monkeypatch.context() as mp:
        _busy(press, a, mp)
    assert batch.line_ahead(conn) == 0
    conn.execute("UPDATE session_event SET detail=json_set(detail,'$.balk','2026-01-01T00:00:00') WHERE issue_id=? AND kind=?", (a, tracker.ACCT_WAIT_EV))
    conn.commit()
    assert batch.line_ahead(conn) == 1 and batch.line_ahead(conn, but=a) == 0
    assert batch.resume_on_acct()[0] == 1


def test_the_other_steps_of_the_tick_leave_the_slot(press, idle):  # noqa: F811
    """배치 한 번의 앞선 단계(판 밖 발사, 승인 대기열)가 자리를 먼저 묻는다."""
    conn = press.conn
    other = _take(press)
    a, queued, spawn = _lined(press, "press"), _queued(conn, API_MODEL), _issue(conn, API_MODEL, state="open")
    tracker.add_issue_tag(conn, spawn, tracker.WAIT_SLOT_TAG)
    _free(press, other)
    assert batch.resume_on_slot()[0] == 0 and batch.fill_launch_queue()[0] == 0 and press.went() == ""
    assert batch.resume_on_acct()[0] == 1 and API not in _tags(conn, a)
    assert not {API, tracker.NO_LAUNCH_TAG} & set(_tags(conn, queued)) and tracker.WAIT_SLOT_TAG in _tags(conn, spawn)


def test_a_batch_job_leaves_the_slot(press, monkeypatch):
    conn = press.conn
    other = _take(press)
    a = _lined(press)
    _free(press, other)
    monkeypatch.setitem(batch.CATALOG, "t-job", {"name": "t", "title": "t", "action": "session", "payload": "글"})
    jid = tracker.batch_job_create(conn, "t-job", "t-job", "시험")
    conn.execute("UPDATE batch_job SET model=? WHERE id=?", (API_MODEL, jid))
    tracker.batch_sched_add(conn, jid, "0,1,2,3,4,5,6", "09:00", last_run="2026-12-28")
    conn.commit()
    monkeypatch.setattr(batch, "live_jobs", lambda c: [tracker.batch_job(c, jid)])
    assert batch.run_due("2026-12-29T10:00:00") == (0, 0) and press.went() == ""
    assert batch.resume_on_acct()[0] == 1 and press.went() == "api" and API not in _tags(conn, a)
    _free(press, press.api.live()[-1]["bg"])
    assert batch.run_due("2026-12-29T10:10:00") == (1, 0) and press.went() == "api"


def test_a_console_without_the_plugin_never_counts_the_line(conn, _no_claude, monkeypatch):  # noqa: F811
    monkeypatch.setattr(batch, "line_ahead", lambda *a, **k: pytest.fail("줄을 셌다"))
    iid = _issue(conn, CLAUDE_MODEL, tags=ACCT)
    assert launchgate.slot_block(conn, "own", iid=iid) is None and launchgate.acct_block(conn, "event", iid=iid) is None


# ── 알림의 글 ──

@pytest.mark.parametrize("on, tags, word", [("api", [API], "API 자리 대기 1건"), ("both", [API, API], "API 자리 대기 2건")])
def test_the_alert_names_what_they_wait_for(press, monkeypatch, sent, on, tags, word):
    conn = press.conn
    _set(conn, on)
    _take(press)
    driver._TOLD.clear()
    for _ in tags:
        _lined(press)
    kind = type(press.api)
    models = kind.models
    monkeypatch.setattr(kind, "models", lambda self: models(self)._replace(refused=dict.fromkeys(models(self).names, "플러그인을 고친다")))
    _n, said = batch.resume_on_acct()
    body, = [r["body"] for r in conn.execute("SELECT body FROM notification WHERE kind='launch_blocked'")]
    assert word in body and "계정 여유" not in body and "계정 여유" not in said
