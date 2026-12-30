"""줄에 선 사람의 띄우기가 누른 뒤에 바뀐 것을 본다(이슈 #20731) — 구동기 설정, 보류와 보관과 「사람이 띄울 판」, 실패."""
import pytest

import batch
import driver
import issues
import resvact
import tracker
from test_api_slots import API, _events, _free, _logs, _tags, _take, seats, sent  # noqa: F401 — 픽스처
from test_api_slots_hand import _last, press  # noqa: F401
from test_driver_model import API_MODEL, CLAUDE_MODEL, TAG, _issue, _set, world  # noqa: F401
from test_driver_route import _no_claude, broken, fake  # noqa: F401

FAIL = issues.LAUNCH_FAIL_HEAD


def _web(fn, *a):
    tracker.set_src("web", "화면")
    try:
        return fn(*a)
    finally:
        tracker.clear_src()


def _hold(conn, iid):
    assert _web(issues.handle_state, iid, {"state": ["hold"]})[0] in (200, 302, 303)
    assert tracker.get(conn, iid)["state"] == "hold"


def _arch(conn, iid):
    conn.execute("UPDATE issue SET archived_until='2099-01-01' WHERE id=?", (iid,))
    conn.commit()


def _manual(conn, iid):
    tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)


def _alerts(conn):
    """알림함에 선 것 [(이슈, 본문)]."""
    return [(r["issue_id"], r["body"]) for r in conn.execute("SELECT issue_id, body FROM notification WHERE kind='launch_blocked' ORDER BY id")]


def _start_fails(w, monkeypatch, out="API 세션을 못 띄웠다 — 상자가 뜨다 끝났다"):
    monkeypatch.setattr(type(w.api), "start", lambda self, prompt, seq, **kw: driver.Started(seq, 1, out, ""))


# ── 누른 순간의 구동기와 모델 ──

@pytest.mark.parametrize("pinned", [True, False])
def test_a_press_goes_only_to_the_driver_it_was_pressed_for(press, sent, pinned):
    """API 만 켰을 때 Claude 의 모델 이름으로 눌러 줄에 섰고, 그사이 「둘 다」로 바뀌었다. 상자의 글이 든 이슈도 아닌 이슈도 API 로 뜬다."""
    conn = press.conn
    _set(conn, "api")
    other, iid = _take(press), _issue(conn)
    if pinned:
        tracker.pin_driver(conn, iid, "api")
    press.press(iid, model=CLAUDE_MODEL, perm_mode="-", skip_perms="1", mode="do")
    _set(conn, "both", "claude")
    assert batch.resume_on_acct()[0] == 0 and press.went() == ""
    _free(press, other)
    n, said = batch.resume_on_acct()
    assert (n, press.went(), press.claude) == (1, "api", []), said
    assert _last(conn, iid)["model"] == press.api.models().default
    assert (TAG in _tags(conn, iid)) is pinned                  # 띄우느라 표식을 달지는 않는다
    assert any("고른 값 " + CLAUDE_MODEL in t for t in _logs(conn, iid))
    assert sent == []


@pytest.mark.parametrize("state", ["open", "doing"])
def test_a_press_whose_driver_was_switched_off_leaves_the_line_once_and_says_so(press, sent, state):
    conn = press.conn
    _set(conn, "api")
    other, iid = _take(press), _issue(conn, state=state)
    press.press(iid, prompt="사람이 고친 글")
    _set(conn, "claude")
    for _ in range(3):
        assert batch.resume_on_acct()[0] == 0
    _free(press, other)
    assert batch.resume_on_acct() == (0, "") and press.went() == ""
    assert API not in _tags(conn, iid) and tracker.get(conn, iid)["state"] == state
    fails = [t for t in _logs(conn, iid) if t.startswith(FAIL)]
    assert len(fails) == 1 and "구동기 「API」" in fails[0], fails
    assert [n["kind"] for n in sent] == ["launch_blocked"]
    (who, body), = _alerts(conn)
    assert who == iid and "구동기 「API」" in body


def test_a_press_waits_while_the_plugin_is_not_loaded(press, monkeypatch, sent):
    """실리지 않은 것은 끈 것이 아니다."""
    conn = press.conn
    other, iid = _take(press), _issue(conn)
    press.press(iid)
    _free(press, other)
    loaded = driver.loaded
    monkeypatch.setattr(driver, "loaded", lambda: ("claude",))
    assert batch.resume_on_acct()[0] == 0 and API in _tags(conn, iid) and not any(FAIL in t for t in _logs(conn, iid))
    monkeypatch.setattr(driver, "loaded", loaded)
    assert batch.resume_on_acct()[0] == 1 and press.went() == "api"


# ── 누른 뒤에 사람이 세운 것 ──

@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("change, word", [(_hold, "보류"), (_arch, "보관"), (_manual, "사람이 띄울 판")])
def test_what_the_person_set_after_the_press_wins(press, sent, monkeypatch, change, word, late):
    """`late` 는 배치가 줄을 훑은 뒤 띄우기 바로 앞에서 바뀐 것이다."""
    conn = press.conn
    other, iid = _take(press), _issue(conn, state="open")
    press.press(iid, prompt="사람이 고친 글")
    if not late:
        change(conn, iid)
    _free(press, other)
    if late:
        claim = batch._acct_claim
        monkeypatch.setattr(batch, "_acct_claim", lambda c, i: (claim(c, i), change(c, i))[0])
    before = dict(tracker.get(conn, iid))
    n, said = batch.resume_on_acct()
    assert (n, press.went()) == (0, "") and word in said, said
    row = tracker.get(conn, iid)
    assert API not in _tags(conn, iid) and tracker.sessions_for(conn, iid) == []
    if not late:
        assert (row["state"], row["archived_until"]) == (before["state"], before["archived_until"])
        assert _tags(conn, iid) == [t for t in before["tags"].split(",") if t != API]
    off, = [t for t in _logs(conn, iid) if t.startswith(batch.API_OFF_HEAD)]
    assert word in off and not any(FAIL in t or "실패" in t for t in _logs(conn, iid)) and sent == []
    assert batch.resume_on_acct() == (0, "")


def test_an_issue_archived_before_the_press_still_starts(press):
    """보관한 이슈를 보고 눌렀다. 보류는 누를 때 풀린다(`test_a_press_without_a_slot_is_queued_and_starts_as_chosen`)."""
    conn = press.conn
    other, iid = _take(press), _issue(conn)
    _arch(conn, iid)
    press.press(iid)
    _free(press, other)
    assert batch.resume_on_acct()[0] == 1 and press.went() == "api"


@pytest.mark.parametrize("change, word", [(_hold, "보류"), (_arch, "보관"), (_manual, "사람이 띄울 판")])
@pytest.mark.parametrize("after", [True, False])
def test_a_code_comment_in_the_line_sees_the_same(press, sent, change, word, after):
    """화면 코드 코멘트가 줄에 선 것 — 코멘트를 보낼 때 이미 서 있던 것은 보고 보낸 것이라 막지 않는다."""
    import console
    conn = press.conn
    other, iid = _take(press), _issue(conn, API_MODEL)
    if not after:
        change(conn, iid)
    assert console._launch_for_comment(conn, iid)[0] and API in _tags(conn, iid)
    if after:
        change(conn, iid)
    _free(press, other)
    n, said = batch.resume_on_acct()
    assert (n, press.went()) == ((0, "") if after else (1, "api")), said
    assert API not in _tags(conn, iid)
    assert any(t.startswith(batch.API_OFF_HEAD) and word in t for t in _logs(conn, iid)) is after


@pytest.mark.parametrize("late", [False, True])
def test_a_code_comment_on_a_boxed_issue_does_not_reach_claude(press, sent, monkeypatch, late):
    """API 만 켰을 때 표식 든 이슈에 코멘트를 보내 줄에 섰고, 그사이 설정이 Claude 로 바뀌었다."""
    import console
    conn = press.conn
    _set(conn, "api")
    other, iid = _take(press), _issue(conn)
    tracker.pin_driver(conn, iid, "api")
    assert console._launch_for_comment(conn, iid)[0]
    if late:
        real = issues._session_display
        monkeypatch.setattr(issues, "_session_display", lambda *a: (_set(conn, "claude"), real(*a))[1])
    else:
        _set(conn, "both", "claude")
    _free(press, other)
    assert batch.resume_on_acct()[0] == 0 and press.went() == "" and press.claude == []
    if not late:
        assert API not in _tags(conn, iid) and [(i, driver.PIN_HEAD.strip() in b) for i, b in _alerts(conn)] == [(iid, True)]
    assert batch.resume_on_acct()[0] == 0 and len(_alerts(conn)) == (not late)


# ── 줄에 선 누름이 실패했다 ──

@pytest.mark.parametrize("state", ["open", "doing"])
def test_a_queued_press_that_fails_shows_like_a_direct_one_and_is_told_once(press, sent, monkeypatch, state):
    import next_view
    conn = press.conn
    other, iid = _take(press), _issue(conn, state=state)
    press.press(iid)
    _free(press, other)
    _start_fails(press, monkeypatch)
    assert batch.resume_on_acct()[0] == 0
    fails = [t for t in _logs(conn, iid) if "실패" in t]
    assert len(fails) == 1 and fails[0].startswith(FAIL) and "상자가 뜨다 끝났다" in fails[0], fails
    assert "상자가 뜨다 끝났다" in next_view._fail_entry(tracker.logs(conn, iid), "")["text"]
    assert API not in _tags(conn, iid) and tracker.get(conn, iid)["state"] == state
    (who, body), = _alerts(conn)
    assert who == iid and "상자가 뜨다 끝났다" in body and [n["kind"] for n in sent] == ["launch_blocked"]
    assert batch.resume_on_acct() == (0, "") and len(sent) == 1


def test_a_failure_that_may_have_started_says_so(press, sent, monkeypatch):
    conn = press.conn
    other, iid = _take(press), _issue(conn)
    press.press(iid)
    _free(press, other)

    def boom(self, *a, **kw):
        raise OSError("디스크 " + "가" * 300)
    monkeypatch.setattr(type(press.api), "start", boom)
    batch.resume_on_acct()
    line, = [t for t in _logs(conn, iid) if t.startswith(FAIL)]
    assert line.endswith(issues.LAUNCH_MAYBE_TAIL) and "디스크" in line and len(sent) == 1
    assert _alerts(conn)[0][1].endswith(issues.LAUNCH_MAYBE_TAIL)


def test_losing_the_slot_again_or_a_rest_is_not_a_failure(press, sent, monkeypatch):
    conn = press.conn
    _set(conn, "api")                       # 하나만 켜면 배치가 이슈의 모델로는 안 묻는다
    other, iid = _take(press), _issue(conn)
    press.press(iid, prompt="사람이 고친 글")
    press.blind = True
    assert batch.resume_on_acct()[0] == 0 and API in _tags(conn, iid)
    _free(press, other)
    models = type(press.api).models
    monkeypatch.setattr(type(press.api), "models", lambda self: models(self)._replace(
        refused={API_MODEL: "서버가 21:30까지 쉰다"}, waits=frozenset([API_MODEL])))
    n, said = batch.resume_on_acct()
    assert (n, press.went()) == (0, "") and API in _tags(conn, iid) and "21:30까지 쉰다" in said
    assert sent == [] and not any("실패" in t for t in _logs(conn, iid))
    monkeypatch.setattr(type(press.api), "models", models)
    assert batch.resume_on_acct()[0] == 1 and "사람이 고친 글" in press.prompts[-1]


# ── 고친 발사문은 줄을 떠나면 안 남긴다 ──

@pytest.mark.parametrize("how", ["start", "fail", "hold", "cancel", "done", "direct", "button"])
def test_an_edited_prompt_is_forgotten_when_it_leaves_the_line(press, sent, monkeypatch, how):
    conn = press.conn
    other, iid = _take(press), _issue(conn, state="open")
    press.press(iid, prompt="비밀이 든 글")
    assert _events(conn, iid)[0][1]["press"]["prompt"] == "비밀이 든 글"
    if how == "cancel":
        assert _web(lambda: resvact.cancel(conn, iid, was=""))[0] == 200
    elif how == "done":
        tracker.update(conn, iid, state="done")
    else:
        _free(press, other)
        if how == "fail":
            _start_fails(press, monkeypatch)
        elif how == "hold":
            _hold(conn, iid)
        if how == "direct":                 # 자리가 난 뒤 배치 앞에 다시 눌렀다
            assert "launched=" in press.press(iid, prompt="다시 고친 글")[2]
        elif how == "button":               # 글 칸이 없는 「지금 띄우기」는 줄에 세울 때 고친 글로 뜬다
            assert "launched=" in press.press(iid)[2] and "비밀이 든 글" in press.prompts[-1]
        else:
            batch.resume_on_acct()
    (_id, d), = _events(conn, iid)
    assert API not in _tags(conn, iid) and d["press"]["prompt"] == "" and d["press"]["opts"]["effort"] == "high"


# ── 줄에 선 이슈의 결정에 답했다 ──

LATE = "이 발사문을 적은 뒤에"


def _asked(conn, iid, tag=True):
    did = tracker.add_decision(conn, iid, title="어느 쪽", body="본문", options=["가", "나"])
    if tag:
        tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    return did


def _answer(conn, iid, did):
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
    return batch.resume_on_decision(conn, iid, by="user", source="answer", dids=[did])


@pytest.mark.parametrize("slot", [False, True])
@pytest.mark.parametrize("before, tag, prompt", [
    ("opus", True, "사람이 고친 글"), ("opus", True, ""), ("opus", False, "사람이 고친 글"), ("", True, "사람이 고친 글")])
def test_an_answer_leaves_the_press_in_the_line(press, sent, before, tag, prompt, slot):
    """앞 회차(`before`)가 Claude 였고, 사람이 API 모델을 골라 줄에 세운 뒤 결정에 답한다. `slot` 은 답하기 앞에 이미 자리가 난 것이다."""
    conn = press.conn
    other, iid = _take(press), _issue(conn)
    if before:
        tracker.add_session(conn, iid, "앞 회차", "", "c1a0de77", model=before)
        conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
        conn.commit()
    did = _asked(conn, iid, tag)
    press.press(iid, **({"prompt": prompt} if prompt else {}))
    kept = _events(conn, iid)
    if slot:
        _free(press, other)
    st, line = _answer(conn, iid, did)
    assert (st, press.went(), press.claude) == ("queued", "", []), line
    assert "사람이 누른 띄우기가 줄에 서 있다" in line and line in _logs(conn, iid)
    assert API in _tags(conn, iid) and _events(conn, iid) == kept and sent == []
    if not slot:
        _free(press, other)
    n, said = batch.resume_on_acct()
    assert (n, press.went(), _last(conn, iid)["effort"]) == (1, "api", "high"), said
    assert tracker.WAIT_DECISION_TAG not in _tags(conn, iid)
    got = press.prompts[-1]
    assert (prompt in got) and (LATE in got) is bool(prompt)            # 안 고친 글은 뜰 때 다시 그려 답이 이미 실린다


@pytest.mark.parametrize("by", ["own", "event", "date", "answer", "hand"])
def test_no_automatic_way_starts_an_issue_a_person_queued(press, by):
    conn = press.conn
    other, iid = _take(press), _issue(conn, API_MODEL)
    press.press(iid)
    _free(press, other)
    line = issues._auto_launch(conn, iid, {}, by=by, why="다른 길")
    assert line == "launch-held: 사람이 누른 띄우기가 줄에 서 있다 (API 자리가 나면 관제소가 띄운다)" and press.went() == ""
    assert batch.resume_on_acct()[0] == 1 and _last(conn, iid)["effort"] == "high"


def test_a_prompt_without_later_answers_is_sent_as_written(press):
    conn = press.conn
    other, iid = _take(press), _issue(conn)
    did = _asked(conn, iid)
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
    conn.execute("UPDATE issue_decision SET answered_at='2026-12-01T09:00:00'")
    conn.commit()
    press.press(iid, prompt="사람이 고친 글")
    _free(press, other)
    n, said = batch.resume_on_acct()
    assert n == 1 and "사람이 고친 글" in press.prompts[-1] and LATE not in press.prompts[-1], said


@pytest.mark.parametrize("what", ["decision", "ask"])
def test_the_start_now_button_says_answers_came_too(press, what):
    """글 칸이 없는 「지금 띄우기」도 줄에 세울 때 고친 글로 뜬다."""
    conn = press.conn
    other, iid = _take(press), _issue(conn)
    did = _asked(conn, iid)
    press.press(iid, prompt="사람이 고친 글")
    if what == "decision":
        _answer(conn, iid, did)
    else:
        tracker.add_log(conn, iid, f"{batch.ASK_LOG_HEAD.format(7)} 답이 왔다")
    _free(press, other)
    assert "launched=" in press.press(iid)[2]
    assert "사람이 고친 글" in press.prompts[-1] and press.prompts[-1].count(LATE) == 1 and API not in _tags(conn, iid)
