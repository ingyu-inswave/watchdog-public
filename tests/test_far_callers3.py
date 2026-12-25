"""이슈 #20676 판 4 — 부르는 자리의 수리. 이 PC 의 시한은 앞처럼 실패이고, 모르는 배달은 세어 알리고, 기다려도 안 풀리는 것은 바로 끝낸다.
도우미는 `test_far_callers2` 다."""
import datetime as dt
import json
import time

import pytest

import batch
import chathold
import chatsched
import chatstt
import claude_run
import coord
import dispatch
import issues
import limitcard
import limitwake
import pclink
import peersock
import plainchat
import prompt_pieces
import secretary
import sessguard
import sessionchat
import tracker
from test_far_acts import RESUME, road, still, wd  # noqa: F401 — 픽스처
from test_far_callers import NOW, chat, clean, deps, far, fire, hold, row, sched  # noqa: F401 — 픽스처
from test_far_callers2 import box, call, deliver, ended, event, limited, sec, tick  # noqa: F401 — 픽스처
from test_far_launch import RUN
from test_mirror_read import A, Pc, far_row, here, issue, local_record, signed  # noqa: F401 — 픽스처

# ── 이 PC 의 시한 ──────────────────────────────────────────────────────────

SLOW = dispatch.subprocess.TimeoutExpired(["claude", "--bg", "글"], 20)


def slow(*a, **k):
    raise SLOW


def test_이_PC_의_한도_깨우기_시한은_실패로_세고_다시_한다(wd, conn, limited, local_record):  # noqa: F811
    iid = issue(conn, A)
    local_record(A)
    calls = []

    def go(*a, **k):
        calls.append(1)
        raise SLOW
    agents = lambda: [{"id": A[:8], "sid": A, "cwd": "/w", "kind": "bg"}]  # noqa: E731
    for _tick in range(limitwake.DAILY_WAKE_CAP):
        n, logs, cards = tick(conn, limited, go, agents_all=agents)
        assert n == 0 and cards[0]["failed"] == 1 and not cards[0]["held"]
        assert logs == [f"[한도 깨우기] 실패: {str(SLOW)[:120]} — 세션 {A[:8]}, 이 머신 로그인 나"], iid
    tick(conn, limited, go, agents_all=agents)
    assert len(calls) == limitwake.DAILY_WAKE_CAP


@pytest.fixture
def near(conn, monkeypatch):
    """이 PC 에서 끝난 조정자 → (조정 이슈, 하위 이슈, `agents_all`)."""
    monkeypatch.setattr(claude_run, "unarchive", lambda bg: None)
    iid = tracker.create(conn, "조정", size="M", tags=tracker.COORD_TAG)
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8])
    tracker.coord_slot_set(conn, A, A[:8], 1)
    conn.execute("UPDATE coord_slot SET since='2026-01-01T00:00:00'")
    conn.commit()
    return iid, tracker.create(conn, "하위", size="S", parent_id=iid), lambda: [{"id": A[:8], "sid": A, "cwd": "/tmp"}]


def test_이_PC_의_조정자_깨우기_시한은_실패로_세고_알린다(wd, conn, near):  # noqa: F811
    iid, part, agents = near
    notes, eid = [], tracker.coord_event_add(conn, iid, part, "close", "닫혔다")
    for n in range(1, 9):
        assert coord.deliver_all(conn=conn, registry=lambda: [], agents_all=agents, resume=slow,
                                 alert=lambda rows, why: notes.append(why)) == "failed"
        assert event(conn, eid)["tries"] == n and not event(conn, eid)["claimed_at"]
    assert notes == [f"이어 깨우기 — {str(SLOW)[:120]}"]
    ok, line = coord.call(conn, iid, who="시험", registry=lambda: [], agents_all=agents, resume=slow)
    assert not ok and line == f"launch-failed: 1세대 이슈 조정 세션 {A[:8]} 를 못 깨웠다 — {str(SLOW)[:120]}"


# ── 되풀이되는 모름 ─────────────────────────────────────────────────────────

def aged(conn):
    conn.execute("UPDATE coord_event SET claimed_at='2026-01-01T00:00:00'")
    conn.commit()
    sessionchat._waking.clear()


def test_되풀이해_모르는_배달은_세고_PC_를_댄다(road, conn, still, box):  # noqa: F811
    ended()
    road.say = lambda *a: None
    notes, eid = [], tracker.coord_event_add(conn, *box, "close", "닫혔다")
    assert deliver(conn, notes) == "unsure" and event(conn, eid)["tries"] == 0
    for n in range(1, coord.DELIVER_ALERT_TRIES + 3):
        aged(conn)
        assert deliver(conn, notes) == "unsure"
        assert event(conn, eid)["tries"] == n and event(conn, eid)["claimed_at"] and not event(conn, eid)["delivered_at"]
        assert len(notes) == (n >= coord.DELIVER_ALERT_TRIES)
    assert "w1" in notes[0] and len(road.did) == coord.DELIVER_ALERT_TRIES + 3


@pytest.mark.parametrize("fresh", [False, True])
def test_소켓을_끝내_안_적는_조정자는_유예_뒤부터_센다(road, conn, still, box, fresh):  # noqa: F811
    Pc("w1").live(far_row(A, sock=""))
    if fresh:
        conn.execute("UPDATE coord_slot SET since=?", (tracker._now(),))
        conn.commit()
    notes, eid = [], tracker.coord_event_add(conn, *box, "close", "닫혔다")
    for _n in range(coord.DELIVER_ALERT_TRIES + 2):
        assert deliver(conn, notes) == ("waking" if fresh else "failed")
    assert road.did == []
    if fresh:
        assert event(conn, eid)["tries"] == 0 and not notes
    else:
        assert event(conn, eid)["tries"] == coord.DELIVER_ALERT_TRIES + 2 and len(notes) == 1 and "w1" in notes[0]


@pytest.mark.parametrize("ago,want", [(2, "waking"), (600, "posted")])
def test_막_이어진_PC_의_안_읽었다는_안_믿는다(road, conn, still, box, ago, want):  # noqa: F811
    ended()
    road.say = lambda *a: None
    eid = tracker.coord_event_add(conn, *box, "close", "닫혔다")
    assert deliver(conn) == "unsure"
    aged(conn)
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - ago))
    (road.run / "link-w1.json").write_text(json.dumps({"name": "w1", "state": pclink.LINKED, "since": since,
                                                       "errand": {"up": True, "why": ""}}))
    road.say = lambda *a: ("done", {})
    Pc("w1").live(far_row(A))
    assert deliver(conn) == want and len(road.did) == (1 if want == "waking" else 2)
    assert bool(event(conn, eid)["delivered_at"]) is (want == "posted") and event(conn, eid)["tries"] == 0
    assert want == "posted" or event(conn, eid)["claimed_at"] > "2026-01-02"


# ── 기다려도 안 풀리는 것 ───────────────────────────────────────────────────

def test_닿는_PC_에서_끝난_조수의_새벽_교체는_띄우다_길이_닫히면_다시_본다(road, conn, still, sec):  # noqa: F811
    """새 세대는 그 PC 에서 뜬다(`test_far_relay`)."""
    Pc("w1").live()
    shut = issues.LaunchResult("fail", code=502, reason="띄우지 못했다(rc=1) — w1 이 닿지 않아 기다린다")
    got = secretary.renew(conn, iid=sec, launch=lambda *a: shut)
    assert got[0] == "busy", got
    ok = issues.LaunchResult("ok", bg="bbbbbbbb")
    assert secretary.renew(conn, iid=sec, launch=lambda *a: ok) == ("ok", f"#{sec} 조수가 꺼져 있어 원장으로 새 세대를 띄웠다 — 세션 bbbbbbbb", "bbbbbbbb")
    lost = issues.LaunchResult("fail", code=500, maybe=True, reason="w1 에 띄웠는지 모른다 — 다시 이어지면 확인한다")
    assert secretary.renew(conn, iid=sec, launch=lambda *a: lost)[0] == "fail"


def test_닿지_않는_PC_에서_끝난_조수는_기다렸다_PC_를_댄다(road, conn, still, sec):  # noqa: F811
    Pc("w1").live()
    road.tell(up=False)
    how, line, _bg = secretary.renew(conn, iid=sec)
    assert how == "busy" and "w1 에 지금 일을 시킬 수 없다" in line
    p = {"bg": A[:8], "iid": sec, "give_up": "9999"}
    assert secretary.run_renew(p)[1] == "held"
    assert secretary.run_renew({**p, "give_up": "0"})[1] == "failed"
    text = tracker.logs(conn, sec)[0]["text"]
    assert "w1 에 지금 일을 시킬 수 없다" in text and sessionchat.AFTER_TIMEOUT not in text


# ── 가드의 까닭을 기다리기 ──────────────────────────────────────────────────

WAITS = [lambda: sessguard.unsure_why("w1"), lambda: sessguard.wait_why("w1"), lambda: sessguard.away_why("w1")]


@pytest.mark.parametrize("why,waits", [(WAITS[0], True), (WAITS[1], True), (WAITS[2], True), (lambda: sessguard.far_start_why("w1"), False)])
def test_예약_글은_풀릴_수_있는_PC_의_까닭만_기다린다(road, conn, still, why, waits):  # noqa: F811
    cid, p = sched(conn, far(conn, far_row(A)))
    if why is WAITS[2]:
        road.tell(up=False)
    text = f"#1: {why()}"
    road.tell()
    notes = []
    for attempt in (1, 2, 2):
        got = fire({**p, "try": attempt}, notes, guard=lambda *a: text)[1]
        if got != "held" and attempt == 2:
            break
    assert got == ("held" if waits else "done")
    assert row(conn, cid)["state"] == ("sched" if waits else "failed") and bool(notes) is not waits and road.did == []


@pytest.mark.parametrize("why,waits", [(WAITS[0], True), (WAITS[1], True), (lambda: sessguard.far_start_why("w1"), False)])
def test_한도_깨우기도_풀릴_수_있는_까닭은_안_센다(road, conn, still, limited, why, waits):  # noqa: F811
    issue(conn, A, pc="w1")
    ended()
    Pc("w1").record(A)
    logs, cards = [], []
    limitwake.run(conn, now=time.time(), state_path=limited, resume=RESUME, post_live=None,
                  check_wake=lambda c, bg: f"#1: {why()}", log_issue=lambda c, i, line: logs.append(line), notify=None,
                  card=cards.append,
                  collect=lambda c: [{"sid": A, "bg": A[:8], "issue_id": 1, "kind": "issue", "job_key": "", "live": None,
                                      "cwd": "/only/on/w1", "hit": {"uuid": "u1", "at": ""}, "pc": "w1"}])
    assert road.did == []
    assert (not logs and not cards) if waits else (cards[0]["failed"] == 1 and "실패" in logs[0])


def test_떴는지_모르는_것은_깨웠다고_안_알린다(road, conn, still, limited):  # noqa: F811
    far(conn)
    ended()
    Pc("w1").record(A)
    road.say = lambda *a: None
    said, cards = [], []

    def go(card):
        return limitwake.run(conn, now=time.time(), state_path=limited + str(bool(card)), resume=RESUME, post_live=None,
                             check_wake=lambda c, bg: "", log_issue=lambda *a: None, card=card,
                             notify=lambda kind, title, body: said.append((title, body)),
                             collect=lambda c: [{"sid": A, "bg": A[:8], "issue_id": None, "kind": "batch", "job_key": "", "live": None,
                                                 "cwd": "/only/on/w1", "hit": {"uuid": "u1", "at": ""}, "pc": "w1"}])
    conn.execute("INSERT OR REPLACE INTO setting(key,value,updated) VALUES('launch.limit_wake_batch','1','t')")
    conn.commit()
    sessionchat._waking.clear()
    n, line = go(None)
    title, body = said[0]
    assert n == 1 and "깨웠다" not in title and "깨웠는지 모른다" in title and "떴는지 모름 1" in body and "승인 창에 걸림 0" in body and title in line
    sessionchat._waking.clear()
    go(cards.append)
    _st, msg = limitcard.step_after_wake({}, cards[0], names={}, now=time.time())
    assert "깨웠는지 모른다" in msg["title"] and "다시 돎" not in msg["title"] and "w1" in msg["body"] and A[:8] in msg["body"]


# ── 조수 글 ────────────────────────────────────────────────────────────────

def test_들어갔는지_모르는_교체를_못_넣었다고_안_한다(road, conn, still, sec):  # noqa: F811
    good = road.say
    road.say = lambda name, a: None if name == "chat" else good(name, a)
    how, line, _bg = secretary.renew(conn, iid=sec)
    assert how == "fail" and "들어갔는지 모른다" in line and "못 넣었다" not in line
    secretary.run_renew({"bg": A[:8], "iid": sec, "give_up": "9999"})
    text = tracker.logs(conn, sec)[0]["text"]
    assert "됐는지 모른다" in text and "못 " not in text


def test_낮_교체의_모름도_못_시켰다고_안_적는다(road, conn, still, sec, monkeypatch):  # noqa: F811
    good = road.say
    road.say = lambda name, a: None if name == "chat" else good(name, a)
    monkeypatch.setattr(secretary, "_swap_why", lambda c, r, **k: (dict(sessguard.registry_rows()[0]), "까닭"))
    _sent, failed, _lines = secretary.swap_pass(conn)
    text = tracker.logs(conn, sec)[0]["text"]
    assert failed == 1 and text.startswith(f"{secretary.SWAP_HEAD} 세션 {A[:8]} 에 시켰는지 모른다")


# ── 가드의 까닭을 기다린 끝 ─────────────────────────────────────────────────

GUARD = {"끊김": lambda: f"#1: w1 이 닿지 않는다(1분 전 값){sessguard.LOST_TAIL}", "모름": lambda: f"#1: {sessguard.unsure_why('w1')}",
         "띄우는 중": lambda: f"#1: w1 에 띄우는 중이라{sessguard.WAIT_TAIL}"}


def barred(why):
    text = GUARD[why]()
    return text, {"guard": lambda *a: text}


def payload(conn, kind):
    return json.loads(conn.execute("SELECT payload FROM work WHERE kind=? ORDER BY id DESC LIMIT 1", (kind,)).fetchone()[0])


@pytest.mark.parametrize("why", GUARD)
@pytest.mark.parametrize("limit_row", [False, True])
def test_가드를_기다린_예약은_6시간_뒤_PC_를_대고_진다(road, conn, still, why, limit_row):  # noqa: F811
    text, over = barred(why)
    iid = far(conn, far_row(A))
    cid, p = sched(conn, iid, reason=chatsched.LIMIT, due=NOW - 9 * 3600) if limit_row else sched(conn, iid)
    notes = []
    if limit_row:           # 한도 기다림에는 상한이 없다 — 상한이 있는 보통 예약이 된다
        assert fire(p, notes, **over)[1] == "done" and row(conn, cid)["reason"] != chatsched.LIMIT
        p = payload(conn, chatsched.KIND)
    for _tick in range(3):
        assert fire(p, notes, **over)[1] == "held" and row(conn, cid)["state"] == "sched" and not notes
    fire(p, notes, now=NOW + chatsched.LATE_MAX_SEC + 5, **over)
    got = row(conn, cid)
    assert got["state"] == "failed" and got["reason"] == chatsched.LATE_SHUT.format(why=text) and notes == [got["reason"]] and road.did == []


def test_다른_PC_가_없어도_기다리던_까닭을_댄다(road, conn, still, monkeypatch):  # noqa: F811
    """자기 다리만 있는 관제소도 떴는지 모를 수 있다."""
    text, over = barred("모름")
    cid, p = sched(conn, far(conn, far_row(A)))
    assert fire(p, [], **over)[1] == "held"
    monkeypatch.setattr(chatsched, "_any_far", lambda: False)
    fire(p, [], now=NOW + chatsched.LATE_MAX_SEC + 5, **over)
    assert text in row(conn, cid)["reason"]


@pytest.mark.parametrize("why", GUARD)
def test_가드를_기다린_들고_있던_글도_PC_를_댄다(road, conn, still, monkeypatch, why):  # noqa: F811
    text, over = barred(why)
    notes = []
    monkeypatch.setattr(chathold, "_notify", lambda iid, r, got: notes.append(got))
    iid = far(conn, far_row(A))
    cid = hold(conn, iid)
    assert chathold.flush(conn, iid, deps=lambda: deps(**over), now=NOW) == 0 and row(conn, cid)["state"] == "hold"
    assert chathold.flush(conn, iid, deps=lambda: deps(**over), now=NOW + chathold.LATE_MAX_SEC + 5) == 1
    assert row(conn, cid)["state"] == "failed" and notes == [chathold.LATE_SHUT.format(why=text)] and road.did == []


@pytest.mark.parametrize("why", GUARD)
def test_가드를_기다린_받아쓴_글도_PC_를_댄다(road, conn, still, why):  # noqa: F811
    text, over = barred(why)
    iid, notes = far(conn, far_row(A)), []
    cid = chat(conn, iid, "stt", stt_then="send", voice_dur=3)

    def say(i, r, got):
        notes.append(got)
    chatstt.finish(conn, cid, connect=tracker.connect, deps=deps(**over), attempt=1, now=NOW, limit=lambda *a: False, notify=say)
    assert row(conn, cid)["state"] == "stt" and not notes
    chatstt.run(payload(conn, chatstt.KIND), deps=deps(**over), notify=say, now=NOW + 7 * 3600)
    assert row(conn, cid)["state"] == "failed" and notes == [chatstt.WAIT_OVER_SHUT.format(why=text)] and road.did == []


def test_방금_깨운_조정자가_소켓을_아직_안_적은_것은_안_센다(road, conn, still, box):  # noqa: F811
    ended()
    tracker.coord_event_add(conn, *box, "close", "닫혔다")
    assert deliver(conn) == "woke"
    Pc("w1").live(far_row(A, sock=""))
    eid = tracker.coord_event_add(conn, *box, "merge", "머지됐다")
    assert deliver(conn) == "waking" and event(conn, eid)["tries"] == 0
    sessionchat._waking.clear()
    assert deliver(conn) == "failed" and event(conn, eid)["tries"] == 1


# ── 이슈가 된 대화에 건네는 글 ──────────────────────────────────────────────


def chatted(conn, pc):
    """`pc` 에 세션이 있고 방금 이슈가 된 대화 → 번호."""
    signed(conn, "w1", "w2")
    iid = plainchat.create(conn, "첫 글이다", repo="none", nonce="nonce-0001")[0]
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc=pc)
    plainchat.promote(conn, iid, "제목", now=dt.datetime.now() - dt.timedelta(minutes=1))
    return iid


def test_다른_PC_의_산_세션에는_이슈_글을_채우지_않고_넣는다(road, conn, still):  # noqa: F811
    iid = chatted(conn, "w1")
    Pc("w1").live(far_row(A))
    assert plainchat.tell(conn, iid)
    assert road.names() == ["chat"] and "`{wd_bin}/issue-close " in road.did[0][1]["text"]


def test_다른_PC_의_멈춘_세션을_깨우는_글도_채우지_않는다(road, conn, still):  # noqa: F811
    iid = chatted(conn, "w1")
    Pc("w1").live()
    with plainchat.wake_note(conn, iid) as (extra, _told):
        assert RESUME(A, prompt_pieces.protect("{wd_bin} 은 사람 글") + extra, "/w/x")[0]
    got = road.did[-1][1]["prompt"]
    assert got.startswith("{{wd_bin}} 은 사람 글\n\n") and "`{wd_bin}/issue-close " in got


def test_이_PC_의_산_세션에는_채운_이슈_글을_넣는다(conn, monkeypatch):
    iid, sent = chatted(conn, ""), []
    want = plainchat.issue_text(conn, iid)
    monkeypatch.setattr(batch, "_decision_live_session", lambda *a, **k: {"bg": A[:8], "sid": A, "sock": "/tmp/here.sock"})
    monkeypatch.setattr(batch, "_post_live", lambda live, text: sent.append(text))
    assert plainchat.tell(conn, iid) and sent == [want] and "{wd_" not in want


def test_새벽_교체가_띄움을_모르면_모른다로_적고_다시_안_띄운다(road, conn, still, sec, monkeypatch):  # noqa: F811
    monkeypatch.setattr(dispatch, "run_claude", RUN)            # 진짜 다리를 지난다
    Pc("w1").live()
    road.say = lambda name, args: None
    assert secretary.renew(conn, iid=sec)[0] == "fail" and road.names() == ["launch"]
    heads = [r["text"] for r in tracker.logs(conn, sec) if r["text"].startswith((issues.LAUNCH_FAIL_HEAD, issues.LAUNCH_UNSURE_HEAD))]
    assert len(heads) == 1 and heads[0].startswith(issues.LAUNCH_UNSURE_HEAD), heads
    n = len(road.did)
    assert secretary.renew(conn, iid=sec)[0] != "ok" and len(road.did) == n
