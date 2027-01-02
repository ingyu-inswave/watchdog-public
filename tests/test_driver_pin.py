"""상자가 시킨 일로 나중에 뜨는 회차도 API 로만 뜬다(이슈 #20637).

상자의 요청은 머리말 `X-Watchdog-Require-Driver: api` 를 달고 온다. 그 요청이 이슈에 표식 `driver:api` 를 남기고, 사람이 안 누른 발사가
지나는 문(`launchgate`)이 그 표식을 읽는다. 길마다 같은 순서다: 상자의 요청을 **진짜 콘솔 핸들러**에 넣고, 사람이 구동기를 Claude 로
바꾸고, 그 길의 tick 을 두 번 돌린다 — Claude 는 안 뜨고 까닭은 이슈 로그에 한 번 선다. 머리말만 뺀 같은 순서는 지금처럼 Claude 로 뜬다."""
import datetime as dt
import json
import sqlite3
import urllib.parse

import pytest

import acctroom
import batch
import console
import coord
import defaults
import dispatch
import driver
import helpers
import issues
import launchgate
import notify
import sessguard
import tlsserve
import tracker

HEAD = {driver.REQUIRE_HEADER: "api"}
TAG = "driver:api"
SCOPE = issues.apply_scope("", "판 하나\n- 밖: 다른 일은 밖")


@pytest.fixture
def srv():
    s = tlsserve.Server(("127.0.0.1", 0), console.Handler)
    yield s
    s.server_close()


@pytest.fixture
def world(monkeypatch, tmp_path, conn, srv):
    """진짜 `run_claude` 에 Claude 의 몸통만 대역, 다른 구동기는 가짜. `box(경로, 폼|본문)` 은 상자의 요청이다."""
    w = type("World", (), {})()
    w.conn, w.claude, w.notes, w.boxed = conn, [], [], True
    w.api = helpers.fake_driver(monkeypatch, tmp_path)
    monkeypatch.setattr(dispatch, "run_claude", helpers._REAL_RUN_CLAUDE)
    monkeypatch.setattr(dispatch, "resume_claude", helpers._REAL_RESUME_CLAUDE)
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(dispatch, "agents_all", lambda: [])
    monkeypatch.setattr(sessguard, "_claude_rows", lambda *a, **k: [])
    monkeypatch.setattr(dispatch, "launch_place", lambda *a, **k: ("/tmp", ""))
    monkeypatch.setattr(batch, "catalog_off", lambda c, key: False)        # 잡 「판 깨우기」가 켜져 있다
    monkeypatch.setattr(coord, "poke", lambda: w.notes.append(("deliver", "")))

    def _claude(prompt, seq, **k):
        w.claude.append(prompt)
        return f"lbl-{seq}", 0, f"backgrounded · {len(w.claude):08x} · x"
    monkeypatch.setattr(dispatch, "_launch_now", _claude)
    monkeypatch.setattr(notify, "emit", lambda kind, title, **k: w.notes.append((kind, title)) or True)
    page = console._read_token()

    def post(path, form=None, raw=None, **head):
        body = raw.encode() if raw is not None else urllib.parse.urlencode({"token": page, **(form or {})}).encode()
        h = {"X-Watchdog-Token": page, "Content-Type": "text/plain" if raw is not None else "application/x-www-form-urlencoded", **head}
        code, _h, out = helpers.relay_request(srv, "POST", path, h, body)
        return code, out.decode()
    w.person = post
    w.box = lambda path, form=None, raw=None: post(path, form, raw, **{"X-Watchdog-Session": "aaaa1111", **(HEAD if w.boxed else {})})
    put("api")
    yield w
    for r in w.api.live():
        w.api.stop(r["bg"])


def put(on):
    c = tracker.connect()
    try:
        defaults.put(c, "driver.on", on)
        c.commit()
    finally:
        c.close()


def issue(conn, title="상자의 이슈", ran=True, state="doing", **kw):
    owner = kw.pop("owner", "")
    iid = tracker.create(conn, title, **{"size": "M", **kw})
    if owner:
        conn.execute("UPDATE issue SET owner=? WHERE id=?", (owner, iid))
        conn.commit()
    if ran:         # 앞 회차 — 발사 옵션을 잇는 길이 이 행을 읽는다
        tracker.add_session(conn, iid, "앞 회차", bg_id="aaaa1111", model="opus")
        conn.execute("UPDATE issue_session SET created='2026-01-01T00:00:00' WHERE issue_id=?", (iid,))
        conn.commit()
    if state != "open":
        tracker.update(conn, iid, state=state)
    return iid


def tags(conn, iid):
    return set((tracker.get(conn, iid)["tags"] or "").split(","))


def logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def told(conn, iid):
    return [t for t in logs(conn, iid) if driver.PIN_HEAD in t]


def note(w, iid, text="다음 회차는 이 줄대로 한다"):
    code, out = w.box(f"/issues/{iid}/log", {"text": text})
    assert code in (200, 302, 303), out


# ── 길마다 — 상자의 요청과 그 뒤의 tick ─────────────────────────────────

def acct(w):
    iid = issue(w.conn)
    put("claude")
    acctroom.publish([{"name": "a1", "weekly_pct": 99, "resets_at": None, "active": True}])
    defaults.put(w.conn, "launch.acct_floor", 90)
    assert issues._auto_launch(w.conn, iid, {"model": "opus"}, by="event").startswith("launch-held")
    assert tracker.WAIT_ACCT_TAG in tags(w.conn, iid)
    put("api")
    note(w, iid)
    acctroom.publish([{"name": "a1", "weekly_pct": 10, "resets_at": None, "active": True}])
    return iid, batch.resume_on_acct


def acct_race(w):
    """중계가 물은 뒤 사람이 구동기를 바꿨고 계정 여유가 없다 — 맡기는 순간에도 표식이 먼저다."""
    iid = issue(w.conn, body=SCOPE)
    put("claude")
    acctroom.publish([{"name": "a1", "weekly_pct": 99, "resets_at": None, "active": True}])
    defaults.put(w.conn, "launch.acct_floor", 90)
    code, out = w.box(f"/issues/{iid}/handoff?title=%EB%8B%A4%EC%9D%8C&bg=aaaa1111", raw="상자가 쓴 인계")
    assert code == 200, out
    acctroom.publish([{"name": "a1", "weekly_pct": 10, "resets_at": None, "active": True}])
    return iid, batch.resume_on_acct


def queue(w):
    iid = issue(w.conn, ran=False, state="open", owner="claude")
    note(w, iid)
    return iid, batch.fill_launch_queue


def queue_unblocked(w):
    """상자가 제 이슈를 닫아 남의 이슈의 선행이 풀렸다."""
    a = issue(w.conn)
    b = issue(w.conn, "기다리던 이슈", ran=False, state="open", owner="claude")
    tracker.add_dep(w.conn, b, a)
    code, out = w.box(f"/issues/{a}/close?note=%EB%81%9D&no_report=x&end=%EC%99%84%EB%A3%8C")
    assert code == 200, out
    return b, batch.fill_launch_queue


def slot(w):
    iid = issue(w.conn, ran=False, state="open", size="S", tags=f"{issues.SPAWN_TAG},{tracker.WAIT_SLOT_TAG}")
    note(w, iid)
    return iid, batch.resume_on_slot


def push(w):
    iid = issue(w.conn, tags="wait:push,repo:edge")
    tracker.repo_push_set(w.conn, "edge", "0" * 40)
    note(w, iid)
    tips = iter(c * 40 for c in "123456")
    return iid, lambda: batch.resume_on_push(tip=next(tips), repo="edge")


def merge(w):
    a, iid = issue(w.conn, "선행"), issue(w.conn, tags="wait:merge")
    tracker.add_dep(w.conn, iid, a)
    note(w, iid)
    tracker.update(w.conn, a, state="done")
    return iid, lambda: batch.resume_on_merge(a, "c" * 40, "b1", conn=w.conn)


def merge_missed(w):
    """산 세션에 못 전한 머지 깨우기를 5분 tick 이 다시 민다."""
    iid, _tick = merge(w)
    a = w.conn.execute("SELECT dep_id FROM issue_dep WHERE issue_id=?", (iid,)).fetchone()[0]
    batch._note_missed_wake(w.conn, iid, "failed", a, "c" * 40, "b1", 0)
    w.conn.commit()
    return iid, lambda: batch.retry_missed_wakes(w.conn)


def self_merge(w):
    iid = issue(w.conn, tags="wait:merge", body=SCOPE)
    tracker.add_event(w.conn, issues.SELF_WAIT_EV, issue_id=iid, detail="aaaa1111")
    w.conn.commit()
    note(w, iid)
    return iid, lambda: batch._resume_self(w.conn, iid, "c" * 40, "b1", 0, "main")


def date(w):
    iid = issue(w.conn)
    day = dt.date.today().isoformat()
    assert tracker.resv_set(w.conn, iid, day, "")
    note(w, iid)
    return iid, lambda: batch.wake_waiting_pans(now=f"{day}T23:00:00", conn=w.conn)


def condition(w):
    import condwake
    a, iid = issue(w.conn, "조건"), issue(w.conn)
    assert tracker.resv_set(w.conn, iid, (dt.date.today() + dt.timedelta(days=9)).isoformat(),
                            condwake.attach("끝나면", [condwake.Target("issue", a)]))
    note(w, iid)
    tracker.update(w.conn, a, state="done")
    return iid, lambda: batch.wake_cond_met(w.conn)


def next_pan(w):
    """상자가 판을 닫았는데 다음 판은 push 를 기다린다 — 닫는 요청 안에서는 안 뜬다."""
    a = issue(w.conn)
    b = tracker.create(w.conn, "다음 판", size="M", parent_id=a, tags="wait:push,repo:edge")
    tracker.repo_push_set(w.conn, "edge", "0" * 40)
    code, out = w.box(f"/issues/{a}/close?note=%EB%81%9D&no_report=x&end=%EC%99%84%EB%A3%8C")
    assert code == 200 and "next-wait" in out, out
    tips = iter(c * 40 for c in "123456")
    return b, lambda: batch.resume_on_push(tip=next(tips), repo="edge")


def room(w):
    """사람이 「계정 여유가 돌아오면」으로 예약한 이슈."""
    iid = issue(w.conn, tags=tracker.WAIT_ACCT_TAG)
    day = dt.date.today().isoformat()
    tracker.add_event(w.conn, tracker.ACCT_WAIT_EV, issue_id=iid,
                      detail=json.dumps({"by": "date", "wake": {"room": 1, "k": 0, "date": day, "cond": ""}}))
    w.conn.commit()
    note(w, iid)
    acctroom.publish([{"name": "a1", "weekly_pct": 10, "resets_at": None, "active": True}])
    return iid, batch.resume_on_acct


def ask(w):
    """팀원 요청의 답이 왔다."""
    iid = issue(w.conn)
    note(w, iid)
    return iid, lambda: batch._resume_one_ask(w.conn, iid, "[팀원 요청 #1]", "감싼 답", "감싼 답", ask_id=1, private=False)


PATHS = [acct, acct_race, queue, queue_unblocked, slot, push, merge, merge_missed, self_merge, date, condition, next_pan, room, ask]


@pytest.mark.parametrize("path", PATHS, ids=lambda f: f.__name__)
def test_later_launch_keeps_the_boxs_driver(world, path):
    iid, tick = path(world)
    assert TAG in tags(world.conn, iid)
    put("claude")
    tick()
    tick()
    assert world.claude == [] and world.api.live() == []
    assert told(world.conn, iid), logs(world.conn, iid)
    assert sum(k == "launch_blocked" for k, _t in world.notes) <= 1, world.notes
    assert sum(t.startswith(issues.DRIVER_REFUSED_HEAD) for t in logs(world.conn, iid)) <= 1


@pytest.mark.parametrize("path", PATHS, ids=lambda f: f.__name__)
def test_same_path_without_the_box_launches_as_before(world, path):
    world.boxed = False
    iid, tick = path(world)
    assert TAG not in tags(world.conn, iid)
    put("claude")
    tick()
    assert len(world.claude) == 1 and not told(world.conn, iid), logs(world.conn, iid)


@pytest.mark.parametrize("path", [queue, slot, merge, date], ids=lambda f: f.__name__)
def test_later_launch_goes_to_api_when_the_setting_is_back(world, path):
    """막힌 동안 대기 표식은 그대로고, 구동기를 되돌리면 그 길이 띄운다."""
    iid, tick = path(world)
    put("claude")
    tick()
    put("api")
    tick()
    assert world.claude == [] and len(world.api.live()) == 1
    assert TAG in tags(world.conn, iid)         # 상자의 글은 그대로 있다


# ── 결정 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("boxed", [True, False])
def test_answer_to_a_boxs_question_does_not_launch_claude(world, boxed):
    """물음과 보기를 상자가 썼다. 사람은 답을 눌렀지 띄우기를 누르지 않았다."""
    world.boxed = boxed
    iid = issue(world.conn)
    note(world, iid, "[결정 필요] 무엇으로 갈까\n보기: 1) 가 2) 나\n기본값: 1")
    did = tracker.unanswered_decisions(world.conn, iid)[0]["id"]
    assert world.box(f"/issues/{iid}/wait-decision", {"on": "1", "by": "session"})[0] in (200, 302, 303)
    put("claude")
    code, out = world.person(f"/decisions/{did}/answer", {"opt": "1"})
    assert code in (200, 302, 303), out
    assert len(world.claude) == (0 if boxed else 1)
    assert bool(told(world.conn, iid)) is boxed
    if boxed:
        assert any(t.startswith("[결정 재개 안 함]") for t in logs(world.conn, iid))


# ── 이슈 조정자 ──────────────────────────────────────────────────────

@pytest.mark.parametrize("boxed", [True, False])
def test_boxs_events_never_reach_the_coordinator(world, boxed):
    """배달은 딴 스레드가 하고 조정자는 늘 Claude 다 — 우편에 넣지 않고 두 이슈의 로그에 남긴다."""
    world.boxed = boxed
    top = tracker.create(world.conn, "조정", size="L", tags=tracker.COORD_TAG)
    iid = issue(world.conn, parent_id=top)
    code, out = world.box(f"/issues/{iid}/close?note=%EC%83%81%EC%9E%90%EA%B8%80&no_report=x&end=%EC%99%84%EB%A3%8C")
    assert code == 200, out
    mail = tracker.coord_events_pending(world.conn)
    assert len(mail) == (0 if boxed else 1) and (("deliver", "") in world.notes) is not boxed
    if boxed:
        assert any("안 보냈다" in t for t in logs(world.conn, iid)) and any("안 보냈다" in t for t in logs(world.conn, top))
        assert not any("상자글" in t for t in logs(world.conn, top))


def test_boxs_request_does_not_call_a_live_coordinator(world):
    top = tracker.create(world.conn, "조정", size="L", tags=tracker.COORD_TAG)
    driver.require("api")
    try:
        line = issues._auto_launch(world.conn, top, {}, by="event")
    finally:
        driver.require("")
    assert launchgate.held_why(line) and "조정자" in line
    assert TAG not in tags(world.conn, top)         # 상자와 상관없는 다음 부름은 지금 그대로다


# ── 표식을 다는 자리와 떼는 자리 ─────────────────────────────────────────

def test_a_follow_up_the_box_created_carries_the_mark(world):
    iid = issue(world.conn)
    code, out = world.box(f"/issues/{iid}/handoff?title=%ED%9B%84%EC%86%8D&outside=1&launch=0&bg=aaaa1111", raw="상자가 쓴 본문")
    assert code == 200, out
    new = world.conn.execute("SELECT MAX(id) FROM issue").fetchone()[0]
    assert new != iid and TAG in tags(world.conn, new)


def test_writes_are_refused_when_the_mark_cannot_be_set(world, monkeypatch):
    iid = issue(world.conn)

    def locked(*a):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "pin_driver", locked)
    code, out = world.box(f"/issues/{iid}/log", {"text": "상자의 글"})
    assert code == 503 and not any("상자의 글" in t for t in logs(world.conn, iid))


def test_mark_survives_closing(world):
    iid = issue(world.conn)
    tracker.update(world.conn, iid, state="done")
    note(world, iid)
    assert TAG in tags(world.conn, iid)


def test_a_person_launching_claude_lifts_the_mark(world, monkeypatch):
    iid = issue(world.conn, state="open")
    note(world, iid)
    put("claude")
    code, out = world.person(f"/issues/{iid}/session", {"prompt": "사람이 읽고 띄운다", "model": "opus", "effort": "high", "mode": "do"})
    assert len(world.claude) == 1, (code, out[-600:])
    assert TAG not in tags(world.conn, iid) and not told(world.conn, iid)
    # 그 뒤의 자동 회차는 지금과 같다
    world.conn.execute("UPDATE issue_session SET bg_id='' WHERE issue_id=?", (iid,))
    world.conn.execute("UPDATE work SET updated='2026-12-24T09:00:00'")       # 방금 띄운 것이면 기다린다(이슈 #20910)
    world.conn.commit()
    assert issues._auto_launch(world.conn, iid, {"model": "opus"}, by="event").startswith("launched")


def test_a_person_handing_the_issue_over_lifts_the_mark(world):
    iid = issue(world.conn, ran=False, state="open", owner="claude")
    note(world, iid)
    put("claude")
    assert issues.launch_ready_now(world.conn, iid, "정리자 승인").startswith("대기 — " + driver.PIN_HEAD)
    assert issues.launch_ready_now(world.conn, iid, "판정 칸 「클로드」", human=True).startswith("launched")
    assert TAG not in tags(world.conn, iid) and len(world.claude) == 1


def test_attaching_a_claude_session_lifts_the_mark(world):
    iid = issue(world.conn, ran=False)
    note(world, iid)
    tracker.attach_session(world.conn, iid, "bbbb2222", {}, origin="commit")
    assert TAG in tags(world.conn, iid)
    tracker.attach_session(world.conn, iid, "cccc3333", {})
    assert TAG not in tags(world.conn, iid)


def test_switching_between_the_gate_and_the_launch_is_refused(world, monkeypatch):
    iid = issue(world.conn)
    note(world, iid)
    real = issues.session_prompt
    monkeypatch.setattr(issues, "session_prompt", lambda *a, **k: put("claude") or real(*a, **k))
    line = issues._auto_launch(world.conn, iid, {"model": "opus"}, by="event")
    assert line.startswith("launch-failed") and "「API」" in line and world.claude == []


PAGE, WRONG = object(), "wrong"


@pytest.mark.parametrize("name, token, marked", [
    ("api", None, False), ("api", WRONG, False), ("api", PAGE, True),
    ("x", PAGE, False), ("x,hold:no-launch,wait:push", None, False), ("x,hold:no-launch,wait:push", PAGE, False), ("", PAGE, False)])
@pytest.mark.parametrize("what", ["log", "decision", "handoff"])
def test_only_a_request_with_the_header_token_marks(world, srv, what, name, token, marked):
    """머리말은 누구나 달 수 있다. 토큰이 틀리면 태그도 대기열도 그대로다. 모르는 이름은 태그 글로 들어가지 않는다."""
    iid = issue(world.conn, ran=False, state="open", owner="claude", tags="repo:x")
    did = tracker.add_decision(world.conn, iid, title="물음", body="", options=["가", "나"])
    path = {"log": f"/issues/{iid}/log", "decision": f"/decisions/{did}/defer", "handoff": f"/issues/{iid}/handoff?title=x"}[what]
    head = {driver.REQUIRE_HEADER: name, "Content-Type": "text/plain", "X-Watchdog-Token": console._read_token() if token is PAGE else token}
    code, _h, _b = helpers.relay_request(srv, "POST", path, {k: v for k, v in head.items() if v}, b"token=x")
    assert token is PAGE or code == 403
    assert tracker.get(world.conn, iid)["tags"] == "repo:x" + (",driver:api" if marked else "")


def test_a_form_token_alone_writes_but_does_not_mark(world, srv):
    """브라우저의 폼은 머리 토큰이 없다. 쓰기는 그대로 되고 표식은 없다 — 그 요청이 띄운 이슈에도 안 붙는다(`pin_launch`)."""
    iid = issue(world.conn, tags="repo:x", state="open")
    body = urllib.parse.urlencode({"token": console._read_token(), "text": "폼의 글"}).encode()
    for head in ({}, HEAD):
        code, _h, _b = helpers.relay_request(srv, "POST", f"/issues/{iid}/log", {"Content-Type": "application/x-www-form-urlencoded", **head}, body)
        assert code in (200, 302, 303)
    assert logs(world.conn, iid).count("폼의 글") == 2 and tags(world.conn, iid) == {"repo:x"}
    driver.require("api", may_pin=False)
    try:
        driver.pin_launch(world.conn, iid)
    finally:
        driver.require("")
    assert tags(world.conn, iid) == {"repo:x"}


def test_a_refused_request_writes_nothing_before_the_token_check(world, srv, monkeypatch):
    """토큰을 재기 전에 DB 가 바뀌지 않는다."""
    iid, seen = issue(world.conn), []

    def dump():
        c = tracker.connect()
        try:
            return "\n".join(c.iterdump())
        finally:
            c.close()
    monkeypatch.setattr(console.Handler, "_do_post", lambda self: seen.append(dump()) or self._send_plain(403, "x"))
    before = dump()
    helpers.relay_request(srv, "POST", f"/issues/{iid}/log", {**HEAD, "X-Watchdog-Src": "cli:issue-log"}, b"hi")
    assert seen == [before]


def test_the_mark_goes_to_the_issue_the_write_lands_on(world, monkeypatch):
    """봉한 옛 번호로 온 글은 새 번호로 넘어간다. 표식도 거기 붙는다."""
    import sealfwd
    old, new = issue(world.conn, "옛"), issue(world.conn, "새")
    monkeypatch.setattr(sealfwd, "forward", lambda c, path: (path.replace(f"/{old}/", f"/{new}/"), old, new) if f"/{old}/" in path else None)
    world.person(f"/issues/{old}/log", {"text": "상자의 글"}, **HEAD, **{"X-Watchdog-Src": "cli:issue-log"})
    assert "상자의 글" in logs(world.conn, new)
    assert TAG in tags(world.conn, new) and TAG not in tags(world.conn, old)


def test_the_mark_does_not_leak_to_the_next_request(world):
    iid = issue(world.conn)
    note(world, iid)
    other = issue(world.conn, "남의 이슈")
    assert world.person(f"/issues/{other}/log", {"text": "사람의 글"})[0] in (200, 302, 303)
    assert TAG not in tags(world.conn, other) and driver.required() == ""
