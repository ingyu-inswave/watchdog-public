"""사람이 누른 띄우기의 API 자리 줄(이슈 #20731) — 자리가 없으면 고른 것을 그대로 들고 줄(`wait:api`)에 서고, 자리가 나면 배치 tick 이 띄운다.
줄이 안 집을 이슈는 까닭으로 거절하고, 도는 세션을 멈춰 놓고 줄에 세우지 않는다."""
import re

import pytest

import batch
import delegate_view
import driver
import inbox
import issues
import newissue
import next_view
import plainchat
import preflight
import repos
import resvact
import sessguard
import sessionlist
import tracker
from helpers import LiveConsole
from test_api_slots import API, _events, _free, _logs, _tags, _take, seats, sent  # noqa: F401 — 픽스처
from test_driver_model import API_MODEL, CLAUDE_MODEL, _issue, _queued, _set, world  # noqa: F401
from test_driver_route import _no_claude, broken, fake  # noqa: F401

QUEUED = "look=queued"
FORM = {"model": [API_MODEL], "effort": ["high"], "ctx_max": ["55"], "notify": ["1"], "perm_mode": ["plan"], "mode": ["design"],
        "pf_force": ["1"]}


@pytest.fixture
def press(seats, monkeypatch):  # noqa: F811
    """사람이 화면에서 누른다. `prompts` 는 세션이 받은 발사문이다."""
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    seats.prompts, kind, begin = [], type(seats.api), type(seats.api).start

    def start(self, prompt, seq, **kw):
        got = begin(self, prompt, seq, **kw)
        if got.rc == 0:
            seats.prompts.append(prompt)
        return got
    monkeypatch.setattr(kind, "start", start)

    def go(iid, *, quick=True, **kw):
        tracker.set_src("web", "화면")
        try:
            return issues.handle_session_launch(iid, {**FORM, **({"quick": ["1"]} if quick else {}), **{k: [v] for k, v in kw.items()}})
        finally:
            tracker.clear_src()
    seats.press = go
    return seats


def _last(conn, iid):
    return max(tracker.sessions_for(conn, iid), key=lambda r: r["id"])


# ── 누르면 줄에 서고, 고른 그대로 뜬다 ──

def test_the_answer_in_place_says_it_stands_in_line(press):
    """막힌 이슈 화면의 누름(`fmt=json`, 이슈 #20795) — 안 뜬 것이 아니라 줄에 섰다고 말한다."""
    conn = press.conn
    _take(press)
    iid = _issue(conn)
    tracker.set_src("web", "화면")
    try:
        code, r = issues.handle_session_press(iid, {**FORM, "quick": ["1"], "fmt": ["json"], "back": ["/issues/stuck"]})
    finally:
        tracker.clear_src()
    assert (code, r["ok"], r["how"], r["round"]) == (200, True, "queued", 0) and issues.QUEUED_TEXT in r["said"]
    assert press.went() == "" and API in _tags(conn, iid)


@pytest.mark.parametrize("quick", [True, False])
@pytest.mark.parametrize("state", ["open", "doing", "hold"])
def test_a_press_without_a_slot_is_queued_and_starts_as_chosen(press, quick, state, sent):  # noqa: F811
    conn = press.conn
    other, iid = _take(press), _issue(conn, state=state)
    for tag in (tracker.NO_LAUNCH_TAG, tracker.WAIT_SLOT_TAG):
        tracker.add_issue_tag(conn, iid, tag)
    code, page, loc = press.press(iid, quick=quick, prompt="이렇게 고쳐 줘 {wd_bin}")
    assert (code, page) == (200, "") and QUEUED in loc and loc.endswith("#launch"), (code, page, loc)
    assert press.went() == "" and API in _tags(conn, iid)
    assert not {tracker.NO_LAUNCH_TAG, tracker.WAIT_SLOT_TAG} & set(_tags(conn, iid))
    assert tracker.get(conn, iid)["state"] == ("doing" if state == "doing" else "open")
    assert not any(issues.LAUNCH_FAIL_HEAD in t for t in _logs(conn, iid)) and sent == []
    (_id, d), = _events(conn, iid)
    assert d["by"] == "hand"
    assert batch.resume_on_acct()[0] == 0 and press.went() == ""
    _free(press, other)
    n, said = batch.resume_on_acct()
    assert (n, press.went()) == (1, "api"), said
    s = _last(conn, iid)
    assert (s["model"], s["effort"], s["ctx_max"], s["notify"], s["perm_mode"], s["skip_perms"], s["launch_by"]) == (
        API_MODEL, "high", 55, 1, "plan", 0, "")
    row = tracker.get(conn, iid)
    assert (row["state"], row["launch_mode"]) == ("doing", "design") and API not in _tags(conn, iid)
    assert "이렇게 고쳐 줘 {wd_bin}" in press.prompts[-1]             # 사람이 적은 글자 그대로다
    assert batch.resume_on_acct() == (0, "") and len(tracker.sessions_for(conn, iid)) == 1


def test_an_untouched_prompt_is_drawn_again_when_it_starts(press):
    """기다리는 사이 붙은 기록도 실린다."""
    conn = press.conn
    other, iid = _take(press), _issue(conn)
    press.press(iid)
    tracker.add_log(conn, iid, "기다리는 사이에 적은 줄")
    _free(press, other)
    assert batch.resume_on_acct()[0] == 1 and "기다리는 사이에 적은 줄" in press.prompts[-1]


def test_losing_the_last_slot_queues_too(press):
    """물을 때는 있던 자리를 다른 쪽이 먼저 잡았다."""
    conn = press.conn
    other, iid = _take(press), _issue(conn, state="open")
    press.blind = True
    code, _page, loc = press.press(iid)
    assert code == 200 and QUEUED in loc and API in _tags(conn, iid) and tracker.get(conn, iid)["state"] == "open"
    first = _events(conn, iid)
    assert batch.resume_on_acct()[0] == 0 and API in _tags(conn, iid) and _events(conn, iid) == first      # 또 져도 제자리다
    assert not any("실패" in t for t in _logs(conn, iid))
    _free(press, other)
    assert batch.resume_on_acct()[0] == 1 and _last(conn, iid)["effort"] == "high"


def test_pressing_again_changes_the_choice_and_keeps_the_place(press):
    conn = press.conn
    other, a, b = _take(press), _issue(conn), _issue(conn)
    press.press(a)
    press.press(b)
    press.press(a, effort="low", prompt="다시 고른 글")
    assert [w[0]["id"] for w in batch.acct_waiters(conn)] == [a, b] and len(_events(conn, a)) == 1
    assert sum(t.startswith(issues.API_WAIT_HEAD) for t in _logs(conn, a)) == 1
    _free(press, other)
    assert batch.resume_on_acct()[0] == 1 and "다시 고른 글" in press.prompts[-1]
    assert _last(conn, a)["effort"] == "low" and API in _tags(conn, b)


def test_the_screen_shows_and_starts_what_waits_in_the_line(press):
    """판에 정한 모델과 다르게 골라 줄에 세웠으면 화면이 고른 것을 말하고, 「지금 띄우기」(글 없는 폼)와 옵션을 안 준 띄우기도 그것으로 뜬다."""
    conn = press.conn
    other, iid = _take(press), _issue(conn, API_MODEL)
    was = issues.manual_launch_opts(conn, iid)
    press.press(iid, model=API_MODEL, effort="low", ctx_max="40", prompt="이 글로 해 줘")
    tracker.set_launch_preset(conn, iid, model=CLAUDE_MODEL)
    got = issues.manual_launch_opts(conn, iid)
    assert (got["model"], got["effort"], got["ctx_max"], got["perm_mode"], got["preset"]) == (API_MODEL, "low", 40, "plan", False)
    assert got["src_text"] == issues.MANUAL_SRC_QUEUED != was["src_text"]
    assert issues.next_model(conn, iid) == API_MODEL
    page = issues.render_issue_detail("t", iid)
    page = page if isinstance(page, str) else page[1]
    assert f"다음 발사 {API_MODEL}·low (줄에 세울 때 고름)" in page and "(판에 정함)" not in page
    quick = {"model": API_MODEL, "effort": "low", "ctx_max": "40"}
    press.press(iid, **quick)                       # 아직 자리가 없다. 고친 글을 안 잃는다
    (_id, d), = _events(conn, iid)
    assert "이 글로 해 줘" in d["press"]["prompt"]
    _free(press, other)
    press.press(iid, **quick)
    assert press.went() == "api" and "이 글로 해 줘" in press.prompts[-1]
    assert issues.manual_launch_opts(conn, iid)["src_text"] != issues.MANUAL_SRC_QUEUED


def test_a_machine_or_an_answer_does_not_replace_what_the_person_chose(press):
    conn = press.conn
    _take(press)
    iid = _issue(conn, API_MODEL)
    press.press(iid, prompt="사람이 고친 글")
    before = _events(conn, iid)
    for by in ("event", "answer", "hand"):
        issues._auto_launch(conn, iid, {}, by=by, why="다른 길")
    assert _events(conn, iid) == before


def test_a_press_takes_over_a_machines_place(press):
    conn = press.conn
    _take(press)
    iid = _issue(conn, API_MODEL)
    issues._auto_launch(conn, iid, {}, by="event", why="push 재개")
    (first, _d), = _events(conn, iid)
    press.press(iid)
    (again, d), = _events(conn, iid)
    assert again == first and d["press"]["opts"]["effort"] == "high"


def test_a_mark_without_an_event_still_keeps_the_choice(press):
    """표식만 있고 맡긴 사건이 없던 이슈다."""
    conn, other = press.conn, _take(press)
    iid = _issue(conn, tags=API)
    press.press(iid)
    _free(press, other)
    assert batch.resume_on_acct()[0] == 1 and _last(conn, iid)["effort"] == "high"


def test_the_approval_queue_leaves_a_waiting_issue_to_the_line(press):
    """승인 대기열이 집으면 사람이 고른 것과 다르게 뜬다."""
    conn = press.conn
    other, iid = _take(press), _queued(conn, API_MODEL)
    assert [r["id"] for r in tracker.launch_queue(conn, None)] == [iid]
    press.press(iid)
    _free(press, other)
    assert tracker.launch_queue(conn, None) == []


def test_a_model_no_longer_offered_is_said_and_not_replaced(press, monkeypatch):
    conn = press.conn
    other, iid = _take(press), _issue(conn)
    press.press(iid)
    _free(press, other)
    ok = issues._launch_ok
    monkeypatch.setattr(issues, "_launch_ok", lambda k, v, *a: not (k == "model" and v == API_MODEL) and ok(k, v, *a))
    batch.resume_on_acct()
    assert press.went() == "" and any(issues.LAUNCH_FAIL_HEAD in t and API_MODEL in t for t in _logs(conn, iid))


# ── 도는 세션을 멈추고 줄에 세우지 않는다 ──

@pytest.fixture
def running(press, monkeypatch):
    """이슈에 쉬는 세션이 있고 다른 세션이 자리를 다 썼다(상한을 낮췄다)."""
    conn = press.conn
    press.cap = 2
    iid = _issue(conn)
    assert press.press(iid)[2] and press.went() == "api"
    press.iid, press.bg = iid, _last(conn, iid)["bg_id"]
    conn.execute("UPDATE issue_session SET created='2026-01-01T00:00:00'")
    conn.commit()
    press.other = _take(press)
    press.cap, press.stops = 1, []
    stop = sessguard.stop_confirm
    monkeypatch.setattr(sessguard, "stop_confirm", lambda bg, **kw: press.stops.append(bg) or stop(bg, **kw))
    return press


@pytest.mark.parametrize("quick", [True, False])
def test_a_restart_without_a_slot_leaves_the_session_running(running, quick):
    conn, iid = running.conn, running.iid
    code, _page, loc = running.press(iid, quick=quick, stop_first="1", effort="low")
    assert code == 200 and QUEUED in loc and running.stops == [] and API in _tags(conn, iid)
    assert running.bg in {r["bg"] for r in running.api.live()}
    _free(running, running.other)
    n, said = batch.resume_on_acct()                        # 자리가 났으니 이제 멈추고 띄운다
    assert n == 1 and running.stops == [running.bg], said
    assert _last(conn, iid)["effort"] == "low" and running.bg not in {r["bg"] for r in running.api.live()}


def test_a_restart_of_a_busy_session_is_refused_as_before(running, monkeypatch):
    real = sessguard.check_start

    def busy(*a, **k):
        v = real(*a, **k)
        return v._replace(live=tuple(dict(s, busy=True) for s in v.live))
    monkeypatch.setattr(sessguard, "check_start", busy)
    code, _page, loc = running.press(running.iid, stop_first="1")
    assert code == 409 and "look=busy" in loc and API not in _tags(running.conn, running.iid) and running.stops == []


# ── 줄이 안 집을 이슈는 거절한다 ──

def _done(conn, iid, mp):
    tracker.update(conn, iid, state="done")


def _req(conn, iid, mp):
    conn.execute("UPDATE issue SET is_req=1 WHERE id=?", (iid,))
    conn.commit()


@pytest.mark.parametrize("make, word", [
    (_done, "닫힌 이슈"), (_req, "요건"),
    (lambda c, i, mp: mp.setattr(tracker, "is_mine", lambda conn, iid: False), "담당이 내가 아닌"),
    (lambda c, i, mp: mp.setattr(tracker, "unassigned_team", lambda conn, iid: True), "담당이 비어 있는"),
    (lambda c, i, mp: mp.setattr(tracker, "team_auto_here", lambda conn, iid: False), "팀 이슈를 저절로 띄우지 않는"),
    (lambda c, i, mp: mp.setattr(tracker, "is_chat", lambda row: True), "일반 대화"),
])
@pytest.mark.parametrize("quick", [True, False])
def test_an_issue_the_line_never_picks_is_refused_with_the_reason(press, monkeypatch, make, word, quick):
    conn = press.conn
    _take(press)
    iid = _issue(conn)
    make(conn, iid, monkeypatch)
    before = tracker.get(conn, iid)["state"]
    code, page, loc = press.press(iid, quick=quick)
    assert code == 409 and QUEUED not in loc and API not in _tags(conn, iid) and _events(conn, iid) == []
    said = page if not quick else "\n".join(_logs(conn, iid))
    assert word in said and driver.FULL_HEAD in said
    assert press.went() == "" and tracker.get(conn, iid)["state"] == before


# ── 줄에서 빼기 ──

def test_a_person_can_take_it_out_of_the_line(press):
    conn = press.conn
    other, iid = _take(press), _issue(conn, state="open")
    press.press(iid)
    tracker.set_src("web", "화면")
    try:
        code, said = resvact.cancel(conn, iid, was="")
    finally:
        tracker.clear_src()
    assert code == 200, said
    assert API not in _tags(conn, iid) and tracker.NO_LAUNCH_TAG in _tags(conn, iid)
    assert any("API 자리가 나면" in t for t in _logs(conn, iid) if t.startswith(resvact.CANCEL_HEAD))
    _free(press, other)
    assert batch.resume_on_acct() == (0, "") and press.went() == ""


# ── 답의 글 ──

def test_the_head_line_says_queued(press):
    conn = press.conn
    _take(press)
    iid = _issue(conn, state="open")
    press.press(iid)
    line = next_view.render_line_for(conn, iid, token="t", look="queued")
    assert next_view.LOOK_TEXT["queued"] in line and "API 자리가 나면" in line
    assert "queued" in issues.LOOKS


@pytest.mark.parametrize("who", ["new", "json", "list", "gave"])
def test_other_buttons_say_queued(press, who):
    conn = press.conn
    _take(press)
    tracker.setting_set(conn, "launch.model", API_MODEL)
    iid = _issue(conn, API_MODEL, state="open")
    if who == "new":
        got = issues.launch_new(conn, iid)
        assert not got.launched and got.waiting and "API 자리가 나면" in got.why and QUEUED in got.loc
    elif who == "json":
        code, out = issues.handle_session_json(iid, {})
        assert code == 200 and (out["ok"], out["launched"], out["waiting"]) == (True, False, True) and "API 자리가 나면" in out["why"]
    elif who == "list":
        code, _msg, loc = sessionlist.handle_launch({"iid": [str(iid)], "back": [sessionlist.TALK_BACK]})
        assert code == 200 and QUEUED in loc
    else:
        issues.launch_new(conn, iid)
        assert "API 자리가 나면" in delegate_view._launched_word(iid) and "세션을 띄웠다" == delegate_view._launched_word(_issue(conn))
    assert API in _tags(conn, iid)


def test_new_issue_with_launch_says_waiting(press):
    conn = press.conn
    _take(press)
    tracker.setting_set(conn, "launch.model", API_MODEL)
    code, out, _loc = newissue.handle_post({"title": ["새 일"], "body": ["내용"], "launch": ["1"], "fmt": ["json"], "home": ["repos"]}, [])
    assert code == 200 and (out["launched"], out["ok"], out.get("waiting")) == (False, True, True), out
    assert API in _tags(conn, out["issue"]) and "API 자리가 나면" in out["why"] and QUEUED in out["loc"]


def test_a_fragment_from_the_inbox_becomes_an_issue_and_waits(press):
    """인박스의 조각 — 줄에 선 것도 띄우기의 성공이라 이슈가 된다. 조각인 채로는 줄이 안 집는다."""
    conn = press.conn
    other, iid = _take(press), tracker.create(conn, "조각", body="한 줄", kind="idea")
    tracker.add_issue_tag(conn, iid, f"repo:{repos.NO_REPO}")
    tracker.set_src("web", "화면")
    try:
        code, _page, loc = inbox.handle_launch(iid, dict(FORM))
    finally:
        tracker.clear_src()
    assert code == 200 and QUEUED in loc and tracker.get(conn, iid)["kind"] == "normal" and API in _tags(conn, iid)
    _free(press, other)
    assert batch.resume_on_acct()[0] == 1 and _last(conn, iid)["effort"] == "high"


def test_a_conversation_is_refused_with_the_reason_and_keeps_its_text(press):
    conn = press.conn
    other = _take(press)
    _set(conn, "api")
    iid, _made = plainchat.create(conn, "안녕", repo="none", nonce="n" * 32)
    got = plainchat.start(conn, iid)
    assert not got["ok"] and driver.FULL_HEAD in got["error"] and API not in _tags(conn, iid) and _events(conn, iid) == []
    _free(press, other)
    assert plainchat.start(conn, iid)["ok"] and press.went() == "api"


# ── 플러그인 없는 관제소 ──

API_WORDS = ("API 자리", tracker.WAIT_API_TAG, "구동기", "API 세션", "API 모델")


def test_a_console_without_the_plugin_never_shows_its_words(conn, monkeypatch):
    """목록, 상세(띄우기 폼), 새 대화 판, 새 이슈 판. 설정 화면은 `test_settings_page` 의 `HIDDEN` 이 잰다."""
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    iids = [tracker.create(conn, f"이슈 {s}", size="M", state=s) for s in ("open", "doing", "hold")]
    with LiveConsole() as c:
        for path in ("/issues", "/talk", "/issues/new", *(f"/issues/{i}" for i in iids)):
            code, page = c.get(path)
            text = re.sub(r"<(script|style)\b.*?</\1>", "", page, flags=re.S)
            assert code == 200 and "<form" in text, path
            assert [w for w in API_WORDS if w in text] == [], path


def test_the_press_path_never_asks_for_a_slot_without_the_plugin(conn, monkeypatch):
    """Claude 로 뜨는 이슈에는 자리를 물을 구동기가 없다."""
    iid = tracker.create(conn, "이슈", size="M", state="open")
    monkeypatch.setattr(issues, "_wait_slot", lambda *a, **k: pytest.fail("줄에 세웠다"))
    monkeypatch.setattr(issues, "_launch_core", lambda *a: issues.LaunchResult("ok", bg="0123abcd"))
    row, opts = tracker.get(conn, iid), {"model": "opus", "effort": "-"}
    assert issues._wait_before_stop(conn, iid, row, opts, "글") is None
    assert issues._launch_or_wait(conn, iid, row, opts, "글").kind == "ok"
